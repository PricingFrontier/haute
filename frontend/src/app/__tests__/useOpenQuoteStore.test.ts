/**
 * The quote open in the underwriter app (specs/workbench): opened as the store keeps it, read
 * only while it may not change; saved priced when the sheets show a price for the values as
 * they are and unpriced otherwise, over the version they are edited over; a save over a quote
 * moved on, a page of another release, a lost answer, a repeated save superseded since it
 * landed and values the store refuses each read into what they offer; a change's details
 * taken onto the sheets; an alternative made as it is asked for, once though its answer is
 * lost; and values kept in the browser. A quote under a new reference is the New quote
 * window's (NewQuoteWindow.test.tsx).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("../../api/app", () => ({
  changeAppQuote: vi.fn(),
  changeAppQuoteOnce: vi.fn(),
  createAppQuote: vi.fn(),
  fetchAppQuoteActivity: vi.fn(),
  openAppQuote: vi.fn(),
  editAppQuote: vi.fn(async () => ({ editor: "ana@example.com", lease_seconds: 180 })),
  releaseAppQuote: vi.fn(async () => {}),
  saveAppQuote: vi.fn(),
  fetchAppPeople: vi.fn(),
}))

import { changeAppQuote, changeAppQuoteOnce, createAppQuote, editAppQuote, fetchAppQuoteActivity, openAppQuote, releaseAppQuote, saveAppQuote } from "../../api/app"
import { ApiError } from "../../api/client"
import type { FormSpec, WorkbenchAppQuote, WorkbenchAppQuoteActivityResponse, WorkbenchAppQuoteChangeResponse, WorkbenchAppQuoteResponse } from "../../api/types"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore, { type QuotePricer } from "../../stores/useWorkbenchPricingStore"
import { detailsTable, sectionedForm, sheetForm } from "../../workbench/__tests__/fixtures"
import { basisOf } from "../../utils/sheetVisibility"
import { setIndexKind } from "../../utils/workbenchForm"
import { draftKey, readDraft, valuesKey, writeDraft, type PendingWrite } from "../quoteValues"
import useAppStore from "../useAppStore"
import useOpenQuoteStore, { openDraftKey, readOnlyReason } from "../useOpenQuoteStore"
import { answer, appQuote, changed, changeQuote, charging, release, TABLES, VALUES } from "./fixtures"
import { ServerUnreachableError } from "../../api/transportErrors"

const store = () => useOpenQuoteStore.getState()
const preview = () => useWorkbenchPreviewStore.getState()
/** Where this browser keeps what is typed into Q-000001/1. */
const KEY = draftKey("motor", "ana@example.com", "Q-000001/1")
const typed = (state: string) => ({ policy: [{ state }] })
const stale = (who = "jo") =>
  new ApiError("HTTP 409", 409, "moved", { detail: {} }, { message: `Q-000001/1 has changed since you opened it: ${who} saved it at 10:05 UTC on 12 Oct 2026.`, error_code: "stale_quote", quote: appQuote({ version: 2 }) })
const SUPERSEDED = "Your save of Q-000001/1 landed at 10:00 UTC; jo changed it at 10:05 UTC since. Open the newest to go on."
const superseded = () =>
  new ApiError("HTTP 409", 409, "superseded", { detail: {} }, {
    message: SUPERSEDED,
    error_code: "write_superseded",
    landed_at: "2026-10-12T10:00:00+00:00",
    changed_by: "jo",
    changed_at: "2026-10-12T10:05:00+00:00",
  })
const activity = (actions: WorkbenchAppQuoteActivityResponse["entries"][number]["action"][]): WorkbenchAppQuoteActivityResponse => ({
  entries: actions.map((action) => ({ action, actor: "ana@example.com", at: "2026-10-12T09:00:00+00:00", version: 1, assignee: null, note: null, reason: null, priced_release: null, charge: null, changes: [], kept: [], fails: [], problem: null })),
  source: null,
  derived: [],
})

