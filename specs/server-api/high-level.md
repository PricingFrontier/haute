# Server API — High-Level Specification

## Purpose

Haute's frontend is a React Flow canvas; this component is the FastAPI application that
backs it. It owns the app shell (lifespan, middleware, static SPA serving), the live
code-to-canvas sync channel (file watcher + WebSocket), the request/response contract every
route in the product speaks (Pydantic schemas, the typed error hierarchy, the sanitized-error
convention), and the two largest route families itself: pipeline CRUD/preview/trace/output and
file/schema browsing. Every other route module (Databricks, Explore, MLflow, modelling,
optimiser, submodel, git, JSON schema inference) is included into the same `FastAPI` app but owned by
its own component; this one is the substrate they all sit on.

It exists so that a pricing analyst editing a pipeline on the canvas gets sub-second preview
feedback, sees their `.py` file edits reflected live without a page reload, and never has a
raw Python traceback land in their browser. Most internal failures are sanitized; parse
diagnostics are deliberately returned/broadcast verbatim and may contain parser-authored
file context.

## Scope

In scope:
- The FastAPI app factory and its lifecycle: `haute.server` — lifespan startup/shutdown,
  middleware stack, static SPA serving, the `/ws/sync` live-sync WebSocket, and the
  filesystem watcher that drives it.
- Local HTTP/WebSocket protection (`haute._local_security`): trusted Host parsing,
  exact local-Origin checks, the HttpOnly-cookie bootstrap, and the per-process
  session token accepted through that cookie. URL/header token transport is unsupported.
- The shared Pydantic contract layer: `haute.schemas` (the cross-route request/response models;
  OUTPUT dry-run keeps two route-local models). JSON schema-inference and output routes consume the
  v2 input/output schema modules owned by [json-shredding](../json-shredding/high-level.md).
  Explore's shared models include dedicated pivot run/status/cancel and exact-member contracts.
  They distinguish a typed `cache_required` response from started/completed work and expose only
  a closed, versioned typed matrix rather than unvalidated result dictionaries.
- The typed exception hierarchy (`haute.errors`), structured logging setup
  (`haute._logging`), and the in-process pub/sub event bus (`haute._event_bus`) that
  decouples the file watcher from the WebSocket broadcaster.
- The canonical graph types (`haute._types`) that `schemas.py` re-exports at the API boundary.
- Route-layer shared helpers (`haute.routes._helpers`): path-traversal guards, the
  pipeline-name→path index, self-write tracking (watcher feedback-loop prevention), the
  WebSocket client registry and broadcast fan-out, and the on-disk sidecar (`.haute.json`)
  format.
- The pipeline routes (`haute.routes.pipeline`): list/get/save/preview/trace/output-write
  and output-destination preview, the pipeline settings (`GET`/`PATCH
  /api/pipeline-settings`, the per-clone `.haute/pipeline-settings.json`), their
  request-supersession and concurrency-limiting behaviour, and the transactional save
  service (`haute.routes._save_pipeline`).
- The file-browsing and schema-inspection routes (`haute.routes.files`), the utility-script
  CRUD routes (`haute.routes.utility`), and the OUTPUT-node dry-run HTTP workflow
  (`haute.routes.output_assemble`), which consumes the shared assembler.

Out of scope (owned by neighbouring components, included as routers but not described here):
- Pipeline execution itself — `execute_graph`, `execute_trace`, `write_data_output`, admission
  control, memory budgets — see [execution-engine](../execution-engine/high-level.md). This
  component only validates the HTTP boundary and translates execution exceptions to status
  codes.

Interactive preview and trace are dispatched to the execution engine's warm isolated
worker pool. Their HTTP deadline is destructive for the worker, not merely a response
deadline: after a 504 the timed-out computation no longer consumes CPU or memory.
Same-key supersession likewise kills obsolete work before the replacement is admitted
to that affinity slot. OUTPUT dry-runs and the optimiser input estimate use the warm pool;
API Input table builds, output
writes, and Explore materialisation use killable one-shot workers under the same
admitted native-memory policy. Irreversible file/cache publication remains
parent-owned; a transactional database or lakehouse sink necessarily performs its
native commit in the worker.
- Long-running job polling (training, optimiser solves, Explore materialisation, frontier
  auto-range) — see [background-jobs](../background-jobs/high-level.md). The response
  *shapes* for those jobs (`TrainResponse`, `OptimiserStatusResponse`, `ExploreStatusResponse`,
  etc.) are available through the stable `haute.schemas` surface, while cohesive private
  domain modules may own their definitions. The job-runner mechanics are a separate component.
- `routes/git.py` and all git domain logic — see
  [git-integration](../git-integration/high-level.md). This component defines the `Git*`
  Pydantic schemas (git-integration returns them directly) and exposes `pause_watcher()` /
  `watcher_is_paused()` so haute-initiated git operations can suspend the file watcher.
- `routes/explore.py` and Explore materialisation — see
  [explore-eda](../explore-eda/high-level.md).
- `routes/databricks.py` — see [databricks-io](../databricks-io/high-level.md).
- `routes/json_cache.py` — see [caching](../caching/high-level.md); its schema and
  shredding dependencies are owned by [json-shredding](../json-shredding/high-level.md).
- `routes/mlflow.py`, `routes/modelling.py`, `routes/optimiser.py`, and
  `routes/submodel.py` — see
  [mlflow-model-registry](../mlflow-model-registry/high-level.md),
  [modelling](../modelling/high-level.md), [optimiser](../optimiser/high-level.md), and
  [submodels](../submodels/high-level.md), respectively.
- `routes/assistant.py` and the assistant agent loop/providers/tools — see
  [assistant](../assistant/high-level.md). This component defines the `Assistant*` schemas in
  `schemas.py` and provides the save service, event bus, self-write tracking, and
  `save_lock` that component's mutation tools call.
- The preview/execution cache and graph-fingerprint machinery consumed by the pipeline
  routes — see [caching](../caching/high-level.md).
- Everything the browser does with these responses — see
  [frontend-shared](../frontend-shared/high-level.md).
- Generated pipeline `.py` source and the config-file layout `SavePipelineService` writes —
  see [pipeline-config](../pipeline-config/high-level.md) and [codegen](../codegen/high-level.md).
- The project context every request runs in (`haute._project_context`) — see
  [pipeline-config](../pipeline-config/high-level.md); path sandboxing primitives —
  see [sandbox-security](../sandbox-security/high-level.md).
- The shared node-type dispatch registry and column-contract lookup
  (`haute._registry`, `haute._contracts`) — see
  [pipeline-config](../pipeline-config/high-level.md),
  [execution-engine](../execution-engine/high-level.md), and [codegen](../codegen/high-level.md).

## Behaviour

