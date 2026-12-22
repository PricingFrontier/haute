/** Values set in a grid's cells as its input tables' rows (`withGridCells`), many at once. */
import { describe, expect, it } from "vitest"
import { inputRowLayout } from "../../utils/sheetRowAlignment"
import type { RowsByTable } from "../../utils/sheetValues"
import { withGridCells, type GridCell } from "../sheet/gridCells"
import { column, indexColumn, table } from "./fixtures"

const numbered = ["a", "b"].map((name) => table(name, { rows: "many", inputs: [indexColumn(), column("amount")] }))
const typed = ["a", "b"].map((name) => table(name, { rows: "many", inputs: [column("site", { index: "typed" }), column("amount")] }))

const set = (inputs: typeof numbered, held: RowsByTable, start: number, cells: GridCell[]) =>
  withGridCells({ inputs, held, layout: inputRowLayout(inputs, held), start }, cells)
const amount = (name: string, row: number, value: string): GridCell => ({ table: name, row, column: "amount", value })
const site = (name: string, row: number, value: string): GridCell => ({ table: name, row, column: "site", value })

describe("withGridCells", () => {
  it("keeps the starting rows of every table, and adds rows to all of them past those held", () => {
    expect(set(numbered, {}, 2, [amount("a", 0, "1")])).toEqual({ a: [{ amount: "1" }, {}], b: [{}, {}] })
    expect(set(numbered, { a: [{ amount: "1" }], b: [{ amount: "9" }] }, 3, [amount("a", 0, "2"), amount("a", 2, "4")])).toEqual({
      a: [{ amount: "2" }, {}, { amount: "4" }],
      b: [{ amount: "9" }, {}, {}],
    })
  })

  it("puts a value on the row it was set on in a numbered table shorter than the one beside it", () => {
    const held = { a: [{ amount: "1" }, { amount: "2" }, { amount: "3" }], b: [{ amount: "9" }] }
    expect(set(numbered, held, 3, [amount("b", 2, "7")])).toEqual({ b: [{ amount: "9" }, {}, { amount: "7" }] })
  })

  it("adds a record for each row a typed table lacks, by the row's index", () => {
    const held = { a: [{ site: "A" }, { site: "B" }, { site: "C" }], b: [{ site: "B", amount: "9" }] }
    expect(set(typed, held, 3, [amount("b", 0, "1"), amount("b", 1, "2"), amount("b", 2, "3")])).toEqual({
      b: [{ site: "B", amount: "2" }, { amount: "1", site: "A" }, { amount: "3", site: "C" }],
    })
  })

  it("gives rows added with a typed index that index in each table given a value, so they line up", () => {
    const held = { a: [{ site: "A" }], b: [{ site: "A" }] }
    const rows = set(typed, held, 1, [site("a", 1, "B"), amount("b", 1, "5"), site("a", 2, "C")])
    expect(rows).toEqual({ a: [{ site: "A" }, { site: "B" }, { site: "C" }], b: [{ site: "A" }, { amount: "5", site: "B" }] })
    expect(inputRowLayout(typed, rows).count).toBe(3)
  })

  it("sets as many cells as a paste of the most rows holds", () => {
    const wide = [table("a", { rows: "many", inputs: [indexColumn(), ...Array.from({ length: 20 }, (_, at) => column(`c${at}`))] })]
    const cells = Array.from({ length: 200_000 }, (_, at): GridCell => ({ table: "a", row: Math.floor(at / 20), column: `c${at % 20}`, value: String(at) }))
    const { a } = set(wide, {}, 3, cells)
    expect([a.length, a[9_999].c19]).toEqual([10_000, "199999"])
  })
})
