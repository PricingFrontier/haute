import { describe, it, expect, vi, afterEach, beforeEach } from "vitest"
import { act, render, screen, fireEvent, cleanup, waitFor, within } from "@testing-library/react"
import { useEffect, useRef, useState } from "react"
import OptimiserConfig from "../OptimiserConfig"
import { GraphProvider } from "../GraphContext"
import useNodeResultsStore from "../../stores/useNodeResultsStore"
import { hashConfig } from "../../utils/configHash"
import useSettingsStore from "../../stores/useSettingsStore"
import useUIStore, { type OptimiserPane } from "../../stores/useUIStore"
import useGraphStore from "../../stores/useGraphStore"
import { noteProjectInputsChanged } from "../../stores/projectInputs"
import useOptimiserPublishStore from "../../stores/useOptimiserPublishStore"
import { solveConfigHash } from "../optimiser/solveActions"
import type { SimpleNode, SimpleEdge } from "../editors/_shared"
import type { MlflowDestinationEntry, MlflowDestinationKey } from "../../api/types"
import { makeExecutionMetricsFixture } from "../../testSupport/executionMetricsFixture"
import { makeIdentifiedNode, makeSolveResult } from "../../test-utils/factories"
import type { Node } from "@xyflow/react"
import type { PipelineEdge, SubmodelDefinition } from "../../types/node"

// ── Mock API client ──
const mockSolveOptimiser = vi.fn()
const mockEstimateOptimiserSolve = vi.fn()
const mockStartOptimiserFrontierAutoRange = vi.fn()
const mockGetOptimiserFrontierAutoRangeStatus = vi.fn()
const mockCancelOptimiserFrontierAutoRange = vi.fn()
const mockCancelOptimiserSolve = vi.fn()
const mockSaveOptimiser = vi.fn()
const mockLogOptimiserToMlflow = vi.fn()
const mockSelectFrontierPoint = vi.fn()

vi.mock("../../api/client", () => ({
  solveOptimiser: (...args: unknown[]) => mockSolveOptimiser(...args),
  estimateOptimiserSolve: (...args: unknown[]) => mockEstimateOptimiserSolve(...args),
  startOptimiserFrontierAutoRange: (...args: unknown[]) => mockStartOptimiserFrontierAutoRange(...args),
  getOptimiserFrontierAutoRangeStatus: (...args: unknown[]) => mockGetOptimiserFrontierAutoRangeStatus(...args),
  cancelOptimiserFrontierAutoRange: (...args: unknown[]) => mockCancelOptimiserFrontierAutoRange(...args),
  cancelOptimiserSolve: (...args: unknown[]) => mockCancelOptimiserSolve(...args),
  saveOptimiser: (...args: unknown[]) => mockSaveOptimiser(...args),
  logOptimiserToMlflow: (...args: unknown[]) => mockLogOptimiserToMlflow(...args),
  selectFrontierPoint: (...args: unknown[]) => mockSelectFrontierPoint(...args),
}))

// ── Mock banding utilities ──
vi.mock("../../utils/banding", () => ({
  classifyBandingNode: vi.fn(() => ({
    levels: {},
    configuredOutputs: [],
    zeroLevelOutputs: [],
    zeroLevelIssues: [],
  })),
}))
import { classifyBandingNode } from "../../utils/banding"

// ── Mock hooks ──
const mockHandleAddConstraint = vi.fn()
const mockHandleRemoveConstraint = vi.fn()
const mockHandleConstraintColumnChange = vi.fn()
const mockHandleConstraintValueChange = vi.fn()
const mockHandleConstraintKindChange = vi.fn()

vi.mock("../../hooks/useDataInputColumns", () => ({
  useDataInputColumns: vi.fn(() => [
    { name: "premium", dtype: "Float64" },
    { name: "loss_ratio", dtype: "Float64" },
    { name: "volume", dtype: "Float64" },
  ]),
}))
import { useDataInputColumns } from "../../hooks/useDataInputColumns"
import { documentRequestScope } from "../../utils/requestGateway"
import { addressKey, childAddress } from "../../utils/nodeAddress"
import { makeOnlineFrontier } from "../optimiser/__tests__/fixtures"
const mockUseDataInputColumns = vi.mocked(useDataInputColumns)

vi.mock("../../hooks/useConstraintHandlers", () => ({
  useConstraintHandlers: vi.fn(() => ({
    handleAddConstraint: mockHandleAddConstraint,
    handleRemoveConstraint: mockHandleRemoveConstraint,
    handleConstraintColumnChange: mockHandleConstraintColumnChange,
    handleConstraintValueChange: mockHandleConstraintValueChange,
    handleConstraintKindChange: mockHandleConstraintKindChange,
  })),
}))

// ── MLflow inventory helpers ─────────────────────────────────────

type MlflowSlice = ReturnType<typeof useSettingsStore.getState>["mlflow"]

function mlflowEntry(
  key: MlflowDestinationKey,
  over: Partial<MlflowDestinationEntry> = {},
): MlflowDestinationEntry {
  return {
    key,
    configured: true,
    destination: "",
    config_source: "env",
    detail: "",
    probed: false,
    ok: false,
    category: "",
    ...over,
  }
}

const MLFLOW_DATABRICKS = mlflowEntry("databricks", {
  destination: "databricks://team",
  probed: true,
  ok: true,
})
const MLFLOW_SERVER = mlflowEntry("server", {
  destination: "http://mlflow.example:5000",
  config_source: "toml",
  probed: true,
  ok: true,
})
const MLFLOW_LOCAL = mlflowEntry("local", {
  destination: "C:/proj/mlruns",
  config_source: "default",
})
const MLFLOW_SERVER_UNCONFIGURED = mlflowEntry("server", {
  configured: false,
  destination: "",
  config_source: "",
  detail: "No MLflow server is configured. Set [mlflow] tracking_uri in haute.toml.",
})

/** Default inventory: local only, so nothing probes and auto is local. */
function setMlflowInventory(over: Partial<MlflowSlice> = {}): void {
  useSettingsStore.setState({
    mlflow: {
      status: "ready",
      installed: true,
      importable: true,
      destinations: [MLFLOW_LOCAL],
      detail: "",
      ...over,
    },
  })
}

// ── Default graph fixture ───────────────────────────────────────────
// Matches the pre-refactor `makeProps` fixture — a single upstream data-source
// node connected to the optimiser.  Tests can override via the `graph` option
// on makeProps, which is threaded through `<GraphProvider>` in tests.
const DEFAULT_GRAPH_NODES: SimpleNode[] = [
  {
    id: "input_1",
    data: { label: "Data Input", description: "", nodeType: "dataInput", config: {} },
  },
]
const DEFAULT_GRAPH_EDGES: SimpleEdge[] = [{ id: "e1", source: "input_1", target: "opt_1" }]

function withAuthoritativeInputIdentities(
  nodes: SimpleNode[],
  edges: SimpleEdge[],
): SimpleNode[] {
  return nodes.map((node) => {
    if (node.data.nodeType === "apiInput") {
      const handleNames = edges
        .filter((edge) => edge.source === node.id && typeof edge.sourceHandle === "string")
        .map((edge) => edge.sourceHandle as string)
      return {
        ...node,
        data: {
          ...node.data,
          _defaultInputName: null,
          _sourceHandleInputNames: Object.fromEntries(handleNames.map((name) => [name, name])),
        },
      }
    }
    return {
      ...node,
      data: {
        ...node.data,
        _defaultInputName: node.data._defaultInputName
          ?? node.data.label.replace(/[^A-Za-z0-9_]+/g, "_"),
        _sourceHandleInputNames: node.data._sourceHandleInputNames ?? {},
      },
    }
  })
}

// ── Default props ──
// The pane each describe block renders; `withPane` sets it per block.
let defaultPane: OptimiserPane = "data"
function withPane(pane: OptimiserPane) {
  beforeEach(() => {
    defaultPane = pane
  })
}

type MakePropsOverrides = Partial<Parameters<typeof OptimiserConfig>[0]> & {
  allNodes?: SimpleNode[]
  edges?: SimpleEdge[]
  submodels?: Record<string, unknown>
  preamble?: string
}

/**
 * Returns the component props plus the graph data, so tests can wrap
 * `<OptimiserConfig {...props} />` in `<GraphProvider requestScope={documentRequestScope} {...graph}>` at render
 * time.  Graph keys (allNodes/edges/submodels/preamble) live on the returned
 * object under `graph` — they're not spread onto the component.
 */
function makeProps(overrides: MakePropsOverrides = {}) {
  const {
    allNodes = DEFAULT_GRAPH_NODES,
    edges = DEFAULT_GRAPH_EDGES,
    submodels,
    preamble,
    ...componentOverrides
  } = overrides
  const componentProps = {
    nodeId: "opt_1",
    config: {
      mode: "online",
      objective: "premium",
      constraints: {},
    } as Record<string, unknown>,
    onUpdate: vi.fn(),
    accentColor: "var(--warning-strong)",
    activePane: defaultPane,
    upstreamColumns: [
      { name: "premium", dtype: "Float64" },
      { name: "loss_ratio", dtype: "Float64" },
      { name: "volume", dtype: "Float64" },
      { name: "quote_id", dtype: "String" },
      { name: "scenario_index", dtype: "Int64" },
      { name: "scenario_value", dtype: "Float64" },
    ],
    ...componentOverrides,
  }
  return {
    componentProps,
    graph: {
      allNodes: withAuthoritativeInputIdentities(allNodes, edges),
      edges,
      submodels,
      preamble,
    },
  }
}

/**
 * The editor bound to the UI store's remembered pane, as NodePanel binds it:
 * `showPane` and the Solve pane's Go to links switch panes mid-test.
 */
function PaneBoundConfig(props: Parameters<typeof OptimiserConfig>[0]) {
  const remembered = useUIStore((state) => state.optimiserPanes[props.nodeId])
  return <OptimiserConfig {...props} activePane={remembered ?? props.activePane} />
}

function showPane(pane: OptimiserPane) {
  act(() => {
    useUIStore.getState().setOptimiserPane("opt_1", pane)
  })
}

/**
 * Renders OptimiserConfig wrapped in a GraphProvider seeded with the graph
 * data from `makeProps`.  This mirrors the production wiring in App.tsx.
 */
function renderConfig(made: ReturnType<typeof makeProps>) {
  return render(
    <GraphProvider requestScope={documentRequestScope}
      allNodes={made.graph.allNodes}
      edges={made.graph.edges}
      submodels={made.graph.submodels}
      preamble={made.graph.preamble}
    >
      <PaneBoundConfig {...made.componentProps} />
    </GraphProvider>,
  )
}

/**
 * Put the pipeline `made` describes in the graph store, which every request reads
 * its document from: its graph's nodes and edges, and the optimiser with its config.
 */
function loadDocument(made: ReturnType<typeof makeProps>) {
  const storeNode = (node: SimpleNode): Node => (
    { id: node.id, type: node.data.nodeType, position: { x: 0, y: 0 }, data: node.data }
  )
  const optimiser: SimpleNode = {
    id: made.componentProps.nodeId,
    data: { label: "Optimiser", description: "", nodeType: "optimiser", config: made.componentProps.config },
  }
  useGraphStore.getState().loadGraphSnapshot({
    nodes: [...made.graph.allNodes, optimiser].map(storeNode),
    edges: made.graph.edges as PipelineEdge[],
    preamble: made.graph.preamble ?? "",
    submodels: made.graph.submodels ?? {},
  })
}

function renderStatefulConfig(
  made: ReturnType<typeof makeProps>,
  onUpdateSpy = vi.fn(),
) {
  function StatefulConfig() {
    const [config, setConfig] = useState(made.componentProps.config)
    const configRef = useRef(config)
    useEffect(() => {
      configRef.current = config
    }, [config])
    const handleUpdate = (keyOrUpdates: string | Record<string, unknown>, value?: unknown) => {
      const currentConfig = configRef.current
      if (typeof keyOrUpdates === "string") {
        onUpdateSpy(keyOrUpdates, value)
        setConfig({ ...currentConfig, [keyOrUpdates]: value })
      } else {
        onUpdateSpy(keyOrUpdates)
        setConfig({ ...currentConfig, ...keyOrUpdates })
      }
      return { ok: true as const }
    }

    return (
      <GraphProvider requestScope={documentRequestScope}
        allNodes={made.graph.allNodes}
        edges={made.graph.edges}
        submodels={made.graph.submodels}
        preamble={made.graph.preamble}
      >
        <PaneBoundConfig
          {...made.componentProps}
          config={config}
          onUpdate={handleUpdate}
        />
      </GraphProvider>
    )
  }

  return render(<StatefulConfig />)
}

// ── Store reset ──
const INITIAL_STRUCTURAL_VERSION = useGraphStore.getState().structuralVersion

