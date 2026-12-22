/**
 * The Quotes page (specs/workbench): the lists and the stages, Draft, Final and Bound, with
 * their counts, the list as a table of the quote list's columns, the search and filters in the
 * address, a page at a time, each row's menu of actions on the quote it names by reference
 * and option, New quote and a row's Duplicate and Renew opening the New quote window over the
 * list, its Create alternative going to the alternative's address, its Copy link, the order
 * by Reference, and what an empty, loading or failed list says.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"

vi.mock("../../api/app", () => ({
  fetchAppQuotes: vi.fn(),
  changeAppQuote: vi.fn(),
  fetchAppPeople: vi.fn(),
  openAppQuote: vi.fn(),
  editAppQuote: vi.fn(async () => ({ editor: "ana@example.com", lease_seconds: 180 })),
  releaseAppQuote: vi.fn(async () => {}),
  createAppQuote: vi.fn(),
}))

import { changeAppQuote, editAppQuote, fetchAppPeople, fetchAppQuotes, openAppQuote, type QuotesQuery } from "../../api/app"
import { ApiError } from "../../api/client"
import type { WorkbenchAppQuote, WorkbenchAppQuotesResponse } from "../../api/types"
import ToastContainer from "../../components/Toast"
import useToastStore from "../../stores/useToastStore"
import { detailsTable, sheetForm } from "../../workbench/__tests__/fixtures"
import NewQuoteWindow from "../NewQuoteWindow"
import QuotesPage from "../QuotesPage"
import { navigate, quotesQueryOf, setLeaveGuard } from "../route"
import useAppStore from "../useAppStore"
import useNewQuoteStore from "../useNewQuoteStore"
import useQuoteListStore from "../useQuoteListStore"
import { answer, appQuote, changeQuote, release } from "./fixtures"

const MINE: QuotesQuery = quotesQueryOf("")
const page = (quotes: WorkbenchAppQuote[], next: string | null = null): WorkbenchAppQuotesResponse => ({
  quotes,
  next_cursor: next,
  counts: { mine: quotes.length, team: 5, archived: 1, draft: 2, final: 3, bound: 4 },
})

/** Pick `item` from the menu of the row of the quote labelled `label`. */
async function pick(label: string, item: string) {
  fireEvent.click(await screen.findByRole("button", { name: `Actions for ${label}` }))
  fireEvent.click(screen.getByRole("menuitem", { name: item }))
}

function show(query: QuotesQuery = MINE) {
  return render(
    <>
      <QuotesPage query={query} />
      <NewQuoteWindow />
      <ToastContainer />
    </>,
  )
}

