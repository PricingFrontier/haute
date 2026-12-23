/**
 * What the underwriter app works out of an endorsement (specs/workbench, Endorse): what the
 * sheets of a quote opened to endorse take, and which of its cells are held to their columns'
 * rules; why Apply is off; what was typed kept in this browser until it is applied or
 * discarded, and put back; and what one changed and was warned of, in words.
 */
import type { FormSpec, SchemaColumn, SchemaTable, WorkbenchAppEndorsementCheck, WorkbenchAppEndorsementWarning, WorkbenchAppQuote, WorkbenchAppQuoteChanged, WorkbenchAppQuoteEndorseRequest } from "../api/types"
import type { EndorsingSheets } from "../stores/useWorkbenchPreviewStore"
import { formatValue } from "../utils/formatValue"
import { inPeriod, periodText, type Period } from "../utils/quoteChecks"
import { typedOn, VERSION_DETAILS } from "../utils/entryTyping"
import { hasInputs, QUOTE_DETAILS, QUOTE_DETAILS_NAME, tableColumns, tableIndex, transactionType } from "../utils/quoteIdentity"
import { formattedNumber, indexKey, isStoredRow, isTyping, KEPT_KEY, ROW_KEY, valuesIndex, withPresetRows } from "../utils/sheetValues"
import { columnKey, enteredValue, lockedColumns, quoteIndexProblems, sheetVisibility } from "../utils/sheetVisibility"
import { readableName, type SampleRow } from "../utils/workbenchForm"
import { cellPlaces, readKept, valuesKey, type Values } from "./quoteValues"

/** The endorsement being typed: the day it takes effect on, as entered, and the changes at quote it leaves out of date. */
export interface Endorsing {
  effective: string
  leaves: string[]
}

// ── What its sheets take ─────────────────────────────────────────────────

/** The inputs no endorsement changes beside those the app sets: the quote's name and its policy's dates, and what says what a change is or what an entry charges (`typedOn`). */
const standing = (form: FormSpec): string[] => [
  ...[...VERSION_DETAILS].map((name) => columnKey(QUOTE_DETAILS_NAME, name)),
  ...form.schema.tables.flatMap((table) => table.inputs.filter((column) => typedOn(table, column.name) !== null).map((column) => columnKey(table.name, column.name))),
]

/** Which stored row `row` of `table` is: the one a many-row table's row names, or a one-row table's one; null for one added, or a gap in its numbers. */
const storedAs = (table: SchemaTable, row: SampleRow): string | null => (table.rows === "one" ? "" : isStoredRow(row) ? String(row[ROW_KEY]) : null)

/** The rows of `table` among `rows` that are stored, by which each is. */
const storedRows = (table: SchemaTable, rows: readonly SampleRow[] | undefined): Map<string, SampleRow> =>
  new Map((rows ?? []).flatMap((row) => {
    const as = storedAs(table, row)
    return as === null ? [] : [[as, row] as const]
  }))

/**
 * What `form`'s sheets take of the quote `opened` to endorse: no typing in what no endorsement
 * changes, the index of a many-row table that holds outputs among it, whose rows stay as they
 * are; and the rules of a column held of the cells it changes, those of a row it adds and those
 * the sheets hid as it was opened alone.
 */
