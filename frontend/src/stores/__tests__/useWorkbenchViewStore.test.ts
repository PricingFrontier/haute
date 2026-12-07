/**
 * The workbench view's own state (specs/workbench): the mode, the schema's pane, which sheet
 * shows, a component, a section or the sheet's own panel selected, a section moved by
 * its header, the sections and components Preview draws, the zoom within its bounds and
 * fitted to the viewport, and the properties panel's width.
 */
import { beforeEach, describe, expect, it } from "vitest"
import { SHEET_PADDING, fitZoom } from "../../utils/sheetGeometry"
import { sheetVisibility } from "../../utils/sheetVisibility"
import { removeSection, removeWidget, withSampleCell } from "../../utils/workbenchForm"
import { coverForm, loadForm, sectionedForm, sheetForm, widgetsOf } from "../../workbench/__tests__/fixtures"
import useWorkbenchFormStore from "../useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../useWorkbenchPreviewStore"
import useWorkbenchViewStore, { MAX_ZOOM, MIN_ZOOM, activePage, previewSections, shownPage } from "../useWorkbenchViewStore"

/** A viewport `width` across, as the sheet's scrolling element reports it. */
function viewport(width: number): HTMLElement {
  const element = document.createElement("div")
  Object.defineProperty(element, "clientWidth", { value: width })
  return element
}

