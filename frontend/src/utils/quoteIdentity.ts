/**
 * The quote's identity (specs/workbench): its reference, under the name the form gives it,
 * and its option, `quote_option` in every form. quote_details holds them first; Haute adds
 * them and keeps them locked at the head of every other table's first block, a request gives
 * them in quote_details alone, and the sheets never show or test them there. The form names
 * the reference once, as quote_details' first column (`referenceName`); a table read with no
 * form to ask is led by the identity when its block starts with a bare Text column and a bare
 * Integer `quote_option`, whatever the first is named (`ledBy`). Also here: a table's two
 * blocks, its inputs and its outputs, as the server's `SchemaTable` reads them; and the columns
 * of an entry's details, by name, quote_details' and those of `transaction_details` that say what
 * the entry is, with those the app sets, which every request holds whatever the sheets hide. Who types which column on which entry is `entryTyping`'s. A table and a
 * column are known by their names (READ-23). Imported by `workbenchForm` and
 * `sheetVisibility` alike, which import each other, so it imports neither.
 */
import type { FormSpec, SchemaColumn, SchemaTable } from "../api/types"
import { dayBefore } from "./isoDate"

/**
 * The name of Haute's own input table of a quote's details, first in every form
 * (`haute._workbench_form.QUOTE_DETAILS_NAME`): the underwriter app keeps its row with each
 * quote, and its Quotes page lists them.
 */
export const QUOTE_DETAILS_NAME = "quote_details"

/**
 * The name of Haute's own table of what each entry of the quotes is and charges, second in every
 * form (`TRANSACTION_NAME` in `haute._workbench_transaction`): `ENTRY_COLUMNS` lead it, and what it
 * charges is `transactionDetails`'.
 */
export const TRANSACTION_NAME = "transaction_details"

/** The longest table or column name the quote store keeps whole (`STORE_NAME_LENGTH`). */
export const STORE_NAME_LENGTH = 63

/** The quote's option, the second column of its identity: its name in every form (`QUOTE_OPTION`). */
export const QUOTE_OPTION = "quote_option"

/**
 * The quote's reference's name until the project gives it its own (`DEFAULT_REFERENCE`): the
 * one place the view names it. Everything else reads the form's (`referenceName`).
 */
export const DEFAULT_REFERENCE = "quote_reference"

/**
 * quote_details' columns after the quote's reference, in order, as name and type
 * (`QUOTE_DETAILS_AFTER_REFERENCE`), a quote's administration; their names and structure are
 * Haute's. The reference, a Text, is the column before them, under the form's name for it
 * (`detailsColumns`).
 */
export const QUOTE_DETAILS_AFTER_REFERENCE = [
  [QUOTE_OPTION, "int"],
  ["quote_name", "str"],
  ["insured", "str"],
  ["broker", "str"],
  ["inception_date", "date"],
  ["expiry_date", "date"],
  ["is_renewal", "bool"],
  ["stage", "str"],
  ["assignee", "str"],
  ["archived", "bool"],
  ["created_date", "date"],
  ["created_by", "str"],
  ["modified_date", "date"],
  ["modified_by", "str"],
  ["haute_version", "str"],
  ["validation_passed", "bool"],
] as const satisfies ReadonlyArray<readonly [name: string, type: SchemaColumn["type"]]>

type QuoteDetailColumn = (typeof QUOTE_DETAILS_AFTER_REFERENCE)[number]

/** The name of a quote_details column of Haute's naming: any but the quote's reference, which the form names. */
export type QuoteDetailName = QuoteDetailColumn[0]

/**
 * Each quote_details column of Haute's naming, checked: `QUOTE_DETAILS.is_renewal` is
 * `is_renewal`, and a name the table no longer has does not compile. The quote's reference is
 * not among them: its name is the form's (`referenceName`).
 */
export const QUOTE_DETAILS = Object.fromEntries(QUOTE_DETAILS_AFTER_REFERENCE.map(([name]) => [name, name])) as {
  readonly [Column in QuoteDetailColumn as Column[0]]: Column[0]
}

/** The columns of `transaction_details` that say what an entry is, which lead it, as name and type (`ENTRY_COLUMNS`). */
export const ENTRY_COLUMNS = [
  ["transaction_type", "str"],
  ["effective_date", "date"],
  ["rates_basis", "str"],
  ["rating_date", "date"],
  ["cancelled_from_inception", "bool"],
  ["cancellation_reason", "str"],
] as const satisfies ReadonlyArray<readonly [name: string, type: SchemaColumn["type"]]>

