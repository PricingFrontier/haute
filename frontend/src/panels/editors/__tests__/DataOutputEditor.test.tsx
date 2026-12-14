import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import type { IoCapabilityGroup } from "../../../api/types"

vi.mock("../../../api/client", () => ({
  ApiError: class ApiError extends Error {
    status: number
    detail?: string
    constructor(message: string, status: number, detail?: string) {
      super(message)
      this.status = status
      this.detail = detail
    }
  },
  fetchIoCapabilities: vi.fn(),
  getWarehouses: vi.fn(() => Promise.resolve({ warehouses: [] })),
  getCatalogs: vi.fn(() => Promise.resolve({ catalogs: [] })),
  getSchemas: vi.fn(() => Promise.resolve({ schemas: [] })),
  getTables: vi.fn(() => Promise.resolve({ tables: [] })),
  listFiles: vi.fn(() => Promise.resolve({ items: [] })),
  resolveOutputDestination: vi.fn(),
  writeOutput: vi.fn(),
}))

import {
  fetchIoCapabilities,
  resolveOutputDestination,
  writeOutput,
} from "../../../api/client"
import { GraphProvider } from "../../GraphContext"
import DataOutputEditor from "../DataOutputEditor"
import { resetIoCapabilitiesRequestForTests } from "../_ioFormats"
import useOutputWriteStore, {
  resetOutputWriteStoreForTests,
} from "../../../stores/useOutputWriteStore"
import type { Node } from "@xyflow/react"
import type { SimpleNode } from "../_shared"
import { makeIdentifiedNode, makeWriteOutput } from "../../../test-utils/factories"
import { documentRequestScope } from "../../../utils/requestGateway"
import useGraphStore from "../../../stores/useGraphStore"
import { toSimpleNode } from "../../../hooks/usePanelGraphContext"
import type { SubmodelDefinition } from "../../../types/node"
import ReadOnlyNodeConfig from "../../../components/ReadOnlyNodeConfig"
import {
  COPY,
  OWNER,
  loadTwoOccurrences,
  openOccurrence,
} from "../../../testSupport/twoOccurrencesFixture"

const groups: IoCapabilityGroup[] = [
  {
    name: "file",
    label: "File",
    input_available: true,
    output_available: true,
    cache_modes: ["snapshot"],
    input_fields: [],
    output_fields: [
      { name: "path", label: "Filename or path", kind: "path", required: true },
    ],
    formats: [
      {
        name: "csv",
        label: "CSV",
        group: "file",
        extensions: [".csv"],
        unstable: false,
        input: null,
        output: {
          modes: ["sink", "write"],
          arguments: { sink: ["separator"], write: ["separator"] },
          engines_missing: [],
          native_sink: true,
          eager_writer: true,
          publication: "atomic_file",
        },
      },
      {
        name: "excel",
        label: "Excel",
        group: "file",
        extensions: [".xlsx"],
        unstable: false,
        input: null,
        output: {
          modes: ["write"],
          arguments: { write: [] },
          engines_missing: ["xlsxwriter"],
          native_sink: false,
          eager_writer: true,
          publication: "atomic_file",
        },
      },
    ],
  },
  {
    name: "database",
    label: "Database",
    input_available: true,
    output_available: true,
    cache_modes: ["snapshot"],
    input_fields: [],
    output_fields: [
      {
        name: "connection",
        label: "Connection environment reference",
        kind: "connection",
        required: false,
      },
      {
        name: "uri",
        label: "Credential-free URI",
        kind: "text",
        required: false,
      },
      { name: "table", label: "Table", kind: "text", required: true },
    ],
    formats: [
      {
        name: "database",
        label: "Database (URI)",
        group: "database",
        extensions: [],
        unstable: false,
        input: null,
        output: {
          modes: ["write"],
          arguments: { write: ["if_table_exists"] },
          engines_missing: [],
          native_sink: false,
          eager_writer: true,
          publication: "transactional",
        },
      },
    ],
  },
  {
    name: "lakehouse",
    label: "Lakehouse",
    input_available: true,
    output_available: true,
    cache_modes: ["snapshot"],
    input_fields: [],
    output_fields: [
      {
        name: "path",
        label: "Table locator",
        kind: "path",
        required: true,
      },
    ],
    formats: [
      {
        name: "delta",
        label: "Delta Lake",
        group: "lakehouse",
        extensions: [],
        unstable: false,
        input: null,
        output: {
          modes: ["sink", "write"],
          arguments: { sink: [], write: [] },
          engines_missing: [],
          native_sink: true,
          eager_writer: true,
          publication: "transactional",
        },
      },
    ],
  },
  {
    name: "databricks",
    label: "Databricks",
    input_available: true,
    output_available: true,
    cache_modes: ["snapshot"],
    input_fields: [],
    output_fields: [
      { name: "http_path", label: "SQL warehouse HTTP path", kind: "text", required: true },
      { name: "table", label: "Table", kind: "table", required: true },
      { name: "write_mode", label: "Write mode", kind: "text", required: false },
    ],
    formats: [],
  },
  {
    name: "inline",
    label: "Inline",
    input_available: true,
    output_available: false,
    cache_modes: ["snapshot"],
    input_fields: [],
    output_fields: [],
    formats: [],
  },
]

