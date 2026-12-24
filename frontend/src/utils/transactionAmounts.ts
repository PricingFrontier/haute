/**
 * What each entry of the quotes charges, as every form's `transaction_details` holds it
 * (specs/workbench): Haute's own one-row table, after the columns saying what the entry is
 * (`ENTRY_COLUMNS`) a field for each amount and the columns Haute makes beside them. Each field
 * says how it is charged (`Charge`), an output priced by the pipeline or an input typed by the
 * underwriter; two are Haute's, the premium and the fee, which the pipeline fills on a new quote
 * though it is an input (`isPricedOn`). For each, Haute makes
 * `<field>_override`, typed over what it worked out, and `<field>_charged`, what the entry
 * charges; and once in the table `refund_fees`, `override_reason` and `total_charged`. The
 * server's rules are `src/haute/_workbench_amounts.py`, held to one set of examples with these
 * (`fixtures/transactionAmounts.json`). Who types which on which entry is `entryTyping`'s.
 */
import type { EntryCharge, SchemaColumn, SchemaTable } from "../api/types"
import { TRANSACTION_NAME, blankColumn, type Block, ENTRY_COLUMNS, identityNames, isEntryDetail, isOutputColumn, ownInputs, STORE_NAME_LENGTH, tableColumns, type TransactionType } from "./quoteIdentity"

/** How a field is charged: `term`, changed and refunded for the days left, or `once`, on the entries `on` names. */
export type Charge = NonNullable<SchemaColumn["charge"]>

type Table = Pick<SchemaTable, "name" | "inputs" | "outputs">

const OVERRIDE = "_override"
const CHARGED = "_charged"
export const REFUND_FEES = "refund_fees"
export const OVERRIDE_REASON = "override_reason"
export const TOTAL_CHARGED = `total${CHARGED}`
/** The decimal places every amount is rounded to until the project gives the premium others. */
const AMOUNT_DECIMALS = 2

/** The field whose decimal places are the table's (`PREMIUM`). */
export const PREMIUM = "full_term_premium"
/** What heads the premium until the project labels it, as the server's `StandardField` does. */
const PREMIUM_LABEL = "Full-term premium"
/** The fields every form's table holds, whose settings are Haute's (`STANDARD_FIELDS`). */
const STANDARD_FIELDS: ReadonlySet<string> = new Set([PREMIUM, "fee"])
/** The inputs the pipeline fills all the same, each on the entries here, and the underwriter types on the rest (`PRICED_INPUTS`). */
const PRICED_INPUTS: Readonly<Record<string, readonly TransactionType[]>> = { fee: ["new"] }

/** Whether `table` is Haute's own table of what each entry is and charges. */
export const isAmounts = (table: Pick<SchemaTable, "name">): boolean => table.name === TRANSACTION_NAME

/** Whether the column `name` of `table` is a field Haute gives every form's `transaction_details`. */
export const isStandardField = (table: Pick<SchemaTable, "name">, name: string): boolean => isAmounts(table) && STANDARD_FIELDS.has(name)

/** Whether the column `name` of `table` is one every form's `transaction_details` leads a block with and keeps: one saying what an entry is, or a field Haute gives it. */
export const isHauteColumn = (table: Pick<SchemaTable, "name">, name: string): boolean => isStandardField(table, name) || (isAmounts(table) && isEntryDetail(name))

/** The fields of `table`, its inputs then its outputs, each saying how it is charged; none for any other table. */
export const amountFields = (table: Table): SchemaColumn[] => tableColumns(table).filter((column) => column.charge !== null)

/** Whether the pipeline fills the field `column` of `table` on an entry of `type`: an output it is charged on, or one of `PRICED_INPUTS` (`priced_on`). */
export const isPricedOn = (table: Table, column: SchemaColumn, type: TransactionType): boolean =>
  column.charge !== null && isChargedOn(column.charge, type) && (isOutputColumn(table, column) || (isAmounts(table) && PRICED_INPUTS[column.name]?.includes(type) === true))

/** Whether the column `name` of `table` is an input the pipeline fills on some entry (`priced_inputs`). */
export const isPricedInput = (table: Pick<SchemaTable, "name">, name: string): boolean => isAmounts(table) && name in PRICED_INPUTS

