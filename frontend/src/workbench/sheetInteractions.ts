/**
 * Pointer interactions on a sheet while building (specs/workbench): dragging a new
 * component or a new section out of the palette, moving or resizing a component by its
 * frame or a handle, setting a section's height by its handle or moving the section by its
 * header, and setting the sheet's width or height by its own handles; and deleting a
 * section, asking first (`confirmed`). Positions on the sheet are in unzoomed pixels, each
 * section under the bar that names it while building (`SECTION_HEADER`);
 * a gesture follows the pointer on the live sheet, so a scroll while dragging is followed
 * too, and ends at a release, on a release outside the window (a move with no button down)
 * and when the window loses the focus. A move or a resize is one undo step: the form is
 * recorded when the pointer first moves, and each step after that replaces it without
 * history by a form made afresh from the form as pressed, so a click that does not move
 * records nothing and only the section a component lands in grows.
 */
import type { PointerEvent as ReactPointerEvent } from "react"
import type { FormSpec, Page, Section } from "../api/types"
import { commitOpenDrafts } from "../components/form/useCommittedDraft"
import { confirmed } from "../stores/useQuestionStore"
import useWorkbenchFormStore from "../stores/useWorkbenchFormStore"
import useWorkbenchViewStore, { activePage } from "../stores/useWorkbenchViewStore"
import {
  clearLine,
  cutRun,
  MIN_SECTION_HEIGHT,
  moveRect,
  placeAt,
  resizeRect,
  SECTION_HEADER,
  sectionAt,
  sectionsHeight,
  sheetHeight,
  snap,
  stackBottom,
  stackSections,
  type Handle,
  type Rect,
  type Stacked,
} from "../utils/sheetGeometry"
import {
  addSection,
  addWidget,
  addWidgetInFreePlace,
  createSection,
  createWidget,
  findSection,
  findWidget,
  formPartIds,
  keptInside,
  moveSection,
  placeWidget,
  removeSection,
  setPageHeight,
  setPageWidth,
  setSectionHeight,
  splitSection,
  updateWidget,
  type PaletteType,
  type WidgetType,
} from "../utils/workbenchForm"
import { WIDGET_KINDS } from "./widgetKinds"

/** Where the pointer sits relative to a new component's top-left corner while dragging it in. */
const GRAB = { x: 16, y: 12 }
const DRAG_THRESHOLD = 4

/** A sheet's sections as building draws them, each under its header. */
export const buildStack = (page: Page): Stacked<Section>[] => stackSections(page.sections, SECTION_HEADER)

/** Where a component dragged in lands: its section, its place in it, and the same place on the sheet. */
export interface Drop {
  sectionId: string
  rect: Rect
  at: Rect
}

/**
 * Where a section dragged in starts: at `line` down the sheet, either splitting the section
 * there (`split`, `at` down it) or put in at a place among the sheet's sections (`index`).
 */
export interface SectionDrop {
  line: number
  place: { split: string; at: number } | { index: number }
}

/** The point is inside the element's box. */
function within(clientX: number, clientY: number, box: DOMRect): boolean {
  return clientX >= box.left && clientX <= box.right && clientY >= box.top && clientY <= box.bottom
}

/**
 * The showing sheet and a pointer's place on it, unzoomed, or null off the viewport, over the
 * schema's pane covering it or above the sheet; beside the sheet, left or right of it, is on
 * it, a component landing at its edge.
 */
function onSheet(clientX: number, clientY: number): { page: Page; px: number; py: number } | null {
  const { sheet, viewport, schemaPane, zoom, pageId } = useWorkbenchViewStore.getState()
  const { form } = useWorkbenchFormStore.getState()
  if (sheet === null || viewport === null || form === null) return null
  if (!within(clientX, clientY, viewport.getBoundingClientRect())) return null
  if (schemaPane !== null && within(clientX, clientY, schemaPane.getBoundingClientRect())) return null
  const origin = sheet.getBoundingClientRect()
  const px = (clientX - origin.left) / zoom
  const py = (clientY - origin.top) / zoom
  if (py < 0) return null
  return { page: activePage(form, pageId), px, py }
}