/** The name of a column that says what an entry is. */
export type EntryDetailName = (typeof ENTRY_COLUMNS)[number][0]

/** Each column that says what an entry is, checked as `QUOTE_DETAILS` is. */
export const ENTRY_DETAILS = Object.fromEntries(ENTRY_COLUMNS.map(([name]) => [name, name])) as { readonly [Name in EntryDetailName]: Name }

/** Whether `name` is a column that says what an entry is (`ENTRY_NAMES`). */
export const isEntryDetail = (name: string): name is EntryDetailName => Object.hasOwn(ENTRY_DETAILS, name)

/** The table that holds the column `name` of an entry's details (`details_home`). */
export const detailsHome = (name: string): string => (isEntryDetail(name) ? TRANSACTION_NAME : QUOTE_DETAILS_NAME)

type Cells = Readonly<Record<string, unknown>>

/**
 * What an entry's `rows`, by table, say of it, by column name: its quote_details with the
 * columns of `transaction_details` that say what it is over them, which every rule that goes by
 * both reads (`entry_details`). A table's row is the row itself, as a request holds it, or the
 * one row of its list.
 */
export function entryDetails(rows: Cells): Record<string, unknown> {
  const row = (table: string): Cells => {
    const held = rows[table]
    return (Array.isArray(held) ? held[0] : held) ?? {}
  }
  const transaction = Object.entries(row(TRANSACTION_NAME)).filter(([name]) => isEntryDetail(name))
  return { ...row(QUOTE_DETAILS_NAME), ...Object.fromEntries(transaction) }
}

/** quote_details' columns, in order, as name and type: the quote's reference, a Text under `reference`, then Haute's own (`details_columns`). */
export const detailsColumns = (reference: string = DEFAULT_REFERENCE): ReadonlyArray<readonly [name: string, type: SchemaColumn["type"]]> => [
  [reference, "str"],
  ...QUOTE_DETAILS_AFTER_REFERENCE,
]

/** The columns of an entry's details after the reference that the underwriter app sets itself (`_MANAGED_AFTER_REFERENCE`). */
const MANAGED_AFTER_REFERENCE: readonly (QuoteDetailName | EntryDetailName)[] = [
  QUOTE_DETAILS.quote_option,
  ENTRY_DETAILS.transaction_type,
  ENTRY_DETAILS.rating_date,
  QUOTE_DETAILS.stage,
  QUOTE_DETAILS.assignee,
  QUOTE_DETAILS.archived,
  QUOTE_DETAILS.created_date,
  QUOTE_DETAILS.created_by,
  QUOTE_DETAILS.modified_date,
  QUOTE_DETAILS.modified_by,
  QUOTE_DETAILS.haute_version,
  QUOTE_DETAILS.validation_passed,
]

const managedByReference = new Map<string, ReadonlySet<string>>()

/**
 * The columns of an entry's details the underwriter app sets over whatever is typed, which take
 * no rules and are in every request whatever the sheets hide (`managed_details`): the quote's
 * reference, under `reference`, is one of them. The same set for the same name, so what
 * holds it compares equal from one reading to the next.
 */
export function managedDetails(reference: string): ReadonlySet<string> {
  const held = managedByReference.get(reference)
  if (held !== undefined) return held
  const made: ReadonlySet<string> = new Set([reference, ...MANAGED_AFTER_REFERENCE])
  managedByReference.set(reference, made)
  return made
}

/** What an entry of the quotes is: an option of its own, or a mid-term adjustment or a cancellation of one (`TransactionType`). */
export const TRANSACTION_TYPES = ["quote", "mta", "cancellation"] as const
export type TransactionType = (typeof TRANSACTION_TYPES)[number]

/**
 * The earliest day, as ISO text, a change of the version of a policy whose details
 * (`entryDetails`) are `details` can take effect on: its inception, or its own effective date when it is a change
 * itself, so changes are dated in the order they are made; null for one holding neither
 * (`earliest_change`).
 */
export function earliestChange(details: Readonly<Record<string, unknown>>): string | null {
  const days = [details[QUOTE_DETAILS.inception_date], details[ENTRY_DETAILS.effective_date]].filter((day): day is string => typeof day === "string" && day !== "")
  // ISO dates sort as the days they are.
  return days.length === 0 ? null : days.reduce((latest, day) => (day > latest ? day : latest))
}