/** Whether a field charged as `charge` says is typed on MTAs and on cancellations alike, so holds a default for each (`Charge.default_on_each`). */
export const hasDefaultOnEach = (charge: SchemaColumn["charge"]): boolean => charge !== null && charge.on.includes("mta") && charge.on.includes("cancellation")

/** The two columns Haute makes for the field `name`: the one typed over what it charges, and what it charges. The full-term premium's are `premium_override` and `premium_charged`, as neither is a full-term one (`stem_of`). */
export function madeFor(name: string): readonly [override: string, charged: string] {
  const stem = name === PREMIUM ? "premium" : name
  return [`${stem}${OVERRIDE}`, `${stem}${CHARGED}`]
}

/** What an entry charges by the columns of `transaction_details` that hold it, each null where it cannot be worked out (`charged_amounts`). */
export type ChargedAmounts = Readonly<Record<string, number | null>>

/** `charge`, an entry's as it was worked out, as `ChargedAmounts`; none for an entry not priced. */
export const chargedAmounts = (charge: EntryCharge | null): ChargedAmounts =>
  charge === null ? {} : { ...Object.fromEntries(charge.lines.map((line) => [madeFor(line.field)[1], line.charged])), [TOTAL_CHARGED]: charge.total }

/** A column Haute makes, and the field it is made for; null for one it makes once in the table. */
interface MadeColumn {
  name: string
  type: SchemaColumn["type"]
  field: string | null
}

/** The columns Haute makes for a table of `fields`, in their order (`made_columns`). */
const madeColumns = (fields: readonly string[]): MadeColumn[] => [
  ...fields.flatMap((field) => madeFor(field).map((name) => ({ name, type: "float" as const, field }))),
  { name: REFUND_FEES, type: "bool", field: null },
  { name: OVERRIDE_REASON, type: "str", field: null },
  { name: TOTAL_CHARGED, type: "float", field: null },
]

/** Whether `column` of `table` is one Haute makes in `transaction_details`, beside its fields. */
export const isMadeColumn = (table: Table, column: Pick<SchemaColumn, "name">): boolean =>
  isAmounts(table) && madeColumns(amountFields(table).map((field) => field.name)).some((made) => made.name === column.name)

/** How a column of the table is filled: by the underwriter, by the pipeline, or by Haute. */
export type AmountKind = "typed" | "priced" | "worked_out"

/** How the column `name` of the `transaction_details` `table` is filled; null for the quote's identity and any that is none of its (`amount_kind`). */
export function amountKind(table: Table, name: string): AmountKind | null {
  const fields = amountFields(table).map((field) => field.name)
  if (fields.includes(name)) return isOutputColumn(table, name) ? "priced" : "typed"
  if (!madeColumns(fields).some((made) => made.name === name)) return null
  return name.endsWith(CHARGED) ? "worked_out" : "typed"
}

/**
 * The entries an underwriter types the column `name` of the `transaction_details` `table` on;
 * none for one the pipeline or Haute fills, and null for one that is none of its. A field typed
 * on an MTA has its own box there, and one charged on cancellations alone is no charge of an
 * MTA's, so the override of either is typed on a cancellation alone (`amount_typed_on`).
 */
export function amountTypedOn(table: Table, name: string): readonly TransactionType[] | null {
  const kind = amountKind(table, name)
  if (kind !== "typed") return kind === null ? null : []
  if (name === REFUND_FEES) return ["cancellation"]
  const typed = amountFields(table).filter((field) => !isOutputColumn(table, field))
  const own = typed.find((field) => field.name === name)
  if (own !== undefined) return (own.charge?.on ?? []).filter((entry) => !isPricedOn(table, own, entry))
  const over = typed.find((field) => madeFor(field.name)[0] === name)
  return over?.charge?.on.some((entry) => entry !== "new") ? ["cancellation"] : ["mta", "cancellation"]
}

/**
 * Why a field of `table` cannot be named `name`, or null when it can: `name`, or a column Haute
 * makes from it, is one the table has beside the field `own` and its columns, whatever its case,
 * or is longer than a database keeps (`field_name_problem`). `reference` is the form's name for
 * the quote's reference.
 */
