/**
 * The open quote endorsed (specs/workbench, Endorse): its sheets opened to it over the stored
 * rows, at a price that stands; what it is sent as; one warned of confirmed as it was sent; one
 * whose answer is lost sent again exactly, across a reload too; one overtaken, moved on or
 * refused; and what this browser keeps of one, apart from values typed to save, offered back
 * only over the contents it was typed over.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("../../api/app", () => ({
  changeAppQuote: vi.fn(),
  changeAppQuoteOnce: vi.fn(),
  editAppQuote: vi.fn(async () => ({ editor: "ana@example.com", lease_seconds: 180 })),
  endorseAppQuote: vi.fn(),
  exportAppQuote: vi.fn(),
  fetchAppQuoteActivity: vi.fn(),
  openAppQuote: vi.fn(),
  openToEndorse: vi.fn(),
  releaseAppQuote: vi.fn(async () => {}),
  saveAppQuote: vi.fn(),
}))

import { changeAppQuoteOnce, editAppQuote, endorseAppQuote, openAppQuote, openToEndorse, saveAppQuote } from "../../api/app"
import { ApiError } from "../../api/client"
import { ServerUnreachableError } from "../../api/transportErrors"
import type { WorkbenchAppEndorsementCheck, WorkbenchAppQuote, WorkbenchAppQuoteEndorsing } from "../../api/types"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore, { type QuotePricer } from "../../stores/useWorkbenchPricingStore"
import { sheetForm } from "../../workbench/__tests__/fixtures"
import { endorsementKey, readEndorsement, type EndorsementAnswer } from "../endorsing"
import { draftKey } from "../quoteValues"
import useAppStore from "../useAppStore"
import useOpenQuoteStore, { readOnlyReason } from "../useOpenQuoteStore"
import { answer, appQuote, changed, changeQuote, release, TABLES } from "./fixtures"

const store = () => useOpenQuoteStore.getState()
const preview = () => useWorkbenchPreviewStore.getState()
const KEY = endorsementKey("motor", "ana@example.com", "Q-000001/1")
const kept = () => readEndorsement(KEY)

const BOUND: Partial<WorkbenchAppQuote> = { stage: "bound", locked_by: "jo", earliest: "2026-01-01", version: 3, content_version: 2 }
const STORED = { policy: [{ state: "NY" }], equipment: [{ item: "Crane" }] }
const KEYED = { policy: [{ state: "NY" }], equipment: [{ $row: "1", item: "Crane" }] }
/** What the server answers as `quote` is opened to endorse. */
const endorsing = (quote: Partial<WorkbenchAppQuote> = BOUND, leaves: string[] = []): WorkbenchAppQuoteEndorsing => ({ ...answer(quote, { values: KEYED }), leaves })
const bound = (quote: Partial<WorkbenchAppQuote> = BOUND) => answer(quote, { values: STORED })
const CHECK: WorkbenchAppEndorsementCheck = {
  confirm: "signed",
  warnings: [{ kind: "output", table: "premiums", column: "premium", rows: [{ row: "1", stored: 120, endorsed: 130 }], more: 0, which: null, problem: null }],
}
const refused = (error_code: string, extra: Record<string, unknown> = {}) => new ApiError("HTTP 409", 409, "no", { detail: {} }, { message: `Refused: ${error_code}.`, error_code, ...extra })

/** The bound quote open to edit, its sheets opened to an endorsement of it. */
async function started(): Promise<void> {
  vi.mocked(openAppQuote).mockResolvedValue(bound())
  vi.mocked(openToEndorse).mockResolvedValue(endorsing())
  await store().openQuote("Q-000001", 1, "edit")
  await store().startEndorsing()
}
/** As `started`, its state changed. */
async function typed(): Promise<void> {
  await started()
  preview().setCell("policy", 0, "state", "CA")
}
const sent = (call = 0) => vi.mocked(endorseAppQuote).mock.calls[call][2]

