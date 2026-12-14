import { lazy, memo, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react"
import type { ComponentProps, ReactNode } from "react"
import {
  ReactFlow,
  ReactFlowProvider,
  Background,
  useReactFlow,
  SelectionMode,
  ConnectionMode,
  type Node,
  type Edge,
  type Connection,
  type EdgeChange,
  type NodeChange,
  BackgroundVariant,
} from "@xyflow/react"
import "@xyflow/react/dist/style.css"

import { restoreVersion } from "./api/client"
import { apiErrorMessage } from "./api/errors"
import { nodeTypes } from "./utils/nodeTypeRegistry"
import NodePalette from "./panels/NodePalette"
import NodePanel from "./panels/NodePanel"
import type { OnUpdateConfigResult, SimpleEdge, SimpleNode } from "./panels/editors/_shared"
import { GraphProvider } from "./panels/GraphContext"
import DataPreview, { type PreviewData } from "./panels/DataPreview"
import ExplorePreview from "./panels/ExplorePreview"

import { TraceStatePanel } from "./panels/TraceStatePanel"
import type { GitWorkingBranchResponse, ProjectFilePlace } from "./api/types"
import type { TraceResult } from "./types/trace"
import QuestionDialog from "./components/QuestionDialog"
import ToastContainer from "./components/Toast"
import { ErrorBoundary } from "./components/ErrorBoundary"
import ContextMenu from "./components/ContextMenu"
import { reportBrokenPairs } from "./utils/brokenPairs"
import { isEmptyCanvasAtPoint } from "./utils/canvasHitTest"
import KeyboardShortcuts from "./components/KeyboardShortcuts"
import BreadcrumbBar from "./components/BreadcrumbBar"
import Toolbar from "./components/Toolbar"
import SubmodelDialog from "./components/SubmodelDialog"
import RenameDialog from "./components/RenameDialog"
import BackgroundJobPolling from "./components/BackgroundJobPolling"
import PipelineLoadFailureView from "./components/PipelineLoadFailureView"
import PipelineRecoveryBanner from "./components/PipelineRecoveryBanner"
import NameViolationsBanner from "./components/NameViolationsBanner"
import { useNameViolationRevalidation } from "./hooks/useNameViolationRevalidation"
import { documentGraphPayload } from "./utils/buildGraph"
import { documentRequestScope, preparePipelineRequest, resultKey } from "./utils/requestGateway"
import { useResultKey } from "./panels/useGraph"
import { namingContextGraph as buildNamingContextGraph } from "./utils/namingContext"
import type { PipelineNameViolation } from "./types/pipelineDocument"
import type { PipelineRepairTarget } from "./components/PipelineRepairDialog"
import SourceRecoveryView from "./components/SourceRecoveryView"
import type { ComparisonInspect } from "./components/ComparisonView"
import EdgeJoinInsertionFeedback from "./components/EdgeJoinInsertionFeedback"
import { withEdgeJoinInsertionCandidate } from "./utils/edgeJoinInsertionFeedback"

import useGraphCanvasState from "./hooks/useGraphCanvasState"
import useWebSocketSync from "./hooks/useWebSocketSync"
import { reloadPipelineFile } from "./hooks/useProjectDirty"
import usePipelineAPI from "./hooks/usePipelineAPI"
import useTracing, { type TraceRequestState } from "./hooks/useTracing"
import useSubmodelNavigation, { type SubmodelCreateResult } from "./hooks/useSubmodelNavigation"
import useSubmodelBoundaryEditing from "./hooks/useSubmodelBoundaryEditing"
import useKeyboardShortcuts from "./hooks/useKeyboardShortcuts"
import { inModalDialog, isFormControl } from "./hooks/keyboardTargets"
import useWindowFileDropGuard from "./hooks/useWindowFileDropGuard"
import { WRAPPED_INSTANCE_TYPES } from "./utils/nodeTypes"
import useNodeHandlers from "./hooks/useNodeHandlers"
import useEdgeHandlers from "./hooks/useEdgeHandlers"
import usePanelGraphContext from "./hooks/usePanelGraphContext"
import type { PanelGraphContextSnapshot } from "./hooks/usePanelGraphContext"
import useGraphCommitController from "./hooks/useGraphCommitController"
import useSettingsStore from "./stores/useSettingsStore"
import useUIStore from "./stores/useUIStore"
import useGraphStore, { canvasGraph } from "./stores/useGraphStore"
import useGitStore, { shownBranch } from "./stores/useGitStore"
import { captureUncaptured } from "./stores/saveCapture"
import useToastStore from "./stores/useToastStore"
import useWorkbenchStore from "./stores/useWorkbenchStore"
import ViewSwitcher from "./workbench/ViewSwitcher"
import useWorkbenchConnections from "./hooks/useWorkbenchConnections"
import useNodeResultsStore from "./stores/useNodeResultsStore"
import { refreshNodeDataCache } from "./hooks/useNodeDataCache"
import { stopNodeWork, useNodeWorkRunning } from "./stores/useNodeWorkStore"
import { PreviewRunContext, type PreviewRun } from "./panels/previewRunContext"
import InputImportButton from "./components/InputImportButton"
import AskAssistantButton from "./components/AskAssistantButton"
import useDocumentStatusStore, { documentPart, documentReadOnlyReason } from "./stores/useDocumentStatusStore"
import { HAUTE_SESSION_EXPIRED_EVENT } from "./api/client"

import {
  NODE_TYPES,
  singletonTypesInDocument,
  singletonTypesInSubmodelDefinition,
} from "./utils/nodeTypes"
import { previewForActiveNode } from "./utils/activePreview"
import { swapEdgeJoinInputs, type EdgeJoinSwapInputsFailureReason } from "./utils/edgeJoinGraph"
import { validatePipelineConnection, type ConnectionValidationResult } from "./utils/connectionValidation"
import { shouldUseLiteGraphEffects } from "./utils/graphPerformance"
import type { DrilledOccurrenceIdentity } from "./utils/submodelRuntimeTarget"
import { effectiveNodeType, isSubmodelInstanceConfig, nodeData } from "./types/node"
import type { HauteNodeData } from "./types/node"
import { expectPlainObject } from "./types/guards"
import { useScopedNodeSave } from "./hooks/useScopedNodeSave"
import { useActiveNodeReveal } from "./hooks/useActiveNodeReveal"
import BoxSelectionReset from "./components/BoxSelectionReset"
import InitialViewFit from "./components/InitialViewFit"
import TraceViewFit from "./components/TraceViewFit"
import ChangeFocusFit from "./components/ChangeFocusFit"
import AssistantWorkingPill from "./components/AssistantWorkingPill"
import { requestSubmodelCreation } from "./utils/submodelCreation"
import { resolveEditorGraphIdentities } from "./utils/editorIdentities"
import { serial } from "./utils/serial"
import { answer, ask, newest, watch, type Asked, type Part, type Settled } from "./utils/answers"
import { useRequestKind } from "./hooks/useRequestKind"
import { PaletteRevealStrip } from "./haute-ui"

// ---------------------------------------------------------------------------
// Lazy-loaded version-control surfaces — code-split out of the initial bundle.
// All are user-triggered on-demand (modals, git panel, compare view), so each
// render site wraps the lazy element in a LOCAL <Suspense fallback={null}>.
// ---------------------------------------------------------------------------

const DivergenceModal = lazy(() => import("./components/DivergenceModal"))
const MilestoneCommitModal = lazy(() => import("./components/MilestoneCommitModal"))
const RestoreConfirmModal = lazy(() => import("./components/RestoreConfirmModal"))
const WorkingBranchModal = lazy(() => import("./components/WorkingBranchModal"))
const StorageBindModal = lazy(() => import("./components/StorageBindModal"))
const UpstreamSyncModal = lazy(() => import("./components/UpstreamSyncModal"))
const IdentityPromptModal = lazy(() => import("./components/IdentityPromptModal"))
const PipelineRepairDialog = lazy(() => import("./components/PipelineRepairDialog"))
// Loaded only once a git action has changed requirements.lock.txt.
const LockNoticeBanner = lazy(() => import("./components/LockNoticeBanner"))
const CiLockOfferBanner = lazy(() => import("./components/CiLockOfferBanner"))
const ConnectionDropMenu = lazy(() => import("./components/ConnectionDropMenu"))
const GitPanel = lazy(() => import("./panels/GitPanel"))
const FilesPanel = lazy(() => import("./panels/FilesPanel"))
const UtilityPanel = lazy(() => import("./panels/UtilityPanel"))
const GlobalConstantsPanel = lazy(() => import("./panels/GlobalConstantsPanel"))
const AssistantPanel = lazy(() => import("./panels/assistant/AssistantPanel"))
const ComparisonView = lazy(() => import("./components/ComparisonView"))
const ComparisonInspector = lazy(() => import("./components/ComparisonInspector"))
const NodeSearch = lazy(() => import("./components/NodeSearch"))
// The workbench's view and its toolbar (specs/workbench), loaded when it is first shown.
const WorkbenchView = lazy(() => import("./workbench/WorkbenchView"))
const WorkbenchToolbar = lazy(() => import("./workbench/WorkbenchToolbar"))
const ModellingPreview = lazy(() => import("./panels/ModellingPreview").then(
  ({ ModellingPreview }) => ({ default: ModellingPreview }),
))
// Shown only after a server restart dropped a remembered result.
// Optimiser results are produced only after a user-triggered solve, so keep
// the comparatively heavy charts out of the initial application bundle.
const OptimiserPreview = lazy(() => import("./panels/OptimiserPreview"))
// An optimiser node's scenario preview shares those panes; it loads on first display.
const OptimiserDataPreview = lazy(() => import("./panels/OptimiserDataPreview"))
// The trace panel shows only after a cell click; its chunk is fetched when the
// trace request starts, so it is usually ready by the time the result arrives.
const loadTracePanel = () => import("./panels/TracePanel")
const TracePanel = lazy(loadTracePanel)

// ---------------------------------------------------------------------------
// Module-level constants (no dynamic values — avoids re-creating each render)
// ---------------------------------------------------------------------------

const defaultEdgeOptions = {
  type: "default" as const,
  animated: false,
  style: { stroke: 'rgba(255,255,255,.25)', strokeWidth: 1.5 },
}

const connectionLineStyle = { stroke: 'var(--accent)', strokeWidth: 2, strokeDasharray: '6 3' }

// Zoom at which node search centres the chosen node.
const NODE_SEARCH_FOCUS_ZOOM = 0.8

const proOptions = { hideAttribution: true }

// One-shot sessionStorage flag set just before the post-restore reload, read once
// on the next startup so the reloaded page can say what was restored.
const JUST_RESTORED_KEY = "haute:justRestored"

// A project save whose fetch of the workbench's tables failed saves no pipeline.
const WORKBENCH_TABLES_UNREAD = "The pipeline was not saved: the workbench's tables could not be read."

// Save and Commit while an operation that stopped part-way is recorded (the toolbar's
// Unfinished): the server's line names the operation and its files.
const interruptedRefusal = (detail: string | undefined, doing: "saving" | "committing") =>
  `${detail ?? "A git action stopped part-way."} Choose Retry in the toolbar before ${doing}.`

const edgeJoinSwapFailureMessages: Record<EdgeJoinSwapInputsFailureReason, string> = {
  "edge-join-node-not-found": "Edge join swap rejected: selected edge join is no longer available",
  "target-node-not-edge-join": "Edge join swap rejected: selected node is not an edge join",
  "base-input-not-found": "Edge join swap rejected: dominant input is not connected",
  "join-input-not-found": "Edge join swap rejected: joining input is not connected",
  "base-input-ambiguous": "Edge join swap rejected: dominant input has more than one connection",
  "join-input-ambiguous": "Edge join swap rejected: joining input has more than one connection",
}

type NodeResultsState = ReturnType<typeof useNodeResultsStore.getState>
type NodeContextMenuState = {
  x: number
  y: number
  nodeId: string
  nodeLabel: string
  isSubmodel?: boolean
  isSubmodelCopy?: boolean
  isSingleton?: boolean
}

type ActiveNodePreviewProps = {
  documentCanExecute: boolean
  activeNodeId: string | null
  activeNode: SimpleNode | null
  panelNodes: SimpleNode[]
  panelEdges: SimpleEdge[]
  submodels: Record<string, unknown>
  preamble: string
  previewData: PreviewData | null
  getModellingPreview: NodeResultsState["getModellingPreview"]
  getOptimiserPreview: NodeResultsState["getOptimiserPreview"]
  onCellClick: (rowIndex: number, column: string, rowValues?: Record<string, unknown>) => void
  tracedCell: { rowIndex: number; column: string } | null
  previewNodeFrame: (nodeId: string, portLabel: string) => unknown
  onRefresh: () => void
  /** After an Import of *nodeId* completes: re-preview it if it is still open. */
  onImported: (nodeId: string) => void
  /** Whether the active node's work is running, and what stops it. */
  run: PreviewRun
  /** Hand a node's run error to the assistant; absent where it cannot author. */
  onAskAssistantToFix?: (nodeId: string) => void
}

const ActiveNodePreview = memo(function ActiveNodePreview({
  documentCanExecute,
  activeNodeId,
  activeNode,
  panelNodes,
  panelEdges,
  submodels,
  preamble,
  previewData,
  getModellingPreview,
  getOptimiserPreview,
  onCellClick,
  tracedCell,
  previewNodeFrame,
  onRefresh,
  onImported,
  run,
  onAskAssistantToFix,
}: ActiveNodePreviewProps) {
  return (
    <PreviewRunContext.Provider value={run}>
      <ActiveNodePreviewBody
        onAskAssistantToFix={onAskAssistantToFix}
        documentCanExecute={documentCanExecute}
        activeNodeId={activeNodeId}
        activeNode={activeNode}
        panelNodes={panelNodes}
        panelEdges={panelEdges}
        submodels={submodels}
        preamble={preamble}
        previewData={previewData}
        getModellingPreview={getModellingPreview}
        getOptimiserPreview={getOptimiserPreview}
        onCellClick={onCellClick}
        tracedCell={tracedCell}
        previewNodeFrame={previewNodeFrame}
        onRefresh={onRefresh}
        onImported={onImported}
      />
    </PreviewRunContext.Provider>
  )
})

function ActiveNodePreviewBody({
  documentCanExecute,
  activeNodeId,
  activeNode,
  panelNodes,
  panelEdges,
  submodels,
  preamble,
  previewData,
  getModellingPreview,
  getOptimiserPreview,
  onCellClick,
  tracedCell,
  previewNodeFrame,
  onRefresh,
  onImported,
  onAskAssistantToFix,
}: Omit<ActiveNodePreviewProps, "run">) {
  // The active node's results are kept under its result key: inside a submodel, its
  // occurrence's, so an owner and its copies each show their own.
  const activeResultKey = useResultKey(activeNodeId)
  // The preview reads the active node's training and solve results through the store's
  // getters, which are stable props; subscribing to what they read re-renders this memoized
  // pane the moment a result lands.
  useNodeResultsStore((s) => (activeResultKey === null ? null : s.trainResults[activeResultKey] ?? null))
  useNodeResultsStore((s) => (activeResultKey === null ? null : s.trainJobs[activeResultKey] ?? null))
  useNodeResultsStore((s) => (activeResultKey === null ? null : s.solveResults[activeResultKey] ?? null))
  const activeNodeType = activeNode ? effectiveNodeType(activeNode) : undefined
  const canRefresh = Boolean(
    activeNode
    && activeNodeType !== NODE_TYPES.SUBMODEL_PORT
    && nodeData(activeNode)._loadAvailability !== "unavailable"
    && nodeData(activeNode)._loadAvailability !== "blocked",
  )
  const refreshAction = canRefresh ? onRefresh : undefined
  // The assistant reproduces an error a top-level executable node raised, never a failed
  // request's: a preview that got no answer raised nothing.
  const canAskAssistant = Boolean(
    onAskAssistantToFix
    && activeNodeId !== null
    && previewData?.status === "error"
    && previewData.errorRaisedByNode === true
    && activeNodeType !== NODE_TYPES.SUBMODEL
    && activeNodeType !== NODE_TYPES.SUBMODEL_PORT,
  )
  const handleAskAssistant = useCallback(() => {
    if (onAskAssistantToFix && activeNodeId !== null) {
      onAskAssistantToFix(activeNodeId)
    }
  }, [activeNodeId, onAskAssistantToFix])
  const handleSelectFrame = useCallback(
    (portLabel: string) => {
      if (activeNodeId !== null) previewNodeFrame(activeNodeId, portLabel)
    },
    [activeNodeId, previewNodeFrame],
  )
  const inputAction = useMemo(
    () =>
      documentCanExecute && canRefresh && activeNode ? (
        <InputImportButton node={activeNode} onImported={onImported} />
      ) : undefined,
    [activeNode, canRefresh, documentCanExecute, onImported],
  )
  const errorAction = useMemo(
    () => (canAskAssistant ? <AskAssistantButton onClick={handleAskAssistant} /> : undefined),
    [canAskAssistant, handleAskAssistant],
  )
  if (
    documentCanExecute
    && activeNode
    && nodeData(activeNode).nodeType === NODE_TYPES.EXPLORE
  ) {
    return (
      <ExplorePreview
        node={activeNode}
        allNodes={panelNodes}
        edges={panelEdges}
        submodels={submodels}
        preamble={preamble}
        previewData={previewData}
        onRefresh={refreshAction}
        onCellClick={onCellClick}
        tracedCell={tracedCell}
        errorAction={errorAction}
      />
    )
  }

  const modellingPreview = activeResultKey ? getModellingPreview(activeResultKey) : null
  if (documentCanExecute && modellingPreview) {
    return (
      <Suspense fallback={null}>
        <ModellingPreview data={modellingPreview} nodeId={activeNodeId!} onRefresh={refreshAction} />
      </Suspense>
    )
  }
  const optimiserPreview = activeResultKey ? getOptimiserPreview(activeResultKey) : null
  if (documentCanExecute && optimiserPreview) {
    return (
      <Suspense fallback={null}>
        <OptimiserPreview
          data={optimiserPreview}
          onRefresh={refreshAction}
          nodeId={activeNodeId!}
          allNodes={panelNodes}
          edges={panelEdges}
          submodels={submodels}
          scenarioData={
            previewData?.status === "ok"
            && previewData.nodeId === activeNodeId
            && previewData.preview.length > 0
              ? previewData
              : null
          }
        />
      </Suspense>
    )
  }
  if (
    documentCanExecute
    && activeNode
    && nodeData(activeNode).nodeType === NODE_TYPES.OPTIMISER
    && previewData?.status === "ok"
    && previewData.preview.length > 0
  ) {
    return (
      <Suspense fallback={null}>
        <OptimiserDataPreview
          data={previewData}
          config={nodeData(activeNode).config ?? {}}
          onRefresh={refreshAction}
        />
      </Suspense>
    )
  }
  return (
    <DataPreview
      data={previewData}
      nodeLabel={canRefresh && activeNode ? String(nodeData(activeNode).label) : undefined}
      nodeType={activeNodeType}
      onRefresh={refreshAction}
      onCellClick={documentCanExecute ? onCellClick : undefined}
      tracedCell={tracedCell}
      onSelectFrame={activeNodeId ? handleSelectFrame : undefined}
      inputAction={inputAction}
      errorAction={errorAction}
    />
  )
}

type FlowEditorOverlaysProps = {
  editingReadOnly: boolean
  contextMenu: NodeContextMenuState | null
  setContextMenu: (menu: NodeContextMenuState | null) => void
  onDeleteNode: ComponentProps<typeof ContextMenu>["onDelete"]
  onDuplicateNode: ComponentProps<typeof ContextMenu>["onDuplicate"]
  onRenameNodeMenu: ComponentProps<typeof ContextMenu>["onRename"]
  onCreateInstance: ComponentProps<typeof ContextMenu>["onCreateInstance"]
  onDissolveSubmodel: ComponentProps<typeof ContextMenu>["onDissolveSubmodel"]
  onGitModalConfirmed: () => void
  onRestoreConfirmed: (saveFirst: boolean) => Promise<void>
  onCreateSubmodel: (name: string, nodeIds: string[]) => Promise<SubmodelCreateResult>
  onRenameNode: (nodeId: string, label: string) => Promise<OnUpdateConfigResult>
  pipelineRepairTarget: PipelineRepairTarget | null
  documentSourceFile: string
  documentSourceRevision: string | null
  onClosePipelineRepair: () => void
  onRepairApplied: ComponentProps<typeof PipelineRepairDialog>["onApplied"]
  onNodeSearchSelect: (nodeId: string) => void
}

function FlowEditorOverlays({
  editingReadOnly,
  contextMenu,
  setContextMenu,
  onDeleteNode,
  onDuplicateNode,
  onRenameNodeMenu,
  onCreateInstance,
  onDissolveSubmodel,
  onGitModalConfirmed,
  onRestoreConfirmed,
  onCreateSubmodel,
  onRenameNode,
  pipelineRepairTarget,
  documentSourceFile,
  documentSourceRevision,
  onClosePipelineRepair,
  onRepairApplied,
  onNodeSearchSelect,
}: FlowEditorOverlaysProps) {
  const shortcutsOpen = useUIStore((state) => state.shortcutsOpen)
  const setShortcutsOpen = useUIStore((state) => state.setShortcutsOpen)
  const submodelDialog = useUIStore((state) => state.submodelDialog)
  const setSubmodelDialog = useUIStore((state) => state.setSubmodelDialog)
  const renameDialog = useUIStore((state) => state.renameDialog)
  const setRenameDialog = useUIStore((state) => state.setRenameDialog)
  const nodeSearchOpen = useUIStore((state) => state.nodeSearchOpen)
  const setNodeSearchOpen = useUIStore((state) => state.setNodeSearchOpen)
  const gitModal = useGitStore((state) => state.modal)
  const closeGitModal = useGitStore((state) => state.closeModal)
  const restoreTarget = useGitStore((state) => state.restoreTarget)
  const closeRestore = useGitStore((state) => state.closeRestore)

  return (
    <>
      {contextMenu && !editingReadOnly && (
        <ContextMenu
          {...contextMenu}
          onClose={() => setContextMenu(null)}
          onDelete={onDeleteNode}
          onDuplicate={onDuplicateNode}
          onRename={onRenameNodeMenu}
          onCreateInstance={onCreateInstance}
          onDissolveSubmodel={onDissolveSubmodel}
        />
      )}
      {shortcutsOpen && <KeyboardShortcuts onClose={() => setShortcutsOpen(false)} />}
      {gitModal === "select" && (
        <Suspense fallback={null}>
          <WorkingBranchModal onConfirmed={onGitModalConfirmed} onClose={closeGitModal} />
        </Suspense>
      )}
      {gitModal === "divergence" && (
        <Suspense fallback={null}>
          <DivergenceModal onConfirmed={onGitModalConfirmed} onClose={closeGitModal} />
        </Suspense>
      )}
      {gitModal === "milestone" && (
        <Suspense fallback={null}>
          <MilestoneCommitModal onConfirmed={closeGitModal} onClose={closeGitModal} />
        </Suspense>
      )}
      {gitModal === "storage" && (
        <Suspense fallback={null}>
          <StorageBindModal onClose={closeGitModal} />
        </Suspense>
      )}
      {gitModal === "upstream" && (
        <Suspense fallback={null}>
          <UpstreamSyncModal onClose={closeGitModal} />
        </Suspense>
      )}
      {gitModal === "identity" && (
        <Suspense fallback={null}>
          <IdentityPromptModal onClose={closeGitModal} />
        </Suspense>
      )}
      {restoreTarget && (
        <Suspense fallback={null}>
          <RestoreConfirmModal onConfirm={(saveFirst) => void onRestoreConfirmed(saveFirst)} onClose={closeRestore} />
        </Suspense>
      )}
      {submodelDialog && (
        <SubmodelDialog
          nodeCount={submodelDialog.nodeIds.length}
          onClose={() => setSubmodelDialog(null)}
          onSubmit={(name) => {
            const created = onCreateSubmodel(name, submodelDialog.nodeIds)
            // A refused name keeps the dialog open with it, showing why; a dialog closed or
            // opened again since is not this one to close.
            void answer([watch(useUIStore, (state) => state.submodelDialog)], created, {
              ok: (result) => {
                if (result.ok) setSubmodelDialog(null)
              },
              failed: () => undefined, // the dialog says why
            })
            return created
          }}
        />
      )}
      {renameDialog && (
        <RenameDialog
          defaultValue={renameDialog.currentLabel}
          onCancel={() => setRenameDialog(null)}
          onConfirm={(newName) => {
            const renamed = onRenameNode(renameDialog.nodeId, newName)
            void answer([watch(useUIStore, (state) => state.renameDialog)], renamed, {
              ok: (result) => {
                if (result.ok) setRenameDialog(null)
              },
              failed: () => undefined, // the dialog says why
            })
            return renamed
          }}
        />
      )}
      {pipelineRepairTarget && (
        <Suspense fallback={null}>
          <PipelineRepairDialog
            key={`${documentSourceRevision ?? ""}:${pipelineRepairTarget.sourceFile}:${pipelineRepairTarget.recoveryId}`}
            target={pipelineRepairTarget}
            sourceFile={documentSourceFile}
            sourceRevision={documentSourceRevision ?? ""}
            onClose={onClosePipelineRepair}
            onApplied={onRepairApplied}
          />
        </Suspense>
      )}
      {nodeSearchOpen && (
        <Suspense fallback={null}>
          <NodeSearch
            onClose={() => setNodeSearchOpen(false)}
            onSelectNode={onNodeSearchSelect}
          />
        </Suspense>
      )}
    </>
  )
}

type NodePropertiesPanelProps = {
  gitOpen: boolean
  /** The Files panel's place, or null while it is closed. */
  filesPlace: ProjectFilePlace | null
  utilityOpen: boolean
  constantsOpen: boolean
  assistantOpen: boolean
  onCloseGit: () => void
  onCloseFiles: () => void
  onCloseUtility: () => void
  onCloseConstants: () => void
  onSave: () => Promise<boolean>
  preamble: string
  onImportAdded: (importLine: string) => void
  onPreambleChange: (value: string) => void
  isInsideSubmodel: boolean
  documentReadOnly: boolean
  traceResult: TraceResult | null
  traceState: TraceRequestState
  clearTrace: () => void
  cancelTrace: ComponentProps<typeof TraceStatePanel>["onCancel"]
  retryTrace: ComponentProps<typeof TraceStatePanel>["onRetry"]
  panelGraph: PanelGraphContextSnapshot
  submodels: Record<string, unknown>
  panelNode: SimpleNode | null
  onUpdateNode: NonNullable<ComponentProps<typeof NodePanel>["onUpdateNode"]>
  onRenameNode: NonNullable<ComponentProps<typeof NodePanel>["onRenameNode"]>
  onDeleteEdge?: ComponentProps<typeof NodePanel>["onDeleteEdge"]
  onDeleteSubmodelInputPort?: ComponentProps<typeof NodePanel>["onDeleteSubmodelInputPort"]
  onSwapEdgeJoinInputs?: ComponentProps<typeof NodePanel>["onSwapEdgeJoinInputs"]
  editingReadOnly: boolean
  documentEditingReadOnly: boolean
  scopedSave?: ComponentProps<typeof NodePanel>["scopedSave"]
  onRefreshPreview: () => void
  selectedNode: Node | null
  activePanelNodeId: string | null
  previewData: PreviewData | null
  previewBusy: boolean
  onClosePanel: () => void
  onRemoveUnavailableNode: NonNullable<ComponentProps<typeof NodePanel>["onRemoveUnavailableNode"]>
  /** Opens another canvas node in the panel, as clicking it does. */
  onOpenNode: (nodeId: string) => void
}

const NodePropertiesPanel = memo(function NodePropertiesPanel({
  gitOpen,
  filesPlace,
  utilityOpen,
  constantsOpen,
  assistantOpen,
  onCloseGit,
  onCloseFiles,
  onCloseUtility,
  onCloseConstants,
  onSave,
  preamble,
  onImportAdded,
  onPreambleChange,
  isInsideSubmodel,
  documentReadOnly,
  traceResult,
  traceState,
  clearTrace,
  cancelTrace,
  retryTrace,
  panelGraph,
  submodels,
  panelNode,
  onUpdateNode,
  onRenameNode,
  onDeleteEdge,
  onDeleteSubmodelInputPort,
  onSwapEdgeJoinInputs,
  editingReadOnly,
  documentEditingReadOnly,
  scopedSave,
  onRefreshPreview,
  selectedNode,
  activePanelNodeId,
  previewData,
  previewBusy,
  onClosePanel,
  onRemoveUnavailableNode,
  onOpenNode,
}: NodePropertiesPanelProps) {
  const visibleTraceState = traceState.status === "error"
    || (traceState.status === "loading" && traceState.progressVisible)
    ? traceState
    : null
  let content: ReactNode
  if (gitOpen) {
    content = (
      <Suspense fallback={null}>
        <GitPanel onClose={onCloseGit} onSave={onSave} />
      </Suspense>
    )
  } else if (filesPlace !== null) {
    content = (
      <Suspense fallback={null}>
        <FilesPanel key={filesPlace} place={filesPlace} onClose={onCloseFiles} />
      </Suspense>
    )
  } else if (utilityOpen) {
    content = (
      <Suspense fallback={null}>
        <UtilityPanel
          onClose={onCloseUtility}
          onImportAdded={onImportAdded}
          preamble={preamble}
          onPreambleChange={onPreambleChange}
        />
      </Suspense>
    )
  } else if (constantsOpen) {
    content = (
      <Suspense fallback={null}>
        <GlobalConstantsPanel onClose={onCloseConstants} readOnly={documentEditingReadOnly} />
      </Suspense>
    )
  } else if (assistantOpen) {
    content = (
      <ErrorBoundary name="AssistantPanel">
        <Suspense fallback={null}>
          <AssistantPanel
            isInsideSubmodel={isInsideSubmodel}
            readOnly={documentReadOnly}
          />
        </Suspense>
      </ErrorBoundary>
    )
  } else if (traceResult) {
    content = (
      <ErrorBoundary name="TracePanel">
        <Suspense fallback={null}>
          <TracePanel trace={traceResult} onClose={clearTrace} />
        </Suspense>
      </ErrorBoundary>
    )
  } else if (visibleTraceState) {
    content = (
      <TraceStatePanel
        state={visibleTraceState}
        onCancel={cancelTrace}
        onRetry={retryTrace}
        onClose={clearTrace}
      />
    )
  } else {
    content = (
      <GraphProvider
        allNodes={panelGraph.allNodes}
        edges={panelGraph.edges}
        submodels={submodels}
        preamble={preamble}
        openNode={onOpenNode}
        requestScope={documentRequestScope}
      >
        <NodePanel
          node={panelNode}
          onClose={onClosePanel}
          onUpdateNode={onUpdateNode}
          onRenameNode={onRenameNode}
          onDeleteEdge={onDeleteEdge}
          onDeleteSubmodelInputPort={onDeleteSubmodelInputPort}
          onSwapEdgeJoinInputs={onSwapEdgeJoinInputs}
          readOnly={editingReadOnly}
          documentReadOnly={documentEditingReadOnly}
          scopedSave={scopedSave}
          onRefreshPreview={onRefreshPreview}
          dimmed={!selectedNode && !!activePanelNodeId}
          errorLine={
            previewData?.nodeId === activePanelNodeId
              ? previewData.error_line ?? null
              : null
          }
          errorRevision={previewData?.nodeId === activePanelNodeId ? previewData : null}
          runError={previewData?.nodeId === activePanelNodeId ? previewData.error ?? null : null}
          previewRows={
            previewData?.status === "ok" && previewData.nodeId === activePanelNodeId
              ? previewData.preview
              : undefined
          }
          selectedPreviewLoading={previewBusy && selectedNode?.id === activePanelNodeId}
          onRemoveUnavailableNode={onRemoveUnavailableNode}
        />
      </GraphProvider>
    )
  }
  return (
    <aside aria-label="Node properties">
      <ErrorBoundary name="NodePanel">{content}</ErrorBoundary>
    </aside>
  )
})

// Note: the ReactFlow node-type → component registry now lives in
// ./utils/nodeTypeRegistry (imported as `nodeTypes` above), shared with the
// read-only comparison canvases so the two never drift on which component
// renders a given node type. The edgeJoin/explore types added for multi-frame
// work are carried into that registry module.

// ---------------------------------------------------------------------------
// FlowEditor — main orchestrator
// ---------------------------------------------------------------------------

function FlowEditor() {
  const graphRefreshingRef = useRef(0)

  // Core ReactFlow state with undo/redo
  const {
    nodes, edges,
    setNodes, setEdges, setNodesAndEdges, setNodesAndEdgesAndSubmodels,
    setNodesRaw, setEdgesRaw, setSubmodelsRaw,
    onNodesChange, onEdgesChange,
    undo, redo, canUndo, canRedo, pushSnapshot,
  } = useGraphCanvasState([], [], graphRefreshingRef)
  const { screenToFlowPosition, fitView, zoomIn, zoomOut, getInternalNode } = useReactFlow()

  // UI state from Zustand store (leaf-subscribed values live in their own components)
  // Settings store
  const fetchMlflow = useSettingsStore((s) => s.fetchMlflow)
  // UI store (chrome / layout)
  const paletteOpen = useUIStore((s) => s.paletteOpen)
  const setPaletteOpen = useUIStore((s) => s.setPaletteOpen)
  // The project's workbench (specs/workbench): whether it is enabled decides what the
  // palette offers and whether its tables, the workbench nodes' ports, are fetched. While
  // its view shows, the pipeline editor stays mounted but hidden, inert and deaf to the keyboard.
  const workbenchEnabled = useWorkbenchStore((s) => s.enabled)
  const pipelineActive = useWorkbenchStore((s) => s.activeView === "pipeline")
  useEffect(() => {
    void useWorkbenchStore.getState().load()
  }, [])
  const utilityOpen = useUIStore((s) => s.utilityOpen)
  const setUtilityOpen = useUIStore((s) => s.setUtilityOpen)
  const constantsOpen = useUIStore((s) => s.constantsOpen)
  const setConstantsOpen = useUIStore((s) => s.setConstantsOpen)
  const gitOpen = useUIStore((s) => s.gitOpen)
  const setGitOpen = useUIStore((s) => s.setGitOpen)
  const filesPlace = useUIStore((s) => s.filesPlace)
  const setFilesPlace = useUIStore((s) => s.setFilesPlace)
  const assistantOpen = useUIStore((s) => s.assistantOpen)
  const closeSidePanes = useUIStore((s) => s.closeSidePanes)
  const assistantTurnRunning = useUIStore((s) => s.assistantTurn !== null)
  const askAssistantToFix = useUIStore((s) => s.askAssistantToFix)
  const setSubmodelDialog = useUIStore((s) => s.setSubmodelDialog)
  const setRenameDialog = useUIStore((s) => s.setRenameDialog)
  // Git working-branch model (P2)
  const loadGitReadiness = useGitStore((s) => s.loadStatus)
  const lockNoticeShown = useGitStore((s) => (s.status?.lock_notice ?? null) !== null)
  const ciLockOffered = useGitStore((s) => s.status?.ci_lock_offer === true)
  // Read-only comparison view (S11): when set, the dual-canvas overlay replaces
  // the editor's content row (the toolbar stays, remaining interactive).
  const comparison = useGitStore((s) => s.comparison)
  const closeComparison = useGitStore((s) => s.closeComparison)
  // Move-through-history (P6 §3.4): the version queued for a real checkout,
  // pending the pre-move save/discard/confirm prompt.
  const addToast = useToastStore((s) => s.addToast)
  const syncBanner = useUIStore((s) => s.syncBanner)
  const setSyncBanner = useUIStore((s) => s.setSyncBanner)
  const hoveredNodeId = useUIStore((s) => s.hoveredNodeId)
  const hoveredFramePort = useUIStore((s) => s.hoveredFramePort)
  const setHoveredNodeId = useUIStore((s) => s.setHoveredNodeId)
  const traceFocusNodeId = useUIStore((s) => s.traceFocusNodeId)
  const changeFocus = useUIStore((s) => s.changeFocus)
  const setChangeFocus = useUIStore((s) => s.setChangeFocus)
  const [sessionExpired, setSessionExpired] = useState(false)

  // Fetch MLflow status once on startup (shared by all panels)
  useEffect(() => { fetchMlflow() }, [fetchMlflow])

  useEffect(() => {
    const handleSessionExpired = () => setSessionExpired(true)
    window.addEventListener(HAUTE_SESSION_EXPIRED_EVENT, handleSessionExpired)
    return () => {
      window.removeEventListener(HAUTE_SESSION_EXPIRED_EVENT, handleSessionExpired)
    }
  }, [])

  const reloadSession = useCallback(() => {
    window.location.reload()
  }, [])

  // Local UI state (not worth globalizing)
  const [selectedNodeState, setSelectedNode] = useState<Node | null>(null)
  // The node under read-only inspection in the comparison view, or null. Cleared
  // whenever the comparison closes or the inspected version changes (S11).
  const [comparisonInspectState, setComparisonInspectState] = useState<{
    comparisonSha: string
    inspect: ComparisonInspect
  } | null>(null)
  const comparisonInspect = comparisonInspectState && comparisonInspectState.comparisonSha === comparison?.sha
    ? comparisonInspectState.inspect
    : null
  // Exiting comparison must also clear gitOpen, else the VC panel (which is how
  // compare mode is entered) would pop open unbidden back in the normal editor.
  const exitComparison = useCallback(() => {
    closeComparison()
    setComparisonInspectState(null)
    setGitOpen(false)
  }, [closeComparison, setGitOpen])
  const [contextMenu, setContextMenu] = useState<NodeContextMenuState | null>(null)
  // Preamble lives in useGraphStore. Subscribe to the string directly so
  // sibling state slices can change without re-rendering this component.
  // The raw setter avoids adding text edits to the graph undo stack.
  const preamble = useGraphStore((s) => s.preamble)
  const submodels = useGraphStore((s) => s.submodels)
  const setPreamble = useCallback((value: string) => {
    useGraphStore.getState().setPreambleRaw(value)
  }, [])
  // The result key of the node whose panel is open; a child's names its occurrence.
  const lastSelectedKeyRef = useRef<string | null>(null)
  const [lastSelectedId, setLastSelectedId] = useState<string | null>(null)
  const [pipelineRepairTarget, setPipelineRepairTarget] = useState<PipelineRepairTarget | null>(null)

  // The last selected id is updated at selection event boundaries so the panel
  // can remain visible while React Flow reports a canvas deselection.
  // Ref for setPreviewData — resolved after usePipelineAPI hook below.
  // Needed because closePanel is defined before the hook for hook-ordering rules.
  const setPreviewDataRef = useRef<(d: null) => void>(() => {})

  const closePanel = useCallback(() => {
    setSelectedNode(null)
    lastSelectedKeyRef.current = null
    setLastSelectedId(null)
    setPreviewDataRef.current(null)
    closeSidePanes()
  }, [closeSidePanes])

  // Node results store — background jobs + cached results
  const getOptimiserPreview = useNodeResultsStore((s) => s.getOptimiserPreview)
  const getModellingPreview = useNodeResultsStore((s) => s.getModellingPreview)
  const touchOptimiserPreview = useNodeResultsStore((s) => s.touchOptimiserPreview)
  const touchModellingPreview = useNodeResultsStore((s) => s.touchModellingPreview)
  const setPinnedPreviewNodeId = useNodeResultsStore((s) => s.setPinnedPreviewNodeId)

  // Refs. The document itself is the graph store's: read it there.
  const clipboard = useRef<{ nodes: Node[]; edges: Edge[] }>({ nodes: [], edges: [] })
  // The open occurrence is the store's focus, whatever opened it (a double-click, Undo or Redo).
  const focusInstanceId = useGraphStore((state) => state.focus?.instanceId ?? null)
  const focusDefinitionId = useGraphStore((state) => state.focus?.definitionId ?? null)
  const activeSubmodelIdentity = useMemo<DrilledOccurrenceIdentity | null>(
    () => (focusInstanceId !== null && focusDefinitionId !== null
      ? { instanceId: focusInstanceId, definitionId: focusDefinitionId }
      : null),
    [focusDefinitionId, focusInstanceId],
  )
  const pipelineNameRef = useRef("main")
  const descriptionRef = useRef("")
  const sourceFileRef = useRef("")
  const sourceRevisionRef = useRef("")
  const preservedBlocksRef = useRef<string[]>([])
  const nodeIdCounter = useRef(0)

  const panelGraph = usePanelGraphContext()
  const selectedNode = selectedNodeState && panelGraph.getNode(selectedNodeState.id)
    ? selectedNodeState
    : null
  const activePanelNodeCandidate = selectedNode?.id ?? lastSelectedId
  const panelNode = panelGraph.getNode(activePanelNodeCandidate)
  const activePanelNodeId = panelNode ? activePanelNodeCandidate : null
  const { handleMoveStart: handleActiveNodeMoveStart, centreNode } = useActiveNodeReveal(activePanelNodeId)
  // The open node's results, Refresh and Stop are kept under its result key.
  const activePanelResultKey = useResultKey(activePanelNodeId)

  useEffect(() => {
    setPinnedPreviewNodeId(activePanelResultKey ?? null)
    if (!activePanelResultKey) return
    touchModellingPreview(activePanelResultKey)
    touchOptimiserPreview(activePanelResultKey)
  }, [activePanelResultKey, setPinnedPreviewNodeId, touchModellingPreview, touchOptimiserPreview])

  const documentLoadStatus = useDocumentStatusStore((s) => s.loadStatus)
  const documentCapabilities = useDocumentStatusStore((s) => s.capabilities)
  const reservedApiInputFrameLabels = useMemo(
    () => new Set(documentCapabilities?.reserved_api_input_frame_labels ?? []),
    [documentCapabilities?.reserved_api_input_frame_labels],
  )
  // The whole document as save would receive it: the naming context nodes
  // being created or renamed are checked against.
  // Inside a drilled submodel the live child graph replaces its definition's,
  // and new or renamed nodes are scoped to that definition.
  const namingScope = activeSubmodelIdentity?.definitionId ?? null
  const namingContextGraph = useCallback(() => buildNamingContextGraph({
    graph: documentGraphPayload(),
    preservedBlocks: preservedBlocksRef.current,
    drilledDefinition: namingScope,
    liveNodes: canvasGraph().nodes,
    liveEdges: canvasGraph().edges,
  }), [namingScope])
  const readNamingContextKey = useCallback(() => JSON.stringify([
    canvasGraph().nodes.map((node) => [node.id, node.data?.label, (node.data?.config as Record<string, unknown> | undefined)?.alias]),
    useGraphStore.getState().focus?.rootNodes.map((node) => [node.id, node.data?.label]),
    useGraphStore.getState().submodels,
    useGraphStore.getState().preamble,
  ]), [])
  // Created nodes (palette and edge drops, duplicate, paste, Create Instance)
  // take the first free name the server allocates.
  const resolveCandidateGraphIdentities = useCallback(
    async (
      candidateNodes: readonly Node[],
      candidateEdges: readonly Edge[],
    ): Promise<{ nodes: Node[]; edges: Edge[] }> => {
      return resolveEditorGraphIdentities({
        nodes: candidateNodes,
        edges: candidateEdges,
        submodels: useGraphStore.getState().submodels,
        reservedApiInputFrameLabels,
        naming: { graph: namingContextGraph(), allocate: true, scope: namingScope },
      })
    },
    [namingContextGraph, namingScope, reservedApiInputFrameLabels],
  )
  const allocateNodeIdentities = useCallback(
    async (candidateNodes: readonly Node[]): Promise<Node[]> => (
      await resolveCandidateGraphIdentities(candidateNodes, [])
    ).nodes,
    [resolveCandidateGraphIdentities],
  )
  // A config edit keeps the node's name, so it needs no naming context.
  const resolveNodeIdentities = useCallback(
    async (candidateNodes: readonly Node[]): Promise<Node[]> => (
      await resolveEditorGraphIdentities({
        nodes: candidateNodes,
        edges: [],
        submodels: useGraphStore.getState().submodels,
        reservedApiInputFrameLabels,
      })
    ).nodes,
    [reservedApiInputFrameLabels],
  )
  // A rename is refused, never re-allocated: the server names the collision.
  const resolveRenameIdentities = useCallback(
    async (candidateNodes: readonly Node[]): Promise<Node[]> => (
      await resolveEditorGraphIdentities({
        nodes: candidateNodes,
        edges: [],
        submodels: useGraphStore.getState().submodels,
        reservedApiInputFrameLabels,
        naming: { graph: namingContextGraph(), allocate: false, scope: namingScope },
      })
    ).nodes,
    [namingContextGraph, namingScope, reservedApiInputFrameLabels],
  )
  useNameViolationRevalidation({
    nodes,
    edges,
    submodels,
    preamble,
    buildContextGraph: namingContextGraph,
  })
  const documentSourceRevision = useDocumentStatusStore((s) => s.sourceRevision)
  const documentSourceFile = useDocumentStatusStore((s) => s.sourceFile)
  const documentGraphSynchronized = useDocumentStatusStore((s) => s.graphSynchronized)
  const documentSystemFailure = useDocumentStatusStore((s) => s.systemFailure)
  const documentSourceSelectionTrusted = useDocumentStatusStore(
    (s) => s.sourceSelectionTrusted,
  )

  // ---------------------------------------------------------------------------
  // Hooks
  // ---------------------------------------------------------------------------

  const {
    loading, loadError, previewData, setPreviewData,
    previewBusy,
    nodeStatuses,
    fetchPreview, cancelPreview, stopPreview, refreshPreview, previewNodeFrame, handleSave, adoptPipelineDocument,
  } = usePipelineAPI({
    selectedNode,
    activeSubmodelIdentity, 
    setNodesRaw, setEdgesRaw, setSubmodelsRaw, setPreamble,
    pipelineNameRef, descriptionRef, sourceFileRef, sourceRevisionRef, preservedBlocksRef,
    nodeIdCounter,
  })

  const readinessAsked = useRequestKind()
  // Startup readiness check (S27): load status once, and surface the modal only
  // when something needs attention (unset/invalid → select, divergent → that
  // modal). A healthy clone fires nothing. After a restore's reload, say what was
  // restored.
  useEffect(() => {
    const justRestored = sessionStorage.getItem(JUST_RESTORED_KEY)
    if (justRestored !== null) {
      sessionStorage.removeItem(JUST_RESTORED_KEY)
      addToast("success", `Restored ${justRestored} as a new save.`)
    }
    const asked = ask([newest(readinessAsked)])
    void asked.answer(loadGitReadiness(), {
      ok: (st) => {
        if (!st) return
        const quiet = st.state === "ready" || st.state === "no-repository" || st.state === "git-unavailable" || st.state === "blocked" || st.state === "interrupted"
        // The branch chooser lists the pairs a crash split, with their Repair; when it does
        // not open, they are reported here.
        if (quiet || st.state === "divergent") reportBrokenPairs(st.broken_pairs)
        if (quiet) return
        useGitStore.getState().openModal(st.state === "divergent" ? "divergence" : "select")
      },
    })
    return () => asked.release()
  }, [loadGitReadiness, addToast, readinessAsked])

  const handleDocumentReloadRef = useRef<(() => void) | null>(null)
  const wsStatus = useWebSocketSync({
    graphRefreshingRef, sourceFileRef,
    sourceRevisionRef, preservedBlocksRef, nodeIdCounter, fitView,
    enabled: !loading && loadError === null,
    onDocumentReload: () => handleDocumentReloadRef.current?.(),
  })
  // A first load that failed (the page opened on a branch the pipeline is not on)
  // left no document for live sync to replace: once a git action from the Git panel
  // beside the failure changes the version, start again from the files on disk.
  const gitVersion = useGitStore((s) =>
    s.status ? `${s.status.working_branch}|${s.status.current_branch}|${s.status.last_save_sha}` : null,
  )
  const failedLoadVersionRef = useRef<string | null>(null)
  useEffect(() => {
    if (loadError === null || gitVersion === null) return
    if (failedLoadVersionRef.current === null) failedLoadVersionRef.current = gitVersion
    else if (gitVersion !== failedLoadVersionRef.current) window.location.reload()
  }, [loadError, gitVersion])
  useEffect(() => { setPreviewDataRef.current = setPreviewData }, [setPreviewData])

  const {
    traceResult, tracedCell, traceState,
    handleCellClick, clearTrace, cancelTrace, retryTrace,
    nodesWithStatus, edgesWithTrace, resolveTraceNodeId,
  } = useTracing({
    nodes, edges, selectedNode,
    activeSubmodelIdentity,
    nodeStatuses,
    hoveredNodeId,
    hoveredFramePort,
    traceFocusNodeId,
    changeFocusNodeIds: changeFocus?.nodeIds ?? null,
    refreshPreview,
    previewSeedPlan:
      previewData !== null && previewData.nodeId === selectedNode?.id
        ? previewData.seed_plan
        : undefined,
    previewTarget:
      previewData !== null && previewData.nodeId === selectedNode?.id
        ? previewData.target
        : undefined,
  })
  // Fetch the lazy trace panel while the trace request runs.
  useEffect(() => {
    if (traceState.status === "loading") void loadTracePanel()
  }, [traceState.status])

  const previousDocumentRevisionRef = useRef<string | null>(null)
  useEffect(() => {
    const previousRevision = previousDocumentRevisionRef.current
    if (
      previousRevision !== null &&
      documentSourceRevision !== null &&
      documentSourceRevision !== previousRevision
    ) {
      cancelPreview()
      setPreviewData(null)
      cancelTrace()
      clearTrace()
    }
    previousDocumentRevisionRef.current = documentSourceRevision
  }, [cancelPreview, cancelTrace, clearTrace, documentSourceRevision, setPreviewData])

  const {
    viewStack,
    handleDrillIntoSubmodel, handleBreadcrumbNavigate,
    resetToAuthoritativeRoot,
    handleDocumentReload,
    handleCreateSubmodel, handleCreateNodeInstance, handleDissolveSubmodel,
  } = useSubmodelNavigation({
    
    setSelectedNode, setPreviewData: (d: null) => setPreviewData(d),
    cancelPreview, clearTrace,
    setLastSelectedId, lastSelectedKeyRef,
    descriptionRef, sourceFileRef, sourceRevisionRef, preservedBlocksRef, pipelineNameRef,
    fitView,
    reservedApiInputFrameLabels,
  })
  useEffect(() => {
    handleDocumentReloadRef.current = handleDocumentReload
  }, [handleDocumentReload])

  // The document-wide singleton policy reads the pipeline's own nodes, also
  // while a submodel is on the canvas.
  const documentRootNodes = useGraphStore((state) => state.focus?.rootNodes ?? state.nodes)
  const existingSingletonTypes = useMemo(
    () => singletonTypesInDocument(documentRootNodes, submodels),
    [documentRootNodes, submodels],
  )

  const activeView = viewStack[viewStack.length - 1]
  const activeSubmodelName = activeView?.type === "submodel" ? activeView.name : null
  const activeSubmodelReadOnly = activeView?.type === "submodel" && activeView.readOnly
  const documentReadOnly = documentCapabilities?.can_mutate !== true || !documentGraphSynchronized
  const documentCanExecute = documentCapabilities?.can_execute === true && documentGraphSynchronized
  // A running assistant turn fences editing too: its saves and the analyst's
  // edits would both change the pipeline file. The panel's own document fence
  // (`documentReadOnly`) leaves the turn out.
  const editingReadOnly = documentReadOnly || Boolean(activeSubmodelReadOnly) || assistantTurnRunning
  // One loadable node stays editable through the node-scoped save while the
  // document-wide fences hold; the server's scoped_editable flag is the gate.
  const selectedNodeData = selectedNode?.data as HauteNodeData | undefined
  const scopedEditingActive =
    documentCapabilities?.can_mutate !== true &&
    documentGraphSynchronized &&
    !activeSubmodelReadOnly &&
    selectedNodeData?._scopedEditable === true &&
    typeof selectedNodeData?._sourceFile === "string" &&
    typeof selectedNodeData?._recoveryId === "string"

  const {
    commitBoundaryConnection,
    deleteBoundaryEdge,
    deleteBoundaryInputPort,
    onBoundaryEdgesChange,
    commitSharedNodeDeletion,
    commitNodesChange: commitSubmodelNodesChange,
  } = useSubmodelBoundaryEditing({
    
    
    setNodesAndEdgesAndSubmodels,
    reservedApiInputFrameLabels,
  })

  const shouldSkipAutomaticPreview = useCallback(
    (node: Node) => {
      if (nodeData(node).nodeType !== NODE_TYPES.OPTIMISER) return false
      const key = resultKey(node.id)
      const hasPreview = !!getOptimiserPreview(key)
      if (hasPreview) touchOptimiserPreview(key)
      return hasPreview
    },
    [getOptimiserPreview, touchOptimiserPreview],
  )

  const findEdgeIdAtPoint = useCallback((point: { x: number; y: number }) => {
    const elements = document.elementsFromPoint(point.x, point.y)
    for (const element of elements) {
      if (element.closest?.(".react-flow__handle, .react-flow__node")) return null
      const edgeElement = element.closest?.(".react-flow__edge[data-id]")
      const edgeId = edgeElement?.getAttribute("data-id")
      if (edgeId) return edgeId
    }
    return null
  }, [])

  const isBoundaryConnection = useCallback((connection: Connection | Edge) => {
    if (!activeSubmodelName) return false
    return canvasGraph().nodes.some(
      (node) =>
        (node.id === connection.source || node.id === connection.target)
        && nodeData(node).nodeType === NODE_TYPES.SUBMODEL_PORT,
    )
  }, [activeSubmodelName])

  const isValidConnection = useCallback((connection: Connection | Edge) => {
    if (editingReadOnly) return false
    if (isBoundaryConnection(connection)) return true
    return validatePipelineConnection(
      connection,
      panelGraph.allNodes,
      panelGraph.edges,
      useGraphStore.getState().submodels,
      useWorkbenchStore.getState().tables,
    ).ok
  }, [editingReadOnly, isBoundaryConnection, panelGraph])

  const validateConnection = useCallback((connection: Connection): ConnectionValidationResult => {
    if (editingReadOnly) {
      return {
        ok: false,
        reason: { kind: "invalid-connection", message: "This pipeline document is read-only." },
      }
    }
    if (isBoundaryConnection(connection)) return { ok: true }
    return validatePipelineConnection(
      connection,
      panelGraph.allNodes,
      panelGraph.edges,
      useGraphStore.getState().submodels,
      useWorkbenchStore.getState().tables,
    )
  }, [editingReadOnly, isBoundaryConnection, panelGraph])

  const {
    onConnect, onSelectionChange, openNode, activateNode, onNodeClick, handleDeleteEdge,
    onConnectStart, onConnectEnd, onConnectionPointerMove, clearEdgeJoinCandidate,
    edgeJoinCandidateEdgeId, onNodeContextMenu, onDragOver, onDrop,
    connectionDropMenu, closeConnectionDropMenu, createNodeFromConnectionDrop,
    submodelInputMenu, selectSubmodelInput,
  } = useEdgeHandlers({
    selectedNode, submodels, nodeIdCounter, lastSelectedKeyRef,
    setNodes, setEdges, setNodesRaw, setEdgesRaw, pushSnapshot,
    setSelectedNode, setPreviewData, setContextMenu,
    setLastSelectedId,
    fetchPreview,
    cancelPreview,
    shouldSkipAutomaticPreview,
    clearTrace,
    screenToFlowPosition,
    graphRefreshingRef,
    existingSingletonTypes,
    resolveGraphIdentities: resolveCandidateGraphIdentities,
    findEdgeIdAtPoint,
    isPaneAtPoint: isEmptyCanvasAtPoint,
    validateConnection,
    commitBoundaryConnection,
    deleteBoundaryEdge,
  })

  const handleRepairApplied = useCallback((
    document: import("./types/pipelineDocument").PipelineEditorDocument,
    documentFingerprint: string,
  ) => {
    const recoverTargetId =
      pipelineRepairTarget?.action === "recover" ? pipelineRepairTarget.recoveryId : null
    // A resync, or the watcher's frame of this write, then skips the document shown.
    adoptPipelineDocument(document, documentFingerprint)
    previousDocumentRevisionRef.current = document.source_revision
    resetToAuthoritativeRoot(
      document.source_file,
      document.pipeline_name ?? "main",
    )
    setPipelineRepairTarget(null)
    if (recoverTargetId) {
      const restored = canvasGraph().nodes.find((item) => item.id === recoverTargetId)
      if (restored) {
        lastSelectedKeyRef.current = null
        activateNode(restored)
        return
      }
    }
    closePanel()
  }, [activateNode, adoptPipelineDocument, closePanel, pipelineRepairTarget, resetToAuthoritativeRoot])

  const selectedNodeRef = useRef<Node | null>(null)
  useEffect(() => {
    selectedNodeRef.current = selectedNode ?? null
  }, [selectedNode])
  const applyScopedSaveDocument = useCallback(
    (
      document: import("./types/pipelineDocument").PipelineEditorDocument,
      documentFingerprint: string,
      savedNodeId: string,
    ) => {
      const selectionUnchanged = selectedNodeRef.current?.id === savedNodeId
      adoptPipelineDocument(document, documentFingerprint)
      previousDocumentRevisionRef.current = document.source_revision
      resetToAuthoritativeRoot(document.source_file, document.pipeline_name ?? "main")
      if (selectionUnchanged) {
        const restored = canvasGraph().nodes.find((item) => item.id === savedNodeId)
        if (restored) {
          lastSelectedKeyRef.current = null
          activateNode(restored)
        } else {
          closePanel()
        }
      }
    },
    [activateNode, adoptPipelineDocument, closePanel, resetToAuthoritativeRoot],
  )
  const handleNodesChange = useCallback((changes: NodeChange[]) => {
    if (!editingReadOnly) {
      if (commitSubmodelNodesChange(changes, onNodesChange)) return
      onNodesChange(changes)
      return
    }
    const presentationChanges = changes.filter(
      (change) => change.type === "select" || change.type === "dimensions",
    )
    if (presentationChanges.length > 0) onNodesChange(presentationChanges)
  }, [editingReadOnly, commitSubmodelNodesChange, onNodesChange])

  const handleEdgesChange = useCallback((changes: EdgeChange[]) => {
    if (editingReadOnly) {
      const selectionChanges = changes.filter((change) => change.type === "select")
      if (selectionChanges.length > 0) onEdgesChange(selectionChanges)
      return
    }
    if (onBoundaryEdgesChange(changes)) return
    onEdgesChange(changes)
  }, [editingReadOnly, onBoundaryEdgesChange, onEdgesChange])

  // ---------------------------------------------------------------------------
  // Node + edge interaction handlers (extracted to custom hooks)
  // ---------------------------------------------------------------------------

  const readDocumentIdentity = useCallback((): string => {
    const status = useDocumentStatusStore.getState()
    return JSON.stringify([
      status.sourceFile,
      status.sourceRevision,
      status.loadStatus,
      status.capabilities?.can_mutate === true,
      status.graphSynchronized,
    ])
  }, [])

  const { onUpdateNode, onRenameNode, settleEdits, pendingNodeData } = useGraphCommitController({
    
    
    readDocumentIdentity,
    readOnly: editingReadOnly && !scopedEditingActive,
    reservedApiInputFrameLabels,
    resolveNodeIdentities,
    resolveRenameIdentities,
    readNamingContextKey,
    commitGraph: setNodesAndEdgesAndSubmodels,
    setSelectedNode,
    addToast,
  })
  // A request input's editor shows its pending draft while the draft's identities
  // resolve, so the next edit builds on it rather than on the committed config.
  const pendingPanelData = panelNode ? pendingNodeData.get(panelNode.id) : undefined
  const editorPanelNode = useMemo(
    () => (panelNode && pendingPanelData
      ? {
          ...panelNode,
          data: {
            ...panelNode.data,
            config: expectPlainObject("Pending node draft", pendingPanelData.config, "config"),
          },
        }
      : panelNode),
    [panelNode, pendingPanelData],
  )

  // A Workbench Input's and a Workbench Output's ports are the workbench's tables, at the
  // top level and inside a submodel alike: their connections to a table the form no longer
  // has are removed from the graph the editor shows.
  const { holdConnections } = useWorkbenchConnections({
    
    commitEdges: setEdgesRaw,
    editable: !editingReadOnly,
    addToast,
  })

  const {
    handlePanelUpdateNode,
    handleScopedSave,
  } = useScopedNodeSave({
    scopedEditingActive,
    selectedNodeId: selectedNode?.id ?? null,
    onUpdateNode,
    settleEdits,
    applyDocument: applyScopedSaveDocument,
  })

  // The project's save, as it runs: Save and Ctrl/Cmd+S in either toolbar, and
  // the git flows before a milestone, a move, a branch switch or an identity
  // retry. The workbench's form first, when it holds unsaved edits or a save the
  // ledger did not capture, then its tables fetched afresh, so the workbench
  // nodes' ports are the saved form's and a connection to a table it no longer
  // has is removed, then the pipeline through the graph-commit fence, so what is
  // saved runs on the form that was saved; a pipeline whose tables could not be
  // read is not saved, rather than saved with connections the form may not hold.
  // The form store is a lazy chunk, imported here only while the workbench is
  // enabled and never on start.
  const saveProjectNow = useCallback(async (branch: string | null): Promise<boolean> => {
    // The fence that disables Save in both toolbars, and the pipeline save's own
    // checks: the save is asked under them, so the assistant's turn starting or the
    // document changing while it waits refuses it, saying why, before the next step. A
    // save asked for during the assistant's turn or of a document that cannot be saved is
    // refused by the pipeline's save anyway; refused before the form is saved it never
    // saves the form ahead of a pipeline that is not, and refused after, it saves no
    // pipeline on a fence that closed meanwhile.
    const refusal = (): string | null => {
      if (useUIStore.getState().assistantTurn !== null) {
        return "The assistant is working on the pipeline: wait for its turn to finish, then save."
      }
      const documentStatus = useDocumentStatusStore.getState()
      const capabilities = documentStatus.capabilities
      if (capabilities?.can_mutate !== true || capabilities.can_save !== true || !documentStatus.graphSynchronized) {
        return documentReadOnlyReason()
      }
      return null
    }
    const refuse = () => {
      const reason = refusal()
      if (reason !== null) addToast("error", reason)
    }
    if (refusal() !== null) {
      refuse()
      return false
    }
    const savable: Part = {
      holds: () => refusal() === null,
      subscribe: (listener) => {
        const ui = useUIStore.subscribe(listener)
        const document = useDocumentStatusStore.subscribe(listener)
        return () => {
          ui()
          document()
        }
      },
    }
    const said = (error: string) => addToast("error", error)
    const workbench = useWorkbenchStore.getState()
    let saved = false
    // The values still being typed in the panels and the workbench's form are committed
    // first, so the form saved is the one on screen.
    await answer([savable], settleEdits(), {
      ok: async (settled, asked) => {
        if (!settled.ok) return said(settled.error)
        // What earlier writes left off the ledger is captured first; a capture that fails
        // says so, and the project is saved all the same, unless the project has moved to
        // another branch: then nothing more is written.
        await asked.answer(captureUncaptured(branch), {
          ok: async (goOn) => {
            if (!goOn) return
            await asked.answer(saveForm(asked), {
              ok: async (formSaved) => {
                if (!formSaved) return
                // Through the same barrier again, as edits can be made while the save waits:
                // a value still being typed is committed and an update of a node still
                // resolving its identity lands or fails before the pipeline is saved, and a
                // failure saves nothing.
                await asked.answer(settleEdits(), {
                  ok: async (pending) => {
                    if (!pending.ok) return said(pending.error)
                    // The connections held to the tables just fetched at once, rather than on
                    // a render: one an undo put back while the save waited goes too.
                    if (workbench.enabled && !holdConnections()) return said(WORKBENCH_TABLES_UNREAD)
                    saved = await handleSave(branch)
                  },
                  stale: refuse,
                })
              },
              stale: refuse,
            })
          },
          stale: refuse,
        })
      },
      // Any step's own failure (the form store's chunk not loading, an edit barrier, a
      // capture or a save throwing) reaches here, so a Save, a Commit or a Restore that
      // saves first never ends without a word; nothing more is written.
      failed: (error) => said(`Save failed: ${apiErrorMessage(error)}`),
      stale: refuse,
    })
    return saved

    /**
     * The workbench's form saved first, and its tables read again for the connections the
     * pipeline holds to them: whether the pipeline may be saved. A form save refused (stale,
     * or failed) saves no pipeline: what is saved runs on the form that was saved, never
     * over a form the view does not show.
     */
    async function saveForm(asked: Asked): Promise<boolean> {
      if (!workbench.enabled) return true
      const { default: formStore } = await import("./stores/useWorkbenchFormStore")
      let read = false
      await asked.answer(formStore.getState().flush(branch), {
        ok: async (flushed) => {
          if (!flushed) return
          workbench.refreshTables()
          await asked.answer(workbench.awaitTables(), {
            ok: (tables) => {
              if (tables) read = true
              else said(WORKBENCH_TABLES_UNREAD)
            },
            stale: refuse,
          })
        },
        stale: refuse,
      })
      return read
    }
  }, [addToast, handleSave, holdConnections, settleEdits])
  const saveProjectNowRef = useRef(saveProjectNow)
  useEffect(() => { saveProjectNowRef.current = saveProjectNow }, [saveProjectNow])

  // Project saves take turns, as the form store's saves do: a Save pressed while
  // one runs waits for it and then saves the project as it stands by then.
  const [projectSaveTurn] = useState(serial)
  // The branch the tab shows when Save is pressed, read before the save waits its turn: each
  // of its writes names that branch, so one learned while it waits or runs takes none of it.
  const saveProject = useCallback((): Promise<boolean> => {
    const branch = shownBranch()
    return projectSaveTurn(() => saveProjectNowRef.current(branch))
  }, [projectSaveTurn])

  // Flush the editor through the graph-commit fence before opening the
  // milestone modal, so Commit can never capture an older ledger snapshot.
  const flushSaveThenMilestone = useCallback(async () => {
    await answer([documentPart()], saveProject(), {
      ok: (saved) => {
        if (saved) useGitStore.getState().openModal("milestone")
      },
    })
  }, [saveProject])

  // Save-gate: resolve Git readiness before deciding whether to save now or
  // queue the action behind branch/divergence setup. Save is the project's
  // save, the same from either toolbar and from Ctrl/Cmd+S. Each is a press: nothing waits
  // for it, and the save and the readiness read report their own failures.
  const requestSave = useCallback(() => {
    const decide = (st: GitWorkingBranchResponse | null) => {
      // A repository git refuses to work in (a folder it does not trust, settings it cannot
      // read) still takes the save on disk; its capture warning says why history does not.
      if (st === null || st.state === "no-repository" || st.state === "git-unavailable" || st.state === "blocked" || st.state === "ready") {
        void saveProject()
        return
      }
      // An operation stopped part-way: a save would record the files as it left them,
      // and no branch choice finishes it.
      if (st.state === "interrupted") {
        addToast("error", interruptedRefusal(st.errors[0], "saving"))
        return
      }
      useGitStore.getState().openModal(st.state === "divergent" ? "divergence" : "select", {
        pendingAction: "save",
      })
    }
    const known = useGitStore.getState().status
    if (known) decide(known)
    else void answer([documentPart()], useGitStore.getState().loadStatus(), { ok: decide })
  }, [addToast, saveProject])

  // Commit uses the same readiness gate, but a ready repository first flushes
  // the fenced graph and only then opens the milestone modal.

  const decideCommit = useCallback((st: GitWorkingBranchResponse | null) => {
    if (st === null) {
      const detail = useGitStore.getState().statusError
      addToast("error", detail ? `Git unavailable: ${detail}` : "Git readiness is unavailable - commit is disabled.")
      return
    }
    if (st.state === "no-repository") {
      addToast("error", "No git repository - commit is unavailable.")
      return
    }
    if (st.state === "git-unavailable") {
      addToast("error", "Git is not available in this environment - commit is unavailable.")
      return
    }
    if (st.state === "blocked") {
      addToast("error", st.errors[0] ?? "Git refuses to work in this repository.")
      return
    }
    if (st.state === "ready") {
      void flushSaveThenMilestone()
      return
    }
    if (st.state === "interrupted") {
      addToast("error", interruptedRefusal(st.errors[0], "committing"))
      return
    }
    useGitStore.getState().openModal(st.state === "divergent" ? "divergence" : "select", {
      pendingAction: "commit",
    })
  }, [addToast, flushSaveThenMilestone])

  const requestCommit = useCallback(() => {
    const known = useGitStore.getState().status
    if (known) decideCommit(known)
    else void answer([documentPart()], useGitStore.getState().loadStatus(), { ok: decideCommit })
  }, [decideCommit])

  const handleGitModalConfirmed = useCallback(() => {
    const pending = useGitStore.getState().pendingAction
    useGitStore.getState().closeModal()
    if (pending === "save") void saveProject()
    else if (pending === "commit") void flushSaveThenMilestone()
  }, [flushSaveThenMilestone, saveProject])

  // Restoring a version replaces the files. If requested, park the fenced graph on
  // the current branch first; a failed save keeps the user in place. The page
  // reloads on success, so the client starts again from the files on disk.
  const handleRestoreConfirmed = useCallback(
    async (saveFirst: boolean) => {
      const { restoreTarget: target, closeRestore } = useGitStore.getState()
      if (!target) return
      // A restore that landed reloads the page, whatever came of the canvas meanwhile, so
      // the client starts again from the files on disk; one refused says why.
      const restored = () => {
        sessionStorage.setItem(JUST_RESTORED_KEY, target.label)
        window.location.reload()
      }
      const refused = (err: unknown) => {
        addToast("error", `Could not restore this version: ${apiErrorMessage(err, "unknown error")}`)
        closeRestore()
        // A restore stopped by a file held open leaves the clone interrupted.
        void useGitStore.getState().loadStatus({ refresh: true })
      }
      const settle = (settled: Settled<unknown>) => ("value" in settled ? restored() : refused(settled.error))
      await answer([documentPart()], saveFirst ? saveProject() : Promise.resolve(true), {
        ok: async (saved, asked) => {
          if (!saved) {
            addToast("error", "Save failed - staying on the current version.")
            closeRestore()
            return
          }
          await asked.answer(restoreVersion(target.sha), { ok: restored, failed: refused, stale: settle })
        },
        failed: refused,
      })
    },
    [addToast, saveProject],
  )

  useKeyboardShortcuts({
    enabled: pipelineActive,
    handleSave: requestSave, setNodes, setEdges, setNodesAndEdges, undo, redo, fitView,
    clipboard, nodeIdCounter,
    setSelectedNode, setPreviewData: (d: null) => setPreviewData(d),
    setLastSelectedId,
    lastSelectedKeyRef,
    clearTrace,
    closePanel,
    isInsideSubmodel: viewStack.length > 1,
    readOnly: editingReadOnly,
    existingSingletonTypes,
    resolveGraphIdentities: resolveCandidateGraphIdentities,
    commitSharedNodeDeletion,
    onBoundaryEdgesChange,
  })

  const {
    handleDeleteNode, handleDuplicateNode,
    handleCreateInstance, handleRenameNode, handleAutoLayout, isAutoLayouting,
  } = useNodeHandlers({
    nodeIdCounter, lastSelectedKeyRef,
    setNodes, setNodesAndEdges, setSelectedNode,
    setLastSelectedId,
    setPreviewData, fitView, getInternalNode,
    submodels,
    activeSubmodelIdentity,
    resolveNodeIdentities: allocateNodeIdentities,
    createWrappedNodeInstance: handleCreateNodeInstance,
    commitSharedNodeDeletion,
  })

  // Toolbar selection actions. These mirror the rules the Ctrl+G shortcut and
  // the node context menu already enforce, so the buttons are a second entry
  // point for the same policy: group 2+ nodes in the parent context, or
  // reuse an occurrence or wrap one of the supported plain node types.
  // A lone submodel occurrence turns Submodel into Dissolve: the context
  // menu's "Dissolve Submodel" on the same handler.
  const selectedNodes = useMemo(
    () => nodes.filter((n) => n.selected),
    [nodes],
  )
  const selectedNodeIds = useMemo(() => selectedNodes.map((n) => n.id), [selectedNodes])
  const selectedSubmodelId = selectedNodes.length === 1
    && nodeData(selectedNodes[0]).nodeType === NODE_TYPES.SUBMODEL
    ? selectedNodes[0].id
    : null
  const selectedSubmodelHasSingleton = useMemo(() => {
    if (selectedNodes.length !== 1) return false
    const data = nodeData(selectedNodes[0])
    if (data.nodeType !== NODE_TYPES.SUBMODEL || !isSubmodelInstanceConfig(data.config)) {
      return false
    }
    return singletonTypesInSubmodelDefinition(data.config.definition_id, submodels).size > 0
  }, [selectedNodes, submodels])
  const canRunSubmodelAction = !editingReadOnly && (
    selectedSubmodelId !== null
    || (viewStack.length <= 1 && selectedNodeIds.length >= 2)
  )
  const canCreateInstance = !editingReadOnly
    && selectedNodes.length === 1
    && (nodeData(selectedNodes[0]).nodeType === NODE_TYPES.SUBMODEL
      || WRAPPED_INSTANCE_TYPES.has(nodeData(selectedNodes[0]).nodeType))
    && !selectedSubmodelHasSingleton
    && (viewStack.length <= 1 || !WRAPPED_INSTANCE_TYPES.has(nodeData(selectedNodes[0]).nodeType))
  // The `can*` flags above drive presentation only. The request paths below
  // enforce policy AND say why they refused, exactly as Ctrl+G does — a
  // toolbar button that swallows the click in silence is the one case where the
  // user most needs the explanation, and the `title` carrying it needs a hover
  // dwell the keyboard and touch never perform.
  // Unlike the context menu, Dissolve stays on screen while its transform runs,
  // and a second request would supersede the first and report it as not
  // applied, so the toolbar sends one at a time.
  const toolbarDissolveInFlightRef = useRef(false)
  const handleToolbarSubmodelAction = useCallback(() => {
    if (selectedSubmodelId === null) {
      requestSubmodelCreation({
        nodes: canvasGraph().nodes,
        readOnly: editingReadOnly,
        isInsideSubmodel: viewStack.length > 1,
        setSubmodelDialog,
        addToast,
      })
      return
    }
    if (editingReadOnly) {
      addToast("info", "This pipeline document is read-only")
      return
    }
    if (toolbarDissolveInFlightRef.current) return
    void answer([documentPart()], handleDissolveSubmodel(selectedSubmodelId), {}, {
      inFlight: (flying) => {
        toolbarDissolveInFlightRef.current = flying
      },
    })
  }, [selectedSubmodelId, editingReadOnly, viewStack.length, setSubmodelDialog, addToast, handleDissolveSubmodel])
  const handleToolbarCreateInstance = useCallback(() => {
    if (editingReadOnly) {
      addToast("info", "This pipeline document is read-only")
      return
    }
    const currentSelectedIds = canvasGraph().nodes.filter((n) => n.selected).map((n) => n.id)
    if (currentSelectedIds.length !== 1) {
      addToast("info", "Select exactly one node to create an instance of it")
      return
    }
    void handleCreateInstance(currentSelectedIds[0])
  }, [editingReadOnly, handleCreateInstance, addToast])

  const handleZoomIn = useCallback(() => {
    void zoomIn()
  }, [zoomIn])
  const handleZoomOut = useCallback(() => {
    void zoomOut()
  }, [zoomOut])
  const handleCentre = useCallback(() => {
    void fitView({ padding: 0.15 })
  }, [fitView])
  const handleOpenUtility = useCallback(() => {
    setUtilityOpen(true)
    setSelectedNode(null)
    setLastSelectedId(null)
    lastSelectedKeyRef.current = null
    setPreviewDataRef.current(null)
    setContextMenu(null)
  }, [setUtilityOpen, setSelectedNode, setLastSelectedId, lastSelectedKeyRef, setPreviewDataRef, setContextMenu])
  const handleOpenConstants = useCallback(() => {
    setConstantsOpen(true)
    setSelectedNode(null)
    setLastSelectedId(null)
    lastSelectedKeyRef.current = null
    setPreviewDataRef.current(null)
    setContextMenu(null)
  }, [setConstantsOpen, setSelectedNode, setLastSelectedId, lastSelectedKeyRef, setPreviewDataRef, setContextMenu])
  const handleCloseGit = useCallback(() => {
    setGitOpen(false)
  }, [setGitOpen])
  const handleCloseFiles = useCallback(() => {
    setFilesPlace(null)
  }, [setFilesPlace])
  const handleCloseUtility = useCallback(() => {
    setUtilityOpen(false)
  }, [setUtilityOpen])
  const handleCloseConstants = useCallback(() => {
    setConstantsOpen(false)
  }, [setConstantsOpen])

  // The workbench prices its sample on the document as it is then: the whole pipeline,
  // even while a submodel is open.
  const resolveWorkbenchGraph = useCallback(
    () => preparePipelineRequest(documentRequestScope).graph,
    [],
  )

  // Leaving the pipeline view closes the canvas's floating menus, which render
  // outside the hidden pipeline region.
  useEffect(() => useWorkbenchStore.subscribe((state, previous) => {
    if (previous.activeView !== "pipeline" || state.activeView === "pipeline") return
    setContextMenu(null)
    closeConnectionDropMenu()
  }), [closeConnectionDropMenu])

  // A panel names a node on this canvas (a join its estimate depends on); a
  // missing one is a caller bug, not something to open silently.
  const openCanvasNode = useCallback((nodeId: string) => {
    const node = canvasGraph().nodes.find((candidate) => candidate.id === nodeId)
    if (!node) throw new Error(`Node ${nodeId} is not on the canvas`)
    openNode(node)
  }, [openNode])

  const presentedEdgeJoinCandidateEdgeId = useMemo(
    () => (
      !editingReadOnly && edgeJoinCandidateEdgeId
        && edgesWithTrace.some((edge) => edge.id === edgeJoinCandidateEdgeId)
        ? edgeJoinCandidateEdgeId
        : null
    ),
    [editingReadOnly, edgeJoinCandidateEdgeId, edgesWithTrace],
  )
  const edgesWithEdgeJoinCandidate = useMemo(
    () => withEdgeJoinInsertionCandidate(edgesWithTrace, presentedEdgeJoinCandidateEdgeId),
    [edgesWithTrace, presentedEdgeJoinCandidateEdgeId],
  )

  const handleSwapEdgeJoinInputs = useCallback((nodeId: string) => {
    if (editingReadOnly) return
    const result = swapEdgeJoinInputs({
      nodes: canvasGraph().nodes,
      edges: canvasGraph().edges,
      edgeJoinNodeId: nodeId,
    })
    if (!result.ok) {
      addToast("error", edgeJoinSwapFailureMessages[result.reason])
      return
    }

    const selected = result.nodes.find((node) => node.id === nodeId) ?? null
    pushSnapshot()
    setNodesRaw(result.nodes)
    setEdgesRaw(result.edges)
    setSelectedNode(selected)
    setLastSelectedId(selected?.id ?? null)
    lastSelectedKeyRef.current = selected ? resultKey(selected.id) : null
    clearTrace()
    cancelPreview()
  }, [
    editingReadOnly,
    addToast,
    cancelPreview,
    clearTrace,
    
    lastSelectedKeyRef,
    pushSnapshot,
    setEdgesRaw,
    setLastSelectedId,
    setNodesRaw,
    setSelectedNode,
  ])

  const handleSelectRecoveryElement = useCallback((elementId: string) => {
    const node = canvasGraph().nodes.find((candidate) => candidate.id === elementId)
    if (!node) return
    activateNode(node)
  }, [activateNode])

  const handleNodeSearchSelect = useCallback((nodeId: string) => {
    const node = canvasGraph().nodes.find((candidate) => candidate.id === nodeId) ?? null
    if (!node) return
    activateNode(node)
    centreNode(node.id, NODE_SEARCH_FOCUS_ZOOM)
  }, [activateNode, centreNode])

  // A name violation's nodes: those at the root, and the occurrences of a
  // submodel holding the rest. The first is opened as a click would.
  const handleSelectNameViolation = useCallback((violation: PipelineNameViolation) => {
    const rootIds = new Set(
      violation.parties.filter((party) => party.submodel === null).map((party) => party.node_id),
    )
    const definitions = new Set(
      violation.parties.flatMap((party) => (party.submodel === null ? [] : [party.submodel])),
    )
    const selected = canvasGraph().nodes.filter((node) => (
      rootIds.has(node.id)
      || (node.data?.nodeType === "submodel"
        && definitions.has(String((node.data?.config as Record<string, unknown> | undefined)?.definition_id)))
    ))
    if (selected.length === 0) return
    onNodesChange(canvasGraph().nodes.map((node) => ({
      type: "select" as const,
      id: node.id,
      selected: selected.includes(node),
    })))
    activateNode(selected[0])
  }, [activateNode, onNodesChange])

  // Point the assistant at a failing node: select it alone, as a click would,
  // and open the panel with its preview error on the next message.
  const handleAskAssistantToFix = useCallback((nodeId: string) => {
    onNodesChange(canvasGraph().nodes.map((node) => ({
      type: "select" as const,
      id: node.id,
      selected: node.id === nodeId,
    })))
    askAssistantToFix(nodeId)
  }, [askAssistantToFix, onNodesChange])

  const handleImportAdded = useCallback((importLine: string) => {
    const current = useGraphStore.getState().preamble
    if (current.includes(importLine)) return
    const updated = current ? `${current}\n${importLine}` : importLine
    setPreamble(updated)
  }, [setPreamble])

  const handlePreambleChange = useCallback((value: string) => {
    setPreamble(value)
  }, [setPreamble])

  const handlePanelPreviewRefresh = useCallback(() => {
    if (!activePanelNodeId) return
    const refreshTarget = canvasGraph().nodes.find((node) => node.id === activePanelNodeId)
    if (!refreshTarget) return
    // Refresh means "bring this node up to date". A structured Quote Input's
    // file is re-read and its tables cached again before the preview, and the
    // node's cached data is covered too: a panel that reads no cached data
    // never sees the ask; one that does decides whether anything needs
    // computing, and leaves data that is already current alone.
    refreshPreview(refreshTarget, { rereadSource: true })
    if (activePanelResultKey) refreshNodeDataCache(activePanelResultKey)
  }, [activePanelNodeId, activePanelResultKey, refreshPreview])

  // An Import re-previews the node it re-read only while that node's panel is
  // still open: it belongs to its node, and another node's preview is left alone,
  // as is the same child's in another occurrence of its submodel.
  const refreshTargetRef = useRef({ resultKey: activePanelResultKey, refresh: handlePanelPreviewRefresh })
  useEffect(() => {
    refreshTargetRef.current = { resultKey: activePanelResultKey, refresh: handlePanelPreviewRefresh }
  }, [activePanelResultKey, handlePanelPreviewRefresh])
  const handleImported = useCallback((nodeKey: string) => {
    const target = refreshTargetRef.current
    if (target.resultKey === nodeKey) target.refresh()
  }, [])

  // Stop covers the preview and any work a consumer of the node started for it
  // (a shared data build, an Import). Training and optimiser runs keep their
  // own cancel buttons and are never stopped here.
  const nodeWorkRunning = useNodeWorkRunning(activePanelResultKey)
  const handlePanelStop = useCallback(() => {
    stopPreview()
    if (activePanelResultKey) stopNodeWork(activePanelResultKey)
  }, [activePanelResultKey, stopPreview])
  const previewRun = useMemo<PreviewRun>(
    () => ({ running: previewBusy || nodeWorkRunning, onStop: handlePanelStop }),
    [handlePanelStop, nodeWorkRunning, previewBusy],
  )

  // Ctrl/Cmd+Enter presses the open panel's Refresh — the way to calculate
  // when clicking a node no longer does (manual calculation).
  useEffect(() => {
    if (!pipelineActive) return
    const handler = (e: KeyboardEvent) => {
      if (e.defaultPrevented || !(e.ctrlKey || e.metaKey) || e.key !== "Enter") return
      if (inModalDialog(e.target) || isFormControl(e.target)) return
      e.preventDefault()
      handlePanelPreviewRefresh()
    }
    window.addEventListener("keydown", handler)
    return () => window.removeEventListener("keydown", handler)
  }, [handlePanelPreviewRefresh, pipelineActive])

  // ---------------------------------------------------------------------------
  // Render
  // ---------------------------------------------------------------------------

  if (loading) {
    return (
      <div className="h-full w-full flex items-center justify-center" style={{ background: 'var(--bg-base)' }}>
        <div className="text-sm" style={{ color: 'var(--text-muted)' }}>Loading pipeline...</div>
      </div>
    )
  }

  const submodelsSnapshot = submodels
  const useLiteGraphEffects = shouldUseLiteGraphEffects(nodes.length, edges.length)

  const activeNodeId = activePanelNodeId
  const activePreviewData = previewForActiveNode(previewData, activeNodeId)
  const activeNode = panelGraph.getNode(activeNodeId)
  const dataPreviewContent = (
    <ActiveNodePreview
      documentCanExecute={documentCanExecute}
      activeNodeId={activeNodeId}
      activeNode={activeNode}
      panelNodes={panelGraph.allNodes}
      panelEdges={panelGraph.edges}
      submodels={submodelsSnapshot}
      preamble={preamble}
      previewData={activePreviewData}
      getModellingPreview={getModellingPreview}
      getOptimiserPreview={getOptimiserPreview}
      onCellClick={handleCellClick}
      tracedCell={tracedCell}
      previewNodeFrame={previewNodeFrame}
      onRefresh={handlePanelPreviewRefresh}
      onImported={handleImported}
      run={previewRun}
      onAskAssistantToFix={viewStack.length > 1 ? undefined : handleAskAssistantToFix}
    />
  )
  return (
    <div className="h-full w-full flex flex-col" style={{ background: 'var(--bg-base)' }}>
      {/* Above both views: a git action changed requirements.lock.txt (specs/frontend-git-ui). */}
      {lockNoticeShown && (
        <Suspense fallback={null}>
          <LockNoticeBanner />
        </Suspense>
      )}
      {/* Above both views: CI can make the package lock on a computer without uv. */}
      {ciLockOffered && (
        <Suspense fallback={null}>
          <CiLockOfferBanner />
        </Suspense>
      )}
      {pipelineActive ? (
        <Toolbar
          nodeCount={nodes.length}
          canUndo={canUndo}
          canRedo={canRedo}
          onUndo={undo}
          onRedo={redo}
          onZoomIn={handleZoomIn}
          onZoomOut={handleZoomOut}
          onOpenUtility={handleOpenUtility}
          onOpenConstants={handleOpenConstants}
          submodelAction={selectedSubmodelId === null ? "create" : "dissolve"}
          canRunSubmodelAction={canRunSubmodelAction}
          onSubmodelAction={handleToolbarSubmodelAction}
          canCreateInstance={canCreateInstance}
          onCreateInstance={handleToolbarCreateInstance}
          onCentre={handleCentre}
          onAutoLayout={handleAutoLayout}
          isAutoLayouting={isAutoLayouting}
          onSave={requestSave}
          onSaveCommit={requestCommit}
          wsStatus={wsStatus}
          timings={previewData?.timings}
          memory={previewData?.memory}
          editingDisabled={editingReadOnly}
          sourceSelectionTrusted={documentSourceSelectionTrusted}
        />
      ) : (
        <ErrorBoundary name="WorkbenchToolbar">
          <Suspense fallback={<header role="toolbar" aria-label="Workbench toolbar" className="toolbar" />}>
            <WorkbenchToolbar
              onSave={requestSave}
              onCommit={requestCommit}
              wsStatus={wsStatus}
              editingDisabled={editingReadOnly}
              sourceSelectionTrusted={documentSourceSelectionTrusted}
            />
          </Suspense>
        </ErrorBoundary>
      )}

      {/* The pipeline editor. While the workbench's view shows it stays mounted (live
          sync, the document, undo history) but invisible and inert, and the view covers
          it (specs/workbench). */}
      <div className="flex-1 min-h-0 relative flex flex-col">
      <div
        className={pipelineActive ? "flex-1 min-h-0 flex flex-col" : "flex-1 min-h-0 flex flex-col invisible"}
        inert={pipelineActive ? undefined : true}
        data-testid="pipeline-view"
      >
      {loadError || documentSystemFailure ? (
        // The Git panel still opens beside it: a switch to a branch the open pipeline
        // is not on ends here, and switching back is the way out.
        <div className="flex-1 flex min-h-0">
          <PipelineLoadFailureView detail={loadError ?? documentSystemFailure ?? "Unknown failure"} />
          {gitOpen && (
            <aside aria-label="Version control">
              <ErrorBoundary name="GitPanel">
                <Suspense fallback={null}>
                  <GitPanel onClose={() => setGitOpen(false)} onSave={saveProject} />
                </Suspense>
              </ErrorBoundary>
            </aside>
          )}
        </div>
      ) : documentLoadStatus === "source_only" ? (
        <SourceRecoveryView />
      ) : comparison ? (
        <div className="flex-1 flex min-h-0">
          <main className="flex-1 flex flex-col min-w-0">
            <ErrorBoundary name="ComparisonView">
              <Suspense fallback={null}>
                <ComparisonView
                  key={comparison.sha}
                  comparison={comparison}
                  currentNodes={nodes}
                  currentEdges={edges}
                  onClose={exitComparison}
                  onSelectNode={(p) => {
                    setComparisonInspectState(
                      p ? { comparisonSha: comparison.sha, inspect: p } : null,
                    )
                    setGitOpen(false)
                  }}
                />
              </Suspense>
            </ErrorBoundary>
          </main>
          {/* The sidepane is ALWAYS present in compare mode so the canvases never
              resize as you click around. It shows the read-only config inspector
              while a node is selected, otherwise the version-control panel - which
              anchors the whole compare experience. Clicking blank canvas (or the
              inspector ×) deselects → the VC panel returns. The toolbar commit
              indicator force-opens the VC panel (gitOpen wins), S11. */}
          <aside aria-label="Comparison sidepane">
            <ErrorBoundary name="ComparisonSidepane">
              <Suspense fallback={null}>
                {comparisonInspect && !gitOpen ? (
                  <ComparisonInspector
                    key={comparisonInspect.id}
                    inspect={comparisonInspect}
                    onClose={() => setComparisonInspectState(null)}
                  />
                ) : (
                  <GitPanel onClose={exitComparison} onSave={saveProject} />
                )}
              </Suspense>
            </ErrorBoundary>
          </aside>
        </div>
      ) : (
      <div className="flex-1 flex min-h-0">
        {/* The palette column: the node palette, then the view switcher, which stays
            usable while the palette is read-only (specs/workbench). */}
        <div className="flex flex-col shrink-0 min-h-0">
        <nav
          aria-label="Node palette"
          aria-disabled={editingReadOnly}
          inert={editingReadOnly ? true : undefined}
          className="flex-1 min-h-0"
          style={editingReadOnly ? { opacity: 0.45 } : undefined}
        >
          {paletteOpen ? (
            <ErrorBoundary name="NodePalette">
              <NodePalette
                onCollapse={() => setPaletteOpen(false)}
                existingSingletonTypes={existingSingletonTypes}
              />
            </ErrorBoundary>
          ) : (
            <PaletteRevealStrip onReveal={() => setPaletteOpen(true)} />
          )}
        </nav>
        {workbenchEnabled && (
          <div style={{ background: "var(--chrome)", borderRight: "1px solid var(--chrome-border)" }}>
            <ViewSwitcher compact={!paletteOpen} />
          </div>
        )}
        </div>

        <main className="flex-1 flex flex-col min-w-0">
          <PipelineRecoveryBanner
            onSelectElement={handleSelectRecoveryElement}
            onRemoveConnection={(target) => setPipelineRepairTarget({ ...target, action: "remove_connection" })}
          />
          <NameViolationsBanner onSelectViolation={handleSelectNameViolation} />
          {sessionExpired && (
            <div
              role="alert"
              className="flex items-center gap-2 px-3 py-1.5 text-[12px] font-medium"
              style={{ background: 'var(--danger-soft-strong)', color: 'var(--danger-text)', borderBottom: '1px solid var(--danger-border-strong)' }}
            >
              <span className="flex-1 truncate">Session expired. Reload Haute to reconnect to this server.</span>
              <button
                onClick={reloadSession}
                className="px-2 py-0.5 rounded border border-current opacity-90 hover:opacity-100"
              >
                Reload
              </button>
            </div>
          )}
          {syncBanner && (
            <div className="flex items-center gap-2 px-3 py-1.5 text-[12px] font-medium"
              style={{ background: 'var(--danger-soft-strong)', color: 'var(--danger-text)', borderBottom: '1px solid var(--danger-border-strong)' }}>
              <span className="flex-1 truncate">{syncBanner}</span>
              <button
                onClick={reloadPipelineFile}
                className="px-2 py-0.5 rounded border border-current opacity-90 hover:opacity-100"
              >
                Reload file
              </button>
              <button onClick={() => setSyncBanner(null)} aria-label="Close" className="opacity-60 hover:opacity-100">✕</button>
            </div>
          )}
          <ErrorBoundary name="Canvas">
            <div
              className="flex-1 min-h-0 relative"
              onPointerMove={(event) => { if (!editingReadOnly) onConnectionPointerMove(event) }}
              onPointerLeave={clearEdgeJoinCandidate}
            >
              <BreadcrumbBar viewStack={viewStack} onNavigate={handleBreadcrumbNavigate} />
              <AssistantWorkingPill />
              <EdgeJoinInsertionFeedback candidateEdgeId={presentedEdgeJoinCandidateEdgeId} />
              <ReactFlow
                className={useLiteGraphEffects ? "graph-effects-lite" : undefined}
                nodes={nodesWithStatus}
                edges={edgesWithEdgeJoinCandidate}
                onNodesChange={handleNodesChange}
                onEdgesChange={handleEdgesChange}
                onConnect={editingReadOnly ? undefined : onConnect}
                onConnectStart={editingReadOnly ? undefined : onConnectStart}
                onConnectEnd={editingReadOnly ? undefined : onConnectEnd}
                nodesDraggable={!editingReadOnly}
                nodesConnectable={!editingReadOnly}
                onSelectionChange={onSelectionChange}
                onMoveStart={handleActiveNodeMoveStart}
                onNodeMouseEnter={(_event, node) => setHoveredNodeId(node.id)}
                onNodeMouseLeave={() => setHoveredNodeId(null)}
                onNodeClick={(event, node) => { setHoveredNodeId(null); onNodeClick(event, node) }}
                onNodeContextMenu={editingReadOnly ? undefined : onNodeContextMenu}
                onNodeDoubleClick={(_event, node) => {
                  if (nodeData(node).nodeType === NODE_TYPES.SUBMODEL) {
                    setContextMenu(null)
                    setRenameDialog(null)
                    setSubmodelDialog(null)
                    handleDrillIntoSubmodel(node.id)
                  }
                }}
                onPaneClick={() => { setContextMenu(null); closeConnectionDropMenu(); clearTrace(); setChangeFocus(null); closePanel() }}
                onDrop={editingReadOnly ? undefined : onDrop}
                onDragOver={editingReadOnly ? undefined : onDragOver}
                nodeTypes={nodeTypes}
                panOnDrag={[2]}
                selectionOnDrag
                selectNodesOnDrag
                selectionMode={SelectionMode.Partial}
                selectionKeyCode={null}
                // The app's Delete/Backspace handler (useKeyboardShortcuts) is the one
                // delete: it removes a selection as one undo step and forgets the
                // removed nodes' results. React Flow's own reports the edges and the
                // node as two changes, so two undo steps (FEG-02).
                deleteKeyCode={null}
                panActivationKeyCode={pipelineActive ? undefined : null}
                minZoom={0.1}
                proOptions={proOptions}
                defaultEdgeOptions={defaultEdgeOptions}
                connectionLineStyle={connectionLineStyle}
                connectionMode={ConnectionMode.Loose}
                isValidConnection={isValidConnection}
              >
                <Background variant={BackgroundVariant.Dots} gap={24} size={1} color="rgba(255,255,255,.06)" />
                <InitialViewFit />
                <TraceViewFit traceResult={traceResult} resolveNodeId={resolveTraceNodeId} />
                <ChangeFocusFit />
                <BoxSelectionReset />
              </ReactFlow>
              {connectionDropMenu && !editingReadOnly && (
                <Suspense fallback={null}>
                  <ConnectionDropMenu
                    x={connectionDropMenu.x}
                    y={connectionDropMenu.y}
                    onSelect={createNodeFromConnectionDrop}
                    onClose={closeConnectionDropMenu}
                  />
                </Suspense>
              )}
              {submodelInputMenu && !editingReadOnly && (
                <Suspense fallback={null}>
                  <ConnectionDropMenu
                    x={submodelInputMenu.x}
                    y={submodelInputMenu.y}
                    inputChoices={submodelInputMenu.choices}
                    onSelect={selectSubmodelInput}
                    onClose={closeConnectionDropMenu}
                  />
                </Suspense>
              )}
            </div>
          </ErrorBoundary>

          <ErrorBoundary name="DataPreview">
            {dataPreviewContent}
          </ErrorBoundary>
        </main>

        <NodePropertiesPanel
          gitOpen={gitOpen}
          filesPlace={filesPlace}
          utilityOpen={utilityOpen}
          constantsOpen={constantsOpen}
          assistantOpen={assistantOpen}
          onCloseGit={handleCloseGit}
          onCloseFiles={handleCloseFiles}
          onCloseUtility={handleCloseUtility}
          onCloseConstants={handleCloseConstants}
          onSave={saveProject}
          preamble={preamble}
          onImportAdded={handleImportAdded}
          onPreambleChange={handlePreambleChange}
          isInsideSubmodel={viewStack.length > 1}
          documentReadOnly={documentReadOnly}
          traceResult={traceResult}
          traceState={traceState}
          clearTrace={clearTrace}
          cancelTrace={cancelTrace}
          retryTrace={retryTrace}
          panelGraph={panelGraph}
          submodels={submodelsSnapshot}
          panelNode={editorPanelNode}
          onUpdateNode={handlePanelUpdateNode}
          onRenameNode={onRenameNode}
          onDeleteEdge={editingReadOnly ? undefined : handleDeleteEdge}
          onDeleteSubmodelInputPort={editingReadOnly ? undefined : deleteBoundaryInputPort}
          onSwapEdgeJoinInputs={editingReadOnly ? undefined : handleSwapEdgeJoinInputs}
          editingReadOnly={editingReadOnly && !scopedEditingActive}
          documentEditingReadOnly={documentReadOnly && !scopedEditingActive}
          scopedSave={scopedEditingActive ? handleScopedSave : undefined}
          onRefreshPreview={handlePanelPreviewRefresh}
          selectedNode={selectedNode}
          activePanelNodeId={activePanelNodeId}
          previewData={previewData}
          previewBusy={previewBusy}
          onClosePanel={closePanel}
          onRemoveUnavailableNode={setPipelineRepairTarget}
          onOpenNode={openCanvasNode}
        />
      </div>
      )}
      </div>
      {/* While the view first loads its cover stands in: React Flow shows its nodes
          (inline visibility) through the hidden pipeline region. */}
      {!pipelineActive && (
        <ErrorBoundary name="WorkbenchView">
          <Suspense fallback={<div className="absolute inset-0" style={{ background: "var(--bg-base)" }} />}>
            <WorkbenchView
              onSave={saveProject}
              onSaveShortcut={requestSave}
              isInsideSubmodel={viewStack.length > 1}
              readOnly={documentReadOnly}
              resolveGraph={resolveWorkbenchGraph}
            />
          </Suspense>
        </ErrorBoundary>
      )}
      </div>

      <FlowEditorOverlays
        editingReadOnly={editingReadOnly}
        contextMenu={contextMenu}
        setContextMenu={setContextMenu}
        onDeleteNode={handleDeleteNode}
        onDuplicateNode={handleDuplicateNode}
        onRenameNodeMenu={handleRenameNode}
        onCreateInstance={handleCreateInstance}
        onDissolveSubmodel={handleDissolveSubmodel}
        onGitModalConfirmed={handleGitModalConfirmed}
        onRestoreConfirmed={handleRestoreConfirmed}
        onCreateSubmodel={handleCreateSubmodel}
        onRenameNode={onRenameNode}
        pipelineRepairTarget={pipelineRepairTarget}
        documentSourceFile={documentSourceFile}
        documentSourceRevision={documentSourceRevision}
        onClosePipelineRepair={() => setPipelineRepairTarget(null)}
        onRepairApplied={handleRepairApplied}
        onNodeSearchSelect={handleNodeSearchSelect}
      />

      <QuestionDialog />
      <ErrorBoundary name="Toast">
        <ToastContainer />
      </ErrorBoundary>
    </div>
  )
}

function App() {
  useWindowFileDropGuard()
  return (
    <ReactFlowProvider>
      <BackgroundJobPolling />
      <FlowEditor />
    </ReactFlowProvider>
  )
}

export default App
