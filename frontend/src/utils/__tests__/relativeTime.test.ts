/**
 * The one relative-time rule (specs/frontend-shared): "just now", then whole minutes,
 * hours and days ago below a week, then the day and month, with the year only for another
 * year.
 */
import { describe, expect, it } from "vitest"
import { daysAgo, relativeTime } from "../relativeTime"

const now = new Date("2026-10-29T12:00:00Z")
const secondsAgo = (seconds: number) => new Date(now.getTime() - seconds * 1000)
const DAY = 86_400

describe("relativeTime", () => {
  it.each([
    [0, "just now"],
    [59, "just now"],
    [60, "1m ago"],
    [59 * 60 + 59, "59m ago"],
    [60 * 60, "1h ago"],
    [DAY - 1, "23h ago"],
    [DAY, "1d ago"],
    [7 * DAY - 1, "6d ago"],
  ])("says %ss ago as %s", (seconds, said) => {
    expect(relativeTime(secondsAgo(seconds), now)).toBe(said)
  })

  it("says just now for a time ahead of the clock", () => {
    expect(relativeTime(secondsAgo(-10 * 60), now)).toBe("just now")
  })

  it("says the day and month from a week on, without this year's year", () => {
    const weekAgo = secondsAgo(7 * DAY)
    const said = relativeTime(weekAgo, now)
    expect(said).toBe(weekAgo.toLocaleDateString(undefined, { day: "numeric", month: "short" }))
    expect(said).not.toMatch(/ago|2026/)
  })

  it("adds the year to a date from another year", () => {
    const lastYear = new Date("2025-12-30T12:00:00Z")
    const said = relativeTime(lastYear, now)
    expect(said).toBe(lastYear.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }))
    expect(said).toMatch(/2025/)
  })

  it("says nothing for an invalid date", () => {
    expect(relativeTime(new Date("not a date"), now)).toBe("")
  })

  it("reads the clock when no now is given", () => {
    expect(relativeTime(new Date(Date.now() - 3 * 3600 * 1000))).toBe("3h ago")
  })
})

describe("daysAgo", () => {
  // Local times, so the calendar days are the same in every time zone.
  const evening = new Date("2026-10-29T21:00:00")

  it.each([
    ["2026-10-29T00:30:00", "today"],
    ["2026-10-28T23:30:00", "1 day ago"],
    ["2026-10-17T09:00:00", "12 days ago"],
    ["2025-10-29T21:00:00", "365 days ago"],
    ["2026-10-30T08:00:00", "today"],
  ])("says %s as %s", (when, said) => {
    expect(daysAgo(new Date(when), evening)).toBe(said)
  })

  it("counts a day a clock change shortens or lengthens as one", () => {
    expect(daysAgo(new Date("2026-03-01T12:00:00"), new Date("2026-04-01T12:00:00"))).toBe("31 days ago")
    expect(daysAgo(new Date("2026-10-01T12:00:00"), new Date("2026-11-01T12:00:00"))).toBe("31 days ago")
  })

  it("says nothing for an invalid date", () => {
    expect(daysAgo(new Date("not a date"), evening)).toBe("")
  })
})
