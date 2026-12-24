/**
 * Pure operations on the workbench's form (specs/workbench): the schema's tables and
 * columns, the sheets, their sections and the components in them, what the components show
 * or plot of the schema and when they show, and what would stop the schema being the
 * pipeline's tables or a sheet, a section or a component showing what it should. Each
 * operation returns a new form and leaves its input untouched.
 */
import type {
  ChartWidget,
  ColumnLook,
  CsvExport,
  CsvImport,
  ExcelCellsExport,
  ExcelExport,
  ExcelImport,
  ExportBlock,
  ExportCell,
  ExportColumnText,
  ExportWidget,
  FieldRef,
  FormSchema,
  FormSpec,
  HeadingWidget,
  TextBoxWidget,
  ImportWidget,
  Page,
  SchemaColumn,
  SchemaTable,
  Section,
  ShowWhen,
  HttpImport,
  SqlImport,
  Theme,
  TrueFalseText,
} from "../api/types"
import { ASCII_IDENTIFIER_RE, apiInputLabelIssue, apiInputLabelIssueMessage } from "./apiInputPorts"
import { PYTHON_KEYWORDS } from "./globalConstants"
import {
  BLANK_SECTION_HEIGHT,
  BLANK_SHEET_WIDTH,
  NEW_SECTION_HEIGHT,
  fittedSectionHeight,
  freePlace,
  leastSectionHeight,
  leastSheetWidth,
  sectionsHeight,
  type Rect,
  type Size,
} from "./sheetGeometry"
import {
  TRANSACTION_NAME,
  blankColumn,
  type Block,
  ENTRY_DETAILS,
  hasInputs,
  hasOutputs,
  identityColumns,
  identityCount,
  identityNames,
  type IndexKind,
  isEntryDetail,
  isIdentityColumn,
  isManagedDetail,
  isOutputColumn,
  isQuoteKey,
  ledBy,
  outputsAlone,
  ownInputs,
  ownOutputs,
  QUOTE_DETAILS,
  QUOTE_DETAILS_AFTER_REFERENCE,
  QUOTE_DETAILS_NAME,
  QUOTE_OPTION,
  referenceName,
  sheetColumns,
  STORE_NAME_LENGTH,
  tableColumns,
  tableIndex,
  tableReference,
  typedInputs,
  withIdentityPlaced,
} from "./quoteIdentity"
import { canonicalJson } from "./canonicalJson"
import { keptWhole, takesRule, typedOn } from "./entryTyping"
import { indexTextLimit } from "./indexText"
import { isDay } from "./isoDate"
import {
  cellProblem,
  filled,
  isTyping,
  newQuoteValues,
  pricedRows,
  startingValue,
  valuesIndex,
  type PricedRows,
  type RowsByTable,
} from "./sheetValues"
import { fieldNameProblem, hasDefaultOnEach, isAmounts, isHauteColumn, isMadeColumn, isStandardField, madeFor, newCharge, PREMIUM, REFUND_FEES, takesCharge, withMadeColumns } from "./transactionAmounts"
import { readTypedNumber, readTypedWhole, trimTyped } from "./typedNumbers"
import { keyCollisions } from "./workbenchTables"
import {
  ALWAYS,
  basisOf,
  columnKey,
  conditionFault,
  fieldKey,
  fieldKeys,
  fieldShowWhen,
  isGroup,
  isListCondition,
  isRowCount,
  isRowsCondition,
  isRowTotal,
  leafConditions,
  listColumns,
  neverShown,
  onPrice,
  priceProblem,
  takesNothingTyped,
  testLabel,
  TOTALS,
  type ColumnTest,
  type ConditionTest,
  type ListCondition,
  type ShowWhenEntry,
  type SingleCondition,
} from "./sheetVisibility"

/** A section's widget: a Table, a Collection, a Chart, a Heading, an Import or an Export. */
export type Widget = Section["widgets"][number]
export type WidgetType = Widget["type"]
/** What the palette adds: a component of a kind, or a section. */
export type PaletteType = WidgetType | "section"
/** A button on a sheet: an Import or an Export. Neither shows schema columns nor takes anything typed. */
export type ButtonWidget = ImportWidget | ExportWidget
/** A component that shows schema columns: a Table, a Collection or a Chart. A Heading and a button show none; a Text Box shows one, as its own. */
export type FieldsWidget = Exclude<Widget, HeadingWidget | ButtonWidget | TextBoxWidget>
/** A column's type: the Quote Input's column types. */
export type ColumnType = SchemaColumn["type"]
/**
 * How a Table's grid looks, whether its rows are fixed: none inserted or deleted, whether it
 * is transposed: its fields down its side, its rows across, whether its fields' schema
 * groups head their labels, its text, its header, its lines and its frame, and its columns'
 * own looks.
 */
export type TableOptions = Pick<
  Extract<Widget, { type: "tableInput" }>,
  | "collapse"
  | "row_numbers"
  | "density"
  | "gridlines"
  | "striped"
  | "fixed_rows"
  | "header"
  | "frame"
  | "transposed"
  | "groups"
  | "font_size"
  | "header_font_size"
  | "header_bold"
  | "header_wrap"
  | "header_orientation"
  | "header_color"
  | "header_font_color"
  | "header_align"
  | "grid_color"
  | "grid_weight"
  | "grid_style"
  | "frame_color"
  | "frame_weight"
  | "column_looks"
>
/** How one of a Table's columns, or one of a Collection's fields, looks: a `ColumnLook` without the field it is for. */
export type ColumnLookOptions = Omit<ColumnLook, "table" | "column">
/**
 * How a Collection's boxes look, and the gaps among them: where its labels sit, how dense
 * and whether framed, and, as a Table's are set, its text, its labels, its boxes' borders
 * and widths, its frame and its fields' own looks.
 */
export type CollectionOptions = Pick<
  Extract<Widget, { type: "collection" }>,
  | "collapse"
  | "labels"
  | "density"
  | "frame"
  | "font_size"
  | "header"
  | "header_font_size"
  | "header_bold"
  | "header_wrap"
  | "header_color"
  | "header_font_color"
  | "header_align"
  | "label_width"
  | "box_style"
  | "box_weight"
  | "box_color"
  | "box_align"
  | "box_width"
  | "frame_color"
  | "frame_weight"
  | "column_looks"
  | "spacers"
>
/** The look a Table and a Collection share: its density, its frame, its text, its labels' and its columns' own looks. */
export type SharedLook = Pick<TableOptions, keyof TableOptions & keyof CollectionOptions>
/** A place in a component's order: one of its fields, or one of a Collection's spacers. */
export type OrderItem = { kind: "field"; field: FieldRef } | { kind: "spacer" }
/** What names a Chart's rows, and how it draws. */
export type ChartOptions = Pick<ChartWidget, "category" | "chart_type" | "orientation" | "stacked" | "legend" | "data_labels">
/** How a Heading's text shows. */
export type HeadingOptions = Pick<HeadingWidget, "size" | "align">

/**
 * A new id: 64 random bits, so two the view makes never meet in practice; the server
 * refuses a form holding any id twice, a block copied by hand or by a merge among them.
 */
/**
 * The most rows a Table starts with, and columns a Collection lays its boxes in, as the
 * server's form takes them (`TABLE_ROWS_MAX` and `COLLECTION_COLUMNS_MAX` in
 * `src/haute/_workbench_form.py`).
 */
export const TABLE_ROWS_MAX = 50
export const COLLECTION_COLUMNS_MAX = 12

/** What a sheet's part's id is made of after its kind. */
const PART_ID_CHARACTERS = "abcdefghijklmnopqrstuvwxyz0123456789"

/** What a sheet's part is, as its id starts: a component's kind, `table` for a Table. */
export type PartKind = "sheet" | "section" | "table" | "text_box" | Exclude<WidgetType, "tableInput" | "textBox">

/** The kind a component of `type`'s id starts with. */
export const partKind = (type: WidgetType): PartKind => (type === "tableInput" ? "table" : type === "textBox" ? "text_box" : type)

/**
 * A sheet's, a section's or a component's id, the editor's own, which no file holds
 * (READ-24): its kind, then `_` and four random lowercase letters or digits, drawn again
 * while `taken`, the form's own ids, holds it.
 */
export function newPartId(kind: PartKind, taken: Iterable<string> = []): string {
  const used = new Set(taken)
  let id: string
  do {
    const bytes = crypto.getRandomValues(new Uint8Array(4))
    id = `${kind}_${Array.from(bytes, (byte) => PART_ID_CHARACTERS[byte % PART_ID_CHARACTERS.length]).join("")}`
  } while (used.has(id))
  return id
}

/** Every sheet's, section's and component's id in `spec`, which a new one must not take. */
export const formPartIds = (spec: FormSpec): string[] => [
  ...spec.pages.map((page) => page.id),
  ...allSections(spec).map((section) => section.id),
  ...allWidgets(spec).map((widget) => widget.id),
]

/** `base`, or `base_2`, `base_3`… until it is none of `taken`, whatever their case. */
export function uniqueName(base: string, taken: Iterable<string>): string {
  const used = new Set(Array.from(taken, folded))
  if (!used.has(folded(base))) return base
  let n = 2
  while (used.has(folded(`${base}_${n}`))) n += 1
  return `${base}_${n}`
}

/** A name as names are told apart: a table's or a column's is its own whatever its case (READ-23). */
const folded = (name: string): string => name.toLowerCase()

/**
 * Whether `name` is another of `names`' whatever its case, `own` aside: a table and a column
 * are known by their names, so a rename onto another's would make the two one (READ-23).
 */
export const nameTaken = (names: readonly string[], name: string, own: string): boolean =>
  names.some((other) => other !== own && folded(other) === folded(name))

/**
 * Whether a sample row of the table `tableName` holds a value under `name`, one kept from a
 * column the schema no longer has: a column renamed to it would take that row's value over
 * its own, so the rename is refused rather than one value lost (READ-23). The rows of the
 * version the sample changes count as its own do.
 */
export const sampleHolds = (spec: FormSpec, tableName: string, name: string): boolean =>
  [...(spec.sample[tableName] ?? []), ...previousRows(spec, tableName), ...(tableName === TRANSACTION_NAME ? previousAmounts(spec) : [])].some((row) => name in row)

/** The rows of the table `name` in the version the sample changes: a one-row table's object, or a list of them; none while the sample is a new quote. */
function previousRows({ previous }: FormSpec, name: string): Record<string, unknown>[] {
  const part = previous?.inputs[name]
  return (Array.isArray(part) ? part : [part]).filter((row): row is Record<string, unknown> => typeof row === "object" && row !== null)
}

/** What the version the sample changes was priced at, and each entry of its term charged, by the fields of `transaction_details`. */
const previousAmounts = ({ previous }: FormSpec): Record<string, unknown>[] =>
  previous === null ? [] : [previous.priced, ...(previous.charges ?? []).map((entry) => entry.amounts)].filter((amounts) => amounts !== null)

/** `sum_insured` as "Sum insured": what a column is called until it has a label. */
export const readableName = (name: string): string =>
  name.replace(/_+/g, " ").trim().replace(/^./, (c) => c.toUpperCase())

export const allSections = (spec: FormSpec): Section[] => spec.pages.flatMap((page) => page.sections)

/** A sheet's components, section by section. */
export const pageWidgets = (page: Page): Widget[] => page.sections.flatMap((section) => section.widgets)

export const allWidgets = (spec: FormSpec): Widget[] => spec.pages.flatMap(pageWidgets)

/** Whether a component shows schema columns: a Table, a Collection or a Chart, not a Heading or a button. */
export const showsFields = (widget: Widget): widget is FieldsWidget =>
  widget.type === "tableInput" || widget.type === "collection" || widget.type === "chart"

/** Whether a component holds schema columns: one that shows them (`showsFields`), or a Text Box, whose one column it types into. */
export const holdsFields = (widget: Widget): widget is FieldsWidget | TextBoxWidget => showsFields(widget) || widget.type === "textBox"

/** Whether a component is a button: an Import or an Export. */
export const isButton = (widget: Widget): widget is ButtonWidget => widget.type === "import" || widget.type === "export"

const edit = (spec: FormSpec, change: (draft: FormSpec) => void): FormSpec => {
  const draft = structuredClone(spec)
  change(draft)
  return draft
}

/**
 * A layout change, as each step of a drag makes: `spec` with its sheet `pageId` as `change`
 * leaves a copy of it whose sections `sectionIds` are copied too, their lists of components
 * with them; `change` copies a component it changes. Every other sheet, section and
 * component, the schema and the sample stay the objects they were, so what draws them is
 * not drawn again.
 */
function editLayout(spec: FormSpec, pageId: string, sectionIds: readonly string[], change: (page: Page) => void): FormSpec {
  const page = { ...pageOf(spec, pageId) }
  page.sections = page.sections.map((section) => (sectionIds.includes(section.id) ? { ...section, widgets: [...section.widgets] } : section))
  change(page)
  return { ...spec, pages: spec.pages.map((candidate) => (candidate.id === pageId ? page : candidate)) }
}

/** The section `id` of a sheet. */
function sectionIn(page: Page, id: string): Section {
  const section = page.sections.find((candidate) => candidate.id === id)
  if (section === undefined) throw new Error(`Sheet ${page.title} has no section ${id}`)
  return section
}

function schemaTableOf(spec: FormSpec, id: string): SchemaTable {
  const table = spec.schema.tables.find((candidate) => candidate.name === id)
  if (table === undefined) throw new Error(`The schema has no table ${id}`)
  return table
}

function schemaColumnOf(table: SchemaTable, id: string): SchemaColumn {
  const column = tableColumns(table).find((candidate) => candidate.name === id)
  if (column === undefined) throw new Error(`Table ${table.name} has no column ${id}`)
  return column
}

/**
 * A new table, its inputs leading with the quote's reference, under the form's name for it,
 * and option, as every table but quote_details does, and no column of its own, named apart
 * from every other whatever their case (READ-23).
 */
export const createSchemaTable = (spec: FormSpec): SchemaTable => ({
  name: uniqueName("table", spec.schema.tables.map((table) => table.name)),
  rows: "one",
  inputs: identityColumns(referenceName(spec)).map(([name, type]) => blankColumn(name, type)),
  outputs: [],
})

/**
 * A new column for a block of a table, to go at `at` in the block (its end by default): of
 * the type of the column above it there, or Text first in the block or under the quote's
 * identity or the index; named apart from every column of the table, in either block. One of
 * `transaction_details` is a field: an amount, charged as a new one of its block is.
 */
export const createSchemaColumn = (spec: FormSpec, tableId: string, block: Block, at?: number): SchemaColumn => {
  const table = schemaTableOf(spec, tableId)
  if (isAmounts(table)) {
    const reference = referenceName(spec)
    let name = "amount"
    for (let n = 2; fieldNameProblem(table, name, reference) !== null; n += 1) name = `amount_${n}`
    return { ...blankColumn(name, "float"), charge: newCharge(block) }
  }
  const columns = table[block]
  const above = columns[(at ?? columns.length) - 1]
  const type = above === undefined || above.index || isIdentityColumn(table, above) ? "str" : above.type
  return blankColumn(uniqueName("column", tableColumns(table).map((column) => column.name)), type)
}

/** A many-row table's index as the editor gives it: an Integer Haute numbers 1, 2, 3, `table_index` until renamed. */
export const createIndexColumn = (spec: FormSpec, tableId: string): SchemaColumn => ({
  ...blankColumn(uniqueName("table_index", tableColumns(schemaTableOf(spec, tableId)).map((column) => column.name)), "int"),
  index: "numbered",
})

export const addSchemaTable = (spec: FormSpec, table: SchemaTable): FormSpec =>
  edit(spec, (draft) => {
    draft.schema.tables.push(table)
  })

/** A table renamed, each use of its name with it; neither its rows nor its blocks, which their own operations change, nor one of Haute's own. */
export const updateSchemaTable = (spec: FormSpec, id: string, patch: Pick<SchemaTable, "name">): FormSpec =>
  patch.name === id || keptWhole(id) || nameTaken(spec.schema.tables.map((table) => table.name), patch.name, id)
    ? spec
    : edit(spec, (draft) => {
        schemaTableOf(draft, id).name = patch.name
        renameTableUses(draft, id, patch.name)
      })

/**
 * Take what shows or uses the column `columnId` of the table `tableId` out of the form: the
 * widgets that show it, or label a Chart's rows by it, what the conditions test of it
 * (`withoutColumn`), what Imports read of it or give a parameter, and its sample values.
 */
function dropColumnUses(draft: FormSpec, tableId: string, columnId: string): void {
  const gone = (field: FieldRef) => field.table === tableId && field.column === columnId
  dropFields(draft, gone)
  dropConditions(draft, (condition) => withoutColumn(condition, tableId, columnId))
  for (const widget of allWidgets(draft)) dropButtonUses(widget, () => false, gone)
  dropColumnValues(draft, tableId, columnId)
}

/** Take the values typed in a column out of the sample and of the version it changes. */
function dropColumnValues(draft: FormSpec, tableId: string, columnId: string): void {
  for (const row of [...(draft.sample[tableId] ?? []), ...previousRows(draft, tableId)]) delete row[columnId]
}

/**
 * The table `tableId` given the index it needs, as the server's `_check_keys` holds it:
 * every many-row table holds one index, the one it has under its name, type and kind, its
 * allowed values and their source with it while it gives a row for each, or a new one
 * (`createIndexColumn`), first after the quote's identity in the block it belongs to: its
 * outputs while it is a table of outputs alone (`outputsAlone`), and its inputs otherwise,
 * an empty table's included, so it moves between the blocks as the table gains or loses its
 * typed inputs or its last priced output, a typed index then the pricing's to fill or the
 * underwriter's again. A one-row table loses it with what shows it (`dropColumnUses`).
 * quote_details is left as it is.
 */
function placeIndex(draft: FormSpec, tableId: string): void {
  const table = schemaTableOf(draft, tableId)
  if (isQuoteDetails(table)) return
  const index = tableIndex(table)
  if (table.rows === "many") {
    const held = index ?? createIndexColumn(draft, tableId)
    const block: Block = outputsAlone(table) ? "outputs" : "inputs"
    table.inputs = table.inputs.filter((column) => column !== held)
    table.outputs = table.outputs.filter((column) => column !== held)
    // First after the identity heading the block, as the block stands without it.
    const own = block === "inputs" ? ownInputs(table) : ownOutputs(table)
    table[block].splice(table[block].length - own.length, 0, held)
  } else if (index !== null) {
    table.inputs = table.inputs.filter((column) => column !== index)
    table.outputs = table.outputs.filter((column) => column !== index)
    dropColumnUses(draft, tableId, index.name)
  }
}

/** The table `tableId` with the quote's identity, the reference under the form's name for it, at the head of its first block (`withIdentityPlaced`). */
function placeIdentity(draft: FormSpec, tableId: string): void {
  const reference = referenceName(draft)
  draft.schema.tables = draft.schema.tables.map((table) => (table.name === tableId ? withIdentityPlaced(table, reference) : table))
}

/**
 * The table `tableId` holding its index as the server holds it (`placeIndex`): what every
 * operation changing a table's rows or blocks ends with, before the identity is placed
 * (`withIdentityPlaced`).
 */
export const withIndexAsNeeded = (spec: FormSpec, tableId: string): FormSpec => edit(spec, (draft) => placeIndex(draft, tableId))

/**
 * Within an edit: the index placed, then the identity, as Control flow 18 orders
 * them; and a table left with no inputs, its last moved to the outputs or removed, gives up
 * its rows in the sample, which holds input tables' alone, as the form folder's save does, and
 * in the version the sample changes.
 * `transaction_details` holds the columns Haute makes for its fields as they now are.
 */
const settleBlocks = (draft: FormSpec, tableId: string): void => {
  placeIndex(draft, tableId)
  placeIdentity(draft, tableId)
  const table = schemaTableOf(draft, tableId)
  if (!hasInputs(table)) {
    delete draft.sample[tableId]
    delete draft.previous?.inputs[tableId]
  }
  if (isAmounts(table)) draft.schema.tables = draft.schema.tables.map((held) => (held === table ? withMadeColumns(table) : held))
}

/**
 * Each use of the table `from` made a use of `to`, its new name (READ-23): its columns shown,
 * labelling a Chart's rows and given a look, the conditions on it, what Imports and Exports
 * use of it, an Export's cells among them, and its sample rows.
 */
function renameTableUses(draft: FormSpec, from: string, to: string): void {
  const renamed = (name: string): string => (name === from ? to : name)
  const field = (ref: FieldRef): FieldRef => ({ ...ref, table: renamed(ref.table) })
  for (const widget of allWidgets(draft)) {
    if (holdsFields(widget)) widget.fields = widget.fields.map(field)
    if (widget.type === "chart" && widget.category !== null) widget.category = field(widget.category)
    if (widget.type === "tableInput" || widget.type === "collection") {
      widget.column_looks = widget.column_looks.map((look) => ({ ...look, table: renamed(look.table) }))
    }
    if (widget.type === "import") {
      if (widget.table !== null) widget.table = renamed(widget.table)
      if (widget.source.format === "sql" || widget.source.format === "http") widget.source.parameters = widget.source.parameters.map((given) => ({ ...given, table: renamed(given.table) }))
      if (widget.lookup !== null) widget.lookup = { ...widget.lookup, table: renamed(widget.lookup.table) }
    } else if (widget.type === "export") {
      widget.tables = widget.tables.map(renamed)
      if (widget.target.format === "excel_cells") {
        widget.target.cells = widget.target.cells.map((cell) => ({ ...cell, table: renamed(cell.table) }))
        widget.target.blocks = widget.target.blocks.map((block) => ({ ...block, table: renamed(block.table) }))
      }
    }
  }
  dropConditions(draft, (condition): SingleCondition =>
    isListCondition(condition)
      ? { ...condition, table: renamed(condition.table) }
      : { ...condition, table: renamed(condition.table), field: condition.field === null ? null : field(condition.field) },
  )
  for (const held of [draft.sample, draft.previous?.inputs ?? {}] as Record<string, unknown>[]) {
    if (from in held) {
      held[to] = held[from]
      delete held[from]
    }
  }
}

/**
 * Each use of the column `from` of the table `tableName` made a use of `to`, its new name
 * (READ-23): where it is shown, labels a Chart's rows or has a look, what the conditions
 * test of it, what Imports read of it, give a parameter or look up beside, the Exports' cells it is
 * written into, and its sample values; for a column of quote_details, which alone an
 * Export's file is named by, its `{name}` in every Export's file name; and, for a field of
 * `transaction_details`, what the version the sample changes was charged for it.
 */
/**
 * A block's columns' texts once its column `from` is renamed `to`: the column's own go with
 * it. Texts the block still holds under `to`, for a column the schema no longer has, give
 * way to them, since both columns are now the one and the server refuses two entries for a
 * column (`_check_column_texts`); with none of its own, the renamed column has those.
 */
function renamedColumnTexts(texts: readonly ExportColumnText[], from: string, to: string): ExportColumnText[] {
  const carried = texts.some((held) => held.column === from)
  return texts.filter((held) => !(carried && held.column === to)).map((held) => (held.column === from ? { ...held, column: to } : held))
}

