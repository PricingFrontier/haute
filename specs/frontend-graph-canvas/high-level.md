# Frontend Graph Canvas — High-Level Specification

## Purpose

The graph canvas is the visual editor at the centre of Haute: a React Flow-based
DAG surface where a pipeline (data sources, transforms, sinks, submodels, and
special nodes like edge-joins and live switches) is built by placing nodes and
wiring edges between them. This component owns three things: (1) how a node
renders on the canvas across zoom levels and states, (2) the single
in-memory source of truth for the graph (nodes, edges, preamble text, and
the nested submodel metadata) with undo/redo history and derived dirty
tracking, and (3) a read-only context
bridge that hands a graph snapshot to the node-inspector panel without prop
drilling. Every other panel, preview pane, and editor in the app reads the
graph through one of these two channels (the ReactFlow canvas or
`useGraph()`), so their correctness depends on this component behaving
consistently.

## Scope

In scope:
- Node and handle rendering across zoom, status, trace, comparison, and
  submodel-boundary states.
- Top-level canvas interactions: selection, node/edge creation and mutation,
  edge-join insertion, context/keyboard gestures, rename, layout, and
  save/commit gating.
- The single graph state/history/dirty contract and its read-only bridge to
  inspectors.
- Pipeline load/save, cache-aware previews, external code-to-canvas sync, and
  submodel navigation from the browser side.
- Read-only historical comparison and its inert configuration inspector.
- Graph payload construction, normalisation, diffing, layout, connection
  validation, and canonical node-type metadata used by those behaviors.

Out of scope (owned by neighbouring components, linked where they exist):
- Individual node configuration editors and the node inspector panel body —
  [frontend-node-editors](../frontend-node-editors/high-level.md). (The comparison inspector reuses those same editors
  read-only; it does not reimplement them.)
- Toolbar, node palette, and other general editor chrome. Canvas-gesture
  rename and submodel dialogs remain in scope.
- Version-control UI and the async operations that populate VC history
  entries — [git-integration](../git-integration/high-level.md). The save path
  consumes git state but does not implement git operations.
- Trace overlay computation — the canvas only renders the resulting visual
  state.
- Background job polling.
- The workbench's tables and the Workbench Input and Workbench Output node types —
  [workbench](../workbench/high-level.md). Their ports are the tables the workbench store
  fetched, and the editor shell removes their connections to tables a fetch no longer has
  through `useWorkbenchConnections`.
- Backend submodel occurrence, public-port, and endpoint behavior —
  [submodels](../submodels/high-level.md). This component owns only browser
  navigation and endpoint consumption.

## Behaviour

### Reusable submodel instances (normative)

The canvas treats a submodel definition as shared library state and each
`SUBMODEL` node as an independent occurrence. A definition can be instantiated
from an existing occurrence through **Create instance**. The action creates a
new node whose node id equals its minted alias (`node.id == data.label == config.alias`),
copies no internal graph or file, starts with no bindings, and participates in the normal
undo/redo snapshot. It is available only in the parent view; nesting remains
unsupported.

