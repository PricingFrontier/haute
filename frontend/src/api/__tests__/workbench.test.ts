/**
 * Preview's pricing of the sample, asked of the server whole, and the workbook an Export
 * writes from it (specs/workbench, Control flow 38): the request's body and the file's name,
 * read from `filename*`, then `filename`.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { preparedGraph } from "../../test-utils/factories"
import policyChange from "../../utils/__tests__/fixtures/policyChange.json"
import type { FormSpec } from "../types"
import { attachmentName, exportWorkbenchFile, priceWorkbenchSample, type PricedSample } from "../workbench"

const FORM = { name: "x" } as unknown as FormSpec
const PRICE = policyChange.price as unknown as PricedSample

describe("priceWorkbenchSample", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })
  const answered = (body: unknown, status = 200) => {
    const fetch = vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }))
    vi.stubGlobal("fetch", fetch)
    return fetch
  }
  const graph = preparedGraph({ nodes: [], edges: [] })

  it("sends the pipeline as it is open, the form with its sample and the data source, and gives what the server priced and charged", async () => {
    const fetch = answered({ ...PRICE, error: null })

    expect(await priceWorkbenchSample(graph, FORM, "batch")).toEqual(PRICE)
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe("/api/workbench/price")
    expect(JSON.parse(init.body as string)).toEqual({ graph: JSON.parse(JSON.stringify(graph)), form: FORM, source: "batch" })
  })

  it("fails with why the pipeline could not price the sample, and with what the server refused it for", async () => {
    answered({ sample: {}, priced: {}, cells: {}, tables: {}, row_numbers: {}, charge: null, error: "price: column 'limit' not found" })
    await expect(priceWorkbenchSample(graph, FORM, "live")).rejects.toThrow("price: column 'limit' not found")

    answered({ ...PRICE, charge: null, error: null })
    await expect(priceWorkbenchSample(graph, FORM, "live")).rejects.toThrow("The price came back without what it charges")

    answered({ detail: "The pipeline has no Workbench Input, so the sheets reach nothing: add one." }, 422)
    await expect(priceWorkbenchSample(graph, FORM, "live")).rejects.toMatchObject({ status: 422, detail: "The pipeline has no Workbench Input, so the sheets reach nothing: add one." })
  })
})

describe("exportWorkbenchFile", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("reads a file's name from filename*, else from filename, and none from neither", () => {
    expect(attachmentName("attachment; filename=\"Caf_.xlsx\"; filename*=UTF-8''Caf%C3%A9%20Ltd.xlsx")).toBe("Café Ltd.xlsx")
    expect(attachmentName('attachment; filename="Slip.xlsx"')).toBe("Slip.xlsx")
    expect(attachmentName("attachment")).toBeNull()
    expect(attachmentName(null)).toBeNull()
  })

  it("posts the form, the Export, what was priced, its answer and the amounts it charges, and answers the file by its name", async () => {
    const fetch = vi.fn(async () => new Response("PK", { status: 200, headers: { "Content-Disposition": 'attachment; filename="Slip.xlsx"' } }))
    vi.stubGlobal("fetch", fetch)

    const { sample: _sent, cells: _held, row_numbers: _rows, ...price } = { ...PRICE, priced: { policy: { limit: 5 } } }
    const file = await exportWorkbenchFile(FORM, "w_out", { ...PRICE, ...price })

    expect(file.fileName).toBe("Slip.xlsx")
    expect(await file.blob.text()).toBe("PK")
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe("/api/workbench/export")
    expect(init.method).toBe("POST")
    expect(JSON.parse(init.body as string)).toEqual({ form: FORM, component: "w_out", ...price, charge: { premium_charged: 1200, fee_charged: 25, total_charged: 1225 } })
  })

  it("refuses an answer that names no file", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("PK", { status: 200 })))

    await expect(exportWorkbenchFile(FORM, "w_out", PRICE)).rejects.toThrow("The export's answer names no file")
  })
})
