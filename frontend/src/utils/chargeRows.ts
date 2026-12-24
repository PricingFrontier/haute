/**
 * What the charge panel of an MTA or a cancellation shows of `transaction_details` (specs/workbench):
 * which of its fields have a line, in what order, which box each has, and how a cancellation says
 * an amount. A cancellation charges a fee of its own beside what it gives back of the term's, so
 * the two have a line each. What an entry charges is stored as a charge, so what a cancellation gives back is below
 * 0: its panel shows it as a refund, and turns the sign of a refund typed over to store it.
 */
import type { EntryCharge, SchemaColumn, SchemaTable } from "../api/types"
import { isOutputColumn } from "./quoteIdentity"
import { amountFields, amountTypedOn, isChargedOn, madeFor } from "./transactionAmounts"
import { readTypedNumber, trimTyped } from "./typedNumbers"
import type { PolicyChange } from "./policyChange"
import type { SampleRow } from "./workbenchForm"

/** What an entry charges for one field, as it was worked out. */
export type ChargeLine = EntryCharge["lines"][number]

/** A field's line on the panel, or one of a cancellation's two for a field it charges of its own. */
export interface ChargeRow {
  field: SchemaColumn
  /** What was worked out for it; null before anything is. */
  line: ChargeLine | null
  /** It says what the cancellation gives back of the field, under the line of what it charges. */
  refund: boolean
  /** It is typed on the entry, in a box of its own. */
  own: boolean
  /** What Haute works out for it takes an amount typed over. */
  over: boolean
}

export interface ChargeRows {
  /** The lines the total is made of: the fields over the term, then those charged once. */
  counted: ChargeRow[]
  /** Those outside the total, in the same order. */
  outside: ChargeRow[]
  /** An MTA's other fields charged once, each of which it can still give back or charge. */
  more: SchemaColumn[]
}

const typedText = (row: SampleRow, name: string): boolean => {
  const value = row[name]
  return typeof value === "string" && trimTyped(value) !== ""
}

/**
 * The lines of a `change` whose `transaction_details` `table` holds `typed`, charged as `charge`
 * says (null before it is worked out): every field over the term, every one charged on the entry,
 * any with an amount typed over it, those `added` to an MTA, and on a cancellation what is given
 * back of any the term was charged or whose refund is not known.
 */
export function chargeRows(table: SchemaTable, change: PolicyChange, charge: EntryCharge | null, typed: SampleRow, added: ReadonlySet<string>): ChargeRows {
  const lines = new Map((charge?.lines ?? []).map((line) => [line.field, line]))
  const rows: ChargeRow[] = []
  const more: SchemaColumn[] = []
  const fields = amountFields(table)
  const inOrder = [...fields.filter(({ charge: how }) => how?.charged === "term"), ...fields.filter(({ charge: how }) => how?.charged === "once")]
  for (const field of inOrder) {
    const how = field.charge
    if (how === null) continue
    const line = lines.get(field.name) ?? null
    const [override] = madeFor(field.name)
    const own = !isOutputColumn(table, field) && isChargedOn(how, change)
    // One whose refund could not be worked out needs its box even where the term was charged none.
    const given = typedText(typed, override) || (change === "cancellation" && line !== null && (line.why !== null || (line.before ?? 0) !== 0))
    if (own) rows.push({ field, line, refund: false, own, over: false })
    const over = amountTypedOn(table, override)?.includes(change) ?? false
    const shows = given || (!own && (isChargedOn(how, change) || how.charged === "term" || added.has(field.name)))
    if (shows && !(own && !over)) rows.push({ field, line, refund: own, own: false, over })
    else if (change === "mta" && !own && over) more.push(field)
  }
  const inTotal = ({ field }: ChargeRow) => field.charge?.in_total ?? true
  return { counted: rows.filter(inTotal), outside: rows.filter((row) => !inTotal(row)), more }
}

/** An amount as a cancellation says it, a refund where it is stored as a charge, or the other way round. */
export const turned = (amount: number | null): number | null => (amount === null || amount === 0 ? amount : -amount)

/** A typed amount with its sign turned, as `turned` turns one; text that is no number as it is. */
export function turnedText(text: string): string {
  const number = readTypedNumber(text)
  return number === null ? text : String(turned(number))
}
