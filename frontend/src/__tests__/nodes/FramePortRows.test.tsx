import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { ReactFlowProvider } from "@xyflow/react"
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import FramePortRows from "../../nodes/FramePortRows"
import useUIStore from "../../stores/useUIStore"

afterEach(cleanup)

function renderRows(
  direction: "source" | "target",
  ports = [
    { id: "frame-a", label: "frame_a" },
    { id: "frame-b", label: "frame_b" },
  ],
) {
  return render(
    <ReactFlowProvider>
      <FramePortRows
        nodeId="card"
        ports={ports}
        direction={direction}
        accent="#56B4E9"
        testIdPrefix="shared"
      />
    </ReactFlowProvider>,
  )
}

function renderRowsSharingInput() {
  return render(
    <ReactFlowProvider>
      <FramePortRows
        nodeId="card"
        ports={[
          { id: "frame-a", label: "frame_a" },
          { id: "frame-b", label: "frame_b" },
        ]}
        direction="source"
        accent="#56B4E9"
        testIdPrefix="shared"
        firstRowInput={{
          handleId: "create-input",
          handleTestId: "create-input-handle",
        }}
      />
    </ReactFlowProvider>,
  )
}

const hoveredFramePort = () => useUIStore.getState().hoveredFramePort

describe("FramePortRows", () => {
  it("renders ordered source rows with API-input typography and row-owned handles", () => {
    renderRows("source")

    const rows = screen.getAllByTestId(/^shared-frame-row-/)
    expect(rows.map((row) => row.textContent)).toEqual(["frame_a", "frame_b"])

    const firstLabel = screen.getByTestId("shared-body-label-frame-a")
    expect(firstLabel).toHaveClass(
      "font-semibold",
      "text-[13px]",
      "leading-tight",
    )
    expect(firstLabel).toHaveAttribute("title", "frame_a")

    const firstHandle = rows[0].querySelector('[data-handleid="frame-a"]')
    const secondHandle = rows[1].querySelector('[data-handleid="frame-b"]')
    expect(firstHandle).toHaveClass("react-flow__handle-right")
    expect(secondHandle).toHaveClass("react-flow__handle-right")
    expect(firstHandle).toHaveClass("output-origin-handle")
    expect(secondHandle).toHaveClass("output-origin-handle")
    expect(firstHandle).toHaveStyle({ color: "#56B4E9" })
    expect(firstHandle).toHaveStyle({ top: "50%" })
    expect(secondHandle).toHaveStyle({ top: "50%" })
  })

  it("renders target handles immediately beside left-aligned frame labels", () => {
    renderRows("target")

    const firstRow = screen.getByTestId("shared-frame-row-frame-a")
    const firstHandle = firstRow.querySelector('[data-handleid="frame-a"]')
    const firstLabel = screen.getByTestId("shared-body-label-frame-a")

    expect(firstHandle).toHaveClass("react-flow__handle-left")
    expect(firstHandle).toHaveClass("input-origin-handle")
    expect(firstHandle).not.toHaveClass("output-origin-handle")
    expect(firstHandle).toHaveStyle({ color: "#56B4E9" })
    expect(firstHandle).toHaveStyle({ top: "50%" })
    expect(firstLabel).toHaveClass("text-left")
  })

  it("can share the first source row with a default input target", () => {
    renderRowsSharingInput()

    const firstRow = screen.getByTestId("shared-frame-row-frame-a")
    const secondRow = screen.getByTestId("shared-frame-row-frame-b")
    const inputHandle = screen.getByTestId("create-input-handle")

    expect(firstRow).toHaveTextContent("inputs")
    expect(firstRow).toContainElement(inputHandle)
    expect(firstRow.querySelector('[data-handleid="frame-a"]')).toHaveClass(
      "react-flow__handle-right",
    )
    expect(inputHandle).toHaveClass("react-flow__handle-left")
    expect(secondRow).not.toHaveTextContent("inputs")
  })

  it("keeps duplicate display labels independent through stable handle ids", () => {
    renderRows("source", [
      { id: "source-a:quote", label: "quote" },
      { id: "source-b:quote", label: "quote" },
    ])

    expect(screen.getAllByText("quote")).toHaveLength(2)
    expect(
      screen
        .getByTestId("shared-frame-row-source-a:quote")
        .querySelector('[data-handleid="source-a:quote"]'),
    ).toBeTruthy()
    expect(
      screen
        .getByTestId("shared-frame-row-source-b:quote")
        .querySelector('[data-handleid="source-b:quote"]'),
    ).toBeTruthy()
  })

  describe("the hovered frame row", () => {
    beforeEach(() => useUIStore.setState({ hoveredFramePort: null }))

    it("is the row whose name, padding or handle is under the pointer, in its direction", () => {
      renderRows("target")

      fireEvent.pointerMove(screen.getByTestId("shared-body-label-frame-b"))
      expect(hoveredFramePort()).toEqual({ nodeId: "card", direction: "target", handleId: "frame-b" })

      const firstRow = screen.getByTestId("shared-frame-row-frame-a")
      fireEvent.pointerMove(firstRow.querySelector('[data-handleid="frame-a"]')!)
      expect(hoveredFramePort()).toEqual({ nodeId: "card", direction: "target", handleId: "frame-a" })

      fireEvent.pointerMove(screen.getByTestId("shared-frame-row-frame-b"))
      expect(hoveredFramePort()?.handleId).toBe("frame-b")
    })

    it("is none left of the name on a first row shared with the card's inputs socket", () => {
      renderRowsSharingInput()
      const firstRow = screen.getByTestId("shared-frame-row-frame-a")
      const name = screen.getByTestId("shared-body-label-frame-a")
      name.getBoundingClientRect = () => new DOMRect(100, 0, 80, 16)

      fireEvent.pointerMove(name, { clientX: 120 })
      expect(hoveredFramePort()?.handleId).toBe("frame-a")
      // The row's own padding and the strips above and below `inputs`, left of the name.
      fireEvent.pointerMove(firstRow, { clientX: 60 })
      expect(hoveredFramePort()).toBeNull()

      fireEvent.pointerMove(firstRow, { clientX: 140 })
      expect(hoveredFramePort()?.handleId).toBe("frame-a")
      fireEvent.pointerMove(screen.getByText("inputs"), { clientX: 30 })
      expect(hoveredFramePort()).toBeNull()

      fireEvent.pointerMove(name, { clientX: 120 })
      fireEvent.pointerMove(screen.getByTestId("create-input-handle"), { clientX: 0 })
      expect(hoveredFramePort()).toBeNull()

      // Only the shared row has a socket end: the second row is its row at any x.
      fireEvent.pointerMove(screen.getByTestId("shared-frame-row-frame-b"), { clientX: 10 })
      expect(hoveredFramePort()?.handleId).toBe("frame-b")
    })

    it("stays on the last row over the gap between rows and clears on leaving the rows", () => {
      renderRows("source")
      const rows = screen.getByTestId("shared-frame-row-frame-a").parentElement!

      fireEvent.pointerMove(screen.getByTestId("shared-body-label-frame-a"))
      fireEvent.pointerMove(rows)
      expect(hoveredFramePort()).toEqual({ nodeId: "card", direction: "source", handleId: "frame-a" })

      fireEvent.pointerLeave(rows)
      expect(hoveredFramePort()).toBeNull()
    })
  })
})
