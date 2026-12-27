/**
 * The lines the charge panel of an MTA or a cancellation shows (specs/workbench): the premium,
 * with what it is made of on an MTA dated before others; the change's own fee; and on a
 * cancellation what it gives back of the fees the term was charged. What an entry charges is
 * stored as a charge, so what a cancellation gives back is below 0: its panel shows it as a
 * refund, and turns the sign of a refund typed over to store it.
 */
import type { EntryCharge } from "../api/types"
import { readTypedNumber } from "./typedNumbers"

/** What an MTA dated before others charges from one day on: from its own, or from that of a later one, by its option, whose charge it moves. */
export type ChargePart = Pick<EntryCharge["parts"][number], "option" | "from">

/** One line of the panel. */
export interface ChargeRow {
  of: "premium" | "fee" | "fee-refunded" | ChargePart
  /** What its columns before the last hold, null for an amount not known and undefined for a column the line leaves empty. */
  held: (number | null | undefined)[]
  /** What the line comes to, a refund as an amount given back; null while it is not known. */
  comes: number | null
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

/** What the term a change is made to was charged of `amount` by every entry of it, null while that of any is not known. */
function soFar(charge: EntryCharge | null, amount: "premium_charged" | "fee_charged"): number | null {
  const charged = charge?.term.map((entry) => entry[amount]) ?? []
  return charged.length === 0 || charged.includes(null) ? null : charged.reduce<number>((sum, each) => sum + (each ?? 0), 0)
}

/**
 * An MTA's lines, charged as `charge` says (null before it is worked out): its premium, by what
 * the term was charged so far and the full term before and after it; what that is made of, where
 * the MTA is dated before others and nothing is typed over it; and its fee, 0 while none is
 * typed. The full term before is the old details priced now, on the rates the MTA is at, so it is
 * not what was charged where the version was amended at its agreed price since.
 */
function mtaRows(charge: EntryCharge | null): ChargeRow[] {
  const premium = charge?.premium ?? null
  const parts = charge === null || charge.premium_override !== null ? [] : charge.parts
  return [
    { ...PREMIUM, held: [soFar(charge, "premium_charged"), premium?.before ?? null, premium?.after ?? null], comes: premium?.charged ?? null, why: overWhy(charge) },
    ...parts.map(({ option, from, before, after, charged }) => ({ of: { option, from }, held: [undefined, before, after], comes: charged, why: null })),
    { ...OWN_FEE, held: [soFar(charge, "fee_charged"), undefined, undefined], comes: ownFee(charge), why: null },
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
