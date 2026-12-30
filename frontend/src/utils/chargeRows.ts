/**
 * The lines the charge panel of an MTA or a cancellation shows (specs/workbench): for an MTA the
 * premium of the term in the order of its dates, which comes to what the term is to be charged,
 * less what it was charged so far; for a cancellation the premium it gives back; the change's own
 * fee; and what a cancellation gives back of the fees the term was charged. What an entry charges
 * is stored as a charge, so what a cancellation gives back is below 0: its panel shows it as a
 * refund, and turns the sign of a refund typed over to store it.
 */
import type { EntryCharge } from "../api/types"
import { readTypedNumber } from "./typedNumbers"

/** An entry of the term an MTA is made in: the quote it began with, an MTA made before by its option, or the MTA itself, null; and the day it took effect, null while the MTA has none it can. */
export interface DatedEntry {
  entry: "quote" | number | null
  from: string | null
}

/** One line of the panel. */
export interface ChargeRow {
  of: "to-be-charged" | "so-far" | "premium" | "fee" | "fee-refunded" | DatedEntry
  /** What its columns before the last hold, null for an amount not known and undefined for a column the line leaves empty. */
  held: (number | null | undefined)[]
  /** What the line comes to, a refund as an amount given back; null while it is not known. */
  comes: number | null
  /** What the term was charged of an MTA's fee line so far, where it was any. */
  soFar?: number
  /** Why it could not be worked out, while nothing is typed over it. */
  why: string | null
}

const PREMIUM = { of: "premium" } as const
const OWN_FEE = { of: "fee" } as const
const FEE_REFUNDED = { of: "fee-refunded" } as const

/** An amount as a cancellation says it, a refund where it is stored as a charge, or the other way round. */
export const turned = (amount: number | null): number | null => (amount === null || amount === 0 ? amount : -amount)

/** A typed amount with its sign turned, as `turned` turns one; text that is no number as it is. */
export function turnedText(text: string): string {
  const number = readTypedNumber(text)
  return number === null ? text : String(turned(number))
}

/** What the term a change is made to was charged of `amount` for every entry of it, null while that of any is not known. */
function chargedSoFar(charge: EntryCharge | null, amount: "premium_charged" | "fee_charged"): number | null {
  const charged = charge?.term.map((entry) => entry[amount]) ?? []
  return charged.length === 0 || charged.includes(null) ? null : charged.reduce<number>((sum, each) => sum + (each ?? 0), 0)
}

/**
 * An MTA's lines, charged as `charge` says (null before it is worked out): each entry of the
 * term in the order of its dates, by the policy's full-term premium before and after it and what
 * the term is charged from its day; what those come to, what of it was charged so far, and what
 * is left, which the MTA charges; and its fee, 0 while none is typed.
 */
function mtaRows(charge: EntryCharge | null): ChargeRow[] {
  const charged = charge?.premium.charged ?? null
  const soFar = chargedSoFar(charge, "premium_charged")
  const fees = chargedSoFar(charge, "fee_charged")
  const sum = (of: ChargeRow["of"], comes: number | null, why: string | null = null): ChargeRow => ({ of, held: [undefined, undefined], comes, why })
  return [
    // The term began with its quote, which nothing in it is dated before.
    ...(charge?.by_date ?? []).map(({ option, from, before, after, total }, at) => ({
      of: { entry: at === 0 && option !== null ? ("quote" as const) : option, from },
      held: [at === 0 ? undefined : before, after],
      comes: total,
      why: null,
    })),
    sum("to-be-charged", soFar === null || charged === null ? null : soFar + charged),
    sum("so-far", soFar),
    sum("premium", charged, overWhy(charge)),
    { ...sum("fee", ownFee(charge)), ...(fees ? { soFar: fees } : {}) },
  ]
}

/**
 * A cancellation's lines: the return premium, by what the term was charged so far, its fee off it, and
 * what it refunds of the fees where the term was charged any, or where that is not known.
 */
function cancellationRows(charge: EntryCharge | null): ChargeRow[] {
  const premium = charge?.premium ?? null
  const fee = charge?.fee ?? null
  const refunded = fee !== null && (fee.why !== null || (fee.before ?? 0) !== 0)
  return [
    { ...PREMIUM, held: [premium?.before ?? null], comes: turned(premium?.charged ?? null), why: overWhy(charge) },
    { ...OWN_FEE, held: [undefined], comes: turned(ownFee(charge)), why: null },
    ...(refunded ? [{ ...FEE_REFUNDED, held: [fee.before], comes: turned(fee.worked_out), why: fee.why }] : []),
  ]
}

const overWhy = (charge: EntryCharge | null): string | null => (charge === null || charge.premium_override !== null ? null : charge.premium.why)
const ownFee = (charge: EntryCharge | null): number | null => (charge === null ? null : (charge.fee.after ?? 0))

/** The panel's lines for a `change`, charged as `charge` says (null before it is worked out). */
export const chargeRows = (change: "mta" | "cancellation", charge: EntryCharge | null): ChargeRow[] =>
  change === "mta" ? mtaRows(charge) : cancellationRows(charge)
