import { useEffect } from "react"
import { readEditorDocument } from "../../testSupport/pipelineDocumentFixture"
import { describe, it, expect, vi, afterEach, beforeEach } from "vitest"
import { render, screen, fireEvent, cleanup, within, act, waitFor } from "@testing-library/react"
import NodePanel from "../NodePanel"
import { GraphProvider } from "../GraphContext"
import type { OnUpdateConfigResult, SimpleNode, SimpleEdge } from "../editors/_shared"
import useUIStore from "../../stores/useUIStore"
import type { ExploreColumnStat } from "../../api/types"
import useNodeDataStore from "../../stores/useNodeDataStore"
import useNodeResultsStore from "../../stores/useNodeResultsStore"
import { hashConfig } from "../../utils/configHash"
import { buildNodeDataCacheIdentity } from "../dataPointIdentity"
import useSettingsStore from "../../stores/useSettingsStore"
import useGraphStore from "../../stores/useGraphStore"
import useDocumentStatusStore from "../../stores/useDocumentStatusStore"
import useWorkbenchStore from "../../stores/useWorkbenchStore"
import { makePipelineEditorDocument } from "../../testSupport/pipelineDocumentFixture"
import { adaptPipelineEditorDocument } from "../../types/pipelineDocument"
import { toSimpleEdge, toSimpleNode } from "../../hooks/usePanelGraphContext"
import { applyPreviewResultColumnsToNodes } from "../../hooks/usePipelineAPI"
import { apiInputFrameLabels } from "../../utils/apiInputPorts"
import { buildSubmodelViewGraph } from "../../utils/submodelViewGraph"
import {
  makeIdentifiedNode,
  makeNode as factoryNode,
  makePreviewResponse,
  occurrencePort,
  rootAddresses,
} from "../../test-utils/factories"
import { documentRequestScope } from "../../utils/requestGateway"
import { addressKey, childAddress } from "../../utils/nodeAddress"

const { transformEditorProps, steppedCodePaneProps, edgeJoinEditorProps, exploreCodeEditorProps, explorePivotsConfigProps, bandingEditorProps, dataInputEditorProps, dataOutputEditorProps, submodelPortEditorProps, columnsTabProps, modellingConfigProps, optimiserConfigProps, fetchExplorePivotMembers, fetchRepairOptions, simulatePickerRefetch } = vi.hoisted(() => ({
  transformEditorProps: [] as Record<string, unknown>[],
  steppedCodePaneProps: [] as Record<string, unknown>[],
  edgeJoinEditorProps: [] as Record<string, unknown>[],
  exploreCodeEditorProps: [] as Record<string, unknown>[],
  explorePivotsConfigProps: [] as Record<string, unknown>[],
  bandingEditorProps: [] as Record<string, unknown>[],
  dataInputEditorProps: [] as Record<string, unknown>[],
  dataOutputEditorProps: [] as Record<string, unknown>[],
  submodelPortEditorProps: [] as Record<string, unknown>[],
  columnsTabProps: [] as Record<string, unknown>[],
  modellingConfigProps: [] as Record<string, unknown>[],
  optimiserConfigProps: [] as Record<string, unknown>[],
  fetchExplorePivotMembers: vi.fn(),
  fetchRepairOptions: vi.fn(),
  // When enabled, the ExplorePivotsConfig mock refetches members from a child
  // passive effect keyed on currentConfigHash — the exact timing of the real
  // FilterMemberPicker, which runs BEFORE any NodePanel parent effect.
  simulatePickerRefetch: { enabled: false },
}))

type RepairAsk = { sourceRevision: string; targets: { sourceFile: string; recoveryId: string }[] }

/** The server's dry run: every asked repair admitted, except those refused by recovery id. */
function answerRepairs(refusals: Record<string, { recover?: string; reset?: string }> = {}) {
  const option = (reason?: string) => reason === undefined
    ? { available: true, code: null, reason: null }
    : { available: false, code: "repair_action_unsupported", reason }
  fetchRepairOptions.mockImplementation(async (args: RepairAsk) => ({
    source_revision: args.sourceRevision,
    nodes: args.targets.map((target) => ({
      target_source_file: target.sourceFile,
      target_recovery_id: target.recoveryId,
      recover: option(refusals[target.recoveryId]?.recover),
      reset: option(refusals[target.recoveryId]?.reset),
    })),
  }))
}

/** A repair button once the server's answer has enabled it. */
async function enabledButton(name: string): Promise<HTMLElement> {
  const button = await screen.findByRole("button", { name })
  await waitFor(() => expect(button).toBeEnabled())
  return button
}

vi.mock("../../api/client", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../api/client")>(),
  fetchExplorePivotMembers,
  fetchRepairOptions,
}))

// Mock all editor components — we only care that the right one renders
vi.mock("../LazyNodeEditors", async () => {
  const { InputSourcesBar } = await vi.importActual<typeof import("../editors/_shared")>(
    "../editors/_shared",
  )
  return {
  LazyEditorBoundary: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  PolarsCodePanel: ({ hint }: { hint: React.ReactNode }) => (
    <div data-testid="PolarsCodePanel">
      <span>Polars Code</span>
      <span data-testid="polars-hint">{hint}</span>
      <textarea data-testid="code-editor" />
    </div>
  ),
  SteppedCodePane: (props: Record<string, unknown>) => {
    steppedCodePaneProps.push(props)
    return (
      <div data-testid="SteppedCodePane">
        <span data-testid="polars-hint">{props.codeHint as React.ReactNode}</span>
        <textarea data-testid="code-editor" />
      </div>
    )
  },
  TransformEditor: (props: Record<string, unknown>) => {
    transformEditorProps.push(props)
    return (
      <div data-testid="TransformEditor">
        <InputSourcesBar
          inputSources={props.inputSources as Parameters<typeof InputSourcesBar>[0]["inputSources"]}
          onDeleteInput={props.onDeleteInput as ((edgeId: string) => void) | undefined}
        />
      </div>
    )
  },
  EdgeJoinEditor: (props: Record<string, unknown>) => {
    edgeJoinEditorProps.push(props)
    return <div data-testid="EdgeJoinEditor" />
  },
  ExploreCodeEditor: (props: Record<string, unknown>) => {
    exploreCodeEditorProps.push(props)
    return <div data-testid="ExploreCodeEditor" />
  },
  ExploreOverviewConfig: () => <div data-testid="explore-overview-config" />,
  ExplorePivotsConfig: (props: Record<string, unknown>) => {
    explorePivotsConfigProps.push(props)
    const loadFilterMembers = props.loadFilterMembers as
      | ((field: string, search: string, signal: AbortSignal) => Promise<unknown>)
      | undefined
    useEffect(() => {
      if (!simulatePickerRefetch.enabled || !loadFilterMembers) return
      const controller = new AbortController()
      void loadFilterMembers("premium", "", controller.signal).catch(() => {})
      return () => controller.abort()
    }, [loadFilterMembers])
    return <div data-testid="explore-pivots-config" />
  },
  ExploreChartsConfig: (props: Record<string, unknown>) => {
    return (
      <div data-testid="explore-charts-config">
        <button type="button" onClick={props.onShowPivots as () => void}>Show pivots</button>
      </div>
    )
  },
  ModelScoreEditor: () => <div data-testid="ModelScoreEditor" />,
  BandingEditor: (props: Record<string, unknown>) => {
    bandingEditorProps.push(props)
    return <div data-testid="BandingEditor" data-preview-rows={props.previewRows ? JSON.stringify(props.previewRows) : undefined} />
  },
  RatingStepEditor: (props: Record<string, unknown>) => (
    <div
      data-testid="RatingStepEditor"
      data-node-id={props.nodeId ? String(props.nodeId) : undefined}
      data-section={String(props.section)}
      data-preview-rows={props.previewRows ? JSON.stringify(props.previewRows) : undefined}
      data-upstream-columns={props.upstreamColumns ? JSON.stringify(props.upstreamColumns) : undefined}
    />
  ),
  OutputEditor: () => <div data-testid="OutputEditor" />,
  ExternalFileEditor: () => <div data-testid="ExternalFileEditor" />,
  ApiInputEditor: () => <div data-testid="ApiInputEditor" />,
  WorkbenchInputEditor: () => <div data-testid="WorkbenchInputEditor" />,
  LiveSwitchEditor: () => <div data-testid="LiveSwitchEditor" />,
  DataInputEditor: (props: Record<string, unknown>) => {
    dataInputEditorProps.push(props)
    return <div data-testid="DataInputEditor" />
  },
  DataOutputEditor: (props: Record<string, unknown>) => {
    dataOutputEditorProps.push(props)
    return <div data-testid="DataOutputEditor" />
  },
  ScenarioExpanderEditor: () => <div data-testid="ScenarioExpanderEditor" />,
  OptimiserApplyEditor: () => <div data-testid="OptimiserApplyEditor" />,
  ConstantEditor: () => <div data-testid="ConstantEditor" />,
  SubmodelEditor: () => <div data-testid="SubmodelEditor" />,
  SubmodelPortEditor: (props: Record<string, unknown>) => {
    submodelPortEditorProps.push(props)
    return <div data-testid="SubmodelPortEditor" />
  },
  ColumnsTab: (props: Record<string, unknown>) => {
    columnsTabProps.push(props)
    return <div data-testid="ColumnsTab" />
  },
  ModellingConfig: (props: Record<string, unknown>) => {
    modellingConfigProps.push(props)
    return <div data-testid="ModellingConfig" />
  },
  OptimiserConfig: (props: Record<string, unknown>) => {
    optimiserConfigProps.push(props)
    return <div data-testid="OptimiserConfig" />
  },
  }
})

vi.mock("../editors/shared/PolarsCodePanel", () => ({
  default: ({ hint }: { hint: React.ReactNode }) => (
    <div data-testid="PolarsCodePanel">
      <span>Polars Code</span>
      <span data-testid="polars-hint">{hint}</span>
      <textarea data-testid="code-editor" />
    </div>
  ),
}))

function makeNode(overrides: Partial<SimpleNode> = {}): SimpleNode {
  const candidate = {
    id: "node_1",
    data: {
      label: "My Node",
      description: "",
      nodeType: "polars",
      config: {},
    },
    ...overrides,
  }
  const data = { ...candidate.data }
  if (data.nodeType === "apiInput" || data.nodeType === "workbenchInput") {
    const handles = apiInputFrameLabels(data.config, new Set())
    data._defaultInputName = null
    data._sourceHandleInputNames = Object.fromEntries(handles.map((handle) => [handle, handle]))
  } else if (data.nodeType === "submodelPort") {
    const ports = Array.isArray(data.ports) ? data.ports : []
    data._defaultInputName = null
    data._sourceHandleInputNames = Object.fromEntries(ports.flatMap((port) => (
      typeof port === "object" && port !== null && typeof port.id === "string"
        ? [[port.id, port.id]]
        : []
    )))
  } else if (data.nodeType !== "submodel") {
    data._defaultInputName ??= data.label.replaceAll(" ", "_")
    data._sourceHandleInputNames ??= {}
  }
  return { ...candidate, data }
}

function makeDefinition(
  definitionId: string,
  nodes: SimpleNode[],
  edges: SimpleEdge[] = [],
  overrides: Record<string, unknown> = {},
) {
  return {
    definitionId,
    file: `modules/${definitionId}.py`,
    graph: { nodes, edges },
    inputPorts: [],
    outputPorts: [],
    ...overrides,
  }
}

type RenderPanelOverrides = Partial<Parameters<typeof NodePanel>[0]> & {
  edges?: SimpleEdge[]
  allNodes?: SimpleNode[]
  submodels?: Record<string, unknown>
  preamble?: string
  readOnly?: boolean
}

function renderPanel(overrides: RenderPanelOverrides = {}) {
  const {
    edges = [] as SimpleEdge[],
    allNodes = [] as SimpleNode[],
    submodels,
    preamble,
    ...panelOverrides
  } = overrides
  const props = {
    node: makeNode(),
    onClose: vi.fn(),
    onUpdateNode: vi.fn(() => ({ ok: true as const })),
    onRenameNode: vi.fn(async () => ({ ok: true as const })),
    onDeleteEdge: vi.fn(),
    onSwapEdgeJoinInputs: vi.fn(),
    onRefreshPreview: vi.fn(),
    ...panelOverrides,
  }
  const result = render(
    <GraphProvider requestScope={documentRequestScope} allNodes={allNodes} edges={edges} submodels={submodels} preamble={preamble}>
      <NodePanel {...props} />
    </GraphProvider>,
  )
  return { ...result, props }
}

type Phase3InputSource = {
  sourceNodeId: string
  name: string
  sourceLabel: string
  edgeId: string
  frameUnresolved?: boolean
}

function latestTransformInputSources(): Phase3InputSource[] {
  return transformEditorProps.at(-1)?.inputSources as Phase3InputSource[]
}

function eligibleApiInputTable(label: string) {
  return {
    label,
    emit: true,
    columns: [{ name: "value", selected: true }],
  }
}

/**
 * Put a shared data profile in place for one consumer node, as the node-data
 * store holds it once any consumer of the point has asked for it.
 */
/**
 * The data identity the panel computes for one node, which every read of the
 * shared store is gated on.
 */
function dataIdentity(
  node: SimpleNode,
  allNodes: SimpleNode[],
  edges: SimpleEdge[],
  source = "live",
) {
  return hashConfig({
    graph: buildNodeDataCacheIdentity({ node, allNodes, edges }),
    source,
  })
}

function seedSharedProfile(
  consumerNodeId: string,
  {
    producerNodeId = "source_1",
    source = "live",
    dataVersion = "explore_dataset:current",
    columns = [] as ExploreColumnStat[],
    rowCount = 1,
    columnCount = 1,
    staleProfile = false,
    identity = "identity-the-panel-never-computes",
  } = {},
) {
  const slotKey = `${producerNodeId}||${source}`
  // A stale profile describes a version the point has already moved past.
  const slotVersion = staleProfile ? `${dataVersion}-next` : dataVersion
  useNodeDataStore.setState({
    consumerSlots: { [consumerNodeId]: { slotKey, identity } },
    slots: {
      [slotKey]: {
        slotKey,
        producerLabel: producerNodeId,
        portLabel: null,
        source,
        kind: "node_output",
        reportedState: "current",
        reportedDemand: "all",
        dataVersion: slotVersion,
        rowCount,
        sizeBytes: 128,
        retention: "pinned",
        generation: {
          generation_id: slotVersion,
          columns: "all",
          row_count: rowCount,
          column_count: columnCount,
          size_bytes: 128,
          retention: "pinned",
          fresh: true,
          created_at: 1,
        },
        readsDirectly: false,
        buildEndpoint: null,
        clearEndpoint: null,
        job: null,
        delegatedBuild: null,
      },
    },
    profiles: {
      [slotKey]: {
        dataVersion,
        executionMetrics: null,
        profile: {
          row_count: rowCount,
          column_count: columnCount,
          columns,
          overview_summary: {
            data_quality: {
              issue_count: 0,
              issues: [],
              duplicate_row_count: 0,
              duplicate_ratio: 0,
            },
            categorical_summary: [],
          },
          data_version: dataVersion,
          generated_at: 1,
        },
      },
    },
  })
}

