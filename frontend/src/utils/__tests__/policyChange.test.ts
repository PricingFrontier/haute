/**
 * The priced sample made an MTA or a cancellation (specs/workbench): the version it changes
 * is the sample as it was priced and charged, held to the server's reading of it by a shared
 * fixture (`tests/test_workbench_previous.py`), with the dates a change may take effect on.
 */
import { describe, expect, it } from "vitest"
import type { FormSpec } from "../../api/types"
import type { PricedSample } from "../../api/workbench"
import { changeDates, withoutPolicyChange, withPolicyChange, type AskedOfChange, type PolicyChange } from "../policyChange"
import type { TransactionType } from "../quoteIdentity"
import cancelled from "./fixtures/policyCancelled.json"
import fixture from "./fixtures/policyChange.json"
import hidden from "./fixtures/policyHidden.json"
import started from "./fixtures/policyStarted.json"

const form = fixture.form as unknown as FormSpec
const price = fixture.price as unknown as PricedSample
/** A change from the ISO date `effective`, at inception's rates. */
const on = (effective: string): AskedOfChange => ({ effective, fromInception: false, rates: "Inception" })
/** The price of a quote whose details are `details` and whose entry is `entry`. */
const dated = (details: Record<string, unknown>, entry: Record<string, unknown> = {}): PricedSample => ({ ...price, priced: { ...price.priced, quote_details: details, transaction_details: entry } })
/** `form` with what its fee starts at on an MTA and on a cancellation, and its own column at on any entry. */
const withDefaults = ({ mta = "", cancellation = "", own = "" }): FormSpec => {
  const spec = structuredClone(form)
  const table = spec.schema.tables.find((each) => each.name === "transaction_details")!
  Object.assign(table.inputs.find((column) => column.name === "fee")!, { default_value: mta, cancellation_default: cancellation })
  Object.assign(table.inputs.find((column) => column.name === "laid_up_days")!, { default_value: own })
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
    const made = withPolicyChange(changed, fixture.typed_price as unknown as PricedSample, "cancellation", on("2026-10-01"))

    expect({ sample: made.sample, previous: made.previous }).toEqual(fixture.cancelled)
  })

  it("holds an entry with a charge not known as charging nothing known", () => {
    const unknown = { ...price, charge: { ...price.charge, premium: { ...price.charge.premium, charged: null }, total: null } }

    expect(withPolicyChange(form, unknown, "mta", on("2026-08-08")).previous).toMatchObject({
      charges: [{ option: 1, from: "2026-01-01", premium_charged: null, fee_charged: null }],
    })
  })

  it("starts a change's fee at its default, and the project's own columns at theirs, not at the version's", () => {
    const spec = withDefaults({ mta: "25", cancellation: "50", own: "7" })

    expect(withPolicyChange(spec, price, "mta", on("2026-08-08")).sample.transaction_details).toEqual([{ laid_up_days: "7", transaction_type: "mta", effective_date: "2026-08-08", rates_basis: "Inception", fee: "25" }])
    expect(withPolicyChange(spec, price, "cancellation", on("2026-08-08")).sample.transaction_details).toEqual([{ laid_up_days: "7", transaction_type: "cancellation", effective_date: "2026-08-08", fee: "50" }])
  })

  it("makes a cancellation with its reason to be typed, whatever an earlier one held", () => {
    const held = { ...form, sample: { ...form.sample, transaction_details: [{ cancellation_reason: "Sold" }] } }

    expect(withPolicyChange(held, price, "cancellation", on("2026-09-01")).sample.transaction_details).toEqual([{ transaction_type: "cancellation", effective_date: "2026-09-01" }])
  })

  it("makes a cancellation hold every input as its version does: no value the sheets hid, each box unticked, and each row an index of values gives", () => {
    const version = cancelled.form as unknown as FormSpec
    const priced = cancelled.price as unknown as PricedSample

    expect(withPolicyChange(version, priced, "cancellation", on("2026-09-01"))).toEqual({ ...version, ...cancelled.changed })
    // What an earlier change charged was its own: the next starts with nothing typed over.
    const over = { ...version, sample: { ...version.sample, transaction_details: [{ premium_override: "10", refund_fees: true }] } }
    expect(withPolicyChange(over, priced, "mta", on("2026-09-01")).sample.transaction_details).toEqual([{ transaction_type: "mta", effective_date: "2026-09-01", rates_basis: "Inception" }])
    expect(withPolicyChange(over, priced, "cancellation", on("2026-09-01")).sample.transaction_details).toEqual([{ transaction_type: "cancellation", effective_date: "2026-09-01" }])
    // An MTA is typed, so its cells stay as they are, the hidden among them, and each box its version holds unticked is said to be.
    expect(withPolicyChange(version, priced, "mta", on("2026-09-01")).sample).toMatchObject({
      policy: [{ state: "NY", excess: "500", alarm: false }],
      extensions: [{ extension: "Keys", chosen: true }],
      items: [{ value: "10", alarmed: false }, {}, { value: "30", alarmed: true }],
    })
  })

  it("makes a cancellation of what an MTA was priced holding, what its sheets hide of the policy among it", () => {
    const mta = hidden.form as unknown as FormSpec
    const priced = hidden.price as unknown as PricedSample

    expect(withPolicyChange(mta, priced, "cancellation", on("2026-10-01"))).toEqual({ ...mta, ...hidden.changed })
  })

  describe("of a version whose sheets hide its excess", () => {
    /** The excess of 500 a `change` of a `version` starts with, where it shows while `column` of `table` is `value`. */
    const excess = (version: TransactionType, change: PolicyChange, table: string, column: string, value: string) => {
      const spec = structuredClone(cancelled.form) as unknown as FormSpec
      const [shown, hiding] = spec.pages[0].sections[0].widgets
      if (shown.type !== "collection") throw new Error("The first component is not a Collection")
      shown.fields.push({ table: "transaction_details", column: "transaction_type" })
      hiding.show_when.conditions = [{ table, column, op: "equals", values: [value], field: null, days: 0 }]
      spec.sample = { ...spec.sample, transaction_details: [{ transaction_type: version }] }
      const made = withPolicyChange(spec, cancelled.price as unknown as PricedSample, change, on("2026-09-01"))
      return made.sample.policy[0].excess
    }

    it("makes a cancellation hold what an MTA hid only for its being one, which the MTA holds too", () => {
      expect(excess("mta", "cancellation", "transaction_details", "transaction_type", "quote")).toBe("500")
      expect(excess("mta", "cancellation", "policy", "state", "CA")).toBeUndefined()
    })

    it("starts an MTA without what a quote hid for its being one, which the policy does not hold, and with what an MTA leaves out as it does", () => {
      expect(excess("quote", "mta", "transaction_details", "transaction_type", "mta")).toBeUndefined()
      expect(excess("quote", "mta", "policy", "state", "CA")).toBe("500")
      expect(excess("mta", "mta", "transaction_details", "transaction_type", "quote")).toBe("500")
    })
  })

  describe("starts an MTA holding what its version does, as the app does", () => {
    it.each(started.cases)("$name", (example) => {
      const spec = structuredClone(started.form) as unknown as FormSpec
      const shows = example.shows as unknown as Record<string, FormSpec["pages"][number]["show_when"]["conditions"]>
      for (const widget of spec.pages[0].sections[0].widgets) {
        if (widget.type !== "collection") throw new Error("A component is not a Collection")
        widget.show_when.conditions = shows[widget.fields[0].column] ?? []
      }

      expect(withPolicyChange(spec, price, "mta", on("2027-06-01")).sample.policy).toEqual([example.started])
    })
  })

  it("makes an MTA at the rates asked for", () => {
    expect(withPolicyChange(form, price, "mta", { ...on("2026-08-08"), rates: "Effective date" }).sample.transaction_details[0]).toMatchObject({ effective_date: "2026-08-08", rates_basis: "Effective date" })
  })

  it("makes a cancellation from inception take effect then, its fees refunded and its own emptied", () => {
    const spec = withDefaults({ mta: "25", cancellation: "50" })
    const made = withPolicyChange(spec, price, "cancellation", { ...on("2026-01-01"), fromInception: true })

    expect(made.sample.transaction_details).toEqual([
      { transaction_type: "cancellation", effective_date: "2026-01-01", cancelled_from_inception: true, fee: "", refund_fees: true },
    ])
  })

  it("takes an MTA as the version its own MTA changes, with none of the one before it", () => {
    const first = withPolicyChange(form, price, "mta", on("2026-08-08"))
    const details = { inception_date: "2026-01-01", expiry_date: "2026-12-31" }
    const entry = { transaction_type: "mta", effective_date: "2026-08-08" }
    const mta = dated(details, { ...entry, fee: 25 })
    const second = withPolicyChange(first, { ...mta, priced: { ...mta.priced, haute_previous: first.previous } }, "mta", on("2026-10-01"))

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

  it("keeps nothing the change's own entry held, the project's own columns as they were before it", () => {
    const changed = withPolicyChange(form, price, "mta", on("2026-08-08"))
    const typed = { ...changed, sample: { ...changed.sample, transaction_details: [{ ...changed.sample.transaction_details[0], fee: "25", premium_override: "60", override_reason: "Agreed", laid_up_days: "45" }] } }
    expect(withoutPolicyChange(typed)).toEqual(form)
  })

  it("makes a cancellation a new quote, without its reason and what it charged and with no cell for an unticked box, as a new quote's", () => {
    const version = cancelled.form as unknown as FormSpec
    const changed = withPolicyChange(version, cancelled.price as unknown as PricedSample, "cancellation", on("2026-09-01"))
    const [entry] = changed.sample.transaction_details
    const typed = { ...changed, sample: { ...changed.sample, transaction_details: [{ ...entry, cancellation_reason: "Sold", fee: "50", refund_fees: true }] } }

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

describe("changeDates", () => {
  const dates = { inception_date: "2026-01-01", expiry_date: "2026-12-31" }

  it.each([
    ["the days a new quote covers", dates, {}, { min: "2026-01-01", max: "2026-12-31" }],
    ["those of an MTA's policy, whatever its own date", dates, { transaction_type: "mta", effective_date: "2026-08-08" }, { min: "2026-01-01", max: "2026-12-31" }],
    ["none of a cancellation", dates, { transaction_type: "cancellation", effective_date: "2026-08-08" }, null],
    ["none without an inception date", { expiry_date: "2026-12-31" }, {}, null],
    ["none without an expiry date", { inception_date: "2026-01-01" }, {}, null],
  ])("are %s", (_what, details, entry, expected) => {
    expect(changeDates(form, dated(details, entry))).toEqual(expected)
  })

  it("end the day before the expiry date where cover ends as that day starts", () => {
    expect(changeDates({ cover_ends: "start_of_day" }, dated(dates, {}))).toEqual({ min: "2026-01-01", max: "2026-12-30" })
  })
})
