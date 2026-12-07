/**
 * Display in the workbench's toolbar (specs/workbench): the box of the sheets' colours it
 * opens, each a colour button opening a swatch, Automatic or a colour of its own shown on the
 * sheet at each step of its pick, the whole pick one undo step, and the box closed by
 * Display, Escape or a press outside it, Escape in a colour's swatches closing them alone.
 */
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import { BLANK_THEME } from "../../utils/workbenchForm"
import WorkbenchDisplay from "../WorkbenchDisplay"
import { chooseColour, currentForm, loadForm } from "./fixtures"

const display = () => screen.getByRole("button", { name: "Display" })
const box = () => screen.getByRole("dialog", { name: "Display" })
const colourButton = (name: string) => within(box()).getByRole("button", { name: `Colour for ${name}` })
const undoSteps = () => useWorkbenchFormStore.getState().undoStack.length

describe("WorkbenchDisplay", () => {
  beforeEach(() => loadForm())
  afterEach(cleanup)

  it("opens a box of the sheets' colours under Display, each Automatic to start, and Display closes it", () => {
    render(<WorkbenchDisplay disabled={false} />)
    expect(display()).toHaveAttribute("aria-haspopup", "dialog")
    expect(display()).toHaveAttribute("aria-expanded", "false")
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()

    fireEvent.click(display())
    expect(display()).toHaveAttribute("aria-expanded", "true")
    for (const name of ["Sheet background", "Component background", "Borders", "Font", "Input cells", "Output cells"]) {
      expect(colourButton(name)).toHaveAccessibleDescription("Automatic")
      expect(colourButton(name)).toHaveTextContent("Auto")
      expect(colourButton(name)).toHaveAttribute("aria-expanded", "false")
    }
    // Its swatches are behind it, Automatic chosen.
    fireEvent.click(colourButton("Font"))
    expect(colourButton("Font")).toHaveAttribute("aria-expanded", "true")
    expect(within(box()).getByRole("button", { name: "Automatic colour for Font" })).toHaveAttribute("aria-pressed", "true")
    fireEvent.click(display())
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  })

  it("offers white, light grey, dark grey and black before Haute's hues for each colour", () => {
    render(<WorkbenchDisplay disabled={false} />)
    fireEvent.click(display())
    fireEvent.click(colourButton("Font"))
    const font = within(box())
      .getAllByRole("button", { name: /^Colour #[0-9A-F]{6} for Font$/ })
      .map((swatch) => swatch.getAttribute("aria-label"))
    expect(font.slice(0, 4)).toEqual(["Colour #FFFFFF for Font", "Colour #D1D5DB for Font", "Colour #4B5563 for Font", "Colour #000000 for Font"])
    expect(font).toHaveLength(12)

    chooseColour("Sheet background", "#FFFFFF", box())
    expect(currentForm().theme).toEqual({ ...BLANK_THEME, sheet_color: "#FFFFFF" })
  })

  it("sets a colour from a swatch, and the editor's own again with Automatic, each one undo step", () => {
    render(<WorkbenchDisplay disabled={false} />)
    fireEvent.click(display())

    chooseColour("Sheet background", "#2563EB", box())
    expect(currentForm().theme).toEqual({ ...BLANK_THEME, sheet_color: "#2563EB" })
    // A swatch is the whole choice: its swatches close, the focus back on its button, which shows it.
    expect(screen.queryByRole("dialog", { name: "Colours for Sheet background" })).not.toBeInTheDocument()
    expect(document.activeElement).toBe(colourButton("Sheet background"))
    expect(colourButton("Sheet background")).toHaveAccessibleDescription("#2563EB")
    fireEvent.click(colourButton("Sheet background"))
    expect(within(box()).getByRole("button", { name: "Colour #2563EB for Sheet background" })).toHaveAttribute("aria-pressed", "true")
    fireEvent.click(colourButton("Sheet background"))
    chooseColour("Borders", "#D97706", box())
    chooseColour("Sheet background", null, box())
    expect(currentForm().theme).toEqual({ ...BLANK_THEME, border_color: "#D97706" })
    expect(undoSteps()).toBe(3)
  })

  it("shows a colour of its own on the sheet at each step of its pick, the picker the same element throughout, and records the pick as one undo step", () => {
    render(<WorkbenchDisplay disabled={false} />)
    fireEvent.click(display())
    fireEvent.click(colourButton("Font"))
    const custom = within(box()).getByLabelText("Custom colour for Font")

    fireEvent.change(custom, { target: { value: "#118822" } })
    expect(currentForm().theme.font_color).toBe("#118822")
    // Replaced, the picker would close under the pointer.
    expect(within(box()).getByLabelText("Custom colour for Font")).toBe(custom)
    fireEvent.change(custom, { target: { value: "#1a2b3c" } })
    expect(currentForm().theme.font_color).toBe("#1A2B3C")
    expect(undoSteps()).toBe(0)

    fireEvent.blur(custom)
    expect(undoSteps()).toBe(1)
    act(() => useWorkbenchFormStore.getState().undo())
    expect(currentForm().theme.font_color).toBeNull()
  })

  it("lets a swatch chosen while a colour of its own is being picked win, the whole as one undo step", () => {
    render(<WorkbenchDisplay disabled={false} />)
    fireEvent.click(display())
    fireEvent.click(colourButton("Font"))
    const custom = within(box()).getByLabelText("Custom colour for Font")
    act(() => custom.focus())
    fireEvent.change(custom, { target: { value: "#118822" } })
    expect(currentForm().theme.font_color).toBe("#118822")

    // Pressed with the focus left in the picker, as some browsers press a button.
    fireEvent.click(within(box()).getByRole("button", { name: "Colour #2563EB for Font" }))
    expect(currentForm().theme.font_color).toBe("#2563EB")
    expect(screen.queryByRole("dialog", { name: "Colours for Font" })).not.toBeInTheDocument()
    expect(undoSteps()).toBe(1)
    act(() => useWorkbenchFormStore.getState().undo())
    expect(currentForm().theme.font_color).toBeNull()
  })

  it("closes on Escape, keeping the key from the sheet, and on a press outside it, a component's too, a colour being picked recorded first", () => {
    render(
      <>
        <WorkbenchDisplay disabled={false} />
        <div data-testid="outside" />
        {/* A component on the sheet: its press stops there, cancelling the mouse events after it. */}
        <div
          data-testid="component"
          onPointerDown={(event) => {
            event.preventDefault()
            event.stopPropagation()
          }}
        />
      </>,
    )
    fireEvent.click(display())
    // Modal to the keyboard, holding the focus: no key pressed in it reaches the sheet.
    expect(box()).toHaveAttribute("aria-modal", "true")
    expect(document.activeElement).toBe(box())
    // Escape in a colour's swatches closes them alone, the focus back on its button, its
    // default prevented so the sheet's own Escape, which deselects, does not run.
    fireEvent.click(colourButton("Font"))
    const swatches = screen.getByRole("dialog", { name: "Colours for Font" })
    expect(document.activeElement).toBe(within(swatches).getByRole("button", { name: "Automatic colour for Font" }))
    expect(fireEvent.keyDown(document.activeElement as HTMLElement, { key: "Escape" })).toBe(false)
    expect(screen.queryByRole("dialog", { name: "Colours for Font" })).not.toBeInTheDocument()
    expect(box()).toBeInTheDocument()
    expect(document.activeElement).toBe(colourButton("Font"))
    // Escape in the box closes it, its default prevented too.
    expect(fireEvent.keyDown(colourButton("Font"), { key: "Escape" })).toBe(false)
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    expect(document.activeElement).toBe(display())

    fireEvent.click(display())
    fireEvent.click(colourButton("Input cells"))
    const custom = within(box()).getByLabelText("Custom colour for Input cells")
    act(() => custom.focus())
    fireEvent.change(custom, { target: { value: "#118822" } })
    fireEvent.pointerDown(screen.getByTestId("outside"))
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    expect(currentForm().theme.input_cell_color).toBe("#118822")
    expect(undoSteps()).toBe(1)

    fireEvent.click(display())
    fireEvent.pointerDown(screen.getByTestId("component"))
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  })
})
