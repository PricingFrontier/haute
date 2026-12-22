/** A range copied from a spreadsheet, read for the cells of a Table it is pasted into (specs/workbench, A range pasted). */
import type { SchemaColumn } from "../../api/types"
import { isDay } from "../../utils/isoDate"
import { formattedNumber } from "../../utils/sheetValues"
import { readTypedNumber, trimTyped } from "../../utils/typedNumbers"
import type { SampleValue } from "../../utils/workbenchForm"

/** The most rows a paste may leave a table with, as an Import's cap. */
export const GRID_ROW_LIMIT = 10_000

/** Whether pasted text is cells of a spreadsheet, not one value: a spreadsheet ends even one cell's text with a line break. */
export const isRange = (text: string): boolean => /[\t\r\n]/.test(text)

/** A value Excel stores for a cell it copied: a number, or the day a cell showing a date holds. */
export type StoredCell = { kind: "number"; number: number } | { kind: "day"; day: string }

/** A copied cell's text on one line, its own line breaks spaces. */
export const trimmedCell = (text: string): string => trimTyped(text).replace(/\s*\n\s*/g, " ")

export type DatePart = "day" | "month" | "year"

/** The order `locale`, the browser's own by default, writes a date's figures in, as a date's cell shows them. */
export const dayOrder = (locale?: string): DatePart[] =>
  new Intl.DateTimeFormat(locale, { day: "2-digit", month: "2-digit", year: "numeric" })
    .formatToParts(new Date(2026, 11, 22))
    .flatMap(({ type }) => (type === "day" || type === "month" || type === "year" ? [type] : []))

const MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]

/** A month's number by its English name, whole or cut to three letters (or Sept); 0 for none. */
const monthNamed = (name: string): number =>
  MONTHS.findIndex((month) => month === name.toLowerCase() || month.slice(0, 3) === name.toLowerCase() || (month === "september" && name.toLowerCase() === "sept")) + 1

/** A date's parts as ISO text, a year of two figures from 1950 to 2049; null when they are no day. */
function isoDay(year: string, month: string | number, day: string): string | null {
  const whole = year.length === 2 ? `${Number(year) < 50 ? "20" : "19"}${year}` : year
  const text = `${whole}-${String(month).padStart(2, "0")}-${day.padStart(2, "0")}`
  return isDay(text) ? text : null
}

/** A spreadsheet's date as ISO text, its time of day dropped; null when it is not one, or its figures do not fit `order`. */
export function pastedDay(text: string, order: readonly DatePart[]): string | null {
  const day = text.replace(/[T ]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?( ?[AP]M)?$/i, "")
  const iso = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec(day)
  if (iso !== null) return isoDay(iso[1], iso[2], iso[3])
  const figures = /^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})$/.exec(day)
  if (figures !== null) {
    if (order[2] !== "year") return null
    return order[0] === "day" ? isoDay(figures[3], figures[2], figures[1]) : isoDay(figures[3], figures[1], figures[2])
  }
  const dayFirst = /^(?:[a-z]+,? )?(\d{1,2})[- ]([a-z]+)[-, ] ?(\d{4}|\d{2})$/i.exec(day)
  if (dayFirst !== null) return isoDay(dayFirst[3], monthNamed(dayFirst[2]), dayFirst[1])
  const monthFirst = /^(?:[a-z]+, )?([a-z]+)[- ](\d{1,2}),? (\d{4}|\d{2})$/i.exec(day)
  return monthFirst === null ? null : isoDay(monthFirst[3], monthNamed(monthFirst[1]), monthFirst[2])
}

/** A spreadsheet's number as typed text: a percent as its fraction, one in brackets as a negative, any other text as it is. */
function pastedNumber(text: string): string {
  const bracketed = /^([$£€]?) *\((.+)\)$/.exec(text)
  const signed = bracketed === null ? text : `-${bracketed[1]}${trimTyped(bracketed[2])}`
  if (signed.endsWith("%")) {
    // Moved by the exponent, not divided, so 1.1% is 0.011 exactly as written.
    const fraction = readTypedNumber(`${trimTyped(signed.slice(0, -1))}e-2`)
    return fraction === null ? text : String(fraction)
  }
  return readTypedNumber(signed) === null ? text : signed
}

