/**
 * Zustand store for chrome / layout UI state — panel toggles, modals,
 * sync banner, and node panel width.
 *
 * Toast notifications live in useToastStore.
 * Application settings (MLflow, sources, caches) live in useSettingsStore.
 * Graph-shaped state (nodes, edges, preamble) and the dirty-tracking
 * `lastSavedSnapshot` live in useGraphStore.
 */
import type { RowIdentity } from "../utils/rowKeys"
import { create } from "zustand"
import type { ProjectFilePlace } from "../api/types"
import type { BandingFactor, BandingMode } from "../types/banding"

/** The rules a Banding factor had under each type, set aside when its type was switched. */
export type BandingRuleStash = Partial<Record<BandingMode, BandingFactor["rules"]>>

/**
 * One Banding node's set-aside rules, by each factor's row identity: the identities follow the
 * editor's own writes of the factors, and a factor list replaced from outside (an Undo, a Redo,
 * a sync frame) gives every factor a new one, so a stash never passes to another factor.
 */
export type BandingFactorStash = { identity: RowIdentity; rules: Readonly<Record<number, BandingRuleStash>> }

export type ExplorePane = "code" | "overview" | "pivots" | "charts" | "export"
export type ExplorePreviewPane = "preview" | "overview" | "pivots" | "charts" | "relationships"
export type ModellingPane = "target" | "features" | "params" | "split" | "train" | "export"
export type OptimiserPane = "data" | "factors" | "constraints" | "solve" | "export"
/** Whether clicking a node calculates its preview ("automatic") or only
 *  shows its last result until Refresh is pressed ("manual"). */
export type CalculationMode = "automatic" | "manual"

function setNodeIdEntry<T>(map: Record<string, T>, nodeId: string, value: T): Record<string, T> {
  return { ...map, [nodeId]: value }
}

/** One frame row of a card: the handle `handleId` on `nodeId`, an output row or an input row. */
export interface HoveredFramePort {
  nodeId: string
  direction: "source" | "target"
  handleId: string
}

function sameFramePort(a: HoveredFramePort | null, b: HoveredFramePort | null): boolean {
  if (a === null || b === null) return a === b
  return a.nodeId === b.nodeId && a.direction === b.direction && a.handleId === b.handleId
}

interface UIState {
  // Modals / panels
  paletteOpen: boolean
  setPaletteOpen: (open: boolean) => void
  utilityOpen: boolean
  setUtilityOpen: (open: boolean) => void
  /** The utility panel holds an edit it has not saved; the panel sets it. */
  utilityUnsaved: boolean
  setUtilityUnsaved: (unsaved: boolean) => void
  /**
   * A change that would hide the utility panel while it held an unsaved edit: closing it,
   * or opening another panel in its place. It is held back until the panel saves the edit
   * (`completeUtilityLeave` applies it) or a save is refused (`cancelUtilityLeave`).
   */
  utilityLeave: Partial<UIState> | null
  /** Actions held with `utilityLeave`, run once it completes. */
  utilityLeaveActions: Array<() => void>
  /**
   * Run *action* now, or, while the utility panel is open with an unsaved edit, hold it
   * with `utilityLeave` until the panel saves the edit: an action outside this store that
   * hides the panel (another view) waits as a panel change does.
   */
  afterUtilitySaved: (action: () => void) => void
  completeUtilityLeave: () => void
  cancelUtilityLeave: () => void
  constantsOpen: boolean
  setConstantsOpen: (open: boolean) => void
  assistantOpen: boolean
  /** Opening the panel clears `assistantUnseenOutcome`. */
  setAssistantOpen: (open: boolean) => void
  /*
   * The assistant's eager chrome: the canvas pill, the toolbar button and the fix
   * action read these, never the lazily loaded assistant store, which mirrors its
   * turn lock here when it acquires and releases it.
   */
  /** The running assistant turn and what stops it; null while no turn runs. */
  assistantTurn: { stop: () => void } | null
  startAssistantTurn: (stop: () => void) => void
  /** Release the mirror; an outcome the closed panel has not shown becomes unseen. */
  endAssistantTurn: () => void
  /** A turn ended while the panel was closed. */
  assistantUnseenOutcome: boolean
  /** The node whose preview error the next assistant message carries. */
  assistantPreviewErrorNodeId: string | null
  /** Open the assistant panel to fix *nodeId*'s preview error. */
  askAssistantToFix: (nodeId: string) => void
  clearAssistantPreviewError: () => void
  gitOpen: boolean
  setGitOpen: (open: boolean) => void
  /** The place the Files panel shows, or null while it is closed. */
  filesPlace: ProjectFilePlace | null
  setFilesPlace: (place: ProjectFilePlace | null) => void
  /** Close all five mutually exclusive side panes in one store update. */
  closeSidePanes: () => void
  shortcutsOpen: boolean
  setShortcutsOpen: (open: boolean | ((prev: boolean) => boolean)) => void
  /** MLflow tracking-settings dialog — an overlay like shortcuts, outside
   *  the panel exclusivity group; openable from the toolbar chip and every
   *  MLflow surface. */
  mlflowSettingsOpen: boolean
  setMlflowSettingsOpen: (open: boolean) => void
  submodelDialog: { nodeIds: string[] } | null
  setSubmodelDialog: (dialog: { nodeIds: string[] } | null) => void
  renameDialog: { nodeId: string; currentLabel: string } | null
  setRenameDialog: (dialog: { nodeId: string; currentLabel: string } | null) => void

