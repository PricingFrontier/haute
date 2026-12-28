/**
 * The sample made an MTA or a cancellation in Preview (specs/workbench, The sample): the
 * dates either may take effect on, the version of the policy the change is priced from,
 * which is the sample as it was priced and what it was charged, and the sample made the change.
 * The previous version is held as a request holds it under `haute_previous`. Closed, the change
 * is a new quote again.
 */
import type { EntryCharge, FormSpec, SchemaTable } from "../api/types"
import type { PricedSample } from "../api/workbench"
import {
  TRANSACTION_NAME,
  ENTRY_DETAILS,
  entryDetails,
  entryType,
  hasInputs,
  lastDay,
  managedDetails,
  QUOTE_DETAILS,
  referenceName,
  transactionType,
  type RatesBasis,
  type TransactionType,
} from "./quoteIdentity"
import { keptWhole } from "./entryTyping"
import { rowFilled, startingValue, withPresetRows, type RowsByTable } from "./sheetValues"
import { columnKey, sameVisibility, sheetVisibility } from "./sheetVisibility"
import { isChargeColumn, isHauteColumn, isTransaction } from "./transactionDetails"
import { withTyped, type SampleRow, type SampleValue } from "./workbenchForm"

type PreviousVersion = NonNullable<FormSpec["previous"]>

/** Where a request holds the version an MTA or a cancellation changes (`PREVIOUS_KEY`). */
const PREVIOUS_KEY = "haute_previous"

/** What a quote already made is changed to. */
export type PolicyChange = Exclude<TransactionType, "quote">

type Row = Readonly<Record<string, unknown>>

/** A request's rows of a table: one for a one-row table's object, none for a table it holds nothing of. */
const requestRows = (part: unknown): readonly Row[] => (Array.isArray(part) ? (part as Row[]) : part === null || part === undefined ? [] : [part as Row])

/** The first and last date a change of the quote may take effect on, as ISO dates: its inception, and the last day it covers. */
export interface ChangeDates {
  min: string
  max: string
}

/** What a change of the sample is asked for as it is made: when it takes effect, or on a cancellation that it is from inception; and an MTA's rates. */
export interface AskedOfChange {
  effective: string
  fromInception: boolean
  rates: RatesBasis
}

/**
 * The dates an MTA or a cancellation of `form`'s priced sample may take effect on: any it
 * covers. Null for a sample without both of its policy's dates, and for a cancellation, which
 * nothing changes.
 */
export function changeDates(form: Pick<FormSpec, "cover_ends">, { priced }: Pick<PricedSample, "priced">): ChangeDates | null {
  if (transactionType(priced) === "cancellation") return null
  const details = entryDetails(priced)
  const inception = details[QUOTE_DETAILS.inception_date]
  const expiry = details[QUOTE_DETAILS.expiry_date]
  return typeof inception === "string" && typeof expiry === "string" ? { min: inception, max: lastDay(form, expiry) } : null
}

/**
 * The priced sample as the version of the policy a change is made from: what it was priced
 * holding, what an MTA's sheets hide of its policy among it, and what each entry of its term
 * charged, its own last, as the quote store reads them (`QuoteBook._version_held`).
 */
function pricedVersion({ priced, charge }: PricedSample): PreviousVersion {
  const details = entryDetails(priced)
  const { [PREVIOUS_KEY]: _changed, [TRANSACTION_NAME]: transaction, ...inputs } = priced
  const [entry = {}] = requestRows(transaction)
  return {
    inputs: { ...inputs, [TRANSACTION_NAME]: Object.fromEntries(Object.entries(entry).filter(([name]) => !isChargeColumn({ name: TRANSACTION_NAME }, name))) },
    charges: [...charge.term, ownEntry(charge, details)],
  }
}

