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
import type { SampleRow } from "../../utils/workbenchForm"
import ChargePanel from "../ChargePanel"
import { amountColumn, amountsTable, detailsTable, sheetForm } from "./fixtures"

const sheets = sheetForm()
/** A form whose policy is also charged a survey fee once, on new quotes, and a levy outside the total. */
const form: FormSpec = {
  ...sheets,
  schema: {
    tables: [
      detailsTable(),
      amountsTable({ inputs: [amountColumn("survey_fee", { on: ["new"] })], outputs: [amountColumn("levy", { charged: "term", in_total: false })] }),
      ...sheets.schema.tables,
    ],
  },
}
const DATES = { inception_date: "2026-01-01", expiry_date: "2026-12-31" }
const MTA: SampleRow = { transaction_type: "mta", effective_date: "2026-07-01", rates_basis: "Inception" }
const CANCELLATION: SampleRow = { transaction_type: "cancellation", effective_date: "2026-07-01", cancellation_reason: "Sold" }

type Line = EntryCharge["lines"][number]
const line = (field: string, given: Partial<Line> = {}): Line => ({ field, before: 0, after: null, worked_out: null, why: null, override: null, charged: 0, in_total: true, ...given })
const charge = (kind: "mta" | "cancellation", given: Partial<EntryCharge>): EntryCharge => ({
  kind, rates_basis: kind === "mta" ? "Inception" : null, rating_date: "2026-01-01", days: 365, days_left: 184, lines: [], total: null, reason: null, term: [], other: null, changed: [], notices: [], ...given,
})
const MTA_CHARGE = charge("mta", {
  lines: [
    line("fee", { before: null, after: 25, charged: 25, worked_out: 25 }),
    line("full_term_premium", { before: 1000, after: 1200, worked_out: 100.82, charged: 100.82 }),
    line("survey_fee"),
    line("levy", { before: 10, after: 12, worked_out: 1.01, charged: 1.01, in_total: false }),
  ],
  total: 125.82,
  other: { rates_basis: "Effective date", total: 180.5, why: null },
  changed: [
    { table: "policy", row: null, change: "changed", column: "state", before: "NY", after: "CA" },
    { table: "equipment", row: "2", change: "added", column: null, before: null, after: null },
  ],
  notices: ["The survey fee charged is not the pipeline's."],
})
/** Charging a fee of 50, and giving back the 40 charged at the start. */
const CANCELLATION_CHARGE = charge("cancellation", {
  lines: [
    line("fee", { before: 40, after: 50, worked_out: -40, charged: 10 }),
    line("full_term_premium", { before: 1000, worked_out: -504.11, charged: -504.11 }),
    line("survey_fee", { worked_out: 0 }),
    line("levy", { before: 10, worked_out: -5.04, charged: -5.04, in_total: false }),
  ],
  total: -494.11,
})