beforeEach(() => {
  defaultPane = "data"
  useGraphStore.getState().resetForTests()
  useGraphStore.setState({ structuralVersion: INITIAL_STRUCTURAL_VERSION })
  useUIStore.setState({ optimiserPanes: {} })
  useOptimiserPublishStore.setState({ byResultKey: {} })
  useNodeResultsStore.setState({
    solveJobs: {},
    solveResults: {},
  })
  useSettingsStore.setState({
    openSections: {},
    _confirmedPipelineSettings: null,
  })
  setMlflowInventory()
  mockSolveOptimiser.mockReset()
  // Never-resolving promise so tests don't race with the estimate's async
  // settlement — mirrors the ModellingConfig.test.tsx pattern.
  mockEstimateOptimiserSolve.mockReset().mockReturnValue(new Promise(() => {}))
  mockStartOptimiserFrontierAutoRange.mockReset()
  mockGetOptimiserFrontierAutoRangeStatus.mockReset()
  mockCancelOptimiserFrontierAutoRange.mockReset()
  mockHandleAddConstraint.mockReset()
  mockHandleRemoveConstraint.mockReset()
  mockHandleConstraintColumnChange.mockReset()
  mockHandleConstraintValueChange.mockReset()
  mockUseDataInputColumns.mockReset().mockReturnValue([
    { name: "premium", dtype: "Float64" },
    { name: "loss_ratio", dtype: "Float64" },
    { name: "volume", dtype: "Float64" },
    { name: "quote_id", dtype: "String" },
    { name: "scenario_index", dtype: "Int64" },
    { name: "scenario_value", dtype: "Float64" },
  ])
  vi.mocked(classifyBandingNode).mockReset()
  vi.mocked(classifyBandingNode).mockReturnValue({
    levels: {},
    configuredOutputs: [],
    zeroLevelOutputs: [],
    zeroLevelIssues: [],
  })
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

// ═══════════════════════════════════════════════════════════════════
// Mode toggle
// ═══════════════════════════════════════════════════════════════════

describe("OptimiserConfig", () => {
  describe("Mode toggle", () => {
    withPane("data")

    it("renders with online mode selected by default", () => {
      renderConfig(makeProps())
      const onlineBtn = screen.getByRole("button", { name: "Online" })
      // Online button should have the active orange background
      expect(onlineBtn).toHaveStyle({ color: "var(--warning-strong)" })
    })

    it("renders ratebook mode as active when config.mode is ratebook", () => {
      renderConfig(makeProps({ config: { mode: "ratebook", objective: "premium", constraints: {} } }))
      const ratebookBtn = screen.getByRole("button", { name: "Ratebook" })
      expect(ratebookBtn).toHaveStyle({ color: "var(--warning-strong)" })
    })

    it("clicking ratebook calls onUpdate with mode ratebook", () => {
      const props = makeProps()
      renderConfig(props)
      fireEvent.click(screen.getByRole("button", { name: "Ratebook" }))
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith("mode", "ratebook")
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Input / Objective selection
  // ═══════════════════════════════════════════════════════════════════

  describe("Input / Objective selection", () => {
    withPane("data")

    it("uses distinct executable edge input names for optimiser selectors", () => {
      const props = makeProps({
        config: { mode: "ratebook", data_input: "quote_info", banding_source: "Banding_node", objective: "premium", constraints: {} },
        allNodes: [
          { id: "api", data: { label: "Quote API", description: "", nodeType: "apiInput", config: {} } },
          { id: "banding", data: { label: "Banding node", description: "", nodeType: "banding", config: {} } },
        ],
        edges: [
          { id: "quotes", source: "api", sourceHandle: "quote_info", target: "opt_1" },
          { id: "drivers", source: "api", sourceHandle: "driver_info", target: "opt_1" },
          { id: "banding-edge", source: "banding", target: "opt_1" },
        ],
      })
      renderConfig(props)

      const selects = screen.getAllByRole("combobox") as HTMLSelectElement[]
      expect(selects[0]).toHaveValue("quote_info")
      expect(Array.from(selects[0].options).map((option) => [option.value, option.text])).toEqual(
        expect.arrayContaining([["quote_info", "quote_info"], ["driver_info", "driver_info"]]),
      )

      showPane("factors")
      expect(screen.getByRole("combobox", { name: "Rating Factor Source" })).toHaveValue("Banding_node")
    })

    it("shows input node selector with connected nodes", () => {
      renderConfig(makeProps())
      // The dropdown should contain the connected node option
      expect(screen.getByText("Data_Input")).toBeInTheDocument()
    })

    it("shows 'No inputs connected' when no edges exist", () => {
      renderConfig(makeProps({ edges: [] }))
      expect(screen.getByText(/No inputs connected/)).toBeInTheDocument()
    })

    it("rejects a stale exact data-input selection even when one input remains", () => {
      renderConfig(makeProps({
        config: {
          mode: "online",
          data_input: "removed_input",
          objective: "premium",
          constraints: {},
        },
      }))

      expect(screen.getByRole("alert")).toHaveTextContent(
        "The configured Objectives & Constraints input is not connected.",
      )
      expect(screen.getByRole("option", { name: "Missing input" })).toBeInTheDocument()
      showPane("solve")
      expect(screen.getByRole("button", { name: /Optimise/ })).toBeDisabled()
      expect(screen.getByRole("alert")).toHaveTextContent(
        "The selected Objectives & Constraints input is not connected.",
      )
      expect(mockUseDataInputColumns).toHaveBeenCalledWith(
        "",
        expect.any(Array),
        expect.any(Array),
        undefined,
        undefined,
        expect.any(Object),
      )
    })

    it("rejects a falsey non-string data-input selector instead of inferring one input", () => {
      renderConfig(makeProps({
        config: {
          mode: "online",
          data_input: 0,
          objective: "premium",
          constraints: {},
        },
      }))

      expect(screen.getByRole("alert")).toHaveTextContent(
        "The configured Objectives & Constraints input must be an input name.",
      )
      showPane("solve")
      expect(screen.getByRole("button", { name: /Optimise/ })).toBeDisabled()
      expect(screen.getByRole("alert")).toHaveTextContent(
        "The Objectives & Constraints input must be an input name.",
      )
      expect(mockUseDataInputColumns).toHaveBeenCalledWith(
        "",
        expect.any(Array),
        expect.any(Array),
        undefined,
        undefined,
        expect.any(Object),
      )
    })

    it("objective column dropdown lists data input columns", () => {
      renderConfig(makeProps())
      // Upstream columns are supplied by NodePanel and should populate
      // the objective select without needing a schema-preview request.
      // These appear as options in the objective select
      const options = screen.getAllByText(/premium/)
      expect(options.length).toBeGreaterThanOrEqual(1)
      expect(screen.getByText(/loss_ratio \(Float64\)/)).toBeInTheDocument()
      expect(screen.getByText(/volume \(Float64\)/)).toBeInTheDocument()
    })

    it("disables data-input column fetches when upstream columns exist", () => {
      const props = makeProps({
        config: {
          mode: "online",
          data_input: "Data_Input",
          objective: "expected_margin",
          constraints: {},
        },
        upstreamColumns: [{ name: "expected_margin", dtype: "Float64" }],
      })

      renderConfig(props)

      expect(mockUseDataInputColumns).toHaveBeenCalledWith(
        "opt_1",
        props.graph.allNodes,
        props.graph.edges,
        undefined,
        undefined,
        {
          enabled: false,
          fallbackColumns: props.componentProps.upstreamColumns,
        },
      )
    })

    it("fetches the selected optimiser input without mixing multi-input upstream columns", () => {
      const dataInputNode = {
        id: "input_1",
        data: {
          label: "Data Input",
          description: "",
          nodeType: "dataInput",
          config: {},
          _columns: [{ name: "expected_margin", dtype: "Float64" }],
        },
      } satisfies SimpleNode
      const bandingNode = {
        id: "rating_factors",
        data: {
          label: "Rating Factors",
          description: "",
          nodeType: "banding",
          config: {},
          _columns: [{ name: "rating_factor_only", dtype: "Utf8" }],
        },
      } satisfies SimpleNode
      const props = makeProps({
        config: {
          mode: "online",
          data_input: "Data_Input",
          objective: "expected_margin",
          constraints: {},
        },
        allNodes: [dataInputNode, bandingNode],
        edges: [
          { id: "e1", source: "input_1", target: "opt_1" },
          { id: "e2", source: "rating_factors", target: "opt_1" },
        ],
        upstreamColumns: [
          { name: "expected_margin", dtype: "Float64" },
          { name: "rating_factor_only", dtype: "Utf8" },
        ],
      })

      renderConfig(props)

      expect(mockUseDataInputColumns).toHaveBeenCalledWith(
        "opt_1",
        props.graph.allNodes,
        props.graph.edges,
        undefined,
        undefined,
        {
          enabled: true,
          fallbackColumns: [],
        },
      )
      expect(screen.queryByText(/rating_factor_only \(Utf8\)/)).not.toBeInTheDocument()
    })

    it("defers data-input column fetches while the selected preview is loading", () => {
      const props = makeProps({
        config: {
          mode: "online",
          data_input: "Data_Input",
          objective: "expected_margin",
          constraints: {},
        },
        upstreamColumns: [],
        deferColumnFetch: true,
      } as unknown as MakePropsOverrides)

      renderConfig(props)

      expect(mockUseDataInputColumns).toHaveBeenCalledWith(
        "opt_1",
        props.graph.allNodes,
        props.graph.edges,
        undefined,
        undefined,
        {
          enabled: false,
          fallbackColumns: [],
        },
      )
      expect(mockEstimateOptimiserSolve).not.toHaveBeenCalled()
    })

    it("objective change calls onUpdate with objective key", () => {
      const props = makeProps()
      renderConfig(props)
      // Find the objective select — it has the "Select objective..." placeholder
      const selects = screen.getAllByRole("combobox")
      const objectiveSelect = selects.find(s =>
        Array.from(s.querySelectorAll("option")).some(o => o.textContent === "Select objective..."),
      )!
      fireEvent.change(objectiveSelect, { target: { value: "loss_ratio" } })
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith("objective", "loss_ratio")
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Ratebook mode specific
  // ═══════════════════════════════════════════════════════════════════

  describe("Ratebook mode", () => {
    withPane("factors")

    it("shows Rating Factor Source section in ratebook mode", () => {
      renderConfig(makeProps({ config: { mode: "ratebook", objective: "premium", constraints: {} } }))
      expect(screen.getByText("Rating Factor Source")).toBeInTheDocument()
    })

    it("shows 'No Banding nodes found' when no banding nodes connected", () => {
      renderConfig(makeProps({ config: { mode: "ratebook", objective: "premium", constraints: {} } }))
      expect(screen.getByText(/No Banding nodes found/)).toBeInTheDocument()
    })

    it("warns when an explicit Banding source is no longer directly connected", () => {
      renderConfig(makeProps({
        config: { mode: "ratebook", objective: "premium", constraints: {}, banding_source: "removed_banding" },
        allNodes: [
          { id: "input_1", data: { label: "Data Input", description: "", nodeType: "dataInput", config: {} } },
          { id: "banding_1", data: { label: "Banding", description: "", nodeType: "banding", config: {} } },
        ],
        edges: [{ id: "e1", source: "banding_1", target: "opt_1" }],
      }))
      expect(screen.getByRole("alert")).toHaveTextContent(/removed_banding/)
    })

    it("treats a whitespace-decorated Banding input name as stale", () => {
      vi.mocked(classifyBandingNode).mockReturnValue({
        levels: { age_band: ["Young"] },
        configuredOutputs: ["age_band"],
        zeroLevelOutputs: [],
        zeroLevelIssues: [],
      })
      renderConfig(makeProps({
        config: {
          mode: "ratebook",
          objective: "premium",
          constraints: {},
          banding_source: " Age_Vehicle_Banding ",
          factor_columns: [["age_band"]],
        },
        allNodes: [
          { id: "input_1", data: { label: "Data Input", description: "", nodeType: "dataInput", config: {} } },
          { id: "banding_1", data: { label: "Age Vehicle Banding", description: "", nodeType: "banding", config: {} } },
        ],
        edges: [
          { id: "e1", source: "input_1", target: "opt_1" },
          { id: "e2", source: "banding_1", target: "opt_1" },
        ],
      }))

      expect(screen.getByRole("alert")).toHaveTextContent(/Age_Vehicle_Banding/)
    })

    it("does not rewrite a falsey non-string Banding selector to the sole input", () => {
      const made = makeProps({
        config: {
          mode: "ratebook",
          data_input: "Data_Input",
          objective: "premium",
          constraints: {},
          banding_source: 0,
        },
        allNodes: [
          { id: "input_1", data: { label: "Data Input", description: "", nodeType: "dataInput", config: {} } },
          { id: "banding_1", data: { label: "Banding", description: "", nodeType: "banding", config: {} } },
        ],
        edges: [
          { id: "e1", source: "input_1", target: "opt_1" },
          { id: "e2", source: "banding_1", target: "opt_1" },
        ],
      })

      renderConfig(made)

      expect(screen.getByRole("alert")).toHaveTextContent(
        "The configured Rating Factor Source must be an input name.",
      )
      expect(made.componentProps.onUpdate).not.toHaveBeenCalledWith(
        "banding_source",
        "Banding",
      )
      showPane("solve")
      expect(screen.getByRole("button", { name: /Optimise/ })).toBeDisabled()
      expect(screen.getByRole("alert")).toHaveTextContent("The Rating Factor Source must be an input name.")
    })

    it("warns for zero-level outputs while keeping healthy factor controls", () => {
      vi.mocked(classifyBandingNode).mockReturnValue({
        levels: { healthy_band: ["Yes"] }, configuredOutputs: ["healthy_band", "empty_band"],
        zeroLevelOutputs: ["empty_band"], zeroLevelIssues: [{ outputColumn: "empty_band" }],
      })
      renderConfig(makeProps({
        config: { mode: "ratebook", objective: "premium", constraints: {}, banding_source: "Banding" },
        allNodes: [
          { id: "banding_1", data: { label: "Banding", description: "", nodeType: "banding", config: {} } },
        ],
        edges: [{ id: "e1", source: "banding_1", target: "opt_1" }],
      }))
      expect(screen.getByRole("alert")).toHaveTextContent(/empty_band/)
      expect(screen.getByText("healthy_band")).toBeInTheDocument()
    })

    it("shows banding source selector when banding nodes are connected", () => {
      vi.mocked(classifyBandingNode).mockReturnValue({
        levels: { age: ["1", "2", "3"], region: ["A", "B"] },
        configuredOutputs: ["age", "region"],
        zeroLevelOutputs: [],
        zeroLevelIssues: [],
      })

      renderConfig(makeProps({
            config: { mode: "ratebook", objective: "premium", constraints: {} },
            allNodes: [
              { id: "input_1", data: { label: "Data Input", description: "", nodeType: "dataInput", config: {} } },
              { id: "banding_1", data: { label: "My Banding", description: "", nodeType: "banding", config: {} } },
            ],
            edges: [
              { id: "e1", source: "input_1", target: "opt_1" },
              { id: "e2", source: "banding_1", target: "opt_1" },
            ],
          }))
      // The exact executable name appears in the select option; use getAllByText since
      // banding factor buttons may also render the label
      expect(screen.getAllByText("My_Banding").length).toBeGreaterThanOrEqual(1)
    })

    it("auto-selects all banding factors for a loaded ratebook config with no factor_columns key", async () => {
      vi.mocked(classifyBandingNode).mockReturnValue({
        levels: {
          channel_band: ["direct", "broker"],
          proposer_age_band: ["20-27"],
          vehicle_age_band: ["1-3"],
        },
        configuredOutputs: ["channel_band", "proposer_age_band", "vehicle_age_band"],
        zeroLevelOutputs: [],
        zeroLevelIssues: [],
      })
      const onUpdate = vi.fn()

      renderStatefulConfig(makeProps({
        config: {
          mode: "ratebook",
          objective: "premium",
          constraints: {},
          data_input: "Data_Input",
          banding_source: "Age_Vehicle_Banding",
        },
        allNodes: [
          { id: "input_1", data: { label: "Data Input", description: "", nodeType: "dataInput", config: {} } },
          { id: "banding_1", data: { label: "Age Vehicle Banding", description: "", nodeType: "banding", config: {} } },
        ],
        edges: [
          { id: "e1", source: "input_1", target: "opt_1" },
          { id: "e2", source: "banding_1", target: "opt_1" },
        ],
      }), onUpdate)

      await waitFor(() => {
        expect(onUpdate).toHaveBeenCalledWith("factor_columns", [
          ["channel_band"],
          ["proposer_age_band"],
          ["vehicle_age_band"],
        ])
      })
      expect(await screen.findByText("3 ratebook · 0 of 12 validation")).toBeInTheDocument()
      showPane("solve")
      expect(screen.getByRole("button", { name: /Optimise/ })).not.toBeDisabled()
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    })

    it("changes banding source and derived factor columns in one atomic update", async () => {
      vi.mocked(classifyBandingNode).mockImplementation((node) => {
        const levels: Record<string, string[]> = node?.id === "banding_2"
          ? { new_factor: ["A", "B"] }
          : { old_factor: ["X", "Y"] }
        return {
          levels,
          configuredOutputs: node?.id === "banding_2" ? ["new_factor"] : ["old_factor"],
          zeroLevelOutputs: [],
          zeroLevelIssues: [],
        }
      })
      const onUpdate = vi.fn()

      renderStatefulConfig(makeProps({
        config: {
          mode: "ratebook",
          objective: "premium",
          constraints: {},
          banding_source: "Old_Banding",
          factor_columns: [["old_factor"]],
        },
        allNodes: [
          { id: "input_1", data: { label: "Data Input", description: "", nodeType: "dataInput", config: {} } },
          { id: "banding_1", data: { label: "Old Banding", description: "", nodeType: "banding", config: {} } },
          { id: "banding_2", data: { label: "New Banding", description: "", nodeType: "banding", config: {} } },
        ],
        edges: [
          { id: "e1", source: "input_1", target: "opt_1" },
          { id: "e2", source: "banding_1", target: "opt_1" },
          { id: "e3", source: "banding_2", target: "opt_1" },
        ],
      }), onUpdate)

      fireEvent.change(screen.getByRole("combobox", { name: "Rating Factor Source" }), {
        target: { value: "New_Banding" },
      })

      await waitFor(() => {
        expect(screen.getByText("new_factor")).toBeInTheDocument()
      })
      expect(onUpdate).toHaveBeenCalledTimes(1)
      expect(onUpdate).toHaveBeenCalledWith({
        banding_source: "New_Banding",
        factor_columns: [["new_factor"]],
      })
    })

    it("leaves an explicitly empty factor_columns list disabled", () => {
      vi.mocked(classifyBandingNode).mockReturnValue({
        levels: {
          channel_band: ["direct", "broker"],
          proposer_age_band: ["20-27"],
        },
        configuredOutputs: ["channel_band", "proposer_age_band"],
        zeroLevelOutputs: [],
        zeroLevelIssues: [],
      })

      renderConfig(makeProps({
        config: {
          mode: "ratebook",
          objective: "premium",
          constraints: {},
          banding_source: "Age_Vehicle_Banding",
          factor_columns: [],
        },
        allNodes: [
          { id: "input_1", data: { label: "Data Input", description: "", nodeType: "dataInput", config: {} } },
          { id: "banding_1", data: { label: "Age Vehicle Banding", description: "", nodeType: "banding", config: {} } },
        ],
        edges: [
          { id: "e1", source: "input_1", target: "opt_1" },
          { id: "e2", source: "banding_1", target: "opt_1" },
        ],
      }))

      expect(screen.getByText("0 ratebook · 0 of 12 validation")).toBeInTheDocument()
      showPane("solve")
      expect(screen.getByRole("button", { name: /Optimise/ })).toBeDisabled()
      expect(screen.getByRole("alert")).toHaveTextContent("Select at least one rating factor.")
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Panes
  // ═══════════════════════════════════════════════════════════════════

  describe("Saved values before the input's columns load", () => {
    it("shows the configured objective and column mappings while the column fetch is deferred", () => {
      mockUseDataInputColumns.mockReturnValue([])
      renderConfig(makeProps({
        deferColumnFetch: true,
        upstreamColumns: [],
        config: {
          mode: "online",
          objective: "profit",
          quote_id: "qid",
          constraints: {},
        },
      }))

      expect(screen.getByDisplayValue("profit")).toBeInTheDocument()
      expect(screen.getByDisplayValue("qid")).toBeInTheDocument()
      // Unset mappings show the default column they fall back to.
      expect(screen.getByDisplayValue("scenario_index")).toBeInTheDocument()
      expect(screen.getByDisplayValue("scenario_value")).toBeInTheDocument()
    })

    it("marks a saved column the loaded input lacks", () => {
      renderConfig(makeProps({
        config: { mode: "online", objective: "profit", constraints: {} },
      }))
      expect(screen.getByDisplayValue("profit (not in input)")).toBeInTheDocument()
    })

    it("lists the saved validation factors, ticked and removable, before the columns load", () => {
      mockUseDataInputColumns.mockReturnValue([])
      const props = makeProps({
        deferColumnFetch: true,
        upstreamColumns: [],
        activePane: "factors",
        config: {
          mode: "online",
          objective: "premium",
          constraints: {},
          analysis_columns: ["region"],
        },
      })
      renderConfig(props)

      expect(screen.getByText("The validation input's columns are not known yet.")).toBeInTheDocument()
      const region = screen.getByRole("checkbox", { name: "Use region for validation" })
      expect(region).toBeChecked()
      expect(region).toBeEnabled()
      fireEvent.click(region)
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith("analysis_columns", [])
    })
  })

  describe("Panes", () => {
    it("renders only the selected pane's controls", () => {
      renderConfig(makeProps({
        activePane: "data",
        config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1 } } },
      }))
      expect(screen.getByRole("tabpanel")).toHaveAttribute("id", "optimiser-data-pane")
      expect(screen.getByText("Column to maximise")).toBeInTheDocument()
      expect(screen.queryByText(/Constraints \(1\)/)).not.toBeInTheDocument()
      expect(screen.queryByRole("button", { name: /Optimise/ })).not.toBeInTheDocument()
      expect(screen.queryByText("Solver settings")).not.toBeInTheDocument()
      expect(screen.queryByRole("radiogroup", { name: "MLflow destination" })).not.toBeInTheDocument()
    })

    it("shows Factors in online mode with the ratebook choices greyed out", () => {
      renderConfig(makeProps({ activePane: "factors" }))
      expect(screen.getByRole("tabpanel")).toHaveAttribute("id", "optimiser-factors-pane")
      expect(screen.queryByText("Rating Factor Source")).not.toBeInTheDocument()
      expect(screen.getByRole("checkbox", { name: "Use premium for ratebook optimisation" })).toBeDisabled()
      expect(screen.getByRole("checkbox", { name: "Use premium for validation" })).toBeEnabled()
      expect(screen.getByText("0 of 12 validation")).toBeInTheDocument()
    })

    it("lists every solve-blocking issue and links each to its pane", () => {
      renderConfig(makeProps({
        activePane: "solve",
        config: { mode: "ratebook", objective: "", constraints: {} },
        edges: [],
      }))
      expect(screen.getByRole("button", { name: /Optimise/ })).toBeDisabled()
      const alert = screen.getByRole("alert")
      expect(alert).toHaveTextContent("Complete before optimising")
      expect(within(alert).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
        "Connect an input that provides the objectives and constraints.Go to Data",
        "Choose the objective column to maximise.Go to Data",
        "Connect a Banding node to define the rating factors.Go to Factors",
      ])

      fireEvent.click(within(alert).getAllByRole("button", { name: "Go to Factors" })[0])
      expect(useUIStore.getState().optimiserPanes.opt_1).toBe("factors")
      expect(screen.getByRole("tabpanel")).toHaveAttribute("id", "optimiser-factors-pane")
      expect(screen.getByText(/No Banding nodes found/)).toBeInTheDocument()
    })

    it("persists inferred ratebook factors while another pane is open", async () => {
      vi.mocked(classifyBandingNode).mockReturnValue({
        levels: { channel_band: ["direct", "broker"] },
        configuredOutputs: ["channel_band"],
        zeroLevelOutputs: [],
        zeroLevelIssues: [],
      })
      const onUpdate = vi.fn()
      renderStatefulConfig(makeProps({
        activePane: "constraints",
        config: { mode: "ratebook", objective: "premium", constraints: {}, data_input: "Data_Input" },
        allNodes: [
          { id: "input_1", data: { label: "Data Input", description: "", nodeType: "dataInput", config: {} } },
          { id: "banding_1", data: { label: "Banding", description: "", nodeType: "banding", config: {} } },
        ],
        edges: [
          { id: "e1", source: "input_1", target: "opt_1" },
          { id: "e2", source: "banding_1", target: "opt_1" },
        ],
      }), onUpdate)

      await waitFor(() => {
        expect(onUpdate).toHaveBeenCalledWith({
          banding_source: "Banding",
          factor_columns: [["channel_band"]],
        })
      })
      showPane("solve")
      expect(screen.getByRole("button", { name: /Optimise/ })).not.toBeDisabled()
    })
  })

  describe("Solve readiness", () => {
    withPane("solve")

    it("blocks on a mapped column the input does not have, naming the default in use", () => {
      mockUseDataInputColumns.mockReturnValue([
        { name: "premium", dtype: "Float64" },
        { name: "scenario_index", dtype: "Int64" },
        { name: "scenario_value", dtype: "Float64" },
      ])
      renderConfig(makeProps({ upstreamColumns: [] }))
      expect(screen.getByRole("button", { name: /Optimise/ })).toBeDisabled()
      expect(screen.getByRole("alert")).toHaveTextContent('Row ID uses "quote_id", which the input does not have.')
    })

    it("blocks an efficient frontier with an incomplete or inverted range, or too many solves", () => {
      renderConfig(makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 1 }, volume: { min: 10 } },
          frontier_steps: 101,
          frontier_ranges: { loss_ratio: { min: 2, max: 1 }, volume: {} },
        },
      }))
      const alert = screen.getByRole("alert")
      expect(within(alert).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
        "The frontier range for loss_ratio needs a minimum below its maximum.Go to Constraints",
        "Set both ends of the frontier range for volume.Go to Constraints",
        "The frontier would run 10,201 solves; the limit is 10,000. Reduce the points per swept constraint or sweep fewer constraints.Go to Constraints",
      ])
    })

    it("blocks a constraint without one bound, or a fixed one without a value", () => {
      renderConfig(makeProps({
        upstreamColumns: [
          { name: "premium", dtype: "Float64" },
          { name: "loss_ratio", dtype: "Float64" },
          { name: "volume", dtype: "Float64" },
          { name: "premium_share", dtype: "Float64" },
          { name: "quote_id", dtype: "String" },
          { name: "scenario_index", dtype: "Int64" },
          { name: "scenario_value", dtype: "Float64" },
        ],
        config: {
          mode: "online",
          objective: "premium",
          constraints: {
            loss_ratio: { min: 0.5, max: 1 },
            volume: { min_pct: null },
            premium_share: { max: null },
          },
          frontier_ranges: { premium_share: { min: 0.1, max: 0.2 } },
        },
      }))
      const alert = screen.getByRole("alert")
      expect(within(alert).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
        "Choose a bound for the loss_ratio constraint.Go to Constraints",
        "Set a value for the volume constraint.Go to Constraints",
      ])
    })

    it("blocks an objective or a constraint the input does not have, once its columns are known", () => {
      renderConfig(makeProps({
        config: {
          mode: "online",
          objective: "profit",
          constraints: { volume: { min: 10 }, retention: { min: 0.9 } },
        },
      }))
      const alert = screen.getByRole("alert")
      expect(within(alert).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
        "The objective “profit” is not a column of the input.Go to Data",
        "Constraint “retention” is not a column of the input.Go to Constraints",
      ])
      expect(screen.getByRole("button", { name: /Optimise/ })).toBeDisabled()
    })

    it("names a Rating Factor Source that is no longer connected", () => {
      renderConfig(makeProps({
        config: { mode: "ratebook", objective: "premium", constraints: {}, banding_source: "old_bands" },
      }))
      expect(screen.getByRole("alert")).toHaveTextContent("The selected Rating Factor Source is not connected.")
    })

    it("needs no range for a constraint that is not swept", () => {
      renderConfig(makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 1 }, volume: { min: 10 } },
          frontier_steps: 101,
          frontier_ranges: { loss_ratio: { min: 0.5, max: 1 } },
        },
      }))
      showPane("solve")
      // One swept constraint: 101 solves, under the limit, and volume needs no range.
      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
      expect(screen.getByRole("button", { name: /Optimise/ })).toBeEnabled()
    })

    it("keeps Auto range available while the frontier ranges are still missing", () => {
      renderConfig(makeProps({
        activePane: "constraints",
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 1 } },
          frontier_ranges: { loss_ratio: {} },
        },
      }))
      expect(screen.getByRole("button", { name: "Auto range loss_ratio" })).toBeEnabled()
    })

    it("warns without blocking when each quote has one scenario", async () => {
      mockEstimateOptimiserSolve.mockResolvedValue({
        total_rows: 10,
        quote_count: 10,
        scenarios_per_quote_min: 1,
        scenarios_per_quote_max: 1,
        scenarios_per_quote_mean: 1,
        expanded_row_count: 10,
        solve_memory_forecast_bytes: 285212672, solve_memory_cap_bytes: 8589934592,
      })
      renderConfig(makeProps())
      expect(await screen.findByRole("list", { name: "Input warnings" })).toHaveTextContent(
        "Each quote has one scenario",
      )
      expect(screen.getByRole("button", { name: /Optimise/ })).toBeEnabled()
    })

    it("says the size is unknown when the server cannot count it", async () => {
      mockEstimateOptimiserSolve.mockResolvedValue({
        total_rows: null,
        quote_count: null,
        scenarios_per_quote_min: null,
        scenarios_per_quote_max: null,
        scenarios_per_quote_mean: null,
        expanded_row_count: null,
        solve_memory_forecast_bytes: 285212672, solve_memory_cap_bytes: 8589934592,
      })
      renderConfig(makeProps())
      expect(await screen.findByText(/Size unknown/)).toBeInTheDocument()
    })

    it("re-requests the size estimate for a constraint added, not for a bound or export edit", async () => {
      mockEstimateOptimiserSolve.mockResolvedValue({
        total_rows: 10, quote_count: 10, scenarios_per_quote_min: 2, scenarios_per_quote_max: 2,
        scenarios_per_quote_mean: 2, expanded_row_count: 20,
        solve_memory_forecast_bytes: 285212672, solve_memory_cap_bytes: 8589934592,
      })
      const made = makeProps({ config: { ...makeProps().componentProps.config, constraints: { volume: { min: 4 } } } })
      const view = renderConfig(made)
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(1))
      const rerenderWith = (config: Record<string, unknown>) => view.rerender(
        <GraphProvider requestScope={documentRequestScope} allNodes={made.graph.allNodes} edges={made.graph.edges}>
          <PaneBoundConfig {...made.componentProps} config={config} />
        </GraphProvider>,
      )
      rerenderWith({ ...made.componentProps.config, constraints: { volume: { min: 5 } }, mlflow_experiment: "x", result_export_path: "out.json" })
      await act(async () => {})
      expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(1)
      // The solve's memory forecast prices each constraint.
      rerenderWith({ ...made.componentProps.config, constraints: { volume: { min: 5 }, loss: { max: 1 } } })
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(2))
      rerenderWith({ ...made.componentProps.config, constraints: { volume: { min: 5 }, loss: { max: 1 } }, scenario_value: "premium" })
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(3))
    })

    it("re-requests the size estimate when Undo puts a constant back and when a utility file is saved", async () => {
      // FEM-04: the estimate is keyed by the document it reads, constants included.
      mockEstimateOptimiserSolve.mockResolvedValue({
        total_rows: 10, quote_count: 10, scenarios_per_quote_min: 2, scenarios_per_quote_max: 2,
        scenarios_per_quote_mean: 2, expanded_row_count: 20,
        solve_memory_forecast_bytes: 285212672, solve_memory_cap_bytes: 8589934592,
      })
      const limit = { name: "row_limit", type: "integer" as const, split: false, value: "40", bySource: {} }
      useGraphStore.getState().setGlobalConstantsRaw([limit])
      renderConfig(makeProps())
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(1))

      act(() => useGraphStore.getState().setGlobalConstants([{ ...limit, value: "20" }]))
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(2))
      act(() => useGraphStore.getState().undo())
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(3))
      expect(useGraphStore.getState().globalConstants).toEqual([limit])

      act(() => noteProjectInputsChanged())
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(4))
    })

    it("does not mark the solve stale for export edits", () => {
      const config = { mode: "online", objective: "premium", constraints: {} }
      useNodeResultsStore.setState({
        solveResults: {
          opt_1: {
            result: makeSolveResult(),
            originalResult: makeSolveResult(),
            jobId: "job_1",
            configHash: hashConfig(config),
            source: "live",
            structuralVersion: useGraphStore.getState().structuralVersion,
            constraints: {},
            nodeLabel: "Opt",
            frontier: null,
            selectedPointIndex: null,
          },
        },
      })
      renderConfig(makeProps({ config: { ...config, mlflow_destination: "databricks", result_export_path: "out.json" } }))
      expect(screen.queryByText("Config changed since last solve")).not.toBeInTheDocument()
    })

    it("stops a running solve through the cancel route and records the outcome", async () => {
      mockCancelOptimiserSolve.mockResolvedValue({
        status: "cancelled",
        progress: 0.4,
        message: "Cancelled by user",
        elapsed_seconds: 3,
        result: null,
        frontier: null,
        terminal_reason: "cancelled",
        execution_metrics: null,
      })
      useNodeResultsStore.getState().startSolveJob("opt_1", "job_run", "Opt", {}, "hash", "live", 0)
      renderConfig(makeProps())
      fireEvent.click(screen.getByRole("button", { name: "Stop" }))
      await waitFor(() => expect(mockCancelOptimiserSolve).toHaveBeenCalledWith("job_run"))
      await waitFor(() => expect(useNodeResultsStore.getState().solveJobs.opt_1).toBeUndefined())
      expect(useNodeResultsStore.getState().solveResults.opt_1?.failedAttempt?.error).toBe("Cancelled by user")
    })

    it("Ctrl+Enter in an edited field solves the committed value, not the previous one", async () => {
      mockSolveOptimiser.mockResolvedValue({ status: "started", job_id: "job_key" })
      const config = {
        mode: "online",
        objective: "premium",
        constraints: { loss_ratio: { max: 1 } },
        frontier_ranges: { loss_ratio: { min: 1, max: 5 } },
      }
      renderStatefulConfig(makeProps({ activePane: "constraints", config }))
      const min = screen.getByLabelText("loss_ratio sweep from")
      fireEvent.change(min, { target: { value: "2" } })
      fireEvent.keyDown(min, { key: "Enter", ctrlKey: true })

      await waitFor(() => expect(useNodeResultsStore.getState().solveJobs.opt_1?.jobId).toBe("job_key"))
      expect(useNodeResultsStore.getState().solveJobs.opt_1?.configHash).toBe(solveConfigHash({
        ...config,
        frontier_ranges: { loss_ratio: { min: 2, max: 5 } },
      }))
    })

    it("Ctrl+Enter judges readiness after the commit, so a now-invalid edit does not solve", async () => {
      const config = {
        mode: "online",
        objective: "premium",
        constraints: { loss_ratio: { max: 1 } },
        frontier_ranges: { loss_ratio: { min: 1, max: 5 } },
      }
      renderStatefulConfig(makeProps({ activePane: "constraints", config }))
      const min = screen.getByLabelText("loss_ratio sweep from")
      fireEvent.change(min, { target: { value: "9" } })
      fireEvent.keyDown(min, { key: "Enter", ctrlKey: true })
      await act(async () => { await new Promise((resolve) => setTimeout(resolve, 10)) })
      expect(mockSolveOptimiser).not.toHaveBeenCalled()
    })

    it("ignores a Stop reply that arrives after the stopped job gave way to a new one", async () => {
      let replyToStop: (value: unknown) => void = () => {}
      mockCancelOptimiserSolve.mockReturnValue(new Promise((resolve) => { replyToStop = resolve }))
      const store = useNodeResultsStore.getState()
      store.startSolveJob("opt_1", "job_a", "Opt", {}, "hash_a", "live", 0)
      renderConfig(makeProps())
      fireEvent.click(screen.getByRole("button", { name: "Stop" }))
      await waitFor(() => expect(mockCancelOptimiserSolve).toHaveBeenCalledWith("job_a"))

      // Polling finishes A and the user starts B before the Stop reply lands.
      act(() => {
        useNodeResultsStore.getState().completeSolveJob("opt_1", makeSolveResult())
        useNodeResultsStore.getState().startSolveJob("opt_1", "job_b", "Opt", {}, "hash_b", "live", 0)
      })
      await act(async () => {
        replyToStop({
          status: "cancelled", progress: 1, message: "Cancelled", elapsed_seconds: 1,
          result: null, frontier: null, terminal_reason: "cancelled", execution_metrics: null,
        })
      })
      expect(useNodeResultsStore.getState().solveJobs.opt_1?.jobId).toBe("job_b")
      expect(useNodeResultsStore.getState().solveResults.opt_1?.failedAttempt?.error).toBeUndefined()
    })

    it("re-requests the size estimate when a saved pipeline setting the forecast reads changes", async () => {
      mockEstimateOptimiserSolve.mockResolvedValue({
        total_rows: 10, quote_count: 10, scenarios_per_quote_min: 2, scenarios_per_quote_max: 2,
        scenarios_per_quote_mean: 2, expanded_row_count: 20,
        solve_memory_forecast_bytes: 285212672, solve_memory_cap_bytes: 8589934592,
      })
      const confirmed = (settings: Record<string, unknown>) => ({
        path: "haute.toml",
        automatic: {},
        settings: {
          cache_size_gb: null, caching: null, chunk_rows: null, in_memory: null, kept_free_gb: null,
          modelling_time_limit_minutes: null, optimisation_time_limit_minutes: null,
          pipeline_time_limit_minutes: null, preview_memory_gb: null, ...settings,
        },
      }) as never
      useSettingsStore.setState({ _confirmedPipelineSettings: confirmed({}) })
      renderConfig(makeProps())
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(1))

      act(() => useSettingsStore.setState({ _confirmedPipelineSettings: confirmed({ cache_size_gb: 4 }) }))
      await act(async () => {})
      expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(1)
      act(() => useSettingsStore.setState({ _confirmedPipelineSettings: confirmed({ chunk_rows: 200_000 }) }))
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(2))
      act(() => useSettingsStore.setState({
        _confirmedPipelineSettings: confirmed({ chunk_rows: 200_000, kept_free_gb: 3 }),
      }))
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(3))
    })

    it("does not re-request the size estimate when the node's own edit moves the structural version", async () => {
      mockEstimateOptimiserSolve.mockResolvedValue({
        total_rows: 10, quote_count: 10, scenarios_per_quote_min: 2, scenarios_per_quote_max: 2,
        scenarios_per_quote_mean: 2, expanded_row_count: 20,
        solve_memory_forecast_bytes: 285212672, solve_memory_cap_bytes: 8589934592,
      })
      const made = makeProps({ config: { ...makeProps().componentProps.config, constraints: { volume: { min: 4 } } } })
      const optimiserNode = (config: Record<string, unknown>): SimpleNode => ({
        id: "opt_1", data: { label: "Opt", description: "", nodeType: "optimiser", config },
      })
      const graphNodes = (config: Record<string, unknown>) => [...made.graph.allNodes, optimiserNode(config)]
      const view = render(
        <GraphProvider requestScope={documentRequestScope} allNodes={graphNodes(made.componentProps.config)} edges={made.graph.edges}>
          <PaneBoundConfig {...made.componentProps} />
        </GraphProvider>,
      )
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(1))

      // A real edit: the node's config, the graph and the structural version all move.
      const edited = { ...made.componentProps.config, constraints: { volume: { min: 5 } } }
      act(() => {
        useGraphStore.setState({ structuralVersion: useGraphStore.getState().structuralVersion + 1 })
      })
      view.rerender(
        <GraphProvider requestScope={documentRequestScope} allNodes={graphNodes(edited)} edges={made.graph.edges}>
          <PaneBoundConfig {...made.componentProps} config={edited} />
        </GraphProvider>,
      )
      await act(async () => {})
      expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(1)

      // An upstream change does re-estimate.
      const upstreamChanged = made.graph.allNodes.map((node, index) => (
        index === 0 ? { ...node, data: { ...node.data, description: "changed" } } : node
      ))
      view.rerender(
        <GraphProvider requestScope={documentRequestScope} allNodes={[...upstreamChanged, optimiserNode(edited)]} edges={made.graph.edges}>
          <PaneBoundConfig {...made.componentProps} config={edited} />
        </GraphProvider>,
      )
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledTimes(2))
    })

    it("starts the solve with Ctrl+Enter from any pane when it can", async () => {
      mockSolveOptimiser.mockResolvedValue({ status: "started", job_id: "job_key" })
      renderConfig(makeProps({ activePane: "data" }))
      fireEvent.keyDown(screen.getByRole("tabpanel"), { key: "Enter", ctrlKey: true })
      await waitFor(() => expect(mockSolveOptimiser).toHaveBeenCalledTimes(1))
    })
  })

  describe("Pane issue report", () => {
    it("reports the panes holding blocking issues for the tab indicators", () => {
      const onPaneIssuesChange = vi.fn()
      renderConfig(makeProps({
        onPaneIssuesChange,
        config: { mode: "ratebook", objective: "", constraints: {} },
      }))
      expect(onPaneIssuesChange).toHaveBeenLastCalledWith("opt_1", ["data", "factors"])
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Column Mappings
  // ═══════════════════════════════════════════════════════════════════

  describe("Column Mappings", () => {
    withPane("data")

    it("renders Row ID, Scenario Index, Scenario Value selectors", () => {
      renderConfig(makeProps())
      expect(screen.getByText("Row ID")).toBeInTheDocument()
      expect(screen.getByText("Scenario Index")).toBeInTheDocument()
      expect(screen.getByText("Scenario Value")).toBeInTheDocument()
    })

    it("column mapping change calls onUpdate with correct key", () => {
      const props = makeProps()
      renderConfig(props)
      // Find all selects — look for the one with "Select row id..." placeholder
      const selects = screen.getAllByRole("combobox")
      const rowIdSelect = selects.find(s =>
        Array.from(s.querySelectorAll("option")).some(o => o.textContent === "Select row id..."),
      )!
      fireEvent.change(rowIdSelect, { target: { value: "premium" } })
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith("quote_id", "premium")
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Constraints
  // ═══════════════════════════════════════════════════════════════════

  describe("Constraints", () => {
    withPane("constraints")

    it("shows Constraints (0) with Add button when no constraints", () => {
      renderConfig(makeProps())
      expect(screen.getByText(/Constraints \(0\)/)).toBeInTheDocument()
      expect(screen.getByText("Add")).toBeInTheDocument()
      expect(screen.queryByTestId("constraint-card")).not.toBeInTheDocument()
    })

    it("does not render empty-state guidance when there are no constraints", () => {
      renderConfig(makeProps())
      expect(screen.queryByText(/No constraints added/)).not.toBeInTheDocument()
      expect(screen.queryByText(/portfolio total bound/)).not.toBeInTheDocument()
      expect(screen.queryByTestId("constraint-row")).not.toBeInTheDocument()
    })

    it("clicking Add calls handleAddConstraint", () => {
      renderConfig(makeProps())
      fireEvent.click(screen.getByText("Add"))
      expect(mockHandleAddConstraint).toHaveBeenCalledTimes(1)
    })

    it("renders constraint rows when constraints exist", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { loss_ratio: { max: 1.05 } },
            },
          }))
      expect(screen.getByText(/Constraints \(1\)/)).toBeInTheDocument()
      const settingsCard = screen.getByTestId("constraint-card")
      expect(within(settingsCard).getByTestId("constraint-row")).toBeInTheDocument()
      expect(within(settingsCard).getByRole("combobox", {
        name: "loss_ratio constraint column",
      })).toHaveValue("loss_ratio")
      expect(within(settingsCard).getByRole("button", {
        name: "Remove loss_ratio constraint",
      })).toBeInTheDocument()
      // Should not show "No constraints added"
      expect(screen.queryByText(/No constraints added/)).not.toBeInTheDocument()
    })

    it("constraint type dropdown only offers absolute sum-constraint keys", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { loss_ratio: { max: 1.05 } },
            },
          }))
      expect(screen.getByText("at least")).toBeInTheDocument()
      expect(screen.getByText("at most")).toBeInTheDocument()
      expect(screen.queryByText("Min %")).not.toBeInTheDocument()
      expect(screen.queryByText("Max %")).not.toBeInTheDocument()
      expect(screen.queryByDisplayValue("min_abs")).not.toBeInTheDocument()
      expect(screen.queryByDisplayValue("max_abs")).not.toBeInTheDocument()
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Solver Tuning
  // ═══════════════════════════════════════════════════════════════════

  describe("Solver Tuning", () => {
    withPane("solve")

    it("max iterations input renders with default 50", () => {
      renderConfig(makeProps())
      const input = screen.getByDisplayValue("50")
      expect(input).toBeInTheDocument()
    })

    it("tolerance input renders with default value", () => {
      renderConfig(makeProps())
      const input = screen.getByDisplayValue("0.000001")
      expect(input).toBeInTheDocument()
    })

    it("changing max_iter calls onUpdate", () => {
      const props = makeProps()
      renderConfig(props)
      const input = screen.getByDisplayValue("50")
      fireEvent.change(input, { target: { value: "100" } })
      expect(props.componentProps.onUpdate).not.toHaveBeenCalled()
      fireEvent.blur(input)
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith("max_iter", 100)
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Solver settings
  // ═══════════════════════════════════════════════════════════════════

  describe("Solver settings", () => {
    withPane("solve")

    it("shows every solver setting without a disclosure", () => {
      renderConfig(makeProps())
      expect(screen.getByRole("heading", { name: "Solver settings" })).toBeInTheDocument()
      expect(screen.queryByText("Advanced")).not.toBeInTheDocument()
      expect(screen.getByText("Max iterations")).toBeInTheDocument()
      expect(screen.getByText("Tolerance")).toBeInTheDocument()
    })

    it("offers no history toggle: every solve records its history", () => {
      renderConfig(makeProps())
      expect(screen.getByRole("heading", { name: "Solver settings" })).toBeInTheDocument()
      expect(screen.queryByText("Record history")).not.toBeInTheDocument()
      expect(screen.queryByRole("button", { name: /^(On|Off)$/ })).not.toBeInTheDocument()
    })

    it("ratebook mode shows CD iterations and CD tolerance", () => {
      renderConfig(makeProps({ config: { mode: "ratebook", objective: "premium", constraints: {} } }))
      expect(screen.getByText("CD iterations")).toBeInTheDocument()
      expect(screen.getByText("CD tolerance")).toBeInTheDocument()
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Solve action
  // ═══════════════════════════════════════════════════════════════════

  describe("Solve action", () => {
    withPane("solve")

    it("solve button is disabled when no objective is set", () => {
      renderConfig(makeProps({
            config: { mode: "online", objective: "", constraints: {} },
          }))
      const btn = screen.getByRole("button", { name: /Optimise/ })
      expect(btn).toBeDisabled()
    })

    it("solve button is enabled when objective and constraints are set", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { loss_ratio: { max: 1.05 } },
            },
          }))
      const btn = screen.getByRole("button", { name: /Optimise/ })
      expect(btn).not.toBeDisabled()
    })

    it("solve sends a global constant edited after the panel mounted", async () => {
      mockSolveOptimiser.mockResolvedValue({ status: "started", job_id: "job_42", error: null })
      renderConfig(makeProps({
        config: { mode: "online", objective: "premium", constraints: {} },
      }))
      act(() => {
        useGraphStore.getState().setGlobalConstantsRaw([
          { name: "rate", type: "float", split: false, value: "1.5", bySource: {} },
        ])
      })
      fireEvent.click(screen.getByRole("button", { name: /Optimise/ }))
      await waitFor(() => expect(mockSolveOptimiser).toHaveBeenCalledTimes(1))
      expect(mockSolveOptimiser.mock.calls[0][0].graph.global_constants).toEqual([
        { name: "rate", type: "float", value: 1.5 },
      ])
    })

    it("the estimate and solve requests carry the preamble", async () => {
      mockSolveOptimiser.mockResolvedValue({ status: "started", job_id: "job_42", error: null })
      act(() => useGraphStore.getState().setPreambleRaw("def helper(x):\n    return x\n"))
      renderConfig(makeProps({
        config: { mode: "online", objective: "premium", constraints: {} },
      }))
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalled())
      fireEvent.click(screen.getByRole("button", { name: /Optimise/ }))
      await waitFor(() => expect(mockSolveOptimiser).toHaveBeenCalledTimes(1))
      expect(mockEstimateOptimiserSolve.mock.calls[0][0].graph.preamble).toBe("def helper(x):\n    return x\n")
      expect(mockSolveOptimiser.mock.calls[0][0].graph.preamble).toBe("def helper(x):\n    return x\n")
    })

    it("solve button calls solveOptimiser with graph payload", async () => {
      mockSolveOptimiser.mockResolvedValue({ status: "started", job_id: "job_42", error: null })
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 1.05 } },
        },
      })
      loadDocument(props)
      renderConfig(props)
      fireEvent.click(screen.getByRole("button", { name: /Optimise/ }))
      await waitFor(() => {
        expect(mockSolveOptimiser).toHaveBeenCalledTimes(1)
      })
      // The pipeline the editor holds, with the optimiser's own config, and the node's id.
      expect(mockSolveOptimiser).toHaveBeenCalledWith(
        expect.objectContaining({
          graph: expect.objectContaining({
            nodes: [
              expect.objectContaining({ id: "input_1" }),
              expect.objectContaining({
                id: "opt_1",
                data: expect.objectContaining({ config: props.componentProps.config }),
              }),
            ],
            edges: [expect.objectContaining({ source: "input_1", target: "opt_1" })],
          }),
          target: { occurrence: null, node_id: "opt_1" },
        }),
      )
    })

    it("inside an open submodel the estimate, solve and auto range send the whole pipeline", async () => {
      // The pipeline: a source feeding the occurrence "pricing", whose definition holds this optimiser.
      const definition: SubmodelDefinition = {
        definitionId: "pricing",
        file: "modules/pricing.py",
        graph: {
          nodes: [makeIdentifiedNode("opt_1", "optimiser", { data: { label: "Optimiser", nodeType: "optimiser", config: {} } })],
          edges: [],
        },
        inputPorts: [{ name: "policy", targets: [{ nodeId: "opt_1", handleId: null }] }],
        outputPorts: [],
      }
      useGraphStore.getState().loadGraphSnapshot({
        nodes: [
          makeIdentifiedNode("source", "dataInput"),
          makeIdentifiedNode("pricing", "submodel", {
            data: { label: "pricing", nodeType: "submodel", config: { definition_id: "pricing", alias: "pricing" } },
          }),
        ],
        edges: [{ id: "feed", source: "source", target: "pricing", targetHandle: "in__policy" }],
        preamble: "",
        submodels: { pricing: definition },
      })
      act(() => useGraphStore.getState().enterSubmodelView({ instanceId: "pricing", definitionId: "pricing" }))
      mockSolveOptimiser.mockResolvedValue({ status: "started", job_id: "job_42", error: null })
      mockStartOptimiserFrontierAutoRange.mockReturnValue(new Promise(() => {}))
      const config = { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 35 } } }
      renderConfig(makeProps({ config }))
      const sent = expect.objectContaining({
        graph: expect.objectContaining({
          // The pipeline's own nodes and edges, not the view's, with the definition.
          nodes: [expect.objectContaining({ id: "source" }), expect.objectContaining({ id: "pricing" })],
          edges: [expect.objectContaining({ id: "feed", target: "pricing" })],
          submodels: {
            pricing: expect.objectContaining({
              graph: expect.objectContaining({ nodes: [expect.objectContaining({ id: "opt_1" })] }),
            }),
          },
        }),
        target: { occurrence: "pricing", node_id: "opt_1" },
      })
      await waitFor(() => expect(mockEstimateOptimiserSolve).toHaveBeenCalledWith(sent))
      fireEvent.click(screen.getByRole("button", { name: /Optimise/ }))
      await waitFor(() => expect(mockSolveOptimiser).toHaveBeenCalledWith(sent))
      cleanup()
      // Auto range fills the frontier's missing ranges.
      renderConfig(makeProps({ activePane: "constraints", config: { ...config, frontier_ranges: { loss_ratio: {} } } }))
      fireEvent.click(screen.getByRole("button", { name: "Auto range loss_ratio" }))
      await waitFor(() => expect(mockStartOptimiserFrontierAutoRange).toHaveBeenCalledWith(sent))
    })

    it("records a start that fails inside an open submodel under its occurrence's own placeholder job", async () => {
      const definition: SubmodelDefinition = {
        definitionId: "pricing",
        file: "modules/pricing.py",
        graph: {
          nodes: [makeIdentifiedNode("opt_1", "optimiser", { data: { label: "Optimiser", nodeType: "optimiser", config: {} } })],
          edges: [],
        },
        inputPorts: [],
        outputPorts: [],
      }
      useGraphStore.getState().loadGraphSnapshot({
        nodes: [makeIdentifiedNode("pricing", "submodel", {
          data: { label: "pricing", nodeType: "submodel", config: { definition_id: "pricing", alias: "pricing" } },
        })],
        edges: [],
        preamble: "",
        submodels: { pricing: definition },
      })
      act(() => useGraphStore.getState().enterSubmodelView({ instanceId: "pricing", definitionId: "pricing" }))
      mockSolveOptimiser.mockResolvedValue({ status: "error", job_id: null, error: "Objective column is required" })
      renderConfig(makeProps({ config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } } }))

      fireEvent.click(screen.getByRole("button", { name: /Optimise/ }))

      const key = addressKey(childAddress("pricing", "opt_1"))
      await waitFor(() => expect(useNodeResultsStore.getState().solveResults[key]?.jobId).toBe(`startup-failure:${key}`))
    })

    it("preserves structured execution metrics when solve admission fails", async () => {
      const executionMetrics = makeExecutionMetricsFixture({
        profile: "optimiser_setup",
        status: "memory_limited",
        terminal_reason: "memory_limited",
      })
      mockSolveOptimiser.mockRejectedValue(Object.assign(new Error("HTTP 507"), {
        name: "ApiError",
        status: 507,
        detail: JSON.stringify({
          message: "Optimiser rejected by admission control",
          terminal_reason: "memory_limited",
          execution_metrics: executionMetrics,
        }),
        rawDetail: {
          message: "Optimiser rejected by admission control",
          terminal_reason: "memory_limited",
          execution_metrics: executionMetrics,
        },
      }))
      renderConfig(makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 1.05 } },
        },
      }))

      fireEvent.click(screen.getByRole("button", { name: /Optimise/ }))

      await waitFor(() => {
        const cached = useNodeResultsStore.getState().solveResults.opt_1
        expect(cached?.failedAttempt?.error).toBe("Optimiser rejected by admission control")
        expect(cached?.terminalStatus?.status).toBe("memory_limited")
        expect(cached?.terminalStatus?.terminal_reason).toBe("memory_limited")
        expect(cached?.terminalStatus?.execution_metrics).toBe(executionMetrics)
      })
    })

    it("stores immediate solve error responses even before a background job exists", async () => {
      mockSolveOptimiser.mockResolvedValue({
        status: "error",
        job_id: null,
        error: "Objective column is required",
      })
      renderConfig(makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 1.05 } },
        },
      }))

      fireEvent.click(screen.getByRole("button", { name: /Optimise/ }))

      await waitFor(() => {
        const cached = useNodeResultsStore.getState().solveResults.opt_1
        expect(cached?.failedAttempt?.error).toBe("Objective column is required")
        expect(cached?.jobId).toBe("startup-failure:opt_1")
      })
    })

    it("shows 'Executing pipeline...' during active solve job before progress arrives", () => {
      useNodeResultsStore.setState({
        solveJobs: {
          opt_1: {
            jobId: "job_42",
            nodeId: "opt_1",
            nodeLabel: "Optimiser",
            progress: null,
            error: null,
            constraints: {},
            configHash: "abc",
            source: "live",
            structuralVersion: 0,
          },
        },
      })
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { loss_ratio: { max: 1.05 } },
            },
          }))
      expect(screen.getByText("Executing pipeline...")).toBeInTheDocument()
      // The Optimise button should not be visible while solving
      expect(screen.queryByRole("button", { name: /Optimise/ })).not.toBeInTheDocument()
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Constraint interactions
  // ═══════════════════════════════════════════════════════════════════

  describe("Constraint interactions", () => {
    withPane("constraints")

    it("clicking remove button on a constraint calls handleRemoveConstraint with the name", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { loss_ratio: { max: 1.05 } },
            },
          }))
      const removeButtons = document.querySelectorAll(".lucide-x")
      expect(removeButtons.length).toBeGreaterThanOrEqual(1)
      fireEvent.click(removeButtons[0].closest("button")!)
      expect(mockHandleRemoveConstraint).toHaveBeenCalledWith("loss_ratio")
    })

    it("changing the constraint column dropdown calls handleConstraintColumnChange", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { loss_ratio: { max: 1.05 } },
            },
          }))
      const constraintSelects = document.querySelectorAll("select")
      const columnSelect = Array.from(constraintSelects).find(s =>
        (s as HTMLSelectElement).value === "loss_ratio" &&
        (s as HTMLSelectElement).classList.contains("font-mono") &&
        Array.from(s.querySelectorAll("option")).length > 1,
      )!
      fireEvent.change(columnSelect, { target: { value: "volume" } })
      expect(mockHandleConstraintColumnChange).toHaveBeenCalledWith("loss_ratio", "volume")
    })

    it("changing the constraint value input calls handleConstraintValueChange", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { loss_ratio: { max: 1.05 } },
            },
          }))
      const valueInput = screen.getByRole("textbox", {
        name: "loss_ratio constraint value",
      })
      fireEvent.change(valueInput, { target: { value: "0.95" } })
      expect(mockHandleConstraintValueChange).not.toHaveBeenCalled()
      fireEvent.blur(valueInput)
      expect(mockHandleConstraintValueChange).toHaveBeenCalledWith("loss_ratio", "max", 0.95)
    })

    it("refuses a cleared bound in words instead of relaxing the constraint to 0", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { loss_ratio: { max: 1.05 } },
            },
          }))
      const valueInput = screen.getByRole("textbox", {
        name: "loss_ratio constraint value",
      })
      fireEvent.change(valueInput, { target: { value: "" } })
      fireEvent.blur(valueInput)
      expect(mockHandleConstraintValueChange).not.toHaveBeenCalled()
      expect(valueInput).toHaveValue("")
      expect(screen.getByRole("alert")).toHaveTextContent("Enter a number.")
    })

    // RTG-03: a decimal comma in an optimiser's bound is refused in words, in any browser
    // language, never saved as five where 0,5 was typed.
    it("refuses a bound typed with a decimal comma, saying why", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { loss_ratio: { max: 1.05 } },
            },
          }))
      const valueInput = screen.getByRole("textbox", { name: "loss_ratio constraint value" })
      fireEvent.change(valueInput, { target: { value: "0,5" } })
      fireEvent.blur(valueInput)
      expect(mockHandleConstraintValueChange).not.toHaveBeenCalled()
      expect(valueInput).toHaveValue("0,5")
      expect(screen.getByRole("alert")).toHaveTextContent("Use a point for decimals.")
    })

    it("changing the constraint type dropdown calls handleConstraintKindChange", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { loss_ratio: { max: 1.05 } },
            },
          }))
      const typeSelect = screen.getByRole("combobox", {
        name: "loss_ratio constraint bound type",
      })
      expect(Array.from(typeSelect.querySelectorAll("option")).map((option) => option.textContent)).toEqual([
        "at least", "at most", "at least % of baseline", "at most % of baseline",
      ])
      fireEvent.change(typeSelect, { target: { value: "min_pct" } })
      expect(mockHandleConstraintKindChange).toHaveBeenCalledWith("loss_ratio", "min_pct")
    })

    it("shows a percentage constraint in percent and keeps its key when the value is edited", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { volume: { min_pct: 0.95 } },
            },
          }))
      expect(screen.getByRole("combobox", { name: "volume constraint bound type" }))
        .toHaveDisplayValue("at least % of baseline")
      const valueInput = screen.getByRole("textbox", {
        name: "volume constraint value (% of baseline)",
      })
      expect(valueInput).toHaveValue("95")
      fireEvent.change(valueInput, { target: { value: "90" } })
      fireEvent.blur(valueInput)
      expect(mockHandleConstraintValueChange).toHaveBeenCalledWith("volume", "min_pct", 0.9)
    })

    it("sweeps a percentage constraint in percent and withholds Auto range", () => {
      const onUpdate = vi.fn()
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { volume: { max_pct: 1.05 } },
              frontier_ranges: { volume: { min: 0.9 } },
            },
            onUpdate,
          }))
      const from = screen.getByRole("textbox", { name: "volume sweep from (% of baseline)" })
      const to = screen.getByRole("textbox", { name: "volume sweep to (% of baseline)" })
      expect(from).toHaveValue("90")
      expect(to).toHaveValue("")
      fireEvent.change(to, { target: { value: "110" } })
      fireEvent.blur(to)
      expect(onUpdate).toHaveBeenCalledWith({ frontier_ranges: { volume: { min: 0.9, max: 1.1 } } })
      const autoRange = screen.getByRole("button", { name: "Auto range volume" })
      expect(autoRange).toBeDisabled()
      expect(autoRange).toHaveAccessibleDescription("Auto range sets absolute totals")
    })

    it("asks for a bound when a constraint holds none of the bound keys", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { volume: { min_abs: 1000 } },
            },
          }))
      const typeSelect = screen.getByRole("combobox", { name: "volume constraint bound type" })
      expect(typeSelect).toHaveValue("")
      expect(typeSelect).toHaveAttribute("aria-invalid", "true")
      expect(screen.getByRole("textbox", { name: "volume constraint value" })).toBeDisabled()
    })

    it("shows multiple constraints with correct count", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: { loss_ratio: { max: 1.05 }, volume: { min: 0.9 } },
            },
          }))
      expect(screen.getByText(/Constraints \(2\)/)).toBeInTheDocument()
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Solver Tuning extended
  // ═══════════════════════════════════════════════════════════════════

  describe("Solver Tuning extended", () => {
    withPane("solve")

    it("changing tolerance calls onUpdate with tolerance key", () => {
      const props = makeProps()
      renderConfig(props)
      const input = screen.getByDisplayValue("0.000001")
      fireEvent.change(input, { target: { value: "0.001" } })
      expect(props.componentProps.onUpdate).not.toHaveBeenCalled()
      fireEvent.blur(input)
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith("tolerance", 0.001)
    })

    it("renders custom max_iter from config", () => {
      renderConfig(makeProps({
            config: { mode: "online", objective: "premium", constraints: {}, max_iter: 200 },
          }))
      expect(screen.getByDisplayValue("200")).toBeInTheDocument()
    })

    it("renders custom tolerance from config", () => {
      renderConfig(makeProps({
            config: { mode: "online", objective: "premium", constraints: {}, tolerance: 0.01 },
          }))
      expect(screen.getByDisplayValue("0.01")).toBeInTheDocument()
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Solver settings extended
  // ═══════════════════════════════════════════════════════════════════

  describe("Solver settings extended", () => {
    withPane("solve")

    it("has no chunk size: the solve reads in the pipeline settings' chunk size", () => {
      renderConfig(makeProps())
      expect(screen.queryByText("Chunk size")).not.toBeInTheDocument()
      expect(screen.queryByDisplayValue("500000")).not.toBeInTheDocument()
    })

    it("puts the Optimise button after the solver settings it runs with", () => {
      renderConfig(makeProps())
      const settings = screen.getByRole("heading", { name: "Solver settings" })
      const optimise = screen.getByRole("button", { name: /Optimise/ })
      expect(settings.compareDocumentPosition(optimise) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Mode toggle extended
  // ═══════════════════════════════════════════════════════════════════

  describe("Mode toggle extended", () => {
    withPane("data")

    it("clicking online mode from ratebook calls onUpdate with mode online", () => {
      const props = makeProps({
        config: { mode: "ratebook", objective: "premium", constraints: {} },
      })
      renderConfig(props)
      fireEvent.click(screen.getByRole("button", { name: "Online" }))
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith("mode", "online")
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Solve action extended
  // ═══════════════════════════════════════════════════════════════════

  describe("Solve action extended", () => {
    withPane("solve")

    it("solve button is enabled when valid config has objective set", () => {
      renderConfig(makeProps({
            config: {
              mode: "online",
              objective: "premium",
              constraints: {},
            },
          }))
      const btn = screen.getByRole("button", { name: /Optimise/ })
      expect(btn).not.toBeDisabled()
    })

    it("ratebook mode solve button is disabled when no factor columns selected", () => {
      renderConfig(makeProps({
            config: {
              mode: "ratebook",
              objective: "premium",
              constraints: {},
              factor_columns: [],
            },
          }))
      const btn = screen.getByRole("button", { name: /Optimise/ })
      expect(btn).toBeDisabled()
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Staleness extended
  // ═══════════════════════════════════════════════════════════════════

  describe("Staleness extended", () => {
    withPane("solve")

    it("does not show staleness indicator when config hash matches", () => {
      const cfg = { mode: "online", objective: "premium", constraints: {} }
      const matchingHash = hashConfig(cfg as Record<string, unknown>)
      useNodeResultsStore.setState({
        solveResults: {
          opt_1: {
            result: makeSolveResult({
              total_objective: 1000,
              baseline_objective: 900,
              constraints: {},
              baseline_constraints: {},
              lambdas: {},
              converged: true,
              iterations: 5,
            }),
            jobId: "job_42",
            configHash: matchingHash,
            source: "live",
            structuralVersion: 0,
            constraints: {},
            nodeLabel: "Optimiser",
            originalResult: makeSolveResult({
              total_objective: 1000,
              baseline_objective: 900,
              constraints: {},
              baseline_constraints: {},
              lambdas: {},
              converged: true,
              iterations: 5,
            }),
            frontier: null,
            selectedPointIndex: null,
          },
        },
      })
      renderConfig(makeProps({ config: cfg }))
      expect(screen.queryByText("Config changed since last solve")).not.toBeInTheDocument()
    })

    it("Re-run button calls solveOptimiser", async () => {
      mockSolveOptimiser.mockResolvedValue({ status: "started", job_id: "job_99", error: null })
      useNodeResultsStore.setState({
        solveResults: {
          opt_1: {
            result: makeSolveResult({
              total_objective: 1000,
              baseline_objective: 900,
              constraints: {},
              baseline_constraints: {},
              lambdas: {},
              converged: true,
              iterations: 5,
            }),
            jobId: "job_42",
            configHash: "definitely_stale_hash",
            source: "live",
            structuralVersion: 0,
            constraints: {},
            nodeLabel: "Optimiser",
            originalResult: makeSolveResult({
              total_objective: 1000,
              baseline_objective: 900,
              constraints: {},
              baseline_constraints: {},
              lambdas: {},
              converged: true,
              iterations: 5,
            }),
            frontier: null,
            selectedPointIndex: null,
          },
        },
      })
      renderConfig(makeProps({
            config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
          }))
      fireEvent.click(screen.getByRole("button", { name: "Re-run" }))
      await waitFor(() => {
        expect(mockSolveOptimiser).toHaveBeenCalledTimes(1)
      })
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Results display
  // ═══════════════════════════════════════════════════════════════════

  describe("Results display", () => {
    withPane("solve")

    const convergedResult = {
      result: makeSolveResult({
        total_objective: 1000,
        baseline_objective: 900,
        constraints: { loss_ratio: 0.65 },
        baseline_constraints: { loss_ratio: 0.6 },
        effective_bounds: { loss_ratio: { kind: "max", bound: 1.05 } },
        lambdas: { loss_ratio: 0.005 },
        converged: true,
        iterations: 15,
        n_quotes: 5000,
        n_steps: 3,
      }),
      jobId: "job_42",
      configHash: "",
      constraints: { loss_ratio: { max: 1.05 } },
      nodeLabel: "Optimiser",
      originalResult: makeSolveResult({
        total_objective: 1000,
        baseline_objective: 900,
        constraints: { loss_ratio: 0.65 },
        baseline_constraints: { loss_ratio: 0.6 },
        effective_bounds: { loss_ratio: { kind: "max", bound: 1.05 } },
        lambdas: { loss_ratio: 0.005 },
        converged: true,
        iterations: 15,
        n_quotes: 5000,
        n_steps: 3,
      }),
      frontier: null,
      selectedPointIndex: null,
      source: "live",
      structuralVersion: 0,
    }

    it("shows convergence status when solveResult exists", () => {
      // Set configHash to empty to match the result's configHash
      useNodeResultsStore.setState({ solveResults: { opt_1: convergedResult } })
      renderConfig(makeProps({
            config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
          }))
      expect(screen.getByText(/Converged/)).toBeInTheDocument()
      expect(screen.getByText(/15 iterations/)).toBeInTheDocument()
    })

    it("shows solver iterations instead of unknown CD iterations when ratebook CD count is absent", () => {
      useNodeResultsStore.setState({
        solveResults: {
          opt_1: {
            ...convergedResult,
            result: makeSolveResult({
              ...convergedResult.result,
              mode: "ratebook",
              iterations: 11,
              cd_iterations: null,
            }),
            originalResult: makeSolveResult({
              ...convergedResult.originalResult,
              mode: "ratebook",
              iterations: 11,
              cd_iterations: null,
            }),
          },
        },
      })
      renderConfig(makeProps({
            config: { mode: "ratebook", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
          }))

      expect(screen.getByText(/Converged in 11 iterations/)).toBeInTheDocument()
      expect(screen.queryByText(/\? CD iterations/)).not.toBeInTheDocument()
    })

    it("renders scenario-expanded input size separately from raw source rows", async () => {
      mockEstimateOptimiserSolve.mockResolvedValueOnce({
        total_rows: 10000000,
        quote_count: 100000,
        scenarios_per_quote_min: 20,
        scenarios_per_quote_max: 21,
        expanded_row_count: 2050000,
        solve_memory_forecast_bytes: 285212672, solve_memory_cap_bytes: 8589934592,
      })

      renderConfig(makeProps({
        config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
      }))

      expect(await screen.findByText("Quotes")).toBeInTheDocument()
      expect(screen.getByText("100,000")).toBeInTheDocument()
      expect(screen.getByText("Scenarios / quote")).toBeInTheDocument()
      expect(screen.getByText("20-21")).toBeInTheDocument()
      expect(screen.getByText("Total rows")).toBeInTheDocument()
      expect(screen.getByText("2,050,000")).toBeInTheDocument()
      expect(screen.queryByText("Source rows")).not.toBeInTheDocument()
      expect(screen.queryByText("10,000,000")).not.toBeInTheDocument()
    })

    it("shows the solve's memory forecast against what the machine can give", async () => {
      mockEstimateOptimiserSolve.mockResolvedValueOnce({
        total_rows: 20, quote_count: 10, scenarios_per_quote_min: 2, scenarios_per_quote_max: 2,
        scenarios_per_quote_mean: 2, expanded_row_count: 20,
        solve_memory_forecast_bytes: 272 * 1024 ** 2, solve_memory_cap_bytes: 8 * 1024 ** 3,
      })
      renderConfig(makeProps())

      expect(await screen.findByText(/Estimated solve memory/)).toHaveTextContent(
        "Estimated solve memory 272.0 MB of 8.0 GB",
      )
      expect(screen.queryByLabelText("More than this machine can give")).not.toBeInTheDocument()
    })

    it("warns without blocking Solve when the forecast exceeds what the machine can give", async () => {
      mockEstimateOptimiserSolve.mockResolvedValueOnce({
        total_rows: 20, quote_count: 10, scenarios_per_quote_min: 2, scenarios_per_quote_max: 2,
        scenarios_per_quote_mean: 2, expanded_row_count: 20,
        solve_memory_forecast_bytes: 6 * 1024 ** 3, solve_memory_cap_bytes: 4 * 1024 ** 3,
      })
      renderConfig(makeProps())

      expect(await screen.findByLabelText("More than this machine can give")).toBeInTheDocument()
      expect(screen.getByText(/Estimated solve memory/)).toHaveTextContent(
        "Estimated solve memory 6.0 GB of 4.0 GB",
      )
      expect(screen.getByRole("button", { name: /Optimise/ })).toBeEnabled()
    })

    it("shows non-convergence warning when the solve did not converge", () => {
      const notConverged = { ...convergedResult.originalResult, converged: false }
      const nonConverged = {
        ...convergedResult,
        result: notConverged,
        originalResult: notConverged,
      }
      useNodeResultsStore.setState({ solveResults: { opt_1: nonConverged } })
      renderConfig(makeProps({
            config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
          }))
      expect(screen.getByText(/Solver did not converge/)).toBeInTheDocument()
      expect(screen.getByText(/Did not converge/)).toBeInTheDocument()
    })

    it("says a converged solve that breaches a bound is breached", () => {
      const breached = makeSolveResult({
        ...convergedResult.originalResult,
        mode: "ratebook",
        constraints: { loss_ratio: 1.1 },
        iterations: null,
        cd_iterations: 4,
      })
      useNodeResultsStore.setState({
        solveResults: { opt_1: { ...convergedResult, result: breached, originalResult: breached } },
      })
      renderConfig(makeProps({
        config: { mode: "ratebook", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
      }))

      expect(screen.getByText("1 bound breached")).toBeInTheDocument()
      expect(screen.getByText("loss_ratio 1.1 is 4.76% over its maximum of 1.05.")).toBeInTheDocument()
      expect(screen.getByText(/^Converged in .*, 1 bound breached \(5,000 quotes, 3 steps\)$/))
        .toBeInTheDocument()
      expect(screen.queryByText(/Solver did not converge/)).not.toBeInTheDocument()
    })

    it("describes the solve, not the frontier point the preview selected", () => {
      // A frontier solve opens on point 1, whose own bisection converged; the
      // solve itself ran out of iterations short of its bound.
      useNodeResultsStore.setState({
        solveResults: {
          opt_1: {
            ...convergedResult,
            result: makeSolveResult({ ...convergedResult.result, converged: true, iterations: 33 }),
            originalResult: makeSolveResult({
              ...convergedResult.originalResult,
              converged: false,
              iterations: 20,
              warning: "Solver did not converge. Consider increasing max_iter or relaxing tolerance.",
            }),
            selectedPointIndex: 0,
          },
        },
      })
      renderConfig(makeProps({
        config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
      }))

      expect(screen.getByText("Solver did not converge")).toBeInTheDocument()
      expect(screen.getByText("Solver did not converge. Consider increasing max_iter or relaxing tolerance."))
        .toBeInTheDocument()
      expect(screen.getByText(/Did not converge in 20 iterations/)).toBeInTheDocument()
      expect(screen.queryByText(/Converged in 33 iterations/)).not.toBeInTheDocument()
    })

    it("shows error when solveError exists in job", () => {
      useNodeResultsStore.setState({
        solveJobs: {
          opt_1: {
            jobId: "job_42",
            nodeId: "opt_1",
            nodeLabel: "Optimiser",
            progress: null,
            error: "Solver exploded",
            constraints: {},
            configHash: "abc",
            source: "live",
            structuralVersion: 0,
          },
        },
      })
      renderConfig(makeProps({
            config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
          }))
      expect(screen.getByText("Optimisation failed")).toBeInTheDocument()
      expect(screen.getByText("Solver exploded")).toBeInTheDocument()
    })

    it("reports a failed attempt's own terminal status beside a retained result", () => {
      useNodeResultsStore.setState({
        solveResults: {
          opt_1: {
            ...convergedResult,
            terminalStatus: { status: "completed", progress: 1, message: "Done", elapsed_seconds: 3, terminal_reason: "completed" },
            failedAttempt: {
              jobId: "job-failed",
              configHash: convergedResult.configHash,
              source: convergedResult.source,
              structuralVersion: convergedResult.structuralVersion,
              error: "Worker ran out of memory",
              terminalStatus: { status: "memory_limited", progress: 1, message: "Stopped", elapsed_seconds: 8, terminal_reason: "memory_limited" },
            },
          },
        },
      })
      renderConfig(makeProps({
            config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
          }))
      expect(screen.getByText("Optimisation failed")).toBeInTheDocument()
      expect(screen.getByText("Worker ran out of memory")).toBeInTheDocument()
      // The retained result is not reported as this attempt's outcome.
      expect(screen.queryByText("Converged")).not.toBeInTheDocument()
    })

    it("shows cached background failure after polling removes the active job", () => {
      useNodeResultsStore.setState({
        solveResults: {
          opt_1: {
            ...convergedResult,
            result: { ...convergedResult.result, converged: false },
            failedAttempt: {
              jobId: "job-failed",
              configHash: convergedResult.configHash,
              source: convergedResult.source,
              structuralVersion: convergedResult.structuralVersion,
              error: "Data error: Ratebook factor columns contain null values",
              terminalStatus: null,
            },
          },
        },
      })
      renderConfig(makeProps({
            config: { mode: "ratebook", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
          }))
      expect(screen.getByText("Optimisation failed")).toBeInTheDocument()
      expect(screen.getByText("Data error: Ratebook factor columns contain null values")).toBeInTheDocument()
      expect(screen.queryByText(/Did not converge/)).not.toBeInTheDocument()
    })

  })

  // ═══════════════════════════════════════════════════════════════════
  // Progress
  // ═══════════════════════════════════════════════════════════════════

  describe("Progress", () => {
    withPane("solve")

    it("shows progress bar when solveProgress exists", () => {
      useNodeResultsStore.setState({
        solveJobs: {
          opt_1: {
            jobId: "job_42",
            nodeId: "opt_1",
            nodeLabel: "Optimiser",
            progress: {
              status: "running",
              progress: 0.45,
              message: "Iteration 9 of 20",
              elapsed_seconds: 12,
            },
            error: null,
            constraints: {},
            configHash: "abc",
            source: "live",
            structuralVersion: 0,
          },
        },
      })
      renderConfig(makeProps({
            config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
          }))
      expect(screen.getByText("Iteration 9 of 20")).toBeInTheDocument()
      expect(screen.getByText("12 s")).toBeInTheDocument()
    })

    it("shows structured memory-pressure diagnostics during solve progress", () => {
      useNodeResultsStore.setState({
        solveJobs: {
          opt_1: {
            jobId: "job_42",
            nodeId: "opt_1",
            nodeLabel: "Optimiser",
            progress: {
              status: "running",
              progress: 0.45,
              message: "Building solve grid",
              elapsed_seconds: 12,
              execution_metrics: makeExecutionMetricsFixture({ profile: "optimiser_setup" }),
            },
            error: null,
            constraints: {},
            configHash: "abc",
            source: "live",
            structuralVersion: 0,
          },
        },
      })
      renderConfig(makeProps({
        config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
      }))

      expect(screen.getByText("Optimiser reached 75% of its memory allowance.")).toBeInTheDocument()
      expect(screen.getByText("Memory used: 1.7 KB; limit: 2.9 KB")).toBeInTheDocument()
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Staleness
  // ═══════════════════════════════════════════════════════════════════

  describe("Staleness", () => {
    withPane("solve")

    it("shows staleness indicator when config hash changed after solve", () => {
      // The cachedResult has configHash "abc", but current config will hash differently
      useNodeResultsStore.setState({
        solveResults: {
          opt_1: {
            result: makeSolveResult({
              total_objective: 1000,
              baseline_objective: 900,
              constraints: {},
              baseline_constraints: {},
              lambdas: {},
              converged: true,
              iterations: 5,
            }),
            jobId: "job_42",
            configHash: "definitely_stale_hash",
            source: "live",
            structuralVersion: 0,
            constraints: {},
            nodeLabel: "Optimiser",
            originalResult: makeSolveResult({
              total_objective: 1000,
              baseline_objective: 900,
              constraints: {},
              baseline_constraints: {},
              lambdas: {},
              converged: true,
              iterations: 5,
            }),
            frontier: null,
            selectedPointIndex: null,
          },
        },
      })
      renderConfig(makeProps({
            config: { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } },
          }))
      expect(screen.getByText("Config changed since last solve")).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Re-run" })).toBeInTheDocument()
    })
  })

  // ═══════════════════════════════════════════════════════════════════
  // Constraint cards, sweeps and the frontier
  // ═══════════════════════════════════════════════════════════════════

  describe("Constraint sweeps / Efficient Frontier", () => {
    withPane("constraints")

    const LOSS = { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 1.05 } } }

    it("says the optimiser is unconstrained when no constraints are configured", () => {
      renderConfig(makeProps())
      expect(screen.queryByTestId("constraint-card")).not.toBeInTheDocument()
      expect(screen.getByText(/No constraints: the optimiser maximises the objective alone/)).toBeInTheDocument()
      expect(screen.queryByTestId("frontier-settings")).not.toBeInTheDocument()
    })

    it("shows no frontier settings for stale ranges without constraints", () => {
      renderConfig(makeProps({
        config: { ...LOSS, constraints: {}, frontier_ranges: { gone: { min: 1, max: 2 } } },
      }))
      expect(screen.queryByTestId("constraint-card")).not.toBeInTheDocument()
      expect(screen.queryByTestId("frontier-settings")).not.toBeInTheDocument()
    })

    it("shows every card's bound and an unticked Sweep when nothing is swept", () => {
      renderConfig(makeProps({ config: LOSS }))
      const card = screen.getByRole("group", { name: "loss_ratio constraint" })
      expect(within(card).getByRole("combobox", { name: "loss_ratio constraint bound type" })).toHaveValue("max")
      expect(within(card).getByRole("combobox", { name: "loss_ratio constraint bound type" })).toHaveDisplayValue("at most")
      expect(within(card).getByLabelText("loss_ratio constraint value")).toHaveValue("1.05")
      expect(within(card).getByRole("radio", { name: "Fixed" })).toBeChecked()
      expect(within(card).queryByLabelText("loss_ratio sweep from")).not.toBeInTheDocument()
      expect(screen.queryByTestId("frontier-settings")).not.toBeInTheDocument()
      expect(screen.getByTestId("constraints-result")).toHaveTextContent("Result: single point")
    })

    it("keeps the bound beside the range of a swept constraint and holds the unswept one", () => {
      renderConfig(makeProps({
        config: {
          ...LOSS,
          constraints: { loss_ratio: { max: 1.05 }, volume: { min: 900 } },
          frontier_ranges: { loss_ratio: { min: 0.9, max: 1.2 } },
        },
      }))
      const loss = screen.getByRole("group", { name: "loss_ratio constraint" })
      // A swept constraint shows its range in place of a fixed value.
      expect(within(loss).queryByLabelText("loss_ratio constraint value")).not.toBeInTheDocument()
      expect(within(loss).getByRole("radio", { name: "Sweep" })).toBeChecked()
      expect(within(loss).getByLabelText("loss_ratio sweep from")).toHaveValue("0.9")
      expect(within(loss).getByLabelText("loss_ratio sweep to")).toHaveValue("1.2")
      const volume = screen.getByRole("group", { name: "volume constraint" })
      expect(within(volume).getByLabelText("volume constraint value")).toHaveValue("900")
      expect(within(volume).getByRole("radio", { name: "Fixed" })).toBeChecked()
      // Points and Auto range belong to the whole frontier, not to one card.
      const frontier = screen.getByTestId("frontier-settings")
      expect(within(frontier).getByText("Points per swept constraint")).toBeInTheDocument()
      // Only the swept constraint multiplies the solves.
      expect(screen.getByTestId("constraints-result")).toHaveTextContent("Result: frontier over loss_ratio · 15 solves")
    })

    it("counts the solves over every swept constraint", () => {
      renderConfig(makeProps({
        config: {
          ...LOSS,
          constraints: { loss_ratio: { max: 1.05 }, volume: { min: 900 } },
          frontier_steps: 4,
          frontier_ranges: { loss_ratio: { min: 0.9, max: 1.2 }, volume: { min: 800, max: 1000 } },
        },
      }))
      expect(screen.getByTestId("constraints-result")).toHaveTextContent("Result: frontier over loss_ratio, volume · 16 solves")
    })

    it("Sweep starts the range at the fixed value; Fixed removes the range", () => {
      const props = makeProps({
        config: {
          ...LOSS,
          constraints: { loss_ratio: { max: 1.05 }, volume: { min: 900 } },
          frontier_ranges: { volume: { min: 800, max: 1000 } },
        },
      })
      renderConfig(props)
      fireEvent.click(within(screen.getByRole("radiogroup", { name: "loss_ratio bound" })).getByRole("radio", { name: "Sweep" }))
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith({
        frontier_ranges: { volume: { min: 800, max: 1000 }, loss_ratio: { min: 1.05 } },
      })
      fireEvent.click(within(screen.getByRole("radiogroup", { name: "volume bound" })).getByRole("radio", { name: "Fixed" }))
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith({ frontier_ranges: {} })
    })

    it("clearing both ends keeps the constraint swept", () => {
      const props = makeProps({
        config: { ...LOSS, frontier_ranges: { loss_ratio: { min: 0.9 } } },
      })
      renderConfig(props)
      const from = screen.getByLabelText("loss_ratio sweep from")
      fireEvent.change(from, { target: { value: "" } })
      fireEvent.blur(from)
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith({ frontier_ranges: { loss_ratio: {} } })
    })

    it("shows the sweep in ratebook mode the same way", () => {
      renderConfig(makeProps({
        config: { ...LOSS, mode: "ratebook", factor_columns: [["age_band"]], frontier_ranges: { loss_ratio: {} } },
      }))
      const card = screen.getByRole("group", { name: "loss_ratio constraint" })
      expect(within(card).getByLabelText("loss_ratio sweep from")).toBeInTheDocument()
      expect(within(screen.getByTestId("frontier-settings")).getByText("Points per swept constraint")).toBeInTheDocument()
    })

    it("highlights missing sweep ends instead of rendering defaults", () => {
      renderConfig(makeProps({ config: { ...LOSS, frontier_ranges: { loss_ratio: {} } } }))
      const card = screen.getByRole("group", { name: "loss_ratio constraint" })
      const fromInput = within(card).getByLabelText("loss_ratio sweep from") as HTMLInputElement
      const toInput = within(card).getByLabelText("loss_ratio sweep to") as HTMLInputElement
      expect(fromInput.value).toBe("")
      expect(toInput.value).toBe("")
      expect(fromInput).toHaveAttribute("aria-invalid", "true")
      expect(toInput).toHaveAttribute("aria-invalid", "true")
      expect(within(screen.getByTestId("frontier-settings")).getByDisplayValue("15")).toBeInTheDocument()
    })

    it("renders per-constraint sweep values from config", () => {
      renderConfig(makeProps({ config: { ...LOSS, frontier_ranges: { loss_ratio: { min: 11, max: 39 } } } }))
      expect(screen.getByDisplayValue("11")).toBeInTheDocument()
      expect(screen.getByDisplayValue("39")).toBeInTheDocument()
    })

    it("auto range populates efficient-frontier values from scenario envelope", async () => {
      mockStartOptimiserFrontierAutoRange.mockResolvedValue({
        status: "started",
        job_id: "range-job-1",
        error: null,
      })
      mockGetOptimiserFrontierAutoRangeStatus.mockResolvedValue({
        status: "completed",
        progress: 1,
        message: "Completed",
        elapsed_seconds: 1.2,
        result: {
          status: "ok",
          ranges: { loss_ratio: { min: 11, max: 39 } },
          method: "scenario_envelope",
        },
      })
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 35 } },
          frontier_ranges: { loss_ratio: {} },
        },
      })
      loadDocument(props)
      renderConfig(props)

      fireEvent.click(screen.getByRole("button", { name: "Auto range loss_ratio" }))

      await waitFor(() => {
        expect(mockStartOptimiserFrontierAutoRange).toHaveBeenCalledWith({
          // The pipeline the editor holds.
          graph: expect.objectContaining({
            nodes: [expect.objectContaining({ id: "input_1" }), expect.objectContaining({ id: "opt_1" })],
            edges: [expect.objectContaining({ source: "input_1", target: "opt_1" })],
          }),
          target: { occurrence: null, node_id: "opt_1" },
          source: "live",
          signal: expect.any(AbortSignal),
        })
        expect(mockGetOptimiserFrontierAutoRangeStatus).toHaveBeenCalledWith(
          "range-job-1",
          { signal: expect.any(AbortSignal) },
        )
      })
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith({
        frontier_ranges: { loss_ratio: { min: 11, max: 39 } },
      })
    })

    it("the auto-range request carries the preamble", async () => {
      mockStartOptimiserFrontierAutoRange.mockResolvedValue({ status: "started", job_id: "range-job-1", error: null })
      mockGetOptimiserFrontierAutoRangeStatus.mockResolvedValue({
        status: "completed",
        progress: 1,
        message: "Completed",
        elapsed_seconds: 1,
        result: { status: "ok", ranges: { loss_ratio: { min: 11, max: 39 } }, method: "scenario_envelope" },
      })
      act(() => useGraphStore.getState().setPreambleRaw("import numpy as np"))
      renderConfig(makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 35 } },
          frontier_ranges: { loss_ratio: {} },
        },
      }))
      fireEvent.click(screen.getByRole("button", { name: "Auto range loss_ratio" }))
      await waitFor(() => expect(mockStartOptimiserFrontierAutoRange).toHaveBeenCalledTimes(1))
      expect(mockStartOptimiserFrontierAutoRange.mock.calls[0][0].graph.preamble).toBe("import numpy as np")
    })

    it("fills only the clicked constraint and keeps the other swept range", async () => {
      mockStartOptimiserFrontierAutoRange.mockResolvedValue({
        status: "started",
        job_id: "range-job-2",
        error: null,
      })
      mockGetOptimiserFrontierAutoRangeStatus.mockResolvedValue({
        status: "completed",
        progress: 1,
        message: "Completed",
        elapsed_seconds: 1.2,
        result: {
          status: "ok",
          // The job ranges every constraint; only the clicked one is written.
          ranges: { loss_ratio: { min: 11, max: 39 }, volume: { min: 1, max: 2 } },
          method: "scenario_envelope",
        },
      })
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 35 }, volume: { min: 900 } },
          frontier_ranges: { loss_ratio: {}, volume: { min: 800, max: 1000 } },
        },
      })
      renderConfig(props)

      const volumeCard = screen.getByRole("group", { name: "volume constraint" })
      expect(within(volumeCard).getByRole("button", { name: "Auto range volume" })).toBeInTheDocument()
      fireEvent.click(screen.getByRole("button", { name: "Auto range loss_ratio" }))

      await waitFor(() => {
        expect(props.componentProps.onUpdate).toHaveBeenCalledWith({
          frontier_ranges: { loss_ratio: { min: 11, max: 39 }, volume: { min: 800, max: 1000 } },
        })
      })
    })

    it("shows an auto-range failure on the card that asked", async () => {
      mockStartOptimiserFrontierAutoRange.mockResolvedValue({
        status: "error",
        job_id: null,
        error: "Auto range needs a solvable setup",
      })
      renderConfig(makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 35 }, volume: { min: 900 } },
          frontier_ranges: { loss_ratio: {}, volume: {} },
        },
      }))

      fireEvent.click(screen.getByRole("button", { name: "Auto range volume" }))

      const volumeCard = screen.getByRole("group", { name: "volume constraint" })
      expect(await within(volumeCard).findByText(/Auto range needs a solvable setup/)).toBeInTheDocument()
      const lossCard = screen.getByRole("group", { name: "loss_ratio constraint" })
      expect(within(lossCard).queryByText(/Auto range needs a solvable setup/)).not.toBeInTheDocument()
    })

    it("lets a running auto-range job be restarted and supersedes the old request", async () => {
      let firstStatusSignal: AbortSignal | undefined
      mockCancelOptimiserFrontierAutoRange.mockResolvedValue(undefined)
      mockStartOptimiserFrontierAutoRange
        .mockResolvedValueOnce({ status: "started", job_id: "range-job-1", error: null })
        .mockResolvedValueOnce({ status: "started", job_id: "range-job-2", error: null })
      mockGetOptimiserFrontierAutoRangeStatus
        .mockImplementationOnce((_jobId, options: { signal?: AbortSignal }) => {
          firstStatusSignal = options.signal
          return new Promise(() => {})
        })
        .mockResolvedValueOnce({
          status: "completed",
          progress: 1,
          message: "Completed",
          elapsed_seconds: 0.5,
          result: {
            status: "ok",
            ranges: { loss_ratio: { min: 10, max: 40 } },
            method: "scenario_envelope",
          },
        })
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 35 } },
          frontier_ranges: { loss_ratio: {} },
        },
      })
      renderConfig(props)

      fireEvent.click(screen.getByRole("button", { name: "Auto range loss_ratio" }))
      const restart = await screen.findByRole("button", { name: "Restart auto range loss_ratio" })
      expect(restart).toBeEnabled()
      fireEvent.click(restart)

      await waitFor(() => {
        expect(mockStartOptimiserFrontierAutoRange).toHaveBeenCalledTimes(2)
        expect(mockCancelOptimiserFrontierAutoRange).toHaveBeenCalledWith("range-job-1")
        expect(props.componentProps.onUpdate).toHaveBeenCalledWith({
          frontier_ranges: { loss_ratio: { min: 10, max: 40 } },
        })
      })
      expect(firstStatusSignal?.aborted).toBe(true)
    })

    it("auto range surfaces contract-error status messages", async () => {
      mockStartOptimiserFrontierAutoRange.mockResolvedValue({
        status: "started",
        job_id: "range-job-1",
        error: null,
      })
      mockGetOptimiserFrontierAutoRangeStatus.mockResolvedValue({
        status: "contract_error",
        progress: 1,
        message: "Fan-in projection contract does not cover columns required by the node.",
        elapsed_seconds: 1.2,
        result: null,
        terminal_reason: "contract_error",
        error_code: "contract_error",
        http_status_code: 422,
        execution_metrics: makeExecutionMetricsFixture({
          profile: "optimiser_solve",
          status: "running",
          terminal_reason: null,
        }),
      })
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 35 } },
          frontier_ranges: { loss_ratio: {} },
        },
      })
      renderConfig(props)

      fireEvent.click(screen.getByRole("button", { name: "Auto range loss_ratio" }))

      expect(await screen.findByText(
        "Fan-in projection contract does not cover columns required by the node.",
      )).toBeInTheDocument()
      expect(screen.queryByText("Auto-range reached 75% of its memory allowance.")).not.toBeInTheDocument()
      expect(screen.queryByText("Technical details")).not.toBeInTheDocument()
      expect(props.componentProps.onUpdate).not.toHaveBeenCalled()
    })

    it("auto range falls back to error_detail when status message is empty", async () => {
      mockStartOptimiserFrontierAutoRange.mockResolvedValue({
        status: "started",
        job_id: "range-job-1",
        error: null,
      })
      mockGetOptimiserFrontierAutoRangeStatus.mockResolvedValue({
        status: "contract_error",
        progress: 1,
        message: "",
        elapsed_seconds: 1.2,
        result: null,
        terminal_reason: "contract_error",
        error_code: "contract_error",
        http_status_code: 400,
        error_detail: "Configured optimiser data_input 'optimiser_input' did not produce data.",
      })
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 35 } },
          frontier_ranges: { loss_ratio: {} },
        },
      })
      renderConfig(props)

      fireEvent.click(screen.getByRole("button", { name: "Auto range loss_ratio" }))

      expect(await screen.findByText(
        "Configured optimiser data_input 'optimiser_input' did not produce data.",
      )).toBeInTheDocument()
      expect(props.componentProps.onUpdate).not.toHaveBeenCalled()
    })

    it("auto range derives memory-limited messages from execution metrics", async () => {
      mockStartOptimiserFrontierAutoRange.mockResolvedValue({
        status: "started",
        job_id: "range-job-1",
        error: null,
      })
      mockGetOptimiserFrontierAutoRangeStatus.mockResolvedValue({
        status: "memory_limited",
        progress: 1,
        message: "Stopped",
        elapsed_seconds: 1.2,
        result: null,
        terminal_reason: "memory_limited",
        error_code: "memory_limited",
        http_status_code: 507,
        execution_metrics: makeExecutionMetricsFixture({ profile: "optimiser_solve" }),
      })
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 35 } },
          frontier_ranges: { loss_ratio: {} },
        },
      })
      renderConfig(props)

      fireEvent.click(screen.getByRole("button", { name: "Auto range loss_ratio" }))

      expect(await screen.findByText(
        "Auto range failed: optimiser reached 75% of its memory allowance. Memory used: 1.7 KB; limit: 2.9 KB.",
      )).toBeInTheDocument()
      expect(screen.getByText("Technical details")).toBeInTheDocument()
      expect(screen.getByText("During: Collecting results")).toBeInTheDocument()
      expect(props.componentProps.onUpdate).not.toHaveBeenCalled()
    })

    it("auto range uses execution metrics for memory-limited failures", async () => {
      mockStartOptimiserFrontierAutoRange.mockResolvedValue({
        status: "started",
        job_id: "range-job-1",
        error: null,
      })
      mockGetOptimiserFrontierAutoRangeStatus.mockResolvedValue({
        status: "memory_limited",
        progress: 1,
        message: "Auto-range exceeded its memory budget (rss_exceeds_memory_limit).",
        elapsed_seconds: 1.2,
        result: null,
        terminal_reason: "memory_limited",
        error_code: "memory_limit",
        http_status_code: 507,
        execution_metrics: makeExecutionMetricsFixture({ profile: "optimiser_solve", terminal_reason: "memory_limited" }),
      })
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 35 } },
          frontier_ranges: { loss_ratio: {} },
        },
      })
      renderConfig(props)

      fireEvent.click(screen.getByRole("button", { name: "Auto range loss_ratio" }))

      expect(await screen.findByText(
        "Auto range failed: optimiser reached 75% of its memory allowance. Memory used: 1.7 KB; limit: 2.9 KB.",
      )).toBeInTheDocument()
      expect(props.componentProps.onUpdate).not.toHaveBeenCalled()
    })

    it("auto range preserves structured metrics from admission failures before a job starts", async () => {
      const executionMetrics = makeExecutionMetricsFixture({
        profile: "optimiser_solve",
        terminal_reason: null,
      })
      mockStartOptimiserFrontierAutoRange.mockRejectedValue(Object.assign(new Error("HTTP 507"), {
        name: "ApiError",
        status: 507,
        detail: JSON.stringify({
          message: "Auto-range exceeded its memory budget (rss_exceeds_memory_limit).",
          error_code: "memory_limit",
          reason: "rss_exceeds_memory_limit",
          execution_metrics: executionMetrics,
        }),
        rawDetail: {
          message: "Auto-range exceeded its memory budget (rss_exceeds_memory_limit).",
          error_code: "memory_limit",
          reason: "rss_exceeds_memory_limit",
          execution_metrics: executionMetrics,
        },
      }))
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 35 } },
          frontier_ranges: { loss_ratio: {} },
        },
      })
      renderConfig(props)

      fireEvent.click(screen.getByRole("button", { name: "Auto range loss_ratio" }))

      expect(await screen.findByText(
        "Auto range failed: optimiser reached 75% of its memory allowance. Memory used: 1.7 KB; limit: 2.9 KB.",
      )).toBeInTheDocument()
      expect(screen.getByText("Technical details")).toBeInTheDocument()
      expect(screen.getByText("During: Collecting results")).toBeInTheDocument()
      expect(props.componentProps.onUpdate).not.toHaveBeenCalled()
    })

    it("auto range does not render raw object error details", async () => {
      mockStartOptimiserFrontierAutoRange.mockResolvedValue({
        status: "started",
        job_id: "range-job-1",
        error: null,
      })
      mockGetOptimiserFrontierAutoRangeStatus.mockResolvedValue({
        status: "contract_error",
        progress: 1,
        message: "",
        elapsed_seconds: 1.2,
        result: null,
        terminal_reason: "contract_error",
        error_code: "contract_error",
        http_status_code: 422,
        error_detail: { raw: "developer-only", nested: { stack: "trace" } },
      })
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 35 } },
          frontier_ranges: { loss_ratio: {} },
        },
      })
      renderConfig(props)

      fireEvent.click(screen.getByRole("button", { name: "Auto range loss_ratio" }))

      expect(await screen.findByText("Auto range failed (contract_error)")).toBeInTheDocument()
      expect(screen.queryByText(/developer-only/)).not.toBeInTheDocument()
      expect(screen.queryByText(/"raw"/)).not.toBeInTheDocument()
    })

    it("changing a frontier minimum preserves an unset maximum", () => {
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 1.05 } },
          frontier_ranges: { loss_ratio: {} },
        },
      })
      renderConfig(props)
      const input = screen.getByLabelText("loss_ratio sweep from")
      fireEvent.change(input, { target: { value: "0.75" } })
      expect(props.componentProps.onUpdate).not.toHaveBeenCalled()
      fireEvent.blur(input)
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith({
        frontier_ranges: { loss_ratio: { min: 0.75 } },
      })
    })

    it("changing a frontier maximum preserves an unset minimum", () => {
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 1.05 } },
          frontier_ranges: { loss_ratio: {} },
        },
      })
      renderConfig(props)
      const input = screen.getByLabelText("loss_ratio sweep to")
      fireEvent.change(input, { target: { value: "1.25" } })
      fireEvent.keyDown(input, { key: "Enter" })
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith({
        frontier_ranges: { loss_ratio: { max: 1.25 } },
      })
    })

    it("changing frontier_steps calls onUpdate", () => {
      const props = makeProps({
        config: {
          mode: "online",
          objective: "premium",
          constraints: { loss_ratio: { max: 1.05 } },
          frontier_ranges: { loss_ratio: {} },
        },
      })
      renderConfig(props)
      const input = screen.getByDisplayValue("15")
      fireEvent.change(input, { target: { value: "20" } })
      expect(props.componentProps.onUpdate).not.toHaveBeenCalled()
      fireEvent.blur(input)
      expect(props.componentProps.onUpdate).toHaveBeenCalledWith("frontier_steps", 20)
    })
  })

  // ═════════════════════════════════════════════════════════════════
  // MLflow section
  // ═════════════════════════════════════════════════════════════════

  describe("Publish section", () => {
    withPane("export")

    const APPLY_NODE: SimpleNode = {
      id: "apply_1",
      data: { label: "Apply Rates", description: "", nodeType: "optimiserApply", config: {} },
    }
    const OPTIMISER_NODE: SimpleNode = {
      id: "opt_1",
      data: { label: "My Optimiser", description: "", nodeType: "optimiser", config: {} },
    }

    function seedSolve(overrides: Record<string, unknown> = {}) {
      const config = { mode: "online", objective: "premium", constraints: {} }
      useNodeResultsStore.setState({
        solveResults: {
          opt_1: {
            result: makeSolveResult(),
            originalResult: makeSolveResult(),
            jobId: "job_pub",
            configHash: hashConfig(config),
            source: "live",
            structuralVersion: useGraphStore.getState().structuralVersion,
            constraints: {},
            nodeLabel: "My Optimiser",
            frontier: null,
            selectedPointIndex: null,
            ...overrides,
          },
        },
      })
      return config
    }

    it("explains there is nothing to publish before any solve", () => {
      renderConfig(makeProps())
      expect(screen.getByText(/Nothing to publish yet/)).toBeInTheDocument()
      expect(screen.queryByRole("button", { name: "Save to file" })).not.toBeInTheDocument()
    })

    it("refuses to publish a retained result while a later attempt has failed", () => {
      const config = seedSolve({
        failedAttempt: {
          jobId: "job_failed",
          configHash: "another-config",
          source: "batch",
          structuralVersion: 9,
          error: "Infeasible",
          terminalStatus: null,
        },
      })
      renderConfig(makeProps({ config }))
      expect(screen.getByText(/Nothing to publish yet/)).toBeInTheDocument()
      expect(screen.queryByRole("button", { name: "Save to file" })).not.toBeInTheDocument()
    })

    it("saves the solved result to the default path and offers it to an Apply node", async () => {
      const config = seedSolve()
      mockSaveOptimiser.mockResolvedValue({
        status: "ok",
        path: "C:/proj/rating/files/models/optimiser_My_Optimiser_opt_1.json",
        apply_path: "rating/files/models/optimiser_My_Optimiser_opt_1.json",
        message: "Saved",
      })
      const onUpdateNodeConfig = vi.fn(() => ({ ok: true as const }))
      renderConfig(makeProps({
        config,
        onUpdateNodeConfig,
        allNodes: [...DEFAULT_GRAPH_NODES, OPTIMISER_NODE, APPLY_NODE],
      }))

      fireEvent.click(screen.getByRole("button", { name: "Save to file" }))
      await waitFor(() => expect(mockSaveOptimiser).toHaveBeenCalledWith({
        job_id: "job_pub",
        output_path: "optimiser_My_Optimiser_opt_1.json",
        point_index: undefined,
        version: "",
        overwrite: false,
        stale: false,
      }))
      const receipt = await screen.findByTestId("optimiser-save-receipt")
      expect(receipt).toHaveTextContent("Saved the solved result to rating/files/models/optimiser_My_Optimiser_opt_1.json")

      fireEvent.change(within(receipt).getByRole("combobox", { name: "Apply Optimisation node" }), { target: { value: "apply_1" } })
      fireEvent.click(within(receipt).getByRole("button", { name: "Use in Apply node" }))
      expect(onUpdateNodeConfig).toHaveBeenCalledWith("apply_1", {
        source_type: "file",
        artifact_path: "rating/files/models/optimiser_My_Optimiser_opt_1.json",
      })
      expect(receipt).toHaveTextContent("Apply Rates now loads rating/files/models/optimiser_My_Optimiser_opt_1.json.")
    })

    it("asks before replacing an existing file and retries with overwrite", async () => {
      const config = seedSolve()
      const { ApiError } = await vi.importActual<typeof import("../../api/client")>("../../api/client")
      mockSaveOptimiser
        .mockRejectedValueOnce(new ApiError("HTTP 409", 409, undefined, undefined, {
          error_code: "optimiser_result_exists",
          message: "output/q3.json already exists.",
        }))
        .mockResolvedValueOnce({ status: "ok", path: "C:/proj/output/q3.json", apply_path: "output/q3.json", message: "" })
      renderConfig(makeProps({ config: { ...config, result_export_path: "output/q3.json" } }))

      fireEvent.click(screen.getByRole("button", { name: "Save to file" }))
      expect(await screen.findByText("output/q3.json already exists.")).toBeInTheDocument()
      fireEvent.click(screen.getByRole("button", { name: "Replace existing file" }))
      await waitFor(() => expect(mockSaveOptimiser).toHaveBeenLastCalledWith(expect.objectContaining({
        output_path: "output/q3.json",
        overwrite: true,
      })))
      expect(await screen.findByTestId("optimiser-save-receipt")).toHaveTextContent("output/q3.json")
    })

    it("binds Replace to the refused file, not whatever the path field says later", async () => {
      const config = seedSolve()
      const { ApiError } = await vi.importActual<typeof import("../../api/client")>("../../api/client")
      mockSaveOptimiser
        .mockRejectedValueOnce(new ApiError("HTTP 409", 409, undefined, undefined, {
          error_code: "optimiser_result_exists",
          message: "Optimiser result already exists: output/a.json",
        }))
        .mockResolvedValueOnce({ status: "ok", path: "C:/proj/output/a.json", apply_path: "output/a.json", message: "" })
      renderStatefulConfig(makeProps({ config: { ...config, result_export_path: "output/a.json" } }))

      fireEvent.click(screen.getByRole("button", { name: "Save to file" }))
      expect(await screen.findByText("Optimiser result already exists: output/a.json")).toBeInTheDocument()

      const pathField = screen.getByLabelText("File path")
      fireEvent.change(pathField, { target: { value: "output/b.json" } })
      fireEvent.blur(pathField)
      expect(screen.queryByRole("button", { name: "Replace existing file" })).not.toBeInTheDocument()

      fireEvent.change(pathField, { target: { value: "output/a.json" } })
      fireEvent.blur(pathField)
      fireEvent.click(screen.getByRole("button", { name: "Replace existing file" }))
      await waitFor(() => expect(mockSaveOptimiser).toHaveBeenLastCalledWith(expect.objectContaining({
        output_path: "output/a.json",
        overwrite: true,
      })))
    })

    it("withdraws Replace once the version label differs from the refused request's", async () => {
      const config = seedSolve()
      const { ApiError } = await vi.importActual<typeof import("../../api/client")>("../../api/client")
      mockSaveOptimiser.mockRejectedValueOnce(new ApiError("HTTP 409", 409, undefined, undefined, {
        error_code: "optimiser_result_exists",
        message: "Optimiser result already exists: output/a.json",
      }))
      renderStatefulConfig(makeProps({ config: { ...config, result_export_path: "output/a.json" } }))

      fireEvent.click(screen.getByRole("button", { name: "Save to file" }))
      expect(await screen.findByRole("button", { name: "Replace existing file" })).toBeInTheDocument()

      fireEvent.change(screen.getByLabelText(/Version/), { target: { value: "v2" } })
      expect(screen.queryByRole("button", { name: "Replace existing file" })).not.toBeInTheDocument()
    })

    it("loads a ratebook frontier point's factor tables for the CSV", async () => {
      const ratebook = makeSolveResult({ mode: "ratebook", factor_tables: {}, combined_factor_bounds: { min: 0.9, max: 1.1 } })
      const summary = (total_objective: number) => ({
        total_objective, constraints: {}, lambdas: {}, converged: true, iterations: null,
        cd_iterations: null, clamp_rate: null, history: null, adjustments: null,
        factor_tables: null, diagnostics_errors: [],
      })
      const config = seedSolve({
        result: ratebook,
        originalResult: ratebook,
        selectedPointIndex: 0,
        frontier: {
          points: [{ total_objective: 10 }],
          point_summaries: [summary(10)],
          n_points: 1,
          points_returned: 1,
          constraint_names: [],
          points_limit: 2000,
          points_truncated: false,
        },
      })
      mockSelectFrontierPoint.mockResolvedValue({
        ...summary(10),
        status: "ok",
        point_index: 0,
        baseline_objective: 0,
        baseline_constraints: {},
        factor_tables: { age_band: [{ __factor_group__: "17-25", optimal_scenario_value: 1.1, quote_count: 40 }] },
        error: null,
      })
      renderConfig(makeProps({ config }))

      expect(screen.queryByRole("button", { name: "Download factor tables (CSV)" })).not.toBeInTheDocument()
      fireEvent.click(screen.getByRole("button", { name: "Load factor tables for CSV" }))
      await waitFor(() => expect(mockSelectFrontierPoint).toHaveBeenCalledWith(
        { job_id: "job_pub", point_index: 0, include_ratebook_tables: true },
        { signal: expect.any(AbortSignal) },
      ))
      expect(await screen.findByRole("button", { name: "Download factor tables (CSV)" })).toBeInTheDocument()
    })

    function seedRatebookFrontier() {
      const ratebook = makeSolveResult({ mode: "ratebook", factor_tables: {}, combined_factor_bounds: { min: 0.9, max: 1.1 } })
      const summary = (total_objective: number) => ({
        total_objective, constraints: {}, lambdas: {}, converged: true, iterations: null,
        cd_iterations: null, clamp_rate: null, history: null, adjustments: null,
        factor_tables: null, diagnostics_errors: [],
      })
      const config = seedSolve({
        result: ratebook,
        originalResult: ratebook,
        selectedPointIndex: 0,
        frontier: {
          points: [{ total_objective: 10 }],
          point_summaries: [summary(10)],
          n_points: 1,
          points_returned: 1,
          constraint_names: [],
          points_limit: 2000,
          points_truncated: false,
        },
      })
      const reply = {
        ...summary(10),
        status: "ok",
        point_index: 0,
        baseline_objective: 0,
        baseline_constraints: {},
        factor_tables: { age_band: [{ __factor_group__: "17-25", optimal_scenario_value: 1.1, quote_count: 40 }] },
        error: null,
      }
      let resolveReply: (value: unknown) => void = () => {}
      mockSelectFrontierPoint.mockReturnValue(new Promise((resolve) => { resolveReply = resolve }))
      return { config, reply, deliver: () => act(async () => { resolveReply(reply) }) }
    }

    /** The Export pane's alert that starts with `text`. */
    async function findAlert(text: string): Promise<HTMLElement> {
      const alert = (await screen.findByText(new RegExp(`^${text}`))).closest<HTMLElement>("[role=alert]")
      if (!alert) throw new Error(`"${text}" is not in an alert`)
      return alert
    }

    it("aborts a factor-table load the target moved past, and keeps the chosen target", async () => {
      const { config, deliver } = seedRatebookFrontier()
      renderConfig(makeProps({ config }))
      fireEvent.click(screen.getByRole("button", { name: "Load factor tables for CSV" }))
      const signal = mockSelectFrontierPoint.mock.calls[0][1].signal as AbortSignal
      expect(signal.aborted).toBe(false)
      fireEvent.change(screen.getByRole("combobox", { name: "Result to publish" }), { target: { value: "" } })
      expect(signal.aborted).toBe(true)

      await deliver()
      const cached = useNodeResultsStore.getState().solveResults.opt_1
      expect(cached?.selectedPointIndex).toBeNull()
      expect(cached?.frontier?.point_summaries[0].factor_tables).toBeNull()
    })

    it("says a frontier point that is gone cannot load its factor tables, with no Retry", async () => {
      const { config } = seedRatebookFrontier()
      const { ApiError } = await vi.importActual<typeof import("../../api/client")>("../../api/client")
      mockSelectFrontierPoint.mockReset()
      mockSelectFrontierPoint.mockRejectedValueOnce(new ApiError("HTTP 410", 410, "gone", undefined, {
        error_code: "frontier_point_unavailable",
        message: "Frontier point 1 is no longer available. Re-run the solve to inspect it.",
      }))
      renderConfig(makeProps({ config }))
      fireEvent.click(screen.getByRole("button", { name: "Load factor tables for CSV" }))

      const alert = await findAlert("Factor tables could not be loaded")
      expect(alert).toHaveTextContent("Frontier point 1 is no longer available. Re-run the solve to inspect it.")
      expect(within(alert).queryByRole("button", { name: "Retry" })).toBeNull()
      expect(screen.queryByRole("button", { name: "Load factor tables for CSV" })).toBeNull()
      expect(mockSelectFrontierPoint).toHaveBeenCalledTimes(1)
    })

    it("offers Retry after any other factor-table failure, and Retry loads them", async () => {
      const { config, reply } = seedRatebookFrontier()
      mockSelectFrontierPoint.mockReset()
      mockSelectFrontierPoint
        .mockRejectedValueOnce(Object.assign(new Error("HTTP 500"), { detail: "Rates unavailable." }))
        .mockResolvedValueOnce(reply)
      renderConfig(makeProps({ config }))
      fireEvent.click(screen.getByRole("button", { name: "Load factor tables for CSV" }))

      const alert = await findAlert("Factor tables could not be loaded")
      expect(alert).toHaveTextContent("Rates unavailable.")
      fireEvent.click(within(alert).getByRole("button", { name: "Retry" }))

      expect(await screen.findByRole("button", { name: "Download factor tables (CSV)" })).toBeInTheDocument()
      expect(mockSelectFrontierPoint).toHaveBeenCalledTimes(2)
    })

    it("reissues a factor-table load another point's apply replaced, without an error", async () => {
      const { config, reply } = seedRatebookFrontier()
      const { ApiError } = await vi.importActual<typeof import("../../api/client")>("../../api/client")
      mockSelectFrontierPoint.mockReset()
      mockSelectFrontierPoint
        .mockRejectedValueOnce(new ApiError("HTTP 409", 409, "replaced", undefined, {
          error_code: "frontier_point_apply_replaced",
          message: "Another frontier point was requested while this one waited.",
        }))
        .mockResolvedValueOnce(reply)
      renderConfig(makeProps({ config }))
      fireEvent.click(screen.getByRole("button", { name: "Load factor tables for CSV" }))

      expect(await screen.findByRole("button", { name: "Download factor tables (CSV)" })).toBeInTheDocument()
      expect(mockSelectFrontierPoint).toHaveBeenCalledTimes(2)
      expect(screen.queryByText(/Factor tables could not be loaded/)).toBeNull()
    })

    it("drops a factor-table reply for a job the node has moved past", async () => {
      const { config, deliver } = seedRatebookFrontier()
      renderConfig(makeProps({ config }))
      fireEvent.click(screen.getByRole("button", { name: "Load factor tables for CSV" }))
      act(() => {
        const previous = useNodeResultsStore.getState().solveResults.opt_1
        if (!previous || previous.result === null) throw new Error("The seeded solve has no result")
        useNodeResultsStore.setState({
          solveResults: { opt_1: { ...previous, jobId: "job_newer", selectedPointIndex: 0 } },
        })
      })

      await deliver()
      const cached = useNodeResultsStore.getState().solveResults.opt_1
      expect(cached?.jobId).toBe("job_newer")
      expect(cached?.frontier?.point_summaries[0].factor_tables).toBeNull()
      expect(cached?.result?.factor_tables).toEqual({})
    })

    it("publishes the chosen frontier point, the same selection the preview shows", async () => {
      const config = seedSolve({
        frontier: {
          points: [{ total_objective: 10 }, { total_objective: 20 }],
          point_summaries: [10, 20].map((total_objective) => ({
            total_objective,
            constraints: {},
            lambdas: {},
            converged: true,
            iterations: null,
            cd_iterations: null,
            clamp_rate: null,
            history: null,
            adjustments: null,
            factor_tables: null,
          })),
          n_points: 2,
          points_returned: 2,
          constraint_names: [],
          points_limit: 2000,
          points_truncated: false,
        },
      })
      mockLogOptimiserToMlflow.mockResolvedValue({ status: "ok", backend: "local", experiment_name: "My Optimiser", run_id: "run_7", run_url: null, tracking_uri: "" })
      renderConfig(makeProps({ config }))

      fireEvent.change(screen.getByRole("combobox", { name: "Result to publish" }), { target: { value: "1" } })
      expect(useNodeResultsStore.getState().solveResults.opt_1?.selectedPointIndex).toBe(1)
      fireEvent.click(screen.getByRole("button", { name: "Log to MLflow" }))
      await waitFor(() => expect(mockLogOptimiserToMlflow).toHaveBeenCalledWith(expect.objectContaining({
        job_id: "job_pub",
        point_index: 1,
        stale: false,
      })))
      expect(await screen.findByTestId("optimiser-log-receipt")).toHaveTextContent("Logged frontier point 2 to My Optimiser: run run_7")
    })

    it("labels publishing an outdated result and records it on the request", async () => {
      const config = seedSolve()
      mockSaveOptimiser.mockResolvedValue({ status: "ok", path: "p", apply_path: "p", message: "" })
      renderConfig(makeProps({ config: { ...config, objective: "loss_ratio" } }))

      expect(screen.getByText(/has changed since this result was solved/)).toBeInTheDocument()
      fireEvent.click(screen.getByRole("button", { name: "Save outdated result" }))
      await waitFor(() => expect(mockSaveOptimiser).toHaveBeenCalledWith(expect.objectContaining({ stale: true })))
      expect(screen.getByRole("button", { name: "Log outdated result" })).toBeInTheDocument()
    })

    it("logs to the node's own destination and experiment, read at click time", async () => {
      const config = seedSolve()
      mockLogOptimiserToMlflow.mockResolvedValue({ status: "ok", backend: "local", experiment_name: "e", run_id: "r", run_url: null, tracking_uri: "" })
      const made = makeProps({ config: { ...config, mlflow_destination: "local", mlflow_experiment: "/Shared/pricing/opt" } })
      const view = renderConfig(made)
      fireEvent.click(screen.getByRole("button", { name: "Log to MLflow" }))
      await waitFor(() => expect(mockLogOptimiserToMlflow).toHaveBeenLastCalledWith(expect.objectContaining({
        destination: "local",
        experiment_name: "/Shared/pricing/opt",
      })))

      // Back to Local folder with no experiment: the next log follows the config.
      view.rerender(
        <GraphProvider requestScope={documentRequestScope} allNodes={made.graph.allNodes} edges={made.graph.edges}>
          <PaneBoundConfig {...made.componentProps} config={config} />
        </GraphProvider>,
      )
      fireEvent.click(screen.getByRole("button", { name: "Log to MLflow" }))
      await waitFor(() => expect(mockLogOptimiserToMlflow).toHaveBeenLastCalledWith(expect.objectContaining({
        destination: "",
        experiment_name: null,
      })))
    })

    it("shows the server's MLflow failure and offers the connection test", async () => {
      const config = seedSolve()
      const { ApiError } = await vi.importActual<typeof import("../../api/client")>("../../api/client")
      mockLogOptimiserToMlflow.mockRejectedValueOnce(new ApiError("HTTP 502", 502, undefined, undefined, {
        error_code: "mlflow_connectivity",
        message: "Could not reach the MLflow tracking server, so the run was not logged.",
      }))
      renderConfig(makeProps({ config }))
      fireEvent.click(screen.getByRole("button", { name: "Log to MLflow" }))

      expect(await screen.findByText(
        "MLflow log failed: Could not reach the MLflow tracking server, so the run was not logged.",
      )).toBeInTheDocument()
      expect(screen.queryByText(/ApiError|HTTP 502/)).toBeNull()
      expect(screen.getByRole("button", { name: "Test connection in MLflow settings" })).toBeInTheDocument()
    })

    it("shows the server's detail when a save fails", async () => {
      const config = seedSolve()
      mockSaveOptimiser.mockRejectedValueOnce({ message: "HTTP 422", detail: "The selected point cannot be saved." })
      renderConfig(makeProps({ config }))
      fireEvent.click(screen.getByRole("button", { name: "Save to file" }))
      expect(await screen.findByText("Save failed: The selected point cannot be saved.")).toBeInTheDocument()
      expect(screen.queryByText(/\[object Object\]/)).toBeNull()
    })

    it("disables Log with the node's own destination reason and a Configure link", () => {
      const config = seedSolve()
      setMlflowInventory({ destinations: [MLFLOW_SERVER_UNCONFIGURED, MLFLOW_LOCAL] })
      useUIStore.setState({ mlflowSettingsOpen: false })
      renderConfig(makeProps({ config: { ...config, mlflow_destination: "server" } }))

      expect(screen.getByRole("button", { name: "Log to MLflow" })).toBeDisabled()
      expect(screen.getAllByText(new RegExp(MLFLOW_SERVER_UNCONFIGURED.detail.slice(0, 30))).length).toBeGreaterThan(0)
      fireEvent.click(screen.getAllByRole("button", { name: "Configure MLflow" })[0])
      expect(useUIStore.getState().mlflowSettingsOpen).toBe(true)
    })

    it("keeps Log enabled when only another remote is unconfigured", () => {
      const config = seedSolve()
      setMlflowInventory({ destinations: [MLFLOW_SERVER_UNCONFIGURED, MLFLOW_LOCAL] })
      renderConfig(makeProps({ config: { ...config, mlflow_destination: "local" } }))
      expect(screen.getByRole("button", { name: "Log to MLflow" })).toBeEnabled()
    })

    it("offers the factor tables as CSV for a ratebook result and states its collar", () => {
      const ratebook = makeSolveResult({
        mode: "ratebook",
        factor_tables: { age_band: [{ __factor_group__: "17-25", optimal_scenario_value: 1.1, quote_count: 40 }] },
        // The solver's Float32 grid ends, widened to float64.
        combined_factor_bounds: { min: 0.800000011920929, max: 1.2000000476837158 },
      })
      const config = seedSolve({ result: ratebook, originalResult: ratebook })
      renderConfig(makeProps({ config }))
      expect(screen.getByRole("button", { name: "Download factor tables (CSV)" })).toBeInTheDocument()
      expect(screen.getByTestId("optimiser-combined-factor-collar")).toHaveTextContent(
        "Combined factor collar [0.8, 1.2] — apply it in your rating engine.",
      )
    })

    it("refuses to offer a ratebook CSV without the solve's collar", () => {
      const ratebook = makeSolveResult({
        mode: "ratebook",
        factor_tables: { age_band: [{ __factor_group__: "17-25", optimal_scenario_value: 1.1, quote_count: 40 }] },
        combined_factor_bounds: null,
      })
      const config = seedSolve({ result: ratebook, originalResult: ratebook })
      renderConfig(makeProps({ config }))
      expect(screen.queryByRole("button", { name: "Download factor tables (CSV)" })).not.toBeInTheDocument()
      expect(screen.getByRole("alert")).toHaveTextContent("no combined factor collar")
    })

    it("states no collar for an online result", () => {
      const config = seedSolve()
      renderConfig(makeProps({ config }))
      expect(screen.queryByTestId("optimiser-combined-factor-collar")).not.toBeInTheDocument()
    })
  })

  describe("MLflow section", () => {
    withPane("export")

    const OPTIMISER_NODE: SimpleNode = {
      id: "opt_1",
      data: { label: "My Optimiser", description: "", nodeType: "optimiser", config: {} },
    }

    /** Render the Export pane with the optimiser node in the graph. */
    function renderMlflowSection(overrides: MakePropsOverrides = {}) {
      const made = makeProps({
        allNodes: [...DEFAULT_GRAPH_NODES, OPTIMISER_NODE],
        ...overrides,
      })
      renderConfig(made)
      return made.componentProps
    }

    /** Text anywhere in the panel EXCEPT inside a tooltip. */
    function proseText(pattern: RegExp) {
      return screen.queryByText(pattern, { ignore: "[role='tooltip'],script,style" })
    }

    /** Hover the icon's Tooltip wrapper; read the bubble the icon itself is described by. */
    function tooltipTextOf(ariaLabel: string): string {
      const icon = screen.getByLabelText(ariaLabel)
      fireEvent.mouseEnter(icon.parentElement!)
      return document.getElementById(icon.getAttribute("aria-describedby")!)!.textContent ?? ""
    }

    it("mounts the destination selector and drops the instruction prose", () => {
      renderMlflowSection()
      expect(screen.getByRole("radiogroup", { name: "MLflow destination" })).toBeTruthy()
      expect(proseText(/nothing is logged automatically/i)).toBeNull()
      expect(proseText(/toolbar/i)).toBeNull()
    })

    it("heads the always-open section with the manual-logging explainer", () => {
      renderMlflowSection()
      expect(screen.getByRole("heading", { name: "MLflow logging" })).toBeInTheDocument()
      expect(screen.queryByRole("button", { name: /MLflow logging/i })).not.toBeInTheDocument()
      expect(tooltipTextOf("About MLflow logging")).toMatch(/Nothing is logged automatically/)
    })

    it("names the Databricks default experiment path when the node chooses Databricks", () => {
      setMlflowInventory({
        destinations: [MLFLOW_DATABRICKS, MLFLOW_SERVER, MLFLOW_LOCAL],
      })
      renderMlflowSection({
        config: {
          mode: "online",
          objective: "premium",
          constraints: {},
          mlflow_destination: "databricks",
        },
      })
      const help = tooltipTextOf("About the experiment path")
      expect(help).toContain("Leave blank to use /Shared/haute/My Optimiser.")
      expect(help).toContain("named group")
      expect(help).toContain("workspace folder path")
      expect(screen.getByLabelText("About the experiment path")).toHaveAccessibleDescription(
        /named group/,
      )
      expect(screen.getByLabelText("MLflow experiment path")).toHaveAttribute(
        "placeholder",
        "/Shared/haute/My Optimiser",
      )
    })

    it("names the bare node label when the node names no destination under the same inventory", () => {
      setMlflowInventory({
        destinations: [MLFLOW_DATABRICKS, MLFLOW_SERVER, MLFLOW_LOCAL],
      })
      renderMlflowSection({
        config: {
          mode: "online",
          objective: "premium",
          constraints: {},
        },
      })
      const help = tooltipTextOf("About the experiment path")
      expect(help).toContain("Leave blank to use My Optimiser.")
      expect(help).toContain("named group")
      expect(help).toContain("workspace folder path")
      expect(screen.getByLabelText("MLflow experiment path")).toHaveAttribute(
        "placeholder",
        "My Optimiser",
      )
    })

    it("writes an explicit destination choice to the node config", () => {
      setMlflowInventory({
        destinations: [MLFLOW_DATABRICKS, MLFLOW_SERVER, MLFLOW_LOCAL],
      })
      const props = renderMlflowSection()
      fireEvent.click(screen.getByRole("radio", { name: /MLflow server/ }))
      expect(props.onUpdate).toHaveBeenCalledWith("mlflow_destination", "server")
    })
  })
})

