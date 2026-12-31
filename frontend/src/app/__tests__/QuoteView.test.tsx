/**
 * A quote in the underwriter app (specs/workbench): its bar and line, an alternative made as
 * it is asked for and taken to its own address, Duplicate, Renew and Save as new opening the
 * New quote window over the quote, marking final and amending, binding and undoing it, what a save or Mark final was
 * refused for, the notices of what stands in the way and what each offers, leaving with
 * unsaved values, the keyboard, History, and assigning.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"

vi.mock("../../api/app", () => ({
  changeAppQuote: vi.fn(),
  changeAppQuoteOnce: vi.fn(),
  createAppQuote: vi.fn(),
  fetchAppPolicy: vi.fn(),
  fetchAppPeople: vi.fn(),
  fetchAppQuoteActivity: vi.fn(),
  openAppQuote: vi.fn(),
  editAppQuote: vi.fn(async () => ({ editor: "ana@example.com", lease_seconds: 180 })),
  releaseAppQuote: vi.fn(async () => {}),
  saveAppQuote: vi.fn(),
}))

import { changeAppQuote, changeAppQuoteOnce, createAppQuote, editAppQuote, fetchAppPeople, fetchAppPolicy, fetchAppQuoteActivity, openAppQuote, releaseAppQuote, saveAppQuote } from "../../api/app"
import { ApiError } from "../../api/client"
import type { WorkbenchAppQuote, WorkbenchAppQuoteActivityEntry } from "../../api/types"
import ToastContainer from "../../components/Toast"
import useToastStore from "../../stores/useToastStore"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore from "../../stores/useWorkbenchPricingStore"
import useWorkbenchViewStore from "../../stores/useWorkbenchViewStore"
import { transactionTable, detailsTable, fieldsWidget, sheetForm, stubLayout } from "../../workbench/__tests__/fixtures"
import NewQuoteWindow from "../NewQuoteWindow"
import { draftKey, EDIT_RENEW_MS, writeDraft } from "../quoteValues"
import QuoteView from "../QuoteView"
import { dayText } from "../../utils/isoDate"
import { navigate, setLeaveGuard, type AppRoute } from "../route"
import QuestionDialog from "../../components/QuestionDialog"
import useQuestionStore from "../../stores/useQuestionStore"
import useAppStore from "../useAppStore"
import useNewQuoteStore from "../useNewQuoteStore"
import useOpenQuoteStore from "../useOpenQuoteStore"
import usePolicyStore from "../usePolicyStore"
import { answer, appQuote, changed, changeQuote, charging, policyOf, release, TABLES, VALUES } from "./fixtures"
import { ServerUnreachableError } from "../../api/transportErrors"

type QuoteRoute = Extract<AppRoute, { page: "quote" }>

const QUOTE: QuoteRoute = { page: "quote", reference: "Q-000001", option: 1, mode: "edit" }

function show(route: QuoteRoute) {
  return render(
    <>
      <QuoteView route={route} />
      <NewQuoteWindow />
      <QuestionDialog />
      <ToastContainer />
    </>,
  )
}

const opened = async (route: QuoteRoute = QUOTE) => {
  const view = show(route)
  await screen.findByTestId("quote-line")
  return view
}

const type = (value: string) => act(() => useWorkbenchPreviewStore.getState().setCell("policy", 0, "state", value))
/** Key `value` into the New quote window's field labelled `label`, committed as leaving it commits it. */
const key = (label: string, value: string) => {
  const field = within(screen.getByTestId("new-quote-window")).getByRole("textbox", { name: label })
  fireEvent.change(field, { target: { value } })
  fireEvent.blur(field)
}
const confirmQuestion = (label: string) => fireEvent.click(within(screen.getByTestId("question")).getByRole("button", { name: label }))
const stale = () =>
  new ApiError("HTTP 409", 409, "moved", {}, { message: "Q-000001/1 has changed since you opened it: jo saved it at 10:05 UTC on 12 Oct 2026.", error_code: "stale_quote", quote: appQuote({ version: 2 }) })
const entry = (action: WorkbenchAppQuoteActivityEntry["action"], actor: string, carried: Partial<WorkbenchAppQuoteActivityEntry> = {}): WorkbenchAppQuoteActivityEntry => ({
  action,
  actor,
  at: "2026-10-12T09:00:00+00:00",
  version: 1,
  assignee: null,
  note: null,
  reason: null,
  priced_release: null,
  charge: null,
  changes: [],
  kept: [],
  fails: [],
  problem: null,
  ...carried,
})

