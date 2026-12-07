import { AlertTriangle, ChevronDown, ChevronRight, ChevronsDownUp, GripHorizontal } from "lucide-react"
import type { KeyboardEvent } from "react"
import type { Page, Section } from "../api/types"
import { altArrowMove, type RefocusAfterMove } from "../hooks/useRefocusAfterMove"
import useWorkbenchFormStore from "../stores/useWorkbenchFormStore"
import useWorkbenchViewStore from "../stores/useWorkbenchViewStore"
import { COLLAPSE_STARTS, type SectionFill } from "../utils/sectionCollapse"
import { COLLAPSE_BAR, EDGE_HANDLE, SECTION_HEADER, type Stacked } from "../utils/sheetGeometry"
import { fitSection, moveSection } from "../utils/workbenchForm"
import { deleteSection, leaveField, startSectionMove, startSectionResize } from "./sheetInteractions"
import type { SheetColours } from "./sheet/sheetColours"
import { ShowWhenMark } from "./ShowWhenEditor"
import { SECTION_KIND } from "./widgetKinds"

/**
 * A section's bar while building (specs/workbench), drawn first in its section, so Tab and
 * a screen reader meet each section's bar before its components, and just above it: a
 * grip, its title, an eye while it has `conditions` (struck through, the bar faded, while a
 * new quote hides it), a fold mark while the underwriter can close it, titled with how it
 * starts, and the warning colour's mark while it has a problem, its conditions, how it
 * starts and its problem told to a screen reader as the bar's descriptions. Pressing the bar
 * selects its section, and dragging it moves the section past others; Alt+Up and Alt+Down
 * move the section a place, the bar keeping the focus through `refocus`, which the sheet's
 * bars share, and Delete or Backspace deletes it. The selected section has a handle under
 * its middle that sets its height; a double-click on it fits the section. The handle is
 * drawn at `layer`, over every component.
 */
export function SectionBar({
  page,
  section,
  index,
  zoom,
  layer,
  selected,
  hidden,
  conditions,
  problem,
  refocus,
}: {
  page: Page
  section: Section
  index: number
  zoom: number
  layer: number
  selected: boolean
  hidden: boolean
  conditions: string | null
  problem: string | null
  refocus: RefocusAfterMove<HTMLButtonElement>
}) {
  const change = useWorkbenchFormStore((s) => s.change)
  const selectSection = useWorkbenchViewStore((s) => s.selectSection)
  // The lines are drawn a screen pixel thick whatever the zoom.
  const line = 1 / zoom

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.altKey) {
      const to = altArrowMove(event, "vertical", index, page.sections.length)
      if (to === null) return
      refocus.moved(section.id)
      change((spec) => moveSection(spec, page.id, index, to))
    } else if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault()
      void deleteSection(page, section)
    }
  }

  // A button's marks are no part of what a screen reader says of it: its conditions and its
  // problem are told through descriptions of its own.
  const starts = section.collapse === "never" ? null : COLLAPSE_STARTS[section.collapse]
  const described = [conditions !== null && `${section.id}-conditions`, starts !== null && `${section.id}-starts`, problem !== null && `${section.id}-problem`].filter(Boolean).join(" ")
  return (
    <>
      <button
        ref={refocus.register(section.id)}
        type="button"
        data-testid={`section-header-${section.id}`}
        data-hidden={hidden ? "true" : undefined}
        data-selected={selected ? "true" : undefined}
        aria-label={`Section ${index + 1}, ${section.title}`}
        aria-describedby={described || undefined}
        aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown Delete"
        title={section.title}
        onPointerDown={(event) => {
          // Not a press on the empty sheet, which would close the section's panel.
          event.stopPropagation()
          startSectionMove(event, section.id)
        }}
        onClick={() => selectSection(section.id)}
        onKeyDown={onKeyDown}
        className="focus-ring absolute left-0 flex w-full cursor-grab items-center gap-1.5 px-2 text-[11px] font-medium hover-bg"
        style={{
          top: -SECTION_HEADER,
          height: SECTION_HEADER,
          borderTop: `${line}px solid var(--border)`,
          background: selected ? "var(--accent-soft)" : "var(--bg-elevated)",
          color: selected ? "var(--text-accent)" : "var(--text-secondary)",
          opacity: hidden ? 0.5 : undefined,
        }}
      >
        <GripHorizontal size={12} aria-hidden="true" style={{ color: SECTION_KIND.color }} />
        <span className="truncate">{section.title}</span>
        {conditions !== null && <ShowWhenMark hidden={hidden} title={conditions} />}
        {starts !== null && (
          <span data-testid={`section-folds-${section.id}`} title={starts} className="flex" style={{ color: "var(--text-muted)" }}>
            <ChevronsDownUp size={11} aria-hidden="true" />
          </span>
        )}
        {problem !== null && (
          <span role="img" aria-label={problem} title={problem} className="flex" style={{ color: "var(--warning)" }}>
            <AlertTriangle size={11} aria-hidden="true" />
          </span>
        )}
      </button>
      {conditions !== null && (
        <span id={`${section.id}-conditions`} className="sr-only">
          {hidden ? `Hidden for a new quote. ${conditions}` : conditions}
        </span>
      )}
      {starts !== null && (
        <span id={`${section.id}-starts`} className="sr-only">
          {starts}
        </span>
      )}
      {problem !== null && (
        <span id={`${section.id}-problem`} className="sr-only">
          {problem}
        </span>
      )}
      {selected && (
        <div
          data-testid={`section-edge-${section.id}`}
          aria-hidden="true"
          title="Height"
          onPointerDown={(event) => startSectionResize(event, section.id)}
          onDoubleClick={() => change((spec) => fitSection(spec, section.id))}
          className="absolute cursor-row-resize rounded-sm"
          // Under the middle of the section's bottom, over its components.
          style={{
            left: `calc(50% - ${EDGE_HANDLE.w / 2}px)`,
            top: section.height - EDGE_HANDLE.h / 2,
            width: EDGE_HANDLE.w,
            height: EDGE_HANDLE.h,
            zIndex: layer,
            border: `${line}px solid var(--accent)`,
            background: "var(--bg-base)",
          }}
        />
      )}
    </>
  )
}

