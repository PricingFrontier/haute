/**
 * The sample made an MTA or a cancellation in Preview (specs/workbench, The sample): the
 * dates either may take effect on, the version of the policy the change is priced from,
 * which is the sample as it was priced and what it was charged, and the sample made the change.
 * The previous version is held as a request holds it under `haute_previous`. Closed, the change
 * is a new quote again.
 */
import type { EntryCharge, FormSpec, SchemaTable } from "../api/types"
import type { PricedQuote } from "../api/workbench"
import {
  TRANSACTION_NAME,
  earliestChange,
  ENTRY_DETAILS,
  entryDetails,
  entryType,
  hasInputs,
  isEntryDetail,
  managedDetails,
  pricedOutputs,
  QUOTE_DETAILS,
  referenceName,
  transactionType,
  type RatesBasis,
  type TransactionType,
} from "./quoteIdentity"
import { isUntyped, keptWhole, typedOn } from "./entryTyping"
import { rowFilled, startingValue, withPresetRows } from "./sheetValues"
import { columnKey, sheetVisibility } from "./sheetVisibility"
import { isAmounts } from "./transactionAmounts"
import { withTyped, type SampleRow } from "./workbenchForm"
import { holdsOutput } from "./workbenchTables"

type PreviousVersion = NonNullable<FormSpec["previous"]>

/** Where a request holds the version an MTA or a cancellation changes (`PREVIOUS_KEY`). */
const PREVIOUS_KEY = "haute_previous"

/** What a quote already made is changed to. */
export type PolicyChange = Exclude<TransactionType, "new">

type Row = Readonly<Record<string, unknown>>

/** A request's rows of a table: one for a one-row table's object, none for a table it holds nothing of. */
const requestRows = (part: unknown): readonly Row[] => (Array.isArray(part) ? (part as Row[]) : part === null || part === undefined ? [] : [part as Row])

/** The first and last date a change of the quote may take effect on, and its inception, which a cancellation from it takes effect on whatever was changed since, as ISO dates. */
export interface ChangeDates {
  min: string
  max: string
  inception: string
}

/** What a change of the sample is asked for as it is made: when it takes effect, or on a cancellation that it is from inception; and an MTA's rates. */
export interface AskedOfChange {
  effective: string
  fromInception: boolean
  rates: RatesBasis
}

/**
 * The dates an MTA or a cancellation of the priced sample may take effect on: from the
 * earliest a change of it can (`earliestChange`) to its expiry. Null for a sample without
 * both of its policy's dates, and for a cancellation, which nothing changes.
 */
export function changeDates(price: Pick<PricedQuote, "sample">): ChangeDates | null {
  if (transactionType(price.sample) === "cancellation") return null
  const details = entryDetails(price.sample)
  const min = earliestChange(details)
  const max = details[QUOTE_DETAILS.expiry_date]
  const inception = details[QUOTE_DETAILS.inception_date]
  return typeof inception === "string" && min !== null && typeof max === "string" ? { min, max, inception } : null
}

/** The earliest day the change `form`'s sample is can take effect on; null for a new quote's. */
export const sampleEarliest = (form: Pick<FormSpec, "previous">): string | null => form.previous?.earliest ?? null

/**
 * The priced sample as the version of the policy a change is made from: what it held, what its
 * outputs of `transaction_details` came to when it is an MTA, and what each entry of its term
 * was charged, its own last, as the quote store reads them (`QuoteBook._version_held`).
 */
function pricedVersion(form: FormSpec, { sample, tables, charge }: PricedQuote, change: PolicyChange): PreviousVersion {
  const details = entryDetails(sample)
  const { [PREVIOUS_KEY]: _changed, [TRANSACTION_NAME]: transaction, ...inputs } = sample
  const [entry = {}] = requestRows(transaction)
  const amounts = form.schema.tables.find(isAmounts)
  const [answered = {}] = tables[TRANSACTION_NAME] ?? []
  const outputs = change === "mta" && amounts !== undefined ? pricedOutputs(amounts) : null
  return {
    inputs: { ...inputs, [TRANSACTION_NAME]: Object.fromEntries(Object.entries(entry).filter(([name]) => isEntryDetail(name))) },
    earliest: earliestChange(details),
    priced: outputs && Object.fromEntries(outputs.map(({ name }) => [name, holdsOutput(answered[name]) ? (answered[name] as number) : null])),
    charges: charge === null ? null : [...charge.term, ownEntry(charge, details)],
  }
}

/** The priced sample as an entry of its term: its place in it, the day it took effect, and what it charged, unless a field's charge is not known. */
function ownEntry({ lines, term }: EntryCharge, details: Row): EntryCharge["term"][number] {
  const known = lines.every((line) => line.charged !== null)
  const day = details[entryType(details[ENTRY_DETAILS.transaction_type]) === "new" ? QUOTE_DETAILS.inception_date : ENTRY_DETAILS.effective_date]
  return {
    option: term.length + 1,
    from: String(day),
    counted: known ? lines.filter((line) => line.in_total && line.charged !== 0).map((line) => line.field).sort() : null,
    amounts: known ? Object.fromEntries(lines.map((line) => [line.field, line.charged])) : null,
  }
}