**App lifecycle.** On startup the app configures structured logging, loads the project's
`.env`, reaps only stale ownership-marked children of the two
registered optimiser artifact roots, primes the pipeline-name→path index (so the first HTTP
request doesn't pay for a full filesystem discovery + parse), and starts the background file
watcher as an `asyncio.Task`. It writes nothing under the installed `haute` package, whose
bytecode Python's own source-timestamp check keeps current. Shutdown cancels the watcher
task and awaits it, then cancels every background job and waits a bounded time for each to
stop before ending the worker processes.

Stopping the server (Ctrl+C, or a request to end its process) lets requests under way finish,
so a Save or a Push is not cut short. A sign-in that waits for a person is not such work: the
moment the server is told to stop, Haute stops waiting for it, or the analyst would wait out
its five minutes at a terminal that does not answer. That holds for each sign-in Haute waits
for: Azure DevOps' page, Git's own window and the database's page, in the editor and in the
underwriter app.

If the built
frontend (`src/haute/static/`) is present and complete (`index.html` **and** `assets/` both
exist — a partial build is treated as absent, not served broken), every unmatched `GET` falls
through to the SPA `index.html`. In dev mode Vite proxies `/api` and `/ws` while preserving
the browser's Host authority, so the backend never opens a separate cross-origin API surface.

**Middleware stack.** Starlette prepends each middleware registration, so runtime
outer-to-inner order is trusted-host validation → local-session-token and Origin validation →
request-ID/timing/exception logging → route in both dev and built-SPA modes. Host/auth
rejections therefore occur before request-ID middleware and have no
`x-request-id` header. `POST /api/session/bootstrap` requires an explicit Origin whose
scheme/loopback authority/effective port exactly match Host, and returns only an HttpOnly,
SameSite=Strict cookie plus `{ok:true}` under no-store headers. Other `/api/*` requests require
that cookie; an absent Origin is allowed only with a valid existing cookie.
`OPTIONS` still requires a trusted Origin but bypasses the token check. WebSocket
handshakes always require an explicit matching Origin plus cookie credential and close
with code 1008 on rejection. `HAUTE_DISABLE_LOCAL_SESSION_AUTH` bypasses only the session cookie: an Origin that is sent must
still be trusted.
An inbound `x-request-id` is retained only when it is a 1–64 character ASCII token matching
`[A-Za-z0-9][A-Za-z0-9._:-]*`; missing or invalid values are replaced with a generated ID.
Rejected values are logged only by bounded reason and numeric length, never by their bytes.

**Live sync.** A pricing analyst can edit a pipeline's `.py` file directly in an IDE while
the canvas is open. A background watcher (debounced 300ms) detects the change, recovers
only the affected pipeline(s) into editor documents, and publishes a
`pipeline.document.update` (or, for a document that cannot be loaded at all, a
`parse.error`) event on an in-process event bus; a subscriber wired at import time turns
that into a WebSocket frame broadcast to every connected canvas. A socket's first frame is
`{"type": "sync_connection", "connection_id": ...}`, the id the server gave that connection,
which the canvas sends with its saves. The canvas can also
request a targeted resync over the same socket by sending
`{"type": "resync", "source_file": ..., "document_schema_version": 1,
"document_fingerprint": ...}`; the server replies only to that client, and skips the
reply entirely if the client's document fingerprint already matches (no redundant
payload).

A git action that rewrites the files runs with the watcher paused, so the watcher never sees
its changes. Such actions are a branch switch, Start a branch, Create & Move, a restore,
Catch up, Spin off a copy, and an archive or delete of the current branch. Once the action
has answered, the server invalidates the name→path index, then publishes every discovered
pipeline's document and the form's change, as the watcher would for an edit. Every open
canvas follows a git action as it follows an IDE edit.

Edits the server itself makes are tagged as self-writes, each with the bytes it commits (or
as a deletion), so they never round-trip back through the watcher as a phantom external
edit: a save's source, module, config and `.haute.json` sidecar writes, and the stale config
files it retires, publish nothing through the watcher. Instead the save route publishes the
saved document once, with its fingerprint, to every other connected canvas, and returns the
fingerprint to the saver. Each socket is told its own connection id when it opens; a save
that names its tab's connection id leaves that one socket out of the broadcast, provided the
socket belongs to the same authorised session as the save (the same platform user when
hosted), so a canvas never receives an echo of its own save while every other tab of the
pipeline learns of it. A change to a submodel module a pipeline imports for a registration,
`from modules import <name>` (the `modules/<name>.py` beside that pipeline, wherever the
configured pipeline sits: at the project root or in `rating/`), re-parses only the
pipelines importing that file, whether it was added, edited or deleted; any other `.py`
file that is not a pipeline publishes nothing. A pipeline whose imports or
registrations the parser refuses is left out of that module-dependency index with a warning,
rather than breaking it for every pipeline. A change to a `config/*.json` file re-parses every discovered pipeline (a
config change can affect any pipeline that reads it). Direct pipeline `.py` additions,
modifications, and deletions invalidate the name→path index; module/config-only batches do
not. Startup priming, watcher invalidation, successful save invalidation, and a git action
that rewrites the files are the index's lifecycle mutation points. The module-dependency index scans under its own build lock and
publishes only when the pipeline-index generation it observed is still current, so
invalidation does not block on the AST scan and an in-flight rebuild cannot overwrite it. A
failed debounced batch is retried at most three times with exponential backoff; after that
the watcher isolates each change once, processes healthy entries, and logs and drops only
the still-failing entries instead of poisoning future batches or creating an unbounded retry
chain.

The watcher's filter names what live sync reads: `.py` files, JSON files (`config/*.json`
and `.haute.json` sidecars among them), `haute.toml`, and any file in the workbench's form
folder. Haute's own folders (`.haute_cache`, `.haute`) and the folders the watcher library
already leaves out (`.git`, `.venv`, `__pycache__`, `node_modules` and its other defaults) are
never reported, so a cache write of thousands of part files, an output written as CSV or
Parquet, or a data folder's files start no batch. A batch's routing and its document loads
run in a worker thread, one batch at a time; the event loop publishes the batch's events once
the thread has finished. A newer batch arriving while one runs waits for it: the running
batch's events are still published, never dropped or reprocessed. The preview route computes
its supersession key in a worker thread, as trace does, since the key hashes the preamble's
utility files.

