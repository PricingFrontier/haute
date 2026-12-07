/**
 * Zustand store for the workbench view's own state while it shows (specs/workbench):
 * the mode (building or Preview), whether the schema's pane is open over the sheets, whose
 * values Preview shows (the form's sample, or the underwriter app's
 * quote), which sheet, the selected component, the selected section or the sheet's own
 * panel, the sheet's zoom, a component being dragged out of the palette, a section being
 * moved by its header, the sheet's size as pressed while an edge is dragged, the properties
 * panel's width, the pane it last showed for each component and the folds left open in each
 * kind of panel, the schema's pane's width
 * and how it was left (its tables collapsed, the column whose details are open, its scroll
 * and its search),
 * the component copied, the sections the underwriter opened or closed, and the sheet and
 * viewport elements that drops are placed on and
 * the zoom fits to, and the schema's pane, where nothing drops. None of it is part of the form, so none is saved or undone.
 */
import { create } from "zustand"
import type { FormSpec, Page, Section } from "../api/types"
import { SHEET_PADDING, fitZoom as zoomToFit, type Size } from "../utils/sheetGeometry"
import { sheetVisibility, type SheetVisibility } from "../utils/sheetVisibility"
import { findSection, findWidget, type PaletteType, type Widget, type WidgetType } from "../utils/workbenchForm"
import useWorkbenchFormStore from "./useWorkbenchFormStore"
import useWorkbenchPreviewStore from "./useWorkbenchPreviewStore"

/** Building lays out the sheets and the schema; Preview uses the sheets as an underwriter would. */
export type WorkbenchMode = "build" | "preview"

/** A component or a section being dragged out of the palette, and where the pointer is. */
export interface Creating {
  type: PaletteType
  clientX: number
  clientY: number
}

/** A section being moved by its header, and the place on its sheet it would move to. */
export interface MovingSection {
  id: string
  to: number
}

/** A Table's or a Collection's properties pane: the data it shows, or how it shows it. */
export type WidgetPane = "config" | "display"

/** A kind of properties panel: the sheet's, a section's, or a component's by its type. */
export type PanelKind = "sheet" | "section" | WidgetType

/** A panel's fold, by its kind of panel and its title, as `openFolds` holds it. */
export const foldKey = (kind: PanelKind, title: string): string => `${kind}/${title}`

/** The schema row's open details, one at a time: its configuration, its database's or where it is used. */
export interface SchemaDetails {
  table: string
  column: string
  view: "config" | "database" | "uses"
}

/** A component copied, as it was then, and the section it was in. */
export interface Copied {
  widget: Widget
  sectionId: string
}

/** How far one Zoom In or Zoom Out changes the zoom. */
export const ZOOM_STEP = 0.1
export const MIN_ZOOM = 0.25
export const MAX_ZOOM = 2
const DEFAULT_PANEL_WIDTH = 360
/**
 * The schema's pane with its fields at full stretch: the schema editor's 896px beside a
 * 10px scrollbar and the pane's 4px drag handle. It opens at this width.
 */
export const SCHEMA_FULL_WIDTH = 896 + 10 + 4

/** The sheet `pageId` names, or the first when it names none: none chosen yet, or one removed. */
export function activePage(form: FormSpec, pageId: string | null): Page {
  return form.pages.find((page) => page.id === pageId) ?? form.pages[0]
}

/**
 * The sheet Preview shows of those that show (`shown`): the one `pageId` names while it
 * shows, else the first that does, else none.
 */
export function shownPage(form: FormSpec, pageId: string | null, shown: ReadonlySet<string>): Page | null {
  const chosen = activePage(form, pageId)
  return shown.has(chosen.id) ? chosen : (form.pages.find((page) => shown.has(page.id)) ?? null)
}

/** A sheet's sections that show, in order, each with only its components that show. */
export const previewSections = (page: Page, visibility: SheetVisibility): Section[] =>
  page.sections
    .filter((section) => visibility.sections.has(section.id))
    .map((section) => ({ ...section, widgets: section.widgets.filter((widget) => visibility.widgets.has(widget.id)) }))

