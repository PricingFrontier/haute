/** The one check of each ISO 8601 calendar form the browser validates, and how a day reads in words. */

const DAY = /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/
/** Up to nine fraction digits: a nanosecond datetime or time keeps its whole value. */
const TIME = /^(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})?$/

/**
 * A real calendar day written YYYY-MM-DD, from year 1 (the Gregorian calendar
 * throughout, with no `Date` in between to read years before 100 as the 1900s).
 */
export function isDay(text: string): boolean {
  if (!DAY.test(text)) return false
  const [year, month, day] = text.split("-").map(Number)
  if (year < 1 || month < 1 || month > 12 || day < 1) return false
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
  return day <= days
}

/** The day before the day `text`; any other text as it is. */
export const dayBefore = (text: string): string =>
  isDay(text) ? new Date(Date.parse(`${text}T00:00:00Z`) - 86_400_000).toISOString().slice(0, 10) : text

/** A day as the browser's language writes one, `8 Aug 2026`; any other text as it is. */
export const dayText = (text: string): string =>
  isDay(text) ? new Date(`${text}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : text

/** A real time of day HH:MM:SS, with optional fraction and a Z or ±HH:MM offset. */
export function isTime(text: string): boolean {
  const match = TIME.exec(text)
  if (match === null) return false
  if (Number(match[1]) > 23 || Number(match[2]) > 59 || Number(match[3]) > 59) return false
  const offset = /([+-])(\d{2}):(\d{2})$/.exec(text)
  return offset === null || (Number(offset[2]) <= 23 && Number(offset[3]) <= 59)
}

/** A real day and time joined by `T`, as `isDay` and a time of day each require. */
export function isDateTime(text: string): boolean {
  const separator = text.indexOf("T")
  return separator > 0 && isDay(text.slice(0, separator)) && isTime(text.slice(separator + 1))
}