**Pipeline CRUD, preview, trace, and output publication.** `GET /api/pipelines` lists every
discovered pipeline with `ready`, `degraded`, or `source_only` load status. The editor-facing
`GET /api/pipeline` and `GET /api/pipeline/{name}` routes return a versioned editor document,
not the canonical runtime graph, and name that document's fingerprint — the same SHA-256
live-sync frames carry — in the `x-haute-document-fingerprint` response header, so the
canvas's first resync after loading can skip an unchanged document; the node-scoped save
and the repair-apply routes name the fingerprint of the document they return in the same
header: readable authored failures are HTTP 200 responses carrying
structured diagnostics, element availability, explicit capabilities, and a raw-artifact
revision. The unnamed route selects the first discovered document with authored content
without skipping a broken document in favour of a later healthy one. It returns an empty
ready document only when the project genuinely has no authored pipeline content. Discovery,
permission, transport, and unreadable-source failures remain ordinary HTTP failures.
Recovery nodes deliberately do not have the canonical `GraphNode` wire shape, and recovery
documents are rejected by graph-consuming request models.
Every editor-document node carries server-owned function, default-input,
source-handle, and optional config-reference identities; every ready edge carries
its resolved executable input name. Recovery edges retain the field but may use
`null` when an unavailable source prevents resolution. Capabilities include the
sorted reserved API-input frame-label set. Prospective browser-created or renamed
nodes use the bounded, side-effect-free `POST /api/pipeline/editor-identities`
contract. Submodel and drilled Input requests carry an exact handle-to-public-label
map so the server, rather than the browser, derives their executable names. The
response preserves request order and never reads or writes project state. The request may
also carry the document's naming context, and it then stops being pure: its verdict is a
function of the request and of the project's saved utility files, which it reads (and only
those) to resolve `utility.<module>` star imports, from where the executor imports them. The
naming context is the whole graph, in the representation save receives, with the request's
nodes applied. The response then lists the name violations (executable names and support
code) that remain in it (`violations`), as the document carries them. A `reserved_input` or
`support_input` violation whose input a request input's frame or a submodel's public input
port names carries that setting as its `binding`: `{kind: "frame", node_id, handle,
submodel}` (the request input, its frame's source handle, and the definition it sits in or
`null`) or `{kind: "submodel_input", submodel, port}` (the definition and the port's name);
every other violation's `binding` is `null`. The editor that set the name matches its
violations by `binding`, never by parsing the message. Utility files reach the
disk only through the utility routes, and save, preview and the deployed scorer read the same
files, so the editor and save judge one set of utility contents.

A file whose names break the codegen specification's executable-name rule in a way the
parser can build a graph from (anything but a structural collision; expression-parsing)
loads as a ready document listing them in `name_violations`, each with its kind, name,
message and the nodes taking part (a submodel child names its definition). The document is
editable (`can_mutate`), but while the list is non-empty `can_save`, `can_execute` and
`can_preview` are false, and the server refuses save and execution with the same message:
save through `validate_graph`, and every route that runs a browser graph through
`flatten_executable_graph`, which refuses a graph with a violation before flattening it. Renames use the
ordinary rename path, and the browser revalidates through the identity request until the list
is empty.
`POST /api/pipeline/save` is the single write path for a pipeline's `.py` source, its
per-node config JSON sidecars, and its `.haute.json` position sidecar — described in detail
below. Before changing an existing named document, Save and submodel create/dissolve reread
its current on-disk editor state under the shared save lock and reject a non-ready document
before staging bytes, regardless of the client-posted graph. `POST /api/pipeline/preview`
runs the graph up to one node and returns its schema,
sample rows, per-node timing/memory, and the columns of every ancestor it ran (a submodel
occurrence, which the executor only knows by its flattened internals, is reported under its
own id with one entry per output port keyed like the edges that leave it, `out__<port>`);
`POST /api/pipeline/trace` follows one row's values
through every node it passed through and returns typed correlation omissions plus generation
provenance; `POST /api/pipeline/write-output` explicitly materialises a
`dataOutput` node, with `overwrite=false` by default. A pre-existing destination returns
409 before graph execution; `POST /api/pipeline/output-destination` runs the same safe
destination resolution without executing the graph or touching the target. Preview and trace
are keyed on (graph fingerprint, source, node, row/column selectors): a newer request for the
*same* key supersedes the older request and terminates and joins its active worker before the
replacement starts, so same-key workers never overlap. A *different* key runs independently,
bounded by a small per-operation concurrency semaphore. Preview, trace, and output-write
enforce the pipeline settings' pipeline time limit (30 minutes unless set) as their
response timeout. Production dispatches all three
to killable worker processes under admitted native memory growth limits. Timeout, request
cancellation, or supersession terminates and joins the exact worker before the route releases
admission or returns; there is no late graph computation. For file outputs, the worker may
create and validate only a parent-selected private staging artifact, while the parent alone
publishes it to the final destination. Transactional database/lakehouse sinks commit in the
isolated worker because their native transaction is the publication boundary. An explicitly
selected development compatibility mode may retain cooperative thread execution, but it is
never a silent fallback when process isolation cannot start.

Editor documents carry `source_revision`, a deterministic digest over raw parent/child
source bytes, every referenced node-config file, and every participating `.haute.json`
sidecar, including role-qualified missing-file sentinels. The digest therefore remains
available when canonical parsing or JSON decoding fails. Explicit Save returns the newly
committed revision and the saved document's fingerprint. A save whose `active_source` is not
one of its `sources` is refused with HTTP 422 before any file is staged. Submodel create and dissolve use the current revision as an optimistic
precondition, return it unchanged, and perform no persistence, so a stale transform cannot
be applied over a newer document.

**File browsing and schema inspection.** `GET /api/files` lists a directory for the file
picker; when its `extensions` query is omitted, the effective readable extensions come from
the installed I/O registry. Directory items omit file size in the backend model and therefore
serialize it as `null`; file items carry their byte size. Item paths and `dir` are
project-relative with forward slashes on every OS, since the picker's path is saved into
node configs that Linux CI and deployed containers read. `GET /api/schema` reads a data file's
column schema, a 5-row preview, and (for parquet) an exact row count or (for JSONL) an estimated
one, without loading the whole file. XML is decoded through the API-input structured-record
normaliser and returns an exact row count; invalid or unsafe XML returns 400. Given a Data
Input's `format` and `arguments`, it reads the file with that format's scanner and those
arguments (the `schema` argument aside, since the schema is what is detected), so a CSV's
separator shapes the columns; reader settings the scanner cannot take return 400.
`GET /api/model-file` inspects a model file in the project for the Model Scoring editor
(family, recorded task, features, offset and the contract it scores under) by loading it
and binding its contract exactly as scoring does; a file scoring would refuse returns 400
with the scoring error, and a path outside the project is refused as for every runtime
input.

**Project files.** `/api/project-files` lists, takes, downloads and deletes the files the
toolbar's Pipeline files and Local files panels show, in two places
([pipeline-config](../pipeline-config/high-level.md)). The pipeline place is the pipeline
folder's `files/`: it is versioned, so a file written or deleted there is recorded at once as
a save on the ledger, and a file larger than 100 MiB, or one `.gitignore` would ignore, is
refused. Without git, or in a project that is not a repository, the place refuses every
listing and write, saying which, rather than promise a history it cannot keep. The local place is the project root's `files/`, the same name kept
outside the pipeline folder: its `data/` takes and deletes files and its `outputs/` only
downloads. Neither local folder is versioned, and a hosted app refuses files there
because its disk does not survive a restart
([hosted-project-storage](../hosted-project-storage/high-level.md)). Every operation refuses
a path that leaves its place, names a dot-file or `__pycache__`, or passes through a link. A
file is written whole: it streams to a staging file in the project's ignored `.haute/`, never
beside its target, and appears in one rename, never
replacing a file unless the request names the revision it replaces, and never one that
changed since. Nothing interlocks a replace with a run already reading the file; on Windows
such a replace fails while the file is open, and the panel re-runs previews after one
succeeds. Downloads are attachments, never served inline.
`GET /api/io-capabilities` exposes provider groups, the Polars I/O
format registry (read/write capability, modes, accepted arguments, missing optional engines),
and cache/materialisation capabilities so the dataInput/dataOutput node editors never
hard-code format knowledge. `/api/input-cache/*` owns shared snapshot build, progress,
cancellation, status, and clear operations for file, database, lakehouse, and Databricks
inputs.

`/api/node-data/*` reports and builds the data a consumer node reads. A request names the
consumer node; the data-point resolver maps it to a point and column demand. `point` reports
the point, its kind, its state for that consumer's demand (a fresh snapshot lacking demanded
columns is `partial`), data version, row count, size, and for a node output the generation's
column set, retention (`pinned` or `automatic`), and any running build with its progress.
`run` builds a node-output point as a pinned, full-width snapshot in an isolated worker under
the `node_snapshot` profile, with the existing admission, memory budget, cancellation, and job
failure envelope. A run for the identity a running build is producing joins that build; a run
for the same slot under a different signature supersedes the running build, and the new build
waits for the superseded worker to stop before it is admitted; simultaneous identical requests
start one build; a build publishes under the signature of the inputs it actually read, including
input snapshots it prepared; a non-refresh run on a point already current
for every column pins it and completes as cached; `refresh` rebuilds a current point. A
snapshot-backed Data Input or an API-input table point is never built here: `run` answers
`delegated` naming the input-cache build route, and a direct-Parquet
Data Input completes as cached because it reads its file directly. `clear` cancels a running
build of the slot, waits for it to stop, and removes every signature's snapshot and the slot's
pin, while any
generation still leased elsewhere retires when released, and any stored analysis of the point
is removed. Invalid consumer wiring returns 400 `node_data_point_invalid`.

