# Frontend Preview & Explore — Low-Level Specification

## Preview column freshness

- No preview `usePipelineAPI` sends names `requestedPreviewColumns`: not a
  selected node's, a refreshed node's, an upstream node's previewed for a
  Refresh, a recovery preview's, nor the preparation that asks which inputs a
  preview reads (`previewInputs`). The server reads the schema it finds and
  previews a wide frame's first columns up to its initial preview column limit
  (`src/haute/executor.py::PREVIEW_INITIAL_COLUMN_LIMIT`). The columns a node
  last previewed with are no projection, because the data under a node can
  change while nothing in the graph does: a data file replaced on disk with a
  column added, removed or renamed, or a workbench table saved without a field.
  A remembered name the data no longer has would fail the preview with a
  message about a column the analyst never asked for.
- Deselecting join columns therefore lets downstream pass-through previews
  discover the remaining columns. Actual code and join dependencies retain the
  backend's strict missing-column validation.
- Column metadata captured by `usePipelineAPI` records the request's structural
  version as `_columnsStructuralVersion`, alongside `_columnsSource`. Both are
  transient result metadata and do not change graph identity or persisted state.
  Result-shape invalidation clears the structural version tag along with the
  source tag; selection-only edits still preserve the pre-filter column choices.
- A preview that fails for the graph as it is forgets the node's stored preview
  (`useNodeResultsStore`'s `forgetPreview`; for a frame preview, only when it is
  the frame the node previews), as a success would have replaced it. Showing
  the node again then asks again instead of showing the rows from before the
  failure as current.

## Module map

