# Frontend Graph Canvas — Low-Level Specification

Authored configuration dictionaries retain every user key through request
serialization, undo/redo cloning and dirty-state fingerprints. In particular,
`__proto__`, `constructor`, and underscore-prefixed column names are own data
properties, never prototype setters or editor metadata inside config payloads.
Changing only such a field must change the persisted fingerprint.
For a Polars config carrying `steps`, `code` is derived from those steps, so it is
omitted from dirty fingerprints (also inside definitions), as is the node data's
`editor` state, which the server derives beside the config. Request payloads and history
snapshots still retain both.
An atomic graph commit with an unchanged authored fingerprint updates live state
without pushing history or clearing redo; this includes generated step-code refreshes.

## Module map

| File | Responsibility |
| --- | --- |
| `frontend/src/App.tsx` | `FlowEditor` — the canvas composition boundary: wires `<ReactFlow>` event props to interaction hooks, derives and renders the transient edge-join candidate, owns local selection/context-menu/dialog state, picks the active preview pane, adapts the shared Submodel creation policy, owns the Instance toolbar handler and the Submodel button's Dissolve mode (a lone selected submodel occurrence routes the button to `handleDissolveSubmodel`, one request at a time), and gates Save/Commit on git working-branch status (`saveProject`, the git flows' save before a milestone, a move, a switch or an identity retry: while the workbench is enabled, the form store's unsaved or uncaptured edits through a lazy import, then the workbench's tables fetched afresh, refusing with a toast when that fails, then the graph-commit fence, then the workbench nodes' connections held to those tables at once (`holdConnections`), then the pipeline). Reads the workbench's status once and removes each Workbench Input's and Workbench Output's connections to tables the form no longer has through `useWorkbenchConnections`, and hosts the workbench's view ([workbench](../workbench/low-level.md)): while `useWorkbenchStore.activeView` is the workbench's, the pipeline region (`data-testid="pipeline-view"`) is invisible and inert, the shortcut hook is disabled, Ctrl/Cmd+Enter is off, React Flow's delete and pan keys are null, the canvas's floating menus close on leaving, the lazy `WorkbenchToolbar` replaces `Toolbar` and the lazy `WorkbenchView` covers the region, given `resolveWorkbenchGraph` (the whole document, through `documentGraphPayload`) to price the workbench's sample on; while the workbench is enabled, the palette column ends with `ViewSwitcher`. Exports `App`, which mounts `FlowEditor` inside `ReactFlowProvider`. |
| `frontend/src/hooks/useGraphCommitController.ts` | The single state authority for selected-node config and label commits: assigns per-node request generations, captures the graph/document identity fence, resolves prospective node/API-frame identities, invokes the pure preflight planner, and applies one graph transaction, an undo step, only while the request still owns that fence. Holds each request input's pending draft while its identities resolve and publishes it (`pendingNodeData`), so the editor builds every edit on the last one accepted. `settleEdits` is the one barrier every save waits on, of the pipeline or of one node: it commits every open panel draft (`commitOpenDrafts`) and then waits for every pending commit. |
| `frontend/src/utils/nodeUpdatePlan.ts` | Pure selected-node update planner: reconciles API-frame handles, migrates dependent mappings (a free-code original on an `edges` surface, a Transform or an External File, gains an `input_mapping` binding; a stepped original on one has its `source`/`join`/`concat` input references rewritten in place through `polarsStepInputs.ts` and never gains one), checks post-update input-name collisions, and returns either a complete root-graph/submodel candidate or a typed rejection without mutating the store. The candidate's definitions are the ones it was given, the same object: the plan reads them and never writes them. `frontend/src/utils/__tests__/nodeUpdatePlan.steps.test.ts` covers the stepped rewrite and its collision rejection; `nodeUpdatePlan.test.ts` the binding a coded Transform or External File gains. |
| `frontend/src/nodes/PipelineNode.tsx` | Renders every known non-submodel node type at full detail regardless of zoom, plus the edge-join marker variant, and delegates unknown `nodeType` values to `UnavailablePipelineNode`; computes source/target `Handle` sets, including multi-frame api-input handles (row-mounted through the shared `FramePortRows` component) and edge-join geometry-dependent handle placement; each ordinary card uses one shared default port row with optional `inputs`/target content on the left and its node/output name plus optional source handle on the right; edge-join handles retain their specialised quiet treatment; owns api-input instance-name suppression and the zero-frame "No emitted frames" state. |
| `frontend/src/nodes/nodeCanvasStyle.tsx` | `deriveNodeCanvasFlags` and `NodeTraceValuePill` — shared derivation of selection border, trace/hover-dimmed opacity (`0.25`), trace/change focus shadow (`_traceFocused` / `_changeFocused`), comparison diff shadow/outline (`_diffStatus`), and active `_traceValue` pill across the pipeline, submodel, and submodel-port node renderers. |
| `frontend/src/nodes/FramePortRows.tsx` | Shared full-detail port-row primitives used by API Input, ordinary Pipeline nodes, the parent Submodel card, and drilled Input/Output boundary cards. `FramePortRows` owns common named-port typography, truncation/title behavior, row-relative source/target handle placement, and the mirrored origin semicircle class/accent for each direction. `DefaultInputPort` owns the canonical target handle and exact muted `inputs` label so it can compose into an ordinary node's shared row; `DefaultInputPortRow` wraps the same content for input-only boundary cards. `FramePortRows` takes its card's `nodeId` and reports the row under the pointer, read on every pointer move, through `useUIStore.setHoveredFramePort` (node id, row direction, handle id): the pointer over a row's name, padding or handle reports that row; on a first row shared with a `DefaultInputPort`, anywhere left of the row's name (the socket, its label, the space up to the name and the row's padding around them) reports none, the name's element being only as wide as its text so that its left edge is where the name starts; over the gap between rows it keeps the row last reported; and leaving the rows clears it. `useTracing` narrows the hover highlight to that handle's edges while the reported node is the hovered node. |
| `frontend/src/nodes/submodelDefinitions.ts` | `SubmodelDefinitionsProvider` and `useSubmodelDefinitions`: the definitions a canvas draws its occurrences from, the provided ones (each comparison canvas gives its own version's) or else the document's (FEG-09). |
| `frontend/src/nodes/SubmodelNode.tsx` | Resolves occurrences through `config.definition_id` and the definitions of the canvas it is drawn on (`useSubmodelDefinitions`), applies `deriveNodeCanvasFlags` and `NodeTraceValuePill` so submodel cards draw diff rings, trace/change focus rings, dimmed opacity, selection borders, and trace values, then titles the standard accent header with the mutable occurrence name in 13px semibold primary-foreground text beside the package icon (no type label and no pill), followed by one visible generic `inputs` target plus labelled `out__<name>` rows (an output the server has not named yet, one just connected, is drawn without its row and handle until it is, never by throwing), a registry-derived accessible child count, and a visible invalid-definition alert. The generic target shares the first output row or falls back to a standalone row. Non-interactive `in__<name>` anchors are co-located beneath it so canonical parent edges retain their named persisted handles without presenting multiple main-canvas input sockets. |
| `frontend/src/nodes/SubmodelPortNode.tsx` | Renders one composite Input or Output boundary card inside a drilled submodel using `deriveNodeCanvasFlags` and `NodeTraceValuePill` (selection border, trace/hover dimming, focus and diff rings, and trace value). Both headers use the same right-pointing arrow while their handles retain their graph semantics. Input turns its ordered declared ports, including unrouted ports, into shared source-handle rows and has no creation row; Output renders one shared default-input row and never lists exported frames. |
| `frontend/src/panels/editors/SubmodelPortEditor.tsx` | Renders the drilled boundary inspector body. Input reuses the standard `InputSourcesBar` chip/remove presentation for its declared public frames and exposes no mutation control when read-only, and below it shows, per public input port, the messages of the document's input-binding violations whose `binding` is that port of its definition (`submodel-port-<name>-violation`); Output has no editable interface list. |
| `frontend/src/panels/useGraph.ts` | Defines `GraphContext` (`React.Context<GraphContextValue \| undefined>`) and the `useGraph()` consumer hook, which throws when called outside a provider; and `useRequestScope`, which reads the provider's `requestScope` (`utils/requestGateway`), or the open pipeline's where there is no provider. |
| `frontend/src/panels/GraphContext.tsx` | `GraphProvider` component; memoises the context value on `{allNodes, edges, submodels, preamble, openNode, requestScope}` identity. |
| `frontend/src/stores/useGraphStore.ts` | Zustand store owning `nodes`/`edges`/`preamble`/`submodels`, undo/redo history (four-field graph snapshots interleaved with VC entries; every history-aware setter, the raw preamble/submodel/constant setters and undo/redo commit through one `commitGraphChange`, which records an undo step only when the change moves the authored fingerprint of the state before it, computed afresh), and three derived fingerprints (`structuralFingerprint`, `panelContextFingerprint`, `persistedFingerprint`) plus the `dirty` boolean derived from them. It is the only copy of the document: App keeps no mirror of it, and readers read it here, the canvas as one object through `canvasGraph` (the same object while its nodes and edges are). While a submodel is open, `focus` names the occurrence on the canvas and keeps the pipeline's own nodes and edges (`rootNodes`/`rootEdges`), so the store holds the one authored document throughout. Every write of its state freezes the graph values it sets (`nodes`, `edges`, `submodels`, `globalConstants`, `focus`, `lastSavedSnapshot`, through `freezeGraphValue`), so the digests and history forms kept for an object's identity always read what it holds: `enterSubmodelView` draws the occurrence from it (`projectSubmodelFocus`) and `exitSubmodelView` shows the pipeline again, both navigation that leaves history and the dirty state as they are and advances `navigationSerial`. Every canvas write there goes through `commitGraphChange`, which lifts it into the open definition (`liftSubmodelCanvas`) in the same update, or refuses it whole with a toast; a drag's frames move the canvas only and reach the definition with the write that ends the drag. A boundary action commits view, pipeline and definitions as one step (`commitSubmodelBoundaryEdit`), whose definition must hold its children in their authored form (one holding the canvas's state throws: the boundary command that made it is at fault), and is refused on a read-only copy when it would change the document; a refused write that ends a drag puts back the canvas the document agrees with; a boundary action that lands while a drag is under way (one waiting on server names) leaves the drag going over the edited view, so its end still moves the children in the definition, as its own step after the action's; and `setRootNodesRaw` writes the pipeline's own nodes behind the open submodel (a preview's columns) without one. Execution annotations stay on the view, kept per occurrence in `submodelAnnotations`, never in the definition. History entries are documents recording the view their step was made in (`focus`): Undo or Redo shows that view, or the main pipeline with a notice when its occurrence is gone or the step takes away the occurrence that is open, and a gesture begun with `pushSnapshot` is recorded only when its first write changes the document, so one gesture is one step or none, and the gesture ends with its first canvas write that is not a drag frame, changed or not. `semanticGeneration` advances with every change to the document but a move, and with every Undo, Redo, view change and load even back to identical content, so an edit prepared against one generation (a boundary edit waiting for server names) commits only while it is current. It exports the production `computeStructuralFingerprint` for direct contract tests; tests must not maintain a copied fingerprint implementation. Every node setter (`setNodes`, `setNodesAndEdges`, `setNodesAndEdgesAndSubmodels`, `setNodesRaw`) stores positions on whole pixels through the exported `wholePositions`, rounding with `Math.round` and keeping a node already whole, and the array, as they are (READ-11). `editPart()` (the graph as it stood, by `semanticGeneration`) and `unsavedEditsPart()` (no edit made on the canvas since: as saved, or the same unsaved edits) are its parts for a late answer (frontend-shared, "Late answers"). |
| `frontend/src/types/node.ts` | Shared node-data and persisted node-type contract owned by [frontend-shared](../frontend-shared/low-level.md) and consumed by the canvas. |
| `frontend/src/hooks/createAfterIdentity.ts` | `createAfterIdentity`, the one resolve-then-commit path of every canvas creation (Duplicate, Create Instance, palette and connection drops, Edge Join insertion, paste): fenced on the kind's request serial, the document and view on the canvas (source file, execution generation and the store's `navigationSerial`), the graph's `structuralFingerprint`, every node's name and the authored data of the nodes the creation depends on, applying onto the live graph; and `authoredNodeData`, a node's data without its underscore-prefixed fields, which a copy is built from. |
| `frontend/src/hooks/useNodeHandlers.ts` | Node CRUD handlers: ordinary atomic delete, guarded submodel deletion, duplicate and instance creation that resolve authoritative identities before commit, reusable-submodel occurrence creation with deterministic fresh id/alias allocation, rename dialog, and in-flight-guarded ELK auto-layout fenced on the initiating document, navigation scope, and graph topology (merging returned positions by node id onto live nodes while preserving live data and selection, or rejecting an obsolete layout with a toast). Resolver rejection, malformed output, or graph replacement leaves state untouched. |
| `frontend/src/hooks/useEdgeHandlers.ts` | Connection/gesture handlers: `onConnectStart` plus pointer movement maintain the transient compatible edge-join candidate; `commitConnection`/`onConnectEnd` interpret React Flow handle-drag endings into a normal edge or a revalidated edge-join insertion; palette and edge-join nodes resolve identities before any graph/history mutation, with downstream join mappings finalized only from the server result. The hook also owns `openNode`, `onNodeClick` (closes side panes via `closeSidePanes` and opens the node, leaving the click's selection, a Ctrl/Cmd-click toggle included, to React Flow) and `activateNode` (the same for an activation from outside the canvas, which keeps a selection that already holds the node and otherwise makes it the only selected node; both update `selectedNode` and `lastSelectedKeyRef`, the open node's result key, clear trace, and run the preview decision), edge deletion, context menus, and drag/drop. |
| `frontend/src/components/InitialViewFit.tsx` | Renderless child of the editor's `<ReactFlow>` that fits the graph into view (padding 0.15) once per canvas mount, the first time every node is measured. |
| `frontend/src/components/BoxSelectionReset.tsx` | Renderless child of the editor's `<ReactFlow>` that ends React Flow's box-selection group (`nodesSelectionActive`) once the selected node ids differ from those the box selected. |
| `frontend/src/components/TraceViewFit.tsx` | Renderless child of the editor's `<ReactFlow>` that fits the canvas to a trace's lineage steps (padding 0.2) once per trace result and centres the node `useUIStore.traceCentreRequest` names at the current zoom, once per request; a trace's keys resolve by address to the canvas nodes showing them through `useTracing`'s `resolveTraceNodeId`, and a step the canvas does not show is left out. |
| `frontend/src/hooks/useActiveNodeReveal.ts` | Keeps the inspector's active node visible in the canvas area its inspector and preview pane leave: arms on each active-node change or node-search centre request, re-checks when React Flow's canvas size or the armed node's measured size changes, glides only the first placement, and disarms on a user pan/zoom gesture. Returns `handleMoveStart` for React Flow's `onMoveStart` and `centreNode` for node search. |
| `frontend/src/utils/nodeReveal.ts` | Pure `nodeRevealViewport` geometry: the zoom-preserving least pan that places a node `NODE_REVEAL_MARGIN_PX` inside the canvas (centring on an axis it cannot fit), or a centred placement at a requested zoom; `null` when a nearest placement needs no move. |
| `frontend/src/hooks/usePipelineAPI.ts` | Pipeline editor-document load-on-mount; recovery-to-React-Flow adaptation; atomic document-status/revision plus graph ingestion; request-facing refs; preview lifecycle; and capability-fenced Save. |
| `frontend/src/stores/useDocumentStatusStore.ts` | Authoritative editor-document status, diagnostics, capabilities, raw revision, source-only text, and last accepted document identity, including its `documentFingerprint` (null when the accepting response named none) that every `/ws/sync` resync sends. `acknowledgeSave(sourceRevision, documentFingerprint)` records the saved document's revision and fingerprint, so a resync after the save is answered with nothing while the file is still the saved version; the scoped node save and the repairs adopt their document with the fingerprint their response header names. `requestResync()` bumps `resyncRequests`, asking the socket for the document whatever its fingerprint (the git UI, after dropping the canvas's edits for a git action). `inStepFingerprint` is the fingerprint of the document the canvas was last in step with (set by a synchronized load, `setGraphSynchronized(true)` and `acknowledgeSave`, kept through a document the canvas is not in step with, cleared by a system failure): live sync puts a dirty canvas back in step when that document arrives again, through `returnInStep(document, documentFingerprint)`, which adopts its status as synchronized and bumps `nameRechecks`. `documentReadOnlyReason()` is the reason every read-only surface gives, the node panel's inspector among them; a canvas held back from a document on disk other than the one it is in step with is told the file changed on disk, whatever that document's own capabilities (a slip can leave it unparseable, and so degraded). A ready document loaded with name violations keeps them as `nameViolations` with a `nameFence` (the fenced and the lifted capabilities); `setNameViolations` adopts a revalidated list and switches the capabilities between the two, and is a no-op for a document loaded without violations. `inputBindingViolations` holds the violations with a `binding` — the loaded document's, then those of each revalidation answer (`setInputBindingViolations`) — for the editors that set those names, fenced or not. Graph state/history remain in `useGraphStore`. `documentPart()` (the document on show: its file and execution generation) and `executionPart()` (the execution fence) are its parts for a late answer (frontend-shared, "Late answers"). |
| `frontend/src/stores/pendingSaves.ts` | This tab's pipeline saves still waiting for their answer, by source file: `trackPendingSave` registers one until it settles, and `pendingSavesSettled` resolves once every registered save of a file has settled and its caller has handled the answer. Live sync holds every document update frame for the file until then and never adopts it: a frame that arrives while a save is in flight was read at an unknown point of it (before it, from what it wrote, or from what a formatter rewrote on disk), or is another tab's change, perhaps back to the document shown before the save, so it is not judged against the document the save is about to replace. Once the saves settle it is dropped if it is the document shown, and otherwise live sync asks for the document on disk again (a resync with the fingerprint the saves left accepted, which the server answers with nothing while the file is that one, and with the file otherwise, adopted as any frame with no save in flight). A reconnect's resync answered during a save is so judged against the save's acknowledged revision and fingerprint, not taken for another writer's change. |
| `frontend/src/types/pipelineDocument.ts` | Version-1 editor-document types (the generated `PipelineEditorDocument` with the canvas's integrity rules, `parsePipelineEditorDocument`) and the single adapter from recovery nodes/edges/submodels into render-only React Flow snapshots, including required node identities, edge input identities, submodel input-port identities, and reserved API-frame labels. Recovery wire values are never accepted as canonical graph values. |
| `frontend/src/components/PipelineRecoveryBanner.tsx` | Accessible degraded-document summary and issues entry point; on a ready document, its warnings (a save that stopped part-way) as a notice that blocks nothing. |
| `frontend/src/components/NameViolationsBanner.tsx` | The ready document's remaining name violations from the document status store, each row selecting its nodes through App's violation handler. |
| `frontend/src/hooks/useNameViolationRevalidation.ts` | While the document is fenced by its names, posts the canonical graph with no candidate nodes to the editor identity request on each name-relevant change and adopts the answer; otherwise posts it when a request input already in the graph changes its frame labels or a definition already in the graph changes its public input ports, and on any such change or preamble edit while input-binding violations show or a request is unanswered, so a later edit supersedes it. It posts it too on each bump of `nameRechecks`, a document the canvas came back in step with. Each answer goes to `setNameViolations` and `setInputBindingViolations`; a request serial discards superseded answers, and a failure keeps the last lists and toasts. |
| `frontend/src/components/SourceRecoveryView.tsx` | Read-only current-source and document-diagnostic surface used when no trustworthy graph skeleton exists. |
| `frontend/src/components/PipelineLoadFailureView.tsx` | Dedicated initial-load system-failure surface that keeps transport, permission, discovery, and unreadable-file failures distinct from authored recovery diagnostics. |
| `frontend/src/components/PipelineRepairDialog.tsx` | Minimal repair confirmation surface. It submits only document/target identities and the document revision, retains config by default, and never authors replacement bytes. |
| `frontend/src/nodes/UnavailablePipelineNode.tsx` | Dedicated inaccessible node card for unknown decorators and recovery elements that cannot use a canonical node renderer. |
| `frontend/src/hooks/ensureInputSnapshots.ts` | Pre-preview snapshot orchestration owned behaviourally by [caching](../caching/high-level.md): derives the graph's snapshot-backed Data Inputs (direct Parquet skipped), checks status, starts or joins the server's choice of build in one call, waits for jobs to a terminal state through the shared `waitForJob`, and notifies at most once when a build starts. An aborted signal cancels the job it is polling and waits for that job to reach a terminal state, because a point reports itself as building until then and nothing else is polling it; a refused cancellation, a status it cannot read afterwards, or a build still running 48 seconds after the cancellation all raise `CancellationFailedError` instead of being reported as a completed cancellation, because whether the build stopped is then unknown. `cancelInputSnapshotBuild` performs that cancel-and-wait for a caller holding a job id (`cancelInputSnapshotBuilds` for several), and `CancellationFailedError.jobIds` names every build that may still be running, including one whose start answered after an abort, so the caller can cancel it again. Its `force` option is for a caller that wants the data recomputed rather than served as it is: it skips the readiness probe and asks the input-snapshot build to `refresh`, which re-reads the source and, for a structured Quote Input, rebuilds every table from one shred of it; nothing is deleted first. |
| `frontend/src/hooks/useWebSocketSync.ts` | The `/ws/sync` WebSocket client: connect/reconnect with exponential backoff, keeping the connection id the server's `sync_connection` frame gives each socket (`setSyncConnectionId`; the socket's close, or the hook's cleanup, clears it only while it is still that socket's, `releaseSyncConnectionId`, so a replaced socket closing late leaves its replacement's), document-fingerprint resync, applying accepted `pipeline_document_update` frames through one atomic clean-snapshot transition with the authoritative status fence (including preserved-block/revision refs and graph-scoped dirty blocking), treating `parse_error` as a document system failure, counting each `workbench_form_changed`, and each connection (a change while disconnected went unannounced), on the workbench store's `formChanges`, and session expiry. After an applied frame it fits the whole graph, except that a frame with an assistant `origin` instead calls `setChangeFocus` with the origin's node ids present in the new graph (nothing when none is), and a frame without one clears that focus. |
| `frontend/src/components/ChangeFocusFit.tsx` | Renderless child of the editor's `<ReactFlow>` that centres the nodes `useUIStore.changeFocus` names once per focus, fitting them with padding and never above the current zoom. |
| `frontend/src/hooks/useSubmodelNavigation.ts` | `handleCreateSubmodel`/`handleDrillIntoSubmodel`/`handleBreadcrumbNavigate`/`handleDissolveSubmodel` — definition/occurrence-aware view-stack state machine over the graph store's `focus`: a synchronous drill that opens the occurrence in the store (`enterSubmodelView`), with no server request (refused while the document cannot manage submodels, and superseding a pending create or dissolve), and breadcrumbs and source file that follow the store's focus whatever moves it (an Undo or Redo of a step made in another view), with authored child positions kept and only the boundary cards placed, recursive authoritative identity resolution for canonical transform responses, layout, revision-preconditioned transform requests, and one atomic dirty history entry per create/dissolve. |
| `frontend/src/utils/submodelViewGraph.ts` | Pure projection from one definition plus its occurrence bindings into collision-safe composite Input/Output nodes and definition-port boundary edges, every node and edge named: `submodelPortIdentity` gives each card the identity the server's resolver gives a `submodelPort` node (held to `tests/fixtures/ui_contracts/submodel_port_identities.json`), and `buildSubmodelViewGraph` names every edge from its source. The cards carry only what they show: each port's name, the external nodes the card stands for and the Input card's columns; no parent edge, edge order, binding scope or output state (submodels low-level, "Boundary commands"). |
| `frontend/src/utils/submodelDocument.ts` | An open submodel as a view of the one document. `liftSubmodelCanvas` says what a canvas write inside the open occurrence does to its definition: nothing (a selection, a preview's columns), the definition as the write leaves it (children in their authored form, a child or internal edge the write left as it was keeping the definition's own object, internal edges without the rendering the projection gives them (`definitionEdgeForm`), and input targets and output sources re-read from the boundary edges, so a handle changed where a boundary edge meets a child moves the port), or a refusal, whole, of a write that adds or removes a card, a card's port or a boundary edge, leaves a port without its child, or changes a read-only copy's definition. `projectSubmodelFocus` draws an occurrence from the document with the annotations its view last held and the cards where they were, and throws when the occurrence or definition is gone; `childAnnotations` and `isSubmodelCard` serve both. |
| `frontend/src/utils/submodelRuntimeTarget.ts` | `submodelOutputPreview` resolves an occurrence's selected public output to its authoritative display name, its output-port frame target and its cache key (`frameKey`), using `canonicalSubmodelBoundary` and `resolveSubmodelBoundaryNodes`; `DrilledOccurrenceIdentity` is the open occurrence's identity. The browser builds no runtime id. |
| `frontend/src/utils/canonicalSubmodelBoundaryEditing.ts` | The boundary commands (submodels low-level, "Boundary commands"): each reads the gesture's card, port, child or edge from the canvas and the open definition and the pipeline's own graph from the document, edits the definition's ports, children and edges and the parent edges directly, refuses a retirement any occurrence binds, and draws the view from the result with the canvas's own children and the cards where they were. It maps the collapsed generic input gesture to an existing or newly minted named port. Nothing reads a document fact back from a card. |
| `frontend/src/utils/submodelBoundaryEditing.ts` | The boundary commands' entry points: the state a command reads (the canvas, the open occurrence and the document behind it) and the result it leaves, over `canonicalSubmodelBoundaryEditing.ts`. |
| `frontend/src/hooks/useSubmodelBoundaryEditing.ts` | Runs the boundary commands for the main-canvas generic submodel input, drilled React Flow connection/deletion events (a node batch through `commitNodesChange`, which App's node-change handler calls first), and explicit Input-inspector port removal; accumulates identity-dependent gestures in one pending candidate, validates exact parent-handle identity coverage, reads the open submodel from the graph store's document and `focus`, and commits each boundary action through `commitSubmodelBoundaryEdit` as one undo step, with error toasts; at the root, the collapsed generic input commits through the history-aware atomic graph setter. Undo and Redo restore the whole document from the store's history, so nothing reconciles on render. |
| `frontend/src/hooks/useGraphCanvasState.ts` | React Flow adapter over `useGraphStore`, with stable callbacks for its setters: converts `NodeChange[]`/`EdgeChange[]` into raw graph updates, takes one snapshot at a drag's first structural position change, and avoids history churn for per-frame movement and selection-only changes. |
| `frontend/src/hooks/usePanelGraphContext.ts` | Produces the typed, render-stable `PanelGraphContextSnapshot` (`allNodes`, `edges`, `nodeById`, `getNode`) only when the graph store's panel-context version changes, isolating editor consumers from React Flow UI-only updates. |
| `frontend/src/hooks/useKeyboardShortcuts.ts` | App-level canvas keyboard bindings (`KEYBOARD_SHORTCUT_BINDINGS`, shared with `KeyboardShortcuts.tsx` so the Hotkeys modal and the window listener read one bindings table including `Ctrl+Y`, `Ctrl+G`, and `Escape`) for save, undo/redo, copy/paste, delete (removing eligible selected nodes, their incident edges, and separately selected edges in one undoable transaction while honouring protected submodel owners), search, Submodel creation, and panel dismissal, registered only while `enabled` (false while the workbench's view shows, so keys pressed there never edit the hidden canvas); through `hooks/keyboardTargets.ts` it honours editable controls so keystrokes do not leak from a text field into graph mutation, and leaves keys inside an open modal dialog to that dialog, except that Ctrl/Cmd+K still closes the node-search palette, which is itself a modal. Ctrl+G delegates to the same `requestSubmodelCreation` policy as the toolbar. Save from a focused text field blurs it first and saves on the next tick, so a field that commits on blur is included in the save. |
| `frontend/src/hooks/keyboardTargets.ts` | Where a keystroke landed, for the window-level shortcut handlers the pipeline editor and the workbench's view share: `hasModifier` (Ctrl, or Cmd), `inModalDialog`, `isTextField` (a text area, or an input of a type typed into, so a checkbox, a radio, a range or a button leaves the window's keys to act), `isTypingTarget` (a text field, a text area or a code editor), `isFormControl` (a typing target or `<select>`, used alongside default-prevented events and `inModalDialog` by `App.tsx`'s `Ctrl/Cmd+Enter` refresh shortcut) and `saveCommittingField`, which blurs a focused text field, or the focused content of a code editor (`.cm-editor`, whose debounced commit flushes on blur), commits any edit still open (`commitOpenDrafts`, since a `blur()` does nothing in Chromium while a date box's own calendar button has the focus), and saves on the next tick so what was being typed is included in the save. |
| `frontend/src/utils/submodelCreation.ts` | `requestSubmodelCreation` — the single policy and refusal-message owner shared by Ctrl+G and the toolbar Submodel action: editable context, main canvas, and at least two selected nodes. |
| `frontend/src/utils/buildGraph.ts` | `documentGraphPayload` (the graph store's document as a canonical backend payload: the pipeline's own graph, also while a submodel is open, with every definition, recursively stripped of editor-only metadata and carrying the store's preamble and global constants, so no request can leave them out; the request gateway's payload, and the naming context's) and `graphForRequestIdentity` (semantic graph projection consumed by Data Output). |
| `frontend/src/utils/graphDiff.ts` | `diffPipelineNodes` — pure added/removed/changed/moved node diff between two graph versions, backing the comparison view. |
| `frontend/src/utils/graphHelpers.ts` | `computeNextNodeId`, `normalizeEdges`, and `filterIncomingEdges(nodes, edges, submodels)`; validates endpoint/handle existence for layout against the handles rendered by each node component, resolving collapsed-submodel handles from the canonical definition registry. Collapsed submodels accept only declared `in__<name>`/`out__<name>` handles in stored data; their visible generic input handle is interaction-only and is rejected if synchronised. Drilled Output boundaries accept the canonical `null` and live `DEFAULT_TARGET_HANDLE` representations of their one shared target. The full normalised edge list remains in graph state and save. |
| `frontend/src/utils/graphPerformance.ts` | `shouldUseLiteGraphEffects`/`GRAPH_EFFECTS_LITE_GRAPH_SIZE_LIMIT` (1000). |
| `frontend/src/utils/makePreviewData.ts` | `makePreviewData` — `PreviewData` constructor with defaults. |
| `frontend/src/utils/columnFingerprint.ts` | `columnFingerprint`/`columnsEqualByFingerprint` — collision-safe column-schema fingerprinting. |
| `frontend/src/utils/activePreview.ts` | `previewForActiveNode` — filters preview data to the currently active node. |
| `frontend/src/utils/validateConfigRefs.ts` | `validateConfigRefs`/`formatConfigRefWarnings` — flags submodel occurrence `instance_of` fields pointing at non-existent owner occurrences; edge-name selectors are validated against their target's exact incoming-edge identities instead. |
| `frontend/src/utils/layout.ts` | `getLayoutedElements` plus `nodeIdsNeedingLayout`/`mergeLayoutedNodePositions` for partial imported-graph layout; finite positions including the origin are authoritative. Also owns `clusterSnap`/`alignPositions` coordinate snapping. |
| `frontend/src/utils/connectionValidation.ts` | `isPipelineConnectionValid` — the graph-level `isValidConnection` React Flow validator, including the refusal of an edge that would close a loop ("Connection rejected: that connection would create a cycle", through the cycle check Edge Join insertion shares, `utils/directedCycle.ts`), ordinary executable input-name uniqueness, generic-submodel-input name lookup/allocation policy, strict public-port validation and one-binding-per-input enforcement, and null-API-handle rejection in every gesture direction. |
| `frontend/src/utils/flowElements.ts` | `appNode`/`appEdge`/`nodeLabel`/`deselectNodes`/`selectOnlyNode` — node/edge factories and selection helpers; `appEdge` names its edge with `edgeId`. A new node, dropped on the canvas, made from a connection's drop or inserted as an Edge Join, is labelled by `freshNodeLabel`: its type as its decorator spells it (`typeName`, "edge_join"), except a Transform, named `transform` after its palette name (`NEW_NODE_NAMES`) though its decorator is `@pipeline.polars`, numbered from 2 only when a node already holds the name ignoring case (`transform_2`), the labels taken read by `nodeLabels`; existing names never change (READ-13). A request input or response node takes its fixed name, `SINGLETON_NODE_NAMES` ("quote_input", "quote_response", "workbench_input", "workbench_output", READ-46), never numbered, since a pipeline holds one. |
| `frontend/src/utils/edgeIds.ts` | `edgeId`, the injective four-field edge id the server's `_edge_id` also mints (high-level, Failure model), refusing an empty endpoint or handle, and `withEdgeIdentity`, which applies an identity change to an existing edge and mints its id again; the API Input rename migration, submodel input retargeting, Edge Join input swap and paste use it. It imports nothing, so the end-to-end specs use it to predict an edited edge's id. |
| `frontend/src/utils/flowHandles.ts` | Owns the interaction-only `SUBMODEL_INPUT_HANDLE` and `DEFAULT_TARGET_HANDLE` sentinels; `normalizeDefaultTargetHandle` collapses React Flow's synthetic ordinary target id to `null`. |
| `frontend/src/utils/nodeTypes.ts` | Canvas metadata derived from shared `types/node.ts::PIPELINE_NODE_TYPES`: `NODE_TYPE_META` and lookups (`SOURCE_ONLY_TYPES`, `SINK_ONLY_TYPES`, `SINGLETON_TYPES`, `PALETTE_TYPES`, `nodeTypeIcons`/`nodeTypeColors`/`nodeTypeLabels`, `PILL_TYPES`), the request inputs (`REQUEST_INPUT_TYPES`, `isRequestInputType`) and their shared singleton slot (`singletonTypesOccupiedBy`, `singletonLimitMessage`). The `polars` type is named Transform (badge `TRANSFORM`) wherever the editor names a type, including a new node's generated label; its type id, decorator and config directory stay `polars`. |
| `frontend/src/utils/apiInputPorts.ts` | Mirrors backend API-input frame identity and resolves authoritative executable names across ordinary nodes and public submodel labels while retaining public-port ids as boundary handles; also owns label validation, conservative rename updates, and orphan-handle pruning. |
| `frontend/src/utils/edgeJoinRoles.ts` | Defines edge-join base/join handle roles and maps the rendered bottom join handle onto the canonical join role. |
| `frontend/src/utils/edgeJoinGraph.ts` | Pure edge-join candidate validation and insertion/rewrite helpers; candidate feedback and release-time insertion share the same validator. The node downstream of the split edge is told its input's new name through the rename transaction (`reconcileConsumerBindings` in `utils/nodeUpdatePlan.ts`) once the join's name is resolved, exactly as a rename of that input tells it: a Transform or External File whose code names its inputs gains an `input_mapping` binding for the join's name, a stepped one has its step input references rewritten instead and never gains one, an uncoded one keeps its edge-derived names, and an Optimiser's or Optimiser Apply's input selectors (its data input, banding source, analysis input or ratebook input) follow the join (FEG-07). |
| `frontend/src/utils/polarsStepInputs.ts` | Shared helpers for the input references inside a stepped transform's `config.steps` (`isSteppedTransformConfig`, `referencedStepInputs`, `renameStepInputs` with collision rejection), used by the rename planner and Edge Join insertion, plus the browser mirror of the backend's stepped-surface table (`STEPPED_NODE_TYPES`, `steppedSurfaceFor`, `steppedSurfaceAllowsInputReferences`, `stepInputNames`, `isSteppedConfig`, `authoredPolarsConfig`), used by the node panel, the snapshot fingerprint and the shallow node hash; `tests/test_polars_steps_catalogue.py` holds the table equal to `haute._polars_steps.STEPPED_NODE_TYPES`. |
| `frontend/src/utils/edgeJoinInsertionFeedback.ts` | Pure render-only Edge Join candidate decoration that preserves edge-array identity when inactive. |
| `frontend/src/utils/edgeJoinValidation.ts` | Save-time edge-join graph validation and readable warnings. |
| `frontend/src/utils/nodeTypeRegistry.ts` | React Flow node-type registry built from canonical metadata, shared by editable and read-only canvases. |
| `frontend/src/utils/graphSnapshot.ts` | Four-field graph snapshot serialization, history forms and canonical request projection: every graph sent to a canonical backend schema recursively strips editor-only identities and React Flow presentation without mutating live state; dirty serialization (`serializeSnapshot`) uses the same projection, and `persistedFingerprint` digests the same parts one node, edge, preamble and constant list at a time (`contentDigest`), the definitions one object at every level (each definition, its graph, each child), each digest kept for its object's identity, so two fingerprints are equal exactly when the serialisations are and an edit digests only what it replaced. `historyGraphSnapshot` gives each node, edge and definition value its history form (presentation and execution annotations stripped, the server-owned identity subset kept), made once per object, deep-frozen and shared by every entry and baseline that holds it. `freezeGraphValue` deep-freezes a value once per object; the graph store freezes every graph value it accepts, so a write into a committed node in place throws (FEG-01). `authoredNodeForm` and `authoredEdgeForm` are a node's or edge's authored form, without presentation fields or execution annotations, `nodeExecutionAnnotations` the annotations a node carries, and `holdsCanvasState` whether a node carries either. |
| `frontend/src/utils/documentRequest.ts` | What a request that carries the document sends (codegen high-level "Which parts a request reads"): `documentRequestGraph`, the one way a request builds the document's graph (the canonical payload, each part of a node that is as the saved baseline holds it with its saved form: the steps' in `editor.saved_code` and as the node's code, or `editor.saved_steps` for a node saved with unfinished steps, while the steps, and for steps that name the node's inputs the edges and ports into it, are the baseline's; the settings' in `editor.saved_settings`, and edited settings with the saved ones they began from in `editor.settings_edited_from`; no baseline for a transform whose answer is adopted as an edit, so every part is read); `savedFormsFor` for one node (the node-scoped save); `savedCodeForSteps`, the code saved for one node's steps (the steps editor); `withSavedForms`, the document as a save sends it and keeps as its next baseline; `withSavedParts`, which puts the saved forms a save's answer gives in that baseline; `withoutSavedForms`, which keeps the live document free of them; `withSavedAddresses`, which gives each node of a graph change's answer its identity, where it was when the document was loaded (`data._savedAddress` on a node the answer's `moved` names, carried through a later move, kept by a node left in place, kept in history and in the baseline a save makes, never sent; a copy whose original the answer still holds takes a fresh identity, a `copy:` token no place can be, and records what it was copied from in `data._savedOrigins`), by which `savedFormsFor` finds a node's baseline node of its type, else, for a copy, the one it was copied from. Its test fails on a module other than it and `graphSnapshot.ts` that builds the canonical payload |
| `frontend/src/utils/structuralFingerprint.ts` | Pure structural fingerprint of a graph (node ids and kinds, edge endpoints, and every submodel definition's public port ids and labels) that the boundary-editing hook compares to decide whether the workspace changed while parent identities were resolving; positions, selection, dragging, and dimensions are excluded on purpose. |
| `frontend/src/utils/contentDigest.ts` | `contentDigest`, a text's length and two 32-bit hashes, and `cachedDigest`, the digest of an object's serialisation kept for its identity: what every graph fingerprint is composed of, so its length and comparison follow the node count, not the size of a node's settings. |
| `frontend/e2e/graph-canvas.spec.ts` | The canvas's own journeys in a real browser, against the real backend: Backspace and Delete each remove a connected node with its edges as one undo step (FEG-02); a connection that closes a loop of two or three is refused with the cycle's words and adds no edge (FEG-03); a tab locked by a change on disk is editable and saves its rename once the change is taken back, and the banner's Reload file drops the edits for the colleague's change while the node panel names the change on disk (FEG-05); two nodes pasted together preview from each other and save (FEG-06); and an Edge Join dropped on an Optimiser's input edge leaves the saved Optimiser's `data_input` naming the join (FEG-07). |
| `frontend/src/utils/directedCycle.ts` | `hasDirectedCycle`, the canvas's one loop check, shared by the connection rule and Edge Join insertion, and `CLOSES_A_LOOP`, the words both refusals use (FEG-03). |
| `frontend/src/utils/shallowNodeHash.ts` | Stable shallow data hashing used by structural and panel-context fingerprint calculations, an object-valued input kept as its digest for its identity; Explore presentation keys and the modelling and optimiser export settings (`exportConfigKeysFor`) do not contribute to a node's config hash. |
| `frontend/src/components/ComparisonInspector.tsx` | Read-only comparison-view config panel: renders the real node editor `inert` for the available side(s), with a Historical/Current switcher. |
| `frontend/src/components/ComparisonView.tsx` | The historical-vs-current comparison canvas pair: fetches the historical pipeline (rendering `apiErrorMessage` on failure) and best-effort breadcrumb commit contexts (logging the status on failure), diffs it, and renders two non-interactive `ReactFlow` instances (`ReadonlyCanvas`) with diff-ring highlighting, a draggable split, and orientation toggle. Each canvas draws its submodel occurrences from its own version's definitions (the historical pipeline's, and the document's frozen on entry), so an occurrence whose definition has since gained an output shows the outputs it had. |
| `frontend/src/utils/canvasHitTest.ts` | `isEmptyCanvasAtPoint`: whether the uppermost element under a client point is the React Flow pane itself. |
| `frontend/src/components/ConnectionDropMenu.tsx` | Drop menu: Edge Join plus the palette types that take a data input (not Load File) on empty canvas; unbound public input choices on an instance. Viewport-clamped, `useMenuKeyboard` roving focus and Escape close, outside-click close. |
| `frontend/src/components/EdgeJoinInsertionFeedback.tsx` | Renders the conditional polite live-region status for a compatible edge-join insertion candidate. |
| `frontend/src/components/PolarsIcon.tsx` | Memoized SVG icon for the Polars node type. |
| `frontend/src/components/RenameDialog.tsx` | Node-rename modal with the shared name-shape validation; shows the rename's refusal (including the server's collision) inline. |
| `frontend/src/components/SubmodelDialog.tsx` | "Create submodel" name-entry modal; awaits the create, closing only on success and otherwise keeping the typed name with the refusal shown inline. |

## Key types and data structures

### Pipeline editor document state (normative)

`DocumentStatusState` stores `loadStatus: "ready"|"degraded"|"source_only"`,
the validated capability object, diagnostics, source identity/revision, source text, and
source-selection trust. It is updated before a graph snapshot is published; the existing
`sourceRevisionRef` is updated in the same transaction as a request-facing mirror. The graph
store contains only adapted React Flow nodes/edges and their history. Adapted node data adds
`_loadAvailability`, `_loadDiagnosticIds`, `_loadBlockingPath`, `_recoveryId`, the authoring
receiver (`_authoredReceiver`: `pipeline` for root nodes, `submodel` for submodel-graph nodes),
and optional source/config location fields, none of which is confused with transient execution
`_status`.
`documentReadOnly` is derived from server mutation capability and gates every mutation and
history entry point, including drag/layout, keyboard actions, preamble, assistant edits,
Save/Git, and submodel transforms. The editing fence `editingReadOnly` adds a read-only
submodel occurrence and a running assistant turn (`useUIStore.assistantTurn`) to it; the
assistant panel still receives `documentReadOnly` alone. Execution entry points separately require their server
capability. Inspection, selection, pan/zoom, and issue/source navigation remain enabled.

### Reusable submodel instance state (normative)

Frontend graph types mirror the backend contract: `submodels` is a registry of
typed definitions keyed by `definitionId`, while each `SUBMODEL` React Flow
node is an instance whose immutable id and typed config
`{definition_id, alias}` are authoritative. An occurrence's label is identical to
its alias (`data.label === config.alias`). Hooks and utilities must use
`node.data.nodeType === 'submodel'` plus the typed config; parsing `submodel__*`
ids is forbidden.

For an ordinary pipeline node, Create Instance sends `POST /api/submodel/instance`
and commits the graph it returns, the node wrapped in a one-node submodel with an
unbound instance beside it, as one undo step; no ordinary node carries
`config.instance_of`. Instancing an existing instance first validates that its
pointer names an existing canonical owner occurrence with no `instance_of` of its
own; dangling, self-pointing, type-mismatched, and chained identity is rejected
rather than traversed or repaired. For a canonical `SUBMODEL`, the action is a pure
single-snapshot graph mutation that retains `definition_id`, allocates a fresh
collision-free immutable node id and deterministic alias (copy numbering
continues past nine: `scoring_10` clones to `scoring_11`, never
`scoring_10_2`), sets the new occurrence's `label` to the minted alias,
copies only presentation defaults, and leaves all parent
boundary bindings empty.

Occurrence deletion is owner-aware and shares one predicate,
`isProtectedSubmodelNodeData` in `frontend/src/types/node.ts`: a `submodel`
node is protected when its canonical config is malformed or has no
`instance_of` (the definition owner). Every delete surface consults it —
`handleDeleteNode`, the window keyboard Delete/Backspace handler (which
partitions a mixed selection, toasts once for spared owners, and deletes the
remainder), and the context menu (which shows Delete only when `isSubmodelCopy`).
React Flow's own delete is off (`deleteKeyCode={null}` in `App.tsx`): it
reported a node's edges and the node as two changes, which recorded two
undo steps, and forgot none of the removed nodes' results, so the keyboard
handler is the only delete for both keys (FEG-02). Explicitly
selected boundary edges stay deletable everywhere (removing a binding is a
legitimate edit, not occurrence removal). User-facing feedback for a
blocked owner comes from the window keyboard handler's toast, which fires
on the same Delete/Backspace gesture. Instance copies delete like
ordinary nodes, with incident edges, in one undo step. Duplicate remains
omitted for every submodel occurrence; owner removal uses the
instance-targeted dissolve lifecycle and reusable copying uses Create
Instance.

Selection-based submodel creation obtains `nodes`, `edges`, and `submodels`
from one synchronous `useGraphStore.getState()` read when the dialog is
submitted. Nothing mirrors the store's graph, so a just-loaded graph cannot
submit an obsolete hidden node.
Create and dissolve project that complete live snapshot through the shared
canonical graph-payload adapter for their request, use `serializeSnapshot` for
the stale-response identity, and capture the source file, pipeline name, source
revision, preserved blocks, and a monotonically increasing transform request
serial. Their responses commit only when that complete request context is
still current and the store serialises identically. This catches position-only
edits, which deliberately do not increment `structuralVersion`, while excluding
transient React Flow presentation
fields. A local edit, pipeline/revision change, navigation action, or older
overlapping transform response therefore causes the stale response to be
rejected visibly without touching graph state.
The dissolve response guard rejects the removed child-file lifecycle keys
rather than silently accepting an old response shape.

Navigation resolves canonical identity from the selected `SUBMODEL` node, not
from an id prefix or label. Loading, response-identity validation, projection,
and layout complete before any graph, ref, selection, or view-stack mutation.
A successful frame stores both `instanceId` and `definitionId`; failure leaves
the current view unchanged. Synthetic canonical Input/Output nodes retain that
`definitionId` marker. Drilled Input edges contribute the sanitised public
input label to child configs/codegen, while a parent edge sourced from an
occurrence contributes its output name (the sanitised public output port name
from an owner and, from an instance, the instance's name or, with several
outputs, `<instance>_<port>`). Public port ids remain
structural handle identities in both views.

Shared-definition save performs an interface diff by immutable port id and
checks all parent placeholder edges. Any removed or direction-changed bound
port yields a blocking dialog containing every
affected instance label/id and port name. No setter, file request, dirty
baseline, or undo history is updated on rejection. A compatible edit submits
one definition update and refreshes every occurrence without changing its
position or bindings. Node deletion from React Flow, the context menu, and the
keyboard is staged with its incident edges and passed through this same
compatibility check before the single graph setter is called. A mixed React
Flow change batch applies its non-removal changes inside that same staged
reconciliation rather than dropping them or committing a second mutation.

- **`GraphSnapshot`** (`{ nodes: Node[]; edges: PipelineEdge[]; preamble: string;
  submodels: Record<string, unknown> }`,
  `useGraphStore.ts`) — the unit of undo/redo for a graph edit.
- **`PIPELINE_NODE_TYPES` / `NodeTypeValue`** (`types/node.ts`, owned by
  frontend-shared) — the 19 persisted node strings accepted by guards and
  consumed by canvas metadata. It includes `dataInput`/`dataOutput` and no
  historical Data Source/Data Sink aliases.
- **`PipelineEdge`** (`types/node.ts`) — React Flow's `Edge`. A submodel boundary edge names
  its public port in `sourceHandle`/`targetHandle` (`out__<name>`/`in__<name>`); API response
  types and outgoing `GraphPayload` use this shape explicitly.
- **Request-facing document refs** — `sourceFileRef`, `sourceRevisionRef`, and
  `preservedBlocksRef` mirror non-editable persisted metadata outside the
  four-field undoable graph store. Load replaces all three; an accepted
  WebSocket refresh replaces revision and preserved blocks for the same source
  identity. Save/create/dissolve replace the revision only after success.
- **`VcHistoryEntry`** (`{ kind: "vc"; label: string; undo: () => Promise<void>; redo: () => Promise<void> }`)
  — a version-control operation riding the same history stacks; carries its
  own async inverse. `HistoryEntry = GraphSnapshot | VcHistoryEntry`;
  `isVcEntry()` is the discriminant type guard.
- **`GraphStore`** — the full state/action surface: state
  (`nodes`, `edges`, `preamble`, `submodels`, `lastSavedSnapshot`, `undoStack`,
  `redoStack`, `vcBusy`, `structuralVersion`/`structuralFingerprint`,
  `panelContextVersion`/`panelContextFingerprint`, `persistedFingerprint`,
  `savedPersistedFingerprint`, `dirty`); history-aware actions (`setNodes`,
  `setEdges`, `setNodesAndEdges`, `setNodesAndEdgesAndSubmodels`,
  `setPreamble`); raw actions
  (`setNodesRaw`, `setEdgesRaw`, `setSubmodelsRaw`, `setPreambleRaw`); explicit history ops
  (`pushSnapshot`, `pushVcEntry`, `undo`, `redo`); `markSaved`; and pure
  selectors (`isDirty`, `canUndo`, `canRedo`). `loadGraphSnapshot` is the
  separate whole-document boundary: it deep-clones and installs all four
  persisted fields, sets the saved baseline and both persisted
  fingerprints to that snapshot, clears both history stacks of graph snapshots (keeping
  VC entries, API inverses a switch's own document load must not erase), recomputes the
  structural and panel-context fingerprints, and increments both versions
  exactly once in one Zustand transition. A load shows the main pipeline, except that
  `loadGraphSnapshot(snapshot, { keepOpenSubmodel: true })` (live sync's reload) keeps an
  open submodel the new document still holds (item 9).
  Test seam: `resetGraphStoreForTests()` restores the full initial state and throws
  while a VC undo/redo is in flight (`vcBusy`) — that entry's completion handlers
  `set()` unconditionally and would overwrite the fresh reset with stale VC state.
- **`HauteNodeData`** (`types/node.ts`) — base node data shape:
  `label`, `nodeType`, `description?`, `config?`, `code?`, `func_name?`, plus
  underscore-prefixed *transient* fields that are runtime-only and never
  persisted: `_columns`, `_availableColumns`, `_schemaWarnings`, `_notes` (the
  previewed node's `NodeResult.notes`, such as a Model Score's full-policy-term note,
  set by `applyPreviewResultColumnsToNodes` whether the response's schema maps or its
  flat `columns` gave the node its columns),
  `_columnsSource` (the active source the column stash was captured
  under — set alongside `_columns`/`_availableColumns`/`_schemaWarnings`
  by `usePipelineAPI`, compared against the live active source to decide
  staleness), `_status`, `_traceActive`, `_traceDimmed`, `_hoverDimmed`, `_traceFocused`
  (the node a trace card or derivation row points at, drawn with an accent ring),
  `_traceValue`, `_traceMotionDisabled`, `_changeFocused` (a node the latest assistant
  change or undo touched, drawn with the same accent ring), `_diffStatus`, plus server-owned
  `_functionName`, `_defaultInputName`, `_sourceHandleInputNames`, and
  `_configReference`. Edges carry transient `_inputName`. These identities are omitted from
  persistence/fingerprints but retained in live undo/redo snapshots.
- **`SubmodelDefinition`** — `{ definitionId, file, graph, inputPorts,
  outputPorts }`, where every input port owns ordered internal targets and every
  output port owns exactly one internal source. Public `name` values are
  non-blank, unpadded, unique across both directions, and independent of child
  ids.
- **`SubmodelInstanceConfig`** — canonical per-occurrence
  `{ definition_id, alias, instance_of? }`; every present field is non-blank and
  unpadded. The node id is the immutable occurrence id and is not inferred from
  the alias. Exactly one occurrence per definition omits `instance_of` and owns
  editing; every created instance points directly to that owner and is
  read-only when drilled into.
- **`SubmodelNodeData`** extends `HauteNodeData` with a required canonical
  `SubmodelInstanceConfig`. A submodel occurrence without that exact identity
  shape is invalid rather than renderable through a fallback.
- **`SubmodelBoundaryPort`** — `{ id, label }`, separating the React Flow
  handle id from the user-facing frame name.
- **`SubmodelPortData`** — `{ label, portDirection: "input" | "output",
  ports: SubmodelBoundaryPort[], externalNodeIds: string[], _traceActive?, _traceDimmed?,
  _traceMotionDisabled? }`. The synthetic drill view contains one data object
  per direction, not one per frame. `externalNodeIds` is the ordered, distinct
  set of flat parent node ids whose trace steps collapse onto that card.
- **`GraphContextValue`** (`useGraph.ts`) —
  `{ allNodes: SimpleNode[]; edges: SimpleEdge[]; submodels?; preamble?; openNode? }`.
  `openNode(nodeId)` opens a node on the canvas in the panel exactly as clicking it does
  (`useEdgeHandlers`'s `openNode`, which `onNodeClick` also calls); App supplies it and throws
  for an id that is not on the canvas, so a panel offers it only for nodes in `allNodes`
  (the Train pane's joins without a key contract). Read-only surfaces leave it unset.
- **`PanelGraphContextSnapshot`** (`usePanelGraphContext.ts`) —
  `{ allNodes, edges, nodeById: Map<string, SimpleNode>, getNode }`, built by
  `toSimpleNode`/`toSimpleEdge`, which strip React-Flow-only fields and
  apply `label`/`nodeType` fallbacks (`data.label || node.id`,
  `data.nodeType || node.type || ""`).
- **`PipelineAPIReturn`** (`usePipelineAPI.ts`) — the hook's full surface:
  `loading`, `previewData`/`setPreviewData`, `previewBusy`, `nodeStatuses`,
  `fetchPreview`/`cancelPreview`/`stopPreview`/`refreshPreview(node, options?)`/`previewNodeFrame`, and
  `handleSave: () => Promise<boolean>` (resolves `true`/`false`, never
  rejects).
- **`FetchPreviewOptions`** — `{ debounceMs? }`, the per-call override for
  the preview debounce (Optimiser click previews use a longer one).
- **`stopPreview`** — the frame's Stop. It aborts the request in flight and
  marks it stopped, so its abort settles as a stop rather than being ignored as
  superseded: the panel shows the node's last stored preview for the current
  source and row limit, or nothing (the empty frame offers Refresh), and
  `previewBusy` clears. An abort during input preparation cancels only a
  snapshot build this tab started; one it joined (`joined: true`) is left
  running and only waited on no longer. If that cancellation fails
  (`CancellationFailedError`, which carries the build's `jobId`), the preview
  stays busy, a toast says so, and the next Stop cancels them again. The error
  carries every build that may still be running (`jobIds`): `ensureInputSnapshots`
  lets all of a pass's builds settle before failing, and `cancelInputSnapshotBuilds`
  retries each and keeps only those that still did not stop. A stop while
  upstream nodes are being previewed runs nothing further. With nothing sent yet
  (a debounced preview) it settles at once. A new fetch or Refresh supersedes a
  pending retry. Automatic calculation does not re-run the result a stop put
  back on screen when the node-data epoch moved during the stopped run; Refresh
  or another preview replaces it. Frame-selection previews (`previewNodeFrame`)
  share this lifecycle and send a progress request id.
- **`ensureInputSnapshots`** asks `POST /api/input-cache/build` once per
  snapshot the pass needs, from `inputSnapshotSource` (the one derivation of
  which inputs read a snapshot, `utils/inputSnapshotSource.ts`). A `blocked`
  answer, or a joined build its owner stopped (`cancelled`/`superseded`), is
  waited for without cancelling it and then asked again, at most three times.
  `onBuildProgress` reports each running status (rows read, phase) of the
  build it waits for.
- **`refreshPreview(node, { rereadSource })`.** The preview frame's Refresh
  (and Ctrl/Cmd+Enter) passes `rereadSource: true`; a trace's re-preview does
  not. When `refreshRereadInput` (`utils/inputSnapshotSource.ts`) names an
  input for the target — a structured Quote Input with an emitting table —
  the target's preview request first runs
  `ensureInputSnapshots([input], { force: true })`, which re-reads the file and
  rebuilds every table whether or not the file changed. It runs under that
  request: the loading panel shows the Quote Input preparation messages, with
  no "Building input snapshot…" toast; Stop and supersession cancel the build
  as they cancel any preparation; and a failure is the node's preview error.
  Every outcome raises the node-data epoch, since a forced build publishes each
  table on its own. Once the build ends the preview starts again as a new
  request, without the re-read, for the node as the graph now is, so it is
  stored at the raised epoch and not fetched again; an edit made while the file
  was read does not cost the read. A stopped, superseded or deleted request
  runs nothing more. Every other target, and a Refresh without the option, is
  previewed as before. An input has no upstream, so the stale-upstream gap-fill
  never carries the re-read.
- **Step progress.** Every preview and recovery-preview request carries a fresh
  `request_id` (`newPreviewRequestId`), and `pollPreviewProgress`
  (`hooks/previewProgressPoller.ts`) asks `GET /api/pipeline/preview/progress/{id}`
  every 250 ms while that request is in flight, writing each answer to the
  loading `PreviewData.progress` of the node it is for. An `idle` answer (nothing
  in flight under the id: not registered yet, or already settled) writes nothing,
  so the progress last shown stays, and polling continues, as it does after a
  failed poll; only the request's own settlement (or its abort) stops it. No
  status stands for an absence: the server answers `idle` for an id it does not
  hold, so a 404 is a failed poll like any other. A Refresh's upstream previews
  label the loading panel "Previewing inputs (k of n)" before the target's own
  progress follows.
- **`GraphDiff`** (`graphDiff.ts`) —
  `{ added, removed, changed, moved: Set<string> }` node ids, keyed by the
  comparison view's two graph versions.
- **`ComparisonNodeFacet`** (`ComparisonView.tsx`) —
  `{ label, nodeType, config }`, one side's editable-surface view of a node.
- **`ComparisonInspect`** (`ComparisonView.tsx`) —
  `{ id, status: "added"|"removed"|"changed"|"unchanged", current: ComparisonNodeFacet | null, historical: ComparisonNodeFacet | null }`,
  the resolved-on-both-sides payload handed to `ComparisonInspector`.
  `current`/`historical` is `null` exactly when the node doesn't exist on
  that side (added/removed respectively).
- **`ConfigRefWarning`** (`validateConfigRefs.ts`) —
  `{ nodeId, nodeLabel, field, referencedId }`, one broken config
  reference.
- **`ColumnFingerprintInput`** (`columnFingerprint.ts`) —
  `readonly { name: string; dtype: string }[]`, the shape fingerprinted for
  cheap schema-equality checks.

## Control flow

1. **Mount.** `FlowEditor` calls `useGraphCanvasState([], [], graphRefreshingRef)`.
   A `seededRef`-guarded effect calls `loadGraphSnapshot` once with the
   caller's nodes/edges and canonical empty preamble/submodels. The real
   pipeline later arrives through that same action. A remount therefore
   cannot retain a prior document's persisted fields, saved baseline, or
   history.
2. **Render subscriptions.** `useGraphCanvasState` reads `nodes`/`edges`/
   `undoStack.length`/`redoStack.length` via selector-isolated
   `useGraphStore((s) => …)` calls. `App.tsx` separately subscribes to
   `s.preamble` and `s.dirty` the same way, so preamble edits or dirty flips
   don't re-render siblings subscribed to other slices.
3. **Drag.** React Flow emits a `NodeChange[]` per frame to `onNodesChange`
   (`useGraphCanvasState.ts`). A `position` change with `dragging: true` on a
   node not already marked dragging triggers exactly one `pushSnapshot()`
   (drag start); every subsequent position frame in that drag — and
   selection-only changes — go through `setNodesRaw(applyNodeChanges(...))`.
   `add`/`remove`/`replace` changes always push a snapshot first.
4. **Structural edits** (connect, delete, paste, edge-join swap) are driven
   by `hooks/useNodeHandlers.ts`, `hooks/useEdgeHandlers.ts`, and
   `hooks/useKeyboardShortcuts.ts` calling the history-aware setters exposed
   here. Paste treats copied identities as stale because every pasted label
   changes: it resolves the complete cloned node/edge batch through the
   server-owned editor-identity adapter before one atomic graph commit. A
   resolver failure, malformed result, superseding paste, or intervening
   structural change leaves graph and history untouched and reports the failure.
   A copy (paste, Duplicate) is built from the original's authored data only:
   no underscore-prefixed field (`_recoveryId`, `_columns`, identities, ...)
   is carried to the copy.

   **Creation after identity resolution (`hooks/createAfterIdentity.ts`).**
   Every creation that resolves server-owned identities before committing —
   Duplicate, Create Instance, palette drop, connection drop, Edge Join
   insertion and paste — goes through `createAfterIdentity`: it captures the
   document and view on the canvas (the source file and execution generation,
   which a reload or an adopted live update advances, and the submodel view's
   entry, null at the root), the graph's `structuralFingerprint`, every node's
   name, and the authored data (every field but the underscore-prefixed ones,
   compared by reference) of the nodes the creation was computed from, takes
   the kind's request serial, resolves, and then applies the creation to the
   graph as it is now, or refuses it with one error toast when a newer request
   of the kind started, another document or view replaced the canvas (even one
   with the same structure), the structure changed, a node was renamed (the
   creation's name was allocated against the names, and an edge's input name
   copies its source's), or a node it depends on was edited. A selection, drag,
   measurement or preview column stash replaces the graph object but changes
   none of these, so it no longer
   refuses a creation; every apply adds to the live graph rather than replacing
   it with the captured one, so such a change is kept. Edge Join insertion
   depends on the split edge's target, whose input mapping it rewrites, and on
   the sources of its new edges, whose outputs those edges name; its
   apply takes the new node, the rewritten target and the replacement edges
   from the resolved insertion and everything else from the live graph. `App.tsx`'s
   own `handleSwapEdgeJoinInputs` is a concrete example: it calls
   `pushSnapshot()` once, then applies the swap's resulting nodes/edges via
   the *raw* setters — deliberately, so the whole swap is one undo entry
   despite not using `setNodesAndEdges`.
5. **Selected-node commit (`useGraphCommitController`) — capture, resolve,
   preflight, then commit.** The controller is the only authority for config
   and label request identity. It increments a monotonic generation for the
   target node and captures the current root graph, definition registry, and
   editor-document identity before starting any asynchronous identity
   resolution. A resolver failure, a newer request for that node, a document
   replacement, or any intervening graph/registry replacement retires the
   candidate without mutating graph or history.
   A request-input config update (a Quote Input's or a Workbench Input's) is
   accepted into the node's **pending draft** before its identities resolve.
   `onUpdateNode` preflights the update against the committed graph — a refusal
   returns `{ ok: false, error }` and leaves any draft unchanged — then makes the
   update the node's draft, publishes it in `pendingNodeData`, and launches
   resolution of the whole draft. `App.tsx` lays the published draft's `config`
   over the panel node, so `NodePanel` and the editor build the next update on
   the last accepted one rather than on the committed config, and independent
   edits made while replies are outstanding accumulate in the draft. The newest
   draft owns the commit: a reply for a draft that a newer update has replaced —
   a success or a failure, arriving before or after the newer draft's — changes
   nothing, reports nothing and settles `{ ok: true }`, because the newer draft
   carries its edits. The newest draft's resolved result commits as one undo
   entry and retires the draft. Its failure — a resolver error, a malformed
   result, a refused final preflight, or submodel definitions still changing
   after the retries below — retires the draft, so the editor shows the committed config
   again, and is reported by toast; nothing committed earlier is rolled back. A
   change to the node's own label, type or config while the draft resolves (an
   Undo, a Redo, a sync frame) lets go of the draft, as every panel draft lets
   go when the value moves under it: its reply commits nothing and the editor
   shows the node as the store holds it. A change only to the submodel
   definitions the draft is resolved against resolves it again, up to three
   times. A rename of the node issued after the draft's request, a document or
   editing-capability change, and unmount supersede the draft: its reply commits
   nothing and reports that the update was superseded, and a document or
   capability change also withdraws every published draft at once, so no edit
   in the next document builds on one. Every request-input update resolves its
   identities; none is committed on the strength of an earlier resolution.
   Once current, it asks
   `nodeUpdatePlan.ts` to compute the complete tentative result before any
   store mutation: the new config and `applyApiInputConfigChange`'s edge
   rebind/prune outcome (owned by `utils/apiInputPorts.ts`). For a frame
   rename, occurrence edges only rebind their external `sourceHandle` because
   the shared definition is already keyed by public port id. Ordinary targets
   additionally migrate `input_scenario_map` keys, `input_mapping` entries and a
   Quote Response's `output_mapping[].source_port`, and a coded ordinary polars transform whose input was renamed
   records the binding `input_mapping[<old name>] = <new name>` (identity
   entries are dropped, an emptied mapping is removed): a rename never edits
   `config.code`, so the transform's parameter names and body stay exactly
   as authored while the edge carries the new name. When renaming a submodel
   occurrence, the candidate node sets both `data.label = name` and
   `data.config.alias = name`. Identity resolution carries `alias: name`. The
   controller refuses the rename without committing if the resolved
   `_functionName` differs from `name` (error: `Occurrence names must be
   identifiers; use "<functionName>".`) or if another node in the root graph
   already uses `name` as an id, label, or submodel alias (error: `"<name>" is
   already used by another node.`). Otherwise, `reconcileSourceEdges` re-attaches
   outgoing edge identities from the refreshed source handles, and the update
   planner rebinds downstream consumers (`input_mapping`, `input_scenario_map`,
   `data_input`, `banding_source`, `ratebook_input`) from the old alias to the
   new one without code changes. Changed authored fields or definition
   interfaces retry against the live graph within the same editable document
   (up to three attempts); positions, selection and preview metadata never
   invalidate it. A changed document, editing capability, unmount, or newer
   request for the same node cancels the operation without retry; a newer
   update of a request input's draft carries the replaced draft instead, as
   above. The pure preflight checks
   each affected executable target's post-commit input-name set — edge names
   and the logical names they resolve to — for duplicates. On a collision the commit
   returns `{ ok: false, error }` and **nothing mutates** — no snapshot, no
   config, no edges, no mappings; `NodePanel` passes the result through
   `OnUpdateConfig` so the ApiInputEditor surfaces `error` inline at the
   label field (see
   [frontend-node-editors](../frontend-node-editors/low-level.md)), clearing
   it on the next successful commit. On success the whole tentative result —
   the migrated root nodes, edges, and canonical definition registry — lands
   through the single history-aware combined setter
   (`setNodesAndEdgesAndSubmodels`, one snapshot) plus the selected-node view
   update, as a single undo entry; undo restores root and nested state
   coherently, never a root-only revert.
6. **Store internals, history-aware path.** Every history-aware setter commits
   through `commitGraphChange`, which, when the change moves the authored
   (persisted) fingerprint of the state before it — computed afresh, since a
   drag's position-only raw updates leave the cached `persistedFingerprint`
   behind — calls
   `pushSnapshotInternal()` (deep-clones the pre-mutation state — nodes,
   edges, preamble, and submodels — via `captureGraphSnapshot`, which
   delegates to `cloneGraphSnapshot` in `graphSnapshot.ts`; React Flow
   presentation and volatile preview/trace fields never enter history, while
   server identities remain available when a snapshot is restored. The stack evicts the oldest entry once
   `undoStack.length >= MAX_HISTORY`) and clears redo — a change of no authored
   state (a selection, a generated step-code refresh) records no step and keeps
   redo — then always recomputes
   `persistedFingerprint` and `dirty` (via `computeDirty` against
   `lastSavedSnapshot`/`savedPersistedFingerprint`), recomputes
   `panelContextFingerprint`/`Version` only if `computePanelContextFingerprint`
   (hashed over `PANEL_CONTEXT_NODE_DATA_KEYS`: label, description,
   nodeType, config, code, func_name, `_columns`, `_availableColumns`,
   `_schemaWarnings`, `_notes`, and a boundary card's `ports`) changed, and
   recomputes `structuralFingerprint`/`Version` only if
   `computeStructuralFingerprint` (sorted `id:hash` pairs via
   `shallowNodeDataHash`, whose input keys include a boundary card's `ports`,
   plus sorted edge endpoint/handle keys, the preamble, the global constants,
   and each submodel definition's ports and file with its child graph hashed
   the same way) changed. So a submodel-only change, such as Undo at the root
   reverting a drilled visit, advances `structuralVersion`, while preview
   results written into a definition's child nodes do not.
7. **Store internals, raw path (`setNodesRaw`/`setEdgesRaw`).** Three
   fast-path tiers, cheapest first: (a) `hasOnlyNodeUiFieldChanges` /
   `hasOnlyEdgeUiFieldChanges` (selection-only, comparing a fixed
   `REACT_FLOW_NODE_UI_FIELDS`/`REACT_FLOW_EDGE_UI_FIELDS` set) — returns
   just the updated array, nothing else recomputed; (b)
   `hasOnlyNodePositionChanges` — recomputes only `dirty` via
   `computeDirtyForPositionOnlyNodes` (position-vs-saved-position
   comparison), skipping fingerprint/panel-context work entirely; (c)
   otherwise, the full recompute path identical to step 6 minus the
   snapshot push.
8. **`undo()`/`redo()`.** Pop the relevant stack. If the popped entry
   `isVcEntry`, set `vcBusy: true`, optimistically move it to the opposite
   stack, run its async `undo()`/`redo()` closure, and on rejection restore
   it to its original stack (retry path) before clearing `vcBusy` in
   `.finally`. If it's a `GraphSnapshot`, synchronously swap
   `nodes`/`edges`/`preamble`/`submodels` to the target snapshot,
   recompute all three fingerprints and `dirty` from it, and push the
   *current* (pre-undo) state onto the opposite stack via
   `captureGraphSnapshot`. Every push to either stack goes through the same
   `MAX_HISTORY` cap.
9. **Whole-document load and `markSaved(snapshot?)`.**
   `loadGraphSnapshot(snapshot)` deep-clones the input, computes its
   structural, panel-context, and persisted fingerprints, installs all four
   graph fields, records a separate clone as `lastSavedSnapshot`, copies the
   persisted fingerprint to `savedPersistedFingerprint`, sets `dirty=false`,
   drops the graph snapshots from `undoStack`/`redoStack` (VC entries stay), and increments
   `structuralVersion`/`panelContextVersion` once regardless of fingerprint
   equality. Versions are never reset: a document switch that changes only
   submodels must still receive a fresh preview/result-cache identity.
   A load shows the main pipeline. With `{ keepOpenSubmodel: true }` it keeps the open
   submodel, in the same transition, when the new document still holds that occurrence of
   that definition (the check Undo and Redo make, shared with `restore`): the canvas is the
   occurrence's projection of the new document (`projectSubmodelFocus`, with no previous
   annotations, which the load drops), and `readOnly` is read again. When the occurrence is
   gone, or its instance id now names another definition, the load shows the main pipeline
   and toasts "The submodel that was open is gone, so the main pipeline is shown."
   `markSaved(snapshot?)` captures `lastSavedSnapshot` (defaults to the
   current state) and `savedPersistedFingerprint`, then recomputes `dirty`.
   Loads use the atomic load action directly; `markSaved` remains the
   successful-save boundary.
10. **Panel context refresh and chrome drag isolation.** `usePanelGraphContext`
    rebuilds its snapshot only when `panelContextVersion` changes (a `useMemo`
    keyed on it, reading fresh `nodes`/`edges` from `useGraphStore.getState()`
    at that moment). `App.tsx` passes this snapshot's `allNodes`/`edges`, plus
    the store-subscribed `submodels` and `preamble` values, into
    `<GraphProvider>` wrapping `NodePanel`, and memoises `Toolbar`,
    `NodePropertiesPanel`/`NodePanel`, and `ActiveNodePreview`/`DataPreview`
    with stable callbacks (`useTracing` and `useSubmodelBoundaryEditing` read
    live `nodes` via refs inside their action callbacks rather than recreating
    callbacks per drag frame) so `Toolbar`, `NodePanel`, and `DataPreview`
    render at most once during a multi-frame node drag.
11. **`PipelineNode` render.** Checks `isKnownNodeType(nodeData.nodeType)` and
    delegates an unknown `nodeType` to `UnavailablePipelineNode` instead of
    falling back to Transform metadata; for a known type it reads `accent`/
    `Icon`/`typeLabel`/`typeName` from `NODE_TYPE_META` and derives card
    shadows, outline, border, and opacity through `deriveNodeCanvasFlags`
    (`nodes/nodeCanvasStyle.tsx`, shared with `SubmodelNode` and
    `SubmodelPortNode`). One api-input frame list is computed, memoized
    on `config` identity: `frameLabels` via `apiInputFrameLabels(config)`
    (eligible frames, no minimum count) — it drives the handles AND the
    body rows, so they cannot diverge. Its collision-safe serialised
    signature (`JSON.stringify` — labels are validated identifiers now,
    but the serialisation stays collision-safe by construction, same
    rationale as `columnFingerprint`'s length-prefixing) and the live
    `edgeJoinJoinHandlePosition` drive a
    `useUpdateNodeInternals(id)` effect so React Flow re-measures handle
    positions whenever port topology changes.
    **Every node renders at full detail at every zoom.** There is no
    level-of-detail switch: a reduced body would hide an api input's emitted
    frames and truncate node names — losing exactly the structure a
    zoomed-out view exists to show. The generic body-name row is
    right-aligned on the card, so its single-frame/node name follows the same
    visual convention as labelled multi-frame outputs. An api-input with ≥1
    eligible frame renders the frame-row body:
    one relatively-positioned row per frame carrying a right-aligned
    truncating name in the same 13px semibold primary-text typography as
    node names (full name as `title` tooltip) and that row's labelled
    source `Handle` (id = the frame's raw label, a sole frame included),
    absolutely positioned at the row's vertical midline with its dot
    centred on the node's right border. The instance name is
    suppressed in that body; the trace-value pill, when active, renders
    above the rows. Zero eligible frames suppresses the instance name, shows a
    muted, right-aligned "No emitted frames" line, and renders no source handle.
    `_SourceHandle` supplies every output-producing ordinary node's single
    right-edge handle and is mounted inside the relative body-name row; that row
    reserves the same 12px source-side inset used by `FramePortRows`, so the
    handle centre, semicircle, and edge path sit directly beside the name rather
    than at the whole card's vertical midpoint. API inputs with emitted frames
    get their handles only from their frame rows; zero-frame API inputs and
    sink-only nodes render no source handle. Ordinary and row-owned source
    handles use the shared `output-origin-handle` class plus their node accent; its
    `::before` marker is a 10×10px circle centred on the handle, sharing one
    size/outline/radius rule with the standard hover marker. Its 2px
    `--bg-elevated` outline surrounds a fill mixing 70% of that handle's node
    accent with 30% `--text-primary`. `clip-path` hides its exterior half at rest;
    hover reuses that same pseudo-element, removing the clip and strengthening
    its fill to the node accent while the real handle remains transparent at its
    2×2px geometry. Edge geometry and the 28px `::after` hit
    area remain unchanged. `_SourceHandle` renders one unlabelled right-edge
    handle; the frame rows own every labelled api-input handle. Positional
    `output-connector[<idx>]:<node label>` test
    ids follow the visual top-to-bottom order, and the name
    span keeps its `api-input-body-label-<label>` test id. Edge-join nodes
    short-circuit to an entirely separate marker/pill render before the
    ordinary card renders at all. Every other ordinary card uses one relative
    default port row. When input-capable, it composes `DefaultInputPort` on the
    left (`pl-3`/−12px inset, canonical `__default_target` at the row midpoint,
    exact lowercase `inputs` in 11px `--text-muted`) while the existing
    node/output name and optional source handle occupy the right side of that
    same row. Source-only cards omit only the input content, not the shared row.
    Named target rows keep their public labels and use the same
    `input-origin-handle` class. Its matching pale-accent `::before` marker clips
    the left half of the same centred 10×10px outlined circle, mirroring the
    output marker's clipped right half while
    preserving the same handle centre and 28px hit area. The drilled Output boundary reuses this default
    row; edge-join and unavailable-node target handles retain their specialised
    rendering. `DefaultInputPortRow` wraps the same input content only where no
    output-side content exists, such as the drilled Output boundary. The canvas
    status projection promotes a
    backend `ok` result to the client-only `warning` state for the requested
    node whenever its completed run displays an execution warning, and for any
    node explicitly implicated by that diagnostic (for example an unprojected-
    streaming boundary or memory-pressure event), placed by the address the
    answer or its metrics give the key (`executionWarnings`); a key neither
    addresses is not placed. `PipelineNode` likewise treats
    an `ok` result carrying schema warnings as warning-complete. Both paths use
    one yellow completion dot rather than a green success dot plus a duplicate
    warning dot. A schema warning without a completed status remains a
    standalone yellow dot, and running/error retain their existing precedence.
    Edge-join status and standalone warning dots sit inside the visible marker
    ellipse rather than outside its right edge.
12. **Node delete (`useNodeHandlers.handleDeleteNode`).** Calls
    `setNodesAndEdges` once (node filter + edge filter closed over the same
    call, one undo entry), nulls `selectedNode`/`previewData` if they
    referenced the deleted node, and then calls `clearNode(id)` in the same
    task, as the keyboard delete does: React renders both store updates
    together, so no render shows the node without its cached result. Also clears `renameDialog`/
    `submodelDialog` if either referenced the deleted node.
13. **Connection candidate and commit (`useEdgeHandlers`).**
    `onConnectStart` records an active endpoint only when the gesture begins
    at a source handle. Pointer movement asks `findEdgeIdAtPoint` for the
    uppermost edge under the pointer and runs
    `validateEdgeJoinInsertionCandidate` against the store's canvas (`canvasGraph`). The hook
    exposes only a compatible candidate edge id; repeated movement over the
    same edge is an identity-preserving state no-op, moving between valid
    edges replaces the id, and a node/handle, invalid edge, canvas exit, or
    non-source gesture clears it. `FlowEditor` decorates that edge in the
    derived render-only edge list and conditionally mounts a polite
    `role="status"` message whose text names the Edge Join insertion action.
    Neither representation is written to `useGraphStore`.

    `onConnectEnd` first clears the active source/candidate state, then reads
    `fromHandle`/`toHandle` types off the connection-end event to decide the
    shape of the gesture: source→source with a resolved target node inserts
    an edge-join via `insertEdgeJoinNodeFromSources`; source→target or
    target→source with a resolved target node calls `commitConnection`;
    source-with-no-target-node probes `findEdgeIdAtPoint` (a DOM hit-test
    via `document.elementsFromPoint`) and, if the drop landed on an edge,
    re-runs `validateEdgeJoinInsertionCandidate` through
    `insertEdgeJoinNode` before committing the rewrite. `commitConnection`
    special-cases an edge-join *target*: it resolves the canonical
    base/join role for the target handle, and rejects a second input to an
    already-filled role or a third input overall. The role-bearing edge is the
    sole authority; no source node id is copied into node config. It pushes one
    snapshot before applying the edge via the raw setters. Before an ordinary
    edge or an edge-join role edge enters
    live state or history, `attachEditorEdgeIdentities` derives its exact
    `_inputName` from the source node's server-owned default/handle metadata.
    Missing or malformed source identity produces a visible error and leaves
    nodes, edges, and history untouched; the browser never reconstructs an
    executable name from a label. A successful edge-join insertion (either path) also
    selects the new node, clears trace, and cancels any in-flight preview.
    Splitting preserves the original edge's `sourceHandle` on the new base
    edge and `targetHandle` on the new downstream edge, and preserves the
    dragged source's handle on the join-role edge. When the downstream target
    is an ordinary Polars transform, the rewrite also records its former
    executable input name as a stable logical name in
    `input_mapping={logical_name: new_edge_name}`. A repeated split updates the
    existing mapping value instead of nesting or renaming the logical key;
    existing unrelated entries are preserved. Input names are derived through the same `edgeInputName`
    contract as connection validation, including API-frame and collapsed
    submodel public-output-label identities; callers supply the current submodel
    definitions needed to resolve those boundaries. An unresolved or malformed
    identity fails before any graph rewrite or id allocation.
    Failure leaves graph,
    selection, and history untouched; an edge-targeted failure uses the
    exhaustive reason-to-toast map, while a non-edge cancellation is silent.

    **Connection drop menu.** When a source-handle release resolves no target
    node and no edge, `onConnectEnd` asks `isPaneAtPoint`, which `FlowEditor`
    supplies as `isEmptyCanvasAtPoint` (`utils/canvasHitTest.ts`): true only
    when the uppermost element under the point is `.react-flow__pane` itself,
    so a node, handle, edge, `.react-flow__panel`, or an overlay such as the
    breadcrumb bar covers it. If the source node is not a `SUBMODEL_PORT`, the
    hook stores `connectionDropMenu = { x, y, position, source,
    sourceHandle }` — client coordinates, the `screenToFlowPosition` of the
    release point, and the dragged endpoint. `FlowEditor` renders
    `ConnectionDropMenu` from it while the canvas is editable; a pane click,
    Escape, or an outside mousedown calls `closeConnectionDropMenu`. The menu
    lists `CONNECTION_DROP_TYPES` (`nodeTypes.ts`): `EDGE_JOIN`, then
    `PALETTE_TYPES` without `SOURCE_ONLY_TYPES`, `OUTPUT`, and `EXTERNAL_FILE`, each with its
    palette icon, colour, name, and description; none is a `SINGLETON_TYPES`
    entry, so every item is enabled. The menu is clamped inside the viewport, focuses its
    first item, and moves focus with the arrow keys. Escape closes it
    wherever focus is: a document `keydown` listener prevents the event, so
    the window-level canvas shortcuts skip it.

    `createNodeFromConnectionDrop(type)` closes the menu and builds the node with `appNode`
    at `position`. The candidate edge targets the default handle, or
    `EDGE_JOIN_BASE_HANDLE` for an Edge Join, and is checked with
    `validatePipelineConnection` against the store's canvas plus the new node
    before any identity request; a failure reports through the
    connection-rejection toast and allocates nothing. The new node's identity
    is resolved alone, then the edge's `_inputName` is attached with
    `attachEditorEdgeIdentities`. If the graph's structure changed while
    identities resolved, the creation is refused with the palette drop's toast
    (`createAfterIdentity`).
    Otherwise one `pushSnapshot` precedes the raw node and edge setters, the
    new node is selected exclusively and opened in the panel, and trace and
    any in-flight preview are cleared, as for an edge-join insertion.
14. **Palette drop (`useEdgeHandlers.onDrop`).** Parses the drag event's
    `application/reactflow-type` and `application/reactflow-config` payloads;
    a config JSON parse failure or a non-object payload toasts an error and
    creates nothing. On success, builds the node via `appNode`, selects it
    exclusively (`selectOnlyNode`) and sets it as the panel's selected node. A
    Workbench Input or Output is dropped with its plain default config: its ports are
    the tables the workbench store fetched ([workbench](../workbench/low-level.md)).
15. **Pipeline load (`usePipelineAPI`, mount effect).** Calls `loadPipeline`
    with a cold-start retry policy (`INITIAL_PIPELINE_RETRY_POLICY`, 6
    retries at 250ms base delay); the response is validated through
    `parsePipelineEditorDocument` before touching the graph. `loadPipeline`
    returns the raw document together with its required
    `x-haute-document-fingerprint` header (a missing or blank header throws),
    and `adoptPipelineDocument(document, documentFingerprint)` records that
    fingerprint in the document-status store with the document's status;
    repair and scoped-save adoptions pass `null`. On success, the hook
    canonicalises an omitted/null preamble to `""` and submodels to `{}`,
    requires a non-null `source_revision` for a live document (blankness is not checked), copies
    `preserved_blocks`/`source_revision` into their request-facing refs,
    updates the matching refs, then calls `loadGraphSnapshot` once with
    normalised edges and all four persisted fields. That one transition
    makes the response the clean saved baseline and clears history; no
    sequence of raw setters plus `markSaved` is permitted for a document
    load. It then seeds `nodeIdCounter` from `computeNextNodeId`. Aborted via
    `AbortController` on unmount. The initial view fit is not React Flow's
    `fitView` prop, which resolves on the first batch of node measurements and
    fits only the nodes measured by then: `InitialViewFit`, rendered inside
    `<ReactFlow>`, waits for React Flow's `nodesInitialized` (every controlled
    node carries measured dimensions) and then calls `fitView({ padding: 0.15 })`
    once per mount of the editor canvas (a remount after the comparison view
    starts from a fresh viewport and fits again); later initialisation flips
    within a mount (a node added, re-measured, or a document replaced) never
    re-fit through it.
16. **Preview fetch (`usePipelineAPI.fetchPreview` →
    `fetchPreviewImmediate`).** `fetchPreview` cancels any in-flight
    request/debounce; under `useUIStore.calculationMode === "manual"` it
    then paints the stored preview matching source+rowLimit (or `null`) and
    returns without a request, and the node-data-epoch refetch effect is
    skipped. Otherwise it paints cached data (or a `"loading"` placeholder)
    immediately, then debounces (`options.debounceMs ?? 200`) before calling
    `fetchPreviewImmediate`. That function snapshots `rowLimit`/
    `activeSource` and the node-data epoch
    (`useNodeDataStore`) once, checks the node-results cache for a hit
    matching source+rowLimit; if the cached entry also matches the current
    `structuralVersion` and was requested at that epoch it short-circuits with
    no network call, otherwise it shows the cached data while re-fetching in
    the background. The stored entry records the epoch the request was sent
    under. A response whose `seed_plan` lists a `captured` entry announces its
    captured generation ids once it has been applied, before the preview stops
    being busy; the announcement raises the epoch only for a generation the
    store has not seen. If the announcement raised the epoch and the epoch still
    equals the one the stored preview is current at, the entry is first
    re-stamped to the raised epoch (`advancePreviewEpoch`), so the preview's own
    capture never fetches it again; if something else moved the epoch while it
    was in flight, it keeps its request epoch and is fetched again at once. A
    superseded response raises the epoch only then. `refreshPreview`'s upstream
    previews and `previewNodeFrame` announce their captures too. An upstream
    preview is not stored, and a frame preview is stored only when its frame is
    the one the node previews (below). A frame preview keeps the epoch it is current at — stamped one past
    its request epoch only when its announcement raised the epoch and nothing
    else moved the epoch, keeping its request epoch otherwise — and its frame
    beside the object the panel shows. A separate effect fetches the displayed
    preview again — a frame
    preview for its frame through `previewNodeFrame` — whenever it is the stored
    entry or such a frame preview, no request for it is running, and its epoch
    differs from the store's — a snapshot was
    published, widened, refreshed, or cleared after its request; a refetch
    whose seeds did not change is a backend cache hit, and one that fails
    shows the preview error. Other nodes' stored previews are fetched again
    when next displayed.
    The frame a node previews (`previewPortLabel`): a Workbench Output's, a
    Quote Input's and a Workbench Input's is the table last chosen in its
    preview's frame select (`previewNodeFrame` records each node's choice for
    the hook's lifetime) while that table is still one of its ports (the
    workbench's tables, or the request input's emitting tables), else its first.
    So Refresh, an automatic recalculation and selecting the node again keep the
    table chosen. A stored
    preview is shown by `fetchPreview`, the cache-first check and a stop's
    restore only when its `selected_frame` is that frame, and a preview's
    requested columns are the frame's (`_frameColumns`) where the node has them,
    else its `_columns`.
    Before any network preview is sent, the request asks the backend which
    inputs the preview reads (`previewInputs`, `POST /api/pipeline/preview/inputs`
    — none above a shared snapshot it seeds from, none outside its lineage) and
    awaits the dynamically loaded `ensureInputSnapshots` on just those graph
    nodes — its cache-preparation code loads only when a preview requires it,
    rather than during initial application startup. Those missing snapshot-backed
    inputs are built or joined first (see the caching spec) — and an ensure
    failure surfaces as that node's preview error; `refreshPreview` (for the
    union of its target and stale upstream previews) and `previewNodeFrame`
    gate the same way.
    If the graph changes during this preparation — an editor settling its
    node's config, such as the Apply editor mirroring its loaded artifact,
    commonly lands in the `previewInputs` round trip — an otherwise current
    node preview is prepared again for the graph as it now is, as a new request
    (so the abandoned one can neither paint nor end the new one's busy state),
    up to `MAX_PREVIEW_PREPARATION_RESTARTS` (2) times; a graph that keeps
    changing stops with a visible instruction to refresh. It never executes the
    obsolete graph or leaves the loading placeholder stranded.
    A newer request, changed document fence, or deleted node retains ownership
    of its current panel state, so late preparation cannot restore that node.
    Structured Quote Inputs participate in this automatic preparation only
    after their config declares `tables`. A newly added Quote Input with a
    path but no inferred/authored schema must not block other node previews.
    Once `tables` is present, schema validation failures remain visible;
    explicitly previewing an unfinished Quote Input still receives its normal
    execution validation error.
    A failed preview request renders as that node's preview error with
    `executionErrorDetailMessage`'s text when the detail yields one (so a
    memory-limit 507 reads as plain language — see
    [frontend-modelling-optimiser-ui](../frontend-modelling-optimiser-ui/low-level.md)),
    else the string detail, else the thrown error's message.
    `previewNode()` resolves into `resultToPreview`. Every write of
    `_columns`/`_availableColumns`/
    `_schemaWarnings` onto node data — the direct-fetch path, the
    schema-map path (`applyPreviewSchemaMapsToNodes`), and the
    stale-upstream gap-fill in `refreshPreview` — also stamps
    `_columnsSource` with the `activeSource` snapshotted at that fetch's
    start, so the stash records which source it's actually valid for. A
    separate effect (`useEffect(() => setNodesRaw((nds) =>
    invalidateStaleColumnStashes(nds, activeSource)), [activeSource,
    setNodesRaw])`) runs on mount and on every `activeSource` change:
    `invalidateStaleColumnStashes` scans for any node with a column stash
    (`_columns`/`_availableColumns`/`_frameColumns` defined; a submodel
    occurrence and a drilled view's Input card hold only per-frame columns)
    whose `_columnsSource` doesn't
    match the current `activeSource` — including a stash with no
    `_columnsSource` at all, treated as unknown provenance — and only calls
    `setNodesRaw` (a new array) if at least one node qualifies; a no-op
    scan returns the input array unchanged. A qualifying node has
    `_columns`/`_availableColumns`/`_frameColumns`/`_schemaWarnings`/`_columnsSource`
    deleted from its data via destructuring, returning it to the
    pre-preview state. The same scan runs over the pipeline's own nodes behind an open
    submodel (`setRootNodesRaw`), whose stashes seed the Input card on the
    next drill-in (`columnStashSourceIdentity.test.ts`).
17. **No downstream cascade.** A preview previews its target and nothing
    below it. The response's `node_columns`/`node_available_columns`/
    `node_frame_columns` maps already carry every *ancestor*'s schema — the
    preview route asks the executor for them with
    `include_schema_metadata=True`, which resolves them without
    materialising those ancestors — and `applyPreviewSchemaMapsToNodes`
    writes them onto node data. The workbench's pricing of its sample carries none of these
    maps; the canvas reads them from its own previews only. The maps name nodes by runtime key, each placed
    on the canvas by the address the answer gives it (`keysOnCanvas`,
    `placeAddress`; never by reading a key): inside a submodel occurrence a
    child's columns are those of the key addressed to it, and on the main
    pipeline a collapsed occurrence's own entries (its output ports' columns)
    describe its card, never its children's. The Input card, which runs
    nothing, gets `_frameColumns` keyed by port, each the columns of the
    endpoint the answer's frame provenance names for that port of this
    occurrence (`boundaryInputFrames`: its frame for the endpoint's handle,
    else its flat columns). Ports a preview did not reach keep their columns
    while the source is unchanged (`drilledPreviewColumns.test.ts`). The node
    statuses an answer gives are placed the same way, in the view the request
    was sent from, and a collapsed occurrence's card shows the worst of its
    children's (`canvasNodeStatuses`). The maps' pipeline nodes are
    recorded on the pipeline's own nodes behind the open submodel
    (`recordRootPreviewColumns`), so they return with it; drilling into an
    occurrence again starts the Input card from the feeding root nodes'
    source-tagged stashes (`buildSubmodelViewGraph`), which a preview served
    from the cache, sending nothing, would otherwise leave empty. The readers of a column stash are: an
    editor, which reads its own node's `_columns` or an upstream source's
    through `NodePanel.edgeSourceColumns`; the save-time edge-join gate,
    which reads *any* join's two inputs and therefore only reports a
    missing key for a stash stamped with the current structural version and
    source (`EdgeJoinColumnsFence`); and the canvas warning badge
    (`PipelineNode`, `_schemaWarnings`), refreshed lazily by the next
    preview at or below that node. For editors, a descendant's columns are
    never read before that descendant is previewed in its own right, so
    refreshing them eagerly materialised frames to produce metadata that
    was always recomputed anyway, and captured those frames into the shared
    node-data cache for nodes the user was frequently about to change.
    `usePipelineAPI.noDownstreamPreviews.test.ts` pins the absence,
    including for a response that genuinely changes the target's columns —
    the condition the removed cascade fired on. `refreshPreview`'s
    stale-upstream gap-fill is the one place a preview request fans out
    into several, bounded by `PREVIEW_FANOUT_CONCURRENCY_LIMIT` (4).
18. **Save (`usePipelineAPI.handleSave`).** Saves the document whatever the view
    shows: the pipeline's own nodes and edges (`documentGraph()`, also while a submodel is
    open), every definition, the preamble and the constants, to the pipeline's file (the
    document status's `sourceFile`, never the open definition's), so a save inside a
    submodel saves the whole pipeline and leaves the view as it is. Runs
    `validateConfigRefs` (warns, does not block) and `findFirstInvalidEdgeJoin` (blocks with
    an error toast if invalid) over the pipeline's own nodes and edges, as from the main
    pipeline. Sends each part of a node that is as the saved baseline holds it with
    its saved form, and every other part (edited, or of a node the baseline does not
    hold) without one: a stepped node whose steps are the baseline's with the code the
    baseline saved for them, never the live node's own copy, a cache Undo and Redo
    restore with whatever rendering it held, and a node whose settings are the
    baseline's with the settings' saved text (`utils/documentRequest.withSavedForms` and
    `documentRequestGraph`; [codegen](../codegen/high-level.md), "Which parts a request
    reads"). Captures that document as the snapshot for the successful
    saved baseline, then projects a separate immutable canonical request graph.
    That request recursively strips React Flow presentation and every
    underscore-prefixed node/edge field; the live snapshot keeps its authoritative
    identities. The
    request also sends `preservedBlocksRef.current` unchanged.
    It then stamps the attempt with
    `++saveRequestSeq.current`. On a successful `savePipeline()` response,
    calls `markSaved` with `savedSnapshot` given the response's `saved_parts` (the saved
    form of each part the server read and wrote, `withSavedParts`) only if this request's id
    is still the newest applied (`saveRequestId > appliedSaveSeq.current`), then updates
    `useGitStore`'s last-save SHA and notifies its history-changed
    subscribers and, unless a distinct intervening watcher revision arrived,
    replaces `sourceRevisionRef.current` with the committed `source_revision`.
    If a watcher frame received while the request was in
    flight carries either the starting revision or that committed revision,
    the response also restores `graphSynchronized` and clears the watcher
    conflict banner; a different intervening revision remains authoritative
    and blocked. The success toast is followed by one warning toast for
    each backend save warning, including incomplete transforms found in either
    the root graph or an embedded submodel definition. Never throws; resolves
    `false` on any failure after toasting the detail.
    Every save is a keyed write (frontend-shared, "Keyed writes"): it names an
    `operation` (`operationKey`), which makes a repeated save write once
    (`POST /api/pipeline/save` answers a repeat of a save that committed with that
    save's response, after a server restart too), and it is held in memory per
    pipeline file (`sendHeld` on `memoryHold`, by `sourceFile`) with the snapshot it
    sent and the revision it was based on. A Save made while another of the same file
    is under way waits for it to settle, so it is built on the revision that one
    answered and never sends a held save twice at once. A save whose fate is unknown — no answer, `ApiTimeoutError`, an
    answer of 500 or more, or one that does not parse — is reported as a failed save
    and stays held. The next Save first sends the held save again, exactly, under its
    operation, unless what it would send is the held save's request (then that is the
    save sent). The held save's answer is handled as its own: acknowledged under the
    same `saveRequestSeq`/`appliedSaveSeq` and observed-revision fences, marking its
    snapshot saved, so edits made since stay dirty; then, while the graph is still
    dirty or the save would send other than the held one did (its sources, its active
    source), the save is built again on the revision it answered and sent under a new
    operation. A save that lands drops the warning of a save that stopped part-way from
    the document's status (`acknowledgeSave`): the document on disk no longer has it. A held save refused as stale (another writer saved before it, and it
    never landed) sets the reload banner and sends nothing newer; any other refusal
    lets it go and the new save is sent; a held save whose fate is unknown again
    stays held, is reported, and sends nothing newer. A held save is dropped when the
    tab takes a document of its file from disk (a load, a reload, a document adopted
    from live sync). The browser never compares a document read back with what it
    sent.
19. **WebSocket sync (`useWebSocketSync`).** Connects to the credential-free
    `/ws/sync` URL; the browser supplies its HttpOnly same-origin cookie during
    the handshake. On open, sends a `resync` message carrying
    `useDocumentStatusStore`'s `documentFingerprint` when the store's
    `sourceFile` is the current source file (server skips replying if it
    already matches). The store is the only record of that fingerprint: the
    initial HTTP load seeds it, so the first connection after a page load does
    not receive, re-apply, toast, or re-fit an unchanged document; every
    accepted `pipeline_document_update` replaces it through
    `loadLiveDocumentStatus` (even when a dirty graph blocks the graph swap,
    since the status is accepted), and a `parse_error` clears it. Every accepted
    `pipeline_document_update` or `parse_error` synchronously advances a
    generation, and validated document nodes always carry finite display
    positions, so updates apply synchronously with no layout pass. Source
    matching tolerates absolute-vs-relative spelling, but if
    either side has an identity then both must resolve to the same file. A
    frame whose `document_fingerprint` is the accepted one while the graph is
    synchronized changes nothing and is dropped before any store is touched
    (a git action's broadcast or a forced resync of the document already
    shown). If the store is `dirty` and the frame's fingerprint is the document
    status store's `inStepFingerprint` (the document the canvas was last in step
    with, which a frame the canvas is not in step with leaves as it is), the
    canvas is in step again: the frame's status is adopted as synchronized
    (`returnInStep`), the revision ref takes its revision, the banner is cleared
    and the graph, with its unsaved edits, is kept (FEG-05). The frame's name
    violations are the ones its document was loaded with, which the edits may
    have cleared, so `returnInStep` bumps `nameRechecks` and the names are
    checked again against the canvas. Otherwise, if the store is `dirty`, the
    update is blocked and a sync banner shown instead of applied; the banner's
    Reload file is `reloadPipelineFile` (`hooks/useProjectDirty.ts`). Each bump
    of `resyncRequests` sends a `resync` without `document_fingerprint`, so the
    server always answers with the document on disk, as does the resync on
    (re)connect while the canvas is out of step with no unsaved edits (they
    were dropped while the socket was down). Otherwise the incoming `submodels` value must be a
    plain map, except that the backend's explicit `null` empty-collection
    representation is normalised to `{}`; an omitted field still fails
    loudly. Edges are normalised and partitioned by live endpoint/handle
    validity; all remain in graph state/save and one bounded warning
    describes the rejected partition. Validated document nodes always carry
    finite display positions, so external sync applies them directly with
    no generated layout. A
    `graphRefreshingRef` guard prevents React Flow's spurious
    `onSelectionChange` during the swap from clearing the open panel.
    Nodes, edges, submodels, and preamble are installed together through one
    `loadGraphSnapshot` transition, which also establishes the clean baseline
    and clears local history; preserved blocks and the required live
    `source_revision` refs advance with that same accepted update. A thrown
    error restores the request-facing refs before re-throwing into the outer
    catch, which toasts, while the atomic store transition leaves no partial
    graph to roll back. When adapting recovery graphs, `adaptRecoveryGraph`
    enforces the document invariant that every submodel node's authored id
    strictly equals its alias (`node.authored_id === config.alias`; a duplicate
    name is the one case where the recovery id carries a line suffix), throwing
    `${PARSER}: submodel node <recovery_id> id must equal its alias` if violated.
    A clean external document replacement arrives through
    `loadGraphSnapshot(snapshot, { keepOpenSubmodel: true })`. While drilled it keeps the
    open submodel when the new document still holds that occurrence of that definition: the
    canvas and the open panel show the definition's new contents, and
    `useSubmodelNavigation.handleDocumentReload` refreshes the breadcrumb's label and file
    from the new document. Otherwise the store shows the main pipeline with its notice, and
    `handleDocumentReload` resets the view stack to the pipeline level, clears the selection
    and the preview, and leaves the store's canvas, the pipeline's, as the load installed it.
    A change to another file leaves the open submodel as it is. A dirty document still
    blocks the replacement behind the sync banner.
    The hook returns a `WsStatus`: `idle` while sync is not enabled (the
    pipeline is loading or failed to load), `connecting` from enabling until
    the first attempt opens or fails, `connected` while a socket is open,
    `reconnecting` as soon as a socket closes (before any session probe that
    close starts has settled) while retries remain, and `disconnected` when
    retries are exhausted, the socket cannot
    be constructed, or the session has expired. Only `reconnecting` and
    `disconnected` mean the server is known to be unreachable; the toolbar
    shows "Offline" for those two alone.
    Reconnection backs off exponentially (`INITIAL_BACKOFF_MS` doubling to
    `MAX_BACKOFF_MS`, capped at `MAX_RETRIES` = 50). A `1008` close with a
    session-expired reason force-refreshes the HttpOnly cookie, then reconnects;
    only a failed refresh emits the session-expired event. An abnormal (`1006`)
    pre-open close also attempts bootstrap before continuing the bounded retry
    loop, covering local backend restarts without putting a secret in a URL.
20. **Submodel drill-in and boundary editing.**
    `useSubmodelNavigation.handleDrillIntoSubmodel` resolves a canonical
    occurrence by node id and its embedded typed definition, then asks
    `buildSubmodelViewGraph` for one collision-safe Input and Output card keyed
    by the occurrence id (which strictly equals its name and alias). The
    projection names every node and edge itself, with no server request: the
    children keep the identities the document (or the Create transform's
    identity resolution) gave them, `submodelPortIdentity` gives each card the
    identity the server's resolver gives a `submodelPort` node (its label as its
    name, and each declared port naming its own frame), and
    `attachEditorEdgeIdentities` names every edge from its source, so renderers
    never have to synthesize missing executable identities.
    Each declared input port
    becomes one labelled Input row and one edge per ordered target; each output
    port becomes one source-to-Output edge. Parent bindings are validated against
    `in__<name>`/`out__<name>` before projection. The child graph, synthetic
    edges, identities, and positions are all computed before any view stack,
    graph, source-file ref, or selection mutation, so a projection failure is
    atomic. A shared-definition
    toast names the number of affected occurrences.

    `useSubmodelBoundaryEditing` intercepts boundary connects/deletes before the
    generic edge handler and runs the boundary command for the gesture
    (`canonicalSubmodelBoundaryEditing.ts`). A command edits the definition's ports,
    children and edges from the document, mints unique names from the child's
    executable name (adding `_2`, `_3` on collision across both directions) for
    new exports, keeps both boundary-card positions, and leaves every
    parent occurrence's id, position, alias, and edges untouched but those a retired
    input removes. The definition it commits holds its children as the document does,
    in their authored form, so `commitSubmodelBoundaryEdit` refuses (throws) one that
    holds a canvas field rather than stripping it. Before an
    endpoint is removed or redirected, it scans all occurrences and rejects one
    atomic edit with a visible error if any changed public port is bound,
    reporting every affected occurrence and port. A successful result commits
    the view, definition registry, and the pipeline's own graph as one undo
    step (`commitSubmodelBoundaryEdit`). Parent input binding happens through the collapsed occurrence's one
    generic target. A drop derives the frame name from the source node's
    server-owned identity and looks it up in the definition's declared input ports
    (`definition.inputPorts.find(p => p.name === inputName)`). A matching name
    binds that declared port on an owner or copy, refusing an already bound match.
    For an instance with no matching name, the sole unbound input is chosen;
    otherwise the drop picker lists the unbound inputs, and commits after selection.
    With no unbound inputs it refuses with `Every input of <name> is connected`.
    The owner mints a previously unseen port name from `inputName` (adding `_2`,
    `_3` on collision across both directions) and appends an initially empty target
    list. All paths commit the parent edge already retargeted to `in__<name>`
    in the same history entry. The generic handle is interaction-only and is never
    accepted as a persisted or synchronised edge endpoint; invisible non-interactive
    named anchors at the same row provide React Flow geometry for canonical edges.
    The generic handle precedes those co-located anchors in React Flow's
    measured handle order so equal-distance hit testing selects the interactive
    socket rather than a non-interactive canonical anchor.
    Duplicate occurrence bindings, copy-only interface changes, malformed
    definitions, ambiguous identity maps, and missing source identities reject
    the whole operation without publishing a port or edge. The collapsed card
    never lists those named inputs. The drilled Input card is their multi-frame
    output and lists only declared named ports. Reconciliation
    carries forward only server-owned boundary-node identity fields whose
    handle keys remain valid and derives every rebuilt
    edge's `_inputName` from those identities before commit; it never publishes
    a fresh identity-less boundary projection. Missing/malformed identity or
    topology fails loudly. Every parent occurrence's source-handle identity map
    must have exactly the candidate definition's keys as well as non-empty
    values; stale extra keys force resolution just like missing keys. If an
    output-interface edit changes that exact set, the hook resolves the complete
    parent graph against the candidate definition registry before the atomic
    commit. Further boundary gestures extend the in-flight candidate and launch
    resolution for the accumulated edit, so the latest request includes every
    accepted gesture. Superseded responses and superseded failures are ignored; an
    externally stale or current failed resolution clears the pending candidate,
    reports the error, and leaves both published views unchanged. The
    candidate is a prepared transaction: it records the graph store's
    `semanticGeneration` when it is prepared, and the response guard compares
    it alongside the serial and drilled-identity guards. The generation
    advances with every change to the document but a move, and with every
    Undo, Redo, view change and load, so a superseding edit, Undo then Redo
    back to identical content, or leaving the submodel and opening it again
    discards the candidate, while a click or a move during resolution leaves it
    current. Committing it (and building a later gesture on it) keeps the
    layout the document has then (`withCurrentLayout`): the view nodes'
    `position`, `selected`, `dragging`, `measured`, `width` and `height`, the
    open definition's child positions and the pipeline's own node positions,
    by id, so a move made meanwhile is not reverted. A React Flow node batch
    inside an open submodel goes through `commitNodesChange`: its removals
    are one deletion command, and its other changes (a move, a drag's
    release, a selection) are part of that step when it commits at once.
    When it waits for server names, or is refused, they go to the canvas's
    own change handler at once, as any change does (a move landing as the
    canvas lands one), so the canvas never shows a gesture the batch already
    ended and the layout the commit keeps already holds them. A shared-node deletion whose
    commit went asynchronous reports `"pending"` and settles its caller through
    an `onSettled(committed)` callback, so selection, preview, cached-result and
    dialog cleanup only runs once the commit actually lands. The projection
    retains the two empty boundary cards, and the store refuses a canvas write
    that would remove one (`liftSubmodelCanvas`).
