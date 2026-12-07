import { useLayoutEffect, useMemo, useRef, type ReactNode } from "react"
import type { Page, Section } from "../api/types"
import useRefocusAfterMove from "../hooks/useRefocusAfterMove"
import useWorkbenchFormStore from "../stores/useWorkbenchFormStore"
import useWorkbenchViewStore, { activePage, previewSections, shownPage } from "../stores/useWorkbenchViewStore"
import { closedSection, collapses, sectionFill, sectionOpen, widgetCollapses, widgetsFill, type SectionFill } from "../utils/sectionCollapse"
import { COLLAPSE_BAR, EDGE_HANDLE, GRID, readingOrder, SECTION_HEADER, SHEET_PADDING, sheetHeight, stackBottom, stackSections } from "../utils/sheetGeometry"
import { pageWidgets, sectionProblems, showWhenText, widgetProblems } from "../utils/workbenchForm"
import { CollapseBar, SectionBar, SectionMoveLine } from "./SectionHeaders"
import { dropAt, leaveField, sectionDropAt, startSheetResize } from "./sheetInteractions"
import { sheetColours } from "./sheet/sheetColours"
import SheetWidget from "./SheetWidget"
import { useHeldWhilePressed, useKeptPlace } from "./steadyPreview"
import { SheetValuesContext, useNewQuoteValues, useQuoteValues, useSampleValues } from "./useSheetValues"
import { paletteKind } from "./widgetKinds"

const NO_SECTIONS: readonly Section[] = []
const NO_FILLS: ReadonlyMap<string, SectionFill> = new Map()
const NO_IDS: ReadonlySet<string> = new Set()
const EMPTY: SectionFill = { changed: 0, broken: 0 }

/**
 * The sheet showing, in a scrolling viewport (specs/workbench): a snap grid as wide as the
 * sheet's width at the zoom, from the viewport's top-left corner, so it stays beside the
 * palette and under the tabs whatever the zoom, and as long as its sections, stacked one
 * under the next,
 * each holding its components, each a `SheetWidget` given the sheet's values (a new
 * quote while building; in Preview the sample, or the underwriter app's quote), with,
 * while building, a ghost where a component dragged out of the palette would land, or a
 * line where a section would start. While building every section and component is drawn,
 * those a new quote hides faded, the sheet's own conditions aside (`useNewQuoteValues`),
 * each section under its bar (`SectionBar`), drawn first in
 * it, and while the sheet's own panel is open its handles (`SheetHandles`); in
 * Preview only the sections and components the values show, on
 * the first sheet that shows when the chosen one does not, the sections that show closing
 * up the space of those that do not, each the underwriter can close under its bar
 * (`CollapseBar`), drawn as its bar alone while closed, held while a pointer is pressed on
 * the sheet and kept in the underwriter's view as they move. A section that starts closed
 * is marked open once a field of it changes from a new quote's, so changing it back never
 * closes it. The components are drawn in the order they are
 * read, section by section and, within each, row by row and left to right along each row
 * (`readingOrder`), so a screen reader and Tab follow the layout, each section's bar before
 * its components while building, on the sheet's background
 * (the form's `theme`, else the editor's own), and stacked in the form's
 * order, so where two overlap the one added later covers the other (a copy its original),
 * the selected one covers both and the ghost covers all. Pressing the empty sheet
 * deselects, a field being typed into in the panel committing first. The sheet and its
 * viewport are registered with the view store, which places drops on them and fits the
 * zoom to them, the viewport scrolling over no less than the sheet as pressed while one of
 * its edges or a section's is dragged (`heldSize`); what is on the sheet is fitted to the
 * viewport when the sheets first show for a form, and a zoom chosen since is kept across a
 * trip to the schema or the pipeline editor. Only the values in use are made, and a
 * component is drawn again only when what it shows changes, so a drag redraws what it moves.
 */
