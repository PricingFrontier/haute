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
  managedDetails,
  QUOTE_DETAILS,
  referenceName,
  transactionType,
  type RatesBasis,
  type TransactionType,
} from "./quoteIdentity"
import { isUntyped, keptWhole, typedOn } from "./entryTyping"
import { rowFilled, startingValue, withPresetRows } from "./sheetValues"
import { columnKey, sheetVisibility } from "./sheetVisibility"
import { FEE, FULL_TERM_PREMIUM, isChargeColumn, isTransaction } from "./transactionAmounts"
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
 * The priced sample as the version of the policy a change is made from: what it held, the premium
 * it was priced at when the change is an MTA and what it charged is known, and what each entry of
 * its term charged, its own last, as the quote store reads them (`QuoteBook._version_held`).
 */
function pricedVersion({ sample, tables, charge }: PricedQuote, change: PolicyChange): PreviousVersion {
  const details = entryDetails(sample)
  const { [PREVIOUS_KEY]: _changed, [TRANSACTION_NAME]: transaction, ...inputs } = sample
  const [entry = {}] = requestRows(transaction)
  const premium = tables[TRANSACTION_NAME]?.[0]?.[FULL_TERM_PREMIUM]
  const counts = change === "mta" && charge !== null && charge.total !== null
  return {
    inputs: { ...inputs, [TRANSACTION_NAME]: Object.fromEntries(Object.entries(entry).filter(([name]) => !isChargeColumn({ name: TRANSACTION_NAME }, name))) },
    earliest: earliestChange(details),
    [FULL_TERM_PREMIUM]: counts && holdsOutput(premium) ? (premium as number) : null,
    charges: charge === null ? null : [...charge.term, ownEntry(charge, details)],
  }
}

/** The priced sample as an entry of its term: its place in it, the day it took effect, and what it charged, unless its premium or its fee is not known. */
function ownEntry({ premium, fee, total, term }: EntryCharge, details: Row): EntryCharge["term"][number] {
  const day = details[entryType(details[ENTRY_DETAILS.transaction_type]) === "new" ? QUOTE_DETAILS.inception_date : ENTRY_DETAILS.effective_date]
  const known = total !== null
  return { option: term.length + 1, from: String(day), premium_charged: known ? premium.charged : null, fee_charged: known ? fee.charged : null }
}

/**
 * `form` with its sample, which `price` is the price of, made an MTA or a cancellation as
 * `asked`: its values as they are but for what says what the change is and what it charges,
 * whose fee starts at its default, or as ticking **Cancelled from inception** leaves
 * them (`withTyped`), and the sample as priced the version it changes, in place of any it
 * changed itself.
 */
export function withPolicyChange(form: FormSpec, price: PricedQuote, change: PolicyChange, { effective, fromInception, rates }: AskedOfChange): FormSpec {
  const own = withoutCells(form, (table, name) => typedOn(table, name) !== null)
  const row: SampleRow = { ...own[TRANSACTION_NAME]?.[0], ...startingFee(form, change), [ENTRY_DETAILS.transaction_type]: change, [ENTRY_DETAILS.effective_date]: effective }
  if (change === "mta") row[ENTRY_DETAILS.rates_basis] = rates
  const sample = { ...own, [TRANSACTION_NAME]: [row] }
  const changed = { ...form, sample: change === "cancellation" ? asCancelled(form, sample) : sample, previous: pricedVersion(price, change) }
  if (change !== "cancellation" || !fromInception) return changed
  return { ...changed, sample: { ...changed.sample, ...withTyped(form.schema, changed.sample, TRANSACTION_NAME, 0, ENTRY_DETAILS.cancelled_from_inception, true) } }
}

/** The fee's cell as a `change` of `form`'s starts it, at its default for one; none without a default, or a form. */
export function startingFee(form: Pick<FormSpec, "schema"> | null, change: PolicyChange): SampleRow {
  const table = form?.schema.tables.find(isTransaction)
  const fee = table?.inputs.find((column) => column.name === FEE)
  const start = table === undefined || fee === undefined ? null : startingValue(table, fee, change)
  return start === null ? {} : { [FEE]: start }
}

/** `form`'s sample without the cells of its schema's tables `gone` names, a table left holding nothing there with none. */
function withoutCells(form: FormSpec, gone: (table: SchemaTable, name: string, value: SampleRow[string]) => boolean): FormSpec["sample"] {
  const sample: FormSpec["sample"] = { ...form.sample }
  for (const table of form.schema.tables) {
    const rows = form.sample[table.name]
    if (rows === undefined) continue
    const left = rows.map((row) => Object.fromEntries(Object.entries(row).filter(([name, value]) => !gone(table, name, value))))
    if (isTransaction(table) && left.every((row) => Object.keys(row).length === 0)) delete sample[table.name]
    else sample[table.name] = left
  }
  return sample
}

/**
 * `form` with its sample, an MTA or a cancellation, a new quote again: what its sheets hold as
 * it is, without what said what the change was or what it charged (`isUntyped`) and the version
 * it changed, and an unticked box a cancellation held as a cell of its own (`asCancelled`) no
 * cell, as a new quote's.
 */
export const withoutPolicyChange = (form: FormSpec): FormSpec => ({
  ...form,
  sample: withoutCells(form, (table, name, value) => value === false || isUntyped(table, name, "new") || (isTransaction(table) && name === ENTRY_DETAILS.transaction_type)),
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
    const inputs = table.inputs.filter((column) =>
      keptWhole(table, column) ? !managed.has(column.name) && typedOn(table, column.name) === null : !hidden.has(columnKey(table.name, column.name)),
    )
    const boxes = Object.fromEntries(inputs.filter((column) => column.type === "bool").map((column) => [column.name, false]))
    held[table.name] = rows.map((row) => {
      const cells = Object.fromEntries(Object.entries(row).filter(([name]) => keptWhole(table, { name }) || !hidden.has(columnKey(table.name, name))))
      return rowFilled(table, cells) ? { ...boxes, ...cells } : cells
    })
  }
  return held
}
