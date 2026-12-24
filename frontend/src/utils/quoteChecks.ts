/**
 * The checks a quote must pass to be marked final (specs/workbench), made on what the sheets
 * hold, the values typed and the price as last made, by the rules the server makes them by
 * on the quote as stored (`src/haute/_workbench_checks.py`), both held to
 * `__tests__/fixtures/quoteChecks.json`: one check for each rule a column holds, in the
 * schema's order. Required, on an input or an output, that the column holds a value; a
 * range, that a value held is within it; allowed values, that a value held is one of them,
 * compared as the column's type reads them; and a validation, a True/false output the
 * pipeline fills, that it holds true. A check passes when a one-row table's one row passes
 * it, or every row of a many-row table does, a table without rows passing; a failing check
 * of a many-row table names its rows by their index. An empty value passes a range and
 * allowed values. The rules of an input the sheets hide for the values are not checked;
 * an output's always are, and one of `transaction_details` is Required on the entries it is
 * charged on and no other, as the fee is on a new quote, which the pipeline fills there. An MTA and a cancellation have checks of their own, made whatever
 * the sheets hide: that its effective date, an MTA's rates and a cancellation's reason hold a
 * value, that the date is in the period a change can take effect in, that what it charges for
 * each field it can is known, and that anything typed over has its reason. The rules of an input
 * either takes from the version it changes are not checked, and none of a cancellation's outputs
 * is, as no pipeline runs on one.
 */
import type { FormSpec, SchemaColumn, SchemaTable } from "../api/types"
import type { PricedQuote } from "../api/workbench"
import { earliestChange, ENTRY_DETAILS, entryDetails, fromInception, hasInputs, isOutputColumn, QUOTE_DETAILS, QUOTE_DETAILS_NAME, tableColumns, tableIndex, transactionType, type TransactionType } from "./quoteIdentity"
import { isLockedInput } from "./entryTyping"
import { amountFields, chargedAmounts, type ChargedAmounts, isAmounts, isChargedOn, isPricedOn, madeFor, OVERRIDE_REASON, roundedAmount } from "./transactionAmounts"
import { dayText } from "./isoDate"
import { KEPT_KEY, rowFilled, typedIndexValue, withPresetRows, type PricedRows, type RowsByTable } from "./sheetValues"
import { columnKey, quotedSchema, sheetVisibility } from "./sheetVisibility"
import { readTypedNumber, readTypedWhole, trimTyped } from "./typedNumbers"
import { readableName, type SampleRow, type SampleValue } from "./workbenchForm"
import { holdsOutput } from "./workbenchTables"

/** Which of a column's rules a check is of, the period a change's effective date is in, or that a change has what it charges for a field. */
export type CheckKind = "required" | "range" | "allowed" | "validation" | "period" | "charged"

/** The first and last day of a period, as ISO text, each null where there is none to hold a date to. */
export type Period = readonly [first: string | null, last: string | null]

/** The checks an entry has of its own by what it is, each column of `transaction_details` with its checks, which come before those of the column's rules (`CHANGE_CHECKS`). */
export const CHANGE_CHECKS: Readonly<Record<TransactionType, Readonly<Record<string, readonly CheckKind[]>>>> = {
  new: {},
  mta: { [ENTRY_DETAILS.effective_date]: ["required", "period"], [ENTRY_DETAILS.rates_basis]: ["required"] },
  cancellation: { [ENTRY_DETAILS.effective_date]: ["required", "period"], [ENTRY_DETAILS.cancellation_reason]: ["required"] },
}

/** One rule of one column, and whether the quote passes it. */
export interface QuoteCheck {
  kind: CheckKind
  table: string
  column: string
  passed: boolean
  /** The rows of a many-row table failing it, each by its index's value as text; none for a one-row table. */
  rows: string[]
  /** A period's first and last day; no other check has one. */
  period?: Period
}

/**
 * The checks a column gives, in their order (`_kinds`): none of an index, and none of the rules
 * of an input the sheets hide. One `priced` is an amount the pipeline fills on the entry, which
 * is Required whatever hides it.
 */
function kinds(column: SchemaColumn, hidden: boolean, priced: boolean): CheckKind[] {
  if (column.index !== null) return []
  const given: CheckKind[] = []
  if (priced || (column.required && !hidden)) given.push("required")
  if (!hidden) {
    if (column.min !== null || column.max !== null) given.push("range")
    if (column.options.length > 0) given.push("allowed")
  }
  if (column.validation) given.push("validation")
  return given
}

/** Typed text as a number column's type reads it, to compare two values by: `01` and `1` one Integer. */
const typedSame = (column: SchemaColumn, text: string): string => {
  if (column.type !== "int" && column.type !== "float") return `text:${text}`
  const read = (column.type === "int" ? readTypedWhole(text) : null) ?? readTypedNumber(text)
  return read === null ? `text:${text}` : `number:${String(read)}`
}