describe("useWorkbenchViewStore", () => {
  beforeEach(() => loadForm())

  it("shows a sheet with nothing selected, in either mode, the schema's pane kept open", () => {
    const store = useWorkbenchViewStore.getState
    store().setSchemaOpen(true)
    store().select("w_boxes")

    store().showPage("p2")
    expect(store()).toMatchObject({ mode: "build", schemaOpen: true, pageId: "p2", selectedId: null })

    store().showMode("preview")
    store().showPage("p1")
    expect(store()).toMatchObject({ mode: "preview", schemaOpen: true, pageId: "p1" })

    // The sheet named, or the first when none is or it was removed.
    expect(activePage(sheetForm(), "p2").id).toBe("p2")
    expect(activePage(sheetForm(), null).id).toBe("p1")
    expect(activePage(sheetForm(), "gone").id).toBe("p1")
  })

  it("fits the sheets after a read of the form, never after a save or an undo", () => {
    const view = useWorkbenchViewStore.getState
    useWorkbenchViewStore.setState({ fitted: true })

    // Edit, Save, Undo, Save: the history empty and the form as saved, at a new revision.
    useWorkbenchFormStore.setState({ revision: "rev-2", undoStack: [], dirty: false })
    expect(view().fitted).toBe(true)

    useWorkbenchFormStore.setState((state) => ({ revision: "rev-3", reads: state.reads + 1 }))
    expect(view().fitted).toBe(false)
  })

  it("keeps the zoom within its bounds, whether set, stepped or fitted", () => {
    const store = useWorkbenchViewStore.getState
    store().setZoom(5)
    expect(store().zoom).toBe(MAX_ZOOM)
    store().zoomBy(-5)
    expect(store().zoom).toBe(MIN_ZOOM)
    // In whole percents, however many steps of a tenth.
    store().setZoom(1)
    for (let step = 0; step < 7; step += 1) store().zoomBy(-0.1)
    expect(store().zoom).toBe(0.3)

    // Nothing to fit to: no viewport yet, or no form.
    store().setZoom(1)
    store().fitZoom()
    expect(store().zoom).toBe(1)
    store().setViewport(viewport(400))
    useWorkbenchFormStore.setState({ form: null })
    store().fitZoom()
    expect(store().zoom).toBe(1)

    loadForm()
    store().setViewport(viewport(400))
    store().fitZoom()
    expect(store().zoom).toBe(fitZoom(400 - SHEET_PADDING * 2, sheetForm().pages[0].width))
    expect(store().zoom).toBeLessThan(1)
    expect(store().zoom).toBeGreaterThanOrEqual(MIN_ZOOM)
  })

  it("opens the sheet's own panel or selects a component, never both, and closes the panel as another sheet or another of the view's sections shows", () => {
    const store = useWorkbenchViewStore.getState
    store().select("w_boxes")
    store().selectSheet()
    expect(store()).toMatchObject({ selectedId: null, sheetSelected: true })
    store().select("w_grid")
    expect(store()).toMatchObject({ selectedId: "w_grid", sheetSelected: false })

    store().selectSheet()
    store().showPage("p2")
    expect(store().sheetSelected).toBe(false)
    store().selectSheet()
    store().showMode("preview")
    expect(store().sheetSelected).toBe(false)
  })

  it("selects a section, opening its panel, never with a component selected or the sheet's panel open", () => {
    const store = useWorkbenchViewStore.getState
    store().select("w_boxes")
    store().selectSection("s_p1")
    expect(store()).toMatchObject({ sectionId: "s_p1", selectedId: null, sheetSelected: false })
    store().selectSheet()
    store().selectSection("s_p1")
    expect(store()).toMatchObject({ sectionId: "s_p1", selectedId: null, sheetSelected: false })

    // A component selected, or nothing, or the sheet's own panel opened: the section's closes.
    store().select("w_grid")
    expect(store()).toMatchObject({ sectionId: null, selectedId: "w_grid", sheetSelected: false })
    store().selectSection("s_p1")
    store().select(null)
    expect(store()).toMatchObject({ sectionId: null, selectedId: null })
    store().selectSection("s_p1")
    store().selectSheet()
    expect(store()).toMatchObject({ sectionId: null, sheetSelected: true })
  })

  it("closes the section's panel as another sheet or the other mode shows, but not as the schema's pane opens", () => {
    const store = useWorkbenchViewStore.getState
    store().selectSection("s_p1")
    store().showPage("p2")
    expect(store()).toMatchObject({ pageId: "p2", sectionId: null })

    store().selectSection("s_p2")
    store().setSchemaOpen(true)
    expect(store()).toMatchObject({ schemaOpen: true, sectionId: "s_p2" })
    store().showMode("preview")
    expect(store()).toMatchObject({ mode: "preview", schemaOpen: true, sectionId: null })
  })

  it("shows either mode with nothing selected, the schema's pane as it was, and opens and closes the pane keeping the selection", () => {
    const store = useWorkbenchViewStore.getState
    store().select("w_grid")
    store().setSchemaOpen(true)
    expect(store()).toMatchObject({ schemaOpen: true, selectedId: "w_grid" })
    store().setSchemaOpen(false)
    expect(store()).toMatchObject({ schemaOpen: false, selectedId: "w_grid" })

    store().showMode("preview")
    expect(store()).toMatchObject({ mode: "preview", schemaOpen: false, selectedId: null })
    store().setSchemaOpen(true)
    store().showMode("build")
    expect(store()).toMatchObject({ mode: "build", schemaOpen: true })

    // Its width, and how it was left, are kept between openings.
    store().setSchemaWidth(560)
    store().toggleSchemaCollapsed("t_policy")
    store().toggleSchemaCollapsed("t_items")
    store().toggleSchemaCollapsed("t_policy")
    store().setSchemaDetails({ table: "t_items", column: "c_limit", view: "config" })
    store().setSchemaScroll(120)
    store().setSchemaOpen(false)
    store().setSchemaOpen(true)
    expect(store()).toMatchObject({ schemaWidth: 560, schemaCollapsed: new Set(["t_items"]), schemaDetails: { table: "t_items", column: "c_limit", view: "config" }, schemaScroll: 120 })
  })

  it.each(["config", "database"] as const)("keeps the open %s view with its field when the column or table is renamed", (view) => {
    const store = useWorkbenchViewStore.getState
    store().setSchemaDetails({ table: "policy", column: "state", view })
    store().schemaColumnRenamed("equipment", "state", "region")
    store().schemaTableRenamed("equipment", "items")
    expect(store().schemaDetails).toEqual({ table: "policy", column: "state", view })
    store().schemaColumnRenamed("policy", "state", "region")
    expect(store().schemaDetails).toEqual({ table: "policy", column: "region", view })
    store().schemaTableRenamed("policy", "policy_details")
    expect(store().schemaDetails).toEqual({ table: "policy_details", column: "region", view })
  })

  it("follows a section dragged by its header, with the place it would move to, until it is let go", () => {
    loadForm(sectionedForm())
    const store = useWorkbenchViewStore.getState
    expect(store().movingSection).toBeNull()

    store().setMovingSection({ id: "s_policy", to: 1 })
    store().setMovingSection({ id: "s_policy", to: 2 })
    expect(store().movingSection).toEqual({ id: "s_policy", to: 2 })
    store().setMovingSection(null)
    expect(store().movingSection).toBeNull()
  })

  it("in Preview reads the sheet chosen while it shows, else the first that shows, else none", () => {
    const form = sheetForm()
    expect(shownPage(form, "p2", new Set(["p1", "p2"]))?.id).toBe("p2")
    expect(shownPage(form, "p2", new Set(["p1"]))?.id).toBe("p1")
    expect(shownPage(form, null, new Set(["p2"]))?.id).toBe("p2")
    expect(shownPage(form, "p1", new Set())).toBeNull()
  })

  it("in Preview keeps a sheet's sections that show, in order, each with only its components that show", () => {
    const form = sectionedForm()
    // The note shows only while the policy's state is NY.
    widgetsOf(form, 0, 2)[0].show_when = { match: "all", conditions: [{ table: "policy", column: "state", op: "equals", values: ["NY"], field: null, days: 0 }] }
    const [policy, flood, notes] = form.pages[0].sections

    // Nothing typed: Flood hidden with cover unticked, and Notes shown without its note,
    // its place in the section left empty.
    expect(previewSections(form.pages[0], sheetVisibility(form, {}))).toEqual([policy, { ...notes, widgets: [] }])
    // Cover ticked and the state NY: every section in the sheet's order, each whole.
    const quote = { policy: [{ cover: true, state: "NY" }] }
    expect(previewSections(form.pages[0], sheetVisibility(form, quote))).toEqual([policy, flood, notes])
    // A hidden sheet's sections, none: the Cover sheet's while cover is unticked.
    expect(previewSections(form.pages[1], sheetVisibility(form, {}))).toEqual([])
    // The sheet keeps its components.
    expect(notes.widgets.map((widget) => widget.id)).toEqual(["w_note"])
  })

  it("fits the sheet showing across: while building the one chosen, in Preview the one the sample shows, or in the underwriter app its quote", () => {
    // Sheet 1 is 2000 across and the Cover sheet, shown only while cover is ticked, 800, in
    // a viewport holding 1000 inside its padding.
    const form = coverForm()
    form.pages[0].width = 2000
    form.pages[1].width = 800
    loadForm(form)
    const store = useWorkbenchViewStore.getState
    store().setViewport(viewport(1000 + SHEET_PADDING * 2))
    store().showPage("p2")

    // While building, the sheet chosen, shown or not, never past 100%.
    store().fitZoom()
    expect(store().zoom).toBe(1)
    // In Preview, with cover unticked, the first sheet shows in its place.
    store().showMode("preview")
    store().fitZoom()
    expect(store().zoom).toBe(0.5)
    useWorkbenchFormStore.getState().change((spec) => withSampleCell(spec, "policy", 0, "cover", true))
    store().fitZoom()
    expect(store().zoom).toBe(1)

    // The app's quote, not the sample, decides there.
    loadForm(form)
    useWorkbenchViewStore.setState({ underwriterApp: true, viewport: viewport(1000 + SHEET_PADDING * 2), pageId: "p2" })
    store().showMode("preview")
    useWorkbenchPreviewStore.setState({ quote: {} })
    store().fitZoom()
    expect(store().zoom).toBe(0.5)
    useWorkbenchPreviewStore.setState({ quote: { policy: [{ cover: true }] } })
    store().fitZoom()
    expect(store().zoom).toBe(1)
  })

  it("forgets the pane remembered, and an Export's sheets added and closed, for a component the form no longer has", () => {
    const view = useWorkbenchViewStore.getState
    view().setWidgetPane("w_grid", "display")
    view().setWidgetPane("w_boxes", "display")
    view().setExportSheets("w_grid", ["Sheet1"])
    view().setExportSheets("w_boxes", ["Slip"])
    view().setExportCollapsed("w_grid", ["sheet1"])
    view().setExportCollapsed("w_boxes", ["slip"])

    useWorkbenchFormStore.getState().change((form) => removeWidget(form, "w_grid"))
    expect(view().widgetPanes).toEqual({ w_boxes: "display" })
    expect(view().exportSheets).toEqual({ w_boxes: ["Slip"] })
    expect(view().exportCollapsed).toEqual({ w_boxes: ["slip"] })
  })

  it("keeps the sections the underwriter opened and closed, forgetting one the form no longer has, and starts them all again as the app opens a quote", () => {
    loadForm(sectionedForm())
    const view = useWorkbenchViewStore.getState
    view().setSectionOpen("s_flood", false)
    view().setSectionOpen("s_notes", true)
    expect(view().sectionsOpen).toEqual({ s_flood: false, s_notes: true })

    useWorkbenchFormStore.getState().change((form) => removeSection(form, "s_notes"))
    expect(view().sectionsOpen).toEqual({ s_flood: false })

    useWorkbenchPreviewStore.getState().open({}, null, false)
    expect(view().sectionsOpen).toEqual({})
  })

  it("keeps the properties panel's width between openings", () => {
    useWorkbenchViewStore.getState().setPanelWidth(420)

    expect(useWorkbenchViewStore.getState().panelWidth).toBe(420)
  })
})