A plain node is reused the same way, once it is wrapped in a one-node
submodel (see
[submodels](../submodels/high-level.md#reuse-instances-of-nodes-and-submodels-normative)).
Its **Create instance** sends `POST /api/submodel/instance` with the node, the
graph and the document's revision, and commits the returned graph (the node
replaced in place by a submodel holding it, an unbound instance beside it) as
one undo step, as a grouping is committed. From then on both are ordinary
submodel occurrences, drawn, opened and previewed as any other; how many
nodes a definition holds changes nothing on the canvas.

Each occurrence owns its label, position, selection, and incident edges.
One identity per submodel occurrence: the occurrence node id is its name
(`node.id == data.label == config.alias`). Renaming an occurrence renames its
alias and rebinds downstream consumers without code edits (an instance's
outputs are named after it, so its consumers' frames are renamed as an
ordinary node's are); as for an ordinary
node, the React Flow node id stays until Save, when codegen emits the name and
the reparse re-keys the id. It never renames the definition file. A proposed occurrence rename is refused early if
the name is not a canonical identifier (error: `Occurrence names must be identifiers; use "<functionName>".`),
and, like any rename, when the server's naming rule refuses it (below).
Exactly one occurrence is the editable definition owner; created instances persist
`instance_of` pointing directly at the owner's occurrence name. Opening the owner
navigates to the shared definition editor and shows that edits affect every
occurrence. Opening an instance presents the same definition with an explicit
read-only indicator. The panel and every canvas mutation path reject edits in
that view while preview, trace, selection, copy, pan, and zoom remain usable.
Removing or dissolving targets the clicked occurrence name, and an owner cannot
be dissolved while instances reference it.

Submodel cards render only declared public ports. Handles are
`in__<name>`/`out__<name>`; input labels come from the port name and output
labels show each output's name (the port name on an owner; on an instance, its
name, or `<instance>_<port>` when the definition has several outputs); internal
child ids are neither rendered nor accepted as parent endpoints. Each canonical
input handle accepts at most one parent binding. A connection dropped on an
instance's inputs socket binds by the submodels binding rule: the public input
named like the incoming frame, else the one input the instance has not bound,
else the input the user picks from a list shown at the drop; a drop on an
instance whose every input is bound is refused with a message naming it. An
occurrence's panel lists its public inputs with the connection feeding each,
and choosing another connection re-targets the edge. A connection
between occurrences is allowed only output-public-port to input-public-port.
Stale, missing, wrong-direction, or internal-child handles are blocked with an
actionable error rather than repaired heuristically.

Before saving a shared definition edit, the client and server validate every
live occurrence against the proposed interface. Ordinary boundary rewiring that
would remove or change a bound public port hard-blocks the transaction and lists
all affected instance/port pairs. The explicit remove control in the owner's
Input inspector instead retires the chosen public input, its internal routes,
and every occurrence binding together as one undoable transaction.
Interface-preserving internal edits save once and become visible from all
occurrences. Per-instance internal overrides are not offered.

Reload, WebSocket replacement, create/dissolve response hydration, undo/redo,
breadcrumbs, comparison views, and dirty-state tracking preserve occurrence
and port identities, the complete definition graph metadata, and occurrence-specific
positions and bindings. The document invariant requires that every submodel occurrence
node id strictly equals its alias (`node.id === config.alias`); parsing throws
`${PARSER}: submodel node <id> id must equal its alias` if violated. When a reloaded
document omits the currently drilled submodel occurrence, the reload fail-safe returns
to root view, clears `activeSubmodelIdentity`, resets the view stack to the pipeline level,
and displays the parent graph without throwing.

An output-interface edit is published only with an exact authoritative handle
identity map on every parent occurrence. While that identity is resolving,
later boundary gestures extend the same pending candidate and supersede only
the obsolete request; they are not recomputed from the last committed graph or
reported as failed workspace changes. Staleness is judged structurally — node
and edge identities and every definition's public interface — not by object
identity, so selecting or moving a node while identities resolve extends the
pending candidate and those positions and selections are merged into the
committed view rather than reverted. A deletion batch's other changes (a
move, a drag's release, a selection) land on the canvas at once while the
deletion waits. Only a structural change voids the candidate, with the error
toast.

- **Node rendering.** All pipeline node types other than `submodel`,
  `submodelPort`, and the recovery renderer render through one component,
  `PipelineNode`, dispatched via a shared `nodeTypes` registry
  (`frontend/src/utils/nodeTypeRegistry.ts`) so the live editor canvas and the
  read-only comparison canvases never disagree on which component renders a
  given node type. Every node renders at full detail at every zoom level — zoom
  changes scale and nothing else — plus a distinct marker/pill render path for
  edge-join nodes. Full detail at every zoom keeps an API input's emitted frames
  and node names readable exactly when the whole graph is in view. An ordinary
  card's body name is right-aligned on the card, matching the placement of
  API-input and submodel output-frame names; this alignment also applies when
  that body name is the node identity rather than a labelled output handle.
- **Canonical data-I/O nodes.** The 19-type frontend vocabulary matches the
  backend enum and includes `dataInput` and `dataOutput`. Data Input is
  source-only; Data Output is a
  sink with one upstream input. Neither is a singleton. Their new-node
  defaults contain only the active discriminated branch, and an incomplete
  required choice remains visibly incomplete rather than gaining an
  invented provider or format. Data Output is intentionally
  non-previewable: selecting the sink opens its editor without invoking a
  potentially side-effecting output operation.
- **Handles.** A standard node gets one target handle (left) and one source
  handle (right). Source-only and sink-only node types suppress the handle
  they don't have. Edge-join nodes render a base target handle, a join
  target handle that repositions (top/bottom/both) based on the live
  geometry of whatever is connected to it, and one output handle. API-input
  nodes render one labelled source handle per eligible frame — every table
  marked `emit: true` with at least one selected column and a valid
  identifier label — **from one frame up**: the handle id is always the
  frame's raw label, a sole frame included, so every edge an API-input
  creates names the frame it delivers and there is no null-id single-frame
  mode. A node with zero eligible frames renders no source handle, so a
  source that emits nothing cannot be wired and every persisted API-input
  edge names a frame. The labelled handles are
  mounted on the body's frame rows, so each dot sits at the vertical centre of
  the row naming its frame, and they stay there at every zoom level. Every
  ordinary source handle and labelled frame-row source handle permanently exposes
  the muted-pastel inside half of its outlined full hover circle, derived from
  that node's own accent. One marker is centred on and clipped at the real edge
  origin at rest, then unclipped and strengthened on hover; the hover state is
  not drawn by a separate shape that can drift from the resting marker. An ordinary
  single-output handle is mounted in
  the body-name row rather than centred on the whole card, so its marker and
  edge origin sit directly beside that output name just as every multi-frame
  handle sits beside its frame name. The marker is decorative and
  pointer-transparent; the underlying React Flow handle retains connection
  geometry and its larger invisible hit target. Edge-join markers keep their
  specialised quiet-handle treatment. Input-capable ordinary cards mirror this
  structure on the left side of the same body slot used by their single output:
  the real default target handle and muted-grey lowercase `inputs` text share one
  horizontal row with the right-aligned output name and source handle. A
  pale-accent right-facing inside half of the connector's outlined hover circle
  extends into the card from the target edge origin;
  source-only cards simply omit that left-side content rather than adding another
  row. A collapsed submodel occurrence likewise exposes exactly one visible
  muted `inputs` target in its first output-frame row, or a standalone row when
  it has no outputs. Every incoming frame uses that shared socket; public input
  names and per-frame handles are deliberately absent from the collapsed card.
  The edge is stored against its canonical named port at the same visual origin.
  On an owner, a previously unseen authoritative frame identity creates that
  public port; on any occurrence, an identity already declared by the definition
  binds the existing port. A copy rejects identities that would change the
  shared interface. After drill-in, the Input boundary is the multi-frame output:
  it lists every named public input as its own source row for internal routing.
- **API-input body.** An API-input node with at least one
  eligible emitted frame uses its body as the frame list: each visible
  frame name is a full-width row paired with its output handle, and the
  generic instance name is suppressed (presentation only — the persisted
  label still drives the accessible name, `data-testid`, editor,
  selection, codegen, and tracing identities). Exactly one visible frame
  shows that frame's name the same way, on its own labelled handle. Zero
  eligible frames suppresses the instance name and shows only a muted,
  right-aligned "No emitted frames" hint. Visibility
  mirrors runtime eligibility — `emit: true`, at least one selected
  column, and a valid (non-blank, non-duplicate) raw label — and a long
  name truncates with the full name available as a tooltip. Frame labels
  use the same semibold primary-text typography as node names.
- **Visual state.** Every node renderer (`PipelineNode`, `SubmodelNode`, and
  `SubmodelPortNode`) draws every canvas flag from one shared derivation: a
  selection border; a dashed resting border for submodel occurrences; a "LIVE"
  badge on live-switch nodes when the active data source is live; one
  run-status dot that is green for a clean success, yellow for a successful run
  with an execution or schema warning, red for an error, and pulsing while
  running; a standalone yellow warning dot only when schema warnings exist
  without a completed run status; trace-active glow and border, trace/hover-dimmed
  opacity (`0.25`), trace/change focus ring (`_traceFocused` / `_changeFocused`),
  and the active `_traceValue` pill; and, in the read-only comparison view, a
  diff ring (solid glow for added/removed/changed, dashed outline for
  moved-only). An unknown `nodeType` reached by `PipelineNode` renders the
  unavailable card (`UnavailablePipelineNode`) rather than falling back to a
  Transform card. Edge-join status and warning dots stay within the visible
  marker ellipse.
- **Hover highlight.** While no trace is shown, the pointer over a card
  brightens every edge into or out of it and dims the other edges and the
  cards none of its edges reach. Over one of a card's frame rows (a Quote or
  Workbench Input's frames, a Workbench Output's tables, a submodel
  occurrence's outputs, a drilled Input boundary's ports) the highlight
  narrows to the edges on that row's handle: the card and the cards at their
  other ends stay lit and everything else dims. The header and the left end
  of a submodel's first row, where its `inputs` socket sits, keep the
  whole-card highlight; the narrow gap between two
  rows keeps the row last pointed at, so moving down a list does not flash
  every edge. A click on a card clears the highlight until the pointer next
  enters a card.
- **Submodel nodes** use the same opaque card, full-width coloured header,
  and frame-row presentation as a full-detail API-input node. The header
  keeps the package icon and is titled with the occurrence alias in
  primary-foreground text, with no type label or badge. The body does not
  expose the backing file or repeat the name. A canonical occurrence resolves `config.definition_id`
  against the typed definition registry, derives its accessible child count
  from the definition graph, renders one generic left-side `inputs` socket, and
  renders every public output row with its `out__<name>` handle and
  name. Public `in__<name>` targets are co-located invisibly at the generic
  socket so stored bindings stay canonical without becoming multiple visible
  inputs. Submodel cards have no default persisted target handle: every stored
  binding names a declared port.
  A missing or invalid referenced definition is a visible `role="alert"` state,
  never an empty-looking card. A submodel with no exported ports renders no
  source handle.
- **Drilled submodel boundaries** are exactly two composite
  `SUBMODEL_PORT` nodes, one Input and one Output, rather than one marker per
  external source or target. Both boundary headers use the same right-pointing
  arrow to communicate left-to-right graph flow; handle direction remains
  source-right for Input and target-left for Output. In the canonical
  projection, Input lists one row per declared public input port and maps its
  immutable `name` to one or more ordered internal target endpoints. Its
  child-side executable input name is the public input port name. Selecting the owner Input
  boundary shows those same frames in the inspector using the standard Inputs
  chips and remove affordance. Removing a frame explicitly deletes its routes
  and all parent bindings to that port across occurrences;
  the edit is atomic and undoable. A read-only drilled occurrence renders the
  list without remove controls. Output keeps one target handle;
  every child-to-Output mapping carries an immutable public output `name` and
  one internal source endpoint. A canonical occurrence contributes each
  output's name downstream: the owner its sanitised public port names, an
  instance its own name or, with several outputs, `<instance>_<port>` (see
  submodels Output names). Parent bindings stay on
  `in__<name>`/`out__<name>`. Changing internal endpoints while retaining
  a port name and direction is a compatible shared-definition edit. Incidental
  removal or direction changes of a bound port are rejected atomically across
  all occurrences; only the explicit Input-inspector action performs cascading
  interface retirement. Both composite nodes remain visible when empty and
  keep their current canvas positions while structured endpoints change.
  Reconciliation is definition-based and atomic: stale or malformed port
  bindings fail visibly instead of becoming draft child-id edges. A boundary
  edit is one step of the document, so Undo and Redo restore the definition
  and the parent pipeline together, whichever view is open. Each
  composite records the external parent node ids it represents, so flat-graph trace
  steps still highlight the corresponding Input or Output card after the
  per-parent markers are collapsed. Input-to-child and child-to-Output edges
  use the same solid default edge rendering as ordinary main-canvas edges;
  submodel boundaries add no private stroke or opacity styling.
