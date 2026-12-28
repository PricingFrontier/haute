/**
 * MTA and Cancel policy in Preview's toolbar (specs/workbench): on while the sample is priced
 * as it stands with both its dates, each asking the effective date and making the sample a
 * change in one undo step, and then closing the change it made, whatever stops it being priced.
 */
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import type { FormSpec } from "../../api/types"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchPricingStore, { previewBasis, type SamplePrice } from "../../stores/useWorkbenchPricingStore"
import fixture from "../../utils/__tests__/fixtures/policyChange.json"
import PolicyChangeButtons from "../PolicyChangeButtons"

const form = fixture.form as unknown as FormSpec
/** The quote as a change of it leaves it, its numbers as the server writes them. */
const closed = { ...form, sample: { ...form.sample, policy: fixture.price.cells.policy } }
const initial = { form: useWorkbenchFormStore.getState(), pricing: useWorkbenchPricingStore.getState() }

/** `spec` with its sample priced, as the server read it: `held`, all it holds. */
const priced = (spec: FormSpec, held: Record<string, unknown> = fixture.price.priced) =>
  useWorkbenchPricingStore.setState({ price: { ...fixture.price, basis: previewBasis(spec), priced: held } as unknown as SamplePrice })
const mta = () => screen.getByRole("button", { name: "MTA" })
const cancel = () => screen.getByRole("button", { name: "Cancel policy" })
const close = (what: string) => screen.getByRole("button", { name: `Close ${what}` })
const changed = { ...form, ...fixture.changed } as unknown as FormSpec
const cancelled = { ...changed, sample: { ...changed.sample, transaction_details: [{ ...changed.sample.transaction_details[0], transaction_type: "cancellation" }] } }
const date = () => screen.getByLabelText<HTMLInputElement>("Effective date", { selector: "input[type=date]" })

beforeEach(() => {
  useWorkbenchFormStore.setState({ form, status: "ready", undoStack: [], redoStack: [] })
  priced(form)
})
afterEach(() => {
  cleanup()
  useWorkbenchFormStore.setState(initial.form, true)
  useWorkbenchPricingStore.setState(initial.pricing, true)
})

