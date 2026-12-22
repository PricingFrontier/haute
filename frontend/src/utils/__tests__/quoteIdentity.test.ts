/**
 * What an MTA and a cancellation take from the version of the policy each changes
 * (specs/workbench): the inputs that take no typing on one, and the earliest day another
 * change of a version can take effect on.
 */
import { describe, expect, it } from "vitest"
import { earliestChange, isLockedInput, QUOTE_DETAILS_NAME, type TransactionType } from "../quoteIdentity"

describe("isLockedInput", () => {
  const locked = (type: TransactionType, names: readonly string[]) => names.filter((name) => isLockedInput({ name: QUOTE_DETAILS_NAME }, { name }, type))
  const details = ["quote_name", "insured", "broker", "inception_date", "expiry_date", "is_renewal", "effective_date", "cancellation_reason", "cancellation_fee"]

  it("locks a policy's name and dates on an MTA, and everything but what says it is one on a cancellation", () => {
    expect(locked("new", details)).toEqual([])
    expect(locked("mta", details)).toEqual(["quote_name", "inception_date", "expiry_date"])
    expect(locked("cancellation", details)).toEqual(["quote_name", "insured", "broker", "inception_date", "expiry_date", "is_renewal"])
  })

  it("locks a pricing table's inputs on a cancellation alone, whatever they are named", () => {
    const policy = (type: TransactionType, name: string) => isLockedInput({ name: "policy" }, { name }, type)
    expect([policy("new", "state"), policy("mta", "state"), policy("cancellation", "state")]).toEqual([false, false, true])
    expect([policy("mta", "expiry_date"), policy("cancellation", "effective_date")]).toEqual([false, true])
  })
})

describe("earliestChange", () => {
  it("is the later of a version's inception and its own effective date, none for one holding neither", () => {
    expect(earliestChange({ inception_date: "2026-01-01" })).toBe("2026-01-01")
    expect(earliestChange({ inception_date: "2026-01-01", effective_date: "2026-08-08" })).toBe("2026-08-08")
    expect(earliestChange({ inception_date: "2026-01-01", effective_date: "" })).toBe("2026-01-01")
    expect(earliestChange({ inception_date: null })).toBeNull()
  })
})
