/**
 * The charge panel (specs/workbench): what an MTA charges and a cancellation refunds, above the
 * sheets of the underwriter app and of Preview alike. Its boxes are the quote's own cells, which
 * no sheet need hold; a cancellation's are typed as refunds and kept as charges.
 */
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import type { EntryCharge, FormSpec } from "../../api/types"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore, { previewBasis, type SamplePrice } from "../../stores/useWorkbenchPricingStore"
import useWorkbenchViewStore from "../../stores/useWorkbenchViewStore"
import { basisOf } from "../../utils/sheetVisibility"
import { dayText } from "../../utils/isoDate"
import type { SampleRow } from "../../utils/workbenchForm"
import ChargePanel from "../ChargePanel"
import { detailsTable, sheetForm, transactionTable } from "./fixtures"

const sheets = sheetForm()
const form: FormSpec = { ...sheets, schema: { tables: [detailsTable(), transactionTable(), ...sheets.schema.tables] } }
const DATES = { inception_date: "2026-01-01", expiry_date: "2026-12-31" }
const MTA: SampleRow = { transaction_type: "mta", effective_date: "2026-07-01", rates_basis: "Inception" }
const CANCELLATION: SampleRow = { transaction_type: "cancellation", effective_date: "2026-07-01", cancellation_reason: "Sold" }

const line = (given: Partial<EntryCharge["premium"]> = {}): EntryCharge["premium"] => ({ before: null, after: null, worked_out: null, why: null, charged: null, ...given })
const charge = (kind: "mta" | "cancellation", given: Partial<EntryCharge>): EntryCharge => ({
  kind, rates_basis: kind === "mta" ? "Inception" : null, rating_date: "2026-01-01", days: 365, days_left: 184, premium: line(), premium_override: null, fee: line(), total: null, reason: null, term: [], by_date: [], other: null, changed: [], notices: [], ...given,
})
const MTA_CHARGE = charge("mta", {
  term: [{ option: 1, from: "2026-01-01", full_term_before: null, full_term_after: null, premium_charged: 1000, fee_charged: 40 }],
  premium: line({ before: 1000, after: 1200, worked_out: 100.82, charged: 100.82 }),
  by_date: [
    { option: 1, from: "2026-01-01", before: null, after: 1000, charged: 0, total: 1000 },
    { option: null, from: "2026-07-01", before: 1000, after: 1200, charged: 100.82, total: 100.82 },
  ],
  fee: line({ after: 25, worked_out: 25, charged: 25 }),
  total: 125.82,
  other: { rates_basis: "Effective date", total: 180.5, why: null },
  changed: [
    { table: "policy", row: null, change: "changed", column: "state", before: "NY", after: "CA" },
    { table: "equipment", row: "2", change: "added", column: null, before: null, after: null },
  ],
  notices: ["This refunds more premium than was charged."],
})
/** Charging a fee of 50, and giving back the 40 charged at the start. */
const CANCELLATION_CHARGE = charge("cancellation", {
  premium: line({ before: 1000, worked_out: -504.11, charged: -504.11 }),
  fee: line({ before: 40, after: 50, worked_out: -40, charged: 10 }),
  total: -494.11,
})

const initial = { form: useWorkbenchFormStore.getState(), preview: useWorkbenchPreviewStore.getState(), pricing: useWorkbenchPricingStore.getState(), view: useWorkbenchViewStore.getState() }
const quote = () => useWorkbenchPreviewStore.getState().quote
const transaction = () => quote().transaction_details?.[0] ?? {}
/** The underwriter app with `entry` open and `typed` of what it charges, priced as it stands unless `charged` is null. */
function opened(entry: SampleRow, charged: EntryCharge | null, typed: SampleRow = {}, readOnly = false) {
  const values = { quote_details: [DATES], transaction_details: [{ ...entry, ...typed }] }
  const price = charged === null ? null : ({ basis: basisOf(form, values), sample: {}, tables: {}, row_numbers: {}, charge: charged } as unknown as SamplePrice)
  useWorkbenchViewStore.setState({ mode: "preview", underwriterApp: true })
  useWorkbenchPreviewStore.getState().open(values, price, readOnly)
  return render(<ChargePanel />)
}
const cells = (line: string) => within(screen.getByTestId(`charge-${line}`)).getAllByRole("cell").slice(0, -1).map((cell) => cell.textContent)
const shownLines = () => screen.getAllByTestId(/^charge-(?!panel|total)/).map((row) => String(row.getAttribute("data-testid")).slice("charge-".length))
function key(name: string, value: string) {
  const field = screen.getByLabelText(name)
  fireEvent.change(field, { target: { value } })
  fireEvent.blur(field)
}