// ═══════════════════════════════════════════════════════════════════
// Factors table: ratebook and validation factors (OPT-V09A)
// ═══════════════════════════════════════════════════════════════════

describe("OptimiserConfig factors table", () => {
  withPane("factors")

  const DATA_COLUMNS = [
    { name: "premium", dtype: "Float64" },
    { name: "volume", dtype: "Float64" },
    { name: "quote_id", dtype: "String" },
    { name: "scenario_index", dtype: "Int64" },
    { name: "scenario_value", dtype: "Float64" },
    { name: "region", dtype: "String" },
  ]
  const REGION_COLUMNS = [
    { name: "quote_id", dtype: "String" },
    { name: "region", dtype: "String" },
    { name: "channel", dtype: "String" },
  ]
  const NODES: SimpleNode[] = [
    { id: "scored_node", data: { label: "scored", description: "", nodeType: "dataInput", config: {} } },
    { id: "regions_node", data: { label: "regions", description: "", nodeType: "dataInput", config: {} } },
    { id: "stray_node", data: { label: "stray", description: "", nodeType: "dataInput", config: {} } },
  ]
  const EDGES: SimpleEdge[] = [
    { id: "e-scored", source: "scored_node", target: "opt_1" },
    { id: "e-regions", source: "regions_node", target: "opt_1" },
  ]

  function analysisProps(config: Record<string, unknown> = {}) {
    return makeProps({
      config: {
        mode: "online",
        objective: "premium",
        constraints: {},
        data_input: "scored",
        ...config,
      },
      allNodes: NODES,
      edges: EDGES,
    })
  }

  function columnChoices(): string[] {
    const group = screen.getByRole("group", { name: "Factors" })
    return within(group)
      .getAllByRole("checkbox", { name: /for validation$/ })
      .map((box) => (box.getAttribute("aria-label") ?? "").replace(/^Use (.*) for validation$/, "$1"))
  }

  beforeEach(() => {
    mockUseDataInputColumns.mockImplementation((nodeId: string) =>
      nodeId === "regions_node" ? REGION_COLUMNS : DATA_COLUMNS,
    )
  })

  it("lists only the connected inputs, the data input first", () => {
    renderConfig(analysisProps())

    const select = screen.getByRole("combobox", { name: "Validation input" }) as HTMLSelectElement
    expect(select).toHaveValue("")
    expect(Array.from(select.options).map((option) => [option.value, option.text])).toEqual([
      ["", "scored (Objectives & Constraints input)"],
      ["regions", "regions"],
    ])
    expect(screen.getByText(/break the results down by segment/i)).toBeInTheDocument()
  })

  it("offers the chosen frame's columns, never the quote id", () => {
    const { unmount } = renderConfig(analysisProps())
    expect(columnChoices()).toEqual(["premium", "volume", "scenario_index", "scenario_value", "region"])
    unmount()

    renderConfig(analysisProps({ analysis_input: "regions" }))
    expect(columnChoices()).toEqual(["region", "channel"])
    expect(mockUseDataInputColumns).toHaveBeenCalledWith(
      "regions_node", expect.anything(), expect.anything(), undefined, undefined, expect.anything(),
    )
  })

  it("toggles a column into and out of the configuration", () => {
    const props = analysisProps({ analysis_columns: ["region"] })
    renderConfig(props)

    fireEvent.click(screen.getByRole("checkbox", { name: "Use volume for validation" }))
    expect(props.componentProps.onUpdate).toHaveBeenCalledWith("analysis_columns", ["region", "volume"])
    fireEvent.click(screen.getByRole("checkbox", { name: "Use region for validation" }))
    expect(props.componentProps.onUpdate).toHaveBeenCalledWith("analysis_columns", [])
  })

  it("switching the frame removes the columns the new frame does not have", async () => {
    const onUpdate = vi.fn()
    renderStatefulConfig(analysisProps({ analysis_columns: ["region", "premium"] }), onUpdate)

    fireEvent.change(screen.getByRole("combobox", { name: "Validation input" }), {
      target: { value: "regions" },
    })

    await waitFor(() => {
      expect(onUpdate).toHaveBeenCalledWith("analysis_columns", ["region"])
    })
    expect(onUpdate).toHaveBeenCalledWith("analysis_input", "regions")
    expect(screen.getByRole("checkbox", { name: "Use region for validation" })).toBeChecked()
  })

  it("settles a switch to an identically structured frame, so a later schema edit prunes nothing", async () => {
    mockUseDataInputColumns.mockImplementation(() => DATA_COLUMNS)
    const onUpdate = vi.fn()
    const view = renderStatefulConfig(analysisProps({ analysis_columns: ["region", "premium"] }), onUpdate)

    fireEvent.change(screen.getByRole("combobox", { name: "Validation input" }), {
      target: { value: "regions" },
    })
    expect(onUpdate).toHaveBeenCalledWith("analysis_input", "regions")

    // The validation frame later loses a column through an unrelated upstream edit.
    mockUseDataInputColumns.mockImplementation((nodeId: string) =>
      nodeId === "regions_node" ? DATA_COLUMNS.filter((column) => column.name !== "premium") : DATA_COLUMNS,
    )
    fireEvent.click(screen.getByRole("checkbox", { name: "Use volume for validation" }))
    await waitFor(() => expect(onUpdate).toHaveBeenCalledWith("analysis_columns", ["region", "premium", "volume"]))
    expect(onUpdate).not.toHaveBeenCalledWith("analysis_columns", ["region"])
    expect(onUpdate).not.toHaveBeenCalledWith("analysis_columns", ["region", "volume"])
    expect(view.container).toHaveTextContent(/“premium” is not a column of the validation input/)
  })

  it("flags a configured column the frame lacks without rewriting the configuration", () => {
    const props = analysisProps({ analysis_input: "regions", analysis_columns: ["region", "segment"] })
    renderConfig(props)

    expect(screen.getByText(/“segment” is not a column of the validation input/)).toBeInTheDocument()
    expect(props.componentProps.onUpdate).not.toHaveBeenCalledWith("analysis_columns", expect.anything())
    showPane("solve")
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Validation factor “segment” is not a column of the validation input.",
    )
  })

  it("flags a validation input that is no longer connected", () => {
    renderConfig(analysisProps({ analysis_input: "stray", analysis_columns: ["region"] }))

    expect(screen.getByRole("combobox", { name: "Validation input" })).toHaveValue("stray")
    expect(screen.getByText("The configured validation input is not connected.")).toBeInTheDocument()
    showPane("solve")
    expect(screen.getByRole("alert")).toHaveTextContent("The selected validation input is not connected.")
  })

  it("disables further choices at twelve columns", () => {
    const many = Array.from({ length: 12 }, (_, index) => ({ name: `c${index}`, dtype: "String" }))
    mockUseDataInputColumns.mockImplementation(() => [...many, { name: "c12", dtype: "String" }])
    renderConfig(analysisProps({ analysis_columns: many.map((column) => column.name) }))

    expect(screen.getByRole("checkbox", { name: "Use c12 for validation" })).toBeDisabled()
    expect(screen.getByRole("checkbox", { name: "Use c0 for validation" })).toBeEnabled()
    expect(screen.getByText("12 of 12 validation")).toBeInTheDocument()
  })

  it("lists rating factors first, each with a ratebook and a validation choice", () => {
    vi.mocked(classifyBandingNode).mockReturnValue({
      levels: { region: ["North", "South"], age_band: ["Young", "Old", "Senior"] },
      configuredOutputs: ["region", "age_band"],
      zeroLevelOutputs: [],
      zeroLevelIssues: [],
    })
    const props = makeProps({
      config: {
        mode: "ratebook",
        objective: "premium",
        constraints: {},
        data_input: "scored",
        banding_source: "Banding",
        factor_columns: [["age_band"]],
        analysis_columns: ["region"],
      },
      allNodes: [...NODES, { id: "banding_1", data: { label: "Banding", description: "", nodeType: "banding", config: {} } }],
      edges: [...EDGES, { id: "e-banding", source: "banding_1", target: "opt_1" }],
    })
    renderConfig(props)

    expect(columnChoices()).toEqual(["age_band", "region", "premium", "volume", "scenario_index", "scenario_value"])
    expect(screen.getByText("1 ratebook · 1 of 12 validation")).toBeInTheDocument()
    expect(screen.getByText("3 levels")).toBeInTheDocument()

    // A rating factor the validation input lacks can only be optimised.
    expect(screen.getByRole("checkbox", { name: "Use age_band for ratebook optimisation" })).toBeChecked()
    expect(screen.getByRole("checkbox", { name: "Use age_band for validation" })).toBeDisabled()
    // A rating factor the input has takes both.
    const regionRatebook = screen.getByRole("checkbox", { name: "Use region for ratebook optimisation" })
    expect(regionRatebook).not.toBeChecked()
    expect(screen.getByRole("checkbox", { name: "Use region for validation" })).toBeChecked()
    // A plain column is validation only.
    expect(screen.getByRole("checkbox", { name: "Use premium for ratebook optimisation" })).toBeDisabled()

    fireEvent.click(regionRatebook)
    expect(props.componentProps.onUpdate).toHaveBeenCalledWith("factor_columns", [["age_band"], ["region"]])
  })

  it("filters the factors by search", () => {
    renderConfig(analysisProps())
    fireEvent.change(screen.getByRole("textbox", { name: "Search factors" }), { target: { value: "scen" } })
    expect(columnChoices()).toEqual(["scenario_index", "scenario_value"])
    fireEvent.change(screen.getByRole("textbox", { name: "Search factors" }), { target: { value: "zzz" } })
    expect(screen.getByText("No matching factors.")).toBeInTheDocument()
  })

  it("marks the solve stale when the validation factors change", () => {
    const config = { mode: "online", objective: "premium", constraints: {}, data_input: "scored" }
    useNodeResultsStore.setState({
      solveResults: {
        opt_1: {
          result: makeSolveResult(),
          originalResult: makeSolveResult(),
          jobId: "job_1",
          configHash: hashConfig(config),
          source: "live",
          structuralVersion: useGraphStore.getState().structuralVersion,
          constraints: {},
          nodeLabel: "Opt",
          frontier: null,
          selectedPointIndex: null,
        },
      },
    })
    renderConfig(analysisProps({ analysis_columns: ["region"] }))
    showPane("solve")
    expect(screen.getByText("Config changed since last solve")).toBeInTheDocument()
  })
})

