/**
 * A final or bound quote amended on its page (specs/workbench, Amend): Amend on the bar of a quote that
 * takes one, off saying why; Apply and Cancel in place of what else changes it; the question asked of one that
 * moves the premium; the notices of changes it leaves out of date, of one with no answer and of one this browser kept;
 * leaving with one not applied; and History.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"

vi.mock("../../api/app", () => ({
  changeAppQuote: vi.fn(),
  changeAppQuoteOnce: vi.fn(),
  createAppQuote: vi.fn(),
  amendAppQuote: vi.fn(),
  exportAppQuote: vi.fn(),
  fetchAppPeople: vi.fn(),
  fetchAppPolicy: vi.fn(() => new Promise(() => {})),
  fetchAppQuoteActivity: vi.fn(),
  openAppQuote: vi.fn(),
  openToAmend: vi.fn(),
  editAppQuote: vi.fn(async () => ({ editor: "ana@example.com", lease_seconds: 180 })),
  releaseAppQuote: vi.fn(async () => {}),
  saveAppQuote: vi.fn(),
}))

import { amendAppQuote, fetchAppPeople, fetchAppQuoteActivity, openAppQuote, openToAmend } from "../../api/app"
import { ApiError } from "../../api/client"
import { ServerUnreachableError } from "../../api/transportErrors"
import type { WorkbenchAppAmendmentCheck, WorkbenchAppQuote, WorkbenchAppQuoteChanged } from "../../api/types"
import QuestionDialog from "../../components/QuestionDialog"
import ToastContainer from "../../components/Toast"
import useQuestionStore from "../../stores/useQuestionStore"
import useToastStore from "../../stores/useToastStore"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../../stores/useWorkbenchPreviewStore"
import useWorkbenchViewStore from "../../stores/useWorkbenchViewStore"
import { detailsTable, fieldsWidget, sheetForm, stubLayout, transactionTable } from "../../workbench/__tests__/fixtures"
import { amendmentKey } from "../amending"
import QuoteView from "../QuoteView"
import { navigate, setLeaveGuard, type AppRoute } from "../route"
import useAppStore from "../useAppStore"
import useOpenQuoteStore, { editQuote } from "../useOpenQuoteStore"
import usePolicyStore from "../usePolicyStore"
import { answer, changeQuote, policyOf, release, VALUES } from "./fixtures"

type QuoteRoute = Extract<AppRoute, { page: "quote" }>
const QUOTE: QuoteRoute = { page: "quote", reference: "Q-000001", option: 1, mode: "edit" }
const BOUND: Partial<WorkbenchAppQuote> = { stage: "bound", locked_by: "jo", locked_at: new Date().toISOString(), details: { expiry_date: "2026-12-31" } }
const LONG_AGO = "2026-01-01T10:00:00+00:00"
const FINAL: Partial<WorkbenchAppQuote> = { stage: "final", final_by: "ana@example.com", final_at: "2026-10-12T10:00:00+00:00" }
const MOVED: WorkbenchAppQuoteChanged = { table: "transaction_details", row: null, column: "full_term_premium", before: "120", after: "130", added: null, removed: null }
const CHECK: WorkbenchAppAmendmentCheck = { charges: [MOVED], fails: ["policy.State needs a value"], problem: null, ways: ["change", "keep"], confirm: "asked" }

const button = (name: string) => screen.getByRole("button", { name })
const absent = (...names: string[]) => names.filter((name) => screen.queryByRole("button", { name }) !== null)
const type = (value: string) => act(() => useWorkbenchPreviewStore.getState().setCell("policy", 0, "state", value))
const confirmQuestion = (label: string) => fireEvent.click(within(screen.getByTestId("question")).getByRole("button", { name: label }))

async function opened(quote: Partial<WorkbenchAppQuote> = BOUND, route: QuoteRoute = QUOTE, leaves: string[] = []) {
  vi.mocked(openAppQuote).mockResolvedValue(answer(quote))
  vi.mocked(openToAmend).mockResolvedValue({ ...answer(quote), leaves })
  render(
    <>
      <QuoteView route={route} />
      <QuestionDialog />
      <ToastContainer />
    </>,
  )
  await screen.findByTestId("quote-line")
}
async function amending(...args: Parameters<typeof opened>) {
  await opened(...args)
  fireEvent.click(button("Amend"))
  await screen.findByTestId("quote-amending")
}

describe("amending on the quote's page", () => {
  beforeEach(async () => {
    stubLayout()
    const sheets = sheetForm()
    const form = { ...sheets, schema: { tables: [detailsTable(), transactionTable(), ...sheets.schema.tables] } }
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
    ["an actioned MTA", changeQuote({ stage: "actioned", current_option: 2 })],
    ["an actioned cancellation", changeQuote({ stage: "actioned", current_option: 2 }, "cancellation")],
  ])("is not offered on %s", async (_, quote) => {
    await opened(quote)
    expect(absent("Amend")).toEqual([])
  })

  it.each([
    ["", FINAL],
    [" beside a bound option", { ...FINAL, bound_option: 2, current_option: 2 }],
  ])("is offered on a final quote%s, which can be reopened instead", async (_, quote) => {
    await opened(quote)
    expect(button("Amend")).toBeEnabled()
    expect(button("Reopen")).toBeEnabled()
    expect(screen.getByTestId("notice-final")).toHaveTextContent(/^Marked final by ana@example\.com [^.]+\.$/)

    fireEvent.click(button("Amend"))

    await screen.findByTestId("quote-amending")
    expect(screen.getByTestId("stage-final")).toBeInTheDocument()
    expect(absent("Save", "Amend", "Bind", "Reopen")).toEqual([])
  })

  it("says whole why a final quote takes no such amendment, what was typed still on the sheets", async () => {
    await amending(FINAL)
    type("CA")
    const why = "Q-000001/1 is final, and with these changes would not pass: policy.State does not pass. Reopen it to make them."
    vi.mocked(amendAppQuote).mockRejectedValueOnce(new ApiError("HTTP 409", 409, why, {}, { message: why, error_code: "quote_locked" }))

    fireEvent.click(screen.getByTestId("apply-amendment"))

    expect(await screen.findByTestId("notice-error")).toHaveTextContent(why)
    expect(screen.queryByTestId("question")).toBeNull()
    expect(screen.getByTestId("quote-amending")).toBeInTheDocument()
    expect(useWorkbenchPreviewStore.getState().quote.policy).toEqual([{ state: "CA" }])
  })

  it.each<[string, Partial<WorkbenchAppQuote>, QuoteRoute, string]>([
    ["another option is bound", { ...BOUND, bound_option: 2, current_option: 2, blocked_actions: { amend: "Q-000001/2 is bound" } }, QUOTE, "Q-000001/2 is bound"],
    ["a later version stands", { ...BOUND, current_option: 3, blocked_actions: { amend: "Q-000001/3 is actioned" } }, QUOTE, "Q-000001/3 is actioned"],
    ["the days it takes one for have passed", { ...BOUND, locked_at: LONG_AGO, blocked_actions: { amend: "The amendment period has ended" } }, QUOTE, "The amendment period has ended"],
    ["it is opened to read", BOUND, { ...QUOTE, mode: "read" }, "Open this quote with Edit on its policy's page to change it"],
  ])("is off, saying why, while %s", async (_, quote, route, why) => {
    await opened(quote, route)
    expect(button("Amend")).toBeDisabled()
    expect(button("Amend")).toHaveAttribute("title", why)
  })

  it.each<[string, Partial<WorkbenchAppQuote>, number]>([
    ["at once", BOUND, 1],
    ["not at all where a later version stands since", { ...BOUND, current_option: 3, blocked_actions: { amend: "Q-000001/3 is actioned" } }, 0],
    ["not at all where its days have passed since", { ...BOUND, locked_at: LONG_AGO, blocked_actions: { amend: "The amendment period has ended" } }, 0],
  ])("starts %s when its policy's page opened it to be amended", async (_, quote, asked) => {
    await navigate("/policies/Q-000001", { force: true })
    await editQuote({ reference: "Q-000001", option: 1, label: "Q-000001/1" }, true)
    await opened(quote)
    await waitFor(() => expect(useOpenQuoteStore.getState().starting).toBe(false))
    expect(screen.queryAllByTestId("quote-amending")).toHaveLength(asked)
    expect(openToAmend).toHaveBeenCalledTimes(asked)
  })

  it("opens an amendment when the later MTA is undone without changing this option", async () => {
    await opened({ ...BOUND, current_option: 2, blocked_actions: { amend: "Q-000001/2 is actioned" } })
    expect(button("Amend")).toBeDisabled()
    const restored = answer(BOUND)
    vi.mocked(openToAmend).mockResolvedValue({ ...restored, leaves: [] })
    try {
      act(() => usePolicyStore.setState({ policy: policyOf([restored.quote]) }))
      expect(button("Amend")).toBeEnabled()
      fireEvent.click(button("Amend"))
      await screen.findByTestId("quote-amending")
      expect(openToAmend).toHaveBeenCalledWith("Q-000001", 1)
    } finally {
      act(() => usePolicyStore.setState({ policy: null }))
    }
  })

  it("puts Apply and Cancel in place of every other change, Apply off until something is changed, with no date asked for", async () => {
    await amending()

    expect(absent("Save", "Amend", "Bind", "Undo bind")).toEqual([])
    expect(screen.getByLabelText("Assigned to")).toBeDisabled()
    expect(screen.queryByTestId("notice-final")).toBeNull()
    expect(screen.queryByLabelText("Effective date")).toBeNull()
    const apply = screen.getByTestId("apply-amendment")
    expect(apply).toHaveAttribute("title", "Nothing is changed yet")

    expect(apply).toBeDisabled()
    type("CA")
    expect(apply).toBeEnabled()
  })

  it("applies on Ctrl+S, saying so, and shows the quote as it stands", async () => {
    await amending()
    type("CA")
    vi.mocked(amendAppQuote).mockResolvedValue({ opened: answer({ ...BOUND, version: 2 }, { values: { policy: [{ state: "CA" }] } }), check: null })

    fireEvent.keyDown(window, { key: "s", ctrlKey: true })

    expect(await screen.findByText("Amended Q-000001/1")).toBeInTheDocument()
    expect(button("Undo bind")).toBeEnabled()
    expect(screen.queryByTestId("quote-unsaved")).toBeNull()
  })

  it.each<[string, Partial<WorkbenchAppAmendmentCheck>, "change" | "keep"]>([
    ["Change the premium", {}, "change"],
    ["Keep the premium", {}, "keep"],
    ["Keep the premium", { ways: ["keep"] }, "keep"],
    ["Apply", { charges: [], ways: ["keep"] }, "keep"],
  ])("asks of one that moves the premium: %s (%o) with a reason, or back to the sheets", async (label, check, way) => {
    await amending()
    type("CA")
    vi.mocked(amendAppQuote).mockResolvedValue({ opened: null, check: { ...CHECK, ...check } })
    fireEvent.click(screen.getByTestId("apply-amendment"))

    const question = await screen.findByTestId("question")
    const lines = [...(check.charges === undefined ? ["Full-term premium: 120.00 → 130.00"] : []), "policy.State needs a value"]
    expect(within(question).getAllByRole("listitem").map((line) => line.textContent)).toEqual(lines)
    confirmQuestion("Cancel")
    await waitFor(() => expect(screen.queryByTestId("question")).toBeNull())
    expect(amendAppQuote).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId("quote-amending")).toBeInTheDocument()

    fireEvent.click(screen.getByTestId("apply-amendment"))
    fireEvent.change(within(await screen.findByTestId("question")).getByLabelText("Reason"), { target: { value: "Broker asked" } })
    vi.mocked(amendAppQuote).mockResolvedValue({ opened: answer({ ...BOUND, version: 2 }), check: null })
    confirmQuestion(label)

    expect(await screen.findByText("Amended Q-000001/1")).toBeInTheDocument()
    expect(vi.mocked(amendAppQuote).mock.calls[2][2].answer).toEqual({ asked: "asked", way, reason: "Broker asked" })
  })

  it("asks before Cancel once anything is typed, and not before", async () => {
    await amending()
    fireEvent.click(button("Cancel"))
    await waitFor(() => expect(screen.queryByTestId("quote-amending")).toBeNull())
    expect(screen.queryByTestId("question")).toBeNull()

    fireEvent.click(button("Amend"))
    await screen.findByTestId("quote-amending")
    type("CA")
    fireEvent.click(button("Cancel"))
    expect(await screen.findByTestId("question")).toHaveTextContent("Discard this amendment?")
    confirmQuestion("Discard")
    await waitFor(() => expect(screen.queryByTestId("quote-amending")).toBeNull())
    expect(useWorkbenchPreviewStore.getState().quote).toEqual(VALUES)
  })

  it("withdraws the question when the sheets change under it, as an Import's rows land, applying nothing", async () => {
    await amending()
    type("CA")
    vi.mocked(amendAppQuote).mockResolvedValue({ opened: null, check: CHECK })
    fireEvent.click(screen.getByTestId("apply-amendment"))
    await screen.findByTestId("question")

    act(() => useWorkbenchPreviewStore.getState().setRows({ equipment: [{ item: "Crane" }] }))

    expect(await screen.findByText("What is on the sheets changed, so the amendment was not applied")).toBeInTheDocument()
    expect(screen.queryByTestId("question")).toBeNull()
    expect(amendAppQuote).toHaveBeenCalledTimes(1)
    expect(useWorkbenchPreviewStore.getState()).toMatchObject({ readOnly: false, quote: { policy: [{ state: "CA" }], equipment: [{ item: "Crane" }] } })
    expect(screen.getByTestId("quote-amending")).toBeInTheDocument()
  })

  it("keeps what is being typed in a field, never left, as the page goes, and offers it back", async () => {
    const { form } = useAppStore.getState()
    fieldsWidget(form!, "w_boxes").fields.push({ table: "policy", column: "year" })
    await amending()
    expect(screen.getByTestId("apply-amendment")).toBeDisabled()

    fireEvent.change(screen.getByRole("textbox", { name: "Year" }), { target: { value: "2028" } })
    expect(screen.getByTestId("apply-amendment")).toBeEnabled()
    act(() => void window.dispatchEvent(new Event("pagehide")))

    expect(window.localStorage.getItem(amendmentKey("motor", "ana@example.com", "Q-000001/1"))).toContain("2028")
    cleanup()
    await opened()
    expect(screen.getByTestId("notice-offered")).toHaveTextContent("that was not applied.")
  })

  it("names the changes at quote it leaves out of date", async () => {
    await amending(BOUND, QUOTE, ["Q-000001/2", "Q-000001/3"])
    expect(screen.getByTestId("notice-leaves")).toHaveTextContent("Applying this puts Q-000001/2, Q-000001/3 out of date.")
  })

  it("says one had no answer and sends it again, Cancel off meanwhile", async () => {
    await amending()
    type("CA")
    vi.mocked(amendAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app", new TypeError("Failed to fetch")))
    fireEvent.click(screen.getByTestId("apply-amendment"))

    const notice = await screen.findByTestId("notice-unanswered")
    expect(button("Cancel")).toBeDisabled()
    vi.mocked(amendAppQuote).mockResolvedValue({ opened: answer({ ...BOUND, version: 2 }), check: null })
    fireEvent.click(within(notice).getByRole("button", { name: "Try again" }))

    expect(await screen.findByText("Amended Q-000001/1")).toBeInTheDocument()
    const [[, , first], [, , second]] = vi.mocked(amendAppQuote).mock.calls
    expect(second).toEqual(first)
  })

  it("says what it was refused for, and offers the newest alone when the quote moved on", async () => {
    await amending()
    type("CA")
    const refuse = (error_code: string, extra: object) => vi.mocked(amendAppQuote).mockRejectedValueOnce(new ApiError("HTTP 409", 409, "no", {}, { message: "It has changed.", error_code, ...extra }))
    refuse("quote_not_ready", { failing: ["policy · State needs one of its allowed values"] })
    fireEvent.click(screen.getByTestId("apply-amendment"))
    expect(await screen.findByTestId("notice-not-ready")).toHaveTextContent("Not amended: policy · State needs one of its allowed values.")

    refuse("stale_quote", {})
    fireEvent.click(screen.getByTestId("apply-amendment"))
    const conflict = await screen.findByTestId("notice-conflict")
    expect(conflict).toHaveTextContent("It has changed. Your changes are still on the sheets.")
    expect(within(conflict).getAllByRole("button").map((each) => each.textContent)).toEqual(["Open the newest", ""])
  })

  it("keeps one as it is typed, asks before leaving it, and offers it back", async () => {
    await amending()
    type("CA")
    const key = amendmentKey("motor", "ana@example.com", "Q-000001/1")
    await vi.waitFor(() => expect(window.localStorage.getItem(key)).toContain("CA"))
    act(() => void navigate("/"))
    expect(await screen.findByTestId("question")).toHaveTextContent("Your amendment of this quote is not applied.")
    confirmQuestion("Cancel")
    cleanup()

    await opened()
    const notice = screen.getByTestId("notice-offered")
    expect(notice).toHaveTextContent("that was not applied.")
    fireEvent.click(within(notice).getByRole("button", { name: "Restore it" }))
    expect(await screen.findByTestId("quote-amending")).toBeInTheDocument()
    expect(useWorkbenchPreviewStore.getState().quote.policy[0].state).toBe("CA")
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
    await amending()
    type("CA")
    const key = amendmentKey("motor", "ana@example.com", "Q-000001/1")
    await vi.waitFor(() => expect(window.localStorage.getItem(key)).toContain("CA"))
    // Cancelled, or applied, in the other tab.
    window.localStorage.removeItem(key)

    leave()

    expect(window.localStorage.getItem(key)).toContain("CA")
  })

  it("keeps nothing of one cancelled as its page goes", async () => {
    await amending()
    type("CA")
    const key = amendmentKey("motor", "ana@example.com", "Q-000001/1")
    await vi.waitFor(() => expect(window.localStorage.getItem(key)).toContain("CA"))
    act(() => useOpenQuoteStore.getState().stopAmending())

    cleanup()

    expect(window.localStorage.getItem(key)).toBeNull()
  })

  it("shows an amendment in History: its reason, what it changed, the premium it kept and what failed", async () => {
    vi.mocked(fetchAppQuoteActivity).mockResolvedValue({
      entries: [{
        action: "amended", actor: "ana", at: "2026-10-12T12:00:00Z", version: 2, assignee: null, note: null, reason: "Broker asked", priced_release: null, charge: null,
        changes: [{ table: "policy", row: null, column: "state", before: "NY", after: "CA", added: null, removed: null }],
        kept: [MOVED], fails: CHECK.fails, problem: null,
      }],
      source: null,
      derived: [],
    })
    await opened()
    fireEvent.click(button("History"))
    const entry = await screen.findByTestId("activity-amended")
    expect(entry).toHaveTextContent("ana amended it: Broker asked")
    expect(within(entry).getByTestId("amended-changes")).toHaveTextContent(/policy · state: NY → CA/i)
    expect(within(entry).getByTestId("amended-asked").textContent).toBe("Full-term premium kept at 120.00, priced at 130.00policy.State needs a value")
  })
})