/** The priced sample as an entry of its term: its place in it, the day it took effect, the full-term premium before and after it, and what it charged, unless its premium or its fee is not known. */
function ownEntry({ by_date, premium, fee, total, term }: EntryCharge, details: Row): EntryCharge["term"][number] {
  const day = details[entryType(details[ENTRY_DETAILS.transaction_type]) === "quote" ? QUOTE_DETAILS.inception_date : ENTRY_DETAILS.effective_date]
  const { before, after } = by_date.find(({ option }) => option === null) ?? premium
  const known = total !== null
  return {
    option: term.length + 1,
    from: String(day),
    full_term_before: before,
    full_term_after: after,
    premium_charged: known ? premium.charged : null,
    fee_charged: known ? fee.charged : null,
  }
}

/**
 * `form` with its sample, which `price` is the price of, made an MTA or a cancellation as
 * `asked`: its values as the version it changes holds them (`asStarted`, `asCancelled`) but for
 * `transaction_details`, which is the change's own and starts afresh (`startingTransaction`), or
 * as ticking **Cancelled from inception** leaves it (`withTyped`), and the sample as priced that
 * version, in place of any it changed itself.
 */
export function withPolicyChange(form: FormSpec, price: PricedSample, change: PolicyChange, { effective, fromInception, rates }: AskedOfChange): FormSpec {
  const row: SampleRow = { ...startingTransaction(form, change), [ENTRY_DETAILS.transaction_type]: change, [ENTRY_DETAILS.effective_date]: effective }
  if (change === "mta") row[ENTRY_DETAILS.rates_basis] = rates
  const sample = { ...form.sample, [TRANSACTION_NAME]: [row] }
  const changed = { ...form, sample: change === "cancellation" ? asCancelled(form, sample) : asStarted(form, sample), previous: pricedVersion(price) }
  if (change !== "cancellation" || !fromInception) return changed
  return { ...changed, sample: { ...changed.sample, ...withTyped(form.schema, changed.sample, TRANSACTION_NAME, 0, ENTRY_DETAILS.cancelled_from_inception, true) } }
}

/** The `transaction_details` cells a `change` of `form`'s starts with: its fee's default and those of the project's own columns; none without a form. */
export function startingTransaction(form: Pick<FormSpec, "schema"> | null, change: PolicyChange): SampleRow {
  const table = form?.schema.tables.find(isTransaction)
  const starts = (table?.inputs ?? []).map((column) => [column.name, startingValue(table as SchemaTable, column, change)] as const)
  return Object.fromEntries(starts.filter((start): start is [string, SampleValue] => start[1] !== null))
}

/**
 * `form` with its sample, an MTA or a cancellation, a new quote again: what its sheets hold as
 * it is, without the version it changed, but for `transaction_details`, where the project's own
 * columns hold what they did on that version; and an unticked box a cancellation held as a cell
 * of its own (`asCancelled`) no cell, as a new quote's.
 */
export function withoutPolicyChange(form: FormSpec): FormSpec {
  const [was = {}] = requestRows(form.previous?.inputs[TRANSACTION_NAME])
  const own: SampleRow = {}
  for (const { name } of form.schema.tables.find(isTransaction)?.inputs ?? []) {
    const value = was[name]
    if (isHauteColumn({ name: TRANSACTION_NAME }, name) || value === undefined || value === null || value === false) continue
    own[name] = value === true ? true : String(value)
  }
  const sample: FormSpec["sample"] = {}
  // Each table in its place, so what it holds is told from no other sample by the order of its tables.
  for (const [name, rows] of Object.entries(form.sample)) {
    if (name !== TRANSACTION_NAME) sample[name] = rows.map((row) => Object.fromEntries(Object.entries(row).filter(([, value]) => value !== false)))
    else if (Object.keys(own).length > 0) sample[name] = [own]
  }
  return { ...form, sample, previous: null }
}