`profile` reports the data profile — per-column statistics and the overview summary — of the
point's current data version. A point that is not current asks to be cached; a stored profile
of exactly that data version is returned immediately; a running profile of the same data is
joined; otherwise a profile job runs the computation in an isolated worker under the
`explore_analysis` profile while the request's parent holds the point's lease, and the result
is stored by data version, so a refreshed, rewritten, or widened point is always profiled
again and never serves the previous data's profile. Short analyses that answer inside a
request (banding statistics, rating levels, pivot members) run under the same admission and
memory controls, are memoised per data version, and are cancelled when the client
disconnects.

**Utility scripts.** `GET/POST/PUT/DELETE /api/utility[/{module}]` manage Python files under
the project's `utility/` directory — reusable helpers a pipeline's preamble imports via
`from utility.<module> import *`. Every write is AST-syntax-checked before landing on disk;
a syntax error is rejected with a line-numbered message, never written half-valid. Create
also refuses a module name that is a Python hard keyword (`from utility.class import *` cannot
be written) or a Windows device name (`CON`, `NUL`, `COM1`), with HTTP 400, and one equal to an
existing module's ignoring case (HTTP 409), on every platform whatever its file system allows,
so a checkout made on Linux still works on Windows and macOS. Create and
update also parse every project pipeline that mentions `utility` twice, with its support code
read as it is and with the module holding the new content, and refuse (HTTP 400, nothing
written) any name violation the edit adds (codegen "Names cannot collide with support code"),
naming the pipeline and the colliding node; a pipeline that does not parse is skipped, since
it fails on its own.

A utility file is written as every other project file is. The write is staged beside its
target and renamed into place, so a reader (a trace hashing `utility/**/*.py`, a preview
worker importing `utility.*`) sees the old file or the new one, never part of either; it takes
its turn with saves, uploads and branch switches under the project write lock; and it is
captured on the save ledger, answering the same capture fields as every project write. Each
file has a revision, its size and modification time as a project file's is: a read returns
it, and an update or delete must send the revision it was made against, so a file changed
since (another editor's save, an edit outside Haute) is refused with HTTP 412 and left as it
is. A write returns the file's content and revision as its ledger capture left them: the
capture runs the project's git hooks, which may rewrite the file (a formatter's pre-commit
hook), and the editor is handed what they left. A create refuses a file that appeared meanwhile with 409. The
`utility/` folder must itself resolve inside the project: when it is a link or junction (or
sits below one) that leads outside, every utility route refuses with HTTP 403 before it lists,
reads, writes or deletes anything, and each file must also resolve inside the folder.

**OUTPUT assembly dry-run.** `POST /api/output-assemble/dry-run` lets the OUTPUT node editor
preview the assembled JSON response from an *in-progress, unsaved* field→path mapping: it
validates the mapping shape independently of any data, swaps it into the target node's
in-memory config (never touching disk), runs the graph up to that node, and returns the
rendered document. The assembly algorithm itself (schema-determined cyclic-core detection,
surgical cut, prefix-nested serialisation) lives in `_output_assembler.py` and is shared with
the deploy-time render path. Admission refusal uses the same structured 507 payload as the
other execution routes. Production runs the graph and render in a killable worker with the
parent's admitted memory headroom; a timeout or disconnected request terminates and joins the
worker before releasing admission, so no dry-run continues invisibly after a 504.

**Structured-cache and Explore publication.** Explicit JSON/JSONL/XML cache builds and Explore
materialisation execute in one-shot killable workers under admitted native memory limits. The
parent chooses the exact staging generation before launch, validates the returned manifest and
source identity, and performs the atomic pointer/directory publication only while the request
or latest-wins job still owns publication rights. Timeout, cancellation, supersession, worker
crash, and malformed manifests remove only that known private staging path and never replace a
previous valid generation. No child process mutates parent-owned job state or process-local
caches.

**Execution diagnostics and public contract errors.** Execution-consuming endpoints expose
the bounded version-1 strategy diagnostic DTO: canonical, capped collections describe
boundaries, reasons, and provenance without frames, plans, or user data. The shared
public-error adapter is a closed set mapped to synchronous HTTP 422 and background-job
`contract_error`: `ApiInputSchemaError`, `PreambleError`, `ContractResolutionError`,
`GroupByExecutionUnsupportedError`,
`TraceCorrelationUnsupportedError`, `RatingExtremaUndefinedError`,
`RatingFactorMissingError`, `RatingFactorDtypeContractError`,
`LiveSwitchScenarioError`, `NodeConfigError`, `OutputNestingKeyError`,
`InputPreparationError`, and `InputFileError`. The one
exception to the uniform mapping is `InputPreparationError` with reason code
`memory_limited`: automatic input preparation is the single public contract error that can
report memory exhaustion, so it maps to background-job `memory_limited` with error code
`memory_limit` and HTTP status 507; a synchronous route answers that same 507 rather than
the uniform 422. A worker that raises a public contract error returns it
in its closed outcome envelope together with that terminal reason, so the supervising parent
records `memory_limited` rather than flattening it to `contract_error`. Every payload
preserves the
exception's stable code and named safe fields; malformed or unsupported diagnostic versions
become diagnostic-unavailable rather than a fabricated success.

