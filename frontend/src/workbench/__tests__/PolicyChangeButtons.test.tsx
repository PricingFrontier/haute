/**
 * MTA and Cancel policy in Preview's toolbar (specs/workbench): on while a Workbench Input
 * has Previous version on and the sample is priced as it stands with both its dates, each
 * asking the effective date and making the sample a change in one undo step.
 */
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import type { Node } from "@xyflow/react"
import type { FormSpec } from "../../api/types"
import useGraphStore, { resetGraphStoreForTests } from "../../stores/useGraphStore"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchPricingStore, { previewBasis, type SamplePrice } from "../../stores/useWorkbenchPricingStore"
import fixture from "../../utils/__tests__/fixtures/policyChange.json"
import PolicyChangeButtons from "../PolicyChangeButtons"

const form = fixture.form as unknown as FormSpec
const initial = { form: useWorkbenchFormStore.getState(), pricing: useWorkbenchPricingStore.getState() }

const workbenchInput = (on: boolean): Node => ({ id: "wb", type: "workbenchInput", position: { x: 0, y: 0 }, data: { label: "wb", nodeType: "workbenchInput", config: { previous_version: on } } })
const priced = (spec: FormSpec, sample: Record<string, unknown> = fixture.price.sample) =>
  useWorkbenchPricingStore.setState({ price: { basis: previewBasis(spec), sample, tables: fixture.price.tables } as unknown as SamplePrice })
const mta = () => screen.getByRole("button", { name: "MTA" })
const cancel = () => screen.getByRole("button", { name: "Cancel policy" })
const date = () => screen.getByLabelText<HTMLInputElement>("Effective date")

beforeEach(() => {
  useGraphStore.setState({ nodes: [workbenchInput(true)] })
  useWorkbenchFormStore.setState({ form, status: "ready", undoStack: [], redoStack: [] })
  priced(form)
})
afterEach(() => {
  cleanup()
  resetGraphStoreForTests()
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
    fireEvent.click(screen.getByTestId("policy-change-apply"))

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    expect(useWorkbenchFormStore.getState().form).toEqual({ ...form, ...fixture.changed })
    expect(useWorkbenchFormStore.getState().undoStack).toEqual([form])
    // Its price is the new quote's: nothing to change again from until it is priced itself.
    expect(mta()).toBeDisabled()
    expect(cancel()).toBeDisabled()
  })

  it("makes it a cancellation, and leaves it as it was when the window is left", () => {
    render(<PolicyChangeButtons disabled={false} />)
    fireEvent.click(cancel())
    fireEvent.click(screen.getByRole("button", { name: "Back" }))
    expect(useWorkbenchFormStore.getState().form).toBe(form)

    fireEvent.click(cancel())
    fireEvent.change(date(), { target: { value: "2026-12-31" } })
    fireEvent.click(screen.getByTestId("policy-change-apply"))
    expect(useWorkbenchFormStore.getState().form?.sample.quote_details[0]).toMatchObject({ transaction_type: "cancellation", effective_date: "2026-12-31" })
  })

  it.each([
    ["while building", () => {}, true],
    ["while no Workbench Input has Previous version on", () => useGraphStore.setState({ nodes: [workbenchInput(false)] }), false],
    ["with no price", () => useWorkbenchPricingStore.setState({ price: null }), false],
    ["while the price is another sample's", () => useWorkbenchFormStore.setState({ form: { ...form, sample: { ...form.sample, policy: [{ state: "TX" }] } } }), false],
    ["without an expiry date", () => priced(form, { ...fixture.price.sample, quote_details: { inception_date: "2026-01-01" } }), false],
    ["on a cancellation", () => priced(form, { ...fixture.price.sample, quote_details: { ...fixture.price.sample.quote_details, transaction_type: "cancellation" } }), false],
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

  it("is on for a Workbench Input inside a submodel", () => {
    const definition = { definitionId: "quote", file: "modules/quote.py", graph: { nodes: [workbenchInput(true)], edges: [] }, inputPorts: [], outputPorts: [] }
    useGraphStore.setState({ nodes: [], submodels: { quote: definition } })
    priced(form)
    render(<PolicyChangeButtons disabled={false} />)

    expect(mta()).toBeEnabled()
    expect(cancel()).toBeEnabled()
  })
})
