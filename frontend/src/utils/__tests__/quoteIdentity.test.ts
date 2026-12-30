/** The last day a policy covers (specs/workbench). */
import { describe, expect, it } from "vitest"
import { lastDay } from "../quoteIdentity"

describe("lastDay", () => {
  it("is the expiry date, or the day before it where cover ends as that day starts", () => {
    expect(lastDay({ cover_ends: "end_of_day" }, "2027-01-01")).toBe("2027-01-01")
    expect(lastDay({ cover_ends: "start_of_day" }, "2027-01-01")).toBe("2026-12-31")
  })
})
