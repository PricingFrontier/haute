/** What the schema editor's parts share: their classes, the form as it is now, and how a column's rules and its uses are said (specs/workbench). */
import { type FocusEvent } from "react"
import type { FormSpec, SchemaColumn, SchemaTable } from "../../api/types"
import { INPUT_STYLE } from "../../components/form"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import { ENTRY_DETAILS, isManagedDetail, isOutputColumn, isQuoteKey, QUOTE_DETAILS, QUOTE_DETAILS_NAME, tableColumns, TRANSACTION_NAME } from "../../utils/quoteIdentity"
import { formattedNumber } from "../../utils/sheetValues"
import { FULL_TERM_PREMIUM, isChargeWorkedOut, isFee, isMoney } from "../../utils/transactionDetails"
import { columnDefaults } from "../../utils/workbenchForm"
import { isNumeric } from "../columnTypes"

/** A number format's name in a column's summary: as Format names it, a currency by its sign and code. */
const FORMAT_NAMES: Readonly<Record<SchemaColumn["number_format"], string>> = {
  general: "General",
  number: "Number",
  percent: "Percentage",
  currency_gbp: "£ GBP",
  currency_usd: "US$ USD",
  currency_eur: "€ EUR",
}

export const CHIP_CLASS = "focus-ring shrink-0 rounded-md px-1.5 py-0.5 text-[11px] font-semibold"

/** A column's name box: a set width, its summary to its right, shrinking only as the pane narrows. */
export const COLUMN_NAME_WIDTH = "w-96 min-w-0"

/** A locked column's name box: a field's border, on a grey lighter than the pane's. */
export const LOCKED_FIELD_STYLE = { ...INPUT_STYLE, background: "var(--bg-hover)" }

/** The columns the app sets that the schema shows beside the identity, which a sheet may show: what change an entry is, the day whose rates price it and what its checks came to. */
const SHOWN_MANAGED: ReadonlySet<string> = new Set([ENTRY_DETAILS.transaction_type, ENTRY_DETAILS.rating_date, QUOTE_DETAILS.validation_passed])

/**
 * Schema rows users need to build the form, the quote's reference and option among them; the
 * rest of the managed quote metadata stays in storage.
 */
export const schemaColumns = (table: SchemaTable): SchemaColumn[] => tableColumns(table).filter((column) =>
  !isManagedDetail(table, column) || isQuoteKey(table, column) || SHOWN_MANAGED.has(column.name),
)

/** The box a column's type marker sits in. */
export const MARKER_STYLE = { background: "var(--chrome-hover)", border: "1px solid var(--border)" }

export const HOVER_ONLY = "opacity-0 group-hover:opacity-100 focus-visible:opacity-100"

/** What Haute's quote_details table is, on its lock. */
export const DETAILS_TITLE =
  "Haute's table of a quote's details: the underwriter app keeps it with each quote and lists it on the Quotes page. " +
  "Its columns are fixed; place them on the sheets, and give them labels, help and rules."

/** What Haute's transaction_details table is, on its lock. */
export const TRANSACTION_TITLE =
  "Haute's table of what each quote, MTA and cancellation is, and what it charges. " +
  "Its own columns are fixed; add others, and place them on the sheets."

/** The form as the store holds it now, for an edit that builds on it. */
export function currentForm(): FormSpec {
  const { form } = useWorkbenchFormStore.getState()
  if (form === null) throw new Error("The workbench's form is not loaded")
  return form
}

/** A number as its column's format shows it, or as it is where the format shows numbers as typed. */
const shown = (column: SchemaColumn, value: number | string): string => formattedNumber(column, value) ?? String(value)

/**
 * A number column's format in a few words: its name, its decimal places when chosen and
 * "no separators" when they are off; nothing for a numbered index, a column of another type,
 * or General with automatic decimals, which shows numbers as typed.
 */
export function formatSummary(column: SchemaColumn): string {
  if (!isNumeric(column.type) || column.index === "numbered") return ""
  const { number_format: format, decimal_places: places } = column
  if (format === "general" && places === null) return ""
  const parts = [FORMAT_NAMES[format]]
  if (places !== null) parts.push(`${places} ${places === 1 ? "decimal" : "decimals"}`)
  // Past General with automatic decimals, separators apply.
  if (!column.use_grouping) parts.push("no separators")
  return parts.join(", ")
}

/**
 * An input column's rules in a few words: required, its range and its default in its
 * format, its allowed values and, for an index of values, that they give its table's rows.
 */
