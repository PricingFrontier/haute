/** A spreadsheet's range pasted into a Table's grid (specs/workbench, A range pasted). */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, createEvent, fireEvent, render, screen, waitFor } from "@testing-library/react"
import type { ReactNode } from "react"
import type { FormSpec } from "../../api/types"
import useToastStore from "../../stores/useToastStore"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore from "../../stores/useWorkbenchPricingStore"
import { updateWidget } from "../../utils/workbenchForm"
import { SheetValuesContext, useQuoteValues, useSampleValues } from "../useSheetValues"
import { everyField } from "../sheet/fieldCells"
import { CHANGED_TEXT, UNANSWERED_TEXT } from "../sheet/gridPaste"
import WidgetBody from "../WidgetBody"
import { copiedWorkbook } from "./copiedWorkbook"
import { column, currentForm, indexColumn, loadForm, releasePointer, sheetForm, stubLayout, widgetsOf } from "./fixtures"

function OnSheet({ quote, children }: { quote: boolean; children: ReactNode }) {
  const sample = useSampleValues()
  const app = useQuoteValues()
  return <SheetValuesContext value={quote ? app : sample}>{children}</SheetValuesContext>
}

function renderGrid(form: FormSpec = sheetForm(), quote = false) {
  loadForm(form)
  const widget = widgetsOf(currentForm()).find(({ id }) => id === "w_grid")!
  render(
    <OnSheet quote={quote}>
      <WidgetBody widget={widget} drawn={everyField(currentForm().schema, widget)} />
    </OnSheet>,
  )
}

/** `text` pasted into a cell, focused as a press leaves it; whether the browser's own paste was left to it. */
function paste(cell: HTMLElement, text: string, html = ""): boolean {
  cell.focus()
  const event = createEvent.paste(cell, { clipboardData: { getData: (type: string) => (type === "text/html" ? html : text) } })
  fireEvent(cell, event)
  return !event.defaultPrevented
}

const cell = (name: string) => screen.getByLabelText(name)
const equipment = () => currentForm().sample.equipment
const undoSteps = () => useWorkbenchFormStore.getState().undoStack.length
const toasts = () => useToastStore.getState().toasts.map(({ type, text }) => [type, text])

const EXCEL = '<html xmlns:x="urn:schemas-microsoft-com:office:excel">'

/** The browser's clipboard as `read` answers it. */
const stubClipboard = (read: () => Promise<unknown>) => vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { clipboard: { read } }))

/** The grid with an output between its two typed columns. */
const withOutput = (): FormSpec => {
  const form = sheetForm()
  form.schema.tables[1].outputs = [column("premium", { type: "float" })]
  return updateWidget(form, "w_grid", {
    fields: [{ table: "equipment", column: "item" }, { table: "equipment", column: "premium" }, { table: "equipment", column: "value" }],
  })
}