export default function SheetCanvas() {
  const form = useWorkbenchFormStore((s) => s.form)
  const pageId = useWorkbenchViewStore((s) => s.pageId)
  const previewing = useWorkbenchViewStore((s) => s.mode === "preview")
  const underwriterApp = useWorkbenchViewStore((s) => s.underwriterApp)
  const zoom = useWorkbenchViewStore((s) => s.zoom)
  const selectedId = useWorkbenchViewStore((s) => s.selectedId)
  const selectedSection = useWorkbenchViewStore((s) => s.sectionId)
  const sheetSelected = useWorkbenchViewStore((s) => s.sheetSelected)
  const heldSize = useWorkbenchViewStore((s) => s.heldSize)
  const select = useWorkbenchViewStore((s) => s.select)
  const setSheet = useWorkbenchViewStore((s) => s.setSheet)
  const setViewport = useWorkbenchViewStore((s) => s.setViewport)
  const viewport = useWorkbenchViewStore((s) => s.viewport)
  const fitZoom = useWorkbenchViewStore((s) => s.fitZoom)
  const fitted = useWorkbenchViewStore((s) => s.fitted)
  const sectionsOpen = useWorkbenchViewStore((s) => s.sectionsOpen)
  const setSectionOpen = useWorkbenchViewStore((s) => s.setSectionOpen)
  const widgetsOpen = useWorkbenchViewStore((s) => s.widgetsOpen)
  const setWidgetOpen = useWorkbenchViewStore((s) => s.setWidgetOpen)
  const newQuote = useNewQuoteValues(!previewing)
  const sample = useSampleValues(previewing && !underwriterApp)
  const quote = useQuoteValues(previewing && underwriterApp)
  // The bars' focus, kept through a section moved by the keyboard.
  const bars = useRefocusAfterMove<HTMLButtonElement>()
  const viewportRef = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    setViewport(viewportRef.current)
    return () => setViewport(null)
  }, [setViewport])
  useLayoutEffect(() => {
    if (!fitted) fitZoom()
  }, [fitted, fitZoom])
  const problems = useMemo(() => {
    const byWidget = new Map<string, string>()
    if (form !== null) for (const problem of widgetProblems(form)) if (!byWidget.has(problem.widgetId)) byWidget.set(problem.widgetId, problem.message)
    return byWidget
  }, [form])
  const barProblems = useMemo(() => {
    const bySection = new Map<string, string>()
    if (form !== null) for (const problem of sectionProblems(form)) if (!bySection.has(problem.sectionId)) bySection.set(problem.sectionId, problem.message)
    return bySection
  }, [form])
  const values = !previewing ? newQuote : underwriterApp ? quote : sample
  const { visibility } = values
  let showing: Page | null = null
  if (form !== null) showing = previewing ? shownPage(form, pageId, visibility.pages) : activePage(form, pageId)
  const schema = form?.schema ?? null
  const live = useMemo(() => {
    if (showing === null || schema === null || !previewing) {
      return { page: showing, sections: showing === null ? NO_SECTIONS : showing.sections, fields: visibility.fields, fills: NO_FILLS, closed: NO_IDS, widgetFills: NO_FILLS, closedWidgets: NO_IDS }
    }
    // Preview: what shows, each section the underwriter can close with its fill, drawn closed unless open.
    const shown = previewSections(showing, visibility)
    const fills = new Map(shown.filter(collapses).map((section) => [section.id, sectionFill(schema, section, values)] as const))
    const closed = new Set(shown.filter((section) => !sectionOpen(section, sectionsOpen, fills.get(section.id))).map((section) => section.id))
    // Each Table and Collection the underwriter can close in a section drawn open, with its own fill.
    const widgetFills = new Map<string, SectionFill>()
    const closedWidgets = new Set<string>()
    for (const section of shown) {
      if (closed.has(section.id)) continue
      for (const widget of section.widgets) {
        if (!widgetCollapses(widget)) continue
        const fill = widgetsFill(schema, [widget], values)
        widgetFills.set(widget.id, fill)
        if (!sectionOpen(widget, widgetsOpen, fill)) closedWidgets.add(widget.id)
      }
    }
    const sections = shown.map((section) => (closed.has(section.id) ? closedSection(section) : section))
    return { page: showing, sections, fields: visibility.fields, fills, closed, widgetFills, closedWidgets }
  }, [showing, schema, previewing, visibility, values, sectionsOpen, widgetsOpen])
  // A section that starts closed and comes to hold a change from a new quote stays open, changed back or not.
  useLayoutEffect(() => {
    for (const [id, fill] of live.fills) {
      const section = live.sections.find((candidate) => candidate.id === id)
      if (section?.collapse === "closed" && !(id in sectionsOpen) && fill.changed > 0) setSectionOpen(id, true)
    }
    // And so does a Table or a Collection.
    for (const section of live.sections) {
      for (const widget of section.widgets) {
        const fill = live.widgetFills.get(widget.id)
        if (fill !== undefined && widgetCollapses(widget) && widget.collapse === "closed" && !(widget.id in widgetsOpen) && fill.changed > 0) setWidgetOpen(widget.id, true)
      }
    }
  }, [live, sectionsOpen, setSectionOpen, widgetsOpen, setWidgetOpen])
  // In Preview nothing moves under a pressed pointer, the sheet showing, which sections are
  // closed and the fields that show included, and the underwriter's place is kept.
  const { page, sections, fields, fills, closed, widgetFills, closedWidgets } = useHeldWhilePressed(live, previewing, viewport)
  // While building each section sits under the bar that names it; in Preview a section the
  // underwriter can close sits under its own bar, and the rest under none.
  const stack = useMemo(
    () => stackSections(sections, previewing ? (section: Section) => (collapses(section) ? COLLAPSE_BAR : 0) : SECTION_HEADER),
    [sections, previewing],
  )
  const theme = form?.theme ?? null
  const colours = useMemo(() => (theme === null ? null : sheetColours(theme)), [theme])
  useKeptPlace(viewport, stack, zoom, previewing && page !== null ? page.id : null)
  if (form === null) throw new Error("The sheet needs the form loaded")
  const width = page === null ? 0 : page.width
  const height = sheetHeight(stackBottom(stack))
  // While an edge is dragged, never less than the sheet as pressed, so the scroll stays put.
  const scrolled = { width: Math.max(width, heldSize?.w ?? 0), height: Math.max(height, heldSize?.h ?? 0) }
  // Each component's place in the stack, the form's order, and above them all the selected one, then the ghost.
  const layers = new Map((page === null ? [] : pageWidgets(page)).map((widget, index) => [widget.id, index + 1] as const))
  const top = layers.size + 1

  return (
    <div
      ref={viewportRef}
      data-testid="sheet-viewport"
      className="min-h-0 flex-1 overflow-auto"
      style={{ background: "var(--bg-canvas)", overflowAnchor: "none" }}
      onPointerDown={(event) => {
        // A press on a scrollbar, outside the viewport's client box, scrolls and selects nothing.
        const viewport = event.currentTarget
        const box = viewport.getBoundingClientRect()
        if (event.clientX - box.left - viewport.clientLeft >= viewport.clientWidth || event.clientY - box.top - viewport.clientTop >= viewport.clientHeight) return
        leaveField(event.currentTarget)
        select(null)
      }}
    >
      {page === null ? (
        <div className="grid h-full place-items-center text-xs" style={{ color: "var(--text-muted)" }}>
          No sheet shows for this quote.
        </div>
      ) : (
        <div className="relative" style={{ width: scrolled.width * zoom + SHEET_PADDING * 2, height: scrolled.height * zoom + SHEET_PADDING * 2 }}>
          <div
            ref={setSheet}
            data-testid="sheet"
            data-zoom={zoom}
            className="absolute select-none rounded-lg"
            style={{
              left: SHEET_PADDING,
              top: SHEET_PADDING,
              width,
              height,
              transform: `scale(${zoom})`,
              transformOrigin: "0 0",
              backgroundColor: form.theme.sheet_color ?? "var(--bg-base)",
              boxShadow: "0 0 0 1px var(--border)",
              backgroundImage: "radial-gradient(circle, var(--border) 1px, transparent 1px)",
              backgroundSize: `${GRID * 2}px ${GRID * 2}px`,
            }}
          >
            <SheetValuesContext value={values}>
              {stack.map(({ section, top: sectionTop }, index) => (
                <SheetSection key={section.id} section={section} top={sectionTop} building={!previewing} selected={!previewing && selectedSection === section.id} zoom={zoom}>
                  {previewing && collapses(section) && colours !== null && (
                    <CollapseBar
                      section={section}
                      open={!closed.has(section.id)}
                      fill={fills.get(section.id) ?? EMPTY}
                      colours={colours}
                      onToggle={() => setSectionOpen(section.id, closed.has(section.id))}
                    />
                  )}
                  {!previewing && (
                    <SectionBar
                      page={page}
                      section={section}
                      index={index}
                      zoom={zoom}
                      layer={top + 1}
                      selected={selectedSection === section.id}
                      hidden={!visibility.sections.has(section.id)}
                      conditions={section.show_when.conditions.length > 0 ? showWhenText(form, section.show_when) : null}
                      problem={barProblems.get(section.id) ?? null}
                      refocus={bars}
                    />
                  )}
                  {readingOrder(section.widgets).map((widget) => {
                    const selected = !previewing && selectedId === widget.id
                    return (
                      <SheetWidget
                        key={widget.id}
                        widget={widget}
                        schema={form.schema}
                        selected={selected}
                        problem={problems.get(widget.id) ?? null}
                        editable={!previewing}
                        // Preview draws only what shows, but for what a press holds, never faded.
                        hidden={!previewing && !visibility.widgets.has(widget.id)}
                        conditions={previewing || widget.show_when.conditions.length === 0 ? null : showWhenText(form, widget.show_when)}
                        fieldsShowing={fields}
                        closed={closedWidgets.has(widget.id)}
                        changed={widgetFills.get(widget.id)?.changed ?? 0}
                        broken={widgetFills.get(widget.id)?.broken ?? 0}
                        layer={selected ? top : (layers.get(widget.id) ?? top)}
                      />
                    )
                  })}
                </SheetSection>
              ))}
            </SheetValuesContext>
            {!previewing && <SectionMoveLine stack={stack} zoom={zoom} layer={top + 1} />}
            {!previewing && sheetSelected && <SheetHandles page={page} height={height} zoom={zoom} layer={top + 1} />}
            {!previewing && <DropGhost layer={top + 1} zoom={zoom} />}
          </div>
        </div>
      )}
    </div>
  )
}