function renameColumnUses(draft: FormSpec, tableName: string, from: string, to: string): void {
  const own = (name: string): string => (name === from ? to : name)
  const field = <T extends FieldRef>(ref: T): T => (ref.table === tableName && ref.column === from ? { ...ref, column: to } : ref)
  for (const widget of allWidgets(draft)) {
    if (holdsFields(widget)) widget.fields = widget.fields.map(field)
    if (widget.type === "chart" && widget.category !== null) widget.category = field(widget.category)
    if (widget.type === "tableInput" || widget.type === "collection") widget.column_looks = widget.column_looks.map(field)
    if (widget.type === "import") {
      if (widget.table === tableName) widget.column_names = widget.column_names.map((named) => ({ ...named, column: own(named.column) }))
      if (widget.source.format === "sql" || widget.source.format === "http") widget.source.parameters = widget.source.parameters.map(field)
      if (widget.lookup !== null) widget.lookup = field(widget.lookup)
    }
    if (widget.type === "export" && widget.target.format === "excel_cells") {
      widget.target.cells = widget.target.cells.map(field)
      widget.target.blocks = widget.target.blocks.map((block) =>
        block.table === tableName ? { ...block, columns: block.columns.map(own), column_texts: renamedColumnTexts(block.column_texts, from, to) } : block,
      )
    }
    if (widget.type === "export" && tableName === QUOTE_DETAILS_NAME) {
      // A token is a name in braces, so `{from}` is it and nothing else.
      widget.target.file_name = widget.target.file_name.replace(/\{([^{}]*)\}/g, (token, held: string) => (held === from ? `{${to}}` : token))
    }
  }
  dropConditions(draft, (condition): SingleCondition => {
    if (!isListCondition(condition)) return { ...field(condition), field: condition.field === null ? null : field(condition.field) }
    if (condition.table !== tableName) return condition
    const where = condition.where.map((test) => ({ ...test, column: own(test.column), field: test.field === null ? null : own(test.field) }))
    return isRowTotal(condition) ? { ...condition, where, column: own(condition.column) } : { ...condition, where }
  })
  const amounts = tableName === TRANSACTION_NAME ? previousAmounts(draft) : []
  for (const row of [...(draft.sample[tableName] ?? []), ...previousRows(draft, tableName), ...amounts]) {
    if (from in row) {
      row[to] = row[from]
      delete row[from]
    }
  }
  if (tableName !== TRANSACTION_NAME) return
  // The names each entry's total was made of, in order as Haute keeps them.
  for (const entry of draft.previous?.charges ?? []) if (entry.counted !== null) entry.counted = entry.counted.map(own).sort()
}

/** The settings only an input column takes, each as a column without it holds it. */
const INPUT_ONLY_RULES: Pick<SchemaColumn, "min" | "max" | "options" | "options_source" | "default_value"> = {
  min: null,
  max: null,
  options: [],
  options_source: null,
  default_value: "",
}

/** What only a True/false output takes, each as a column without it holds it. */
const NO_VALIDATION: Pick<SchemaColumn, "validation" | "validation_message"> = { validation: false, validation_message: "" }

/**
 * Move the table at `from` in the schema to `to`; Haute's own tables, first, stay first: they
 * are not moved, and nothing is moved above them. A move to where it is changes nothing.
 */
export function moveSchemaTable(spec: FormSpec, from: number, to: number): FormSpec {
  const { tables } = spec.schema
  if (tables[from] === undefined || tables[to] === undefined) {
    throw new Error(`Cannot move the table at ${from} to ${to}: the schema has ${tables.length} tables`)
  }
  if (from === to || keptWhole(tables[from].name) || keptWhole(tables[to].name)) return spec
  return edit(spec, (draft) => {
    const [table] = draft.schema.tables.splice(from, 1)
    draft.schema.tables.splice(to, 0, table)
  })
}

/**
 * Take the schema columns `drop` matches out of a widget that shows them, a Collection's
 * spacers keeping their places among the fields left, numbering again the rows of a Chart
 * that one of them labelled.
 */
const dropShown = (widget: Widget, drop: (field: FieldRef) => boolean): void => {
  if (widget.type === "textBox") {
    widget.fields = widget.fields.filter((field) => !drop(field))
    return
  }
  if (!showsFields(widget)) return
  setOrder(widget, orderItems(widget).filter((item) => item.kind === "spacer" || !drop(item.field)))
  if (widget.type === "chart" && widget.category !== null && drop(widget.category)) widget.category = null
}

/** Take the schema columns `drop` matches out of every widget that shows them (`dropShown`). */
const dropFields = (draft: FormSpec, drop: (field: FieldRef) => boolean): void => {
  for (const widget of allWidgets(draft)) dropShown(widget, drop)
}

/**
 * Take what an Import or an Export uses of the tables `table` matches and the columns
 * `column` matches out of it: an Import filling such a table fills none, its column names
 * going with it; a column's name and the parameters given such a column go; and an Export
 * stops exporting such a table, with the name it was written to, and writing such a column
 * or a column of such a table into a cell.
 */
const dropButtonUses = (widget: Widget, table: (id: string) => boolean, column: (field: FieldRef) => boolean): void => {
  if (widget.type === "import") {
    const filled = widget.table
    if (filled !== null && table(filled)) {
      widget.table = null
      widget.column_names = []
    } else if (filled !== null) {
      widget.column_names = widget.column_names.filter((named) => !column({ table: filled, column: named.column }))
    }
    if (widget.source.format === "sql" || widget.source.format === "http") widget.source.parameters = widget.source.parameters.filter((given) => !table(given.table) && !column(given))
    if (widget.lookup !== null && (table(widget.lookup.table) || column(widget.lookup))) widget.lookup = null
  } else if (widget.type === "export") {
    widget.tables = widget.tables.filter((id) => !table(id))
    // An Export of cells keeps them, each named as a problem (`cellsProblems`).
  }
}

/**
 * A `show_when` with each condition as `keep` leaves it, those it gives null taken out, a
 * group left with none going too, as it would hold nothing to test.
 */
const withoutConditions = (showWhen: ShowWhen, keep: (condition: SingleCondition) => SingleCondition | null): ShowWhen => {
  const kept = (conditions: readonly SingleCondition[]): SingleCondition[] =>
    conditions.flatMap((condition) => {
      const left = keep(condition)
      return left === null ? [] : [left]
    })
  return {
    match: showWhen.match,
    conditions: showWhen.conditions.flatMap((entry): ShowWhenEntry[] => {
      if (!isGroup(entry)) return kept([entry])
      const left = kept(entry.conditions)
      return left.length === 0 ? [] : [{ ...entry, conditions: left }]
    }),
  }
}

/** Leave every sheet's, section's, widget's and field's conditions as `keep` leaves them (`withoutConditions`). */
const dropConditions = (draft: FormSpec, keep: (condition: SingleCondition) => SingleCondition | null): void => {
  for (const holder of [...draft.pages, ...allSections(draft), ...allWidgets(draft)]) {
    holder.show_when = withoutConditions(holder.show_when, keep)
  }
  for (const widget of allWidgets(draft)) {
    if (widget.type === "tableInput" || widget.type === "collection") widget.column_looks = looksKeeping(widget.column_looks, keep)
  }
}

/** The columns a condition tests, by table and column name: a one-row table's condition's own and the field it is tested against, or those of its table a list's tests of a row and its total test. */
const conditionColumns = (condition: SingleCondition): FieldRef[] =>
  isListCondition(condition)
    ? listColumns(condition).map((column) => ({ table: condition.table, column }))
    : [{ table: condition.table, column: condition.column }, ...(condition.field === null ? [] : [condition.field])]

/** The ids of the tables a condition tests: its own, and the table of the field it is tested against. */
const conditionTables = (condition: SingleCondition): string[] => [condition.table, ...conditionColumns(condition).map((field) => field.table)]

/**
 * A condition without what it tests of a column: none for a one-row table's condition on
 * it or a total of it; a list's tests of a row on it taken out, a condition in any or
 * every row left with none going too, as it needs one.
 */
function withoutColumn(condition: SingleCondition, tableId: string, columnId: string): SingleCondition | null {
  if (!isListCondition(condition)) {
    const { field } = condition
    const tests = condition.table === tableId && condition.column === columnId
    const against = field !== null && field.table === tableId && field.column === columnId
    return tests || against ? null : condition
  }
  if (condition.table !== tableId) return condition
  if (isRowTotal(condition) && condition.column === columnId) return null
  const where = condition.where.filter((test) => test.column !== columnId && test.field !== columnId)
  if (where.length === condition.where.length) return condition
  return isRowsCondition(condition) && where.length === 0 ? null : { ...condition, where }
}

/**
 * Removing a table removes its columns from the widgets that show them, or label a Chart's
 * rows, the conditions on it, what Imports and Exports use of it, and its sample rows. One of
 * Haute's own stays.
 */
export const removeSchemaTable = (spec: FormSpec, id: string): FormSpec =>
  keptWhole(id)
    ? spec
    : edit(spec, (draft) => {
        draft.schema.tables = draft.schema.tables.filter((table) => table.name !== id)
        dropFields(draft, (field) => field.table === id)
        dropConditions(draft, (condition) => (conditionTables(condition).includes(id) ? null : condition))
        for (const widget of allWidgets(draft)) dropButtonUses(widget, (table) => table === id, (field) => field.table === id)
        for (const held of [draft.sample, draft.previous?.inputs ?? {}]) delete held[id]
      })

/**
 * A table with one row per quote has no index, which keys many rows: switching to one row
 * drops it with what shows it, as removing a column does. A many-row table's columns take
 * no default: switching to many rows clears them, and the table gains its index, numbered,
 * an empty table's too (`withIndexAsNeeded`). Haute's own tables keep their one.
 */
export const setSchemaTableRows = (spec: FormSpec, id: string, rows: SchemaTable["rows"]): FormSpec =>
  keptWhole(id)
    ? spec
    : edit(spec, (draft) => {
        const table = schemaTableOf(draft, id)
        table.rows = rows
        if (rows === "many") for (const column of tableColumns(table)) column.default_value = ""
        settleBlocks(draft, id)
      })

/**
 * How the index of the table `tableId` gets its values (`IndexKind`): numbered by Haute,
 * typed, or a row for each of its allowed values, which are read from a params file as any
 * column's are (`AllowedField`). Leaving typed clears its placeholder, which only a typed
 * index shows, and leaving values its allowed values and their source, which only an index
 * of values holds. The form as given for a table without an index, or one of that kind.
 */
export const setIndexKind = (spec: FormSpec, tableId: string, kind: IndexKind): FormSpec => {
  const index = tableIndex(schemaTableOf(spec, tableId))
  if (index === null || index.index === kind) return spec
  return edit(spec, (draft) => {
    const held = tableIndex(schemaTableOf(draft, tableId)) as SchemaColumn
    if (held.index === "typed") held.placeholder = ""
    if (held.index === "values") {
      held.options = []
      held.options_source = null
    }
    held.index = kind
  })
}

/**
 * Add a column to a block of a table, at `at` in the block or at its end; a many-row table's
 * index goes to the head of the block it now belongs to (`withIndexAsNeeded`), and the
 * quote's identity heads the table's first block (`withIdentityPlaced`).
 */
export const addSchemaColumn = (spec: FormSpec, tableId: string, block: Block, column: SchemaColumn, at?: number): FormSpec =>
  edit(spec, (draft) => {
    const columns = schemaTableOf(draft, tableId)[block]
    columns.splice(at ?? columns.length, 0, column)
    settleBlocks(draft, tableId)
  })

/**
 * How many columns head a block and stay there: the quote's identity at its head, and after
 * it the index, in whichever block holds it; in quote_details its reference and option, the
 * reference being its first column whatever it is named; in `transaction_details` the columns
 * saying what an entry is and the fields Haute gives every form too.
 */
const fixedHead = (table: SchemaTable, block: Block): number => {
  if (isAmounts(table)) {
    const own = table[block].findIndex((column) => !isIdentityColumn(table, column) && !isHauteColumn(table, column.name))
    return own === -1 ? table[block].length : own
  }
  if (isQuoteDetails(table)) {
    const own = table.inputs.findIndex((column) => !isQuoteKey(table, column))
    return block === "outputs" ? 0 : own === -1 ? table.inputs.length : own
  }
  const identity = table[block].length - (block === "inputs" ? ownInputs(table) : ownOutputs(table)).length
  return identity + (table[block][identity]?.index ? 1 : 0)
}

/**
 * Move a column to `at` in a block of its table, its own or the other. The quote's identity
 * and the index after it stay where they are, nothing goes above them, and the index is
 * never moved by this, only with the blocks (`withIndexAsNeeded`). A column reaching the
 * outputs loses what only an input takes (`INPUT_ONLY_RULES`: its rules but Required and
 * its default) and its values in the sample and in the version it changes, which hold only what
 * is typed; one reaching the inputs loses its validation and its message (`NO_VALIDATION`). Then
 * the table holds its index as the server holds it (`withIndexAsNeeded`), and the identity heads its first block
 * (`withIdentityPlaced`), so a table whose last typed input moves to its outputs has no
 * inputs left, the identity and then its index heading its outputs: Control flow 18. A field of
 * `transaction_details` moved to the other block is charged as a new one there where how it was
 * cannot be, and the columns Haute makes after its inputs' fields stay after them.
 */
export const moveSchemaColumn = (spec: FormSpec, tableId: string, columnId: string, block: Block, at: number): FormSpec => {
  const table = schemaTableOf(spec, tableId)
  const own: Block = isOutputColumn(table, columnId) ? "outputs" : "inputs"
  const from = table[own].findIndex((column) => column.name === columnId)
  if (from === -1 || table[own][from].index || from < fixedHead(table, own) || at < fixedHead(table, block)) return spec
  if (own === block && (from === at || at >= table[own].length || isMadeColumn(table, table[own][at]))) return spec
  if (own !== block && at > table[block].length) return spec
  return edit(spec, (draft) => {
    const held = schemaTableOf(draft, tableId)
    const [column] = held[own].splice(from, 1)
    if (own !== block && block === "outputs") {
      Object.assign(column, INPUT_ONLY_RULES)
      dropColumnValues(draft, tableId, columnId)
    }
    if (own !== block && block === "inputs") Object.assign(column, NO_VALIDATION)
    if (own !== block && column.charge !== null) {
      if (block === "outputs") Object.assign(column, { required: false, placeholder: "" })
      if (!takesCharge(block, column.charge)) column.charge = newCharge(block)
    }
    held[block].splice(at, 0, column)
    settleBlocks(draft, tableId)
  })
}

/** Whether the column `columnId` of `table` is its index, which is renamed and retyped between Integer and Text, but never moved or removed. */
const isIndex = (table: SchemaTable, columnId: string): boolean => tableColumns(table).some((column) => column.name === columnId && column.index !== null)

/** The types an index takes: Integer and Text, a key every store holds. */
export const INDEX_TYPES: ReadonlySet<SchemaColumn["type"]> = new Set(["int", "str"])

/**
 * Whether the index `column` may take `patch`, as the server's `_check_index` holds it: its
 * kind changes through `setIndexKind` alone and its type is an Integer or Text; always
 * filled, it takes no Required, range or default; it shows a placeholder only while typed,
 * and holds allowed values, with their source, only while it gives a row for each.
 */
const indexTakes = (column: SchemaColumn, patch: Partial<SchemaColumn>): boolean =>
  (patch.index === undefined || patch.index === column.index) &&
  (patch.type === undefined || INDEX_TYPES.has(patch.type)) &&
  patch.required !== true &&
  (patch.min ?? null) === null &&
  (patch.max ?? null) === null &&
  (patch.default_value === undefined || patch.default_value === "" || patch.default_value === false) &&
  (column.index === "typed" || !patch.placeholder) &&
  (column.index === "values" || ((patch.options ?? []).length === 0 && (patch.options_source ?? null) === null))

/**
 * Whether the column `columnId` of `transaction_details` may take `patch`, as the server's
 * `_check_amounts` holds it: one saying what an entry is keeps its name and type; of the others
 * a field alone, whose type is an amount's; how a field of Haute's is named and charged stays; another is named so that no column Haute makes for it is one the
 * table has (`fieldNameProblem`) and charged as its block lets it (`takesCharge`); one typed on
 * MTAs and cancellations alike alone has a default for each (`hasDefaultOnEach`); and the
 * decimal places are the table's, set on the premium and never none.
 */
function amountTakes(spec: FormSpec, table: SchemaTable, columnId: string, patch: Partial<SchemaColumn>): boolean {
  const { charge } = schemaColumnOf(table, columnId)
  if (charge === null && isEntryDetail(columnId)) return (["name", "type", "charge", "index"] as const).every((key) => patch[key] === undefined)
  if (charge === null || patch.type !== undefined || patch.charge === null) return false
  if (patch.decimal_places !== undefined && (columnId !== PREMIUM || patch.decimal_places === null)) return false
  if (filled(patch.cancellation_default) && !hasDefaultOnEach(charge)) return false
  if (isStandardField(table, columnId)) return patch.name === undefined && patch.charge === undefined
  if (patch.charge !== undefined && !takesCharge(isOutputColumn(table, columnId) ? "outputs" : "inputs", patch.charge)) return false
  return (
    patch.name === undefined ||
    (fieldNameProblem(table, patch.name, referenceName(spec), columnId) === null && !madeFor(patch.name).some((name) => sampleHolds(spec, table.name, name)))
  )
}

/**
 * What a column renamed `to` renames: itself, and, for a field of `transaction_details`, the
 * columns Haute makes for it, in an order that takes no name before it is free: `levy` renamed
 * `levy_charged` follows its own `levy_charged`.
 */
function renamedWith(tableId: string, from: string, to: string): [from: string, to: string][] {
  if (tableId !== TRANSACTION_NAME) return [[from, to]]
  const now = madeFor(to)
  const made = madeFor(from).map((name, at): [string, string] => [name, now[at]])
  return madeFor(from).includes(to) ? [...made, [from, to]] : [[from, to], ...made]
}

/**
 * Change a column; the quote's identity is Haute's, in quote_details as at the head of every
 * other table (`isQuoteKey`), and nothing of it changes, and the index holds only what the
 * server lets it (`indexTakes`), as a field of `transaction_details` does (`amountTakes`), whose
 * made columns follow it. The reference's name is every table's, changed in them all at once
 * (`renameReference`), and the option keeps its own.
 */
export const updateSchemaColumn = (
  spec: FormSpec,
  tableId: string,
  columnId: string,
  patch: Partial<SchemaColumn>,
): FormSpec =>
  isQuoteKey(schemaTableOf(spec, tableId), { name: columnId }) ||
  (isIndex(schemaTableOf(spec, tableId), columnId) && !indexTakes(schemaColumnOf(schemaTableOf(spec, tableId), columnId), patch)) ||
  (tableId === TRANSACTION_NAME && !amountTakes(spec, schemaTableOf(spec, tableId), columnId, patch)) ||
  (patch.name !== undefined &&
    patch.name !== columnId &&
    // A field of transaction_details is held to more, and may take the name of a column made for it (`amountTakes`).
    ((tableId !== TRANSACTION_NAME && nameTaken(tableColumns(schemaTableOf(spec, tableId)).map((column) => column.name), patch.name, columnId)) || sampleHolds(spec, tableId, patch.name)))
    ? spec
    : edit(spec, (draft) => {
        Object.assign(schemaColumnOf(schemaTableOf(draft, tableId), columnId), patch)
        if (patch.name !== undefined && patch.name !== columnId) {
          for (const [from, to] of renamedWith(tableId, columnId, patch.name)) renameColumnUses(draft, tableId, from, to)
        }
        if (tableId === TRANSACTION_NAME) settleBlocks(draft, tableId)
      })

/** Whether a column of `type` can have allowed values: any but a tick box or a date. */
export const takesOptions = (type: SchemaColumn["type"]): boolean => type !== "bool" && type !== "date"

/**
 * Change a column's type, dropping the rules the new type cannot have: the range and the
 * number format of a column no longer a number, and the allowed values of one now a tick
 * box or a date, with the params file they came from, which would
 * otherwise still rule its cells; the validation, with its message, of one no longer a
 * tick box; and the default of one that
 * becomes or stops being a tick box, a tick or text no longer its kind of value, or that
 * becomes a date while its default is not a day, which a date's box cannot show. The quote's
 * identity keeps its types, as an amount of `transaction_details` does, and the index is an
 * Integer or Text alone (`INDEX_TYPES`), an index of values keeping its allowed values, which
 * give its rows.
 */
export const changeSchemaColumnType = (
  spec: FormSpec,
  tableId: string,
  columnId: string,
  type: SchemaColumn["type"],
): FormSpec =>
  tableId === TRANSACTION_NAME || isQuoteKey(schemaTableOf(spec, tableId), { name: columnId }) || (isIndex(schemaTableOf(spec, tableId), columnId) && !INDEX_TYPES.has(type))
    ? spec
    : edit(spec, (draft) => {
        const column = schemaColumnOf(schemaTableOf(draft, tableId), columnId)
        const { default_value: value } = column
        if ((type === "bool") !== (column.type === "bool")) column.default_value = ""
        else if (type === "date" && typeof value === "string" && !isDay(value.trim())) column.default_value = ""
        if (type !== "bool") Object.assign(column, NO_VALIDATION)
        column.type = type
        if (type !== "int" && type !== "float") {
          column.min = null
          column.max = null
          column.number_format = "general"
          column.decimal_places = null
          column.use_grouping = true
        }
        if (!takesOptions(type)) {
          column.options = []
          column.options_source = null
        }
      })

/**
 * Removing a column removes it from the widgets that show it, or label a Chart's rows,
 * and what the conditions test of it (`withoutColumn`), and its sample values; a many-row
 * table's index, which is never removed, goes to the head of the block it now belongs to
 * (`withIndexAsNeeded`), and the quote's identity, which stays, heads its first block
 * (`withIdentityPlaced`). The columns Haute makes for a field of `transaction_details` go with
 * it, and Haute's own columns there stay.
 */
export const removeSchemaColumn = (spec: FormSpec, tableId: string, columnId: string): FormSpec =>
  isQuoteKey(schemaTableOf(spec, tableId), { name: columnId }) ||
  isIndex(schemaTableOf(spec, tableId), columnId) ||
  isHauteColumn(schemaTableOf(spec, tableId), columnId) ||
  isMadeColumn(schemaTableOf(spec, tableId), { name: columnId })
    ? spec
    : edit(spec, (draft) => {
        const table = schemaTableOf(draft, tableId)
        table.inputs = table.inputs.filter((column) => column.name !== columnId)
        table.outputs = table.outputs.filter((column) => column.name !== columnId)
        for (const name of [columnId, ...(isAmounts(table) ? madeFor(columnId) : [])]) dropColumnUses(draft, tableId, name)
        settleBlocks(draft, tableId)
      })

/**
 * The columns a schema column's uses are counted of: itself, and, for an amount of
 * `transaction_details`, the columns Haute makes for it, which go and are renamed with it;
 * undefined for a whole table's.
 */
const usedAs = (tableId: string, columnId: string | undefined): ReadonlySet<string> | undefined =>
  columnId === undefined ? undefined : new Set([columnId, ...(isAmounts({ name: tableId }) ? madeFor(columnId) : [])])

/** Whether a component shows a schema table's columns, or one of `columns`, a Chart labelling its rows by one included. */
const showsColumn = (widget: Widget, tableId: string, columns: ReadonlySet<string> | undefined): boolean =>
  holdsFields(widget) &&
  [...widget.fields, ...(widget.type === "chart" && widget.category !== null ? [widget.category] : [])].some(
    (field) => field.table === tableId && (columns === undefined || columns.has(field.column)),
  )

