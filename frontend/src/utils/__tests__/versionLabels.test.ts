import { describe, expect, it } from "vitest"

import { currentVersion, nextVersionLabels } from "../versionLabels"

const taken = (...labels: string[]) => labels.map((label) => ({ label }))

describe("currentVersion", () => {
  it("is the highest by number, not the newest or the last in text order", () => {
    expect(currentVersion(taken("1.2", "1.10", "1.9.4"))?.label).toBe("1.10")
  })

  it("is written as it was taken, v and all", () => {
    expect(currentVersion(taken("v1.4", "v1.3.9"))?.label).toBe("v1.4")
  })

  it("is the first of equal ones, the newest as the read lists them", () => {
    expect(currentVersion(taken("v2.0", "2.0.0", "2"))?.label).toBe("v2.0")
  })

  it("counts no label of another shape", () => {
    expect(currentVersion(taken("2024-Q3", "final", "1.2.3.4", "1.1"))?.label).toBe("1.1")
  })

  it("is none when no label is numbered", () => {
    expect(currentVersion(taken())).toBeNull()
    expect(currentVersion(taken("launch"))).toBeNull()
  })
})

describe("nextVersionLabels", () => {
  it.each([
    ["3", { major: "4", minor: "3.1", patch: "3.0.1" }],
    ["2.0", { major: "3.0", minor: "2.1", patch: "2.0.1" }],
    ["2.0.1", { major: "3.0.0", minor: "2.1.0", patch: "2.0.2" }],
  ])("bumps %s by each size, keeping its number of parts where the size allows", (current, next) => {
    expect(nextVersionLabels(current)).toEqual(next)
  })

  it("keeps the current version's v", () => {
    expect(nextVersionLabels("v1.4")).toEqual({ major: "v2.0", minor: "v1.5", patch: "v1.4.1" })
  })

  it("starts from 0.0 when there is no current version", () => {
    expect(nextVersionLabels(null)).toEqual({ major: "1.0", minor: "0.1", patch: "0.0.1" })
  })
})
