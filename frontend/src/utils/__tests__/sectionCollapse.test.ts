/**
 * Sections the underwriter closes and opens (specs/workbench, Collapsing): what a closed
 * section's bar counts, the fields that show changed from what a new quote starts with, and
 * whether Preview draws a section open.
 */
import { describe, expect, it } from "vitest"
import type { FormSpec } from "../../api/types"
import { coverForm, fieldsWidget, section } from "../../workbench/__tests__/fixtures"
import { closedSection, sectionFill, sectionOpen, type FillValues } from "../sectionCollapse"
import { PLAIN_COLUMN_LOOK } from "../workbenchForm"
import { sheetVisibility } from "../sheetVisibility"
import type { RowsByTable } from "../sheetValues"

/** The cover form's first sheet's one section, holding the policy's boxes and the equipment's Table. */
const coverSection = (form: FormSpec) => form.pages[0].sections[0]

/** The sheet's values as `sectionFill` reads them: `rows`, `problems` and `locked` as given, and what they show. */
const valuesOf = (form: FormSpec, rows: RowsByTable, problems: Record<string, string> = {}, locked: ReadonlySet<string> = new Set()): FillValues => ({
  rows,
  problems,
  visibility: sheetVisibility(form, rows),
  locked,
})

describe("sectionFill", () => {
  it("counts each field that shows once however many rows change it, and each cell breaking its rules", () => {
    const form = coverForm()
    const rows: RowsByTable = { policy: [{ state: "NY" }], equipment: [{ item: "Crane", value: "lots" }, { item: "Hoist" }] }

    const fill = sectionFill(form.schema, coverSection(form), valuesOf(form, rows, { "equipment:0:value": "Not a number", "policy:0:state": "Required" }))

    // State, item and value have changed; cover has not. Two cells break their rules.
    expect(fill).toEqual({ changed: 3, broken: 2 })
  })

  it("counts no default left as a new quote starts it, no column the app sets and no field that does not show", () => {
    const form = coverForm()
    form.schema.tables[0].inputs = form.schema.tables[0].inputs.map((column) => (column.name === "state" ? { ...column, default_value: "CA" } : column))
    // Year shows only while cover is ticked: its value, typed before, is not counted.
    const boxes = fieldsWidget(form, "w_boxes")
    if (boxes.type !== "collection") throw new Error("The policy's boxes are a Collection")
    boxes.fields.push({ table: "policy", column: "year" })
    boxes.column_looks.push({
      ...PLAIN_COLUMN_LOOK,
      table: "policy",
      column: "year",
      show_when: { match: "all", conditions: [{ table: "policy", column: "cover", op: "ticked", values: [], field: null, days: 0 }] },
    })
    const rows = { policy: [{ state: "CA", year: "2026" }], equipment: [{ item: "Crane" }] }

    expect(sectionFill(form.schema, coverSection(form), valuesOf(form, rows)).changed).toBe(1)
    expect(sectionFill(form.schema, coverSection(form), valuesOf(form, rows, {}, new Set(["equipment:item"]))).changed).toBe(0)
  })

  it("counts a tick taken off a box ticked to start, and text cleared from a default, but not a box left unticked where nothing starts, nor a table with no row", () => {
    const form = coverForm()
    form.schema.tables[0].inputs = form.schema.tables[0].inputs.map((column) =>
      column.name === "cover" ? { ...column, default_value: true } : column.name === "state" ? { ...column, default_value: "CA" } : column,
    )
    const changed = (rows: RowsByTable) => sectionFill(form.schema, coverSection(form), valuesOf(form, rows)).changed

    expect(changed({ policy: [{ cover: true, state: "CA" }] })).toBe(0)
    expect(changed({ policy: [{ cover: false, state: "CA" }] })).toBe(1)
    expect(changed({ policy: [{ cover: true, state: "" }] })).toBe(1)
    expect(changed({})).toBe(0)
    // The equipment starts with nothing: an unticked or blank value there is no change.
    expect(changed({ policy: [{ cover: true, state: "CA" }], equipment: [{ item: "  " }] })).toBe(0)
  })
})

describe("sectionOpen", () => {
  const empty = { changed: 0, broken: 0 }
  it("draws a section open that never collapses, else as the underwriter left it, else as it starts, one starting closed opening once a field of it has changed", () => {
    expect(sectionOpen(section("s"), { s: false }, empty)).toBe(true)
    expect(sectionOpen(section("s", [], { collapse: "open" }), {}, empty)).toBe(true)
    expect(sectionOpen(section("s", [], { collapse: "open" }), { s: false }, empty)).toBe(false)
    expect(sectionOpen(section("s", [], { collapse: "closed" }), {}, empty)).toBe(false)
    expect(sectionOpen(section("s", [], { collapse: "closed" }), {}, { changed: 1, broken: 0 })).toBe(true)
    expect(sectionOpen(section("s", [], { collapse: "closed" }), { s: false }, { changed: 1, broken: 0 })).toBe(false)
  })

  it("draws a closed section as its bar alone", () => {
    const form = coverForm()
    expect(closedSection(coverSection(form))).toEqual({ ...coverSection(form), height: 0, widgets: [] })
  })
})