/** When cover ends on a policy's expiry date: as that day ends, or as it starts (`CoverEnds`). */
export type CoverEnds = FormSpec["cover_ends"]

/**
 * The last day, as ISO text, covered by a policy of `form` that expires on `expiry`: that day, or
 * the one before it where cover ends as it starts (`FormSpec.last_day`).
 */
export const lastDay = (form: Pick<FormSpec, "cover_ends">, expiry: string): string => (form.cover_ends === "end_of_day" ? expiry : dayBefore(expiry))

/** Which day's rates an MTA is priced at, as `rates_basis` says it: its policy's inception's, or its own effective date's (`RATES_BASES`). */
export const RATES_BASES = ["Inception", "Effective date"] as const
export type RatesBasis = (typeof RATES_BASES)[number]

/**
 * The day, as ISO text, whose rates price the entry whose details are `details`: the
 * effective date on an MTA at the effective date's rates, and the inception date on every
 * other; null while that day is not given (`rating_date`).
 */
export function ratingDate(details: Readonly<Record<string, unknown>>): string | null {
  const effective = details[ENTRY_DETAILS.transaction_type] === "mta" && details[ENTRY_DETAILS.rates_basis] === RATES_BASES[1]
  const day = details[effective ? ENTRY_DETAILS.effective_date : QUOTE_DETAILS.inception_date]
  return typeof day === "string" && day !== "" ? day : null
}

/**
 * What `value`, a transaction_type cell, says an entry is: `quote` when there is none, and null
 * for anything that is none of the three (`entry_type`).
 */
export const entryType = (value: unknown): TransactionType | null =>
  value === undefined || value === null ? "quote" : (TRANSACTION_TYPES.find((type) => type === value) ?? null)

/** Whether the entry whose details are `details` cancels its policy from inception, as though it had never begun: the one change dated before those already made (`from_inception`). */
export const fromInception = (details: Readonly<Record<string, unknown>>): boolean =>
  entryType(details[ENTRY_DETAILS.transaction_type]) === "cancellation" && details[ENTRY_DETAILS.cancelled_from_inception] === true

/** What change `values`, a quote's rows by table, say it is; `quote` where the cell says none of the three. */
export const transactionType = (values: Cells): TransactionType => entryType(entryDetails(values)[ENTRY_DETAILS.transaction_type]) ?? "quote"

/**
 * The quote's identity at the head of every table but quote_details, as name and type: the
 * reference under `reference`, as quote_details names it, and the option (`identity_columns`).
 */
export const identityColumns = (reference: string): ReadonlyArray<readonly [name: string, type: SchemaColumn["type"]]> => [
  [reference, "str"],
  [QUOTE_OPTION, "int"],
]

/** How many columns the quote's identity is: its reference and its option. */
export const IDENTITY_LENGTH = 2

/** The identity's two names in a form whose reference is `reference`: what a column of a table's own cannot be named (`identity_names`). */
export const identityNames = (reference: string): ReadonlySet<string> => new Set([reference, QUOTE_OPTION])

const FIXED_DETAIL_NAMES: ReadonlySet<string> = new Set(QUOTE_DETAILS_AFTER_REFERENCE.map(([name]) => name))

/**
 * The name a quote_details table gives the quote's reference: its first column's, whatever
 * it is; null for one that holds no column, or starts with a column of Haute's own, which
 * holds no reference (`raw_reference`).
 */
const detailsReference = (details: Pick<SchemaTable, "inputs">): string | null => {
  const first = details.inputs[0]?.name
  return first === undefined || FIXED_DETAIL_NAMES.has(first) ? null : first
}

/**
 * The name `form` gives the quote's reference: quote_details' first column's, whatever it
 * is, and `quote_reference` while the schema holds no quote_details, or one holding no
 * reference, as before a form is read (`FormSchema.reference`). Every other table leads with
 * a column of this name.
 */
export function referenceName(form: Pick<FormSpec, "schema"> | null): string {
  const details = form?.schema.tables.find((table) => table.name === QUOTE_DETAILS_NAME)
  return (details === undefined ? null : detailsReference(details)) ?? DEFAULT_REFERENCE
}

/** A column named `name` of `type` with nothing of its own set, as Haute makes the identity's. */
export const blankColumn = (name: string, type: SchemaColumn["type"]): SchemaColumn => ({
  name,
  type,
  label: "",
  group: "",
  required: false,
  min: null,
  max: null,
  options: [],
  options_source: null,
  validation: false,
  validation_message: "",
  index: null,
  help: "",
  placeholder: "",
  default_value: "",
  cancellation_default: "",
  number_format: "general",
  decimal_places: null,
  use_grouping: true,
})

