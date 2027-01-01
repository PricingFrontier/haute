# Frontend Shared Infrastructure — High-Level Specification

## Purpose

Every other frontend component (graph canvas, node editors, tracing, git UI,
modelling/optimiser UI, explore/EDA, preview) needs the same handful of
cross-cutting services: one way to call the backend, one place to hold
results and settings that must survive a panel unmounting, one visual
language for colours, and a handful of chrome widgets (toasts, modals,
tooltips, search) that every feature reuses rather than reinventing. This
component is that shared substrate. It solves the problem of N features each
growing their own fetch wrapper, their own "is this dropdown open" state
machine, or their own colour constants — which would fragment error handling
and make the app look inconsistent.

It also owns the browser entry point: `main.tsx` mounts the app inside a root
`ErrorBoundary`, so a crash in any single feature degrades to a recoverable
panel instead of a blank white screen.

## Scope

In scope:
- The typed HTTP client (`api/`) and the runtime response parsers that
  guard the JSON/DOM boundary. The client dynamically loads the modelling
  training parsers from `types/trainGuards.ts` only for train/status/estimate
  responses, keeping that large contract outside the initial bundle. This also
  includes the bundle-split companion
  `api/dispersion.ts` (GLM dispersion-estimation endpoints), which lives
  outside `api/client.ts` so code reachable only from a lazy-loaded panel
  stays out of the initial JS bundle while sharing the client's exported
  `request`/`post` fetch machinery rather than reimplementing it. The
  assistant-owned split endpoint module consumes the same shared transport
  contract but belongs to
  [frontend-assistant-ui](../frontend-assistant-ui/high-level.md).
- Cross-cutting Zustand stores: node computation results
  (`useNodeResultsStore`), app-wide settings/caches (`useSettingsStore`),
  toast notifications (`useToastStore`), and layout/modal chrome
  (`useUIStore`).
  Explore pivot jobs and results use composite Explore-node/pivot identities,
  share terminal polling semantics with other jobs, and retain successful
  matrices across pane unmounts and visibility toggles.
- The design-token layer, which lives in `index.css`: the CSS
  custom-property colour primitives (surface/text/accent hues and the
  success/warning/danger intensity ladders, chart and syntax colours),
  the colour role tokens layered over them (e.g. the success-family
  roles and the `--diff-*` aliases), which name what an element is for
  rather than its shade, and the typography role token `--font-data`,
  which aliases Tailwind's `--font-mono` face for the same
  purpose-not-appearance reason. Components consume these as
  `var(--...)` references directly, in stylesheets and inline styles
  alike. `theme/colors.ts` is a narrower TypeScript-side companion:
  grouped `var(--...)` string constants
  (structure/status/model/chart/syntax) for code that needs a token as a
  JS value, plus the literal `NODE_GROUP_COLORS` palette — it is a
  consumer-facing view of the token layer, not the layer itself.
- `haute-ui` (`frontend/src/haute-ui/`), the chrome kit Haute's toolbars and palettes are
  built from, the pipeline editor's and the workbench's alike, so the two match by
  construction: the toolbar's stylesheet, the React components the toolbar is built
  from (the brand, a two-row column, a labelled toolbar button, Undo/Redo,
  Zoom In/Zoom Out and Save/Commit), the palette's shell (its column, its
  header with the minimiser, the strip that reveals it again, and its items, with
  their stylesheet), the frame of a right-hand panel (resized from its left edge,
  with a header and Close), and the native dropdowns' colours. Haute's `Toolbar`
  and node palette render these components, as the workbench's toolbar and palette
  do.
- Chrome widgets and app-shell surfaces: `ErrorBoundary`, `Toast`,
  `ModalShell`, `Tooltip`, `ContextMenu`, `KeyboardShortcuts`, `Toolbar`,
  `GlobalConstantsPanel`, `BackgroundJobPolling`, `NodeSearch`, `BreadcrumbBar`.
  `GlobalConstantsPanel` is the sole global-constants editor.
