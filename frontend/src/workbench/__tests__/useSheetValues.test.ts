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
import fixture from "../../utils/__tests__/fixtures/quoteChecks.json"
import { appSetColumns, columnKey } from "../../utils/sheetVisibility"
import { renameReference } from "../../utils/workbenchForm"
import { useQuoteValues, useSampleValues } from "../useSheetValues"
import { detailsTable } from "./fixtures"

const checked = fixture.form as unknown as FormSpec
// Haute's quote_details first, as every form holds it.
const form: FormSpec = { ...checked, schema: { tables: [detailsTable(), ...checked.schema.tables] } }
const TYPED = { region: "south", agreed: true }
const price = (premiumOk: boolean) => ({ basis: "", sample: {}, tables: { policy: [{ premium: 250, premium_ok: premiumOk }] } }) as unknown as SamplePrice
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

    expect(result.current.rows.quote_details[0]).toEqual({ quote_name: "Fleet", validation_passed: passed, quote_reference: "PREVIEW", quote_option: "1", transaction_type: "new" })
    expect(result.current.locked.has(KEY)).toBe(true)
  })

  it("locks in Preview every column the app locks, typing into one changing nothing", () => {
    const sample = { ...values("40", true), quote_details: [{ quote_name: "Fleet", quote_reference: "typed before", stage: "final" }] }
    useWorkbenchFormStore.setState({ form: { ...form, sample }, status: "ready" })

    const { result } = renderHook(() => useSampleValues())

    const locked = appSetColumns(form, "new")
    expect(result.current.locked).toBe(locked)
    for (const name of ["quote_reference", "quote_option", "quote_name", "stage", "assignee", "archived", "created_date", "created_by", "modified_date", "modified_by", "haute_version", "validation_passed", "transaction_type", "effective_date", "cancellation_reason", "cancellation_fee"]) {
      expect(locked.has(columnKey("quote_details", name))).toBe(true)
      act(() => result.current.setCell("quote_details", 0, name, "typed"))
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
    expect(result.current.locked).toBe(appSetColumns(named, "new"))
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
    const sample = { ...values("40", true), quote_details: [{ transaction_type: "mta", effective_date: "2026-08-08", inception_date: "2026-01-01", expiry_date: "2026-12-31", insured: "Acme" }] }
    useWorkbenchFormStore.setState({ form: { ...form, sample }, status: "ready" })
    const { result } = renderHook(() => useSampleValues())

    act(() => result.current.setCell("quote_details", 0, "expiry_date", "2027-12-31"))
    act(() => result.current.setCell("quote_details", 0, "cancellation_fee", "50"))
    expect(useWorkbenchFormStore.getState().form?.sample).toEqual(sample)
    act(() => result.current.setCell("quote_details", 0, "effective_date", "2026-09-01"))
    act(() => result.current.setCell("policy", 0, "age", "41"))
    expect(useWorkbenchFormStore.getState().form?.sample).toEqual({
      quote_details: [{ ...sample.quote_details[0], effective_date: "2026-09-01" }],
      policy: [{ ...TYPED, age: "41" }],
    })
    expect(result.current.importRows).not.toBeNull()
  })

  it("takes from the version a cancellation cancels everything but its date, reason and fee, rows set whole included", () => {
    const sample = { ...values("40", true), quote_details: [{ transaction_type: "cancellation", effective_date: "2026-08-08", insured: "Acme" }] }
    const schema = { tables: [detailsTable(), ...form.schema.tables] }
    useWorkbenchFormStore.setState({ form: { ...form, schema, sample }, status: "ready" })
    const { result } = renderHook(() => useSampleValues())

    act(() => result.current.setCell("policy", 0, "age", "41"))
    act(() => result.current.setCell("quote_details", 0, "insured", "Other"))
    act(() => result.current.setRows({ policy: [{ age: "41" }, {}], quote_details: [{ effective_date: "2026-08-08", insured: "Other", cancellation_fee: "50" }] }))
    act(() => result.current.setCell("quote_details", 0, "cancellation_reason", "Sold"))

    expect(useWorkbenchFormStore.getState().form?.sample).toEqual({
      policy: sample.policy,
      quote_details: [{ transaction_type: "cancellation", effective_date: "2026-08-08", insured: "Acme", cancellation_fee: "50", cancellation_reason: "Sold" }],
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
