/**
 * What differs between two versions of a quote, in words (specs/workbench): a cell by its table,
 * its row and its column's label, a value as its column formats it, and an input an MTA changed.
 */
import type { EntryCharge, FormSpec, SchemaColumn } from "../api/types"
import { formatValue } from "./formatValue"
import { tableColumns } from "./quoteIdentity"
import { formattedNumber } from "./sheetValues"
import { readableName } from "./workbenchForm"

/** The column `name` of `table` on `form`, or null for one it no longer has. */
export const columnOf = (form: FormSpec, table: string, name: string): SchemaColumn | null => {
  const held = form.schema.tables.find((candidate) => candidate.name === table)
  return held === undefined ? null : (tableColumns(held).find((candidate) => candidate.name === name) ?? null)
}

/** What the column `name` of `table` is called: its label, else its name in words. */
export const columnLabel = (form: FormSpec, table: string, name: string): string => columnOf(form, table, name)?.label || readableName(name)

/** A table, or its row `row`: `drivers row 2`. */
export const rowText = (table: string, row: string | null): string => (row === null ? table : `${table} row ${row}`)

/** A cell: `policy · Age`, `drivers row 2 · Age`, as Validation names one. */
export const cellPlace = (form: FormSpec, table: string, row: string | null, column: string): string => `${rowText(table, row)} · ${columnLabel(form, table, column)}`

/** A value in words, as `column` formats it. */
export function valueText(column: SchemaColumn | null, value: unknown): string {
  if (value === null || value === undefined || value === "") return "blank"
  if (typeof value === "boolean") return value ? "Yes" : "No"
  const formatted = column === null ? null : formattedNumber(column, value)
  return formatted ?? (typeof value === "string" ? value : formatValue(value))
}

/** Two values of `column` in words, each in full where its format shows them alike. */
export function bothTexts(column: SchemaColumn | null, before: unknown, after: unknown): [string, string] {
  const [first, second] = [valueText(column, before), valueText(column, after)]
  return first === second ? [valueText(null, String(before)), valueText(null, String(after))] : [first, second]
}

/** An input an MTA changed, in words: a cell with both its values, or a row added or taken off whole. */
export function changedText(form: FormSpec, { table, row, change, column, before, after }: EntryCharge["changed"][number]): string {
  if (column === null) return `${rowText(table, row)} ${change === "added" ? "added" : "taken off"}`
  const [was, now] = bothTexts(columnOf(form, table, column), before, after)
  return `${cellPlace(form, table, row, column)}: ${was} → ${now}`
}