**Step rendering.** `POST /api/pipeline/polars-steps/render` accepts a step list
and its input names and returns either the rendered code with each step's line range or
the failing step index and message. Both outcomes are ordinary responses, so a half-built
step list shows as an editor message rather than a network error; only a malformed
request is a transport error. The endpoint reads and writes no project state and runs no
authored code, so the code text never waits on a snippet.

**Free-code columns.** `POST /api/pipeline/polars-steps/free-code-columns` takes the same
step list with the node id and the columns the editor knows for each input (and for a
frame-mode surface's `df`), and returns, for each Free code step, the columns of `df`
after it: the rendered steps up to that one run as node code over empty frames of those
columns and only the resulting schema is read, or the entry says in one line why it could
not be resolved. The editor asks for them after a successful render of a list that has a
Free code step. Because this runs authored code, it runs where previews do: in the
isolated interactive preview worker under the preview memory budget, with a short
deadline (`FREE_CODE_COLUMNS_TIMEOUT_SECONDS`, 5 seconds, since the frames are empty) and
one running request per node, a newer one stopping an older one. A snippet that never
finishes has its worker stopped and replaced at the deadline, and every Free code step of
that request reports that the code did not finish in time; a worker that runs out of
memory or stops otherwise is reported the same way, never as an error. One request
resolves every Free code step of the list, so one snippet that does not finish leaves the
earlier ones unresolved for that request too. In the thread execution mode (a development
fallback) the deadline bounds the response but cannot stop the snippet's thread. The
steps themselves read no rows; Free code that reads a file itself does so on each
resolution, as it does in a preview.

**Saving global constants.** The editor document carries the pipeline's global constants
and their load error, and the request graph carries the constants back. Save writes
`config/global_constants.json` whenever the graph has constants and removes it, with the
constructor keyword and the bindings, when none remain. The document revision covers the file
through the same captured read the document's constants come from, so a save from a document
loaded before another writer changed the file is refused as stale. The file's load state comes
from disk, never from the request: while the declared file fails to load, save neither rewrites
nor deletes it, keeps the keyword and the bindings, skips the checks against the unavailable
definitions, and refuses a request that carries constants. Save refuses (HTTP 400) a node named
`global_constants`, a preamble or node code that binds the name, and a code read of an
undefined constant, and warns for each split constant missing a value for one of the
pipeline's sources.

## Design rationale

- **One stable schema surface, one shared error hierarchy.** Nearly every route in the product —
  including the ones owned by other components — imports its Pydantic models from
  `schemas.py`, which may re-export cohesive private domain modules, and raises through
  `errors.py`'s `HauteError` family. The execution-diagnostic and Explore-chart pilots, and the
  response models of each converted module group (`RESPONSE_CONTRACT_GROUPS` in
  `scripts/generate_api_contracts.py`), and the request bodies of each request group
  (`REQUEST_CONTRACT_GROUPS`), generate reviewed browser declarations and standalone
  validators from their canonical Pydantic models. Every response the browser parses is one of
  them, checked by its generated validator; hand-written browser code keeps only the
  cross-field rules the UI relies on and the shapes it gives a field the server leaves open
  (a trace step's calculation, the training diagnostics' rows). A node's config is typed by
  its node type: the generated `NodeData` is a union tagged by `nodeType` whose branch types
  `config` with that node type's config model
  ([pipeline config](../pipeline-config/low-level.md)), so a response carrying a config whose
  keys, types or enumerated values its model refuses fails the browser's validator (the
  generated schema carries the model's shape; the engine's value rules, such as a banding
  boundary, are the server's alone). The server holds every graph it answers with to the
  models first: a parsed graph passed them at parse, and a route that transforms a request
  graph checks it. The editor document's recovery nodes keep an open config, since a node is
  unavailable precisely when its config does not load.
  A single `except HauteError` at any boundary catches the
  entire product's domain-error surface (with the documented exceptions — the OUTPUT
  dry-run request/response models are route-local, and resource-exhaustion
  and deadline errors deliberately extend stdlib bases instead, so existing `except
  MemoryError` / `except TimeoutError` handlers keep working).
- **Every failure in words, once.** `haute._failure_answers` puts a failure into words for the
  editor's server, the underwriter app, a job's outcome and the command line alike. A failure
  Haute names is said in the same words at every edge: memory however it ran out, a file the
  operating system refused (held open, read-only, a full disk, a path too long), the quote
  store's database refusing a statement or losing its connection, a node's own failure, and
  Haute's own refusals. A failure nothing names is answered "Haute hit a failure it does not
  recognise (incident <id>) …" with the id; the real exception — which can embed absolute
  filesystem paths, OS error strings, or git stderr — is recorded under the id with its
  traceback, never returned. No answer is a bare 500, a traceback or "check the server
  logs", which an analyst on a hosted editor cannot read. Contrast with explicitly surfaced
  domain subclasses such as `ConfigError`, `ContractMismatchError`, and
  `SchemaMismatchError`, whose hand-authored messages are safe to return. A failure of the
  pipeline's own code or data (a Polars error) is the user's to fix too: the routes and jobs
  that run the pipeline report it as a preview shows it at the node, Polars' message without
  the plan it appends, whose scans print the cache's absolute paths.
  `HauteError` ancestry alone is not a safety marker: plain
  `GitError` can wrap raw stderr and is deliberately sanitized.
- **Event bus, not a direct watcher→WebSocket call.** The file watcher publishes typed
  events; it has no reference to the WebSocket client set. This keeps the watcher unit-
  testable in isolation and lets other subscribers (metrics, audit, future features) hang off
  the same stream without editing the watcher.
- **Supersession over raw cancellation.** A naive "cancel the previous preview when a new one
  arrives" would race: the previous request's cleanup and the new request's start can
  interleave. `SupersessionCoordinator` serialises this with a generation counter and an
  `asyncio.Condition`, guaranteeing at most one active worker per key and that a superseded
  waiter never starts running — the alternative (semaphore-only limiting) does not, by
  itself, prevent stale results winning a race with fresh ones.
- **Transactional core, post-commit cleanup.** Generated code, config JSON sidecars, the
  parent position sidecar, managed child position/ownership sidecars, and
  requested submodel source-plus-sidecar deletions form the rollback-covered
  transaction: previous bytes are snapshotted (or a file is recorded as new) before mutation,
  and a failure restores/deletes every touched path best-effort before re-raising. A file that
  already holds the bytes the save commits is not written, so its modification time stays (an
  editor, a sync client or a watcher on the folder would read a rewrite as an edit), and
  rollback leaves it alone; it is still one of the save's files, for the ledger's capture. Stale-config
  deletion and git-ledger capture occur only after that transaction succeeds and are not
  rolled back. A stale file that cannot be removed then leaves the save answered as saved,
  with a warning naming the file; the save's record keeps it, and the next save of the
  pipeline removes it and captures the removal. Typed git failures become response warnings because the filesystem save is
  already durable; an unexpected non-`GitError` still propagates. API-input cache mirroring is
  independently idempotent/best-effort: failures are logged and partial cache state is left
  for a later save to repair, outside `_TouchedFile` rollback.