export function fieldNameProblem(table: Table, name: string, reference: string, own: string | null = null): string | null {
  const fields = amountFields(table).map((field) => field.name).filter((field) => field !== own)
  const names = [...identityNames(reference), ...ENTRY_COLUMNS.map(([held]) => held), ...fields, ...madeColumns(fields).map((made) => made.name)]
  const held = (column: string): string | undefined => names.find((each) => each.toLowerCase() === column.toLowerCase())
  const taken = held(name)
  if (taken !== undefined) return `${TRANSACTION_NAME} already has a column named ${taken}`
  for (const made of madeFor(name)) {
    const other = held(made)
    if (other !== undefined) return `Haute makes ${made} for a field named ${name}, and ${TRANSACTION_NAME} already has ${other}`
  }
  const [override] = madeFor(name)
  return override.length > STORE_NAME_LENGTH ? `${name} is too long: Haute makes ${override} for it, and a name is at most ${STORE_NAME_LENGTH} characters` : null
}

/** Whether an entry of `type` charges an amount of its own for a field charged as `charge` says; a cancellation refunds one over the term, which is none (`Charge.on_entry`). */
export const isChargedOn = (charge: Charge, type: TransactionType): boolean => (charge.charged === "term" ? type !== "cancellation" : charge.on.includes(type))

/** The number `text` writes, moved `places` decimal places up, as exactly as a number holds it. */
const moved = (text: string, places: number): number => {
  const [digits, exponent = "0"] = text.split("e")
  return Number(`${digits}e${Number(exponent) + places}`)
}

/**
 * `value` rounded to `places` decimal places, half away from zero, by the number it is written
 * as, not by the binary number that holds it: 1.005 to two is 1.01 (`rounded_amount`).
 */
export function roundedAmount(value: number, places: number): number {
  const whole = Math.round(moved(String(Math.abs(value)), places))
  // Never a negative nothing.
  return whole === 0 ? 0 : Math.sign(value) * moved(String(whole), -places)
}

/** What a `once` field of a block can be charged on, in the order it is offered: an output never on a cancellation, which no pipeline runs on (`ONCE_ON`). */
export const onceOn = (block: Block): readonly (readonly TransactionType[])[] => [["new"], ["mta"], ["new", "mta"], ...(block === "inputs" ? [["cancellation"] as const] : [])]

/** How a new field of a block is charged. */
export const newCharge = (block: Block): Charge => (block === "outputs" ? { charged: "term", on: [], in_total: true } : { charged: "once", on: ["new"], in_total: true })

/** Whether a field of `block` can be charged as `charge` says: over the term, an output alone, naming no entry; or once, on what `onceOn` offers (`charge_problem`). */
export const takesCharge = (block: Block, charge: Charge): boolean =>
  charge.charged === "term" ? block === "outputs" && charge.on.length === 0 : onceOn(block).some((on) => on.join() === charge.on.join())

/**
 * The `transaction_details` `table` with the columns saying what an entry is first, and those
 * Haute makes for its fields as they are now after them among its inputs, and every amount with the decimal places of the premium, as the
 * server makes them as a form loads (`raw_amounts`). A made column shows its numbers as its
 * field does, and the total as the premium does.
 */
export function withMadeColumns(table: SchemaTable): SchemaTable {
  const decimals = table.outputs.find((column) => column.name === PREMIUM)?.decimal_places ?? AMOUNT_DECIMALS
  const amount = (column: SchemaColumn): SchemaColumn => ({ ...column, decimal_places: decimals })
  const own = ownInputs(table)
  const inputs = own.filter((column) => column.charge !== null).map(amount)
  const outputs = table.outputs.map((column) => (column.name === PREMIUM ? { ...amount(column), label: column.label || PREMIUM_LABEL } : amount(column)))
  const fields = new Map([...outputs, ...inputs].map((field) => [field.name, field]))
  const made = madeColumns([...fields.keys()]).map(({ name, type, field }): SchemaColumn => {
    const shown = type === "float" ? fields.get(field ?? PREMIUM) : undefined
    const blank = blankColumn(name, type)
    return shown === undefined ? blank : { ...blank, number_format: shown.number_format, use_grouping: shown.use_grouping, decimal_places: decimals }
  })
  const entry = own.filter((column) => isEntryDetail(column.name) && column.charge === null)
  return { ...table, inputs: [...table.inputs.slice(0, table.inputs.length - own.length), ...entry, ...inputs, ...made], outputs }
}