interface WorkbenchViewState {
  mode: WorkbenchMode
  /** The schema's pane is open over the sheets, in either mode: read only in Preview. */
  schemaOpen: boolean
  /**
   * The sheets are the underwriter app's: Preview shows its quote, the Preview store's,
   * rather than the form's sample. The app sets it as it opens its release.
   */
  underwriterApp: boolean
  /** The sheet showing; null until one is chosen, which `activePage` reads as the first. */
  pageId: string | null
  /** The selected component, whose properties panel is open. */
  selectedId: string | null
  /** The showing sheet's own panel is open; never with a component or a section selected. */
  sheetSelected: boolean
  /** The selected section, whose panel is open; never with a component selected or the sheet's panel open. */
  sectionId: string | null
  zoom: number
  /** The sheets have been fitted to the viewport since the form was read: a zoom chosen since is kept. */
  fitted: boolean
  creating: Creating | null
  movingSection: MovingSection | null
  /**
   * The sheet's size as pressed, its height as drawn while building, while one of its
   * handles or a section's is dragged: the viewport scrolls over no less, so a sheet growing
   * shorter or narrower never scrolls the edge from the pointer.
   */
  heldSize: Size | null
  /** The properties panel's width, kept between openings. */
  panelWidth: number
  /** The schema's pane's width, kept between openings. */
  schemaWidth: number
  /**
   * The schema's pane as it was left, so it opens again as it was closed: the tables shown
   * collapsed, by name, the column and detail view open, how far it is scrolled and
   * the text filtering its columns, "" for none.
   */
  schemaCollapsed: ReadonlySet<string>
  schemaDetails: SchemaDetails | null
  schemaScroll: number
  schemaSearch: string
  /** The pane each component's properties panel last showed, by component id; Config until another is chosen. */
  widgetPanes: Record<string, WidgetPane>
  /**
   * The properties panel's folds open, by `foldKey`: none to start, and each as it was left
   * for its kind of panel while the editor is open, whatever is selected.
   */
  openFolds: ReadonlySet<string>
  /**
   * The sheets added to each Export's workbook of cells, by component id, that may hold no
   * cells yet: kept here so they outlast its Config pane; a sheet holding no cells is not saved.
   */
  exportSheets: Record<string, readonly string[]>
  /** The sheets shown closed in each Export's Cells, by component id, each in lower case. */
  exportCollapsed: Record<string, readonly string[]>
  /** The component Ctrl/Cmd+C copied, which Ctrl/Cmd+V pastes, or null. */
  copied: Copied | null
  /**
   * The sections the underwriter opened (true) or closed (false) in Preview and the app, by
   * id; one not here is as its `collapse` starts it (`sectionOpen`). A quote opened in the
   * app starts them all again.
   */
  sectionsOpen: Readonly<Record<string, boolean>>
  /** The Tables and Collections the underwriter opened or closed, by id, as `sectionsOpen` holds the sections. */
  widgetsOpen: Readonly<Record<string, boolean>>
  /** The sheet element and its scrolling viewport, while the sheets show. */
  sheet: HTMLElement | null
  viewport: HTMLElement | null
  /** The schema's pane while it is open, over the viewport's left part. */
  schemaPane: HTMLElement | null
  /** Switch to a mode, with nothing selected; the schema's pane stays as it is. */
  showMode: (mode: WorkbenchMode) => void
  /** Open or close the schema's pane, the selection kept: the sheet stays under it. */
  setSchemaOpen: (open: boolean) => void
  /** Show a sheet, in either mode, with nothing selected. */
  showPage: (pageId: string) => void
  /** Select a component, or nothing; either closes the sheet's panel and the section's. */
  select: (id: string | null) => void
  /** Open the showing sheet's own panel, no component or section selected. */
  selectSheet: () => void
  /** Select a section, opening its panel, no component selected. */
  selectSection: (id: string) => void
  setZoom: (zoom: number) => void
  zoomBy: (step: number) => void
  /**
   * Zoom so the sheet showing, in Preview the one the values show, fits the viewport
   * across, never past 100%, and count the sheets fitted.
   */
  fitZoom: () => void
  setCreating: (creating: Creating | null) => void
  setMovingSection: (moving: MovingSection | null) => void
  setHeldSize: (size: Size | null) => void
  setPanelWidth: (width: number) => void
  setSchemaWidth: (width: number) => void
  toggleSchemaCollapsed: (table: string) => void
  setSchemaDetails: (details: SchemaDetails | null) => void
  /** A table renamed (READ-23): whether it is collapsed, and its column whose details are open, follow it. */
  schemaTableRenamed: (from: string, to: string) => void
  /** A column of `table` renamed: its open details follow it. */
  schemaColumnRenamed: (table: string, from: string, to: string) => void
  setSchemaScroll: (top: number) => void
  setSchemaSearch: (text: string) => void
  setWidgetPane: (id: string, pane: WidgetPane) => void
  /** Open a fold closed, or close one open, by its `foldKey`. */
  toggleFold: (key: string) => void
  setExportSheets: (id: string, sheets: readonly string[]) => void
  setExportCollapsed: (id: string, sheets: readonly string[]) => void
  setCopied: (copied: Copied | null) => void
  /** Open or close a section the underwriter can close. */
  setSectionOpen: (id: string, open: boolean) => void
  /** Open or close a Table or a Collection the underwriter can close. */
  setWidgetOpen: (id: string, open: boolean) => void
  setSheet: (element: HTMLElement | null) => void
  setViewport: (element: HTMLElement | null) => void
  setSchemaPane: (element: HTMLElement | null) => void
}