/**
 * A section's bar in Preview and the underwriter app while the underwriter can close it
 * (specs/workbench, Collapsing), drawn first in its section, so Tab and a screen reader meet
 * it before the section's components, and `COLLAPSE_BAR` tall just above it, in the sheets'
 * `colours`: a button named by the section's title telling whether it is `open`
 * (`aria-expanded`), with a chevron, the title, its description while it has one and,
 * while it is closed, its `fill`: how many of its fields have changed from a new quote's, and a mark in the
 * warning colour titled with how many values break their rules while any do, the
 * description and the fill also its descriptions to a screen reader. Pressing it, or Enter
 * or Space on it, calls `onToggle`, the field being typed into left first (`leaveField`), so
 * what was typed commits before the section closes.
 */
export function CollapseBar({ section, open, fill, colours, onToggle }: { section: Section; open: boolean; fill: SectionFill; colours: SheetColours; onToggle: () => void }) {
  const Chevron = open ? ChevronDown : ChevronRight
  const muted = colours.font ?? "var(--text-secondary)"
  const description = section.description.trim()
  const noted = !open && (fill.changed > 0 || fill.broken > 0)
  const described = [description !== "" && `${section.id}-description`, noted && `${section.id}-fill`].filter(Boolean).join(" ")
  return (
    <button
      type="button"
      data-testid={`collapse-bar-${section.id}`}
      aria-expanded={open}
      aria-label={section.title}
      aria-describedby={described || undefined}
      onClick={(event) => {
        leaveField(event.currentTarget)
        onToggle()
      }}
      className="focus-ring absolute left-0 flex w-full cursor-pointer items-center gap-2 px-2 text-left"
      style={{
        top: -COLLAPSE_BAR,
        height: COLLAPSE_BAR,
        background: colours.background,
        borderTop: `1px solid ${colours.frame}`,
        borderBottom: `1px solid ${colours.frame}`,
        color: colours.font ?? "var(--text-primary)",
      }}
    >
      <Chevron size={14} aria-hidden="true" className="shrink-0" style={{ color: muted }} />
      <span className="max-w-[60%] shrink-0 truncate text-[13px] font-semibold">{section.title}</span>
      {description !== "" && (
        <span id={`${section.id}-description`} className="min-w-0 truncate text-xs" style={{ color: muted }}>
          {description}
        </span>
      )}
      {noted && <FillNote id={`${section.id}-fill`} fill={fill} colour={muted} />}
    </button>
  )
}

/**
 * What a closed section's bar, or a closed Table's or Collection's title row, says at its
 * end: how many of its fields have changed from a new quote's, "3 changed", and a mark in
 * the warning colour while any of its cells break their rules.
 */
export function FillNote({ id, fill, colour }: { id: string; fill: SectionFill; colour: string }) {
  const changed = fill.changed > 0 ? `${fill.changed} changed` : null
  const broken = fill.broken === 0 ? null : `${fill.broken} ${fill.broken === 1 ? "value breaks its rules" : "values break their rules"}`
  return (
    <span id={id} className="ml-auto flex shrink-0 items-center gap-1.5 text-xs font-normal" style={{ color: colour }}>
      {changed !== null && <span>{changed}</span>}
      {/* Read apart from the count, never run into it. */}
      {changed !== null && broken !== null && " "}
      {broken !== null && (
        <span title={broken} className="flex" style={{ color: "var(--warning)" }}>
          <AlertTriangle size={12} aria-hidden="true" />
          <span className="sr-only">{broken}</span>
        </span>
      )}
    </span>
  )
}

/**
 * Where a section dragged by its bar would go, while one is (specs/workbench): a line across
 * the sheet above the section now at that place among the others, or under the last of
 * them, at `layer`, over every component.
 */
export function SectionMoveLine({ stack, zoom, layer }: { stack: readonly Stacked<Section>[]; zoom: number; layer: number }) {
  const moving = useWorkbenchViewStore((s) => s.movingSection)
  if (moving === null) return null
  const others = stack.filter(({ section }) => section.id !== moving.id)
  const last = others.at(-1)
  const before = others[moving.to]
  const at = before !== undefined ? before.top - SECTION_HEADER : last === undefined ? 0 : last.top + last.section.height
  const line = 1 / zoom
  return (
    <div
      data-testid="section-moving-line"
      className="pointer-events-none absolute left-0 w-full"
      style={{ top: at - line, height: 2 * line, background: "var(--accent)", zIndex: layer }}
    />
  )
}
