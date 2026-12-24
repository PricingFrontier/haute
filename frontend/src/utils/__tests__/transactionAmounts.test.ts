/**
 * Haute's table of what each entry of the quotes charges (specs/workbench): the columns it
 * makes for each field, how each is filled and on which entries it is typed, the names a field
 * cannot take and how one can be charged, on the examples the server is held to as well
 * (tests/test_workbench_amounts.py).
 */
import { describe, expect, it } from "vitest"
import type { SchemaColumn, SchemaTable } from "../../api/types"
import { ENTRY_COLUMNS, TRANSACTION_NAME, blankColumn, DEFAULT_REFERENCE, identityColumns, isEntryDetail } from "../quoteIdentity"
import {
  amountFields,
  amountKind,
  amountTypedOn,
  type Charge,
  fieldNameProblem,
  isAmounts,
  isMadeColumn,
  isStandardField,
  madeFor,
  newCharge,
  onceOn,
  roundedAmount,
  takesCharge,
  withMadeColumns,
} from "../transactionAmounts"
import examples from "./fixtures/transactionAmounts.json"

const amount = (name: string, charge: Partial<Charge>, overrides: Partial<SchemaColumn> = {}): SchemaColumn => ({
  ...blankColumn(name, "float"),
  charge: { charged: "once", on: [], in_total: true, ...charge },
  ...overrides,
})

/** A form's table as the server gives it, its own fields first and `inputs` and `outputs` the project's. */
const amounts = (inputs: SchemaColumn[] = [], outputs: SchemaColumn[] = [], premium: Partial<SchemaColumn> = {}): SchemaTable =>
  withMadeColumns({
    name: TRANSACTION_NAME,
    rows: "one",
    inputs: [...[...identityColumns(DEFAULT_REFERENCE), ...ENTRY_COLUMNS].map(([name, type]) => blankColumn(name, type)), amount("mta_fee", { on: ["mta"] }), amount("cancellation_fee", { on: ["cancellation"] }), ...inputs],
    outputs: [amount("premium", { charged: "term" }, premium), amount("policy_fee", { on: ["new"] }), ...outputs],
  })

const given = amounts(
  [amount("inspection_fee", { on: ["new", "mta"] }), amount("short_notice_fee", { on: ["cancellation"] })],
  [amount("levy", { charged: "term" }), amount("commission", { charged: "term", in_total: false }), amount("option", { on: ["mta"] })],
  { decimal_places: 0, number_format: "currency_gbp" },
)
const names = (columns: readonly SchemaColumn[]) => columns.map((column) => column.name)
const held = (table: SchemaTable, name: string) => [...table.inputs, ...table.outputs].find((column) => column.name === name)

