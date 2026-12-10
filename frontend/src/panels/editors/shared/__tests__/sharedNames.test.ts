import { describe, expect, it } from "vitest"

import { rowsSharingName, sharedNameMessage, sharedNameRefusal } from "../sharedNames"

describe("rowsSharingName", () => {
  it("gives each row the other rows holding its name", () => {
    const sharing = rowsSharingName(["a", "b", "a", "c", "a", "b"])
    expect(Object.fromEntries(sharing)).toEqual({ 0: [2, 4], 2: [0, 4], 4: [0, 2], 1: [5], 5: [1] })
  })

  it("leaves out a row whose name no other holds, and every blank name", () => {
    expect(rowsSharingName(["a", "", "b", ""]).size).toBe(0)
  })

  it("leaves out a name a hand-written file omitted, which is no string", () => {
    const names = ["a", undefined, undefined] as unknown as string[]
    expect(rowsSharingName(names).size).toBe(0)
  })

  it("compares names exactly: case and spaces tell them apart", () => {
    expect(rowsSharingName(["Rate", "rate", "rate "]).size).toBe(0)
  })
})

describe("sharedNameMessage", () => {
  it("names each other row by its label, then the name", () => {
    const labelOf = (row: number) => ["Table 1", "Table 2", "Combined output 1"][row]
    expect(sharedNameMessage(labelOf, [0, 2], "rate")).toBe(
      "Table 1 also writes rate; Combined output 1 also writes rate",
    )
  })
})

describe("sharedNameRefusal", () => {
  const names = ["age_factor", "region_factor", ""]
  const labelOf = (row: number) => `Table ${row + 1}`

  it("refuses a name another row holds, naming that row", () => {
    expect(sharedNameRefusal(names, labelOf, 2, "age_factor")).toBe("Table 1 also writes age_factor")
  })

  it("takes a name no other row holds, the row's own among them", () => {
    expect(sharedNameRefusal(names, labelOf, 2, "cover_factor")).toBeNull()
    expect(sharedNameRefusal(names, labelOf, 0, "age_factor")).toBeNull()
  })

  it("takes a blank name: a row without one shares with nothing", () => {
    expect(sharedNameRefusal(["", "x"], labelOf, 1, "")).toBeNull()
  })
})
