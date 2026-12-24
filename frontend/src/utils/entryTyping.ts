/**
 * Who fills each column of Haute's own tables, and on which entries of the quotes
 * (specs/workbench): the columns of `transaction_details` that say what a change is and what it
 * charges are typed on some entries and empty on the others (`typedOn`), some
 * Haute works out (`isWorkedOut`), and an MTA or a cancellation takes the rest from the version
 * of the policy it changes (`isLockedInput`). The server's rules are `typed_on`, `worked_out`,
 * `request_inputs` and `locked_inputs` in `src/haute/_workbench_form.py`, held to one set of
 * examples with these. It imports neither `workbenchForm` nor `sheetVisibility`, which import it.
 */
import type { SchemaColumn, SchemaTable } from "../api/types"
import { TRANSACTION_NAME, type EntryDetailName, isEntryDetail, isManagedDetail, QUOTE_DETAILS, QUOTE_DETAILS_NAME, type TransactionType } from "./quoteIdentity"
import { amountKind, amountTypedOn, isMadeColumn, isPricedInput } from "./transactionAmounts"

type Table = Pick<SchemaTable, "name" | "inputs" | "outputs">
type Named = Pick<SchemaColumn, "name">

/** A rule a column of an entry's details may take in the schema (`DETAILS_TYPED`). */
export type DetailRule = "required" | "min" | "max" | "options" | "options_source" | "default_value"

/**
 * The columns that say what a change is, by name: the entries an underwriter types each on,
 * empty and taking no typing on any other, and the rules it takes (`CHANGE_DETAILS`).
 */
const CHANGE_DETAILS: Readonly<Partial<Record<EntryDetailName, { typedOn: readonly TransactionType[]; rules: readonly DetailRule[] }>>> = {
  effective_date: { typedOn: ["mta", "cancellation"], rules: [] },
  cancellation_reason: { typedOn: ["cancellation"], rules: ["options", "options_source"] },
  cancelled_from_inception: { typedOn: ["cancellation"], rules: [] },
  rates_basis: { typedOn: ["mta"], rules: [] },
}

/** The columns of quote_details an MTA and a cancellation take from the version of the policy each changes (`VERSION_DETAILS`). */
export const VERSION_DETAILS: ReadonlySet<string> = new Set([QUOTE_DETAILS.quote_name, QUOTE_DETAILS.inception_date, QUOTE_DETAILS.expiry_date])

/**
 * The columns of quote_details the app changes over a quote's life, which the quote store
 * keeps but no request holds (`QUOTE_DETAILS_STORE_ONLY`): changing one never leaves a stored
 * price that its stored inputs no longer give.
 */
const QUOTE_DETAILS_STORE_ONLY: ReadonlySet<string> = new Set([
  QUOTE_DETAILS.stage,
  QUOTE_DETAILS.assignee,
  QUOTE_DETAILS.archived,
  QUOTE_DETAILS.modified_date,
  QUOTE_DETAILS.modified_by,
  QUOTE_DETAILS.haute_version,
  QUOTE_DETAILS.validation_passed,
])

/** The entries the column `name` of an entry's details is typed on, for one saying what a change is; null for any other. */
const detailTypedOn = (name: string): readonly TransactionType[] | null => CHANGE_DETAILS[name as EntryDetailName]?.typedOn ?? null

/**
 * The entries an underwriter types the column `name` of `table` on, for one that says what a
 * change is or what an entry charges: on any other it is empty and takes no typing, and one
 * with none is filled by the pipeline or by Haute. Null for every other column (`typed_on`).
 */
export const typedOn = (table: Table, name: string): readonly TransactionType[] | null =>
  table.name !== TRANSACTION_NAME ? null : isEntryDetail(name) ? detailTypedOn(name) : amountTypedOn(table, name)

/** Whether the column `name` of `table` is typed on some entry and not on one of `type`, where it is empty (`untyped_inputs`). */
export function isUntyped(table: Table, name: string, type: TransactionType): boolean {
  const entries = typedOn(table, name)
  return entries !== null && entries.length > 0 && !entries.includes(type)
}

/**
 * Whether `column` of `table` is one Haute works out from the rest, among its inputs though
 * nobody types it and no request holds it: quote_details' `validation_passed`, and what each
 * field of `transaction_details` charges and their total (`worked_out`).
 */
export const isWorkedOut = (table: Table, column: Named): boolean =>
  table.name === QUOTE_DETAILS_NAME ? column.name === QUOTE_DETAILS.validation_passed : table.name === TRANSACTION_NAME && amountKind(table, column.name) === "worked_out"

/**
 * Whether no condition tests `column` of `table` or tests against it: one Haute works out,
 * which would change what the next check of the same values reads were it to decide what shows;
 * the fee, which the pipeline fills on a new quote, and the price decides nothing that shows
 * before it; or one it makes in `transaction_details` beside its fields (`_untested`).
 */
export const isUntested = (table: Table, column: Named): boolean => isWorkedOut(table, column) || isPricedInput(table, column.name) || isMadeColumn(table, column)

/** Whether the table `name` is one of Haute's, which a quote holds whole whatever its sheets hide (`kept_whole`). */
export const keptWhole = (name: string): boolean => name === QUOTE_DETAILS_NAME || name === TRANSACTION_NAME

/** The inputs of `table` a request holds: every one but those of quote_details the quote store keeps alone and those Haute works out (`request_inputs`). */
export const requestInputs = (table: Table): SchemaColumn[] =>
  keptWhole(table.name)
    ? table.inputs.filter((column) => !(table.name === QUOTE_DETAILS_NAME && QUOTE_DETAILS_STORE_ONLY.has(column.name)) && !isWorkedOut(table, column))
    : table.inputs

/**
 * Whether the input `column` of `table` takes no typing on an entry of `type` for what the
 * entry is: one that says what another entry is or charges (`typedOn`), or one it takes from
 * the version of the policy it changes, its name and policy dates on an MTA, and on a
 * cancellation every input but those that say what it is and what it charges (`locked_inputs`).
 */
export function isLockedInput(table: Table, column: Named, type: TransactionType): boolean {
  const entries = typedOn(table, column.name)
  if (entries !== null) return !entries.includes(type)
  if (type === "mta") return table.name === QUOTE_DETAILS_NAME && VERSION_DETAILS.has(column.name)
  return type === "cancellation"
}

/**
 * Whether `column` of `table` takes `rule`: of the columns of an entry's details, none the app sets does,
 * and those saying what a change is take their own (`details_rules`); a field of
 * `transaction_details` takes no allowed values, an amount typed as it is, and one the pipeline
 * fills, whose value is asked for on the entries it is charged on, none (`FIELD_TYPED`).
 */
export function takesRule(table: Table, column: Pick<SchemaColumn, "name">, rule: DetailRule): boolean {
  if (isManagedDetail(table, column)) return false
  if (table.name !== TRANSACTION_NAME) return true
  if (isEntryDetail(column.name)) return CHANGE_DETAILS[column.name]?.rules.includes(rule) ?? false
  return amountKind(table, column.name) === "typed" && rule !== "options" && rule !== "options_source"
}