/** Whether a typed cell passes a rule of its input `column` of `table`, as the server reads the value stored for it, an amount of `transaction_details` rounded as it is stored. */
function typedPasses(kind: CheckKind, table: SchemaTable, column: SchemaColumn, value: SampleValue | undefined, rowHeld: boolean): boolean {
  // A tick box in a row holding anything is stored ticked or not, and false is a value; a
  // one-row table's row with nothing typed in it holds null.
  if (column.type === "bool") return rowHeld
  const text = typeof value === "string" ? trimTyped(value) : ""
  if (kind === "required") return text !== ""
  if (text === "") return true
  if (kind === "allowed") return column.options.some((option) => typedSame(column, trimTyped(option)) === typedSame(column, text))
  const read = readTypedNumber(text) ?? (readTypedWhole(text) === null ? null : Number(readTypedWhole(text)))
  if (read === null) return false
  const number = isAmounts(table) && column.decimal_places !== null ? roundedAmount(read, column.decimal_places) : read
  return (column.min === null || number >= column.min) && (column.max === null || number <= column.max)
}

/**
 * Whether a priced value passes a rule of its output column, read as the quote store keeps it
 * (`holdsOutput`, the server's `finite_tables` before its checks): a number that is not
 * finite, which a JSON answer carries as a marker, is no value.
 */
function pricedPasses(kind: CheckKind, value: unknown): boolean {
  if (kind === "validation") return value === true
  // Required, the one other rule an output holds.
  return holdsOutput(value) && !(typeof value === "string" && value.trim() === "")
}

/** A many-row table's typed row as a check names it: its index's value as the server types it, a numbered index's its place on the sheet. */
function rowName(index: SchemaColumn, row: SampleRow, place: number): string {
  if (index.index === "numbered") return String(place + 1)
  const value = row[index.name]
  return typeof value === "string" ? String(typedIndexValue(index.type, trimTyped(value))) : ""
}

/**
 * The checks a change, an entry of `type`, has of `table`, its `transaction_details`, by column:
 * that each field it can charge has what it charges, and, once its `row` has anything typed
 * over, the reason (`_amount_checks`). A cancellation can refund any field, and an MTA charges
 * those over the term and those charged on one.
 */
function amountChecks(table: SchemaTable, row: SampleRow, type: TransactionType): Record<string, readonly CheckKind[]> {
  const fields = amountFields(table)
  const own: Record<string, readonly CheckKind[]> = {}
  for (const { name, charge } of fields) if (charge !== null && (type === "cancellation" || isChargedOn(charge, type))) own[madeFor(name)[1]] = ["charged"]
  if (fields.some(({ name }) => cellText(row, madeFor(name)[0]) !== null)) own[OVERRIDE_REASON] = ["required"]
  return own
}

/** A cell's text, null for none. */
const cellText = (row: SampleRow, name: string): string | null => {
  const value = row[name]
  return typeof value === "string" && trimTyped(value) !== "" ? trimTyped(value) : null
}

/**
 * The days a change whose quote_details are `details` can take effect on: from the later of its
 * policy's inception and `earliest`, the earliest day a change of the version it is made from
 * can (`earliestChange`), to its policy's expiry.
 */
export function changePeriod(details: SampleRow, earliest: string | null): Period {
  return [earliestChange({ inception_date: cellText(details, QUOTE_DETAILS.inception_date), effective_date: earliest }), cellText(details, QUOTE_DETAILS.expiry_date)]
}

/** Whether `day` is within the period, an end that is null holding it to nothing; no day at all is, as Required asks for one. */
export const inPeriod = (day: string | null, [first, last]: Period): boolean => day === null || ((first === null || first <= day) && (last === null || day <= last))

/** What pricing a quote gave, as its checks read it: its output tables by name, and what it charges (`chargedAmounts`). */
export interface CheckedPrice {
  tables: Readonly<Record<string, PricedRows>>
  charged: ChargedAmounts
}

/** `price`, a pricing's answer, as the checks read it; null for none. */
export const checkedPrice = (price: Pick<PricedQuote, "tables" | "charge"> | null): CheckedPrice | null =>
  price === null ? null : { tables: price.tables, charged: chargedAmounts(price.charge) }

/**
 * Every check of `form` on the `values` typed into its sheets and the `price` they were given
 * (null for none), passed or not; `earliest` is, on an MTA or a cancellation, the earliest day a
 * change of the version it is made from can take effect on, null when it is not known.
 */