/** The widgets showing a schema table's columns, or just one of them, a Chart labelling its rows by one included. */
export const fieldUses = (spec: FormSpec, tableId: string, columnId?: string): Widget[] => {
  const columns = usedAs(tableId, columnId)
  return allWidgets(spec).filter((widget) => showsColumn(widget, tableId, columns))
}

/** The names of the columns an Import of a schema table reads by their own names. */
const importRead = (spec: FormSpec, tableId: string): ReadonlySet<string> => {
  const table = spec.schema.tables.find((candidate) => candidate.name === tableId)
  return new Set(table === undefined ? [] : importColumns(table).map((column) => column.name))
}

/**
 * Whether a button uses a schema table: filling it, giving a parameter one of its columns or
 * exporting it; or, given `columns` of it, reading one, by its own name (`read`) or
 * another, giving a parameter it or exporting it with its table.
 */
const buttonUsesColumn = (widget: ButtonWidget, tableId: string, columns: ReadonlySet<string> | undefined, read: ReadonlySet<string>): boolean => {
  const counted = (column: string): boolean => columns === undefined || columns.has(column)
  if (widget.type === "export") {
    return widget.target.format === "excel_cells"
      ? widget.target.cells.some((cell) => cell.table === tableId && counted(cell.column)) ||
          widget.target.blocks.some((block) => block.table === tableId && (columns === undefined || block.columns.some(counted)))
      : widget.tables.includes(tableId)
  }
  const reads =
    widget.table === tableId && (columns === undefined || [...columns].some((column) => read.has(column)) || widget.column_names.some((named) => counted(named.column)))
  const gives =
    (widget.source.format === "sql" || widget.source.format === "http") &&
    widget.source.parameters.some((given) => given.table === tableId && counted(given.column))
  const looks = widget.lookup !== null && widget.lookup.table === tableId && counted(widget.lookup.column)
  return reads || gives || looks
}

/** The Imports and Exports using a schema table, or one of its columns (`buttonUsesColumn`). */
export const buttonUses = (spec: FormSpec, tableId: string, columnId?: string): ButtonWidget[] => {
  const read = importRead(spec, tableId)
  const columns = usedAs(tableId, columnId)
  return allWidgets(spec)
    .filter(isButton)
    .filter((widget) => buttonUsesColumn(widget, tableId, columns, read))
}

/**
 * The Exports to a workbook of cells writing a schema table's columns, or one of them, in a
 * cell or a block: removing it leaves it in them, each naming it as a problem.
 */
export const keptUses = (spec: FormSpec, tableId: string, columnId?: string): ButtonWidget[] =>
  buttonUses(spec, tableId, columnId).filter((widget) => widget.type === "export" && widget.target.format === "excel_cells")

/** Whether a sheet's, a section's or a widget's conditions, or its fields', are on a schema table, or test one of `columns`. */
const testsColumn = (holder: Page | Section | Widget, tableId: string, columns: ReadonlySet<string> | undefined): boolean => {
  const uses = (showWhen: ShowWhen): boolean =>
    leafConditions(showWhen).some((condition) =>
      columns === undefined ? conditionTables(condition).includes(tableId) : conditionColumns(condition).some((field) => field.table === tableId && columns.has(field.column)),
    )
  return uses(holder.show_when) || ("column_looks" in holder && holder.column_looks.some((look) => uses(look.show_when)))
}

/** The sheets, sections and widgets whose conditions, or whose fields' conditions, are on a schema table, or test just one of its columns. */
export const conditionUses = (spec: FormSpec, tableId: string, columnId?: string): (Page | Section | Widget)[] => {
  const columns = usedAs(tableId, columnId)
  return [...spec.pages, ...allSections(spec), ...allWidgets(spec)].filter((holder) => testsColumn(holder, tableId, columns))
}

/** A sheet using a schema column: its sections whose own conditions test it, and its components using it. */
export interface SheetUse {
  page: Page
  sections: Section[]
  components: Widget[]
}

/**
 * The sheets using a schema column, in their order, a sheet whose own conditions test it
 * among them, each with what on it does, its components section by section in their
 * drawing order: the holders `fieldUses`, `conditionUses` and `buttonUses` give, sheet by
 * sheet, each component once.
 */
export const columnUses = (spec: FormSpec, tableId: string, columnId: string): SheetUse[] => {
  const read = importRead(spec, tableId)
  const columns = usedAs(tableId, columnId)
  const uses = (widget: Widget): boolean =>
    showsColumn(widget, tableId, columns) || testsColumn(widget, tableId, columns) || (isButton(widget) && buttonUsesColumn(widget, tableId, columns, read))
  return spec.pages.flatMap((page) => {
    const sections = page.sections.filter((section) => testsColumn(section, tableId, columns))
    const components = pageWidgets(page).filter(uses)
    return testsColumn(page, tableId, columns) || sections.length > 0 || components.length > 0 ? [{ page, sections, components }] : []
  })
}

/** The schema table and column a field names, or null when it is no longer in the schema: of a form, or of the schema alone. */
export function fieldColumn({ schema }: Pick<FormSpec, "schema">, field: FieldRef): { table: SchemaTable; column: SchemaColumn } | null {
  const table = schema.tables.find((candidate) => candidate.name === field.table)
  const column = table === undefined ? undefined : tableColumns(table).find((candidate) => candidate.name === field.column)
  return table && column ? { table, column } : null
}

/** A field a component shows, with the schema column it names, or null when that is gone. */
export interface ShownField {
  key: string
  found: { table: SchemaTable; column: SchemaColumn } | null
}

/** The fields a component shows, each with its column in `schema`, in the component's order, a Text Box its one; a Heading shows none. */
export const shownFields = (schema: FormSchema, widget: Widget): ShownField[] =>
  holdsFields(widget) ? widget.fields.map((field) => ({ key: columnKey(field.table, field.column), found: fieldColumn({ schema }, field) })) : []

/**
 * The input tables a Table's grid takes rows of, in its order: those of the many-row inputs
 * it shows that hold a row's own value, a typed index and an index of values among them; a
 * numbered index numbers the grid's rows, whichever table's they are.
 */
export const gridInputTables = (fields: readonly ShownField[]): SchemaTable[] => [
  ...new Map(
    fields.flatMap(({ found }) =>
      found !== null &&
      found.table.rows === "many" &&
      !isOutputColumn(found.table, found.column) &&
      found.column.index !== "numbered" &&
      !isIdentityColumn(found.table, found.column)
        ? [[found.table.name, found.table] as const]
        : [],
    ),
  ).values(),
]

// ─── Sheets, sections and components ─────────────────────────────────────

function pageOf(spec: FormSpec, id: string): Page {
  const page = spec.pages.find((candidate) => candidate.id === id)
  if (page === undefined) throw new Error(`The form has no sheet ${id}`)
  return page
}

/** When a new sheet, section or component shows: always, with no conditions. */
const alwaysShown = (): ShowWhen => ({ match: "all", conditions: [] })

/**
 * A new section of `page`, named in turn on it, `height` tall, always shown, never
 * collapsing, with no description and empty, its id none of `taken`, the form's own
 * (`formPartIds`).
 */
export const createSection = (page: Page, height: number = NEW_SECTION_HEIGHT, taken: Iterable<string> = []): Section => ({
  id: newPartId("section", taken),
  title: uniqueName(`Section ${page.sections.length + 1}`, page.sections.map((section) => section.title)),
  height,
  show_when: alwaysShown(),
  collapse: "never",
  description: "",
  widgets: [],
})

/**
 * A new sheet, named in turn, as wide as the last (`BLANK_SHEET_WIDTH` for a form with
 * none), always shown, holding one section `BLANK_SECTION_HEIGHT` tall: the whole sheet.
 */
export function createPage(spec: FormSpec): Page {
  const taken = formPartIds(spec)
  const page: Page = {
    id: newPartId("sheet", taken),
    title: uniqueName(`Sheet ${spec.pages.length + 1}`, spec.pages.map((candidate) => candidate.title)),
    width: spec.pages.at(-1)?.width ?? BLANK_SHEET_WIDTH,
    show_when: alwaysShown(),
    sections: [],
  }
  page.sections.push(createSection(page, BLANK_SECTION_HEIGHT, [...taken, page.id]))
  return page
}

export const addPage = (spec: FormSpec, page: Page): FormSpec =>
  edit(spec, (draft) => {
    draft.pages.push(page)
  })

export const renamePage = (spec: FormSpec, id: string, title: string): FormSpec =>
  edit(spec, (draft) => {
    pageOf(draft, id).title = title
  })

/** Move the sheet at `from` in the tabs' order to `to`; a move to where it is changes nothing. */
export function movePage(spec: FormSpec, from: number, to: number): FormSpec {
  if (from === to) return spec
  if (spec.pages[from] === undefined || spec.pages[to] === undefined) {
    throw new Error(`Cannot move the sheet at ${from} to ${to}: the form has ${spec.pages.length} sheets`)
  }
  return edit(spec, (draft) => {
    const [page] = draft.pages.splice(from, 1)
    draft.pages.splice(to, 0, page)
  })
}

export const setPageShowWhen = (spec: FormSpec, id: string, showWhen: ShowWhen): FormSpec =>
  edit(spec, (draft) => {
    pageOf(draft, id).show_when = structuredClone(showWhen)
  })

/**
 * Set a sheet's width in whole pixels, never under what its components reach or
 * `MIN_SHEET_WIDTH`; the form as given while it is that already, so no edit is recorded,
 * and for a width that is not a safe whole number, which the file cannot hold.
 */
export function setPageWidth(spec: FormSpec, id: string, width: number): FormSpec {
  const page = pageOf(spec, id)
  const kept = Math.max(Math.round(width), leastSheetWidth(pageWidgets(page)))
  if (page.width === kept || !Number.isSafeInteger(kept)) return spec
  return edit(spec, (draft) => {
    pageOf(draft, id).width = kept
  })
}

/**
 * Set a sheet's height, its sections' heights summed (`sectionsHeight`), through its last
 * section's (`setSectionHeight`), so never under `leastSheetHeight`.
 */
export function setPageHeight(spec: FormSpec, id: string, height: number): FormSpec {
  const { sections } = pageOf(spec, id)
  const last = sections.at(-1)
  if (last === undefined) throw new Error(`The sheet ${id} has no sections`)
  return setSectionHeight(spec, last.id, height - sectionsHeight(sections) + last.height)
}

/** Remove a sheet with its components; the schema and the sample stay. The last sheet stays. */
export const removePage = (spec: FormSpec, id: string): FormSpec =>
  edit(spec, (draft) => {
    pageOf(draft, id)
    if (draft.pages.length === 1) throw new Error("The last sheet cannot be removed")
    draft.pages = draft.pages.filter((page) => page.id !== id)
  })

/** The section with `id`, with its sheet and its place on it, or null. */
export function findSection(spec: FormSpec, id: string): { section: Section; page: Page; index: number } | null {
  for (const page of spec.pages) {
    const index = page.sections.findIndex((section) => section.id === id)
    if (index >= 0) return { section: page.sections[index], page, index }
  }
  return null
}

function sectionOf(spec: FormSpec, id: string): Section {
  const found = findSection(spec, id)
  if (found === null) throw new Error(`No sheet has a section ${id}`)
  return found.section
}

/** Add a section to a sheet at `index`, or at the end. */
export const addSection = (spec: FormSpec, pageId: string, section: Section, index?: number): FormSpec =>
  edit(spec, (draft) => {
    const { sections } = pageOf(draft, pageId)
    sections.splice(index ?? sections.length, 0, section)
  })

/**
 * Start `added` in a section at `at` down it: the components whose top is there or below
 * move into `added`, under the section, keeping their places on the sheet, and the section
 * keeps the height above the line, but never less than what stays in it reaches, which
 * pushes what moved down by as much. `added` takes the rest of the height, but never less
 * than what it holds reaches or `MIN_SECTION_HEIGHT`.
 */
export const splitSection = (spec: FormSpec, id: string, at: number, added: Section): FormSpec =>
  edit(spec, (draft) => {
    const found = findSection(draft, id)
    if (found === null) throw new Error(`No sheet has a section ${id}`)
    const { section, page, index } = found
    const holds = [...added.widgets, ...section.widgets.filter((widget) => widget.y >= at).map((widget) => ({ ...widget, y: widget.y - at }))]
    section.widgets = section.widgets.filter((widget) => widget.y < at)
    const above = Math.max(at, leastSectionHeight(section.widgets))
    page.sections.splice(index + 1, 0, { ...added, widgets: holds, height: Math.max(section.height - at, leastSectionHeight(holds)) })
    section.height = above
  })

export const renameSection = (spec: FormSpec, id: string, title: string): FormSpec =>
  edit(spec, (draft) => {
    sectionOf(draft, id).title = title
  })

export const setSectionShowWhen = (spec: FormSpec, id: string, showWhen: ShowWhen): FormSpec =>
  edit(spec, (draft) => {
    sectionOf(draft, id).show_when = structuredClone(showWhen)
  })

/** Whether the underwriter can close a section, and how it starts; the form as given while it is so already. */
export const setSectionCollapse = (spec: FormSpec, id: string, collapse: Section["collapse"]): FormSpec =>
  sectionOf(spec, id).collapse === collapse
    ? spec
    : edit(spec, (draft) => {
        sectionOf(draft, id).collapse = collapse
      })

/** The description after a section's title on its bar; the form as given while it is that already. */
export const setSectionDescription = (spec: FormSpec, id: string, description: string): FormSpec =>
  sectionOf(spec, id).description === description
    ? spec
    : edit(spec, (draft) => {
        sectionOf(draft, id).description = description
      })

/**
 * A section's height set; the form as given while it is that already, so no edit is
 * recorded, and for a height that is not a safe whole number, which the file cannot hold.
 */
function withSectionHeight(spec: FormSpec, id: string, height: number): FormSpec {
  const found = findSection(spec, id)
  if (found === null) throw new Error(`No sheet has a section ${id}`)
  if (found.section.height === height || !Number.isSafeInteger(height)) return spec
  return editLayout(spec, found.page.id, [id], (page) => {
    sectionIn(page, id).height = height
  })
}

/** Set a section's height in whole pixels, never under what its components reach or `MIN_SECTION_HEIGHT`. */
export const setSectionHeight = (spec: FormSpec, id: string, height: number): FormSpec =>
  withSectionHeight(spec, id, Math.max(Math.round(height), leastSectionHeight(sectionOf(spec, id).widgets)))

/** Fit a section to its components (`fittedSectionHeight`). */
export const fitSection = (spec: FormSpec, id: string): FormSpec => withSectionHeight(spec, id, fittedSectionHeight(sectionOf(spec, id).widgets))

/** Move the section at `from` on a sheet to `to`; a move to where it is changes nothing. */
export function moveSection(spec: FormSpec, pageId: string, from: number, to: number): FormSpec {
  if (from === to) return spec
  const { sections } = pageOf(spec, pageId)
  if (sections[from] === undefined || sections[to] === undefined) {
    throw new Error(`Cannot move the section at ${from} to ${to}: the sheet has ${sections.length} sections`)
  }
  return edit(spec, (draft) => {
    const moved = pageOf(draft, pageId).sections
    const [section] = moved.splice(from, 1)
    moved.splice(to, 0, section)
  })
}

/** Remove a section with its components; the schema and the sample stay. A sheet's last section stays. */
export const removeSection = (spec: FormSpec, id: string): FormSpec =>
  edit(spec, (draft) => {
    const found = findSection(draft, id)
    if (found === null) throw new Error(`No sheet has a section ${id}`)
    if (found.page.sections.length === 1) throw new Error("A sheet's last section cannot be removed")
    found.page.sections.splice(found.index, 1)
  })

/** The component with `id`, with its sheet, its section and its place in it, or null. */
export function findWidget(spec: FormSpec, id: string): { widget: Widget; page: Page; section: Section; index: number } | null {
  for (const page of spec.pages) {
    for (const section of page.sections) {
      const index = section.widgets.findIndex((widget) => widget.id === id)
      if (index >= 0) return { widget: section.widgets[index], page, section, index }
    }
  }
  return null
}

/** Grow a section and its sheet, in a copy, to hold one of its components: as tall and as wide as the component reaches, at least. */
const holdWidget = (page: Page, section: Section, widget: Widget): void => {
  section.height = Math.max(section.height, widget.y + widget.h)
  page.width = Math.max(page.width, widget.x + widget.w)
}

function widgetOf(spec: FormSpec, id: string): Widget {
  const found = findWidget(spec, id)
  if (found === null) throw new Error(`No sheet has a component ${id}`)
  return found.widget
}

/** The component with `id`, one that shows fields: a Heading shows none. */
function fieldsWidgetOf(spec: FormSpec, id: string): FieldsWidget {
  const widget = widgetOf(spec, id)
  if (!showsFields(widget)) throw new Error("A Heading shows no fields")
  return widget
}

/**
 * A new Table's options: numbered, compact, lined between rows, striped, not fixed, its
 * header as written, framed, not transposed and without groups; 12px text, its header's
 * the same size, bold, level, unwrapped, placed as each column's look says and in the
 * theme's colours, thin solid gridlines and a thin frame in the theme's colours, and no
 * column with a look of its own.
 */
export const TABLE_OPTIONS: Readonly<TableOptions> = {
  collapse: "never",
  row_numbers: true,
  density: "compact",
  gridlines: "rows",
  striped: true,
  fixed_rows: false,
  header: "plain",
  frame: true,
  transposed: false,
  groups: false,
  font_size: 12,
  header_font_size: null,
  header_bold: true,
  header_wrap: false,
  header_orientation: "horizontal",
  header_color: null,
  header_font_color: null,
  header_align: "auto",
  grid_color: null,
  grid_weight: "thin",
  grid_style: "solid",
  frame_color: null,
  frame_weight: "thin",
  column_looks: [],
}

/**
 * A Table column's or a Collection field's look before any is given: the component's own
 * colours, bold off, its label and values placed as the component puts them and as wide as
 * the grid, or the Collection, makes it, and shown while its component is.
 */
export const PLAIN_COLUMN_LOOK: Readonly<ColumnLookOptions> = {
  header_color: null,
  header_font_color: null,
  header_align: "auto",
  cell_color: null,
  font_color: null,
  bold: false,
  align: "auto",
  width: null,
  show_when: ALWAYS,
}

/**
 * How narrow and how wide a Table's column, or a Collection's boxes, can be set, in pixels,
 * as the server's form takes them (`COLUMN_WIDTH_MIN` and `COLUMN_WIDTH_MAX` in
 * `src/haute/_workbench_form.py`).
 */
export const COLUMN_WIDTH_MIN = 24
export const COLUMN_WIDTH_MAX = 1000

/**
 * How little and how much of its field a Collection's label beside its box can take, in
 * percent, as the server's form takes them (`LABEL_WIDTH_MIN` and `LABEL_WIDTH_MAX` there).
 */
export const LABEL_WIDTH_MIN = 1
export const LABEL_WIDTH_MAX = 99

/** The look of a Table's column or a Collection's field: its own, or the plain one while it has none. */
export const columnLook = (widget: Pick<SharedLook, "column_looks">, field: FieldRef): ColumnLookOptions => {
  const look = widget.column_looks.find((at) => at.table === field.table && at.column === field.column)
  if (look === undefined) return PLAIN_COLUMN_LOOK
  const { table: _table, column: _column, ...options } = look
  return options
}

/** Whether a column look sets anything but when its column shows: a fill, a font, a place, a width or bold. */
export const hasOwnLook = (look: ColumnLookOptions): boolean =>
  (Object.keys(PLAIN_COLUMN_LOOK) as (keyof ColumnLookOptions)[]).some((key) => key !== "show_when" && look[key] !== PLAIN_COLUMN_LOOK[key])

/** Whether a column look changes nothing, so no Table or Collection holds it. */
const plainLook = (look: ColumnLookOptions): boolean => !hasOwnLook(look) && look.show_when.conditions.length === 0

/**
 * A component's looks with each `show_when` as `withoutConditions` leaves it for `keep`, one
 * left with no conditions always shown and one left changing nothing taken away.
 */
const looksKeeping = (looks: readonly ColumnLook[], keep: (condition: SingleCondition) => SingleCondition | null): ColumnLook[] =>
  looks.flatMap((look) => {
    const showWhen = withoutConditions(look.show_when, keep)
    const kept = { ...look, show_when: showWhen.conditions.length === 0 ? alwaysShown() : showWhen }
    return plainLook(kept) ? [] : [kept]
  })

/**
 * The form with a Table's column or a Collection's field, one it shows, looking as `patch`
 * says over its look as it was, a `show_when` left with no conditions always shown; a look
 * that comes to change nothing is taken away, and `clear` puts back all but its `show_when`.
 * A new look goes after the others, in the file's order.
 */
export const setColumnLook = (spec: FormSpec, widgetId: string, field: FieldRef, patch: Partial<ColumnLookOptions> | "clear"): FormSpec =>
  edit(spec, (draft) => {
    const widget = widgetOf(draft, widgetId)
    if (widget.type !== "tableInput" && widget.type !== "collection") throw new Error("Only a Table or a Collection has column looks")
    if (!widget.fields.some((shown) => shown.table === field.table && shown.column === field.column)) {
      throw new Error(`The ${widget.type === "collection" ? "Collection" : "Table"} does not show ${field.table}.${field.column}`)
    }
    const at = widget.column_looks.findIndex((look) => look.table === field.table && look.column === field.column)
    const was = columnLook(widget, field)
    const next = patch === "clear" ? { ...PLAIN_COLUMN_LOOK, show_when: was.show_when } : { ...was, ...patch }
    if (plainLook(next)) {
      if (at >= 0) widget.column_looks.splice(at, 1)
      return
    }
    const showWhen = next.show_when.conditions.length === 0 ? alwaysShown() : next.show_when
    const look: ColumnLook = { table: field.table, column: field.column, ...next, show_when: showWhen }
    if (at >= 0) widget.column_looks[at] = look
    else widget.column_looks.push(look)
  })

/**
 * A new Collection's options: its labels above its boxes, comfortable and framed; 12px
 * text, its labels the same size, as written, neither bold nor wrapped, in the theme's
 * colours, at their fields' start and two fifths of a field wide beside their boxes; its
 * boxes' borders thin, solid and in the theme's colour, their values placed as their types
 * put them, each box as wide as its label leaves; a thin frame in the theme's colour; and
 * no field with a look of its own and no spacers among them.
 */
export const COLLECTION_OPTIONS: Readonly<CollectionOptions> = {
  collapse: "never",
  labels: "above",
  density: "comfortable",
  frame: true,
  font_size: 12,
  header: "plain",
  header_font_size: null,
  header_bold: false,
  header_wrap: false,
  header_color: null,
  header_font_color: null,
  header_align: "auto",
  label_width: null,
  box_style: "solid",
  box_weight: "thin",
  box_color: null,
  box_align: "auto",
  box_width: null,
  frame_color: null,
  frame_weight: "thin",
  column_looks: [],
  spacers: [],
}

/** A new Chart's options: its rows numbered, columns, upright, unstacked, its legend at the bottom and no data labels. */
export const CHART_OPTIONS: Readonly<ChartOptions> = {
  category: null,
  chart_type: "column",
  orientation: "vertical",
  stacked: false,
  legend: "bottom",
  data_labels: false,
}