21. **Submodel create/dissolve.** Both handlers refuse to run while a drilled
    view is active (the graph store's `focus` set), toasting an instruction to
    return to the main pipeline — the same client-side gate as save — so the
    backend revision precondition is never triggered by a mis-scoped request.
    Both requests send `base_revision=sourceRevisionRef.current` and
    `preserved_blocks=preservedBlocksRef.current`. Create changes no local state
    until the response succeeds. Dissolve resolves the selected node as a typed
    occurrence and sends only `instance_id`. Each request uses the same
    recursive canonical-payload projection as Save, so live node/edge identities
    never cross a strict backend graph
    schema. Each successful raw canonical response resolves identities for the
    root graph and every embedded definition before replacing nodes, edges,
    definitions, and preamble through one history-aware store action. Definition
    hydration replaces only resolved nodes and edges while preserving every
    other child `PipelineGraph` field, including its preamble, preserved blocks,
    source file, name, and description. The transition updates the in-memory
    preserved-block ref, creates one undo entry,
    and leaves the persisted revision unchanged. The resulting dirty graph is
    written only by explicit Save. Other occurrences of the same definition
    remain collapsed and keep the registry entry; dissolving the final
    occurrence removes the definition only from the submitted graph, while
    Save later decides whether its managed child files are safe to delete.
    Any root or nested resolution failure leaves graph and refs untouched.
    A `409` leaves graph and refs untouched and surfaces the backend reload
    instruction.
22. **Breadcrumb navigate (`handleBreadcrumbNavigate`).** Shows the
    pipeline's own graph as the document holds it (`exitSubmodelView`; not a
    snapshot taken on entry and not a re-fetch), so declared exports, removed
    consumers, and explicit input mappings made inside the submodel appear on
    main.
