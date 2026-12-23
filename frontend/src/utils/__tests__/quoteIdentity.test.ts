/** The earliest day another change of a version of a policy can take effect on (specs/workbench). */
import { describe, expect, it } from "vitest"
import { earliestChange } from "../quoteIdentity"

describe("earliestChange", () => {
  it("is the later of a version's inception and its own effective date, none for one holding neither", () => {
    expect(earliestChange({ inception_date: "2026-01-01" })).toBe("2026-01-01")
    expect(earliestChange({ inception_date: "2026-01-01", effective_date: "2026-08-08" })).toBe("2026-08-08")
    expect(earliestChange({ inception_date: "2026-01-01", effective_date: "" })).toBe("2026-01-01")
    expect(earliestChange({ inception_date: null })).toBeNull()
  })
})
