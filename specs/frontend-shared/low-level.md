# Frontend Shared Infrastructure — Low-Level Specification

## Module map

| File | Responsibility |
|---|---|
| `frontend/src/utils/answerAddresses.ts` | Reading the nodes an answer names (see "Request gateway" item 5): `keyText` (the one reading of a `RuntimeNodeKey` as text, to look it up in its answer), `placeAddress` (the canvas placement table, boundary cards included for a reader that passes them), `keysOnCanvas` (an answer's keys by the canvas node they describe) and `answerTargetKey` (the key an answer runs a frame target under: by address, or through its frame provenance). |
| `frontend/src/utils/requestGateway.ts` | The request gateway (see "Request gateway"): `documentRequestScope`, `RequestScopeError`, `preparePipelineRequest` and `prepareNodeRequest` (the whole pipeline, the document's identity and semantic generation, the target and the data source, captured once), `canvasTarget` and `canvasNodeAddress` (a canvas node as a frame target or address: the Input card at a port is the occurrence's input, the Output card at a port its output, and on the main pipeline a collapsed occurrence at an `out__` handle its output port), `frameTargetPayload` and `nodeAddressPayload` (the one conversion of a target to the wire's shape, `wireTarget` on a prepared request, and `node`, the address an operation on a node sends), a prepared request's `nodeAt` (a node an answer addresses, in the view it was prepared in), and `resultKey` and `prepareCanvasRequest` (a canvas node's request together with the key its results are kept under). `nodeExists(address)` says whether the node at an address is in the document as it stands, and `nodePart(address)` is that as a late answer's part ("Late answers"). |
| `frontend/src/utils/nodeAddress.ts` | `NodeAddress`, `FrameTarget`, `rootAddress`, `childAddress`, `nodeFrame`, `sameAddress`, and `addressKey`: a root node's id as it is, a child's key opening with a character no node id holds. |
| `frontend/src/api/responseValidation.ts` | `ApiResponseValidationError` distinguishes invalid API responses from retryable transport failures while preserving the parser error as its cause; `validateApiResponse` wraps a parser call in that contract. Every background job poller (train, optimiser, Explore, pivot) reports it as a terminal response error. |
| `frontend/src/utils/editorIdentities.ts` | Builds bounded identity requests, applies exact-order server responses, and attaches authoritative node/edge metadata without mutating the candidate graph. With an `EditorNamingContext` (the canonical document graph and `allocate`) the request carries the naming context; each node takes the server's `label` (and an occurrence its `alias`), and a response naming any `collision` throws `EditorNameCollisionError` before anything is applied. |
| `frontend/src/utils/namingContext.ts` | `namingContextGraph`: the editor identity request's naming context, the canonical root graph with its preserved blocks; inside a drilled submodel the live child graph (ports left out) replaces only its definition's nodes and edges, keeping the definition's preamble and preserved blocks. |
| `frontend/src/utils/nodeNameValidation.ts` | The client half of a rename shared by the Rename dialog and the node panel's header: `nodeNameIssue` (blank, over 200 characters, control characters, line breaks or backticks) and `validateNodeName`. |
| `frontend/src/vite-env.d.ts` | The build-time globals Vite defines, declared once for every module: `__APP_VERSION__`, the version the toolbars' brand shows. |
| `frontend/src/main.tsx` | Local-session bootstrap: establishes the browser-managed HttpOnly cookie before mounting `App` inside `StrictMode` + a root `ErrorBoundary`; renders an actionable reload state if the local backend is unavailable. Before anything loads lazily it calls `recordChunkLoadFailures`, so a chunk Vite fails to load surfaces through the error boundary that catches it, not a second UI. It also calls `suppressBrowserContextMenu`, so a right-click in the pipeline editor opens one of its menus or nothing, except in a text field or on a link. |
| `frontend/src/utils/suppressBrowserContextMenu.ts` | `keepsBrowserContextMenu`: true for a right-click the browser's own menu keeps, one in a text field, a text area or a code editor (`isTypingTarget` from `hooks/keyboardTargets.ts`) or on a link with an address (`a[href]`). `suppressBrowserContextMenu`: a bubble-phase `contextmenu` listener on the document that cancels every other right-click, portalled surfaces included, after the editor's own menu handlers and CodeMirror's, which read `defaultPrevented`, have run; it returns a function that removes it. Only the pipeline editor (`main.tsx`) installs it: the underwriter app (`app/entry.tsx`) and the trace's print window keep the browser's menu. |
| `frontend/src/utils/chunkLoadError.ts` | `isChunkLoadError`: true only for the `TypeError` a browser raises when a dynamic import cannot be fetched (Chromium's "Failed to fetch dynamically imported module", Firefox's "error loading dynamically imported module", Safari's "Importing a module script failed.") or for an error Vite's preload helper reported through `vite:preloadError`; every other error is false. `recordChunkLoadFailures` listens for that event and records its payload without cancelling it, so the import still rejects. `chunkLoadUrl` reads the failed chunk's address from the failure's message (Chromium's, Firefox's and Vite's name it; Safari's does not), and `chunkLoadVerdict` asks the server for it once it failed, through the client's `staticFileStatus` (`cache: "no-store"`, no session or retry, since it is a static file, not an API call), bounded by `CHUNK_PROBE_TIMEOUT_MS` (5 seconds): a 404 is `"gone"` (a rebuilt server no longer has the file), any other answer, none, or none in time `"unanswered"`, and a failure naming no file asks nothing and is `"unknown"`. |
| `frontend/src/api/transportErrors.ts` | The failures of a request that got no answer of Haute's, apart from the client so `apiErrorMessage` recognises them without importing it: `ApiTimeoutError` (its own timeout guard aborted it: "Haute's server did not answer within 30 seconds."), `ServerUnreachableError` (the fetch, or a body read, failed before any answer came: "Haute's server could not be reached.") and `ForeignAnswerError` (an answer that is not Haute's, with its `status`: "Something between this page and Haute's server answered in its place (HTTP 502)."; no status in the words for a 2xx), each keeping the browser's or the parser's own error on `cause` and writing it to the console with a `console.warn` once raised; `isNoHauteAnswer` is true for the three. `readJsonAnswer(url, response)` is the transport's one read of a JSON answer: a `SyntaxError` is a `ForeignAnswerError` with the answer's status, an abort stays the `AbortError` it is, and any other failure of the body is a `ServerUnreachableError`. `isGatewayAnswer(status, body)` is a 502, 503 or 504 whose body is not an object with a `detail`, Haute's every refusal carrying one. |
| `frontend/src/api/client.ts` | Typed `fetch()` wrapper, and the browser's only transport (fetch, XMLHttpRequest): same-origin cookie credentials, single-flight `bootstrapHauteSession`, retry/backoff for reads, timeout, abort handling, session-expiry event, and one function per backend endpoint. A write goes by its kind: `request`/`post` send every write once and, with `postRawStream`, throw, before sending, for a write given a `retry` policy or a JSON body naming an operation key (`operation`, `operation_id`); such a keyed write leaves only through `sendKeyed`, which takes only a live ticket from `sendHeld` (`api/keyedWrites.ts`). Exports `request`/`post` so split-chunk endpoint modules can reuse the same fetch machinery, and a raw-stream helper (cookie credentials + `ApiError` mapping, no JSON parse) for split modules with non-JSON transports — the assistant SSE stream (see [frontend-assistant-ui](../frontend-assistant-ui/low-level.md)). Modelling train/status/estimate methods dynamically import `types/trainGuards.ts` only after their response arrives so the large training contract stays out of the initial bundle. Likewise, a converted response module group's generated validator module is imported dynamically when its first response arrives and checked through `expectGeneratedContract`, so no generated response validator is in the initial bundle. `throwApiError` is exported for split endpoint modules' own transports. |
| `frontend/src/api/keyedWrites.ts` | Keyed writes: `KeyedHold`, `memoryHold`, `KeyedTicket`, `ticketIsLive`, `keyedWriteSettled` and `sendHeld`, the one call that sends a keyed write ("Keyed writes" below). Apart from `api/client.ts` so that a test replacing the client's endpoints keeps the hold's rules. |
| `frontend/src/api/clientUpload.ts` | The client's upload transport, `sendUpload`: a raw body sent through XMLHttpRequest for its upload progress and abort, once, as every write is sent; a module of its own so its code stays out of the initial bundle beside its only (lazy) consumer. |
| `frontend/src/api/projectFiles.ts` | The Files panel's endpoints, kept out of the initial bundle beside its only (lazy) consumer: `listProjectFiles`, `projectFileDownloadUrl`, `uploadProjectFile`, which sends one file through the client's `sendUpload` for its upload progress and abort, after `bootstrapHauteSession`, mapping a failure through `throwApiError`, once, as every write is sent; its abort does nothing once the last byte is sent, since the server publishes and captures a whole body, so the answer, its capture included, is still reported; and `deleteProjectFile`, sent once. |
| `frontend/src/api/syncConnection.ts` | The live-sync socket's connection id, as the server's `sync_connection` frame named it (`setSyncConnectionId`, set by the WebSocket client and cleared when its socket closes), which `handleSave` sends with each save (`syncConnectionId`) so the server leaves this tab out of its broadcast of the saved document; `null` while no socket is open. |
| `frontend/src/api/errors.ts` | Reads structured API error details: `apiErrorRawDetail` returns a detail that is an object, for the fields a refusal carries past its message (the quote a stale save names, the quote holding a reference), `apiErrorCode` returns its `error_code` so callers dispatch on the code rather than the HTTP status, `apiErrorStatus` a failed request's status and `apiErrorRefused` whether the server refused what was sent, a status below 500, so nothing of it was written, `isStaleRevision` whether a save was refused because what it was based on (the pipeline's or the form's document, or a quote) changed since it was read, its code structured or leading a flat detail, which the pipeline's, the form's and the app's saves all read, and `apiErrorMessage` returns the user-facing text (for a request that got no answer of Haute's, `isNoHauteAnswer`, that error's own words whatever the caller's fallback, never the browser's "Failed to fetch" or the parser's `Unexpected token '<'`; otherwise a structured detail's `message`, else the string detail via `executionErrorDetailMessage`, else a 422's list of refusals read as its first error's place and message through `validationMessage`, `form.pages.0.width: ...`, the `body` part of the place and pydantic's "Value error, " prefix left off, else a non-HTTP error's message, else the caller's fallback) so no surface renders `ApiError: HTTP <status>`. It is the one error-text helper: without a fallback, an HTTP error with no detail gives its own message and a non-error value its string form. The lint's `no-restricted-syntax` rule refuses every other way to the text, a thrown error's own `message` read in an `instanceof Error` test included, in every source file but this one: the page's own pipeline load among them shows the load route's words (a pipeline file deleted while the editor runs: its name and the remedy) on the failure view and in its toast, never "HTTP 404". |
| `frontend/src/api/dispersion.ts` | GLM dispersion-estimation endpoints (NB `theta` / Tweedie `var_power`): `estimateGlmDispersion`, `getDispersionStatus`, `cancelDispersion`, and `runDispersionEstimate` (starts + polls to completion, resolving with the estimated number). Split out of `client.ts` so its code — reachable only from the lazy-loaded modelling config panel — stays out of the initial JS bundle; built on `client.ts`'s exported `request`/`post`; its two responses are checked by the generated `modelling` group validators (`DispersionEstimateResponse`, `DispersionEstimateStatusResponse`) rather than routing through `types/guards.ts`. |
| `frontend/src/api/types.ts` | Request/response TypeScript interfaces mirrored from backend contracts, including nullable directory sizes and canonical evaluation/tuning reports and previews; its execution-strategy pilot aliases the generated declarations while normalising nullable reason fields for the stable UI shape. A converted response module group's types are re-exported from the generated declarations (under their existing UI names where those differ), never redeclared. It re-exports canonical node/trace types and owns the runtime `JOB_STATUS_VALUES`, `FAILED_JOB_STATUSES`, and `TERMINAL_JOB_STATUSES` shared by guards and pollers. `ExecutionMetrics` is the generated `ExecutionMetricsPayload` with the strategy diagnostic in its normalised shape. |
| `frontend/src/types/node.ts` | Canonical persisted `PIPELINE_NODE_TYPES` vocabulary and `NodeTypeValue`; `HauteNodeData`/`PipelineFlowNode`/`SubmodelNodeData` shapes, `ColumnInfo`, `BackendNodeStatus`/`NodeStatus`, and the `nodeData()`/`effectiveNodeType()` accessors used everywhere a React Flow `Node.data` needs typed access. |
| `frontend/src/types/trace.ts` | Trace playback shapes: `TraceStep` and `TraceResult` are the generated `TraceStepResponse` and `TraceResultResponse`, with the step's server-open `expression` and `calculation` given their UI shapes (`TraceExpression`, `TraceCalculation`, `TraceInputSource`) and its open `node_detail` read as the per-node-type `TraceNodeDetail` variants. |
| `frontend/src/types/banding.ts` | Banding-factor rule shapes shared between the banding node editor and its trace rendering. |
| `frontend/src/types/guards.ts` | Shared runtime parser primitives plus parsers (`parse*`) and type guards for eagerly used concrete JSON API response shapes; part of the JSON/DOM trust boundary. A converted response module group has no parser here; the Explore pivot responses keep only their UI rules (`explorePivotRunFromContract`, `explorePivotStatusFromContract`, `explorePivotMembersFromContract`): each member key narrowed to the value its kind carries, in its canonical string form, and every cell inside the declared matrix naming a declared value. A canonical graph (the save's submodel actions and a commit's pipeline) is read as the editor's React Flow graph by `pipelineGraphFromContract` (`withPipelineGraph` for a response carrying one), which adds that every node's React Flow type is a pipeline node type. The trace keeps `traceFromContract`, which checks each step's server-open `expression` and `calculation` against their UI shapes. The node-data status, the output write and the preview keep `nodeDataStatusFromContract`, `writeOutputFromContract` and `previewFromContract`, which check their execution metrics through the shared execution-metrics module (`executionMetricsFromContract`, given the module's lazily loaded validator). The optimiser status and auto-range status responses keep theirs (`optimiserStatusFromContract`, `frontierAutoRangeStatusFromContract`), a frontier arriving inside its solve's status: the generated validators own every frontier point's typed shape, and the one frontier guard (`frontierFromContract`) adds what JSON Schema cannot say: one point summary per point, every point of one mode, and every point's `thresholds`/`bounds`/`totals`/`lambdas` and every summary's `constraints`/`effective_bounds`/`lambdas` holding exactly the frontier's `constraint_names`. Execution metrics are checked through the shared execution-metrics module, as above. A malformed frontier fails the response parse, which the client reports as a read error, never a render crash. Execution-strategy parsing delegates matching-version structural assertions to its generated standalone validator, then applies explicit compatibility, relationship, ordering, and calibration semantics. Generic transport helpers, the caller-generic `readJson<T>`, and split-module local parsers are explicit exceptions. |
| `frontend/src/types/generatedContractValidation.ts` | Adapter for generated-validator errors: constructs stable instance paths (including missing required properties), formats contract failures, and locates matching keyword/path errors without coupling callers to Ajv internals. `expectGeneratedContract(contract, validate, value)` returns the payload typed by its generated validator or throws `<contract>: invalid contract at <path>: <keyword>`; `api/client.ts` uses it for every converted response. It holds no contract data, so importing it eagerly hoists nothing Explore-only. |
| `frontend/src/generated/api-contracts.schema.json`, `frontend/src/generated/api-contracts.generated.ts`, `frontend/src/generated/api-contracts.constants.generated.ts`, `frontend/src/generated/api-contracts.column-kinds.generated.ts`, `frontend/src/generated/api-contracts.execution-strategy-diagnostic.validators.mjs`, `frontend/src/generated/api-contracts.execution-strategy-diagnostic.validators.d.mts`, `frontend/src/generated/api-contracts.explore-charts.validators.mjs`, and `frontend/src/generated/api-contracts.explore-charts.validators.d.mts` | Committed contract source, static declarations, lazy Explore constants, the column-kind table `utils/polarsDtypes.ts` reads (its own module, eager), and split self-contained validators owned by [engineering-quality](../engineering-quality/low-level.md) and consumed by frontend trust boundaries. The execution validator co-exports its generated schema version and is eager; the Explore chart validator and option constants stay behind its lazy panel chunk. |
| `frontend/src/types/trainGuards.ts` | Dynamically imported runtime parsers for modelling train/status/estimate responses, outside the initial JavaScript graph. `parseTrainResponse` and `parseTrainStatusResponse` take the whole structure, including the evaluation and tuning reports and the fit evidence, from the generated `training` validators, and shape by hand only what the server model leaves open: the diagnostic row lists, loss history, GLM inference and regularisation, EBM terms and the feature-selection report. The evaluation and tuning invariants are checked once on the server, where their artifacts are produced, so the browser does not re-check them. `parseTrainEstimateResponse` takes the estimate's structure from the generated `TrainEstimateResponse` validator and applies only the cross-field rules by hand: the evaluation preview's strategy/validation consistency, and the unavailable reason's figures and blocking node (narrowed to a discriminated union). |
| `frontend/src/types/pipelineRepair.ts` | Repair request types and the apply parsers: the generated `PipelineRepairApplyResponse` (the `editor-document` group), the route's own repair kinds, each artifact and changed path once, and the nested document read by `editorDocumentFromContract`; no response or request type contains replacement source bytes or migration operations. |
| `frontend/src/stores/useNodeResultsStore.ts` | Zustand store: preview, solve, train and Explore pivot result and job caches (`startTrainJob` records the `trainingLineage` of the submitted training payload that the editor passes in; a fence-current completion remembers the job in the browser handles of `utils/trainedJobHandles` and a job's error or failure forgets it, while `failTrainStart`, a training request refused before any job existed, records its failure (`result: null` with its `error`) under the identity it was asked for and keeps the handle; `restoreTrainResult` puts back a completed training result restored after a reload, never replacing an existing result or running job; `markTrainResultExpired` records, in `expiredTrainJobs`, a node whose remembered completed result the server no longer holds, unless the node has a result or running job, and starting a training job, a completed or restored result, or clearing the node drops that record), authoritative training history plus bounded ETA samples (computed by `utils/trainEstimate.ts`), column cache, LRU eviction, and the atomic per-pivot start claim (one current claim per Explore node + pivot id holding the owning node id, the requested dataframe cache key, calculation identity, and a unique generation token; taking a claim before submission serialises concurrent consumers, an identical automatic target no-ops, every manual Retry and every newer automatic target atomically replaces the generation, only the current token may promote it to a job or release it — superseded outcomes are discarded — and clearing a node's results drops exactly the claims whose stored node id matches). |
| `frontend/src/stores/nodeResultsSelectors.ts` | The previews derived from the results store's records: `optimiserPreviewFor` (a solved result's preview) and `modellingPreviewFor` (a completed training result's under its node's label), memoised on the record in a `WeakMap`. |
| `frontend/src/utils/operationKey.ts` | `operationKey`, a new operation key (`save-` and a random UUID, or a time-and-random fallback where the browser has no `crypto.randomUUID`, at most 64 characters), which makes a save repeated after its answer was lost write once: the pipeline save's (`hooks/usePipelineAPI.ts`) and the underwriter app's quote writes (re-exported by `app/quoteValues.ts`). |
| `frontend/src/utils/optimiserSolveResults.ts` | The optimiser derivations the results store applies: `frontierFromSolveResult` (the frontier a completed solve carries, refusing one of another generation), `applyFrontierPointSummary`/`resultForFrontierPoint`, `assertSelectReplyForPoint`, `selectReplyIsCurrent`, `frontierPointSummaryFromSelect`, `effectiveConstraintBounds`, and the `/apply` identity (`optimiserApplyIdentityFor`, `optimiserApplyKey`, `sameApplyTarget`) and cache housekeeping. These cross-field checks stay hand-written beside the generated response validators. |
| `frontend/src/utils/configHash.ts` | `hashConfig`, a node config's identity: its `canonicalJson`. Remembered training handles keep it, so its output must not change. |
| `frontend/src/utils/trainEstimate.ts` | `nextTrainEstimate`, a training's remaining time from the rate between its last two progress samples (rounds, or fits while tuning). |
| `frontend/src/stores/useNodeDataStore.ts` | Zustand store of the data every consumer of one point shares, keyed by the point's opaque `slot_key`, with the producer's label as the point addresses it: the point's kind, the generation its producer's current signature has (id, column set, rows, bytes, retention, freshness), the running build — a node-data job with its progress and whether this tab started it (`startedHere`, as a profile job also records), or a delegated build with its message, its canceller, and the token that owns it — the profile of the data version it holds and why the last profile failed — attributed to the version that profile was computed for, so a generation published while it ran is still profiled — how the point is built or cleared, and a monotonic node-data epoch. It also records, per consumer node, the slot it was last told it reads together with the identity that answer was given for, so a read for another identity returns nothing; a consumer is keyed by its result key (`resultKey`), taken when its request was prepared, so inside a submodel each occurrence's child keeps its own and its readers find it. A consumer's own availability is derived from the entry and its column demand, never stored. |
| `frontend/src/hooks/useNodeDataCache.ts` | One consumer node's view of the data it reads: the point, its availability for that consumer's demand, and `run`, `refresh`, `cancel`, and `clear`. Its requests are the ones the request gateway prepares for the node (`prepareNodeRequest`: the whole pipeline and the node's runtime id, also inside an open submodel), from the document the store holds, so an edit is in the next request as soon as it is made. |
| `frontend/src/hooks/useNodeDataProfile.ts` | The shared `profile` analysis of the data one consumer reads: asked for once per slot and data version while the point is `current`, fenced against a document that has moved on, stored per slot so every pane showing that data gets it, with `cancel` for the running job, and `error` plus `refresh` so a failed attempt is retried rather than left as an empty pane. Each request names the version it asks about, which the job it starts carries. |
| `frontend/src/utils/operationToken.ts` | `nextOperationToken`: a process-unique token that tells one asynchronous operation apart from the operation that replaced it. |
| `frontend/src/panels/dataPointIdentity.ts` | `buildNodeDataCacheIdentity`: the identity that gates a consumer's `point` request — its upstream subgraph, each node's data-affecting configuration (for a Banding or Rating Step consumer itself, only its column demand), every edge with its handles in input order (`inputOrderedEdges`), the submodels, the preamble, and the Global Constants. |
| `frontend/src/utils/inputOrderedEdges.ts` | `inputOrderedEdges`: edges in the order every identity of a computed answer signs them, as the server's `input_ordered_edges` does: by the node each feeds, and within one node in the graph's order, the order the executor gives a node its inputs. The structural fingerprint, a data point's identity and a trained result's lineage order their edges through it, and a test fails for a key that sorts edges itself (`frontend/src/stores/__tests__/projectInputs.test.ts`). |
| `frontend/src/stores/useSettingsStore.ts` | Zustand store: row limit (its bounds `MIN_PREVIEW_ROWS`/`MAX_PREVIEW_ROWS`, as the chunk rows' are `MIN_CHUNK_ROWS`/`MAX_CHUNK_ROWS`, never looser than the server's, which `tests/test_backend_frontend_contracts.py` holds), the pipeline settings (loaded from `GET /api/pipeline-settings` and written key by key through `PATCH /api/pipeline-settings`), section open/closed state, the MLflow destinations inventory cache (fetched once with probing, re-fetched by `invalidateMlflow()`), data sources, file-listing cache. The pure destination helpers live in `frontend/src/utils/mlflowDestinations.ts`, and the shared per-node control is the destination selector component described under the MLflow destination surface below. |
| `frontend/src/stores/useToastStore.ts` | Zustand store: toast queue with dedup, capped at 10 entries. |
| `frontend/src/stores/useUIStore.ts` | Zustand store: modal/panel open flags (git/utility/constants/assistant, and `filesPlace`, the Files panel's place or `null`, mutually exclusive by construction — each setter clears the others, and `closeSidePanes` closes all five at once; while the utility panel holds an unsaved edit (`utilityUnsaved`) a change that would hide it is held in `utilityLeave` until the panel saves the edit, `completeUtilityLeave` applying it and `cancelUtilityLeave` dropping it, and `afterUtilitySaved` holds an action outside the store, such as a change of view, the same way), sync banner, node panel width, the modelling and optimiser results workspaces' docked heights (`modellingPreviewHeight`, `optimiserPreviewHeight`; session-only, 420px initially), per-node Explore/modelling selection memory (editor pane, preview pane, and the configured chart/pivot Configure-subview ids), hover highlight (the hovered node and the hovered frame row; reporting the row already held keeps the state unchanged), node search open flag, and the assistant's running-turn mirror, unseen-outcome flag and fix request, whose behaviour [frontend-assistant-ui](../frontend-assistant-ui/low-level.md) specifies. |
| `frontend/src/theme/colors.ts` | CSS-variable-backed colour token constants (`STRUCTURE_COLORS`, `STATUS_COLORS`, `MODEL_COLORS`, `CHART_COLORS`, `SYNTAX_COLORS`) plus the fixed `NODE_GROUP_COLORS`, `PIVOT_CHART_COLORS`, and `PIVOT_CONDITIONAL_FORMAT_COLORS` visualisation palettes, `NEUTRAL_SWATCHES` (white, light grey, dark grey and black, which the workbench's sheets' colours offer before the hues) and `COLOUR_WHEEL_GRADIENT` (a colour wheel's hues round a square, the face of a colour of one's own). |
| `frontend/src/components/MlflowDestinationSelector.tsx` | The per-node MLflow destination control mounted by the modelling Export pane, the optimiser config section and both MLflow-sourced read-node editors: a labelled radio group of the three destinations in fixed order, the selected option following the node's effective destination (the remote it names, else Local folder; there is no automatic choice and no "Use auto" control), a connection light and tooltip per remote from the inventory, greyed unconfigured remotes that open the settings modal instead of being selected, the resolved-destination line, and re-check and settings buttons. It only reads and reports the node value through `value`/`onChange`; its store mutations are limited to the inventory fetch and invalidation. |
| `frontend/src/utils/mlflowDestinations.ts` | Pure MLflow destination helpers shared by every node surface: the ordered destination keys and labels, `effectiveMlflowDestination` (`databricks` or `server` when stored, else `local`), `mlflowDestinationConfigValue` (the stored value for a choice: the remote's key, or `undefined` for Local folder so the key is removed), `mlflowDestinationEntry`, `mlflowLight` (green/amber/grey/pending; local has no light), `mlflowLogAvailability` (loading, package missing, or the node's own key unconfigured make logging unavailable; a failed probe does not), and `defaultExperimentName` (`/Shared/haute/<label>` for Databricks, else the label). No store imports, so panels and editors can derive state from an inventory snapshot. |
| `frontend/src/utils/formatBytes.ts` | The byte formatters: `formatBytes` (byte count → `B`/`KB`/`MB`/`GB` with one decimal, the unit chosen by the value as printed so rounding carries into the next one — 1,048,575 bytes reads `1.0 MB`, never `1024.0 KB`; a negative count keeps its sign and is scaled by its size) and `formatByteSize` (budget-sized values up to `TB`, whole numbers from ten, carrying the same way). |
| `frontend/src/utils/relativeTime.ts` | `relativeTime(when, now)`, the one relative-time rule, on a `Date` (each caller converts its ISO string or Unix seconds): "just now" below a minute, a time ahead of `now` included, then whole minutes, hours and days ago, floored ("5m ago", "3h ago", "2d ago"), below seven days, then the day and short month, with the year when it is not `now`'s; an invalid date reads as nothing. The git panel's rows, the comparison canvas's version breadcrumb, the assistant's chat list, the Files panel, Explore's snapshot card, an Import's title and the underwriter app's quote pages all read their times through it. |
| `frontend/src/utils/objectLiteral.ts` | `isObjectLiteral`: true only for a plain object literal (`{}` or a null-prototype object), the object shape a JSON config holds. |
| `frontend/src/utils/formatValue.ts` | Renders backend's non-finite-float sentinel (`{__haute_type__: "non_finite_float", ...}`) as `NaN`/`Infinity`/`-Infinity`, owns `formatDuration`, the one seconds formatter (`0.4 s`, `12 s`, `2m 05s`), and `formatNumber`, the compact number formatter (`12.3K`, `1.23M`, four decimals below a thousand), whose unit is chosen by the value as printed so rounding carries into the next one: 999,999 reads `1.00M`, never `1000.0K`, and 999,949 reads `999.9K`; and `formatFixed`. Numbers follow the browser's locale. |
| `frontend/src/utils/isoDate.ts` | The one check of each ISO 8601 calendar form the browser validates: `isDay` (a real YYYY-MM-DD day from year 1, without a `Date`, which reads years before 100 as the 1900s), `isTime` (HH:MM:SS with an optional fraction and offset) and `isDateTime` (the two joined by `T`); the sheets, global constants, pivot card filters and pivot response guards all use them. `dayText` is a day as the browser's language writes one, and `dayBefore` the day before one, whatever the browser's time zone; any other text is left as it is. |
| `frontend/src/utils/serial.ts` | `serial()`, a turn queue: each piece of work given to it runs once the one before has settled, failed or not, so each acts on the state as it is when its turn comes, its promise the work's own. The workbench's form store (its reads, syncs and saves) and the editor's project Save take turns through one each. |
| `frontend/src/utils/answers.ts` | The one way an answer from the server is written to state ("Late answers", below): `ask(belongsTo, { pending })` takes the parts the answer belongs to and gives an `Asked` (`current()`, `signal`, `answer(request, { ok, failed, stale })`, `release()`); `answer(belongsTo, request, handlers, { pending, inFlight })` asks, answers once and lets go; `requestKind()` a kind of request of which only the newest is current, with `newest(kind)` and `under(kind)` its parts and `bump()`; `watch(store, select, holds)` a piece of a store's state an answer was asked under. It reads no store: each store makes its own parts. The editor's, the panels', the Workbench's and the underwriter app's requests all go through it. |
| `frontend/src/hooks/useRequestKind.ts` | `useRequestKind()`, a `requestKind()` held for one mounted component and bumped when it unmounts, so the answers its requests are waiting for are dropped. |
| `frontend/src/hooks/useRepairOptions.ts` | `useRepairOptions(targets)`, which of Recover and Reset the server's dry run admits for each unavailable node an inspector shows, asked of the document's revision in one request, or in batches of `REPAIR_OPTIONS_BATCH` (the contract's bound) when more, any failed batch failing all: `offersFor(target)` is `checking` until answered, `available`, `unavailable` with the refusal, or `failed` with the question's error (nothing admitted), and `retry()` asks again. |
| `frontend/src/utils/color.ts` | Hex → `rgba(...)` string with alpha, for CSS-var-driven accent colours. |
| `frontend/src/utils/documentation.ts` | The published documentation's URLs, which the editor's server does not serve: `DOCUMENTATION_URL` (the site, for the toolbar's Help menu) and `NODE_REFERENCE_URL` (the node reference, for the unknown-node-type banner). |
| `frontend/src/utils/dtypeColors.ts` | A column type's badge colour by its kind (`columnKind`): `getDtypeColor` for a type as `str(dtype)` renders it and `getKindColor` for a kind (integers blue, floats and decimals green, text amber, booleans purple, dates rose, every other kind slate). |
| `frontend/src/utils/portableKey.ts` | Browser-owned persistence key; intentionally not Python-compatible or reversible. Executable identity comes only from server metadata. |
| `frontend/src/components/ErrorBoundary.tsx` | Class-component error boundary with a "Try again" fallback UI. A chunk-load failure (`isChunkLoadError`) no retry in the page can recover: the lazy import's rejection is cached, and the browser keeps the failure of the chunk's module and of each dependency Vite preloaded for it for the page's life, a re-import under another address included (measured in Chromium 147). Its fallback reads "This part of the page could not be loaded" and "Reload to load it." with a Reload while `chunkLoadVerdict` asks the server why (through the late-answer helper, a newer error's question or a reset putting it out of date), and stays so for an `"unknown"` verdict; then "Haute has been updated" for a file the rebuilt server no longer has ("This page was opened before the update and cannot load this part of it. Reload to use the new version.") or "Haute's server did not answer" for a server that did not ("This part of the page could not be loaded while the server was away. Reload to load it once the server answers."), each with a Reload; while `useGraphStore`'s `dirty` is set it asks for a save first and the button reads "Reload without saving". A verdict that arrives after the boundary unmounted or caught another error is dropped. |
| `frontend/src/components/ReloadNotice.tsx` | The chunk-load fallback's body for the error boundary: the reason it is given and a button that reloads the page, reading "Reload without saving" beside a save request while `useGraphStore`'s `dirty` is set, and the shared fallback button style. |
| `frontend/src/components/Toast.tsx` | `ToastMessage` type + `ToastContainer`, rendering `useToastStore`'s queue with per-type icon/colour and auto-dismiss, and a toast's action, such as Undo, as a button that runs it and dismisses the toast. |
| `frontend/src/components/ModalShell.tsx` | Shared dialog chrome: backdrop (closing on a click, unless its press began inside the panel or it is the second of a double click), Escape-close, full Tab focus trap, focus restore on unmount; the panel is centred, or top-aligned with `placement="top"` (the node-search palette). |
| `frontend/src/components/Tooltip.tsx` | Zero-delay hover and focus tooltip. The bubble renders into the document body with fixed positioning, so scrolling or overflow-clipped panels never cut it off; it is placed from the anchor's viewport rectangle, clamped inside the viewport horizontally, flipped between top and bottom when the preferred side would clip, closed on scroll or resize, wraps long unbroken text such as URLs, and describes the control that takes focus: a single element child receives the tooltip in its described-by reference (unless its accessible label already is the tooltip text), a function child receives the id to place on a nested control such as a native radio inside its label, and only text or fragment children leave the reference on the hover wrapper. |
| `frontend/src/components/ContextMenu.tsx` | Node right-click menu: rename/duplicate/create-instance/dissolve-submodel/delete, using `useMenuKeyboard` for arrow-key/Home/End roving focus and Escape dismissal. |
| `frontend/src/components/KeyboardShortcuts.tsx` | `?`-triggered modal listing keyboard shortcuts from `hooks/useKeyboardShortcuts.ts`'s `KEYBOARD_SHORTCUT_BINDINGS`, built on `ModalShell`. |
| `frontend/src/components/Toolbar.tsx` | App top chrome: 56px 2-tier stacked column layout with package-derived browser version, the Source/Pipeline column (`SourcePipelineControls`), undo/redo with visible text labels, integer-ms timing and memory breakdowns, Submodel/Instance selection actions (the Submodel button reads "Dissolve", with the `Ungroup` icon, when the caller passes the dissolve mode), Utility and Constants buttons (Constants, test id `toolbar-constants`, opens the Global Constants pane), zoom in/out, centre/layout, and the project's controls (`ProjectControls`: Pipeline files over Local files, the assistant toggle, the Help menu and Save + Commit under the branch indicator). Actions share the `.toolbar-btn` surface; selection actions carry `aria-disabled` rather than `disabled` so unavailable actions stay focusable with informative tooltips. Composes `BreakdownDropdown` and `ProjectControls`. `SourcePipelineControls` comes straight after the brand, as it does in the workbench's toolbar, and the canvas actions start with Undo/Redo and Zoom In/Zoom Out, as the workbench's do in a group spelled alike, so those three columns stand in the same places in either view. The preview row limit and streaming chunk size live in the pipeline settings pane, not in the toolbar. The brand column carries no status dots, and the toolbar shows no unsaved-changes indicator. The frame (`.toolbar`), the brand (`ToolbarBrand`) and the Undo/Redo and Zoom In/Zoom Out columns (`UndoRedo`, `ZoomInOut`) come from `frontend/src/haute-ui/ToolbarControls.tsx`, and the Centre/Layout, Submodel/Instance and Utility/Constants columns are its `ToolbarColumn`s, their buttons its `ToolbarButton`s but Submodel, which keeps a grid of its two stacked labels, the kit's centred action overriding a grid; which fixes their test ids, as it does the Save/Commit pair's the project's controls render; read-only editing reaches Undo and Redo as `canUndo`/`canRedo` false. |
| `frontend/src/components/ProjectControls.tsx` | The project's controls at a toolbar's right, the same in the pipeline editor's toolbar and the workbench's ([workbench](../workbench/low-level.md)): a Files column of Pipeline files over Local files (test ids `toolbar-pipeline-files` and `toolbar-local-files`), each pressed while the Files panel shows its place and opening or closing it through `useUIStore.setFilesPlace`; the Assistant toggle (a spinner while a turn runs, a dot for an outcome the analyst has not seen, as [frontend-assistant-ui](../frontend-assistant-ui/low-level.md) specifies; disabled by `editingDisabled` unless a turn runs), a Help menu (external Documentation link, Hotkeys opening the keyboard-shortcuts modal, and Report a bug linking to a new GitHub issue; `useMenuKeyboard` focuses the first item, moves with Arrow/Home/End, and closes on Escape while returning focus to Help), and `BranchIndicator` (git-ui) with `SaveCommit`: Commit only with `onCommit`, Save disabled by `saveDisabled` (`editingDisabled` when not given). |
| `frontend/src/panels/FilesPanel.tsx` | `FilesPanel`, the Files panel on `PanelShell` for one place (`ProjectFilePlace`), titled Pipeline files or Local files: a breadcrumb (the place's folder as the listing's `root` names it, `rating/files` or `files`, then each folder of the path) under the title, Upload (a hidden multi-file input) and Refresh; one folder's rows from `listProjectFiles`, folders first, each a 24px row with its icon, name, size and changed time (`relativeTime`), New, Changed or Ignored on a pipeline-place file, and Download (an `<a download>` on `projectFileDownloadUrl`) and Delete (writable folders) on hover or focus, shown only from the listing of the folder the breadcrumb names (`listing.path`): while another folder's listing loads the panel says so and offers no row, Delete or Upload, so nothing acts on a folder no longer open; a row per upload in flight with its progress and Cancel. A drop on the list or a folder row (Local files' root sends it to `files/data/`) is refused with one message where the listing is not `writable`, else checks its names against a listing of the folder it lands in (the one shown once it has answered, else a read of its own) and asks once, the page's question (`useQuestionStore`), before replacing, saying whether the version replaced stays in version history (a pipeline file with no marker) or can't be recovered, listing the files it would replace when more than one, and offering Skip these, which sends the rest alone, while some clash with nothing, as Delete's question says of the file it deletes (`confirmed`), each naming the folder, refuses a dropped folder, and uploads one file at a time; a pipeline-place write or delete goes through `reportSaveCapture`, a replace raises the node-data epoch, every write and delete is announced through `noteProjectInputsChanged`, so a price, a preview or an estimate made on the data before is stale, and every upload clears the path pickers' file-list cache. Failures are toasts carrying the server's message. |
| `frontend/src/hooks/useWindowFileDropGuard.ts` | `useWindowFileDropGuard`, installed by the application: a `dragover` or `drop` carrying files that no drop target handled is prevented, with the drop effect `none`, so the browser never opens the file in place of the editor. |
| `frontend/src/components/MlflowSettingsModal.tsx` | `ModalShell`-based MLflow destinations inventory editor: an MLflow server URL field, a Local folder field showing the resolved folder, a read-only Databricks block (selected profile, the dedicated MLflow host, or the missing configuration), one Test action per remote with its inline categorised result, and Save through `PUT /api/mlflow/settings` (`tracking_uri` and `folder` only) followed by `invalidateMlflow()`. Rendered by the toolbar while the UI store's MLflow-settings-open flag is set; opened from each node's MLflow gear or greyed light. |
| `frontend/src/components/SourcePipelineControls.tsx` | The Source selector over the Pipeline button, one column straight after the brand in the pipeline editor's toolbar and the workbench's ([workbench](../workbench/low-level.md)), returned as a fragment so the column stays a direct child of the toolbar, with the host's `wsStatus`, `editingDisabled` and `sourceSelectionTrusted`. The two share a two-row grid column with no text labels beside them, so the Pipeline button is exactly as wide as the selector above it whatever the active source is named; both are on the shared `.toolbar-btn` surface and type and spelled alike, the selector's chevron being one the kit's centred action would not take, so their texts line up. The source menu's Remove asks (`confirmed`) before removing a source whose values split constants hold and then removes those values. The Pipeline button reads "Pipeline" whatever the calculation mode, or "Offline" in the danger colour while live sync is `reconnecting` or `disconnected`, and opens `PipelineSettingsModal` from the component's own local state, unlike the MLflow modal's UI-store flag. |
| `frontend/src/components/PipelineSettingsModal.tsx` | `ModalShell`-based Pipeline settings pane: a Calculation radio group rendered via `ToggleButtonGroup` (Automatic / Manual, session-only UI-store state); a Preview section with the preview row limit (1 to 10,000, the preview route's own bounds, `MIN_PREVIEW_ROWS` and `MAX_PREVIEW_ROWS` in the settings store; anything else refused in words) and chunk rows; a Caching section with the caching switch and the cache size; a Memory section with the preview memory, the memory kept free and the In memory switch; a Time limits section with the pipeline, modelling and optimisation limits (numeric fields, each the shared `NumberField`); the settings file's path; then the Cached data inventory: every node of the open pipeline with its state, size, cached-at time, build duration and per-entry clear control, named by the label its answer's `node_addresses` gives it (a submodel child as "<label> in <occurrence label>", the occurrence's label read from the pipeline graph the request sent, whichever view is open); a group for cached data belonging to no node of it, named by the owner it recorded (with its occurrence's recorded label) beside its pipeline and source; and a footnote for unattributed bytes. The whole store's size (`CacheStoreSize`) sits beside the Cached data heading. No budget cards, limit variables or generation counts. Reads `POST /api/cache/nodes` on open, explicit Refresh and successful clear. Rendered by the toolbar from its own local open state and opened by the toolbar's Pipeline button. |
| `frontend/src/utils/quoteInputFile.ts` | The one frontend definition of the files a Quote Input reads, JSON and XML, the backend's being `haute._api_input_schema`: `QUOTE_INPUT_FILE_SUFFIXES` (`.json`, `.jsonl`, `.ndjson`, `.xml`), `QUOTE_INPUT_FILE_SUBLABEL` (the suffixes as the file picker names them) and `isQuoteInputFile` (a path with one of them, whatever its case; an empty path is none chosen yet). The Quote Input's file picker, the click preview (`hooks/useEdgeHandlers.ts`: a Quote Input with its file chosen and no tables is not previewed) and the snapshot source (`utils/inputSnapshotSource.ts`) all read it, so none keeps a list of its own. |
| `frontend/src/utils/inputSnapshotSource.ts`, `frontend/src/utils/importedTitle.ts` | The one derivation of whether a node reads a snapshot and the input-cache source naming it, and of the input whose source the preview frame's Refresh re-reads (`refreshRereadInput`); and an Import's "last imported" wording, its time by `relativeTime`. |
| `frontend/src/hooks/previewProgressPoller.ts` | A preview request's id and the poller of its step progress; see [frontend-graph-canvas](../frontend-graph-canvas/low-level.md). |
| `frontend/src/stores/useInputImportStore.ts` | Imports in flight by the node that started them, and `startInputImport`, which runs one: its node's work and Stop, every outcome raising the node-data epoch, and a re-preview only for a completed, unstopped import whose node still reads the same source; a completed import is announced through `noteProjectInputsChanged`. `retireInputImport` retires a deleted node's import. |
| `frontend/src/stores/projectInputs.ts` | `noteProjectInputsChanged`, the one way the browser is told that a file a run reads changed outside the document (a utility module saved, created or deleted, a data or params file written or removed through Files, a Data Input's source imported again): it moves the data epoch (`useDataEpochStore`), which a Workbench price and every panel's derived-request key (`useDerivedRequestKey`) read, advances the graph's structural version (`noteStructureOutsideGraph`), which every node preview reads, and raises the node-data epoch (`useNodeDataStore.bumpEpoch`), which the Explore panes and the editors' whole-data answers read. No other module moves the data epoch (`frontend/src/stores/__tests__/projectInputs.test.ts`). |
| `frontend/src/stores/forgetDeletedNodes.ts` | `forgetDeletedNodes(keys)`, the one clean-up after a node is deleted, by the keyboard or from its menu: its results and caches (`clearNode`), a Data Output's last write (`useOutputWriteStore.forget`) and a running import (`retireInputImport`), for every key `resultKeysOf` took before the deletion; see "Result identity (normative)" below. |
| `frontend/src/components/InputImportButton.tsx` | The preview frame's Import action for a snapshot-backed Data Input; see [frontend-preview-explore](../frontend-preview-explore/low-level.md). |
| `frontend/src/stores/useNodeWorkStore.ts` | Work a consumer of a node started for it (a shared data-point build, an Import), keyed by the registering consumer: `useNodeWorkRunning(nodeId)` drives the frame's Stop, and `registerNodeStop`/`stopNodeWork(nodeId)` stop it. Only work this tab started is registered; a build joined from elsewhere is not. |
| `frontend/src/components/CacheStoreSize.tsx` | The snapshot store's whole size beside Pipeline settings' Cached data heading, read from `GET /api/cache/usage` with each inventory read. |
| `frontend/src/components/PreviewOutOfDateBadge.tsx` | "Out of date" marker in the data-preview header, shown only under manual calculation when the displayed stored preview's structural version or node-data epoch is behind the current one; isolated so its store subscriptions re-render only the badge. |
| `frontend/src/components/BreakdownDropdown.tsx` | Sorted, accessible timing/memory breakdown disclosure used by the shared toolbar. |
| `frontend/src/panels/GlobalConstantsPanel.tsx` | The Global Constants right panel: `PanelShell` with a table of the graph store's constant drafts, a row per constant (name via `CommittedTextField`, type, split switch, a value spanning the source columns or a cell per source, the readers' count named on hover, delete) and a column per pipeline source, the validation reasons listed under it, plus the empty state, the split/join, rename and delete questions (`confirmed`; the rename resolving false, so the row puts the name back, when it is answered no), the unknown-source warning line and the read-only load error, which hides Add. It writes through `useGraphStore.setGlobalConstants`, one undo step per edit: a value cell holds what is typed in the shared draft, marked as it is typed, and commits once, on leaving the cell or Enter; rows are keyed by `useRowKeys`, so an Undo gives every row a new identity. `App.tsx` renders it lazily while `constantsOpen` is set; the preamble editor is the Utility pane's fixed Imports entry. |
| `frontend/src/utils/globalConstants.ts` | Pure global-constant helpers: the draft and stored shapes, `constantDrafts` (stored to drafts), `constantIssues` and `saveRefusal` (validation, with a split constant's empty value missing rather than invalid), `constantsPayload` (the valid drafts in the backend's shape), and the source-removal rules (`constantsWithSourceValue`, `withoutSource`). The initial bundle loads it, so the pane's own helpers live in `globalConstantsEditing.ts`. |
| `frontend/src/utils/globalConstantsEditing.ts` | The Constants pane's and step editor's global-constant helpers, loaded with them: the type-change, split and join rules, `freeConstantName`/`newConstantDraft`, `unknownSourceKeys`, and `codeConstantReads`/`nodeConstantReads`/`constantReaders`, the backend's reads rule over node code, free-code steps and Constant operands. |
| `frontend/src/components/BackgroundJobPolling.tsx` | Zero-render mount point (`memo`) that only invokes `useBackgroundJobs()`. |
| `frontend/src/components/NodeSearch.tsx` | Ctrl+K command palette on a top-aligned `ModalShell` (which owns Escape, backdrop close and the focus trap): dynamically imported by `App.tsx` only while open, filters/windows the current React Flow node list, supports arrow-key navigation, and hands the chosen node to `App.tsx`, which selects it and asks `useActiveNodeReveal` to centre it at zoom 0.8 within the canvas area the inspector leaves (see [frontend-graph-canvas](../frontend-graph-canvas/high-level.md), Active node visibility). |
| `frontend/src/components/BreadcrumbBar.tsx` | Pipeline → submodel navigation trail; renders nothing at stack depth ≤ 1. |
| `frontend/src/hooks/useClickOutside.ts` | Attaches/detaches a `pointerdown` listener on the document, in the capture phase, that fires `onClose` when a press lands outside `ref`, only while `active`: heard as the press begins, so a press whose own handler then cancels the mouse events after it, as a workbench sheet component's does, still closes it. |
| `frontend/src/hooks/useMenuKeyboard.ts` | `useMenuKeyboard`, the shared menu keyboard hook used by the context menu, connection-drop menu, Help menu and underwriter app menu: focuses the first `[role="menuitem"]` that can be pressed on open, moves focus across the items, one that is off but says why (`aria-disabled`) among them and one plainly `disabled` not, with `ArrowDown`/`ArrowUp`/`Home`/`End` pressed inside the menu while maintaining roving `tabindex` (a control focused outside keeps those keys), and closes on `Escape` from anywhere with `preventDefault()`; a key whose default something else already prevented is left alone. |
| `frontend/src/hooks/useListReorder.ts` | `useListReorder(move)`, the drag-reorder hook a list's rows share: per row, a `RowDrag` of `onStart`, `onOver`, `onDrop`, `onEnd`, `target` (another row is held over it) and `dragging`; a row dropped on another calls `move(from, to)`. The step editor's cards, the workbench's field order and its sheets' tabs use it. |
| `frontend/src/hooks/useRefocusAfterMove.ts` | `useRefocusAfterMove`, the focus put back on an item a keyboard move (Alt+arrows) redrew in another place of its list, as moving an element in the page drops its focus, or on one drawn anew in place of a field that had it: a `RefocusAfterMove` of `register(key)` (the item's ref, one kept for each key), `moved(key)` (noted before the move, so the item takes the focus once the list is drawn again) and `element(key)` (the item's element while it is drawn). With it, `altArrowMove(event, axis, index, count)`: where the item goes on Alt+Up and Alt+Down (`vertical`) or Alt+Left and Alt+Right (`horizontal`), the place before or after it, or null for another key and past either end, the key's default prevented whenever it is the move's. The workbench's sheet tabs, section bars, Order rows and schema columns use both. |
| `frontend/src/hooks/useCollapsedSet.ts` | `useCollapsedSet`, the items of a list shown collapsed, by id, each toggled open or shut (`toggle`): a view setting, neither saved nor undone, all open to start. The schema editor's tables and a component's Fields use it. |
| `frontend/src/stores/useQuestionStore.ts` | `useQuestionStore`, the one question the page asks at a time, in a dialog of the page's own, never the browser's `confirm`: `ask(question, of)` (a `QuestionAsked`: `title`, `text`, `confirm`, the yes's name, `danger` for what deletes or discards, `other`, a second way on such as Skip these, `list`, names listed under the text, and `reason`, required when present unless `optional` is true), resolving to an `Answer` (`choice` `confirm` or `other`, and the `reason`) or null for no, a question asked while another is open answering that one no, as the pipeline's document adopted anew does (`executionGeneration`: what it was asked of may be gone, or another thing under its id), and the workbench's form read anew (its store's `reads`), and as `of` does, the part (`utils/answers.ts`) saying what the question is asked of, once it no longer holds; `answer`; and `confirmed(question)`, true for yes alone. Every destructive action in the editor, the Workbench and the underwriter app asks through it. |
| `frontend/src/components/QuestionDialog.tsx` | `QuestionDialog`, the question the page is asking, drawn once in the editor (`App.tsx`) and once in the underwriter app, on `ModalShell` (test id `question`): its title and text (`ModalFormHeader`), what it lists (`question-list`), each entry wrapping, the reason it asks for, focused after the shell has noted where the focus was, and Cancel (`question-cancel`), its other way on (`question-other`) and its yes (`question-confirm`), in the danger colour for what deletes, else the structure action's; Escape, a press outside it and Cancel answer no, and confirmation waits for a nonblank reason only when required. An optional reason is labelled (optional) and still takes focus. |
| `frontend/src/hooks/useDebouncedCallback.ts` | The one debounce for a scheduled call: `schedule(args, delayMs?)` runs the latest callback with the latest arguments once the delay passes without another schedule (a per-call delay overrides the hook's), `flush()` runs a waiting call now and returns its result, `cancel()` drops it, and `pending()` reads its arguments. On unmount a waiting call is dropped, or run when the owner asks for `onUnmount: "flush"`. The code editor's change commit and the canvas preview fetch use it; a delayed request inside an effect, whose cleanup clears the timer and aborts the request, stays in that effect. |
| `frontend/src/hooks/useDragResize.ts` | Bottom-panel drag-to-resize: DOM-direct mutation while dragging, commits to React state on mouseup. |
| `frontend/src/hooks/useJobPolling.ts` | Thin React adapter that keeps one `JobPollingController` configured, reconciles the current job record after commit, and disposes it on unmount. |
| `frontend/src/hooks/jobPollingController.ts` | The single state authority for generic background polling: active poller identities, timers, abort controllers, interval ramp, progress throttling, replacement, terminal completion/error, and disposal. Also exports `waitForJob`, the only way to await one job's terminal status inside an operation, and its `JobWaitTimeoutError`. |
| `frontend/src/hooks/useBackgroundJobs.ts` | Wires `useJobPolling` to the optimiser solve, training, Explore pivot, node-data build and data-profile status endpoints and the `useNodeResultsStore` and `useNodeDataStore` actions; mounted once in `App.tsx`. |
| `frontend/src/hooks/useMlflowBrowser.ts` | Lazy-loads MLflow experiments/runs/models/versions for dropdown UIs from one destination (`destination` option: the node's stored value, `""` = the local folder, passed to every discovery request); shared by `ModelScoreEditor`, `OptimiserApplyEditor` (node-editors), and the modelling Export pane's experiment suggestions. |
| `frontend/src/hooks/useSchemaFetch.ts` | Fetch-schema-on-mount-and-on-path-change pattern used by `frontend/src/panels/editors/ApiInputEditor.tsx` and `frontend/src/panels/editors/DataInputEditor.tsx` (node-editors). Each read is keyed by its path and reader settings and only the latest request's reply lands; the schema, error and loading state it gives are the current path's and settings' only (none for a cleared path), and `fetchForPath` retries the current read. |
| `frontend/src/hooks/useParamsFiles.ts` | `useParamsFiles(file, onHeaderProblem)`, the pipeline's params folder as Banding's Import from params (node-editors) and the Workbench's Allowed values ([workbench](../workbench/low-level.md)) read it: its CSV files, whatever the case of the extension, listed through `listProjectFiles("pipeline", "params")` as the caller mounts (`files`, null until listed), why the listing failed (`unlisted`, through `apiErrorMessage`, "The params files could not be listed." when the error says nothing) and `retry`, which clears it and lists the folder again; and the header of `file` ("" for none) through `fetchParamFile`, read while it is not held and then kept per file while the caller is mounted (`header`), with `keepHeader` for a header a read of a column's values brought back. A header read that fails hands its message to `onHeaderProblem` only while `file` is still the one it was read for and its header is still unread. |
| `frontend/src/hooks/useStaleConfigEstimate.ts` | Generic "estimate endpoint keyed by config hash + source + structural version, refetch when any of the three changes" pattern, built on `hashConfig`. Takes a required `context: {source, structuralVersion}` argument alongside the cached result. A refused estimate keeps the server's message and its `error_code` (`errorCode`), so a caller tells failures apart without reading their words. |
| `frontend/src/index.css` | Global Tailwind import and dark-theme CSS-variable contract: root sizing/type, scrollbar defaults, React Flow interaction overrides, canonical semantic surface/status/chart/git-node tokens consumed directly by the theme module and components, and typography role tokens (`--font-data`) that alias Tailwind theme tokens rather than redeclaring them (no Tailwind theme token may be redeclared in the file's plain blocks — they are unlayered and would shadow `@layer theme`; a deliberate override belongs in an `@theme` block, which the gate exempts automatically; and components conventionally reference the role token rather than the raw Tailwind name — adoption and emission both pinned by `frontend/src/__tests__/cssColorTokenization.test.ts`). Imports `haute-ui/toolbar.css`, `haute-ui/palette.css`, `haute-ui/side-panel.css` and `haute-ui/dropdowns.css` for the toolbar's, the palette's, the right-hand panels' and native dropdowns' styles, including the `.toolbar-btn` surface, and owns the `.toolbar-number-input` spinner suppression. |
| `frontend/src/haute-ui/index.ts` | Entry of `haute-ui`, the chrome kit the pipeline editor and the workbench's view are built from: exports the toolbar components, the palette shell and the side panel. The stylesheets are imported by `index.css`. |
| `frontend/src/haute-ui/ToolbarControls.tsx` | The toolbar's controls. `ToolbarBrand` (the lowercase product name as a heading over its version, test id `toolbar-brand`), `ToolbarColumn` (two controls stacked as the toolbar's two rows), `ToolbarButton` (a labelled `.toolbar-btn` with an optional 13px icon; `compact` narrows its side padding; other props pass through), `UndoRedo` (Undo over Redo, disabled unless `canUndo`/`canRedo`; test ids `toolbar-undo-redo`, `toolbar-undo`, `toolbar-redo`), `ZoomInOut` (Zoom In over Zoom Out, compact; `toolbar-zoom-in`, `toolbar-zoom-out`) and `SaveCommit` (filled, equal-width Save and Commit, `toolbar-save` and `toolbar-save-commit`; Commit renders only when `onCommit` is given, for a host with nothing to commit to; `disabled` disables both). |
| `frontend/src/haute-ui/toolbar.css` | The toolbar's styles, plain CSS so they apply in any consumer, a shadow root included: the frame (`.toolbar`: chrome background and border, 44px minimum height), the brand (`.toolbar-brand`, 165px wide so what follows it starts over the node palette's edge), `.toolbar-column`, the `.toolbar-btn` surface (resting/hover/pressed fills, engaged `aria-pressed` toggle, and a flat unavailable state that keeps its label readable), the labelled-button shape (`.toolbar-action`, `.toolbar-action-compact`) and the filled Save and Commit buttons (`.toolbar-save-commit`, `.toolbar-fill`), which brighten on hover and fade while disabled. Colours come only from `index.css`'s tokens. |
| `frontend/src/haute-ui/PaletteShell.tsx` | The left palette's shell. `PaletteColumn` (the 180px column on the chrome, scrolling its items), `PaletteHeader` (the uppercase title and, given `onCollapse`, the minimiser, titled "Collapse palette") and `PaletteRevealStrip` (the 40px strip a collapsed palette leaves, whose button, labelled "Show node palette" unless given a `label`, calls `onReveal`), `PaletteItems` (the list under the header) and `PaletteItem` (an icon on a tint of the item's `color`, then its name; `disabled` fades it and sets `aria-disabled`; other props, such as `draggable` or a click handler, pass through). |
| `frontend/src/haute-ui/palette.css` | The palette shell's styles, plain CSS like `toolbar.css`: the column (`.palette`), its header, title and minimiser (`.palette-header`, `.palette-title`, `.palette-collapse`) and the reveal strip (`.palette-reveal`), which rest on the chrome and brighten to `--chrome-hover`, and the items (`.palette-items`, `.palette-item`, which brightens to `--chrome-hover` unless `.palette-item-disabled`, and on keyboard focus too, ringed in `--accent-soft`, `.palette-item-icon`, `.palette-item-label`). Colours come only from `index.css`'s tokens. |
| `frontend/src/haute-ui/sidePanelWidth.ts` | `halfWindowWidth`, the `maxWidth` the workbench's panes and the app's History panel take: half the window, never under the panel's least width. |
| `frontend/src/haute-ui/SidePanel.tsx` | A side panel's frame, on the right of the editor or, with `side` `left`, on the left. `SidePanel` slides in from its side, takes its `width` from the host and resizes from a drag on its inner edge, a right-hand panel's left edge and a left-hand one's right edge (test id `panel-resize-handle`, its rest colour an inline `--chrome-border`), clamped to `minWidth` and the `maxWidth()` read as the drag moves; it writes the width straight to its element while dragging and calls `onWidthChange` once, when the drag ends, one routine ending it however it ends: a release, a release outside the window (a move with no button down), the window losing the focus, or the panel going, which also gives the page back its cursor and text selection. Given a `title` it also takes `onClose`, and draws `SidePanelHeader`: an optional icon, the title and subtitle, optional actions, and `SidePanelClose`, the Close button every side panel closes by, a white X on solid danger red, which the node panel's and the trace panel's own headers end with too (their test id or label passed through). |
| `frontend/src/haute-ui/side-panel.css` | The side panel's styles, plain CSS like `toolbar.css`: the panel (`.side-panel`) and its slide-in, from the left for `.side-panel.left`, the drag handle (`.panel-drag-handle`, 4px, which turns `--accent` on hover and while `.dragging`, `!important` over its inline rest colour), the body column (`.side-panel-body`) and the header (`.side-panel-header`, `.side-panel-heading`, `.side-panel-title`, `.side-panel-close`: `--danger-solid` under a `--text-on-accent` X, `--danger-hover` on hover and focus). Colours come only from `index.css`'s tokens. |
| `frontend/src/haute-ui/dropdowns.css` | Native dropdowns in the editor's colours: every `select` on `--bg-input` in `--text-primary`, and its `option` list, which the browser otherwise draws white, on `--bg-elevated`. Unlayered, so it wins over utility classes. Colours come only from `index.css`'s tokens. |
| `frontend/src/utils/chartHelpers.ts` | The axis and scale helpers every SVG chart uses: `formatChartNumber` (one value: three significant digits, compact from ten thousand, exponential below 0.0001), `formatChartTicks` (one linear axis's labels formatted together: it starts from the precision `formatChartNumber` gives the largest tick and adds decimals until neighbouring labels differ, but never past the 15 significant digits a double holds (ticks that still read alike there differ only by float noise, and `Intl` refuses more than 21); a standard-notation axis shows the same decimals on every label, dropping only trailing zeros every tick shares, while compact and exponential labels share the rounding; a lone tick is formatted as one value, and ticks that are not distinct and evenly spaced, such as a log axis's decades, throw; every linear axis labels its ticks through it: the modelling value grid, the Lorenz, actual-versus-predicted, histogram and frontier x-axes, the EBM shape axis and the optimiser data preview's value axes), `chartDomain` (an 8% padded domain that gives constant series a finite scale; a series whose spread is at most 1e-9 of its magnitude, rounding noise such as a flat frontier's objective, is padded like a constant one), `chartTickSpan` (the range an axis's ticks cover: the values' own range, or for a flat series its padded domain, so ticks spread instead of stacking on one pixel), `chartTicks` (inclusive evenly spaced ticks; a degenerate range yields one tick), `chartLabelIndices` (label thinning that keeps both ends) and `chartAxisLabel` (truncation to the plot width). |
| `frontend/src/utils/formatTrace.ts` | Cross-surface trace-value/expression/calculation/schema-summary presentation formatting: numbers in the browser's locale (a non-zero value that would round to zero is shown whole), shows a string value as it is, unquoted, represents non-finite numbers explicitly, shows a formula's operators through `displayOperators`, which reads them as tokens outside quoted text, and (`formatCalculation`) substitutes values for escaped column names, longest names first to avoid partial replacement. |
| `frontend/src/utils/mlflowOptimiser.ts` | Pure MLflow run/model metadata classifier: the canonical `params.mode` value selects ratebook versus online; absent or invalid values yield the empty mode. |
| `frontend/src/utils/mlflowModelMetadata.ts` | Pure MLflow model metadata helpers for Model Score: `resolveLoadedVersion` (the loaded version a stored choice resolves to; `latest` is the newest) and `recordedModelTask` (a run's recorded `task` param when it is `regression` or `classification`, else `null`). |
| `frontend/src/components/NodeTypeIcon.tsx` | Shared node-type icon wrapper: looks up canonical metadata and deliberately renders the Polars icon for an absent or unknown type, so compact lists never crash on incomplete historical data. |
| `frontend/src/components/ToggleButtonGroup.tsx` | Generic controlled segmented single-choice group with radio semantics, roving `tabIndex`, Arrow/Home/End selection and focus movement over enabled options, per-option `disabled` with a `disabledReason` tooltip, optional accessible name, and token-derived active styling. |
| `frontend/src/components/form/ColourSwatches.tsx`, `frontend/src/components/form/ColourButton.tsx` | A colour chosen as an Explore chart's is: Automatic (null), one of the swatches (`PIVOT_CHART_COLORS.defaultSeries` unless the caller gives its own `swatches`), or a colour of the caller's own from a native picker (`CustomColourInput`), unseen over a square of `COLOUR_WHEEL_GRADIENT` that opens it, the square outlined while the value is one no swatch holds, its draft held by the shared draft and committed once on blur in capitals rather than per drag tick, and, given `onPreview`, each step of the pick handed up as it is made through the draft's `preview`, so the picker stays mounted and open and a change from outside the pick (an Undo, a sync frame) lets the draft go, and a swatch or Automatic chosen while the picker still holds the focus, as a press on a button leaves it in some browsers, drops the draft rather than committing it after the choice; each control is labelled for `name` ("Automatic colour for …", "Colour #RRGGBB for …", "Custom colour for …"). `ColourButton`, the colour control Explore's series colour and the workbench's colours are made of, is one button (`aria-haspopup` `dialog`, `aria-expanded`, named "Colour for …", described by the colour, Automatic or its `#RRGGBB`) showing a swatch of the colour or "Auto", that opens `ColourSwatches` under it in a box (`role` `dialog`, named for `name`) drawn fixed over the page, so a scrolling panel never clips it, and kept inside the window, placed as the column selector's compact menu is; the box takes the focus as it opens, on the chosen swatch or Automatic; a swatch or Automatic committed closes it, the focus back on the button; a press outside it and its button, the focus leaving both for another control, Escape on either (its propagation stopped, so a box or panel it is in stays open, and on the button only while the box is open) or a scroll that moves the button closes it, the focused control blurred first, so a colour of its own being picked is committed (or handed up to `onCommit` through the draft) before the picker goes; Escape gives the focus back to the button. |
| `frontend/src/components/form/useCommittedDraft.ts` | The one draft every panel and node field holds a value being edited in: `useCommittedDraft(value, onCommit, { owner, equals })` returns what to show (the stored value, or the draft once typed), whether a draft is open, `edit`, `preview`, `commit` and `discard`. `preview(next)` is a step its owner shows in the store (a colour being picked): the stored value it brings back moves the draft's basis as a commit that stays does, and the draft commits on leaving even as the value the store now holds, so the owner can end what the previews began. A draft lets go the moment the stored value it was typed over moves (by `equals`, `Object.is` by default: an Undo, a Redo, a sync frame, any outside change) or its `owner` (the row or item it belongs to) changes; `commit` calls `onCommit` once, skips a value equal to the stored one, and keeps the draft when the owner refuses it (`{ ok: false }`). While open, a draft is in the module's registry: `commitOpenDrafts()` commits every open draft as leaving its field would (the save barrier's first step, `useGraphCommitController.settleEdits`, and what follows any `blur()` made to commit a field, which does nothing in Chromium while a date box's own calendar button has the focus), and `isDraftOpen()` says from outside React whether any field is being typed in, `useDraftOpen()` the same in a component, `subscribeOpenDrafts` tells a listener whenever a draft opens or closes, and `draftPart()` is that as a late answer's part ("Late answers"). `openEdit(commit)` registers an edit held outside React state, a code editor's (`panels/editors/CodeMirrorEditor.tsx`) typing not yet flushed, until the returned function closes it: a save commits it, and `isDraftOpen` sees it. The code editor holds the stored value's rule: a `defaultValue` other than the text it last sent or received replaces its text and drops its typing not yet flushed, and the echo of its own flush changes nothing; its four owners (the Polars code box, a free-code step, the Imports and a utility file) store exactly the text they are sent. A commit that names the stored value it brings back (`{ ok: true, stays }`) keeps the draft, for a draft that holds more than the store can (a list row not yet complete, a catalog chosen before its table); `commit(next)` commits a value a list builds in an event. |
| `frontend/src/components/form/CommittedTextField.tsx` | The shared typed fields, built on `useCommittedDraft`, their `ref` given to the input: `CommittedTextField` (commits on blur and Enter) and `CommittedTextArea` (on blur) hold their own draft; `DraftTextField` and `DraftTextArea` show a draft their caller holds, for a value whose draft must outlive the field or that the caller validates (the Params pane's JSON, a grid cell keyed by its row). A caller's `onKeyDown` runs first, and Enter commits unless it prevented the default. `ValidatedTextField` is the validated single-line variant the node editors share (API Input and Output schema fields, constant names, the pivot name, Scenario steps and range bounds, chart stack groups and axis bounds), with an optional `inputMode` for a number typed as text: an invalid candidate is refused with its error beside the field and the draft kept, an invalid committed value shows its error too, a commit its owner refuses (`{ ok: false }`) keeps the draft, an owner's `commitError` shows while the value itself is valid, a non-blocking `warning` shows only when there is no error, and an `ariaLabel` names the input where no `<label>` does. |
| `frontend/src/components/form/ConfigCheckbox.tsx` | Labelled controlled checkbox using a caller id or React `useId`, disabled semantics, and shared accent/text tokens; with `labelHidden` its label names the box without showing, for a box whose row already says what it is. |
| `frontend/src/components/form/EditorLabel.tsx` | Consistent micro-label primitive; can be a correctly associated `<label>` or non-form span/div for display-only content. |
| `frontend/src/components/form/IconSelect.tsx` | A choice shown as an icon: the chosen option's icon over an invisible native select of the options, so a click (or Alt+Down) opens the choice and the select keeps its keyboard and screen-reader behaviour; its size, shape and colours are the caller's. The step editor's kind marker and the workbench's column-type marker are made of it. |
| `frontend/src/components/form/SearchField.tsx` | `SearchField`, a search box: a magnifier, the text (its `label` as the input's accessible name and placeholder) and, while it holds any, a Clear button; Escape in it empties it too, its default prevented and its propagation stopped so nothing else, an enclosing dialog included, hears it. |
| `frontend/src/components/form/SavedValueOption.tsx` | Keeps a saved config value visible in a `<select>` whose options lack it: before the column list arrives (no options yet) the value shows as itself, and once options are known a value they lack is labelled missing (`missingLabel`, default "(not in input)"). |
| `frontend/src/components/form/index.ts` | Public barrel for the committed text field/area, checkbox, colour button, editor-label, saved-value-option, icon-select and search-field primitives, and the side panels' shared controls (`INPUT_STYLE`, `FIELD_CLASS`, `COMPACT_FIELD_CLASS`, `LabelledRow`, `SelectRow`, `QuietAction`) and the shared number field (`NumberField`, `numberShown`, `useNumberDraft`); editor callers import the shared contract rather than deep paths. |
| `frontend/src/components/form/NumberField.tsx` | The shared number field (high-level, "Typed numbers"): `NumberField`, a text field on the shared draft that shows the stored number, reads the typed text on blur or Enter by `readNumberDraft` under its rule (`integer`, `min`, `max`, `exclusiveMin`, `exclusiveMax`, `required`, `unit`), commits the number or null for a blank optional field, and says why it refuses anything else beneath it (`problemTestId`, `problemClassName`, inside `containerClassName` when given), marking a stored number its rule refuses without any typing; the draft and its refusal are `useNumberDraft`'s. |
| `frontend/src/components/form/useNumberDraft.ts` | `useNumberDraft`, a number box's shared draft and refusal, the field's and a grid cell's that draws its own input (`panels/editors/shared/NumberCell.tsx`), a stored number its rule refuses marked without any typing; `numberShown`, a stored number as the box shows it. |
| `frontend/src/utils/typedNumbers.ts` | The one grammar for a typed number (high-level, "Typed numbers"), the browser's half: `TYPED_SPACES` and `trimTyped`; `readTypedNumber` and `readTypedWhole`, the numeric field's reading (a whole number exactly, as a `bigint`); and `DECIMAL_COMMA`, the refusal of a decimal comma. Held with `src/haute/_typed_numbers.py` to `__tests__/fixtures/typedText.json`; the startup code that reads typed text (the sheets, Global Constants) loads it alone. |
| `frontend/src/utils/constantValues.ts` | A Constant's reading of the grammar: `constantValue` and `ConstantHeld` (the value's column type and value, or null for a refusal) and `numberText`, a float's canonical text; held to the same case file as the server's `constant_value`. |
| `frontend/src/utils/numberRule.ts` | A number field's rule: `NumberRule`, `readNumberDraft` (the number a draft reads as by the grammar, null for a blank optional field, or why it is refused), `numberRuleWords` and `NumberRead`. |
| `frontend/src/components/form/fieldStyle.ts` | The look the panels' fields share: `INPUT_STYLE` (the input's colours, which `panels/editors/_shared.tsx` re-exports), `FIELD_CLASS` (a small field in a side panel), `COMPACT_FIELD_CLASS` (the same in the schema editor's dense rows). |
| `frontend/src/components/form/LabelledRow.tsx` | `LabelledRow`, a side panel's row of a label in a fixed column beside its control, so the controls line up, or with no label that column left blank, as for tick boxes under labelled rows; and `SelectRow`, a labelled select of named choices, any marked `disabled` shown and not chosen, its label its name unless given a `name` of its own. |
| `frontend/src/components/form/QuietAction.tsx` | `QuietAction`, the quiet "+ Add" text action under a list (`.quiet-action`: accent text, underlined on hover), a plus before it unless another icon is given, its other props passed to the button. |
| `frontend/src/utils/scopedSaveGuards.ts` | Pure node-scoped-save guards: one-node-at-a-time edit fencing, and the message a response is discarded with when the document it was computed against (its file and revision) is no longer on screen; the save's answer belongs to that document (`useScopedNodeSave`, through `utils/answers.ts`). |
| `frontend/src/hooks/useScopedNodeSave.ts` | App-lifetime scoped-save coordination: per-document edited-node tracking (a node is marked edited only once its update is accepted, so a refused update locks no other node), edit refusal while a save is in flight or another node is dirty, the response fence, and adoption hand-off. A save first settles the open edits through the barrier the pipeline's save uses (`settleEdits`: every open draft committed, every node update still resolving landed or failed), so it sends the node as the panel shows it; a failed settle saves nothing and says why. |
| `frontend/src/stores/useRecoverySummaryStore.ts` | Transient per-session recovery summary (field outcomes, completeness, previous config, diffs) keyed by recovery id. |

## Key types and data structures

- **`ApiError`** (`api/client.ts`): `status: number`, `detail?: string`,
  `body?: unknown` (parsed JSON error body), `rawDetail?: unknown`
  (`body.detail` or the whole body, pre-stringify — consumed by
  `executionDiagnostics` in node-editors to read structured failure fields
  without re-parsing `detail`).
- **`ApiTimeoutError`** (`api/transportErrors.ts`, re-exported by the client):
  `timeoutMs: number`, `url: string`; thrown only
  when the *timeout guard's own* `AbortController` fired (tracked via an
  internal `abortSource` flag in `attemptFetch`), never for a
  caller-supplied signal.
- **`ServerUnreachableError`** and **`ForeignAnswerError`** (`api/transportErrors.ts`,
  re-exported by the client): `url: string`, the second with `status: number`, the
  original failure on `cause`. Neither is an `ApiError`, so a keyed write is not settled
  by one (`keyedWriteSettled`) and stays held.
- **`RetryPolicy`** / **`ApiClientOptions`**: `{ maxRetries?, baseDelayMs? }`
  and `{ signal?, timeout?, retry? }`. `DEFAULT_RETRY_POLICY` is
  `{ maxRetries: 3, baseDelayMs: 100 }`; `resolveRetryPolicy` throws if a
  caller passes a non-integer/negative `maxRetries` or a non-positive
  `baseDelayMs`. A policy is a read's: a write given one throws.
- **Keyed writes** (`api/keyedWrites.ts`). `KeyedHold<W>` is where one kind of keyed write
  is held while its fate is unknown: `held()`, `hold(write | null)`, `key(write)`,
  the operation key it is sent under, and `content(write)`, what that key is bound to
  (`contentWithout` gives a body's content without its key field). The editor's save holds in memory
  (`memoryHold`); the underwriter app holds its save in the draft it keeps in browser
  storage and a creation's key in session storage, so a reload repeats them.
  `sendHeld(hold, write, send)` refuses (throws) a write under another key than the
  held one's, or other content under its key, so the held write is sent first, exactly; holds `write`; calls `send(write,
  ticket)`, whose endpoint function sends the body through `sendKeyed(url, body,
  ticket, options)`, which refuses a ticket that is not that call's own; and lets the
  write go once `keyedWriteSettled` says its answer settles it, unless the hold has since taken a
  newer write, which a late answer never lets go of: an answer, an
  `ApiError` below 500, or a 503 whose code says it was refused before anything was
  written (`REFUSED_UNWRITTEN`: quote_store_mismatch, quote_store_environment), on the write's first send:
  answering a held write sent again (`answeredResends`), the server's refusal of a store that does not fit,
  made before it reads what the key wrote, says nothing of the earlier send, so it stays held. No
  answer, a timeout, any other answer of 500 or more, or one that does not parse keeps
  it held. A caller whose content changes asks for a new key
  (`operationKey`); the same content is sent again under the held key.
- **`HauteNodeData`** (`types/node.ts`): the typed view of a pipeline
  node's `Record<string, unknown>` data — `label`, `nodeType`, `config`,
  transient `_columns`/`_availableColumns`/`_schemaWarnings`/`_columnsSource`/
  `_status` fields set by `usePipelineAPI` (graph-canvas) and `useTracing`
  ([frontend-trace-ui](../frontend-trace-ui/low-level.md)), and
  `_diffStatus` used only by the read-only git comparison view.
  `_columnsSource` tags which active data source the `_columns`/
  `_availableColumns`/`_schemaWarnings` stash was captured under — a
  graph-canvas concern (see
  [frontend-graph-canvas](../frontend-graph-canvas/low-level.md)) but the
  field itself lives on this shared type. `nodeData()` is the single cast
  boundary — callers should never write `node.data as HauteNodeData`
  directly.
- **`CachedPreview` / `CachedSolveResult` / `CachedTrainResult` /
  `CachedExploreResult`** (`stores/useNodeResultsStore.ts`): one struct per
  result category, each carrying enough to redraw its panel plus a
  `configHash`/`source`/`structuralVersion` staleness key.
  Every active solve/train/Explore/Pivot job also carries a captured
  `DocumentExecutionFence` (source identity, raw revision, load status, and
  execute capability). `useBackgroundJobs` drops all active jobs when that
  live fence changes, while every progress/completion/failure store action
  independently rejects a late response whose captured fence is no longer
  current or whose renderable graph is no longer synchronised.
  `CachedSolveResult` additionally carries both `result` (current,
  possibly a frontier point's server summary applied) and `originalResult`
  (the as-solved baseline), so switching frontier points never loses the original.
  A pivot calculation that fails before a job exists is recorded by
  `failExplorePivotStart` under the identity it was asked for, with `jobId: null`, retiring
  any job held for that pivot; `failExplorePivotJob` records a started job's failure the same
  way under its job id.
  A failed attempt is recorded in `failedAttempt` (`FailedSolveAttempt`: its job
  id, config hash, source, structural version, error and terminal status), never
  over a stored result's identity. A node with an earlier result keeps that result
  with its own job id, config hash, source, structural version, constraints, label,
  terminal status, frontier and selection beside the failed attempt, so staleness,
  the preview's objective label and the publish target are judged from the
  result's identity; the next completed solve clears `failedAttempt`. The Solve
  pane reports the failed attempt (its error and terminal status, and no result),
  and publication is refused while one is recorded. A failed solve with no
  earlier result is cached with `result` and `originalResult` `null`, the
  attempt's identity and its `failedAttempt`; no result is fabricated for it (no
  zero objective or baseline), `getOptimiserPreview` returns `null` for it, and
  the point-selection actions ignore it. Every result is stored from the active
  job that produced it, with that job's `source` and `structuralVersion`; a
  completion with no matching active job stores nothing.
  A `CachedTrainResult` holds the server's training result, or, for a job
  that failed, `result: null` and the failure's `error`, as the solve cache
  models a failure: no response is fabricated to record one, and readers ask
  `hasTrainResult` whether a usable result is there.
- **`CachedExplorePivotResult` / `ActiveExplorePivotJob`** (`stores/useNodeResultsStore.ts`): records keyed by
  `${exploreNodeId}:${pivotId}`. A cached matrix stores its backend calculation identity and
  dataframe-cache key; an active job stores the same composite ownership plus job id/source.
  Completion replaces only that pivot's result, failure stays local, and disabling a card does
  not delete either record. `useBackgroundJobs` polls every active pivot job through the guarded
  pivot status parser and applies the standard completed/failed terminal split.
- **`AddSourceResult`** (`stores/useSettingsStore.ts`): `addSource`'s
  return type — `{ok: true, key: string}` on success, or
  `{ok: false, reason: "empty"}` / `{ok: false, reason: "duplicate", key}`
  on rejection, allowing callers to surface why the add failed.
- **`DispersionParam`** (`"theta" | "var_power"`), **`DispersionEstimateStart`**
  (`{status: "started", job_id}`), **`DispersionEstimateStatus`**
  (`{status: JobStatus, progress, message, elapsed_seconds, param, value,
  llf, n_fits, error, terminal_reason}`) (`api/types.ts`): the GLM
  dispersion-estimation job shapes consumed by `api/dispersion.ts`.
- **`JOB_STATUS_VALUES` / `JobStatus` / `FAILED_JOB_STATUSES` /
  `TERMINAL_JOB_STATUSES`** (`api/types.ts`) — the single runtime/type
  vocabulary for all job parsers and polling failure/terminal checks.
- **`NodeResultsState`**: the store's full shape — four result records, three with the job
  record that fills them (`previews`, `solveResults` + `solveJobs`, `trainResults` +
  `trainJobs`, `pivotResults` + `pivotJobs`), `optimiserApplyCache` (the `/apply`
  responses, least recently used first), `pivotStartClaims`,
  `expiredTrainJobs` (node → the remembered training job the server no longer holds),
  a `columnCache` keyed `"nodeId"` or `"nodeId:source"`, and a `pinnedPreviewNodeId`
  that is exempted from LRU eviction in the three caches trimmed by
  `trimCacheByRecency` (`previews`, `solveResults`, `trainResults`) and whose pivot
  entries are likewise exempted by `trimExplorePivotCache`. It holds no Explore report:
  the Explore preview reads the shared data point and its profile from `useNodeDataStore`.
  Occurrence output previews use their `PreviewData.cacheKey` as the record key;
  the data's `nodeId` still names the visible occurrence. Pinning protects that
  occurrence's most recently touched output, and `clearNode` removes all of its
  output previews and their recency records.
- **`SettingsState.mlflow`**: `{status: "pending"|"ready"|"error",
  installed, importable, destinations, detail}` — populated from
  `GET /api/mlflow/destinations?probe=true`
  (`parseMlflowDestinationsResponse`), fetched once on the first render of
  any MLflow section under a 15-second deadline, at which the request is
  aborted rather than left running — the backend may spend its
  full 5-second probe budget per remote, so a remote that exhausts its
  budget arrives as an amber entry rather than tripping a whole-inventory
  error. `status` is `"ready"` when the inventory arrived,
  whatever the probes said; it is `"error"` when the package is missing or
  unimportable or the request failed, with the reason in `detail`.
  `destinations` mirrors the three wire entries (`key`, `configured`,
  secret-free `destination`, `config_source`, `detail`, `probed`, `ok`,
  `category`). `useMlflowDestinations()` (exported alongside the store)
  maps `"pending"` to `"loading"` for display purposes only; the store
  itself never uses the word "loading". `invalidateMlflow()` resets
  `status` to `"pending"` and triggers a re-fetch with probing — the
  settings modal calls it after a successful `PUT /api/mlflow/settings`,
  and the selector's re-check action calls it directly, so a configuration
  change or a recovered connection is reflected without a page reload. Node
  config, not this store, holds each node's choice (`mlflow_destination`,
  absent = the local folder); the store only says what the environment offers.
- **`ToastMessage`** (`components/Toast.tsx`): `{id, type: "success"|
  "error"|"info"|"warning", text, action?, sticky?}`, `action` a `{label, run}` button beside the
  text, given as `addToast`'s third argument, and `sticky` (`addToast`'s fourth, `{sticky:
  true}`) keeping a toast of any type until it is dismissed, as an error toast is. `id` is a monotonically increasing
  string counter, not a UUID.
- **`GraphPayload`** (`api/types.ts`): `{nodes, edges, submodels?,
  preamble?}` — the minimal canonical shape every pipeline-mutating endpoint
  accepts. Before transport, the browser recursively removes React Flow UI
  fields and all underscore-prefixed editor metadata from root and embedded
  graphs without mutating the live graph. It is distinct from the richer
  `PipelineGraph` (adds pipeline metadata) that `loadPipeline`/
  `getCommitPipeline` return.

## Control flow

**Request lifecycle (`api/client.ts`)**: `request()` resolves the retry
policy, then loops `attempt = 0..maxRetries`. Each attempt calls
`attemptFetch`, which owns a fresh `AbortController` per attempt — a
`setTimeout` aborts it on timeout (no timer at all when the caller passes
`timeout: null`), and an external caller signal (if any)
is bridged to the same controller with its listener removed in a `finally`
so listeners don't accumulate across retries. On failure, `shouldRetry`
gates continuation: not a read (GET, HEAD, OPTIONS) → no; `AbortError` → no (user
cancelled, propagate immediately); `ServerUnreachableError`, or a `ForeignAnswerError` or `ApiError` of 5xx → yes,
provided attempts remain, in which case `backoffSleep` waits
`backoffDelayMs(attempt)` (equal-jitter exponential: `[base·2ⁿ/2,
base·2ⁿ]`) before the next attempt, itself abortable by the external
signal. A non-timeout `AbortError` from `backoffSleep`/`attemptFetch`
propagates as-is.

Requests the server bounds by the pipeline time limit set no browser
deadline (`timeout: null`): `previewNode`, `previewRecoveryNode`,
`previewInputs`, `traceCell`, `writeOutput`, `outputAssembleDryRun` and
`estimateOptimiserSolve`. The server answers each with 504 when the limit
passes, so a browser timer shorter than the limit would abandon work the
server is still doing and one longer would never fire; Stop and supersession
still abort them through their signals. `fetchStoreCatalogue` sets none either:
the server bounds a read of an environment's database, the analyst's browser
sign-in included (specs/workbench, Database catalogue persistence).

A write that records the project with git has no browser deadline either, and no call says so
for itself: `requestWith` gives a request its default from `defaultTimeout(method, url)`, 30
seconds, or `null` for a write (not GET, HEAD or OPTIONS) whose path is one of
`RECORDED_WITH_GIT`. Those are every `/api/git/` write, the pipeline's Save, its node saves and
its repairs (which wait their turn behind a Save), the utility files, the Files panel's, the
workbench form's and test quotes', and the assistant's undo. Such a request runs dozens of git
commands on the server, which neither stops when the browser gives up nor has a limit of its
own for a local one. A caller's own `timeout` still wins, and reads keep the 30 seconds.

`inferJsonCacheSchema` is an endpoint-specific timeout exception: ordinary
Infer Tables calls omit `sample_size` and use a 30-minute timeout, matching the
cache-build budget, because schema discovery is complete by default and can
legitimately exceed the shared 30-second interactive timeout on multi-GB
inputs. Supplying `sample_size` remains an explicit caller choice; the client
never inserts one silently.

**Local session bootstrap (`main.tsx` + `api/client.ts`)**:
`bootstrapHauteSession()` deduplicates concurrent calls, POSTs
`/api/session/bootstrap` with `credentials:"same-origin"` and `cache:"no-store"`,
and never reads a response token. The request has a 15-second deadline
(`SESSION_BOOTSTRAP_TIMEOUT_MS`): a server that accepts the connection but never
answers is aborted and rejects with `ApiTimeoutError`, so the page reaches the
failure diagnostic instead of staying blank. The browser stores the HttpOnly cookie and
ordinary API/raw-stream requests explicitly use same-origin credentials.
`main.tsx` mounts `App` only after success; failure renders a local-server
diagnostic with Reload. A forced bootstrap refresh is used by WebSocket
reconnection after a backend restart. If that forced refresh arrives while a
normal bootstrap is active, it queues a second request behind the in-flight
one; concurrent forced callers join that queued forced request.

**Response parsing**: concrete JSON endpoint functions pipe
`request<unknown>()` results through the matching runtime parser before
returning. `loadPipeline` follows the same fail-loud HTTP and payload rules as
the rest; a 404 is an `ApiError`, not an invented empty graph. The exported
generic `request`/`post` helpers, `postRawStream`, and caller-generic
`readJson<T>` cannot assert an endpoint-specific shape and are documented
exceptions. Split modules such as `api/dispersion.ts` keep their parsing local to
preserve the lazy bundle boundary (dispersion's through its generated validators).
`api/assistant.ts` likewise requests status/session JSON as `unknown`, validates
every history row locally, and parses every required field of each SSE variant
before invoking its callback. These feature parsers tolerate unrelated additive
fields but reject missing or mistyped required fields with ordinary `Error`
values; only the shared transport manufactures `ApiError`.

**Awaited job waits** (`waitForJob`): a job that one operation starts and
awaits, with no store entry, is waited for by `waitForJob` in
`hooks/jobPollingController.ts`. It polls at once and then at the caller's
fixed interval, calls `onStatus` with each non-terminal status, and resolves
with the first terminal one. A poll error rejects the wait at once, because
the transport already retries transient failures. The caller's `AbortSignal`
rejects the wait with an `AbortError` and aborts the request in flight; the
deadline (the controller's 24-hour lifetime unless the caller passes a
shorter `timeoutMs`) rejects it with `JobWaitTimeoutError`. The wait never
cancels the job; a caller that owns the job decides that. The callers are:

- `runDispersionEstimate`: starts the job, waits at the configured interval
  (500ms by default) with the caller's signal, and resolves with the value or
  rejects the single outer promise: with a `JobFailedError` (the job's status
  and message) for a job that ended in any terminal status but completed, as
  the failure model says. An abort after job creation awaits
  `cancelDispersion(jobId)` before the outer promise rejects; cancellation
  failure remains visible. `GLMTargetConfig` owns one controller per estimate
  and aborts it on unmount, so a closed panel cancels its estimate and never
  applies the value; a cancellation that fails after the panel closed is
  reported as an error toast, because the estimate may still be running.
- `ensureInputSnapshots` waits for each build with the ensure pass's signal;
  `cancelInputSnapshotBuild` waits at most 48 seconds for the cancelled build
  to stop, then raises `CancellationFailedError`.
- `useOptimiserAutoRange` waits with the active run's signal and retires the
  run from `onStatus` once it is no longer current.

**Result-cache write path** (`useNodeResultsStore`): each `complete*Job`
action first validates the active job's `DocumentExecutionFence`; a stale
response removes only the obsolete in-flight entry and writes no result.
A current response (1) removes the corresponding entry from the `*Jobs` in-flight map,
(2) builds the next cached record, (3) calls `trimCacheByRecency` to bound
the record count (recency tracked in a module-level `Map`, not store state,
so touching a cache entry for read purposes doesn't trigger a re-render),
and (4) writes the new record. The store holds state and actions only: the
previews derived from a record come from `stores/nodeResultsSelectors.ts`
(`optimiserPreviewFor`, `modellingPreviewFor`), memoised on the record they
read in a `WeakMap` (records are replaced, never mutated, so a render reading
the same record gets the same preview object and an evicted record's preview
goes with it), and the optimiser derivations — a frontier point's result from
its summary, the frontier a completed solve carries with its generation check,
the select reply's point check, and the `/apply` identity, key and cache
housekeeping — come from `utils/optimiserSolveResults.ts`.
`getOptimiserPreview`/`getModellingPreview` are safe to call during render:
they read a record and its memoised preview and never call `set()`.

**Frontier point selection** (`selectFrontierPoint`,
`updateFrontierAfterSelect`): selecting a point applies the server's summary
for it (`frontier.point_summaries[i]`, derived by the optimiser's
`frontier_point_summary`) to `originalResult` — no network call, and nothing
is derived from the frontier row; a `null` summary field clears that field.
A completed solve with frontier points selects point 0.
`updateFrontierAfterSelect(nodeId, jobId, pointIndex, response)` is the
network-driven counterpart used after an explicit backend
`/optimiser/frontier/select` (ratebook materialisation); it validates the
echoed `point_index` matches the request, drops the response unless its job is the node's installed one, stores the response
as that point's summary (so later re-selecting that point doesn't need
another round trip), and — critically — if the user has since selected a
*different* point while the request was in flight, it keeps the stored
summary but does not regress the displayed `result`/`selectedPointIndex` to
the stale response's point (the "stale-response guard").
`recordFrontierPointSummary(nodeId, jobId, pointIndex, response)` (Export's
factor-table load) applies the same job fence, stores the
point's summary and never changes the selection.

**Optimiser apply cache** (`optimiserApplyCache`, `recordOptimiserApply`,
`touchOptimiserApply`, `optimiserApplyIdentityFor`, `optimiserApplyKey`): the
`/apply` per-quote responses, at most `MAX_CACHED_OPTIMISER_APPLY` (16)
entries in least-recently-used order, each keyed by the full request identity
`(jobId, target: "solved" | pointIndex, canonical query)`
and owned by one node. `optimiserApplyIdentityFor(cached, query)` derives a
node's current identity from its cached solve (`jobId`,
`selectedPointIndex`).
`recordOptimiserApply` stores a response only when that identity is still the
node's current one and returns whether it did; otherwise the response is late
and dropped. `completeSolveJob` keeps only the node's entries for the
installed `jobId` (so a new job refetches), and `failSolveJob`, clearing the node's results and solve-cache
eviction drop all the node's entries. `touchOptimiserApply` marks a hit most
recently used. See the
[optimiser UI spec](../frontend-modelling-optimiser-ui/low-level.md#edge-cases-and-invariants).

**Constraint bounds** (`effectiveConstraintBounds`, `utils/optimiserSolveResults.ts`): the one selector the
optimiser Summary and frontier detail card read a result's constraint bounds
from. It returns the displayed result's backend `effective_bounds` (the
selected point's, else the solve's) and throws when an entry is missing,
malformed or does not match the result's constraints; it never falls back to
the node's configured constraints.

**Background job polling** (`JobPollingController` + `useJobPolling` +
`useBackgroundJobs`): `useBackgroundJobs` mounts five `useJobPolling`
instances — optimiser solve, training and Explore pivot, each driven by
`useNodeResultsStore`'s `solveJobs`, `trainJobs` and `pivotJobs`, and the node-data build
and data profile, driven by `useNodeDataStore`'s `jobs` and `profileJobs` (keyed by slot).
There is no Explore report job to poll. The hook owns one controller instance, updates its callbacks, and
reconciles the committed job record into it. The controller is the single
authority for the running-poller map: a job not yet present gets a
`setTimeout`-driven loop starting
at `BASE_INTERVAL_MS` (500ms). After each non-terminal response or retryable
poll error, the next interval doubles (`500ms → 1s → 2s → 4s → 5s`) and then
holds at `MAX_INTERVAL_MS` (5s) for the rest of that job. A poller whose
config supplies `progressKey` opts into progress-aware backoff instead: the key
is the signature of the progress a status shows, and a response whose key
differs from the previous response's (the first response always does) caps
the next interval at `PROGRESS_INTERVAL_MS` (1s), dropping it to the base
interval when it had backed off beyond that; an unchanged key and a retryable
error back off as above. Only the training poller opts in, keyed on the
status, phase, message, progress fraction, iteration, trial, fold and
completed fits (not `elapsed_seconds`, which moves on every poll), so a
training that is advancing refreshes about once a second and a quiet one
backs off to 5s. Each request is
capped by `POLL_TIMEOUT_MS` (30s) and the poller by
`MAX_LIFETIME_MS` (24h) total. `CONSECUTIVE_FAILURES_FOR_TOAST` consecutive
poll errors trigger a toast (poll errors are tolerated silently up to that
point — the network hiccup case is expected). A 404/410 from the poll
endpoint (`TERMINAL_MISSING_JOB_STATUSES`, checked via
`getMissingJobPollErrorMessage`) is treated as "job is gone, stop polling"
rather than a retryable transient error. An `ApiResponseValidationError`
from any of the four status parsers is likewise terminal
(`getJobPollErrorMessage`): the same payload would fail identically on every
poll, so the job ends with the validation message instead of holding stale
progress behind the retry loop. Reconciliation aborts and retires a
poller when its node disappears or the same node is replaced by a different
job id; completions from retired identities cannot publish progress or
terminal state. Controller disposal performs the same retirement for every
job and leaves no timer or request alive after unmount. The controller hands
every callback the id of the job it polled (`onProgress(key, jobId, status)`,
`onComplete(key, jobId, status)`, `onFail(key, jobId, message, status?)`):
its own job record is the one the last render committed, so the id, not the
key, says which job a reply is for. A terminal callback runs inside a guard:
when `onComplete` throws (a result that breaks its contract, a storage
failure), the controller reports the error as an error toast naming the job
and ends the job through `onFail` with that message, so no job is left shown
as running and no poller is recreated to fetch and throw again; an `onFail`
that throws is reported the same way.

**Terminal-response ownership.** A progress, completion or failure applies
only to the job it was asked about. The training and pivot actions take that
job's id (`updateTrainProgress`, `completeTrainJob`, `failTrainJob`,
`updateExplorePivotProgress`, `completeExplorePivotJob`,
`failExplorePivotJob`, each `(key, jobId, ...)`) and change nothing unless the
key's active job has that id; the solve poller checks the active solve id under
the node's result key before calling the solve actions, as `stopOptimiserSolve`
(given that key) does. Cancel
(`cancelPivot`, the modelling panel's Cancel, `stopOptimiserSolve`) captures
the document fence before sending, drops a reply that arrives after the fence
moved, and otherwise hands the reply to the store under the id it cancelled:
a completed reply stores that job's result with that job's identity, a
cancelled or failed reply retires that job, and a progress reply updates it.
A cancel request that fails leaves the job to polling; its notice or toast is
shown only while that job is still the active one in the same document. A
training start that is refused, or answers anything but a started job, is
recorded by `failTrainStart` under the identity it was asked for, with no job
and no result, leaving a running job and the remembered handle as they are.

**Modal focus trap** (`ModalShell`): on mount, stashes
`document.activeElement`, focuses the dialog container, and installs a
`keydown` listener that (a) closes on Escape or any `extraCloseKeys` match,
and (b) on Tab, redirects focus back inside the container if it has somehow
landed outside, otherwise wraps first↔last focusable element. On unmount,
focus is restored to the element that was focused before the modal opened.
The listener is installed once per mount and reads `onClose`/
`extraCloseKeys` through current refs, so a parent re-render neither steals
focus nor leaves stale callbacks.

## Edge cases and invariants

- **Retry budget is `maxRetries + 1` attempts total**, not `maxRetries`
  retries after the first try counted separately from it — the loop is
  `attempt <= maxRetries`.
- **External abort takes priority over timeout**: `attemptFetch` tracks
  which source (`"timeout"` vs `"external"`) fired first via
  `abortSource ??= source`; only a timeout-sourced abort becomes
  `ApiTimeoutError`, so a caller-cancelled request never gets misreported
  as a timeout even if both fire near-simultaneously.
- **No browser-readable session token exists.** `api/client.ts` never reads a
  window global or Vite token variable; browser authentication is cookie-managed.
- **Column cache freshness** (`useNodeResultsStore.getColumns`) is
  `structuralVersion === useGraphStore.getState().structuralVersion` — a
  direct cross-store read at call time, not a subscription, so a stale
  read only happens if the caller doesn't re-invoke `getColumns` after a
  structural change.
- **`hashConfig`** (`utils/configHash.ts`) hashes the whole config (editor state
  travels beside it on the node data, never in it): it is the config's
  `canonicalJson`, with JSON's own value rules, sorted object keys and array
  order preserved.
  Nested fields with the same names remain semantic. This exact identity is
  intentionally collision-free; cycles, `BigInt`, and other genuine
  serialization failures throw rather than receiving a fallback identity.
- **`trimCacheByRecency`** first prunes any recency-map entries whose key
  no longer exists in `records` (handles external deletion, e.g.
  `clearNode`), then evicts the least-recently-touched entries beyond
  `maxEntries`, always excluding `pinnedKey` (and `trimExplorePivotCache`
  similarly excludes every pivot entry of `pinnedPreviewNodeId`) — if pinning
  would leave more entries than `maxEntries`, the pinned entries are still never
  evicted (the bound is soft in that one case).
- **`addSource`** performs no state change for a blank/whitespace-only name
  (`{ok: false, reason: "empty"}`) or for a name whose sanitized key
  already exists in `sources` (`{ok: false, reason: "duplicate", key}`) —
  callers must check `result.ok` before reading `result.key` and setting
  `activeSource`. `Toolbar`'s add-source form keeps itself open and shows
  the reason as inline error text on rejection rather than closing
  silently.
- **`useStaleConfigEstimate` compares the complete result identity.**
  `cachedResult` carries `configHash`, `source`, and `structuralVersion`;
  any mismatch marks the estimate stale.
- **Toast dedup** compares only `(type, text)`; it does not advance the
  toast id counter on a suppressed duplicate, so the counter's absence of
  increment is itself the observable "nothing was added" signal used by
  tests.
- **`NodeSearch`** windows rendering to `NODE_SEARCH_VISIBLE_ROWS +
  2 × NODE_SEARCH_OVERSCAN_ROWS` rows regardless of result-set size, but
  keeps the currently-active result in the accessibility tree (visually
  hidden, off-screen-clipped) even when scrolled out of the rendered
  window, so `aria-activedescendant` always resolves to a real DOM node.
  `App.tsx` dynamically imports the component and wraps only its conditional
  render site in `Suspense`; a closed palette therefore contributes no
  `NodeSearch` code to the initial chunk.
- **`ModalShell`** guards the zero-focusable-elements case: if
  `querySelectorAll(FOCUSABLE_SELECTOR)` returns nothing, Tab is
  `preventDefault`ed and focus is forced back onto the container itself
  rather than escaping.

**MLflow destination selector (`MlflowDestinationSelector`).** The
destination is a per-node decision, so the control lives on the node: the
toolbar renders no MLflow chip, and no surface's copy refers to one. The
selector takes the node's stored value (`databricks` or `server`; absent,
`""` or anything else is the local folder) and an `onChange` that reports the
chosen key; callers store `mlflowDestinationConfigValue(key)`, which removes
`mlflow_destination` for Local folder. It renders a `radiogroup` labelled "MLflow destination" of three
**native** radios (so the radio role carries its keyboard behaviour) in the
fixed order Databricks, MLflow server, Local folder. The selected radio is
the *effective* destination (`effectiveMlflowDestination(value)`), so a
node without a choice shows Local folder selected whatever remotes are
configured; there is no automatic choice, no "auto" label and no "Use auto"
control, and clicking the already selected option emits nothing. Each remote carries a light dot
(`mlflowLight`): green when configured and its probe passed (tooltip: the
secret-free destination), amber when configured but the probe failed
(tooltip: the probe detail), grey when unconfigured (the option is
`aria-disabled`, its tooltip names what to set, and activating it opens
the settings modal instead of selecting), and pending while the inventory
loads. Local has no light — it always works. Under the row sits the
resolved destination line (`<Label> — <destination>`, or the entry's
reason when unconfigured, or the store's package reason), a re-check icon
(`invalidateMlflow()`, disabled while loading) and a gear icon that opens
`MlflowSettingsModal` (`useUIStore.setMlflowSettingsOpen`). Setting
`showDestinationDetails={false}` hides
the successful resolved-location line, but keeps unavailable-state feedback,
re-check and settings controls. The option defaults to true for existing callers.
Connection lights are informational only: they never select, block or redirect logging, and
nothing is written until the user clicks.
Colours come from the theme tokens (`--success`, `--warning-strong`,
`--text-muted`).

The toolbar wraps complete control groups onto additional rows when the
viewport cannot contain them on one row. Its height adapts, all actions remain
reachable, and it never causes document-level horizontal overflow or scrolling
that displaces the pipeline canvas. Menus and settings dialogs remain unclipped.

Centre and Layout pair their labels with decorative 13px Lucide icons (`Scan`
and `Network`, respectively), using the same icon-to-label spacing as the other
toolbar actions. While auto-layout runs, its spinner overlays the hidden icon
and label so the button keeps its idle width and the toolbar does not reflow.
The Submodel button stacks its Submodel and Dissolve labels in one grid cell
and hides the inactive one, so it keeps the wider label's width in both modes.

**Server status.** The toolbar shows no status dots. The server's state rides on the
Pipeline button, in the workbench's toolbar too, the control that already names the pipeline's live state. While live
sync is `reconnecting` (a connection closed or an attempt failed, and retries continue) or
`disconnected` (retries stopped, the WebSocket could not be built, or the session
expired), the button reads "Offline" in `--danger`. Its tooltip says "Server offline -
reconnecting…" or "Server offline - reload the page once haute serve is running", and it
still opens the pipeline settings pane. While sync is `idle` (the pipeline is not loaded),
`connecting` (no attempt has failed yet) or `connected`, it reads "Pipeline" whatever the
calculation mode, so a page load never flashes "Offline". "Offline" is no wider than
"Pipeline", so going offline never widens the Source/Pipeline column. Save and Commit carry no unsaved-work state and
stay available except on a read-only document.

**Pipeline settings (`PipelineSettingsModal`).** The toolbar's Pipeline
button opens a "Pipeline settings" pane. Its first section, Calculation, is a
radio group (one tab stop, arrow keys move and select) choosing Automatic or
Manual calculation (`useUIStore.calculationMode`, session-only, starting
Automatic; behaviour in the canvas spec's Manual calculation rule). Its Preview section holds the preview
row limit, which applies to the next preview, and Chunk rows. The pipeline settings follow:
a Caching section (a Caching switch and Cache size), a Memory section (Previews, Kept
free and an In memory switch) and a Time limits section (Pipeline, Modelling and Optimisation), then the settings
file's path ("Saved in .haute/pipeline-settings.json") in muted text. These fields are the
project's pipeline settings (execution engine, "Pipeline settings"), which the server keeps in
that file and applies to executions started afterwards; requests carry none of them.

Each pipeline setting is a row: its label and a one-line hint on the left; on the right its
field, its unit (`GB` or `min`) and, while the setting is automatic, an "Auto" marker, or
while it is set, a reset button (`aria-label` "Use automatic <label>") that restores
automatic. A field shows the setting when it is set and the automatic figure when it is not,
both as ordinary values; the one automatic figure that is not a number, the Optimisation
limit's "No limit", is the empty field's placeholder. Sizes show at most one decimal place
(`10.3`), and so do minutes. A field is the shared number field (`NumberField`, "Typed
numbers" in the high-level specification): it edits a draft and commits it on blur or Enter,
never per keystroke; an empty draft restores automatic when the setting is set; a draft that
is not a number inside its setting's range (a whole number from 1,000 to 10,000,000 for Chunk
rows, more than 0 GB for Cache size and Previews, 0 GB or more for Kept free, more than 0 and
at most 10,080 minutes for a time limit) is refused in words beneath the field and stays in
it, sending nothing; a draft equal to what the field already shows sends nothing. The Caching and In memory switches
(`role="switch"`, `aria-checked`) each show the setting, or its automatic value where the file
sets none (In memory's is on in a workbench project), and save at each toggle. While caching is off, Cache size is
disabled, since nothing is captured for it to bound.

The pane loads the settings each time it opens; reopened while a save is in flight, it shows
that save's outcome instead of loading over it. A load answered after a newer load began,
after a save was confirmed, or while a save is pending changes nothing: neither the settings
shown nor the last confirmed settings a failed save restores. Until the first load returns, the settings'
fields are disabled and empty; a failed load reports the server's message (`role="alert"`)
above them, and they stay disabled until a later open loads. Each commit sends one key in
`PATCH /api/pipeline-settings` (`null` for automatic) and shows the new value at once; saves
reach the server in order, the latest save's response (settings and automatic figures)
replaces the store's copy, and a failed save restores the last settings the server confirmed
and reports the error in a toast. Below the settings, the "Cached data" section
lists the current pipeline's node data and cached data
outside it, with size, status, cached-at time, build duration and per-entry clear
controls, under a "Cached data" heading with no explanatory copy. Beside the heading,
`CacheStoreSize` shows the whole snapshot store's size ("5.0 GB cached"), read from
`GET /api/cache/usage` with each inventory read; its tooltip gives the automatic
captures' share of their budget, and a failed read shows nothing. There are no budget
cards, caps, quota variables or generation counts. `POST /api/cache/nodes` is read on
open, explicit Refresh and successful clear. Closing abandons the latest read; a failed refresh
keeps the last good inventory beside the error. Existing source-sharing and
clear ownership rules remain. Unattributed-byte footnotes remain, but there is
no claim that entries count against budgets. There are no backend cache byte
or entry-count caps, budget-driven eviction or cache-quota diagnostics. Every
stored dataset is accounted for beside its node or in the remaining-data group
and users clear the data they no longer need. Active reads remain protected.
Rows name nodes by label, a submodel child's with its occurrence's ("Banding 1 in
pricing"), never by key: a node of the pipeline from the answer's `node_addresses`, and a
stored owner the pipeline no longer holds from the owner its data recorded. Cache
identities and clear requests retain their original values; input file paths are not
reformatted.

Refreshing is explicit. The server answers the endpoint by walking every
identity, generation and staging entry, which is what an admission pays, so
the pane never polls and nothing subscribes it to store changes; a surface
that wants to poll needs an incremental count in the store first. A failed
read renders `apiErrorMessage` beside the last good inventory rather than
replacing it, because stale inventory with a stated error is more use than an
empty pane. Closing the pane abandons whichever read is in flight — the
latest, which after a Refresh is not the one the opening effect started.

The pane **tabulates every node of the open
pipeline** for the active source under one column header, with no group row naming the
pipeline or source — node, status, size, when it was
cached, and how long that took — with numeric columns right-aligned and tabular so they
compare down the column, from `POST /api/cache/nodes`. It builds the graph payload itself from
`usePanelGraphContext` and the graph store rather than taking it as a prop, since the
toolbar has no graph of its own to pass. Each row shows the node's name (above), its state, its size, and — from the generation's own metadata — when it was cached and the
seconds it took. An unrecorded duration renders as an em-dash, never as zero: a store
predating the recording must not claim instant builds. A row that carries bytes also
carries a visible clear control, which clears exactly the identities that
row reported and then re-reads the inventory. A row carrying nothing has no control, because it would
have nothing to act on and a row whose bytes belong to another row must not appear to own
them. A failed clear renders `apiErrorMessage` and leaves the table as it stands. What a row does *not* show is as deliberate: a node reading an
upstream point says "reads <that node>", because the point's bytes belong to that node's
row — it still shows a size of its own when the store holds its captured output, which a
node in the middle of a lineage often has; a node sharing an input snapshot with an earlier
row says "same source as <that node>" and shows no size, because that identity is reported
once; a direct file read says "Read directly" rather than "Cached", because a
Parquet scan holds no cache whatever its point's state says. A second group names cached
data belonging to no node of this pipeline — a deleted node, another source, an unread
input snapshot — with status "Stored", describing its presence without claiming
freshness for a graph that is not being resolved. A footnote states any bytes that
could not be attributed. The whole body scrolls beneath a fixed title and
Refresh, because a large pipeline's list is longer than any viewport. No part of the body
shrinks to fit: the inventory keeps the height of all its rows, and the body scrolls down to
the last one however short the window.

**MLflow settings modal (`MlflowSettingsModal`).** The modal is the
inventory editor. It fetches `GET /api/mlflow/settings` on mount, reads the
inventory from the store (triggering the first fetch if pending), and
renders: an "MLflow server URL" field prefilled from the stored
`tracking_uri`; a "Local folder" field prefilled from the stored `folder`
with the resolved folder as placeholder and helper line; a read-only
Databricks block naming the selected profile (a `databricks://` inventory
destination), the host from `DATABRICKS_MLFLOW_HOST` when no profile is selected, or the missing
configuration (a profile reference or the host/token variables); one Test
action per remote — "Test server" POSTs `{destination: "server",
tracking_uri: <draft>}` and "Test Databricks" POSTs `{destination:
"databricks"}` — each rendering its own inline categorised result, cleared by
any draft edit and protected by a request-sequence guard against a stale
completion; and Save/Close. Save PUTs `{tracking_uri, folder}` exactly as
drafted (an empty folder lets the backend persist the resolved folder) with
every input locked while the request is in flight — a "Saved"
acknowledgement can therefore never sit beside edits it does not cover —
then calls `invalidateMlflow()` and re-renders from the PUT response, so
every node's selector refreshes without a reload; a `400` renders its
field-naming `detail` in the modal's error area. Load, test and save failures
all render `apiErrorMessage`, so the server's message (never the bare HTTP
status) reaches the user. The browser never renders
or submits a secret: stored server URLs are credential-free by backend
validation, displayed destinations arrive pre-redacted, the modal adds no
credential inputs, and an unchanged save of an env-derived configuration
keeps its authentication because resolution re-attaches matching env
credentials server-side.

**Process-wide MLflow fetch guard.** `useSettingsStore.fetchMlflow` guards
re-entrancy with a module-level `let _mlflowFetchingGuard` rather than store
state. The guard is shared across every store instance in the process, so tests
that create fresh instances must retain process-wide concurrency semantics
rather than assume per-instance isolation. `invalidateMlflow()` cooperates
with the guard rather than bypassing it: it resets the cached status to
`"pending"` and calls `fetchMlflow`, and an invalidation issued while a fetch
is already in flight still results in exactly one follow-up fetch.

## Error handling

- `ApiError`, `ApiTimeoutError`, `ServerUnreachableError` and `ForeignAnswerError` are
  the error types the API layer manufactures; each extends `Error` and sets `name`
  accordingly, so `instanceof` checks work standardly. The transport sends every request
  through one wrapper of `fetch` (`fetchAnswer`, the session bootstrap and
  `postRawStream` included) that raises a rejection other than an abort as
  `ServerUnreachableError`; the upload transport's `XMLHttpRequest` error is one too.
  A failed answer is read by `throwApiError(response, url)`, which raises a gateway's page
  (`isGatewayAnswer`) as `ForeignAnswerError` and anything else as `ApiError`; a
  successful one where JSON is due is read by `readJsonAnswer`. The browser's and the
  parser's own text never becomes a message: it stays on `cause` and in the console.
- A matching but malformed `parse*` payload throws a plain `Error` with a
  message naming the parser and expected shape. Optional discriminators
  return `null` only before their contract matches: unsupported
  execution-diagnostic schema versions and non-divergence/non-fork Git
  responses are not those payload types. Once the version/status
  discriminator matches, required-field errors propagate and are never
  converted to `null`. There is no dedicated parse-error type; callers
  distinguish contract violations from HTTP failures with
  `instanceof ApiError` (parse errors are never `ApiError`).
- `useNodeResultsStore.updateFrontierAfterSelect` and the frontier-point
  numeric/array coercion helpers (`numericFrontierValue`, `recordValue`,
  `numericArrayValue`, etc.) throw plain `Error`s naming the offending
  field — these are expected to be caught by the calling panel's own error
  handling (typically surfaced as a toast), not by the store.
- `assertValidCacheLimit` throws synchronously if misconfigured — this is a
  programmer error (wrong constant), not a runtime condition, so it is
  expected to fail fast in development/tests rather than be caught.
- `ErrorBoundary.componentDidCatch` logs to `console.error` and never
  rethrows; the boundary's `name` prop (e.g. `"Canvas"`, `"NodePanel"`,
  `"Toast"` — see `App.tsx`'s per-region wrapping) is included in the log
  prefix so a crash's origin is identifiable from the console alone. A chunk-load
  failure is recognised only by `isChunkLoadError`'s explicit browser messages and
  Vite-reported errors; any other error keeps "Something went wrong" and "Try again".

### The shared data cache

Every consumer node — an Explore preview, a Banding editor, a Rating Step editor — reads the
data of one *point*, and the backend's `/api/node-data/point` response is the only authority on
it (specified in the [server API](../server-api/low-level.md#node-data-builds)).

1. `panels/dataPointIdentity.ts` builds the identity that gates the request: the consumer's
   upstream subgraph, each node's data-affecting configuration (Explore's overview, pivot, chart, and formula
   settings excluded), every edge with its source and target handles, the submodels, the
   preamble, and every Global Constant (the backend's signature covers only those the lineage
   reads; the browser does not work that out). Covering more than the backend's signature costs
   an extra request, never a wrong answer. A Banding or Rating Step consumer reads its input rather than its own output, so its
   own configuration enters only as the column demand the backend derives from it (the factor
   columns, as `_data_points._banding_demand` / `_rating_step_demand`): editing its rules or
   table entries neither re-asks nor drops the answer it holds, while choosing another column
   does.
2. `hooks/useNodeDataCache.ts` asks for the point on mount, whenever that identity changes,
   whenever the store's node-data epoch changes, and whenever the node's Refresh asks it to
   bring the data up to date, whose decision that answer makes
   ([frontend-preview-explore](../frontend-preview-explore/low-level.md) Control flow, Explore
   and overview 4); a rerender that keeps the identity (a canvas drag) does not re-ask. Every request, build, cancel, and clear captures the document
   execution fence, and no answer — from an inspection or from an action — is published unless
   that fence is still current *and* the identity it answers for is still the one the consumer is
   asking about, so neither another document's answer nor an action started before an edit can
   reach the shared store or strand the consumer without an answer. An answer is kept with the
   identity and the fence it answered for, so a consumer stops showing it the moment either
   moves on, and inspections also abort in flight. A failed inspection is the node's state, not
   an event: the consumer's `problem` holds it for that identity, with no toast — `refused` with
   the backend's message when it refuses to name a point (400: the graph as it stands gives the
   node nothing to read, such as a Banding, Rating Step or blank Explore node without exactly
   one input), and `failed` with the reason for any other failure (a conflict, a server error,
   the network). A failed `run` or `refresh` also sets `failed`, and toasts as the result of the
   action. The point and the problem are separate facts, so stale data whose refresh failed is
   both. The next answer or build response for the identity clears it, and connecting the input
   changes the identity. `nodeDataProblemText` words it: the backend's message for `refused`,
   "Couldn't read the data: <reason>" for `failed`.
3. `stores/useNodeDataStore.ts` keeps one entry per slot, so consumers of the same point share
   the generation and the running build. `run` and `refresh` post `/api/node-data/run`; a
   `started` or `joined` response registers the build under the slot, and `useBackgroundJobs`
   polls it once for the whole application. The registered build records whether this tab
   started it (`startedHere`), which a later `joined` answer or a `point` reporting the same
   job never takes away and a different job does not inherit. The slot holds that, not the
   consumer, so every consumer of the point in this tab shows the node's Stop for the build and
   cancels it: the consumer that started it, another consumer of the same point (an editor's
   build stopped from the preview frame), and a consumer remounted after its tab, panel or node
   switched away and back. A build joined from another client is left running. The run's
   answer is fenced on the identity that sent it: a build the server started or joined is
   registered whatever the consumer now asks about — the slot created from the run's `point`
   when the store does not hold it — so it is polled and can still be stopped; for an identity
   the consumer has left, a `delegated` answer starts no build and an already-cached answer
   raises no notice. Every terminal outcome — completed, failed, or
   cancelled — clears the build and raises the epoch, so consumers ask what is there now instead
   of showing a cancel control for a build that has stopped. A `delegated` response hands a
   snapshot-backed Data Input or an API-input table to the input-snapshot orchestration
   (`hooks/ensureInputSnapshots.ts`, which builds a Quote Input's tables through the same
   input-cache job with `node_type: "apiInput"`), recorded under the slot as a
   delegated build with its progress message, its canceller, and a token that owns it, so every
   consumer of the point sees and can stop it while a callback from an abandoned pass can neither
   report progress for nor clear the build that replaced it. That orchestration leaves data it
   considers ready alone, which is what a preview wants, so a refresh — or a point the backend
   already reports `stale` — passes its `force` option, which replaces the data rather than
   serving it. Cancelling aborts the pass, and the pass cancels the build it is waiting for and
   waits for it to stop, so the point no longer reports itself as building when the delegated
   build ends; a cancellation is reported as the outcome the user asked for rather than a
   failure. A cancellation the server refused, or a build that has not stopped, is reported as
   exactly that and keeps the delegated build in the slot with a control that cancels that same
   build again, because work the user asked to stop may still be running and a control that
   vanished would leave the point building with nothing watching it. That recovery only updates
   the build it still owns, so a pass whose cancellation fails after another build has claimed
   the slot changes nothing.
   `clear` removes the point's analyses through `/api/node-data/clear` and then clears delegated
   data through the route the point names. A document fence change drops every slot, because slots belong to one
   document and source, and the epoch keeps counting through that reset so a consumer whose
   graph did not change still asks again. The node-data epoch is raised for a `captured`
   generation the store has not seen before. The store records the generation ids it has
   announced, bounded so a long session cannot grow it without limit, oldest dropped first,
   and cleared by the store's reset while the epoch keeps counting. When the epoch rises,
   every consumer asks again; a stored preview records the epoch its request was sent under
   (`useNodeResultsStore.setPreview`), and `advancePreviewEpoch` re-stamps only the entry still
   holding the same response.
4. Availability is per consumer: a fresh generation covering the consumer's demand is `current`,
   a fresh one that does not is `partial`, a superseded one is `stale`, and a point with no
   answer yet is `checking` rather than `missing`.

## Late answers (normative)

An answer from the server is written to state through `frontend/src/utils/answers.ts` and no
other way (high-level, "Late answers").

1. **What an answer belongs to.** `ask(belongsTo, options)` takes a list of parts, at least
   one (an empty list throws), each captured when it is made, at the call. The request is
   current while every part holds and has held throughout: an `Asked` subscribes to each part
   from the moment it is asked until it ends, and the first time a part is seen not to hold it
   stops being current for good, so a part that moves and moves back never revives it. The
   helper reads no store; each store's part is made beside it:
   - `newest(kind)` takes the kind's turn, so each request of that kind asked earlier stops
     being current at that moment; `under(kind)` holds the kind's turn as it stands, for work
     done under a request (a further page of the list loaded, a save of the quote open), and
     stops at the kind's next turn. `kind.bump()` ends the turn without asking, as leaving what
     the requests were asked in does (another branch, a closed panel, another catalog shown).
     `requestKind()` makes a kind; `useRequestKind()` (`hooks/useRequestKind.ts`) makes one
     for a mounted component, bumped when it unmounts.
   - `documentPart()` (`stores/useDocumentStatusStore.ts`): the document status store's
     `sourceFile` and `executionGeneration`, which every adoption of a document advances (a
     load, a live-sync frame, a reset). `executionPart()`: the document execution fence
     (`captureDocumentExecutionFence`), holding while `isDocumentExecutionFenceCurrent` does.
   - `editPart()` (`stores/useGraphStore.ts`): the graph store's `semanticGeneration`, which
     an edit, an Undo, a Redo, a view change and a load advance. `unsavedEditsPart()`: no edit
     made on the canvas since, holding while the canvas is as saved, or while nothing has been
     done to it since it was asked (no change to the document, no Undo or Redo, no history
     entry, no node moved on the canvas, a drag's steps inside a submodel too), so a document it takes while as saved (the
     answer's own change arriving by live sync) is no edit made here; a dirty canvas takes
     none, the sync banner holding it back. `formEditsPart()` (`stores/useWorkbenchStore.ts`)
     holds while the Workbench form is as read or is the form it was when asked, read from the
     form store's mirror (`formEdits`, which each change but a read anew sets, a gesture's
     steps too), since the form store is a lazy chunk.
   - `nodePart(address)` (`utils/requestGateway.ts`): holds while the node at that address is
     in the document, one of the pipeline's own nodes or a child of an occurrence
     (`nodeExists`).
   - `draftPart()` (`components/form/useCommittedDraft.ts`): holds while no field holds an
     edit not yet committed (`isDraftOpen`), told by `subscribeOpenDrafts`. A draft is seen
     open from the commit of the render that opened it, so a field typed in before a request
     is asked makes it never current.
   - `signalPart(signal)`: the asker's own life, as the abort signal it gave, for a request made
     for a caller that ends it with a signal (a job wait, an input snapshot ensure pass):
     holds while the signal has not aborted.
   - `watch(store, select, holds)`: what `select` reads of a store (anything with `getState`
     and `subscribe`), holding while `holds(asked, now)` says so, by default while the two are
     `Object.is`: the Workbench form, the branch a list was read on, the quote open.
2. **Applying an answer.** `asked.answer(request, { ok, failed, stale })` waits for the
   request (a promise, or a function given the request's `signal` that sends it) and, in the
   same turn as it settles, checks that the request is current: if it is, `ok(value, asked)` or
   `failed(error, asked)` runs; if not, `stale({ value } | { error })` runs when the caller gave
   one, to settle an answer it must not drop (a write that landed, or failed), and otherwise
   nothing runs. What `ok` throws using the answer is the request's failure too: `failed` runs
   with it, as a `catch` around the answer and its use did. A current rejection, or a throw
   from `ok`, with no `failed` rejects the promise `answer` returns; a late one never does. `answer` resolves `"ok"`, `"failed"` or `"stale"` once its handler has
   run, awaiting a promise the handler returns. A handler's own waits are its own: what it
   writes after one, it writes through a further answer, which it asks under the same request
   (`asked.answer`, checked against the same parts) or under parts of its own.
   `asked.apply(write)` runs a write now while the request is current, for what follows
   several answers (a run's last step after its loop), and says whether it ran.
   `answer(belongsTo, request, handlers, options)` asks, answers once, and lets go once its
   handler has run.
3. **What a request sets while it waits.** `options.pending(waiting)` is called with `true`
   when the request is asked (after the requests a `newest` turn ends have been reset) and
   once with `false` when it ends: the moment it stops being current, or when it is let go,
   whichever is first. It is for what shows the request is being waited for: a list's loading
   of a further page is reset when another list is loaded, not when the page's answer comes,
   so the other list can ask for its own. `options.inFlight(flying)`, of `answer`, is a
   write's exclusion: `true` when it is asked and `false` once its answer has settled and its
   handler (`stale` included) has run, current or not, so no other write starts while one is
   under way (Catch up, a repair, a test quote's save).
4. **Abort and release.** `asked.signal` aborts the moment the request stops being current or
   is let go. A read passes it to its request; a write never does, since an aborted write
   leaves what it did unknown, and settles its answer through `stale` instead.
   `asked.release()` lets go: the request stops being current; only `stale` runs when its
   answer comes. An effect lets go of its requests in its cleanup; a component's requests
   asked with `newest` or `under` of `useRequestKind()` end when it unmounts.
5. **The scan.** `frontend/src/utils/__tests__/answersByHand.test.ts` reads the browser
   source, but tests, generated code, the API client (`api/`, whose functions send the requests and keep the transport's own state) and `answers.ts` itself, and fails for a function that
   writes state after a wait. A wait is an `await`, or a callback given to `.then`, `.catch`
   or `.finally`; a loop that waits waits from its first statement, and a branch that waits
   and then leaves the function leaves what follows it unwaited, but a `catch` runs after any
   wait its `try` began and a `finally` after any its `try` or `catch` began, a branch that
   left included; a wait for no answer from the server (a question to the analyst through
   `confirmed` or the question store, the page moving after the leave guard's question
   (`navigate`), the clipboard, a lazy import, the layout engine, a document or sync frame read
   with the page's own validators) is listed by what it awaits, with its reason (`NOT_SERVER`). A write is an assignment to a ref's `current` or
   to a variable of the module, or a call of: a state setter (`set`, `setState`, a `set…`
   name, `dispatch`); a store's action (through `getState()`, or a store's `get()`); a callback
   prop (`on…`); a function a hook gave; `ask` or `answer`, which capture what an answer
   belongs to when they are called; or a function that writes, followed through the source
   whichever module declares it (an import, under its own name or another, or a re-export).
   Each name is what the nearest scope binding it binds it to, by JavaScript's lexical scopes:
   a function, a block, a loop, a `catch` clause, or the module, with `var` bound in its
   function; a same-named declaration elsewhere hides nothing, and a store's state or action,
   or a hook's value, held by a local of an enclosing function is still one. A method of a
   local value (a `Map` a function built) is not state, unless a hook gave the value or it is
   a store's state. A handler given to `answer` or `asked.answer`, a callback given to
   `asked.apply`, a `pending` and an `inFlight` start unwaited, and what they write is not a
   write of the function they are written in, since the helper runs them while current. A
   function that calling after a wait does not make a write is listed by name with its reason
   (`NOT_STATE`): one that writes only a memo of its own (`canvasGraph`), or a wait primitive
   that applies its caller's callbacks under the helper while its caller's signal holds
   (`waitForJob`, `pollPreviewProgress`).

## Request gateway (normative)

Every request that runs the graph is built in one module, `frontend/src/utils/requestGateway.ts`,
and nowhere else: a node's preview and its frames, a trace, an estimate, Train and Solve, a
Data Output's destination and write, a profile, a whole-data answer, an Explore pivot, the
Workbench's sample and the cached-data list.

1. **Addresses.** A request names what it reads by address (`frontend/src/utils/nodeAddress.ts`),
   never by an id it built: a `NodeAddress` is `{ occurrence, node }`, `occurrence` null for the
   pipeline's own nodes (an occurrence is itself the pipeline's node `{ null, <instance id> }`);
   a `FrameTarget` is a node's output port, or a declared input or output port of an occurrence.
   `addressKey` gives an address one string: a root address's key is its node id, and an
   occurrence's child's key starts with a character no node id holds, so the two never collide.
   `canvasAddress` names a node on the canvas: a root node at the root, a child of the open
   occurrence inside one, and the Input card at one of its ports that occurrence's input port.
2. **Scope.** A request runs a document its caller is given, a `RequestScope`. App's
   `GraphProvider` gives its panels `documentRequestScope`, the graph store's document; the
   comparison view's provider gives none, and a request prepared without a scope is refused
   (`RequestScopeError`) and never sent. A saved version's editor also leaves the open
   document's remembered state alone: its Modelling editor restores no remembered training
   (`useTrainedJobRestore` disabled), so it neither asks for that job's status nor forgets
   its handle. Code that runs outside React for the open document
   (stores, job polling, the Workbench's pricing) takes `documentRequestScope` itself.
3. **Prepared requests.** `prepareNodeRequest(scope, address, ports?)` and
   `preparePipelineRequest(scope)` capture, together and once: the document payload (the whole
   pipeline with every definition, also while a submodel is open, each part nobody edited since
   the saved baseline sent with its saved form, `utils/documentRequest.documentRequestGraph`;
   [codegen](../codegen/high-level.md), "Which parts a request reads"), the document's identity
   (source file and execution generation), its semantic generation, the target, and the data
   source. A request sends the source it was prepared with,
   unless its caller keys state of its own by the source (a request identity, a cached
   result), when it sends the active source it keyed with, read in the same render. A prepared
   node request finds a node an answer addresses (`nodeAt`: one of the pipeline's own, a child
   of the open occurrence, or a child of another occurrence in its definition), in the view it
   was prepared in, so an answer that arrives after the view changed is still read by it. An operation on a node
   sends its address (`node`); a port of a submodel card is no node, and reading it throws.
   `canvasTarget` never refuses a card: an Input card whose port is not named, and an Output
   card without a named output, are read as the card itself; a named input port nothing feeds
   is still that port, which the server refuses by name. A prepared request carries no runtime
   id: the browser never builds one.
4. **Only prepared graphs are sent.** Every client function that runs the graph takes a
   `PreparedGraph`, a type only the gateway makes, so type-checking refuses a graph a caller
   built itself; the payload is `documentGraphPayload`'s, read from the store when prepared.
5. **Answers by address.** A request sends its target as an address (the gateway converts the
   in-memory `NodeAddress` and `FrameTarget` to the wire's snake_case shape in one function) and
   never a runtime id. The preview, its inputs, the trace, the node-data family (a data
   point, its build, profile and clear, pivots, relationships, banding statistics and rating
   levels), modelling (training and its estimates), the optimiser (a solve, its estimate and
   auto range), Data Output (a destination, a write, an assembly dry run) and the cached-data
   list all do. An answer names
   nodes by opaque key, each with its address in the
   answer's `node_addresses` ([server API](../../specs/server-api/low-level.md), "Node
   addresses"), and one pure function places an address on the canvas
   (`placeAddress(address, focus, boundaries)`):

   | The key's address | Canvas at the root | Canvas inside occurrence O |
   |---|---|---|
   | A pipeline node `{null, n}` (an occurrence's card when `n` is one) | node `n` | the boundary card reaching `n`, else not on the canvas |
   | A child `{O, c}` of the open occurrence | O's card | node `c` |
   | A child `{P, c}` of another occurrence | P's card | the boundary card reaching `P`, else not on the canvas |

   A collapsed occurrence's card shows its children's statuses as one, the worst of them. Only
   a reader that passes the open occurrence's boundary cards (the trace, whose path runs
   through them) places a node outside it on one: on the Input card when it feeds the
   occurrence, else on the Output card when it reads from it, by each card's
   `externalNodeIds`; every other reader leaves such a node off the canvas.
   Results are still kept by the request's result key (item 1 of "Result identity"), never by
   a key an answer names.

## Result identity (normative)

Which result a stored answer is, and whether it is current, are separate questions.

1. **Which result.** A result, a cache entry, a background job and a Refresh or Stop
   registration are kept under the result key of the node they describe (`resultKey`):
   the node's id on the main pipeline, and its address's key (`addressKey`) for a child of
   an open submodel, so an owner and its read-only copies, or two instances of one
   definition, each keep their own. The key is taken when a request is prepared
   (`prepareCanvasRequest`) or a node is selected, and that one is used after every await;
   an id an answer names is never turned into a key. The open panel's node is known by its
   key too, so opening a child of the same id in another occurrence opens another node and
   asks for its own preview. Leaving a view forgets the open node with its panel, so opening
   the same node again shows its preview. A panel stays open while another node of the same
   view is opened, so what it records of the work it starts (an Explore pivot's starting
   flag, the notice of a Cancel that failed) is kept under the node's key and the pivot's id,
   never the pivot's id alone: every node numbers its own pivots from `pivot_1`. A
   consumer's data point (`useNodeDataCache`) answers its identity under the node's key:
   the same child of another occurrence shows the same canvas, so its identity can hash the
   same. A build it has sent, until the server answers, is that key's too (its "submitting"
   state, a Stop pressed before the job id, its input build's abort), so another
   occurrence's Stop and Refresh neither reach nor wait for it.
2. **Whether it is current.** A cached result is checked against the source, the frame,
   the semantic content and the data generation it was made under before it is shown as
   current.
3. **Lifetime.** A background job (training, a solve) keeps running when the view
   changes, and its result stays under the key it was started with, to be shown on
   returning to that occurrence. Deleting a node, by the keyboard or from its menu, goes
   through one clean-up (`stores/forgetDeletedNodes.ts`) once the node has left the graph:
   it forgets what its keys hold (`resultKeysOf`: a definition's child in every occurrence,
   an occurrence with its children), that is its results and caches, a Data Output's last
   write (a write already sent still finishes, since stopping it part-way could leave a
   half-written file) and a running import, which leaves its node at once and is stopped in
   the background as when its document is replaced. A remembered training job stays, so
   Undo of the deletion brings the trained model back. Deleting the open node forgets it
   with its panel, so opening it again after Undo asks for its preview.
4. **Not keyed by node.** Data slots the server names (`slot_key`), pane and draft state,
   and file paths built from a node's name stay as they are.
5. **Annotations.** A child's execution annotations (a preview's columns, its notes) live
   with its occurrence's view (`submodelAnnotations`), never in the definition.

## Testing

- `frontend/src/utils/__tests__/answers.test.tsx` covers the late-answer helper once for each
  part an answer belongs to (the newest of a kind, a further page under a kind, a bumped
  kind, the document, the execution fence, an edit and an Undo, a node removed, a field
  typed in and not committed, a watched store, a component unmounted, an effect run again):
  it holds the answer, changes what it belongs to, lets the answer go, and requires that no
  handler but `stale` ran; the same answer let go while nothing moved reaches `ok` or
  `failed`. It also covers a `pending` flag reset the moment its request stops being current
  and not again when the late answer comes, a newer request's `pending` set after the older
  one's reset, a read aborted through `signal` and a write's answer settled by `stale`, a
  current rejection with no `failed` passed on and a late one never, what `ok` throws taken as the failure, and a `belongsTo` that
  names nothing refused. `frontend/src/utils/__tests__/answersByHand.test.ts` is the scan
  ("Late answers", item 6); it is shown failing on a guard written by hand (a ticket checked
  after an `await`, a `cancelled` flag, a `finally` that clears a flag), on a write in a
  `.then` callback and on a write through a function of the same file. The surfaces the
  scan holds to the helper are driven through it by their own tests; the ones whose late
  answers were found by hand are driven end to end: the repair dialog
  (`frontend/src/components/__tests__/PipelineRepairDialog.test.tsx`), Catch up
  (`frontend/src/components/__tests__/RemotePushControl.test.tsx`), the Utility panel's
  delete (`frontend/src/panels/__tests__/UtilityPanel.test.tsx`), the Databricks catalog and
  schema selects (`frontend/src/panels/editors/__tests__/_DatabricksSelector.test.tsx`), a
  Banding import whose factor is removed (`frontend/src/__tests__/editors/BandingEditor.test.tsx`),
  a test quote's Open while a field is typed in
  (`frontend/src/stores/__tests__/useWorkbenchTestQuotesStore.test.ts`) and the quote list's
  further page (`frontend/src/app/__tests__/useQuoteListStore.test.ts`).
- `frontend/src/utils/__tests__/requestGateway.test.ts` covers the request gateway: a
  request about a node of the pipeline captures the whole document, the node's address, the
  source, the document's identity and its semantic generation; from inside an open
  submodel it sends the whole pipeline and a child's address, sends an operation on a node
  its address, and finds an answer's nodes by address; the Input card at a port reads the
  occurrence's input and the Output card at a port its output; and a request without a scope
  is refused.
- Result identity is covered with two occurrences of one definition (an owner and a
  read-only copy, from `frontend/src/testSupport/twoOccurrencesFixture.ts`):
  `frontend/src/hooks/__tests__/usePipelineAPI.submodelPreview.test.tsx` (the copy's child
  shows no flash of the owner's rows and fetches its own, also in manual calculation),
  `frontend/src/__tests__/stores/useNodeResultsStore.test.ts` (clearing a pipeline node
  keeps a drilled child of the same id), `frontend/src/panels/explore/__tests__/ExplorePivotsPane.test.tsx`
  (the owner's pivot result is absent from the copy; a pane moved to another Explore node
  starts that node's pivot of the same id while the first's is starting, and keeps a failed
  Cancel's notice on the node it was pressed on),
  `frontend/src/panels/editors/__tests__/DataOutputEditor.test.tsx` (a write shows and blocks
  only in its occurrence), `frontend/src/components/__tests__/InputImportButton.test.tsx` (an
  import runs and stops only in its occurrence), `frontend/src/hooks/__tests__/useNodeDataCache.test.tsx`
  (Refresh and Stop act on their own occurrence; a consumer kept mounted while the view moves
  to the copy asks for the copy's point and never shows the owner's, and the owner's build
  still waiting for its job id is neither stopped by the copy's Stop nor holds up its Refresh), `frontend/src/hooks/__tests__/useDataInputColumns.test.ts`
  (the owner's columns stay out of the copy) and `frontend/src/hooks/__tests__/useNodeDataProfile.test.tsx`
  (the copy's profile is asked for after the owner's was stopped), and
  `frontend/src/utils/__tests__/answerAddresses.test.ts` (the placement table, the keys on a
  canvas, a target's key by address and through frame provenance, and `frameKey` apart from
  every node key), `frontend/src/hooks/__tests__/usePipelineAPI.submodelPreview.test.tsx`
  (a collapsed occurrence's card shows the worst of its children's statuses, and an input a
  preview reads inside a submodel is prepared from its definition),
  `frontend/src/hooks/__tests__/useNodeHandlers.deleteCleanup.test.ts` and
  `frontend/src/hooks/__tests__/useKeyboardShortcuts.test.ts` (a deletion forgets the node's
  write, still writing, and keyboard Delete the open node),
  `frontend/src/stores/__tests__/useOutputWriteStore.test.ts` (a forgotten write's late
  answer completes nothing), `frontend/src/stores/__tests__/useInputImportStore.test.ts`
  (a deleted node's import leaves it at once, is stopped, raises the node-data epoch, and is
  reported as the deleted node's when its build never stops),
  `frontend/src/panels/__tests__/ModellingPreview.test.tsx` (Use best as fixed parameters
  refused in a read-only copy, and writing nothing once the view changed while it asked),
  `frontend/src/panels/__tests__/OptimiserConfig.test.tsx` (a solve start that fails in an
  open submodel recorded under its occurrence's own placeholder job),
  `frontend/src/hooks/__tests__/useEdgeHandlers.test.ts` (opening the copy's child after the
  owner's asks for its preview) and `frontend/src/hooks/__tests__/useSubmodelNavigation.test.ts`
  (leaving a view forgets the open node).
- `frontend/src/components/__tests__/ReadOnlyNodeConfig.requests.test.tsx` covers the
  comparison view: the Modelling and Optimiser editors of a saved version send no request
  and report no failure, and a remembered training job of the open pipeline is neither
  asked about nor forgotten, while the same editors under the open pipeline's scope ask for
  their estimates.
- `frontend/src/utils/__tests__/nodeAddress.test.ts` covers address keys: a root node's id
  as it is, a child's apart from every root node and from the same child of another
  occurrence, and a root id opening with the child prefix refused.
- `frontend/src/panels/__tests__/FilesPanel.test.tsx` covers the Files panel: a place's
  listing with its markers and links, opening a folder and returning by the breadcrumb, an
  upload with its capture reported and the data epoch moved, a replace asked first and naming the revision, no row of
  a folder left shown, deleted or replaced while the next one loads and a drop then checked
  against the next folder's own listing, Delete's dialog naming the folder, a dropped
  folder refused, Local files' root sending a drop to `files/data/`, a delete asked first and
  moving the data epoch, and a
  failure's message. `frontend/src/hooks/__tests__/useWindowFileDropGuard.test.tsx` covers
  an unhandled file drop prevented and a handled one left alone.
  `frontend/src/api/__tests__/projectFiles.test.ts` covers the Files panel's endpoints: the
  raw upload with its progress, a replace naming its revision, a refusal's message, an
  abort, a cancel after the last byte doing nothing so the answer is reported, a listing,
  a delete sent once, and the same-origin download.
- `tests/test_frontend_backend_contract.py` verifies frontend/backend node-type and allowed-column-type sets remain identical.
- `tests/test_sanitize_parity_fixture.py` verifies the retained backend compatibility golden and minimum fixture width; it is not a frontend parity twin.

Tests are split between colocated `frontend/src/**/__tests__/` folders next to each source
file and a parallel `frontend/src/__tests__/`
tree that adds gap-coverage and adversarial cases; both trees run under the
same Vitest config.

- **Shared data cache** (`frontend/src/stores/__tests__/useNodeDataStore.test.ts`,
  `frontend/src/hooks/__tests__/useNodeDataCache.test.tsx`,
  `frontend/src/panels/__tests__/dataPointIdentity.test.ts`,
  `frontend/src/__tests__/hooks/useBackgroundJobs.nodeData.test.ts`): one slot entry shared by
  two consumers, the epoch rising only when the data changes or a preview's own capture is
  announced — a duplicate announcement leaving the epoch untouched while a new generation
  raises it once, and a reset making the next announcement count again — a refused point held
  as the node's `refused` problem and a failed lookup as its `failed` problem, neither toasting,
  the node's Refresh asking for the point again after either, including a failed recheck of
  data it still shows as current, and asking for it again when it believes the data current,
  then showing the version the server holds now or caching again data that has gone out of
  date, on that one Refresh, and no build from a Refresh whose answer arrives after a Stop, a
  round trip to another node or another document, a failed build kept with the stale
  point it could not refresh, a build adopted from
  another client, two consumers deriving `current` and `partial` from one narrow generation,
  progress
  from a build either of them started, a build this tab started stopped by another consumer
  of the point and by the consumer remounted, its `startedHere` kept by a `joined` answer or a
  `point` naming the same job and not carried to a different one, a build started for an
  identity the consumer left while the run was on the wire still registered (its slot created
  from the run's point) and stoppable while a delegated answer for such an identity starts
  nothing, delegation handing over exactly the producer node, a
  forced or stale delegated build replacing data the ensure pass would skip, a delegated build
  shown to another consumer and cancelled through the slot, delegated clears, a point read
  directly offering no build, a clear that leaves nothing claimed as cached and a refused clear
  that changes nothing, an answer for a superseded identity never landing, a document that has
  moved on never being written — including a clear that lands after it — the shared poller
  completing or failing a build, the fence dropping every slot, and a Global Constant edit
  withdrawing the answer and asking again. The identity suite covers a changed shared submodel
  definition, a moved port handle and a changed Global Constant.
  `frontend/src/stores/__tests__/useNodeDataStore.test.ts` covers the store's record of
  announced captures.
- **Delegated data-point builds** (`frontend/src/hooks/__tests__/useNodeDataCache.delegation.test.tsx`):
  two consumers of one delegated point drive the real `ensureInputSnapshots` helper against the
  API seam — a stale snapshot is rebuilt with `refresh` instead of being served as it is, a
  Refresh that finds a snapshot building with no job to watch joins that build without forcing
  another and shows the version it publishes, a
  forced Quote Input table rebuild goes through the input-cache build rather than a delete, a
  cancellation from the second consumer cancels the input-snapshot job on the server and only
  ends the delegated build once that job is terminal (both consumers then showing the point as it
  is, with no error toast), a cancellation the server refuses is reported to the user and leaves
  a control that cancels the same build again and succeeds, a build still running after every
  cancellation poll is reported with its control kept, an accepted cancellation whose outcome
  cannot be read is reported the same way, and a cancellation that fails after another build has
  claimed the slot leaves that replacement untouched.
- **Error text** (`frontend/src/api/__tests__/errors.test.ts`): an error's code and
  status, a stale revision known from a flat or a structured detail and nothing else, and
  `apiErrorMessage`'s order: a structured detail's message, a string detail, a 422's first
  refusal as its place and message without pydantic's prefix, an error's own message, the
  fallback.
- **Turns** (`frontend/src/utils/__tests__/serial.test.ts`): `serial` running work one after
  another, a failure passing the turn on. The newest of a kind of request is the late-answer
  helper's (`frontend/src/utils/__tests__/answers.test.tsx`).
- **Writes recorded with git** (`tests/test_recorded_writes.py`): every route of the server's
  that is an `/api/git/` write, answers a `SaveCapture`, or takes the saves' lock is one
  `RECORDED_WITH_GIT` names, read from `client.ts`, so a new one cannot be given the 30 seconds
  unnoticed. The posts that take the lock and write nothing are listed there.
  `frontend/src/api/__tests__/client.test.ts` holds such writes, Commit and Save among them,
  to an answer that takes ten minutes, and a read and any other write to the deadline; a node
  save and each repair through its own call.
- **API client** (`frontend/src/api/__tests__/client.test.ts`,
  `frontend/src/api/__tests__/client.retry.test.ts`, `frontend/src/api/__tests__/client.contract.test.ts`,
  `frontend/src/api/__tests__/writesByKind.test.ts`): unit tests cover
  retry/backoff/abort semantics directly: a read retried, every write wrapper sent once
  (a utility save whose answer is lost sends one request and is reported as the
  transport's failure, with no conflict), a write given a retry policy or a keyed body
  outside `sendHeld` refused before it is sent, and a held keyed write kept on no
  answer, a 500 or an unreadable answer, refused while another key or other content under
  its key is held, and let go by an answer below 500; a scan fails for a transport (`fetch`, `XMLHttpRequest`,
  `sendBeacon`) outside the client (`api/client.ts`, `api/clientUpload.ts`) in the browser's code. The contract suite covers concrete
  endpoint families with shared fixtures from
  `frontend/src/testSupport/uiContractFixtures.ts` plus explicit request/response
  matrices for the remaining trust-boundary endpoints. The structured-input
  inference cases pin complete-default request shape, the 30-minute timeout,
  and explicit sampling passthrough. Generic transport,
  raw-stream, and caller-generic JSON helpers are tested at their transport
  boundary rather than pretending to know a concrete response schema.
- **Assistant split boundary** (`frontend/src/api/__tests__/assistant.test.ts`):
  malformed status/session/history matrices and every SSE variant prove that
  feature-local parsers reject invalid fields before typed return or callback;
  non-OK transport responses remain `ApiError`, parser failures do not.
- **`frontend/src/api/dispersion.ts`**
  (`frontend/src/api/__tests__/dispersion.test.ts`):
  `estimateGlmDispersion` request
  shape (including the `source` default and the 600s timeout matching
  `/train`), `runDispersionEstimate`'s poll-to-completion and
  poll-to-terminal-failure paths, abort mid-poll rejecting with
  `DOMException("AbortError")` after awaiting `cancelDispersion`,
  and a completed-without-value rejection.
- **`frontend/src/types/guards.ts` and `frontend/src/types/trainGuards.ts`**
  (`frontend/src/types/__tests__/guards.contract.test.ts`):
  contract tests exercising the parse functions against both valid and
  malformed payloads, asserting the exact thrown-error shape for the
  malformed cases and accepting the backend's null directory size.
- **`useNodeResultsStore`**:
  `frontend/src/__tests__/stores/useNodeResultsStore.test.ts` covers cache
  identity, including a literal collision under the removed digest, root-only
  ephemeral stripping, JSON normalisation and object-key-order equivalence,
  plus entry bounds, LRU/pinning, job completion, and frontier selection;
  `frontend/src/__tests__/stores/useNodeResultsStore.renderPurity.test.tsx`
  pins render-safe derived getters;
  `frontend/src/__tests__/stores/previewCache.test.ts` covers preview cache
  identity, the node-data epoch a preview records, and a re-stamp that leaves a replaced
  response's successor alone. The colocated `frontend/src/hooks/__tests__/useJobPolling.dedup.test.ts` and
  `frontend/src/hooks/__tests__/useJobPolling.progressThrottle.test.ts` cover the polling flow that writes
  those stores.
  `frontend/src/hooks/__tests__/useStaleConfigEstimate.sourceKey.test.ts` additionally
  drives the store directly (not through a hook) for its second
  describe block, pinning that `completeSolveJob`/`completeTrainJob` stamp
  the in-flight job's `source`/`structuralVersion` onto the cached result.
- **Pipeline settings store** (`frontend/src/__tests__/stores/useSettingsStore.test.ts`): a
  load filling the settings, automatic figures and path; a failed load keeping what the store
  had and recording the message; a save shown at once and replaced by the server's response;
  saves sent in order with only the latest one's outcome displayed; a failed save restoring
  the last confirmed settings and toasting; a load during a pending save waiting for that save
  instead of overwriting it; a load answered while a save is pending, or after a newer load,
  leaving the confirmed settings a failed save restores untouched; and a repeated save of a
  pending or confirmed value sending nothing.
- **`useSettingsStore`** (`frontend/src/stores/__tests__/useSettingsStore.addSource.test.ts`):
  covers the sanitize-then-dedup `addSource` path (asserting the
  discriminated `{ok, reason, key}` result for the empty and duplicate
  rejection cases, not just that state is unchanged) and the "reset to
  live if active source removed" behaviour.
- **`useToastStore`** (`frontend/src/stores/__tests__/useToastStore.test.ts`,
  `frontend/src/stores/__tests__/useToastStore.dedup.test.ts`): dedup-by-`(type,text)`, cap-at-10, and
  the counter-not-advancing-on-suppression invariant.
- **`useUIStore`** (`frontend/src/stores/__tests__/useUIStore.test.ts`): modal-mutual-exclusion (opening
  utility/constants/git/assistant closes the other three) and per-node selection-map
  helpers. `frontend/src/stores/__tests__/useGraphStore.dirtyDerivation.test.ts` pins the
  derived dirty flag (`serializeSnapshot`, `selectIsDirty` and the graph store's
  lifecycle) and that `useUIStore` holds no saved-snapshot state.
- **MLflow destination surface**
  (`frontend/src/components/__tests__/MlflowDestinationSelector.test.tsx`,
  `frontend/src/utils/__tests__/mlflowDestinations.test.ts`,
  `frontend/src/components/__tests__/MlflowSettingsModal.test.tsx`,
  `frontend/src/__tests__/stores/useSettingsStore.test.ts`): the three light
  states per remote from a mocked inventory including hover text and the
  disabled greyed state that opens the modal; a node without a choice staying
  on Local folder under any inventory with no "Use auto" control; explicit choice
  callbacks and Local folder removing the key; the resolved line, re-check, and gear; the availability
  helper's loading / package-missing / unconfigured-own-destination /
  amber-but-available cases; the modal's prefilled fields, the three
  Databricks block variants, per-remote tests posting the draft or the key,
  Save PUTting both fields then `invalidateMlflow()`, a `400` detail with
  nothing saved and no invalidation, and inputs locked while saving; the
  store fetching with `probe=true`, mapping package facts to `"error"`, and
  the dedup/queued-refetch guard. `frontend/src/components/__tests__/Toolbar.test.tsx`
  proves no MLflow chip renders and the modal still opens from the UI flag.
- **Chrome components**: `frontend/src/__tests__/components/ErrorBoundary.test.tsx`
  (root-level, under `frontend/src/__tests__/components/`; a lazily loaded results panel
  whose chunk the server answers 404 for offers "Haute has been updated" and a Reload that reloads the
  page, or "Reload without saving" with a save request while the canvas has unsaved changes, a Vite-reported preload failure does too, one the server did not answer for, or has now, says "Haute's server did not answer" with a Reload, Safari's failure naming no file asks for `/`, and an ordinary error with a similar
  message keeps "Try again"), `frontend/src/utils/__tests__/chunkLoadError.test.ts` (the
  predicate, the preload-failure listener and `chunkLoadUrl` for each browser's message),
  `frontend/src/api/__tests__/client.test.ts` (a fetch that rejects is "Haute's server could
  not be reached.", a 200 sign-in page and a gateway's 502, 503 or 504 page say that
  something answered in Haute's place, with a fallback given too, a 503 detail of Haute's
  is shown as it is, and a timeout says the server did not answer within its wait),
  `frontend/src/__tests__/App.integration.test.tsx` (a preview that got no answer says so
  and offers no "Ask the assistant to fix"), `frontend/src/__tests__/main.test.tsx`
  (Vite's preload failures are recorded at start),
  `frontend/src/utils/__tests__/suppressBrowserContextMenu.test.tsx` (a plain and a portalled
  surface lose the browser's menu until the listener is removed, an editor menu's handler
  still opens its menu, and text fields, text areas, code editors and links keep the
  browser's menu while a checkbox and an anchor with no address do not),
  `frontend/e2e/smoke.spec.ts` (in Chromium and Firefox, the editor's start installs it: a
  node opens its menu, the toolbar nothing, and the node name field the browser's), `frontend/e2e/rebuilt-frontend.spec.ts`
  (an aborted lazily loaded chunk offers a reload that reloads the page),
  `frontend/src/components/__tests__/ModalShell.test.tsx` and
  `frontend/src/components/__tests__/ModalShell.focusTrap.test.tsx` (focus trap and
  restore-on-close in particular; centred or top placement),
  `frontend/src/components/__tests__/Toast.test.tsx` (a sticky toast staying past the
  auto-dismiss while an ordinary one of its type goes),
  `frontend/src/components/__tests__/Tooltip.test.tsx`,
  `frontend/src/components/__tests__/ContextMenu.test.tsx`,
  `frontend/src/components/__tests__/NodeSearch.test.tsx`,
  `frontend/src/components/__tests__/Toolbar.test.tsx` (including the package-derived
  browser-version display, no status dots, the Pipeline button's "Offline" label and
  tooltips for `reconnecting`/`disconnected` but not `idle`/`connecting`, and the
  Submodel button's Dissolve label, tooltip and hidden-but-present inactive label),
  `frontend/src/haute-ui/__tests__/ToolbarControls.test.tsx` (`SaveCommit` without
  `onCommit` renders Save alone, and `disabled` disables both buttons; `ToolbarButton`
  passes its props through, merges its class names and hides its icon from assistive
  technology; `UndoRedo` and `ZoomInOut` call their handlers),
  `frontend/src/haute-ui/__tests__/tokens.test.ts` (every token the kit's stylesheets
  reference is declared in `index.css`, none of them uses a colour literal, and they keep
  the layout the toolbar, palette and side panel rely on: the 165px brand, stacked
  columns, full-width actions, equal-width filled buttons, the 180px palette column, the
  40px reveal strip, the 24px item icon, the 4px drag handle and the header's padding),
  `frontend/src/haute-ui/__tests__/SidePanel.test.tsx` (the header shows and closes;
  a left-hand panel's handle on its right edge, a drag right widening it;
  a drag reports its width once, when it ends, clamped to the minimum and maximum, and
  ends alike on a release outside the window, the window's blur and the panel's unmount,
  the cursor and text selection given back),
  `frontend/src/hooks/__tests__/useRefocusAfterMove.test.tsx` (the item noted as moved
  focused once the list is drawn again, nothing focused on a redraw with nothing moved,
  and `altArrowMove` along each axis, never past either end, other keys left alone),
  `frontend/src/hooks/__tests__/useCollapsedSet.test.ts` (each id toggled shut and open
  again), `frontend/src/stores/__tests__/useQuestionStore.test.ts` (one question at a
  time, a second answering the first no, the document adopted anew answering it no, and
  `confirmed` true for yes alone),
  `frontend/src/components/__tests__/QuestionDialog.test.tsx` (its title, text and list,
  Cancel and Escape answering no, the other way on, the reason focused and required, and
  the danger colour), `frontend/src/components/form/__tests__/panelControls.test.tsx`
  (a whole number's range and least as `readNumberDraft` refuses them, `LabelledRow`,
  `SelectRow` and `QuietAction`),
  `frontend/src/utils/__tests__/typedNumbers.test.ts` (both readings held to the case file
  the server's reader is held to), `frontend/src/components/form/__tests__/typedNumbersByHand.test.ts`
  (no browser code reads text as a number with the language's own parsing, nor draws the
  browser's own number input, but the named exceptions), and
  `frontend/src/haute-ui/__tests__/SidePanelHeader.test.tsx` (the header's title, icon,
  subtitle, actions and Close),
  `frontend/src/components/__tests__/Toolbar.addSource.test.tsx` (the add-source form's rejection UI:
  empty-name and duplicate-name error text, `aria-invalid`/
  `aria-describedby` wiring, the error clearing on next keystroke and on
  successful submission),
  `frontend/src/components/__tests__/PipelineSettingsModal.test.tsx` (the preview
  row-limit field's store write on commit and its refusal of a negative or non-numeric
  draft, and the chunk-rows field's refusal outside its bounds; each pipeline setting
  showing its automatic figure with the "Auto" marker or its set value with a reset that
  sends `null`, the Optimisation limit's "No limit" placeholder, a committed draft sending
  one key, an empty draft restoring automatic, an out-of-range or non-numeric draft refused
  in words and sending nothing, the Caching switch saving at each toggle and disabling Cache size while off,
  disabled fields until the load returns and the alert when it fails, and the file path; the inventory
  and clear controls without budget meters, limit variables or generation counts;
  one read on open and one per Refresh with ten minutes of fake time
  advanced on either side of the click so a poll would fail the test, the
  opening read and a Refresh's read each abandoned when the pane closes, a
  failed read reported beside the last good inventory;
  and for the node list: every node listed including one with nothing cached,
  the canvas's label with the id as fallback, a direct read never called
  "cached", a node that reads elsewhere carrying no size and naming that node,
  cached data belonging to no node of the pipeline, the unattributed-byte
  footnote, and one node request per read for the active source;
  `frontend/e2e/pipeline-settings.spec.ts` opens the pane in a 640px-high window and
  scrolls to the last inventory row, which must be wholly in view, with nothing in the
  inventory clipped),
  `frontend/src/panels/__tests__/GlobalConstantsPanel.test.tsx`,
  `frontend/src/__tests__/components/BreadcrumbBar.test.tsx` (root-level),
  `frontend/src/__tests__/components/KeyboardShortcuts.test.tsx` (root-level),
  `frontend/src/components/__tests__/BackgroundJobPolling.renderIsolation.test.tsx`
  (asserts the component
  itself never re-renders its own subtree — it exists purely to host the
  hook's side effects).
- **Save precondition**: `frontend/src/hooks/__tests__/usePipelineAPI.test.ts` proves the
  save payload carries the loaded `source_revision` as `base_revision` (`null` for a
  never-persisted document) and that a `409` whose detail starts with
  `stale_document_revision` leaves the graph dirty, marks the document unsynchronised, sets
  the sync banner, toasts the conflict, and keeps the request-facing revision ref unchanged,
  while any other `409` still surfaces the generic failure toast.
  `frontend/e2e/save-conflict.spec.ts` runs the two-page conflict against real routes: the
  stale save is rejected, the local edit survives until an explicit reload, and a fresh save
  succeeds afterwards.
- **Generic hooks**: `frontend/src/__tests__/hooks/useClickOutside.test.ts` + `frontend/src/__tests__/hooks/useClickOutside.refsAndNesting.test.tsx`,
  `frontend/src/hooks/__tests__/useDebouncedCallback.test.ts` (latest arguments and callback,
  per-call delay, flush result, cancel, stable object, drop or flush on unmount),
  `frontend/src/__tests__/hooks/useDragResize.test.ts`, `frontend/src/__tests__/hooks/useJobPolling.test.ts` (root-level, generic
  poller mechanics) plus the colocated dedup/progress-throttle variants and
  `frontend/src/hooks/__tests__/jobPollingController.test.ts` (controller
  mechanics, progress-aware backoff: at most 1s while the key advances, 5s
  while it holds, today's ramp without a key; and `waitForJob`: terminal
  resolution, abort in flight, deadline, poll errors, `onStatus` retirement),
  `frontend/src/__tests__/hooks/useBackgroundJobs.test.ts` (root-level, orchestration
  wiring, including an advancing training polled about once a second beside an
  optimiser that keeps its backoff), `frontend/src/__tests__/hooks/useWebSocketSync.test.ts` and
  `frontend/src/__tests__/hooks/useWebSocketSync.messageHandling.test.ts` (root-level — note
  `useWebSocketSync` itself is a graph-canvas hook, but its session-expiry
  interaction with `frontend/src/api/client.ts`'s
  `HAUTE_SESSION_EXPIRED_EVENT` is
  exercised here since that event is this component's contract),
  `frontend/src/hooks/__tests__/useStaleConfigEstimate.sourceKey.test.ts`
  (the `context.source`/
  `context.structuralVersion` half of the staleness key: a source or
  structural-version-only change re-triggers the estimate even with an
  unchanged `configHash`, a cached result missing either field reads as
  stale, and the effect's dependency array re-fires on `context.source`/
  `context.structuralVersion` changes alone).
- **Generic utils**: `frontend/src/utils/__tests__/relativeTime.test.ts` (the rule at
  each boundary: under and at a minute, an hour, a day and a week, a time ahead of the
  clock, the year shown only for another year, an invalid date),
  `frontend/src/__tests__/relativeTimeSurfaces.test.tsx` (one instant, given to each
  surface in its own form, ISO string or Unix seconds, reads the same in the git panel's
  rows, `CommitBreadcrumb`, the assistant's chat list, the Files panel, Explore's snapshot
  card and an Import's title, for a recent instant and one past a week),
  `frontend/src/utils/__tests__/formatValue.test.ts`,
  `frontend/src/utils/__tests__/color.test.ts`,
  `frontend/src/utils/__tests__/portableKey.test.ts` (browser-owned key behaviour
  intentionally independent of executable identity), plus root-level
  `frontend/src/__tests__/utils/formatBytes.test.ts` (`formatBytes` carrying 1,048,525 and
  1,048,575 bytes into `1.0 MB`, keeping 1,048,524 at `1023.9 KB`, and negative counts),
  `frontend/src/__tests__/utils/formatValue.test.ts` (`formatNumber` carrying 999,950 and
  999,999 into `1.00M`, keeping 999,949 at `999.9K`, and negatives) and
  `frontend/src/__tests__/utils/dtypeColors.test.ts`.

Additional leaf coverage:
`frontend/src/components/__tests__/ToggleButtonGroup.test.tsx` covers click and
Arrow/Home/End radio-group selection/focus behaviour, including disabled options that
neither a click nor the keys select;
`frontend/src/components/form/__tests__/CommittedTextField.test.tsx`,
`frontend/src/__tests__/components/form/ConfigCheckbox.test.tsx`,
`frontend/src/__tests__/components/form/EditorLabel.test.tsx` and
`frontend/src/components/form/__tests__/IconSelect.test.tsx` cover commit boundaries,
no-op blur, external-value draft reset, `ValidatedTextField`'s refused candidates, owner
refusals, commit errors and warnings, form-label/control semantics, and the icon select's
options, title and change.
`frontend/src/components/form/__tests__/SearchField.test.tsx` covers the search box's name and
placeholder, Clear only while it holds text, and Escape emptying it, prevented, but left
alone while it is empty.
`frontend/src/utils/__tests__/chartHelpers.test.ts` and
`frontend/src/utils/__tests__/formatTrace.test.ts` respectively pin numeric
ticks/formatting (including an axis's ticks formatted together: distinct labels
on a narrow range, today's labels where three significant figures already
differ) and trace substitutions/non-finite display.
`frontend/src/components/NodeTypeIcon.tsx`,
`frontend/src/components/form/index.ts`, and
`frontend/src/utils/mlflowOptimiser.ts` currently have no dedicated test file; the
icon/form files are simple presentation or re-export surfaces, while the optimiser
classifier is an uncovered pure helper.  `frontend/src/index.css` is pinned by
`frontend/src/__tests__/cssColorTokenization.test.ts` (design-token contract: no hex
outside `:root`, no dangling `var()` references, Tailwind-provided-token emission and
shadow guards).

Known gaps: `frontend/src/components/Toolbar.tsx`'s inline millisecond timing helper
(`formatTiming`) is explicitly verified by unit tests in
`frontend/src/components/__tests__/Toolbar.test.tsx`; its memory breakdown uses `formatBytes`.

**One helper per repeated concern** (`frontend/src/__tests__/lint/helperBans.test.ts` runs ESLint on probes). A response's `.json()` anywhere but `api/client.ts` and `api/transportErrors.ts` is refused, so no answer that is not Haute's reaches the screen in the parser's words; that no request leaves but through the client is `frontend/src/api/__tests__/writesByKind.test.ts`'s scan. Error text comes from `apiErrorMessage`, byte counts from
`formatBytes`/`formatByteSize`, durations in seconds from `formatDuration`, how long ago from
`relativeTime`, fixed decimals and `K`/`M` abbreviations from `formatFixed`/`formatNumber`,
sorted-key JSON from `canonicalJson`/`canonicalValue` (`utils/canonicalJson.ts`), calendar
days and times from `isDay`/`isTime`/`isDateTime` (`utils/isoDate.ts`), the job-status
vocabulary from `JOB_STATUS_VALUES` (`api/types.ts`), and the
non-array-object check from `isPlainObject`/`expectPlainObject` in `types/guards.ts`. Numbers
and dates follow the browser's locale: no `toLocale*String` or `Intl` formatter names one, so
one number reads alike on every surface; the Explore chart's `inherit` format is the exception,
matching the pivot cells' hand-written `en-GB` General format. ESLint's
`no-restricted-syntax` rejects a local function named `errorMessage`, `errorMsg`, `errorDetail`,
`requestErrorDetail`, `previewErrorDetail` or `gitErrorMessage` (declared or assigned, with no
exceptions; the tracing hook's `technicalDetail` is not error text but the raw detail its Technical
details disclosure shows whole), the
`e.detail || e.message` and `e instanceof Error ? e.message : ...` idioms, a local `formatBytes`/`formatMemory`/`formatSize`/`formatDuration`/
`formatElapsed`, a local function named `relativeTime`/`timeAgo`/`formatRelativeTime`, and a local
`isRecord`/`asRecord`/`isPlainRecord`/`isPlainObject`/`isObjectLiteral`, a local
`formatFixed`/`formatNumber`, `sortObjectKeys`/`canonical`/`canonicalize`/`stableValue`-style
canonical JSON, `isRealDate`/`isValidDate`/`isDay`, an array literal spelling out the job
statuses, and a literal locale passed to `toLocaleString` or an `Intl` formatter,
outside the owning modules. `utils/objectLiteral.ts`'s `isObjectLiteral` is the stricter check a
JSON config needs (a plain object literal, not a class instance); the Explore chart and pivot
configs, `utils/banding.ts` and the rating table utilities use it.
`frontend/src/__tests__/semanticColorTokenization.test.ts` enforces that live components obtain
fixed colour literals from `frontend/src/theme/colors.ts` instead of redeclaring them locally.

## Runtime response contracts

### Execution-strategy diagnostics

The `api/` and `types/guards.ts` boundary defines one execution-strategy type and parser.
Generated declarations and a standalone validator derived from the canonical Pydantic model own
required fields, literals, unions, scalar bounds, safe-integer limits, and collection sizes. The
handwritten parser retains version compatibility, status/strategy relationships, bounded
collection state/count relationships, calibration consistency, canonical ordering, stable error
presentation, and projection to the UI shape. Version 1 requires integer `schema_version=1`, `status`, `strategy`, `profile`, `boundedness`
(`bounded|unbounded|unknown`), `reason_code`, `detail_state`
(`available|unavailable|truncated`), and `boundaries`, `reasons`, and `provenance`. It accepts
optional blocking/remediation, cost, metric, and provenance item detail. Human messages and
remediation are capped at 512 characters, and strategy diagnostics must never carry plans,
frames, or user data.

Each bounded collection is parsed as exactly
`{state: available|unavailable|truncated, total_count: number|null, items: T[]}`. `available`
requires a non-negative integer `total_count === items.length`; `truncated` requires an integer
`total_count > items.length`; and `unavailable` requires `total_count === null` and an empty
array. Boundary/reason arrays may contain at most 32 items and provenance at most 128. The
top-level `detail_state` must equal the worst wrapper state under
`truncated` > `unavailable` > `available`.

The parser validates, but never repairs, those invariants. An over-cap array, inconsistent
state/count/items combination, inconsistent top-level `detail_state`, or non-canonical item
ordering throws a contract error; the browser must not perform its own truncation or present the
malformed prefix as server-authoritative detail. Boundary ordering is
`(topological_rank, node_id, operator, boundary_kind)`, where ranks come from the server's
canonical topological sort. Reason ordering is
`(topological_rank or max, node_id or '', reason_code, operator or '')`; provenance ordering is
`(column, origin_kind, source_node_id or '', source_column or '')`. Comparators use ascending
Unicode code-point order for those primary tuples. The parser accepts any relative order within
an equal-primary group and preserves identical duplicates; it does not reproduce or validate the
producer's Python-only canonical-JSON tie-break.

The parser enforces the authoritative mapping: `projected` and `schema-all-except` map to
`projected`; `full-width-admitted-eager` to `admitted_eager`;
`unprojected-streaming-boundary` and `materialisation-boundary` to `boundary`;
`full-width-conservative` to `warned`; and `not-planned` to
`not_planned`. The shared UI states are therefore `projected`, `boundary`, `admitted_eager`,
`warned`, and `not_planned`, plus a distinct diagnostic-unavailable render state. There is no
state for a refused run: the server raises its typed error before it reports a strategy, so a
refusal reaches the browser as the request's or the job's error, never as a diagnostic.
`warned` means the run completed under its full reserved memory envelope because the
group-by estimate was unavailable; it is rendered as a warning, never an error, and a
terminal memory-limit failure or a memory-pressure event on the same run takes precedence
over the warned strategy in every consumer.

The parser copies the additive `projection_cause` (node, operator, `input`/`node` kind,
rule, message, positive `total_count`, optional parent and operation) field by field, so
unknown fields inside it are dropped like any other additive field.

Consumers ignore unknown additive fields only within version 1. Missing or malformed required
fields and unknown version-1 enum values throw; a standalone diagnostic of an unsupported higher
version (`parseExecutionStrategyDiagnostic`) produces diagnostic unavailable. Inside execution
metrics the diagnostic is part of the shared execution-metrics contract, which pins version 1
(server and browser ship together), so a metrics payload carrying another version fails that
contract. Neither path is preserved as an unknown success status. Guard tests pin every mapping,
all schema-version paths, all wrapper/detail states, Unicode primary-tuple ordering, every
equal-primary permutation and duplicate retention, the 32/128 cap boundaries, over-cap rejection
without client truncation, additive
version-1 fields, and all other invalid payload paths. Feature panels import this shared type and
guard rather than creating local readers. Typed HTTP 422 contract errors retain their stable code
and named fields for accessible display, including `trace_correlation_unsupported` with
`node_id`, ordered `key_columns`/`dtypes` arrays capped at 16, and `reason_code`. The group-by
error additionally retains `remediation` and nullable `estimated_peak_bytes`/
`headroom_bytes`.

### Data I/O responses

`frontend/src/api/types.ts`, `client.ts`, and `types/guards.ts` own the
versioned capability, input-cache job/status, and output-write models.
Settings/cache stores key remote work by safe
identity digest and job id, not table spelling. Guard tests cover every union
leg, order retention, unknown versions, readiness/freshness separation,
error/redaction fields, and malformed-payload rejection.

## Modelling config panes

The observable behaviour is defined by
[frontend-modelling-optimiser-ui](../frontend-modelling-optimiser-ui/high-level.md#modelling-config-panes).
The following remain shared-infrastructure-owned:

- `frontend/src/stores/useUIStore.ts` owns a `ModellingPane` six-value union (`target`, `features`, `params`, `split`, `train`, `export`) plus
  `modellingPanes: Record<nodeId, pane>` and its immutable setter, following the existing Explore
  selection-memory pattern. It is browser UI state only and is not serialized into node config.
- `frontend/src/api/types.ts`, `frontend/src/types/trainGuards.ts`, and the train-progress type used by
  `frontend/src/stores/useNodeResultsStore.ts` share the backend's `train_loss_history` and
  `train_loss_history_truncated` status fields, which the server always sends.
  `parseTrainStatusResponse` requires both and parses every row through the same
  finite-number/required-iteration contract as completed `loss_history` and
  `validation_loss_history`; malformed or missing
  history throws, and no latest-loss reconstruction is invented. The store's type keeps them
  optional for the entries it makes itself.
- `frontend/src/stores/useNodeResultsStore.ts` keeps each active job's latest status/history
  snapshot unchanged and a bounded pair of distinct increasing iteration/elapsed samples for the
  browser-derived remaining-time estimate. A sample is usable only when iteration and elapsed time
  both increase and total iterations remain greater than the current iteration. Fewer than two
  samples, duplicate/stalled or non-monotonic progress, invalid/non-positive rates, terminal
  updates, and a new `startTrainJob` yield no estimate. Loss rows are never appended client-side;
  backend truncation remains authoritative and bounded.

`frontend/src/stores/useSettingsStore.ts` does not gain or remove a schema field: its section map is
generic. The modelling feature/MLflow/monotonic keys merely lose their consumers, and any
process-local entries become inert.

`frontend/src/stores/__tests__/useUIStore.test.ts` proves independent node memory.
`frontend/src/types/__tests__/guards.contract.test.ts` and
`frontend/src/api/__tests__/client.contract.test.ts` prove history/truncation retention, omission,
and strict malformed-row rejection.
`frontend/src/__tests__/stores/useNodeResultsStore.test.ts` proves latest-snapshot (not append)
semantics, every estimate show/hide case, terminal clearing, and reset on a replacement job for the
same node. Consumer ownership is recorded in `ownership.toml`.

## Recovery document ingestion

`frontend/src/types/pipelineDocument.ts` reads schema version 1 of
`haute.pipeline_editor_document`. Its structure is the generated `PipelineEditorDocument`
(the `editor-document` group, closed models throughout, so an unexpected or missing key, a
non-finite coordinate or an invalid span is a contract failure), loaded once with the first
document through one shared promise (`loadEditorDocumentValidators`), so
`parsePipelineEditorDocument` is asynchronous and live-sync frames keep their order. The
UI then adds what the canvas relies on (`editorDocumentFromContract`): unique recovery and
diagnostic ids, every edge and unresolved connection naming a node of its graph, each
submodel under its own definition id, a node's display position as a point, a submodel's
server-open ports as the editor's port shapes, and a global constant without a value or
split as one without the key. When adapting recovery graphs, every submodel node's id and label must
strictly equal its alias (`${PARSER}: submodel node <recovery_id> id must equal its alias` and `${PARSER}: submodel node <recovery_id> label must equal its alias`). Every node requires `function_name`, nullable
`default_input_name`, `source_handle_input_names`, and nullable `config_reference`; every edge
requires nullable `input_name` (ready executable edges are non-null); every submodel port
carries exactly `name`; capabilities carry the sorted reserved API-frame labels, which
the server checks. `adaptPipelineEditorDocument` clones configs and maps these values to transient
`_functionName`, `_defaultInputName`, `_sourceHandleInputNames`, `_configReference`,
and `_inputName` metadata alongside recovery presentation state.

`editorIdentities.ts` sends bounded prospective nodes to
`POST /api/pipeline/editor-identities`, requires response cardinality and order to exactly match
the request, sends `out__<name>` handles for occurrences and bare port names for drilled Input
boundaries, requires each returned source-handle map to cover exactly the requested handles, and enforces
ordinary-versus-multi-output default-identity nullability before attaching node and edge identities
immutably. Missing, reordered, malformed, semantically mismatched, or rejected identities throw
before callers commit graph or history state. No frontend
production module derives Python executable names or config references.

Raw canonical graphs entering an editable surface are resolved recursively and
atomically: the root is one identity scope, and each embedded submodel definition
is a separate scope. A definition scope adds a synthetic Input boundary whose
handles are its declared input-port names (the handle is the executable name, so
no identity map is kept), while child-node and child-edge
identities are attached normally. No partially resolved root or registry is
published. Conversely, every canonical graph request uses the shared recursive
projection that removes these editor-only fields before schema validation.

`frontend/src/stores/useDocumentStatusStore.ts` performs one atomic status transition and clones
all externally supplied arrays/objects. Its `capabilities` value is the shared UI admission fence;
components must not recreate status-to-capability policy locally. `documentReadOnlyReason()` is
the shared user-facing explanation for a blocked mutation/save: a live document-transport failure
names itself, a mutable-but-unsynchronised canvas names the pending on-disk change, and only a
genuinely non-mutable document blames unresolved load diagnostics. A request captures the
document's execution fence (`captureDocumentExecutionFence`: source file, execution generation,
load status, execute capability) and publishes only while `isDocumentExecutionFenceCurrent`;
`documentExecutionKey` is that fence with the graph's synchronisation as one string, a selector
that changes exactly when a running request's fence stops being current (a save, which advances
only the source revision, never changes it), which the optimiser auto range and the GLM
dispersion estimate scope their runs by. `systemFailure` is independent of
authored recovery diagnostics: setting it also marks the graph unsynchronised, while any newly
validated document atomically clears it. Reset leaves the editor without authority until a new
validated document arrives.
`usePipelineAPI.handleSave` sends `sourceRevisionRef.current` as `base_revision`; the ref holds
an empty string for a document that has never been persisted, which is sent as `null`. On a
`409` whose `detail` string begins with
`stale_document_revision:` it calls `setGraphSynchronized(false)`, sets the sync banner, toasts
the conflict, leaves the saved baseline untouched, and returns `false`.

`useWebSocketSync` validates version-1 editor-document frames with that same parser. It calls the
document-status transition before considering graph dirtiness; validated document nodes always
carry finite display positions, so external sync never generates layout and applies synchronously.
A dirty graph may reject snapshot replacement but cannot reject the status/capability fence. Any
current-source `parse_error` frame sets the sanitized system-failure state, clears the applied
document fingerprint, and prevents the retained graph from being treated as current; authored
recovery states are never delivered through that frame.
Recovery preview uses `api/client.ts`'s source/revision/target request and never serializes React Flow
recovery objects.

## Minimal repair transport

`api/client.ts` exposes one apply call per repair family, and there is no plan hash.
`fetchRepairOptions` asks `/api/pipeline/repair/options` which of Recover and Reset each
named unavailable node admits; `useRepairOptions` asks it, in one request for every node
an inspector shows, of the document's revision on show and again when the revision
changes or the user asks again after a failure. The removal call sends the root document source, current raw
revision, target source/recovery identity, and explicit `delete_config`; the
recovery call sends `action: reset | recover` and no deletion option to
`/api/pipeline/repair/recover/apply`. Runtime parsers reject unknown keys,
unexpected discriminators, unbounded/invalid patch entries, and a malformed
nested editor document. The response's bounded display diffs describe what the
server wrote; the browser never sends bytes. API errors preserve structured
repair detail for the confirmation UI. Recover responses additionally parse the
field-outcome report, completeness entries and previous configuration. Requests
never carry client-authored replacement source/config. `saveNodeScoped` posts one
node's proposed configuration to `/api/pipeline/node/save` and parses the
authoritative document. `useScopedNodeSave` sends each part of the node that is as the
saved baseline holds it with its saved form (`saved_code`, the code saved for its steps, also
as the config's `code`, or `saved_steps` for a node saved with unfinished steps, and
`saved_settings`), edited settings with the saved ones they began from
(`settings_edited_from`), and every other part without one
(`utils/documentRequest.savedFormsFor`).

## Recovery surfaces

Recovery has no draft dialog, draft transport, draft validators, or persistent
client recovery state. The single `PipelineRepairDialog` confirms all four
actions (remove, reset, recover, remove-connection) with one Apply click; there is no
preview step. Applying a recover stores the apply response's field
outcomes, completeness entries, previous configuration and bounded diffs in
`useRecoverySummaryStore`, keyed by the owning source file plus the target's
recovery id (ids repeat across documents) — transient session state, never
persisted. The node panel shows a dismissible summary for
the selected recovered node with retained/defaulted/needs-input/removed counts
and on-demand expanders for the field details, the previous configuration and
the source diff.

In a degraded document, a node whose server-derived `scoped_editable` flag is
true mounts its normal editor: ready nodes instead of the static JSON
inspector, and upstream-blocked nodes instead of the recovery inspector, with
their execution blockers reported alongside the editor rather than replacing
it. The panel offers a node-scoped save that posts the node's current
configuration through `saveNodeScoped`, adopts the returned authoritative
document, retains the target selection, and surfaces the document's remaining
completeness entries for that node. Scoped edits save one node at a time, coordinated for the App's lifetime by
`hooks/useScopedNodeSave.ts` so no guarantee dies with a panel unmount:
starting to edit a second node is refused while the first holds unsaved
scoped edits (the deadlocked two-dirty-node state is unreachable), every
scoped edit on any node is refused while a save is in flight, the saving
panel's editor freezes for the flight, and a late response is discarded
whenever the on-screen document identity (source file and revision) moved
after submission (`utils/scopedSaveGuards.ts`). Reloading the pipeline clears
the edited-node tracking.
Whole-graph mutation, save and undo fences
stay exactly as the capability model dictates; the scoped save never widens
them. Ready nodes that are not `scoped_editable` keep the static JSON
inspector in read-only documents.

The document adapter retains server-provided source/recovery identities and the
`scoped_editable` flag even for ready nodes. These remain transient metadata
and are stripped from normal graph saves.
Live undo/redo snapshots retain `_recoveryId` and `_sourceFile` for root and child
nodes, so reverting an edit preserves recovery targeting. Canonical save payloads
and dirty fingerprints continue to strip these server-owned identities.
The repair dialog loads only when a recovery action is opened. Its local
Suspense boundary leaves the mounted canvas intact; recovery does not increase
the initial JavaScript budget.
### Pipeline settings loading

The toolbar loads the pipeline settings modal on demand when Pipeline is opened. Its code
is excluded from the initial JavaScript bundle; its existing loading, error,
refresh and close behavior is unchanged once mounted. This follows the app's
existing local Suspense convention for user-opened dialogs.

### Profile recovery after document/store invalidation

The shared profile hook deduplicates only an outstanding request for the current
slot, data version and node-data store epoch. Resetting the shared store must let
a still-mounted consumer obtain that profile again, even when the persisted data
version is unchanged. A discarded response from an older document fence or epoch
cannot leave the consumer permanently marked as already requested, publish an old
job, or report an obsolete failure. Completed profiles and active jobs in the
shared store still suppress duplicate work; a recorded current failure still
requires the existing explicit retry. This preserves automatic pivot calculation
after saving presentation/configuration edits and returning to cached data.