/**
 * The place in its section, snapped once in its section's coordinates and kept inside it,
 * never across its top or its bottom or the right edge of a sheet `width` wide
 * (`keptInside`), of a component whose place on the sheet is `rect`, in the section its top
 * edge is over among `stack`. A section's top need not be on the grid (a typed height), so
 * snapping on the sheet first would move a component sideways dragged off its row.
 */
function landing<T extends { id: string; height: number }>(stack: readonly Stacked<T>[], rect: Rect, width: number): { section: Stacked<T>; rect: Rect } | null {
  const section = sectionAt(stack, rect.y)
  if (section === null) return null
  return { section, rect: { ...rect, x: keptInside(snap(rect.x), rect.w, width), y: keptInside(snap(rect.y - section.top), rect.h, section.section.height) } }
}

/** Where dropping a palette item at this pointer position would put a component, or null off the sheet. */
export function dropAt(type: WidgetType, clientX: number, clientY: number): Drop | null {
  const point = onSheet(clientX, clientY)
  if (point === null) return null
  const landed = landing(buildStack(point.page), placeAt(point.px - GRAB.x, point.py - GRAB.y, WIDGET_KINDS[type].size), point.page.width)
  if (landed === null) return null
  const { section, rect } = landed
  return { sectionId: section.section.id, rect, at: { ...rect, y: section.top + rect.y } }
}

/**
 * Where dropping a section at this pointer position would start it, or null off the sheet:
 * inside a section, a split at the grid line nearest the pointer, moved to the nearer edge of
 * any component it would cut through (`clearLine`) and never less than `MIN_SECTION_HEIGHT`
 * down it, the least the section above can be (nearer its top than that, in before it or at
 * the first clear line that far down, whichever is nearer the pointer); on a section's bar
 * or at its very top, in before it; at its very bottom, in after it; below the last section,
 * at the end. The line drawn while dragging is where the section starts once dropped.
 */
export function sectionDropAt(clientX: number, clientY: number): SectionDrop | null {
  const point = onSheet(clientX, clientY)
  if (point === null) return null
  const stack = buildStack(point.page)
  const bottom = stackBottom(stack)
  const target = point.py >= bottom ? undefined : sectionAt(stack, point.py)
  if (target === undefined || target === null) return { line: bottom, place: { index: stack.length } }
  const index = stack.indexOf(target)
  const { widgets } = target.section
  const y = snap(point.py - target.top)
  let at = clearLine(widgets, y)
  if (at > 0 && at < MIN_SECTION_HEIGHT) {
    const below = cutRun(widgets, MIN_SECTION_HEIGHT).bottom
    at = y <= below - y ? 0 : below
  }
  if (at <= 0) return { line: target.top - SECTION_HEADER, place: { index } }
  if (at >= target.section.height) return { line: target.top + target.section.height, place: { index: index + 1 } }
  return { line: target.top + at, place: { split: target.section.id, at } }
}

/** Where the pointer was last, in the window. */
interface Pointer {
  clientX: number
  clientY: number
}

/** A place in the window as a place on the showing sheet, unzoomed, from the sheet as it is now. */
function onLiveSheet({ clientX, clientY }: Pointer): { x: number; y: number } {
  const { sheet, zoom } = useWorkbenchViewStore.getState()
  const origin = sheet?.getBoundingClientRect() ?? { left: 0, top: 0 }
  return { x: (clientX - origin.left) / zoom, y: (clientY - origin.top) / zoom }
}

/**
 * Follow the pointer until the gesture ends, calling `onMove` with how far it has moved over
 * the sheet, unzoomed, taken from the sheet as it is at each step, so a scroll of the sheet
 * under a still pointer moves what is dragged too. The gesture ends with `onEnd` at a
 * release (`released` true once it moved), and without one at a cancel, a release outside
 * the window (seen as a move with no button down) or the window losing the focus; what it
 * returns stops following at once, without `onEnd`.
 */