- **Graph state.** One store owns nodes, edges, imports preamble, global constants, and nested
  submodel metadata so every frame rename is one coherent transaction.
  Submodel occurrences rebind only their parent edge because definition configs
  already use public port ids. User-meaningful changes push one complete snapshot;
  transient drag motion, external sync, and continuous preamble editing use a
  non-history path. A whole-document load is a distinct atomic transition: it
  installs all four persisted fields, establishes that exact snapshot as the
  saved baseline, clears undo and redo, and advances cache/context versions
  monotonically. Undo/redo restores all four graph fields and the global constants together and retains
  transient server-owned editor identities required by the live graph; Save
  payloads and dirty fingerprints omit those identities.
- **Save waits for committed editor work.** A value still being typed in a
  panel, and a node update or rename that is still resolving a server-owned
  identity, are part of the edit that preceded the Save gesture. Save,
  Save-then-Commit and a node-scoped "Save node" go through one barrier
  (`useGraphCommitController.settleEdits`): it commits every open panel draft,
  then waits for every such in-flight graph commit before the save reads the
  graph, and the save aborts visibly if an in-flight commit is rejected. No save
  persists the earlier graph and reports success while the visible edit lands
  afterwards.
- **A boundary edge's port is its handle.** An edge into or out of a submodel occurrence names
  the public port in its `in__<name>` or `out__<name>` handle; `PipelineEdge` carries no other
  port field.
- **Undo/redo** operates over a single stack that can hold either a graph
  snapshot or a version-control history entry, so a branch switch and a
  graph edit interleave and reverse in the order they actually happened.
  Both undo and redo stacks retain at most 100 entries. An entry shares every
  node, edge and definition its step did not change, and every unchanged
  child of a changed definition, with the entries beside it and with the
  canvas, so its size follows what the step changed: one hundred edits beside
  a 100,000-row rating table hold the table once, whether it is in the
  pipeline or in a submodel. The graph replaces a node or edge it changes and
  never writes into one in place; everything the graph store holds is frozen
  as it is committed, so a write into a node, its settings or the lists
  holding them fails loudly instead of going round the dirty flag, history and
  the saved baseline.
- **Dirty state** is derived, not imperatively toggled: it's a fingerprint
  comparison over persisted nodes, edges, preamble, and submodels against the
  last-saved snapshot, recomputed on every persisted mutation. Undoing back
  to exactly the saved state always reports clean. Every fingerprint is made of
  one digest per node, edge, definition and definition child, kept for as long
  as that object lives, so an edit costs what it changed: typing into a code
  node beside a 100,000-row rating table takes well under 5 ms, not the size of
  the table, in the pipeline or inside a submodel, and so does any edit the
  editor's update plan makes beside a submodel holding one.
- **Graph context.** `GraphProvider`/`useGraph()` exposes a render-stable
  `{allNodes, edges, submodels, preamble}` snapshot to the node inspector's
  subtree. Calling `useGraph()` outside a provider throws immediately.
- **`App.tsx`'s `FlowEditor`** is the orchestrator: it wires ReactFlow's
  event props to interaction hooks, decides which preview pane to show for
  the currently active node, owns local UI state (selected node, context
  menu, dialogs), and gates Save/Commit behind the current
  version-control working-branch state before delegating to the save API.