/** A new Heading's options: medium, a section's heading, aligned left. */
export const HEADING_OPTIONS: Readonly<HeadingOptions> = { size: "medium", align: "left" }

/**
 * A new component of `type` at `rect` for `spec`, showing nothing yet, and always: named by
 * its kind (`nextWidgetName`), its id none of the form's own (`formPartIds`).
 */
export function createWidget<T extends WidgetType>(type: T, rect: Rect, spec: FormSpec): Extract<Widget, { type: T }>
export function createWidget(type: WidgetType, rect: Rect, spec: FormSpec): Widget {
  // In the file's order, so a component the view made compares equal to it saved.
  const { x, y, w, h } = rect
  const placed = { id: newPartId(partKind(type), formPartIds(spec)), name: nextWidgetName(spec, type), x, y, w, h }
  const showing = { title: "", fields: [] as FieldRef[], show_when: alwaysShown() }
  switch (type) {
    case "collection": {
      // Column looks and spacers of its own, not the options' one lists; `collapse` before
      // `columns`, in the file's order.
      const { collapse, ...look } = COLLECTION_OPTIONS
      return { ...placed, type, ...showing, collapse, columns: 3, ...look, column_looks: [], spacers: [] }
    }
    case "chart":
      return { ...placed, type, ...showing, ...CHART_OPTIONS }
    case "tableInput": {
      // Column looks of its own, not the options' one list; `collapse` before `rows`.
      const { collapse, ...look } = TABLE_OPTIONS
      return { ...placed, type, ...showing, collapse, rows: 3, ...look, column_looks: [] }
    }
    case "heading":
      return { ...placed, type, text: "", description: "", show_when: alwaysShown(), ...HEADING_OPTIONS }
    case "textBox":
      return { ...placed, type, fields: [], show_when: alwaysShown() }
    case "import":
      return { ...placed, type, label: "Import", show_when: alwaysShown(), source: structuredClone(IMPORT_SOURCES.csv), table: null, mode: "replace", column_names: [], lookup: null }
    case "export":
      return { ...placed, type, label: "Export", show_when: alwaysShown(), target: exportTargets(exportFileName(spec)).csv, tables: [] }
  }
}

/** One of the sheets' colours: a key of the form's `theme`. */
export type ThemeColour = keyof Theme

/** The sheets' colours before any is chosen: the editor's own throughout, in the file's order. */
export const BLANK_THEME: Readonly<Theme> = {
  sheet_color: null,
  background_color: null,
  border_color: null,
  font_color: null,
  input_cell_color: null,
  output_cell_color: null,
}

/** The form with one of the sheets' colours set, or the editor's own again for null. */
export const setThemeColour = (spec: FormSpec, key: ThemeColour, colour: string | null): FormSpec =>
  edit(spec, (draft) => {
    draft.theme[key] = colour
  })

/** The word a component of `type`'s name starts with until the builder names it: its kind, `table` for a Table. */
const NAME_WORDS: Record<WidgetType, string> = {
  tableInput: "table",
  collection: "collection",
  chart: "chart",
  heading: "heading",
  textBox: "text_box",
  import: "import",
  export: "export",
}

/** Every component's name in `spec`, whatever its case, which a new one must not take. */
const componentNames = (spec: FormSpec): Set<string> => new Set(allWidgets(spec).map((widget) => folded(widget.name)))

/** `stem`, `_` and the first number from `from` that makes a name none of `spec`'s components has. */
function firstFreeName(spec: FormSpec, stem: string, from: number): string {
  const taken = componentNames(spec)
  let n = from
  while (taken.has(folded(`${stem}_${n}`))) n += 1
  return `${stem}_${n}`
}

/**
 * A new component's name: its kind's word and the first number from 1 that makes a name no
 * component has, whatever its case (`table_1`, then `table_2`). It names the component's file.
 */
export const nextWidgetName = (spec: FormSpec, type: WidgetType): string => firstFreeName(spec, NAME_WORDS[type], 1)

/**
 * A copy's name, duplicated or pasted: its original's without a final `_` and digits, then
 * `_` and the first number from 2 that makes a free name, so "layers" gives "layers_2" and
 * "table_1" gives "table_2".
 */
export const copyName = (spec: FormSpec, name: string): string => firstFreeName(spec, name.replace(/_\d+$/, ""), 2)

/** Names Windows keeps for devices, which no file can take, whatever their case. */
const WINDOWS_DEVICE_RE = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i

/**
 * Why `name` cannot be the component `id`'s, or null: a name is an identifier, as a column's
 * is, names the component's file, so not one Windows keeps, and is no other component's
 * whatever its case.
 */
export function componentNameProblem(spec: FormSpec, id: string, name: string): string | null {
  if (!ASCII_IDENTIFIER_RE.test(name)) return "Use letters, digits and _, not starting with a digit"
  if (WINDOWS_DEVICE_RE.test(name)) return `${name} is a name Windows keeps for itself`
  const other = allWidgets(spec).find((widget) => widget.id !== id && folded(widget.name) === folded(name))
  return other === undefined ? null : `Another component is named ${other.name}`
}

/** Give a component a name, refusing one `componentNameProblem` refuses. */
export function renameWidget(spec: FormSpec, id: string, name: string): FormSpec {
  const problem = componentNameProblem(spec, id, name)
  if (problem !== null) throw new Error(problem)
  return edit(spec, (draft) => {
    const found = findWidget(draft, id)
    if (found === null) throw new Error(`No sheet has a component ${id}`)
    found.widget.name = name
  })
}

/**
 * Add a new component to a section under the name it holds, kept inside it and its sheet's
 * width (`keptInside`); only one taller than the section grows it, and only one wider than
 * the sheet widens it.
 */
export const addWidget = (spec: FormSpec, sectionId: string, widget: Widget): FormSpec =>
  edit(spec, (draft) => {
    const found = findSection(draft, sectionId)
    if (found === null) throw new Error(`No sheet has a section ${sectionId}`)
    const { section, page } = found
    const kept = {
      ...widget,
      x: keptInside(widget.x, widget.w, page.width),
      y: keptInside(widget.y, widget.h, section.height),
    }
    section.widgets.push(kept)
    holdWidget(page, section, kept)
  })

/**
 * Add a new component of `type`, `size` but no wider than its sheet, to a section, at the
 * first place free in it (`freePlace`), the section growing to hold it where that is below
 * its foot, as adding one from the palette's keys does; with its id.
 */
export function addWidgetInFreePlace(spec: FormSpec, sectionId: string, type: WidgetType, size: Size): { spec: FormSpec; id: string } {
  const found = findSection(spec, sectionId)
  if (found === null) throw new Error(`No sheet has a section ${sectionId}`)
  const fitted = { w: Math.min(size.w, found.page.width), h: size.h }
  const widget = createWidget(type, { ...freePlace(found.section.widgets, fitted, found.page.width), ...fitted }, spec)
  const next = edit(spec, (draft) => {
    const { page, section } = findSection(draft, sectionId)!
    section.widgets.push(widget)
    holdWidget(page, section, widget)
  })
  return { spec: next, id: widget.id }
}

/**
 * What any component can be given; `rows` and the Table's options are a Table's alone,
 * `columns` and the Collection's options a Collection's, but for the look the two share
 * (`SharedLook`), the Chart's options a Chart's, `text`, `description` and the
 * Heading's options a Heading's, and `label` a button's; only a Table, a Collection and a
 * Chart have a `title` and `fields`. What an Import or an Export does changes through its
 * own operations (`setImportFormat` and those after it).
 */
export type WidgetPatch = Partial<Rect> & {
  title?: string
  fields?: FieldRef[]
  show_when?: ShowWhen
  rows?: number
  columns?: number
  text?: string
  description?: string
  label?: string
} & Partial<TableOptions> &
  Partial<CollectionOptions> &
  Partial<ChartOptions> &
  Partial<HeadingOptions>

/** What a Table and a Collection both have: the keys both kinds' options hold (`SharedLook`). */
const TABLE_OR_COLLECTION = Object.keys(TABLE_OPTIONS).filter((key) => key in COLLECTION_OPTIONS)
const TABLE_ONLY = ["rows", ...Object.keys(TABLE_OPTIONS).filter((key) => !TABLE_OR_COLLECTION.includes(key))]
const COLLECTION_ONLY = ["columns", ...Object.keys(COLLECTION_OPTIONS).filter((key) => !TABLE_OR_COLLECTION.includes(key))]
const CHART_ONLY = Object.keys(CHART_OPTIONS)
const HEADING_ONLY = ["text", "description", ...Object.keys(HEADING_OPTIONS)]
const BUTTON_ONLY = ["label"]
/** What a Table, a Collection and a Chart have, and neither a Heading nor a button. */
const FIELDS_ONLY = ["title", "fields"]

/**
 * Change a component as `patch` says; grown past its section's bottom, as a resize grows it,
 * the section grows to hold it, pushing the sections under it down, and grown past the
 * sheet's right edge, the sheet widens to hold it. Moves go through `placeWidget` and
 * `moveWidget`, which keep a component inside its section and its sheet's width.
 */
export function updateWidget(spec: FormSpec, id: string, patch: WidgetPatch): FormSpec {
  const found = findWidget(spec, id)
  if (found === null) throw new Error(`No sheet has a component ${id}`)
  const { widget } = found
  const tableOnly = TABLE_ONLY.find((key) => key in patch)
  if (tableOnly !== undefined && widget.type !== "tableInput") throw new Error(`Only a Table has ${tableOnly}`)
  const collectionOnly = COLLECTION_ONLY.find((key) => key in patch)
  if (collectionOnly !== undefined && widget.type !== "collection") throw new Error(`Only a Collection has ${collectionOnly}`)
  const shared = TABLE_OR_COLLECTION.find((key) => key in patch)
  if (shared !== undefined && widget.type !== "tableInput" && widget.type !== "collection") throw new Error(`Only a Table or a Collection has ${shared}`)
  const chartOnly = CHART_ONLY.find((key) => key in patch)
  if (chartOnly !== undefined && widget.type !== "chart") throw new Error(`Only a Chart has ${chartOnly}`)
  const headingOnly = HEADING_ONLY.find((key) => key in patch)
  if (headingOnly !== undefined && widget.type !== "heading") throw new Error(`Only a Heading has ${headingOnly}`)
  const buttonOnly = BUTTON_ONLY.find((key) => key in patch)
  if (buttonOnly !== undefined && !isButton(widget)) throw new Error(`Only an Import or an Export has ${buttonOnly}`)
  const fieldsOnly = FIELDS_ONLY.find((key) => key in patch)
  if (fieldsOnly !== undefined && !showsFields(widget)) throw new Error(`${kindArticle(widget.type)} ${KIND_NAMES[widget.type]} has no ${fieldsOnly}`)
  return editLayout(spec, found.page.id, [found.section.id], (page) => {
    const section = sectionIn(page, found.section.id)
    const changed = Object.assign({ ...widget }, patch)
    section.widgets[found.index] = changed
    holdWidget(page, section, changed)
  })
}

/**
 * Where a component `h` tall may sit in a section `height` tall, as near `y` as it can:
 * inside it, never across its top or its bottom; and, across, where one `w` wide may sit
 * on a sheet `width` wide. One taller than the section sits at its top, and one wider than
 * the sheet at its left edge, and the section or the sheet grows to hold it (`holdWidget`).
 */
export const keptInside = (y: number, h: number, height: number): number => Math.max(0, Math.min(y, height - h))

/**
 * Move a component to `rect` in a section, its own or another, kept inside it and its
 * sheet's width (`keptInside`); into another it goes last, so it is drawn over the
 * components there, keeping its name. Only a component taller than the section it lands in grows it, or one
 * wider than the sheet widens it; the section it left keeps its height.
 */
export function placeWidget(spec: FormSpec, id: string, sectionId: string, rect: Rect): FormSpec {
  const found = findWidget(spec, id)
  if (found === null) throw new Error(`No sheet has a component ${id}`)
  const target = findSection(spec, sectionId)
  if (target === null) throw new Error(`No sheet has a section ${sectionId}`)
  if (target.page !== found.page) throw new Error(`Component ${id} moves only between the sections of its own sheet`)
  return editLayout(spec, found.page.id, [found.section.id, sectionId], (page) => {
    const from = sectionIn(page, found.section.id)
    const section = sectionIn(page, sectionId)
    const { x, y, w, h } = rect
    const placed = { ...found.widget, x: keptInside(x, w, page.width), y: keptInside(y, h, section.height), w, h }
    if (section === from) {
      from.widgets[found.index] = placed
    } else {
      from.widgets.splice(found.index, 1)
      section.widgets.push(placed)
    }
    holdWidget(page, section, placed)
  })
}

/** Move a component within its section, kept inside it and its sheet's width (`keptInside`): a nudge never crosses its section's top or bottom or the sheet's right edge. */
export function moveWidget(spec: FormSpec, id: string, to: { x: number; y: number }): FormSpec {
  const found = findWidget(spec, id)
  if (found === null) throw new Error(`No sheet has a component ${id}`)
  const { section, widget } = found
  return placeWidget(spec, id, section.id, { x: Math.max(0, to.x), y: to.y, w: widget.w, h: widget.h })
}

export const removeWidget = (spec: FormSpec, id: string): FormSpec =>
  edit(spec, (draft) => {
    for (const section of allSections(draft)) section.widgets = section.widgets.filter((widget) => widget.id !== id)
  })

/** How far below and to the right of a component its copy sits. */
export const COPY_OFFSET = 16

/** A copy of a component just below and to the right of it, in the same section, kept inside it and its sheet's width (`keptInside`), named as a copy is (`copyName`). */
export function duplicateWidget(spec: FormSpec, id: string): { spec: FormSpec; id: string } {
  const original = findWidget(spec, id)
  if (original === null) throw new Error(`No sheet has a component ${id}`)
  const copyId = newPartId(partKind(original.widget.type), formPartIds(spec))
  const name = copyName(spec, original.widget.name)
  const next = edit(spec, (draft) => {
    const found = findWidget(draft, id)
    if (found === null) throw new Error(`No sheet has a component ${id}`)
    const { x, y, w, h } = found.widget
    const copy = {
      ...structuredClone(found.widget),
      id: copyId,
      name,
      x: keptInside(x + COPY_OFFSET, w, found.page.width),
      y: keptInside(y + COPY_OFFSET, h, found.section.height),
    }
    found.section.widgets.splice(found.index + 1, 0, copy)
  })
  return { spec: next, id: copyId }
}

/**
 * Paste a copy of `widget`, a component copied before, into a section: where it sat, moved
 * `COPY_OFFSET` down and to the right while a component in the section sits at exactly that
 * place, kept inside the section and its sheet's width (`addWidget`), with a new id and named
 * as a copy is (`copyName`). What it shows or tests of a column the schema has lost since is
 * left out, as removing the column took it out of every component then.
 */
export function pasteWidget(spec: FormSpec, widget: Widget, sectionId: string): { spec: FormSpec; id: string } {
  const found = findSection(spec, sectionId)
  if (found === null) throw new Error(`No sheet has a section ${sectionId}`)
  const { section, page } = found
  const place = (x: number, y: number) => ({ x: keptInside(x, widget.w, page.width), y: keptInside(y, widget.h, section.height) })
  let at = place(widget.x, widget.y)
  while (section.widgets.some((other) => other.x === at.x && other.y === at.y)) {
    const next = place(at.x + COPY_OFFSET, at.y + COPY_OFFSET)
    // Held at the section's bottom right corner, it sits over the last one there.
    if (next.x === at.x && next.y === at.y) break
    at = next
  }
  const id = newPartId(partKind(widget.type), formPartIds(spec))
  const copy: Widget = { ...structuredClone(widget), id, name: copyName(spec, widget.name), ...at }
  const gone = (field: FieldRef) => fieldColumn(spec, field) === null
  dropShown(copy, gone)
  dropButtonUses(copy, (table) => !spec.schema.tables.some((candidate) => candidate.name === table), gone)
  const keep = (condition: SingleCondition): SingleCondition | null => {
    if (!conditionTables(condition).every((tableId) => spec.schema.tables.some((table) => table.name === tableId))) return null
    let kept: SingleCondition | null = condition
    for (const field of conditionColumns(condition)) {
      if (kept !== null && gone(field)) kept = withoutColumn(kept, field.table, field.column)
    }
    return kept
  }
  copy.show_when = withoutConditions(copy.show_when, keep)
  if (copy.type === "tableInput" || copy.type === "collection") copy.column_looks = looksKeeping(copy.column_looks, keep)
  return { spec: addWidget(spec, sectionId, copy), id }
}

/** Whose columns a Table or a Collection shows: a Table, many-row tables'; a Collection, one-row tables'. A Chart plots either. */
export const rowsShown = (widget: { type: "tableInput" | "collection" }): SchemaTable["rows"] =>
  widget.type === "collection" ? "one" : "many"

/**
 * Which rows a table's columns fill: `one` per quote, or a many-row table's by its index,
 * so a table's inputs and outputs always line up: a numbered index's by the table itself
 * (`numbered:<table>`), lining up with no other; a typed one's by its name and type
 * (`typed:<name>=<type>`); and an index of values' by the params file's column its values
 * come from and its type (`values:<file>/<column>=<type>`), whatever each index is named.
 * One whose values were typed in, as an older form holds them, lines up with no other.
 * Columns can share a grid only when this matches.
 */
export function tableGrain(table: SchemaTable): string {
  if (table.rows === "one") return "one"
  const index = tableIndex(table)
  if (index === null || index.index === "numbered") return `numbered:${table.name}`
  if (index.index === "typed") return `typed:${index.name}=${index.type}`
  const source = index.options_source
  return source === null ? `values:${table.name}` : `values:${source.file}/${source.column}=${index.type}`
}

/**
 * Which rows a Chart's columns fill (`tableGrain`): its first field's table's, else that of
 * the column labelling its rows; null while it has neither. The rest line up with it.
 */
export function chartGrain(schema: FormSchema, widget: ChartWidget): string | null {
  const refs = widget.category === null ? widget.fields : [...widget.fields, widget.category]
  for (const field of refs) {
    const found = fieldColumn({ schema }, field)
    if (found !== null) return tableGrain(found.table)
  }
  return null
}

/** Whether a Chart can plot a column: a number column, other than a numbered index, which numbers the rows, or the quote's option. */
export const plottable = (table: SchemaTable, column: SchemaColumn): boolean =>
  (column.type === "int" || column.type === "float") && column.index !== "numbered" && !isIdentityColumn(table, column)

/**
 * The columns that can label a Chart's rows: those of the many-row tables of its grain,
 * other than a numbered index ("Row number" numbers the rows as it does) and the quote's
 * identity, which the sheets never show, by table.
 */
export function labelColumns(spec: FormSpec, widget: ChartWidget): { table: SchemaTable; columns: SchemaColumn[] }[] {
  const grain = chartGrain(spec.schema, widget)
  if (grain === null || grain === "one") return []
  return spec.schema.tables
    .filter((table) => table.rows === "many" && tableGrain(table) === grain)
    .map((table) => ({ table, columns: sheetColumns(table).filter((column) => column.index !== "numbered") }))
    .filter(({ columns }) => columns.length > 0)
}

/** A component's order: its fields, with a Collection's spacers among them where they sit. */
export function orderItems(widget: FieldsWidget): OrderItem[] {
  const spacers = widget.type === "collection" ? widget.spacers : []
  const items: OrderItem[] = []
  let next = 0
  const spacersUpTo = (before: number) => {
    while (next < spacers.length && spacers[next] <= before) {
      items.push({ kind: "spacer" })
      next += 1
    }
  }
  widget.fields.forEach((field, index) => {
    spacersUpTo(index)
    items.push({ kind: "field", field })
  })
  spacersUpTo(Infinity)
  return items
}

/** Write a component's order back to it, in a draft: its fields, and a Collection's spacers, none while it shows no fields. */
function setOrder(widget: FieldsWidget, items: readonly OrderItem[]): void {
  const fields: FieldRef[] = []
  const spacers: number[] = []
  for (const item of items) {
    if (item.kind === "field") fields.push(item.field)
    else spacers.push(fields.length)
  }
  widget.fields = fields
  if (widget.type === "collection") widget.spacers = fields.length === 0 ? [] : spacers
  // A column the Table or the Collection stops showing loses its look.
  if (widget.type === "tableInput" || widget.type === "collection") {
    widget.column_looks = widget.column_looks.filter((look) => fields.some((field) => field.table === look.table && field.column === look.column))
  }
}

/** The Collection with `id`: only a Collection has spacers. */
function collectionOf(spec: FormSpec, id: string): Extract<Widget, { type: "collection" }> {
  const widget = widgetOf(spec, id)
  if (widget.type !== "collection") throw new Error("Only a Collection has spacers")
  return widget
}

/** Move a field, or a Collection's spacer, from one place in its order (`orderItems`) to another. */
export const moveInOrder = (spec: FormSpec, widgetId: string, from: number, to: number): FormSpec =>
  edit(spec, (draft) => {
    const widget = fieldsWidgetOf(draft, widgetId)
    const items = orderItems(widget)
    const [item] = items.splice(from, 1)
    if (item === undefined) throw new Error(`Nothing is at ${from} in its order`)
    items.splice(to, 0, item)
    setOrder(widget, items)
  })

/**
 * Show the field in the component if it does not, at the end of its order, after any spacer
 * there; or stop showing it if it does, the spacers after it keeping their places among the
 * fields.
 */
export const toggleField = (spec: FormSpec, widgetId: string, field: FieldRef): FormSpec =>
  edit(spec, (draft) => {
    const widget = fieldsWidgetOf(draft, widgetId)
    const items = orderItems(widget)
    const at = items.findIndex((item) => item.kind === "field" && item.field.table === field.table && item.field.column === field.column)
    if (at >= 0) items.splice(at, 1)
    else items.push({ kind: "field", field })
    setOrder(widget, items)
  })

/** Add a spacer to a Collection, after its last field. */
export const addSpacer = (spec: FormSpec, widgetId: string): FormSpec =>
  edit(spec, (draft) => {
    const widget = collectionOf(draft, widgetId)
    widget.spacers.push(widget.fields.length)
  })

/** Remove the spacer at a place in a Collection's order (`orderItems`). */
export const removeSpacer = (spec: FormSpec, widgetId: string, at: number): FormSpec =>
  edit(spec, (draft) => {
    const widget = collectionOf(draft, widgetId)
    const items = orderItems(widget)
    if (items[at]?.kind !== "spacer") throw new Error(`No spacer is at ${at}`)
    items.splice(at, 1)
    setOrder(widget, items)
  })

// ─── Imports and Exports ─────────────────────────────────────────────────

/** Where an Import reads from: a CSV, an Excel workbook or a database. */
export type ImportFormat = ImportWidget["source"]["format"]
/** Where an Export writes to: a CSV, an Excel workbook of a sheet per table or of cells, or a database. */
export type ExportFormat = ExportWidget["target"]["format"]
/** The kinds of file an Export writes, as its Format offers them: a workbook of either layout is Excel. */
export type ExportFileFormat = Exclude<ExportFormat, "excel_cells">
/** The formats each kind of button offers: an Import reads a file or a database, an Export writes a file, a saved quote being in the store's database already. */
export const IMPORT_FORMATS: readonly ImportFormat[] = ["csv", "excel", "sql", "http"]
export const EXPORT_FORMATS: readonly ExportFileFormat[] = ["csv", "excel"]
/** How an Export's Excel workbook is laid out: a sheet per table, or chosen fields in cells. */
export type ExcelLayout = "tables" | "cells"