  // Sync banner
  syncBanner: string | null
  setSyncBanner: (banner: string | null) => void

  // Node panel width (persisted across selection changes)
  nodePanelWidth: number
  setNodePanelWidth: (width: number) => void
  modellingPreviewHeight: number
  setModellingPreviewHeight: (height: number) => void
  optimiserPreviewHeight: number
  setOptimiserPreviewHeight: (height: number) => void

  // Per-node editor panes (remembered across node panel remounts)
  explorePanes: Record<string, ExplorePane>
  setExplorePane: (nodeId: string, pane: ExplorePane) => void
  explorePreviewPanes: Record<string, ExplorePreviewPane>
  setExplorePreviewPane: (nodeId: string, pane: ExplorePreviewPane) => void
  // Configure-subview ids for the Explore Charts/Pivots editors (null = card
  // list). Entering Configure stores the id; Back and card deletion clear it;
  // pane switches on either side preserve it.
  exploreConfiguredChartIds: Record<string, string | null>
  setExploreConfiguredChart: (nodeId: string, chartId: string | null) => void
  exploreConfiguredPivotIds: Record<string, string | null>
  setExploreConfiguredPivot: (nodeId: string, pivotId: string | null) => void
  modellingPanes: Record<string, ModellingPane>
  setModellingPane: (nodeId: string, pane: ModellingPane) => void
  optimiserPanes: Record<string, OptimiserPane>
  setOptimiserPane: (nodeId: string, pane: OptimiserPane) => void
  /** Banding rules a type switch set aside, by node and each factor's row identity, until the pipeline reloads. */
  bandingRuleStash: Record<string, BandingFactorStash>
  setBandingRuleStash: (nodeId: string, stash: BandingFactorStash) => void
  /** Forget every stash: a pipeline document was loaded. */
  clearBandingRuleStash: () => void

  // Hover highlight — when set, connected edges glow and unconnected nodes/edges dim
  hoveredNodeId: string | null
  setHoveredNodeId: (id: string | null) => void
  /** The frame row under the pointer; on the hovered node it narrows the highlight to its edges. */
  hoveredFramePort: HoveredFramePort | null
  setHoveredFramePort: (port: HoveredFramePort | null) => void

  // Trace focus — the node a trace card or derivation row points at: ringed on the
  // canvas while set, and centred on each request (a new object, so asking for the
  // same node again centres it again).
  traceFocusNodeId: string | null
  setTraceFocusNodeId: (id: string | null) => void
  traceCentreRequest: { nodeId: string } | null
  requestTraceCentre: (nodeId: string) => void

  // Change focus — the nodes the latest assistant change or undo touched: ringed
  // on the canvas while set, and centred once per focus (a new object each time).
  changeFocus: { nodeIds: string[] } | null
  setChangeFocus: (nodeIds: string[] | null) => void