describe("QuotesPage", () => {
  beforeEach(async () => {
    const sheets = sheetForm()
    const form = { ...sheets, schema: { tables: [detailsTable({ broker: "Placing broker" }), ...sheets.schema.tables] } }
    useAppStore.setState({ release, form, revision: "rev-9", people: [] })
    useQuoteListStore.setState({ query: null, quotes: [], counts: {}, next: null, status: "idle", error: null, loadingMore: false })
    useToastStore.setState({ toasts: [] })
    useNewQuoteStore.setState({ shown: null })
    vi.mocked(fetchAppPeople).mockResolvedValue({ people: ["ana@example.com", "jo@example.com"] })
    await navigate("/", { force: true })
  })

  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
    vi.unstubAllGlobals()
    setLeaveGuard(null)
    window.sessionStorage.clear()
  })

  it("lists the quotes under their details' columns, with the lists' and stages' counts", async () => {
    const details = { quote_reference: "Q-000001", quote_option: 1, quote_name: "Fleet", insured: "Acme", broker: "Marsh", inception_date: "2026-11-01" }
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote({ details, stage: "final" }), appQuote({ reference: "Q-000002", title: "CA", assignee: "jo@example.com", stage: "draft" })]))
    show()

    const row = await screen.findByTestId("quote-row-Q-000001/1")
    expect(within(row).getByText("Fleet")).toBeInTheDocument()
    expect(within(row).getByText("Acme")).toBeInTheDocument()
    expect(within(row).getByText("Marsh")).toBeInTheDocument()
    expect(within(row).getByText(/2026/)).not.toHaveTextContent("2026-11-01")
    expect(within(row).getByText("You")).toBeInTheDocument()
    expect(within(row).getByTestId("stage-final")).toBeInTheDocument()
    // The reference is the quote's label, opening nothing: Read and Edit open it.
    expect(within(row).getByText("Q-000001/1")).toBeInTheDocument()
    expect(within(row).queryByRole("link")).toBeNull()
    expect(within(screen.getByTestId("quote-row-Q-000002/1")).getByText("jo@example.com")).toBeInTheDocument()
    for (const header of ["Quote reference", "Quote name", "Insured", "Placing broker", "Inception date", "Stage", "With", "Saved"]) {
      expect(screen.getByRole("columnheader", { name: header })).toBeInTheDocument()
    }
    expect(screen.getByTestId("list-team")).toHaveTextContent("5")
    // The stages are Draft, Final and Bound.
    expect(screen.getByTestId("stage-filter-draft")).toHaveTextContent("2")
    expect(screen.getByTestId("stage-filter-final")).toHaveTextContent("3")
    expect(screen.getByTestId("stage-filter-bound")).toHaveTextContent("4")
    expect(screen.queryByTestId("stage-filter-priced")).toBeNull()
    expect(fetchAppQuotes).toHaveBeenCalledWith(MINE)
    // The search says what it finds as the release's form names it.
    expect(screen.getByLabelText("Search quotes")).toHaveAttribute("placeholder", "Search quote reference, name… ( / )")
  })

  it("names the quote's reference as the release's form names it: its list's heading, its order, its search, its alternative and its window's field", async () => {
    const sheets = sheetForm()
    const form = { ...sheets, schema: { tables: [detailsTable({ broker: "Placing broker" }, "policy_number"), ...sheets.schema.tables] } }
    useAppStore.setState({ form })
    const details = { policy_number: "ABC 1", quote_option: 2, quote_name: "Fleet", insured: "Acme" }
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote({ reference: "ABC 1", option: 2, details })]))
    vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "ABC 1", option: 2 }, { values: { quote_details: [{ policy_number: "ABC 1", quote_option: "2", quote_name: "Fleet", insured: "Acme" }] } }))
    show()
    await screen.findByTestId("quote-row-ABC 1/2")

    expect(screen.getByRole("columnheader", { name: "Policy number" })).toBeInTheDocument()
    expect(screen.queryByRole("columnheader", { name: "Quote reference" })).toBeNull()
    expect(within(screen.getByRole("combobox", { name: "Order" })).getAllByRole("option").map((option) => [option.textContent, (option as HTMLOptionElement).value])).toEqual([
      ["Newest saved", "saved"],
      ["Policy number", "reference"],
      ["Insured", "insured"],
    ])
    expect(screen.getByLabelText("Search quotes")).toHaveAttribute("placeholder", "Search policy number, name… ( / )")

    fireEvent.click(screen.getByRole("button", { name: "Actions for ABC 1/2" }))
    expect(screen.getByRole("menuitem", { name: "Create alternative" })).toHaveAttribute("title", "A new option under this policy number, from this quote's values")
    fireEvent.click(screen.getByRole("menuitem", { name: "Create alternative" }))

    // The window's field is labelled so, holding the source's reference, which takes no typing; the route's is unchanged.
    const window_ = await screen.findByRole("dialog", { name: "Alternative of ABC 1/2" })
    await vi.waitFor(() => expect(within(window_).getByRole("textbox", { name: "Quote name" })).toHaveValue("Fleet"))
    expect(within(window_).getByRole("textbox", { name: "Policy number" })).toHaveValue("ABC 1")
    expect(within(window_).getByRole("textbox", { name: "Policy number" })).toBeDisabled()
    expect(within(window_).queryByRole("textbox", { name: "Quote reference" })).toBeNull()
    expect(openAppQuote).toHaveBeenCalledWith("ABC 1", 2)
    // The details the app set on its source, its reference under the form's name among them, are not the window's to send.
    expect(useNewQuoteStore.getState().shown).toMatchObject({ reference: "ABC 1", details: { quote_name: "Fleet", insured: "Acme" } })
    expect(useNewQuoteStore.getState().shown?.details).not.toHaveProperty("policy_number")
    expect(useNewQuoteStore.getState().shown?.base.quote_details).toEqual([{ quote_name: "Fleet", insured: "Acme" }])
  })

  it("puts the list, stage, order and assignee in the address", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([]))
    show(quotesQueryOf("?view=team"))
    await screen.findByTestId("quotes-empty")

    fireEvent.click(screen.getByTestId("stage-filter-final"))
    expect(window.location.search).toBe("?view=team&stage=final")
    fireEvent.change(screen.getByLabelText("Order"), { target: { value: "insured" } })
    expect(window.location.search).toContain("sort=insured")
    await screen.findByRole("option", { name: "jo@example.com" })
    fireEvent.change(screen.getByLabelText("Assigned to"), { target: { value: "jo@example.com" } })
    expect(window.location.search).toContain("assignee=jo%40example.com")
    fireEvent.click(screen.getByTestId("list-archived"))
    expect(window.location.search).toBe("?view=archived")
  })

  it("puts the search in the address after a pause, and takes one reached from the address", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      vi.mocked(fetchAppQuotes).mockResolvedValue(page([]))
      const { rerender } = show()
      fireEvent.change(screen.getByLabelText("Search quotes"), { target: { value: "acme" } })
      expect(window.location.search).toBe("")
      await act(async () => vi.advanceTimersByTime(300))
      expect(window.location.search).toBe("?q=acme")

      rerender(<QuotesPage query={quotesQueryOf("?q=fleet")} />)
      expect(screen.getByLabelText("Search quotes")).toHaveValue("fleet")
    } finally {
      vi.useRealTimers()
    }
  })

  it("says why a list is empty: nothing yet, nothing matching, nothing archived", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([]))
    show()
    expect(await screen.findByTestId("quotes-empty")).toHaveTextContent("No quotes are with you yet.")
    cleanup()

    show(quotesQueryOf("?q=zzz"))
    expect(await screen.findByTestId("quotes-empty")).toHaveTextContent("No quotes match.")
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }))
    expect(window.location.search).toBe("")
    cleanup()

    show(quotesQueryOf("?view=archived"))
    expect(await screen.findByTestId("quotes-empty")).toHaveTextContent("Nothing is archived.")
  })

  it("says why the list could not be read, and reads it again on Retry", async () => {
    vi.mocked(fetchAppQuotes).mockRejectedValueOnce(new ApiError("HTTP 500", 500, "The store is down")).mockResolvedValue(page([appQuote()]))
    show()

    expect(await screen.findByRole("alert")).toHaveTextContent("The quotes could not be read: The store is down")
    fireEvent.click(screen.getByRole("button", { name: "Retry" }))
    expect(await screen.findByTestId("quote-row-Q-000001/1")).toBeInTheDocument()
  })

  it("loads the next page on Load more", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValueOnce(page([appQuote()], "next-1")).mockResolvedValueOnce(page([appQuote({ reference: "Q-000002" })]))
    show()

    fireEvent.click(await screen.findByRole("button", { name: "Load more" }))

    expect(await screen.findByTestId("quote-row-Q-000002/1")).toBeInTheDocument()
    expect(fetchAppQuotes).toHaveBeenLastCalledWith(MINE, "next-1")
    expect(screen.getByText("2 quotes")).toBeInTheDocument()
  })

  it("says with a tick or a cross whether each quote as saved passes every check, and names its menu Actions", async () => {
    const details = appQuote().details
    vi.mocked(fetchAppQuotes).mockResolvedValue(
      page([
        appQuote({ reference: "Q-000001", details: { ...details, validation_passed: true } }),
        appQuote({ reference: "Q-000002", details: { ...details, validation_passed: false } }),
        appQuote({ reference: "Q-000003" }),
      ]),
    )
    show()

    const passed = await screen.findByTestId("quote-row-Q-000001/1")
    expect(screen.getByRole("columnheader", { name: "Validation" })).toBeInTheDocument()
    expect(within(passed).getByRole("img", { name: "Validation passed" })).toBeInTheDocument()
    expect(within(passed).queryByRole("img", { name: "Validation failed" })).toBeNull()
    expect(within(screen.getByTestId("quote-row-Q-000002/1")).getByRole("img", { name: "Validation failed" })).toBeInTheDocument()
    // A quote whose row holds no validation_passed says neither.
    expect(within(screen.getByTestId("quote-row-Q-000003/1")).queryByRole("img")).toBeNull()
    expect(within(passed).getByRole("button", { name: "Actions for Q-000001/1" })).toHaveTextContent("Actions")
  })

  it("reads a quote from its row's Read and edits it from Edit, the row itself opening nothing, and duplicates one in the window", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote({ reference: "ABC 1", option: 2, version: 3 })]))
    vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "ABC 1", option: 2 }, { values: { quote_details: [{ insured: "Acme" }] } }))
    show()

    const row = await screen.findByTestId("quote-row-ABC 1/2")
    fireEvent.click(within(row).getByText("ABC 1/2"))
    fireEvent.click(within(row).getByText("Fleet"))
    expect(window.location.pathname).toBe("/")
    // Read, Edit and the menu show whether or not the row is hovered.
    expect(within(row).getByRole("button", { name: "Actions for ABC 1/2" })).toBeInTheDocument()
    fireEvent.click(within(row).getByRole("button", { name: "Read ABC 1/2" }))
    expect(window.location.pathname).toBe("/quotes/ABC%201/2")
    await navigate("/", { force: true })
    fireEvent.click(within(await screen.findByTestId("quote-row-ABC 1/2")).getByRole("button", { name: "Edit ABC 1/2" }))
    // Held as the asker's first, then opened to edit.
    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/ABC%201/2/edit"))
    expect(editAppQuote).toHaveBeenCalledWith("ABC 1", 2, expect.any(String))
    await navigate("/", { force: true })
    await pick("ABC 1/2", "Duplicate")

    const window_ = await screen.findByRole("dialog", { name: "Duplicate ABC 1/2" })
    await vi.waitFor(() => expect(within(window_).getByRole("textbox", { name: "Insured" })).toHaveValue("Acme"))
    expect(openAppQuote).toHaveBeenCalledWith("ABC 1", 2)
    expect(window.location.pathname).toBe("/")
    expect(screen.getByTestId("quote-row-ABC 1/2")).toBeInTheDocument()
  })

  it("starts a renewal in the window over the list, filled from the quote and ticked as one", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote()]))
    vi.mocked(openAppQuote).mockResolvedValue(answer({}, { values: { quote_details: [{ insured: "Acme" }] } }))
    show()

    await pick("Q-000001/1", "Renew")

    const window_ = await screen.findByRole("dialog", { name: "Renew Q-000001/1" })
    await vi.waitFor(() => expect(within(window_).getByRole("textbox", { name: "Insured" })).toHaveValue("Acme"))
    expect(within(window_).getByRole("checkbox", { name: "Is renewal" })).toBeChecked()
    expect(within(window_).getByRole("textbox", { name: "Quote reference" })).toHaveValue("")
    expect(window.location.pathname).toBe("/")
  })

  it("turns off what an option bound under a quote's reference rules out, saying which", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(
      page([appQuote({ bound_option: 2, current_option: 2 }), appQuote({ option: 2, stage: "bound" }), appQuote({ reference: "Q-000002" })]),
    )
    show()

    const off = async (label: string) => {
      fireEvent.click(await screen.findByRole("button", { name: `Actions for ${label}` }))
      const items = screen.getAllByRole("menuitem").filter((item) => (item as HTMLButtonElement).disabled)
      const said = items.map((item) => [item.textContent, item.title])
      fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" })
      return said
    }

    // Beside the bound option, only it is renewed or changed and no alternative is added.
    expect(await off("Q-000001/1")).toEqual(["Renew", "Create alternative", "MTA", "Cancel policy"].map((item) => [item, "Q-000001/2 is bound"]))
    // The bound option itself is renewed and changed, and stays in the list.
    expect(await off("Q-000001/2")).toEqual([["Create alternative", "Q-000001/2 is bound"], ["Archive", "Q-000001/2 is bound"]])
    expect(await off("Q-000002/1")).toEqual([["MTA", "Bind it first"], ["Cancel policy", "Bind it first"]])
  })

  it("lists an MTA and a cancellation before its stage, and makes an MTA of a policy in the window", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(
      page([appQuote({ reference: "ABC-1", stage: "bound" }), changeQuote(), changeQuote({ option: 3 }, "cancellation"), changeQuote({ option: 4, stage: "actioned" })]),
    )
    vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "ABC-1", stage: "bound", earliest: "2026-01-01" }))
    show()

    const stages = (await screen.findAllByTestId(/^quote-row-/)).map((row) => within(row).getAllByTestId(/^(change|stage)-/).map((chip) => chip.textContent))
    expect(stages).toEqual([["Bound"], ["MTA", "Quote"], ["Cancellation", "Quote"], ["MTA", "Actioned"]])

    await pick("ABC-1/1", "MTA")
    expect(await screen.findByRole("dialog", { name: "MTA of ABC-1/1" })).toBeInTheDocument()
    expect(openAppQuote).toHaveBeenCalledWith("ABC-1", 1)
  })

  it("offers no change of a policy where the release prices none, its stages listed only while there is one", async () => {
    useAppStore.setState({ release: { ...release, previous_version: false } })
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote({ stage: "bound" })]))
    const view = show()

    fireEvent.click(await screen.findByRole("button", { name: "Actions for Q-000001/1" }))
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["Duplicate", "Renew", "Create alternative", "Archive", "Copy link"])
    expect(screen.queryByTestId("stage-filter-quote")).toBeNull()
    expect(screen.queryByTestId("stage-filter-actioned")).toBeNull()
    view.unmount()

    vi.mocked(fetchAppQuotes).mockResolvedValue({ ...page([]), counts: { mine: 0, team: 0, archived: 0, draft: 0, final: 0, bound: 0, quote: 0, actioned: 2 } })
    show({ ...MINE, view: "team" })
    expect(await screen.findByTestId("stage-filter-actioned")).toHaveTextContent("2")
    expect(screen.queryByTestId("stage-filter-quote")).toBeNull()
  })

  it("copies a quote's link", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote({ reference: "ABC 1", option: 2 })]))
    const writeText = vi.fn(async () => {})
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } })
    show()

    await pick("ABC 1/2", "Copy link")
    await vi.waitFor(() => expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/quotes/ABC%201/2`))
    expect(await screen.findByText("Link to ABC 1/2 copied")).toBeInTheDocument()
  })

  it("starts an alternative in the window over the list, filled from the quote under its reference", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote({ reference: "ABC 1", option: 2 })]))
    vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "ABC 1", option: 2 }, { values: { quote_details: [{ quote_name: "Fleet", insured: "Acme" }] } }))
    show()

    await pick("ABC 1/2", "Create alternative")

    const window_ = await screen.findByRole("dialog", { name: "Alternative of ABC 1/2" })
    await vi.waitFor(() => expect(within(window_).getByRole("textbox", { name: "Quote name" })).toHaveValue("Fleet"))
    expect(within(window_).getByRole("textbox", { name: "Quote reference" })).toHaveValue("ABC 1")
    expect(within(window_).getByRole("textbox", { name: "Quote reference" })).toBeDisabled()
    expect(openAppQuote).toHaveBeenCalledWith("ABC 1", 2)
    expect(window.location.pathname).toBe("/")
  })

  it("closes a row's menu on Escape, giving the focus back to its button", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote()]))
    show()
    const button = await screen.findByRole("button", { name: "Actions for Q-000001/1" })

    fireEvent.click(button)
    expect(screen.getByRole("menu", { name: "Actions for Q-000001/1" })).toBeInTheDocument()
    expect(screen.getByRole("menuitem", { name: "Duplicate" })).toHaveFocus()
    fireEvent.keyDown(screen.getByRole("menuitem", { name: "Duplicate" }), { key: "Escape" })

    expect(screen.queryByRole("menu")).toBeNull()
    expect(button).toHaveFocus()
    expect(window.location.pathname).toBe("/")
  })

  it("starts a new quote in the window over the list from New quote, and orders the list by Reference", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote()]))
    show()
    await screen.findByTestId("quote-row-Q-000001/1")

    expect(within(screen.getByRole("combobox", { name: "Order" })).getByRole("option", { name: "Quote reference" })).toHaveValue("reference")
    fireEvent.click(screen.getByTestId("new-quote"))

    expect(screen.getByRole("dialog", { name: "New quote" })).toBeInTheDocument()
    expect(window.location.pathname).toBe("/")
    // A key pressed in the window is the window's, not the page's.
    fireEvent.keyDown(within(screen.getByTestId("new-quote-window")).getByLabelText("Is renewal"), { key: "/" })
    expect(screen.getByLabelText("Search quotes")).not.toHaveFocus()
  })

  it("keeps one row's menu open at a time, closing one the focus leaves", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote(), appQuote({ reference: "Q-000002" })]))
    show()
    fireEvent.click(await screen.findByRole("button", { name: "Actions for Q-000001/1" }))
    expect(screen.getByRole("menu", { name: "Actions for Q-000001/1" })).toBeInTheDocument()

    // Shift+Tab to the next row's button, and Enter on it.
    const next = screen.getByRole("button", { name: "Actions for Q-000002/1" })
    act(() => next.focus())
    fireEvent.click(next)

    expect(screen.getAllByRole("menu").map((menu) => menu.getAttribute("aria-label"))).toEqual(["Actions for Q-000002/1"])
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" })
    expect(screen.queryByRole("menu")).toBeNull()
    expect(next).toHaveFocus()
  })

  it("archives a quote with Undo, which restores it", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote()]))
    vi.mocked(changeAppQuote).mockResolvedValueOnce({ quote: appQuote({ archived: true, archived_at: "2026-10-12T10:00:00+00:00", version: 2 }) }).mockResolvedValueOnce({ quote: appQuote({ version: 3 }) })
    show()

    await pick("Q-000001/1", "Archive")
    fireEvent.click(await screen.findByRole("button", { name: "Undo" }))

    await vi.waitFor(() => expect(changeAppQuote).toHaveBeenCalledTimes(2))
    expect(vi.mocked(changeAppQuote).mock.calls).toEqual([
      ["Q-000001", 1, "archive", 1, {}],
      ["Q-000001", 1, "restore", 2, {}],
    ])
  })

  it("reloads the list shown when Undo is pressed, though another than the one archived from", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote()]))
    vi.mocked(changeAppQuote).mockResolvedValueOnce({ quote: appQuote({ archived: true, archived_at: "2026-10-12T10:00:00+00:00", version: 2 }) }).mockResolvedValueOnce({ quote: appQuote({ version: 3 }) })
    const view = show()
    await pick("Q-000001/1", "Archive")
    const undo = await screen.findByRole("button", { name: "Undo" })

    const team = quotesQueryOf("?view=team")
    view.rerender(
      <>
        <QuotesPage query={team} />
        <NewQuoteWindow />
        <ToastContainer />
      </>,
    )
    await vi.waitFor(() => expect(useQuoteListStore.getState().query).toEqual(team))
    fireEvent.click(undo)

    await vi.waitFor(() => expect(changeAppQuote).toHaveBeenCalledTimes(2))
    await vi.waitFor(() => expect(vi.mocked(fetchAppQuotes).mock.calls.at(-1)?.[0]).toEqual(team))
  })

  it.each([
    ["Archive", "Q-000001/1"],
    ["Restore", "Q-000002/1"],
  ])("reloads the list showing once %s is answered, though the underwriter moved to another meanwhile", async (action, label) => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote(), appQuote({ reference: "Q-000002", archived: true })]))
    let answered: (value: Awaited<ReturnType<typeof changeAppQuote>>) => void = () => {}
    vi.mocked(changeAppQuote).mockImplementation(() => new Promise((resolve) => (answered = resolve)))
    const team = quotesQueryOf("?view=team")
    const view = show(team)
    await pick(label, action)

    // While it is waited for, the underwriter moves to My work.
    view.rerender(
      <>
        <QuotesPage query={MINE} />
        <NewQuoteWindow />
        <ToastContainer />
      </>,
    )
    await vi.waitFor(() => expect(useQuoteListStore.getState().status).toBe("ready"))
    expect(useQuoteListStore.getState().query).toEqual(MINE)
    vi.mocked(fetchAppQuotes).mockClear()
    await act(async () => answered({ quote: appQuote({ version: 2 }) }))

    await vi.waitFor(() => expect(fetchAppQuotes).toHaveBeenCalled())
    expect(vi.mocked(fetchAppQuotes).mock.calls).toEqual([[MINE]])
    await vi.waitFor(() => expect(useQuoteListStore.getState().status).toBe("ready"))
    expect(useQuoteListStore.getState().query).toEqual(MINE)
  })

  it("says when a quote could not be archived", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote()]))
    vi.mocked(changeAppQuote).mockRejectedValue(new ApiError("HTTP 409", 409, "moved", {}, { message: "Q-000001 has changed" }))
    show()

    await pick("Q-000001/1", "Archive")

    expect(await screen.findByText("Could not archive Q-000001/1: Q-000001 has changed")).toBeInTheDocument()
  })

  it("restores an archived quote from the archive", async () => {
    // A list row knows it is archived, not by whom or when: those are read with the quote.
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote({ archived: true })]))
    vi.mocked(changeAppQuote).mockResolvedValue({ quote: appQuote({ version: 2 }) })
    show(quotesQueryOf("?view=archived"))

    await pick("Q-000001/1", "Restore")

    await vi.waitFor(() => expect(changeAppQuote).toHaveBeenCalledWith("Q-000001", 1, "restore", 1, {}))
    expect(await screen.findByText("Restored Q-000001/1")).toBeInTheDocument()
  })

  it("focuses the search on / and starts a new quote on N, but not while typing", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([]))
    show()
    await screen.findByTestId("quotes-empty")

    fireEvent.keyDown(window, { key: "/" })
    expect(screen.getByLabelText("Search quotes")).toHaveFocus()
    fireEvent.keyDown(screen.getByLabelText("Search quotes"), { key: "n" })
    expect(window.location.pathname).toBe("/")
    fireEvent.keyDown(document.body, { key: "n" })
    expect(screen.getByRole("dialog", { name: "New quote" })).toBeInTheDocument()
    expect(window.location.pathname).toBe("/")
  })

  it("leaves / and N to a focused select, whose type-ahead picks its option", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([]))
    show(quotesQueryOf("?view=team"))
    await screen.findByTestId("quotes-empty")
    await screen.findByRole("option", { name: "jo@example.com" })

    for (const label of ["Order", "Assigned to"]) {
      const select = screen.getByLabelText(label)
      select.focus()
      fireEvent.keyDown(select, { key: "n" })
      fireEvent.keyDown(select, { key: "/" })
      expect(screen.queryByTestId("new-quote-window")).toBeNull()
      expect(select).toHaveFocus()
    }
  })

  it("says who is editing a quote whose Edit is pressed, staying on the list", async () => {
    vi.mocked(fetchAppQuotes).mockResolvedValue(page([appQuote()]))
    const detail = { message: "jo@example.com is editing Q-000001/1.", error_code: "quote_being_edited", editor: "jo@example.com" }
    vi.mocked(editAppQuote).mockRejectedValueOnce(new ApiError("HTTP 409", 409, detail.message, { detail }, detail))
    show()

    fireEvent.click(await screen.findByRole("button", { name: "Edit Q-000001/1" }))

    expect(await screen.findByText("jo@example.com is editing Q-000001/1")).toBeInTheDocument()
    expect(window.location.pathname).toBe("/")
  })

  it("offers one who may only read quotes nothing that changes them", async () => {
    useAppStore.setState({ release: { ...release, can_edit: false, edit_role: "Quotes.Edit" } })
    vi.mocked(fetchAppQuotes).mockResolvedValueOnce(page([appQuote()])).mockResolvedValueOnce(page([]))
    const view = show()

    await screen.findByTestId("quote-row-Q-000001/1")
    expect(screen.queryByTestId("new-quote")).toBeNull()
    expect(screen.getByRole("button", { name: "Read Q-000001/1" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Edit Q-000001/1" })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Actions for Q-000001/1" }))
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["Copy link"])
    fireEvent.keyDown(document.body, { key: "Escape" })
    fireEvent.keyDown(document.body, { key: "n" })
    expect(window.location.pathname).toBe("/")
    expect(screen.queryByTestId("new-quote-window")).toBeNull()

    view.rerender(<QuotesPage query={quotesQueryOf("?view=team")} />)
    expect(await screen.findByTestId("quotes-empty")).not.toHaveTextContent("New quote")
  })
})
