/**
 * Who fills each column of Haute's own tables, and on which entries of the quotes
 * (specs/workbench): the columns of `transaction_details` that say what a change is and what it
 * charges are typed on some entries and empty on the others (`typedOn`), some
 * Haute works out (`isWorkedOut`), and an MTA or a cancellation takes the rest from the version
 * of the policy it changes (`isLockedInput`). The server's rules are `typed_on`, `worked_out`,
 * `request_inputs` and `locked_inputs` in `src/haute/_workbench_form.py`, held to one set of
 * examples with these. A column a project adds to `transaction_details` is none of these: it is
 * typed as any other table's is. It imports neither `workbenchForm` nor `sheetVisibility`, which import it.
 */
import type { SchemaColumn, SchemaTable } from "../api/types"
import { TRANSACTION_NAME, type EntryDetailName, isEntryDetail, isManagedDetail, QUOTE_DETAILS, QUOTE_DETAILS_NAME, type TransactionType } from "./quoteIdentity"
import { chargeTypedOn, isChargeColumn, isChargeWorkedOut, isFee, isHauteColumn, isTransaction } from "./transactionAmounts"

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

/** The rules the fee takes in the schema; no other column that holds what an entry charges takes one (`FEE_RULES`). */
const FEE_RULES: ReadonlySet<DetailRule> = new Set(["required", "min", "max", "default_value"])

/**
 * The entries an underwriter types the column `name` of `table` on, for one that says what a
 * change is or holds what an entry charges: on any other it is empty and takes no typing, and one
 * with none is filled by the pipeline or by Haute. Null for every other column (`typed_on`).
 */
export const typedOn = (table: Table, name: string): readonly TransactionType[] | null =>
  isTransaction(table) && isEntryDetail(name) ? (CHANGE_DETAILS[name]?.typedOn ?? null) : chargeTypedOn(table, name)

/** Whether the column `name` of `table` is typed on some entry and not on one of `type`, where it is empty (`untyped_inputs`). */
export function isUntyped(table: Table, name: string, type: TransactionType): boolean {
  const entries = typedOn(table, name)
  return entries !== null && entries.length > 0 && !entries.includes(type)
}

/**
 * Whether `column` of `table` is one Haute works out from the rest, among its inputs though
 * nobody types it and no request holds it: quote_details' `validation_passed`, and what an
 * entry charges in `transaction_details` (`worked_out`).
 */
export const isWorkedOut = (table: Table, column: Named): boolean =>
  table.name === QUOTE_DETAILS_NAME ? column.name === QUOTE_DETAILS.validation_passed : isChargeWorkedOut(table, column.name)

/**
 * Whether no condition tests `column` of `table` or tests against it: one Haute works out,
 * which would change what the next check of the same values reads were it to decide what shows;
 * or an input of `transaction_details` that holds what an entry charges, which the pipeline, the
 * underwriter or Haute fills by what the entry is. The premium for the full term is an output,
 * tested on the price as any other is (`_untested`).
 */
export const isUntested = (table: Table, column: Named): boolean =>
  isWorkedOut(table, column) || (isChargeColumn(table, column.name) && table.inputs.some((input) => input.name === column.name))

/** Whether the table `name` is one of Haute's own two (`is_hautes`). */
export const isHautes = (name: string): boolean => name === QUOTE_DETAILS_NAME || name === TRANSACTION_NAME

/** Whether `column` of `table` is one of Haute's own, which a quote holds whatever its sheets hide: every one of quote_details, and those of `transaction_details` the project did not add (`kept_whole`). */
export const keptWhole = (table: Pick<SchemaTable, "name">, column: Named): boolean => table.name === QUOTE_DETAILS_NAME || isHauteColumn(table, column.name)

/** The inputs of `table` a request holds: every one but those of quote_details the quote store keeps alone and those Haute works out (`request_inputs`). */
export const requestInputs = (table: Table): SchemaColumn[] =>
  isHautes(table.name)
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
 * and those saying what a change is take their own; of those that hold what an entry charges,
 * the fee alone does, but no allowed values; and every other column takes them all (`details_rules`).
 */
export function takesRule(table: Table, column: Pick<SchemaColumn, "name">, rule: DetailRule): boolean {
  if (isManagedDetail(table, column)) return false
  if (!isHauteColumn(table, column.name)) return true
  if (isEntryDetail(column.name)) return CHANGE_DETAILS[column.name]?.rules.includes(rule) ?? false
  return isFee(table, column.name) && FEE_RULES.has(rule)
}
