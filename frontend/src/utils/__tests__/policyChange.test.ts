/**
 * The priced sample made an MTA or a cancellation (specs/workbench): the version it changes
 * is the sample as it was priced and charged, held to the server's reading of it by a shared
 * fixture (`tests/test_workbench_previous.py`), with the dates a change may take effect on.
 */
import { describe, expect, it } from "vitest"
import type { FormSpec, SchemaColumn } from "../../api/types"
import type { PricedQuote } from "../../api/workbench"
import { changeDates, sampleEarliest, withoutPolicyChange, withPolicyChange, type AskedOfChange } from "../policyChange"
import cancelled from "./fixtures/policyCancelled.json"
import fixture from "./fixtures/policyChange.json"

const form = fixture.form as unknown as FormSpec
const price = fixture.price as unknown as PricedQuote
/** A change from the ISO date `effective`, at inception's rates. */
const on = (effective: string): AskedOfChange => ({ effective, fromInception: false, rates: "Inception" })
/** The price of a quote whose details are `details` and whose entry is `entry`. */
const dated = (details: Record<string, unknown>, entry: Record<string, unknown> = {}): PricedQuote => ({ ...price, sample: { ...price.sample, quote_details: details, transaction_details: entry } })
/** `form` with each default typed fields of its charges start with, by name. */
const withDefaults = (defaults: Record<string, { on: NonNullable<SchemaColumn["charge"]>["on"]; value: string }>): FormSpec => {
  const spec = structuredClone(form)
  const amounts = spec.schema.tables.find((table) => table.name === "transaction_details")!
  const fee = amounts.inputs.find((column) => column.name === "mta_fee")!
  const own = Object.entries(defaults).map(([name, { on, value }]): SchemaColumn => ({ ...fee, name, charge: { charged: "once" as const, on, in_total: true }, default_value: value }))
  amounts.inputs = [...own, ...amounts.inputs.filter((column) => !(column.name in defaults))]
  return spec
}