function storeNode(node: SimpleNode): Node {
  return { id: node.id, type: node.data.nodeType, position: { x: 0, y: 0 }, data: node.data }
}

/** The pipeline holding the editor's node: `nodes`, and the Data Output with `config` unless one is among them. */
function documentNodes(config: Record<string, unknown>, nodes: SimpleNode[]): SimpleNode[] {
  if (nodes.some((node) => node.id === "output-node")) return nodes
  return [...nodes, { id: "output-node", data: { label: "output", description: "", nodeType: "dataOutput", config } }]
}

/**
 * Render the editor over a pipeline the graph store holds, as App does: the store
 * holds the document a request sends, with the node's committed config, and the
 * panel's provider the same nodes.
 */
function renderEditor(
  config: Record<string, unknown>,
  onUpdate = vi.fn(),
  onReplaceConfig = vi.fn(),
  allNodes: SimpleNode[] = [],
) {
  const element = (nextConfig = config, nextNodes = allNodes) => (
    <GraphProvider requestScope={documentRequestScope} allNodes={nextNodes} edges={[]}>
      <DataOutputEditor
        config={nextConfig}
        onUpdate={onUpdate}
        onReplaceConfig={onReplaceConfig}
        accentColor="#123456"
        nodeId="output-node"
      />
    </GraphProvider>
  )
  useGraphStore.getState().loadGraphSnapshot({
    nodes: documentNodes(config, allNodes).map(storeNode),
    edges: [],
    preamble: "",
    submodels: {},
  })
  const view = render(element())
  /** An edit reaching the document, then the panel re-rendering over it. */
  const update = (nextConfig: Record<string, unknown>, nextNodes: SimpleNode[]) => {
    act(() => useGraphStore.getState().setNodes(() => documentNodes(nextConfig, nextNodes).map(storeNode)))
    view.rerender(element(nextConfig, nextNodes))
  }
  return {
    ...view,
    renderElement: element,
    update,
    onUpdate,
    onReplaceConfig,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  useGraphStore.getState().resetForTests()
  resetOutputWriteStoreForTests()
  resetIoCapabilitiesRequestForTests()
  vi.mocked(fetchIoCapabilities).mockReset().mockResolvedValue({
    schema_version: 1,
    groups,
  })
  vi.mocked(resolveOutputDestination).mockReset().mockResolvedValue({
    path: "outputs/out.csv",
    format: "csv",
    suffix_mismatch: false,
  })
  vi.mocked(writeOutput).mockReset().mockResolvedValue(makeWriteOutput({
    status: "ok",
    message: "Wrote output.",
    row_count: 2,
    path: "out.csv",
    format: "csv",
  }))
})

afterEach(() => {
  cleanup()
})

// The rejected write crosses a mocked request and several effects before the
// alert renders, which a whole parallel suite run makes slower without making
// it wrong.
const FAILED_WRITE_TIMEOUT_MS = 10_000