| File | Responsibility |
| --- | --- |
| `frontend/src/panels/DataPreview.tsx` | Virtualised preview table, frame selection, search, cell callbacks and value formatting. Its error state renders the optional `errorAction` under the error message (the app shell's "Ask the assistant to fix" button). |
| `frontend/src/panels/PreviewPanelFrame.tsx`, `frontend/src/panels/previewRunContext.ts`, `frontend/src/panels/PreviewPanelTabs.tsx` | Resizable/collapsible frame and generic ARIA tab strip with optional visible/assistive per-tab indicators. |
| `frontend/src/panels/previewPanelLayout.ts` | Shared preview-panel dimensions and header/action layout constants. |
| `frontend/src/components/ExecutionDiagnosticsSummary.tsx` | Actionable execution-diagnostic banner owned by [frontend-modelling-optimiser-ui](../frontend-modelling-optimiser-ui/low-level.md) and consumed by Explore progress and cache reports. |
| `frontend/src/components/ExecutionDiagnosticsIndicator.tsx` | Compact preview-header execution diagnostic indicator. |
| `frontend/src/panels/ExplorePreview.tsx` | Explore's shared-data-cache and profile composition: the data-cache action, the profiling progress, and the Preview/Overview/Pivots/Charts tabs. It owns no cache of its own. Its Preview pane passes the app shell's `errorAction` ("Ask the assistant to fix") to `DataPreview`, so an Explore node's execution error offers it as any node's does. |
| `frontend/src/hooks/useNodeDataCache.ts`, `frontend/src/hooks/useNodeDataProfile.ts` | [frontend-shared](../frontend-shared/low-level.md)-owned shared data-cache state and the shared `profile` analysis of the data a consumer reads. |
| `frontend/src/panels/explore/exploreDataView.ts` | Adapts a point's profile into what the Explore panes render, and returns nothing when the profile does not describe the data version the point currently holds. |
| `frontend/src/stores/useNodeDataStore.ts` (`slotForConsumer`, `profileForConsumer`) | [frontend-shared](../frontend-shared/low-level.md)-owned reads of what a consumer node was last told it reads, answered only for the identity the answer was recorded under. |
| `frontend/src/api/types.ts`, `frontend/src/types/guards.ts`, `frontend/src/stores/useNodeResultsStore.ts`, `frontend/src/stores/useNodeDataStore.ts` | [frontend-shared](../frontend-shared/low-level.md)-owned Explore API contracts, runtime guards, node-scoped pivot job/result state, and the slot-keyed data-point/profile state consumed by the preview panes. |
| `frontend/src/panels/UtilityPanel.tsx` | Utility-module list/read/create/delete/editor UI whose draft saves on close, file switch and Ctrl+S, with syntax-error display. `App.tsx` loads the panel through a lazy import only after the user opens Utility, keeping its editor and API path out of startup JavaScript. |
| `frontend/src/panels/dataPointIdentity.ts` | [frontend-shared](../frontend-shared/low-level.md)-owned upstream-lineage/config identity of the data a consumer reads, used to detect when the data a pane's results belong to has changed; its authored-step projection excludes the generated step code on the node and on its stepped ancestors, so a render response arriving later cannot invalidate it. |
| `frontend/src/panels/explore/overviewCardDefinitions.ts`, `frontend/src/panels/explore/overviewConfig.ts` | Ordered overview-card registry and defensive config reader. |
| `frontend/src/panels/explore/ExploreOverviewPane.tsx` | Enabled-card/empty-state dispatcher. |
| `frontend/src/panels/explore/pivotConfig.ts`, `frontend/src/panels/explore/pivotNumberFormat.ts`, `frontend/src/panels/explore/useExplorePivotActions.ts`, `frontend/src/panels/explore/useAutoUpdateExplorePivots.ts`, `frontend/src/panels/explore/ExplorePivotsPane.tsx`, `frontend/src/panels/explore/PivotTableGrid.tsx` | Pivot version-1 parsing (as strict as the server's validator: a field a placement does not declare is refused, and a Row's `sort` and a Value's `sort_rows` and `color_scale` are required, never defaulted), number-format helpers, calculation identity, and the shared result-freshness predicate; shared table/chart run and cancel lifecycle; deduplicated automatic scheduling for mounted consumers; enabled-section lifecycle; virtualised semantic matrix rendering. |
| `frontend/src/panels/explore/ExploreResultCardChrome.tsx` | Result-card chrome shared by the Pivots and Charts panes: the centered empty state and the Cancel/Starting/Retry run-status action cluster. |
| `frontend/src/panels/explore/chartConfig.ts`, `frontend/src/panels/explore/chartData.ts`, `frontend/src/panels/explore/chartOptions.ts`, `frontend/src/panels/explore/chartRuntime.ts`, `frontend/src/panels/explore/chartTheme.ts`, `frontend/src/panels/explore/ComboChart.tsx`, `frontend/src/panels/explore/ExploreChartsPane.tsx` | Versioned chart parsing/linkage/presets; pure typed pivot adapter; safe renderer options; narrow ECharts registration (Bar and Line, and Pie for the workbench's Chart)/lifecycle/accessibility, `setOption` passing a new option's merge settings through; `chartThemeTokens`, the chart theme read from the page's tokens, with `prefersReducedMotion` and `useChartEnvironmentRevision` (the one theme and reduced-motion observer, a revision that changes with either) beside it; enabled-card state dispatch. |
| `frontend/src/panels/explore/ExploreSummaryCards.tsx`, `frontend/src/panels/explore/SchemaTableCard.tsx` | Dataset, quality, numeric, categorical and schema report cards, including card-specific export grids. The Dataset Snapshot card's Cached time reads by the app's one relative-time rule (`relativeTime`), with the full time on hover. |
| `frontend/src/panels/explore/ExploreRelationshipsPane.tsx`, `frontend/src/api/exploreRelationships.ts` | The Explore preview's Relationships pane and its split endpoint module: target, optional weight, features (after a target) and key columns chosen in pane state; asked through `useWholeDataAnswer`, so it waits for cached data, debounces, and aborts a superseded question; answers render as a strength-ranked table with expandable levels and a key-check sentence. The response is checked by the generated `explore` validators, loaded with it. An answer that the data must be cached first, while the local point looks current, offers a Cache data action (`cache.run`) instead of waiting. Without an answer it says why with `wholeDataStatusText` (caching, not cached, out of date, the server's refusal, or "Couldn't read the data: …" as an alert), and words analysing and waiting itself. |
| `frontend/src/panels/explore/DistributionSparkline.tsx`, `frontend/src/panels/explore/distribution.ts` | The Numeric Summary card's per-field distribution: a bar chart of the profile's server-binned histogram, and the text that names it (bin count and span, or why there is none) for its accessible name and export. |
| `frontend/src/panels/explore/ExploreTableActions.tsx` | Read-only copy-as-TSV and download-as-CSV actions for supported Explore tables, built on the shared table serializers. |
| `frontend/src/panels/explore/DistinctInfoButton.tsx`, `frontend/src/panels/explore/StatValueCell.tsx` | Distinct-count explanation and reusable optional-stat cell. |
| `frontend/src/panels/explore/exploreTableStyles.ts`, `frontend/src/panels/explore/ExploreTableHead.tsx` | What the Explore report tables share: the cell padding, uppercase label style, text-colour styles and row border, and `ExploreTableHead`, the header row (column headers with `scope="col"`, a blank label rendered as an `aria-hidden` spacer, an optional dense variant for nested tables and a sticky variant for scrolling ones). |
| `frontend/e2e/input-import.spec.ts` | Import browser journey: a CSV Data Input previews its rows, the file grows, and Import re-reads it and previews the new rows. |
| `frontend/e2e/replaced-data.spec.ts` | Browser journeys over data files replaced on disk while the editor is open: one Refresh previews a Parquet file that lost, gained or renamed a column on the input and on a pass-through node below it, and coming back shows the same table; one Refresh brings Explore's Overview to a replaced Parquet file and a replaced snapshotted CSV file, and the Banding editor's count and categorical values to a replaced file. |
| `frontend/e2e/explore.spec.ts` | Explore browser journey: author/connect an Explore node, cache its data and reload, configure Pivots using the profile's schema, and observe fixed decimal formats in the calculated result. |

## Key types and data structures

- `PreviewData` in `frontend/src/panels/DataPreview.tsx` carries status, schema, preview rows,
  an optional `cacheKey` for a submodel occurrence's individual output (its `nodeId`
  remains the visible occurrence),
  optional frame schema/selection, execution diagnostics, and the response's `seed_plan`: the
  shared-snapshot generations the rows were computed from, each `seeded` (read instead of
  computing the node) or `captured` (computed and written by this preview). The table combines preview columns
  with selected-frame/flat schema so a returned value is never omitted merely for missing dtype.
- `OverviewConfig` is `Partial<Record<OverviewCardKey, boolean>>`; the fixed
  `OVERVIEW_CARD_DEFINITIONS` order is authoritative regardless of raw-object key order.
- `ExploreDataView` in `frontend/src/panels/explore/exploreDataView.ts` is what every Explore
  pane renders: the profile's `row_count`, `column_count`, `columns` and `overview_summary`,
  the `data_version` they were computed from, and the `source` and `producer_label` (the
  producer's label, as the point addresses it; "Upstream" on the summary cards) the panes label
  them with. `exploreDataView(profile, dataVersion, producerLabel, source)` takes only
  primitives and stored objects, so a caller can select them from the shared store without
  creating an object per render, and returns `null` when the profile's `data_version` differs
  from the point's — statistics are never shown beside another version's labels.
- Pivot jobs/results in `frontend/src/stores/useNodeResultsStore.ts` are accepted only when a
  cached result's stored `configHash` matches the newly calculated canonical identity. Active
  jobs are node-owned and remain actionable across identity changes.

## Control flow

### Preview table

1. `frontend/src/panels/DataPreview.tsx` derives a lower-cased column search index when columns
   change and filters it without rebuilding that index per keystroke.
2. A `ResizeObserver` and scroll handler determine the row/column windows. Scroll updates are
   coalesced to animation frames; row virtualisation begins after 50 rows and horizontal windows
   render spacer cells for skipped columns. The scroll handler also records where the user left
   the table, which a new scroll container or a change in the table's size puts back (see Edge
   cases and invariants).
3. One delegated tbody click handler reads row/column dataset attributes and calls the supplied
   trace callback. Embedded mode omits outer frame chrome; normal mode uses the shared frame.
4. The status bar of an `ok` preview states its row and column counts and any execution
   diagnostic, and nothing about where its rows came from. It shows no cache size: the
   store's size is project-wide and lives in Pipeline settings. Reading a `seeded` entry instead of
   recomputing the node is ordinary operation, not a finding, so it is not reported there; the
   warning and error affordances stay for things the user has to act on. `seed_plan` still
   reaches the trace, which is seeded from exactly what the preview read.

### Explore and overview

1. `frontend/src/panels/ExplorePreview.tsx` holds no cache state of its own. `useNodeDataCache`
   resolves the node's shared data point for the active source and reports that point's
   availability for this consumer's column demand; `useNodeDataProfile` supplies the shared
   `profile` analysis of the point's current data version. A Banding or Rating editor on the same
   input therefore shows the same state and joins the same build rather than starting a second
   one.
2. `exploreDataView(profile, point.data_version, <the producer's label in point.node_addresses>, activeSource)`
   builds what the Overview, Pivots and Charts panes render. Because it returns `null` unless the
   profile's data version is the one the point currently holds, a rebuild between two renders
   blanks the panes instead of attributing the previous data's statistics to the new data.
   `frontend/src/panels/dataPointIdentity.ts` remains the identity pivot and chart results are
   gated on; calculated-field definitions affect pivot calculations but never the data itself.
   The panes an editor renders read the shared store through `profileForConsumer`/
   `slotForConsumer`, which answer only for the identity the consumer is currently asking about:
   until the new point answers, a source switch or a rewiring leaves them with nothing rather
   than the previous point's statistics under the new labels.
3. The profile is asked for once per slot and data version, and only while the point is
   `current` — it describes the whole dataset, so it is never computed from partial data. The
   request carries a document-execution fence: a reply that arrives after the document has moved
   on is dropped rather than published. Whichever consumer asked, the running profile job is
   polled once for the whole application and its result is stored per slot, so every pane showing
   that data gets it, and its progress can be cancelled from any of them. A failure — of the
   request or of the job — is recorded against that slot and the data version it was asked for,
   shown in the frame's subtitle, and offered as a Retry action; nothing asks again on its own
   while it stands, so a failed profile is never an empty pane with no way forward (a
   directly-read point has no cache to rebuild). A job's outcome belongs to the
   version *it* profiled, not to whatever the point holds when it ends, so a re-cache that
   published while it ran is still profiled rather than inheriting the older attempt's failure. A
   refused cancellation leaves the job running, cancellable, and its failure visible. Preview, Overview, Pivots, Charts and Relationships mount only
   for their active tab; a remembered value from a still-unsupported pane normalises to Preview.
   `ExploreOverviewPane` is a `React.lazy` boundary, so its report-card and export code stays out
   of startup JavaScript. Suspense renders a labelled Overview loading state inside the existing
   tabpanel until that module is ready.
4. Explore shows no cache state of its own. The node's Refresh button brings its data up to date
   through `refreshNodeDataCache(nodeId)`, which asks every consumer registered for that node to
   do so. A consumer whose build is under way does nothing (the build reads the point when it
   ends); every other asks for the point again, whatever it last heard, because the data under a
   point can change with nothing on the page hearing of it: a file replaced on disk under a
   direct read moves its data version, and one under a snapshot or a built output makes it
   stale. That answer is published like any other, so a moved data version reaches every pane,
   profile and whole-data answer of the point (the Overview, Pivots, Charts and Relationships
   panes, and the Banding and Rating Step editors), and it decides the Refresh: `missing` sends a
   plain build; `stale`, `partial` and `corrupt` send a refresh, which is also the recovery path
   from an unreadable snapshot; a build the page already watches (a job, or a delegated build of
   this tab) is left to end; a build it has nothing to watch, such as an input snapshot the
   preview's own preparation is building (the point reports no job for it), is joined as a plain
   build, so its end is read like any build's; and `current` does nothing more, so a Refresh
   pressed to re-read a node's generated fields never recomputes a dataset that has not
   changed. A failed or refused answer is held as the consumer's problem, as any inspection's is.
   The wait for that answer belongs to the identity and the document Refresh was pressed for: a
   Stop, the consumer moving to another identity (even one it later returns to) or another
   document ends it, and an answer arriving afterwards decides nothing.
   While the data is built or profiled, a progress bar runs under the frame's header. The subtitle names the source and, while the profile runs or after it fails,
   the profile's progress or failure.
5. `frontend/src/panels/explore/overviewConfig.ts` drops malformed config values. The overview
   pane renders no-enabled-cards, no-report, or the ordered enabled renderer set.
   `frontend/src/panels/explore/chartConfig.ts` instead returns an explicit parse failure for a
   malformed `charts` block. The Charts pane renders that diagnostic or resolves enabled charts
   against current pivots and retained pivot result state in persisted order.
6. Schema, numeric-summary, and categorical-summary cards derive a `TableGrid` from the exact
   display fields they render and pass it to `ExploreTableActions`. Copy serialises the header
   and every exported row as TSV; download uses the shared CSV escaping helper. Schema supplies
   every column matching its current search query, not only the current 50-row page. The
   search box shows only for a schema of more than 50 columns, and the query applies only while
   it shows: a schema refreshed too short for the box is shown and exported whole. Numeric and
   categorical summaries export their complete profile lists. The actions do not offer JSON
   sharing or paste-in because Explore reports are read-only analysis artifacts. The shared
   serializers remain click-loaded from the already-lazy Overview code.
7. The Numeric Summary card's Distribution column draws each field's server-binned histogram as
   a small bar chart (`DistributionSparkline`, bars scaled to the tallest bin, an accessible name
   giving the bin count and span), or says why there is none: `All <value>` for a constant field,
   `No finite values`, or `Not binned` (past the profile's column limit, or integers too large
   for the browser to hold their boundaries exactly, each explained in its title). `distributionText` is the
   same text in the TSV/CSV export.
8. `SchemaTableCard` derives one factual Profile cell per column from the report's additive
   quality fields: ID candidate, high cardinality, text length min/mean/max, and temporal span.
   The same text participates in schema search and full filtered TSV/CSV export; an unflagged
   column renders an em dash.

### Pivot results

1. The Pivots pane parses current node config once and renders enabled pivots as full-width
   sections in persisted order. It keys `pivotResults` and `pivotJobs` by `${nodeId}:${pivotId}`.
   Automatic attempts are scoped to the current document execution generation.
   If document adoption invalidates an in-flight response, the current generation
   may submit again after the old claim is released. An unsynchronized or
   non-executable document must not claim work or consume an automatic attempt;
   calculation resumes when the document becomes executable. A real terminal
   failure still requires Retry or a changed calculation/cache identity.
   When a current Explore cache report exists, the mounted pane automatically sends every stale
   or uncalculated configured card to the dedicated endpoint once per node, pivot calculation
   identity, and dataframe-cache identity. A synchronous cache hit is stored immediately; a
   started job enters shared polling; cache/cardinality/config errors stay on that section. A
   running or submitting card is never started again. Cancel addresses only that section's job,
   and an idle terminal failure exposes an explicit Retry.
2. Freshness requires both the result's matching `dataframe_cache_key` and the stored frontend
   calculation identity matching the current card. Layout changes therefore stale one result,
   while an upstream/cache change stales all. Disabling changes no result-store entry, so
   re-enabling an unchanged card immediately reuses its retained result. When the retained Pivot
   result is absent and there is no current Explore report, the section explains that full data
   must be processed and cached; when a report exists it shows automatic calculation progress.
   When only the current Explore report is absent, a retained table remains visible but stale and
   no request is started.
3. The pane distinguishes malformed config, no cards, all-disabled cards, an enabled card without
   any Value or selected formula, an uncalculated card, a submitting request, a running job, fresh
   and stale retained results, and per-card failures. A running refresh may keep its retained table visible while the
   card exposes progress and Cancel. Cache-key mismatch, calculation-identity mismatch, or an
   absent report marks a retained result stale; only an absent retained result uses the
   uncalculated guidance.
4. Only a card without either a Value or selected formula is excluded from automatic calculation.
   Every configured card, including a formula-only card, follows the same automatic, manual, table,
   and chart lifecycle. Automatic calculation and failure-only Retry share explicit handling for
   cache-required, completed-with-result, and
   started-with-job responses. A completed response without a result, a started response without
   a job id, and a rejected request become retained terminal failures and always clear submitting
   state. Automatic effect re-renders and several consumers of one Pivot are deduplicated, so the
   same identity/cache pair is attempted once rather than entering a retry loop. The result store
   records the last attempted calculation and dataframe-cache identities separately from any
   retained successful result identity; remounting does not repeat a failed pair, while a new
   calculation or cache identity is automatically eligible. Cancel completion stores a returned
   result; every other terminal cancellation fails the job; a rejected cancellation keeps the
   active job for polling and shows a card-local notice.
5. `PivotTableGrid` receives an already guarded version-1 matrix and current placement presentation
   settings. It renders one semantic table, a header row for every configured Column level plus the
   Value level, sticky Row headers, explicit `Grand total` path labels, and null as an em dash.
   Each header level takes the number format of the draft placement whose `field` matches
   `result.column_fields[level]` / `result.row_fields[level]`, never the placement at the same
   position: a retained result keeps its own field order while the draft is reordered, and a field
   the draft dropped is labelled unformatted.
   `general` with Automatic precision retains the existing raw typed display. `number` exposes an
   ordinary decimal representation; `percent` multiplies the source value by 100 and appends `%`;
   the three currency formats prefix `£`, `US$`, or `€`. Percentage Automatic uses up to two
   decimals, currency Automatic uses exactly two, and a fixed 0–10 precision overrides those
   defaults with matching trailing zeroes. `use_grouping` inserts or suppresses the `en-GB` comma
   thousands separator for every non-General format and for fixed-precision General output.
   Formatting applies by Column/Row path level or stable Value placement id only to finite numeric
   values; null, NaN, Boolean, text, and temporal values remain unchanged. Rounding is
   half-away-from-zero. Canonical decimal strings, exponent notation, and integers outside
   JavaScript's safe range are transformed as decimal text rather than first being coerced to a
   lossy `number`.
   The scroll container row-window renders viewport rows plus overscan and uses spacer rows to
   preserve the complete scroll height. Horizontal overflow remains native so keyboard and
   assistive technology semantics are not replaced by a div grid.
6. Conditional formatting is keyed by stable Value placement id and never reorders or mutates the
   result. For each non-None scale with no split, the grid takes finite numeric ordinary cells across
   all Row and Column paths for that Value. A `color_scale_split_by` Row or Column placement id instead
   partitions those cells by the selected path level's typed `{kind, value}` member and calculates an
   independent domain for every distinct member (the same member is pooled across other path levels).
   Split references are validated against the current placed axes rather than silently falling back
   to a global scale. When a retained result's axes predate a current placement move, split colouring
   is omitted until the matching result arrives rather than indexing the stale path shape. Every
   domain excludes grand-total row/column and blank/non-numeric cells, and
   uses the minimum, median (Excel-style 50th-percentile yellow midpoint), and maximum.
   It interpolates the prominent Excel-style red `#F8696B`, yellow `#FFEB84`, and green `#63BE7B`
   stops, or the reversed endpoints, while retaining dark readable text. The rule-editor preview
   consumes those same shared stops. An equal-valued domain renders yellow; an empty numeric domain
   renders no formatting.

### PivotChart results

1. The Charts pane parses current v1 charts and pivots, reads existing composite pivot job/result
   entries, and resolves each enabled card independently. On mount it automatically schedules
   each distinct stale or missing configured source Pivot once through that Pivot's existing
   run/status lifecycle; charts sharing a source never create duplicate requests, and every
   scheduler consumer (Pivots pane, Charts pane, chart Configure editor) and every manual Retry
   takes the store's atomic per-pivot start claim before submitting — the claim records the
   requested dataframe cache key, calculation identity, and a generation token; an identical
   automatic target while it is held is a no-op, every Retry and every newer automatic target
   replaces it atomically, and only the current token may promote it to the job entry on
   submission or release it, so superseded outcomes are discarded rather than overwriting newer
   work. Running work
   exposes Cancel and an idle terminal failure exposes Retry. Chart appearance, name, ordering,
   and visibility do not touch the calculation lifecycle and rerender from retained source data.
   Each chart card's header offers a Configure action that stores the chart's id as the node's
   configured chart and selects the node panel's Charts editor pane.
2. A source is fresh only when its retained result dataframe key matches the current Explore
   report and its stored frontend calculation identity matches the current pivot. A fresh source
   is adapted separately for each chart, allowing presentation differences without copying or
   recalculating the matrix. Each chart is reconciled above the adapter
   (`reconcileValueEncodings`) so a pivot Value added after chart creation renders as a series
   with seeded default styling rather than an error; reconciliation is render-scoped here and
   persists only through the editor's next committed chart edit. The adapter admits row
   grand-total paths only behind the `include_grand_total` opt-in and excludes column
   grand-total paths unconditionally, and `inherit` number formatting renders as the General
   locale format (grouped `en-GB`; at most two fraction digits at magnitude ≥ 1, at most four
   significant digits below 1, `0` at zero) across ticks, labels, tooltips, and the semantic
   table. Draft and missing ids are
   distinct and never use the first pivot.
3. `ComboChart` lazy-loads the registered ECharts core runtime, reads its theme through
   `chartThemeTokens`, builds options solely from the
   closed adapter dataset/config — including horizontal orientation (category axis vertical,
   value axes horizontal), stacks on any mark, and pre-normalised 100% stack values — observes
   its container, resizes on geometry changes, and
   disposes on data replacement/unmount. The runtime wrapper additionally exposes
   `getDataURL()` (the SVG rendering as a data URL); ComboChart's Download image action decodes
   that SVG into an `Image`, paints a canvas of exactly twice the rendered width and height
   with the chart's resolved theme background token before drawing the image at 2×, and saves
   the canvas as `<sanitised chart name>.png` via a transient anchor. The action is disabled
   until the runtime has rendered; decode or rasterisation failure sets the card's visible
   error state and triggers no download. No new dependency is introduced and the code stays
   inside the lazy chart chunk. The chart-card grid auto-fits against the available pane
   width with a 28 rem target minimum rather than using a viewport breakpoint, so an open side
   panel cannot force unreadably narrow cards. The accessible summary and semantic table derive
   from the same dataset as the visual chart.
4. The production bundle gate rejects any startup preload of the chart pane/runtime/vendor
   and caps the narrowly imported `vendor-charts` chunk at 205 KiB gzip. The application
   bundle limits are defined by [engineering quality](../engineering-quality/low-level.md);
   chart capability pays its cost only after Charts is opened and cannot quietly grow inside
   the aggregate budget.

`DataPreview` consumes guarded version-1 execution metrics through
`ExecutionDiagnosticsIndicator`: projected/admitted/not-planned states and a
successfully admitted `materialisation-boundary` with no unprojected boundary stay
silent; an `unprojected-streaming-boundary` (including one carried in a mixed
materialisation plan) places a warning icon
immediately after the row/column summary, and memory pressure uses the same warning
icon (including when it accompanies materialisation). The indicator has no error
variant: a preview the planner refuses carries no strategy and renders the preview's
error instead. A `warned` conservative run
places the warning icon titled "Execution ran without a memory estimate" (a diagnostic names
a node by the label the metrics' `node_addresses` give it, "<label> in <occurrence label>"
for a child, its occurrence's label from the occurrence's own entry, never by its key),
explaining
that the step ran under the run's full reserved memory envelope inside a hard-capped
worker; memory pressure on such a run appends the pressure message exactly once
rather than duplicating the strategy remediation, a terminal memory-limit failure
is reported instead of the warned strategy — in `ExecutionDiagnosticsIndicator`
too, where the pressure diagnostic's title wins over the warned strategy's while
the warned detail stays in the explanation — and the requested and blocking nodes
are promoted to the canvas warning state. Cache storage refuses nothing for size
(automatic captures are evicted rather than refused), so there is no quota-refusal
diagnostic. Activating the
icon explains projection limits, correctness, possible I/O/memory cost,
and remediation without exposing raw bounded-collection JSON. A projection warning
names the diagnostic's `projection_cause` when present: an `input` cause as the node
that stopped Haute narrowing what it reads from its full-width input (or "its inputs"),
a `node` cause as the node whose columns could not be narrowed, plus how many other
nodes did the same; without a cause it names the first unprojected boundary as before.
The cause node joins the requested and boundary nodes in the canvas warning state.
`ExplorePreview` passes progress or cache-report metrics to
`ExecutionDiagnosticsSummary`, whose technical detail is disclosed on demand.

### Utility editing concurrency

1. `frontend/src/App.tsx` mounts `UtilityPanel` behind a local `Suspense` boundary only while
   `utilityOpen`; the bundle checker treats its chunk as lazy-only and rejects startup preload.
2. `frontend/src/panels/UtilityPanel.tsx` loads files on mount and selects the first file when
   none is active. An edit is the draft (`draftRef`: its module and text) and sets the UI
   store's `utilityUnsaved`; nothing saves while typing. `saveDraft(all)` sends it through the
   one save queue and drops it once that draft saved, unless text was typed since; with `all`
   it saves again until no draft is left. A draft a save is already sending is waited for,
   not sent twice, and once that save settles a later save sends it again. Switching files, or to the Imports entry, first awaits `saveDraft(true)`; a
   refused save stops the switch, and the draft plus inline error remain visible until a later
   save succeeds. Text typed in the open file while the next file's read waited is saved the
   same way before the next file is shown, a refused save keeping the open file; and each
   selection takes the turn of the panel's selection kind (`useRequestKind`, frontend-shared
   "Late answers"), so a file read or save that a newer selection overtook (another file, or
   the Imports entry) is dropped. A delete belongs to the selection it was pressed in: its
   answer clears the draft and the chosen file only while that file is still the one open;
   when another was chosen while it ran, the chosen file keeps its draft and its edit is saved
   as any other is, and the list is read again either way. The editor reports every change at once (`reportEachChange`), so the draft
   and `utilityUnsaved` hold the text as it is at each keystroke and a close, a switch or a
   save straight after typing takes all of it. Ctrl+S (`hasModifier`, on the open file's
   editor) runs `saveDraft(false)` and prevents the key, so the pipeline's window-level Ctrl+S, which skips a prevented key, does
   not also run; on the Imports entry the key is left to the pipeline's save, the preamble
   being the pipeline's. The Imports entry's editor shows the preamble as it is: a change made
   outside the panel while it is open — Undo or Redo, or the import line a new utility file
   adds — replaces its text in place (the editor's external value, not a remount, so its
   undo history stays), and the next edit there builds on it.