function track(
  e: ReactPointerEvent,
  cursor: string,
  onMove: (dx: number, dy: number, pointer: Pointer) => void,
  onEnd: (released: boolean, pointer: Pointer) => void,
): () => void {
  const start = onLiveSheet(e)
  let last: Pointer = { clientX: e.clientX, clientY: e.clientY }
  let moved = false
  const follow = () => {
    const at = onLiveSheet(last)
    const dx = at.x - start.x
    const dy = at.y - start.y
    const { zoom } = useWorkbenchViewStore.getState()
    if (!moved && Math.hypot(dx * zoom, dy * zoom) < DRAG_THRESHOLD) return
    if (!moved) document.body.style.cursor = cursor
    moved = true
    onMove(dx, dy, last)
  }
  const move = (event: PointerEvent) => {
    // Released outside the window, where its release was never seen.
    if (event.buttons === 0) {
      finish(false)
      return
    }
    last = { clientX: event.clientX, clientY: event.clientY }
    follow()
  }
  const scrolled = () => {
    if (moved) follow()
  }
  const stop = () => {
    window.removeEventListener("pointermove", move)
    window.removeEventListener("pointerup", up)
    window.removeEventListener("pointercancel", cancel)
    window.removeEventListener("blur", cancel)
    window.removeEventListener("scroll", scrolled, true)
    document.body.style.cursor = ""
  }
  const finish = (released: boolean) => {
    stop()
    onEnd(moved && released, last)
  }
  const up = (event: PointerEvent) => {
    last = { clientX: event.clientX, clientY: event.clientY }
    finish(true)
  }
  const cancel = () => finish(false)
  window.addEventListener("pointermove", move)
  window.addEventListener("pointerup", up)
  window.addEventListener("pointercancel", cancel)
  window.addEventListener("blur", cancel)
  // A scroll anywhere under the gesture, the sheet's viewport among them.
  window.addEventListener("scroll", scrolled, true)
  return stop
}

/** The palette drag under way, stopped when another starts. */
let creating: (() => void) | null = null

/**
 * Commit a field being typed into before a gesture reads the form. A press whose default is
 * prevented does not move the focus, and a press on the empty sheet closes the panel before
 * the focus moves, so the field would keep what was typed, lost when the panel it is in goes
 * or written over by the gesture; the field is left and what was typed into it committed
 * (`commitOpenDrafts`), so the form is read after that, and the edit is an undo step apart
 * from the gesture's.
 */
export function leaveField(pressed: EventTarget): void {
  const focused = document.activeElement
  if (!(focused instanceof HTMLElement) || focused === pressed) return
  focused.blur()
  commitOpenDrafts()
}

/**
 * Drag a palette item onto the sheet; released there, a component is added to its section
 * and selected, or a section is started where it was dropped and selected. A click adds
 * nothing.
 */
export function startCreate(e: ReactPointerEvent, type: PaletteType): void {
  if (e.button !== 0) return
  e.preventDefault()
  leaveField(e.currentTarget)
  const { setCreating } = useWorkbenchViewStore.getState()
  creating?.()
  const stop = track(
    e,
    "grabbing",
    (_dx, _dy, event) => setCreating({ type, clientX: event.clientX, clientY: event.clientY }),
    (moved, event) => {
      creating = null
      setCreating(null)
      if (!moved) return
      const { form, change } = useWorkbenchFormStore.getState()
      if (form === null) return
      const view = useWorkbenchViewStore.getState()
      const page = activePage(form, view.pageId)
      if (type === "section") {
        const drop = sectionDropAt(event.clientX, event.clientY)
        if (drop === null) return
        const section = createSection(page, undefined, formPartIds(form))
        const { place } = drop
        change((spec) => ("split" in place ? splitSection(spec, place.split, place.at, section) : addSection(spec, page.id, section, place.index)))
        view.showPage(page.id)
        view.selectSection(section.id)
        return
      }
      const drop = dropAt(type, event.clientX, event.clientY)
      if (drop === null) return
      const widget = createWidget(type, drop.rect, form)
      change((spec) => addWidget(spec, drop.sectionId, widget))
      view.showPage(page.id)
      view.select(widget.id)
    },
  )
  creating = () => {
    stop()
    creating = null
    setCreating(null)
  }
}

/**
 * Add what a palette item makes without a pointer, as Enter on it does: a component into
 * the selected section, else the selected component's, else the sheet's first, at the
 * first place free there (`addWidgetInFreePlace`); a section after the selected one, or
 * the selected component's, else at the sheet's foot. What is added is selected, and its
 * id answered: a component's, for the palette to give it the focus; null for a section.
 */
