import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { makeIdentifiedNode, makePreviewResponse, nodeTarget } from "../../test-utils/factories"
import { COPY, OWNER, childKey, loadTwoOccurrences, openOccurrence } from "../../testSupport/twoOccurrencesFixture"
import { renderHook, cleanup, waitFor, act } from "@testing-library/react"
import { useDataInputColumns } from "../useDataInputColumns"
import useGraphStore from "../../stores/useGraphStore"
import useNodeResultsStore from "../../stores/useNodeResultsStore"
import useSettingsStore from "../../stores/useSettingsStore"
import useToastStore from "../../stores/useToastStore"

vi.mock("../../api/client", () => ({
  previewInputs: vi.fn(async () => ({ input_node_ids: [], node_addresses: {} })),
  previewNode: vi.fn(),
}))

import { previewNode } from "../../api/client"
const mockPreview = vi.mocked(previewNode)

const sampleColumns = [
  { name: "age", dtype: "i64" },
  { name: "premium", dtype: "f64" },
]

function makeWideColumns(count: number) {
  return Array.from({ length: count }, (_, index) => ({
    name: `feature_${index}`,
    dtype: index % 2 === 0 ? "f64" : "str",
  }))
}

const nodes = [
  { id: "ds1", position: { x: 0, y: 0 }, data: { label: "DS1", description: "", nodeType: "dataInput" } },
  { id: "t1", position: { x: 0, y: 0 }, data: { label: "T1", description: "", nodeType: "polars" } },
]

const edges = [{ id: "e1", source: "ds1", target: "t1" }]