function rulesParts(table: SchemaTable, column: SchemaColumn): string[] {
  const parts: string[] = []
  if (column.required) parts.push("required")
  if (isNumeric(column.type) && (column.min !== null || column.max !== null)) {
    parts.push(`${column.min === null ? "…" : shown(column, column.min)} to ${column.max === null ? "…" : shown(column, column.max)}`)
  }
  // A default fills a one-row table's new quote; the index takes none.
  for (const [setting, , said] of table.rows === "one" && !column.index ? columnDefaults(table, column) : []) {
    const value = column[setting]
    if (value === true) parts.push(`${said} ticked`)
    else if (value !== false && value !== "") parts.push(`${said} ${isNumeric(column.type) ? shown(column, value) : value}`)
  }
  if (column.type !== "bool" && column.type !== "date" && column.options.length > 0) {
    const values = `${column.options.length} ${column.options.length === 1 ? "value" : "values"}`
    parts.push(column.options_source === null ? values : `${values} from ${column.options_source.file}`)
  }
  if (column.index === "values") parts.push("a row each")
  return parts
}

/** What of the whole form `column` settles, in a few words: where cover ends as the policy's expiry date starts, and for how long a bound quote can be amended before any change of it is an MTA. */
function formParts(form: Pick<FormSpec, "cover_ends" | "amend_days">, table: SchemaTable, column: SchemaColumn): string[] {
  if (table.name === QUOTE_DETAILS_NAME && column.name === QUOTE_DETAILS.expiry_date && form.cover_ends === "start_of_day") return ["cover ends at the start of the day"]
  if (table.name !== TRANSACTION_NAME || column.name !== ENTRY_DETAILS.transaction_type) return []
  return [form.amend_days === 0 ? "no amending once bound" : `amend for ${form.amend_days} ${form.amend_days === 1 ? "day" : "days"} after binding`]
}

/** How an amount of `transaction_details` is charged, in a few words; none for any other column. */
function chargeParts(table: SchemaTable, { name }: SchemaColumn): string[] {
  if (!isMoney(table, name)) return []
  if (name === FULL_TERM_PREMIUM) return ["full-term premium, charged pro rata"]
  return isFee(table, name) ? ["charged once"] : isChargeWorkedOut(table, name) ? ["charged on this transaction"] : []
}

/**
 * A column in a few words, shown under its name, "" when there is nothing to say: how an amount
 * of Haute's is charged, then an input's
 * rules, or whether an output is required or a validation, an index of values' values among a table of
 * outputs alone's outputs too, then, for any column, a number column's format, which the premium
 * says for every amount, and last what it settles for the whole form.
 */
export function columnSummary(form: Pick<FormSpec, "cover_ends" | "amend_days">, table: SchemaTable, column: SchemaColumn): string {
  const parts = isOutputColumn(table, column) && column.index === null ? (column.validation ? ["validation"] : column.required ? ["required"] : []) : rulesParts(table, column)
  const format = isMoney(table, column.name) && column.name !== FULL_TERM_PREMIUM ? "" : formatSummary(column)
  if (format !== "") parts.push(format)
  return [...chargeParts(table, column), ...parts, ...formParts(form, table, column)].join(" · ")
}

export const components = (n: number) => `${n} ${n === 1 ? "component" : "components"}`

/** What removing a column or a table takes with it: the components showing it, the conditions testing it and the Imports and Exports using it. */
export function usedBy(shown: number, tested: number, used: number): string {
  const parts = shown > 0 ? [`shown in ${components(shown)}`] : []
  if (tested > 0) parts.push(`tested by the conditions of ${tested} ${tested === 1 ? "sheet, section or component" : "sheets, sections or components"}`)
  if (used > 0) parts.push(`used by ${used} ${used === 1 ? "Import or Export" : "Imports and Exports"}`)
  return parts.length > 2 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts.join(" and ")
}

/** What removing a column, or a table's columns (`what`), leaves in the `kept` Exports to a workbook of cells writing it: it, named as a problem. */
export function keptBy(kept: number, what: "it" | "its columns"): string {
  const writes = kept === 1 ? "An Export of cells writes" : `${kept} Exports of cells write`
  return `${writes} ${what} and ${kept === 1 ? "keeps" : "keep"} ${what === "it" ? "it" : "them"} as a problem until changed.`
}

/** The column's name or its label holds the search's text, whatever its case. */
export function columnMatches(column: SchemaColumn, text: string): boolean {
  const needle = text.toLowerCase()
  return column.name.toLowerCase().includes(needle) || column.label.toLowerCase().includes(needle)
}

/** A new table or column gets a placeholder name; selecting it lets typing replace it. */
export const selectAll = (e: FocusEvent<HTMLInputElement>) => e.target.select()

/** The props that focus a just-added name and select it, once. */
export type Fresh = { autoFocus: boolean; onFocus?: (e: FocusEvent<HTMLInputElement>) => void; onBlur: () => void }