  // Preview calculation mode. Session-only: every session starts automatic.
  calculationMode: CalculationMode
  setCalculationMode: (mode: CalculationMode) => void

  // Node search (Ctrl+K)
  nodeSearchOpen: boolean
  setNodeSearchOpen: (open: boolean | ((prev: boolean) => boolean)) => void
}

/**
 * *next* as the store applies it: while the utility panel is open with an unsaved edit, a
 * change that would hide it is held back, merged into `utilityLeave`, for the panel to save
 * the edit first.
 */
function leavingUtility(state: UIState, next: Partial<UIState>): Partial<UIState> {
  if (state.utilityOpen && state.utilityUnsaved && next.utilityOpen === false) {
    return { utilityLeave: { ...state.utilityLeave, ...next } }
  }
  return next
}

const useUIStore = create<UIState>()((set, get) => ({
  // Modals / panels
  paletteOpen: true,
  setPaletteOpen: (open) => set({ paletteOpen: open }),
  utilityOpen: false,
  setUtilityOpen: (open) => set((s) => leavingUtility(s, { utilityOpen: open, constantsOpen: false, assistantOpen: false, gitOpen: false, filesPlace: null })),
  utilityUnsaved: false,
  setUtilityUnsaved: (unsaved) => set({ utilityUnsaved: unsaved }),
  utilityLeave: null,
  utilityLeaveActions: [],
  afterUtilitySaved: (action) => {
    const s = get()
    if (!(s.utilityOpen && s.utilityUnsaved)) {
      action()
      return
    }
    set({ utilityLeave: s.utilityLeave ?? {}, utilityLeaveActions: [...s.utilityLeaveActions, action] })
  },
  completeUtilityLeave: () => {
    const { utilityLeave, utilityLeaveActions } = get()
    if (utilityLeave === null) return
    set({ ...utilityLeave, utilityLeave: null, utilityLeaveActions: [], utilityUnsaved: false })
    for (const action of utilityLeaveActions) action()
  },
  cancelUtilityLeave: () => set({ utilityLeave: null, utilityLeaveActions: [] }),
  constantsOpen: false,
  setConstantsOpen: (open) => set((s) => leavingUtility(s, { constantsOpen: open, utilityOpen: false, assistantOpen: false, gitOpen: false, filesPlace: null })),
  assistantOpen: false,
  setAssistantOpen: (open) => set((s) => leavingUtility(s, {
    assistantOpen: open,
    utilityOpen: false,
    constantsOpen: false,
    gitOpen: false,
    filesPlace: null,
    ...(open ? { assistantUnseenOutcome: false } : {}),
  })),
  assistantTurn: null,
  startAssistantTurn: (stop) => set({ assistantTurn: { stop } }),
  endAssistantTurn: () => set((s) => ({
    assistantTurn: null,
    assistantUnseenOutcome: s.assistantUnseenOutcome || !s.assistantOpen,
  })),
  assistantUnseenOutcome: false,
  assistantPreviewErrorNodeId: null,
  askAssistantToFix: (nodeId) => set((s) => leavingUtility(s, {
    assistantPreviewErrorNodeId: nodeId,
    assistantOpen: true,
    utilityOpen: false,
    constantsOpen: false,
    gitOpen: false,
    filesPlace: null,
    assistantUnseenOutcome: false,
  })),
  clearAssistantPreviewError: () => set({ assistantPreviewErrorNodeId: null }),
  gitOpen: false,
  setGitOpen: (open) => set((s) => leavingUtility(s, { gitOpen: open, utilityOpen: false, constantsOpen: false, assistantOpen: false, filesPlace: null })),
  filesPlace: null,
  setFilesPlace: (place) => set((s) => leavingUtility(s, { filesPlace: place, utilityOpen: false, constantsOpen: false, assistantOpen: false, gitOpen: false })),
  closeSidePanes: () => set((s) => leavingUtility(s, { utilityOpen: false, constantsOpen: false, assistantOpen: false, gitOpen: false, filesPlace: null })),
  mlflowSettingsOpen: false,
  setMlflowSettingsOpen: (open) => set({ mlflowSettingsOpen: open }),
  shortcutsOpen: false,
  setShortcutsOpen: (open) => {
    if (typeof open === "function") {
      set((s) => ({ shortcutsOpen: open(s.shortcutsOpen) }))
    } else {
      set({ shortcutsOpen: open })
    }
  },
  submodelDialog: null,
  setSubmodelDialog: (dialog) => set({ submodelDialog: dialog }),
  renameDialog: null,
  setRenameDialog: (dialog) => set({ renameDialog: dialog }),

  // Sync banner
  syncBanner: null,
  setSyncBanner: (banner) => set({ syncBanner: banner }),

  // Node panel width (0 = use dynamic default: 50% of available space)
  nodePanelWidth: 0,
  setNodePanelWidth: (width) => set({ nodePanelWidth: width }),
  modellingPreviewHeight: 420,
  setModellingPreviewHeight: (height) => set({ modellingPreviewHeight: height }),
  optimiserPreviewHeight: 420,
  setOptimiserPreviewHeight: (height) => set({ optimiserPreviewHeight: height }),

  // Per-node UI selections (remembered across node panel remounts)
  explorePanes: {},
  setExplorePane: (nodeId, pane) => set((state) => ({
    explorePanes: setNodeIdEntry(state.explorePanes, nodeId, pane),
  })),
  explorePreviewPanes: {},
  setExplorePreviewPane: (nodeId, pane) => set((state) => ({
    explorePreviewPanes: setNodeIdEntry(state.explorePreviewPanes, nodeId, pane),
  })),
  exploreConfiguredChartIds: {},
  setExploreConfiguredChart: (nodeId, chartId) => set((state) => ({
    exploreConfiguredChartIds: setNodeIdEntry(
      state.exploreConfiguredChartIds,
      nodeId,
      chartId,
    ),
  })),
  exploreConfiguredPivotIds: {},
  setExploreConfiguredPivot: (nodeId, pivotId) => set((state) => ({
    exploreConfiguredPivotIds: setNodeIdEntry(
      state.exploreConfiguredPivotIds,
      nodeId,
      pivotId,
    ),
  })),
  modellingPanes: {},
  setModellingPane: (nodeId, pane) => set((state) => ({
    modellingPanes: setNodeIdEntry(state.modellingPanes, nodeId, pane),
  })),
  optimiserPanes: {},
  setOptimiserPane: (nodeId, pane) => set((state) => ({
    optimiserPanes: setNodeIdEntry(state.optimiserPanes, nodeId, pane),
  })),
  bandingRuleStash: {},
  setBandingRuleStash: (nodeId, stash) => set((state) => ({
    bandingRuleStash: setNodeIdEntry(state.bandingRuleStash, nodeId, stash),
  })),
  clearBandingRuleStash: () => set({ bandingRuleStash: {} }),

  // Hover highlight
  hoveredNodeId: null,
  setHoveredNodeId: (id) => set({ hoveredNodeId: id }),
  hoveredFramePort: null,
  setHoveredFramePort: (port) => set((state) => (
    sameFramePort(state.hoveredFramePort, port) ? state : { hoveredFramePort: port }
  )),

  // Trace focus
  traceFocusNodeId: null,
  setTraceFocusNodeId: (id) => set({ traceFocusNodeId: id }),
  traceCentreRequest: null,
  requestTraceCentre: (nodeId) => set({ traceCentreRequest: { nodeId } }),

  // Change focus
  changeFocus: null,
  setChangeFocus: (nodeIds) => set({ changeFocus: nodeIds === null ? null : { nodeIds } }),

  calculationMode: "automatic",
  setCalculationMode: (mode) => set({ calculationMode: mode }),

  // Node search
  nodeSearchOpen: false,
  setNodeSearchOpen: (open) => {
    if (typeof open === "function") {
      set((s) => ({ nodeSearchOpen: open(s.nodeSearchOpen) }))
    } else {
      set({ nodeSearchOpen: open })
    }
  },
}))

export default useUIStore