/**
 * A section of the sheet: a strip as wide as the sheet, its components placed from its
 * top-left corner. While building it is a group named by its title, under its bar, outlined
 * in the accent colour while selected, the line drawn a screen pixel thick whatever the zoom.
 */
function SheetSection({
  section,
  top,
  building,
  selected,
  zoom,
  children,
}: {
  section: Section
  top: number
  building: boolean
  selected: boolean
  zoom: number
  children: ReactNode
}) {
  const line = 1 / zoom
  return (
    <div
      role={building ? "group" : undefined}
      aria-label={building ? section.title : undefined}
      data-testid={`sheet-section-${section.id}`}
      data-section-id={section.id}
      className="absolute left-0 w-full"
      style={{
        top,
        height: section.height,
        boxShadow: selected ? `inset 0 0 0 ${2 * line}px var(--accent)` : undefined,
      }}
    >
      {children}
    </div>
  )
}

/**
 * The sheet's handles while its own panel is open: one at the middle of its right edge,
 * `page.width` across, setting its width, and one under the middle of its bottom, `height`
 * down, setting its height through its last section's, at `layer`, over every component,
 * outlined a screen pixel thick whatever the zoom.
 */
function SheetHandles({ page, height, zoom, layer }: { page: Page; height: number; zoom: number; layer: number }) {
  const look = { zIndex: layer, border: `${1 / zoom}px solid var(--accent)`, background: "var(--bg-base)" }
  return (
    <>
      <div
        data-testid="sheet-edge-width"
        aria-hidden="true"
        title="Width"
        onPointerDown={(event) => startSheetResize(event, page.id, "width")}
        className="absolute cursor-col-resize rounded-sm"
        style={{ left: page.width - EDGE_HANDLE.h / 2, top: `calc(50% - ${EDGE_HANDLE.w / 2}px)`, width: EDGE_HANDLE.h, height: EDGE_HANDLE.w, ...look }}
      />
      <div
        data-testid="sheet-edge-height"
        aria-hidden="true"
        title="Height"
        onPointerDown={(event) => startSheetResize(event, page.id, "height")}
        className="absolute cursor-row-resize rounded-sm"
        style={{ left: `calc(50% - ${EDGE_HANDLE.w / 2}px)`, top: height - EDGE_HANDLE.h / 2, width: EDGE_HANDLE.w, height: EDGE_HANDLE.h, ...look }}
      />
    </>
  )
}

