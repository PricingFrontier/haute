/** The lines the charge panel shows of an MTA and of a cancellation (specs/workbench), and a refund said for the charge it is stored as. */
import { describe, expect, it } from "vitest"
import type { EntryCharge } from "../../api/types"
import { charging } from "../../app/__tests__/fixtures"
import { chargeRows, turned, turnedText } from "../chargeRows"

const NOTHING = { before: null, after: null, worked_out: null, why: null, charged: null }

describe("an MTA's lines", () => {
  const term: EntryCharge["term"] = [
    { option: 1, from: "2026-01-01", premium_charged: 950, fee_charged: 40 },
    { option: 2, from: "2026-03-01", premium_charged: 30, fee_charged: 0 },
  ]
  const charge = charging(100, "mta", { term, premium: { ...NOTHING, before: 1000, after: 1200, worked_out: 100, charged: 100 }, fee: { ...NOTHING, after: 25, worked_out: 25, charged: 25 } })

  it("are its premium by what the term was charged so far and the full term before and after it, and its fee", () => {
    expect(chargeRows("mta", charge)).toEqual([
      { of: "premium", held: [980, 1000, 1200], comes: 100, why: null },
      { of: "fee", held: [40, undefined, undefined], comes: 25, why: null },
    ])
  })

  it("charge no fee while none is typed, and hold nothing before anything is worked out", () => {
    expect(chargeRows("mta", { ...charge, fee: { ...NOTHING, worked_out: 0, charged: 0 } })[1].comes).toBe(0)
    expect(chargeRows("mta", null).map(({ held, comes }) => [...held, comes])).toEqual([[null, null, null, null], [null, undefined, undefined, null]])
  })

  it("do not say what was charged so far while that of any entry of the term is not known", () => {
    const unknown = { ...charge, term: [term[0], { ...term[1], premium_charged: null, fee_charged: null }] }
    expect(chargeRows("mta", unknown).map(({ held }) => held[0])).toEqual([null, null])
  })

  it("say why the premium could not be worked out, until it is typed over", () => {
    const unknown = { ...charge, premium: { ...NOTHING, after: 1200, why: "ABC-1/1 has no premium kept" } }
    expect(chargeRows("mta", unknown)[0]).toMatchObject({ comes: null, why: "ABC-1/1 has no premium kept" })
    expect(chargeRows("mta", { ...unknown, premium_override: 60, premium: { ...unknown.premium, charged: 60 } })[0]).toMatchObject({ comes: 60, why: null })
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