- **Names are allocated on create and checked on rename.** Every node-creating
  gesture (palette drop, edge-drop, edge-join insertion, Duplicate, paste, Create
  Instance) sends its new nodes, with the whole document as save would receive it
  (preserved blocks included; inside a drilled submodel, the live child graph in place of its
  definition's, and every node scoped to that definition) as naming context, to the editor
  identity request with `allocate`; each node takes
  the label the server allocates, the first free one in request order (`X copy`,
  then `X copy 2`; a default such as `Transform 7` gains a suffix when taken), and a
  submodel occurrence the first free alias (`rates`, then `rates_2`), which is also
  its label. The batch is applied together or not at all behind the existing
  stale-request fences. A rename sends the same context without `allocate`, and is judged
  again when any other name or the preamble changed while the server judged it, whether the
  verdict accepted or refused it; a name
  the naming rule refuses (another node's name ignoring case, a reserved or built-in
  name, a support-code helper) comes back as a collision whose message the rename
  surface shows inline, and nothing is applied. The Rename dialog and the node
  panel's header share one client validator for the label's shape
  (`utils/nodeNameValidation.ts`: non-blank, at most 200 characters, no control
  characters or backticks); the header shows its refusal inline too. A config edit
  that does not rename keeps the node's name and sends no naming context. The Create
  Submodel dialog stays open with the typed name and shows a refusal inline,
  closing only on success.
- **Fixed names.** A request input and a response node are named by their type alone
  (`quote_input`, `quote_response`, `workbench_input`, `workbench_output`, READ-46): a new
  or pasted one takes that name, never a numbered one, and the editor offers no rename for
  it (a submodel holding one keeps its own Rename). The server's name allocation refuses
  one whose name another node holds, saying to rename that node.
- **Node CRUD.** Deleting an ordinary node removes it and every edge touching
  it as one atomic undo step. Duplicating offsets the copy's position and is a
  no-op for singleton node types (the request inputs, Quote Input and Workbench Input,
  which share one slot, and the response nodes, Quote Response and Workbench Output, which
  share another). Generic Duplicate is unavailable for a submodel occurrence,
  and the handler directs callers to Create Instance; paste skips a copied
  occurrence with the same direction, and skips submodel boundary cards. The
  palette, duplicate, paste, instance, and context-menu paths consume the same
  singleton metadata,
  matching the backend save invariant. Create Instance also refuses a Data Output (two writers to one destination) and a Source
  Switch, which routes by its own input names; the instance guard lives in the shared
  handler rather than in each caller's enabled-state check, so a new entry
  point cannot reach an unguarded path. Creating an
  instance of an ordinary node wraps it in a one-node submodel through
  `POST /api/submodel/instance` (above); no ordinary node carries
  `config.instance_of`. Creating an instance of a canonical `SUBMODEL` retains only its
  `definition_id`, allocates a fresh immutable node id and collision-free alias,
  labels the copy with its alias,
  copies presentation defaults, and starts with no boundary bindings as one undo
  step. Deleting a submodel occurrence is owner-aware: an instance copy (valid
  `instance_of`) deletes exactly like an ordinary node — together with its
  incident edges, as one undo step — from the context menu, the delete handler
  and the window keyboard shortcut. The definition
  owner (or an occurrence with malformed identity) is refused on every one of
  those surfaces with a visible explanation, because it anchors the shared
  definition; "Dissolve Submodel" is its only removal path. A mixed keyboard
  selection of nodes and edges removes the eligible selected nodes, their
  incident edges, and any separately selected edges in one undoable graph
  transaction while preserving unrelated unselected edges, and spares owners
  with an explanatory toast while the rest of the selection still deletes. An
  explicitly selected boundary edge remains deletable — removing a binding is
  an ordinary edit. Delete and Backspace both reach that one keyboard handler:
  React Flow's own delete key is off, so a deletion made with either key is
  one undo step, and one Undo brings back the nodes with every edge.
  Auto-layout runs ELK asynchronously, guards against
  overlapping runs from repeated clicks, and re-fits the view once positions
  land. It arranges the graph left-to-right with crossing reduction and straight
  branch continuations, accounting for measured card sizes and visible connection
  points (including named frame outputs and join inputs). It changes positions
  only: when ELK finishes, the computed coordinates are merged onto the live
  nodes by id (preserving any node data, config, label, selection, or measurement
  changes made while layout ran, and replacing concurrent position changes) only
  while the initiating document, submodel navigation scope, and graph topology
  (node ids/origins and edge endpoints/handles) remain current; if a node or
  edge was added, deleted, or rewired, or the document or submodel view changed,
  the obsolete layout is rejected with an informational toast without mutating
  the graph, pushing history, or fitting the view. Layout before nodes mount uses estimated dimensions and unconstrained
  connection points; invalid layout output fails without applying partial positions.
  Node-cache cleanup for an ordinary deleted node is deferred one task
  tick past the graph mutation so no component reads a torn state in the same
  render.
- **Connecting nodes.** Dragging from a handle and releasing on a compatible
  handle commits a normal edge. An edge that would close a loop (a node
  reaching itself, as `loop_b` back into `loop_a` after `loop_a` into
  `loop_b`) is refused with "Connection rejected: that connection would create
  a cycle" and the edges stay as they were: the pipeline runs each node after
  its inputs, and a save or a preview of a graph holding a loop is refused by
  the server with the nodes it involves, never answered as an incident.
  Releasing on an *existing edge* inserts an
  edge-join node at the drop point and rewires that edge through it;
  releasing one source handle on another source handle also inserts an
  edge-join (base + join inputs), including via a synthesized touch-event
  drop point on touch devices. While a source-handle gesture is over an
  existing edge, the editor hit-tests that edge against the current graph
  before release. A compatible edge is rendered with a distinct insertion
  highlight and accompanied by a named live status message; moving to
  another edge transfers the feedback, while leaving the edge, leaving the
  canvas, cancelling, or ending the gesture removes it immediately.
  Target-handle gestures and incompatible, stale, self-join, or
  cycle-forming edges never receive valid-target feedback. Release
  revalidates the current graph rather than trusting the earlier hover
  result. A valid release preserves both source and target handles while
  splitting the edge, selects the new edge-join, and records the complete
  rewrite as one undoable action. A rejected edge release reports its
  actionable edge-join reason without changing nodes, edges, selection,
  dirty state, or history. Releasing a source-handle gesture on empty
  canvas — not on a node, handle, edge, or canvas control — opens an Add
  node menu at the release point instead of cancelling. It lists Edge Join
  first, then every palette type in palette order except the types that
  take no input (Quote Input, Data Input, Constant), Quote Response, and
  Load File, so no singleton type is ever offered.
  Choosing a type creates that node at the release point with the dragged
  output as its input (an Edge Join's base input), selects it, and records
  node and edge as one undoable action. A connection the new node could
  not accept is refused with the connection-rejection toast and creates
  nothing. Escape, a click outside the menu, or a click on the canvas
  closes it without changing the graph. A target-handle gesture, a
  gesture from a submodel boundary port, and a read-only canvas release on
  empty canvas as a no-op. Self-loops, duplicate edges, a third input to an edge-join, a role
  (base/join) that already has an input, and a connection that would exceed
  a node type's `maxInputs` are all rejected silently or with a named toast.
  Dropping a palette item parses its
  drag-carried JSON config and creates a node at the drop position; a
  malformed payload never creates a node with an empty config.
  Clicking a node opens/updates the inspector panel and, unless the node
  type is non-previewable, a preview pane is about to render instead, or a
  structured API-input has not yet acquired its required `tables[]` schema,
  triggers a debounced preview fetch (a longer debounce for Optimiser
  nodes). Selecting that incomplete API-input still opens its editor and
  clears any prior node's preview, but does not issue a predictably failing
  execution request; Infer Tables followed by an explicit refresh is the
  normal first-preview flow.
- **Box selection.** A left-drag across empty canvas selects every node it
  touches, and React Flow holds that selection as a group whose bounding
  rectangle drags the nodes together. The group lasts only while the
  selection is the one the drag made: a click on a node, an edge, or empty
  canvas ends it, and so does any selection the editor makes itself —
  dropping a palette item, creating a node from a connection drop, inserting
  an edge-join, pasting, duplicating, creating an instance, select-all, undo,
  redo, or a graph reload. A node the editor has just created and selected
  therefore drags and opens its context menu with the first gesture, not
  only after a click elsewhere.
- **Active node visibility.** The inspector panel and the preview pane take
  their space from the canvas, so opening them must not leave the node they
  describe hidden behind them. Whenever a node becomes the inspector's active
  node — clicking it, dropping it from the palette, inserting an edge-join,
  choosing it in node search, or navigating to it from the recovery banner —
  the editor keeps it inside the canvas area that remains. If any part of the
  node lies outside that area, the view pans, without changing zoom, by the
  least distance that places the node at least 40px inside the canvas edges;
  on an axis where the node cannot fit with that margin it is centred
  instead. A node that is already fully visible never moves the view. The
  first placement glides over 200ms, matching the inspector's slide-in. While
  the same node stays active, later layout changes — a lazily loaded preview
  pane mounting, the inspector or preview pane being resized, the node's own
  size changing — are compensated in the same frame, so the node never
  appears covered. A user pan or zoom gesture ends this for the current node,
  so the editor never pulls the view back after the user has deliberately
  moved away; the next node to become active starts it again. Programmatic
  view changes (fit view, auto-pan) do not end it. Node search is the one
  centred placement: it centres the chosen node at zoom 0.8 within the canvas
  area that remains once the inspector is open, not within the canvas as it
  was before the inspector opened.
- **Pipeline load and save.** The pipeline loads once on mount with a
  cold-start retry policy. Once every node of the loaded document has been
  measured, the canvas fits all of them into view (padding 0.15) once per
  canvas mount — the editor canvas mounts on page load and again when it
  returns from the comparison, source-only, or load-failure views, each time
  with a fresh viewport; it never fits a partially measured graph, which would
  zoom onto whichever nodes happened to be measured first. Its versioned editor-document response is validated before state
  changes, then adapted to React Flow; recovery wire nodes never enter the canonical graph
  store directly. `ready` documents retain normal behaviour. A `degraded` document renders
  every recoverable element, marks unavailable or blocked nodes separately from transient
  execution status, shows one summary banner, and exposes the selected element's diagnostic
  and source/config location. A `source_only` document (a file that is not valid Python, or an
  unexpected recovery defect) replaces the canvas with the readable current source and
  document diagnostics, including the syntax error's location and the instruction to open the
  source there in an editor. Authored recovery states do not produce the
  generic load-failure toast; transport, authentication, unreadable-source, and response-
  contract failures render the dedicated load-failure surface. A dedicated document-status
  store is authoritative for status, capabilities, diagnostics, revision, and source-only
  text; the request-facing revision ref is updated atomically as its mirror.
  A node whose ready persisted `type` or `data.nodeType` is outside the canonical vocabulary
  is rejected at that parser boundary; unknown authored decorators use the recovery renderer
  instead of a canonical node type. Save validates config references and
  edge-join wiring first — a broken edge-join blocks the save outright with
  an error toast, while broken config references only warn. A concurrent
  second save can never let an older response's `markSaved` clobber a newer
  one's. Initial canvas seeding and every successful whole-pipeline
  load/switch use the same full-snapshot load action; a missing preamble or
  submodel collection becomes its canonical empty value, so no persisted
  field, saved baseline, or history entry can survive from the prior
  document. Backend edge metadata that is not a React Flow UI-only field
  remains present in the captured save snapshot and outgoing graph payload. Non-editable
  module-level preserved blocks and `source_revision` live in request-facing
  refs alongside `sourceFileRef`: load records both, save sends the preserved
  blocks unchanged, and a successful save replaces the revision with the
  committed response value when no distinct intervening revision arrived. A
  filesystem notification for that same committed revision may arrive before
  the save response; the successful response
  acknowledges that self-notification, restores graph synchronisation, and
  clears its conflict banner. A distinct intervening revision remains blocked
  as an external change rather than being hidden by the save response.
  All ordinary graph mutation, layout dragging, undo/redo, Save, submodel transforms,
  assistant graph edits, and execution/publication actions derive from one document-status
  fence and are disabled unless the corresponding server capability is present. Selection,
  panning, zooming, diagnostic navigation, and raw source/config inspection remain available
  in recovery states; frontend affordances never replace server-side admission checks.
- **Manual calculation.** The session's calculation mode (Pipeline settings,
  session-only, starting Automatic) decides whether selecting a node
  calculates it. In Manual, selecting shows the node's stored preview for the
  current source and row limit — or the empty "Refresh to preview" state —
  and sends nothing; a moved node-data epoch does not refetch it; the header
  marks a shown result "Out of date" once the structural version or epoch has
  moved past it. Refresh, or Ctrl/Cmd+Enter outside a form control or modal
  dialog, calculates in either mode.
- **Preview fetching.** Selecting or refreshing a node debounces, then
  fetches its preview; a cache hit for the same structural version, source,
  and row limit paints instantly and skips the network call, otherwise
  cached data paints immediately while a fresh fetch runs in the
  background. A preview runs the node and its ancestors and nothing below
  it: the response carries schema metadata for those ancestors without
  materialising them, which is the only column refresh an editor reads. A
  reader that can reach any node's columns rather than its own and its
  upstream — the save-time edge-join gate — only states a column fact about
  a stash stamped with the current structural version and source. The
  preview terminates in a definite ok/error state even if the graph
  structure changes mid-flight.
- **Column stash source identity.** Cached editor columns and schema warnings
  carry the source under which they were captured. Initial mount and a source
  change discard any stash from another or unknown source, returning that node
  to its ordinary not-yet-previewed state; the next preview lazily refills the
  required upstream columns. The preview path independently rechecks source
  identity so it remains correct while the state update is still settling.
- **Live code sync.** External edits to a pipeline's `.py` file arrive over
  WebSocket and replace the in-memory graph — but never while the user has
  unsaved local edits, where a banner asks them to reload or discard first
  and the tab is read-only. The banner's Reload file drops the local edits and
  reads the file again. A change on disk that is taken back (a slip in a code
  editor that saves as it goes, undone; a branch checked out and back) leaves
  the file as the edits found it: the tab remembers which document its edits
  were made on, and when that document arrives again the banner goes, the
  editor is editable and Save writes the edits on that revision. A rewrite
  that changes only the file's bytes (other line ends, a byte-order mark) is a
  different document and still locks: the server's fingerprint is the one
  identity of a document, and no second, looser one is kept beside it. While
  the tab is held back the node panel says so, never that load diagnostics
  are the cause.
  Once either side supplies a source identity, both sides must resolve to the
  same file; one-sided or foreign updates are ignored. Each accepted
  update advances a generation before asynchronous layout, so a later graph
  update or parse error permanently supersedes older work. Incoming edges
  are checked against the live node/handle set, including submodel boundary
  handles resolved from the canonical definition registry: unresolved edges
  remain in graph state and the save snapshot, a bounded warning names
  representative problems, and only the valid partition guides layout. Finite incoming
  positions, including `{x: 0, y: 0}`, remain authoritative; layout fills
  only missing/non-finite positions. Nodes, edges, preamble, and the required
  `submodels` value are applied as one guarded update, with the backend's
  explicit `null` empty-collection representation normalised to `{}` and the
  submodel, preserved-block, and source-revision refs updated before
  `markSaved`; any apply failure restores the graph fields and request-facing
  refs. An omitted submodels field or missing live `source_revision` fails
  loudly.
  Every resync — the first connection after the page loads as well as a
  reconnect — sends the fingerprint of the last accepted document, so the
  server skips re-sending an unchanged one. The initial load's fingerprint
  arrives with the document itself; loading a page therefore never re-applies
  the same document, never announces it as updated from file, and never
  re-fits the view or clears the selection it has just made. A save, a
  node-scoped save and a repair record the fingerprint of the document they
  wrote (the save's `document_fingerprint`, the other two routes'
  `x-haute-document-fingerprint` header), so a reconnect after them, or the
  watcher's frame of a repair's own write, skips the document the canvas
  already holds: no generation bump, no discarded job, no lost undo history
  and no "updated from file" notice. The save's fingerprint is adopted only
  together with its revision, for the snapshot it saved; edits made since stay
  dirty.
- **Submodel navigation.** Drilling resolves a canonical occurrence from its
  node type and `{definition_id, alias}` config and projects the view from the
  document the editor holds: the shared definition's children and edges, and
  boundary cards built from that definition's structured ports and the selected
  occurrence's parent bindings. Opening a submodel asks the server nothing, so it
  commits at once. Every node of the view is named as a loaded document names
  it: the children carry the identities the document gave them, and a boundary
  card's identity follows from its direction and its declared ports alone (its
  label is its name, and each port, already a canonical identifier, names its own
  frame), which the shared fixture
  `tests/fixtures/ui_contracts/submodel_port_identities.json` holds the server's
  resolver to. Opening is refused while the document cannot manage submodels,
  and opening supersedes a create or dissolve still waiting on the server.
  The view keeps the definition's authored child positions; only the two
  boundary cards are placed, the Input card left of the children and the Output
  card right of them, so a visit that edits nothing changes nothing in the
  document. The projection finishes before the view stack, graph, source-file
  refs, or selection mutate; a failure (such as a child with no identity to name
  its frame by) leaves the parent view byte-for-byte unchanged and reports one
  error toast. A successful
  frame records both `instanceId` and `definitionId`, so two occurrences of one
  definition navigate and return independently, and announces when edits affect
  more than one occurrence. Drilling into any occurrence, original or read-only
  instance, and returning by breadcrumb both close the side panels (Utility,
  Constants, Assistant, Git, Files), clear the selection, cancel any in-flight
  preview or trace request, and clear the preview and trace on show. Returning
  restores the source file recorded on entry, never a path reconstructed from a
  display label. Submodels do not nest: the graph store refuses a second view
  while one is open, so every breadcrumb below the active one is the main
  pipeline.
