/**
 * The open quote amended (specs/workbench, Amend): its sheets opened to it over the stored
 * rows, at the price it has, and priced as they are typed on; what it is sent as; one asked
 * about answered as it was sent; one
 * whose answer is lost sent again exactly, across a reload too; one overtaken, moved on or
 * refused; and what this browser keeps of one, apart from values typed to save, offered back
 * only over the contents it was typed over.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("../../api/app", () => ({
  changeAppQuote: vi.fn(),
  changeAppQuoteOnce: vi.fn(),
  editAppQuote: vi.fn(async () => ({ editor: "ana@example.com", lease_seconds: 180 })),
  amendAppQuote: vi.fn(),
  exportAppQuote: vi.fn(),
  fetchAppQuoteActivity: vi.fn(),
  openAppQuote: vi.fn(),
  openToAmend: vi.fn(),
  releaseAppQuote: vi.fn(async () => {}),
  saveAppQuote: vi.fn(),
}))

import { changeAppQuote, changeAppQuoteOnce, editAppQuote, amendAppQuote, openAppQuote, openToAmend, saveAppQuote } from "../../api/app"
import { renderHook } from "@testing-library/react"
import { ApiError } from "../../api/client"
import { ServerUnreachableError } from "../../api/transportErrors"
import type { PricedQuote } from "../../api/workbench"
import type { WorkbenchAppAmendmentCheck, WorkbenchAppQuote, WorkbenchAppQuoteAmending } from "../../api/types"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore, { type QuotePricer } from "../../stores/useWorkbenchPricingStore"
import { column, sheetForm, table } from "../../workbench/__tests__/fixtures"
import { useQuoteValues } from "../../workbench/useSheetValues"
import { amendmentKey, readAmendment, type AmendmentOutcome } from "../amending"
import { draftKey } from "../quoteValues"
import useAppStore from "../useAppStore"
import useOpenQuoteStore, { readOnlyReason } from "../useOpenQuoteStore"
import { answer, appQuote, changed, changeQuote, charging, release, TABLES } from "./fixtures"

const store = () => useOpenQuoteStore.getState()
const preview = () => useWorkbenchPreviewStore.getState()
const KEY = amendmentKey("motor", "ana@example.com", "Q-000001/1")
const kept = () => readAmendment(KEY)

const BOUND: Partial<WorkbenchAppQuote> = { stage: "bound", locked_by: "jo", version: 3, content_version: 2 }
const STORED = { policy: [{ state: "NY" }], equipment: [{ item: "Crane" }] }
const KEYED = { policy: [{ state: "NY" }], equipment: [{ $row: "1", item: "Crane" }] }
/** What the server answers as `quote` is opened to amend. */
const amending = (quote: Partial<WorkbenchAppQuote> = BOUND, leaves: string[] = []): WorkbenchAppQuoteAmending => ({ ...answer(quote, { values: KEYED }), leaves })
const bound = (quote: Partial<WorkbenchAppQuote> = BOUND) => answer(quote, { values: STORED })
const CHECK: WorkbenchAppAmendmentCheck = {
  charges: [{ table: "transaction_details", row: null, column: "full_term_premium", before: "120", after: "130", added: null, removed: null }],
  fails: [],
  problem: null,
  ways: ["change", "keep"],
  confirm: "asked",
}
/** A pricing of the app's, at `premium`. */
const at = (premium: number): PricedQuote => ({ tables: { ...TABLES, transaction_details: [{ full_term_premium: premium, fee: 0 }] }, sample: {}, rows_held: {}, charge: charging(premium) })
const refused = (error_code: string, extra: Record<string, unknown> = {}) => new ApiError("HTTP 409", 409, "no", { detail: {} }, { message: `Refused: ${error_code}.`, error_code, ...extra })

/** The bound quote open to edit, its sheets opened to an amendment of it. */
async function started(): Promise<void> {
  vi.mocked(openAppQuote).mockResolvedValue(bound())
  vi.mocked(openToAmend).mockResolvedValue(amending())
  await store().openQuote("Q-000001", 1, "edit")
  await store().startAmending()
}
/** As `started`, its state changed. */
async function typed(): Promise<void> {
  await started()
  preview().setCell("policy", 0, "state", "CA")
}
const sent = (call = 0) => vi.mocked(amendAppQuote).mock.calls[call][2]