export function createWithoutPointer(type: PaletteType): string | null {
  const { form, change } = useWorkbenchFormStore.getState()
  if (form === null) return null
  const view = useWorkbenchViewStore.getState()
  const page = activePage(form, view.pageId)
  const selected = view.selectedId === null ? null : findWidget(form, view.selectedId)
  const at = page.sections.findIndex((section) => section.id === (view.sectionId ?? selected?.section.id))
  if (type === "section") {
    const section = createSection(page, undefined, formPartIds(form))
    change((spec) => addSection(spec, page.id, section, at === -1 ? page.sections.length : at + 1))
    view.showPage(page.id)
    view.selectSection(section.id)
    return null
  }
  let id = ""
  change((spec) => {
    const added = addWidgetInFreePlace(spec, page.sections[Math.max(at, 0)].id, type, WIDGET_KINDS[type].size)
    id = added.id
    return added.spec
  })
  view.showPage(page.id)
  view.select(id)
  return id
}

/**
 * Drag a component, into the section its top edge is over, or resize it by one of its
 * handles within its section. Clicking without moving just selects it.
 */
export function startTransform(e: ReactPointerEvent, id: string, handle?: Handle): void {
  if (e.button !== 0) return
  e.stopPropagation()
  e.preventDefault()
  // A cell focused earlier would otherwise keep taking the keys meant for the selected component.
  leaveField(e.currentTarget)
  const { select } = useWorkbenchViewStore.getState()
  const { form } = useWorkbenchFormStore.getState()
  const found = form === null ? null : findWidget(form, id)
  if (form === null || found === null) return
  select(id)
  // Each step is made from the form as pressed: only the section the component ends in
  // grows, so none above it moves and the component stays under the pointer.
  const pressed = form
  const { x, y, w, h } = found.widget
  const original = { x, y, w, h }
  const { min } = WIDGET_KINDS[found.widget.type]
  const stack = buildStack(found.page)
  const top = stack.find((stacked) => stacked.section.id === found.section.id)?.top ?? 0
  const stop = track(
    e,
    handle ? `${handle}-resize` : "grabbing",
    (dx, dy) => {
      const store = useWorkbenchFormStore.getState()
      if (store.form === null) return
      if (handle) {
        store.setFormRaw(updateWidget(pressed, id, resizeRect(original, handle, dx, dy, min)))
        return
      }
      const landed = landing(stack, moveRect({ ...original, y: top + original.y }, dx, dy), found.page.width)
      if (landed !== null) store.setFormRaw(placeWidget(pressed, id, landed.section.section.id, landed.rect))
    },
    // Released or cancelled where it is: one undo step, none for a gesture that changed nothing.
    () => useWorkbenchFormStore.getState().endGesture(),
  )
  useWorkbenchFormStore.getState().beginGesture(pressed, stop)
}

/**
 * Drag a section's edge to set its height, on the grid and never under what it holds, one
 * undo step; a click, or a drag held at the least it can be, sets nothing.
 */
export function startSectionResize(e: ReactPointerEvent, sectionId: string): void {
  if (e.button !== 0) return
  e.stopPropagation()
  e.preventDefault()
  leaveField(e.currentTarget)
  const { form } = useWorkbenchFormStore.getState()
  const found = form === null ? null : findSection(form, sectionId)
  if (form === null || found === null) return
  const pressed = form
  const { height } = found.section
  const stop = track(
    e,
    "row-resize",
    (_dx, dy) => {
      const store = useWorkbenchFormStore.getState()
      if (store.form === null) return
      store.setFormRaw(setSectionHeight(pressed, sectionId, snap(height + dy)))
    },
    () => useWorkbenchFormStore.getState().endGesture(),
  )
  beginEdgeGesture(pressed, found.page, stop)
}

/**
 * Begin a gesture dragging an edge, a section's bottom or the sheet's, on `page` in the form
 * as `pressed`: the sheet's size as pressed held in the view store until the gesture stops,
 * so the viewport scrolls over no less. A sheet growing shorter or narrower would otherwise
 * shrink what the viewport scrolls over, and the scroll it gives up carries the sheet under
 * the pointer, which then moves the edge further still.
 */
