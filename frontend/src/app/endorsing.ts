/**
 * What the underwriter app works out of an endorsement (specs/workbench, Endorse): what the
 * sheets of a quote opened to endorse take, and which of its cells are held to their columns'
 * rules; why Apply is off; what was typed kept in this browser until it is applied or
 * discarded, and put back; and what one changed and was warned of, in words.
 */
import type { FormSpec, SchemaColumn, WorkbenchAppEndorsementCheck, WorkbenchAppEndorsementWarning, WorkbenchAppQuote, WorkbenchAppQuoteChanged, WorkbenchAppQuoteEndorseRequest } from "../api/types"
import type { EndorsingSheets } from "../stores/useWorkbenchPreviewStore"
import { formatValue } from "../utils/formatValue"
import { inPeriod, periodText, type Period } from "../utils/quoteChecks"
import { CHANGE_DETAILS, hasInputs, QUOTE_DETAILS, QUOTE_DETAILS_NAME, referenceName, tableColumns, tableIndex, transactionType, VERSION_DETAILS } from "../utils/quoteIdentity"
import { formattedNumber, isTyping } from "../utils/sheetValues"
import { columnKey, enteredValue, lockedColumns, quoteIndexProblems, sheetVisibility } from "../utils/sheetVisibility"
import { readableName, type SampleRow } from "../utils/workbenchForm"
import { lostPlaces, onSheets, readKept, ROW_KEY, valuesKey, withAppDetails, type Values } from "./quoteValues"

/** The endorsement being typed: the day it takes effect on, as entered, and the changes at quote it leaves out of date. */
export interface Endorsing {
  effective: string
  leaves: string[]
}

// ── What its sheets take ─────────────────────────────────────────────────

/** The quote_details columns no endorsement changes beside those the app sets: the quote's name and its policy's dates, and what says what a change is. */
const STANDING = [...VERSION_DETAILS, ...Object.keys(CHANGE_DETAILS)].map((name) => columnKey(QUOTE_DETAILS_NAME, name))

/** Which stored row a row is, by its table: the one a many-row table's row names, or a one-row table's one. */
const storedRow = (table: string, row: SampleRow): string => `${table}:${typeof row[ROW_KEY] === "string" ? row[ROW_KEY] : ""}`

/**
 * What `form`'s sheets take of the quote `opened` to endorse: no typing in what no endorsement
 * changes, the index of a many-row table that holds outputs among it, whose rows stay as they
 * are; and the rules of a column held of the cells it changes, those of a row it adds and those
 * the sheets hid as it was opened alone.
 */
export function endorsingSheets(form: FormSpec, opened: Values): EndorsingSheets {
  const priced = form.schema.tables.filter((table) => table.rows === "many" && hasInputs(table) && table.outputs.length > 0)
  const { hidden } = sheetVisibility(form, opened)
  const stored = new Map<string, SampleRow>()
  for (const table of form.schema.tables) {
    for (const row of opened[table.name] ?? []) if (table.rows === "one" || ROW_KEY in row) stored.set(storedRow(table.name, row), row)
  }
  return {
    locked: new Set([
      ...lockedColumns(form, transactionType(opened)),
      ...STANDING,
      // An index numbered or of values takes no typing anywhere.
      ...priced.flatMap((table) => (tableIndex(table)?.index === "typed" ? [columnKey(table.name, tableIndex(table)?.name ?? "")] : [])),
    ]),
    fixedRows: new Set(priced.map((table) => table.name)),
    held: (table, row, column) => {
      const was = stored.get(storedRow(table, row))
      return was === undefined || hidden.has(columnKey(table, column)) || enteredValue(was[column]) !== enteredValue(row[column])
    },
    takesRows: (name, rows) => {
      const table = priced.find((candidate) => candidate.name === name)
      if (table === undefined) return true
      const stands = (opened[name] ?? []).map((row) => row[ROW_KEY])
      // An index of values places its rows itself, one of a value allowed since among them while nothing is typed on it.
      const byValue = tableIndex(table)?.index === "values"
      const typedOn = (row: SampleRow) => table.inputs.some((column) => isTyping(column) && enteredValue(row[column.name]) !== null)
      const now = rows.filter((row) => !byValue || ROW_KEY in row || typedOn(row)).map((row) => row[ROW_KEY])
      return now.length === stands.length && now.every((row, at) => (byValue ? stands.includes(row) : row === stands[at]))
    },
  }
}