describe("the columns of transaction_details", () => {
  it("are what an entry is, the fields, the project's after Haute's, then the columns Haute makes for them", () => {
    expect(examples.table.inputs.slice(0, 6)).toEqual(ENTRY_COLUMNS.map(([name]) => name))
    expect(names(given.inputs)).toEqual(["quote_reference", "quote_option", ...examples.table.inputs])
    expect(names(given.outputs)).toEqual(examples.table.outputs)
    expect(names(amountFields(given))).toEqual([...examples.table.inputs.slice(6, 10), ...examples.table.outputs])
    expect(madeFor("levy")).toEqual(["levy_override", "levy_charged"])
  })

  it("round to one number of places, premium's, and each shows as its field does", () => {
    const shown = [...given.inputs, ...given.outputs].filter((column) => column.type === "float")
    expect(new Set(shown.map((column) => column.decimal_places))).toEqual(new Set([examples.table.decimal_places]))
    for (const [name, format] of Object.entries(examples.table.shown_as)) expect(held(given, name)?.number_format).toBe(format)
    expect(held(amounts(), "total_charged")?.decimal_places).toBe(2)
  })

  it("are made again from the fields as they are, once however often they are made", () => {
    expect(withMadeColumns(given)).toEqual(given)
    const renamed = withMadeColumns({ ...given, outputs: given.outputs.map((column) => (column.name === "levy" ? { ...column, name: "duty" } : column)) })
    expect([held(renamed, "levy_charged"), held(renamed, "duty_charged")?.charge]).toEqual([undefined, null])
  })

  it("head the premium with Haute's label until it has one", () => {
    expect(held(amounts(), "premium")?.label).toBe("Full-term premium")
    expect(held(amounts([], [], { label: "Annual premium" }), "premium")?.label).toBe("Annual premium")
  })

  it("are filled by the underwriter, the pipeline or Haute, each typed on its own entries", () => {
    for (const [name, kind] of Object.entries(examples.table.kinds)) expect([name, amountKind(given, name)]).toEqual([name, kind])
    // What an entry is is no amount (`typedOn` says who types that).
    for (const [name, entries] of Object.entries(examples.table.typed_on)) expect([name, amountTypedOn(given, name)]).toEqual([name, isEntryDetail(name) ? null : entries])
  })

  it("are Haute's where it makes them, and its own four fields", () => {
    expect(names(given.inputs.filter((column) => isMadeColumn(given, column)))).toEqual(examples.table.inputs.slice(10))
    expect([...given.inputs, ...given.outputs].filter((column) => isStandardField(given, column.name)).map((column) => column.name)).toEqual([
      "mta_fee",
      "cancellation_fee",
      "premium",
      "policy_fee",
    ])
    // A project's own table may hold columns of these names: they are its own.
    const other = { ...given, name: "premiums" }
    expect([isAmounts(other), isStandardField(other, "premium"), isMadeColumn(other, { name: "premium_charged" })]).toEqual([false, false, false])
  })
})

describe("a field's name", () => {
  it("is none the table has or Haute makes, whatever its case, and leaves room for Haute's", () => {
    for (const { name, beside, taken } of examples.names) {
      const table = amounts([], beside.map((other) => amount(other, { charged: "term" })))
      expect([name, beside, fieldNameProblem(table, name, DEFAULT_REFERENCE)]).toEqual([name, beside, taken])
    }
  })

  it("is refused under the form's own name for the quote's reference", () => {
    expect(fieldNameProblem(amounts(), "policy_number", "policy_number")).toBe("transaction_details already has a column named policy_number")
    expect(fieldNameProblem(amounts(), "policy_number", DEFAULT_REFERENCE)).toBeNull()
  })

  it("may change its case, and take the name of a column made for it", () => {
    const table = amounts([], [amount("levy", { charged: "term" })])
    expect(fieldNameProblem(table, "Levy", DEFAULT_REFERENCE, "levy")).toBeNull()
    expect(fieldNameProblem(table, "levy_charged", DEFAULT_REFERENCE, "levy")).toBeNull()
    expect(fieldNameProblem(table, "Levy", DEFAULT_REFERENCE)).not.toBeNull()
  })
})

describe("an amount", () => {
  it.each(examples.rounded)("is rounded by the number it is written as, half away from zero: $value to $places", ({ value, places, is }) => {
    expect(roundedAmount(value, places)).toBe(is)
  })
})

describe("how a field is charged", () => {
  it("is what the server takes of an output and of an input", () => {
    for (const { charge, output, problem } of examples.charges) {
      const { charged, on = [], in_total = true } = charge as Partial<Charge>
      // The server puts the entries in order as it reads them, and the view offers them in it.
      const ordered = (["new", "mta", "cancellation"] as const).filter((kind) => on.includes(kind))
      expect([charge, takesCharge(output ? "outputs" : "inputs", { charged: charged ?? "term", on: ordered, in_total })]).toEqual([charge, problem === null])
    }
  })

  it("starts as one its block takes, and is offered nothing it does not", () => {
    for (const block of ["inputs", "outputs"] as const) {
      expect(takesCharge(block, newCharge(block))).toBe(true)
      for (const on of onceOn(block)) expect(takesCharge(block, { charged: "once", on: [...on], in_total: true })).toBe(true)
    }
  })
})