const useWorkbenchViewStore = create<WorkbenchViewState>()((set, get) => ({
  mode: "build",
  schemaOpen: false,
  underwriterApp: false,
  pageId: null,
  selectedId: null,
  sheetSelected: false,
  sectionId: null,
  zoom: 1,
  fitted: false,
  creating: null,
  movingSection: null,
  heldSize: null,
  panelWidth: DEFAULT_PANEL_WIDTH,
  schemaWidth: SCHEMA_FULL_WIDTH,
  schemaCollapsed: new Set(),
  schemaDetails: null,
  schemaScroll: 0,
  schemaSearch: "",
  widgetPanes: {},
  openFolds: new Set(),
  exportSheets: {},
  exportCollapsed: {},
  copied: null,
  sectionsOpen: {},
  widgetsOpen: {},
  sheet: null,
  viewport: null,
  schemaPane: null,
  showMode: (mode) => set({ mode, selectedId: null, sheetSelected: false, sectionId: null }),
  setSchemaOpen: (schemaOpen) => set({ schemaOpen }),
  showPage: (pageId) => set({ pageId, selectedId: null, sheetSelected: false, sectionId: null }),
  select: (selectedId) => set({ selectedId, sheetSelected: false, sectionId: null }),
  selectSheet: () => set({ selectedId: null, sheetSelected: true, sectionId: null }),
  selectSection: (sectionId) => set({ selectedId: null, sheetSelected: false, sectionId }),
  // In whole percents, so steps of a tenth never leave 0.30000000000000004.
  setZoom: (zoom) => set({ zoom: Math.round(Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom)) * 100) / 100 }),
  zoomBy: (step) => get().setZoom(get().zoom + step),
  fitZoom: () => {
    const { viewport, pageId, mode, underwriterApp } = get()
    const { form } = useWorkbenchFormStore.getState()
    if (viewport === null || form === null) return
    let page: Page | null = activePage(form, pageId)
    if (mode === "preview") {
      const visibility = sheetVisibility(form, underwriterApp ? useWorkbenchPreviewStore.getState().quote : form.sample)
      page = shownPage(form, pageId, visibility.pages)
    }
    // Through the same bounds as the other zoom controls: a very wide sheet fits at the
    // minimum, never at nothing.
    get().setZoom(page === null ? 1 : zoomToFit(viewport.clientWidth - SHEET_PADDING * 2, page.width))
    set({ fitted: true })
  },
  setCreating: (creating) => set({ creating }),
  setMovingSection: (movingSection) => set({ movingSection }),
  setHeldSize: (heldSize) => set({ heldSize }),
  setPanelWidth: (panelWidth) => set({ panelWidth }),
  setSchemaWidth: (schemaWidth) => set({ schemaWidth }),
  toggleSchemaCollapsed: (tableId) =>
    set((s) => {
      const schemaCollapsed = new Set(s.schemaCollapsed)
      if (schemaCollapsed.has(tableId)) schemaCollapsed.delete(tableId)
      else schemaCollapsed.add(tableId)
      return { schemaCollapsed }
    }),
  setSchemaDetails: (schemaDetails) => set({ schemaDetails }),
  schemaTableRenamed: (from, to) =>
    set((s) => {
      const schemaCollapsed = new Set(s.schemaCollapsed)
      if (schemaCollapsed.delete(from)) schemaCollapsed.add(to)
      const details = s.schemaDetails
      const schemaDetails = details?.table === from ? { ...details, table: to } : details
      return { schemaCollapsed, schemaDetails }
    }),
  schemaColumnRenamed: (table, from, to) =>
    set(({ schemaDetails }) => (schemaDetails?.table === table && schemaDetails.column === from
      ? { schemaDetails: { ...schemaDetails, column: to } } : {})),
  setSchemaScroll: (schemaScroll) => set({ schemaScroll }),
  setSchemaSearch: (schemaSearch) => set({ schemaSearch }),
  setWidgetPane: (id, pane) => set((s) => ({ widgetPanes: { ...s.widgetPanes, [id]: pane } })),
  toggleFold: (key) =>
    set((s) => {
      const openFolds = new Set(s.openFolds)
      if (!openFolds.delete(key)) openFolds.add(key)
      return { openFolds }
    }),
  setExportSheets: (id, sheets) => set((s) => ({ exportSheets: { ...s.exportSheets, [id]: sheets } })),
  setExportCollapsed: (id, sheets) => set((s) => ({ exportCollapsed: { ...s.exportCollapsed, [id]: sheets } })),
  setCopied: (copied) => set({ copied }),
  setSectionOpen: (id, open) => set((s) => (s.sectionsOpen[id] === open ? {} : { sectionsOpen: { ...s.sectionsOpen, [id]: open } })),
  setWidgetOpen: (id, open) => set((s) => (s.widgetsOpen[id] === open ? {} : { widgetsOpen: { ...s.widgetsOpen, [id]: open } })),
  setSheet: (sheet) => set({ sheet }),
  setViewport: (viewport) => set({ viewport }),
  setSchemaPane: (schemaPane) => set({ schemaPane }),
}))