describe("DataOutputEditor", () => {
  it("shows only output-capable groups and atomically replaces provider config", async () => {
    const { onReplaceConfig } = renderEditor({
      code: "must disappear",
      path: "old.csv",
      output_type: "file",
      format: "csv",
      mode: "sink",
      arguments: {},
    })

    const provider = await screen.findByRole("radiogroup", { name: "Provider" })
    expect(
      within(provider).getAllByRole("radio").map((option) => option.textContent),
    ).toEqual([
      "File",
      "Database",
      "Lakehouse",
      "Databricks",
    ])

    expect(within(provider).getByRole("radio", { name: "File" })).toBeChecked()
    fireEvent.click(within(provider).getByRole("radio", { name: "Database" }))
    expect(onReplaceConfig).toHaveBeenCalledWith({
      output_type: "database",
      format: "database",
      mode: "write",
      arguments: {},
      table: "",
    })
  })

  it("leaves unknown providers unselected and shows the configuration error", async () => {
    renderEditor({ output_type: "unknown" })

    const provider = await screen.findByRole("radiogroup", { name: "Provider" })
    for (const option of within(provider).getAllByRole("radio")) {
      expect(option).not.toBeChecked()
    }
    expect(screen.getByText(/Unknown Data Output provider/)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Write" })).toBeDisabled()
  })

  it("preserves the destination while resetting format-specific arguments", async () => {
    const { onReplaceConfig } = renderEditor({
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "out.csv",
      arguments: { separator: "|" },
    })

    fireEvent.change(await screen.findByLabelText("Format"), {
      target: { value: "excel" },
    })
    expect(onReplaceConfig).toHaveBeenCalledWith({
      output_type: "file",
      format: "excel",
      mode: "write",
      arguments: {},
      path: "out.csv",
    })
  })

  it("explains filename resolution while accepting a new output filename", async () => {
    const { onUpdate } = renderEditor({
      output_type: "file",
      format: "csv",
      path: "",
      arguments: {},
    })

    const destination = await screen.findByRole("textbox", { name: "Filename or path *" })
    expect(destination).toHaveAccessibleDescription(
      "Filenames save in the project's files/outputs/ folder. Paths are relative to the project root. The selected format's extension is added if omitted.",
    )
    fireEvent.change(destination, { target: { value: "report.csv" } })
    fireEvent.blur(destination)
    expect(onUpdate).toHaveBeenCalledWith("path", "report.csv")
  })

  it("gates explicit writes and sends the current graph context", async () => {
    const config = { output_type: "file", format: "csv", path: "out.csv", arguments: {} }
    const upstream: SimpleNode = {
      id: "upstream",
      data: { label: "upstream", description: "", nodeType: "dataInput", config: { path: "claims.parquet" } },
    }
    renderEditor(config, vi.fn(), vi.fn(), [upstream])

    const write = await screen.findByRole("button", { name: "Write" })
    expect(write).toBeEnabled()
    fireEvent.click(write)

    await waitFor(() =>
      expect(writeOutput).toHaveBeenCalledWith(
        expect.objectContaining({
          target: { occurrence: null, node_id: "output-node" },
          overwrite: false,
          // The document the store holds, with the node's committed config.
          graph: expect.objectContaining({
            nodes: [
              expect.objectContaining({ id: "upstream", data: expect.objectContaining({ config: { path: "claims.parquet" } }) }),
              expect.objectContaining({ id: "output-node", data: expect.objectContaining({ config }) }),
            ],
            edges: [],
          }),
        }),
      ),
    )
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Wrote output. | 2 rows | out.csv",
    )
  })

  it("inside an open submodel sends the whole pipeline as it stands once the edit reached it", async () => {
    // The pipeline: a source feeding the occurrence "sinks", whose definition holds this Data Output.
    const config = { output_type: "file", format: "csv", path: "first.csv", arguments: {} }
    const definition: SubmodelDefinition = {
      definitionId: "sinks",
      file: "modules/sinks.py",
      graph: {
        nodes: [makeIdentifiedNode("output-node", "dataOutput", { data: { label: "output", nodeType: "dataOutput", config } })],
        edges: [],
      },
      inputPorts: [{ name: "scored", targets: [{ nodeId: "output-node", handleId: null }] }],
      outputPorts: [],
    }
    useGraphStore.getState().loadGraphSnapshot({
      nodes: [
        makeIdentifiedNode("source", "dataInput"),
        makeIdentifiedNode("sinks", "submodel", {
          data: { label: "sinks", nodeType: "submodel", config: { definition_id: "sinks", alias: "sinks" } },
        }),
      ],
      edges: [{ id: "feed", source: "source", target: "sinks", targetHandle: "in__scored" }],
      preamble: "",
      submodels: { sinks: definition },
    })
    act(() => useGraphStore.getState().enterSubmodelView({ instanceId: "sinks", definitionId: "sinks" }))
    // The canvas App hands the panel: the open submodel's view.
    const element = (next: Record<string, unknown>) => (
      <GraphProvider requestScope={documentRequestScope} allNodes={useGraphStore.getState().nodes.map(toSimpleNode)} edges={[]}>
        <DataOutputEditor config={next} onUpdate={vi.fn()} onReplaceConfig={vi.fn()} accentColor="#123456" nodeId="output-node" />
      </GraphProvider>
    )
    const { rerender } = render(element(config))
    await waitFor(() => expect(resolveOutputDestination).toHaveBeenCalledTimes(1))

    // The edit reaches the definition, then the panel re-renders over it.
    const edited = { ...config, path: "second.csv" }
    act(() => useGraphStore.getState().setNodes((nodes) => nodes.map((node) => (
      node.id === "output-node" ? { ...node, data: { ...node.data, config: edited } } : node
    ))))
    rerender(element(edited))

    const sent = expect.objectContaining({
      target: { occurrence: "sinks", node_id: "output-node" },
      graph: expect.objectContaining({
        // The pipeline's own nodes and edges, not the view's, with the edited definition.
        nodes: [expect.objectContaining({ id: "source" }), expect.objectContaining({ id: "sinks" })],
        edges: [expect.objectContaining({ id: "feed", target: "sinks" })],
        submodels: {
          sinks: expect.objectContaining({
            graph: expect.objectContaining({
              nodes: [expect.objectContaining({ id: "output-node", data: expect.objectContaining({ config: edited }) })],
            }),
          }),
        },
      }),
    })
    await waitFor(() => expect(resolveOutputDestination).toHaveBeenCalledTimes(2))
    expect(resolveOutputDestination).toHaveBeenLastCalledWith(sent)
    fireEvent.click(await screen.findByRole("button", { name: "Write" }))
    await waitFor(() => expect(writeOutput).toHaveBeenCalledWith(sent))
  })

  it("shows the resolved destination and warns on an incompatible suffix", async () => {
    vi.mocked(resolveOutputDestination).mockResolvedValueOnce({
      path: "server-authoritative/report.json",
      format: "csv",
      suffix_mismatch: true,
    })
    renderEditor({
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "out.json",
      arguments: {},
    })

    expect(
      await screen.findByText("Destination: server-authoritative/report.json"),
    ).toBeInTheDocument()
    expect(screen.getByRole("alert")).toHaveTextContent("extension does not match")
  })

  it("shows a failed write as an actionable alert and allows retry", async () => {
    vi.mocked(writeOutput).mockRejectedValueOnce(new Error("Output storage is unavailable"))
    renderEditor({
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "out.csv",
      arguments: {},
    })

    fireEvent.click(await screen.findByRole("button", { name: "Write" }))

    expect(await screen.findByRole("alert", {}, { timeout: FAILED_WRITE_TIMEOUT_MS })).toHaveTextContent(
      "Output storage is unavailable",
    )
    expect(screen.getByRole("button", { name: "Write" })).toBeEnabled()
  })

  it("matches backend extension rules for a bare dotfile destination", async () => {
    vi.mocked(resolveOutputDestination).mockResolvedValueOnce({
      path: "outputs/.report.csv",
      format: "csv",
      suffix_mismatch: false,
    })
    renderEditor({
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: ".report",
      arguments: {},
    })

    expect(
      await screen.findByText("Destination: outputs/.report.csv"),
    ).toBeInTheDocument()
    expect(screen.queryByText(/extension does not match/i)).not.toBeInTheDocument()
  })

  it("keeps a pending write disabled through remount and retries a 409 with overwrite", async () => {
    let resolveWrite: (value: ReturnType<typeof makeWriteOutput>) => void
    vi.mocked(writeOutput).mockReturnValueOnce(new Promise((resolve) => {
      resolveWrite = resolve
    }) as ReturnType<typeof writeOutput>)
    const view = renderEditor({
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "out",
      arguments: {},
    })

    const write = await screen.findByRole("button", { name: "Write" })
    fireEvent.click(write)
    view.unmount()
    const remounted = renderEditor({
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "out",
      arguments: {},
    })
    expect(await screen.findByRole("button", { name: "Writing..." })).toBeDisabled()

    resolveWrite!(makeWriteOutput({ status: "ok", message: "Wrote output.", row_count: 3 }))
    await screen.findByText("Wrote output. | 3 rows")

    remounted.unmount()
    renderEditor({
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "changed-output",
      arguments: {},
    })
    expect(screen.queryByText("Wrote output.")).not.toBeInTheDocument()

    const { ApiError } = await import("../../../api/client")
    vi.mocked(writeOutput).mockRejectedValueOnce(new ApiError("HTTP 409", 409, "out.csv exists"))
    const changedWrite = screen.getByRole("button", { name: "Write" })
    await waitFor(() => expect(changedWrite).toBeEnabled())
    fireEvent.click(changedWrite)
    expect(await screen.findByRole("button", { name: "Replace existing file" })).toBeInTheDocument()
    vi.mocked(writeOutput).mockResolvedValueOnce(makeWriteOutput({ status: "ok", message: "Replaced." }))
    fireEvent.click(screen.getByRole("button", { name: "Replace existing file" }))
    await waitFor(() => expect(writeOutput).toHaveBeenLastCalledWith(expect.objectContaining({ overwrite: true })))
  })

  it("invalidates overwrite confirmation when any upstream graph input changes", async () => {
    const config = {
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "out.csv",
      arguments: {},
    }
    const nodes = (upstreamValue: number): SimpleNode[] => [
      {
        id: "upstream",
        data: {
          label: "upstream",
          description: "",
          nodeType: "constant",
          config: { values: [{ name: "value", value: upstreamValue }] },
        },
      },
      {
        id: "output-node",
        data: {
          label: "output",
          description: "",
          nodeType: "dataOutput",
          config,
        },
      },
    ]
    const { update } = renderEditor(
      config,
      vi.fn(),
      vi.fn(),
      nodes(1),
    )
    const { ApiError } = await import("../../../api/client")
    vi.mocked(writeOutput).mockRejectedValueOnce(
      new ApiError("HTTP 409", 409, "out.csv exists"),
    )

    fireEvent.click(await screen.findByRole("button", { name: "Write" }))
    expect(
      await screen.findByRole("button", { name: "Replace existing file" }),
    ).toBeInTheDocument()

    update(config, nodes(2))

    expect(
      screen.queryByRole("button", { name: "Replace existing file" }),
    ).not.toBeInTheDocument()
    expect(writeOutput).toHaveBeenCalledTimes(1)
  })

  it("preserves overwrite confirmation across preview-only node metadata changes", async () => {
    const config = {
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "out.csv",
      arguments: {},
    }
    const nodes = (previewVersion: number): SimpleNode[] => [
      {
        id: "upstream",
        data: {
          label: "upstream",
          description: "",
          nodeType: "constant",
          config: { values: [{ name: "value", value: 1 }] },
          _columns: [{ name: `preview_${previewVersion}`, dtype: "Int64" }],
          _availableColumns: [{ name: `available_${previewVersion}`, dtype: "Int64" }],
          _schemaWarnings: [{ column: "value", status: `warning_${previewVersion}` }],
          _columnsSource: `source_${previewVersion}`,
          _status: previewVersion === 1 ? "ok" : "running",
          _traceActive: previewVersion === 2,
          _traceDimmed: previewVersion === 2,
          _hoverDimmed: previewVersion === 2,
          _traceValue: { previewVersion },
          _traceMotionDisabled: previewVersion === 2,
          _diffStatus: previewVersion === 1 ? "added" : "changed",
        },
      },
      {
        id: "output-node",
        data: {
          label: "output",
          description: "",
          nodeType: "dataOutput",
          config,
        },
      },
    ]
    const { update } = renderEditor(
      config,
      vi.fn(),
      vi.fn(),
      nodes(1),
    )
    const { ApiError } = await import("../../../api/client")
    vi.mocked(writeOutput).mockRejectedValueOnce(
      new ApiError("HTTP 409", 409, "out.csv exists"),
    )

    fireEvent.click(await screen.findByRole("button", { name: "Write" }))
    expect(
      await screen.findByRole("button", { name: "Replace existing file" }),
    ).toBeInTheDocument()

    update(config, nodes(2))
    // The document did change: only its preview-only metadata.
    expect(useGraphStore.getState().nodes.find((node) => node.id === "upstream")?.data).toMatchObject({
      _status: "running",
      _columns: [{ name: "preview_2", dtype: "Int64" }],
    })

    expect(
      screen.getByRole("button", { name: "Replace existing file" }),
    ).toBeInTheDocument()
    expect(writeOutput).toHaveBeenCalledTimes(1)
  })

  it("preserves overwrite confirmation across a node moved on the canvas", async () => {
    const config = { output_type: "file", format: "csv", mode: "sink", path: "out.csv", arguments: {} }
    const nodes: SimpleNode[] = [
      { id: "upstream", data: { label: "upstream", description: "", nodeType: "constant", config: { values: [{ name: "value", value: 1 }] } } },
      { id: "output-node", data: { label: "output", description: "", nodeType: "dataOutput", config } },
    ]
    const { rerender, renderElement } = renderEditor(config, vi.fn(), vi.fn(), nodes)
    const { ApiError } = await import("../../../api/client")
    vi.mocked(writeOutput).mockRejectedValueOnce(new ApiError("HTTP 409", 409, "out.csv exists"))

    fireEvent.click(await screen.findByRole("button", { name: "Write" }))
    expect(await screen.findByRole("button", { name: "Replace existing file" })).toBeInTheDocument()

    act(() => useGraphStore.getState().setNodes((current) => current.map((node) => (
      node.id === "upstream" ? { ...node, position: { x: 480, y: 120 } } : node))))
    rerender(renderElement(config, [...nodes]))

    expect(screen.getByRole("button", { name: "Replace existing file" })).toBeInTheDocument()
  })

  it("keeps an older-identity pending write visible while config changes", async () => {
    useOutputWriteStore.getState().begin("output-node", "older-request")

    renderEditor({
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "new-output.csv",
      arguments: {},
    })

    expect(
      await screen.findByRole("button", { name: "Writing..." }),
    ).toBeDisabled()
    expect(screen.getByRole("status")).toHaveTextContent("Writing output")
  })

  it("does not carry an overwrite grant across editor deletion and recreation", async () => {
    const config = {
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "out.csv",
      arguments: {},
    }
    const { ApiError } = await import("../../../api/client")
    vi.mocked(writeOutput).mockRejectedValueOnce(
      new ApiError("HTTP 409", 409, "out.csv exists"),
    )
    const view = renderEditor(config)

    fireEvent.click(await screen.findByRole("button", { name: "Write" }))
    expect(
      await screen.findByRole("button", { name: "Replace existing file" }),
    ).toBeInTheDocument()

    view.unmount()
    renderEditor(config)

    expect(
      screen.queryByRole("button", { name: "Replace existing file" }),
    ).not.toBeInTheDocument()
  })

  it("requires exactly one database locator and clears the other atomically", async () => {
    const { onUpdate } = renderEditor({
      output_type: "database",
      format: "database",
      mode: "write",
      connection: "WAREHOUSE_URI",
      table: "analytics.quotes",
      arguments: {},
    })

    expect(await screen.findByRole("button", { name: "Write" })).toBeEnabled()
    // How an output is put in place is the docs' to say: the panel prints no line about it.
    expect(screen.queryByText(/publication/i)).toBeNull()

    const uri = screen.getByLabelText("Credential-free URI")
    fireEvent.change(uri, { target: { value: "sqlite:///quotes.db" } })
    fireEvent.blur(uri)
    expect(onUpdate).toHaveBeenCalledWith({
      uri: "sqlite:///quotes.db",
      connection: "",
    })
  })

  it("surfaces missing output engines and disables writes", async () => {
    renderEditor({
      output_type: "file",
      format: "excel",
      mode: "write",
      path: "out.xlsx",
      arguments: {},
    })

    expect(
      await screen.findByText(/Missing engine package.*xlsxwriter/i),
    ).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Write" })).toBeDisabled()
    expect(screen.queryByText(/eager writer|atomic_file/i)).toBeNull()
  })

  it("has no Polars editor and blocks configs with inactive keys", async () => {
    renderEditor({
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "out.csv",
      arguments: {},
      code: "df",
    })

    expect(await screen.findByText("Configuration errors")).toBeInTheDocument()
    expect(screen.getByText(/Unexpected configuration keys: code/)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Write" })).toBeDisabled()
    expect(screen.queryByLabelText("Polars code")).not.toBeInTheDocument()
  })
})

describe("DataOutputEditor - Databricks", () => {
  const databricksConfig = {
    output_type: "databricks",
    http_path: "/sql/1.0/warehouses/abc",
    table: "workspace.pricing-dev.scored",
    arguments: {},
  }

  it("starts a Databricks branch with only its own fields", async () => {
    const { onReplaceConfig } = renderEditor({
      output_type: "file",
      format: "csv",
      mode: "sink",
      path: "out.csv",
      arguments: {},
      selected_columns: ["premium"],
    })

    const provider = await screen.findByRole("radiogroup", { name: "Provider" })
    fireEvent.click(within(provider).getByRole("radio", { name: "Databricks" }))
    expect(onReplaceConfig).toHaveBeenCalledWith({
      selected_columns: ["premium"],
      output_type: "databricks",
      arguments: {},
      http_path: "",
      table: "",
    })
  })

  it("shows the warehouse, table and write mode instead of a format", async () => {
    renderEditor(databricksConfig)

    expect(await screen.findByText("SQL Warehouse")).toBeInTheDocument()
    expect(screen.getByLabelText("Catalog")).toHaveValue("workspace")
    expect(screen.getByLabelText("Schema")).toHaveValue("pricing-dev")
    expect(screen.getByLabelText("Table name")).toHaveValue("scored")
    expect(screen.queryByLabelText("Format")).not.toBeInTheDocument()
    const modes = screen.getByRole("radiogroup", { name: "Write mode" })
    expect(within(modes).getByRole("radio", { name: "Replace table" })).toBeChecked()
    expect(within(modes).getByRole("radio", { name: "Append rows" })).not.toBeChecked()
  })

  it("stores the chosen write mode", async () => {
    const { onUpdate } = renderEditor(databricksConfig)

    const modes = await screen.findByRole("radiogroup", { name: "Write mode" })
    fireEvent.click(within(modes).getByRole("radio", { name: "Append rows" }))
    expect(onUpdate).toHaveBeenCalledWith("write_mode", "append")
  })

  it("writes a complete config and reports the table", async () => {
    vi.mocked(resolveOutputDestination).mockResolvedValue({
      path: "workspace.pricing-dev.scored",
      format: "databricks",
      suffix_mismatch: false,
    })
    vi.mocked(writeOutput).mockResolvedValue(makeWriteOutput({
      status: "ok",
      message: "Wrote 2 rows to workspace.pricing-dev.scored",
      row_count: 2,
      path: "workspace.pricing-dev.scored",
      format: "databricks",
    }))
    renderEditor({ ...databricksConfig, write_mode: "append" })

    expect(
      await screen.findByText("Destination: workspace.pricing-dev.scored"),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Write" }))
    await waitFor(() =>
      expect(writeOutput).toHaveBeenCalledWith(
        expect.objectContaining({ target: { occurrence: null, node_id: "output-node" }, overwrite: false }),
      ),
    )
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Wrote 2 rows to workspace.pricing-dev.scored | 2 rows | workspace.pricing-dev.scored",
    )
  })

  it.each([
    ["no warehouse", { http_path: "" }],
    ["no table", { table: "" }],
    ["a table without a schema", { table: "scored" }],
    ["an unknown write mode", { write_mode: "merge" }],
    ["writer arguments", { arguments: { batch_size: 10 } }],
  ])("disables Write with %s", async (_label, overrides) => {
    renderEditor({ ...databricksConfig, ...overrides })

    expect(await screen.findByRole("button", { name: "Write" })).toBeDisabled()
    expect(resolveOutputDestination).not.toHaveBeenCalled()
  })

  it("flags keys a Databricks output does not use", async () => {
    renderEditor({ ...databricksConfig, format: "parquet" })

    expect(await screen.findByText("Configuration errors")).toBeInTheDocument()
    expect(screen.getByText("Unexpected configuration keys: format.")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Write" })).toBeDisabled()
  })
})

describe("DataOutputEditor in the comparison view", () => {
  it("sends no request from a saved version, which has no document to run", async () => {
    // A complete config, which the open pipeline's editor resolves and can write
    // ("shows the resolved destination…" above); the open pipeline is loaded too.
    const config = { output_type: "file", format: "csv", mode: "sink", path: "out.csv", arguments: {} }
    useGraphStore.getState().loadGraphSnapshot({
      nodes: documentNodes(config, []).map(storeNode),
      edges: [],
      preamble: "",
      submodels: {},
    })
    render(<ReadOnlyNodeConfig nodeType="dataOutput" config={config} nodeId="output-node" />)

    // The editor itself with its formats loaded, not the config dump a type
    // without a read-only editor gets.
    expect(await screen.findByLabelText("Format")).toHaveValue("csv")
    const write = screen.getByRole("button", { name: "Write" })
    expect(write).toBeDisabled()
    fireEvent.click(write)
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50))
    })

    expect(resolveOutputDestination).not.toHaveBeenCalled()
    expect(writeOutput).not.toHaveBeenCalled()
  })
})

