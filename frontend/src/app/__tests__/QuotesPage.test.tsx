/**
 * The Quotes page (specs/workbench): the statuses and My work with their counts, each
 * reference once under its columns' names with where it stands and what is in progress under it,
 * Open leading to its policy's page, the search and filters in the address, a page at a time, New
 * quote opening the New quote window over the list, and what an empty, loading or failed list
 * says.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"

vi.mock("../../api/app", () => ({
  fetchAppPolicies: vi.fn(),
  fetchAppPeople: vi.fn(),
  createAppQuote: vi.fn(),
  archiveAppPolicy: vi.fn(),
  restoreAppPolicy: vi.fn(),
}))

import { archiveAppPolicy, fetchAppPeople, fetchAppPolicies, restoreAppPolicy, type PoliciesQuery } from "../../api/app"
import { ApiError } from "../../api/client"
import type { WorkbenchAppPoliciesResponse, WorkbenchAppPolicyRow } from "../../api/types"
import ToastContainer from "../../components/Toast"
import useToastStore from "../../stores/useToastStore"
import { dayText } from "../../utils/isoDate"
import { detailsTable, sheetForm } from "../../workbench/__tests__/fixtures"
import NewQuoteWindow from "../NewQuoteWindow"
import QuotesPage from "../QuotesPage"
import { fullTime } from "../quoteValues"
import { navigate, quotesQueryOf, setLeaveGuard } from "../route"
import useAppStore from "../useAppStore"
import useNewQuoteStore from "../useNewQuoteStore"
import useQuoteListStore from "../useQuoteListStore"
import { policyRow, release } from "./fixtures"

const ALL: PoliciesQuery = quotesQueryOf("")
const page = (policies: WorkbenchAppPolicyRow[], next: string | null = null): WorkbenchAppPoliciesResponse => ({
  policies,
  next_cursor: next,
  counts: { mine: policies.length, archived: 1, draft: 2, final: 3, bound: 4, cancelled: 6, declined: 7, not_taken_up: 8 },
})
/** A list with nothing at any filter. */
const nothing: WorkbenchAppPoliciesResponse = { policies: [], next_cursor: null, counts: {} }
const on = () => screen.queryAllByRole("button", { pressed: true }).map((filter) => filter.dataset.testid)

