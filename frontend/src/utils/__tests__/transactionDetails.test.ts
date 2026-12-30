/**
 * The columns of `transaction_details` that hold what each entry of the quotes charges
 * (specs/workbench): the same in every form, whatever the project adds beside them, how each is
 * filled and on which entries it is typed, and how their numbers show, on the examples the
 * server is held to as well (tests/test_workbench_transaction.py).
 */
import { describe, expect, it } from "vitest"
import type { SchemaColumn, SchemaTable } from "../../api/types"
import { column, transactionTable } from "../../workbench/__tests__/fixtures"
import { typedOn } from "../entryTyping"
import { isEntryDetail, tableColumns } from "../quoteIdentity"
import { chargeTypedOn, hauteColumnTakes, isChargeColumn, isChargeWorkedOut, isHauteColumn, isMoney, isPricedOn, isTransaction, roundedAmount, withAmountsShown } from "../transactionDetails"
import examples from "./fixtures/transactionDetails.json"

const { given } = examples.table
const settings = (name: string) => [...given.inputs, ...given.outputs].find((set) => set.name === name) ?? {}
/** The examples' table as the server gives it: Haute's columns as the project set them, its own after. */
const table: SchemaTable = (() => {
  const own = (block: "inputs" | "outputs") => given[block].filter((set) => examples.table.own.includes(set.name)).map((set) => column(set.name, set as Partial<SchemaColumn>))
  const made = transactionTable({ inputs: own("inputs"), outputs: own("outputs") })
  const set = (each: SchemaColumn): SchemaColumn => ({ ...each, ...settings(each.name) })
  return withAmountsShown({ ...made, inputs: made.inputs.map(set), outputs: made.outputs.map(set) })
})()
const names = (columns: readonly SchemaColumn[]) => columns.map((each) => each.name)
const held = (name: string) => tableColumns(table).find((each) => each.name === name)

describe("the columns of transaction_details", () => {
  it("are Haute's, the same in every form, then the project's own", () => {
    expect(names(table.inputs)).toEqual(["quote_reference", "quote_option", ...examples.table.inputs])
    expect(names(table.outputs)).toEqual(examples.table.outputs)
    const own = tableColumns(table).filter((each) => !isHauteColumn(table, each.name)).map((each) => each.name)
    expect(own).toEqual(["quote_reference", "quote_option", ...examples.table.own])
    expect(own.filter((name) => isChargeColumn(table, name) || isMoney(table, name))).toEqual([])
  })

  it("are worked out by Haute in the three that say what the entry charges", () => {
    expect(names(tableColumns(table).filter((each) => isChargeWorkedOut(table, each.name)))).toEqual(examples.table.worked_out)
  })

  it("show every amount as the premium shows, and the project's own as each is set", () => {
    for (const [name, shown] of Object.entries(examples.table.shown_as)) {
      expect([name, held(name)?.number_format, held(name)?.decimal_places]).toEqual([name, shown.number_format, shown.decimal_places])
    }
  })

  it("head the premium with Haute's label until it has one", () => {
    const labelled = (label: string) => withAmountsShown({ ...table, outputs: table.outputs.map((each) => ({ ...each, label: each.name === "full_term_premium" ? label : each.label })) }).outputs[0].label
    expect([labelled(""), labelled("Annual premium")]).toEqual(["Full-term premium", "Annual premium"])
  })

  it("are typed on their own entries", () => {
    for (const [name, entries] of Object.entries(examples.table.typed_on)) {
      expect([name, typedOn(table, name)]).toEqual([name, entries])
      // What an entry is is no amount.
      if (!isEntryDetail(name)) expect([name, chargeTypedOn(table, name)]).toEqual([name, entries])
    }
  })

  it("are filled by the pipeline in the premium but on a cancellation, and in the fee on a new quote", () => {
    const priced = (["quote", "mta", "cancellation"] as const).map((type) => names(tableColumns(table).filter((each) => isPricedOn(table, each.name, type))))
    expect(priced).toEqual([["fee", "full_term_premium"], ["full_term_premium"], []])
  })

  it("are a project's own where another table holds columns of their names", () => {
    const other = { ...table, name: "premiums" }
    expect([isTransaction(other), isHauteColumn(other, "full_term_premium"), isMoney(other, "fee"), isPricedOn(other, "fee", "quote"), chargeTypedOn(other, "fee")]).toEqual([false, false, false, false, null])
  })
})

describe("what the project sets on a column of Haute's", () => {
  it("is its words, the fee's rules and the premium's format, never what it is", () => {
    const takes = (name: string, patch: Partial<SchemaColumn>) => hauteColumnTakes(table, name, patch)
    for (const name of ["effective_date", "full_term_premium", "fee", "premium_charged"]) {
      expect([name, takes(name, { label: "x", help: "y", group: "z" })]).toEqual([name, true])
      expect([name, takes(name, { name: "x" }), takes(name, { type: "str" })]).toEqual([name, false, false])
    }
    expect([takes("full_term_premium", { decimal_places: 0 }), takes("full_term_premium", { decimal_places: null })]).toEqual([true, false])
    expect([takes("fee", { decimal_places: 0 }), takes("total_charged", { number_format: "currency_gbp" }), takes("premium_override", { use_grouping: false })]).toEqual([false, false, false])
    expect([takes("fee", { cancellation_default: "50" }), takes("premium_override", { cancellation_default: "50" })]).toEqual([true, false])
  })
})

describe("an amount", () => {
  it.each(examples.rounded)("is rounded by the number it is written as, half away from zero: $value to $places", ({ value, places, is }) => {
    expect(roundedAmount(value, places)).toBe(is)
  })
})