describe("useOpenQuoteStore", () => {
  let form: FormSpec
  beforeEach(() => {
    form = sheetForm()
    useAppStore.setState({ release, form, revision: "rev-9", people: [], releaseChanged: false })
    useWorkbenchFormStore.setState({ form, status: "ready" })
    useWorkbenchPreviewStore.setState({ quote: {}, price: null, error: null, pricing: false, readOnly: false })
    useOpenQuoteStore.setState({ status: "idle", quote: null, base: null, pending: null, conflict: null, refusal: null, error: null, historyOpen: false })
  })

  afterEach(async () => {
    // A pricing a test left waiting or running is settled with no pricer, pricing nothing.
    useWorkbenchPricingStore.setState({ quotePricer: null })
    await useWorkbenchPreviewStore.getState().settle()
    vi.clearAllMocks()
    window.localStorage.clear()
    window.sessionStorage.clear()
  })

  it("opens a quote on the sheets with its price, by its reference and option, and it may change", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())

    await store().openQuote("Q-000001", 1, "edit")

    expect(openAppQuote).toHaveBeenCalledWith("Q-000001", 1)
    expect(store()).toMatchObject({ status: "ready", base: 1, baseline: valuesKey(VALUES), savedAt: { tables: TABLES, charge: charging(120) } })
    expect(preview().quote).toEqual(VALUES)
    expect(preview().price).toMatchObject({ tables: TABLES, charge: charging(120), basis: basisOf(form, VALUES) })
    expect(preview().readOnly).toBe(false)
    expect(readOnlyReason(store())).toBeNull()
  })

  it.each([
    ["final", answer({ stage: "final", final_by: "jo@example.com", final_at: "2026-10-12T10:00:00+00:00" })],
    ["bound", answer({ stage: "bound", locked_by: "jo@example.com", locked_at: "2026-10-12T10:00:00+00:00" })],
    ["actioned", answer(changeQuote({ stage: "actioned", current_option: 2 }))],
    ["out_of_date", answer(changeQuote({ current_option: 3, out_of_date: "ABC-1/3 was actioned since" }))],
    ["archived", answer({ archived: true, archived_at: "2026-10-12T10:00:00+00:00" })],
  ] as const)("holds a %s quote read only", async (reason, opened) => {
    vi.mocked(openAppQuote).mockResolvedValue(opened)

    await store().openQuote("Q-000001", 1, "edit")

    expect(readOnlyReason(store())).toBe(reason)
    expect(preview().readOnly).toBe(true)
    expect(await store().save()).toBeNull()
    expect(saveAppQuote).not.toHaveBeenCalled()
  })

  it("says why a quote could not be opened, and names the rows of it the sheets have no place for", async () => {
    vi.mocked(openAppQuote).mockRejectedValueOnce(new ApiError("HTTP 404", 404, "The app keeps no quote Q-000009/1."))
    await store().openQuote("Q-000009", 1, "edit")
    expect(store()).toMatchObject({ status: "error", loadError: "The app keeps no quote Q-000009/1." })

    vi.mocked(openAppQuote).mockResolvedValueOnce(answer({}, { dropped: ["equipment row 2 (Crane)"], unshown: ["items row 3 (Leeds)"] }))
    await store().openQuote("Q-000001", 1, "edit")
    expect(store().dropped).toEqual(["equipment row 2 (Crane)", "items row 3 (Leeds)"])
    // What is saved is what the sheets hold, so without them.
    vi.mocked(saveAppQuote).mockResolvedValue(answer({ version: 2 }))
    await store().save()
    expect(store().dropped).toEqual([])
  })

  it("saves a quote priced when the sheets show a price for the values as they are, still the quote opened on them", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockResolvedValue(answer({ version: 2 }))
    await store().openQuote("Q-000001", 1, "edit")
    const opened = preview().opened

    await store().save()

    const [reference, option, body, version] = vi.mocked(saveAppQuote).mock.calls[0]
    expect([reference, option, version]).toEqual(["Q-000001", 1, 1])
    expect(body).toMatchObject({ form_revision: "rev-9", release: "rel-1", values: VALUES, shown: TABLES, shown_charge: { premium_charged: 120, total_charged: 120 } })
    expect(store()).toMatchObject({ saving: false, pending: null, base: 2 })
    expect(store().quote?.version).toBe(2)
    // Its saved values put back are no other quote opened: the sections closed stay so.
    expect(preview().opened).toBe(opened)
  })

  it("does not send a save while a typed index is duplicated, then saves the corrected values", async () => {
    form = setIndexKind(form, "equipment", "typed")
    useAppStore.setState({ form })
    useWorkbenchFormStore.setState({ form })
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockResolvedValue(answer({ version: 2 }))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setRows({ equipment: [{ row_number: "1", item: "Crane" }, { row_number: "1", item: "Truck" }] })

    expect(await store().save()).toBeNull()
    expect(saveAppQuote).not.toHaveBeenCalled()
    expect(store().base).toBe(1)

    preview().setCell("equipment", 1, "row_number", "2")
    await store().save()
    expect(saveAppQuote).toHaveBeenCalledOnce()
    expect(vi.mocked(saveAppQuote).mock.calls[0][2].values.equipment).toEqual([
      { row_number: "1", item: "Crane" }, { row_number: "2", item: "Truck" },
    ])
    expect(store().base).toBe(2)
  })

  it("saves a quote unpriced when its price is for other values, and says when the server's price moved", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockResolvedValue(answer({ version: 2, priced_release: null }, { moved: true }))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")

    await store().save()

    expect(vi.mocked(saveAppQuote).mock.calls[0][2]).toMatchObject({ shown: null, shown_charge: null })
    expect(store()).toMatchObject({ moved: true, savedAt: null })
  })

  it("works a cancellation's charge out as it opens, and saves it with what the sheets show it charging", async () => {
    const values = { ...VALUES, transaction_details: [{ transaction_type: "cancellation" }] }
    const charge = charging(-40, "cancellation")
    vi.mocked(openAppQuote).mockResolvedValue(answer(changeQuote({}, "cancellation"), { values, charge: null }))
    vi.mocked(saveAppQuote).mockResolvedValue(answer(changeQuote({ version: 2 }, "cancellation"), { values, charge }))
    useWorkbenchPricingStore.setState({ quotePricer: vi.fn<QuotePricer>(() => Promise.resolve({ tables: {}, sample: {}, rows_held: {}, charge })) })
    await store().openQuote("ABC-1", 2, "edit")
    expect(store().savedAt).toBeNull()

    await store().save()

    expect(vi.mocked(saveAppQuote).mock.calls[0][2]).toMatchObject({ shown: {}, shown_charge: { premium_charged: -40, total_charged: -40 } })
    expect(store().savedAt).toEqual({ tables: {}, rows_held: {}, charge })
    expect(preview().price).toMatchObject({ tables: {}, charge })
  })

  it.each([
    ["keeps what an MTA would charge on the other rates through a save, which prices none but its own", false, { rates_basis: "Effective date", total: 75, why: null }],
    ["lets what the other rates came to go when the price moved as it was saved", true, null],
  ])("%s", async (_what, moved, kept) => {
    const values = { ...VALUES, transaction_details: [{ transaction_type: "mta", rates_basis: "Inception" }] }
    const other = { rates_basis: "Effective date" as const, total: 75, why: null }
    vi.mocked(openAppQuote).mockResolvedValue(answer(changeQuote({ priced_release: null }), { values, charge: null }))
    vi.mocked(saveAppQuote).mockResolvedValue(answer(changeQuote({ version: 2 }), { values, charge: charging(60, "mta"), moved }))
    useWorkbenchPricingStore.setState({ quotePricer: vi.fn<QuotePricer>(() => Promise.resolve({ tables: TABLES, sample: {}, rows_held: {}, charge: charging(60, "mta", { other }) })) })
    await store().openQuote("ABC-1", 2, "edit")

    await store().save()

    expect(preview().price?.charge).toMatchObject({ total: 60, other: kept })
  })

  it("leaves values typed during a save on the sheets, unsaved", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    let release_: (value: WorkbenchAppQuoteResponse) => void = () => {}
    vi.mocked(saveAppQuote).mockReturnValue(new Promise((resolve) => (release_ = resolve)))
    await store().openQuote("Q-000001", 1, "edit")

    const saving = store().save()
    await vi.waitFor(() => expect(saveAppQuote).toHaveBeenCalled())
    preview().setCell("policy", 0, "state", "CA")
    release_(answer({ version: 2 }))
    await saving

    expect(preview().quote.policy[0].state).toBe("CA")
    expect(store().baseline).not.toBe(valuesKey(preview().quote))
    // What was typed during the save is kept in this browser over the version it saved.
    expect(readDraft(KEY)).toMatchObject({ values: typed("CA"), version: 2 })
  })

  it("keeps what was typed into what the sheets hide through a save, which the store keeps nothing of", async () => {
    form = sectionedForm()
    useAppStore.setState({ form })
    useWorkbenchFormStore.setState({ form })
    const equipment = [{ item: "Crane", value: "10" }, { item: "Truck", value: "20" }]
    vi.mocked(openAppQuote).mockResolvedValue(answer({}, { values: { policy: [{ state: "NY", cover: true, year: "1990" }], equipment } }))
    await store().openQuote("Q-000001", 1, "edit")

    // Unticked, the cover hides the year and the equipment, which the store saves blank.
    preview().setCell("policy", 0, "cover", "")
    vi.mocked(saveAppQuote).mockResolvedValue(answer({ version: 2 }, { values: { policy: [{ state: "NY" }] } }))
    await store().save()

    expect(preview().quote).toEqual({ policy: [{ state: "NY", year: "1990" }], equipment })
    expect(store().baseline).toBe(valuesKey(preview().quote))
    preview().setCell("policy", 0, "cover", true)
    expect(preview().quote).toEqual({ policy: [{ state: "NY", cover: true, year: "1990" }], equipment })
  })

  it("saves once the quote's pricing settles, keeping the price it settles on", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockResolvedValue(answer({ version: 2 }))
    const tables = { premiums: [{ item: "Crane", premium: 9 }] }
    useWorkbenchPricingStore.setState({ quotePricer: vi.fn<QuotePricer>(() => Promise.resolve({ tables, sample: {}, rows_held: {}, charge: charging(9) })) })
    await store().openQuote("Q-000001", 1, "edit")

    // Typed and saved at once: the save waits for the pricing the typing asked for.
    preview().setCell("policy", 0, "state", "CA")
    await store().save()

    expect(saveAppQuote).toHaveBeenCalledWith("Q-000001", 1, expect.objectContaining({ values: typed("CA"), shown: tables }), 1, expect.anything())
  })

  it("opens a quote that may change, priced on another release, to be priced again on this one", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ priced_release: "rel-0" }))
    const tables = { premiums: [{ item: "Crane", premium: 130 }] }
    const quotePricer = vi.fn<QuotePricer>(() => Promise.resolve({ tables, sample: {}, rows_held: {}, charge: charging(9) }))
    useWorkbenchPricingStore.setState({ quotePricer })

    await store().openQuote("Q-000001", 1, "edit")
    expect(preview().price).toBeNull()
    await preview().settle()

    expect(quotePricer).toHaveBeenCalledWith(form, VALUES)
    expect(preview().price).toMatchObject({ tables, basis: basisOf(form, VALUES) })
  })

  it("reads a save over a quote moved on into an offer, keeping the values", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockRejectedValue(stale())
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")

    expect(await store().save()).toBeNull()

    expect(store().conflict).toEqual({ message: "Q-000001/1 has changed since you opened it: jo saved it at 10:05 UTC on 12 Oct 2026.", quote: expect.objectContaining({ version: 2 }) })
    expect(preview().quote.policy[0].state).toBe("CA")
  })

  it("reads a page drawn for another release as one to reload", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockRejectedValue(new ApiError("HTTP 409", 409, "This page was drawn for another release of the app: reload it to save on this one."))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")

    await store().save()

    expect(useAppStore.getState().releaseChanged).toBe(true)
  })

  it("names each value a save was refused for as not of its column's type, and lets the write go, nothing of it written", async () => {
    const refused = new ApiError("HTTP 422", 422, "refused", {}, {
      message: "These values are not of their columns' types, so the quote was not saved: policy, Year; equipment row 2, Value.",
      error_code: "quote_values_invalid",
      cells: [
        { table: "policy", row: null, column: "Year" },
        { table: "equipment", row: 2, column: "Value" },
      ],
    })
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockRejectedValueOnce(refused).mockResolvedValue(answer({ version: 2 }))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "year", "abc")

    expect(await store().save()).toBeNull()

    expect(store()).toMatchObject({ refusal: { of: "save", places: ["policy, Year", "equipment row 2, Value"] }, error: null, pending: null })
    // Saved again, it is a write of its own, and the refusal goes.
    await store().save()
    const [first, second] = vi.mocked(saveAppQuote).mock.calls.map((call) => call[2].operation)
    expect(second).not.toBe(first)
    expect(store().refusal).toBeNull()
  })

  it("keeps a save's operation key after a lost answer or a server failure, and lets it go on a refusal", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote)
      .mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
      .mockRejectedValueOnce(new ApiError("HTTP 504", 504, "Gateway timeout"))
      .mockRejectedValueOnce(new ApiError("HTTP 422", 422, "No"))
      .mockResolvedValue(answer({ version: 2 }))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")

    await store().save()
    expect(store().error).toContain("Haute's server could not be reached.")
    await store().save()
    await store().save()
    await store().save()

    const keys = vi.mocked(saveAppQuote).mock.calls.map((call) => call[2].operation)
    expect(keys[1]).toBe(keys[0])
    expect(keys[2]).toBe(keys[0])
    expect(keys[3]).not.toBe(keys[2])
  })

  it("repeats a save whose answer was lost before saving what was typed since, each written once", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote)
      .mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
      .mockResolvedValueOnce(answer({ version: 2 }, { values: typed("CA") }))
      .mockResolvedValueOnce(answer({ version: 3 }, { values: typed("TX") }))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")
    await store().save()
    preview().setCell("policy", 0, "state", "TX")

    await store().save()

    const calls = vi.mocked(saveAppQuote).mock.calls
    // The lost save sent again exactly, then the values typed since over the version it wrote.
    expect(calls[1]).toEqual(calls[0])
    expect([calls[2][2].values, calls[2][3]]).toEqual([typed("TX"), 2])
    expect(calls[2][2].operation).not.toBe(calls[0][2].operation)
    expect(store()).toMatchObject({ pending: null, base: 3 })
    expect(preview().quote).toEqual(typed("TX"))
  })

  it("lets a lost save go when sent again and refused, and saves what is on the sheets", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote)
      .mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
      .mockRejectedValueOnce(new ApiError("HTTP 422", 422, "No"))
      .mockResolvedValueOnce(answer({ version: 2 }))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")
    await store().save()
    preview().setCell("policy", 0, "state", "TX")

    await store().save()

    const calls = vi.mocked(saveAppQuote).mock.calls
    expect(calls).toHaveLength(3)
    // It never landed, so the values are saved over the version they were edited over.
    expect([calls[2][2].values, calls[2][3]]).toEqual([typed("TX"), 1])
    expect(calls[2][2].operation).not.toBe(calls[0][2].operation)
    expect(store()).toMatchObject({ pending: null, error: null })
  })

  it("lets a lost save go as done when sent again it had landed and the quote moved on since, offering the newest", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch"))).mockRejectedValueOnce(superseded()).mockResolvedValue(answer({ version: 4 }))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")
    await store().save()
    expect(store().pending).not.toBeNull()

    // Nothing typed since: the save sent again is the one held, exactly.
    expect(await store().save()).toBeNull()

    const calls = vi.mocked(saveAppQuote).mock.calls
    expect(calls[1]).toEqual(calls[0])
    expect(store()).toMatchObject({ pending: null, conflict: { message: SUPERSEDED, quote: null } })
    expect(readDraft(KEY)?.pending).toBeNull()
    // Done, it is never sent again: the next save is a write of its own.
    await store().save()
    const keys = vi.mocked(saveAppQuote).mock.calls.map((call) => call[2].operation)
    expect(keys).toHaveLength(3)
    expect(keys[2]).not.toBe(keys[0])
  })

  it("saves nothing typed since over the version a superseded save moved the quote on from, keeping it on the sheets", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch"))).mockRejectedValueOnce(superseded())
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")
    await store().save()
    preview().setCell("policy", 0, "state", "TX")

    expect(await store().save()).toBeNull()

    const calls = vi.mocked(saveAppQuote).mock.calls
    expect(calls).toHaveLength(2)
    expect(calls[1]).toEqual(calls[0])
    expect(store()).toMatchObject({ pending: null, conflict: { message: SUPERSEDED } })
    expect(preview().quote).toEqual(typed("TX"))
    expect(readDraft(KEY)).toMatchObject({ values: typed("TX"), pending: null })
  })

  it("lets a save held from an earlier visit go as done when it landed under a version since moved past, and saves what is typed over the version opened", async () => {
    const held: PendingWrite = {
      basis: "held",
      write: { kind: "save", reference: "Q-000001", option: 1, version: 1, body: { operation: "save-held-0001", form_revision: "rev-9", release: "rel-1", values: typed("CA"), shown: null, shown_charge: null } },
    }
    writeDraft(KEY, { values: typed("CA"), version: 1, places: {}, keptAt: "2026-10-12T10:00:00Z", pending: held })
    vi.mocked(openAppQuote).mockResolvedValue(answer({ version: 3 }))
    vi.mocked(saveAppQuote).mockRejectedValueOnce(superseded()).mockResolvedValueOnce(answer({ version: 4 }, { values: typed("TX") }))
    await store().openQuote("Q-000001", 1, "edit")
    expect(store().recovered?.pending).toEqual(held)
    preview().setCell("policy", 0, "state", "TX")

    await store().save()

    const calls = vi.mocked(saveAppQuote).mock.calls
    expect(calls[0].slice(0, 4)).toEqual(["Q-000001", 1, held.write.body, 1])
    expect([calls[1][2].values, calls[1][3]]).toEqual([typed("TX"), 3])
    expect(calls[1][2].operation).not.toBe("save-held-0001")
    expect(store()).toMatchObject({ pending: null, conflict: null, base: 4 })
  })

  it("saves nothing while nothing is typed", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ priced_release: null }, { values: {} }))
    await store().openQuote("Q-000001", 1, "edit")

    expect(await store().save()).toBeNull()

    expect(saveAppQuote).not.toHaveBeenCalled()
  })

  it("keeps a save held after a lost answer through a note, and lets it go once a change moves the version on", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
    vi.mocked(changeAppQuote).mockResolvedValueOnce(changed({ note: "Call the broker" })).mockResolvedValueOnce(changed({ version: 2, archived: true }))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")
    await store().save()

    // A note moves no version: the save it named version 1 over may still have landed.
    await store().change("note", { note: "Call the broker" })
    expect(store().pending).not.toBeNull()
    await store().change("archive", {})

    // It named version 1, which the change moved on from: it never landed, and never will.
    expect(store().pending).toBeNull()
  })

  it("makes no change while a save is being made, and no save while a change is", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    let saving_: (value: WorkbenchAppQuoteResponse) => void = () => {}
    vi.mocked(saveAppQuote).mockReturnValue(new Promise((resolve) => (saving_ = resolve)))
    let changing_: (value: WorkbenchAppQuoteChangeResponse) => void = () => {}
    vi.mocked(changeAppQuote).mockReturnValue(new Promise((resolve) => (changing_ = resolve)))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")

    const saving = store().save()
    expect(await store().change("archive", {})).toBeNull()
    expect(changeAppQuote).not.toHaveBeenCalled()
    saving_(answer({ version: 2 }, { values: typed("CA") }))
    await saving

    const changing = store().change("archive", {})
    preview().setCell("policy", 0, "state", "TX")
    expect(await store().save()).toBeNull()
    expect(saveAppQuote).toHaveBeenCalledTimes(1)
    changing_(changed({ version: 3, archived: true }))
    await changing
  })

  it("keeps what is typed before a change that holds the quote read only, its sheets taking nothing until it is answered", async () => {
    let archiving: (value: WorkbenchAppQuoteChangeResponse) => void = () => {}
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(changeAppQuote).mockReturnValue(new Promise((resolve) => (archiving = resolve)))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")

    const change = store().change("archive", {})
    preview().setCell("policy", 0, "year", "2028")
    archiving(changed({ version: 2, archived: true, archived_at: "2026-10-12T11:00:00+00:00" }))
    await change

    expect(preview()).toMatchObject({ readOnly: true, quote: typed("CA") })
    expect(readDraft(KEY)?.values).toEqual(typed("CA"))
  })

  it("takes typing again once a change of its stage is refused, and all along while its note is saved", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    let answers: { note: () => void; final: () => void } = { note: () => {}, final: () => {} }
    vi.mocked(changeAppQuote)
      .mockReturnValueOnce(new Promise((resolve) => (answers = { ...answers, note: () => resolve(changed({ note: "Call the broker" })) })))
      .mockReturnValueOnce(new Promise((_, reject) => (answers = { ...answers, final: () => reject(new ApiError("HTTP 500", 500, "down")) })))
    await store().openQuote("Q-000001", 1, "edit")

    const noting = store().change("note", { note: "Call the broker" })
    expect(preview().readOnly).toBe(false)
    answers.note()
    await noting
    const finalling = store().change("final", {})
    expect(preview().readOnly).toBe(true)
    answers.final()
    await finalling

    expect(preview().readOnly).toBe(false)
  })

  it("offers back what was kept of a quote archived with typing once it is restored, and keeps it", async () => {
    const archived = { version: 2, archived: true, archived_at: "2026-10-12T11:00:00+00:00" }
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer()).mockResolvedValueOnce(answer(archived))
    vi.mocked(changeAppQuote).mockResolvedValueOnce(changed(archived)).mockResolvedValueOnce(changed({ version: 3 }))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")
    await store().change("archive", {})
    store().close()

    await store().openQuote("Q-000001", 1, "edit")
    expect(store().recovered).toBeNull()
    await store().change("restore", {})
    expect(store().recovered?.values).toEqual(typed("CA"))
    store().close()

    expect(readDraft(KEY)?.values).toEqual(typed("CA"))
  })

  it("keeps nothing and saves nothing while a quote is being opened, the quote before off the sheets", async () => {
    const kept = draftKey("motor", "ana@example.com", "Q-000002/1")
    writeDraft(kept, { values: typed("CA"), version: 1, places: {}, keptAt: "2026-10-12T10:00:00Z", pending: null })
    let reading: (value: WorkbenchAppQuoteResponse) => void = () => {}
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer()).mockReturnValueOnce(new Promise((resolve) => (reading = resolve)))
    await store().openQuote("Q-000001", 1, "edit")

    const opening = store().openQuote("Q-000002", 1, "edit")
    expect(preview()).toMatchObject({ quote: {}, readOnly: true })
    expect(store().keepDraft()).toBe(true)
    expect(await store().save()).toBeNull()
    reading(answer({ reference: "Q-000002" }))
    await opening

    expect(readDraft(kept)?.values).toEqual(typed("CA"))
    expect(createAppQuote).not.toHaveBeenCalled()
  })

  it("drops a save's answer once the quote is left, keeping what was typed", async () => {
    let saving_: (value: WorkbenchAppQuoteResponse) => void = () => {}
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockReturnValue(new Promise((resolve) => (saving_ = resolve)))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")
    const saving = store().save()
    await vi.waitFor(() => expect(saveAppQuote).toHaveBeenCalled())
    preview().setCell("policy", 0, "year", "2027")

    store().close()
    saving_(answer({ version: 2 }))

    expect(await saving).toBeNull()
    expect(store()).toMatchObject({ status: "idle", quote: null })
    expect(readDraft(KEY)?.values).toEqual({ policy: [{ state: "CA", year: "2027" }] })
  })

  it("keeps the record of a save with no answer yet when an earlier one of the same values is answered last", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    let earlier: (value: WorkbenchAppQuoteResponse) => void = () => {}
    const landed = answer({ version: 2, priced_release: null }, { values: typed("CA") })
    vi.mocked(saveAppQuote).mockReturnValueOnce(new Promise((resolve) => (earlier = resolve)))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")
    const first = store().save()
    await vi.waitFor(() => expect(saveAppQuote).toHaveBeenCalledTimes(1))

    // Opened again before its answer, the save is sent again as it was and answered.
    await store().openQuote("Q-000001", 1, "edit")
    store().restoreDraft()
    vi.mocked(saveAppQuote).mockResolvedValueOnce(landed)
    await store().save()
    expect(vi.mocked(saveAppQuote).mock.calls[1][2].operation).toBe(vi.mocked(saveAppQuote).mock.calls[0][2].operation)
    // The same values, priced now, are saved, and no answer comes.
    useWorkbenchPreviewStore.setState({ price: { tables: TABLES, charge: charging(120), basis: basisOf(form, preview().quote) } as never })
    vi.mocked(saveAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
    await store().save()
    const { operation } = vi.mocked(saveAppQuote).mock.calls[2][2]
    expect(readDraft(KEY)?.pending?.write.body.operation).toBe(operation)

    earlier(landed)
    expect(await first).toBeNull()

    expect(readDraft(KEY)?.pending?.write.body.operation).toBe(operation)
    // So a reload repeats it.
    vi.mocked(openAppQuote).mockResolvedValue(landed)
    await store().openQuote("Q-000001", 1, "edit")
    expect(store().recovered?.pending?.write.body.operation).toBe(operation)
  })

  it("offers back values this browser kept, restores them or discards them", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    writeDraft(KEY, { values: typed("CA"), version: 1, places: {}, keptAt: "2026-10-12T10:00:00Z", pending: null })
    await store().openQuote("Q-000001", 1, "edit")
    expect(openDraftKey(store())).toBe(KEY)
    expect(store().recovered?.values).toEqual(typed("CA"))
    const opened = preview().opened

    store().restoreDraft()
    expect(preview().quote).toEqual(typed("CA"))
    expect(preview().opened).toBe(opened)

    await store().openQuote("Q-000001", 1, "edit")
    expect(preview().opened).toBeGreaterThan(opened)
    store().discardDraft()
    expect(readDraft(KEY)).toBeNull()
    expect(store().recovered).toBeNull()
  })

  it("keeps each quote's draft apart by its reference, case included, and option", async () => {
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer({ reference: "abc-1" })).mockResolvedValueOnce(answer({ reference: "ABC-1", option: 2 }))
    await store().openQuote("abc-1", 1, "edit")
    expect(openDraftKey(store())).toBe(draftKey("motor", "ana@example.com", "abc-1/1"))
    await store().openQuote("ABC-1", 2, "edit")
    expect(openDraftKey(store())).toBe(draftKey("motor", "ana@example.com", "ABC-1/2"))
  })

  it("offers back no draft on a quote that may not change, and puts back only what fits the sheets", async () => {
    const kept = { policy: [{ state: "CA", gone: "x" }], removed: [{ c: "1" }], quote_details: [{ stage: "final", insured: "Acme" }] }
    writeDraft(KEY, { values: kept, version: 1, places: {}, keptAt: "2026-10-12T10:00:00Z", pending: null })
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer({ stage: "final" }))
    await store().openQuote("Q-000001", 1, "edit")
    expect(store().recovered).toBeNull()
    // Offered while it could change, then held read only, it is not put back.
    useOpenQuoteStore.setState({ recovered: { values: kept, version: 1, places: {}, keptAt: "2026-10-12T10:00:00Z", pending: null } })
    store().restoreDraft()
    expect(preview().quote).toEqual(VALUES)
    expect(preview().readOnly).toBe(true)

    // The details the app sets as the quote holds them now, not as they were kept.
    const details = { quote_reference: "Q-000001", stage: "draft" }
    const sheets = { ...form, schema: { tables: [detailsTable(), ...form.schema.tables] } }
    useAppStore.setState({ form: sheets })
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer({}, { values: { ...VALUES, quote_details: [details] } }))
    await store().openQuote("Q-000001", 1, "edit")
    store().restoreDraft()
    expect(preview().quote).toEqual({ policy: [{ state: "CA" }], quote_details: [{ insured: "Acme", ...details }] })
  })

  it("names what a restored draft holds that has no place on the sheets, as the sheets it was typed on named it", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    const values = { policy: [{ state: "CA", gone: "x" }], removed: [{ c: "1" }] }
    const places = { "policy:state": "policy.state", "policy:gone": "policy.cover", "removed:c": "extras.note" }
    writeDraft(KEY, { values, version: 1, places, keptAt: "2026-10-12T10:00:00Z", pending: null })
    await store().openQuote("Q-000001", 1, "edit")

    store().restoreDraft()

    expect(preview().quote).toEqual(typed("CA"))
    expect(store().dropped).toEqual(["policy.cover", "extras.note"])
  })

  it("keeps where each value typed sits on the sheets with the draft", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")

    expect(store().keepDraft()).toBe(true)

    expect(Object.keys(readDraft(KEY)?.places ?? {})).toContain("policy:state")
  })

  it("offers back no draft already on the sheet, as after an archive and a restore with the typing still there", async () => {
    const archived = { version: 2, archived: true, archived_at: "2026-10-12T11:00:00+00:00" }
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer())
    vi.mocked(changeAppQuote).mockResolvedValueOnce(changed(archived)).mockResolvedValueOnce(changed({ version: 3 }))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")
    store().keepDraft()

    await store().change("archive", {})
    await store().change("restore", {})

    expect(preview().quote.policy?.[0].state).toBe("CA")
    expect(store().recovered).toBeNull()
  })

  it("does not offer back a draft the same as what is saved", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    writeDraft(KEY, { values: VALUES, version: 1, places: {}, keptAt: "2026-10-12T10:00:00Z", pending: null })

    await store().openQuote("Q-000001", 1, "edit")

    expect(store().recovered).toBeNull()
  })

  it("changes the quote over the version it moved to, holding it read only as the change leaves it", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(changeAppQuote)
      .mockResolvedValueOnce(changed({ stage: "final", final_by: "ana@example.com", final_at: "2026-10-12T10:00:00+00:00", version: 2 }))
      .mockResolvedValueOnce(changed({ version: 3 }))
    await store().openQuote("Q-000001", 1, "edit")

    await store().change("final", {})
    expect(preview().readOnly).toBe(true)
    expect(store().base).toBe(2)
    await store().change("reopen", { reason: "Broker" })

    expect(preview().readOnly).toBe(false)
    expect(vi.mocked(changeAppQuote).mock.calls).toEqual([
      ["Q-000001", 1, "final", 1, {}],
      ["Q-000001", 1, "reopen", 2, { reason: "Broker" }],
    ])
    // A draft again, its values edited over the version the amendment moved it to.
    expect([store().quote?.stage, store().base, store().baseline]).toEqual(["draft", 3, valuesKey(VALUES)])
  })

  it("lets nobody untick a quote made with Renew, and anybody one that was not", async () => {
    const values = { ...VALUES, quote_details: [{ insured: "Acme", is_renewal: true }] }
    const unticked = async (renewed_from_reference: string | null) => {
      vi.mocked(openAppQuote).mockResolvedValue(answer({ renewed_from_reference }, { values }))
      await store().openQuote("Q-000001", 1, "edit")
      preview().setCell("quote_details", 0, "is_renewal", false)
      return preview().quote.quote_details[0].is_renewal !== true
    }

    expect([await unticked("OLD-7"), preview().renews]).toEqual([false, true])
    preview().setCell("quote_details", 0, "insured", "Acme Ltd")
    expect(preview().quote.quote_details[0].insured).toBe("Acme Ltd")

    store().close()
    expect([await unticked(null), preview().renews]).toEqual([true, false])
  })

  it("lets an MTA at quote change, and actions and undoes it under keys of their own", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer(changeQuote({ version: 4 })))
    vi.mocked(changeAppQuoteOnce)
      .mockResolvedValueOnce({ quote: changeQuote({ stage: "actioned", current_option: 2, version: 5 }) })
      .mockResolvedValueOnce({ quote: changeQuote({ version: 6 }) })
    await store().openQuote("ABC-1", 2, "edit")
    expect([readOnlyReason(store()), preview().readOnly]).toEqual([null, false])

    await store().change("action", {})
    expect([readOnlyReason(store()), preview().readOnly]).toEqual(["actioned", true])
    await store().change("undo", { reason: "A slip" })

    expect([readOnlyReason(store()), preview().readOnly]).toEqual([null, false])
    const calls = vi.mocked(changeAppQuoteOnce).mock.calls
    expect(calls.map((call) => call.slice(0, 5))).toEqual([
      ["ABC-1", 2, "action", 4, {}],
      ["ABC-1", 2, "undo", 5, { reason: "A slip" }],
    ])
    expect(calls[0][5]).not.toBe(calls[1][5])
  })

  it("binds and undoes over the version open, each under a key of its own", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "final" }))
    vi.mocked(changeAppQuoteOnce)
      .mockResolvedValueOnce(changed({ stage: "bound", version: 2 }))
      .mockResolvedValueOnce(changed({ stage: "final", version: 3 }))
    await store().openQuote("Q-000001", 1, "edit")

    await store().change("bind", {})
    expect(readOnlyReason(store())).toBe("bound")
    await store().change("undo", { reason: "A slip" })

    expect(readOnlyReason(store())).toBe("final")
    const calls = vi.mocked(changeAppQuoteOnce).mock.calls
    expect(calls.map((call) => call.slice(0, 5))).toEqual([
      ["Q-000001", 1, "bind", 1, {}],
      ["Q-000001", 1, "undo", 2, { reason: "A slip" }],
    ])
    expect(calls[0][5]).not.toBe(calls[1][5])
    expect(changeAppQuote).not.toHaveBeenCalled()
  })

  it("sends a bind again under its key after a lost answer, and a different change under a new one", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "bound", version: 2 }))
    vi.mocked(changeAppQuoteOnce)
      .mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
      .mockRejectedValueOnce(new ApiError("HTTP 504", 504, "Gateway timeout"))
      .mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
      .mockResolvedValue(changed({ stage: "final", version: 3 }))
    await store().openQuote("Q-000001", 1, "edit")

    await store().change("undo", { reason: "A slip" })
    expect(store().error).toContain("Haute's server could not be reached.")
    await store().change("undo", { reason: "A slip" })
    // Another reason is another change: the one held is let go, not sent in its place.
    await store().change("undo", { reason: "The wrong option" })
    await store().change("undo", { reason: "The wrong option" })

    const calls = vi.mocked(changeAppQuoteOnce).mock.calls
    const keys = calls.map((call) => call[5])
    expect(keys[1]).toBe(keys[0])
    expect(keys[2]).not.toBe(keys[1])
    expect(keys[3]).toBe(keys[2])
    expect(calls.map((call) => call[4])).toEqual([{ reason: "A slip" }, { reason: "A slip" }, { reason: "The wrong option" }, { reason: "The wrong option" }])
    expect(store().quote?.stage).toBe("final")
  })

  it("keeps a bind's key though another quote's is answered while it is out", async () => {
    vi.mocked(openAppQuote).mockImplementation(async (reference) => answer({ reference, stage: "final" }))
    let landed!: (made: WorkbenchAppQuoteChangeResponse) => void
    vi.mocked(changeAppQuoteOnce)
      .mockReturnValueOnce(new Promise((resolve) => { landed = resolve }))
      .mockImplementationOnce(async () => {
        // The first quote's answer comes while the second's is out, and the second's is lost.
        landed(changed({ reference: "Q-000001", stage: "bound", version: 2 }))
        await new Promise((resolve) => setTimeout(resolve))
        throw new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch"))
      })
      .mockResolvedValue(changed({ reference: "Q-000002", stage: "bound", version: 2 }))
    await store().openQuote("Q-000001", 1, "edit")
    const first = store().change("bind", {})
    await store().openQuote("Q-000002", 1, "edit")

    await store().change("bind", {})
    await first
    await store().change("bind", {})

    const calls = vi.mocked(changeAppQuoteOnce).mock.calls
    expect(calls.map((call) => call[0])).toEqual(["Q-000001", "Q-000002", "Q-000002"])
    expect(calls[2][5]).toBe(calls[1][5])
    expect(calls[1][5]).not.toBe(calls[0][5])
    expect(store().quote).toMatchObject({ reference: "Q-000002", stage: "bound" })
  })

  it("says each check Mark final was refused for, the quote left as it was", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(changeAppQuote).mockRejectedValue(
      new ApiError("HTTP 409", 409, "not ready", {}, {
        message: "Q-000001/1 cannot be marked final yet: policy.Drivers needs a value; equipment row 3.Value must be at least 1.",
        error_code: "quote_not_ready",
        failing: ["policy.Drivers needs a value", "equipment row 3.Value must be at least 1"],
      }),
    )
    await store().openQuote("Q-000001", 1, "edit")

    expect(await store().change("final", {})).toBeNull()

    expect(store()).toMatchObject({ refusal: { of: "final", places: ["policy.Drivers needs a value", "equipment row 3.Value must be at least 1"] }, error: null, base: 1 })
    expect(store().quote?.stage).toBe("draft")
    store().dismiss("refusal")
    expect(store().refusal).toBeNull()
  })

  it("takes the details a change set onto the sheets from the quote it answers, and edits over its version, nothing new to save", async () => {
    const sheets = { ...form, schema: { tables: [detailsTable(), ...form.schema.tables] } }
    useAppStore.setState({ form: sheets })
    useWorkbenchFormStore.setState({ form: sheets })
    const saved = { quote_reference: "Q-000001", quote_option: "1", stage: "draft", assignee: "ana@example.com", insured: "Acme" }
    vi.mocked(openAppQuote).mockResolvedValue(answer({}, { values: { ...VALUES, quote_details: [saved] } }))
    vi.mocked(changeAppQuote).mockResolvedValue(
      changed({ version: 2, assignee: "jo@example.com", details: { quote_reference: "Q-000001", quote_option: 1, insured: "Acme", stage: "draft", assignee: "jo@example.com", archived: false } }),
    )
    await store().openQuote("Q-000001", 1, "edit")

    await store().change("assignee", { assignee: "jo@example.com" })

    expect(preview().quote).toEqual({ ...VALUES, quote_details: [{ ...saved, assignee: "jo@example.com" }] })
    expect(store()).toMatchObject({ base: 2, baseline: valuesKey(preview().quote) })
  })

  it("changes only the quote a change was asked about, leaving another opened by the answer alone", async () => {
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer()).mockResolvedValueOnce(answer({ reference: "Q-000002" }))
    await store().openQuote("Q-000001", 1, "edit")
    const asked = store().quote
    // While "Mark Q-000001/1 final?" was open, Back opened another quote at the same version.
    await store().openQuote("Q-000002", 1, "edit")

    expect(await store().change("final", {}, asked ?? undefined)).toBeNull()

    expect(changeAppQuote).not.toHaveBeenCalled()
    expect(store().error).toContain("Q-000001/1")
  })

  it("keeps a note from moving the version a save names, so a save over a colleague's is refused", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    // Jo saved meanwhile: the note's answer is the quote as it is now.
    vi.mocked(changeAppQuote).mockResolvedValue(changed({ version: 2, note: "Call the broker" }))
    vi.mocked(saveAppQuote).mockRejectedValue(stale())
    await store().openQuote("Q-000001", 1, "edit")

    await store().change("note", { note: "Call the broker" })
    preview().setCell("policy", 0, "state", "CA")
    await store().save()

    expect(store().quote?.note).toBe("Call the broker")
    expect(vi.mocked(saveAppQuote).mock.calls[0][3]).toBe(1)
    expect(store().conflict?.message).toContain("jo saved it")
  })

  it("drops a save's or a change's answer once another quote was opened, keeping that one", async () => {
    let saving: (value: WorkbenchAppQuoteResponse) => void = () => {}
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer()).mockResolvedValueOnce(answer({ reference: "Q-000002" }, { values: typed("TX") }))
    vi.mocked(saveAppQuote).mockReturnValue(new Promise((resolve) => (saving = resolve)))
    vi.mocked(changeAppQuote).mockResolvedValue(changed({ version: 2, assignee: "jo@example.com" }))
    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")
    writeDraft(KEY, { values: preview().quote, version: 1, places: {}, keptAt: "2026-10-12T10:00:00Z", pending: null })
    const saved = store().save()
    await vi.waitFor(() => expect(saveAppQuote).toHaveBeenCalled())
    const assigning = store().change("assignee", { assignee: "jo@example.com" })
    await store().openQuote("Q-000002", 1, "edit")

    saving(answer({ version: 2 }))
    expect(await saved).toBeNull()
    await assigning

    expect(store()).toMatchObject({ quote: expect.objectContaining({ reference: "Q-000002" }), base: 1, saving: false })
    expect(preview().quote).toEqual(typed("TX"))
    // The first quote's save landed: what this browser kept of it, as saved, is dropped.
    expect(readDraft(KEY)).toBeNull()
  })

  it("reads a change over a quote moved on into an offer", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(changeAppQuote).mockRejectedValue(stale())
    await store().openQuote("Q-000001", 1, "edit")

    expect(await store().change("archive", {})).toBeNull()
    expect(store().conflict?.quote?.version).toBe(2)
    store().dismiss("conflict")
    expect(store().conflict).toBeNull()
  })

  it("reads the activity while the history is open, and says when it could not", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(fetchAppQuoteActivity).mockResolvedValueOnce(activity(["created"])).mockRejectedValueOnce(new ApiError("HTTP 500", 500, "down"))
    await store().openQuote("Q-000001", 1, "edit")

    store().setHistoryOpen(true)
    await vi.waitFor(() => expect(store().activity).not.toBeNull())
    expect(fetchAppQuoteActivity).toHaveBeenCalledWith("Q-000001", 1)
    await store().loadActivity()
    expect(store().error).toContain("history could not be read")
  })

  it("shows the activity asked for last, whichever answers first", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    const answers: Array<(value: WorkbenchAppQuoteActivityResponse) => void> = []
    vi.mocked(fetchAppQuoteActivity).mockImplementation(() => new Promise((resolve) => { answers.push(resolve) }))
    await store().openQuote("Q-000001", 1, "edit")

    const before = store().loadActivity()
    const after = store().loadActivity()
    answers[1](activity(["created", "saved"]))
    await after
    answers[0](activity(["created"]))
    await before

    expect(store().activity?.entries.map((entry) => entry.action)).toEqual(["created", "saved"])
  })

  it("says nothing of an earlier activity read that fails after a later one answered", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    const settles: Array<{ resolve: (value: WorkbenchAppQuoteActivityResponse) => void; reject: (error: Error) => void }> = []
    vi.mocked(fetchAppQuoteActivity).mockImplementation(() => new Promise((resolve, reject) => { settles.push({ resolve, reject }) }))
    await store().openQuote("Q-000001", 1, "edit")

    const before = store().loadActivity()
    const after = store().loadActivity()
    settles[1].resolve(activity([]))
    await after
    settles[0].reject(new Error("down"))
    await before

    expect(store().activity).not.toBeNull()
    expect(store().error).toBeNull()
  })

  it("keeps the newest open when an earlier one answers last", async () => {
    let early: (value: WorkbenchAppQuoteResponse) => void = () => {}
    let earlyFail: (reason: unknown) => void = () => {}
    vi.mocked(openAppQuote)
      .mockReturnValueOnce(new Promise((resolve) => (early = resolve)))
      .mockReturnValueOnce(new Promise((_resolve, reject) => (earlyFail = reject)))
      .mockResolvedValueOnce(answer({ reference: "Q-000003" }))
    const first = store().openQuote("Q-000001", 1, "edit")
    const second = store().openQuote("Q-000002", 1, "edit")
    await store().openQuote("Q-000003", 1, "edit")
    early(answer())
    earlyFail(new ApiError("HTTP 404", 404, "gone"))
    await Promise.allSettled([first, second])

    expect(store()).toMatchObject({ status: "ready", quote: expect.objectContaining({ reference: "Q-000003" }) })
  })

  it("does nothing with no quote open, and nothing with no release read", async () => {
    expect(await store().change("archive", {})).toBeNull()
    store().restoreDraft()
    await store().loadActivity()
    useAppStore.setState({ release: null, form: null })
    expect(openDraftKey(store())).toBeNull()
    expect(changeAppQuote).not.toHaveBeenCalled()
    expect(openAppQuote).not.toHaveBeenCalled()
    expect(createAppQuote).not.toHaveBeenCalled()
    expect(fetchAppQuoteActivity).not.toHaveBeenCalled()
  })

  it("reads the activity again as an open quote is opened, saved and changed", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockResolvedValue(answer({ version: 2 }))
    vi.mocked(changeAppQuote).mockResolvedValue(changed({ version: 2, note: "x" }))
    vi.mocked(fetchAppQuoteActivity).mockResolvedValue(activity([]))
    useOpenQuoteStore.setState({ historyOpen: true })

    await store().openQuote("Q-000001", 1, "edit")
    preview().setCell("policy", 0, "state", "CA")
    await store().save()
    await store().change("note", { note: "x" })

    await vi.waitFor(() => expect(fetchAppQuoteActivity).toHaveBeenCalledTimes(3))
  })

  it("dismisses each notice", () => {
    useOpenQuoteStore.setState({ error: "e", moved: true, dropped: ["a.b"], conflict: { message: "m", quote: null }, refusal: { of: "save", places: ["a, b"] } })
    store().dismiss("error")
    store().dismiss("moved")
    store().dismiss("dropped")
    store().dismiss("conflict")
    store().dismiss("refusal")
    expect(store()).toMatchObject({ error: null, moved: false, dropped: [], conflict: null, refusal: null })
  })

  it("holds every quote read only for one who may only read quotes, and changes nothing", async () => {
    useAppStore.setState({ release: { ...release, can_edit: false, edit_role: "Quotes.Edit" } })
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    await store().openQuote("Q-000001", 1, "edit")

    expect(readOnlyReason(store())).toBe("reader")
    expect(preview().readOnly).toBe(true)
    expect(await store().save()).toBeNull()
    expect(await store().change("archive", {})).toBeNull()
    expect(preview().readOnly).toBe(true)
    expect(changeAppQuote).not.toHaveBeenCalled()
    expect(createAppQuote).not.toHaveBeenCalled()
  })

  it("leaves a quote opened since alone when an earlier opening's lease is refused late, and lets go of one taken late", async () => {
    const detail = { message: "jo is editing Q-000001/1.", error_code: "quote_being_edited", editor: "jo" }
    let refuse!: (error: unknown) => void
    vi.mocked(editAppQuote).mockReturnValueOnce(new Promise((_resolve, reject) => { refuse = reject }))
    vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "Q-000002" }))
    const first = useOpenQuoteStore.getState().openQuote("Q-000001", 1, "edit")
    await useOpenQuoteStore.getState().openQuote("Q-000002", 1, "edit")
    refuse(new ApiError("HTTP 409", 409, detail.message, { detail }, detail))
    await first

    expect(useOpenQuoteStore.getState().editedBy).toBeNull()
    expect(useWorkbenchPreviewStore.getState().readOnly).toBe(false)

    // Taken once another quote was opened, the earlier quote's lease is let go.
    let take!: (value: { editor: string; lease_seconds: number }) => void
    vi.mocked(editAppQuote).mockReturnValueOnce(new Promise((resolve) => { take = resolve }))
    const third = useOpenQuoteStore.getState().openQuote("Q-000003", 1, "edit")
    await useOpenQuoteStore.getState().openQuote("Q-000002", 1, "edit")
    take({ editor: "ana@example.com", lease_seconds: 180 })
    await third
    expect(vi.mocked(releaseAppQuote).mock.calls.map((call) => call.slice(0, 2))).toContainEqual(["Q-000003", 1])
  })
})