describe("PolicyChangeButtons", () => {
  it("makes the priced sample an MTA from a date in the policy's term, in one undo step", () => {
    render(<PolicyChangeButtons disabled={false} />)
    fireEvent.click(mta())

    expect(screen.getByRole("dialog", { name: "MTA" })).toBeInTheDocument()
    expect(date()).toHaveFocus()
    expect([date().min, date().max]).toEqual(["2026-01-01", "2026-12-31"])
    expect(screen.getByTestId("policy-change-apply")).toBeDisabled()
    for (const outside of ["2025-12-31", "2027-01-01"]) {
      fireEvent.change(date(), { target: { value: outside } })
      expect(screen.getByTestId("policy-change-apply")).toBeDisabled()
    }
    fireEvent.change(date(), { target: { value: "2026-08-08" } })
    fireEvent.click(screen.getByRole("radio", { name: "Inception" }))
    fireEvent.click(screen.getByTestId("policy-change-apply"))

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    expect(useWorkbenchFormStore.getState().form).toEqual({ ...form, ...fixture.changed })
    expect(useWorkbenchFormStore.getState().undoStack).toEqual([form])
    // Its price is the new quote's: nothing to cancel until it is priced itself.
    expect(cancel()).toBeDisabled()
    expect(screen.queryByRole("button", { name: "MTA" })).not.toBeInTheDocument()

    fireEvent.click(close("MTA"))
    expect(useWorkbenchFormStore.getState().form).toEqual(closed)
    expect(useWorkbenchFormStore.getState().undoStack).toEqual([form, changed])
    act(() => priced(closed as unknown as FormSpec))
    expect(mta()).toBeEnabled()
  })

  it.each([
    ["an MTA", changed, "MTA", "Cancel policy"],
    ["a cancellation", cancelled, "cancellation", "MTA"],
  ])("closes %s that is not priced", (_what, spec, name, other) => {
    useWorkbenchFormStore.setState({ form: spec })
    useWorkbenchPricingStore.setState({ price: null })
    render(<PolicyChangeButtons disabled={false} />)

    expect(screen.getByRole("button", { name: other })).toBeDisabled()
    fireEvent.click(close(name))
    expect(useWorkbenchFormStore.getState().form).toEqual(closed)
  })

  it("closes nothing while building", () => {
    useWorkbenchFormStore.setState({ form: changed })
    render(<PolicyChangeButtons disabled />)

    expect(close("MTA")).toBeDisabled()
  })

  it("cancels an MTA priced as it stands, and changes no cancellation", () => {
    useWorkbenchFormStore.setState({ form: changed })
    priced(changed, { ...fixture.price.priced, transaction_details: { transaction_type: "mta", effective_date: "2026-08-08" } })
    const view = render(<PolicyChangeButtons disabled={false} />)
    fireEvent.click(cancel())
    expect([date().min, date().max]).toEqual(["2026-01-01", "2026-12-31"])
    view.unmount()

    useWorkbenchFormStore.setState({ form: cancelled })
    priced(cancelled, { ...fixture.price.priced, transaction_details: { transaction_type: "cancellation", effective_date: "2026-08-08" } })
    render(<PolicyChangeButtons disabled={false} />)
    expect(mta()).toBeDisabled()
  })

  it("makes it a cancellation, and leaves it as it was when the window is left", () => {
    render(<PolicyChangeButtons disabled={false} />)
    fireEvent.click(cancel())
    fireEvent.click(screen.getByRole("button", { name: "Back" }))
    expect(useWorkbenchFormStore.getState().form).toBe(form)

    fireEvent.click(cancel())
    expect(screen.queryByRole("radiogroup")).not.toBeInTheDocument()
    fireEvent.change(date(), { target: { value: "2026-12-31" } })
    fireEvent.click(screen.getByTestId("policy-change-apply"))
    expect(useWorkbenchFormStore.getState().form?.sample.transaction_details[0]).toMatchObject({ transaction_type: "cancellation", effective_date: "2026-12-31" })
  })

  it("makes an MTA at the effective date's rates unless its policy's are picked", () => {
    render(<PolicyChangeButtons disabled={false} />)
    fireEvent.click(mta())
    expect(screen.getByRole("radio", { name: "Effective date" })).toBeChecked()
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument()
    fireEvent.change(date(), { target: { value: "2026-08-08" } })
    fireEvent.click(screen.getByTestId("policy-change-apply"))

    expect(useWorkbenchFormStore.getState().form?.sample.transaction_details[0]).toMatchObject({ effective_date: "2026-08-08", rates_basis: "Effective date" })
  })

  it("cancels from inception with no date to type", () => {
    render(<PolicyChangeButtons disabled={false} />)
    fireEvent.click(cancel())
    fireEvent.click(screen.getByRole("checkbox", { name: "Cancelled from inception" }))
    expect(date()).toBeDisabled()
    expect(date()).toHaveValue("2026-01-01")
    fireEvent.click(screen.getByTestId("policy-change-apply"))

    expect(useWorkbenchFormStore.getState().form?.sample.transaction_details[0]).toMatchObject({ transaction_type: "cancellation", cancelled_from_inception: true, effective_date: "2026-01-01" })
  })

  it.each([
    ["while building", () => {}, true],
    ["with no price", () => useWorkbenchPricingStore.setState({ price: null }), false],
    ["while the price is another sample's", () => useWorkbenchFormStore.setState({ form: { ...form, sample: { ...form.sample, policy: [{ state: "TX" }] } } }), false],
    ["without an expiry date", () => priced(form, { ...fixture.price.priced, quote_details: { inception_date: "2026-01-01" } }), false],
  ])("is off %s", (_when, given, disabled) => {
    given()
    render(<PolicyChangeButtons disabled={disabled} />)

    expect(mta()).toBeDisabled()
    expect(cancel()).toBeDisabled()
  })

  it("closes its window when the sample stops being priced as it stands", () => {
    render(<PolicyChangeButtons disabled={false} />)
    fireEvent.click(mta())
    act(() => useWorkbenchPricingStore.setState({ price: null }))

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  })
})
