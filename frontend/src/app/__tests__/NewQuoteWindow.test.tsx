/**
 * The New quote window (specs/workbench): the reference and the quote_details columns the
 * underwriter types, drawn as a Collection draws them and checked whatever the sheets show;
 * Create off until the reference fits, a required detail left for Mark final to ask for; a
 * reference taken as keyed, its case kept; a quote made over a new quote's defaults, or a
 * quote's values for a duplicate or a renewal, and taken to its own address; Cancel and
 * Escape making nothing; a reference in use refused with Open it; and a creation whose answer
 * is lost kept in the tab, tried again exactly as it was, and offered back after a reload.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"

vi.mock("../../api/app", () => ({
  createAppQuote: vi.fn(),
  openAppQuote: vi.fn(),
  editAppQuote: vi.fn(async () => ({ editor: "ana@example.com", lease_seconds: 180 })),
  releaseAppQuote: vi.fn(async () => {}),
}))

import { createAppQuote, openAppQuote } from "../../api/app"
import { ApiError } from "../../api/client"
import type { FormSpec, SchemaColumn, WorkbenchAppQuoteResponse } from "../../api/types"
import ToastContainer from "../../components/Toast"
import useToastStore from "../../stores/useToastStore"
import { column, transactionTable, detailsTable, sheetForm } from "../../workbench/__tests__/fixtures"
import { dayText } from "../../utils/isoDate"
import NewQuoteWindow from "../NewQuoteWindow"
import { keptCreationKey, readKeptCreation } from "../quoteValues"
import { navigate, setLeaveGuard } from "../route"
import useAppStore from "../useAppStore"
import useNewQuoteStore, { windowFields, windowProblems } from "../useNewQuoteStore"
import { answer, changeQuote, MISFIT, release, storeRefusal } from "./fixtures"
import { ServerUnreachableError } from "../../api/transportErrors"

const store = () => useNewQuoteStore.getState()
const KEPT = keptCreationKey("motor", "ana@example.com")
const made = (overrides: Parameters<typeof answer>[0] = {}) => answer({ reference: "ABC-1", priced_release: null, ...overrides })

/** The release's form: Haute's own tables first, as every form holds them, their columns as `set` sets them, by name. */
function formWith(set: Record<string, Partial<SchemaColumn>> = {}): FormSpec {
  const sheets = sheetForm()
  const own = [detailsTable(), transactionTable()].map((table) => ({ ...table, inputs: table.inputs.map((column) => ({ ...column, ...set[column.name] })) }))
  return { ...sheets, schema: { tables: [...own, ...sheets.schema.tables] } }
}

const windowShown = () => screen.getByTestId("new-quote-window")
const field = (label: string) => within(windowShown()).getByLabelText(label)
/** Key `value` into the field labelled `label`, committed as leaving it commits it. */
const key = (label: string, value: string) => {
  fireEvent.change(field(label), { target: { value } })
  fireEvent.blur(field(label))
}
const create = () => screen.getByTestId("new-quote-create")

function shown() {
  return render(
    <>
      <NewQuoteWindow />
      <ToastContainer />
    </>,
  )
}