/** The format an Export's Format shows for its target: either Excel workbook is Excel. */
export const exportFormatShown = (format: ExportFormat): ExportFileFormat => (format === "excel_cells" ? "excel" : format)

/**
 * The furthest down a workbook's sheet an Import's header row can be, as the server's form
 * takes it (`HEADER_ROW_MAX` in `src/haute/_workbench_form.py`).
 */
export const HEADER_ROW_MAX = 100

/** What a new Export of `spec` names its file: the quote's reference, under the form's name for it, and option. */
export const exportFileName = (spec: Pick<FormSpec, "schema">): string => `{${referenceName(spec)}}-{${QUOTE_OPTION}}`

/** Each format's settings as a new Import starts them, in the file's order: a CSV's delimiter found from the file, a workbook's first sheet under its first row, no connection or query. */
export const IMPORT_SOURCES: { readonly [F in ImportFormat]: Readonly<Extract<ImportWidget["source"], { format: F }>> } = {
  csv: { format: "csv", delimiter: "auto" },
  excel: { format: "excel", sheet: "", header_row: 1 },
  sql: { format: "sql", connection: "", query: "", parameters: [] },
  http: { format: "http", connection: "", method: "GET", path: "", parameters: [], rows: "" },
}

/**
 * Each format's settings as a new Export starts them, in the file's order, made afresh: a
 * file named `file_name` (a new Export's by the quote's reference and option,
 * `exportFileName`), headed by names, its values raw, a CSV's split by commas; a workbook of
 * cells holding none; no connection.
 */
const exportTargets = (file_name: string): { [F in ExportFormat]: Extract<ExportWidget["target"], { format: F }> } => ({
  csv: { file_name, headers: "names", values: "raw", format: "csv", delimiter: "comma" },
  excel: { file_name, headers: "names", values: "raw", format: "excel" },
  excel_cells: { format: "excel_cells", file_name, values: "formatted", cells: [], blocks: [] },
})

/** The sheet a workbook's first cell is written to, as Excel names a new workbook's first sheet. */
export const FIRST_CELL_SHEET = "Sheet1"

function importOf(spec: FormSpec, id: string): ImportWidget {
  const widget = widgetOf(spec, id)
  if (widget.type !== "import") throw new Error(`Component ${id} is not an Import`)
  return widget
}

function exportOf(spec: FormSpec, id: string): ExportWidget {
  const widget = widgetOf(spec, id)
  if (widget.type !== "export") throw new Error(`Component ${id} is not an Export`)
  return widget
}

/** An Import reading another format, its settings for it as a new Import's (`IMPORT_SOURCES`), its table and column names kept. */
export const setImportFormat = (spec: FormSpec, id: string, format: ImportFormat): FormSpec =>
  importOf(spec, id).source.format === format
    ? spec
    : edit(spec, (draft) => {
        importOf(draft, id).source = structuredClone(IMPORT_SOURCES[format])
      })

/** The settings a format of an Import has of its own, beside the query and its parameters. */
export type ImportSourcePatch = Partial<Pick<CsvImport, "delimiter"> & Pick<ExcelImport, "sheet" | "header_row"> & Pick<SqlImport, "connection"> & Pick<HttpImport, "method" | "rows">>

const SOURCE_KEYS: Record<ImportFormat, readonly string[]> = {
  csv: ["delimiter"],
  excel: ["sheet", "header_row"],
  sql: ["connection"],
  http: ["connection", "method", "rows"],
}

/** Change the settings of an Import's format: a CSV's delimiter, a workbook's sheet or header row, a database's or an API's connection, an API's method and where its rows are. */
export function updateImportSource(spec: FormSpec, id: string, patch: ImportSourcePatch): FormSpec {
  const { source } = importOf(spec, id)
  const foreign = Object.keys(patch).find((key) => !SOURCE_KEYS[source.format].includes(key))
  if (foreign !== undefined) throw new Error(`An Import from ${source.format} has no ${foreign}`)
  const held: Record<string, unknown> = { ...source }
  if (Object.entries(patch).every(([key, value]) => held[key] === value)) return spec
  return edit(spec, (draft) => {
    Object.assign(importOf(draft, id).source, patch)
  })
}

/** An Import filling another input table, or none: the column names given for the last dropped. */
export const setImportTable = (spec: FormSpec, id: string, table: string | null): FormSpec =>
  importOf(spec, id).table === table
    ? spec
    : edit(spec, (draft) => {
        const widget = importOf(draft, id)
        widget.table = table
        widget.column_names = []
      })

/** How an Import fills a many-row table: its rows replaced, added to, or updated by its keys. */
export const setImportMode = (spec: FormSpec, id: string, mode: ImportWidget["mode"]): FormSpec =>
  importOf(spec, id).mode === mode
    ? spec
    : edit(spec, (draft) => {
        importOf(draft, id).mode = mode
      })

/** The name an Import reads a column of its table from; blank takes it away, the column then read from the column of its own name or label. */
export function setColumnName(spec: FormSpec, id: string, column: string, name: string): FormSpec {
  const named = importOf(spec, id).column_names.find((entry) => entry.column === column)
  const blank = name.trim() === ""
  if (blank ? named === undefined : named?.name === name) return spec
  return edit(spec, (draft) => {
    const widget = importOf(draft, id)
    if (blank) widget.column_names = widget.column_names.filter((entry) => entry.column !== column)
    else if (named !== undefined) widget.column_names = widget.column_names.map((entry) => (entry.column === column ? { column, name } : entry))
    else widget.column_names.push({ column, name })
  })
}

/** A query's quoted text, `'…'` and `"…"`, and its comments, `--` to the line's end and `/* … *\/`, where a `:name` is no parameter. */
const NOT_PARAMETERS = /'(?:[^']|'')*'|"(?:[^"]|"")*"|--[^\n]*|\/\*[\s\S]*?\*\//g

/** A `:name` that is no `::` cast and no part of a word. */
const PARAMETER = /(?<![:\w]):([A-Za-z_]\w*)/g

/** The `:name`s a query holds, in the order it first holds them, once each, outside its quoted text and comments. */
export const queryParameters = (query: string): string[] => [...new Set(Array.from(query.replace(NOT_PARAMETERS, " ").matchAll(PARAMETER), (found) => found[1]))]

function sqlImportOf(spec: FormSpec, id: string): SqlImport {
  const { source } = importOf(spec, id)
  if (source.format !== "sql") throw new Error(`Component ${id} imports from ${source.format}, which has no query`)
  return source
}

/** A path's parameters, each `{name}` it holds, once each in order. */
export const pathParameters = (path: string): string[] => [...new Set(Array.from(path.matchAll(/\{([A-Za-z_][A-Za-z0-9_]*)\}/g), (found) => found[1]))]

/** The parameters an Import's source holds: a query's `:name`s, a path's `{name}`s and, for a POST, every parameter it sends. */
export function heldParameters(source: SqlImport | HttpImport): string[] {
  if (source.format === "sql") return queryParameters(source.query)
  const inPath = pathParameters(source.path)
  return source.method === "POST" ? [...new Set([...inPath, ...source.parameters.map((given) => given.name)])] : inPath
}

function parameterisedOf(spec: FormSpec, id: string): SqlImport | HttpImport {
  const { source } = importOf(spec, id)
  if (source.format !== "sql" && source.format !== "http") throw new Error(`Component ${id} imports from ${source.format}, which takes no parameters`)
  return source
}

function httpImportOf(spec: FormSpec, id: string): HttpImport {
  const { source } = importOf(spec, id)
  if (source.format !== "http") throw new Error(`Component ${id} imports from ${source.format}, which has no path`)
  return source
}

/** An API Import's path, each parameter it no longer holds losing its column, but for a POST, which sends them all. */
export const setImportPath = (spec: FormSpec, id: string, path: string): FormSpec =>
  httpImportOf(spec, id).path === path
    ? spec
    : edit(spec, (draft) => {
        const source = httpImportOf(draft, id)
        source.path = path
        if (source.method === "GET") {
          const held = new Set(pathParameters(path))
          source.parameters = source.parameters.filter((given) => held.has(given.name))
        }
      })

/** The column of a one-row table beside whose cell an Import is also offered, or none. */
export const setImportLookup = (spec: FormSpec, id: string, lookup: FieldRef | null): FormSpec =>
  sameField(importOf(spec, id).lookup, lookup)
    ? spec
    : edit(spec, (draft) => {
        importOf(draft, id).lookup = lookup
      })

const sameField = (a: FieldRef | null, b: FieldRef | null): boolean => (a === null || b === null ? a === b : a.table === b.table && a.column === b.column)

/** An Import's query, each parameter it no longer holds losing its column. */
export const setImportQuery = (spec: FormSpec, id: string, query: string): FormSpec =>
  sqlImportOf(spec, id).query === query
    ? spec
    : edit(spec, (draft) => {
        const source = sqlImportOf(draft, id)
        const held = new Set(queryParameters(query))
        source.query = query
        source.parameters = source.parameters.filter((given) => held.has(given.name))
      })

/** Give a parameter of an Import's query the value of a column, or none. */
export function bindParameter(spec: FormSpec, id: string, name: string, field: FieldRef | null): FormSpec {
  const given = parameterisedOf(spec, id).parameters.find((parameter) => parameter.name === name)
  if (field === null ? given === undefined : given?.table === field.table && given.column === field.column) return spec
  return edit(spec, (draft) => {
    const source = parameterisedOf(draft, id)
    if (field === null) source.parameters = source.parameters.filter((parameter) => parameter.name !== name)
    else if (given !== undefined) source.parameters = source.parameters.map((parameter) => (parameter.name === name ? { name, ...field } : parameter))
    else source.parameters.push({ name, ...field })
  })
}

/**
 * The columns of a table an Import fills: the inputs an underwriter types, a typed index
 * among them, neither the quote's identity, a numbered index nor an index of values, whose
 * values the sheets give, nor an output, nor in quote_details a column the app sets, nor in
 * transaction_details one typed on some entries alone.
 */
export const importColumns = (table: SchemaTable): SchemaColumn[] =>
  ownInputs(table).filter((column) => isTyping(column) && !isManagedDetail(table, column) && typedOn(table, column.name) === null)

/** Whether an Import can fill `table`: one with inputs but `transaction_details`, whose amounts are typed or worked out from the price. */
export const takesImport = (table: SchemaTable): boolean => hasInputs(table) && !isAmounts(table)

/** The columns a query's parameter can be given: a one-row table's inputs. */
export const parameterColumns = (table: SchemaTable): SchemaColumn[] => (table.rows === "one" ? typedInputs(table) : [])

/** Whether an Export's file heads its tables' columns and fills them: a CSV or a workbook of a sheet per table. */
const headsColumns = (target: ExportWidget["target"]): target is CsvExport | ExcelExport => target.format === "csv" || target.format === "excel"

/**
 * An Export writing another format, its settings for it as a new Export's (`exportTargets`),
 * Excel starting a workbook of a sheet per table: its file name kept between files, and its
 * headers and values between a CSV and a workbook of a sheet per table. Choosing Excel for a
 * workbook of cells changes nothing.
 */
export function setExportFormat(spec: FormSpec, id: string, format: ExportFileFormat): FormSpec {
  const { target } = exportOf(spec, id)
  if (exportFormatShown(target.format) === format) return spec
  return edit(spec, (draft) => {
    const next: ExportWidget["target"] = exportTargets(target.file_name)[format]
    if (headsColumns(next) && headsColumns(target)) Object.assign(next, { headers: target.headers, values: target.values })
    exportOf(draft, id).target = next
  })
}

/** How an Export's Excel workbook is laid out. */
export const excelLayout = (target: ExcelExport | ExcelCellsExport): ExcelLayout => (target.format === "excel_cells" ? "cells" : "tables")

/**
 * An Export's Excel workbook laid out the other way, its file name kept and the other
 * layout's settings started afresh, a workbook of cells' values formatted; a workbook of
 * cells exports no tables, so they go.
 */
export function setExcelLayout(spec: FormSpec, id: string, layout: ExcelLayout): FormSpec {
  const { target } = exportOf(spec, id)
  if (target.format !== "excel" && target.format !== "excel_cells") throw new Error(`Component ${id} exports to ${target.format}, not Excel`)
  if (excelLayout(target) === layout) return spec
  return edit(spec, (draft) => {
    const widget = exportOf(draft, id)
    widget.target = exportTargets(target.file_name)[layout === "cells" ? "excel_cells" : "excel"]
    if (layout === "cells") widget.tables = []
  })
}

/** The settings a format of an Export has of its own, beside the names of the tables it writes to and the cells it writes. */
export type ExportTargetPatch = Partial<Pick<CsvExport, "file_name" | "headers" | "values" | "delimiter">>

const TARGET_KEYS: Record<ExportFormat, readonly string[]> = {
  csv: ["file_name", "headers", "values", "delimiter"],
  excel: ["file_name", "headers", "values"],
  excel_cells: ["file_name", "values"],
}

/** Change the settings of an Export's format: a file's name, headers and values, a CSV's delimiter. */
export function updateExportTarget(spec: FormSpec, id: string, patch: ExportTargetPatch): FormSpec {
  const { target } = exportOf(spec, id)
  const foreign = Object.keys(patch).find((key) => !TARGET_KEYS[target.format].includes(key))
  if (foreign !== undefined) throw new Error(`An Export to ${target.format} has no ${foreign}`)
  const held: Record<string, unknown> = { ...target }
  if (Object.entries(patch).every(([key, value]) => held[key] === value)) return spec
  return edit(spec, (draft) => {
    Object.assign(exportOf(draft, id).target, patch)
  })
}

/** Export a table, after those it exports, or stop exporting it. */
export const toggleExportTable = (spec: FormSpec, id: string, table: string): FormSpec =>
  edit(spec, (draft) => {
    const widget = exportOf(draft, id)
    if (!widget.tables.includes(table)) {
      widget.tables.push(table)
      return
    }
    widget.tables = widget.tables.filter((exported) => exported !== table)
  })

/** The `{name}`s a file name holds, in order. */
export const fileNameTokens = (fileName: string): string[] => Array.from(fileName.matchAll(/\{([^{}]*)\}/g), (found) => found[1])

function cellsExportOf(spec: FormSpec, id: string): ExcelCellsExport {
  const { target } = exportOf(spec, id)
  if (target.format !== "excel_cells") throw new Error(`Component ${id} exports to ${target.format}, which writes no cells`)
  return target
}

/** The cells an Export's workbook of cells writes, in order. */
export const exportCellsOf = (spec: FormSpec, id: string): ExportCell[] => cellsExportOf(spec, id).cells

/** The columns an Export's cell can be given: a one-row table's, as a sheet shows them (as a Collection's fields are offered). */
export const cellColumns = (table: SchemaTable): SchemaColumn[] => (table.rows === "one" ? sheetColumns(table) : [])

/** The last column of a sheet, XFD, by number, and its last row, as the server's `cell_address` holds them. */
export const LAST_CELL_COLUMN = 16_384
export const LAST_CELL_ROW = 1_048_576
/** An address as Excel writes one: a column's letters in capitals, then a row without leading zeros. */
const CELL_ADDRESS = /^([A-Z]{1,3})([1-9][0-9]{0,6})$/

/** An address's column, by number from 1, and its row; null for one that is not a cell of a sheet (the server's `cell_address`). */
export function cellAddress(address: string): { column: number; row: number } | null {
  const found = CELL_ADDRESS.exec(address)
  if (found === null) return null
  const column = [...found[1]].reduce((number, letter) => number * 26 + letter.charCodeAt(0) - 64, 0)
  const row = Number(found[2])
  return column <= LAST_CELL_COLUMN && row <= LAST_CELL_ROW ? { column, row } : null
}

/** A column's letters from its number from 1: 1 is A, 27 is AA, `LAST_CELL_COLUMN` is XFD. */
function columnLetters(column: number): string {
  let letters = ""
  for (let left = column; left > 0; left = Math.floor((left - 1) / 26)) letters = String.fromCharCode(65 + ((left - 1) % 26)) + letters
  return letters
}

/** The four cells next to a cell a label can be put in. */
export type LabelPosition = "above" | "under" | "left" | "right"
export const LABEL_POSITIONS: ReadonlyArray<{ value: LabelPosition; label: string }> = [
  { value: "above", label: "Above" },
  { value: "under", label: "Under" },
  { value: "left", label: "Left" },
  { value: "right", label: "Right" },
]
const LABEL_STEPS: Record<LabelPosition, { column: number; row: number }> = {
  above: { column: 0, row: -1 },
  under: { column: 0, row: 1 },
  left: { column: -1, row: 0 },
  right: { column: 1, row: 0 },
}

/** The address of the cell `position` of `address`; null past the sheet's edge, or when `address` is not a cell. */
export function labelAddress(address: string, position: LabelPosition): string | null {
  const found = cellAddress(address)
  if (found === null) return null
  const column = found.column + LABEL_STEPS[position].column
  const row = found.row + LABEL_STEPS[position].row
  if (column < 1 || column > LAST_CELL_COLUMN || row < 1 || row > LAST_CELL_ROW) return null
  return `${columnLetters(column)}${row}`
}

/** Where a cell's label is: "none" while it has none, the position of the cell next to it that holds it, or null for anywhere else. */
export function labelPosition(cell: Pick<ExportCell, "cell" | "label_cell">): LabelPosition | "none" | null {
  if (cell.label_cell.trim() === "") return "none"
  return LABEL_POSITIONS.find((position) => labelAddress(cell.cell, position.value) === cell.label_cell)?.value ?? null
}

/** The address of the cell under `address`; null when `address` is not a cell or is on the last row. */
export function nextCellAddress(address: string): string | null {
  const found = cellAddress(address)
  if (found === null || found.row === LAST_CELL_ROW) return null
  return `${address.replace(/[0-9]+$/, "")}${found.row + 1}`
}

/** The longest name Excel gives a sheet, and the characters it refuses in one, as the server's `sheet_name_problem` holds them. */
export const SHEET_NAME_LIMIT = 31
const SHEET_NAME_REFUSED = "[]:*?/\\"

/** Why Excel refuses `name` for a sheet, said of it, or null for a name it takes (the server's `sheet_name_problem`); a blank name is a problem of its own. */
export function sheetNameProblem(name: string): string | null {
  // Counted as the server counts it, by code point.
  if ([...name].length > SHEET_NAME_LIMIT) return `is longer than ${SHEET_NAME_LIMIT} characters`
  const refused = [...name].find((char) => SHEET_NAME_REFUSED.includes(char))
  if (refused !== undefined) return `holds ${refused}`
  if (name.startsWith("'") || name.endsWith("'")) return "starts or ends with '"
  if (name.toLowerCase() === "history") return "is a name Excel keeps for itself"
  return null
}

/**
 * Add a cell writing a column to an Export's workbook of cells: on the last cell's sheet, in
 * the cell under the last cell's (`A1` while that is no cell, or on the last row), its label
 * under the last cell's label (none while that cell has none, or its label's address is no
 * cell or on the last row), or the first on `Sheet1` at `A1` with no label.
 */
export function addExportCell(spec: FormSpec, id: string, field: FieldRef): FormSpec {
  const last = cellsExportOf(spec, id).cells.at(-1)
  const sheet = last?.sheet ?? FIRST_CELL_SHEET
  const cell = (last === undefined ? null : nextCellAddress(last.cell)) ?? "A1"
  const label_cell = (last === undefined ? null : nextCellAddress(last.label_cell)) ?? ""
  return edit(spec, (draft) => {
    cellsExportOf(draft, id).cells.push({ table: field.table, column: field.column, sheet, cell, label_cell, label: "", empty_text: "", true_false: null })
  })
}

function cellAt(target: ExcelCellsExport, id: string, index: number): ExportCell {
  const cell = target.cells[index]
  if (cell === undefined) throw new Error(`Component ${id} has no cell ${index}`)
  return cell
}

/** The column an Export's cell writes; its label and its empty text taken away, as they were the last column's, and its True/False text while the new one is not True/false. */
export function setExportCellColumn(spec: FormSpec, id: string, index: number, field: FieldRef): FormSpec {
  const cell = cellAt(cellsExportOf(spec, id), id, index)
  if (cell.table === field.table && cell.column === field.column) return spec
  const keepsText = fieldColumn(spec, field)?.column.type === "bool"
  return edit(spec, (draft) => {
    Object.assign(cellAt(cellsExportOf(draft, id), id, index), { table: field.table, column: field.column, label: "", empty_text: "", ...(keepsText ? {} : { true_false: null }) })
  })
}

/** What a True/false column is written as in place of TRUE and FALSE, by name: Excel's own (null), X / blank, blank / X, or Yes / No. */
export const TRUE_FALSE_PRESETS: ReadonlyArray<{ value: string; label: string; text: TrueFalseText | null }> = [
  { value: "excel", label: "TRUE / FALSE", text: null },
  { value: "x", label: "X / blank", text: { true: "X", false: "" } },
  { value: "blank_x", label: "blank / X", text: { true: "", false: "X" } },
  { value: "yes_no", label: "Yes / No", text: { true: "Yes", false: "No" } },
]

const sameTrueFalse = (a: TrueFalseText | null, b: TrueFalseText | null): boolean => (a === null || b === null ? a === b : a.true === b.true && a.false === b.false)

/** The preset a True/False text is, by its `value`; null for a text of its own. */
export function trueFalsePreset(text: TrueFalseText | null): string | null {
  return TRUE_FALSE_PRESETS.find((preset) => sameTrueFalse(preset.text, text))?.value ?? null
}

/** The text an Export's cell writes for a True/false column, null for TRUE and FALSE; the form as given while it holds that text. */
export function setExportCellTrueFalse(spec: FormSpec, id: string, index: number, text: TrueFalseText | null): FormSpec {
  if (sameTrueFalse(cellAt(cellsExportOf(spec, id), id, index).true_false, text)) return spec
  return edit(spec, (draft) => {
    cellAt(cellsExportOf(draft, id), id, index).true_false = text === null ? null : { ...text }
  })
}

/** The sheet an Export's cell is on, its address, its label's address, its label or its empty text, as typed; a blank label is its column's name and a blank empty text none. */
export function updateExportCell(spec: FormSpec, id: string, index: number, patch: Partial<Pick<ExportCell, "sheet" | "cell" | "label_cell" | "label" | "empty_text">>): FormSpec {
  const cell = cellAt(cellsExportOf(spec, id), id, index)
  const keys = Object.keys(patch) as Array<keyof typeof patch>
  if (keys.every((key) => patch[key] === undefined || patch[key] === cell[key])) return spec
  return edit(spec, (draft) => {
    Object.assign(cellAt(cellsExportOf(draft, id), id, index), patch)
  })
}

/**
 * Things written to sheets, each sheet's together: the sheets in the order they are first
 * named, a name matched whatever its case (as Excel matches it), each sheet's in their order.
 * The order an Export's cells are shown in and written in by the panel; it leaves the
 * workbook as it was, its sheets made in the same order and each sheet's cells in theirs.
 */
export function cellsBySheet<T extends { sheet: string }>(cells: readonly T[]): T[] {
  const sheets = new Map<string, number>()
  for (const cell of cells) if (!sheets.has(cell.sheet.toLowerCase())) sheets.set(cell.sheet.toLowerCase(), sheets.size)
  const place = (cell: T) => sheets.get(cell.sheet.toLowerCase()) ?? 0
  return cells.map((cell, index) => ({ cell, index })).sort((a, b) => place(a.cell) - place(b.cell) || a.index - b.index).map(({ cell }) => cell)
}