function beginEdgeGesture(pressed: FormSpec, page: Page, stop: () => void): void {
  useWorkbenchFormStore.getState().beginGesture(pressed, () => {
    stop()
    useWorkbenchViewStore.getState().setHeldSize(null)
  })
  // Once the gesture has begun, since beginning one stops any other, which lets its size go.
  useWorkbenchViewStore.getState().setHeldSize({ w: page.width, h: sheetHeight(stackBottom(buildStack(page))) })
}

/**
 * Drag one of the showing sheet's handles to set its width, or its height through its last
 * section's (`setPageHeight`), from the size as pressed, snapped, one undo step, a gesture as
 * a section's resize is.
 */
export function startSheetResize(e: ReactPointerEvent, pageId: string, edge: "width" | "height"): void {
  if (e.button !== 0) return
  e.stopPropagation()
  e.preventDefault()
  leaveField(e.currentTarget)
  const { form } = useWorkbenchFormStore.getState()
  const page = form?.pages.find((sheet) => sheet.id === pageId)
  if (form === null || page === undefined) return
  const pressed = form
  const { width } = page
  const height = sectionsHeight(page.sections)
  const stop = track(
    e,
    edge === "width" ? "col-resize" : "row-resize",
    (dx, dy) => {
      const store = useWorkbenchFormStore.getState()
      if (store.form === null) return
      store.setFormRaw(edge === "width" ? setPageWidth(pressed, pageId, snap(width + dx)) : setPageHeight(pressed, pageId, snap(height + dy)))
    },
    () => useWorkbenchFormStore.getState().endGesture(),
  )
  beginEdgeGesture(pressed, page, stop)
}

/**
 * The place a section at `from` would move to with the pointer `y` down the sheet: after
 * every other section whose middle is above the pointer.
 */
export const sectionPlace = (stack: readonly Stacked<{ height: number }>[], from: number, y: number): number =>
  stack.filter(({ section, top }, index) => index !== from && top + section.height / 2 < y).length

/**
 * Drag a section's header up or down past others to move the section there, one undo step
 * on release; `movingSection` follows the pointer meanwhile. A click moves nothing, and an
 * edit or an undo made meanwhile ends the drag, moving nothing.
 */
export function startSectionMove(e: ReactPointerEvent, sectionId: string): void {
  if (e.button !== 0) return
  leaveField(e.currentTarget)
  const { form } = useWorkbenchFormStore.getState()
  const found = form === null ? null : findSection(form, sectionId)
  if (form === null || found === null) return
  const { page, index } = found
  const stack = buildStack(page)
  const stop = track(
    e,
    "grabbing",
    (_dx, _dy, event) => {
      const { sheet, zoom, setMovingSection } = useWorkbenchViewStore.getState()
      if (sheet === null) return
      setMovingSection({ id: sectionId, to: sectionPlace(stack, index, (event.clientY - sheet.getBoundingClientRect().top) / zoom) })
    },
    (moved) => {
      const { movingSection } = useWorkbenchViewStore.getState()
      useWorkbenchFormStore.getState().endGesture()
      if (!moved || movingSection === null || movingSection.to === index) return
      useWorkbenchFormStore.getState().change((spec) => moveSection(spec, page.id, index, movingSection.to))
    },
  )
  // A gesture that changes nothing until its release, so an edit or an undo meanwhile, which
  // could move the section at `index`, ends it.
  useWorkbenchFormStore.getState().beginGesture(form, () => {
    stop()
    useWorkbenchViewStore.getState().setMovingSection(null)
  })
}

/**
 * Delete a section with its components, asking first while components are in it; a sheet's
 * last section is never removed. The section's panel closes with it.
 */
export async function deleteSection(page: Page, section: Section): Promise<void> {
  if (page.sections.length === 1) return
  const count = section.widgets.length
  const title = `Delete "${section.title}" and the ${count} ${count === 1 ? "component" : "components"} in it?`
  if (count > 0 && !(await confirmed({ title, text: "The schema and the sample stay.", confirm: "Delete", danger: true }))) return
  useWorkbenchFormStore.getState().change((spec) => removeSection(spec, section.id))
  const view = useWorkbenchViewStore.getState()
  if (view.sectionId === section.id) view.select(null)
}
