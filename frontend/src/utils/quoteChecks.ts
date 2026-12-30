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
 * an output's always are; and the premium of `transaction_details` is Required on every entry the
 * pipeline prices, as the fee is on a new quote, which the pipeline fills there. An MTA and a
 * cancellation have checks of their own, made whatever the sheets hide: that its effective date,
 * an MTA's rates and a cancellation's reason hold a value, that the date is a day the policy
 * covers, but on a cancellation from inception, which is dated by its policy, that the premium it
 * charges is known, and a cancellation's fee, and that a premium typed over has its reason. The rules of an input either takes from the version it
 * changes are not checked, and none of a cancellation's outputs is, as no pipeline runs on one.
 */
import type { FormSpec, SchemaColumn, SchemaTable } from "../api/types"
import type { ChargedAmounts } from "../api/types"
import type { PricedQuote } from "../api/workbench"
import { ENTRY_DETAILS, entryDetails, fromInception, hasInputs, isOutputColumn, lastDay, QUOTE_DETAILS, QUOTE_DETAILS_NAME, tableColumns, tableIndex, transactionType, type TransactionType } from "./quoteIdentity"
import { isLockedInput } from "./entryTyping"
import { amountCharged, chargedAmounts, FEE_CHARGED, FULL_TERM_PREMIUM, heldAmount, isPricedOn, isTransaction, OVERRIDE_REASON, PREMIUM_CHARGED, PREMIUM_OVERRIDE, REFUND_FEES } from "./transactionDetails"
import { dayText } from "./isoDate"
import { filled, isAllowed, isTyping, KEPT_KEY, rowFilled, typedValue, withPresetRows, type PricedRows, type RowsByTable } from "./sheetValues"
import { columnKey, quotedSchema, sheetVisibility } from "./sheetVisibility"
import { readTypedNumber, readTypedWhole, trimTyped } from "./typedNumbers"
import { readableName, type SampleRow, type SampleValue } from "./workbenchForm"
import { holdsOutput } from "./workbenchTables"

/** Which of a column's rules a check is of, the period a change's effective date is in, or that what a change charges is known. */
export type CheckKind = "required" | "range" | "allowed" | "validation" | "period" | "charged"

/** The first and last day of a period, as ISO text, each null where there is none to hold a date to. */
export type Period = readonly [first: string | null, last: string | null]

/**
 * The checks an entry has of its own by what it is, each column of `transaction_details` with its
 * checks, which come before those of the column's rules (`CHANGE_CHECKS`). An MTA's fee is what is
 * typed, so it is always known.
 */
