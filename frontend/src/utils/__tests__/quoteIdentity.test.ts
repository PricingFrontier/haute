/** The first and the last day a change of a policy can take effect on (specs/workbench). */
import { describe, expect, it } from "vitest"
import { earliestChange, lastDay } from "../quoteIdentity"

describe("earliestChange", () => {
  it("is the later of a version's inception and its own effective date, none for one holding neither", () => {
    expect(earliestChange({ inception_date: "2026-01-01" })).toBe("2026-01-01")
    expect(earliestChange({ inception_date: "2026-01-01", effective_date: "2026-08-08" })).toBe("2026-08-08")
    expect(earliestChange({ inception_date: "2026-01-01", effective_date: "" })).toBe("2026-01-01")
    expect(earliestChange({ inception_date: null })).toBeNull()
  })
})

describe("lastDay", () => {
  it("is the expiry date, or the day before it where cover ends as that day starts", () => {
    expect(lastDay({ cover_ends: "end_of_day" }, "2027-01-01")).toBe("2027-01-01")
    expect(lastDay({ cover_ends: "start_of_day" }, "2027-01-01")).toBe("2026-12-31")
  })
})