describe("NodePanel", () => {
  beforeEach(() => {
    Object.defineProperty(window, "innerWidth", { value: 1920, writable: true, configurable: true })
    useUIStore.setState({
      nodePanelWidth: 600,
      paletteOpen: true,
      explorePanes: {},
      explorePreviewPanes: {},
      modellingPanes: {},
      optimiserPanes: {},
    })
    useNodeDataStore.getState().reset()
    useDocumentStatusStore.getState().reset()
    useGraphStore.getState().resetForTests()
    // The server admits every repair unless a test says otherwise.
    fetchRepairOptions.mockReset()
    answerRepairs()
    transformEditorProps.length = 0
    edgeJoinEditorProps.length = 0
    exploreCodeEditorProps.length = 0
    explorePivotsConfigProps.length = 0
    bandingEditorProps.length = 0
    dataInputEditorProps.length = 0
    dataOutputEditorProps.length = 0
    submodelPortEditorProps.length = 0
    columnsTabProps.length = 0
    modellingConfigProps.length = 0
    optimiserConfigProps.length = 0
    fetchExplorePivotMembers.mockReset()
    useSettingsStore.setState({ activeSource: "live" })
  })

  afterEach(cleanup)

  it("renders nothing when no node is selected", () => {
    const { container } = renderPanel({ node: null })
    expect(container.innerHTML).toBe("")
  })

  it("renders node label in the header", () => {
    renderPanel()
    expect(screen.getByDisplayValue("My Node")).toBeInTheDocument()
  })

  it("shows attributed recovery diagnostics instead of the normal editor", () => {
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded",
      diagnostics: [{
        diagnostic_id: "node-config-invalid",
        code: "node_config_invalid",
        severity: "error",
        scope: "node",
        message: "Explore pivot value_order is required.",
        element_id: "explore@L12",
        source_file: "rating/main.py",
        source_span: { start_line: 12, start_column: 0, end_line: 20, end_column: 0 },
        remediation: "Add value_order to the authored pivot configuration.",
        incident_id: null,
      }],
    }))
    renderPanel({
      node: makeNode({
        id: "explore@L12",
        data: {
          label: "Explore",
          description: "",
          nodeType: "explore",
          _loadAvailability: "unavailable",
          _loadDiagnosticIds: ["node-config-invalid"],
          _sourceFile: "rating/main.py",
          _sourceSpan: { start_line: 12, start_column: 0, end_line: 20, end_column: 0 },
          _configReference: "config/explore/explore.json",
        },
      }),
    })

    expect(screen.getByTestId("node-recovery-diagnostics")).toHaveTextContent(
      "Explore pivot value_order is required.",
    )
    expect(screen.getByTestId("node-recovery-diagnostics")).toHaveTextContent("rating/main.py:12")
    expect(screen.getByTestId("node-recovery-diagnostics")).toHaveTextContent(
      "config/explore/explore.json",
    )
    expect(screen.getByTestId("node-panel-readonly")).toBeInTheDocument()
    expect(screen.queryByTestId("TransformEditor")).not.toBeInTheDocument()
  })

  it.each(["instance", "polars"])("removed node reuse form %s shows its diagnostic and removal only", async (decorator) => {
    const message = 'Removed node-level instance: use modules/<name>.py and pipeline.submodel(<name>.submodel, "<original>").'
    answerRepairs({ copy: { recover: message, reset: message } })
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded", capabilities: { can_repair: true },
      diagnostics: [{ diagnostic_id: "removed", code: "node_instance_removed", severity: "error", scope: "node", message,
        element_id: "copy", source_file: "main.py", source_span: null, remediation: message, incident_id: null }],
    }))
    const onRemoveUnavailableNode = vi.fn()
    renderPanel({ onRemoveUnavailableNode, node: makeNode({ data: {
      label: "copy", description: "", nodeType: "polars", config: {}, _authoredDecorator: decorator,
      _loadAvailability: "unavailable", _loadDiagnosticIds: ["removed"], _sourceFile: "main.py", _recoveryId: "copy",
    } }) })
    expect(await screen.findByTestId("node-repair-refusals")).toHaveTextContent(
      `Recover settings and Reset node aren't available: ${message}`,
    )
    expect(screen.getByTestId("node-recovery-diagnostics")).toHaveTextContent(message)
    expect(screen.queryByRole("button", { name: "Recover settings" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Reset node" })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Remove unavailable node" }))
    expect(onRemoveUnavailableNode).toHaveBeenCalledWith({ sourceFile: "main.py", recoveryId: "copy" })
  })

  it("a misnamed request node shows its rename and removal only", async () => {
    const message = "A Quote Input is always named 'quote_input', since a pipeline holds one; rename 'quote_input_1' to 'quote_input', and each connect() that names it."
    answerRepairs({ quote_input_1: { recover: message, reset: message } })
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded", capabilities: { can_repair: true },
      diagnostics: [{ diagnostic_id: "misnamed", code: "node_name_invalid", severity: "error", scope: "node", message,
        element_id: "quote_input_1", source_file: "main.py", source_span: null, remediation: null, incident_id: null }],
    }))
    const onRemoveUnavailableNode = vi.fn()
    renderPanel({ onRemoveUnavailableNode, node: makeNode({ data: {
      label: "quote_input_1", description: "", nodeType: "apiInput", config: {},
      _loadAvailability: "unavailable", _loadDiagnosticIds: ["misnamed"], _sourceFile: "main.py", _recoveryId: "quote_input_1",
    } }) })
    expect(await screen.findByTestId("node-repair-refusals")).toHaveTextContent(
      `Recover settings and Reset node aren't available: ${message}`,
    )
    expect(screen.queryByRole("button", { name: "Recover settings" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Reset node" })).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Remove unavailable node" })).toBeInTheDocument()
  })

  it("offers remove only for an unavailable recoverable node", () => {
    const onRemoveUnavailableNode = vi.fn()
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded",
      capabilities: { can_repair: true },
    }))
    renderPanel({
      onRemoveUnavailableNode,
      node: makeNode({ data: {
        label: "Broken", description: "", nodeType: "explore", _loadAvailability: "unavailable",
        _sourceFile: "main.py", _recoveryId: "broken@10",
      } }),
    })
    fireEvent.click(screen.getByRole("button", { name: "Remove unavailable node" }))
    expect(onRemoveUnavailableNode).toHaveBeenCalledWith({ sourceFile: "main.py", recoveryId: "broken@10" })
  })

  it("does not offer remove for an unavailable node without repair capability", () => {
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded",
      capabilities: { can_repair: false },
    }))
    renderPanel({ node: makeNode({ data: {
      label: "Unavailable", description: "", nodeType: "explore", _loadAvailability: "unavailable",
      _sourceFile: "main.py", _recoveryId: "unavailable@10",
    } }) })
    expect(screen.queryByRole("button", { name: "Remove unavailable node" })).not.toBeInTheDocument()
    expect(fetchRepairOptions).not.toHaveBeenCalled()
  })

  it("does not offer remove for a blocked node even with repair capability", () => {
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded",
      capabilities: { can_repair: true },
    }))
    renderPanel({ node: makeNode({ data: {
      label: "Blocked", description: "", nodeType: "explore", _loadAvailability: "blocked",
      _sourceFile: "main.py", _recoveryId: "blocked@10",
    } }) })
    expect(screen.queryByRole("button", { name: "Remove unavailable node" })).not.toBeInTheDocument()
  })

  it("offers no migration for unavailable submodels and reset for known ordinary nodes only", async () => {
    const onRemoveUnavailableNode = vi.fn()
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({ load_status: "degraded", capabilities: { can_repair: true } }))
    const { unmount } = renderPanel({ onRemoveUnavailableNode, node: makeNode({ data: { label: "Inputs", description: "", nodeType: "submodel", _loadAvailability: "unavailable", _sourceFile: "main.py", _recoveryId: "inputs@1" } }) })
    expect(screen.queryByRole("button", { name: "Update to current format" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Reset node" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Recover settings" })).not.toBeInTheDocument()
    // A submodel has no settings of its own to rebuild, so nothing is asked about it.
    expect(fetchRepairOptions).not.toHaveBeenCalled()
    unmount()
    onRemoveUnavailableNode.mockClear()
    renderPanel({ onRemoveUnavailableNode, node: makeNode({ data: { label: "Broken", description: "", nodeType: "polars", _loadAvailability: "unavailable", _sourceFile: "main.py", _recoveryId: "broken@1" } }) })
    const resetButton = await enabledButton("Reset node")
    fireEvent.click(resetButton)
    expect(onRemoveUnavailableNode).toHaveBeenCalledTimes(1)
    expect(onRemoveUnavailableNode).toHaveBeenCalledWith({ sourceFile: "main.py", recoveryId: "broken@1", action: "reset" })
  })

  describe("an unavailable submodel lists its own unavailable nodes", () => {
    const innerNode = (id: string, nodeType: string, availability: string, extra: Record<string, unknown> = {}) => ({
      id,
      position: { x: 0, y: 0 },
      data: {
        label: id,
        description: "",
        nodeType,
        config: {},
        _loadAvailability: availability,
        _sourceFile: "rating/modules/data_inputs.py",
        _recoveryId: id,
        ...extra,
      },
    })
    const definition = (nodes: ReturnType<typeof innerNode>[]) => ({
      "modules/data_inputs.py": {
        definitionId: "modules/data_inputs.py",
        file: "modules/data_inputs.py",
        graph: { nodes, edges: [] },
        inputPorts: [],
        outputPorts: [{ name: "source_switch", source: { nodeId: "source_switch", handleId: null } }],
      },
    })
    const card = makeNode({
      id: "data_inputs",
      data: {
        label: "data_inputs",
        description: "",
        nodeType: "submodel",
        config: { definition_id: "modules/data_inputs.py", alias: "data_inputs" },
        _loadAvailability: "unavailable",
        _sourceFile: "rating/main.py",
        _recoveryId: "data_inputs",
      },
    })
    const orderDiagnostic = {
      diagnostic_id: "claim-join-order",
      code: "node_config_invalid",
      severity: "error" as const,
      scope: "node" as const,
      message: "Edge Join 'claim_join' does not state its joined rows' order.",
      element_id: "claim_join",
      source_file: "rating/modules/data_inputs.py",
      source_span: null,
      remediation: null,
      incident_id: null,
    }
    const loadSubmodelDocument = (fixture: Parameters<typeof makePipelineEditorDocument>[0] = {}) => {
      useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
        load_status: "degraded",
        capabilities: { can_repair: true },
        source_file: "rating/main.py",
        source_revision: "revision-1",
        ...fixture,
      }))
    }
    const joinReset = "An Edge Join cannot be reset: a new join has no keys to write. Recover its settings, which keeps its keys, or remove it."

    it("recovers, resets or removes each one by its own identity in the submodel's file", async () => {
      answerRepairs({ claim_join: { reset: joinReset } })
      loadSubmodelDocument({ diagnostics: [orderDiagnostic] })
      const onRemoveUnavailableNode = vi.fn()
      renderPanel({
        onRemoveUnavailableNode,
        node: card,
        submodels: definition([
          innerNode("claims", "polars", "ready"),
          innerNode("claim_join", "edgeJoin", "unavailable", { _loadDiagnosticIds: ["claim-join-order"] }),
          innerNode("banded", "banding", "unavailable"),
          innerNode("source_switch", "liveSwitch", "blocked"),
        ]),
      })

      // One question names every node the inspector can rebuild, and never the submodel itself.
      expect(fetchRepairOptions).toHaveBeenCalledTimes(1)
      expect(fetchRepairOptions).toHaveBeenCalledWith({
        sourceFile: "rating/main.py",
        sourceRevision: "revision-1",
        targets: [
          { sourceFile: "rating/modules/data_inputs.py", recoveryId: "claim_join" },
          { sourceFile: "rating/modules/data_inputs.py", recoveryId: "banded" },
        ],
      }, expect.anything())
      const listed = within(screen.getByRole("region", { name: "Unavailable nodes in this submodel" }))
      const [join, banded] = listed.getAllByRole("listitem")
      expect(listed.getAllByRole("listitem")).toHaveLength(2)
      expect(join).toHaveTextContent("claim_join")
      expect(join).toHaveTextContent(orderDiagnostic.message)
      fireEvent.click(await enabledButton("Recover settings for claim_join"))
      // The server refuses the join's reset: a new Edge Join has no keys to write.
      expect(within(join).queryByRole("button", { name: "Reset node claim_join" })).not.toBeInTheDocument()
      expect(join).toHaveTextContent(`Reset node isn't available: ${joinReset}`)
      fireEvent.click(within(join).getByRole("button", { name: "Remove node claim_join" }))
      fireEvent.click(within(banded).getByRole("button", { name: "Reset node banded" }))
      expect(onRemoveUnavailableNode.mock.calls).toEqual([
        [{ sourceFile: "rating/modules/data_inputs.py", recoveryId: "claim_join", action: "recover" }],
        [{ sourceFile: "rating/modules/data_inputs.py", recoveryId: "claim_join" }],
        [{ sourceFile: "rating/modules/data_inputs.py", recoveryId: "banded", action: "reset" }],
      ])
      // The submodel itself is still only removed, never rebuilt.
      expect(screen.queryByRole("button", { name: "Recover settings" })).not.toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Remove unavailable node" })).toBeInTheDocument()
    })

    it("holds each node's repairs until answered, and asks again when the revision changes", async () => {
      fetchRepairOptions.mockImplementationOnce(() => new Promise<never>(() => {}))
      loadSubmodelDocument()
      renderPanel({
        onRemoveUnavailableNode: vi.fn(),
        node: card,
        submodels: definition([innerNode("banded", "banding", "unavailable")]),
      })
      const listed = within(screen.getByRole("region", { name: "Unavailable nodes in this submodel" }))
      expect(listed.getByRole("button", { name: "Recover settings for banded" })).toBeDisabled()
      expect(listed.getByRole("button", { name: "Reset node banded" })).toBeDisabled()
      expect(listed.getByRole("button", { name: "Remove node banded" })).toBeEnabled()

      answerRepairs({ banded: { recover: "Its bands no longer parse." } })
      act(() => loadSubmodelDocument({ source_revision: "revision-2" }))
      expect(await enabledButton("Reset node banded")).toBeInTheDocument()
      expect(fetchRepairOptions).toHaveBeenLastCalledWith(
        expect.objectContaining({ sourceRevision: "revision-2" }), expect.anything(),
      )
      expect(listed.queryByRole("button", { name: "Recover settings for banded" })).not.toBeInTheDocument()
      expect(listed.getByRole("listitem")).toHaveTextContent("Recover settings isn't available: Its bands no longer parse.")
    })

    it("only removes a node recovery cannot rebuild, and offers nothing without repair capability", async () => {
      const removed = "Removed node-level reuse form."
      answerRepairs({ copied: { recover: removed, reset: removed } })
      loadSubmodelDocument({
        diagnostics: [{ ...orderDiagnostic, diagnostic_id: "removed-copy", code: "node_instance_removed", element_id: "copied", message: removed }],
      })
      const onRemoveUnavailableNode = vi.fn()
      const { unmount } = renderPanel({
        onRemoveUnavailableNode,
        node: card,
        submodels: definition([
          innerNode("copied", "polars", "unavailable", { _loadDiagnosticIds: ["removed-copy"] }),
          innerNode("legacy", "removedDecorator", "unavailable"),
        ]),
      })
      const listed = within(screen.getByRole("region", { name: "Unavailable nodes in this submodel" }))
      expect(listed.getAllByRole("listitem")).toHaveLength(2)
      expect(await listed.findByTestId("node-repair-refusals")).toHaveTextContent(
        `Recover settings and Reset node aren't available: ${removed}`,
      )
      expect(listed.getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual([
        "Remove node copied",
        "Remove node legacy",
      ])
      fireEvent.click(listed.getByRole("button", { name: "Remove node legacy" }))
      expect(onRemoveUnavailableNode).toHaveBeenCalledWith({
        sourceFile: "rating/modules/data_inputs.py",
        recoveryId: "legacy",
      })
      unmount()

      fetchRepairOptions.mockClear()
      loadSubmodelDocument({ capabilities: { can_repair: false } })
      renderPanel({
        onRemoveUnavailableNode: vi.fn(),
        node: card,
        submodels: definition([innerNode("claim_join", "edgeJoin", "unavailable")]),
      })
      const unrepairable = within(screen.getByRole("region", { name: "Unavailable nodes in this submodel" }))
      expect(unrepairable.getByRole("listitem")).toHaveTextContent("claim_join")
      expect(unrepairable.queryByRole("button")).not.toBeInTheDocument()
      expect(fetchRepairOptions).not.toHaveBeenCalled()
    })
  })

  it("recovers an unavailable Edge Join but never resets it: a new join has no keys to write", async () => {
    const refusal = "An Edge Join cannot be reset: a new join has no keys to write."
    answerRepairs({ "joined@3": { reset: refusal } })
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded",
      capabilities: { can_repair: true },
    }))
    renderPanel({
      onRemoveUnavailableNode: vi.fn(),
      node: makeNode({ data: {
        label: "joined", description: "", nodeType: "edgeJoin", _loadAvailability: "unavailable",
        _sourceFile: "main.py", _recoveryId: "joined@3",
      } }),
    })
    expect(await enabledButton("Recover settings")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Reset node" })).not.toBeInTheDocument()
    expect(screen.getByTestId("node-repair-refusals")).toHaveTextContent(`Reset node isn't available: ${refusal}`)
    expect(screen.getByRole("button", { name: "Remove unavailable node" })).toBeInTheDocument()
  })

  it("only removes a node whose connections are wrong: rebuilding its settings cannot mend them", async () => {
    const message = "Explore nodes must have exactly one incoming edge."
    answerRepairs({ "look@3": { recover: message, reset: message } })
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded",
      capabilities: { can_repair: true },
      diagnostics: [{
        diagnostic_id: "explore-topology",
        code: "node_topology_invalid",
        severity: "error",
        scope: "node",
        message,
        element_id: "look@3",
        source_file: "main.py",
        source_span: null,
        remediation: null,
        incident_id: null,
      }],
    }))
    renderPanel({
      onRemoveUnavailableNode: vi.fn(),
      node: makeNode({ data: {
        label: "look", description: "", nodeType: "explore", _loadAvailability: "unavailable",
        _loadDiagnosticIds: ["explore-topology"], _sourceFile: "main.py", _recoveryId: "look@3",
      } }),
    })
    expect(await screen.findByTestId("node-repair-refusals")).toHaveTextContent(
      `Recover settings and Reset node aren't available: ${message}`,
    )
    expect(screen.queryByRole("button", { name: "Recover settings" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Reset node" })).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Remove unavailable node" })).toBeInTheDocument()
  })

  it("recovers settings for an unavailable known polars node as the primary action", async () => {
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded",
      capabilities: { can_repair: true },
    }))
    const onRemoveUnavailableNode = vi.fn()
    const { props } = renderPanel({
      onRemoveUnavailableNode,
      node: makeNode({
        id: "child_polars_id",
        data: {
          label: "Child Polars Label",
          description: "",
          nodeType: "polars",
          _loadAvailability: "unavailable",
          _sourceFile: "modules/child.py",
          _recoveryId: "authored@7",
        },
      }),
    })

    fireEvent.click(await enabledButton("Recover settings"))
    expect(onRemoveUnavailableNode).toHaveBeenCalledTimes(1)
    expect(onRemoveUnavailableNode).toHaveBeenCalledWith({
      sourceFile: "modules/child.py",
      recoveryId: "authored@7",
      action: "recover",
    })
    expect(props.onUpdateNode).not.toHaveBeenCalled()
  })

  describe("the server's dry run decides which repairs show", () => {
    const pending = () => new Promise<never>(() => {})
    const loadBroken = (revision = "revision-7") => {
      useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
        load_status: "degraded", capabilities: { can_repair: true },
        source_file: "main.py", source_revision: revision,
      }))
    }
    const brokenNode = () => makeNode({ data: {
      label: "source", description: "", nodeType: "dataInput", _loadAvailability: "unavailable",
      _sourceFile: "main.py", _recoveryId: "source",
    } })

    it("asks for the node at the document's revision, and holds both buttons until answered", () => {
      fetchRepairOptions.mockImplementation(pending)
      loadBroken()
      renderPanel({ onRemoveUnavailableNode: vi.fn(), node: brokenNode() })
      expect(fetchRepairOptions).toHaveBeenCalledWith({
        sourceFile: "main.py", sourceRevision: "revision-7", targets: [{ sourceFile: "main.py", recoveryId: "source" }],
      }, expect.anything())
      expect(screen.getByRole("button", { name: "Recover settings" })).toBeDisabled()
      expect(screen.getByRole("button", { name: "Reset node" })).toBeDisabled()
      expect(screen.getByRole("button", { name: "Remove unavailable node" })).toBeEnabled()
    })

    it("withholds a refused repair and says why, keeping the one it admits", async () => {
      const reason = "Node 'source' (dataInput) uses the camelCase keys Haute wrote before its keys were snake_case: 'inputType' is now 'input_type'."
      answerRepairs({ source: { recover: reason } })
      loadBroken()
      const onRemoveUnavailableNode = vi.fn()
      renderPanel({ onRemoveUnavailableNode, node: brokenNode() })
      expect(await screen.findByTestId("node-repair-refusals")).toHaveTextContent(`Recover settings isn't available: ${reason}`)
      expect(screen.queryByRole("button", { name: "Recover settings" })).not.toBeInTheDocument()
      fireEvent.click(await enabledButton("Reset node"))
      expect(onRemoveUnavailableNode).toHaveBeenCalledWith({ sourceFile: "main.py", recoveryId: "source", action: "reset" })
    })

    it("names one shared reason once for both repairs", async () => {
      const reason = "A Quote Input is always named 'quote_input', since a pipeline holds one."
      answerRepairs({ source: { recover: reason, reset: reason } })
      loadBroken()
      renderPanel({ onRemoveUnavailableNode: vi.fn(), node: brokenNode() })
      expect(await screen.findByTestId("node-repair-refusals")).toHaveTextContent(
        `Recover settings and Reset node aren't available: ${reason}`,
      )
      expect(screen.queryByRole("button", { name: "Recover settings" })).not.toBeInTheDocument()
      expect(screen.queryByRole("button", { name: "Reset node" })).not.toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Remove unavailable node" })).toBeEnabled()
    })

    it("admits nothing when the question fails, says why, and asks again on request", async () => {
      fetchRepairOptions.mockRejectedValueOnce(new Error("offline"))
      loadBroken()
      renderPanel({ onRemoveUnavailableNode: vi.fn(), node: brokenNode() })
      expect(await screen.findByTestId("node-repair-refusals")).toHaveTextContent(
        "Recover settings and Reset node couldn't be checked: offline",
      )
      expect(screen.getByRole("button", { name: "Recover settings" })).toBeDisabled()
      expect(screen.getByRole("button", { name: "Reset node" })).toBeDisabled()
      expect(screen.getByRole("button", { name: "Remove unavailable node" })).toBeEnabled()

      fireEvent.click(screen.getByRole("button", { name: "Check again" }))
      expect(await enabledButton("Recover settings")).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Reset node" })).toBeEnabled()
      expect(fetchRepairOptions).toHaveBeenCalledTimes(2)
      expect(screen.queryByTestId("node-repair-refusals")).not.toBeInTheDocument()
    })

    it("asks again when the document's revision changes, offering only what the new answer admits", async () => {
      loadBroken()
      renderPanel({ onRemoveUnavailableNode: vi.fn(), node: brokenNode() })
      expect(await enabledButton("Recover settings")).toBeInTheDocument()

      answerRepairs({ source: { recover: "Its settings changed." } })
      act(() => loadBroken("revision-8"))
      expect(await screen.findByTestId("node-repair-refusals")).toHaveTextContent("Recover settings isn't available: Its settings changed.")
      expect(screen.queryByRole("button", { name: "Recover settings" })).not.toBeInTheDocument()
      expect(fetchRepairOptions).toHaveBeenLastCalledWith(
        expect.objectContaining({ sourceRevision: "revision-8" }), expect.anything(),
      )
    })
  })

  it.each(["ready", "blocked"] as const)(
    "offers no recover action for a %s node",
    (availability) => {
      if (availability !== "ready") {
        useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
          load_status: "degraded",
          capabilities: { can_repair: true },
        }))
      }
      renderPanel({
        onRemoveUnavailableNode: vi.fn(),
        node: makeNode({
          id: "child_polars_id",
          data: {
            label: "Child Polars Label",
            description: "",
            nodeType: "polars",
            _loadAvailability: availability,
            _sourceFile: "modules/child.py",
            _recoveryId: "authored@7",
          },
        }),
      })
      expect(screen.queryByRole("button", { name: "Recover settings" })).not.toBeInTheDocument()
    },
  )

  it.each([
    {
      scenario: "sourceFile missing",
      sourceFile: undefined,
      recoveryId: "authored@7",
      hasCallback: true,
    },
    {
      scenario: "recoveryId missing",
      sourceFile: "modules/child.py",
      recoveryId: undefined,
      hasCallback: true,
    },
    {
      scenario: "callback missing",
      sourceFile: "modules/child.py",
      recoveryId: "authored@7",
      hasCallback: false,
    },
  ])("does not offer recovery button for ready node when $scenario", ({ sourceFile, recoveryId, hasCallback }) => {
    const onRemoveUnavailableNode = hasCallback ? vi.fn() : undefined
    renderPanel({
      onRemoveUnavailableNode,
      node: makeNode({
        id: "child_polars_id",
        data: {
          label: "Child Polars Label",
          description: "",
          nodeType: "polars",
          _loadAvailability: "ready",
          _sourceFile: sourceFile,
          _recoveryId: recoveryId,
        },
      }),
    })
    expect(screen.queryByRole("button", { name: "Recover settings" })).not.toBeInTheDocument()
  })

  it("inspects a ready degraded sibling without mounting its normal editor", () => {
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded",
    }))
    renderPanel({
      readOnly: true,
      documentReadOnly: true,
      node: makeNode({
        id: "input_1",
        data: {
          label: "Claims input",
          description: "",
          nodeType: "dataInput",
          config: { format: "parquet", path: "data/claims.parquet" },
          _loadAvailability: "ready",
        },
      }),
    })

    expect(screen.getByTestId("node-document-readonly-inspector")).toHaveTextContent(
      "data/claims.parquet",
    )
    expect(screen.queryByTestId("DataInputEditor")).not.toBeInTheDocument()
  })

  it("names the change on disk, not load diagnostics, when that is what holds the document", () => {
    // A ready document the canvas is out of step with: its file changed under unsaved edits.
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument(), false)
    renderPanel({
      readOnly: true,
      documentReadOnly: true,
      node: makeNode({ id: "enriched", data: { label: "enriched", description: "", nodeType: "polars", config: {} } }),
    })

    const inspector = screen.getByTestId("node-document-readonly-inspector")
    expect(inspector).toHaveTextContent("Pipeline changed on disk while you have unsaved changes.")
    expect(inspector).not.toHaveTextContent("diagnostics")
  })

  it("close button, the side panels' shared red Close, calls onClose", () => {
    const { props } = renderPanel()
    const closeBtn = screen.getByTitle("Close")
    expect(closeBtn).toHaveClass("side-panel-close")
    expect(closeBtn).toHaveAttribute("data-testid", "node-panel-close")
    fireEvent.click(closeBtn)
    expect(props.onClose).toHaveBeenCalledOnce()
  })

  it("label input resolves a rename without using the config updater", async () => {
    const { props } = renderPanel()
    const input = screen.getByDisplayValue("My Node")
    fireEvent.change(input, { target: { value: "Renamed" } })
    // Commit-on-blur (undo-atomicity): typing buffers locally.
    expect(props.onRenameNode).not.toHaveBeenCalled()
    fireEvent.blur(input)
    await act(async () => {})
    expect(props.onRenameNode).toHaveBeenCalledWith("node_1", "Renamed")
    expect(props.onUpdateNode).not.toHaveBeenCalled()
  })

  it("does not publish a rename failure into a replacement node session", async () => {
    let resolveRename!: (result: OnUpdateConfigResult) => void
    const onRenameNode = vi.fn(() => new Promise<OnUpdateConfigResult>((resolve) => {
      resolveRename = resolve
    }))
    const firstNode = makeNode({
      id: "first",
      data: { label: "First", description: "", nodeType: "polars", config: {} },
    })
    const secondNode = makeNode({
      id: "second",
      data: { label: "Second", description: "", nodeType: "polars", config: {} },
    })
    const { props, rerender } = renderPanel({ node: firstNode, onRenameNode })

    const firstInput = screen.getByDisplayValue("First")
    fireEvent.change(firstInput, { target: { value: "Renamed First" } })
    fireEvent.blur(firstInput)
    await act(async () => {
      await Promise.resolve()
    })
    expect(onRenameNode).toHaveBeenCalledWith("first", "Renamed First")

    rerender(
      <GraphProvider requestScope={documentRequestScope} allNodes={[]} edges={[]}>
        <NodePanel {...props} node={secondNode} />
      </GraphProvider>,
    )
    expect(screen.getByDisplayValue("Second")).toBeEnabled()

    await act(async () => {
      resolveRename({ ok: false, error: "stale first-node failure" })
    })
    expect(screen.queryByText("stale first-node failure")).not.toBeInTheDocument()
    expect(screen.getByDisplayValue("Second")).toBeEnabled()
  })

  it("makes a drilled instance label and data-input config read-only", () => {
    const onUpdateNode = vi.fn(() => ({ ok: true as const }))
    renderPanel({
      readOnly: true,
      onUpdateNode,
      node: makeNode({
        id: "input_1",
        data: {
          label: "Claims input",
          description: "",
          nodeType: "dataInput",
          config: { format: "parquet", path: "data/claims.parquet" },
        },
      }),
    })

    expect(screen.getByDisplayValue("Claims input")).toBeDisabled()
    expect(screen.getByTestId("node-panel-editor")).toHaveAttribute("inert")
    const onUpdate = dataInputEditorProps.at(-1)?.onUpdate as (
      key: string,
      value: unknown,
    ) => { ok: boolean; error?: string }
    expect(onUpdate("path", "data/other.parquet")).toEqual({
      ok: false,
      error: "This submodel instance is read-only.",
    })
    const onReplaceConfig = dataInputEditorProps.at(-1)?.onReplaceConfig as (
      config: Record<string, unknown>,
    ) => { ok: boolean; error?: string }
    expect(onReplaceConfig({ format: "csv" })).toEqual({
      ok: false,
      error: "This submodel instance is read-only.",
    })
    expect(onUpdateNode).not.toHaveBeenCalled()
  })

  it("clears cached result columns when config changes", () => {
    const node = makeNode({
      data: {
        label: "Transform",
        description: "",
        nodeType: "polars",
        config: { code: "old" },
        _columns: [{ name: "old_output", dtype: "f64" }],
        _availableColumns: [{ name: "old_output", dtype: "f64" }],
        _schemaWarnings: [{ column: "old_output", status: "stale" }],
        _notes: ["An earlier preview's note"],
      },
    })
    const onUpdateNode = vi.fn((_nodeId: string, _data: Record<string, unknown>) => ({ ok: true as const }))
    renderPanel({ node, onUpdateNode })
    const onUpdate = transformEditorProps.at(-1)?.onUpdate as (key: string, value: unknown) => void

    onUpdate("code", "new")

    const updatedData = onUpdateNode.mock.calls.at(-1)?.[1] as Record<string, unknown>
    expect(updatedData.config).toEqual({ code: "new" })
    expect(updatedData._columns).toBeUndefined()
    expect(updatedData._availableColumns).toBeUndefined()
    expect(updatedData._schemaWarnings).toBeUndefined()
    expect(updatedData._notes).toBeUndefined()
  })

  it("shows the notes the node's last preview gave", () => {
    const note = "Scored as a full policy term: the input has no 'exposure' column."
    renderPanel({
      node: makeNode({
        data: { label: "Score", description: "", nodeType: "polars", config: {}, _notes: [note] },
      }),
    })

    expect(screen.getByTestId("node-notes")).toHaveTextContent(note)
  })

  it.each([
    ["an ordinary checkbox selection", ["quote_id"]],
    ["All", []],
  ])(
    "retains the pre-filter schema when %s updates selected_columns",
    (_action, selectedColumns) => {
      const availableColumns = [
        { name: "quote_id", dtype: "String" },
        { name: "premium", dtype: "Float64" },
      ]
      const node = makeNode({
        data: {
          label: "Transform",
          description: "",
          nodeType: "polars",
          config: {},
          _columns: availableColumns,
          _availableColumns: availableColumns,
          _schemaWarnings: [],
        },
      })
      const onUpdateNode = vi.fn(
        (_nodeId: string, _data: Record<string, unknown>) => ({ ok: true as const }),
      )
      renderPanel({ node, onUpdateNode })
      fireEvent.click(screen.getByRole("button", { name: /^columns$/i }))
      const onUpdate = columnsTabProps.at(-1)?.onUpdate as (
        key: string,
        value: unknown,
      ) => void

      onUpdate("selected_columns", selectedColumns)

      const updatedData = onUpdateNode.mock.calls.at(-1)?.[1] as Record<string, unknown>
      expect(updatedData.config).toEqual({ selected_columns: selectedColumns })
      expect(updatedData._availableColumns).toEqual(availableColumns)
      expect(updatedData._columns).toBeUndefined()
    },
  )

  it("renders TransformEditor for transform nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "T", description: "", nodeType: "polars", config: {} } }) })
    expect(screen.getByTestId("TransformEditor")).toBeInTheDocument()
  })

  it("renders EdgeJoinEditor for edgeJoin nodes", () => {
    const onSwapEdgeJoinInputs = vi.fn()
    renderPanel({
      node: makeNode({
        id: "edge_join_1",
        data: {
          label: "Edge Join",
          description: "",
          nodeType: "edgeJoin",
          config: { how: "left", on: ["policy_id"] },
        },
      }),
      onSwapEdgeJoinInputs,
    })

    expect(screen.getByTestId("EdgeJoinEditor")).toBeInTheDocument()
    expect(edgeJoinEditorProps.at(-1)).toMatchObject({
      nodeId: "edge_join_1",
      config: { how: "left", on: ["policy_id"] },
    })
    const onSwapInputs = edgeJoinEditorProps.at(-1)?.onSwapInputs as (() => void) | undefined
    expect(onSwapInputs).toBeTypeOf("function")

    onSwapInputs?.()

    expect(onSwapEdgeJoinInputs).toHaveBeenCalledWith("edge_join_1")
  })

  it("shows standard Config and Columns panes for edgeJoin nodes", () => {
    renderPanel({
      node: makeNode({
        id: "edge_join_1",
        data: {
          label: "Edge Join",
          description: "",
          nodeType: "edgeJoin",
          config: { how: "left", on: ["policy_id"] },
          _columns: [{ name: "policy_id", dtype: "String" }],
          _availableColumns: [{ name: "policy_id", dtype: "String" }],
        },
      }),
    })

    expect(screen.getByRole("button", { name: /^config$/i })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /^columns$/i })).toBeInTheDocument()
    expect(screen.getByTestId("EdgeJoinEditor")).toBeInTheDocument()

    fireEvent.click(screen.getByRole("button", { name: /^columns$/i }))

    expect(screen.getByTestId("ColumnsTab")).toBeInTheDocument()
  })

  it("renders ApiInputEditor for apiInput nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "API", description: "", nodeType: "apiInput", config: {} } }) })
    expect(screen.getByTestId("ApiInputEditor")).toBeInTheDocument()
    expect(screen.queryByTestId("WorkbenchInputEditor")).not.toBeInTheDocument()
  })

  it("renders WorkbenchInputEditor for workbenchInput nodes", () => {
    const node = makeNode({ data: { label: "Quote", description: "", nodeType: "workbenchInput", config: {} } })
    renderPanel({ node })
    expect(screen.getByTestId("WorkbenchInputEditor")).toBeInTheDocument()
    expect(screen.queryByTestId("ApiInputEditor")).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /^columns$/i })).not.toBeInTheDocument()
  })

  it("renders DataInputEditor for dataInput nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "In", description: "", nodeType: "dataInput", config: {} } }) })
    expect(screen.getByTestId("DataInputEditor")).toBeInTheDocument()
  })

  it.each([
    ["externalFile", "loaded file, assign to", ["claims"], /^config$/i],
    ["scenarioExpander", "expanded data", [], /^config$/i],
    ["ratingStep", "use", [], /^tables$/i],
    ["modelScore", "Post-processing Code (optional)", [], /^config$/i],
  ])("shows the Polars tab and the stepped pane in frame mode for %s nodes", (nodeType, hint, eligible, configTab) => {
    steppedCodePaneProps.length = 0
    const claims = makeNode({ id: "claims_src", data: { label: "claims", description: "", nodeType: "polars", config: {} } })
    const node = makeNode({ data: { label: "Code node", description: "", nodeType, config: { steps: [] } } })
    renderPanel({
      node,
      allNodes: [claims, node],
      edges: [{ id: "e1", source: "claims_src", target: node.id }],
    })

    expect(screen.getByRole("button", { name: configTab })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /^transform$/i })).toBeInTheDocument()
    expect(screen.queryByTestId("code-editor")).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole("button", { name: /^transform$/i }))

    expect(screen.getByTestId("SteppedCodePane")).toBeInTheDocument()
    expect(screen.getByTestId("polars-hint")).toHaveTextContent(hint)
    const paneProps = steppedCodePaneProps.at(-1) as Record<string, unknown>
    expect(paneProps.start).toBe("frame")
    // Only an External File may reference its inputs; the others see just df.
    expect(paneProps.inputNames).toEqual(eligible)
    expect((paneProps.inputSources as Array<{ name: string }>).map((source) => source.name)).toEqual(["claims"])
  })

  it("passes the node's recorded columns to its Polars tab and keeps them while only its code changes", () => {
    steppedCodePaneProps.length = 0
    const scored = [
      { name: "policy_id", dtype: "String" },
      { name: "prediction", dtype: "Float64" },
    ]
    const scoreNode = (config: Record<string, unknown>, recorded: boolean) => makeNode({
      id: "score_1",
      data: {
        label: "Score",
        description: "",
        nodeType: "modelScore",
        config,
        ...(recorded ? { _columns: scored, _availableColumns: scored, _columnsSource: "live" } : {}),
      },
    })
    const { rerender, props } = renderPanel({ node: scoreNode({ output_column: "prediction" }, true) })
    fireEvent.click(screen.getByRole("button", { name: /^transform$/i }))
    expect(steppedCodePaneProps.at(-1)?.nodeColumns).toEqual(scored)

    // A code edit clears the stash until the refreshed preview records it again.
    rerender(
      <GraphProvider requestScope={documentRequestScope} allNodes={[]} edges={[]}>
        <NodePanel {...props} node={scoreNode({ output_column: "prediction", code: "df = df.filter(pl.col(\"pre" }, false)} />
      </GraphProvider>,
    )
    expect(steppedCodePaneProps.at(-1)?.nodeColumns).toEqual(scored)

    // Any other setting drops them until the node is previewed again.
    rerender(
      <GraphProvider requestScope={documentRequestScope} allNodes={[]} edges={[]}>
        <NodePanel {...props} node={scoreNode({ output_column: "pred_freq", code: "df = df.filter(pl.col(\"pre" }, false)} />
      </GraphProvider>,
    )
    expect(steppedCodePaneProps.at(-1)?.nodeColumns).toBeUndefined()
  })

  it.each([
    ["polars", transformEditorProps],
    ["explore", exploreCodeEditorProps],
  ] as const)("passes a %s node's recorded columns to its code editor", (nodeType, editorProps) => {
    const recorded = [{ name: "loss_ratio", dtype: "Float64" }]
    renderPanel({
      node: makeNode({
        data: { label: "Code", description: "", nodeType, config: {}, _availableColumns: recorded, _columnsSource: "live" },
      }),
    })
    expect(editorProps.at(-1)?.nodeColumns).toEqual(recorded)
  })

  it("mounts the stepped code pane in frame mode on a Data Input's Polars tab", () => {
    steppedCodePaneProps.length = 0
    renderPanel({
      node: makeNode({ data: { label: "In", description: "", nodeType: "dataInput", config: { steps: [] } } }),
      runError: "boom",
    })
    expect(screen.queryByTestId("SteppedCodePane")).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: /^transform$/i }))

    expect(screen.getByTestId("SteppedCodePane")).toBeInTheDocument()
    expect(screen.queryByTestId("PolarsCodePanel")).not.toBeInTheDocument()
    expect(screen.getByTestId("polars-hint")).toHaveTextContent("the opened input snapshot")
    const paneProps = steppedCodePaneProps.at(-1) as Record<string, unknown>
    expect(paneProps.start).toBe("frame")
    expect(paneProps.inputNames).toEqual([])
    expect(paneProps.inputSources).toEqual([])
    expect(paneProps.runError).toBe("boom")
    // There is no switch to code: a Free code step holds hand-written code.
    expect(paneProps.onReplaceConfig).toBeUndefined()
    expect(paneProps.config).toEqual({ steps: [] })
  })

  it("returns to Config when switching between Polars-tab nodes", () => {
    const first = makeNode({
      id: "input_1",
      data: { label: "First input", description: "", nodeType: "dataInput", config: {} },
    })
    const { rerender, props } = renderPanel({ node: first })
    fireEvent.click(screen.getByRole("button", { name: /^transform$/i }))
    expect(screen.getByTestId("SteppedCodePane")).toBeInTheDocument()

    const second = makeNode({
      id: "input_2",
      data: { label: "Second input", description: "", nodeType: "dataInput", config: {} },
    })
    rerender(
      <GraphProvider requestScope={documentRequestScope} allNodes={[]} edges={[]}>
        <NodePanel {...props} node={second} />
      </GraphProvider>,
    )

    expect(screen.getByTestId("DataInputEditor")).toBeInTheDocument()
    expect(screen.queryByTestId("PolarsCodePanel")).not.toBeInTheDocument()
  })

  it("renders DataOutputEditor for dataOutput nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "Out", description: "", nodeType: "dataOutput", config: {} } }) })
    expect(screen.getByTestId("DataOutputEditor")).toBeInTheDocument()
  })

  it.each([
    ["dataInput", dataInputEditorProps],
    ["dataOutput", dataOutputEditorProps],
  ] as const)("replaces the complete config for %s nodes and clears cached result shape", (nodeType, editorProps) => {
    const node = makeNode({
      id: "io_node",
      data: {
        label: "I/O",
        description: "",
        nodeType,
        config: { stale: true },
        _columns: [{ name: "old_output", dtype: "f64" }],
        _availableColumns: [{ name: "old_output", dtype: "f64" }],
        _schemaWarnings: [{ column: "old_output", status: "stale" }],
        _columnsSource: "preview",
      },
    })
    const onUpdateNode = vi.fn(() => ({ ok: true as const }))
    renderPanel({ node, onUpdateNode })
    const onReplaceConfig = editorProps.at(-1)?.onReplaceConfig as (
      config: Record<string, unknown>,
    ) => { ok: boolean }

    expect(onReplaceConfig({ format: "parquet" })).toEqual({ ok: true })
    expect(onUpdateNode).toHaveBeenCalledWith("io_node", expect.objectContaining({
      label: "I/O",
      description: "",
      nodeType,
      config: { format: "parquet" },
    }))
  })

  it("reports when a complete config replacement has no node update handler", () => {
    renderPanel({
      node: makeNode({
        data: { label: "In", description: "", nodeType: "dataInput", config: {} },
      }),
      onUpdateNode: undefined,
    })
    const onReplaceConfig = dataInputEditorProps.at(-1)?.onReplaceConfig as (
      config: Record<string, unknown>,
    ) => { ok: boolean; error?: string }

    expect(onReplaceConfig({ format: "parquet" })).toEqual({
      ok: false,
      error: "Node update handler is unavailable.",
    })
  })

  it("renders OutputEditor for output nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "Out", description: "", nodeType: "output", config: {} } }) })
    expect(screen.getByTestId("OutputEditor")).toBeInTheDocument()
  })

  it("renders BandingEditor for banding nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "B", description: "", nodeType: "banding", config: {} } }) })
    expect(screen.getByTestId("BandingEditor")).toBeInTheDocument()
  })

  it("renders ModelScoreEditor for modelScore nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "MS", description: "", nodeType: "modelScore", config: {} } }) })
    expect(screen.getByTestId("ModelScoreEditor")).toBeInTheDocument()
  })

  it("renders LiveSwitchEditor for liveSwitch nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "LS", description: "", nodeType: "liveSwitch", config: {} } }) })
    expect(screen.getByTestId("LiveSwitchEditor")).toBeInTheDocument()
  })

  it("renders ExternalFileEditor for externalFile nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "EF", description: "", nodeType: "externalFile", config: {} } }) })
    expect(screen.getByTestId("ExternalFileEditor")).toBeInTheDocument()
  })

  it("renders RatingStepEditor for ratingStep nodes", () => {
    renderPanel({ node: makeNode({ id: "rating_1", data: { label: "RS", description: "", nodeType: "ratingStep", config: {} } }) })
    expect(screen.getByTestId("RatingStepEditor")).toHaveAttribute("data-node-id", "rating_1")
  })

  it("gives a Rating Step Tables and Combined tabs in place of Config, each showing its part of the editor", () => {
    renderPanel({ node: makeNode({ id: "rating_1", data: { label: "RS", description: "", nodeType: "ratingStep", config: {} } }) })
    const tabs = screen.getAllByRole("button", { name: /^(tables|combined|transform|columns|config)$/i })
    expect(tabs.map((tab) => tab.textContent)).toEqual(["Tables", "combined", "Transform", "columns"])
    expect(screen.getByTestId("RatingStepEditor")).toHaveAttribute("data-section", "tables")

    fireEvent.click(screen.getByRole("button", { name: /^combined$/i }))
    expect(screen.getByTestId("RatingStepEditor")).toHaveAttribute("data-section", "combined")

    fireEvent.click(screen.getByRole("button", { name: /^tables$/i }))
    expect(screen.getByTestId("RatingStepEditor")).toHaveAttribute("data-section", "tables")
  })

  it("keeps the Config tab, and no Combined tab, on other nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "Band", description: "", nodeType: "banding", config: {} } }) })
    expect(screen.getByRole("button", { name: /^config$/i })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /^(tables|combined)$/i })).toBeNull()
  })

  it("renders ModellingConfig for modelling nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "ML", description: "", nodeType: "modelling", config: {} } }) })
    expect(screen.getByTestId("ModellingConfig")).toBeInTheDocument()
  })

  it("shows six CatBoost modelling panes only for supported configured algorithms", () => {
    const supported = makeNode({
      id: "model_1",
      data: {
        label: "ML",
        description: "",
        nodeType: "modelling",
        config: { algorithm: "catboost", loss_function: "RMSE" },
      },
    })
    const rendered = renderPanel({ node: supported })
    const tablist = screen.getByRole("tablist", { name: "Modelling panes" })

    expect(within(tablist).getAllByRole("tab").map((tab) => tab.id.replace("modelling-", "").replace("-tab", ""))).toEqual([
      "target",
      "features",
      "params",
      "split",
      "train",
      "export",
    ])
    expect(modellingConfigProps.at(-1)?.activePane).toBe("target")
    expect(within(tablist).getByRole("tab", { name: /Parameters/ })).toBeInTheDocument()

    rendered.unmount()
    renderPanel({
      node: makeNode({
        id: "model_1",
        data: {
          label: "ML",
          description: "",
          nodeType: "modelling",
          config: {},
        },
      }),
    })
    expect(screen.queryByRole("tablist", { name: "Modelling panes" })).toBeNull()

    cleanup()
    renderPanel({
      node: makeNode({
        id: "model_1",
        data: {
          label: "ML",
          description: "",
          nodeType: "modelling",
          config: { algorithm: "unregistered" },
        },
      }),
    })
    expect(screen.queryByRole("tablist", { name: "Modelling panes" })).toBeNull()
  })

  it.each([undefined, "params"] as const)("shows six GLM modelling panes and restores remembered %s", (rememberedPane) => {
    useUIStore.setState({
      modellingPanes: rememberedPane === undefined ? {} : { model_glm: rememberedPane },
    })
    const onUpdateNode = vi.fn(() => ({ ok: true as const }))
    renderPanel({
      node: makeNode({
        id: "model_glm",
        data: {
          label: "GLM",
          description: "",
          nodeType: "modelling",
          config: { algorithm: "glm", family: "poisson" },
        },
      }),
      onUpdateNode,
    })

    const tablist = screen.getByRole("tablist", { name: "Modelling panes" })
    expect(within(tablist).getAllByRole("tab").map((tab) => tab.id.replace("modelling-", "").replace("-tab", ""))).toEqual([
      "target", "features", "params", "split", "train", "export",
    ])
    expect(within(tablist).getByRole("tab", { name: /Parameters/ })).toBeInTheDocument()
    expect(within(tablist).getByRole("tab", { name: rememberedPane === "params" ? /Parameters/ : "Target" })).toHaveAttribute("aria-selected", "true")
    expect(modellingConfigProps.at(-1)?.activePane).toBe(rememberedPane ?? "target")
    expect(onUpdateNode).not.toHaveBeenCalled()
  })

  it("badges exactly the modelling panes the editor reports for this node", () => {
    renderPanel({
      node: makeNode({
        id: "model_badges",
        data: { label: "ML", description: "", nodeType: "modelling", config: { algorithm: "catboost" } },
      }),
    })
    const tablist = screen.getByRole("tablist", { name: "Modelling panes" })
    const report = modellingConfigProps.at(-1)?.onPaneIssuesChange as
      (nodeId: string, panes: readonly string[]) => void

    act(() => report("model_badges", ["params", "split"]))
    expect(within(tablist).getByRole("tab", { name: "Parameters" })).toHaveAccessibleDescription("Parameters needs attention")
    expect(within(tablist).getByRole("tab", { name: "Split" })).toHaveAccessibleDescription("Split needs attention")
    expect(within(tablist).getByRole("tab", { name: "Target" })).not.toHaveAccessibleDescription()

    // A report left behind by another node's editor never badges this one.
    act(() => report("other_node", ["target"]))
    expect(within(tablist).getByRole("tab", { name: "Target" })).not.toHaveAccessibleDescription()
    expect(within(tablist).getByRole("tab", { name: "Split" })).not.toHaveAccessibleDescription()

    act(() => report("model_badges", []))
    expect(within(tablist).getByRole("tab", { name: "Parameters" })).not.toHaveAccessibleDescription()
  })

  it("remembers the active modelling pane by node", () => {
    renderPanel({
      node: makeNode({
        id: "model_1",
        data: {
          label: "ML",
          description: "",
          nodeType: "modelling",
          config: {
            algorithm: "glm",
            family: "poisson",
            terms: { age: { type: "linear" } },
          },
        },
      }),
    })

    fireEvent.click(screen.getByRole("tab", { name: "Features" }))

    expect(useUIStore.getState().modellingPanes.model_1).toBe("features")
    expect(modellingConfigProps.at(-1)?.activePane).toBe("features")
  })

  it("marks Train while this node has an active job", () => {
    useNodeResultsStore.setState({
      trainJobs: {
        model_1: {
          jobId: "job_1",
          nodeId: "model_1",
          nodeLabel: "ML",
          progress: null,
          error: null,
          configHash: "hash",
          source: "live",
          structuralVersion: 0,
        },
      },
    })
    renderPanel({
      node: makeNode({
        id: "model_1",
        data: {
          label: "ML",
          description: "",
          nodeType: "modelling",
          config: { algorithm: "catboost", loss_function: "RMSE" },
        },
      }),
    })

    expect(screen.getByRole("tab", { name: "Train" })).toHaveAccessibleDescription(
      "Training is running",
    )
    expect(screen.getByText("Running")).toBeVisible()
  })

  it("marks Train and Solve only in the occurrence of a submodel whose child runs the job", () => {
    // The owner "pricing" and its read-only copy "pricing_copy" show the same children.
    const occurrence = (id: string, instanceOf?: string) => factoryNode(id, "submodel", {
      data: { label: id, nodeType: "submodel", config: { definition_id: "pricing", alias: id, ...(instanceOf ? { instance_of: instanceOf } : {}) } },
    })
    useGraphStore.getState().loadGraphSnapshot({
      nodes: [occurrence("pricing"), occurrence("pricing_copy", "pricing")],
      edges: [],
      preamble: "",
      submodels: {
        pricing: {
          definitionId: "pricing",
          file: "modules/pricing.py",
          graph: {
            nodes: [
              makeIdentifiedNode("model_1", "modelling", { data: { label: "ML", nodeType: "modelling", config: {} } }),
              makeIdentifiedNode("opt_1", "optimiser", { data: { label: "Opt", nodeType: "optimiser", config: {} } }),
            ],
            edges: [],
          },
          inputPorts: [],
          outputPorts: [],
        },
      },
    })
    const job = { progress: null, error: null, configHash: "hash", source: "live", structuralVersion: 0 }
    useNodeResultsStore.setState({
      trainJobs: { [addressKey(childAddress("pricing", "model_1"))]: { ...job, jobId: "train_1", nodeId: "model_1", nodeLabel: "ML" } },
      solveJobs: { [addressKey(childAddress("pricing", "opt_1"))]: { ...job, jobId: "solve_1", nodeId: "opt_1", nodeLabel: "Opt", constraints: {} } },
    })
    const model = makeNode({
      id: "model_1",
      data: { label: "ML", description: "", nodeType: "modelling", config: { algorithm: "catboost", loss_function: "RMSE" } },
    })
    const optimiser = makeNode({
      id: "opt_1",
      data: { label: "Opt", description: "", nodeType: "optimiser", config: { mode: "online" } },
    })
    const show = (instanceId: string) => act(() => {
      const store = useGraphStore.getState()
      if (store.focus) store.exitSubmodelView()
      store.enterSubmodelView({ instanceId, definitionId: "pricing" })
    })

    show("pricing")
    const owner = renderPanel({ node: model })
    expect(screen.getByRole("tab", { name: "Train" })).toHaveAccessibleDescription("Training is running")
    owner.unmount()
    const ownerOptimiser = renderPanel({ node: optimiser })
    expect(screen.getByRole("tab", { name: "Solve" })).toHaveAccessibleDescription("Solve is running")
    ownerOptimiser.unmount()

    show("pricing_copy")
    const copy = renderPanel({ node: model })
    expect(screen.getByRole("tab", { name: "Train" })).not.toHaveAccessibleDescription()
    copy.unmount()
    renderPanel({ node: optimiser })
    expect(screen.getByRole("tab", { name: "Solve" })).not.toHaveAccessibleDescription()
  })

  it("renders OptimiserConfig for optimiser nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "Opt", description: "", nodeType: "optimiser", config: {} } }) })
    expect(screen.getByTestId("OptimiserConfig")).toBeInTheDocument()
  })

  it("shows the same optimiser panes in both modes", () => {
    useUIStore.setState({ optimiserPanes: { opt_panes: "factors" } })
    const optimiserNode = (mode: string) => makeNode({
      id: "opt_panes",
      data: { label: "Opt", description: "", nodeType: "optimiser", config: { mode } },
    })
    const paneKeys = () => within(screen.getByRole("tablist", { name: "Optimiser panes" }))
      .getAllByRole("tab")
      .map((tab) => tab.id.replace("optimiser-", "").replace("-tab", ""))

    const rendered = renderPanel({ node: optimiserNode("ratebook") })
    // No output frame, so no Config/Columns strip above the panes.
    expect(screen.queryByRole("button", { name: "columns" })).toBeNull()
    expect(screen.queryByRole("button", { name: "config" })).toBeNull()
    expect(paneKeys()).toEqual(["data", "factors", "constraints", "solve", "export"])
    expect(screen.getByRole("tab", { name: "Factors" })).toHaveAttribute("aria-selected", "true")
    expect(optimiserConfigProps.at(-1)?.activePane).toBe("factors")

    rendered.unmount()
    renderPanel({ node: optimiserNode("online") })
    // Factors holds the validation factors too, so online mode keeps it.
    expect(paneKeys()).toEqual(["data", "factors", "constraints", "solve", "export"])
    expect(screen.getByRole("tab", { name: "Factors" })).toHaveAttribute("aria-selected", "true")
    expect(optimiserConfigProps.at(-1)?.activePane).toBe("factors")
  })

  it("remembers the active optimiser pane by node and marks Solve while a solve runs", () => {
    renderPanel({
      node: makeNode({
        id: "opt_1",
        data: { label: "Opt", description: "", nodeType: "optimiser", config: { mode: "online" } },
      }),
    })

    fireEvent.click(screen.getByRole("tab", { name: "Constraints" }))
    expect(useUIStore.getState().optimiserPanes.opt_1).toBe("constraints")
    expect(optimiserConfigProps.at(-1)?.activePane).toBe("constraints")
    expect(screen.getByRole("tab", { name: "Solve" })).not.toHaveAccessibleDescription()

    act(() => {
      useNodeResultsStore.setState({
        solveJobs: {
          opt_1: {
            jobId: "solve_1",
            nodeId: "opt_1",
            nodeLabel: "Opt",
            progress: null,
            error: null,
            constraints: {},
            configHash: "hash",
            source: "live",
            structuralVersion: 0,
          },
        },
      })
    })
    expect(screen.getByRole("tab", { name: "Solve" })).toHaveAccessibleDescription("Solve is running")
    expect(screen.getByRole("tab", { name: "Constraints" })).toHaveAttribute("aria-selected", "true")
  })

  it("badges exactly the optimiser panes the editor reports for this node", () => {
    renderPanel({
      node: makeNode({
        id: "opt_badges",
        data: { label: "Opt", description: "", nodeType: "optimiser", config: { mode: "ratebook" } },
      }),
    })
    const tablist = screen.getByRole("tablist", { name: "Optimiser panes" })
    const report = optimiserConfigProps.at(-1)?.onPaneIssuesChange as
      (nodeId: string, panes: readonly string[]) => void

    act(() => report("opt_badges", ["data", "factors"]))
    expect(within(tablist).getByRole("tab", { name: "Data" })).toHaveAccessibleDescription("Data needs attention")
    expect(within(tablist).getByRole("tab", { name: "Factors" })).toHaveAccessibleDescription("Factors needs attention")
    expect(within(tablist).getByRole("tab", { name: "Constraints" })).not.toHaveAccessibleDescription()

    act(() => report("other_node", ["constraints"]))
    expect(within(tablist).getByRole("tab", { name: "Constraints" })).not.toHaveAccessibleDescription()

    act(() => report("opt_badges", []))
    expect(within(tablist).getByRole("tab", { name: "Data" })).not.toHaveAccessibleDescription()
  })

  it("lets the optimiser editor point another node at a saved artifact", () => {
    const onUpdateNode = vi.fn(() => ({ ok: true as const }))
    const applyNode = makeNode({
      id: "apply_1",
      data: { label: "Apply", description: "", nodeType: "optimiserApply", config: { source_type: "run", version_column: "v" } },
    })
    const optimiser = makeNode({
      id: "opt_1",
      data: { label: "Opt", description: "", nodeType: "optimiser", config: {} },
    })
    renderPanel({ node: optimiser, allNodes: [optimiser, applyNode], onUpdateNode })
    const update = optimiserConfigProps.at(-1)?.onUpdateNodeConfig as
      (nodeId: string, patch: Record<string, unknown>) => { ok: boolean }

    expect(update("apply_1", { source_type: "file", artifact_path: "output/q3.json" })).toEqual({ ok: true })
    expect(onUpdateNode).toHaveBeenCalledWith("apply_1", expect.objectContaining({
      label: "Apply",
      config: { source_type: "file", version_column: "v", artifact_path: "output/q3.json" },
    }))
    expect(update("missing", {})).toEqual({ ok: false, error: 'Cannot update missing node "missing".' })
  })

  it("asks OptimiserConfig to defer fallback column fetches while selected preview is loading", () => {
    renderPanel({
      node: makeNode({
        id: "opt_1",
        data: {
          label: "Opt",
          description: "",
          nodeType: "optimiser",
          config: { data_input: "input_1" },
        },
      }),
      selectedPreviewLoading: true,
    } as unknown as RenderPanelOverrides)

    expect(optimiserConfigProps.at(-1)?.deferColumnFetch).toBe(true)
  })

  it("renders OptimiserApplyEditor for optimiserApply nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "OA", description: "", nodeType: "optimiserApply", config: {} } }) })
    expect(screen.getByTestId("OptimiserApplyEditor")).toBeInTheDocument()
  })

  it("leaves preview refresh out of the Explore editor header", () => {
    const onRefreshPreview = vi.fn()
    renderPanel({
      node: makeNode({
        data: { label: "Explore Claims", description: "", nodeType: "explore", config: {} },
      }),
      onRefreshPreview,
    })

    expect(screen.queryByRole("button", { name: /^config$/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /^columns$/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Refresh" })).not.toBeInTheDocument()
    expect(screen.getByTitle("Close")).toBeInTheDocument()
  })

  it("renders Explore code before analysis panes and switches between them", async () => {
    const exploreNode = makeNode({
      id: "explore_1",
      data: {
        label: "Explore Claims",
        description: "",
        nodeType: "explore",
        config: { code: "df = df.filter(pl.col('premium') > 0)" },
      },
    })
    const sourceNode = makeNode({
      id: "source_1",
      data: {
        label: "Claims Source",
        description: "",
        nodeType: "dataInput",
        config: {},
        _columns: [{ name: "premium", dtype: "Int64" }],
      },
    })
    const sourceEdge = { id: "e_source_explore", source: "source_1", target: "explore_1" }
    const otherNode = makeNode({
      id: "polars_1",
      data: { label: "Transform", description: "", nodeType: "polars", config: {} },
    })
    // Seed a non-default preview pane so the untouched assertions below prove
    // the editor leaves it alone rather than clearing it.
    useUIStore.setState({ explorePreviewPanes: { explore_1: "overview" } })
    // The pipeline the editor holds, which a request reads from the graph store.
    useGraphStore.getState().loadGraphSnapshot({
      nodes: [sourceNode, exploreNode].map((node) => ({
        id: node.id,
        type: node.data.nodeType,
        position: { x: 0, y: 0 },
        data: node.data,
      })),
      edges: [sourceEdge],
      preamble: "",
      submodels: {},
    })
    const { rerender, props } = renderPanel({
      node: exploreNode,
      allNodes: [sourceNode, exploreNode],
      edges: [sourceEdge],
    })

    const code = screen.getByRole("tab", { name: "Transform" })
    const overview = screen.getByRole("tab", { name: "Overview" })
    const pivots = screen.getByRole("tab", { name: "Pivots" })
    const charts = screen.getByRole("tab", { name: "Charts" })
    const exportPane = screen.getByRole("tab", { name: "Export" })

    expect(
      within(screen.getByRole("tablist", { name: "Explore panes" }))
        .getAllByRole("tab")
        .map((tab) => tab.textContent),
    ).toEqual(["Transform", "Overview", "Pivots", "Charts", "Export"])
    expect(screen.queryByRole("tab", { name: "Relationships" })).not.toBeInTheDocument()

    expect(code).toHaveAttribute("aria-selected", "true")
    expect(overview).toHaveAttribute("aria-selected", "false")
    expect(pivots).toHaveAttribute("aria-selected", "false")
    expect(charts).toHaveAttribute("aria-selected", "false")
    expect(exportPane).toHaveAttribute("aria-selected", "false")
    expect(screen.getByTestId("ExploreCodeEditor")).toBeInTheDocument()
    expect(exploreCodeEditorProps.at(-1)).toMatchObject({
      config: { code: "df = df.filter(pl.col('premium') > 0)" },
      inputSources: [
        {
          sourceNodeId: "source_1",
          name: "Claims_Source",
          sourceLabel: "Claims Source",
          edgeId: "e_source_explore",
        },
      ],
      upstreamColumns: [{ name: "premium", dtype: "Int64" }],
    })

    fireEvent.click(pivots)

    expect(pivots).toHaveAttribute("aria-selected", "true")
    expect(screen.getByTestId("explore-pivots-pane")).toContainElement(
      screen.getByTestId("explore-pivots-config"),
    )
    expect(useUIStore.getState().explorePanes.explore_1).toBe("pivots")
    // Editor-side pane selection never touches the lower preview.
    expect(
      useUIStore.getState().explorePreviewPanes.explore_1,
    ).toBe("overview")

    fetchExplorePivotMembers.mockResolvedValueOnce({
      status: "ok",
      field: "premium",
      members: [],
      failure: null,
    })
    const signal = new AbortController().signal
    const loadFilterMembers = explorePivotsConfigProps.at(-1)?.loadFilterMembers as (
      field: string,
      search: string,
      signal: AbortSignal,
    ) => Promise<unknown>
    await loadFilterMembers("premium", "north", signal)
    expect(fetchExplorePivotMembers).toHaveBeenCalledWith({
      graph: {
        nodes: [
          {
            id: "source_1",
            type: "dataInput",
            data: {
              label: "Claims Source",
              description: "",
              nodeType: "dataInput",
              config: {},
            },
            position: { x: 0, y: 0 },
          },
          {
            id: "explore_1",
            type: "explore",
            data: {
              label: "Explore Claims",
              description: "",
              nodeType: "explore",
              config: { code: "df = df.filter(pl.col('premium') > 0)" },
            },
            position: { x: 0, y: 0 },
          },
        ],
        edges: [sourceEdge],
        submodels: {},
        preamble: "",
        global_constants: [],
        global_constants_error: null,
      },
      target: { occurrence: null, node_id: "explore_1" },
      field: "premium",
      source: "live",
      search: "north",
      signal,
    })

    fireEvent.click(charts)

    expect(charts).toHaveAttribute("aria-selected", "true")
    expect(screen.getByTestId("explore-charts-pane")).toContainElement(
      screen.getByTestId("explore-charts-config"),
    )
    expect(useUIStore.getState().explorePanes.explore_1).toBe("charts")
    expect(
      useUIStore.getState().explorePreviewPanes.explore_1,
    ).toBe("overview")

    fireEvent.click(screen.getByRole("button", { name: "Show pivots" }))
    expect(screen.getByRole("tab", { name: "Pivots" })).toHaveAttribute("aria-selected", "true")
    expect(useUIStore.getState().explorePanes.explore_1).toBe("pivots")
    expect(
      useUIStore.getState().explorePreviewPanes.explore_1,
    ).toBe("overview")

    fireEvent.click(screen.getByRole("tab", { name: "Charts" }))

    rerender(
      <GraphProvider requestScope={documentRequestScope} allNodes={[]} edges={[]}>
        <NodePanel {...props} node={otherNode} />
      </GraphProvider>,
    )
    expect(screen.getByTestId("TransformEditor")).toBeInTheDocument()

    rerender(
      <GraphProvider requestScope={documentRequestScope} allNodes={[]} edges={[]}>
        <NodePanel {...props} node={exploreNode} />
      </GraphProvider>,
    )

    expect(screen.getByRole("tab", { name: "Charts" })).toHaveAttribute("aria-selected", "true")
    expect(screen.getByTestId("explore-charts-config")).toBeInTheDocument()
  })

  it("hydrates Pivot fields from the current Explore cache report without waiting for preview columns", () => {
    const exploreNode = makeNode({
      id: "explore_1",
      data: {
        label: "Explore Claims",
        description: "",
        nodeType: "explore",
        config: { code: "df = df.with_columns(derived_premium=pl.col('premium') * 2)" },
      },
    })
    const sourceNode = makeNode({
      id: "source_1",
      data: {
        label: "Claims Source",
        description: "",
        nodeType: "dataInput",
        config: {},
        _columns: [{ name: "upstream_premium", dtype: "Int64" }],
      },
    })
    const sourceEdge = { id: "e_source_explore", source: "source_1", target: "explore_1" }

    const identity = dataIdentity(exploreNode, [sourceNode, exploreNode], [sourceEdge])

    renderPanel({ node: exploreNode, allNodes: [sourceNode, exploreNode], edges: [sourceEdge] })
    fireEvent.click(screen.getByRole("tab", { name: "Pivots" }))

    expect(explorePivotsConfigProps.at(-1)?.upstreamColumns).toEqual([
      { name: "upstream_premium", dtype: "Int64" },
    ])
    act(() => {
      seedSharedProfile("explore_1", { identity })
    })

    // A current profile's empty schema is authoritative over the connected
    // upstream fallback: Explore code can deliberately project no fields.
    expect(explorePivotsConfigProps.at(-1)?.upstreamColumns).toEqual([])

    act(() => {
      // The point has moved to a newer generation than the profile describes,
      // so the profile no longer says anything about the data this node reads.
      seedSharedProfile("explore_1", { identity, staleProfile: true })
    })

    expect(explorePivotsConfigProps.at(-1)?.upstreamColumns).toEqual([
      { name: "upstream_premium", dtype: "Int64" },
    ])

    act(() => {
      // The profile of the point this node read under a different identity —
      // another source, or before it was rewired — says nothing about the data
      // it reads now, so the connected upstream fallback stands.
      seedSharedProfile("explore_1", { identity: "another-identity" })
    })

    expect(explorePivotsConfigProps.at(-1)?.upstreamColumns).toEqual([
      { name: "upstream_premium", dtype: "Int64" },
    ])
  })

  it("refetches open filter members with the new graph/source when the Explore identity changes", () => {
    const exploreNode = makeNode({
      id: "explore_1",
      data: {
        label: "Explore Claims",
        description: "",
        nodeType: "explore",
        config: { code: "df = df.filter(pl.col('premium') > 0)" },
      },
    })
    const sourceNode = makeNode({
      id: "source_1",
      data: {
        label: "Claims Source",
        description: "",
        nodeType: "dataInput",
        config: {},
        _columns: [{ name: "premium", dtype: "Int64" }],
      },
    })
    const sourceEdge = { id: "e_source_explore", source: "source_1", target: "explore_1" }
    fetchExplorePivotMembers.mockResolvedValue({
      status: "ok",
      field: "premium",
      members: [],
      failure: null,
    })

    simulatePickerRefetch.enabled = true
    try {
      renderPanel({ node: exploreNode, allNodes: [sourceNode, exploreNode], edges: [sourceEdge] })
      fireEvent.click(screen.getByRole("tab", { name: "Pivots" }))
      expect(fetchExplorePivotMembers).toHaveBeenLastCalledWith(
        expect.objectContaining({ source: "live" }),
      )
      fetchExplorePivotMembers.mockClear()

      // The simulated picker refetch runs from a child passive effect, which
      // React fires BEFORE any NodePanel parent effect. The request issued in
      // that window must already carry the new source/graph — a loader that
      // reads a parent-effect-updated ref would still send the old one.
      act(() => {
        useSettingsStore.setState({ activeSource: "batch" })
      })
      expect(fetchExplorePivotMembers).toHaveBeenCalledTimes(1)
      expect(fetchExplorePivotMembers).toHaveBeenLastCalledWith(
        expect.objectContaining({ source: "batch", target: { occurrence: null, node_id: "explore_1" } }),
      )
      fetchExplorePivotMembers.mockClear()

      // A Global Constant edit can change the explored frame, so it is part
      // of the Explore identity too.
      act(() => {
        useGraphStore.setState({
          globalConstants: [{ name: "base_rate", type: "float", split: false, value: "1.2", bySource: {} }],
        })
      })
      expect(fetchExplorePivotMembers).toHaveBeenCalledTimes(1)
    } finally {
      simulatePickerRefetch.enabled = false
      useGraphStore.setState({ globalConstants: [] })
    }
  })

  it("renders the dataset-header toggle when the Explore Overview pane is selected", () => {
    const exploreNode = makeNode({
      id: "explore_1",
      data: {
        label: "Explore Claims",
        description: "",
        nodeType: "explore",
        config: {},
      },
    })
    renderPanel({ node: exploreNode })

    // Default pane is "Transform"; switch to Overview.
    fireEvent.click(screen.getByRole("tab", { name: "Overview" }))

    expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute("aria-selected", "true")
    expect(screen.getByTestId("explore-overview-config")).toBeInTheDocument()
    // Sanity: the Code editor is no longer mounted while Overview is active.
    expect(screen.queryByTestId("ExploreCodeEditor")).not.toBeInTheDocument()
  })

  it("keeps Explore pane selection separate per Explore node", () => {
    const firstExploreNode = makeNode({
      id: "explore_1",
      data: { label: "Explore Claims", description: "", nodeType: "explore", config: {} },
    })
    const secondExploreNode = makeNode({
      id: "explore_2",
      data: { label: "Explore Policies", description: "", nodeType: "explore", config: {} },
    })
    const { rerender, props } = renderPanel({
      node: firstExploreNode,
    })

    fireEvent.click(screen.getByRole("tab", { name: "Export" }))
    expect(screen.getByRole("tab", { name: "Export" })).toHaveAttribute("aria-selected", "true")

    rerender(
      <GraphProvider requestScope={documentRequestScope} allNodes={[]} edges={[]}>
        <NodePanel {...props} node={secondExploreNode} />
      </GraphProvider>,
    )

    expect(screen.getByRole("tab", { name: "Transform" })).toHaveAttribute("aria-selected", "true")

    fireEvent.click(screen.getByRole("tab", { name: "Pivots" }))
    expect(screen.getByRole("tab", { name: "Pivots" })).toHaveAttribute("aria-selected", "true")

    rerender(
      <GraphProvider requestScope={documentRequestScope} allNodes={[]} edges={[]}>
        <NodePanel {...props} node={firstExploreNode} />
      </GraphProvider>,
    )

    expect(screen.getByRole("tab", { name: "Export" })).toHaveAttribute("aria-selected", "true")
    expect(useUIStore.getState().explorePanes).toEqual({
      explore_1: "export",
      explore_2: "pivots",
    })
  })

  it("renders ScenarioExpanderEditor for scenarioExpander nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "SE", description: "", nodeType: "scenarioExpander", config: {} } }) })
    expect(screen.getByTestId("ScenarioExpanderEditor")).toBeInTheDocument()
  })

  describe("frame-aware input source identity", () => {
    it("derives the executable input name for multi-frame, sole-frame, and ordinary edges", () => {
      const target = makeNode({
        id: "target",
        data: { label: "Target", description: "", nodeType: "polars", config: {} },
      })
      const multiApi = makeNode({
        id: "multi_api",
        data: {
          label: "Quote API",
          description: "",
          nodeType: "apiInput",
          config: {
            tables: [
              eligibleApiInputTable("policies"),
              eligibleApiInputTable("DriversRaw"),
            ],
          },
        },
      })
      const singleApi = makeNode({
        id: "single_api",
        data: {
          label: "Vehicle API",
          description: "",
          nodeType: "apiInput",
          config: { tables: [eligibleApiInputTable("vehicles")] },
        },
      })
      const ordinary = makeNode({
        id: "ordinary",
        data: { label: "Claims Source", description: "", nodeType: "dataInput", config: {} },
      })
      const edges: SimpleEdge[] = [
        {
          id: "edge_multi",
          source: multiApi.id,
          target: target.id,
          sourceHandle: "DriversRaw",
        },
        {
          id: "edge_single",
          source: singleApi.id,
          target: target.id,
          sourceHandle: "vehicles",
        },
        {
          id: "edge_ordinary",
          source: ordinary.id,
          target: target.id,
          sourceHandle: "out__claims",
        },
      ]

      renderPanel({ node: target, allNodes: [multiApi, singleApi, ordinary, target], edges })

      const sources = latestTransformInputSources()
      expect(sources).toHaveLength(3)
      expect(sources[0]).toMatchObject({
        edgeId: "edge_multi",
        name: "DriversRaw",
        sourceLabel: "Quote API",
      })
      expect(sources[0].frameUnresolved).not.toBe(true)
      expect(sources[1]).toMatchObject({
        edgeId: "edge_single",
        name: "vehicles",
        sourceLabel: "Vehicle API",
      })
      expect(sources[1].frameUnresolved).not.toBe(true)
      expect(sources[2]).toMatchObject({
        edgeId: "edge_ordinary",
        name: "Claims_Source",
        sourceLabel: "Claims Source",
      })
      expect(sources[2].frameUnresolved).not.toBe(true)

      for (const [edgeId, frameName, sourceLabel] of [
        ["edge_multi", "DriversRaw", "Quote API"],
        ["edge_single", "vehicles", "Vehicle API"],
        ["edge_ordinary", "Claims_Source", "Claims Source"],
      ]) {
        const chip = screen.getByTestId(`input-source-${edgeId}`)
        expect(chip.textContent).toBe(frameName)
        expect(chip).not.toHaveTextContent(sourceLabel)
        expect(chip).toHaveAttribute("title", `from ${frameName}`)
        expect(within(chip).getByRole("button", { name: `Remove connection from ${frameName}` }))
          .toHaveAttribute("title", `Remove connection from ${frameName}`)
      }
      expect(screen.queryByText("Quote API")).not.toBeInTheDocument()
      expect(screen.queryByText("Vehicle API")).not.toBeInTheDocument()
    })

    it("renders drilled submodel Input public port ids as input names", () => {
      const target = makeNode({
        id: "quote",
        data: { label: "quote", description: "", nodeType: "polars", config: {} },
      })
      const boundaryInput = makeNode({
        id: "submodel-input",
        type: "submodelPort",
        data: {
          label: "INPUT",
          description: "",
          nodeType: "submodelPort",
          config: {},
          instanceId: "pricing",
          definitionId: "pricing",
          portDirection: "input",
          ports: [
            { id: "quote_info", label: "Quote info", parentEdges: [] },
            { id: "nb_batch2", label: "NB batch", parentEdges: [] },
          ],
          externalNodeIds: ["quote_api", "nb_batch"],
        },
      })
      const edges: SimpleEdge[] = [
        {
          id: "edge_quote",
          source: boundaryInput.id,
          sourceHandle: "quote_info",
          target: target.id,
          targetHandle: null,
        },
        {
          id: "edge_batch",
          source: boundaryInput.id,
          sourceHandle: "nb_batch2",
          target: target.id,
          targetHandle: null,
        },
      ]

      renderPanel({
        node: target,
        allNodes: [boundaryInput, target],
        edges,
      })

      expect(latestTransformInputSources()).toEqual([
        expect.objectContaining({
          edgeId: "edge_quote",
          name: "quote_info",
          sourceLabel: "INPUT",
        }),
        expect.objectContaining({
          edgeId: "edge_batch",
          name: "nb_batch2",
          sourceLabel: "INPUT",
        }),
      ])
      expect(screen.getByTestId("input-source-edge_quote")).toHaveTextContent("quote_info")
      expect(screen.getByTestId("input-source-edge_batch")).toHaveTextContent("nb_batch2")
      for (const [edgeId, frameName, displayLabel] of [
        ["edge_quote", "quote_info", "Quote info"],
        ["edge_batch", "nb_batch2", "NB batch"],
      ]) {
        const chip = screen.getByTestId(`input-source-${edgeId}`)
        expect(chip.textContent).toBe(frameName)
        expect(chip).not.toHaveTextContent("INPUT")
        expect(chip).not.toHaveTextContent(displayLabel)
        expect(chip).toHaveAttribute("title", `from ${frameName}`)
        expect(within(chip).getByRole("button", { name: `Remove connection from ${frameName}` }))
          .toHaveAttribute("title", `Remove connection from ${frameName}`)
      }
    })

    it("keeps a dangling apiInput handle verbatim and marks it unresolved", () => {
      const target = makeNode({
        id: "target",
        data: { label: "Target", description: "", nodeType: "polars", config: {} },
      })
      const apiInput = makeNode({
        id: "api",
        data: {
          label: "Quote API",
          description: "",
          nodeType: "apiInput",
          config: {
            tables: [{ label: "quotes", emit: true, columns: [{ name: "id", selected: false }] }],
          },
        },
      })

      renderPanel({
        node: target,
        allNodes: [apiInput, target],
        edges: [
          {
            id: "edge_api",
            source: apiInput.id,
            target: target.id,
            sourceHandle: "stale_quotes",
          },
        ],
      })

      expect(latestTransformInputSources()).toEqual([
        expect.objectContaining({
          edgeId: "edge_api",
          name: "<unresolved>",
          sourceLabel: "Quote API",
          frameUnresolved: true,
        }),
      ])
      const warning = screen.getByLabelText(/unresolved.*frame|frame.*unresolved/i)
      expect(warning).toBeVisible()
      expect(warning).toHaveAttribute(
        "title",
        expect.stringMatching(/eligible|emitted|resolv/i),
      )
    })

    it("names a Workbench Input's frame by its table's port, and marks one the newest fetch of the tables lacks unresolved", () => {
      const target = makeNode({
        id: "target",
        data: { label: "Target", description: "", nodeType: "polars", config: {} },
      })
      const workbenchInput = makeNode({
        id: "wb_in",
        data: { label: "Quote", description: "", nodeType: "workbenchInput", config: {} },
      })
      const policy = { name: "policy", side: "input" as const, port: "policy_input", rows: "one" as const, columns: [{ name: "state", type: "str" as const, decimal_places: null }], key: null, null_key: null, index_kind: null, previous: false, index_values: [], reference: null }
      useWorkbenchStore.setState({ tables: { tables: [policy], sample: {}, previousTables: [], responseTables: [], fetch: 1 } })
      try {
        renderPanel({
          node: target,
          allNodes: [workbenchInput, target],
          edges: [
            { id: "edge_policy", source: workbenchInput.id, target: target.id, sourceHandle: "policy_input" },
            // A table's bare name is no port.
            { id: "edge_gone", source: workbenchInput.id, target: target.id, sourceHandle: "policy" },
          ],
        })

        const [current, gone] = latestTransformInputSources()
        expect(current).toMatchObject({ edgeId: "edge_policy", name: "policy_input" })
        expect(current.frameUnresolved).not.toBe(true)
        expect(gone).toMatchObject({ edgeId: "edge_gone", name: "policy", frameUnresolved: true })
      } finally {
        useWorkbenchStore.setState({ tables: null })
      }
    })

    it("keeps a null-handle apiInput edge visible as explicitly unresolved", () => {
      const target = makeNode({
        id: "target",
        data: { label: "Target", description: "", nodeType: "polars", config: {} },
      })
      const apiInput = makeNode({
        id: "api",
        data: {
          label: "Quote API",
          description: "",
          nodeType: "apiInput",
          config: { tables: [eligibleApiInputTable("quotes")] },
        },
      })

      renderPanel({
        node: target,
        allNodes: [apiInput, target],
        edges: [{
          id: "edge_api",
          source: apiInput.id,
          target: target.id,
          sourceHandle: null,
        }],
      })

      expect(latestTransformInputSources()).toEqual([
        expect.objectContaining({
          edgeId: "edge_api",
          name: "<unresolved>",
          sourceLabel: "Quote API",
          frameUnresolved: true,
        }),
      ])
      expect(screen.getByLabelText(/unresolved.*frame|frame.*unresolved/i)).toBeVisible()
    })

    it("refreshes a named apiInput display label when only sourceHandle changes", () => {
      const target = makeNode({
        id: "target",
        data: { label: "Target", description: "", nodeType: "polars", config: {} },
      })
      const apiInput = makeNode({
        id: "api",
        data: {
          label: "Quote API",
          description: "",
          nodeType: "apiInput",
          config: {
            tables: [eligibleApiInputTable("policies"), eligibleApiInputTable("drivers")],
          },
        },
      })
      const firstEdge: SimpleEdge = {
        id: "edge_api",
        source: apiInput.id,
        target: target.id,
        sourceHandle: "policies",
      }
      const { rerender, props } = renderPanel({
        node: target,
        allNodes: [apiInput, target],
        edges: [firstEdge],
      })
      const firstSources = latestTransformInputSources()
      expect(firstSources[0].name).toBe("policies")

      rerender(
        <GraphProvider requestScope={documentRequestScope}
          allNodes={[apiInput, target]}
          edges={[{ ...firstEdge, sourceHandle: "drivers" }]}
        >
          <NodePanel {...props} />
        </GraphProvider>,
      )

      const reboundSources = latestTransformInputSources()
      expect(reboundSources[0].name).toBe("drivers")
    })

    it("refreshes the derived name when a sole-frame edge is rebound after rename", () => {
      const target = makeNode({
        id: "target",
        data: { label: "Target", description: "", nodeType: "polars", config: {} },
      })
      const apiInput = makeNode({
        id: "api",
        data: {
          label: "Quote API",
          description: "",
          nodeType: "apiInput",
          config: { tables: [eligibleApiInputTable("quotes")] },
        },
      })
      const edge: SimpleEdge = {
        id: "edge_api",
        source: apiInput.id,
        target: target.id,
        sourceHandle: "quotes",
      }
      const { rerender, props } = renderPanel({
        node: target,
        allNodes: [apiInput, target],
        edges: [edge],
      })
      const firstSources = latestTransformInputSources()
      expect(firstSources[0].name).toBe("quotes")

      const renamedApiInput = makeNode({
        ...apiInput,
        data: {
          ...apiInput.data,
          config: { tables: [eligibleApiInputTable("policies")] },
        },
      })
      rerender(
        <GraphProvider requestScope={documentRequestScope}
          allNodes={[renamedApiInput, target]}
          edges={[{ ...edge, sourceHandle: "policies" }]}
        >
          <NodePanel {...props} />
        </GraphProvider>,
      )

      const renamedSources = latestTransformInputSources()
      expect(renamedSources[0].name).toBe("policies")
    })

    it("clears unresolved state when the server supplies the handle identity", () => {
      const target = makeNode({
        id: "target",
        data: { label: "Target", description: "", nodeType: "polars", config: {} },
      })
      const unresolvedApi = makeNode({
        id: "api",
        data: {
          label: "Quote API",
          description: "",
          nodeType: "apiInput",
          config: {
            tables: [{ label: "Quote_API", emit: true, columns: [{ name: "id", selected: false }] }],
          },
        },
      })
      const edge: SimpleEdge = {
        id: "edge_api",
        source: unresolvedApi.id,
        target: target.id,
        sourceHandle: "Quote_API",
      }
      const { rerender, props } = renderPanel({
        node: target,
        allNodes: [unresolvedApi, target],
        edges: [edge],
      })
      const unresolvedSources = latestTransformInputSources()
      expect(unresolvedSources[0]).toMatchObject({
        name: "<unresolved>",
        frameUnresolved: true,
      })

      const resolvedApi = makeNode({
        ...unresolvedApi,
        data: {
          ...unresolvedApi.data,
          config: { tables: [eligibleApiInputTable("Quote_API")] },
        },
      })
      rerender(
        <GraphProvider requestScope={documentRequestScope} allNodes={[resolvedApi, target]} edges={[edge]}>
          <NodePanel {...props} />
        </GraphProvider>,
      )

      const resolvedSources = latestTransformInputSources()
      expect(resolvedSources[0].name).toBe("Quote_API")
      expect(resolvedSources[0].frameUnresolved).not.toBe(true)
      expect(screen.queryByLabelText(/unresolved.*frame|frame.*unresolved/i)).not.toBeInTheDocument()
    })

    it("keeps duplicate-parent frame inputs distinct and routes removals by edge id", () => {
      const target = makeNode({
        id: "target",
        data: { label: "Target", description: "", nodeType: "polars", config: {} },
      })
      const apiInput = makeNode({
        id: "api",
        data: {
          label: "Quote API",
          description: "",
          nodeType: "apiInput",
          config: {
            tables: [eligibleApiInputTable("quotes"), eligibleApiInputTable("drivers")],
          },
        },
      })
      const { props } = renderPanel({
        node: target,
        allNodes: [apiInput, target],
        edges: [
          { id: "edge_quotes", source: apiInput.id, target: target.id, sourceHandle: "quotes" },
          { id: "edge_drivers", source: apiInput.id, target: target.id, sourceHandle: "drivers" },
        ],
      })

      expect(latestTransformInputSources()).toEqual([
        expect.objectContaining({
          edgeId: "edge_quotes",
          name: "quotes",
        }),
        expect.objectContaining({
          edgeId: "edge_drivers",
          name: "drivers",
        }),
      ])

      expect(screen.getByText("quotes")).toBeInTheDocument()
      expect(screen.getByText("drivers")).toBeInTheDocument()
      const removeButtons = screen.getAllByRole("button", {
        name: /remove connection from (quotes|drivers)/i,
      })
      expect(removeButtons).toHaveLength(2)
      fireEvent.click(removeButtons[0])
      fireEvent.click(removeButtons[1])
      expect(props.onDeleteEdge).toHaveBeenNthCalledWith(1, "edge_quotes")
      expect(props.onDeleteEdge).toHaveBeenNthCalledWith(2, "edge_drivers")
    })

    it.each([
      ["one output", ["output_1"]],
      ["two outputs", ["output_1", "output_2"]],
    ])("uses authoritative public output frames for a submodel-fed input with %s", (_case, frames) => {
      const target = makeNode({
        id: "target",
        data: { label: "Target", description: "", nodeType: "polars", config: {} },
      })
      const occurrence = makeNode({
        id: "inputs_occurrence",
        data: {
          label: "Inputs display",
          description: "",
          nodeType: "submodel",
          config: { definition_id: "child_definition", alias: "Inputs_alias" },
          _defaultInputName: null,
          _sourceHandleInputNames: Object.fromEntries(
            frames.map((frame) => [`out__${frame}`, frame]),
          ),
        },
      })
      const child = makeNode({
        id: "child_output",
        data: {
          label: "Internal child",
          description: "",
          nodeType: "polars",
          config: {},
        },
      })

      const edges = frames.map((frame) => ({
        id: `edge_${frame}`,
        source: occurrence.id,
        target: target.id,
        sourceHandle: `out__${frame}`,
      }))
      const { rerender, props } = renderPanel({
        node: target,
        allNodes: [occurrence, target],
        edges,
        submodels: {
          child_definition: makeDefinition("child_definition", [child], [], {
            outputPorts: frames.map((frame) => ({
              name: frame,
              source: { nodeId: "child_output", handleId: null },
            })),
          }),
        },
      })

      expect(latestTransformInputSources()).toEqual(frames.map((frame) =>
        expect.objectContaining({
          edgeId: `edge_${frame}`,
          name: frame,
          sourceLabel: "Inputs display",
        }),
      ))
      for (const frame of frames) {
        const chip = screen.getByTestId(`input-source-edge_${frame}`)
        expect(chip.textContent).toBe(frame)
        expect(chip).toHaveAttribute("title", `from ${frame}`)
        expect(within(chip).getByRole("button", { name: `Remove connection from ${frame}` }))
          .toHaveAttribute("title", `Remove connection from ${frame}`)
      }

      const renamedOccurrence = makeNode({
        ...occurrence,
        data: {
          ...occurrence.data,
          label: "Renamed display",
          config: { definition_id: "child_definition", alias: "Renamed_alias" },
        },
      })
      rerender(
        <GraphProvider requestScope={documentRequestScope}
          allNodes={[renamedOccurrence, target]}
          edges={edges}
          submodels={{
            child_definition: makeDefinition("child_definition", [child], [], {
              outputPorts: frames.map((frame) => ({
                name: frame,
                source: { nodeId: "child_output", handleId: null },
              })),
            }),
          }}
        >
          <NodePanel {...props} />
        </GraphProvider>,
      )

      expect(latestTransformInputSources().map((source) => source.name)).toEqual(frames)
      for (const frame of frames) {
        const chip = screen.getByTestId(`input-source-edge_${frame}`)
        expect(chip.textContent).toBe(frame)
        expect(chip).toHaveAttribute("title", `from ${frame}`)
        expect(within(chip).getByRole("button", { name: `Remove connection from ${frame}` }))
          .toHaveAttribute("title", `Remove connection from ${frame}`)
      }
    })
  })

  it("renders ConstantEditor for constant nodes", () => {
    renderPanel({ node: makeNode({ data: { label: "C", description: "", nodeType: "constant", config: {} } }) })
    expect(screen.getByTestId("ConstantEditor")).toBeInTheDocument()
  })

  it.each([{}, { instance_of: "owner" }])("renders SubmodelEditor for submodel nodes", (config) => {
    renderPanel({ node: makeNode({ data: { label: "SM", description: "", nodeType: "submodel", config } }) })
    expect(screen.getByTestId("SubmodelEditor")).toBeInTheDocument()
  })

  it("hides preview refresh for submodel placeholders", () => {
    renderPanel({ node: makeNode({ data: { label: "SM", description: "", nodeType: "submodel", config: {} } }) })

    expect(screen.queryByTitle("Refresh preview")).not.toBeInTheDocument()
  })

  it("routes drilled Input boundaries to their editor without preview or columns", () => {
    const onDeleteSubmodelInputPort = vi.fn()
    const node = makeNode({
      id: "port_in__source",
      type: "submodelPort",
      data: {
        label: "INPUT",
        description: "",
        nodeType: "submodelPort",
        config: {},
        instanceId: "pricing",
        definitionId: "definition_pricing",
        portDirection: "input",
        ports: [{ id: "source", label: "Source", parentEdges: [] }],
        externalNodeIds: [],
      },
    })

    renderPanel({ node, onDeleteSubmodelInputPort })

    expect(screen.queryByTitle("Refresh preview")).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /^columns$/i })).not.toBeInTheDocument()
    expect(screen.getByTestId("SubmodelPortEditor")).toBeInTheDocument()
    expect(submodelPortEditorProps.at(-1)).toMatchObject({
      node,
      onDeleteInputPort: onDeleteSubmodelInputPort,
    })
  })

  it("does not expose the Input-boundary remove control while read-only", () => {
    renderPanel({
      readOnly: true,
      onDeleteSubmodelInputPort: vi.fn(),
      node: makeNode({
        id: "port_in__source",
        type: "submodelPort",
        data: {
          label: "INPUT",
          description: "",
          nodeType: "submodelPort",
          config: {},
          instanceId: "pricing",
          definitionId: "definition_pricing",
          portDirection: "input",
          ports: [{ id: "source", label: "Source", parentEdges: [] }],
          externalNodeIds: [],
        },
      }),
    })

    expect(submodelPortEditorProps.at(-1)?.onDeleteInputPort).toBeUndefined()
  })

  it("renders a fail-loud unknown-node-type banner with read-only diagnostic config", () => {
    renderPanel({
      node: makeNode({
        data: {
          label: "Unknown",
          description: "",
          nodeType: "unknownType",
          config: { foo: "bar", nested: { count: 2 }, enabled: true },
        },
      }),
    })

    const banner = screen.getByRole("alert")
    expect(banner).toHaveTextContent("Unknown node type")
    expect(banner).toHaveTextContent("unknownType")
    // The editor's server does not serve the docs: the link opens the published node reference.
    const docs = screen.getByRole("link", { name: /node documentation/i })
    expect(docs).toHaveAttribute("href", "https://pricingfrontier.github.io/haute/building-models/nodes/")
    expect(docs).toHaveAttribute("target", "_blank")
    expect(docs).toHaveAttribute("rel", "noopener noreferrer")

    const diagnostic = screen.getByTestId("unknown-node-config-diagnostic")
    expect(diagnostic.tagName).toBe("PRE")
    expect(diagnostic).toHaveTextContent('"foo": "bar"')
    expect(diagnostic).toHaveTextContent('"count": 2')
    expect(diagnostic).not.toHaveAttribute("contenteditable", "true")
    expect(screen.queryByText("foo:")).not.toBeInTheDocument()
  })

  it("renders the unknown-node-type banner even when the node has no config", () => {
    renderPanel({
      node: makeNode({
        data: { label: "Unknown", description: "", nodeType: "unknownType", config: {} },
      }),
    })

    expect(screen.getByDisplayValue("Unknown")).toBeInTheDocument()
    expect(screen.getByRole("alert")).toHaveTextContent("Unknown node type")
    expect(screen.getByRole("link", { name: /node documentation/i })).toBeInTheDocument()
    expect(screen.getByTestId("unknown-node-config-diagnostic")).toHaveTextContent("{}")
  })

  it("renders unknown instance-like nodes as diagnostics instead of the instance editor", () => {
    const origNode = makeNode({
      id: "orig_1",
      data: { label: "Original", description: "", nodeType: "polars", config: {} },
    })
    const unknownInstanceNode = makeNode({
      id: "unknown_inst",
      data: {
        label: "Unknown",
        description: "",
        nodeType: "unknownType",
        config: { instance_of: "orig_1", input_mapping: { a: "b" } },
      },
    })

    renderPanel({ node: unknownInstanceNode, allNodes: [origNode, unknownInstanceNode] })

    expect(screen.getByRole("alert")).toHaveTextContent("Unknown node type")
    expect(screen.getByTestId("unknown-node-config-diagnostic")).toHaveTextContent('"instance_of": "orig_1"')
    expect(screen.queryByText("Instance of")).not.toBeInTheDocument()
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument()
  })

  it("renders prototype-key node types as unknown instead of treating them as inherited metadata", () => {
    const origNode = makeNode({
      id: "orig_1",
      data: { label: "Original", description: "", nodeType: "polars", config: {} },
    })
    const inheritedKeyNode = makeNode({
      id: "unknown_inst",
      data: {
        label: "Unknown",
        description: "",
        nodeType: "toString",
        config: { instance_of: "orig_1", input_mapping: { a: "b" } },
      },
    })

    renderPanel({ node: inheritedKeyNode, allNodes: [origNode, inheritedKeyNode] })

    expect(screen.getByRole("alert")).toHaveTextContent("Unknown node type")
    expect(screen.getByRole("alert")).toHaveTextContent("toString")
    expect(screen.getByTestId("unknown-node-config-diagnostic")).toHaveTextContent('"instance_of": "orig_1"')
    expect(screen.queryByText("Instance of")).not.toBeInTheDocument()
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument()
  })

  it("applies dimmed opacity when dimmed prop is true", () => {
    const { container } = renderPanel({ dimmed: true })
    const panel = container.firstElementChild as HTMLElement
    expect(panel.style.opacity).toBe("0.6")
  })

  it("applies full opacity when dimmed prop is false", () => {
    const { container } = renderPanel({ dimmed: false })
    const panel = container.firstElementChild as HTMLElement
    expect(panel.style.opacity).toBe("1")
  })

  // ─── Instance panel: input mapping ──────────────────────────────

  // ─── Panel resize ───────────────────────────────────────────────

  describe("Panel resize", () => {
    it("drag handle updates panel width via mouse events", () => {
      useUIStore.setState({ nodePanelWidth: 400 })
      const { container } = renderPanel()
      const panel = container.firstElementChild as HTMLElement
      // The drag handle is the first child div, test id panel-resize-handle
      const dragHandle = panel.querySelector('[data-testid="panel-resize-handle"]') as HTMLElement
      expect(dragHandle).toBeTruthy()

      // Start drag at x=500
      fireEvent.mouseDown(dragHandle, { clientX: 500 })

      // Move mouse to the left by 100px → width should increase (startX - clientX = delta)
      fireEvent.mouseMove(window, { clientX: 400, buttons: 1 })
      fireEvent.mouseUp(window)

      // The store should now have the new width (400 + 100 = 500)
      expect(useUIStore.getState().nodePanelWidth).toBe(500)
    })

    it("resize clamps to minimum width of 320", () => {
      useUIStore.setState({ nodePanelWidth: 400 })
      const { container } = renderPanel()
      const panel = container.firstElementChild as HTMLElement
      const dragHandle = panel.querySelector('[data-testid="panel-resize-handle"]') as HTMLElement

      // Start drag at x=500, move right by 200 → delta = -200 → width = 400 - 200 = 200 → clamped to 320
      fireEvent.mouseDown(dragHandle, { clientX: 500 })
      fireEvent.mouseMove(window, { clientX: 700, buttons: 1 })
      fireEvent.mouseUp(window)

      expect(useUIStore.getState().nodePanelWidth).toBe(320)
    })

    it("resize clamps to 75% of available space", () => {
      useUIStore.setState({ nodePanelWidth: 900 })
      const { container } = renderPanel()
      const panel = container.firstElementChild as HTMLElement
      const dragHandle = panel.querySelector('[data-testid="panel-resize-handle"]') as HTMLElement

      // Start drag at x=500, move left by 1000 → delta = 1000 → 900 + 1000 = 1900 → clamped to max
      fireEvent.mouseDown(dragHandle, { clientX: 500 })
      fireEvent.mouseMove(window, { clientX: -500, buttons: 1 })
      fireEvent.mouseUp(window)

      // Max = floor((1920 - 180) * 0.75) = 1305
      expect(useUIStore.getState().nodePanelWidth).toBe(1305)
    })
  })

  // ─── Config update via label input ──────────────────────────────

  describe("config update handler", () => {
    it("label change calls the server-backed rename handler", async () => {
      const node = makeNode({
        id: "n1",
        data: {
          label: "Old Label",
          description: "desc",
          nodeType: "polars",
          config: { existing: "value" },
        },
      })
      const { props } = renderPanel({ node })

      const input = screen.getByDisplayValue("Old Label")
      fireEvent.change(input, { target: { value: "New Label" } })
      fireEvent.blur(input)
      await act(async () => {})

      expect(props.onRenameNode).toHaveBeenCalledWith("n1", "New Label")
      expect(props.onUpdateNode).not.toHaveBeenCalled()
    })

    it("passes only the authored label to the rename boundary", async () => {
      const node = makeNode({
        id: "n1",
        data: {
          label: "Label",
          description: "",
          nodeType: "polars",
          config: {},
          _columns: [{ name: "x", dtype: "Float64" }],
        },
      })
      const { props } = renderPanel({ node })

      const input = screen.getByDisplayValue("Label")
      fireEvent.change(input, { target: { value: "Updated" } })
      fireEvent.blur(input)
      await act(async () => {})

      expect(props.onRenameNode).toHaveBeenCalledWith("n1", "Updated")
      expect(props.onUpdateNode).not.toHaveBeenCalled()
    })
  })

  // ─── U2: stale config callback fix ─────────────────────────────

  describe("handleConfigUpdate uses fresh config after re-render", () => {
    it("uses updated config when node prop changes between renders", () => {
      const origNode = makeNode({
        id: "orig_1",
        data: { label: "Original", description: "", nodeType: "polars", config: {} },
      })
      const upOrig = makeNode({
        id: "up_orig",
        data: { label: "Source A", description: "", nodeType: "dataInput", config: {} },
      })
      const upInst = makeNode({
        id: "up_inst",
        data: { label: "Source B", description: "", nodeType: "dataInput", config: {} },
      })

      // Initial render: a transform before an external config update
      const editedNode1 = makeNode({
        id: "inst_1",
        data: {
          label: "Instance",
          description: "",
          nodeType: "polars",
          config: { existingKey: "v1" },
        },
      })

      const edges: SimpleEdge[] = [
        { id: "e1", source: "up_orig", target: "orig_1" },
        { id: "e2", source: "up_inst", target: "inst_1" },
      ]
      const allNodes = [origNode, upOrig, upInst, editedNode1]

      const onUpdateNode = vi.fn(() => ({ ok: true as const }))
      const { rerender } = render(
        <GraphProvider requestScope={documentRequestScope} allNodes={allNodes} edges={edges}>
          <NodePanel
            node={editedNode1}
            onClose={vi.fn()}
            onUpdateNode={onUpdateNode}
            onDeleteEdge={vi.fn()}
            onRefreshPreview={vi.fn()}
          />
        </GraphProvider>,
      )

      // Now re-render with updated config (simulating external update)
      const editedNode2 = makeNode({
        id: "inst_1",
        data: {
          label: "Instance",
          description: "",
          nodeType: "polars",
          config: { existingKey: "v2", newKey: "added" },
        },
      })

      rerender(
        <GraphProvider requestScope={documentRequestScope} allNodes={[origNode, upOrig, upInst, editedNode2]} edges={edges}>
          <NodePanel
            node={editedNode2}
            onClose={vi.fn()}
            onUpdateNode={onUpdateNode}
            onDeleteEdge={vi.fn()}
            onRefreshPreview={vi.fn()}
          />
        </GraphProvider>,
      )

      const onUpdate = transformEditorProps.at(-1)?.onUpdate as (key: string, value: unknown) => void
      act(() => {
        onUpdate("code", "df = Source_B")
      })

      // Should include the FRESH config (existingKey: "v2", newKey: "added"),
      // not the stale initial config (existingKey: "v1")
      expect(onUpdateNode).toHaveBeenCalledWith(
        "inst_1",
        expect.objectContaining({
          config: expect.objectContaining({
            existingKey: "v2",
            newKey: "added",
            code: "df = Source_B",
          }),
        }),
      )
    })
  })

  // ─── previewRows pass-through ───────────────────────────────────

  describe("previewRows", () => {
    it("passes previewRows to BandingEditor when provided", () => {
      const rows = [{ age: 25, age_band: "young" }, { age: 40, age_band: "middle" }]
      renderPanel({
        node: makeNode({ data: { label: "B", description: "", nodeType: "banding", config: {} } }),
        previewRows: rows,
      })
      const editor = screen.getByTestId("BandingEditor")
      expect(editor.getAttribute("data-preview-rows")).toBe(JSON.stringify(rows))
    })

    it("does not pass previewRows to BandingEditor when not provided", () => {
      renderPanel({
        node: makeNode({ data: { label: "B", description: "", nodeType: "banding", config: {} } }),
      })
      const editor = screen.getByTestId("BandingEditor")
      expect(editor.getAttribute("data-preview-rows")).toBeNull()
    })

    it("passes previewRows and upstream columns to RatingStepEditor", () => {
      const rows = [{ channel: "direct", premium: 100 }, { channel: "broker", premium: 125 }]
      const upstreamNode = makeNode({
        id: "up_1",
        data: {
          label: "Source",
          description: "",
          nodeType: "dataInput",
          config: {},
          _columns: [
            { name: "channel", dtype: "String" },
            { name: "premium", dtype: "Float64" },
          ],
        },
      })
      const ratingNode = makeNode({
        id: "rating_1",
        data: { label: "Rating", description: "", nodeType: "ratingStep", config: {} },
      })
      const edges: SimpleEdge[] = [{ id: "e1", source: "up_1", target: "rating_1" }]

      renderPanel({
        node: ratingNode,
        allNodes: [upstreamNode, ratingNode],
        edges,
        previewRows: rows,
      })

      const editor = screen.getByTestId("RatingStepEditor")
      expect(editor.getAttribute("data-preview-rows")).toBe(JSON.stringify(rows))
      expect(editor.getAttribute("data-upstream-columns")).toBe(JSON.stringify([
        { name: "channel", dtype: "String" },
        { name: "premium", dtype: "Float64" },
      ]))
    })
  })

  // ─── collectUpstreamColumns integration ─────────────────────────

  describe("upstream columns", () => {
    it("keeps upstreamColumns prop identity stable across rerenders with the same graph context", () => {
      const upstreamNode = makeNode({
        id: "up_1",
        data: {
          label: "Source",
          description: "",
          nodeType: "dataInput",
          config: {},
          _columns: [{ name: "age", dtype: "Int64" }],
        },
      })
      const transformNode = makeNode({
        id: "polars_1",
        data: { label: "Transform", description: "", nodeType: "polars", config: {} },
      })
      const edges: SimpleEdge[] = [{ id: "e1", source: "up_1", target: "polars_1" }]
      const allNodes = [upstreamNode, transformNode]

      const { rerender } = render(
        <GraphProvider requestScope={documentRequestScope} allNodes={allNodes} edges={edges}>
          <NodePanel
            node={transformNode}
            onClose={vi.fn()}
            onUpdateNode={vi.fn(() => ({ ok: true as const }))}
            onDeleteEdge={vi.fn()}
            onRefreshPreview={vi.fn()}
          />
        </GraphProvider>,
      )

      const firstColumns = transformEditorProps.at(-1)?.upstreamColumns

      rerender(
        <GraphProvider requestScope={documentRequestScope} allNodes={allNodes} edges={edges}>
          <NodePanel
            node={{ ...transformNode }}
            onClose={vi.fn()}
            onUpdateNode={vi.fn(() => ({ ok: true as const }))}
            onDeleteEdge={vi.fn()}
            onRefreshPreview={vi.fn()}
          />
        </GraphProvider>,
      )

      expect(transformEditorProps).toHaveLength(2)
      expect(transformEditorProps.at(-1)?.upstreamColumns).toBe(firstColumns)
    })

    it("keeps upstreamColumns prop identity stable when selected node config changes only", () => {
      const upstreamNode = makeNode({
        id: "up_1",
        data: {
          label: "Source",
          description: "",
          nodeType: "dataInput",
          config: {},
          _columns: [{ name: "age", dtype: "Int64" }],
        },
      })
      const transformNode = makeNode({
        id: "polars_1",
        data: { label: "Transform", description: "", nodeType: "polars", config: { code: "old" } },
      })
      const updatedTransformNode = makeNode({
        id: "polars_1",
        data: { label: "Transform", description: "", nodeType: "polars", config: { code: "new" } },
      })
      const edges: SimpleEdge[] = [{ id: "e1", source: "up_1", target: "polars_1" }]

      const { rerender } = render(
        <GraphProvider requestScope={documentRequestScope} allNodes={[upstreamNode, transformNode]} edges={edges}>
          <NodePanel
            node={transformNode}
            onClose={vi.fn()}
            onUpdateNode={vi.fn(() => ({ ok: true as const }))}
            onDeleteEdge={vi.fn()}
            onRefreshPreview={vi.fn()}
          />
        </GraphProvider>,
      )

      const firstColumns = transformEditorProps.at(-1)?.upstreamColumns

      rerender(
        <GraphProvider requestScope={documentRequestScope} allNodes={[{ ...upstreamNode }, updatedTransformNode]} edges={edges}>
          <NodePanel
            node={updatedTransformNode}
            onClose={vi.fn()}
            onUpdateNode={vi.fn(() => ({ ok: true as const }))}
            onDeleteEdge={vi.fn()}
            onRefreshPreview={vi.fn()}
          />
        </GraphProvider>,
      )

      expect(transformEditorProps).toHaveLength(2)
      expect(transformEditorProps.at(-1)?.upstreamColumns).toBe(firstColumns)
    })

    it("refreshes memoized upstreamColumns when upstream preview columns change in graph context", () => {
      const transformNode = makeNode({
        id: "polars_1",
        data: { label: "Transform", description: "", nodeType: "polars", config: {} },
      })
      const upstreamNode = makeNode({
        id: "up_1",
        data: {
          label: "Source",
          description: "",
          nodeType: "dataInput",
          config: {},
          _columns: [{ name: "age", dtype: "Int64" }],
        },
      })
      const updatedUpstreamNode = makeNode({
        id: "up_1",
        data: {
          label: "Source",
          description: "",
          nodeType: "dataInput",
          config: {},
          _columns: [
            { name: "age", dtype: "Int64" },
            { name: "income", dtype: "Float64" },
          ],
        },
      })
      const edges: SimpleEdge[] = [{ id: "e1", source: "up_1", target: "polars_1" }]

      const { rerender } = render(
        <GraphProvider requestScope={documentRequestScope} allNodes={[upstreamNode, transformNode]} edges={edges}>
          <NodePanel
            node={transformNode}
            onClose={vi.fn()}
            onUpdateNode={vi.fn(() => ({ ok: true as const }))}
            onDeleteEdge={vi.fn()}
            onRefreshPreview={vi.fn()}
          />
        </GraphProvider>,
      )

      const firstColumns = transformEditorProps.at(-1)?.upstreamColumns

      rerender(
        <GraphProvider requestScope={documentRequestScope} allNodes={[updatedUpstreamNode, transformNode]} edges={edges}>
          <NodePanel
            node={transformNode}
            onClose={vi.fn()}
            onUpdateNode={vi.fn(() => ({ ok: true as const }))}
            onDeleteEdge={vi.fn()}
            onRefreshPreview={vi.fn()}
          />
        </GraphProvider>,
      )

      const nextColumns = transformEditorProps.at(-1)?.upstreamColumns
      expect(nextColumns).not.toBe(firstColumns)
      expect(nextColumns).toEqual([
        { name: "age", dtype: "Int64" },
        { name: "income", dtype: "Float64" },
      ])
    })

    it("dedupes upstream columns by name while preserving first upstream edge order", () => {
      const upstreamA = makeNode({
        id: "up_a",
        data: {
          label: "Source A",
          description: "",
          nodeType: "dataInput",
          config: {},
          _columns: [
            { name: "age", dtype: "Int64" },
            { name: "income", dtype: "Float64" },
          ],
        },
      })
      const upstreamB = makeNode({
        id: "up_b",
        data: {
          label: "Source B",
          description: "",
          nodeType: "dataInput",
          config: {},
          _columns: [
            { name: "income", dtype: "Decimal" },
            { name: "region", dtype: "Utf8" },
          ],
        },
      })
      const bandingNode = makeNode({
        id: "band_1",
        data: { label: "Band", description: "", nodeType: "banding", config: {} },
      })
      const edges: SimpleEdge[] = [
        { id: "e1", source: "up_a", target: "band_1" },
        { id: "e2", source: "up_b", target: "band_1" },
      ]

      renderPanel({
        node: bandingNode,
        edges,
        allNodes: [upstreamA, upstreamB, bandingNode],
      })

      expect(bandingEditorProps.at(-1)?.upstreamColumns).toEqual([
        { name: "age", dtype: "Int64" },
        { name: "income", dtype: "Float64" },
        { name: "region", dtype: "Utf8" },
      ])
    })

    it("gives a drilled banding fed by the submodel's Input card that port's columns, still after adding a factor", () => {
      const policy = [{ name: "policy_id", dtype: "String" }, { name: "age", dtype: "Int64" }]
      const children = [
        makeIdentifiedNode("bands", "banding", { data: { label: "bands", nodeType: "banding", config: { factors: [] } } }),
      ]
      const view = buildSubmodelViewGraph({
        submodelName: "pricing",
        instanceId: "pricing",
        definition: {
          definitionId: "definition_pricing",
          file: "modules/pricing.py",
          graph: { nodes: children, edges: [] },
          inputPorts: [{ name: "policy", targets: [{ nodeId: "bands", handleId: null }] }],
          outputPorts: [{ name: "banded", source: { nodeId: "bands", handleId: null } }],
        },
        childNodes: children,
        childEdges: [],
        parentNodes: [
          factoryNode("workbench"),
          factoryNode("pricing", "submodel", { data: { label: "pricing", nodeType: "submodel", config: { definition_id: "definition_pricing", alias: "pricing" } } }),
        ],
        parentEdges: [{ id: "feed", source: "workbench", sourceHandle: "policy_frame", target: "pricing", targetHandle: "in__policy" }],
      })
      // Navigation names the Input card's handles once the view is built.
      const viewNodes = view.nodes.map((node) => (node.type === "submodelPort"
        ? { ...node, data: { ...node.data, _sourceHandleInputNames: { policy: "policy" } } }
        : node))
      // Previewing the banding answers under runtime keys, each addressed, with the
      // parent's frames and the Input card port they feed.
      const previewed = applyPreviewResultColumnsToNodes(viewNodes, "bands", makePreviewResponse({
        node_columns: { "submodel_runtime/pricing/bands": policy },
        node_frame_columns: { workbench: { policy_frame: policy } },
        node_addresses: {
          ...rootAddresses("workbench"),
          "submodel_runtime/pricing/bands": { occurrence: "pricing", node_id: "bands", label: "bands" },
        },
        occurrence_ports: [occurrencePort("pricing", "input", "policy", { key: "workbench", handle: "policy_frame" })],
      }), "live", 1, "pricing", "submodel_runtime/pricing/bands")
      const allNodes = previewed.map(toSimpleNode)
      const edges = view.edges.map(toSimpleEdge)
      const bands = allNodes.find((node) => node.id === "bands")!

      const { props, rerender } = renderPanel({ node: bands, edges, allNodes })
      expect(bandingEditorProps.at(-1)?.upstreamColumns).toEqual(policy)

      // Add banding clears the banding's own preview, never its input's.
      const onUpdate = bandingEditorProps.at(-1)?.onUpdate as (key: string, value: unknown) => void
      act(() => { onUpdate("factors", [{ banding: "breakpoints", column: "", output_column: "", rules: [] }]) })
      const [, edited] = (props.onUpdateNode as ReturnType<typeof vi.fn>).mock.calls.at(-1) as [string, SimpleNode["data"]]
      const editedBands = { ...bands, data: edited }
      const editedNodes = allNodes.map((node) => (node.id === "bands" ? editedBands : node))
      rerender(
        <GraphProvider requestScope={documentRequestScope} allNodes={editedNodes} edges={edges}>
          <NodePanel {...props} node={editedBands} />
        </GraphProvider>,
      )
      expect(edited._columns).toBeUndefined()
      expect(bandingEditorProps.at(-1)?.upstreamColumns).toEqual(policy)
    })

    it("passes upstream columns to ModellingConfig when upstream nodes have _columns", () => {
      const upstreamNode = makeNode({
        id: "up_1",
        data: {
          label: "Source",
          description: "",
          nodeType: "dataInput",
          config: {},
          _columns: [
            { name: "age", dtype: "Int64" },
            { name: "income", dtype: "Float64" },
          ],
        },
      })
      const modellingNode = makeNode({
        id: "mod_1",
        data: { label: "Model", description: "", nodeType: "modelling", config: {} },
      })
      const edges: SimpleEdge[] = [{ id: "e1", source: "up_1", target: "mod_1" }]

      renderPanel({
        node: modellingNode,
        edges,
        allNodes: [upstreamNode, modellingNode],
      })

      // ModellingConfig is mocked — it still renders, but the fact that it renders
      // (and not the fallback) confirms the node type dispatch works with edges present
      expect(screen.getByTestId("ModellingConfig")).toBeInTheDocument()
      expect(modellingConfigProps.at(-1)?.upstreamColumns).toEqual([
        { name: "age", dtype: "Int64" },
        { name: "income", dtype: "Float64" },
      ])
    })

    it("falls back to node own _columns when no upstream edges exist for modelling", () => {
      const modellingNode = makeNode({
        id: "mod_1",
        data: {
          label: "Model",
          description: "",
          nodeType: "modelling",
          config: {},
          _columns: [{ name: "fallback_col", dtype: "Utf8" }],
        },
      })

      renderPanel({
        node: modellingNode,
        edges: [],
        allNodes: [modellingNode],
      })

      expect(screen.getByTestId("ModellingConfig")).toBeInTheDocument()
      expect(modellingConfigProps.at(-1)?.upstreamColumns).toEqual([
        { name: "fallback_col", dtype: "Utf8" },
      ])
    })
  })
})