- **Generated child ownership is durable but never inferred.** A GUI-created
  submodel sidecar records its canonical `managed_parent`. Save preserves that
  marker and child positions only when the existing sidecar already names the
  same parent, or when explicit Save derives a brand-new definition from the
  difference between the persisted and submitted registries and its source and
  sidecar both pass no-clobber. The graph schema contains no request-controlled
  ownership field, and parsing or saving a hand-authored child never creates
  the marker. Creation requires the derived module output to be absent, with a
  case-insensitive preflight returning `409` before any write.
- **Self-write tracking instead of debounce-only.** The file watcher's 300ms debounce alone
  cannot distinguish a server-originated write from a user's IDE edit that happens to land in
  the same window. Every write the server makes is registered by absolute path and committed content just
  before the rename (deletions register a deletion marker); the watcher consumes (and clears)
  that registration only while the file still holds the registered content, so an external
  write that lands on the same path before the flush is broadcast rather than mistaken for
  the server's own write. This closes the feedback loop precisely, rather than by a timing
  heuristic that could either miss a genuine external edit (window too wide) or re-broadcast
  the server's own write (window too narrow).
- **Saves name the revision they were based on.** A save prepared against an older on-disk
  document is rejected with a `409` `stale_document_revision` conflict before any artifact
  changes; the client keeps its unsaved work and must reload before saving again. There is
  no unconditional overwrite and no automatic retry.
- **Path allowlisting at multiple layers.** The sandbox's one containment check,
  `contained_path`, guards every path a request supplies; `SavePipelineService._validate_output_rel_path` separately allowlists *codegen
  output* paths (only the declared main file or `modules/<name>.py`, no traversal, no
  Windows-reserved device names, casefold-collision-checked) because codegen output paths
  come from a different trust boundary (generated strings, not direct user path input) and
  need a narrower allowlist than general file browsing. The one file Save adds beside them is
  an empty `<pipeline_dir>/modules/__init__.py`, written in the folder of an allowlisted
  module path when it has none and never overwritten, so the pipeline's
  `from modules import ...` resolves to that regular package rather than to another
  `modules` folder on `sys.path`.

## Assistant plan authority

The server exposes the assistant application service inside the running
process; it adds no headless or serverless mutation API. GUI saves and
assistant applies share the same process-wide save lock, transactional
`SavePipelineService`, self-write marking, document-update broadcast and Git
ledger capture.

`SavePipelineService.validate_graph(...)` is the public, no-write validation
entry point used by both `save(...)` and assistant dry-run. It performs the
same singleton, data-I/O, declared-config-key, Edge Join role/key/topology,
sanitized-name, API-input and path validation that can be decided without staging
files, including the sidecar paths the save would write (`_collect_node_configs_recursive`:
a Windows reserved device name such as `CON.json`, or two paths one file ignoring case). A Quote Input table labelled like another node is refused there, naming the table, the
Quote Input and the node, because a parameter of that name would read both and the saved
file would not reload. It rejects any edge out of a node type that has no output
(`haute._types.SINK_ONLY_NODE_TYPES`: Quote Response, Data Output, Explore, Model
Training and Optimisation), and it runs codegen's executable-name check
(`haute.codegen.check_executable_names`, the codegen specification's naming rule), so
two names equal ignoring case, a reserved or built-in node name, or a reserved node input
fails here, every violation listed, rather than at codegen. Edge Join validation uses the canonical backend join validators, not a
save- or assistant-specific approximation. Save invokes it before any write,
so the validation paths cannot drift.

Assistant message requests carry only the session id and user message. Graph
authoring has no browser confirmation object or plan-ready stream event:
application does not execute the graph or materialise a configured output.
The provider invokes a server-owned exact plan hash after dry-run. Plan records
are bounded process state; restart invalidates them safely and the assistant
must dry-run again.

The bounded semantic diff carries complete category counts, an explicit
truncation flag, and a complete semantic-diff digest. Exact post-save
verification compares that digest, so the wire-size bound cannot hide an
unrelated committed change.

Every assistant saved-state response identifies the project revision it
describes. Stale, changed or already-applied plans fail before
`SavePipelineService.save_graph_transactionally(...)` is invoked.

## Interactions

- **[execution-engine](../execution-engine/high-level.md)** — `routes/pipeline.py` and
  `routes/output_assemble.py` call `execute_graph`, `execute_trace`, `write_data_output`, and the
  execution-admission/context APIs directly; the routes consume the shared registry/contract
  dispatch and canonical `_types.py` graph models used by the executor.
- **[background-jobs](../background-jobs/high-level.md)** — job-status response shapes
  (`TrainStatusResponse`, `OptimiserStatusResponse`, `ExploreStatusResponse`,
  `OptimiserFrontierAutoRangeStatusResponse`,
  `DispersionEstimateStatusResponse`) are defined in `schemas.py`; the polling/job-
  runner mechanics live in that component's own routers.
- **[git-integration](../git-integration/high-level.md)** — every `Git*` schema
  (`GitWorkingBranchResponse`, `GitCommitResponse`, `GitGraphResponse`, etc.) is defined in
  `schemas.py` and returned directly by that component's routes; `_save_pipeline.py` calls
  `haute._git.commit_save` to capture each successful save in the clone's ledger; the file
  watcher's `pause_watcher()` / `watcher_is_paused()` contract (`routes/_helpers.py`) lets
  haute-initiated git operations suspend live-sync for their duration.
- **[explore-eda](../explore-eda/high-level.md)** and
  **[databricks-io](../databricks-io/high-level.md)** own routers included into the same app;
  [caching](../caching/high-level.md) owns the included `routes/json_cache.py` router, which
  consumes [json-shredding](../json-shredding/high-level.md)'s schema/shred modules.
- **[caching](../caching/high-level.md)** — `routes/pipeline.py` reads `_preview_cache` and
  `graph_fingerprint` to key supersession.
- **[assistant](../assistant/high-level.md)** — owns `routes/assistant.py`, included into the same
  app; its `Assistant*` request/response/SSE-event models live in `schemas.py`; its mutation
  tools run `SavePipelineService` under the shared `save_lock`, mark self-writes, and publish
  `pipeline.document.update` on the shared event bus so assistant edits broadcast over
  `/ws/sync` exactly like external edits, tagged with an assistant `origin`; its undo
  route saves an earlier commit forward through the same service.
- **[codegen](../codegen/high-level.md)** — `SavePipelineService._write_code` calls
  `graph_to_code` / `graph_to_code_multi` and therefore depends on the shared registry
  between codegen and the executor.
- **[pipeline-config](../pipeline-config/high-level.md)** — `_save_pipeline.py` calls
  `collect_node_configs` / `config_path_for_node` to decide which config JSON sidecars a
  save writes, and owns the on-disk config layout under `<pipeline>/config/`.
- **[sandbox-security](../sandbox-security/high-level.md)** — the current project's root
  anchors the `/pipeline/read-json` route, and `contained_path` is the containment check
  behind every request path.
- **[frontend-shared](../frontend-shared/high-level.md)** — the sole consumer of every
  schema and route this component (and the routers it hosts) exposes; the WebSocket resync
  protocol and browser call to `/api/session/bootstrap` are frontend-facing contracts owned
  here. `_serve_index_html` serves the static shell verbatim and never injects a credential.

## Failure model

This codebase prefers loud failure over silent fallbacks, and the server layer's job is to
turn that loudness into a well-typed HTTP response rather than a raw traceback. Services
speak no HTTP: they refuse a request with a domain error naming the reason (a conflict,
something not found or expired, data that cannot answer), and the application handlers
answer it, the same way for every route; a background job records the same status and
detail, and the assistant shows the same message.

- **Explicitly mapped domain errors** carry a hand-authored message (and, for
  `HauteError`, optional structured `**context`) that the relevant route treats as safe to
  surface: save-time `ConfigError` → 400; output dry-run `ConfigError` /
  `ContractMismatchError` → 422; trace `ContractMismatchError` → 422; and preview
  `ContractMismatchError` / `SchemaMismatchError` failures, and a `ParseError` a preview
  meets while it flattens the graph or runs it, are embedded in `NodeResult.error` so the
  canvas can show them in-situ rather than as a banner.
- **A graph the user can fix is answered as one.** A graph the browser sent that the
  flattener or the save refuses (`ParseError`: a name collision, an undeclared handle) is
  answered 400 with the refusal's message by every route that takes a graph, through one
  application handler, except the preview: it shows the refusal on the node, where a file
  loaded with colliding names is read. A trace that fails in a node's own code (a syntax error, a missing
  column) is answered 422 naming the node with the failure's message, as a preview shows it
  on the node. A trace the data or the graph cannot answer as asked is refused by the
  refusal's type: 409 when the clicked row has changed since its preview, 400 for a row or
  target the trace cannot take, 404 for a target the graph lacks; the wording is free to
  change, in a thread or out of a worker alike. JSON schema inference's `ApiInputSchemaError` uses a direct 422 body
  with a `type` discriminator, while preview/write execution uses the stable public-contract
  payload under `detail`; `OutputMappingSchemaError` uses FastAPI's
  `{"detail": <message>}` 422 envelope.