/** `values` as the sheets of a quote not being endorsed hold them, no row saying which stored row it is. */
export const withoutRowKeys = (values: Values): Values =>
  Object.fromEntries(Object.entries(values).map(([table, rows]) => [table, rows.map((row) => Object.fromEntries(Object.entries(row).filter(([id]) => id !== ROW_KEY)))]))

/** The days an endorsement of `quote` can take effect on. */
export function endorsedPeriod(quote: Pick<WorkbenchAppQuote, "earliest" | "details">): Period {
  const expiry = quote.details[QUOTE_DETAILS.expiry_date]
  return [quote.earliest, typeof expiry === "string" ? expiry : null]
}

/** Why the endorsement `values` make of `quote`, opened as the one `baseline` identifies (`valuesKey`), from the day `effective` cannot be applied as it is typed; null when it can be sent. */
export function applyBlock(form: FormSpec, quote: WorkbenchAppQuote, values: Values, baseline: string, effective: string): string | null {
  if (valuesKey(values) === baseline) return "Nothing is changed yet"
  // A typed index blank, repeated or too long keys no row.
  const [unkeyed] = quoteIndexProblems(form, values)
  if (unkeyed !== undefined) return unkeyed.message
  if (effective === "") return "Give the effective date"
  const period = endorsedPeriod(quote)
  return inPeriod(effective, period) ? null : `Effective date: ${periodText(period)}`
}

// ── Kept in the browser ──────────────────────────────────────────────────

/** An endorsement as it is sent, under its operation key, held while no answer settles it. */
export interface EndorsementWrite {
  reference: string
  option: number
  body: WorkbenchAppQuoteEndorseRequest
}

/** What came of sending one: the quote endorsed, or what it was warned of, with nothing written. */
export type EndorsementAnswer = { endorsed: WorkbenchAppQuote } | { sent: EndorsementWrite; check: WorkbenchAppEndorsementCheck }

/** One warned of and to be applied all the same: what was sent, the text that confirms it and why. */
export interface ConfirmedEndorsement {
  sent: EndorsementWrite
  confirm: string
  reason: string
}

/** An endorsement typed and not applied, kept in this browser as it was left, apart from any values typed to save. */
export interface EndorsementDraft {
  values: Values
  /** The quote's contents it was typed over, by their version (`content_version`): its rows are rows of these alone. */
  contents: number
  effective: string
  /** The columns, by `columnKey`, on the sheets it was typed into. */
  columns: string[]
  /** Where each value sat on them, as a draft keeps them (`cellPlaces`). */
  places: Record<string, string>
  keptAt: string
  /** The endorsement sent and not answered as it was kept, which may have been made. */
  pending: EndorsementWrite | null
}

/** Where a quote's endorsement is kept: one per app, person and quote, beside its draft (`draftKey`). */
export const endorsementKey = (app: string, principal: string, quote: string): string => `haute-app-endorsement:${app}:${principal}:${quote}`

/** The endorsement kept under `key`, or null. */
export function readEndorsement(key: string): EndorsementDraft | null {
  const kept = readKept<EndorsementDraft>(key)
  if (kept === null || typeof kept.contents !== "number" || typeof kept.effective !== "string" || !Array.isArray(kept.columns)) return null
  const body = kept.pending?.body
  return { ...kept, pending: typeof body?.operation === "string" && typeof body.values === "object" ? kept.pending : null }
}

/** Every column of `form`'s sheets, by `columnKey`. */
export const sheetColumnKeys = (form: FormSpec): string[] => form.schema.tables.flatMap((table) => table.inputs.map((column) => columnKey(table.name, column.name)))

/**
 * What `kept` puts back on `form`'s sheets, the quote `opened` on them to endorse again: what was
 * typed, over what the quote holds in a column the sheets it was typed into had not, so an
 * endorsement kept across a release clears nothing it never showed; and each place of it these
 * sheets have not.
 */