export function quoteChecks(form: FormSpec, values: RowsByTable, price: CheckedPrice | null, earliest: string | null): QuoteCheck[] {
  const hidden = sheetVisibility(form, values).hidden
  const type = transactionType(values)
  const period = changePeriod(values[QUOTE_DETAILS_NAME]?.[0] ?? {}, earliest)
  // From inception, the date is the app's to set, and before any change made since.
  const undated = fromInception(entryDetails(values))
  const rows = withPresetRows(form.schema, values)
  // The tables as a request holds them, the columns the sheets hide left out: a value typed
  // into a hidden column is stored nowhere, so it makes no row and fills none.
  const sent = new Map(quotedSchema(form.schema, hidden).tables.map((table) => [table.name, table]))
  const checks: QuoteCheck[] = []
  for (const table of form.schema.tables) {
    const index = tableIndex(table)
    // Whether the store writes the row's cells: something is typed in a column it is sent.
    const written = (row: SampleRow | undefined): boolean => rowFilled(sent.get(table.name) ?? table, row)
    const typed = rows[table.name] ?? []
    const answered = price?.tables[table.name] ?? []
    // The rows the quote holds: a one-row table's one, a many-row input table's filled
    // rows, each by its name, and a table of outputs alone's rows as pricing gave them.
    // `filled` is whether the store writes the row's cells, a tick box among them.
    const held: { name: string; typed: SampleRow; filled: boolean; priced: Record<string, unknown> | undefined }[] = []
    if (table.rows === "one") {
      held.push({ name: "", typed: typed[0] ?? {}, filled: written(typed[0]), priced: answered[0] })
    } else if (index !== null && hasInputs(table)) {
      typed.forEach((row, place) => {
        // A row holding values in store columns the form no longer holds is a row the store
        // keeps too, its cells empty.
        const filled = written(row)
        if (!filled && !(KEPT_KEY in row)) return
        const name = rowName(index, row, place)
        held.push({ name, typed: row, filled, priced: answered.find((candidate) => candidate[index.name] !== null && candidate[index.name] !== undefined && String(candidate[index.name]) === name) })
      })
    } else if (index !== null) {
      for (const row of answered) held.push({ name: String(row[index.name]), typed: {}, filled: true, priced: row })
    }
    const row = typed[0] ?? {}
    const own: Readonly<Record<string, readonly CheckKind[]>> = isAmounts(table) && type !== "new" ? { ...CHANGE_CHECKS[type], ...amountChecks(table, row, type) } : {}
    for (const column of tableColumns(table)) {
      const output = isOutputColumn(table, column)
      if (output && type === "cancellation") continue
      for (const kind of own[column.name] ?? []) {
        if (kind === "period" && undated) continue
        const check = { kind, table: table.name, column: column.name, rows: [] }
        if (kind === "period") checks.push({ ...check, passed: inPeriod(cellText(row, column.name), period), period })
        else checks.push({ ...check, passed: kind === "charged" ? (price?.charged[column.name] ?? null) !== null : cellText(row, column.name) !== null })
      }
      const off = !output && (hidden.has(columnKey(table.name, column.name)) || isLockedInput(table, column, type))
      const priced = isPricedOn(table, column, type)
      for (const kind of kinds(column, off, priced)) {
        const failing = held.filter((row) => !(output || priced ? pricedPasses(kind, row.priced?.[column.name]) : typedPasses(kind, table, column, row.typed[column.name], row.filled)))
        checks.push({ kind, table: table.name, column: column.name, passed: failing.length === 0, rows: table.rows === "many" ? failing.map((row) => row.name) : [] })
      }
    }
  }
  return checks
}

/** A range's bound as its column shows a number. */
const bound = (value: number): string => value.toLocaleString()

/** What a value is held to, by the ends there are of it. */
const between = (low: string | null, high: string | null): string =>
  low !== null && high !== null ? `${low} to ${high}` : low !== null ? `At least ${low}` : `At most ${high ?? ""}`

/** The days a period holds a date to, in words. */
export const periodText = ([first, last]: Period): string => between(first === null ? null : dayText(first), last === null ? null : dayText(last))

/** A check in words, for the list: its table, its column's label and what it asks for. */
export interface CheckLine {
  /** `policy · Age`. */
  name: string
  /** What the rule asks: `Needs a value`, `17 to 99`, `One of its allowed values`, `8 Aug 2026 to 31 Dec 2026`, a validation's message, or a charge to be typed. */
  rule: string
  /** The rows failing it, said: `Rows 2 and 5`; "" for none. */
  rows: string
}

/** What `check`, a rule of `column`, asks for. */
function ruleText(check: QuoteCheck, column: SchemaColumn): string {
  if (check.kind === "required") return "Needs a value"
  if (check.kind === "charged") return "Could not be worked out: type what it charges"
  if (check.kind === "allowed") return "One of its allowed values"
  if (check.kind === "validation") return column.validation_message
  if (check.period !== undefined) return periodText(check.period)
  return between(column.min === null ? null : bound(column.min), column.max === null ? null : bound(column.max))
}

export function checkLine(form: FormSpec, check: QuoteCheck): CheckLine {
  const table = form.schema.tables.find((held) => held.name === check.table) as SchemaTable
  const column = tableColumns(table).find((held) => held.name === check.column) as SchemaColumn
  const rows = check.rows.length === 0 ? "" : `${check.rows.length === 1 ? "Row" : "Rows"} ${check.rows.join(", ")}`
  return { name: `${table.name} · ${column.label || readableName(column.name)}`, rule: ruleText(check, column), rows }
}
