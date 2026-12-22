import { describe, expect, it } from "vitest"

import { dayText, isDateTime, isDay, isTime } from "../isoDate"

describe("isoDate", () => {
  it("accepts a real calendar day from year 1, years before 100 included", () => {
    expect(isDay("2024-02-29")).toBe(true)
    expect(isDay("0099-03-01")).toBe(true)
    expect(isDay("0001-01-01")).toBe(true)
  })

  it.each(["2023-02-29", "1900-02-29", "0000-01-01", "2024-13-01", "2024-04-31", "24-01-01", "2024-1-01", " 2024-01-01"])(
    "refuses %s",
    (text) => expect(isDay(text)).toBe(false),
  )

  it("shows a day in the browser's language, and what is no day as it is", () => {
    const shown = dayText("2026-08-09")
    expect(shown).toBe(new Date(2026, 7, 9).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }))
    expect(shown).toMatch(/9.*2026/)
    expect(dayText("soon")).toBe("soon")
  })

  it("checks a time of day and a day joined to one", () => {
    expect(isTime("23:59:59.123456+05:30")).toBe(true)
    expect(isTime("24:00:00")).toBe(false)
    expect(isTime("12:00:00+24:00")).toBe(false)
    expect(isDateTime("0050-06-15T08:30:00Z")).toBe(true)
    expect(isDateTime("2023-02-29T08:30:00")).toBe(false)
    expect(isDateTime("T08:30:00")).toBe(false)
  })

  it("keeps a nanosecond fraction, nine digits at most", () => {
    expect(isTime("09:00:00.000000100")).toBe(true)
    expect(isDateTime("2024-03-01T09:00:00.000000100+00:00")).toBe(true)
    expect(isTime("09:00:00.0000001000")).toBe(false)
    expect(isTime("09:00:00.")).toBe(false)
  })
})