describe("endorsing the open quote", () => {
  const quotePricer = vi.fn<QuotePricer>()
  beforeEach(() => {
    const form = sheetForm()
    useAppStore.setState({ release, form, revision: "rev-9", people: [], releaseChanged: false })
    useWorkbenchFormStore.setState({ form, status: "ready" })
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

  it("opens the sheets over the stored rows at a price that stands, whatever is typed", async () => {
    await started()

    expect(openToEndorse).toHaveBeenCalledWith("Q-000001", 1)
    expect(readOnlyReason(store())).toBe("endorsing")
    expect(preview()).toMatchObject({ quote: KEYED, readOnly: false, price: { tables: TABLES } })
    expect(preview().exporter).toBeNull()

    preview().setCell("policy", 0, "state", "CA")
    await preview().settle()

    expect(quotePricer).not.toHaveBeenCalled()
    expect(preview().price?.tables).toEqual(TABLES)
    expect(await store().save()).toBeNull()
    expect(await store().change("undo", { reason: "x" })).toBeNull()
    expect([vi.mocked(saveAppQuote).mock.calls, vi.mocked(changeAppQuoteOnce).mock.calls]).toEqual([[], []])
  })

  it.each([
    ["a draft", answer()],
    ["a final one", answer({ stage: "final" })],
    ["one a later version stands over", bound({ ...BOUND, current_option: 2 })],
    ["a cancellation", answer(changeQuote({ stage: "actioned", current_option: 2 }, "cancellation"))],
    ["one archived", answer({ stage: "final", archived: true })],
  ])("does not open %s to one", async (_, opened) => {
    vi.mocked(openAppQuote).mockResolvedValue(opened)
    await store().openQuote("Q-000001", 1, "edit")
    await store().startEndorsing()
    expect(openToEndorse).not.toHaveBeenCalled()
  })

  it("sends the sheets with their stored rows over the version opened, and shows the quote as it left it", async () => {
    await typed()
    vi.mocked(endorseAppQuote).mockResolvedValue({ opened: answer({ ...BOUND, version: 4, content_version: 3 }, { values: { ...STORED, policy: [{ state: "CA" }] } }), check: null })

    const made = await store().applyEndorsement()

    expect(sent()).toMatchObject({ version: 3, release: "rel-1", form_revision: "rev-9", values: { ...KEYED, policy: [{ state: "CA" }] } })
    expect(sent().confirmed).toBeUndefined()
    expect(made).toMatchObject({ endorsed: { version: 4 } })
    expect(readOnlyReason(store())).toBe("bound")
    expect(preview().quote).toEqual({ ...STORED, policy: [{ state: "CA" }] })
    expect(preview()).toMatchObject({ readOnly: true, endorsing: null, price: { tables: TABLES } })
    expect(preview().exporter).not.toBeNull()
    expect(kept()).toBeNull()
  })

  it("sends nothing while nothing is changed", async () => {
    await started()
    expect(await store().applyEndorsement()).toBeNull()
    expect(endorseAppQuote).not.toHaveBeenCalled()
  })

  it("goes back to the sheets as typed when warned, and confirms what was sent under a key of its own", async () => {
    await typed()
    vi.mocked(endorseAppQuote).mockResolvedValueOnce({ opened: null, check: CHECK })

    const warned = (await store().applyEndorsement()) as Extract<EndorsementAnswer, { check: unknown }>

    expect(warned.check).toEqual(CHECK)
    expect(preview()).toMatchObject({ readOnly: false, quote: { policy: [{ state: "CA" }] } })
    expect(kept()).toMatchObject({ pending: null, contents: 2 })

    vi.mocked(endorseAppQuote).mockResolvedValueOnce({ opened: bound({ ...BOUND, version: 4 }), check: null })
    await store().applyEndorsement({ sent: warned.sent, confirm: warned.check.confirm, reason: "Broker asked" })

    const { operation, ...first } = sent(0)
    const { operation: second, ...confirmed } = sent(1)
    expect(confirmed).toEqual({ ...first, confirmed: "signed", reason: "Broker asked" })
    expect(second).not.toBe(operation)
    expect(readOnlyReason(store())).toBe("bound")
  })

  it("holds the sheets while its answer is lost, and sends it again exactly", async () => {
    await typed()
    vi.mocked(endorseAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))

    expect(await store().applyEndorsement()).toBeNull()

    expect(store().unanswered?.body).toEqual(sent(0))
    expect(preview().readOnly).toBe(true)
    preview().setCell("policy", 0, "state", "TX")
    store().stopEndorsing()
    expect(readOnlyReason(store())).toBe("endorsing")

    vi.mocked(endorseAppQuote).mockResolvedValueOnce({ opened: bound({ ...BOUND, version: 4 }), check: null })
    await store().applyEndorsement()
    expect(sent(1)).toEqual(sent(0))
    expect(store()).toMatchObject({ unanswered: null, endorsing: null })
  })

  it("offers one sent and not answered back after a reload, answered by what the first send did", async () => {
    await typed()
    vi.mocked(endorseAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
    await store().applyEndorsement()
    store().close()

    // It was made: the contents have moved on.
    vi.mocked(openAppQuote).mockResolvedValue(bound({ ...BOUND, version: 4, content_version: 3 }))
    await store().openQuote("Q-000001", 1, "edit")
    expect(store().offered?.pending?.body).toEqual(sent(0))
    await store().startEndorsing()
    expect(readOnlyReason(store())).toBe("bound")

    vi.mocked(endorseAppQuote).mockResolvedValueOnce({ opened: bound({ ...BOUND, version: 4, content_version: 3 }), check: null })
    expect(await store().applyEndorsement()).toMatchObject({ endorsed: { version: 4 } })
    expect(sent(1)).toEqual(sent(0))
    expect([store().offered, kept()]).toEqual([null, null])
  })

  it("puts one sent again after a reload and warned of on the sheets, to go back to", async () => {
    await typed()
    vi.mocked(endorseAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch"))).mockResolvedValueOnce({ opened: null, check: CHECK })
    await store().applyEndorsement()
    store().close()
    await store().openQuote("Q-000001", 1, "edit")

    expect(await store().applyEndorsement()).toMatchObject({ check: CHECK })

    expect(store()).toMatchObject({ endorsing: { leaves: [] }, offered: null, unanswered: null })
    expect(preview()).toMatchObject({ readOnly: false, quote: { policy: [{ state: "CA" }] } })
  })

  it("keeps what is typed when it is refused, saying for what", async () => {
    await typed()
    vi.mocked(endorseAppQuote).mockRejectedValueOnce(refused("quote_not_ready", { failing: ["policy · State needs one of its allowed values"] }))
    await store().applyEndorsement()
    expect(store().refusal?.places).toEqual(["policy · State needs one of its allowed values"])
    expect(preview()).toMatchObject({ readOnly: false, quote: { policy: [{ state: "CA" }] } })

    vi.mocked(endorseAppQuote).mockRejectedValueOnce(refused("stale_quote", { quote: appQuote({ version: 9 }) }))
    await store().applyEndorsement()
    expect(store()).toMatchObject({ refusal: null, conflict: { message: "Refused: stale_quote.", quote: { version: 9 } } })
    expect(kept()?.values.policy).toEqual([{ state: "CA" }])
  })

  it("is done with once it was made and the quote changed since, the sheets the quote's again", async () => {
    await typed()
    vi.mocked(endorseAppQuote).mockRejectedValueOnce(refused("write_superseded"))
    await store().applyEndorsement()
    expect(store()).toMatchObject({ endorsing: null, unanswered: null, offered: null, conflict: { message: "Refused: write_superseded." } })
    expect(preview()).toMatchObject({ quote: STORED, readOnly: true, endorsing: null })
    expect(kept()).toBeNull()
  })

  it("puts the sheets back on Cancel, saying of no row which stored row it is", async () => {
    await typed()
    store().stopEndorsing()
    expect(preview()).toMatchObject({ quote: STORED, readOnly: true, price: { tables: TABLES } })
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

    await store().startEndorsing(store().offered ?? undefined)

    expect(preview().quote).toEqual({ policy: [{ state: "CA" }], equipment: [{ item: "Hoist" }, { $row: "1", item: "Crane" }] })
    expect(store()).toMatchObject({ endorsing: { leaves: [] }, offered: null })
  })

  it("offers none to a quote opened to read, and one over contents since changed is not put back", async () => {
    await typed()
    store().close()
    await store().openQuote("Q-000001", 1, "read")
    expect(store().offered).toBeNull()

    await store().openQuote("Q-000001", 1, "edit")
    const offered = store().offered ?? undefined
    // Changed between its opening and now.
    vi.mocked(openToEndorse).mockResolvedValue(endorsing({ ...BOUND, version: 4, content_version: 3 }))
    vi.mocked(openAppQuote).mockResolvedValue(bound({ ...BOUND, version: 4, content_version: 3 }))
    await store().startEndorsing(offered)

    expect(store()).toMatchObject({ endorsing: null, quote: { content_version: 3 }, offered: { contents: 2 } })
    expect(preview().quote).toEqual(STORED)
    store().discardEndorsement()
    expect([store().offered, kept()]).toEqual([null, null])
  })

  it("offers one back only while the quote is bound, an undone bind making it a final one", async () => {
    await typed()
    store().close()
    await store().openQuote("Q-000001", 1, "edit")
    vi.mocked(changeAppQuoteOnce).mockResolvedValue(changed({ ...BOUND, stage: "final", bound_option: null, current_option: null, version: 4 }))
    await store().change("undo", { reason: "A slip" })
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

  it("keeps a newer endorsement of the quote when the answer to an older one comes late", async () => {
    await typed()
    let land: (value: Awaited<ReturnType<typeof endorseAppQuote>>) => void = () => {}
    vi.mocked(endorseAppQuote).mockReturnValueOnce(new Promise((resolve) => (land = resolve)))
    const older = store().applyEndorsement()
    // The quote opened again while it is on its way: sent again, it is answered, and another is typed.
    vi.mocked(openAppQuote).mockResolvedValue(bound({ ...BOUND, version: 4, content_version: 3 }))
    await store().openQuote("Q-000001", 1, "edit")
    const landed = { opened: bound({ ...BOUND, version: 4, content_version: 3 }), check: null }
    vi.mocked(endorseAppQuote).mockResolvedValueOnce(landed)
    await store().applyEndorsement()
    vi.mocked(openToEndorse).mockResolvedValue(endorsing({ ...BOUND, version: 4, content_version: 3 }))
    await store().startEndorsing()
    preview().setCell("policy", 0, "state", "TX")
    vi.mocked(endorseAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
    await store().applyEndorsement()
    const newer = store().unanswered
    expect(newer).not.toBeNull()

    land(landed)
    await older

    expect(store().unanswered).toEqual(newer)
    expect(kept()?.pending).toEqual(newer)
  })

  it("forgets what it kept when the answer comes after another quote was opened", async () => {
    await typed()
    let land: (value: Awaited<ReturnType<typeof endorseAppQuote>>) => void = () => {}
    vi.mocked(endorseAppQuote).mockReturnValueOnce(new Promise((resolve) => (land = resolve)))
    const applied = store().applyEndorsement()
    vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "Q-000002" }))
    await store().openQuote("Q-000002", 1, "edit")
    expect(kept()?.pending).not.toBeNull()

    land({ opened: bound({ ...BOUND, version: 4 }), check: null })

    expect(await applied).toBeNull()
    expect(kept()).toBeNull()
    expect(store().quote?.reference).toBe("Q-000002")
  })
})