describe("a range pasted into a Table", () => {
  beforeEach(() => {
    stubLayout()
    useToastStore.setState({ toasts: [] })
    useWorkbenchPricingStore.setState({ price: null, error: null })
    useWorkbenchPreviewStore.setState({ quote: {}, price: null, error: null, pricing: false, readOnly: false })
  })

  afterEach(() => {
    releasePointer()
    cleanup()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it("fills the grid from the cell, adding the rows it needs, as one undo step", () => {
    renderGrid()
    expect(paste(cell("Item row 2"), "Crane\t1,200\r\nLift\t(50)\r\nHoist\t12.5%\r\n")).toBe(false)
    expect(equipment()).toEqual([{}, { item: "Crane", value: "1,200" }, { item: "Lift", value: "-50" }, { item: "Hoist", value: "0.125" }])
    expect(undoSteps()).toBe(1)
    expect(toasts()).toEqual([])
    // No cell is being typed in, so Ctrl+Z is the sheet's.
    expect(document.body).toHaveFocus()
  })

  it("clears the cells an empty one lands on, and leaves the rest", () => {
    const form = sheetForm()
    form.sample = { equipment: [{ item: "Crane", value: "1" }, { item: "Lift", value: "2" }, { item: "Hoist", value: "3" }] }
    renderGrid(form)
    paste(cell("Item row 1"), "\t10\r\n\t\r\n")
    expect(equipment()).toEqual([{ item: "", value: "10" }, { item: "", value: "" }, { item: "Hoist", value: "3" }])
  })

  it("passes by an output, so the columns after it line up, and says what falls past the last", () => {
    renderGrid(withOutput())
    paste(cell("Item row 1"), "Crane\t99\t1200\textra\n")
    expect(equipment()[0]).toEqual({ item: "Crane", value: "1200" })
    expect(toasts()).toEqual([["warning", "Pasted without 1 column that did not fit the table"]])
  })

  it("adds no rows to a grid of fixed rows, and says what was left out", () => {
    renderGrid(updateWidget(sheetForm(), "w_grid", { fixed_rows: true }))
    paste(cell("Item row 2"), "a\nb\nc\nd\n")
    expect(equipment()).toEqual([{}, { item: "a" }, { item: "b" }])
    expect(toasts()).toEqual([["warning", "Pasted without 2 rows that did not fit the table"]])
  })

  it("falls as drawn on a transposed grid, its columns along the rows", () => {
    renderGrid(updateWidget(sheetForm(), "w_grid", { transposed: true }))
    paste(cell("Item row 1"), "Crane\tLift\r\n1\t2\r\n")
    expect(equipment()).toEqual([{ item: "Crane", value: "1" }, { item: "Lift", value: "2" }, {}])
  })

  it("writes over a draft in the cell, even with the value it held before", () => {
    const form = sheetForm()
    form.sample = { equipment: [{ item: "Crane" }] }
    renderGrid(form)
    fireEvent.change(cell("Item row 1"), { target: { value: "half ty" } })
    paste(cell("Item row 1"), "Crane\t5\r\n")
    fireEvent.blur(cell("Item row 1"))
    expect(equipment()).toEqual([{ item: "Crane", value: "5" }])
    expect(cell("Item row 1")).toHaveValue("Crane")
  })

  it("leaves one value to a text field, and sets it in a control that takes no text", () => {
    const form = sheetForm()
    form.schema.tables[1].inputs = [indexColumn(), column("item"), column("state", { options: ["CA", "NY"] }), column("hired", { type: "bool" }), column("from", { type: "date" })]
    renderGrid(updateWidget(form, "w_grid", { fields: ["item", "state", "hired", "from"].map((name) => ({ table: "equipment", column: name })) }))
    expect(paste(cell("Item row 1"), "Crane")).toBe(true)
    expect(currentForm().sample).toEqual({})
    paste(cell("State row 1"), "ny")
    paste(cell("Hired row 1"), "TRUE")
    paste(cell("From row 1"), "22 Dec 2026")
    expect(equipment()[0]).toEqual({ state: "NY", hired: true, from: "2026-12-22" })
  })

  it("changes nothing when it would make more rows than a table holds", () => {
    renderGrid()
    paste(cell("Item row 2"), "x\n".repeat(10_000))
    expect(currentForm().sample).toEqual({})
    expect(toasts()).toEqual([["error", "Nothing was pasted: a table holds at most 10,000 rows"]])
  })

  it("fills the underwriter app's quote", () => {
    renderGrid(sheetForm(), true)
    paste(cell("Item row 1"), "Crane\t5\r\n")
    expect(useWorkbenchPreviewStore.getState().quote.equipment).toEqual([{ item: "Crane", value: "5" }, {}, {}])
    expect(currentForm().sample).toEqual({})
  })

  it("takes from Excel the numbers it stores, and says which it took as shown", async () => {
    const workbook = copiedWorkbook('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" s="1"><v>0.12345</v></c></row><row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2" s="1"><f>H1*2</f><v>0</v></c></row>', ["Crane", "Lift"])
    const type = "web data/shadow-workbook"
    stubClipboard(async () => [{ types: ["text/plain", type], getType: async () => ({ text: async () => workbook }) }])
    renderGrid()
    paste(cell("Item row 1"), "Crane\t0.12\r\nLift\t6.90\r\n", EXCEL)
    expect(equipment()).toEqual([{ item: "Crane", value: "0.12" }, { item: "Lift", value: "6.90" }, {}])
    await waitFor(() => expect(equipment()).toEqual([{ item: "Crane", value: "0.12345" }, { item: "Lift", value: "6.90" }, {}]))
    // The paste, and the figures it took after.
    expect(undoSteps()).toBe(2)
    expect(toasts()).toEqual([["warning", "1 value pasted as Excel shows it, which may be rounded"]])
  })

  it("pastes what Excel shows, and says so, where the page may not read the clipboard", async () => {
    stubClipboard(async () => { throw new DOMException("Read permission denied.", "NotAllowedError") })
    renderGrid()
    paste(cell("Item row 1"), "Crane\t0.12\r\n", EXCEL)
    await waitFor(() => expect(equipment()).toEqual([{ item: "Crane", value: "0.12" }, {}, {}]))
    expect(toasts()).toEqual([["warning", "Pasted as Excel shows the values, which may be rounded: this page could not read the ones it stores"]])
  })

  it("pastes at once and says what it waits for while the browser's question goes unanswered", async () => {
    stubClipboard(() => new Promise(() => {}))
    renderGrid()
    paste(cell("Item row 1"), "Crane\t0.12\r\nLift\t5\r\n", EXCEL)
    expect(equipment()).toEqual([{ item: "Crane", value: "0.12" }, { item: "Lift", value: "5" }, {}])
    expect(toasts()).toEqual([])
    await waitFor(() => expect(toasts()).toEqual([["warning", UNANSWERED_TEXT]]), { timeout: 3000 })
  })

  it("keeps two tables' rows side by side when their shared index takes the figure Excel stores", async () => {
    const form = sheetForm()
    const site = () => column("site", { type: "float", index: "typed" })
    form.schema.tables[1] = { ...form.schema.tables[1], inputs: [site(), column("value", { type: "float" })] }
    form.schema.tables.push({ ...form.schema.tables[1], name: "hire", inputs: [site(), column("cost", { type: "float" })], outputs: [] })
    stubClipboard(async () => [{ types: ["web data/shadow-workbook"], getType: async () => ({ text: async () => copiedWorkbook('<row r="1"><c r="A1"><v>0.12345</v></c><c r="B1"><v>5.5</v></c></row>') }) }])
    renderGrid(updateWidget(form, "w_grid", { fields: [{ table: "equipment", column: "site" }, { table: "hire", column: "cost" }] }))
    paste(screen.getAllByRole("textbox")[0], "0.12\t5.5\r\n", EXCEL)
    await waitFor(() => expect(equipment()[0]).toEqual({ site: "0.12345" }))
    expect(currentForm().sample.hire[0]).toEqual({ site: "0.12345", cost: "5.5" })
  })

  describe("answered late", () => {
    const A1 = '<row r="1"><c r="A1"><v>0.12345</v></c></row>'
    /** A paste of `text` into `name`, Excel's workbook of it `rows`, held until the returned function is called. */
    function pasteWaiting(name: string, text: string, rows: string): () => Promise<void> {
      const workbook = copiedWorkbook(rows)
      const type = "web data/shadow-workbook"
      let give = () => {}
      stubClipboard(() => new Promise((resolve) => { give = () => resolve([{ types: [type], getType: async () => ({ text: async () => workbook }) }]) }))
      paste(cell(name), text, EXCEL)
      const answer = give
      return async () => {
        const said = toasts().length
        answer()
        await waitFor(() => expect(toasts().length).toBeGreaterThan(said))
      }
    }
    const kept = () => expect(toasts()).toEqual([["warning", CHANGED_TEXT]])

    it("keeps the cell typed in since, and what is being typed", async () => {
      renderGrid()
      const answer = pasteWaiting("Value row 1", "0.12\r\n", A1)
      fireEvent.change(cell("Value row 1"), { target: { value: "7" } })
      await answer()
      expect(cell("Value row 1")).toHaveValue("7")
      expect(equipment()[0]).toEqual({ value: "0.12" })
      fireEvent.blur(cell("Value row 1"))
      expect(equipment()[0]).toEqual({ value: "7" })
      kept()
    })

    it("lands on no other row once the pasted one is deleted, though it holds the same", async () => {
      const form = sheetForm()
      form.sample = { equipment: [{ item: "A" }, { item: "B", value: "0.12" }] }
      renderGrid(form)
      const answer = pasteWaiting("Value row 1", "0.12\r\n", A1)
      act(() => useWorkbenchFormStore.getState().change((spec) => ({ ...spec, sample: { ...spec.sample, equipment: spec.sample.equipment.slice(1) } })))
      await answer()
      expect(equipment()).toEqual([{ item: "B", value: "0.12" }])
      kept()
    })

    it("stays undone, though the cell held the same before", async () => {
      const form = sheetForm()
      form.sample = { equipment: [{ value: "0.12" }] }
      renderGrid(form)
      const answer = pasteWaiting("Value row 1", "0.12\r\n3\r\n", A1 + '<row r="2"><c r="A2"><v>3</v></c></row>')
      act(() => useWorkbenchFormStore.getState().undo())
      await answer()
      expect(equipment()).toEqual([{ value: "0.12" }])
      kept()
    })

    it("gives way to a later paste", async () => {
      renderGrid()
      const first = pasteWaiting("Value row 1", "0.12\r\n", A1)
      const second = pasteWaiting("Value row 1", "0.12\r\n", A1.replace("0.12345", "0.12456"))
      await first()
      expect(equipment()[0]).toEqual({ value: "0.12" })
      void second()
      await waitFor(() => expect(equipment()[0]).toEqual({ value: "0.12456" }))
      kept()
    })

    it("leaves another quote opened in the app meanwhile", async () => {
      renderGrid(sheetForm(), true)
      const answer = pasteWaiting("Value row 1", "0.12\r\n", A1)
      act(() => useWorkbenchPreviewStore.getState().open({ equipment: [{ value: "0.12" }] }, null, false))
      await answer()
      expect(useWorkbenchPreviewStore.getState().quote.equipment).toEqual([{ value: "0.12" }])
      kept()
    })
  })

  it("makes no second undo step for figures already right", async () => {
    stubClipboard(async () => [{ types: ["web data/shadow-workbook"], getType: async () => ({ text: async () => copiedWorkbook('<row r="1"><c r="A1"><v>1200</v></c></row>') }) }])
    renderGrid()
    paste(cell("Value row 1"), "1,200\r\n", EXCEL)
    await new Promise((resolve) => setTimeout(resolve, 100))
    expect(equipment()[0]).toEqual({ value: "1,200" })
    expect(undoSteps()).toBe(1)
    expect(toasts()).toEqual([])
  })

  it("does not ask the browser for the clipboard for text from anywhere else", () => {
    const read = vi.fn()
    stubClipboard(read)
    renderGrid()
    paste(cell("Item row 1"), "Crane\t0.12\n", "<table></table>")
    expect(equipment()[0]).toEqual({ item: "Crane", value: "0.12" })
    expect(read).not.toHaveBeenCalled()
    expect(toasts()).toEqual([])
  })
})