describe("amending the open quote", () => {
  const quotePricer = vi.fn<QuotePricer>()
  beforeEach(() => {
    const form = sheetForm()
    useAppStore.setState({ release, form, revision: "rev-9", people: [], releaseChanged: false })
    useWorkbenchFormStore.setState({ form, status: "ready" })
    // The app prices Californian work at 130, and any other at what was agreed.
    quotePricer.mockImplementation(async (_, values) => at(values.policy[0].state === "CA" ? 130 : 120))
    useWorkbenchPricingStore.setState({ quotePricer })
    preview().open({}, null, true)
    store().close()
  })
  afterEach(async () => {
    store().close()
    useWorkbenchPricingStore.setState({ quotePricer: null })
    await preview().settle()
    vi.clearAllMocks()
    window.localStorage.clear()
  })

  it("opens the sheets over the stored rows at the price it has, and prices what is typed", async () => {
    await started()
    await preview().settle()

    expect(openToAmend).toHaveBeenCalledWith("Q-000001", 1)
    expect(readOnlyReason(store())).toBe("amending")
    expect(preview()).toMatchObject({ quote: KEYED, readOnly: false, price: { tables: TABLES } })
    expect(preview().exporter).toBeNull()
    expect(quotePricer).not.toHaveBeenCalled()

    preview().setCell("policy", 0, "state", "CA")
    await preview().settle()

    expect(preview().price?.charge?.premium.charged).toBe(130)
    expect(await store().save()).toBeNull()
    expect(await store().change("undo", { reason: "x" })).toBeNull()
    expect([vi.mocked(saveAppQuote).mock.calls, vi.mocked(changeAppQuoteOnce).mock.calls]).toEqual([[], []])
  })

  it("goes on showing the premium agreed while what is typed does not move it, though the rates have since", async () => {
    quotePricer.mockImplementation(async () => at(150))
    await typed()
    await preview().settle()

    expect(preview().price).toMatchObject({ tables: TABLES, charge: { premium: { charged: 120 } } })
    expect(quotePricer.mock.calls.map(([, values]) => values)).toEqual([{ ...KEYED, policy: [{ state: "CA" }] }, KEYED])
  })

  it("fails what is typed breaks, the premium agreed still shown", async () => {
    const form = sheetForm()
    form.schema.tables.push(table("checks", { outputs: [column("in_appetite", { type: "bool", validation: true })] }))
    useAppStore.setState({ form })
    useWorkbenchFormStore.setState({ form })
    const passing = (premium: number, held: boolean): PricedQuote => ({ ...at(premium), tables: { ...at(premium).tables, checks: [{ in_appetite: held }] } })
    vi.mocked(openToAmend).mockResolvedValue(amending())
    quotePricer.mockImplementation(async (_, values) => passing(150, values.policy[0].state === "NY"))
    vi.mocked(openAppQuote).mockResolvedValue(answer(BOUND, { values: STORED, tables: { ...TABLES, checks: [{ in_appetite: true }] } }))
    vi.mocked(openToAmend).mockResolvedValue({ ...amending(), tables: { ...TABLES, checks: [{ in_appetite: true }] } })
    await store().openQuote("Q-000001", 1, "edit")
    await store().startAmending()
    const passes = () => renderHook(() => useQuoteValues()).result.current.rows.quote_details[0].validation_passed
    expect(passes()).toBe(true)

    preview().setCell("policy", 0, "state", "CA")
    await preview().settle()

    expect(preview().price).toMatchObject({ charge: { premium: { charged: 120 } }, tables: { checks: [{ in_appetite: true }] } })
    expect(passes()).toBe(false)
  })

  it.each([
    ["a draft", answer()],
    ["one declined", answer({ stage: "declined" })],
    ["one a later version stands over", bound({ ...BOUND, current_option: 2, blocked_actions: { amend: "A later version stands" } })],
    ["a cancellation", answer(changeQuote({ stage: "actioned", current_option: 2 }, "cancellation"))],
    ["one archived", answer({ stage: "final", archived: true })],
  ])("does not open %s to one", async (_, opened) => {
    vi.mocked(openAppQuote).mockResolvedValue(opened)
    await store().openQuote("Q-000001", 1, "edit")
    await store().startAmending()
    expect(openToAmend).not.toHaveBeenCalled()
  })

  it("sends the sheets with their stored rows over the version opened, and shows the quote as it left it", async () => {
    await typed()
    vi.mocked(amendAppQuote).mockResolvedValue({ opened: answer({ ...BOUND, version: 4, content_version: 3 }, { values: { ...STORED, policy: [{ state: "CA" }] } }), check: null })

    const made = await store().applyAmendment()

    expect(sent()).toMatchObject({ version: 3, release: "rel-1", form_revision: "rev-9", values: { ...KEYED, policy: [{ state: "CA" }] } })
    expect(sent().answer).toBeUndefined()
    expect(made).toMatchObject({ amended: { version: 4 } })
    expect(readOnlyReason(store())).toBe("bound")
    expect(preview().quote).toEqual({ ...STORED, policy: [{ state: "CA" }] })
    expect(preview()).toMatchObject({ readOnly: true, ownPricer: null, price: { tables: TABLES } })
    expect(preview().exporter).not.toBeNull()
    expect(kept()).toBeNull()
  })

  it("names each row the sheets have no place for or show nothing of, as they open and as they are once it is made", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(bound())
    vi.mocked(openToAmend).mockResolvedValue({ ...amending(), dropped: ["equipment row 2 (Hoist)"], unshown: ["items row 2 (Leeds)"] })
    await store().openQuote("Q-000001", 1, "edit")
    await store().startAmending()
    expect(store().dropped).toEqual(["equipment row 2 (Hoist)", "items row 2 (Leeds)"])

    vi.mocked(amendAppQuote).mockResolvedValue({ opened: { ...bound({ ...BOUND, version: 4 }), unshown: ["items row 2 (Leeds)"] }, check: null })
    preview().setCell("policy", 0, "state", "CA")
    await store().applyAmendment()
    expect(store().dropped).toEqual(["items row 2 (Leeds)"])
  })

  it("sends nothing while nothing is changed", async () => {
    await started()
    expect(await store().applyAmendment()).toBeNull()
    expect(amendAppQuote).not.toHaveBeenCalled()
  })

  it("goes back to the sheets as typed when it is asked about, and answers for what was sent under a key of its own", async () => {
    await typed()
    vi.mocked(amendAppQuote).mockResolvedValueOnce({ opened: null, check: CHECK })

    const asked = (await store().applyAmendment()) as Extract<AmendmentOutcome, { check: unknown }>

    expect(asked.check).toEqual(CHECK)
    expect(preview()).toMatchObject({ readOnly: false, quote: { policy: [{ state: "CA" }] } })
    expect(kept()).toMatchObject({ pending: null, contents: 2 })

    vi.mocked(amendAppQuote).mockResolvedValueOnce({ opened: bound({ ...BOUND, version: 4 }), check: null })
    const given = { asked: "asked", way: "keep", reason: "Broker asked" } as const
    await store().applyAmendment({ sent: asked.sent, answer: given })

    const { operation, ...first } = sent(0)
    const { operation: second, ...answered } = sent(1)
    expect(answered).toEqual({ ...first, answer: given })
    expect(second).not.toBe(operation)
    expect(readOnlyReason(store())).toBe("bound")
  })

  it("sends no answer for sheets that are no longer what was asked about, saying so, and asks again of what they hold", async () => {
    await typed()
    vi.mocked(amendAppQuote).mockResolvedValueOnce({ opened: null, check: CHECK })
    const asked = (await store().applyAmendment()) as Extract<AmendmentOutcome, { check: unknown }>
    preview().setCell("policy", 0, "state", "TX")

    expect(await store().applyAmendment({ sent: asked.sent, answer: { asked: "asked", way: "keep", reason: "Broker asked" } })).toBeNull()

    expect(amendAppQuote).toHaveBeenCalledTimes(1)
    expect(store().error).toBe("What is on the sheets has changed since, so the amendment was not applied.")
    expect(preview()).toMatchObject({ readOnly: false, quote: { policy: [{ state: "TX" }] } })
    vi.mocked(amendAppQuote).mockResolvedValueOnce({ opened: null, check: CHECK })
    await store().applyAmendment()
    expect(sent(1)).toMatchObject({ values: { policy: [{ state: "TX" }] } })
    expect(sent(1).answer).toBeUndefined()
  })

  it("holds the sheets while its answer is lost, and sends it again exactly", async () => {
    await typed()
    vi.mocked(amendAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))

    expect(await store().applyAmendment()).toBeNull()

    expect(store().unanswered?.body).toEqual(sent(0))
    expect(preview().readOnly).toBe(true)
    preview().setCell("policy", 0, "state", "TX")
    store().stopAmending()
    expect(readOnlyReason(store())).toBe("amending")

    vi.mocked(amendAppQuote).mockResolvedValueOnce({ opened: bound({ ...BOUND, version: 4 }), check: null })
    await store().applyAmendment()
    expect(sent(1)).toEqual(sent(0))
    expect(store()).toMatchObject({ unanswered: null, amending: null })
  })

  it("offers one sent and not answered back after a reload, answered by what the first send did", async () => {
    await typed()
    vi.mocked(amendAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
    await store().applyAmendment()
    store().close()

    // It was made: the contents have moved on.
    vi.mocked(openAppQuote).mockResolvedValue(bound({ ...BOUND, version: 4, content_version: 3 }))
    await store().openQuote("Q-000001", 1, "edit")
    expect(store().offered?.pending?.body).toEqual(sent(0))
    await store().startAmending()
    expect(readOnlyReason(store())).toBe("bound")

    vi.mocked(amendAppQuote).mockResolvedValueOnce({ opened: bound({ ...BOUND, version: 4, content_version: 3 }), check: null })
    expect(await store().applyAmendment()).toMatchObject({ amended: { version: 4 } })
    expect(sent(1)).toEqual(sent(0))
    expect([store().offered, kept()]).toEqual([null, null])
  })

  it("puts one sent again after a reload and asked about on the sheets, to go back to", async () => {
    await typed()
    vi.mocked(amendAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch"))).mockResolvedValueOnce({ opened: null, check: CHECK })
    await store().applyAmendment()
    store().close()
    await store().openQuote("Q-000001", 1, "edit")

    expect(await store().applyAmendment()).toMatchObject({ check: CHECK })

    expect(store()).toMatchObject({ amending: { leaves: [] }, offered: null, unanswered: null })
    expect(preview()).toMatchObject({ readOnly: false, quote: { policy: [{ state: "CA" }] } })
  })

  it("keeps what is typed when it is refused, saying for what", async () => {
    await typed()
    vi.mocked(amendAppQuote).mockRejectedValueOnce(refused("quote_not_ready", { failing: ["policy · State needs one of its allowed values"] }))
    await store().applyAmendment()
    expect(store().refusal?.places).toEqual(["policy · State needs one of its allowed values"])
    expect(preview()).toMatchObject({ readOnly: false, quote: { policy: [{ state: "CA" }] } })

    vi.mocked(amendAppQuote).mockRejectedValueOnce(refused("stale_quote", { quote: appQuote({ version: 9 }) }))
    await store().applyAmendment()
    expect(store()).toMatchObject({ refusal: null, conflict: { message: "Refused: stale_quote.", quote: { version: 9 } } })
    expect(kept()?.values.policy).toEqual([{ state: "CA" }])
  })

  it("is done with once it was made and the quote changed since, the sheets the quote's again", async () => {
    await typed()
    vi.mocked(amendAppQuote).mockRejectedValueOnce(refused("write_superseded"))
    await store().applyAmendment()
    expect(store()).toMatchObject({ amending: null, unanswered: null, offered: null, conflict: { message: "Refused: write_superseded." } })
    expect(preview()).toMatchObject({ quote: STORED, readOnly: true, ownPricer: null })
    expect(kept()).toBeNull()
  })

  it("puts the sheets back on Cancel at the price it has, saying of no row which stored row it is", async () => {
    await typed()
    await preview().settle()
    store().stopAmending()
    expect(preview()).toMatchObject({ quote: STORED, readOnly: true, price: { tables: TABLES, charge: { premium: { charged: 120 } } } })
    expect(readOnlyReason(store())).toBe("bound")
    expect(kept()).toBeNull()
  })

  it("keeps it apart from a draft, and offers it back on the rows it was typed on", async () => {
    await typed()
    preview().setRows({ equipment: [{ item: "Hoist" }, ...preview().quote.equipment] })
    store().close()

    expect(window.localStorage.getItem(draftKey("motor", "ana@example.com", "Q-000001/1"))).toBeNull()
    await store().openQuote("Q-000001", 1, "edit")
    expect(preview().quote).toEqual(STORED)
    expect(store()).toMatchObject({ recovered: null, offered: { contents: 2 } })

    await store().startAmending(store().offered ?? undefined)

    expect(preview().quote).toEqual({ policy: [{ state: "CA" }], equipment: [{ item: "Hoist" }, { $row: "1", item: "Crane" }] })
    expect(store()).toMatchObject({ amending: { leaves: [] }, offered: null })
    // Priced as it is put back, with nothing more typed.
    await preview().settle()
    expect(preview().price?.charge?.premium.charged).toBe(130)
  })

  it("offers none to a quote opened to read, and one over contents since changed is not put back", async () => {
    await typed()
    store().close()
    await store().openQuote("Q-000001", 1, "read")
    expect(store().offered).toBeNull()

    await store().openQuote("Q-000001", 1, "edit")
    const offered = store().offered ?? undefined
    // Changed between its opening and now.
    vi.mocked(openToAmend).mockResolvedValue(amending({ ...BOUND, version: 4, content_version: 3 }))
    vi.mocked(openAppQuote).mockResolvedValue(bound({ ...BOUND, version: 4, content_version: 3 }))
    await store().startAmending(offered)

    expect(store()).toMatchObject({ amending: null, quote: { content_version: 3 }, offered: { contents: 2 } })
    expect(preview().quote).toEqual(STORED)
    store().discardAmendment()
    expect([store().offered, kept()]).toEqual([null, null])
  })

  it("offers one back while the quote takes one: once its bind is undone too, and not once it is reopened", async () => {
    await typed()
    store().close()
    await store().openQuote("Q-000001", 1, "edit")
    vi.mocked(changeAppQuoteOnce).mockResolvedValue(changed({ ...BOUND, stage: "final", bound_option: null, current_option: null, version: 4 }))
    await store().change("undo", { reason: "A slip" })
    expect(store().offered).toMatchObject({ contents: 2 })

    vi.mocked(changeAppQuote).mockResolvedValue(changed({ ...BOUND, stage: "draft", bound_option: null, current_option: null, version: 5 }))
    await store().change("reopen", { reason: "The premium moves" })
    expect(store().offered).toBeNull()
    expect(kept()).toMatchObject({ contents: 2 })
  })

  it("keeps it when someone else takes the quote, which is then read only", async () => {
    await typed()
    vi.mocked(editAppQuote).mockRejectedValueOnce(refused("quote_being_edited", { editor: "jo" }))
    await store().keepEditing()
    expect(readOnlyReason(store())).toBe("editing")
    expect(store().heldTyping).toBe("kept")
    expect(kept()?.values.policy).toEqual([{ state: "CA" }])
    expect(preview().readOnly).toBe(true)
  })

  it("stays read only when someone else takes the quote as its sheets open to one, what was kept still offered", async () => {
    await typed()
    store().close()
    await store().openQuote("Q-000001", 1, "edit")
    let land: (value: WorkbenchAppQuoteAmending) => void = () => {}
    vi.mocked(openToAmend).mockReturnValueOnce(new Promise((resolve) => (land = resolve)))
    const opening = store().startAmending(store().offered ?? undefined)
    vi.mocked(editAppQuote).mockRejectedValueOnce(refused("quote_being_edited", { editor: "jo" }))
    await store().keepEditing()

    land(amending())
    await opening

    expect(readOnlyReason(store())).toBe("editing")
    expect(preview()).toMatchObject({ readOnly: true, quote: STORED })
    expect(store()).toMatchObject({ amending: null, changing: false, offered: { contents: 2 } })
    expect(kept()?.values.policy).toEqual([{ state: "CA" }])
  })

  it("keeps a newer amendment of the quote when the answer to an older one comes late", async () => {
    await typed()
    let land: (value: Awaited<ReturnType<typeof amendAppQuote>>) => void = () => {}
    vi.mocked(amendAppQuote).mockReturnValueOnce(new Promise((resolve) => (land = resolve)))
    const older = store().applyAmendment()
    // The quote opened again while it is on its way: sent again, it is answered, and another is typed.
    vi.mocked(openAppQuote).mockResolvedValue(bound({ ...BOUND, version: 4, content_version: 3 }))
    await store().openQuote("Q-000001", 1, "edit")
    const landed = { opened: bound({ ...BOUND, version: 4, content_version: 3 }), check: null }
    vi.mocked(amendAppQuote).mockResolvedValueOnce(landed)
    await store().applyAmendment()
    vi.mocked(openToAmend).mockResolvedValue(amending({ ...BOUND, version: 4, content_version: 3 }))
    await store().startAmending()
    preview().setCell("policy", 0, "state", "TX")
    vi.mocked(amendAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
    await store().applyAmendment()
    const newer = store().unanswered
    expect(newer).not.toBeNull()

    land(landed)
    await older

    expect(store().unanswered).toEqual(newer)
    expect(kept()?.pending).toEqual(newer)
  })

  it("forgets what it kept when the answer comes after another quote was opened", async () => {
    await typed()
    let land: (value: Awaited<ReturnType<typeof amendAppQuote>>) => void = () => {}
    vi.mocked(amendAppQuote).mockReturnValueOnce(new Promise((resolve) => (land = resolve)))
    const applied = store().applyAmendment()
    vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "Q-000002" }))
    await store().openQuote("Q-000002", 1, "edit")
    expect(kept()?.pending).not.toBeNull()

    land({ opened: bound({ ...BOUND, version: 4 }), check: null })

    expect(await applied).toBeNull()
    expect(kept()).toBeNull()
    expect(store().quote?.reference).toBe("Q-000002")
  })
})