- **An open submodel is a view of the one document.** The graph store holds the
  authored document at all times: the pipeline's nodes and edges, every submodel
  definition, the preamble and the global constants. Opening a submodel records
  which occurrence the canvas shows (its focus), and the canvas is drawn from the
  document: the definition's children and edges, and Input and Output cards built
  from its ports and the occurrence's bindings. An edit made inside the submodel
  changes the document in the same update that changes the canvas: moving,
  configuring, adding, deleting or connecting a child changes the shared
  definition, and a boundary edit changes its ports and the bindings of every
  occurrence that uses them. An edit the document refuses (a public port another
  occurrence binds, an edit addressed to a read-only copy) changes neither the
  document nor the canvas, and says why. A request, a save and leaving the
  submodel all read the document as it stands, with no rebuilt copy to wait for or
  to lose an edit from. Execution annotations (a preview's columns, statuses)
  shown on a child belong to that occurrence, not to the shared definition.
- **One history, one step per edit.** Undo and Redo work as on the main canvas,
  wherever the edit was made: every edit is one step on one history of the
  document, and each step records the view it was made in. Undoing or redoing a
  step made in another view first shows that view; when the submodel it was made
  in no longer exists, the main pipeline is shown with a notice. Opening and
  leaving a submodel are navigation, not steps, and leaving shows the main
  pipeline of the same document. The document is clean exactly when it equals
  the last saved document. A whole-document load shows the main pipeline and
  keeps only version-control entries in the history.
- **Submodel creation is a toolbar action or a keyboard shortcut, not a
  context-menu item.** Selecting two or more nodes and either pressing Ctrl+G
  or clicking the toolbar's Submodel button opens `SubmodelDialog` for the
  name; there is no "Group as Submodel" right-click entry. The toolbar button
  is a second entry point, not a second policy: the same three rules gate both
  triggers (editable
  context, main canvas, 2+ nodes) and both answer a refusal with the same
  toast. The toolbar pair also exposes Instance, which runs Create Instance on
  a single selected node a definition can hold (a plain node is wrapped in a
  one-node submodel) — the context menu offers Create Instance only for
  submodel occurrences. Singleton availability is derived from the
  same canonical node-type metadata used by the shared handler; an attempted
  unavailable action remains explainable without being presented as enabled.
  The context menu's entry for an existing submodel node
  reads "Dissolve Submodel", not "Ungroup Submodel". Selecting exactly one
  submodel occurrence turns the toolbar's Submodel button into "Dissolve",
  which dissolves that occurrence through the same handler as the context
  menu entry; a read-only canvas refuses it with a toast, and Ctrl+G stays
  create-only. The button keeps the wider label's width in both modes, so
  selecting a submodel does not reflow the toolbar. A repeat click while
  that dissolve is in flight sends nothing: a second transform would
  supersede the first and report it as not applied. Clicking a submodel node
  opens the standard node inspector and previews its first output, or another
  chosen from the preview's frame selector (see
  [submodels](../submodels/high-level.md#reuse-instances-of-nodes-and-submodels-normative)). Create and dissolve are main-canvas
  operations: while a drilled submodel view is active both handlers refuse to
  run and toast an instruction to return to the main pipeline — the same
  client-side gate as save — instead of sending a mis-scoped request that the
  backend would reject with a misleading revision `409`. Create and dissolve
  send the retained parent `source_revision` as `base_revision` and include
  the untouched preserved blocks. Transform responses leave that persisted
  revision unchanged until the user saves. A `409` leaves the local graph
  unchanged and tells the user to reload. Dissolve also installs the returned
  graph's merged preamble and preserved blocks so support code contributed by
  a hand-authored child survives the next manual save. Its response and toast
  expose no child-file lifecycle compatibility state.
- **Version comparison.** A side-by-side (or, toggled, stacked) pair of
  read-only canvases shows a historical pipeline version against a frozen
  snapshot of the current one, with added/removed/changed/moved nodes ring-
  highlighted on the relevant side(s). Clicking a node on either canvas
  highlights its counterpart on the other and opens a read-only inspector
  showing that node's real config editor, `inert`. The historical graph is
  passed through the same authoritative editor-identity resolver as a live
  graph before either canvas renders; persisted history is not expected to
  contain transient `_functionName`, `_defaultInputName`, or
  `_sourceHandleInputNames` metadata.
- **Name violations banner.** A ready document loaded with `name_violations` shows a
  persistent banner listing each violation's message; clicking one selects its nodes (a
  submodel child by the occurrences of its definition) and opens the first. Save, run and
  preview are fenced while the list is non-empty. After each edit that could change a name
  (positions excepted; preamble edits included) the browser sends the whole graph, as save would, to the editor
  identity request and adopts the violations it returns, a newer edit superseding an answer
  in flight; the banner shrinks as renames fix them, and when the list is empty the fence
  lifts to the ready document's own capabilities (preview still needing a trusted source
  selection). A document loaded without violations is not fenced or revalidated this way,
  except for its input bindings: after an edit changes the frame labels of an API Input or the
  public input ports of a definition that the graph already held (a new node or definition
  asks nothing), the browser sends the same request. It sends it again after each such
  change or preamble edit while any returned violation with a `binding` remains, or while
  a request is still unanswered, which the later one supersedes. Those violations are
  shown where the name is set: under the API Input's frame label field (node editors)
  and in the drilled Input inspector beside the public input port. Save
  refuses them as before; they add no fence.