/** The mark beside the box labelled `name`: what it says is wrong, null for none. */
const mark = (name: string): string | null => screen.getByLabelText(name).getAttribute("title")

beforeEach(() => {
  useWorkbenchFormStore.setState({ form, status: "ready", undoStack: [], redoStack: [] })
})
afterEach(() => {
  cleanup()
  useWorkbenchFormStore.setState(initial.form, true)
  useWorkbenchPreviewStore.setState(initial.preview, true)
  useWorkbenchPricingStore.setState(initial.pricing, true)
  useWorkbenchViewStore.setState(initial.view, true)
})

describe("ChargePanel", () => {
  it("shows none on a new quote, nor while building", () => {
    const { container } = opened({ transaction_type: "quote" }, null)
    expect(container).toBeEmptyDOMElement()
    act(() => useWorkbenchPreviewStore.getState().open({ quote_details: [MTA] }, null, false))
    expect(screen.getByTestId("charge-panel")).toBeInTheDocument()
    act(() => useWorkbenchViewStore.setState({ mode: "build" }))
    expect(container).toBeEmptyDOMElement()
  })

  describe("on an MTA", () => {
    it("shows the term in the order of its dates, what it is to be charged less what it was so far, the fee, the total, and each day's rates with its total", () => {
      opened(MTA, MTA_CHARGE)

      expect(shownLines()).toEqual(["entry-quote", "entry-own", "to-be-charged", "so-far", "premium", "fee"])
      expect(screen.getAllByRole("columnheader").map((head) => head.textContent)).toEqual(["In date order", "Full term before", "Full term after", "Charge", "Override"])
      expect(screen.getAllByRole("rowheader").map((head) => head.textContent)).toEqual([
        `Quote, from ${dayText("2026-01-01")}`,
        `This MTA, from ${dayText("2026-07-01")}`,
        "Total to be charged",
        "Charged so far",
        "This MTA charges",
        "Fee40.00 charged so far",
        "Total",
      ])
      expect(shownLines().map(cells)).toEqual([
        ["", "1,000.00", "1,000.00"],
        ["1,000.00", "1,200.00", "100.82"],
        ["", "", "1,100.82"],
        ["", "", "1,000.00"],
        ["", "", "100.82"],
        ["", "", "25.00"],
      ])
      expect(screen.getByTestId("charge-total")).toHaveTextContent("125.82")
      expect(screen.getByRole("radio", { name: /^Inception/ })).toBeChecked()
      expect(screen.getByTestId("rates-total-Inception")).toHaveTextContent("125.82")
      expect(screen.getByTestId("rates-total-Effective date")).toHaveTextContent("180.50")
      expect(screen.getByText("This refunds more premium than was charged.")).toBeInTheDocument()
      const changed = screen.getByTestId("what-changed")
      expect(changed).not.toHaveAttribute("open")
      expect(within(changed).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["policy · State: NY → CA", "equipment row 2 added"])
    })

    it("keeps what is typed in the quote's own cells, whether or not a sheet holds them, and asks why once the premium is typed over", () => {
      opened(MTA, MTA_CHARGE)
      expect(screen.queryByLabelText(/Override reason/)).toBeNull()

      key("Fee", "30")
      key("Premium override", "90")
      key("Override reason", "Agreed with the broker")
      fireEvent.click(screen.getByRole("radio", { name: /^Effective date/ }))

      expect(transaction()).toMatchObject({ fee: "30", premium_override: "90", override_reason: "Agreed with the broker", rates_basis: "Effective date" })
      // What was worked out is for the values before.
      expect(screen.getByTestId("charged-premium")).toHaveStyle({ opacity: "0.5" })
    })

    it("gives fees back by a fee below 0", () => {
      opened(MTA, MTA_CHARGE)
      key("Fee", "-40")
      expect(transaction()).toMatchObject({ fee: "-40" })
    })

    it("shows one dated before another where its date puts it, which alone stands out, and is typed over on the line of what it charges", () => {
      const quoted = { option: 1, from: "2027-01-01", before: null, after: 10000, charged: 0, total: 10000 }
      const crane = { option: 2, from: "2027-09-01", before: 11000, after: 16500, charged: 167.13, total: 1838.36 }
      const own = { option: null, from: "2027-06-01", before: 10000, after: 11000, charged: 586.3, total: 586.3 }
      opened(MTA, { ...MTA_CHARGE, by_date: [quoted, own, crane] })

      expect(shownLines().slice(0, 3)).toEqual(["entry-quote", "entry-own", "entry-2"])
      expect(screen.getByRole("rowheader", { name: `Option 2, from ${dayText("2027-09-01")}` })).toBeInTheDocument()
      expect(["entry-quote", "entry-own", "entry-2"].map(cells)).toEqual([
        ["", "10,000.00", "10,000.00"],
        ["10,000.00", "11,000.00", "586.30"],
        ["11,000.00", "16,500.00", "1,838.36"],
      ])
      const lines = shownLines().map((name) => screen.getByTestId(`charge-${name}`))
      expect(lines.filter((row) => row.style.background !== "")).toEqual([screen.getByTestId("charge-entry-own")])
      expect(lines.filter((row) => within(row).queryByRole("textbox") !== null)).toEqual([screen.getByTestId("charge-premium"), screen.getByTestId("charge-fee")])
      expect(within(screen.getByTestId("charge-premium")).getByLabelText("Premium override")).toBeInTheDocument()
    })

    it("names itself alone while it has no date it can take effect on, and shows none of the term before anything is worked out", () => {
      const own = { option: null, from: null, before: null, after: 1200, charged: null, total: null }
      const view = opened(MTA, { ...MTA_CHARGE, by_date: [MTA_CHARGE.by_date[0], own] })
      expect(screen.getByRole("rowheader", { name: "This MTA" })).toBeInTheDocument()
      expect(cells("entry-own")).toEqual(["—", "1,200.00", "—"])
      view.unmount()

      opened(MTA, null)
      expect(shownLines()).toEqual(["to-be-charged", "so-far", "premium", "fee"])
      expect(screen.getByLabelText("Premium override")).toBeEnabled()
    })

    it("says why the premium or the other rates could not be worked out, until it is typed over", () => {
      const unknown = line({ after: 1200, why: "ABC-1/1 has no premium kept" })
      const other = { rates_basis: "Effective date" as const, total: null, why: "The pipeline gave no premium" }
      const view = opened(MTA, { ...MTA_CHARGE, premium: unknown, total: null, other })
      expect(screen.getByTestId("charge-premium")).toHaveTextContent("Could not be worked out: ABC-1/1 has no premium kept")
      expect(screen.getByText("The pipeline gave no premium")).toBeInTheDocument()
      expect(screen.getByTestId("charge-total")).toHaveTextContent("—")
      view.unmount()

      opened(MTA, { ...MTA_CHARGE, premium: { ...unknown, charged: 60 }, premium_override: 60, total: 85 }, { premium_override: "60", override_reason: "Agreed" })
      expect(screen.getByTestId("charge-premium")).not.toHaveTextContent("Could not be worked out")
    })
  })

  describe("on a cancellation", () => {
    it("shows what was charged and what goes back, its own fee on a line apart from the fees it refunds", () => {
      opened(CANCELLATION, CANCELLATION_CHARGE)

      expect(shownLines()).toEqual(["premium", "fee", "fee-refunded"])
      expect(cells("premium")).toEqual(["1,000.00", "504.11"])
      expect([cells("fee"), cells("fee-refunded")]).toEqual([["", "-50.00"], ["40.00", "40.00"]])
      expect(screen.getAllByRole("columnheader").map((head) => head.textContent)).toEqual(["", "Charged so far", "Refund", "Override"])
      expect(screen.getByRole("rowheader", { name: "Return premium" })).toBeInTheDocument()
      expect(screen.getByRole("rowheader", { name: "Fee refunded" })).toBeInTheDocument()
      expect(screen.getByRole("rowheader", { name: "Total refunded" })).toBeInTheDocument()
      expect(screen.getByTestId("charge-total")).toHaveTextContent("494.11")
      expect(screen.queryByRole("radiogroup")).toBeNull()
    })

    it("says a total to pay, as the charge it is", () => {
      opened(CANCELLATION, { ...CANCELLATION_CHARGE, total: 12.5 })
      expect(screen.getByRole("rowheader", { name: "Total to pay" })).toBeInTheDocument()
      expect(screen.getByTestId("charge-total")).toHaveTextContent("12.50")
    })

    it("asks for a refund typed over, keeping it as a charge below 0, and for its own fee as a charge", () => {
      opened(CANCELLATION, CANCELLATION_CHARGE)
      key("Premium override", "480")
      key("Fee", "35")

      expect(transaction()).toMatchObject({ premium_override: "-480", fee: "35" })
      expect(screen.getByLabelText("Premium override")).toHaveValue("480.00")
    })

    it("says why the fees refunded could not be worked out on their own line, its own fee being known", () => {
      opened(CANCELLATION, { ...CANCELLATION_CHARGE, fee: line({ after: 50, why: "ABC-1/1 holds no amounts" }), total: null })

      expect([cells("fee"), cells("fee-refunded")]).toEqual([["", "-50.00"], ["—", "—"]])
      expect(screen.getByTestId("charge-fee-refunded")).toHaveTextContent("Could not be worked out: ABC-1/1 holds no amounts")
      expect(screen.getByTestId("charge-fee")).not.toHaveTextContent("Could not be worked out")
    })

    it("takes effect on the inception while it is cancelled from it, its fees refunded and its own emptied, once", () => {
      opened(CANCELLATION, CANCELLATION_CHARGE, { fee: "35" })
      fireEvent.click(screen.getByRole("checkbox", { name: "Cancelled from inception" }))

      expect(transaction()).toEqual({ ...CANCELLATION, cancelled_from_inception: true, effective_date: "2026-01-01", fee: "", refund_fees: true })
      expect(screen.getByLabelText("Effective date")).toBeDisabled()
      // Each is changeable after.
      fireEvent.click(screen.getByRole("checkbox", { name: "Refund fees" }))
      key("Fee", "10")
      expect(transaction()).toMatchObject({ fee: "10", refund_fees: false })

      fireEvent.click(screen.getByRole("checkbox", { name: "Cancelled from inception" }))
      expect(transaction()).toEqual({ ...CANCELLATION, cancelled_from_inception: false, effective_date: "", fee: "", refund_fees: false })
      expect(screen.getByLabelText("Effective date")).toBeEnabled()
    })
  })

  it.each([
    ["an MTA's, which is rounded to its places", MTA, MTA_CHARGE, null],
    ["a cancellation's, which is kept as it is typed", CANCELLATION, CANCELLATION_CHARGE, "At least 25"],
  ])("marks a fee outside its range as Validation does, by what the quote holds of it: %s", (_of, entry, charged, said) => {
    const held = structuredClone(form)
    held.schema.tables[1].inputs.find(({ name }) => name === "fee")!.min = 25
    useWorkbenchFormStore.setState({ form: held })
    opened(entry, charged)

    key("Fee", "24.999")
    expect(screen.getByLabelText("Fee")).toHaveValue("25.00")
    expect(mark("Fee")).toBe(said)
    key("Fee", "24.9")
    expect(mark("Fee")).toBe("At least 25")
  })

  it("takes no typing on a quote held to reading, showing what its last save worked out", () => {
    opened(MTA, MTA_CHARGE, { premium_override: "90", override_reason: "Agreed" }, true)

    expect(screen.getByTestId("charge-total")).toHaveTextContent("125.82")
    for (const box of [...screen.getAllByRole("textbox"), ...screen.getAllByRole("radio"), screen.getByLabelText("Effective date", { selector: "input[type=date]" })]) expect(box).toBeDisabled()
  })

  it("is the sample's in Preview, each edit one undo step", () => {
    const sample = { quote_details: [DATES], transaction_details: [{ ...CANCELLATION, fee: "35" }] }
    const spec = { ...form, sample }
    useWorkbenchViewStore.setState({ mode: "preview", underwriterApp: false })
    useWorkbenchFormStore.setState({ form: spec })
    useWorkbenchPricingStore.setState({ price: { basis: previewBasis(spec), sample: {}, tables: {}, row_numbers: {}, charge: CANCELLATION_CHARGE } as unknown as SamplePrice })
    render(<ChargePanel />)
    expect(screen.getByTestId("charge-total")).toHaveTextContent("494.11")

    fireEvent.click(screen.getByRole("checkbox", { name: "Cancelled from inception" }))
    const typed = useWorkbenchFormStore.getState()
    expect(typed.form?.sample).toEqual({
      quote_details: [DATES],
      transaction_details: [{ ...CANCELLATION, cancelled_from_inception: true, effective_date: "2026-01-01", fee: "", refund_fees: true }],
    })
    expect(typed.undoStack).toEqual([spec])
  })
})