export function endorsingSheets(form: FormSpec, opened: Values): EndorsingSheets {
  const priced = form.schema.tables.filter((table) => table.rows === "many" && hasInputs(table) && table.outputs.length > 0)
  const { hidden } = sheetVisibility(form, opened)
  const tables = new Map(form.schema.tables.map((table) => [table.name, { table, stored: storedRows(table, opened[table.name]) }]))
  return {
    locked: new Set([
      ...lockedColumns(form, transactionType(opened)),
      ...standing(form),
      // An index numbered or of values takes no typing anywhere.
      ...priced.flatMap((table) => (tableIndex(table)?.index === "typed" ? [columnKey(table.name, tableIndex(table)?.name ?? "")] : [])),
    ]),
    fixedRows: new Set(priced.map((table) => table.name)),
    held: (name, row, column) => {
      const { table, stored } = tables.get(name) ?? {}
      const as = table === undefined ? null : storedAs(table, row)
      const was = as === null ? undefined : stored?.get(as)
      return was === undefined || hidden.has(columnKey(name, column)) || enteredValue(was[column]) !== enteredValue(row[column])
    },
    takesRows: (name, rows) => {
      const table = priced.find((candidate) => candidate.name === name)
      if (table === undefined) return true
      const typedOn = (row: SampleRow) => table.inputs.some((column) => isTyping(column) && enteredValue(row[column.name]) !== null)
      // A row not stored, a gap in its numbers or a value of its index allowed since, takes nothing typed.
      if (rows.some((row) => !isStoredRow(row) && typedOn(row))) return false
      const stands = opened[name] ?? []
      if (tableIndex(table)?.index !== "values") return rows.length === stands.length && rows.every((row, at) => row[ROW_KEY] === stands[at][ROW_KEY])
      // An index of values places its rows itself.
      const now = rows.filter(isStoredRow).map((row) => row[ROW_KEY])
      return now.length === stands.length && stands.every((row) => now.includes(row[ROW_KEY]))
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

/** How the rows of a table are told apart: it has one alone, or an index typed or of values, or they go by their places, as a table with no index has them. */
type RowsBy = "one" | "typed" | "values" | "numbered"

const rowsBy = (table: SchemaTable): RowsBy => (table.rows === "one" ? "one" : (tableIndex(table)?.index ?? "numbered"))

/** An endorsement typed and not applied, kept in this browser as it was left, apart from any values typed to save. */
export interface EndorsementDraft {
  values: Values
  /** The quote's contents it was typed over, by their version (`content_version`): its rows are rows of these alone. */
  contents: number
  effective: string
  /** What the sheets it was typed into opened with, which what was typed is told from. */
  opened: Values
  /** How the rows of each table of those sheets were told apart. */
  told: Record<string, RowsBy>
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
  if (kept === null || typeof kept.contents !== "number" || typeof kept.effective !== "string" || typeof kept.opened !== "object" || kept.opened === null || typeof kept.told !== "object" || kept.told === null) return null
  const body = kept.pending?.body
  return { ...kept, pending: typeof body?.operation === "string" && typeof body.values === "object" ? kept.pending : null }
}

/**
 * What this browser keeps of `values`, typed on `form`'s sheets, which opened with `opened`: both
 * as those sheets show them, an index of values giving a table its rows, so a row the sheets
 * filled in as another was typed on is no change.
 */
export const keptSheets = (form: FormSpec, opened: Values, values: Values): Pick<EndorsementDraft, "values" | "opened" | "told" | "places"> => ({
  values: withPresetRows(form.schema, values) as Values,
  opened: withPresetRows(form.schema, opened) as Values,
  told: Object.fromEntries(form.schema.tables.map((table) => [table.name, rowsBy(table)])),
  places: cellPlaces(form, values),
})

/** The columns of a row whose cells were typed, `row` as it was left and `was` as it opened. */
const typedCells = (was: SampleRow, row: SampleRow): string[] =>
  [...new Set([...Object.keys(was), ...Object.keys(row)])].filter((name) => name !== ROW_KEY && name !== KEPT_KEY && enteredValue(was[name]) !== enteredValue(row[name]))

/** The row of `opened` that `row`, now at `at`, opened as: the stored row it names, else the row not stored in its place; one added opened as nothing. */
const openedAs = (opened: readonly SampleRow[], row: SampleRow, at: number): SampleRow =>
  (isStoredRow(row) ? opened.find((was) => was[ROW_KEY] === row[ROW_KEY]) : isStoredRow(opened[at]) ? undefined : opened[at]) ?? {}

/** Whether `a` and `b` are the same stored rows in the same places, the rows not stored between them too. */
const sameRows = (a: readonly SampleRow[], b: readonly SampleRow[]): boolean => a.length === b.length && a.every((row, at) => row[ROW_KEY] === b[at][ROW_KEY])

/**
 * What `kept` puts back on `form`'s sheets, the quote `opened` on them to endorse again: the
 * cells typed, the rows added and the rows taken off, each told from what its own sheets opened
 * with, and everything else as it opens now, its rows in their places, so one kept across a
 * release changes nothing nobody typed. Its rows go back as rows only on a table that tells them
 * apart as its own did: by their places while those are the same, or by an index's values while
 * each still has its row; a number or a value the sheets give a row is never put back. Nothing
 * goes where these sheets take none (`endorsingSheets`), as in a table priced since. With it, each
 * place it changed that is left out.
 */
export function restored(form: FormSpec, opened: Values, kept: EndorsementDraft): { values: Values; dropped: string[] } {
  const values: Values = { ...opened }
  const dropped = new Set<string>()
  const { locked, fixedRows } = endorsingSheets(form, opened)
  for (const [name, typed] of Object.entries(kept.values)) {
    const table = form.schema.tables.find((candidate) => candidate.name === name)
    const [was, now] = [kept.opened[name] ?? [], opened[name] ?? []]
    const told = kept.told[name]
    const by = table !== undefined && hasInputs(table) ? rowsBy(table) : null
    const typedOn = typed.map((row, at) => typedCells(openedAs(was, row, at), row))
    const typings = new Set((table?.inputs ?? []).filter((column) => isTyping(column) && !locked.has(columnKey(name, column.name))).map((column) => column.name))
    // Its rows go back as rows.
    const alike = by === told && !fixedRows.has(name)
    const lose = (cells: readonly string[]) => {
      for (const cell of cells) dropped.add(kept.places[columnKey(name, cell)] ?? `${name}.${cell}`)
    }
    const laidOn = (stands: SampleRow, row: SampleRow, cells: readonly string[]): SampleRow =>
      ({ ...stands, ...Object.fromEntries(cells.filter((cell) => typings.has(cell)).map((cell) => [cell, row[cell]])) })
    // A row taken off, or moved where its place is its number.
    const displaced = was.some((row, at) => isStoredRow(row) && !(told === "numbered" ? typed[at]?.[ROW_KEY] === row[ROW_KEY] : typed.some((left) => left[ROW_KEY] === row[ROW_KEY])))
    if (by === null || (by === "one") !== (told === "one")) {
      typedOn.forEach(lose)
      if (displaced) dropped.add(name)
      continue
    }
    if (by === "one") {
      const cells = typedOn[0] ?? []
      lose(cells.filter((cell) => !typings.has(cell)))
      if (cells.length > 0) values[name] = [laidOn(now[0] ?? {}, typed[0], cells)]
      continue
    }
    /** A row left as `row` with `cells` typed on it, over what it is stored as now; null for one these sheets do not open, which stays as it is stored. */
    const stored = (row: SampleRow, cells: readonly string[]): SampleRow | null => {
      const stands = now.find((held) => held[ROW_KEY] === row[ROW_KEY])
      lose(cells.filter((cell) => stands === undefined || !typings.has(cell)))
      return stands === undefined ? null : laidOn(stands, row, cells)
    }
    const back = typed.map((row, at) => (isStoredRow(row) ? stored(row, typedOn[at]) : null))
    const added = typed.map((row, at) => !isStoredRow(row) && typedOn[at].length > 0)
    if (alike && (by === "typed" || (by === "numbered" && sameRows(was, now))) && (added.includes(true) || !sameRows(typed, was))) {
      const gained = now.filter((row) => isStoredRow(row) && !was.some((held) => held[ROW_KEY] === row[ROW_KEY]))
      // A row added is as it was left, its boxes unticked among it.
      const left = typed.flatMap((row, at): SampleRow[] => {
        if (isStoredRow(row)) return back[at] === null ? [] : [back[at]]
        lose(typedOn[at].filter((cell) => !typings.has(cell)))
        return [laidOn({}, row, Object.keys(row))]
      })
      values[name] = [...left, ...gained]
      continue
    }
    const index = alike && table !== undefined ? valuesIndex(table) : null
    /** Whether `row`, added, has a row of its own among the index's values, none stored there. */
    const hasPlace = (row: SampleRow): boolean => {
      const key = index === null ? null : indexKey(index, row[index.name])
      return index !== null && key !== null && index.options.some((value) => indexKey(index, value) === key) && !now.some((held) => indexKey(index, held[index.name]) === key)
    }
    const placed = typed.flatMap((row, at): SampleRow[] => {
      if (!added[at]) return []
      const has = hasPlace(row)
      lose(typedOn[at].filter((cell) => !has || !typings.has(cell)))
      return has && index !== null ? [laidOn({ [index.name]: row[index.name] }, row, Object.keys(row))] : []
    })
    values[name] = [...now.map((row) => (isStoredRow(row) && back.find((left) => left?.[ROW_KEY] === row[ROW_KEY])) || row), ...placed]
    if (displaced) dropped.add(name)
  }
  return { values, dropped: [...dropped] }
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
  if (warning.kind === "unpriced" || table === null || column === null) return [`No price as ${warning.which === "stored" ? "stored" : "amended"}: ${problem ?? ""}`]
  const held = columnOf(form, table, column)
  const lines = warning.rows.map(({ row, stored, endorsed }) => {
    const place = cellPlace(form, table, row, column)
    if (warning.kind === "validation") return `${place}: ${held?.validation_message || "fails"}`
    const [before, after] = bothTexts(held, stored, endorsed)
    return `${place}: ${before} as stored, ${after} as amended`
  })
  return warning.more === 0 ? lines : [...lines, `${table} · ${columnLabel(form, table, column)}: ${warning.more} more ${warning.more === 1 ? "row" : "rows"}`]
}