- **Recovery canvas rendering and minimal repair.** Unavailable and blocked nodes
  remain selectable and expose their diagnostics, source/config location, and
  deterministic blocking path instead of a normal editor. The recovery banner
  contains an accessible issues navigator, where a broken `connect()` line offers
  Remove connection. Unresolved connections render as
  non-interactive dashed overlays only when the server supplies two unambiguous
  recovery endpoints. Selection, pan, zoom, and diagnostic navigation remain
  available while every mutation is fenced. Minimal repair is the one deliberate
  exception to the degraded canvas's mutation fence. It is admitted only by
  `can_repair`, targets a server recovery identity, and never mutates the in-memory
  React Flow graph optimistically. After a confirmed removal succeeds, App validates
  and atomically adopts the returned editor document, clears the removed selection,
  advances the raw revision mirror, and replaces graph/history from that authoritative
  snapshot.

## Design rationale

- **Selector isolation is a hard contract**, not a convention: `useGraphStore`
  consumers must subscribe via selectors (`useGraphStore((s) => s.nodes)`),
  never the whole store, and `FlowEditor` memoises its chrome children
  (`Toolbar`, `NodePropertiesPanel`/`NodePanel`, and `ActiveNodePreview`/
  `DataPreview`) with stable callbacks so mid-drag position updates do not
  re-render the toolbar, inspector, or preview table on every drag frame
  (rendering at most once per drag, when `canUndo`/`canRedo` flips on the
  first drag frame). This exists because React Flow drag events replay
  many `position` changes per animation frame; a whole-store subscription or
  unmemoised chrome props would re-render every consumer on every frame of
  every drag. Dedicated selector-isolation and drag render-count tests enforce
  this by render count.
- **History-aware vs raw actions** exist to keep undo granularity at the
  gesture level. A raw path lets a 60fps drag update node positions without
  ballooning undo to one entry per pixel; a history-aware path snapshots
  once per user-meaningful action.
- **Combined graph mutations close an undo-atomicity bug class.** Updating
  nodes and edges as separate history actions for one delete, paste, or cut
  would require two undos; one complete snapshot makes each gesture reverse
  as one action.
- **Dirty is fully derived from a fingerprint comparison**: comparing the live
  graph against the saved reference ensures undoing back to the saved state
  leaves `dirty=false` without allowing boolean state and the saved reference
  to drift out of sync.
