/**
 * The cells of quote_details the app sets, on the sheets (specs/workbench): locked in
 * Preview as in the app, validation_passed worked out from the checks whatever the cell
 * holds, and Preview showing the identity its sample is priced under.
 */
import { afterEach, describe, expect, it } from "vitest"
import { act, cleanup, renderHook } from "@testing-library/react"
import type { FormSpec } from "../../api/types"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore, { type SamplePrice } from "../../stores/useWorkbenchPricingStore"
import policyChange from "../../utils/__tests__/fixtures/policyChange.json"
import fixture from "../../utils/__tests__/fixtures/quoteChecks.json"
import { appSetColumns, columnKey } from "../../utils/sheetVisibility"
import { chargedAmounts } from "../../utils/transactionDetails"
import { renameReference } from "../../utils/workbenchForm"
import { useQuoteValues, useSampleValues } from "../useSheetValues"
import { transactionTable, detailsTable } from "./fixtures"

const checked = fixture.form as unknown as FormSpec
// Haute's own tables first, as every form holds them.
const form: FormSpec = { ...checked, schema: { tables: [detailsTable(), transactionTable(), ...checked.schema.tables] } }
const TYPED = { region: "south", agreed: true }
const price = (premiumOk: boolean) => ({ basis: "", sample: {}, tables: { policy: [{ premium: 250, premium_ok: premiumOk }], transaction_details: [{ full_term_premium: 250, fee: 0 }] }, charge: null }) as unknown as SamplePrice
/** The values typed, with the cell saying `said`, the opposite of what the checks come to. */
const values = (age: string, said: boolean) => ({ policy: [{ ...TYPED, age }], quote_details: [{ quote_name: "Fleet", validation_passed: said }] })
const KEY = columnKey("quote_details", "validation_passed")

const initial = { form: useWorkbenchFormStore.getState(), preview: useWorkbenchPreviewStore.getState(), pricing: useWorkbenchPricingStore.getState() }

afterEach(() => {
  cleanup()
  useWorkbenchFormStore.setState(initial.form, true)
  useWorkbenchPreviewStore.setState(initial.preview, true)
  useWorkbenchPricingStore.setState(initial.pricing, true)
})

