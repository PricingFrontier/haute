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
  lastDay,
  QUOTE_DETAILS,
  transactionType,
  type RatesBasis,
  type TransactionType,
} from "./quoteIdentity"
import { keptWhole } from "./entryTyping"
import { startingValue } from "./sheetValues"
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
 * `asked`: the sample as priced is the version it changes, in place of any it changed itself, and
 * what it holds is all that version does, in the cells the server gives of it (`cells`), never what
 * is on the version's own sheets, which hide some of that and hold what they left out of the price.
 * `transaction_details` is the change's own and starts afresh (`startingTransaction`), or as
 * ticking **Cancelled from inception** leaves it (`withTyped`).
 */
export function withPolicyChange(form: FormSpec, price: PricedSample, change: PolicyChange, { effective, fromInception, rates }: AskedOfChange): FormSpec {
  const row: SampleRow = { ...startingTransaction(form, change), [ENTRY_DETAILS.transaction_type]: change, [ENTRY_DETAILS.effective_date]: effective }
  if (change === "mta") row[ENTRY_DETAILS.rates_basis] = rates
  const changed = { ...form, sample: withHiddenDefaults(form, { ...price.cells, [TRANSACTION_NAME]: [row] }), previous: pricedVersion(price) }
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
 * columns hold what they did on that version; and an unticked box, which a change holds as a cell
 * of its own (`cells`), no cell, as a new quote's.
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

/** A cell of a one-row table at its column's default: the table, the column and the default. */
type Start = readonly [table: string, column: string, value: SampleValue]

/** `sample` with each of `starts` in its cell. */
function withStarts(sample: FormSpec["sample"], starts: readonly Start[]): FormSpec["sample"] {
  const filled = { ...sample }
  for (const [table, column, value] of starts) filled[table] = [{ ...filled[table]?.[0], [column]: value }]
  return filled
}

/**
 * `sample`, a change of `form`'s, with each cell its sheets leave out and the version it changes holds nothing in at its
 * column's default, for when it shows, as the app opens one (`with_hidden_defaults` in
 * `src/haute/_quote_store/_rows.py`): all of them if together they change nothing that shows, else each in turn that does not.
 */
function withHiddenDefaults(form: FormSpec, sample: FormSpec["sample"]): FormSpec["sample"] {
  const shown = sheetVisibility(form, sample)
  const waiting = form.schema.tables.flatMap((table) =>
    table.inputs.flatMap((column): Start[] => {
      const start = startingValue(table, column)
      const leftOut = !keptWhole(table, column) && shown.leftOut.has(columnKey(table.name, column.name))
      return start !== null && leftOut && sample[table.name]?.[0]?.[column.name] === undefined ? [[table.name, column.name, start]] : []
    }),
  )
  const changesNothing = (filled: FormSpec["sample"]): boolean => sameVisibility(sheetVisibility(form, filled), shown)
  const every = withStarts(sample, waiting)
  if (changesNothing(every)) return every
  return waiting.reduce((filled, start) => {
    const tried = withStarts(filled, [start])
    return changesNothing(tried) ? tried : filled
  }, sample)
}
