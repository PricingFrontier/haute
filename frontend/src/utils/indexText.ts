/**
 * A many-row table's index as text (specs/workbench): the longest a Text one's value is, and
 * how a message says a key and lists several, in the server's words. What the canvas reads of a
 * table's keys (`workbenchTables`) is here, apart from the sheets' rules (`sheetValues`), which
 * load with the workbench.
 */
import type { SchemaColumn } from "../api/types"

/** The longest a Text index's value is, as the server's `INDEX_TEXT_LENGTH`: the store keys a many-row table's rows by its index. */
const INDEX_TEXT_LENGTH = 255
/** The complete SQL Server key's remaining budget after the quote's identity (732 bytes). */
const INDEX_TEXT_UTF16_LENGTH = 366

/** How many characters text holds as the server counts them: code points, not UTF-16 units. */
const textLength = (text: string): number => [...text].length

/** The first portable Text index limit exceeded, as the server's `index_text_limit`. */
export function indexTextLimit(value: string): string | null {
  if (textLength(value) > INDEX_TEXT_LENGTH) return `${INDEX_TEXT_LENGTH} characters`
  if (value.length > INDEX_TEXT_UTF16_LENGTH) return `${INDEX_TEXT_UTF16_LENGTH} UTF-16 code units`
  return null
}

/** Items as a message lists them: "1", "1 and 01", "1, 01 and 001" (`_listed`). */
export const listed = (items: readonly string[]): string => (items.length === 1 ? items[0] : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`)

/**
 * A float as Python's `repr` writes it, as the server's messages do: the shortest digits that
 * read back as it, in fixed notation from 1e-4 up to 1e16, else in exponent notation (`1e-05`,
 * `1.5e+16`).
 */
function pythonFloat(value: number): string {
  const [mantissa, exponentText] = value.toExponential().split("e")
  const exponent = Number(exponentText)
  const sign = mantissa.startsWith("-") ? "-" : ""
  const digits = mantissa.replace("-", "").replace(".", "")
  if (exponent < -4 || exponent >= 16) {
    const shown = digits.length > 1 ? `${digits[0]}.${digits.slice(1)}` : digits
    return `${sign}${shown}e${exponent < 0 ? "-" : "+"}${String(Math.abs(exponent)).padStart(2, "0")}`
  }
  if (exponent < 0) return `${sign}0.${"0".repeat(-exponent - 1)}${digits}`
  return `${sign}${digits.slice(0, exponent + 1).padEnd(exponent + 1, "0")}.${digits.slice(exponent + 1) || "0"}`
}

/**
 * A key's value as a message says it (`key_text`), by its column's type: a whole number
 * without a point, any other number as its shortest text, text in double quotes and a Date
 * as its ISO text, which a JSON answer holds it as.
 */
export function keyText(value: unknown, type: SchemaColumn["type"]): string {
  if (typeof value === "boolean") return value ? "true" : "false"
  if (typeof value === "bigint") return value.toString()
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return String(value)
    return Number.isInteger(value) ? BigInt(value).toString() : pythonFloat(value)
  }
  if (typeof value === "string") return type === "str" ? JSON.stringify(value) : value
  return JSON.stringify(value) ?? String(value)
}