describe("withPolicyChange", () => {
  it("holds the sample as it was priced, a row for each input row the answer gave nothing for, and changes only what says what the change is", () => {
    const changed = withPolicyChange(form, price, "mta", on("2026-08-08"))

    expect(changed).toEqual({ ...form, ...fixture.changed })
    expect(form.previous).toBeNull()
  })

  it("makes a cancellation of an MTA, holding what each entry of the term charged and no price", () => {
    const changed = { ...form, sample: fixture.typed as unknown as FormSpec["sample"], previous: fixture.changed.previous as unknown as FormSpec["previous"] }
    const made = withPolicyChange(changed, fixture.typed_price as unknown as PricedQuote, "cancellation", on("2026-10-01"))

    expect({ sample: made.sample, previous: made.previous }).toEqual(fixture.cancelled)
  })

  it("holds an entry with a charge not known as charging nothing known", () => {
    const [premium, ...rest] = price.charge!.lines
    const unknown = { ...price, charge: { ...price.charge!, lines: [{ ...premium, charged: null }, ...rest] } }

    expect(withPolicyChange(form, unknown, "mta", on("2026-08-08")).previous?.charges).toEqual([{ option: 1, from: "2026-01-01", counted: null, amounts: null }])
  })

  it("holds an output the pipeline gave no number for as empty", () => {
    const tables = { ...price.tables, transaction_details: [{ premium: { __haute_type__: "non_finite_float", value: "nan" } }] }

    expect(withPolicyChange(form, { ...price, tables }, "mta", on("2026-08-08")).previous?.priced).toEqual({ premium: null, policy_fee: null })
  })

  it("starts a change with the defaults of what it is charged alone", () => {
    const spec = withDefaults({ survey_fee: { on: ["new", "mta"], value: "75" }, mta_fee: { on: ["mta"], value: "25" }, cancellation_fee: { on: ["cancellation"], value: "50" } })
    const typed = { ...spec, sample: { ...spec.sample, transaction_details: [{ survey_fee: "90" }] } }

    expect(withPolicyChange(typed, price, "mta", on("2026-08-08")).sample.transaction_details).toEqual([{ transaction_type: "mta", effective_date: "2026-08-08", rates_basis: "Inception", survey_fee: "75", mta_fee: "25" }])
    expect(withPolicyChange(typed, price, "cancellation", on("2026-08-08")).sample.transaction_details).toEqual([{ transaction_type: "cancellation", effective_date: "2026-08-08", cancellation_fee: "50" }])
  })

  it("makes a cancellation with its reason to be typed, whatever an earlier one held", () => {
    const held = { ...form, sample: { ...form.sample, transaction_details: [{ cancellation_reason: "Sold" }] } }

    expect(withPolicyChange(held, price, "cancellation", on("2026-09-01")).sample.transaction_details).toEqual([{ transaction_type: "cancellation", effective_date: "2026-09-01" }])
  })

  it("makes a cancellation hold every input as its version does: no value the sheets hid, each box unticked, and each row an index of values gives", () => {
    const version = cancelled.form as unknown as FormSpec
    const priced = cancelled.price as unknown as PricedQuote

    expect(withPolicyChange(version, priced, "cancellation", on("2026-09-01"))).toEqual({ ...version, ...cancelled.changed })
    // What an earlier change charged was its own: the next starts with nothing typed over.
    const over = { ...version, sample: { ...version.sample, transaction_details: [{ premium_override: "10", refund_fees: true }] } }
    expect(withPolicyChange(over, priced, "mta", on("2026-09-01")).sample.transaction_details).toEqual([{ transaction_type: "mta", effective_date: "2026-09-01", rates_basis: "Inception" }])
    expect(withPolicyChange(over, priced, "cancellation", on("2026-09-01")).sample.transaction_details).toEqual([{ transaction_type: "cancellation", effective_date: "2026-09-01" }])
    // An MTA is typed, so its cells stay as they are, the hidden among them.
    expect(withPolicyChange(version, priced, "mta", on("2026-09-01")).sample).toMatchObject({ policy: version.sample.policy, items: version.sample.items })
  })

  it("makes an MTA at the rates asked for", () => {
    expect(withPolicyChange(form, price, "mta", { ...on("2026-08-08"), rates: "Effective date" }).sample.transaction_details[0]).toMatchObject({ effective_date: "2026-08-08", rates_basis: "Effective date" })
  })

  it("makes a cancellation from inception take effect then, its fees refunded and its own emptied", () => {
    const spec = withDefaults({ cancellation_fee: { on: ["cancellation"], value: "50" } })
    const made = withPolicyChange(spec, price, "cancellation", { ...on("2026-01-01"), fromInception: true })

    expect(made.sample.transaction_details).toEqual([
      { transaction_type: "cancellation", effective_date: "2026-01-01", cancelled_from_inception: true, cancellation_fee: "", refund_fees: true },
    ])
  })

  it("takes an MTA as the version its own MTA changes, with none of the one before it", () => {
    const first = withPolicyChange(form, price, "mta", on("2026-08-08"))
    const details = { inception_date: "2026-01-01", expiry_date: "2026-12-31" }
    const entry = { transaction_type: "mta", effective_date: "2026-08-08" }
    const mta = dated(details, { ...entry, mta_fee: 25 })
    const second = withPolicyChange(first, { ...mta, sample: { ...mta.sample, haute_previous: first.previous } }, "mta", on("2026-10-01"))

    expect(second.previous?.inputs.quote_details).toEqual(details)
    // What it was, and nothing typed of what it charged.
    expect(second.previous?.inputs.transaction_details).toEqual(entry)
    expect(second.previous?.inputs).not.toHaveProperty("haute_previous")
    expect(second.sample.transaction_details[0]).toMatchObject({ transaction_type: "mta", effective_date: "2026-10-01" })
  })

})

