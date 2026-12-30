import { afterEach, describe, expect, it } from "vitest"

import { dayBefore, dayText, isDateTime, isDay, isTime } from "../isoDate"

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

  describe("the day before", () => {
    const zone = process.env.TZ
    afterEach(() => {
      if (zone === undefined) delete process.env.TZ
      else process.env.TZ = zone
    })

    it.each(["America/Los_Angeles", "Europe/London", "Pacific/Auckland"])("is the calendar's, wherever the browser is: %s", (place) => {
      process.env.TZ = place
      // Over a year's end, a leap day, and both days the clocks change in New York and in London.
      expect(["2027-01-01", "2028-03-01", "2026-03-09", "2026-11-02", "2026-03-30", "2026-10-26", "0100-01-01"].map(dayBefore)).toEqual([
        "2026-12-31",
        "2028-02-29",
        "2026-03-08",
        "2026-11-01",
        "2026-03-29",
        "2026-10-25",
        "0099-12-31",
      ])
    })

    it("leaves what is no day as it is", () => {
      expect(["", "soon", "2026-02-30"].map(dayBefore)).toEqual(["", "soon", "2026-02-30"])
    })
  })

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