describe("NewQuoteWindow", () => {
  let form: FormSpec
  beforeEach(async () => {
    form = formWith()
    useAppStore.setState({ release, form, revision: "rev-9", people: [], releaseChanged: false })
    useNewQuoteStore.setState({ shown: null })
    useToastStore.setState({ toasts: [] })
    await navigate("/", { force: true })
  })

  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
    setLeaveGuard(null)
    window.sessionStorage.clear()
    window.localStorage.clear()
  })

  it("asks for the reference and the details the underwriter types, in the table's order, each drawn as a Collection draws it", () => {
    form = formWith({ broker: { options: ["Marsh", "Aon"] }, insured: { placeholder: "Company name" } })
    useAppStore.setState({ form })
    shown()

    act(() => store().openNew())

    expect(screen.getByRole("dialog", { name: "New quote" })).toBeInTheDocument()
    const labels = within(windowShown()).getAllByTestId(/^label-quote_details:/).map((label) => label.dataset.testid?.slice("label-quote_details:".length))
    expect(labels).toEqual(["quote_reference", "quote_name", "insured", "broker", "inception_date", "expiry_date", "is_renewal"])
    // The reference is always required, and typed here though the sheets keep it read only.
    expect(within(windowShown()).getByTestId("label-quote_details:quote_reference")).toHaveTextContent("Quote reference *")
    expect(field("Quote reference")).toBeEnabled()
    expect(field("Quote reference")).toHaveFocus()
    expect(field("Broker").tagName).toBe("SELECT")
    expect(field("Insured")).toHaveAttribute("placeholder", "Company name")
    expect(field("Inception date")).toHaveAttribute("type", "date")
    expect(field("Is renewal")).toHaveAttribute("type", "checkbox")
  })

  it.each([
    ["int", null, ["01", "1.5", "+1", "1e2", "9223372036854775808"], "0"],
    ["int", 4, ["123", "0123", "12345", "abcd"], "1234"],
    ["str", null, ["A-B", "A B"], "001Ab"],
  ] as const)("checks %s references with %s digits before creation", (type, digits, invalid, valid) => {
    form = formWith({ quote_reference: { type } })
    form.schema.reference_format = { type, digits, alphanumeric: type === "str" }
    useAppStore.setState({ form })
    shown()
    act(() => store().openNew())
    key("Quote name", "Fleet")
    for (const value of invalid) {
      key("Quote reference", value)
      expect(create()).toBeDisabled()
      expect(field("Quote reference")).toHaveAttribute("aria-invalid", "true")
    }
    key("Quote reference", valid)
    expect(create()).toBeEnabled()
    expect(store().shown?.reference).toBe(valid)
  })

  it("keeps Create off until the reference fits, a required detail left empty for marking the quote final to ask for", () => {
    form = formWith({ insured: { required: true } })
    useAppStore.setState({ form })
    shown()
    act(() => store().openNew())

    key("Quote reference", "ABC/1")
    key("Quote name", "Fleet")
    expect(create()).toBeDisabled()
    expect(field("Quote reference")).toHaveAttribute("title", "No / in the quote reference")
    key("Quote reference", "x".repeat(41))
    expect(field("Quote reference")).toHaveAttribute("title", "At most 40 characters")
    // An address reads them as folders.
    for (const folder of [".", ".."]) {
      key("Quote reference", folder)
      expect(create()).toBeDisabled()
      expect(field("Quote reference")).toHaveAttribute("title", "Not . or ..")
    }
    key("Quote reference", "ABC-1")
    key("Quote name", "Fleet")
    key("Insured", "   ")

    // Insured is required: its star says so, but only Mark final asks for it.
    expect(within(windowShown()).getByTestId("label-quote_details:insured")).toHaveTextContent("Insured *")
    expect(create()).toBeEnabled()
    expect(field("Insured")).not.toHaveAttribute("aria-invalid")
  })

  it("keeps Create off until the quote is named, as its name is never changed after", () => {
    shown()
    act(() => store().openNew())

    key("Quote reference", "ABC-1")
    expect(within(windowShown()).getByTestId("label-quote_details:quote_name")).toHaveTextContent("Quote name *")
    expect(create()).toBeDisabled()
    expect(create()).toHaveAttribute("title", "Quote name: Required")
    key("Quote name", "   ")
    expect(create()).toBeDisabled()
    key("Quote name", "Fleet")

    expect(create()).toBeEnabled()
  })

  it("makes an alternative from its source's values under its reference, which takes no typing, as its next option", async () => {
    // A later release tightened the rule. Inherited references keep their punctuation.
    form.schema.reference_format = { type: "str", alphanumeric: true, digits: null }
    const values = { policy: [{ state: "CA" }], quote_details: [{ quote_reference: "Q-000001", quote_option: "1", stage: "final", quote_name: "Fleet", insured: "Acme" }] }
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "final" }, { values }))
    vi.mocked(createAppQuote).mockResolvedValue(made({ reference: "Q-000001", option: 2, relation: "alternative" }))
    shown()

    await act(() => store().openDerived({ reference: "Q-000001", option: 1, relation: "alternative" }, { label: "Q-000001/1" }))

    expect(screen.getByRole("dialog", { name: "Alternative of Q-000001/1" })).toBeInTheDocument()
    expect(field("Quote reference")).toHaveValue("Q-000001")
    expect(field("Quote reference")).toBeDisabled()
    expect(field("Quote name")).toHaveValue("Fleet")
    act(() => store().setReference("XYZ-9"))
    expect(field("Quote reference")).toHaveValue("Q-000001")
    key("Quote name", "Fleet, option 2")
    fireEvent.click(create())

    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/Q-000001/2/edit"))
    const [body, source, reference] = vi.mocked(createAppQuote).mock.calls[0]
    // Made under its source's reference, so it names none of its own.
    expect([source, reference]).toEqual([{ reference: "Q-000001", option: 1, relation: "alternative" }, null])
    expect(body.values).toEqual({ policy: [{ state: "CA" }], quote_details: [{ quote_name: "Fleet, option 2", insured: "Acme" }] })
  })

  describe("changing a policy", () => {
    const DATES = { inception_date: "2026-01-01", expiry_date: "2026-12-31" }
    const HELD = { quote_reference: "ABC-1", quote_option: "1", quote_name: "Fleet", insured: "Acme", ...DATES }
    const labels = () => within(windowShown()).getAllByTestId(/^label-(?:quote_details|transaction_details):/).map((label) => label.dataset.testid?.split(":")[1])
    /** What a cancellation's fee is until another is typed. */
    const FEE = { fee: { default_value: "25", cancellation_default: "35" } }
    const policy = (details: Record<string, string | boolean> = HELD, quote: Parameters<typeof answer>[0] = {}, dropped: string[] = [], transaction: Record<string, string> = { transaction_type: "quote" }) =>
      vi.mocked(openAppQuote).mockResolvedValue(
        answer({ reference: "ABC-1", stage: "bound", content_version: 3, version: 7, ...quote }, { values: { policy: [{ state: "NY" }], quote_details: [details], transaction_details: [transaction] }, dropped }),
      )
    const open = (relation: "mta" | "cancellation" | "alternative", option = 1) => act(() => store().openDerived({ reference: "ABC-1", option, relation }, { label: `ABC-1/${option}` }))

    it("asks an MTA for its date, in the policy's period, and makes it from the policy as the window was filled", async () => {
      policy({ ...HELD, is_renewal: true })
      vi.mocked(createAppQuote).mockResolvedValue(made({ option: 2, stage: "quote" }))
      shown()
      await open("mta")

      expect(screen.getByRole("dialog", { name: "MTA of ABC-1/1" })).toBeInTheDocument()
      // Its reference, name, insured, broker and dates are the policy's, so the window does not
      // ask for them.
      expect(labels()).toEqual(["effective_date", "rates_basis"])
      expect(field("Effective date")).toHaveFocus()
      // At the effective date's rates until the policy's own are picked, and never at none.
      expect(field("Rates basis")).toHaveValue("Effective date")
      expect(within(field("Rates basis")).getAllByRole("option").map((each) => each.textContent)).toEqual(["Inception", "Effective date"])
      fireEvent.blur(field("Effective date"))
      expect(create()).toHaveAttribute("title", "Effective date: Required")
      for (const day of ["2025-12-31", "2027-01-01"]) {
        key("Effective date", day)
        expect(create()).toBeDisabled()
        expect(field("Effective date")).toHaveAttribute("title", `${dayText("2026-01-01")} to ${dayText("2026-12-31")}`)
      }
      key("Effective date", "2026-08-08")
      fireEvent.change(field("Rates basis"), { target: { value: "Inception" } })
      fireEvent.click(create())

      await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/ABC-1/2/edit"))
      const [body, source, reference] = vi.mocked(createAppQuote).mock.calls[0]
      expect([source, reference]).toEqual([{ reference: "ABC-1", option: 1, relation: "mta", content_version: 3 }, null])
      expect(body.values).toEqual({
        policy: [{ state: "NY" }],
        quote_details: [{ quote_name: "Fleet", insured: "Acme", ...DATES, is_renewal: true }],
        transaction_details: [{ effective_date: "2026-08-08", rates_basis: "Inception" }],
      })
    })

    it("asks a cancellation whether it is from inception, for its date, its reason, its fee and whether the fees go back, the reason one there must be", async () => {
      form = formWith({ ...FEE, cancellation_reason: { options: ["Sold", "Non-payment"] } })
      useAppStore.setState({ form })
      policy()
      vi.mocked(createAppQuote).mockResolvedValue(made({ option: 2, stage: "quote" }))
      shown()
      await open("cancellation")

      expect(screen.getByRole("dialog", { name: "Cancel policy ABC-1/1" })).toBeInTheDocument()
      expect(labels()).toEqual(["cancelled_from_inception", "effective_date", "cancellation_reason", "fee", "refund_fees"])
      expect(field("Fee")).toHaveValue("35.00")
      key("Effective date", "2026-08-08")
      expect(create()).toHaveAttribute("title", "Cancellation reason: Required")
      fireEvent.change(field("Cancellation reason"), { target: { value: "Sold" } })
      expect(create()).toBeEnabled()
      fireEvent.click(create())

      await vi.waitFor(() => expect(createAppQuote).toHaveBeenCalledOnce())
      const [body, source] = vi.mocked(createAppQuote).mock.calls[0]
      expect(source).toMatchObject({ relation: "cancellation", content_version: 3 })
      expect(body.values.quote_details).toEqual([{ quote_name: "Fleet", insured: "Acme", ...DATES }])
      expect(body.values.transaction_details).toEqual([{ effective_date: "2026-08-08", cancellation_reason: "Sold", fee: "35" }])
    })

    it("cancels from inception with no date to type, the fees going back and its own at none, until they are changed", async () => {
      form = formWith(FEE)
      useAppStore.setState({ form })
      policy()
      vi.mocked(createAppQuote).mockResolvedValue(made({ option: 2, stage: "quote" }))
      shown()
      await open("cancellation")
      key("Effective date", "2026-08-08")
      fireEvent.click(field("Cancelled from inception"))

      expect(field("Effective date")).toBeDisabled()
      expect(field("Effective date")).toHaveValue(DATES.inception_date)
      expect(field("Refund fees")).toBeChecked()
      expect(field("Fee")).toHaveValue("")
      fireEvent.click(field("Cancelled from inception"))
      expect(field("Effective date")).toHaveValue("")
      expect(field("Fee")).toHaveValue("35.00")
      expect(field("Refund fees")).not.toBeChecked()

      fireEvent.click(field("Cancelled from inception"))
      key("Cancellation reason", "Not wanted")
      fireEvent.click(create())
      await vi.waitFor(() => expect(createAppQuote).toHaveBeenCalledOnce())
      const { values } = vi.mocked(createAppQuote).mock.calls[0][0]
      expect(values.transaction_details).toEqual([{ cancelled_from_inception: true, effective_date: DATES.inception_date, cancellation_reason: "Not wanted", fee: "", refund_fees: true }])
    })

    it("dates an MTA of an MTA afresh, on any day the policy covers, and keeps an alternative's date", async () => {
      const mta = { ...HELD, quote_option: "2" }
      const priced = { transaction_type: "mta", effective_date: "2026-08-08", rates_basis: "Inception" }
      policy(mta, { option: 2, stage: "actioned" }, [], priced)
      shown()
      await open("mta", 2)
      expect(field("Effective date")).toHaveValue("")
      expect(field("Rates basis")).toHaveValue("Effective date")
      key("Effective date", "2025-12-31")
      expect(field("Effective date")).toHaveAttribute("title", `${dayText("2026-01-01")} to ${dayText("2026-12-31")}`)
      // The day before the MTA it is made of.
      key("Effective date", "2026-08-07")
      expect(create()).toBeEnabled()
      act(() => store().close())

      const at = changeQuote()
      policy(mta, { option: 2, stage: "quote", details: at.details, relation: "mta" }, [], priced)
      vi.mocked(createAppQuote).mockResolvedValue(made({ option: 3, stage: "quote" }))
      await open("alternative", 2)
      expect(screen.getByRole("dialog", { name: "Alternative of ABC-1/2" })).toBeInTheDocument()
      expect(labels()).toEqual(["effective_date", "rates_basis"])
      expect(field("Effective date")).toHaveValue("2026-08-08")
      expect(field("Rates basis")).toHaveValue("Inception")
      fireEvent.click(create())
      await vi.waitFor(() => expect(createAppQuote).toHaveBeenCalledOnce())
      const [body, source, reference] = vi.mocked(createAppQuote).mock.calls[0]
      expect([source, reference]).toEqual([{ reference: "ABC-1", option: 2, relation: "alternative" }, null])
      expect(body.values.quote_details).toEqual([{ quote_name: "Fleet", insured: "Acme", ...DATES }])
      expect(body.values.transaction_details).toEqual([{ effective_date: "2026-08-08", rates_basis: "Inception" }])
    })

    it.each([
      ["none of it to an MTA", "mta", {}, { effective_date: "2026-08-08", rates_basis: "Effective date" }],
      ["none of it to a cancellation", "cancellation", {}, { effective_date: "2026-08-08", cancellation_reason: "Sold" }],
      ["it to an MTA's alternative, with the MTA's fee", "alternative", { transaction_type: "mta", rates_basis: "Inception", fee: "20" }, { effective_date: "2026-08-08", rates_basis: "Inception", fee: "20", laid_up_days: "30" }],
      ["it to a cancellation's alternative, with the fee typed in the window", "alternative", { transaction_type: "cancellation", cancellation_reason: "Sold", fee: "20" }, { effective_date: "2026-08-08", cancellation_reason: "Sold", fee: "40", laid_up_days: "30" }],
    ] as const)("gives what the project adds to its entry, and %s", async (_what, relation, held, made_of) => {
      form.schema.tables.splice(1, 1, transactionTable({ inputs: [column("laid_up_days", { type: "int" })] }))
      const kind = "transaction_type" in held ? held.transaction_type : "quote"
      policy(HELD, { stage: kind === "quote" ? "bound" : "quote", details: { ...changeQuote().details, transaction_type: kind } }, [], { transaction_type: kind, effective_date: "2026-08-08", laid_up_days: "30", ...held })
      vi.mocked(createAppQuote).mockResolvedValue(made({ option: 3, stage: "quote" }))
      shown()
      await open(relation)
      if (relation !== "alternative") key("Effective date", "2026-08-08")
      if (relation === "cancellation") key("Cancellation reason", "Sold")
      if (kind === "cancellation") key("Fee", "40")
      fireEvent.click(create())

      await vi.waitFor(() => expect(createAppQuote).toHaveBeenCalledOnce())
      expect(vi.mocked(createAppQuote).mock.calls[0][0].values.transaction_details).toEqual([made_of])
    })

    it("blocks an MTA with a removed preset but allows a cancellation and a duplicate", async () => {
      policy(HELD, {}, ["policy row 2 (CA)"])
      shown()
      await open("mta")
      key("Effective date", "2026-08-08")

      expect(create()).toBeDisabled()
      expect(create()).toHaveAttribute("title", "The policy holds a row with no place on the current sheets")
      expect(windowShown()).toHaveTextContent("policy row 2 (CA)")
      await act(() => store().create())
      expect(createAppQuote).not.toHaveBeenCalled()
      act(() => store().close())

      await open("cancellation")
      key("Effective date", "2026-08-08")
      key("Cancellation reason", "Sold")
      expect(create()).toBeEnabled()
      expect(windowShown()).toHaveTextContent("The cancellation keeps these rows")
      act(() => store().close())

      // An alternative of an MTA is made of the policy's version, which the server reads: a row the
      // MTA alone holds, added to it while it was allowed, is named and goes no further.
      policy(HELD, { option: 2, stage: "quote", details: changeQuote().details, relation: "mta" }, ["policy row 2 (CA)"], { transaction_type: "mta", effective_date: "2026-08-08", rates_basis: "Inception" })
      await open("alternative", 2)
      expect(create()).toBeEnabled()
      expect(windowShown()).toHaveTextContent("policy row 2 (CA)")
      act(() => store().close())

      policy(HELD, {}, ["policy row 2 (CA)"])
      await act(() => store().openDerived({ reference: "ABC-1", option: 1, relation: "duplicate" }, { label: "ABC-1/1" }))
      key("Quote reference", "XYZ-1")
      expect(create()).toBeEnabled()
    })

    it("makes a change of a policy holding a row the sheets show nothing of, saying nothing of it, and names it for an alternative", async () => {
      const values = { policy: [{ state: "NY" }], quote_details: [HELD], transaction_details: [{ transaction_type: "quote" }] }
      vi.mocked(openAppQuote).mockResolvedValue(answer({ reference: "ABC-1", stage: "bound", content_version: 3, version: 7 }, { values, unshown: ["items row 2 (Leeds)"] }))
      vi.mocked(createAppQuote).mockResolvedValue(made({ reference: "ABC-1", option: 2, relation: "mta" }))
      shown()
      await open("alternative")
      expect(screen.getByTestId("new-quote-dropped")).toHaveTextContent("No place on the current sheets for: items row 2 (Leeds).")
      act(() => store().close())

      await open("cancellation")
      expect(windowShown()).not.toHaveTextContent("Leeds")
      act(() => store().close())

      await open("mta")
      key("Effective date", "2026-08-08")
      expect(windowShown()).not.toHaveTextContent("Leeds")
      fireEvent.click(create())
      await vi.waitFor(() => expect(createAppQuote).toHaveBeenCalledOnce())
    })

    it("offers back a kept MTA as the window it was", async () => {
      policy()
      vi.mocked(createAppQuote).mockRejectedValue(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
      shown()
      await open("mta")
      key("Effective date", "2026-08-08")
      fireEvent.click(create())
      await vi.waitFor(() => expect(readKeptCreation(KEPT)).toMatchObject({ kind: "mta", source: { content_version: 3 } }))
      useNewQuoteStore.setState({ shown: null })

      act(() => store().offerKept())

      expect(screen.getByRole("dialog", { name: "MTA of ABC-1/1" })).toBeInTheDocument()
      expect(labels()).toEqual(["effective_date", "rates_basis"])
      expect(field("Effective date")).toHaveValue("2026-08-08")
    })
  })

  it("marks the reference left empty when Create is pressed from it being typed in, then sends what it holds, a required detail left empty", async () => {
    form = formWith({ insured: { required: true } })
    useAppStore.setState({ form })
    vi.mocked(createAppQuote).mockResolvedValue(made())
    shown()
    act(() => store().openNew())
    // Named without leaving a field, so the reference keeps the focus the window gave it.
    act(() => store().setField("quote_details", "quote_name", "Fleet"))

    act(() => field("Quote reference").focus())
    expect(create()).toBeEnabled()
    expect(field("Quote reference")).not.toHaveAttribute("aria-invalid")
    // The press keeps the focus in the field, so its blur cannot turn Create off first.
    expect(fireEvent.mouseDown(create())).toBe(false)
    fireEvent.click(create())

    expect(createAppQuote).not.toHaveBeenCalled()
    expect(field("Quote reference")).toHaveAttribute("title", "Required")
    expect(field("Quote reference")).not.toHaveFocus()

    // Typed and not yet left, the press commits it before checking.
    act(() => field("Quote reference").focus())
    fireEvent.change(field("Quote reference"), { target: { value: "ABC-1" } })
    fireEvent.mouseDown(create())
    fireEvent.click(create())

    await vi.waitFor(() => expect(createAppQuote).toHaveBeenCalledOnce())
    const [body, , reference] = vi.mocked(createAppQuote).mock.calls[0]
    expect([reference, body.values.quote_details]).toEqual(["ABC-1", [{ quote_name: "Fleet" }]])
  })

  it("makes the quote with its reference and details over a new quote's defaults, and takes it to its own address", async () => {
    form = formWith({ quote_name: { default_value: "Fleet" } })
    form.schema.tables.find((table) => table.name === "policy")!.inputs[0].default_value = "NY"
    useAppStore.setState({ form })
    vi.mocked(createAppQuote).mockResolvedValue(made())
    shown()
    act(() => store().openNew())

    // A column of quote_details with a default starts the window holding it.
    expect(field("Quote name")).toHaveValue("Fleet")
    key("Quote reference", "  ABC-1 ")
    key("Quote name", "Fleet")
    key("Insured", "Acme")
    key("Inception date", "2026-11-01")
    fireEvent.click(create())

    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/ABC-1/1/edit"))
    const [body, source, reference] = vi.mocked(createAppQuote).mock.calls[0]
    expect([source, reference, body.form_revision, body.release]).toEqual([null, "ABC-1", "rev-9", "rel-1"])
    // Made unpriced: a creation sends no prices.
    expect(body).not.toHaveProperty("shown")
    // The default of a column in another one-row input table is held as a new quote holds it.
    expect(body.values).toEqual({
      policy: [{ state: "NY" }],
      quote_details: [{ quote_name: "Fleet", insured: "Acme", inception_date: "2026-11-01" }],
    })
    expect(screen.queryByTestId("new-quote-window")).toBeNull()
    expect(readKeptCreation(KEPT)).toBeNull()
  })

  it("takes the reference as keyed, its case kept, and opens the quote at it, encoded", async () => {
    vi.mocked(createAppQuote).mockResolvedValue(made({ reference: "abc 1" }))
    shown()
    act(() => store().openNew())

    key("Quote reference", "abc 1")
    key("Quote name", "Fleet")
    fireEvent.click(create())

    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/abc%201/1/edit"))
    expect(vi.mocked(createAppQuote).mock.calls[0][2]).toBe("abc 1")
  })

  it("makes nothing on Cancel or Escape", () => {
    shown()
    act(() => store().openNew())
    key("Quote reference", "ABC-1")
    key("Quote name", "Fleet")
    fireEvent.click(within(windowShown()).getByRole("button", { name: "Cancel" }))
    expect(screen.queryByTestId("new-quote-window")).toBeNull()

    act(() => store().openNew())
    fireEvent.keyDown(document, { key: "Escape" })
    expect(screen.queryByTestId("new-quote-window")).toBeNull()
    expect(createAppQuote).not.toHaveBeenCalled()
  })

  it("takes no typing and does not close while its creation is unanswered", async () => {
    let answering: (value: WorkbenchAppQuoteResponse) => void = () => {}
    vi.mocked(createAppQuote).mockReturnValue(new Promise((resolve) => (answering = resolve)))
    shown()
    act(() => store().openNew())
    key("Quote reference", "ABC-1")
    key("Quote name", "Fleet")
    fireEvent.click(create())

    await vi.waitFor(() => expect(create()).toHaveTextContent("Creating…"))
    expect(create()).toBeDisabled()
    expect(field("Quote reference")).toBeDisabled()
    fireEvent.keyDown(document, { key: "Escape" })
    expect(windowShown()).toBeInTheDocument()
    await act(async () => answering(made()))
    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/ABC-1/1/edit"))
  })

  it("leaves a page that moved on before its creation was answered where it is, the quote made", async () => {
    let answering: (value: WorkbenchAppQuoteResponse) => void = () => {}
    vi.mocked(createAppQuote).mockReturnValue(new Promise((resolve) => (answering = resolve)))
    shown()
    act(() => store().openNew())
    key("Quote reference", "ABC-1")
    key("Quote name", "Fleet")
    fireEvent.click(create())
    await vi.waitFor(() => expect(create()).toHaveTextContent("Creating…"))

    await act(async () => {
      await navigate("/?status=bound", { force: true })
    })
    await act(async () => answering(made()))

    await vi.waitFor(() => expect(screen.queryByTestId("new-quote-window")).toBeNull())
    expect(`${window.location.pathname}${window.location.search}`).toBe("/?status=bound")
    expect(readKeptCreation(KEPT)).toBeNull()
  })

  it("refuses a reference in use, naming the quote holding it, with Open it, and takes typing again", async () => {
    vi.mocked(createAppQuote).mockRejectedValue(
      new ApiError("HTTP 409", 409, "taken", {}, {
        message: "ABC-1/1 already holds the reference ABC-1: open it, or create an alternative of it.",
        error_code: "reference_taken",
        reference: "ABC-1",
        option: 1,
        label: "ABC-1/1",
      }),
    )
    shown()
    act(() => store().openNew())
    key("Quote reference", "ABC-1")
    key("Quote name", "Fleet")
    fireEvent.click(create())

    expect(await screen.findByTestId("new-quote-refused")).toHaveTextContent("ABC-1/1 already holds the reference ABC-1")
    // Refused, nothing was made: the creation is let go, and the window takes typing again.
    expect(readKeptCreation(KEPT)).toBeNull()
    expect(field("Quote reference")).toBeEnabled()
    fireEvent.click(within(windowShown()).getByRole("button", { name: "Open it" }))

    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/ABC-1/1"))
    expect(screen.queryByTestId("new-quote-window")).toBeNull()
  })

  it("refuses a creation the store's tables do not fit, naming each, and lets it go", async () => {
    vi.mocked(createAppQuote).mockRejectedValue(storeRefusal(MISFIT))
    shown()
    act(() => store().openNew())
    key("Quote reference", "ABC-1")
    key("Quote name", "Fleet")
    fireEvent.click(create())

    const said = await screen.findByTestId("new-quote-refused")
    expect(said).toHaveTextContent("The dev database doesn't match the form:")
    expect(said).toHaveTextContent("Missing fields: policy.state")
    // Refused before anything was written: nothing may have been made, so nothing is kept.
    expect(screen.queryByTestId("new-quote-unknown")).toBeNull()
    expect(readKeptCreation(KEPT)).toBeNull()
    expect(field("Quote reference")).toBeEnabled()
  })

  it("says a page drawn for an earlier release must be reloaded", async () => {
    vi.mocked(createAppQuote).mockRejectedValue(new ApiError("HTTP 409", 409, "This page was drawn for another release of the app: reload it to save on this one."))
    shown()
    act(() => store().openNew())
    key("Quote reference", "ABC-1")
    key("Quote name", "Fleet")
    fireEvent.click(create())

    expect(await within(windowShown()).findByRole("button", { name: "Reload" })).toBeInTheDocument()
    expect(useAppStore.getState().releaseChanged).toBe(true)
  })

  it("keeps a creation whose answer is lost and sends it again exactly as it was, after a reload too", async () => {
    vi.mocked(createAppQuote)
      .mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
      .mockRejectedValueOnce(new ApiError("HTTP 504", 504, "Gateway timeout"))
      .mockResolvedValue(made())
    shown()
    act(() => store().openNew())
    key("Quote reference", "ABC-1")
    key("Quote name", "Fleet")
    key("Insured", "Acme")
    fireEvent.click(create())

    expect(await screen.findByTestId("new-quote-unknown")).toHaveTextContent("No answer came, so ABC-1 may have been made.")
    // What is typed after it was sent is not what it sends.
    act(() => store().setField("quote_details", "insured", "Other"))
    expect(field("Insured")).toBeDisabled()
    fireEvent.click(screen.getByTestId("new-quote-try-again"))
    await vi.waitFor(() => expect(createAppQuote).toHaveBeenCalledTimes(2))
    expect(await screen.findByTestId("new-quote-unknown")).toBeInTheDocument()
    // Closed, it is kept; the page reloaded, it is offered back before anything else is made.
    fireEvent.click(within(windowShown()).getByRole("button", { name: "Close" }))
    expect(readKeptCreation(KEPT)?.reference).toBe("ABC-1")
    cleanup()
    useNewQuoteStore.setState({ shown: null })
    shown()
    act(() => store().openNew())
    expect(screen.getByRole("dialog", { name: "New quote" })).toBeInTheDocument()
    expect(within(windowShown()).getByRole("button", { name: "Discard" })).toBeInTheDocument()
    fireEvent.click(screen.getByTestId("new-quote-try-again"))

    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/ABC-1/1/edit"))
    const bodies = vi.mocked(createAppQuote).mock.calls
    expect(bodies[1]).toEqual(bodies[0])
    expect(bodies[2]).toEqual(bodies[0])
    expect(bodies[0][0].values.quote_details).toEqual([{ quote_name: "Fleet", insured: "Acme" }])
    expect(readKeptCreation(KEPT)).toBeNull()
  })

  it("keeps a creation sent again that the store refuses, as its first send may have made it", async () => {
    vi.mocked(createAppQuote)
      .mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
      .mockRejectedValueOnce(storeRefusal(MISFIT))
    shown()
    act(() => store().openNew())
    key("Quote reference", "ABC-1")
    key("Quote name", "Fleet")
    fireEvent.click(create())
    expect(await screen.findByTestId("new-quote-unknown")).toBeInTheDocument()

    fireEvent.click(screen.getByTestId("new-quote-try-again"))

    await vi.waitFor(() => expect(createAppQuote).toHaveBeenCalledTimes(2))
    // The refusal says nothing of the send before it: ABC-1 may have been made, so it stays.
    expect(await screen.findByTestId("new-quote-unknown")).toHaveTextContent("The dev database doesn't match the form")
    expect(screen.queryByTestId("new-quote-refused")).toBeNull()
    expect(readKeptCreation(KEPT)?.reference).toBe("ABC-1")
  })

  it("lets a kept creation go on Discard, and the next New quote starts afresh", async () => {
    vi.mocked(createAppQuote).mockRejectedValue(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch")))
    shown()
    act(() => store().openNew())
    key("Quote reference", "ABC-1")
    key("Quote name", "Fleet")
    fireEvent.click(create())
    await screen.findByTestId("new-quote-unknown")
    fireEvent.click(within(windowShown()).getByRole("button", { name: "Close" }))

    act(() => store().openNew())
    fireEvent.click(within(windowShown()).getByRole("button", { name: "Discard" }))
    expect(readKeptCreation(KEPT)).toBeNull()
    act(() => store().openNew())

    expect(field("Quote reference")).toHaveValue("")
    expect(within(windowShown()).getByRole("button", { name: "Create" })).toBeInTheDocument()
  })

  const renewal = { reference: "Q-000001", option: 1, relation: "renewal" as const }
  const pick = (which: string) => fireEvent.click(within(windowShown()).getByRole("radio", { name: which }))

  it("fills a renewal from the quote as it is kept, its reference blank and nothing asking whether it is one, and makes it from that quote", async () => {
    const values = { policy: [{ state: "CA" }], quote_details: [{ quote_reference: "Q-000001", quote_option: "1", stage: "final", quote_name: "Fleet", insured: "Acme" }] }
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "final" }, { values, dropped: ["equipment row 2 (Crane)"] }))
    vi.mocked(createAppQuote).mockResolvedValue(made({ reference: "DEF-2", relation: "renewal" }))
    shown()

    await act(() => store().openDerived(renewal, { label: "Q-000001/1" }))

    expect(screen.getByRole("dialog", { name: "Renew Q-000001/1" })).toBeInTheDocument()
    expect(openAppQuote).toHaveBeenCalledWith("Q-000001", 1)
    expect(field("Insured")).toHaveValue("Acme")
    expect(field("Quote name")).toHaveValue("Fleet")
    expect(within(windowShown()).queryByRole("checkbox")).toBeNull()
    expect(field("Quote reference")).toHaveValue("")
    expect(field("Quote reference")).toBeDisabled()
    pick("New reference")
    expect(within(windowShown()).queryByRole("checkbox")).toBeNull()
    expect(screen.getByTestId("new-quote-dropped")).toHaveTextContent("No place on the current sheets for: equipment row 2 (Crane).")
    key("Quote reference", "DEF-2")
    fireEvent.click(create())

    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/DEF-2/1/edit"))
    const [body, source, reference] = vi.mocked(createAppQuote).mock.calls[0]
    expect([source, reference]).toEqual([{ ...renewal, continues: false }, "DEF-2"])
    // Without the details the app set for its source, which are not the new quote's; its name kept.
    expect(body.values).toEqual({ policy: [{ state: "CA" }], quote_details: [{ quote_name: "Fleet", insured: "Acme" }] })
  })

  it("asks which reference a renewal goes under before it is made, and makes one that continues under its source's", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "bound" }))
    vi.mocked(createAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch"))).mockResolvedValue(made({ reference: "Q-000001", option: 2, relation: "renewal", term: 2 }))
    shown()
    await act(() => store().openDerived(renewal, { label: "Q-000001/1" }))
    key("Quote name", "Fleet 2027")

    const continued = within(windowShown()).getByRole("radio", { name: "Continue Q-000001" })
    const other = within(windowShown()).getByRole("radio", { name: "New reference" })
    expect([continued, other].map((radio) => (radio as HTMLInputElement).checked)).toEqual([false, false])
    expect(create()).toBeDisabled()
    expect(create()).toHaveAttribute("title", "Pick Continue or New reference")
    await act(async () => store().create())
    expect(createAppQuote).not.toHaveBeenCalled()

    // Under a new one its reference is keyed; continued, it is its source's and takes no typing.
    pick("New reference")
    expect(create()).toHaveAttribute("title", "Quote reference: Required")
    key("Quote reference", "DEF-2")
    expect(create()).toBeEnabled()
    pick("Continue Q-000001")
    expect(field("Quote reference")).toHaveValue("Q-000001")
    expect(field("Quote reference")).toBeDisabled()
    pick("New reference")
    expect(field("Quote reference")).toHaveValue("")
    pick("Continue Q-000001")
    fireEvent.click(create())

    // Its answer lost, it is offered again as it was picked, and sent again exactly so.
    await screen.findByTestId("new-quote-unknown")
    fireEvent.click(within(windowShown()).getByRole("button", { name: "Close" }))
    act(() => store().openNew())
    expect(within(windowShown()).getByRole("radio", { name: "Continue Q-000001" })).toBeChecked()
    fireEvent.click(screen.getByTestId("new-quote-try-again"))
    await vi.waitFor(() => expect(window.location.pathname).toBe("/quotes/Q-000001/2/edit"))
    const sent = vi.mocked(createAppQuote).mock.calls
    expect(sent[0].slice(1, 3)).toEqual([{ ...renewal, continues: true }, null])
    expect(sent[1]).toEqual(sent[0])
  })

  it.each([
    ["whose next term is bound", { stage: "bound", next_bound: 4 }, "Q-000001/4 is bound for the next term"],
    ["another quote has taken", { stage: "final", archived: true, taken_by: 2 }, "Q-000001 is now used by Q-000001/2"],
  ] as const)("continues no reference %s, saying which", async (_which, quote, why) => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ ...quote, blocked_actions: { continue: why } }))
    shown()
    await act(() => store().openDerived(renewal, { label: "Q-000001/1" }))

    const continued = within(windowShown()).getByRole("radio", { name: "Continue Q-000001" })
    expect(continued).toBeDisabled()
    expect(continued.closest("label")).toHaveAttribute("title", why)
    act(() => store().setContinues(true))
    expect(store().shown?.continues).toBeNull()
    pick("New reference")
    expect(field("Quote reference")).toBeEnabled()
  })

  it("asks whether an alternative is a renewal unless it is one of a quote made with Renew, one refused after its answer was lost too", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "final", renewed_from_reference: "OLD-7", renewed_from_option: 1 }, { values: { quote_details: [{ quote_name: "Fleet", is_renewal: true }] } }))
    vi.mocked(createAppQuote).mockRejectedValueOnce(new ServerUnreachableError("/api/app/quotes", new TypeError("Failed to fetch"))).mockRejectedValue(new ApiError("HTTP 409", 409, "Q-000001/3 is bound."))
    const box = () => within(windowShown()).queryByRole("checkbox")
    shown()
    await act(() => store().openDerived({ ...renewal, relation: "alternative" }))
    expect(box()).toBeNull()
    fireEvent.click(create())
    await screen.findByTestId("new-quote-unknown")
    fireEvent.click(within(windowShown()).getByRole("button", { name: "Close" }))
    act(() => store().openNew())
    fireEvent.click(screen.getByTestId("new-quote-try-again"))
    await screen.findByTestId("new-quote-refused")
    expect(box()).toBeNull()
    act(() => store().close())

    // A duplicate is a quote of its own, made without Renew.
    await act(() => store().openDerived({ ...renewal, relation: "duplicate" }))
    expect(box()).toBeChecked()
    act(() => store().close())
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "final" }))
    await act(() => store().openDerived({ ...renewal, relation: "alternative" }))
    expect(box()).not.toBeChecked()
  })

  it("asks no other quote which reference it goes under", async () => {
    vi.mocked(openAppQuote).mockResolvedValue(answer({ stage: "final" }))
    shown()
    for (const relation of ["duplicate", "alternative"] as const) {
      await act(() => store().openDerived({ ...renewal, relation }))
      expect(within(windowShown()).queryByRole("radio")).toBeNull()
      act(() => store().close())
    }
  })

  it("says why the quote to fill it from could not be read, and makes nothing", async () => {
    vi.mocked(openAppQuote).mockRejectedValue(new ApiError("HTTP 404", 404, "The app keeps no quote Q-000009/1."))
    shown()

    await act(() => store().openDerived({ reference: "Q-000009", option: 1, relation: "duplicate" }))

    expect(within(windowShown()).getByRole("alert")).toHaveTextContent("The quote could not be read: The app keeps no quote Q-000009/1.")
    expect(create()).toBeDisabled()
  })

  it("closes a window that has sent nothing as the page moves, Back included", async () => {
    shown()
    act(() => store().openNew())

    await act(async () => {
      await navigate("/?status=bound", { force: true })
    })

    expect(screen.queryByTestId("new-quote-window")).toBeNull()
  })

  it("opens one window at a time, filled by no quote read after it closed", async () => {
    let reading: (value: WorkbenchAppQuoteResponse) => void = () => {}
    vi.mocked(openAppQuote).mockReturnValue(new Promise((resolve) => (reading = resolve)))
    const origin = { reference: "Q-000001", option: 1, relation: "duplicate" as const }
    shown()
    act(() => store().openNew())

    // Over a window already open, neither another window nor Save as new opens.
    await act(async () => store().openDerived(origin))
    act(() => store().openSaveAsNew())
    expect(store().shown?.title).toBe("New quote")
    expect(openAppQuote).not.toHaveBeenCalled()

    act(() => store().close())
    const filling = store().openDerived(origin)
    act(() => store().close())
    await act(async () => {
      reading(answer({}, { values: { policy: [{ state: "CA" }] } }))
      await filling
    })
    expect(store().shown).toBeNull()
    // A failure answered after it closed says nothing either.
    vi.mocked(openAppQuote).mockRejectedValueOnce(new ApiError("HTTP 404", 404, "gone"))
    const failing = store().openDerived(origin)
    act(() => store().close())
    await act(async () => failing)
    expect(store().shown).toBeNull()
  })

  it("opens Save as new over a quote open alone, and nothing while the release's form is unread", () => {
    act(() => store().openSaveAsNew())
    expect(store().shown).toBeNull()

    useAppStore.setState({ form: null })
    act(() => store().openNew())
    expect(store().shown).toBeNull()
  })

  it("takes no typing, no second Create and no Try again while its creation is being sent", async () => {
    vi.mocked(createAppQuote).mockReturnValue(new Promise(() => {}))
    shown()
    act(() => store().openNew())
    act(() => store().setReference("ABC-1"))
    act(() => store().setField("quote_details", "quote_name", "Fleet"))
    await act(async () => store().tryAgain())
    expect(createAppQuote).not.toHaveBeenCalled()

    void store().create()
    await vi.waitFor(() => expect(store().shown?.status).toBe("sending"))
    act(() => store().setReference("XYZ-9"))
    await act(async () => store().create())

    expect(store().shown?.reference).toBe("ABC-1")
    expect(createAppQuote).toHaveBeenCalledOnce()
  })

  it("names no quote for a reference taken when the refusal does not say which holds it", async () => {
    vi.mocked(createAppQuote).mockRejectedValue(
      new ApiError("HTTP 409", 409, "taken", {}, { message: "ABC-1 is taken.", error_code: "reference_taken" }),
    )
    shown()
    act(() => store().openNew())
    key("Quote reference", "ABC-1")
    key("Quote name", "Fleet")

    fireEvent.click(create())

    await vi.waitFor(() => expect(store().shown?.status).toBe("editing"))
    expect(store().shown).toMatchObject({ error: "ABC-1 is taken.", taken: null })
  })

  it("asks for nothing on a form without quote_details, and the reference alone as its table holds it", () => {
    expect(windowFields(sheetForm(), "quote")).toEqual([])

    const details = detailsTable()
    details.inputs = details.inputs.filter((column) => column.name !== "quote_reference")
    const bare = { ...sheetForm(), schema: { tables: [details] } }
    const fields = windowFields(bare, "quote")
    // quote_option, now first, is Haute's own and no reference.
    expect(fields.map((field) => field.found?.column.name)).toEqual(["quote_name", "insured", "broker", "inception_date", "expiry_date", "is_renewal"])
    expect(windowProblems(bare, [{ key: "gone", found: null }, ...fields], { kind: "quote", reference: "", details: { quote_name: "Fleet" }, transaction: {} })).toEqual({})
  })

  it("holds a change's date to the last day its policy covers", () => {
    const sheets = sheetForm()
    const released = { ...sheets, schema: { tables: [detailsTable(), transactionTable(), ...sheets.schema.tables] } }
    const policy = { inception_date: "2026-01-01", expiry_date: "2026-12-31" }
    const problem = (cover_ends: FormSpec["cover_ends"], effective_date: string) =>
      windowProblems({ ...released, cover_ends }, windowFields(released, "mta"), { kind: "mta", reference: "", details: policy, transaction: { effective_date, rates_basis: "Inception" } })

    expect(problem("end_of_day", "2026-12-31")).toEqual({})
    expect(problem("start_of_day", "2026-12-31")).toEqual({ "transaction_details:0:effective_date": `${dayText("2026-01-01")} to ${dayText("2026-12-30")}` })
    expect(problem("start_of_day", "2026-12-30")).toEqual({})
  })

  it("asks for the reference under the name the release's form gives it, and makes the quote's values under it", async () => {
    const sheets = sheetForm()
    form = { ...sheets, schema: { tables: [detailsTable({}, "policy_number"), ...sheets.schema.tables] } }
    useAppStore.setState({ form })
    vi.mocked(createAppQuote).mockResolvedValue(made())
    shown()
    act(() => store().openNew())

    const labels = within(windowShown()).getAllByTestId(/^label-quote_details:/).map((label) => label.dataset.testid?.slice("label-quote_details:".length))
    expect(labels).toEqual(["policy_number", "quote_name", "insured", "broker", "inception_date", "expiry_date", "is_renewal"])
    expect(within(windowShown()).getByTestId("label-quote_details:policy_number")).toHaveTextContent("Policy number *")
    expect(field("Policy number")).toHaveFocus()
    // Its refusals say it as the form names it.
    key("Policy number", "ABC/1")
    key("Quote name", "Fleet")
    expect(create()).toBeDisabled()
    expect(field("Policy number")).toHaveAttribute("title", "No / in the policy number")
    key("Policy number", "ABC-1")
    expect(field("Policy number")).toHaveValue("ABC-1")

    fireEvent.click(create())

    // The reference is sent beside the values, which hold none of the details the app sets.
    await vi.waitFor(() => expect(createAppQuote).toHaveBeenCalledTimes(1))
    const [sent, , reference] = vi.mocked(createAppQuote).mock.calls[0]
    expect(reference).toBe("ABC-1")
    expect(sent.values.quote_details).toEqual([{ quote_name: "Fleet" }])
  })

  it("opens nothing for one who may only read quotes", () => {
    useAppStore.setState({ release: { ...release, can_edit: false } })
    shown()

    act(() => store().openNew())

    expect(screen.queryByTestId("new-quote-window")).toBeNull()
  })
})