// A form read anew, on the view's first showing or after a branch switch, is fitted when its
// sheets next show; the zoom chosen for the form before is nobody's. A save or an undo is no
// read, however the history looks after it. The pane remembered for a component the form no
// longer has, deleted or read away, is forgotten, with the sheets added to it and those closed,
// and so is a section's opening or closing.
useWorkbenchFormStore.subscribe((state, previous) => {
  if (state.reads !== previous.reads) useWorkbenchViewStore.setState({ fitted: false })
  if (state.form === previous.form) return
  const { widgetPanes, exportSheets, exportCollapsed, sectionsOpen, widgetsOpen } = useWorkbenchViewStore.getState()
  const form = state.form
  const isGone = (id: string) => form === null || findWidget(form, id) === null
  if (Object.keys(widgetPanes).some(isGone)) useWorkbenchViewStore.setState({ widgetPanes: Object.fromEntries(Object.entries(widgetPanes).filter(([id]) => !isGone(id))) })
  if (Object.keys(exportSheets).some(isGone)) useWorkbenchViewStore.setState({ exportSheets: Object.fromEntries(Object.entries(exportSheets).filter(([id]) => !isGone(id))) })
  if (Object.keys(exportCollapsed).some(isGone)) useWorkbenchViewStore.setState({ exportCollapsed: Object.fromEntries(Object.entries(exportCollapsed).filter(([id]) => !isGone(id))) })
  if (Object.keys(widgetsOpen).some(isGone)) useWorkbenchViewStore.setState({ widgetsOpen: Object.fromEntries(Object.entries(widgetsOpen).filter(([id]) => !isGone(id))) })
  const sectionGone = (id: string) => form === null || findSection(form, id) === null
  if (Object.keys(sectionsOpen).some(sectionGone)) useWorkbenchViewStore.setState({ sectionsOpen: Object.fromEntries(Object.entries(sectionsOpen).filter(([id]) => !sectionGone(id))) })
})

// A quote opened in the underwriter app starts each section again as its `collapse` says.
useWorkbenchPreviewStore.subscribe((state, previous) => {
  if (state.opened !== previous.opened) useWorkbenchViewStore.setState({ sectionsOpen: {}, widgetsOpen: {} })
})

export default useWorkbenchViewStore