/** Whether `column` is the column named `name` of `type` as Haute makes it: nothing else set. */
const asHauteMakesIt = (column: SchemaColumn, name: string, type: SchemaColumn["type"]): boolean => {
  const blank = blankColumn(name, type)
  return (Object.keys(blank) as (keyof SchemaColumn)[]).every((key) => JSON.stringify(column[key]) === JSON.stringify(blank[key]))
}

/** A table's two blocks: its inputs, which an underwriter types, and its outputs, which pricing fills. */
export type Block = "inputs" | "outputs"
/** A table as the block helpers read it: its name and its two blocks. */
type Blocks = Pick<SchemaTable, "name" | "inputs" | "outputs">

/**
 * The quote's reference's name when `block` leads with the quote's identity as Haute makes
 * it: a Text column and `quote_option`, an Integer, neither holding anything else. Null
 * otherwise: a head column given a label or a rule is the table's own (`led_by`). The form
 * holds every table read so to the name quote_details gives the reference, and names one
 * that reads so under another among the schema's problems (`schemaProblems`).
 */
export function ledBy(block: readonly SchemaColumn[]): string | null {
  const [reference, option] = block
  if (reference === undefined || option === undefined) return null
  return asHauteMakesIt(reference, reference.name, "str") && asHauteMakesIt(option, QUOTE_OPTION, "int") ? reference.name : null
}

/** How many of the quote's identity columns lead `block`, a block of the table named `name`: both as Haute makes them, else none. */
const blockIdentity = (name: string, block: readonly SchemaColumn[]): number =>
  name !== QUOTE_DETAILS_NAME && ledBy(block) !== null ? IDENTITY_LENGTH : 0

/**
 * The name `table` holds the quote's reference under: quote_details' first column's; the
 * head of another table's first block when it leads with the quote's identity; null for a
 * table that leads with none (`table_reference`).
 */
export function tableReference(table: Blocks): string | null {
  if (table.name === QUOTE_DETAILS_NAME) return detailsReference(table)
  return ledBy(table.inputs) ?? ledBy(table.outputs)
}

/** A table's columns, its inputs then its outputs: what a reader of every column takes (`SchemaTable.columns`). */
export const tableColumns = (table: Pick<SchemaTable, "inputs" | "outputs">): SchemaColumn[] => [...table.inputs, ...table.outputs]

/** Whether `table`'s column of that name is one of its outputs (`SchemaTable.is_output`). */
export const isOutputColumn = (table: Pick<SchemaTable, "outputs">, column: Pick<SchemaColumn, "name"> | string): boolean => {
  const name = typeof column === "string" ? column : column.name
  return table.outputs.some((held) => held.name === name)
}

/** A table's inputs but the quote's identity Haute leads them with (`own_inputs`). */
export const ownInputs = (table: Blocks): SchemaColumn[] => table.inputs.slice(blockIdentity(table.name, table.inputs))

/** A table's outputs but the quote's identity Haute leads them with, a table of outputs alone's index among them (`own_outputs`). */
export const ownOutputs = (table: Blocks): SchemaColumn[] => table.outputs.slice(blockIdentity(table.name, table.outputs))

/** How a many-row table's index gets its values: numbered by Haute, typed, or a row for each of its allowed values (`IndexKind`). */
export type IndexKind = NonNullable<SchemaColumn["index"]>

/**
 * A table's index, the one column after the quote's identity keying a many-row table's rows,
 * whatever its kind: among its outputs while it is a table of outputs alone, else among its
 * inputs; null for a one-row table (`SchemaTable.index`).
 */
export const tableIndex = (table: Pick<SchemaTable, "inputs" | "outputs">): SchemaColumn | null =>
  tableColumns(table).find((column) => column.index !== null) ?? null

/** A table's own inputs but the index, whatever its kind: what an underwriter types into it beside the rows' keys (`typed_inputs`). */
export const typedInputs = (table: Blocks): SchemaColumn[] => ownInputs(table).filter((column) => !column.index)

/** A table's own outputs but the index: what pricing fills (`priced_outputs`). */
export const pricedOutputs = (table: Blocks): SchemaColumn[] => ownOutputs(table).filter((column) => !column.index)

/** Whether a table is an input table: it holds an input an underwriter types (`has_inputs`). */
export const hasInputs = (table: Blocks): boolean => typedInputs(table).length > 0

