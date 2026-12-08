import { useRef, type PointerEvent } from "react"
import { Handle, Position } from "@xyflow/react"
import type { SubmodelBoundaryPort } from "../types/node"
import useUIStore from "../stores/useUIStore"
import {
  DEFAULT_TARGET_HANDLE,
  INPUT_ORIGIN_HANDLE_CLASS,
  OUTPUT_ORIGIN_HANDLE_CLASS,
} from "../utils/flowHandles"

interface DefaultInputPortProps {
  accent: string
  handleId?: string
  handleTestId?: string
  edgeAnchorIds?: readonly string[]
  isConnectable?: boolean
}

export function DefaultInputPort({
  accent,
  handleId = DEFAULT_TARGET_HANDLE,
  handleTestId,
  edgeAnchorIds = [],
  isConnectable,
}: DefaultInputPortProps) {
  return (
    <>
      <span
        className="mr-2 shrink-0 text-left text-[11px] leading-tight"
        style={{ color: "var(--text-muted)" }}
      >
        inputs
      </span>
      <Handle
        id={handleId}
        className={INPUT_ORIGIN_HANDLE_CLASS}
        type="target"
        position={Position.Left}
        isConnectable={isConnectable}
        style={{ top: "50%", color: accent, zIndex: 1 }}
        {...(handleTestId ? { "data-testid": handleTestId } : {})}
      />
      {edgeAnchorIds.map((anchorId) => (
        <Handle
          key={anchorId}
          id={anchorId}
          className="submodel-input-edge-anchor"
          type="target"
          position={Position.Left}
          isConnectable={false}
          aria-hidden="true"
          style={{
            top: "50%",
            opacity: 0,
            pointerEvents: "none",
            zIndex: 0,
          }}
        />
      ))}
    </>
  )
}

interface DefaultInputPortRowProps extends DefaultInputPortProps {
  rowTestId: string
}

export function DefaultInputPortRow({
  accent,
  handleId,
  rowTestId,
  handleTestId,
  edgeAnchorIds,
  isConnectable,
}: DefaultInputPortRowProps) {
  return (
    <div
      data-testid={rowTestId}
      className="relative flex min-w-0 items-center justify-start py-0.5 pl-3"
      style={{ marginLeft: "-12px" }}
    >
      <DefaultInputPort
        accent={accent}
        handleId={handleId}
        handleTestId={handleTestId}
        edgeAnchorIds={edgeAnchorIds}
        isConnectable={isConnectable}
      />
    </div>
  )
}

interface FramePortRowsProps {
  /** The card the rows belong to, named in the hovered frame row. */
  nodeId: string
  ports: readonly SubmodelBoundaryPort[]
  direction: "source" | "target"
  accent: string
  testIdPrefix: string
  isConnectableEnd?: boolean
  handleTestId?: (port: SubmodelBoundaryPort, index: number) => string
  /** Optional default target rendered at the left of the first source row. */
  firstRowInput?: Omit<DefaultInputPortProps, "accent">
}

export default function FramePortRows({
  nodeId,
  ports,
  direction,
  accent,
  testIdPrefix,
  isConnectableEnd,
  handleTestId,
  firstRowInput,
}: FramePortRowsProps) {
  const isSource = direction === "source"
  const setHoveredFramePort = useUIStore((state) => state.setHoveredFramePort)
  const sharedRowId = isSource && firstRowInput !== undefined ? ports[0]?.id : undefined
  const sharedRowNameRef = useRef<HTMLSpanElement>(null)

  // Read on every move, since the zones are not all elements: a row's name, padding and
  // handle are the row; the first row's left end, up to its name, is the card's shared
  // `inputs` socket and so the whole card's; and the 2px gap between rows (the container
  // itself, in no row) keeps the row last reported, so moving down the list never flashes
  // every edge of the card.
  const reportHoveredRow = (event: PointerEvent<HTMLDivElement>) => {
    const row = (event.target as Element).closest("[data-frame-port]")
    if (row === null) return
    const handleId = row.getAttribute("data-frame-port")!
    const onCardInput = handleId === sharedRowId
      && event.clientX < sharedRowNameRef.current!.getBoundingClientRect().left
    setHoveredFramePort(onCardInput ? null : { nodeId, direction, handleId })
  }

  return (
    <div
      className="flex flex-col gap-0.5"
      onPointerMove={reportHoveredRow}
      onPointerLeave={() => setHoveredFramePort(null)}
    >
      {ports.map((port, index) => {
        const sharesFirstInput = port.id === sharedRowId
        return (
          <div
            key={port.id}
            data-frame-port={port.id}
            data-testid={`${testIdPrefix}-frame-row-${port.id}`}
            className={
              isSource
                ? `relative flex min-w-0 items-center justify-end py-0.5 pr-3${sharesFirstInput ? " pl-3" : ""}`
                : "relative flex min-w-0 items-center justify-start py-0.5 pl-3"
            }
            style={isSource
              ? {
                  marginRight: "-12px",
                  ...(sharesFirstInput ? { marginLeft: "-12px" } : {}),
                }
              : { marginLeft: "-12px" }}
          >
            {sharesFirstInput && <DefaultInputPort accent={accent} {...firstRowInput} />}
            {/* As wide as its text (shrinking to an ellipsis), never stretched across the row:
                its left edge is where the name starts, the end of the shared row's card zone. */}
            <span
              ref={sharesFirstInput ? sharedRowNameRef : undefined}
              data-testid={`${testIdPrefix}-body-label-${port.id}`}
              className={`min-w-0 overflow-hidden text-ellipsis whitespace-pre font-semibold text-[13px] leading-tight ${isSource ? "ml-auto text-right" : "text-left"}`}
              style={{ color: "var(--text-primary)", whiteSpace: "pre" }}
              title={port.label}
            >
              {port.label}
            </span>
            <Handle
              id={port.id}
              className={
                isSource
                  ? OUTPUT_ORIGIN_HANDLE_CLASS
                  : INPUT_ORIGIN_HANDLE_CLASS
              }
              type={direction}
              position={isSource ? Position.Right : Position.Left}
              isConnectableEnd={isSource ? isConnectableEnd : undefined}
              style={{
                top: "50%",
                color: accent,
              }}
              {...(handleTestId
                ? { "data-testid": handleTestId(port, index) }
                : {})}
            />
          </div>
        )
      })}
    </div>
  )
}
