/**
 * The priced sample made an MTA or a cancellation (specs/workbench): the version it changes
 * is the sample as it was priced, held to the server's reading of it by a shared fixture
 * (`tests/test_workbench_previous.py`), with the dates a change may take effect on.
 */
import { describe, expect, it } from "vitest"
import type { FormSpec } from "../../api/types"
import { changeDates, sampleEarliest, withoutPolicyChange, withPolicyChange } from "../policyChange"
import type { PricedRows } from "../sheetValues"
import cancelled from "./fixtures/policyCancelled.json"
import fixture from "./fixtures/policyChange.json"

const form = fixture.form as unknown as FormSpec
const price = fixture.price as unknown as { sample: Record<string, unknown>; tables: Record<string, PricedRows> }
const dated = (details: Record<string, unknown>) => ({ ...price, sample: { ...price.sample, quote_details: details } })

describe("withPolicyChange", () => {
  it("holds the sample as it was priced, a row for each input row the answer gave nothing for, and changes only what says what the change is", () => {
    const changed = withPolicyChange(form, price, "mta", "2026-08-08")

    expect(changed).toEqual({ ...form, ...fixture.changed })
    expect(form.previous).toBeNull()
  })

  it("makes a cancellation with its reason and fee to be typed, whatever an earlier one held", () => {
    const [details] = form.sample.quote_details
    const held = { ...form, sample: { ...form.sample, quote_details: [{ ...details, cancellation_reason: "Sold", cancellation_fee: "50" }] } }

    expect(withPolicyChange(held, price, "cancellation", "2026-09-01").sample.quote_details).toEqual([
      { ...details, is_renewal: false, transaction_type: "cancellation", effective_date: "2026-09-01" },
    ])
  })

  it("makes a cancellation hold every input as its version does: no value the sheets hid, each box unticked, and each row an index of values gives", () => {
    const version = cancelled.form as unknown as FormSpec
    const priced = cancelled.price as unknown as typeof price

    expect(withPolicyChange(version, priced, "cancellation", "2026-09-01")).toEqual({ ...version, ...cancelled.changed })
    // What an earlier change charged was its own: the next starts with nothing typed over.
    const over = { ...version, sample: { ...version.sample, transaction_amounts: [{ premium_override: "10", refund_fees: true }] } }
    for (const kind of ["mta", "cancellation"] as const) expect(withPolicyChange(over, priced, kind, "2026-09-01").sample).not.toHaveProperty("transaction_amounts")
    // An MTA is typed, so its cells stay as they are, the hidden among them.
    expect(withPolicyChange(version, priced, "mta", "2026-09-01").sample).toMatchObject({ policy: version.sample.policy, items: version.sample.items })
  })

  it("takes an MTA as the version its own MTA changes, with none of the one before it", () => {
    const first = withPolicyChange(form, price, "mta", "2026-08-08")
    const details = { transaction_type: "mta", effective_date: "2026-08-08", inception_date: "2026-01-01", expiry_date: "2026-12-31" }
    const second = withPolicyChange(first, { ...dated(details), sample: { ...dated(details).sample, haute_previous: first.previous } }, "mta", "2026-10-01")

    expect(second.previous?.inputs.quote_details).toEqual(details)
    expect(second.previous?.inputs).not.toHaveProperty("haute_previous")
    expect(second.sample.quote_details[0]).toMatchObject({ transaction_type: "mta", effective_date: "2026-10-01" })
  })

  it("gives the change no part of what the version it changes charged", () => {
    const charged = { quote_reference: "PREVIEW", quote_option: 1, premium: 100, policy_fee: 0 } as unknown as PricedRows
    const changed = withPolicyChange(form, { ...price, tables: { ...price.tables, transaction_amounts: charged } }, "mta", "2026-08-08")
    expect(changed.previous).toEqual(fixture.changed.previous)
  })
})

describe("withoutPolicyChange", () => {
  it("makes an MTA the new quote it was made of, whatever was typed since kept", () => {
    const changed = withPolicyChange(form, price, "mta", "2026-08-08")
    expect(withoutPolicyChange(changed)).toEqual(form)

    const typed = { ...changed, sample: { ...changed.sample, policy: [{ state: "CA", limit: "2,000" }] } }
    expect(withoutPolicyChange(typed)).toEqual({ ...form, sample: { ...form.sample, policy: [{ state: "CA", limit: "2,000" }] } })
  })

  it("keeps none of what the change charged", () => {
    const changed = withPolicyChange(form, price, "mta", "2026-08-08")
    const typed = { ...changed, sample: { ...changed.sample, transaction_amounts: [{ mta_fee: "25", premium_override: "60", override_reason: "Agreed" }] } }
    expect(withoutPolicyChange(typed)).toEqual(form)
  })

  it("makes a cancellation a new quote, without its reason and fee and with no cell for an unticked box, as a new quote's", () => {
    const version = cancelled.form as unknown as FormSpec
    const changed = withPolicyChange(version, cancelled.price as unknown as typeof price, "cancellation", "2026-09-01")
    const [details] = changed.sample.quote_details
    const typed = { ...changed, sample: { ...changed.sample, quote_details: [{ ...details, cancellation_reason: "Sold", cancellation_fee: "50" }] } }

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
    const first = withPolicyChange(form, price, "mta", "2026-08-08")
    expect(sampleEarliest(first)).toBe("2026-01-01")
    const details = { transaction_type: "mta", effective_date: "2026-08-08", inception_date: "2026-01-01", expiry_date: "2026-12-31" }
    expect(sampleEarliest(withPolicyChange(first, dated(details), "mta", "2026-10-01"))).toBe("2026-08-08")
  })
})

describe("changeDates", () => {
  const dates = { inception_date: "2026-01-01", expiry_date: "2026-12-31" }

  it.each([
    ["a new quote's from its inception", dates, { min: "2026-01-01", max: "2026-12-31" }],
    ["an MTA's from its own effective date", { ...dates, transaction_type: "mta", effective_date: "2026-08-08" }, { min: "2026-08-08", max: "2026-12-31" }],
    ["none of a cancellation", { ...dates, transaction_type: "cancellation", effective_date: "2026-08-08" }, null],
    ["none without an inception date", { expiry_date: "2026-12-31" }, null],
    ["none without an expiry date", { inception_date: "2026-01-01" }, null],
  ])("are %s", (_what, details, expected) => {
    expect(changeDates(dated(details))).toEqual(expected)
  })
})
