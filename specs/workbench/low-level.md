# Workbench — Low-Level Specification

## Module map

### Comparison integrity and diagnostic ownership

Catalogue responses include a required opaque `target` fingerprint of the resolved
connection, schema and non-secret sign-in identity. Compare requests must carry this
fingerprint; the route resolves the current connection and rejects a mismatch with
409 and a Refresh instruction before constructing a comparison or SQL. No database
connection is opened for this validation. The existing persisted snapshot format gains
the fingerprint in its response; an older incompatible snapshot requires explicit
Refresh, following the existing invalid-cache policy.

The comparison store revalidates the selected catalogue with `refresh=false` on pane
mount and each environment selection, including previously loaded environments. Form
edits continue comparing snapshots without fetching databases. Its asynchronous `verify`
operation recomputes the selected comparison even for an unchanged form, clearing the
old answer and refusing superseded results. Export opening and copy/download use it;
clipboard/download happen only for the still-current successful answer. Copy reserves a ClipboardItem synchronously during the click; its text promise resolves only after verification, preserving browser user activation without copying stale SQL.

`WorkbenchStoreChange` describes only create-table/add-column operations, with sql or
manual disposition; it carries only kind, table, column, disposition and description. Retained-value counts and rename sources belong to extras and renames, not new additions. The response omits the unused provider and maintenance-summary fields; differences, manual work and blockers define status. `WorkbenchStoreExtra.retention` separately describes the lifetime
of an unused table/column, using the shared review description helper and the full
comparison plan to identify table reshapes. Table details consume extras directly;
they never infer retention or reshape behaviour from the additions list.

`DatabaseChecks` renders current global (`table=null`) differences, blocked diagnostics,
database-only tables, and removal controls for shared renames whose destination no longer
exists in the form. Field-local rename choices remain in their field details. The
field issue presenter keeps a renamed source's NOT NULL repair even beside an addition,
explicitly naming the retained source; nullable old row-key diagnostics that the new
definition replaces do not create a redundant source repair.

Testing: change a connection after loading a snapshot and reopen/reselect; the old
comparison must disappear until the server validates its target. Submit an old target
after changing database, schema or sign-in and assert 409 without a database read.
Change connection identity before exporting or while a verification is pending and
assert no stale SQL is copied/downloaded. Exercise retained input/output fields, a
table reshape, and an activity defect through real compare responses and the rendered
UI. Pair a NOT NULL source with a missing nullable field and assert both the addition
and source repair are visible. Rename/delete a paired destination and remove its
orphaned choice without resetting unrelated mappings. Browser coverage follows the
separate config/database controls, the grouped additions list, and successful refresh
after executing the exported additions. The focused webkit-schema browser project exercises Copy SQL with a six-second validation delay and no permission grant; Chromium runs the same journey with its test clipboard permission.

`CompareControls` owns Export SQL beside Refresh in the schema search row, with the search
limited to 400px and controls wrapping on narrow panes.
Refresh and Export SQL use the shared raised, bordered `ToolbarButton`, with auto width.
The controls have a 320px basis and can shrink/wrap with the pane. Refresh derives busy
state from Checking/Comparing, disables repeated clicks, sets `aria-busy` and swaps its
refresh icon for an animated `Loader2` of the same size. Success, failure and Local stop
the spinner; its label stays Refresh. Reduced-motion preferences suppress the animation.
Export SQL always opens `StoreSqlWindow`: unavailable SQL is explained inside the dialog while `StoreSqlWindow` still gates copy
and download. `SchemaPane` no longer has an export header action. `StoreSqlWindow` portals
its existing `ModalShell` to document.body so its backdrop, code and actions sit above the
workbench and pane. Unit tests cover opening with unavailable SQL and copying available
SQL, with close/focus restoration; the workbench browser test checks control positions,
opening without leaving the workbench, exact clipboard contents (including additions without migration commentary) and closing back to the pane.

Field database cards present short issue/action pairs before a collapsed SQL details
disclosure containing the original comparison diagnostics and plan descriptions.
`frontend/src/workbench/fieldDatabaseIssues.ts` derives presentation from typed difference
kinds, the selected catalogue, accepted renames and the additions plan, never by parsing
diagnostic prose. Renamed row keys identify their source from the catalogue's single
non-identity primary-key column; ordinary paired fields use the accepted rename source.
Names and readable types identify both sides. A valid new-column step groups old-name,
type and collation differences into one addition with manual value-transfer guidance;
row keys also require filling every row, NOT NULL and a primary-key update. A missing
table directs the user to the create-table query. Manual additions retain their exact
blocking reason. An existing-column type issue with a `retype column` change in the
additions plan says Export SQL converts (or, holding less, widens) the column, a value
that cannot convert, or that the new type would change, stopping it, or, the change manual
(on SQLite, and one no database makes), the change's description; without one (an index, quote_details, the identity) it explains the
manual repair, saying Export SQL leaves the type unchanged. A field with a `rename key` or
`rekey table` change is one issue answering its renamed, type, collation and null
differences: Export SQL renames the key column for it, or keys the table by it (a numbered
one taking the old key's row number where empty, the old key staying, allowing blanks), or,
the change manual (SQLite), the change's description; its status reads Rename or Key change
while the change is the SQL's (`ColumnDatabaseDetails.tsx`), else Needs attention, and the
Database changes list marks and counts it (`StorePlanReview.tsx`). Nullability and collation
issues explain the manual repair and do not promise it in Export SQL. Unknown database kinds display their
SQL type; a comparison referring to an absent matched column is an explicit error.
Field tests cover the renamed Integer row key becoming Text, consolidated addition
guidance, existing-column repairs, blocked additions, hidden/expandable SQL diagnostics,
and pending/failed comparisons hiding stale guidance. No database writes or comparison
semantics change.

Workbench SQL export uses `render_sql(..., additions_only=True)` for both catalogue and
offline routes. The shared renderer emits CREATE/ADD and type changes only in this mode:
column rename steps add a nullable destination and retain the source; table rename steps
create the new table without copying rows. Existing names (case-insensitive) are never
added twice, except a key column's a `rename key` frees, which a column of the form takes after the rename, and column steps under a renamed table are covered by creating that table.
An offline plan's index renames leave the old primary key intact and explain the remaining
population/key work. The live plan's `rename key` step is the engine's rename of the key
column (sp_rename, RENAME COLUMN; SQLite too), keeping its values and the key; its `rekey
table` step is `_rekey`: a numbered index's `UPDATE ... SET index = old WHERE index IS
NULL`, the primary key dropped by the name the database gives it, looked up as the script
runs (SQL Server's `sys.key_constraints` into `@haute_key_N` and `sp_executesql`,
PostgreSQL's `pg_constraint` in a `DO` block), the index's ALTER to the store's type taking
no null (through `_conversion`, as a type change is, so an index value the type would change or cannot hold stops it), the store's primary key made again under its name, the old key column taking a
null (SQL Server restating its catalogue type) and its DROP commented out; on SQLite a note
alone. `_raw` writes those statements uncompiled, so no character is escaped for a driver.
A `retype column` step is the engine's ALTER in place through `_retype_in_place`
(PostgreSQL's USING, SQL Server's ALTER COLUMN restating the nullability), after
`_stop_at_change`; a note alone on SQLite and for a change no database makes
(`never_converts`), except one `_migrate.retype_superseded` names: its column renamed, or in a renamed
table, is added under its new name at its new type, so nothing converts it. Reshapes and
cleanup are manual comments without executable or commented-out destructive commands.
`review_plan(..., additions_only=True)` describes these same outcomes, leaving superseded
retypes out, marking rename/data migration as manual and a type change as SQL except on
SQLite. Default renderer/planner behavior remains available to existing library callers;
comparison and schema editing semantics are unchanged. Tests execute the exported SQL on
populated SQLite stores and assert old values/keys remain, new columns are empty, no
rename/drop SQL appears for any provider, a retype is the engine's ALTER (a note on
SQLite, and for each pair of types no database converts), a renamed and retyped column is
only added, and occupied or case-only destinations are left manual; on the store servers
(`store_servers`) the live export converts every other pair of types over the values an
engine takes for another with no error, a server set to write days first among them, and
over the types an owner may have made a column, each value kept as it was or the script
stopped with nothing changed, renames a key column for its index, keys a table made as a store
keyed by its row number made it by its index (the comparison then matching, the app
opening and a new quote's rows saved with no `quote_row`), and an index value missing stops
it with nothing changed, as does one longer than the index's type holds; a conversion that fails undoes the tables and columns the script made before it, the identity is never converted, and a key column renamed for its index frees its name for a column of the form.
Live `store-compare` uses `_compare.additions_plan(form, catalogue, comparison)` for its
`changes` and SQL. It returns a `Plan` of create-table/add-column steps from the form's
structure and actual catalogue names, each many-row table's key step (`_key_step`: the
index paired with a key column of another name; `rekey table` where the database also
holds a column of the index's name, exactly, and of a kind an engine turns into the index's type
(`never_converts`), a numbered index's only while that column is counted holding no values, else `rename key` unless the index's type or
collation differs, which stays an addition with its note), the index then never added, and
the full comparison's `retype column` steps not superseded (a column the analyst pairs is
added afresh, so it is never converted); existing column names are compared
case-insensitively to avoid duplicate additions, a `rename key`'s old name free for a column of the form. `Plan.index_refusals` keeps each refusal
of an index's rename by its table, and `_compare.answered_by` names those of re-keyed
tables and the notes of their index's differences, which the route leaves out of `blocked`
and `manual`. Its `before` holds every catalogue table and column by name, those the
comparison matched under their plan keys with the type, `sql_type` and `nullable` a
retype is written from, others under `database:` keys, for the shared `addition_problem`
checks; `recorded` holds the form for column definitions. Existing row/key differences
and explicit rename choices never suppress additions. Missing activity-table creation is
retained.
`review_plan` and `render_sql(..., additions_only=True)` consume this same plan. Full
comparison differences, accepted renames, manual notes and blockers remain available for
compatibility/field details but are not rendered in the additions list or exported SQL.
Invalid additions stay manual rows with their specific reason and SQL comments; other
additions can still be copied. Tests execute SQL on populated SQLite tables with index
collisions or different row structure and verify missing columns are added, existing
values and primary keys remain, re-comparison proposes no duplicate additions, and
migration/retention/rename commentary is absent. Library and offline planning are unchanged.

Database catalogue persistence: `POST /api/workbench/store-catalogue` requires `refresh`;
a request without it is refused (422). The browser sends false on initial environment
selection and true for Refresh (the store also retains its check-all operation), and sets no
deadline of its own on either (`fetchStoreCatalogue`, `timeout: null`): the server bounds the
read, waiting up to five minutes on the analyst's first browser sign-in of the process
(azure-identity's `InteractiveBrowserCredential`, whose wait running out is a sign-in
refused, a 409 in words), then 10 seconds on the connection and 30 on each statement, so
the pane says Checking until the read answers and never reports a failed check while the
sign-in window is open (the 30-second default did, on the Azure rehearsal of 2026-12-18).
`store-compare` reads no database and signs nobody in, and keeps the default. Responses include `checked_at`, the
successful database fetch's Unix time in milliseconds. `useStoreCompareStore` uses that
timestamp, not the browser load time; its existing session invalidation still drops
comparisons and ignores superseded replies, then selection loads the persisted snapshot.
`_workbench_catalogue.py` owns the versioned snapshot file per project/environment under
`.haute_cache/workbench/catalogues/`, protected by path containment and an atomic write.
A hash of the resolved location, schema and non-secret sign-in identity isolates targets;
neither URLs, identities nor secrets are persisted. Per-file locks serialize refresh/read
operations. Missing or changed-target snapshots are fetched; malformed/unreadable snapshots
fail clearly and Refresh bypasses them. A failed read/write retains the previous complete
file. There is no expiry or persisted comparison/SQL/rename state.

Schema maintenance uses one comparison and migration planner. The review workflow below
exposes its structured results; it never parses SQL text or executes DDL.

The comparison's `store` differences identify each internal column of a form-backed
table by its table and column name; activity-table differences keep their table-wide
scope. The manual-repair SQL notes and matching criteria are unchanged. `schemaColumns`
in `schema/schemaText.ts` filters `QUOTE_DETAILS_MANAGED` out of quote_details except
`validation_passed` and `IDENTITY_NAMES`, retaining all columns of other tables. Schema search, TableBlock's
row selection/count, DatabaseMark and TableDatabaseDetails use this same visibility rule.
Rows keep their canonical block indices. No storage-only rows are rendered. Hidden-column
differences join table-wide differences in Database details and its header warning,
using the current comparison only; Local and stale/pending/failed checks clear them.
The quote_details keys have no configuration buttons and open database details alone.
Stored forms, including existing labels and sheet references, are never changed by
filtering or opening this view. Grey backgrounds and fixed structure remain unchanged.

The schema review UI stays in the lazy workbench, with its response validation in the
workbench validator module. Its measured production bundle is 1,788.3 KiB gzip, with
293.9 KiB initially loaded. The aggregate allowance is 1,809 KiB: 1 KiB of it for the chunked GLM's training contracts, 2 KiB for a frontier point's convergence trace (OPT-PC04), 3 KiB for the Coalesce step, the step editor's round-trip fixes, a submodel's output reorder, the schema pane's Where it's used and the live workbench sample (1,793.1 KiB measured, 294.3 KiB initially), and 3 KiB for an Export's workbook of cells, its panel, its problems and its run in Preview (1,795.6 KiB measured, 294.5 KiB initially; 1,795.8 KiB with its label cells, 1,797.7 KiB with its blocks), and 3 KiB for a Rating Step's Tables and Combined tabs and the Rating and Banding list's reordering, renaming in the row and Add button (1,798.4 KiB measured, 294.5 KiB initially), and 5 KiB for submodel editing's one document in the graph store, its request gateway and its results kept by occurrence (1,803.7 KiB measured, 298.4 KiB initially), and 3 KiB for answers that address the nodes they name and their generated validators (1,806.5 KiB measured, 299.2 KiB initially); the initial 300 KiB,
single-chunk 650 KiB and chart-vendor 205 KiB limits stay unchanged. Each allowance since is dated in `frontend/scripts/check-bundle-size.mjs`, which holds the limits in force: 1,863 KiB in all and 312 KiB initially as of 8 December 2026. The 1 KiB allowance increase covers connection-bound comparisons, deferred clipboard validation, and global/retention diagnostics after removing unused comparison metadata and shared-view duplication.

| File | Responsibility |
|---|---|
| `src/haute/_workbench_catalogue.py` | `catalogue_snapshot` persists and loads database catalogue snapshots, with target fingerprints encoded through the shared `canonical_json` helper, original fetch timestamps, per-file locking, validation, containment and atomic replacement. `_read` converts `read_store_catalogue` metadata into `WorkbenchCatalogueTable` entries in a `WorkbenchStoreCatalogueResponse`. |
| `frontend/src/utils/sheetRowAlignment.ts` | `inputRowLayout` maps shared display rows to each input table's original records by index, retaining duplicate and blank rows; Table edits and Chart values use these maps. |
| `src/haute/_workbench_rollout.py` | The hosted app rolled out and checked, for `haute app rollout` (Control flow 35). `RolloutError` (a `WorkbenchError` naming what failed and what was done) and `QuotesClosedError` (the release stays: its `differences`); `SUBSCRIPTION_VARIABLE` (the AZURE_ variable naming the subscription the apps are in) and `SERVICE_PRINCIPAL_VARIABLES` (the tenant, client ID and secret of the CI service principal, each an AZURE_ variable), `ServicePrincipal` (their three values, the secret left out of its `repr`), `AzureSignIn` (the subscription, and the `service_principal` a run signs in as, None for the Azure CLI's own sign-in) and `azure_sign_in` (its `reaching` opens a refusal with the commands that reach Azure, a workbench project's by default and a pricing API's deploy naming its own; read from the environment: the subscription unset is refused naming it; all three of the service principal's variables set are its sign-in; none set is the Azure CLI's, refused naming both ways when no `az` is on the path (`shutil.which`); one or two set are refused naming those unset, never read as the Azure CLI's; and with neither the subscription nor any of the three, both ways are named with the subscription, `_SIGN_IN_WAYS`, whether or not `az` is signed in); `DIGEST_REFERENCE` (an image named by digest); `ROLLOUT_TIMEOUT_SECONDS` (600: Azure's update and the wait until Azure serves the revision it made, together), `HEALTH_TIMEOUT_SECONDS` (300), `RECOVERY_TIMEOUT_SECONDS` (600), `REQUEST_TIMEOUT_SECONDS` (30, each request) and `POLL_SECONDS` (10). The host as the rollout sees it: `Recorded` (the release a rollout recorded on the app: `image`, `release` and `commit`), `record_tags` (an app's tags with a record set over them, which the host's `record` writes), `AppState` (whether it keeps one revision active, its containers' images, its address outside its Container Apps environment, its latest revision, its active revisions, its latest ready revision (`ready_revision`, the name Azure gives as the app's latest ready revision: the one it sends the app's requests to, which the latest revision is not until Azure finds it ready, and the one a rollout waits on and a failure puts back), its Entra ID registration's client ID, None without one, the names of its Azure tags and its `Recorded`, None without a whole one), `TAG_LIMIT` (50) and `TAG_VALUE_LIMIT` (256), Azure's limits on a resource's tags, `RevisionState` (a revision's image, whether it is active, its provisioning and running states, and its own `address`, where requests reach it alone, None without one) and the `ContainerAppHost` protocol (`state`, `revision`, `deactivate`, `limit`, which bounds every request from then on, retries and their waits included, to a deadline, `set_image`, which sets the image with a revision suffix of its own within a deadline and answers the revision it made, `record`, which sets the record's Azure tags, and `token`), which `AzureContainerApps` implements through `azure-mgmt-appcontainers`' `ContainerAppsAPIClient` and the `azure-identity` credential of its `AzureSignIn` (`_credential`: a `ClientSecretCredential` for a service principal, an `AzureCliCredential` given the sign-in's subscription, and `REQUEST_TIMEOUT_SECONDS` as the bound of the `az` process, for the Azure CLI's sign-in, which asks `az` for each token, for the account that subscription is in whatever `az`'s current one is, and so holds whatever sign-in `az` has: a service connection's, with a secret or federated, or a person's; each is that one credential, never a chain that tries another when Azure refuses it; `_azure` says the Azure CLI's `CredentialUnavailableError`, no sign-in to give, as a `RolloutError` naming both ways), the client ID read from the app's `current` auth config and a token asked for `<client id>/.default`, Azure's long-running update waited on no longer than the deadline. `HttpAnswer`, `fetch` (one GET through `urllib` within `REQUEST_TIMEOUT_SECONDS`, redirects not followed, answering status, body and where a redirect points; a stall, no server or a body that ends early answering status 0, an error whose body ends early its status) and `post` (one POST of a JSON body the same way), the hosted check's and the impact's transport; `forged_principal` (the headers a host's sign-in would set for a principal, which the app accepts when they reach it unchanged); `unanswered` (an answer that is none of the app's: no server answered, or a 5xx, which a host between gives while it starts or restarts a container; the hosted check asks such a request again, and so does the impact at an app's first contact). `rollout` (Control flow 35: the preflight, the new revision started beside the old, `wait_serving` until Azure names it the app's latest ready revision, `hosted_check` at the revision's own address and then the app's, `roll_back`, the record; answers the release id), `hosted_check` and `promoted` (the release `--from` takes, its record validated against the source app and the commit checked out). |
| `src/haute/_workbench_impact.py` | Impact on saved quotes, for `haute app impact` (Control flow 36). `ImpactError` (a `WorkbenchError` naming the environment and what failed); `IMPACT_TIMEOUT_SECONDS` (600, the whole run), `START_TIMEOUT_SECONDS` (300, how long an app's first answer of a run is asked for while it goes unanswered: an app its host has scaled to nothing starts as it is asked), `PRICE_REQUEST_SECONDS` (75, a pricing request's bound, beyond the app's 60), `DEFAULT_SAMPLE` (100) and `MAX_SAMPLE` (1,000), `BUSY_TRIES` (3), `REPORT_FILE` (`impact_report.md`) and `RELEASE_TAG` (`haute-release`, whose absence on production is no baseline). `AppReader` (what the impact reads of a host: `state` and `token`, which `src/haute/_workbench_rollout.py::AzureContainerApps` implements) and `Side` (an app as the impact reaches it: its environment, address, token, release id, form revision, form and recorded commit, the routes reached through the rollout module's `fetch` and `post`), the two answers compared through `src/haute/_workbench_compare.py` (`shared_fields` of production's form and staging's, `compare_quote`); `QuoteImpact` (a quote by reference and option, its outcome, "moved", "unchanged", "no_longer_compares", "refused", "failed", "baseline_failed" or "not_compared", its moves and its reason, never an app's own words but for a quote either does not open, `_NOT_OPENED`, which name tables and columns alone), `Released` (an app's environment, release and commit) and `ImpactReport` (the two `Released`, the sample asked for, how many were listed, the `SharedFields`, each `QuoteImpact`, whether time ran out, its verdict, "compared", "same_release", "no_baseline" or "stopped", with why, and `failed` and `passed`); `_gives_quotes` (whether a 404 for a quote is its app's, which keeps no such quote; an earlier Haute's, which has no such address, so that there is no baseline, `_NoBaselineError`; or no app's, which stops the run), `impact` (Control flow 36: answers the `ImpactReport`, an app that cannot be reached or used stopping the run rather than raising) and `render_report` (the report as Markdown). |
| `src/haute/_workbench_compare.py` | The comparison of two answers of the Workbench Output, each output table's rows by name as the price route answers them, which `haute app impact` and the test quotes share. `RELATIVE_CHANGE` (`1e-8`, a millionth of a percent); `SharedTable` (an output table: its name, whether it has many rows, the columns compared, `index` and `was_index`, the index's name in the second answer and in the first, by which its rows are matched whatever its name, `numbered`, whether that is a numbered index of outputs alone, listed so an answer holding it holds no removed field but never a move, Haute numbering it in the answer's order, and `unmatched`, why the two releases' rows cannot be matched, their indexes getting their values in different ways or being of different types, or None) and `SharedFields` (the tables compared, and the tables and columns only one side has: `added`, `removed`, `reshaped`), which `shared_fields` answers for two forms (the output tables both name with the same rows, each with the columns both answer, the index of each found by its kind whatever its name, in the second's order) and `form_fields` for one (each output table of the form, the columns its answer holds, its index among them); `Move` (a field that moved: its table, its row's key values or position, none in a one-row table, its column, the value before and after; a row only one side holds is a `Move` with no column, its values saying which side holds it), `moved` (the rule a value moved by: a number, never a bool, by more than `RELATIVE_CHANGE` of the value before, or by more than a given tolerance, a fraction of it, from zero by anything; any other value when it differs) and `compare_quote` (two answers' tables compared on the fields, with an optional tolerance: a one-row table column by column, a many-row table's rows matched by its index's value in each answer, a number by its value, answering a `Comparison`, the moves or why the answers no longer compare, `unmatched` among the reasons). |
| `src/haute/_workbench_test_quotes.py` | The analyst's test quotes (Control flow 37). `TestQuoteError` (a `WorkbenchError` naming what is wrong); `NAME_LIMIT` (100) and `TEST_QUOTE_NAME` (letters, digits, spaces, hyphens and underscores); `REPORT_FILE` (`test_quotes_report.md`); `RUN_TIMEOUT_SECONDS` (60). The file: `request_limit` (the most bytes a stored request's JSON takes: what the app's price route takes, `deploy_quote_request_body_limit_bytes`), `TestQuoteFile` (a file of the folder: its name, the file's name, its revision, a digest of its bytes, its `input`, `expected`, tolerance and underscore keys, or the `problem` that keeps the panel from opening it) and `read_test_quotes` (the folder's `*.json` files by name, none when the folder is absent); `check_name` (a new test quote's name, refused for what `TEST_QUOTE_NAME` does not take, past `NAME_LIMIT`, or matching another file's name in any case); `test_quote_file` (the file a route names, refused unless it is a test quote's name with `.json`, a direct child of the folder and an ordinary path of the project's); `test_quote_bytes` (a test quote written as the one-row array by the one printer, `src/haute/_json_files.py::render_json_bytes`, indented two spaces, keys in order, LF). The request: `effective_request` (the request that prices the form's sample, `src/haute/_workbench_versions.py::sample_request`, with the stand-in identity, `with_stand_in`, empty when nothing is typed). The pricing: `price_request` (one request priced and charged on a `ResolvedRelease` through `src/haute/_workbench_change.py`, each pricing of its details through `score_graph`, `_scored`, its document made as the app's price route makes one (`src/haute/_workbench_output.py::priced_document`) and answered through `priced_tables`, with what it charges under haute_charge; a change dated a day it cannot take effect on refused) and `basis` (a digest of what a release prices on: its shipped graph, its form's revision with the params files' allowed values, `[deploy] output_fields`, each artifact's content digest and every file of the bundled `utility`, data beside the code included, `src/haute/_project_imports.py::utility_tree_files`). The comparison: `Checked` (a test quote's outcome, "unchanged", "moved", "no_longer_compares" or "failed", its moves, the tables and columns `expected` holds that the form no longer has, why, and the answer) and `check_test_quote` (a test quote priced from its stored `input` and compared with its `expected` through `src/haute/_workbench_compare.py::compare_quote` on the form's fields, `form_fields`, with its tolerance); `check_folder` (every file of the folder: a Preview test quote checked, any other priced as deploy prices it through `src/haute/deploy/_validators.py::score_test_quote_file`, answering a `Checked` each, a file that does not read as test quotes failed). Opening: `opened_values` (a request put back on the sheets: each table's and column's value by name as `src/haute/_quote_store/_rows.py::cells` puts a stored row back, with the version it changes as the test quote holds it, a change's unticked boxes false (`changes_policy`) and no row of a cancellation given a value allowed since, `preset_rows`, a `HeldSample`, and each value it cannot place, named `table.column`) and `numbered_anew` (what a row of a numbered table was kept by that is no line's number, named apart, as all else the row holds opens on its line). The report: `render_test_quotes_report` (the results as Markdown: the counts, each moved or no-longer-comparing quote with its fields, expected beside new, and each failure with why). |
| `src/haute/_workbench_config.py` | The `[workbench]` table of `haute.toml`: `WORKBENCH_TOML_KEYS` (`enabled`, `app`, `store`), `APP_HOSTS` (where the underwriter app can run: `azure-container-apps`), the form folder's name in the pipeline folder (`workbench`), `WorkbenchError` (the base of every workbench problem the analyst fixes in the project), `WorkbenchConfigError`, the frozen `WorkbenchConfig` record (`enabled`, `project_root`, `app_host`, `app_edit_role` and `app_environments` (each hosted environment's `AppEnvironment`, its `name`, `resource_group` and `container_app`, empty while unset, from `[workbench.app.<name>]`, a name `[workbench.store]` declares, refused otherwise as is a key other than `APP_ENVIRONMENT_KEYS` or a value that is not text) from the nested `[workbench.app]` table through `_app_settings`, `store`, the quote store's environments, the form folder, the pipeline folder's `workbench/`, the pipeline folder being the folder of the project's pipeline file, and `form`, that folder's path from the project root as the status and every message name it) and `read_workbench_config` (the table read and checked from the project root's `haute.toml`: disabled without the file or the table; `form` refused with what replaced it); the store's environments: `StoreEnvironment` (a name, a provider, its `auth` and the names of its sign-in's `variables`, and `declared`, as a release records it), read by `store_environments` from `[workbench.store.<name>]` or a release through `_environment` (a name matching `ENVIRONMENT_NAME`, `dev` among them; a provider of `STORE_PROVIDERS`; for a database not in `FILE_PROVIDERS`, an `auth` of `STORE_SIGN_INS` with each of its keys naming a variable, `VARIABLE_NAME`, a managed identity's client_id_env optional (`_OPTIONAL_SIGN_IN_KEYS`) and, on a provider of `ROLE_NAMED`, an Entra ID sign-in's username_env, the role it takes; a location key refused naming the variable it belongs in, `_LOCATION_KEYS`, a secret's value naming the key that names its variable, `SECRET_KEYS`, and any other key by name), and the variables a host names its environment and its database with, `ENVIRONMENT_ENV`, `STORE_SERVER_ENV`, `STORE_DATABASE_ENV`, `STORE_SCHEMA_ENV` and `STORE_URL_ENV`. |
| `src/haute/_connections.py` | `connections.toml` at the project root (`CONNECTIONS_FILE`), the databases the editor and `haute app serve` reach on the analyst's machine: `read_connections` (each table of the file a `Connection` by name, in the file's order, none without the file; a name matching `ENVIRONMENT_NAME`, two names making one `hosted_stem` refused (`HOSTED_PREFIX` and the name in capitals, each dash an underscore: the start of the variables a hosted app reads an Import's connection from); a provider of `STORE_PROVIDERS` or `SOURCE_PROVIDERS` (an Import's sources alone, through `_source_connection`: `databricks`, its `http_path` alone, the workspace's host and sign-in the `DATABRICKS_*` variables', and `http`, its `base_url`, `https` or `http` with a host and no credentials, query or fragment in it, and its `headers`, each header's name and the variable, a `VARIABLE_NAME`, holding its value); a file provider's `database` alone, the path from the project root, taking no sign-in; a server's `server`, `database` and optional `schema` (`_LOCATION_KEYS`), each text that may be empty, and its `auth` of `CONNECTION_SIGN_INS` (`password`, `service-principal`, `entra`) with each key naming a variable, `VARIABLE_NAME`, an Entra ID sign-in (`_ENTRA`) on a provider of `ROLE_NAMED` naming username_env too; `managed-identity` refused as a hosted app's, a key holding a secret's value or a connection string (`_REFUSED_KEYS`, `SECRET_KEYS` with connection_string and `url`) refused naming what to name instead, any other key by name, and a file that cannot be read, parsed or decoded, each a `ConnectionsError`, a `WorkbenchConfigError`, never saying the value refused, which may be a secret put in the wrong key); `Connection` (frozen: `name`, `provider`, `database`, `server`, `schema`, `auth` and the sign-in's `variables` by key, never a value, and an Import source's `http_path`, `base_url` and `headers`; `where`, the file and its table as a message names them); and `project_environ` (the clone's `.env`, read afresh through python-dotenv's `dotenv_values`, under the process's own environment, which wins). |
| `src/haute/_workbench_app.py` | The underwriter app. `REVISION_ENV` (the variable Azure Container Apps gives each container of the revision it runs as, which `create_app` reads once, for a release on that host, and `/health` answers as `revision` beside the release's id, left out when unset or on another host). `ResolvedRelease` and `resolve_release` (the project as `build_release` and the test quotes price it: the workbench config, the form folder read with its params files' allowed values, refused with a `WorkbenchAppError` for a project without a workbench or a form naming what it does not hold, and the pipeline resolved with that form as a deploy resolves it, dry-run unless `dry_run=False`); `BuiltRelease` (the `Release` and the test quotes' results, which `build_release` answers: a workbench project's test quotes checked through `src/haute/_workbench_test_quotes.py::check_folder` after `validate_deploy` with its test quotes left out, a failed one refusing the build, a moved or no-longer-comparing one not; with `checks=False`, as `haute app serve` builds, the pipeline is not dry-run and no test quote is priced, the results empty, the release the same as a checked build's). `write_release` writes, beside a bundle already in a release directory (`MANIFEST_FILE` and its artifacts), the form rendered without its sample or the version it changes (`without_sample`; `FORM_FILE`, written as rendered so its revision is the one recorded), the `Release` record (`RELEASE_FILE`: an id hashed from the form and the manifest without when and by whom it was built, the form's revision, the pipeline's name, the Haute version, when, the host, the edit role and the quote store's `environments` the project declares, each as its `declared` record holds it, which `store_environments` reads back) and the entry point `APP_ENTRY` (`app.py`); the id, from `_release_id`, hashes through `canonical_json` the form as shipped, the manifest's `_PRICING_KEYS` with the pipeline graph as it prices (`_as_priced`, each graph through `_graphs`: its nodes by id, label, type and config, sorted by id, and its edges by their ends, `_EDGE_ENDS`, so a node's place on the canvas, its description, an edge's canvas id and the pipeline's file name nothing), each artifact's bytes, the bundled utility code's (`_utility_hashes`) through `content_hash`, and the runtime the pipeline prices on (`write_release`'s `runtime`, the installed versions `build_release` reads through the deploy's `runtime_versions`, an image or not, a runtime that cannot be read refused as a `WorkbenchAppError`); `read_release` reads the three back, each checked where it is read, refusing as `WorkbenchAppError` an unreadable file, a `RELEASE_FILE` that is not an object of the `Release` fields, a `FORM_FILE` that is not a form (its first error's place and message) and a `MANIFEST_FILE` without the keys the app prices with (`_MANIFEST_KEYS`). `build_release` builds a project's release: the workbench enabled and its sheets saved, each input column's allowed values from a params file read again through `with_param_options` (a `ParamFileError` refused as a `WorkbenchAppError` naming the form, before the directory is touched), an environment of the quote store declared (a project whose `haute.toml` declares none refused as a `WorkbenchAppError` once it has resolved, the resolution closed and nothing written, saying to declare `[workbench.store.<name>]`: the build's own rule, apart from the `dev` environment `haute app serve` asks for before it builds), the directory checked by `_check_output` (refused when it is or holds the project or the working directory, when it is a file, and when it holds anything but an earlier release: `haute.toml`, `.git`, or files `_is_release` does not take, a release being a `RELEASE_FILE` that reads as a `Release` with `MANIFEST_FILE` and `app.py` beside it), the pipeline resolved from `haute.toml` through `resolve_config`, checked through `validate_deploy` with its test quotes, bundled through `write_bundle`, or, with `[deploy.container] base_image` set and pinned (`_validate_base_image_pinning`), through `prepare_build_directory` with `FORM_FILE` and `RELEASE_FILE` copied too and `STORE_DEPENDENCIES` installed with each declared environment's driver (`store_dependencies`, through the provider's packages and azure-identity for an Entra ID sign-in) and Microsoft's ODBC driver where an environment is `sqlserver`, the image's build context, into a folder beside the directory, then the release written there, its entry point in the scoring app's place, which passes `create_app` `hosted_store` for its release, for the store's gate to resolve as it checks, and the folder put in the directory's place by `_swap_in` (an earlier release moved aside first, put back when the new one cannot take its place, and removed after, each move through `src/haute/_file_ops.py::rename_directory` and the removal through `src/haute/_file_ops.py::remove_tree`, a removal that fails refused naming where it was moved); a build that fails removes its folder and leaves the earlier release as it was. `build_image` builds that context with Docker (`_check_docker_available`, `_docker_build`), refusing a release without a Dockerfile and naming the setting; `image_reference` names the image `haute app build --push` publishes, `<registry>/<name>:<short commit>` from `[deploy.container] registry` (refused, naming it, when empty), the project's name in lower case and the commit `git rev-parse --short HEAD` names in the project (refused when git names none), and `push_image` builds it, pushes it (`_docker_push`) and answers the reference by digest the registry holds for it (`_docker_repo_digest`, the container module's, read from what `docker image inspect` reports, refused when no digest names that repository). `create_app` serves a release, each graph's source file placed in the release so the pipeline imports the bundle's utility code, every request, websocket and the lifespan running with the release folder installed as the project (`ProjectContext.at(release_dir)` through the outermost `ProjectContextMiddleware`) and the page from the `static_dir` given or Haute's own; `resolve_release` resolves the project inside its own `project_scope` for the project folder, whoever calls it; its quotes are kept behind a `StoreGate` (`src/haute/_workbench_app_store.py`) over the `store` it is given, a `StoreLocation` (dev's, on the analyst's machine), a resolver of one (`hosted_store`: the environment `ENVIRONMENT_ENV` names, which the release must declare, at the database the host's variables locate, through `resolve_store`, and none while no environment is named, nothing of the store's loaded) or none, the gate opening the book through `open_book` for the release's form and pipeline in the store's environment, SQL schema and sign-in, tried once as the app is made, a closed gate logged and never raised, and its book closed in the app's lifespan; given a `local_principal`, `LocalTrustedHostMiddleware` with `DEFAULT_TRUSTED_HOSTS` is installed outside every other middleware, refusing (400) a request, `GET /health` included, for any other host or carrying forwarded metadata before it is signed in (a hosted app takes its front's forwarded headers); a middleware signs in every request but `GET /health` (the `local_principal` given, else, for `azure-container-apps`, the `EASY_AUTH_NAME` or `EASY_AUTH_ID` header) and answers 401 without one, worded for a release with no host, 403 to a write `_cross_site` judges another site's (its `sec-fetch-site` not in `_SAME_SITE`, or, without one, its `origin` not the host), and 401 naming `EASY_AUTH_PRINCIPAL` when `may_edit` cannot tell whether the principal may change quotes (a release's `edit_role` held, through `easy_auth_roles`, or the local principal unless `local_reader`), keeping the answer as the request's `can_edit`; `GET /api/app/release` (the release without its environments, the principal, `quotes`, the gate's state as `src/haute/_workbench_app_store.py::StoreGate.state` checks it on a worker thread, and whether the principal may change quotes), `GET /api/app/form` (the form and its revision), `POST /api/app/import` (an Import run on the quote typed, Control flow 40: 403 to one who may only read quotes, the body read by `src/haute/_workbench_app_quotes.py::app_body` within the larger of the quote's limit and `MAX_IMPORT_FILE_TEXT` with `_IMPORT_BODY_HEADROOM`, a `WorkbenchAppImportRequest`, 409 for another form revision or release, an MTA named as its `entry` read as its price reads it (`src/haute/_workbench_app_quotes.py::change_priced`), then `run_import` on the release's form and the request that prices the quote (`src/haute/_workbench_versions.py::entry_request`) off the event loop, each connection resolved by `create_app`'s `sources`, `hosted_source` on the host's variables unless `haute app serve` gives the project's `src/haute/_workbench_import.py::project_source`; an `ImportRefusedError` 422 with its message, an `ImportSourceError` 422 so too for `haute app serve`, else recorded as an incident, `src/haute/_failure_answers.py::record_incident` with event import_failed, its words in the log alone, and answered 502 naming the incident) and `POST /api/app/price` (the body read within the deployed `/quote` route's limit, `deploy_quote_request_body_limit_bytes`, through `read_limited_json_body` before it is parsed: 413 past it, 400 for a malformed length and 422 for a body that is not JSON or not a `WorkbenchAppPriceRequest`; 409 for another form revision or release, 503 with the gate's refusal while it is closed (the gate's `book` on a worker thread, the answer its `QuoteStoreClosedError`'s `detail`), a change the body names (`entry`) taken through `src/haute/_workbench_app_quotes.py::change_priced`, or a test quote's, which the app does not keep, given its `previous`, else `price_values`: 422 for an empty quote, else the request through `src/haute/_workbench_versions.py::entry_request`, which holds the version it changes and is never answered, the answer saying what the sheets send (`quote_request`), priced and charged through `src/haute/_workbench_change.py`, an MTA compared on the other rates when the page asks, after its own price and in the time left (`in_time`, which answers with what the job has given by the limit, `_SoFar`, and refuses the pricing only where the entry itself has no price by then), a cancellation run through no pipeline: each pricing admitted through `admit_deploy_execution` and scored through `score_graph` as a `QuoteRequest` of one, its admission kept past the scoring, through making its document (`src/haute/_workbench_output.py::priced_document`), all in the app's own pricing pool, and released there, bounded by `PRICE_TIMEOUT_SECONDS`, within which `_in_time` begins none of an entry's pricings that would likely end past it, so an MTA dated before too many to price again is answered with its premium to be typed, each going by the premiums the app knows of its release (one `KnownPremiums` for its life, of what `tables_taken` says), a save and the price of a quote as a database holds it by their own pricing's alone: the pool's threads and a bounded semaphore of its places are both sized by `int_env(PRICING_WORKERS_ENV, PRICING_WORKERS)` when the app is made, a place taken without waiting before the pricing is handed to the pool and given back by the pricing's own completion, never the request's, so one past its timeout keeps its place until it ends, 503 with `Retry-After: BUSY_RETRY_SECONDS` at once when no place is free, the pool shut down without waiting in the app's lifespan; 504 past the timeout, and any other failure as `answer_app_pricing_failure` says it (`haute._failure_answers`), as the deployed pricing API answers one: memory refused or run out 507 and a public contract error 422 in their words, and anything else, the pipeline failing on the quote, 500 pricing_failed, a fixed sentence naming an incident (its `incident` too), the failure and its traceback logged under it, never its text; `price_values` answers a `Pricing`, its tables through `priced_tables`, the request its sheets send through `to_json_safe`, the rows it holds of each table with inputs and outputs (`rows_held`) and the document, which a save keeps), its assets, `no_such_route` (an address under `/api` that no route takes, a JSON 404) and, registered last, `page` (every other address: `APP_PAGE` from the app's own build, `_STATIC`, `src/haute/static/app/`, 503 while it is not built); and the quote routes of `quote_router` over the gate, mounted whatever it holds. |
| `src/haute/_workbench_app_editing.py` | Who is editing each quote: `EDIT_LEASE_SECONDS` (180, several times the page's 30-second renewal, as a browser runs a hidden tab's timers about once a minute), `EditHeldError` (someone else holds the quote, named) and `EditLeases` (the app process's leases, on a clock it is given, `time.monotonic` unless a test gives one, under a lock, each quote held by one editor through their pages' sessions, each lapsing on its own, and the writes of theirs being made: `editor`, who holds a quote now; `take`, held by the editor's session for another lease when free, lapsed or already theirs, else who else holds it, lapsed leases dropped as one is taken; `release`, one session let go, the quote its editor's while another of their sessions holds it; `writing`, the quote held for a write's actor from its check to its end, `EditHeldError` when someone else holds it, so no one takes it in between). Kept in memory, so right for one process; a save over a moved version is refused whatever the leases say. |
| `src/haute/_workbench_app_quotes.py` | The app's quote routes: `QuoteApp` (the release's id and sheets' revision, its form, the `StoreGate`, its `Pricer`, which answers a `Pricing`, and its `EditLeases`, `editing`), `POST /quotes/{reference}/{option}/edit` (`take_editing`: the quote held by the session, `WorkbenchAppEditing`, of the editor asking, `_editor`, once the store has it, 404 otherwise, answered as a `WorkbenchAppEditingResponse` with the lease's length, refused 409 by `_being_edited` naming who else holds it, error code quote_being_edited with its `editor`) and `.../edit/release` (`release_editing`, that session let go by whoever asks, answered with no editor), every save, change and note made under `_writing` (`EditLeases.writing`, after a save's replay and release checks and around its pricing and its write), refused while anyone but its actor holds the quote, `quote_model` (an `AppQuote` as a `WorkbenchAppQuote`, its details by column name and its source's label), `policy_model` (a `src/haute/_quote_store/_policy_list.py::PolicyRow` as a `WorkbenchAppPolicyRow`), `quote_router` (under `/api/app`, a quote named by its reference and option, the reference URL-encoded: the Quotes page's list of references (`GET /policies`, `list_policies`, the book's `policies`); everything under one (`GET /policies/{reference}`, `open_policy`, the book's `policy`, each entry its `quote_model` with its kind, its steps, `_step_model`, and how many checks it fails); the impact report's quotes (`GET /quotes`, `list_quotes`, the book's `page`); create (a creation repeated with its key answered first, through `replayed`; then 409 for another sheets' revision or release through `_drawn_for`; then `create`, unpriced, with the reference and the source the body names, whether a renewal `continues` it among them); open (`read`); save (a save repeated with its key answered first, through `replayed`, before the release is checked or anything priced; then `_drawn_for`; the values as the write keeps them, the book's `written` at the one instant `now` gives, 422 when nothing is typed on a new quote (`quote_request` with `_app_set_cells` untyped, the cells of the form's reference among them, the app's details and the quote's name, so they decide what the sheets show but are no typing); unpriced as it is, else its values' types checked through `input_rows` before they are priced again through the `Pricer`, a change's on the book's `previous`, the `Pricing`'s document kept as `PricedOutputs`); the changes through `change` (`assignee`, `archive`, `restore`, `final`, `reopen`, `bind`, `action` and `undo`, each answering with the quote as its own transaction left it, the last three, whose bodies name an operation key, answered first through `replayed` when that key's write landed); Amend, opened (`GET .../amend`, `open_to_amend`: the book's `amending`, each row of a many-row table naming the stored row it is and `leaves` the labels of the changes at quote it leaves out of date) and made (`POST .../amend`, `amend`: one repeated with its key answered first through `replayed`, then `_drawn_for`, then, under `_writing`, the book's `amendment`, at the one instant that stamps it; its details priced as amended and then as stored through `_amendment_priced`, as a quote's and never as a change's, which answers why where they have no price and raises a 503 of the pricer's on; then the book's `amend` with both and the `answer` sent, answered as the quote `opened` or as the `check` it is asked about first, its charges through `_changed` and nothing written); the note (no version); the export of a quote (`export`, a `WorkbenchAppQuoteExport`, its Export's `component` id and the `version` it was read at: the quote read through `src/haute/_quote_store/_book.py::QuoteBook.read_to_export`, refused 409 quote_not_ready while it is a draft, its workbook written by `src/haute/_workbench_export.py::quote_export` from what the store holds of it (`src/haute/_quote_store/_rows.py::stored_inputs`), its outputs and the release that priced it, `ExportRefusedError` 422, then `src/haute/_quote_store/_book.py::QuoteBook.record_export`, answered as the workbook's bytes with `src/haute/_workbench_export.py::attachment`; anyone signed in, as anyone may read the quote); all the database holds of a quote (`GET .../held`, `held`: the book's, in the form's tables and in each `table` the query names, which another app's form has beside, a `WorkbenchAppHeldQuote`, `held_model`, read by no page) and a quote so held priced (`POST /held/price`, `price_held`: `_drawn_for`, then the book's `opens` of it, `held_quote`, then the `Pricer`, answered through `price_answer` as the price route answers one); the activity, through `_related` for the quotes it names and `_changed` for what an amendment changed, its values as the sheets write them (`src/haute/_workbench_tables.py::sheet_cell`), one of a column the form no longer holds as text, and the people), each quote answered through `answer` (its values, its outputs, the request its values price as, through `quote_request`, the rows it holds of each table with inputs and outputs, `rows_held` of its stored rows, which its checks are made on, the rows whose value is no longer allowed, those the sheets show nothing of, and, for a save, `_moved`: the prices it keeps against those the page showed, through `response_changes` at `PRICE_TOLERANCE`, one part in a billion, the quote's identity left out of both by `_without_identity`; and `_charge_moved`, what it charges against what the page showed, money already rounded, moved by any difference at all), `change_priced` (what the price route prices for a change the app keeps: its values as the book's `written` would keep them and the book's `previous`), `app_body` (a body read within the limit given, else `deploy_quote_request_body_limit_bytes`, through `read_limited_json_body`: 413 past it, 400 for a malformed length, 422 for a body that is not JSON or not the model; the import route's too), `_editor` (the principal changing a quote, 403 to one who may only read them, before any create, save or change) `_book` (the gate's book for a use, `list` or `quote` (`src/haute/_quote_store/_book.py::StoreUse`), on a worker thread, a store that cannot be used for it answered 503 with its `QuoteStoreClosedError`'s `detail`) and `_call` (the work, given the gate's book for its use through `_book`, `list` for the list of references and the people and `quote` for every other route, on a worker thread through `run_in_threadpool` in `_answered`, run again as the store's `run_again` runs one the database ends for it; a `QuoteStoreChangedError` makes the gate check at once for that book (`src/haute/_workbench_app_store.py::StoreGate.recheck`), answered 503 with the refusal's `detail` when the tables its use needs no longer fit, else the work done once more on the book the gate opens now, and answered 503, quote_store_changed, when they changed again meanwhile; then `QuoteNotFoundError` 404, `StaleQuoteError` 409 with the quote as it is now, `QuoteNotReadyError` 409 with each field missing, `WriteSupersededError` 409 with when the write landed and who changed the quote when, `QuoteLockedError` 409, an out-of-date change's `src/haute/_quote_store/_store.py::QuoteOutOfDateError` among them, `ReferenceTakenError` 409 with the quote holding the reference, `QuoteValuesError` 422 with each cell, any other `QuoteStoreError` 422, each detail its message and error code). A store `_call` meets unreached (`src/haute/_quote_store/_store.py::unreached`) closes the gate as unreachable (`src/haute/_workbench_app_store.py::StoreGate.unreachable`, on a worker thread, as the gate may be held by a check) and is answered 503, quote_store_unreachable, logged by `logger` without the driver's text; any other statement the database refuses (a driver error holding its statement) makes the gate check at once for the book it was refused on (`src/haute/_workbench_app_store.py::StoreGate.recheck`), answered 503 with the refusal's `detail` when the tables no longer fit and raised as it was when they do; and a gate closed meanwhile (`QuoteStoreClosedError`) is answered so too. |
| `src/haute/_workbench_app_test.py` | The packaged app tested before any host sees it (Control flow 39): `sqlite_store` and `server_store` (a store of the release form's tables made for the run alone, by `_made` and `_script`, a server's database made and dropped, its first connection, `_reached`, asked again every `SERVER_POLL_SECONDS` (2) for up to `SERVER_READY_SECONDS` (120) while the server refuses it), `served` (the release's app on loopback through uvicorn, signed in as `PRINCIPAL`), `run_app_test` (the store opened, then each test quote through `_quote_run`: made, priced, saved, opened again, marked final and exported by each of `cells_exports`; one holding haute_previous or saying it is anything but new (`_is_a_change`) through `_change_run`: priced and charged as the run's second option on the version it holds, `_shown_charge` what the test quote is held to, nothing of it saved), `AppTestReport` and `AppTestError`. |
| `src/haute/_workbench_app_store.py` | The app's quote store as it stands: `StoreGate` (over an opener, which `src/haute/_workbench_app.py::create_app` makes from the store it is given and the release: `book(use)` answers the open `QuoteBook` while the tables `use` needs fit (`src/haute/_quote_store/_book.py::QuoteBook.unfit`), else raises `QuoteStoreClosedError` naming its misfits (`_refusal_for`); a book that opens with misfits is kept for the uses that fit and the opener called again for the others, as for a store that could not be used, at most once every `RECHECK_SECONDS`, 10 on its `clock`, a request in between raising the last check's refusal, one check at a time under its lock; a check that opens the book opens it for every use that fits, logging its misfits (quote_store_misfits) and, once nothing is wrong after something was, quote_store_opened, one raising a `QuoteStoreError` (the store's own refusals, a location that cannot be resolved and a server not reached among them, each keeping its error code and differences) or a driver's error before any statement (`unreached`, closed as quote_store_unreachable) closes it with that refusal, through `_closed_by`, and any other error is raised as it was; `recheck(seen, use)` closes the book and checks at once, answering the refusal of `use` or None, given the book a request saw fail (`seen`) answering instead what another request's check made of it since, a book it opened judged for `use` and a refusal it found answered, so one slow check answers them all; `unreachable` closes it as quote_store_unreachable (`UNREACHABLE`), its next check due after the bound; `state` what the release route answers, the whole store as one quote's use checks it, which a rollout reads; `close` closes the book); `QuoteStoreClosedError` (a `WorkbenchError` carrying the refusal's `code`, message, `differences`, `misfits` and `environment`, its `detail` what a route answers it with, each misfit as its table, column and problem); and `no_environment`, the opener of an app started with no environment named, its refusal `NO_ENVIRONMENT`, naming `ENVIRONMENT_ENV`. It answers no request itself, and imports the store's modules only as it checks. |
| `src/haute/_quote_store/__init__.py` | The quote store's surface: `open_book` (the book of an environment's database holding a form's tables as far as its catalogue does, the misfits `open_engine` names and the environment kept on the book, in a SQL schema and signed in as a `SignIn` says, opened through `open_engine`, a database not reached naming named_by, `HOST_VARIABLES` unless given), `offline_plan` and `render_sql` (the SQL Haute writes) with their `Plan` and `Step`, `open_engine`, `StoreMisfit`, `StoreUse`, `store_url`, `HOST_VARIABLES`, `StoreLocation`, `SignIn`, `resolve_store` and `connected_store`; the book's `QuoteBook` with `AppQuote`, `OpenQuote`, `PricedOutputs`, `Source`, `QuotePage`, `Policy`, `ActivityEntry`, `RelatedQuote` and `QuoteActivity`; an amendment's `AmendmentAnswer` and `AmendmentCheck`; the Quotes page's list, `PolicyPage`, `PolicyRow` and `PolicyEntry` with `PolicyFilter`, `PolicyStatus` and `PolicySort`; `input_rows`, `details_of`, `with_details`, `without_app_details`, `as_written`, `check_reference` and `identity_label`; and the errors `QuoteStoreError`, `QuoteStoreChangedError`, `QuoteStoreMismatchError`, `QuoteNotFoundError`, `StaleQuoteError`, `QuoteLockedError` and its `QuoteOutOfDateError`, `QuoteNotReadyError`, `WriteSupersededError`, `ReferenceTakenError`, `QuoteValuesError` with its `MisfitCell`s, `QuoteStoreEnvironmentError` and `QuoteStoreUnreachableError`. Imported where a store is used, never on the scorer's import path. |
| `src/haute/_quote_store/_schema.py` | The store's tables, derived from the form: `store_schema` (a `StoreSchema` in one `MetaData` of the SQL schema it is given: a `StoredTable` for each of the form's tables in the schema's order, found by `by_name` and `details`, and Haute's `ACTIVITY_TABLE`), each table through `_stored` (the form's name, its columns the form's in order, its inputs then its outputs, each typed through `_TYPES` (`column_type` for one type), the identity bounded by `REFERENCE_LENGTH` and a Text index by `INDEX_TEXT_LENGTH` and `INDEX_TEXT_UTF16_LENGTH`, the quote_details columns whose length is known bounded through `_BOUNDED_DETAILS` and those it sets on every write, `_SET_DETAILS`, never null, every other column of the project's nullable, a many-row table's index NOT NULL; the store's own columns, `STORE_COLUMNS`, on quote_details, one added since the first release taking a null and change_date and change_from_inception null on a new quote, which `is_store_column` tells from the form's by a table's and a column's name; `fits_an_index`, whether a Text index's column takes a text on one engine, SQL Server counting its UTF-16 code units and any other its characters; the identity, with the index in a many-row table, the primary key, and every table but quote_details referring by it to its quote's row; each constraint and index named by `_named` from the table's name when the table is made, which nothing looks up afterwards, so a store whose names an earlier Haute made from ids opens and saves as it did) and `_activity_table` (haute_activity: a row for each thing done to a quote, its operation key unique, indexed by the quote); `structure` (what of the form decides the tables, each table and column under the `key` it is planned by, its name in the form: each table's name and rows and each column's name, type and whether it is the index, whatever its block, what a plan is made between); `with_kept_columns` (the schema on a database whose tables hold the columns given, kept as `held`, the store-only ones of a table whose rows carry them, `carries_kept`, read and written with its rows, `kept`); `UtcDateTime`, a moment held in UTC on every engine, DATETIME2(6) on SQL Server; the types pinned on SQL Server, so offline SQL renders as the connected engine's does: text of any length NVARCHAR(max) (`_text`), a Decimal FLOAT(53) (`_double`), a Date DATE (`_date`), and the identity and Haute's other exactly compared texts NVARCHAR of twice their length under `EXACT_COLLATION` (`_exact`); haute_activity's activity_id an identity column, which takes a value with no grant of its own; the type `Stage` and `LOCKED_STAGES`; the bounds `PRINCIPAL_LENGTH`, `RELEASE_LENGTH`, `STAGE_LENGTH`, `RELATION_LENGTH`, `ACTION_LENGTH`, `OPERATION_LENGTH` and `NAME_LENGTH`. |
| `src/haute/_quote_store/_migrate.py` | The SQL Haute writes for the people who own a store's database: `offline_plan` (the plan from one form's tables to another's, or to a form's from none, with no database) and `plan` (pure: the `Plan` from the form's structure to the structure the tables have, an earlier form's or a database's catalogue read into one by `src/haute/_quote_store/_compare.py`, given the quotes holding values in each table and column `wanted_counts` names, or none, by key, through `_plan` and `_plan_columns`, a count a counted plan needs and was not given a fault, `_count`, and, for a provider, its `name_problems` among the refusals: what the form removed kept (`keep table`, `keep column`), each type or rows change a step whatever it holds, a column moved between a table's blocks none (`retype column`, `reshape table`), a change of quote_details' types, or of the identity's in any table, refused, as the store's types are never changed in place, a change of the index's type a `reshape table` step, its note saying the index changes the key the rows are held by, never an ALTER, whether the plan is made from an earlier form or from a catalogue, and a change of how the index gets its values none, a table or column taking a removed one's name refused, a many-row table's index paired by its `index` flag with the earlier structure's index of the table whatever their names, before any column is matched by its name, so its rename is a `rename column` step and never an added column beside a kept one and its old name is free for a new column, its rename onto a name another earlier column holds refused with every change of the table, so the columns a swap moved are never retyped by their names, and a column added under a name a refused rename keeps (`staying`) refused, and, from none, `activity`, haute_activity made; each `Step` a `StepKind`), `_emit` (the plan's DDL through Alembic's `Operations`, offline, each step in the store's SQL schema: each rename in two phases through `_named`'s temporary names, tables before columns, then what is made, each table as Alembic makes it, a retype in place through `_retype_in_place` (how each value becomes the new type, and the condition finding one the engine would change with no error, given by `_conversion` for the two types and the engine: another once converted and back, or a text not written as the store would write it; before the change `_stop_at_change`, a statement of its own that holds the table and stops the script at such a value; a note alone where `never_converts`, a number or a True/false to or from a day; `converted` says the same of one value, for a quote read as it will be once the script has run, refusing one the script stops at; the type before the database's own name for it, sql_type, where the plan was made from a catalogue, else the store's for the earlier form's, `_structure_column`; the column's nullability kept, the catalogue's `nullable` where read from one, else nullable, as SQL Server's ALTER COLUMN restates it), a reshape's note (`_reshape_note`) and a kept table's or column's commented DROP (`_removed_note`), haute_activity last when the plan makes it; `_column`) and `render_sql` (a plan as the SQL the people who own a database run: Alembic's offline rendering in the dialect `PROVIDER_DIALECTS` gives the provider, every value written in, each name in the SQL schema given, the whole of it one transaction, `_SCRIPT_TRANSACTIONS`, SQL Server's in one batch under XACT_ABORT and a TRY ... CATCH rolling back an error sp_rename raises and goes on from; headed by each refusal (`Not written`) and each of the plan's `notes` (`Not changed here`); a retype as the engine's ALTER in place, PostgreSQL's USING what `_conversion` gives, a cast to a text of any length for a text, since one to VARCHAR(n) cuts a longer value short where the column's type refuses it, by way of INTEGER between a number and True/false, and a day written year first whatever the server's setting, with a note that a value which does not convert, or which the new type would change, stops it, and on SQLite a note alone; a change of rows and each name too long for the engine as a note, each line of a note its own comment (`_commented`), so no name ends one, and each note on a table or column a counted plan counted quotes in saying how many, `held`; a kept table or column as its DROP commented out, naming the table as the script's renames leave it; nothing of Haute's beyond the tables). A plan made from an earlier form notes that it cannot say which of Haute's own columns the database is missing (`HAUTE_COLUMNS_NOTE`), since both forms are read with quote_details as this Haute makes it. |
| `src/haute/_quote_store/_providers.py` | The engines the store runs on: `PROVIDERS`, each a `Provider` (its SQLAlchemy dialect and driver, the longest name it keeps whole and whether that counts bytes, what an Entra ID token is asked for, the distributions its driver needs in a release's image): `sqlite`, `sqlserver` through mssql-python, whose wheels carry ODBC Driver 18, and `postgresql` through psycopg; `provider_of` (a URL's provider, a dialect the store does not run on or a driver its provider does not connect through refused); `server_url` (a server's database as a URL holding no sign-in: on SQL Server an mssql+mssqlpython URL of the host and port `_sqlserver_address` reads from the server as its clients take it, the database and Encrypt=yes; on PostgreSQL the host, its port and the database); `SignIn` (`managed-identity`, `service-principal`, `password` or `entra`, with what each reads, its secret never shown, and its `credential` from azure-identity for an Entra ID sign-in, `ENTRA_SIGN_INS`: `entra`'s the analyst's own `InteractiveBrowserCredential`, made once for the process by `_analyst_credential`, so a sign-in in the browser is asked for once); `connect_hook` (SQLAlchemy's do_connect hook signing each new connection in: on SQL Server any sign-in the connection string holds taken out through `_without`, then an Entra ID token asked of the credential as the connection is made, packed by `_access_token` into `SQL_COPT_SS_ACCESS_TOKEN`, or the user and password added; on PostgreSQL the role and the token or password as its connect arguments) and `make_server_engine` (an engine with that hook and pool_pre_ping, its connections at `READ COMMITTED` whatever the database's default, so a transaction that waited for a row reads what was committed meanwhile, and given their deadlines by `deadline_hook`: on PostgreSQL libpq's connect_timeout and tcp_user_timeout and the server's statement_timeout in `options`, after any options the URL holds; on SQL Server the driver's `SQL_ATTR_LOGIN_TIMEOUT` merged into the attrs_before the sign-in also fills, and its client-side query timeout set on each connection made (`_statement_deadline`), and what SQLAlchemy takes for a lost connection put right (`_connection_lost`: one never made is not one, and one SQL Server ended as a statement ran is, but one found dead as it is checked before use is left to be replaced); `CONNECT_TIMEOUT_SECONDS` 10, `STATEMENT_TIMEOUT_SECONDS` 30, and the pool's wait `POOL_TIMEOUT_SECONDS` 10; an INSERT of many rows sent `INSERT_ROWS` at a time, 100, since for more SQL Server reads all of quote_details to find their quote); `name_problems` (each name longer than a provider keeps whole, PostgreSQL's 63 bytes); `lacking` (which of the privileges named, each on a table of a SQL schema, the sign-in on a connection lacks: asked together, of SQL Server through HAS_PERMS_BY_NAME and of PostgreSQL through has_table_privilege, one statement for as many as `_ASKED_AT_ONCE` (under SQL Server's 2,100 bound values), each name quoted by `_quoted` in the SQL schema; none on SQLite); `hiding` (the SQL schema of the store by its name where the sign-in may not be shown every table in it, as SQL Server hides one it may do nothing to from a sign-in with neither `VIEW_DEFINITION` nor SELECT on the whole schema); and `missing_privileges` (each a started app's sign-in lacks on the store's tables, `_privileges`: quote_details read, written and changed, the form's other tables read, written, changed and emptied, as an amendment changes a row where it is, and haute_activity read and written; when given the tables the database holds, only theirs, as PostgreSQL refuses the question of a table it does not hold and SQL Server answers it as not held). |
| `src/haute/_quote_store/_rows.py` | A quote's values as the store's rows and back: `input_rows` (each input table's rows of its inputs from the values through `quote_request_rows`, so without what the quote leaves out (Control flow 32), and a many-row table's rows keep in a numbered index their numbers on the sheet and in a typed one or one of values their values, each value read by `json_value` as a request is, the identity on every row; an MTA's, given the inputs of the version it changes, its `policy`, those with what is typed on it, through `src/haute/_workbench_versions.py::mta_rows`; any value its column's type does not hold refused as one `QuoteValuesError` naming each `MisfitCell` by its table's and column's labels, `_label`), `output_rows` (each table of outputs alone's rows from the pricing's document, a value that is not finite null through `_finite`, the identity on every row, a numbered index numbered in the pricing's order, `numbered_value`, and any other holding the answer's values), `with_outputs` (Key types), `with_charges` (the rows, transaction_details' given the premium and the fee it charges and their total, each null where it cannot be worked out, and all of them for a quote without charges, as one unpriced), `rendered_outputs` (the stored outputs rendered as the pricing rendered them, through `prune_document` and `priced_tables`: an input table's key and outputs for each stored row holding an output value, a one-row table's outputs from its row, a table of outputs alone's rows; an amount typed on the entry, which the pipeline fills on others, `_unread`, no output of it) and `cells` (the stored rows' inputs as the sheets' values through `_row_cells` and `src/haute/_workbench_tables.py::sheet_cell`: one of the column's allowed values as it is written, else an Integer its digits, a Decimal the shortest text that reads back as it, a Date its ISO text and true a tick, and null and false no cell, but on an MTA or a cancellation (`changes_policy`), and with `whole`, as the cells one is made of are read, false a cell of its own; an amount the pipeline filled no cell, though an input holds it; a many-row table's rows a numbered index's at their places, a gap a blank row and a row whose index is no number after them, and any other's as they come; a preset row whose value is no longer allowed left out and named, all through `sheet_rows`; and *keyed*, each row of a many-row table naming the stored row it is in `ROW_KEY`, `$row`, by `row_key`), `in_sheet_order` (a table's rows in the order of its index, its sheet's, through `src/haute/_workbench_tables.py::index_order`, those whose value says nothing of it after the rest and by that value, so one order however a database sorts text: what each of these is given, so none sorts them), `sheet_numbered` (the stored rows with each of a numbered table under its number on the sheet, `src/haute/_workbench_tables.py::rows_numbered`, whatever key it was stored under and however far apart those are), `sheet_places` (the number on the sheet of each row `input_rows` makes, by table), `with_hidden_defaults` (those values as a quote opens with them: each cell of a one-row input table but the quote's details whose column the quote leaves out for those values (`visibility`) and that the store holds null (`_stored`; false is an unticked box) holding the default `starting_value` gives it, set through `_with_cells`, all together when the visibility they give is the one before, else one at a time in the schema's order, each changing the visibility left out), `opened` (the values a quote's rows open with: `cells` and then those defaults), `unshown_rows` (each stored row of a numbered table that those values are a blank line for, all that was typed in it having been its index, before that was numbered, or in columns made outputs since: named by its number, with what it is stored under where that is another), and `version_inputs` (the inputs of a version of a policy as a request holds them under `src/haute/_workbench_form.py::PREVIOUS_KEY`: of transaction_details what the entry is and nothing typed of its charge, through `pipeline_tables`, and of every table every row stored, a numbered one's under its number on the sheet (`sheet_numbered`), none left out for the sheets' sake and no default filled in, text that says nothing null, a date its ISO text and a whole number itself, through `_sent`), and `stored_inputs` (all a quote holds in its tables' inputs, whatever its sheets show, typed so too: the details the store keeps alone and what it charges among them, a many-row table's rows in its index's order, of a numbered one those holding anything of the form's, typed or priced (`_of_the_form`); an Export of it writes that, and no pricing reads it), with the types `Values`, `Rows` and `PricedTables`. |
| `src/haute/_quote_store/_store.py` | The store's database: `store_url` (a SQLite path as a SQLAlchemy URL); `make_engine` (on a server, `make_server_engine` signed in as the `SignIn` given; on SQLite, SQLAlchemy's recipe for pysqlite: the driver's own transactions turned off as each connection is made, `PRAGMA foreign_keys=ON` and `PRAGMA journal_mode=DELETE` on it, a mode other than `delete` refused as `QuoteStoreError`, so a file left in write-ahead logging is put back to a rollback journal and one another connection holds that way is refused before anything is written; BEGIN on each transaction's start, BEGIN IMMEDIATE on one `writing` begins, which marks it `_WRITE`; its `lower` that of any alphabet, `_lower`, as a server database's is; a SQLite older than `SQLITE_MINIMUM` refused); `writing` (a write transaction, committed when its block ends and rolled back when it raises, DDL with it); `rerun_asked` (a statement's transaction the database ended as one it asks to be run again: a deadlock's victim or a serialization failure, SQLSTATE 40001, or PostgreSQL's deadlock, 40P01, read from psycopg's `sqlstate` or mssql-python's name for it, which SQL Server's catalogue reads become beside DDL) `run_again` (a piece of work run again after each of `RERUN_WAITS` while it raises what it is asked to run again for, a transaction that is `rerun_asked` unless told otherwise; any other error raised at once, and the last once they are spent), through which the app does everything it asks of the store; and `read_store` (a read that writes nothing, on a fresh connection, run again so while it is `rerun_asked` or a `CatalogueMovedError`, a `CatalogueMovedError` (`CATALOGUE_MOVED`) raised once the runs again are spent, never the database's last error, which a reader would take for a refusal), through which every read of the catalogue runs; `unreached` (a driver's error raised before any statement: a connection a server refused or never made; or Microsoft Entra ID refusing a sign-in's token as a connection is made, `_entra_refused`, a credential that cannot sign in or a browser sign-in left or cancelled; or a database that stopped answering: a statement ended at its deadline, `past_deadline`, PostgreSQL's SQLSTATE 57014 or mssql-python's `Timeout expired`, or SQLAlchemy's pool TimeoutError) and `reaching` (such an error from a server said as a `QuoteStoreUnreachableError` naming what places the database and signs it in, named_by, the host's variables (`HOST_VARIABLES`) unless given, the driver's own text, which names where the database is and who signs in, dropped); `open_engine` (an engine on an environment's database, signed in as it is given, holding the form's tables in its SQL schema as its own catalogue holds them, read for the form's tables and haute_activity, through `read_store`, by `src/haute/_quote_store/_catalogue.py::read_columns`, what the book later finds them changed from, and then `::read_catalogue`, so that a change between the two is one it finds, and judged by `_catalogue_misfits`, each misfit a `StoreMisfit` (its table, its column when it is one, its problem, the privilege lacking when that is it, and its text), answered beside the engine and never refused, the book refusing the uses that need them (`store_mismatch` writes the refusal of a use's misfits, `QuoteStoreMismatchError` carrying them, their texts as `differences`, and the environment): each table and column the store uses there, of its kind and holding every value the store's type holds (`src/haute/_quote_store/_catalogue.py::capacity_problems`), taking a null where the store's does and none where it does not, numbered by the database where the store's is, on SQL Server each exact text under the collation its type pins (`::column_problems`), each constraint of the store's own Table held by what it constrains whatever its name, its primary key, each unique constraint or unique index and each foreign key with its columns, its referred table, columns and SQL schema, a constraint of any other class a fault raised, never passed, and an index that is not unique no difference (`::table_problems`), and every other column of those tables taking a null; then each privilege `missing_privileges` finds the sign-in lacks on the tables the catalogue holds, a table it does not hold being missing and its privileges never asked, and VIEW DEFINITION on the SQL schema where that is `hiding` tables from it; refused otherwise as a `QuoteStoreMismatchError` naming each difference and what resolves it, `_resolve`: changing the tables in SQL, from the SQL the schema pane writes, in every environment alike; and on SQLite a store the app could read and not write to refused as a `QuoteStoreReadOnlyError` naming its file, by `_refuse_unwritable`: the database's header written as it stands and rolled back, which needs the file and the folder its rollback journal is made in); the errors `QuoteStoreError` and its `QuoteNotFoundError`, `StaleQuoteError`, `QuoteLockedError` and its `QuoteOutOfDateError`, `QuoteNotReadyError` (with `missing`), `WriteSupersededError` (with `landed_at`, `changed_by` and `changed_at`), `ReferenceTakenError` (with the quote holding the reference), `QuoteValuesError` (with its `MisfitCell`s), `QuoteStoreEnvironmentError` (an environment, a location or a sign-in that cannot be resolved), its `QuoteStoreUnreachableError`, `QuoteStoreChangedError` (a table whose rows carry kept values no longer holding the columns it held as the store opened, raised before anything is written), `QuoteStoreReadOnlyError` and `QuoteStoreMismatchError` (with its `differences`), and `QuoteNotOpenedError` (a quote of another app's store that this app's form does not open, naming tables and columns and no value) |
| `src/haute/_quote_store/_catalogue.py` | A database's tables as the store finds them: `read_catalogue` (through SQLAlchemy's Inspector on a connection, every table's columns, primary key, unique constraints, indexes and foreign keys read together by its multi-table reads, on SQL Server, whose dialect reports a unique constraint as the unique index backing it alone, unique constraints read from those indexes, so a server takes a statement or a few for the schema rather than several for each table, the tables of a SQL schema it is given, those named or all it holds, so an incomplete table of the form's is compared rather than taken for missing, each a `CatalogueTable` of its `CatalogueColumn`s (name, kind by `kind_of`, the first of `_KINDS` its type is, its type as the database names it through `_type_name`, a type it cannot render by its kind, whether it takes a null, its collation, its `Capacity` by `capacity_of`, the same function the store's own type is read by on the engine, and `numbered`: an identity column on PostgreSQL and SQL Server, on SQLite the rowid alias a sole primary-key column declared INTEGER is in a table with a rowid, read from `PRAGMA table_xinfo` and `PRAGMA index_list`, a key held by an index of its own being none; made from what the Inspector reflects by `_column`), its primary key's columns, each set of columns held unique by a unique constraint or by a unique index on columns that filters no rows (`_unconditionally_unique`), and each foreign key a `CatalogueReference`, its referred schema None where it is the schema read (`_ReferredSchema`: reading no schema, one a dialect leaves unsaid is the table a bare name reaches, the store's own, as PostgreSQL reads every table its search path finds; reading a named schema, as SQL Server's catalogue spells it (`_spelled`: it compares identifiers under the database's collation), one PostgreSQL leaves unsaid is the other schema on its search path to_regclass finds the bare name in, and one another dialect leaves unsaid a fault); with `count`, through `_counted`, a count refused for naming a table or column the database no longer holds (`names_missing`: SQLSTATE 42P01 or 42703 from psycopg, SQL Server's 42S02 or 42S22 by mssql-python's names for them, SQLite's own words), each name the catalogue's a moment before, a `CatalogueMovedError`, as DDL beside the read leaves it, whatever the catalogue holds by the time anything looks again, and any other refusal raised as it is, every table holding both columns of the quote's identity, as the database names them (`StoreIdentity`, read from its keys and foreign keys by `Catalogue.identity`), counted together, `counting_statement` joining each table's one-row aggregate (`_quote_counts`, its numbers written into the SQL, never bound, under SQL Server's 2,100 bound values) into one statement, `_batches` splitting a form wider than `COUNTED_AT_ONCE` values (under PostgreSQL's 1,664 columns to a select) or of more than `TABLES_AT_ONCE` tables (under SQLite's 64 tables to a join) into a statement for each batch, None where a table lacks either identity column, the quotes holding a row in it and a value in each column, quotes not rows, every quote's in the identity's), a `Catalogue` holding names, kinds and counts alone, never a value; `read_columns` (the columns alone of the tables named, by table, uncounted and on SQLite none said to be numbered: a statement or two for all of them on a server, what a store asks before each read or write of a quote's rows); `column_problems` (each way a column differs from the store's, by kind, `type` (another kind or, `capacity_problems`, holding less), `collation`, `null` or `numbered`, and what follows its name in a message) and `table_problems` (each constraint of the store's Table the database does not hold, `key` for its primary key and each unique set, `refers` for each foreign key), which the app's check and the comparison share. |
| `src/haute/_quote_store/_compare.py` | The schema pane's Compare: `read_store_catalogue` (the store's tables of the database at a `StoreLocation` with their counts, under its sign-in, nothing written, through `read_store`: through `_reading_engine`, a SQLite file opened read only, never made where it is missing nor its journal changed; a server not reached said by `reaching`, with `_WAKING`, a database that pauses when idle refusing the first connection while it wakes, and any other refusal of the database's said as a `QuoteStoreEnvironmentError` naming the location's named_by, never what the driver said) and `compare` (a form holding quote_details against a `Catalogue`, on a provider, pure: each of the form's tables the database's of its name; within a table each column the database's of its name, else one the analyst paired (`Rename`, a pairing that no longer applies left out of what is answered), the identity never renamed, and, before any column is matched by its name, a many-row table's index paired without the analyst with the database's primary-key column after the identity, marked renamed while their names differ, no other column of either matching it by name, never among the analyst's pairings answered (`Comparison.renames`), the primary key compared (`table_problems`) with the found key's names read through the pairings; the database's tables read into the structure a `plan` is made from, each column typed as the form's type its kind is held as (`FORM_TYPES`), else its kind, and a column holding less than the store's type (`column_problems`) typed by the database's name for it, so the plan retypes it, with the database's type name, sql_type, and a many-row table one whose primary key holds a column besides the identity, through `_match_table` and `_live_column` (each column's type, the database's name for it and whether it takes a null); each table of the store's (holding both columns of the identity as the database names them, `StoreIdentity`) and each column of the form's tables the form does not have an `Extra` and planned under a `database:` id, the store's own columns never extras; the counts given to the plan unless a table or column was read uncounted, a table lacking an identity column marked `UNCOUNTED` so its notes say why its quotes were not counted; each `Difference` by the form's table and column names (`missing`, `renamed`, `type`, `rows`, and, noted in the SQL as no statement changes them, `null`, `key`, `refers`, `collation` and `store`, the store's own columns and haute_activity's, through `_Matcher`, but one of those missing that takes a null, which is an `add column` step of the plan and of the additions, and no note), haute_activity missing a difference of no table that the plan makes; a `Comparison` of the differences, extras, the pairings taken and the plan, which `matches` while there is no difference); `_dialect`, a dialect with no driver loaded, what a type's collation is read from. |
| `src/haute/_quote_store/_environment.py` | Where a quote store is: for a hosted app `resolve_store` (the environment named, one of those declared, else a `QuoteStoreEnvironmentError` naming those that are; its database from the host's variables through `_given`, `STORE_URL_ENV` or the parts `STORE_SERVER_ENV`, `STORE_DATABASE_ENV` and `STORE_SCHEMA_ENV`, both refused and neither refused; a provider of `FILE_PROVIDERS` taking its file's path from `STORE_DATABASE_ENV` through `store_url`, or a URL of its own provider that its engine can open, naming no server, port or sign-in (`_file_location_url`), and no server or schema; a server provider of `PROVIDERS` taking `STORE_SERVER_ENV` and `STORE_DATABASE_ENV`, or a URL, and optionally the schema), `StoreLocation` (the environment, the database's URL and the SQL schema, which its `repr` leaves out, the sign-in, `SignIn`, and named_by, what places it and signs it in as a database not reached is said, `HOST_VARIABLES` for a host's), no message naming a server, a database or a URL; on the analyst's machine `connected_store` (an environment the project declares at the database its connection names, the connection lookup: the environment declared, else naming those that are; `connections.toml` holding a connection of its name and of its provider; a file's path from the project root through `store_url`, a server's URL by `server_url` and its schema, a server or database left empty refused naming the key, `_filled`; named_by the connection and the variables its sign-in reads); on a server, a URL given whole checked through `_server_location_url` (no sign-in in it, by `src/haute/_credential_security.py::validate_credential_free_uri` and, in its query's connection-string attributes or an ODBC string's, `_ODBC_SIGN_IN`; its provider's dialect and driver, `provider_of`), the parts made a URL by `server_url`, and the sign-in read by `_sign_in` from the variables the environment names, as a connection's is, through `_read_sign_in`, one holding nothing refused naming it, `_HELD`, and, for a connection, `.env`. |
| `src/haute/_quote_store/_book.py` | The underwriter app's book of quotes: `QuoteBook` over a store's engine and the `StoreSchema` of one form, written by an app running the Haute version it was opened for: `now` (the clock, read once in the route before a save is priced), `managed` (the details the app sets on a save of a quote at an instant by an actor: the identity, what it is, the assignee, archived and stage as the quote has them, when it was made and by whom and its name from its row, a change's policy dates as the version it changes has them, a renewal ticked as one where its term was made with Renew (`renewal_details`), and of transaction_details what its type is and what that is not typed in empty, when it was changed and by whom, each date the UTC date of its time through `_day`, and the Haute version), `written` (values as a save keeps and prices them, by the price route and by `save` alike: `managed` over them through `as_written`, a cancellation's every input but its own of transaction_details as it holds it, through `as_version`, which gives an MTA and a cancellation theirs of the version as either is made, refused through `_refuse_unplaced` for a change of a version holding a row the form no longer allows, whose own would be priced and kept without it, as an alternative of an MTA of one is), `_made` (the same for a new quote, by what it is, a `_Made`, an MTA's with the inputs of the version it changes, which its rows are made by, as a save's are by those of its request, `_request`), `get` (the quote's quote_details row through `_get` and `_quote`, with who marked it final, kept once bound, who bound or actioned it (`locked_by`) and who archived it, each with when, from its newest `finalised`, `bound`, `actioned` and `archived` activity rows, `_last`, and what the versions of its term, and of the terms before and after it, `_policies`, say of it: the option bound, the current one, the first day the term before does not cover, the option bound in the next, and whether a change at quote is out of date, `_out_of_date`), `read` (an `OpenQuote`: the quote, its rows, its values and its outputs read together through `_open`, `_rows`, the one read of a quote's rows, which puts them `in_sheet_order`, and `cells`, a numbered table's rows and outputs under their numbers on the sheet (`src/haute/_quote_store/_rows.py::sheet_numbered`), as the checks a quote fails name them, `_failed`, read again when its version moved during the read, `READS` times at most), `previous` (the version of the policy a change is made of, as a request holds it, `_version_held`: its inputs, `_inputs_of`, `version_inputs` of the store's rows of it, and what its term was charged for each entry up to it (`_made_entries`, `_term_charges`: what one dated before others moved a later one's charge by on that one's line, and the full-term premiums the last one made was saved with, each as its save's charge says, `src/haute/_quote_store/_history.py::read_by_date`), with every version of the term where the change is an MTA dated before one of them on the day the values given say, or its own (`src/haute/_workbench_change.py::dated_before`), so that it reads the same once that change is actioned, read again when its contents moved during the read, and refused for a new quote and one out of date), `page` (the quotes not archived, of the *stages* named or of all, newest saved first and a page at a time, with the next page's cursor, read again while a row and its term's versions disagree, `_Policies.agree`, `READS` times at most), `policies` (the Quotes page's list, `src/haute/_quote_store/_policy_list.py::policy_page` on the store's day, `_today`, read again while it answers none, `READS` times at most), `policy` (a `Policy`: everything under a reference, its row and each entry's place and number through `src/haute/_quote_store/_policy_list.py::policy_standings`, the entries whole, the steps of each, `src/haute/_quote_store/_history.py::policy_steps`, from which `_locked_as` says who bound or actioned one and when, and the references renewed from it, read again while the options and versions its last statement finds under the reference are not those its first did, `READS` times at most, so that what is read between is of the one set of entries), `activity` (a `QuoteActivity`: the quote's haute_activity rows in order, the quote it was made from and those made from it), `people`, `replayed` (the quote a write's operation key wrote, read whole, through `_replayed`, when that write landed: any but a creation the quote has moved on from since refused as `WriteSupersededError`, the key of another person, quote or kind of write refused), `create` (through `_insert`: made from another, the option 1 row of its source's reference held first, `_hold`, then its key looked up, then `_made_of`: the term it is of, its source's for one under its source, the next for a renewal that `continues` it and 1 for any other; an alternative refused once an option of the term is bound, a renewal of any but the current version once there is one, and one that continues once the next term has a bound option, `QuoteLockedError` naming it, and a change through `_change_of`, refused of any but the current version, of contents its window was not filled from and of one holding a row the form no longer allows, then `_refuse_misdated`, when what was keyed of what it is or charges fails a check; an alternative, a change (`UNDER_SOURCE`) and a renewal that continues (`Source.under`) under its source's reference and the next option, `_next_option`; any other quote under the reference keyed, checked by `check_reference` and refused by `_refuse_taken`, before the source is held, while an entry under it is not archived, and option 1, or, where all are, `_next_option`, that reference held and asked of again; an archived source whose reference was taken since makes nothing under it (`_taken_since`); its quote_details row at version 1 with the store's own columns, its input rows and its `created` activity row through `_record`; a key repeated answering the quote it made as it stands, and a creation that lost a race to its own key's or the reference's first write, an `IntegrityError` or `_refuse_taken`'s `ReferenceTakenError` alike, looking its key up again through `replayed` and answered so when its own copy made the quote), `save` (in one write transaction, the rows made for the tables as they are (`_as_priced`), a change out of date refused, then, through `_put`, one compare-and-swap on the quote's row over its version, a draft or a change at quote (`EDITED_STAGES`) not archived, moving the version and the content version on with when and by whom it was saved and the release that priced it, a new quote's charges worked out from the rows (`src/haute/_workbench_change.py::work_out`), every other table's rows deleted and inserted again through `_replace_rows` (an input table's rows `input_rows` given their outputs by `with_outputs`, one row each, a table of outputs alone's `output_rows`), the outputs from `PricedOutputs` or none unpriced, and the `saved` activity row, answering the quote as written; a swap that moved no row looks the key up again and only then says why through `_refuse_change`: gone, moved on (`StaleQuoteError` naming who did what and when, `_DONE`), archived, final, bound, actioned or closed, `_refuse_closed`), `assign`, `archive` (a draft, a final or a closed quote or a change at quote), `restore` (refused through `_refuse_restore` while another quote has the reference, or for a change of a version undone since), `archive_reference` (every entry of a reference not archived, `open_entries`, while the versions of all under it still come to the one it was listed with, `PolicyRow.version`, else a `StaleQuoteError`, in one transaction: only a draft, any closed ones with it) and `restore_reference` (the entries named, at the versions they were archived at, in one transaction, each held to `_refuse_restore` and all made from the one quote), both, as every change of a quote but a save, through `_swap`, one compare-and-swap with its activity row, `_set_validation` (a new quote's rows, each save's and those of an amendment given a new price read back in their transaction and quote_details' validation passed column set to whether `_failed` finds nothing, the one check `finalise` and `action` make), `finalise` (a draft priced on the running release passing every check of its form, `_refuse_unready` through `_failed`: `quote_checks` on the quote's stored rows, the input columns `visibility` hides for its values as `cells` reads them left unchecked, each failing check said by `check_text`, else `QuoteNotReadyError`) `reopen` (a final or a closed quote back to draft, given a reason), `record_outcome` (a quote closed as an `Outcome`, given a reason: declined, a draft or a final one, or not taken up, a final one; `_get` reads who closed it, when and why into `closed_by`, `closed_at` and `closed_reason` from its newest activity row of that name), `bind` (a final quote made bound, under an operation key, refused through `_refuse_bind` when another option of its term is bound, the term before has none bound or covers its inception (`src/haute/_workbench_form.py::first_day_after`), its dates are missing or cover no day (`src/haute/_workbench_form.py::last_day`), or it holds no amounts from its last save, its `TOTAL_CHARGED` or the `charge` of that save, or of an amendment since that gave it a new price, empty, `_charge_of_last_save`), `action` (a change at quote made actioned, under an operation key, refused while out of date, `_refuse_out_of_date`, or as marking final is) and `undo` (a bound quote back to final, or an actioned change to quote, given a reason, under an operation key, refused through `_refuse_undo` naming the first change made of it not archived, else the first entry of the next term not archived, else the first in use of a reference it was renewed to, `_renewed_to`, `_resting`, its row of the history keeping every row it held, `_whole`, through `src/haute/_quote_store/_held.py::all_held`), each one compare-and-swap through `_change` with its activity row, every write of a quote the store keeps, a save and a note among them, in a transaction of `_changing`, which first holds the reference's option 1 row through `_hold`, and, for an alternative, a renewal, a Bind and a Restore, before it the one of the reference this one was renewed from; where each entry of a reference comes from, `_origins`, worked out from the source and relation of each: the option that took the reference, its `start`, and what its own term and that quote were renewed from; what the quote rests on as a renewal, `_renewals`, is those two, and while either is a change undone since, it goes no further (`_refuse_undone`); `_change`, given an operation key, a rule or both, then looking the key up and making the rule's check of the quote as it then is; the versions of each term of a reference and where its entries come from read by a statement of their own, `_policies` (a `_Policies`), an entry whose reference another has taken given none of the versions, which are the other's; `amending` (an `Amending`: the quote read `keyed`, each row of a many-row table naming its stored row, refused through `_refuse_amend` unless it is final, or bound, what its term stands at and, by the book's clock, within the days the form gives of its `locked_at`, and the label of each change at quote made of it and in date), `amendment` (an `Amendment` of a version, nothing written: the quote and its rows, what `src/haute/_quote_store/_amend.py::amended` works out from the sheets sent and those rows (`work`), the rows no longer on the form (`dropped`), and the quote's cells as stored and as amended, to price as a save would keep them; refused when the quote moved on or takes none, `_amendment`, or leaves a bound one with policy dates it could not have been bound with, or moves them once the next term is bound, `_refuse_redated` by `_misdated`, which `_refuse_bind` asks too) and `amend` (the same worked out again in the write's transaction, and refused, `_refuse_amendment`, when its changes are not those the route priced; what they do to the price (`src/haute/_quote_store/_amend_check.py::checked`, each pricing through `_repriced` as a write of it whole would hold it) answered with nothing written until its `AmendmentAnswer` answers it; then, while the quote is final or bound (`AMENDED_STAGES`), either written whole through `_put` with the release that priced it, a final one held once more to what marking it final asks, or, the price kept, `_write_changes`, one compare-and-swap on the quote's row moving its version, its content version, its modified date and by whom and the Haute version alone, and each table's changes through `src/haute/_quote_store/_amend.py::write`; and the `amended` activity row with its day, its reason, for a new price its `charge`, its release and every row the quote held before it (`_whole`, as an undo's), and what it changed, kept and failed as JSON), `set_note` (the handover note on the row with who wrote it and when, moving no version, so it never conflicts; nothing written where the quote has it by the same person already; refused on an archived quote), `read_to_export` and `record_export` (an `exported` activity row by who exported the quote, with the version exported and the release that priced it, moving no version, in a write transaction refused when the quote has moved past the version it was read at for the export, `StaleQuoteError`; both refused through `_refuse_export` for a draft, `QuoteNotReadyError`, and a change at quote that could not be actioned as it stands) and `close`; every read of a quote's rows, `_rows`, and every write that makes them from none it read, a save and a creation, first finding through `_check_tables` that each of the store's tables holds the columns it held as the store opened, each of the type it was (`src/haute/_quote_store/_schema.py::with_kept_columns`' `held`), once in its transaction, whose connection carries `_TABLES_CHECKED` from then, else refused as `QuoteStoreChangedError`; a quote name past `NAME_LENGTH` refused through `_check_name`; `details_of`, `with_details`, `without_app_details` (the quote_details cells the app sets taken out of what a page sends, unread) and `as_written` (values as a write keeps and prices them, the app's details set over them); `identity_label` (a reference and option as the app shows them, `ABC-1/2`); `check_reference` (a keyed reference trimmed, in NFC, 1 to `REFERENCE_LENGTH` characters, no `/`, no control or format character, and not `.` or `..`, refused saying why; two references are one only when they are the same, case included); the types `Relation`, `Action`, `Source`, `PricedOutputs`, `AppQuote` (its `label`, its `title`, `src/haute/_quote_store/_policy_list.py::entry_title`, and `priced`), `OpenQuote`, `QuotePage`, `Policy`, `RenewedTo`, `ActivityEntry`, `RelatedQuote`, `QuoteActivity`, `Amending` and `Amendment`; `STAGES`, `EDITED_STAGES`, `AMENDED_STAGES`, `PAGE_SIZE`, `MAX_PAGE_SIZE`, `MAX_PEOPLE`. |
| `src/haute/_quote_store/_history.py` | The history of a policy's entries: `policy_steps` (the `EntryStep`s of each entry of a reference, by its option, read by two statements, one of the store's transaction_details and one, `_done`, of haute_activity, each step in order but a save another follows before anything else; each entry's through `_steps`, a row begun by each `StepAction` at the stage `_LEFT_AT` gives, an amendment's at the stage of the row before it, a save writing over the row it finds, and a last one as the entry stands where its history leaves it at another stage or says nothing; its `Premium` what its tables hold or, where a save or an amendment has written over that since, what the charge of the write it held says, `_worked_out`; what is charged differing, on an option, from its step before, and on a change by its own charge, added to what the version it changes had it at when it was made, `_as_of` its content version, not known where that one's history begins later); `kept_charge` (what a save worked out, as the history keeps it), `read_charge` (the same read back, what this release does not know of it passed over, its notices worked out again, `notices_of`, and text it cannot read logged and None) and `read_by_date` (the premium of the term an MTA was made in, in the order of its dates, each line a `KeptPremium`, read back by itself as a refund goes by it, None where the history does not say).  |
| `src/haute/_quote_store/_held.py` | All a quote holds in the store's database, whatever form reads it. For the history, before a write that leaves none of it: `dropped_tables` (the tables of the database that keep quotes and are none of the form's, by the catalogue as it stands, each a `DroppedTable` with what it calls a quote's reference and option; refused, `_not_kept`, naming it, where the sign-in may not read one, `src/haute/_quote_store/_providers.py::lacking`, or may not be shown every one there is, `src/haute/_quote_store/_providers.py::hiding`) and `all_held` (every row the quote holds, by table, with every column the database holds, each value as JSON holds it; `_rows_of` reads a table's in one statement, as a write between two could take off a row the first had read). For another app, a `HeldQuote` (`src/haute/_quote_store/_book.py::QuoteBook.held`): the engine the database is on, its `HeldTables`, the quote's rows and the version of the policy it changes. `held_tables` (the catalogue of the form's tables and of each table asked for that the database holds, whatever the case of its name; and each whose rows cannot be given, with why: the sign-in may not read it, or may not be shown whether there is one, or the table holds the reference in no column that can be told), `held_rows` (the quote's rows in those, but for the columns the store keeps for itself, `src/haute/_quote_store/_schema.py::is_store_column`, and those of a kind no store writes, outside `src/haute/_quote_store/_schema.py::KEPT_TYPES`). `opened_by` (what one so given holds on the sheets of another form, and the version it changes, as its store would open them once the SQL exported to bring its database to that form had run) goes by `_Script`: that export's own plan of the tables given on their own engine (`src/haute/_quote_store/_compare.py::additions_plan`, described by `src/haute/_quote_store/_review.py::review_plan`), and each of its steps done to a row, a column added holding nothing, an index renamed holding what it did under its old name, one retyped what `src/haute/_quote_store/_migrate.py::converted` makes of it, and any other what it held. A difference of the comparison that no step of its kind puts right, `_PUTS_RIGHT`, is left to be done by hand; where the script keys a table by another of its columns the tables are compared again by that key, `_keyed`, since the old one stays beside it, a column like any other. A quote with rows in a table so left, or in one the database lacks, or whose rows in one are not given, or holding a value the script stops at (no key, or one held twice or longer than the key's column takes on that engine, `src/haute/_quote_store/_schema.py::fits_an_index`, where it keys a table by another of its columns), is refused, and so is every quote where the release renames the quote's reference, as any table of the database that keeps quotes can stop that, a `src/haute/_quote_store/_store.py::QuoteNotOpenedError`. Then `src/haute/_quote_store/_rows.py::opened` and, for each version, `src/haute/_quote_store/_rows.py::version_inputs`. |
| `src/haute/_quote_store/_policy_list.py` | The Quotes page's list, worked out in the database from quote_details alone, whether a change cancels from inception read from the store's own change_from_inception there, each statement reading the table once and joining it to nothing: `policy_page` (a `PolicyPage`, chosen with its counts and its cursor by one statement, and its rows read by a second, each asking a SQL Server whose reads lock for the whole table (`_ONE_MOMENT`), or None when an entry of one was changed or made between the two, by what its entries' versions come to: the references at any of the `PolicyFilter`s asked for, a `PolicyStatus` or `archived`, each once, matching every word of a search in one entry, `_matches` (whatever its case, what is typed put in small letters by the database as what is held is, and on SQL Server the two compared under `_SEARCH_COLLATION`, which knows the letters its usual collation passes over; each character as it is typed, `_WILDCARDS`, a reference, a name, an insured or a broker; `ABC-1/2`, `_REFERENCE_OPTION`, that option alone), with an entry in progress an assignee has when given, in a `PolicySort`'s order from a cursor, `_after`, with the count at each status in the list as narrowed and of the actor's own work), `policy_standings` (one reference as the list shows it and each entry's `Standing`, its version and whether it leads), both through `_entries` (every entry with its term, `term_of`, 1 where the column is null, its kind, the option bound and the current one of its term, its place, 1 for the leading entry, whether it is in progress, its version, and the status it would give its reference, cancelled from when its term's cancellation is actioned, by window functions over the reference and the term) and `_policy_row` (a `PolicyRow`, its entries in progress each a `PolicyEntry`); `entry_title` (an entry's name, else its insured, else its label); `cursor_of` and `read_cursor` (a page's cursor, holding its sort keys as the database made them, refused when it is not one a list gave); `POLICY_FILTERS` and `POLICY_STATUSES`. |
| `src/haute/_quote_store/_amend.py` | What an amendment changes: `amended` (from the rows a quote's tables store and the values its sheets send back, an `Amended`: the changes as the history keeps them, the cells the quote leaves out that hold a value (`cleared`), which one written whole loses, a `TableWrites` for each table changed, each row those leave `numbered`, known by its line and no more by what its index held before it was numbered, and whether every priced row stays the row it was (`keeps`), as the price kept needs; quote_details' own through `_details`, what the app sets, the quote's name and, on one made with Renew, that it is a renewal taken as it was opened; Haute's columns of transaction_details, none of them typed on a quote, as they are stored, through `_transaction`; every other table's through a `_Comparison`, `one_row` or `many_rows`, each sheet row the stored row `_matched` says it is, a cell changed when its text is not what it opened with and its value not the one stored, one the quote leaves out for the values sent no change and its rules unchecked, one it left out before and no longer does checked as a changed one; a row naming no stored row or one another names, a changed value breaking a rule of its column (`refuse_broken`) and nothing changed at all refused) and `write` (a table's `TableWrites` made on a connection, a statement for each kind: the rows taken off, the cells changed, the rows moved to another index in an order in which each index is free by then, `_in_order`, one of a ring of them by way of a `_spare` one, and the rows added). |
| `src/haute/_quote_store/_amend_check.py` | What an amendment does to its quote's price, and what is asked before it is made: `checked` (of the quote's rows as they are held, as they would be amended and as they are stored, each a `PricedRows`, by table with the checks they fail, or why it has no price: an `AmendmentCheck`, refused where there is no way to make it; the premium and the fee compared as Haute rounded them, `_moved`, and the checks the changes break, `_broken`, row by row, against the quote as stored, or as held while that has no price), and `AmendmentCheck` (`charges`, `fails`, `problem`, the `ways` it can be made, each an `AmendmentWay`, `change` or `keep`, and `confirm`, a SHA-256 of those and the changes, but of `problem` only whether there is one, as its words are said anew each time; its `way`, the one to take: with no `AmendmentAnswer` its first where there is nothing to ask, with one the way it chose where that answers this check, else none). |
| `src/haute/_workbench_form.py` | The form's canonical shape and its text as one document, which the release ships and the quote store keeps; the form folder's files are read and written by the folder module (`_workbench_folder.py`, Control flow 16 and 19), which builds and takes these models: the pydantic models `FormSpec`, `FormSchema`, `SchemaTable`, `SchemaColumn` (its `options_source` an `OptionsSource`, the `file` and `column` of the params file its `options` were read from, None for none, or for values typed in, which only an older form holds, and its `index`, the `IndexKind` of a many-row table's index, `numbered`, `typed` or `values`, an index of values giving the table a row for each of its allowed values), `Page` (its widgets held inside its `width` by an after-validator), `Section` (its `collapse` a `SectionCollapse`, `never`, `open` or `closed`, `never` by default, and its `description`, `""` by default; its widgets held inside its height by an after-validator), `TableInputWidget`, `CollectionWidget` (its `spacers` held in order and within its fields by an after-validator, and its `column_looks` checked as a Table's are, `_check_column_looks` serving both), `ChartWidget`, `HeadingWidget`, `ImportWidget` (every field but `show_when` written, its `source`'s too; its `source` by `format` a `CsvImport`, an `ExcelImport`, its `header_row` 1 to `HEADER_ROW_MAX` (100), a `SqlImport`, whose `parameters` are `QueryParameter`s, each name an identifier (`PARAMETER_NAME`) held once by an after-validator, or an `HttpImport` (its `connection`, its `method`, GET or POST, its `path`, its `parameters` as a query's, held once so too, and `rows`, the dotted path to its answer's rows); its `mode`, an `ImportMode`; its `column_names`, `ColumnName`s, each column once and each name not blank, none without a `table`, held by an after-validator; and its `lookup`, a `FieldRef` or none), `ExportWidget` (every field but `show_when` written, its `target`'s too; its `tables` held once each and its `target` by `format` a `CsvExport` or an `ExcelExport`, each a `_FileExport` with its `file_name`, `headers` and `values`, an `ExcelCellsExport`, its `file_name`, its `values` (an `ExportValues`, `formatted` unless given, so a file without it reads as before), its `cells`, each an `ExportCell` (`table`, `column`, `sheet`, `cell`, `label_cell`, empty for no label, `label`, the text written there, blank, as it is unless given, for the column's name, `empty_text`, the text written in place of an empty value, blank, as it is unless given, for none, and `true_false`, a `TrueFalseText`, its `true` and `false` texts, written in place of TRUE and FALSE while its column is True/false, None for TRUE and FALSE), and its `blocks`, each an `ExportBlock` (`table`, its `columns` by name in order, `sheet`, `cell`, the block's top-left corner, `header`, an `ExportHeader`: `labels`, `names` or `none`, `true_false`, a `TrueFalseText` for every True/false column it writes, None for TRUE and FALSE, and `column_texts`, none unless given, each an `ExportColumnText`: a column's own `label`, heading it in place of what `header` gives it, and its `empty_text`, as a cell's, each blank unless given, by its `column`; the Export's after-validator refuses, through `_check_column_texts`, one for a column the block does not hold, a second for one column and one whose texts are both blank), an Export to which exports no `tables`, held by an after-validator; an Export writes a file alone, a CSV, an Excel workbook of a sheet per table or one of cells; a cell's address and sheet name are not checked there, as the form is saved with its problems), `FieldRef`, `ShowWhen`, `ConditionGroup`, `Condition`, `RowTest`, `RowsCondition`, `RowCount` and `RowTotal` (every field written, unknown fields refused, a condition's kind told by its fields through `_condition_kind`), `ConditionTest` (a condition's sixteen tests), `DAYS_MAX` (the most days a Date's test against another Date adds or takes away, 36,500), `CountTest` (a count's or a total's six), `TotalKind` (a total's four), `Match` (how many of a `show_when`'s or a group's conditions must hold: `all`, `any` or at least a whole number of them), `ChartType` and `ChartLegend` (how a Chart draws, and where its legend sits), `HeadingSize` and `HeadingAlign` (how large a Heading's text is, and where it sits across its width), `column_label` (a column's label as the sheets label it, its `label`, else its name made readable as `readableName` makes it), Haute's quote_details table (`QUOTE_DETAILS_NAME`, `details_columns`, each column's name and type in order, the quote's reference under the form's name before `QUOTE_DETAILS_AFTER_REFERENCE`, whose names are Haute's (`QUOTE_DETAILS_FIXED_NAMES`), `managed_details`, the columns the app sets, the reference among them, and `QUOTE_DETAILS_STORE_ONLY`, those of them no request holds (the stage, the assignee, whether archived, when and by whom the quote was last changed and the Haute version), every other quote_details column in every request whatever the sheets hide, the three transaction types an entry has (`TransactionType`, `TRANSACTION_TYPES`, and `entry_type`, what a transaction type cell says an entry is, `quote` for none and None for any other text), `HAUTE_TABLES` (the two that are Haute's), `entry_details` (the one row every rule on what an entry is reads: quote_details' with the columns of transaction_details saying it, `ENTRY_NAMES`, over it, whether a table's row comes alone or in a list) and `details_home` (which of the two holds a detail), `cancels` (whether a quote's rows are a cancellation's, whose every input but its own of transaction_details is as the version it cancels holds it), `changes_policy` (whether they are an MTA's or a cancellation's, whose cells say which boxes are unticked), `CHANGE_DETAILS`, the columns saying what a change is, each a `ChangeDetail`: the types it is typed on and the rules it takes, `typed_on` (the types an underwriter types a column of Haute's own tables on, none for one the pipeline or Haute fills and None for one that says neither what a change is nor what an entry charges), `untyped_inputs` (those typed on some type and not this one, which are empty on it), `worked_out` (whether Haute works a column out from the rest, which no request holds), `request_inputs` (a table's inputs a request holds), `kept_whole` (whether a table is Haute's own, held whole whatever the sheets hide), `locked_inputs` (the inputs that take no typing on a type: those typed on others alone, and those it takes from the version it changes, `VERSION_DETAILS` on an MTA, every one but those of transaction_details on a cancellation), `renewal_details` (what the app sets on every entry of a term made with Renew: `IS_RENEWAL` ticked), `CHANGE_NAMES` (what a message calls each), `details_rules` (the rules a column of quote_details, or one saying what an entry is, takes in the form and its file, refused by `_check_details_rules`), `quote_details_table` and `transaction_table`, `with_own_tables`, a form holding Haute's two tables first, each added when it has none, `QUOTE_DETAILS_RETIRED`, the columns an earlier Haute made that it makes no more, `FormSpec`'s before-validator `_brings_quote_details_up_to_date` bringing a table as an earlier Haute wrote it to today's by name, each column renamed, the retired dropped, those held kept with what the project gave them, the missing added and all in today's order, a column of another name left after them, and two of one name the whole left as it was, for the checks to refuse, the caller's data left as it was, and `_check_quote_details`, which `FormSpec` runs on any table of its id or name, refusing with `QUOTE_DETAILS_REFUSAL` another table under the name, its structure changed (a key, an index or a column giving its rows included), or a rule (allowed values from a params file included) or a default on a column the app sets, or one outside its own on a column of transaction_details saying what a change is, refused), the quote's identity on every other table (`identity_columns` and `identity_names`, of the name the form gives the quote's reference: `FormSpec.reference`, quote_details' first column's, `DEFAULT_REFERENCE` until renamed, and `raw_reference` in a form as data, quote_details' first column whatever its name but one of Haute's own, so a reference under a retired name is refused by `reference_problem`, never taken for an earlier Haute's form and renamed quote_reference; `QUOTE_OPTION` keeps its name; `led_by`, the reference's name when a block read alone leads with the identity, a bare Text column and quote_option; `table_reference`; `reference_problem`, why a name cannot be the reference's, Haute's, the store's own (`STORE_OWN_NAMES`) and the two an earlier Haute's quote_details held, which a form drops (`QUOTE_DETAILS_RETIRED`, valid_until and currency), refused whatever their case; `FormSpec`'s after-validator `_names_the_reference_once`, refusing a table led by the identity under another name; `FormSpec`'s before-validator `_gives_every_table_the_quote_identity` gives each table but quote_details the two at the head of its first block, its inputs, or its outputs while its inputs hold none of its own, taking them from the head of its other block where an edit left them, unless it holds a column of either name in either block, the caller's data left as it was; `holds_identity`, whether a table's first block's first two columns are the identity as Haute makes them, a column of either name elsewhere or changed being the table's own; `identity_clashes`, each table's own column under either name, said with what resolves it, which deploy's form check and so `haute app build` refuse), `WorkbenchFormError`, `FormDocument` (a form with its folder's revision and its `repairs`, what reading it grew), `blank_form` (one blank sheet, sheet_0001 "Sheet 1", `BLANK_SHEET_WIDTH` (1280) wide, holding one section, section_0001 "Section 1", `BLANK_SECTION_HEIGHT` (560) tall, named after the project, its schema Haute's two tables alone, quote_details and transaction_details), `FormSpec`'s before-validator `_gives_each_part_an_id`, which gives a sheet, a section and a component that hold no id, as a file or a release holds them, one from its sheet's name, its section's title and its name (a sheet named br_coverages, its section br_coverages/Cover and that section's component layers br_coverages/Cover/layers), keeping an id the editor gave and the caller's data as it was, `sheet_name` (a sheet's title made its file's name: lower case, each run of characters other than ASCII letters and digits one underscore, none at either end, `SHEET_NAME_MAX` (64) at most), a component's `name` (required: the builder's, which the editor gives it as it adds or copies it, `nextWidgetName` and `copyName`, and changes in its panel; the folder module refuses one that is not an identifier, one Windows keeps or another component's whatever its case), `render_form` (the form as one document's text: every field but a sheet's, a section's and a component's id, indented; what a release ships and the quote store keeps) and `form_revision` (the content hash of that text's bytes, a release's and a stored form's revision). What a quote changes: `PREVIOUS_KEY` (the one spelling of a request's key for it, haute_previous), `POLICY_DATES` (the inception and the expiry date), `CoverEnds` (when cover ends, from which a form's `last_day` is the last day a policy covers), `AmendDays` (for how many days after it is bound a quote can be amended, `AMEND_DAYS`, 30, unless a form says), `TermEntry` (what one entry of a policy's term charged, an MTA dated before others by each day it runs from: its `option`, that day, `from` in a file, and its `premium_charged` and `fee_charged`, both or neither), `PreviousVersion` (its `inputs` by table, held as a browser holds them, a whole number past 2^53 as text, and its term's `charges` up to it; no other key taken), `ChangedVersion` (the same as a request holds it, with the `versions` an MTA dated before another is priced on, each a `MadeVersion`: its `option`, the day it took effect, whether its premium was typed over and its `inputs`), `rating_date` (the day whose rates price an entry, by its `entry_details`), `from_inception` (whether an entry's details cancel its policy from inception) and `as_dated` (such details taking effect then, whatever date came with them), `HeldSample` (the sample as a view holds it: its `values` and the `previous` version it changes, or none) and `without_sample` (a form with neither, as a release ships it). |
| `src/haute/_workbench_transaction.py` | What each entry of the quotes is and charges, as every form's transaction_details holds it (specs/workbench/high-level.md, What each entry charges), read as data and by name, so the form's models can import it: `ENTRY_COLUMNS`, the columns saying what an entry is, which lead the table, each its name and type, `ENTRY_NAMES` and `ENTRY_OPTIONS`, the values Haute gives one (rates_basis alone, `RATES_BASES`), which no project's file holds; `CHARGE_NAMES`, the eight that hold what it charges, and `CHARGE_TYPED_ON`, the entries an underwriter types each on, none for one the pipeline or Haute fills; `WORKED_OUT`, the three Haute works out; `MONEY`, the amounts among them, which show their numbers as the premium does, by `SHOWN_AS`, to `AMOUNT_DECIMALS` places until the project gives it any; `HAUTE_INPUTS` and `HAUTE_NAMES`, the columns every form's table holds, none of which the quote's reference or a column of the project's own can take; `priced_on` (the columns the pipeline fills on an entry of a kind, each of which it must give a value), `unread_on` (those whose answer is dropped on one) and `raw_transaction`, the table as a form holds it from what a project's file says, Haute's columns first in each block and the project's own after them. |
| `src/haute/_workbench_folder.py` | The form folder: the form as the files of the pipeline folder's `workbench/` (Control flow 16 and 19). Its files' names, `INDEX_FILE` (`form.json`), `SCHEMA_DIR`, `SHEETS_DIR`, `SAMPLE_DIR` and `COMPONENTS_DIR`, and the folder format, `FOLDER_VERSION` (3); `_ref` (a `table.column` reference as the form holds it, by the two names, a name the schema does not hold kept as written). Writing: `folder_name_problems` (a table name that is no identifier, one Windows keeps or another table's whatever its case; a column name that is no identifier or its table's twice whatever its case; a sheet title that makes no name, a reserved one or another sheet's; two sections of one title on a sheet; a component name that is no identifier, one Windows keeps or another component's whatever its case; a file's path past `PATH_MAX` (240) characters; and each name the quote store cannot keep, `store_name_problems`), `FormFolderNameError` (each in `problems`, which the save answers 422), `folder_files` (every file of a form by its path from the folder, as bytes: the index, a schema file per table, `schema/quote_details.json` and `schema/transaction_details.json` each holding only what the project sets on Haute's table, the second the project's own columns too (`_transaction_file`), a sheet file per sheet (`_sheet_file`: its title, width and Show when, and each section's title, height, Show when and placements, each component by its name with its `x`, `y`, `w` and `h`, in the section's order, no id written), a component file per component (`_component_file`: its kind's settings, without its id, its name or its place, at `components/<its name in lower case>.json`, `_component_path`), and a sample file per input table with rows, each row's values in its table's column order and any name the table does not hold after them, kept as written, refusing an output column holding a rule only an input takes and sample rows of no input table) and `render_folder_file` (through the one printer, `src/haute/_json_files.py::render_json_bytes`: two spaces' indent, a schema file's columns one a line, quote_details' and each block's (`_schema_one_line`), a show-when condition one a line wherever its rule sits (`_a_condition`), a sheet file's placements one a line (`_a_placement`), a list or a mapping of numbers on one line, LF and a final newline). Reading: `form_folder_lock` (the form folder's `FileLock`, one per project in a process, `haute-form-locks/<hash>.lock` in the system temp folder, the hash the sha256 of the project root resolved and case-normalised), `FolderSnapshot` (`files`, `revision`), `folder_revision` (the content hash of the canonical JSON of each file's path and its bytes' content hash, sorted by path), `read_folder_unlocked` (every file read once between two listings that agree, `_READ_TRIES` (3) tries, a link or junction in the folder refused and a missing folder refused saying to restore it from version history), `read_folder` (the same under the lock), `folder_index` (the index, read first, its `version` taken before its shape so a folder of another version is refused naming it (`_check_version`); then `_check_listed`, refusing a table or sheet named twice, a `schema` that does not start with quote_details, and a schema or sheet file the index names that is missing or named other than in lower case, before any of them is parsed; then the sheet files it names, parsed; then `_check_inventory`, refusing a component placed twice, on one sheet or two, or two placed whose names differ only in case, naming the sheet files and sections, a component a sheet places whose file is missing or named other than in lower case, a component file no sheet places, a sample of no input table, and any other file neither the index nor a sheet's placements name; it answers a `FolderIndex`, the index and each sheet's file by its name, which the read builds the form from; a save takes it too before it deletes anything), `form_from_files` (the form the files hold, with what reading it grew: `folder_index` first, then each file read against its model, a key given twice refused (`_no_repeated_keys`), and the form's errors placed in the file that holds them (`_place`: an error in a component in its component file, any other in its sheet's file; a component's name and place are its sheet file's, whose model holds them to all `FormSpec` asks)) and `read_form_document` (a `FormDocument` of the folder as it is now). `unresolved_references`: each place the sheets and components name a table or column the schema does not hold, by sheet file, section and component file, the table by its name and the column as `table.column`, which `haute app build` and deploy refuse. The version the sample changes is `PREVIOUS_FILE` (`previous.json`), written while the form holds one and removed when it holds none. |
| `src/haute/_workbench_folder_files.py` | The form folder's file models (Key types): `_File` (unknown keys refused), `_derived` (a file model made from one of the form's models: its fields in its order but those dropped, each replaced one taking a name for an id, each required one losing its default), the conditions' files (`ConditionFile`, `RowTestFile`, `RowsConditionFile`, `RowCountFile`, `RowTotalFile`, `ConditionGroupFile`, `ShowWhenFile`), `QueryParameterFile`, a component's file per kind (`TableComponentFile`, `CollectionComponentFile`, `ChartComponentFile`, `HeadingComponentFile`, `TextBoxComponentFile` (its `fields` at most one `table.column`), `ImportComponentFile`, `ExportComponentFile`, discriminated by `type` as `ComponentFile`, each holding neither the component's id, its name nor its place) and their parts (`ColumnLookFile`, `SqlImportFile`, `HttpImportFile`, `ColumnNameFile`, `ExcelCellsExportFile` and `ExportCellFile`, a cell's column as `table.column` under `field`, then its `sheet`, `cell` and `label_cell`, its `label` and its `empty_text`, each left out while it is empty (one of spaces alone is kept as typed, though the export reads it as blank), and its `true_false`, left out while it is None, its blocks as the form holds them, a block's `true_false` left out so too, and its columns' own texts while it has none), `PlacementFile`, `SectionFile`, `SheetFile`, `ColumnFile`, `TransactionFile` (what a project sets on transaction_details: on Haute's columns, its `columns`, each a `TransactionColumnFile`, as `QuoteDetailsFile` does, and the project's own, its `inputs` and `outputs`, refusing a setting Haute's do not take), `TableFile` (its `inputs` and `outputs`, refusing two columns whose names are one whatever their case, in one block or across both, and on an output a rule but Required, `INPUT_ONLY`, or `index`; a column under an identity name is the table's own, a clash the form's checks name (`src/haute/_workbench_form.py`), since the identity Haute gives every table is never written), `QuoteDetailsColumnFile`, `QuoteDetailsFile` (Haute's columns in its order, each once, the settings the form refuses on a column the app sets refused here too: `DETAILS_ANY`, `DETAILS_TYPED`, `DETAILS_FIXED`), `IndexFile` (its `version` the literal 3, its `schema` the tables' names, `sheets` the sheets' file names) and `SAMPLE` (a sample file's rows, one at least); `NAME_PATTERN` (an identifier) and `PLACEMENT` (the fields a sheet file holds instead). Under type checking the derived models are `Any`, which mypy cannot follow through `create_model`. |
| `src/haute/_workbench_params.py` | The params files a column's allowed values come from: `PARAMS_FOLDER` (`params`, in the pipeline folder's `files/`), `PARAM_VALUES_LIMIT` (5,000), `ParamFileError` (a `WorkbenchError`, so a route answers it 409 with its message), `ParamFile` (`columns`, the header, and `values`), `read_param_file` (the header of a CSV directly in the params folder, named by an ordinary name ending `.csv` and checked through `ordinary_path_problem`, a hard link read as its file, and, given a column, its distinct values: decoded from its bytes as UTF-8 (a byte order mark dropped) or else Windows-1252 (Excel's "CSV (Comma delimited)" on Windows), never as a CSV reader makes them out, which replaces a byte it cannot read, then read through `pl.read_csv` as text, no schema inferred, a column name holding U+FFFD (a character an earlier save lost) refused, trimmed, blanks left out, in the order the file first gives them; refused, saying why, for a project with no pipeline folder, a name that is not a CSV in the folder, a file missing, empty, in neither encoding or not read as a CSV, and a column not in its header, holding no values or more than the limit) and `with_param_options` (a form with each input column's `options` read again from the params file its source names, an output column's left as they are, a file or column that can no longer give them raised naming the column). |
| `src/haute/_workbench_tables.py` | The workbench's tables as the pipeline holds them: the models `WorkbenchTable` (`name`, `side`, `port`, `rows`, `columns`, `key`, `null_key`, `index_kind`, `index_values`; `one_row`, `frame_schema`, `quote_dtype`, `block`, `spot`) and `WorkbenchColumn` (`name`, `type`, decimal_places, which an amount of transaction_details is rounded to as it enters the table and null for any other column; `dtype`), `COLUMN_DTYPES`, `WorkbenchTablesError`, `parse_workbench_tables` (a node's `tables` config read strictly, naming the spot that is not as the workbench gives it), `check_tables` (every port held to `is_frame_label`, unique across tables whatever its case, each name once, each column once within a table, and kept by the quote store as `store_name_problems` says: at most `STORE_NAME_LENGTH` characters, none starting haute_ but Haute's own, no table starting sqlite_ and no two columns differing only in case), `port_tables` (the tables that are ports, `WorkbenchTable.has_port`: those with a column), `quote_schema` (the schema of one quote holding tables with every column, a response's), `identity_of` (the identity's names as a node's tables hold them), `carries_identity` (whether a node's table leads with the quote's reference and option, as the table itself says, `reference`: every table but the quote's own quote_details), `request_columns` (the columns a request gives a table, the identity left to quote_details), `request_schema` (the schema of one request holding tables, of those columns), `input_tables`, what a request holds, and `output_tables` (each input table's input side and each output table's output side, in schema order, checked: Key types; the fee of transaction_details, an input, on its output side too), `pipeline_tables` (what a Workbench Input reads: `input_tables` with transaction_details holding the identity, what an entry is and the project's own inputs, nothing typed of a charge reaching a node), `allowed_values` (a column's allowed values typed as the column, as a value of it is compared with them), `sheet_cell` (a stored or requested value as the cell the sheets hold it in, one of the allowed values as it is written, false none but on the sheets of a change), `typed_cell` (what a cell of a quote's sheets says, as its column's type holds it: false for a box with nothing in it and null for any other), `cell_said` (the one rule of whether a cell, or a value a request, the store or a pipeline's answer holds, says anything: all but null and text of spaces alone, an unticked box said to be among it) and `holds_typed` (whether what it says is anything typed, which an unticked box is not), `index_values`, `null_index`, `numbered_value`, `index_number`, `index_order`, `line_numbers` (the number on its sheet of each row of a numbered table: its index's, or for one with no such number, or another row's, the next after them all), `rows_numbered` (the rows under those numbers and in their order, which is how a version of a policy is read as a change is made from it and priced against it: no sheet is laid out, so rows further apart than one takes are numbered too), `numbered_places` (those rows as the sheet has them, each at its number with a gap where the sheet had an empty row, refused as `RowGapsError` through `check_row_gaps` where the gaps are more than `MAX_NUMBERED_GAPS`: a stored quote's, a test quote's and those a change of Preview's sample opens with alike), `rows_held` (what the index holds, as JSON, of each row an entry holds of each many-row table with inputs and outputs: the rows what is priced is checked on, which neither the sheets nor the priced tables say), `key_collisions`, `typed_index_problems`, `request_key_problem`, `output_misfit`, `holds_output` and `key_text` (Key types), `preset_rows` (a table's rows as its index of values gives them, without the row of a value none of a cancellation's rows holds, one allowed since, the rule `presetRows` in `frontend/src/utils/sheetValues.ts` holds too), `unplaced_rows` (the rows of a version that a change of it would be without, each named: those whose index of values holds one the form no longer allows), `unplaced_problem` (why a change typed on the sheets is not priced from a version holding one: asked as the request of one is made (`src/haute/_workbench_versions.py::entry_request`), by which it is priced, saved, run on the canvas and kept as a test quote, and of the version an app is given; None for a version whose rows all have their places), `sample_quote` (the sample typed while building as one request holds it, a table's rows as `preset_rows` reads them and nothing while nothing but their values is typed, the defaults a new quote starts with not typing either (`_starting`, through `starting_value`, the view's `startingValue`), nor the cells it is told are untyped, the app's own details, which still decide what the sheets show, as `quoteEligible` holds in the view, each value as its column's type holds it (`_typed`: whole digits in an int column read exactly, through `int`, however large; `_record`: a typed amount rounded through `src/haute/_workbench_charge.py::rounded_amount`, and in a row of a cancellation's a box left out holding nothing, but a project's own of transaction_details, and one its cell says false holding false), the values the quote leaves out (Control flow 32) aside, quote_details' and transaction_details' held whole without what no request holds (`request_inputs`), and each table's index, through `_quoted`), `quote_request` (the request `sample_quote` reads from values typed into a form, the underwriter app's), `sheet_values` (the cells of a request's tables on the sheets of a change of it), `quote_request_rows` (that request whatever is typed, with each many-row table's rows' numbers on the sheet, which the quote store keeps in its index), `finite_document` (a priced quote's document with each value that is not finite null, pruned through `prune_document` as a response is) and `priced_tables` (that document as a pricing answers its tables, each table's rows by name, JSON-safe) and `workbench_tables`, which gathers them as a `WorkbenchTables`, the sample as it is priced (`src/haute/_workbench_versions.py::sample_request`) or, where the change it is cannot be made of its version, why alone, under `src/haute/_workbench_form.py::REFUSED_KEY`. The version a quote changes: `version_in_request` (it as a request holds it, each whole number its number columns carry as text, and no other text, read back as that number).  |
| `src/haute/_workbench_visibility.py` | Which sheets, sections, components and fields show for values typed into the sheets, and so which input columns a quote leaves out: `Visibility` (`pages`, `sections` and `widgets`, the ids of the sheets, sections and components that show, `fields`, the fields that show of the Tables and Collections that show, each a component id, a table name and a column name, `hidden`, the input columns none of them shows, each a table name and a column name, and `left_out`, those of them the quote leaves out: a project's own column of transaction_details always and one of Haute's own there never, and of the rest each the entry does not hold all the same, as `_held` says: a cancellation holds every one, an MTA those that show once each condition on which entry it is (`_which_entry`: the whole of transaction_details and the details the app sets) holds while what it reads shows, and a quote past draft those a draft of it shows), `visibility(spec, rows)` (`_showing`: everything shown, then anything whose conditions fail hidden, a section with its sheet, a component with its section and a field with its component, a field's conditions its look's `show_when`, round after round, until nothing more hides, the fields of Tables and Collections alone counting as on a component, each with its look's `show_when`, through `_entered`, since a Chart takes nothing typed and a Heading has no fields, and of those the fields that show alone, a condition on a column of `which` holding whatever is there) and `condition_fits` (whether a condition can hold as written: a `Condition`'s column in a one-row table, input or output (`_one_row_column`), an output's with no `field`, a test its type takes, the values its test takes, each one its column could hold, or, given a `field` (`_other_column`, a one-row input table's column), a test of one value with no values typed and a field of the column's type, `days` only so for a Date (`_fits`, given the other column), and never one no condition tests: a column Haute works out or makes, or the fee, which the pipeline fills on a new quote; a condition on a list's rows, `RowsCondition`, `RowCount` or `RowTotal`, on a many-row table, input or output (`_list_table`), each of its tests of a row so on a column of the table other than the index, an output table's without a `field`, and a total's column a number column other than the index and its value a number), a group holding as its `match` says (`_matches`), a list's rows passing its tests read by `_passing_rows` and a total by `_total`, a one-row table's cell read by `_first_cell`, the `rating_date` worked out as pricing works it out, and a many-row table's rows read by `_typed_rows`, the rows `preset_rows` gives, a cancellation's as a cancellation's, with anything but the index typed in them. `frontend/src/utils/sheetVisibility.ts` applies the same rules in the view, both held to `frontend/src/utils/__tests__/fixtures/sheetVisibility.json`. |
| `src/haute/_workbench_charge.py` | The sums of what an entry charges (specs/workbench/high-level.md, The sums), on amounts given to it, which nothing else adds up: `amount_places` (the decimal places of every amount in a form's table), `refund_places` (those a cancellation is made to: the table's, or as many as anything it gives back was charged to), `rounded_amount` (a number to some decimal places, half away from zero, by the number it is written as), `summed` (some amounts, exactly) and a function for each kind of entry, `quote_charges`, `mta_charges` and `cancellation_charges`, on its `Amounts` (a premium and a fee), the `Dates` of its policy's `Period` (its inception and the last day it covers), the `Change` an MTA makes to the full-term premium (the `FullTerm` before and after it, an amount or why there is none, `known` where there are both), with the two of each `LaterMta` dated after it, without it and beside it, and the `TermCharge` of each bound and actioned entry of a cancelled term, with what is typed over the premium. Each is answered as `Charges`: a `Line` for the premium and one for the fee, with what is worked out or why it cannot be and what is charged, their `total`, and the `parts` that the premium of an MTA dated before others is the sum of. Every sum is of exact fractions and rounded once, each part by itself. |
| `src/haute/_workbench_checks.py` | The checks a quote must pass to be marked final: `Check` (`kind`, a `CheckKind`: `required`, `range`, `allowed`, `validation` or `period`, its `table` and `column` by name, `passed`, `rows`, a many-row table's failing rows each by its index's value as text, none for a one-row table, and `period`, its first and last day); `quote_checks` (every check of a form on a quote's rows as the store holds them, by table name, inputs and outputs together, in the schema's order and, within a column, required, range, allowed, validation: none of an index; a one-row table one row whether or not the store holds it, a many-row table each stored row, none passing, both read as the sheets show them (`_on_sheets`: a row for each value an index allows, blank where the store has none, and none for any other value; a box not ticked unticked in a row with something typed in a column the quote does not leave out, given as `left_out`, or in one of Haute's own (`kept_whole`), and holding nothing in any other; and a numbered row with nothing typed no row, unless it holds something in the store's columns outside the form; but the checks of an output made of the rows held and no other: each, whatever its price gave it, one holding something in those columns alone, which nothing prices, and one of a value no longer allowed among them, and never the blank row of a value the store has none for); null and text of spaces alone no value, which fails Required and passes a range and allowed values; a range on a number, text read as the number it is and any other value within none (`_ranged`), so a range a form written by hand gives a Text or a Date column raises nothing; allowed values compared through `allowed_values`; a validation passing on true alone; the required, range and allowed checks of an input named in `hidden` left out, and of one an MTA or a cancellation takes from the version it changes (`src/haute/_workbench_form.py::locked_inputs`), an output's always made but on a cancellation, which nothing prices, an amount's of transaction_details Required on each entry it is charged on and no other, and the date of a cancellation from inception, its policy's own, Required alone; and before those of the column's own rules, the checks an entry has by what it is, `CHANGE_CHECKS`, whatever is hidden: that what it charges is known, left out of an MTA whose premium the pipeline left empty, which is asked for alone, that a change's date, and a cancellation's reason, in transaction_details, hold a value, and that the date is in the period from the policy's inception to the last day it covers, an end not known holding it to nothing); `check_text` (what a failing check asks for, by its table's name, its rows and its column's label: `policy.Age needs a value`, `drivers row 2.Age must be from 17 to 99`, `must be at least`, `must be at most`, `must be one of its allowed values`, a period by its days, `must be from 1 January 2026 to 31 December 2026`, through `period_text` and `day_text`, and a validation its message after a colon, or `does not pass` without one); and `broken_rules` (the rules of its own an input column's value breaks, which a cell an amendment changes is held to) and `in_period` (whether a change's date is in the period it can take effect in). The view's `frontend/src/utils/quoteChecks.ts` makes the same checks on what the sheets hold; both are held to `frontend/src/utils/__tests__/fixtures/quoteChecks.json`. |
| `src/haute/_workbench_nodes.py` | The workbench nodes' tables, given from the form wherever the pipeline runs (Control flow 7 and 9): the workbench node types (`src/haute/_node_specs.py::WORKBENCH_NODE_TYPES`), `read_project_form` (the form a project's folder holds, read through `read_form_document`, refused naming the node while the workbench is not enabled), `project_form_tables` (its tables, sample and response tables, `workbench_tables`, the sample a request carries, a `HeldSample`, laid over the saved form's when given one: the form copied with its values as its `sample` and its previous version as its `previous`, so the saved schema and sheets read it), `given_config` (a node's config with what it is given: a Workbench Input its `tables` and its `sample`, a Workbench Output its `tables`, as the tables route answers them, over anything it held), `form_owner` (the node a form is read for, the Workbench Input first; None for a graph without a workbench node, which reads no form), `with_tables` (a graph and its submodels' definitions with every workbench node given the tables, copied, never changed), `with_form_tables` (the same from a project's folder, its sample replaced by one a request carries, or from a form a request carries; refusing both, a caller's error), `tables_taken` (the tables of a request some node of a graph takes from its Workbench Input, by the ports its connections name: all a price can go by; None where that cannot be told, for a graph without a Workbench Input beside its nodes or a connection on no port of its) and `connection_errors` (each connection out of a Workbench Input or into a Workbench Output on a port none of the tables it was given has, naming it). `_GIVEN_FROM_FORM` holds what each type is given. |
| `src/haute/_workbench_input.py` | The Workbench Input's reading: `WorkbenchInputError`, `workbench_input_tables` (its ports from the tables its config is given: the tables with a column, none refused saying what to add), `workbench_table_labels`, `read_quote` (each input side's frame, by its port, from the quote's table of its name, typed as declared, a part that is not of its shape or a value that is not of its type refused naming the spot, each value checked by `_json_values.json_value`: an integer within Int64's range, a float the column holds exactly; with quote_details among the tables, the quote's reference and option read from it, `_identity`, refused when missing, blank or an option below 1, and put on every row of each table that `carries_identity`, `_identified`, a row giving either itself refused naming the spot, transaction_details' transaction type read as `quote` when the quote gives none, or no such table, and refused when it is none of the three, `_saying_its_type`, and its `rating_date` worked out from both of Haute's tables, or refused when it gives another day, `_rated` and `rating_date_problem`, so its one row says both of a request that says nothing, and each keyed side's rows held to `request_key_problem` through `check_request_keys`), `read_values` (one row's part of a quote by the table's columns, as `read_quote` reads it), `check_request_keys` (a keyed input side's frame refused as `WorkbenchInputError` when a row holds no key or two hold one, which `Pipeline.score` applies to the frames it is given too), `STAND_IN_REFERENCE` and `STAND_IN_OPTION` (12345 and 1), `with_stand_in` (a quote with the stand-in identity in its quote_details), `null_quote` (one quote with nothing filled in, one row of nulls per table of the columns a request gives it, but a many-row input side's index, holding `table.null_key`, under the stand-in), `workbench_table_frames` (its frames without a request: the sample under the stand-in read whole through `read_quote` as a request is, a many-row table it does not hold no rows and a one-row table its row of nulls, the `null_quote` while there is no sample, then cut to the demanded ports and columns; a sample that says why it cannot be priced, `src/haute/_workbench_form.py::REFUSED_KEY`, refused with that) and `workbench_request_frames` (a deployed request's frames: its one quote, from the records as sent, read through `read_quote`, an MTA, a cancellation, a haute_previous or a transaction_details holding anything typed of a charge refused through `_refuse_change`, naming what it gives ("transaction_details.fee is given"), unless Haute itself prices it for an MTA). |
| `src/haute/_workbench_change.py` | How an entry of the quotes is priced and what it charges, the one module that makes the requests and the sums (`src/haute/_workbench_charge.py`) for the app, Preview, the test quotes and the quote store, each giving it a way to price one request, `Price`. `entry_of` (a request read as an `Entry`: its kind, what is typed of its charges, the version it changes, and the days it is worked out by, refused naming the spot; both sides of a change are as the request holds them, `src/haute/_workbench_versions.py::entry_request` having made the two alike, so a test quote kept before a release changed the form is charged for nothing of that), `Entry` (`rates`, the rates an MTA is at, `compared`, those it is not at, and `request_of_old`, the details an MTA changes as a request: the version's inputs with the MTA's own transaction_details, a project's columns among it, so both are priced on the day, the rates and everything else of the one MTA), `_details_alone` (a quote's details as the pipeline prices them, what the entry is and nothing typed of its charge), `filled_on` (an answer without what it gives a column the pipeline does not fill on such an entry, which every answer is read through), `dated_before` (whether an entry is an MTA dated before one of its term already made, asked by the store and of a request alike, so a request holds the versions wherever they are needed and is refused without them), `KnownPremiums` (what requests have priced at for the full term, each known for ten minutes, in an `LRUCache` by the digest of what the pipeline reads of each: the tables given as taken, or all of them, and quote_details, a column that holds nothing and a table that has no rows read the same as one not named; its `afresh` ones that know none of these, for a pricing that goes by the premiums of its own alone, and from which these learn what it priced), `Pricer` (a `Price`, what to say of one that failed and the `KnownPremiums` it goes by, its `full_term` answering a request's `FullTerm` from those or by pricing it, a failure never kept, and memory refused, however it is said and by a machine too busy among them, raised, so that nothing more is priced; without any given it knows only what it priced itself), `pricings` (a quote or an MTA `Priced`, itself first with what it changes `TOO_LONG` in coming, then the whole, so one who waits only so long goes by what there is), `price_entry` (the whole of it, the entry itself always and what it changes through its `Pricer`: a cancellation not at all, an MTA with what its old details price at, or why they could not be, and one dated before others, in place of that, with the change it makes on its own day and those of each later one, until one cannot be priced, `_Term`, on the policy of each day in every way it can be read, `src/haute/_workbench_versions.py`, which come to one premium or to none), `on_rates` (an MTA's sheets' values with given rates chosen on them), `compare_rates` (an MTA's total on the other rates, `OtherRates`, or why it is not known, given the entry those values make, which whoever asks reads as it reads its own: from the full-term premiums on each side of it, the later ones' as they were priced, or priced by it where they were not for want of the MTA's own change; memory refused it raised, which the app and Preview each say beside the price), `work_out` (the sums and the answer that shows them, `Worked`: an `EntryCharge` with a `ChargeLine` for the premium and one for the fee, on an MTA a `DatedPremium` for each entry of its term and for itself in the order of their dates (`_by_date`), which come to what the term was charged so far and what the MTA charges, its total, its days, its inputs changed and its notices), `charged_amounts` (what an answer charges by the column that holds it, `ChargedAmounts`, which a page sends back of what it showed) and `failure_text` (a failure in its own words). |
| `src/haute/_workbench_differences.py` | What an MTA changed: `changed_inputs`, every input that differs between two versions of a policy as a request holds them, each a `ChangedInput`, in the form's order, but those of transaction_details and the columns of quote_details it is told to leave: a many-row table's rows matched by their index, and under a numbered index, which deleting a row moves, the rows holding the same matched first in their order, those alike from the top and from the bottom each with its own, and those left between them by the most cells they share, one that fills none being the next in its place (`_matched_by_place`). `compared_tables` (the tables that hold a policy, each a `Compared`, whose `rows_in` leaves out a numbered row that holds nothing, as one the store keeps for its columns outside the form), `on_its_lines` (a version's inputs with every row of such a table under the number of its line, whatever key another form held it under), `rows_alone` (them without the rows `rows_in` leaves out) and `matched` (which rows of two versions of one are one row, a `Matched`, with the places in each of those that could as well be matched otherwise, in the rows left between the same two, or with one left anywhere else as close to both and closer to one, `_closer_elsewhere`) serve the next module too. |
| `src/haute/_workbench_versions.py` | An MTA as its policy and what is typed on it, and the policy with some of its term's MTAs made. The first: `entry_request` (the request that prices an entry whose sheets hold the values it is given, a change's with the version it changes under haute_previous: what they send, `quote_request`, but an MTA's its policy with what is typed on them, and a cancellation's its policy, `_cancelled`, only what the app sets of an entry and transaction_details its own; the policy, `_policy`, is one reading of the version for both sides, each of its rows on its line of the sheet (`src/haute/_workbench_differences.py::on_its_lines`), and `UnplacedRowsError`, a `WorkbenchInputError`, where one has no place there (`src/haute/_workbench_tables.py::unplaced_problem`); and each version of its term on its lines too), which the app's price, the quote store and the impact report's pricings go by, `sample_request` (that of the form's sample, which Preview, its Export, its Imports, its nodes and a test quote go by), `opening_cells` (all an entry's request holds in the cells a change of it opens with, a numbered table's rows in their places through `numbered_places`, as `src/haute/_quote_store/_rows.py::cells` gives one the store keeps) and `mta_rows` (an MTA's request and its rows' numbers on the sheet, which the store keeps them under), over one `_PolicyTable` for each table that holds a policy: what is typed on a line (`typed`), what a row of the policy holds with it (`with_typed`) or with nothing typed (`as_held`) and which row of a numbered table each line, or each row an MTA left, is (`matched`), both read as the MTA's sheets leave them; `_Typing` reads the lines of one so. The second, which is what the policy was on a day where they were not made in the order of their dates: `Versions` over the inputs of every version of the term, its `readings` laying on the last version that holds only what is asked for what was typed on each other MTA, `_Followed` telling that from how its version differs from the one before as its sheets would leave it (`_on_lines` says which row of the version before each of a numbered table is), and answering the policy in each way the lines of its numbered tables can be read, by the next module, each row numbered by its line (`sent`), a table whose rows a request kept from before it was numbered holds by other keys being followed by those (`_as_kept`); `unordered`, what is said where those are too many or come to different premiums; and `UnknownPolicyError` where they are too many, which row one changed cannot be told and matters, the policy would hold a row the form no longer allows, or the rows of a version are further apart than a sheet takes. |
| `src/haute/_workbench_lines.py` | The lines of a numbered table's sheet through the versions of a term, and those the policy would have with some of its MTAs made: `Sheets`, whose `add` takes the sheet of the next version, says which line of the one before each of its lines is (`_same_lines`) and keeps which could as well be another, and whose `merged` lays what one MTA did to the lines of its sheet on each way those of the policy can be read, as two edits of one text are put together, `_Merge`, part by part between the lines that surely are in all three sheets: left as the one of them that changed it left it, and where both did in each order the lines of both could be in (`_interleaved`), with each that nothing says is there or not (`_some`), or, where which line is which is not known, in every order of the rows (`_orders`); and `TooManyReadingsError` where those come to more than `MAX_READINGS`, 24. |
| `src/haute/_workbench_output.py` | The Workbench Output's tables and response: `WorkbenchOutputError`, `workbench_output_tables` (the tables its config is given, read through `parse_workbench_tables`, the ports those with a column, none refused saying what to add), `column_fits` (whether a frame column's dtype fills a column of a declared type), `frame_columns` (the columns of a table its frame fills: all but the identity of a table that `carries_identity` and a numbered index of outputs alone, which the Workbench Output numbers), `WorkbenchOutputTables` (its result: its tables' frames by port, carrying the tables they fill), `fill_workbench_tables` (the tables filled from the frames by port, each column from the frame's column of its name cast to its declared type, nulls for a column missing or of a type that does not fit, for the identity of a table that `carries_identity` whatever the frame holds (the quote fills it, `with_quote_identity`), a numbered index of outputs alone numbered 1, 2, 3 in the frame's order whatever it holds, as text for a Text index, and for a table nothing is connected to, a connected one-row table checked for its one row when it is read and its amounts then rounded to their column's decimal_places through `src/haute/_workbench_charge.py::rounded_amount`, as Polars' own `round` goes by the binary float), `quote_identity` (the quote's reference and option as a Workbench Input's frames by port hold them in quote_details_input, lazily; None without), `with_quote_identity` (the tables with every row of a table that `carries_identity` holding the quote's identity, its columns replaced by a cross join with the identity held to its one row (`_one_row_identity`, a `limited_python_scan` raising `WorkbenchOutputError` otherwise), the tables as they are without one; nothing collected: the one rule `workbench_response` and the graph walker's Workbench Output follow), `workbench_response` (the response for one quote: each table under its schema name, built from the tables as a quote holds them, every row of a table carrying the identity through `with_quote_identity`, null without one; given the quote's frames, each many-row output side checked once its table is collected, a table with inputs' against the index of the frames' input side of its table (`<name>_input`, the same quote's, collected with it) and a table of outputs alone's typed index or index of values against its own rules, a misfit (`output_misfit`) raising `WorkbenchOutputError` with its message, and then each row of such a side holding no output value (`holds_output`: null and non-finite numbers count as none) left out, since the store, which keeps a non-finite number as null, cannot tell it from a row the pricing left out; without them, as a node preview of the response has none, nothing checked) and `as_response` (a response node's result as the frame a request is answered with, given the quote's frames by port: deployed scoring passes the Workbench Input's quote tables, a pipeline's run its source's and its score the frames it was given, from which it reads the identity through `quote_identity` and the input sides `workbench_response` checks against), and `priced_document` (the document a pricing of one quote answers, from its response collected: rendered through `render_output_document`, one document however little it holds, each value that is not finite null through `finite_document`: the one way the underwriter app, a test quote and Preview make a quote's answer). |
| `src/haute/_workbench_export.py` | An Export run (Control flow 38): `XLSX_MEDIA_TYPE`; `ExportRefusedError` (a `WorkbenchError` the route answers 422, naming why); `cells_problems` (an Excel workbook of cells' problems as the view words them, `exportProblems` in `frontend/src/utils/workbenchForm.ts`: its file name's, its cells' and its blocks', each once, in that order, True/False text on a cell whose column is not True/false or on a block none of whose columns is among them, an `empty_text` on a cell, or on one of a block's columns, whose column is True/false, a block's columns found by `_block_columns` and the cells it takes, its columns from its top-left cell's row down, checked against every value, label and block before it); `cell_address` (an address split into its column's number and its row, None for one that is not a cell, columns A to XFD and rows 1 to 1,048,576); `sheet_name_problem` (why Excel refuses a sheet's name, None for a name it takes); `number_format` (a number cell's Excel format for its column and value, as the sheets show it, `formatPivotNumber`'s rules); `export_file_name` (the file name with each `{name}` the value of that column of quote_details as text (`_text`: a whole number without a point, a date as its ISO day), a character a file name cannot hold written as an underscore, and `.xlsx`; a name left blank an `ExportRefusedError`); `cells_workbook` (the workbook's bytes, made in memory by openpyxl: a sheet per sheet name in the order first given, each cell's value typed by its column through `json_value`, text held as text, a number in its column's format while the target's `values` is `formatted` and in General while `raw`, a True/false value given True/False text written as that text and an empty value (`src/haute/_workbench_tables.py::cell_said` false) given an `empty_text` as that text (`_write`, each text of the Export's settings and each label through `_write_text`), and its label, else its column's name, in its label cell, as text; then each block's header, each column's own label where the block's texts give it one, else its label (`column_label`) or its name, as text, and its rows, each value given its column's `empty_text`, a block running past the sheet's last row an `ExportRefusedError`); `preview_export` (Preview's run: the form holding quote_details, the request its last pricing priced compared with the one its sample gives now, `src/haute/_workbench_versions.py::sample_request`, the version it changes included, a mismatch a `StaleExportError` the route answers 409, that request under the stand-in identity, its validation_passed what `_sample_passes` gives: `src/haute/_workbench_checks.py::quote_checks` on the rows a save of the sample would write, each table's inputs as priced, or with nothing typed those of `src/haute/_workbench_tables.py::quote_request_rows`, a new quote's defaults among them, beside its priced outputs, lined up by `_table_rows` and typed by `_typed_value`, the inputs the sheets hide for the sample given as hidden), `quote_export` (the app's run on a saved quote: all the store holds of it in its tables' inputs, `src/haute/_quote_store/_rows.py::stored_inputs`, its priced tables as the store keeps them, and the release that priced it, written as the workbook's `RELEASE_PROPERTY` custom property, `Haute release`), both through `_target` (the Export found, its problems refused, before any value is read) and `_written` (the quote's values taken from the quote and the priced tables, a block's rows by `_table_rows`: a one-row table's one row, an input table's typed rows each beside the priced row whose index holds the same value as text, a table of outputs alone its priced rows), and `attachment` (a `Content-Disposition` naming the file, ASCII in `filename` and whole in `filename*`, which both export routes answer with). |
| `src/haute/_workbench_import.py` | An Import run (Control flow 40): `IMPORT_ROW_LIMIT` (10,000), `HTTP_TIMEOUT_SECONDS` (30) and `HTTP_ANSWER_LIMIT_BYTES` (32 MiB); `ImportRefusedError` (an Import that cannot run as asked, which every route answers 422 naming why) and `ImportSourceError` (a database's or an API's own failure, its words kept: 422 in the editor and `haute app serve`, an incident in a hosted app); `Source` (a connection resolved: its name, provider, where it is, its `http_path`, sign-in, `headers` and `token`, none of the last three in its `repr`, and `where`, what names it in a refusal); `project_source` (a `connections.toml` connection by name, an http one's headers read from the environment given, a server's sign-in through `src/haute/_quote_store/_environment.py::_read_sign_in` and its URL through `src/haute/_quote_store/_providers.py::server_url`) and `hosted_source` (a hosted app's, a name that is not a connection's refused, from the variables `src/haute/_connections.py::hosted_stem` names, `HAUTE_CONNECTION_<NAME>_URL`, _USERNAME, _PASSWORD and _TOKEN variables: `https`/`http` an API, its token a bearer Authorization; `databricks://<host>/<http_path>` a warehouse; else a database's credential-free URL, `src/haute/_credential_security.py::validate_credential_free_uri`, signed in by password, else the app's managed identity, a file none); `Imported` (the table, its `mode` and its rows); `import_of` (the Import by id); `run_import` (the form holding quote_details, the request that prices the entry, which its parameters read, the Import found, its table checked (`_table`), its source read: `_csv_rows` (UTF-8, a byte order mark dropped, the delimiter Auto finds from the first line, blank rows skipped) or `_excel_rows` (refused past `WORKBOOK_EXPANDED_LIMIT`, 64 MiB unzipped, counted by `_expanded_size` as each file is unzipped a piece at a time, a file unzipping to more than it states, and one compressed otherwise than stored or deflated, as Excel writes them, refused too, before openpyxl reads its shared text whole; openpyxl read-only, the sheet named else the first, the table as wide as its header names, at most `WORKBOOK_COLUMN_LIMIT`, 1,024, under it to the first row empty across those columns) from the file sent; `check_query`, then `_parameters` and `_sql_rows` (SQLAlchemy `text` of `bindable`'s query on `_source_engine`'s engine, a server's through `src/haute/_quote_store/_store.py::make_engine`, its statements within their deadline, a SQLite file's opened read-only, `mode=ro`; `SET TRANSACTION READ ONLY` on PostgreSQL; rolled back) or `_databricks_rows` (the databricks extra's SQL connector, a token or the `DATABRICKS_*` credentials through `src/haute/_databricks_io.py::_sql_auth_kwargs`, at most one row past the cap fetched); or `_http_rows` (the path's `{name}`s URL-encoded, the host checked against the connection's, `_NoRedirect`, a POST's JSON body of its parameters, the rows found at the dotted `rows`), each through `_limited`); `check_query` (one statement starting SELECT or WITH, no `;`, no comment, none of `_CHANGING`'s words, its quotes closing and its parentheses balancing, `_tokens`); `query_parameters` (each `:name` outside its strings and quoted names, `_TOKEN`, not a `::` cast, as the view's `queryParameters`); `one_query_check` (what SQL Server compiles first to prove the query one: the query as a derived table's body, its WITH list kept before, through `_closing`, and `OFFSET 0 ROWS` after a final `ORDER BY` but in a query with TOP); `bindable` (the query as SQLAlchemy's `text` binds it, a colon in a string or a quoted name escaped, so only `query_parameters`' are bound); `read_columns` (the inputs an Import reads: those an underwriter types, the index too for an update, quote_details' managed columns, and those saying what a change is, never); `_matched` (each read column the source holds with the place of the column it is read from: the name its column_names give it, else its name, else its label, whatever their case), which each reader keeps alone (`Keep`, `_kept`, `_taken`; a workbook read no wider than the last of them); and `imported_rows` (text trimmed, any other value through `_native`, a date and time a Date column's day and 0 or 1 a True/false column's false or true, then `src/haute/_workbench_tables.py::sheet_cell`; a value empty, null or false an empty cell, False in a True/false column, so an update clears it; an API object's key it does not hold, `_ABSENT`, left out). |
| `src/haute/routes/workbench.py` | `router`, the workbench routes under `/api/workbench`: an Import run in Preview (Control flow 40), `import_workbench_rows` (`POST /api/workbench/import`, a `WorkbenchImportRequest`: the form the view holds, the Import's id and the file as base64 through `file_sent`, run off the event loop on the request that prices the form's sample (`src/haute/_workbench_versions.py::sample_request`) and the project's connections, signed in from `project_environ`, an `ImportRefusedError` or an `ImportSourceError` 422 with its message, answered as a `WorkbenchImportResponse`); the test quotes' (Control flow 37), `list_test_quotes` (`GET /api/workbench/test-quotes`, `WorkbenchTestQuotesResponse`: each file of the folder by name, its file name, its revision and why the panel cannot open it, if so), `save_test_quote` (`POST /api/workbench/test-quotes`, `WorkbenchTestQuoteSaveRequest`: a name, or the file and revision it replaces, with the branch and the form folder's revision), `open_test_quote` (`POST /api/workbench/test-quotes/{file}/open`, `WorkbenchTestQuoteOpenRequest` with the form the view holds, `WorkbenchTestQuoteOpenResponse`: the values and what was not opened), `run_test_quote` (`POST /api/workbench/test-quotes/{file}/run`, `WorkbenchTestQuoteRunResponse`: the result with the file's revision, the run's basis and the branch), `accept_test_quotes` (`POST /api/workbench/test-quotes/accept`, `WorkbenchTestQuotesAcceptRequest`: the branch, the run's basis and each file with its revision, answering `WorkbenchTestQuotesAcceptResponse`: those accepted and those not, with why, and the capture) and `delete_test_quote` (`DELETE /api/workbench/test-quotes/{file}?revision=&branch=`), each write answering the save ledger's capture as the form's save answers it (`WorkbenchTestQuoteWriteResponse` for a save or a delete), through `project_write`; `workbench_status` (`GET /api/workbench`), `get_workbench_tables` (`GET /api/workbench/tables`) through `_tables_response` (the tables of the form holding Haute's own, `with_own_tables`, and the response tables, checked as the pipeline takes them, a `WorkbenchTablesError` answered as the public contract 422), `get_workbench_form` (`GET /api/workbench/form`, the form with its folder's revision, read through `_read_document` under `repository_mutation`) and `put_workbench_form` (`PUT /api/workbench/form`, through `_save_form` as one `project_write` (the save lock and the repository's lock, held from the branch check to the capture): the working branch the saving tab shows refused 409, branch changed, before anything is written when the project has moved (`routes._save_pipeline.refuse_another_branch`, as the pipeline save); the form holding quote_details rendered by `folder_files`, a `FormFolderNameError` answered 422, and the files read back through `form_from_files`, files that would not read back as a form answered 422 too; then, under `form_folder_lock`, `StaleDocumentRevisionError` from `_stale` when the folder is missing or its revision is not the base revision quoted, answered as the pipeline save answers it; 409 with nothing written when the folder holds a file that is not the form's (`folder_index`) or a path it would write or delete is no ordinary file of the project's (`ordinary_path_problem`, worded by `PATH_PROBLEMS`); else each file whose bytes changed staged as a write and each the form no longer has as a delete, all rolled back and answered 409 when one fails, and every written and deleted path captured on the save ledger through the pipeline save's capture, answering the form, its new revision and the capture's commit, warnings and identity flag) `store_sql` (`POST /api/workbench/store-sql`, the body a `WorkbenchStoreSqlRequest` read within the editor's request bounds: the form the view holds and what the SQL starts from, `branch` or `none`; for each environment `haute.toml` declares, its name, provider and the SQL `render_sql` writes for `offline_plan` from the form the project's default branch holds, read through `src/haute/_workbench_folder.py::form_at_ref` with nothing checked out, or from none, answered as a `WorkbenchStoreSqlResponse` naming the branch read, null when it holds no form and the SQL starts from none; a form that is not one 422, and one whose table or column names the tables refuse (`input_tables`, `output_tables`, through `_checked_form`) the public contract 422, before any SQL is written), `store_catalogue` (`POST /api/workbench/store-catalogue`, a `WorkbenchStoreCatalogueRequest` naming an environment and refresh mode: its persisted or freshly fetched database tables through `connected_store` and `project_environ`, loaded by `catalogue_snapshot`, answered as a `WorkbenchStoreCatalogueResponse` with its original fetch time; an environment not declared or with no connection, a location or sign-in that cannot be resolved and a database not reached or read answered 409 naming what to set), `store_compare` (`POST /api/workbench/store-compare`, a `WorkbenchStoreCompareRequest`: the form the view holds, checked as `store_sql` checks it, compared by `compare` with the tables the request carries, as the catalogue answered them, and the analyst's `WorkbenchStoreRename`s, on the provider of the environment's resolved connection (`connected_store`), after validating the catalogue's target fingerprint, answered as a `WorkbenchStoreCompareResponse`: each `WorkbenchStoreDifference` and `WorkbenchStoreExtra`, the pairings taken, `matches`, and the SQL `render_sql` writes from the plan in the connection's SQL schema; no database read) `export_workbench_file` (`POST /api/workbench/export`, a `WorkbenchExportRequest`: the form the view holds, the Export's `component` id, and what its last pricing `priced`, its `tables` and its `charge`, through `preview_export`, answered as the workbook's bytes, `XLSX_MEDIA_TYPE`, with a `Content-Disposition` attachment naming the file, ASCII in `filename` and whole in `filename*`; `ExportRefusedError` answered 422 and `StaleExportError` 409, each with its message) and `get_param_file` (`GET /api/workbench/params`, a params file's header and, given a `column`, its distinct values, through `read_param_file`, a file or column that cannot give them answered 409 with why, read from the working directory whether or not the workbench is enabled, since Banding's Import from params (frontend-node-editors) reads it too); the others read `haute.toml` through `_enabled_config` (404 while the workbench is not enabled), and all but the status the form, from the working directory on every request, off the event loop. |
| `src/haute/routes/workbench_price.py` | Preview's pricing of the sample: `price_sample` (`POST /api/workbench/price`, a `WorkbenchPriceRequest`: the graph, the form and the data source), answering the sample as the server typed what its sheets send (`src/haute/_workbench_tables.py::sample_quote`), the request it priced (`src/haute/_workbench_versions.py::sample_request`), that in the cells a change of the sample opens with (`src/haute/_workbench_versions.py::opening_cells`, worked out first, a sample whose numbered rows are too far apart for a sheet refused unpriced), its priced tables, the rows it holds of each (`src/haute/_workbench_tables.py::rows_held`) and its charge, or the `error` of a pipeline that cannot price yet, saving nothing. Each pricing runs the pipeline once to its Workbench Output as the app's scorer runs a release (`execute_lazy_graph`, admitted as a request of one quote, `src/haute/routes/pipeline.py::_InteractiveRun`, a Model Score read as live whichever source is chosen), in the interactive worker, writing no snapshot, and answers the document the app would (`priced_document`); a table of over 10,000 rows is refused (`SamplePricingError`), read no further than one more, before it is made into one, and a pricing that fails is run again a step at a time (`execute_graph`), the first step to fail of the same named with it (`_why`), but for a failure that says so itself or is no step's (`_SAID`), and memory refused the run, however it is said (`src/haute/_memory_errors.py::memory_error_in`), which the route answers as any does; a newer pricing supersedes the one before; an MTA priced on its own rates first and compared after in what is left of the pipeline's time limit, so what stops the comparison is said beside the price; a cancellation charged with no run. |
| `frontend/src/api/app.ts` | The underwriter app's routes, through the shared request machinery and validated by the generated `workbench-app` contract, which the builder never loads, each body typed by the generated model of the route that reads it (`workbench-app-requests`): `editAppQuote` (`POST /api/app/quotes/{reference}/{option}/edit`, the quote held to edit, a refusal naming who else is editing it) and `releaseAppQuote` (`.../edit/release`, sent with `keepalive` as the page closes, which the client's writes take), `exportAppQuote` (`POST /api/app/quotes/{reference}/{option}/export` with the Export's id and the quote's version, the workbook read by `exportedFile`), `fetchAppRelease` (`GET /api/app/release`), `fetchAppForm` (`GET /api/app/form`), `priceAppQuote` (`POST /api/app/price` with the form revision, the release, the values and, for an MTA or a cancellation, the entry it is, once, waiting `PRICE_TIMEOUT_MS`), `fetchAppPolicies` (`GET /api/app/policies`, a page of a `PoliciesQuery`, after a cursor), `fetchAppPolicy` (`GET /api/app/policies/{reference}`, everything under one), `archiveAppPolicy` (`POST /api/app/policies/{reference}/archive`, a `WorkbenchAppPolicyArchive` of the version its row was listed with, answering the entries it archived) and `restoreAppPolicy` (`.../restore`, sent that answer), and the quotes, each named by its reference, URL-encoded, and its option through `quoteRoute`: `createAppQuote` (a `QuoteCreation` with a `QuoteSource`, its relation and whether a renewal continues it, and the reference keyed, none for one made under its source's), `openAppQuote` (the quote with what it holds), `saveAppQuote` (a `QuoteSave` over a version), `changeAppQuote` (a `PlainQuoteChange` over a version with its `QuoteChangeFields`, a note over none, answering with the quote as it left it), `changeAppQuoteOnce` (a `KeyedQuoteChange`, bind, action or undo, under its operation key, sent with `sendHeld`'s ticket), `openToAmend` (`GET /api/app/quotes/{reference}/{option}/amend`, the quote with each many-row table's row naming the stored row it is and the changes at quote it leaves out of date), `amendAppQuote` (`POST` to the same address, a `WorkbenchAppQuoteAmendRequest` with `sendHeld`'s ticket, waiting twice `PRICE_TIMEOUT_MS` as it is priced twice, answered by the quote amended or what it is asked about first), `fetchAppQuoteActivity`, `fetchAppPeople` and `importAppRows` (`POST /api/app/import` with the revision, the release, the Import's id, the quote's values, the entry it is as `priceAppQuote` takes it and the file as base64 through `fileText`, within `IMPORT_TIMEOUT_MS`, validated by `importedRows`). A route the quote store refuses throws its 503 as any failure does, which the page says where it was met (`frontend/src/app/quoteValues.ts::appErrorMessage`). |
| `frontend/src/app/entry.tsx` | The underwriter app's page: `UnderwriterApp` in an error boundary, with Haute's styles. |
| `frontend/src/app/openRelease.ts` | `openRelease`: the release's form in the form store (`install`), read as at its revision, Preview showing the app's quote in the view store (`underwriterApp`), a quote pricer in the pricing store that prices through `priceAppQuote` on that revision, an MTA or a cancellation as the entry it is (`changeEntry`, its reference and option from its values' quote_details, what it is from their transaction_details), answering the tables with the request priced as the values the server typed, a refusal for another release (`releaseMoved`) noting it in the app store for the Reload notice before the failure is said, a refusal naming tables that do not fit thrown on as the bar says it, on one line (`appErrorMessage` with `oneLine`), an importer in the preview store running each Import through `importAppRows` on that revision, an MTA's as the entry it is too, and the preview store opened on a new quote (`newQuoteValues`) until a quote opens. |
| `frontend/src/app/UnderwriterApp.tsx` | `UnderwriterApp`: reads the release and the form (`fetchAppRelease`, `fetchAppForm`), opens it through `openRelease` and keeps it in `useAppStore`; whatever its quote store holds, `Routed` draws the page `useAppRoute` names (`QuotesPage`, `PolicyPage`, `QuoteView`, or no page at an unknown address, through `RoutedPage`; `/quotes/new` the Quotes page at its default list with the window opened by `AskedNewQuote`) and the `NewQuoteWindow` over it, offering back as it opens a creation kept in the tab (`offerKept`), each refusal of the store said where it was met; why the sheets could not be opened in their place; the page's `QuestionDialog` and the `ToastContainer`; once the release is read, `EnvironmentFrame`, a fixed `--danger` border over the page that takes no clicks (`app-environment-frame`), unless the release's `environment` is `PRODUCTION_ENVIRONMENT` (`prod`); and drops its quote pricer when it goes. |
| `frontend/src/app/AppHeader.tsx` | `AppHeader`: the app's bar, the pipeline's name (a link to the Quotes page through `followLink`) over the release, what the page puts there, and who is signed in. |
| `frontend/src/app/route.ts` | The app's routes: `AppRoute`, `routeOf` (`/`, what its list shows in the query through `quotesQueryOf`, its `FILTERS` as `status=draft,cancelled`, left out for `SHOWN` and `none` for none; `/policies/{reference}`, the policy's page; `/quotes/new`, the Quotes page with the New quote window, filled from a quote to make another from when the query names one (`from`, `option` and `as`, one of `RELATIONS`); `/quotes/{reference}/{option}`, opened to read, and `/quotes/{reference}/{option}/edit`, opened to edit (`QuoteMode`), the reference read back through `decoded`, an address that does not decode and an option below 1 missing), `quotesPath`, `policyPath`, `quotePath` (to read), `editPath` (to edit), `listPath` (the Quotes page's address as `routeOf` last read it, where Back to Quotes goes), `newQuotePath`, `navigate` (asking the guard `setLeaveGuard` set before moving, unless forced, and answering whether the page `moved`, was `here` already, so nothing that follows the address runs again, or was `kept` by the guard), Back and Forward through `onPopState` (the history traversed back to where the page was while the guard is asked and on once it allows, each entry the app makes holding its place, `placeOf`, so the entries stay as they were and Forward leads where it did), `useAppRoute` (through `useSyncExternalStore`) and `followLink` (a link followed in the app, a press with a modifier left to the browser). Each move takes a turn (frontend-shared, "Late answers"): a move asked, or made, while the leave guard asks about an earlier one wins, and the earlier answer moves nothing; `routePart()` is the page's address as a late answer's part, holding until the page moves. |
| `frontend/src/app/useAppStore.ts` | `useAppStore`: the `release`, its `form` and `revision`, by whose sheets the Quotes page's columns are labelled; `releaseChanged` (`noteReleaseChanged`), set when a price or a save finds the page drawn for another release, which the quote's Reload notice reads, whatever quote is open; and `people` (`loadPeople`, none when they cannot be read). Its questions are the page's (`useQuestionStore` in [frontend-shared](../frontend-shared/low-level.md)). |
| `frontend/src/app/useQuoteListStore.ts` | `useQuoteListStore`: the list of references loaded (`policies`, through `load`, the same query again only when asked, its rows kept meanwhile; a load since asked wins), `reload` (the list shown now, again, as one the store refused asks), its `counts`, `next` page (`more`, which belongs to the list loaded: loading another list ends it at once, so the other list can ask for its own further page, and its answer, arriving late, changes nothing; a reference it brings that an earlier page had is listed where and as it is read last, `withoutAny`) and why it could not be read. |
| `frontend/src/app/usePolicyStore.ts` | `usePolicyStore`: the policy the page shows (`load`, the one showing kept while it is read again, any other giving way at once, the newest load winning; `missing` for a reference nothing is kept under), `reload` (read again after a change to one of its entries, unless the page has moved to another), and why it could not be read, with `refusals`, the quote store's in a row. |
| `frontend/src/app/useOpenQuoteStore.ts` | `quoteExporter` (what runs an Export of a final, bound, actioned or not taken up quote at its version, through `exportAppQuote`, and of an MTA or a cancellation at quote only while it could be actioned: an MTA priced on this release, and either with its `validation_passed` true, in date, not archived and nothing typed since it was saved; none for a draft or one declined), set on the preview store, none while the quote is amended, with whether the quote is a renewal, by `tellSheets`, whatever opened, changed or saved the quote or typed into it; `useOpenQuoteStore`, the quote open: `openQuote` (the quote as the store keeps it, opened as its `mode` says: to edit, held through `editAppQuote` before it is read under its `lease`'s session, the one the page already holds the quote by, or the one `editQuote` took it under (`handedOver`), else a new `operationKey`, someone else holding it named as `editedBy`, the lease's answer the opening's own, so one refused late says nothing of a quote opened since and one taken late is let go; one the quote store refused (`storeRefused`) kept as `refusedOpen` and, asked for again, still saying why until it is answered, put on the sheets through `show`: its values in the preview store through `open`, with `savedPrice` while it is read only or was priced on this release, else with none, so a quote that may change is priced on this release as it opens; what it holds kept as `savedValues`, `baseline` and `savedAt` through `holding`, the rows with no place on the sheets in `dropped`, through `withoutPlace`; read only as `readOnlyReason` says, first of: `reader` when `canEdit` says the principal may only read quotes, which also holds a new quote read only and refuses every save and change, `read` for a quote opened to read, `editing` while someone else is editing it, `archived`, `amending` while its sheets take an amendment, its stage when `final`, `bound` or `actioned`, and `out_of_date`; `takesChanges`, whether its details still change, open to edit, not archived and not being amended; each sent by `sendChange`), `keepEditing` (the lease renewed once the quote is open, its answer the opening's own; one someone else took once it lapsed, a 409 whose code is quote_being_edited read by `beingEditedBy`, holds the quote read only, `heldBy`, what is being typed in a field put on the sheets and the draft kept first and `heldTyping` saying whether values typed were kept or lost to this browser; no answer or a server failure leaving it to the next renewal) a renewal answered for a session the page has since let go letting it go again, and arming no renewal once its opening ended, and `stopEditing` (the lease let go through `releaseAppQuote` unless someone else holds it, the lease kept when the page is only hidden), `resumeEditing` (a page shown again from the browser's back/forward cache takes the quote again under a new session, so the release sent as it was hidden and a renewal of the session before say nothing of it), one renewal of a session waiting at a time (`renewing`), `editQuote` (the quote held under a session handed to its page, with whether that page is to amend it at once, `amends`, kept as `starting` once it is open until the page has begun it, `started`, then opened at `editPath`; refused, a toast naming who is editing it, the page where it was; answered once the page moved on, or the move refused, let go), a save's answer adopted read only when the quote was taken meanwhile, `change` making nothing of a quote opened to read or held by someone else, every save's or change's 409 of that code held by `heldBy` too, each newest load winning; `save` (nothing while read only, while a save or a change is being made (`busy`, which also turns off Save and every control that changes the quote), or while nothing but the details the app sets and the defaults is typed (`quoteEligible`); `saving` from the press, the preview store's pricing settled first (`settle`), a quote opened meanwhile dropping the save; `shown` the preview store's price when its basis is the values' `basisOf`, else null; each write held in `pending` as a `PendingWrite` from the moment it is sent (`prepare`), through the client's `sendHeld` on `quoteHold` (the store and the draft, of the quote open when it was sent; the key bound to the write's `basis`), its `operationKey` bound to what it sends (the values, the version and priced or not: its `basis`), kept after an answer that never came or a server failure, a status of 500 or more, and in the draft, and let go once answered or refused (`keyedWriteSettled`); a save whose basis differs from a write still held first repeating that write exactly (`sendWrite`), its answer taking the quote on without touching the sheets (`adoptQuote`), then saving the values over the version it moved the quote to (`nextSave`) under a key of their own, a repeat that landed and was superseded since (`writeSuperseded`) let go as done, the values saved as asked unless it was made over the version they are edited over, when the newest is offered instead; `saveAppQuote`; the answer adopted through `saved`, the values and price on the sheets unless typed over since, the draft cleared; the values adopted and held as saved are the answer's with the cells `sheetVisibility` leaves out, for the values sent with the details the app set on the save (`withAppDetails`), taken from them (`withHiddenCells`, each answered row given the cells the quote left out of the row sent that it is, `sentRows`: in a table keyed by an index typed or of values the row whose index names the same row, `indexKey`, else the row in its place as `withPresetRows` reads them; a cell left out on a row the answer does not hold kept on its own row, blank rows before it, in a table whose rows are in their places (one row, or a numbered index), and after the rows answered in one keyed by an index typed or of values, with its row's own value in one of values, `keyedRows`), so what was typed into a hidden sheet stays while the quote is open); `change` (nothing while `busy`; given the quote it was asked about, `asked`, made only while that quote is the one open (`sameQuote`), else refused in `error` naming it, since a question can be answered after the page moved on; the sheets taking nothing while any but a note or an assignment is sent of a quote that takes changes; a change but a note letting a held save go, which never landed or the change would have been refused, and taken on through `adoptChange`: the details the app sets read from the quote's `details` by `appDetails` and put on the sheets, what was typed kept, a price current for the values kept current, and the version it moved the quote to the one the values are edited over); `base`, the version the values on the sheets are edited over, which a save and a change name and a note does not move; each save, change and read bound to the load it started under (`loads`, a request kind, frontend-shared "Late answers"), its answer dropped once another quote was opened, a save that landed meanwhile dropping the draft of what it saved, unless that holds another save not answered yet (`forgetSaved`); `keepDraft` (the values kept in this browser while a quote open and ready differs from what is saved, with where each sits on the sheets, `cellPlaces`, dropped once it does not unless a draft is offered back, again after a save for what was typed during it, and as a change answers, before it may hold the quote read only); `leavesUnsaved` (whether leaving the quote now would leave something typed behind, what is being typed in a field put on the sheets first, which the leave guard and the closing tab's warning ask) and `sheetsPart` (the values on the sheets as a question's or an answer's part, which a question about the quote is asked of); `close` (the quote left: what is typed kept, any answer still to come dropped); a change that lets a read-only quote change again (Restore, Reopen) offering back what this browser kept of it; a quote being opened holding nothing on the sheets and taking no typing, and nothing saved or kept until it is read; a save's answer typed over since putting the details the app set on the sheets all the same (`takeAppDetails`, through `withAppDetails`, which a change's adoption shares); a failure read by `failed` into `conflict` (a stale save or change, `isStaleRevision`, or a repeat superseded, with the quote a stale refusal carries, read by `conflictQuote` through `apiErrorRawDetail`), `refusal` (a save's values not of their columns' types, or Mark final's fields without a value, as `refusalOf` names them), the app store's release changed (409 without a code, `releaseMoved`) or `error`, a write held let go only by its hold, for an answer or a refusal, a status below 500; the draft this browser kept offered as `recovered` (`openDraftKey`, by the open quote's label, none while no quote is open) while the quote may change and differs from what the sheets show or holds a write whose answer was lost (kept though the values are as they opened, so a quote saved as it opened is written once), a draft offered and left unanswered kept whole, and the write it holds repeated first by a Save made without restoring it (`heldWrite`), so it is written once, restored onto the sheets' columns alone (`onSheets`) with the details the app sets as the quote has them and what had no place named in `dropped` through `lostPlaces`, the write it held held again, or discarded; `activity`, read while `historyOpen`, the one asked for last shown, its failure too (`activityAsked`); `dismiss`; and an amendment of the quote open: `amending` (an `Amending`, null while none is typed), `offered` (one this browser kept, read by `offerAmendment` as the quote opens and as a change answers, while the quote takes amendments and is read only for its stage alone) and `unanswered` (one sent and not answered), `startAmending` (the quote read again through `openToAmend` and put on the sheets by `amend` at its saved price, `agreed`, priced from then on by an `amendmentPricer` of its own, its values the ones typed over, `baseline`, with `restored` of one kept typed back; one kept over other contents, by `content_version`, opening the quote again instead; an answer that comes once somebody else holds the quote dropped, what was kept still offered; nothing while one sent is unanswered), `applyAmendment` (the one held, on the sheets or offered, sent again as it was before any other, else what is on the sheets under a new key once `applyBlock` allows it, else one asked about and answered, what was sent with its answer under a key of its own, refused in `error` once the sheets hold anything else; through `sendHeld` on `amendmentHold`, the store and what this browser keeps under `openAmendmentKey`; the sheets read only while it is sent and until it is answered; answered by the quote amended, put on the sheets by `amended`, or by the check, one offered back then opened on the sheets to go back to; one made and superseded since ending the sheets; an answer come after another quote was opened dropping only what this browser kept of it), `stopAmending` (nothing while one is unanswered; the sheets put back by `endSheets` as the quote was opened to it, at the price `agreed` and no row naming its stored row) and `discardAmendment`; `keepDraft` keeping what is typed of one through `keepAmendment`, apart from the draft, and dropped once typed back, unless one is offered. |
| `frontend/src/app/quoteValues.ts` | `normalisedValues` and `valuesKey` (one quote however its blanks were left), `onSheets` (values kept to a form's input columns, each row's `KEPT_KEY` and `ROW_KEY` with it), `sameQuote` (one quote: the same reference, case included, and option), `withAppDetails` and `withoutAppDetails` (values with the quote_details cells the app sets taken from others, or without them), `appDetails` (those cells from a quote's `details`, by column name through the release's form's quote_details columns, the reference under its name: a whole number as its text, a date as its ISO text, a tick for true and no cell for false or a blank), `withoutPlace` (the rows of an answered quote that have no place on the sheets: those whose value is no longer allowed, `dropped`, and those they show nothing of, `unshown`), `savedPrice` (its basis through `basisOf`), `releaseMoved` (a 409 without a code of the store's: a page drawn for another release), `writeSuperseded` (a repeated save that landed, the quote changed since), `refusalOf` (the places a `Refusal` names: a save's cells not of their columns' types, each through `misfitPlace`, or Mark final's fields without a value), `listColumns` and `listValue` (the quote_details columns the Quotes page lists of a policy, insured, broker and inception date, labelled as the release's sheets label them, else through `readableName`, a date as a day and a number through `formattedNumber`), `STAGE_LABEL`, `STATUS_LABEL`, `fullTime` (a moment in full, its date and time as the browser writes them; how long ago comes from the shared `relativeTime`), the `Draft` kept in the browser, with where each value sat on the sheets it was typed into (`places`, by `columnKey`, named `table.column` through `cellPlaces`; `lostPlaces` names what a restore onto other sheets leaves out) and the write a save still holds (`draftKey`, `readDraft`, `writeDraft`, `clearDraft`, none when the browser keeps none or a draft holds no `places`, a held write that is not one read as none), `readKept` and `writeKept` (what it and an amendment are both read and kept through), `operationKey`, `KeptCreation`, `keptCreationKey`, `keepCreation`, `readKeptCreation` and `forgetCreation` (a creation sent from the New quote window, with what `kind` of entry it makes and whether it is a renewal with nothing to tick (`renews`), kept whole in the tab's session storage until answered, refused or discarded), `REFERENCE_MOST` and `referenceProblem` (a reference's rules as the server checks them: trimmed and in NFC, 1 to 40 characters, no `/` or control character, and not `.` or `..`, kept as keyed, case included), `asRenewal` (a renewal's values, without the policy dates of the term it renews), `activityText` with `RELATION_TEXT` (what an entry of a quote's activity says was done, its making naming what it was made from, an undo whether of the bind or, on an MTA or a cancellation, the action, an amendment said as an amendment, with its reason where it gave one, and an export that a save or an amendment has changed the quote since, its `content_version` past the entry's `version`), `storeMisfits`, `storeRefused` and `appErrorMessage` (what the app says of a route's failure: a 503 quote_store_mismatch's misfits grouped by what is wrong, `misfitGroups`, each said once before everything it is wrong of, "Missing fields" and "Missing tables" for one missing and any other by its problem's words, a column by its table's and its name in the database, a table by its name, `misfitNamed`, a line each or on one line with `oneLine` as a bar shows it, any other failure as its message; `storeRefused` a 503 with a code of the store's, which a check past its bound may lift, so a busy pricing's is none). |
| `frontend/src/app/quoteActions.ts` | What a quote takes as it stands, by the table of actions by stage, each answering null or why not in the words its control says it in, the server's answer the one that counts: `isRenewed` (whether Renew made its term), `madeBlock` (what a `Relation` made of it is ruled out by: a cancellation, an MTA at quote not renewed before it is actioned, an MTA out of date no alternative, a bound option no other, an alternative while another quote has its reference, `takenSince`, and a change or a renewal of any but its term's current version, `current_option`), `continueBlock` (why a renewal cannot continue its reference: another quote has that now, or an option of the next term is bound), `undoBlock` (a later version of the term stands, or the next term is bound), `restingBlock` (what on a policy's page rests on an entry of it, not archived: a change made of it, an entry of the next term or a reference it was renewed to), `restoreBlock` (why an archived entry stays so: another quote has its reference, or what it rests on in its policy was undone since, the version a change was made of or the change its term was renewed from), `amendBlock` (another option bound, a later version stands, or the days the form gives have passed since it was bound, none of which stops a final one's), `archiveBlock` (bound or actioned) and `bindBlock` (another option of the term bound, the term before with none bound or covering the day it begins, `earliest_inception`, the policy dates missing or covering no day, each by its label, or no amounts held); `stageBlock` (why an entry's stage or type takes no `EntryStep`, a step done on its own page); `isClosed` (declined or not taken up, a `QuoteOutcome`); `takesAmendment` (final or bound, the stages Amend is at); `savedBlock` (no price yet, saved on an earlier release, or a Validation it does not pass: why one as saved is not marked final or actioned); `outOfDate`; `quoteKind` (what a quote is, by its details' transaction_type), `CHANGE_LABEL`, `entryName` (`Option 2`, `MTA, option 3`, an entry by its option), and `underSource` (whether a quote made from a source goes under its reference). |
| `frontend/src/app/amending.ts` | What the app works out of an amendment: `amendmentPricer` (what prices the sheets of one, over the app's own pricer: what is typed, unless it charges another premium or fee than was `agreed`, its rows of every priced table the ones opened (`keepsPricedRows`), and the quote as it was opened, priced once for all of them and again only after a failure, comes to the same (`chargesAlike`), when it answers the price agreed, with the checks the changes break that the price agreed passes as its `breaks`, `newlyFailing`); `withoutRowKeys` (values with no row naming its stored row); `applyBlock` (why Apply is off: nothing changed, or a typed index with a problem); what this browser keeps of one, apart from a draft, `AmendmentDraft` under `amendmentKey`, read whole or not at all by `readAmendment`, which `keptSheets` makes of the sheets: what is typed on them (`values`) and what they opened with (`opened`), both with the rows an index of values gives them, how the rows of each of their tables are told apart (`told`, by table: `one` alone, `typed`, `values` or `numbered`, by their places, as with no index), and where each value sits (`places`); `restored` (one kept put back on the sheets as they open now: the cells typed, told from `opened` by stored row, the rows added and those taken off, and everything else, `$kept`, the places of rows nobody moved and any row or column these sheets have gained among it, as the quote opens; with each place changed that is left out: one these sheets have not or lock (`lockedColumns`), a value of an index they give themselves, and a table's rows added, taken off or, numbered, moved, but where it tells them apart now as it did then, by a typed index, by places that are the same, or by the values of an index, a row added having one with no row stored); and, in words (`frontend/src/utils/changeWords.ts`), `changeText` (a cell with both its values, or a row with all it held), `keptText` (a premium or a fee kept, with what it was priced at), `problemText` (why there was no price) and `amendmentQuestion` (what a check asks, as `useQuestionStore` asks it: its title and its buttons by its `ways`, what moves, fails or has no price as its list, and a reason). |
| `frontend/src/utils/changeWords.ts` | What differs between two versions of a quote, in words: `columnOf` and `columnLabel` (a column of the form by its table and name, and what it is called), `rowText` and `cellPlace` (a table's row, and a cell of it), `valueText` and `bothTexts` (a value as its column's format shows it, and two of them, in full where that shows them alike), and `changedText` (an input an MTA changed). |
| `frontend/src/app/QuotesPage.tsx` | `QuotesPage`: the rail (a `Collapsible` of a `Filter` for each of `FILTERS`, on or off, `SHOWN` those on at first, and one for My work, whoever is signed in as the assignee, each with its count of references), the search (`/`, after a pause, and one reached from the address taking its place), who has something in progress, the order (Newest saved, and the quote's reference, by the name its release's form gives it (`referenceName`), and insured each named by `detailLabel`), Refresh and New quote (`N`, `openNewQuote`, the New quote window over the list, a press with a modifier left to the browser; keys pressed in the window its own; neither `/` nor `N` acting from a control `isFormControl` names, a select's type-ahead included), and the table of each reference and its title, headed by `detailLabel` (a quote_details column's label in the schema, else its name read as words) for the quote's reference and quote_name, `listColumns` read from the policy, its `PolicyStatusChip`, each entry in progress by its `entryName`, its term before it where that is not the row's, with who has it, when it was last saved and by whom (`WhenCell`), and the rest (placeholder rows while loading, a failure with Retry as written, a table and its misfits to a line, asked for again every `QUOTES_RECHECK_MS` (10 seconds) while the quote store refuses it, `useQuoteListStore`'s `storeRefused`, each refusal arming the next by its count, `refusals`, a refusal the same as the last among them, keeping its words until it is answered, an empty list saying why, with Show every status where a count is at a filter that is off), each row opening nothing, its reference plain text, but by Open (`policyPath`, `ROW_FILL_BUTTON`, accent blue, the row's size through `.toolbar-fill-row`), and Load more. Each row's `ArchivePolicy` archives all under its reference (`archiveAppPolicy`), with Undo (`restoreAppPolicy`, answered whether or not the page still shows), off with `archiveAllBlock`'s reason. |
| `frontend/src/app/quoteChanges.ts` | The changes of a quote besides a save, alike on its own page and its policy's: `changeAsked` (what an `AskedChange`, Mark final, Mark declined, Mark not taken up, Reopen, Bind, Action or Undo, asks first, and says once made or refused), `askChange` (the question asked, of what `of` holds where it says so, answering what the change sends, its reason among it, or null for no) and `sendChange` (any change sent; a Bind, an Action or an Undo through `sendHeld` on a hold of the page's memory, `heldChange`, asked for again after a lost answer under the key it was first sent under, and anything else, another quote or version among them, under a key and a hold of its own, so an answer come late to one lets go of nothing of another's). |
| `frontend/src/app/PolicyPage.tsx` | `PolicyPage`: the policy at its address through `usePolicyStore`, one the quote store refused asked for again every `QUOTES_RECHECK_MS`; its head, the reference after its label (`referenceLabel`) with its `PolicyStatusChip`, the leading entry's insured and broker, else its quote name, each after its label, with the button that turns between the entries in use and those archived (the latter first where all are); then a `Term` for each with an entry shown, newest first, of those shown alone: the dates (`datesOf`) of what they stand at (`standing`: the term's current version or, that not among them, the one saved last, one still open before any closed), the policies they were renewed from and to, linked, and a table of them, each an `Entry`: for an option, and not a change, a row for each of its `steps` but the last, its option, its transaction type (`KindCell`), its stage, faint, with what was done and why (`StageCell`, `doneText`), its premiums (`PremiumCells`): for the full term, what the entry charges itself, and what is charged in all with it, and when and by whom (`WhenCell`); then the entry as it stands, outlined (`CURRENT`) and `aria-current` where it is its term's current version (`current_option`), the same of its last step and, beneath its type on one archived, who it was for (`titleOf`) where the head names another (`leadingOf`), Archived in its stage's place, with that stage named before a reason of its own, and `outOfDate`, the day it takes effect on (`startOf`), Pass, or how many checks it fails (`failsText`), under Validation from its details' validation_passed and its `failing`, and who it is with, with Copy link (`ROW_ICON_BUTTON`) and Archive (with Undo; off with `archiveBlock`'s reason) or Restore (off with `restoreBlock`'s) (`ArchiveRowButton`), Read (`quotePath`, `ROW_BUTTON`), Edit (`editQuote`, `ROW_FILL_BUTTON`) and its actions' `Menu`, worded Actions, the same list for each: Mark final (off with `savedBlock`'s reason), Bind (`bindBlock`), Mark not taken up, Mark declined, Reopen (a final or a closed one's back to draft), Action, Amend (off with `amendBlock`'s reason), each off first with `stageBlock`'s reason and asked and made here (`changeAsked`, `sendChange`), a refusal reading the policy again, but for an amendment, which opens it to edit (`editQuote`); MTA and Cancel policy, Renew and Create alternative, each the New quote window filled from it (`useDerive`, `openDerived`; off with `madeBlock`'s reason); Undo bind and Undo action (`undoBlock`, `restingBlock`); Copy link and Read alone for a reader; the archive's answer, its Undo's and the restore's each reading the policy again through `reload` while the page still shows it, that Undo's said whether or not it does (`undone`); a question still open answered null as the page moves to another policy or is left. |
| `frontend/src/app/QuoteView.tsx` | `QuoteView`: a quote opened from its policy's page to be amended (`starting`) started so once, as it opens, where it takes it; its other changes asked with `changeAsked` and made through the store's `change`; Amend, which amends it, for a quote that `takesAmendment`, off for `amendBlock`'s reason or while one sent before has no answer, and while one is typed (`quote-amending` beside the stage) Apply in Save's place, off for `applyBlock`'s reason, Cancel in place of Amend, Bind, Reopen and either Undo, which asks first once anything is typed; `applyOpen`, which Apply and Ctrl+S (`sendOpen`) call, asking through `ask` what its check says (`amendmentQuestion`) and sending it again with the way chosen and the reason; `notice-leaves` naming the changes at quote it leaves out of date, `notice-unanswered` with Try again, and `AmendmentOffer` (`notice-offered`): one kept offered with Restore it and Discard, Try again in place of Restore it for one sent and not answered, and Discard alone for one typed over other contents; a stale one's conflict offering Open the newest without Save mine as a new quote; Bind, in that column for a final quote, which asks through `confirmed`, off for `bindBlock`'s reason, and, for a bound one, Undo bind in Reopen's place, which asks why through `ask`, off for `undoBlock`'s reason or for `restingBlock`'s, the policy read through `usePolicyStore` for a bound or an actioned quote as it opens and as it changes, with `notice-bound` naming who bound it and when; on an MTA or a cancellation, `ChangeLabel` before its stage, Action in Mark final's place, off for the same reasons, which asks through `confirmed`, saying the day it changes or cancels the policy from, then Undo action, as Undo bind, with `notice-actioned`, and `notice-out-of-date` saying what was done since for one no longer in date; opens the quote its route names through `openQuote`, as its mode says, a quote open to edit renewed `EDIT_RENEW_MS` after each renewal's answer (`renewals`) through `keepEditing` and let go through `stopEditing` as the route moves on and, with `keepalive`, on `pagehide`, taken again through `resumeEditing` on a `pageshow` that restores the page as it was; Reopen only while the quote is open to edit and is final or closed, Amend while it is and it `takesAmendment`, assigning only while it `takesChanges`, and `notice-editing` naming whoever else is editing it, with Try again (`openQuote` to edit) and, when values were typed (`heldTyping`), that they are kept, or could not be; the renewal armed once the quote is ready, and a quote the store refused asked for again as its route's mode says; a Read only mark beside the stage, the final and archived notices shown from the quote itself whatever the reason, and `closedWhy` the words Save, Mark final and Reopen say; one the quote store refused asked for again every `QUOTES_RECHECK_MS` (`frontend/src/app/quoteValues.ts`, 10 seconds) while it says why, as written; Save mine as a new quote opening the New quote window over it filled from the sheets (`openSaveAsNew`), leaving the quote as it is, off on a cancellation, which no quote of its own is made of (`madeBlock`); `QuoteBar` (back to the policy's page, the label, stage and Unsaved, its place kept while nothing is unsaved so Save stands still as a press on it commits what was being typed, the name as the quote was made, its `quote_details.quote_name` (`NAME_COLUMN`), shown and never typed, Save (Save whether or not the last pricing of the values failed, off when nothing is new, the values as saved and the price the one saved on this release, or nothing but the details the app sets and the defaults is typed, `quoteTyped`) and Mark final, which asks, off while the quote has unsaved values or no price of this release or fails a check of `quoteChecks`, the server naming any check it fails all the same, or Reopen, which asks why; History; `ZoomInOut`); `QuoteLine` (who saved it and when, where it came from, a link to it, and who it is with, reassigned or a name typed); `QuoteNotices` (a release changed, through `ReleaseNotice`, a conflict, a refusal naming each place, through `Places`, a failure, a draft not kept, a draft offered back, and why the quote is read only, each with what can be done, an archived quote's notice pointing to its policy's page for its Restore, which the quote's page does not offer; Open the newest moving to the quote's address, whose route opens it, or opening it itself when the page is `here` already, so it is read once); the leave guard and `beforeunload` while values are unsaved; the draft kept through `keepDraft` as values are typed, and as they are typed back to the saved ones, so a draft of values since undone is dropped, and while any are unsaved as the quote is left or the page goes, so a draft another tab let go is kept again; the release-changed notice read from the app store; Mark final, Amend, the assignee and the History panel's note each changing the quote they were asked about (`change`'s `asked`), and a question still open (the page's `useQuestionStore`, answered null) dropped as the route moves to another quote and as the page is left, Mark final and the leave guard asking through `confirmed` and Amend and Assign through `ask` with a reason; leaving for another page closing the quote (`close`), so a save answered after opens nothing; Save, Mark final, Amend, the assignee and the note off while a save or a change is being made (`busy`); Ctrl+S (`saveOpen`), a field being typed in committed first. |
| `frontend/src/app/useNewQuoteStore.ts` | `useNewQuoteStore`, the New quote window: `openNew` (from `newQuoteValues`), `openDerived` (a `WindowOrigin`, its source read through `openAppQuote` without the details the app set for it, `withoutAppDetails`, its reference blank but for one made under its source's (`underSource`), which `setReference` leaves as it is and `send` names none for, a renewal through `asRenewal`, which reference it goes under not picked (`continues` null, `asksReference`) until `setContinues` picks it, that of its source ruled out for `continueBlock`'s reason, an MTA and a cancellation without what the source says of its own change and naming the `content_version` they were filled from, an alternative the `kind` its source is, the source's rows with no place on the sheets in `dropped`, through `withoutPlace`, but for a change those alone whose value is no longer allowed, which stop it (`windowBlock`), each newest fill winning, `fills`) and `openSaveAsNew` (the open quote's sheets, unsaved values and all, its draft let go once the quote is made); `windowFields` (what the underwriter types on the `kind` made: on a change those of transaction_details saying what it is (`ENTRY_DETAILS`), Cancelled from inception first, then on a cancellation its fields that one is charged and `REFUND_FEES`, and nothing of quote_details, which is its policy's; on any other quote its reference, then the other columns of quote_details, less those the app sets, those that take no typing on the kind (`isLockedInput`), empty there or its version's, and whether it is a renewal where that is not the underwriter's to say (`renews`: one made with Renew, or an alternative of one), each in the table's order; required the reference and what `askedFor` names, the quote's name, `NAME_COLUMN`, and what a change's own checks require, `CHANGE_CHECKS`), `windowProblems` (the reference through `referenceProblem`, what `askedFor` names left empty, a change's effective date outside the days `changePeriod` gives, said by `periodText`, but one the window cancels from inception (`windowInception`), each other column through `cellProblem` but whether it is required, which marking the quote final asks, whatever the sheets show) and `windowBlock` (a change of a policy holding a row whose value is no longer allowed, which it would take off: nothing is made; an alternative of an MTA is made of that same policy, which the server reads); `setReference`, `setField` (a field typed, by its table and column, with what else that changes, `withTyped`); `transaction`, the cells of transaction_details the window types, a cancellation's started at the defaults of `startingTransaction`; `create` (every field checked, `checked` marking an empty reference, then the whole `KeptCreation` made once, the window's cells in place of the base's and, on an MTA, a cancellation and a renewal, none of the base's transaction_details (`windowValues`), kept in the tab under `keptCreationKey` by `send`'s hold as it is sent, never before, so a creation held is one sent before); `send` (through the client's `sendHeld`, the kept creation its hold; answered: let go, the page moved to the quote unless it moved on while the creation was sent, Back included, or the leave guard kept it on a quote with unsaved values, a creation the page did not move to toasting "Made <label>" but for Save as new, which toasts "Saved as <label>" whatever happens; refused, a status below 500 (`keyedWriteSettled`): let go, the window typing again with the reason, `takenBy` naming, through `apiErrorRawDetail`, the quote holding a reference taken, `releaseMoved` asking a reload; unanswered or 500 or more: kept, `unknown`); `tryAgain` (the kept creation sent exactly as it was); `offerKept` (a kept creation offered back, `offered`, before any window opens); `close`, `leave` (the page moved on, Back and Forward too) and `discard`; nothing while one who may only read quotes is signed in. |
| `frontend/src/app/NewQuoteWindow.tsx` | `NewQuoteWindow`, on `ModalShell`: the window's fields drawn by the sheets' `FieldBoxes` in a `SheetValuesContext` of its own, the reference taking typing unless it is its source's or a renewal's not yet picked, and the effective date unless the window cancels from inception, a renewal asking first for Continue and its source's reference or New reference, the first field taking typing given the focus, its problems marked (an empty reference once Create was pressed); Create (off while nothing can be made, `windowBlock`, while a renewal's reference is not picked, or while a field does not fit, its title naming the first, on while a field is being typed in, the press committing it and checking every field) and Cancel; while its creation is unanswered no typing; Try again with Close or, offered back, Discard; a refusal's reason with Open it for a reference taken (`openTaken`) and Reload for a release moved; what no place on the current sheets took. |
| `frontend/src/app/HistoryPanel.tsx` | `HistoryPanel`, on `SidePanel` up to `halfWindowWidth`: the note (`NoteEditor`, taking a note only while the quote open `takesChanges`), the related quotes, each a link to it, and the activity through `activityText`, newest first, an amendment's with what it changed beneath it and, marked, the premium it kept, what then failed and why it had no price (`Amended`, a line each through `changeText`, `keptText` and `problemText`), and a save's with what it charges in all, or a cancellation gives back, each amount typed over and why (`Charged`), each part a `Collapsible`. |
| `frontend/src/app/ui.tsx` | `StageChip`, `PolicyStatusChip` (a policy's status, `FROM_INCEPTION` for one cancelled from inception, which its term on the policy's page says too, Archived in its place where every entry is, and the day its next term, bound, begins), `WhenCell` (a row's cell of when a thing was done, its date and time by `fullTime`, how long ago on pointing at it, and beneath it who did it, You for whoever is signed in), `ChangeLabel` (that a quote is an MTA or a cancellation, nothing for any other), `ArchiveRowButton` (Archive, or Restore, at the end of a list's row, leaving out the second click of a double click, which lands on the row that moved up into its place), `Notice`, `ReleaseNotice` (the page drawn for an earlier release, with Reload, saying whether what is typed stays in the browser), `Collapsible` (a titled part, open until its title is pressed, its count beside the title when given: the Quotes page's rail and the History panel's parts), `Menu` (a button, showing its icon alone or a word with it, named by its label, its menu drawn on the document's body below it, above it where the window has no room below, or to its left where it has none above either, the room it needs being that with the tallest of its reasons shown, so a list's scrolling never clips it and it never covers its button; Escape, giving the focus back to the button, a press or the focus elsewhere, a scroll or the window's resize closes it, so one menu is open at a time; arrows move through its items, one that is off among them, `aria-disabled` with its reason as its title and, while the keyboard is on it, beneath it), and the classes `BUTTON`, `ICON_BUTTON`, `FILL_BUTTON` with `FILL_STYLE`. |
| `frontend/src/api/workbench.ts` | `PricedQuote` (what pricing a quote gave: its `sample` as the server typed what its sheets sent, its `tables`, the rows the quote holds of each with inputs too, `rows_held`, and its `charge`), `PricedSample` (Preview's of the sample, which says what it `priced` too, that in the `cells` a change of it opens with, and always what it charges, as `isPricedSample` tells) and `priceWorkbenchSample`, answering one: `POST /api/workbench/price` with the document, the form and the data source, given no time limit, throwing the `error` it answers for a pipeline that cannot price. `ExportedFile`, `CellsExporter` and `exportedFile` (an export's answer as the file its `Content-Disposition` names, through `attachmentName`, which both exports read). The test quotes' calls: `fetchTestQuotes`, `saveTestQuote`, `openTestQuote`, `runTestQuote`, `acceptTestQuotes` and `deleteTestQuote`, each through the shared request machinery and validated by the generated `workbench` contract. `fetchWorkbenchStatus`: `GET /api/workbench` through the shared request machinery, validated by the generated `workbench` contract, whose validators load with the first response. `fetchWorkbenchTables`: `GET /api/workbench/tables`, validated by the same group's `WorkbenchTablesResponse`. `fetchWorkbenchForm`: `GET /api/workbench/form`, validated by `WorkbenchFormResponse`. `saveWorkbenchForm`: `PUT /api/workbench/form` with the form, its `base_revision` and the working branch the tab shows, in one attempt (a retry of a save that landed but lost its answer would read as stale), validated by `WorkbenchFormSaveResponse`: the form at its new revision with the save's capture. `fetchParamFile`: `GET /api/workbench/params` with a file and, given one, a column, validated by `WorkbenchParamFileResponse`: the file's header and the column's distinct values. `fetchStoreSql`: `POST /api/workbench/store-sql` with the form the view holds and where the SQL starts, validated by `WorkbenchStoreSqlResponse`. `exportWorkbenchFile`: `POST /api/workbench/export` with the form, the Export's id and, of a `PricedSample`, what was `priced`, its `tables` and its `charge` as `chargedAmounts` gives it (`postRawStream`, one attempt), answering the file's name, read from `Content-Disposition`'s `filename*`, else its `filename`, and its bytes as a `Blob`; a response naming no file breaks its contract. |
| `frontend/src/api/workbenchImport.ts` | An Import's calls, apart from the builder's other calls so they load with the workbench's views alone: `RowsImporter`, `IMPORT_TIMEOUT_MS` (90 seconds), `fileText` (a file as base64, its bytes turned to text in pieces so a large workbook overflows no stack), `importedRows` (an Import's answer, validated by the generated `workbench-import` group's `WorkbenchImportResponse`, a module of its own that the builder and the app's page both load) and `importWorkbenchRows` (`POST /api/workbench/import` with the form, on whose sample it runs, the Import's id and the file). |
| `frontend/src/api/workbenchSample.ts` | The sample the workbench view holds, saved or not, with the version it changes (`WorkbenchSample`, its `values` and `previous`), for the pipeline editor's reads of the pipeline's data (Control flow 7): `setWorkbenchSample`, which `useWorkbenchStore.noteSample` calls, `null` until the form is read into the view; `workbenchSample`; and `workbenchSampleField`, `{workbench_sample}` while there is one and `{}` otherwise, which `previewNode` (unless it sends the form Preview prices), `previewInputs`, `traceCell`, `getNodeDataPoint`, `runNodeData`, `getNodeDataProfile`, `clearNodeData`, `getBandingStats`, `getRatingLevels`, `fetchCacheNodes`, `runExplorePivot`, `fetchExplorePivotMembers`, `getExploreRelationships` and `outputAssembleDryRun` spread into their bodies, so no caller passes it. It imports nothing but types, as `frontend/src/api/syncConnection.ts` does, so the eager chunk holds it. |
| `frontend/src/stores/useWorkbenchStore.ts` | `useWorkbenchStore`: `enabled`, whether the project's workbench is, `environments`, the quote store's environments `haute.toml` declares, and `formPath`, where its form is as `haute.toml` names it; `load`, which fetches the status, leaves the store untouched while the workbench is not enabled (so the editor never re-renders for it) and reports a failure as one error toast; `activeView`, which view shows (`EditorView`: `pipeline` or `workbench`), and `showView`, which refuses the workbench's view while the workbench is not enabled; `tables`, the workbench's tables, sample and response tables from the newest fetch that succeeded; `refreshTables`, which numbers its fetches so that only the newest publishes them or toasts its failure; `awaitTables`, which settles with whether the newest fetch published (a superseded fetch taking the newer one's outcome); `formDirty`, the form store's `dirty` mirrored by that store for the editor's navigation guards; `noteSample`, which the form store calls with its form's sample whenever it changes (`null` once it has no form), publishing it for the editor's reads (`setWorkbenchSample`) and raising the node-data epoch when the pipeline's view shows and the sample, by `canonicalJson`, is not the one the editor's reads last took, the first sample noted being the folder's, which they already took; `showView` raises it the same way as the pipeline's view shows again; and `formChanges`, counted by the WebSocket client (`frontend/src/hooks/useWebSocketSync.ts`) at each frame saying the form's file changed on disk and at each connection, a change while disconnected having gone unannounced, which the form store follows. It mirrors the form store's `dirty` as `formDirty`, and the form as edited here as `formEdits` (the form each change but a read anew makes, a gesture's steps too; null once the form is read anew), and `formEditsPart()` is a late answer's part that holds while no edit was made in the form since: while the form is as read, or holds the form it held then (frontend-shared, "Late answers"). |
| `frontend/src/stores/useStoreCompareStore.ts` | `useStoreCompareStore`: one selected `environment`, per-environment `environments` (`CatalogueRead`, with `checkedAt` and opaque `target` on a successful read, and `Compared`, bound to the form, read and rename array), and shared explicit `renames`. `choose` revalidates the selected environment through the persisted-catalogue endpoint; `readAgain` explicitly refreshes the selected environment. `verify` revalidates the selected comparison for export and refuses superseded results. `compare` compares every read snapshot with the current form and rename choices, deduplicating identical in-flight/completed/failed requests. Request identity fences late successes and failures independently per environment, including after `reset`, which replaces all read/comparison identities. `pair` replaces conflicting choices; `unpair` removes a choice; server-accepted pairings never overwrite shared intent. `environmentState` and `currentComparison` select current results; `comparisonFailure` derives failures against the same basis; `useDatabaseComparison` shares the current form/state/answer subscription across diagnostic views. State survives pane closure but resets on document adoption, form reload and changed configured environment names. |
| `frontend/e2e/workbench.spec.ts` | The workbench's journey in a browser against the real server (Playwright, Chromium): the workbench switched on for the end-to-end project and its sheets written, the scaffold's Quote Input and Quote Response replaced through `POST /api/pipeline/save` by a Workbench Input, a Transform and a Workbench Output, the workbench nodes' configs empty, the view opened, the schema read, a Collection dragged out of the palette onto the sheet and given its fields, drawn while building as a new quote, the sample typed and priced live in Preview with no Price or Clear, a column added to the schema, and one Save writing the component, the sample and the column to the form folder (`rating/workbench/`: the sheet's file, the table's schema file and its sample file) and then the pipeline, the Workbench Input's and Workbench Output's config files (`rating/config/workbench_input/quote.json` and `rating/config/workbench_output/response.json`) holding nothing. An Export's cells reordered by drag and Alt+Down, opened for their settings, searched for a field and added to, a tick written as X / blank, and saved in their new order. |
| `frontend/e2e/workbenchProject.ts` | The journeys' project as a workbench project: `FORM_FILES` (the form as a pricing team starts it, a policy table in, a pricing table out and one blank sheet), `readFormFile` and `writeFormFiles` (the form folder's files, `FORM_FOLDER`, read and written as a save writes them), `enableWorkbench` (the workbench switched on in `haute.toml` and the form written) and `buildWorkbenchPipeline` (the scaffold's Quote Input and Quote Response replaced through `POST /api/pipeline/save` by a Workbench Input, a Transform and a Workbench Output, neither workbench node's config holding anything). |
| `frontend/e2e/appServe.ts` | The underwriter app through `haute app serve` on the journeys' project: `buildAppPage` (the app's page built from the frontend as it stands into a folder of the journey's own, since the browser job builds no frontend and the app answers its page with a 503 without it), `startAppServe` (the command started in the project on a free loopback port, answered as an `AppServe` once its health check answers, with the release it serves, refused with the command's output when it stops first or does not answer in time; its `stop` ending the whole process tree) and `readStore` (dev's quote store, `storeFile`, read with plain SQL, opened read only). |
| `frontend/e2e/app-quotes.spec.ts` | The underwriter app's quotes in a browser through `haute app serve` (Playwright, Chromium): the journeys' project made a workbench project, a Collection on its sheet and its test quotes the form's, its release built and served; a quote made in the New quote window, typed, priced and saved, its rows read from dev's SQLite file with SQL (`quoteRows`): the values typed in the policy table and the premium in the pricing table, under its reference and option, saved by the analyst's git identity on the release served; marked final; bound, and the bind undone giving a reason; reopened giving a reason, changed and saved again, a draft again with the new value and haute_activity holding each step; bound again and renewed from its policy's page under its own reference, the two terms on that page and one row for them on the Quotes page; a detail amended while it was final, with nothing asked, and once bound its premium, shown as it is typed and asked about first; changed by an MTA, its date sent from the box's own calendar button by Create and by Ctrl+S, by one after it and by one dated between the two, its panel saying what it charges from each day, and cancelled from inception, two charges typed over and kept; another quote whose Save stands still as a value is committed, archived and brought back, then archived and its reference keyed again, the new one its next option and the archived one not restored beside it; and a column added to the form, in its table once the app starts again, the quote opening at its address. |
| `frontend/src/utils/canonicalJson.ts` | `canonicalJson`, the one sorted-key JSON (JSON's own rules for `undefined`, non-finite numbers and `toJSON`; a bigint throws), and `canonicalValue`, the value it writes, so two values holding the same data compare equal whatever order their keys were written in; the config hash, training lineage, dirty fingerprint, graph diff and trace contexts use it too: the form store's `dirty` and the workbench store's "the nodes are given the same" both compare through it. |
| `frontend/src/utils/workbenchTables.ts` | The rules for a workbench node's ports, which neither node holds: `WorkbenchTables` (the newest fetch: `tables`, `sample`, `responseTables`, `fetch`), `workbenchTablePorts` (tables' ports: those with a column, by `port`, in order, once), `keyCollisions` (an index of values' allowed values that would key two rows, Key types), `holdsOutput`, `workbenchNodeTables` (the tables a node takes from a fetch: a Workbench Input's input tables, a Workbench Output's response tables, none before the first fetch or for another node) and `workbenchNodePorts` (their ports), `workbenchDisconnections` (the connections in a graph to a port a fetch does not have, by the node losing them, each out of a Workbench Input on none of its ports or into a Workbench Output on none of its, one through a submodel's boundary left for the run to refuse; null when every connection has its table), `dtypeFits` (whether a frame column's dtype, as previews render it, fills a column of a declared type: the backend's `column_fits` through `castFamily`), `carriesIdentity` (whether a table leads with the quote's reference and option, as the table itself says, as the server's `carries_identity`) and `columnFill` (how a Workbench Output's table's column at a place is filled, a `ColumnFill`: `haute` for the identity of a table that carries it, `missing` while nothing is connected to its table or the connected frame has no column of exactly its name, `mistyped`, with the frame's dtype, when `dtypeFits` refuses it, `filled` otherwise, and `unknown` while the connected frame's columns are). |
| `frontend/src/hooks/useWorkbenchConnections.ts` | The hook the editor shell (`frontend/src/App.tsx`) calls to hold the workbench nodes' connections to the tables fetched: a fetch when the workbench is enabled and on each `executionGeneration`, recorded against the generation (`adoptionFetch`); while the document can change, on every newest fetch and every change of the shown graph's `edges` (an undo, a redo, a paste), `holdConnections` removes the connections `workbenchDisconnections` finds from the graph the editor shows, through `commitEdges` (`setEdgesRaw`, no undo step), and, behind an open submodel, from the pipeline's own edges (`setRootEdgesRaw`, which draws the open view again from them, so no Input or Output card keeps a removed binding), which a save sends too, reporting each node's in one warning toast ("Disconnected 1 edge from <node>: the workbench no longer has the table it read.", or "filled" for a Workbench Output's); it holds a document only to a fetch made since that document was adopted, answering false, nothing removed, while none has landed, so a save refuses rather than prune against an earlier document's form, and a failed fetch, which leaves the tables of the one before, removes nothing more. |
| `frontend/src/panels/editors/WorkbenchInputEditor.tsx` | The Workbench Input's panel, which `frontend/src/panels/NodeConfigEditor.tsx` renders for a Workbench Input: the tables of the newest fetch read-only (`workbenchNodeTables`), the node holding none, with each name's `apiInputLabelIssue`, and a note on what previews run on, chosen by whether the fetched sample has values. It exports `WorkbenchTableCard`, one table read-only (its name, its rows per quote and its columns, which a caller may show its own way as the card's children, or "No columns yet, so no port." for a table without any), and `WorkbenchTablesHeader`, the section's title, "Tables from the workbench", its "Edit in Workbench" button while the workbench is enabled (`showView`) and a note while there are no tables, which the Workbench Output's panel shares. |
| `frontend/src/panels/editors/WorkbenchOutputEditor.tsx` | The Workbench Output's panel, which `frontend/src/panels/NodeConfigEditor.tsx` renders for a Workbench Output: under `WorkbenchTablesHeader`, each table of the newest fetch (`workbenchNodeTables`) with its name's `apiInputLabelIssue` against the document's reserved labels, as the Workbench Input's panel judges them, in the Workbench Input's `WorkbenchTableCard` (its name, rows per quote, issue, and the note a table without columns shows), whose column list it replaces with the node connected to its port (from the `targetHandle` of the panel's input sources) or "Not connected", and a box per column, its name and type, its border chosen by `columnFill` from the connected frame's columns and dtypes (the input source's `columns`): red (`--danger`) while it is `missing`, orange (`--caution`) while it is `mistyped`, its title naming which, and the plain border while it is `filled`, `unknown` or `haute`, the quote's identity, which the response fills. The panel edits nothing. |
| `frontend/src/stores/useWorkbenchTestQuotesStore.ts` | The test quotes' panel's state (specs/workbench, Test quotes): `quotes` as listed, `open` (the panel showing), `ticked`, `runs` (each file's last result, its revision and the run's basis), `running` (how far a run has come, and a stop asked for), and `busy`; `load`, `save` (a name, or the file it replaces), `openQuote` (its values, with the version it changes, put through the form store's `change` in the sample's place, one undo step, what was not opened said), `run` (each ticked file, or all, one request at a time, stopping between quotes when asked), `accept` and `acceptAll` (the files with the revisions their results were made on and the run's basis, any not accepted named), `remove`, and `forget` (results and answers on their way dropped when the pipeline's document is adopted anew or the branch changes). Each action that prices saves the project first, through the host's save, while the graph store or the form store is dirty, and stops if the save does not complete; an Open's values are applied only while it is the last Open asked and the form is the one it sent (Control flow 37). |
| `frontend/src/workbench/TestQuotesPanel.tsx` | `TestQuotesPanel`, the panel beside the sheets in Preview: a name field and Save as test quote, Replace on the quote last opened, Run (or Stop while running), Accept all, and the list, each quote with its tick, its outcome and, when it moved, its fields (expected beside new), with Open, Accept and Delete (after asking); a file it cannot open shows why, with no Open or Accept. |
| `frontend/src/stores/useWorkbenchFormStore.ts` | `useWorkbenchFormStore`, the form while the view edits it: `form` and `revision` as read (`load`, once; `reload`, again, dropping edits and history), each read a turn in the store's queue (`serial`), through `fetchWorkbenchForm`, with `status` and `loadError`; `change` (an edit that undo reverses, on the graph store's `appendHistoryEntry` and its history cap), `undo`, `redo`, `undoStack`, `redoStack`, `savedForm` and `dirty` (the form and the saved form compared through `canonicalJson`, whatever order the file writes their keys in; mirrored onto the workbench store's `formDirty` for the editor's guards); a form read anew (`readAnew`) is as saved, unless reading it grew a section or a sheet (`repairs`), when it is unsaved, a warning toast saying what grew; `save`, which takes its turn after the saves and syncs before it (a turn that finds the form being read again saves nothing and says so: "Not saved: <form> is being read again."), writes the form as it stands through `saveWorkbenchForm` with the revision, adopts the new revision, toasts "Saved → <form>", reports the capture through `reportSaveCapture` (which keeps the file when the capture waited on a git identity or failed), and fetches nothing itself, the project save it is the form step of fetching the tables afresh next; `flush`, the project save's form step: `save` while the form holds unsaved edits, else true without a request; `sync`, run after each change of the form's file on disk the server announces (the workbench store's `formChanges`) and each adoption of the pipeline's document (`executionGeneration`), both subscribed at module load, and after any save in flight: the file read again through `fetchWorkbenchForm`, nothing at the same revision, a changed file adopted with history dropped while the form is as saved, else `stale` set, and a failed read one error toast; `stale`, set by a save refused as stale (`isStaleRevision`, one error toast, the edits kept), unless the save before it lost its answer and the file holds exactly what that save sent (`unanswered`), when the file's revision is taken as the base and the save made again, or by a sync that found the file changed under unsaved edits, and cleared by a reload; `saving`; `reads`, counted at each read anew (`load`, `reload`, a sync adopting a changed file), on which the view store fits the sheets and the page's question is answered no; `install(form, revision)`, a form read elsewhere put in place as saved, without history, a gesture or a lost answer, as the underwriter app puts its sheets, no read, so the app's view keeps its zoom; and the gesture setters `pushSnapshot` (the form recorded for undo, the redo stack cleared, a burst of nudges' first), `setFormRaw` (the form replaced without history, `dirty` recomputed, except while a gesture is under way, whose end works it out once rather than at each step, `flush` and `sync` working it out afresh meanwhile, so Save with the pointer held saves the form as dragged and a changed file leaves it stale), `beginGesture(before, stop)` (a gesture under way on the form as pressed, `stop` ending its pointer tracking) and `endGesture` (the gesture finished: the form as it found it recorded for undo, the redo stack cleared, and nothing while the form is as it found it, compared through `canonicalJson`, so a drag held at a limit or brought back where it began records nothing and keeps redo; `dirty` worked out either way), so a drag is one undo step; `change`, `pushSnapshot`, `undo` and `redo` finish a gesture under way first, stopping it, so its later steps never write over them and its undo step comes before theirs, and a form read anew drops it. |
| `frontend/src/stores/useWorkbenchViewStore.ts` | `useWorkbenchViewStore`, the view's own state, neither saved nor undone: `mode` (`build` or `preview`), `schemaOpen` (the schema's pane is open, in either mode, kept as the mode or the sheet changes), `underwriterApp` (the sheets are the underwriter app's, set by `openRelease`: Preview shows the preview store's quote rather than the form's sample), `pageId` (null until chosen; `activePage` reads the form's first, and `shownPage`, in Preview, the sheet chosen while it shows, else the first that shows, else null), `selectedId`, `sheetSelected` (the showing sheet's own panel is open, never with a component selected), `sectionId` (the selected section, its panel open, never with a component selected or the sheet's panel open), `zoom` (25% to 200% in whole percents, `ZOOM_STEP` 10%), `fitted` (the sheets have been fitted since the form store last read a form, cleared when the form store's `reads` moves and never by a save or an undo; a zoom chosen since is kept), `creating` (a component or a section being dragged out of the palette, its `PaletteType`, with the pointer), `movingSection` (a section whose header is being dragged, and the place it would move to), `heldSize` (the sheet's size as pressed, its width and its height as drawn while building, while one of its handles or a section's is dragged, else null), `panelWidth` (360 to start, 320 to half the window), `schemaCollapsed` (the schema's tables shown collapsed, by name, a renamed table's following it through `schemaTableRenamed`), `schemaDetails` (the column whose details are open and which: its label and rules, its database's or where it is used; or null) `schemaScroll` (how far the schema editor is scrolled) and `schemaSearch` (the text filtering it, `""` for none), so the pane opens again as it was closed, `schemaWidth` (the schema's pane's, `SCHEMA_FULL_WIDTH` to start: 910, the editor's 896px at full stretch beside a 10px scrollbar and the 4px drag handle), `copied` (the component Ctrl/Cmd+C copied, as it was then, with the section it was in, or null; kept while the editor is open), `sectionsOpen` (the sections the underwriter opened or closed in Preview and the app, by id, `true` open and `false` closed, a section not in it as its `collapse` starts it, set through `setSectionOpen`, emptied as the preview store's `opened` moves, so a quote opened in the app starts each section again, and a section the form no longer has forgotten as the form store's form changes), and the `sheet` and `viewport` elements and the schema's pane, `schemaPane`; `previewSections` (a sheet's sections that show for a `SheetVisibility`, each with only its components that show, in order); `showMode` (either mode, nothing selected), `setSchemaOpen` (the schema's pane opened or closed, the selection kept), `showPage` (a sheet, in either mode, nothing selected), `select` (a component, closing the sheet's panel and the section's), `selectSheet`, `selectSection`, `setZoom`, `zoomBy`, `fitZoom` (the viewport's width less the padding over the showing sheet's width, in Preview the sheet's `shownPage` gives for the sample, or the app's quote, 100% while none shows, through `sheetGeometry.fitZoom`, clamped through `setZoom`), `setCreating`, `setMovingSection`, `setPanelWidth`, `toggleSchemaCollapsed`, `setSchemaDetails`, `setSchemaScroll`, `setSchemaSearch`, `setSchemaWidth`, `setCopied`, `setSheet`, `setViewport` and `setSchemaPane`; `openFolds`, the properties panel's folds open, by `foldKey` (a `PanelKind` and the fold's title), none to start and kept while the editor is open whatever is selected, toggled through `toggleFold`; and `widgetPanes`, the pane each component's properties panel last showed, by component id (a `WidgetPane`, `config` or `display`), set through `setWidgetPane`, `exportSheets`, the sheets added to each Export's workbook of cells by component id, holding no cells yet or emptied, set through `setExportSheets`, and `exportCollapsed`, its sheets shown closed, in lower case, set through `setExportCollapsed`; a component the form no longer has (deleted, or read away) forgotten in both as the form store's form changes. |
| `frontend/src/stores/useWorkbenchPricingStore.ts` | `useWorkbenchPricingStore`, the sample priced live in Preview: `pricer` (the view host's `Pricer`, null while the view is away), `price` (a `SamplePrice`: a `ShownPrice` and the basis it was priced for), `error` (why the last pricing failed, until one succeeds) and `pricing`; `setPricer` (null also cancels), `schedule` (on the next task, while a pricer is set), `cancel` and `priceNow`, through the `pricingLoop` the preview store shares, the pricing itself the store's own: an answer after the pricer changed dropped, nothing priced, leaving no price and no error, while the sample has nothing typed (`quoteEligible`), no price and what is wrong while a typed index has a problem (`quoteIndexProblems`), and a price stamped with `previewBasis`, the form's `pricingBasis` and the editor's pricing context. `PricingContext` and `pricingContext()`: the document's `executionGeneration`, the graph's `structuralFingerprint` with its submodels' definitions (`submodelsText`), the active source and the data epoch (`useDataEpochStore`); `contextKey` makes one string of it; `usePricingContext()` subscribes to each part and answers that string, so a price made in another context shows stale in Preview, Preview prices again. `Pricer`: prices a form's sample on the pipeline open in the editor (`priceWorkbenchSample`). `quotePricer` and `setQuotePricer`: a host's `QuotePricer`, the underwriter app's, which prices a quote typed into a form in place of the pipeline; null in the builder. |
| `frontend/src/stores/useWorkbenchPreviewStore.ts` | `useWorkbenchPreviewStore`, the underwriter app's quote, never undone: `quote` (rows by table name, as typed), `price` (a `SamplePrice` for the quote), `error` (why there is no price, as the bar says it), `pricing`, `exporter` (what runs an Export of the quote, a `CellsExporter`, which the app sets while the quote open may be exported, `setExporter`), `readOnly` (a quote that may not change: `setCell` and `setRows` change nothing and nothing is priced) and `renews` (whether the quote is a renewal whatever is typed, as one made with Renew is), which its cells do not say (`setRenews`); `ownPricer` (what prices a quote being amended in place of the host's quote pricer, null for any other) and `amend` (as `adopt`, with it: priced at once, since one put back on its sheets is of other values than its price, until anything else is put on the sheets); what takes no typing follows from what the quote says it is (`lockedNow`, `lockedColumns` of the form, the quote's transaction type and `renews`): `setCell` sets none of those columns and `setRows` keeps their cells as the quote holds them, row for row, through `withLocked` (`utils/sheetVisibility.ts`, which Preview's `setRows` keeps its sample's through too), so rows an Import sets whole change none; `setCell` (`withCell`) and `setRows`, each scheduling a pricing; `open` (a quote in place of the one there, with its price, read only or not, a pricing waiting or under way dropped, and one scheduled while the quote may change and has no price, counting it in `opened`, how many quotes have been opened, which the view store watches to start the sections again); `adopt` (the same for the quote open already, its own values back, as a save's answer or a draft restored leaves them, `opened` unmoved, so the sections the underwriter opened and closed stay so); `setReadOnly` (a pricing scheduled when the quote is let change); `schedule`, `priceNow` and `settle` through the shared `pricingLoop`, `open` cancelling what waits; its pricing prices nothing while the quote is read only, the form is not read or no `quotePricer` is set, leaves no price and no error while nothing is typed (`quoteEligible` with the columns the app sets, `appSetColumns`), prices nothing again while the price is for the quote's `valuesBasis`, and otherwise prices through the `quotePricer` whatever the cells hold, keeping the price with `valuesBasis` of the whole schema, the columns the quote hides and the quote, or "Pricing failed: …", unless another quote was opened or the quote pricer changed meanwhile, when the answer is dropped; `settle` prices at once what waits for the pause and waits for the pricing under way, again for a value entered meanwhile, until nothing waits and nothing runs, as a save does before it reads the price. `importer`, set by `setImporter`, is what runs an Import on a quote's values (`QuoteImporter`, its id, the values and the file picked), which the app sets for its release; `exporter`, set by `setExporter`, what runs an Export of the quote open. |
| `frontend/src/stores/pricingLoop.ts` | `pricingLoop(priceOnce)`, the loop Preview's sample and the app's quote are priced through: `schedule` (on the next task, each call before then joining that pricing, so the values one action sets, a row added to every table a grid shows, say, are priced once; there is no pause to wait for typing, since a value reaches the quote only once entered), `cancel` (what waits and the one more asked for dropped, a pricing under way left to finish), `priceNow` (one pricing at a time, and once more when asked again meanwhile) and `settle` (what waits priced now, then waited for until nothing waits and nothing runs); `priceOnce` is the store's own. |
| `frontend/src/stores/useDataEpochStore.ts` | `useDataEpochStore`, the data the pipeline reads as an `epoch`, `moved` by every write of a data file through the Files panel and every Data Input import that completes, so a price made on the data before is stale; a file changed outside Haute is not seen. |
| `frontend/src/utils/sheetGeometry.ts` | Placing sections and components on a sheet, in unzoomed pixels: `GRID` (8), `snap`, `moveRect` (where a dragged component is on the sheet before it lands, unsnapped), `resizeRect` (by a `Handle`, the opposite edges kept, no smaller than a minimum), `grownRect` (grown or shrunk from the bottom-right corner by what is given, unsnapped, as a nudge moves, never under its least size), `freePlace` (where a component added without a pointer goes in a section: the first grid place, row by row from the top and left to right, a grid step in from the section's top and left and `SECTION_FIT_GAP` clear of every component, else below them all, at the left edge when as wide as the sheet), `placeAt` (where a new component's top-left corner is on the sheet before it lands, unsnapped), `contentRight`, `MIN_SHEET_WIDTH` (240, the widest of the kinds' least widths), `leastSheetWidth` (the least a sheet holding components can be across: as far right as they reach, and `MIN_SHEET_WIDTH`), `BLANK_SHEET_WIDTH` (1280, a new form's sheet, as the server's blank form has it), `contentBottom` (how far down components reach, 0 for none), `MIN_SECTION_HEIGHT` (48), `SECTION_FIT_GAP` (16), `NEW_SECTION_HEIGHT` (160), `SECTION_HEADER` (24, the bar above each section while building), `COLLAPSE_BAR` (32, the bar above a section the underwriter can close, in Preview), `EDGE_HANDLE` (40 along an edge and 8 across it, the selected section's handle and each of the sheet's), `BLANK_SECTION_HEIGHT` (560, a new sheet's one section, the whole sheet until another is added, as the server's blank form has it), `leastSectionHeight` (the least a section holding components can be: as far down as they reach, and `MIN_SECTION_HEIGHT`), `sectionsHeight` (sections one under the next, their heights summed, with no bars), `leastSheetHeight` (the least a sheet's sections can be tall, its last as short as its components let it be: the others' heights summed and the last one's `leastSectionHeight`), `fittedSectionHeight` (`SECTION_FIT_GAP` below its lowest component, never under `MIN_SECTION_HEIGHT`, which an empty one is), `stackSections` (each section with its `top`, the heights above it summed and a `header` above each, the same for every section or each section's own, as a `Stacked`), `stackBottom` (where a stack ends, its heights summed), `cutRun` (the run of overlapping components a line across a section at a height would cut through, from the top of the highest to the bottom of the lowest, or the height to itself while it cuts none), `clearLine` (the line across a section nearest a height that cuts through none of its components: the nearer edge of the run `cutRun` gives), `sectionAt` (the stacked section whose band holds a height on the sheet: the first above them all, the last below them all), `sheetHeight` (the stack's bottom, nothing under the last section, or `MIN_SECTION_HEIGHT` for a stack of none), `fitZoom` (the zoom at which a sheet's width fits the viewport across, in steps of 5%, never past 100%), `readingOrder` (components row by row from the top, each row left to right: a row the topmost component not yet read and every one whose top is above its middle; a tie kept in the order given), `SHEET_PADDING` (32) and `HANDLES`. |
| `frontend/src/utils/sectionCollapse.ts` | Sections the underwriter closes and opens (specs/workbench, Collapsing): `COLLAPSE_STARTS` (how one starts, in the words its building bar and its panel use: Starts open, Starts closed), `collapses` (whether a section's `collapse` is other than `never`), `SectionFill` (`changed`, how many of a section's fields that show have changed from what a new quote starts them with, each once, and `broken`, how many of their cells break their column's rules), `sectionFill` (a section's, as Preview draws it, its components those that show, from the sheet's values: its fields that show (`takesTyping`, `fieldKey`), those `changedColumns` counts, and the cells `problems` marks in them, row by row), `sectionOpen` (whether Preview draws a section open: always while it does not collapse, else as `sectionsOpen` holds it, else while it starts open or its fill counts a change) and `closedSection` (a section as drawn closed: its bar alone, no height and no components). |
| `frontend/src/utils/quoteIdentity.ts` | The quote's identity, its reference under the name the form gives it and its option: `DEFAULT_REFERENCE` (the reference's name until renamed, the one place the view names it) and `QUOTE_OPTION`; `referenceName` (the form's name for the reference, quote_details' first column's); `identityColumns` and `identityNames` of a reference's name, as the server makes them; `ledBy` (the reference's name when a block read alone leads with the identity, a bare Text column and a bare Integer quote_option, whatever the first is named) and `tableReference`; `isQuoteKey` and `isManagedDetail`; `TRANSACTION_TYPES` and `entryType`, which `tests/test_workbench_form.py` holds to the server's, `TRANSACTION_NAME` and `ENTRY_COLUMNS`, the columns saying what an entry is, which lead that table, `ENTRY_DETAILS`, each one's name checked as `QUOTE_DETAILS`' are, `isEntryDetail`, `detailsHome` (which of Haute's two tables holds a detail) and `entryDetails` (the one row a rule on an entry reads: quote_details' with those over it), `transactionType` (of a quote's values), `fromInception` (whether such a row is a cancellation from inception) and `lastDay` (the last day a policy covers, by the form's `CoverEnds`); `isIdentityColumn` (of a table, by name, among those leading it), `identityCount` (how many lead a table: both when its first two are the identity as Haute makes them, else none) and `sheetColumns` (a table's columns the sheets can show and test, the identity left out); and Haute's quote_details table, `QUOTE_DETAILS_NAME`, `detailsColumns` (each column's name and type in order, the reference under the given name before `QUOTE_DETAILS_AFTER_REFERENCE`, as the server names them), `QUOTE_DETAILS`, each column's name checked, typed so a name the table no longer has does not compile, which is how the app names the columns it reads (the reference, the quote's name, the renewal tick and the Quotes page's listed columns, `QuoteDetailName`), and `managedDetails`, the columns the app sets, the reference among them, named through `QUOTE_DETAILS`, which `workbenchForm.ts` exports again, held here as `workbenchForm.ts` and `sheetVisibility.ts` import each other and both read them. |
| `frontend/src/utils/entryTyping.ts` | Who fills each column of Haute's own tables, and on which entries, as the server's `typed_on`, `worked_out`, `request_inputs`, `kept_whole` and `locked_inputs` say: `typedOn`, `isWorkedOut`, `isUntested` (whether no condition tests a column: one Haute works out or makes, or the fee, which the pipeline fills on a new quote), `keptWhole`, `requestInputs`, `isLockedInput` and `takesRule` (whether a column takes a rule or a default); `VERSION_DETAILS`. |
| `frontend/src/utils/transactionDetails.ts` | What each entry charges, as every form's transaction_details holds it, by the rules `src/haute/_workbench_transaction.py` applies on the server, both held to `frontend/src/utils/__tests__/fixtures/transactionDetails.json`: `isTransaction` (whether a table is Haute's transaction_details), `isChargeColumn` (whether a column holds what an entry charges), `isHauteColumn` (whether one is Haute's, any other there being the project's own), `isMoney`, `isChargeWorkedOut` (one Haute works out) and `isFee`; `chargeTypedOn` (the entries an underwriter types one on) and `isPricedOn` (whether the pipeline fills one on an entry); `chargedAmounts` (what an entry's `charge` says it charges, by the columns that hold it) and `amountCharged` (what one of those columns holds); `roundedAmount` (an amount to its decimal places, half away from zero by the digits it is written with, as the server rounds it); `hauteColumnTakes` (whether a project may set something on one of Haute's columns) and `withAmountsShown`, the table with every amount showing its numbers as the premium does. |
| `frontend/src/utils/indexText.ts` | A many-row table's index as text, which the canvas reads apart from the sheets' rules: `indexTextLimit` (the first bound a Text one is past), `keyText` (a key's value as a message says it) and `listed` (several, as a message lists them). |
| `frontend/src/utils/workbenchForm.ts` | Pure operations on the form, each returning a new form (a layout change, `setSectionHeight`, `updateWidget` and `placeWidget`, through `editLayout`, copying only the sheet, the sections and the component it changes, so every other part stays the object it was): `nameTaken` (whether a name is another table's or column's whatever its case), `sampleHolds` (whether a row of the sample, or of the version it changes, holds a value under a name, which a rename onto it would take), `newPartId` (a sheet's, a section's or a component's id, as the form folder's files name them: its kind, `sheet`, `section`, `table`, `collection`, `chart`, `heading`, `import` or `export`, then `_` and four random lowercase letters or digits, drawn again while the form holds it; `duplicateWidget` and `pasteWidget` give copies one), `TABLE_ROWS_MAX` (50) and `COLLECTION_COLUMNS_MAX` (12), the limits the properties panel takes, as the server's form has them, `uniqueName`, `readableName`, `allWidgets`, `allSections` and `pageWidgets` (a sheet's components, section by section); the sheets, `createPage` (named in turn, as wide as the last sheet, `BLANK_SHEET_WIDTH` for none, always shown, holding one section `BLANK_SECTION_HEIGHT` tall), `addPage`, `renamePage`, `movePage` (to another place in the tabs' order), `setPageShowWhen`, `setPageWidth` (whole pixels, never under `leastSheetWidth`, the form as given while the sheet is that wide already or for a width the file cannot hold), `setPageHeight` (its sections' heights summed, `sectionsHeight`, set through its last section's `setSectionHeight`, so never under `leastSheetHeight`) and `removePage` (never the last); the sections, `findSection` (a section with its sheet and its place on it), `createSection` (named in turn on its sheet, "Section N", `NEW_SECTION_HEIGHT` tall, always shown, never collapsing and with no description, empty), `addSection` (at a place on the sheet, or the end), `splitSection` (a new section started at a line down a section, the components whose top is there or below moving into it and keeping their places, the section keeping the height above the line but never less than what stays in it reaches), `renameSection`, `setSectionShowWhen`, `setSectionCollapse`, `setSectionDescription`, `setSectionHeight` (whole pixels, never under `leastSectionHeight`), `fitSection` (`fittedSectionHeight`), each the form as given while the section is that tall already, so no edit is recorded, `moveSection` (to another place on its sheet) and `removeSection` (with its components; never a sheet's last); the components, `findWidget` (a component with its sheet, its section and its place in it), `createWidget` (given the form, which names it, `nextWidgetName`, and its id none of the form's: a Table 720 by 200 with 3 rows and `TABLE_OPTIONS`, numbered, compact, lined between rows, striped, not fixed, its header as written and framed, its text 12px, its header the same size, bold, level and unwrapped, thin solid lines and a thin frame, each colour the theme's, and no column looks, a list of its own, a Collection 720 by 120 with 3 columns and `COLLECTION_OPTIONS`, its labels above, comfortable and framed, its text 12px, its labels the same size, as written, neither bold nor wrapped, at their fields' start and two fifths of a field wide beside their boxes, its boxes' borders thin and solid, their values placed as their types put them and each box as wide as its label leaves, a thin frame, each colour the theme's, with no spacers and no column looks, each a list of its own, a Chart 480 by 280 with `CHART_OPTIONS`, its rows numbered, of columns, upright, unstacked, its legend at the bottom and no data labels, each with no title and no fields, or a Heading 480 by 48 with `HEADING_OPTIONS`, medium and aligned left, with no text or description; always shown, its keys in the file's order; a Table no smaller than 240 by 96, a Collection than 160 by 72, a Chart than 240 by 160, a Heading than 80 by 24, `widgetKinds.ts`), `keptInside` (where a component may sit in a section as near a place as it can, never across its top or bottom, at its top when taller than it, and so across its sheet, never past its right edge, at its left when wider than it), `addWidget` (into a section under the name it holds, kept inside it and its sheet's width), `nextWidgetName` (a new component's name: its kind's word, `table`, `collection`, `chart`, `heading`, `import` or `export`, `_` and the first number from 1 that makes a name no component of the form has whatever its case), `copyName` (a copy's name: its original's without a final `_` and digits, then `_` and the first number from 2 that makes a free name, so "layers" gives "layers_2" and "table_1" gives "table_2"), `componentNameProblem` (why a name cannot be a component's, or null: blank or not an identifier (`ASCII_IDENTIFIER_RE`, as a column's), one Windows keeps (`con`, `prn`, `aux`, `nul`, `com1` to `com9`, `lpt1` to `lpt9`, whatever their case), or another component's whatever its case, in words the panel shows), `renameWidget` (a component given a name, refusing one `componentNameProblem` refuses; moving it, within its section or to another, never changes it), `updateWidget` (a `WidgetPatch`, a Table's `rows` or options, a Collection's `columns` or options, a Chart's options and a Heading's `text`, `description` and options each refused on the other kinds, the look a Table and a Collection share (`SharedLook`: `density`, `frame`, `font_size`, `header`, `header_font_size`, `header_bold`, `header_wrap`, `header_color`, `header_font_color`, `frame_color`, `frame_weight` and `column_looks`, the keys both kinds' options hold) refused on the rest, and a `title` or `fields` refused on a Heading), `placeWidget` (a component moved to a place in a section, its own or another of its sheet's, a section of another sheet refused, kept inside it and its sheet's width, at the end of the other's components so drawn over them), `moveWidget` (a component moved within its section, kept inside it and its sheet's width, as a nudge moves it), `removeWidget`, `duplicateWidget` (`COPY_OFFSET`, 16px, below and to the right, kept inside its section and its sheet's width, just after its original in the form's order, so just over it, a new id and the name `copyName` gives) and `addWidgetInFreePlace` (a new component of a kind and size, no wider than its sheet, into a section at `freePlace`, the section growing to hold it below its foot, with its id); `pasteWidget` (a copy of a component copied before into a section, where it sat, moved `COPY_OFFSET` down and to the right while a component in the section sits at exactly that place, kept inside the section and its sheet's width through `addWidget`, last in its order, a new id and the name `copyName` gives as it is pasted, and what it shows or tests of a column the schema has lost since left out, its fields' conditions included, as removing the column took it out of every component then); a component resized past its section's bottom, or one taller than the section it is put in, growing the section to hold it, and one resized past its sheet's right edge, or wider than the sheet, widening the sheet (`holdWidget`: the section's height at least the component's `y` plus `h`, the sheet's width at least its `x` plus `w`), never shrinking either; what they show, `showsFields` (whether a component shows schema columns: a Table, a Collection or a Chart, never a Heading, which `shownFields` gives none, `toggleField` and `moveInOrder` refuse, and a column or table removed passes by), `rowsShown` (the tables a Table's or a Collection's fields come from: many-row or one-row), `tableGrain` (a table's rows: `one`; a many-row table's by its index, `numbered:<table>` for a numbered one, `typed:<name>=<type>` for a typed one and `values:<file>/<column>=<type>` for one of values, so a table's inputs and outputs share one grain and two tables whose indexes line up share one), `chartGrain` (a Chart's, from the schema alone: the grain of its first field's table, else of its `category`'s, else null), `plottable` (a number column other than a numbered index, what a Chart plots), `labelColumns` (the columns that can label a Chart's rows: those of the many-row tables of its grain, other than a numbered index), `orderItems` (a component's order: its fields, each an `OrderItem`, with a Collection's spacers among them where they sit, which the operations below write back whole, a Collection showing no fields keeping no spacers), `toggleField` (a field shown at the end of the order, after any spacer there, or one no longer shown taken out with its place in the count, so the spacers after it keep theirs, and a Table's or a Collection's look for a column it no longer shows dropped, as every operation writing the order back drops it, so removing a column or a table drops its looks too), `moveInOrder` (a field, or a Collection's spacer, from one place in `orderItems` to another), `addSpacer` (a Collection's, after its last field) and `removeSpacer` (the spacer at a place in `orderItems`), the two refused on the other kinds ("Only a Collection has spacers"), a Table's columns' and a Collection's fields' looks, `PLAIN_COLUMN_LOOK` (none of its own, both its aligns `auto`, always shown), `COLUMN_WIDTH_MIN` and `COLUMN_WIDTH_MAX` (24 and 1000 pixels, as the server's form has them), `LABEL_WIDTH_MIN` and `LABEL_WIDTH_MAX` (1 and 99, the percentage of its field a Collection's label beside its box can take, as the server's form has them), `columnLook` (a column's look, its `show_when` included, or `PLAIN_COLUMN_LOOK` itself while it has none), `hasOwnLook` (whether a look sets anything but its `show_when`) and `setColumnLook` (a column the Table or the Collection shows given a look over the one it had, a `show_when` left with no conditions written as always, `all` of none, a new one after the others, one that comes to change nothing taken away, and `clear` putting back all but its `show_when`; refused on a Chart or a Heading, or a column it does not show), and `shownFields` (each field with its column in the schema given, or null); `widgetName` (the kind with its title, a Heading with its text, or the kind alone while blank) and `widgetProblems`, what stops a component showing what it should (no fields, a Heading's text blank, a column gone, a table of the other kind, tables whose rows do not line up (keyed differently, or, in a Table, many-row input tables whose rows a column gives differently or one a column gives beside one it does not), a Chart's field that is not `plottable`, the column labelling a Chart's rows gone or not lining up, a pie of many rows with more than one field) and what stops its conditions, or a field's, doing what they say, each a `WidgetProblem` naming its component, a field's naming the field by its label too, and `pageProblems`, a sheet's, each a `PageProblem` naming its sheet, and `sectionProblems`, a section's, each a `SectionProblem` naming its section (`sectionName`, `Section "Cover"`): a condition that cannot hold as written (`conditionFault`), a value that is not one of its column's allowed values, a `show_when` or a group whose number `match` asks for more conditions than it holds, and a sheet, section, component or field nothing could show again once hidden (`neverShown`); `conditionText` and `showWhenText`, a condition and a `show_when` read as a sentence by the columns' labels, a field tested against by its label and its days as `+ 365 days` or `- 30 days`, for the eye's title; the sample, `withCell` (one cell, empty rows added up to it), `withTyped` (the tables a cell typed changes: its own, and as Cancelled from inception is ticked or unticked its date, what the cancellation is charged and whether the fees are refunded, once), `withSampleCell` (the same on the sample), `withSampleRows` (several tables' rows as one edit), `newQuoteSample` (the sample started again as a new quote, a copy of `newQuoteValues`, the form itself while it is one already) and `isNewQuoteSample` (whether the sample holds a new quote's values and nothing else, by `canonicalJson`, so a row left empty in a grid counts), `padRows` (rows made up to a length with empty ones) and `setTableRows` (the rows a Table's grid starts with, through `updateWidget`, and its grid started again in the sample at them: the input tables it shows, `gridInputTables` (those of the many-row columns it shows that are typed into), keeping their rows up to the last holding a cell that says something (`cellSaid`) in any column of any of them, empty rows making up the rest, or none while nothing does); `setCoverEnds`, when cover ends, and `setAmendDays`, for how long a bound quote can be amended; `pricingBasis`, the schema, the columns `sheetVisibility` hides for the sample and the sample as one string (`valuesBasis`, memoised per form), then when cover ends; `linedUpOutputs`, each many-row output table shown lined up through `pricedRows` with a grid's rows of the first many-row input table shown keyed alike, read through the quoted schema, which a Table's grid and a Chart share; `answeredOutputs`, output tables shown without an input table lined up with the first one's answer, its rows as priced and each other's row matched by its index's value, as text, nothing before a price, which a Table of output columns alone and a Chart of them share; `createSchemaTable` (leading with the quote's identity under the form's name for the reference, `identityColumns`); `renameReference` (the reference renamed in one step: quote_details' first column, every table's head and every use, an Export's file name's token among them) and `referenceNameProblem` (why a name cannot be the reference's, the server's refusals and a column any table holds under it, whatever its case), `createSchemaColumn` (for a place in its table, the end unless given, of the type of the column above it, Text first in the table or under the identity or the index) and `createIndexColumn` (`table_index`, an Integer, `index` `numbered`); `addSchemaTable`, `updateSchemaTable` (its name; neither its rows nor its blocks), `moveSchemaTable` (to another place in the schema, never quote_details, and nothing above it), `removeSchemaTable` (its columns taken out of the widgets that show them, a Collection's spacers keeping their places among the fields left, and the conditions that test them, its rows out of the sample, a Chart labelling its rows by one of them numbering them again), `setSchemaTableRows` (the columns' defaults cleared for many, then `withIndexAsNeeded`), `addSchemaColumn` (to a block, at a place in it, then `withIndexAsNeeded` and `withIdentityPlaced`), `moveSchemaColumn` (within a block or to the other, never the identity nor the index after it, nor anything above them, the index moving between the blocks only as `withIndexAsNeeded` moves it, then `withIndexAsNeeded` and `withIdentityPlaced`, a table left with no inputs losing its rows in the sample: Control flow 18), `updateSchemaColumn` (nothing of the identity, and of the index only what `_check_keys` lets it hold), `setIndexKind` (how the index gets its values, `numbered`, `typed` or `values`: leaving `typed` clears its placeholder and leaving `values` its allowed values and their source, which `useParamsColumn` sets on an index of values as on any column), `changeSchemaColumnType` (the range and the number format dropped for a column no longer a number, the allowed values, with the params file they came from and a row for each, for one that `takesOptions` no longer: True/false or Date, and the default for one that becomes or stops being True/false, or becomes a Date while it is not a day (`isDay`)) and `removeSchemaColumn` (taken out of the widgets, a Collection's spacers keeping their places, the conditions and the sample, a Chart labelling its rows by it numbering them again, then `withIndexAsNeeded` and `withIdentityPlaced`), both leaving the identity's columns as they are; `gridInputTables`, `plottable`, `labelColumns` and the conditions' columns leaving the identity out, through `sheetColumns`; `fieldUses` (the components showing a table's columns, or one of them, a Chart's `category` included), `conditionUses` (the sheets, sections and components whose conditions, or whose fields' conditions, test a table's columns, or one of them, or test a column against one), `buttonUses` (the Imports and Exports using a table, filling it, giving a parameter one of its columns, exporting it or writing one of its columns into a cell, or one of its columns, reading it, giving it a parameter or writing it into a cell) and `fieldColumn`; `columnNameProblem` (an ASCII identifier that is not one of `PYTHON_KEYWORDS`, the server's `is_frame_label`); and `schemaProblems`, what would stop the schema being the pipeline's tables, each a `SchemaProblem` naming its table: a table's name through `apiInputLabelIssue` with the document's reserved labels, a column's name through `columnNameProblem`, unique in its table, a many-row table of outputs alone without a key, a table's port (`<name>_input`, `<name>_output`) held to the port rules, an input column's range and allowed values, allowed values on a column that cannot have them, allowed values typed in rather than read from a params file (`options_source` null), a second column giving a table its rows, a one-row input column's default, the fee's two each named (`columnDefaults`: each default a column holds, with its setting, its label and how a problem says it; `defaultProblem`: a tick for True/false, else text `cellProblem` passes), and a table without the identity whose own column takes either of its names, in the server's words (`identityClash`), a table without the identity named for nothing else. `Widget` and `ColumnType` are derived from the generated form types. Haute's quote_details table: `QUOTE_DETAILS_NAME`, `QUOTE_DETAILS`, `detailsColumns` and `managedDetails`, from `quoteIdentity.ts`, and `isQuoteDetails`. A rename through `updateSchemaTable` or `updateSchemaColumn` changes every use of the old name (`renameTableUses`, `renameColumnUses`: fields, Chart categories, looks, conditions, Imports, Exports and sample keys; a block's column's texts go with it, `renamedColumnTexts`, and texts the block still holds under the new name, for a column the schema no longer has, give way to them, so a column never has two entries, the renamed column having those while it has none of its own), and one onto a name the table or schema holds whatever its case (`nameTaken`) is refused, the schema pane saying why. The Imports and Exports: `ButtonWidget` and `isButton`, `showsFields` (a Table, a Collection or a Chart; neither a Heading nor a button), `createWidget`'s Import (`IMPORT_SOURCES`, each format's settings as a new Import starts them, a CSV first) and Export (`exportTargets`, likewise, its file name starting from the form's reference and option, `exportFileName`), `setImportFormat` and `setExportFormat` (a format's settings started afresh, an Export's `file_name` carried between files and its `headers` and `values` between a CSV and a workbook of a sheet per table, Excel chosen from another format a sheet per table, and choosing Excel for a workbook of cells nothing), `setExcelLayout` (`tables` or `cells`, a workbook of a sheet per table or of cells, the `file_name` kept, a workbook of cells' `values` `formatted`, the other's settings started afresh and, to cells, the `tables` dropped), `cellColumns` (the columns a cell can be given: a one-row table's, as a sheet shows them, `sheetColumns`), `addExportCell` (a cell of a column on the last cell's sheet under its address, `nextCellAddress`, its label under the last cell's label while that has one, or `Sheet1` at `A1` with no label for the first), `setExportCellColumn` (its label and its empty text taken away, as they were the last column's, and its True/False text while the column it is given is not True/false), `updateExportCell` (its sheet, its address, its label's address, its label or its empty text, the form as given while nothing changes), `cellsBySheet` (an Export's cells, each sheet's together, sheets in the order first named whatever their case, and each sheet's cells in their order) and `cellSheets` (its sheets' names in that order, as first spelled), `groupExportCells` (the cells written in that order, each cell and each table written to one of their sheets under its first spelling), `placeExportCell` (a cell of that order put at another place in it, given a sheet, the cells written in that order), `addExportCellTo` (a cell added under a sheet's last cell, or at `A1` with no label on a sheet with none, the cells written in that order), `renameExportSheet` (a sheet's cells and tables given a new name, whatever its case), `cellClashes` (each place a workbook of cells writes two things to, said with what clashes: an address of a sheet written by more than one cell or label, a block over an address written already, or a block over an earlier block, from `cellsPlaces`, the one reading of where a workbook of cells writes that `cellsProblems` takes too), `LABEL_POSITIONS`, `labelAddress` (the cell above, under, left or right of an address, null past the sheet's edge or for an address that is not a cell) and `labelPosition` (where a cell's label is: none, one of the four, or null for anywhere else), `setExportCellTrueFalse` and `setExportBlockTrueFalse` (its True/False text, a `TrueFalseText` or null for TRUE and FALSE, the form as given while nothing changes), `TRUE_FALSE_PRESETS` (TRUE / FALSE, null; X / blank; blank / X; Yes / No) and `trueFalsePreset` (the preset a text is, null for one of its own), and `removeExportCell`, `addExportBlock` (a block of a table with no columns, headed by labels, at `A1` of a sheet named by the table, with no True/False text and no column's texts), `updateExportBlock` (its sheet, its address or its header, the form as given while nothing changes), `removeExportBlock`, `addBlockColumn`, `moveBlockColumn` and `removeBlockColumn` (its texts taken out with it), `blockColumnText` (the texts of its own a block's column has, its `label` and its `empty_text`, each blank while it has none) and `setBlockColumnText` (them changed, for a column the block holds, its entry taken away once both are blank and a new one put after the others, the form as given while nothing changes), `updateImportSource` and `updateExportTarget` (a format's own settings, a workbook of cells' its file name and values, refusing one the format lacks, the form as given while nothing changes), `setImportTable` (the column names dropped), `setImportMode`, `setColumnName` (blank taking it out), `setImportQuery` (the parameters its query stops holding dropped), `queryParameters` (the `:name`s a query holds, in order, once each, outside its quoted text and comments, a `::` cast none), `pathParameters` (the `{name}`s an API's path holds, once each), `heldParameters` (a source's parameters: its query's, else its path's and, for a POST, every one it sends), `setImportPath` (a GET's parameters its path stops holding dropped; a POST keeps them, as it sends them all), `setImportLookup` (the field an Import is offered beside, or none), `bindParameter` (a query's or an API's), `importColumns` (the columns of a table an underwriter types: neither the identity, a numbered index nor an index of values, but a typed index, nor in quote_details the managed columns, nor in transaction_details one of Haute's), `parameterColumns` (a one-row input table's columns), `toggleExportTable` (an unticked table's name dropped), `fileNameTokens` (each `{name}` a file name holds), `cellAddress` and `sheetNameProblem` (an address split, and why Excel refuses a sheet's name, as the server's `cell_address` and `sheet_name_problem` decide them) and, in `widgetProblems`, `importProblems` and `exportProblems` (to a workbook of cells, `cellsProblems`); removing a table or a column and pasting a component drop what an Import or an Export used of it (`dropButtonUses`), but for an Export of cells, whose cells and blocks keep naming it, a problem (`keptUses` the Exports keeping a column or a table). What renames, removes or moves a table or a column does so in the version the sample changes too (`previousRows`), and `pricingBasis` ends with the previous version and the sheets, so an MTA is priced again when only either changes: what the sheets hide of the version too says what the MTA holds of it. |
| `frontend/src/utils/sheetValues.ts` | The values typed into a sheet, the sample or a quote (`RowsByTable`): `cellKey`; `ROW_KEY` (`$row`, the field of a row that names the stored row it is on the sheets of a quote opened to amend) and `isStoredRow` (whether a row names one); `filled` and `rowFilled`, a value and a row as the server counts them (a tick or text other than blank, in any column but a numbered index); `cellSaid` (whether a cell says anything, a box said to be unticked among it, the server's `cell_said`); `indexKey` (which row a cell of an index typed or of values names, its text typed for the index's column and compared as `indexIdentity` compares it, so `03` and `3` name one row of an Integer index); `presetRows` (a table's rows as its index of values gives them, the server's `preset_rows`: each value's row the first holding it there, the rows holding nothing there filling the rows left in order, each holding its value, any other row left out, and on a cancellation no row of a value none of them holds; the rows themselves without one) and `withPresetRows` (the values with every such table's rows read so, as a cancellation's where what they hold says it is one or the caller does, the values themselves while no table has one); a number as the server types it read by the one grammar for a typed number (`readTypedNumber` and, for an Integer column's whole number, digits alone exactly however large, `readTypedWhole`, in `frontend/src/utils/typedNumbers.ts`; specs/frontend-shared high-level, "Typed numbers": a comma only between groups of three, so `1,5` is not a number), held with `filled` (text holding only the typed spaces is empty) to `frontend/src/utils/__tests__/fixtures/typedText.json`, which the server's typing reads too; `formattedNumber`, a number column's value in its format through `formatPivotNumber` (typed text read by `readTypedNumber`, an Integer column's whole number, typed or an exact decimal string the pricing sends, formatted from its digits by `readTypedWhole`, so every digit past 2^53 shows as typed), null in General with automatic decimal places, outside a number column or for a value that is not a number; `cellProblem`, what breaks an input column's rules in a value (required, not a number, not a whole number, not a day for a Date (`isDay`), below `min`, above `max`, an amount of Haute's as the entry holds it (`heldAmount` in `frontend/src/utils/transactionDetails.ts`: rounded to its places, but on a cancellation), not one of the options (`isAllowed`, each read as the column's type reads it, as Validation and a condition's tests compare them); a value of another type left in a column since retyped, a tick in a column that is no longer True/false or text in one that now is, which the server sends as it is and the Workbench Input refuses; never a numbered index or one of values), `typedIndexProblems` (a typed index's problems by cell, over each input table's rows as `presetRows` reads them: blank on a row holding anything else, a value another row holds, compared as typed, or, a Text one, beyond either `indexTextLimit` bound; the server's `typed_index_problems`, which stops Preview's pricing, the app's pricing and its Save); `startingValue` (what an entry starts a column with: its default, filled, in a one-row input table, a cancellation's own where the column holds one for each, else null, as for one typed on other entries alone), `newQuoteValues` (a new quote's values: each one-row input table's row of its columns' starting values, a table with none left out, memoised per schema) and `quoteTyped` (anything typed in the schema's current input tables, a value in a column or table since removed not counting, as the server leaves it out, nor a numbered index's or an index of values' value, nor a cell holding its column's starting value, the rows read through `presetRows` so a row left out counts for nothing; `quoteEligible` asks it of the columns the sheets show) and `quoteProblems`, the problems by cell over each input table's rows, a one-row table's one row always and a many-row table's filled rows only, but in no column that takes no typing on the entry (`isLockedInput`), which is its version's, so a field is marked where Validation's list says a value typed in it breaks its column's rules; `valuesBasis`, the whole schema (the server declares a hidden column too, its value left out), the columns hidden, sorted, and the values as one string; and `pricedRows(input, keys, gridRows, typedRows, outputRows)`, a priced output table's rows (`PricedRows`) lined up with a grid's rows of an input table whose index lines up with it, by `keys`, the index's name in each (given by the caller), each filled grid row taking the next typed row and the output row whose index holds the same value as text, and a numbered table's row not filled that of its number, unless a filled one has it. Each reads the columns of the schema it is given, so given `quotedSchema` (`sheetVisibility.ts`) each leaves out what the server leaves out of the quote: such a cell counts for nothing, is never checked and does not make a row filled. `KEPT_KEY` (a row's field holding its values in store columns the form no longer holds, which `frontend/src/app/quoteValues.ts` re-exports) and `rowHolds` (a row holding a cell that says something, `cellSaid`, or a kept field). |
| `frontend/src/workbench/sheet/gridCells.ts` | `withGridCells`, the rows of a grid's input tables once values are set in its cells, by the rows it shows (`inputRowLayout`): the one rule for a value typed where its table has no row and for a range pasted. A cell with a row is set there; one whose table lacks the row another table shows adds a row holding that row's index; rows past those held are added, empty, to every table but one an index of values gives its rows, or, where a typed index is among the values set, only to the tables given a value, each holding that index. |
| `frontend/src/workbench/sheet/gridPaste.ts` | A range pasted into a grid: `isRange` (text holding a tab or a line break), `pastedValue` (a spreadsheet's text as its column holds a value), `dayOrder` (the order the browser writes a date's figures in), `sameFigure` (whether a stored value changes the one shown), `UNANSWERED_TEXT`, `CHANGED_TEXT`, `leftOutText` and `GRID_ROW_LIMIT` (10,000, an Import's cap). The grid reads the text through `pastedCells` (`frontend/src/panels/editors/shared/tableClipboard.ts`), leaves the focused cell first so its draft is committed before the paste writes over it and Ctrl+Z is the sheet's, and sets every table in one `setRows`. The stored values are an answer (`utils/answers.ts`) belonging to `valuesStanding` (the form and the app's quote as the paste left them, `useSheetValues.ts`) and `draftPart`; while it is current the same paste is made again from the grid as it stood before the first, so its rows and seeded indexes come out as one paste's would. |
| `frontend/src/workbench/sheet/storedCells.ts` | The values Excel stores for a range pasted: `fromExcel` (by the copied HTML), `readCopiedWorkbook` (the clipboard's `web data/shadow-workbook`, JSON holding an .xlsx in base64, through `navigator.clipboard.read`; null when absent or refused), `workbookCells` (its one sheet's numbers and text, unzipped with `DecompressionStream`) and `storedCells` (each typed cell's stored number or day, null for a formula's; null for the whole range where an array formula or a data table is in it, whose results are written as if typed, and unless the same cells are filled in the workbook and the text, a formula filling its cell whatever it comes to, and every typed value is the one the text shows, a number to half its last digit, where the text is a figure, a day or text). An undocumented format of Excel's: any failure to read it is a paste of what Excel shows, said (`asShownText`). |
| `frontend/src/workbench/sheet/landedRows.ts` | An Import's rows landing, apart from the sheets' other values so only the workbench's views load it: `ImportedRows`, an Import's answer as it lands; `landedRows` (a table's rows once an Import's land, as Control flow 40 says, through `withoutEmptyEnd`) and `replacesTyped` (a many-row table's Replace over a row holding anything, `rowHolds`, which asks first). |
| `frontend/src/utils/sheetChart.ts` | What a Chart plots and how it draws, pure: `ChartSeries` (a series: its `key`, its field's; its `name`; its `values`, each a number or null for a gap; and its `labels`, each value as its column shows it), `ChartData` (`rows`, `one` or `many`; `categories`, what names each column, point or slice; `series`; `axis`, the column whose format the value axis takes, or null for compact numbers; and `stale`, a price for other values plotted or naming its rows), `sheetChartData(schema, widget, values)` (the values a Chart's fields hold on the sheet, a field it cannot plot or whose rows do not line up left out: an input's typed text read by `readTypedNumber`, a column the quote leaves out a gap, an output's from the price; of one-row tables, one series of a point per field, named by their labels; of many-row tables, a series per field over the rows typed into the input tables it shows (`rowFilled` through the quoted schema) or priced with nothing typed, their outputs through `linedUpOutputs`, or, with output tables alone, over the first one's answer, the others matched by key; each row named by its value in `category`, or by its number), `hasValues` (whether it has a number to plot), `chartMessage(widget, data)` (what a Chart says in place of its plot: "Nothing to chart yet" with no number to plot, and for a pie, whose slices share out a whole, its first value below 0, named, or that every value is 0; null while it plots) and `sheetChartOptions(widget, data, tokens, reducedMotion)` (the ECharts option: columns, lines or areas over a category axis, turned for `horizontal` with the first row at the top and stacked for `stacked`, or a pie, a slice per point of the first series; the legend where `legend` says with two series or more, or for a pie; data labels and a rich-text tooltip, on the panel's colours, giving each value as its column shows it, a one-row Chart's points named by the axis alone; the value axis in the shared format, else `formatChartNumber`; the theme's colours, decals and reduced motion; each series identified by its field and how it is drawn, and the legend by its place, since a new option merges into a component of the same id: a series of new values moves, and one drawn otherwise, stacked or not or of another type, or a legend moved, is drawn anew). |
| `frontend/src/utils/sheetVisibility.ts` | The conditions on the sheets and components, and which show for values typed into the sheets, by the rules `src/haute/_workbench_visibility.py` applies on the server, both held to `frontend/src/utils/__tests__/fixtures/sheetVisibility.json`: `columnKey` (a column's key in a set: its table's name and its own, the one spelling of it, which a component's shown fields, its Order and its looks, a chart's quoted columns, the condition select, a draft's places and the New quote window's fields all take); `lockedColumns` (the columns whose cells take no typing on a quote holding given rows: those the app sets (`appSetColumns`), those a change takes from its version (`isLockedInput`), the effective date of a cancellation from inception and, where Renew made its term, that it is a renewal; one set for a schema and what the quote is), `rowsLocked` (whether a table's rows are what they are, every input of it locked) and `withLocked` (rows set whole with each locked column's cells as the quote holds them, and without a table whose rows are locked); `basisOf` (what a pricing of values on a form's sheets is for, `valuesBasis` of the schema, the columns the quote leaves out for those values, read through `sheetVisibility` unless given, and the values: the sample's `pricingBasis`, the preview store's pricing, `useQuoteValues` and the app's stores all take it); `fieldKey` (a field's key in a set: its component's id and its column's `columnKey`); `CONDITION_TESTS`, each test's values (none, one, or one or more); `COUNT_TESTS`, a count's or a total's tests, in the editor's order; `TOTALS`, a total's kinds and their words; `isGroup`, `isListCondition`, `isRowsCondition`, `isRowCount` and `isRowTotal`, which kind an entry of a `show_when` is, told by its fields as the server tells it; `listColumns`, the columns a condition on a list's rows tests, those its tests of a row are tested against included; `leafConditions`, a `show_when`'s conditions with each group's in its place; `testsFor`, the tests a column's type takes, in the editor's order; `testLabel`, a test's words for a type ("is after" for a Date's `above`); `valueFits`, whether a value is one a column could hold (text other than blank; a number by `readTypedNumber`, whole for an Integer; a real `YYYY-MM-DD` day); `conditionFault`, what stops a condition, one on a list's rows included, holding as written, or null, a test against another field faulted by the field (`otherFault`: gone, not a one-row input table's, or in a test of a row not its table's or a numbered index, or of another type), then by the test, which must take one value with none typed, and by days added but to a Date; `testFields`, the fields a test of one value may be tested against (a one-row condition's: the one-row input tables' columns of its column's type but itself; a test of a row's: its table's but a numbered index and itself); `dayNumber`, a real day's number, which a Date against another Date compares, the other's plus `days`; `onPrice`, whether a condition tests an output table's column or rows; `takesNothingTyped`, whether a sheet, a section, a component or a field takes nothing typed (a Heading, a Chart, a Collection or a Table of output columns alone, a field of an output column, a section or a sheet holding only those), the only holders a condition on the price applies to; `withPrice(spec, rows, visibility, price)`, the sheets, sections, components and fields `visibility` shows less those taking nothing typed whose `show_when` fails once its conditions on the price test `price` (its tables by name, each value read as typed text through `priceRows`, every output empty while `price` is null), the others tested as the rounds left them, a section with its sheet, a component with its section and a field with its component, `hidden` and `leftOut` left as they are and `visibility` itself returned while the form holds no such condition; `SheetVisibility` and `sheetVisibility(spec, rows)` (memoised per form and values: everything shown, then anything whose conditions fail hidden, a section with its sheet, a component with its section and a field with its component, round after round, until nothing more hides, the fields of Tables and Collections alone counting as on a component, through `fieldKeys`, the columns a component has values typed into, since a Chart takes nothing typed and a Heading has no fields, and of those the fields that show alone, its `fields` their `fieldKey`s; and its `leftOut` what is hidden and not held all the same, `heldColumns`); `sameVisibility` (whether two of its answers show, hide and leave out the same); `takesTyping`, whether a component takes values typed into its fields (a Table, a Collection or a Text Box); `changedColumns`, the columns among those given, by `columnKey`, whose values in any row differ from what a new quote starts them with (`startingValue`), each value read as entered (`enteredValue`: text without the spaces around it, a tick, or nothing for an unticked box or blank text), so a default unticked or cleared counts and a table holding no row does not, a column the app sets, one no request holds (what Haute works out among them, `requestInputs`), a numbered index and an index of values never counting, what a closed section's bar counts and what opens one that starts closed; `quotedSchema`, the schema without the columns the quote leaves out, the quote's tables as the server reads them, the columns of quote_details the app sets, Haute's own of transaction_details and each table's index (with its allowed values, so `presetRows` reads the table as the server does) kept whatever the sheets hide; `quoteEligible(form, values, locked)`, the one rule for whether a quote has anything typed to price or save: `quoteTyped` of the original schema, with its column reader excluding the columns the quote leaves out but the index and quote_details, the store-only columns and the locked ones (the app's), and the rows read through `withPresetRows`, which Preview's pricing and its marks, the app's pricing, its Save and save body all ask, and the server's rule is held to by `frontend/src/utils/__tests__/fixtures/typedQuotes.json`; `neverShown`, the sheets, sections, components and fields (by `fieldKey`) nothing could show again once hidden, each with the condition it waits on (a section, as a sheet, never shown again by its own components, a component by its own fields, and a field by itself); and the editor's steps, `testableColumns` (a table's columns a condition can test: an input table's, a many-row table's but a numbered index, and an output table's, tested on the price), `totalColumns` (a many-row table's number columns but a numbered index, which a total takes), `newCondition` (the first column of a one-row input table, else any row of a many-row one with a test of its first column but a numbered index, its type's first test and no value, or null without either), `newRowTest` (a test of a table's first column but a numbered index), `withConditionColumn` (a one-row table's column for any condition, keeping its test of that column, a list's test of a row on it included, while the type takes it, the values while they fit, and the field it is tested against, a test of a row's column as that column of its table, with its days, while it is still one `testFields` gives), `withConditionRowsOf` (a table's rows for any condition: one on them kept, a one-row table's condition on a column of it a test of a row, tested against the same field, with its days, while that is a column of the table `testFields` gives, else any row with `newRowTest`), `withListKind` (which rows: any or every keeping the tests and adding `newRowTest` while there is none, a count at least 1 and a total of the first number column greater than no value, each keeping the tests), `withTestColumn` (a test of a row given another column, as `withConditionColumn` keeps a test), `withConditionTest` (another test, given its column, the values kept while they fit it, and the field and days while it takes one value) and `withTestField` (a test of one value given another field to test against, its values and, but for a Date, its days dropped, or given back values typed, its field and days dropped). |
| `frontend/src/utils/quoteChecks.ts` | The checks a quote must pass to be marked final, or actioned, on what the sheets hold, by the rules `src/haute/_workbench_checks.py` applies to the stored quote, both held to `frontend/src/utils/__tests__/fixtures/quoteChecks.json`: `QuoteCheck` (`kind`, `table`, `column`, `passed`, `rows`, and a period's `period`); `CHANGE_CHECKS`, the checks an MTA and a cancellation have of their own by column, made before the column's rules whatever the sheets hide; `changePeriod`, the days a change can take effect on, from its policy's inception to the last day it covers, `inPeriod` and `periodText`; `quoteChecks` (a form, the values typed, the priced tables by name as last made, null for none, an output the answer leaves out no value (`holdsOutput`): the columns `sheetVisibility` hides for the values, and those a change takes from its version (`isLockedInput`), left unchecked; the rows `withPresetRows` gives; a one-row table its first row and its first priced row; a many-row input table the rows the store keeps, those with something typed in a column a request holds (`rowFilled` on `quotedSchema`'s table, so a value in a column the quote leaves out alone makes no row) and those carrying `KEPT_KEY`, each named by its index as the server types it, a numbered index's its place on the sheet, and given the priced row whose index says the same; the checks of its outputs made of the rows the quote holds, those its price says it does (`rows_held`), those carrying `KEPT_KEY` and any with something typed in it since (`isTyping`, so not for its value alone), one of a value its index no longer allows, which the sheets have no row for, for its outputs alone, before any price every row, whether or not the answer has a row for it; a table of outputs alone the priced rows; an input's rule read from its typed text, a number through `readTypedNumber` and `readTypedWhole`, an amount of `transaction_details` rounded as it is stored, so as typed on a cancellation, an allowed value compared as the column's type reads it, a tick box passing Required in a row with something typed in a column a request holds, and holding nothing in any other, a row kept for `KEPT_KEY` alone among them; an output's from its priced value, required failing null and blank text, a validation passing on true alone, the premium of `transaction_details` Required on each entry it is `priced` on); `newlyFailing` (the checks failing after that did not fail before, or on rows they did not, `sameRule`) and `shownChecks` (those of the price shown, a `ShownPrice`, failing too whatever it `breaks`, as an amendment's agreed price does), which the cells and `frontend/src/workbench/ValidationButton.tsx` go by; `checkLine` (a check in words for the list: its table's name and its column's label, what it asks, `Needs a value`, the range, `One of its allowed values`, a period's days or a validation's message, and the rows failing). |
| `frontend/src/workbench/widgetKinds.ts` | `WIDGET_KINDS`, each kind of component's label, icon, colour (`COMPONENT_COLOR`, the entry colour, for a Table and a Collection; `NODE_GROUP_COLORS.explore`, Explore's, for a Chart; `NODE_GROUP_COLORS.structure`, the structure colour, for a Heading; `NODE_GROUP_COLORS.data`, the Data Input's and Data Output's, for an Import and an Export, each 160 by 40, never under 80 by 32), hint, starting size and minimum; `SECTION_KIND`, a section's palette entry (`PaletteKind`: its label, icon, the structure colour and hint); `PALETTE_KINDS`, what the palette offers, a section and then the components; `paletteKind`, an entry by what it adds; `FORMAT_MARKS`, the mark of each format an Import or an Export reads or writes (`FileText` for a CSV, `FileSpreadsheet` for a workbook, `Database` for a database), on the button and its Format. |
| `frontend/src/workbench/sheetInteractions.ts` | The pointer interactions on a sheet while building, each section under its bar: `buildStack` (a sheet's sections stacked with `SECTION_HEADER` above each), `dropAt` (where a component released at a pointer position lands, a `Drop` in the section `sectionAt` gives for its top edge among `buildStack`, kept inside it and the sheet's width, through the view store's sheet and viewport, null off the viewport), `sectionDropAt` (where a section released there starts, a `SectionDrop`, its `line` down the sheet and its `place`: inside a section a split at the grid line nearest the pointer moved clear of the section's components (`clearLine`) and never less than `MIN_SECTION_HEIGHT` down it (nearer its top than that, in before it or at the first clear line that far down, `cutRun`'s bottom, whichever is nearer the pointer), so the line drawn is where the section starts, on a section's bar or at its very top in before it, at its very bottom after it, and below the last section at the end), `startCreate` (a palette item dragged onto the sheet, a focused field left first, `creating` following the pointer; on release a component added to the drop's section (`addWidget`) and selected, or a new section (`createSection`) split off where it was dropped (`splitSection`) or put in at its place (`addSection`), and selected; a click adds nothing), `createWithoutPointer` (what a palette item makes added by its keys: a component into the selected section, else the selected component's, else the sheet's first, at the first place free there (`addWidgetInFreePlace`, at its kind's size), a section after the selected one or the selected component's, else at the sheet's foot; what is added selected, one undo step, a component's id answered), `startTransform` (a component moved, or resized by a handle: a field focused elsewhere left first, so what was typed into it commits as its own undo step (`leaveField`), selected on press, the form replaced on each move through `setFormRaw` by a form made afresh from the form as pressed, so only the section it lands in grows and none above it moves: a move places it (`placeWidget`) in the section `sectionAt` gives for its top edge, its place snapped to the grid once, in that section's coordinates (`landing`, as a drop is), and kept inside the section and the sheet's width; a resize through `resizeRect` within its section, through `updateWidget`; a gesture of the form store's from the press (`beginGesture`, the tracking `track` returns as its stop), recorded once released or cancelled (`endGesture`)), `startSectionResize` (a selected section's handle dragged, a focused field left first: its height through `setSectionHeight` from the height as pressed, snapped, one undo step, a gesture as a move is, holding the sheet's size as pressed in `heldSize` until the gesture stops), `startSheetResize` (one of the showing sheet's handles dragged, a focused field left first: its right edge's sets its width through `setPageWidth`, its bottom's its height through `setPageHeight`, from the size as pressed, snapped, one undo step, a gesture as a move is, holding `heldSize` as a section's handle does) and `startSectionMove` (a section's bar dragged, a focused field left first, a gesture whose stop also clears `movingSection`, so an edit or an undo during the drag ends it, moving nothing: `movingSection` following the pointer, the place it would move to after every other section whose middle is above the pointer, `sectionPlace`, `moveSection` on release, one undo step; a press that does not move moves nothing), each following the pointer (`track`) in the sheet's coordinates taken from the live sheet at each step, so a scroll under a still pointer moves what is dragged too, until a release, or, without one, a cancel, a release outside the window (a move with no button down) or the window losing the focus, a palette drag's stop kept so the next drag ends it; and `deleteSection` (a section removed with its components through `removeSection`, once the page's question is answered yes (`confirmed`) when components are in it; never a sheet's last; the section's panel closed with it). `leaveField` is exported too, for a press on the empty sheet and for each press that hides fields (a panel's fold, a column's look, a section's collapse bar in Preview, a Table's or a Collection's title row), so what was typed commits before its field goes, the focus left where it was by a press on a button in some browsers. |
| `frontend/src/workbench/SheetCanvas.tsx` | `SheetCanvas`, the showing sheet in its scrolling viewport: the viewport registered with the view store along with the sheet, the sheet as wide as its `width` and as long as `sheetHeight` gives (of the stack drawn), scaled by the zoom from the viewport's top-left corner, the viewport scrolling over no less than the view store's `heldSize` while it holds one, the viewport scrolling across it while wider, the sheet's values given to the components through `SheetValuesContext` (`useNewQuoteValues` while building, in Preview `useSampleValues`, or `useQuoteValues` while the view store's `underwriterApp` says the sheets are the underwriter app's, only the one in use made), its sections stacked (`stackSections`, each under a `SECTION_HEADER` bar while building, and in Preview a `COLLAPSE_BAR` above each that collapses and none above the rest), each a strip as wide as the sheet, a group named by its title while building, holding, while building, its `SectionBar` first and then a `SheetWidget` per component with the schema, its first problem and the values' `visibility` of its fields, in `readingOrder` within the section, section by section, so a screen reader and Tab follow the layout, each section's bar before its components, each given its `layer` in the form's order across the sheet (the selected one above all), editable and selectable while building alone; while building every section and component of `activePage`, those its values' `visibility` hides `hidden`, the selected section outlined in the accent colour, its bar given its first `sectionProblems` entry and its conditions as a sentence, the bars sharing one `useRefocusAfterMove`, and `SectionMoveLine` where a dragged bar's section would go, and while the sheet's own panel is open (`sheetSelected`) the sheet's handles, at the middle of its right edge and under the middle of its bottom, each pressed through `startSheetResize`; in Preview only the sections and components that show of the sheet `shownPage` gives (`previewSections`), each that collapses under its `CollapseBar`, given its `sectionFill`, and drawn closed (`closedSection`: its bar alone, no height and no components) unless `sectionOpen` says it is open, a section that starts closed and has no place in the view store's `sectionsOpen` marked open there once its fill counts a change (`setSectionOpen`), so changing it back never closes it, the sheet, its sections, which are closed, their fills and the fields that show held together while a pointer is pressed on the viewport (`useHeldWhilePressed`), the viewport scrolled to keep the underwriter's place as they move (`useKeptPlace`), the sheet sized to them, or "No sheet shows for this quote." while it gives none; `DropGhost` where a component being dragged in would land, or the line across the sheet where a section would start, "New section from here" for a split (`sectionDropAt`), while building, above every component; the sheet fitted on first show, and a press on the empty sheet deselecting (a press on the viewport's scrollbar, outside its client box, only scrolling), a focused field left first (`leaveField`) so what was typed into the panel commits before it closes, the sheet's and the section's panels closed with it. |
| `frontend/src/workbench/SectionHeaders.tsx` | `SectionBar`, a section's bar while building, drawn first in its section, so Tab and a screen reader meet it before the section's components, across the sheet `SECTION_HEADER` tall just above it: a button named by its number and title, titled with the title alone, `data-selected` while its section is selected, with a grip, its title, `ShowWhenMark` while it has conditions (struck through while the section is hidden, the bar faded), a fold mark titled with how the section starts while it collapses (`COLLAPSE_STARTS`), and a warning mark titled with its first `sectionProblems` entry, the conditions as a sentence and the problem also its descriptions to a screen reader, as a button's marks are not; a press on it starting `startSectionMove`, kept from the sheet's own press, and its own keys: Enter or Space `selectSection`, Alt+Up and Alt+Down `moveSection` a place, the moved bar focused again through the `refocus` the sheet's bars share, Delete or Backspace `deleteSection`, asking first when components are in it, while another section remains; and under the middle of the selected section's bottom a handle titled Height, starting `startSectionResize`, a double-click fitting the section (`fitSection`), at the `layer` given, over every component. `SectionMoveLine` is the line across the sheet where a dragged bar's section would go (`movingSection`), at the `layer` given. `CollapseBar` is a section's bar in Preview while it collapses, drawn first in its section, `COLLAPSE_BAR` tall just above it, in the sheets' colours (`sheetColours`): a button telling whether the section is open (`aria-expanded`), named by its title, with a chevron, the title, its `description` while it has one and, while closed, its `SectionFill`, "N changed" while any field has changed and a warning mark titled with how many values break their rules while any do; pressing it, or Enter or Space, calls `onToggle`. |
| `frontend/src/workbench/steadyPreview.ts` | Preview held steady under the underwriter, two hooks: `useHeldWhilePressed(value, active, viewport)`, the value as it was when the primary pointer button was pressed on the viewport while `active` (a press on a select, whose menu opens where it is and takes the release, holding nothing), until a turn after the press ends (`LET_GO`: its release or cancel, or a context menu, which may take the release, caught on the window's way down; or the window's own blur), so the press's click lands first, else the value as it is; and `useKeptPlace(viewport, stack, zoom, key)`, after a draw that moved the sections drawn (`stack`, as `stackSections` stacks them) on the same sheet at the same zoom (`key` naming the sheet), the viewport scrolled by as much as, at the zoom, the section holding the focus moved, or else the first section reaching below the viewport's top, as drawn before the draw, from the scroll position a scroll listener last recorded, since the browser clamps it as the sheet shortens, and nothing when that section is no longer drawn; the canvas turns the viewport's own scroll anchoring off. |
| `frontend/src/workbench/SheetWidget.tsx` | `SheetWidget`, one component on the sheet, memoised, so it is drawn again only when what it is given changes, placed in its section from the section's top-left corner: its `WidgetBody` with the fields `shownFields` gives of it and the schema, while building each that the values' `visibility` hides marked `hidden` and each with conditions given them as a sentence (`marks`), and in Preview those that show alone, `inert` while `editable`, cells and all, so a press on a cell is the frame's, in a frame that selects it on press (`startTransform`, which blurs a field focused before so the sheet's keys reach the component), taking the focus, and on focus (`tabIndex` 0, the frame named by `data-widget`, its id) and drags it, and grows eight `ResizeHandle`s once selected, and in Preview does nothing but scroll; stacked by its `layer` as its `z-index`, so where two overlap the one later in the form's order (added later, or a copy over its original) is drawn over the other whatever their reading order; the frame accented when selected, dashed in the warning colour naming a problem in its `title` and to a screen reader (`aria-describedby`); while building, a component with conditions carries `ShowWhenMark` in its top right corner, or its top left on a right-aligned Heading, clear of the text, titled with its `conditions` as a sentence, struck through while `hidden`, and a `hidden` one is drawn faded. |
| `frontend/src/workbench/WidgetBody.tsx`, `frontend/src/workbench/sheet/sheetColours.ts`, `frontend/src/workbench/sheet/fieldCells.ts`, `frontend/src/workbench/sheet/Cell.tsx`, `frontend/src/workbench/sheet/HeadingBody.tsx`, `frontend/src/workbench/sheet/TextBoxBody.tsx`, `frontend/src/workbench/sheet/FieldBoxes.tsx`, `frontend/src/workbench/sheet/FieldGrid.tsx`, `frontend/src/workbench/sheet/RowMenu.tsx` | `WidgetBody`, a component on a sheet, its parts each in a module of `sheet/` (the colours, the field and cell helpers, among them how labels are set (`headerText`), their colour (`labelFont`) and each field's own look by its key (`looksByKey`), a cell and a field's label, a Heading, a Collection's boxes and a Table's grid): a Heading as `HeadingBody`, its text alone at its size (`HEADING_STYLES`: an `h2`, `h3` or `h4` and its classes) with its description, while it has one, under it in a paragraph, both aligned as its `align` says (`HEADING_ALIGN`), with no frame, wrapping and centred in its height, or with no text "Type its text in the panel on the right" on one line while building, its description not drawn, and nothing in Preview; any other in a frame with its title, a Table or a Collection without one while its `frame` is off, and a Table's or a Collection's frame and the rule under its title in its `frame_color`, else the theme's border, the frame at its `frame_weight` (`LINE_WIDTH`), and in the sheets' colours, the form's `theme` from the form store (`sheetColours` resolving each, null to the editor's own: the background and border of a framed component, a Chart's too, a Table's header strip in the components' background, or the sheet's while it is unframed, while one is set, the font through `labelColor`, the title, the values and a Heading's text and description, and the input and output cells' fills), with no fields "Choose its fields from the schema in the panel on the right" while building and its frame alone in Preview, which has no panel, else `ChartBody` for a Chart, `FieldBoxes` (a Collection's fields as labelled boxes, its columns across, each label above its box or beside it as `labels` says, a tick box in a box of the input's look as the others are, the boxes as tall as a grid's rows at its `density` (`ROW_HEIGHT`) and the gaps between them by it too (`BOX_GAPS`), each of its `spacers` a gap across its whole width where it sits among them (`orderItems`), as tall as `SPACER_HEIGHT` says at its `density`, the fields after it starting a new row, and in Preview, where it is given the fields that show alone, each spacer placed among them and gone with the fields after it, up to the next spacer, while it has some and all of them hide (`spacersShown`); while building, a field `hidden` faded and a field with conditions carrying `ShowWhenMark` after its label, struck through while hidden; its look as a Table's is set: its values at its `font_size`, each `Cell` given the field's `textStyle`, its weight and place across the box (the field's `align`, else `box_align`), its labels as a Table's header's are (`headerText`, shared with `FieldGrid`: capitals and their size and weight), bold only while `header_bold`, wrapping whole words while `header_wrap`, else cut off, in the field's label font, else the Collection's, else `labelColor`'s (`labelFont`, shared with `FieldGrid`), across its field as the field's `header_align`, else the Collection's, says, at its start while both are `auto`, a label with a fill, the field's or the Collection's `header_color`, padded as a cell and, beside its box, as tall as it; beside, a label `label_width` percent of its field wide, else `LABEL_SHARE` of its field while its box has no width, either at most `LABEL_MOST`, which leaves the gap and a box `COLUMN_WIDTH_MIN` wide, else what the box leaves; each box, an input's `Cell` given it as its `box` and an output's alike (`boxStyle`), bordered in `box_style` at `box_weight` (`LINE_WIDTH`) in `box_color`, else the theme's border, filled in the field's `cell_color` over the input or output fill, in the field's `font_color` over the theme's font, the field's `width`, else `box_width`, wide, else as wide as its label leaves, never wider than its field, a narrower box under its label placed across the field by its box's place (`BOX_PLACE`), as is an output's value across its box (`VALUE_PLACE`); each field's own look (`column_looks`, by its field's key through `looksByKey`, shared with `FieldGrid`, else `PLAIN_COLUMN_LOOK`) over the Collection's, a label or a box taking what the other leaves (`TAKES_THE_REST`); and beside an input's box, while the values give an `importRows`, each Import whose lookup is that field (`frontend/src/workbench/sheet/importRun.tsx::useLookups`), its `LookupButton` after the box, which then takes what the buttons leave) or `FieldGrid` (a Table's fields as the columns of a grid starting with its rows, in Preview the fields that show alone, while building a column `hidden` faded, its header and its cells, and a column with conditions carrying `ShowWhenMark` after its label, struck through while hidden: while the input tables it shows (`gridInputTables`) hold no rows, its rows empty, the first value typed into one keeping them; once they hold rows, every one, never fewer than its rows while `fixed_rows`; showing a table whose index of values gives its rows, those rows, fixed, whatever `rows` and `fixed_rows` say, as many as the input table shown holding most (so beside a table whose rows differ, every row of each, a table's cells past its own rows taking no typing and its index blank there), that column's cells each row's value as text, in its column's format, and every value typed set through `setRows`; the index column numbering them, `RowMenu` across the input tables shown, its Delete Row taking a row of those shown, so below its rows too, deleting the last starting it again, and an insert putting empty rows (`padRows`) at the row or after it in one `setRows`; `RowMenu`, opened by a right-click (`contextmenu`, its default prevented) on a row, transposed on a row's value cells and its number, at the pointer, kept inside the window, and drawn in a portal on the document's body, as the sheet's zoom scales and places anything inside it: a `menu` of Insert, a `menuitem` opening a submenu of Insert Row Above, Insert Row Below, Insert Multiple Rows Above and Insert Multiple Rows Below (Column, Columns, Left and Right transposed) on a hover, a click, Enter or the right arrow, and Delete Row, after which the field it was opened from has the focus, or the one before it where its row is gone (`fieldBefore`), the arrow keys moving among a menu's entries, the left arrow or Escape closing the submenu, Escape the menu, giving the focus back to what held it, as it is given once a row was inserted or deleted or the box asking how many is shut, and a press outside it, a scroll, or the window's resize or blur closing it; a Multiple entry swaps the menu for a `ModalShell` dialog, Insert Rows Above (as the entry says), its one field, Rows, taking a whole number from 1, Insert disabled until it holds one and Enter inserting; a press in the menu or the dialog goes no further (`typeHere`); its options give the `#` column (`row_numbers`), its rows' height (`ROW_HEIGHT` by `density`, each `Cell` given it), its lines (`gridlines`) in its `grid_color`, else the theme's, else the grid's own (`--workbench-gridline`), at its `grid_weight` (`LINE_WIDTH`, which the frame's `frame_weight` takes too, its colour `frame_color` over the theme's border on the frame and the title's rule) and the gridlines in its `grid_style`, the header's rule and the output's line solid, its text at its `font_size` (each `Cell` given the column's `textStyle`), its header's labels in capitals or as written (`header`), at `header_font_size`, else the text's size, a pixel smaller in capitals, bold unless `header_bold` is off, wrapping whole words while `header_wrap`, turned as `header_orientation` says (`TURNS`, `writing-mode` and a turn, at the header's foot and centred, a turned label wrapping past `TURNED_WRAP_LENGTH`), the group names level, in its `header_color` strip and `header_font_color`, its labels across their column as its `header_align` says; each column's own look (`column_looks`, by its field's key, else `PLAIN_COLUMN_LOOK`) over the Table's: its label's fill and font, each label cell given the header's weight itself, as a header cell's own bold wins over its row's, its cells' fill over the input and output cells' fills, font, over an index's muted numbers and a dash too, and weight, its `align` on its values, and on its label its `header_align`, else the Table's, else its `align` while both are `auto` (`labelAcross`), its `width` on its label and cells (`widthOf`) but transposed, the grid `w-max` once every column has one, else `w-full`, and transposed its look on its field's line; the shading of every other row (`striped`, in `--workbench-stripe`), while `fixed_rows`, no `RowMenu`, the grid leaving a right-click to the page (in the underwriter app the browser's own menu; in the pipeline editor's Preview the browser's in a cell's text field and nothing elsewhere, `suppressBrowserContextMenu` in [frontend-shared](../frontend-shared/low-level.md)), and while `transposed`, the grid on its side, `w-max`: a line per field, its label a row header at its start, kept in view to the left in the header's fill, look and rule but at weight 400 whatever `header_bold`, and a column per row, `RECORD_COLUMN_WIDTH` wide (`widthOf`), numbered in a header row, left out while `row_numbers` is off, and headed by each index field shown (`headsColumns`), taken out of the lines into a header row of its own under the numbers: its label in the corner in the header's look and weight, and its cell in each row a `th` (`valueCell`'s `heading`) in the header's fill and weight and its label's font, centred while its `align` is `auto`, a typed index's `Cell` in it; the header rows a `thead` kept in view at the top, their corner cells at the left, the header's rule under the last; its stripes on its lines, its gridlines between its columns (`columnLine`) and, while `all`, between its lines, and an output field ruled off above its line (`ruleAbove`); while `groups`, and while a field shown is in a schema group, `groupRuns` splits the fields into runs, each run of fields side by side in one group and each field in none alone: over the labels a row of `th`s, one spanning each run (`colSpan`), its name centred and ruled under inside its edges and its line before it its first field's, and a blank cell over the `#`; transposed, a column of `th`s before the labels, one spanning each run's lines (`rowSpan`), its name centred, `GROUP_COLUMN_WIDTH` wide and kept in view at the left, the labels kept in view beside it and the corner spanning both; the rules along the edges of what stays in view are its cells' inset shadows, the header's `ruleUnder` and, transposed, the labels' `ruleRight` and a grouped label's `ruleLeft`, the label kept over the group column's last pixel, since a table's own borders there stay behind as the grid scrolls under them). Each input column's `Cell` is the control its type calls for (a checkbox, a select of the options, a held value the options no longer give shown as an option of its own and marked, a date committed on blur or Enter as text is (a `CommittedTextField` of type `date`), else a `CommittedTextField`), holding the sheet's value from `useSheetValues` and changing it through its `setCell` or `setRows`, `aria-required` for a required column, outlined with its problem as the title when the values' `problems` name it by `cellKey`; a press in one types there and goes no further (`typeHere`). A text field shows its column's `placeholder` while empty and a number in its column's format (`formattedNumber`) while not focused, the text as typed while it is; a select's empty option, which `rates_basis` has only while it holds nothing, shows the placeholder, else nothing, and a number's options show its format, each holding the option as typed; a checkbox's cell in a grid takes the row's height. A label from its column with a star for a required input and an `Info` mark titled with its `help`, a gone column "Missing column" while building, its field not drawn in Preview or the app (`drawnFields`), its spacer going as a hidden field's does; an output column shaded, showing the values' `price` through `formattedNumber`, else `formatValue`: in a Collection its table's one row, in a Table the row `linedUpOutputs` lines up with the grid row through the first input table shown that is keyed alike (`tableGrain`), or, in a Table of output columns alone, a row for each of the first output table's answer (`answeredOutputs`), its starting rows of dashes before a price, none added or deleted, read as the values' `quoted` schema has it so the grid's filled rows are the quote's, a dash for none, dimmed (`data-stale`) while `price.basis` is not the values' `basis`. A quote held read only (`readOnly`) shows its cells disabled and a grid without a `RowMenu`; a `locked` column's cells are disabled alone. |
| `frontend/src/workbench/sheet/ButtonBody.tsx` | `ButtonBody`, an Import or an Export on a sheet, which a component's body draws for them: a `button` filling the component's box (`ButtonFace`), while building inert as every component's picture is, `disabled`; in Preview and the app an Import runs (`ImportButton`, through `frontend/src/workbench/sheet/importRun.tsx::useImportRun`), pressable while it can run and faded (`opacity-60`) while not, and so does an Export to an Excel workbook of cells (`exportRuns`, `CellsExportButton`), pressable while `widgetProblems` gives it none, the sheet's values give it something to run on (`exportCells`: Preview's while its price is current, the app's while the quote open is final) and no press of it is unanswered, a press calling it with the Export's id, downloading the answer (`downloadBlob`) and showing a refusal as an error toast (`apiErrorMessage`); any other Export drawn faded, a press doing nothing; in each case its format's mark (`FORMAT_MARKS` in `widgetKinds.ts`, API a globe) beside its label, centred, framed in the sheets' border colour on the components' background in their font (`sheetColours`). `LookupButton`, an Import's lookup beside its field's cell: a search button as tall as the cell, framed in the Collection's box colour, named Look up and the Import's label, titled with its problem while it has one, running it through `useImportRun`. |
| `frontend/src/workbench/sheet/importRun.tsx` | An Import run on a sheet (Control flow 40): `useImportRun` (runnable while the Import has no problem, the sheet's values give it an `importRows` and no run of it is unanswered; a file Import's run clicks its hidden file input, `FILE_TYPES` its `accept`, a picked file run and the input cleared so the same file picks again; any other runs at once; the answer landed through `landedRows` on the values as they stand once it comes, read through a ref, a many-row table's Replace over filled rows (`replacesTyped`) first asking Replace the rows of the table, Replace in the danger colour (`confirmed`), its no landing nothing; then the table's rows set in one `setRows`; a refusal an error toast), `formLookups` (each Import's lookup by its field's `columnKey`, with its problem from `widgetProblems`, kept per form in a `WeakMap`), `Lookups` and `useLookups` (the lookups beside a set of fields while active, selected from the form store as a signature of each Import's id, label, format and problem, so the same object while it is the same and a change offering nothing new, a drag, redraws no component showing fields). |
| `frontend/src/workbench/ChartBody.tsx` | `ChartBody`, a Chart on a sheet: its values from `useSheetValues` through `sheetChartData` of the form store's schema alone, so a drag elsewhere on the form draws it again for nothing, what `chartMessage` says in place of its plot, "Nothing to chart yet" with nothing to plot or why a pie cannot be drawn, else a host the lazy runtime (`createComboChart`, imported once, every draw waiting on it sharing the one import in flight (`loadChartMaker`), and kept for every later draw; an import that fails tried again on the next) draws `sheetChartOptions` into: one chart per mount and per change of theme or reduced motion, each new option merged into it with its series, axes, grid and legend replaced, resized by a `ResizeObserver` and disposed on unmount; dimmed (`data-stale`) while it plots a price for other values; its summary and its values as a table for a screen reader; a runtime that fails to load, or options it refuses, as an alert in its place. |
| `frontend/src/workbench/ChartSettings.tsx` | `ChartSettings`, a Chart's Chart section in its panel, in the kit's labelled rows (`LabelledRow`), each change one edit through `updateWidget`: Type (`chart_type`: Column, Line, Area or Pie); Rows, what labels the rows of a Chart whose `chartGrain` is many-row ("Row number", or one of `labelColumns`, by table and label, through `category`); Legend (`legend`); and Stacked (`stacked`) and Horizontal (`orientation`), disabled for a pie, and Data labels (`data_labels`). |
| `frontend/src/workbench/PageTabs.tsx` | `PageTabs`, the sheets' tabs: one per sheet (`showPage`), the showing one marked and the one Tab stops at, Left and Right going to the tab before or after, round the ends, and Home and End to the first and the last, each showing its sheet, in Preview too; a plus adding a sheet (`createPage`, `addPage`); a double-click, or F2 on the tab, renaming one in a `CommittedTextField` (a blank name kept out), the tab taking the focus back as Enter or Escape ends it; a tab dragged onto another moving its sheet there (`useListReorder`, `movePage`), and Alt+Left and Alt+Right on a tab moving its sheet a place, the moved tab focused again (`useRefocusAfterMove`), both through `moveSheet`, which first pins `pageId` to the sheet showing while none was chosen, the selection left as it is, so a move never changes which sheet shows; the showing sheet's settings mark (`SlidersHorizontal`, titled Sheet settings, `selectSheet`), its tab having no delete of its own (the sheet's panel deletes it); a sheet with conditions marked with `ShowWhenMark`, a hidden one's tab faded, and a sheet's first `pageProblems` entry as a warning mark titled with it; in Preview (the view store's `mode`, the underwriter app's too) the tabs only switch sheets, those of the sheets that show (`useSheetVisibility`), the one `shownPage` gives marked. |
| `frontend/src/workbench/PropertiesPanel.tsx`, `frontend/src/workbench/panel/Section.tsx`, `frontend/src/workbench/panel/SheetSettings.tsx`, `frontend/src/workbench/panel/SectionSettings.tsx`, `frontend/src/workbench/panel/HeadingSettings.tsx`, `frontend/src/workbench/panel/TextBoxSettings.tsx`, `frontend/src/workbench/panel/ComponentNameField.tsx`, `frontend/src/workbench/panel/FieldsSettings.tsx`, `frontend/src/workbench/panel/TableLook.tsx`, `frontend/src/workbench/panel/CollectionLook.tsx`, `frontend/src/workbench/panel/lookParts.tsx`, `frontend/src/workbench/panel/lookChoices.ts`, `frontend/src/workbench/panel/ColourRow.tsx`, `frontend/src/workbench/panel/FieldOrder.tsx`, `frontend/src/workbench/panel/TableFields.tsx`, `frontend/src/workbench/panel/foldSummary.ts` | `PropertiesPanel`, each of its panels and their parts in a module of `panel/`, each panel's settings in `Section`s (a titled `section` named for its title); a `Section` given `folds`, its panel's `PanelKind` (`sheet`, `section` or the component's type), is a fold: its header a button (`aria-expanded`, `aria-controls` its body, named for its title) with a chevron, its title and its `summary`, its body shown only while open, open while the view store's `openFolds` holds `foldKey(kind, title)`, toggled through `toggleFold`; `summary` is a `FoldSummary`, the parts `foldSummary.ts` makes (`changed`, each part of a `SummaryRule` list whose key's value differs from a new part's options, `TABLE_OPTIONS`, `COLLECTION_OPTIONS`, `CHART_OPTIONS` or `HEADING_OPTIONS`, as its rule words it; a choice by its label in `lookChoices.ts`, a Chart's `CHART_TYPES` and `LEGENDS` among them, a colour as its label and a swatch; the summaries a Table's and a Collection's folds share, `headerSummary`, `frameSummary` and `looksSummary`, and a Chart's, `chartSummary`, there too), drawn after the title joined by " · ", its sizes and counts put first by the panel itself, the whole read as the header's description (`aria-describedby`) and its title; the showing sheet's panel while `sheetSelected`, keyed by the sheet (its Title, through `renamePage`, a blank one kept out, Show when, through `setPageShowWhen`, and Layout, a fold summarised as its width × its height in pixels, Width in a `NumberField` refusing anything but whole pixels no fewer than `leastSheetWidth`, through `setPageWidth`, and Height, its sections' (`sectionsHeight`), in one refusing anything but whole pixels no fewer than `leastSheetHeight`, through `setPageHeight`, and at its foot Delete sheet, disabled while it is the only sheet, asking first (`confirmed`), naming the sheet and how many components go with it (`pageWidgets`), the schema and the sample staying; yes removes it (`removePage`) and shows the first sheet left (`showPage`), closing the panel), the selected section's while `sectionId` names one (`SectionSettings`: Title through `renameSection`, a blank one kept out; Show when through `setSectionShowWhen`; Collapse, a select of `COLLAPSE_CHOICES` (Never, Starts open, Starts closed) through `setSectionCollapse`, and while it is not Never, Description, a `CommittedTextField` through `setSectionDescription`; Layout, a fold summarised as its height in pixels, Height in a `NumberField` refusing anything but whole pixels no fewer than `leastSectionHeight`, through `setSectionHeight`, with Fit beside it (`fitSection`); Add section below (a `QuietAction`; `createSection`, `addSection` after it, the new one selected) and Delete section (`deleteSection`, asking first when components are in it, the panel closing; disabled while it is the sheet's only section)), else the selected component's, on the kit's `SidePanel` (its width in the view store), each opening with its Component name (`ComponentNameField`, a `ValidatedTextField` committed on blur or Enter through `renameWidget`, refusing at the field what `componentNameProblem` names and keeping the component's name, as the panel's other validated fields do), at the top of a Table's, a Collection's, an Import's and an Export's Config pane and of a Chart's and a Heading's one list, a Table's and a Collection's in two panes under its header, Haute's `PreviewPanelTabs` (`WIDGET_PANES`, as wide as each other, in the kind's colour, `idPrefix` `component`) over a `tabpanel`: Config (Order and Fields) and Display (Title, Show when, Collapse, then its folds: Layout and its look's), the pane the view store's `widgetPanes` holds for the component, Config until another is chosen, and a Chart's in one list: its kind, Title (`CommittedTextField`), Show when (`ShowWhenEditor`, through `updateWidget`), Collapse (a select of `COLLAPSE_CHOICES` through `updateWidget`), Layout (a fold summarised as "N rows", with "Fixed rows" and "Transposed" while they are, or "N columns": the rows a Table's grid starts with, through `setTableRows`, or a Collection's columns, in a `NumberField` holding the range, and a Table's Fixed rows and Transposed checkboxes), a Table's look (`TableLook`, its selects' choices in `lookChoices.ts`, each section a fold: Text and rows, Density and Text size selects (`SelectRow`) and Row numbers, Groups and Striped rows checkboxes; Header, Case, Size (Auto, null, or a size) and Direction selects, Fill and Font `ColourRow`s beside their labels, and Bold and Wrap checkboxes; Lines, Gridlines, Style and Weight selects and a Colour; Frame, a Frame checkbox and, while framed, a Weight select and a Colour; and Columns, summarised as how many have a look and how many have conditions, a row for each of its fields in its order, each opened and closed (`aria-expanded`) to its look, one at a time, opening one closing the one open (`ColumnLookFields`, a group named for its label: Header's Fill, Font and an Align select, Cells' Fill, Font and an Align select, each Align named for its label and whose it is (a `SelectRow` given a `name`), unless transposed a Width `NumberField`, blank for Auto or a whole number from `COLUMN_WIDTH_MIN` to `COLUMN_WIDTH_MAX`, and Bold, each through `setColumnLook`, Clear (a `QuietAction`) while it has a look (`hasOwnLook`), and Show when, a `ShowWhenEditor` of its `show_when` through `setColumnLook`), a column with a look marked with a dot and one with conditions with `ShowWhenMark`; `ColourRow`, Display's too, a colour's label and its `ColourButton` (the shared form components' colour control) after it, the label in the panel's label column while `beside`, else as wide as the button leaves, offering `SHEET_SWATCHES` (the neutrals, then Haute's hues), a swatch or Automatic as one `change`, a colour of its own shown on the sheet at each step of its pick through the form store's gesture (`beginGesture` at its first step, `setFormRaw` for each, made from the form as the pick found it, `endGesture` as the picker is left), so the whole pick is one undo step, a pick the store's undo, redo, another edit or a form read anew stopped first (`stopped`) committing nothing as its picker is left), a Collection's look (`CollectionLook`, from the same choices, each section a fold: Text and spacing, Density and Text size selects; Labels, a Position select (Above or Beside), while beside a Width in percent, Case, Size and Align selects, Fill and Font `ColourRow`s, and Bold and Wrap checkboxes; Boxes, Style and Weight selects, a Colour, an Align select and a Width; Frame, as the Table's; and Fields, its fields in its order opened to their looks as a Table's Columns are, each a group with Label's Fill, Font and Align, Box's Fill, Font and Align, a Width, Bold, Clear and Show when, through `setColumnLook`), the parts the two share in `lookParts.tsx` (`HeaderRows`, Case, Size, Fill, Font, Bold and Wrap, a Table's Direction or a Collection's Align among them; `FrameRows`; `ColumnLooks` and `ColumnLookFields`, their headings given; and `WidthRow`, a width in a `NumberField`, blank for Auto or a whole number from `COLUMN_WIDTH_MIN` to `COLUMN_WIDTH_MAX` pixels, or, given `share`, from `LABEL_WIDTH_MIN` to `LABEL_WIDTH_MAX` with a % after it), a Chart's Chart (`ChartSettings`, a fold) and Order (`FieldOrder`, a row for each of the component's `orderItems`, moved through `useListReorder` and Alt+Up/Alt+Down (`moveInOrder`), a field's numbered among the fields with a cross through `toggleField`, a spacer's (`SpacerRow`) with a cross through `removeSpacer`, each row (`OrderRowFrame`) moved by the keys given the focus again where it lands (`useRefocusAfterMove`), and a Collection's Add spacer (`addSpacer`)), each once the component shows a field, and Fields (the kit's `SearchField`, "Search fields", over its tables while there are any, its text the panel's own, kept as its panes change; while it holds text (`columnMatches`, or the name made readable, `readableName`, as the list shows a column with no label) each `TableFields` shows only the columns it matches, open whatever `useCollapsedSet` says, its collapse toggle disabled, a table matching none is left out, and "No fields match" stands for none; `TableFields` per schema table of the component's kind, every table for a Chart, collapsible (`useCollapsedSet`), a checkbox per column through `toggleField`, a Chart's columns that are not `plottable` disabled, greyed with its unticked columns disabled when `tableGrain` does not match the fields already chosen, a Chart's `chartGrain`), or a pointer to the schema when there is no table of the kind. Each component's settings are keyed by the component, as a section's are by the section, so a value refused for one never shows for the next. A Heading's panel is `HeadingSettings` instead: Text and Description (each a `CommittedTextField`, its `text` and `description` through `updateWidget`), Show when, and Look, a fold, a Size select (`HEADING_SIZES`: Large, Medium or Small) and Align, a `ToggleButtonGroup` of `HEADING_ALIGNS` (Left, Centre and Right, each with its icon, in the Heading's colour: a radio group the arrow keys move through, choosing the alignment it has recording nothing). |
| `frontend/src/workbench/panel/ButtonPanes.tsx`, `frontend/src/workbench/panel/ImportSettings.tsx`, `frontend/src/workbench/panel/ExportSettings.tsx` | An Import's and an Export's panels, which the properties panel opens for them, keyed by the component: `ButtonPanes`, the two panes as a Table's are (`WIDGET_PANES` through `PreviewPanelTabs`, in the kind's colour, the view store's `widgetPanes`), Display holding Label (a `CommittedTextField` through `updateWidget`) and Show when (`ShowWhenEditor`), and Config the panel's own, opening with Format (`FormatToggle`, a `ToggleButtonGroup` of the formats it is given in the kind's colour, an Import's `IMPORT_FORMATS` (CSV, Excel, SQL and API) and an Export's `EXPORT_FORMATS` (CSV and Excel), choosing the format it has recording nothing); `ImportSettings`, Config through `setImportFormat`: a CSV's Delimiter (`SelectRow`, `IMPORT_DELIMITERS`), a workbook's Sheet (`CommittedTextField`, placeholder First) and Header row (`NumberField`, a whole number from 1 to `HEADER_ROW_MAX`), or a database's (`DatabaseSettings`) Connection (`CommittedTextField`), Query (`CommittedTextArea`, through `setImportQuery`) and Parameters (a `ParameterRow` per `queryParameters`, a select of `parameterColumns` grouped by table, through `bindParameter`, and one with a cross for each parameter given a column that the query does not hold), or an API's (`ApiSettings`) Connection, Request (Method, `METHODS`, through `updateImportSource`; Path, through `setImportPath`, placeholder `/policies/{reference}`; and Rows, the dotted path to its rows, placeholder The answer) and Parameters (a `ParameterRow` per `pathParameters` and one with a cross for each other parameter given a column, which a POST sends, and for a POST Send a field, a select of the `parameterColumns` given none, sending one under its column's name); then, for a database or an API, Lookup (`LookupSetting`, a select of None and its parameters' fields, through `setImportLookup`, a field kept that is no longer one of them shown disabled by its label, or Missing column); Into (a select of the input tables, through `setImportTable`); Rows (`IMPORT_MODES`) while the table has many rows; and Columns (`ColumnNames`, a row per `importColumns`: `COLUMN_TYPES`' icon, the label, and a `CommittedTextField` whose placeholder is the column's name, through `setColumnName`, and one with a cross for each name given a column it cannot fill); `ExportSettings`, Config through `setExportFormat` (`FormatToggle` showing Excel for a workbook of cells): to Excel, Layout (`SelectRow`, `EXCEL_LAYOUTS`, through `setExcelLayout`); a file's File name (`CommittedTextField`), a CSV's Delimiter (`EXPORT_DELIMITERS`), but for a workbook of cells Headers, and Values (`SelectRow`s); to a workbook of cells, Cells (`ExportCells`: the cells in `cellsBySheet` order, keyed by `useRowKeys` so a cell keeps its key and its open settings as it moves, is added or taken away, and its Custom as it moves within its sheet; a `SheetGroup` per sheet of `cellSheets`, then per sheet only a table is written to, then per sheet added and not yet holding a cell (held in the view store's `exportSheets` by component, so it outlives the Config pane), each once whatever its case, keyed by its name in lower case so its rows keep what they hold as the sheets around it change, the focus kept in its name through a rename (`useRefocusAfterMove`), opened and closed through the view store's `exportCollapsed`, which follows a rename and forgets a sheet taken away, its header a toggle, its name a `CommittedTextField` through `renameExportSheet`, its cells' and its tables' (refused with a toast while blank, while `sheetNameProblem` names a problem or another of those sheets holds it), its count of cells and of tables and a mark while `cellClashes` names it, a cross while it holds neither, its cells' `CellRow`s mounted only while open, and Add a cell to it, a `ColumnSelector` with its quiet trigger through `addExportCellTo`; each `CellRow` a `DragGrip` and the row moved by Alt+Up and Alt+Down through `placeExportCell`, across a sheet's first or last into the sheet before or after (`useListReorder`), dropped on a cell of another sheet or on its header, its number, its column's label or Missing column, `cellSummary` (its address, its label's address and its True/False text) on one line, and a settings `IconButton` opening `CellSettings` under it, one cell's at a time; Add a sheet, a dashed add button (`ColumnSelector`'s `ADD_BUTTON_CLASS` and `ADD_BUTTON_STYLE`) adding the first of Sheet1, Sheet2 and so on that no sheet holds; `CellSettings`, mounted only while open: Field, a `ColumnSelector` of `cellColumns` as `table.column` with its label through `setExportCellColumn`, Cell, a `CommittedTextField` through `updateExportCell`, the address trimmed and put in capitals, the Cell's commit taking the label along (`labelAddress`) while its `labelPosition` is one of `LABEL_POSITIONS`, Label position (`SelectRow` of None, `LABEL_POSITIONS` and Custom, read by `labelPosition`, a position `labelAddress` finds no cell for disabled), Custom, held as the panel's own while chosen, showing the Label cell `CommittedTextField`, Label while Label position is not None, a `CommittedTextField` of the cell's `label` through `updateExportCell`, trimmed, the column's name its placeholder, When empty while its column is not True/false or it holds one, a `CommittedTextField` of the cell's `empty_text` through `updateExportCell`, trimmed, and, while its column is True/false or it holds True/False text, `TrueFalseSetting`: a True/False select of `TRUE_FALSE_PRESETS` and Custom through `setExportCellTrueFalse`, Custom showing True and False `CommittedTextField`s, chosen from TRUE / FALSE writing the blank texts they show, and at its foot Remove cell, asking through `confirmed` (danger) before `removeExportCell`; every write grouping the cells first, `groupExportCells`), then Tables (`ExportBlocks`: a `BlockRow` per block, its table's name or Missing table and a cross through `removeExportBlock`, Sheet and Cell `CommittedTextField`s, the address trimmed and put in capitals, and a Header select through `updateExportBlock`, then, while one of its columns is True/false or it holds True/False text, a `TrueFalseSetting` through `setExportBlockTrueFalse`, its columns a list (`BlockColumns`) each by its label or Missing column with a cross through `removeBlockColumn`, moved by dragging its line or by Alt+Up and Alt+Down on its row through `moveBlockColumn` (`useListReorder`, `altArrowMove`), and, but while neither of its fields would show, a settings `IconButton` opening `BlockColumnSettings` under its line, one column's at a time, held by the column's name so it stays open as the column moves: Label while the block's `header` is not `none`, a `CommittedTextField` of the column's own `label` (`blockColumnText`) through `setBlockColumnText`, trimmed, what the header gives it, its label or its name, its placeholder, and When empty while the column is not True/false or it holds one, as a cell's, through `setBlockColumnText`; and Add a column, a select of the table's `sheetColumns` the block does not hold, through `addBlockColumn`; and Add a table, a select of the tables holding a column a sheet shows, through `addExportBlock`), and, while `cellClashes` finds any, `CellClashes` at the pane's foot, sticky as it scrolls: a region named Clashes, its count and a line for each; otherwise Tables, a `ConfigCheckbox` per schema table (`toggleExportTable`), and a Missing table row with a cross for each table it exports that the schema no longer holds. |
| `frontend/src/workbench/ShowWhenEditor.tsx` | `ShowWhenEditor`, a sheet's, a section's, a component's or a field's Show when in its panel, given it as `showWhen`, an `onChange` that commits the whole new one as one edit, and `priced`, whether what it is on takes nothing typed (`takesNothingTyped`), which alone offers the output tables' columns and rows, tested on the price, beside the input tables', never against another field: "Always" with no conditions; Add condition (the kit's `QuietAction`, `newCondition`, disabled with a note while the schema has no input table with a column to test) and Add group (a `ConditionGroup` of `newCondition`, `all` under a Show when of `any` and `any` under one of `all`, in a frame, `role="group"`, with its own match sentence while it holds two or more, its own Add condition and a cross, a group whose last condition is removed going with it); a row per condition of its column (a select, `optgroup` per table, of the one-row input tables' columns by label and of each many-row input table's rows, "Rows of" the table, through `withConditionColumn` and `withConditionRowsOf`, the column's type icon beside it; a condition whose column or table is gone, or whose table has switched between one row and many, keeps its place there, not offered: "Missing column", its column's label or "Rows of" its table), a one-row table's condition's test (`testsFor`, `testLabel`) and value, and a cross; beside a test of one value, while `testFields` gives any, a select of what it is tested against (`Against`), "Value" or one of those fields, by table, through `withTestField`, a field chosen taking the value's place and, for a Date, a `NumberField` of the days added to it, a whole number from `-DAYS_MAX` to `DAYS_MAX`, refusing anything else; a condition on rows (`ListFields`) with its rows select (Any row, Every row, Number of rows, and `TOTALS`, through `withListKind`), a total's number column beside it (`totalColumns`), its tests of a row, each a column select of `testableColumns`, through `withTestColumn`, a test, a value and a cross, none on the only test of any or every row, Add test (`newRowTest`), and a count's or a total's test (`COUNT_TESTS`) and its number, a `NumberField` taking a whole number, 0 or more, for a count, and for a total a `ValidatedTextField` taking a number as the sample's are typed, and refusing anything else; a value (`ConditionValue`: nothing for a test without values; for one value the cell's control, a select of the allowed values, a `CommittedTextField` of type `date`, committed on blur or Enter, or a `CommittedTextField`; for one or more a `ConfigCheckbox` per allowed value, else a field of the values comma-separated, blanks dropped: a `CommittedTextField` for text, and for an Integer or Decimal column a `ValidatedTextField` refusing, through `listedNumbersValid`, a number written with a thousands separator, which the split would cut in two) choosing a test through `withConditionTest`; and, with two or more, "Show when [all|any|at least] of these are true", the match a select in the sentence (`MatchSentence`), at least starting at 2 with its number a select beside it, 1 to as many conditions as there are or to the number while it asks for more, the sentence shown with one condition too while the match is a number (`sentenceShown`). `ShowWhenMark`, the eye a sheet's tab, a section's header, a component and a field carry while building: `Eye`, or `EyeOff` while hidden, titled with the conditions read as a sentence. |
| `frontend/src/workbench/WorkbenchPalette.tsx` | `WorkbenchPalette`, the view's left column in the kit's palette shell: a `PaletteItem` per `PALETTE_KINDS` entry (`paletteKind`), the components and a section, in its kind's colour, starting `startCreate` on press while building, a button in the tab order adding its kind on Enter or Space (`createWithoutPointer`, `aria-keyshortcuts` "Enter"), a new component then given the focus once drawn (found by its frame's `data-widget`), so the arrows move it, and disabled in Preview (titled "Build to lay out the sheets", out of the tab order), and the switcher under them; sharing `useUIStore.paletteOpen`, collapsed to the reveal strip (labelled "Show component palette") with the compact switcher. |
| `frontend/src/workbench/ViewSwitcher.tsx` | `ViewSwitcher`, the Pricing and Workbench buttons at the bottom of the left palette while the workbench is enabled (nothing otherwise), pressing `activeView` and calling `showView`; `compact` is the column of icon buttons beside the collapsed node palette. |
| `frontend/src/workbench/WorkbenchView.tsx` | `WorkbenchView`, the view over the area below the toolbar while it is active: given `resolveGraph` by the host, it sets the pricing store's pricer (`priceWorkbenchSample` on the resolved document with the settings store's active source) while mounted and schedules a pricing when the form's `pricingBasis` or the editor's pricing context (`usePricingContext`) changes while Preview shows, and when Preview shows again, and cancels what waits when Preview is left; `WorkbenchPalette`, then the form read on first show (`load`), "Loading the workbench…", a read failure with Try again (`reload`), the stale banner with Reload, and once the form is read `PageTabs` over `SheetCanvas`, with `SchemaPane` laid over the canvas's left part while the view store's `schemaOpen`; `useWorkbenchShortcuts` with the host's `onSaveShortcut`, the toolbar's Save; the lazy Git, Assistant and Files (`FilesPanel` on `useUIStore.filesPlace`) panels as asides, else `PropertiesPanel` beside the sheets while building; and `DragChip`, which follows the pointer while a component is dragged out of the palette until the sheet's ghost takes over. |
| `frontend/src/workbench/WorkbenchDisplay.tsx` | `WorkbenchDisplay`, Display in the toolbar, `disabled` in Preview, its box closing as it is disabled (`aria-haspopup` `dialog`, `aria-expanded` and pressed while open) and the box it opens under it, as the pipeline toolbar's Source dropdown opens one (a press outside it closing it through `useClickOutside`, which hears the press as it begins, so a component's press, which cancels the mouse events after it, closes it too, and Escape, its default prevented so the sheet's own Escape does not run, giving the focus back to Display; the box, `aria-modal`, takes the focus as it opens, so no key pressed in it reaches the sheet's shortcuts, which leave a modal dialog's keys to it): the sheets' colours, Sheet background, Component background, Borders, Font, Input cells and Output cells, each a `ColourRow` (the panel's, below) of a `THEME_COLOURS` key, its label then its colour button, whose Escape closes its swatches alone and not the box, a swatch or Automatic through `change` with `setThemeColour`, a colour of its own shown on the sheet at each step of its pick, so the whole pick is one undo step. |
| `frontend/src/workbench/ValidationButton.tsx` | `ValidationButton`, Validation in the workbench's toolbar in Preview and in the underwriter app's quote bar: given the form, the values typed, and the price as last shown, a `ShownPrice` (null for none), it makes `shownChecks` and is outlined, inside its edge, `--success` while none fails and `--danger` while any does (`data-state` `passing` or `failing`), its label counting those failing; disabled, or before the form is read, it is plain and says nothing of the quote. Pressed, it opens a box under it (`role` `dialog`, `validation-box`), as Display opens one: Failing, with its count and a line for each failing check (`checkLine`), none for a check passing, or that nothing is failing; a press outside (`useClickOutside`) or Escape closes it, Escape giving the focus back to the button. |
| `frontend/src/utils/policyChange.ts` | The sample made an MTA or a cancellation in Preview (specs/workbench): `PolicyChange` (`mta` or `cancellation`), `changeDates` (the first and last date a change of the priced sample may take effect on, those it covers, null for one without both policy dates and for a cancellation), `pricedVersion` (the priced sample as the version a change is made from: what it was priced holding, what an MTA's sheets hide of its policy among it, without the identity, and what its term was charged), `withPolicyChange` (the form with its sample made the change as `AskedOfChange` says, its date and an MTA's rates, or a cancellation's from inception, through `withTyped`, the rest of its transaction_details started afresh (`startingTransaction`, the defaults a change starts with there), its other values the `cells` its price answered with, all that version holds, and each one its sheets leave out and the version holds nothing in at its default, all of them where together they change nothing that shows, else each in turn that doesn't (`withHiddenDefaults`), as the app opens one, and the priced sample as its `previous`, without what it charged) and `withoutPolicyChange` (the form with its sample a new quote again: its rows as they are, but transaction_details, which holds a project's own columns as the version changed did and nothing else, no cell for a box a change held unticked, and no `previous`). `tests/test_workbench_previous.py` holds the version it makes to what the server reads, over `frontend/src/utils/__tests__/fixtures/policyChange.json` and `policyHidden.json` beside it, and `tests/test_quote_book_changes.py` what an MTA starts with, over `policyStarted.json` beside it. |
| `frontend/src/workbench/PolicyChangeButtons.tsx` | `PolicyChangeButtons`, MTA over Cancel policy in the toolbar: enabled while the pricing store's `price` is the sample's as it stands (`previewBasis`) with dates a change may take effect on (`changeDates`); each opens a window asking for the effective date, within those dates, and an MTA's rates or whether a cancellation is from inception, and Apply makes the change through the form store's `change`, one undo step. The window closes when the sample moves on under it. While the sample is a change (`transactionType`), that change's button reads Close MTA or Close cancellation and puts `withoutPolicyChange` through `change`, off only while building and until the form is read. |
| `frontend/src/workbench/ChargePanel.tsx` | `ChargePanel`, above the sheets of an MTA or a cancellation and in no sheet, in the app under the quote's notices and in Preview: the effective date, an MTA's rates each with its total (`Rates`), a cancellation's Cancelled from inception, reason and Refund fees; a line for each amount (`Line`, by `chargeRows`) with its box, on an MTA after one for each entry of its term (`entryLabel`), its own highlighted, and on a cancellation with the fee it charges of its own on a line apart from what it gives back, and the total, the heads and all but the entries held in view (`HELD`) as the panel scrolls; the reason once anything is typed over; what an MTA changed, folded, and the notices. Its boxes are `Cell`s of transaction_details, on the quote's or the sample's `SheetValues`, whether or not a sheet holds them, off where the sheets' are; what is worked out is dimmed while it is for other values. |
| `frontend/src/utils/chargeRows.ts` | The lines of the charge panel: `chargeRows` (on an MTA each entry of its term in the order of their dates, a `DatedEntry`, what the term is to be charged and was charged so far, and what the MTA charges; on a cancellation the premium it gives back; the change's own fee and, on a cancellation whose term was charged fees or where that is not known, what it refunds of them; each a `ChargeRow`: what its columns hold, what it comes to, what of its fee the term was charged so far and why it could not be worked out) and a cancellation's amounts said as refunds, `turned` and `turnedText`. |
| `frontend/src/workbench/WorkbenchToolbar.tsx` | `WorkbenchToolbar`, the toolbar while the view shows, its controls the same in both modes, each disabled rather than gone where it has no use: `ToolbarBrand`; `SourcePipelineControls` ([frontend-shared](../frontend-shared/low-level.md)), the pipeline toolbar's Source over Pipeline, with the host's `wsStatus` and `sourceSelectionTrusted`; `UndoRedo` on the form store's history; `ZoomInOut` (`zoomBy`), these three where the pipeline toolbar has its own, its canvas actions starting with Undo/Redo and the zoom in a group spelled as this one is; a `ToolbarColumn` of Build over Preview (`showMode`); a `ToolbarColumn` of Schema over `WorkbenchDisplay`: Schema (`Database`), pressed while `schemaOpen`, opening and closing the schema's pane (`setSchemaOpen`) in either mode, disabled until the form is read, and Display and the box of the sheets' colours it opens, disabled in Preview; a `ToolbarColumn` of Reset (`RotateCcw`), disabled while building, until the form is read and while the sample is a new quote's already (`isNewQuoteSample`), pressing it putting `newQuoteSample` through `change`, one undo step, over Test quotes (`ClipboardCheck`), pressed while the test quotes' panel is open, opening and closing it, disabled while building and until the form is read; a `ToolbarColumn` of MTA over Cancel policy (`PolicyChangeButtons`), disabled while building and until the form is read; Validation (`ValidationButton`), given the form, its sample and the pricing store's price, disabled while building and until the form is read; in Preview, the pricing store's `error` as "Pricing failed: …", and no Price or Clear; and `ProjectControls` with the host's `onSave` and `onCommit`, the pipeline toolbar's own Save and Commit, and its `editingDisabled`, so both are off, and the Assistant while no turn runs, exactly when the pipeline toolbar's are. |
| `frontend/src/workbench/SchemaEditor.tsx`, `frontend/src/workbench/schema/schemaText.ts`, `frontend/src/workbench/schema/TableBlock.tsx`, `frontend/src/workbench/schema/ColumnRow.tsx`, `frontend/src/workbench/schema/ColumnDetails.tsx`, `frontend/src/workbench/schema/ColumnUses.tsx`, `frontend/src/workbench/schema/AllowedField.tsx`, `frontend/src/workbench/schema/DefaultField.tsx`, `frontend/src/workbench/schema/IndexControl.tsx` (`IndexKindSelect`, the index's choice of Numbered, Typed or A row for each value), `frontend/src/workbench/schema/IconButton.tsx`, `frontend/src/workbench/schema/DragGrip.tsx` | `SchemaEditor`, the editor in the schema's pane, the kit's `SearchField` ("Search fields", the view store's `schemaSearch`) with `CompareControls` to its right in one shared row over its tables, which alone scroll, to the view store's `schemaScroll` as it mounts, keeping it as they scroll; while the search holds text (`columnMatches`: the column's name or label holding it, case aside) each `TableBlock` shows only the columns it matches, open whatever `schemaCollapsed` says, its collapse toggle disabled, a table matching none is left out, "No fields match" stands for none, the columns the quote store keeps are not shown, and nothing structural is offered (no grips, Add table or Add column, Alt+Up and Alt+Down and Enter's next column doing nothing); only `schemaColumns(table)` listed, with managed and storage-only fields hidden but for those a sheet may show and their database problems in table details; a Keys group before Inputs and Outputs, headed Keys without supporting text, holding each identity column (`isQuoteKey`, quote_details' own among them) and each non-null `index` once as its existing `ColumnRow`, excluded from both visible input/output lists; each row retains its canonical block and index for edits, and canonical persistence and request/response shapes do not change; Keys follows the same search and Preview rules as other columns, is absent when no key matches, has no Add or drop target, and its rows cannot be reordered; in transaction_details, a Worked out by Haute group after Outputs, held to the same, of the three columns Haute works out (`isChargeWorkedOut`); its parts each in a module of `schema/` (what they share, a table's block, a column's row and details, the allowed values, the default, the index, the icon button and the grip): a block per table (`DragGrip`, the grip it is dragged by (`useListReorder`, `moveSchemaTable`), alone draggable so selecting a name's text never starts a drag, the block shown as it is dragged and the line above the block it would go to; its name in a `CommittedTextField`, Alt+Up and Alt+Down in it moving the table, its name field keeping the focus (`useRefocusAfterMove`, one for the tables), the rows select, a labelled group and heading for both Inputs and Outputs with Add column in each while editable, including empty blocks; no separate Add inputs or Add outputs actions; automatic key rows remain visible under Keys above them; headings are presentation only, with `hasInputs`/`hasOutputs` and `tablePorts` still treating a block without ordinary fields as absent; each Add column calls the existing `insertAt`/`addSchemaColumn` with its block, focusing the first column, and both its heading and Add column accept a cross-block drag through `carryOver`/`carryIn` even when empty; deleting or moving the last ordinary column makes that side semantically absent while its heading and Add column remain; no Add actions in Preview, while filtering, or in quote_details, and no empty groups or headings there; Enter on an index name only commits, never inserting a column; no new schema flag or persistence state, the column count with the table's problems, Delete, asked first (`confirmed`) when a sheet shows its columns, a condition tests them or an Import or an Export uses it (`fieldUses`, `conditionUses`, `buttonUses`, counted in those words by `usedBy`, an Export of cells, which keeps them, counted apart by `keptUses` and worded by `keptBy`), collapsible (the view store's `schemaCollapsed`)) with a row per column (`DragGrip`, its grip, dragging it within its table, in its block or into the other (`useListReorder`, one for each block, its drop into the other block's list `moveSchemaColumn` with that block), none for the index; the type marker, an `IconSelect` of `COLUMN_TYPE_OPTIONS`, the index's of Integer and Text alone; the name, committing on blur or Enter, Enter adding the next column in a populated block's last column alone and Alt+Up and Alt+Down moving it, its name field keeping the focus (`useRefocusAfterMove`, one for each table); the name field `COLUMN_NAME_WIDTH` wide (384px, shrinking only as the pane narrows), the quote's identity's on `LOCKED_FIELD_STYLE`; Label and rules shown for configurable fields, with no configuration button for fixed identity keys; Where it's used (`Eye`, titled Where it's used) after Label and rules' place on every column, the identity's, the index's and quote_details' included and in Preview too, toggling `ColumnUses` under the row (`schemaDetails` view `uses`), no wider than 32rem: `columnUses` (`frontend/src/utils/workbenchForm.ts`), the sheets using the column in their order, a sheet listed by its title while its own conditions test it or anything on it uses it, over its sections whose own conditions test it (the section's mark and title) and its components using it (showing it, a Chart's row labels among them, its conditions or a column look's testing it, an Import reading it by its name or another or giving an SQL parameter it, an Export of its table), section by section in their drawing order, each by its `name` beside its kind's mark (`WIDGET_KINDS`), one component once, with no kind or way named; the same tests `fieldUses`, `conditionUses` and `buttonUses` make, shared with them, so it lists what Remove counts; `Not used on any sheet` alone for a column nothing uses; opening it changes no schema or undo history; Remove shown only for removable columns; the summary to the right of the name and its buttons, on the name's line, cut short with its whole text its title; the name cells of the identity (`isQuoteKey`, including quote_details, whose reference's name takes typing while building: `renameReference`, a refused name said by `referenceNameProblem`) and any column with a non-null `index` bordered with 1px solid `var(--text-accent)` in `ColumnRow`; the fill and focus ring kept, ordinary columns keeping their normal border, the index's role rather than its name choosing the blue border; no key icon or toggle; Label and rules opening `ColumnDetails` (one column's at a time, the view store's `schemaDetails`) under the row, no wider than 32rem, its boxes holding no hint text: for an index, an Index values row holding `IndexKindSelect` (`setIndexKind`), visible only in this panel, each choice one edit, choosing A row for each value revealing its allowed-values controls in the same panel; for quote_details' `expiry_date`, a Cover ends row holding `CoverEndsSelect` (`setCoverEnds`), each choice one edit; for transaction_details' `transaction_type`, an Amend for row holding `AmendDaysField` (`setAmendDays`), a whole number of days from 0; opening and closing the panel change no schema or undo history, and its fieldset disables the choice in Preview; the label, the Group (its table's other groups offered through a `datalist`), Help, for a number column other than the index the Format (`NUMBER_FORMAT_LABELS` of `PIVOT_NUMBER_FORMATS`), the decimal places (Auto or 0 to `PIVOT_DECIMAL_PLACES_MAX`) and Separators (1,000), ticked under General making it a Number, Required for any column but the index, those the app sets and a validation; for a True/false output, Validation, which unticks Required as it is ticked and drops its message as it is unticked, and, while ticked, its Message; and, for an input column, the Default in a one-row table (`DefaultField`, one for MTAs and one for cancellations in the fee, by `columnDefaults`: a checkbox for True/false, a select of the allowed values while there are some, a date for a Date, else a text field, trimmed; blank or unticked is `""`), the Placeholder (not True/false or Date), a Min to Max range in `NumberField`s that refuse a non-number, and Allowed values (`AllowedField`: never typed in, but read from a CSV in the pipeline's params folder, listed through `useParamsFiles` ([frontend-shared](../frontend-shared/low-level.md): `listProjectFiles` (`pipeline`, `params`)) in a select whose blank choice is none, values typed in as an older form holds them shown as a choice of their own ("N values typed in") so the blank choice can take them away, disabled while there is no CSV to choose and nothing typed in, a folder that could not be listed saying why under it with a Retry that lists it again: a file chosen asks for its column from its header (`fetchParamFile`), and a column chosen reads its distinct values, set with `options_source` as one edit; the refresh icon reads them again, an edit only when they changed; the blank file takes them away, with a row for each; a read that fails shows the server's message as an alert under them, and one overtaken by a later choice, answering once the details close, or answering after the column's source changed in the form meanwhile (an undo, a redo, the form synced), does nothing); the index's details holding no Required, Range or Default, a typed one's Placeholder and an index of values' allowed values, which give its rows, and no other's allowed values; Remove, asked first (`confirmed`) when a sheet shows it, a condition tests it or an Import reads it or gives it a parameter), each block's Add column (the kit's `QuietAction`), the index given and taken by the operations alone (`withIndexAsNeeded`); then Add table. The fields are the kit's dense ones (`COMPACT_FIELD_CLASS`). A new table's or column's name takes the focus and is selected. Problems come from `schemaProblems` with the document's `reserved_api_input_frame_labels`. Haute's quote_details table (`isQuoteDetails`) keeps its structure: its name read only beside a lock (`DETAILS_TITLE`), its rows disabled, no Delete or Add column, no grip on it or its columns, nothing dropped on it, each column's type a fixed marker and its name read only on `LOCKED_FIELD_STYLE` (the same grey background for every quote_details column, preserving key borders), no Remove, Enter and Alt+Up and Alt+Down doing nothing, and managed fields hidden except its two fixed keys, which open database details alone without configuration controls. A column's summary (`columnSummary`), shown only when it says something, is an input column's rules, or whether an output column is required (required, the range through `formattedNumber`, the default in a one-row table, through `formattedNumber` for a number or "ticked" for True/false, the allowed values counted with the file they came from, and "a row each" for the column giving its table's rows), then, in any table, a number column's format (`formatSummary`, nothing for the index or for General with automatic decimals): `FORMAT_NAMES`' name (a currency's sign and code), its decimal places when chosen, and "no separators" while separators apply and are off; and last what it settles for the whole form (`formParts`): on `expiry_date`, that cover ends at the start of the day, and on `transaction_type`, for how many days a bound quote can be amended. Given `readOnly`, in Preview, every table is fixed as quote_details' structure is, without its lock or its note (no grip and no Add table, its name read only, its rows disabled, no Delete or Add column, each column's type a fixed marker, its name read only, its key toggle disabled, no Remove, Enter and Alt+Up and Alt+Down doing nothing), and `ColumnDetails` is a disabled `fieldset`; a table still collapses and a column's details still open. |
| `frontend/src/workbench/SchemaPane.tsx` | `SchemaPane` keeps the existing side-panel resize bounds, pane registration and schema editor. Its header holds the pane title and Close; the editor owns Export SQL beside Refresh. The editor owns the shared search/database row and collapsed Database changes disclosure. `useStoreComparison` runs while the pane shows. |
| `frontend/src/workbench/StoreCompare.tsx` | `CompareControls` sits to the right of Search fields in the schema editor's shared row. The Database select has an accessible label, a neutral Local option and name-only environment options. Both each option and the selected name use red (`--danger-text`) without a successful catalogue read, orange (`--caution`) after a read while comparison is pending, failed or has differences/manual repairs/blockers, and green (`--success`) only for a current Compatible comparison. Local uses normal text. Option descriptions/tooltips and the selected live status retain the status words accessibly, without visible suffixes. A raised `ToolbarButton` Refresh action calls `readAgain`, disabled for Local and while reading/comparing, with `aria-busy` and a spinning Loader2 while busy, and the original snapshot time in its tooltip. Export SQL uses the same `ToolbarButton`, follows Refresh and always opens `StoreSqlWindow`, which explains unavailability and gates copying/download separately. It uses `FIELD_CLASS` and `INPUT_STYLE`; its width is bounded so search remains usable in a narrow pane. Selected status updates are announced accessibly. Failures wrap onto a full-width line below both controls. `DatabaseMark` retains table difference marks. Field status and decisions live in the field details; no environment button strip or standing comparison panel is rendered. |
| `frontend/src/workbench/fieldDatabaseIssues.ts` | `fieldDatabaseIssues` presents a current field comparison as short issue titles, readable names/types and concrete actions. Additions consolidate differences on an old column, leaving data transfer and key updates manual; blocked additions retain the reason. Existing-column changes require manual repair, with fixed Haute types offering no schema type edit, and a database column of the field's kind holding less than Haute keeps (`Database type too narrow`) named by its database type and widened by hand, never by a Haute type change. It reads typed differences, catalogue metadata and accepted renames, never diagnostic prose. |
| `frontend/src/workbench/ColumnDatabaseDetails.tsx` | Field-local database status and choices, using the form kit's `EditorLabel` and `QuietAction` with the schema's compact controls. `ColumnDatabaseStatus` replaces the usual row summary only while a database is selected, including pending/failure/matching states, and opens a standalone database detail card beneath the row. `schemaDetails` in the view store identifies the table, column and view (`config`, `database` or `uses`); `frontend/src/workbench/schema/ColumnRow.tsx` renders only that view, each trigger reports its own expanded state, and the active trigger toggles it closed. The selection follows table/column renames and survives pane closure. `frontend/src/workbench/schema/ColumnDetails.tsx` contains configuration only. `ColumnDatabaseDetails` shows plain-language issue/action pairs, with original diagnostics and plan descriptions under a collapsed SQL details disclosure, and offers an explicit new-column/rename-source choice for missing or paired ordinary fields, labelled Renamed from with no hint text (choosing a source moves no data), disabled in Preview and while comparison is pending. Local hides the database card without opening configuration. Existing rename choices remain removable after the target becomes an index. A planned field change does not hide additional manual repair differences. `TableDatabaseDetails` places table differences and database-only fields in a collapsed disclosure inside the table, including fields omitted by a manual reshape plan, without promising automatic preservation during that migration. All views use the current form, rename and snapshot basis; no stale match or choice is shown. |
| `frontend/src/workbench/useStoreComparison.ts` | `useStoreComparison` compares the form with each environment's snapshot when the form, snapshots or shared rename choices change. Closing the pane keeps comparison state; reopening revalidates the selected catalogue. Project/form invalidation belongs to the store. |
| `frontend/src/workbench/StoreSqlWindow.tsx` | The query-only Export SQL window portals `ModalShell` to document.body with `createPortal`, derives export availability from the current comparison and revalidates the connection before showing a reused query, plain database name and saved/unsaved working-schema target. It has no selection, refresh, options, plan review or collapsed SQL, and initiates no database reads or offline generation. Copy/download validate the connection again and refuse results superseded by edits, selection changes, pane closure, Preview or a stale form. No explanatory banner or instructional footer is rendered; guidance lives in the workbench documentation. Standard 16px modal gutters align the header, scrolling query and fixed Close/Copy SQL/Download SQL footer. Shared clipboard/download helpers export the exact query as `<environment>-database-schema.sql`; pending/failed/stale/Preview/Local states prevent export and show the reason. Notices are scoped to the environment and the newly verified SQL actually exported, even when equivalent index statements are reordered during generation. |
| `frontend/src/workbench/DatabaseChecks.tsx` | `DatabaseChecks` shows current global differences, blocked diagnostics, unused-table retention and removable orphaned rename choices in a collapsed disclosure. Preview disables removal; pending/failed comparisons hide stale diagnostics. |
| `frontend/src/workbench/StorePlanReview.tsx` | `DatabaseChanges` reads the current comparison and shows a collapsed additions count. `StorePlanReview` groups create-table/add-column changes by table, with plain column names and a New table label, without nested review disclosures, migration/retention prose, orphaned rename controls or provider/revision/check-all metadata. Only failed additions show their specific reason. Empty plans say No missing tables or columns without claiming compatibility. |
| `frontend/src/workbench/DatabaseDisclosure.tsx` | `DatabaseDisclosure` shares native details/summary semantics across the field/table details and SQL review. Its Lucide chevron, rounded hover/focus treatment and indented content match the schema table controls. Only the directly owned chevron rotates on open, including nested disclosures. It holds no separate open state and keeps native summary keyboard behavior. |
| `src/haute/_quote_store/_review.py` | `review_plan` describes the existing `Plan` as typed `ReviewChange` items (`kind`, `table`, `column`, `was`, `disposition`, `description`, `quotes`) grouped by disposition (`sql`, `manual`, `retained`). SQLite retyping and reshaping are manual; rename/retype/reshape and any manual repair notes require release coordination, including key-only repairs without a plan step; activity-table creation is included, and a table the plan does not make or re-key while the reference's rename is refused, the activity table among them, is listed as manual with the reason (`held_back`). Retention descriptions use the form table's input role, with quote_details updated in place. `rename_problems` reports explicit mappings neither accepted nor already satisfied by destination-present/source-absent; it does not infer migration history. A column of the store's own is described as Haute's. The compare response uses the name-based additions plan, with the comparison's type changes no rename supersedes, for changes and SQL, while provider, manual notes, blockers and maintenance status describe the full compatibility comparison. |
| `frontend/src/workbench/columnTypes.ts` | `COLUMN_TYPES`, each column type's label, icon (the step editor's for the kind) and colour (`getDtypeColor` of its dtype), `COLUMN_TYPE_OPTIONS` for the marker, and `isNumeric`. |
| `frontend/src/workbench/useWorkbenchShortcuts.ts` | `useWorkbenchShortcuts`, the view's window-level shortcuts through `hooks/keyboardTargets.ts`: Ctrl/Cmd+S runs the host's save, `onSave` (a focused field blurred first), Ctrl/Cmd+Z undoes and Ctrl/Cmd+Shift+Z or Ctrl/Cmd+Y redoes outside a text field; outside a control (`isFormControl`) and outside the schema's pane (the view store's `schemaPane`), whose keys are its own, Ctrl/Cmd+1 fits the sheet, Escape closes the sheet's panel or the section's and, with a component selected, Escape deselects, Delete or Backspace removes, Ctrl/Cmd+D duplicates (`duplicateWidget`, the copy selected), Ctrl/Cmd+C copies it into the view store's `copied`, as it is, with its section, a toast naming it (`widgetName`), the browser's own copy of any text selected left to happen, as the pipeline editor's Ctrl/Cmd+C leaves it, and the arrows nudge by `GRID` or, with Shift, a pixel, kept inside its section (`moveWidget`), with Ctrl/Cmd resize by as much from the bottom-right corner (`grownRect` through `updateWidget`, never under its kind's least size in `WIDGET_KINDS`, its section and sheet growing to hold it, as the handle there does), a burst of either within 800ms one undo step through `pushSnapshot` and `setFormRaw`, a drag under way finished first (`endGesture`) inside a burst too, and a nudge or resize that changes nothing (held at its section's top or bottom, the sheet's left or right edge, or its least size) recording nothing, Delete, Backspace, Ctrl/Cmd+D, Ctrl/Cmd+C and the arrows only from the sheet (inside the view store's `viewport`) or with nothing focused (`onSheet`), never from a panel, the toolbar or a tab; selected or not, with a component `copied`, Ctrl/Cmd+V pastes it (`pasteWidget`, one `change`) into the selected section, else the selected component's, else the section it was copied from while that is on the sheet showing (`activePage`), else the sheet's first, the copy selected; a section header's own keys are the gutter's; in Preview, Ctrl/Cmd+S, the undo and redo keys and Ctrl/Cmd+1 alone apply; keys in a modal dialog are left to it. |
| `frontend/src/workbench/useSheetValues.ts` | `SheetValues`, what a sheet's cells hold and show (`exportCells`, what runs an Export to an Excel workbook of cells on them: Preview's `exportWorkbenchFile` on the sample's price while it is current, the app's quote's exporter from the preview store, none while building; `importRows`, what runs an Import on them: Preview's `importWorkbenchRows` on the form, the app's the preview store's `importer` on the quote while it may change, none while building, read only or on a cancellation; `rows`, `setCell`, `setRows`, `price`, `basis`, `problems` by cell key, `visibility`, the values' `sheetVisibility`, `quoted`, the schema as the values' quote reads it, `quotedSchema`, `readOnly`, `locked`, the columns whose cells take no typing (`lockedColumns` of what the sample or the quote says it is), and `appSet`, those of them the app sets, which a closed section's fill does not count), given to the components through `SheetValuesContext` and read with `useSheetValues`; each of the three made only while `active` (the sheet uses one at a time) and kept the same object through a change that leaves what it holds and shows alone, as a drag makes (its rows on the schema and the values alone, its `visibility` kept while it shows and hides the same things), so the components on the sheet are not drawn again; `useNewQuoteValues`, a new quote's while building: `newQuoteValues` of the schema, read through `withPresetRows` as each source's values are, no price, no problems, setters that type nothing, the visibility of those values with the conditions of the sheet being built (`activePage` of the view store's `pageId`) set aside, so its own conditions fade nothing on it, and not read only, so its cells are drawn as a new quote's; `useSampleValues`, the sample in Preview, edited through `change` with `withSampleCell` and `withSampleRows`, the pricing store's `price`, `previewBasis` with the context `usePricingContext` gives, and `quoteProblems` of the quoted schema and the sample once anything is typed (`quoteEligible`); in each, what Haute works out of transaction_details and, on a new quote, the fee the pipeline fills, shown from the price; `useQuoteValues`, the underwriter app's, the preview store's `quote`, `setCell`, `setRows` and `readOnly`, `locked` by what the quote is, its `price`, `basisOf` the quote with the columns its visibility hides, and `quoteProblems` once anything but what the app sets and the defaults is typed (`quoteTyped`) while it may change; `NO_VISIBILITY`, nothing shown, the visibility of values not yet read and of the New quote window, which draws a quote's details apart from any sheet, and the preview store's `NOTHING_LOCKED` for values whose cells all take typing; `useSheetVisibility(previewing)`, for what draws outside the sheet, the tabs: a new quote's (`newQuoteValues`) while building, in Preview the sample's, or the quote's while the view store's `underwriterApp` is set. Each one's visibility is the rounds' through `withPrice` with the price it shows: none while building, so every output is empty there, the pricing store's in Preview and the preview store's in the app, the last while a new one is on its way and none after a pricing that failed, `useSheetVisibility`'s too, so a tab follows its sheet. |

`src/haute/schemas.py` defines `WorkbenchStatusResponse`, `WorkbenchTablesResponse`,
`WorkbenchFormFile`, `WorkbenchFormResponse`,
`WorkbenchFormSaveRequest` and `WorkbenchParamFileResponse`
(a params file's `columns` and a column's `values`), and the underwriter app's
`WorkbenchAppReleaseResponse`, `WorkbenchAppFormResponse`, `WorkbenchAppPriceRequest` with
`WorkbenchAppQuoteEntry` and `WorkbenchAppPreviousVersion` with `WorkbenchAppMadeVersion`,
`WorkbenchAppHeldPriceRequest` and `WorkbenchAppHeldQuote` with `WorkbenchAppHeldPrevious` and
`WorkbenchAppHeldVersion`, `WorkbenchAppPriceResponse`,
`WorkbenchAppPoliciesResponse` with `WorkbenchAppPolicyRow` and `WorkbenchAppPolicyEntry`,
`WorkbenchAppPolicyResponse` with `WorkbenchAppPolicyQuote`, `WorkbenchAppPolicyStep` and
`WorkbenchAppPolicyRenewal`,
`WorkbenchAppQuote`, `WorkbenchAppQuotesResponse`,
`WorkbenchAppQuoteResponse`, `WorkbenchAppQuoteSource`, `WorkbenchAppQuoteCreateRequest`,
`WorkbenchAppQuoteSaveRequest`, `WorkbenchAppQuoteChange` with `WorkbenchAppQuoteAssign` and
`WorkbenchAppQuoteReopen`, `WorkbenchAppQuoteNote`, `WorkbenchAppQuoteChangeResponse`,
`WorkbenchAppQuoteAmending`, `WorkbenchAppQuoteAmendRequest` with
`WorkbenchAppAmendmentAnswer`, `WorkbenchAppQuoteAmendResponse` with
`WorkbenchAppAmendmentCheck` and `WorkbenchAppQuoteChanged`,
`WorkbenchAppQuoteActivityEntry` with `WorkbenchAppSavedCharge`, `WorkbenchAppRelatedQuote`,
`WorkbenchAppQuoteActivityResponse`, `WorkbenchAppPeopleResponse`,
`WorkbenchAppEditing` and `WorkbenchAppEditingResponse`;
`scripts/generate_api_contracts.py` lists the editor's responses as the `workbench`
response group and the app's as `workbench-app`, which
the builder never loads, and the bodies the app sends as the `workbench-app-requests`
request group, which only the tests load, so the form's models are generated types too;
`frontend/src/api/types.ts` re-exports them.
`haute._failure_answers` answers a `WorkbenchError` as 409. The settings parse
(`src/haute/_project_settings.py`) checks the `[workbench]` table's keys for every reader of
`haute.toml`: `enabled`; `[workbench.app]` with `APP_TOML_KEYS` beside a table for each hosted
environment holding `APP_ENVIRONMENT_KEYS`; `[workbench.store]`, a table of environments each
holding only `STORE_ENVIRONMENT_KEYS`; a retired key, a location key and a secret's value
refused in the words `refused_workbench_key` and `refused_store_key` give, which a release's
store read shares. Which of an environment's keys its provider and sign-in take is
`store_environments`' to check; a refusal the parse makes is a `ConfigError` (422).
`src/haute/_scaffold.py` renders a workbench project's `haute.toml`, `workbench_haute_toml`
(`[project]`, `[deploy.container]` with the base image on the project's Python and no setting at
its default, `[ci]`, holding `service_connection`, `DEFAULT_SERVICE_CONNECTION` (`haute-azure`), and `[ci.dev]` holding `service_connection`, `DEFAULT_DEV_SERVICE_CONNECTION` (`haute-azure-dev`), beside an Azure DevOps `provider`, and the table, `workbench_table`, its `[workbench.app] host`, `WORKBENCH_ENVIRONMENTS`'
`[workbench.app.<name>]` with `resource_group` and `container_app` empty (`HOSTED_ENVIRONMENTS`, staging and prod, are the environments the default branch's jobs roll out and `ci_server_engine` reads; dev's app is rolled out by the dev stage alone), and the quote store's
`WORKBENCH_ENVIRONMENTS` declared on the one provider, `STORE_USERNAME_ENV` naming the role on
`postgresql`), `connections_toml`, their connections on that provider with the analyst's
sign-in (`connection_sign_in`, each environment's variables `HAUTE_<ENVIRONMENT>_<KEY>`),
`connection_variables`, the variables a project's `connections.toml` names, which
`app_env_example` adds to `.env.example` beside the host's credentials, and the dev stage's
beside them (`dev_secret_name` of each), under a comment of their own, the workflows always
reading them (none for a provider whose jobs read none, `ci_secret_names(host, ci)` empty), the workbench's
workflows, `workbench_ci_files(host, ci, *, store, dev_service_connection, ...)`, the same
whether or not the project has a dev app (`.github/workflows/ci.yml`, `release.yml`,
`release-production.yml` and `release-dev.yml`, or
`.gitlab-ci.yml`, or `azure-pipelines.yml`: the validate job ending in `haute app build`, on
GitHub the jobs of `ci.yml`, which `release.yml` calls ([pipeline-config](../pipeline-config/low-level.md)), its
`test_quotes_report.md` kept as the job's artifact whether it passes or fails (GitHub's
`actions/upload-artifact` under `if: always()`, GitLab's `artifacts` with `when: always`,
Azure DevOps' `publish` under `condition: succeededOrFailed()`), and
on the default branch alone, a manual run's included, the publish job logging in to the
registry with the host's credentials, running `haute app build --push` and rolling staging to
the reference it prints with `haute app rollout staging --image`, then running `haute app
impact` and keeping `impact_report.md` as the job's artifact when it was written, the job
passing or failing (GitHub's `actions/upload-artifact` under `if: always()`, GitLab's
`artifacts` with `when: always`, Azure DevOps' `publish` under `condition: succeededOrFailed()`),
on Azure DevOps each of the three an `AzureCLI@2` step under `[ci] service_connection`
(`_azure_cli_step`: `scriptType: bash`, an inline script under `set -eo pipefail`), since a
step's sign-in can ask for new tokens only in its first minutes: the first logs in to the
registry with `az acr login --name "$registry"`, the registry's whole login server as
`haute ci registry-host` prints it, which the Azure CLI reads the registry's name from (a
name is not always the host's first label: `pricing-a1b2c3.azurecr.io` is the registry
`pricing`), and runs `haute app build --push`, its output kept in `publish.log`; the second and third export
`AZURE_SUBSCRIPTION_ID` from `az account show --query id --output tsv`, assigned before it
is exported so that a failed read fails the step, and run the rollout to `publish.log`'s
last line and the impact; no stage names the `haute-credentials` group and no step an
`env` of secrets,
and a production job run by
hand, GitHub's `release-production.yml` (`github_release_production_yml`: a `verify` job
with `permissions: contents: read`, no secret and the `main` condition runs
`_GITHUB_ROLLOUT_VERIFY_SCRIPT`, given `COMMIT: ${{ inputs.commit }}` and the token as
environment values, which resolves the commit given, 7 to 40 hex digits and anything else
refused, or `GITHUB_SHA` when none is, through `repos/{repo}/commits/{ref}`, holds
`repos/{repo}/compare/{sha}...main` to `identical` or `ahead` with that commit as its
`base_commit`, and only then writes the whole id as its `commit` output; the `production`
job `needs: verify` and checks out `needs.verify.outputs.commit`, never the input),
GitLab's manual `deploy-production` job and Azure
DevOps' `DeployProduction` stage (`trigger: manual`, with no `dependsOn`, which Azure DevOps
refuses to queue beside it, and the `condition` `eq(variables['Build.SourceBranch'],
'refs/heads/main')`), rolling production with `haute app
rollout prod --from staging`, on Azure DevOps one more `AzureCLI@2` step under the connection,
exporting `AZURE_SUBSCRIPTION_ID` as the staging rollout's does, so a subscription `az account
show` cannot read fails the step before the rollout runs;
and the dev stage run by hand on any branch (GitHub's
`release-dev.yml`, `github_release_dev_yml`, `workflow_dispatch` alone, its one job `dev`
naming no `needs` and no branch condition, its login step opening with
`_github_dev_sign_in_lines`, a `: "${AZURE_CLIENT_ID:?Set the repository secret
DEV_AZURE_CLIENT_ID: ...}"` for each of the host's secrets, so a `DEV_` secret the repository
lacks, which GitHub gives as empty, ends the job naming it before the login; GitLab's
`deploy-dev` job in its own `dev` stage
after `validate`, `needs: []`, its rules those of the validate jobs, a merge request's
pipeline and the default branch, and a third, a pipeline run by hand (`$CI_PIPELINE_SOURCE ==
"web"`), which no other job's rules name, so a pipeline run by hand on a branch other than the
default holds it alone and one on the default branch holds the default branch's jobs beside
it, each `when: manual` with `allow_failure: true`; Azure
DevOps' `DeployDev` stage, `dependsOn: []`, no `trigger` and no `condition`, a `deployment`
under the environment `dev`, the last item of `stages:` under the template expression
`${{ if eq(parameters.deployToDev, true) }}` on the run parameter
`AZURE_DEVOPS_DEV_PARAMETER` (`deployToDev`, a boolean, `false` by default, shown as Deploy
this branch to the dev app), which the file declares under `parameters:` before its
triggers, so the stage is in a run started by hand with the box ticked and in no other,
Azure DevOps checking a run's service connections as it is queued), which logs in to the registry, runs `haute app
build --push` to `publish.log` and `haute app rollout dev --image` with its last line
(`_publish_and_dev_script`, the publish line and the staging lines' image read shared, on
Azure DevOps two `AzureCLI@2` steps as the publish and staging rollout are, under
`dev_service_connection`), signed in with the dev credentials alone: on GitHub a job-level
`env:` (`_github_dev_secrets_env`) giving each of the host's secrets its value from the
secret `dev_secret_name` names, `DEV_SECRET_PREFIX` (`DEV_`) before it
(`AZURE_CLIENT_ID: ${{ secrets.DEV_AZURE_CLIENT_ID }}`), on GitLab exported at the head of the
job's first script entry, before the registry login (`_gitlab_dev_sign_in_lines`: `:
"${DEV_AZURE_CLIENT_ID:?...}"`, which ends the job naming the variable when it is unset or
empty, then `export AZURE_CLIENT_ID="$DEV_AZURE_CLIENT_ID"`; GitLab runs a job's entries in one
shell), never as the job's `variables:`, which lose to a project variable of the same name
and so, on a protected branch's pipeline, to staging's and production's; and
no other job naming a `DEV_` secret nor the dev stage a secret without it;
every job that rolls out given the host's credentials (the dev stage, dev's), an hour
(publish, dev) or forty-five minutes (production), and serialised per environment: GitHub's
`concurrency` group, GitLab's `resource_group` (`_STAGING_GROUP`, `_PRODUCTION_GROUP`,
`_DEV_GROUP`, `haute-app-dev`), Azure DevOps' `lockBehavior: sequential`; every job run where `runner` says, `[ci] runner`, when it names one
(`_pin_ci_runner`, [pipeline-config](../pipeline-config/low-level.md))),
`ci_credentials` (the
`TARGETS` key whose credentials a project's CI reads: a workbench project's host, refused
naming `[workbench.app] host` when it names none), and the blank form as `starter_form`;
`src/haute/cli/_init_cmd.py` writes them for `haute init` answered for workbench pricing, and
`src/haute/cli/_ci.py` the workflows and `.env.example` again for `haute ci update`, which
reads no `[workbench.app.dev]` and refuses, in a workbench project whose Azure DevOps
pipeline signs in through service connections, a `[ci.dev] service_connection` that
`service_connection_problem` refuses, empty included, under that key's name, the pipeline
always naming it; `haute ci secrets` and the Push's secrets name and set the dev secrets
while the project has a dev app, `src/haute/_workbench_config.py::dev_app` (the
`AppEnvironment` of `[workbench.app.dev]` when it names both `resource_group` and
`container_app`; None when the table is absent or names neither; a `WorkbenchConfigError`
naming the empty key, and that emptying both leaves the project without a dev app, when it
names one alone), so a project without one is never asked for them;
`src/haute/_git_setup.py` seeds the pipeline folder's `workbench/` and `connections.toml` into an unborn repository's root commit.

The view's host is in files other components own. `frontend/src/App.tsx`
([frontend-graph-canvas](../frontend-graph-canvas/low-level.md)) hides and fences the
pipeline editor while `activeView` is the workbench's, swaps the lazy `WorkbenchToolbar` for
`Toolbar`, renders the lazy `WorkbenchView` over the pipeline region with
`resolveWorkbenchGraph` (the whole document, through `documentGraphPayload`),
gives both toolbars the same `requestSave`, `requestCommit`, `wsStatus` and `sourceSelectionTrusted`, and the view `requestSave`
for Ctrl/Cmd+S, and ends the palette column with `ViewSwitcher` while the workbench is
enabled;
`frontend/src/hooks/useKeyboardShortcuts.ts` registers nothing while its `enabled` is false,
and `frontend/src/hooks/keyboardTargets.ts` holds the keystroke rules both shortcut hooks
share. `frontend/src/components/ProjectControls.tsx`,
`frontend/src/components/SourcePipelineControls.tsx` and
`frontend/src/components/form/IconSelect.tsx` ([frontend-shared](../frontend-shared/low-level.md))
are the toolbar's right-hand group, its Source/Pipeline column and the icon-over-select
control the view reuses;
`frontend/src/hooks/useListReorder.ts` (frontend-shared) is the drag-reorder hook the fields'
order and the sheets' tabs share with the step editor's cards; `frontend/src/haute-ui/PaletteShell.tsx`'s reveal
strip takes the label the component palette gives it;
`frontend/src/stores/useGraphStore.ts` exports `appendHistoryEntry`, the one history rule;
and a Chart draws through Explore's chart modules
([frontend-preview-explore](../frontend-preview-explore/low-level.md)):
`frontend/src/panels/explore/chartRuntime.ts`, the lazy ECharts runtime, which registers
Pie for it and passes a new option's merge settings through, and
`frontend/src/panels/explore/chartTheme.ts`, the chart theme read from the page's tokens.

The Workbench Input reaches across Haute. `src/haute/_types.py` declares
`NodeType.WORKBENCH_INPUT`, its `workbench_input` decorator name, `WorkbenchInputConfig` and
`REQUEST_INPUT_NODE_TYPES`; `workbench_input` is a decorator of `NodeRegistry` in
`src/haute/pipeline.py`, so `Pipeline` and `Submodel` both have it; `src/haute/_config_io.py`,
`src/haute/_config_validation.py` and `src/haute/node_defaults.json` give it its folder,
config shape and default; `_build_api_input` in
`src/haute/_builders.py` and `_gen_api_input` in `src/haute/_codegen_builders.py` are
registered for both request inputs. Every check under `src/haute` that asks whether a node
reads the request tests membership of `REQUEST_INPUT_NODE_TYPES` (in execution, projection,
seeding, input preparation, sizing, data points, standalone nodes, parsing, identities,
recovery, saving, tracing, scoring and deploy), and every mapping keyed by node type that
has a Quote Input entry has a Workbench Input entry (a `node_type_table` lists every type),
which differs only where the two read differently: `src/haute/execution.py::_RUNTIME_INPUTS`,
the files each node type reads, has none for a Workbench Input, which reads none. Its tables are `haute._workbench_tables`' and its reading
`haute._workbench_input`'s: its frames without a request, read from its sample, come from
`workbench_table_frames`, through `resolve_workbench_input_from_config` in
`src/haute/_node_apply.py`; its ports from `workbench_table_labels`, which reads the tables
alone; a deployed request's frames from `workbench_request_frames`, which
`_score_graph_lazy` in `src/haute/deploy/_scorer.py` injects; and its request's schema, for
deploy, from `quote_schema` of its ports. The generic readers of a request input's tables
each decide by type: `_declared_api_input_port_columns` in `src/haute/projection.py`,
`_declared_api_input_frame_schema_items` in `src/haute/_execute_lazy.py`,
`_validator_issues` in `src/haute/_node_config_recovery.py`, `_resolve_api_input_table` in
`src/haute/_data_points.py`, `recoverable_request_input_source_handles` in
`src/haute/_editor_identities.py` (recovery and the document's identities), the test-quote
scoring in `src/haute/deploy/_validators.py` and the table-name clash check in
`src/haute/routes/_save_pipeline.py`. `src/haute/_graph_utils.py`, which
`haute._types` imports, holds the same set as plain values, `REQUEST_INPUT_KINDS`, and
`is_frame_label`, the one rule a Quote Input's table labels, a workbench table's and
column's names and the editor's source handles follow.
`src/haute/_graph_shape.py` holds `SINGLETON_NODE_GROUPS` and `validate_singleton_groups`,
which save (`src/haute/routes/_save_pipeline.py`) and deploy (`resolve_config` in
`src/haute/deploy/_config.py`) enforce and the assistant's capability manifest
(`src/haute/assistant/_catalog.py`) reads; `src/haute/assistant/_ops.py` refuses to author a
Workbench Input, and its node card is `src/haute/assistant/assets/node_cards/workbenchInput.json`.
A Workbench Input makes no input-cache request: `inputSnapshotSource`
(`frontend/src/utils/inputSnapshotSource.ts`) gives a snapshot source only to a request input
with a structured `path`. In the editor, `frontend/src/utils/nodeTypes.ts` holds the Workbench
Input's `NODE_TYPE_META` entry, `REQUEST_INPUT_TYPES`, `isRequestInputType`,
`singletonTypesOccupiedBy` and `singletonLimitMessage`, and every request-input check uses
`isRequestInputType`; `frontend/src/panels/NodePalette.tsx` shows the Workbench Input in the
Quote Input's place while the workbench is enabled and drags it with its plain default
config; `requestInputSourceHandles` and `requestInputFrameColumns` in
`frontend/src/utils/apiInputPorts.ts` derive a request input's frames and their columns by
its type, a Workbench Input's from the newest fetch, and `edgeInputName` there, as
`edgeInputIdentity` in `frontend/src/utils/editorIdentities.ts`, names an edge out of a
Workbench Input by its handle, which an identity request for it sends none of;
`useWorkbenchConnections` alone removes its connections on a port that has gone; `filterIncomingEdges` in
`frontend/src/utils/graphHelpers.ts` keeps a synced connection on any named port of a
workbench node, for that hook to judge; and `NodeConfigEditor` renders `WorkbenchInputEditor` for a Workbench Input and `ApiInputEditor`, the
table editor, for a Quote Input.

The Workbench Output reaches across Haute the same way. `src/haute/_types.py` declares
`NodeType.WORKBENCH_OUTPUT`, its `workbench_output` decorator name, `WorkbenchOutputConfig`,
its place in `SINK_ONLY_NODE_TYPES`, and `RESPONSE_NODE_TYPES`, the Quote Response and the
Workbench Output; `workbench_output` is a decorator of `NodeRegistry`; `src/haute/_config_io.py`,
`src/haute/_config_validation.py`, `src/haute/_config_builder.py`, `src/haute/_cache.py` and
`src/haute/node_defaults.json` give it its folder, config shape, config-folder parsing, cache
classification and default. `_build_workbench_output` in `src/haute/_builders.py` and the
standalone runner in `src/haute/_standalone_nodes.py` both call
`assemble_workbench_output_from_config` in `src/haute/_node_apply.py`, the first with the
target handles of the node's incoming edges and the second with the target ports of its
`pipeline.connect` calls, which `Pipeline` passes to the node it runs; `_gen_output` in
`src/haute/_codegen_builders.py` is registered for it. The checks that mean "the pipeline's
response" test membership of `RESPONSE_NODE_TYPES`: `Pipeline._resolve_output_node`,
`find_output_node` in `src/haute/deploy/_pruner.py`, the trace pass-through in
`src/haute/_trace_correlation.py`, and `SINGLETON_NODE_GROUPS`; `as_response` in
`src/haute/_workbench_output.py` turns either's result into the frame a request is answered
with, and `src/haute/projection.py` covers it with the generic contract rule. The assistant's
`src/haute/assistant/_ops.py` refuses to author a Workbench Output as it refuses a Workbench
Input, and its node card is `src/haute/assistant/assets/node_cards/workbenchOutput.json`. In
the editor, `frontend/src/utils/nodeTypes.ts` holds its `NODE_TYPE_META` entry,
`RESPONSE_TYPES` and `isResponseType`, which `singletonTypesOccupiedBy` and
`singletonLimitMessage` use for the response pair; `frontend/src/nodes/PipelineNode.tsx` renders
its tables as target port rows through `FramePortRows`; `frontend/src/panels/NodePalette.tsx`
shows it in the Quote Response's place while the workbench is enabled and drags it with its
plain default config; `validatePipelineConnection` in
`frontend/src/utils/connectionValidation.ts` takes a connection to it only on a port of the
fetched response tables; `useWorkbenchConnections` removes the connections whose port a fetch
no longer has; and `InputSource` in
`frontend/src/panels/editors/_shared.tsx` carries each input's `targetHandle` for its panel.

## Key types and data structures

- **`AppQuote`** (`src/haute/_quote_store/_book.py`, frozen): a quote as its quote_details
  row holds it: `reference`, `option`, `details` (the row by column name, with the
  transaction_type, effective_date and cancelled_from_inception its transaction_details says,
  read from the row's own source_relation, change_date and change_from_inception; dates as ISO
  text, blanks left out), `stage` (`draft`, `final`, `bound`, `declined` or `not_taken_up`, or a change's `quote` or `actioned`),
  `assignee`, `archived`, `version` (the
  version a change names, moved on by every write but a note), `content_version` (its version
  when what it holds last changed), `saved_at`, `saved_by`,
  `priced_release` (the release whose pricing the output tables hold, `None` unpriced),
  `source` (a **`Source`**: `reference`, `option`, `relation`, `duplicate`, `renewal`,
  `alternative`, `mta` or `cancellation`, `content_version`, the source's as this one was
  made, and, asked of a renewal and kept in no column, `continues`, whether it goes `under` its
  source's reference), `note`, `note_by` and `note_at`; `term`, which of its reference's terms
  it is of; `bound_option`, the option of its
  term that is bound, its own among them, `None` while none is, and `current_option`,
  the one its term stands at, bound or the newest actioned; `start`, the option of the quote that
  took its reference, which it was made from, its own where it took it itself; `taken_by`, the first
  option in use of another that has the reference now, `None` while none has; `renewed_from`, the
  reference and option its term was renewed from, `None` where no Renew made it; `earliest_inception`, the first
  day the term before its own does not cover, `None` in the first and while that one has none bound, and `next_bound`,
  the option bound in the next; `out_of_date`, what was
  done since a change at quote was made that it would undo, `None` while it is in date; and,
  read from its activity, `final_by` and `final_at`, kept once bound, `locked_by` and
  `locked_at`, who bound or actioned it and when, `archived_by` and `archived_at`. Its `kind`
  is its transaction type, its `label` is `ABC-1/2`, and `priced` whether it holds a pricing.
  **`OpenQuote`**: `quote`, `rows` (by table name, as the store holds them, but a numbered table's
  under their numbers on the sheet), `values` (by table
  name, rows keyed by column name, as cell text),
  `outputs` (each output table's rows by name as the pricing rendered them, numbered so too, `None`
  unpriced)
  and `dropped` (each preset row whose value is no longer allowed, `table row N (value)`).
  **`PricedOutputs`**: `release` and `priced` (a `Priced`, its `document` the pricing's response
  document, every value that is not finite null). **`QuotePage`**: `quotes`, `next_cursor` (an opaque cursor of the
  order, the last quote's keys). **`Policy`**: `row` (its **`PolicyRow`**), `entries` (an
  `AppQuote` each, in the order they were made), `steps` (each entry's, by its option: an
  **`EntryStep`** (`src/haute/_quote_store/_history.py`, frozen) of `stage`, `action` (what began it, a
  `StepAction`, `None` where the history does not say), `version`, the entry's as the step left it, `at`, `by`, `reason`, `premium` and `differs`,
  each a **`Premium`** of `full_term` and `charged`), `failing` (how many checks each saved as failing
  them fails, by its option), `leads` (an option) and `renewed_to` (a **`RenewedTo`** for each reference in use as a renewal
  of it: `reference`, and `source_option`, the entry renewed). **`PolicyRow`** (`src/haute/_quote_store/_policy_list.py`, frozen), a reference
  on the Quotes page: `reference`, `title`, `insured`, `broker` and `inception_date`, the leading
  entry's, its `term`, `status` (`draft`, `final`, `bound`, `cancelled`, `declined` or `not_taken_up`),
  `cancelled_from_inception`, `renews_on`,
  `archived` (every entry is), `in_progress` (**`PolicyEntry`**: `option`, `term`, `kind`,
  `stage` and `assignee`), `saved_at` and `saved_by`, its newest save's, and `version`, what the versions of all under it
  come to, archived entries' among them, which any change under it moves on. **`PolicyPage`**: `policies`,
  `next_cursor` and `counts` (`mine`, and each status and `archived` of what is searched for). **`QuoteActivity`**: `entries`
  (**`ActivityEntry`**: `action`, one of `created`, `saved`, `assigned`, `archived`,
  `restored`, `finalised`, `reopened`, `bound`, `actioned`, `undone`, `declined`, `not_taken_up`,
  `amended`, `noted` and `exported`,
  `actor`, `at`, `version` (the version exported for an export, `None` for a note),
  `assignee`, `note`, `reason`,
  `priced_release`, `charge` (what a save, or an amendment that gave the quote a new price, worked
  out that it charges, read through `src/haute/_quote_store/_history.py::read_charge`), and an
  amendment's `changes`, `kept`, `fails` and `problem`, `_changes_kept`), `source`
  and `derived`
  (**`RelatedQuote`**: `reference`, `option`, `relation`, and its `label`).
- **The store's tables** (`src/haute/_quote_store/_schema.py`): a **`StoreSchema`**
  (`metadata`, `tables`, each a **`StoredTable`** of the form's table and its SQLAlchemy
  table, `many` for a many-row one, and the `activity` table). Each table of the
  form's schema is a table of its name: its columns the form's, in the form's order, each
  type a SQL type (Text, Integer as BIGINT, Decimal as a double, True/false as a boolean, Date
  as a date), every one of the project's nullable; the quote's reference, under the name
  the form gives it (`StoreSchema.reference`, `quote_reference` until renamed; VARCHAR(40)) and
  `quote_option` (BIGINT), with a many-row table's index (BIGINT for Integer, bounded
  text through `_index_text` for Text), NOT NULL and its
  primary key; every table but quote_details referring by its identity to its quote's
  quote_details row. quote_details also holds the store's own columns, which no request
  holds: `quote_version` (NOT NULL), `saved_at` (a UTC moment, NOT NULL), `saved_by` (NOT
  NULL), `priced_release`, `source_reference`, `source_option`, `source_relation`,
  `content_version`, `source_version`, `term`, the note, `handover_note`, `note_by` and
  `note_at`, and `change_date` and `change_from_inception`, an
  MTA's or a cancellation's effective date and whether it cancels from inception as its
  transaction_details holds them, null on a new quote, written in the statement that writes the
  row, so the Quotes list reads one table; the details the app sets on every write
  (`stage`, `assignee`, `archived`, `created_date`, `created_by`, `modified_date` and
  `modified_by`) are NOT NULL. A database holds no record of its tables' shape. The
  structure a plan is made between (`structure`): the tables, each under the `key` it is
  planned by (its name in the form, or `database:` and the database's name for one the form
  does not have), with its name, rows and columns (its inputs, then its outputs), each under
  its key with its name, type and `index`, and, read from a catalogue, its `sql_type`; a
  column moved between a table's blocks keeps its key and is no step. **`Plan`** (`src/haute/_quote_store/_migrate.py`, frozen):
  `steps`, `refusals`, `recorded` (the structure the tables have once it is carried out),
  `before` (the structure it was made from, `None` for a database holding no store),
  `activity` (whether it makes haute_activity) and `notes` (what no statement of it changes).
  **`Step`**: `kind`, the `table` and `column` by their names after it and by their keys
  (`table_key`, `column_key`),
  `was` (the name before a rename) and `quotes` (how many quotes hold values in what it
  concerns, `None` when nothing was counted). **`Catalogue`**
  (`src/haute/_quote_store/_catalogue.py`, frozen): its `tables`, each a **`CatalogueTable`**
  (`name`, `columns`, `primary_key`, `unique`, each set of columns a unique constraint or a
  unique index holds, `references`, each foreign key a **`CatalogueReference`** (`columns`,
  `table`, `referred`, the referred table's columns paired in order with `columns`, and
  `sql_schema`, the referred table's SQL schema, `None` for the store's own), `quotes`) of
  **`CatalogueColumn`**s (`name`, `kind`, `type`, `nullable`, `capacity`, a
  **`Capacity`** (`bits`, an integer's or a Decimal's; `length`, the most a text holds in its
  engine's units, `None` for any; `every_character`, `unpadded` and `zoneless`, each `False`
  where the type holds less), `numbered`, whether the database numbers it as a row is
  inserted, `collation`, `quotes`); its API shape the **`WorkbenchCatalogueTable`**,
  **`WorkbenchCatalogueReference`**, **`WorkbenchCatalogueColumn`** and
  **`WorkbenchCatalogueCapacity`** of `src/haute/schemas.py`, every field required,
  their counts `None` when the table lacks the quote's reference, as the database names it,
  or `quote_option`. **`StoreIdentity`** (`src/haute/_quote_store/_catalogue.py`, frozen;
  `Catalogue.identity()`): the database's own names for the quote's reference, read from
  its catalogue alone: `reference` (the column of `quote_details`' primary key that is not
  `quote_option`, where that key is those two columns; None otherwise), `tables` (each
  table's column for it by table name: the column its foreign key on the identity pairs
  with `quote_details`' reference, the one in its own primary key where it holds several,
  else a column of that name where it holds no such foreign key) and `unclear` (each table
  whose reference cannot be told, with the columns it could be); `of(table)` is the
  identity's two columns as a table names them, None for a table that is not the store's.
  `compare` pairs the form's reference with `tables[...]` in every table before any column
  is matched by name, compares each table's keys and both ends of its foreign keys under
  the form's name (`_as_named`), and plans a `rename reference` step for each table, kept
  ones and `haute_activity` among them, that names it otherwise, whatever else the plan
  does to the table: one whose columns it does not plan (a reshape, which only a note
  changes, or a table whose change is refused whole: `quote_details`' rows, a rename onto a
  removed table's name, an index's rename onto a column's name) has it renamed in place as
  a kept table has (`_rename_reference_in`), and a column of its own under the new name
  refuses the rename everywhere; `Plan.reference_refusals` holds what refuses the rename,
  and while any stands the plan renames the reference in no table, makes none,
  `haute_activity` included, since each would refer to `quote_details` by the reference's
  new name, and re-keys none (`rekey table`), since a table's new key leads with the
  reference under the new name, which the table does not hold: the script notes each
  table it does not make or re-key, and the review lists it as manual with the reason
  (`held_back`). Every table the script makes, a renamed table an export of additions
  makes afresh among them, goes through that one rule (`_make_table`). `_emit` writes the renames with the other column renames, through
  their temporary names, in every export. **`Comparison`** (`src/haute/_quote_store/_compare.py`, frozen):
  `differences`, each a **`Difference`** (`table` and `column`, the form's names, `kind`, a
  `DifferenceKind`, and `message`), `extras`, each an **`Extra`** (`table` and `column`, their
  names in the database, `form_table`, the form's table's name, and `quotes`), `renames`, each a
  **`Rename`** (`table` and `column`, the form's names, and `was`, the database's name), the
  `plan`, and `matches`. **`Connection`** (`src/haute/_connections.py`, frozen): `name`,
  `provider`, `database`, `server`, `schema`, `auth` and `variables`. `haute_activity` holds
  `activity_id` (generated), `operation_key` (unique), the quote's reference under the
  form's name, `quote_option`,
  `quote_version` (null for a note), `occurred_at`, `actor`, `action`, `assignee`, `note`,
  `reason`, `priced_release`, and an amendment's `changes` (what it changed, the premium and the
  fee it kept, what then failed and why it had no price, with, as an undo's, every row the quote held
  before where it gave it a new price, `_as_held`, as JSON text), indexed by the quote and its order.
- **`WorkbenchConfig`** (`src/haute/_workbench_config.py`): `enabled`, `project_root`,
  `app_host` (the `[workbench.app]` table's `host`, `None` without the table),
  `app_edit_role` (its `edit_role`, stripped, `None` when unsaid), `store` (the
  `[workbench.store.<name>]` tables, each a **`StoreEnvironment`**: `name`, `provider`, `auth`,
  `None` for a file's database, and `variables`, each sign-in key with the variable it names,
  an optional key named only when given, `()` for none), `form_folder` (the
  pipeline folder's `FORM_FOLDER`, the pipeline folder the parent of
  `resolve_pipeline_file(project_root)`) and `form` (`form_folder` relative to the project
  root, posix, `rating/workbench` in a new project). `read_workbench_config(project_root)`
  returns a disabled config when `haute.toml` or its `[workbench]` table is absent, and raises
  `WorkbenchConfigError` (a `WorkbenchError` and a `ConfigError`) when the table lacks
  `enabled`, gives `enabled` a non-boolean, or gives `app` a `host` that is not one of
  `APP_HOSTS` or an `edit_role` that is not a name (the settings parse has refused a file it
  cannot read and any key the table cannot hold, `form` with "[workbench] form was removed:
  the form is the pipeline folder's workbench/ folder; delete the key"); and, while enabled, when the project has no pipeline file or the
  form folder resolves outside the project root (a `workbench` symlink or junction leading
  out of it).
- **The form folder's files** (`_workbench_folder.py`, the folder module): strict pydantic
  models of the files, separate from `FormSpec`, each `extra="forbid"`, read from JSON that
  refuses a key given twice (`object_pairs_hook`). The keys that say what a thing is are
  required in the file models, with no default, though `FormSpec` gives some of them one:
  the index's `version`, `name`, `schema` and `sheets`; a table's `rows`; a column's `name`
  and `type`; a sheet's `title` and `width` and a section's
  `title` and `height`, with their `sections` and `components`; each placement's
  `component`, `x`, `y`, `w` and `h`; a component's `type`. Of the other fields, one with a default in `FormSpec`'s
  model has the same default in its file model and is left out at it; a field with none
  (an `ImportWidget`'s `label`, `source`, `table`, `mode` and `column_names`, an
  `ExportWidget`'s `label`, `target` and `tables`, their sources' and targets' fields, a
  group's `match` and `conditions`, a test's `op`) has none in the file either. The
  models, each key in this order:
  - `IndexFile`: `version` (the literal 3), `name`, `theme` (a `Theme`, left out while every
    colour is None), `cover_ends` (left out at `end_of_day`), `amend_days` (left out at 30), `schema` (the tables' names as spelled, in order, `quote_details`
    first) and `sheets` (the sheets' file names, in tab order). Before the model, the
    folder module reads the index's `version` alone and refuses 1 or 2 with the Failure
    model's message, so an older folder is never parsed as this one.
  - `TableFile`: `id`, `rows`, `inputs` and `outputs` (each a list of `ColumnFile`, `[]` by
    default and left out while empty); the table's name is its index entry and its file is
    that name in lower case. `ColumnFile`: `id`, `name`,
    `type`, then `SchemaColumn`'s other settings in its order; an output's `min`, `max`,
    `options`, `options_source` and `default_value` (`INPUT_ONLY`) are refused, naming the
    table and column, but for the `options` and `options_source` of an output that is an
    index of values (`"index": "values"`), and two columns of the file whose names are one
    whatever their case, in one block or across both, are refused. A column holding `key`
    or `row_per_value`, which no form holds now, is refused as any unknown key is. An
    output's `index` is written and read as any setting is, and where it may stand is
    `_check_keys`' to say, so a table of outputs alone keeps its index, renamed or not,
    through a save and a read; an index of values is written with its `options_source`
    alone, as an input's sourced values are, whichever block holds it.
    `QuoteDetailsFile`: `columns`, each a `name` among
    `QUOTE_DETAILS_COLUMNS` and, as `_check_quote_details` allows them, `label`, `group`,
    `help`, `placeholder`, `number_format`, `decimal_places` and `use_grouping` on any
    column and `required`, `min`, `max`, `options`, `options_source` and `default_value` on
    the columns that take them (`details_rules`: every one on a column the underwriter types,
    none on one the app sets), each column's keys in `SchemaColumn`'s
    order; a column named twice is refused, and the file lists columns in Haute's order.
    `TransactionFile`: `columns`, the same settings on Haute's columns, of which
    `CHANGE_DETAILS` names the rules each saying what an entry is takes, the fee alone taking
    `cancellation_default` and the full-term premium alone how the amounts show, then `inputs`
    and `outputs`, the project's own columns; the options Haute gives `rates_basis` are never
    written.
  - `SheetFile`: `title`, `width`, `show_when`, `sections`; `SectionFile`: `title`,
    `height`, `show_when`, `collapse`, `description`, `components`, each a `PlacementFile`: `component` (the
    component's name, an identifier) and `x`, `y`, `w`, `h`, strict whole numbers, `x` and
    `y` from 0 and `w` and `h` from 1; `width` and `height` strict whole numbers from 1.
  - A component file per kind, discriminated by `type` (`table`, `collection`, `chart`,
    `heading`, `import`, `export`), holding the kind's `FormSpec` fields but `id`, `name`,
    `x`, `y`, `w` and `h`, in the kind's order.
  - The sample: a list of rows, each row a mapping of column names to `Cell`s.

  References, each field as the file spells it and the `FormSpec` field it fills: a field
  in `fields` and a Chart's `category` are `"table.column"` strings (a `FieldRef`); a
  one-row condition is `{"column": "table.column", "op", "values"}` (`Condition.table` and
  `column`), with `"field": "table.column"` (`Condition.field`) while it is tested against
  another field and `"days"` while they are not 0, each written only then; a column look's `column` is `"table.column"` (`ColumnLook.table` and
  `column`); a query parameter is `{"name", "column": "table.column"}`; a rows condition is
  `{"table": "<table>", "rows", "where"}`, a count `{"table", "where", "op", "count"}` and a
  total `{"table", "total", "column", "where", "op", "value"}`, the total's `column` and
  each `where` test's `column`, and its `field` while it has one, bare names of that table,
  a test's `days` written as a condition's are; an Import's `table` is a table
  name or null and its `column_names` each `{"column": "<bare>", "name"}`; an Export's
  `tables` are table names.
  `"table.column"` splits at its one dot (an identifier holds none). The form holds the
  names as the files do (READ-23): a reference to a name the schema does not hold, and a
  sample value under one, is kept as written, binds to nothing, and is written back as it
  was. Writing leaves out each setting at its default (`exclude_defaults=True` on the
  file models) and renders the text with `render_folder_file`: two-space indent, keys in
  the models' order, `ensure_ascii=False`, a list of numbers, a sheet file's placement, a
  schema file's column and a show-when condition each on one line (the one printer,
  `src/haute/_json_files.py::render_json`),
  other lists one item a line, LF and a final newline. A sheet file and a component file
  write their parts plainly (READ-31): a Collection's `spacers` as a `null` in `fields` at each gap's
  place (two in a row a wider gap, first or last as a spacer allows), a field with a
  `column_looks` entry of its own as an object holding `field` and its settings in its
  place in `fields` (a Table's too), and a `match` that is a number, on a `show_when` or
  a group, as `at_least`; reading turns each back into the model's `spacers`,
  `column_looks` and `match`, and refuses a rule giving both. A schema file writes a
  sourced column's `options_source` alone, never a copy of its values (READ-25): reading
  fills `options` from the params file at the form's own revision
  (`_workbench_params.fill_sourced_options`, the working tree's for the folder on disk,
  `param_values_at` for `form_at_ref`, which never reads the working tree), refusing a
  missing file, a missing column or a value the column's type does not hold, naming the
  file and the column; a release ships the values filled in. A golden folder in the tests pins
  the bytes of the test project's form and the `FormSpec` it reads as.
- **`FormSpec`** (`src/haute/_workbench_form.py`): `version` (the literal 1), `name`,
  `theme` (a `Theme`, the sheets' colours: `sheet_color`, `background_color`,
  `border_color`, `font_color`, `input_cell_color` and `output_cell_color`, each
  `#RRGGBB` in capitals or null for the editor's own),
  `cover_ends` (a `CoverEnds`, `end_of_day` or `start_of_day`, the first by default; `last_day`, the
  last day a policy expiring on a date covers, is what reads it, and `lastDay` in
  `quoteIdentity.ts`), `amend_days` (an `AmendDays`, a whole number from 0 to `DAYS_MAX`, 30 by
  default), `data_schema` (written and read as `schema`; a `Schema` of `tables`), `pages` (at least
  one `Page`: `id`, `title`, `show_when` and `sections`, at least one `Section`: `id`,
  `title`, `height` (1 or more, in pixels), `show_when` and `widgets`, every widget inside
  it, its `y` plus its `h` at most `height`, which `Section`'s after-validator holds) and `sample` (`dict[str, list[dict[str, str | bool]]]`,
  by table name then column name, `{}` for none). A `SchemaTable` has `id`, `name`, `rows`
  (`one` or `many`), `inputs` and `outputs` (each a list of `SchemaColumn`, `[]` by
  default), and the read-only `columns`, its inputs then its outputs, which every reader
  of a table's columns whatever their block takes; `own_inputs` and `own_outputs` are a
  block's columns but the identity Haute gives it (the index among them, so a file writes
  it), `typed_inputs` its own inputs but the index and `priced_outputs` its own outputs
  but the index, `priced_inputs` the inputs pricing fills all the same, on an entry of a kind
  or on any (the fee of transaction_details, on a new quote), and a table holding a typed input is an input table (`has_inputs`), one
  holding a priced output an output table (`has_outputs`), and one of outputs alone
  (`outputs_alone`) holds a priced output and no typed input; the view's `typedInputs`,
  `pricedOutputs`, `hasInputs`, `hasOutputs` and `outputsAlone` (`quoteIdentity.ts`) are
  the same rules, so the index never makes a table an output table on either side.
  Its after-validator `_check_keys` refuses, naming the table and column: an `index` on a
  one-row table; a many-row table without exactly one index; the index in the other block,
  among the outputs while the table is not one of outputs alone, or among the inputs while
  it is (`outputs_alone`: holding a priced output, an output of its own but the index, and
  no typed input); an index whose `type` is not `int` or `str` ("<table>.<column> is the
  index, an Integer or Text"); an index holding `required`, a `min` or `max`, or a
  `default_value`; a `placeholder` on an index that is not `typed`; `options` or an
  `options_source` on an index that is not `values`; an index of `values` with no
  `options_source` or no `options` ("<table>.<column> gives a row for each value, so it
  needs allowed values from a params file"); and a Text index of values with a value
  beyond `index_text_limit`: `INDEX_TEXT_LENGTH` (255) Unicode characters or
  `INDEX_TEXT_UTF16_LENGTH` (366) UTF-16 code units. Its property `index` is the index
  column, or None for a one-row table. The index is found by its kind, wherever it stands
  in its block: the editor keeps it first after the identity, and nothing reads it by its
  place. `IndexKind` is `Literal["numbered", "typed", "values"]`. A `SchemaColumn` has
  `id`, `name`, `type` (`int`, `float`, `str`, `bool` or `date`), `label`, `group` (`""` for
  none), `required`, `min`,
  `max`, `options`, `options_source` (an `OptionsSource`, its `file` and `column`, or
  null), `validation` and `validation_message` (a True/false output the pipeline fills,
  which a quote must hold true to be marked final, and what an underwriter is told while
  it fails; `SchemaTable._check_validations` refuses a validation that is not a True/false
  output, "<table>.<column> is a validation, which only a True/false output can be", one
  that is `required` too, and a message on a column that is no validation), `index` (an
  `IndexKind`, or null for any column but the index), `help`,
  `placeholder`, `default_value` (a `Cell`, text or a
  tick, strictly; `""` for none, as is `false`), `cancellation_default` (a `Cell` likewise,
  what a cancellation starts with in a field typed on MTAs too, whose `default_value` is an
  MTA's; `SchemaTable._check_cancellation_default` refuses one on any other column), `number_format` (`general`, `number`,
  `percent`, `currency_gbp`, `currency_usd` or `currency_eur`), `decimal_places` (0–10 or
  null) and `use_grouping`. A widget is a `TableInputWidget` (`type` `tableInput`, `title`,
  `fields`, `rows` 1–50, `row_numbers`, `density` (`compact` or `comfortable`), `gridlines`
  (`rows`, `all` or `none`), `striped`, `fixed_rows`, `header` (`caps` or `plain`),
  `frame`, `transposed`, `groups`, `font_size` (a `FontSize`: 10, 11, 12, 13, 14, 16 or
  18), `header_font_size` (a `FontSize` or null), `header_bold`, `header_wrap`,
  `header_orientation` (a `HeaderOrientation`: `horizontal`, `up`, `down` or `stacked`),
  `header_color`, `header_font_color`, `header_align` (a `ColumnAlign`), `grid_color`, `grid_weight` (a `LineWeight`: `thin`,
  `medium` or `thick`), `grid_style` (a `LineStyle`: `solid`, `dashed` or `dotted`),
  `frame_color`, `frame_weight` and `column_looks`, a list of `ColumnLook` (`table`,
  `column`, `header_color`, `header_font_color`, `header_align`, `cell_color`, `font_color`,
  `bold`, `align` (each a `ColumnAlign`: `auto`, `left`, `center` or `right`), `width`, `COLUMN_WIDTH_MIN` to
  `COLUMN_WIDTH_MAX` (24–1000) or null, and `show_when`, a `ShowWhen`, always by default);
  a look for a column it does not show, a second look for a column, or a look that changes
  nothing (`_PLAIN_LOOK`, always shown) refused by name), a
  `CollectionWidget` (`type` `collection`, `title`, `fields`, `columns` 1–12,
  `labels` (`above` or `beside`), `density`, `frame`, `font_size`, `header`, `header_font_size`, `header_bold` (false by default), `header_wrap`, `header_color`, `header_font_color`, `header_align` (a `ColumnAlign`), `label_width` (a percentage of its field, `LABEL_WIDTH_MIN` to `LABEL_WIDTH_MAX` (1–99), or null), `box_style` (a `LineStyle`), `box_weight` (a `LineWeight`), `box_color`, `box_align` (a `ColumnAlign`), `box_width` (`COLUMN_WIDTH_MIN` to `COLUMN_WIDTH_MAX`, or null), `frame_color`, `frame_weight`, `column_looks` (as a Table's, refused alike) and `spacers` (`[]` by default: each
  spacer the number of its fields before it, 0 or more, in order, two at one place a wider
  gap, none past its last field; one out of order or past it refused)), a `ChartWidget` (`type` `chart`,
  `title`, `fields`, `category` (a `FieldRef`, or null to number the rows), `chart_type` (a
  `ChartType`: `column`, `line`, `area` or `pie`), `orientation` (`vertical` or
  `horizontal`), `stacked`, `legend` (a `ChartLegend`: `bottom`, `top`, `left`, `right` or
  `none`) and `data_labels`) or a `HeadingWidget` (`type` `heading`, `text`, `description`
  (`""` for none), `size` (a `HeadingSize`: `large`, `medium` or `small`) and `align` (a
  `HeadingAlign`: `left`, `center` or `right`), and no `title` or `fields`) or a
  `TextBoxWidget` (`type` `textBox` and `fields`, at most one `FieldRef`, `[]` until one is
  chosen, and no `title`), each with `id`, `x`, `y` (0 or more, from its section's top-left corner), `w`, `h` (1 or more) and a `show_when` after its `fields`, a Heading's after its `description`; a `FieldRef`
  names a `table` and a `column` by name. A `ShowWhen` is `match` (`all`, `any` or a
  strict whole number, 1 or more, for at least that many; `all` by default) and
  `conditions` (`[]` by default: always shown), each a `ConditionGroup` (`match`, the
  same, and `conditions`, one or more, none of them a group) or one condition: a
  `Condition`, a one-row table's, or a condition on a many-row table's rows, each naming
  its `table` and the tests a row must pass, `where`, each a `RowTest` (a `Condition`'s
  `column`, `op`, `values` and `days`, its table the condition's, and `field`, the id of
  another column of that table, the same row's, or `None`): a `RowsCondition` (`table`,
  `rows`, `any` or `every`, and `where`, one or more), a `RowCount` (`table`, `where`,
  `op`, a `CountTest`: `equals`, `not_equals`, `above`, `at_least`, `below` or
  `at_most`, and `count`, a strict whole number, 0 or more) or a `RowTotal` (`table`,
  `total`, a `TotalKind`: `sum`, `min`, `max` or `average`, `column`, `where`, `op`, a
  `CountTest`, and `value`, text). `_condition_kind`, the union's discriminator, tells
  them by their fields: `conditions` a group, `total` a total, `count` a count, `rows` a
  `RowsCondition`, else a `Condition`, so a group among a group's conditions has no kind
  there and is refused. A `Condition` is `table`
  and `column` (ids), `op` (a `ConditionTest`: `ticked`, `not_ticked`, `filled`, `empty`,
  `equals`, `not_equals`, `contains`, `not_contains`, `starts_with`, `ends_with`,
  `one_of`, `not_one_of`, `above`, `at_least`, `below` or `at_most`), `values` (text,
  strictly, `[]` by default), `field` (a `FieldRef`, another field tested against in
  place of values, or `None` by default) and `days` (a strict whole number from
  `-DAYS_MAX` to `DAYS_MAX`, 0 by default, added to another Date field's day). The shape is all the reader
  holds a condition to: whether its column, test and values fit is `condition_fits`'s
  question, asked where conditions are tested. Every model forbids unknown fields, and
  `model_dump(mode="json")` writes every field, defaults included.
- **`Visibility`** (`src/haute/_workbench_visibility.py`) and **`SheetVisibility`**
  (`frontend/src/utils/sheetVisibility.ts`): `pages`, `sections` and `widgets`, the ids of
  the sheets, sections and components that show (a section only on a sheet that shows, a
  component only in a section that shows), `fields`, the fields that show, each of a
  component that shows (a component id, a table name and a column name on the server, a
  `fieldKey` in the view), `hidden`, the input columns no component shows, each a table name
  and a column name (`columnKey` in the view): columns other than the index on at least one
  Table or Collection, none of which shows them as a field that shows; and `left_out`
  (`leftOut` in the view), those of them left out of the quote (item 32).
- **`WorkbenchTable`** and **`WorkbenchColumn`** (`src/haute/_workbench_tables.py`): the
  pydantic models of a workbench node's tables, unknown fields refused: a table is `name`
  (its schema table's), `side` (`input` or `output`), `port` (`<name>_<side>`, which an
  after-validator holds), `rows` (`one` or `many`), `columns`, `key` (on every side of a
  many-row table, the name of its index, an `int` or `str` column `columns` holds after
  the identity; None on one row, the after-validator holding both), `null_key` (on the
  input side of a many-row table, the value the null quote's row holds in the index,
  typed as it: the first value of an index of values, else 1, `"1"` for Text; else None),
  `index_kind` (on the output side of a many-row table of outputs alone, how its index gets
  its values, an `IndexKind`; None on every other side, whose rows the quote's input rows
  key) and `index_values` (with `index_kind` `values`, the index's values in their order,
  typed as it; else empty, the after-validator holding it), all serialised with the
  tables, so a node's given config,
  the tables route and a shipped bundle carry them, a column `name` and
  `type` (`int`, `float`, `str`, `bool` or `date`); `one_row`, `frame_schema` (the
  columns' dtypes, `COLUMN_DTYPES`, held
  equal to the Quote Input's) and `quote_dtype` (a `pl.Struct` of them, in a `pl.List` for a
  many-row table) read off a table. `parse_workbench_tables(value, owner=...)` reads a
  config's list strictly and `check_tables` holds every port to `is_frame_label`, unique
  across the tables given whatever its case, each name once among them, and each column
  name once within a table; `port_tables` are the tables with a
  column, `quote_schema` the schema of one quote holding tables with every column (a
  response's), each under its `name`, and `request_schema` that of one request, each table
  under its `name` of the columns
  `request_columns` gives it, the identity of a table that `carries_identity` left to
  quote_details. `input_tables(form)` is each input table's input side, the identity and
  its inputs, what a request holds, `pipeline_tables(form)` the same with
  transaction_details without the columns that hold what an entry charges, what a Workbench
  Input reads, and `output_tables(form)` each output table's output side, the identity,
  the index of a many-row input table under its name and in its type, and its outputs, a
  table of outputs alone's index among them, each in schema order and checked. A column's
  type on either side is the form's, the index's included (`int` or `str`). **`WorkbenchTables`**:
  `tables`, `sample` and `response_tables`, as `GET /api/workbench/tables` serves them; the
  generated contract types the tables as `WorkbenchTable`, which `frontend/src/api/types.ts`
  re-exports.
- **`WorkbenchStatusResponse`** (`src/haute/schemas.py`): `enabled` and `form` (the path as
  `haute.toml` names it while enabled, else `null`). **`WorkbenchTablesResponse`**: `tables`
  and `response_tables` (`[]` for none) and `sample` (an object, `{}` for none).
  **`WorkbenchPriceRequest`**: `graph`, `form` and `source`. **`WorkbenchPriceResponse`**:
  `sample`, what its sheets send, whose rows are theirs, `priced`, the request it was priced by,
  which of an MTA or a cancellation is all it holds of its policy with that under
  `haute_previous`, `cells`, what was priced as a change of it opens with it, `tables`, none for a
  cancellation, `rows_held`, what the index holds of each row of each many-row table with inputs and
  outputs, by the table's name, `charge` (an `EntryCharge`) and `error`, why the pipeline could not
  price it, the rest then empty.
- **Store state** (`frontend/src/stores/useWorkbenchStore.ts`): `enabled` (false until a
  status says otherwise), `formPath`, `activeView` (an `EditorView`: `"pipeline"` or
  `"workbench"`), `tables` (`WorkbenchTables | null`: `tables`, `sample`,
  `responseTables` and `fetch`, the fetch's number), and `sampleHeld` and `sampleRead`, the
  sample the view holds and the one the pipeline editor's reads last took, each as
  `canonicalJson` and null until the first sample is noted.
- **`Release`** (`src/haute/_workbench_app.py`): `id`, `form_revision`, `pipeline_name`,
  `haute_version`, `created_at`, `host`, `edit_role` and `environments` (each declared
  environment by name: its `provider`, its `auth` when it has one and the names of its sign-in's
  variables), as `release.json` holds them. **`StoreLocation`**
  (`src/haute/_quote_store/_environment.py`): `environment`, `url`, the database's, and
  `sql_schema`, which its `repr` leaves out, `sign_in`, `None` for a file, and `named_by`,
  what places it and signs it in, as a database not reached is said. **`SignIn`**
  (`src/haute/_quote_store/_providers.py`, frozen): `auth`, `username`, `client_id`,
  `tenant_id` and `secret`, which its `repr` leaves out. **`Provider`** (frozen): `name`,
  `dialect`, `driver`, `name_limit`, `limit_in_bytes`, `token_scope` and `packages`. **`WorkbenchAppReleaseResponse`** (`src/haute/schemas.py`): the
  release without its environments, with `principal`, who
  the host signed in, `quotes`, the app's quote store as its gate checks it
  (**`WorkbenchAppQuoteStore`**: `open`, and while closed the refusal's `error_code`,
  `message` and `differences`, each null or empty while open) and `can_edit`, whether
  the principal may change quotes.
  **`WorkbenchAppFormResponse`**: `form` and `revision`.
  **`WorkbenchAppPriceRequest`**: `form_revision`, `release` and `values` (each input
  table's rows by name, as Preview's quote holds them), and for a change `entry` (a
  `WorkbenchAppQuoteEntry`, the `reference` and `option` of a quote the app keeps) or
  `previous` (a `WorkbenchAppPreviousVersion`, the version it changes as `PreviousVersion`
  holds one, for a test quote, which it does not), never both. **`WorkbenchAppHeldQuote`**: all an app's
  database holds of a quote: `provider` (the engine it is on: `sqlite`, `sqlserver` or `postgresql`),
  `tables` (each it was read from as the database has it, a `WorkbenchCatalogueTable`), `unread` (by its
  name as it was asked for, why the rows of a table are not given), `rows` (by table, every row of the
  quote, each value under its column, a whole number past 2^53 its digits and a day its ISO text; a value
  that is neither a text, a number, true or false nor null refused, 422) and `previous` (null for one
  that changes no policy, else the version it changes as a `ChangedVersion`, each `inputs` of it all its
  rows). Production's app gives one to the app of a release a later Haute can have built, so a change of
  this shape has still to read what an earlier Haute's gives. **`WorkbenchAppHeldPriceRequest`**:
  `form_revision`, `release` and `held`, one of those. **`WorkbenchAppPriceResponse`**: `tables` (each output
  table's rows by name, none for a cancellation), `request` (what its sheets send), `rows_held`
  (the rows priced, as Preview's price says them) and `charge` (an `EntryCharge`, what the quote
  charges).
  **`WorkbenchAppQuote`**: an `AppQuote` with its `label`, its times as ISO 8601
  text, its source as `source_reference`, `source_option`, `source_label` and `relation`, and what
  its term was renewed from as `renewed_from_reference` and `renewed_from_option`, without `start`.
  **`WorkbenchAppPoliciesResponse`**: `policies` (each a `WorkbenchAppPolicyRow`, a `PolicyRow`
  with its dates as ISO text), `next_cursor` and `counts`. **`WorkbenchAppPolicyResponse`**: that
  row with `entries` (each a `WorkbenchAppPolicyQuote`, a `WorkbenchAppQuote` with its `kind`,
  `failing` and `steps`, each a **`WorkbenchAppPolicyStep`**: an `EntryStep` with its premiums as
  `full_term_premium` and `premium_charged`, and what the latter differs by as
  `charged_difference`), `leads` and `renewed_to`. **`WorkbenchAppPolicyArchive`**: the `version` the
  reference's row was listed with. **`WorkbenchAppPolicyEntries`**: `entries`, each a
  **`WorkbenchAppEntryVersion`** of `option` and `version`, what archiving a reference whole
  archived, which its restore is sent. **`WorkbenchAppQuotesResponse`**: `quotes` and
  `next_cursor`, read by the impact report alone.
  **`WorkbenchAppQuoteResponse`**: `quote`, `values`, `tables` (null unpriced), `request`
  (the request its values price as), `rows_held` (the rows it holds, as a price of it says them, and
  each kept for what the store holds of it outside the form, which none prices),
  `charge` (what it charges, null for one saved by a Haute that kept none), `dropped` (each row it
  holds of a value its index no longer allows, which stops a change of it), `unshown` (each its sheets
  show nothing of, which stops none: the page warns that a save leaves it out) and `moved` (a
  save's prices, made again on
  the server, not the ones the page showed). **`WorkbenchAppQuoteCreateRequest`**:
  `operation`, `form_revision`, `release`, `values`, `source` (`WorkbenchAppQuoteSource`:
  `reference`, `option`, `relation`, for an MTA and a cancellation and no other the
  `content_version` its window was filled from, and for a renewal and no other whether it
  `continues` its source's reference) and `reference` (the reference keyed in the
  window, which every creation names but those under their source's). **`WorkbenchAppQuoteSaveRequest`**:
  `operation`, `form_revision`, `release`, `version`, `values`, `shown` (the prices the
  page showed, null to save unpriced) and `shown_charge` (what it showed the quote charges). A change's body is its `version` and what it changes
  (`WorkbenchAppQuoteAssign`'s `assignee`, `WorkbenchAppQuoteReopen`'s `reason`); a note's is
  its `note` alone. **`WorkbenchAppQuoteChangeResponse`**: `quote`.
  **`WorkbenchAppQuoteAmending`**: a `WorkbenchAppQuoteResponse` whose many-row tables' rows
  each name the stored row they are (`$row`), and `leaves`, the label of each change at quote
  that amending it leaves out of date. **`WorkbenchAppQuoteAmendRequest`**: a save's
  `operation`, `form_revision`, `release`, `version` and `values`, with, once it was asked about,
  `answer`, a **`WorkbenchAppAmendmentAnswer`**: `asked` (the `confirm` of what it answers), `way` and
  `reason`.
  **`WorkbenchAppQuoteAmendResponse`**: `opened`, the quote amended, or `check`, a
  **`WorkbenchAppAmendmentCheck`**: `charges` (the premium and the fee it moves, each a
  `WorkbenchAppQuoteChanged`), `fails`, `problem`, `ways` (`change`, `keep` or both, the first the one
  the page offers first) and `confirm`.
  **`WorkbenchAppQuoteChanged`**: `table`, `row` (its index as it was before, null in a one-row
  table) and either `column`, `before` and `after`, or `added` or `removed`, all the row held.
  **`WorkbenchAppQuoteActivityResponse`**: `entries` (`WorkbenchAppQuoteActivityEntry`, an
  `ActivityEntry` with its time as text, its `changes` and `kept` as `WorkbenchAppQuoteChanged`s and
  its `charge` as a **`WorkbenchAppSavedCharge`**: `total`,
  `premium_override` and `reason`), `source` and `derived` (`WorkbenchAppRelatedQuote`:
  `reference`, `option`, `label`, `relation`). A refusal's `detail` is `message` and
  `error_code`, with `quote` for a stale one, `failing` for a quote not ready, `landed_at`,
  `changed_by` and `changed_at` for a write superseded, `reference`, `option` and `label`
  for a reference taken, and `cells` (`table`, `row`, `column`) for values not of their
  types.
- **`FormDocument`** (`src/haute/_workbench_form.py`): `spec`, `revision` (the folder's,
  `folder_revision`) and `repairs` (each growth reading the folder made, said, `()` for
  none). **`WorkbenchFormFile`** (`src/haute/schemas.py`): `form` (a `FormSpec`) and
  `revision` (the folder's revision, required). **`WorkbenchStoreSqlRequest`**: `form`
  and `start` (`branch` or `none`). **`WorkbenchStoreSqlResponse`**: `branch`, the
  default branch whose form the SQL starts from, null when it starts from none, and
  `environments`, each a **`WorkbenchStoreSqlEnvironment`**: `name`, `provider` and
  `sql`. **`WorkbenchFormResponse`**: the file
  with `repairs` (`[]` for none). **`WorkbenchFormSaveRequest`**: `form` and
  `base_revision` (the revision the form was read at, required: a folder is read before
  it is saved).
  **`WorkbenchFormSaveResponse`**: the file as written with the save's capture, the
  `SaveCapture` fields (`warnings`, `git_sha`, `identity_required`, `uncaptured`) every
  write answers.
- **Form store state** (`frontend/src/stores/useWorkbenchFormStore.ts`): `form`, `revision`,
  `status` (`idle`, `loading`, `ready` or `failed`), `loadError`, `savedForm` (the form as
  read or last saved, serialised), `dirty`, `undoStack`, `redoStack`, `stale` and
  `saving`.
- **`SampleValue`** and **`SampleRow`** (`frontend/src/utils/workbenchForm.ts`): text or a
  tick, and a row of them keyed by column name. **`Pricer`** and
  **`SamplePrice`** (`frontend/src/stores/useWorkbenchPricingStore.ts`): a function of a
  `FormSpec` to a `PricedQuote` (`frontend/src/api/workbench.ts`), which holds `sample`, the values
  its sheets sent as the server typed them, `tables`, `rows_held` and `charge`, and in Preview what
  was `priced` and that in `cells`; and a `PricedQuote` with its `basis`. **`RowsByTable`** and
  **`PricedRows`** (`frontend/src/utils/sheetValues.ts`): rows by table name, and a priced
  table's rows. **`SheetValues`** (`frontend/src/workbench/useSheetValues.ts`): `rows`,
  `setCell`, `setRows`, `price`, `basis`, `problems`, a message by cell key, `visibility`,
  `quoted`, `locked` and `appSet`.
  **Preview store state** (`frontend/src/stores/useWorkbenchPreviewStore.ts`), the
  underwriter app's quote: `quote`, `price`, `error`, `pricing`, `readOnly` and `ownPricer`.
  **`Amending`** (`frontend/src/app/amending.ts`): `leaves` and `agreed`, the price the quote has.
  **`AmendmentWrite`**: `reference`, `option` and `body`. **`AmendmentDraft`**: `values`,
  `contents` (the `content_version` they were typed over), `opened`, `told`,
  `places`, `keptAt` and `pending`, the write sent and not answered.
- **`SchemaProblem`** (`frontend/src/utils/workbenchForm.ts`): `tableId` and `message`.
  **`WidgetProblem`**: `widgetId` and `message`. **`PageProblem`**: `pageId` and
  `message`. **`SectionProblem`**: `sectionId` and `message`. **`WidgetPatch`**: a partial `Rect` with
  `title`, `fields`, `show_when`, a Table's `rows` and `TableOptions` (`row_numbers`, `density`,
  `gridlines`, `striped`, `fixed_rows`, `header`, `frame`, `transposed`, `groups`, `font_size`,
  `header_font_size`, `header_bold`, `header_wrap`, `header_orientation`, `header_color`,
  `header_font_color`, `header_align`, `grid_color`, `grid_weight`, `grid_style`, `frame_color`,
  `frame_weight`, `column_looks`), a Collection's `columns` and `CollectionOptions` (the
  look it shares with a Table, `labels`, `label_width`, `box_style`,
  `box_weight`, `box_color`, `box_align`, `box_width` and `spacers`), a Chart's `ChartOptions`
  (`category`, `chart_type`, `orientation`, `stacked`, `legend`, `data_labels`), or a
  Heading's `text`, `description` and `HeadingOptions` (`size`, `align`). **`FieldsWidget`**: a component that
  shows schema columns, any but a Heading, as `showsFields` narrows one.
  **`ShownField`**: `key` and `found`, the field's table and column or null.
  **`ChartSeries`** and **`ChartData`** (`frontend/src/utils/sheetChart.ts`): a series'
  `key`, `name`, `values` (a number, or null for a gap) and `labels` (each value as its
  column shows it, or null); a Chart's `rows` (`one` or `many`), `categories`, `series`,
  `axis` (the column whose format the value axis takes, or null) and `stale`.
- **`Rect`** and **`Handle`** (`frontend/src/utils/sheetGeometry.ts`): `x`, `y`, `w`, `h` in
  unzoomed pixels; one of the eight handles, `n`, `s`, `e`, `w` and their corners.
  **`Stacked`**: a section with its `top` on the sheet, the sum of the heights above it.
  **`Drop`** (`frontend/src/workbench/sheetInteractions.ts`): where a component dragged in
  lands, `sectionId`, `rect` (in the section) and `at` (the same on the sheet).
- **View store state** (`frontend/src/stores/useWorkbenchViewStore.ts`): `schemaOpen`, `pageId`,
  `selectedId`, `sheetSelected`, `sectionId` (the selected section, its panel open),
  `zoom`, `creating` (`type`, `clientX`, `clientY`, or null), `movingSection` (a section
  whose header is dragged, `id` and `to`, the place it would move to, or null),
  `panelWidth`, `schemaWidth`, `copied` (a `Copied`: the component Ctrl/Cmd+C copied,
  `widget`, as it was, and `sectionId`, the section it was in, or null), `sheet`, `viewport`
  and `schemaPane`. **`WIDGET_KINDS`** (`frontend/src/workbench/widgetKinds.ts`): per
  kind, `label`, `icon`, `color`, `hint`, `size` and `min`.
- **`REQUEST_INPUT_NODE_TYPES`** (`src/haute/_node_specs.py`, derived from each `NodeSpec`'s
  `request_input`): the frozenset of `NodeType.API_INPUT` and `NodeType.WORKBENCH_INPUT`;
  `REQUEST_INPUT_KINDS` (`src/haute/_node_specs.py`) holds their values and `REQUEST_INPUT_TYPES`
  (`frontend/src/utils/nodeTypes.ts`) is the editor's twin.
  **`WorkbenchInputConfig`**: `tables` and `sample`, which it is given.
- **`SINGLETON_NODE_GROUPS`** (`src/haute/_node_specs.py`, derived from each `NodeSpec`'s
  `singleton_group`; `src/haute/_graph_shape.py` checks it): `(REQUEST_INPUT_NODE_TYPES, "Quote
  Input or Workbench Input")` and `(RESPONSE_NODE_TYPES, "Quote Response or Workbench Output")`.
- **`RESPONSE_NODE_TYPES`** (`src/haute/_node_specs.py`, from `response`): the frozenset of `NodeType.OUTPUT` and
  `NodeType.WORKBENCH_OUTPUT`; `RESPONSE_TYPES` (`frontend/src/utils/nodeTypes.ts`) is the
  editor's twin. **`WorkbenchOutputConfig`**: `tables`, the response's tables in the
  Workbench Input's shape.
- **A Workbench Output's tables** (`src/haute/_workbench_output.py`): `WorkbenchTable`s read
  by `parse_workbench_tables`, output sides, the ports those with a column. A column's declared type
  admits a frame's column of that dtype or `pl.Null`, and also any integer dtype for `int`,
  any integer, float or decimal dtype for `float`, and `pl.Categorical` or `pl.Enum` for
  `str`; the column is cast to the declared dtype (`COLUMN_DTYPES`).
- **`assemble_workbench_output_from_config(*dfs, config, base_dir=None, ports=None)`**
  (`src/haute/_node_apply.py`): `dfs` are the incoming frames in edge order and `ports` the
  target port of each, aligned; without `ports` it refuses to run. It returns
  `WorkbenchOutputTables`, a `dict` of lazy frames by port with the tables as `.tables`.
- **`with_outputs(form, rows, document)`** (`src/haute/_quote_store/_rows.py`): the rows
  `input_rows` gives, each input table's given its outputs from the pricing's typed
  document: a one-row table's one row the document's row of it; a many-row table's each
  row those of the document's row holding its index's value, matched as typed; every
  output null while the quote is unpriced (no document) or the document gives that row
  none; a value that is not finite null. In transaction_details the fee is an output on a
  new quote and what is typed on any other entry (`unread_on`). A document row whose index value no input row
  holds, or one value on two rows, raises `QuoteValuesError` with nothing written, which
  a pricing `output_misfit` passed never reaches. A table of outputs alone's rows are the
  document's, each holding its index's value as the answer gave it.
- **The index's values** (`src/haute/_workbench_tables.py`): a many-row table's key, after
  the quote's identity, is `table.index` whatever its kind; nothing else keys a row, and
  `table_key` and `preset_column` are gone. `index_values(column)`: an index of values'
  allowed values typed as the index (`_typed`), in their order. `null_index(column)`: the
  null quote's row's value, the first of them for an index of values, else 1, or `"1"` for
  Text. `numbered_value(column, number)`: a numbered index's value for a row's number, the
  number or, for Text, its digits. `index_number(value)`: a numbered index's stored value as the number of a row, from 1, an Integer's or a Text one's digits written with no sign or leading zero, else None. `index_order(column, values)`: the order a quote's rows
  of those index values open in (`_quote_store/_rows.py`), numbered by number (a Text
  one's value read as a number only when written as Haute writes one, digits with no sign
  or leading zero, so `"01"` is no number), typed by value (an Integer's number, Text's
  code points),
  of values by each value's place in `index_values`, a value no longer among them after
  the rest in its stored order. **`key_collisions(table)`**: an index of values' allowed
  values that read as one number in its type (`1` and `01` in an Integer index, through
  `_typed`; a Text index's values are distinct as the params reader gives them), each
  group in the values' order, which deploy's form check, and so `haute app build`,
  refuses as it refuses `identity_clashes` ("<table>.<column>'s allowed values 1 and 01
  are one Integer, so they cannot key its rows: correct the params file"), and the schema
  editor names as a problem (`keyCollisions`, its twin). **`typed_index_problems(spec,
  values)`**: each typed index of an input table whose rows, as the sheets number them,
  include one holding anything but the index blank there, two holding one value (compared
  as typed), or, a Text index, a value beyond either `index_text_limit` bound, each
  said with the table, the rows and the value ("ce_locations's rows 2 and 5 hold
  location_name "Leeds"; each row's location_name is its own", "ce_locations's row 4
  holds no location_name", "ce_locations's row 3 holds a location_name longer than 255
  characters"); `typedIndexProblems` (`frontend/src/utils/sheetValues.ts`) is its twin,
  by cell, which the sheets mark and which stops a pricing and a save, and the quote book
  refuses a save holding one with `QuoteValuesError`, nothing written.
  **`request_key_problem(table, keys)`**: for a many-row input side, given
  its rows' key values in order, the message when a row holds none (null, empty Text or
  Text containing only whitespace), two hold one, or a
  Text index's value is beyond either `index_text_limit` bound ("ce_equipment's rows 2
  and 5 hold item_number 3; each row's item_number is its own", "ce_equipment's row 4
  holds no item_number", "ce_locations's row 3 holds a location_name longer than 255
  characters"), else None; its two callers raise it as
  `WorkbenchInputError`: `read_quote`, for every request, the sample and a test quote,
  and `_check_seeded_workbench_input`, for the frames `Pipeline.score` is given, each such
  port's key column collected before anything downstream runs. So a request that did not
  come from the sheets, a frame given to score, or a params file whose values collide
  after the build is refused before anything is priced, whatever the answer would hold.
  **`holds_output(value)`**: whether an answer's value is one the store keeps, neither null
  nor a number that is not finite (NaN or an infinity); `holdsOutput` is the view's twin,
  reading the JSON-safe sentinel `to_json_safe` writes for a non-finite number as not
  finite. An answer row of an input table's output side holds an output value when
  `holds_output` holds for one of its outputs, the identity and the key aside. **`output_misfit(table, answer, request)`**: the message of the
  Failure model for a many-row `WorkbenchTable` output side, given its answer's index
  values and, for a table with inputs (`index_kind` None), the index values of the
  request's rows of the table (the input side's frame's index column), or None when it
  fits: the side's port, its table, then "<n> row has no <key>" or "<n> rows have no <key>"
  (null, empty Text and whitespace-only Text count as missing, not as repeated or stray values),
  "<key> <values> is given twice" or "are", then for a table with inputs "<key> <values>
  is on no row priced" or "are", for an index of values "<key> <values> is none of its
  values" or "are", and for a typed Text index "<key> <values> is longer than 255
  characters" or "are", each value cut to forty characters, joined by "; ", each present
  only when it holds, in that order, ended by "."; values in the answer's order, each
  once, as `key_text` writes them (a whole number without a point, another number its
  shortest text, text in double quotes, a Date its ISO text), at most ten, then "and <n>
  more". A numbered index of outputs alone always fits, as the Workbench Output numbers
  it.

## Control flow

1. **Status.** The editor shell calls `useWorkbenchStore.load()` once. `GET /api/workbench`
   reads `read_workbench_config(Path.cwd())` in the thread pool and answers `enabled` and
   `form`. An enabled status is stored; a disabled one changes nothing; a failure shows an
   error toast naming the cause and the store stays as it started.
2. **The tables, served.** `GET /api/workbench/tables` reads the config the same way, answers
   404 while it is disabled, reads the form with `read_form_document` in the thread pool (through `_tables_response`), builds
   `workbench_tables(spec)`, whose `pipeline_tables` and `output_tables` check their names with
   `check_tables`, answering a `WorkbenchTablesError` as the public contract 422 through
   `contract_error_refusal`, and answers `WorkbenchTablesResponse` with the tables,
   the sample (unchecked, without what an entry charges) and the response tables. `input_tables` makes a `WorkbenchTable`
   per input table and `output_tables` one per output table, in schema order: its name, its
   side and port, its rows per quote and its columns, each its name and type, the index
   in its type: the input side the identity and the table's inputs; the output side the
   identity, the index of a many-row input table and the table's outputs, a many-row
   side's `key` its index's name. `sample_quote`
   takes the columns the sample leaves out (`visibility(spec, spec.sample).left_out`,
   item 32) and walks the input tables: for each, the sample's rows (one for a one-row
   table; a many-row table's as `preset_rows` reads them: for an index of values, each
   value taking the first row holding it there (compared in the index's type, so Integer
   `"01"` matches a reopened `"1"`), the rows holding nothing there filling the
   rows left in order, each holding its value, any other row left out, and on a cancellation
   without the row of a value none of its rows holds), each row with
   values typed, the whole quote empty while nothing is typed in it but such values, the value of a column left out never read, but the index, which never is (a
   True/false column left out not set to `False` either), a record left out when nothing is typed
   in it but such values (a typed index's value is typing), a numbered index set to the
   row's number as the rows stand (`numbered_value`), a typed one's value as typed and
   left out when blank, a non-empty string coerced for an `int` or `float` column
   (currency signs, thousands separators and spaces stripped; text that is not a finite number
   kept as typed), a ticked box `True`, an unticked box in a filled `bool` row `False`; a table
   with no records is left out. An MTA is priced, and read by a node on the canvas, not by that but
   by the version it changes with what is typed on it, and a cancellation by its version
   (`sample_request`), which a test quote's file
   holds too; a price answers with what the sheets send beside it, whose rows are theirs.
3. **Fetched.** `useWorkbenchConnections` calls `refreshTables()` when the workbench is
   enabled and whenever `executionGeneration` advances, which it does on every document
   adoption and never on a save's acknowledgement, and records the fetch's number against the
   generation; `useWebSocketSync` calls it too on each `workbench_form_changed` frame and each
   connection, as the form folder may have changed on disk meanwhile. Each fetch has a number,
   and only the newest settles: into `tables`, or into one error toast that leaves `tables`
   as it was. A fetch whose tables, sample or response tables differ by `canonicalJson` from
   the last one's raises the node-data epoch (`useNodeDataStore.bumpEpoch`), so every preview
   and reader of node data asks again, as a config change makes them, the workbench nodes
   being given those tables wherever they run though nothing in the graph holds them; the
   first fetch and one bringing the same leave the epoch as it is.
4. **Held.** A workbench node holds no tables, so no fetch changes one. Its ports are
   `workbenchNodePorts` of the newest fetch: `PipelineNode` subscribes to the store's tables
   for a workbench node alone and draws a Workbench Input's source handles
   (`requestInputSourceHandles`) and a Workbench Output's target port rows from them. While
   the document can change, `useWorkbenchConnections` holds the connections of the graph the
   editor shows to them on each newest fetch, from one made since the document was adopted,
   and on each change of the graph's `edges`: `workbenchDisconnections` finds each
   connection out of a Workbench Input whose `sourceHandle`, or into a Workbench Output
   whose `targetHandle`, is none of its ports, wherever the tables moved, a connection
   through a submodel's boundary left as it is; they are removed through `setEdgesRaw`, no
   undo step, the document marked dirty, and reported per node in one warning toast that
   names the node and says the workbench no longer has the port each read or filled. A
   port is a `WorkbenchTable`'s `port`, `<name>_input` or `<name>_output`, never its name. An
   undo, a redo or a paste that puts one back changes the
   edges and has it removed again at once.
5. **Shown.** While the workbench is enabled, `NodePalette` renders the Workbench Input in the
   Quote Input's place in `PALETTE_TYPES` and the Workbench Output in the Quote Response's,
   each dragged with its plain default config (`node_defaults.json`, `{}`), its ports there
   at once when a fetch has landed. `NodeConfigEditor` renders `WorkbenchInputEditor` and
   `WorkbenchOutputEditor` for them, each reading the store's tables.
6. **One request input.** Save's `_validate_singletons` and `resolve_config`, before
   `prune_for_deploy`, call `validate_singleton_groups` on the flattened pipeline. In the
   editor, `singletonTypesInDocument`, the drop check and the paste check count occupied
   singleton types through `singletonTypesOccupiedBy`, which gives both request inputs for
   either, and a refused drop toasts `singletonLimitMessage`.
7. **Given its tables; frames without a request.** A workbench node's config file holds
   neither `tables` nor `sample`:
   `reject_form_given_keys` (`FORM_GIVEN_KEYS` in
   `src/haute/_config_validation.py`) refuses either where a config file is read
   (`_normalise_loaded_config`, which the parser and a standalone run share), where the parser
   builds a node's config from its decorator (`_build_node_config`), where save checks a
   posted graph's configs (`_validate_declared_config_keys`, before anything is written) and
   where a config file is written (`_prepare_config_for_sidecar`), and recovery drops both as
   retired fields (`_field_hints` in `src/haute/_node_config_recovery.py`). The keys stay
   declared on `WorkbenchInputConfig` and `WorkbenchOutputConfig`, as the config a run builds
   a node from holds them, given by `with_form_tables`: in `flatten_executable_graph`, which
   every route running a browser graph calls, from the working directory's form folder, read
   anew for each request, its sample replaced by the request's `workbench_sample` when it
   carries one (`EditorSampleRequest`, below), or from the form Preview's pricing is posted
   (`src/haute/routes/workbench_price.py`); in
   `flatten_with_form_tables`, the assistant's for a graph it resolves or dry-runs
   (`_PreparedGraph.build`, its tools' schema and profile reads, its data checks, and
   `_brief_flat`, whose brief cache keys the given tables beside the project revision); in
   `handle_run` for `haute run`; and in `resolve_config` for deploy (item 9). Each copies the
   graph, so neither the request's graph nor a parsed one changes, and a graph without a
   workbench node reads no form. The given configs are what the node cache keys and the
   graph fingerprint read, so a change of the form's tables or sample misses every cached
   result of the nodes downstream of them. `_build_api_input` gives a Workbench Input a source
   that calls `resolve_workbench_input_from_config` with its given config and the ports'
   demanded columns; the standalone runner in `src/haute/_standalone_nodes.py` calls it with
   the node's sidecar path, and `_workbench_node_config` reads the sidecar and gives it the
   tables of the form folder of the project holding `base_dir` (`get_project_root`).
   **The live sample** (`EditorSampleRequest` in `src/haute/schemas.py`, its one field
   `workbench_sample: WorkbenchHeldSample | None`, a `HeldSample` whose values, and the inputs of whose version changed (`WorkbenchHeldPreviousVersion`), are bounded as
   the app's are) is a base
   of `PreviewNodeRequest`, `PreviewInputsRequest`, `TraceRequest`, `NodeDataRequest` (so
   `NodeDataRunRequest` and `ExploreRelationshipsRequest`), `CacheNodesRequest`,
   `ExplorePivotRunRequest`, `ExplorePivotMembersRequest`, `BandingStatsRequest`,
   `RatingLevelsRequest` and `OutputAssembleDryRunRequest`; each of their routes passes it to
   `flatten_executable_graph(graph, sample=...)`, which gives it to `with_form_tables`, and
   `project_form_tables` copies the saved form with its values as its `sample` and the
   version it changes as its `previous` before
   `workbench_tables` reads it, so the saved schema, sheets and Shown when rules decide what
   is typed and a table or column the saved schema lacks reads as nothing typed. Every other
   route running a graph (`_prepare_runtime_graph`, `_prepare_data_output_request`, the
   recovery preview) and the assistant's `flatten_with_form_tables` read the folder alone.
   The browser keeps the sample in `frontend/src/api/workbenchSample.ts`: the form store
   calls `useWorkbenchStore.noteSample` whenever its form's `sample` or `previous` changes,
   which publishes
   it and, while `activeView` is `pipeline`, raises the node-data epoch for a sample unlike
   the one last read (`canonicalJson`); `showView("pipeline")` does the same, so the hidden
   pipeline editor runs nothing while the workbench shows. The structural version does not
   move for it.
   `Pipeline.score` seeds a Workbench Input with the frames it is given, but first holds it
   to its form (`_check_seeded_workbench_input`): `seeded_workbench_input_tables` reads its
   sidecar and the form's tables (`workbench_input_tables_from_config`, the sample unread;
   `workbench_input_ports_from_config` their ports), a connection's `source_port` none of
   their ports names raises `ExecutionError`, and each given frame of a many-row input side
   has its index held to `request_key_problem` through
   `check_request_keys`, a problem raising `WorkbenchInputError` before anything downstream
   runs. A frame already in memory, as every table `read_quote` has just built is, gives
   its index as it stands; only a lazy frame's index is collected.
   `workbench_table_frames` reads the ports
   with `workbench_input_tables` (`parse_workbench_tables`, then `port_tables`; no table, or
   none with a column, raises `WorkbenchInputError` saying what to add). With no sample
   (absent, `None` or `{}`) each port is a one-row `LazyFrame` of its `frame_schema` and null
   values, but a many-row input side's index, which `null_quote` fills with the
   table's `null_key`. With one, it reads the sample whole before
   it projects, through `read_quote`, each port's frame from the sample's table of its
   `name`: the
   sample must be a `dict`; each one-row table's part a `dict` or `None` (its one row, of
   nulls when `None`), each many-row table's a `list` or `None` (its rows, none when `None`)
   whose entries are `dict`s; each declared column's value is read by `_value` as its type
   holds it (`str`: a `str`; `bool`: a `bool`; `int`: an `int` that is not a `bool`; `float`:
   an `int` or finite `float` that is not a `bool`, as a `float`; `date`: a `YYYY-MM-DD`
   string `date.fromisoformat` accepts), `None` staying null, and a frame is built per table
   with `pl.DataFrame(columns, schema=frame_schema)`. A refusal names the spot
   (`policy.limit is 'lots', not 'int'`, `items[1] is a value, not a row`, `the sample is a
   list, not an object`), and `workbench_table_frames` raises it as `WorkbenchInputError`
   "The workbench's sample does not fit this Workbench Input's tables: <reason>. Correct it
   in the workbench and save it.", a public contract error, so a preview in its worker
   answers 422 with it. Each port is then its frame cut to the demanded columns
   (`_demanded`: every port whole without a demand; an unknown port or column a
   `ValueError`; an empty demand kept by one carrier column), the null quote's one-row frames
   while there is no sample. `snapshot_backed_inputs`
   leaves the node out, since it has no structured path; `own_facts` in
   `src/haute/_seed_plans.py` reports it cheap and slice-transparent, and the bounded-admission
   check admits it without a read; `api_input_port_metadata` in `src/haute/_ram_estimate.py`
   reads `workbench_table_labels` first, answering no metadata when the tables fail or lack
   the port, then sizes the port from its frame through `_detailed_dataframe_metadata`,
   letting a sample's misfit through. The sample is read whole whichever port is asked
   for, so one estimate reads it once for a node (`_EstimateGraphIndex.workbench_frames`)
   and sizes every port from that read.
8. **Its table points.** In `src/haute/_data_points.py` a Workbench Input's table point keeps
   the `api_input_table` kind but `_resolve_workbench_table` resolves it current at once from
   `workbench_table_labels`, never the sample, versioned by its tables, its sample and its
   lineage, with no input identity, so `src/haute/routes/_node_data_service.py` reports it as
   reading directly. Leasing it runs `workbench_table_frames` for the port and projects the
   demand; running it answers "A Workbench Input's tables are read directly; there is nothing
   to cache."; `clearDelegatedData` in `frontend/src/hooks/useNodeDataCache.ts` clears nothing
   for a point that reads directly. For the cache report, `api_input_table_labels` takes the
   labels from `workbench_table_labels` and `api_input_table_digests` gives none, so
   `points_for_graph` reports the tables together as one row that reads directly.
9. **Deploy.** `resolve_config` gives the flattened pipeline's workbench nodes their tables
   once, after `validate_singleton_groups`: from the form `haute app build` read for the
   release it ships, else from the project's folder (`read_project_form`, a disabled
   workbench, a folder that does not exist or a file that cannot be read raised as the reader
   words it), keeping the form on `ResolvedDeploy` as its `workbench_form`, and raises `DeployError`
   naming each connection `connection_errors` finds before anything is pruned or run;
   `_workbench_form_errors` holds that form to the sheets. `shipped_graph` carries the given
   tables in the bundle and leaves every sample out, so a deployed pipeline and a release
   never read a folder. Deploy reads a Workbench Input's tables, never its sample. For a Workbench
   Input, `infer_input_schema` in `src/haute/deploy/_schema.py` returns `request_schema` of its
   ports as dtype strings, through `_workbench_tables` (a `WorkbenchTablesError` becoming a
   `ValueError` naming the node), and `_read_sample_row`, which execution-policy planning and
   the output-schema dry run share, returns `null_quote` of them, one quote with nothing
   filled in (each one-row table an object of nulls, each many-row table a list of one row of
   nulls) under the stand-in identity, typed by that schema. When the dry run falls back to the hard-capped batch worker,
   `_capped_worker_output_schema` sends the sample's records to `prepare_batch_scoring`, and
   the worker hands them to the Workbench Input as a `QuoteRequest`, as it hands a served
   request's, so the input types the quote of nulls itself. `_score_graph_lazy`
   reads the request once, at planning, through `workbench_request_frames`: the records of
   a `QuoteRequest` (`src/haute/deploy/_scorer.py`), which `/quote`, the batch worker and
   `score_test_quotes` hand over as the quotes were sent, and MLflow's `predict` as the
   quotes its `inputs` carried (`src/haute/deploy/_model_code.py`), or `to_dicts()` of a
   frame, refused unless exactly one, read
   through `read_quote` into a frame per port, which the memory estimate takes as the
   per-port frames of `runtime_source_frames_by_node` so each consumer is sized from its
   table, a refusal
   raised as "The request does not fit this Workbench Input's tables: <reason>."; the walk
   hands each edge its port's frame by its handle, as it does a multi-frame source's.
   `score_test_quotes` in `src/haute/deploy/_validators.py` therefore scores a Workbench
   Input's test-quote cases one request each and checks each against its own request's one
   row, reported by its row in the file (`_validate_expected_outputs_per_case`; a case
   answered with other than one row fails on its own), where a Quote Input's cases are one
   request.
   Recovery and the document's identities take a request input's source handles from
   `recoverable_request_input_source_handles` in `src/haute/_editor_identities.py`, which
   names none for a Workbench Input: it holds no tables, and each document edge carries its
   input name, its handle, from `edge_input_name`, as the editor derives it.
10. **Connected.** `PipelineNode` renders a Workbench Output's body as `FramePortRows` with
    `direction="target"`, one row per port of the fetched response tables
    (`workbenchNodePorts`), each a target
    `Handle` whose id is the table's `port`, or "No tables" with none; it has no default input
    and no source handle, and the ports join the signature that re-measures the node's
    handles.
    `validatePipelineConnection` refuses a connection into a Workbench Output whose target
    handle is none of its tables ("Connect to one of <node>'s tables"), one to a table that
    already has a connection ("<table> is already filled by <node>"), and one from a node that
    already fills another of its tables ("<source> already fills <table>; a node fills one
    table"), before the shared input-name check. `onConnect` keeps the handle as the edge's
    `targetHandle`, and save and codegen write it as `target_port`.
11. **Run.** `_build_workbench_output` builds a function of the incoming frames that calls
    `assemble_workbench_output_from_config` with the config and `ports=ctx.target_handles`. It
    is registered opaque, so projection asks its parents for their whole frames: a column a
    frame lacks reaches the node, to be filled with nulls, rather than failing a projection
    contract upstream. With nothing connected it reports itself a source, so the walk calls it
    with no frames and it fills every table as one nothing is connected to. The standalone runner calls it with the node's sidecar and `target_ports`:
    `Pipeline._execute_transform` passes the target port of each incoming `pipeline.connect`,
    through `Node._invoke` and `run_configured_node`. The function pairs each frame with its
    port, raising when a port is missing, is none of the tables' ports or repeats one, reads
    `workbench_output_tables`, and calls `fill_workbench_tables`. A table nothing is connected
    to is a `pl.LazyFrame` of its columns' dtypes holding one row of nulls when it is one-row
    and no rows when it is many-row. Otherwise, against its frame's `collect_schema()`, each
    column is the frame's column of its name cast to its declared dtype when the frame has it
    and `column_fits` its dtype, and a typed null literal otherwise; the table is the frame
    selected to those columns in order, so a literal takes the frame's length. A numbered
    index of outputs alone (`key` while `index_kind` is `numbered`) is `pl.int_range(1,
    pl.len() + 1, dtype=pl.Int64)` over the frame's rows, cast to the index's dtype
    (`String` for Text), lazily, whatever the frame holds under its name or without one,
    and `frame_columns` leaves it out with the identity, so neither its panel nor a trace
    looks for it in the frame; a typed index or an index of values of outputs alone is the
    frame's column, filled and traced as any column is, and checked when answered. A connected
    one-row table is wrapped in `limited_python_scan` of a producer that collects it through
    `execution_collect` and raises unless it has exactly one row. Nothing is collected while
    the tables are built, so a schema-only walk reads them as it reads any frame.
12. **Its tables, previewed.** The walk keeps the result as a multi-frame bundle, as it keeps
    a Workbench Input's, so the preview of a Workbench Output with several tables shows the
    table named by the request's `port_label`, its `frame_columns` listing every table for the
    preview's table picker, and one with a single table shows that table.
    `previewPortLabel` in `frontend/src/hooks/usePipelineAPI.ts` asks for the first of
    the fetched response tables' ports (`workbenchNodePorts`). `is_node_output` in `src/haute/_seed_plans.py` never makes a
    Workbench Output a node-output snapshot point, as it never makes a request input one: a
    bundle is not one frame, so a preview with shared snapshots never captures it, though two
    inputs make it a join point. The executor renders only a Quote Response's preview with
    `render_output_document`. `execute_trace` in `src/haute/trace.py` traces a cell of a
    Workbench Output's table from the node connected to that table
    (`_workbench_output_trace_target`): the trace request's `port_label` names the table (a
    Workbench Output with one table needs none), and the target becomes the source of the edge
    whose `targetHandle` is that table, at the same row, its frame the one that edge's
    `sourceHandle` names when the source emits several (a Workbench Input fed straight to a
    table). The column and the clicked row's values keep their names, those of the frame's
    columns that fill them. A column filled with nulls has no value to trace and fails: at once
    when nothing is connected to its table, and once the traced frame is built when it lacks
    the column of that name or holds it with a dtype `column_fits` refuses
    (`_execute_trace_core`'s `table_fill`, a `_TableFill` of the declared types of the
    columns the frame fills, `frame_columns`, and the refusal), as does the quote's reference
    or option of a table leading with them, which the response gives whatever the frame
    holds, and the clicked values of columns the frame does not fill, nulls in the table,
    are left out of matching its row. The listed seeds
    are cut to that node's lineage, since the preview listed every table's. Without a table
    to name, it refuses the bundle as it refuses any multi-frame target. Each refusal starts
    "Target node" and names the Workbench Output, and the trace route answers it with 400.
13. **The response node.** `Pipeline._resolve_output_node` returns the one node whose
    `_node_type` is in `RESPONSE_NODE_TYPES`, raising `ExecutionError` naming them when there
    are several; `find_output_node` picks the response node the same way; trace correlation
    carries values through a response node unchanged. Where the pipeline answers a request,
    `as_response` turns the response node's result into the frame it answers with:
    `Pipeline.run` and `Pipeline.score` before collecting, and `_score_graph_lazy` in
    `src/haute/deploy/_scorer.py`, which a deployed pipeline's `/quote`, test quotes, the
    output-schema dry run and batch scoring share, before selecting `output_fields`. For a
    Workbench Output it calls `workbench_response` with the quote's frames by port (the
    Workbench Input's: `_score_graph_lazy`'s `quote_tables`, `Pipeline.run`'s
    source output, the frames `Pipeline.score` was given), reading the identity from them
    through `with_quote_identity`, as the graph walker gives a Workbench Output's tables it
    as it builds them (`src/haute/_graph_walker.py::_Walk._workbench_quote`: the quote of the
    Workbench Input upstream of it, every port, the request the walk was given for that node
    else read from its config by `resolve_workbench_input_from_config`, as its builder reads
    it, never the frames the walk built, which hold only the ports consumed and none above a
    seed), so a preview, `haute run` and a trace answer under the identity a run does: the
    response's schema is `quote_schema`
    of its tables, and a `limited_python_scan` whose producer collects each table through
    `execution_collect` (a one-row table's scan having checked its one row), and, for an
    many-row output side of a table with inputs, the index of the quote's input side of its
    table (none when the frames hold no such port, so every answer key is on no row
    priced), and for one of outputs alone with a typed index or an index of values its
    `index_values`, raises `WorkbenchOutputError` with `output_misfit`'s message when the
    answer does not fit, leaves
    out each such row holding no output value (`holds_output`), takes a
    one-row table's row as an object and a many-row table's rows as a list of objects under
    the table's `name`, and builds the
    one-row response with `pl.DataFrame([document], schema=...)`. The output-schema dry run
    reads the null quote, whose row of a many-row input table holds its key (`null_quote`),
    so a pipeline carrying its key through fits it. A Quote Response's result is
    its document already, so `_quote_response_content` renders either unchanged.
14. **One response node.** `validate_singleton_groups` counts both response node types as one
    group. In the editor, `singletonTypesOccupiedBy` gives both for either, so the palette greys
    out the one it offers and the drop and paste checks refuse a second, with
    `singletonLimitMessage` naming "Quote Response or Workbench Output".
15. **Scaffolding.** `handle_init` answered for workbench pricing writes `haute.toml` through
    `workbench_haute_toml` (the `[workbench]` table, `enabled = true`, with the app's host, its
    hosted environments' Container Apps and the store's environments on one database), and
    writes the folder files of `blank_form(name)` (one sheet, "Sheet 1", Haute's quote_details
    alone, no sample: `form.json`, `schema/quote_details.json` and `sheets/sheet_1.json`,
    and no component) to the pipeline folder's `workbench/`, reporting both in its
    summary, having held every path of the folder to `ordinary_path_problem`
    (`_form_folder_problem`) before writing anything, so a pipeline folder reached
    through a junction refuses the init with exit 1 and nothing written. In a project that
    already has a `haute.toml`, `haute init --workbench` sets it up again as a workbench
    (specs/cli): `haute.toml` afresh, the pipeline folder's files and the tests left as they
    are, a form folder already there kept, and a `connections.toml` already there kept
    unless its `dev`, `staging` or `prod` connection is on another database than
    `--store`, SQLite included, when it is
    written afresh. `_SEED_PATHSPECS` carries `workbench/` and `*/workbench/*`, so
    `set_working_branch`'s unborn-repository seed stages the form with the pipeline's
    files, and the generated deploy workflows need no trigger of the form's own: the
    pipeline folder they watch holds it.
16. **The form, read.** `GET /api/workbench/form` reads the config through `_enabled_config`
    (404 while disabled) and `read_form_document` (the folder module) in the thread pool. A
    read holds the form folder's lock, a `FileLock` of the project's own (a file under
    Haute's temporary folder (`src/haute/_temp_folder.py::haute_temp_root`)'s `form-locks/`, named by the hash of the project root's resolved,
    case-normalised path), which every save holds from its stale check to its last write and every reader
    holds while it reads, in the editor's server, in another server process and in the
    CLI (`haute app build`, deploy) alike, so no reader sees a save half written; the
    server's routes also read under `repository_mutation`, which a branch switch holds. It
    lists the folder (`os.scandir`, recursively, entries' names as the disk spells them),
    refuses a missing folder, reads every file in it, each file's bytes once into memory, and lists the folder again: when the second listing or
    any file's size and modification time differ from the first, a writer that takes no
    lock (git outside Haute, an editor) changed it, and the read starts again, refusing
    after three tries ("<folder> changed while it was being read: try again"). It refuses an
    index of another `version` before reading its shape, naming the version this Haute
    reads; any file the listing holds that neither the index nor a sheet's placements name
    (a sample file for a table the schema does not hold or for a table with no inputs, and a
    component file no sheet places, included); a component placed twice, or two placed
    whose names differ only in case; and any file whose name on disk is not its name in
    lower case. It checks each file against its model, builds the `FormSpec` (the tables in
    the index's order, each sheet's sections in order, each placement's component read
    from its component file and given its name and place, references kept by name, quote_details and the
    identity columns added through `FormSpec`'s validators as before), grows a section or
    sheet too small for a component in it (`_grown_to_hold`, a merge or a hand edit can leave
    one so) and says each growth in `repairs`, and answers the form with the folder's
    revision (`folder_revision`: `content_hash_bytes` of the canonical JSON of each file's
    path from the folder and the content hash of the bytes the read took, sorted by path,
    every file in the folder counted) as `WorkbenchFormResponse`. The form store reads a form
    with repairs as unsaved, without history, a warning toast naming the form and each
    growth ("<form> opened with its layout fixed, unsaved: …"), so the next Save writes
    it. The other readers (the saved tables, the deploy checks, `haute app build`) take the
    grown form as it is read.
17. **The view.** `useWorkbenchStore.showView("workbench")` (the switcher, or a panel's
    "Edit in Workbench") sets `activeView`. `App` reads it as `pipelineActive`: the pipeline
    region (`data-testid="pipeline-view"`) gets `invisible` and `inert`,
    `useKeyboardShortcuts` is given `enabled: false` and registers nothing, the Ctrl/Cmd+Enter
    effect returns early, React Flow's `panActivationKeyCode` becomes null (its
    `deleteKeyCode` is null in every view: the app's handler is the one delete), a store subscription closes the context and connection-drop menus on leaving,
    `WorkbenchToolbar` replaces `Toolbar` and `WorkbenchView` renders over the region, both
    lazily. The view calls `useWorkbenchFormStore.load()`, which fetches the form unless
    `status` has left `idle`, and registers `useWorkbenchShortcuts` with the host's
    `requestSave`.
18. **Edited.** The schema editor calls `change(update)` with a pure operation from
    `utils/workbenchForm.ts`; the store keeps the previous form on `undoStack`
    (`appendHistoryEntry`), clears `redoStack` and recomputes `dirty` against `savedForm`;
    `undo` and `redo` move forms between the stacks. Problems are recomputed from the form
    on each render with the document's reserved labels. The operations hold a table's
    blocks as the server's `_check_keys` holds them, so no edit makes a form the server
    refuses: `addSchemaColumn(form, tableId, block, column, at?)` (the column the editor made, so its name takes the focus) adds to `inputs` or `outputs`;
    `moveSchemaColumn(form, tableId, columnId, block, at)` moves within a block or to the
    other, a column reaching the outputs losing `INPUT_ONLY`'s settings, the index never
    moved by it, with its sample values dropped when it leaves the inputs; every operation that changes a table's rows or blocks
    ends with `withIndexAsNeeded` and then `withIdentityPlaced`, in that order:
    `withIndexAsNeeded` gives every many-row table its index (`createIndexColumn`,
    `table_index`, numbered), keeps an index it has under its name, type and kind, first after the identity in the
    block it belongs to (`outputsAlone`, as the server's `outputs_alone`: the outputs of a
    table holding a priced output, `pricedOutputs`, and no typed input, `typedInputs`; else
    the inputs), moving it between the blocks as the table gains or loses its typed inputs
    or its last priced output (a typed index then the pricing's to fill, or the
    underwriter's again), and takes it from a table of one row, with what shows it;
    `withIdentityPlaced`
    (`frontend/src/utils/quoteIdentity.ts`) then moves the identity to the head of the
    first block as the server's before-validator does, so a table whose last typed input
    moves to its outputs ends with no inputs, the identity and then its index heading its
    outputs and no input side; and a
    table left with no inputs, by a move or a removal, loses its entry in the sample, which
    the save (`folder_files`) refuses for any table but an input table.
19. **Saved.** Save in either toolbar, and Ctrl/Cmd+S in either view, call the host's
    `requestSave` (`App.tsx`): the git readiness gate, then `saveProject`, the project's
    save (item 27), whose form step is the store's `save`. `save` takes its turn after the
    saves and syncs before it and PUTs the form with `revision` as `base_revision`. `_save_form`, under `save_lock` and `repository_mutation` and holding the form folder's lock until its last write, reads `folder_revision` and refuses
    with `StaleDocumentRevisionError` when it is not `base_revision` (a missing folder
    included), and refuses 409 with nothing written a folder holding a file its index
    does not name (`folder_index`, the read's inventory), so it deletes only the
    form's own files. Before taking the lock it renders every file of the form (`folder_files`:
    path from the folder to bytes; it raises `FormFolderNameError`, naming each problem,
    for names the folder cannot hold, answered 422 before anything is written) and
    reads them back (`form_from_files`), answering 422 with nothing written files that
    would not read back as a form, as a reference kept under a name the schema did not
    hold, which another column of its component's has taken since, can leave them; it
    then
    compares each with the bytes the stale check's read took, and checks every path it will write,
    delete or make a folder at with `ordinary_path_problem` (none through a link, a
    junction, a hard link or a reserved name, inside the project or out of it), refusing
    409 with nothing written when one fails. It then stages, through the pipeline save's
    `_stage_artifact_write_bytes` and `_stage_artifact_delete`, a write of each file whose
    bytes differ and a delete of each of the form's files on disk that the new form does
    not have (a table's schema and sample files, a sheet's file, a component's file, a sample
    whose table's rows went), never a file the on-disk index and sheets did not name; file names
    being lower case, a write and a delete never name one file through two spellings. Any
    failure rolls every staged file back (`_rollback_artifacts`) and answers 409 with the
    cause; a file the rollback could not put back is named in the same message by its path
    in the folder (`schema/` and `sample/` hold files of one name), to restore from version
    history, and one another writer changed meanwhile is left as that writer left it and
    logged (`rollback_skipped_external_change`). `_generate_commit_message` names a form file by the folder's part
    and its name, `workbench/schema/perils`, `workbench/sheets/br_coverages`,
    `workbench/components/layers`, `workbench/sample/perils`, `workbench/form`,
    three at most as for any save. `capture_save_in_ledger` (`haute.routes._save_pipeline`, the pipeline save's
    capture, given every written and deleted path relative to the project) commits the
    files on the ledger when the clone has a working branch, and the response answers
    the new revision with the capture's `git_sha`, `warnings`, `identity_required` and
    `uncaptured`. The store adopts the revision, setting `savedForm` and recomputing
    `dirty` (edits made meanwhile stay unsaved), toasts the save, reports the capture
    through `reportSaveCapture` (the commit on the branch indicator, the history nonce, the
    files kept when the capture was skipped or failed, each warning toasted, the identity
    prompt unless dismissed) and
    fetches nothing itself: the project save fetches the tables afresh next (item 27), so
    the Workbench Input's and Workbench Output's ports are the saved form's before the
    pipeline is saved. A 409 whose detail
    starts with `stale_document_revision` sets `stale` and toasts; `reload` reads the form
    again and clears it.
20. **The sheets, shown.** Once the form is read, in either mode, `WorkbenchView` renders `PageTabs` over `SheetCanvas`, which registers its viewport and
    sheet with the view store, measures the viewport, fits the zoom once, gives the
    components the sheet's values (`useNewQuoteValues` while building, in Preview
    `useSampleValues`, or `useQuoteValues` in the underwriter app, through
    `SheetValuesContext`, only the one in use made), and draws `activePage(form, pageId)`'s
    sections while building, stacked by `stackSections` each under its bar, `SectionBar`,
    drawn first in it, each `SheetWidget` with the schema, from which it takes its
    `shownFields`, the first of its `widgetProblems` and `hidden`
    when the values' `visibility` leaves it out (as it does every component of a hidden
    section), or in Preview `previewSections` of `shownPage(form, pageId,
    visibility.pages)`, held by `useHeldWhilePressed` and kept in place by `useKeptPlace`,
    or the note when that is null; either way each section's components in `readingOrder`,
    section by section, each with its `layer`, its place among the page's components
    (`pageWidgets`) from 1, or one more than the page has components while selected, and
    `DropGhost` one above that. While `schemaOpen`, `SchemaPane` lies over the viewport's
    left part and `onSheet` in `sheetInteractions.ts` takes a point inside it for off the
    sheet, so nothing dropped there lands on the sheet under it; `showPage` from a tab
    shows that sheet, in either mode.
21. **A component added.** `startCreate` on a palette item tracks the pointer, publishing
    `creating` on each move: `DragChip` follows it while `dropAt` finds no place, and
    `DropGhost` draws the drop's `at` once it does. Released on the sheet, the item becomes
    `createWidget(type, drop.rect)` added to `drop.sectionId` through `change` with
    `addWidget`, which keeps it inside the section, and selected; released elsewhere, or
    without moving, nothing is added. The palette's Section goes the same way through
    `sectionDropAt`, its ghost the line where it would start: released on the sheet,
    `createSection` of the showing sheet goes in through `splitSection` at the drop's line
    or `addSection` at its place, in one `change`, and is selected.
22. **Moved and resized.** `startTransform` on a frame or a handle selects the component
    and tracks the pointer, a field focused elsewhere left first so what was typed into it
    commits, as its own undo step, before the form is read; each move replaces the
    form through `setFormRaw` with a form made from the form as pressed: for a move,
    `moveRect` of the component's rect on the sheet (its section's top added) by the
    pointer's travel divided by the zoom, then `placeWidget` into the section `sectionAt`
    gives for its top edge among the stacked sections as pressed, its `y` in that section
    snapped and kept inside it (`keptInside`); for a resize, `resizeRect` of the rect in its
    section, through `updateWidget`, which grows the section past its bottom. Either
    changes only the section the component ends in, which moves nothing above it, so the
    component stays under the pointer. The press begins a gesture of the form store's
    (`beginGesture`, with the form as pressed and what stops the tracking); released or
    cancelled, `endGesture` records the form as pressed, so the gesture is one undo step,
    and nothing, redo kept, while the form is as pressed (a click, a drag held at a limit or
    brought back where it began). An undo, a redo or an edit during the drag finishes it
    first, recording it and stopping the tracking, so the undo reverses the drag and the
    release does nothing more. The
    keyboard's nudges go through `moveWidget`, one snapshot per burst, and a nudge that
    moves nothing records nothing. A section's edge, `startSectionResize`, replaces the form
    the same way through `setSectionHeight` of the height as pressed and the pointer's
    travel, a gesture as a move is; its header, `startSectionMove`, publishes
    `movingSection` while it is dragged and calls `change` with `moveSection` once on
    release, a gesture too, so an undo or an edit during the drag ends it and clears the
    line, and the release moves nothing.
23. **Properties.** `PropertiesPanel` finds the selected component in the form and edits it
    through `change` with `updateWidget`, `setTableRows` (a Table's rows), `moveInOrder`,
    `toggleField`, and a Collection's `addSpacer` and `removeSpacer`; the fields offered
    are the schema tables whose `rows` match `rowsShown(widget)`, each usable when its
    `tableGrain` matches the grain of the first field already shown, or for a Chart every
    table, each usable when its `tableGrain` matches `chartGrain(form, widget)`, its columns
    that are not `plottable` disabled, with `ChartSettings` editing its options; a Heading's
    panel is `HeadingSettings`, its text, description, size and alignment through
    `updateWidget`; a Text Box's panel is `TextBoxSettings`, its column one of
    `textBoxColumns(schema)` (each one-row table's `sheetColumns` that `takesText`: a Text
    input but the quote details the app sets) through `setTextBoxField`, which leaves the
    form as it is given the column it holds; every component's Component name changes through `renameWidget`. While `sheetSelected`
    it edits `activePage(form, pageId)` instead, through `renamePage`,
    `setPageShowWhen`, `setPageWidth` and `removePage`, and while `sectionId` names a section of the form, that section,
    through `renameSection`, `setSectionShowWhen`, `setSectionHeight`, `fitSection`,
    `addSection` and `removeSection`. `ShowWhenEditor` hands every change up whole, so each
    is one `change` (item 33).
24. **The sample, typed.** While building, `SheetWidget` holds each component's body
    `inert`, so its cells take no typing and a press lands on the frame, and the values are
    `useNewQuoteValues`', a new quote's. In Preview a `Cell` commits a value through the
    sheet's values' `setCell`, `change` with `withSampleCell(spec, tableId, row, columnId,
    value)`, row 0 for a Collection's one-row tables and the original input row mapped by
    `inputRowLayout` for a grid; a delete
    and `RowMenu`'s entries call `setRows`, `withSampleRows`, with every input table the grid shows,
    so one edit changes them all. While those tables hold no rows, a value typed into one
    calls `setRows` instead, each table made up to the grid's rows (`padRows`) and the value
    set in its own (`withCell`), so the rows the grid starts with stay, as every value typed
    does in a grid showing a table whose index gives its rows, so what is
    written is that table's full preset rows, each holding its value; a delete removes each
    table's mapped source row and leaves a table with no source on that display row alone.
25. **Priced.** The view sets the pricing store's pricer on mount and clears it on unmount,
    and calls `schedule` when `pricingBasis(form)` changes while Preview shows, and when
    Preview shows again, and `cancel` when Preview is left, so nothing waiting or asked
    for meanwhile is priced while building; the basis holds the whole schema, the columns the sample leaves out, the
    sample and the version it changes, so a column renamed or retyped, hidden or not, and a condition, a field or a
    value that changes which columns are left out change it too, and with a version it holds the
    sheets whole. After
    the next task (`schedule`), `priceNow` runs one pricing, or, while the sample has nothing typed
    in the cells the sheets show (`quoteFilled`), sets no price and no error and prices
    nothing, and while a typed index has a problem (`typedIndexProblems`) sets its first
    message as the error and prices nothing: the pricer,
    `priceWorkbenchSample(resolveGraph(), form, activeSource)`, which sends the document
    unchanged with the form to `POST /api/workbench/price`. The server prices the sample and
    works out what it charges through `src/haute/_workbench_change.py`, as the underwriter app
    does a quote: the pipeline run once for a new quote, as one quote in memory, up to four
    times for an MTA, and not at all for a cancellation, and each table's rows held to the
    sample's as `workbench_response` holds a deployed request's. The store keeps the basis with
    the sample as the server typed it, what was priced, that in the cells a change opens with, the
    tables and the charge, or the reason. A request made while one runs sets a
    flag, and the run prices once more when it finishes.
26. **Shown.** `FieldBoxes` reads the values' `price` and shows
    `price.tables[table.name][0][column.name]` for an output column; `FieldGrid` shows, for
    a many-row output column, the row `linedUpOutputs` lines up with each grid row through
    `pricedRows` (the typed rows from `price.sample[input.name]`, the output rows from
    `price.tables[output.name]`; for an output of an input table, that table's own typed
    rows, each answer row taken by its index's value, never by place, but that a row of a numbered
    table the sheets send nothing of takes that of its number; for
    a table of outputs alone, the input table the first shown with its
    `tableGrain`), and a grid of output columns alone a row for each of the first output
    table's answer (`answeredOutputs`, as a Chart of them), its `rows` rows of dashes
    before a price, so it reads as not yet priced or connected; both dimmed when `price.basis` is not the values' `basis`;
    `WorkbenchToolbar` shows `error`. A Chart plots them (item 34).
27. **The project saved, and committed.** `saveProject` (`App.tsx`) is the one save of the
    project: from Save and Ctrl/Cmd+S through `requestSave` and from Commit through
    `requestCommit`, both behind the git readiness gate (the working-branch or divergence
    modal, whose confirmation runs the pending save or commit), and from a move's Save
    first, the Git panel's save before a switch and the identity prompt's retry directly.
    Project saves take turns (`projectSaveTurn`, a `serial` queue, as the form store's
    are): a save asked for while one runs waits for it and then runs the save as it
    is by then (`saveProjectNowRef`). The save, `saveProjectNow`, refuses on the fence,
    read live each time (`refused()`): before the form is saved, after the form's save,
    after the tables fetch and after the pending commits, since each is a wait during
    which a submodel can open, the assistant's turn start or the document change. The
    fence: inside a submodel (the graph store's `focus`), during the assistant's turn
    (`useUIStore.assistantTurn`, "The assistant is working on the pipeline: wait for its
    turn to finish, then save."), and a document whose `can_mutate` or `can_save` is false
    or whose graph is not synchronised (`documentReadOnlyReason`, the pipeline save's own
    refusal). After the first check it captures the files earlier writes left off the
    ledger (`captureUncaptured`, a failure toasted and the project saved all the same).
    Between the checks, while the workbench is enabled, it saves the form
    through the form store's `flush` (the store imported lazily, so a project that never
    showed the view saves nothing) and fetches the tables afresh (`refreshTables`, then
    `awaitTables`; a fetch that failed refuses the project's save with "The pipeline was not
    saved: the workbench's tables could not be read.", and no pipeline is saved); then
    waits for the pending commits (`waitForPendingCommits`, an update still resolving its
    identity landing or failing first, a failure saving nothing), holds the workbench
    nodes' connections to the tables fetched at once (`holdConnections`, which removes one an
    undo put back while the save waited; false, with the same toast and nothing saved, while
    no fetch since the document's adoption has landed) and saves the pipeline through
    `handleSave`. Commit
    (`flushSaveThenMilestone`) opens the milestone modal once that save resolves true.
28. **Synced.** The server's file watcher announces each batch of changes to the files in the
    form folder, a file added or deleted included, once
    (`workbench_form_changed`: an edit by hand, a pull or merge outside Haute, a save from
    another window, or the view's own save), which `useWebSocketSync` counts on the
    workbench store's `formChanges`, with each connection, since a change while
    disconnected went unannounced. The form store subscribes to that count and to
    `executionGeneration` at module load and runs `sync` on each advance, after any save in
    flight: `fetchWorkbenchForm`, then nothing at the same revision (the view's own save),
    the form adopted (history dropped) while it has no unsaved edits, else `stale` set (the
    banner's Reload reads it); a failed read is one error toast and leaves the form as it
    is.
29. **Preview.** Preview in `WorkbenchToolbar` calls `showMode("preview")`:
    `WorkbenchView` renders `PageTabs`, read only, over `SheetCanvas`, which gives the
    components `useSampleValues` (the form's sample, edited through `change`, the pricing
    store's `price`, `pricingBasis`, and `quoteProblems` of the quoted schema and the sample
    once anything is typed) and draws the sections that show, stacked with no gap where a hidden
    one was and no section bars, each `SheetWidget` that shows neither editable
    nor selected, with no ghost; a press on the viewport holds what is drawn until a turn
    after its release (`useHeldWhilePressed`), and a draw that moves the sections scrolls
    the viewport by as much as the section holding the focus, or the first reaching below
    the viewport's top, moved (`useKeptPlace`);
    `WorkbenchPalette` disables its items, `WorkbenchToolbar` its Display, `SchemaPane`
    gives `SchemaEditor` `readOnly` while it is open, and `useWorkbenchShortcuts` leaves
    the editing keys alone, undo and redo applying. Build calls `showMode("build")`;
    either leaves `schemaOpen` as it was.
30. **Priced as typed.** There is no Price and no Clear, and Reset starts the sample
    again as a new quote (`newQuoteSample`), which `quoteEligible` does not price: the
    sample is priced as item 25
    says, whatever its cells hold, `quoteProblems` marking cells and never stopping it,
    and the server leaves out of the quote it makes what hides for them (item 2). In the
    underwriter app, `openRelease` sets the view store's `underwriterApp`, so `SheetCanvas`
    gives the components `useQuoteValues` (the preview store's `quote`, `setCell` and
    `setRows`, its `price`, `valuesBasis` of the schema, the columns the quote leaves out and
    the quote, and `quoteProblems` once anything but the locked columns is typed while
    the quote may change); `setCell` and `setRows` schedule the store's `priceNow`
    on the next task, which prices through the `quotePricer`, and a save first
    `settle`s it.
31. **Switched.** After a branch switch in place (`GitPanel`'s lane menu, `BranchManager`)
    has succeeded, `discardFormEdits` (`hooks/useProjectDirty.ts`) reads the form again
    when it held unsaved edits the user chose to discard, so the destination's form shows;
    a switch that failed keeps them, and a form as saved is left to the adoption's sync.
32. **Shown when.** `visibility(spec, rows)` on the server and `sheetVisibility(spec,
    rows)` in the view decide alike, `rows` the values by table name as the sample holds
    them. Everything starts shown. Each round, a sheet is hidden whose conditions fail, a
    section whose sheet is hidden or whose conditions fail, a component whose section is
    hidden or whose conditions fail, and a field of a Table or a Collection whose component
    is hidden or whose conditions fail (its `column_looks` entry's `show_when`, always without
    one), where a `show_when`'s
    conditions pass when it has none, when `match` is `all` and every one holds, when it
    is `any` and one does, or when it is a number and at least that many do (`_matches`
    on the server, `matches` in the view), a group holding by its own `match` over its own
    conditions in the same way. A condition on the price (`_on_price` on the server,
    `onPrice` in the view: a `Condition` whose column is an output, a rows condition, a
    count or a total whose tests or total name an output, or one on the rows of a table with
    no inputs of its own, a count without tests included; never by the table alone, so a
    count without tests on an input table counts its typed rows) holds in the rounds whenever it fits,
    whatever the price: the view applies it afterwards (`withPrice`), and the server, which
    decides what a quote leaves out, never does. Any other condition holds when it fits (`condition_fits`, or
    `conditionFault` null: its column and the field it tests against neither
    `quote_details`' `validation_passed` nor what an entry charges (`worked_out`, `isWorkedOut`), which the editor
    offers for neither (`conditionInputs`); its table an input table with one row per quote that has its
    column; its test one `testsFor` the column's type gives, True/false `ticked` and
    `not_ticked`, Text `filled`, `empty`, `equals`, `not_equals`, `contains`,
    `not_contains`, `starts_with`, `ends_with`, `one_of` and `not_one_of`, Integer and
    Decimal all but the four on text within text and `above`, `at_least`, `below` and
    `at_most`, Date those but `one_of` and `not_one_of`; as many values as the test takes;
    and each value one the column could hold; or, tested against another field, a test of
    one value, no values typed, a field of the column's type among a one-row table's inputs
    (in a test of a row, of the same table and the same block, other than a numbered index), and
    `days` only for a Date; a rows condition, count or total whose tests and total name
    columns of both blocks never fits),
    its column, and the field it is tested against, are among the fields still shown of a Table
    or a Collection, or the column of a Text Box, still shown (a Chart's fields never count, and a Heading has none: `_entered`
    on the server, `fieldKeys` in the view), and its value passes. The value is the first row's cell, read as `_record`
    reads it: text trimmed of `TYPED_SPACES`, a number through `_typed` (`readTypedNumber`
    in the view, and for an Integer `readTypedWhole`, digits alone exactly however large and any other
    number when it is whole), a tick `True`, anything else for a True/false
    column unticked, and empty while not `filled`. `ticked` passes `True`, `not_ticked`
    anything else; `filled` a filled value and `empty` any other; `equals` a filled value
    equal to the condition's, typed alike (numbers as numbers, text and days as text),
    `one_of` one equal to any of them, and `not_equals` and `not_one_of` anything the first
    two fail, empty included; `contains`, `starts_with` and `ends_with` a filled value
    holding the condition's text, at its start or its end, both stripped and compared
    exactly, and `not_contains` anything `contains` fails, empty included; `above`,
    `at_least`, `below` and `at_most` a filled value of the column's type compared with the
    condition's (numbers as numbers, days as their `YYYY-MM-DD` text). Tested against
    another field, the condition's value is that field's: the first row's cell of its
    one-row table, or, in a test of a row, the same row's cell (`_passes` and `passes`
    take it as `other`), which, unless a value of the column's type, leaves nothing to test
    against, so that `not_equals` and `not_contains` alone pass; a Date then compares day
    numbers (`toordinal` on the server, `dayNumber` in the view), the other day's plus
    `days`, so no day is ever made past the calendar's ends. A condition on a list's rows
    holds when it fits, each column it tests (`listColumns`: its tests of a row's, the
    columns they are tested against included, and a total's), is among those fields (for a count without
    tests, one of its table's columns other than a numbered index, `countedKeys`), and its
    rows pass: of `_typed_rows` (`typedRows` in the view), the table's rows through
    `preset_rows` (`presetRows`), each with a `filled` value in a column other than a
    numbered index (`rowFilled`), so every row an index of values gives, whatever `hidden`
    will hold, those passing every test of its
    `where` (`_passing_rows`); a `RowsCondition` when any of them pass, or, for `every`,
    when all of them do and there is at least one; a `RowCount` when their number passes
    its test against `count`; and a `RowTotal` when the `sum`, `min`, `max` or `average`
    of the numbers its column holds in those rows (`_total`: a cell blank, not a number or
    too large for a float left out, each read as a float, as the view reads it, a whole
    number past 2^53 too, added in order, as the view adds them, rather than by `sum`, which compensates
    floats' errors from Python 3.12, and taken to 15 significant digits; the sum of none 0
    and the others of none empty, failing) passes its test
    against `value`, both read as numbers. Rounds end when one hides nothing; hiding never shows anything, so
    there are at most as many rounds as sheets, sections, components and fields. `hidden` is
    then every input column other than the index that is among the fields of a Table or a
    Collection and among none that shows. `left_out` (`leftOut`) is `hidden` without what the
    entry holds all the same (`_held`, `heldColumns`), and with it every project's own column of
    `transaction_details` hidden. A cancellation holds all of it. On an MTA the rounds are run
    again, each condition that tests a column saying which entry it is (`_which_entry`,
    `whichEntry`), or tests against one, holding once it fits and what it reads shows, and it
    holds what shows there. On a quote past draft they are run again on the same rows with the stage
    a draft's, and it holds what shows there; one at draft, or with no stage, as Preview's sample
    is, holds none.
33. **Conditions edited.** The panel's `ShowWhenEditor` builds each change from the
    `show_when` it was given and hands the whole of it to `updateWidget`,
    `setSectionShowWhen`, `setPageShowWhen` or, for a field, `setColumnLook` through one
    `change`: Add condition appends `newCondition(form)`
    (none without an input table that has a column to test), to the Show when or to a
    group, Add group appends a `ConditionGroup` of one `newCondition(form)` and the match
    the Show when's is not (`all` under a number), a cross removes a condition or a group,
    a group losing its last condition going with it, each match select sets its `match`,
    at least as 2, and the number beside it the number chosen, a column chosen goes
    through `withConditionColumn` (a `Condition`; the
    test kept while `testsFor` the new type includes it, else the type's first; the values
    kept while their number fits the test and each fits the column, else none), a table's
    rows through `withConditionRowsOf`, a list's rows select through `withListKind`, a
    test of a row's column through `withTestColumn`, Add test appending `newRowTest`, a
    cross removing a test of a row, a total's column as chosen, a count's number as the
    whole number typed and a total's as the number typed, a test
    through `withConditionTest` (none for a test without values, the first for one, all
    for one or more, each kept only while it fits the column), and a value is committed
    as the list it makes, a comma-separated text split and its blanks dropped, a number
    column's held back with its fault while a number in it has a thousands separator.
    `removeSchemaColumn` and `removeSchemaTable` drop the conditions testing what they
    remove, in every sheet, section, component and field, groups included
    (`withoutConditions`), a field's look left changing nothing taken away:
    a column its `Condition`s, its tests of a row, a `RowsCondition` left with none going
    too, and the totals of it, a condition or a test of a row tested against it counting
    as testing it; a table every condition on it; and a group left with none
    going too; and `conditionUses` gives the schema
    editor's confirmations what they would drop. `pageProblems`, `sectionProblems` and
    `widgetProblems` report each
    condition's `conditionFault`, a group's included, a value outside its column's `options` (with options),
    a number `match` over more conditions than its `show_when` or group holds, a condition
    on the price on what does not take nothing typed (`takesNothingTyped`), named by its
    output and never applied,
    and `neverShown` (a least fixed point: a sheet, section, component or field can show
    again when its conditions pass counting only those each of whose columns, a condition on
    the price always, or for a count
    without tests one of its table's columns but the index, is a field that can show again
    of a Table or a Collection that can show again, outside it: not on a sheet's or a
    section's own components, not on a component itself, and for a field another field,
    its component's or any other's; its sheet too for a section, its section for a
    component, and its component for a field; any condition not fitting can never
    pass) gives the ones nothing could show again,
    reported unless a condition of theirs already is, as waiting on a column on no Table or
    Collection or only on components, or for a field only on fields, that hide with it.
34. **Charted.** `SheetCanvas` gives a Chart its `shownFields` as it gives any component,
    and `WidgetBody` draws it with `ChartBody`, which reads the form store's form and the
    sheet's values through `useSheetValues`. `sheetChartData` plots by `chartGrain`. Of one-row tables it makes one
    series with a point per field, named by the fields' labels. Of many-row tables it makes
    a series per field over the rows: while the Chart shows a many-row input table (a
    field's or `category`'s), the positions up to the longest of those tables' held rows at
    which `rowFilled`, read through `quoted`, holds for any of them or a row was priced, its many-row output
    tables' values lined up by `linedUpOutputs`; with output tables alone, the rows of the
    first field's table's answer, another output table's row the one holding the same key
    values as text (`answeredOutputs`, as a Table of them shows them). An input value is the cell's typed text through `readTypedNumber`, a
    gap for a tick, text that is not a number, a blank, and a column `quoted` leaves out; an
    output value is the price's, a gap unless it is a finite number. A row is named by its
    value in `category`, an input's as typed (a number in its column's format through
    `formattedNumber`, a tick "Yes", else "No") and an output's as an output cell shows it,
    or "—" for none; without a `category`, or one gone or not lining up, by its number, its
    position in the grid or the answer from 1. A field that is not `plottable` or whose
    table does not line up is left out, and a pie keeps its first series. `axis` is the
    column whose `number_format`, `decimal_places` and `use_grouping` every plotted
    column shares, else null; `stale` is set while the Chart plots an output column, or
    names its rows by one, and `price.basis` is not the values' `basis`. In place of its
    plot `ChartBody` shows what `chartMessage` says: "Nothing to chart yet" with no number to
    plot, and for a pie "A pie can't show a value below 0: <row> is <value>" for its first
    value below 0, else "Every value is 0, so there is no pie to draw" while none is above
    0; otherwise it imports `chartRuntime.ts` lazily, once, every draw waiting on
    it sharing the one import in flight, its chart maker kept for every later draw so each
    new option is set as the values change rather than after another import (an import
    that fails is forgotten, so the next draw tries again), creates one chart
    in its host per mount and per change of theme or reduced motion (watched by
    `useChartEnvironmentRevision`, the observer `ComboChart` uses, and the tokens read
    through `chartTheme.ts`) and sets `sheetChartOptions` on
    it, each new option merged with `series`, `xAxis`, `yAxis`, `grid` and `legend`
    replaced, so a series identified by its field moves to its new values, while one drawn
    otherwise (stacked or not, another type) or a legend moved is drawn anew. A
    `ResizeObserver` resizes it, unmounting disposes it, and a failure to load the runtime
    or to set the options is an alert in its place. `ChartSettings` changes its options
    through `updateWidget`, and the Rows select offers `labelColumns` once `chartGrain` is
    many-row.

35. **Rolled out.** `handle_app_rollout` reads the workbench config and the environment's
    `AppEnvironment`, then hands `rollout` everything it needs, every refusal before any change
    (the preflight): a host other than `azure-container-apps`, an environment the config does
    not name or whose `resource_group` or `container_app` is empty, the commit git names for
    HEAD in the project (`git rev-parse HEAD`, refused when it names none), `azure_sign_in()`
    (the subscription, and the service principal or the Azure CLI's sign-in),
    and the image: `--image` held to `DIGEST_REFERENCE`, or `--from`'s through
    `promoted(source_host, commit)`, which reads the source app's `state()` and refuses a
    record missing or partial, an image not matching `DIGEST_REFERENCE`, a commit other than
    HEAD's, and a source whose latest revision is not active on that image. The checks are
    `promoted_release`'s, which answers the whole record and ends each refusal with its
    caller's remedy (`PromotionRemedies`; `ROLLOUT_REMEDIES` here): a pricing API's
    production deploy on Azure Container Apps takes staging's image through the same checks,
    worded for a deploy (see [deploy](../deploy/high-level.md)). `rollout` reads
    `host.state()` and refuses an app keeping more than one revision active, not running
    exactly one container, with no address outside its environment (`ingress.external`) or no Entra ID client ID, an image reference
    longer than `TAG_VALUE_LIMIT` (256) characters and an app whose tags, with the record's
    three added, would pass `TAG_LIMIT` (50), then asks `host.token(client_id)`, refused when
    Azure gives none. When the latest revision is active, provisioned and on the image, nothing
    is rolled (`_recheck`): the revision is waited on with `wait_serving` as a rollout's is,
    within `ROLLOUT_TIMEOUT_SECONDS` and with `host.limit` set to them and lifted before the
    record, then checked, and a failed wait or check fails the run with nothing undone. The test is
    one read of the revision: one on the image caught restarting, not reported `Provisioned`,
    is rolled to a new revision of the same image. Otherwise the image the app serves is kept as the one to go back to: its
    serving revision's, Azure's latest ready revision while it is active (not its template's,
    which a failed update of Azure's own can leave naming an image no revision serves, nor
    another active revision's on its way out, which takes no traffic; none when the latest
    ready revision is not active), then, with `host.limit(ROLLOUT_TIMEOUT_SECONDS)`, within the
    recovered
    scope, nothing deactivated (Azure's single revision mode keeps the old revision serving
    until the new one is ready, and starts it again when it was stopped first), `set_image(image, suffix,
    timeout)` sets it with a revision suffix of its own (`revision_suffix`: `h`, the UTC time to the
    second as twelve digits and six random hex digits from `secrets`, so two rollouts in one
    second never share one, and every rollback gets another) and answers the revision,
    `AzureContainerApps` spending the timeout from its first request (each request's
    connection and read bounded by `REQUEST_TIMEOUT_SECONDS`, retried at most twice through a
    retry policy that waits no longer than ten seconds whatever `Retry-After` asks, and given
    the SDK's `timeout`, its retries and their waits included, of at most a minute and what is
    left of the bound `limit` set, a request asked once it is spent refused; an update, here
    and in `record`, given a poller of its own, `_update_poller`'s `ARMPolling`, since
    `begin_update` builds its poller from the request's keyword arguments, whose `timeout`
    is its first parameter, and so failed after Azure had taken the update), Azure's update
    waited on with
    `LROPoller.wait` no longer than what is left, and the revision Azure answers refused unless
    its name ends with the suffix, since the resource Azure answers may already hold another
    change; `wait_serving` then polls every `POLL_SECONDS`, within the
    deadline, the revision and the app's `state()` until its `ready_revision`, Azure's latest
    ready revision, the one it sends requests to, is the revision made and the revision is not
    reported unhealthy (a `Failed` provisioning, or a `Failed`, `Degraded` or
    `ActivationFailed` running state):
    `Provisioned` alone is not serving (measured on Azure: provisioned 9 seconds after the
    update, latest ready 38, the old revision stopped by Azure 30 seconds later). An
    unhealthy report is not a failure of its own, and never a pass: Azure reports a healthy
    revision so while it restarts a container (seen on the rehearsal: `Failed`/`Failed` ten
    seconds after a liveness restart, `Provisioned`/`RunningAtMaxScale` fourteen seconds
    later), so the wait goes on. `ActivationFailed` is held the same way: Azure reports
    it of a revision whose first replica did not start (seen on the one rehearsal of a
    release that could not start: `Activating` for five minutes, then `ActivationFailed` to
    the end) and documents it as that, not as final, so one observation of it ends nothing.
    Only the end of the deadline fails the wait, naming the states
    last read and the revision Azure still serves, or, when the revision is the latest ready
    one and still reported unhealthy, that (nothing is read once the deadline has passed,
    unless nothing was read yet: `host.limit`'s bound ends with it, and a read
    `AzureContainerApps` refused would lose those states; a reading whose two reads the
    bound cut apart, the second refused or failed once the deadline passed, is left out
    the same way, and the last whole one stands); a release that cannot start is therefore reported
    at the deadline, the one before it serving until then, and a revision that became the
    latest ready one and stays reported unhealthy takes the app's requests until then (Azure
    having stopped the one before it), which is the price of not reading one report as a
    verdict. `hosted_check(fetch, address, token, revision=...)`
    takes the `RevisionState` `wait_serving` answers and sends every request of the check to
    the revision's own `address` (Azure's `fqdn` for it, where that revision alone answers
    whichever one the app's address is answered by; a revision Azure names none for is
    refused), so that none can be answered by the revision before it, which a release id
    would not show: `_release_id` hashes what a release prices, and two images can share one.
    `_answered` polls `GET /health` there, signed in, every `POLL_SECONDS` until it answers
    200 with a release and with `revision` the revision's name (the app's `/health` holds
    `revision`, its host's name for the revision it runs as, `REVISION_ENV`,
    `CONTAINER_APP_REVISION`, read once as the app is made, left out where the host names
    none) or `HEALTH_TIMEOUT_SECONDS` pass, the failure naming the last answer, the revision
    it came from and, when no server answered at all (status 0), the address the machine
    running the rollout must reach; when that last answer is the host's refusal of the
    signed-in request (`_refused`, the forged request's own rule: 401, 403 or a redirect to
    its sign-in), the failure also says the app refused the service principal's sign-in and
    gives `_SIGN_IN_REMEDY`, the one remedy the signed request's own failure gives, since a
    host that lets the service principal in to nothing refuses `/health` first and that
    request's failure is never reached (the poll itself is unchanged: a refusal is asked
    again to the deadline like any other answer); the check sends
    `GET /api/app/release` there with `forged_principal()` and no token, which must answer
    401, 403 or a 3xx whose `Location`, parsed, is the host's sign-in (`_refused`):
    `/.auth/login` or under it on the revision's address or the app's (or relative), or
    `login.microsoftonline.com` itself, over https; and sends it again with
    `Authorization: Bearer`, which must answer 200 for the release `/health` named (any other
    answered status, or another release, failing at once) with `quotes.open`. Each of the two
    goes through `_asked`: asked again every `POLL_SECONDS`, within the same deadline, while
    no server answers (status 0) or the answer is a 5xx, which a host restarting a container
    gives for a moment and which says nothing of the app. Any other answer is the app's and
    is judged as it comes, whatever came before it: a forged request not refused fails at
    once, never asked again, and so does a signed one answered anything but 200. When the
    deadline ends the asking, the failure says the app gave no answer, with the last one,
    never that it answered a forged principal or refused the sign-in. `_answered` then polls
    `GET /health` at the app's own address, the one its underwriters use, until that revision
    answers it, within the same deadline, since Azure's routes follow its switch. The
    deadline holds the whole check: no request of it starts once the deadline has passed
    (each poll, the forged request, the signed one and the app's address are each refused
    then, saying what was not asked, `_spent`), and a request started before it may finish
    under its own `REQUEST_TIMEOUT_SECONDS`, its answer taken. A `QuotesClosedError`
    (`quotes.error_code` `quote_store_mismatch`, carrying the release and the differences)
    is raised only after that last poll, once the app's own address has answered as the
    revision, as a release that passes is answered only then: it leaves the release running
    and recorded, and one whose address never answers as it is a failure like any other. Any other failure, the update's included (refused, failed or
    past its deadline), starts one recovery deadline, `RECOVERY_TIMEOUT_SECONDS`, and
    `host.limit` with it, which the ownership read, the update (`AzureContainerApps` never
    waiting past the bound) and the wait all share; `roll_back` reads `state()`: when the
    latest revision ends with this rollout's suffix (the revision it made) or is still the one
    it started from (the update refused, or not yet applied), it sets the kept image again with
    a suffix of its own and waits on it with `wait_serving` within the deadline, Azure
    stopping the failed revision once the kept image's serves, or, with none kept, deactivates
    this rollout's revision when there is one, which holds since no revision follows it, a recovery that fails (its ownership
    read included) naming its failure beside the original and the app's state, read with the
    bound lifted (`_last_state`), or why that read failed too; when
    a third revision is the latest, nothing is undone and the run fails saying another change
    replaced it. The release that stays, open or closed, is recorded
    (`record(Recorded(image, release, commit))`, the app's other tags kept) only while its
    revision is still the latest. The guard is best effort, a read before each write: Azure
    takes no conditional update of a Container App, so a change landing between the read and
    the write is not seen; the generated jobs, serialised per environment, are what keep two
    rollouts of one app apart.
    The command raises `QuotesClosedError`'s message as a Click error when the quotes are
    closed, or prints the release id last.

36. **Impact measured.** `handle_app_impact` makes the refusals before any host is reached:
    the workbench config read, `app_environment(config, "staging")` and `"prod"` (a host
    other than `azure-container-apps`, an environment not named or with `resource_group` or
    `container_app` empty) and `azure_sign_in()`, each a Click error with no report;
    `--sample` outside 1 to `MAX_SAMPLE` is a usage error (exit 2). `impact(prod, staging,
    sample=..., say=...)` reads each host's `state()`, then takes every token the run needs
    before it asks either app anything (`_token`: staging's, and production's when its state
    holds a whole `Recorded`, which is when its app is reached; an app with no address outside
    its environment or no Entra ID client ID refused there), and only then reads each
    `_side`. It answers an `ImpactReport` and never raises for an app: a
    `WorkbenchError` (an `ImpactError`, or the `RolloutError` Azure's read or token raises)
    is the verdict `stopped` with its message, and the quotes listed but not reached are
    `not_compared`. Its deadline is `IMPACT_TIMEOUT_SECONDS` from its start, checked before
    each request, each wait and each of Azure's reads and tokens; a request runs to its
    own bound,
    `REQUEST_TIMEOUT_SECONDS` (30), or `PRICE_REQUEST_SECONDS` (75) for `POST
    /api/app/price`, and Azure's calls to `AzureContainerApps`' own (60 a call), its
    credential built with the client's bounds: a service principal's
    `ClientSecretCredential`, so a token request's
    attempts connect and read within `REQUEST_TIMEOUT_SECONDS`, retried at most twice,
    each wait at most ten seconds, or the Azure CLI's `AzureCliCredential`, each token
    asked of `az` within `REQUEST_TIMEOUT_SECONDS`. Every
    request goes through one retry: a 503 is asked again after `Retry-After` (5 without one,
    10 at most), `BUSY_TRIES` tries in all, a wait that would pass the deadline not taken.
    The deadline passing once quotes are listed leaves the quote being priced and those after
    `not_compared` with `timed_out` (the run passes); before, it is `stopped`.

    `impact` reads production's `state()`, then staging's, takes the tokens (`_token`, above:
    an app with no address outside its environment or no Entra ID client ID refused, then
    `token(client_id)`; staging's first, production's only when its state holds a whole
    `Recorded`), and reaches staging with its token (`_side`): `GET
    /api/app/release` signed in (200 naming its `id` and `form_revision`, its
    `quotes.open` true, else refused naming the environment and the app's status and
    reason) and `GET /api/app/form` (200 with a `form`). The release is the app's first
    answer of the run and goes through `_first_answer`: while it goes unanswered (status 0
    or a 5xx, `src/haute/_workbench_rollout.py::unanswered`, the hosted check's own rule: an
    app its host scaled to nothing starts as it is asked, a request's
    `REQUEST_TIMEOUT_SECONDS` can pass before it has, and Azure answers 502 or 503 while it
    pulls and starts the container), it is asked again every `POLL_SECONDS`, a 503 as often
    as any other and not `BUSY_TRIES` times. No request of it begins once
    `START_TIMEOUT_SECONDS` have passed, nor once the run's deadline has (a wait that would
    pass the run's deadline is not taken); one begun before may finish. An app still
    unanswered then is refused saying how long it was asked. Any other answer, a sign-in
    refused or a redirect included, is the app's and is taken as it comes, and a request
    unanswered once the app has answered stops the run at once, as before. A production app without `RELEASE_TAG` among its tag names is `no_baseline`,
    production not reached; one with the tag and no whole `Recorded` is refused (incomplete
    record). Production is reached the same way, with the token already taken for it. The same release id on both is
    `same_release`, nothing priced. Otherwise `shared_fields(prod's form, staging's form)`,
    read from each form document's `schema.tables` (`rows` `one`, and `inputs` and `outputs` empty, when
    left out, so a form another Haute version wrote reads alike), then `GET
    /api/app/quotes?view=team&stage=actioned&stage=bound&stage=final&sort=saved&limit=N` on production
    (`final` last, which an app from before Bind, reading one stage, takes alone), `N` the sample
    left and 200 at most, following `next_cursor` until the sample is listed or none is
    left, each page's quotes added to the run as it is listed, so a run that stops reports
    them `not_compared` (a page answered other than 200, or whose `quotes` is not a list
    of quotes each with a reference and an integer option, or whose `next_cursor` is
    neither text nor null, stops the run); none listed is `no_baseline`.

    Each listed quote in order: `GET /api/app/quotes/{reference}/{option}/held` on production
    (the reference percent-encoded, with `?table=` for each table of staging's form that production's
    does not have), which is a `WorkbenchAppHeldQuote`; then
    `POST /api/app/held/price` with `{"form_revision", "release", "held"}`, that quote as it came, on
    production, then on staging, each with its own release and form revision. An answer of 0, 401, 403, any
    3xx (the transport follows no redirect), 409 or 503 (after its tries) from either app, to any of the three, stops the run naming the
    app and its status and reason. The quote's own answer (`_gives_quotes`): a 404 that is its store's,
    `quote_not_found`, is `not_compared`; one that is a Haute's from before it, which has no such
    address and says `No such route`, makes the run `no_baseline`; any other 404 stops it; and any other answer
    but 200 is `baseline_failed`. Production's pricing other than 200 is `baseline_failed`; staging's
    422 of the code `quote_not_opened` is `not_compared`, its message the reason; any other 422 is
    `refused` and any other but 200 `failed`, each with a reason that is the status
    and what it means (413 too large, 422 values refused, 500 the pipeline failed, with the
    incident the answer names and the app whose log holds it, `_INCIDENT`, 504 too
    long, 507 too much memory; otherwise the app's own error), never the rest of the answer's body. A
    quote answered 200 without a `rows` object, or a pricing answered 200 whose `tables`
    is not an object of tables, each a row, a list of rows or null, or which does not say what the
    quote charges (production's held so before staging is asked), stops the run naming
    the app. Both 200 is `compare_quote(fields, prod's tables, staging's tables)`:
    `moved`, `unchanged` or `no_longer_compares`.

    `compare_quote` takes each shared table's rows from an answer's `tables` by name (a
    table left out holds no rows; a row a column is left out of holds it empty). A one-row
    table compares its first rows, an absent one as empty. A many-row table with `unmatched`
    set answers that the quote no longer compares, naming the table and why; any other keys
    production's rows by their value of `was_index` and staging's by `index`, a number by
    its value (`1` and `1.0` one key; true and false never numbers), a value null (`a row
    ... leaves its key ... empty`) or held twice (`... holds the key ... twice`) answering
    why the quote no longer compares; matched rows compare column by column, a key only one side
    holds is a `Move` with no column (`before`, `after`: whether production and staging hold
    it), production's order first, then staging's. `moved(before, after)`: both numbers (an `int` or `float`, never a
    `bool`): `before` zero moved when `after` is not, else when `abs(after - before) >
    abs(before) * 1e-8`; one a number and the other not: moved; otherwise `before != after`.

    The command writes `render_report(report)` to `REPORT_FILE` in the working directory as
    UTF-8 with LF line ends, prints the counts, and exits 1 with the verdict's why when the
    run `stopped`, or naming each `failed` quote's reference, option and reason, when
    `report.passed` is false. `render_report` names each `Released` (the commit to twelve
    characters, `unrecorded` without one), why the run fails, the sample, the fields only
    one release has, the outcomes' counts, each shared field that moved with the quotes it
    moved in and its largest rise and fall in percent (over moves whose values are both
    numbers, production's other than zero, percent `(after - before) / abs(before) *
    100`), each moved quote's moves (production's value, staging's, and when both are
    numbers the difference, with its percent when production's is not zero; rows added
    and removed), then the quotes of
    each other outcome with their reasons, those of one reason on one line; a cell's `|` escaped and its line breaks spaced.

37. **Test quotes kept.** Every test-quote route reads the workbench config (404 while the
    workbench is off) and the folder `_test_quotes_dir` gives (`[test_quotes] dir`,
    `tests/quotes` when absent), and names the branch it read on (`_get_current_branch`).
    A route naming a file takes it through `test_quote_file(project root, folder, file)`:
    the file's name must be a test quote's (`TEST_QUOTE_NAME` with `.json`, so no
    separator, `..` or drive), a direct child of the folder, and an ordinary path of the
    project's (`ordinary_path_problem`: no link, junction, hard link or reserved name),
    else 422 naming why; a write rechecks it inside `project_write`.

    `list_test_quotes` answers the branch and `read_test_quotes`: each `*.json` file by
    name, its revision (sha256 of its bytes) and, for one `is_test_quote` does not take or
    that is not JSON, the problem. `is_test_quote` takes one row with an object `input`
    and an `expected` in the price route's shape (an object of lists of objects), beside
    them only `tolerance_pct` and keys starting `_` (deploy's metadata, which deploy
    strips). A `tolerance_pct` is held to deploy's own rule (a number, not true or false,
    finite, from 0 to 1, a fraction: `_parse_tolerance_pct`); a file in the shape whose
    tolerance breaks it is listed with deploy's message as its problem, and fails the
    build as deploy fails it.

    Pricing takes `resolve_release(project root, dry_run=False)`, the project as saved
    without deploy's dry run (a refusal of it a 409 naming what to fix), closed on every
    exit; `basis(release)` digests what it prices
    on: the shipped graph, the form's revision with its params files' allowed values,
    `[deploy] output_fields`, each artifact's content digest as resolution recorded it
    (`artifact_digests`) and the bundled `utility` code's bytes. `price_request` admits
    the pricing as the app's price route does (`admit_deploy_execution`, `row_count=1`,
    the admission held through rendering and released in `finally`), so one too large for
    memory fails, named, and nothing cuts the answer short. A request whose JSON passes
    `request_limit` bytes is never priced: Save refuses it (422) and a run, an accept and
    the build fail the quote ("larger than the app takes"). Save and Run each resolve a
    release of their own and price it, the resolution (which can run the pipeline) and the
    pricing together within `RUN_TIMEOUT_SECONDS` (60, the app's own bound on a pricing) in
    the thread pool; past it the quote is `failed` ("took longer than 60
    seconds") and Save writes nothing, while the pricing left running releases its
    admission and closes its own release when it ends, never writing. Accept prices with
    no deadline of its own, each quote it accepts having priced within it on its run, on
    one release it closes once every quote of the batch has been priced. The panel's
    test-quote calls set no deadline of their own (`timeout: null` in the shared request
    machinery, no retry): a save, a run or an accept is shown under way until the server
    answers, so the panel never reports a failure for a write that then lands.

    Saving (`WorkbenchTestQuoteSaveRequest`: a name, or the file and revision it replaces,
    with the branch and the form folder's revision the panel saved): the release resolved
    and its form folder's revision checked against the one sent (409: the form was saved
    again since, from another tab), `effective_request` of the saved form's sample (empty:
    422 "Type the quote first"; refused: 422 with why), `price_request` (a failure: 422 with why, nothing
    written); then within `project_write`: the branch, the form folder's revision and, for
    a new name, `check_name` against the folder's files (422 for a name it refuses, 409
    when another file takes it in any case), or, replacing, the file's revision (409 when it
    changed), each checked again; the file written as `test_quote_bytes` (staged through
    the form save's own artifact writes, a temporary file replaced, rolled back on
    failure) and captured on the save ledger (`capture_save_in_ledger`), its warnings and
    capture fields answered as the form's save answers them.

    Running (`run_test_quote`): `check_test_quote` on the file as read (404 when gone, 422
    when it is not a Preview test quote), answering its result, the file's revision, the
    run's basis and the branch; a pricing that fails or runs out of time is the result
    `failed` with why, never an HTTP error. Accepting (`accept_test_quotes`, `POST
    /api/workbench/test-quotes/accept`, `WorkbenchTestQuotesAcceptRequest`: the branch, the
    run's basis and each file with the revision its result was made on): within
    `project_write`, the branch checked (409), the release resolved and its basis checked
    against the run's (409: the pipeline, its helper code, the form, the outputs it answers
    or an artifact changed since the run, run again); then each file whose revision still
    matches is priced again and, its path and revision checked once more immediately
    before it is staged (an editor outside Haute takes no lock, and may have changed it
    while it priced), written with `expected` the answer and its `input`,
    `tolerance_pct` and `_` keys as read; each one whose revision changed before or
    during its pricing, that is gone, or whose pricing fails is named as not accepted and
    left as it is; the writes captured as one save. Nothing is
    accepted from what the browser holds: the answer written is the server's own. Deleting
    (`DELETE /api/workbench/test-quotes/{file}?revision=&branch=`): within `project_write`,
    the branch and revision checked (409), the file removed and the removal captured. A
    branch switch takes the repository's lock `project_write` holds, so no write lands
    across one, and the branch each write names refuses one decided on the branch before.

    Opening (`open_test_quote`, `POST /api/workbench/test-quotes/{file}/open` with the form
    the view holds, `WorkbenchTestQuoteOpenRequest`): `opened_values(form, input)` against
    that form, so a schema edited and not yet saved is the one opened onto.

    `check_test_quote(release, quote)`: `price_request(release, quote.input)`, any exception
    of the pipeline's `failed` with its message; then `form_fields(release.form)` and
    `compare_quote(fields, quote.expected, answer, sides=("in expected", "in the new
    answer"), tolerance=quote.tolerance)`: `why` set is `no_longer_compares`, moves
    `moved`, none `unchanged`; the tables of `expected` the form's output tables do not
    name, and the columns of its rows a named table does not have, are the result's removed
    fields, which alone make it `moved`. `compare_quote` holds a one-row table to one row a
    side: more on either is why the answers no longer compare (`... has N rows in expected
    though it has one row per quote`), never its first row compared alone.
    `opened_values(form, request)` maps each request table by name onto the form's input
    table (`quote_details` included, without the identity, which is the stand-in's), its
    rows onto the table's columns by name as `cells` maps a stored row, through the one rule
    `src/haute/_workbench_tables.py::sheet_cell` (one of the column's allowed values as it is
    written, else true a tick, false and null no cell, an integer its digits, a decimal its
    shortest text, a date its ISO text, anything else its text), a many-row table's rows in order, a numbered index's at the numbers they
    were kept with, the rows left empty between them among them (`numbered_places`, as `sheet_rows`
    places a stored quote's), a typed
    index's value kept as saved and an index of values' rows placed by `preset_rows`, a
    cancellation's box false where it is unticked and no row given a value allowed since; a
    table, column or row the form cannot take, a value of
    another kind than its column's (a tick in a column that is not True/false or the
    reverse, text in a number column, a fraction in a whole-number one) or not among its
    allowed values, each compared as the column's type reads it
    (`src/haute/_workbench_tables.py::allowed_values`, so `1` is the Integer `01` and `1000.0`
    the Decimal `1000.00`), is named in `not_opened` as `table.column` (`table[N].column` in a
    many-row table) and left out. A numbered index is named there too, `table.column`, where the
    table's rows leave more than `MAX_NUMBERED_GAPS` lines empty, which are then in the order held,
    and `haute_previous.table.column` where those of the version it changes do: the store opens no
    quote of such rows, so none is a change of one. `numbered_anew(form, request)` names what a row
    was kept by that no sheet gives it, as one kept by a name before its index was numbered: nothing
    else of the row is lost, so Preview lists it beside the rest and the packaged app's test notes it
    (Control flow 39). A row whose index of values' value is no longer allowed is
    named whole, `table[N]`, and left out whole, so its values never land on another value's
    row.

    `build_release` takes `image_context` (default true): with `[deploy.container]
    base_image` set and `image_context` true, the release's folder is the image's build
    context (`prepare_build_directory`, which locks the image's dependencies through uv,
    `deploy/_lock.py::uv_command`); with it false, or no base image, it is the plain bundle
    (`write_bundle`). `haute app serve` builds with `image_context=False`, so it needs no
    uv; `haute app build` with the default. The release id is the same either way for the
    same pricing inputs and installed runtime (`_release_id`). Once `resolve_release` has
    answered, and before the base image's pin is checked, a project whose config holds no store
    environment (`config.store` empty) is refused: the resolution is closed and
    `WorkbenchAppError` raised, "haute.toml declares no quote store environment, so the app
    could keep no quotes: declare [workbench.store.<name>] for each database it keeps its
    quotes in.", nothing written and an earlier release left as it was. The check is
    `build_release`'s alone: `resolve_release`, which the editor's test quotes price
    through, `write_release` and `create_app` take a project or a release declaring none.
    It calls
    `validate_deploy(resolved, test_quotes=False)` (structural checks
    alone), then, unless `checks=False` (`haute app serve`'s build, which prices none and
    answers no results), `check_folder(release, folder)`: each Preview test quote through
    `check_test_quote`, each other file through `score_test_quote_file` (deploy's scoring
    and strict comparison, its failure `failed`), with no deadline of its own (the CI job's
    bounds it). A `failed` result raises `TestQuotesFailedError` naming each, carrying every
    result for the report; `moved` and `no_longer_compares` pass. `haute app build` prints
    one line a quote that did not stay unchanged and writes
    `render_test_quotes_report(results)` to `REPORT_FILE` in the working directory, LF,
    whether the build passes or fails once the test quotes were checked.

    The panel (`useWorkbenchTestQuotesStore`) saves the project first, through the host's
    save, while the graph store or the form store is dirty, and sends the form store's
    revision with a save; it forgets every result, and drops any answer still on its way,
    when the branch it read on changes or the pipeline's document is adopted anew. An
    Open's values are put through the form store's `change` only while that Open is the
    last one asked, the form is still the one it sent (the form store's `form` unchanged), and
    no field holds text typed and not committed (the shared draft); otherwise they are dropped,
    so typing during an Open, even text not yet committed, or a later Open answered first,
    wins.

38. **Exported.** In Preview outside the app, `ButtonBody` draws an Export to an Excel
    workbook of cells pressable while `widgetProblems` gives it none, the sheet's values
    hold a `price` whose `basis` is theirs and no
    press of it is unanswered. A press calls `exportWorkbenchFile(form, id, price)`:
    `POST /api/workbench/export` with the form store's form, the Export's id, what the
    price `priced` (the request the sample was priced by), its `tables` (the
    priced rows by table) and what the sample charges, `charge`. The
    route reads the config through `_enabled_config` and runs `preview_export` off the
    event loop. It takes the form holding Haute's own tables (`with_own_tables`), finds the
    component by id (none, or one that is not an Export to an Excel workbook of cells, an
    `ExportRefusedError`), and refuses `cells_problems` in one message, `Export "<label>"
    cannot be written: it <problem>; it <problem>.`. It
    compares what was priced with `to_json_safe(sample_request(form))`, so with the
    version it changes: another is a
    `StaleExportError`, so the workbook never pairs one sample's outputs with another's
    inputs. The values are then the quote's: an input's is what `sample_request` holds in its
    table, the server's own rather than the one sent, which carries a
    whole number past 2**53 - 1 as text (`to_json_safe`), so it stays whole
    (a new quote's without what its sheets hide, but in Haute's own tables, and a change's with
    all it holds of its policy),
    `quote_details` taking the stand-in identity (`with_stand_in` over the input tables);
    an output's is the first row of its table in `tables`, an Integer's whole number
    carried as text read as the number; a table or column either holds
    none of is none. Each is typed by its
    column through `json_value(value, WorkbenchColumn(name, type).dtype)`, a misfit an
    `ExportRefusedError` naming `table.column` and its type. `cells_workbook` makes an
    openpyxl `Workbook`, the first sheet renamed and the rest made in the order their names
    are first given, and writes each cell: text set then held as text (`data_type` `s`,
    so neither `=` nor an error value is read), a character Excel cannot hold an
    `ExportRefusedError` naming the field; a whole number past 2**53 - 1, which Excel's
    doubles cannot hold exactly, its digits as text; a date with the target's `dates`, or as that text (`_date_text`) while `dates_as_text`; a number with
    `number_format` while the target's `values` is `formatted`, and with no format set,
    Excel's General, while `raw`, a block's numbers likewise; a boolean as itself, unless its cell, or its block, gives `true_false`, when it is that text, held as text: `true` for true, `false` for false and for none, so an empty box takes its False text (decided 23 November 2026), a blank text leaving the cell empty, and a character Excel cannot hold or text past `CELL_TEXT_LIMIT` an `ExportRefusedError` naming the field and the Export's settings; none as an empty cell, unless its cell, or its column's entry among its block's `column_texts`, gives an `empty_text` that is not blank, when none, and text that is blank (`src/haute/_workbench_tables.py::cell_said` false), is that text as typed, held as text and refused as True/False text is, while 0 is still the number. A cell whose `label_cell`
    is not blank then writes its `label`, or, while that is blank, its column's name
    whatever label the schema gives it, into that cell of its sheet, held as text too; a
    block's header writes each column's own `label`, where its `column_texts` give it one
    that is not blank, else its label (`column_label`) under `labels` or its name under
    `names`; in each, a
    character Excel cannot hold or text past `CELL_TEXT_LIMIT` is an `ExportRefusedError`
    naming the label and where it is set, the Export's settings, as a block column's own
    is, or the schema. `cells_problems` takes the value's address and then the label's, each checked
    against every address taken before it on its sheet, a value's or a label's, so one
    written twice is named whichever comes first. Each block then takes its columns from
    its top-left cell's row to the sheet's last, as `_block_columns` finds them: one over a
    value, a label or a block before it is a problem naming the first it lies over, and so
    are one with no columns, one naming a column twice and one whose columns run past
    `XFD`. True/False text is a problem on a cell whose column the schema holds but not as
    True/false, after that cell's column's own, and on a block none of whose columns is
    True/false, after its columns' own and only while it has columns the schema holds; a
    column the schema no longer holds is its own problem alone. An `empty_text` that is not
    blank is a problem on a cell whose column the schema holds as True/false, after its
    True/False text's, and on each of a block's columns the schema holds as True/false,
    after the block's True/False text's and only while the schema holds all its columns,
    as `exportProblems` words them. `cells_workbook` writes the blocks after the cells: the header, but for `none`,
    each column's `column_label` or name, as text, along the top-left cell's row, then
    under it a row for each of `_table_rows`, each value as a cell's is, its column's type
    and format its own. `_table_rows` gives a one-row table one row, its inputs from the
    quote and its outputs from the first priced row; an input table the rows the quote holds,
    in order, each with the priced row whose index, as text, is its own, so the rows line
    up by index and never by place, as `pricedRows` lines them up in the view; and a table
    of outputs alone its priced rows in their order. A block whose last row would fall past
    1,048,576 is an `ExportRefusedError` naming it, the only problem of a block the form
    alone cannot show. The workbook is saved to a
    `BytesIO`, its properties' creator `Haute`, and answered with `export_file_name`'s name.
    The view reads the name and the bytes, hands them to `downloadBlob` (an object URL on a
    hidden link, revoked once clicked), and shows a refusal's message in an error toast;
    the button can be pressed again once the press is answered either way. Nothing is
    written to disk and nothing is captured on the save ledger.

    `number_format(column, value)` follows `formatPivotNumber`: `General` for a column
    whose format is `general` with no decimal places; otherwise `#,##0` (`0` without
    grouping) with the decimal places set, else for a currency two, for a percent as many
    as the value times 100 has after rounding to two (none trailing), and for a number as
    many as its shortest text has; `%` after a percent's; and a currency's sign quoted
    before it (`"£"`, `"US$"`, `"€"`). The value is written as given: Excel shows a percent
    times 100.

39. **Packaged app tested.** `handle_app_test` reads the project's test quotes through
    `src/haute/_workbench_test_quotes.py::read_test_quotes` from `DeployConfig`'s
    `test_quotes_dir`, each without a `problem` taken by name and request, and makes the
    run's store: `src/haute/_workbench_app_test.py::sqlite_store` (a temporary folder's
    `quotes.sqlite`) or, with a server URL, `server_store` (a `haute_app_test_<hex>`
    database made in autocommit on the server, whose first connection `_reached` asks for
    again every `SERVER_POLL_SECONDS` while `unreached` says the server refused it or never
    answered, a service container still starting, raising the last refusal as an
    `AppTestError` naming how long it waited once `SERVER_READY_SECONDS` have passed, any
    other error at once, signed in as the password the
    `APP_TEST_USER_ENV` and `APP_TEST_PASSWORD_ENV` variables give, a missing one refused
    naming both, and dropped after, `SINGLE_USER WITH ROLLBACK IMMEDIATE` first on SQL
    Server, `WITH (FORCE)` on PostgreSQL), each through `_made`: the release form's
    `offline_plan` from no tables rendered by `render_sql` in its provider's dialect and run
    as its owners run it (`_script`). `run_app_test` then serves `create_app(release,
    local_principal=PRINCIPAL, store=location)` with uvicorn on `127.0.0.1` port 0 in a
    daemon thread (`served`, refused as `AppTestError` when it has not started within
    `START_SECONDS`), reads `GET /api/app/release` (the quotes not open a failed step,
    nothing else run) and takes each quote, an MTA's or a cancellation's through `_change_run`
    (`POST /api/app/price` alone, with the version it holds as `previous`, a refusal a failed
    step) and any other's through `_quote_run`, with the standard
    library's requests (`src/haute/_workbench_rollout.py::fetch` and `::post`, each within
    `REQUEST_SECONDS`): `opened_values` (any value not opened a failed step, what
    `numbered_anew` names a note, as the app opens a quote it keeps by names on its lines), `POST
    /api/app/quotes` under `APP-TEST-<n>`, `POST /api/app/price` on the values the creation
    answered, `.../save` with the tables as `shown`, `GET` the quote, its `values` the
    save's, then `.../final`, whatever the form holds, as every quote has to pass it (refused 409
    quote_not_ready: a note, as a test quote may
    lack what a final one needs, nothing exported; any other refusal, or no answer, a failed
    step, `_error_code` reading the refusal) and `.../export` for
    each Export to an Excel workbook of cells (`cells_exports`), a 200 whose body opens with a
    zip's `PK`. Each step joins the `AppTestReport`'s
    `passed`, `notes` or `failed`, printed `✓`, `!` and `✗` in that order; a failure is a
    `ClickException` naming them. `src/haute/_scaffold.py::ci_server_engine` gives the
    generated CI its server engine (production's store's provider, else staging's, None for
    files), and each provider's workbench file adds `haute app test` after the build and,
    with an engine, a job with its `_ServerEngine` service container (`_SERVER_ENGINES`).

40. **Imported.** In Preview and the app, `ButtonBody` draws an Import as `ImportButton`,
    and `FieldBoxes` draws each Import whose `lookup` is a field it shows as a
    `LookupButton` beside that field's box (`useLookups`); both run through `useImportRun`,
    runnable while `widgetProblems` gives the Import none, the sheet's values give an
    `importRows` (Preview's always, the app's while the quote may change) and no run of it
    is unanswered. A file Import's run clicks its hidden file input; the file picked is
    read as base64 (`fileText`) and sent. In Preview, `importWorkbenchRows` posts
    `POST /api/workbench/import` with the form store's form, the Import's id and
    the file: the route reads the config through `_enabled_config`, the project's
    `project_environ` and the file (`file_sent`, 422 for text that is not base64), and runs
    `run_import` on the request that prices the form's sample (`sample_request`) off the event
    loop, each connection the Import names resolved by
    `src/haute/_workbench_import.py::project_source` from `connections.toml`. In the app, the preview store's `importer`,
    which `openRelease` sets, posts `importAppRows` to `POST /api/app/import` with the
    release's revision and id, the Import's id, the quote's values, the entry it is, as its price
    is asked for (`changeEntry`, null for a quote), and the file: 403 to
    one who may only read quotes, 409 for another revision or release; an MTA's values, as a save
    keeps them, and the version it changes from `change_priced`, refused as its price is; then
    `run_import` on the release's form and the request that prices the quote (`entry_request`), each
    connection resolved by `create_app`'s `sources`
    (`src/haute/_workbench_import.py::project_source` for `haute app serve`, `hosted_source` on the host's variables
    otherwise).

    `run_import` takes the form holding quote_details and what the entry holds, the request that
    prices it, never its sheets, finds the Import by id (none, or a
    component that is not one, refused), and checks its table (`_table`: none, one no
    longer in the schema, one with no inputs, or a column named that is no longer in it,
    each refused). A CSV or a workbook needs the file (refused naming the Import when none
    is sent); a CSV is decoded as UTF-8 (`utf-8-sig`), split by its delimiter (Auto the one
    of comma, semicolon and tab its first line holds most of), its first row its columns'
    names and its blank rows skipped; a workbook holding more than `WORKBOOK_EXPANDED_LIMIT`
    unzipped is refused, then it is opened read-only with its cached values (`data_only`),
    its sheet named else its first, the row `header_row` naming its columns, the table as
    wide as the last it names (one past `WORKBOOK_COLUMN_LIMIT` refused), and the rows under
    it to the first empty across those columns. A database's Import needs a connection
    and passes `check_query`; each `:name` the query holds (`query_parameters`) is given a
    value by `_parameters`: its `QueryParameter`'s column, a field of a
    one-row table, as the request holds it, so on an MTA what its policy does though its sheets
    hide it, one with no column, a column not of a one-row table, or a field holding nothing refused
    (`Fill <label> first: Import "<label>" reads it.`). `_sql_rows` makes an engine for the
    `Source` (`_source_engine`: a server's through `make_engine`, signed in, each statement
    within the deadline the quote store's connections keep; a SQLite file's through
    `sqlite3` with the file's URI and `mode=ro`, never the quote store's engine, which would
    set the file's journal mode, so nothing of the file is written and a file not there is
    not made), holds a PostgreSQL transaction `SET TRANSACTION READ ONLY`, on SQL Server
    first runs `one_query_check`'s statement, each through `bindable`, whose failure to compile runs nothing and is
    the source's failure, then runs the query
    as SQLAlchemy `text` with the parameters bound, reads its column names and rows, rolls
    back and disposes of the engine; a driver's failure is an `ImportSourceError` with the
    driver's words. A Databricks source runs the same query through the databricks extra's SQL connector
    (`_databricks_rows`), signed in by the source's token or the `DATABRICKS_*`
    credentials, a hosted connection's host refused unless the credentials are its
    workspace's. An API's Import gives each `{name}` of its path and, for a POST, each
    parameter a value the same way; `_http_rows` puts each URL-encoded value in the path,
    joins it to the connection's base URL and refuses a URL whose scheme, host or port is
    not the base URL's, sends the request (`Accept: application/json`, the connection's
    headers, a POST's JSON body of its parameters by name) through an opener that follows
    no redirect, within `HTTP_TIMEOUT_SECONDS`, reading at most `HTTP_ANSWER_LIMIT_BYTES`
    of the answer, one past it refused; an HTTP error, a failure to connect or a
    timeout is an `ImportSourceError`, an answer that is not JSON a refusal. Its rows are
    found by walking `rows`' keys (one missing refused), one object taken as one row and
    anything but a list of objects refused; its columns are every key its objects hold, in
    the order first met. Every source's rows pass `_limited`: one past `IMPORT_ROW_LIMIT`
    refused. Each reader keeps only the columns `_matched` finds (a workbook read no wider
    than the last), and a source keeping none is refused, but an API answering no objects.
    `imported_rows` then gives each column read the source's value: its text trimmed, else
    `sheet_cell` of `_native`'s, an empty, null or false value an empty cell (False in a
    True/false column), an API object's missing key nothing, so each row holds the cells
    the sheets hold. The answer, a
    `WorkbenchImportResponse`, is the table, the Import's `mode` and the rows.

    An `ImportRefusedError` is answered 422 with its message wherever it runs, and an
    `ImportSourceError` so too in the editor and `haute app serve`; a hosted app records it
    as an incident (`record_incident`, event import_failed, its words logged) and answers
    502 naming the incident. The view validates the answer (`importedRows`), finds the
    table in the form store's form, and, for a many-row table's Replace over filled rows,
    asks first (`replacesTyped`, `confirmed`), a no landing nothing. `landedRows` then
    lands the rows on the values as they stand, each row there kept in its place with its
    kept field: a one-row table's row takes the first row's cells over its own; a many-row
    table's Replace is the rows, its Append the rows after the last row holding anything
    (`rowHolds`, a cell that says something or a kept field), and its Update matches each row to the row
    its index names (a typed index or one of values by `indexKey`, a numbered index by its
    number on the sheet, its number then left out as the sheets give it), its cells over
    that row's, a row none names added after the last row holding anything, but in a table
    an index of values gives its rows (`presetRows`), where it is left out; a table with no
    index adds every row. The
    table's rows are set in one `setRows`: in Preview one change to the sample, one undo
    step, priced as typing is; in the app the quote's, priced as it is entered and saved
    by the underwriter. A refusal shows as an error toast, and the Import can run again
    once its run is answered either way. Nothing is priced on the server for the Import,
    no credential reaches the browser, and nothing is written to disk.

## Edge cases and invariants

- The workbench routes are under `/api/`, so the session-cookie check applies, and they are
  included with the feature routers, before the `/api` 404 guard and the SPA catch-all.
- Nothing is cached: each request reads `haute.toml` and the form from disk, so a change to
  either reaches the next request, and a server never serves a stale form after a branch
  switch.
- A disabled workbench changes nothing in the editor: the store is never set, no fetch is
  made, and the palette offers the Quote Input and the Quote Response. A workbench node the
  pipeline already has is refused wherever it runs, naming the node (`read_project_form`), a
  preview reporting it at the node as the configuration error it is.
- The form folder resolves inside the project root: a `workbench` folder, or a file in it,
  that is a symlink or junction to somewhere outside the project is refused, so the
  workbench never reads or writes a file outside it; a save and a workbench `haute init`
  also hold every path they write or delete to `ordinary_path_problem`, so a junction
  inside the project, at `workbench/schema/` say, is refused too and neither its target nor
  anything else is written.
- A setting at its default is left out of its file: `"required": false` written by hand
  reads as not required and is gone after the next save, so a file has one spelling as
  Haute writes it. The defaults are the folder format's (`version` 1): a release of Haute
  that changed one would read every folder differently, so it takes a new `version`.
- A table's and a column's name is its identity (READ-23): a rename in the editor changes
  every reference to it in the form and its sample values; one by hand in a schema file
  changes the name alone, so the references to the old name are unresolved until they are
  changed too; and to the quote store a rename is a column removed, which it keeps with the
  values saved in it, and one added. A reference
  written to a name the schema does not hold is kept as written,
  shown in the editor as a component's or condition's missing column, written back as it
  was, and refused by `haute app build` and deploy; a column later named so resolves it at
  the next read. Nothing resolves a reference through an old name.
- A sheet's file name follows its title: a retitle that changes the name moves both of the
  sheet's files and its entry in the index, and the sheet keeps its id. Two sheets whose
  titles give one name cannot both be saved.
- Two branches each adding a component to one sheet give them ids of four random
  characters each, so a merge that keeps both rarely meets two of one id; when it does,
  the read refuses the form naming the id, as a merge that copies a component by hand is
  refused.
- A table's files are named by its name in lower case, which no other table's name shares
  (names are unique whatever their case), and the index keeps the name as spelled: a
  rename that changes only the case changes the index entry and no file's name, and a
  read refuses a file whose name on disk is not in lower case, on every platform alike.
  Sheet names are lower case already.
- A sample's rows keep their places: an empty row stays, since `sample_quote` numbers an
  index column by place and `preset_rows` fills a column's preset values into the rows
  holding nothing there in order, so taking a row out would renumber or move the rows
  after it. Each row's values are written in the table's column order whatever order they
  were typed in, so two saves of the same values are the same bytes; only a table whose
  sample holds no rows at all has no file. A value under a column name its table does not
  hold is kept under an unresolved id and written back as it was; the sample's readers
  iterate the schema's columns, so nothing prices it, as a value under a column dropped
  was never priced. A column that takes the name since takes the value at the next
  read, as a reference does; a row holding that column's own value too would hold the
  name twice, which the save refuses, naming the row.
- Only the workbench nodes take the workbench's tables: a fetch never changes a Quote Input,
  whose connections still follow a rename by position as `migrateApiInputEdges` allows.
- A fetch changes no node: the workbench nodes' ports follow the newest fetch at once, and
  only their connections to a table it no longer has are removed, outside the undo history,
  so an undo brings back no tables, and a connection it brings back is removed again.
- A fetch that completes while the document is read-only removes nothing until the document
  can change; one that completes while a submodel is open holds the submodel's connections,
  and the top level's when it shows again.
- An empty `tables` list is a valid answer, and so is one whose tables have no columns yet:
  the Workbench Input has no ports, and `workbench_table_labels` and `workbench_table_frames`
  refuse to make any, each saying what to add.
- A Workbench Input's sample is read whole whatever a reader asks of it, so every reader finds
  the same misfit; resolving its points reads the tables alone and never does. A missing or
  `None` part reads as in a request: under a `pl.List` the table has no rows, and under a
  `pl.Struct` the fields under it are null while the row and its other values stay.
- A Workbench Input's table point is never built or cleared; the input cache, its routes and
  the Quote Input's snapshots are as they are without it.
- A Workbench Input inside a submodel definition takes the tables a top-level one does, from
  the server where it runs and from the store in the editor; its connections are held in the
  submodel's graph while it shows, a connection through the submodel's boundary left for the
  run to refuse.
- Fetched tables and samples are compared as JSON with object keys sorted, so a refetch that
  brings the same raises no node-data epoch.
- No workbench node holds its tables, so the history never holds them: an undo or a redo
  changes no port, and a connection it puts back to a table the newest fetch lacks is removed
  again at once.
- A Workbench Output's connections are bound by `targetHandle`, never by position or input
  name: reordering its tables moves no connection, and an upstream rename leaves its bindings
  as they are.
- A fetch never changes a Quote Input's or a Quote Response's connections.
- An empty `response_tables` list is a valid answer: the Workbench Output has no ports, and
  running it fails.
- The one-row tables' rows are put side by side only once each has been shown to hold exactly
  one row, so no row is paired by position with another quote's.
- `haute init` re-run in a workbench project and answered for automated pricing writes a
  `haute.toml` without the table and leaves the form folder and `connections.toml` in place;
  re-run in an automated project with `--workbench` it writes the table, the blank form
  folder and `connections.toml`, leaves `rating/main.py` as it was and names the nodes to
  replace.
- The form's revision is the hash of its folder's files, each path and its bytes: a hand
  edit that changes only whitespace is a change, since the view read other bytes, as is a
  file added to the folder or taken out of it, and a save that writes the same files has
  the same revision.
- The form is read once per store life, so unsaved edits and history survive switching
  views; a reload is explicit (the stale banner's Reload, or Try again after a failed read).
- A save queues behind the one running and writes the form as it stands then, quoting the
  revision the previous save gave, so two quick saves never race on the file; a sync
  queues the same way, so it never reads the file from before a save in flight and takes
  it for another branch's.
- A form save checks the file's revision, writes it and captures it under the repository's
  lock (`repository_mutation`), which a branch switch holds too, so no switch lands between
  the check and the capture.
- A form save on the ledger is the pipeline save's capture: no repository, no capture; no
  working branch chosen, or a failed capture, is a warning on a 200, the file written and
  named in `uncaptured`; the file is tracked from its
  first captured save, so a milestone's sweep takes a hand edit to it.
- A save saves the form only while it holds unsaved edits: a save
  or a milestone from the pipeline editor, the form as saved, makes no form request and
  no form toast. A form save refused, as stale or failed, saves no pipeline and refuses
  the milestone, as a refused pipeline save refuses the milestone: the pipeline is never
  saved over a form the view does not show. A save of a document that cannot be
  saved, or one asked for during the assistant's turn,
  is refused before the form is saved, with the pipeline save's reason, so the form is
  never saved ahead of a pipeline that is not; the fence is read as the save runs, not
  as it was asked for, since a save may have waited its turn, and again after each wait
  within it, so a fence that closes while the form is being saved or the tables fetched
  refuses the rest of the save (the form then saved, the pipeline not, until the next
  Save).
- Project saves take turns: a second save asked for while one runs waits for it, then saves
  the project as it stands.
- A save saves the form before the pipeline and fetches the tables in between, holding the
  workbench nodes' connections to them, so the pipeline it records runs on the form it
  records and connects only to tables it has; when the tables cannot be fetched, no
  pipeline is saved and no milestone asked for.
- Discard on a switch drops the form's unsaved edits only once the switch has succeeded,
  by reading the file again then; the form store itself never drops a dirty form on a
  document adoption.
- A form save runs under the pipeline save's lock: of two saves quoting one revision, the
  second reads the first's and is refused; the ledger capture never races a pipeline
  save's on the git index.
- The editor's navigation guards (a move, a switch, an archive, a delete) read the form's
  unsaved edits through the workbench store's `formDirty`, mirrored by the form store, so
  a form edited and not saved is asked about as the canvas is.
- An answer to a Preview pricing is published only while it is the pricing asked for last
  and the view's pricer is the one it ran with: Clear and leaving the view drop it.
- Fit clamps through `setZoom`: a sheet too wide to fit at the minimum fits at the minimum.
- A sync adopts a changed file only while the form is as saved, and drops the history, since
  an undo would bring the other branch's form back; with unsaved edits it marks the form
  stale, and the save that would overwrite the file is refused as before.
- The pipeline's document, its live sync and its history go on while the view shows; only
  its keyboard and React Flow's document-level keys are fenced.
- Fields are held by table and column name, and a rename in the editor changes them with
  it, so a renamed column stays on the sheet; a column or table removed from the schema is dropped from the fields that
  showed it, and a field whose column is gone otherwise is shown as missing and reported.
- A Chart's `category` is held as a field is: removing its column or its table sets it to
  null, numbering the rows again, and a change that leaves it out of line (its table moved
  between one row and many, or keyed otherwise) is reported by `widgetProblems`, the rows
  numbered meanwhile.
- A Chart takes nothing typed: `visibility`, `sheetVisibility` and `neverShown` never
  count its fields, so a column only Charts plot is never hidden and a condition on it
  never holds, and a value only a hidden Table or Collection takes is left out of the quote
  and plotted as a gap by a Chart that shows.
- A Chart plots the values the sheet's components are given: building a new quote's
  defaults, editor Preview the form's sample, and the underwriter app its quote. It holds
  no values of its own, and nothing it draws reaches the form, the sample or the quote.
- A Chart's runtime is imported only from `ChartBody`, beneath the lazy workbench view, so
  the startup bundle never preloads `vendor-charts`; registering Pie grows that chunk, which
  the bundle gate caps.
- A Heading holds no values: it has no `fields` in the file, `showsFields` is false for it,
  so `shownFields` gives it none and no field operation reaches it, and `visibility`,
  `sheetVisibility` and `neverShown` count nothing of it, while it hides by its own
  `show_when`, its section's and its sheet's as any component does. Its text and description are kept as
  typed; only `widgetProblems` and `HeadingBody`, to tell whether it has text or a
  description, and `widgetName` read them stripped of the spaces around them. Its
  description is its text's: with no text a Heading is the problem it is however its
  description reads, and its description is not drawn.
- A section holds its components: every operation that adds one to a section or moves one
  into it or within it keeps it inside the section (`keptInside`), never across a border,
  and a resize past the bottom, or a component taller than the section it is put in, grows
  the section to hold it (`holdWidget`), so the form the view holds always fits `Section`'s
  validator, between any two pointer moves
  too, and a save from the middle of a gesture is a form like any other. A section never
  shrinks of its own accord: only its edge, its height field and Fit set its height, never
  below `leastSectionHeight`. Its components' places are measured from its top-left
  corner, so moving or resizing a section moves nothing in the form but its own height,
  and moving one moves nothing but the order of the sheet's sections. A sheet holds its
  components across in the same way: every such operation keeps one inside the sheet's
  width (`keptInside`), and a resize past its right edge, or a component wider than the
  sheet, widens it (`holdWidget`), so the form always fits `Page`'s validator too. A sheet
  never narrows of its own accord: only its width field sets its width, never below
  `leastSheetWidth`.
- A component dragged is placed from the form as pressed on every move, so the sections
  above the one it lands in keep the heights they had and it stays under the pointer;
  the section it left keeps its height.
- The components are drawn in `readingOrder` within each section, section by section, so
  the page holds them as they sit, while
  each one's `z-index` is its place in the form's order: a move changes what a screen reader
  reads first and where Tab goes next, never what covers what. A component moved past
  another in the page keeps the keyboard's focus, since React gives the focus back to an
  element it moves within a commit.
- The view store is read against the form: a `pageId` the form no longer has reads as the
  first sheet, and a `selectedId` or a `sectionId` the form no longer has as no
  selection. In Preview a
  `pageId` naming a hidden sheet reads as the first sheet that shows, and is kept, so the
  sheet chosen shows again once its conditions hold.
- A press that does not move records nothing; the tracker's listeners are removed on
  release, pointer cancel included.
- The last sheet cannot be removed: `removePage` refuses it and the tabs offer no cross
  for it. Nor can a sheet's last section: `removeSection` refuses it, its header's Delete
  does nothing and its panel's Delete section is disabled.
- In Preview nothing moves under a pressed pointer: `useHeldWhilePressed` keeps the
  sheet showing and the sections and components drawn when the press began, the values in
  them live, and lets them go a turn after the press ends, after the click a release makes.
  A press ends on its release or cancel, on a context menu, which may take the release, or
  as the window loses the focus, never as a field inside it blurs. A press that begins
  outside the viewport, or of any but the primary button, holds nothing.
- `useKeptPlace` scrolls only between two draws of one sheet at one zoom in Preview, by
  the anchor's move times the zoom, from the scroll position recorded before the draw; a
  sheet switched, a zoom changed or an anchor that is no longer drawn scrolls nothing.
- The sample's values are text or a tick as typed; nothing on the client types them, so
  the posted form always fits `FormSpec` and the server's rules decide what a value is.
- `pricingBasis` is memoised per form object and covers the whole schema, the columns the
  sample leaves out and the sample alone, but for a sample that changes a version, that and the
  sheets: a move, a resize, a rename of a sheet or a component
  changes nothing in a new quote's, while a column renamed or retyped, hidden or not (the server
  declares one left out too, its value aside), and a condition, a field or a value
  that leaves a column out or no longer does do. Preview's basis is the same of the quote.
- What shows is decided by hiding alone (item 32): a condition's value is read as typed,
  and the only thing that changes between rounds is which components show, which only
  shrinks, so a condition that fails stays failed, the rounds end, and the answer does
  not depend on the order of sheets, sections, components or conditions. A many-row
  table's rows and their values are read as typed, hidden or not (`_typed_rows`), so the
  rows passing a condition's tests, their number and their total are the same each round,
  and a group, `all`, `any` or at least a number of conditions that only fail
  more, only fails more; no `none`, `at most` or `exactly` match exists, which would not. A sheet's or a
  section's own column inside it shows it while its value passes (it was shown when the
  rounds began) and hides it otherwise, which `neverShown` reports, since nothing could
  show it again; so does a field whose conditions test its own column.
- A value is left out where the server makes the quote and nowhere else: the
  sample in the form and the quote in the preview store keep every value as typed, so
  showing a column again brings its values back, and an undo restores a hidden value as
  any other. A column on no component is never hidden, as before conditions; a condition
  on one never holds, since no component that shows has it.
- `sheetVisibility` and `visibility` are one rule in two languages, as `readTypedNumber`
  and `_typed` are: each test file reads the cases in
  `frontend/src/utils/__tests__/fixtures/sheetVisibility.json` (forms, values, and what
  must show and be hidden) and holds its own side to them, so a change to either must
  change the cases and pass both.
- One pricing runs at a time, and a pricing never writes into the store after the pricer
  it ran with was replaced or cleared.
- Three sets of values, each with one home: Build draws a new quote's defaults, held
  nowhere; editor Preview's sample is the form's (`sample`, saved with it, undone as any
  edit of the form is); and the underwriter app's quote is the preview store's alone,
  never in the form and never on an undo stack. A column removed from the schema leaves
  its values in the sample or the quote unread, since `quoteProblems` and the server read
  the schema's columns, not the values' keys.
- `rowFilled` and `filled` mirror the server's `_record` and `holds_typed`: a row counts when
  any column but a numbered index holds a tick or text other than blank, a typed index's
  value and an index of values' value counting, so a grid's filled rows are the typed rows
  the pricing answers with, in order; what trims rows goes by `rowHolds` or `cellSaid`, for
  which an unticked box counts too, as one can be all a row of an MTA's policy shows;
  an input table's numbered index is the grid's row
  number, a typed one the value typed and one of values its row's value; a table of
  outputs alone's index is never the grid's: `FieldGrid` shows
  the value its lined-up answer row holds (`linedUpOutputs`, `answeredOutputs`), a dash
  before a price or without one.
- `frontend/src/utils/sheetRowAlignment.ts` provides `inputRowLayout`: a display row maps
  to each input table's original row number, retaining the first table's order and appending
  unmatched indexes from later tables. Indexes compare in their column type. Blank rows
  match only blank rows by occurrence; duplicate indexes use separate slots. Tables
  of different grains retain independent row maps (the component checks flag that invalid
  combination). Tables and Charts read through this map, and `linedUpOutputs` maps each
  table's matched output rows through it too, after matching the original input rows to
  the pricing sample. An output-only table uses the first compatible input table with a
  source on each display row, so a key found only in a later input table still gets its output.
  Grid edits update the mapped source row; a missing source creates
  a row carrying the displayed index. Insertion and deletion affect the mapped rows of
  every input table shown, without rewriting unrelated rows.
  Tests cover reversed and partially overlapping typed keys, numeric equivalence, blank
  and duplicate indexes, and editing/deleting the correct rows through the rendered grid.
- `presetRows` and `preset_rows` are one rule in two languages, as `sheetVisibility` and
  `visibility` are: each test file holds its own side to the cases in
  `frontend/src/utils/__tests__/fixtures/presetRows.json` (a table, its rows, and the rows
  read), and every reader of a table's values on either side reads them through it, so a
  grid's rows are the rows the pricing answers with.
- An input table's output rows are matched to its own typed rows by its index's value
  alone, the row's number, its typed value or its value, which `output_misfit` has held
  filled and unique before the price is kept. A table of outputs alone's rows are matched
  to another table's by its index's value as the server typed it, compared as text; a
  value missing or null on either side matches nothing. A price for
  other values is shown dimmed on every row, and may line up with the grid differently
  until the next pricing.
- `cellProblem` is stricter than the server in one place: a fraction in a whole-number
  column is a problem here, where the server would keep the float for the pipeline to
  refuse. `readTypedNumber` reads what the server reads, by the one grammar for a typed
  number (specs/frontend-shared high-level, "Typed numbers": a sign and a currency sign,
  digits grouped in threes by commas or by spaces, a point as the only decimal mark, an
  exponent, finite; `1e999` and `1,5` are text to both), and nothing else: the server
  applies the same rule (`haute._typed_numbers`, through `_typed` in
  `src/haute/_workbench_tables.py`), so neither reads what Python's `float` would and the
  other refuses (an underscore, a digit outside ASCII), and both trim the same characters
  (`TYPED_SPACES`). A Show when's tests read an Integer's numbers through `readTypedWhole`,
  as `_typed` reads them, digits alone exactly however large; a cell's problems and a
  Chart's values read them through `readTypedNumber`. A params file's number is read as
  the same text typed into a cell of its column, thousands separators included, and one
  its column does not hold is refused naming the column's type as the form names it
  ("which an Integer column does not hold").
- `columnNameProblem` holds a column's name to the server's `is_frame_label`, an ASCII
  identifier that is not a Python keyword, so a keyword is refused in the schema editor
  before the tables route refuses it; the Workbench Output's panel judges a table's name
  with the document's reserved labels, as the Workbench Input's does.

## Error handling

- The quote store's errors are `WorkbenchError`s (`src/haute/_quote_store/_store.py`), so a
  route answers them as the workbench's, and none names a connection URL, a server or a
  database: `QuoteStoreMismatchError` (`quote_store_mismatch`) refuses a catalogue that
  differs from the tables the store derives, or a sign-in lacking a privilege the store
  needs (each difference named, with what resolves it), in every environment alike, for the
  misfits of the tables one use needs (`store_mismatch`); it refuses that use alone, never
  stopping the app, and `QuoteStoreClosedError` (`src/haute/_workbench_app_store.py`)
  carries it, or a `QuoteStoreEnvironmentError`, to each route it refuses (503);
  `QuoteNotFoundError` (`quote_not_found`) names the quote; `StaleQuoteError`
  (`stale_quote`) names who changed the quote since the version the change named, what they
  did and when, and nothing is written; `QuoteLockedError` (`quote_locked`) refuses a change
  a quote does not take as it stands, saying what would let it: a save or change to an
  archived quote (restore it), a save to a final one (reopen it, giving a reason), a save,
  a reopening or an archiving of a bound or an actioned one (undo that, giving a reason),
  restoring one not archived, resting on one undone since or whose reference another quote has now,
  making anything under that reference of one, naming the other, restoring at once two that had it
  one after the other, reopening one neither final, declined nor not taken up, binding one not
  final, actioning a quote that is no change, undoing one neither bound nor actioned, marking
  final one final already or a change, amending a draft, a change at quote or actioned, a bound
  quote the policy no longer stands at or bound longer ago than the form's `amend_days`, the policy
  dates of one whose next term is bound, or either in a way that leaves no price to give it or keep
  (a final one to what it could not be marked final with), a second option of a term bound, an alternative
  made once one is, a change or a renewal of any but the policy's current version, naming it,
  a change of a policy cancelled or of a quote not bound, anything but a renewal of a
  cancellation, and an Undo a change or a renewal
  rests on, naming that; `QuoteOutOfDateError` (`quote_out_of_date`), one of them, refuses
  pricing, saving, actioning, exporting or making an alternative of a change that would undo
  another made since, naming that;
  `QuoteNotReadyError` (`quote_not_ready`) refuses marking final a quote not priced, or
  priced on another release, naming it, or one failing a check of its form, what each
  asks for said in `failing`, actioning or exporting a change alike, making one whose date,
  reason or fee fails its check, making, pricing or saving one of a version holding a row the
  form no longer allows, and
  binding one without its policy dates or with dates
  covering no day, and an amendment whose changed
  values break a rule of their columns or that would leave a bound quote with such
  dates; `WriteSupersededError` (`write_superseded`) answers a save, an amendment,
  a bind, an action or an undo repeated under its key after the quote moved on, naming when it landed and who changed the
  quote when; `ReferenceTakenError` (`reference_taken`, 409) refuses a new quote a reference
  holding one not archived, naming the first; `QuoteValuesError` (`quote_values_invalid`, 422)
  refuses a whole save holding values their columns' types do not, naming each cell's table,
  sheet row and column. A creation's reference missing or breaking its rules, an
  alternative's or a change's naming one, a price naming a quote that changes no policy, a reused operation key, a cursor the list did not give, a page
  size past `MAX_PAGE_SIZE`, a reopening or an undo without a reason and a SQLite older than
  3.35 are
  `QuoteStoreError`s (`quote_store_invalid`). `QuoteStoreEnvironmentError`
  (`quote_store_environment`) refuses an environment the release does not declare, naming
  those it does, a database's location given twice or not at all, or one its provider cannot
  take, naming the variables to set and never their values; on the analyst's machine an
  environment `haute.toml` does not declare, one `connections.toml` has no connection for or
  one of another provider, a server or database left empty and a sign-in variable holding
  nothing, naming the file, the key or the variable (`connected_store`); a server database
  that cannot be reached or refuses the sign-in (`src/haute/_quote_store/_store.py::reaching`,
  around every connection the app's gate and the editor's Compare open, a
  `QuoteStoreUnreachableError`, `quote_store_unreachable`), naming what places it, the host's
  variables or the connection and its variables, and none of the driver's text; and tables
  the editor cannot read (`read_store_catalogue`). A `[workbench.store.<name>]` table that is
  not one, a location or a secret's value in it, and an unknown key are
  `WorkbenchConfigError`s, each naming the key and where it belongs, as is a `connections.toml`
  that cannot be read or holds a secret's value, `managed-identity` or an unknown key
  (`ConnectionsError`). A `haute.toml` declaring no `[workbench.store.<name>]` table at all
  reads as settings, and is refused where a release is built: `build_release` raises
  `WorkbenchAppError` saying to declare one for each database the app keeps its quotes in,
  which `haute app build` prints as its error, exiting 1.
- `WorkbenchConfigError` and `WorkbenchFormError` are `WorkbenchError`s; the failure answers
  (`haute._failure_answers`) answer any `WorkbenchError` as 409 with its message, logged as a warning. The message names
  the key or the file and says what to set; the path is kept in the error's context for the
  log. `WorkbenchConfigError` is also a `ConfigError`, so a caller that reads `haute.toml` for
  another purpose and catches `ConfigError` catches it too.
- `read_form_document` (the folder module) raises `WorkbenchFormError`, its message naming
  the folder as the status names it and the file from the folder: for a folder that does
  not exist ("<folder> does not exist: restore it from version history (a project starts
  its workbench with haute init --workbench)"), a folder without `form.json`, an index
  whose `version` is not 2 ("<folder>/form.json is version 1: this Haute reads version 2,
  which keeps each component in components/"), a file the index names or a component a
  sheet places that is missing, a file in the folder neither names ("<file> is not part
  of the form: list it in form.json or remove it"), a component file no sheet places
  ("<file> is placed on no sheet: place it in a sheet's section or remove it"), a
  component placed twice, on one sheet or two, or two placed whose names differ only in
  case ("<component> is placed in <sheet file>, section <title>, and in <sheet file>,
  section <title>: a component sits in one place"), a name the index gives twice or two
  it gives that differ only in case, a table or column name that is not an identifier, a
  file whose name on disk is not its name in lower case, a sample file for a table the
  schema does not hold or for a table with no inputs ("<file> is the sample of no input table:
  rename it after its table or remove it"); for a file that cannot be read (chaining the `OSError`), is not
  UTF-8 text (chaining the `UnicodeDecodeError`), is not JSON or holds a key twice
  (chaining the `JSONDecodeError`, or raised with the key), or does not fit its file model
  (chaining pydantic's `ValidationError`, its first error in the message with the file and
  the place); for a table's file naming two columns alike whatever their case, in one
  block or across both, an output holding a setting of `INPUT_ONLY`
  ("<table>.<column> is an output and holds <setting>, which only an input takes"),
  `_check_keys`' refusals ("<table> has many rows, so it needs one index",
  "<table>.<column> is an index, which only a many-row table has", "<table>.<column> is an
  index among the outputs, which only a table of outputs alone holds its index among",
  "<table>.<column> is an index among the inputs of a table of outputs alone, whose index
  is among its outputs", "<table>.<column> is the index, which is never a key",
  "<table>.<column> is a key, which only an output of a table of outputs alone with many
  rows can be"),
  a setting on `quote_details` that is
  Haute's, a sample file holding no rows; for a folder that changed each
  of the three times it was read ("<folder> changed while it was being read: try again");
  and for a `FormSpec` the files build that does not fit it (its first error, as before). A section a component
  reaches below, or a sheet one reaches past, is grown to hold it before `FormSpec` is
  checked (`_grown_to_hold`), when its height or width is a whole number above 0 and the
  component's place is whole numbers, and said; anything else wrong there is left to the
  shape's errors. A sample cell is text or a tick, strictly (`Cell`): a number or a null
  does not fit.
- `folder_files` raises `FormFolderNameError` (a `WorkbenchFormError`) before anything is written
  when the form holds names the folder cannot hold, listing each: two tables of one name
  whatever their case, two columns of one name in a table, two components of one name
  whatever their case, a table, column or component name that is not an identifier, a
  table name, a sheet's file name or a component name Windows keeps (`con`, `prn`, `aux`,
  `nul`, `com1` to `com9`, `lpt1` to `lpt9`, whatever their case), a sheet title that gives
  no name or another sheet's, a file whose full path would pass 240 characters, an output
  column holding a rule only an input column takes (`INPUT_ONLY`, every rule but
  Required), and sample rows of a table that is no input; `put_workbench_form` answers it 422 with each place and reason, answers
  422 too files that would not read back as a form ("its files would not read back
  as a form: " and the read's message), and answers 409, with the read's message, a
  folder holding a file its index and sheets do not name. `haute app build` and deploy
  raise on unresolved references (a name the schema does not hold) through
  `unresolved_references`, which lists each
  one's file and place and names it as the files spell it, a table by its name and a
  column as `table.column`.
- `get_workbench_tables` raises `HTTPException` 404 while the workbench is not enabled, and
  answers a `WorkbenchTablesError` through `contract_error_refusal`, the structured
  422; the request client retries a 5xx like any idempotent request before the store sees
  the failure. `put_workbench_form` answers an `OSError` from a staged write or delete as 409 naming
  the file ("<form> could not be written: <reason>"), every staged file rolled back first,
  as the pipeline's write routes answer one.
- `fetchWorkbenchStatus` and `fetchWorkbenchTables` throw `ApiError` or a contract error like
  any typed request; the store turns either into one error toast.
- `_save_form` raises `StaleDocumentRevisionError` (`haute.routes._save_pipeline`) with a
  message of its own; `put_workbench_form` answers it as the pipeline save does, 409 with
  `"<code>: <message>"`, logged as a warning with both revisions. A body that is not a
  form is FastAPI's 422.
- `capture_save_in_ledger` degrades a failed capture to a warning and a missing identity
  to `identity_required`, as for the pipeline save, and `put_workbench_form` answers 200
  with them; nothing in the capture fails the save. `sync` reports a read that failed in
  one error toast and leaves the form as it is.
- A save whose capture was skipped or failed names the form's file in `uncaptured`;
  `reportSaveCapture` keeps it, and `POST /api/git/capture` takes it once an identity is
  set or at the next Save, the form not written again.
- A project save whose fetch of the tables failed (the store's one toast says why), or whose
  `holdConnections` answers false, toasts "The pipeline was not saved: the workbench's
  tables could not be read." and saves no pipeline.
- `fetchWorkbenchForm` and `saveWorkbenchForm` throw `ApiError` or a contract error like
  any typed request; the form store shows a read failure in the view (`loadError`) and a
  save failure as one error toast, telling a stale refusal by the detail's code.
- The preview store's `priceNow` turns a failed pricing into "Pricing failed: " and the
  reason, never a toast; a quote that breaks a rule (Required, a range, the allowed values) is priced all the same,
  and one holding a value its column's type cannot take fails as any pricing does.
- `priceWorkbenchSample` rejects with an `Error` naming the reason: no Workbench Output, no
  Workbench Input anywhere in the document (naming the Quote Input to replace when it has one),
  the failing node's error, or the server's reason for a failed request (`apiErrorMessage`); the
  pricing store keeps it as `error` and the toolbar shows it.
- The pure operations fail loud on a caller's mistake: `removePage` on the last sheet,
  `removeSection` on a sheet's last section ("A sheet's last section cannot be removed"),
  `moveSection` to or from a place the sheet does not have,
  `updateWidget` giving another kind `rows` or another of a Table's options ("Only a Table
  has <key>"), `columns` or another of a Collection's options ("Only a Collection has
  <key>"), a Chart's options ("Only a
  Chart has <key>") or a Heading's `text`, `description` or options ("Only a Heading has <key>"), giving a
  Heading a `title` or `fields` ("A Heading has no <key>"), `toggleField` and `moveInOrder`
  on a Heading or a Text Box ("A Heading shows no fields"), `setTextBoxField` on another
  kind ("Only a Text Box takes one column of its own"), `addSpacer` and `removeSpacer` on another
  kind ("Only a Collection has spacers"), `removeSpacer` at a place in the order holding a
  field ("No spacer is at <place>"), and any operation naming
  a sheet, a section or a component the form does not have, each throw an `Error` naming
  it. A section's height that is not a safe whole number is no mistake of that kind:
  `setSectionHeight` leaves the form as it is, and the panel's field refuses it first.
- A condition is never an error: one that does not fit never holds, `visibility` and
  `sheetVisibility` raise nothing for it, and the view reports it as a problem.
- Nor is a Chart's problem: `sheetChartData` raises nothing for a field it cannot plot,
  leaving it out. `ChartBody` turns a runtime that fails to load, or options ECharts
  refuses, into an alert in the Chart's place naming the reason, until options set
  cleanly; the rest of the sheet is drawn as ever. Nor is a Heading with no text, which
  `widgetProblems` reports. Only a
  `show_when` outside the form's shape fails, as `read_form_document`'s
  `WorkbenchFormError` or a body FastAPI refuses.
- `validate_singleton_groups` raises `ValueError` naming the group and how many it found;
  save answers it as a 400 and `resolve_config` lets it propagate. The assistant's
  operations raise `OpValidationError` for a Workbench Input they may not author.
- `WorkbenchTablesError` (`src/haute/_workbench_tables.py`, `error_code`
  `workbench_tables_invalid`, one of `PUBLIC_CONTRACT_ERROR_TYPES`) is a workbench node's
  tables the pipeline cannot take: tables not as the workbench gives them ("The <node>'s
  tables are not as the workbench gives them (<where>: <what>).", the spot from pydantic's
  first error, which only a node built without them or a bundle not of Haute's making
  holds), a name that cannot be a port's
  or a frame column's, or a name used twice, across tables whatever its case. The tables
  route answers it 422 through `contract_error_refusal`, and a preview's worker
  answers it 422 as it answers any public contract error. `WorkbenchInputError`
  (`src/haute/_workbench_input.py`, `error_code` `workbench_input_invalid`, listed in
  `PUBLIC_CONTRACT_ERROR_TYPES` itself, since a preview's worker reports an error by its
  exact class), its subclass, is a Workbench Input with no tables, or with tables that have
  no columns yet, a sample or a request that does not fit, and a request of other than one
  quote; `api_input_table_labels` turns a `WorkbenchTablesError`
  into `NodeDataPointInvalidError`, an error row in the cache report, and deploy's
  `_workbench_tables` into a `ValueError` naming the node.
- `WorkbenchOutputError`, an `ExecutionError` with no public error code, carries every
  failure of a Workbench Output's run: no tables, a connection on a port that is none of its
  tables or on a port another connection has, and a connected one-row table without exactly
  one row. A table nothing is connected to, a column its frame lacks and a column whose dtype
  does not fit are filled with nulls and raise nothing. It names the table. A
  preview shows it on the node, `run()` and `score()` raise it, and a deployed pipeline answers
  it as its other internal errors, a 500 carrying the message. Tables the pipeline cannot
  take raise `WorkbenchTablesError` from `parse_workbench_tables`, and tables that have no
  columns yet `WorkbenchOutputError`, saying what to add.
- The assistant's operations raise `OpValidationError` for a Workbench Output they may not
  author, as for a Workbench Input.
- `reject_removed_config_keys` (`src/haute/_config_validation.py`) raises `ConfigError` for a
  Workbench Output config holding the removed `mapping` (its
  `src/haute/_config_validation.py::REMOVED_CONFIG_KEYS` row, carrying `removed_config_keys`), so `load_node_config` refuses it where the standalone
  runner reads the sidecar, which checks no undeclared key, as well as in parsing and save.
- The settings parse (`haute._project_settings`) raises `ProjectSettingsError` for a key under
  `[workbench]`, `[workbench.app]` or an environment's table that it cannot hold, as for any
  unknown `haute.toml` key, and for a retired, location or secret key in the words
  `refused_workbench_key` and `refused_store_key` give, for every reader of the file.
- `ImportRefusedError` and `ImportSourceError` (`src/haute/_workbench_import.py`) are
  `WorkbenchError`s each Import route answers itself: a refusal 422 with its message
  wherever it runs; a source's own failure 422 with the driver's or the API's words in the
  editor and `haute app serve`, and in a hosted app an incident, its words logged and the
  answer 502 naming the incident alone. A credential is never in a message: the sources
  keep their sign-in, headers and token out of their `repr`, and an API's failure names
  its status, never its body.
- `ExportRefusedError` and `StaleExportError` (`src/haute/_workbench_export.py`) are
  `WorkbenchError`s the export route answers itself, 422 and 409, each with its message;
  openpyxl's `IllegalCharacterError` is caught where a cell's text is set and raised as an
  `ExportRefusedError` naming the field, and no other openpyxl error is caught. Text or a
  label longer than `CELL_TEXT_LIMIT` (32,767 characters) is refused the same way before it
  is set, since openpyxl would cut it silently.

## Testing

- An Export to an Excel workbook of cells (WB-11's first format):
  `tests/test_workbench_export.py` covers the workbook read back with openpyxl (each
  sheet in the order first given, an input as typed, an output as priced, a date as a date
  shown `yyyy-mm-dd`, a tick as a boolean, a hidden input's cell and a store-only
  column's empty, the stand-in identity in `quote_details`), text starting `=` or `#N/A`
  kept as text in the sheet's XML (no `<f>`, an inline string), a column's name written
  to its label cell as text, whatever label it has, a cell's own label written there in
  its place (`=` and all), a blank one the name still, and one Excel cannot hold refused
  naming the Export's settings, a cell's empty text written for a value that is none or
  blank text, as text (`=` and all), a 0, a filled value and a cell with no empty text
  left as they are, a block column's empty text written down its column alone, one Excel
  cannot hold refused naming the Export's settings, an empty text on a True/false column
  a problem named as the view names it, a block column's own label heading it over
  labels and over names and not written under none, a block's header of labels (`=` and
  all, a name made readable while it has no label), names or none over its rows in its
  own order of columns, each
  row's outputs those of the priced row of its index whatever their order, a table with
  a row for each value writing every value's row in their order, a one-row table's block
  and one of outputs alone, a table with no rows writing its header alone, a
  block whose rows run past the last row refused and one ending on it written, each
  `number_format` rule, a Raw workbook's numbers, a cell's and a block's, in General and a
  date still `yyyy-mm-dd`, each of its `dates` raw and formatted, a True/false cell's and a block's True/False text written as
  text (true, false and an empty box its False text, a blank text an empty cell, a block's
  other columns as they were, a cell without it TRUE or FALSE), a character Excel cannot
  hold in it refused naming the Export's settings,
  each of `cells_problems` refused with the view's words, a block's among them, True/False
  text on a column that is not True/false and on a block with none among them, and a
  block above, beside or on another sheet from what else is written left alone, an address or sheet name at
  Excel's limits, a sample not the form's refused 409, an Export not of cells or an id no
  component has refused 422, a whole number past 2**53 - 1 written as its digits, a
  value not of its column's type, a control character, and text or a label one character
  past `CELL_TEXT_LIMIT` each refused naming the field (text at the limit written whole), and the file name's `{name}`s and the characters it
  writes `_`; the route through the test client, its media type and its
  `Content-Disposition` with a name outside ASCII, and Preview's `validation_passed`
  through it: true for a sample and a price passing every check, a rule of an input the
  sheets hide among them, false for a required input left empty, for a validation the
  price fails and for one a many-row table's priced row fails, in a cell, a cell and a
  block with True/False text and the file name, the other details the store keeps alone
  still empty; a sample holding a default alone, which is no typing, checked on that
  default as its sheets hold it; a value not of its type in a column no cell writes
  refused naming it; and a range on a Text and on a Date column failing its check, the
  workbook answered. `tests/test_workbench_checks.py` holds `preview_export` to every
  case of `quoteChecks.json`, the workbook saying of each what its checks come to.
  `tests/test_workbench_folder.py` covers
  an Export of cells written to and read from its file, `field` as `table.column`, its
  `label_cell` kept, its `label` kept and left out of the file while empty, its
  `empty_text` so too and one of spaces alone kept as typed, a block's `column_texts`
  kept and left out of the file while it has none, texts for a column the block does
  not hold, twice for one column or both blank refused, a block writing a column twice
  taking its one entry, a cell's and a
  block's `true_false` kept and left out of the file while
  None, its blocks as the form holds them, a
  column the schema does not hold, and a block's table or column, kept as written and
  named, and an Export of cells with
  tables refused as the form reads it. `frontend/src/utils/__tests__/workbenchForm.test.ts`
  covers `setExcelLayout` both ways, `setExportFormat` from cells, `addExportCell`'s
  address and label address under the last, `updateExportCell`, `removeExportCell`,
  `addExportBlock`, `updateExportBlock`, `removeExportBlock`, `addBlockColumn`,
  `moveBlockColumn` and `removeBlockColumn`, `blockColumnText` and `setBlockColumnText`
  (a text set, changed and cleared, its entry gone once both are blank, a column taken
  out taking its texts, a column renamed keeping them, and one renamed onto a name the
  block still holds for a column the schema has lost keeping its own over that name's,
  or having that name's while it has none), `setExportCellTrueFalse`,
  `setExportBlockTrueFalse`, `cellsBySheet`, `cellSheets` and `groupExportCells` (a form interleaving sheets, a sheet named in two cases written under its first spelling, its tables' too), `placeExportCell` (within a sheet, into another, a sheet emptied, the order written grouped), `addExportCellTo` (under a sheet's last cell and its label, on a sheet with none), `renameExportSheet` (its cells and tables, whatever their case), `cellClashes` (a cell over a cell, a label over a cell or a label, a sheet named in another case, a block over a cell and over a block, none for an address that is not a cell, and a clash wherever `cellsProblems` finds one), `labelAddress` and `labelPosition` (Z to AA, the last column and row, an address that is not a cell, a label typed unclean), `setExportCellColumn` taking a label away with the column it named, and True/False text away from a
  column that is not True/false, `trueFalsePreset`, a table's and a column's rename reaching the
  cells and blocks and their removal keeping them, each a problem, a copy pasted keeping
  them too, `buttonUses` counting a cell and a block, `keptUses`, and each of
  `cellsProblems`, a block's in the server's order; `frontend/src/workbench/__tests__/PropertiesPanel.test.tsx` covers the
  Layout, the Cells grouped by sheet, a sheet closed and opened, renamed and a name
  refused, Add a sheet and its cross, the rows and their summaries, a cell's settings opened
  one at a time and staying open as it moves, a cell moved by Alt+Up and Alt+Down within
  its sheet and into the next, Add a cell to a sheet and a cell's Field searched through
  `ColumnSelector`, by name and by label, Label position read from the label, a position past the
  sheet's edge disabled, a position chosen, None and Custom showing Label cell, the label
  taken along with a new address while in a position and left while Custom, Label hidden
  while Label position is None, showing the column's name until given a text of its own and
  again once cleared, When empty committed trimmed, not shown for a True/false column
  and taken away with another Field, a block column's settings opened one at a time, its
  Label showing what the Header gives it and hidden while the Header is None, its When
  empty, and no settings button on a True/false column under no header, Remove cell in
  its settings asking first and taking nothing away when cancelled, Clashes shown while two
  cells meet and gone once they part, a sheet only a table is written to refused as a name,
  passed over by Add a sheet and renamed with its table once emptied, a cell's Custom kept
  as the sheets around it change, a removed sheet forgotten as closed, Custom True/False from
  TRUE / FALSE written blank, a missing column's row and each address taken
  in capitals, a True/false cell's True/False select and its Custom texts, none under a
  cell of another type, and the Tables rows, a block's True/False select, Add a table, a block's Header, its columns added, moved
  by Alt+Up and taken out, and a missing column's and table's rows;
  `frontend/src/workbench/__tests__/SchemaEditor.test.tsx` covers the question removing a
  column or a table an Export of cells writes asks, saying it keeps it, and the Export
  keeping it; `frontend/src/workbench/__tests__/WidgetBody.test.tsx` covers the Export
  pressable in Preview only while its price is current and it has no problems, in the
  app while the quote is final, disabled while building, a press downloading the file the server names, and a
  refusal shown as an error toast with the button pressable again;
  `frontend/src/api/__tests__/workbench.test.ts` covers the request's body and the file
  name read from `filename*`, then `filename`. `tests/test_workbench_app_quotes.py` covers
  the app's export of a final quote: its values and prices, the release named and the
  export recorded; a draft refused with nothing recorded; and the details the store keeps
  alone written as the store holds them (the stage, who it is with, who changed it last
  and when, the Haute version, and whether it is archived and passed its checks, as TRUE
  or FALSE and as True/False text), in a cell, a block and the file name;
  `tests/test_workbench_app_changes.py` an MTA's and a cancellation's exports holding each row of
  their policy after a release took off all it showed; and `tests/test_quote_store_kept_columns.py`
  what `stored_inputs` reads: those details typed, what the quote charges, each table's rows in its
  index's order, one whose value is no longer allowed among them, a numbered row priced though a
  release since took what was typed on it off the form, and none for a row holding kept
  values alone; and that what the history keeps of each of ten rows numbered in Text is its own.

- An Import run (WB-09's outcome): `tests/test_workbench_import.py` covers a CSV read by
  its columns' names or labels whatever their case, its byte order mark and blank rows
  dropped and its text trimmed; a workbook read from its sheet under its header row to
  its first empty row; a file Import refused with no file; each of `check_query`'s
  refusals and a query starting WITH passed; a query run on a `connections.toml` SQLite
  connection with its parameter bound to its field, and on each server the environment
  names; a parameter holding nothing refused naming the field; an MTA's database and API asked with
  what its policy holds of a field its sheets hide, and one that what is typed on it hides refused; more rows than the cap
  refused; a connection the file does not hold refused; an API's GET reaching its path
  with its parameter URL-encoded and the connection's header, its rows found at a dotted
  path, a POST sending its parameters as JSON with one object one row, an HTTP error and
  rows not where it says each said; a hosted app's connections read from their variables,
  their secrets out of their `repr`; Preview's route on a SQLite connection, a refusal and
  a file sent as base64; a SQLite source left as it was, its journal mode too, and one not there not made; an answer past its limit refused; the app's route for one who may change quotes, refused 403 to a
  reader, and a hosted app's failed source answered 502 as an incident, its words logged
  under it and not in the answer. `tests/test_workbench_app_changes.py` runs an MTA's through the
  app's route, looked up by what its policy holds and a release since hides, which a quote with the
  same on its sheets is refused. `tests/test_connections.py` covers the `databricks` and
  `http` providers, their keys and refusals. `frontend/src/utils/__tests__/sheetValues.test.ts`
  covers `landedRows` for a one-row table, Replace, Append and each kind of index's Update,
  and `replacesTyped`; `frontend/src/utils/__tests__/workbenchForm.test.ts` an API's path
  parameters, a POST's sent ones and its problems, and a lookup's problems, following a
  rename and dropped with its column; `frontend/src/workbench/__tests__/PropertiesPanel.test.tsx`
  the API's settings, Send a field, a sent field's cross and Lookup;
  `frontend/src/workbench/__tests__/WidgetBody.test.tsx` a file Import in Preview landing
  as one undo step, Replace asking first, a lookup beside its field filling the one-row
  table and none while building, the app's route on the quote open and none while it is
  read only, and a refusal shown as an error toast; and
  `frontend/src/app/__tests__/UnderwriterApp.test.tsx` an Import run through the app's route, an
  MTA's as the entry it is.

- A new quote keyed in a window (WB-32's outcome): `tests/test_quote_book.py` covers
  references one only when they are the same, case included, `café` keyed composed and
  decomposed one, `.`, `..`, `/` and a blank refused, a reference taken refused naming its
  quote, and two alternatives made at once taking two options;
  `tests/test_workbench_app_quotes.py` covers a creation under the reference keyed, another
  case another quote, a taken reference answered 409 with the quote holding it, an
  alternative taking its source's and refused naming one, a reference missing, holding `/`,
  too long or `..` refused 422 with nothing made, and a required detail left empty made and
  saved, and a reference keyed again once the quote that had it is archived, though not by that
  quote's own creation repeated, which answers it;
  `frontend/src/app/__tests__/NewQuoteWindow.test.tsx` covers the window's fields in
  the table's order, Create off until the reference fits while a required detail may stay
  empty, the reference marked once Create is pressed, the quote made over a new quote's
  defaults and taken to its address, a reference taken as keyed, case kept, and opened
  encoded, Cancel and `Escape`, no typing while the creation is unanswered, an answer
  arriving once the page moved on leaving it where it is, a reference in use refused with
  Open it, a page of an earlier release asking a reload, a lost answer sent again exactly
  as it was, after a reload too, a kept creation discarded, a renewal filled from the quote
  as it is kept without the old term's dates, a source that could not be read, one window at a
  time, Save as new, nothing for a reader, and an MTA's window and a cancellation's: the
  fields of each, the date required and within its days, the reason required, an MTA of an MTA
  dated before it, an MTA's alternative keeping its date, the content each was filled
  from named, none made of a policy holding a row whose value is no longer allowed while a
  duplicate is, one made of a policy holding a row the sheets show nothing of with nothing said of it,
  while an alternative names it, and one kept offered back as it was, and a renewal's: neither reference picked
  and Create off until one is, Continue sending its source's and taking no typing, New reference
  keyed, Continue off, naming it, once the next term has an option bound or another quote has the
  reference, no box for `is_renewal` on one, nor on an alternative of one, and one kept offered
  back as it was picked;
  `frontend/src/app/__tests__/quoteActions.test.ts` covers what each stage of a quote, an MTA
  and a cancellation rules out making of it and why, an undo and an archive ruled out, what a
  quote is, and why a final one cannot be bound, the term before it among the reasons; `frontend/src/app/__tests__/QuoteView.test.tsx`,
  `frontend/src/app/__tests__/PolicyPage.test.tsx`,
  `frontend/src/app/__tests__/UnderwriterApp.test.tsx`,
  `frontend/src/app/__tests__/useOpenQuoteStore.test.ts` and
  `frontend/src/app/__tests__/quoteValues.test.ts` cover a duplicate and Renew filling the
  window over the quote without touching its sheets, Save as new filling it from them,
  `/quotes/new` and its derived addresses, an alternative filled in the window from its
  source's values under its reference, which takes no typing, the quote's name required, a
  quote's name shown in its bar and its cell taking no typing, the reference's rules, the kept creation's storage and the Reference order's
  label.
- What an entry is, which leads transaction_details (WB-81's outcome):
  `tests/test_workbench_form.py` covers the columns
  taken by a form saved without them, the rules each takes and refuses and the view's columns
  and table of them held to the server's (`ENTRY_COLUMNS`, `CHANGE_DETAILS`), and that Haute's
  choices of rates are never written to a project's file; `tests/test_workbench_tables.py` covers a
  request that says no type, or holds no transaction_details, read as `quote` with the inception
  date's rates, one that says none of the three refused, and the port holding the identity and
  what an entry is with nothing typed of its charge; `tests/test_run_parity.py` an MTA priced
  through that port the same every way a pipeline runs;
  `tests/test_quote_book_changes.py` the change_date and change_from_inception the Quotes list
  reads agreeing with transaction_details through each write of a change, none but a save
  writing either and a save that fails part way moving neither, an alternative of an MTA
  keeping its date and its rates, and `tests/test_quote_book_amend.py` an amendment moving
  none of them;
  `tests/test_workbench_visibility.py` and
  `frontend/src/utils/__tests__/sheetVisibility.test.ts` cover a condition reading a quote
  that says none as `quote`; `tests/test_quote_book.py` covers a quote of its own kept as
  `quote` with no change to date on every database, `tests/test_workbench_app_quotes.py` a page's
  own type overruled by a save, `tests/test_quote_store_migrate.py`
  the note a script made from a form carries, and
  `frontend/src/workbench/__tests__/SchemaEditor.test.tsx` the rules the schema pane offers
  on each.
- A quote's administration in `quote_details` (WB-31's outcome):
  `tests/test_workbench_form.py` covers a form saved by an earlier Haute, before
  is_renewal, before the option and as WB-30 left it, taking today's columns by name in
  today's order, its reference renamed, `valid_until` and `currency` dropped and the
  labels it gave kept, today's columns left out or out of order taken back in order, a
  column of another id refused, and a rule or a default on the administration refused;
  `tests/test_workbench_tables.py` covers every column of quote_details but the six no
  request holds priced whatever the sheets hide, and those six in no request, and, with
  `frontend/src/utils/__tests__/sheetVisibility.test.ts`, a stage alone counting as no
  typing, as no request holds it, a quote name the sheets hide counting, as a request holds
  it, and a value shown by a detail the app sets counting while that detail does not
  (`frontend/src/utils/__tests__/fixtures/typedQuotes.json`); `tests/test_quote_book.py`
  covers assigning, archiving and restoring keeping the values and prices;
  `tests/test_workbench_app_quotes.py` covers a priced save's request holding the quote's
  creation and none of the details no request holds, what a page sends of them overruled
  and an option no number never read, a value shown by a condition on who made the quote
  saved for its maker and refused as untyped for another whatever the page claims, and one
  instant stamping a save, its request and its activity;
  `frontend/src/workbench/__tests__/WidgetBody.test.tsx` covers a field whose column is
  gone named while building and not drawn in Preview, its spacer with it.
- The quote's reference and option (WB-30's outcome): `tests/test_workbench_form.py`
  covers every table but quote_details taking the identity at its head, the identity
  refused when renamed, retyped, moved, given details or taken out, and a table's own
  the reference's name or `quote_option` kept, its clash named and cleared once renamed;
  the reference under the project's own name (`tests/test_quote_reference_name.py`): the
  form naming it once (`FormSpec.reference`, `quote_details`' first column), every table
  leading with it, the names it cannot take, those of Haute's columns of transaction_details among them, a table
  led by the identity under another name refused, the form's files holding `reference` in `schema/quote_details.json` only
  when renamed, a table leading with the identity in the form's reading (`led_by`,
  `holds_identity`), in a node's tables (`WorkbenchTable.reference`) and in a request's
  columns alike or in none, a request, the stand-in and the Workbench Output's identity
  under the form's name, two releases naming it differently sharing every field, and a quote
  made, listed and found under it;
  `tests/test_workbench_tables.py` covers the response's and the request's schemas, a
  request's identity on every row, a request without it, with an option of 0 or giving it
  in another table refused naming the spot, the quote of nulls and the sample under the
  stand-in, and the identity priced whatever the sheets hide; `tests/test_workbench_output.py`
  covers the response giving every row the quote's identity though the pipeline dropped or
  replaced it, the Workbench Output's own tables holding it blank, `run()` under the
  stand-in and `score()` without quote_details answering it blank;
  `tests/test_deploy_validators.py` covers a clash refused by deploy's form check;
  `tests/test_quote_book.py` covers alternatives made at once taking two options, and a
  creation repeated with its key making one quote and an alternative one option;
  `tests/test_workbench_app_quotes.py`, on a pipeline reading `quote_details`, covers an
  untyped quote made as a draft, a save priced under the quote's identity, an alternative's
  label and its search by `Q-000001/2` through the routes, and a price differing only in
  the identity not moved; `frontend/src/app/__tests__/useOpenQuoteStore.test.ts` and
  `frontend/src/app/__tests__/QuoteView.test.tsx` cover a quote made as it is asked for, its key held across a lost
  answer and let go on a refusal, and the page moving to its address unless it moved on;
  `frontend/src/utils/__tests__/workbenchForm.test.ts`,
  `frontend/src/workbench/__tests__/SchemaEditor.test.tsx`,
  `frontend/src/workbench/__tests__/PropertiesPanel.test.tsx`,
  `frontend/src/workbench/__tests__/ShowWhenEditor.test.tsx` and
  `frontend/src/__tests__/editors/WorkbenchOutputEditor.test.tsx` cover a new table's locked identity, the index after it,
  the clash, the identity never offered to the sheets, and the Output panel never flagging
  it.
- `tests/test_workbench_app_quotes.py` covers the release saying whether the app keeps
  quotes and a storeless app's quote routes answering 503, as they do a store the app cannot
  reach, naming none of what the driver said; a priced save priced again on
  the server and kept in the form's tables, the app's details set over what the page sent,
  its values read back as cells, its request naming the quote's identity and its creation
  and none of the details no request holds, and plain SQL over the file reading it; a save
  whose prices moved kept with the server's and saying so; an unpriced save keeping no
  prices; a save the database ends for another run again and landing once; one instant
  stamping a save, its request and its activity; a value shown by a
  condition on who made the quote saved for its maker and refused as untyped for another,
  whatever the page claims; an option no number never read; a value not of its column's
  type refusing the whole save, priced or not, naming each cell, with nothing written; a
  creation under the reference keyed, another case another quote, a reference taken
  answered 409 with the quote holding it, and an alternative taking its source's and
  refused naming one; a reference missing, holding `/`, too long or `..` refused 422 with
  nothing made; a quote whose reference an address escapes opened and saved; a required
  detail left empty made and saved, and Mark final then naming it; an untyped quote made as
  a draft and an empty save refused; a quote name past 200 characters refused naming the
  limit; a creation and a save from a page of another release or sheets refused with
  nothing kept; a quote opened with what it holds, and an unknown one 404; a save over a
  quote moved on refused with the quote as it is now, naming who moved it; a final and an
  archived quote's save refused; a save repeated with its key writing once; a save repeated
  after a colleague's, from a page of another release, answered as superseded naming both,
  nothing priced or written again; a creation repeated with its key making one quote, and
  an alternative one option; a key reused for another quote refused; the lists paged,
  searched and counted through the route, a stage the store does not have and a bad cursor
  422; the activity naming who did what and the quotes made from a quote, and the people;
  an alternative the next option of its source's reference; a price differing only in the
  identity not moved; the changes naming their version, a note moving none; Mark final,
  archive, restore and reopen, a reopening without a reason 422; Bind and Undo, each
  repeated with its key answered as the first and written once, though someone else holds
  the quote by then, a second option's Bind, a renewal and an alternative beside a bound
  one 409 naming it, an undo without a reason 422, the list of two stages at once and a
  bound quote's export; Mark final refused on an
  unpriced quote and on a price of another release served on the same store; a write from
  another site refused and the app's own accepted; the app's pages its one page; an app on a
  database without its form's tables, hosted and in dev, starting with every use refused;
  the roles read
  from the principal Azure passes, under its own claim type or an app role's, a header that
  is not one refused; with an edit role, one holding it creating quotes and a reader refused
  creating, saving, noting and every change (403), with nothing written, but listing and
  pricing them, and a request whose roles cannot be read refused (401); a locally served
  app refusing a foreign Host, with and without same-origin fetch metadata, and a forwarded
  header (400) before the release, the form, the quotes, a pricing or a creation, the store
  left without a quote, and serving, pricing and saving for `127.0.0.1` and `localhost`; a
  local reader refused; no log or answer of the app naming where its database is; a
  hosted app with no environment named, one naming an undeclared environment and one whose
  location cannot be resolved each starting with every use refused, naming why, and the
  store of the one named at the database its variables locate, the release's environments
  in no answer; a release carrying the environments its project declares, its `app.py`
  passing `hosted_store` unresolved; an app started on a database missing a table or a
  column, holding one of another kind, unreachable, or whose sign-in lacks a privilege
  starting, `GET /health` and the form answered, `GET /api/app/release` answering its
  quotes closed with the refusal's code, message and differences, and every quote route
  and `POST /api/app/price` answering 503 with it, nothing written; one whose
  quote_details fits and another table lacks a column listing its quotes and the people
  while making, opening and pricing a quote answer 503 with that column's misfit and the
  environment, the column put back making and pricing one with no restart; the tables put
  right opening its quotes on the first request past the recheck bound and none before it,
  on a clock the test moves, the list kept on a book that misfits a quote alone; a column
  dropped under a running app refusing the next save and opening the quote 503 with the
  difference, the list and the people still read, a statement failing on tables as checked raised as it was; and a
  database that stops answering closing the quotes as unreachable, the app answering
  `GET /health` while the gate is held by a check; a SQLite URL naming a server, or a port
  that is no number, starting the app with every use refused, the URL in no answer.
- `tests/test_quote_book.py` runs on SQLite and on each SQL Server or PostgreSQL server the
  environment names, a database of each test's own, a server's tables made from the SQL
  Haute writes, CI running a test's first case alone there where its cases are none of the
  database's to answer (tests/_store_servers.py), and covers a saved
  quote as rows of the form's own tables read with plain SQL, a many-row table's rows under their sheet rows with a blank row between them
  counted, an unticked box in a filled row false and the outputs beside the inputs on the
  quote's identity; saving again replacing the rows and an unpriced save keeping no prices;
  a value not of its column's type refusing the whole save naming each cell, nothing
  written; an empty required input, a value below its minimum and a non-finite output each
  saving; a save repeated under its key writing once, one repeated after a colleague's
  superseded naming them, one save sent twice at once one write, and two saves under two
  keys over one version landing once and refusing the other as stale; a creation repeated
  under its key making one quote and an alternative one option; a key reused for another
  quote or by another person refused; Mark final needing a price of the running release and
  a value in every required column, naming each missing, a required column in a many-row
  table held in every row (one row empty refusing it, no rows, zero and false passing, a
  null tick refusing it) and text of spaces alone no value; Mark final refused naming a
  value outside its range, one that is none of its allowed values and a validation holding
  false, each as `check_text` says it, a validation left null refusing it, and a required
  input the sheets hide for the quote's values stopping nothing while the same input shown
  and empty does; a final quote taking no save
  until it is reopened with a reason; a final quote bound holding the same values, outputs
  and pricing release, a newer release running, a draft, an archived quote and one without
  a policy date, with them the wrong way round or, where cover ends as the expiry date starts,
  the same day refused; a bound one refusing a save, a
  reopening and an archiving with nothing changed, taking an assignee, a note and an
  export, and saying who marked it final and who bound it; one option of a reference bound,
  a second refused naming it, two sent at once leaving one, and no alternative or other
  option's renewal made beside it while a duplicate is and a draft saves; an Undo going
  back to final with a reason, refused naming a renewal not archived, an alternative of an
  archived renewal included, and nothing for a duplicate; an Undo and a renewal at once
  leaving what one after the other would, on SQL Server by its locks too; there, a save, a
  note, an assignment and an archiving of one option beside a Bind of another all landing,
  a quote opened or listed as it is bound ending neither, and two references' binds undone
  at once, and two references' Binds, one ended and run again; a schedule of 250 rows sent a
  hundred at a time; a quote made under a reference in use refused it holding nothing; a
  list
  whose rows and options bound disagree read again; every write of a quote holding
  its reference before anything else it runs; a Bind and an
  Undo each sent twice under one key acting once, and superseded once the quote moved on;
  a server connection reading committed whatever the database's default; assigning,
  archiving and restoring keeping the values and prices; a change over a version moved on
  refused naming who moved it; references one
  only when they are the same, case included, `café` composed and decomposed one, `.`, `..`,
  `/` and a blank refused, and a reference taken refused naming its quote; two alternatives
  made at once taking two options; a quote made from one the app does not keep refused; a
  quote opening with its cells as text (digits, the shortest text of a Decimal, an ISO date,
  a tick, an Integer past 2^53 exactly) and its rows in their places, a gap a blank row; its
  outputs opening as the pricing rendered them, a non-finite one empty, and an unpriced quote
  with none; a load that raced a change read again; a preset row whose value is no longer
  allowed named as dropped; the impact report's quotes, by their stages and a page at a time;
  and a quote's activity naming who did what and the quotes made from it.
- `tests/test_quote_outcomes.py`, on the same engines, covers a quote declined or not taken up:
  each from the stages it is marked from, with its reason in the history and in the quote's
  answer, and refused without one, for a bound quote, a change, one archived, one closed already
  and one moved past; what a closed one takes and refuses; reopened, final and bound again with no
  save while its price is of the running release, and not when it is not; the reference listed by
  an option still open whichever was saved last; one closed beside a bound option, and a renewal
  closed leaving its policy Bound and named when that is undone; one not taken up exported and
  one declined not; two closed at once leaving one; and the docs' own SQL counting how quotes
  ended and reading why.
- `tests/test_quote_book_changes.py`, on the same engines, covers a change of a policy: an MTA
  and a cancellation made at quote, unpriced, as the next option, only of the version the
  policy stands at, with the date, the reason and the fee their checks pass, from the contents
  their window was filled from and none holding a row the form no longer allows, for which one
  made before is neither priced nor saved nor given an alternative; what each
  takes from that version whatever a page sends, a value allowed since giving a cancellation
  no row and an MTA one only once something is typed in it; an alternative of an MTA another of the same
  version and its duplicate a new quote; one actioned only saved on the release running with
  every check passed, holding what it held, and neither marked final nor bound; Undo taking
  back the newest alone, naming what rests on an older one; an action and its undo each sent
  twice acting once; one of two actioned leaving the other out of date, refused for every use
  that would price it or carry it on, until it is undone; one restored after its policy was
  undone, saved again and bound out of date, and after it was bound again as it was in date;
  nothing resting on a renewal of a change undone; the version a change is made of as the
  store holds it, whole numbers past 2^53 exact; its export once it could be actioned, the
  History keeping the version sent; the content version moving with what a quote holds alone,
  and a quote kept before it was; two Actions, an Action and a save, and an Undo and a Restore
  of a renewal sent at once each leaving one after the other, on SQL Server by its locks too;
  the docs' own SQL (`docs/workbench-deployment/database/reading-quotes.md`) reading the
  version in force on a day and what a policy has cost.
- `tests/test_quote_book_order.py`, on the same engines, covers MTAs made in another order than the
  one they take effect in, priced and saved as the app does it with a pricer whose changes multiply,
  against the same sums done in the test in the order of the dates: the worked example of high-level.md
  (An MTA dated before another); three that touch every kind of table made in every order, each coming to
  one total and one refund; two that change one cell or one row, one that takes effect on another's day,
  and a later one's premium typed over; one dated before an MTA that changed nothing charging what it
  would without it; a premium typed over it, and a fee, charged and refunded once; its date moved before
  another's and back; what an MTA's sheets hide for what it is, by a column of Haute's or of the
  project's own, priced and kept as the policy's, and a default its version left out not the
  policy's; a box nobody touched that the policy holds nothing in, and the row of a value allowed
  since, charging nothing and leaving one total in every order, each charged once it is ticked or
  typed in, and a box the MTA brings into view or adds a row with unticked; the term set out in the order of its dates alike whatever order it was made in, by the
  MTA that is dated before another and by the next one made; what the history says was charged from each
  date, and one it does not say holding no amounts; and rows that cannot be told apart leaving the premium
  to be typed.
- `tests/test_quote_history.py`, on the same engines, covers an entry's steps: a row for each,
  which its saves write over and nothing else begins; a final quote reopened keeping the row it was offered at, with
  what its next price differs by; one amended while final, final still, then bound and changed at that premium, and one whose premium an amendment changes or keeps, what changes the policy next changing it from there; one saved unpriced; an MTA's and a cancellation's premiums over
  the version each changes, one on dearer rates among them, as that version was when each was made, whatever an amendment made of it since, and an MTA's undone and saved again; an amendment, an undo and a second
  bind each after the row before; and one moved with SQL, with no history, or whose charge was not
  kept or cannot be read.
- `tests/test_quote_book_held.py`, on the same engines, covers a quote given to another app's form,
  each held to production's own store brought to that form by the SQL the workbench writes for it: a policy,
  two MTAs of it, one dated before the other, and its cancellation, sold on a form that has since lost or
  hidden some of it, and then given it back; sold on each kind of index, Text and Integer, and given
  by every kind to every kind; for each way a release changes a table (its index renamed, or numbered;
  another column made its index, the old
  one kept or not; a type changed; the table brought back, new, or named in another case; many rows made
  one), the quote opened as the store opens it where that script leaves the store open, and refused where
  it leaves it closed; its rows in one order in whatever order a database gives them; each type of column
  made another, and a value the script stops at refused, as a value the column could not hold is; a key
  missing or held twice refused, and one too long for its column on the database it is in, where that
  database's script stops at it; a line the release leaves nothing of on neither side of a change; every quote refused by a release that renames the reference,
  whether that script leaves the store open or a column of the new name, in a table neither form has or in
  the activity, stops it; a type no form has; a table asked for that is not there, is under another
  case of its name, or keeps no quote; nothing given that the store keeps for itself, nor of a column
  of a kind it never writes; and one that moves on while it is read, or loses a row, read again.
- `tests/test_quote_policies.py`, on the same engines, covers what is under one reference: a
  renewal that continues it the next option in the next term, others and their alternatives
  beside it, one under a reference of its own in its first, each, with every alternative and change
  made of it, a renewal whatever a page or an amendment unticks, while a duplicate of one is what the
  page says, and an entry written before the
  column in its first; each term with an option bound and changes of its own, an earlier one
  still changed once the next is bound; a term bound only once the one before it is and has
  ended, by its expiry or its cancellation, the same day taken; one no longer continued into
  once an option of it is bound; no version undone while an entry of the next term is in use;
  what was renewed from an MTA undone going no further while what stands beside it does, nor
  any term of a reference renewed from one, restored, continued or renewed elsewhere; the
  policy's page, read whole again whichever of its statements an amendment or a change
  actioned lands before, its entries by their option, who bound or actioned each and
  when, and which leads; the docs' own
  SQL giving the version in force on days before, in, between and after its terms, two that meet
  among them; a reference archived whole and restored as it was archived, each all or nothing, with
  one archived before left so, and refused once an entry moved on, is past Draft or was renewed from
  what was undone since; a reference used again: a new quote, a duplicate and a renewal each taking
  one once everything under it is archived, as its next option and in term 1, a closed quote keeping
  its own until then, an archived one not restored nor made from under it, and still duplicated and
  renewed elsewhere, until the quote that has it is archived in its turn, two that had it one after the
  other not restored at once, what each was renewed from and to told apart, on the policy's page, by
  an Undo and by the docs' own SQL, and two creations, or a creation and a Restore, sent at once
  leaving one in use; and the Quotes page's list against the same rules worked out in
  Python over references made at random, its statuses, searches, assignees, orders,
  counts and pages, and on a SQL Server whose reads lock the list of one moment as entries are
  archived beside it, and ending neither itself nor a renewal's Bind; and a search finding the
  quotes that hold a word alone, in any alphabet.
- `tests/test_workbench_app_changes.py` covers one through the app's routes, on a release that
  prices a change from the version before it: made, priced naming the quote, saved at the
  price shown, actioned and undone; the policy it changes priced once on each of the rates however
  often it is edited, and a save, or a price given the version it changes, pricing all the charge
  is worked out from again; an MTA priced itself saved with its premium typed though time ran out on
  the policy it changes; a cancellation priced as a save of it keeps
  it; a price
  naming a new quote, one naming both a quote and a version, and one naming neither refused;
  that version answered exactly, and priced on again, text in a column that is a number read as
  that number; an MTA dated before another charged on every version, and one dated before more than
  there is time to price answered, priced again going on from what is known, or its premium typed
  and the MTA actioned;
  a change of a version holding a row a later release no longer allows neither
  priced nor saved, nor priced on that version given; a change out of date neither priced,
  saved nor actioned; and a source naming the
  contents it is made of for a change alone. `tests/test_workbench_impact.py` prices an actioned MTA on two real apps.
- `tests/test_quote_book_amend.py`, on the same engines, covers an amendment as the store
  makes it: a cell of a one-row table and of rows of each kind of index, a row added, taken
  off, emptied, moved up and re-keyed, a ring of indexes swapped, rows saved before their index was
  numbered opening where it leaves them, and nothing else of any table
  changed where the price is kept, the store's columns the form no longer holds and the rows it no
  longer allows among them; a premium its changes move changed, the quote written whole at the stage
  it is at with who saved it and when as they were and all it held before in the history, or kept,
  every output with it, what it came to in the history; what the quote charges, which Bind asks for, what the write that last priced it
  worked out; a priced table's rows changed with the price of them, which can then not be kept; a
  check the changes break, and no price at all, asked about on a bound quote and refused on a final
  one; what the sheets hide left, or cleared and listed by a write whole, and what they show again
  checked; what hides for the stage alone priced and kept, its rules unasked; only what is changed held to its column's rules; the policy's dates moved to those it
  could be bound with and to no others, nor at all once the next term is bound; a final quote final
  still, beside
  a bound option too; a bound one amended for the days its form gives since it was last bound,
  and refused after, begun before or not, or where no one knows when it was; each refusal, that the quote is
  a draft, closed, superseded, a change or moved on; no later change held back by one; a
  change at quote left out of date and named first; one sent twice acting once and one
  overtaken writing nothing; and one sent as an MTA made of the quote is actioned losing no
  change, on SQL Server by its locks too.
  `tests/test_quote_amend_check.py` covers, with no store, each thing an amendment can do to a
  price, with what it asks and the ways it offers or what it is refused with, on a bound and on a
  final quote; and that an answer is of what was asked, by a way it offers.
  `tests/test_workbench_app_amend.py` covers it through the app's routes: a detail no output reads
  amended at once; a premium moved shown, nothing written until it is answered with a reason, then
  changed or kept as answered, and asked anew where the changes answered for are others; a check that
  fails and a price that cannot be made asked about on a bound quote and refused on a final one;
  dearer rates since moving no premium of a quote whose changes move none; an MTA and the version it
  changed refused, and a bound quote of a project that gives no days; an app too
  busy asking nothing; and a quote someone else is editing.
  `frontend/src/app/__tests__/amending.test.ts` covers the price its sheets show: the new one where
  what is typed moves the premium or the fee, the one agreed where only the rates have, the quote as
  it is stored priced once to tell, and never over priced rows other than its own; why Apply is off,
  one kept, read whole and put back on sheets a
  release has changed, what was typed alone (a row and a column they have gained and what the
  store keeps outside the form as the quote has them, rows nobody moved where it has them, a
  row or a table they no longer open left out, what was changed there alone named), and each change
  and each question in words;
  `frontend/src/app/__tests__/amendStore.test.ts` covers it through the store: the sheets
  opened over the stored rows at the price it has, priced as they are typed on, what is sent, a
  question gone back from and answered, a lost answer holding the sheets and sent again exactly, after a reload too, a
  refusal keeping what was typed, one made and superseded, Cancel putting the price back, and one kept apart from a
  draft, offered back, over other contents not put back, and kept as someone else takes the
  quote; `frontend/src/app/__tests__/AmendView.test.tsx` covers the page: Amend on a
  final quote, and why one it could not be marked final with is refused; off once a bound one's
  days have passed; the bar while one is
  typed, Ctrl+S, the question asked of a premium that moves and each of its answers, Cancel's, the notices, leaving, what is typed kept
  again when another tab let it go, and History; and
  `frontend/src/workbench/__tests__/amendedSheets.test.tsx` covers the sheets: priced as they are
  typed on, the policy's dates among them and never the quote's name, marked as Validation says it,
  and a priced table taking rows, each other row still saying which stored row it is.
- `tests/test_quote_store.py` covers a database whose tables were made from the SQL Haute
  writes opened from its catalogue alone in any environment, dev's as any other's, and a
  copy of another environment's tables opening as it stands; a database that does not hold
  the form's tables not opened, naming each table missing; the check refusing a catalogue
  that lacks a column or a table, holds a column of another kind, keys a table otherwise or
  leaves it referring to no quote, or holds a column the release does not write that takes
  no null, naming each, with changing the tables in SQL from the schema pane's SQL as the
  way forward in every environment, dev's included, while a column the SQL side added that
  takes a null is no difference; DDL in a write that fails rolled back whole; and foreign
  keys held on every connection; a piece of work the database ends as a deadlock's victim run
  again after each wait, its last error raised once they are spent and any other at once; a read
  of the catalogue ended so, or by a serialization failure, run again too and, once the waits are
  spent, said as the tables changing while they were read, the app's check and the schema pane's read each run again
  so, and a count the catalogue moved under (a column dropped between the read and the
  count, or dropped and added back in its place before anything looks again) read again,
  and one refused otherwise not, whatever an owner changed beside it; and a name missing told
  from other refusals on each driver.
- `tests/test_quote_store_check.py` proves the check against every line of the SQL Haute
  writes, on SQLite and on each server the run names: the store's tables described from its
  own `Table`s, each column (name, type, null, collation, numbering), primary key, unique
  constraint, foreign key and index, anything else the description does not know a failure,
  and the description shown to render the SQL Haute writes exactly, in the default SQL
  schema and a named one; then a store made from the description with one thing removed or
  altered (a table or a column gone; a column of another kind, holding less on the engines
  that hold less, taking a null otherwise, under another collation where SQL Server pins
  one, or no longer numbered; a key gone or holding other columns; the operation key no
  longer unique; a foreign key gone or referring to another table, other columns or another
  SQL schema), each in a schema or file of its own, refused by the app's check and marked by
  the schema pane's comparison, each naming it; the alterations that change nothing the
  store writes or reads (a type holding more, a constraint or index named otherwise, a
  moment kept to fewer digits, an index that is not unique gone) listed with their reasons
  and each shown accepted, so a line added to the SQL without its check fails the test; and
  on each server, the app's check and the schema pane's read run again and again while the
  owners add and drop a column of the store's and make and drop a table beside it, the
  check opening every time and the pane reading the tables or saying they changed while it
  read them, never that its sign-in cannot read them.
- `tests/test_quote_store_migrate.py` covers the same plan writing the same SQL on every
  engine, each table's indexes in their names' order; a plan naming each step by key, a removed
  table kept; count discovery including table and column renames, so exactly the requested
  counts suffice for a plan and appear on its rename steps, with a renamed row index
  counted under its earlier key even when a new column reuses its old name; and the SQL Haute writes
  (`offline_plan` and `render_sql`): from none, every
  table with its keys and references and haute_activity; a column added taking a null; a rename, a change of case and a swap of two
  names through temporary names, never a drop and an add; a retype as the engine's ALTER in
  place with its note, the table held and checked before it, PostgreSQL's USING cast, and a
  note alone on SQLite and for the types no database converts; a column moved
  between a table's blocks as no step; a change of a
  table's rows, a name too long for the engine and a table or column taking a
  removed one's name as notes, a name of many lines commented on each; a removed table or
  column as a commented DROP, a column's naming its table as two swapped names leave it; one
  transaction, every value written in; and, on SQLite, tables made from that SQL found fit
  by the app's check and the SQL for a form's change run on them keeping every quote's
  values (on each server in `tests/test_quote_store_providers.py`); a many-row table's
  index renamed (`table_index` to `item_number`), in an input table and in a table of
  outputs alone, planned as a rename and never an added column, and the SQL run on a
  populated store, on SQLite and on each server, keeping the values, keying the table by
  the new name and leaving the app's check finding nothing; the index's old name given
  to a new column, a rename and an addition; and the index's and a Decimal column's names
  swapped beside a column added, refused with no step, no column retyped and the values
  unchanged (`tests/test_quote_store_providers.py`).
- `tests/test_connections.py` covers `connections.toml` absent holding no connection and
  each connection read in the file's order; a secret's value, a URL, `managed-identity`, an
  unknown key, a provider not the store's, a variable that is no name, a name the file does
  not take, a file's sign-in and a malformed file each refused naming why and never the
  secret; a value refused, a password in a variable's place or a location of another kind,
  never said; an Entra ID sign-in on PostgreSQL naming its role; `.env`'s values under the
  environment's; a SQLite connection at its path from the project root and a server's
  signing in from its variables with nothing of them in its URL or `repr`, named by the
  connection and its variables; an environment not declared, with no connection, of
  another provider, a server left empty and a variable holding nothing each refused naming
  what to set, never the server; a connection's schema read without its sign-in; and the
  analyst's Entra ID sign-in made once in the browser for the process.
- `tests/test_quote_store_compare.py` covers, on SQLite and, marked `store_servers`, on each
  server the environment names: a database made from the form's SQL matching it; the quotes
  holding a row and a value counted by table and column; the form compared after a rename by
  the default branch's id, a retype, an added column, a removed one and a table the form
  never had, each marked by the form's ids with the quotes it concerns, the extras listed
  with theirs, and its SQL, run on a server, leaving the app's check finding nothing and the
  renamed column's values kept; a column the analyst pairs renamed keeping its values, a
  pairing the database does not allow not taken; a many-row table's index renamed in the
  form paired with the database's key column unasked, marked renamed, no key difference
  said, and its SQL renaming it; its old name taken by a new column of the form, which is
  missing, not matched; and the index renamed onto the database's other column's name,
  refused with the addition under the name it keeps, its SQL changing nothing; what `converted` makes of
  each kind of value for each type, and each it refuses, on every engine, and on a server the script's own
  statement making the same of it; a table keyed by the identity alone read as one row and
  one keyed by one more column as many; a database holding no store taking every
  table and haute_activity; and, on SQLite, a column the form does not have that takes no
  null marked and noted, tables that cannot be read said naming the connection, the
  catalogue holding no value read, a file in write-ahead logging read with its journal left
  as it was and a missing one not made, an Entra ID sign-in refused said as a database not
  reached naming no account, and a store table lacking an identity column compared rather
  than made again.
- `tests/test_quote_store_schema.py` covers each schema table derived as a table of its name
  and its columns' types, the project's columns nullable and the identity and the index
  not; the tables keyed by the quote's identity and referring to its details; quote_details
  holding the form's columns, then the store's own, those the app sets on every write never
  null; a table's constraints named from its name; each table's
  columns the form does not hold named with what they hold; and the structure recording a
  table's name, rows, columns and their types and nothing else; and the store's metadata
  holding the form's tables and haute_activity alone.
- `tests/test_workbench_config.py` covers the table absent (and `haute.toml` absent), enabled
  and disabled, the form folder taken from the pipeline file `[project].pipeline` names
  (`rating/main.py` giving `rating/workbench`, a pipeline at the root giving `workbench`),
  and each refusal (not a table, an unknown key, `form` refused with what replaced it,
  `enabled` missing or not a boolean, an enabled workbench in a project with no pipeline
  file, a `workbench` folder that is a junction or symlink to somewhere outside the
  project (one inside it is the save's and init's to refuse), malformed TOML, a `haute.toml` that is not UTF-8, `app` not a table, a key beside
  `host` and `edit_role`, a host outside `APP_HOSTS` or not a string, an `edit_role` blank
  or not a string, `store` not a table, an environment named dev or not a name, a provider
  outside `STORE_PROVIDERS`, a sign-in on a file, an unknown key, and a database's location
  or a secret's value in the file, each naming the variable it belongs in), `[workbench.app]
  host` and `edit_role` read, the environments read in the file's order with their
  providers, a server provider naming the variables of its sign-in (a service principal's tenant,
  client and secret, a managed identity's client id only when user-assigned, the role an
  Entra ID sign-in takes on PostgreSQL) and refused without them, and that the settings parse's whole-file check accepts the table, with
  `app` and `store`, and refuses an unknown key under it.
- `tests/test_quote_store_environment.py` covers a SQLite environment at the file its
  database variable names and at a whole URL, its URL never in its `repr`; an environment the
  release does not declare refused naming those it does; and a location given twice, not at
  all, with a server or a schema, of another provider, or a SQLite URL naming a server, a
  sign-in or a port that is no number, each refused naming none of the values given.
- `tests/test_quote_store_providers.py` covers a server's location made from its parts with
  no sign-in in it, nothing of it in its `repr`, an Entra ID sign-in reading only what its
  identity needs, a location unfit, holding a sign-in or not a URL refused naming neither,
  a sign-in whose variable holds nothing refused naming it, and a connection the server
  refuses said without the driver's words; a server that takes a connection and never answers
  closing the quotes as unreachable within the deadline, never said as a connection lost; a SQL
  Server connection taking a
  fresh token from a fake credential each time and no integrated sign-in, a password handed
  to each connection, and a server engine checking a connection before use; the types
  pinned on SQL Server, the identity exact in every table, and PostgreSQL's; a 64-character
  name noted in a PostgreSQL script; each declared provider's driver in a release's image;
  each privilege a sign-in lacks named; and, marked
  `store_servers`, on each server the environment names: tables in their own SQL schema
  made from the SQL Haute writes found fit by the app's check, and the SQL for each later
  form run on them keeping every value through a rename, a change of case and a swap,
  adding a column, noting a removed one with its DROP commented out, and changing a Text
  column to an Integer and an Integer to a Decimal in place, each shown in the server's
  catalogue; a script run whole or, a rename failing part way or a value that does not
  convert, not at all, nothing left that could commit; a sign-in the server refuses closing
  a started app's quotes as unreachable, naming neither the server nor the user; a sign-in
  lacking a privilege and, on SQL Server, a text compared exactly under another collation
  each closing the quotes naming it; a session the server ends as a statement runs or between
  two said as lost with nothing saved, one ended before its commit as one that may have saved, and
  one ended while idle replaced unseen; one holding the privileges the check asks for and no
  other making every write of a quote, an amendment's of each kind of row among them; one that may
  read the whole SQL schema lacking none; an Undo and an amendment with a new price refused while
  the sign-in may not be shown every table there, or read one the form has dropped; and a
  release started apart from its project on tables
  made from the SQL, serving a saved quote, signed in as its `release.json` declares. The CI jobs `store-sqlserver` and `store-postgresql`
  (`.github/workflows/ci.yml`) run every test marked, on a SQL Server 2022 and a PostgreSQL 16
  container.
- `tests/test_workbench_app.py` covers a release holding the form without its sample (its
  revision the written file's), what it is and its entry point; a quote whose answer is all
  empty priced to no tables rather than failing; the release id unchanged by
  a rebuild by someone else later or by another sample, by where the nodes sit, their
  descriptions, the edges' canvas ids or the nodes' order, and changed by another form, a
  node's config and another runtime; a release whose `release.json`, `form.json` or
  manifest is not one refused naming the file and what is wrong; a node failing on a
  quote answered 422 naming the node and what it raised; the admission kept through rendering; the app
  commands saying a malformed `haute.toml` as an error, never a traceback; the
  health check without sign-in, naming the revision Azure runs the app as, read once as
  the app is made, and none where the variable is unset or the release's host is another;
  Azure's principal by name or by id, and a request without
  it refused 401; a release with no host refusing everything but the health check; a local
  principal signing every request in; the form served without its sample; a quote priced
  through the release's pipeline, typed as a pricing reads it; another form revision refused
  409; an empty quote refused 422; a pricing past the timeout answered 504, one of several that
  would likely end past it never begun, and one refused
  admission 503, "busy pricing other quotes" with its words and a retry hint; with every place held by pricings past their timeout, another refused 503
  at once with its retry hint, never reaching the pipeline, and served once one ends; the page and its assets served once built, 503 before, and an asset
  refused without sign-in; a price request past the deploy body limit refused 413 before
  it reaches the pricing, and a body that is not JSON or not a price request refused
  422, each refusal its place and reason without the values sent; the project root set to
  the release; the id unchanged by
  where and for which target it was built, or where the pipeline's file sat, and
  changed by a model retrained or a utility helper edited under the same name; the
  same project checked out twice building the same id; the app served from the
  project pricing on the utility code the release carries after the project's is
  edited; a generated workbench pipeline built into a release that prices a quote
  as the pipeline does, built twice to the same id; a directory of other files, a
  form disagreeing with the pipeline, sheets never saved and a project without a
  workbench refused; the project, a folder holding it and a folder whose `release.json`
  is not a release refused, each left as it was; an earlier release left as it was, and
  nothing left beside it, when its successor fails to build; a release allowing what its params files hold when it is
  built, and refused, the last release left as it is, once a file can no longer
  give a column's values; `haute app build` writing the release, and refusing a project
  whose `haute.toml` declares no quote store environment, saying to declare
  `[workbench.store.<name>]`, with nothing built and an earlier release left as it was;
  `haute app serve`
  serving it on loopback signed in as the git identity, keeping its quotes in dev's
  database through its connection, a SQLite file whose tables were made from the SQL, its
  quotes open and no store of its own made, and refusing without an identity, a project
  declaring no dev environment or a `connections.toml` holding no `[dev]`, before anything
  is built; a
  pinned base image making the release the image's build context (the Dockerfile
  copying the form and the release, the release's entry point, the same id) and an
  unpinned one refused, as is one on a Python other than the project's; `--image` building it with Docker, refused without a
  Dockerfile or without Docker; `--push` refused without a registry, or outside a
  repository where git names no commit, before anything is built, and otherwise building the image as `image_reference` names it, pushing it and
  printing the reference by digest Docker holds for that repository
  last, a push or an inspection that fails refused with Docker's message; the release's app pricing and keeping a quote in
  an interpreter that can import only what the image installs, its store the environment
  its host names, its tables made from the SQL Haute writes; and an app without a quote
  store pricing nothing, its quotes closed naming `HAUTE_ENVIRONMENT`.
- `tests/test_workbench_folder.py`, with its golden folder `tests/fixtures/workbench_folder/`, covers:
  a form round-tripping through `folder_files` and `read_form_document` with the folder's
  revision (the test project's shape: one-row and many-row tables, an index column, Tables,
  Collections, a Chart, a Heading, an Import and an Export, every kind of condition, a
  condition and a test of a row against another field with days, column
  looks, a theme colour, a sample), the files it writes (the index, a schema file per
  table, a sheet file per sheet holding its sections and placements, each placement on one
  line in its section's order, a component file per component holding no name or place,
  a sample file per input table with rows, none for a table without), each named as the
  form folder says, each setting at its default left out and the keys that say what a
  thing is always written, references by name, the identity columns and quote_details'
  structure never written, an output column's file holding no rule; the same files
  reading as the same revision, and a hand edit, a whitespace change, an added file and a
  deleted file each as another; a component's title changed writing its component file
  alone, a component moved or resized writing its sheet file alone, a component moved to
  another section keeping its name and its file, a component renamed moving its file and
  changing its placement and nothing else, a case-only component rename changing its
  placement and no file's name, the components of a section kept in their order as they
  are drawn, a column renamed changing its name, every reference to it and its sample
  key, a table renamed moving its schema and sample files, a sheet retitled moving its
  file and its index entry, a sheet deleted deleting its file and its components' files,
  a table deleted deleting its two files, a case-only table rename changing the index
  entry and no file's name; a column deleted and made again under its
  name taking a new id; a default written by hand read and left out at the next save; a
  sample round-tripping with its rows' places, an empty row first and a value after it
  in an indexed table keeping its row number and in a preset table its preset value, as
  `sample_quote` gives them before and after, and a sample value under an unknown column
  kept through an unrelated save and priced nowhere, taken by a column made under its
  name at the next read, and refused at save, naming the row, where a column renamed to
  it holds its own value in the row; each reference kind encoded and
  decoded as the folder module's models say (a field, a Chart's category, a one-row
  condition, a column look, a query parameter, a rows condition, a count, a total, an
  Import's table and column names, an Export's tables and table names), each with a known
  name, an unknown column of a known table and an unknown table, each kept as written and
  written back as it was;
  the golden folder's bytes and the `FormSpec` it reads as; managed quote_details columns
  keeping a number format; every refusal of the read (a missing folder with
  its message, a missing `form.json`, a listed file missing, an unlisted file, a name
  listed twice or twice by case, a name not an identifier, a file name not in lower case,
  a sheet file missing or named in capitals, refused naming it on a read and on a save
  with nothing changed, a component file no sheet places, a placed component without its
  file or with it named in capitals, a component
  placed twice in one section, in two sections of a sheet and on two sheets, two placed
  whose names differ only in case, a placement's name that is not an identifier, a
  component file holding a `name`, an `x` or a `number`, a file not UTF-8, not JSON or
  holding a key twice, an unknown key (a table's or a column's id among them), two columns
  of one name in a table's file, whatever their case, a Haute setting on
  quote_details, a rule on an output, the index among the outputs of an input table or
  among the inputs of a table of outputs alone, a `key` or a `row_per_value` on any
  column, a many-row table with no index or two, a one-row table with one, an index that
  is no Integer or Text or holds a setting `_check_keys` refuses, a
  column named in both blocks, a sample file for a table with no inputs or a table
  the schema does not hold, an empty sample file, `version` 1 and `version` 2 each with
  its message and `version` 4), each naming the file and the place; a table file of
  inputs, outputs and both read and written back byte for byte, a table of outputs alone
  holding its index renamed (`layer_no`) first among its outputs among them, a block with
  no column of its own left out and a file of neither read as a table of the identity among
  its inputs; and a form as the editor leaves a table whose last typed input moved to its
  outputs (its renamed index first among its outputs, no sample rows) saved and read back
  as it was saved; a component's setting that does not
  fit placed in its component file and a placement that does not fit in its sheet file; a save paused between its first and
  second file while a reader in another process waits on the form folder's lock and then
  answers the saved form's files and revision whole; a read paused after its first
  listing while a writer that takes no lock changes a file, reading again and answering
  one side's files whole, and a folder changing on each of three tries refused; the file
  models refusing a file without a key that says what a thing is (a table's `rows`, a
  column's `type`, the index's `version`), each at its default value too, and a table's
  `role` or `columns` as an unknown key; every name `folder_files` refuses (two tables of one name by case, two columns of
  one name, two components of one name by case, a table or component name not an
  identifier, `con` and `COM1` as a table's, a sheet's and a component's name, a title of
  no letters or digits, two titles of one name, a path past 240 characters, a component's
  file among them), nothing written; a junction inside the project at `workbench/schema/` and one to a
  folder outside it each refused before any write, neither destination changed; a write
  that fails half way leaving every file as it was, and one whose rollback cannot put a
  file back naming it.
- `tests/test_workbench_form.py` covers the blank form's text, `render_form` and
  `form_revision` as a release and the quote store use them, every field written in the
  one document (a column without `index` or its display
  settings reads back with them at their defaults and is written with them, a Table
  without its options with theirs, a Collection without its options with theirs, a Chart without its options with theirs, a Heading
  without its text, description, size or alignment with them, a sheet or a
  component without `show_when` with it,
  always shown, an absent `sample` written as `{}`), a Heading's text and description read and
  written as typed (empty, only spaces, or with spaces around them), the view's copies of
  the blank sheet's width and section height, the Rows and Columns limits, the decimal
  places and the quote_details sentence the same as the server's, the view's
  quote_details columns, ids, names and types in order, and the columns the app sets,
  named through `QUOTE_DETAILS`, the server's, an id given twice to
  sheets, sections, components, tables or a table's columns refused naming it, an
  unknown field,
  an out-of-range widget or Table option, a Collection's labels or a Table's header it
  does not have, a Collection's spacers out of order or past its last field (two at one
  place read), a theme's colour not `#RRGGBB` in capitals, a colour on a component, a
  chart type or legend the Chart does not
  have, a Table's option on a Chart and a Chart's on a Table, a Table's text size, header
  size, direction, line or frame weight or line style it does not have, a lower-case
  colour, its lines' colour or its header's direction on a Collection, a box style or
  weight a Collection does not have, a label width outside 1 to 99 percent or a box width
  outside 24 to 1000, a Collection read with its look and its column looks, a column look with only a Show when kept, a
  column look, a Table's or a Collection's, for a
  column it does not show, a second for one column, one that changes nothing, a width
  outside 24 to 1000, an alignment it does not have or an unknown key in one, a frame on a Chart or a
  density on a Heading, a size a Heading does not
  have, an alignment a Heading does not have, a `title` or `fields` on a Heading, a
  Heading's `text` or `description` on a Table and its `size` or `align` on a Chart, a
  number format or decimal
  places outside its range, an unknown test, an unknown match, a number match under 1 or
  not a strict whole number, and a value that is not text refused, the
  columns' number formats held equal to the Explore pivot's, a sheet without sections, a
  section's height under 1, empty or not, refused at its height, a sheet without a width
  and a width under 1 refused, a section a component reaches below and a sheet one reaches
  past grown to hold it as the folder is read, each growth said, the files left as they were,
  and `FormSpec` still refusing both (named with the component), a sheet as wide
  as its components reach read, the blank form's one section, a component's place in its section read
  and written as it is, and the
  message for an unreadable, non-UTF-8, non-JSON and misshapen file, and for a sheet
  holding `widgets` of its own, named with its place and its replacement; and Haute's
  `quote_details` table: the blank form holding it and `transaction_details` alone, a form
  without it read with it first, one holding it read and written as it is, its labels and the typed columns'
  rules kept, each way a `quote_details` table is not Haute's refused (another id, a
  structure changed, a column giving its rows included, a rule or a default on a column the
  app sets, a false default on `archived` read as none), and the editor's copy of its
  columns and of those the app sets held to the server's.
- `tests/test_workbench_checks.py` holds `quote_checks` to every case in
  `frontend/src/utils/__tests__/fixtures/quoteChecks.json` on the case's quote as a save
  writes it (`input_rows`, `output_rows` and `with_outputs`), the fixture's forms canonical,
  the cases of an MTA and a cancellation on a form of their own:
  a quote passing every rule with a hidden required input's check left out; nothing typed
  and no price; a required input shown and empty, and text of spaces alone; a number below,
  above and at the ends of its range, and zero; a value that is none of the allowed values
  and an Integer compared as a number; a validation false and one left null, a required
  output null; a many-row table's failing rows named by their index, a blank row between two
  typed; a table of outputs alone; an index of values and a typed index naming their
  rows; and a value typed into a hidden column alone making no row, of a one-row table and
  of a many-row one, which is a row once the column shows. It covers a hidden input checked once it shows,
  an MTA checked as its sheets show it whatever its policy holds, and on what was priced of a row
  they send nothing of, and what `check_text` says of each kind of check, its rows and a range of one bound, and a
  range on a Text column read as the number its text is and on a Date column failing.
  `frontend/src/utils/__tests__/quoteChecks.test.ts` holds `quoteChecks` to the same cases
  on the values and the price, a typed index's rows named as its type reads them, a row
  kept for `KEPT_KEY` alone holding nothing in a tick box, the days a change can take effect
  on and a day within them, and `checkLine`'s words;
  `tests/test_quote_book.py` holds a save's `validation_passed` and marking final to one
  answer on a form whose condition names `validation_passed`; `frontend/src/workbench/__tests__/ValidationButton.test.tsx` covers
  the button green saying nothing is failing, red counting and listing those failing
  with their rows and none passing, an output's checks failing without a price, an MTA's date
  held to its days, its box closed by
  Escape and by a press outside, a form with nothing to check, and the button plain while
  disabled or before the form is read.
- `tests/test_workbench_visibility.py` holds `visibility` to every case in
  `frontend/src/utils/__tests__/fixtures/sheetVisibility.json`, each a form (with its
  conditions for the case), values, and the sheets, components and columns that must be
  hidden: nothing typed, a box ticked, unticked and untouched, a chain through a hidden
  sheet, a column also on a component that shows, a component's own conditions and its
  sheet's, a section's own conditions and its sheet's, a component in a hidden section,
  a chain through a hidden section, a section testing a column only inside itself, a
  column in a hidden section and on a component that shows, every test on its types (text exact without its spaces, numbers typed with
  currency signs and separators, a value not of its column's type, an empty value,
  days, text within text at its start, its end and anywhere, and not in it, empty
  included), a test against another field (a limit above another limit, text containing
  another field's text, a date more than 365 days after another and days taken away, a
  value the other field does not hold of its type passing `not_equals` alone, each
  failing while either field hides), a test of a row against another column of the same
  row, `all` and `any`, no conditions under `any`, a group `any` under `all` and `all`
  under `any`, a group holding a condition that never holds, a condition in any row and in
  every row over no rows, one and several (a row with only the index typed no row, a
  value not of its column's type failing every row), two tests in the same row and not
  in two rows, a count of each test, a count of the rows passing tests, a sum, least,
  greatest and average over the rows passing tests (blank and text cells left out, the
  sum of none 0, the least of none failing), a count and a
  many-row condition whose column is only on a hidden Table never holding, rows a column
  gives one for each value counted, each condition that does not fit
  (a column gone, a many-row table's for a one-row condition, a one-row
  table's for a many-row one, a count of a one-row table, a total of a Text
  column or against text, a test the type does not take, too many
  or too few values, a blank value, a fraction for an Integer, a day that is not one, a
  field of another type, of a many-row table or gone, a field with values typed too or
  for a test that takes none or several, days without a field or for a column not a
  Date, an output's against another field), a condition on the price holding while what
  shows is decided whatever the price would say (an output's column, a count of an output
  table's rows, on a sheet and on an input Collection alike), so the quote leaves out
  nothing for it, a
  value outside the allowed values still tested, a column on no component, a sheet
  testing a column only on itself, a hidden Table's index never hidden, a Chart taking
  nothing (a column on a hidden Collection and on a Chart that shows hidden, a column only
  a Chart plots never hidden, and a condition on it never holding), and a Heading hidden
  by its own conditions and with its sheet, and shown while they hold; and fields (a
  Collection's field shown by another of its fields, a Table's column hidden whole, a
  field hidden with its component, a column on a field that hides and on one that shows
  elsewhere never hidden, a condition on a field that hides failing, a chain through two
  fields, a field testing its own column), the fields that hide in components that show
  given by each case, none where it says nothing, and, of what hides, what the quote holds all the
  same: on an MTA, a stage past draft and a cancellation, against the same value hidden for what is
  typed, a project's own of `transaction_details` held by none.
- `tests/test_workbench_tables.py` covers typed text read as the view reads it, every case of
  `frontend/src/utils/__tests__/fixtures/typedText.json` (as
  `frontend/src/utils/__tests__/sheetValues.test.ts` does),
  whole digits past a double kept exactly in an int column, whether a quote is typed by
  every case of `frontend/src/utils/__tests__/fixtures/typedQuotes.json` (as
  `frontend/src/utils/__tests__/sheetVisibility.test.ts` does, the app's columns left out
  first), input tables in
  schema order as the pipeline holds them (names, rows per quote and typed columns, the form's keys and rules left behind, the
  frame and quote schemas), each column type's dtype held equal to the Quote Input's, a
  table without columns being no port, every refusal of `parse_workbench_tables` (not a
  list, a key the workbench does not write, a key missing, a type that is not a column's, a
  name that cannot be a port, a name used twice, names differing in case, a column that
  cannot be a frame's, a column named twice), a form's bad table name refused by the node's
  name, the index column, output tables in the same shape, and the sample: typed values,
  currency and separators, ticked and unticked boxes, empty rows left out, a value that no
  longer fits its column kept as typed, the index numbering rows as they stand, an empty
  sample for a form with nothing typed, and the values the sheets hide left out (a hidden
  column's text and tick, a hidden True/false column not set to false, a row with nothing
  else typed left out, the index of a kept row kept, a value a Chart that shows plots
  left out while the Collection that takes it is hidden) while the form's sample keeps
  them; and the rows a column gives a table: `preset_rows` held to every case in
  `frontend/src/utils/__tests__/fixtures/presetRows.json`, and the sample sending every one
  of those rows, a row holding its value alone included, in the values' order, numbered as
  they stand. Integer params values with leading zeroes retain their rows' other cells
  after saving and reopening, even though the store returns the canonical integer spelling.
- Tables of inputs and outputs, each scenario failing before the change:
  `tests/test_workbench_tables.py` covers a table of both blocks giving an input side
  `<name>_input` (the identity, then its inputs, the index in its type) and an output side
  `<name>_output` (the identity, the index, then its outputs, `key` naming it), a table of
  each index kind on each side, a table of outputs alone's `index_kind` and
  `index_values`, a table of inputs alone with no output side, `quote_details_input` the
  only side of quote_details, a port clash refused by `check_tables`, the index sent
  though the sheets hide it, the null quote's index (1, `"1"` for Text, or the first
  allowed value), `typed_index_problems` (blank, repeated, too long, a blank row
  passing), and `output_misfit` for each case of
  the cases in `tests/fixtures/output_misfit.json` (fitting, rows with no key,
  one row with none, a key twice, keys on no row priced, all three at once in order, more
  than ten values, a text key quoted, a Date key, blank and whitespace-only Text refused
  by both request reading and output validation, a typed index of outputs alone twice and
  too long, and an index of values given a value none of its values).
  `tests/test_workbench_output.py` covers `workbench_response` given a quote's frames:
  an answer fitting its input rows answered under the table's name with its key, an
  answer with a key on no row, twice or missing raising `WorkbenchOutputError` with the
  message, an input row answered nothing answered without it, a table of outputs alone
  answered as it comes, a numbered index numbered 1, 2, 3 in the answer's order over
  whatever the frame held under its name (`"1"`, `"2"` for Text), a typed one's values
  the pipeline's and refused twice, an index of values' refused for a value none of its
  values, and a node preview of the Workbench Output answering a misfit
  without refusing; and through `Pipeline.score` and deploy's scorer, a pipeline dropping
  the key column failing every priced quote with "rows have no <key>". `tests/test_workbench_form.py`
  covers `_check_keys`' refusals (an index in a one-row table, two indexes, none in a
  many-row table holding a column, an index among the outputs of a table with inputs, an
  index of a Decimal type, one holding Required, a range or a default, a placeholder on
  an index not typed, allowed values on one not of values, an index of values without
  them or with a value beyond either portable Text index length limit) and the identity placed at the head of the first block, moved there
  from the other block's head. `tests/test_quote_store_schema.py` covers a many-row
  table's primary key as the identity with its index under the index's name, renamed
  (`item_number`) and in a table of outputs alone, a Text index as text of 255
  characters, and no column of the store's own on any table but quote_details. `tests/test_quote_book.py`, on each engine,
  covers a priced save of a table of both blocks written as one row per input row, each
  holding its own outputs by key whatever order the pricing gave them in, an input row
  the pricing skipped holding null outputs, an unpriced save holding none, reopening
  answering the same outputs and the same cells, an input table's rows stored under its
  numbered index's name (renamed `item_number`) equal to their places on the sheet, blank
  rows counted, an index of values' rows stored under their values, a row holding nothing
  but its typed index saved and priced, a typed index's rows reopening in its index's order
  (a Text one by text) and a save refused for a typed index blank, repeated or too long,
  a numbered Text index's rows reopening by number (`"10"` after `"9"`), a typed Text index
  switched to numbered reopening `"2"` in place 2 and `"1"` in place 1 whichever of `"1"`
  and `"01"` was stored first, `"01"` and `"Leeds"` after them with their kept values,
  each place's outputs its own row's and theirs on no grid row, then saved and reopened
  again with every row there, and a table of
  outputs alone kept by its index in the pricing's order. `frontend/src/utils/__tests__/workbenchForm.test.ts` covers
  adding a column to each block, moving one between blocks (its input-only settings and
  its sample values as the scenario says), the index given as a table switches to many
  rows, an empty one included, numbered and named `table_index`, and taken as it switches
  to one row; `setIndexKind` to each kind and back, clearing a placeholder and allowed
  values; the last typed input moved to the outputs taking the index, renamed and of its
  kind, to the head of the outputs after the identity and no input side, and an input
  added moving it back;
  an empty table switched to many rows, its index renamed, its first output added (the
  index moving to the outputs) and that output removed: the same renamed index back among
  the inputs with the identity, neither port (`tablePorts` empty); and
  `tests/test_workbench_form.py` holds `priced_outputs`, `has_outputs` and
  `outputs_alone` on that table at each step, the index never an output of its own for
  them, and `tests/test_quote_store_schema.py` its primary key the identity with the
  renamed index at each step;
  `frontend/src/utils/__tests__/sheetValues.test.ts` covers an input table's
  outputs lined up by key when the answer comes in another order, two tables of
  outputs alone keyed alike whose answers come in other orders lined up in one Table with
  each one's index shown from its own answer row (a dash before a price), and a hidden preset key
  column kept by `quotedSchema`, a preset row holding its value alone and one typed
  lining up as the server's rows do. The shared visibility fixtures
  (`typedQuotes.json` and the conditions' cases both visibility tests read) gain one table
  of both blocks with an input condition, an output condition, a mixed-block condition
  that never fits, and a count without tests counting typed rows. No sample: previewing
  and deploy's dry run of a pipeline carrying the key through fit the null quote, for a
  table keyed by an index renamed `item_number` and one keyed by an Integer preset
  column; `key_collisions` names `1` and `01` and `haute app build` refuses them; a
  request with a row missing its key or two rows of one key refused 422 by a deployed
  `/quote`, and `Pipeline.score` given a frame with a row missing its key or two rows of
  one key refused before anything downstream runs, by a pipeline whose answer would hold
  unique valid keys; an answer row holding no output value, all null, all NaN, all
  positive or negative infinity, left out of the response and of Preview's answer and
  absent after a save and a reopen, as a row the pricing omitted is, while a row holding
  one finite output and NaN beside it stays; and Preview answering a table longer than a
  preview's row limit whole.
- `tests/test_workbench_app_store.py` covers the gate: a store whose tables fit opening,
  one that does not closed with each difference, one unreachable closed as
  `quote_store_unreachable`, no store closed naming `HAUTE_ENVIRONMENT`, and a location
  that cannot be resolved closed with its refusal; a closed gate checking again only past
  `RECHECK_SECONDS` on its clock, the requests in between answered with the last
  refusal, and opening once the tables fit; `recheck` closing an open gate whose tables no
  longer fit and keeping one whose still do; `unreachable` closing it until the next
  check; one check at a time from two threads; and any other error a check meets raised
  as it was. `tests/test_workbench_routes.py` covers `POST /api/workbench/store-sql`: the
  SQL for each declared environment in its engine's dialect, from the default branch's
  form read from git with nothing checked out, a renamed column renamed, from none for
  a project whose default branch holds no form or when asked, no environment declared
  answering none, a body that is not a form 422, a column name holding SQL refused 422 as
  the tables refuse it, and 404 while disabled; read from the default branch while a
  feature branch is checked out holding another form and the folder another still;
  the compare response's release-coordination flag for manual key repairs even when
  there is no executable plan step;
  `frontend/src/workbench/__tests__/StoreSqlWindow.test.tsx` the selected live environment
  retained on opening, query visible after connection validation with no selectors/refresh/disclosures,
  the saved/unsaved working-schema label, no reads or offline generation on opening,
  Copy and Download with exact SQL/environment/source and actionable failures, refused
  compatibility diagnostics permitting additive export without instructional banners,
  changed form/pairings invalidating SQL, configured-environment changes and document
  adoption removing old SQL with no auto-selection, and Local/no environments declared refusing export;
  `frontend/src/workbench/__tests__/SchemaPane.test.tsx` Export SQL opening the window
  beside Refresh, unavailable Local/pending/stale/Preview states explained inside
  it with copying disabled, a current query copied exactly, and focus restored on close;
  Database changes collapsed on
  the pane, additions grouped by table without migration/retention/metadata noise, an
  honest no-additions state when compatibility differences remain, and fetch time in Refresh; and
  `frontend/src/workbench/__tests__/StoreCompare.test.tsx` a compact Database selector,
  hidden managed/storage column repairs in table details and warnings, no field editing
  controls, full forms sent for comparison, missing-table/pending/failure states and Local
  hiding database information; SchemaEditor tests cover the exact eight visible columns
  in Build and Preview, six configurable inputs and two fixed keys, hidden columns absent
  from search, preserved forms/settings/undo history, and names in other tables unaffected;
  neutral Local and name-only environment choices, red before/during a fetch or after a
  failed fetch, orange for a fetched but pending/failed/differing comparison or manual
  repair, green only for a current match, no stale green after edits or refresh, and a
  labelled Refresh button disabled for Local and while fetching/comparing, with busy
  feedback during both phases and cleared after success/failure,
  field status replacing the usual summary only with a selected database, clicking it
  opening only database details and choices, configuration opening only label/rules,
  switching between the controls and fields with independent expanded states, closing
  the active control, Local hiding database details without opening configuration,
  the chosen view surviving pane closure and following table/column renames,
  explicit new/rename choices
  with no stale decisions, invalid rename choices explained and removable locally,
  already-applied shared renames shown as matching, removal when a rename target becomes
  an index, a type change and separate nullability repair both explained, database-only
  fields listed during a manual table reshape without a retention promise, and collapsed retained fields within
  their table; it also covers the declared environments, the chosen one's database read
  once and the form compared with it, each table and column marked by its kind with the
  quotes in its title, a match said, the form compared again as it changes
  with no second read, a column paired as a rename and unpaired, Check again keeping the
  pairings, a read refused showing Check failed beside fields, per-environment statuses and read
  times, comparison/rename intent surviving an environment switch and pane closure,
  fresh verification changing status only after a new catalogue is compared, retained
  nullable extras compatible, concurrent reads of different environments isolated,
  late replies ignored after a refresh or project reset, and document/form/configuration
  changes clearing session state. Preview offers no rename changes or SQL export.
- `tests/test_quote_store_compare.py` covers real SQLite internal-column missing/type/nullability
  defects identifying that column and retaining the same manual SQL notes.
- The quote store's routes: `tests/test_workbench_routes.py` covers
  `POST /api/workbench/store-catalogue` reading dev's tables without changing the database,
  durable reuse after a new client/session without database access, original timestamps,
  explicit refresh replacing metadata, changed-target isolation, corrupt cache recovery,
  failed database reads and cache writes preserving the previous file, and path containment;
  `POST /api/workbench/store-compare` comparing the current form and marking a renamed column
  missing until the analyst pairs it, its exported SQL adding the new name empty while
  retaining the old one; a combined add/rename/remove review describing the same SQL, run
  against a real SQLite store with values, preserving old and retained input values,
  leaving added values NULL and becoming structurally compatible only after a fresh catalogue;
  manual retyping on every provider and manual row/key changes; retained output-only
  columns explaining later clearing; mismatched rename choices blocking export, with an
  already-present destination and absent source needing no further rename; and an
  environment not declared, with no connection or whose server
  cannot be reached refused 409 naming what to set and never the server or the sign-in's
  values.
- `tests/test_workbench_routes.py` covers `GET /api/workbench` disabled and enabled, `GET
  /api/workbench/tables` serving the test project's form from its pipeline folder's
  `workbench/` (tables, sample and response tables), 404 while disabled, a missing folder
  answered 409 with its message on both the tables and the form route, 409 with the
  message for a file that is not UTF-8 (on both routes), a misshapen file and a bad
  `[workbench]` table (`form` refused with what replaced it), the structured 422 for a
  table named with a keyword, `GET /api/workbench/form` with every field and the folder's
  revision, a save against the revision adopting the new one and reaching the tables, a
  stale save refused with the pipeline's code and every file untouched (a file edited, added
  or deleted by hand), a save through a junction at `workbench/` refused, a save with no
  folder refused as stale, a save over a folder holding a file its index does not name
  refused 409 deleting nothing, a body that is not a form refused without a write, a form
  whose names the folder cannot hold answered 422 naming each, nothing written, a form
  whose files would not read back answered 422, nothing written, the form routes'
  404 while disabled, a save as one commit on the ledger (its SHA, the written and deleted
  files alone in it, no second commit for the same form, the commit message naming the
  parts, the milestone folding it in and sweeping an edit made by hand and a file added to
  the folder), a save without a working branch captured nowhere, a capture that failed or
  waits on an identity reported on a 200 with the files written, a write that fails half
  way answered 409 naming the file with every file rolled back, two saves against one revision taking turns with the second
  refused, a form saved without Haute's `quote_details` table written with it first and
  every tables answer holding it, a refused form answered 422 with each error's place and
  reason and never the form (a table of the analyst's named `quote_details`), a form
  holding an id twice refused naming it, the repository's lock held through the save's
  write, and the real
  `haute.server` app answering `GET /api/workbench` ahead of its 404 guard and only with
  the session cookie.
- `tests/test_workbench_params.py` covers a params file's header, a column's distinct
  values as written (a leading zero kept, trimmed, blanks left out, once each, in the
  file's order), a byte order mark, a Windows-1252 file as Excel saves one and its
  header offered as written, a header an earlier save mangled refused, what stops
  a file or column giving them (a file missing, empty or in neither encoding, a column not in its header or holding no values, more
  values than the limit, a name that is not a CSV directly in the folder, a project
  with no pipeline folder), and `with_param_options` reading an input column's values
  again, leaving typed values and output columns as they are, and naming the column
  whose file can no longer give them; `tests/test_workbench_routes.py` also covers
  `GET /api/workbench/params` serving a header and a column's values, 409 with the
  message for a column the file does not have, and 404 while disabled.
- Visual inspection of the schema editor checks the light blue name-cell border on quote_reference and quote_option in quote_details and other tables, the numbered, typed and values indexes (including renamed indexes and output-only tables), each shown once under Keys before Inputs and Outputs, with the shared role stated; ordinary fields, store-only columns and an ordinary field named table_index retain their normal border. Check Preview and keyboard focus as well.
- `tests/test_workbench_test_quotes.py` covers the test quotes against a real project (`haute init --workbench` with a pipeline and form that price) and its routes: a quote saved from the sample is one file in deploy's shape whose `input` carries the stand-in identity and whose `expected` is every table a list, captured on the ledger; a name refused for its characters, its length or another file's name in any case; nothing typed refused; replacing refused once the file changed; opening puts values back by name (a tick, a number as plain text, a date as ISO text, a typed index's value as saved, an index of values' rows by value) and names a column the form dropped and a value a changed type cannot read; a run after the pipeline changed is `moved` with each field, a keyed schedule row reordered is `unchanged`, a number within `tolerance_pct` is `unchanged`, a column the form dropped is a removed field, a key held twice is `no_longer_compares`, a pipeline that raises is `failed`; a schedule past 10,000 rows saved, run and accepted whole; accepting refused when the file or the basis changed since the run, and a file edited outside Haute while its acceptance priced left as edited and named as not accepted; deleting refused when the file changed; a file of deploy's shape listed as one the panel cannot open; `build_release` passing with a moved quote and writing its report, failing on a quote that fails to price and on a deploy test quote that does not match, building with no test quotes or no folder; and an automated project's dry run still failing on a moved output. Also: a save, accept or delete decided on another branch refused even where the two branches' files are identical; a save refused once the form was saved again from another tab; accepting refused after a change to the `utility` code alone, to `[deploy] output_fields` alone, or to an artifact's content that keeps its size and modification time; a schedule's answer of two rows against a form whose table is now one row a quote `no_longer_compares`; a file named with `..`, a backslash, a reserved name or reached through a link refused; a saved quote with a `_note` beside it still opened and compared as a test quote; a pricing past `RUN_TIMEOUT_SECONDS` `failed`, its admission released and its release closed when it ends, nothing written by it; a `tolerance_pct` of true, of 5 or not finite listed with deploy's message and failing the build; and a request past `request_limit` refused on save and failed on a run. `frontend/src/stores/__tests__/useWorkbenchTestQuotesStore.test.ts` covers the store: a dirty project saved before a run or a save; an Open dropped when typing happened since, when a later Open was asked, and when the branch changed; results forgotten on a branch change; and a save, a run and an accept answered after 30 seconds still taken as answered, the panel never reporting one as failed while it is under way.
- Review regressions: `frontend/src/stores/__tests__/useWorkbenchPricingStore.test.ts` preserves output-only rows with
  null/non-finite outputs for numbered, typed and values indexes while still rejecting
  invalid keys and filtering input-table rows. `tests/test_workbench_routes.py` exercises the
  HTTP tables response with adjacent Integer values above JavaScript's safe range:
  `_tables_response` sends `sample`, each table's `null_key` and `index_values` through
  `to_json_safe`, so unsafe integers are exact decimal strings in the browser, just as
  preview output values are. Internal `WorkbenchTable` values and pipeline configs remain
  typed integers. The pricing-store test consumes those wire values and accepts distinct
  allowed keys while rejecting a different one.
- `tests/test_quote_book.py` saves typed Integer and Text business IDs, changes the index kind
  to Numbered and checks that reopening refuses excessive gap expansion without changing
  stored rows. `src/haute/_workbench_tables.py::MAX_NUMBERED_GAPS` is 10,000; before expanding a
  numbered input grid, `check_row_gaps` checks the largest positive canonical row
  number minus the number of occupied numbered positions. The same check runs on numbered
  input rows before a save writes anything. More than the limit raises `QuoteStoreError`
  naming table, index, gaps, limit and remedies, and in Preview, before the sample is priced, an
  `UnprocessableError`; no silent compaction. Tests cover the
  boundary, a failed save preserving the previous quote, and a populated schedule beyond
  10,000 rows, which remains supported. Of rows whose keys are no numbers they cover what was priced
  of each and a check that fails one going by its line of the sheet, its key in the store left as
  it is, and `tests/test_workbench_app_changes.py` the app's answer and an Export, with one kept
  above them for a column the form has lost.
- Text index limits apply to typed inputs, request keys, typed outputs and params values:
  `index_text_limit` in `_workbench_form.py` returns the first exceeded limit, 255 Unicode
  characters (`INDEX_TEXT_LENGTH`) or 366 UTF-16 code units (`INDEX_TEXT_UTF16_LENGTH`).
  `indexTextLimit` in `indexText.ts` applies the same rule in the view. Existing messages
  retain their 255-character wording; the additional limit is named as 366 UTF-16 code
  units. SQL Server stores the index as `NVARCHAR(366)` with the existing exact collation;
  other providers retain `VARCHAR(255)`. This reserves the complete primary key's worst
  case: 40 supplementary reference characters (160 bytes), a BIGINT option (8 bytes), and
  366 UTF-16 units (732 bytes). Shared fixtures cover 183 supplementary characters accepted,
  184 refused, and 255 ordinary characters still accepted. Quote-book tests save/reopen
  the accepted boundary on every configured provider and refuse the excess without writes;
  schema tests check the full SQL Server key's declared byte budget.
- `tests/test_workbench_compare.py` covers `src/haute/_workbench_compare.py`, the rules `tests/test_workbench_impact.py` exercised through the impact (`shared_fields`, `compare_quote`, `moved`), moved with it, and `form_fields` and the tolerance; and `tests/test_workbench_test_quotes.py` a table of outputs alone keyed by a typed index answered in another order unchanged, and one of a numbered index whose answer swaps two rows' values moved, its rows matched by number.
- `tests/test_workbench_impact.py` covers `haute app impact` against fake hosts and a fake
  transport answering as two apps: the refusals before any host is reached, no report
  written; no `haute-release` tag on production `no_baseline`, production not reached and
  no token asked for it, the report written; both apps' tokens held before either app is
  asked anything (time passing on staging's answers, production's token already taken
  and its app never asked), and time running out on the hosts' states asking Azure for
  no token; an app that goes unanswered at first, as one starting from nothing does (no answer,
  500, 502, 503 more often than a busy app's tries, 504), asked again until it answers and
  the run then comparing as ever, staging or production; one that never answers refused
  after its five minutes, saying so, no request begun once they have passed whether
  requests take no time or thirty seconds; a sign-in refused, a redirect or a 404 at first
  contact taken at once; and the run's own deadline passing first stopping it as out of
  time; an incomplete record stopping the run; the same release nothing priced;
  no final, bound or actioned quote `no_baseline`; the sample listed across pages, drafts and archived quotes
  not asked for, and cut at `--sample`; each request sent with its own app's release and
  form revision and the quote as production gave it; busy answers retried after a capped wait,
  stopping the run after `BUSY_TRIES`; production answering 0, 401, 409, 503 or a redirect
  to its sign-in mid-run (its release changed after the run read it) stopping the run with the report written and
  the quotes left not compared; a later page of quotes failing, the quotes listed before
  it kept not compared; a page of quotes, a release, a quote or a pricing
  answered 200 in another shape stopping the run; a 404 for a quote that is not its app's own stopping
  it too, and that of an app of an earlier Haute, a real app's for an address it has not,
  `no_baseline`; time running out before production's
  token, which is never asked for; `shared_fields` pairs the indexes separately from ordinary
  output columns, so reusing a renamed index's former name for an output is an addition
  (and the reverse a removal), never a shared field. Tests cover both directions and the
  ordinary shared outputs' value changes. The SQL migration tests also combine an index
  rename with a type change on every supported SQL dialect: the rename is emitted and
  the manual reshape step records its paired previous column name in `Step.was`, which
  the note uses for both earlier-form structures and live database catalogues (whose
  columns carry no index flag). Live catalogue tests cover retyping with and without a rename.
  `shared_fields` over tables and columns added, removed and
  kept, a table one release has one row per quote and the other many reshaped in both
  directions (a many-row answer of one row included), an index renamed between the
  releases paired whatever its name, and indexes of different kinds or types `unmatched`;
  `compare_quote` on a one-row table, a many-row table matched by its index with rows
  added and removed, a renamed index with the answers' rows in different orders matched
  by value, an `unmatched` table no longer comparing, a key held twice and a
  key empty, a numeric key written whole on one side and decimal on the other matched,
  true never the key 1, numbers within and beyond the tolerance, from zero, a bool never a number and
  an empty value against a value; production failing a quote left out, staging refusing
  one named, staging failing one exiting 1 with the report written beside the quotes that
  compared; the deadline passing during a request and during a wait, leaving quotes not
  compared and keeping an earlier failure; the report's percentages (none from zero, from
  empty or across kinds, a negative production value's size the denominator) and a
  refusal whose app message holds a distinctive typed value that the report does not
  repeat; a policy, two MTAs of it, one dated before the other, and its cancellation, sold on one release,
  given by production on a second and priced on staging on a third, as production prices them once it is
  given that one, whatever became of the index that knows its rows by, a table production's form no
  longer has among them, and one whose rows are further
  apart than a numbered sheet takes refused; production asked for the rows of each table only the release
  has; why the release could not open quotes said in the app's words, once for all of them; and, through
  two real apps serving releases of different forms on SQLite stores,
  a final quote saved on production priced on both: a column staging adds left blank and one
  it drops left out; and none compared where the release's script leaves a change of type to be made by hand
  or the release renames the quote's reference;
  and the credential `AzureContainerApps` builds for each sign-in: a service principal's
  bounded as its client is, and the Azure CLI's with its process bounded.
- `tests/test_workbench_rollout.py` covers `haute app rollout` against a fake
  `ContainerAppHost` and a fake `fetch`: each preflight refusal with nothing changed (another
  host, an environment not named or left empty, an image named by tag, no commit, the
  subscription unset, one or two of the service principal's variables set naming those
  unset, none set with no `az` on the path naming both ways, none set with `az` taking the
  Azure CLI's sign-in and all three the service principal's whether or not `az` is on the path, each sign-in's credential that one kind alone, the Azure CLI asked for the app's token with the sign-in's subscription and the request's bound (`az` stood in for at the credential's subprocess), an `az` that is not signed in said as the rollout's failure naming both ways, nothing given at all naming the subscription and both ways in one refusal, multiple revision mode, two containers, no address outside its environment, no Entra ID
  client ID, no token; `--from` with no record, a partial one, a tag-named image, another
  commit and a source not running the recorded image); the switch left to Azure (nothing
  deactivated before the image is set, with a suffix of its own, two
  rollouts with the clock fixed to one second getting two suffixes; the old revision serving
  until Azure names the new one its latest ready revision, and nothing checked before then;
  every request of the check sent to the revision's own address, then the app's own asked
  until that revision answers it, the old revision's answers there asked again whether they
  name another release or the same one; an app's address the new revision never answers, a
  revision's address nothing answers at (the failure naming the address to reach) and a
  revision Azure names no address for each failing; one deadline held by both addresses,
  requests taking time as waits do: none of the check started once it has passed, whether
  the forged request, the signed one or the app's address, and an answer the new revision
  would have given after it never asked for; an
  app updated release after release, a failed release between two that work leaving the one
  before it running and recorded, and nothing ever deactivated; a new revision never ready
  within the deadline failing with the old one still serving, and a recovery reported only
  once Azure serves the previous image again; a re-run held to the revision it finds; the image put back the
  one the active revision served, when the template names another; Azure answering another writer's revision
  refused; the deadline spent from the adapter's first request; a revision provisioned past
  the deadline failed; every request given what is left of its bound and refused once it is
  spent, the retry policy's wait capped at ten seconds; the image put back the serving
  revision's when another active revision is on its way out; a redirect elsewhere than the
  sign-in, by host, path or scheme, no
  refusal; `fetch` against a loopback server stalling, cutting a body short, and cutting an
  error's body short); a re-run of an active,
  provisioned revision on the image rolling nothing, its failed check and a revision degraded
  to the end of the wait each undoing nothing; an inactive revision on the image rolled again to a new revision; the
  update refused before a new revision exists setting the previous image again; an image reference past 256 characters and an app with no room for
  the record's tags refused before anything changes; an update or a
  provisioning past its deadline, a provisioning failed or a revision degraded to the end of
  the deadline, a `/health`
  that never answers, a stalled request, a forged principal answered 200 or redirected
  elsewhere than the sign-in, a signed-in request refused, a forged or a signed request
  never answered, another release and quotes closed
  for another reason, each rolled back to the previous image on a revision of its own, the failed
  revision never deactivated, or, with no image to go back to, its own revision deactivated
  and nothing changed when it made none, and a rollback that fails naming the app's state; a revision reported
  failed for a read and running again after rolled out, put back and re-run all the same,
  one reported as failed to activate waited on like any not ready (then running: rolled
  out, never checked while so reported; so to the deadline: failed there saying so, in a
  rollout and in a re-run),
  one failed to the deadline on a host that refuses a read once its bound is spent still
  failing with the states last read, as does one whose last reading the bound cut apart,
  reads taking time; a re-run bounding the host for its wait and lifting the bound before
  the record;
  and one reported failed while Azure names it latest ready never checked; the forged and
  the signed request asked again while unanswered or answered a 5xx, the clock moving as
  they are asked: the first dropped and the second refused completing the rollout, every
  attempt unanswered failing as an app that gave no answer and never as one that took a
  forged principal or refused the sign-in, a forged request let through after a 5xx failing
  at once and one let through first never asked again, a signed request answered 503 and
  then its release passing and one refused failing on its first answer; a `/health` the
  host refuses to the deadline (401, 403, a redirect to its sign-in) failing with the
  sign-in remedy, at the revision's own address and at the app's, and one answered a 5xx,
  by another revision or by no server to the deadline failing without it; quotes closed by a
  store mismatch left running, recorded and failed naming each difference, only once the
  app's own address has answered as the revision (asked while the old one answers it), a
  mismatch at an address the revision never answers never recorded: rolled back in a
  rollout, and in a re-run left as it was, nothing changed; every 5xx the forged and the signed request can get, not 503
  alone, asked again; an app updated release after release while Azure still runs the
  revision before the last; another revision
  made latest before the guard looks, never undone nor recorded over; and the record set,
  the app's other tags kept, only after a rollout that stays. The forged principal is held against the real app's middleware, which
  accepts it when it reaches the app unchanged. `AzureContainerApps` is held to the SDK with
  a fake client: the state it reads, its latest ready revision told from its latest one
  and a revision's own address among it, the revision suffix and image it sets, the deadline it waits on the update, the tags it records and the scope it asks a token for.
- `tests/test_cli_init.py` covers a workbench `haute init` writing the table, its host and
  the one provider for dev, staging and prod, `[deploy.container]` and no endpoint settings,
  `connections.toml` for each provider and sign-in, the blank form folder in the pipeline
  folder and the workbench's workflows, and reporting them, refused with nothing written
  when the pipeline folder is a junction to a folder outside the project, a plain
  `haute init` writing
  none of them, a re-run answered for automated pricing leaving the folder and
  `connections.toml` and pruning the workbench's workflows, `--workbench` re-run in an
  automated project giving it a workbench and leaving its pipeline, a re-run on the other
  database writing `connections.toml` afresh, and the questions asked at a terminal; `tests/test_scaffold.py` covers
  `workbench_haute_toml` and `workbench_table` parsed and read as the workbench config reads
  them, with no `form` key, `connections_toml` for each provider and sign-in read as the
  connections reader reads it, the blank folder's files reading as the blank form, the
  workbench's workflows parsed for each provider with no endpoint deploy, and the triggers
  the same as an automated project's.
- `tests/test_workbench_app_test.py` covers the packaged app's test on SQLite and, where a
  server engine is given, on a database of the run's own, and `_reached` against an engine
  that refuses its first connections: asked again until it connects, the last refusal
  raised once the wait is spent, whether the time went on the waits between or on
  connections slow to be refused, and an error that is no refused connection raised at
  once. A test quote whose rows, or those of the version it changes, are numbered further apart
  than a sheet takes fails before anything is priced.
- `tests/test_scaffold.py` also covers Azure DevOps' workbench pipeline parsed: every step
  no stage started by hand naming a `dependsOn`, in any generated pipeline, the workbench's
  production stage held to main by its `condition`; every step
  that reaches Azure an `AzureCLI@2` task under the connection named, the publish, the
  rollout and the impact each a task of its own and production's rollout a fourth, no
  `haute-credentials` group, no `env` naming an `AZURE_` secret and no `docker login`, and
  GitHub's and GitLab's unchanged; each task's script run in a shell with `az`, `uv` and
  `docker` stood in for: the registry login given the whole login server, an ordinary one
  and one with a domain name label, the rollout given the digest the publish printed last
  and the subscription `az` names, and a subscription `az` cannot read failing the step
  before the rollout or the impact runs;
  and each provider's files with a runner named, every job on it, and without one, as
  they were.
- `tests/test_scaffold.py` also covers the dev stage: `workbench_table` writing
  `[workbench.app.dev]` empty beside staging's and production's, and `workbench_haute_toml`
  `[ci.dev] service_connection` for Azure DevOps alone; an automated project's files holding
  no dev stage and no `DEV_` name, and a workbench's parsed: GitHub's
  `release-dev.yml` run by `workflow_dispatch` alone, its job on no branch condition and no
  `needs`, in the `haute-app-dev` concurrency group, a `DEV_` secret the repository lacks
  ending its login step naming the secret before any login or build; GitLab's `deploy-dev` with `needs: []`,
  the `haute-app-dev` resource group, rules for a merge request's pipeline, the default
  branch and a pipeline run by hand (`web`), every one manual and allowed to fail, and the
  jobs each pipeline holds, found by evaluating every job's rules: a pipeline run by hand on a
  feature branch holding `deploy-dev` alone, one run by hand on the default branch holding
  the default branch's jobs and `deploy-dev`, and a merge request's the validate jobs and
  `deploy-dev`; Azure DevOps' file declaring the `deployToDev` boolean parameter, false by
  default, every stage but `DeployDev` in every run and `DeployDev` alone under the template
  expression on it, with `dependsOn: []`, no `trigger` and no `condition`, a deployment
  under `dev`, its two `AzureCLI@2` tasks under the dev connection and no other task under
  it; on GitHub and GitLab the dev job given each of the host's secrets from its `DEV_`
  secret and no unprefixed one, and no other job naming a `DEV_` secret; the dev stage's
  script run in a shell with `uv` and `docker` stood in for, rolling dev out to the digest
  the publish printed last, on GitLab with the unprefixed variables also set, as a
  protected branch's pipeline sets them, and the commands still given the `DEV_` values, and
  a `DEV_` variable unset ending the job naming it before the registry login; and
  `app_env_example` naming the `DEV_` secrets and `ci_secret_names` with `dev` alone, none on
  Azure DevOps.
- `tests/test_workbench_config.py` covers `dev_app`: None for no table and for both keys
  empty, the app for both named, and one named alone refused naming the other;
  `tests/test_cli_ci.py` covers `haute ci update` writing the same CI files and
  `.env.example` whatever `[workbench.app.dev]` holds, filled in, by half or empty, and, on
  Azure DevOps, refusing an empty or unusable `[ci.dev] service_connection`, nothing
  written, and `haute ci secrets` checking and setting the `DEV_` secrets from `.env` with a
  dev app;
  `tests/test_ci_secrets.py` covers the Push's secrets (`remote_secrets`) naming the `DEV_`
  secrets once the dev app is filled in, and a dev app named by half refused as settings
  that cannot be used.
- `tests/test_api_contracts.py` holds the three workbench paths, five routes, in the API's
  fingerprint.
- `frontend/e2e/workbench.spec.ts` drives the journey in a browser against the real server:
  the workbench switched on for the project and its sheets written, the scaffold's Quote
  Input and Quote Response replaced through the API by a Workbench Input, a Transform and a
  Workbench Output, the view opened, the schema read, a Collection dragged out of the
  palette onto the sheet and given its fields, drawn while building as a new quote, the
  sample typed and priced live in Preview with no Price or Clear, Build a new quote's again,
  a column added to the schema, and Save writing the component, the sample and the column
  to the form folder and then the pipeline, each with its toast, neither workbench node's
  config file holding a copy; and an Export's workbook of cells, its cells' rows dragged by
  a grip and moved with Alt+Down, one's settings open and staying open as it moves, its Field
  and Add a cell searched in `ColumnSelector`, a tick's True/False set to X / blank, and Save
  writing the cells in their new order to the component's file; its project and pipeline from `frontend/e2e/workbenchProject.ts`.
- `frontend/e2e/app-quotes.spec.ts` drives the underwriter app in a browser through `haute app
  serve` on the journeys' project, its page built by `frontend/e2e/appServe.ts`: a quote made,
  typed, priced and saved, its rows read from dev's SQLite file with SQL, the values in the
  form's input table and the price in its output table under the quote's reference and option;
  marked final; bound, holding the same rows, and the bind undone giving a reason; reopened
  giving a reason, changed and saved again, a draft again with the new value and each step in
  haute_activity; bound again and renewed from its policy's page under its own reference, its
  rows' terms read with SQL, both terms on that page and one row for them on the Quotes page;
  a detail amended while it was final, with nothing asked, and once bound its premium, shown as it is
  typed and asked about first; changed by an MTA, its date sent from the box's
  own calendar button by Create and by Ctrl+S, by one after it and by one dated between the two,
  charged from each day it changes the premium, the panel's heads and its override box in view on a
  screen too low for its lines, and cancelled from inception, two charges
  typed over and kept; another quote whose Save stands still as a value is committed,
  archived and brought back, then archived and its reference keyed again, the new one its next
  option and the archived one not restored beside it; and a column added to the form, in its table
  once the app starts again, the quote opening at its address.
- `frontend/src/stores/__tests__/useWorkbenchStore.test.ts` covers loading through the
  generated contract (with the form's path), the untouched store while the workbench is not
  enabled, the failure toast (also for a contract violation), `showView` refusing the
  workbench's view while it is not enabled, and `refreshTables`: nothing while not enabled, the
  numbered fetches and the one that publishes, the sample each keeps, the kept tables with
  one toast when the newest fetch fails, `awaitTables` settling with whether the newest
  fetch published, a superseded fetch taking the newer one's outcome, and the node-data
  epoch raised by a fetch that changes what the workbench nodes are given and by no
  identical refetch; and `noteSample`: the sample published for the editor's reads, the
  first one noted raising nothing, a change while the workbench shows raising the epoch only
  when the pipeline's view shows again, a change while it shows raising it at once, a
  sample changed back raising nothing, and the structural version never moving.
  `frontend/src/api/__tests__/client.contract.test.ts` covers `workbench_sample` sent with a
  preview while one is held and left out while none is, and
  sent with a trace and the Rating Step's levels.
- `frontend/src/utils/__tests__/workbenchTables.test.ts` covers the ports (each table with a
  column, by name, in order, once; a Workbench Input's input tables and a Workbench Output's
  response tables; none before the first fetch or for another node) and
  `workbenchDisconnections` (a connection kept wherever its table moved, one to a table
  renamed or gone removed by the node losing it, one from no table removed, a Quote Input's
  and one through a submodel's boundary never);
  `frontend/src/hooks/__tests__/useWorkbenchConnections.test.tsx` the fetches on enabling and
  on each adoption, a connection to a table a fetch dropped removed outside the undo history
  and reported, one an undo brings back removed again, nothing before the first fetch or
  against a fetch made for an earlier document, nothing while the document cannot change,
  `holdConnections` for a save before any render, a Workbench Input inside the shown
  submodel held but its boundary connection left, and a Quote Input's connections never;
  `frontend/src/panels/__tests__/NodePalette.test.tsx` the palette's swap while the workbench
  is enabled, dragging the plain default config; `frontend/src/nodes/__tests__/PipelineNode.test.tsx`
  a workbench node's ports from the store; `frontend/src/utils/__tests__/editorIdentities.test.ts`
  a Workbench Input's edge named by its handle and its identity request holding none; and
  `frontend/src/__tests__/editors/WorkbenchInputEditor.test.tsx` and
  `frontend/src/__tests__/editors/WorkbenchOutputEditor.test.tsx` the panels on each fetch's
  tables, none before the first, the sample note, and each column's border for a missing
  column, a mistyped one, a filled one and a frame not previewed yet.
- `frontend/src/__tests__/App.integration.test.tsx` and
  `frontend/src/__tests__/App.backgroundJobsIsolation.test.tsx` stub the status as not enabled;
  the first enables it for the host's case: the switcher at the bottom of the palette, the
  pipeline editor hidden and inert while the view shows, the toolbars swapped, Ctrl/Cmd+S
  saving the form's edits and then the pipeline, the way back, Commit in the workbench's
  toolbar saving the form's edits, fetching the tables afresh and removing a connection to
  one the form no longer has before saving the pipeline and opening the milestone modal,
  Commit refused with no pipeline saved when that fetch fails, Save in the pipeline toolbar
  saving the form's unsaved edits and then the pipeline, keeping a connection to a table
  the form still has, Save refused before the form is saved while the document cannot be
  saved, two Saves pressed while the first waits on its fetch of the tables saved in turn
  with the pipeline saved by both, Ctrl/Cmd+S
  during the assistant's turn refused before the form is saved, and a turn that starts
  while a Save waits on the form's save refusing the rest of it with no pipeline saved.
  `frontend/src/__tests__/App.workbenchLazy.test.ts` guards that the view, its toolbar, the
  schema editor, the form store and the form's operations are loaded lazily.
- The view: `frontend/src/stores/__tests__/useWorkbenchFormStore.test.ts` covers reading
  through the contract (once), a read that fails or breaks the contract, a form grown to
  open read as unsaved with a warning, saved as read, and a sync adopting one the same way,
  the file read again at each change on disk announced or connection (`formChanges`),
  adopted while clean and stale under unsaved edits, edits with undo
  and redo and `dirty`, the `MAX_HISTORY` cap, a form installed from elsewhere as saved and
  no read, a burst and a gesture as one undo step and
  a gesture that leaves the form as it found it recording nothing, redo kept, `dirty`
  worked out as a gesture ends, a gesture
  under way finished first by an edit, an undo or a redo, a save against the revision (the PUT's body,
  the new revision, the toast, the tables fetched again, the next save quoting it), edits
  during a save staying unsaved, a stale refusal keeping the edits until a reload, any
  other failure's toast, no save, edit or snapshot before the form is read, nothing undone
  or redone with nothing to, the toast naming the form folder the status gives, a save
  whose turn finds the form being read again saying so, a stale refusal after a save whose answer was lost taking the folder's revision when the folder holds what that save sent and staying stale when it holds something else, each read counted and no save or undo, the capture reported (the ledger
  commit, each warning, the identity prompt and the file kept for a capture, a flush
  saving nothing again), `flush` saving only unsaved edits and refused with a refused
  save, `dirty` mirrored onto the
  workbench store for the editor's guards, and `sync` (the same revision, a changed file
  adopted while clean, stale while dirty, no request before the form is read, its turn
  after a save in flight, a failed read's toast);
  `frontend/src/stores/__tests__/useWorkbenchViewStore.test.ts` a sheet shown on the sheets
  section in either mode, either mode shown on the sheets, `activePage`, `shownPage`,
  `previewSections` (the sections that show, in order, each with only its components
  that show), the sheet's panel, a section's panel and a selected component never open
  together, `movingSection`, the pane forgotten for a component the form no longer has,
  the zoom within its bounds and in whole percents
  whether set, stepped or fitted (nothing to fit to without a viewport or a form, the
  sheet chosen while building, and in Preview the sheet that shows for the sample or the
  underwriter app's quote), the sheets fitted after a read of the form and never after a
  save or an undo, and the panel's width kept; `frontend/src/utils/__tests__/workbenchForm.test.ts` the pure operations and
  `schemaProblems`;
  `frontend/src/workbench/__tests__/SchemaEditor.test.tsx` the editor
  (tables and types listed, read only as in Preview, every table fixed, a table still
  collapsing and a column's details opening with their fields disabled, a table added with its name focused and both Inputs/Outputs headings and an Add column under each, a Keys heading for its automatic keys; empty blocks create no ports or extra edits; adding to either side adds and focuses its first Text column in one edit and creates only that side's port, a many-row output-first addition moving identity and a renamed index in the canonical schema while they remain under Keys, undo restoring both empty blocks and no ports, removal clearing that side's port while preserving its heading and Add column, and a drag onto an empty side's heading or Add column populating that block; Enter on an index name only commits it; Preview and search show no Add actions; a rename committing as one
  undo step, rows changed and the index given and taken, the type marker, the index's Integer and Text alone and its kind chosen only through its config button (absent while closed, open/close without an edit, each choice one undo step, params controls appearing in the same panel for A row for each value, and disabled in Preview), no key icon on any column, a column dragged into the other block, Enter
  in the last column adding a column and in another only committing, Alt+Up moving one, Alt+Up moving a table with its name keeping the
  focus and nothing above quote_details, a table or a column dragged by its grip, none on
  quote_details, the index or quote_details' columns, a column never into another table nor the index out of the inputs,
  a column's label, help, rules, placeholder and
  number format (separators ticked under General making it a Number, no format on the
  index, no placeholder for True/false or Date), removals with their confirmations (a
  column or table a condition tests asked about too), the index, problems, collapsing,
  and Haute's `quote_details` table kept as it is, its columns taking labels and help and
  the typed ones rules, `expiry_date`'s when cover ends and `transaction_type`'s for how long a bound
  quote can be amended, each no other column's; a column's summary its rules alone, or an output column's
  required, never "row number" or "set by the app", under its name, its range and default in its format and its format named
  in any table; allowed values read from a params file, its file and then its column,
  as one undo step, taken away by the blank file, read again by the refresh icon, a
  file that cannot give them said under them, no box to type them in, and values
  typed in, as an older form holds them, named among the table's problems; a row for each
  allowed value offered on a many-row input column that has them, ticking it unticking
  the table's other, and "a row each" in its summary; no hint text in a column's details; a group typed and offered from the
  table's others; a default by type, a tick, an allowed value or typed, offered on a
  one-row input table's column alone, not on the columns the app sets; Required offered on
  an output column as on an input one and kept as a table is made an output; and the
  managed and storage-only quote_details columns hidden without changing the stored
  form, nine fields counted and shown, keys having no configuration button; Where it's used on every column, a key's and in Preview too, listing the sheets using it in their order, a sheet listed while its own Show when tests it, its sections whose Show when does and its components (shown, a Chart's row labels, Show when, an Import reading it, an SQL Import's parameter, an Export of its table) by name alone, one component once, the holders listed being those Remove counts, a column nothing uses saying so, and opening it closing the column's Label and rules without an edit;
  Keys shown once before Inputs and Outputs in Build and Preview for
  one-row and many-row tables, input-only and output-only tables and quote_details, ordinary
  fields excluded from Keys even when named table_index; search matching only a key keeps
  its Keys group and hides the input/output groups, while a non-key match hides Keys;
  key grouping itself changes neither the form nor undo history);
  `frontend/src/workbench/__tests__/WorkbenchView.test.tsx` the view's states, the stale
  banner, the shortcuts and the panels beside it;
  `frontend/src/workbench/__tests__/WorkbenchToolbar.test.tsx` its controls, Source over
  Pipeline, Undo and Redo and the zoom in the pipeline toolbar's places, Save and
  Commit through the host and off while editing is disabled;
  `frontend/src/workbench/__tests__/ViewSwitcher.test.tsx` the switcher; and the two
  editors' tests the "Edit in Workbench" button.
- The sheets: `frontend/src/utils/__tests__/sheetGeometry.test.ts` covers the grid, moves
  kept on the sheet, resizes from each handle and by the keys (`grownRect`), the first
  place free (`freePlace`: an empty section, beside a component, below one where the sheet
  is too narrow, above another where it fits, below them all, as wide as the sheet), the sheet's least width
  and its height, the fit of its width, the sections stacked, with a bar above each and without, `cutRun` and `clearLine`, the section at a height (above them all, at each section's
  top, inside one, below them all), a section's least and fitted heights, and
  `readingOrder` (row by row, each row left to right, a component starting above the
  middle of the row's topmost one in its row, a tie in the order given, the input
  untouched); `frontend/src/utils/__tests__/workbenchForm.test.ts` also a Collection's
  look (the look it shares with a Table taken, a Table's own refused) and a Table's and
  a Collection's column looks (given, changed keeping the rest, a new one last, one set back to the Table's own or
  cleared taken away, kept as its column moves, dropped as its column is unticked, removed
  or its table removed, a column shown again starting plain, and refused on a Chart or
  a column it does not show; a Show when set, kept by Clear, emptied to always and so
  taken away with a plain look, its conditions dropped with the columns they test and
  pasted without the columns gone, and its uses counted by `conditionUses`), the sheets (named in
  turn, as wide as the last, holding one section, renamed, moved, the last kept, a width
  set and never below what their components reach or 240, the form given back as it was
  for a width that changes nothing or is not a safe whole number, a component added,
  placed, moved or copied kept inside it, and one wider than it or resized past its right
  edge widening it, never narrowing), the sections (created named in
  turn on their sheet, added at a place and at the end, split at a line (the components at
  or below it moving, their places kept, the one above pushed down by what straddles the
  line, which the palette never asks), renamed, their Show when set, a
  height set and never below what their components reach or 48, fitted, the form given
  back as it was for a height or a fit that changes nothing and for a height that is not a
  safe whole number, moved, removed
  with their components, a sheet's last kept, `findSection`), a section growing to hold a
  component added, moved, resized, duplicated or placed into it and never shrinking, a
  component placed into another section drawn over its components and the one it left
  keeping its height, the components (created with their kind's layout, a Table
  with `TABLE_OPTIONS`, a Chart with `CHART_OPTIONS` and a Heading with `HEADING_OPTIONS`,
  updated with the kind guards, a Heading's among them, duplicated, pasted (into its own
  section past a copy already there, into another sheet's section where it sat, kept
  inside a shorter section, the original untouched), removed), their names (a new one
  its kind's word and the first free number, `table_1`, then `table_2`, a number taken
  only in another case skipped too; a copy, duplicated or pasted, named by `copyName`,
  `layers` as `layers_2`, `table_1` as `table_2`, `layers_2` with `layers_3` taken as
  `layers_4`; `renameWidget` taking an identifier and refusing what `componentNameProblem`
  names, blank, `2nd`, `con`, `COM1` and another component's name in another case; a
  component moved within its section, to another section and pasted on another sheet
  keeping or taking a name as said), the fields
  (toggled, moved, refused on a Heading, which `shownFields` gives none and a column or table
  removed passes by), a Collection's spacers (added after the last field, two at one
  place, moved among the fields, removed, keeping their places as a field is unticked or
  its column or table removed, a field ticked going after one at the end, refused on the
  other kinds), a Chart's `category` (counted by `fieldUses`, set to
  null with its column or table), `chartGrain`, `plottable` and `labelColumns`,
  `widgetName` (a Heading by its text), `widgetProblems` (a Chart's and a Heading's among
  them), and the conditions (a sheet and a component created always shown,
  `setPageShowWhen` and `updateWidget` with `show_when`, a column or table removed taking
  the conditions on it with it, a section's and a Heading's among them, `conditionUses`, a
  section's and a Heading's counted, each condition problem of a sheet, a section and a
  component, a sheet waiting on a column only a Chart plots, a section waiting on a column
  only inside itself, a number match asking for more conditions than it holds, and
  `conditionText` and `showWhenText`); `frontend/src/hooks/__tests__/useListReorder.test.tsx` the shared
  drag-reorder hook; `frontend/src/workbench/__tests__/SheetCanvas.test.tsx` (on the
  fixtures in `frontend/src/workbench/__tests__/fixtures.ts`) the sections stacked under
  their bars and the components drawn in them where the form places them, a Section
  dragged out of the palette (its line, splitting a section where it lands, in before a
  section from its bar, after the last, selected, one undo step, a click adding nothing),
  nothing dropped where the schema's pane covers the sheet, a component or a Section,
  a component added by Enter or Space on its palette item (at the first place free in the
  sheet's first section, beside one and below them all, the section growing, selected,
  focused, one undo step), a Section after the selected component's and a component into
  that section once selected,
  the problem
  frame, selection (the frame taking the focus, a press on the viewport's scrollbar
  keeping it), the sheet read section by section, each bar before its components, a drag
  moving one snapped and divided by the zoom as one undo step, a sideways drag under a
  section whose height is off the grid staying on its row, a drag ended by a release
  outside the window or the window's blur, a drag followed as the sheet scrolls under it, a drag into the section below and back up into the
  one above, kept inside the section it lands in and staying under the pointer, a drag of
  a component that starts in a lower section measured from its section's top, a value typed
  in a cell or a panel's title and not yet committed kept as a component is dragged or
  resized (an undo taking back the drag alone), a Table's rows typed in the panel and not
  yet committed kept as the empty sheet is pressed and the panel closes, a section's title or height typed and not
  yet committed kept as a Section is dropped or its handle dragged (each its own undo
  step), a drag brought back where it began recording nothing and keeping redo, an undo
  during a component's drag recording and undoing it, the pointer no longer followed, a Section
  dropped less than 48 down a section going in before it or at the first clear line that
  far down, its line drawn where it starts, a resize
  by a handle at its minimum (a Collection's,
  and a Heading's 80 by 24) and one past its section's bottom growing it, a component
  dragged right stopping at the sheet's right edge and one resized past it widening the
  sheet, a component dropped out of the palette past the right edge, or beside the sheet
  on its left, kept inside it, its ghost drawn there, and one wider than the sheet widening it, a component
  dragged out of the palette and dropped (the chip, the ghost, a click adding nothing, a
  Chart and a Heading at their sizes; the ghost over a lower section drawn where it lands
  on the sheet), the
  fit (the sheet's width, drawn at it whatever the zoom from the viewport's top-left
  corner, the viewport scrolling
  across it while wider; a very wide sheet at the zoom's minimum), the components in reading order whatever
  the form's order, in Preview too for those that show, the one added later drawn over
  another it overlaps, the selected one over both and the drop's ghost over all, the
  keyboard's focus and the selection kept on a component moved past another, a
  right-aligned Heading's eye on its left, a component the sample hides drawn faded
  with its struck-through eye and one that shows with its eye, one on a sheet a new quote
  hides faded for its own conditions alone, and Preview (nothing
  selected or moved, no drop, no section bars, the quote typed, a component the quote
  hides not drawn, its place in its section left empty, and drawn again once a box is
  ticked, a section the quote hides not drawn and the sections under it moved up to close
  its space, then back down once it shows, a section the sample hides drawn faded while
  building in its place, the sections, their places, the sheet itself and a component's
  fields held while a pointer is pressed, never faded, until a turn after the release, the section holding the
  focus kept in place on the screen as a section opens above it, a Heading's text drawn
  and a blank Heading only its problem's frame, and the note while no sheet shows);
  `frontend/src/workbench/__tests__/SectionHeaders.test.tsx` the bars just above their
  sections while building, each first in its section, numbered and named, a press selecting a section and Enter or
  Space opening its panel, a bar dragged to another place as one undo step and a click
  moving nothing, Alt+Up and Alt+Down keeping the focus and nothing past either end,
  Delete with its confirmation when components are in it and never the last, the selected
  section's handle alone, dragged (snapped, never below what its components reach or 48,
  one undo step, and nothing recorded, redo kept, for a drag held at 48 or brought back
  where it began; Ctrl+Z during the drag recording and undoing it, the release doing
  nothing, so undo and redo keep their direction; Ctrl+Z during a bar's drag ending it,
  nothing moved) and double-clicked to fit, a handle and a bar dragged at the zoom and
  wherever the sheet sits on the screen, a section moved past another only once the
  pointer passes that one's middle, up or down, a bar's own keys kept from the sheet's
  shortcuts, a section's eye struck through and its bar faded while the sample hides it,
  its problem marked, and its conditions and its problem told to a screen reader as the
  bar's description;
  `frontend/src/workbench/__tests__/SheetCanvas.redraws.test.tsx` each step of a drag on a
  form of fifty components, a Table of fifty rows among them, redrawing the component it
  moves alone, and its release nothing;
  `frontend/src/workbench/__tests__/steadyPreview.test.tsx` the value held while the
  primary button is pressed on the viewport and let go a turn after its release or cancel,
  a context menu or the window's blur, never as a field in it blurs, a press outside the
  viewport, on a select or of another button holding nothing, nothing held while not
  active, and the
  scroll kept by the focused section's move at the zoom, else the first section in view's,
  from the position recorded before the draw, none for a section no longer drawn, and none
  on another sheet or zoom;
  `frontend/src/workbench/__tests__/PageTabs.test.tsx` the tabs, adding, renaming,
  moving (a tab dragged onto another, Alt+Left and Alt+Right keeping the focus, nothing past
  either end, none in Preview, the selection kept by a move before any sheet was chosen),
  Left, Right, Home and End going from tab to tab round the ends and showing each, in
  Preview too, Tab stopping at the showing tab alone, the tab focused again after renaming,
  no delete on a tab, read only in Preview, a sheet's eye and its faded tab
  while a new quote hides it, whatever the sample holds, and not while a default shows it, the settings mark opening the
  sheet's panel, a sheet's problem marked, and in Preview a hidden sheet without a tab and
  the first that shows marked in place of a hidden one chosen, by the sample or the
  underwriter app's quote;
  `frontend/src/workbench/__tests__/PropertiesPanel.test.tsx` the next component's own
  values, never a value refused for the one before, each kind's Component name first
  (at the top of the Config pane of a Table, a Collection, an Import and an Export and of
  a Chart's and a Heading's list), a name committed on Enter and on blur as one undo
  step, one not an identifier or another component's in another case refused at the
  field with the component's name kept and no undo step, a Table's and a
  Collection's two panes (Config first with the name, the order and the fields, Display with the title, Show when,
  layout, look, header, lines, frame and columns, the pane kept for each component), the
  folds (every fold of every panel closed to start, its body absent until its header is
  pressed, a fold left open staying open for the next part of its kind and not for
  another kind, the identity rows and the Config pane never folded, each fold's summary
  naming only what differs from a new part's, a colour by its label, and its sizes and
  counts always, and a Table's columns opening one at a time), each colour a button
  whose swatches open under it, a swatch or Automatic chosen closing them as one undo
  step, Escape closing them alone, the title and layout, a
  Collection's look (its density and text size, its labels' position, their width only
  while beside and refused outside 1 to 99 percent, their case, size, alignment, fill,
  font, bold and wrap, its boxes' style, weight, colour, alignment and width, its frame's
  weight and colour, and a field's own look from Fields, its label's and box's fills,
  fonts and alignments, width
  and bold, each one undo step), a Table's rows starting its grid in the sample again (fewer, then more, every value typed
  kept, each one undo step), a Table's fixed rows and look, its text size, its header's
  case, size (Auto again too), direction, fill, font, bold and wrap, its lines' style,
  weight and colour (Automatic again too), and its frame's weight and colour, gone while
  unframed, each one undo step, a column's own look from Columns (its columns listed
  closed, one opened to its header's and cells' fills, fonts and alignments, its width
  refused outside 24 to 1000 and blank again, and bold, each one undo step, the column
  marked as having a look, no width while transposed, Clear taking it away, and its Show
  when, a condition added and removed, each one undo step, the column marked with an eye
  and Clear keeping it), a colour
  shown as it is picked and one undo step as the picker is left, a pick an undo finished
  first committing nothing as the picker is left and redone after, a Chart's section (its type, what labels its rows, its
  legend, stacked, horizontal and data labels, those a pie does not take disabled), the
  fields ticked, a Chart's from every table with the columns it cannot plot disabled, a
  table greyed out, the order, a Collection's spacers in it (added, dragged and moved by
  Alt+Down twice keeping the focus, removed, each one undo step, and no Add spacer for a
  Table), the pointer to the schema, a component's Show when, a
  Heading's panel (its text shown and committed as typed, spaces kept and emptied, its
  description likewise, each size's value under its label, its alignment a radio group
  chosen by a click or the arrow keys, which the sheet's own keys never see, its Show when, each one undo step, and no title, layout or fields), the sheet's panel (its title and
  its Show when) closing as a component is selected, its width refused below what its
  components reach or past the safe whole numbers and set as one undo step, its Delete
  sheet disabled for the only sheet and asking first in the editor's own dialog, never the
  browser's (the sheet named, the components in every section counted, Cancel and Escape
  keeping it, Delete removing it as one undo step, the schema kept, the first sheet left
  showing and the panel closed), and the section's panel (its title,
  a blank one kept out, its Show when, its height refused below what its components reach
  or past the safe whole numbers and fitted, a height refused for one section never shown
  for the next, Add section below selecting the new one, Delete section with its
  confirmation, disabled for a sheet's only section);
  `frontend/src/workbench/__tests__/ShowWhenEditor.test.tsx` a date condition's day
  committed once, not per digit, "Always", Add condition
  (and its note with no one-row input column), a column, a test and a value chosen for
  each type and committed as one undo step each, the allowed values ticked for "is one
  of", values typed comma-separated, "1,000" typed into a number column's refused with
  its fault and nothing committed, a test against another field chosen and given back a
  value, offered only fields of the column's type but itself, a Date's days typed and
  refused past 36,500, a test of a row against another column of its row, a condition removed, the match sentence with two or
  more, at least with its number (2 when chosen, 1 to as many conditions as there are,
  shown with one condition while it is a number), a condition whose
  column is gone, Add group (its match the Show when's opposite,
  its own Add condition, its sentence, its removal and its last condition's taking it),
  a table's rows in Any row and Every row with two tests of a row, Add test and a test
  removed, Number of rows (its tests, a whole number committed and anything else refused),
  a total (its kinds, its column and a number committed), and a condition whose table
  switched between one row and many fixed from its column select;
  `frontend/src/workbench/__tests__/useWorkbenchShortcuts.test.tsx` Ctrl/Cmd+S through the
  host with a focused field committed first, the sheet's keys, Escape closing the sheet's
  panel and the section's, their guards, the nudge burst, a nudge kept off its section's
  top and bottom, one held there recording nothing and keeping redo, a drag under way
  finished by a nudge inside a burst, Ctrl/Cmd and the arrows resizing from the bottom-right
  corner (a grid step or a pixel with Shift, a burst one undo step, held at its least size
  recording nothing, the sheet widening past its edge), Ctrl/Cmd+C and Ctrl/Cmd+V (copied with a note,
  pasted as copied past the original, again past that copy, into the selected section,
  onto another sheet, with nothing selected, one undo step each, nothing pasted before
  a copy, from a field, from inside the schema's pane or in Preview), the selection's keys acting
  from the sheet or with nothing focused and never from a panel or a button, and Preview's, undo and redo among them; `frontend/src/utils/__tests__/sheetVisibility.test.ts`
  every case in `frontend/src/utils/__tests__/fixtures/sheetVisibility.json` (as
  `tests/test_workbench_visibility.py` does), `quoteEligible` by every case in
  `frontend/src/utils/__tests__/fixtures/typedQuotes.json`, the visibility memoised per
  form and values,
  `quotedSchema`, the tests each type takes and their words, `valueFits`, each
  `conditionFault`, `withPrice` (a Table of referral reasons, and a section holding it,
  shown while the count is above 0, hidden before the first price and once a price gives
  none, a Heading and an output's field hiding by the price, a many-row output tested as a
  list, an input Collection, and a section holding one, never hidden by the price, `hidden`
  as the rounds left it, and the visibility itself while no condition is on the price),
  `takesNothingTyped`, `neverShown` (a box on its own sheet, a box in its own section, two
  sheets waiting on each other, a box elsewhere, a component in a section that can never
  show left to its section, `any` with one reachable condition, a group's condition, a
  count reached through its table's other columns, a list's tests each needing its
  column, a field shown by its own box but not one shown by another field of its
  component, two fields waiting on each other, shown again through a box elsewhere, a field
  of a component that can never show left to it, and a section waiting on a field that
  cannot show again) and the editor's steps;
  `frontend/src/workbench/__tests__/WorkbenchPalette.test.tsx` the palette (a Section, a
  Heading, a Collection, a Table and a Chart), its collapse with the node palette's and its items
  disabled in Preview; and `frontend/src/workbench/__tests__/WidgetBody.test.tsx` a date
  committed once as one edit, a held value its select no longer allows shown and marked,
  a tick left in a column since retyped marked, a Heading
  drawn as its text with no frame, a heading of its size's level, each size semibold, a
  small one in the secondary colour, its description under it while it has one, each
  alignment, drawn so in Preview too, and with no text the hint on one line while
  building, its description not drawn, and nothing in Preview; a Collection's spacers
  each a gap across its whole width where it sits, the fields after it starting a new row;
  and, through `SheetCanvas`, a field a new quote hides faded while building with its eye
  struck through and its spacer kept, then in Preview a Collection closed up around it, its
  spacer gone with it until a box ticked shows it again, and a Table's columns that hide
  left out of its grid, transposed out of its lines, a row deleted from every table it
  shows, the one whose columns all hide too.
- Charts: `frontend/src/utils/__tests__/sheetChart.test.ts` covers `sheetChartData` (a
  one-row Chart's point per field, typed and priced; a many-row Chart's rows typed into its
  input tables, a row with nothing the quote takes left out, outputs matched by key and
  output tables alone over their answer, the rows named by an input's, an output's or no
  column; a hidden column, text that is not a number, a field it cannot plot and a field
  out of line as gaps; the axis's shared format; `stale`, rows named by priced values
  included), `chartMessage` (nothing to plot, a pie's value below 0 and a pie of 0s, a 0
  or a gap beside others drawn, and columns, lines and areas never refused) and
  `sheetChartOptions` (each
  chart type, stacked and horizontal, a pie of one row and of many, the legend's place and
  when it is drawn, data labels and the tooltip in each column's format, the axis
  formatter, series identified by field); `frontend/src/workbench/__tests__/ChartBody.test.tsx`
  (the runtime mocked) a Chart drawn once and given each new option merged, "Nothing to
  chart yet", no fields pointing at the panel while building and nothing in Preview, a
  pie's value below 0 and its 0s said instead of drawn until it can be, its values for a
  screen reader, nothing while building, the sample in Preview and the underwriter app's
  quote, its dimming, a new option set at once once the runtime has loaded, a resize, a
  redraw on a change of theme, a failure's alert and
  disposal on unmount; `frontend/src/workbench/__tests__/ChartBody.runtime.test.tsx` a
  runtime that fails to load shown as an alert and imported again on the next draw; and
  `frontend/src/panels/explore/__tests__/chartRuntime.test.ts`
  Pie registered and a new option's merge settings passed through.
- The sample: `tests/test_workbench_routes.py` covers a value on a hidden sheet left out of the
  sample `GET /api/workbench/tables` answers; `frontend/src/utils/__tests__/workbenchForm.test.ts`
  a number column's allowed values read as its cells read them, `withCell`, `withSampleCell`, `withSampleRows`, `setTableRows` (a table's rows kept up
  to the last holding anything in any column, an unticked box said to be so among it, and made up to the rows, none with nothing typed, other
  tables as they were), `pricingBasis` (a layout change
  changing nothing, a condition that hides a column changing it, a hidden column
  renamed or retyped changing it, and on an MTA a condition, or the component a field is on,
  that hides something of its policy too), `linedUpOutputs` and `answeredOutputs` (the first's
  answer, another matched by its keys, none without keys, nothing before a price); `frontend/src/stores/__tests__/useWorkbenchFormStore.test.ts` the
  sample as part of the form, unsaved until saved and undone like any edit;
  `tests/test_workbench_price.py` Preview's pricing: the sample priced and charged on the
  posted form, its tables the app's own on one release, a number that is not finite and a
  row with no output left out alike, one quote in memory whatever `in_memory` says with no
  snapshot written, a Model Score read as live on another source, a failure said with the
  step it is in wherever it is found, one past its memory run no second time, each refusal, a Quote Input beside the Workbench Output among them, an MTA
  compared on the other rates in what is left of the time limit and a cancellation charged with
  no pipeline run; `frontend/src/api/__tests__/workbench.test.ts` its request and an answered
  error thrown; `frontend/src/stores/__tests__/pricingLoop.test.ts`
  pricing on the next task, one pricing at a time with one more, cancel and settle; `frontend/src/stores/__tests__/useWorkbenchPricingStore.test.ts` pricing
  as the form stands, a price stale once the pipeline, a submodel, the source, the
  document or the data moves, on the next task after a change, one at a time with one more for the
  latest and the last values dimmed meanwhile, what waits and the one more asked for
  dropped once cancelled, the reason on failure, nothing priced or said while
  nothing is typed in the cells the sheets show, nothing without a pricer or before the
  form is read, and a late answer dropped;
  `frontend/src/workbench/__tests__/gridPaste.test.ts` each type's pasted text read, and
  text it cannot read held as pasted; `frontend/src/workbench/__tests__/gridCells.test.ts`
  rows added where tables lack them, numbered and typed, and 200,000 cells at once;
  `frontend/src/workbench/__tests__/storedCells.test.ts` stored numbers and days, a formula's
  never given, nor any beside an array's, a hidden row, dates from 1904 and formats;
  `frontend/src/workbench/__tests__/FieldGridPaste.test.tsx` a range pasted into a grid as
  one undo step, the stored values dropped after an edit, typing, a deleted row, an Undo,
  a later paste or another quote, two tables' shared index, rows added, outputs passed by, a fixed grid's overflow left out and said,
  transposed, over a draft, a single value, and in the app's quote;
  `frontend/src/workbench/__tests__/WidgetBody.test.tsx` typing into a Collection's boxes
  and a Table's grid with rows inserted above and below a row, one and as many as typed (the box taking no nought or fraction), each as one undo step, and deleted, through its right-click menu, the menu saying Column transposed, the rows it starts with kept by the first
  value typed, in the sample and in the underwriter app's quote, deleted below them and started again
  once the last goes, a starting row deleted with nothing typed, every row held shown, fewer
  than it starts with too, and never fewer than them with fixed rows, a grid showing a
  table a column gives its rows (those rows whatever it starts with, each value as text,
  no menu or delete, and a value typed writing them all with their values), a Table of
  output columns alone (its starting rows of dashes before a price, no menu or delete,
  then a row for each of the answer's rows, nothing to type), a Table drawn as its options say (no row
  numbers, comfortable rows, every gridline, no stripes, fixed rows with no menu or
  delete, a checkbox's cell as tall as its row, its header as written and no frame), a
  Table's own look over the sheets' colours (its frame's colour and weight and its title's
  rule, its header strip's fill, its labels' font, size and weight, the rule under them in
  its lines' colour and weight, its gridlines in their style, the output's line solid, its
  values' size, and a column's own label fill and font, place and width and its cells'
  fill, font, weight and place, an output column's over its shade, each label cell's own
  weight, an index's numbers in its column's font and a group's name in the header's
  weight), its labels turned up,
  down and stacked, wrapped turned and level, the grid as wide as its columns once each
  has a width, and a column's look along its line transposed, with no width, a Table
  transposed (its side labels never bold, its columns `RECORD_COLUMN_WIDTH` wide and
  lined between while `rows`, its lines lined only in a full grid, and an index heading
  its columns in a header row under the numbers, typed there while typed, its own look
  on it), a
  Collection drawn as its options say (its labels beside the boxes, compact boxes and no
  frame), a Collection's own look (its values' and labels' size, capitals, weight and
  wrap, a label's fill drawn as a cell, its labels' width beside their boxes and its
  boxes' width, a box's width leaving the rest to its label, a narrower box under its
  label placed by its alignment, its labels and its values each placed by the
  Collection's alignment and a field's own over it, its boxes' border style, weight and colour on input and
  output boxes alike, its frame's colour and weight, and a field's own label fill and
  font, box fill over the output shade, font, weight, place and width), the sheets' colours (the components' background and borders, a Chart's too, the
  font on titles, labels, values and a Heading, the input and output cells' fills each on
  its own cells, an unframed component on the sheet), numbers in their column's format (an
  output box's and a grid's, a number's options, a percent typed as a fraction, a cell as
  typed while focused), an empty
  cell blank or showing its column's placeholder, a column's help, an output box's value and its dimming, a
  Table's output columns matched by key and dimmed once typed over, the cells marked once
  anything is typed, and while building a new quote's cells, empty but for their defaults
  and inert, a press on
  one selecting the component;
  `frontend/src/workbench/__tests__/WorkbenchView.test.tsx` the pricer set and cleared and
  the pricing scheduled on the basis and on the pricing context, the pipeline or the data
  moving, in Preview and never while building, a pricing
  waiting as Preview is left dropped on the store's own timer; and
  `frontend/src/workbench/__tests__/WorkbenchToolbar.test.tsx` the failure's reason.
- Preview: `frontend/src/utils/__tests__/sheetValues.test.ts` covers filled rows, numbers
  and filled values as the server reads them (every case of
  `frontend/src/utils/__tests__/fixtures/typedText.json`), each rule, a tick or text left
  in a column since retyped marked, a Date's value a
  real day, `quoteProblems` by cell, the basis, `pricedRows` and `formattedNumber`, a new quote's
  values (one-row input tables' defaults alone) and `quoteTyped` (a default not typing, a
  value typed over it typing), `typedIndexProblems` by cell, including a typed index left
  visible while every ordinary input of its table hides: its value alone is typing,
  duplicates still block pricing and saving, and a blank index beside only hidden values
  has no problem. Eligibility and index checks retain the original schema's input-table
  classification and filter the columns read, rather than reclassifying a table after
  removing hidden columns. These cases also run against the server through `frontend/src/utils/__tests__/fixtures/typedQuotes.json`.
  The rows an index of values gives (`presetRows` held
  to every case in `fixtures/presetRows.json`, `withPresetRows`) and their values not
  typing for `quoteFilled` or `quoteTyped`, and each read
  through a quoted schema (a cell left out not filling a row, never checked, counting for
  nothing);
  `frontend/src/stores/__tests__/useWorkbenchPreviewStore.test.ts` the app's quote apart
  from the sample (cells and rows, without history), priced through the quote pricer on the
  next task after a change whatever its cells hold and not again for the same values, a blank quote
  priced not at all, nor one holding its defaults alone, a locked column taking no typing and not making a quote typed,
  what an MTA and a cancellation take from the policy taking none, a saved
  quote opened with its price, read only or not, one that may change and has none priced
  as it opens, a value in a hidden section left out of what is priced and the price's
  basis without it, one more pricing for typing during one and `settle` waiting for both, and for a value
  entered after it began,
  an answer dropped once another quote was opened or the quote pricer went, a failure's
  reason, and nothing without a quote pricer or before the form is read;
  `frontend/src/app/__tests__/UnderwriterApp.test.tsx` the underwriter app's page: the
  release's sheets drawn in Preview with the release and who is signed in and none of the
  builder's controls, no Price or Clear, a quote priced as it is typed through the app's route on the page's form revision
  and release, an MTA as the entry it is, the sheets that could not be opened said, an app whose store does not fit
  opening on the Quotes page all the same, its list saying which tables and columns do not
  fit, as written, and asked for again every 10 seconds until it is read,
  one whose quotes are open opening on the Quotes page and a quote at its address and saying there is no page at
  an unknown one, the quote pricer dropped once the page goes, and the red border framing
  the page of an app in dev, staging, another environment or none, never prod's nor one
  whose sheets could not be opened;
  `frontend/src/app/__tests__/UnderwriterAppRefusals.test.tsx` the quote store's refusals
  as the app's routes answer, through `frontend/src/api/app.ts` with only its requests
  faked: each said where it was met, the app staying open, the list and a quote at its own
  address naming the misfit under its table by its label and name, a save refused keeping
  the quote open with its values in its draft and the write let go, and a pricing refused
  said in the bar on one line;
  `frontend/src/app/__tests__/route.test.ts` each address read and written back, a quote by
  its reference and option, an address naming no quote missing and an unknown list or
  origin read as the default, the page moved and told, `navigate` answering `moved`, `here`
  and `kept`, the leave guard asked and obeyed unless forced, and Back put back while it is
  asked through real traversals, the history's entries kept and Forward leading where it
  did;
  `frontend/src/app/__tests__/quoteValues.test.ts` values one quote however their blanks
  were left, a saved price, one quote by its reference, case included, and option, the
  details the app sets put on the sheets from a quote's details and taken out of values a
  quote is made from, each misfit value and each failing check a refusal names, a repeated
  write superseded known, the Quotes page's columns labelled from the sheets' or by their
  names and their values, a date as a day, what a quote was made from in a sentence, an
  action and its undo in one, an export whose values a save has changed since, drafts
  kept, read, cleared, and none when the browser keeps none or a held write names no
  reference and option, fresh operation keys, the reference's rules, `.` and `..` refused,
  the kept creation and a renewal ticked;
  `frontend/src/app/__tests__/useOpenQuoteStore.test.ts` a quote opened with its price by
  its reference and option, the rows the sheets have no place for or show nothing of named until a
  save leaves them out, a failed open, a
  priced and an unpriced save, a moved price, values typed during a save kept unsaved, a
  save waiting for the pricing to settle and keeping its price, a quote priced on another
  release priced again as it opens, a save over a quote moved on read into an offer with
  the values kept, a page of another release, each value a save was refused for named and
  the write let go, an operation key kept after a lost answer or a server failure and let
  go on a refusal, a lost save repeated before saving what was typed since, each written
  once, a lost save let go when refused and when it had landed and the quote moved on
  since, offering the newest and saving nothing typed since over the version it moved on
  from, a held save from an earlier visit let go as done and what is typed saved over the
  version opened, nothing saved untyped, a held save kept through a note and let go once a
  change moves the version on, an alternative's key asked with again after a reload and let
  go once made or refused, held apart from another quote's, no change during a save nor a
  save during a change, what is typed before and during a change that holds the quote read
  only kept and offered back once it is restored, a Bind pressed again after a lost answer
  sent under its first key, and one asked of another version, or of another quote while the
  first was still unanswered, under a key of its own, an MTA at quote typed into, actioned
  and undone, read only once actioned or out of date, and exported only as it could be
  actioned, nothing kept
  or saved while a quote is being opened, a save's answer dropped once the quote is left, an
  alternative made from
  its source's values without the details the app set for the source, a source that could
  not be read, a draft offered back, restored and discarded, kept apart by reference, case
  included, and option, not offered on a quote that may not change or when the same, and
  put back on the sheets' columns alone naming what has no place, a change over the version
  it moved the quote to holding it read only as it leaves it, each check Mark
  final was refused for said, Validation in the bar red with what fails listed and green once
  the value is typed, the details a change set taken onto the sheets from the
  quote it answers with nothing new to save, a change made only on the quote it was asked
  about, a note not moving the version a save names, answers dropped once another quote was
  opened, a conflicting change, the activity read while the history is open, the one asked
  for last shown, its failure said, and read again as the quote is opened, saved and
  changed, the newest open winning, nothing done with nothing open, each notice dismissed,
  and every quote read only for a reader, who changes nothing;
  `frontend/src/api/__tests__/app.test.ts` the price, an MTA's naming the entry, a creation unpriced with its operation
  key, values, source and reference, a quote and its activity read by its reference encoded
  and its option, and a save over the version it names, each body valid by the generated
  model of the route that reads it;
  `frontend/src/app/__tests__/useQuoteListStore.test.ts` a list loaded and loaded again
  only when asked, its rows kept, an answer to a list since left dropped, the list shown
  loaded again whichever it is, the next page, past the last, failures, and a further page still awaited when another list is opened, which loads its own further page before the first answer comes and is unchanged when it does;
  `frontend/src/app/__tests__/useAppStore.test.ts` the people, none when unread, one
  and one question at a time;
  `frontend/src/app/__tests__/QuotesPage.test.tsx` the table of the references under
  the sheets' labels with each status's count and My work's, each status said, a cancellation
  with no day and a renewal to come with its own, what is in progress and with whom, the statuses, order
  and assignee in the address, the search after a pause and from the address, why a list is
  empty, a failed read with Retry, Load more, Open leading to the policy's page and the row
  itself nowhere, New quote and the Reference order, `/` and `N`, neither from a
  focused select, a reference archived from its row with Undo sent what that archived, by the
  first click of a double click alone, one past Draft refused, as listed and as the server says,
  a name its column cuts short said whole when it is pointed at, and a reader offered nothing
  that changes a quote;
  `frontend/src/app/__tests__/PolicyPage.test.tsx` the policy's page: its head and each term's
  entries, each option with a row for every step before it and each change with one row, each dated to the minute, their premiums, what each entry charges and the total charged with it, and dated by one still open before one closed, the policies they were
  renewed from and to linked, an archived quote and one made under its reference since each said of on
  its own screen, the archived one naming its own insured, a row's Read and Edit, one someone
  else is editing said, a row's actions, the same for every entry, asked and made on the page
  and off saying why, by the keyboard too, those on at each stage the ones that the table and the
  charts of `docs/building-the-workbench/quote-administration.md` say it takes, Amend of a bound quote opening it to edit, its link
  copied, one menu open at a time, a question dropped once the page leaves its policy, archiving
  with Undo, said though the page was left, restoring, off where what it rests on was undone or
  another quote has its reference,
  the second click of a double click left out of both, and their failures, one answered after the page moved to another policy leaving that
  one showing, a reader offered Read and Copy link alone, the way back to the list as it was, a
  reference nothing is kept under, and a policy that could not be read, asked for again while the
  quote store refuses it;
  `frontend/src/app/__tests__/QuoteView.test.tsx` an alternative made from its source's
  values under its reference and taken to its own address, once though its answer is lost
  and the page loaded again, and the Quotes page kept when its answer comes after it was
  left, the line and Ctrl+S, leaving asked and kept on Cancel, the draft kept as typed and
  dropped once typed back to the saved values, Mark final and Reopen with a reason, a closed
  quote read only saying who closed it and why until it is reopened, Bind and
  Undo bind with a reason, Bind off beside a bound option and without the policy dates, Action
  and Undo action with a reason, its question naming the day, nothing of a cancellation saved
  as new, one out of date read only saying what was done since, an undo off while a later
  version stands, naming it, Mark final
  with a required field empty left to the server to name, each value a save was refused for
  named, a question about a quote dropped once the page leaves it, changing nothing, Mark
  final off for a quote unpriced or priced on an earlier release, the conflict's offers and
  a repeated save superseded offering the newest, the release changed, Open the newest
  reading the quote once, the rows that have no place named, an archived quote's
  notice pointing to its policy's page, nothing done to the quote as a whole on its bar, Save offered once a pricing
  failed, Save offered for a price made since or of another release, a draft offered back, one
  whose save had no answer as one that may have been made, assigning and the details it set
  taken onto the sheets with what was typed kept, the name shown in the bar and never typed
  there, an Undo off while anything in its policy rests on it, the history panel's note, related quotes and
  activity, a quote that could not be opened, named by its address, and a reader shown the quote read only with
  nothing that changes it;
  `frontend/src/workbench/__tests__/WidgetBody.test.tsx` the underwriter app's quote typed
  apart from the sample with its marked cells and its own price, and a quote held read
  only taking no typing and no rows added or deleted;
  `frontend/src/workbench/__tests__/WorkbenchToolbar.test.tsx` Build and Preview, the same
  controls in both, Display disabled in Preview, Schema opening and closing the schema's
  pane in both, no Price or Clear, Undo and Redo in
  both, the sample's failure in Preview alone, and Reset disabled while building and
  on a new quote, starting the sample again at its defaults as one undo step; and
  `frontend/src/workbench/__tests__/WorkbenchView.test.tsx` Preview laid out as building,
  the schema's pane kept open and read only, the palette's components disabled and no
  properties panel.
- The quote's tables: `tests/test_config_io.py` refuses a Workbench Input's config file that
  holds a `path`, or the form's tables or sample, which are the form folder's.
- The Workbench Input: `tests/test_request_inputs.py` runs the checker over `src/haute` after
  its fixtures show each allowed form passing and each other form reported; holds
  `REQUEST_INPUT_KINDS` and the editor's `REQUEST_INPUT_TYPES` equal to
  `REQUEST_INPUT_NODE_TYPES`; holds a Quote Input's labels, a workbench table's names and the
  editor's source handles to `is_frame_label` alike; shows a Workbench Input beside a Constant
  as the request input a Quote Input with the same tables is through codegen and parsing
  (with no `path` in its config file), data points, `Pipeline.score`, deploy scoring and
  trace lineage, while its preview yields nulls and it has no snapshot; previews one typed
  null row per table, with a join downstream admitted, and refuses tables without columns as
  ports; reads its table points directly, in the cache report and through the node-data
  routes' point, run and clear too, the routes giving the browser's graph the project's form;
  derives its request schema and dry-run quote (tables not as the workbench gives them
  refused) and resolves a deploy without a sample file, the request naming the quote in its
  quote_details; runs its generated code on the form folder's tables, its config file holding
  none (`"tables" not in` the parsed config), and parses a submodel's `workbench_input`;
  opens a config file holding copies for its repair, the strict parse refusing it naming the
  keys and recovery dropping them
  (`test_a_saved_workbench_input_holding_copies_opens_for_its_repair`), and gives the
  document's identity no handles while each edge carries its input name;
  previews, runs and leases its sample's rows, a downstream calculation included, with no
  rows for a many-row table the sample leaves out, a null for a column a row leaves out and
  the null quote while there is no sample (`test_a_workbench_input_previews_its_sample`);
  reads a sample as the request it stands for, frame for frame
  (`test_a_sample_prices_as_its_quote_would_when_deployed`, and at the form's level in
  `tests/test_workbench_tables.py`); cuts the sample to a demand's ports and columns; reads each value as its column's type and refuses each that is not, naming it;
  changes a table point's version with the sample; fails each kind of misfit wherever rows
  are read, a join's planning and the preview route's worker (422) included, while the cache
  report still has the points; never reads the sample for a request
  (`test_a_request_never_reads_the_sample`); reads a deployed request into the tables, one
  quote per request, from a frame or from the records of a `QuoteRequest`, a quote leaving a
  table out scored, each misfit refused naming its spot and a `QuoteRequest` refused for a
  Quote Input (`test_a_deployed_pipeline_reads_the_request_into_the_tables`); sizes each
  port's rows for the memory estimate
  (`test_a_deployed_request_is_sized_per_table_for_the_memory_estimate`, with the index in
  `tests/test_ram_estimate.py`); answers a misfit through the generated container's `/quote`
  as the structured 422 (`test_the_containers_quote_route_reads_the_request_as_sent`); and
  refuses a second request input in save and in `resolve_config`.
- The tables given from the form: `tests/test_workbench_nodes.py` runs a browser's graph on
  the project form's tables and sample through the preview route, an edit of the folder
  reaching the next request past every cached result; runs a posted `workbench_sample` over the saved
  form, nothing written, a table and a column the saved schema lacks reading as nothing
  typed, and the sample reaching a trace as it
  reaches a preview; gives a submodel's Workbench Input the same tables,
  the graph it was given left as it was; tells the tables a released pipeline's nodes take, and
  none where one could be missed; reads no form for a graph without a workbench node;
  refuses a Workbench Input or Output in a project whose workbench is not enabled, naming it,
  a preview reporting it at the node; refuses a save holding a node's tables or sample,
  nothing saved, and a connection from a table named like a node; bundles the form's tables
  and no sample in deploy, the config files holding neither; refuses a form deploy cannot
  read (not JSON, gone) before anything is built; and gives `haute run` the form's tables,
  saying why it cannot read one; and holds a Workbench Input `score()` seeds to its form, a
  connection on a table the form dropped and a sidecar holding copies each refused.
  `tests/test_config_io.py` refuses `tables` and `sample`
  written to or read from a workbench node's config file, naming them, and reads an empty one
  back as `{}`; `tests/test_deploy_validators.py` names a connection to a table the form
  does not have (`connection_errors`); `tests/test_assistant_turn_context.py` resolves the brief
  again when the form's tables change under the same project revision.
  `tests/test_deploy_batch_scoring.py` keeps a null sample's types in the hard-capped worker,
  for a one-row and a many-row table; `tests/test_deploy_mlflow_packaging.py` builds the nested
  MLflow signature and refuses a `Decimal` inside a table;
  `tests/test_deploy_expected_output_validation.py` walks an expected output into a Workbench
  Output's tables with the tolerance and lets a quote leave a table out of the pre-check. `tests/test_assistant_ops.py` covers the
  assistant's refusals and its wiring to a Workbench Input's frames, and
  `tests/test_codegen_roundtrip_property.py` round-trips one in its corpus.
- What an entry charges: `tests/test_workbench_charge.py` the sums,
  `tests/test_workbench_change.py` the requests an entry is priced by, those of an MTA dated before
  another among them, and of those, by what the pipeline takes, only the ones an edit changed once
  the rest are known, each answer the one a pricing that knew nothing gives, a failure and a machine
  too busy tried again, memory refused ending the pricing, a premium forgotten in time and none of
  another pricing's read by a save, a rate moved in between, the days counted whenever cover ends,
  and what is read of one, a part of another shape left as it came, and both sides of a change priced
  as its request holds them, rows no sheet has a place for among them, on every day of its term,
  `tests/test_workbench_versions.py` an MTA as its policy and what is typed on it, on a form that hides
  and has lost some of what the policy holds: nothing typed, a cell, a box and a row of each kind of
  table typed on, put on, moved and taken off, and what hides or shows by what is typed, each left the
  same again by the MTA saved and opened; a change and the version it is priced against on the same
  lines whatever the rows were held under, and one refused of a version with a row the sheets have no
  place for; and the policy
  rebuilt with some of a term's MTAs made, whatever order they were made in, and what cannot be told
  said, a row both moved and changed among it,
  `tests/test_workbench_lines.py` the lines of the policy rebuilt, in the ways they can be read: one
  where a term says which, each that could be where it does not, and too many said to be, no more of
  them made than are read; and of
  random terms, on sheets that know where every line is, the policy there would be among them,
  `tests/test_quote_book_typed.py` the same kept in the store: an MTA with nothing typed on it holding and
  charging what its policy was sold on whatever a release has taken off the form or hidden since, a
  line that shows an unticked box alone, one that SQL gives before those above it, its number held as
  Text, staying the policy's own, a policy sold before its lines were numbered changed and charged as
  one sold since, a line kept for a column the form has lost counted and not priced, one a release
  leaves nothing of, or a text that says nothing alone, named as each quote holding it opens and
  stopping no change, an MTA of its policy,
  one dated before another too, charged as of one that never held it, an old version whose rows
  are further apart than a sheet takes leaving an MTA dated before it its premium to type, two MTAs made in either order coming
  to one policy and one total, with a pipeline that prices a line by its number too, and a line put in
  where a later MTA took one off charged with a pipeline that does not and typed with one that does,
  and the order and the SQL the docs give for an index made Numbered
  (`docs/workbench-deployment/database/changes.md`) losing no name of a quote saved up to then,
  `tests/test_workbench_sheets_by_hand.py` that no server code but the rule reads an entry off its
  sheets, or an MTA off them and its policy, but where it lists with why,
  `tests/test_workbench_cells_by_hand.py` that no code of the workbench or the store but
  `cell_said` says whether a text is there, but where it lists of what else that is asked,
  `tests/test_workbench_policy_properties.py` the same of random policies on random forms and
  releases, without a store, some of whose policies hold text that says nothing: an MTA with nothing
  typed on it charging nothing, one saved again as it
  opens as it was, and three that touch different things coming to one policy and one total in any
  order,
  `tests/test_workbench_endpoint.py` a deployed endpoint refusing a change, and the commands that
  price test quotes on one leaving a change out where the pipeline asks a Workbench Input alone,
  `tests/test_quote_book_charges.py` what the store keeps of it, fields changed since a policy was
  charged among it, and `tests/test_workbench_worked_pipeline.py` the pipeline the docs work through,
  built from their page and charging what it says.
- The version a change is made from: `tests/test_workbench_previous.py` covers the cells a change
  opens with and the changes the browser makes of a priced sample (`frontend/src/utils/__tests__/fixtures/policyChange.json`,
  `frontend/src/utils/__tests__/fixtures/policyCancelled.json` and
  `frontend/src/utils/__tests__/fixtures/policyHidden.json`, an MTA whose sheets hide some of its
  policy) charged from what was priced, a
  cancellation's every input its version's but its own of transaction_details, there and as its test quote opens, with no row for a value
  allowed since; a version with a row the form no longer allows not priced, nor run on the canvas; a whole number a browser
  would round carried as text and read back; `previous.json` written, removed, read and refused; a release and a deploy shipping neither the sample nor
  its version; no part of the version reaching a node; the tables route typing the sample without it; and
  a change's test quote charged and opened from its own.
  `tests/test_workbench_price.py` covers Preview's pricing on the pipeline open in the editor: each kind of
  entry charged, the other rates compared as choosing them charges or saying why not, a comparison out of time leaving the price,
  and a pipeline the sheets do not reach refused. `tests/test_run_parity.py` prices one MTA for its full term on its rating date every
  way a pipeline runs, and has each refuse one of a version with a row the form no longer allows;
  `tests/test_workbench_test_quotes.py` replays one kept before a release numbered a table's index, charged as it was;
  `tests/test_workbench_export.py` exports a priced one with what it charges and refuses one changing
  another version; and `tests/test_workbench_app_test.py` prices a change's test quote on the version it
  holds and saves none of it. In the
  frontend, `frontend/src/utils/__tests__/policyChange.test.ts` covers the dates a change may
  take effect on and the version and sample it makes, over the same fixture;
  `frontend/src/utils/__tests__/entryTyping.test.ts` the inputs an MTA and a cancellation
  take from the version each changes, and `frontend/src/utils/__tests__/quoteIdentity.test.ts`
  the last day a policy covers;
  `frontend/src/workbench/__tests__/PolicyChangeButtons.test.tsx` when each button is enabled,
  what each window asks and the one undo step;
  `frontend/src/workbench/__tests__/ChargePanel.test.tsx` what the charge panel shows of each
  change and keeps of what is typed in it, in the app and in Preview, and
  `frontend/src/utils/__tests__/chargeRows.test.ts` which lines it shows, an MTA's coming to what the
  term is to be charged, and why one could not be worked out;
  `frontend/src/workbench/__tests__/useSheetValues.test.ts` the cells an MTA and a
  cancellation lock, and that the app's sheets lock whether a quote made with Renew is a renewal;
  `frontend/src/utils/__tests__/workbenchForm.test.ts` a rename, a removal and a move followed by
  the version, and Reset clearing it;
  `frontend/src/utils/__tests__/nodeUpdatePlan.test.ts` a Workbench Input's connections kept
  through an update of the node.
- In the frontend, `frontend/src/utils/__tests__/requestInputTypes.test.ts` runs the editor's
  guard over `frontend/src` after its fixtures, and covers `isRequestInputType` and the shared
  singleton slot; `frontend/src/utils/__tests__/apiInputPorts.test.ts` a Workbench Input's
  frames (its tables with a column, named by their tables, judged as labels are) and their
  columns, and connections following names; `frontend/src/hooks/__tests__/useEdgeHandlers.test.ts` a palette
  drop reporting its node; and `frontend/src/hooks/__tests__/useNodeDataCache.test.tsx` a point
  that reads directly clearing nothing.
- The Workbench Output: `tests/test_workbench_output.py` covers a cell of a table fed
  straight from the Workbench Input traced from that frame, the tables read from a config
  (no tables refused, tables without columns refused, a `mapping` key refused in parsing and
  in the pipeline file's own run), filling (by
  name, case included, a typed null for a column the frame lacks and for one whose dtype does
  not fit, a connected table of nulls alone keeping its frame's rows (none or two, and a
  one-row one refused for either), a table nothing is connected to, one-row and many-row, a node with nothing
  connected run to its response, deploy answering without them, a one-row table with other
  than one row, the columns cut to the table's in order), the response document and `as_response` for either response node, a pipeline running
  and scoring to it, codegen and parsing of `target_port`, the second response node refused in
  save and deploy, deploy pruning to it and serving its response, the preview's table
  picker, and a table it does not fill named. In the frontend, `frontend/src/utils/__tests__/workbenchTables.test.ts` covers its
  response tables and their ports from the newest fetch and its connection to a response
  table the fetch no longer has, `frontend/src/nodes/__tests__/PipelineNode.test.tsx` its
  port rows, `frontend/src/utils/__tests__/connectionValidation.test.ts` the connection rules,
  `frontend/src/utils/__tests__/nodeUpdatePlan.test.ts` an update of the node removing none
  of its connections, `frontend/src/hooks/__tests__/useWorkbenchConnections.test.tsx` that
  connection removed and reported as one it filled, and
  `frontend/src/hooks/__tests__/usePipelineAPI.nodeDataEpoch.test.ts` the preview's first table.