- **Error families are translated once, at the application edge.** `RequestFailureMiddleware`
  (`routes/_error_handlers.py`, installed by `install_failure_answers` on the editor's server
  and the underwriter app) answers what any route raises through the failure answers: a
  public contract error with its stable payload, a memory refusal or overrun with 507, a
  `ParseError` with 400, a `GitError` through the git mapping, a refusal with its own status.
  Routes raise Haute's refusals, never an HTTP type. A route keeps an `except` clause only
  where it maps an error differently from its family (the explicit mappings above, the
  trace's refusals), and route code never catches `Exception` merely to log it and answer
  500 (`tests/test_failure_boundaries.py`).
- **Everything else** — any exception nothing names — is answered with
  `error_code: "unexpected_failure"`, words and an incident id, its error class and
  traceback logged under the id, with the request ID. No response exposes a traceback;
  outer trusted-host and session middleware rejections bypass request-ID middleware
  entirely.
- **Resource limits** surface as their own status codes rather than a generic 500:
  `ExecutionAdmissionError` / `ExecutionMemoryLimitExceededError` → 507 from any synchronous
  route, through the one memory-limit mapping; a superseded request →
  `SupersededRequestError` → 409, a superseded preview or trace naming itself with
  `error_code: "request_superseded"`; a timed-out isolated operation → 504. Production heavy-route
  workers are terminated and joined before the terminal response or job transition. Parent
  cleanup then removes the exact private staging artifact, and admission is released only after
  both worker termination and cleanup have completed.
- **Requests are bounded.** Every free string a request body carries (a name, an id, a
  path, code), and every list and mapping in it, has a size limit, as does a utility
  module named in a path, so an over-long value is refused with HTTP 422 before anything
  acts on it, never failing later as a server error. The pipeline graph and the
  workbench form a request carries are checked as the files that hold them are. Every project-relative path a
  response names, a save's `file` and each pipeline summary's included, uses forward
  slashes on every platform.
- **Path-safety violations** (`contained_path`, the save-time output-path allowlist,
  runtime-input-path validation) return 400 for malformed input (null bytes, empty codegen
  paths, traversal segments) and 403 for a resolved path that escapes its allowed root —
  never a 500, since these are user-input-shaped failures, not internal ones.
- **Save has a transactional write stage**: a propagated failure during code/config/sidecar
  writes or requested module deletion rolls back every tracked target before the exception
  propagates. Best-effort API cache mirroring is deliberately excluded. Stale-config cleanup
  (deleting config files
  the new graph no longer references) is deliberately *not* part of the transaction — it only
  runs after every write has succeeded, because those deletions are non-recoverable; a
  removal that fails, or never got the chance to run, stays in the save's record and is made
  by the next save of the pipeline.
- **A save's progress and outcome are on disk.** A save writes a record of itself under
  `.haute/saves/records/` before it replaces its first file: its operation, the revision it
  replaces, and every file it will write or remove. The record is marked committed once the
  files are written and parsed back, and from then the save answers as committed whatever its
  removals and capture do; it is removed once the removals are made and captured. Each
  committed save that names an operation leaves a receipt under `.haute/saves/receipts/`, the
  newest 256 kept, so a repeat of it is answered with its answer after a restart too. A record
  names what the pipeline's code files hold while it is the checkout's (what each held before
  the save or was being written, then what the save left in it once it commits), and is
  settled when the server starts, and before the next save of its pipeline, only while they
  hold it, since its removals and capture are that code's: a save on another branch, however
  much history the two share, or on a branch made again under an old name, neither finishes
  one, which could remove a file that branch needs, nor replaces it, and the record waits for
  its code to be checked out again. A pipeline file's records change in one write, so a save
  that rolls back leaves the ones it found. One naming no code (written before records named
  theirs) is settled where the project is. A committed one
  has its removals finished, its capture made and its receipt written; one that never
  committed, left by a server that died part-way or a rollback that failed, has its staging
  files removed, so no Commit takes them, and is reported on the pipeline's document as a
  warning naming its files until a save of the pipeline lands. It reports the mix of two
  saves; it does not put the earlier document back, which would need the earlier bytes kept
  on disk and a rule for a file edited since.
- **Write serialization is process-local, not optimistic concurrency.** The
  shared `asyncio.Lock` prevents interleaving only inside one server process.
  Routes that accept `base_revision` must compare it under that lock before
  mutation; a mismatch returns `409`. Multiple Uvicorn worker processes remain
  outside the lock contract.
- **The event bus isolates handler failures**: a raising subscriber is logged
  (`event_bus_handler_failed`, with the handler's qualname) and the remaining subscribers
  still receive the event — the file watcher's own operation is never blocked by a
  misbehaving downstream consumer.
- **The file watcher is crash-resilient**: an unexpected exception in the watch loop is
  logged and the loop restarts after a short delay (`_watcher_forever`); a failure inside one
  debounced flush retries the same batch at most three times with exponential backoff. After
  the retry cap it isolates the batch into single-change attempts, processes healthy changes,
  and logs and drops each still-failing event. A later event for that path is eligible again;
  no poisoned batch is retained and no unbounded retry chain is scheduled.
- **WebSocket sends never block the broadcaster indefinitely**: each client send has a hard
  1-second timeout; a stalled client is force-closed and dropped from the client set rather
  than stalling the fan-out to every other connected canvas. A broadcast drops a client only
  then, or when its send raises; the canvas reconnects. The timeout is wall clock, so a server
  starved of CPU for longer than it can drop a live but slow client too; concurrent
  broadcasts and disconnects never drop a client on their own.

**One project per app.** The application is built for a project:
`server.create_app(context)` takes the `ProjectContext` the server serves
([pipeline-config](../pipeline-config/high-level.md), "Project context"), and its
outermost middleware (`ProjectContextMiddleware`) installs it for every HTTP request,
websocket and the lifespan, whatever the working directory or the caller's context, so
an app built for project A serves A after a test or a user changes directory to project
B. There is no module-level app. `haute serve` resolves the project once from the
directory it is run in and refuses to start outside a Haute project (no `haute.toml`, or
no git repository above it), printing the resolver's message; it starts uvicorn on the
factory `haute.server:create_app_from_environment` with the resolved root in
`HAUTE_PROJECT_ROOT`, because uvicorn builds the app in its own process, and the factory
refuses to build one without it. The pipeline folder is the context's, read from the
project's `haute.toml` when used (the folder of `[project].pipeline`, or the root when it
names none); a malformed or unreadable `haute.toml`, a `[project]` that is not a table, or
a `pipeline` value that is not a path string raises `ConfigError` there. Process-wide caches
that hold a project's files (the pipeline index and the module-dependency map) are kept
with the root they were built for and rebuilt for any other. Job threads start in a copy
of the starting request's context (`context_thread`), and every worker request carries
the project (see [pipeline-config](../pipeline-config/high-level.md)).

## Pipeline recovery, preview, and live-sync contract

**Supported hand-editing scope.** The `.py` file is the source of truth and may be edited
outside Haute. The editor supports hand edits to node bodies and to the preamble. A file that is
valid Python loads per node: a node whose body, decorator or sidecar no longer resolves becomes an
unavailable (or blocked) recovery node while the rest of the canvas stays loaded, and the remove,
reset and recover actions repair it. A file that is not valid Python has no canvas. Its editor
document is `source_only`, carrying the Python syntax error's location with the remediation to open
the source there in an editor and correct it; the editor shows that parse error and the current
source, never a recovered or earlier canvas. Every syntax error Python raises is reported this way,
an indentation error too (a tab among spaces, a space too far or too few): where Python gives no end
for the error, or one before its start, its location ends where it starts (CGEN-08). There is no
textual recovery of syntax-invalid source.
A file that is not UTF-8 is not valid Python either, since Python refuses to compile it: its
document is `source_only` with a `source_encoding_invalid` diagnostic at the first byte that
cannot be decoded, naming the byte, with the remediation to save the file as UTF-8. A registered
submodel file that is not UTF-8 makes its definition unavailable with the same message, and an
editor sidecar that is not UTF-8 is corrupt. No load decodes with replacement characters, so no
save can write them over the author's bytes.
The same `source_only` document contains an unexpected recovery defect, with an incident id.

Editor loads are conservation-oriented. Every top-level authored node decorator is discovered before
support is checked; unknown types and duplicate identities remain editor-only recovery elements.
Connection declarations that do not resolve to one unique pair remain typed unresolved structures,
and invalid submodel definitions make only their occurrences unavailable. Diagnostics and downstream
blocking paths are deterministic and bounded. Strict parser, execution, deploy, save, trace, and job
boundaries continue to accept canonical graphs only.

An eligible node in a degraded document is previewed through a server-owned recovery-preview request.
The client supplies source identity, raw-artifact revision, target recovery id, source selection, and
preview limits—not a graph. The server rereads the document, rejects revision drift, proves the full
ancestor closure ready, rebuilds and validates a canonical closure, then delegates to the ordinary
preview execution service. Other execution and persistence capabilities remain fenced.

WebSocket sync publishes versioned `pipeline_document_update` frames for ready, degraded, and
source-only states. Status, capabilities, diagnostics, source identity, and revision are authoritative
even when a dirty client retains its local graph. Sidecar changes are dependency events. A source-only
update replaces the canvas with the parse-error view; no earlier canvas stays visible, and a dirty
local graph stays in the client, fenced and hidden, until a renderable document arrives. If the editor document itself cannot
be read or built, the server sends a `parse_error` holding that failure's answer (its words,
or an incident under which the exception is logged); that frame carries only document transport failure — authored errors always
arrive as degraded or source-only documents. A change on disk to a file of the workbench's form
folder is announced as `workbench_form_changed`, naming the folder; the workbench reads
it again. A change of the project's checked-out branch, or of the working branch the clone
records, is announced as `git_branch_changed`, whoever made it: a git route once it has
answered, another tab, or a checkout in a terminal, which the server sees on the git
directory's HEAD although it may change no file. Each tab reads its git readiness again.