describe("the quote open's Export", () => {
  afterEach(() => {
    useOpenQuoteStore.setState({ quote: null })
    useWorkbenchPreviewStore.setState({ exporter: null })
  })

  it("runs on an MTA at quote only as it could be actioned, priced here with its checks passed, in date, and saved as it is typed", () => {
    useAppStore.setState({ release })
    const runs = (quote: WorkbenchAppQuote) => {
      useOpenQuoteStore.setState({ quote, baseline: valuesKey(VALUES) })
      return useWorkbenchPreviewStore.getState().exporter !== null
    }
    useWorkbenchPreviewStore.setState({ quote: VALUES })
    const ready = changeQuote()

    expect(runs(ready)).toBe(true)
    expect(runs(changeQuote({ out_of_date: "ABC-1/3 was actioned since" }))).toBe(false)
    expect(runs(changeQuote({ archived: true }))).toBe(false)
    expect(runs(changeQuote({ priced_release: "rel-0" }))).toBe(false)
    expect(runs(changeQuote({ priced_release: null }))).toBe(false)
    // Nothing prices a cancellation: it runs on what it was saved charging.
    expect(runs(changeQuote({}, "cancellation"))).toBe(true)
    expect(runs(changeQuote({ details: { ...ready.details, transaction_type: "cancellation", validation_passed: false } }, "cancellation"))).toBe(false)
    expect(runs(changeQuote({ details: { ...ready.details, validation_passed: false } }))).toBe(false)

    // What is typed is not what an Export would send, until it is saved.
    expect(runs(ready)).toBe(true)
    useWorkbenchPreviewStore.setState({ quote: { policy: [{ state: "CA" }] } })
    expect(useWorkbenchPreviewStore.getState().exporter).toBeNull()
    useOpenQuoteStore.setState({ baseline: valuesKey({ policy: [{ state: "CA" }] }) })
    expect(useWorkbenchPreviewStore.getState().exporter).not.toBeNull()
  })

  it("runs on the sheets while the quote open is final, bound, actioned or not taken up, and on none a draft or declined", () => {
    for (const stage of ["final", "bound", "actioned", "not_taken_up"] as const) {
      useOpenQuoteStore.setState({ quote: null })
      useOpenQuoteStore.setState({ quote: appQuote({ stage }) })
      expect(useWorkbenchPreviewStore.getState().exporter).not.toBeNull()
    }

    for (const stage of ["draft", "declined"] as const) {
      useOpenQuoteStore.setState({ quote: appQuote({ stage }) })
      expect(useWorkbenchPreviewStore.getState().exporter).toBeNull()
    }
    useOpenQuoteStore.setState({ quote: null })
    expect(useWorkbenchPreviewStore.getState().exporter).toBeNull()
  })
})