function show(query: PoliciesQuery = ALL) {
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
    useQuoteListStore.setState({ query: null, policies: [], counts: {}, next: null, status: "idle", error: null, loadingMore: false })
    useNewQuoteStore.setState({ shown: null })
    useToastStore.setState({ toasts: [] })
    vi.mocked(fetchAppPeople).mockResolvedValue({ people: ["ana@example.com", "jo@example.com"] })
    await navigate("/", { force: true })
  })

  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
    setLeaveGuard(null)
    window.sessionStorage.clear()
  })

  it("lists each reference under its details' columns, with each status's count and My work's", async () => {
    const work = [
      { option: 2, term: 1, kind: "quote", stage: "final", assignee: "ana@example.com" },
      { option: 3, term: 1, kind: "mta", stage: "quote", assignee: "jo@example.com" },
      { option: 4, term: 2, kind: "quote", stage: "draft", assignee: "jo@example.com" },
    ] as const
    vi.mocked(fetchAppPolicies).mockResolvedValue(
      page([policyRow({ broker: "Marsh", inception_date: "2026-11-01", status: "final", in_progress: [...work] }), policyRow({ reference: "Q-000002", title: "CA", status: "bound", in_progress: [] })]),
    )
    show()

    const row = await screen.findByTestId("policy-row-Q-000001")
    for (const said of ["Q-000001", "Fleet", "Acme", "Marsh", dayText("2026-11-01"), "Option 2 · You", "MTA, option 3 · jo@example.com", "Term 2, Option 4 · jo@example.com"]) expect(within(row).getByText(said)).toBeInTheDocument()
    expect(within(row).getByTestId("status-final")).toHaveTextContent("Final")
    expect(within(screen.getByTestId("policy-row-Q-000002")).queryByText(/Option|·/)).toBeNull()
    for (const header of ["Quote reference", "Quote name", "Insured", "Placing broker", "Inception date", "Status", "In progress", "Saved"]) {
      expect(screen.getByRole("columnheader", { name: header })).toBeInTheDocument()
    }
    const counts = { "filter-mine": "2", "status-filter-archived": "1", "status-filter-draft": "2", "status-filter-final": "3", "status-filter-bound": "4", "status-filter-cancelled": "6", "status-filter-declined": "7", "status-filter-not_taken_up": "8" }
    for (const [item, count] of Object.entries(counts)) expect(screen.getByTestId(item)).toHaveTextContent(count)
    expect(fetchAppPolicies).toHaveBeenCalledWith(ALL)
    // The search says what it finds as the release's form names it.
    expect(screen.getByLabelText("Search quotes")).toHaveAttribute("placeholder", "Search quote reference, name… ( / )")
  })

  it("dates when each was last saved to the minute, with who saved it", async () => {
    const [mine, theirs] = ["2026-10-13T14:30:00+00:00", "2026-11-02T16:45:00+00:00"]
    vi.mocked(fetchAppPolicies).mockResolvedValue(
      page([policyRow({ saved_at: mine, in_progress: [] }), policyRow({ reference: "Q-000002", saved_at: theirs, saved_by: "jo@example.com", in_progress: [] })]),
    )
    show()

    // Its buttons are the cell after it.
    const saved = async (reference: string) => [...(await screen.findByTestId(`policy-row-${reference}`)).querySelectorAll("td")].at(-2)?.textContent
    expect(await saved("Q-000001")).toBe(`${fullTime(mine)}You`)
    expect(await saved("Q-000002")).toBe(`${fullTime(theirs)}jo@example.com`)
  })

  it("says from when a policy is cancelled until it is, and from when it is renewed", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValue(
      page([
        policyRow({ reference: "to-come", status: "bound", cancelled_from: "2026-11-01", in_progress: [] }),
        policyRow({ reference: "cancelled", status: "cancelled", cancelled_from: "2026-11-01", renews_on: "2027-01-01", in_progress: [] }),
        policyRow({ reference: "never-on", status: "cancelled", cancelled_from: "2026-11-01", cancelled_from_inception: true, in_progress: [] }),
        policyRow({ reference: "put-by", archived: true, in_progress: [] }),
      ]),
    )
    show()

    const said = async (reference: string) => (await screen.findByTestId(`policy-row-${reference}`)).querySelector("td:nth-child(6)")?.textContent
    expect(await said("to-come")).toBe(`Cancelled from ${dayText("2026-11-01")}`)
    expect(await said("cancelled")).toBe(`CancelledRenewed from ${dayText("2027-01-01")}`)
    expect(await said("never-on")).toBe("Cancelled from inception")
    expect(await said("put-by")).toBe("Archived")
  })

  it("says the whole of a name its column cuts short when it is pointed at", async () => {
    const insured = "Northern Lights Shipping and Offshore Services (Aberdeen) Limited"
    vi.mocked(fetchAppPolicies).mockResolvedValue(page([policyRow({ insured, broker: "Harbour" })]))
    show()

    const row = await screen.findByTestId("policy-row-Q-000001")
    for (const said of ["Fleet", insured, "Harbour"]) expect(within(row).getByText(said)).toHaveAttribute("title", said)
  })

  it("opens a policy's page from its row's Open, the row itself opening nothing", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValue(page([policyRow({ reference: "ABC 1" })]))
    show()

    const row = await screen.findByTestId("policy-row-ABC 1")
    fireEvent.click(within(row).getByText("ABC 1"))
    fireEvent.click(within(row).getByText("Fleet"))
    expect(window.location.pathname).toBe("/")
    expect(within(row).getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual(["Archive ABC 1", "Open ABC 1"])
    expect(within(row).queryByRole("link")).toBeNull()
    fireEvent.click(within(row).getByRole("button", { name: "Open ABC 1" }))
    expect(window.location.pathname).toBe("/policies/ABC%201")
  })

  it("names the quote's reference as the release's form names it: its list's heading, its order and its search", async () => {
    const sheets = sheetForm()
    useAppStore.setState({ form: { ...sheets, schema: { tables: [detailsTable({ broker: "Placing broker" }, "policy_number"), ...sheets.schema.tables] } } })
    vi.mocked(fetchAppPolicies).mockResolvedValue(page([policyRow()]))
    show()
    await screen.findByTestId("policy-row-Q-000001")

    expect(screen.getByRole("columnheader", { name: "Policy number" })).toBeInTheDocument()
    expect(screen.queryByRole("columnheader", { name: "Quote reference" })).toBeNull()
    expect(within(screen.getByRole("combobox", { name: "Order" })).getAllByRole("option").map((option) => [option.textContent, (option as HTMLOptionElement).value])).toEqual([
      ["Newest saved", "saved"],
      ["Policy number", "reference"],
      ["Insured", "insured"],
    ])
    expect(screen.getByLabelText("Search quotes")).toHaveAttribute("placeholder", "Search policy number, name… ( / )")
  })

  it("opens on Draft, Final and Bound, and turns each status and Archived on and off in the address", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValue(page([]))
    const view = show()
    await screen.findByTestId("quotes-empty")
    const press = (filter: string) => {
      fireEvent.click(screen.getByTestId(`status-filter-${filter}`))
      view.rerender(<QuotesPage query={quotesQueryOf(window.location.search)} />)
      return window.location.search
    }

    expect(on()).toEqual(["status-filter-draft", "status-filter-final", "status-filter-bound"])
    expect(press("cancelled")).toBe("?status=draft,final,bound,cancelled")
    expect(press("archived")).toBe("?status=draft,final,bound,cancelled,archived")
    expect(on()).toEqual(["status-filter-draft", "status-filter-final", "status-filter-bound", "status-filter-cancelled", "status-filter-archived"])
    expect(press("archived")).toBe("?status=draft,final,bound,cancelled")
    expect(press("cancelled")).toBe("")
    for (const filter of ["draft", "final"]) press(filter)
    expect(press("bound")).toBe("?status=none")
    expect(on()).toEqual([])
    expect(press("cancelled")).toBe("?status=cancelled")
  })

  it("puts the order and assignee in the address, My work being what is in progress with whoever is signed in", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValue(page([]))
    const view = show()
    await screen.findByTestId("quotes-empty")

    fireEvent.change(screen.getByLabelText("Order"), { target: { value: "insured" } })
    expect(window.location.search).toContain("sort=insured")
    await screen.findByRole("option", { name: "jo@example.com" })
    fireEvent.change(screen.getByLabelText("In progress with"), { target: { value: "jo@example.com" } })
    expect(window.location.search).toContain("assignee=jo%40example.com")
    const mine = `?assignee=${encodeURIComponent(release.principal)}`
    fireEvent.click(screen.getByTestId("filter-mine"))
    expect(window.location.search).toBe(mine)
    view.rerender(<QuotesPage query={quotesQueryOf(mine)} />)
    expect(screen.getByLabelText("In progress with")).toHaveValue(release.principal)
    expect(screen.getByTestId("filter-mine")).toHaveAttribute("aria-pressed", "true")
    fireEvent.click(screen.getByTestId("filter-mine"))
    expect(window.location.search).toBe("")
  })

  it("puts the search in the address after a pause, and takes one reached from the address", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      vi.mocked(fetchAppPolicies).mockResolvedValue(page([]))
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

  it.each([
    ["there are no quotes", "", nothing, "No quotes yet. New quote"],
    ["there are some at a status that is off", "", page([]), "None match.Show every status"],
    ["a search finds none anywhere", "?q=zzz", nothing, "None match.Clear search"],
    ["a search finds some at a status that is off", "?q=zzz", page([]), "None match.Show every statusClear search"],
  ])("says so when %s", async (_, address, found, said) => {
    vi.mocked(fetchAppPolicies).mockResolvedValue(found)
    show(quotesQueryOf(address))
    expect((await screen.findByTestId("quotes-empty")).textContent?.trim().replace(/\s+/g, " ")).toBe(said)
  })

  it("says when none match, and clears what narrows the list", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValue(page([]))
    show(quotesQueryOf("?q=zzz&status=final"))
    expect(await screen.findByTestId("quotes-empty")).toHaveTextContent("None match.")
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }))
    expect(window.location.search).toBe("")
    fireEvent.click(screen.getByRole("button", { name: "Show every status" }))
    expect(window.location.search).toBe("?status=draft,final,bound,cancelled,declined,not_taken_up,archived&q=zzz")
  })

  it("says why the list could not be read, and reads it again on Retry", async () => {
    vi.mocked(fetchAppPolicies).mockRejectedValueOnce(new ApiError("HTTP 500", 500, "The store is down")).mockResolvedValue(page([policyRow()]))
    show()

    expect(await screen.findByRole("alert")).toHaveTextContent("The quotes could not be read: The store is down")
    fireEvent.click(screen.getByRole("button", { name: "Retry" }))
    expect(await screen.findByTestId("policy-row-Q-000001")).toBeInTheDocument()
  })

  it("loads the next page on Load more", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValueOnce(page([policyRow()], "next-1")).mockResolvedValueOnce(page([policyRow({ reference: "Q-000002" })]))
    show()

    expect(await screen.findByText("First 1")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Load more" }))

    expect(await screen.findByTestId("policy-row-Q-000002")).toBeInTheDocument()
    expect(fetchAppPolicies).toHaveBeenLastCalledWith(ALL, "next-1")
    expect(screen.getByText("2 references")).toBeInTheDocument()
  })

  it("starts a new quote in the window over the list from New quote", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValue(page([policyRow()]))
    show()
    await screen.findByTestId("policy-row-Q-000001")

    fireEvent.click(screen.getByTestId("new-quote"))

    expect(screen.getByRole("dialog", { name: "New quote" })).toBeInTheDocument()
    expect(window.location.pathname).toBe("/")
    // A key pressed in the window is the window's, not the page's.
    fireEvent.keyDown(within(screen.getByTestId("new-quote-window")).getByLabelText("Is renewal"), { key: "/" })
    expect(screen.getByLabelText("Search quotes")).not.toHaveFocus()
  })

  it("focuses the search on / and starts a new quote on N, but not while typing", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValue(page([]))
    show()
    await screen.findByTestId("quotes-empty")

    fireEvent.keyDown(window, { key: "/" })
    expect(screen.getByLabelText("Search quotes")).toHaveFocus()
    fireEvent.keyDown(screen.getByLabelText("Search quotes"), { key: "n" })
    expect(screen.queryByTestId("new-quote-window")).toBeNull()
    fireEvent.keyDown(document.body, { key: "n" })
    expect(screen.getByRole("dialog", { name: "New quote" })).toBeInTheDocument()
    expect(window.location.pathname).toBe("/")
  })

  it("leaves / and N to a focused select, whose type-ahead picks its option", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValue(page([]))
    show()
    await screen.findByTestId("quotes-empty")
    await screen.findByRole("option", { name: "jo@example.com" })

    for (const label of ["Order", "In progress with"]) {
      const select = screen.getByLabelText(label)
      select.focus()
      fireEvent.keyDown(select, { key: "n" })
      fireEvent.keyDown(select, { key: "/" })
      expect(screen.queryByTestId("new-quote-window")).toBeNull()
      expect(select).toHaveFocus()
    }
  })

  it("archives everything under a reference at Draft from its row, with Undo restoring what it archived", async () => {
    const archived = { entries: [{ option: 1, version: 4 }, { option: 2, version: 6 }] }
    vi.mocked(fetchAppPolicies).mockResolvedValueOnce(page([policyRow()])).mockResolvedValue(page([]))
    vi.mocked(archiveAppPolicy).mockResolvedValue(archived)
    vi.mocked(restoreAppPolicy).mockResolvedValue({ entries: [{ option: 1, version: 5 }, { option: 2, version: 7 }] })
    show()

    fireEvent.click(await screen.findByRole("button", { name: "Archive Q-000001" }))
    const said = (await screen.findByText("Archived Q-000001")).closest("[role]") as HTMLElement
    expect(await screen.findByTestId("quotes-empty")).toBeInTheDocument()
    fireEvent.click(within(said).getByRole("button", { name: "Undo" }))
    expect(await screen.findByText("Restored Q-000001")).toBeInTheDocument()

    // As it was listed, so nothing the row does not show is archived with it.
    expect(vi.mocked(archiveAppPolicy).mock.calls).toEqual([["Q-000001", 9]])
    expect(vi.mocked(restoreAppPolicy).mock.calls).toEqual([["Q-000001", archived]])
    expect(fetchAppPolicies).toHaveBeenCalledTimes(3)
  })

  it("leaves out the second click of a double click on Archive, which lands on the row that moved up into the first's place", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValue(page([policyRow()]))
    show()

    fireEvent.click(await screen.findByRole("button", { name: "Archive Q-000001" }), { detail: 2 })

    expect(archiveAppPolicy).not.toHaveBeenCalled()
  })

  it("archives no reference past Draft, saying why, as it was listed or as it has moved on since", async () => {
    const entry = { option: 2, term: 1, kind: "quote", stage: "final", assignee: "jo@example.com" } as const
    vi.mocked(fetchAppPolicies).mockResolvedValue(
      page([policyRow(), policyRow({ reference: "beside", in_progress: [entry] }), policyRow({ reference: "bound", status: "bound", in_progress: [] }), policyRow({ reference: "put-by", archived: true, in_progress: [] })]),
    )
    vi.mocked(archiveAppPolicy).mockRejectedValue(new ApiError("HTTP 409", 409, "Only a draft can be archived: Q-000001/1 is final."))
    show()

    const why = async (reference: string) => {
      const button = await screen.findByRole("button", { name: `Archive ${reference}` })
      expect(button).toBeDisabled()
      return button.title
    }
    expect(await why("beside")).toBe("Only a draft can be archived: beside/2 is final")
    expect(await why("bound")).toBe("Only a draft can be archived: bound is bound")
    expect(await why("put-by")).toBe("Archived already: open it to restore it")
    fireEvent.click(screen.getByRole("button", { name: "Archive Q-000001" }))
    expect(await screen.findByText(/^Could not archive Q-000001: Only a draft can be archived: Q-000001\/1 is final/)).toBeInTheDocument()
    expect(fetchAppPolicies).toHaveBeenCalledTimes(2)
  })

  it("offers one who may only read quotes no New quote, and each policy to open", async () => {
    useAppStore.setState({ release: { ...release, can_edit: false, edit_role: "Quotes.Edit" } })
    vi.mocked(fetchAppPolicies).mockResolvedValueOnce(page([policyRow()])).mockResolvedValueOnce(nothing)
    const view = show()

    await screen.findByTestId("policy-row-Q-000001")
    expect(screen.queryByTestId("new-quote")).toBeNull()
    expect(screen.queryByRole("button", { name: "Archive Q-000001" })).toBeNull()
    expect(screen.getByRole("button", { name: "Open Q-000001" })).toBeInTheDocument()
    fireEvent.keyDown(document.body, { key: "n" })
    expect(screen.queryByTestId("new-quote-window")).toBeNull()

    view.rerender(<QuotesPage query={quotesQueryOf("?status=bound")} />)
    expect(await screen.findByTestId("quotes-empty")).not.toHaveTextContent("New quote")
  })
})