describe("validation_passed on the sheets", () => {
  it.each([
    ["every check passing", "40", true, true],
    ["a range failing", "16", true, false],
    ["a validation failing", "40", false, false],
  ])("is worked out in Preview with %s, whatever the sample's cell holds, and takes no typing", (_what, age, premiumOk, passed) => {
    useWorkbenchFormStore.setState({ form: { ...form, sample: values(age, !passed) }, status: "ready" })
    useWorkbenchPricingStore.setState({ price: price(premiumOk) })

    const { result } = renderHook(() => useSampleValues())

    expect(result.current.rows.quote_details[0]).toEqual({ quote_name: "Fleet", validation_passed: passed, quote_reference: "PREVIEW", quote_option: "1" })
    expect(result.current.rows.transaction_details[0]).toMatchObject({ transaction_type: "quote", rating_date: "" })
    expect(result.current.locked.has(KEY)).toBe(true)
  })

  it.each([
    ["the pipeline's on a new quote, empty until it is priced", { transaction_type: "quote", fee: "9" }, "40", ""],
    ["what is typed on an MTA, whatever the pipeline gives", { transaction_type: "mta", fee: "9" }, "9", "9"],
  ])("shows the fee as %s", (_what, entry, priced, unpriced) => {
    const sample = { ...values("40", true), transaction_details: [entry] }
    const tables = { ...price(true).tables, transaction_details: [{ full_term_premium: 250, ...(entry.transaction_type === "quote" ? { fee: 40 } : {}) }] }
    useWorkbenchFormStore.setState({ form: { ...form, sample }, status: "ready" })
    const { result } = renderHook(() => useSampleValues())
    const fee = () => result.current.rows.transaction_details[0].fee
    expect(fee()).toBe(unpriced)

    act(() => useWorkbenchPricingStore.setState({ price: { ...price(true), tables } }))
    expect(fee()).toBe(priced)
    expect(result.current.locked.has(columnKey("transaction_details", "fee"))).toBe(entry.transaction_type === "quote")
  })

  it("locks in Preview every column the app locks, typing into one changing nothing", () => {
    const sample = { ...values("40", true), quote_details: [{ quote_name: "Fleet", quote_reference: "typed before", stage: "final" }] }
    useWorkbenchFormStore.setState({ form: { ...form, sample }, status: "ready" })

    const { result } = renderHook(() => useSampleValues())

    const locked = appSetColumns(form, "quote")
    expect(result.current.locked).toBe(locked)
    for (const name of ["quote_reference", "quote_option", "quote_name", "stage", "assignee", "archived", "created_date", "created_by", "modified_date", "modified_by", "haute_version", "validation_passed"]) {
      expect(locked.has(columnKey("quote_details", name))).toBe(true)
      act(() => result.current.setCell("quote_details", 0, name, "typed"))
    }
    for (const name of ["transaction_type", "effective_date", "rates_basis", "rating_date", "cancelled_from_inception", "cancellation_reason"]) {
      expect(locked.has(columnKey("transaction_details", name))).toBe(true)
      act(() => result.current.setCell("transaction_details", 0, name, "typed"))
    }
    for (const name of ["insured", "broker", "inception_date", "expiry_date", "is_renewal"]) expect(locked.has(columnKey("quote_details", name))).toBe(false)
    expect(useWorkbenchFormStore.getState().form?.sample).toEqual(sample)
    // The identity shown is the one the sample is priced under, whatever it held.
    expect(result.current.rows.quote_details[0]).toMatchObject({ quote_reference: "PREVIEW", quote_option: "1" })
  })

  it("locks the quote's reference, and shows the identity the sample is priced under, by the name the form gives it", () => {
    // The fixture's form with Haute's quote_details, where a form names the reference.
    const held: FormSpec = {
      ...form,
      schema: { tables: [detailsTable(), ...form.schema.tables] },
      sample: { ...values("40", true), quote_details: [{ quote_name: "Fleet", quote_reference: "typed before" }] },
    }
    const named = renameReference(held, "policy_number")
    expect(named.schema.tables.map((table) => [...table.inputs, ...table.outputs][0].name)).toEqual(Array.from(named.schema.tables, () => "policy_number"))
    useWorkbenchFormStore.setState({ form: named, status: "ready" })

    const { result } = renderHook(() => useSampleValues())

    // One set while the form names the reference so, and another form's name is no column of this one's.
    expect(result.current.locked).toBe(appSetColumns(named, "quote"))
    expect(result.current.locked.has(columnKey("quote_details", "policy_number"))).toBe(true)
    expect(result.current.locked.has(columnKey("quote_details", "quote_reference"))).toBe(false)
    act(() => result.current.setCell("quote_details", 0, "policy_number", "typed"))
    expect(useWorkbenchFormStore.getState().form?.sample.quote_details).toEqual([{ quote_name: "Fleet", policy_number: "typed before" }])
    expect(result.current.rows.quote_details[0]).toMatchObject({ policy_number: "PREVIEW", quote_option: "1" })
    expect(result.current.rows.quote_details[0]).not.toHaveProperty("quote_reference")
    // Rows set whole change no cell of it either.
    act(() => result.current.setRows({ quote_details: [{ quote_name: "Imported", policy_number: "Q-9", insured: "After" }] }))
    expect(useWorkbenchFormStore.getState().form?.sample.quote_details).toEqual([{ quote_name: "Fleet", policy_number: "typed before", insured: "After" }])
  })

  it("keeps in Preview every cell the app sets when rows are set whole, as an Import sets them", () => {
    const sample = { ...values("40", true), quote_details: [{ quote_name: "Fleet", stage: "draft", insured: "Before" }] }
    useWorkbenchFormStore.setState({ form: { ...form, sample }, status: "ready" })
    const { result } = renderHook(() => useSampleValues())

    act(() => result.current.setRows({ quote_details: [{ quote_name: "Imported", quote_reference: "Q-9", validation_passed: true, insured: "After" }], policy: [{ ...TYPED, age: "41" }] }))

    expect(useWorkbenchFormStore.getState().form?.sample).toEqual({
      policy: [{ ...TYPED, age: "41" }],
      quote_details: [{ quote_name: "Fleet", stage: "draft", insured: "After" }],
    })
  })

  it("takes from the version an MTA changes its dates, the rest of it typed as on any quote", () => {
    const sample = { ...values("40", true), quote_details: [{ inception_date: "2026-01-01", expiry_date: "2026-12-31", insured: "Acme" }], transaction_details: [{ transaction_type: "mta", effective_date: "2026-08-08" }] }
    useWorkbenchFormStore.setState({ form: { ...form, sample }, status: "ready" })
    const { result } = renderHook(() => useSampleValues())

    act(() => result.current.setCell("quote_details", 0, "expiry_date", "2027-12-31"))
    act(() => result.current.setCell("transaction_details", 0, "cancellation_reason", "Sold"))
    expect(useWorkbenchFormStore.getState().form?.sample).toEqual(sample)
    act(() => result.current.setCell("transaction_details", 0, "effective_date", "2026-09-01"))
    act(() => result.current.setCell("policy", 0, "age", "41"))
    expect(useWorkbenchFormStore.getState().form?.sample).toEqual({
      quote_details: sample.quote_details,
      transaction_details: [{ ...sample.transaction_details[0], effective_date: "2026-09-01" }],
      policy: [{ ...TYPED, age: "41" }],
    })
    expect(result.current.importRows).not.toBeNull()
  })

  it("takes from the version a cancellation cancels everything but its date, its reason and whether it is from inception, rows set whole included", () => {
    const sample = { ...values("40", true), quote_details: [{ insured: "Acme" }], transaction_details: [{ transaction_type: "cancellation", effective_date: "2026-08-08" }] }
    useWorkbenchFormStore.setState({ form: { ...form, sample }, status: "ready" })
    const { result } = renderHook(() => useSampleValues())

    act(() => result.current.setCell("policy", 0, "age", "41"))
    act(() => result.current.setCell("quote_details", 0, "insured", "Other"))
    act(() => result.current.setRows({ policy: [{ age: "41" }, {}], quote_details: [{ insured: "Other" }], transaction_details: [{ effective_date: "2026-08-08", rates_basis: "Inception", cancelled_from_inception: "true" }] }))
    act(() => result.current.setCell("transaction_details", 0, "cancellation_reason", "Sold"))

    expect(useWorkbenchFormStore.getState().form?.sample).toEqual({
      policy: sample.policy,
      quote_details: sample.quote_details,
      transaction_details: [{ transaction_type: "cancellation", effective_date: "2026-08-08", cancelled_from_inception: "true", cancellation_reason: "Sold" }],
    })
    expect(result.current.importRows).toBeNull()
    // Its values still count as typed: a section holding them starts open.
    expect(result.current.appSet.has(columnKey("policy", "age"))).toBe(false)
  })

  it("is unticked in Preview until the sample is priced, a validation the pipeline fills being unfilled", () => {
    useWorkbenchFormStore.setState({ form: { ...form, sample: values("40", true) }, status: "ready" })

    const { result } = renderHook(() => useSampleValues())

    expect(result.current.rows.quote_details[0].validation_passed).toBe(false)
  })

  it("takes no typing in whether a quote of a term after its reference's first is a renewal, on the app's sheets", () => {
    useWorkbenchFormStore.setState({ form, status: "ready" })
    useWorkbenchPreviewStore.setState({ quote: values("40", true) })
    const { result } = renderHook(() => useQuoteValues())
    const locked = () => result.current.locked.has(columnKey("quote_details", "is_renewal"))
    expect(locked()).toBe(false)

    act(() => useWorkbenchPreviewStore.getState().setStanding({ earliest: null, laterTerm: true }))
    expect(locked()).toBe(true)
  })

  it("is worked out in the app from the quote and its price, whatever the quote's cell holds", () => {
    useWorkbenchFormStore.setState({ form, status: "ready" })
    useWorkbenchPreviewStore.setState({ quote: values("40", false), price: price(true) })

    const { result, rerender } = renderHook(() => useQuoteValues())
    expect(result.current.rows.quote_details[0].validation_passed).toBe(true)

    useWorkbenchPreviewStore.setState({ quote: values("16", true) })
    rerender()
    expect(result.current.rows.quote_details[0].validation_passed).toBe(false)
  })
})

