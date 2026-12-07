/**
 * Tests for SubmodelNode component.
 *
 * Tests: header title from the occurrence name, single collapsed input socket,
 * output port labels, canonical edge anchors, opacity when dimmed,
 * border style (dashed vs solid).
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, renderHook, act, screen, cleanup } from "@testing-library/react"
import { ReactFlowProvider, type Node, type NodeProps } from "@xyflow/react"
import SubmodelNode from "../../nodes/SubmodelNode"
import useNodeHandlers from "../../hooks/useNodeHandlers"
import { resolveEditorGraphIdentities } from "../../utils/editorIdentities"
import type { EditorIdentityBatchResponse } from "../../api/types"
import type { SubmodelDefinition, SubmodelFlowNode, SubmodelNodeData } from "../../types/node"
import {
  DEFAULT_TARGET_HANDLE,
  SUBMODEL_INPUT_HANDLE,
} from "../../utils/flowHandles"
import useGraphStore from "../../stores/useGraphStore"
import { SubmodelDefinitionsProvider } from "../../nodes/submodelDefinitions"

const DEFINITION_ID = "definition_pricing"

function graphNode(id: string) {
  return {
    id,
    position: { x: 0, y: 0 },
    data: { label: id, nodeType: "polars", config: {} },
  }
}

function setDefinition(overrides: Partial<SubmodelDefinition> = {}) {
  const definition: SubmodelDefinition = {
    definitionId: DEFINITION_ID,
    file: "submodels/pricing.py",
    graph: { nodes: [], edges: [] },
    inputPorts: [],
    outputPorts: [],
    ...overrides,
  }
  useGraphStore.setState({ submodels: { [DEFINITION_ID]: definition } })
}

beforeEach(() => setDefinition())
afterEach(() => {
  cleanup()
  useGraphStore.setState({ submodels: {}, nodes: [], edges: [] })
})

// ── Helpers ─────────────────────────────────────────────────────

function makeProps(
  data: Partial<Omit<SubmodelNodeData, "config">> & { label: string; config?: Record<string, unknown> },
  overrides: { selected?: boolean; isConnectable?: boolean } = {},
) {
  const fullData = {
    description: "",
    nodeType: "submodel",
    config: { definition_id: DEFINITION_ID, alias: "pricing" },
    _sourceHandleInputNames: Object.fromEntries(
      (useGraphStore.getState().submodels[String(data.config?.definition_id ?? DEFINITION_ID)] as SubmodelDefinition | undefined)?.outputPorts.map((port) => [`out__${port.name}`, port.name]) ?? [],
    ),
    ...data,
  }

  // NodeProps shape expected by ReactFlow node components
  return {
    id: "test-node",
    type: "submodel",
    data: fullData,
    selected: overrides.selected ?? false,
    isConnectable: overrides.isConnectable ?? true,
    positionAbsoluteX: 0,
    positionAbsoluteY: 0,
    zIndex: 0,
    dragging: false,
    dragHandle: undefined,
    parentId: undefined,
    sourcePosition: undefined,
    targetPosition: undefined,
    width: 240,
    height: 70,
  }
}

function renderNode(
  data: Partial<Omit<SubmodelNodeData, "config">> & { label: string; config?: Record<string, unknown> },
  opts: { selected?: boolean; isConnectable?: boolean } = {},
) {
  const props = makeProps(data, opts)
  return render(
    <ReactFlowProvider>
      <SubmodelNode {...(props as unknown as NodeProps<SubmodelFlowNode>)} />
    </ReactFlowProvider>,
  )
}

// ── Tests ───────────────────────────────────────────────────────

describe("SubmodelNode", () => {
  it.each([
    { ports: ["premium"], labels: ["pricing_2"] },
    { ports: ["premium", "audit"], labels: ["pricing_2_premium", "pricing_2_audit"] },
  ])("Create Instance renders resolved output labels for $ports", async ({ ports, labels }) => {
    setDefinition({
      outputPorts: ports.map((name) => ({ name, source: { nodeId: "score", handleId: null } })),
    })
    const owner: Node = {
      id: "pricing", type: "submodel", position: { x: 0, y: 0 },
      data: { label: "pricing", nodeType: "submodel", config: { definition_id: DEFINITION_ID, alias: "pricing" } },
    }
    useGraphStore.setState({ nodes: [owner], edges: [] })
    let release!: (response: EditorIdentityBatchResponse) => void
    const response = new Promise<EditorIdentityBatchResponse>((resolve) => { release = resolve })
    const setNodes = vi.fn((update: (nodes: Node[]) => Node[]) => {
      useGraphStore.setState((state) => ({ nodes: update(state.nodes) }))
    })
    const { result } = renderHook(() => useNodeHandlers({
      nodeIdCounter: { current: 0 }, lastSelectedKeyRef: { current: null },
      setNodes, setNodesAndEdges: vi.fn(), setSelectedNode: vi.fn(), setPreviewData: vi.fn(),
      fitView: vi.fn(),
      submodels: useGraphStore.getState().submodels,
      resolveNodeIdentities: async (nodes) => (await resolveEditorGraphIdentities({
        nodes, edges: [], submodels: useGraphStore.getState().submodels,
        reservedApiInputFrameLabels: new Set(), resolve: () => response,
      })).nodes,
    }))
    let creation!: Promise<void>
    act(() => { creation = result.current.handleCreateInstance(owner.id) })
    expect(setNodes).not.toHaveBeenCalled()
    await act(async () => {
      release({
        violations: [],
        identities: [{
          node_id: "pricing_2", label: "pricing_2", alias: "pricing_2", collision: null,
          function_name: "pricing_2", default_input_name: null, config_reference: null,
          source_handle_input_names: Object.fromEntries(ports.map((port, i) => [`out__${port}`, labels[i]])),
        }],
      })
      await creation
    })
    expect(setNodes).toHaveBeenCalledOnce()
    const created = useGraphStore.getState().nodes[1]
    // Render the committed node's data, without the fixture's identity defaults.
    const props = { ...makeProps({ label: "unused" }), id: created.id, data: created.data }
    render(<ReactFlowProvider><SubmodelNode {...(props as NodeProps<SubmodelFlowNode>)} /></ReactFlowProvider>)
    const body = screen.getByTestId("submodel-body")
    for (const label of labels) expect(body).toHaveTextContent(label)
    for (const port of ports) expect(screen.queryByText(port)).toBeNull()
  })

  it("labels an instance output with its authoritative executable name", () => {
    setDefinition({ outputPorts: [{ name: "premium", source: { nodeId: "score", handleId: null } }] })
    renderNode({ label: "copy", config: { definition_id: DEFINITION_ID, alias: "copy", instance_of: "pricing" }, _sourceHandleInputNames: { out__premium: "copy_premium" } })
    expect(screen.getByText("copy_premium")).toBeVisible()
    expect(screen.queryByText("premium")).toBeNull()
  })
  it("titles the header with the occurrence name in place of the type label", () => {
    renderNode({ label: "My Submodel" })
    const header = screen.getByTestId("submodel-header")
    const body = screen.getByTestId("submodel-body")
    const title = screen.getByTestId("submodel-title")

    expect(screen.queryByText("SUBMODEL")).toBeNull()
    expect(header).toContainElement(title)
    expect(body).not.toContainElement(title)
    expect(title).toHaveTextContent("My Submodel")
    expect(title).toHaveClass("flex-1", "text-[13px]", "font-semibold", "leading-tight")
    expect(title).not.toHaveClass("rounded-full")
    expect(title.style.background).toBe("")
    expect(title.style.border).toBe("")
    expect(title).toHaveStyle({ color: "var(--text-primary)" })
    expect(screen.getAllByText("My Submodel")).toHaveLength(1)
    expect(screen.getByRole("button")).toHaveAccessibleName(/^Submodel node: My Submodel/)
  })
  it("keeps the definition child count in accessibility text, not the body", () => {
    setDefinition({
      graph: {
        nodes: [graphNode("a"), graphNode("b"), graphNode("c")],
        edges: [],
      },
    })
    renderNode({ label: "Pricing" })
    expect(screen.queryByText("3 nodes")).toBeNull()
    expect(screen.getByRole("button")).toHaveAccessibleName(/3 child nodes/)
  })
  it("does not display the definition file path", () => {
    renderNode({ label: "Test" })
    expect(screen.queryByText("submodels/pricing.py")).toBeNull()
  })
  it("keeps unavailable recovery handles disabled and exposes the load status", () => {
    useGraphStore.setState({ edges: [{
      id: "edge-in",
      source: "upstream",
      target: "test-node",
      targetHandle: "in__claims",
    }] })
    const { container } = renderNode({
      label: "Legacy inputs",
      config: { definition_id: "missing-definition", alias: "legacy" },
      _loadAvailability: "unavailable",
      _sourceHandleInputNames: { out__output_1: "output_1" },
    })
    expect(screen.getByTestId("submodel-load-availability")).toHaveTextContent("unavailable")
    expect(screen.getByRole("button")).toHaveAccessibleName(/unavailable/)
    expect(screen.getByTestId("submodel-recovery-ports")).toBeInTheDocument()
    expect(container.querySelector('[data-handleid="out__output_1"]')).toHaveClass("react-flow__handle")
    expect(container.querySelector('[data-handleid="out__output_1"]')).toHaveStyle("pointer-events: none")
  })
  it("renders one generic input socket when its interface is empty", () => {
    const { container } = renderNode({ label: "Test" })
    const row = screen.getByTestId("submodel-input-row")
    const handle = screen.getByTestId("submodel-input-handle")

    expect(screen.getByTestId("submodel-body")).toContainElement(row)
    expect(row).toHaveTextContent("inputs")
    expect(handle).toHaveClass("react-flow__handle-left", "input-origin-handle")
    expect(handle).toHaveAttribute("data-handleid", SUBMODEL_INPUT_HANDLE)
    expect(container.querySelector(".react-flow__handle-right")).toBeNull()
  })

  it("keeps the one structural input socket on copies and read-only cards", () => {
    const { unmount } = renderNode({
      label: "copy",
      config: {
        definition_id: DEFINITION_ID,
        alias: "copy",
        instance_of: "owner",
      },
    })
    expect(screen.getByTestId("submodel-input-handle")).toBeTruthy()
    unmount()

    renderNode({ label: "Owner" }, { isConnectable: false })
    expect(screen.getByTestId("submodel-input-handle")).toBeTruthy()
  })

  it("draws an output whose identity is still being resolved without its handle, never throwing", () => {
    setDefinition({
      outputPorts: [
        { name: "premium", source: { nodeId: "premium", handleId: null } },
        { name: "audit", source: { nodeId: "audit", handleId: null } },
      ],
    })
    // The second output was just connected: the server has named only the first.
    renderNode({ label: "pricing", _sourceHandleInputNames: { out__premium: "pricing_premium" } })
    expect(screen.getByText("pricing_premium")).toBeTruthy()
    expect(screen.queryByText("audit")).toBeNull()
    expect(screen.getAllByTestId(/^submodel-output-frame-row-/)).toHaveLength(1)
  })

  it("draws an occurrence from the definitions of the graph it belongs to, as a comparison's old version", () => {
    // The live definition has gained an output the old version's occurrence never had.
    setDefinition({
      outputPorts: [
        { name: "premium", source: { nodeId: "premium", handleId: null } },
        { name: "audit", source: { nodeId: "audit", handleId: null } },
      ],
    })
    const old: SubmodelDefinition = {
      definitionId: DEFINITION_ID,
      file: "submodels/pricing.py",
      graph: { nodes: [graphNode("premium")], edges: [] },
      inputPorts: [],
      outputPorts: [{ name: "premium", source: { nodeId: "premium", handleId: null } }],
    }
    const props = makeProps({ label: "pricing", _sourceHandleInputNames: { out__premium: "pricing" } })
    render(
      <ReactFlowProvider>
        <SubmodelDefinitionsProvider value={{ [DEFINITION_ID]: old }}>
          <SubmodelNode {...(props as unknown as NodeProps<SubmodelFlowNode>)} />
        </SubmodelDefinitionsProvider>
      </ReactFlowProvider>,
    )
    expect(screen.getAllByTestId(/^submodel-output-frame-row-/)).toHaveLength(1)
    expect(screen.getByLabelText(/Submodel node: pricing, 1 child nodes/)).toBeTruthy()
  })

  it("renders definition-owned output port labels", () => {
    setDefinition({
      graph: { nodes: [graphNode("premium"), graphNode("discount")], edges: [] },
      outputPorts: [
        {
          name: "premium",
          source: { nodeId: "premium", handleId: null },
        },
        {
          name: "discount",
          source: { nodeId: "discount", handleId: null },
        },
      ],
    })
    renderNode({ label: "Test" })
    expect(screen.getByTestId("submodel-body")).toBeTruthy()
    expect(screen.getByText("premium")).toBeTruthy()
    expect(screen.getByText("discount")).toBeTruthy()
  })
  it("co-locates canonical input anchors under one visible socket", () => {
    setDefinition({
      graph: { nodes: [graphNode("base_rate"), graphNode("claims")], edges: [] },
      inputPorts: [
        {
          name: "base_rate",
          targets: [{ nodeId: "base_rate", handleId: null }],
        },
        {
          name: "claims",
          targets: [{ nodeId: "claims", handleId: null }],
        },
      ],
    })
    const { container } = renderNode({ label: "Test" })
    const handle1 = container.querySelector('[data-handleid="in__base_rate"]')
    const handle2 = container.querySelector('[data-handleid="in__claims"]')
    const genericHandle = screen.getByTestId("submodel-input-handle")
    expect(handle1).toBeTruthy()
    expect(handle2).toBeTruthy()
    expect(handle1).toHaveClass("submodel-input-edge-anchor")
    expect(handle2).toHaveClass("submodel-input-edge-anchor")
    expect(handle1).not.toHaveClass("input-origin-handle")
    expect(handle2).not.toHaveClass("input-origin-handle")
    expect(handle1).toHaveStyle({ pointerEvents: "none", top: "50%" })
    expect(handle2).toHaveStyle({ pointerEvents: "none", top: "50%" })
    expect(handle1?.parentElement).toBe(genericHandle.parentElement)
    expect(handle2?.parentElement).toBe(genericHandle.parentElement)
    expect(container.querySelectorAll(".input-origin-handle")).toHaveLength(1)
    // React Flow breaks equal-distance overlap ties by measured DOM order.
    // The interactive generic socket must win over its canonical edge anchors.
    expect(container.querySelectorAll(".react-flow__handle.target")[0]).toBe(genericHandle)
    expect(screen.queryByText("base_rate")).toBeNull()
    expect(screen.queryByText("claims")).toBeNull()
    expect(container.querySelector(
      '[data-handleid="' + DEFAULT_TARGET_HANDLE + '"]',
    )).toBeNull()
  })
  it("renders per-port output handles from the definition contract", () => {
    setDefinition({
      graph: { nodes: [graphNode("result_a"), graphNode("result_b")], edges: [] },
      outputPorts: [
        {
          name: "result_a",
          source: { nodeId: "result_a", handleId: null },
        },
        {
          name: "result_b",
          source: { nodeId: "result_b", handleId: null },
        },
      ],
    })
    const { container } = renderNode({ label: "Test" })
    expect(container.querySelector('[data-handleid="out__result_a"]')).toBeTruthy()
    expect(container.querySelector('[data-handleid="out__result_b"]')).toBeTruthy()
  })
  it("renders definition-owned public ports without exposing internal node ids", () => {
    const previousSubmodels = useGraphStore.getState().submodels
    useGraphStore.setState({
      submodels: {
        definition_scoring: {
          definitionId: "definition_scoring",
          file: "modules/scoring.py",
          graph: {
            nodes: [
              {
                id: "internal_input_17",
                position: { x: 0, y: 0 },
                data: { label: "Input", nodeType: "polars", config: {} },
              },
              {
                id: "internal_output_42",
                position: { x: 100, y: 0 },
                data: { label: "Output", nodeType: "polars", config: {} },
              },
            ],
            edges: [],
          },
          inputPorts: [{
            name: "policy",
            targets: [{ nodeId: "internal_input_17", handleId: null }],
          }],
          outputPorts: [{
            name: "premium",
            source: { nodeId: "internal_output_42", handleId: null },
          }],
        },
      },
    })

    try {
      const { container } = renderNode({
        label: "scoring",
        config: {
          definition_id: "definition_scoring",
          alias: "scoring",
        },
      })

      expect(container.querySelector('[data-handleid="in__policy"]')).toBeTruthy()
      expect(container.querySelector('[data-handleid="out__premium"]')).toBeTruthy()
      expect(container.querySelector(
        `[data-handleid="${DEFAULT_TARGET_HANDLE}"]`,
      )).toBeNull()
      expect(container.querySelector(
        `[data-handleid="${SUBMODEL_INPUT_HANDLE}"]`,
      )).toBeTruthy()
      expect(screen.queryByText("policy")).toBeNull()
      expect(screen.getByText("premium")).toBeTruthy()
      expect(screen.getByRole("button")).toHaveAccessibleName(/2 child nodes/)
      expect(container.querySelector('[data-handleid*="internal_input_17"]')).toBeNull()
      expect(container.querySelector('[data-handleid*="internal_output_42"]')).toBeNull()
    } finally {
      useGraphStore.setState({ submodels: previousSubmodels })
    }
  })

  it("shows an invalid-definition state instead of silently rendering no ports", () => {
    const previousSubmodels = useGraphStore.getState().submodels
    useGraphStore.setState({ submodels: {} })

    try {
      const { container } = renderNode({
        label: "scoring",
        config: {
          definition_id: "definition_missing",
          alias: "scoring",
        },
      })

      expect(screen.getByRole("alert")).toHaveTextContent("Definition unavailable or invalid")
      expect(container.querySelector(
        `[data-handleid="${DEFAULT_TARGET_HANDLE}"]`,
      )).toBeNull()
      expect(container.querySelector(
        `[data-handleid="${SUBMODEL_INPUT_HANDLE}"]`,
      )).toBeNull()
    } finally {
      useGraphStore.setState({ submodels: previousSubmodels })
    }
  })


  it("treats a partial canonical identity as invalid instead of legacy", () => {
    const { container } = renderNode({
      label: "scoring",
      config: { alias: "scoring" },
    })

    expect(screen.getByRole("alert")).toHaveTextContent("Definition unavailable or invalid")
    expect(container.querySelector(
      `[data-handleid="${DEFAULT_TARGET_HANDLE}"]`,
    )).toBeNull()
  })

  it("sets opacity to 0.25 when _traceDimmed is true", () => {
    const { container } = renderNode({
      label: "Dimmed",
      _traceDimmed: true,
    })
    const wrapper = container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper.style.opacity).toBe("0.25")
  })

  it("sets full opacity when _traceDimmed is false", () => {
    const { container } = renderNode({
      label: "Bright",
      _traceDimmed: false,
    })
    const wrapper = container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper.style.opacity).toBe("1")
  })

  it("uses dashed border when not selected and not traceActive", () => {
    const { container } = renderNode(
      { label: "Default" },
      { selected: false },
    )
    const wrapper = container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper.style.border).toContain("dashed")
  })

  it("uses solid border when selected", () => {
    const { container } = renderNode(
      { label: "Selected" },
      { selected: true },
    )
    const wrapper = container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper.style.border).toContain("solid")
    expect(wrapper.style.border).not.toContain("dashed")
  })

  it("uses solid border when _traceActive is true", () => {
    const { container } = renderNode({
      label: "Active",
      _traceActive: true,
    })
    const wrapper = container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper.style.border).toContain("solid")
    expect(wrapper.style.border).not.toContain("dashed")
  })

  it("renders explicit output labels with row-owned stable handles", () => {
    setDefinition({
      graph: { nodes: [graphNode("internal_a"), graphNode("internal_b")], edges: [] },
      outputPorts: [
        {
          name: "add_drivers",
          source: { nodeId: "internal_a", handleId: null },
        },
        {
          name: "claims",
          source: { nodeId: "internal_b", handleId: null },
        },
      ],
    })
    renderNode({ label: "Multi Output" })

    const firstRow = screen.getByTestId(
      "submodel-output-frame-row-out__add_drivers",
    )
    const secondRow = screen.getByTestId(
      "submodel-output-frame-row-out__claims",
    )
    const inputHandle = screen.getByTestId("submodel-input-handle")
    expect(firstRow).toHaveTextContent("add_drivers")
    expect(firstRow).toHaveTextContent("inputs")
    expect(firstRow).toContainElement(inputHandle)
    expect(secondRow).toHaveTextContent("claims")
    expect(secondRow).not.toHaveTextContent("inputs")
    expect(screen.queryByTestId("submodel-input-row")).toBeNull()

    const firstLabel = screen.getByTestId(
      "submodel-output-body-label-out__add_drivers",
    )
    expect(firstLabel).toHaveClass(
      "font-semibold",
      "text-[13px]",
      "leading-tight",
    )

    expect(firstRow.querySelector(
      '[data-handleid="out__add_drivers"]',
    )).toHaveStyle({ top: "50%" })
    expect(secondRow.querySelector(
      '[data-handleid="out__claims"]',
    )).toHaveStyle({ top: "50%" })
  })
  it("uses the standard full-width coloured header bar", () => {
    renderNode({ label: "Header" })
    const header = screen.getByTestId("submodel-header")
    expect(header).toHaveClass("flex", "items-center")
    expect(header.style.background).not.toBe("")
  })

  it("puts an opaque base under the translucent header so edges stay hidden", () => {
    const { container } = renderNode({ label: "Opaque" })
    const wrapper = container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper.style.background).toBe("var(--bg-canvas)")
  })

  it("renders no source handle when no output frames are defined", () => {
    const { container } = renderNode({ label: "No Ports" })
    expect(container.querySelector(".react-flow__handle-right")).toBeNull()
  })

  it("switches from dashed to solid border when _traceActive toggles", () => {
    const { container, rerender } = render(
      <ReactFlowProvider>
        <SubmodelNode {...(makeProps({ label: "Toggle" }) as unknown as NodeProps<SubmodelFlowNode>)} />
      </ReactFlowProvider>,
    )
    const wrapper = () => container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper().style.border).toContain("dashed")

    rerender(
      <ReactFlowProvider>
        <SubmodelNode
          {...(makeProps({ label: "Toggle", _traceActive: true }) as unknown as NodeProps<SubmodelFlowNode>)}
        />
      </ReactFlowProvider>,
    )
    expect(wrapper().style.border).toContain("solid")
    expect(wrapper().style.border).not.toContain("dashed")
  })

  it("truncates very long header titles without losing their full text", () => {
    const longName = "Pricing submodel with a deliberately very long display name"
    renderNode({ label: longName })
    const title = screen.getByTestId("submodel-title")
    expect(title).toHaveTextContent(longName)
    expect(title).toHaveClass("min-w-0", "truncate")
    expect(title).toHaveAttribute("title", longName)
  })

  it("dims node when _hoverDimmed is true", () => {
    const { container } = renderNode({
      label: "Hover Dimmed",
      _hoverDimmed: true,
    })
    const wrapper = container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper.style.opacity).toBe("0.25")
  })

  it("disables trace motion transitions when requested by the tracing hook", () => {
    const { container } = renderNode({
      label: "Motion Lite",
      _traceMotionDisabled: true,
    })
    const wrapper = container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper.style.transition).toBe("none")
  })

  it("has full opacity when neither dimmed flag is set", () => {
    const { container } = renderNode({ label: "Full" })
    const wrapper = container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper.style.opacity).toBe("1")
  })

  it("draws the comparison diff ring and moved outline on a submodel occurrence", () => {
    const { container } = renderNode({
      label: "Diffed Submodel",
      _diffStatus: "changed",
    })
    const wrapper = container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper.style.boxShadow).toContain("var(--diff-changed)")
    cleanup()

    const { container: movedContainer } = renderNode({
      label: "Moved Submodel",
      _diffStatus: "moved",
    })
    const movedWrapper = movedContainer.querySelector(".rounded-xl") as HTMLElement
    expect(movedWrapper.style.outline).toContain("dashed")
  })

  it("draws the focus ring from _traceFocused and _changeFocused on a submodel occurrence", () => {
    const { container } = renderNode({
      label: "Trace Focused",
      _traceFocused: true,
    })
    const wrapper = container.querySelector(".rounded-xl") as HTMLElement
    expect(wrapper.style.boxShadow).toContain("0 0 0 3px var(--accent)")
    cleanup()

    const { container: changeContainer } = renderNode({
      label: "Change Focused",
      _changeFocused: true,
    })
    const changeWrapper = changeContainer.querySelector(".rounded-xl") as HTMLElement
    expect(changeWrapper.style.boxShadow).toContain("0 0 0 3px var(--accent)")
  })

  it("renders the trace value pill when _traceActive and _traceValue are set", () => {
    renderNode({
      label: "Traced Submodel",
      _traceActive: true,
      _traceValue: 184.75,
    })
    expect(screen.getByText("184.75")).toBeInTheDocument()
  })
})
