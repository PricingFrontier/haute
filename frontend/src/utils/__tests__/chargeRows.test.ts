/** The lines the charge panel shows of an MTA and of a cancellation (specs/workbench), and a refund said for the charge it is stored as. */
import { describe, expect, it } from "vitest"
import type { EntryCharge } from "../../api/types"
import { charging } from "../../app/__tests__/fixtures"
import { chargeRows, turned, turnedText, type ChargeRow } from "../chargeRows"

const NOTHING = { before: null, after: null, worked_out: null, why: null, charged: null }

describe("an MTA's lines", () => {
  /** The example of the specification: a crane from 1 September, then a higher limit from 1 June. */
  const term: EntryCharge["term"] = [
    { option: 1, from: "2027-01-01", full_term_before: null, full_term_after: 10000, premium_charged: 10000, fee_charged: 40 },
    { option: 2, from: "2027-09-01", full_term_before: 10000, full_term_after: 15000, premium_charged: 1671.23, fee_charged: 0 },
  ]
  const byDate: EntryCharge["by_date"] = [
    { option: 1, from: "2027-01-01", before: null, after: 10000, charged: 0, total: 10000 },
    { option: null, from: "2027-06-01", before: 10000, after: 11000, charged: 586.3, total: 586.3 },
    { option: 2, from: "2027-09-01", before: 11000, after: 16500, charged: 167.13, total: 1838.36 },
  ]
  const charge = charging(753.43, "mta", { term, by_date: byDate, fee: { ...NOTHING, after: 25, worked_out: 25, charged: 25 } })
  const line = (rows: ChargeRow[], of: ChargeRow["of"]) => rows.find((row) => row.of === of)
  const NONE = [undefined, undefined]

  it("are the term in the order of its dates, what that comes to, less what was charged so far, and its fee", () => {
    const rows = chargeRows("mta", charge)

    expect(rows).toEqual([
      { of: { entry: "quote", from: "2027-01-01" }, held: [undefined, 10000], comes: 10000, why: null },
      { of: { entry: null, from: "2027-06-01" }, held: [10000, 11000], comes: 586.3, why: null },
      { of: { entry: 2, from: "2027-09-01" }, held: [11000, 16500], comes: 1838.36, why: null },
      { of: "to-be-charged", held: NONE, comes: expect.closeTo(12424.66, 6), why: null },
      { of: "so-far", held: NONE, comes: 11671.23, why: null },
      { of: "premium", held: NONE, comes: 753.43, why: null },
      { of: "fee", held: NONE, comes: 25, why: null, soFar: 40 },
    ])
    const entries = rows.filter(({ of }) => typeof of !== "string").reduce((sum, { comes }) => sum + (comes ?? 0), 0)
    expect(entries).toBeCloseTo(line(rows, "to-be-charged")?.comes ?? 0, 6)
  })

  it("charge no fee while none is typed, and hold nothing before anything is worked out", () => {
    expect(line(chargeRows("mta", { ...charge, fee: { ...NOTHING, worked_out: 0, charged: 0 } }), "fee")?.comes).toBe(0)
    expect(chargeRows("mta", null)).toEqual(["to-be-charged", "so-far", "premium", "fee"].map((of) => ({ of, held: NONE, comes: null, why: null })))
  })

  it("do not say what was charged so far, nor the total, while that of any entry of the term is not known", () => {
    const rows = chargeRows("mta", { ...charge, term: [term[0], { ...term[1], premium_charged: null, fee_charged: null }] })
    expect([line(rows, "to-be-charged")?.comes, line(rows, "so-far")?.comes, line(rows, "premium")?.comes]).toEqual([null, null, 753.43])
    expect(line(rows, "fee")).not.toHaveProperty("soFar")
  })

  it("say why the premium could not be worked out, until it is typed over", () => {
    const unknown = { ...charge, premium: { ...NOTHING, after: 1200, why: "ABC-1/1 has no premium kept" } }
    const rows = chargeRows("mta", unknown)
    expect(line(rows, "premium")).toMatchObject({ comes: null, why: "ABC-1/1 has no premium kept" })
    expect(line(rows, "to-be-charged")?.comes).toBeNull()
    expect(line(chargeRows("mta", { ...unknown, premium_override: 60, premium: { ...unknown.premium, charged: 60 } }), "premium")).toMatchObject({ comes: 60, why: null })
  })
})

describe("a cancellation's lines", () => {
  const charge = charging(-504.11, "cancellation", { premium: { ...NOTHING, before: 1000, worked_out: -504.11, charged: -504.11 }, fee: { ...NOTHING, before: 40, after: 50, worked_out: -40, charged: 10 } })

  it("are what goes back of the premium, its own fee off it, and what goes back of the fees", () => {
    expect(chargeRows("cancellation", charge)).toEqual([
      { of: "premium", held: [1000], comes: 504.11, why: null },
      { of: "fee", held: [undefined], comes: -50, why: null },
      { of: "fee-refunded", held: [40], comes: 40, why: null },
    ])
  })

  it("give back no fees where the term was charged none", () => {
    expect(chargeRows("cancellation", { ...charge, fee: { ...NOTHING, before: 0, worked_out: 0, charged: 0 } }).map(({ of }) => of)).toEqual(["premium", "fee"])
    expect(chargeRows("cancellation", null).map(({ of }) => of)).toEqual(["premium", "fee"])
  })

  it("say why the fees could not be worked out on the line of what goes back", () => {
    const rows = chargeRows("cancellation", { ...charge, fee: { ...NOTHING, after: 50, why: "ABC-1/1 holds no amounts" } })
    expect(rows.slice(1)).toEqual([
      { of: "fee", held: [undefined], comes: -50, why: null },
      { of: "fee-refunded", held: [null], comes: null, why: "ABC-1/1 holds no amounts" },
    ])
  })
})

it("says a refund for the charge it is stored as, and back", () => {
  expect([turned(-12.5), turned(12.5), turned(0), turned(null)]).toEqual([12.5, -12.5, 0, null])
  expect(["1,300.50", "-20", "0", "", "abc", "1.300,50"].map(turnedText)).toEqual(["-1300.5", "20", "0", "", "abc", "1.300,50"])
})