/** Whether a table is an output table: it holds an output pricing fills, the index never one (`has_outputs`). */
export const hasOutputs = (table: Blocks): boolean => pricedOutputs(table).length > 0

/**
 * Whether a table is one of outputs alone: it holds an output pricing fills and no input an
 * underwriter types, so a many-row one holds its index among its outputs (`outputs_alone`).
 */
export const outputsAlone = (table: Blocks): boolean => hasOutputs(table) && !hasInputs(table)

/**
 * How many of the quote's identity columns lead `table`'s first block: both when the first
 * two of its inputs, or of its outputs, are the identity as Haute makes it (`holds_identity`),
 * else none, as in quote_details. A column of either name anywhere else, or changed, is the
 * table's own: a clash the schema's problems name, which the analyst renames.
 */
export function identityCount(table: Blocks): number {
  return Math.max(blockIdentity(table.name, table.inputs), blockIdentity(table.name, table.outputs))
}

/** Whether `column` of `table` is one of the quote's identity columns Haute keeps at the head of a block. */
export const isIdentityColumn = (table: Blocks, column: Pick<SchemaColumn, "name">): boolean =>
  [...table.inputs.slice(0, blockIdentity(table.name, table.inputs)), ...table.outputs.slice(0, blockIdentity(table.name, table.outputs))].some(
    (held) => held.name === column.name,
  )

/**
 * Whether `column` of `table` is one of the quote's identity columns as the table holds
 * them, which key its rows: quote_details' reference and option, and those Haute keeps at the
 * head of any other table's block (`isIdentityColumn`).
 */
export const isQuoteKey = (table: Blocks, column: Pick<SchemaColumn, "name">): boolean =>
  table.name === QUOTE_DETAILS_NAME ? column.name === tableReference(table) || column.name === QUOTE_OPTION : isIdentityColumn(table, column)

/**
 * Whether `column` of `table` is one the underwriter app sets itself: of the columns of an
 * entry's details in the table that holds them, those managed, the reference under the table's
 * own name for it (`managedDetails`).
 */
export const isManagedDetail = (table: Blocks, column: Pick<SchemaColumn, "name">): boolean =>
  table.name === detailsHome(column.name) && managedDetails(tableReference(table) ?? DEFAULT_REFERENCE).has(column.name)

/** A table's columns the sheets can show and test: its own inputs then its own outputs, the quote's identity left out. */
export const sheetColumns = (table: Blocks): SchemaColumn[] => [...ownInputs(table), ...ownOutputs(table)]

/** `block` without the quote's identity as Haute makes it under `reference` at its head (`_without_raw_identity`). */
const withoutIdentity = (block: readonly SchemaColumn[], reference: string): SchemaColumn[] => block.slice(ledBy(block) === reference ? IDENTITY_LENGTH : 0)

/**
 * `table` with the quote's identity at the head of its first block, the reference under
 * `reference`, the form's name for it, as the server's before-validator places it
 * (`_gives_every_table_the_quote_identity`): taken from the head of either block, then given
 * at the head of its inputs while it has inputs of its own (its index among them) or no
 * outputs, else at the head of its outputs; a table holding a column of its own under either
 * name goes without it, and quote_details is left as it is. A head that reads as the identity
 * under another name is none of the form's, so it stays, a column of the table's own named
 * `quote_option` with it: the schema's problems name it. The table itself while nothing moves.
 */
export function withIdentityPlaced<T extends Blocks>(table: T, reference: string): T {
  if (table.name === QUOTE_DETAILS_NAME) return table
  const inputs = withoutIdentity(table.inputs, reference)
  const outputs = withoutIdentity(table.outputs, reference)
  const names = identityNames(reference)
  const identity = (): SchemaColumn[] => identityColumns(reference).map(([name, type]) => blankColumn(name, type))
  const placed =
    [...inputs, ...outputs].some((column) => names.has(column.name))
      ? { inputs, outputs }
      : inputs.length > 0 || outputs.length === 0
        ? { inputs: [...identity(), ...inputs], outputs }
        : { inputs, outputs: [...identity(), ...outputs] }
  const same = (a: readonly SchemaColumn[], b: readonly SchemaColumn[]) => a.length === b.length && a.every((column, at) => column.name === b[at].name)
  return same(placed.inputs, table.inputs) && same(placed.outputs, table.outputs) ? table : { ...table, ...placed }
}
