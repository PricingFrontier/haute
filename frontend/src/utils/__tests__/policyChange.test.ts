/**
 * The priced sample made an MTA or a cancellation (specs/workbench): the version it changes
 * is the sample as it was priced, held to the server's reading of it by a shared fixture
 * (`tests/test_workbench_previous.py`), with the dates a change may take effect on.
 */
import { describe, expect, it } from "vitest"
import type { FormSpec } from "../../api/types"
import { changeDates, sampleEarliest, withPolicyChange } from "../policyChange"
import type { PricedRows } from "../sheetValues"
import { createWidget } from "../workbenchForm"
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

  it("makes a cancellation hold what its version does: nothing the sheets hid of it, and each of its unticked boxes unticked", () => {
    const policy = form.schema.tables.find((table) => table.name === "policy")!
    const box = { ...policy.inputs.find((column) => column.name === "state")!, type: "bool" as const }
    const [base] = form.pages[0].sections
    const looked = { ...createWidget("collection", { x: 0, y: 0, w: 200, h: 80 }, form), id: "w_theft", fields: [{ table: "policy", column: "theft" }, { table: "policy", column: "excess" }] }
    const waiting = { ...looked, show_when: { match: "all" as const, conditions: [{ table: "policy", column: "state", op: "equals" as const, values: ["CA"], days: 0, field: null }] } }
    const hiding: FormSpec = {
      ...form,
      schema: {
        tables: form.schema.tables.map((table) =>
          table === policy ? { ...policy, inputs: [...policy.inputs, { ...box, name: "alarm" }, { ...box, name: "theft" }, { ...box, name: "excess", type: "float" as const }] } : table),
      },
      pages: [{ ...form.pages[0], sections: [{ ...base, widgets: [...base.widgets, waiting] }] }],
      sample: { ...form.sample, policy: [{ ...form.sample.policy[0], excess: "500" }] },
    }

    const made = withPolicyChange(hiding, price, "cancellation", "2026-09-01")

    expect(made.sample.policy).toEqual([{ ...form.sample.policy[0], alarm: false }])
    expect(made.sample.quote_details[0]).toMatchObject({ is_renewal: false })
    expect(withPolicyChange(hiding, price, "mta", "2026-09-01").sample.policy).toEqual(hiding.sample.policy)
  })

  it("takes an MTA as the version its own MTA changes, with none of the one before it", () => {
    const first = withPolicyChange(form, price, "mta", "2026-08-08")
    const details = { transaction_type: "mta", effective_date: "2026-08-08", inception_date: "2026-01-01", expiry_date: "2026-12-31" }
    const second = withPolicyChange(first, { ...dated(details), sample: { ...dated(details).sample, haute_previous: first.previous } }, "mta", "2026-10-01")

    expect(second.previous?.inputs.quote_details).toEqual(details)
    expect(second.previous?.inputs).not.toHaveProperty("haute_previous")
    expect(second.sample.quote_details[0]).toMatchObject({ transaction_type: "mta", effective_date: "2026-10-01" })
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
