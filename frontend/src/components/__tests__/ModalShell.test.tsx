import { describe, it, expect, vi, afterEach } from "vitest"
import { render, screen, fireEvent, cleanup } from "@testing-library/react"
import { useState } from "react"
import ModalShell from "../ModalShell"
import SearchField from "../form/SearchField"

afterEach(cleanup)

function renderShell(overrides: Partial<Parameters<typeof ModalShell>[0]> = {}) {
  const props = {
    ariaLabel: "Test dialog",
    onClose: vi.fn(),
    children: <p>Modal content</p>,
    ...overrides,
  }
  return { ...render(<ModalShell {...props} />), props }
}

function SearchDialog({ onClose }: { onClose: () => void }) {
  const [query, setQuery] = useState("lim")
  return (
    <ModalShell ariaLabel="Search dialog" onClose={onClose}>
      <SearchField value={query} onChange={setQuery} label="Search fields" />
    </ModalShell>
  )
}

describe("ModalShell", () => {
  it("lets Escape clear a search field inside it, and closes on the next Escape", () => {
    const onClose = vi.fn()
    render(<SearchDialog onClose={onClose} />)
    const search = screen.getByRole("textbox", { name: "Search fields" })

    fireEvent.keyDown(search, { key: "Escape" })
    expect(search).toHaveValue("")
    expect(onClose).not.toHaveBeenCalled()

    fireEvent.keyDown(search, { key: "Escape" })
    expect(onClose).toHaveBeenCalledOnce()
  })

  it("stays open for an Escape a field inside has already consumed", () => {
    const { props } = renderShell({ children: <input aria-label="Consumer" /> })
    const consumer = screen.getByRole("textbox", { name: "Consumer" })
    consumer.addEventListener("keydown", (event) => event.preventDefault())

    fireEvent.keyDown(consumer, { key: "Escape" })

    expect(props.onClose).not.toHaveBeenCalled()
  })

  it("renders children", () => {
    renderShell()
    expect(screen.getByText("Modal content")).toBeInTheDocument()
  })

  it("sets correct aria attributes", () => {
    renderShell({ ariaLabel: "My dialog" })
    const dialog = screen.getByRole("dialog")
    expect(dialog).toHaveAttribute("aria-modal", "true")
    expect(dialog).toHaveAttribute("aria-label", "My dialog")
  })

  it("applies default width class (w-[360px])", () => {
    renderShell()
    // The inner panel should have the width class
    const panel = screen.getByText("Modal content").closest(".w-\\[360px\\]")
    expect(panel).toBeTruthy()
  })

  it("applies custom width class", () => {
    renderShell({ width: "w-[400px]" })
    const panel = screen.getByText("Modal content").closest(".w-\\[400px\\]")
    expect(panel).toBeTruthy()
  })

  it("centres the panel by default and pins it near the top with placement top", () => {
    const { unmount } = renderShell()
    expect(screen.getByRole("dialog")).toHaveClass("items-center")
    expect(screen.getByRole("dialog")).not.toHaveClass("items-start")
    unmount()

    renderShell({ placement: "top" })
    expect(screen.getByRole("dialog")).toHaveClass("items-start", "pt-[3vh]")
    expect(screen.getByRole("dialog")).not.toHaveClass("items-center")
  })

  it("calls onClose when clicking the backdrop", () => {
    const { props } = renderShell()
    const backdrop = screen.getByRole("dialog")
    fireEvent.click(backdrop)
    expect(props.onClose).toHaveBeenCalledTimes(1)
  })

  it("stays open when text is selected past the panel's edge, and for the second click of a double click", () => {
    // The panel's own fields hear a press first and may stop it there.
    const { props } = renderShell({ children: <input aria-label="Insured" onPointerDown={(event) => event.stopPropagation()} /> })
    const backdrop = screen.getByRole("dialog")

    // Let go past the edge, a press that began inside clicks what holds both.
    fireEvent.pointerDown(screen.getByRole("textbox", { name: "Insured" }))
    fireEvent.click(backdrop, { detail: 1 })
    expect(props.onClose).not.toHaveBeenCalled()

    // A double click on the button that opened it lands its second click here.
    fireEvent.pointerDown(backdrop)
    fireEvent.click(backdrop, { detail: 2 })
    expect(props.onClose).not.toHaveBeenCalled()

    fireEvent.pointerDown(backdrop)
    fireEvent.click(backdrop, { detail: 1 })
    expect(props.onClose).toHaveBeenCalledOnce()
  })

  it("does NOT call onClose when clicking inside the panel", () => {
    const { props } = renderShell()
    fireEvent.click(screen.getByText("Modal content"))
    expect(props.onClose).not.toHaveBeenCalled()
  })

  it("calls onClose on Escape key", () => {
    const { props } = renderShell()
    fireEvent.keyDown(document, { key: "Escape" })
    expect(props.onClose).toHaveBeenCalledTimes(1)
  })

  it("does NOT call onClose on other keys by default", () => {
    const { props } = renderShell()
    fireEvent.keyDown(document, { key: "Enter" })
    fireEvent.keyDown(document, { key: "a" })
    expect(props.onClose).not.toHaveBeenCalled()
  })

  it("calls onClose on extraCloseKeys", () => {
    const { props } = renderShell({ extraCloseKeys: ["?"] })
    fireEvent.keyDown(document, { key: "?" })
    expect(props.onClose).toHaveBeenCalledTimes(1)
  })

  it("preserves focused child state across parent rerenders while using the latest callbacks", () => {
    const firstClose = vi.fn()
    const secondClose = vi.fn()
    const { rerender } = render(
      <ModalShell ariaLabel="Stable dialog" onClose={firstClose} extraCloseKeys={["?"]}>
        <input aria-label="Editable value" />
      </ModalShell>,
    )
    const input = screen.getByLabelText("Editable value")
    input.focus()

    rerender(
      <ModalShell ariaLabel="Stable dialog" onClose={secondClose} extraCloseKeys={["!"]}>
        <input aria-label="Editable value" />
      </ModalShell>,
    )

    expect(document.activeElement).toBe(input)
    fireEvent.keyDown(document, { key: "!" })
    expect(firstClose).not.toHaveBeenCalled()
    expect(secondClose).toHaveBeenCalledTimes(1)
  })

  it("cleans up event listeners on unmount", () => {
    const { props, unmount } = renderShell()
    unmount()
    fireEvent.keyDown(document, { key: "Escape" })
    expect(props.onClose).not.toHaveBeenCalled()
  })

  it("focus trap: Tab wraps from last to first focusable element", () => {
    renderShell({
      children: (
        <>
          <button>First</button>
          <button>Last</button>
        </>
      ),
    })
    const lastBtn = screen.getByText("Last")
    lastBtn.focus()
    expect(document.activeElement).toBe(lastBtn)
    fireEvent.keyDown(document, { key: "Tab" })
    expect(document.activeElement).toBe(screen.getByText("First"))
  })

  it("focus trap: Shift+Tab wraps from first to last focusable element", () => {
    renderShell({
      children: (
        <>
          <button>First</button>
          <button>Last</button>
        </>
      ),
    })
    const firstBtn = screen.getByText("First")
    firstBtn.focus()
    expect(document.activeElement).toBe(firstBtn)
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true })
    expect(document.activeElement).toBe(screen.getByText("Last"))
  })

  it("focus trap: includes disclosure summaries and skips their collapsed contents", () => {
    renderShell({
      children: (
        <>
          <button>First</button>
          <details>
            <summary>Details</summary>
            <button>Hidden action</button>
          </details>
        </>
      ),
    })
    screen.getByText("First").focus()
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true })
    expect(document.activeElement).toBe(screen.getByText("Details"))
    fireEvent.keyDown(document, { key: "Tab" })
    expect(document.activeElement).toBe(screen.getByText("First"))
  })

  it("focus trap: Shift+Tab from the initially focused container reaches its last control", () => {
    renderShell({
      children: (
        <>
          <button>First</button>
          <button>Last</button>
        </>
      ),
    })
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Tab", shiftKey: true })
    expect(document.activeElement).toBe(screen.getByText("Last"))
  })
})
