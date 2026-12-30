/**
 * The checks a quote must pass to be marked final (specs/workbench), held to the cases the
 * server's checks are held to (`tests/test_workbench_checks.py`), and how the list says one.
 */
import { describe, expect, it } from "vitest"
import type { ChargedAmounts, FormSpec, ShowWhen } from "../../api/types"
import { dayText } from "../isoDate"
import { changePeriod, checkLine, inPeriod, periodText, quoteChecks, type CheckedPrice, type QuoteCheck } from "../quoteChecks"
import { ENTRY_DETAILS, hasInputs, isOutputColumn, transactionType } from "../quoteIdentity"
import { quoteProblems, withPresetRows, type PricedRows, type RowsByTable } from "../sheetValues"
import { columnKey, quotedSchema, sheetVisibility } from "../sheetVisibility"
import { isPricedOn, OVERRIDE_REASON } from "../transactionDetails"
import fixture from "./fixtures/quoteChecks.json"

const form = fixture.form as unknown as FormSpec
const changeForm = fixture.change_form as unknown as FormSpec
const rowsForm = fixture.rows_form as unknown as FormSpec

interface Case {
  name: string
  values: RowsByTable
  tables: Record<string, PricedRows> | null
  /** The rows the quote holds of each table with inputs and outputs, which the server says of it (`tests/test_workbench_checks.py`): none where not given. */
  rows_held?: CheckedPrice["rows_held"]
  expected: QuoteCheck[]
}
/** An MTA or a cancellation, which charges `charged`. */
interface ChangeCase extends Case {
  /** When cover ends on the expiry date, where not as that day ends. */
  cover_ends?: FormSpec["cover_ends"]
  /** The form's sheets, where not its own. */
  pages?: FormSpec["pages"]
  charged: ChargedAmounts | null
}
/** What was priced: nothing, or the tables given, the rows the quote holds, and what it was charged. */
const priced = ({ tables, rows_held = {}, charged = null }: Pick<Case, "tables" | "rows_held"> & { charged?: ChargedAmounts | null }): CheckedPrice | null =>
  tables === null && charged === null ? null : { tables: tables ?? {}, rows_held, charged }

describe("quoteChecks", () => {
  it.each(fixture.cases as unknown as Case[])("$name", ({ expected, ...each }) => {
    expect(quoteChecks(form, each.values, priced(each))).toEqual(expected)
  })

  it.each(fixture.change_cases as unknown as ChangeCase[])("$name", ({ cover_ends = "end_of_day", pages = changeForm.pages, expected, ...each }) => {
    expect(quoteChecks({ ...changeForm, cover_ends, pages }, each.values, priced(each))).toEqual(expected)
  })

  it.each(fixture.rows_cases as unknown as ChangeCase[])("$name", ({ expected, ...each }) => {
    expect(quoteChecks(rowsForm, each.values, priced(each))).toEqual(expected)
  })

  it("asks for what is worked out on a row typed in since the price given, and on one kept for what the store holds of it", () => {
    const [before, after] = fixture.rows_cases as unknown as ChangeCase[]
    const kept = { ...before.values, perils: [...before.values.perils, { peril: "Storm", $kept: '{"note":"On hire"}' }] }

    for (const values of [after.values, kept]) {
      const failing = quoteChecks(rowsForm, values, priced(before)).filter((check) => !check.passed)
      expect(failing.map(({ column, rows }) => [column, rows])).toEqual([["premium", ["Storm"]], ["safe", ["Storm"]]])
    }
  })

  it("asks for what is worked out on a row holding what its sheets show on a quote alone, which an MTA holds, and not on one they hide for what is typed", () => {
    const { pages = [], values } = (fixture.change_cases as unknown as ChangeCase[]).find((each) => each.pages !== undefined)!
    /** The check of a loading worked out on each driver, whose ages show as `when` says. */
    const asked = (when: ShowWhen) => {
      const loaded = structuredClone({ ...changeForm, pages })
      const premium = loaded.schema.tables.find((table) => table.name === "policy")!.outputs[0]
      loaded.schema.tables.find((table) => table.name === "drivers")!.outputs.push({ ...premium, name: "loading", label: "Loading" })
      loaded.pages[0].sections[0].widgets[3].show_when = when
      return quoteChecks(loaded, values, null).find((check) => check.column === "loading")
    }

    expect(asked(pages[0].sections[0].widgets[3].show_when)).toEqual({ kind: "required", table: "drivers", column: "loading", passed: false, rows: ["1"] })
    const uninsured: ShowWhen = { match: "all", conditions: [{ table: "policy", column: "sum_insured", op: "empty", values: [], field: null, days: 0 }] }
    expect(asked(uninsured)).toEqual({ kind: "required", table: "drivers", column: "loading", passed: true, rows: [] })
  })

  it("checks a typed index's rows by the value typed, read as the index's type", () => {
    const typed = structuredClone(form)
    const drivers = typed.schema.tables.find((table) => table.name === "drivers")!
    drivers.inputs.find((column) => column.name === "row_number")!.index = "typed"
    const checks = quoteChecks(typed, { drivers: [{ row_number: "07", name: "Ana" }] }, priced({ tables: { drivers: [{ row_number: 7, loading: 1, licence_ok: false }] } }))
    expect(checks.find((check) => check.column === "licence_ok")).toEqual({ kind: "validation", table: "drivers", column: "licence_ok", passed: false, rows: ["7"] })
    expect(checks.find((check) => check.column === "loading")?.passed).toBe(true)
  })
})

