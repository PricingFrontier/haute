/**
 * Sections the underwriter closes and opens (specs/workbench, Collapsing): whether one can
 * be, what its bar counts while it is closed, whether Preview draws it open, and what is
 * drawn of one closed. Closing changes only what is drawn: what shows and what is priced
 * are decided apart from it (`sheetVisibility`).
 */
import type { FormSchema, Section } from "../api/types"
import { cellKey, type RowsByTable } from "./sheetValues"
import { changedColumns, columnKey, fieldKey, takesTyping, type SheetVisibility } from "./sheetVisibility"
import type { Widget } from "./workbenchForm"

/** How a section the underwriter can close starts, in the words its building bar and its panel use. */
export const COLLAPSE_STARTS: Readonly<Record<"open" | "closed", string>> = { open: "Starts open", closed: "Starts closed" }

/** A section's, a Table's or a Collection's Collapse choices, in its panel's words. */
export const COLLAPSE_CHOICES: ReadonlyArray<{ value: Section["collapse"]; label: string }> = [
  { value: "never", label: "Never" },
  { value: "open", label: COLLAPSE_STARTS.open },
  { value: "closed", label: COLLAPSE_STARTS.closed },
]

/** Whether the underwriter can close a section: its `collapse` is other than `never`. */
export const collapses = (section: Section): boolean => section.collapse !== "never"

/** What a closed section's bar says of it. */
export interface SectionFill {
  /** How many of its fields that show differ from what a new quote starts them with, each once however many rows do. */
  changed: number
  /** How many cells of those fields break their column's rules. */
  broken: number
}

/** What `sectionFill` reads of the sheet's values (`SheetValues`). */
export interface FillValues {
  rows: RowsByTable
  problems: Readonly<Record<string, string>>
  visibility: SheetVisibility
  locked: ReadonlySet<string>
}

/**
 * A section's fill, as Preview draws it (its components those that show): its fields that
 * show, those differing from what a new quote starts them with (`changedColumns`), and the
 * cells `problems` marks in them, a one-row table's first row and each row a many-row table holds.
 */
export function sectionFill(schema: FormSchema, section: Section, values: FillValues): SectionFill {
  return widgetsFill(schema, section.widgets, values)
}

/** The fill of `widgets` as `sectionFill` counts a section's: a Table's or a Collection's own, given alone. */
export function widgetsFill(schema: FormSchema, widgets: readonly Widget[], values: FillValues): SectionFill {
  const fields = new Map<string, { table: string; column: string }>()
  for (const widget of widgets) {
    if (!takesTyping(widget)) continue
    for (const field of widget.fields) {
      if (values.visibility.fields.has(fieldKey(widget.id, field.table, field.column))) fields.set(columnKey(field.table, field.column), field)
    }
  }
  const changed = changedColumns(schema, values.rows, fields.keys(), values.locked).size
  let broken = 0
  for (const { table, column } of fields.values()) {
    const rows = schema.tables.find((candidate) => candidate.name === table)?.rows === "one" ? 1 : (values.rows[table]?.length ?? 0)
    for (let row = 0; row < rows; row++) if (values.problems[cellKey(table, row, column)] !== undefined) broken++
  }
  return { changed, broken }
}

/**
 * Whether Preview draws a section open: always while it does not collapse; else as the
 * underwriter left it (`opened`, by section id), else while it starts open or a field of it
 * has changed from a new quote's.
 */
export function sectionOpen(section: Folding, opened: Readonly<Record<string, boolean>>, fill: SectionFill | undefined): boolean {
  if (section.collapse === "never") return true
  return opened[section.id] ?? (section.collapse === "open" || (fill?.changed ?? 0) > 0)
}

/** What can be closed: a section, a Table or a Collection, by its id and its `collapse`. */
export interface Folding {
  id: string
  collapse: Section["collapse"]
}

/** Whether the underwriter can close a component: a Table or a Collection whose `collapse` is other than `never`. */
export const widgetCollapses = (widget: Widget): widget is Extract<Widget, { type: "tableInput" | "collection" }> =>
  (widget.type === "tableInput" || widget.type === "collection") && widget.collapse !== "never"

/** A section as Preview draws it closed: its bar alone, no height and no components. */
export const closedSection = (section: Section): Section => ({ ...section, height: 0, widgets: [] })