describe("what Haute works out for the sheets", () => {
  const amounts = policyChange.form as unknown as FormSpec
  const priced = policyChange.typed_price as unknown as SamplePrice
  /** The sample as an MTA, its cells of what it charges holding what an earlier pricing left. */
  const sample = { ...policyChange.typed, transaction_details: [{ ...(policyChange.typed as Record<string, Record<string, string>[]>).transaction_details?.[0], premium_charged: "1", total_charged: "2" }] } as unknown as FormSpec["sample"]
  const expected = Object.fromEntries(Object.entries(chargedAmounts(priced.charge!)).map(([name, amount]) => [name, String(amount ?? "")]))

  it("shows what the entry charges and the day it was rated on in Preview, whatever the sample's cells hold, and empty until it is priced", () => {
    useWorkbenchFormStore.setState({ form: { ...amounts, sample }, status: "ready" })
    useWorkbenchPricingStore.setState({ price: { ...priced, basis: "" } })

    const { result, rerender } = renderHook(() => useSampleValues())

    expect(Object.keys(expected)).toContain("total_charged")
    expect(result.current.rows.transaction_details[0]).toMatchObject(expected)
    expect(result.current.rows.transaction_details[0].rating_date).toBe("2026-01-01")
    expect(result.current.locked.has(columnKey("transaction_details", "total_charged"))).toBe(true)

    act(() => useWorkbenchPricingStore.setState({ price: null }))
    rerender()
    expect(result.current.rows.transaction_details[0]).toMatchObject(Object.fromEntries(Object.keys(expected).map((name) => [name, ""])))
    // The cells stay out of the sample: nothing typed them.
    expect(useWorkbenchFormStore.getState().form?.sample).toEqual(sample)
  })

  it("keeps a read-only quote's amounts as they were kept where none is worked out, and empties one's that may change", () => {
    useWorkbenchFormStore.setState({ form: amounts, status: "ready" })
    useWorkbenchPreviewStore.setState({ quote: sample, price: null, readOnly: true })
    const { result, rerender } = renderHook(() => useQuoteValues())
    expect(result.current.rows.transaction_details[0]).toMatchObject({ premium_charged: "1", total_charged: "2" })

    act(() => useWorkbenchPreviewStore.setState({ readOnly: false }))
    rerender()
    expect(result.current.rows.transaction_details[0]).toMatchObject({ premium_charged: "", total_charged: "" })

    act(() => useWorkbenchPreviewStore.setState({ readOnly: true, price: { ...priced, basis: "" } }))
    rerender()
    expect(result.current.rows.transaction_details[0]).toMatchObject(expected)
  })
})