describe("QuoteView", () => {
  beforeEach(async () => {
    stubLayout()
    const sheets = sheetForm()
    // Haute's own tables first, as every release's form holds them.
    const form = { ...sheets, schema: { tables: [detailsTable(), transactionTable(), ...sheets.schema.tables] } }
    useAppStore.setState({ release, form, revision: "rev-9", people: [], releaseChanged: false })
    useQuestionStore.setState({ question: null })
    useNewQuoteStore.setState({ shown: null })
    useWorkbenchFormStore.setState({ form, status: "ready" })
    useWorkbenchViewStore.setState({ mode: "preview", underwriterApp: true, pageId: null, zoom: 1, fitted: false, viewport: null, sheet: null })
    useWorkbenchPreviewStore.setState({ quote: {}, price: null, error: null, pricing: false, readOnly: false, exporter: null })
    useWorkbenchPricingStore.setState({ quotePricer: null })
    useOpenQuoteStore.setState({ status: "idle", quote: null, base: null, pending: null, conflict: null, refusal: null, error: null, historyOpen: false, activity: null })
    useToastStore.setState({ toasts: [] })
    usePolicyStore.setState({ reference: null, policy: null, status: "idle", error: null, refusals: 0 })
    vi.mocked(fetchAppPolicy).mockImplementation(async (reference) => policyOf([appQuote({ reference, stage: "bound" })]))
    vi.mocked(fetchAppPeople).mockResolvedValue({ people: ["jo@example.com"] })
    vi.mocked(fetchAppQuoteActivity).mockResolvedValue({ entries: [], source: null, derived: [] })
    await navigate("/quotes/Q-000001/1/edit", { force: true })
  })

  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    setLeaveGuard(null)
    window.localStorage.clear()
    window.sessionStorage.clear()
  })

  it("shows who saved it, saying nothing of a price, and saves on Ctrl+S", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockResolvedValue(answer({ version: 2 }))
    await opened()

    const line = screen.getByTestId("quote-line")
    expect(line).toHaveTextContent("by ana@example.com")
    expect(line).not.toHaveTextContent(/priced/i)
    expect(line).not.toHaveTextContent("Revision")
    expect(screen.getByTestId("stage-draft")).toBeInTheDocument()
    expect(screen.getByTestId("save-quote")).toBeDisabled()
    type("CA")
    expect(screen.getByTestId("quote-unsaved")).toBeInTheDocument()
    fireEvent.keyDown(window, { key: "s", ctrlKey: true })

    await vi.waitFor(() => expect(saveAppQuote).toHaveBeenCalled())
    expect(await screen.findByText("Saved Q-000001/1")).toBeInTheDocument()
  })

  it("asks before leaving with unsaved values, and stays on Cancel", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    await opened()
    type("CA")

    let left: ReturnType<typeof navigate> = Promise.resolve("moved")
    act(() => {
      left = navigate("/")
    })
    expect(await screen.findByTestId("question")).toHaveTextContent("Leave without saving?")
    confirmQuestion("Cancel")
    expect(await left).toBe("kept")
    expect(window.location.pathname).toBe("/quotes/Q-000001/1/edit")
  })

  describe("a field still being typed in", () => {
    const YEAR_KEPT = draftKey("motor", "ana@example.com", "Q-000001/1")
    /** The quote open, and its year typed in a field of its sheet that is not left. */
    const typingAYear = async (held: Parameters<typeof answer>[1] = {}) => {
      fieldsWidget(useAppStore.getState().form!, "w_boxes").fields.push({ table: "policy", column: "year" })
      vi.mocked(openAppQuote).mockResolvedValue(answer({}, held))
      await opened()
      expect(screen.getByTestId("save-quote")).toBeDisabled()
      fireEvent.change(screen.getByRole("textbox", { name: "Year" }), { target: { value: "2028" } })
    }

    it("counts as unsaved, and is asked about and put on the sheets before the quote is left", async () => {
      await typingAYear()
      expect(screen.getByTestId("quote-unsaved")).toBeInTheDocument()
      expect(screen.getByTestId("save-quote")).toBeEnabled()

      let left: ReturnType<typeof navigate> = Promise.resolve("moved")
      act(() => {
        left = navigate("/")
      })
      expect(await screen.findByTestId("question")).toHaveTextContent("Leave without saving?")
      confirmQuestion("Leave")

      expect(await left).toBe("moved")
      cleanup()
      expect(window.localStorage.getItem(YEAR_KEPT)).toContain("2028")
    })

    it("is saved by one press of Save, the first thing typed on the quote", async () => {
      vi.mocked(saveAppQuote).mockResolvedValue(answer({ version: 2 }))
      await typingAYear({ values: {} })
      expect(screen.getByTestId("save-quote")).toBeEnabled()

      // As a browser presses it: the field is left first.
      fireEvent.blur(screen.getByRole("textbox", { name: "Year" }))
      fireEvent.click(screen.getByTestId("save-quote"))

      await vi.waitFor(() => expect(saveAppQuote).toHaveBeenCalled())
      expect(vi.mocked(saveAppQuote).mock.lastCall).toContainEqual(expect.objectContaining({ values: expect.objectContaining({ policy: [{ year: "2028" }] }) }))
    })

    it("warns as the tab closes, and is kept as it goes", async () => {
      await typingAYear()
      const closing = new Event("beforeunload", { cancelable: true })
      act(() => void window.dispatchEvent(closing))
      expect(closing.defaultPrevented).toBe(true)

      act(() => void window.dispatchEvent(new Event("pagehide")))
      expect(window.localStorage.getItem(YEAR_KEPT)).toContain("2028")
    })

    it("is kept as someone else takes the quote", async () => {
      await typingAYear()
      const detail = { message: "jo@example.com is editing Q-000001/1.", error_code: "quote_being_edited", editor: "jo@example.com" }
      vi.mocked(editAppQuote).mockRejectedValueOnce(new ApiError("HTTP 409", 409, detail.message, { detail }, detail))
      await act(async () => useOpenQuoteStore.getState().keepEditing())

      expect(screen.getByTestId("notice-editing")).toHaveTextContent("What you typed is kept in this browser.")
      expect(window.localStorage.getItem(YEAR_KEPT)).toContain("2028")
    })

    it("is none of the quote's in the New quote window over it", async () => {
      vi.mocked(openAppQuote).mockResolvedValue(answer())
      await opened()
      act(() => useNewQuoteStore.getState().openNew())
      const field = within(await screen.findByTestId("new-quote-window")).getByRole("textbox", { name: /reference/i })
      fireEvent.change(field, { target: { value: "Q-000009" } })

      expect(screen.queryByTestId("quote-unsaved")).toBeNull()
      const closing = new Event("beforeunload", { cancelable: true })
      act(() => void window.dispatchEvent(closing))
      expect(closing.defaultPrevented).toBe(false)
    })
  })

  it("withdraws a question about the quote when its sheets change under it, as an Import's rows land", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    await opened()
    fireEvent.click(screen.getByRole("button", { name: "Mark final" }))
    await screen.findByTestId("question")

    act(() => useWorkbenchPreviewStore.getState().setRows({ equipment: [{ item: "Crane" }] }))

    await vi.waitFor(() => expect(screen.queryByTestId("question")).toBeNull())
    expect(changeAppQuote).not.toHaveBeenCalled()
    expect(screen.getByRole("button", { name: "Mark final" })).toBeDisabled()
  })

  it("keeps unsaved values in the browser as they are typed", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    await opened()
    type("CA")

    await vi.waitFor(() => expect(window.localStorage.getItem(draftKey("motor", "ana@example.com", "Q-000001/1"))).toContain("CA"))
  })

  it("keeps no draft once what was typed is typed back to the saved values", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    await opened()
    const kept = draftKey("motor", "ana@example.com", "Q-000001/1")
    const saved = useWorkbenchPreviewStore.getState().quote.policy?.[0].state ?? ""
    type("CA")
    await vi.waitFor(() => expect(window.localStorage.getItem(kept)).toContain("CA"))

    type(String(saved))

    await vi.waitFor(() => expect(window.localStorage.getItem(kept)).toBeNull())
  })

  it("marks a priced quote final once asked, and amends it giving a reason", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(changeAppQuote)
      .mockResolvedValueOnce(changed({ stage: "final", final_by: "ana@example.com", final_at: "2026-10-12T10:00:00+00:00", version: 2 }))
      .mockResolvedValueOnce(changed({ version: 3 }))
    await opened()

    fireEvent.click(screen.getByRole("button", { name: "Mark final" }))
    expect(screen.getByTestId("question")).toHaveTextContent("Mark Q-000001/1 final?")
    confirmQuestion("Mark final")
    expect(await screen.findByTestId("notice-final")).toHaveTextContent("Marked final by ana@example.com")
    expect(changeAppQuote).toHaveBeenCalledWith("Q-000001", 1, "final", 1, {})
    expect(screen.getByTestId("stage-final")).toBeInTheDocument()
    expect(screen.getByTestId("save-quote")).toBeDisabled()
    expect(screen.queryByRole("button", { name: "Mark final" })).toBeNull()

    fireEvent.click(screen.getByRole("button", { name: "Reopen" }))
    const reopen = within(screen.getByTestId("question")).getByRole("button", { name: "Reopen" })
    expect(reopen).toBeDisabled()
    fireEvent.change(screen.getByLabelText("Why it is being reopened"), { target: { value: "Broker asked" } })
    fireEvent.click(reopen)

    await vi.waitFor(() => expect(changeAppQuote).toHaveBeenLastCalledWith("Q-000001", 1, "reopen", 2, { reason: "Broker asked" }))
    await vi.waitFor(() => expect(screen.queryByTestId("notice-final")).toBeNull())
    expect(screen.getByTestId("stage-draft")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Mark final" })).toBeInTheDocument()
  })

  it.each([
    ["declined", "Declined by jo@example.com"],
    ["not_taken_up", "Marked not taken up by jo@example.com"],
  ] as const)("opens a quote %s read only, saying who closed it and why, and amends it", async (stage, said) => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage, closed_by: "jo@example.com", closed_at: "2026-10-12T10:00:00+00:00", closed_reason: "Outside our appetite", final_by: "ana@example.com", final_at: "2026-10-12T09:30:00+00:00" }))
    vi.mocked(changeAppQuote).mockResolvedValueOnce(changed({ version: 2 }))
    await opened()

    expect(screen.getByTestId(`notice-${stage}`)).toHaveTextContent(said)
    expect(screen.getByTestId(`notice-${stage}`)).toHaveTextContent("Outside our appetite")
    expect(screen.queryByTestId("notice-final")).toBeNull()
    expect(screen.getByTestId("save-quote")).toBeDisabled()
    for (const name of ["Mark final", "Bind"]) expect(screen.queryByRole("button", { name })).toBeNull()

    fireEvent.click(screen.getByRole("button", { name: "Reopen" }))
    fireEvent.change(screen.getByLabelText("Why it is being reopened"), { target: { value: "They came back" } })
    confirmQuestion("Reopen")
    await vi.waitFor(() => expect(changeAppQuote).toHaveBeenLastCalledWith("Q-000001", 1, "reopen", 1, { reason: "They came back" }))
    await vi.waitFor(() => expect(screen.queryByTestId(`notice-${stage}`)).toBeNull())
    expect(screen.getByRole("button", { name: "Mark final" })).toBeInTheDocument()
  })

  it("ends the decline notice after the time when no reason was given", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "declined", closed_by: "jo@example.com", closed_at: "2026-10-12T10:00:00+00:00", closed_reason: null }))
    await opened()
    const notice = screen.getByTestId("notice-declined")
    expect(notice).toHaveTextContent("Declined by jo@example.com")
    expect(notice).not.toHaveTextContent(/:$/)
  })

  it("binds a final quote once asked, and undoes it giving a reason", async () => {
    const details = { ...appQuote().details, inception_date: "2026-11-01", expiry_date: "2027-10-31" }
    const final = { stage: "final", final_by: "ana@example.com", final_at: "2026-10-12T10:00:00+00:00", details } as const
    vi.mocked(openAppQuote).mockResolvedValue(answer(final))
    vi.mocked(changeAppQuoteOnce)
      .mockResolvedValueOnce(changed({ ...final, stage: "bound", version: 2 }))
      .mockResolvedValueOnce(changed({ ...final, version: 3 }))
    await opened()

    fireEvent.click(screen.getByRole("button", { name: "Bind" }))
    expect(screen.getByTestId("question")).toHaveTextContent("Bind Q-000001/1?")
    confirmQuestion("Bind")
    expect(await screen.findByTestId("notice-bound")).toHaveTextContent("Bound by ana@example.com")
    expect(await screen.findByText("Q-000001/1 is bound")).toBeInTheDocument()
    expect(vi.mocked(changeAppQuoteOnce).mock.calls[0].slice(0, 5)).toEqual(["Q-000001", 1, "bind", 1, {}])
    expect(screen.getByTestId("stage-bound")).toHaveTextContent("Bound")
    // A bound quote is neither saved nor bound again: its bind is undone, or its details amended.
    expect(screen.getByRole("button", { name: "Amend" })).toHaveAttribute("title", "Change the quote, priced again as you type")
    for (const name of ["Bind", "Mark final"]) expect(screen.queryByRole("button", { name })).toBeNull()
    expect(screen.queryByTestId("notice-final")).toBeNull()
    expect(screen.getByTestId("save-quote")).toBeDisabled()

    fireEvent.click(screen.getByRole("button", { name: "Undo bind" }))
    const undo = within(screen.getByTestId("question")).getByRole("button", { name: "Undo bind" })
    expect(undo).toBeDisabled()
    fireEvent.change(screen.getByLabelText("Why it is being undone"), { target: { value: "A slip" } })
    fireEvent.click(undo)

    await vi.waitFor(() => expect(vi.mocked(changeAppQuoteOnce).mock.calls[1]?.slice(0, 5)).toEqual(["Q-000001", 1, "undo", 2, { reason: "A slip" }]))
    expect(await screen.findByTestId("notice-final")).toBeInTheDocument()
    expect(await screen.findByText("Q-000001/1 is final again")).toBeInTheDocument()
    expect(screen.queryByTestId("notice-bound")).toBeNull()
  })

  describe("on an MTA or a cancellation", () => {
    const MTA: QuoteRoute = { page: "quote", reference: "ABC-1", option: 2, mode: "edit" }
    /** What the change charges, each of the form's amounts worked out. */
    const worked = (kind: "mta" | "cancellation") => charging(50, kind)
    const held = (quote: WorkbenchAppQuote) => {
      const { inception_date, expiry_date, transaction_type, effective_date } = quote.details as Record<string, string>
      const asked: Record<string, string> = transaction_type === "cancellation" ? { cancellation_reason: "Sold" } : { rates_basis: "Inception" }
      return answer(quote, { values: { ...VALUES, quote_details: [{ quote_reference: "ABC-1", quote_option: String(quote.option), inception_date, expiry_date }], transaction_details: [{ transaction_type, effective_date, ...asked }] }, charge: worked(transaction_type === "cancellation" ? "cancellation" : "mta") })
    }

    it("actions it once asked, in place of marking it final, and undoes it giving a reason", async () => {
      vi.mocked(openAppQuote).mockResolvedValue(held(changeQuote()))
      const actioned = { stage: "actioned", current_option: 2, locked_by: "ana@example.com", locked_at: "2026-10-12T11:00:00+00:00", version: 2 } as const
      vi.mocked(changeAppQuoteOnce).mockResolvedValueOnce({ quote: changeQuote(actioned) }).mockResolvedValueOnce({ quote: changeQuote({ version: 3 }) })
      await opened(MTA)

      expect(screen.getByTestId("change-mta")).toHaveTextContent("MTA")
      expect(screen.getByTestId("stage-quote")).toHaveTextContent("Quote")
      for (const name of ["Mark final", "Bind", "Reopen", "Amend"]) expect(screen.queryByRole("button", { name })).toBeNull()
      fireEvent.click(screen.getByRole("button", { name: "Action" }))
      expect(screen.getByTestId("question")).toHaveTextContent(`Action ABC-1/2?It changes the policy from ${dayText("2026-08-08")}`)
      confirmQuestion("Action")

      expect(await screen.findByTestId("notice-actioned")).toHaveTextContent("Actioned by ana@example.com")
      expect(await screen.findByText("ABC-1/2 is actioned")).toBeInTheDocument()
      expect(vi.mocked(changeAppQuoteOnce).mock.calls[0].slice(0, 5)).toEqual(["ABC-1", 2, "action", 1, {}])
      expect(screen.getByTestId("save-quote")).toBeDisabled()

      fireEvent.click(screen.getByRole("button", { name: "Undo action" }))
      fireEvent.change(screen.getByLabelText("Why it is being undone"), { target: { value: "A slip" } })
      confirmQuestion("Undo action")
      expect(await screen.findByText("ABC-1/2 is at quote again")).toBeInTheDocument()
      expect(vi.mocked(changeAppQuoteOnce).mock.calls[1].slice(0, 5)).toEqual(["ABC-1", 2, "undo", 2, { reason: "A slip" }])
      expect(screen.getByRole("button", { name: "Action" })).toBeEnabled()
    })

    it("asks to action a cancellation by the day it cancels from, off while its changes are unsaved, and saves nothing of it as new", async () => {
      vi.mocked(openAppQuote).mockResolvedValue(held(changeQuote({}, "cancellation")))
      // What it charges is worked out as it opens, and again as it is typed.
      useWorkbenchPricingStore.setState({ quotePricer: async () => ({ tables: {}, sample: {}, rows_held: {}, charge: worked("cancellation") }) })
      vi.mocked(saveAppQuote).mockRejectedValue(new ApiError("HTTP 409", 409, "moved", {}, { message: "ABC-1/2 has changed since you opened it.", error_code: "stale_quote", quote: changeQuote({ version: 2 }, "cancellation") }))
      await opened(MTA)

      expect(screen.getByTestId("change-cancellation")).toHaveTextContent("Cancellation")
      await vi.waitFor(() => expect(screen.getByRole("button", { name: "Action" })).toBeEnabled())
      fireEvent.click(screen.getByRole("button", { name: "Action" }))
      expect(screen.getByTestId("question")).toHaveTextContent(`It cancels this term from ${dayText("2026-08-08")}, its values and price kept as they are. The term then takes no other change, and a renewal of it is not cancelled.`)
      fireEvent.click(within(screen.getByTestId("question")).getByRole("button", { name: "Cancel" }))

      act(() => useWorkbenchPreviewStore.getState().setCell("transaction_details", 0, "cancellation_reason", ""))
      expect(screen.getByRole("button", { name: "Validation (1)" })).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Action" })).toHaveAttribute("title", "Save your changes first")
      // Its values are the policy's, so no quote of its own is made of them.
      fireEvent.click(screen.getByTestId("save-quote"))
      await screen.findByTestId("notice-conflict")
      expect(screen.getByRole("button", { name: "Save mine as a new quote" })).toBeDisabled()
      expect(screen.getByRole("button", { name: "Save mine as a new quote" })).toHaveAttribute("title", "ABC-1/2 is a cancellation")
    })

    it("holds one out of date to reading, saying what was done since, its details still changed", async () => {
      vi.mocked(openAppQuote).mockResolvedValue(held(changeQuote({ current_option: 3, out_of_date: "ABC-1/3 was actioned since" })))
      await opened(MTA)

      expect(screen.getByTestId("notice-out-of-date")).toHaveTextContent("Out of date: ABC-1/3 was actioned since.")
      expect(screen.getByRole("button", { name: "Action" })).toBeDisabled()
      expect(screen.getByTestId("save-quote")).toBeDisabled()
      expect(useWorkbenchPreviewStore.getState().readOnly).toBe(true)
    })

    it("undoes no version a change at quote rests on, naming it, once the policy is read", async () => {
      const locked = { locked_by: "ana@example.com", locked_at: "2026-10-12T11:00:00+00:00" }
      vi.mocked(fetchAppPolicy).mockResolvedValue(policyOf([appQuote({ reference: "ABC-1", stage: "bound", ...locked, blocked_actions: { "undo bind": "Archive ABC-1/2 first" } }), changeQuote()]))
      vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "ABC-1", stage: "bound", ...locked }))
      await opened({ ...MTA, option: 1 })

      await vi.waitFor(() => expect(screen.getByRole("button", { name: "Undo bind" })).toBeDisabled())
      expect(screen.getByRole("button", { name: "Undo bind" })).toHaveAttribute("title", "Archive ABC-1/2 first")
      expect(fetchAppPolicy).toHaveBeenCalledWith("ABC-1")
    })

    it("undoes no version a later one stands on, naming it", async () => {
      vi.mocked(openAppQuote).mockResolvedValue(held(changeQuote({ stage: "actioned", current_option: 3, blocked_actions: { "undo action": "ABC-1/3 is actioned" }, locked_by: "ana@example.com", locked_at: "2026-10-12T11:00:00+00:00" })))
      const later = await opened(MTA)
      expect(screen.getByRole("button", { name: "Undo action" })).toBeDisabled()
      expect(screen.getByRole("button", { name: "Undo action" })).toHaveAttribute("title", "ABC-1/3 is actioned")
      later.unmount()

      vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "ABC-1", stage: "bound", current_option: 2, blocked_actions: { "undo bind": "ABC-1/2 is actioned" }, locked_by: "ana@example.com", locked_at: "2026-10-12T11:00:00+00:00" }))
      vi.mocked(fetchAppPolicy).mockResolvedValue(policyOf([appQuote({
        reference: "ABC-1", stage: "bound", current_option: 2, blocked_actions: { "undo bind": "ABC-1/2 is actioned" },
      })]))
      await opened({ ...MTA, option: 1 })
      expect(screen.getByRole("button", { name: "Undo bind" })).toHaveAttribute("title", "ABC-1/2 is actioned")
    })
  })

  it("offers no Bind on a draft, and says why a final quote cannot be bound", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    const view = await opened()
    expect(screen.queryByRole("button", { name: "Bind" })).toBeNull()
    view.unmount()

    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "final", final_by: "ana@example.com", final_at: "2026-10-12T10:00:00+00:00", bound_option: 2, blocked_actions: { bind: "Q-000001/2 is bound already" } }))
    const beside = await opened()
    expect(screen.getByRole("button", { name: "Bind" })).toBeDisabled()
    expect(screen.getByRole("button", { name: "Bind" })).toHaveAttribute("title", "Q-000001/2 is bound already")
    beside.unmount()

    await opened({ ...QUOTE, mode: "read" })
    expect(screen.getByRole("button", { name: "Bind" })).toHaveAttribute("title", "Open this quote with Edit on its policy's page to change it")
  })

  it("says what the server refused a bind for, the quote still final", async () => {
    const details = { ...appQuote().details, inception_date: "2026-11-01", expiry_date: "2027-10-31" }
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "final", final_by: "ana@example.com", final_at: "2026-10-12T10:00:00+00:00", details }))
    vi.mocked(changeAppQuoteOnce).mockRejectedValue(new ApiError("HTTP 409", 409, "locked", {}, { message: "Q-000001/2 is bound.", error_code: "quote_locked" }))
    await opened()

    fireEvent.click(screen.getByRole("button", { name: "Bind" }))
    confirmQuestion("Bind")

    expect(await screen.findByText(/Q-000001\/2 is bound\./)).toBeInTheDocument()
    expect(screen.queryByText(/Not marked final/)).toBeNull()
    expect(screen.getByTestId("stage-final")).toBeInTheDocument()
  })

  it("does not mark final a quote failing Validation, saying why", async () => {
    // The sheets' required State is empty.
    vi.mocked(openAppQuote).mockResolvedValue(answer({}, { values: { policy: [{ year: "2026" }] } }))
    await opened()

    const final = screen.getByRole("button", { name: "Mark final" })
    expect(final).toBeDisabled()
    expect(final).toHaveAttribute("title", "The quote does not pass Validation")
  })

  it("names each check the server refuses Mark final for, its check the one that counts", async () => {
    // Validation passes on the sheets; the server, on the quote as stored, says otherwise.
    vi.mocked(openAppQuote).mockResolvedValue(answer({}, { values: { policy: [{ year: "2026", state: "CA" }] } }))
    vi.mocked(changeAppQuote).mockRejectedValue(
      new ApiError("HTTP 409", 409, "not ready", {}, {
        message: "Q-000001/1 cannot be marked final yet: policy.State needs a value; equipment row 2.Value needs a value.",
        error_code: "quote_not_ready",
        failing: ["policy.State needs a value", "equipment row 2.Value needs a value"],
      }),
    )
    await opened()

    const final = screen.getByRole("button", { name: "Mark final" })
    expect(final).toBeEnabled()
    fireEvent.click(final)
    confirmQuestion("Mark final")

    const notice = await screen.findByTestId("notice-not-ready")
    expect(notice).toHaveTextContent("Not marked final: policy.State needs a value; equipment row 2.Value needs a value.")
    expect(within(notice).getByText("policy.State needs a value")).toBeInTheDocument()
    expect(within(notice).getByText("equipment row 2.Value needs a value")).toBeInTheDocument()
    expect(screen.getByTestId("stage-draft")).toBeInTheDocument()
    fireEvent.click(within(notice).getByRole("button", { name: "Dismiss" }))
    expect(screen.queryByTestId("notice-not-ready")).toBeNull()
  })

  it("says on Validation whether the quote on the sheets passes its checks, as it is typed", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({}, { values: { policy: [{ year: "2026" }] } }))
    await opened()

    const failing = within(screen.getByRole("toolbar", { name: "Quote toolbar" })).getByTestId("validation-button")
    expect(failing).toHaveAttribute("data-state", "failing")
    fireEvent.click(failing)
    expect(screen.getByTestId("validation-failing")).toHaveTextContent("policy · State Needs a value")

    type("CA")
    expect(screen.getByTestId("validation-button")).toHaveAttribute("data-state", "passing")
    expect(screen.queryByTestId("validation-failing")).toBeNull()
  })

  it("names each value a save was refused for, the values kept on the sheets unsaved", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockRejectedValue(
      new ApiError("HTTP 422", 422, "refused", {}, {
        message: "These values are not of their columns' types, so the quote was not saved: policy, Year.",
        error_code: "quote_values_invalid",
        cells: [
          { table: "policy", row: null, column: "Year" },
          { table: "equipment", row: 3, column: "Value" },
        ],
      }),
    )
    await opened()
    act(() => useWorkbenchPreviewStore.getState().setCell("policy", 0, "year", "abc"))
    fireEvent.click(screen.getByTestId("save-quote"))

    const notice = await screen.findByTestId("notice-invalid")
    expect(notice).toHaveTextContent("Not saved, as these values are not of their columns' types: policy, Year; equipment row 3, Value.")
    expect(screen.queryByTestId("notice-error")).toBeNull()
    expect(screen.getByTestId("quote-unsaved")).toBeInTheDocument()
  })

  it("drops a question about a quote once the page leaves it, changing nothing", async () => {
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer()).mockResolvedValueOnce(answer({ reference: "Q-000002" }))
    const view = await opened()
    fireEvent.click(screen.getByRole("button", { name: "Mark final" }))
    expect(screen.getByTestId("question")).toHaveTextContent("Mark Q-000001/1 final?")

    // Back, with the question open: another quote, at the same version, opens.
    view.rerender(
      <>
        <QuoteView route={{ page: "quote", reference: "Q-000002", option: 1, mode: "edit" }} />
        <QuestionDialog />
        <ToastContainer />
      </>,
    )
    await vi.waitFor(() => expect(screen.getByTestId("quote-reference")).toHaveTextContent("Q-000002"))

    expect(screen.queryByTestId("question")).toBeNull()
    expect(changeAppQuote).not.toHaveBeenCalled()
  })

  it("does not mark final a quote unpriced or priced on an earlier release, saying why", async () => {
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer({ priced_release: "rel-0", blocked_actions: { final: "Saved on an earlier release: save it again first" } })).mockResolvedValueOnce(answer({ priced_release: null, blocked_actions: { final: "The quote has no price yet" } }))
    const view = await opened()

    const final = screen.getByRole("button", { name: "Mark final" })
    expect(final).toBeDisabled()
    expect(final).toHaveAttribute("title", "Saved on an earlier release: save it again first")
    expect(screen.getByTestId("quote-line")).not.toHaveTextContent(/priced/i)

    view.unmount()
    await opened()
    expect(screen.getByRole("button", { name: "Mark final" })).toHaveAttribute("title", "The quote has no price yet")
    expect(screen.getByTestId("quote-line")).not.toHaveTextContent(/priced/i)
  })

  it("offers to open the newest or save the values as a new quote, keyed in the window, when the quote moved on", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockRejectedValue(stale())
    vi.mocked(createAppQuote).mockResolvedValue(answer({ reference: "DEF-2", relation: "duplicate", priced_release: null }))
    await opened()
    type("CA")
    fireEvent.click(screen.getByTestId("save-quote"))

    expect(await screen.findByTestId("notice-conflict")).toHaveTextContent("jo saved it at 10:05 UTC on 12 Oct 2026. Your changes are still on the sheets.")
    fireEvent.click(screen.getByRole("button", { name: "Save mine as a new quote" }))
    // The window over the quote, filled from the sheets, its reference blank.
    expect(screen.getByRole("dialog", { name: "Save as a new quote" })).toBeInTheDocument()
    expect(window.location.pathname).toBe("/quotes/Q-000001/1/edit")
    key("Quote reference", "DEF-2")
    key("Quote name", "Fleet, mine")
    fireEvent.click(screen.getByTestId("new-quote-create"))

    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/DEF-2/1/edit"))
    const [body, source, reference] = vi.mocked(createAppQuote).mock.calls[0]
    expect([source, reference]).toEqual([{ reference: "Q-000001", option: 1, relation: "duplicate" }, "DEF-2"])
    // The values on the sheets, unsaved ones and all, made unpriced, under the name keyed.
    expect(body.values.policy).toEqual([{ state: "CA" }])
    expect(body.values.quote_details).toEqual([{ quote_name: "Fleet, mine" }])
    expect(body).not.toHaveProperty("shown")
  })

  it("offers the newest when a save sent again had landed and the quote was changed since", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote)
      .mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
      .mockRejectedValueOnce(
        new ApiError("HTTP 409", 409, "superseded", {}, {
          message: "Your save of Q-000001/1 landed at 10:00 UTC; jo changed it at 10:05 UTC since. Open the newest to go on.",
          error_code: "write_superseded",
          landed_at: "2026-10-12T10:00:00+00:00",
          changed_by: "jo",
          changed_at: "2026-10-12T10:05:00+00:00",
        }),
      )
    await opened()
    type("CA")
    fireEvent.click(screen.getByTestId("save-quote"))
    expect(await screen.findByTestId("notice-error")).toHaveTextContent("Haute's server could not be reached.")

    fireEvent.click(screen.getByTestId("save-quote"))

    const notice = await screen.findByTestId("notice-conflict")
    expect(notice).toHaveTextContent("Your save of Q-000001/1 landed at 10:00 UTC; jo changed it at 10:05 UTC since.")
    expect(within(notice).getByRole("button", { name: "Open the newest" })).toBeInTheDocument()
    expect(useOpenQuoteStore.getState().pending).toBeNull()
  })

  it("offers a reload when the page was drawn for an earlier release", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(saveAppQuote).mockRejectedValue(new ApiError("HTTP 409", 409, "This page was drawn for another release of the app."))
    await opened()
    type("CA")
    fireEvent.click(screen.getByTestId("save-quote"))

    expect(await screen.findByTestId("notice-release")).toHaveTextContent("earlier release")
  })

  it("opens the newest from a conflict at the quote's own address, reading it once", async () => {
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer()).mockResolvedValue(answer({ version: 2 }))
    vi.mocked(saveAppQuote).mockRejectedValue(stale())
    await opened()
    type("CA")
    fireEvent.click(screen.getByTestId("save-quote"))
    fireEvent.click(within(await screen.findByTestId("notice-conflict")).getByRole("button", { name: "Open the newest" }))

    await vi.waitFor(() => expect(useOpenQuoteStore.getState().quote?.version).toBe(2))
    expect(window.location.pathname).toBe("/quotes/Q-000001/1/edit")
    expect(vi.mocked(openAppQuote).mock.calls).toEqual([
      ["Q-000001", 1],
      ["Q-000001", 1],
    ])
  })

  it("names the rows of the quote the sheets have no place for, and those they show nothing of", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({}, { dropped: ["equipment row 2 (Crane)"], unshown: ["items row 3 (Leeds)"] }))
    await opened()

    const notice = screen.getByTestId("notice-dropped")
    expect(notice).toHaveTextContent("No place on the current sheets for: equipment row 2 (Crane), items row 3 (Leeds).")
    fireEvent.click(within(notice).getByRole("button", { name: "Dismiss" }))
    expect(screen.queryByTestId("notice-dropped")).toBeNull()
  })

  it("says an archived quote is archived, its Restore the policy's page's alone", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ archived: true, archived_at: "2026-10-12T10:00:00+00:00", archived_by: "jo@example.com" }))
    await opened()

    expect(screen.getByTestId("stage-archived")).toHaveTextContent("Archived")
    expect(screen.queryByTestId("stage-draft")).toBeNull()
    expect(screen.getByTestId("notice-archived")).toHaveTextContent("Archived by jo@example.com")
    expect(screen.getByTestId("notice-archived")).toHaveTextContent("Restore it from its policy's page to change it.")
    expect(screen.queryByRole("button", { name: "Restore" })).toBeNull()
  })

  it("keeps what is done to the quote as a whole off its bar, for the policy's page", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    await opened()

    const bar = screen.getByRole("toolbar", { name: "Quote toolbar" })
    for (const name of ["More", "Duplicate", "Renew", "Create alternative", "Archive", "Copy link"]) {
      expect(within(bar).queryByRole("button", { name })).toBeNull()
    }
    expect(within(bar).getByRole("button", { name: "History" })).toBeInTheDocument()
  })

  it("offers Save once its pricing failed, saying why, never that it saves unpriced", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    await opened()

    type("CA")
    act(() => useWorkbenchPreviewStore.setState({ price: null, error: "Pricing failed: The pipeline refused it." }))

    const save = screen.getByTestId("save-quote")
    expect(save).toHaveTextContent(/^Save$/)
    expect(save).toHaveAttribute("title", "Save the quote (Ctrl+S)")
    expect(screen.getByTestId("app-pricing-error")).toHaveTextContent("Pricing failed: The pipeline refused it.")
  })

  it("offers Save for a price made since the quote was saved, or one of another release", async () => {
    vi.mocked(openAppQuote).mockResolvedValueOnce(answer()).mockResolvedValueOnce(answer({ priced_release: "rel-0" }))
    const view = await opened()
    const save = screen.getByTestId("save-quote")
    expect(save).toBeDisabled()
    expect(save).toHaveAttribute("title", "Nothing has changed since the quote was saved")

    // Priced again with the values as they are: the price kept would change.
    act(() => {
      const { price } = useWorkbenchPreviewStore.getState()
      if (price !== null) useWorkbenchPreviewStore.setState({ price: { ...price, tables: { premiums: [{ item: "Crane", premium: 130 }] } } })
    })
    expect(save).toBeEnabled()
    // As it was, but for what it charges.
    act(() => {
      const { price } = useWorkbenchPreviewStore.getState()
      if (price !== null) useWorkbenchPreviewStore.setState({ price: { ...price, tables: TABLES } })
    })
    expect(save).toBeDisabled()
    act(() => {
      const { price } = useWorkbenchPreviewStore.getState()
      if (price !== null) useWorkbenchPreviewStore.setState({ price: { ...price, charge: charging(90) } })
    })
    expect(save).toBeEnabled()

    view.unmount()
    await opened()
    expect(screen.getByTestId("save-quote")).toBeEnabled()
  })

  it("offers back values this browser kept", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    writeDraft(draftKey("motor", "ana@example.com", "Q-000001/1"), { values: { policy: [{ state: "CA" }] }, version: 0, places: {}, keptAt: new Date().toISOString(), pending: null })
    await opened()

    expect(screen.getByTestId("notice-recovered")).toHaveTextContent("not saved to the server. The quote has changed since then.")
    fireEvent.click(screen.getByRole("button", { name: "Restore them" }))
    expect(useWorkbenchPreviewStore.getState().quote).toEqual({ policy: [{ state: "CA" }] })
  })

  it("offers back a save that had no answer as one that may have been made", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    const body = { operation: "save-held-0001", form_revision: "rev-9", release: "rel-1", values: { policy: [{ state: "CA" }] }, shown: null, shown_charge: null }
    writeDraft(draftKey("motor", "ana@example.com", "Q-000001/1"), {
      values: body.values,
      version: 0,
      places: {},
      keptAt: new Date().toISOString(),
      pending: { basis: "held", write: { kind: "save", reference: "Q-000001", option: 1, version: 0, body } },
    })
    await opened()

    expect(screen.getByTestId("notice-recovered")).toHaveTextContent("whose save had no answer, so it may have been made. The quote has changed since then.")
    expect(screen.getByTestId("notice-recovered")).not.toHaveTextContent("not saved")
  })

  it("assigns the quote to someone from the people, or to a name typed", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(changeAppQuote)
      .mockResolvedValueOnce(changed({ assignee: "jo@example.com", version: 2 }))
      .mockResolvedValueOnce(changed({ assignee: "sam@example.com", version: 3 }))
    await opened()
    await screen.findByRole("option", { name: "jo@example.com" })

    fireEvent.change(screen.getByLabelText("Assigned to"), { target: { value: "jo@example.com" } })
    await vi.waitFor(() => expect(changeAppQuote).toHaveBeenCalledWith("Q-000001", 1, "assignee", 1, { assignee: "jo@example.com" }))
    fireEvent.change(screen.getByLabelText("Assigned to"), { target: { value: "" } })
    fireEvent.change(await screen.findByLabelText("Their sign-in name"), { target: { value: "sam@example.com" } })
    confirmQuestion("Assign")
    await vi.waitFor(() => expect(changeAppQuote).toHaveBeenLastCalledWith("Q-000001", 1, "assignee", 2, { assignee: "sam@example.com" }))
  })

  it("takes the details an assignment set onto the sheets from the quote, nothing unsaved by it, and what was typed kept", async () => {
    const saved = { quote_reference: "Q-000001", quote_option: "1", stage: "draft", assignee: "ana@example.com" }
    const details = (assignee: string) => ({ quote_reference: "Q-000001", quote_option: 1, stage: "draft", assignee, archived: false })
    vi.mocked(openAppQuote).mockResolvedValue(answer({}, { values: { ...VALUES, quote_details: [saved] } }))
    vi.mocked(changeAppQuote)
      .mockResolvedValueOnce(changed({ assignee: "jo@example.com", version: 2, details: details("jo@example.com") }))
      .mockResolvedValueOnce(changed({ assignee: "ana@example.com", version: 3, details: details("ana@example.com") }))
    await opened()
    await screen.findByRole("option", { name: "jo@example.com" })

    fireEvent.change(screen.getByLabelText("Assigned to"), { target: { value: "jo@example.com" } })
    await vi.waitFor(() => expect(useOpenQuoteStore.getState().base).toBe(2))
    expect(useWorkbenchPreviewStore.getState().quote.quote_details).toEqual([{ ...saved, assignee: "jo@example.com" }])
    expect(screen.queryByTestId("quote-unsaved")).toBeNull()

    type("CA")
    // A cell the app sets takes no typing.
    act(() => useWorkbenchPreviewStore.getState().setCell("quote_details", 0, "stage", "final"))
    fireEvent.change(screen.getByLabelText("Assigned to"), { target: { value: "ana@example.com" } })

    await vi.waitFor(() => expect(useOpenQuoteStore.getState().base).toBe(3))
    expect(useWorkbenchPreviewStore.getState().quote).toEqual({ policy: [{ state: "CA" }], quote_details: [saved] })
    expect(screen.getByTestId("quote-unsaved")).toBeInTheDocument()
  })

  it("reads a quote, changing nothing and holding nothing, under the bar of one opened to edit", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    await navigate("/quotes/Q-000001/1", { force: true })
    await opened({ ...QUOTE, mode: "read" })

    expect(editAppQuote).not.toHaveBeenCalled()
    expect(useWorkbenchPreviewStore.getState().readOnly).toBe(true)
    expect(screen.getByTestId("save-quote")).toBeDisabled()
    expect(screen.getByRole("button", { name: "Mark final" })).toBeDisabled()
    expect(screen.getByLabelText("Assigned to")).toBeDisabled()
    // The bar is the one a quote opened to edit has, button for button: it holds no Edit.
    const bar = within(screen.getByRole("toolbar", { name: "Quote toolbar" })).getAllByRole("button").map((button) => button.textContent)
    expect(bar).toEqual(["Save", "History", "Validation", "Mark final", "Zoom In", "Zoom Out"])
  })

  it("takes no handover note on a quote opened to read", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(fetchAppQuoteActivity).mockResolvedValue({ entries: [], source: null, derived: [] })
    await opened({ ...QUOTE, mode: "read" })
    fireEvent.click(screen.getByRole("button", { name: "History" }))

    expect(await screen.findByLabelText("Handover note")).toBeDisabled()
    expect(await useOpenQuoteStore.getState().change("note", { note: "Call back" })).toBeNull()
    expect(changeAppQuote).not.toHaveBeenCalled()
  })

  it("keeps a quote_name the app set when rows are set whole, as an Import sets them", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({}, { values: { ...VALUES, quote_details: [{ quote_name: "Fleet" }] } }))
    await opened()

    act(() => useWorkbenchPreviewStore.getState().setRows({ quote_details: [{ quote_name: "Imported name", insured: "Acme" }] }))

    expect(useWorkbenchPreviewStore.getState().quote.quote_details).toEqual([{ quote_name: "Fleet", insured: "Acme" }])
  })

  it("says why a quote opened to read takes no change: read only, and final or archived as it is", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "final", final_by: "jo@example.com", final_at: "2026-10-12T10:05:00+00:00" }))
    await opened({ ...QUOTE, mode: "read" })

    expect(screen.getByTestId("quote-read-only")).toHaveTextContent("Read only")
    expect(screen.getByTestId("notice-final")).toHaveTextContent("Marked final by jo@example.com")
    expect(screen.getByTestId("save-quote")).toHaveAttribute("title", "Open this quote with Edit on its policy's page to change it")
    expect(screen.getByRole("button", { name: "Reopen" })).toHaveAttribute("title", "Open this quote with Edit on its policy's page to change it")
  })

  it("holds a quote open to edit, renewing it while it is open and letting it go as it is left", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      vi.mocked(openAppQuote).mockResolvedValue(answer())
      const view = await opened()
      expect(editAppQuote).toHaveBeenCalledTimes(1)
      expect(useWorkbenchPreviewStore.getState().readOnly).toBe(false)

      await act(async () => {
        await vi.advanceTimersByTimeAsync(EDIT_RENEW_MS)
      })
      expect(editAppQuote).toHaveBeenCalledTimes(2)
      // Renewed and let go under the session it was taken under: this page's own.
      const sessions = vi.mocked(editAppQuote).mock.calls.map((call) => call[2])
      expect(new Set(sessions).size).toBe(1)

      // Hidden with a renewal of its session still unanswered, the page lets the quote go;
      // shown again as it was, it takes it again under a new session, which the release and
      // the renewal before say nothing of, whenever they are answered.
      let late!: (error: unknown) => void
      vi.mocked(editAppQuote).mockReturnValueOnce(new Promise((_resolve, reject) => { late = reject }))
      const before = useOpenQuoteStore.getState().keepEditing()
      // One renewal of a session at a time.
      await act(async () => useOpenQuoteStore.getState().keepEditing())
      expect(editAppQuote).toHaveBeenCalledTimes(3)
      act(() => void window.dispatchEvent(new Event("pagehide")))
      expect(releaseAppQuote).toHaveBeenLastCalledWith("Q-000001", 1, sessions[0], { keepalive: true })
      await act(async () => {
        window.dispatchEvent(Object.assign(new Event("pageshow"), { persisted: true }))
      })
      const resumed = vi.mocked(editAppQuote).mock.calls.at(-1)?.[2]
      expect(editAppQuote).toHaveBeenCalledTimes(4)
      expect(resumed).not.toBe(sessions[0])
      // The old session's renewal refused late, naming someone else: the page, holding the
      // quote under its new session, stays editable.
      const detail = { message: "jo@example.com is editing Q-000001/1.", error_code: "quote_being_edited", editor: "jo@example.com" }
      await act(async () => {
        late(new ApiError("HTTP 409", 409, detail.message, { detail }, detail))
        await before
      })
      expect(screen.queryByTestId("notice-editing")).toBeNull()
      expect(useWorkbenchPreviewStore.getState().readOnly).toBe(false)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(EDIT_RENEW_MS)
      })
      expect(vi.mocked(editAppQuote).mock.calls.at(-1)?.[2]).toBe(resumed)
      sessions[0] = resumed as string

      // A renewal answered once the page has left lets the session go again, and arms nothing.
      let renewed!: (value: { editor: string; lease_seconds: number }) => void
      vi.mocked(editAppQuote).mockReturnValueOnce(new Promise((resolve) => { renewed = resolve }))
      const renewing = useOpenQuoteStore.getState().keepEditing()
      view.unmount()
      expect(releaseAppQuote).toHaveBeenLastCalledWith("Q-000001", 1, sessions[0], {})
      const released = vi.mocked(releaseAppQuote).mock.calls.length
      renewed({ editor: "ana@example.com", lease_seconds: 180 })
      await renewing
      expect(vi.mocked(releaseAppQuote).mock.calls.length).toBe(released + 1)
      expect(vi.mocked(releaseAppQuote).mock.calls.at(-1)?.slice(0, 3)).toEqual(["Q-000001", 1, sessions[0]])
    } finally {
      vi.useRealTimers()
    }
  })

  it("renews a quote whose opening took longer than a renewal, and keeps a save's late answer read only once the quote is taken", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      let opens!: (value: ReturnType<typeof answer>) => void
      vi.mocked(openAppQuote).mockReturnValue(new Promise((resolve) => { opens = resolve }))
      show(QUOTE)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(EDIT_RENEW_MS + 1000)
      })
      expect(editAppQuote).toHaveBeenCalledTimes(1)
      await act(async () => opens(answer()))
      await screen.findByTestId("quote-line")
      await act(async () => {
        await vi.advanceTimersByTimeAsync(EDIT_RENEW_MS)
      })
      expect(editAppQuote).toHaveBeenCalledTimes(2)

      // A save under way as someone else takes the quote: its answer leaves the sheets read only.
      let saves!: (value: ReturnType<typeof answer>) => void
      vi.mocked(saveAppQuote).mockReturnValue(new Promise((resolve) => { saves = resolve }))
      type("CA")
      const saving = useOpenQuoteStore.getState().save()
      await vi.waitFor(() => expect(saveAppQuote).toHaveBeenCalled())
      const detail = { message: "jo@example.com is editing Q-000001/1.", error_code: "quote_being_edited", editor: "jo@example.com" }
      vi.mocked(editAppQuote).mockRejectedValueOnce(new ApiError("HTTP 409", 409, detail.message, { detail }, detail))
      await act(async () => useOpenQuoteStore.getState().keepEditing())
      await act(async () => {
        saves(answer({ version: 2 }, { values: { policy: [{ state: "CA" }] } }))
        await saving
      })
      expect(useWorkbenchPreviewStore.getState().readOnly).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })

  it("opens a quote someone else is editing read only, naming them, and holds it read only once its lease is taken", async () => {
    const detail = { message: "jo@example.com is editing Q-000001/1.", error_code: "quote_being_edited", editor: "jo@example.com" }
    const taken = () => new ApiError("HTTP 409", 409, detail.message, { detail }, detail)
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    vi.mocked(editAppQuote).mockRejectedValueOnce(taken())
    const view = await opened()

    expect(screen.getByTestId("notice-editing")).toHaveTextContent("jo@example.com is editing this quote, so it is open read only.")
    // Nothing was typed, so nothing is said to be kept.
    expect(screen.getByTestId("notice-editing")).not.toHaveTextContent("What you typed")
    expect(useWorkbenchPreviewStore.getState().readOnly).toBe(true)
    expect(screen.getByTestId("save-quote")).toBeDisabled()
    // Try again takes the quote once its editor has let it go.
    fireEvent.click(within(screen.getByTestId("notice-editing")).getByRole("button", { name: "Try again" }))
    await vi.waitFor(() => expect(useWorkbenchPreviewStore.getState().readOnly).toBe(false))
    expect(screen.queryByTestId("notice-editing")).toBeNull()
    vi.mocked(editAppQuote).mockRejectedValueOnce(taken())
    await act(async () => useOpenQuoteStore.getState().keepEditing())
    view.unmount()
    // Held by someone else, it is not this page's to let go.
    expect(releaseAppQuote).not.toHaveBeenCalled()

    // Held, then lost: typed values are kept as the quote turns read only.
    await opened()
    expect(screen.queryByTestId("notice-editing")).toBeNull()
    type("CA")
    vi.mocked(editAppQuote).mockRejectedValueOnce(taken())
    await act(async () => useOpenQuoteStore.getState().keepEditing())

    expect(screen.getByTestId("notice-editing")).toHaveTextContent("What you typed is kept in this browser.")
    expect(useWorkbenchPreviewStore.getState().readOnly).toBe(true)
    expect(window.localStorage.getItem(draftKey("motor", "ana@example.com", "Q-000001/1"))).toContain("CA")
  })

  it("shows the quote's name as it was made, offering nothing to rename it, its cell taking no typing", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({}, { values: { ...VALUES, quote_details: [{ quote_name: "Fleet" }] } }))
    await opened()

    expect(screen.getByTestId("quote-name")).toHaveTextContent("Fleet")
    expect(screen.queryByRole("textbox", { name: "Quote name" })).toBeNull()
    // A quote_name cell on the sheets is the app's once the quote is made.
    act(() => useWorkbenchPreviewStore.getState().setCell("quote_details", 0, "quote_name", "Fleet renewal"))
    expect(useWorkbenchPreviewStore.getState().quote.quote_details).toEqual([{ quote_name: "Fleet" }])
    expect(screen.queryByTestId("quote-unsaved")).toBeNull()
  })

  it("shows the history: the note, the related quotes and what was done, newest first", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ version: 3, relation: "renewal", source_reference: "Q-000000", source_option: 1, source_label: "Q-000000/1" }))
    vi.mocked(fetchAppQuoteActivity).mockResolvedValue({
      entries: [
        entry("created", "ana@example.com"),
        entry("saved", "jo@example.com", { version: 2, priced_release: "rel-1" }),
        entry("reopened", "jo@example.com", { version: 3, reason: "Broker asked" }),
      ],
      source: { reference: "Q-000000", option: 1, label: "Q-000000/1", relation: "renewal" },
      derived: [{ reference: "Q-000001", option: 2, label: "Q-000001/2", relation: "alternative" }],
    })
    vi.mocked(changeAppQuote).mockResolvedValue(changed({ version: 3, note: "Call the broker", note_by: "ana@example.com", note_at: "2026-10-12T11:00:00+00:00" }))
    await opened()

    fireEvent.click(screen.getByRole("button", { name: "History" }))
    const panel = await screen.findByTestId("quote-history")
    expect(await within(panel).findByText("jo@example.com saved it")).toBeInTheDocument()
    expect(within(panel).getByText("ana@example.com made it as a renewal of Q-000000/1")).toBeInTheDocument()
    expect(within(panel).getByText("jo@example.com reopened it: Broker asked")).toBeInTheDocument()
    expect(within(panel).getAllByTestId(/^activity-/).map((item) => item.dataset.testid)).toEqual(["activity-reopened", "activity-saved", "activity-created"])
    expect(within(panel).getByRole("link", { name: "Q-000000/1" })).toHaveAttribute("href", "/quotes/Q-000000/1")
    expect(within(panel).getByRole("link", { name: "Q-000001/2" })).toHaveAttribute("href", "/quotes/Q-000001/2")
    expect(within(panel).queryByText(/Revision/)).toBeNull()

    fireEvent.change(within(panel).getByLabelText("Handover note"), { target: { value: "Call the broker" } })
    fireEvent.click(within(panel).getByRole("button", { name: "Save note" }))
    await vi.waitFor(() => expect(changeAppQuote).toHaveBeenCalledWith("Q-000001", 1, "note", 3, { note: "Call the broker" }))
    expect(await within(panel).findByText(/By ana@example.com/)).toBeInTheDocument()
  })

  it.each([
    ["a quote", appQuote(), { total: 125.5, premium_override: null, reason: null }, ["Charges 125.50"]],
    ["an MTA with its premium typed over", changeQuote(), { total: -20, premium_override: -40, reason: "Agreed with the broker" }, ["Charges -20.00", "Premium override: -40.00", "Agreed with the broker"]],
    ["a cancellation, by what goes back", changeQuote({}, "cancellation"), { total: -454.11, premium_override: -480, reason: "Goodwill" }, ["Refunds 454.11", "Premium override: 480.00", "Goodwill"]],
    ["a cancellation with something to pay", changeQuote({}, "cancellation"), { total: 12, premium_override: null, reason: null }, ["Charges 12.00"]],
    ["a save that worked nothing out", appQuote(), { total: null, premium_override: null, reason: null }, []],
  ] as const)("says in the history what each save of %s charged", async (_what, quote, charge, said) => {
    vi.mocked(openAppQuote).mockResolvedValue(answer(quote))
    const saved = entry("saved", "jo@example.com", { charge: { ...charge } })
    vi.mocked(fetchAppQuoteActivity).mockResolvedValue({ entries: [saved], source: null, derived: [] })
    await opened()

    fireEvent.click(screen.getByRole("button", { name: "History" }))
    const shown = await screen.findByTestId("activity-saved")
    expect(within(shown).queryAllByRole("listitem").map((item) => item.textContent)).toEqual(said)
  })

  it("says why a quote could not be opened, with the way back", async () => {
    vi.mocked(openAppQuote).mockRejectedValue(new ApiError("HTTP 404", 404, "The app keeps no quote Q-000001/1."))
    show(QUOTE)

    // Named by its address while it opens, and where there is none.
    expect(screen.getByTestId("quote-reference")).toHaveTextContent("Q-000001/1")
    expect(await screen.findByRole("alert")).toHaveTextContent("The quote could not be opened: The app keeps no quote Q-000001/1.")
    expect(screen.getByTestId("quote-reference")).toHaveTextContent("Q-000001/1")
    expect(screen.getByRole("link", { name: "Back to Quotes" })).toHaveAttribute("href", "/")
  })

  it("shows one who may only read quotes the quote, saying so, with nothing that changes it", async () => {
    useAppStore.setState({ release: { ...release, can_edit: false, edit_role: "Quotes.Edit" } })
    vi.mocked(openAppQuote).mockResolvedValue(answer())
    await opened()

    expect(screen.getByTestId("notice-reader")).toHaveTextContent("changing them needs the Quotes.Edit role")
    expect(screen.getByTestId("save-quote")).toBeDisabled()
    expect(screen.getByRole("button", { name: "Mark final" })).toHaveAttribute("title", "Changing quotes needs the app's edit role")
    expect(screen.getByLabelText("Assigned to")).toBeDisabled()
    expect(screen.getByRole("combobox", { name: "State" })).toBeDisabled()
  })
})
