/**
 * What each entry of the quotes charges, as every form's `transaction_details` holds it
 * (specs/workbench): Haute's own one-row table, after the columns saying what the entry is
 * (`ENTRY_COLUMNS`) the eight that hold what it charges, the same in every project. The policy's
 * premium for the full term and the entry's fee; what the underwriter types over the premium,
 * why, and whether a cancellation refunds the fees; and, worked out by Haute, the premium and the
 * fee it charges and their total. The columns a project adds follow Haute's, and are any other
 * table's: nothing here charges one. The server's rules are `src/haute/_workbench_transaction.py`,
 * held to one set of examples with these (`fixtures/transactionDetails.json`). Who types which
 * column of Haute's two tables on which entry is `entryTyping`'s.
 */
import type { ChargedAmounts, EntryCharge, SchemaColumn, SchemaTable } from "../api/types"
import { TRANSACTION_NAME, isEntryDetail, type TransactionType } from "./quoteIdentity"

type Named = Pick<SchemaTable, "name">

/** The premium of the policy an entry holds, for the full term: Haute's one output, whose number format is every amount's (`FULL_TERM_PREMIUM`). */
export const FULL_TERM_PREMIUM = "full_term_premium"
/** What heads it until the project labels it (`FULL_TERM_PREMIUM_LABEL`). */
const FULL_TERM_PREMIUM_LABEL = "Full-term premium"
export const FEE = "fee"
export const PREMIUM_OVERRIDE = "premium_override"
export const OVERRIDE_REASON = "override_reason"
export const REFUND_FEES = "refund_fees"
export const PREMIUM_CHARGED = "premium_charged"
export const FEE_CHARGED = "fee_charged"
export const TOTAL_CHARGED = "total_charged"

/** The columns that hold what an entry charges, and the entries an underwriter types each on: none for one the pipeline or Haute fills (`CHARGE_TYPED_ON`). */
const CHARGE_TYPED_ON: Readonly<Record<string, readonly TransactionType[]>> = {
  [FULL_TERM_PREMIUM]: [],
  [FEE]: ["mta", "cancellation"],
  [PREMIUM_OVERRIDE]: ["mta", "cancellation"],
  [OVERRIDE_REASON]: ["mta", "cancellation"],
  [REFUND_FEES]: ["cancellation"],
  [PREMIUM_CHARGED]: [],
  [FEE_CHARGED]: [],
  [TOTAL_CHARGED]: [],
}
/** Those Haute works out (`WORKED_OUT`). */
const WORKED_OUT: ReadonlySet<string> = new Set([PREMIUM_CHARGED, FEE_CHARGED, TOTAL_CHARGED])
/** The amounts of money among them, which show their numbers as the premium does (`MONEY`). */
const MONEY: ReadonlySet<string> = new Set([FULL_TERM_PREMIUM, FEE, PREMIUM_OVERRIDE, ...WORKED_OUT])

/** Whether `table` is Haute's own table of what each entry is and charges. */
export const isTransaction = (table: Named): boolean => table.name === TRANSACTION_NAME

/** Whether the column `name` of `table` is one that holds what an entry charges (`CHARGE_NAMES`). */
export const isChargeColumn = (table: Named, name: string): boolean => isTransaction(table) && Object.hasOwn(CHARGE_TYPED_ON, name)

/** Whether the column `name` of `table` is one every form's `transaction_details` holds (`HAUTE_NAMES`): any other there is the project's own. */
export const isHauteColumn = (table: Named, name: string): boolean => isChargeColumn(table, name) || (isTransaction(table) && isEntryDetail(name))

/** Whether the column `name` of `table` is an amount of money of Haute's. */
export const isMoney = (table: Named, name: string): boolean => isTransaction(table) && MONEY.has(name)

/** Whether the column `name` of `table` is one Haute works out from the price. */
export const isChargeWorkedOut = (table: Named, name: string): boolean => isTransaction(table) && WORKED_OUT.has(name)

/** The entries an underwriter types the column `name` of `table` on, of those that hold what an entry charges; null for any other. */
export const chargeTypedOn = (table: Named, name: string): readonly TransactionType[] | null => (isChargeColumn(table, name) ? CHARGE_TYPED_ON[name] : null)