describe("Solving a child of a submodel with two occurrences", () => {
  // The owner "pricing" and its read-only copy "pricing_copy" show the same child, opt_1.
  const OWNER = { instanceId: "pricing", definitionId: "pricing" }
  const COPY = { instanceId: "pricing_copy", definitionId: "pricing" }
  const ownerKey = addressKey(childAddress(OWNER.instanceId, "opt_1"))
  const copyKey = addressKey(childAddress(COPY.instanceId, "opt_1"))
  const CONFIG = { mode: "online", objective: "premium", constraints: { loss_ratio: { max: 35 } } }

  function loadOccurrences() {
    const definition: SubmodelDefinition = {
      definitionId: "pricing",
      file: "modules/pricing.py",
      graph: {
        nodes: [makeIdentifiedNode("opt_1", "optimiser", { data: { label: "Optimiser", nodeType: "optimiser", config: CONFIG } })],
        edges: [],
      },
      inputPorts: [{ name: "policy", targets: [{ nodeId: "opt_1", handleId: null }] }],
      outputPorts: [],
    }
    const occurrence = (id: string, instanceOf?: string) => makeIdentifiedNode(id, "submodel", {
      data: {
        label: id,
        nodeType: "submodel",
        config: { definition_id: "pricing", alias: id, ...(instanceOf ? { instance_of: instanceOf } : {}) },
      },
    })
    useGraphStore.getState().loadGraphSnapshot({
      nodes: [makeIdentifiedNode("source", "dataInput"), occurrence(OWNER.instanceId), occurrence(COPY.instanceId, OWNER.instanceId)],
      edges: [
        { id: "feed", source: "source", target: OWNER.instanceId, targetHandle: "in__policy" },
        { id: "feed_copy", source: "source", target: COPY.instanceId, targetHandle: "in__policy" },
      ],
      preamble: "",
      submodels: { pricing: definition },
    })
  }

  /** Open `view` and render the child's editor there. */
  function renderIn(view: typeof OWNER, overrides: MakePropsOverrides = {}) {
    act(() => {
      const store = useGraphStore.getState()
      if (store.focus) store.exitSubmodelView()
      store.enterSubmodelView(view)
    })
    return renderConfig(makeProps({ config: CONFIG, ...overrides }))
  }

  /** What the background poller does: complete every running solve under the key it is kept under. */
  function completeRunningSolves() {
    act(() => {
      for (const key of Object.keys(useNodeResultsStore.getState().solveJobs)) {
        useNodeResultsStore.getState().completeSolveJob(key, makeSolveResult({ converged: true, iterations: 15 }))
      }
    })
  }

  beforeEach(() => {
    loadOccurrences()
  })

  it("keeps a solve completed in the owner's child out of the copy's", async () => {
    mockSolveOptimiser.mockResolvedValue({ status: "started", job_id: "job_owner", error: null })
    renderIn(OWNER, { activePane: "solve" })
    fireEvent.click(screen.getByRole("button", { name: /Optimise/ }))
    await waitFor(() => expect(useNodeResultsStore.getState().solveJobs[ownerKey]?.jobId).toBe("job_owner"))
    expect(useNodeResultsStore.getState().solveJobs.opt_1).toBeUndefined()

    completeRunningSolves()
    expect(screen.getByText(/15 iterations/)).toBeInTheDocument()

    cleanup()
    renderIn(COPY, { activePane: "solve" })
    expect(screen.queryByText(/15 iterations/)).not.toBeInTheDocument()
    expect(useNodeResultsStore.getState().solveResults[copyKey]).toBeUndefined()
  })

  it("keeps a solve started in the owner with the owner when its start is answered after leaving it, and stops it there", async () => {
    let respond: (value: unknown) => void = () => {}
    mockSolveOptimiser.mockReturnValue(new Promise((resolve) => { respond = resolve }))
    renderIn(OWNER, { activePane: "solve" })
    fireEvent.click(screen.getByRole("button", { name: /Optimise/ }))
    await waitFor(() => expect(mockSolveOptimiser).toHaveBeenCalledTimes(1))

    // Navigating away unmounts the panel before the start is answered.
    cleanup()
    renderIn(COPY, { activePane: "solve" })
    await act(async () => {
      respond({ status: "started", job_id: "job_owner", error: null })
    })

    expect(useNodeResultsStore.getState().solveJobs[ownerKey]?.jobId).toBe("job_owner")
    expect(useNodeResultsStore.getState().solveJobs[copyKey]).toBeUndefined()
    expect(useNodeResultsStore.getState().solveJobs.opt_1).toBeUndefined()
    expect(screen.queryByRole("button", { name: "Stop" })).not.toBeInTheDocument()

    cleanup()
    mockCancelOptimiserSolve.mockResolvedValue({
      status: "cancelled",
      progress: 0.4,
      message: "Cancelled by user",
      elapsed_seconds: 3,
      result: null,
      frontier: null,
      terminal_reason: "cancelled",
      execution_metrics: null,
    })
    renderIn(OWNER, { activePane: "solve" })
    fireEvent.click(screen.getByRole("button", { name: "Stop" }))
    await waitFor(() => expect(useNodeResultsStore.getState().solveJobs[ownerKey]).toBeUndefined())
    expect(mockCancelOptimiserSolve).toHaveBeenCalledWith("job_owner")
    expect(useNodeResultsStore.getState().solveResults[ownerKey]?.failedAttempt?.error).toBe("Cancelled by user")
    expect(useNodeResultsStore.getState().solveResults[copyKey]).toBeUndefined()
  })

  it("records a solve refused after leaving the owner with the owner", async () => {
    let refuse: (reason: unknown) => void = () => {}
    mockSolveOptimiser.mockReturnValue(new Promise((_, reject) => { refuse = reject }))
    renderIn(OWNER, { activePane: "solve" })
    fireEvent.click(screen.getByRole("button", { name: /Optimise/ }))
    await waitFor(() => expect(mockSolveOptimiser).toHaveBeenCalledTimes(1))

    cleanup()
    renderIn(COPY, { activePane: "solve" })
    await act(async () => {
      refuse(new Error("The solver ran out of memory"))
    })

    expect(useNodeResultsStore.getState().solveResults[ownerKey]?.failedAttempt?.error).toContain("The solver ran out of memory")
    expect(useNodeResultsStore.getState().solveResults[copyKey]).toBeUndefined()
    expect(useNodeResultsStore.getState().solveResults.opt_1).toBeUndefined()
    expect(screen.queryByText(/The solver ran out of memory/)).not.toBeInTheDocument()
  })

  it("keeps a frontier choice and a save made in the owner's Export pane out of the copy's", async () => {
    const frontier = makeOnlineFrontier(2)
    const solved = (jobId: string) => ({
      result: makeSolveResult(),
      originalResult: makeSolveResult(),
      jobId,
      configHash: solveConfigHash(CONFIG),
      source: "live",
      structuralVersion: useGraphStore.getState().structuralVersion,
      constraints: {},
      nodeLabel: "Optimiser",
      frontier,
      selectedPointIndex: null,
    })
    useNodeResultsStore.setState({ solveResults: { [ownerKey]: solved("job_owner"), [copyKey]: solved("job_copy") } })
    mockSaveOptimiser.mockResolvedValue({ status: "ok", path: "p", apply_path: "rating/files/models/owner.json", message: "" })
    const saveButton = () => screen.getByRole("button", { name: /^Save (to file|outdated result)$/ })

    renderIn(OWNER, { activePane: "export" })
    fireEvent.change(screen.getByRole("combobox", { name: "Result to publish" }), { target: { value: "1" } })
    expect(useNodeResultsStore.getState().solveResults[ownerKey]?.selectedPointIndex).toBe(1)
    expect(useNodeResultsStore.getState().solveResults[copyKey]?.selectedPointIndex).toBeNull()
    fireEvent.click(saveButton())
    await waitFor(() => expect(mockSaveOptimiser).toHaveBeenCalledWith(expect.objectContaining({ job_id: "job_owner", point_index: 1 })))
    expect(await screen.findByTestId("optimiser-save-receipt")).toHaveTextContent("rating/files/models/owner.json")
    expect(useOptimiserPublishStore.getState().byResultKey[ownerKey]?.saveReceipt?.apply_path).toBe("rating/files/models/owner.json")
    expect(useOptimiserPublishStore.getState().byResultKey.opt_1).toBeUndefined()

    cleanup()
    renderIn(COPY, { activePane: "export" })
    expect(screen.getByRole("combobox", { name: "Result to publish" })).toHaveValue("")
    expect(saveButton()).toBeInTheDocument()
    expect(screen.queryByTestId("optimiser-save-receipt")).not.toBeInTheDocument()
  })
})