describe("the marks beside the fields", () => {
  const cases = [
    ...(fixture.cases as unknown as Case[]).map((each) => ({ ...each, of: form, charged: null })),
    ...(fixture.rows_cases as unknown as ChangeCase[]).map((each) => ({ ...each, of: rowsForm })),
    ...(fixture.change_cases as unknown as ChangeCase[]).map(({ cover_ends = "end_of_day", pages = changeForm.pages, ...each }) => ({ ...each, of: { ...changeForm, cover_ends, pages } })),
  ]
  /** What an entry is asked for by what it is, which the window made it with and the list say. */
  const asked = new Set<string>([ENTRY_DETAILS.effective_date, ENTRY_DETAILS.rates_basis, ENTRY_DETAILS.cancellation_reason, OVERRIDE_REASON])

  it.each(cases)("are on each value the list says breaks its column's rules, and no other: $name", ({ of, values, ...each }) => {
    const { hidden, leftOut } = sheetVisibility(of, values)
    const type = transactionType(values)
    const failing: Record<string, number> = {}
    for (const check of quoteChecks(of, values, priced(each))) {
      const table = of.schema.tables.find((each) => each.name === check.table)!
      const column = [...table.inputs, ...table.outputs].find((each) => each.name === check.column)!
      if (check.passed || !["required", "range", "allowed"].includes(check.kind) || !hasInputs(table) || isOutputColumn(table, column)) continue
      // A tick box holds no value only where its table's one row holds nothing: there is none to mark.
      if (column.type === "bool" || isPricedOn(table, column.name, type) || (table.name === "transaction_details" && asked.has(column.name) && !column.required && check.kind === "required")) continue
      const key = columnKey(table.name, column.name)
      failing[key] = Math.max(failing[key] ?? 0, table.rows === "one" ? 1 : check.rows.length)
    }
    const marked: Record<string, number> = {}
    for (const cell of Object.keys(quoteProblems(quotedSchema(of.schema, leftOut), withPresetRows(of.schema, values)))) {
      const [table, , column] = cell.split(":")
      const key = columnKey(table, column)
      if (!hidden.has(key)) marked[key] = (marked[key] ?? 0) + 1
    }
    expect(marked).toEqual(failing)
  })
})

describe("quoteChecks on a row the store keeps for columns the form no longer holds", () => {
  it("holds nothing in a tick box, where a row with anything typed holds it unticked", () => {
    const ticked = structuredClone(form)
    const drivers = ticked.schema.tables.find((table) => table.name === "drivers")!
    const name = drivers.inputs.find((column) => column.name === "name")!
    drivers.inputs.push({ ...name, name: "declared", label: "Declared", type: "bool" })
    const required = (rows: RowsByTable) => quoteChecks(ticked, rows, null).find((check) => check.column === "declared")

    expect(required({ drivers: [{ name: "Ana" }, { $kept: '{"licence":"B"}' }] })).toEqual({ kind: "required", table: "drivers", column: "declared", passed: false, rows: ["2"] })
    expect(required({ drivers: [{ name: "Ana" }, {}] })?.passed).toBe(true)
  })
})

describe("checkLine", () => {
  const line = (check: Partial<QuoteCheck>) => checkLine(form, { kind: "required", table: "policy", column: "age", passed: false, rows: [], ...check })

  it("names a check by its table and its column's label and says what it asks", () => {
    expect(line({})).toEqual({ name: "policy · Age", rule: "Needs a value", rows: "" })
    expect(line({ kind: "range" }).rule).toBe("17 to 99")
    expect(line({ kind: "range", column: "excess" }).rule).toBe("At least 0")
    expect(line({ kind: "allowed", column: "region" }).rule).toBe("One of its allowed values")
  })

  it("says a validation's message, and the rows failing a many-row table's check", () => {
    expect(line({ kind: "validation", column: "premium_ok" }).rule).toBe("The premium is below the minimum")
    expect(line({ kind: "validation", table: "drivers", column: "licence_ok", rows: ["2", "3"] })).toEqual({ name: "drivers · Licence check", rule: "", rows: "Rows 2, 3" })
    expect(line({ table: "drivers", column: "name", rows: ["2"] }).rows).toBe("Row 2")
  })

  it("says the days a change can take effect on", () => {
    const period = (first: string | null, last: string | null) => checkLine(changeForm, { kind: "period", table: "transaction_details", column: "effective_date", passed: false, rows: [], period: [first, last] }).rule

    expect(period("2026-08-08", "2026-12-31")).toBe(`${dayText("2026-08-08")} to ${dayText("2026-12-31")}`)
    expect(period("2026-08-08", null)).toBe(`At least ${dayText("2026-08-08")}`)
  })
})

describe("the period a change can take effect in", () => {
  const dates = { inception_date: "2026-01-01", expiry_date: "2026-12-31" }

  it("runs from the policy's inception to the last day it covers", () => {
    expect(changePeriod(changeForm, dates)).toEqual(["2026-01-01", "2026-12-31"])
    expect(changePeriod({ cover_ends: "start_of_day" }, dates)).toEqual(["2026-01-01", "2026-12-30"])
    expect(changePeriod({ cover_ends: "start_of_day" }, { inception_date: " ", expiry_date: "" })).toEqual([null, null])
  })

  it("holds both its days, and no day at all, which Required asks for", () => {
    const period = ["2026-08-08", "2026-12-31"] as const
    expect(["2026-08-07", "2026-08-08", "2026-12-31", "2027-01-01", null].map((day) => inPeriod(day, period))).toEqual([false, true, true, false, true])
    expect(inPeriod("1999-01-01", [null, null])).toBe(true)
    expect(periodText([null, "2026-12-31"])).toBe(`At most ${dayText("2026-12-31")}`)
  })
})
