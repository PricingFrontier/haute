/**
 * The shared colour control (specs/frontend-shared): a button showing the colour, or Auto,
 * opening its swatches under it with the focus on the colour chosen; a swatch or Automatic
 * closing them, a colour of its own committed as its picker is left and before they close,
 * and Escape closing them alone.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import ColourButton from "../ColourButton"

const button = () => screen.getByRole("button", { name: "Colour for Font" })
const swatches = () => screen.queryByRole("dialog", { name: "Colours for Font" })

describe("ColourButton", () => {
  afterEach(cleanup)

  it("shows Auto or a swatch of its colour, and opens its swatches under it with the focus on the colour chosen", () => {
    const { rerender } = render(<ColourButton name="Font" value={null} onCommit={vi.fn()} />)
    expect(button()).toHaveTextContent("Auto")
    expect(button()).toHaveAccessibleDescription("Automatic")
    expect(button()).toHaveAttribute("aria-haspopup", "dialog")
    expect(button()).toHaveAttribute("aria-expanded", "false")
    expect(swatches()).not.toBeInTheDocument()

    fireEvent.click(button())
    expect(button()).toHaveAttribute("aria-expanded", "true")
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Automatic colour for Font" }))
    fireEvent.click(button())
    expect(swatches()).not.toBeInTheDocument()

    rerender(<ColourButton name="Font" value="#2563EB" onCommit={vi.fn()} />)
    expect(button()).not.toHaveTextContent("Auto")
    expect(button()).toHaveAccessibleDescription("#2563EB")
    fireEvent.click(button())
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Colour #2563EB for Font" }))
  })

  it("closes as a swatch or Automatic is chosen, the focus back on the button", () => {
    const onCommit = vi.fn()
    render(<ColourButton name="Font" value="#2563EB" onCommit={onCommit} />)
    fireEvent.click(button())
    fireEvent.click(screen.getByRole("button", { name: "Colour #D97706 for Font" }))
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("#D97706")
    expect(swatches()).not.toBeInTheDocument()
    expect(document.activeElement).toBe(button())

    fireEvent.click(button())
    fireEvent.click(screen.getByRole("button", { name: "Automatic colour for Font" }))
    expect(onCommit).toHaveBeenLastCalledWith(null)
    expect(swatches()).not.toBeInTheDocument()
  })

  it("keeps its swatches open for a colour of its own, committed as the picker is left, and before a press outside closes them", () => {
    const onCommit = vi.fn()
    render(
      <>
        <ColourButton name="Font" value={null} onCommit={onCommit} />
        <div data-testid="outside" />
      </>,
    )
    fireEvent.click(button())
    const picker = screen.getByLabelText("Custom colour for Font")
    fireEvent.change(picker, { target: { value: "#112233" } })
    fireEvent.blur(picker)
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("#112233")
    expect(swatches()).toBeInTheDocument()

    act(() => picker.focus())
    fireEvent.change(picker, { target: { value: "#445566" } })
    fireEvent.pointerDown(screen.getByTestId("outside"))
    expect(onCommit).toHaveBeenLastCalledWith("#445566")
    expect(swatches()).not.toBeInTheDocument()
  })

  it("drops a colour of its own still being picked when a swatch is chosen with the focus left in the picker", () => {
    const onCommit = vi.fn()
    render(<ColourButton name="Font" value={null} onCommit={onCommit} />)
    fireEvent.click(button())
    const picker = screen.getByLabelText("Custom colour for Font")
    act(() => picker.focus())
    fireEvent.change(picker, { target: { value: "#112233" } })
    fireEvent.click(screen.getByRole("button", { name: "Colour #D97706 for Font" }))
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("#D97706")
    expect(swatches()).not.toBeInTheDocument()
  })

  it("closes on Escape alone, the box or panel it is in never hearing the key", () => {
    const parentKeys = vi.fn()
    render(
      <div onKeyDown={parentKeys}>
        <ColourButton name="Font" value={null} onCommit={vi.fn()} />
      </div>,
    )
    fireEvent.click(button())
    expect(fireEvent.keyDown(document.activeElement as HTMLElement, { key: "Escape" })).toBe(false)
    expect(swatches()).not.toBeInTheDocument()
    expect(document.activeElement).toBe(button())
    expect(parentKeys).not.toHaveBeenCalled()

    // Opened again and the focus taken back to its button (Shift+Tab): Escape there closes it alone too.
    fireEvent.click(button())
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Automatic colour for Font" }))
    act(() => button().focus())
    expect(swatches()).toBeInTheDocument()
    expect(fireEvent.keyDown(button(), { key: "Escape" })).toBe(false)
    expect(swatches()).not.toBeInTheDocument()
    expect(parentKeys).not.toHaveBeenCalled()
    // Closed, Escape on the button is the box's or the panel's to hear.
    fireEvent.keyDown(button(), { key: "Escape" })
    expect(parentKeys).toHaveBeenCalledTimes(1)
  })

  it("closes as the focus moves to a control outside it, not as the window takes the focus for a native picker", () => {
    render(
      <>
        <ColourButton name="Font" value={null} onCommit={vi.fn()} />
        <button type="button">Elsewhere</button>
      </>,
    )
    fireEvent.click(button())
    const automatic = screen.getByRole("button", { name: "Automatic colour for Font" })
    fireEvent.blur(automatic, { relatedTarget: null })
    expect(swatches()).toBeInTheDocument()
    fireEvent.blur(automatic, { relatedTarget: screen.getByRole("button", { name: "Elsewhere" }) })
    expect(swatches()).not.toBeInTheDocument()

    // Nor from its own button, the focus taken back there first (Shift+Tab twice).
    fireEvent.click(button())
    fireEvent.blur(screen.getByRole("button", { name: "Automatic colour for Font" }), { relatedTarget: button() })
    expect(swatches()).toBeInTheDocument()
    fireEvent.blur(button(), { relatedTarget: screen.getByRole("button", { name: "Elsewhere" }) })
    expect(swatches()).not.toBeInTheDocument()
  })
})
