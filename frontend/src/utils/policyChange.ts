/**
 * The sample made an MTA or a cancellation in Preview (specs/workbench, The sample): the
 * dates either may take effect on, the version of the policy the change is priced from,
 * which is the sample as it was priced, and the sample made the change. The previous version
 * is held as a request holds it under `haute_previous` and as the quote store keeps a quote:
 * a row for each input row, whatever the answer gave it, and none of the quote's identity.
 */
import type { FormSpec, SchemaTable } from "../api/types"
import { earliestChange, hasInputs, hasOutputs, identityNames, managedDetails, ownOutputs, QUOTE_DETAILS, QUOTE_DETAILS_NAME, referenceName, tableIndex, transactionType, type TransactionType } from "./quoteIdentity"
import { indexKey, rowFilled, valuesIndex, withPresetRows, type PricedRows } from "./sheetValues"
import { columnKey, sheetVisibility } from "./sheetVisibility"
import type { SampleRow } from "./workbenchForm"
import { holdsOutput } from "./workbenchTables"

type PreviousVersion = NonNullable<FormSpec["previous"]>

/** What a quote already made is changed to. */
export type PolicyChange = Exclude<TransactionType, "new">

/** What pricing the sample gave: the values it priced, as the server typed them, and its rows by table. */
interface Priced {
  readonly sample: Readonly<Record<string, unknown>>
  readonly tables: Readonly<Record<string, PricedRows>>
}

type Row = Readonly<Record<string, unknown>>

/** A request's rows of a table: one for a one-row table's object, none for a table it holds nothing of. */
const requestRows = (part: unknown): readonly Row[] => (Array.isArray(part) ? (part as Row[]) : part === null || part === undefined ? [] : [part as Row])

/** The first and last date a change of the quote may take effect on, as ISO dates. */
export interface ChangeDates {
  min: string
  max: string
}

/**
 * The dates an MTA or a cancellation of the priced sample may take effect on: from the
 * earliest a change of it can (`earliestChange`) to its expiry. Null for a sample without
 * both of its policy's dates, and for a cancellation, which nothing changes.
 */
export function changeDates(price: Priced): ChangeDates | null {
  const [details = {}] = requestRows(price.sample[QUOTE_DETAILS_NAME])
  if (transactionType({ [QUOTE_DETAILS_NAME]: [details] }) === "cancellation") return null
  const min = earliestChange(details)
  const max = details[QUOTE_DETAILS.expiry_date]
  return typeof details[QUOTE_DETAILS.inception_date] === "string" && min !== null && typeof max === "string" ? { min, max } : null
}

/** The earliest day the change `form`'s sample is can take effect on: its previous version's (`earliestChange`); null for a new quote's. */
export const sampleEarliest = (form: Pick<FormSpec, "previous">): string | null =>
  form.previous === null ? null : earliestChange(requestRows(form.previous.inputs[QUOTE_DETAILS_NAME])[0] ?? {})

/**
 * Why the change `form`'s sample is has no price: the version it changes holds a row whose value
 * its table's index no longer allows, which no sheet has a place for and the change would read
 * as taking off the policy (`unplaced_rows` on the server). Null while every row has one.
 */
export function unplacedRow(form: Pick<FormSpec, "previous" | "schema">): string | null {
  const unplaced = form.schema.tables.flatMap((table) => {
    const index = valuesIndex(table)
    if (index === null) return []
    const allowed = new Set(index.options.map((value) => indexKey(index, value)))
    return requestRows(form.previous?.inputs[table.name]).flatMap((row, at) => {
      const value = row[index.name]
      return value === null || value === undefined || allowed.has(indexKey(index, String(value))) ? [] : [`${table.name} row ${at + 1} (${String(value)})`]
    })
  })
  return unplaced.length === 0 ? null : `The previous version holds ${unplaced.join(", ")}, which the form no longer allows`
}

/** `table`'s outputs in the answer's `row`, each null where it gave none the quote store keeps. */
const keptOutputs = (table: SchemaTable, row: Row | undefined): Record<string, unknown> =>
  Object.fromEntries(ownOutputs(table).map(({ name }) => [name, holdsOutput(row?.[name]) ? row?.[name] : null]))

/** `table`'s priced rows as the quote store keeps them: one for each of its input rows, by its index, or the answer's own for a table of outputs alone. */
function keptRows(table: SchemaTable, inputs: readonly Row[], answer: PricedRows): Record<string, unknown> | Record<string, unknown>[] {
  const index = tableIndex(table)?.name
  if (index === undefined) return keptOutputs(table, answer[0])
  if (!hasInputs(table)) return answer.map((row) => keptOutputs(table, row))
  return inputs.map((typed) => ({
    [index]: typed[index],
    ...keptOutputs(table, answer.find((row) => String(row[index]) === String(typed[index]))),
  }))
}

/** The priced sample as the version of the policy a change is made from. */
export function pricedVersion(form: FormSpec, price: Priced): PreviousVersion {
  const identity = identityNames(referenceName(form))
  const withoutIdentity = (row: Row): Record<string, unknown> => Object.fromEntries(Object.entries(row).filter(([name]) => !identity.has(name)))
  const version: PreviousVersion = { inputs: {}, outputs: {} }
  for (const table of form.schema.tables) {
    const rows = requestRows(price.sample[table.name]).map(withoutIdentity)
    if (hasInputs(table)) version.inputs[table.name] = table.rows === "many" ? rows : (rows[0] ?? {})
    if (hasOutputs(table)) version.outputs[table.name] = keptRows(table, rows, price.tables[table.name] ?? [])
  }
  return version
}

/**
 * `form` with its sample, which `price` is the price of, made an MTA or a cancellation from
 * the ISO date `effective`: its values as they are but for what says what the change is, and
 * the sample as priced the version it changes, in place of any it changed itself.
 */
export function withPolicyChange(form: FormSpec, price: Priced, change: PolicyChange, effective: string): FormSpec {
  const [details = {}, ...rest] = form.sample[QUOTE_DETAILS_NAME] ?? []
  const row: SampleRow = { ...details, [QUOTE_DETAILS.transaction_type]: change, [QUOTE_DETAILS.effective_date]: effective }
  delete row[QUOTE_DETAILS.cancellation_reason]
  delete row[QUOTE_DETAILS.cancellation_fee]
  const sample = { ...form.sample, [QUOTE_DETAILS_NAME]: [row, ...rest] }
  return { ...form, sample: change === "cancellation" ? asCancelled(form, sample) : sample, previous: pricedVersion(form, price) }
}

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
    const whole = table.name === QUOTE_DETAILS_NAME
    const inputs = table.inputs.filter((column) => (whole ? !managed.has(column.name) : !hidden.has(columnKey(table.name, column.name))))
    const boxes = Object.fromEntries(inputs.filter((column) => column.type === "bool").map((column) => [column.name, false]))
    held[table.name] = rows.map((row) => {
      const cells = whole ? row : Object.fromEntries(Object.entries(row).filter(([name]) => !hidden.has(columnKey(table.name, name))))
      return rowFilled(table, cells) ? { ...boxes, ...cells } : cells
    })
  }
  return held
}