## Minimal transactional pipeline repair

Structured repair includes `Remove unavailable node` and the explicit update/reset
actions defined in [node recovery actions](node-recovery-actions.md). Removal is not a
recovery-graph Save and does not accept source bytes, source spans, replacement
graphs, or migration instructions from the client. Each action is one confirmed
apply request naming the current document by source file and raw-artifact
revision, the target recovery node and, for removal, the explicit config-deletion
choice; there is no dry-run preview or plan hash. Under the shared save lock the
server reloads recovery state, rejects a stale revision, resolves the target,
computes the plan itself and applies it through the existing atomic
staged-write/rollback machinery, then returns the authoritative editor document
with the touched-artifact manifest and bounded human-readable patches of what it
changed. Removal removes only the selected
decorator/function block, standalone explicit connection declarations that
reference it, and its position entry. A referenced config JSON file is
retained unless the request explicitly asks for its deletion. A
shared config, config path overlapping a pipeline source/position artifact,
duplicate authored identity, ambiguous span, mixed connection chain, authored
content sharing a connection's removal line, or downstream function parameter
naming the node rejects the repair without a write; a parameter refusal names each
consumer function and parameter, so the author removes those consumers first. Post-write
recovery/conservation verification must succeed;
strict parsing transitions the document to ready when no independent problem
remains, while an unrelated diagnosed failure may leave it degraded.

No migration registry, `Upgrade node` action, automatic load-time rewrite, or
guessed legacy version exists in this scope. Problems without a safe
remove-only plan continue through raw source/config inspection.