/**
 * `form` with its sample, which `price` is the price of, made an MTA or a cancellation as
 * `asked`: its values as they are but for what says what the change is and what it charges,
 * which start as a new one's (`withStarting`), or as ticking **Cancelled from inception** leaves
 * them (`withTyped`), and the sample as priced the version it changes, in place of any it
 * changed itself.
 */
export function withPolicyChange(form: FormSpec, price: PricedQuote, change: PolicyChange, { effective, fromInception, rates }: AskedOfChange): FormSpec {
  const own = withStarting(form, withoutCells(form, (table, name) => typedOn(table, name) !== null), change)
  const row: SampleRow = { ...own[TRANSACTION_NAME]?.[0], [ENTRY_DETAILS.transaction_type]: change, [ENTRY_DETAILS.effective_date]: effective }
  if (change === "mta") row[ENTRY_DETAILS.rates_basis] = rates
  const sample = { ...own, [TRANSACTION_NAME]: [row] }
  const changed = { ...form, sample: change === "cancellation" ? asCancelled(form, sample) : sample, previous: pricedVersion(form, price, change) }
  if (change !== "cancellation" || !fromInception) return changed
  return { ...changed, sample: { ...changed.sample, ...withTyped(form.schema, changed.sample, TRANSACTION_NAME, 0, ENTRY_DETAILS.cancelled_from_inception, true) } }
}

/** `sample` with the defaults of what is typed of an entry's charges on one of `type`, which it holds nothing of. */
function withStarting(form: FormSpec, sample: FormSpec["sample"], type: TransactionType): FormSpec["sample"] {
  const table = form.schema.tables.find(isAmounts)
  if (table === undefined) return sample
  const [row = {}] = sample[TRANSACTION_NAME] ?? []
  const starting = Object.fromEntries(table.inputs.flatMap((column) => {
    const value = startingValue(table, column, type)
    return value === null ? [] : [[column.name, value]]
  }))
  return Object.keys(starting).length === 0 ? sample : { ...sample, [TRANSACTION_NAME]: [{ ...row, ...starting }] }
}

/** `form`'s sample without the cells of its schema's tables `gone` names, a table left holding nothing there with none. */
function withoutCells(form: FormSpec, gone: (table: SchemaTable, name: string, value: SampleRow[string]) => boolean): FormSpec["sample"] {
  const sample: FormSpec["sample"] = { ...form.sample }
  for (const table of form.schema.tables) {
    const rows = form.sample[table.name]
    if (rows === undefined) continue
    const left = rows.map((row) => Object.fromEntries(Object.entries(row).filter(([name, value]) => !gone(table, name, value))))
    if (isAmounts(table) && left.every((row) => Object.keys(row).length === 0)) delete sample[table.name]
    else sample[table.name] = left
  }
  return sample
}

/**
 * `form` with its sample, an MTA or a cancellation, a new quote again: what its sheets hold as
 * it is, without what said what the change was or what it charged (`isUntyped`) and the version
 * it changed, what a new quote is charged as one starts (`withStarting`), and an unticked box a
 * cancellation held as a cell of its own (`asCancelled`) no cell, as a new quote's.
 */
export const withoutPolicyChange = (form: FormSpec): FormSpec => ({
  ...form,
  sample: withStarting(
    form,
    withoutCells(form, (table, name, value) => value === false || isUntyped(table, name, "new") || (isAmounts(table) && name === ENTRY_DETAILS.transaction_type)),
    "new",
  ),
  previous: null,
})

/**
 * `sample`, made of `form`'s as a cancellation of it, each input as the version it cancels holds
 * it (`cells` with `whole`): every row priced of it, those an index of values gives among them,
 * without what the sheets hid of that version, which it leaves out, and with each of its unticked
 * boxes a cell of its own, as a cancellation's one left out holds nothing.
 */
function asCancelled(form: FormSpec, sample: FormSpec["sample"]): FormSpec["sample"] {
  const { hidden } = sheetVisibility(form, form.sample)
  // The app sets these itself, and Preview's sample holds none of them.
  const managed = managedDetails(referenceName(form))
  const priced = withPresetRows(form.schema, sample)
  const held: FormSpec["sample"] = { ...sample }
  for (const table of form.schema.tables) {
    const rows = priced[table.name]
    if (rows === undefined || !hasInputs(table)) continue
    const whole = keptWhole(table.name)
    const inputs = table.inputs.filter((column) => (whole ? !managed.has(column.name) && typedOn(table, column.name) === null : !hidden.has(columnKey(table.name, column.name))))
    const boxes = Object.fromEntries(inputs.filter((column) => column.type === "bool").map((column) => [column.name, false]))
    held[table.name] = rows.map((row) => {
      const cells = whole ? row : Object.fromEntries(Object.entries(row).filter(([name]) => !hidden.has(columnKey(table.name, name))))
      return rowFilled(table, cells) ? { ...boxes, ...cells } : cells
    })
  }
  return held
}
