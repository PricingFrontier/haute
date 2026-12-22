/** A spreadsheet's text read as a column holds a value (specs/workbench, A range pasted), and copied cells split. */
import { describe, expect, it } from "vitest"
import { pastedCells } from "../../panels/editors/shared/tableClipboard"
import { dayOrder, isRange, leftOutText, pastedValue } from "../sheet/gridPaste"
import { column } from "./fixtures"

const UK = dayOrder("en-GB")
const US = dayOrder("en-US")

describe("pastedValue", () => {
  it.each([
    [" 1,200 ", "1,200"],
    ["£1,200.50", "£1,200.50"],
    ["(1,200)", "-1,200"],
    ["£(1,200)", "-£1,200"],
    ["(£1,200)", "-£1,200"],
    ["12.5%", "0.125"],
    ["1.1%", "0.011"],
    ["(5%)", "-0.05"],
    ["1,5", "1,5"],
    ["(see note)", "(see note)"],
    ["n/a%", "n/a%"],
    ["", ""],
  ])("reads the number %j as %j", (pasted, value) => {
    expect(pastedValue(column("rate", { type: "float" }), pasted, UK)).toBe(value)
  })

  it.each([
    ["2026-12-22", UK, "2026-12-22"],
    ["03/04/2026", UK, "2026-04-03"],
    ["03/04/2026", US, "2026-03-04"],
    ["3/4/26", UK, "2026-04-03"],
    ["22/12/2026 00:00", UK, "2026-12-22"],
    ["12/22/2026 1:30 PM", US, "2026-12-22"],
    ["22-Dec-26", US, "2026-12-22"],
    ["22 December 2026", US, "2026-12-22"],
    ["Tuesday, December 22, 2026", UK, "2026-12-22"],
    ["22/12/2026", US, "22/12/2026"],
    ["31/02/2026", UK, "31/02/2026"],
    ["22-Foo-26", UK, "22-Foo-26"],
    ["TBC", UK, "TBC"],
  ])("reads the date %j in the order %j as %j", (pasted, order, value) => {
    expect(pastedValue(column("inception", { type: "date" }), pasted, order)).toBe(value)
  })

  it.each([["TRUE", true], ["yes", true], ["1", true], ["FALSE", false], ["No", false], ["0", false], ["", false], ["maybe", "maybe"]])("reads the tick %j as %j", (pasted, value) => {
    expect(pastedValue(column("cover", { type: "bool" }), pasted, UK)).toBe(value)
  })

  it("reads an allowed value by its text, its case, its format or its number, and keeps any other text", () => {
    const state = column("state", { options: ["CA", "NY"] })
    expect(["NY", "ny", "Ohio"].map((text) => pastedValue(state, text, UK))).toEqual(["NY", "NY", "Ohio"])
    // Two alike but for their case: neither is guessed.
    expect(pastedValue(column("code", { options: ["ab", "AB"] }), "Ab", UK)).toBe("Ab")
    const limit = column("limit", { type: "float", options: ["1000000", "0.05"], number_format: "currency_gbp", decimal_places: 0 })
    expect(["£1,000,000", "1,000,000", "5%"].map((text) => pastedValue(limit, text, UK))).toEqual(["1000000", "1000000", "0.05"])
  })

  it("puts a cell's own line breaks on one line", () => {
    expect(pastedValue(column("item"), "Tower\ncrane", UK)).toBe("Tower crane")
  })
})

describe("copied cells", () => {
  it("are a range with a tab or a line break, as even one cell of Excel's is", () => {
    expect(["Crane", "Crane\r\n", "a\tb"].map(isRange)).toEqual([false, true, true])
  })

  it("keep their empty rows, and a quoted cell's own line breaks and quotes", () => {
    expect(pastedCells("a\tb\r\n\t\r\n")).toEqual([["a", "b"], ["", ""]])
    expect(pastedCells('"Tower\n""big"" crane"\t1\r\n"x"\t2\r\n')).toEqual([['Tower\n"big" crane', "1"], ['"x"', "2"]])
  })

  it("say what did not fit", () => {
    expect(leftOutText(0, 0)).toBeNull()
    expect(leftOutText(1, 0)).toBe("Pasted without 1 row that did not fit the table")
    expect(leftOutText(3, 2)).toBe("Pasted without 3 rows and 2 columns that did not fit the table")
  })
})
