/**
 * Who fills each column of Haute's own tables, and on which entries (specs/workbench): what is
 * typed on some entries alone, what Haute works out, what a request holds and what an MTA and a
 * cancellation take from the version of the policy each changes.
 */
import { describe, expect, it } from "vitest"
import type { SchemaTable } from "../../api/types"
import { isLockedInput, isUntested, isUntyped, isWorkedOut, requestInputs, takesRule, typedOn } from "../entryTyping"
import { ENTRY_COLUMNS, TRANSACTION_NAME, blankColumn, DEFAULT_REFERENCE, detailsColumns, identityColumns, QUOTE_DETAILS_NAME, type TransactionType } from "../quoteIdentity"
import { withMadeColumns } from "../transactionAmounts"
import examples from "./fixtures/transactionAmounts.json"

const DETAILS: SchemaTable = { name: QUOTE_DETAILS_NAME, rows: "one", inputs: detailsColumns().map(([name, type]) => blankColumn(name, type)), outputs: [] }
const POLICY: SchemaTable = { name: "policy", rows: "one", inputs: ["state", "expiry_date", "effective_date"].map((name) => blankColumn(name, "str")), outputs: [] }
const AMOUNTS: SchemaTable = withMadeColumns({
  name: TRANSACTION_NAME,
  rows: "one",
  inputs: [
    ...[...identityColumns(DEFAULT_REFERENCE), ...ENTRY_COLUMNS].map(([name, type]) => blankColumn(name, type)),
    { ...blankColumn("fee", "float"), charge: { charged: "once", on: ["new", "mta", "cancellation"], in_total: true } },
    { ...blankColumn("survey_fee", "float"), charge: { charged: "once", on: ["new"], in_total: true } },
  ],
  outputs: [{ ...blankColumn("full_term_premium", "float"), charge: { charged: "term", on: [], in_total: true } }],
})
const ENTRIES: readonly TransactionType[] = ["new", "mta", "cancellation"]
const held = (table: SchemaTable, test: (name: string) => boolean) => table.inputs.map((column) => column.name).filter(test)

describe("typedOn", () => {
  it("says the entries a column of Haute's that says what an entry is or charges is typed on, and nothing of any other", () => {
    for (const [name] of ENTRY_COLUMNS) expect([name, typedOn(AMOUNTS, name)]).toEqual([name, examples.table.typed_on[name]])
    for (const [name, entries] of Object.entries(examples.quote_details.typed_on)) expect([name, typedOn(DETAILS, name)]).toEqual([name, entries])
    expect(typedOn(POLICY, "effective_date")).toBeNull()
    expect(typedOn(AMOUNTS, "premium_override")).toEqual(["mta", "cancellation"])
  })

  it("leaves a column empty on an entry it is not typed on, but none a pipeline or Haute fills", () => {
    const untyped = (type: TransactionType) => held(AMOUNTS, (name) => isUntyped(AMOUNTS, name, type))
    expect(untyped("new")).toEqual(["effective_date", "rates_basis", "cancelled_from_inception", "cancellation_reason", "fee", "premium_override", "fee_override", "survey_fee_override", "refund_fees", "override_reason"])
    expect(untyped("mta")).toEqual(["cancelled_from_inception", "cancellation_reason", "survey_fee", "fee_override", "refund_fees"])
    expect(untyped("cancellation")).toEqual(["rates_basis", "survey_fee"])
    expect(ENTRIES.map((type) => isUntyped(AMOUNTS, "full_term_premium", type))).toEqual([false, false, false])
  })
})

describe("isLockedInput", () => {
  const locked = (table: SchemaTable, type: TransactionType, names: readonly string[]) => names.filter((name) => isLockedInput(table, { name }, type))
  const details = ["quote_name", "insured", "broker", "inception_date", "expiry_date", "is_renewal"]
  const entry = ["effective_date", "rates_basis", "cancellation_reason", "cancelled_from_inception"]

  it("locks a policy's name and dates on an MTA, and everything but what says it is one on a cancellation", () => {
    // What says what a change is is typed on one alone.
    expect(ENTRIES.map((type) => locked(AMOUNTS, type, entry))).toEqual([entry, ["cancellation_reason", "cancelled_from_inception"], ["rates_basis"]])
    expect(ENTRIES.map((type) => locked(DETAILS, type, details))).toEqual([[], ["quote_name", "inception_date", "expiry_date"], details])
  })

  it("locks a pricing table's inputs on a cancellation alone, whatever they are named", () => {
    expect(ENTRIES.map((type) => held(POLICY, (name) => isLockedInput(POLICY, { name }, type)))).toEqual([[], [], ["state", "expiry_date", "effective_date"]])
  })

  it("leaves what an entry is and charges to be typed on that entry, and what Haute works out on none", () => {
    const typed = (type: TransactionType) => held(AMOUNTS, (name) => typedOn(AMOUNTS, name) !== null && !isLockedInput(AMOUNTS, { name }, type))
    expect(typed("new")).toEqual(["survey_fee"])
    expect(typed("mta")).toEqual(["effective_date", "rates_basis", "fee", "premium_override", "survey_fee_override", "override_reason"])
    expect(typed("cancellation")).toEqual(["effective_date", "cancelled_from_inception", "cancellation_reason", "fee", "premium_override", "fee_override", "survey_fee_override", "refund_fees", "override_reason"])
  })
})

describe("what Haute fills and makes", () => {
  it("is worked out in both its tables, held by no request, and tested by no condition", () => {
    expect(held(DETAILS, (name) => isWorkedOut(DETAILS, { name }))).toEqual(["validation_passed"])
    expect(held(AMOUNTS, (name) => isWorkedOut(AMOUNTS, { name }))).toEqual(["premium_charged", "fee_charged", "survey_fee_charged", "total_charged"])
    expect(requestInputs(AMOUNTS).map((column) => column.name)).toEqual([
      "quote_reference",
      "quote_option",
      ...ENTRY_COLUMNS.map(([name]) => name),
      "fee",
      "survey_fee",
      "premium_override",
      "fee_override",
      "survey_fee_override",
      "refund_fees",
      "override_reason",
    ])
    expect(requestInputs(DETAILS).map((column) => column.name)).not.toContain("validation_passed")
    expect(requestInputs(POLICY)).toBe(POLICY.inputs)
    // What an entry is and the project's fields are tested; the fee, which the pipeline fills on
    // a new quote, and the columns Haute makes are not.
    expect(held(AMOUNTS, (name) => !isUntested(AMOUNTS, { name }))).toEqual(["quote_reference", "quote_option", ...ENTRY_COLUMNS.map(([name]) => name), "survey_fee"])
  })
})

describe("takesRule", () => {
  it("gives a typed amount every rule but allowed values, and one the pipeline fills none", () => {
    const rules = ["required", "min", "max", "options", "options_source", "default_value"] as const
    const taken = (name: string) => rules.filter((rule) => takesRule(AMOUNTS, { name }, rule))
    expect(taken("fee")).toEqual(["required", "min", "max", "default_value"])
    expect(taken("full_term_premium")).toEqual([])
  })
})