describe("a Data Output child in each occurrence of its definition", () => {
  // Each view change crosses the capabilities request and several effects, which
  // a whole parallel suite run makes slower without making it wrong.
  const SETTLE_TIMEOUT_MS = 10_000

  it("shows and blocks a write only in the occurrence that started it", async () => {
    const config = { output_type: "file", format: "csv", mode: "sink", path: "out", arguments: {} }
    act(() => {
      loadTwoOccurrences([makeIdentifiedNode("output-node", "dataOutput", { data: { label: "output", nodeType: "dataOutput", config } })])
      openOccurrence(OWNER)
    })
    // The panel over the open occurrence's canvas, as App hands it.
    const element = () => (
      <GraphProvider requestScope={documentRequestScope} allNodes={useGraphStore.getState().nodes.map(toSimpleNode)} edges={[]}>
        <DataOutputEditor config={config} onUpdate={vi.fn()} onReplaceConfig={vi.fn()} accentColor="#123456" nodeId="output-node" />
      </GraphProvider>
    )
    let resolveWrite!: (value: ReturnType<typeof makeWriteOutput>) => void
    vi.mocked(writeOutput).mockReturnValueOnce(new Promise((resolve) => {
      resolveWrite = resolve
    }) as ReturnType<typeof writeOutput>)
    const view = render(element())
    // The button shows before the capabilities arrive; a click while it is disabled does nothing.
    const write = await screen.findByRole("button", { name: "Write" })
    await waitFor(() => expect(write).toBeEnabled(), { timeout: SETTLE_TIMEOUT_MS })
    fireEvent.click(write)
    expect(await screen.findByRole("button", { name: "Writing..." }, { timeout: SETTLE_TIMEOUT_MS })).toBeDisabled()
    expect(writeOutput).toHaveBeenLastCalledWith(expect.objectContaining({ target: { occurrence: "pricing", node_id: "output-node" } }))

    // The copy in the same panel: the owner's write neither shows nor blocks it.
    act(() => openOccurrence(COPY))
    view.rerender(element())
    await waitFor(() => expect(screen.getByRole("button", { name: "Write" })).toBeEnabled(), { timeout: SETTLE_TIMEOUT_MS })
    expect(screen.queryByText("Writing output…")).not.toBeInTheDocument()
    await act(async () => resolveWrite(makeWriteOutput({ status: "ok", message: "Wrote output.", row_count: 3 })))
    expect(screen.queryByText(/Wrote output/)).not.toBeInTheDocument()

    // Back in the owner, its write's outcome.
    view.unmount()
    act(() => openOccurrence(OWNER))
    render(element())
    expect(await screen.findByText("Wrote output. | 3 rows", undefined, { timeout: SETTLE_TIMEOUT_MS })).toBeVisible()
  })
})