describe("useDataInputColumns", () => {
  beforeEach(() => {
    useNodeResultsStore.setState({
      columnCache: {},
    })
    // The hook's requests run the graph store's document: the graph it is handed.
    useGraphStore.getState().loadGraphSnapshot({ nodes, edges, preamble: "", submodels: {} })
    useGraphStore.setState({ structuralVersion: 0 })
    useSettingsStore.setState({
      activeSource: "live",
      sources: ["live"],
    })
    mockPreview.mockReset()
  })

  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    useGraphStore.getState().resetForTests()
  })

  // ── Basic behavior ────────────────────────────────────────────────

  it("returns empty array when dataInput is empty", () => {
    const { result } = renderHook(() => useDataInputColumns("", nodes, edges))
    expect(result.current).toEqual([])
  })

  it("returns fallback columns without fetching when disabled", () => {
    const fallbackColumns = [{ name: "expected_margin", dtype: "f64" }]

    const { result } = renderHook(() =>
      useDataInputColumns("ds1", nodes, edges, undefined, undefined, {
        enabled: false,
        fallbackColumns,
      }),
    )

    expect(result.current).toEqual(fallbackColumns)
    expect(mockPreview).not.toHaveBeenCalled()
  })

  it("fetches columns from API when no cache exists", async () => {
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: sampleColumns }))
    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(result.current).toHaveLength(2))
    expect(result.current[0].name).toBe("age")
    expect(result.current[1].name).toBe("premium")
  })

  it("reads the output an input's handle names, and keeps its columns apart", async () => {
    const withSubmodel = [
      ...nodes,
      { id: "pricing", position: { x: 0, y: 0 }, data: { label: "pricing", description: "", nodeType: "submodel" } },
    ]
    useGraphStore.getState().loadGraphSnapshot({ nodes: withSubmodel, edges, preamble: "", submodels: {} })
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: sampleColumns }))
    const { result } = renderHook(() =>
      useDataInputColumns("pricing", withSubmodel, edges, undefined, undefined, { handle: "out__premium" }),
    )
    await waitFor(() => expect(result.current).toHaveLength(2))
    expect(mockPreview).toHaveBeenLastCalledWith(
      expect.objectContaining({ target: { kind: "occurrence_output", occurrence: "pricing", port: "premium" } }),
    )
    expect(Object.keys(useNodeResultsStore.getState().columnCache)).toEqual(["pricing#out__premium:live"])
    // Clearing the node forgets the columns of each of its outputs too.
    useNodeResultsStore.getState().clearNode("pricing")
    expect(useNodeResultsStore.getState().columnCache).toEqual({})
  })

  it("never shows the previous input's columns for the next one", () => {
    mockPreview.mockReturnValue(new Promise(() => {}))
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: sampleColumns, structuralVersion: 0 },
        "t1:live": { columns: [{ name: "region", dtype: "str" }], structuralVersion: 0 },
      },
    })
    const seen: string[][] = []
    const { rerender } = renderHook(({ input }) => {
      const columns = useDataInputColumns(input, nodes, edges)
      seen.push(columns.map((column) => column.name))
      return columns
    }, { initialProps: { input: "ds1" } })

    seen.length = 0
    rerender({ input: "t1" })
    expect(seen).toEqual(seen.map(() => ["region"]))

    seen.length = 0
    rerender({ input: "unfetched" })
    expect(seen.every((names) => names.length === 0)).toBe(true)
  })

  it("uses cached columns immediately when available", () => {
    // Cache key is now "nodeId:source"
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: sampleColumns, structuralVersion: 0 },
      },
    })
    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    // Cached columns should be available synchronously
    expect(result.current).toHaveLength(2)
    expect(result.current[0].name).toBe("age")
  })

  it("skips API call when cache is fresh for the same structuralVersion", () => {
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: sampleColumns, structuralVersion: 5 },
      },
    })
    useGraphStore.setState({ structuralVersion: 5 })
    renderHook(() => useDataInputColumns("ds1", nodes, edges))
    // Should NOT call previewNode since cache is fresh
    expect(mockPreview).not.toHaveBeenCalled()
  })

  it("uses graph structuralVersion for cache freshness", () => {
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: sampleColumns, structuralVersion: 7 },
      },
    })
    useGraphStore.setState({
      structuralVersion: 7,
    })

    renderHook(() => useDataInputColumns("ds1", nodes, edges))
    expect(mockPreview).not.toHaveBeenCalled()
  })

  it("refetches when cache is stale for a different structuralVersion", async () => {
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: [{ name: "old", dtype: "f64" }], structuralVersion: 1 },
      },
    })
    const freshCols = [{ name: "new_col", dtype: "str" }]
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: freshCols }))
    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    // Shows stale cache first
    expect(result.current[0].name).toBe("old")
    // Then updates with fresh data
    await waitFor(() => expect(result.current[0].name).toBe("new_col"))
  })

  it("refetches when structuralVersion changes", async () => {
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: [{ name: "old", dtype: "f64" }], structuralVersion: 3 },
      },
    })
    useGraphStore.setState({ structuralVersion: 4 })
    const freshCols = [{ name: "new_col", dtype: "str" }]
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: freshCols }))

    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    expect(result.current[0].name).toBe("old")
    await waitFor(() => expect(result.current[0].name).toBe("new_col"))
  })

  it("handles API error gracefully with no cache", async () => {
    mockPreview.mockRejectedValue(new Error("Network error"))
    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalled())
    // Falls back to empty
    expect(result.current).toEqual([])
  })

  // ── Source propagation (the original bug) ───────────────────────

  it("passes active source from settings store to previewNode", async () => {
    useSettingsStore.setState({ activeSource: "nb_batch" })
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: sampleColumns }))

    renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalled())

    const [args] = mockPreview.mock.calls[0]
    expect(args.source).toBe("nb_batch")
  })

  it("passes 'live' source when that is the active source", async () => {
    useSettingsStore.setState({ activeSource: "live" })
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: sampleColumns }))

    renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalled())

    const [args] = mockPreview.mock.calls[0]
    expect(args.source).toBe("live")
  })

  it("uses the source that was active at mount time", async () => {
    // Source is nb_batch before the hook mounts
    useSettingsStore.setState({ activeSource: "nb_batch" })
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: sampleColumns }))

    renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalledTimes(1))

    // Verify the call used the active source at mount time
    expect(mockPreview.mock.calls[0][0].source).toBe("nb_batch")
  })

  it("refetches with new source when cache is invalidated", async () => {
    useSettingsStore.setState({ activeSource: "live" })
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: sampleColumns }))

    renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalledTimes(1))
    expect(mockPreview.mock.calls[0][0].source).toBe("live")

    // Change source and structuralVersion (simulating a graph change)
    act(() => {
      useSettingsStore.setState({ activeSource: "nb_batch" })
      useGraphStore.setState({ structuralVersion: 10 })
    })

    await waitFor(() => expect(mockPreview).toHaveBeenCalledTimes(2))
    expect(mockPreview.mock.calls[1][0].source).toBe("nb_batch")
  })

  // ── Error handling edge cases ──────────────────────────────────────

  it("retains cached columns when API error occurs with stale cache", async () => {
    const cachedCols = [{ name: "cached_col", dtype: "f64" }]
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: cachedCols, structuralVersion: 1 },
      },
    })
    mockPreview.mockRejectedValue(new Error("Server error"))

    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    // Should show cached columns immediately
    expect(result.current).toHaveLength(1)
    expect(result.current[0].name).toBe("cached_col")

    // After error, should still show cached columns (not wipe them)
    await waitFor(() => expect(mockPreview).toHaveBeenCalled())
    expect(result.current).toHaveLength(1)
    expect(result.current[0].name).toBe("cached_col")
  })

  it("handles result with undefined columns", async () => {
    // Backend returns ok but no columns field
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok" }))
    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalled())
    // Should remain empty (not crash)
    expect(result.current).toEqual([])
  })

  it("handles result with empty columns array", async () => {
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: [] }))
    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(result.current).toEqual([]))
  })

  // ── Stale node ID handling ────────────────────────────────────────

  it("returns empty when dataInput references a non-existent node", async () => {
    // dataInput is "Polars_8" but no such node exists in the graph
    mockPreview.mockRejectedValue(new Error("Node not found"))
    const { result } = renderHook(() =>
      useDataInputColumns("Polars_8", nodes, edges),
    )
    await waitFor(() => expect(mockPreview).toHaveBeenCalled())
    expect(result.current).toEqual([])
  })

  // ── dataInput switching ───────────────────────────────────────────

  it("clears columns when dataInput switches to empty", async () => {
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: sampleColumns }))

    const { result, rerender } = renderHook(
      ({ input }: { input: string }) => useDataInputColumns(input, nodes, edges),
      { initialProps: { input: "ds1" } },
    )
    await waitFor(() => expect(result.current).toHaveLength(2))

    // Switch to empty
    rerender({ input: "" })
    expect(result.current).toEqual([])
  })

  it("fetches new columns when dataInput switches to different node", async () => {
    const cols1 = [{ name: "col_a", dtype: "i64" }]
    const cols2 = [{ name: "col_b", dtype: "f64" }]

    mockPreview
      .mockResolvedValueOnce(makePreviewResponse({ status: "ok", columns: cols1 }))
      .mockResolvedValueOnce(makePreviewResponse({ status: "ok", columns: cols2 }))

    const { result, rerender } = renderHook(
      ({ input }: { input: string }) => useDataInputColumns(input, nodes, edges),
      { initialProps: { input: "ds1" } },
    )
    await waitFor(() => expect(result.current[0]?.name).toBe("col_a"))

    // Switch to different node
    rerender({ input: "t1" })
    await waitFor(() => expect(result.current[0]?.name).toBe("col_b"))
  })

  // ── Cache interaction ─────────────────────────────────────────────

  it("writes fetched columns to the cache store with source key", async () => {
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: sampleColumns }))

    renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalled())

    const cache = useNodeResultsStore.getState().columnCache
    // Cache key includes source: "ds1:live"
    expect(cache["ds1:live"]).toBeDefined()
    expect(cache["ds1:live"].columns).toEqual(sampleColumns)
  })

  // ── Row limit ─────────────────────────────────────────────────────

  it("requests with row_limit=1 for efficiency", async () => {
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: sampleColumns }))

    renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalled())

    const [args] = mockPreview.mock.calls[0]
    expect(args.rowLimit).toBe(1)
  })

  // ── AbortController (Issue 2) ──────────────────────────────────────

  it("passes AbortSignal to previewNode", async () => {
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: sampleColumns }))

    renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalled())

    const [args] = mockPreview.mock.calls[0]
    expect(args.signal).toBeInstanceOf(AbortSignal)
  })

  it("ignores AbortError when request is cancelled", async () => {
    const abortError = new DOMException("The operation was aborted.", "AbortError")
    mockPreview.mockRejectedValue(abortError)

    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalled())
    // Should NOT show a toast or crash — AbortErrors are expected during cleanup
    expect(result.current).toEqual([])
  })

  // ── Source-aware cache (Issue 6) ─────────────────────────────────

  it("uses separate cache entries per source", () => {
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: [{ name: "live_col", dtype: "f64" }], structuralVersion: 0 },
        "ds1:nb_batch": { columns: [{ name: "batch_col", dtype: "i64" }], structuralVersion: 0 },
      },
    })

    // Live source → live columns
    useSettingsStore.setState({ activeSource: "live" })
    const { result: liveResult } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    expect(liveResult.current[0].name).toBe("live_col")

    cleanup()

    // Batch source → batch columns
    useSettingsStore.setState({ activeSource: "nb_batch" })
    const { result: batchResult } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    expect(batchResult.current[0].name).toBe("batch_col")
  })

  it("keeps current column state when the cache refresh has an equivalent schema", async () => {
    const cachedColumns = makeWideColumns(120)
    const equivalentColumns = cachedColumns.map((column) => ({ ...column }))
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: cachedColumns, structuralVersion: 0 },
      },
    })

    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    const initialColumnsRef = result.current

    act(() => {
      useNodeResultsStore.getState().setColumns("ds1", equivalentColumns, 0, "live")
    })

    await waitFor(() => {
      expect(useNodeResultsStore.getState().columnCache["ds1:live"].columns).toBe(equivalentColumns)
    })
    expect(result.current).toBe(initialColumnsRef)
  })

  it("does not repaint equivalent cached columns when the fetch effect reruns", async () => {
    const cachedColumns = makeWideColumns(120)
    const equivalentColumns = cachedColumns.map((column) => ({ ...column }))
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: cachedColumns, structuralVersion: 0 },
      },
    })
    mockPreview.mockReturnValue(new Promise(() => {}))

    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    const initialColumnsRef = result.current

    act(() => {
      useNodeResultsStore.getState().setColumns("ds1", equivalentColumns, 0, "live")
    })
    await waitFor(() => {
      expect(useNodeResultsStore.getState().columnCache["ds1:live"].columns).toBe(equivalentColumns)
    })

    act(() => {
      useGraphStore.setState({ structuralVersion: 1 })
    })

    await waitFor(() => expect(mockPreview).toHaveBeenCalledTimes(1))
    expect(result.current).toBe(initialColumnsRef)
  })

  it("updates current column state when cache order changes", async () => {
    const cachedColumns = [
      { name: "age", dtype: "i64" },
      { name: "premium", dtype: "f64" },
    ]
    const reorderedColumns = [cachedColumns[1], cachedColumns[0]]
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: cachedColumns, structuralVersion: 0 },
      },
    })

    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))

    act(() => {
      useNodeResultsStore.getState().setColumns("ds1", reorderedColumns, 0, "live")
    })

    await waitFor(() => expect(result.current).toBe(reorderedColumns))
  })

  it("does not stringify wide fallback column arrays while syncing local state", () => {
    const fallbackColumns = makeWideColumns(400)
    const stringifySpy = vi.spyOn(JSON, "stringify")

    const { result, rerender } = renderHook(
      ({ columns }: { columns: typeof fallbackColumns }) =>
        useDataInputColumns("", nodes, edges, undefined, undefined, {
          enabled: false,
          fallbackColumns: columns,
        }),
      { initialProps: { columns: fallbackColumns } },
    )

    expect(result.current).toBe(fallbackColumns)
    rerender({ columns: fallbackColumns.map((column) => ({ ...column })) })

    expect(
      stringifySpy.mock.calls.some(([value]) => value === fallbackColumns),
    ).toBe(false)
  })

  it("does not refetch when only the pipeline settings change (they are not a preview input)", async () => {
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: sampleColumns }))

    renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalledTimes(1))

    act(() => {
      useSettingsStore.setState({
        pipelineSettings: {
          path: ".haute/pipeline-settings.json",
          settings: {
            chunk_rows: 12345,
            caching: false,
            cache_size_gb: null,
            preview_memory_gb: null,
            kept_free_gb: null,
            in_memory: null,
            pipeline_time_limit_minutes: null,
            modelling_time_limit_minutes: null,
            optimisation_time_limit_minutes: null,
          },
          automatic: {
            chunk_rows: 500_000,
            caching: true,
            cache_size_gb: 20,
            preview_memory_gb: 10,
            kept_free_gb: 2,
            in_memory: false,
            pipeline_time_limit_minutes: 30,
            modelling_time_limit_minutes: 60,
            optimisation_time_limit_minutes: null,
          },
        },
      })
    })

    // Give any effect schedule a chance to fire
    await new Promise((r) => setTimeout(r, 10))
    expect(mockPreview).toHaveBeenCalledTimes(1)
  })

  it("refetches when source changes even if structuralVersion is same", async () => {
    // Cache exists for "live" but not for "nb_batch"
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: sampleColumns, structuralVersion: 0 },
      },
    })
    useSettingsStore.setState({ activeSource: "live" })

    const batchCols = [{ name: "batch_only", dtype: "str" }]
    mockPreview.mockResolvedValue(makePreviewResponse({ status: "ok", columns: batchCols }))

    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))

    // Live cache hit — no API call
    expect(mockPreview).not.toHaveBeenCalled()
    expect(result.current[0].name).toBe("age")

    // Switch to nb_batch — no cache entry, should fetch
    act(() => {
      useSettingsStore.setState({ activeSource: "nb_batch" })
    })
    await waitFor(() => expect(mockPreview).toHaveBeenCalledTimes(1))
    expect(result.current[0].name).toBe("batch_only")
  })

  // ── Toast on error (Issue 5) ───────────────────────────────────────

  it("clears stale columns while fetching an uncached source", async () => {
    useNodeResultsStore.setState({
      columnCache: {
        "ds1:live": { columns: sampleColumns, structuralVersion: 0 },
      },
    })
    useSettingsStore.setState({ activeSource: "live" })
    mockPreview.mockReturnValue(new Promise(() => {}))

    const { result } = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    expect(result.current[0].name).toBe("age")

    act(() => {
      useSettingsStore.setState({ activeSource: "nb_batch" })
    })

    await waitFor(() => expect(mockPreview).toHaveBeenCalledTimes(1))
    expect(result.current).toEqual([])
  })

  it("shows toast when API call fails", async () => {
    mockPreview.mockRejectedValue(new Error("Server error"))
    renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(mockPreview).toHaveBeenCalled())

    // Give the catch handler time to run
    await waitFor(() => {
      const toasts = useToastStore.getState().toasts
      expect(toasts.some((t) => t.type === "warning" && t.text.includes("ds1"))).toBe(true)
    })
  })
})