/** The sheets an Export's cells name, in the order first named, each as first spelled. */
export function cellSheets(cells: readonly ExportCell[]): string[] {
  const sheets = new Map<string, string>()
  for (const cell of cells) if (!sheets.has(cell.sheet.toLowerCase())) sheets.set(cell.sheet.toLowerCase(), cell.sheet)
  return [...sheets.values()]
}

/**
 * The form with an Export's cells each sheet's together (`cellsBySheet`), each cell, and each
 * table written to one of their sheets, under the spelling the cells first name that sheet
 * by, as Excel holds two spellings as one sheet; the form as given while they are.
 */
export function groupExportCells(spec: FormSpec, id: string): FormSpec {
  const { cells, blocks } = cellsExportOf(spec, id)
  const spelled = new Map(cellSheets(cells).map((sheet) => [sheet.toLowerCase(), sheet]))
  const as = (sheet: string) => spelled.get(sheet.toLowerCase()) ?? sheet
  const grouped = cellsBySheet(cells)
  if (grouped.every((cell, index) => cell === cells[index] && cell.sheet === as(cell.sheet)) && blocks.every((block) => block.sheet === as(block.sheet))) return spec
  return edit(spec, (draft) => {
    const target = cellsExportOf(draft, id)
    target.cells = cellsBySheet(target.cells)
    for (const written of [...target.cells, ...target.blocks]) written.sheet = as(written.sheet)
  })
}

/**
 * Put the cell at `from` of an Export's cells, each sheet's together, at `to` of them on
 * `sheet`, as its cells spell it, the cells written each sheet's together
 * (`groupExportCells`); the form as given while it stays where it is.
 */
export function placeExportCell(spec: FormSpec, id: string, from: number, to: number, sheet: string): FormSpec {
  const grouped = groupExportCells(spec, id)
  const cell = cellAt(cellsExportOf(grouped, id), id, from)
  if (from === to && cell.sheet.toLowerCase() === sheet.toLowerCase()) return spec
  // The sheet as its cells spell it, while it has any.
  const spelled = cellSheets(cellsExportOf(grouped, id).cells).find((held) => held.toLowerCase() === sheet.toLowerCase()) ?? sheet
  return edit(grouped, (draft) => {
    const target = cellsExportOf(draft, id)
    const [moved] = target.cells.splice(from, 1)
    moved.sheet = spelled
    target.cells.splice(to, 0, moved)
    target.cells = cellsBySheet(target.cells)
  })
}

/**
 * Add a cell writing a column to `sheet` of an Export's workbook of cells, the cells written
 * each sheet's together: under the sheet's last cell, in the cell under that cell's (`A1`
 * while that is no cell, or on the last row), its label under that cell's label (none while
 * it has none, or its label's address is no cell or on the last row), or at `A1` with no
 * label on a sheet holding none, after every other cell.
 */
export function addExportCellTo(spec: FormSpec, id: string, sheet: string, field: FieldRef): FormSpec {
  const grouped = groupExportCells(spec, id)
  const cells = cellsExportOf(grouped, id).cells
  let last = -1
  cells.forEach((cell, index) => {
    if (cell.sheet.toLowerCase() === sheet.toLowerCase()) last = index
  })
  const above = last === -1 ? undefined : cells[last]
  const added: ExportCell = {
    table: field.table,
    column: field.column,
    sheet: above?.sheet ?? sheet,
    cell: (above === undefined ? null : nextCellAddress(above.cell)) ?? "A1",
    label_cell: (above === undefined ? null : nextCellAddress(above.label_cell)) ?? "",
    label: "",
    empty_text: "",
    true_false: null,
  }
  return edit(grouped, (draft) => {
    cellsExportOf(draft, id).cells.splice(last === -1 ? cells.length : last + 1, 0, added)
  })
}

/**
 * Give `sheet` of an Export's workbook of cells, whatever its case, a new name: on each of its
 * cells and each table written to it, so the workbook still makes one sheet of them; the form
 * as given while nothing changes.
 */
export function renameExportSheet(spec: FormSpec, id: string, sheet: string, name: string): FormSpec {
  const target = cellsExportOf(spec, id)
  const on = (held: { sheet: string }) => held.sheet.toLowerCase() === sheet.toLowerCase() && held.sheet !== name
  if (!target.cells.some(on) && !target.blocks.some(on)) return spec
  return edit(spec, (draft) => {
    const held = cellsExportOf(draft, id)
    for (const written of [...held.cells, ...held.blocks]) if (written.sheet.toLowerCase() === sheet.toLowerCase()) written.sheet = name
  })
}

/** Take a cell out of an Export's workbook of cells. */
export function removeExportCell(spec: FormSpec, id: string, index: number): FormSpec {
  cellAt(cellsExportOf(spec, id), id, index)
  return edit(spec, (draft) => {
    cellsExportOf(draft, id).cells.splice(index, 1)
  })
}

/** What heads a block's columns: their labels, their names, or nothing, its rows starting at its top-left cell. */
export type ExportHeader = ExportBlock["header"]

/** Add a block of a table to an Export's workbook of cells: no columns yet, nor any texts of theirs, headed by their labels, at `A1` of a sheet named by the table. */
export const addExportBlock = (spec: FormSpec, id: string, table: string): FormSpec =>
  edit(spec, (draft) => {
    cellsExportOf(draft, id).blocks.push({ table, columns: [], sheet: table, cell: "A1", header: "labels", true_false: null, column_texts: [] })
  })

function blockAt(target: ExcelCellsExport, id: string, index: number): ExportBlock {
  const block = target.blocks[index]
  if (block === undefined) throw new Error(`Component ${id} has no block ${index}`)
  return block
}

/** The sheet an Export's block is on, the address of its top-left cell as typed, or its header. */
export function updateExportBlock(spec: FormSpec, id: string, index: number, patch: Partial<Pick<ExportBlock, "sheet" | "cell" | "header">>): FormSpec {
  const block = blockAt(cellsExportOf(spec, id), id, index)
  const keys = Object.keys(patch) as Array<keyof typeof patch>
  if (keys.every((key) => patch[key] === undefined || patch[key] === block[key])) return spec
  return edit(spec, (draft) => {
    Object.assign(blockAt(cellsExportOf(draft, id), id, index), patch)
  })
}

/** The text an Export's block writes for each of its True/false columns, null for TRUE and FALSE; the form as given while it holds that text. */
export function setExportBlockTrueFalse(spec: FormSpec, id: string, index: number, text: TrueFalseText | null): FormSpec {
  if (sameTrueFalse(blockAt(cellsExportOf(spec, id), id, index).true_false, text)) return spec
  return edit(spec, (draft) => {
    blockAt(cellsExportOf(draft, id), id, index).true_false = text === null ? null : { ...text }
  })
}

/** Take a block out of an Export's workbook of cells. */
export function removeExportBlock(spec: FormSpec, id: string, index: number): FormSpec {
  blockAt(cellsExportOf(spec, id), id, index)
  return edit(spec, (draft) => {
    cellsExportOf(draft, id).blocks.splice(index, 1)
  })
}

/** Add a column of its table to a block, after its last; the form as given while it holds it. */
export function addBlockColumn(spec: FormSpec, id: string, index: number, column: string): FormSpec {
  if (blockAt(cellsExportOf(spec, id), id, index).columns.includes(column)) return spec
  return edit(spec, (draft) => {
    blockAt(cellsExportOf(draft, id), id, index).columns.push(column)
  })
}

/** Move a block's column from one place in its order to another. */
export function moveBlockColumn(spec: FormSpec, id: string, index: number, from: number, to: number): FormSpec {
  const { columns } = blockAt(cellsExportOf(spec, id), id, index)
  if (columns[from] === undefined) throw new Error(`Block ${index} of ${id} has no column ${from}`)
  if (from === to) return spec
  return edit(spec, (draft) => {
    const held = blockAt(cellsExportOf(draft, id), id, index).columns
    const [column] = held.splice(from, 1)
    held.splice(to, 0, column)
  })
}

/** Take the column at `place` out of a block, and its texts with it, as a block holds texts only for its columns. */
export function removeBlockColumn(spec: FormSpec, id: string, index: number, place: number): FormSpec {
  if (blockAt(cellsExportOf(spec, id), id, index).columns[place] === undefined) throw new Error(`Block ${index} of ${id} has no column ${place}`)
  return edit(spec, (draft) => {
    const block = blockAt(cellsExportOf(draft, id), id, index)
    block.columns.splice(place, 1)
    block.column_texts = block.column_texts.filter((texts) => block.columns.includes(texts.column))
  })
}

/** A block's column's own texts, its header label and its empty text, without its name. */
export type BlockColumnText = Omit<ExportColumnText, "column">

/** The texts of its own a block's column has: its label and its empty text, each blank while it has none. */
export function blockColumnText(block: ExportBlock, column: string): BlockColumnText {
  const held = block.column_texts.find((texts) => texts.column === column)
  return { label: held?.label ?? "", empty_text: held?.empty_text ?? "" }
}

/**
 * A block's column, one it holds, given the label that heads it or its empty text, as typed,
 * over those it has; its entry taken away once both are blank, as the server refuses one
 * that says nothing (`_check_column_texts`), and a new one put after the others. The form
 * as given while nothing changes.
 */
export function setBlockColumnText(spec: FormSpec, id: string, index: number, column: string, patch: Partial<BlockColumnText>): FormSpec {
  const block = blockAt(cellsExportOf(spec, id), id, index)
  if (!block.columns.includes(column)) throw new Error(`Block ${index} of ${id} does not write ${column}`)
  const was = blockColumnText(block, column)
  const next = { ...was, ...patch }
  if (next.label === was.label && next.empty_text === was.empty_text) return spec
  return edit(spec, (draft) => {
    const held = blockAt(cellsExportOf(draft, id), id, index).column_texts
    const at = held.findIndex((texts) => texts.column === column)
    if (next.label.trim() === "" && next.empty_text.trim() === "") {
      if (at >= 0) held.splice(at, 1)
    } else if (at >= 0) held[at] = { column, ...next }
    else held.push({ column, ...next })
  })
}

// ─── The sample ──────────────────────────────────────────────────────────

/** A value typed into the sample: text, or a tick. The server types it by its column. */
export type SampleValue = string | boolean
/** A row of the sample, keyed by column name. */
export type SampleRow = Record<string, SampleValue>

/** `rows` with one cell set, padded with empty rows up to it. */
export function withCell(rows: readonly SampleRow[], row: number, columnId: string, value: SampleValue): SampleRow[] {
  const next = [...rows, ...Array.from({ length: Math.max(0, row + 1 - rows.length) }, (): SampleRow => ({}))]
  next[row] = { ...next[row], [columnId]: value }
  return next
}

/**
 * The tables of `values`, a quote's rows, that typing `value` in a cell changes, as it leaves
 * them. The cell's own; and, as a cancellation's **Cancelled from inception** is ticked or
 * unticked, those of what that does once, each changeable after but the date while it is ticked:
 * the effective date is the inception's, the fees are refunded and the cancellation's own are
 * emptied, or the date is left to be typed, the fees kept and its own back at their defaults.
 */
export function withTyped(schema: FormSchema, values: Readonly<Record<string, readonly SampleRow[]>>, tableId: string, row: number, columnId: string, value: SampleValue): Record<string, SampleRow[]> {
  const rows = withCell(values[tableId] ?? [], row, columnId, value)
  const inception = tableId === TRANSACTION_NAME && columnId === ENTRY_DETAILS.cancelled_from_inception
  const ticked = value === true
  if (!inception || ticked === (values[tableId]?.[row]?.[columnId] === true)) return { [tableId]: rows }
  const [typed, ...rest] = rows
  const table = schema.tables.find(isAmounts)
  const own = table?.inputs.filter((column) => column.charge?.on.includes("cancellation")) ?? []
  const fees = own.map((column) => [column.name, ticked ? "" : (startingValue(table as SchemaTable, column, "cancellation") ?? "")])
  const from = ticked ? (values[QUOTE_DETAILS_NAME]?.[0]?.[QUOTE_DETAILS.inception_date] ?? "") : ""
  return { [tableId]: [{ ...typed, ...Object.fromEntries(fees), [ENTRY_DETAILS.effective_date]: from, [REFUND_FEES]: ticked }, ...rest] }
}

/** The sample with one cell of a table's row typed, empty rows added up to it (`withTyped`). */
export const withSampleCell = (spec: FormSpec, tableId: string, row: number, columnId: string, value: SampleValue): FormSpec =>
  edit(spec, (draft) => {
    Object.assign(draft.sample, withTyped(draft.schema, draft.sample, tableId, row, columnId, value))
  })

/**
 * The sample with several tables' rows replaced, as one edit: a grid adds and deletes a row
 * in every table it shows at once.
 */
export const withSampleRows = (spec: FormSpec, rowsByTable: Record<string, SampleRow[]>): FormSpec =>
  edit(spec, (draft) => {
    for (const [tableId, rows] of Object.entries(rowsByTable)) draft.sample[tableId] = rows
  })

/**
 * Whether the sample holds a new quote's values and nothing else (`newQuoteValues`): a row
 * left empty in a grid shows, so it counts, and so does a version it changes.
 */
export const isNewQuoteSample = (spec: FormSpec): boolean => spec.previous === null && canonicalJson(spec.sample) === canonicalJson(newQuoteValues(spec.schema))

/**
 * The sample started again as a new quote, its one-row tables' defaults alone and changing no
 * version, as Preview's Reset makes it; the form itself while the sample is one already.
 */
export const newQuoteSample = (spec: FormSpec): FormSpec =>
  isNewQuoteSample(spec) ? spec : { ...spec, sample: structuredClone(newQuoteValues(spec.schema)) as Record<string, SampleRow[]>, previous: null }

/** `rows` with empty rows added to make `length`. */
export const padRows = (rows: readonly SampleRow[], length: number): SampleRow[] => [
  ...rows,
  ...Array.from({ length: Math.max(0, length - rows.length) }, (): SampleRow => ({})),
]

/** How many of `rows` there are up to the last with a value typed in any column. */
const typedRows = (rows: readonly SampleRow[]): number => rows.reduce((last, row, index) => (Object.values(row).some(filled) ? index + 1 : last), 0)

/**
 * Set the rows a Table's grid starts with, and start its grid in the sample again at them,
 * so the change shows while building: the input tables it shows keep their rows up to the
 * last with a value typed in any of them, empty rows making up the rest of its rows; with
 * nothing typed they hold no rows, so the grid shows its start. No value typed is dropped.
 */
export const setTableRows = (spec: FormSpec, widgetId: string, rows: number): FormSpec => {
  const next = updateWidget(spec, widgetId, { rows })
  const tables = gridInputTables(shownFields(next.schema, widgetOf(next, widgetId))).map((table) => table.name)
  const kept = Math.max(0, ...tables.map((id) => typedRows(next.sample[id] ?? [])))
  return edit(next, (draft) => {
    for (const id of tables) {
      if (kept === 0) delete draft.sample[id]
      else draft.sample[id] = padRows((draft.sample[id] ?? []).slice(0, kept), Math.max(kept, rows))
    }
  })
}

const bases = new WeakMap<FormSpec, string>()

/**
 * What pricing the sample depends on, as one string to compare (`basisOf`): the schema,
 * the columns the sheets hide as the sample sets them, the sample, and the version it changes. A sheet laid out
 * differently prices the same, while a condition that hides or shows a column does not.
 */
export function pricingBasis(spec: FormSpec): string {
  let basis = bases.get(spec)
  if (basis === undefined) {
    basis = `${basisOf(spec, spec.sample)}|${canonicalJson(spec.previous)}`
    bases.set(spec, basis)
  }
  return basis
}

/** What a pricing gave: the values it priced, as the server typed them, and its output tables by name. */
interface Priced {
  readonly sample: Readonly<Record<string, unknown>>
  readonly tables: Readonly<Record<string, PricedRows>>
}

/**
 * Each many-row table of `outputs` (the tables whose outputs are shown) lined up with a
 * grid's `count` rows by index, never by place: a table whose inputs the grid shows through
 * its own typed rows, each answer row taken by its index's value; any other through the
 * first of `inputs` (the many-row input tables shown, in order) whose index lines up with
 * its own (`tableGrain`) and which has a record on that display row, the two indexes perhaps named apart. On each grid row, the answer
 * row `pricedRows` finds for it, the input table read as the quote reads it (`quoted`), so
 * its filled rows are the typed rows the pricing answers with. A table no input table lines
 * up with is left out, and every one while there is no price.
 */
export function linedUpOutputs(
  inputs: readonly SchemaTable[],
  outputs: readonly SchemaTable[],
  held: RowsByTable,
  count: number,
  price: Priced | null,
  quoted: FormSchema,
  rowOrder?: ReadonlyMap<string, readonly (number | undefined)[]>,
): Map<string, (Record<string, unknown> | undefined)[]> {
  const lined = new Map<string, (Record<string, unknown> | undefined)[]>()
  if (price === null) return lined
  for (const output of outputs) {
    if (lined.has(output.name)) continue
    const own = inputs.find((table) => table.name === output.name)
    const candidates = own === undefined ? inputs.filter((table) => tableGrain(table) === tableGrain(output)) : [own]
    const result: (Record<string, unknown> | undefined)[] = Array.from({ length: count })
    const assigned = new Set<number>()
    for (const input of candidates) {
      const read = quoted.tables.find((table) => table.name === input.name)
      if (read === undefined) continue
      const typed = price.sample[input.name]
      const grid = Array.from({ length: Math.max(count, held[input.name]?.length ?? 0) }, (_, row) => held[input.name]?.[row])
      const [typedIndex, answerIndex] = [tableIndex(read), tableIndex(output)]
      const keys = typedIndex === null || answerIndex === null ? null : { typed: typedIndex.name, answer: answerIndex.name }
      const matched = pricedRows(read, keys, grid, Array.isArray(typed) ? (typed as PricedRows) : [], price.tables[output.name] ?? [])
      const order = rowOrder?.get(input.name)
      for (let row = 0; row < count; row++) {
        const source = order === undefined ? row : order[row]
        if (source === undefined || assigned.has(row)) continue
        result[row] = matched[source]
        assigned.add(row)
      }
      lined.set(output.name, result)
    }
  }
  return lined
}

/** A row's value under `name`, there and not null: a value an index can match by. */
const keyedBy = (row: Record<string, unknown> | undefined, name: string): boolean => row?.[name] !== undefined && row[name] !== null

/**
 * Tables whose outputs are shown without an input table, lined up with the first one's
 * answer: its rows as pricing gave them, and each other table whose index lines up with the
 * first's (`tableGrain`) its row whose index holds the same value, as text, each index under
 * its own name (an input table's carried in its answer); none for a table that does not line
 * up, as a Chart and a Table of output columns alone show them. Nothing while there is no
 * price.
 */
export function answeredOutputs(
  outputs: readonly SchemaTable[],
  price: Priced | null,
): Map<string, (Record<string, unknown> | undefined)[]> {
  const lined = new Map<string, (Record<string, unknown> | undefined)[]>()
  const [first] = outputs
  if (first === undefined || price === null) return lined
  const answer = price.tables[first.name] ?? []
  const key = tableIndex(first)?.name
  for (const table of outputs) {
    if (lined.has(table.name)) continue
    const own = price.tables[table.name] ?? []
    const name = tableIndex(table)?.name
    const matched = (row: Record<string, unknown>) =>
      key === undefined || name === undefined || tableGrain(table) !== tableGrain(first)
        ? undefined
        : own.find((candidate) => keyedBy(row, key) && keyedBy(candidate, name) && String(candidate[name]) === String(row[key]))
    lined.set(table.name, table.name === first.name ? [...answer] : answer.map(matched))
  }
  return lined
}

/** Whether a column takes a Text Box's text: a Text input of a one-row table, not one the underwriter app sets. */
export const takesText = (table: SchemaTable, column: SchemaColumn): boolean =>
  table.rows === "one" &&
  column.type === "str" &&
  !isOutputColumn(table, column) &&
  !isManagedDetail(table, column)

/** The columns a Text Box can be given, by table: each one-row table's Text inputs as a sheet shows them (`takesText`). */
export const textBoxColumns = (schema: FormSchema): { table: SchemaTable; columns: SchemaColumn[] }[] =>
  schema.tables.flatMap((table) => {
    const columns = sheetColumns(table).filter((column) => takesText(table, column))
    return columns.length === 0 ? [] : [{ table, columns }]
  })

/** A Text Box given its column, or none; the form as given while it holds that one already. */
export function setTextBoxField(spec: FormSpec, id: string, field: FieldRef | null): FormSpec {
  const found = findWidget(spec, id)
  if (found === null) throw new Error(`No component ${id}`)
  if (found.widget.type !== "textBox") throw new Error("Only a Text Box takes one column of its own")
  const held = found.widget.fields[0] ?? null
  if (held?.table === field?.table && held?.column === field?.column) return spec
  return edit(spec, (draft) => {
    const widget = findWidget(draft, id)!.widget as TextBoxWidget
    widget.fields = field === null ? [] : [{ table: field.table, column: field.column }]
  })
}

/** What stops a component showing what it should, by the component it is about. */
export interface WidgetProblem {
  widgetId: string
  message: string
}

const KIND_NAMES: Record<WidgetType, string> = {
  tableInput: "Table",
  collection: "Collection",
  chart: "Chart",
  heading: "Heading",
  textBox: "Text Box",
  import: "Import",
  export: "Export",
}

/** "A" or "An", as a kind of component's name takes it. */
const kindArticle = (type: WidgetType): string => (/^[AEIOU]/.test(KIND_NAMES[type]) ? "An" : "A")

/** `Table "Layers"`, a Heading by its text, `Heading "Cover"`, a button by its label, `Import "Schedule"`, or `A Table` and `An Import` while it has none. */
export const widgetName = (widget: Widget): string => {
  const name =
    widget.type === "heading" ? widget.text.trim() : widget.type === "textBox" ? (widget.fields[0]?.column ?? "") : isButton(widget) ? widget.label.trim() : widget.title
  return name ? `${KIND_NAMES[widget.type]} "${name}"` : `${kindArticle(widget.type)} ${KIND_NAMES[widget.type]}`
}

/**
 * What stops a component showing what it should: no fields, a column no longer in the
 * schema, a table of the other kind (as when a table is switched between one row and
 * many after its columns were chosen), tables whose rows do not line up, or what stops
 * a Chart plotting what it should (`chartProblems`); a Heading's blank text; a button's
 * blank label and what stops an Import or an Export doing what its settings say
 * (`importProblems`, `exportProblems`); and what stops its conditions doing what they say
 * (`conditionProblems`).
 */
