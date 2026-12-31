/**
 * The underwriter app's client on the wire (specs/workbench): each quote route's method,
 * address and body, each body checked against the generated model of the route that reads
 * it, so a field the server renames fails here and not in an underwriter's browser.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { answer, changed, charging } from "../../app/__tests__/fixtures"
import {
  validateWorkbenchAppImportRequest,
  validateWorkbenchAppPolicyArchive,
  validateWorkbenchAppPriceRequest,
  validateWorkbenchAppQuoteReopen,
  validateWorkbenchAppQuoteAssign,
  validateWorkbenchAppQuoteBind,
  validateWorkbenchAppQuoteChange,
  validateWorkbenchAppQuoteCreateRequest,
  validateWorkbenchAppQuoteNote,
  validateWorkbenchAppQuoteOutcome,
  validateWorkbenchAppQuoteSaveRequest,
  validateWorkbenchAppQuoteUndo,
} from "../../generated/api-contracts.workbench-app-requests.validators.mjs"
import { validateWorkbenchAppPolicyEntries } from "../../generated/api-contracts.workbench-app.validators.mjs"
import { archiveAppPolicy, changeAppQuote, changeAppQuoteOnce, createAppQuote, fetchAppQuoteActivity, importAppRows, openAppQuote, priceAppQuote, restoreAppPolicy, saveAppQuote, type QuoteCreation, type QuoteSave } from "../app"
import { sentHeld } from "../../testSupport/keyedWrites"

const CREATION: QuoteCreation = {
  operation: "save-0123456789",
  form_revision: "rev-9",
  release: "rel-1",
  values: { policy: [{ "policy.state": "NY" }] },
}
const SAVE: QuoteSave = { ...CREATION, shown: { premiums: [{ item: "Crane", premium: 120 }] }, shown_charge: { premium_charged: 120, fee_charged: 0, total_charged: 120 } }

let fetchMock: ReturnType<typeof vi.fn>

const answering = (body: unknown) =>
  fetchMock.mockResolvedValue(new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } }))

/** The one request sent: its method, address and body. */
function sent(): { method: string; url: string; body: unknown } {
  expect(fetchMock).toHaveBeenCalledTimes(1)
  const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
  return { method: init.method ?? "GET", url, body: init.body === undefined ? undefined : JSON.parse(String(init.body)) }
}

