/**
 * The policy's page (specs/workbench): who a reference is for, where it stands and what is in
 * force today, a table for each term of its entries, each read, edited and acted on from its
 * row, what is asked there first, each change and an archive's Undo reading the page again, and what a loading, missing or refused policy says.
 */
import { readFileSync } from "node:fs"
import { dirname, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"

vi.mock("../../api/app", () => ({
  fetchAppPolicy: vi.fn(),
  changeAppQuote: vi.fn(),
  changeAppQuoteOnce: vi.fn(),
  openAppQuote: vi.fn(),
  editAppQuote: vi.fn(async () => ({ editor: "ana@example.com", lease_seconds: 180 })),
  releaseAppQuote: vi.fn(async () => {}),
  createAppQuote: vi.fn(),
}))

import { changeAppQuote, changeAppQuoteOnce, editAppQuote, fetchAppPolicy, openAppQuote } from "../../api/app"
import { ApiError } from "../../api/client"
import { ServerUnreachableError } from "../../api/transportErrors"
import type { WorkbenchAppPolicyQuote, WorkbenchAppPolicyResponse, WorkbenchAppQuote } from "../../api/types"
import QuestionDialog from "../../components/QuestionDialog"
import ToastContainer from "../../components/Toast"
import useQuestionStore from "../../stores/useQuestionStore"
import useToastStore from "../../stores/useToastStore"
import { dayText } from "../../utils/isoDate"
import { detailsTable, sheetForm, transactionTable } from "../../workbench/__tests__/fixtures"
import NewQuoteWindow from "../NewQuoteWindow"
import PolicyPage from "../PolicyPage"
import { draftKey, fullTime, QUOTES_RECHECK_MS, writeDraft } from "../quoteValues"
import { navigate, routeOf, setLeaveGuard } from "../route"
import useAppStore from "../useAppStore"
import useNewQuoteStore from "../useNewQuoteStore"
import { quoteExporter, readOnlyReason } from "../useOpenQuoteStore"
import usePolicyStore from "../usePolicyStore"
import { answer, appQuote, changeQuote, changed, MISFIT, policyOf, release, step, storeRefusal } from "./fixtures"

const YEAR = { inception_date: "2026-01-01", expiry_date: "2026-12-31" }
/** An option of `ABC-1`, dated for its year unless the test says. */
const option = (overrides: Partial<WorkbenchAppQuote> = {}, details: Record<string, string | number | boolean | null> = {}) =>
  appQuote({ reference: "ABC-1", ...overrides, details: { insured: "Acme", broker: "Marsh", ...YEAR, ...details } })
const BOUND = option({ stage: "bound" })

async function show(policy: WorkbenchAppPolicyResponse) {
  vi.mocked(fetchAppPolicy).mockResolvedValue(policy)
  const view = render(<Shown reference={policy.reference} />)
  await screen.findByTestId("policy-head")
  return view
}
const Shown = ({ reference }: { reference: string }) => (
  <>
    <PolicyPage reference={reference} />
    <NewQuoteWindow />
    <QuestionDialog />
    <ToastContainer />
  </>
)
const row = (label: string) => screen.getByTestId(`entry-${label}`)
/** What each cell of the entry labelled `label` says, but for when it was done and its buttons. */
const cells = (label: string) => said(row(label)).slice(0, 9)
const said = (shown: HTMLElement) => [...shown.querySelectorAll("td")].map((cell) => cell.textContent)
/** Each term's table shown, by its name, with how many entries it holds. */
const tables = () => screen.getAllByRole("table").map((table) => [table.getAttribute("aria-label"), within(table).getAllByTestId(/^entry-/).length])
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }))
const answerQuestion = (name: string) => fireEvent.click(within(screen.getByTestId("question")).getByRole("button", { name }))
/** Pick `item` from the menu of the row of the entry labelled `label`. */
const pick = (label: string, item: string) => {
  fireEvent.click(screen.getByRole("button", { name: `Actions for ${label}` }))
  fireEvent.click(screen.getByRole("menuitem", { name: item }))
}
/** The Undo of the toast saying `said`. */
const undoOf = async (said: string) => within((await screen.findByText(said)).closest("[role]") as HTMLElement).getByRole("button", { name: "Undo" })
/** What the menu of the entry labelled `label` holds, each with why it is off, null while it is on. */
const menu = (label: string): [string | null, string | null][] => {
  fireEvent.click(screen.getByRole("button", { name: `Actions for ${label}` }))
  const said = screen.getAllByRole("menuitem").map((item): [string | null, string | null] => [item.textContent, item.getAttribute("aria-disabled") === "true" ? item.title : null])
  fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" })
  return said
}
const whyOff = (label: string, item: string) => menu(label).find(([name]) => name === item)?.[1]

/** The docs' page of what can be done at each stage. */
const DOCS = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "../../../../docs/building-the-workbench/quote-administration.md"), "utf-8")
/** Its table of them: the stages along its head, and a row for each action. */
const [[, ...STAGES], , ...ACTIONS] = DOCS.split("## What can be done at each stage\n")[1]
  .split("\n## ")[0]
  .split("\n")
  .filter((line) => line.startsWith("|"))
  .map((line) => line.split("|").slice(1, -1).map((cell) => cell.replaceAll("**", "").trim()))