export function widgetProblems(spec: FormSpec): WidgetProblem[] {
  const problems: WidgetProblem[] = []
  const never = neverShown(spec)
  for (const widget of allWidgets(spec)) {
    const name = widgetName(widget)
    const problem = (message: string) => problems.push({ widgetId: widget.id, message: `${name} ${message}` })
    if (widget.type === "heading") {
      if (widget.text.trim() === "") problem("has no text")
    } else if (widget.type === "textBox") {
      const field = widget.fields[0]
      const found = field === undefined ? null : fieldColumn(spec, field)
      if (field === undefined) problem("has no field")
      else if (found === null) problem("shows a column that is no longer in the schema")
      else if (!takesText(found.table, found.column)) problem("shows a column that is not a Text input of a one-row table")
    } else if (isButton(widget)) {
      if (widget.label.trim() === "") problem("has no label")
      for (const message of widget.type === "import" ? importProblems(spec, widget) : exportProblems(spec, widget)) problem(message)
    } else {
      if (widget.fields.length === 0) problem("shows no fields")
      const found = widget.fields.map((field) => fieldColumn(spec, field))
      if (found.includes(null)) problem("shows a column that is no longer in the schema")
      if (widget.type === "chart") {
        for (const message of chartProblems(spec, widget)) problem(message)
      } else {
        const rows = rowsShown(widget)
        if (found.some((shown) => shown !== null && shown.table.rows !== rows)) {
          problem(rows === "many" ? "shows a one-row table; a Collection shows those" : "shows a many-row table; a Table shows those")
        }
        const grains = new Set(found.flatMap((shown) => (shown !== null && shown.table.rows === rows ? [tableGrain(shown.table)] : [])))
        // A Table's many-row input tables sit side by side row by row, so tables whose index
        // gives a row for each value must each give the same values, in the same order.
        const given = new Set(
          found.flatMap((shown) =>
            widget.type === "tableInput" &&
            shown !== null &&
            !isOutputColumn(shown.table, shown.column) &&
            shown.table.rows === "many" &&
            shown.column.index !== "numbered"
              ? [JSON.stringify(valuesIndex(shown.table)?.options ?? null)]
              : [],
          ),
        )
        if (grains.size > 1 || given.size > 1) problem("shows tables whose rows do not line up")
      }
    }
    for (const message of conditionProblems(spec, widget, never, takesNothingTyped(spec, widget))) problem(message)
    if (widget.type !== "tableInput" && widget.type !== "collection") continue
    for (const field of widget.fields) {
      const holder = { id: fieldKey(widget.id, field.table, field.column), show_when: fieldShowWhen(widget, field) }
      const label = columnLabel(fieldColumn(spec, field)?.column)
      for (const message of conditionProblems(spec, holder, never, takesNothingTyped(spec, field), "fields")) {
        problems.push({ widgetId: widget.id, message: `${name}'s field "${label}" ${message}` })
      }
    }
  }
  return problems
}

/**
 * What stops a Chart plotting what it should: a field it cannot plot (not a number, or an
 * index), the column labelling its rows gone, tables whose rows do not line up (its fields'
 * and that column's), or a pie of many rows given more than one field, of which it plots
 * the first.
 */
function chartProblems(spec: FormSpec, widget: ChartWidget): string[] {
  const problems: string[] = []
  const found = widget.fields.map((field) => fieldColumn(spec, field))
  for (const shown of found) {
    if (shown === null || plottable(shown.table, shown.column)) continue
    const label = shown.column.label || readableName(shown.column.name)
    problems.push(`plots ${label}, which ${shown.column.index === "numbered" ? "numbers the rows" : "is not a number"}`)
  }
  const category = widget.category === null ? undefined : fieldColumn(spec, widget.category)
  if (category === null) problems.push("labels its rows by a column that is no longer in the schema")
  const lined = [...found, category ?? null].flatMap((shown) => (shown === null ? [] : [tableGrain(shown.table)]))
  if (new Set(lined).size > 1) problems.push("shows tables whose rows do not line up")
  const grain = chartGrain(spec.schema, widget)
  if (widget.chart_type === "pie" && grain !== null && grain !== "one" && widget.fields.length > 1) {
    problems.push("is a pie of many rows, so it plots only its first field")
  }
  return problems
}

/**
 * What stops an Import doing what its settings say: no table, one gone or a table with no
 * inputs, which pricing fills; a column named that is gone or that an underwriter does not
 * type, an output among them; replacing or adding to the rows of a table with a row for each
 * allowed value; and, from a database, no connection or query, a parameter its query holds
 * given no column, or a column gone or not an input of a one-row table, or a column given a
 * parameter its query does not hold.
 */
function importProblems(spec: FormSpec, widget: ImportWidget): string[] {
  const problems: string[] = []
  const table = widget.table === null ? undefined : spec.schema.tables.find((candidate) => candidate.name === widget.table)
  if (widget.table === null) problems.push("fills no table")
  else if (table === undefined) problems.push("fills a table that is no longer in the schema")
  else if (!hasInputs(table)) problems.push("fills a table with no inputs, which pricing fills")
  else if (!takesImport(table)) problems.push(`fills ${table.name}, which no Import does`)
  else {
    const typed = new Set(importColumns(table).map((column) => column.name))
    const named = widget.column_names.map((entry) => tableColumns(table).find((column) => column.name === entry.column))
    if (named.includes(undefined)) problems.push("reads into a column that is no longer in the schema")
    if (named.some((column) => column !== undefined && !typed.has(column.name))) problems.push("reads into a column an underwriter does not type")
    if (widget.mode !== "update" && valuesIndex(table) !== null) {
      problems.push(`${widget.mode === "replace" ? "replaces" : "adds to"} the rows of ${table.name}, which has a row for each allowed value; only Update by key keeps them`)
    }
  }
  if (widget.source.format === "sql" || widget.source.format === "http") {
    const { source } = widget
    const { connection, parameters } = source
    if (connection.trim() === "") problems.push("names no connection")
    if (source.format === "sql" && source.query.trim() === "") problems.push("has no query")
    const held = heldParameters(source)
    for (const name of held) {
      const given = parameters.find((parameter) => parameter.name === name)
      const found = given === undefined ? undefined : fieldColumn(spec, given)
      if (found === undefined) problems.push(`gives :${name} no column`)
      else if (found === null) problems.push(`gives :${name} a column that is no longer in the schema`)
      else if (isOutputColumn(found.table, found.column)) problems.push(`gives :${name} an output, which pricing fills`)
      else if (found.table.rows === "many") problems.push(`gives :${name} a column of a many-row table`)
    }
    for (const given of parameters) {
      if (!held.includes(given.name)) problems.push(`gives a column to :${given.name}, which its ${source.format === "sql" ? "query" : "path"} does not hold`)
    }
  }
  if (widget.lookup !== null) {
    const { lookup } = widget
    const given = widget.source.format === "sql" || widget.source.format === "http" ? widget.source.parameters : []
    if (fieldColumn(spec, lookup) === null) problems.push("looks up beside a column that is no longer in the schema")
    else if (!given.some((parameter) => parameter.table === lookup.table && parameter.column === lookup.column)) problems.push("looks up beside a column that is none of its parameters")
  }
  return problems
}

/** What stops a file's name being made: none, or a `{name}` that is not a column of quote_details. */
function fileNameProblems(spec: FormSpec, fileName: string): string[] {
  const problems = fileName.trim() === "" ? ["has no file name"] : []
  const details = spec.schema.tables.find((table) => table.name === QUOTE_DETAILS_NAME)
  for (const token of new Set(fileNameTokens(fileName))) {
    if (details === undefined || !tableColumns(details).some((column) => column.name === token)) problems.push(`names its file by {${token}}, which is not a column of quote_details`)
  }
  return problems
}

/** The table and column an Export's cell names, among the columns a sheet shows; null for none. */
function cellColumn(spec: FormSpec, cell: ExportCell): { table: SchemaTable; column: SchemaColumn } | null {
  const table = spec.schema.tables.find((held) => held.name === cell.table)
  const column = table === undefined ? undefined : sheetColumns(table).find((held) => held.name === cell.column)
  return table === undefined || column === undefined ? null : { table, column }
}

/** What Excel refuses of the sheet named `sheet`, given `sheets`, each name given before by its spelling in lower case, which it joins (the server's `_sheet_problems`). */
function sheetProblems(sheet: string, sheets: Map<string, string>): string[] {
  if (sheet.trim() === "") return ["writes to a sheet with no name"]
  const reason = sheetNameProblem(sheet)
  if (reason !== null) return [`writes to the sheet "${sheet}", which ${reason}`]
  const spelled = sheets.get(sheet.toLowerCase()) ?? sheet
  sheets.set(sheet.toLowerCase(), spelled)
  return spelled === sheet ? [] : [`names the sheets "${spelled}" and "${sheet}", which Excel holds as one`]
}

/** What stops a block's table and columns being written: the table or a column no longer in the schema, no columns, or a column twice (the server's `_block_column_problems`). */
function blockColumnProblems(spec: FormSpec, block: ExportBlock): string[] {
  const table = spec.schema.tables.find((held) => held.name === block.table)
  if (table === undefined) return [`writes the table ${block.table}, which is no longer in the schema`]
  if (block.columns.length === 0) return [`writes the table ${block.table} with no columns`]
  const shown = new Set(sheetColumns(table).map((column) => column.name))
  const seen = new Set<string>()
  return block.columns.flatMap((name) => {
    const field = `${block.table}.${name}`
    const problem = !shown.has(name) ? `writes ${field}, which is no longer in the schema` : seen.has(name) ? `writes ${field} more than once in its table` : null
    seen.add(name)
    return problem === null ? [] : [problem]
  })
}

/** True/False text on a block none of whose columns is True/false, while it has columns the schema holds (the server's `_block_true_false_problems`). */
function blockTrueFalseProblems(spec: FormSpec, block: ExportBlock): string[] {
  if (block.true_false === null || block.columns.length === 0) return []
  const table = spec.schema.tables.find((held) => held.name === block.table)
  if (table === undefined) return []
  const shown = new Map(sheetColumns(table).map((column) => [column.name, column]))
  const columns = block.columns.map((name) => shown.get(name))
  if (columns.some((column) => column === undefined) || columns.some((column) => column?.type === "bool")) return []
  return [`writes the table ${block.table} with True/False text, but none of its columns is True/false`]
}

/** An empty text on a True/false column, whose True/False text says what an empty box holds (the server's `_empty_text_problem`). */
const emptyTextProblem = (field: string): string => `writes ${field} with a text for when it is empty, but it is a True/false column`

/** An empty text on each of a block's True/false columns, while the schema holds all its columns (the server's `_block_empty_text_problems`). */
function blockEmptyTextProblems(spec: FormSpec, block: ExportBlock): string[] {
  const table = spec.schema.tables.find((held) => held.name === block.table)
  if (table === undefined) return []
  const shown = new Map(sheetColumns(table).map((column) => [column.name, column]))
  if (block.columns.some((name) => !shown.has(name))) return []
  return block.column_texts.filter((texts) => texts.empty_text.trim() !== "" && shown.get(texts.column)?.type === "bool").map((texts) => emptyTextProblem(`${block.table}.${texts.column}`))
}

/**
 * What stops an Excel workbook of cells being written, worded as the server's
 * `cells_problems` words it, each once in its order: the file name's problems, no cells or
 * blocks, and each cell's: a column no longer in the schema or of a many-row table, a sheet
 * with no name, one Excel refuses or one named as another in another case, an address that
 * is not a cell, and a cell already written, True/False text on a column the schema holds
 * that is not True/false coming after its column's own, and an empty text on one that is
 * after that; then its label's, while its label's address is
 * not blank: one that is not a cell, and a cell already written. A cell already written is
 * one any value or label before it on its sheet took. Then each block's: its table's and its
 * columns' (`blockColumnProblems`), True/False text where none of its columns is True/false
 * (`blockTrueFalseProblems`), an empty text on a True/false column
 * (`blockEmptyTextProblems`), its sheet's, an address that is not a cell, its columns
 * past XFD, and the first value or label, else the first block, it lies over, a block
 * taking its columns from its top-left cell's row to the sheet's last.
 */
export function cellsProblems(spec: FormSpec, target: ExcelCellsExport): string[] {
  const problems = fileNameProblems(spec, target.file_name)
  if (target.cells.length === 0 && target.blocks.length === 0) problems.push("writes no cells or tables")
  const { written, blocks: placed } = cellsPlaces(target)
  /** Whether something wrote `address` on `sheet` before `writer`. */
  const taken = (sheet: string, address: string, writer: CellWriter) => {
    const first = written.get(`${sheet.toLowerCase()}!${address}`)?.by[0]
    return first !== undefined && (first.cell !== writer.cell || first.label !== writer.label)
  }
  const sheets = new Map<string, string>()
  target.cells.forEach((cell, index) => {
    const found = cellColumn(spec, cell)
    const field = `${cell.table}.${cell.column}`
    if (found === null) problems.push(`writes ${field}, which is no longer in the schema`)
    else if (found.table.rows === "many") problems.push(`writes ${field}, a column of a many-row table`)
    if (found !== null && cell.true_false !== null && found.column.type !== "bool") problems.push(`writes ${field} with True/False text, but it is not a True/false column`)
    if (found !== null && cell.empty_text.trim() !== "" && found.column.type === "bool") problems.push(emptyTextProblem(field))
    problems.push(...sheetProblems(cell.sheet, sheets))
    if (cellAddress(cell.cell) === null) problems.push(`writes to "${cell.cell}" on "${cell.sheet}", which is not a cell like B3`)
    else if (taken(cell.sheet, cell.cell, { cell: index, label: false })) problems.push(`writes more than once to ${cell.cell} on "${cell.sheet}"`)
    if (cell.label_cell.trim() === "") return
    if (cellAddress(cell.label_cell) === null) problems.push(`writes the label of ${field} to "${cell.label_cell}" on "${cell.sheet}", which is not a cell like B3`)
    else if (taken(cell.sheet, cell.label_cell, { cell: index, label: true })) problems.push(`writes more than once to ${cell.label_cell} on "${cell.sheet}"`)
  })
  target.blocks.forEach((block, index) => {
    problems.push(...blockColumnProblems(spec, block), ...blockTrueFalseProblems(spec, block), ...blockEmptyTextProblems(spec, block), ...sheetProblems(block.sheet, sheets))
    const address = cellAddress(block.cell)
    if (address === null) {
      problems.push(`writes the table ${block.table} to "${block.cell}" on "${block.sheet}", which is not a cell like B3`)
      return
    }
    if (address.column + block.columns.length - 1 > LAST_CELL_COLUMN) {
      problems.push(`writes the table ${block.table} from ${block.cell} on "${block.sheet}" past XFD, the last column`)
      return
    }
    const at = placed.get(index)
    if (at === undefined) return
    const under = at.under[0]
    const over = at.over[0] === undefined ? undefined : target.blocks[at.over[0]]
    if (under !== undefined) problems.push(`writes the table ${block.table} from ${block.cell} on "${block.sheet}" over ${under.address}, which is written already`)
    else if (over !== undefined) problems.push(`writes the table ${block.table} from ${block.cell} on "${block.sheet}" over the table ${over.table} from ${over.cell}`)
  })
  return [...new Set(problems)]
}

/** What writes an address of a workbook of cells: a cell's value, or its label. */
type CellWriter = { cell: number; label: boolean }
/** An address of a sheet a workbook of cells writes: the sheet as first named, and what writes it, in order. */
type WrittenPlace = { sheet: string; address: string; by: CellWriter[] }
/** A block placed on its sheet, in lower case: its columns' span, and what it runs over, the addresses written and the earlier blocks placed (by place), in order. */
type PlacedBlock = { sheet: string; first: number; last: number; under: WrittenPlace[]; over: number[] }

/**
 * Where a workbook of cells writes, the one reading `cellsProblems` and `cellClashes` both
 * take, so the two find the same clashes: each address its cells and labels write (a cell's
 * value before its label), by its sheet whatever its case, and each block placed (by its
 * place) with the addresses it runs over and the earlier blocks it overlaps, a block running
 * down from its address over its columns. An address that is not a cell takes no place, nor
 * a block at one, with no columns, or past XFD.
 */
function cellsPlaces(target: ExcelCellsExport): { written: Map<string, WrittenPlace>; blocks: Map<number, PlacedBlock> } {
  const written = new Map<string, WrittenPlace>()
  const write = (sheet: string, address: string, by: CellWriter) => {
    const key = `${sheet.toLowerCase()}!${address}`
    const held = written.get(key)
    if (held === undefined) written.set(key, { sheet, address, by: [by] })
    else held.by.push(by)
  }
  target.cells.forEach((cell, index) => {
    if (cellAddress(cell.cell) !== null) write(cell.sheet, cell.cell, { cell: index, label: false })
    if (cell.label_cell.trim() !== "" && cellAddress(cell.label_cell) !== null) write(cell.sheet, cell.label_cell, { cell: index, label: true })
  })
  const blocks = new Map<number, PlacedBlock>()
  target.blocks.forEach((block, index) => {
    const start = cellAddress(block.cell)
    if (start === null || block.columns.length === 0) return
    const first = start.column
    const last = first + block.columns.length - 1
    if (last > LAST_CELL_COLUMN) return
    const sheet = block.sheet.toLowerCase()
    const under = [...written.values()].filter((held) => {
      const spot = held.sheet.toLowerCase() === sheet ? cellAddress(held.address) : null
      return spot !== null && first <= spot.column && spot.column <= last && spot.row >= start.row
    })
    const over = [...blocks].filter(([, other]) => other.sheet === sheet && other.first <= last && first <= other.last).map(([at]) => at)
    blocks.set(index, { sheet, first, last, under, over })
  })
  return { written, blocks }
}

/** Names in a list: "a", "a and b", "a, b and c". */
const listed = (names: readonly string[]): string => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`)

/**
 * Each place a workbook of cells writes two things to, said with what clashes: an address of
 * a sheet written by more than one cell or label, a block running over an address written
 * already, or a block over an earlier block on its sheet (a block runs down from its address
 * over its columns, its rows not known until it is written), from the reading `cellsProblems`
 * takes (`cellsPlaces`).
 * A cell is named by its number and its field's label, a block by its number, its table and
 * where it starts; a sheet is matched whatever its case, as Excel matches it. Each is given
 * with its sheet, in lower case.
 */
export function cellClashes(spec: FormSpec, target: ExcelCellsExport): { sheet: string; text: string }[] {
  const cellName = (index: number) => {
    const found = fieldColumn(spec, target.cells[index])
    return `cell ${index + 1} (${found === null ? "Missing column" : found.column.label || readableName(found.column.name)})`
  }
  const writerName = (writer: CellWriter) => (writer.label ? `the label of ${cellName(writer.cell)}` : cellName(writer.cell))
  const where = (index: number) => {
    const block = target.blocks[index]
    return `${index + 1} (${block.table}) from ${block.sheet}!${block.cell}`
  }
  const { written, blocks } = cellsPlaces(target)
  const clashes = [...written.values()]
    .filter((held) => held.by.length > 1)
    .map((held) => ({ sheet: held.sheet.toLowerCase(), text: `${held.sheet}!${held.address} is written by ${listed(held.by.map(writerName))}` }))
  for (const [index, placed] of blocks) {
    for (const held of placed.under) clashes.push({ sheet: placed.sheet, text: `Table ${where(index)} runs over ${held.sheet}!${held.address}, written by ${listed(held.by.map(writerName))}` })
    for (const other of placed.over) clashes.push({ sheet: placed.sheet, text: `Table ${where(index)} runs over table ${where(other)}` })
  }
  return clashes
}

/**
 * What stops an Export doing what its settings say: no tables, one gone, more than one to
 * a CSV, a file with no name or naming a column quote_details does not have, and to a
 * workbook of cells its own (`cellsProblems`).
 */
function exportProblems(spec: FormSpec, widget: ExportWidget): string[] {
  const { target, tables } = widget
  if (target.format === "excel_cells") return cellsProblems(spec, target)
  const problems: string[] = []
  if (tables.length === 0) problems.push("exports no tables")
  if (tables.some((id) => !spec.schema.tables.some((table) => table.name === id))) problems.push("exports a table that is no longer in the schema")
  if (target.format === "csv" && tables.length > 1) problems.push("exports more than one table to a CSV, which holds one")
  return [...problems, ...fileNameProblems(spec, target.file_name)]
}

/** What stops a sheet's conditions doing what they say, by the sheet it is about. */
export interface PageProblem {
  pageId: string
  message: string
}

/** `Sheet "Business interruption"`. */
export const pageName = (page: Page): string => `Sheet "${page.title}"`

/** What stops a sheet's conditions doing what they say (`conditionProblems`). */
export function pageProblems(spec: FormSpec): PageProblem[] {
  const never = neverShown(spec)
  return spec.pages.flatMap((page) =>
    conditionProblems(spec, page, never, takesNothingTyped(spec, page)).map((message) => ({ pageId: page.id, message: `${pageName(page)} ${message}` })),
  )
}

/** What stops a section's conditions doing what they say, by the section it is about. */
export interface SectionProblem {
  sectionId: string
  message: string
}

/** `Section "Flood"`. */
export const sectionName = (section: Section): string => `Section "${section.title}"`

/** What stops a section's conditions doing what they say (`conditionProblems`). */
export function sectionProblems(spec: FormSpec): SectionProblem[] {
  const never = neverShown(spec)
  return allSections(spec).flatMap((section) =>
    conditionProblems(spec, section, never, takesNothingTyped(spec, section)).map((message) => ({ sectionId: section.id, message: `${sectionName(section)} ${message}` })),
  )
}

/** The tests that compare a value with the condition's own, which allowed values should be. */
const EQUALITY_TESTS: ReadonlySet<ConditionTest> = new Set(["equals", "not_equals", "one_of", "not_one_of"])

/** Whether `value` is one of `column`'s allowed values, a number's read as numbers. */
function allowed(column: SchemaColumn, value: string): boolean {
  if (column.type === "int") {
    // Whole numbers compared exactly, from their digits, never as rounded Numbers.
    const whole = readTypedWhole(value)
    return column.options.some((option) => whole !== null && readTypedWhole(option) === whole)
  }
  if (column.type === "float") {
    const number = readTypedNumber(value)
    return column.options.some((option) => number !== null && readTypedNumber(option) === number)
  }
  return column.options.some((option) => trimTyped(option) === trimTyped(value))
}

/**
 * What stops a sheet's, a section's or a component's conditions doing what they say: a
 * condition that cannot hold as written (`conditionFault`); a value tested for equality that
 * is not one of its column's allowed values, which no value chosen from them can match; a
 * number `match` asking for more conditions than its `show_when` or group holds; and,
 * while neither, nothing able to show it again once hidden (`neverShown`), its `id` a
 * field's `fieldKey` for a field, whose columns waited on hide with other `fields`.
 */
function conditionProblems(
  spec: FormSpec,
  holder: { id: string; show_when: ShowWhen },
  never: ReadonlyMap<string, SingleCondition>,
  // What it is on takes nothing typed, so a condition on the price applies to it.
  priced: boolean,
  hidingWith: "components" | "fields" = "components",
): string[] {
  const problems: string[] = []
  const { match, conditions } = holder.show_when
  // With no conditions it always shows, whatever the match asks for.
  if (typeof match === "number" && conditions.length > 0 && match > conditions.length) {
    problems.push(`needs at least ${match} conditions to hold but has only ${conditions.length}, so it never shows`)
  }
  for (const entry of conditions) {
    if (isGroup(entry) && typeof entry.match === "number" && entry.match > entry.conditions.length) {
      problems.push(`has a group that needs at least ${entry.match} conditions to hold but holds only ${entry.conditions.length}`)
    }
  }
  for (const condition of leafConditions(holder.show_when)) {
    const fault = conditionFault(spec, condition) ?? (!priced && onPrice(spec, condition) ? priceProblem(spec, condition) : null)
    if (fault !== null) {
      problems.push(fault)
      continue
    }
    // A condition that fits names a table, and the columns of it it tests, the schema has.
    const table = schemaTableOf(spec, condition.table)
    const tests: ColumnTest[] = isListCondition(condition) ? condition.where : [condition]
    for (const test of tests) {
      const column = tableColumns(table).find((candidate) => candidate.name === test.column) as SchemaColumn
      if (!column.options.length || !EQUALITY_TESTS.has(test.op)) continue
      for (const value of test.values) {
        if (!allowed(column, value)) problems.push(`tests ${column.name} against "${value}", which isn't one of its allowed values`)
      }
    }
  }
  const waiting = never.get(holder.id)
  if (waiting !== undefined) {
    // Typed into a Table or a Collection: a Chart only plots and a Heading shows none, so neither counts.
    const entered = (keys: string[]) => allWidgets(spec).some((widget) => fieldKeys(widget).some((key) => keys.includes(key)))
    if (isListCondition(waiting)) {
      // A condition on rows that never shows again fits, so its table and the columns it tests are in the schema.
      const table = schemaTableOf(spec, waiting.table)
      const tested = listColumns(waiting)
      const missing = tested.find((id) => !entered([columnKey(table.name, id)]))
      const keys = sheetColumns(table)
        .filter((column) => column.index !== "numbered")
        .map((column) => columnKey(table.name, column.name))
      if (missing !== undefined) {
        problems.push(`waits on ${(tableColumns(table).find((column) => column.name === missing) as SchemaColumn).name}, which is on no Table`)
      } else {
        problems.push(
          tested.length > 0 || entered(keys)
            ? `waits on the rows of ${table.name}, which are only on ${hidingWith} that hide with it, so it could not show again once hidden`
            : `waits on the rows of ${table.name}, which are on no Table`,
        )
      }
    } else {
      // It waits on its column, and on the field it is tested against while it has one: either may be the one that cannot show again.
      const named = (field: FieldRef): string => fieldColumn(spec, field)?.column.name ?? field.column
      const waitedOn = waiting.field === null ? [waiting] : [waiting, waiting.field]
      const absent = waitedOn.find((field) => !entered([columnKey(field.table, field.column)]))
      problems.push(
        absent === undefined
          ? `waits on ${waitedOn.map(named).join(" or ")}, which ${waitedOn.length > 1 ? "are" : "is"} only on ${hidingWith} that hide with it, so it could not show again once hidden`
          : `waits on ${named(absent)}, which is on no Table or Collection`,
      )
    }
  }
  return problems
}

