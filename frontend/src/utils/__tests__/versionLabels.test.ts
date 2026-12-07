import { describe, expect, it } from "vitest"

import { nextVersionLabels } from "../versionLabels"

describe("nextVersionLabels", () => {
  it.each([
    [["3"], { major: "4", minor: "3.1", patch: "3.0.1" }],
    [["2.0"], { major: "3.0", minor: "2.1", patch: "2.0.1" }],
    [["2.0.1"], { major: "3.0.0", minor: "2.1.0", patch: "2.0.2" }],
  ])("bumps %j by each size, keeping its number of parts where the size allows", (labels, next) => {
    expect(nextVersionLabels(labels)).toEqual(next)
  })

  it("keeps the highest label's v", () => {
    expect(nextVersionLabels(["v1.4"])).toEqual({ major: "v2.0", minor: "v1.5", patch: "v1.4.1" })
  })

  it("bumps the highest by number, not the newest or the last in text order", () => {
    expect(nextVersionLabels(["1.2", "1.10", "1.9.4"]).minor).toBe("1.11")
  })

  it("counts no label of another shape", () => {
    expect(nextVersionLabels(["2024-Q3", "final", "1.2.3.4", "1.1"]).major).toBe("2.0")
  })

  it("starts from 0.0 when no label is numbered", () => {
    expect(nextVersionLabels([])).toEqual({ major: "1.0", minor: "0.1", patch: "0.0.1" })
    expect(nextVersionLabels(["launch"])).toEqual({ major: "1.0", minor: "0.1", patch: "0.0.1" })
  })
})
