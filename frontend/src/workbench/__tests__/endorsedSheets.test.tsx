/**
 * The sheets of a quote being endorsed (specs/workbench, Endorse): its price standing, never
 * asked for again and never stale; the cells and rows it takes, a priced table's rows neither
 * inserted, deleted, pasted past nor moved; its validation_passed as it is stored; and the rules
 * of a column held of what it changes alone.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, createEvent, fireEvent, render, renderHook, screen } from "@testing-library/react"
import type { FormSpec } from "../../api/types"
import { endorsingSheets } from "../../app/endorsing"
import useWorkbenchPreviewStore from "../../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore, { type QuotePricer, type SamplePrice } from "../../stores/useWorkbenchPricingStore"
import { cellKey } from "../../utils/sheetValues"
import type { SampleRow } from "../../utils/workbenchForm"
import { everyField } from "../sheet/fieldCells"
import { SheetValuesContext, useQuoteValues } from "../useSheetValues"
import WidgetBody from "../WidgetBody"
import { column, currentForm, detailsTable, loadForm, releasePointer, sheetForm, stubLayout, widgetsOf } from "./fixtures"

const PRICE = { basis: "agreed", sample: {}, tables: { equipment: [{ row_number: 1, premium: 10 }, { row_number: 2, premium: 20 }] } } as unknown as SamplePrice
const OPENED: Record<string, SampleRow[]> = {
  quote_details: [{ quote_name: "Fleet", validation_passed: true }],
  policy: [{ state: "TX", year: "2020" }],
  equipment: [{ $row: "1", item: "Crane", value: "100" }, { $row: "2", item: "Lift", value: "x" }],
}

/** The sheets with the equipment's rows priced, or holding nothing the pipeline fills. */
function formWith(priced: boolean): FormSpec {
  const form = sheetForm()
  form.schema.tables.unshift(detailsTable())
  if (priced) form.schema.tables[2].outputs = [column("premium", { type: "float" })]
  return form
}

function Sheet({ children }: { children: React.ReactNode }) {
  return <SheetValuesContext value={useQuoteValues()}>{children}</SheetValuesContext>
}

/** `OPENED` opened to endorse on `form`'s sheets. */
function endorse(form: FormSpec, opened = OPENED): void {
  loadForm(form)
  useWorkbenchPreviewStore.getState().endorse(opened, PRICE, endorsingSheets(currentForm(), opened))
}
const quote = () => useWorkbenchPreviewStore.getState().quote