export function restored(form: FormSpec, opened: Values, kept: EndorsementDraft): { values: Values; dropped: string[] } {
  const back = onSheets(form, kept.values)
  const typedInto = new Set(kept.columns)
  const values: Values = {}
  for (const table of form.schema.tables) {
    if (!hasInputs(table)) continue
    const added = table.inputs.map((column) => column.name).filter((name) => !typedInto.has(columnKey(table.name, name)))
    const stored = new Map((opened[table.name] ?? []).map((row) => [storedRow(table.name, row), row]))
    const held = (row: SampleRow): SampleRow => {
      const was = stored.get(storedRow(table.name, row))
      return was === undefined ? {} : Object.fromEntries(added.filter((name) => name in was).map((name) => [name, was[name]]))
    }
    const rows = added.length === table.inputs.length ? opened[table.name] : back[table.name]?.map((row) => ({ ...held(row), ...row }))
    if (rows !== undefined) values[table.name] = rows
  }
  return { values: withAppDetails(values, opened, referenceName(form)), dropped: lostPlaces(kept.values, back, kept.places) }
}

// ── In words ─────────────────────────────────────────────────────────────

/** The column `name` of `table` on `form`, or null for one it no longer has. */
const columnOf = (form: FormSpec, table: string, name: string): SchemaColumn | null => {
  const held = form.schema.tables.find((candidate) => candidate.name === table)
  return held === undefined ? null : (tableColumns(held).find((candidate) => candidate.name === name) ?? null)
}

const columnLabel = (form: FormSpec, table: string, name: string): string => columnOf(form, table, name)?.label || readableName(name)

/** A table, or its row `row`: `drivers row 2`. */
const rowText = (table: string, row: string | null): string => (row === null ? table : `${table} row ${row}`)

/** A cell: `policy · Age`, `drivers row 2 · Age`, as Validation names one. */
const cellPlace = (form: FormSpec, table: string, row: string | null, column: string): string => `${rowText(table, row)} · ${columnLabel(form, table, column)}`

/** A value in words, as `column` formats it. */
function valueText(column: SchemaColumn | null, value: unknown): string {
  if (value === null || value === undefined || value === "") return "blank"
  if (typeof value === "boolean") return value ? "Yes" : "No"
  const formatted = column === null ? null : formattedNumber(column, value)
  return formatted ?? (typeof value === "string" ? value : formatValue(value))
}

/** Two values of `column` in words, each in full where its format shows them alike. */
function bothTexts(column: SchemaColumn | null, before: unknown, after: unknown): [string, string] {
  const [first, second] = [valueText(column, before), valueText(column, after)]
  return first === second ? [valueText(null, String(before)), valueText(null, String(after))] : [first, second]
}

/** What an endorsement changed, in words: a cell with both its values, or a row with all it held. */
export function changeText(form: FormSpec, changed: WorkbenchAppQuoteChanged): string {
  const { table, row, column } = changed
  const whole = (cells: Readonly<Record<string, string | boolean>>): string =>
    Object.entries(cells).map(([name, value]) => `${columnLabel(form, table, name)} ${valueText(columnOf(form, table, name), value)}`).join(", ") || "blank"
  if (changed.added !== null) return `${rowText(table, row)} added: ${whole(changed.added)}`
  if (changed.removed !== null) return `${rowText(table, row)} taken off: ${whole(changed.removed)}`
  const [before, after] = bothTexts(columnOf(form, table, column ?? ""), changed.before, changed.after)
  return `${cellPlace(form, table, row, column ?? "")}: ${before} → ${after}`
}

/** What an endorsement was warned of, a line for each output of each row that differs. */
export function warningTexts(form: FormSpec, warning: WorkbenchAppEndorsementWarning): string[] {
  const { table, column, problem } = warning
  if (warning.kind === "unpriced" || table === null || column === null) return [`No price as ${warning.which ?? "endorsed"}: ${problem ?? ""}`]
  const held = columnOf(form, table, column)
  const lines = warning.rows.map(({ row, stored, endorsed }) => {
    const place = cellPlace(form, table, row, column)
    if (warning.kind === "validation") return `${place}: ${held?.validation_message || "fails"}`
    const [before, after] = bothTexts(held, stored, endorsed)
    return `${place}: ${before} as stored, ${after} as endorsed`
  })
  return warning.more === 0 ? lines : [...lines, `${table} · ${columnLabel(form, table, column)}: ${warning.more} more ${warning.more === 1 ? "row" : "rows"}`]
}