describe("useDataInputColumns for a child in each occurrence of its definition", () => {
  beforeEach(() => {
    useNodeResultsStore.setState({ columnCache: {} })
    useSettingsStore.setState({ activeSource: "live", sources: ["live"] })
    mockPreview.mockReset()
  })

  afterEach(() => {
    cleanup()
    useGraphStore.getState().resetForTests()
  })

  it("keeps the owner's columns out of the copy, which fetches its own", async () => {
    act(() => {
      loadTwoOccurrences([makeIdentifiedNode("ds1", "dataInput")])
      openOccurrence(OWNER)
    })
    mockPreview.mockResolvedValueOnce(makePreviewResponse({ status: "ok", columns: sampleColumns }))
    const owner = renderHook(() => useDataInputColumns("ds1", nodes, edges))
    await waitFor(() => expect(owner.result.current).toEqual(sampleColumns))
    expect(useNodeResultsStore.getState().columnCache).toHaveProperty([`${childKey(OWNER, "ds1")}:live`])
    owner.unmount()

    act(() => openOccurrence(COPY))
    mockPreview.mockReturnValueOnce(new Promise(() => {}))
    const copy = renderHook(() => useDataInputColumns("ds1", nodes, edges))

    expect(copy.result.current).toEqual([])
    await waitFor(() => expect(mockPreview).toHaveBeenCalledTimes(2))
    expect(mockPreview).toHaveBeenLastCalledWith(expect.objectContaining({ target: nodeTarget("ds1", { occurrence: "pricing_2" }) }))
  })
})