/**
 * A condition read by its columns' labels and its table's name: `Cover BI is ticked`,
 * `Class of business is one of Motor, Fleet`, `Age is less than 25 in any row of drivers`,
 * `Number of rows in perils where Include coverage is ticked is at least 2`, `Sum of Limit in
 * perils is greater than 1000000`.
 */
export function conditionText(spec: Pick<FormSpec, "schema">, condition: SingleCondition): string {
  if (isListCondition(condition)) return listText(spec, condition)
  const other = condition.field === null ? null : (fieldColumn(spec, condition.field)?.column ?? undefined)
  return testText(fieldColumn(spec, condition)?.column ?? null, condition, other)
}

/** A column's label, or what stands for one gone. */
const columnLabel = (column: SchemaColumn | null | undefined): string =>
  column === null || column === undefined ? "A missing column" : column.label || readableName(column.name)

/** Days added to a Date, as a sentence says them: ` + 365 days`, ` - 1 day`, nothing for none. */
const daysText = (days: number): string => (days === 0 ? "" : ` ${days > 0 ? "+" : "-"} ${Math.abs(days)} ${Math.abs(days) === 1 ? "day" : "days"}`)

/**
 * A test of a column read by its label: `Age is less than 25`, or, tested against another
 * field (`other`, null while it names none and undefined while that is gone), by its label
 * and its days: `Completion date is after Start date + 365 days`.
 */
function testText(column: SchemaColumn | null | undefined, test: ColumnTest, other: SchemaColumn | null | undefined): string {
  const words = testLabel(test.op, column?.type ?? "str")
  const text = `${columnLabel(column)} ${words}`
  if (other !== null) return `${text} ${columnLabel(other)}${daysText(test.days)}`
  return test.values.length === 0 ? text : `${text} ${test.values.join(", ")}`
}

/** A condition on a list's rows read as `conditionText` says. */
function listText(spec: Pick<FormSpec, "schema">, condition: ListCondition): string {
  const table = spec.schema.tables.find((candidate) => candidate.name === condition.table)
  const name = table?.name ?? "a missing table"
  const columnOf = (id: string) => (table === undefined ? undefined : tableColumns(table).find((column) => column.name === id))
  const tests = condition.where.map((test) => testText(columnOf(test.column), test, test.field === null ? null : columnOf(test.field))).join(" and ")
  if (isRowsCondition(condition)) return `${tests} in ${condition.rows} row of ${name}`
  const where = condition.where.length === 0 ? "" : ` where ${tests}`
  if (isRowCount(condition)) return `Number of rows in ${name}${where} ${testLabel(condition.op, "int")} ${condition.count}`
  const kind = TOTALS.find((total) => total.value === condition.total)?.label ?? condition.total
  return `${kind} of ${columnLabel(columnOf(condition.column))} in ${name}${where} ${testLabel(condition.op, "float")} ${condition.value}`
}

/** A match as the sentences say it: `all`, `any` or `at least 2`. */
const matchText = (match: ShowWhen["match"]): string => (typeof match === "number" ? `at least ${match}` : match)

/**
 * When a sheet, a section or a component shows, as its eye's title says it: a group of two or
 * more as `any of (…, …)`, and one asking for at least a number however many it holds.
 */
export function showWhenText(spec: Pick<FormSpec, "schema">, showWhen: ShowWhen): string {
  const parts = showWhen.conditions.map((entry) => {
    if (!isGroup(entry)) return conditionText(spec, entry)
    const texts = entry.conditions.map((condition) => conditionText(spec, condition))
    return texts.length === 1 && typeof entry.match !== "number" ? texts[0] : `${matchText(entry.match)} of (${texts.join(", ")})`
  })
  if (parts.length === 0) return "Always shows"
  if (parts.length === 1 && typeof showWhen.match !== "number") return `Shows when ${parts[0]}`
  return `Shows when ${matchText(showWhen.match)} of these are true: ${parts.join("; ")}`
}

// ─── Problems ────────────────────────────────────────────────────────────

/** What stops the schema being the pipeline's tables, by the table it is about. */
export interface SchemaProblem {
  tableId: string
  message: string
}

/** What starts a name the quote store keeps for its own tables and columns. */
const STORE_PREFIX = "haute_"

/** What keeps a table's own name from being a table of the quote store's, as the server holds it (`store_name_problems`). */
function storeTableProblems(table: SchemaTable): string[] {
  const problems: string[] = []
  if (table.name.length > STORE_NAME_LENGTH) {
    problems.push(`has a name of ${table.name.length} characters: a name is at most ${STORE_NAME_LENGTH}, the longest every database keeps whole`)
  }
  if (table.name.startsWith(STORE_PREFIX)) problems.push(`starts ${STORE_PREFIX}, which the quote store keeps for its own names`)
  if (table.name.startsWith("sqlite_")) problems.push("starts sqlite_, which SQLite keeps for its own tables")
  return problems
}

/**
 * What keeps a column's name from being a column of the quote store's table, as the server
 * holds it (`store_name_problems`): `folded` holds the names before it by their lower case.
 */
function storeColumnProblems(table: SchemaTable, column: SchemaColumn, folded: Map<string, string>): string[] {
  const problems: string[] = []
  const lower = column.name.toLowerCase()
  const earlier = folded.get(lower)
  if (earlier === undefined) folded.set(lower, column.name)
  else if (earlier !== column.name) problems.push(`differs from "${earlier}" only in case, so a database cannot hold both`)
  if (column.name.length > STORE_NAME_LENGTH) {
    problems.push(`has a name of ${column.name.length} characters: a name is at most ${STORE_NAME_LENGTH}, the longest every database keeps whole`)
  }
  // Haute's own quote_details.haute_version is the one name of its own starting so.
  if (column.name.startsWith(STORE_PREFIX) && !(isQuoteDetails(table) && column.name === "haute_version")) {
    problems.push(`starts ${STORE_PREFIX}, which the quote store keeps for its own names`)
  }
  return problems
}

/** Why `name` cannot name a frame's column, as the server holds it (`is_frame_label`), or null. */
export function columnNameProblem(name: string): string | null {
  if (!ASCII_IDENTIFIER_RE.test(name)) return "needs a name of letters, digits and _"
  if (PYTHON_KEYWORDS.has(name)) return "cannot be named with a Python keyword"
  return null
}

/** Whether `text` is a number, a whole one when `whole`, as a cell and the server read one. */
const isNumber = (text: string, whole: boolean): boolean =>
  // A whole number is told from its digits, never from a rounded Number.
  whole ? readTypedWhole(text) !== null : readTypedNumber(text) !== null

/** A table's ports, as the pipeline's tables name them: `<name>_input` while it has inputs and `<name>_output` while it has outputs. */
export const tablePorts = (table: SchemaTable): string[] => [
  ...(hasInputs(table) ? [`${table.name}_input`] : []),
  ...(hasOutputs(table) ? [`${table.name}_output`] : []),
]

/** How many characters of an index of values' value too long to key a row its problem quotes, as the server's does. */
const INDEX_VALUE_SHOWN = 40

/**
 * What keeps a table's index of values from giving its rows (`_check_index`, in the server's
 * words where it has them): allowed values read from a params file, each of the index's
 * type, a Text one's within `indexTextLimit`. The operations hold what else
 * an index may hold (`updateSchemaColumn`, `setIndexKind`).
 */
function indexProblems(table: SchemaTable): string[] {
  const index = tableIndex(table)
  if (index === null || index.index !== "values") return []
  const where = `${table.name}.${index.name}`
  if (index.options_source === null || index.options.length === 0) return [`${where} gives a row for each value, so it needs allowed values from a params file`]
  const problems: string[] = []
  const bad = index.type === "int" ? index.options.find((option) => !isNumber(option, true)) : undefined
  if (bad !== undefined) problems.push(`Column "${index.name}" in Table "${table.name}" allows "${bad}", which isn't a whole number`)
  const long = index.type === "str" ? index.options.find((option) => indexTextLimit(option) !== null) : undefined
  if (long !== undefined) {
    const shown = [...long].slice(0, INDEX_VALUE_SHOWN).join("")
    problems.push(`${where}'s allowed value "${shown}" is longer than ${indexTextLimit(long)}, the longest a Text index holds: correct the params file`)
  }
  return problems
}

/**
 * What would stop the schema being the pipeline's tables. A table's name is an
 * identifier, unique whatever its case, and its ports (`tablePorts`) are held to the Quote
 * Input's label rules (`apiInputLabelIssue`, with the document's reserved labels); a
 * column's name is an identifier, unique in its table across its blocks; an index of
 * values needs allowed values from a params file, of its type, a Text one's at most 255
 * characters (`indexProblems`), that stay distinct in its type (`keyCollisions`); an input's rules
 * must make sense (a range that is not inverted, allowed values of its type, read from a
 * params file rather than typed in), and a one-row table's input's default must be a value
 * they take. A table without the quote's identity whose own column takes either of its
 * names, the reference's as the form names it, is named as the server names it
 * (`identity_clashes`), and so is a table whose block reads as led by the identity under a
 * name other than the form's, which the server refuses (`_names_the_reference_once`).
 */
export function schemaProblems(spec: FormSpec, reservedLabels: ReadonlySet<string>): SchemaProblem[] {
  const problems: SchemaProblem[] = []
  const { tables } = spec.schema
  const ports = tables.map(tablePorts)
  const reference = referenceName(spec)
  const identity = identityNames(reference)
  tables.forEach((table, index) => {
    const name = `Table "${table.name}"`
    const others = tables.filter((_, other) => other !== index)
    const issue = apiInputLabelIssueMessage(
      apiInputLabelIssue(
        table.name,
        others.map((other) => other.name),
        new Set(),
      ),
    )
    if (issue !== null) problems.push({ tableId: table.name, message: `${name}: ${issue}` })
    else {
      const otherPorts = ports.filter((_, other) => other !== index).flat()
      for (const port of ports[index]) {
        const portIssue = apiInputLabelIssueMessage(apiInputLabelIssue(port, otherPorts, reservedLabels))
        if (portIssue !== null) problems.push({ tableId: table.name, message: `${name}'s port ${port}: ${portIssue}` })
      }
    }
    for (const problem of storeTableProblems(table)) problems.push({ tableId: table.name, message: `${name} ${problem}` })
    const columns = tableColumns(table)
    if (!isQuoteDetails(table) && identityCount(table) === 0) {
      for (const column of columns) {
        if (identity.has(column.name)) problems.push({ tableId: table.name, message: identityClash(table, column, reference) })
      }
    }
    if (!isQuoteDetails(table)) {
      for (const block of [table.inputs, table.outputs]) {
        const led = ledBy(block)
        if (led !== null && led !== reference) problems.push({ tableId: table.name, message: identityMisnamed(table, led, reference) })
      }
    }
    for (const problem of indexProblems(table)) problems.push({ tableId: table.name, message: problem })
    for (const collision of keyCollisions(table)) problems.push({ tableId: table.name, message: collision })
    const columnNames = new Set<string>()
    const folded = new Map<string, string>()
    for (const column of columns) {
      const columnName = `Column "${column.name}" in ${name}`
      const nameProblem = columnNameProblem(column.name)
      if (nameProblem !== null) {
        problems.push({ tableId: table.name, message: `${columnName} ${nameProblem}` })
      } else if (columnNames.has(column.name)) {
        problems.push({ tableId: table.name, message: `${columnName} repeats the name ${column.name}` })
      }
      columnNames.add(column.name)
      for (const problem of storeColumnProblems(table, column, folded)) problems.push({ tableId: table.name, message: `${columnName} ${problem}` })
      // As the server's `_check_validations` holds a validation.
      if (column.validation && (column.type !== "bool" || !isOutputColumn(table, column))) {
        problems.push({ tableId: table.name, message: `${columnName} is a validation, which only a True/false output can be` })
      } else if (column.validation && column.required) {
        problems.push({ tableId: table.name, message: `${columnName} is a validation, which takes no required: it must hold true` })
      } else if (!column.validation && column.validation_message !== "") {
        problems.push({ tableId: table.name, message: `${columnName} holds a validation's message and is no validation` })
      }
      if (isOutputColumn(table, column) || column.index) continue
      if (!takesOptions(column.type) && column.options.length > 0) {
        const kind = column.type === "bool" ? "a tick box" : "a date"
        problems.push({ tableId: table.name, message: `${columnName} allows values, which ${kind} cannot` })
      } else if (column.options.length > 0 && column.options_source === null && takesRule(table, column, "options")) {
        // Those of a column that takes none of the project's are Haute's own, as `rates_basis`'s are.
        problems.push({ tableId: table.name, message: `${columnName} has allowed values typed in, not read from a params file` })
      }
      if (column.type === "int" || column.type === "float") {
        if (column.min !== null && column.max !== null && column.min > column.max) {
          problems.push({ tableId: table.name, message: `${columnName} has a minimum above its maximum` })
        }
        const bad = column.options.find((option) => !isNumber(option, column.type === "int"))
        const kind = column.type === "int" ? "a whole number" : "a number"
        if (bad !== undefined) {
          problems.push({ tableId: table.name, message: `${columnName} allows "${bad}", which isn't ${kind}` })
        }
      }
      for (const [setting, , said] of table.rows === "one" ? columnDefaults(column) : []) {
        const refused = defaultProblem(column, column[setting])
        if (refused !== null) problems.push({ tableId: table.name, message: `${columnName} has ${said.startsWith("M") ? "an" : "a"} ${said} its rules refuse: ${refused}` })
      }
    }
  })
  return problems
}

/** A setting holding what a column starts with, and what it is called: alone, and in a sentence. */
type ColumnDefault = readonly [setting: "default_value" | "cancellation_default", name: string, said: string]

/** The defaults a one-row input `column` holds: one for MTAs and one for cancellations where it is typed on both. */
export const columnDefaults = ({ charge }: SchemaColumn): readonly ColumnDefault[] =>
  hasDefaultOnEach(charge)
    ? [["default_value", "MTA default", "MTA default"], ["cancellation_default", "Cancellation default", "cancellation default"]]
    : [["default_value", "Default", "default"]]

/**
 * What its rules refuse in `value`, a default of a one-row input `column`, or null: a tick box
 * starts ticked or not and any other column with text, which must pass its rules as a cell
 * typed into must (`cellProblem`).
 */
function defaultProblem(column: SchemaColumn, value: SampleValue): string | null {
  if (!filled(value)) return null
  if ((column.type === "bool") !== (value === true)) return column.type === "bool" ? "Not a tick" : "Not text"
  return cellProblem(column, value)
}

// ── Haute's quote_details table ──────────────────────────────────────────

export { QUOTE_DETAILS_NAME, QUOTE_OPTION, referenceName }
export { DEFAULT_REFERENCE, QUOTE_DETAILS, detailsColumns, managedDetails, type QuoteDetailName } from "./quoteIdentity"

/** Why a table's own column keeps the quote's identity from it, in the server's words (`identity_clashes`), the reference as the form names it. */
const identityClash = (table: SchemaTable, column: SchemaColumn, reference: string): string =>
  `${table.name}.${column.name} has a name Haute keeps for the quote's identity in every table: rename it, and the table takes ${reference} and ${QUOTE_OPTION} at the next save`

/** Why a table led by the quote's identity under `led`, not the form's `reference`, is refused, in the server's words (`_names_the_reference_once`). */
const identityMisnamed = (table: SchemaTable, led: string, reference: string): string =>
  `${table.name} leads with ${led} and ${QUOTE_OPTION}, the quote's identity under another name: ${QUOTE_DETAILS_NAME} names the quote's reference ${reference}. ` +
  `Name it ${reference} there too, or rename ${table.name}.${QUOTE_OPTION} if that column is the table's own`

/** Whether `table` is Haute's quote_details table, whose structure the editor does not change. */
export const isQuoteDetails = (table: Pick<SchemaTable, "name">): boolean => table.name === QUOTE_DETAILS_NAME

/**
 * The quote store's own columns in the two tables that hold the reference beside columns of
 * Haute's naming, quote_details' and haute_activity's (`STORE_OWN_NAMES` in
 * `src/haute/_workbench_form.py`): the reference takes none of their names, whatever its case.
 */
const STORE_OWN_NAMES: ReadonlySet<string> = new Set([
  "quote_version",
  "saved_at",
  "saved_by",
  "priced_release",
  "source_reference",
  "source_option",
  "source_relation",
  "content_version",
  "source_version",
  "term",
  "handover_note",
  "note_by",
  "note_at",
  "charge_version",
  "charge_fields",
  "change_date",
  "change_from_inception",
  "activity_id",
  "operation_key",
  "occurred_at",
  "actor",
  "action",
  "note",
  "reason",
  "changes",
  "charge",
  "effective_date",
])

/**
 * The columns an earlier Haute's quote_details held that it makes no more, which a form drops
 * (`QUOTE_DETAILS_RETIRED` in `src/haute/_workbench_form.py`, which a test holds this to).
 */
const QUOTE_DETAILS_RETIRED: ReadonlySet<string> = new Set(["valid_until", "currency"])

/**
 * Why the quote's reference cannot be named `name` in `spec`, or null when it can. It
 * is held to what every column's name is (`columnNameProblem`, a length every database keeps
 * whole, none of the store's own prefix) and, whatever its case, is none of: quote_details'
 * other columns; those of `transaction_details` that say what an entry is; the columns an earlier Haute's quote_details held, which a form drops
 * (`QUOTE_DETAILS_RETIRED`); the store's own columns beside it (`STORE_OWN_NAMES`); a column of any
 * table's own, its index included, which would keep the identity from that table. Nor a name
 * quote_details' sample row already holds a value under, as no column's is (`sampleHolds`).
 * Its own name in another case is no other column's, so it fits. The first five are the
 * server's refusals too (`reference_problem`, in its words where it has them).
 */
export function referenceNameProblem(spec: FormSpec, name: string): string | null {
  const refused = `The quote's reference cannot be named ${name}`
  const rule = columnNameProblem(name)
  if (rule !== null) return `The quote's reference ${rule}`
  if (name.length > STORE_NAME_LENGTH) {
    return `${refused}: it has ${name.length} characters, and a name is at most ${STORE_NAME_LENGTH}, the longest every database keeps whole`
  }
  if (name.startsWith(STORE_PREFIX)) return `${refused}: it starts ${STORE_PREFIX}, which the quote store keeps for its own names`
  const lower = folded(name)
  if (QUOTE_DETAILS_AFTER_REFERENCE.some(([held]) => folded(held) === lower)) return `${refused}: ${QUOTE_DETAILS_NAME} holds a column of that name`
  if (isEntryDetail(lower)) return `${refused}: ${TRANSACTION_NAME} holds a column of that name`
  if ([...QUOTE_DETAILS_RETIRED].some((held) => folded(held) === lower)) return `${refused}: ${QUOTE_DETAILS_NAME} held a column of that name in an earlier Haute, which a form drops`
  if (STORE_OWN_NAMES.has(lower)) return `${refused}: the quote store keeps a column of that name beside it`
  for (const table of spec.schema.tables) {
    // quote_details' reference and every other table's identity are the column being named.
    const own = isQuoteDetails(table) ? tableColumns(table).slice(1) : sheetColumns(table)
    const held = own.find((column) => folded(column.name) === lower)
    if (held === undefined) continue
    return isQuoteDetails(table) ? `${refused}: ${QUOTE_DETAILS_NAME} holds a column of that name` : `${refused}: ${table.name} holds a column named ${held.name}`
  }
  if (sampleHolds(spec, QUOTE_DETAILS_NAME, name)) return `The sample already holds values under ${name} in ${QUOTE_DETAILS_NAME}`
  return null
}

/**
 * The quote's reference renamed `name`, in one step: quote_details' first column,
 * the head of every table that leads with the quote's identity, and every use of it in the
 * form (`renameColumnUses`): a field, a chart's category, a condition, a column look, a query
 * parameter, an Import's column names, an Export's cells and blocks, the sample, and its
 * `{name}` in an Export's file name. A table that a column of its own under the old name
 * kept from the identity then takes it, as the server gives it at the next read
 * (`withIdentityPlaced`). The form as given for the name it has, for a name it cannot take
 * (`referenceNameProblem`), and for a form whose quote_details holds no reference, or that
 * holds no quote_details.
 */
export function renameReference(spec: FormSpec, name: string): FormSpec {
  const details = spec.schema.tables.find(isQuoteDetails)
  const from = details === undefined ? null : tableReference(details)
  if (from === null || name === from || referenceNameProblem(spec, name) !== null) return spec
  return edit(spec, (draft) => {
    for (const table of draft.schema.tables) {
      if (isQuoteDetails(table)) {
        table.inputs[0].name = name
        continue
      }
      for (const block of [table.inputs, table.outputs]) {
        if (ledBy(block) === from) block[0].name = name
      }
    }
    renameColumnUses(draft, QUOTE_DETAILS_NAME, from, name)
    draft.schema.tables = draft.schema.tables.map((table) => withIdentityPlaced(table, name))
  })
}
