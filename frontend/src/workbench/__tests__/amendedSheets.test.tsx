/**
 * The sheets of a quote being amended (specs/workbench, Amend): a draft's, priced as they are
 * typed on, whose rows of any table are inserted and deleted, a stored row saying which it is
 * wherever it goes, with its dates typed and its name not.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react"
import type { FormSpec } from "../../api/types"
import useWorkbenchPreviewStore from "../../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore, { type QuotePricer, type SamplePrice } from "../../stores/useWorkbenchPricingStore"
import { basisOf } from "../../utils/sheetVisibility"
import type { SampleRow } from "../../utils/workbenchForm"
import { everyField } from "../sheet/fieldCells"
import { SheetValuesContext, useQuoteValues } from "../useSheetValues"
import WidgetBody from "../WidgetBody"
import { column, currentForm, detailsTable, loadForm, releasePointer, sheetForm, stubLayout, widgetsOf } from "./fixtures"

const OPENED: Record<string, SampleRow[]> = {
  quote_details: [{ quote_name: "Fleet", expiry_date: "2026-12-31", validation_passed: true }],
  policy: [{ state: "NY", year: "2020" }],
  equipment: [{ $row: "1", item: "Crane", value: "100" }, { $row: "2", item: "Lift", value: "50" }],
}
const priced = (premium: number) => ({ sample: {}, tables: { equipment: [{ row_number: 1, premium }] }, row_numbers: { equipment: [1, 2] }, charge: null })

/** The sheets, the equipment's rows priced. */
function pricedForm(): FormSpec {
  const form = sheetForm()
  form.schema.tables.unshift(detailsTable())
  form.schema.tables[2].outputs = [column("premium", { type: "float" })]
  return form
}

function Sheet({ children }: { children: React.ReactNode }) {
  return <SheetValuesContext value={useQuoteValues()}>{children}</SheetValuesContext>
}
const quote = () => useWorkbenchPreviewStore.getState().quote

describe("the sheets of a quote being amended", () => {
  const ownPricer = vi.fn<QuotePricer>(async () => priced(20))
  beforeEach(() => {
    stubLayout()
    loadForm(pricedForm())
    useWorkbenchPricingStore.setState({ quotePricer: vi.fn<QuotePricer>() })
    const agreed: SamplePrice = { basis: basisOf(currentForm(), OPENED), ...priced(10) }
    useWorkbenchPreviewStore.getState().amend(OPENED, agreed, ownPricer)
  })
  afterEach(() => {
    releasePointer()
    cleanup()
    useWorkbenchPreviewStore.getState().open({}, null, true)
    useWorkbenchPricingStore.setState({ quotePricer: null })
    vi.clearAllMocks()
    vi.restoreAllMocks()
  })

  it("are priced as they are typed on, the policy's dates among them and never the quote's name", async () => {
    const { result } = renderHook(() => useQuoteValues())
    expect(result.current.price?.basis).toBe(result.current.basis)

    act(() => result.current.setCell("quote_details", 0, "quote_name", "Other"))
    act(() => result.current.setCell("quote_details", 0, "expiry_date", "2027-01-31"))
    expect(quote().quote_details).toEqual([{ ...OPENED.quote_details[0], expiry_date: "2027-01-31" }])
    expect(result.current.price?.basis).not.toBe(result.current.basis)

    await act(() => useWorkbenchPreviewStore.getState().settle())
    expect(ownPricer).toHaveBeenCalledOnce()
    expect(result.current.price?.basis).toBe(result.current.basis)
    expect(result.current.price).toMatchObject(priced(20))
  })

  it("mark what breaks a column's rules, as Validation says it", () => {
    const { result } = renderHook(() => useQuoteValues())
    expect(result.current.rows.quote_details[0].validation_passed).toBe(true)
    act(() => result.current.setCell("policy", 0, "state", "TX"))
    expect(Object.values(result.current.problems)).toEqual(["Not one of the allowed values"])
    expect(result.current.rows.quote_details[0].validation_passed).toBe(false)
  })

  it("take rows inserted into and deleted from a priced table, each other row still saying which stored row it is", () => {
    const widget = widgetsOf(currentForm()).find(({ id }) => id === "w_grid")!
    render(<Sheet><WidgetBody widget={widget} drawn={everyField(currentForm().schema, widget)} /></Sheet>)
    const cell = (name: string) => screen.getByRole("textbox", { name })
    const choose = (at: HTMLElement, ...entries: string[]) => {
      fireEvent.contextMenu(at)
      for (const entry of entries) fireEvent.click(screen.getByRole("menuitem", { name: entry }))
    }

    choose(cell("Item row 1"), "Insert", "Insert Row Below")
    fireEvent.change(cell("Item row 2"), { target: { value: "Hoist" } })
    fireEvent.blur(cell("Item row 2"))
    const [first, second] = OPENED.equipment
    expect(quote().equipment).toEqual([first, { item: "Hoist" }, second])

    choose(cell("Item row 1"), "Delete Row")
    expect(quote().equipment).toEqual([{ item: "Hoist" }, second])
  })
})