/** What each box of its charts of the stages says can be done, by its title: each line in it, and each arrow out of it. */
const BOXES = Object.fromEntries(
  [...DOCS.matchAll(/```mermaid\nflowchart LR\n([^`]+)```/g)].flatMap(([, chart]) =>
    [...chart.matchAll(/^ +(\w+)\["(.+?)<br>(.+)"\]$/gm)].map(([, id, title, lines]) => {
      const arrows = [...chart.matchAll(/^ +(\w+) -->\|(.+)\| \w+$/gm)].filter(([, from]) => from === id).map(([, , label]) => label)
      return [title.replaceAll(/<\/?b>/g, ""), [lines, ...arrows].flatMap((said) => said.split("<br>")).map((said) => said.split(",")[0])]
    }),
  ),
)

describe("PolicyPage", () => {
  beforeEach(async () => {
    const sheets = sheetForm()
    useAppStore.setState({ release, form: { ...sheets, schema: { tables: [detailsTable(), transactionTable(), ...sheets.schema.tables] } }, revision: "rev-9", people: [] })
    usePolicyStore.setState({ reference: null, policy: null, status: "idle", error: null, refusals: 0 })
    useNewQuoteStore.setState({ shown: null })
    useQuestionStore.setState({ question: null })
    useToastStore.setState({ toasts: [] })
    await navigate("/policies/ABC-1", { force: true })
  })
  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
    vi.unstubAllGlobals()
    vi.useRealTimers()
    setLeaveGuard(null)
    window.sessionStorage.clear()
    window.localStorage.clear()
  })

  it("shows who a policy is for, where it stands and every entry of each term", async () => {
    const other = option({ option: 2, bound_option: 1, current_option: 3, assignee: "jo@example.com" }, { validation_passed: false })
    const mta = changeQuote({ option: 3, stage: "actioned", current_option: 3 })
    const stale = changeQuote({ option: 4, current_option: 3, out_of_date: "ABC-1/3 was actioned since" })
    const renewal = option({ option: 5, term: 2, relation: "renewal", source_reference: "ABC-1", source_option: 3, archived: true }, { inception_date: "2027-01-01", expiry_date: null })
    const policy = policyOf([{ ...BOUND, current_option: 3 }, other, mta, stale, renewal], { status: "bound", leads: 3, cancelled_from: null, renews_on: null })
    await show({ ...policy, entries: policy.entries.map((entry) => (entry.option === 3 ? { ...entry, details: { ...entry.details, insured: "Acme", broker: "Marsh" } } : entry)) })

    expect(fetchAppPolicy).toHaveBeenCalledWith("ABC-1")
    const header = screen.getByTestId("policy-head")
    expect(within(header).getByRole("heading", { name: "Quote reference ABC-1" })).toBeInTheDocument()
    expect(within(header).getByTestId("status-bound")).toHaveTextContent("Bound")
    expect(header).toHaveTextContent("Insured Acme")
    expect(header).toHaveTextContent("Broker Marsh")

    // Each term's entries in the order they were made, the archived one on a screen of its own.
    expect(tables()).toEqual([["Term 1", 4]])
    expect(cells("ABC-1/1")).toEqual(["1", "Quote", "Bound", dayText("2026-01-01"), "", "", "", "", "You"])
    expect(cells("ABC-1/2")).toEqual(["2", "Quote", "Draft", dayText("2026-01-01"), "", "", "", "1 Fail", "jo@example.com"])
    expect(cells("ABC-1/3")).toEqual(["3", "MTA", "Actioned", dayText("2026-08-08"), "", "", "", "Pass", "You"])
    expect(cells("ABC-1/4")).toEqual(["4", "MTA", "QuoteOut of date: ABC-1/3 was actioned since", dayText("2026-08-08"), "", "", "", "Pass", "You"])
    // The version the term stands at has a border: the MTA actioned, not the quote it changed, and none in a term with nothing bound.
    expect(screen.getAllByTestId(/^entry-/).filter((each) => each.style.outline !== "").map((each) => each.getAttribute("data-testid"))).toEqual(["entry-ABC-1/3"])
    expect(row("ABC-1/3")).toHaveAttribute("aria-current", "true")
    // Option 1, saved before the store held whether it passes, says neither.
    expect(within(row("ABC-1/2")).getByText("1 Fail")).toHaveStyle({ color: "var(--danger-text)" })
    expect(within(row("ABC-1/3")).getByText("Pass")).toHaveStyle({ color: "var(--success)" })

    press("Archive (1)")
    expect(tables()).toEqual([["Term 2", 1]])
    expect(screen.getByTestId("term-2")).toHaveTextContent(`Term 2${dayText("2027-01-01")} to —`)
    expect(cells("ABC-1/5")).toEqual(["5", "Quote", "Archived", dayText("2027-01-01"), "", "", "", "", "You"])
    press("Back")
    expect(tables()).toEqual([["Term 1", 4]])
  })

  it("says an archived entry is Archived in its stage's place, and names the stage its reason was for", async () => {
    const policy = policyOf([option({ stage: "declined", archived: true }), option({ option: 2, archived: true })], { status: "declined", archived: true })
    const reason = "Too many losses"
    const steps = [
      [step("draft"), step("declined", { action: "declined", reason })],
      [step("final", { action: "finalised" }), step("draft", { action: "reopened", reason })],
    ]
    await show({ ...policy, entries: policy.entries.map((entry, place) => ({ ...entry, steps: steps[place] })) })

    expect(cells("ABC-1/1")[2]).toBe("ArchivedDeclined: Too many losses")
    expect(cells("ABC-1/2")[2]).toBe("ArchivedReopened: Too many losses")
    // What it was before is as it was.
    expect(said(screen.getByTestId("step-ABC-1/1"))[2]).toBe("Draft")
    // Its policy, all of it archived, says so alone too.
    const head = screen.getByTestId("policy-head")
    expect(within(head).getByTestId("stage-archived")).toHaveTextContent("Archived")
    expect(within(head).queryByTestId("status-declined")).toBeNull()
  })

  it("shows each step of an option's life in a row above it and a change in one row, with its premiums, what it charges and the total charged", async () => {
    const jo = { by: "jo@example.com" }
    const premiums = (full: number | null, charged: number | null, own: number | null) => ({ full_term_premium: full, premium_charged: charged, charged_difference: own })
    const policy = policyOf([{ ...BOUND, current_option: 2 }, changeQuote({ option: 2, stage: "actioned", current_option: 2 }), changeQuote({ option: 3, stage: "quote", current_option: 2 }, "cancellation")])
    const steps = [
      [
        step("draft", premiums(10_000, 10_000, null)),
        step("final", { action: "finalised", ...premiums(10_000, 10_000, 0) }),
        step("draft", { action: "reopened", reason: "A higher limit", ...jo, ...premiums(null, null, null) }),
        step("final", { action: "finalised", ...premiums(10_500, 10_500, 500) }),
        step("bound", { action: "bound", ...premiums(10_500, 10_500, 0) }),
        step("bound", { action: "amended", ...premiums(10_500, 10_500, 0) }),
      ],
      [step("quote", { action: "undone", reason: "Wrong day", ...premiums(12_000, 11_250, 750) }), step("actioned", { action: "actioned", ...premiums(12_000, 11_250, 750) })],
      [step("quote", premiums(null, 5_625.5, -5_624.5))],
    ]
    await show({ ...policy, entries: policy.entries.map((entry, place) => ({ ...entry, steps: steps[place] })) })

    const heads = within(screen.getByRole("table")).getAllByRole("columnheader").map((head) => head.textContent)
    expect(heads.slice(4, 7)).toEqual(["Full-term premium", "Premium charged", "Total charged"])
    // What it was takes no action, and says nothing of what only the entry as it stands does.
    const past = screen.getAllByTestId("step-ABC-1/1")
    expect(past.map((each) => within(each).queryAllByRole("button"))).toEqual([[], [], [], [], []])
    expect(past.map((each) => said(each).slice(0, 7))).toEqual([
      ["1", "Quote", "Draft", "", "10,000.00", "10,000.00", "10,000.00"],
      ["1", "Quote", "Final", "", "10,000.00", "10,000.00", "10,000.00"],
      ["1", "Quote", "DraftReopened: A higher limit", "", "", "", ""],
      ["1", "Quote", "Final", "", "10,500.00", "10,500.00", "10,500.00"],
      ["1", "Quote", "Bound", "", "10,500.00", "10,500.00", "10,500.00"],
    ])
    expect(past[2]).toHaveTextContent(/jo@example.com$/)
    expect(past[3]).toHaveTextContent(/You$/)
    expect(cells("ABC-1/1").slice(2, 7)).toEqual(["BoundAmended", dayText("2026-01-01"), "10,500.00", "10,500.00", "10,500.00"])
    // A change says what it charges itself, then what is charged in all with it, in one row: Actioned, and not the Quote it was.
    expect(cells("ABC-1/2").slice(1, 7)).toEqual(["MTA", "Actioned", dayText("2026-08-08"), "12,000.00", "750.00", "11,250.00"])
    expect(cells("ABC-1/3").slice(4, 7)).toEqual(["", "-5,624.50", "5,625.50"])
    // An entry's steps are read down to it, the oldest first.
    expect(screen.getAllByTestId(/^(step|entry)-/).map((each) => each.getAttribute("data-testid"))).toEqual([...Array<string>(5).fill("step-ABC-1/1"), "entry-ABC-1/1", "entry-ABC-1/2", "entry-ABC-1/3"])
  })

  it("dates each row to the minute, with who did it, a change's by its latest step", async () => {
    const [made, finalised, actioned] = ["2026-10-12T09:05:00+00:00", "2026-10-13T14:30:00+00:00", "2026-11-02T16:45:00+00:00"]
    const policy = policyOf([option({ stage: "final" }), changeQuote({ option: 2, stage: "actioned" })])
    const steps = [
      [step("draft", { at: made }), step("final", { action: "finalised", at: finalised })],
      [step("quote", { at: made }), step("actioned", { action: "actioned", at: actioned, by: "jo@example.com" })],
    ]
    await show({ ...policy, entries: policy.entries.map((entry, place) => ({ ...entry, steps: steps[place] })) })

    // Its buttons are the cell after it.
    const when = (shown: HTMLElement) => said(shown).at(-2)
    expect(when(screen.getByTestId("step-ABC-1/1"))).toBe(`${fullTime(made)}You`)
    expect(when(row("ABC-1/1"))).toBe(`${fullTime(finalised)}You`)
    expect(when(row("ABC-1/2"))).toBe(`${fullTime(actioned)}jo@example.com`)
  })

  it("says why a change was undone in its one row, while it is at quote again", async () => {
    const policy = policyOf([BOUND, changeQuote({ option: 2, stage: "quote" })])
    const steps = [[step("bound", { action: "bound" })], [step("quote"), step("actioned", { action: "actioned" }), step("quote", { action: "undone", reason: "Wrong day" })]]
    await show({ ...policy, entries: policy.entries.map((entry, place) => ({ ...entry, steps: steps[place] })) })
    expect(screen.queryByTestId("step-ABC-1/2")).toBeNull()
    expect(cells("ABC-1/2").slice(1, 3)).toEqual(["MTA", "QuoteAction undone: Wrong day"])
  })

  it("moves an entry to the archive's screen as it is archived and back as it is restored, opening on the archive where all are", async () => {
    vi.mocked(changeAppQuote).mockResolvedValue(changed({ reference: "ABC-1", version: 2 }))
    const [one, two] = [option(), option({ option: 2 })]
    const put = { ...two, archived: true }
    await show(policyOf([one, two]))
    expect(screen.getByRole("button", { name: "Archive (0)" })).toBeDisabled()

    vi.mocked(fetchAppPolicy).mockResolvedValue(policyOf([one, put]))
    press("Archive ABC-1/2")
    await screen.findByRole("button", { name: "Archive (1)" })
    expect(tables()).toEqual([["Term 1", 1]])
    press("Archive (1)")
    expect(row("ABC-1/2")).toBeInTheDocument()

    // Its last one restored, the options are back.
    vi.mocked(fetchAppPolicy).mockResolvedValue(policyOf([one, two]))
    press("Restore ABC-1/2")
    await screen.findByRole("button", { name: "Archive (0)" })
    expect(tables()).toEqual([["Term 1", 2]])

    cleanup()
    await show(policyOf([put]))
    expect(row("ABC-1/2")).toBeInTheDocument()
    press("Back")
    expect(screen.getByText("Everything here is archived.")).toBeInTheDocument()
  })

  it.each([[1, "1 Fail"], [3, "3 Fails"], [0, "Fail"]])("says how many checks an entry fails, %i as %s", async (failing, said) => {
    const policy = policyOf([option({}, { validation_passed: false })])
    await show({ ...policy, entries: policy.entries.map((entry) => ({ ...entry, failing })) })
    expect(within(row("ABC-1/1")).getByText(said)).toBeInTheDocument()
  })

  it("is headed by its quote's name where it holds no insured or broker", async () => {
    await show(policyOf([option({}, { insured: null, broker: null, quote_name: "Fleet" })]))
    expect(screen.getByTestId("policy-head")).toHaveTextContent("Quote name Fleet")
  })

  it("dates each term by what stands of it on the screen, the options or the archive", async () => {
    const dated = (option_: number, year: number, more: Partial<WorkbenchAppPolicyQuote> = {}) =>
      option({ option: option_, saved_at: `2026-0${option_}-01T09:00:00Z`, ...more }, { inception_date: `${year}-01-01`, expiry_date: `${year}-12-31` })
    const dates = (year: number) => `${dayText(`${year}-01-01`)} to ${dayText(`${year}-12-31`)}`
    const later = { term: 2, relation: "renewal", source_reference: "ABC-1", source_option: 1 } as const
    const entries = [dated(1, 2027), dated(2, 2026), dated(3, 2028, { archived: true }), dated(4, 2030, { ...later, archived: true }), dated(5, 2029, { ...later, archived: true })]
    await show(policyOf(entries, { leads: 2 }))

    expect(screen.getByTestId("term-1")).toHaveTextContent(`Term 1${dates(2026)}`)
    press("Archive (3)")
    expect(screen.getByTestId("term-1")).toHaveTextContent(`Term 1${dates(2028)}`)
    expect(screen.getByTestId("term-2")).toHaveTextContent(`Term 2${dates(2029)}`)
  })

  it("says a term is cancelled from inception once the cancellation is actioned, whatever is quoted of it", async () => {
    const cancelling = (stage: "quote" | "actioned") => {
      const quote = changeQuote({ option: 2, stage, current_option: stage === "actioned" ? 2 : 1 }, "cancellation")
      return { ...quote, details: { ...quote.details, cancelled_from_inception: true, effective_date: "2026-01-01" } }
    }
    const quoted = await show(policyOf([BOUND, cancelling("quote")], { status: "bound" }))
    expect(screen.getByTestId("term-1")).not.toHaveTextContent("Cancelled from inception")
    quoted.unmount()

    await show(policyOf([{ ...BOUND, current_option: 2 }, cancelling("actioned")], { status: "cancelled", cancelled_from: "2026-01-01", cancelled_from_inception: true, leads: 2 }))
    expect(within(screen.getByTestId("term-1")).getByText("Cancelled from inception")).toBeInTheDocument()
    expect(screen.getByTestId("status-cancelled")).toHaveTextContent("Cancelled from inception")
  })

  it("links the policies a term was renewed from and to, each to its own page", async () => {
    const first = option({ stage: "bound", relation: "renewal", source_reference: "OLD 7", source_option: 1 })
    await show(policyOf([first], { renewed_to: [{ reference: "ABC-9", source_option: 1 }, { reference: "ABC-10", source_option: 1 }] }))

    expect(screen.getAllByRole("link").map((link) => [link.textContent?.trim(), link.getAttribute("href")])).toEqual(
      expect.arrayContaining([["OLD 7", "/policies/OLD%207"], ["ABC-9", "/policies/ABC-9"], ["ABC-10", "/policies/ABC-10"]]),
    )
    fireEvent.click(screen.getByRole("link", { name: "OLD 7" }))
    expect(window.location.pathname).toBe("/policies/OLD%207")
  })

  it("keeps an archived quote and one made under its reference since apart, each said of its own screen alone", async () => {
    const put = option({ archived: true, taken_by: 2, relation: "renewal", source_reference: "OLD-7", source_option: 1 }, { insured: "Bode", inception_date: "2025-01-01", expiry_date: "2025-12-31" })
    await show(policyOf([put, option({ option: 2 })], { leads: 2 }))
    const page = () => within(screen.getByTestId("policy-page"))

    expect(tables()).toEqual([["Term 1", 1]])
    expect(row("ABC-1/2")).toBeInTheDocument()
    expect(screen.getByTestId("term-1")).toHaveTextContent(`Term 1${dayText("2026-01-01")}`)
    expect(page().queryByRole("link")).toBeNull()

    press("Archive (1)")
    // The head names who has the reference now, the row who it was for before.
    expect(screen.getByTestId("policy-head")).toHaveTextContent("Insured Acme")
    expect(within(row("ABC-1/1")).getByText("Bode")).toBeInTheDocument()
    expect(screen.getByTestId("term-1")).toHaveTextContent(`Term 1${dayText("2025-01-01")}`)
    expect(page().getByRole("link", { name: "OLD-7" })).toBeInTheDocument()
    const restore = within(row("ABC-1/1")).getByRole("button", { name: "Restore ABC-1/1" })
    expect(restore).toBeDisabled()
    expect(restore).toHaveAttribute("title", "Restore: ABC-1 is now used by ABC-1/2")
  })

  it("links no policy for a renewal that continues it", async () => {
    await show(policyOf([BOUND, option({ option: 2, term: 2, relation: "renewal", source_reference: "ABC-1", source_option: 1 })]))
    expect(within(screen.getByTestId("policy-page")).queryByRole("link")).toBeNull()
  })

  it("reads an entry from its row's Read and edits it from Edit, the row itself opening nothing", async () => {
    await show(policyOf([BOUND]))

    fireEvent.click(within(row("ABC-1/1")).getByText("Quote"))
    expect(window.location.pathname).toBe("/policies/ABC-1")
    fireEvent.click(screen.getByRole("button", { name: "Read ABC-1/1" }))
    expect(window.location.pathname).toBe("/quotes/ABC-1/1")
    await navigate("/policies/ABC-1", { force: true })
    fireEvent.click(screen.getByRole("button", { name: "Edit ABC-1/1" }))
    // Held as the asker's first, then opened to edit.
    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/ABC-1/1/edit"))
    expect(editAppQuote).toHaveBeenCalledWith("ABC-1", 1, expect.any(String))
  })

  it("says who is editing an entry whose Edit is pressed, staying on the page", async () => {
    const detail = { message: "jo@example.com is editing ABC-1/1.", error_code: "quote_being_edited", editor: "jo@example.com" }
    vi.mocked(editAppQuote).mockRejectedValueOnce(new ApiError("HTTP 409", 409, detail.message, { detail }, detail))
    await show(policyOf([BOUND]))

    fireEvent.click(screen.getByRole("button", { name: "Edit ABC-1/1" }))

    expect(await screen.findByText("jo@example.com is editing ABC-1/1")).toBeInTheDocument()
    expect(window.location.pathname).toBe("/policies/ABC-1")
  })

  it("lists the same actions for every entry, what its stage does not take off and saying why", async () => {
    const at = async (entry: Parameters<typeof policyOf>[0][number]) => {
      const view = await show(policyOf([entry]))
      const items = menu(entry.label)
      view.unmount()
      expect(items.map(([name]) => name)).toEqual(["Mark final", "Bind", "Mark not taken up", "Mark declined", "Reopen", "Action", "Amend", "MTA", "Cancel policy", "Renew", "Create alternative", "Undo bind", "Undo action"])
      const why = Object.fromEntries(items)
      return ["Mark final", "Bind", "Reopen", "Action", "Amend", "Undo bind", "Undo action"].map((item) => why[item])
    }
    const never = "Only an MTA or a cancellation is actioned"
    const [draft, only] = ["ABC-1/1 is a draft already", "Only a quote is reopened"]
    expect(await at(option())).toEqual([null, "Mark it final first", draft, never, "Still a draft: edit it instead", "ABC-1/1 is not bound", never])
    expect(await at(option({ bound_option: 2, current_option: 2 }))).toEqual([null, "ABC-1/2 is bound already", draft, never, "Still a draft: edit it instead", "ABC-1/1 is not bound", never])
    expect(await at(option({ archived: true }))).toEqual(["Restore it first", "Mark it final first", draft, never, "Still a draft: edit it instead", "ABC-1/1 is not bound", never])
    expect(await at(option({ stage: "final" }))).toEqual(["ABC-1/1 is final already", null, null, never, null, "ABC-1/1 is not bound", never])
    expect(await at(option({ stage: "final", bound_option: 2, current_option: 2 }))).toEqual(["ABC-1/1 is final already", "ABC-1/2 is bound already", null, never, null, "ABC-1/1 is not bound", never])
    expect(await at(BOUND)).toEqual(["ABC-1/1 is bound already", "ABC-1/1 is bound already", "ABC-1/1 is bound: undo the bind first", never, null, null, never])
    const [unmarked, unbound] = ["An MTA is actioned, not marked final", "An MTA is actioned, not bound"]
    const mta = (over: Partial<WorkbenchAppQuote>) => changeQuote({ reference: "ABC-1", label: "ABC-1/2", ...over }, "mta")
    expect(await at(mta({}))).toEqual([unmarked, unbound, only, null, "Still at quote: edit it instead", unbound, "ABC-1/2 is not actioned"])
    expect(await at(mta({ out_of_date: "ABC-1/3 was actioned since" }))).toEqual([unmarked, unbound, only, "Out of date: ABC-1/3 was actioned since", "Out of date: ABC-1/3 was actioned since", unbound, "ABC-1/2 is not actioned"])
    expect(await at(mta({ stage: "actioned", current_option: 2 }))).toEqual([unmarked, unbound, only, "ABC-1/2 is actioned already", "ABC-1/2 is actioned: make another MTA instead", unbound, null])
    const cancelled = changeQuote({ reference: "ABC-1", label: "ABC-1/2", stage: "actioned", current_option: 2 }, "cancellation")
    expect(await at(cancelled)).toEqual(["A cancellation is actioned, not marked final", "A cancellation is actioned, not bound", only, "ABC-1/2 is actioned already", "The policy is cancelled", "A cancellation is actioned, not bound", null])
    // What the entry says of where it stands is all in its row: the head does nothing.
    await show(policyOf([BOUND]))
    expect(within(screen.getByTestId("policy-head")).getAllByRole("button").map((button) => button.textContent)).toEqual(["Archive (0)"])
  })

  it.each([
    ["Draft", "Draft", option()],
    ["Final", "Final", option({ stage: "final" })],
    ["Bound", "Bound", BOUND],
    ["Declined", "Declined or Not taken up", option({ stage: "declined" })],
    ["Not taken up", "Declined or Not taken up", option({ stage: "not_taken_up" })],
    ["Quote", "MTA, at Quote", changeQuote()],
    ["Quote", "Cancellation, at Quote", changeQuote({}, "cancellation")],
    ["Actioned", "MTA, Actioned", changeQuote({ stage: "actioned", current_option: 2 })],
    ["Actioned", "Cancellation, Actioned", changeQuote({ stage: "actioned", current_option: 2 }, "cancellation")],
  ])("offers at %s what the docs' table and chart say of it: %s", async (stage, box, entry) => {
    await show(policyOf([entry]))
    const items = menu(entry.label)
    const offered = new Map<string | null, boolean>([
      ...items.map(([name, why]): [string | null, boolean] => [name, why === null]),
      ["Archive", !screen.getByRole<HTMLButtonElement>("button", { name: `Archive ${entry.label}` }).disabled],
      ["Save", readOnlyReason({ quote: entry, mode: "edit", editedBy: null, amending: null }) === null],
      ["Run an Export", quoteExporter(entry, false) !== null],
      ["Read, assign, write its note", true],
    ])
    const only = box.startsWith("MTA") ? ["An MTA"] : []
    const said = ACTIONS.map(([action, ...cells]) => [action, ["Yes", "For 30 days", ...only].includes(cells[STAGES.indexOf(stage)])])
    expect(Object.fromEntries(said)).toEqual(Object.fromEntries(offered))
    // The charts leave out what the table says of nearly every stage.
    const drawn = [...offered].flatMap(([name, on]) => (on && name !== "Run an Export" && name !== "Read, assign, write its note" ? [name] : []))
    expect(new Set(BOXES[box])).toEqual(new Set(drawn))
  })

  it("closes a quote of its own that is not bound, and gives a closed one no way on but Reopen", async () => {
    const at = async (entry: Parameters<typeof policyOf>[0][number]) => {
      const view = await show(policyOf([entry]))
      const why = Object.fromEntries(menu(entry.label))
      view.unmount()
      return ["Mark not taken up", "Mark declined", "Mark final", "Bind", "Reopen", "Amend"].map((item) => why[item])
    }
    const priced = { priced_release: release.id }
    const dated = option({ ...priced, stage: "final" })
    expect((await at(option(priced))).slice(0, 2)).toEqual(["Mark it final first", null])
    expect((await at(dated)).slice(0, 2)).toEqual([null, null])
    // Beside a bound option the rest are closed all the same.
    expect((await at({ ...dated, bound_option: 2, current_option: 2 })).slice(0, 2)).toEqual([null, null])
    expect((await at({ ...dated, archived: true })).slice(0, 2)).toEqual(["Restore it first", "Restore it first"])
    expect((await at(BOUND)).slice(0, 2)).toEqual(["ABC-1/1 is bound", "ABC-1/1 is bound"])
    expect((await at(changeQuote({ reference: "ABC-1", label: "ABC-1/2" }, "mta"))).slice(0, 2)).toEqual(["Only a quote is marked not taken up", "Only a quote is declined"])

    const declined = "ABC-1/1 is declined"
    expect(await at(option({ ...priced, stage: "declined" }))).toEqual([`${declined}: reopen it first`, `${declined} already`, `${declined}: reopen it first`, `${declined}: reopen it first`, null, `${declined}: reopen it instead`])
    const passed = "ABC-1/1 is not taken up"
    expect(await at(option({ ...priced, stage: "not_taken_up" }))).toEqual([`${passed} already`, `${passed}: reopen it first`, `${passed}: reopen it first`, `${passed}: reopen it first`, null, `${passed}: reopen it instead`])
    expect((await at(option({ ...priced, stage: "not_taken_up", bound_option: 2, current_option: 2 })))[3]).toBe("ABC-1/2 is bound already")
  })

  it("dates a term by an option still open before one that is closed, and by none archived", async () => {
    const dated = (at: number, day: string, over: Partial<WorkbenchAppQuote>) => option({ option: at, saved_at: `2026-10-1${at}T09:00:00+00:00`, ...over }, { inception_date: day })
    const [open, closed, archived] = [dated(1, "2026-01-01", {}), dated(2, "2026-02-02", { stage: "declined" }), dated(3, "2026-03-03", { archived: true })]
    const from = async (entries: WorkbenchAppQuote[]) => {
      const view = await show(policyOf(entries))
      const said = screen.getByTestId("term-1").textContent ?? ""
      view.unmount()
      return ["2026-01-01", "2026-02-02", "2026-03-03"].find((day) => said.startsWith(`Term 1${dayText(day)}`))
    }
    expect(await from([open, closed, archived])).toBe("2026-01-01")
    expect(await from([closed, archived])).toBe("2026-02-02")
  })

  it("says why a draft is not marked final, a final quote not bound and a change not actioned", async () => {
    const saved = (details: WorkbenchAppPolicyQuote["details"], over: Partial<WorkbenchAppPolicyQuote> = {}) => option({ priced_release: release.id, ...over }, details)
    for (const [entry, item, why] of [
      [saved({}), "Mark final", null],
      [saved({}, { priced_release: null }), "Mark final", "The quote has no price yet"],
      [saved({}, { priced_release: "older" }), "Mark final", "Saved on an earlier release: save it again first"],
      [saved({ validation_passed: false }), "Mark final", "The quote does not pass Validation"],
      [saved({}, { archived: true }), "Mark final", "Restore it first"],
      [saved({}, { stage: "final" }), "Bind", null],
      [saved({}, { stage: "final", bound_option: 2 }), "Bind", "ABC-1/2 is bound already"],
      [changeQuote({ priced_release: release.id, out_of_date: "ABC-1/3 was actioned since" }, "mta"), "Action", "Out of date: ABC-1/3 was actioned since"],
      // Nothing prices a cancellation: it is actioned on what it was saved charging.
      [changeQuote({}, "cancellation"), "Action", null],
      // One saved with a date its policy does not take fails its checks, and saved again would still.
      [saved({ transaction_type: "cancellation", validation_passed: false }, { kind: "cancellation", stage: "quote", priced_release: null }), "Action", "The quote does not pass Validation"],
      [{ ...BOUND, current_option: 2 }, "Amend", "ABC-1/2 is actioned"],
      [{ ...BOUND, locked_at: "2026-01-01T10:00:00+00:00" }, "Amend", "ABC-1/1 was bound more than 30 days ago: make an MTA instead"],
    ] as const) {
      const view = await show(policyOf([entry]))
      expect([entry.label, item, whyOff(entry.label, item)]).toEqual([entry.label, item, why])
      view.unmount()
    }
  })

  it("keeps a bind from being undone while anything rests on it, naming what does", async () => {
    const next = await show(policyOf([{ ...BOUND, next_bound: 2 }]))
    expect(whyOff("ABC-1/1", "Undo bind")).toBe("ABC-1/2 is bound for the next term")
    next.unmount()

    const mta = changeQuote({ option: 2, current_option: 1, source_option: 1 }, "mta")
    const renewal = option({ option: 2, term: 2, relation: "renewal", source_reference: "ABC-1", source_option: 1 })
    for (const beside of [mta, renewal]) {
      for (const archived of [false, true]) {
        const shown = await show(policyOf([BOUND, { ...beside, archived }]))
        expect(whyOff("ABC-1/1", "Undo bind")).toBe(archived ? null : "Archive ABC-1/2 first")
        shown.unmount()
      }
    }
    // Bound or not, which the policy it was renewed from does not know: a renewal archived is none.
    await show(policyOf([BOUND], { renewed_to: [{ reference: "R-1", source_option: 1 }] }))
    expect(whyOff("ABC-1/1", "Undo bind")).toBe("Renewed to R-1")
  })

  it("makes an MTA of an entry in the window over the page", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "ABC-1", stage: "bound" }))
    await show(policyOf([BOUND]))

    pick("ABC-1/1", "MTA")

    expect(await screen.findByRole("dialog", { name: "MTA of ABC-1/1" })).toBeInTheDocument()
    expect(openAppQuote).toHaveBeenCalledWith("ABC-1", 1)
    expect(window.location.pathname).toBe("/policies/ABC-1")
  })

  const mta = changeQuote({ priced_release: release.id }, "mta")
  it.each<[string, string, WorkbenchAppQuote, string, string, string]>([
    ["Mark final", "final", option({ priced_release: release.id }), "Mark ABC-1/1 final?", "ABC-1/1 is final", ""],
    ["Bind", "bind", option({ stage: "final" }), "Bind ABC-1/1?", "ABC-1/1 is bound", ""],
    ["Action", "action", { ...mta, reference: "ABC-1", label: "ABC-1/2" }, "Action ABC-1/2?", "ABC-1/2 is actioned", ""],
    ["Reopen", "reopen", option({ stage: "final" }), "Reopen ABC-1/1?", "ABC-1/1 is a draft again", "Why it is being reopened"],
    ["Reopen", "reopen", option({ stage: "declined" }), "It goes back to draft, to be changed or marked final.", "ABC-1/1 is a draft again", "Why it is being reopened"],
    ["Mark declined", "declined", option(), "Decline ABC-1/1?", "ABC-1/1 is declined", "Why it is declined"],
    ["Mark not taken up", "not_taken_up", option({ stage: "final" }), "Mark ABC-1/1 not taken up?", "ABC-1/1 is marked not taken up", "Why it was not taken up"],
    ["Undo bind", "undo", BOUND, "Undo the bind of ABC-1/1?", "ABC-1/1 is final again", "Why it is being undone"],
    ["Undo action", "undo", { ...mta, reference: "ABC-1", label: "ABC-1/2", stage: "actioned", current_option: 2 }, "Undo the action of ABC-1/2?", "ABC-1/2 is at quote again", "Why it is being undone"],
  ])("asks before a %s and makes it, the page staying and read again", async (item, change, entry, question, done, why) => {
    const sent = vi.mocked(change === "bind" || change === "action" || change === "undo" ? changeAppQuoteOnce : changeAppQuote).mockResolvedValue({ quote: entry })
    await show(policyOf([entry]))

    pick(entry.label, item)
    expect(screen.getByTestId("question")).toHaveTextContent(question)
    answerQuestion("Cancel")
    await vi.waitFor(() => expect(screen.queryByTestId("question")).toBeNull())
    expect(sent).not.toHaveBeenCalled()

    pick(entry.label, item)
    if (why !== "") fireEvent.change(screen.getByLabelText(why), { target: { value: "A slip" } })
    answerQuestion(item)
    expect(await screen.findByText(done)).toBeInTheDocument()
    expect(sent.mock.calls.map((call) => call.slice(0, 5))).toEqual([["ABC-1", entry.option, change, 1, why === "" ? {} : { reason: "A slip" }]])
    expect(fetchAppPolicy).toHaveBeenCalledTimes(2)
    expect([window.location.pathname, vi.mocked(editAppQuote).mock.calls]).toEqual(["/policies/ABC-1", []])
  })

  it("says that what was typed and never saved is no part of a quote marked final", async () => {
    await show(policyOf([option({ priced_release: release.id })]))
    pick("ABC-1/1", "Mark final")
    expect(screen.getByTestId("question")).not.toHaveTextContent("unsaved")
    answerQuestion("Cancel")

    writeDraft(draftKey(release.pipeline_name, release.principal ?? "", "ABC-1/1"), { values: { policy: [{ state: "CA" }] }, version: 1, places: {}, keptAt: "2026-10-12T10:00:00Z", pending: null })
    pick("ABC-1/1", "Mark final")
    expect(screen.getByTestId("question")).toHaveTextContent("Your unsaved changes to it are left out.")
  })

  it("reads the page again when a change is refused, and sends one with no answer again as it was", async () => {
    vi.mocked(changeAppQuoteOnce)
      .mockRejectedValueOnce(new ApiError("HTTP 409", 409, "no", {}, { message: "jo is editing ABC-1/1.", error_code: "quote_being_edited", editor: "jo" }))
      .mockRejectedValueOnce(new ServerUnreachableError("/api/app", new TypeError("Failed to fetch")))
      .mockResolvedValueOnce(changed({ reference: "ABC-1", stage: "bound", version: 2 }))
    await show(policyOf([option({ stage: "final" })]))
    const bind = () => {
      pick("ABC-1/1", "Bind")
      answerQuestion("Bind")
    }

    bind()
    expect(await screen.findByText("Could not bind ABC-1/1: jo is editing ABC-1/1.")).toBeInTheDocument()
    await vi.waitFor(() => expect(fetchAppPolicy).toHaveBeenCalledTimes(2))
    bind()
    expect(await screen.findByText("Could not bind ABC-1/1: Haute's server could not be reached.")).toBeInTheDocument()
    expect(fetchAppPolicy).toHaveBeenCalledTimes(2)
    bind()
    expect(await screen.findByText("ABC-1/1 is bound")).toBeInTheDocument()
    const keys = vi.mocked(changeAppQuoteOnce).mock.calls.map((call) => call[5])
    expect([keys[0] === keys[1], keys[1] === keys[2]]).toEqual([false, true])
  })

  it("opens a bound entry to edit for its details to be amended there", async () => {
    await show(policyOf([BOUND]))
    pick("ABC-1/1", "Amend")
    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/ABC-1/1/edit"))
    expect(editAppQuote).toHaveBeenCalledTimes(1)
    expect(screen.queryByTestId("question")).toBeNull()
  })

  it("turns off in a row's menu what an option bound in its term rules out, saying which", async () => {
    await show(policyOf([option({ bound_option: 2, current_option: 2 }), option({ option: 2, stage: "bound" }), option({ option: 3, term: 2, stage: "final", earliest_inception: "2026-01-01" })], { leads: 2 }))

    const made = ["MTA", "Cancel policy", "Renew", "Create alternative"]
    const off = (label: string) => menu(label).filter(([item, why]) => why !== null && made.includes(item ?? ""))
    expect(off("ABC-1/1")).toEqual(["MTA", "Cancel policy", "Renew", "Create alternative"].map((item) => [item, "ABC-1/2 is bound"]))
    expect(off("ABC-1/2")).toEqual([["Create alternative", "ABC-1/2 is bound"]])
    expect(screen.getByRole("button", { name: "Archive ABC-1/2" })).toBeDisabled()
    expect(screen.getByRole("button", { name: "Archive ABC-1/2" })).toHaveAttribute("title", "Archive: ABC-1/2 is bound")
    expect(screen.getByRole("button", { name: "Archive ABC-1/1" })).toBeEnabled()
    expect(whyOff("ABC-1/2", "Undo bind")).toBe("Archive ABC-1/3 first")
    // An option of the next term is none of the first term's.
    expect(off("ABC-1/3")).toEqual([["MTA", "Bind it first"], ["Cancel policy", "Bind it first"]])
  })

  it("names the reference as the release's form names it where an alternative is offered", async () => {
    const sheets = sheetForm()
    useAppStore.setState({ form: { ...sheets, schema: { tables: [detailsTable({}, "policy_number"), ...sheets.schema.tables] } } })
    await show(policyOf([option()]))

    expect(screen.getByRole("heading", { name: "Policy number ABC-1" })).toBeInTheDocument()
    expect(screen.queryByRole("columnheader", { name: "Policy number" })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Actions for ABC-1/1" }))
    expect(screen.getByRole("menuitem", { name: "Create alternative" })).toHaveAttribute("title", "A new option under this policy number, from this quote's values")
  })

  it.each([
    ["Renew", "Renew ABC-1/1"],
    ["Create alternative", "Alternative of ABC-1/1"],
  ])("opens the window for %s from a row's menu", async (item, title) => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "ABC-1" }, { values: { quote_details: [{ insured: "Acme" }] } }))
    await show(policyOf([option()]))
    pick("ABC-1/1", item)
    const opened = await screen.findByRole("dialog", { name: title })
    await vi.waitFor(() => expect(within(opened).getByRole("textbox", { name: "Insured" })).toHaveValue("Acme"))
  })

  it("copies an entry's link", async () => {
    const writeText = vi.fn(async () => {})
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } })
    await show(policyOf([option({ reference: "ABC 1", option: 2 })]))

    press("Copy link to ABC 1/2")
    await vi.waitFor(() => expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/quotes/ABC%201/2`))
    expect(await screen.findByText("Link to ABC 1/2 copied")).toBeInTheDocument()
  })

  it.each([
    // The window is 768 tall, and the menu 400, or 440 with the tallest of its reasons shown.
    ["below its button", 100, { top: "134px", left: "810px" }],
    ["above it, held by its foot, where the window has no room below", 600, { bottom: "172px", left: "810px" }],
    ["to its left where a reason shown would leave the window below", 320, { top: "320px", left: "726px" }],
    ["to its left where it has room neither below nor above", 380, { top: "324px", left: "726px" }],
  ])("opens a row's menu %s", async (_, buttonTop, at) => {
    await show(policyOf([option()]))
    const [button, menu, why] = [new DOMRect(920, buttonTop, 80, 30), new DOMRect(0, 0, 190, 400), new DOMRect(0, 0, 190, 40)]
    const measured = vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      if (this.dataset.why !== undefined) return this.style.display === "block" ? why : new DOMRect()
      return this.getAttribute("role") === "menu" ? menu : button
    })
    fireEvent.click(screen.getByRole("button", { name: "Actions for ABC-1/1" }))
    expect(screen.getByRole("menu")).toHaveStyle(at)
    measured.mockRestore()
  })

  it("keeps one row's menu open at a time, closing one the focus leaves, and gives the focus back on Escape", async () => {
    await show(policyOf([option(), option({ option: 2 })]))
    const [first, second] = [1, 2].map((each) => screen.getByRole("button", { name: `Actions for ABC-1/${each}` }))
    fireEvent.click(first)
    expect(screen.getByRole("menuitem", { name: "Mark final" })).toHaveFocus()

    // Shift+Tab to the next row's button, and Enter on it.
    act(() => second.focus())
    fireEvent.click(second)
    expect(screen.getAllByRole("menu").map((menu) => menu.getAttribute("aria-label"))).toEqual(["Actions for ABC-1/2"])
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" })
    expect(screen.queryByRole("menu")).toBeNull()
    expect(second).toHaveFocus()
  })

  it("takes the keyboard to an action that is off, says why there, and does nothing on it", async () => {
    await show(policyOf([option()]))
    fireEvent.click(screen.getByRole("button", { name: "Actions for ABC-1/1" }))
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "ArrowDown" })

    const bind = screen.getByRole("menuitem", { name: "Bind" })
    expect(bind).toHaveFocus()
    expect(bind).toHaveAttribute("aria-disabled", "true")
    expect(bind).toHaveAccessibleDescription("Mark it final first")
    fireEvent.click(bind)
    expect(screen.getByRole("menu")).toBeInTheDocument()
    expect(screen.queryByTestId("question")).toBeNull()
  })

  it.each([
    ["left", null],
    ["moved to another policy", "XYZ-2"],
  ])("drops a question asked about an entry once the page is %s", async (_, next) => {
    const view = await show(policyOf([option({ stage: "final" })]))
    pick("ABC-1/1", "Bind")
    expect(screen.getByTestId("question")).toHaveTextContent("Bind ABC-1/1?")

    vi.mocked(fetchAppPolicy).mockResolvedValue(policyOf([option({ reference: "XYZ-2" })]))
    if (next === null) view.unmount()
    else view.rerender(<Shown reference={next} />)

    expect(useQuestionStore.getState().question).toBeNull()
    await act(async () => useQuestionStore.getState().answer({ choice: "confirm", reason: "" }))
    expect(changeAppQuoteOnce).not.toHaveBeenCalled()
  })

  it("says what came of an archive's Undo pressed once its page was left", async () => {
    vi.mocked(changeAppQuote)
      .mockResolvedValueOnce(changed({ reference: "ABC-1", archived: true, version: 2 }))
      .mockRejectedValueOnce(new ApiError("HTTP 409", 409, "moved", {}, { message: "ABC-1/1 has changed" }))
    const view = await show(policyOf([option()]))
    press("Archive ABC-1/1")
    const undo = await undoOf("Archived ABC-1/1")

    vi.mocked(fetchAppPolicy).mockResolvedValue(policyOf([option({ reference: "XYZ-2" })]))
    view.rerender(<Shown reference="XYZ-2" />)
    await screen.findByRole("heading", { name: "Quote reference XYZ-2" })
    fireEvent.click(undo)

    expect(await screen.findByText("Could not restore ABC-1/1: ABC-1/1 has changed")).toBeInTheDocument()
  })

  it("restores no change of a version undone since, saying what to do first", async () => {
    const draft = changeQuote({ option: 2, archived: true })
    await show(policyOf([option({ stage: "final" }), draft]))
    press("Archive (1)")

    const restore = screen.getByRole("button", { name: "Restore ABC-1/2" })
    expect(restore).toBeDisabled()
    expect(restore).toHaveAttribute("title", "Restore: ABC-1/1 was undone: bind it first")
  })

  it("archives an entry with Undo, which restores it, the page read again after each", async () => {
    vi.mocked(changeAppQuote).mockResolvedValueOnce(changed({ reference: "ABC-1", archived: true, version: 2 })).mockResolvedValueOnce(changed({ reference: "ABC-1", version: 3 }))
    await show(policyOf([option()]))

    press("Archive ABC-1/1")
    fireEvent.click(await undoOf("Archived ABC-1/1"))

    await vi.waitFor(() => expect(changeAppQuote).toHaveBeenCalledTimes(2))
    expect(vi.mocked(changeAppQuote).mock.calls).toEqual([
      ["ABC-1", 1, "archive", 1, {}],
      ["ABC-1", 1, "restore", 2, {}],
    ])
    await vi.waitFor(() => expect(fetchAppPolicy).toHaveBeenCalledTimes(3))
  })

  it("leaves out the second click of a double click, which lands on the row that moved up into the first's place", async () => {
    await show(policyOf([option(), option({ option: 2, archived: true })]))

    fireEvent.click(screen.getByRole("button", { name: "Archive ABC-1/1" }), { detail: 2 })
    press("Archive (1)")
    fireEvent.click(screen.getByRole("button", { name: "Restore ABC-1/2" }), { detail: 2 })

    expect(changeAppQuote).not.toHaveBeenCalled()
  })

  it("leaves the policy showing when an entry of the one before it is restored late", async () => {
    vi.mocked(changeAppQuote).mockResolvedValue(changed({ reference: "ABC-1", archived: true, version: 2 }))
    const view = await show(policyOf([option()]))
    press("Archive ABC-1/1")
    const undo = await undoOf("Archived ABC-1/1")

    vi.mocked(fetchAppPolicy).mockResolvedValue(policyOf([option({ reference: "XYZ-2" })]))
    view.rerender(<Shown reference="XYZ-2" />)
    await screen.findByRole("heading", { name: "Quote reference XYZ-2" })
    vi.mocked(fetchAppPolicy).mockClear()
    await act(async () => fireEvent.click(undo))

    expect(changeAppQuote).toHaveBeenCalledTimes(2)
    expect(fetchAppPolicy).not.toHaveBeenCalled()
    expect(screen.getByRole("heading", { name: "Quote reference XYZ-2" })).toBeInTheDocument()
  })

  it("restores an archived entry, and says when one could not be archived", async () => {
    vi.mocked(changeAppQuote).mockResolvedValueOnce(changed({ reference: "ABC-1", version: 2 })).mockRejectedValueOnce(new ApiError("HTTP 409", 409, "moved", {}, { message: "ABC-1/2 has changed" }))
    await show(policyOf([option({ archived: true }), option({ option: 2 })]))

    press("Archive (1)")
    press("Restore ABC-1/1")
    expect(await screen.findByText("Restored ABC-1/1")).toBeInTheDocument()
    expect(changeAppQuote).toHaveBeenCalledWith("ABC-1", 1, "restore", 1, {})
    press("Back")
    press("Archive ABC-1/2")
    expect(await screen.findByText("Could not archive ABC-1/2: ABC-1/2 has changed")).toBeInTheDocument()
  })

  it("offers one who may only read quotes Read and Copy link alone", async () => {
    useAppStore.setState({ release: { ...release, can_edit: false, edit_role: "Quotes.Edit" } })
    await show(policyOf([BOUND]))

    expect(screen.getByRole("button", { name: "Read ABC-1/1" })).toBeInTheDocument()
    expect(within(row("ABC-1/1")).getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual(["Copy link to ABC-1/1", "Read ABC-1/1"])
  })

  it("leads back to the list as it was last shown", async () => {
    routeOf({ pathname: "/", search: "?status=bound&q=acme" })
    await show(policyOf([BOUND]))
    expect(screen.getByRole("link", { name: "Quotes" })).toHaveAttribute("href", "/?status=bound&q=acme")
  })

  it("says a reference the app keeps nothing under is none of its own", async () => {
    vi.mocked(fetchAppPolicy).mockRejectedValue(new ApiError("HTTP 404", 404, "The app keeps nothing under ABC-1."))
    render(<Shown reference="ABC-1" />)
    expect(screen.getByRole("status", { name: "Reading the policy" })).toBeInTheDocument()
    expect(await screen.findByTestId("policy-missing")).toHaveTextContent("The app keeps nothing under ABC-1.")
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull()
  })

  it("says why a policy could not be read, and reads it again on Retry", async () => {
    vi.mocked(fetchAppPolicy).mockRejectedValueOnce(new ApiError("HTTP 500", 500, "The store is down")).mockResolvedValue(policyOf([BOUND]))
    render(<Shown reference="ABC-1" />)
    expect(await screen.findByRole("alert")).toHaveTextContent("The policy could not be read: The store is down")
    fireEvent.click(screen.getByRole("button", { name: "Retry" }))
    expect(await screen.findByTestId("policy-head")).toBeInTheDocument()
  })

  it("asks again for a policy the quote store refused, saying why until it is read", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.mocked(fetchAppPolicy).mockRejectedValueOnce(storeRefusal(MISFIT)).mockRejectedValueOnce(storeRefusal(MISFIT)).mockResolvedValue(policyOf([BOUND]))
    render(<Shown reference="ABC-1" />)

    expect(await screen.findByTestId("policy-error")).toHaveTextContent("Missing fields: policy.state")
    await act(async () => vi.advanceTimersByTime(QUOTES_RECHECK_MS))
    expect(fetchAppPolicy).toHaveBeenCalledTimes(2)
    expect(screen.getByTestId("policy-error")).toHaveTextContent("Missing fields: policy.state")
    await act(async () => vi.advanceTimersByTime(QUOTES_RECHECK_MS))
    expect(await screen.findByTestId("policy-head")).toBeInTheDocument()
    await act(async () => vi.advanceTimersByTime(QUOTES_RECHECK_MS * 3))
    expect(fetchAppPolicy).toHaveBeenCalledTimes(3)
  })
})