/** `row` of the table `name` without its cells in the columns `leftOut`, but for Haute's own. */
const withoutCells = (name: string, row: SampleRow, leftOut: ReadonlySet<string>): SampleRow =>
  Object.fromEntries(Object.entries(row).filter(([column]) => keptWhole({ name }, { name: column }) || !leftOut.has(columnKey(name, column))))

/** `sample` with the rows of each input table that holds the policy as `made` of them, in its place. */
const withRows = (form: FormSpec, sample: RowsByTable, made: (table: SchemaTable, rows: readonly SampleRow[]) => SampleRow[]): FormSpec["sample"] =>
  Object.fromEntries(
    Object.entries(sample).map(([name, rows]) => {
      const table = form.schema.tables.find((each) => each.name === name)
      return [name, table === undefined || isTransaction(table) || !hasInputs(table) ? [...rows] : made(table, rows)]
    }),
  )

/**
 * `rows` of `table`, each as `cells` has it, on the sheets of a change of `form`'s sample, which leaves out
 * `leftOut`: with each of its unticked boxes a cell of its own (`cells` in
 * `src/haute/_quote_store/_rows.py`), as one with none is a box the version it changes holds nothing in.
 */
function withBoxes(form: FormSpec, table: SchemaTable, rows: readonly SampleRow[], leftOut: ReadonlySet<string>, cells: (row: SampleRow) => SampleRow): SampleRow[] {
  // The app sets these itself, and Preview's sample holds none of them.
  const managed = managedDetails(referenceName(form))
  const boxes = Object.fromEntries(
    table.inputs.filter((column) => column.type === "bool" && (keptWhole(table, column) ? !managed.has(column.name) : !leftOut.has(columnKey(table.name, column.name)))).map((column) => [column.name, false]),
  )
  return rows.map(cells).map((row) => (rowFilled(table, row) ? { ...boxes, ...row } : row))
}

/**
 * `sample`, made of `form`'s as an MTA of it, holding what the version it changes does: nothing in
 * a cell that version left out, such as the default on a sheet it hid, as the policy holds none
 * of it and an MTA showing it would be charged for it with nothing typed. One the MTA leaves out
 * too holds what it did on the sheets, for when it shows, where that changes nothing that shows:
 * all of them if together they change nothing, else each in turn that does not
 * (`with_hidden_defaults`). Each box the version holds unticked is a cell of its own (`withBoxes`).
 */
function asStarted(form: FormSpec, sample: FormSpec["sample"]): FormSpec["sample"] {
  const { leftOut } = sheetVisibility(form, form.sample)
  const holding = (kept: readonly string[]): FormSpec["sample"] => {
    const gone = new Set([...leftOut].filter((key) => !kept.includes(key)))
    return withRows(form, sample, (table, rows) => withBoxes(form, table, rows, leftOut, (row) => withoutCells(table.name, row, gone)))
  }
  const shown = sheetVisibility(form, holding([]))
  const changesNothing = (kept: readonly string[]): boolean => sameVisibility(sheetVisibility(form, holding(kept)), shown)
  const waiting = [...leftOut].filter((key) => shown.leftOut.has(key))
  if (changesNothing(waiting)) return holding(waiting)
  return holding(waiting.reduce<string[]>((kept, key) => (changesNothing([...kept, key]) ? [...kept, key] : kept), []))
}

/**
 * `sample`, made of `form`'s as a cancellation of it, each input but its own of
 * `transaction_details` as the version it cancels holds it (`cells` with `whole`): every row
 * priced of it, those an index of values gives among them, without what that version
 * leaves out, and with each of its unticked boxes a cell of its own (`withBoxes`).
 */
function asCancelled(form: FormSpec, sample: FormSpec["sample"]): FormSpec["sample"] {
  const { leftOut } = sheetVisibility(form, form.sample)
  return withRows(form, withPresetRows(form.schema, sample, false), (table, rows) => withBoxes(form, table, rows, leftOut, (row) => withoutCells(table.name, row, leftOut)))
}