describe("the sheets of a quote being endorsed", () => {
  const quotePricer = vi.fn<QuotePricer>()
  beforeEach(() => {
    stubLayout()
    useWorkbenchPricingStore.setState({ quotePricer })
    useWorkbenchPreviewStore.getState().open({}, null, true)
  })
  afterEach(() => {
    releasePointer()
    cleanup()
    useWorkbenchPreviewStore.getState().open({}, null, true)
    useWorkbenchPricingStore.setState({ quotePricer: null })
    vi.clearAllMocks()
    vi.restoreAllMocks()
  })

  it("keep the price whatever is typed, priced for what they hold, and ask for none", async () => {
    endorse(formWith(true))
    const { result } = renderHook(() => useQuoteValues())
    const { opened } = useWorkbenchPreviewStore.getState()

    act(() => result.current.setCell("policy", 0, "state", "CA"))
    act(() => result.current.setCell("policy", 0, "state", ""))
    await act(() => useWorkbenchPreviewStore.getState().settle())

    expect(quotePricer).not.toHaveBeenCalled()
    expect(result.current.price).toBe(PRICE)
    expect(result.current.basis).toBe(PRICE.basis)
    expect(useWorkbenchPreviewStore.getState()).toMatchObject({ opened, error: null })
    expect(result.current.importRows).toBeNull()
  })

  it("take no other name or date, and keep validation_passed as it is stored", () => {
    endorse(formWith(true))
    const { result } = renderHook(() => useQuoteValues())
    act(() => result.current.setCell("quote_details", 0, "quote_name", "Other"))
    act(() => result.current.setCell("quote_details", 0, "expiry_date", "2027-01-01"))
    act(() => result.current.setCell("policy", 0, "year", "2021"))
    expect(quote().quote_details).toEqual(OPENED.quote_details)
    expect(result.current.rows.quote_details[0].validation_passed).toBe(true)
  })

  it("say only what a cell the endorsement changes breaks", () => {
    endorse(formWith(false))
    const { result } = renderHook(() => useQuoteValues())
    // As stored, the state is none of its allowed values and a value is not a number.
    expect(result.current.problems).toEqual({})

    act(() => result.current.setCell("policy", 0, "year", "soon"))
    act(() => result.current.setRows({ equipment: [{ item: "Hoist", value: "y" }, ...quote().equipment] }))

    expect(Object.keys(result.current.problems).sort()).toEqual([cellKey("equipment", 0, "value"), cellKey("policy", 0, "year")].sort())
  })

  it("take a priced table's cells and none of its rows, and any row of a table without outputs", () => {
    endorse(formWith(true))
    const { setCell, setRows } = useWorkbenchPreviewStore.getState()
    setCell("equipment", 1, "item", "Hoist")
    expect(quote().equipment[1]).toEqual({ $row: "2", item: "Hoist", value: "x" })
    const held = quote().equipment
    setCell("equipment", 2, "item", "New")
    setRows({ equipment: held.slice(1) })
    setRows({ equipment: [...held, { item: "New" }], policy: [{ state: "NY" }] })
    expect(quote()).toMatchObject({ equipment: held, policy: [{ state: "NY" }] })

    endorse(formWith(false))
    setRows({ equipment: OPENED.equipment.slice(1) })
    expect(quote().equipment).toEqual(OPENED.equipment.slice(1))
  })

  it("are a quote's like any other once another is on them", () => {
    endorse(formWith(true))
    useWorkbenchPreviewStore.getState().adopt({ policy: [{ state: "NY" }] }, null, false)
    expect(useWorkbenchPreviewStore.getState().endorsing).toBeNull()
    useWorkbenchPreviewStore.getState().setCell("equipment", 0, "item", "New")
    expect(quote().equipment).toEqual([{ item: "New" }])
  })

  describe("in a grid", () => {
    const grid = (priced: boolean, opened = OPENED) => {
      endorse(formWith(priced), opened)
      const widget = widgetsOf(currentForm()).find(({ id }) => id === "w_grid")!
      render(<Sheet><WidgetBody widget={widget} drawn={everyField(currentForm().schema, widget)} /></Sheet>)
    }
    const cell = (name: string) => screen.queryByRole("textbox", { name })
    const paste = (at: HTMLElement, text: string) => {
      at.focus()
      fireEvent(at, createEvent.paste(at, { clipboardData: { getData: (type: string) => (type === "text/html" ? "" : text) } }))
    }

    it("offers no row menu and no cell past a priced table's rows, a paste landing on those it has", () => {
      grid(true)
      expect(cell("Item row 1")).toBeEnabled()
      expect(cell("Item row 3")).toBeNull()
      // The browser's own menu is left to it.
      expect(fireEvent.contextMenu(cell("Item row 1")!)).toBe(true)

      paste(cell("Item row 1")!, "Hoist\t5\r\nWinch\t6\r\nDerrick\t7\r\n")

      expect(quote().equipment.map(({ $row }) => $row)).toEqual(["1", "2"])
    })

    it("takes no typing nor paste in a gap between a priced table's rows", () => {
      const [first, third] = [OPENED.equipment[0], { $row: "3", item: "Lift" }]
      grid(true, { ...OPENED, equipment: [first, {}, third] })
      expect(cell("Item row 2")).toBeNull()

      paste(cell("Item row 1")!, "Hoist\r\nWinch\r\nDerrick\r\n")

      expect(quote().equipment).toEqual([{ ...first, item: "Hoist" }, {}, { ...third, item: "Derrick" }])
    })

    it("inserts and types rows of a table without outputs", () => {
      grid(false)
      expect(fireEvent.contextMenu(cell("Item row 1")!)).toBe(false)
      for (const entry of ["Insert", "Insert Row Below"]) fireEvent.click(screen.getByRole("menuitem", { name: entry }))
      const added = cell("Item row 2")!
      fireEvent.change(added, { target: { value: "Hoist" } })
      fireEvent.blur(added)
      const [first, second] = OPENED.equipment
      expect(quote().equipment).toEqual([first, { item: "Hoist" }, second])
    })
  })
})