/**
 * Where a component being dragged out of the palette would land, or, for a section, the line
 * across the sheet where it would start, at `layer`, above every component.
 */
function DropGhost({ layer, zoom }: { layer: number; zoom: number }) {
  const creating = useWorkbenchViewStore((s) => s.creating)
  if (creating === null) return null
  if (creating.type === "section") {
    const drop = sectionDropAt(creating.clientX, creating.clientY)
    if (drop === null) return null
    const line = 2 / zoom
    return (
      <div
        data-testid="drop-ghost"
        className="pointer-events-none absolute left-0 w-full"
        style={{ top: drop.line - line / 2, height: line, zIndex: layer, background: "var(--accent)" }}
      >
        <span
          className="absolute left-2 -translate-y-1/2 rounded px-1.5 py-0.5 text-[11px] font-medium"
          style={{ top: line / 2, background: "var(--accent-soft)", color: "var(--text-accent)", border: "1px solid var(--accent)" }}
        >
          {"split" in drop.place ? "New section from here" : "New section"}
        </span>
      </div>
    )
  }
  const drop = dropAt(creating.type, creating.clientX, creating.clientY)
  if (drop === null) return null
  const { at } = drop
  return (
    <div
      data-testid="drop-ghost"
      className="pointer-events-none absolute grid place-items-center rounded-md border-2 border-dashed text-xs"
      style={{ left: at.x, top: at.y, width: at.w, height: at.h, zIndex: layer, borderColor: "var(--accent)", background: "var(--accent-soft)", color: "var(--text-accent)" }}
    >
      {paletteKind(creating.type).label}
    </div>
  )
}