describe("scoped editing in degraded documents", () => {
  afterEach(cleanup)
  beforeEach(() => {
    useDocumentStatusStore.getState().reset()
  })

  const scopedNode = () => makeNode({
    id: "scoped@1",
    data: {
      label: "Scoped",
      description: "",
      nodeType: "polars",
      config: { code: "df = source" },
      _loadAvailability: "blocked",
      _loadBlockingPath: ["source_a", "Scoped"],
      _scopedEditable: true,
      _sourceFile: "main.py",
      _recoveryId: "scoped@1",
    },
  })

  it("mounts the normal editor with a scoped save for a blocked scoped_editable node", () => {
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded",
    }))
    renderPanel({ scopedSave: vi.fn(async () => ({ ok: true as const })), node: scopedNode() })
    expect(screen.queryByTestId("node-recovery-diagnostics")).not.toBeInTheDocument()
    expect(screen.getByTestId("node-panel-editor")).toBeInTheDocument()
    expect(screen.getByTestId("node-recovery-status")).toHaveTextContent(
      "Blocked by an unavailable upstream node",
    )
    expect(screen.getByTestId("node-scoped-save")).toBeEnabled()
  })

  it("keeps the recovery inspector for a blocked node without scoped editing", () => {
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded",
    }))
    const node = scopedNode()
    ;(node.data as Record<string, unknown>)._scopedEditable = false
    renderPanel({ node })
    expect(screen.getByTestId("node-recovery-diagnostics")).toBeInTheDocument()
  })

  it("freezes the editor while a scoped save is in flight", async () => {
    let release!: (value: { ok: boolean }) => void
    const scopedSave = vi.fn(
      () => new Promise<{ ok: boolean }>((resolve) => { release = resolve }),
    )
    renderPanel({ scopedSave, node: scopedNode() })
    const editor = screen.getByTestId("node-panel-editor")
    expect(editor).toHaveAttribute("aria-readonly", "false")
    fireEvent.click(screen.getByTestId("node-scoped-save"))
    expect(screen.getByTestId("node-scoped-save")).toBeDisabled()
    expect(editor).toHaveAttribute("aria-readonly", "true")
    await act(async () => {
      release({ ok: true })
    })
    expect(screen.getByTestId("node-scoped-save")).toBeEnabled()
    expect(editor).toHaveAttribute("aria-readonly", "false")
  })

  it("runs the scoped save and surfaces a failed save", async () => {
    const scopedSave = vi.fn(async () => ({ ok: false as const, error: "stale revision" }))
    renderPanel({ scopedSave, node: scopedNode() })
    fireEvent.click(screen.getByTestId("node-scoped-save"))
    expect(scopedSave).toHaveBeenCalledTimes(1)
    expect(await screen.findByRole("alert")).toHaveTextContent("stale revision")
  })

  it("lists the document's completeness entries for the selected node", () => {
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      load_status: "degraded",
      completeness: [
        { element_id: "scoped@1", path: "path", code: "required", message: "Format 'parquet' requires a non-empty 'path'." },
        { element_id: "other@2", path: "path", code: "required", message: "Unrelated." },
      ],
    }))
    renderPanel({ scopedSave: vi.fn(async () => ({ ok: true as const })), node: scopedNode() })
    const status = screen.getByTestId("node-recovery-status")
    expect(status).toHaveTextContent("Missing required values")
    expect(status).toHaveTextContent("requires a non-empty 'path'")
    expect(status).not.toHaveTextContent("Unrelated.")
  })

  it("shows what a recover could not fix, once, beside the document's own gaps", async () => {
    const { useRecoverySummaryStore } = await import("../../stores/useRecoverySummaryStore")
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument({
      completeness: [
        { element_id: "scoped@1", path: "path", code: "required", message: "Format 'parquet' requires a non-empty 'path'." },
      ],
    }))
    const documentSourceFile = useDocumentStatusStore.getState().sourceFile
    useRecoverySummaryStore.getState().reset()
    useRecoverySummaryStore.getState().recordSummary({
      sourceFile: documentSourceFile,
      recoveryId: "scoped@1",
      fieldChanges: [{ path: "/steps", outcome: "defaulted", reason: "Invalid value replaced." }],
      completeness: [
        { element_id: "scoped@1", path: "/", code: "incomplete_range", message: "Scenario range and step_count are required." },
        { element_id: "scoped@1", path: "path", code: "required", message: "Format 'parquet' requires a non-empty 'path'." },
      ],
      previousConfig: null,
      changes: [{ path: "main.py", operation: "update", description: "Regenerate.", diff: "", diff_truncated: false }],
    })
    const node = scopedNode()
    ;(node.data as Record<string, unknown>)._loadAvailability = "ready"
    delete (node.data as Record<string, unknown>)._loadBlockingPath
    renderPanel({ node })
    const status = screen.getByTestId("node-recovery-status")
    expect(status).toHaveTextContent("Still to complete:")
    expect(status).toHaveTextContent("Scenario range and step_count are required.")
    expect(screen.getAllByText(/requires a non-empty 'path'/)).toHaveLength(1)
  })

  it("shows and dismisses the transient recovery summary", async () => {
    const { useRecoverySummaryStore } = await import("../../stores/useRecoverySummaryStore")
    useDocumentStatusStore.getState().loadDocumentStatus(makePipelineEditorDocument())
    const documentSourceFile = useDocumentStatusStore.getState().sourceFile
    useRecoverySummaryStore.getState().reset()
    useRecoverySummaryStore.getState().recordSummary({
      sourceFile: documentSourceFile,
      recoveryId: "scoped@1",
      fieldChanges: [
        { path: "/path", outcome: "retained", reason: "Valid under the current contract." },
        { path: "/cacheMode", outcome: "removed", reason: "Retired field." },
      ],
      completeness: [],
      previousConfig: { cacheMode: "snapshot" },
      changes: [{ path: "main.py", operation: "update", description: "Regenerate.", diff: "-a / +b", diff_truncated: false }],
    })
    const node = scopedNode()
    ;(node.data as Record<string, unknown>)._loadAvailability = "ready"
    delete (node.data as Record<string, unknown>)._loadBlockingPath
    renderPanel({ node })
    const status = screen.getByTestId("node-recovery-status")
    expect(status).toHaveTextContent("Recovered: 1 retained, 0 defaulted, 0 need input, 1 removed.")
    expect(status).toHaveTextContent("Previous configuration")
    expect(status).toHaveTextContent("Source diff")
    fireEvent.click(screen.getByRole("button", { name: "Dismiss recovery summary" }))
    expect(Object.keys(useRecoverySummaryStore.getState().summaries)).toHaveLength(0)
    expect(screen.queryByText(/Recovered: 1 retained/)).not.toBeInTheDocument()
  })

  it("opens the recovery inspector for a blocked downstream node fed by an unknown source decorator without executable input identities", () => {
    const rawDto = makePipelineEditorDocument({
      load_status: "degraded",
      diagnostics: [
        {
          diagnostic_id: "diag_unknown_decorator",
          code: "unknown_decorator",
          severity: "error",
          scope: "node",
          message: "Decorator '@pipeline.unknown_source' is not a supported Haute node type.",
          element_id: "source_a",
          source_file: "main.py",
          source_span: null,
          remediation: "Replace the decorator with a supported Haute node decorator.",
          incident_id: "inc-unknown-1",
        },
      ],
      recoveryNodes: [
        {
          recovery_id: "source_a",
          authored_id: "source_a",
          label: "source_a",
          decorator_name: "unknown_source",
          node_type: null,
          description: "",
          availability: "unavailable",
          display_position: { x: 0, y: 0 },
          config: {},
          config_reference: null,
          function_name: "source_a",
          default_input_name: null,
          source_handle_input_names: {},
          source_file: "main.py",
          source_span: null,
          diagnostic_ids: ["diag_unknown_decorator"],
          blocking_path: [],
          editor: { steps_error: null, steps_discarded: null },
          scoped_editable: false,
        },
        {
          recovery_id: "downstream",
          authored_id: "downstream",
          label: "downstream",
          decorator_name: "polars",
          node_type: "polars",
          description: "",
          availability: "blocked",
          display_position: { x: 300, y: 0 },
          config: { code: "df = source_a" },
          config_reference: null,
          function_name: "downstream",
          default_input_name: "downstream",
          source_handle_input_names: {},
          source_file: "main.py",
          source_span: null,
          diagnostic_ids: ["diag_unknown_decorator"],
          blocking_path: ["source_a", "downstream"],
          editor: { steps_error: null, steps_discarded: null },
          scoped_editable: true,
        },
      ],
      recoveryEdges: [
        {
          recovery_id: "e_source_a_downstream",
          source_recovery_id: "source_a",
          target_recovery_id: "downstream",
          source_authored_id: "source_a",
          target_authored_id: "downstream",
          source_handle: null,
          target_handle: null,
          input_name: null,
          availability: "blocked",
          source_span: null,
          diagnostic_ids: ["diag_unknown_decorator"],
          blocking_path: ["source_a", "downstream"],
        },
      ],
    })
    const parsedDoc = readEditorDocument(rawDto)
    useDocumentStatusStore.getState().loadDocumentStatus(parsedDoc)
    const adapted = adaptPipelineEditorDocument(parsedDoc)
    const simpleNodes = adapted.nodes.map(toSimpleNode)
    const simpleEdges = adapted.edges.map(toSimpleEdge)
    const downstreamNode = simpleNodes.find((n) => n.id === "downstream")!

    renderPanel({
      node: downstreamNode,
      allNodes: simpleNodes,
      edges: simpleEdges,
      scopedSave: vi.fn(async () => ({ ok: true as const })),
    })

    const diagnosticsPanel = screen.getByTestId("node-recovery-diagnostics")
    expect(diagnosticsPanel).toBeInTheDocument()
    expect(diagnosticsPanel).toHaveTextContent("source_a → downstream")
    expect(diagnosticsPanel).toHaveTextContent(
      "Decorator '@pipeline.unknown_source' is not a supported Haute node type.",
    )
    expect(screen.queryByTestId("node-panel-editor")).not.toBeInTheDocument()
  })

  it("keeps strict input identity validation for ready nodes", () => {
    const brokenSource: SimpleNode = {
      id: "source_a",
      data: {
        label: "source_a",
        description: "",
        nodeType: "polars",
        config: {},
        _defaultInputName: null,
      },
    }
    const readyDownstream = makeNode({
      id: "downstream",
      data: {
        label: "downstream",
        description: "",
        nodeType: "polars",
        config: {},
        _loadAvailability: "ready",
      },
    })
    const edge: SimpleEdge = {
      id: "e_source_a_downstream",
      source: "source_a",
      target: "downstream",
    }

    expect(() =>
      renderPanel({
        node: readyDownstream,
        allNodes: [brokenSource, readyDownstream],
        edges: [edge],
      }),
    ).toThrow(/has no authoritative default input identity/)
  })
})