/** Whether the pipeline fills the column `name` of `table`, one that holds what an entry charges, on an entry of `type`: the premium but on a cancellation, which none runs on, and the fee on a new quote (`priced_on`). */
export const isPricedOn = (table: Named, name: string, type: TransactionType): boolean =>
  isTransaction(table) && ((name === FULL_TERM_PREMIUM && type !== "cancellation") || (name === FEE && type === "quote"))

/** Whether the column `name` of `table` is the fee, an input the pipeline fills on a new quote and an underwriter types on every other entry. */
export const isFee = (table: Named, name: string): boolean => isTransaction(table) && name === FEE

/** What `charge`, an entry's as it was worked out, says it charges, by the columns of `transaction_details` that hold it, each null where it is not known (`charged_amounts`). */
export const chargedAmounts = (charge: EntryCharge): ChargedAmounts => ({ [PREMIUM_CHARGED]: charge.premium.charged, [FEE_CHARGED]: charge.fee.charged, [TOTAL_CHARGED]: charge.total })

/** What the column `name` of `amounts` holds; null for any other column's, and while nothing is priced. */
export const amountCharged = (amounts: ChargedAmounts | null, name: string): number | null => amounts?.[name as keyof ChargedAmounts] ?? null

/**
 * `value` rounded to `places` decimal places, half away from zero, by the number it is written
 * as, not by the binary number that holds it: 1.005 to two is 1.01 (`rounded_amount`). Its digits
 * are read as they are written, for a number moved by a power of ten may itself round, and take
 * one just below a half up to it.
 */
export function roundedAmount(value: number, places: number): number {
  const [written, exponent = "0"] = String(Math.abs(value)).split("e")
  const [whole, part = ""] = written.split(".")
  const digits = whole + part
  // How many of the digits are kept; none of a number too small for any.
  const kept = whole.length + Number(exponent) + places
  if (kept < 0) return 0
  const cut = BigInt(digits.slice(0, kept).padEnd(kept, "0")) + (digits.charAt(kept) >= "5" ? 1n : 0n)
  // Never a negative nothing.
  return cut === 0n ? 0 : Math.sign(value) * Number(`${cut}e-${places}`)
}

/**
 * `value`, typed in `column` of `table` on an entry of `type`, as the entry holds it: an amount of
 * Haute's rounded to its places, but on a cancellation, which gives back what may have been
 * charged to more (`_record`).
 */
export const heldAmount = (table: Named, column: Pick<SchemaColumn, "name" | "decimal_places">, type: TransactionType, value: number): number =>
  type !== "cancellation" && isMoney(table, column.name) && column.decimal_places !== null ? roundedAmount(value, column.decimal_places) : value

/** The settings of how numbers show that every amount takes from the premium (`SHOWN_AS`). */
const SHOWN_AS = ["number_format", "decimal_places", "use_grouping"] as const satisfies ReadonlyArray<keyof SchemaColumn>

/**
 * Whether a column of Haute's in `transaction_details`, `name`, may take `patch`: its name, type
 * and place stay, how its numbers show is the premium's to say, always to some decimal places,
 * and the fee alone holds a default for cancellations.
 */
export function hauteColumnTakes(table: Named, name: string, patch: Partial<SchemaColumn>): boolean {
  if ((["name", "type", "index", "validation"] as const).some((key) => patch[key] !== undefined)) return false
  if (name !== FULL_TERM_PREMIUM && SHOWN_AS.some((key) => patch[key] !== undefined)) return false
  if (patch.decimal_places === null) return false
  return patch.cancellation_default === undefined || isFee(table, name)
}

/** The `transaction_details` `table` with every amount showing its numbers as the premium does, and the premium headed by Haute's label until it has one, as the server makes them as a form loads (`raw_transaction`). */
export function withAmountsShown(table: SchemaTable): SchemaTable {
  const premium = table.outputs.find((column) => column.name === FULL_TERM_PREMIUM)
  if (premium === undefined) return table
  const { number_format, decimal_places, use_grouping } = premium
  const shown = (column: SchemaColumn): SchemaColumn => (isMoney(table, column.name) ? { ...column, number_format, decimal_places, use_grouping } : column)
  return {
    ...table,
    inputs: table.inputs.map(shown),
    outputs: table.outputs.map((column) => (column === premium ? { ...premium, label: premium.label || FULL_TERM_PREMIUM_LABEL } : column)),
  }
}