3. Closing the panel, or any UI-store change that would hide it (another panel, a node click),
   is held back by the store while `utilityUnsaved` (`utilityLeave`, the held changes merged);
   an action outside the store that hides it, the view switcher's change of view, is held the
   same way through `afterUtilitySaved` (`utilityLeaveActions`, run once the change completes).
   The panel then runs `saveDraft(true)`: `completeUtilityLeave` applies the held change once
   it saved, `cancelUtilityLeave` drops it when a save is refused, and the panel stays open
   with the reason and **Discard** (`utility-discard`, beside the error or the conflict), which
   drops the draft and closes. A save answers with the file as the save left it
   (`UtilityWriteResponse.content`, a project hook's rewrite included, and its revision); while
   the editor still holds what was sent it puts that content in the editor in place, the
   cursor kept where the text allows, and takes that revision. Text typed since stays as typed: with the file as sent it is saved next
   against the returned revision; with the file changed (a hook, or another editor during the
   save) the panel keeps the old revision and shows the conflict below ("utility/<module>.py
   changed while it was saved. Reload it, or overwrite it with your edit."), so neither
   replaces the other unasked; that save counts as refused, so a close waiting on it stays. Unmount by another path saves a remaining draft fire-and-forget and clears
   `utilityUnsaved` and `utilityLeave`; `beforeunload` is prevented while a draft exists.
   Post-await state updates verify both mounted state and the module still selected, dropping
   stale replies.
4. The panel keeps each file's revision as its read, create or last save returned it, and an
   update or delete sends it. A save the server refuses because the file changed outside the
   panel (412) keeps the draft and shows the server's message with **Reload** and
   **Overwrite** (`utility-conflict`); until one is chosen, edits save nothing and a switch
   stops as for any refused save. Reload reads the file as it is now and shows it, dropping
   the draft; Overwrite reads the file's current revision and saves the draft over it. One
   runs at a time, both buttons disabled meanwhile. Each first lets the saves already queued
   settle, which the conflict refuses, so none lands once the file is read; a read is applied only while the panel is still on
   that file's conflict. Every
   create, save and delete reports its ledger capture through `reportSaveCapture`, as the
   pipeline's save does.
5. A delete that succeeds drops the deleted file's draft; a refused one keeps it. Create refreshes the list,
   loads the new module and passes the server-returned import line back to the preamble owner.
   The typed name stays in the create field until a create succeeds; a refused create (a
   keyword, a Windows device name, a case-variant of an existing module, a syntax error) shows
   its message under the file selector (`utility-create-error`) in every state, the empty
   panel and the Imports view included, and blurring the field keeps it while the refusal is
   shown.

## Edge cases and invariants

- A multi-frame preview may have no flat columns: selected-frame columns supply the visible schema
  and header count. Preview-only columns remain visible with an unknown/empty dtype.
- `null`/`undefined` display separately from Haute non-finite-float sentinel objects. Table
  windows clamp to a changed result narrower or shorter than the offsets the table was scrolled
  to, so it shows its last columns or rows, never a spacer longer than the result.
- The table keeps the place the user scrolled it to. Each axis keeps its offset, clamped to the
  table's extent, except that an axis the user left at its far end (within a pixel) stays at
  the far end. The place is put back when loading, an error or collapsing the panel replaces
  the scroll container, and when a new result, a column search or a resized panel changes how
  far the table scrolls; that covers Refresh, automatic recalculation, and switching to another
  node or frame. Only the user's scrolling moves the place, and only along the axis scrolled:
  the scroll event raised by putting it back, or by a narrower or shorter table clamping it,
  does not, so a table that narrows or shortens and grows again returns to where the user left
  it, even if the user scrolled the other axis meanwhile. The row and column windows start from
  the restored offsets, and a scroll frame still pending from before is dropped.
- The cache action is disabled while the point cannot be built or a build is already running. A
  profile response that is neither a completed result nor a started/joined job publishes nothing
  rather than a false success.
- A valid empty/missing chart array prompts the user to add a chart. A non-empty array with every
  card disabled reports that no charts are shown. Duplicate/blank ids and wrong-typed fields are
  invalid configuration, not empty state.
- Explore progress is a determinate ARIA progressbar only while the build or the profile is
  busy. Its value is the displayed fraction clamped to 0-100; native buttons give export actions keyboard semantics,
  and both are disabled when their grid has no body rows.
- Utility save replies cannot clear/show errors for a different active module. A 400 API detail
  matching `line N` highlights that line; list/load errors are toast-visible, not interpreted as
  a missing utility directory.
- Every preview pane (data, explore, modelling, optimiser) renders through `PreviewPanelFrame`,
  which takes no per-pane sizing props: all panes share `PREVIEW_PANEL_DIMENSIONS` (initial and
  minimum height). The only height ceiling is the space available in the parent column: the
  parent's height minus siblings that cannot shrink (banners), since the flex-growing canvas can
  yield all of its height. Dragging and expand-to-top share that ceiling, so a drag reaches the
  same top edge as the expand command. Without a measurable parent the ceiling falls back to the
  frame's own bottom edge, then the viewport height. The frame restores its saved height after
  expand-to-top.
- `PreviewPanelFrame` accepts optional `onRefresh` and `refreshTitle` props and
  renders the labelled Refresh button immediately before its size controls in
  both open and collapsed headers. All preview variants forward the active
  node's existing refresh callback; Explore retains its "Refresh Explore outputs"
  tooltip. While the `PreviewRunContext` (`panels/previewRunContext.ts`) the App
  provides around the active node's preview reports `running`, the same button
  reads **Stop** (danger styling, `data-testid="preview-stop"`) and calls its
  `onStop` instead; a frame without `onRefresh` shows neither. The App's run is
  `previewBusy` or any registered node work (`useNodeWorkRunning`), and its Stop
  calls `stopPreview` and `stopNodeWork(nodeId)`. Ctrl/Cmd+Enter only ever
  presses Refresh, never Stop. Explore extends the context: its run also
  covers a profile job this tab started (`startedHere` on the shared job, kept
  when a later answer joins the same job; one joined from elsewhere is left
  running and does not show Stop), its Stop also stops the profile — a job id
  that arrives after Stop is cancelled at once, and nothing asks for that node's
  profile on its own until the consumer resumes; the pause is kept per node (every
  stopped node's late job is cancelled, whichever was stopped last), so another
  node opened in the panel profiles as usual — and its Refresh resumes
  profiling (a state change, so an eligible profile is asked for at once), asking
  again at once for a profile that failed or was stopped. It has no separate "Cancel profile" button, only "Retry profile"
  for a failed one.
- A loading data preview shows its step progress once the plan is known: "Step k of
  n · <label>" with a determinate bar (`aria-label="Preview progress"`). Steps are
  counted with equal weight, so the bar can jump; before the plan is known it says
  "Preparing inputs…" (or the preparation message) with no bar.
- **Import** (`components/InputImportButton.tsx`) sits beside Refresh in the
  data preview frame of a Data Input that reads a snapshot (`inputSnapshotSource`
  of the node): one other than a direct
  Parquet scan. A Quote Input has no Import; its Refresh re-reads its source
  (below). Import re-reads the source with `ensureInputSnapshots([input], { force: true })`,
  showing "Importing · N rows" once the build has counted rows (a database or
  Databricks read counts each batch, a Parquet or IPC file each slice it writes) and
  "Importing…" until then, and for the whole of a build that counts none (a CSV,
  written in one streaming pass; an API Input's tables), and registers as the node's
  work so the frame's Stop
  stops it. The import belongs to the node that started it
  (`stores/useInputImportStore.ts`), not to the open panel: opening another node
  leaves it running, shown and stoppable on its own node, and its re-preview runs
  only if that node is still open and still reads the same source. A replaced
  document retires it at once (its run, work and Stop leave the node), so a node of
  the new document that reuses the id never shows, stops or continues it; its
  build is still cancelled, and one that refuses to stop, now or after an
  earlier failed Stop, is cancelled again in the background (five attempts, two
  seconds apart) and reported if it never stops. Deleting its node retires it the
  same way (`retireInputImport`), reporting a build that never stops as a deleted
  node's. A retired import, for either cause, raises no "Import failed" toast: the
  node it would be about is gone.
  Every outcome (completed, failed, stopped) re-reads the snapshot status and
  raises the node-data epoch, since a build can publish before a stop or a
  failure reaches it; only a completed, unstopped import re-previews the node.
  Its title says when the input was last imported (`utils/importedTitle.ts`):
  the published generation's time, relative by the app's one rule
  (`utils/relativeTime.ts`: "Imported just now", "Imported 2m ago"), or "Not
  imported yet". A stop whose
  cancellation fails keeps the import running, and Stop cancels it again. A
  Data Input's Refresh keeps its freshness rules; Import is the one action that
  re-reads a source whose changes cannot be detected.
- **Refresh re-reads a structured Quote Input.** Refresh on a JSON, JSONL,
  NDJSON or XML Quote Input with an emitting table re-reads the file and caches every
  table again, whether or not the file changed, and then previews the node
  (`refreshPreview`'s `rereadSource`, in
  [frontend-graph-canvas](../frontend-graph-canvas/low-level.md)). The
  re-read is part of that preview: the loading panel shows the Quote Input
  preparation messages, Stop cancels the build, and opening another node
  supersedes it like any preview. Only the panel's Refresh (and Ctrl/Cmd+Enter)
  re-reads; any other preview of the node or of a node below it, a trace's
  re-preview included, keeps the freshness rules, under which the preparation
  it runs rebuilds only the tables of a changed file. A previewable active node without results gets an explicit empty
  preview frame so Refresh remains reachable. `NodePanelHeader` contains no
  Refresh action; `SchemaWarningBanner` keeps its refresh callback.
- `PreviewPanelTabs` gives exactly one enabled tab `tabIndex=0`; Left/Right wrap across enabled
  tabs, Home/End select the boundary tab, and disabled tabs are skipped.

## Error handling

Preview `loading` and `error` statuses are ordinary render branches. A failed build or profile
request toasts and leaves the panes showing the state the point reports, never fabricated
statistics. A node the graph gives nothing to read, such as an Explore node not yet connected,
says why in the frame's status line (the cache's `problem`, worded by `nodeDataProblemText`)
instead of toasting, as does a node whose data could not be read. Actionable profile execution metrics render in the shared diagnostics banner. Utility
syntax errors remain inline and block a requested file switch; other file-operation failures
toast or display action-local text. Point/profile/card shape is assumed to meet the API contract;
optional overview settings alone are parsed defensively.
Missing or unsupported execution diagnostics stay silent; the primary preview
or Explore failure remains authoritative and no diagnostic-unavailable success
state is fabricated.

## Testing

Tests live in `frontend/src/panels/__tests__/DataPreview.test.tsx`,
`frontend/src/panels/__tests__/PreviewPanelFrame.test.tsx`,
`frontend/src/panels/__tests__/PreviewPanelTabs.test.tsx`,
`frontend/src/panels/__tests__/ExplorePreview.test.tsx` and
`frontend/src/panels/__tests__/UtilityPanel.test.tsx`, plus the focused overview suites under
`frontend/src/panels/explore/__tests__/` and
`frontend/src/__tests__/editors/ExploreChartsConfig.test.tsx`. They cover virtualisation (including the
scroll place kept, and the far right and bottom held, across Refresh, collapsing the panel, a
recalculated result, and a table that narrows or shortens, showing its last columns or rows, and
grows again while the user scrolls the other axis), frames, search, trace click
delegation, boundary/warned execution diagnostics, the status bar naming no seeded
nodes, pivot identity/result/job lifecycle,
overview/chart card ordering and config, the data-cache state and profile lifecycle, chart
list/configure/back/toggle behavior, chart
visualisation empty/error states, roving-tab accessibility, utility saving (nothing while typing; on close, on
file switch and on Ctrl+S; a held close or panel change; Discard; the content a save returns;
text typed during a save, kept and saved next, or a conflict when the file came back changed;
a failed save sent again; a refused delete keeping its draft; the unload warning; stale
responses) and syntax errors; `frontend/src/stores/__tests__/useUIStore.exclusivity.test.ts` pins the
held changes and actions, and `frontend/src/panels/__tests__/UtilityPanel.liveEditor.test.tsx`, with
the real editor, text typed while a close waits on a save, saved before it closes or kept
behind the conflict, Ctrl+S straight after typing, and a preamble changed outside the panel
while the Imports entry is open replacing its text, the next edit there building on it. The Explore suites also pin progressbar name/value semantics, TSV headers and
contents, RFC-4180 CSV quoting through the download blob, full filtered-schema export across
pagination, disabled empty-table actions, and native-button accessibility.
`frontend/src/__tests__/App.utilityPanelLazy.test.ts` and the bundle-budget tests
guard the Utility panel's on-demand chunk boundary. Indicator tests in
`frontend/src/components/__tests__/ExecutionDiagnosticsIndicator.test.tsx` verify memory
pressure, warned strategies, and projection boundaries, including preservation
of the primary title and remediation when diagnostics coexist. Shared layout/constants and small
visual helpers are exercised through these component tests rather than owning standalone suites.

Generic browser preview/smoke coverage is in `frontend/e2e/core-flows.spec.ts`,
`frontend/e2e/data-preview-scroll.benchmark.spec.ts`, and `frontend/e2e/smoke.spec.ts`.
`frontend/e2e/data-preview-scroll.spec.ts` scrolls a preview fully right with the wheel and
checks that it stays fully right, with the new column in view, through two Refreshes that each
add a column. `frontend/e2e/replaced-data.spec.ts` replaces data files under open nodes (see the
module map). In `frontend/src/hooks/__tests__/usePipelineAPI.test.ts`, a selected preview, a
Refresh and a Refresh that previews an upstream node first each ask for none of the columns the
node last previewed with, against a server that refuses the remembered one, and a node whose
Refresh failed is asked again when it is shown again rather than showing its earlier rows.
`frontend/src/panels/__tests__/ExplorePreview.test.tsx` and
`frontend/src/__tests__/editors/BandingEditorStats.test.tsx` show
the Overview and the Banding editor's count following a point whose data version moved, after
one Refresh with no build, and `frontend/src/panels/explore/__tests__/SchemaTableCard.test.tsx` a
searched long schema refreshed to a short one showing every column.
Explore owns a dedicated browser journey in `frontend/e2e/explore.spec.ts`: it authors and
connects an Explore node, caches the whole dataset, reloads the application, opens Pivots,
asserts that the profile's post-code schema populates the field palette, commits a Pivot
with fixed decimal places for a Column, Row, and Value, and observes those formats in its calculated
result. Focused component tests additionally exercise rejected or
malformed build and profile responses and rejected cancellation so those failures cannot leave a
job or the cache action in a false-success state.

## Modelling config panes

The modelling pane behavior is defined by
[frontend-modelling-optimiser-ui](../frontend-modelling-optimiser-ui/high-level.md#modelling-config-panes).
`frontend/src/panels/PreviewPanelTabs.tsx` is the generic tab-strip owner and accepts one
optional per-tab indicator descriptor with a semantic kind and accessible label. It renders a
compact visible mark/text without relying on colour alone and includes the indicator meaning in
the tab's accessible name or description. Callers that omit indicators render exactly as before.

Indicators do not change the active key, enabled-tab list, click behavior, `aria-controls`,
equal-width sizing, or the existing roving-focus contract: exactly one enabled tab is tabbable;
Left/Right wrap, Home/End choose the boundaries, and disabled tabs are skipped. Updating only an
indicator must not move focus or select a different tab.

`frontend/src/panels/__tests__/PreviewPanelTabs.test.tsx` proves warning and active indicators,
visible/non-colour-only output, assistive text, indicator-only rerenders, and unchanged mouse,
disabled-tab, ARIA and Arrow/Home/End behavior. The modelling and node-editor components are
recorded consumers in `specs/ownership.toml`.