describe("withoutPolicyChange", () => {
  it("makes an MTA the new quote it was made of, whatever was typed since kept", () => {
    const changed = withPolicyChange(form, price, "mta", on("2026-08-08"))
    expect(withoutPolicyChange(changed)).toEqual(form)

    const typed = { ...changed, sample: { ...changed.sample, policy: [{ state: "CA", limit: "2,000" }] } }
    expect(withoutPolicyChange(typed)).toEqual({ ...form, sample: { ...form.sample, policy: [{ state: "CA", limit: "2,000" }] } })
  })

  it("keeps none of what the change charged", () => {
    const changed = withPolicyChange(form, price, "mta", on("2026-08-08"))
    const typed = { ...changed, sample: { ...changed.sample, transaction_details: [{ ...changed.sample.transaction_details[0], mta_fee: "25", premium_override: "60", override_reason: "Agreed" }] } }
    expect(withoutPolicyChange(typed)).toEqual(form)
  })

  it("gives the new quote the defaults of what it is charged back", () => {
    const spec = withDefaults({ survey_fee: { on: ["new", "mta"], value: "75" }, mta_fee: { on: ["mta"], value: "25" } })

    expect(withoutPolicyChange(withPolicyChange(spec, price, "mta", on("2026-08-08"))).sample.transaction_details).toEqual([{ survey_fee: "75" }])
  })

  it("makes a cancellation a new quote, without its reason and what it charged and with no cell for an unticked box, as a new quote's", () => {
    const version = cancelled.form as unknown as FormSpec
    const changed = withPolicyChange(version, cancelled.price as unknown as PricedQuote, "cancellation", on("2026-09-01"))
    const [entry] = changed.sample.transaction_details
    const typed = { ...changed, sample: { ...changed.sample, transaction_details: [{ ...entry, cancellation_reason: "Sold", cancellation_fee: "50", refund_fees: true }] } }

    expect(withoutPolicyChange(typed)).toEqual({
      ...version,
      sample: {
        quote_details: version.sample.quote_details,
        policy: [{ state: "NY" }],
        covers: [{ peril: "Fire" }, { peril: "Flood" }, { peril: "Theft" }],
        extensions: [{ extension: "Glass" }, { extension: "Keys", chosen: true }],
        items: version.sample.items,
      },
    })
  })
})

describe("sampleEarliest", () => {
  it("is the earliest day a change of the version the sample changes can take effect on, none for a sample that changes nothing", () => {
    expect(sampleEarliest(form)).toBeNull()
    const first = withPolicyChange(form, price, "mta", on("2026-08-08"))
    expect(sampleEarliest(first)).toBe("2026-01-01")
    const mta = dated({ inception_date: "2026-01-01", expiry_date: "2026-12-31" }, { transaction_type: "mta", effective_date: "2026-08-08" })
    expect(sampleEarliest(withPolicyChange(first, mta, "mta", on("2026-10-01")))).toBe("2026-08-08")
  })
})

describe("changeDates", () => {
  const dates = { inception_date: "2026-01-01", expiry_date: "2026-12-31" }

  it.each([
    ["a new quote's from its inception", dates, {}, { min: "2026-01-01", max: "2026-12-31", inception: "2026-01-01" }],
    ["an MTA's from its own effective date", dates, { transaction_type: "mta", effective_date: "2026-08-08" }, { min: "2026-08-08", max: "2026-12-31", inception: "2026-01-01" }],
    ["none of a cancellation", dates, { transaction_type: "cancellation", effective_date: "2026-08-08" }, null],
    ["none without an inception date", { expiry_date: "2026-12-31" }, {}, null],
    ["none without an expiry date", { inception_date: "2026-01-01" }, {}, null],
  ])("are %s", (_what, details, entry, expected) => {
    expect(changeDates(dated(details, entry))).toEqual(expected)
  })
})