/** The number a spreadsheet's text shows, and what one in its last digit is worth; null when it is not one. */
export function pastedFigure(text: string): { number: number; unit: number } | null {
  const number = readTypedNumber(pastedNumber(text))
  if (number === null) return null
  const [, decimals = "", exponent = "0"] = /(?:\.(\d*))?(?:e([+-]?\d+))?\D*$/i.exec(text) ?? []
  return { number, unit: 10 ** (Number(exponent) - decimals.length - (text.includes("%") ? 2 : 0)) }
}

/** The one of `column`'s allowed values `text` names: by its text, its format, its number or its text in another case; null for none. */
function pastedOption(column: SchemaColumn, text: string): string | null {
  const { options } = column
  const same = options.find((option) => option === text) ?? options.find((option) => formattedNumber(column, option) === text)
  if (same !== undefined) return same
  if (column.type === "int" || column.type === "float") {
    const number = readTypedNumber(pastedNumber(text))
    return (number === null ? undefined : options.find((option) => readTypedNumber(option) === number)) ?? null
  }
  const alike = options.filter((option) => option.toLowerCase() === text.toLowerCase())
  return alike.length === 1 ? alike[0] : null
}

/**
 * A spreadsheet cell's text as `column` holds a value, dates in figures read in `order`:
 * text it cannot read is held as pasted, for the column's rules to mark, never guessed at.
 * A number column takes the number Excel stores and a Date column the day, where `stored` is one.
 */
export function pastedValue(column: SchemaColumn, pasted: string, order: readonly DatePart[], stored: StoredCell | null = null): SampleValue {
  if (stored !== null && takesStored(column, stored)) {
    const value = stored.kind === "day" ? stored.day : String(stored.number)
    return column.options.length > 0 ? (pastedOption(column, value) ?? value) : value
  }
  const text = trimmedCell(pasted)
  if (column.type === "bool") {
    if (/^(true|yes|1)$/i.test(text)) return true
    return /^(false|no|0)?$/i.test(text) ? false : text
  }
  if (text === "") return ""
  const value = column.type === "date" ? (pastedDay(text, order) ?? text) : text
  if (column.options.length > 0) return pastedOption(column, value) ?? value
  return column.type === "int" || column.type === "float" ? pastedNumber(value) : value
}

/** Whether a column holds what a spreadsheet may show rounded, or in either order: a number or a date. */
export const holdsFigures = (column: SchemaColumn): boolean => column.type === "int" || column.type === "float" || column.type === "date"

/** Whether `column` holds a stored value as it is: a number column a number, a Date column a day. */
export const takesStored = (column: SchemaColumn, stored: StoredCell): boolean =>
  stored.kind === "day" ? column.type === "date" : column.type === "int" || column.type === "float"

/** What a paste from Excel says of the `count` numbers and dates it took as shown: `refused` when the page got no stored value at all. */
export const asShownText = (count: number, refused: boolean): string =>
  refused
    ? "Pasted as Excel shows the values, which may be rounded: this page could not read the ones it stores"
    : `${counted(count, "value")} pasted as Excel shows ${count === 1 ? "it" : "them"}, which may be rounded`

/** What a paste from Excel says while the browser's question to the reader goes unanswered. */
export const UNANSWERED_TEXT = "Pasted as Excel shows the values, which may be rounded: to take the ones it stores, choose Allow where the browser asks to see the clipboard"

/** What a paste from Excel says when the values it stores came too late to replace the ones shown. */
export const CHANGED_TEXT = "Pasted as Excel shows the values, which may be rounded: the sheet changed before the browser gave the ones it stores"

/** Whether two values a cell may hold are the same, `1,200` and `1200` too. */
export function sameFigure(one: SampleValue, other: SampleValue): boolean {
  if (one === other) return true
  if (typeof one !== "string" || typeof other !== "string") return false
  const number = readTypedNumber(one)
  return number !== null && number === readTypedNumber(other)
}

const counted = (count: number, thing: string): string => `${count} ${thing}${count === 1 ? "" : "s"}`

/** What a paste says of the range's rows and columns past the grid's edge; null when all of it fits. */
export function leftOutText(rows: number, columns: number): string | null {
  const parts = [...(rows > 0 ? [counted(rows, "row")] : []), ...(columns > 0 ? [counted(columns, "column")] : [])]
  return parts.length === 0 ? null : `Pasted without ${parts.join(" and ")} that did not fit the table`
}