const initial = { form: useWorkbenchFormStore.getState(), preview: useWorkbenchPreviewStore.getState(), pricing: useWorkbenchPricingStore.getState(), view: useWorkbenchViewStore.getState() }
const quote = () => useWorkbenchPreviewStore.getState().quote
const transaction = () => quote().transaction_details?.[0] ?? {}
/** The underwriter app with `entry` open and `typed` of what it charges, priced as it stands unless `charged` is null. */
function opened(entry: SampleRow, charged: EntryCharge | null, typed: SampleRow = {}, readOnly = false) {
  const values = { quote_details: [DATES], transaction_details: [{ ...entry, ...typed }] }
  const price = charged === null ? null : ({ basis: basisOf(form, values), sample: {}, tables: {}, charge: charged } as unknown as SamplePrice)
  useWorkbenchViewStore.setState({ mode: "preview", underwriterApp: true })
  useWorkbenchPreviewStore.getState().open(values, price, readOnly)
  return render(<ChargePanel />)
}
const cells = (field: string) => within(screen.getByTestId(`charge-${field}`)).getAllByRole("cell").slice(0, -1).map((cell) => cell.textContent)
const shownLines = () => screen.getAllByTestId(/^charge-(?!panel|total)/).map((row) => row.getAttribute("data-testid")?.slice("charge-".length))
function key(name: string, value: string) {
  const field = screen.getByLabelText(name)
  fireEvent.change(field, { target: { value } })
  fireEvent.blur(field)
}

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
    const { container } = opened({ transaction_type: "new" }, null)
    expect(container).toBeEmptyDOMElement()
    act(() => useWorkbenchPreviewStore.getState().open({ quote_details: [MTA] }, null, false))
    expect(screen.getByTestId("charge-panel")).toBeInTheDocument()
    act(() => useWorkbenchViewStore.setState({ mode: "build" }))
    expect(container).toBeEmptyDOMElement()
  })

  describe("on an MTA", () => {
    it("shows each amount before and after with what it charges, the total and what stands outside it, and each day's rates with its total", () => {
      opened(MTA, MTA_CHARGE)

      // Pro rata first, then charged once: the new quote's alone are to be added.
      expect(shownLines()).toEqual(["full_term_premium", "fee", "levy"])
      expect(screen.getAllByRole("columnheader").map((head) => head.textContent)).toEqual(["", "Full term before", "Full term after", "Charged", "Override"])
      expect(screen.getByRole("rowheader", { name: "Full-term premium" })).toBeInTheDocument()
      expect(cells("full_term_premium")).toEqual(["1,000.00", "1,200.00", "100.82"])
      expect(cells("fee")).toEqual(["", "", "25.00"])
      expect(cells("levy")).toEqual(["10.00", "12.00", "1.01"])
      expect(screen.getByTestId("charge-total")).toHaveTextContent("125.82")
      expect(screen.getByRole("radio", { name: /^Inception/ })).toBeChecked()
      expect(screen.getByTestId("rates-total-Inception")).toHaveTextContent("125.82")
      expect(screen.getByTestId("rates-total-Effective date")).toHaveTextContent("180.50")
      expect(screen.getByText("The survey fee charged is not the pipeline's.")).toBeInTheDocument()
      const changed = screen.getByTestId("what-changed")
      expect(changed).not.toHaveAttribute("open")
      expect(within(changed).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["policy · State: NY → CA", "equipment row 2 added"])
    })

    it("keeps what is typed in the quote's own cells, whether or not a sheet holds them, and asks why once anything is typed over", () => {
      opened(MTA, MTA_CHARGE)
      expect(screen.queryByLabelText(/Override reason/)).toBeNull()

      key("Fee", "30")
      key("Full-term premium override", "90")
      key("Override reason", "Agreed with the broker")
      fireEvent.click(screen.getByRole("radio", { name: /^Effective date/ }))

      expect(transaction()).toMatchObject({ fee: "30", premium_override: "90", override_reason: "Agreed with the broker", rates_basis: "Effective date" })
      // What was worked out is for the values before.
      expect(screen.getByTestId("charged-full_term_premium")).toHaveStyle({ opacity: "0.5" })
    })

    it("adds a line for a fee charged once before, to charge more of or give back", () => {
      opened(MTA, MTA_CHARGE)
      const add = screen.getByRole("combobox", { name: "Add a fee or refund" })
      expect(within(add).getAllByRole("option").map((option) => option.textContent)).toEqual(["Add a fee or refund", "Survey fee"])

      fireEvent.change(add, { target: { value: "survey_fee" } })
      key("Survey fee override", "-40")

      expect(transaction()).toMatchObject({ survey_fee_override: "-40" })
      expect(shownLines()).toEqual(["full_term_premium", "fee", "survey_fee", "levy"])
    })

    it("says why an amount or the other rates could not be worked out, until it is typed over", () => {
      const unknown = line("full_term_premium", { before: null, after: 1200, why: "ABC-1/1 has no premium kept", charged: null })
      const other = { rates_basis: "Effective date" as const, total: null, why: "The pipeline gave no premium" }
      const view = opened(MTA, { ...MTA_CHARGE, lines: [unknown], total: null, other })
      expect(screen.getByTestId("charge-full_term_premium")).toHaveTextContent("Could not be worked out: ABC-1/1 has no premium kept")
      expect(screen.getByText("The pipeline gave no premium")).toBeInTheDocument()
      expect(screen.getByTestId("charge-total")).toHaveTextContent("—")
      view.unmount()

      opened(MTA, { ...MTA_CHARGE, lines: [{ ...unknown, override: 60, charged: 60 }], total: 60 }, { premium_override: "60", override_reason: "Agreed" })
      expect(screen.getByTestId("charge-full_term_premium")).not.toHaveTextContent("Could not be worked out")
    })
  })

  describe("on a cancellation", () => {
    it("shows what was charged and what goes back, its own fee on a line apart from the fees it refunds", () => {
      opened(CANCELLATION, CANCELLATION_CHARGE)

      expect(shownLines()).toEqual(["full_term_premium", "fee", "fee-refunded", "levy"])
      expect(cells("full_term_premium")).toEqual(["1,000.00", "504.11"])
      expect([cells("fee"), cells("fee-refunded")]).toEqual([["", "-50.00"], ["40.00", "40.00"]])
      expect(screen.getAllByRole("columnheader").map((head) => head.textContent)).toEqual(["", "Charged so far", "Refund", "Override"])
      expect(screen.getByRole("rowheader", { name: "Return premium" })).toBeInTheDocument()
      expect(screen.getByRole("rowheader", { name: "Fee refunded" })).toBeInTheDocument()
      expect(screen.getByRole("rowheader", { name: "Total refunded" })).toBeInTheDocument()
      expect(screen.getByTestId("charge-total")).toHaveTextContent("494.11")
      expect(screen.queryByRole("combobox", { name: "Add a fee or refund" })).toBeNull()
      expect(screen.queryByRole("radiogroup")).toBeNull()
    })

    it("says a total to pay, as the charge it is", () => {
      opened(CANCELLATION, { ...CANCELLATION_CHARGE, total: 12.5 })
      expect(screen.getByRole("rowheader", { name: "Total to pay" })).toBeInTheDocument()
      expect(screen.getByTestId("charge-total")).toHaveTextContent("12.50")
    })

    it("asks for a refund typed over, keeping it as a charge below 0, and for its own fee as a charge", () => {
      opened(CANCELLATION, CANCELLATION_CHARGE)
      key("Return premium override", "480")
      key("Fee", "35")
      key("Fee override", "20")

      expect(transaction()).toMatchObject({ premium_override: "-480", fee: "35", fee_override: "-20" })
      expect(screen.getByLabelText("Return premium override")).toHaveValue("480.00")
    })

    it("says why the fees refunded could not be worked out on their own line, its own fee being known", () => {
      const unknown = line("fee", { before: null, after: 50, why: "ABC-1/1 holds no amounts, so type each refund", charged: null })
      opened(CANCELLATION, { ...CANCELLATION_CHARGE, lines: [unknown], total: null })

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

  it("takes no typing on a quote held to reading, showing what its last save worked out", () => {
    opened(MTA, MTA_CHARGE, { premium_override: "90", override_reason: "Agreed" }, true)

    expect(screen.getByTestId("charge-total")).toHaveTextContent("125.82")
    for (const box of [...screen.getAllByRole("textbox"), ...screen.getAllByRole("radio"), screen.getByLabelText("Effective date", { selector: "input[type=date]" })]) expect(box).toBeDisabled()
    expect(screen.queryByRole("combobox", { name: "Add a fee or refund" })).toBeNull()
  })

  it("is the sample's in Preview, each edit one undo step", () => {
    const sample = { quote_details: [DATES], transaction_details: [{ ...CANCELLATION, fee: "35" }] }
    const spec = { ...form, sample }
    useWorkbenchViewStore.setState({ mode: "preview", underwriterApp: false })
    useWorkbenchFormStore.setState({ form: spec })
    useWorkbenchPricingStore.setState({ price: { basis: previewBasis(spec), sample: {}, tables: {}, charge: CANCELLATION_CHARGE } as unknown as SamplePrice })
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