- **Three separate fingerprints at three granularities** — structural,
  panel-context, and persisted — exist so that expensive recomputation only
  happens at the granularity that actually changed. A position drag never
  rehashes node config; a preview-only field update (including per-output-handle
  column schemas) bumps the panel-context
  version (so the inspector panel refreshes) without bumping the structural
  version (so the graph isn't marked "changed" for undo-history purposes
  beyond what's needed). Whole-document loads are deliberate identity
  boundaries: they recompute all fingerprints and increment the structural
  and panel-context versions rather than resetting or conditionally reusing
  an earlier number, including when only nested submodel metadata changed.
  This prevents preview/result caches from treating a different loaded
  document as an earlier in-memory graph.
- **API-input handle ids are the raw configured table labels, never
  synthesized ids.** The backend's codegen round-trips through those exact
  labels, so a synthesized `port_<idx>` id would silently fail to resolve at
  execution time. A blank, duplicate, or non-identifier label therefore gets
  *no* handle at all rather than a fabricated one — consistent with the
  codebase-wide preference for loud failure over a fallback that's wrong and
  hard to notice. The editor mirrors the backend's identifier rule exactly
  (ASCII identifier `/^[A-Za-z_][A-Za-z0-9_]*$/`, none of the server's reserved labels: the
  Python hard keywords and the names generated code binds itself, `haute`, `pl`, `pipeline`,
  `submodel` and `global_constants`, served as the document capability
  `reserved_api_input_frame_labels`) before commit, because the label is also the downstream code argument
  name; the backend rule is ASCII-only precisely so this mirror can be
  exact rather than an approximation of Unicode `str.isidentifier()`.
- **Connections that would duplicate an input name are rejected at drag
  time.** Every ordinary incoming edge contributes its API frame label or
  sanitised source label. A canonical drilled Input contributes its sanitised
  public input port ID, and a canonical occurrence output contributes its
  output name (the sanitised public output port name from an owner and, from
  an instance, the instance's name or, with several outputs,
  `<instance>_<port>`). A connection whose derived name duplicates an existing
  executable input on the target is refused with a named toast, mirroring the
  backend's save-time `ParseError`. The
  alternative — accepting the edge and letting codegen suffix a parameter —
  is the hidden-rename behaviour this design exists to eliminate.
- **A rejected targeted connection explains why on release.** Hover validation
  remains side-effect free, but releasing over a concrete source/target handle
  reports the shared validator's actionable domain message without changing the
  graph. Duplicate-name failures retain their purpose-written wording; other
  invalid-connection failures surface their supplied reason instead of silently
  discarding the gesture.
- **API-input frame rows own both the name and the handle.** Mounting each
  handle inside the row that names it makes the alignment structural: it holds
  for one, two, or any number of frames without separate layout coordinate
  systems to keep in sync or per-frame-count positioning constants.
- **One frame-label derivation, one identity.** One ordered list of eligible
  frame labels (with no minimum count) drives the rendered handles, the body
  rows, downstream input chips, and the generated function parameters, so none
  of them can disagree. A sole frame's edge carries the frame label like any
  other, because a name that exists on screen but not in the persisted edge or
  the code argument is a hidden mapping.
- **The zero-frame body states the absence explicitly** — "No emitted
  frames" beside the retained instance name — rather than rendering an
  empty body: an unconfigured API-input states what is missing.
- **Comparison-view diff, trace, and hover visuals reuse the same
  border/ring element used for selection**, rather than each state owning
  its own overlay shape, so every node type — including pill-shaped
  edge-join markers — gets a visually consistent highlight without special
  casing per shape.
- **Edge-join insertion candidacy is transient UI state, not graph state.**
  The active source endpoint and compatible edge id exist only for the
  connection gesture. The candidate edge is decorated in the derived render
  list, so entering or leaving it cannot affect persistence, dirty tracking,
  selection, or undo history. Candidate detection and release share the same
  pure compatibility check, while release still re-runs that check against
  the latest graph to prevent a stale hover result from authorising a
  rewrite. A conditional live-region status mirrors the visual highlight so
  the affordance is not pointer-only.
- **The editor ends React Flow's box-selection group itself.** React Flow ends
  the group only on its own pane, node, and edge clicks, Delete, and the start
  of the next box. A selection the editor sets through the controlled `nodes`
  prop would otherwise leave the group's rectangle — drawn transparent in
  Haute, but still taking pointer events — over the new selection, swallowing
  its clicks, context menus, and hover. React Flow 12.10 also binds that
  rectangle's drag only when the group first mounts, so a rectangle that
  remounts around a node not yet measured (every just-created node) cannot
  drag either. The rule is keyed on the selection rather than on each creation
  path, so a future path that selects nodes needs no extra call.
- **Missing graph context throws instead of defaulting to an empty graph**, so
  a misconfigured mount surfaces immediately through
  the enclosing `ErrorBoundary` instead of silently rendering editors against
  no data (which would hide broken references and stale column sets).
- **Cache cleanup on delete is deferred by one task turn.** Synchronous
  cleanup can run before React commits the node-removal render and expose a
  torn node/cache view to another subscriber; deferral lets the graph commit
  first.
- **A preview snapshots row limit and active source once at
  fetch time**, then closes over those values for every request it makes —
  reading the live settings refs again partway through would let a user
  flipping the active data source mid-flight split one logical preview
  across two sources. A refresh's upstream fan-out is bounded by a fixed
  request limit so a wide fan-in cannot saturate the backend.
- **A preview never runs nodes downstream of its target.** Refreshing a
  descendant's columns means materialising its frame, and nothing reads
  those columns until that node is previewed in its own right: every editor
  reads its own node's columns or an upstream source's. Doing it eagerly
  computed the same data twice — the second time being the one anyone read
  — and captured datasets into the shared node-data cache for nodes the
  user was often about to change.
- **Save concurrency uses request ordering, not a boolean in-flight gate.**
  The user can start a second save (or keep editing) while the first is
  still in flight; only marking a save's *own* captured snapshot as saved,
  and only if no newer save has already landed, prevents a slow older
  response from stamping a stale `lastSavedSnapshot` over a newer one.
- **WebSocket sync blocks an incoming external update while the graph is
  dirty**, rather than silently overwriting local edits or silently
  discarding the server's update — either alternative loses work invisibly.
  A banner asks the user to reload or discard explicitly.
- **A failed WebSocket graph apply rolls back to the pre-update snapshot**
  instead of leaving the graph half-replaced (e.g. new nodes applied but the
  preamble update thrown partway through) — the rollback attempt itself is
  best-effort (wrapped so a rollback failure doesn't mask the original
  error), but the common case restores a consistent prior state.
- **Version comparison strips codegen-derived contract metadata before
  comparing node content.** The I/O contract shifts whenever an *unrelated*
  node is added elsewhere in the graph; without stripping it, every node
  would read as "changed" whenever any other node's shape changed,
  defeating the point of the diff.
- **Column-schema fingerprints encode field boundaries unambiguously**, so a
  name or dtype containing a separator cannot collide with another schema.
- **Column stashes are tagged with the source they were captured under,
  not just left to go stale silently.** Without source identity, switching
  from source A to B could leave editors reading A's columns as current.
  Tagging the stash with its capture source and invalidating on mismatch
  closes the same class of "cached result silently outlives the source it
  was computed for" bug that motivated widening `useNodeResultsStore`'s
  solve/train staleness key (see
  [frontend-shared](../frontend-shared/high-level.md)) — stripping the
  stash and re-triggering the existing lazy gap-fill was preferred over
  keeping a per-node/per-source cache, since editors already tolerate
  "columns not loaded yet" as a normal transient state.

## Interactions

- [frontend-node-editors](../frontend-node-editors/high-level.md) — the node
  inspector panel and its per-type editors consume the graph exclusively
  through `useGraph()`/`GraphProvider`, never via props, and call back into
  `App.tsx`'s `onUpdateNode` to commit config changes. They also consume
  this component's frame display resolution (`frontend/src/utils/apiInputPorts.ts`) to
  label downstream inputs and output frames by the dataframe an edge
  delivers.
- [server-api](../server-api/high-level.md) — the backend counterpart to
  `usePipelineAPI` (`/api/pipeline/*` load/save/preview) and
  `useWebSocketSync` (`/ws/sync`). `usePipelineAPI` installs a successful
  whole-document response through the atomic snapshot-load action and calls
  `markSaved()` only after successful saves; `useWebSocketSync` installs an
  accepted external document through the same atomic clean-snapshot boundary.
- [frontend-shared](../frontend-shared/high-level.md) owns typed HTTP/WebSocket
  transport; this component owns canvas orchestration such as debounce, cache,
  cascade, retry gating, and reconnect/backoff.
- [tracing](../tracing/high-level.md) supplies active/dimmed/hover/value/motion
  state that nodes render; the canvas does not compute trace lineage.
- [submodels](../submodels/high-level.md) owns backend occurrence construction
  and public-port derivation; this component consumes its endpoints and owns the
  browser's drill-in/out stack and port-marker presentation.
- [git-integration](../git-integration/high-level.md) — version-control
  operations (branch switch, archive, delete) are recorded as
  `VcHistoryEntry` items on the same undo/redo stacks as graph snapshots via
  `pushVcEntry`, so canvas undo/redo and VC undo/redo share one linear
  history.
- [frontend-assistant-ui](../frontend-assistant-ui/high-level.md) — depends on
  this component in two read-only ways: assistant backend mutations arrive as
  ordinary `pipeline_document_update` frames through `useWebSocketSync` (same
  apply, rollback, and dirty-gating behaviour as any external edit), except that a
  frame carrying an assistant `origin` rings the nodes it names that the new graph
  has and centres them, never zooming in, instead of fitting the whole graph; the
  ring clears on a pane click or the next update without an origin. The assistant
  panel reads the derived dirty state to gate sending while local edits are unsaved,
  and the document revision to enable Undo. While an assistant turn runs, the canvas
  takes its read-only editing fence (selection, pan, zoom, previews and traces stay
  usable) and shows the assistant's working pill over the canvas.
- `frontend-shared` — the shared node-data types (`frontend/src/types/node.ts`)
  that this component and the node editors both depend on. The node-type metadata table
  (`frontend/src/utils/nodeTypes.ts`), the edge-join role/api-input-port handle-id conventions
  (`frontend/src/utils/edgeJoinRoles.ts`, `frontend/src/utils/apiInputPorts.ts`), and the default-target-handle sentinel
  (`frontend/src/utils/flowHandles.ts`) are owned by *this* component (above), not
  `frontend-shared` — both `frontend-node-editors` and other components
  import them from here.

## Failure model

- A connection's id is a pure, injective function of its four-field identity
  (source, target, source handle, target handle): `e`, then each present field
  with `~` escaped as `~0` and `-` as `~1`, joined by `-`, an absent trailing
  handle left off and an absent source handle before a target handle left
  empty. The server (`haute._graph_utils._edge_id`) and the browser
  (`edgeId` in `frontend/src/utils/edgeIds.ts`) mint it identically,
  held to one shared fixture (`tests/fixtures/ui_contracts/edge_ids.json`), so
  distinct connections never share an id whatever their node names
  (`base` → `rates_apply` and `base_rates` → `apply`), and an id survives
  parse, save, reload and a ready document's recovery snapshot unchanged. Every
  edit that gives an existing connection another endpoint or handle mints its id
  again from the result (`withEdgeIdentity`): paste (new endpoints, original
  handles), a frame rename rebinding its connections, a retargeted submodel
  input and swapped Edge Join inputs. So a two-frame Quote Input's parallel
  connections stay two after a paste, deleting one leaves the other, and one
  undo restores exactly the deleted one; and a renamed frame's connection cannot
  share its id with a later connection to a new frame under the old label. A degraded document's recovery
  connections keep their own `edge:` ids, which also count each duplicate
  declaration.
- `NodePanel` separates the recovery diagnostic boundary from healthy editor input-identity
  derivation: inspecting an `unavailable` node, or a `blocked` node that is not actively
  scoped-editing with resolvable upstream input identities, renders `RecoveryNodePanel`
  before mounting `NodePanelContent`, while `ready` nodes and mounted `scoped_editable`
  editors enforce strict `edgeInputName` validation.
- `useGraph()` called outside a `<GraphProvider>` throws a plain `Error`
  naming `GraphProvider` in its message. `App.tsx` wraps the node panel in
  an `ErrorBoundary` (`name="NodePanel"`), so this surfaces as a caught
  render error, not a silent empty-graph render.
- API-input handle-id resolution never fabricates an id for a blank,
  duplicate, or non-identifier table label — such a table renders no handle,
  so no edge can be created against a non-existent id. The visible frame
  list obeys the same rule — an invalid label gets no row and no fabricated
  display name — so the body can never advertise a frame that does not
  exist. When a config edit orphans an *existing* edge (a table's `emit`
  flag is turned off, a table is deleted, or the last eligible frame
  disappears and a labelled edge no longer resolves),
  `App.tsx`'s `onUpdateNode` prunes the edge and raises a named `warning`
  toast rather than persisting a broken edge to disk.
- A version-control history entry whose async `undo()`/`redo()` leg rejects
  is restored to its original stack (so the user can retry) rather than
  being silently dropped or left in an ambiguous state; `vcBusy` locks
  further undo/redo motion until the in-flight operation settles.
- The canvas render tree is wrapped in `<ErrorBoundary name="Canvas">` in
  `App.tsx`, isolating a rendering crash there from the palette, toolbar,
  and side panels.
- Edge-join input-swap failures surface as a named error toast rather than
  throwing — this is a
  best-effort canvas convenience action, not a data-integrity operation.
- Edge-join *insertion* failures (self-join, cycle, missing source/target
  node, drop point not over an edge) are surfaced as a named error toast; no
  partial node/edge mutation is applied. Candidate calculation uses those
  same compatibility reasons but does not toast while the pointer merely
  moves: invalid edges remain visually and programmatically unmarked. The
  release path revalidates and toasts an actionable rejection where an edge
  was actually targeted. Every connection-end path clears the active
  candidate before it can return or throw, and pointer exit clears the
  feedback without ending the underlying connection gesture.
- A palette drop parses its drag-carried config defensively: a malformed
  payload, or one that is not a plain JSON object, produces a named error
  toast and creates no node; it never falls back to an empty config.
- The initial pipeline load throws on any drift from the expected backend
  contract; its load boundary turns that into a load-failure toast
  rather than letting a malformed response reach the graph as
  `undefined`-shaped nodes.
- Saving never rejects to the UI — every failure path is caught and surfaced
  as an error toast, and the action reports failure so Commit can stop safely
  before opening its milestone dialog.
- A preview request, or an upstream preview a refresh ran to fill a column
  gap, that fails with an
  aborted/superseded error is treated as expected cancellation (no toast);
  any other failure shows a `warning` toast naming the failing node, and a
  client-side preview *timeout* additionally shows an `error` toast.
- Live sync toasts on WebSocket construction errors, unparsable message JSON,
  and any error raised while applying an
  incoming `pipeline_document_update`, including a document frame that
  fails validation; a failed apply
  attempts to roll nodes, edges, submodels, and preamble
  back to their pre-update snapshot (best-effort — a rollback failure is
  swallowed so it doesn't mask the original error in the toast). A session-expiry
  close code stops reconnect attempts and calls
  `notifyHauteSessionExpired` instead.
- Submodel create, drill-in, and dissolve actions catch their own failures
  and surface a named error toast; graph mutation occurs only after a
  successful response, so a failed call never leaves a partial graph.
- Version comparison catches a failed historical-pipeline fetch and renders a
  dedicated error state (message plus a "Back to editor" button) in place
  of the canvases, rather than crashing the comparison view.
- When live sync reports a degraded document, a clean canvas atomically adopts the recovered snapshot; a
  dirty canvas retains local graph/history but immediately adopts the authoritative read-only capability
  fence. Source-only state shows the current source and diagnostics in place of the canvas; no
  earlier canvas stays visible. A dirty local graph remains in the graph store behind that view,
  and the dirty-graph guard applies when a renderable document arrives. A versioned system load failure replaces
  the editor with the dedicated failure surface and marks any retained canvas unsynchronised; the next
  valid document update clears that failure atomically. A failed or stale repair leaves the current recovery
  canvas unchanged; no migration or upgrade action exists. A repair's answer is applied only while the
  document it was asked under is still the one on show: when live sync or another adoption replaced it while
  the repair ran (a colleague's save received meanwhile), the dialog closes and the canvas keeps the newer
  document, with no Save offered for the repair's.
