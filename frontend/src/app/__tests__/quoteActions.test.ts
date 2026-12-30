import { expect, it } from "vitest"
import { blocked, quoteKind, takesAmendment, underSource, type Relation } from "../quoteActions"
import { appQuote, changeQuote } from "./fixtures"

const RELATIONS: readonly Relation[] = ["duplicate", "renewal", "alternative", "mta", "cancellation"]

it("uses server decisions even when the local clock or displayed fields suggest otherwise", () => {
  const final = appQuote({ stage: "final", blocked_actions: { bind: "Missing saved amounts" } })
  expect(blocked(final, "bind")).toBe("Missing saved amounts")
  const bound = appQuote({ stage: "bound", locked_at: "2000-01-01T00:00:00Z" })
  expect(takesAmendment(bound)).toBe(true)
  expect(blocked(bound, "amend")).toBeNull()
  expect(blocked({ ...bound, blocked_actions: { amend: "Expired" } }, "amend")).toBe("Expired")
})

it("reads what a quote is, and which are made under their source's reference", () => {
  expect([quoteKind(appQuote()), quoteKind(changeQuote()), quoteKind(changeQuote({}, "cancellation"))]).toEqual(["quote", "mta", "cancellation"])
  expect(RELATIONS.filter((relation) => underSource({ relation }))).toEqual(["alternative", "mta", "cancellation"])
  expect(underSource({ relation: "renewal", continues: true })).toBe(true)
  expect(underSource(null)).toBe(false)
})