describe("the app's quote routes on the wire", () => {
  beforeEach(() => {
    fetchMock = vi.fn()
    vi.stubGlobal("fetch", fetchMock)
  })

  afterEach(() => vi.unstubAllGlobals())

  it("archives a reference whole as it was listed, and restores the entries that archived", async () => {
    const archived = { entries: [{ option: 1, version: 4 }, { option: 3, version: 2 }] }
    answering(archived)
    expect(await archiveAppPolicy("Q 1/a", 9)).toEqual(archived)
    const archive = sent()
    expect(archive).toEqual({ method: "POST", url: "/api/app/policies/Q%201%2Fa/archive", body: { version: 9 } })
    expect(validateWorkbenchAppPolicyArchive(archive.body)).toBe(true)

    fetchMock.mockReset()
    answering({ entries: [{ option: 1, version: 5 }, { option: 3, version: 3 }] })
    await restoreAppPolicy("Q 1/a", archived)
    const { method, url, body } = sent()
    expect([method, url]).toEqual(["POST", "/api/app/policies/Q%201%2Fa/restore"])
    expect(validateWorkbenchAppPolicyEntries(body)).toBe(true)
    expect(body).toEqual(archived)
  })

  it("prices the values typed on the sheets of a revision and a release", async () => {
    answering({ tables: {}, request: {}, rows_held: {}, charge: charging(120) })

    await priceAppQuote("rev-9", "rel-1", SAVE.values, null)

    const { method, url, body } = sent()
    expect([method, url]).toEqual(["POST", "/api/app/price"])
    expect(validateWorkbenchAppPriceRequest(body)).toBe(true)
    expect(body).toEqual({ form_revision: "rev-9", release: "rel-1", values: SAVE.values, entry: null })
  })

  it("names the MTA or the cancellation it prices, for the version of the policy it changes", async () => {
    answering({ tables: {}, request: {}, rows_held: {}, charge: charging(120) })

    await priceAppQuote("rev-9", "rel-1", SAVE.values, { reference: "ABC 1", option: 2 })
    const { body } = sent()
    expect(validateWorkbenchAppPriceRequest(body)).toBe(true)
    expect(body).toMatchObject({ entry: { reference: "ABC 1", option: 2 } })
  })

  it("runs an Import on the values typed, naming the MTA they are of as a price does, with the file picked", async () => {
    const rows = { table: "gear", mode: "append", rows: [{ item: "Crane" }] }
    answering(rows)

    expect(await importAppRows("rev-9", "rel-1", "w_in", SAVE.values, { reference: "ABC 1", option: 2 }, new File(["item"], "gear.csv"))).toEqual(rows)

    const { method, url, body } = sent()
    expect([method, url]).toEqual(["POST", "/api/app/import"])
    expect(validateWorkbenchAppImportRequest(body)).toBe(true)
    expect(body).toEqual({
      form_revision: "rev-9",
      release: "rel-1",
      component: "w_in",
      values: SAVE.values,
      entry: { reference: "ABC 1", option: 2 },
      file: btoa("item"),
    })
  })

  it("creates a quote, unpriced, with its operation key, values, source and the reference keyed", async () => {
    answering(answer())

    await sentHeld((ticket) => createAppQuote(CREATION, { reference: "Q 0", option: 2, relation: "renewal" }, "ABC-1", ticket))

    const { method, url, body } = sent()
    expect([method, url]).toEqual(["POST", "/api/app/quotes"])
    expect(validateWorkbenchAppQuoteCreateRequest(body)).toBe(true)
    expect(body).toEqual({ ...CREATION, source: { reference: "Q 0", option: 2, relation: "renewal" }, reference: "ABC-1" })
  })

  it("opens a quote, and reads its activity, by its reference encoded and its option", async () => {
    answering(answer())
    await openAppQuote("Q 1/x?#", 2)
    expect(fetchMock.mock.calls[0][0]).toBe("/api/app/quotes/Q%201%2Fx%3F%23/2")

    fetchMock.mockClear()
    answering({ entries: [], source: null, derived: [] })
    await fetchAppQuoteActivity("Q 1", 2)
    expect(fetchMock.mock.calls[0][0]).toBe("/api/app/quotes/Q%201/2/activity")
  })

  it("saves a quote over the version it names", async () => {
    answering(answer({ version: 3 }))

    await sentHeld((ticket) => saveAppQuote("Q 1", 2, { ...SAVE, shown: null }, 2, ticket))

    const { method, url, body } = sent()
    expect([method, url]).toEqual(["POST", "/api/app/quotes/Q%201/2/save"])
    expect(validateWorkbenchAppQuoteSaveRequest(body)).toBe(true)
    expect(body).toEqual({ ...SAVE, shown: null, version: 2 })
  })

  it.each([
    ["assignee", { assignee: "jo@example.com" }, validateWorkbenchAppQuoteAssign, { version: 4, assignee: "jo@example.com" }],
    ["archive", {}, validateWorkbenchAppQuoteChange, { version: 4 }],
    ["restore", {}, validateWorkbenchAppQuoteChange, { version: 4 }],
    ["final", {}, validateWorkbenchAppQuoteChange, { version: 4 }],
    ["reopen", { reason: "Broker asked" }, validateWorkbenchAppQuoteReopen, { version: 4, reason: "Broker asked" }],
    ["declined", {}, validateWorkbenchAppQuoteOutcome, { version: 4 }],
    ["not_taken_up", {}, validateWorkbenchAppQuoteOutcome, { version: 4 }],
    ["declined", { reason: "Too big" }, validateWorkbenchAppQuoteOutcome, { version: 4, reason: "Too big" }],
    ["not_taken_up", { reason: "Went elsewhere" }, validateWorkbenchAppQuoteOutcome, { version: 4, reason: "Went elsewhere" }],
    // A note moves no version, so it names none.
    ["note", { note: "Call the broker" }, validateWorkbenchAppQuoteNote, { note: "Call the broker" }],
  ] as const)("sends the %s change the body its route reads", async (change, fields, validate, expected) => {
    answering(changed({ version: 5 }))

    await changeAppQuote("ABC-1", 2, change, 4, fields)

    const { method, url, body } = sent()
    expect([method, url]).toEqual(["POST", `/api/app/quotes/ABC-1/2/${change}`])
    expect(validate(body)).toBe(true)
    expect(body).toEqual(expected)
  })

  it.each([
    ["bind", {}, validateWorkbenchAppQuoteBind, { version: 4, operation: "bind-0123456789" }],
    ["undo", { reason: "A slip" }, validateWorkbenchAppQuoteUndo, { version: 4, operation: "bind-0123456789", reason: "A slip" }],
  ] as const)("sends the %s change its route reads, under its operation key", async (change, fields, validate, expected) => {
    answering(changed({ version: 5 }))

    await sentHeld((ticket) => changeAppQuoteOnce("ABC-1", 2, change, 4, fields, "bind-0123456789", ticket))

    const { method, url, body } = sent()
    expect([method, url]).toEqual(["POST", `/api/app/quotes/ABC-1/2/${change}`])
    expect(validate(body)).toBe(true)
    expect(body).toEqual(expected)
  })
})
