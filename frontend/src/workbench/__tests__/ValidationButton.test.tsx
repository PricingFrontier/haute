/**
 * Validation in a toolbar (specs/workbench): outlined green or red as the quote on the
 * sheets passes or fails the checks marking it final makes, and the box listing those it fails.
 */
import { afterEach, describe, expect, it } from "vitest"
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import type { FormSpec } from "../../api/types"
import type { PricedQuote } from "../../api/workbench"
import fixture from "../../utils/__tests__/fixtures/quoteChecks.json"
import { dayText } from "../../utils/isoDate"
import type { SampleRow } from "../../utils/workbenchForm"
import ValidationButton from "../ValidationButton"

const form = fixture.form as unknown as FormSpec
const priced = (tables: PricedQuote["tables"], charge: PricedQuote["charge"] = null): PricedQuote => ({ sample: {}, tables, charge })
const PASSING = { values: { policy: [{ region: "south", age: "40", agreed: true }] }, price: priced({ policy: [{ premium: 250, premium_ok: true }] }) }

afterEach(cleanup)

const failing = () => within(screen.getByTestId("validation-failing")).getAllByRole("listitem").map((item) => item.textContent)

describe("ValidationButton", () => {
  it("is outlined green while every check passes, its box saying nothing is failing and listing no check", () => {
    render(<ValidationButton form={form} {...PASSING} earliest={null} />)
    const button = screen.getByRole("button", { name: "Validation" })
    expect(button).toHaveAttribute("data-state", "passing")
    expect(button.style.boxShadow).toContain("var(--success)")
    expect(screen.queryByTestId("validation-box")).toBeNull()

    fireEvent.click(button)
    expect(screen.getByTestId("validation-box")).toHaveTextContent(/^Nothing is failing\.$/)
    expect(screen.queryByRole("listitem")).toBeNull()
  })

  it("is outlined red, counting the checks that fail, and lists those alone with the rows failing", () => {
    render(
      <ValidationButton
        form={form}
        values={{ policy: [{ region: "south", age: "16", agreed: true }], drivers: [{ name: "Ana" }, { age: "30" }] }}
        price={priced({ policy: [{ premium: 250, premium_ok: false }], drivers: [{ row_number: 1, loading: 1, licence_ok: true }, { row_number: 2, loading: 1, licence_ok: true }] })}
        earliest={null}
      />,
    )
    const button = screen.getByRole("button", { name: "Validation (3)" })
    expect(button).toHaveAttribute("data-state", "failing")
    expect(button.style.boxShadow).toContain("var(--danger)")

    fireEvent.click(button)
    expect(failing()).toEqual(["policy · Age 17 to 99", "policy · Premium check The premium is below the minimum", "drivers · Name Needs a value · Row 2"])
    expect(screen.getByText("Failing (3)")).toBeInTheDocument()
    // What passes is not listed.
    expect(screen.getAllByRole("listitem")).toHaveLength(3)
    expect(screen.getByTestId("validation-box")).not.toHaveTextContent("Region")
  })

  it("fails a priced quote's output checks while it has no price", () => {
    render(<ValidationButton form={form} values={PASSING.values} price={null} earliest={null} />)
    fireEvent.click(screen.getByRole("button", { name: "Validation (2)" }))
    expect(failing()).toEqual(["policy · Premium Needs a value", "policy · Premium check The premium is below the minimum"])
  })

  it("holds an MTA's date to the days it can take effect on, saying them, and says what is ruled out", () => {
    const changeForm = fixture.change_form as unknown as FormSpec
    const { values, tables, charged, earliest } = fixture.change_cases[0] as unknown as { values: Record<string, SampleRow[]>; tables: PricedQuote["tables"]; charged: Record<string, number>; earliest: string }
    const lines = Object.entries(charged).map(([name, amount]) => ({ field: name.replace("_charged", ""), charged: amount }))
    const charge = { lines, total: 8 } as unknown as PricedQuote["charge"]
    const early = { ...values, transaction_details: [{ ...values.transaction_details[0], effective_date: "2025-12-31" }] }

    const { rerender } = render(<ValidationButton form={changeForm} values={early} price={priced(tables, charge)} earliest={earliest} />)
    const button = screen.getByRole("button", { name: "Validation (1)" })
    expect(button).toHaveAttribute("title", "1 check fails: the quote cannot be actioned yet")
    fireEvent.click(button)
    expect(failing()).toEqual([`transaction_details · Effective from ${dayText("2026-01-01")} to ${dayText("2026-12-31")}`])

    rerender(<ValidationButton form={changeForm} values={values} price={priced(tables, charge)} earliest="2026-09-01" />)
    expect(failing()).toEqual([`transaction_details · Effective from ${dayText("2026-09-01")} to ${dayText("2026-12-31")}`])

    // A charge Haute could not work out is typed.
    rerender(<ValidationButton form={changeForm} values={values} price={priced(tables, { ...charge!, lines: [{ ...charge!.lines[0], charged: null }, ...charge!.lines.slice(1)] })} earliest={earliest} />)
    expect(failing()).toEqual(["transaction_details · Premium charged Could not be worked out: type what it charges"])
  })

  it("closes its box on Escape, the focus back on the button, and on a press outside", () => {
    render(<ValidationButton form={form} {...PASSING} earliest={null} />)
    const button = screen.getByRole("button", { name: "Validation" })
    fireEvent.click(button)
    fireEvent.keyDown(screen.getByTestId("validation-box"), { key: "Escape" })
    expect(screen.queryByTestId("validation-box")).toBeNull()
    expect(button).toHaveFocus()

    fireEvent.click(button)
    fireEvent.pointerDown(document.body)
    expect(screen.queryByTestId("validation-box")).toBeNull()
  })

  it("is green for a form with no rules", () => {
    const plain: FormSpec = { ...form, schema: { tables: [] }, pages: [] }
    render(<ValidationButton form={plain} values={{}} price={null} earliest={null} />)
    const button = screen.getByRole("button", { name: "Validation" })
    expect(button).toHaveAttribute("data-state", "passing")
    fireEvent.click(button)
    expect(screen.getByTestId("validation-box")).toHaveTextContent("Nothing is failing.")
  })

  it("is plain and opens nothing while disabled, or before the form is read", () => {
    const { rerender } = render(<ValidationButton form={form} values={{}} price={null} earliest={null} disabled />)
    const button = screen.getByRole("button", { name: "Validation" })
    expect(button).toBeDisabled()
    expect(button.style.boxShadow).toBe("")

    rerender(<ValidationButton form={null} values={{}} price={null} earliest={null} />)
    expect(screen.getByRole("button", { name: "Validation" })).toBeDisabled()
  })
})