export const CHANGE_CHECKS: Readonly<Record<TransactionType, Readonly<Record<string, readonly CheckKind[]>>>> = {
  quote: {},
  mta: { [ENTRY_DETAILS.effective_date]: ["required", "period"], [ENTRY_DETAILS.rates_basis]: ["required"], [PREMIUM_CHARGED]: ["charged"] },
  cancellation: {
    [ENTRY_DETAILS.effective_date]: ["required", "period"],
    [ENTRY_DETAILS.cancellation_reason]: ["required"],
    [PREMIUM_CHARGED]: ["charged"],
    [FEE_CHARGED]: ["charged"],
  },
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

/** Whether a typed cell passes a rule of its input `column` of `table`, as the server reads the value an entry of `type` holds for it (`heldAmount`). */
function typedPasses(kind: CheckKind, table: SchemaTable, column: SchemaColumn, type: TransactionType, value: SampleValue | undefined, rowHeld: boolean): boolean {
  // A tick box in a row holding anything is stored ticked or not, and false is a value; a
  // one-row table's row with nothing typed in it holds null.
  if (column.type === "bool") return rowHeld
  const text = typeof value === "string" ? trimTyped(value) : ""
  if (kind === "required") return text !== ""
  if (text === "") return true
  if (kind === "allowed") return isAllowed(column, text)
  const read = readTypedNumber(text) ?? (readTypedWhole(text) === null ? null : Number(readTypedWhole(text)))
  if (read === null) return false
  const number = heldAmount(table, column, type, read)
  return (column.min === null || number >= column.min) && (column.max === null || number <= column.max)
}

/** Whether a priced value passes a rule of its output column, read as the quote store keeps it (`holdsOutput`). */
function pricedPasses(kind: CheckKind, value: unknown): boolean {
  if (kind === "validation") return value === true
  // Required, the one other rule an output holds.
  return holdsOutput(value) && !(typeof value === "string" && value.trim() === "")
}

/** A many-row table's typed row as a check names it: its index's value as the server types it, a numbered index's its place on the sheet. */
function rowName(index: SchemaColumn, row: SampleRow, place: number): string {
  if (index.index === "numbered") return String(place + 1)
  const value = row[index.name]
  return typeof value === "string" ? String(typedValue(index.type, trimTyped(value))) : ""
}

/** A cell's text, null for none. */
const cellText = (row: SampleRow, name: string): string | null => {
  const value = row[name]
  return typeof value === "string" && trimTyped(value) !== "" ? trimTyped(value) : null
}

/** The days a change whose quote_details are `details` can take effect on: those its policy covers. */
export function changePeriod(form: Pick<FormSpec, "cover_ends">, details: SampleRow): Period {
  const expiry = cellText(details, QUOTE_DETAILS.expiry_date)
  return [cellText(details, QUOTE_DETAILS.inception_date), expiry === null ? null : lastDay(form, expiry)]
}

/** Whether `day` is within the period, an end that is null holding it to nothing; no day at all is, as Required asks for one. */
export const inPeriod = (day: string | null, [first, last]: Period): boolean => day === null || ((first === null || first <= day) && (last === null || day <= last))

/** What pricing a quote gave, as its checks read it: its output tables by name, which rows the quote holds of each, and what it charges (`chargedAmounts`). */
export interface CheckedPrice {
  tables: Readonly<Record<string, PricedRows>>
  rows_held: PricedQuote["rows_held"]
  charged: ChargedAmounts | null
}

/** `price`, a pricing's answer, as the checks read it; null for none. */
export const checkedPrice = (price: Pick<PricedQuote, "tables" | "rows_held" | "charge"> | null): CheckedPrice | null =>
  price === null ? null : { tables: price.tables, rows_held: price.rows_held, charged: price.charge && chargedAmounts(price.charge) }

/**
 * Every check of `form` on the `values` typed into its sheets and the `price` they were given
 * (null for none), passed or not.
 */
export function quoteChecks(form: FormSpec, values: RowsByTable, price: CheckedPrice | null): QuoteCheck[] {
  const { hidden, leftOut } = sheetVisibility(form, values)
  const type = transactionType(values)
  const period = changePeriod(form, values[QUOTE_DETAILS_NAME]?.[0] ?? {})
  const undated = fromInception(entryDetails(values))
  const rows = withPresetRows(form.schema, values)
  // The tables as a request holds them, without the columns the quote leaves out: a value typed
  // into one is stored nowhere, so it makes no row and fills none.
  const sent = new Map(quotedSchema(form.schema, leftOut).tables.map((table) => [table.name, table]))
  const checks: QuoteCheck[] = []
  for (const table of form.schema.tables) {
    const index = tableIndex(table)
    // Whether the store writes the row's cells: something is typed in a column it is sent.
    const written = (row: SampleRow | undefined): boolean => rowFilled(sent.get(table.name) ?? table, row)
    const typed = rows[table.name] ?? []
    const answered = price?.tables[table.name] ?? []
    const known = new Set((price?.rows_held[table.name] ?? []).map(String))
    const typedIn = (row: SampleRow): boolean => (sent.get(table.name) ?? table).inputs.some((column) => isTyping(column) && filled(row[column.name]))
    // The rows the quote holds: a one-row table's one, a many-row input table's filled
    // rows, each by its name, and a table of outputs alone's rows as pricing gave them.
    // `filled` is whether the store writes the row's cells, a tick box among them, `asked`
    // whether its inputs are asked about, and `rated` whether what is priced on it is.
    const held: { name: string; typed: SampleRow; filled: boolean; asked: boolean; rated: boolean; priced: Record<string, unknown> | undefined }[] = []
    if (table.rows === "one") {
      held.push({ name: "", typed: typed[0] ?? {}, filled: written(typed[0]), asked: true, rated: true, priced: answered[0] })
    } else if (index !== null && hasInputs(table)) {
      const names = typed.map((row, place) => rowName(index, row, place))
      const pricedOf = (name: string) => answered.find((candidate) => candidate[index.name] !== null && candidate[index.name] !== undefined && String(candidate[index.name]) === name)
      typed.forEach((row, place) => {
        const name = names[place]
        const priced = pricedOf(name)
        const shown = written(row)
        // A row holding values in store columns the form no longer holds is a row the store
        // keeps too, its cells empty.
        const kept = KEPT_KEY in row
        // The rows the quote holds are those its price says it does, whatever the sheets show of
        // one and the pipeline gave it, and any typed in since. One the sheets give a value
        // allowed since an MTA's policy was sold is no row of the MTA until then.
        const rated = known.has(name) || kept || (price === null ? shown : typedIn(row))
        if (shown || rated) held.push({ name, typed: row, filled: shown, asked: shown || kept, rated, priced })
      })
      // The sheets have no row for a value no longer allowed, so nothing typed on one is asked
      // about; but the quote holds it, and it was priced.
      if (index.index === "values") for (const name of known) if (!names.includes(name)) held.push({ name, typed: {}, filled: false, asked: false, rated: true, priced: pricedOf(name) })
    } else if (index !== null) {
      for (const row of answered) held.push({ name: String(row[index.name]), typed: {}, filled: true, asked: true, rated: true, priced: row })
    }
    const row = typed[0] ?? {}
    // From inception, a cancellation is dated the day its policy begins, whatever days that covers.
    const dated: Record<string, readonly CheckKind[]> = undated ? { [ENTRY_DETAILS.effective_date]: ["required"] } : {}
    // The reason is asked for once a change's premium is typed over.
    const reason: Record<string, readonly CheckKind[]> = type !== "quote" && cellText(row, PREMIUM_OVERRIDE) !== null ? { [OVERRIDE_REASON]: ["required"] } : {}
    const own: Readonly<Record<string, readonly CheckKind[]>> = isTransaction(table) ? { ...CHANGE_CHECKS[type], ...dated, ...reason } : {}
    // What an MTA without its premium charges is not worked out for want of it, which is asked for alone.
    const unpriced = type === "mta" && !pricedPasses("required", held[0]?.priced?.[FULL_TERM_PREMIUM])
    for (const column of tableColumns(table)) {
      const output = isOutputColumn(table, column)
      if (output && type === "cancellation") continue
      for (const kind of own[column.name] ?? []) {
        if (kind === "charged" && unpriced && amountCharged(price?.charged ?? null, column.name) === null) continue
        const check = { kind, table: table.name, column: column.name, rows: [] }
        if (kind === "period") checks.push({ ...check, passed: inPeriod(cellText(row, column.name), period), period })
        else checks.push({ ...check, passed: kind === "charged" ? amountCharged(price?.charged ?? null, column.name) !== null : cellText(row, column.name) !== null })
      }
      const off = !output && (hidden.has(columnKey(table.name, column.name)) || isLockedInput(table, column, type))
      const priced = isPricedOn(table, column.name, type)
      for (const kind of kinds(column, off, priced)) {
        const failing = held.filter((row) => (output ? row.rated : row.asked) && !(output || priced ? pricedPasses(kind, row.priced?.[column.name]) : typedPasses(kind, table, column, type, row.typed[column.name], row.filled)))
        checks.push({ kind, table: table.name, column: column.name, passed: failing.length === 0, rows: table.rows === "many" ? failing.map((row) => row.name) : [] })
      }
    }
  }
  return checks
}

/** Whether `a` and `b` are of one rule of one column. */
const sameRule = (a: QuoteCheck, b: QuoteCheck): boolean => a.kind === b.kind && a.table === b.table && a.column === b.column

/** Each check `after` fails that `before` does not, of the rows that fail it there alone (`_broken` in `src/haute/_quote_store/_amend_check.py`). */
export const newlyFailing = (before: readonly QuoteCheck[], after: readonly QuoteCheck[]): QuoteCheck[] =>
  after.flatMap((check) => {
    if (check.passed) return []
    const was = before.find((each) => sameRule(each, check))
    if (was === undefined || was.passed) return [check]
    const rows = check.rows.filter((row) => !was.rows.includes(row))
    return rows.length === 0 ? [] : [{ ...check, rows }]
  })

/** A price as the sheets show it. One an amendment leaves as it is was worked out before what is typed, so it carries the checks that breaks (`breaks`), which its own outputs pass. */
export interface ShownPrice extends PricedQuote {
  breaks?: readonly QuoteCheck[]
}

/** Every check of `form` on the `values` on the sheets and the `price` they show, those it says are broken failing. */
export function shownChecks(form: FormSpec, values: RowsByTable, price: ShownPrice | null): QuoteCheck[] {
  const breaks = price?.breaks ?? []
  return quoteChecks(form, values, checkedPrice(price)).map((check) => {
    const broken = breaks.find((each) => sameRule(each, check))
    return broken === undefined ? check : { ...check, passed: false, rows: [...new Set([...check.rows, ...broken.rows])] }
  })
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
  /** What the rule asks: `Needs a value`, `17 to 99`, `One of its allowed values`, `8 Aug 2026 to 31 Dec 2026`, a validation's message, or what to do about a charge that is not known. */
  rule: string
  /** The rows failing it, said: `Rows 2 and 5`; "" for none. */
  rows: string
}

/** What `check`, a rule of `column` of `table`, asks for. */
function ruleText(check: QuoteCheck, table: SchemaTable, column: SchemaColumn): string {
  if (check.kind === "required") return "Needs a value"
  if (check.kind === "charged") {
    const refund = table.inputs.find((held) => held.name === REFUND_FEES)
    return `Could not be worked out: ${check.column === FEE_CHARGED ? `untick ${refund?.label || readableName(REFUND_FEES)}` : "type what it charges"}`
  }
  if (check.kind === "allowed") return "One of its allowed values"
  if (check.kind === "validation") return column.validation_message
  if (check.period !== undefined) return periodText(check.period)
  return between(column.min === null ? null : bound(column.min), column.max === null ? null : bound(column.max))
}

export function checkLine(form: FormSpec, check: QuoteCheck): CheckLine {
  const table = form.schema.tables.find((held) => held.name === check.table) as SchemaTable
  const column = tableColumns(table).find((held) => held.name === check.column) as SchemaColumn
  const rows = check.rows.length === 0 ? "" : `${check.rows.length === 1 ? "Row" : "Rows"} ${check.rows.join(", ")}`
  return { name: `${table.name} · ${column.label || readableName(column.name)}`, rule: ruleText(check, table, column), rows }
}