23. **Comparison view mount (`ComparisonView`).** Freezes the current
    nodes/edges into local state once on mount (so the right canvas stays
    stable even if the live pipeline changes underneath). Fetches the
    historical pipeline via `getCommitPipeline(sha, sourceFile)` (the open
    document's `sourceFile`), then resolves its
    transient node and edge identities through `resolveEditorGraphIdentities`
    using the historical submodel registry; once both sides are available,
    `diffPipelineNodes` runs once (`useMemo`) and `prepNodes`
    stamps each side's nodes with `data._diffStatus` for `PipelineNode` to
    render. Each `ReadonlyCanvas` seeds its own local React Flow state once
    from `initialNodes`/`initialEdges` (the parent remounts it via `key`
    when the inspected version changes, not an in-place reset) and mirrors
    the shared `selectedId` onto its own `selected` flags so both canvases
    highlight a clicked node's counterpart.
24. **Recovery adaptation and minimal repair.** `adaptPipelineEditorDocument` is the
    sole recovery-to-React-Flow adapter. Unresolved declarations become
    `selectable: false` dashed presentation edges only when both recovery endpoint ids
    are non-null. `PipelineRecoveryBanner` exposes the bounded diagnostic list as an
    accessible navigator; a diagnostic of a declared connection (every connection code
    but `implicit_binding_ambiguous`, which a parameter name makes) carries a
    `Remove connection` button that opens `PipelineRepairDialog` with the
    `remove_connection` action for its `source_file` and `element_id`. A ready document's
    diagnostics are warnings, shown by the same banner as a notice with each one's message
    and remediation, editing and saving left open, while `NodePanel` resolves unavailable/blocked node diagnostic
    ids through `useDocumentStatusStore`. `usePipelineAPI` exposes the same validated
    document-adoption transition used by initial load for a successful repair response.
    `PipelineRepairDialog` performs no local node deletion: App adopts the returned
    document, updates request-facing source/revision refs, loads one fresh graph
    snapshot/history baseline, marks it synchronized, and only then closes the selected
    recovery panel. If the repair was launched from a drilled submodel, navigation
    metadata resets to the authoritative root without restoring the stale saved parent
    snapshot. Revision/plan errors do not call that transition. Although ordinary
    mutation remains fenced, `can_repair` independently admits this one document-level
    command. The dialog consumes only the strict validated DTOs from
    `frontend/src/types/pipelineRepair.ts`. Explicit update/reset actions share the
    confirmation dialog; see [node recovery actions](../server-api/node-recovery-actions.md).
    Failed literal submodel registrations retain an unavailable SUBMODEL card and
    disabled handles for authored connections even when no canonical definition exists.
25. **Active node reveal (`useActiveNodeReveal`).** `FlowEditor` passes
    `activePanelNodeId` to the hook and wires its `handleMoveStart` to React
    Flow's `onMoveStart`; `handleNodeSearchSelect` selects the node and calls
    `centreNode(nodeId, 0.8)` (`NodeSearch` itself no longer moves the view).
    A layout effect arms the hook whenever the active id changes or a centre
    request arrives: it records the node, a centred placement only when the
    request names the node that is now active (nearest otherwise), and that the
    first placement is still owed, then attempts it. Running in the layout
    effect of the commit that mounted the inspector means the attempt already
    sees the narrowed canvas. An attempt reads the node's
    `internals.positionAbsolute` and `measured` size from the React Flow
    store and the canvas's `clientWidth`/`clientHeight` from the store's
    `domNode`; a node not yet measured (a just-dropped node) or an unmounted
    canvas makes no move, and the measurement landing triggers the retry.
    `nodeRevealViewport` computes the target from the store transform, or
    from the target of a glide still in progress, so an overlapping check
    refines that glide instead of truncating it. The owed first placement,
    and any correction while a glide is in progress, animates for
    `NODE_REVEAL_DURATION_MS` (200) — with linear interpolation when zoom is
    unchanged, because d3's default smooth interpolation zooms out mid-flight
    and would turn a pan into a visible zoom pulse, and smooth interpolation
    for a node-search centring that changes zoom. Every other correction
    applies with no duration. A store subscription schedules at most one attempt per
    microtask when the store's canvas `width`/`height` or the armed node's
    measured size changes; attempts never run inside the store listener.
    `handleMoveStart` disarms only when React Flow reports a DOM event (wheel,
    mouse, or touch gesture); programmatic moves — the hook's own glides,
    `fitView`, auto-pan — report none and leave it armed. A null active id
    disarms.
26. **Box selection reset (`BoxSelectionReset`).** Rendered inside the
    editor's `<ReactFlow>`, it subscribes to the React Flow store through a
    selector that is `null` while `nodesSelectionActive` is false and
    otherwise the sorted, JSON-encoded ids of the selected nodes. A layout
    effect records the first key of each group — the box's own selection —
    and sets `nodesSelectionActive: false` as soon as the key differs, before
    the browser paints the group's rectangle over the new selection. React
    Flow's own gestures already end the group whenever they change the
    selection (pane, node, and edge clicks, Delete, the start of the next
    box), so the reset acts only on selections the editor sets through the
    controlled `nodes` prop; position, dragging, and dimension updates leave
    the key, and the group, unchanged.

## Edge cases and invariants

Asynchronous node identity edits belong to the document and editing capability
that admitted them. A changed document or read-only transition cancels the edit;
only authored-field changes within that same editable document may retry.
Obsolete save responses must not update the saved baseline, revision, or conflict
banner of a replacement document or a newer acknowledged save.

WebSocket synchronization follows the authoritative document's parent source,
including reconnect requests while a child view is open. A clean external
document replacement returns any drilled view to the authoritative root, clearing
its cached parent graph, selection, and breadcrumbs together. Dirty child edits
retain their canvas under the existing external-change fence.

The navigation reload callback accepts exactly `{ nodes, edges }`, with both
arrays required. Every accepted reload replaces both node and edge state; no
array-only payload or omitted-edge compatibility branch is supported.

- **API-input handle ids never synthesize.** Zero eligible frames render no
  source handle; one eligible frame or more renders one labelled handle per
  frame, ids = the raw labels. A blank, duplicate,
  non-identifier, or keyword label renders **no handle** (not `port_<idx>`).
  Duplicate labels render **one** handle — the first occurrence only, never
  a disambiguated `label__<idx>`. (See
  `frontend/src/nodes/PipelineNode.tsx::_SourceHandle` and
  `frontend/src/__tests__/nodes/ApiInputHandles.test.tsx`.)
- **Zoom changes nothing but scale.** Every node renders one way at every zoom
  level, so an api input's frame rows, and every node's type badge and name,
  stay on screen with the whole graph in view. Handle ids and geometry are
  therefore both zoom-invariant and edges cannot rebind on a zoom change.
- **The visible rows and the labelled handles are the same list.** Both
  read `apiInputFrameLabels`, so a config with two emit tables of which one
  has an invalid label renders exactly one row and one labelled handle (the
  valid one); a null-handle edge is orphaned under any config with ≥1
  eligible frame, exactly as `validSourceHandleKeys` rules. A row can never
  exist without its handle, nor a labelled handle without its row. The only
  configs with NO labelled handles are zero-eligible ones (nothing emitted,
  or every label invalid): no source handle renders and the body shows the
  zero-frame state — no bindable id is invented for an invalid config.
- **A sole eligible frame is a labelled frame.** Its row carries a handle
  whose id is the frame label, its edges persist that label as
  `sourceHandle`/`source_port`, and its downstream argument is that label —
  identical to the multi-frame case. Transitions between zero and some
  eligible frames reconcile edges the same way emit-off/table-delete
  already do (migrate renames first, then prune with a warning toast).
- **`validSourceHandleKeys` for an apiInput never contains the empty key.**
  Null-handle API-input edges are always orphaned by reconciliation
  regardless of frame count — the zero-frame default handle is rendered
  non-connectable, so such an edge can only enter via a hand-edited file
  and is pruned (with the warning toast) on the next config commit; the
  backend's codegen `ParseError` for a port-less apiInput edge is the
  authoritative backstop at save.
- **An emit-true table with no selected column is not a frame**: no row, no
  handle, no display name — mirroring runtime eligibility
  (`_json_shred._cache.load_v2_api_source`), so the body can never advertise a
  frame the executor would not emit.
- **Edge-join join-handle position is computed live**, not stored: it
  compares the connected join-source node's vertical centre against the
  marker's own centre (`state.nodeLookup`) and flips `Position.Top`/
  `Position.Bottom` as the user drags the source across the marker;
  `"both"` renders both handles before any join edge is connected.
- **Selection-only and position-only React Flow deltas skip
  fingerprint/dirty/panel-context recomputation** via the fast paths in step
  7 above — this is what keeps a 60fps drag cheap; a test in
  `useGraphStore.structuralVersion.test.ts` asserts hash-cache reuse for
  purely visual node-field churn.
- **Position-only churn after a save is still dirty** even though it never
  touches `structuralFingerprint` — layout position is part of the
  persisted document (`computeDirtyForPositionOnlyNodes` compares saved vs.
  current node positions independently of the structural hash).
- **Transient (`_`-prefixed) node fields never affect dirty, structural, or
  panel-context fingerprints** — preview/trace/status churn cannot mark the
  graph dirty or create undo noise (asserted in both
  `useGraphStore.structuralVersion.test.ts` and the "raw preview metadata…
  stay out of dirty state and undo history" case in
  `useGraphStore.consolidation.test.ts`).
- **`MAX_HISTORY = 100`.** The 101st push to either stack evicts the oldest
  entry; graph snapshots and VC entries share the same cap and eviction
  logic.
- **`undo()`/`redo()` are no-ops** on an empty stack, and also no-ops while
  `vcBusy` is true — this prevents overlapping VC operations from
  corrupting history ordering.
- **`setNodesAndEdges` captures exactly one pre-mutation snapshot** for a
  combined node+edge gesture. Calling `setNodes` then `setEdges` separately
  for one logical gesture pushes two snapshots and requires two undos to
  reverse — this is the "undo atomicity" bug class the combined setter
  exists to prevent, and it's guarded by
  `useGraphStore.undoAtomicity.test.ts`.
- **Whole-graph editor transforms are one atomic history step.**
  `setNodesAndEdgesAndSubmodels` may also replace the preamble; it publishes
  nodes, edges, definitions, and support code together, captures one undo
  snapshot, and recomputes dirty state once. Submodel create and dissolve use
  this action. They never update the persisted revision; only Save does.
- **Deep-cloning on snapshot capture** (`cloneGraphValue`, WeakMap-tracked
  for cycles) protects history entries and `lastSavedSnapshot` from later
  in-place mutation by React Flow or editor code.
- **`useGraph()` distinguishes "no provider" (throws) from "provider with an
  empty graph" (returns cleanly)** — both are explicit test cases in
  `frontend/src/panels/__tests__/useGraph.test.ts`.
- **`GraphProvider` memoises on input identity**, so a parent re-render that
  doesn't change `{allNodes, edges, submodels, preamble}` by reference does
  not cascade into every descendant `useGraph()` consumer.
- **`App.tsx`'s `onUpdateNode` reads `prevNode` before calling `setNodes`**,
  so the api-input edge-reconciliation diff always compares against the true
  pre-commit config even though Zustand's `set()` is not synchronous from
  the caller's perspective in every batching scenario.
- **`lastSelectedId` can reference a deleted node.** `App.tsx` resolves the
  active panel node via `panelGraph.getNode(activePanelNodeId)`, which
  returns `null` — not `undefined` — for a stale id, and a dedicated effect
  clears `selectedNode`/`lastSelectedId`/preview state when the referenced
  node disappears from the graph (regression #38, covered in
  `App.findCast.test.tsx`).
- **`normalizeDefaultTargetHandle` collapses React Flow's synthetic
  `__default_target` handle id to `null`** before it reaches an `Edge` or a
  `maxInputs`/edge-join role check — a raw comparison against the sentinel
  string would treat "no explicit handle" and "explicitly this handle" as
  different, silently under- or over-counting inputs.
- **Edge-join role assignment allows exactly one base and one join input**,
  enforced in `commitConnection`: a target handle that doesn't resolve to a
  role is rejected outright, a role that already has an incoming edge is
  rejected, and a third incoming edge of any role is rejected — independent
  of the generic `maxInputs` check, which edge-join nodes bypass entirely.
- **`handleDuplicateNode`, singleton types, and reusable submodels.**
  Singleton occupancy is document-wide, not limited to the graph currently
  visible on the canvas: root nodes and every embedded submodel definition are
  considered together. The palette disables an occupied `SINGLETON_TYPES`
  entry (`apiInput`, `workbenchInput`, `output` or `workbenchOutput`; the two
  request inputs occupy one slot and the two response nodes another, so either of
  a pair disables both), while the drop handler repeats
  the check at commit time so stale or synthetic drag data cannot bypass it.
  Duplicating a singleton remains a silent no-op and paste filters occupied
  singleton types against the same document-wide set. Paste never copies a
  `SUBMODEL` occurrence (its copy would carry the original's alias under a new
  id) or a `SUBMODEL_PORT` boundary card; a copied occurrence is reported with
  the same direction to use Create Instance, and edges to a skipped node are
  dropped with it. Generic duplication of
  a `SUBMODEL` is absent from its context menu and rejected visibly by the
  handler with direction to use Create Instance; a definition that contains a
  singleton cannot be instantiated because that would create a second
  executable occurrence. These creation paths consume the same singleton
  metadata and mirror the backend save invariant. Create Instance also refuses
  a `liveSwitch` (toolbar Instance unavailable, toast directing to another
  Source Switch), since a switch routes by its own input names; save refuses
  the same instance.
- **`onDrop`'s config JSON never falls back to `{}` on a parse failure** — a
  malformed or non-object payload aborts node creation entirely (toast,
  return) rather than creating a node with an empty config that would then
  violate that node type's downstream invariants (Issue #35). An *absent*
  config payload (the empty-string default) legitimately becomes `{}`.
- **The preview cache key is (node id, structural version, source, row
  limit).** The store lookup supplies node identity; freshness additionally
  requires exact structural version, active source, and row limit. A cached
  entry from the same source/row limit paints immediately, but any freshness
  mismatch re-fetches in the background — never blocking the UI on a
  settings change.
- **Data Output is a non-previewable sink.** Node selection opens its editor
  but `previewOptionsForClick` never sends it through the generic preview
  path, avoiding an ambiguous promise that a persistence boundary is always
  side-effect-free.
- **A structured API-input without a `tables` array is not automatically
  previewed when selected.** `previewOptionsForClick` classifies that
  incomplete authoring state as unavailable for click-to-preview,
  `onNodeClick` clears any prior preview, and no request is sent. The editor
  remains open for Infer Tables, and explicit Refresh is not suppressed:
  the backend's typed schema error remains authoritative if the user asks
  to execute before inference.
- **`refreshPreview`'s stale-upstream detection only looks at direct
  parents lacking `_columns`, or whose `_columnsSource` no longer matches
  the active source**, not the full upstream closure — it lazily fills
  exactly the one hop needed to preview the target node, not a full
  re-preview of the pipeline. The source check exists because the
  invalidation effect (step 16) and this filter can observe the graph at
  slightly different times — the effect's `setNodesRaw` may not have
  flushed to the `nodeMap` this filter reads yet — so the filter re-checks
  `_columnsSource` directly rather than assuming the effect has already
  stripped every stale stash.
- **Auto-layout models the canvas geometry in `frontend/src/utils/layout.ts`.** The toolbar passes
  React Flow's `getInternalNode` lookup through `useNodeHandlers` to
  `getLayoutedElements`. Dimensions use positive finite explicit/measured values,
  with the existing 240x70 estimate only before measurement. Mounted nodes expose
  fixed ELK ports at their measured handle centres and compass sides. Edge handle
  ids select those ports; absent handle ids select the first source/target handle,
  matching React Flow. Co-located handles of the same type and side share an ELK
  port, so fan-out and submodel input aliases share their actual attachment point.
  A missing named handle on a measured node fails clearly. Before mounting,
  absent handle bounds leave port placement to ELK.
  ELK uses layered RIGHT layout, 60px node spacing, 120px between layers,
  LAYER_SWEEP crossing reduction with thoroughness 30, and NETWORK_SIMPLEX
  placement favouring straight edges. Coordinates are retained without global
  snapping, which would break port alignment on unequal-height cards. Node origins
  are applied when converting ELK top-left coordinates back to canvas positions.
  Missing/non-finite ELK positions reject the whole result. Node order and all
  non-position fields remain unchanged, and layout is repeatable for the same
  input. The ELK engine is lazily imported once and cached in `elkPromise`.
- **`ComparisonView`'s diff `moved` status is mutually exclusive with
  `changed`** — `diffPipelineNodes` only checks position when content is
  unchanged, so a node that both moved and changed content is reported only
  as `changed` (the content change is the headline).
- **`ComparisonView` freezes the current graph exactly once, on mount**
  (`useState(() => ({...}))` initializer, not a prop mirror) — a live
  pipeline edit or WebSocket sync while comparing does not perturb the
  right canvas, the diff, or the legend; a fresh comparison is a remount
  (keyed by `comparison.sha` at the call site), not an in-place update.
- **Save observes the graph-commit fence.** `useGraphCommitController`
  registers every asynchronous API-input update and rename before returning
  control to the browser event loop. All App save entry points await that
  shared fence before `usePipelineAPI.handleSave` reads the graph store; a failed
  commit blocks the save. A request-input update whose draft a newer update
  replaced settles successfully, so Save waits for the newest draft to commit
  and saves the graph holding it; a pending draft itself is never saved, and
  a failed newest draft blocks that save. `useNodeRenameSession` invokes its supplied rename
  handler synchronously (while still observing the result asynchronously), so
  the blur event registers its work before the following Save click runs.
- **`RenameDialog` renders a single-line `<textarea>`, not
  `<input type="text">`**, specifically so a pasted or injected newline is
  visible to validation — `HTMLInputElement` silently strips newlines
  before JavaScript ever sees them, which would let one slip past the
  unsafe-character check.
- **Live document application.** Clean updates replace graph/status atomically from
  the user's perspective. Dirty updates apply status first and retain graph/history.
  Source-only rendering shows the current source and diagnostics alone, never a retained
  snapshot; all mutation and execution handlers consume the shared capability fence. A current-source system `parse_error` sets
  the document store's `systemFailure`, marks graph state unsynchronised, and renders
  `PipelineLoadFailureView`; the next valid document transition clears the failure before
  publishing its graph. The Git panel still opens beside the failure view from the
  toolbar's branch name: a switch to a branch the open pipeline is not on ends here, and
  switching back is the way out. A page whose first load failed (opened, or reloaded, on
  such a branch) has no document for live sync to replace, so once a git action changes
  the version (the readiness's working branch, checked-out branch or latest save) it
  reloads, starting again from the files on disk.
- **An active-node glide is tracked by its end time, not by `setViewport`'s
  promise.** React Flow resolves that promise on the d3 transition's `end`
  event, which never fires when a user gesture interrupts the transition, so
  waiting on it would stall every later placement.

## Error handling

- `useGraph()` throws a plain `Error` (`"useGraph() was called outside of a <GraphProvider>. …"`)
  when `useContext(GraphContext)` is `undefined`. It is not caught locally;
  it propagates to the nearest `ErrorBoundary` (`name="NodePanel"` in
  `App.tsx`).
- A rejected VC entry `undo()`/`redo()` promise is caught inside the store's
  `undo()`/`redo()` implementation: the entry is pushed back onto its
  original stack (removed from the opposite one) so the user can retry, and
  `vcBusy` is cleared in a `.finally` regardless of outcome. The store does
  not itself raise a toast — callers of `pushVcEntry` own user-facing error
  messaging.
- `App.tsx`'s `handleSwapEdgeJoinInputs` treats a failed swap
  (`swapEdgeJoinInputs` returning `{ ok: false, reason }`) as an expected
  outcome, not an exception: it looks up a static
  `edgeJoinSwapFailureMessages` map by `reason` and raises an `error` toast,
  making no store mutation.
- `App.tsx`'s `onUpdateNode` surfaces api-input edge pruning via a `warning`
  toast naming the disconnected frame(s) and edge count — never a silent
  drop.
- No explicit try/catch wraps deep-cloning (`cloneGraphValue`) or
  fingerprint computation; an exception there propagates out of the
  triggering `set()` call and is caught only by whichever `ErrorBoundary`
  wraps the component that triggered the mutation (typically `"Canvas"` or
  `"NodePanel"` in `App.tsx`).
- `useNodeHandlers`/`useEdgeHandlers` surface user-actionable failures as
  named toasts and otherwise no-op: edge-join role/max-input/self-loop/
  duplicate rejections, malformed drag JSON (Issue #35), and connection-end
  events missing the coordinates needed to resolve a drop point (touch
  events with neither `touches` nor `changedTouches`) throw a plain `Error`
  from `connectionEndPoint` rather than silently treating the drop as a
  no-op — a genuinely impossible browser event, not a user-input case.
- Edge-join candidate movement never mutates the graph and never toasts.
  `validateEdgeJoinInsertionCandidate` returns the same exhaustive
  `EdgeJoinFailureReason` set used by insertion; only `ok` candidates are
  exposed. `onConnectEnd` clears candidate state before all early returns and
  before coordinate parsing, so cancellation and malformed touch endings
  cannot strand visual or accessible feedback. Release-time validation
  remains authoritative if the graph changed after the last pointer move.
- `usePipelineAPI`'s initial load `.catch` distinguishes an
  unmount-triggered `AbortError` (silently ignored) from every other
  failure (including a `parsePipelineEditorDocument` contract violation), which
  toasts `Failed to load pipeline: …` and clears `loading`.
- `usePipelineAPI.fetchPreviewImmediate`/`refreshPreview`/`previewNodeFrame`
  each distinguish three outcomes on preview failure: an abort or
  supersession (`isAbortError`/`isPreviewSupersededError`) is silent
  cancellation, a supersession being a 409 whose detail carries
  `error_code: "request_superseded"` (`apiErrorCode`), whatever its message
  says, and no other 409; an `ApiTimeoutError` additionally toasts `error`; anything
  else paints an error `PreviewData` and — for a refresh's upstream
  members — toasts a `warning` naming the failing node, without aborting
  siblings.
- `usePipelineAPI.handleSave` never throws out of the hook: `ApiError`
  detail is preferred when present, else the exception's `message`, else a
  literal `"unknown error"`; every branch resolves `false` after toasting.
- `useWebSocketSync` toasts on: WebSocket construction failure, unparsable
  message JSON, a document frame that fails validation, and any
  exception raised while applying a `pipeline_document_update` — the last case also
  attempts a best-effort rollback of nodes, edges, submodels/ref, and
  preamble to the pre-update snapshot (itself wrapped in a try/catch that
  swallows a rollback failure so it never masks the original error in the
  toast). A `1008` close code
  carrying a recognised session-expiry reason short-circuits reconnection
  and calls `notifyHauteSessionExpired` instead of toasting.
- `useSubmodelNavigation`'s three async handlers each wrap their API call
  in try/catch, toasting `error` with the caught message (or `String(err)`
  for a non-`Error` throw) and leaving the graph untouched on failure —
  mutation only happens inside the success branch.
- `ComparisonView`'s historical-pipeline fetch failure is caught at the
  effect level and stored in `error` state, rendering a dedicated error
  screen instead of an uncaught rejection; the breadcrumb-context fetches
  (`getCommitContext`) are explicitly best-effort — a rejection there is
  swallowed (`.catch(() => {})`) and just leaves the fallback label, since
  losing the breadcrumb is cosmetic, not blocking.

## Testing

`frontend/src/stores/__tests__/useGraphStore.loadSnapshot.test.ts` pins atomic
whole-document graph loads, saved-baseline installation, version advancement,
and undo/redo history clearing across pipeline switches.

`frontend/src/hooks/__tests__/useNameViolationRevalidation.test.tsx` pins the name
violations' wire parse, including each `binding` and its refusal when malformed, the fence
and banner, the fenced revalidation, and the input-binding revalidation of an unfenced
document: nothing asked on load or for a new request input, an answer after an existing API
Input's frame label or a definition's public input ports change, a preamble edit asking
again only while one shows, and no fence following. `frontend/src/__tests__/editors/SubmodelPortEditor.test.tsx`
pins each public input port's violation shown in its definition's inspector only, and
`frontend/src/utils/__tests__/inputBindingViolations.test.ts` the matching by request input
and by definition.

The pure connection/frame helpers are defended by
`frontend/src/utils/__tests__/apiInputPorts.test.ts`,
`frontend/src/utils/__tests__/edgeJoinGraph.test.ts`, and
`frontend/src/utils/__tests__/edgeJoinValidation.test.ts`: they cover raw-label
frame eligibility, blank/duplicate/non-identifier/keyword label rejection
(mirroring backend invariant B4's ASCII rule — valid Unicode identifiers like
`café` are rejected too), frame-label derivation (`apiInputFrameLabels` across
zero/one/many eligible frames, invalid labels, and unselected-column tables),
edge input-name consumption (`edgeInputName` reads authoritative edge/node/
submodel metadata and fails clearly when it is absent, plus per-target duplicate
detection),
rename-before-prune migration, identity-preserving no-ops, edge-join
insertion/role normalisation, and invalid saved graph diagnostics. These sit
alongside the hook/store suites below because their contracts are exercised
again through the editor and save paths.

- **Store — `frontend/src/stores/__tests__/`:**
  - `frontend/src/utils/__tests__/graphSnapshot.test.ts` — pins persisted
    serialization and proves live undo restores node, edge, and submodel
    server identities without persisting them or retaining volatile runtime
    caches/status.
  - `frontend/src/stores/__tests__/useGraphStore.consolidation.test.ts` — store shape and required
    action surface; a "selector isolation (reviewer gate)" block asserting
    by render count that subscribing to one slice does not re-render on
    unrelated slice changes; undo/redo push/pop/no-op semantics for
    history-aware vs. raw actions; `MAX_HISTORY` eviction; `isDirty()` as a
    pure, render-stable selector across save/edit/undo cycles, including
    submodel-only edits; regressions cap both undo and redo stacks; a regression
    block asserting `useUIStore` exposes no `dirty`/`setDirty` and no
    graph-shaped state.
  - `frontend/src/stores/__tests__/useGraphStore.fieldEditUndo.test.tsx` — a whole inline field edit is
    one undo step regardless of edit size; a no-op edit pushes nothing; a
    guard test asserts that committing per keystroke pushes one snapshot per
    character.
  - `frontend/src/stores/__tests__/useGraphStore.structuralVersion.test.ts` — the full bump/no-bump
    matrix: position/selection/preview-only node changes never bump
    `structuralVersion`; preview-only changes bump `panelContextVersion`
    but not `structuralVersion`; underscore-prefixed metadata stays out of
    persisted fingerprints; visual-only raw changes reuse cached node
    hashes; Explore overview-card, pivot-card, and chart-card display config is ignored while Explore
    data-prep code still flips the hash; add/remove/rewire/reconfigure and
    preamble edits do bump `structuralVersion`.
  - `frontend/src/__tests__/utils/graphFingerprint.test.ts` — imports and
    exercises production `computeStructuralFingerprint` directly, including
    position/edge-id insensitivity, ordering stability, semantic node/edge/
    handle/preamble sensitivity, and empty-graph determinism. It contains no
    local fingerprint oracle.
  - `frontend/src/stores/__tests__/useGraphStore.submodelFocus.test.ts` — an open submodel as a
    view of the one document: opening changes neither history nor the saved state; an edit
    inside is one step of the document; Undo of a step made in another view shows that view,
    and Redo returns to it; a step whose occurrence is gone shows the main pipeline with a
    notice; a read-only copy refuses an authored change whole and still takes a selection; a
    refused boundary write leaves its gesture no step; a drag is one step that moves the child
    in the definition when it ends; Undo of the root step that created the open occurrence shows the main pipeline with a notice; a drag across 200 children keeps its frames to the canvas
    (one store notification each, no fingerprint, version or definition change) until it ends;
    a preview's columns stay on the occurrence's view; a boundary edit stores its definition
    without the canvas's selection or annotations, and is refused on a read-only copy; a
    refused drag end puts the canvas back; a gesture that changed nothing records no later
    step; the semantic generation advances with every change but a move, a selection or a
    preview's columns, and with every Undo, Redo, view change and load; saving and undoing
    inside a submodel keep the dirty state right; a load closes the view; a live reload
    keeps the view when the new document holds the occurrence, showing the definition's
    new contents, and shows the main pipeline with a notice when the occurrence is gone or
    its instance id names another definition.
  - `frontend/src/stores/__tests__/useGraphStore.undoAtomicity.test.ts` — single- and multi-node delete
    (mixing connected/unconnected nodes), pure-edge delete, and paste are
    each exactly one undo entry regardless of selection size; redo replays
    the combined gesture in one step; a store-level contract test asserts
    `setNodesAndEdges` pushes exactly one snapshot per call.
  - `frontend/src/stores/__tests__/useGraphStore.vcHistory.test.ts` — `pushVcEntry` appends and clears
    redo; `MAX_HISTORY` eviction applies to VC entries too; VC undo/redo
    lock history (`vcBusy`) while the async leg runs; a failed leg restores
    the entry to its original stack for retry; VC entries interleaved with
    graph snapshots undo/redo in the correct order.
- **Context — `frontend/src/panels/__tests__/`:**
  - `frontend/src/panels/__tests__/useGraph.test.ts` — throws a clear `GraphProvider`-naming error
    outside a provider; returns the exact supplied value inside one; an
    empty-graph provider is distinct from no provider; the context sentinel
    is a real, usable `React.Context`.
  - `frontend/src/panels/__tests__/NodePanel.graphContext.test.tsx` — DOM-level regression that
    `NodePanel` and nested editors (`DataOutputEditor`, `ModellingConfig`,
    `OptimiserConfig`) consume the graph purely via `useGraph()`, including
    a structural assertion that `DataOutputEditor`'s prop type declares none of
    `allNodes`/`edges`/`submodels`/`preamble`; and the #84 fail-loud
    behaviour for a missing `instance_of` reference (diagnostic naming the
    missing id, never a silently stringified fallback label).
- **Nodes:**
  - `frontend/src/nodes/__tests__/PipelineNode.test.tsx` (largest suite) —
    per-node-type rendering; source/target handle presence for source-only
    and sink-only types; edge-join marker geometry including join-handle
    top/bottom/both flipping as the join source moves across the marker;
    diff ring and moved-outline rendering; instance/LIVE/API badges;
    status dot (clean-ok/warning/error/running-pulse) and standalone
    schema-warning-dot behaviour (including warning-complete deduplication and
    error-suppresses-warning); trace dim/hover-dim/motion-disabled
    states; aria-label composition (type, label, status, instance, trace);
    the api-input frame-row body (instance-name suppression with ≥1
    visible frame, the single-frame name row, the zero-frame name +
    "No emitted frames" state, row/handle pairing and ordering, status/
    warning/trace adornments coexisting with rows, and the body unchanged
    across zoom levels).
  - `frontend/src/__tests__/nodes/FramePortRows.test.tsx` — row order,
    typography and row-owned handles in both directions, a default input
    sharing the first row, duplicate labels kept apart by handle id, and the
    hovered frame row: a row's name, padding and handle report it, anywhere
    left of the name on a row shared with the `inputs` socket reports none,
    the gap between rows keeps the last row, and leaving the rows clears it.
    The submodel rename journey in `frontend/e2e/core-flows.spec.ts` checks
    in a real browser that the first output name's box starts where its text
    does, which jsdom cannot lay out.
  - `frontend/src/__tests__/nodes/SubmodelNode.test.tsx` — canonical registry
    resolution, structured input/output port ids and labels, absence of a
    default target, registry-derived child count, visible invalid-definition
    state, zero-output behavior, border, and trace cases.
  - `frontend/src/__tests__/nodes/SubmodelPortNode.test.tsx` — the single
    composite Input/Output cards; their shared right-pointing header icon;
    ordered multi-frame labels; per-row
    source-right vs target-left handle ids and nesting; shared typography;
    empty states; and trace border/glow/dim/motion states.
  - `frontend/src/__tests__/nodes/ApiInputHandles.test.tsx` — one labelled
    source handle per eligible frame from one frame up, ids matching the
    raw labels (the sole-frame labelled handle explicitly pinned);
    no source handle for zero eligible frames (no eligible tables or an
    all-invalid label set); blank/duplicate/non-identifier labels render no
    handle; and the same ordered id set at 1.0, 0.5 and 0.2 zoom, which the
    frame rows now supply at every one of them.
    `frontend/src/nodes/__tests__/PipelineNode.test.tsx` covers the rendering
    those handles hang off — the frame rows themselves, and an ordinary node's
    type badge and name — surviving far zoom.
- **App / integration — `frontend/src/__tests__/`:**
  - `frontend/src/__tests__/App.integration.test.tsx` — mount and initial load sequencing (no
    WebSocket sync while the initial load is pending); empty-pipeline
    rendering; loading a 3-node graph and selecting an Explore node to
    preview its post-code dataframe; drag-and-drop node creation from the
    palette; Save and Commit, including the working-branch/
    divergence modal gate; error-toast handling for failed load/save; the
    api-input emit-port edge reconciliation suite (Defect 1: emit-off
    prunes with a warning; W1.3: renaming a connected port rebinds its edge
    in one undo entry; W1.4: a blanked port label never reaches the graph;
    editing a non-port field never prunes a valid edge; two column
    deselections made while identity replies are outstanding both land,
    whichever reply arrives first, and Save waits for them and saves both); panel
    open/close mutual exclusivity (Utility/Constants/Git/branch indicator);
    the Submodel button's Dissolve mode (a lone selected submodel occurrence
    reads Dissolve and is dissolved by one request however often the button
    is clicked while it runs, a mixed selection still groups, and a read-only
    canvas refuses with a toast and sends nothing).
  - `frontend/src/__tests__/App.connectionMode.test.ts` — `ConnectionMode.Loose` is enabled and a
    graph-level `isValidConnection` validator is wired to `<ReactFlow>`.
  - `frontend/src/__tests__/App.findCast.test.tsx` — regression #38 (a `lastSelectedId` pointing
    at a deleted node resolves to `null`, never `undefined`, and the panel
    shows its empty state rather than a broken reference); `GraphProvider`
    array identity stability across position-only re-renders vs. refresh on
    a `structuralVersion` bump; the `graph-effects-lite` canvas class
    activates only once node/edge count crosses the shared threshold.
  - `frontend/src/__tests__/App.shallowHash.test.ts` — unit and benchmark coverage for
    `shallowNodeDataHash`/`graphFingerprintShallow`, the primitives behind
    `structuralFingerprint`: input-identity invariants (result-only fields
    don't flip the hash, and Explore overview/shared-formula/pivot/chart settings are
    non-structural), input-key sensitivity (every structural field does), and benchmark
    assertions that the shallow hash stays bounded
    relative to a full-stringify baseline.
  - `frontend/src/__tests__/App.backgroundJobsIsolation.test.tsx` — the background-job store
    subscription that feeds toolbar counts does not re-render the editor
    toolbar on solve/train progress ticks.
  - `frontend/src/__tests__/App.dragIsolation.test.tsx` — a multi-frame node drag
    re-renders `Toolbar`, `NodePanel`, and `DataPreview` at most once across the
    drag sequence, on the main pipeline and inside a submodel of 200 children, where
    every other child keeps its object, the definitions are untouched until the drag
    ends, and the drag is one step.
- **Node/edge handlers — `frontend/src/hooks/__tests__/`:**
  - `frontend/src/hooks/__tests__/createAfterIdentity.test.ts` — a creation
    applied onto the live graph after a selection or drag, and refused after a
    reload with the same structure, an entry into a submodel view, or a rename
    of any node while its identities resolve.
  - `frontend/src/hooks/__tests__/useGraphCommitController.pending.test.ts` —
    the commit fence and request-input pending drafts. With identity replies
    held, edits to two columns and to two top-level fields, each built on the
    published draft, commit together in one transaction whether the replies
    arrive in order or reversed, and Save's wait settles only once that commit
    is in the graph store; repeated edits of one field keep the latest value; a
    replaced draft's failure is ignored while the newer draft lands, and the
    newest draft's failure is reported, withdraws the draft and keeps what was
    committed earlier; a refused update leaves the draft; a document,
    capability or unmount change withdraws the draft at once and commits
    nothing; a rename issued after an update supersedes it.
  - `frontend/src/hooks/__tests__/useGraphCanvasState.test.ts` and
    `frontend/src/hooks/__tests__/useGraphCanvasState.dragSimplification.test.ts`
    — conversion of
    React Flow node/edge changes into store mutations, exactly one history
    snapshot at drag start, no mid-drag/selection-only history churn, and
    structural/non-structural change separation.
  - `frontend/src/hooks/__tests__/useNodeHandlers.test.ts` — ordinary
    delete-as-one-atomic-step and a plain node's Create Instance committing the
    wrapped graph as one undo step; owner and
    malformed-identity deletion refusal with direct instance-copy deletion;
    reusable occurrence creation with retained definition id, collision-free
    immutable id, normalized deterministic alias suffix (including past-nine
    numbering), empty bindings, and one undo snapshot; the singleton-type
    instance refusal for each of the two singleton types and for a Source Switch; instancing an
    instance resolving to a validated original rather than chaining, including
    explicit refusal of malformed ordinary-instance identity; duplicate and
    auto-layout behavior.
  - `frontend/src/hooks/__tests__/useNodeHandlers.test.ts` — `handleRenameNode` (opens dialog with
    correct id/label, no-ops for a missing node, coerces a non-string
    label); `lastSelectedKeyRef` clearing scoped to the deleted node only;
    `renameDialog`/`submodelDialog` cleared only when they reference the
    deleted node, including a null-dialog no-op case.
  - `frontend/src/hooks/__tests__/useNodeHandlers.deleteCleanup.test.ts` — the graph mutation runs
    while the node's result is still cached, `clearNode` follows in the same
    task, and multiple rapid deletes each clear their own cache.
  - `frontend/src/hooks/__tests__/useEdgeHandlers.test.ts` (largest suite) — `onConnect` is a no-op
    (commit happens in `onConnectEnd`); source→target and target→source
    edge creation with authoritative default/labelled-handle `_inputName`
    attachment and atomic refusal when source identity is absent; release-time
    toasts for duplicate-name and general invalid-connection reasons; self-loop and duplicate-edge rejection; submodel
    targetHandle preservation; `maxInputs` blocking (including a
    second Explore input) and non-blocking when unset; default-handle
    normalisation; source-to-source edge-join creation and its rejection
    when invalid; edge-join base/join role assignment, role-occupied and
    third-input rejection; edge-drop edge-join insertion and its
    ignore-if-no-edge-under-pointer case; the empty-canvas connection drop
    menu (opening only for a source release over the pane and not from a
    submodel port, node plus identified edge created as one undo step, Edge
    Join base role, invalid-connection refusal, stale-graph
    refusal); touch-event coordinate
    resolution via `changedTouches`; selection-change drag-safety and
    `graphRefreshingRef`-guarded deselection skip; node-click panel-open +
    preview fetch (including Optimiser debounce, modelling/explore
    preview, API-input-without-`tables[]` automatic-preview skip,
    Data Output/output/submodel-port preview skip, same-node
    re-click skip, rapid distinct
    selections); edge deletion; context menu singleton/submodel flags;
    drag-over/drop node creation from palette metadata.
  - `useEdgeHandlers` (same file) "edge-join failures and multi-port
    handles" block — connection endings with no source node; a touch
    ending with no pointer coordinates fails loudly; third-input rejection
    against existing role-bound edges; role-config seeding on a config-less
    edge-join node; self-join rejection (dropping a node's own output onto
    its own outgoing edge, and joining a node's two outputs together);
    cycle rejection; a source-to-source join from a node no longer in the
    graph; null-source-handle storage when joining two default outputs;
    reverse-drag normalisation between default handles; edge-drop
    edge-join insertion from a default source handle; edge hit-testing
    consultation and its "missing hit-tester" fallback.
  - `useEdgeHandlers` candidate-state cases cover source-gesture entry,
    movement between compatible edges, invalid/stale/self/cycle edges,
    node/non-edge exit, canvas leave, cancellation, and connection-end
    cleanup. They assert state identity over repeated movement and prove that
    candidate churn never calls graph setters, selection setters, or
    `pushSnapshot`; existing normal connection and insertion cases retain the
    handle-preservation, selection, and single-undo assertions.
  - `frontend/src/hooks/__tests__/keyboardTargets.test.ts` covers the shared
    keystroke-target helpers: the modifier, a modal dialog's keys, typing in a
    field (by the input's type) or a code editor, and saving after the focused text field
    is blurred and any edit still open is committed, a date box's that the blur leaves among
    them.
  - `frontend/src/hooks/__tests__/useKeyboardShortcuts.test.ts` pins paste as
    one resolve-before-commit transaction: cloned node identities and internal
    edge identities come from the authoritative resolver, a copy carries no
    underscore-prefixed field, a selection change while identities resolve
    still pastes onto the live graph, while rejection, malformed results,
    superseding requests, and intervening structural edits are visible atomic
    no-ops. `frontend/src/hooks/__tests__/useNodeHandlers.test.ts` and `frontend/src/hooks/__tests__/useEdgeHandlers.test.ts` pin the same
    fence for Duplicate and the drops (a drag or selection change applies, a new
    node refuses), `frontend/src/utils/__tests__/edgeJoinGraph.test.ts` the Edge Join rebase onto a live graph
    whose positions, selection and other nodes changed, and
    `frontend/src/hooks/__tests__/usePipelineAPI.previewAndSaveRequests.test.ts` a save whose
    answer was lost, or answered 500, held and sent again first by the next Save
    under its operation, acknowledged from the repeat's answer with the edits made
    since then saved on its revision, refused as stale with the banner, and still held
    and nothing newer sent when the repeat's answer is lost too, and a Save made during
    another sent once that one settles, on the revision it answered; `frontend/e2e/save-conflict.spec.ts`
    a save written whose answer is dropped twice, and one answered by a gateway's 504
    page, each followed by an edit and a Save that answers "Saved", with both edits in
    the file, no conflict banner and the editor editable, while a save another writer
    got in before still shows the banner. On the real graph store, a copied, deleted and
    pasted two-frame Quote Input keeps its two parallel connections under
    distinct ids; removing one through the canvas's edge changes leaves the
    other, and one undo restores exactly the removed one.
  - The Edge Join insertion feedback component is covered with React Testing
    Library: a compatible candidate exposes one named polite status and the
    derived edge receives the candidate class; clearing or invalidating the
    candidate removes both semantic and visual feedback.
  - `frontend/src/hooks/__tests__/useEdgeHandlers.dragJson.test.ts` (#35) — malformed drag-config JSON
    produces a visible error and never silently creates an empty-config
    node; well-formed JSON, the empty-string default, and non-object JSON
    (bare array/string) are each exercised explicitly.
- **Pipeline API — `frontend/src/hooks/__tests__/`:**
  - `frontend/src/hooks/__tests__/usePipelineAPI.submodelPreview.test.tsx` — owners
    and instances preview their first declared output and another selected by output
    name; two outputs of one child use distinct frames, cache entries and Refresh;
    re-selection returns to the first output; supersession and output-specific errors;
    no output makes no request; epoch recalculation, manual staleness, cache pinning
    and deletion, public-handle schema preservation, and refusal of occurrence
    recovery previews. `frontend/src/__tests__/App.integration.test.tsx` proves the
    canvas click opens the output preview and exposes Refresh; the occurrence cases
    in `frontend/src/hooks/__tests__/useTracing.test.ts` prove qualified target/frame tracing.
  - `frontend/src/hooks/__tests__/usePipelineAPI.test.ts` — initial load (cold-start retry policy,
    unmount abort, AbortError suppression, nullable-metadata tolerance,
    load-failure toast); save (success toast, dirty-during-in-flight-save
    survives, stale-response never overwrites a newer saved baseline,
    canonical Save request projection without loss of live root/nested
    identities; a save inside a submodel sending the whole pipeline to the pipeline's
    file and leaving the view open and clean, an edit made there while it is in flight
    staying dirty; error toast including `ApiError` detail); sources loading; preview fetch/status/schema
    propagation into nodes via the raw setter; requested-preview-column
    capping for wide cached schemas; client-side preview timeout surfaced
    in panel and toast; `nodeIdCounter` seeded from max numeric suffix
    (not `nodes.length`).
  - `frontend/src/hooks/__tests__/usePipelineAPI.previewAndSaveRequests.test.ts` — preview error/abort/supersession
    distinctions (a supersession known by its code with the server's message reworded, and a
    409 that only mentions supersession shown as an error); concurrent saves complete independently (no dedup) and a
    second save's failure doesn't corrupt the first's saved snapshot;
    preview caching (fresh-cache skip, custom debounce, structuralVersion/
    source/rowLimit staleness triggers a refetch); terminal-state
    guarantee after a mid-flight structuralVersion bump; debounce/abort
    interplay between `cancelPreview` and a new `fetchPreview`.
  - `frontend/src/hooks/__tests__/usePipelineAPI.abortStale.test.ts` (#31) — switching the selected
    node while a preview is aborted clears the prior node's preview data
    and the aborted fetch never re-paints onto the new node's panel.
  - `frontend/src/hooks/__tests__/usePipelineAPI.noDownstreamPreviews.test.ts`
    — a preview issues exactly one request when its node has downstream
    children, when the response genuinely changes that node's columns (the
    condition the removed cascade fired on), and along a chain, so no
    descendant is materialised for metadata nothing reads before that
    descendant is previewed itself.
  - `frontend/src/hooks/__tests__/usePipelineAPI.nodeDataEpoch.test.ts` — the
    displayed preview fetched again once a snapshot is published after its
    request; a preview's own capture raising the epoch without fetching it
    again; an own capture whose epoch moved in flight fetched again; a stored
    preview from an older epoch shown and fetched again, and one from the
    current epoch answered without a request; a Workbench Output's first table
    previewed, the table chosen in its preview previewed again on Refresh (with
    that table's columns requested) and shown again on selecting the node, and
    its first table once the chosen one is gone; a displayed frame preview fetched
    again for its frame, and not for its own capture; a
    duplicate announcement leaving the epoch untouched while a new generation
    raises it once; a frame preview not being refetched for a duplicate
    announcement; and a reset making the next announcement count again.
    `frontend/src/hooks/__tests__/usePipelineAPI.nodeDataEpoch.test.ts` covers
    the hook's announcement cases.
    The cache-identity fixtures in
    `frontend/src/hooks/__tests__/usePipelineAPI.previewAndSaveRequests.test.ts` record the
    current epoch, so each varies only the dimension it tests.
  - `frontend/src/hooks/__tests__/usePipelineAPI.previewLifecycle.test.ts` (W0) — a preview response or
    failure arriving after a mid-flight structuralVersion bump still
    reaches a terminal panel state; a node deleted mid-flight is never
    resurrected into the panel or cache; a graph changed during input
    preparation is prepared again and previewed at its new version, with the
    abandoned preparation never ending the new request's busy state, and a
    graph that keeps changing stops with the refresh instruction.
  - `frontend/src/hooks/__tests__/usePipelineAPI.rereadSource.test.ts` — the
    frame's Refresh on a structured Quote Input forces a rebuild of its tables
    before the preview request, raising the node-data epoch so the stored
    preview is current and not fetched again, with no build toast; a re-preview
    without the option, a Data Input,
    a Quote Input with no emitting table and one with no file chosen keep the
    freshness rules; Stop cancels the re-read and runs no preview; a failed
    re-read is the node's preview error; a graph edited during the re-read
    is previewed as it now is without reading again; and a node that left the
    graph while its file was read runs nothing more.
  - `frontend/src/hooks/__tests__/usePipelineAPI.refPattern.test.ts` (#33/#34) —
    `handleSave` reads `activeSource` at invocation time, not a stale
    closure; a `rowLimit` change mid-fetch does not affect the
    already-running preview.
  - `frontend/src/hooks/__tests__/columnStashSourceIdentity.test.ts` (key-contract pin) — a captured
    stash is stamped with the source the preview ran under; switching the
    active source invalidates a stash tagged with a different source
    (clearing `_columns`/`_availableColumns`/`_schemaWarnings`/
    `_columnsSource` together) and treats an untagged stash the same way,
    but a stash already tagged with the current source survives a
    same-source re-set (no gratuitous invalidation); `refreshPreview`
    re-previews an upstream node whose stash was captured under a
    different source rather than treating it as already fresh.
- **WebSocket sync — both `frontend/src/__tests__/hooks/` and
  `frontend/src/hooks/__tests__/`:**
  - `frontend/src/__tests__/hooks/useWebSocketSync.test.ts` and
    `frontend/src/__tests__/hooks/useWebSocketSync.messageHandling.test.ts` cover
    connection (including the `idle` → `connecting` → `connected` status
    sequence, and `reconnecting` only after a first attempt fails or an
    open connection drops — at once, with the close's session probe held
    pending), reconnect/resync, source identity, message generations,
    bounded invalid-edge warnings, malformed/unknown frames, delayed fit,
    a `workbench_form_changed` frame counted on `formChanges` and nothing else, and
    each connection counted there too,
    and the required submodels apply/ref-before-save contract.
  - `frontend/src/hooks/__tests__/useWebSocketSync.panelState.test.ts` (#39) — `renameDialog`/
    `submodelDialog` referencing a node removed by a WS sync are cleared;
    left alone when the referenced node(s) survive; null dialogs stay
    null.
  - `frontend/src/hooks/__tests__/useWebSocketSync.failLoudly.test.ts` (#37) — a snapshot-apply
    failure restores `graphRefreshingRef` and toasts an error without
    leaving partial state applied; a store failure rolls back
    nodes/edges/submodels/ref/preamble to the previous snapshot without
    marking the failed graph saved; an invalid document frame fails loudly; a
    subsequent `pipeline_document_update` after a failed one is still handled cleanly.
  - `frontend/src/hooks/__tests__/useWebSocketSync.undoHistory.test.ts` (#8) — `pipeline_document_update` only ever
    installs one complete saved snapshot, never a history-aware editor action,
    so external sync never pollutes undo/redo or publishes an occurrence
    before its definition registry. A frame of the document already shown is
    dropped without a toast, and a `requestResync` sends a resync without a
    fingerprint whose answer applies a document a dirty canvas had blocked.
  - `frontend/src/__tests__/hooks/useWebSocketSync.test.ts` also pins the assistant
    origin: such a frame focuses the named nodes the new graph has instead of fitting
    the view, a later frame without an origin clears the focus, and a malformed origin
    fails the frame like any invalid field.
- **Submodel navigation — `frontend/src/hooks/__tests__/`:**
  - `frontend/src/hooks/__tests__/useSubmodelNavigation.test.ts` covers
    transform-only create/dissolve as dirty single-undo edits with unchanged
    persisted revision; local canonical drill (including an unsaved new
    definition); projected child/boundary identity resolution and its atomic
    failure path; recursive root/definition identity hydration after canonical
    create/dissolve responses; canonical request stripping; shared-definition
    messaging; projection/layout failure;
    breadcrumb restore; one history across views, Undo and Redo moving the
    breadcrumbs and source file to the view a step was made in; a live reload keeping
    the open submodel and refreshing its breadcrumb, or returning to the main pipeline
    when the occurrence is gone; and graph/ref error no-ops.
  - `frontend/src/utils/__tests__/submodelDocument.property.test.ts` — over 40 seeded random
    definitions and sequences of the canvas's writes inside the open submodel (config
    edits, added and deleted children, connections, disconnections, drags, selections and
    preview columns) and of the boundary commands (routing an input, declaring an output,
    removing a boundary edge, retiring an input, deleting a child with another edge as one
    command): after every write the canvas, its cards and its boundary edges are the
    document's projection, the cards hold no parent binding, and the definition holds no
    canvas state; a command refused for a binding changes nothing; each edit is one step
    and the rest none;
    taking the projection back unchanged changes nothing; and Undo and Redo walk the whole
    sequence back to the opened document and forward to the last.
  - `frontend/src/utils/__tests__/submodelDocument.test.ts` — `liftSubmodelCanvas`
    changes the definition by exactly the write, for every write it accepts (a move, a
    config change, an added or deleted child, a connection or disconnection, an Edge Join
    input handle swapped at the Input card, a frame renamed at the Output card); refuses a
    write that adds or removes a boundary edge, a card's ports or a port's child, and an
    authored change to a read-only copy; leaves the definition alone for a selection or a
    preview's columns; `projectSubmodelFocus` draws an occurrence with its annotations and
    card positions, and refuses one the document no longer holds.
  - `frontend/src/hooks/__tests__/useSubmodelBoundaryEditing.test.ts` — each boundary
    action as one step of the document, with Undo and Redo restoring parent bindings,
    their order, output names and consumer mappings; the collapsed generic input at the
    root; a refused route shown with its reason; and the prepared transaction of an edit
    waiting on server names: a move made meanwhile is kept and the edit commits, while a
    superseding edit, Undo then Redo back to the same document, or leaving and reopening
    the submodel discards it; a deletion batch's other changes kept in its step when it
    commits at once, and landed on the canvas at once when it waits, fails or is
    refused, the later gesture winning on the canvas and in the definition alike.
  - `frontend/src/hooks/__tests__/useSubmodelNavigation.boundaryPorts.test.ts`,
    `frontend/src/utils/__tests__/submodelViewGraph.test.ts`, and
    `frontend/src/utils/__tests__/submodelBoundaryEditing.test.ts` — canonical
    structured-port projection; per-occurrence collision-safe boundary ids;
    shared-interface compatibility preflight and atomic rejection; public-port
    creation/removal, including cross-direction name minting with `_2` suffixes; collapsed
    generic-input owner/copy binding policy; the boundary commands' rules (a route, a
    declared output, a duplicate of either changing nothing, a route from an undeclared
    input or to the Output card refused with its reason, a removal retiring an input left
    with no route while keeping one never routed, the explicit retirement with its
    bindings); cards that hold only their ports' names; boundary-position and server-identity preservation; and invalid
    identity/topology rejection.
  - `frontend/src/hooks/__tests__/useTracing.test.ts` — flat external node ids
    represented by a composite boundary resolve to that Input/Output card for
    active/dim trace projection.
- **Utils — `frontend/src/utils/__tests__/`:**
  - `frontend/src/utils/__tests__/buildGraph.test.ts` — canonical payload
    serialisation (zeroed position, `type`/`data.nodeType` fallback precedence,
    recursive root/nested editor-metadata stripping without input mutation,
    submodels/preamble preservation and their `undefined` default);
    `documentGraphPayload` (the pipeline's own graph with every definition and
    the preamble, also while a submodel is open and with an edit just made
    inside it).
  - `frontend/src/utils/__tests__/graphDiff.test.ts` — added/removed/changed classification; moved-only
    vs changed mutual exclusivity; derived `contract` key ignored (and
    still detects a genuine change alongside an added `contract`); config
    key-order canonicalisation; a combined add+remove+change scenario.
  - `frontend/src/utils/__tests__/graphHelpers.test.ts` — `computeNextNodeId` (empty array, single/
    multiple suffixes, non-numeric-suffix nodes ignored, single- and
    multi-digit and zero suffixes); `normalizeEdges` (empty input, type/
    animated normalisation, submodel boundary handles and other fields
    preserved, no source-array mutation, multiple edges).
  - `frontend/src/utils/__tests__/graphPerformance.test.ts` — below/at-threshold behaviour for the
    shared lite-effects size limit.
  - `frontend/src/utils/__tests__/makePreviewData.test.ts` — defaults, overrides, nodeId/nodeLabel
    preserved under overrides, loading status.
  - `frontend/src/utils/__tests__/columnFingerprint.test.ts` — equivalent-schema equality; sensitivity
    to order/name/dtype changes; undefined/empty/non-empty distinctness;
    collision-safety against separator-like characters embedded in names
    or dtypes.
  - `frontend/src/utils/__tests__/activePreview.test.ts` — matching-node passthrough; stale
    previously-selected-node data hidden; null when there's no active node
    or preview.
  - `frontend/src/utils/__tests__/validateConfigRefs.test.ts` — clean graphs; valid `data_input`
    reference; stale submodel owner detection;
    multi-node broken-ref aggregation; empty-string and non-string refs
    ignored; submodel-exported target resolution from canonical nested
    `{graph:{nodes}}` metadata; a target absent from
    both the graph and submodels still warns, including with other
    submodels present; no-submodels calls;
    malformed submodel metadata tolerated without crashing;
    `formatConfigRefWarnings` singular/plural/empty formatting.
  - `frontend/src/utils/__tests__/layout.test.ts` and
    `frontend/src/__tests__/utils/layout.test.ts` in the colocated and root
    utility-test trees
    — empty input; finite-position detection (including origin),
    partial-layout merge that leaves established nodes fixed, overlap
    avoidance, single-node non-zero position;
    distinct positions for connected nodes; data preserved through
    layout; a 3-node linear chain; measured dimensions, origins and fixed handle
    geometry; named output ordering without avoidable crossings; straight branch
    continuations; disconnected nodes still positioned; invalid ELK output
    rejection; and repeated layout stability.
  - `frontend/src/utils/__tests__/connectionValidation.test.ts` — edge-join output-to-default-input
    allowed; self-loops rejected; incomplete connections rejected.
  - `frontend/src/utils/__tests__/flowElements.test.ts` — node creation from type metadata defaults;
    metadata-name-based label generation; an edge named from its identity with
    normalised handle fields; non-mutating deselect/select-only-node
    helpers.
  - `frontend/src/utils/__tests__/edgeIds.test.ts` — edge ids equal to the shared
    fixture's (`tests/fixtures/ui_contracts/edge_ids.json`, which
    `tests/test_graph_utils.py` holds the server to) and distinct across it, refused
    empty fields, and an edge moved to another handle renamed with everything else kept.
    The rename migration (`frontend/src/utils/__tests__/apiInputPorts.test.ts`), the
    retarget (`frontend/src/utils/__tests__/submodelBoundaryEditing.test.ts`) and the swap
    (`frontend/src/utils/__tests__/edgeJoinGraph.test.ts`) each pin the moved edge's new
    id, and a reused old frame label connecting under its own.
  - `frontend/src/utils/__tests__/nodeTypes.test.ts` — every `NODE_TYPES` value present (exact count);
    `NODE_TYPE_META` completeness and 1:1 coverage; the Model Training description naming
    the family word of every algorithm in `algorithmCapabilities.json`; Explore's one-input
    sink shape; Data Input/Data Output source/sink and non-singleton
    membership with strict branch-shaped defaults; Edge Join's compact
    centre-origin shape; label/name casing
    convention; exact `SINGLETON_TYPES` membership excluding `liveSwitch`,
    no singleton among `CONNECTION_DROP_TYPES`,
    plus `SOURCE_ONLY_TYPES`/`SINK_ONLY_TYPES` membership and counts;
    `isSingletonType` true/false/undefined
    cases; `PALETTE_TYPES` validity, submodel/edgeJoin exclusion, explore
    inclusion and ordering, no duplicates; every derived lookup
    (`nodeTypeIcons`/`nodeTypeColors`/`nodeTypeLabels`) covers every node type.
  - **Gap:** `flowHandles.ts` has no dedicated test file — its one
    function, `normalizeDefaultTargetHandle`, is exercised only
    indirectly through `frontend/src/hooks/__tests__/useEdgeHandlers.test.ts`'s
    handle-normalisation cases and
    `frontend/src/nodes/__tests__/PipelineNode.test.tsx`'s handle-rendering
    cases, so a regression isolated to the sentinel-collapsing logic
    itself would surface only as a broader failure in one of those suites.
- **Components — `frontend/src/components/__tests__/`:**
  - `frontend/src/components/__tests__/ComparisonView.test.tsx` — loading-then-both-canvases sequencing;
    floating chip label/sha and bail-out; removed/changed ringed on the
    left, added/changed on the right; moved-only nodes marked on both
    canvases; right-button pan enabled (mirrors the main canvas); pane
    re-fit once it reaches real size (and not before, avoiding the
    vertical-split fit race); orientation toggle both directions; the
    historic↔current delta's placement differs by orientation
    (side-vertical vs bottom-left-stacked); divider drag-resize and
    double-click reset; blank-canvas deselection with notification;
    no-differences legend text; a clicked node's resolved-both-sides
    inspect payload; counterpart highlighting across both canvases; the
    live editor's `selected`/`dragging` UI state never leaks onto a
    comparison canvas.
  - `frontend/src/components/__tests__/ComparisonInspector.test.tsx` — label + status badge; the real editor
    rendered `inert` with the current-side config by default; the
    Historical/Current switcher for a node present on both sides; the
    absent side greyed out (not hidden) for an added or a removed node,
    each falling back to showing the side that does exist; `onClose` wired
    to the panel header.
  - `frontend/src/components/__tests__/RenameDialog.test.tsx` — title; accessible dialog role/label;
    default-value population; auto-focus on mount; cancel via button,
    backdrop click, and Escape (with in-dialog clicks NOT closing it);
    trimmed-value submission on both button and Enter; empty and
    whitespace-only submissions rejected.
  - `frontend/src/components/__tests__/RenameDialog.validation.test.tsx` (#36) — empty/whitespace/
    over-200-char rejection and exactly-200-char acceptance; newline and
    backtick rejection (would corrupt code-gen/markdown); control-character
    rejection; spaces/dashes/underscores/digits/mixed-case and non-ASCII
    unicode letters accepted; the input is a controlled value reflecting
    every keystroke; submission trims leading/trailing whitespace.
  - `frontend/src/components/__tests__/SubmodelDialog.test.tsx` — node-count text; cancel via button and
    backdrop click; empty-name submission rejected; trimmed-name
    submission calls `onSubmit`; Escape closes and is cleaned up on
    unmount; non-Escape keys are inert.
  - `frontend/src/components/__tests__/PolarsIcon.test.tsx` — default-prop SVG rendering; custom size/color.
  - `frontend/src/components/__tests__/ConnectionDropMenu.test.tsx` — Edge Join first then palette order
    without Quote Input/Response, Load File, and the no-input types; choosing an item
    reports its type; Escape and an
    outside mousedown close, Escape also after focus has left the menu and
    with the event prevented for the canvas shortcuts; arrow keys move focus.
  - `frontend/src/utils/__tests__/canvasHitTest.test.ts` — the pane counts as
    empty canvas only when it is the uppermost element; an overlay without
    React Flow classes, a node, a panel, or a pane descendant covers it.
- **Strategy.** Predominantly unit and React Testing Library component
  tests, with a deliberate render-count "reviewer gate" for the store's
  selector-isolation contract, several regression tests named after
  historical issue/work-item numbers (#8, #31, #32, #33/#34, #35, #36,
  #37, #38, #39, #84, W0, W1.3, W1.4, Phase 2D-5), and benchmark-style
  assertions bounding the shallow-hash cost.
- **Known gaps.** `utils/flowHandles.ts` has no dedicated test file; its
  sentinel-collapsing contract is exercised indirectly by
  `frontend/src/hooks/__tests__/useEdgeHandlers.test.ts` and
  `frontend/src/nodes/__tests__/PipelineNode.test.tsx`.
- **`frontend/e2e/persistence/api-input-frame-alignment.spec.ts`** — the
  Playwright geometry evidence for port-name rows: an ordinary node's muted
  input label/target and single-frame output name/source share one horizontal
  slot and all four vertical centres within ≤3 CSS px; for
  one, two, three, and eight emitted API frames, each frame row's
  bounding-box vertical centre likewise coincides with its output handle's
  centre — asserted plain, with a warning-complete dot present, with a
  trace-active value pill, and with a ≥40-character truncating label in
  the row set; edges carry
  the correct labelled `sourceHandle` after render, save/reload, and an
  in-place frame rename — including a sole-frame source, whose edge
  persists the frame label and whose generated `main.py` names it in both
  `source_port` and the downstream signature; and a downstream node's
  input chips name the connected frames with the exact argument names.
  The DOM-only component suites above assert handle count/ids/order; only
  this suite proves the rendered geometry aligns.
- **`frontend/e2e/large-graph-drag.benchmark.spec.ts`** — a Playwright
  benchmark (tagged `@benchmark`, run via `npm run test:e2e:benchmark`, not
  the default e2e lane) that builds a 1000-node graph and drags a node across
  80 pointer-move steps, asserting frame-time and input-latency p95 budgets.
  This is the only real-browser performance coverage of canvas drag
  responsiveness; the unit/component tests above cover correctness, not
  frame timing under load.
- **`frontend/e2e/edge-join.spec.ts`** — the normal Playwright lane's
  deterministic Edge Join workflow. It proves pre-release compatible-edge
  feedback and real gesture insertion; same-name-key configuration and
  joined preview rows/columns; save/reload preservation of the compact node,
  role handles, config, and split topology; a second insertion on the same
  branch; exact preservation of a named API-input `sourceHandle`; immediate
  drill into an unsaved whole-graph submodel with that API Input and its
  authoritative frame handle rendered; and a
  downstream trace retaining both Edge Join ancestors — as steps, or the one
  above a join read from its shared snapshot as an omission naming that seed —
  leaving them undimmed,
  and highlighting their connecting path while reserving node-active styling
  for column-relevant steps. All
  drag points are derived from live locator geometry and every assertion is
  an observable DOM, preview, trace, or persisted-pipeline outcome.
- **Initial view fit.** `frontend/src/components/__tests__/InitialViewFit.test.tsx` pins no
  fit while a node is unmeasured, one `fitView({ padding: 0.15 })` once all are, and no re-fit
  on later initialisation flips. `frontend/e2e/canvas-assurance.spec.ts` proves every node of
  the loaded pipeline ends inside the canvas in a real browser; React Flow's `fitView` prop
  left that fixture at zoom 2 on its first node.
- **Box selection reset.** `frontend/src/components/__tests__/BoxSelectionReset.test.tsx`
  drives the component against a vanilla store shaped like React Flow's: the
  group kept while its nodes move, are re-measured, or reorder; ended when a
  just-created node is selected exclusively, when select-all widens the
  selection, and when undo or a reload clears it; and a later box selection
  tracked afresh. `frontend/e2e/box-selection.spec.ts` proves it in a real
  browser: after a box selection, a node dropped from the palette follows its
  first drag and opens its own context menu on the first right-click; without
  the reset, React Flow 12.10's rectangle left the node doing neither until
  the canvas was clicked.
- **Initial-load document fingerprint.** `tests/test_server_pipeline_routes.py` and `tests/test_server_websocket.py` pin that both load
  routes name `pipeline_document_fingerprint` of the returned document and that a first
  resync carrying the loaded header produces no frame. `frontend/src/api/__tests__/client.test.ts`
  pins `loadPipeline` returning the header's fingerprint and rejecting, without retrying,
  a response that names none; `frontend/src/hooks/__tests__/usePipelineAPI.test.ts` pins the load recording it and a
  repair adoption clearing it; `frontend/src/stores/__tests__/useDocumentStatusStore.test.ts` pins live replacement and
  clearing on system failure and reset; `frontend/src/__tests__/hooks/useWebSocketSync.test.ts` pins the first
  connection sending the loaded fingerprint and a post-`parse_error` reconnect sending
  none. `frontend/e2e/core-flows.spec.ts` proves it in a real browser: the first `resync`
  frame carries the load response's header, and the first `pipeline_document_update`
  the page receives is a later external edit, not the document it just loaded.
- **Active node visibility.** `frontend/src/utils/__tests__/nodeReveal.test.ts`
  pins the geometry: no move for a fully visible node (even inside the
  margin), least pans on each edge at non-unit zoom, centring on an axis the
  node cannot fit, and centred placement. `frontend/src/hooks/__tests__/useActiveNodeReveal.test.ts`
  drives the hook against a vanilla store shaped like React Flow's: arming on
  activation, no move for an unmounted canvas, waiting for a just-created
  node's measurement and moving only outside the store listener, same-frame
  compensation of a later resize (including once a glide has ended), refining
  (and not interrupting) a glide in progress, placing the next active node while
  an interrupted glide's promise never settles, disarming on a DOM gesture but
  not on a programmatic move or
  unrelated centre request, disarming on deactivation, and node-search
  centring once, including for the already-active node.
  `frontend/e2e/active-node-reveal.spec.ts` proves it in a real browser: a
  node panned into the canvas's bottom-right corner is moved inside the canvas
  once the inspector and preview pane open, at unchanged zoom, and a node
  chosen in node search ends up horizontally centred in the narrowed canvas
  at zoom 0.8.

## Recovery tracing boundary

Trace projection must retain explicitly unavailable submodel cards without resolving
their missing definitions. They have no executable child trace mapping until repaired.
Ready submodels still require a valid canonical identity and definition; malformed
ready state continues to fail clearly. A recovery placeholder must not crash canvas
rendering before the user can select its recovery actions.