- Small generic hooks with no domain knowledge: `useClickOutside` (a menu or box
  closes on any press outside it, a workbench sheet component's included),
  `useDragResize`, `useJobPolling` (+ its orchestrator
  `useBackgroundJobs`), `useMlflowBrowser`, `useSchemaFetch`,
  `useStaleConfigEstimate`.
- Canonical shared types (`types/node.ts`, `types/trace.ts`,
  `types/banding.ts`) and the generic formatting/naming utilities
  (`utils/formatBytes.ts`, `utils/relativeTime.ts`, `utils/formatValue.ts`,
  `utils/color.ts`, `utils/dtypeColors.ts`, `utils/portableKey.ts`,
  `utils/chartHelpers.ts`, `utils/formatTrace.ts`,
  `utils/mlflowOptimiser.ts`). Each repeated concern has one helper: error
  text (`api/errors.ts`), byte counts (`utils/formatBytes.ts`), durations and
  abbreviated numbers (`utils/formatValue.ts`), relative times
  (`utils/relativeTime.ts`), canonical JSON (`utils/canonicalJson.ts`), calendar
  days (`utils/isoDate.ts`), the job-status vocabulary (`api/types.ts`) and the
  object guard (`types/guards.ts`); lint rejects a new local copy. Numbers follow
  the browser's locale on every surface. Every panel
  says how long ago something was by one rule, so one instant reads the same in
  the git panel, the assistant's chats, the Files panel, Explore and the
  underwriter app: "just now" under a minute, then whole minutes, hours and days
  ago ("5m ago", "3h ago", "2d ago") below a week, then the day and month, with
  the year when it is not this year.
- The application bootstrap (`main.tsx`).

Explicitly out of scope (owned elsewhere, even though the files live under
the directories this spec covers):
- React Flow canvas state, undo/redo history, node/edge CRUD, drag-drop,
  layout, and the graph-shaped `useGraphStore` — see
  [frontend-graph-canvas](../frontend-graph-canvas/high-level.md). The
  hooks `useGraphCanvasState`, `useEdgeHandlers`, `useNodeHandlers`,
  `usePipelineAPI`, `usePanelGraphContext`, `useSubmodelNavigation`,
  `useWebSocketSync`, and `useKeyboardShortcuts`'s canvas-editing bindings
  all live in `hooks/` but belong conceptually to graph-canvas; this spec
  only covers `KeyboardShortcuts.tsx` as a chrome widget (the *modal*, not
  the App-level key bindings hook).
- Optimiser config plumbing (`useConstraintHandlers`, `useDataInputColumns`) and the primary
  contracts for `utils/configField.ts` and `utils/banding.ts` — see
  [frontend-modelling-optimiser-ui](../frontend-modelling-optimiser-ui/high-level.md).
  Node editors are direct consumers of `frontend/src/utils/configField.ts` and
  `frontend/src/utils/banding.ts`; `utils/edgeJoin*.ts` remains owned by
  [frontend-node-editors](../frontend-node-editors/high-level.md).
- Node-type/connection plumbing (`utils/connectionValidation.ts`,
  `utils/apiInputPorts.ts`, `utils/flowElements.ts`,
  `utils/flowHandles.ts`, `utils/nodeTypes.ts`,
  `utils/nodeTypeRegistry.ts`) — these belong to graph-canvas despite the
  node-editor-adjacent naming; see
  [frontend-graph-canvas](../frontend-graph-canvas/high-level.md).
- Trace playback (`useTracing`) — see
  [frontend-trace-ui](../frontend-trace-ui/high-level.md).
- Modelling/optimiser-specific objective logic (`utils/trainingObjective.ts`) — see
  [frontend-modelling-optimiser-ui](../frontend-modelling-optimiser-ui/high-level.md).
- Git-specific undo entries (`utils/vcHistory.ts`) and all git chrome
  (`BranchIndicator`, `BranchManager`, commit/push/divergence modals) — see
  [frontend-git-ui](../frontend-git-ui/high-level.md). This spec covers only
  the generic `ModalShell` that those dialogs are built on.
- Graph diffing/execution-metrics/preview-shape utilities
  (`utils/buildGraph.ts`, `utils/graphDiff.ts`, `utils/graphHelpers.ts`,
  `utils/graphPerformance.ts`, `utils/graphSnapshot.ts`,
  `utils/executionDiagnostics.ts`, `utils/makePreviewData.ts`,
  `utils/columnFingerprint.ts`, `utils/activePreview.ts`,
  `utils/shallowNodeHash.ts`, `utils/validateConfigRefs.ts`,
  `utils/layout.ts`) — these are graph-canvas internals despite living in
  the shared `utils/` folder.

The global styling contract (`index.css`), reusable compact-choice and
node-icon controls, and the `components/form/` public form primitives are
also shared infrastructure. `chartHelpers`, `formatTrace`, and
`mlflowOptimiser` are side-effect-free shared leaf utilities: their domain
panels own the workflows that consume them, while this component owns their
consistent formatting and classification contracts.

## Behaviour

**API client.** Every backend call goes through the transport in
`api/client.ts`, which returns typed data or throws `ApiError` (HTTP
non-2xx, carrying `status`/`detail`/`body`) or one of the three ways a request gets no
answer of Haute's: `ApiTimeoutError` (the request was aborted by its own timeout guard,
distinct from a caller-initiated abort), `ServerUnreachableError` (no answer at all) or
`ForeignAnswerError` (an answer that is not Haute's: a page where JSON was due, such as a
proxy's sign-in page sent with 200, or a gateway's 502, 503 or 504 without a detail of
Haute's). A read (GET, HEAD, OPTIONS) retries transient failures (no answer, 5xx) with
exponential backoff and jitter. A write is sent by its kind, and no caller
chooses: a write that names a revision it replaces, or none, is sent once, since its
answer can be lost after it landed and a repeat would name a revision that is gone; a
keyed write, whose body names an operation key the server keeps an answer for, is sent
through one call (`sendHeld`) that keeps it with its key while its answer has not come,
or came as a server failure or could not be read, and repeats it before anything newer
under that hold is sent, until an answer below 500, or a 503 that refused its first send before
anything was written (the underwriter app's quote store whose tables do not fit, or none
named), lets it go; such a 503 answering it sent again says nothing of the send before, which may have landed, so it stays held. A keyed write's content
that changes takes a new key. Concrete JSON
endpoint functions pass successful responses through a runtime parser before
returning, so backend contract drift raises a descriptive `Error` at the call
site instead of `undefined` propagating silently into a component. The
exported generic `request`/`post` helpers, `postRawStream`, and caller-generic
`readJson<T>` are deliberate exceptions: a split module must request
`unknown` and validate its concrete response locally before exporting a typed
value; the contract is not asserted by `types/guards.ts` or by the generic type
parameter. A 403
whose detail matches the "missing/invalid session" reason fires a
`window` `CustomEvent` (`HAUTE_SESSION_EXPIRED_EVENT`) rather than being
handled locally — any part of the app can listen for session expiry without
the client needing to know about auth UI. Before `App` mounts,
`bootstrapHauteSession()` makes one same-origin, no-store POST, bounded by a
deadline, and lets the browser retain the returned HttpOnly cookie; concurrent
callers share the same promise. A forced refresh requested while a normal bootstrap is active
is queued behind that request rather than incorrectly joining it. The token
never enters JavaScript, request headers assembled by the client, or a
WebSocket URL. Bundle-split modules such as `api/dispersion.ts` reuse the
generic transport and own local response parsers so they remain outside the
initial chunk. `runDispersionEstimate` fronts a backend job that runs off the
request thread: it waits through the shared `waitForJob`, polling a
`.../status/{job_id}` endpoint on a fixed interval, and resolves only once the
job reaches a terminal status, so callers can
still `await` a single promise for what is, on the wire, a start-then-poll
sequence — distinct from `useJobPolling`/`useBackgroundJobs`, which track
jobs the user can navigate away from and revisit.

The shared boundary also owns the versioned execution-strategy diagnostic,
I/O capability, input-cache, and explicit output-write shapes. The diagnostic's
static TypeScript types, constants, and standalone structural validator are
generated from the canonical Pydantic contract; the handwritten parser owns
collection state/count relationships, strategy/status mapping, canonical order,
calibration consistency, compatibility handling, and stable projection into the
UI type. Strategy diagnostics retain known status fields and bounded
unavailable/truncated detail; an unsupported version becomes unavailable, while
a malformed matching version throws rather than being repaired by a feature panel.
Capability order and unsupported legs remain intact, and cache
readiness/freshness/progress are separate typed values.

**Result caching.** `useNodeResultsStore` is the only place preview rows,
optimiser solves, training runs, and Explore pivot matrices are kept
once computed; the data an Explore preview profiles is the shared data point's,
kept in `useNodeDataStore`. Each result category (`previews`, `solveResults`,
`trainResults`, `pivotResults`) is bounded to a fixed entry count and evicted
by least-recently-touched. In all four caches the currently pinned/open node's
entries survive eviction pressure; the pivot trimmer excludes the pinned node's
entries entirely from eviction candidates. A
config-hash (`hashConfig`) lets panels detect
"this result is stale relative to the current node config" without deleting
the old result. Despite its historical name, `hashConfig` is the exact
deterministic canonical JSON identity: root-only transient fields are
removed, object keys are recursively sorted, array order and normal JSON
normalisation are retained, and genuine serialization errors remain visible.
Cache reads compare every result-affecting dimension — canonical config,
source, structural generation and, for previews, row limit — so distinct
configurations cannot alias through a fixed-width digest. Frontier point
selection is a pure re-derivation from cached
frontier data — selecting a different point never re-fetches unless the
caller asks the backend to solve/select explicitly.

Active solve, train, Explore, and Pivot jobs additionally capture the
authoritative pipeline document identity/status fence. A live revision,
status, capability, or graph-synchronisation change drops active polling
state, and a late response rechecks its captured fence before it can enter a
result cache.

**Global settings.** `useSettingsStore` holds row limit, streaming chunk
size, per-section open/closed UI memory, the MLflow connectivity check
(fetched once, shared, retried on a 10s cooldown after failure), the list of
named data sources plus which is active, and a 30-second file-listing cache.
Adding a source runs the label through browser-owned `portableKey()`. Case is
preserved; if distinct labels converge after punctuation handling, the store
detects the occupied key and refuses the second addition. `addSource` returns a discriminated `AddSourceResult`
(`{ok: true, key}` or `{ok: false, reason: "empty" | "duplicate", key?}`),
allowing callers like `Toolbar` to surface *why* the add was rejected —
blank name vs. a label that sanitises onto an already-existing key — rather
than closing with no feedback.

**Toasts.** `useToastStore` deduplicates by exact `(type, text)` match while
an identical toast is still on screen; the toast queue is capped at 10
visible entries. Error toasts, and a toast added as sticky (one the reader must not miss,
such as a commit ruff didn't check), do not auto-dismiss; all others dismiss
after ~3 seconds (enforced by `Toast.tsx`, not the store).

**Chrome widgets.** `ErrorBoundary` wraps the root and each independently
recoverable panel in `App.tsx`, so one feature's crash doesn't take down the
whole editor. `ModalShell` is the shared dialog primitive — backdrop click (one whose
press began on the backdrop: text selected past the panel's edge, and the second click of a
double click on the button that opened the dialog, leave it open with what was typed),
Escape-to-close (except an Escape a field inside has consumed, such as a search
box clearing its text), and a full focus trap (Tab wraps inside the dialog, focus
returns to the triggering element on close) — used by `KeyboardShortcuts`
and by every git dialog. The focus trap is installed for the modal lifetime;
parent re-renders update callback refs without refocusing the dialog or
rebuilding its listener. `Tooltip` is a zero-delay, self-clamping hover
label that repositions to avoid clipping the viewport edge. `ContextMenu` is
the right-click node menu with roving-tabindex arrow-key navigation. In the pipeline
editor a right-click opens one of the editor's menus or nothing: the browser's own
menu opens only in a text field, a text area or a code editor (for cut, copy, paste and
spelling) and on a link (to copy its address or open it in a new tab). The underwriter
app leaves the browser's menu alone.
`Toolbar` is the app's top chrome: it organizes controls into a 56px 2-tier stacked
column layout. The brand section displays the lowercase brand heading and
package-derived browser version, aligned to the node palette
boundary (x = 181px). Adjacent columns house the source selector stacked above a
Pipeline control that shares its width and opens the pipeline settings pane, a column
the workbench's toolbar has in the same place
(preview/chunk row limits and the cached-data inventory), integer-ms timing and memory breakdowns, undo/redo with
text labels, zoom in/out, centre/layout, Submodel/Instance selection actions, Utility above Constants,
Pipeline files above Local files, assistant and a Help menu (Documentation, Hotkeys, Report a bug), and the working branch indicator stacked above
equal-width Save and Commit buttons. The Pipeline control reads "Pipeline" while the server is
reachable, whatever the calculation mode, and "Offline" once live sync has lost the server. The toolbar carries no unsaved-changes indicator. Its frame, brand, Undo/Redo
and Zoom In/Zoom Out columns and Save/Commit pair are `haute-ui` components, the same ones
the workbench's toolbar is built from. Its right-hand group, Pipeline files over Local
files, Assistant over Help, and the branch indicator with Save and Commit, is
`ProjectControls`, which the workbench's toolbar ends with too
([workbench](../workbench/high-level.md)).
Pipeline files and Local files each open the Files panel on its place
([server-api](../server-api/high-level.md)): Pipeline files on the pipeline folder's
versioned `files/`, Local files on the project root's unversioned `files/`, which holds
`data/` and `outputs/`. The panel shows one folder at a time under a breadcrumb that starts
at the place's folder (`rating/files` or `files`), a file's size and when it changed, and in
Pipeline files a file not yet in version history (New), one edited since it was
committed (Changed), or one `.gitignore` ignores (Ignored). Files
dropped on it, or picked through Upload, go into the folder showing or the folder row they
are dropped on (at Local files' root, into `files/data/`), one at a time with their progress; a
name already there asks before replacing it, a dropped folder is refused, and a folder that
only downloads takes none. Each file offers Download, and Delete where files can be added.
A pipeline-place write or delete is a save, reported as a save is. A replace raises the
node-data epoch, so a displayed preview is fetched again. A file dropped anywhere that does
not take files is ignored rather than opened by the browser.
`NodeSearch` is the Ctrl+K command palette, windowed to
render only visible rows for large graphs; the application loads its module
only when the palette is opened, so this user-triggered surface is not part
of the initial browser bundle. `BreadcrumbBar` shows the pipeline →
submodel navigation stack and is hidden entirely at depth 1.

**Reusable controls and style.** The global stylesheet establishes the initial dark canvas and
semantic tokens that all panels consume; it also owns native-control, scrollbar, and React
Flow interaction defaults. `NodeTypeIcon` displays the canonical icon/colour and maps an
unknown node type to Polars. `ToggleButtonGroup` is a real single-choice radio
group: only the selected option is in the tab order and Arrow keys/Home/End change both
selection and focus. An option can be disabled with a reason: it is greyed, neither a click
nor Arrow/Home/End selects it (they skip to the next enabled option), and the reason is its
tooltip. The shared form primitives associate labels with controls, honour
disabled state, and buffer text locally until an explicit commit boundary, so typing into a
graph-backed configuration cannot create one undo entry per character.

**Panel values and Undo.** A value being edited in a panel or a node, whatever its kind (a
line of text, a number, a JSON text, a grid cell, a list of rows), is held by one shared
draft, `useCommittedDraft`: a code editor's typing not yet flushed, a colour being picked and
the Columns tab's empty selection among them. The field shows the stored value until the
analyst types; the typed draft commits once, on blur or Enter (a text area: on blur), as one
undo step, and a commit whose value is unchanged commits nothing. When the stored value moves
under an open draft, by an Undo, a Redo, a live-sync frame or any other change from outside
the field, the draft lets go and the field shows what the store holds. A code editor follows
the same rule: a change from outside replaces its text and drops typing not yet flushed,
while the echo of its own last flush leaves typing since then alone, every owner storing
exactly the text it is sent; its typing not yet flushed is an open draft, which a save
commits first and a late answer waits for. A colour picked with each step previewed in the
store keeps its draft through those previews, as a commit that stays does, and lets it go on
any other change. A list's row, and the selected item of a list, keep their fields' drafts
by the row's identity from `useRowKeys`, never by position, so a change from outside that
leaves the same text at the same place gives the row a new identity and its draft goes. A draft belongs to the
item it edits: a value in a list's row is keyed by that row's identity rather than its
position, and a row keeps its identity only through the list's own edits, additions,
removals and moves; a list replaced from outside, as by an Undo, gives every row a new
identity, so no draft or remembered value passes to another row. A value a panel remembers
beside the stored one (a Banding factor's rules under its other type) is held against the
same identity and lets go the same way. A draft its owner refuses (an invalid number, JSON
that does not parse) stays on screen with its reason and is not committed. Every save, of the
pipeline or of one node, first commits each open draft, as leaving its field would, and then
waits for each commit still resolving, so what is saved is what the panels show; a refused
draft is left out and keeps its reason on screen. Whether any field is being typed in can be
asked of the shared draft from outside React. A code editor keeps its own rule for now: a
change from outside that arrives while it holds typing not yet flushed waits until that typing
is committed or reverted.

**Late answers.** An answer from the server is written to the page only while what asked for
it is as it was. Every request whose answer is written to state, or followed by anything that
writes state, is asked through one helper (`utils/answers.ts`), which records, when it is
asked, what the answer belongs to: the newest request of its kind, or the one a further page
belongs to; the pipeline document on show, or for an answer about running it, the document's
execution fence; the graph as it stood (an edit, an Undo, a Redo, a view change or a load moves
it); a node, by address; whether a field holds text typed and not committed, asked of the
shared draft; and any other state the answer was asked under, such as the Workbench form, the
branch a list was read on or the file a panel shows. An answer that arrives once any of these
has moved is dropped, or handed back marked stale to a caller that settles it: a repair whose
document live sync has already replaced closes its dialog and keeps the document on show; a
deleted file still leaves the list. What runs after an answer (a flag cleared, a list read
again, a toast) runs in the helper's handlers, under the same check. A flag a request set
while it waited, such as a list's loading of a further page, is reset the moment the request
stops being current, not when its answer comes, so dropping the answer never leaves it set. A
read is aborted at that moment; a write is never aborted, since what it did would then be
unknown, and its answer is dropped or settled. A component's requests are let go when it
unmounts, and an effect's when it runs again. No code writes state after waiting for the
server any other way: a scan of the browser source fails for any function that does.

**Typed numbers.** Text typed as a number is read by one grammar, the same in every field, in
every browser language and on the server. A number is, once the typed spaces are trimmed from
either end: an optional sign and an optional currency sign (`$`, `£` or `€`, either side of the
sign, spaces allowed after it); digits, either ungrouped or grouped in threes from a first group
of one to three digits that does not start with 0, all groups separated by commas or all by
spaces (a space, a no-break space, a thin space or a narrow no-break space); an optional point
and fraction digits, or a point and fraction digits alone; an optional exponent (`e` or `E`, a
sign, digits); and the value finite. The point is the only decimal mark. Text that could be two
numbers is refused and never guessed: `1,5` (one and a half, or fifteen), `1,00`, `12,34,567`,
`1 000,50` and `0,500` are not numbers, while `1,000`, `1,234.5`, `£ 1 000` and `0123` are. So
are `1E5` and `.5`; `1_000`, `0x10`, `nan` and `Infinity` are not. The typed spaces are one
named list, kept by both languages and the case file (`TYPED_SPACES`): tab, line feed, line
tabulation, form feed, carriage return, space, no-break space, Ogham space mark, the spaces
U+2000 to U+200A, line and paragraph separators, narrow no-break space, medium mathematical
space, ideographic space and the byte-order mark. Whether a value counts as typed at all is the
same list's: text holding only those characters is empty.

The grammar is read in two named ways, because they answer two questions. A field declared
numeric (a relativity, a boundary, a bound, a share, a count, a Decimal or an Integer column
of the workbench, a params file's number) reads text as a number or refuses it; a whole-number
field reads a whole number exactly however large, and refuses a fraction. A Constant's value,
which has no declared type, is a number only when it is canonical finite decimal text, the
text a number is written as: digits with an optional `-`, no leading zero and not `-0`, which
stay a whole number (refused outside a 64-bit integer's range), or digits, a point and digits
that are the float's shortest digits written without an exponent (`2.5`, `0.00001`, `5.0`; not
`2.50`), which stay a float; a whole number or a float given as such (from the settings file)
is the same; a boolean stays a boolean; `nan`, `inf` and `infinity`,
with any sign or letter case, and a non-finite float are refused, naming the constant; anything
else, `0123`, `1E5`, `1.50` and `True` among them, stays text. Both readings are held to one
case file (`frontend/src/utils/__tests__/fixtures/typedText.json`), each case's text with its
type and value or its refusal under each way, which the browser's reader
(`frontend/src/utils/typedNumbers.ts`, the Constant's reading in `constantValues.ts`) and the
server's (`src/haute/_typed_numbers.py`) are both tested against.

Every box of the editor and the Workbench that edits a stored number is the one shared field,
`NumberField` (`components/form/NumberField.tsx`), or, in a grid, a cell drawn on its draft
(`useNumberDraft`: the Rating tables' relativities): it shows the stored number, reads what is
typed by the grammar on blur or Enter under the field's rule (a whole number, a least and a
greatest, whether it may be blank), commits the number, and refuses anything else in words,
keeping the draft on screen (a decimal comma: "Use a point for decimals."; otherwise what to
enter, "Enter a whole number from 1 to 12."). A stored number its rule refuses (from a settings
file) is marked without any typing. It is a text field, never the browser's own number input,
which reads and drops characters by the browser's language. A value the field stores is
stored as a number, not as its text: a Rating Step's Default and a combined output's Base
Value among them. A box whose value may be a number or something else reads its text by the
same grammar: a Banding boundary is a date on a date factor and otherwise a number, stored as
the number's own text; a Constant's value is read the Constant way, refusing what no column
can hold; a Global Constant's value is read by its declared type; a dialog's own form (the
Generate bands dialog, the Insert rows box) reads its text by the grammar when it is used.
No other code on either side reads typed text with the language's own number parsing
(`Number`, `parseFloat`, `parseInt` and unary `+` in the browser; `float`, `int` and `Decimal`
in Python): a scan of the browser's sources by their types
(`frontend/src/components/form/__tests__/typedNumbersByHand.test.ts`, which also refuses an
element of `type="number"`) and a mypy plugin over the server's
(`scripts/mypy_typed_numbers.py`, loaded by `[tool.mypy] plugins`) fail for any such call on
text that is not on a list of named exceptions, each one call with its reason, so another
conversion beside an excepted one is still refused (a regular expression's
matched digits, a select's own option value, an environment variable, an answer's field). The
plugin sees text by its declared type; a setting the server receives as `Any` is read through
`setting_number`, the grammar for a value a settings file holds as a JSON number or as text.

**Pipeline imports.** The Utility pane's file list starts with a fixed `Imports` entry, which
edits the pipeline's preamble with `CodeEditor`, notes that `import polars as pl` and
`import haute` are always included, has no delete button and never goes through the utility
file routes. The app applies every change with the graph store's raw preamble setter, so
importing text immediately affects derived dirty state without making an undo entry per
keystroke. Module reads and `Imports` selection transitions each take the turn of the panel's
selections (see "Late answers") so a late utility file response cannot steal a newer selection;
before and after each utility module read, pending and in-flight autosaves are drained,
and per-module unsaved drafts and rejected save errors are retained so typing while a
read is pending never loses an unpersisted draft or replaces it with disk bytes.

**Global constants pane.** The toolbar's Constants button, under Utility, opens the Global
Constants pane in the right-hand panel; it edits the pipeline's
[global constants](../pipeline-config/high-level.md#behaviour). It is one table, so every
constant's value for every source shows at once: a row per constant in file order, with columns
for its name, its type (Integer, Decimal, Text, True/false or Date), a "Split by source" switch,
one column per pipeline source in the toolbar's source order, the number of nodes that read it
(naming them on hover) and a bin that deletes it. A uniform constant's one value spans every
source column; a split constant has a cell per source. Add constant appends an empty uniform
`float` (Decimal) constant with a generated free name (`constant_1`, `constant_2`, …). Values
are edited with the input that fits the type (a number field, text, true/false, a date). The pane validates as the analyst types, and marks each invalid name, duplicate name and invalid
value, outlining the cell and listing the reason under the table. It marks a split constant's
source value as missing (a dashed cell, also listed) when the source has none, or has an empty one
for a type other than text (an empty text value is a value), and the toolbar's Save stays
available. Save is refused while any constant is invalid.

- Switching "Split by source" on fills every source's value with the uniform value. Switching it
  off keeps the `live` value; when another source's value differs, the pane first asks for
  confirmation, naming the values it discards.
- Changing the type keeps each value that converts exactly (an integer to a float, a whole
  float to an integer, any value to text) and empties the rest, which the pane then marks.
- Each constant lists the nodes that read it, through code or steps, in the canvas and in
  every submodel. Deleting or renaming a constant that is read first asks for confirmation,
  naming those nodes; a name commits when its field loses focus. A rename leaves code text
  alone, so save refuses the old name's code reads until they are edited.
- Adding a source gives each split constant an empty, missing value for it. Removing a source
  whose values some split constants hold first asks for confirmation, naming them, and then
  removes those values. A `by_source` key that is not a pipeline source is listed in the pane's
  warning line, with a button that removes it.
- When the constants file failed to load, the pane shows the load error and is read-only, and
  save sends no constants.

Constants edits are on the canvas undo stack and in the dirty state. Adding, deleting, renaming,
changing the type, switching the split and removing unknown-source values are one undo step
each; a value edit is one step from its first keystroke until its cell loses focus, while every
keystroke still reaches the store so the pane validates as the analyst types. Undo and Redo
restore the constants together with the graph, and undoing back to the saved constants reports
clean. Removing a pipeline source removes its constant values without an undo step, as the
source removal itself has none. Every execution request (preview, training, the optimiser, Explore,
Data Output and Output) carries the valid constants and the load error, and a save carries the
constants.

**Leaf helpers.** Chart ticks and optimiser-mode inference are deterministic and side-effect
free. Trace formatting makes special values and calculation substitution visible rather than
normalising them away; malformed/circular object values are not caught by the formatter and
therefore fail at the caller, consistent with the application's fail-loud policy.

## Design rationale

- **Fail loud, not soft.** The API layer and the result-cache parsers
  (frontier-point derivation in `utils/optimiserSolveResults.ts`) throw on malformed input rather
  than defaulting — per the project's error-handling policy, a wrong
  fallback is worse than a visible crash, because a silent fallback hides
  the bug that produced it.
- **Retry only what's safe to retry.** Reads retry transient failures; a write
  never does by itself. Retrying a write without server-side dedup risks a duplicate
  (a second training job), and a write that names the revision it replaces is refused
  on a repeat once the first landed, its revision gone. A write the server can answer
  twice carries an operation key, and only the one keyed call repeats it, exactly,
  while its fate is unknown. 4xx responses never retry — they mean the request itself
  is wrong, not that the server was briefly unavailable.
- **Entry-count LRU, not byte-accurate.** `useNodeResultsStore`'s caches
  evict by count rather than measured memory, because preview payloads are
  already bounded by backend row/column limits and byte-accurate browser
  accounting would add cost and noise for a case that isn't causing
  problems yet.
- **Separate stores by concern, not by feature.** Toasts, settings, and
  layout chrome are three different stores (not one monolith) specifically
  so that a component depending on "is the palette open" doesn't
  re-render on every MLflow poll tick.
- **CSS variables, not hard-coded hex, for anything theme-sensitive.**
  Theme-sensitive colour is declared once as custom properties in
  `index.css`, with role tokens aliasing the raw intensity-ladder
  primitives so call sites reference purpose, not shade; components use
  `var(--...)` rather than literal colours (the role-layer boundary is
  guarded by the tokenization gate in
  `frontend/src/__tests__/cssColorTokenization.test.ts`). `theme/colors.ts` follows
  the same rule where TypeScript needs a colour value, re-exporting
  `var(--...)` strings rather than hex — except for the small
  `NODE_GROUP_COLORS`, `PIVOT_CHART_COLORS`, and
  `PIVOT_CONDITIONAL_FORMAT_COLORS` palettes, which are fixed branding or
  visualisation semantics rather than theme roles. The semantic-colour
  tokenization test rejects fixed colour literals everywhere else.
- **One chrome kit.** The toolbar's frame and controls, the palette's shell and the
  side panel's frame are one directory the pipeline editor and the workbench's view both
  render, so the two toolbars and palettes match by construction rather than by copied
  styles. Its stylesheets are plain CSS, written when the kit was also an npm package
  for Obverse's standalone form builder, whose own Tailwind build could not see the
  editor's utilities, and kept so now that the builder has landed in Haute: they read as
  one unit, and `frontend/src/haute-ui/__tests__/tokens.test.ts` pins that they draw
  colours only from `index.css`'s tokens and keep the layout the toolbar, palette and
  side panel rely on.
- **Endpoint modules split out of `api/client.ts` when their only
  consumer is lazy-loaded.** `api/dispersion.ts` exists as a separate file
  — not more exports on `client.ts` — specifically so its code isn't
  reachable from the initial bundle graph; `frontend/scripts/check-bundle-size.mjs`
  gates the initial-gzip budget this layout exists to respect. The
  pattern generalises — `api/assistant.ts` follows the same split for the
  assistant panel's endpoints (including its status/session/history parsers and
  fully validating SSE reader, the same feature-owned local-parsing rule
  `api/dispersion.ts` follows) rather than growing `client.ts`
  unconditionally. Large response parsers can preserve the same boundary
  independently: `client.ts` dynamically imports `types/trainGuards.ts` from
  its modelling train/status/estimate methods, and the bundle checker treats
  that parser chunk as lazy-only and rejects a startup modulepreload.
- **A cached result's staleness key is `configHash` + `source` +
  `structuralVersion`, never `configHash` alone.** Cache entries (`CachedExploreResult`,
  `CachedSolveResult`, `CachedTrainResult`) and `useStaleConfigEstimate` compare all three
  dimensions because a matching config hash under a different data source or graph
  revision would otherwise falsely read as current.

## Interactions

- Consumed by every other frontend component: graph canvas
  ([frontend-graph-canvas](../frontend-graph-canvas/high-level.md)), node
  editors ([frontend-node-editors](../frontend-node-editors/high-level.md)),
  tracing ([frontend-trace-ui](../frontend-trace-ui/high-level.md)), git UI
  ([frontend-git-ui](../frontend-git-ui/high-level.md)), the assistant panel
  ([frontend-assistant-ui](../frontend-assistant-ui/high-level.md)), and the
  modelling/optimiser, explore/EDA, and preview panels — all of them call
  through `api/client.ts`, read/write `useNodeResultsStore` /
  `useSettingsStore` / `useToastStore` / `useUIStore`, and render inside the
  chrome this component provides.
- [workbench](../workbench/high-level.md): the API client validates the workbench's
  status, tables and form with the generated contract; the workbench's toolbar is built
  from `haute-ui` and `ProjectControls`, its palette and properties panel from the kit's
  palette shell and side panel, its schema editor and panel from the shared form
  primitives, and its field order from the list-reorder hook the step editor's cards use.
- Talks to [server-api](../server-api/high-level.md) exclusively through the
  typed functions in `api/client.ts` — no other module in the frontend is
  expected to call `fetch()` directly against `/api/*`; split endpoint
  modules (dispersion, assistant) consume `client.ts`'s exported fetch/stream
  helpers rather than hand-rolling transport, which is how the rule holds
  even for the assistant's non-JSON SSE stream.
- `useBackgroundJobs` (mounted once via `BackgroundJobPolling`) polls optimiser
  solve, training, Explore pivot, node-data build and data-profile jobs
  regardless of which panel is currently open, so their results reach
  `useNodeResultsStore` and `useNodeDataStore` even after the user navigates
  away from the node that started them; this depends on the backend's job
  endpoints described in [background-jobs](../background-jobs/high-level.md).
- Every job wait goes through `hooks/jobPollingController.ts`. Jobs the store
  tracks use `JobPollingController`; a job awaited inside one operation (an
  input-snapshot build or its cancellation, a dispersion estimate, an
  optimiser auto range) uses `waitForJob`. Each awaited wait takes the abort
  signal of the component or request that owns it, so an unmounted panel or a
  cancelled request stops polling, and each is bounded: by the controller's
  24-hour lifetime, or by a shorter deadline where the caller has one. A
  server-side job deadline ends the wait through the job's own terminal
  status. ESLint rejects `for (;;)`, `while (true)` and `setInterval` in
  browser source, so a new loop cannot poll outside the shared module.

## Failure model

- Request-input edits made while their identities resolve build on one
  another. The Quote Input editor shows the node's pending draft and each edit
  extends it; the newest draft is committed once its identities resolve,
  whatever order the replies arrive in, and an older draft's reply, success or
  failure, changes nothing because the newer draft carries its edits. A failed
  resolution of the newest draft is reported and returns the editor to the
  committed configuration without rolling back anything committed before it. A
  document or editing-capability change withdraws the draft and commits
  nothing, and Save waits for the newest draft to commit before it reads the
  graph.
- A failed optimiser solve is recorded as a failed attempt beside the node's
  earlier result, never over that result's identity: the retained numbers keep
  the job, config, source and graph version that produced them, so they read as
  stale against a changed config and are never labelled with the failed
  attempt's objective. The Solve pane shows the failure and publication stays
  refused until a solve succeeds.
- A job reply belongs to the job it was asked about. Polling and Cancel name
  the job id with every progress, completion and failure they hand the results
  store, and the store changes nothing when the node's or pivot's active job
  has another id; a Cancel reply also applies only while the document it was
  sent for is current. A late reply for an earlier pivot, training or solve
  therefore never retires a newer job or labels its result with the newer
  calculation's identity.
- A non-2xx HTTP response becomes an `ApiError` with `status`/`detail`;
  `loadPipeline` follows the same fail-loud rule as other endpoints and does
  not invent an empty graph for a 404.
- A request that exceeds its timeout becomes `ApiTimeoutError`, distinguished
  from a caller-cancelled `AbortError` so UI can show "timed out" instead of
  silently doing nothing.
- A write that records the project with git has no timeout: Commit, Save, and every other
  write of the project's files or branches. The server carries one through whether or not the
  browser still waits, and on a slow computer its git commands can pass any limit, so a
  timeout would report a failure for a change that then lands. The editor shows the action as
  under way until the server answers.
- A request that got no answer, or an answer that is not Haute's, says so in words, never
  in the browser's ("Failed to fetch") or the JSON parser's (`Unexpected token '<'`):
  "Haute's server could not be reached.", "Haute's server did not answer within 30
  seconds." or "Something between this page and Haute's server answered in its place
  (HTTP 502).", the status left out for a 2xx. `apiErrorMessage` gives these words
  wherever a failure is shown, a preview, an editor save ("Failed to save pipeline: ...")
  and the underwriter app's save among them; the original text goes to the console. A
  detail Haute sends is shown as it is. A preview that got no answer raised nothing of the
  node's, so it offers no "Ask the assistant to fix" (frontend-assistant-ui).
- A response that parses as JSON but doesn't match the expected shape throws
  a descriptive `Error` from the relevant `parse*` guard (e.g. "expected
  object, got string") — this is a contract violation between frontend and
  backend, not a user-facing condition, and is expected to surface during
  development/CI rather than in production traffic.
- A split-module response is subject to the same rule: the generic transport
  returns `unknown`, the feature parser validates required fields before
  returning, and a malformed payload throws an ordinary descriptive `Error`.
  HTTP failures remain `ApiError`; a type parameter alone is never treated as
  validation.
- Parsers whose purpose is to discriminate an optional payload return
  `null` only when their discriminator does not match (for example an
  unsupported execution-diagnostic schema version or a non-divergence Git
  response). Once the discriminator matches, malformed required fields
  throw; parse exceptions are never converted to `null`.
- `useNodeResultsStore.updateFrontierAfterSelect` throws if the backend's
  echoed `point_index` doesn't match what was requested — treated as a
  contract violation, never silently corrected.
- Cache-limit misconfiguration (`MAX_CACHED_*` set to a non-positive
  integer) throws immediately from `assertValidCacheLimit` rather than
  silently disabling eviction.
- `runDispersionEstimate`'s job wait rejects with
  a `JobFailedError` carrying the job's status and message on any non-`running`/non-`completed`
  terminal status (no HTTP request failed, so it is no `ApiError`), and with a plain `Error` if a `"completed"` status arrives
  without a result/value payload — a job that finishes without the data
  it promised is a contract violation, not treated as success. A caller
  `AbortSignal` fired mid-poll rejects with a `DOMException`
  (`"AbortError"`); `runDispersionEstimate` awaits `cancelDispersion` before
  rejecting so an abandoned poll cannot silently leave an orphaned job
  running server-side. A cancellation failure is visible rather than
  swallowed.
- `ErrorBoundary` is the last line of defence for render-time exceptions:
  it logs via `console.error` and shows a "Try again" fallback scoped to
  the boundary it wraps, so one panel's crash is visible and recoverable
  without reloading the whole app. The exception is a lazily loaded chunk
  that fails to load: retrying in that page cannot succeed, since the browser keeps the
  failure of the chunk and of what was preloaded for it for the page's life. The fallback
  asks the server for the chunk and tells the two causes apart: a page names the chunk
  files of the build it was served from and a rebuild replaces them, so a file the server
  answers 404 for says "Haute has been updated"; any other answer, or none, says "Haute's
  server did not answer", the part having been asked for while the server was away. A
  failure that names no file (Safari's) says neither, only that the part could not be
  loaded. The question is bounded by a deadline, and the Reload is offered while it is
  asked as well as after. A reload loses unsaved canvas changes and the app has
  no unload guard, so while the graph has unsaved changes the fallback asks for
  a save first (Ctrl+S) and its button reads "Reload without saving". Vite's `vite:preloadError` failures are recorded at
  start-up and surface through that same fallback.

## Pipeline editor document trust boundary

The initial pipeline endpoint returns `unknown` through the generic transport. A dedicated strict
parser validates the complete versioned editor-document shape, including exact nested keys,
finite positions and spans, recovery endpoint references, diagnostics, raw revision, and
server-derived capabilities. Only then does one adapter create React Flow presentation nodes.
Recovery wire objects are never passed to canonical graph request builders.

`useDocumentStatusStore` atomically owns the authoritative load state, capabilities, diagnostics,
raw revision, current readable source, source-selection trust, graph-synchronisation state, and any
current system load failure. The request-facing revision ref is updated before graph publication.
Save requests send that revision as `base_revision`. A `409` `stale_document_revision`
response keeps the local graph dirty, marks the document unsynchronised, and shows the sync
banner until the user reloads or discards local edits; the client never retries with an
overwrite.
Authored `degraded` and `source_only` responses are successful load states and do not emit the generic
load-failure toast; transport, permission, unreadable-file, and malformed-response failures retain an
explicit read-only failure surface and cannot leave a retained canvas looking current.

The same strict parser validates `pipeline_document_update` frames before any store mutation. Status
and capability state is applied before a graph snapshot and remains applied when a dirty-graph guard
rejects graph replacement. A `parse_error` is a sanitized system failure for the current editor
document: it marks the graph unsynchronised and activates the load-failure surface until the next
valid document update. Authored recovery states never arrive through that frame.
Degraded preview calls use the recovery-preview transport with source, revision, and target identity
only. A source-only state keeps no earlier renderable snapshot.

Minimal repair responses cross a separate strict parser boundary. Apply
validation requires the action-specific discriminator, the applied artifacts,
bounded artifact patches and a complete valid editor document. The browser never
accepts replacement bytes, source spans, migration instructions, or a recovery
graph as an apply payload; it sends only server identities, revision, and the
reset/recover action, the connection to remove, or the explicit removal
config-deletion choice.
