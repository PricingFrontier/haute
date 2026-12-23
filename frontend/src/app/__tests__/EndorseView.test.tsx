/**
 * A quote endorsed on its page (specs/workbench, Endorse): Endorse on the bar of a quote that
 * takes one, off saying why; Apply, Cancel and the effective date in place of what else changes
 * it; the question asked of what is warned of; the notices of changes it leaves out of date, of
 * one with no answer and of one this browser kept; leaving with one not applied; and History.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"

vi.mock("../../api/app", () => ({
  changeAppQuote: vi.fn(),
  changeAppQuoteOnce: vi.fn(),
  createAppQuote: vi.fn(),
  endorseAppQuote: vi.fn(),
  exportAppQuote: vi.fn(),
  fetchAppPeople: vi.fn(),
  fetchAppQuoteActivity: vi.fn(),
  openAppQuote: vi.fn(),
  openToEndorse: vi.fn(),
  editAppQuote: vi.fn(async () => ({ editor: "ana@example.com", lease_seconds: 180 })),
  releaseAppQuote: vi.fn(async () => {}),
  saveAppQuote: vi.fn(),
}))

import { endorseAppQuote, fetchAppPeople, fetchAppQuoteActivity, openAppQuote, openToEndorse } from "../../api/app"
import { ApiError } from "../../api/client"
import { ServerUnreachableError } from "../../api/transportErrors"
import type { WorkbenchAppEndorsementCheck, WorkbenchAppQuote } from "../../api/types"
import QuestionDialog from "../../components/QuestionDialog"
import ToastContainer from "../../components/Toast"
import useQuestionStore from "../../stores/useQuestionStore"
import useToastStore from "../../stores/useToastStore"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../../stores/useWorkbenchPreviewStore"
import useWorkbenchViewStore from "../../stores/useWorkbenchViewStore"
import { dayText } from "../../utils/isoDate"
import { detailsTable, sheetForm, stubLayout } from "../../workbench/__tests__/fixtures"
import { endorsementKey } from "../endorsing"
import QuoteView from "../QuoteView"
import { navigate, setLeaveGuard, type AppRoute } from "../route"
import useAppStore from "../useAppStore"
import useOpenQuoteStore, { editQuote } from "../useOpenQuoteStore"
import { answer, changeQuote, release, VALUES } from "./fixtures"

type QuoteRoute = Extract<AppRoute, { page: "quote" }>
const QUOTE: QuoteRoute = { page: "quote", reference: "Q-000001", option: 1, mode: "edit" }
const BOUND: Partial<WorkbenchAppQuote> = { stage: "bound", locked_by: "jo", locked_at: "2026-10-12T10:00:00+00:00", earliest: "2026-01-01", details: { expiry_date: "2026-12-31" } }
const CHECK: WorkbenchAppEndorsementCheck = {
  confirm: "signed",
  warnings: [{ kind: "output", table: "premiums", column: "premium", rows: [{ row: "1", stored: 120, endorsed: 130 }], more: 0, which: null, problem: null }],
}

const button = (name: string) => screen.getByRole("button", { name })
const absent = (...names: string[]) => names.filter((name) => screen.queryByRole("button", { name }) !== null)
const type = (value: string) => act(() => useWorkbenchPreviewStore.getState().setCell("policy", 0, "state", value))
const date = (value: string) => fireEvent.change(screen.getByLabelText("Effective date"), { target: { value } })
const confirmQuestion = (label: string) => fireEvent.click(within(screen.getByTestId("question")).getByRole("button", { name: label }))

async function opened(quote: Partial<WorkbenchAppQuote> = BOUND, route: QuoteRoute = QUOTE, leaves: string[] = []) {
  vi.mocked(openAppQuote).mockResolvedValue(answer(quote))
  vi.mocked(openToEndorse).mockResolvedValue({ ...answer(quote), leaves })
  render(
    <>
      <QuoteView route={route} />
      <QuestionDialog />
      <ToastContainer />
    </>,
  )
  await screen.findByTestId("quote-line")
}
async function endorsing(...args: Parameters<typeof opened>) {
  await opened(...args)
  fireEvent.click(button("Endorse"))
  await screen.findByTestId("quote-endorsing")
}

describe("endorsing on the quote's page", () => {
  beforeEach(async () => {
    stubLayout()
    const sheets = sheetForm()
    const form = { ...sheets, schema: { tables: [detailsTable(), ...sheets.schema.tables] } }
    useAppStore.setState({ release, form, revision: "rev-9", people: [], releaseChanged: false })
    useQuestionStore.setState({ question: null })
    useWorkbenchFormStore.setState({ form, status: "ready" })
    useWorkbenchViewStore.setState({ mode: "preview", underwriterApp: true, pageId: null, zoom: 1, fitted: false, viewport: null, sheet: null })
    useWorkbenchPreviewStore.getState().open({}, null, true)
    useOpenQuoteStore.getState().close()
    useOpenQuoteStore.setState({ historyOpen: false })
    useToastStore.setState({ toasts: [] })
    vi.mocked(fetchAppPeople).mockResolvedValue({ people: [] })
    vi.mocked(fetchAppQuoteActivity).mockResolvedValue({ entries: [], source: null, derived: [] })
    await navigate("/quotes/Q-000001/1/edit", { force: true })
  })
  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
    vi.restoreAllMocks()
    setLeaveGuard(null)
    window.localStorage.clear()
  })

  it.each([
    ["a draft", {}],
    ["a change at quote", changeQuote()],
    ["an actioned cancellation", changeQuote({ stage: "actioned", current_option: 2 }, "cancellation")],
  ])("is not offered on %s", async (_, quote) => {
    await opened(quote)
    expect(absent("Endorse")).toEqual([])
  })

  it.each<[string, Partial<WorkbenchAppQuote>, QuoteRoute, string]>([
    ["another option is bound", { stage: "final", bound_option: 2, current_option: 2 }, QUOTE, "Q-000001/2 is bound"],
    ["a later version stands", { ...BOUND, current_option: 3 }, QUOTE, "Q-000001/3 is actioned"],
    ["it is opened to read", BOUND, { ...QUOTE, mode: "read" }, "Open this quote with Edit on its policy's page to change it"],
  ])("is off, saying why, while %s", async (_, quote, route, why) => {
    await opened(quote, route)
    expect(button("Endorse")).toBeDisabled()
    expect(button("Endorse")).toHaveAttribute("title", why)
  })

  it.each<[string, Partial<WorkbenchAppQuote>, number]>([
    ["at once", BOUND, 1],
    ["not at all where a later version stands since", { ...BOUND, current_option: 3 }, 0],
  ])("starts %s when its policy's page opened it to be endorsed", async (_, quote, asked) => {
    await navigate("/policies/Q-000001", { force: true })
    await editQuote({ reference: "Q-000001", option: 1, label: "Q-000001/1" }, "endorse")
    await opened(quote)
    await waitFor(() => expect(useOpenQuoteStore.getState().starting).toBeNull())
    expect(screen.queryAllByTestId("quote-endorsing")).toHaveLength(asked)
    expect(openToEndorse).toHaveBeenCalledTimes(asked)
  })

  it("puts Apply, Cancel and the date in place of every other change, Apply off until it can be sent", async () => {
    await endorsing({ ...BOUND, stage: "final", final_at: "2026-10-12T10:00:00+00:00", bound_option: null })

    expect(absent("Save", "Amend", "Bind", "Undo bind", "Endorse")).toEqual([])
    expect(screen.getByLabelText("Assigned to")).toBeDisabled()
    expect(screen.queryByTestId("notice-final")).toBeNull()
    expect(screen.getByLabelText("Effective date")).toHaveAttribute("min", "2026-01-01")
    const apply = screen.getByTestId("apply-endorsement")
    expect(apply).toHaveAttribute("title", "Nothing is changed yet")

    type("CA")
    expect(apply).toHaveAttribute("title", "Give the effective date")
    date("2027-04-01")
    expect(apply).toHaveAttribute("title", `Effective date: ${dayText("2026-01-01")} to ${dayText("2026-12-31")}`)
    expect(apply).toBeDisabled()
    date("2026-04-01")
    expect(apply).toBeEnabled()
  })

  it("applies on Ctrl+S, saying so, and shows the quote as it stands", async () => {
    await endorsing()
    type("CA")
    date("2026-04-01")
    vi.mocked(endorseAppQuote).mockResolvedValue({ opened: answer({ ...BOUND, version: 2 }, { values: { policy: [{ state: "CA" }] } }), check: null })

    fireEvent.keyDown(window, { key: "s", ctrlKey: true })

    expect(await screen.findByText("Endorsed Q-000001/1")).toBeInTheDocument()
    expect(button("Undo bind")).toBeEnabled()
    expect(screen.queryByTestId("quote-unsaved")).toBeNull()
    expect(screen.queryByLabelText("Effective date")).toBeNull()
  })

  it("asks of what it is warned of, going back to the sheets or applying it with a reason", async () => {
    await endorsing()
    type("CA")
    date("2026-04-01")
    vi.mocked(endorseAppQuote).mockResolvedValue({ opened: null, check: CHECK })
    fireEvent.click(screen.getByTestId("apply-endorsement"))

    const question = await screen.findByTestId("question")
    expect(question).toHaveTextContent("Endorse Q-000001/1 at its agreed price?")
    expect(within(question).getByTestId("question-list")).toHaveTextContent(/premiums row 1 · premium: 120 as stored, 130 as endorsed/i)
    confirmQuestion("Cancel")
    await waitFor(() => expect(screen.queryByTestId("question")).toBeNull())
    expect(endorseAppQuote).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId("quote-endorsing")).toBeInTheDocument()

    fireEvent.click(screen.getByTestId("apply-endorsement"))
    fireEvent.change(within(await screen.findByTestId("question")).getByLabelText("Why the agreed price stands"), { target: { value: "Broker asked" } })
    vi.mocked(endorseAppQuote).mockResolvedValue({ opened: answer({ ...BOUND, version: 2 }), check: null })
    confirmQuestion("Apply")

    expect(await screen.findByText("Endorsed Q-000001/1")).toBeInTheDocument()
    expect(vi.mocked(endorseAppQuote).mock.calls[2][2]).toMatchObject({ confirmed: "signed", reason: "Broker asked" })
  })

  it("asks before Cancel once anything is typed, and not before", async () => {
    await endorsing()
    fireEvent.click(button("Cancel"))
    await waitFor(() => expect(screen.queryByTestId("quote-endorsing")).toBeNull())
    expect(screen.queryByTestId("question")).toBeNull()

    fireEvent.click(button("Endorse"))
    await screen.findByTestId("quote-endorsing")
    type("CA")
    fireEvent.click(button("Cancel"))
    expect(await screen.findByTestId("question")).toHaveTextContent("Discard this endorsement?")
    confirmQuestion("Discard")
    await waitFor(() => expect(screen.queryByTestId("quote-endorsing")).toBeNull())
    expect(useWorkbenchPreviewStore.getState().quote).toEqual(VALUES)
  })

  it("names the changes at quote it leaves out of date", async () => {
    await endorsing(BOUND, QUOTE, ["Q-000001/2", "Q-000001/3"])
    expect(screen.getByTestId("notice-leaves")).toHaveTextContent("Applying this puts Q-000001/2, Q-000001/3 out of date.")
  })

  it("says one had no answer and sends it again, Cancel off meanwhile", async () => {
    await endorsing()
    type("CA")
    date("2026-04-01")
    vi.mocked(endorseAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app", new TypeError("Failed to fetch")))
    fireEvent.click(screen.getByTestId("apply-endorsement"))

    const notice = await screen.findByTestId("notice-unanswered")
    expect(button("Cancel")).toBeDisabled()
    expect(screen.getByLabelText("Effective date")).toBeDisabled()
    vi.mocked(endorseAppQuote).mockResolvedValue({ opened: answer({ ...BOUND, version: 2 }), check: null })
    fireEvent.click(within(notice).getByRole("button", { name: "Try again" }))

    expect(await screen.findByText("Endorsed Q-000001/1")).toBeInTheDocument()
    const [[, , first], [, , second]] = vi.mocked(endorseAppQuote).mock.calls
    expect(second).toEqual(first)
  })

  it("says what it was refused for, and offers the newest alone when the quote moved on", async () => {
    await endorsing()
    type("CA")
    date("2026-04-01")
    const refuse = (error_code: string, extra: object) => vi.mocked(endorseAppQuote).mockRejectedValueOnce(new ApiError("HTTP 409", 409, "no", {}, { message: "It has changed.", error_code, ...extra }))
    refuse("quote_not_ready", { failing: ["policy · State needs one of its allowed values"] })
    fireEvent.click(screen.getByTestId("apply-endorsement"))
    expect(await screen.findByTestId("notice-not-ready")).toHaveTextContent("Not endorsed: policy · State needs one of its allowed values.")

    refuse("stale_quote", {})
    fireEvent.click(screen.getByTestId("apply-endorsement"))
    const conflict = await screen.findByTestId("notice-conflict")
    expect(conflict).toHaveTextContent("It has changed. Your changes are still on the sheets.")
    expect(within(conflict).getAllByRole("button").map((each) => each.textContent)).toEqual(["Open the newest", ""])
  })

  it("keeps one as it is typed, asks before leaving it, and offers it back", async () => {
    await endorsing()
    type("CA")
    date("2026-04-01")
    const key = endorsementKey("motor", "ana@example.com", "Q-000001/1")
    await vi.waitFor(() => expect(window.localStorage.getItem(key)).toContain("2026-04-01"))
    act(() => void navigate("/"))
    expect(await screen.findByTestId("question")).toHaveTextContent("Your endorsement of this quote is not applied.")
    confirmQuestion("Cancel")
    cleanup()

    await opened()
    const notice = screen.getByTestId("notice-offered")
    expect(notice).toHaveTextContent("that was not applied.")
    fireEvent.click(within(notice).getByRole("button", { name: "Restore it" }))
    expect(await screen.findByTestId("quote-endorsing")).toBeInTheDocument()
    expect(screen.getByLabelText("Effective date")).toHaveValue("2026-04-01")
    expect(screen.queryByTestId("notice-offered")).toBeNull()
    cleanup()

    // Its rows are those of contents the quote no longer has.
    await opened({ ...BOUND, content_version: 2 })
    const moved = screen.getByTestId("notice-offered")
    expect(moved).toHaveTextContent("The quote has changed since then, so it cannot be restored.")
    expect(within(moved).queryByRole("button", { name: "Restore it" })).toBeNull()
    fireEvent.click(within(moved).getByRole("button", { name: "Discard" }))
    expect(window.localStorage.getItem(key)).toBeNull()
  })

  it.each([
    ["the page goes", () => act(() => void window.dispatchEvent(new Event("pagehide")))],
    ["the quote is left", cleanup],
  ])("keeps one again as %s, another tab having let it go since it was typed", async (_, leave) => {
    await endorsing()
    type("CA")
    const key = endorsementKey("motor", "ana@example.com", "Q-000001/1")
    await vi.waitFor(() => expect(window.localStorage.getItem(key)).toContain("CA"))
    // Cancelled, or applied, in the other tab.
    window.localStorage.removeItem(key)

    leave()

    expect(window.localStorage.getItem(key)).toContain("CA")
  })

  it("keeps nothing of one cancelled as its page goes", async () => {
    await endorsing()
    type("CA")
    const key = endorsementKey("motor", "ana@example.com", "Q-000001/1")
    await vi.waitFor(() => expect(window.localStorage.getItem(key)).toContain("CA"))
    act(() => useOpenQuoteStore.getState().stopEndorsing())

    cleanup()

    expect(window.localStorage.getItem(key)).toBeNull()
  })

  it("shows an endorsement in History: its date, its reason, what it changed and what it was warned of", async () => {
    vi.mocked(fetchAppQuoteActivity).mockResolvedValue({
      entries: [{
        action: "endorsed", actor: "ana", at: "2026-10-12T12:00:00Z", version: 2, assignee: null, note: null, reason: "Broker asked", priced_release: null, effective_date: "2026-04-01",
        changes: [{ table: "policy", row: null, column: "state", before: "NY", after: "CA", added: null, removed: null }],
        warnings: CHECK.warnings,
      }],
      source: null,
      derived: [],
    })
    await opened()
    fireEvent.click(button("History"))
    const entry = await screen.findByTestId("activity-endorsed")
    expect(entry).toHaveTextContent(`ana endorsed it from ${dayText("2026-04-01")}: Broker asked`)
    expect(within(entry).getByTestId("endorsed-changes")).toHaveTextContent(/policy · state: NY → CA/i)
    expect(within(entry).getByTestId("endorsed-warnings")).toHaveTextContent(/120 as stored, 130 as endorsed/)
  })
})
