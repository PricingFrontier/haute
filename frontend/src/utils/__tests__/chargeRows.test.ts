/**
 * Which lines the charge panel shows of `transaction_amounts`, and which boxes each has
 * (specs/workbench). Every amount Haute cannot work out needs a box to type it in: the entry
 * cannot be actioned until each of them holds one.
 */
import { describe, expect, it } from "vitest"
import type { SampleRow } from "../workbenchForm"
import type { PolicyChange } from "../policyChange"
import { amountColumn, amountsTable } from "../../workbench/__tests__/fixtures"
import { chargeRows, turned, turnedText, type ChargeLine, type ChargeRow } from "../chargeRows"

/** A policy also charged a levy outside the total, a survey fee on new quotes and a visit fee on MTAs. */
const table = amountsTable({
  inputs: [amountColumn("survey_fee", { on: ["new"] }), amountColumn("visit_fee", { on: ["mta"] })],
  outputs: [amountColumn("levy", { charged: "term", in_total: false })],
})

const line = (field: string, given: Partial<ChargeLine> = {}): ChargeLine => ({
  field, before: 0, after: null, worked_out: 0, why: null, override: null, charged: 0, in_total: true, ...given,
})
/** The rows of a `change` whose lines are `lines`, each as its name and its boxes. */
function rows(change: PolicyChange, lines: ChargeLine[] | null, typed: SampleRow = {}, added: string[] = []) {
  const charge = lines === null ? null : ({ lines } as unknown as Parameters<typeof chargeRows>[2])
  const { counted, outside, more } = chargeRows(table, change, charge, typed, new Set(added))
  const said = ({ field, own, over }: ChargeRow) => [field.name, ...(own ? ["own"] : []), ...(over ? ["override"] : [])].join(" ")
  return { counted: counted.map(said), outside: outside.map(said), more: more.map((field) => field.name) }
}
const FIELDS = ["premium", "levy", "policy_fee", "mta_fee", "cancellation_fee", "survey_fee", "visit_fee"]
const every = (given: Partial<ChargeLine>) => FIELDS.map((field) => line(field, field === "cancellation_fee" ? {} : given))

describe("an MTA's lines", () => {
  const usual = { counted: ["premium override", "mta_fee own", "visit_fee own"], outside: ["levy override"], more: ["survey_fee", "policy_fee"] }

  it("are the fields over the term and those charged on it, the others added when asked for", () => {
    expect(rows("mta", null)).toEqual(usual)
    expect(rows("mta", every({ before: null }))).toEqual(usual)
    expect(rows("mta", null, {}, ["policy_fee"])).toEqual({ ...usual, counted: [...usual.counted, "policy_fee override"], more: ["survey_fee"] })
  })

  it("keep one with an amount typed over it", () => {
    expect(rows("mta", null, { survey_fee_override: "-20" }).counted).toContain("survey_fee override")
    expect(rows("mta", null, { survey_fee_override: " " })).toEqual(usual)
  })
})

describe("a cancellation's lines", () => {
  it("are the fields over the term, its own fee and each fee the term was charged", () => {
    expect(rows("cancellation", every({}))).toEqual({ counted: ["premium override", "cancellation_fee own"], outside: ["levy override"], more: [] })
    expect(rows("cancellation", [...every({}).filter(({ field }) => field !== "survey_fee"), line("survey_fee", { before: 20 })]).counted).toContain("survey_fee override")
  })

  it("have a refund beside the fee's own box once the term was charged that fee", () => {
    expect(rows("cancellation", [line("cancellation_fee", { before: 25 })]).counted).toEqual(["premium override", "cancellation_fee own override"])
    expect(rows("cancellation", [line("cancellation_fee", { before: null })]).counted).toEqual(["premium override", "cancellation_fee own"])
  })

  it.each([
    ["of an entry that holds no amounts", { before: null }],
    ["of a term charged on fields that have changed since", { before: 0 }],
  ])("have a box for every refund that could not be worked out, %s", (_, given) => {
    const { counted, outside } = rows("cancellation", every({ ...given, worked_out: null, charged: null, why: "type each refund" }))
    expect([...counted, ...outside].filter((row) => row.endsWith("override")).map((row) => row.split(" ")[0]).sort()).toEqual(FIELDS.filter((field) => field !== "cancellation_fee").sort())
  })
})

it("says a refund for the charge it is stored as, and back", () => {
  expect([turned(-12.5), turned(12.5), turned(0), turned(null)]).toEqual([12.5, -12.5, 0, null])
  expect(["1,300.50", "-20", "0", "", "abc", "1.300,50"].map(turnedText)).toEqual(["-1300.5", "20", "0", "", "abc", "1.300,50"])
})
