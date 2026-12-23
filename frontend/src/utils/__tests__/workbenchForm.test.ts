/**
 * The pure operations on the workbench's form (specs/workbench): the schema's tables and
 * columns, the sheets, their sections and what the components in them show of the schema,
 * and what would stop the schema being the pipeline's tables.
 */
import { describe, expect, it } from "vitest"
import type { ChartWidget, TextBoxWidget, CollectionWidget, Condition, ExcelCellsExport, ExportBlock, ExportWidget, FieldRef, FormSchema, FormSpec, HttpImport, ImportWidget, RowCount, RowsCondition, RowTotal, SchemaColumn, SchemaTable, Section, ShowWhen, SqlImport } from "../../api/types"
import {
  addBlockColumn,
  addExportBlock,
  addExportCell,
  addExportCellTo,
  blockColumnText,
  cellsBySheet,
  cellSheets,
  groupExportCells,
  placeExportCell,
  renameExportSheet,
  cellClashes,
  cellsProblems,
  addPage,
  addSchemaColumn,
  addSchemaTable,
  addSection,
  addSpacer,
  addWidget,
  bindParameter,
  heldParameters,
  pathParameters,
  buttonUses,
  cellAddress,
  cellColumns,
  BLANK_THEME,
  changeSchemaColumnType,
  CHART_OPTIONS,
  columnLook,
  chartGrain,
  COLLECTION_OPTIONS,
  conditionText,
  componentNameProblem,
  conditionUses,
  copyName,
  keptUses,
  moveBlockColumn,
  LABEL_POSITIONS,
  labelAddress,
  labelPosition,
  removeBlockColumn,
  removeExportBlock,
  updateExportBlock,
  createIndexColumn,
  createPage,
  createSchemaColumn,
  createSchemaTable,
  createSection,
  createWidget,
  duplicateWidget,
  excelLayout,
  exportCellsOf,
  exportFormatShown,
  fieldColumn,
  fieldUses,
  fileNameTokens,
  findSection,
  findWidget,
  FIRST_CELL_SHEET,
  fitSection,
  hasOwnLook,
  HEADING_OPTIONS,
  IMPORT_SOURCES,
  importColumns,
  isNewQuoteSample,
  keptInside,
  labelColumns,
  LAST_CELL_COLUMN,
  LAST_CELL_ROW,
  linedUpOutputs,
  answeredOutputs,
  moveInOrder,
  movePage,
  moveSchemaColumn,
  moveSchemaTable,
  moveSection,
  moveWidget,
  nextWidgetName,
  newQuoteSample,
  nextCellAddress,
  orderItems,
  pageProblems,
  parameterColumns,
  PLAIN_COLUMN_LOOK,
  pasteWidget,
  addWidgetInFreePlace,
  placeWidget,
  plottable,
  pricingBasis,
  queryParameters,
  readableName,
  removePage,
  removeExportCell,
  removeSchemaColumn,
  removeSchemaTable,
  removeSection,
  removeSpacer,
  removeWidget,
  sampleHolds,
  renamePage,
  renameSection,
  renameWidget,
  rowsShown,
  schemaProblems,
  sectionName,
  sectionProblems,
  setColumnLook,
  setBlockColumnText,
  setColumnName,
  setExcelLayout,
  setExportBlockTrueFalse,
  setExportCellColumn,
  setExportCellTrueFalse,
  setExportFormat,
  setImportFormat,
  setImportMode,
  setImportLookup,
  setImportPath,
  setImportQuery,
  setImportTable,
  setPageHeight,
  setPageShowWhen,
  setPageWidth,
  setIndexKind,
  setSchemaTableRows,
  setSectionHeight,
  setSectionShowWhen,
  setTableRows,
  setThemeColour,
  SHEET_NAME_LIMIT,
  sheetNameProblem,
  shownFields,
  showsFields,
  showWhenText,
  splitSection,
  TABLE_OPTIONS,
  tableGrain,
  toggleExportTable,
  toggleField,
  uniqueName,
  updateSchemaColumn,
  updateExportCell,
  updateExportTarget,
  updateImportSource,
  updateSchemaTable,
  updateWidget,
  widgetName,
  widgetProblems,
  withCell,
  withSampleCell,
  withSampleRows,
  tablePorts,
  columnUses,
  takesImport,
  withIndexAsNeeded,
  exportFileName,
  referenceNameProblem,
  renameReference,
  type FieldsWidget,
  type Widget,
  TRUE_FALSE_PRESETS,
  trueFalsePreset,
  setTextBoxField,
  textBoxColumns,
} from "../workbenchForm"
import {
  AMOUNTS_NAME,
  DEFAULT_REFERENCE,
  detailsColumns,
  identityCount,
  identityNames,
  isIdentityColumn,
  isManagedDetail,
  isQuoteKey,
  ledBy,
  managedDetails,
  ownInputs,
  ownOutputs,
  QUOTE_DETAILS,
  QUOTE_DETAILS_NAME,
  QUOTE_OPTION,
  referenceName,
  tableIndex,
  tableReference,
  withIdentityPlaced,
} from "../quoteIdentity"
import { columnKey, sheetVisibility, testableColumns } from "../sheetVisibility"
import { amountFields, type Charge, withMadeColumns } from "../transactionAmounts"


/** A section `height` tall holding `widgets`, always shown unless `showWhen` says otherwise. */
const section = (id: string, title: string, height: number, widgets: Widget[] = [], showWhen: ShowWhen = { match: "all", conditions: [] }): Section => ({
  id,
  title,
  height,
  show_when: showWhen,
  collapse: "never",
  description: "",
  widgets,
})

/** A blank form: one sheet, `p`, 1280 wide, holding one empty section, `s`, 560 tall. */
const blank = (): FormSpec => ({
  version: 1,
  name: "t",
  theme: { ...BLANK_THEME },
  schema: { tables: [] },
  pages: [{ id: "p", title: "Sheet 1", width: 1280, show_when: { match: "all", conditions: [] }, sections: [section("s", "Section 1", 560)] }],
  sample: {},
  previous: null,
})

/** The components of a sheet's section, the first of the first sheet unless said otherwise. */
const widgetsOf = (spec: FormSpec, page = 0, at = 0): Widget[] => spec.pages[page].sections[at].widgets

const column = (name: string, overrides: Partial<SchemaColumn> = {}): SchemaColumn => ({
  name,
  type: "str",
  label: "",
  required: false,
  min: null,
  max: null,
  options: [],
  options_source: null,
  validation: false,
  validation_message: "",
  index: null,
  help: "",
  placeholder: "",
  group: "",
  default_value: "",
  number_format: "general",
  decimal_places: null,
  use_grouping: true,
  charge: null,
  ...overrides,
})

const table = (name: string, overrides: Partial<SchemaTable> = {}): SchemaTable => ({
  name,
  rows: "one",
  outputs: [],
  inputs: [],
  ...overrides,
})

/** A blank form with one schema table, `t`, holding the given columns. */
const withTable = (...columns: SchemaColumn[]): FormSpec =>
  addSchemaTable(blank(), table("t", { inputs: columns }))

const messages = (spec: FormSpec, reserved: ReadonlySet<string> = new Set()) =>
  schemaProblems(spec, reserved).map((problem) => problem.message)

/** `spec` with each table's columns but its index moved to its outputs, where an input's rules and default count for nothing. */
const asOutputs = (spec: FormSpec): FormSpec => ({
  ...spec,
  schema: { tables: spec.schema.tables.map((each) => ({ ...each, inputs: [], outputs: each.inputs.filter((c) => !c.index) })) },
})

describe("Haute's own table", () => {
  it("names each of its columns of Haute's naming by the column's name, so a name it no longer has does not compile", () => {
    // Every column but the quote's reference, the first, which the form names.
    expect(Object.entries(QUOTE_DETAILS)).toEqual(detailsColumns().slice(1).map(([name]) => [name, name]))
    expect([QUOTE_DETAILS.quote_option, QUOTE_DETAILS.quote_name, QUOTE_DETAILS.is_renewal]).toEqual(["quote_option", "quote_name", "is_renewal"])
    expect(QUOTE_OPTION).toBe(QUOTE_DETAILS.quote_option)
    // @ts-expect-error quote_details has no column of this name
    expect(QUOTE_DETAILS.renewal).toBeUndefined()
    // @ts-expect-error the quote's reference is named by the form, never fixed
    expect(QUOTE_DETAILS.quote_reference).toBeUndefined()
  })

  it("holds the quote's reference first, a Text under the form's name for it, and the app sets it under that name", () => {
    expect(detailsColumns()[0]).toEqual([DEFAULT_REFERENCE, "str"])
    expect(detailsColumns("policy_number").slice(0, 3)).toEqual([["policy_number", "str"], ["quote_option", "int"], ["quote_name", "str"]])
    expect(detailsColumns("policy_number").slice(1)).toEqual(detailsColumns().slice(1))

    const managed = managedDetails("policy_number")
    for (const name of ["policy_number", "quote_option", "stage", "validation_passed"]) expect(managed.has(name)).toBe(true)
    for (const name of ["quote_reference", "quote_name", "insured"]) expect(managed.has(name)).toBe(false)
    expect(managedDetails(DEFAULT_REFERENCE).has(DEFAULT_REFERENCE)).toBe(true)
    // The same set for the same name, so what holds it compares equal from one reading to the next.
    expect(managedDetails("policy_number")).toBe(managed)
  })
})

describe("Haute's transaction_amounts", () => {
  const amount = (name: string, charge: Partial<Charge>, overrides: Partial<SchemaColumn> = {}) =>
    column(name, { type: "float", charge: { charged: "once", on: [], in_total: true, ...charge }, ...overrides })
  /** A form of Haute's two tables and a project's `policy`, `levy` and `survey_fee` the project's own amounts. */
  const charging = (): FormSpec => {
    const made = withMadeColumns(
      table(AMOUNTS_NAME, {
        inputs: [column("quote_reference"), column("quote_option", { type: "int" }), amount("mta_fee", { on: ["mta"] }), amount("survey_fee", { on: ["new"] })],
        outputs: [amount("premium", { charged: "term" }), amount("levy", { charged: "term" })],
      }),
    )
    const details = table(QUOTE_DETAILS_NAME, { inputs: detailsColumns().map(([name, type]) => column(name, { type })) })
    return { ...blank(), schema: { tables: [details, made, table("policy", { inputs: [column("quote_reference"), column("quote_option", { type: "int" }), column("state")] })] } }
  }
  const amountsOf = (spec: FormSpec) => spec.schema.tables.find((t) => t.name === AMOUNTS_NAME)!
  const held = (spec: FormSpec, block: "inputs" | "outputs") => amountsOf(spec)[block].map((c) => c.name)
  const fields = (spec: FormSpec) => amountFields(amountsOf(spec)).map((c) => c.name)
  const charge = (spec: FormSpec, name: string) => fieldColumn(spec, { table: AMOUNTS_NAME, column: name })?.column.charge

  it("stays whole and in its place: neither renamed, removed, moved, given many rows nor passed by another table", () => {
    const spec = charging()
    expect(updateSchemaTable(spec, AMOUNTS_NAME, { name: "charges" })).toBe(spec)
    expect(removeSchemaTable(spec, AMOUNTS_NAME)).toBe(spec)
    expect(setSchemaTableRows(spec, AMOUNTS_NAME, "many")).toBe(spec)
    expect(moveSchemaTable(spec, 1, 2)).toBe(spec)
    expect(moveSchemaTable(spec, 2, 1)).toBe(spec)
    expect(updateSchemaTable(spec, "policy", { name: "Transaction_Amounts" })).toBe(spec)
  })

  it("takes a new amount in either block, with the columns Haute makes for it, charged as its block starts one", () => {
    let spec = charging()
    for (const block of ["outputs", "outputs", "inputs"] as const) spec = addSchemaColumn(spec, AMOUNTS_NAME, block, createSchemaColumn(spec, AMOUNTS_NAME, block))
    expect(held(spec, "outputs")).toEqual(["premium", "levy", "amount", "amount_2"])
    expect(held(spec, "inputs").slice(0, 5)).toEqual(["quote_reference", "quote_option", "mta_fee", "survey_fee", "amount_3"])
    expect(held(spec, "inputs")).toEqual(expect.arrayContaining(["amount_charged", "amount_2_override", "amount_3_charged"]))
    expect(held(spec, "inputs").slice(-3)).toEqual(["refund_fees", "override_reason", "total_charged"])
    expect([charge(spec, "amount"), charge(spec, "amount_3")]).toEqual([
      { charged: "term", on: [], in_total: true },
      { charged: "once", on: ["new"], in_total: true },
    ])
    expect(fieldColumn(spec, { table: AMOUNTS_NAME, column: "amount_3" })?.column).toMatchObject({ type: "float", decimal_places: 2 })
  })

  it("keeps Haute's fields as it charges them and at the head of their blocks, and lets the project label them", () => {
    const spec = charging()
    for (const patch of [{ name: "price" }, { charge: { charged: "once" as const, on: ["new" as const], in_total: true } }, { type: "int" as const }, { decimal_places: null }]) {
      expect(updateSchemaColumn(spec, AMOUNTS_NAME, "premium", patch)).toBe(spec)
    }
    expect(removeSchemaColumn(spec, AMOUNTS_NAME, "premium")).toBe(spec)
    expect(moveSchemaColumn(spec, AMOUNTS_NAME, "premium", "outputs", 1)).toBe(spec)
    expect(moveSchemaColumn(spec, AMOUNTS_NAME, "levy", "outputs", 0)).toBe(spec)
    expect(moveSchemaColumn(spec, AMOUNTS_NAME, "levy", "inputs", 2)).toBe(spec)
    expect(fieldColumn(updateSchemaColumn(spec, AMOUNTS_NAME, "premium", { label: "Annual premium" }), { table: AMOUNTS_NAME, column: "premium" })?.column.label).toBe("Annual premium")
  })

  it("rounds every amount to the places premium is given, and to no others", () => {
    const spec = charging()
    expect(updateSchemaColumn(spec, AMOUNTS_NAME, "levy", { decimal_places: 0 })).toBe(spec)
    const whole = amountsOf(updateSchemaColumn(spec, AMOUNTS_NAME, "premium", { decimal_places: 0 }))
    expect(new Set([...whole.inputs, ...whole.outputs].filter((c) => c.type === "float").map((c) => c.decimal_places))).toEqual(new Set([0]))
  })

  it("charges the project's as their block can be, and none of its made columns", () => {
    const spec = charging()
    const once = { charged: "once" as const, on: ["cancellation" as const], in_total: false }
    expect(charge(updateSchemaColumn(spec, AMOUNTS_NAME, "survey_fee", { charge: once }), "survey_fee")).toEqual(once)
    expect(updateSchemaColumn(spec, AMOUNTS_NAME, "levy", { charge: once })).toBe(spec)
    expect(updateSchemaColumn(spec, AMOUNTS_NAME, "survey_fee", { charge: { charged: "term", on: [], in_total: true } })).toBe(spec)
    expect(updateSchemaColumn(spec, AMOUNTS_NAME, "levy", { charge: null })).toBe(spec)
    expect(updateSchemaColumn(spec, AMOUNTS_NAME, "levy_charged", { label: "Levy" })).toBe(spec)
    expect(changeSchemaColumnType(spec, AMOUNTS_NAME, "levy", "int")).toBe(spec)
  })

  it("charges an amount moved to the other block as one there, where it could not stay as it was", () => {
    const spec = charging()
    const typed = moveSchemaColumn(spec, AMOUNTS_NAME, "levy", "inputs", held(spec, "inputs").length)
    expect([held(typed, "outputs"), fields(typed)]).toEqual([["premium"], ["mta_fee", "survey_fee", "levy", "premium"]])
    expect(charge(typed, "levy")).toEqual({ charged: "once", on: ["new"], in_total: true })
    const ruled = updateSchemaColumn(spec, AMOUNTS_NAME, "survey_fee", { required: true, min: 0, placeholder: "0.00", default_value: "10" })
    const priced = moveSchemaColumn(ruled, AMOUNTS_NAME, "survey_fee", "outputs", 2)
    expect(fieldColumn(priced, { table: AMOUNTS_NAME, column: "survey_fee" })?.column).toMatchObject({
      required: false,
      min: null,
      placeholder: "",
      default_value: "",
      charge: { charged: "once", on: ["new"], in_total: true },
    })
    // Last among the fields of its block, it goes no lower: what follows is Haute's.
    expect(moveSchemaColumn(spec, AMOUNTS_NAME, "survey_fee", "inputs", 4)).toBe(spec)
  })

  /** `charging` with a Collection for each of `columns`, `w_0` on, and a survey fee typed and typed over in its sample. */
  const placed = (...columns: string[]): FormSpec => {
    let spec = charging()
    for (const [at, name] of columns.entries()) {
      const collection = createWidget("collection", { x: 0, y: at * 48, w: 384, h: 40 }, spec) as FieldsWidget
      spec = addWidget(spec, "s", { ...collection, id: `w_${at}`, fields: [{ table: AMOUNTS_NAME, column: name }] } as Widget)
    }
    return { ...spec, sample: { [AMOUNTS_NAME]: [{ survey_fee: "10", survey_fee_override: "8" }] } }
  }
  const shown = (spec: FormSpec) => widgetsOf(spec).flatMap((w) => ("fields" in w ? w.fields.map((field) => field.column) : []))

  it("renames the columns Haute makes with their field, wherever each is used, even to the name of one of them", () => {
    const spec = placed("levy", "levy_override", "levy_charged", "survey_fee", "survey_fee_override")
    const duty = updateSchemaColumn(spec, AMOUNTS_NAME, "levy", { name: "duty" })
    expect(shown(duty)).toEqual(["duty", "duty_override", "duty_charged", "survey_fee", "survey_fee_override"])
    expect(held(duty, "inputs").filter((name) => name.startsWith("levy"))).toEqual([])
    const longer = updateSchemaColumn(spec, AMOUNTS_NAME, "levy", { name: "levy_charged" })
    expect(shown(longer).slice(0, 3)).toEqual(["levy_charged", "levy_charged_override", "levy_charged_charged"])
    expect(shown(updateSchemaColumn(longer, AMOUNTS_NAME, "levy_charged", { name: "levy" })).slice(0, 3)).toEqual(["levy", "levy_override", "levy_charged"])
    const fee = updateSchemaColumn(spec, AMOUNTS_NAME, "survey_fee", { name: "inspection_fee" })
    expect(fee.sample[AMOUNTS_NAME]).toEqual([{ inspection_fee: "10", inspection_fee_override: "8" }])
    // None the table has or Haute makes already.
    for (const name of ["premium_charged", "mta_fee", "total"]) expect(updateSchemaColumn(spec, AMOUNTS_NAME, "levy", { name })).toBe(spec)
  })

  it("counts the columns Haute makes as a field's uses, and takes them out with it", () => {
    const spec = placed("levy_charged", "survey_fee_override", "premium_charged")
    expect(fieldUses(spec, AMOUNTS_NAME, "levy").map((w) => w.id)).toEqual(["w_0"])
    expect(columnUses(spec, AMOUNTS_NAME, "survey_fee").flatMap((use) => use.components.map((w) => w.id))).toEqual(["w_1"])
    const without = removeSchemaColumn(removeSchemaColumn(spec, AMOUNTS_NAME, "levy"), AMOUNTS_NAME, "survey_fee")
    expect([shown(without), fields(without), without.sample[AMOUNTS_NAME]]).toEqual([["premium_charged"], ["mta_fee", "premium"], [{}]])
  })

  it("is filled by no Import, and gives a Workbench Input no port", () => {
    let spec = charging()
    expect(spec.schema.tables.filter(takesImport).map((t) => t.name)).toEqual([QUOTE_DETAILS_NAME, "policy"])
    const rect = { x: 0, y: 0, w: 176, h: 40 }
    spec = addWidget(spec, "s", { ...createWidget("import", rect, spec), id: "w_in" })
    spec = setImportTable(spec, "w_in", AMOUNTS_NAME)
    expect(widgetProblems(spec).map((problem) => problem.message)).toContainEqual(expect.stringContaining("fills transaction_amounts, which no Import does"))
    expect(tablePorts(amountsOf(spec))).toEqual(["transaction_amounts_output"])
  })
})

describe("names", () => {
  it("makes a name unique by numbering it, and a column readable from its name", () => {
    expect(uniqueName("table", ["table", "table_2"])).toBe("table_3")
    expect(uniqueName("policy", ["table"])).toBe("policy")
    // The same cases as the server's `column_label` (tests/test_workbench_export.py).
    for (const [name, readable] of [
      ["sum_insured", "Sum insured"],
      ["a__b", "A b"],
      ["_x_", "X"],
      ["sum_Insured", "Sum Insured"],
      ["premium", "Premium"],
    ] as const) {
      expect(readableName(name)).toBe(readable)
    }
  })

  it("names new tables and columns uniquely, each table leading with the quote's identity, and is no problem", () => {
    let spec = blank()
    const first = createSchemaTable(spec)
    spec = addSchemaTable(spec, first)
    spec = addSchemaTable(spec, createSchemaTable(spec))
    spec = addSchemaColumn(spec, first.name, "inputs", createSchemaColumn(spec, first.name, "inputs"))
    spec = addSchemaColumn(spec, first.name, "outputs", createSchemaColumn(spec, first.name, "outputs"))

    expect(spec.schema.tables.map((t) => t.name)).toEqual(["table", "table_2"])
    expect(spec.schema.tables[0].inputs.map((c) => [c.name, c.type, c.index, c.group, c.default_value])).toEqual([
      ["quote_reference", "str", null, "", ""],
      ["quote_option", "int", null, "", ""],
      ["column", "str", null, "", ""],
    ])
    // Named apart from every column of its table, whichever block holds it.
    expect(spec.schema.tables[0].outputs.map((c) => c.name)).toEqual(["column_2"])
    // A table added holds the identity under its inputs and no column of its own.
    expect(spec.schema.tables[1]).toEqual({ name: "table_2", rows: "one", inputs: [column("quote_reference"), column("quote_option", { type: "int" })], outputs: [] })
    // A table and a column are known by their names: neither is given an id.
    expect(spec.schema.tables.some((t) => "id" in t || [...t.inputs, ...t.outputs].some((c) => "id" in c))).toBe(false)
    expect(messages(spec)).toEqual([])
  })

  it("names a table or a column apart from the others whatever their case", () => {
    expect(uniqueName("table", ["Table"])).toBe("table_2")
    expect(uniqueName("column", ["column", "COLUMN_2"])).toBe("column_3")
    const spec = addSchemaTable(blank(), table("Table", { inputs: [column("Column")] }))
    expect(createSchemaTable(spec).name).toBe("table_2")
    expect(createSchemaColumn(spec, "Table", "outputs").name).toBe("column_2")
  })

  it("gives a new column the type of the column above it in its block, Text first, under the quote's identity or under the index", () => {
    let spec = addSchemaTable(blank(), { ...createSchemaTable(blank()), name: "t", rows: "many" })
    // Under the quote's option, an Integer, it is Text.
    expect(createSchemaColumn(spec, "t", "inputs").type).toBe("str")
    expect(createSchemaColumn(spec, "t", "inputs", 0).type).toBe("str")

    // A many-row table's first input brings its index, after the identity.
    spec = addSchemaColumn(spec, "t", "inputs", { ...createSchemaColumn(spec, "t", "inputs"), name: "a", type: "float", min: 0, number_format: "percent" })
    expect(spec.schema.tables[0].inputs.map((c) => c.name)).toEqual(["quote_reference", "quote_option", "table_index", "a"])
    expect(createSchemaColumn(spec, "t", "inputs", 3).type).toBe("str")
    spec = addSchemaColumn(spec, "t", "inputs", { ...createSchemaColumn(spec, "t", "inputs"), name: "b", type: "date" })
    // At the end by default, or under the column at the place before the one given; the type alone, none of its rules or format.
    expect(createSchemaColumn(spec, "t", "inputs")).toMatchObject({ type: "date" })
    expect(createSchemaColumn(spec, "t", "inputs", 4)).toMatchObject({ type: "float", min: null, number_format: "general" })
    // The other block takes Text first, whatever the inputs hold.
    expect(createSchemaColumn(spec, "t", "outputs").type).toBe("str")
  })
})

describe("problems", () => {
  it("holds a table's name to an identifier, unique whatever its case, and its ports to the port rules, with the document's reserved labels", () => {
    let spec = addSchemaTable(blank(), table("sum insured", { inputs: [column("limit")] }))
    spec = addSchemaTable(spec, table("cover", { inputs: [column("limit")], outputs: [column("rate")] }))
    spec = addSchemaTable(spec, table("Policy"))
    spec = addSchemaTable(spec, table("policy"))

    expect(messages(spec, new Set(["cover_input", "cover_output"]))).toEqual([
      'Table "sum insured": A frame label must be an ASCII identifier (letters, digits, and underscores only).',
      'Table "cover"\'s port cover_input: A frame label cannot be a Python hard keyword or a name node code binds itself (such as pl or pipeline).',
      'Table "cover"\'s port cover_output: A frame label cannot be a Python hard keyword or a name node code binds itself (such as pl or pipeline).',
      'Table "Policy": Label collides with "policy": both become "Policy" on disk (case-insensitive - macOS/Windows treat case-variant filenames as one file).',
      'Table "policy": Label collides with "Policy": both become "policy" on disk (case-insensitive - macOS/Windows treat case-variant filenames as one file).',
    ])
    // A table's name is no port: a reserved label names a table, whose ports are its name with _input and _output.
    expect(messages(addSchemaTable(blank(), table("pl", { inputs: [column("limit")] })), new Set(["pl"]))).toEqual([])
    expect(tablePorts(spec.schema.tables[1])).toEqual(["cover_input", "cover_output"])
    expect(tablePorts(spec.schema.tables[2])).toEqual([])
  })

  it("catches invalid, keyword and repeated column names, as the server refuses them", () => {
    const spec = withTable(column("sum insured"), column("value"), column("value"), column("class"))

    expect(messages(spec)).toEqual([
      'Column "sum insured" in Table "t" needs a name of letters, digits and _',
      'Column "value" in Table "t" repeats the name value',
      'Column "class" in Table "t" cannot be named with a Python keyword',
    ])
  })

  it("holds every name to the quote store's rules, each table being a table of its name there", () => {
    let spec = withTable(column("limit"), column("Limit"), column(`c${"x".repeat(63)}`), column("haute_note"))
    spec = addSchemaTable(spec, table("haute_extras"))
    spec = addSchemaTable(spec, table("sqlite_cache"))
    spec = addSchemaTable(spec, table(`l${"x".repeat(63)}`))

    expect(messages(spec)).toEqual([
      'Column "Limit" in Table "t" differs from "limit" only in case, so a database cannot hold both',
      `Column "c${"x".repeat(63)}" in Table "t" has a name of 64 characters: a name is at most 63, the longest every database keeps whole`,
      'Column "haute_note" in Table "t" starts haute_, which the quote store keeps for its own names',
      'Table "haute_extras" starts haute_, which the quote store keeps for its own names',
      'Table "sqlite_cache" starts sqlite_, which SQLite keeps for its own tables',
      `Table "l${"x".repeat(63)}" has a name of 64 characters: a name is at most 63, the longest every database keeps whole`,
    ])
    // A many-row table's rows are numbered by its index alone, the store keeping no column of its own there: any other name is the project's.
    const items = table("items", { rows: "many", inputs: [column("item_index", { type: "int", index: "numbered" }), column("item"), column("table_index", { type: "int" })] })
    expect(messages(addSchemaTable(blank(), items))).toEqual([])
  })

  it("names a table's own column taking the quote's quote_reference or quote_option as the server does, never a missing identity", () => {
    // A column of its own named reference or option is no clash.
    const spec = withTable(column("limit"), column("quote_reference"), column("quote_option", { type: "int" }), column("option"))
    const clashes = ["quote_reference", "quote_option"].map(
      (name) =>
        `t.${name} has a name Haute keeps for the quote's identity in every table: rename it, and the table takes quote_reference and quote_option at the next save`,
    )

    expect(messages(spec)).toEqual(clashes)
    // At its head but changed, they are its own still; exactly as Haute makes them, they are the identity.
    expect(messages(withTable(column("quote_reference", { label: "Reference" }), column("quote_option", { type: "int" }), column("limit")))).toEqual(clashes)
    expect(messages(withTable(column("quote_reference"), column("quote_option", { type: "int" }), column("limit")))).toEqual([])
    // A column of either name given a table leading with the identity takes it away, as the server reads the form.
    let held = addSchemaTable(blank(), { ...createSchemaTable(blank()), name: "u" })
    held = addSchemaColumn(held, "u", "outputs", column("quote_option", { type: "int" }))
    expect(held.schema.tables[0]).toMatchObject({ inputs: [], outputs: [{ name: "quote_option" }] })
    expect(messages(held)).toEqual([
      "u.quote_option has a name Haute keeps for the quote's identity in every table: rename it, and the table takes quote_reference and quote_option at the next save",
    ])
    // A table without it and without such a column is no problem.
    expect(messages(withTable(column("limit")))).toEqual([])
  })

  it("flags allowed values on a tick box or a date, which cannot have them", () => {
    const spec = withTable(column("smoker", { type: "bool", options: ["Y"] }), column("start", { type: "date", options: ["2020-01-01"] }))

    expect(messages(spec)).toEqual([
      'Column "smoker" in Table "t" allows values, which a tick box cannot',
      'Column "start" in Table "t" allows values, which a date cannot',
    ])
  })

  it("gives a many-row input table its index, keyed by it, and drops the index and keys when a table goes back to one row", () => {
    let spec = setSchemaTableRows(withTable(column("item", { default_value: "Laptop" }), column("value", { group: "Cover" })), "t", "many")
    // Its key is its index, which no one types, so it needs none marked; the edit gives it the quote's identity too.
    expect(messages(spec)).toEqual([])
    expect(spec.schema.tables[0].inputs.map((c) => c.name)).toEqual(["quote_reference", "quote_option", "table_index", "item", "value"])
    expect(tableIndex(spec.schema.tables[0])?.name).toEqual("table_index")
    // A many-row table's columns take no default; a group stays.
    expect(spec.schema.tables[0].inputs.slice(2).map((c) => [c.default_value, c.group])).toEqual([
      ["", ""],
      ["", ""],
      ["", "Cover"],
    ])

    spec = withSampleCell(spec, "t", 0, "item", "x")
    spec = addWidget(spec, "s", { ...createWidget("tableInput", { x: 0, y: 0, w: 720, h: 200 }, spec), fields: [{ table: "t", column: "table_index" }] })

    spec = setSchemaTableRows(spec, "t", "one")
    // The index goes with what shows it.
    expect(spec.schema.tables[0].inputs.map((c) => c.name)).toEqual(["quote_reference", "quote_option", "item", "value"])
    expect(widgetsOf(spec)[0]).toMatchObject({ fields: [] })
    expect(spec.sample).toEqual({ t: [{ item: "x" }] })
  })

  it("keeps the same index as outputs alone gain an input, and removes it when the table goes to one row", () => {
    let spec = setSchemaTableRows(addSchemaTable(blank(), table("breakdown", { outputs: [column("peril"), column("share", { type: "float" })] })), "breakdown", "many")
    expect(tableIndex(spec.schema.tables[0])).toMatchObject({ name: "table_index", index: "numbered" })
    spec = setIndexKind(spec, "breakdown", "typed")
    spec = updateSchemaColumn(spec, "breakdown", "table_index", { name: "item", type: "str", placeholder: "Item" })
    expect(messages(spec)).toEqual([])
    const typed = addSchemaColumn(spec, "breakdown", "inputs", column("limit"))
    expect(typed.schema.tables[0].inputs.map((c) => [c.name, c.index])).toEqual([
      ["quote_reference", null],
      ["quote_option", null],
      ["item", "typed"],
      ["limit", null],
    ])
    expect(tableIndex(typed.schema.tables[0])).toMatchObject({ name: "item", type: "str", index: "typed", placeholder: "Item" })
    const single = setSchemaTableRows(spec, "breakdown", "one")
    expect(tableIndex(single.schema.tables[0])).toBeNull()
    expect(single.schema.tables[0].outputs.map((c) => c.name)).toEqual(["quote_reference", "quote_option", "peril", "share"])
  })

  it("drops a validation and its message from a column retyped or moved to the inputs", () => {
    // A validation is a True/false output: retyped, it is one no more and holds no message.
    const checked = asOutputs(withTable(column("ok", { type: "bool", validation: true, validation_message: "Too low" })))
    expect(changeSchemaColumnType(checked, "t", "ok", "str").schema.tables[0].outputs[0]).toMatchObject({ type: "str", validation: false, validation_message: "" })
    // Moved to the inputs, it is one no more either.
    expect(moveSchemaColumn(checked, "t", "ok", "inputs", 0).schema.tables[0].inputs.find((c) => c.name === "ok")).toMatchObject({ name: "ok", validation: false, validation_message: "" })
  })

  it("names a validation that is not a True/false output, one required too, and a message on a column that is none", () => {
    const ok = column("ok", { type: "bool", validation: true, validation_message: "Too low" })
    expect(messages(asOutputs(withTable(ok)))).toEqual([])
    expect(messages(withTable(ok))).toEqual(['Column "ok" in Table "t" is a validation, which only a True/false output can be'])
    expect(messages(asOutputs(withTable({ ...ok, type: "str" })))).toEqual(['Column "ok" in Table "t" is a validation, which only a True/false output can be'])
    expect(messages(asOutputs(withTable({ ...ok, required: true })))).toEqual(['Column "ok" in Table "t" is a validation, which takes no required: it must hold true'])
    expect(messages(asOutputs(withTable({ ...ok, validation: false })))).toEqual([`Column "ok" in Table "t" holds a validation's message and is no validation`])
  })

  it("changes a column's type, dropping the rules the new type cannot have", () => {
    let spec = withTable(
      column("value", {
        type: "float",
        min: 1,
        max: 5,
        options: ["1", "2"],
        options_source: { file: "bands.csv", column: "band" },
        number_format: "percent",
        decimal_places: 1,
        use_grouping: false,
      }),
    )

    // Between Decimal and Integer, a number keeps its range, its allowed values, the file
    // they came from, and its format.
    spec = changeSchemaColumnType(spec, "t", "value", "int")
    expect(spec.schema.tables[0].inputs[0]).toMatchObject({
      type: "int",
      min: 1,
      max: 5,
      options: ["1", "2"],
      options_source: { file: "bands.csv", column: "band" },
      number_format: "percent",
      decimal_places: 1,
      use_grouping: false,
    })
    spec = changeSchemaColumnType(spec, "t", "value", "str")
    expect(spec.schema.tables[0].inputs[0]).toMatchObject({
      type: "str",
      min: null,
      max: null,
      options: ["1", "2"],
      number_format: "general",
      decimal_places: null,
      use_grouping: true,
    })
    spec = changeSchemaColumnType(spec, "t", "value", "date")
    expect(spec.schema.tables[0].inputs[0]).toMatchObject({ type: "date", options: [], options_source: null })
    spec = changeSchemaColumnType(spec, "t", "value", "int")
    expect(spec.schema.tables[0].inputs[0]).toMatchObject({ type: "int", min: null, max: null, options: [] })

    // A default is text, kept between the types that take text, or a tick, kept while a
    // tick box stays one.
    spec = updateSchemaColumn(spec, "t", "value", { default_value: "5" })
    spec = changeSchemaColumnType(spec, "t", "value", "str")
    expect(spec.schema.tables[0].inputs[0].default_value).toBe("5")
    spec = changeSchemaColumnType(spec, "t", "value", "bool")
    expect(spec.schema.tables[0].inputs[0].default_value).toBe("")
    spec = updateSchemaColumn(spec, "t", "value", { default_value: true })
    spec = changeSchemaColumnType(spec, "t", "value", "date")
    expect(spec.schema.tables[0].inputs[0].default_value).toBe("")
    // A date's box shows a day alone: text that is not one goes as the column becomes a
    // Date, and a day stays.
    spec = updateSchemaColumn(changeSchemaColumnType(spec, "t", "value", "str"), "t", "value", { default_value: "not-a-date" })
    spec = changeSchemaColumnType(spec, "t", "value", "date")
    expect(spec.schema.tables[0].inputs[0].default_value).toBe("")
    spec = updateSchemaColumn(changeSchemaColumnType(spec, "t", "value", "str"), "t", "value", { default_value: "2026-01-01" })
    spec = changeSchemaColumnType(spec, "t", "value", "date")
    expect(spec.schema.tables[0].inputs[0].default_value).toBe("2026-01-01")
  })

  it("checks an input column's rules, which an output table ignores", () => {
    const spec = withTable(
      column("value", { type: "float", min: 10, max: 5 }),
      column("year", { type: "int", options: ["2020", "2020.5"], options_source: { file: "years.csv", column: "year" } }),
      column("deductible", { type: "float", options: ["500", "1e3", "lots"], options_source: { file: "deductibles.csv", column: "deductible" } }),
      column("table_index", { type: "int", index: "numbered", min: 10, max: 5 }),
      // Allowed values come from a params file: ones typed in, as an older form holds them, do not.
      column("state", { options: ["CA", "NY"] }),
    )

    expect(messages(spec)).toEqual([
      'Column "value" in Table "t" has a minimum above its maximum',
      `Column "year" in Table "t" allows "2020.5", which isn't a whole number`,
      `Column "deductible" in Table "t" allows "lots", which isn't a number`,
      'Column "state" in Table "t" has allowed values typed in, not read from a params file',
    ])
    // Outputs take no rules but Required: the same columns among a table's outputs are no problem.
    expect(messages(asOutputs(spec))).toEqual([])
  })

  it("tells an Integer's allowed value is whole from its digits, as the server does", () => {
    // Never from a rounded Number, which takes 1234567890123456789.5 for a whole number.
    const spec = withTable(
      column("policy_number", { type: "int", options: ["1234567890123456789.0", "1234567890123456789.5"], options_source: { file: "numbers.csv", column: "policy_number" } }),
    )
    expect(messages(spec)).toEqual([`Column "policy_number" in Table "t" allows "1234567890123456789.5", which isn't a whole number`])
  })

  it("reads a number column's allowed values as its cells and the server read them", () => {
    const spec = withTable(
      column("limit", { type: "float", options: ["1,000", "$2,500.50", "0x10"], options_source: { file: "limits.csv", column: "limit" } }),
      column("years", { type: "int", options: ["3", "5.0", "1e3"], options_source: { file: "years.csv", column: "years" } }),
    )

    // `1,000` is priced as 1000, so it is a number; `0x10` fails as a cell, so it is not.
    expect(messages(spec)).toEqual([`Column "limit" in Table "t" allows "0x10", which isn't a number`])
  })

  it("checks a one-row input column's default against its rules, as a cell typed into it is", () => {
    const spec = withTable(
      column("value", { type: "float", min: 10, default_value: "5" }),
      column("years", { type: "int", default_value: "2.5" }),
      column("cover", { options: ["ACV", "RC"], options_source: { file: "covers.csv", column: "cover" }, default_value: "New" }),
      column("smoker", { type: "bool", default_value: "yes" }),
      column("name", { default_value: true }),
      // Kept: a number as the server reads one, an allowed value, a tick, a blank or an unticked box.
      column("limit", { type: "float", min: 0, default_value: "£250,000" }),
      column("basis", { options: ["ACV", "RC"], options_source: { file: "covers.csv", column: "cover" }, default_value: "RC" }),
      column("vat", { type: "bool", default_value: true }),
      column("note", { required: true, default_value: " " }),
      column("flag", { type: "bool", default_value: false }),
      column("expiry", { type: "date", default_value: "2026-12-31" }),
      // Refused: a Date's default that is not a day, as a hand-edited file may hold.
      column("inception", { type: "date", default_value: "2026-02-30" }),
    )

    expect(messages(spec)).toEqual([
      'Column "value" in Table "t" has a default its rules refuse: At least 10',
      'Column "years" in Table "t" has a default its rules refuse: Not a whole number',
      'Column "cover" in Table "t" has a default its rules refuse: Not one of the allowed values',
      'Column "smoker" in Table "t" has a default its rules refuse: Not a tick',
      'Column "name" in Table "t" has a default its rules refuse: Not text',
      'Column "inception" in Table "t" has a default its rules refuse: Not a date',
    ])
    // An output takes no default to check, as it takes no rules.
    expect(messages(asOutputs(spec))).toEqual([])
  })
})

describe("columns", () => {
  it("inserts and moves columns within a block", () => {
    let spec = withTable(...createSchemaTable(blank()).inputs, column("a"), column("b"), column("c"))
    const names = () => spec.schema.tables[0].inputs.slice(2).map((c) => c.name)

    spec = addSchemaColumn(spec, "t", "inputs", column("x"), 3)
    expect(names()).toEqual(["a", "x", "b", "c"])
    spec = moveSchemaColumn(spec, "t", "a", "inputs", 5)
    expect(names()).toEqual(["x", "b", "c", "a"])

    // A many-row table's index stays first after the identity: it is not moved, and nothing is moved above it.
    spec = setSchemaTableRows(spec, "t", "many")
    expect(names()).toEqual(["table_index", "x", "b", "c", "a"])
    expect(moveSchemaColumn(spec, "t", "table_index", "inputs", 4)).toBe(spec)
    expect(moveSchemaColumn(spec, "t", "b", "inputs", 2)).toBe(spec)
    spec = moveSchemaColumn(spec, "t", "b", "inputs", 3)
    expect(names()).toEqual(["table_index", "b", "x", "c", "a"])
  })

  it("keeps the quote's identity first and locked, the index after it", () => {
    let spec = addSchemaTable(blank(), { ...createSchemaTable(blank()), name: "t", rows: "many" })
    spec = addSchemaColumn(spec, "t", "inputs", column("a"))
    spec = addSchemaColumn(spec, "t", "inputs", column("b"))
    const names = () => spec.schema.tables[0].inputs.map((c) => c.name)

    // The index came with the first input, after the identity.
    expect(names()).toEqual(["quote_reference", "quote_option", "table_index", "a", "b"])
    expect(identityCount(spec.schema.tables[0])).toBe(2)
    // Nothing moves, retypes, renames, marks or removes the identity, and nothing goes above it or the index.
    expect(moveSchemaColumn(spec, "t", "quote_option", "inputs", 3)).toBe(spec)
    expect(moveSchemaColumn(spec, "t", "quote_option", "outputs", 0)).toBe(spec)
    expect(moveSchemaColumn(spec, "t", "a", "inputs", 0)).toBe(spec)
    expect(moveSchemaColumn(spec, "t", "b", "inputs", 2)).toBe(spec)
    expect(changeSchemaColumnType(spec, "t", "quote_option", "float")).toBe(spec)
    expect(updateSchemaColumn(spec, "t", "quote_reference", { name: "ref", label: "Ref", type: "int" })).toBe(spec)
    expect(removeSchemaColumn(spec, "t", "quote_reference")).toBe(spec)
    // The index never moves, nor leaves the inputs.
    expect(moveSchemaColumn(spec, "t", "table_index", "inputs", 4)).toBe(spec)
    expect(moveSchemaColumn(spec, "t", "table_index", "outputs", 0)).toBe(spec)
    spec = moveSchemaColumn(spec, "t", "b", "inputs", 3)
    expect(names()).toEqual(["quote_reference", "quote_option", "table_index", "b", "a"])
  })

  it("moves columns between blocks, clearing input rules and sample values on outputs and carrying the index with the last input", () => {
    const values = { options: ["AOP", "EQ"], options_source: { file: "perils.csv", column: "peril" } }
    let spec = addSchemaTable(blank(), { ...createSchemaTable(blank()), name: "t", rows: "many" })
    spec = addSchemaColumn(spec, "t", "inputs", column("peril", values))
    spec = addSchemaColumn(spec, "t", "inputs", column("limit", { type: "float", required: true, min: 1, max: 9 }))
    spec = addSchemaColumn(spec, "t", "outputs", column("premium", { type: "float" }))
    spec = withSampleCell(spec, "t", 0, "limit", "5")
    // The index renamed for what the rows are, a rename like any column's.
    spec = updateSchemaColumn(spec, "t", "table_index", { name: "peril_number" })
    const blocks = () => [spec.schema.tables[0].inputs.map((c) => c.name), spec.schema.tables[0].outputs.map((c) => c.name)]

    spec = moveSchemaColumn(spec, "t", "limit", "outputs", 0)
    expect(blocks()).toEqual([["quote_reference", "quote_option", "peril_number", "peril"], ["limit", "premium"]])
    // Required stays, which marking a quote final checks in an output too.
    expect(spec.schema.tables[0].outputs[0]).toMatchObject({ required: true, min: null, max: null, default_value: "" })
    expect(spec.sample).toEqual({ t: [{}] })
    spec = moveSchemaColumn(spec, "t", "peril", "outputs", 2)
    expect(spec.schema.tables[0].outputs.find((c) => c.name === "peril")).toMatchObject({ options: [], options_source: null, index: null })

    // The last typed input gone to the outputs: no input side, the identity and then the index, its name kept, heading the
    // outputs, and no rows in the sample, which holds input tables' alone
    // and whose save refuses any other's.
    expect(blocks()).toEqual([[], ["quote_reference", "quote_option", "peril_number", "limit", "premium", "peril"]])
    expect(spec.schema.tables[0].outputs[2]).toMatchObject({ name: "peril_number", type: "int", index: "numbered" })
    expect(tablePorts(spec.schema.tables[0])).toEqual(["t_output"])
    expect(spec.sample).toEqual({})
    expect(messages(spec)).toEqual([])
    expect(tableIndex(spec.schema.tables[0])?.name).toBe("peril_number")
    // The index moves only with the blocks, and nothing goes above it among the outputs.
    expect(moveSchemaColumn(spec, "t", "peril_number", "outputs", 5)).toBe(spec)
    expect(moveSchemaColumn(spec, "t", "peril_number", "inputs", 0)).toBe(spec)
    expect(moveSchemaColumn(spec, "t", "peril", "outputs", 2)).toBe(spec)

    // The same renamed index and the identity come back to the inputs' head.
    spec = moveSchemaColumn(spec, "t", "peril", "inputs", 0)
    expect(blocks()).toEqual([["quote_reference", "quote_option", "peril_number", "peril"], ["limit", "premium"]])
    expect(tableIndex(spec.schema.tables[0])).toMatchObject({ name: "peril_number", index: "numbered" })
    // A place past the end of the block it goes to is none.
    expect(moveSchemaColumn(spec, "t", "limit", "inputs", 9)).toBe(spec)
  })

  it("gives every many-row table its index as it switches to many rows, an empty one too, and takes it as it switches to one row", () => {
    let spec = addSchemaTable(blank(), { ...createSchemaTable(blank()), name: "t" })
    spec = addSchemaColumn(spec, "t", "inputs", column("item"))
    const names = () => spec.schema.tables[0].inputs.map((c) => c.name)
    expect(names()).toEqual(["quote_reference", "quote_option", "item"])
    spec = setSchemaTableRows(spec, "t", "many")
    expect(names()).toEqual(["quote_reference", "quote_option", "table_index", "item"])
    spec = withSampleCell(spec, "t", 1, "item", "x")
    // Its last input gone, the index stays among its inputs, after the identity.
    spec = removeSchemaColumn(spec, "t", "item")
    expect(names()).toEqual(["quote_reference", "quote_option", "table_index"])
    // Its rows go from the sample with its last typed input, so the form saves; the index alone makes no port.
    expect(spec.sample).toEqual({})
    expect(tablePorts(spec.schema.tables[0])).toEqual([])
    // The index stays, and only Integer and Text are offered.
    expect(removeSchemaColumn(spec, "t", "table_index")).toBe(spec)
    expect(changeSchemaColumnType(spec, "t", "table_index", "float")).toBe(spec)
    expect(tableIndex(changeSchemaColumnType(spec, "t", "table_index", "str").schema.tables[0])?.type).toBe("str")
    spec = setSchemaTableRows(spec, "t", "one")
    expect(names()).toEqual(["quote_reference", "quote_option"])

    // A table with no column of its own switched to many rows gets its index at once, among its inputs.
    let empty = addSchemaTable(blank(), { ...createSchemaTable(blank()), name: "e" })
    empty = setSchemaTableRows(empty, "e", "many")
    expect(empty.schema.tables[0]).toMatchObject({ inputs: [{ name: "quote_reference" }, { name: "quote_option" }, { name: "table_index", type: "int", index: "numbered" }], outputs: [] })
    expect(tablePorts(empty.schema.tables[0])).toEqual([])
    // The operation on its own, as the editor's edits end with it.
    const bare = { ...spec, schema: { tables: [{ ...spec.schema.tables[0], rows: "many" as const, inputs: [column("item")], outputs: [] }] } }
    expect(withIndexAsNeeded(bare, "t").schema.tables[0].inputs.map((c) => c.name)).toEqual(["table_index", "item"])
  })

  it("moves an empty many-row table's renamed index to its outputs with its first output, and back to its inputs as that output goes", () => {
    let spec = addSchemaTable(blank(), { ...createSchemaTable(blank()), name: "t" })
    spec = setSchemaTableRows(spec, "t", "many")
    spec = updateSchemaColumn(spec, "t", "table_index", { name: "peril_number", label: "Peril" })
    const blocks = () => [spec.schema.tables[0].inputs.map((c) => c.name), spec.schema.tables[0].outputs.map((c) => c.name)]
    expect(blocks()).toEqual([["quote_reference", "quote_option", "peril_number"], []])

    // Its first output makes it a table of outputs alone: the identity and the index, its name and label kept, head the outputs.
    spec = addSchemaColumn(spec, "t", "outputs", column("premium", { type: "float" }))
    expect(blocks()).toEqual([[], ["quote_reference", "quote_option", "peril_number", "premium"]])
    expect(spec.schema.tables[0].outputs[2]).toMatchObject({ index: "numbered", label: "Peril" })
    expect(tablePorts(spec.schema.tables[0])).toEqual(["t_output"])

    // That output removed, the same index goes back among the inputs with the identity, and the table has neither port.
    spec = removeSchemaColumn(spec, "t", "premium")
    expect(blocks()).toEqual([["quote_reference", "quote_option", "peril_number"], []])
    expect(spec.schema.tables[0].inputs[2]).toMatchObject({ index: "numbered", label: "Peril" })
    expect(tablePorts(spec.schema.tables[0])).toEqual([])
  })

  it("moves a table of outputs alone's index back to its inputs as it gains a typed input", () => {
    let spec = addSchemaTable(blank(), { ...createSchemaTable(blank()), name: "t" })
    spec = setSchemaTableRows(spec, "t", "many")
    spec = addSchemaColumn(spec, "t", "outputs", column("peril"))
    spec = addSchemaColumn(spec, "t", "outputs", column("premium", { type: "float" }))
    spec = setIndexKind(spec, "t", "typed")
    const blocks = () => [spec.schema.tables[0].inputs.map((c) => c.name), spec.schema.tables[0].outputs.map((c) => c.name)]
    expect(blocks()).toEqual([[], ["quote_reference", "quote_option", "table_index", "peril", "premium"]])

    spec = addSchemaColumn(spec, "t", "inputs", column("limit", { type: "float" }))
    expect(blocks()).toEqual([["quote_reference", "quote_option", "table_index", "limit"], ["peril", "premium"]])
    expect(tableIndex(spec.schema.tables[0])?.index).toBe("typed")
    expect(tableIndex(spec.schema.tables[0])?.name).toEqual("table_index")
    expect(tablePorts(spec.schema.tables[0])).toEqual(["t_input", "t_output"])
  })

  it("moves a table, Haute's quote_details table staying first", () => {
    let spec = addSchemaTable(addSchemaTable(addSchemaTable(blank(), table("a")), table("b")), table("c"))
    const names = () => spec.schema.tables.map((t) => t.name)

    spec = moveSchemaTable(spec, 0, 2)
    expect(names()).toEqual(["b", "c", "a"])
    expect(moveSchemaTable(spec, 1, 1)).toBe(spec)
    expect(() => moveSchemaTable(spec, 0, 3)).toThrow("the schema has 3 tables")

    // quote_details stays first: it is not moved, and nothing is moved above it.
    spec = { ...spec, schema: { tables: [table("quote_details"), ...spec.schema.tables] } }
    expect(moveSchemaTable(spec, 0, 2)).toBe(spec)
    expect(moveSchemaTable(spec, 3, 0)).toBe(spec)
    spec = moveSchemaTable(spec, 3, 1)
    expect(names()).toEqual(["quote_details", "a", "b", "c"])
  })

  it("makes an index an Integer named table_index, named apart from the table's other columns", () => {
    const index = createIndexColumn(withTable(column("item")), "t")
    expect([index.name, index.type, index.index]).toEqual(["table_index", "int", "numbered"])
    expect(createIndexColumn(setSchemaTableRows(withTable(column("item")), "t", "many"), "t").name).toBe("table_index_2")
  })

  it("changes how the index gets its values, clearing only settings the next kind cannot hold", () => {
    const values = { options: ["AOP", "EQ"], options_source: { file: "perils.csv", column: "peril" } }
    let spec = setSchemaTableRows(withTable(column("limit")), "t", "many")
    spec = updateSchemaColumn(spec, "t", "table_index", { name: "peril", type: "str", label: "Peril" })
    expect(setIndexKind(spec, "t", "numbered")).toBe(spec)
    spec = setIndexKind(spec, "t", "typed")
    spec = updateSchemaColumn(spec, "t", "peril", { placeholder: "Type a peril" })
    expect(tableIndex(spec.schema.tables[0])).toMatchObject({ index: "typed", placeholder: "Type a peril" })
    spec = setIndexKind(spec, "t", "values")
    expect(tableIndex(spec.schema.tables[0])).toMatchObject({ name: "peril", type: "str", label: "Peril", index: "values", placeholder: "" })
    expect(messages(spec)).toEqual(["t.peril gives a row for each value, so it needs allowed values from a params file"])
    spec = updateSchemaColumn(spec, "t", "peril", values)
    expect(messages(spec)).toEqual([])
    expect(messages(updateSchemaColumn(spec, "t", "peril", { options: ["\u{20000}".repeat(183)] }))).toEqual([])
    expect(messages(updateSchemaColumn(spec, "t", "peril", { options: ["\u{20000}".repeat(184)] }))).toEqual([
      `t.peril's allowed value "${"\u{20000}".repeat(40)}" is longer than 366 UTF-16 code units, the longest a Text index holds: correct the params file`,
    ])
    expect(tableIndex(changeSchemaColumnType(spec, "t", "peril", "int").schema.tables[0])).toMatchObject({ ...values, type: "int", index: "values" })
    expect(changeSchemaColumnType(spec, "t", "peril", "date")).toBe(spec)
    spec = setIndexKind(spec, "t", "numbered")
    expect(tableIndex(spec.schema.tables[0])).toMatchObject({ name: "peril", type: "str", label: "Peril", index: "numbered", options: [], options_source: null })
    expect(tableIndex(setSchemaTableRows(spec, "t", "one").schema.tables[0])).toBeNull()
  })

  it.each(["numbered", "typed", "values"] as const)("refuses settings the %s index cannot hold", (kind) => {
    const spec = setIndexKind(setSchemaTableRows(withTable(column("limit")), "t", "many"), "t", kind)
    const refused: Partial<SchemaColumn>[] = [
      { required: true }, { min: 0 }, { max: 10 }, { default_value: "1" }, { type: "float" }, { index: null },
      ...(kind === "typed" ? [] : [{ placeholder: "Item" }]),
      ...(kind === "values" ? [] : [{ options: ["1"] }, { options_source: { file: "items.csv", column: "item" } }]),
    ]
    for (const patch of refused) expect(updateSchemaColumn(spec, "t", "table_index", patch)).toBe(spec)
  })

  it("refuses to edit a table or column that is not in the schema", () => {
    expect(() => updateSchemaTable(blank(), "missing", { name: "x" })).toThrow("no table missing")
    expect(() => updateSchemaColumn(withTable(), "t", "missing", { name: "x" })).toThrow("no column missing")
  })
})

describe("what the sheets show", () => {
  /** Policy details (one row) shown by a Collection, equipment (many rows) by a Table, in the sheet's one section, with a sample. */
  const sheet = (): FormSpec => {
    let spec = addSchemaTable(blank(), table("policy", { inputs: [column("state")] }))
    spec = addSchemaTable(
      spec,
      table("equipment", {
        rows: "many",
        inputs: [column("table_index", { type: "int", index: "numbered" }), column("item"), column("value", { type: "float" })],
      }),
    )
    spec = {
      ...spec,
      pages: [
        {
          id: "p",
          title: "Sheet 1",
          width: 1280,
          show_when: { match: "all", conditions: [] },
          sections: [
            section("s", "Section 1", 560, [
              { name: "w_boxes", id: "w_boxes", type: "collection", x: 0, y: 0, w: 720, h: 120, title: "Policy", columns: 3, ...COLLECTION_OPTIONS, fields: [{ table: "policy", column: "state" }], show_when: { match: "all", conditions: [] } },
              { name: "w_grid",
                id: "w_grid",
                type: "tableInput",
                x: 0,
                y: 160,
                w: 720,
                h: 200,
                title: "Equipment",
                rows: 3,
                ...TABLE_OPTIONS,
                fields: [{ table: "equipment", column: "item" }, { table: "equipment", column: "value" }],
                show_when: { match: "all", conditions: [] },
              },
            ]),
          ],
        },
      ],
      sample: {
        policy: [{ state: "NY" }],
        equipment: [{ item: "A", value: "100" }, { item: "B" }],
      },
    }
    return spec
  }
  const fields = (spec: FormSpec, widgetId: string) =>
    widgetsOf(spec).filter(showsFields).find((widget) => widget.id === widgetId)?.fields.map((field) => field.column)

  it("never offers the quote's identity to the sheets: no condition tests it and no Chart plots it", () => {
    let spec = addSchemaTable(blank(), { ...createSchemaTable(blank()), name: "t", rows: "many" })
    spec = addSchemaColumn(spec, "t", "outputs", column("value", { type: "float" }))
    const [t] = spec.schema.tables

    expect(testableColumns(t).map((c) => c.name)).toEqual(["value"])
    expect([...t.inputs, ...t.outputs].filter((c) => plottable(t, c)).map((c) => c.name)).toEqual(["value"])
  })

  it("finds the widgets showing a table or a column, and the column a field names", () => {
    const spec = sheet()

    expect(fieldUses(spec, "equipment").map((w) => w.id)).toEqual(["w_grid"])
    expect(fieldUses(spec, "equipment", "value").map((w) => w.id)).toEqual(["w_grid"])
    expect(fieldUses(spec, "policy", "missing")).toEqual([])
    expect(fieldColumn(spec, { table: "equipment", column: "value" })?.column.name).toBe("value")
    expect(fieldColumn(spec, { table: "gone", column: "x" })).toBeNull()
  })

  it("removing a column takes it out of the widgets that show it, and out of the sample", () => {
    const spec = removeSchemaColumn(sheet(), "equipment", "value")

    expect(fields(spec, "w_grid")).toEqual(["item"])
    expect(spec.sample.equipment).toEqual([{ item: "A" }, { item: "B" }])
  })

  it("removing a table takes its columns out of the widgets, and its rows out of the sample", () => {
    const spec = removeSchemaTable(sheet(), "policy")

    expect(spec.schema.tables.map((t) => t.name)).toEqual(["equipment"])
    expect(fields(spec, "w_boxes")).toEqual([])
    expect(Object.keys(spec.sample)).toEqual(["equipment"])
  })

  it("carries a rename, a removal and a move between the blocks to the version the sample changes", () => {
    const previous = {
      inputs: { policy: { state: "NY" }, equipment: [{ table_index: 1, item: "A", value: 100 }, { table_index: 2, item: "B", value: null }] },
      outputs: { equipment: [{ table_index: 1, premium: 20 }, { table_index: 2, premium: null }], pricing: { total: 20 } },
    }
    const spec = { ...sheet(), previous }

    expect(updateSchemaTable(spec, "equipment", { name: "plant" }).previous).toEqual({
      inputs: { policy: previous.inputs.policy, plant: previous.inputs.equipment },
      outputs: { pricing: previous.outputs.pricing, plant: previous.outputs.equipment },
    })
    expect(updateSchemaColumn(spec, "equipment", "value", { name: "sum_insured" }).previous?.inputs.equipment).toEqual([{ table_index: 1, item: "A", sum_insured: 100 }, { table_index: 2, item: "B", sum_insured: null }])
    expect(removeSchemaColumn(spec, "policy", "state").previous?.inputs).toEqual({ equipment: previous.inputs.equipment })
    expect(removeSchemaTable(spec, "equipment").previous).toEqual({ inputs: { policy: previous.inputs.policy }, outputs: { pricing: previous.outputs.pricing } })
    // Each value goes with its column to the row of the same index, as the store keeps them together.
    const moved = moveSchemaColumn(spec, "equipment", "value", "outputs", 0)
    expect(moved.previous?.inputs.equipment).toEqual([{ table_index: 1, item: "A" }, { table_index: 2, item: "B" }])
    expect(moved.previous?.outputs.equipment).toEqual([{ table_index: 1, premium: 20, value: 100 }, { table_index: 2, premium: null, value: null }])
    const end = moved.schema.tables.find((each) => each.name === "equipment")?.inputs.length ?? 0
    expect(moveSchemaColumn(moved, "equipment", "value", "inputs", end).previous?.inputs).toEqual(previous.inputs)
    // The first column of its block takes its rows, or its one row, with it, and a block left empty goes.
    const alone = moveSchemaColumn(spec, "policy", "state", "outputs", 0).previous
    expect(alone?.inputs).toEqual({ equipment: previous.inputs.equipment })
    expect(alone?.outputs.policy).toEqual({ state: "NY" })
    const unpriced = { ...spec, previous: { inputs: previous.inputs, outputs: {} } }
    expect(moveSchemaColumn(unpriced, "equipment", "value", "outputs", 0).previous?.outputs.equipment).toEqual([{ table_index: 1, value: 100 }, { table_index: 2, value: null }])
    // A name its rows hold a value under takes no other column's, as the sample's does not.
    const kept = { ...spec, previous: { ...previous, inputs: { ...previous.inputs, policy: { state: "NY", region: "East" } } } }
    expect(updateSchemaColumn(kept, "policy", "state", { name: "region" })).toBe(kept)
    expect(spec.previous).toEqual(previous)
  })

  it("keeps a table's part of the version a list or one row through a move, though the table's rows changed since, so pricing still refuses it", () => {
    const previous = { inputs: { policy: { state: "NY" }, equipment: [{ table_index: 1, item: "A", value: 60 }, { table_index: 2, item: "B", value: 40 }] }, outputs: {} }
    const spec = { ...sheet(), previous }

    let one = setSchemaTableRows(spec, "equipment", "one")
    for (const name of ["item", "value"]) one = moveSchemaColumn(one, "equipment", name, "outputs", 0)
    expect(one.previous?.inputs).toEqual({ policy: { state: "NY" } })
    expect(one.previous?.outputs.equipment).toEqual([{ item: "A", value: 60 }, { item: "B", value: 40 }])
    const many = moveSchemaColumn(setSchemaTableRows(spec, "policy", "many"), "policy", "state", "outputs", 0)
    expect(many.previous?.outputs.policy).toEqual({ state: "NY" })
  })

  describe("a column moved between the blocks of a version in any shape", () => {
    const one = (column: string) => ({ [column]: 1 })
    const list = (column: string) => [{ table_index: 1, [column]: 1 }, { table_index: 2, [column]: 2 }]
    const parts = { absent: () => undefined, "one row": one, "a list": list }
    const shapes = Object.keys(parts) as (keyof typeof parts)[]
    const cases = (["one", "many"] as const).flatMap((rows) => shapes.flatMap((from) => shapes.map((to) => ({ rows, from, to }))))
    /** Every value the version holds of the table but its index, by column. */
    const values = (spec: FormSpec) =>
      [spec.previous?.inputs.equipment, spec.previous?.outputs.equipment]
        .flat()
        .flatMap((row) => Object.entries((row ?? {}) as Record<string, unknown>))
        .filter(([name]) => name !== "table_index")
        .map(([name, value]) => `${name} ${value}`)
        .sort()

    it.each(cases)("of a table of $rows, $from moved to $to, loses no value and folds no list", ({ rows, from, to }) => {
      const table = { ...parts }
      const inputs = table[from]("value")
      const outputs = table[to]("premium")
      const previous = { inputs: inputs === undefined ? {} : { equipment: inputs }, outputs: outputs === undefined ? {} : { equipment: outputs } }
      const spec = { ...setSchemaTableRows(sheet(), "equipment", rows), previous }

      const moved = moveSchemaColumn(spec, "equipment", "value", "outputs", 0)

      expect(values(moved)).toEqual(values(spec))
      const held = moved.previous?.outputs.equipment
      if (inputs === undefined && outputs === undefined) expect(held).toBeUndefined()
      else expect(Array.isArray(held)).toBe(Array.isArray(inputs) || Array.isArray(outputs))
      if (inputs === undefined) expect(held).toEqual(outputs)
    })
  })

  it("loses no value of the version, and parts no row's, through any four changes of a table's rows and blocks", () => {
    const pairs = [{ value: 100, premium: 20 }, { value: 200, premium: 40 }]
    const start: FormSpec = {
      ...addSchemaColumn(sheet(), "equipment", "outputs", column("premium", { type: "float" })),
      previous: {
        inputs: { equipment: pairs.map(({ value }, at) => ({ table_index: at + 1, value })) },
        outputs: { equipment: pairs.map(({ premium }, at) => ({ table_index: at + 1, premium })) },
      },
    }
    const end = (spec: FormSpec, block: "inputs" | "outputs") => spec.schema.tables.find((each) => each.name === "equipment")?.[block].length ?? 0
    const changes: ((spec: FormSpec) => FormSpec)[] = [
      (spec) => setSchemaTableRows(spec, "equipment", "one"),
      (spec) => setSchemaTableRows(spec, "equipment", "many"),
      ...["value", "premium"].flatMap((name) =>
        (["inputs", "outputs"] as const).map((block) => (spec: FormSpec) => moveSchemaColumn(spec, "equipment", name, block, end(spec, block)))),
    ]
    const rowsOf = (spec: FormSpec) =>
      [spec.previous?.inputs.equipment, spec.previous?.outputs.equipment].flat().filter((row) => row !== undefined) as Record<string, unknown>[]
    const held = (spec: FormSpec, name: string) => rowsOf(spec).flatMap((row) => (name in row ? [row[name]] : []))

    let specs = [start]
    for (let depth = 0; depth < 4; depth += 1) {
      specs = specs.flatMap((spec) => changes.map((change) => change(spec)))
      for (const spec of specs) {
        expect(held(spec, "value")).toEqual([100, 200])
        expect(held(spec, "premium")).toEqual([20, 40])
        for (const { value, premium } of rowsOf(spec)) if (value !== undefined && premium !== undefined) expect(pairs).toContainEqual({ value, premium })
      }
    }
    expect(specs).toHaveLength(6 ** 4)
  })

  it("starts the sample again with no version to change, and prices one changing another as another sample", () => {
    const fresh = newQuoteSample(sheet())
    const previous = { inputs: {}, outputs: { equipment: [] } }
    const changing = { ...fresh, previous }

    expect(isNewQuoteSample(fresh)).toBe(true)
    expect(isNewQuoteSample(changing)).toBe(false)
    expect(newQuoteSample(changing)).toEqual(fresh)
    expect(pricingBasis(changing)).not.toBe(pricingBasis(fresh))
  })

  it("renames a table or a column in every use of its old name, and refuses a name taken whatever its case", () => {
    const state = { table: "policy", column: "state" }
    const value = { table: "equipment", column: "value" }
    let spec = setColumnLook(sheet(), "w_grid", value, { bold: true })
    spec = setSectionShowWhen(spec, "s", { match: "all", conditions: [{ ...state, op: "equals", values: ["NY"], field: null, days: 0 }] })
    spec = addWidget(spec, "s", { ...createWidget("chart", { x: 0, y: 400, w: 480, h: 120 }, spec), id: "w_chart", fields: [value], category: { table: "equipment", column: "item" } })
    const grid = (form: FormSpec) => findWidget(form, "w_grid")!.widget as Extract<Widget, { type: "tableInput" }>
    const charted = (form: FormSpec) => findWidget(form, "w_chart")!.widget as ChartWidget
    const shown = (form: FormSpec) => form.pages[0].sections[0].show_when.conditions

    // A column: its fields, its look, a Chart's fields and category, and its sample values follow it.
    const sumInsured = updateSchemaColumn(spec, "equipment", "value", { name: "sum_insured" })
    expect(fields(sumInsured, "w_grid")).toEqual(["item", "sum_insured"])
    expect(grid(sumInsured).column_looks.map((look) => look.column)).toEqual(["sum_insured"])
    expect(charted(sumInsured).fields).toEqual([{ table: "equipment", column: "sum_insured" }])
    expect(sumInsured.sample.equipment).toEqual([{ item: "A", sum_insured: "100" }, { item: "B" }])
    expect(charted(updateSchemaColumn(spec, "equipment", "item", { name: "plant" })).category).toEqual({ table: "equipment", column: "plant" })
    // A table: its fields, the conditions on it and its sample rows follow it.
    const cover = updateSchemaTable(spec, "policy", { name: "cover" })
    expect(findWidget(cover, "w_boxes")!.widget).toMatchObject({ fields: [{ table: "cover", column: "state" }] })
    expect(shown(cover)).toEqual([{ table: "cover", column: "state", op: "equals", values: ["NY"], field: null, days: 0 }])
    expect(cover.sample).toEqual({ equipment: spec.sample.equipment, cover: [{ state: "NY" }] })

    // Onto another's name, whatever its case, nothing changes; its own in another case is a rename.
    expect(updateSchemaTable(spec, "policy", { name: "Equipment" })).toBe(spec)
    expect(updateSchemaColumn(spec, "equipment", "value", { name: "ITEM" })).toBe(spec)
    expect(updateSchemaTable(spec, "policy", { name: "Policy" }).schema.tables.map((t) => t.name)).toEqual(["Policy", "equipment"])
    // Onto a name the sample holds a kept value under, nothing changes either, rather than one value lost.
    const kept = { ...spec, sample: { ...spec.sample, equipment: [{ item: "A", value: "100", colour: "red" }] } }
    expect(sampleHolds(kept, "equipment", "colour")).toBe(true)
    expect(updateSchemaColumn(kept, "equipment", "value", { name: "colour" })).toBe(kept)
  })

  it("leaves its input untouched", () => {
    const before = sheet()
    const snapshot = JSON.stringify(before)

    removeSchemaTable(before, "policy")
    updateSchemaColumn(before, "policy", "state", { name: "region" })
    removeSpacer(addSpacer(before, "w_boxes"), "w_boxes", 1)
    toggleField(addSpacer(before, "w_boxes"), "w_boxes", { table: "policy", column: "state" })
    moveInOrder(before, "w_grid", 0, 1)

    expect(JSON.stringify(before)).toBe(snapshot)
  })

  it("names new sheets uniquely, each as wide as the last and holding one section 560 tall, renames them, and keeps the last one", () => {
    let spec = blank()
    const second = createPage(spec)
    expect(second.title).toBe("Sheet 2")
    expect(second.width).toBe(1280)
    // The whole sheet is one section until another is added.
    expect(second.sections).toEqual([
      { id: expect.stringMatching(/^section_/), title: "Section 1", height: 560, show_when: { match: "all", conditions: [] }, collapse: "never", description: "", widgets: [] },
    ])
    spec = addPage(spec, second)
    spec = renamePage(spec, second.id, "Equipment")
    expect(spec.pages.map((page) => page.title)).toEqual(["Sheet 1", "Equipment"])
    expect(createPage(spec).title).toBe("Sheet 3")
    expect(createPage(setPageWidth(spec, second.id, 1600)).width).toBe(1600)
    expect(createPage(setPageWidth(spec, "p", 1600)).width).toBe(1280)

    spec = removePage(spec, "p")
    expect(spec.pages.map((page) => page.id)).toEqual([second.id])
    expect(() => removePage(spec, second.id)).toThrow("The last sheet cannot be removed")
  })

  it("moves a sheet to another place in the tabs' order, a move to where it is changing nothing", () => {
    const spec = [createPage, createPage].reduce((current, create) => addPage(current, create(current)), blank())
    const titles = (form: FormSpec) => form.pages.map((page) => page.title)
    expect(titles(spec)).toEqual(["Sheet 1", "Sheet 2", "Sheet 3"])

    expect(titles(movePage(spec, 0, 2))).toEqual(["Sheet 2", "Sheet 3", "Sheet 1"])
    expect(titles(movePage(spec, 2, 0))).toEqual(["Sheet 3", "Sheet 1", "Sheet 2"])
    expect(titles(spec)).toEqual(["Sheet 1", "Sheet 2", "Sheet 3"])
    expect(movePage(spec, 1, 1)).toBe(spec)
    expect(() => movePage(spec, 0, 3)).toThrow("Cannot move the sheet at 0 to 3: the form has 3 sheets")
  })

  it("adds, updates, duplicates and removes components, each kind with its own layout setting", () => {
    let spec = blank()
    const grid = createWidget("tableInput", { x: 0, y: 0, w: 720, h: 200 }, blank())
    const boxes = createWidget("collection", { x: 0, y: 240, w: 720, h: 120 }, blank())
    // A Table as the server's defaults have it: numbered, compact, lined between rows, striped, not
    // fixed, its header as written and framed; a Collection labelled above its boxes, comfortable
    // and framed.
    expect(grid).toMatchObject({ type: "tableInput", title: "", fields: [], rows: 3, row_numbers: true, density: "compact", gridlines: "rows", striped: true, fixed_rows: false, header: "plain", frame: true })
    // Its look as the server's defaults have it too: 12px text, its labels the same size, as written,
    // neither bold nor wrapped and Auto wide, its boxes' borders thin and solid and the boxes Auto wide,
    // a thin frame, each colour the theme's, and no field with a look of its own.
    expect(boxes).toMatchObject({
      type: "collection",
      title: "",
      fields: [],
      columns: 3,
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
      label_width: null,
      box_style: "solid",
      box_weight: "thin",
      box_color: null,
      box_width: null,
      frame_color: null,
      frame_weight: "thin",
      column_looks: [],
      spacers: [],
    })
    // Column looks and spacers of its own, not the options' one lists.
    expect(boxes.spacers).not.toBe(COLLECTION_OPTIONS.spacers)
    expect(boxes.column_looks).not.toBe(COLLECTION_OPTIONS.column_looks)
    expect(grid).not.toHaveProperty("columns")
    expect(boxes).not.toHaveProperty("gridlines")
    // In the file's order, so a component the view made compares equal to it saved.
    expect(Object.keys(grid)).toEqual([
      "id",
      "name",
      "x",
      "y",
      "w",
      "h",
      "type",
      "title",
      "fields",
      "show_when",
      "collapse",
      "rows",
      "row_numbers",
      "density",
      "gridlines",
      "striped",
      "fixed_rows",
      "header",
      "frame",
      "transposed",
      "groups",
      "font_size",
      "header_font_size",
      "header_bold",
      "header_wrap",
      "header_orientation",
      "header_color",
      "header_font_color",
      "header_align",
      "grid_color",
      "grid_weight",
      "grid_style",
      "frame_color",
      "frame_weight",
      "column_looks",
    ])
    // Column looks of its own, not the options' one list.
    expect(grid.column_looks).not.toBe(TABLE_OPTIONS.column_looks)
    expect(Object.keys(boxes)).toEqual([
      "id",
      "name",
      "x",
      "y",
      "w",
      "h",
      "type",
      "title",
      "fields",
      "show_when",
      "collapse",
      "columns",
      "labels",
      "density",
      "frame",
      "font_size",
      "header",
      "header_font_size",
      "header_bold",
      "header_wrap",
      "header_color",
      "header_font_color",
      "header_align",
      "label_width",
      "box_style",
      "box_weight",
      "box_color",
      "box_align",
      "box_width",
      "frame_color",
      "frame_weight",
      "column_looks",
      "spacers",
    ])

    spec = addWidget(addWidget(spec, "s", grid), "s", boxes)
    spec = updateWidget(spec, grid.id, { title: "Equipment", rows: 5, x: 16, gridlines: "all", fixed_rows: true })
    expect(findWidget(spec, grid.id)).toMatchObject({
      page: { id: "p" },
      section: { id: "s" },
      index: 0,
      widget: { title: "Equipment", rows: 5, x: 16, gridlines: "all", fixed_rows: true },
    })
    expect(() => updateWidget(spec, grid.id, { columns: 2 })).toThrow("Only a Collection has columns")
    expect(() => updateWidget(spec, boxes.id, { rows: 2 })).toThrow("Only a Table has rows")
    // A Collection takes its own look, the look a Table has too, and none of a Table's own.
    const look = {
      labels: "beside",
      density: "compact",
      frame: false,
      font_size: 14,
      header: "caps",
      header_font_size: 11,
      header_bold: true,
      header_wrap: true,
      header_color: "#F1F5F9",
      header_font_color: "#1E293B",
      header_align: "left",
      label_width: 60,
      box_style: "dashed",
      box_weight: "medium",
      box_color: "#DC2626",
      box_align: "center",
      box_width: 96,
      frame_color: "#000000",
      frame_weight: "thick",
    } as const
    spec = updateWidget(spec, boxes.id, look)
    expect(findWidget(spec, boxes.id)?.widget).toMatchObject(look)
    expect(() => updateWidget(spec, boxes.id, { header_orientation: "up" })).toThrow("Only a Table has header_orientation")
    expect(() => updateWidget(spec, boxes.id, { transposed: true })).toThrow("Only a Table has transposed")
    expect(() => updateWidget(spec, boxes.id, { groups: true })).toThrow("Only a Table has groups")
    expect(() => updateWidget(spec, boxes.id, { grid_color: "#2563EB" })).toThrow("Only a Table has grid_color")
    expect(() => updateWidget(spec, grid.id, { labels: "beside" })).toThrow("Only a Collection has labels")
    expect(() => updateWidget(spec, grid.id, { label_width: 60 })).toThrow("Only a Collection has label_width")
    expect(() => updateWidget(spec, grid.id, { box_style: "dashed" })).toThrow("Only a Collection has box_style")
    expect(() => updateWidget(spec, grid.id, { box_align: "center" })).toThrow("Only a Collection has box_align")
    expect(() => updateWidget(spec, "missing", { title: "x" })).toThrow("No sheet has a component missing")

    const copied = duplicateWidget(spec, grid.id)
    const copy = findWidget(copied.spec, copied.id)
    expect(copy).toMatchObject({ index: 1, widget: { type: "tableInput", title: "Equipment", rows: 5, x: 32, y: 16 } })
    expect(copied.id).not.toBe(grid.id)

    spec = removeWidget(copied.spec, grid.id)
    expect(widgetsOf(spec).map((widget) => widget.id)).toEqual([copied.id, boxes.id])
    expect(findWidget(spec, grid.id)).toBeNull()
  })

  it("creates a Chart with its own options, which only a Chart takes, and duplicates it with them", () => {
    const chart = createWidget("chart", { x: 0, y: 0, w: 480, h: 280 }, blank())
    const grid = createWidget("tableInput", { x: 0, y: 320, w: 720, h: 200 }, blank())
    const boxes = createWidget("collection", { x: 0, y: 560, w: 720, h: 120 }, blank())
    // Its rows numbered, of columns, upright, unstacked, its legend at the bottom and no data labels.
    expect(CHART_OPTIONS).toEqual({ category: null, chart_type: "column", orientation: "vertical", stacked: false, legend: "bottom", data_labels: false })
    expect(chart).toMatchObject({ type: "chart", title: "", fields: [], ...CHART_OPTIONS })
    expect(Object.keys(chart)).toEqual(["id", "name", "x", "y", "w", "h", "type", "title", "fields", "show_when", "category", "chart_type", "orientation", "stacked", "legend", "data_labels"])
    expect(chart).not.toHaveProperty("rows")
    expect(chart).not.toHaveProperty("density")
    expect(chart).not.toHaveProperty("columns")

    let spec = [chart, grid, boxes].reduce((current, widget) => addWidget(current, "s", widget), blank())
    const options = { category: { table: "t", column: "c" }, chart_type: "pie", orientation: "horizontal", stacked: true, legend: "right", data_labels: true } as const
    spec = updateWidget(spec, chart.id, { title: "Premiums", ...options })
    expect(findWidget(spec, chart.id)?.widget).toMatchObject({ title: "Premiums", ...options })
    expect(() => updateWidget(spec, grid.id, { chart_type: "line" })).toThrow("Only a Chart has chart_type")
    expect(() => updateWidget(spec, boxes.id, { chart_type: "line" })).toThrow("Only a Chart has chart_type")
    expect(() => updateWidget(spec, chart.id, { rows: 2 })).toThrow("Only a Table has rows")
    expect(() => updateWidget(spec, chart.id, { columns: 2 })).toThrow("Only a Collection has columns")
    expect(() => updateWidget(spec, chart.id, { frame: false })).toThrow("Only a Table or a Collection has frame")
    expect(() => updateWidget(spec, chart.id, { density: "compact" })).toThrow("Only a Table or a Collection has density")
    expect(() => updateWidget(spec, chart.id, { header: "caps" })).toThrow("Only a Table or a Collection has header")
    expect(() => updateWidget(spec, chart.id, { column_looks: [] })).toThrow("Only a Table or a Collection has column_looks")

    const copied = duplicateWidget(spec, chart.id)
    expect(findWidget(copied.spec, copied.id)).toMatchObject({ index: 1, widget: { type: "chart", title: "Premiums", x: 16, y: 16, ...options } })
  })

  it("creates a Heading of its text, description, size and alignment alone, which only a Heading takes, showing no fields", () => {
    const heading = createWidget("heading", { x: 0, y: 0, w: 480, h: 40 }, blank())
    const grid = createWidget("tableInput", { x: 0, y: 80, w: 720, h: 200 }, blank())
    // Medium and aligned left, with no text or description yet, and no title or fields, in the file's order.
    expect(HEADING_OPTIONS).toEqual({ size: "medium", align: "left" })
    expect(heading).toMatchObject({ type: "heading", text: "", description: "", ...HEADING_OPTIONS })
    expect(Object.keys(heading)).toEqual(["id", "name", "x", "y", "w", "h", "type", "text", "description", "show_when", "size", "align"])
    expect([showsFields(heading), showsFields(grid)]).toEqual([false, true])

    let spec = [heading, grid].reduce((current, widget) => addWidget(current, "s", widget), blank())
    const look = { text: "Property", description: " Buildings and contents ", size: "large", align: "center" } as const
    spec = updateWidget(spec, heading.id, { ...look, x: 16 })
    expect(findWidget(spec, heading.id)?.widget).toMatchObject({ ...look, x: 16 })
    expect(() => updateWidget(spec, grid.id, { text: "Equipment" })).toThrow("Only a Heading has text")
    expect(() => updateWidget(spec, grid.id, { description: "By item" })).toThrow("Only a Heading has description")
    expect(() => updateWidget(spec, grid.id, { size: "small" })).toThrow("Only a Heading has size")
    expect(() => updateWidget(spec, grid.id, { align: "right" })).toThrow("Only a Heading has align")
    expect(() => updateWidget(spec, heading.id, { title: "Property" })).toThrow("A Heading has no title")
    expect(() => updateWidget(spec, heading.id, { fields: [] })).toThrow("A Heading has no fields")
    expect(() => updateWidget(spec, heading.id, { rows: 2 })).toThrow("Only a Table has rows")
    expect(() => toggleField(spec, heading.id, { table: "t", column: "c" })).toThrow("A Heading shows no fields")
    expect(() => moveInOrder(spec, heading.id, 0, 1)).toThrow("A Heading shows no fields")
    expect(shownFields(spec.schema, heading)).toEqual([])

    const copied = duplicateWidget(spec, heading.id)
    expect(findWidget(copied.spec, copied.id)).toMatchObject({ index: 1, widget: { type: "heading", ...look, x: 32, y: 16 } })
  })

  it("names a Heading by its text, says when it has none, and passes it by when a column goes", () => {
    let spec = addWidget(sheet(), "s", { ...createWidget("heading", { x: 0, y: 400, w: 480, h: 40 }, sheet()), id: "w_head" })
    const head = (form: FormSpec) => widgetsOf(form)[2]
    expect(widgetName(head(spec))).toBe("A Heading")
    expect(widgetProblems(spec)).toEqual([{ widgetId: "w_head", message: "A Heading has no text" }])
    expect(widgetProblems(updateWidget(spec, "w_head", { text: "   " })).map((p) => p.message)).toEqual(["A Heading has no text"])

    spec = updateWidget(spec, "w_head", { text: " Equipment schedule " })
    expect(widgetName(head(spec))).toBe('Heading "Equipment schedule"')
    expect(widgetProblems(spec)).toEqual([])
    // Kept as typed: only its name reads it without the spaces around it.
    expect(head(spec)).toMatchObject({ text: " Equipment schedule " })

    // A Heading shows no column, so it is no column's use, and removing one passes it by.
    expect(fieldUses(spec, "equipment").map((widget) => widget.id)).toEqual(["w_grid"])
    expect(head(removeSchemaTable(removeSchemaColumn(spec, "equipment", "value"), "policy"))).toEqual(head(spec))
  })

  it("shows a column in a component, stops showing it, and moves fields in order", () => {
    let spec = sheet()
    spec = toggleField(spec, "w_boxes", { table: "policy", column: "state" })
    expect(fields(spec, "w_boxes")).toEqual([])
    spec = toggleField(spec, "w_boxes", { table: "policy", column: "state" })
    expect(fields(spec, "w_boxes")).toEqual(["state"])

    spec = moveInOrder(spec, "w_grid", 1, 0)
    expect(fields(spec, "w_grid")).toEqual(["value", "item"])
    // A Table's order is its fields alone.
    expect(orderItems(widgetsOf(spec)[1] as FieldsWidget)).toEqual([
      { kind: "field", field: { table: "equipment", column: "value" } },
      { kind: "field", field: { table: "equipment", column: "item" } },
    ])
  })

  it("gives a Table's column a look of its own, takes away one that changes nothing, and drops it as the column goes", () => {
    const value = { table: "equipment", column: "value" }
    const item = { table: "equipment", column: "item" }
    const grid = (form: FormSpec) => widgetsOf(form)[1] as Extract<Widget, { type: "tableInput" }>
    let spec = setColumnLook(sheet(), "w_grid", value, { cell_color: "#2563EB", width: 120 })
    expect(grid(spec).column_looks).toEqual([{ table: "equipment", column: "value", ...PLAIN_COLUMN_LOOK, cell_color: "#2563EB", width: 120 }])
    expect(columnLook(grid(spec), value)).toEqual({ ...PLAIN_COLUMN_LOOK, cell_color: "#2563EB", width: 120 })
    expect(columnLook(grid(spec), item)).toBe(PLAIN_COLUMN_LOOK)

    // A change keeps the rest of its look, and a new look goes after the others.
    spec = setColumnLook(setColumnLook(spec, "w_grid", value, { bold: true }), "w_grid", item, { align: "center" })
    expect(grid(spec).column_looks.map((look) => [look.column, look.bold, look.cell_color, look.align])).toEqual([
      ["value", true, "#2563EB", "auto"],
      ["item", false, null, "center"],
    ])

    // Set back to the Table's own, it is no look at all; cleared, it goes whatever it held.
    expect(grid(setColumnLook(spec, "w_grid", item, { align: "auto" })).column_looks.map((look) => look.column)).toEqual(["value"])
    expect(grid(setColumnLook(spec, "w_grid", value, "clear")).column_looks.map((look) => look.column)).toEqual(["item"])

    // A column the Table stops showing, unticked or gone from the schema, takes its look with it;
    // shown again, it starts plain. Moving it keeps it.
    expect(grid(moveInOrder(spec, "w_grid", 1, 0)).column_looks).toEqual(grid(spec).column_looks)
    const unticked = toggleField(spec, "w_grid", value)
    expect(grid(unticked).column_looks.map((look) => look.column)).toEqual(["item"])
    expect(columnLook(grid(toggleField(unticked, "w_grid", value)), value)).toBe(PLAIN_COLUMN_LOOK)
    expect(grid(removeSchemaColumn(spec, "equipment", "item")).column_looks.map((look) => look.column)).toEqual(["value"])
    expect(grid(removeSchemaTable(spec, "equipment")).column_looks).toEqual([])

    // A Collection's fields have looks as a Table's columns do, dropped as the field goes.
    const state = { table: "policy", column: "state" }
    const boxes = (form: FormSpec) => widgetsOf(form)[0] as Extract<Widget, { type: "collection" }>
    const boxed = setColumnLook(spec, "w_boxes", state, { header_color: "#2563EB", header_align: "left", width: 64 })
    expect(boxes(boxed).column_looks).toEqual([{ ...state, ...PLAIN_COLUMN_LOOK, header_color: "#2563EB", header_align: "left", width: 64 }])
    expect(boxes(setColumnLook(boxed, "w_boxes", state, "clear")).column_looks).toEqual([])
    expect(boxes(toggleField(boxed, "w_boxes", state)).column_looks).toEqual([])

    // Only a Table's columns and a Collection's fields have looks, and only those it shows.
    const charted = addWidget(spec, "s", { ...createWidget("chart", { x: 0, y: 400, w: 480, h: 280 }, spec), id: "w_chart", fields: [value] })
    expect(() => setColumnLook(charted, "w_chart", value, { bold: true })).toThrow("Only a Table or a Collection has column looks")
    expect(() => setColumnLook(unticked, "w_grid", value, { bold: true })).toThrow("The Table does not show equipment.value")
    expect(() => setColumnLook(spec, "w_boxes", value, { bold: true })).toThrow("The Collection does not show equipment.value")
  })

  it("puts spacers among a Collection's fields, moves and removes them, and keeps their places as fields come and go", () => {
    // The policy's boxes showing its state, year and region.
    let spec = addSchemaColumn(addSchemaColumn(sheet(), "policy", "inputs", column("year", { type: "int" })), "policy", "inputs", column("region"))
    spec = toggleField(toggleField(spec, "w_boxes", { table: "policy", column: "year" }), "w_boxes", { table: "policy", column: "region" })
    const boxes = (form: FormSpec) => widgetsOf(form)[0] as CollectionWidget
    const order = (form: FormSpec) => orderItems(boxes(form)).map((item) => (item.kind === "field" ? item.field.column : "spacer"))

    // Added after the last field, then moved between the first two; a second there makes the gap wider.
    spec = addSpacer(spec, "w_boxes")
    expect(order(spec)).toEqual(["state", "year", "region", "spacer"])
    expect(boxes(spec).spacers).toEqual([3])
    spec = moveInOrder(spec, "w_boxes", 3, 1)
    expect(order(spec)).toEqual(["state", "spacer", "year", "region"])
    expect(boxes(spec).spacers).toEqual([1])
    spec = moveInOrder(addSpacer(spec, "w_boxes"), "w_boxes", 4, 2)
    expect(order(spec)).toEqual(["state", "spacer", "spacer", "year", "region"])
    expect(boxes(spec).spacers).toEqual([1, 1])

    // A field moved past the spacers leaves them where they are in the order.
    expect(order(moveInOrder(spec, "w_boxes", 0, 4))).toEqual(["spacer", "spacer", "year", "region", "state"])
    expect(boxes(moveInOrder(spec, "w_boxes", 0, 4)).spacers).toEqual([0, 0])

    // A field it stops showing, unticked or gone from the schema, takes its place in the count
    // with it; a field ticked goes after any spacer at the end.
    const unticked = toggleField(spec, "w_boxes", { table: "policy", column: "year" })
    expect(order(unticked)).toEqual(["state", "spacer", "spacer", "region"])
    expect(boxes(removeSchemaColumn(spec, "policy", "state")).spacers).toEqual([0, 0])
    const ticked = toggleField(addSpacer(unticked, "w_boxes"), "w_boxes", { table: "policy", column: "year" })
    expect(order(ticked)).toEqual(["state", "spacer", "spacer", "region", "spacer", "year"])
    // Left showing no fields, it keeps no spacers.
    expect(boxes(removeSchemaTable(spec, "policy"))).toMatchObject({ fields: [], spacers: [] })

    // Removed at its place in the order; a place holding a field holds no spacer.
    spec = removeSpacer(spec, "w_boxes", 2)
    expect(order(spec)).toEqual(["state", "spacer", "year", "region"])
    expect(() => removeSpacer(spec, "w_boxes", 0)).toThrow("No spacer is at 0")
    expect(() => moveInOrder(spec, "w_boxes", 9, 0)).toThrow("Nothing is at 9 in its order")

    // Only a Collection has spacers.
    expect(() => addSpacer(spec, "w_grid")).toThrow("Only a Collection has spacers")
    expect(() => removeSpacer(spec, "w_grid", 0)).toThrow("Only a Collection has spacers")
    expect(() => updateWidget(spec, "w_grid", { spacers: [0] })).toThrow("Only a Collection has spacers")
  })

  it("leaves out of a copy pasted what it shows or tests of a column the schema has lost since, as removing the column does", () => {
    // The policy's boxes showing its state, year and region, a spacer before the region,
    // shown while the year and the state are as said.
    let spec = addSchemaColumn(addSchemaColumn(sheet(), "policy", "inputs", column("year", { type: "int" })), "policy", "inputs", column("region"))
    spec = toggleField(toggleField(spec, "w_boxes", { table: "policy", column: "year" }), "w_boxes", { table: "policy", column: "region" })
    spec = moveInOrder(addSpacer(spec, "w_boxes"), "w_boxes", 3, 2)
    const onYear: Condition = { table: "policy", column: "year", op: "equals", values: ["2024"], field: null, days: 0 }
    const onState: Condition = { table: "policy", column: "state", op: "equals", values: ["NY"], field: null, days: 0 }
    spec = updateWidget(spec, "w_boxes", { show_when: { match: "all", conditions: [onYear, onState] } })
    const copied = findWidget(spec, "w_boxes")!.widget

    // The year removed after the copy: pasted, the copy is as the original is now.
    const lost = removeSchemaColumn(spec, "policy", "year")
    const pasted = pasteWidget(lost, copied, "s")
    expect(findWidget(pasted.spec, pasted.id)?.widget).toEqual({ ...findWidget(lost, "w_boxes")!.widget, id: pasted.id, name: "w_boxes_2", x: 16, y: 16 })
    expect(findWidget(pasted.spec, pasted.id)?.widget).toMatchObject({
      fields: [{ table: "policy", column: "state" }, { table: "policy", column: "region" }],
      spacers: [1],
      show_when: { match: "all", conditions: [onState] },
    })
    // The whole table removed: no fields, so no spacers, and no conditions.
    const emptied = pasteWidget(removeSchemaTable(spec, "policy"), copied, "s")
    expect(findWidget(emptied.spec, emptied.id)?.widget).toMatchObject({ fields: [], spacers: [], show_when: { match: "all", conditions: [] } })

    // A Table's look for a column lost since goes with it; the others' stay.
    const looked = setColumnLook(setColumnLook(sheet(), "w_grid", { table: "equipment", column: "item" }, { bold: true }), "w_grid", { table: "equipment", column: "value" }, { bold: true })
    const grid = findWidget(looked, "w_grid")!.widget
    const pastedGrid = pasteWidget(removeSchemaColumn(looked, "equipment", "value"), grid, "s")
    expect(findWidget(pastedGrid.spec, pastedGrid.id)?.widget).toMatchObject({ column_looks: [{ table: "equipment", column: "item", bold: true }] })
  })

  it("leaves out of a copy pasted what its conditions test of a column lost since, a group left with none, and a count of a table lost since", () => {
    const onState: Condition = { table: "policy", column: "state", op: "equals", values: ["NY"], field: null, days: 0 }
    const onValue: RowsCondition = { table: "equipment", rows: "every", where: [{ column: "value", op: "above", values: ["50"], field: null, days: 0 }] }
    const count: RowCount = { table: "equipment", where: [{ column: "value", op: "filled", values: [], field: null, days: 0 }], op: "at_least", count: 1 }
    const spec = updateWidget(sheet(), "w_boxes", {
      show_when: { match: "any", conditions: [{ match: "all", conditions: [onState, onValue] }, { match: "all", conditions: [count] }] },
    })
    const copied = findWidget(spec, "w_boxes")!.widget

    // In every row with no test left goes; a count keeps counting, its test on the column gone.
    const lostValue = pasteWidget(removeSchemaColumn(spec, "equipment", "value"), copied, "s")
    expect(findWidget(lostValue.spec, lostValue.id)?.widget.show_when).toEqual({
      match: "any",
      conditions: [{ match: "all", conditions: [onState] }, { match: "all", conditions: [{ ...count, where: [] }] }],
    })
    const lostTable = pasteWidget(removeSchemaTable(spec, "equipment"), copied, "s")
    expect(findWidget(lostTable.spec, lostTable.id)?.widget.show_when).toEqual({ match: "any", conditions: [{ match: "all", conditions: [onState] }] })
  })

  it("sets one of the sheets' colours, leaving the others the editor's own, and the editor's own again", () => {
    expect(BLANK_THEME).toEqual({ sheet_color: null, background_color: null, border_color: null, font_color: null, input_cell_color: null, output_cell_color: null })
    const spec = sheet()
    const coloured = setThemeColour(spec, "border_color", "#2563EB")
    expect(coloured.theme).toEqual({ ...BLANK_THEME, border_color: "#2563EB" })
    expect(spec.theme).toEqual(BLANK_THEME)
    expect(setThemeColour(coloured, "border_color", null).theme).toEqual(BLANK_THEME)
  })

  it("sets a sample cell, adding empty rows up to it, and replaces several tables' rows as one edit", () => {
    let spec = withSampleCell(sheet(), "equipment", 3, "item", "C")
    expect(spec.sample.equipment).toEqual([{ item: "A", value: "100" }, { item: "B" }, {}, { item: "C" }])
    spec = withSampleCell(spec, "policy", 0, "year", true)
    expect(spec.sample.policy).toEqual([{ state: "NY", year: true }])
    expect(withCell([], 0, "c", "x")).toEqual([{ c: "x" }])

    spec = withSampleRows(spec, { equipment: [{ item: "B" }], premiums: [{ item: "B" }] })
    expect(spec.sample.equipment).toEqual([{ item: "B" }])
    expect(spec.sample.premiums).toEqual([{ item: "B" }])
    expect(spec.sample.policy).toEqual([{ state: "NY", year: true }])
  })

  it("starts the sample again as a new quote, its one-row tables' defaults alone, and leaves a new quote's sample as it is", () => {
    const spec = updateSchemaColumn(sheet(), "policy", "state", { default_value: "CA" })
    expect(isNewQuoteSample(spec)).toBe(false)
    const reset = newQuoteSample(spec)
    expect(reset.sample).toEqual({ policy: [{ state: "CA" }] })
    expect(reset.pages).toBe(spec.pages)
    expect(isNewQuoteSample(reset)).toBe(true)
    expect(newQuoteSample(reset)).toBe(reset)
    // Typing into it afterwards leaves what a new quote starts with as it was.
    reset.sample.policy[0].state = "NY"
    expect(newQuoteSample(spec).sample).toEqual({ policy: [{ state: "CA" }] })

    // Without defaults a new quote holds nothing; a row left empty in a grid shows, so it is not one.
    const empty = newQuoteSample(sheet())
    expect(empty.sample).toEqual({})
    expect(isNewQuoteSample(withSampleRows(empty, { equipment: [{}] }))).toBe(false)
  })

  it("sets the rows a Table's grid starts with, starting its grid in the sample again at them and keeping every value typed", () => {
    // Its table keeps its rows up to the last with a value typed, made up to the rows with empty ones.
    let spec = withSampleRows(sheet(), { equipment: [{ item: "A" }, {}, { item: "C" }, { item: " " }, {}] })
    expect(setTableRows(spec, "w_grid", 1).sample.equipment).toEqual([{ item: "A" }, {}, { item: "C" }])
    const more = setTableRows(spec, "w_grid", 5)
    expect(more.sample.equipment).toEqual([{ item: "A" }, {}, { item: "C" }, {}, {}])
    expect(widgetsOf(more)[1]).toMatchObject({ rows: 5 })
    // A value in a column the grid does not show is typed too.
    expect(setTableRows(withSampleRows(spec, { equipment: [{}, { gone: "x" }, {}] }), "w_grid", 1).sample.equipment).toEqual([{}, { gone: "x" }])

    // With nothing typed it holds no rows, so the grid shows those it starts with; the policy's row stays.
    spec = withSampleRows(spec, { equipment: [{}, { value: "" }] })
    expect(setTableRows(spec, "w_grid", 4).sample).toEqual({ policy: [{ state: "NY" }] })
    expect(() => setTableRows(spec, "w_boxes", 2)).toThrow("Only a Table has rows")
  })

  it("prices on the schema and the sample alone: laying the sheet out differently changes nothing", () => {
    const spec = sheet()
    const moved = updateWidget(spec, "w_grid", { x: 100, rows: 7 })
    const typed = withSampleCell(spec, "policy", 0, "state", "CA")
    const retyped = updateSchemaColumn(spec, "policy", "state", { type: "int" })

    expect(pricingBasis(moved)).toBe(pricingBasis(spec))
    expect(pricingBasis(typed)).not.toBe(pricingBasis(spec))
    expect(pricingBasis(retyped)).not.toBe(pricingBasis(spec))
    expect(pricingBasis(spec)).toBe(pricingBasis(spec))
  })

  it("names a component by its kind and title, and says what stops it showing what it should", () => {
    let spec = sheet()
    expect(widgetProblems(spec)).toEqual([])
    expect(widgetName(widgetsOf(spec)[0])).toBe('Collection "Policy"')
    expect(widgetName(widgetsOf(updateWidget(spec, "w_grid", { title: "" }))[1])).toBe("A Table")
    expect([rowsShown({ type: "collection" }), rowsShown({ type: "tableInput" })]).toEqual(["one", "many"])
    expect(spec.schema.tables.map(tableGrain)).toEqual(["one", "numbered:equipment"])
    expect(tableGrain(table("breakdown", { rows: "many", outputs: [column("peril", { index: "typed" }), column("premium")] }))).toBe("typed:peril=str")

    const empty = updateWidget(spec, "w_boxes", { fields: [] })
    expect(widgetProblems(empty).map((p) => p.message)).toEqual(['Collection "Policy" shows no fields'])

    const dangling = updateWidget(spec, "w_grid", { fields: [{ table: "gone", column: "x" }] })
    expect(widgetProblems(dangling).map((p) => p.message)).toEqual([
      'Table "Equipment" shows a column that is no longer in the schema',
    ])
    // A name a sheet's file gives that its schema doesn't hold is kept as written: the same
    // problem on a known table as on an unknown one.
    expect(widgetProblems(updateWidget(spec, "w_grid", { fields: [{ table: "equipment", column: "gone" }] })).map((p) => p.message)).toEqual([
      'Table "Equipment" shows a column that is no longer in the schema',
    ])

    // A table switched between one row and many after its columns were chosen.
    expect(widgetProblems(setSchemaTableRows(spec, "policy", "many")).map((p) => p.message)).toEqual([
      'Collection "Policy" shows a many-row table; a Table shows those',
    ])
    expect(widgetProblems(setSchemaTableRows(spec, "equipment", "one")).map((p) => p.message)).toEqual([
      'Table "Equipment" shows a one-row table; a Collection shows those',
    ])

    // Numbered rows belong to their table alone. Typed indexes of the same name and type line up.
    spec = addSchemaTable(spec, table("premiums", { rows: "many", inputs: [], outputs: [column("table_index", { type: "int", index: "typed" }), column("premium", { type: "float" })] }))
    spec = toggleField(spec, "w_grid", { table: "premiums", column: "premium" })
    expect(widgetProblems(spec).map((p) => p.message)).toEqual(['Table "Equipment" shows tables whose rows do not line up'])
    spec = setIndexKind(spec, "equipment", "typed")
    expect(widgetProblems(spec)).toEqual([])
    expect(widgetProblems(setIndexKind(spec, "premiums", "numbered")).map((p) => p.message)).toEqual([
      'Table "Equipment" shows tables whose rows do not line up',
    ])
    expect(widgetProblems(changeSchemaColumnType(spec, "premiums", "table_index", "str")).map((p) => p.message)).toEqual([
      'Table "Equipment" shows tables whose rows do not line up',
    ])
    spec = addSchemaColumn(spec, "equipment", "outputs", column("rate", { type: "float" }))
    expect(widgetProblems(toggleField(spec, "w_grid", { table: "equipment", column: "rate" }))).toEqual([])
  })

  it("lines indexes of values up by their source and type, whatever their names", () => {
    const values = { options: ["Crane", "Lift"], options_source: { file: "plant.csv", column: "item" } }
    let spec = setIndexKind(sheet(), "equipment", "values")
    spec = updateSchemaColumn(spec, "equipment", "table_index", { type: "str", ...values })
    // An input table keyed alike, shown beside it, its rows its own.
    spec = addSchemaTable(spec, table("hire", { rows: "many", inputs: [column("item", { index: "typed" }), column("days", { type: "int" })] }))
    spec = toggleField(spec, "w_grid", { table: "hire", column: "days" })
    const apart = ['Table "Equipment" shows tables whose rows do not line up']

    expect(widgetProblems(spec).map((p) => p.message)).toEqual(apart)
    spec = updateSchemaColumn(setIndexKind(spec, "hire", "values"), "hire", "item", values)
    expect(widgetProblems(spec)).toEqual([])
    expect(widgetProblems(updateSchemaColumn(spec, "hire", "item", { options_source: { file: "other.csv", column: "item" } })).map((p) => p.message)).toEqual(apart)
    expect(widgetProblems(changeSchemaColumnType(spec, "hire", "item", "int")).map((p) => p.message)).toEqual(apart)
  })
})

describe("sections", () => {
  const always = (): ShowWhen => ({ match: "all", conditions: [] })
  /**
   * A sheet of three sections: "Policy", the policy's boxes, as tall as they reach (136);
   * "Equipment", the equipment's Table, 16 below it (232); and "Notes", empty and 48 tall.
   */
  const stacked = (): FormSpec => ({
    ...blank(),
    pages: [
      {
        ...blank().pages[0],
        sections: [
          section("s_policy", "Policy", 136, [{ ...createWidget("collection", { x: 16, y: 16, w: 400, h: 120 }, blank()), id: "w_boxes" }]),
          section("s_equipment", "Equipment", 232, [{ ...createWidget("tableInput", { x: 16, y: 16, w: 720, h: 200 }, blank()), id: "w_grid" }]),
          section("s_notes", "Notes", 48),
        ],
      },
    ],
  })
  /** `stacked` with Equipment 272 tall, holding a note under its Table, 232 to 272. */
  const noted = (): FormSpec =>
    addWidget(setSectionHeight(stacked(), "s_equipment", 272), "s_equipment", { ...createWidget("heading", { x: 16, y: 232, w: 480, h: 40 }, blank()), id: "w_note" })
  const titles = (spec: FormSpec) => spec.pages[0].sections.map((s) => s.title)
  const heights = (spec: FormSpec) => spec.pages[0].sections.map((s) => s.height)
  /** The ids of the components in each of the first sheet's sections, in its order. */
  const placed = (spec: FormSpec) => spec.pages[0].sections.map((s) => s.widgets.map((widget) => widget.id))
  const nowhere = { x: 0, y: 0, w: 80, h: 24 }

  it("creates sections named in turn on their sheet, 160 tall unless said otherwise, always shown and empty", () => {
    let spec = blank()
    const second = createSection(spec.pages[0])
    expect(second).toEqual({ id: expect.stringMatching(/^section_/), title: "Section 2", height: 160, show_when: always(), collapse: "never", description: "", widgets: [] })
    spec = addSection(spec, "p", second)
    expect(createSection(spec.pages[0]).title).toBe("Section 3")
    expect(createSection(spec.pages[0]).id).not.toBe(createSection(spec.pages[0]).id)
    expect(createSection(spec.pages[0], 300).height).toBe(300)
    // Counted on its own sheet: a new sheet's next section is its second.
    expect(createSection(createPage(spec)).title).toBe("Section 2")
  })

  /** The names of the components in each of the first sheet's sections, in its order. */
  const names = (spec: FormSpec) => spec.pages[0].sections.map((s) => s.widgets.map((widget) => widget.name))

  it("names a new component by its kind and the first free number, whatever the case of the names taken", () => {
    let spec = stacked()
    expect(names(spec)).toEqual([["collection_1"], ["table_1"], []])
    expect(createWidget("tableInput", nowhere, spec).name).toBe("table_2")
    expect(nextWidgetName(spec, "heading")).toBe("heading_1")
    // A number taken only in another case is taken too: the name is its file's in lower case.
    spec = renameWidget(spec, "w_grid", "TABLE_2")
    expect(nextWidgetName(spec, "tableInput")).toBe("table_1")
    spec = addWidget(spec, "s_notes", { ...createWidget("tableInput", nowhere, spec), id: "w_a" })
    expect(names(spec)[2]).toEqual(["table_1"])
    expect(nextWidgetName(spec, "tableInput")).toBe("table_3")
    expect(addWidgetInFreePlace(spec, "s_notes", "export", { w: 160, h: 40 }).spec.pages[0].sections[2].widgets[1].name).toBe("export_1")
  })

  it("names a copy after its original and the first free number from 2", () => {
    let spec = renameWidget(stacked(), "w_grid", "layers")
    expect(copyName(spec, "layers")).toBe("layers_2")
    expect(copyName(spec, "collection_1")).toBe("collection_2")
    const duplicated = duplicateWidget(spec, "w_grid")
    spec = duplicated.spec
    expect(findWidget(spec, duplicated.id)?.widget.name).toBe("layers_2")
    // A copy of a copy: its original's name without its number, then the first free one.
    spec = renameWidget(spec, "w_boxes", "Layers_3")
    expect(copyName(spec, "layers_2")).toBe("layers_4")
    const pasted = pasteWidget(spec, findWidget(spec, "w_grid")!.widget, "s_notes")
    expect(findWidget(pasted.spec, pasted.id)?.widget.name).toBe("layers_4")
    // Pasted on another sheet, it is named as a copy too: names are the form's, not a sheet's.
    const other = addPage(pasted.spec, createPage(pasted.spec))
    const elsewhere = pasteWidget(other, findWidget(other, "w_grid")!.widget, other.pages[1].sections[0].id)
    expect(findWidget(elsewhere.spec, elsewhere.id)?.widget.name).toBe("layers_5")
  })

  it("keeps a component's name wherever it is moved", () => {
    let spec = renameWidget(stacked(), "w_boxes", "policy")
    spec = placeWidget(spec, "w_boxes", "s_policy", { x: 440, y: 16, w: 400, h: 120 })
    expect(names(spec)[0]).toEqual(["policy"])
    spec = placeWidget(spec, "w_boxes", "s_notes", { x: 0, y: 0, w: 400, h: 120 })
    expect(names(spec)).toEqual([[], ["table_1"], ["policy"]])
    spec = moveWidget(spec, "w_boxes", { x: 32, y: 0 })
    expect(names(spec)[2]).toEqual(["policy"])
  })

  it("renames a component to an identifier no other component has, whatever its case", () => {
    const spec = stacked()
    expect(names(renameWidget(spec, "w_grid", "Equipment_rows"))[1]).toEqual(["Equipment_rows"])
    // Renaming a component to its own name in another case is no clash.
    expect(componentNameProblem(spec, "w_grid", "TABLE_1")).toBeNull()
    expect(componentNameProblem(spec, "w_grid", "")).toBe("Use letters, digits and _, not starting with a digit")
    expect(componentNameProblem(spec, "w_grid", "2nd")).toBe("Use letters, digits and _, not starting with a digit")
    expect(componentNameProblem(spec, "w_grid", "rows-2")).toBe("Use letters, digits and _, not starting with a digit")
    expect(componentNameProblem(spec, "w_grid", "con")).toBe("con is a name Windows keeps for itself")
    expect(componentNameProblem(spec, "w_grid", "COM1")).toBe("COM1 is a name Windows keeps for itself")
    expect(componentNameProblem(spec, "w_grid", "Collection_1")).toBe("Another component is named collection_1")
    expect(() => renameWidget(spec, "w_grid", "collection_1")).toThrow("Another component is named collection_1")
    expect(() => renameWidget(spec, "w_grid", "con")).toThrow("con is a name Windows keeps for itself")
  })

  it("adds a section at a place on its sheet, or at the end", () => {
    const spec = stacked()
    const cover = { ...createSection(spec.pages[0]), title: "Cover" }

    expect(titles(addSection(spec, "p", cover))).toEqual(["Policy", "Equipment", "Notes", "Cover"])
    expect(titles(addSection(spec, "p", cover, 0))).toEqual(["Cover", "Policy", "Equipment", "Notes"])
    expect(titles(addSection(spec, "p", cover, 2))).toEqual(["Policy", "Equipment", "Cover", "Notes"])
    expect(titles(spec)).toEqual(["Policy", "Equipment", "Notes"])
    expect(() => addSection(spec, "missing", cover)).toThrow("The form has no sheet missing")
  })

  it("splits a section at a line down it, the components there or below moving into the new section just after it, keeping their places", () => {
    // Equipment holds its Table, 16 to 216, and a note under it, 232 to 272, and is 272 tall.
    const spec = noted()
    const cover = { ...createSection(spec.pages[0]), title: "Cover" }

    const split = splitSection(spec, "s_equipment", 232, cover)
    expect(titles(split)).toEqual(["Policy", "Equipment", "Cover", "Notes"])
    expect(placed(split)).toEqual([["w_boxes"], ["w_grid"], ["w_note"], []])
    expect(findSection(split, cover.id)?.section).toMatchObject({ id: cover.id, title: "Cover", show_when: always() })
    // The note at the line moves to the new section's top, 232 down the sheet as before;
    // Equipment keeps the height above the line, and the new section takes the rest, 40, but never under 48.
    expect(findWidget(split, "w_note")?.widget).toMatchObject({ x: 16, y: 0, w: 480, h: 40 })
    expect(findWidget(split, "w_grid")?.widget).toMatchObject({ x: 16, y: 16 })
    expect(heights(split)).toEqual([136, 232, 48, 48])

    // Split right after the first section, the new one goes in second.
    expect(titles(splitSection(spec, "s_policy", 64, cover))).toEqual(["Policy", "Cover", "Equipment", "Notes"])
    expect(() => splitSection(spec, "missing", 64, cover)).toThrow("No sheet has a section missing")
  })

  it("keeps a section split across a component as tall as what stays in it reaches, pushing what moved down by as much", () => {
    const spec = noted()
    const cover = { ...createSection(spec.pages[0]), title: "Cover" }

    // The line at 100 crosses the Table, 16 to 216, which stays: Equipment keeps 216, not 100,
    // so the note, 132 down the new section, sits 116 lower on the sheet than it did.
    const split = splitSection(spec, "s_equipment", 100, cover)
    expect(placed(split)).toEqual([["w_boxes"], ["w_grid"], ["w_note"], []])
    expect(findWidget(split, "w_note")?.widget).toMatchObject({ y: 132 })
    // The new section takes the rest of the height, 272 less 100, as far as the note reaches.
    expect(heights(split)).toEqual([136, 216, 172, 48])
  })

  it("gives either part of a split section with nothing in it 48", () => {
    const spec = stacked()
    const cover = { ...createSection(spec.pages[0]), title: "Cover" }

    // Above the Table's top, everything moves: Equipment, left empty, is 48, and the Table keeps its place 8 down.
    const above = splitSection(spec, "s_equipment", 8, cover)
    expect(placed(above)).toEqual([["w_boxes"], [], ["w_grid"], []])
    expect(findWidget(above, "w_grid")?.widget).toMatchObject({ y: 8 })
    expect(heights(above)).toEqual([136, 48, 224, 48])

    // Below the boxes' top, nothing moves: the new section, the 8 left under the line, is 48.
    const below = splitSection(spec, "s_policy", 128, cover)
    expect(placed(below)).toEqual([["w_boxes"], [], ["w_grid"], []])
    expect(heights(below)).toEqual([136, 48, 232, 48])
  })

  it("renames a section and sets when it shows, leaving its input untouched", () => {
    const spec = stacked()
    const whileCovered: ShowWhen = { match: "any", conditions: [{ table: "policy", column: "cover", op: "ticked", values: [], field: null, days: 0 }] }

    expect(titles(renameSection(spec, "s_notes", "Endorsements"))).toEqual(["Policy", "Equipment", "Endorsements"])
    const next = setSectionShowWhen(spec, "s_equipment", whileCovered)
    expect(findSection(next, "s_equipment")?.section.show_when).toEqual(whileCovered)
    expect(findSection(next, "s_equipment")?.section.show_when).not.toBe(whileCovered)
    expect(findSection(spec, "s_equipment")?.section.show_when).toEqual(always())
    expect(titles(spec)).toEqual(["Policy", "Equipment", "Notes"])
    expect(() => renameSection(spec, "missing", "Cover")).toThrow("No sheet has a section missing")
    expect(() => setSectionShowWhen(spec, "missing", whileCovered)).toThrow("No sheet has a section missing")
  })

  it("sets a section's height in whole pixels, never below what its components reach or 48, moving nothing in it", () => {
    const spec = stacked()
    const heightOf = (form: FormSpec, id: string) => findSection(form, id)?.section.height

    expect(heightOf(setSectionHeight(spec, "s_policy", 400), "s_policy")).toBe(400)
    // Never under its lowest component's bottom, 16 + 120, nor under 48, empty or not; and in whole pixels.
    expect(heightOf(setSectionHeight(spec, "s_policy", 100), "s_policy")).toBe(136)
    expect(heightOf(setSectionHeight(spec, "s_notes", 10), "s_notes")).toBe(48)
    expect(heightOf(setSectionHeight(spec, "s_notes", -50), "s_notes")).toBe(48)
    expect(heightOf(setSectionHeight(spec, "s_notes", 200.4), "s_notes")).toBe(200)
    expect(heightOf(setSectionHeight(spec, "s_notes", 200.5), "s_notes")).toBe(201)

    // Its components are placed from its top, so nothing but its height changes.
    const taller = setSectionHeight(spec, "s_equipment", 480)
    expect(heights(taller)).toEqual([136, 480, 48])
    expect(taller.pages[0].sections.map((s) => s.widgets)).toEqual(spec.pages[0].sections.map((s) => s.widgets))
    expect(heights(spec)).toEqual([136, 232, 48])
    expect(() => setSectionHeight(spec, "missing", 100)).toThrow("No sheet has a section missing")
  })

  it("fits a section 16 below its lowest component, or to 48 with none, whether that shrinks or grows it", () => {
    const spec = stacked()

    expect(heights(fitSection(spec, "s_policy"))).toEqual([152, 232, 48])
    expect(heights(fitSection(setSectionHeight(spec, "s_policy", 400), "s_policy"))).toEqual([152, 232, 48])
    expect(heights(fitSection(setSectionHeight(spec, "s_notes", 300), "s_notes"))).toEqual([136, 232, 48])
    expect(() => fitSection(spec, "missing")).toThrow("No sheet has a section missing")
  })

  it("gives the form as given for a height or a fit that leaves a section as tall as it is, so no edit is recorded", () => {
    const spec = stacked()

    // Fitted already: 16 below the Table's bottom, and empty at 48.
    expect(fitSection(spec, "s_equipment")).toBe(spec)
    expect(fitSection(spec, "s_notes")).toBe(spec)
    // The height it has, or one rounded or kept up to it: what the boxes reach, or 48.
    expect(setSectionHeight(spec, "s_policy", 136)).toBe(spec)
    expect(setSectionHeight(spec, "s_policy", 100)).toBe(spec)
    expect(setSectionHeight(spec, "s_equipment", 232.4)).toBe(spec)
    expect(setSectionHeight(spec, "s_notes", 10)).toBe(spec)
  })

  it("gives the form as given for a height that is not a safe whole number, which the file cannot hold", () => {
    const spec = stacked()

    expect(setSectionHeight(spec, "s_notes", Infinity)).toBe(spec)
    expect(setSectionHeight(spec, "s_notes", NaN)).toBe(spec)
    expect(setSectionHeight(spec, "s_notes", 2 ** 53)).toBe(spec)
    // The largest safe whole number is a height like any other.
    expect(findSection(setSectionHeight(spec, "s_notes", Number.MAX_SAFE_INTEGER), "s_notes")?.section.height).toBe(Number.MAX_SAFE_INTEGER)
  })

  it("moves a section to another place on its sheet with its components, a move to where it is changing nothing", () => {
    const spec = stacked()

    expect(titles(moveSection(spec, "p", 0, 2))).toEqual(["Equipment", "Notes", "Policy"])
    expect(titles(moveSection(spec, "p", 2, 0))).toEqual(["Notes", "Policy", "Equipment"])
    // Its components are placed from its top, so only the order of the sections changes.
    const moved = moveSection(spec, "p", 0, 1)
    expect(placed(moved)).toEqual([["w_grid"], ["w_boxes"], []])
    expect(moved.pages[0].sections[1]).toEqual(spec.pages[0].sections[0])
    expect(titles(spec)).toEqual(["Policy", "Equipment", "Notes"])
    expect(moveSection(spec, "p", 1, 1)).toBe(spec)
    expect(() => moveSection(spec, "p", 0, 3)).toThrow("Cannot move the section at 0 to 3: the sheet has 3 sections")
    expect(() => moveSection(spec, "p", -1, 0)).toThrow("Cannot move the section at -1 to 0: the sheet has 3 sections")
    expect(() => moveSection(spec, "missing", 0, 1)).toThrow("The form has no sheet missing")
  })

  it("removes a section with its components, the sample kept, but never a sheet's last", () => {
    const spec = { ...stacked(), sample: { equipment: [{ item: "Crane" }] } }

    const without = removeSection(spec, "s_equipment")
    expect(titles(without)).toEqual(["Policy", "Notes"])
    expect(findWidget(without, "w_grid")).toBeNull()
    expect(without.sample).toEqual(spec.sample)
    expect(titles(spec)).toEqual(["Policy", "Equipment", "Notes"])

    const last = removeSection(removeSection(spec, "s_policy"), "s_equipment")
    expect(titles(last)).toEqual(["Notes"])
    expect(() => removeSection(last, "s_notes")).toThrow("A sheet's last section cannot be removed")
    // A sheet's last, however many the other sheets hold.
    const other = createPage(spec)
    expect(() => removeSection(addPage(spec, other), other.sections[0].id)).toThrow("A sheet's last section cannot be removed")
    expect(() => removeSection(spec, "missing")).toThrow("No sheet has a section missing")
  })

  it("finds a section with its sheet and its place on it, and a component with its sheet, its section and its place in it", () => {
    const other = createPage(stacked())
    const spec = addPage(stacked(), other)

    expect(findSection(spec, "s_equipment")).toMatchObject({ page: { id: "p" }, section: { id: "s_equipment", title: "Equipment" }, index: 1 })
    expect(findSection(spec, "s_equipment")?.section).toBe(spec.pages[0].sections[1])
    expect(findSection(spec, other.sections[0].id)).toMatchObject({ page: { id: other.id }, index: 0 })
    expect(findSection(spec, "missing")).toBeNull()
    expect(findWidget(spec, "w_grid")).toMatchObject({ page: { id: "p" }, section: { id: "s_equipment" }, index: 0, widget: { id: "w_grid" } })
    expect(findWidget(spec, "w_grid")?.section).toBe(spec.pages[0].sections[1])
  })

  it("keeps a component inside a section as near where it is put as it can, at the section's top when taller than it", () => {
    // A component 120 tall in a section 136 tall: anywhere from 0 to 16 down it.
    expect(keptInside(8, 120, 136)).toBe(8)
    expect(keptInside(0, 120, 136)).toBe(0)
    // Its bottom at the section's, or put past there: it sits with its bottom at the section's.
    expect(keptInside(16, 120, 136)).toBe(16)
    expect(keptInside(240, 120, 232)).toBe(112)
    // Put above the top: at the top.
    expect(keptInside(-24, 120, 136)).toBe(0)
    // As tall as the section, or taller: at the top, wherever it is put.
    expect(keptInside(16, 136, 136)).toBe(0)
    expect(keptInside(16, 300, 232)).toBe(0)
    expect(keptInside(-8, 300, 232)).toBe(0)
  })

  it("adds a component to a section kept inside it, growing the section only for a component taller than it", () => {
    const spec = stacked()
    const note = { ...createWidget("heading", { x: 16, y: 16, w: 480, h: 48 }, blank()), id: "w_note" }

    // 16 + 48 would reach 64, past the empty section's 48: it sits at the top, and Notes stays 48.
    const added = addWidget(spec, "s_notes", note)
    expect(findWidget(added, "w_note")).toMatchObject({ section: { id: "s_notes" }, widget: { x: 16, y: 0, w: 480, h: 48 } })
    expect(heights(added)).toEqual([136, 232, 48])
    // Where it fits it stays where it is put, last in the section.
    expect(heights(addWidget(spec, "s_equipment", note))).toEqual([136, 232, 48])
    expect(placed(addWidget(spec, "s_equipment", note))).toEqual([["w_boxes"], ["w_grid", "w_note"], []])
    expect(findWidget(addWidget(spec, "s_equipment", note), "w_note")?.widget.y).toBe(16)
    // Past Equipment's bottom it stops there, 232 less 48 down; above its top, at the top; Equipment stays 232.
    const past = addWidget(spec, "s_equipment", { ...note, y: 300 })
    expect(findWidget(past, "w_note")?.widget.y).toBe(184)
    expect(heights(past)).toEqual([136, 232, 48])
    expect(findWidget(addWidget(spec, "s_equipment", { ...note, y: -40 }), "w_note")?.widget.y).toBe(0)
    // Taller than Notes, it sits at the top and Notes grows to hold it, and only Notes.
    const tall = addWidget(spec, "s_notes", { ...note, h: 64 })
    expect(findWidget(tall, "w_note")?.widget).toMatchObject({ y: 0, h: 64 })
    expect(heights(tall)).toEqual([136, 232, 64])
    expect(() => addWidget(spec, "missing", note)).toThrow("No sheet has a section missing")
  })

  it("grows a section to hold a component a change takes past its bottom, as a resize does, and never shrinks it", () => {
    const spec = stacked()

    // Its top moved down to end at 200, or made taller to end at 216.
    expect(heights(updateWidget(spec, "w_boxes", { y: 80 }))).toEqual([200, 232, 48])
    expect(heights(updateWidget(spec, "w_boxes", { h: 200 }))).toEqual([216, 232, 48])
    // Resized from a corner as the sheet does, its whole rect given: the Table now reaches 276.
    expect(heights(updateWidget(spec, "w_grid", { x: 16, y: 16, w: 800, h: 260 }))).toEqual([136, 276, 48])
    // Moved up, made shorter or retitled, or the lowest one removed: the section keeps its height.
    expect(heights(updateWidget(spec, "w_grid", { y: 0, h: 96, title: "Plant" }))).toEqual([136, 232, 48])
    expect(heights(removeWidget(spec, "w_grid"))).toEqual([136, 232, 48])
  })

  it("places a component into another section last, drawn over the components there, kept inside it, growing it only for a component taller than it", () => {
    const spec = stacked()

    // Dropped 240 down Equipment, 232 tall, the boxes, 120 tall, stop at its bottom, 112 down.
    const moved = placeWidget(spec, "w_boxes", "s_equipment", { x: 16, y: 240, w: 400, h: 120 })
    expect(placed(moved)).toEqual([[], ["w_grid", "w_boxes"], []])
    expect(findWidget(moved, "w_boxes")).toMatchObject({ section: { id: "s_equipment" }, index: 1, widget: { x: 16, y: 112, w: 400, h: 120 } })
    // Nothing grows: the section it left keeps its height, and so does the one it went into.
    expect(heights(moved)).toEqual([136, 232, 48])
    // Dropped above its top, at the top.
    expect(findWidget(placeWidget(spec, "w_boxes", "s_equipment", { x: 16, y: -40, w: 400, h: 120 }), "w_boxes")?.widget.y).toBe(0)
    // Placed where it fits, it stays there, and nothing grows.
    const beside = placeWidget(spec, "w_boxes", "s_equipment", { x: 752, y: 16, w: 400, h: 120 })
    expect(findWidget(beside, "w_boxes")?.widget).toMatchObject({ x: 752, y: 16 })
    expect(heights(beside)).toEqual([136, 232, 48])
    // The Table, 200 tall, into Notes, 48 tall: at its top, Notes growing to 200; Equipment, left empty, keeps 232.
    const tall = placeWidget(spec, "w_grid", "s_notes", { x: 16, y: 24, w: 720, h: 200 })
    expect(placed(tall)).toEqual([["w_boxes"], [], ["w_grid"]])
    expect(findWidget(tall, "w_grid")?.widget).toMatchObject({ x: 16, y: 0, w: 720, h: 200 })
    expect(heights(tall)).toEqual([136, 232, 200])
    expect(() => placeWidget(spec, "missing", "s_policy", nowhere)).toThrow("No sheet has a component missing")
    expect(() => placeWidget(spec, "w_boxes", "missing", nowhere)).toThrow("No sheet has a section missing")
  })

  it("copies only what a move, a resize or a section's height changes, leaving the form it was made from as it was", () => {
    const spec = { ...stacked(), pages: [...stacked().pages, { ...blank().pages[0], id: "p_other", sections: [section("s_other", "Other", 48)] }] }
    const before = structuredClone(spec)
    const [policy, equipment, notes] = spec.pages[0].sections
    const grid = findWidget(spec, "w_grid")?.widget

    // The boxes into Equipment: Policy and Equipment are copied, Notes, the Table, the other sheet and the rest kept.
    const moved = placeWidget(spec, "w_boxes", "s_equipment", { x: 16, y: 40, w: 400, h: 120 })
    expect(moved.pages[0].sections[0]).not.toBe(policy)
    expect(moved.pages[0].sections[1]).not.toBe(equipment)
    expect(moved.pages[0].sections[2]).toBe(notes)
    expect(findWidget(moved, "w_grid")?.widget).toBe(grid)
    expect(moved.pages[1]).toBe(spec.pages[1])
    expect(moved.schema).toBe(spec.schema)
    expect(moved.sample).toBe(spec.sample)
    expect(moved.theme).toBe(spec.theme)
    // The Table resized: the boxes and Policy kept.
    const resized = updateWidget(spec, "w_grid", { h: 260 })
    expect(resized.pages[0].sections[0]).toBe(policy)
    expect(findWidget(resized, "w_boxes")?.widget).toBe(policy.widgets[0])
    // Notes made taller: Policy and Equipment kept, their components with them.
    const taller = setSectionHeight(spec, "s_notes", 96)
    expect(taller.pages[0].sections.slice(0, 2)).toEqual([policy, equipment])
    expect(taller.pages[0].sections[0]).toBe(policy)
    expect(taller.pages[0].sections[1]).toBe(equipment)
    // None of them changes the form they were made from.
    expect(spec).toEqual(before)
    // A component moves only within its own sheet.
    expect(() => placeWidget(spec, "w_boxes", "s_other", nowhere)).toThrow("Component w_boxes moves only between the sections of its own sheet")
  })

  it("places a component in its own section keeping its place in the order, kept inside it, growing it only for a component taller than it and never shrinking it", () => {
    const spec = addWidget(stacked(), "s_policy", { ...createWidget("heading", { x: 432, y: 16, w: 200, h: 48 }, stacked()), id: "w_title" })

    // Policy is 136 tall: the boxes, 120 tall, dropped 64 down, stop at its bottom, 16 down.
    const lower = placeWidget(spec, "w_boxes", "s_policy", { x: 24, y: 64, w: 400, h: 120 })
    expect(placed(lower)).toEqual([["w_boxes", "w_title"], ["w_grid"], []])
    expect(findWidget(lower, "w_boxes")?.widget).toMatchObject({ x: 24, y: 16 })
    expect(heights(lower)).toEqual([136, 232, 48])
    // Moved up to its top, the section keeps its height.
    const top = placeWidget(spec, "w_boxes", "s_policy", { x: 16, y: 0, w: 400, h: 120 })
    expect(findWidget(top, "w_boxes")?.widget.y).toBe(0)
    expect(heights(top)).toEqual([136, 232, 48])
    // Placed taller than the section, it sits at the top and the section grows to hold it, the order kept.
    const taller = placeWidget(spec, "w_boxes", "s_policy", { x: 16, y: 64, w: 400, h: 200 })
    expect(findWidget(taller, "w_boxes")?.widget).toMatchObject({ y: 0, h: 200 })
    expect(heights(taller)).toEqual([200, 232, 48])
    expect(placed(taller)).toEqual([["w_boxes", "w_title"], ["w_grid"], []])
  })

  it("moves a component within its section, kept inside it and off the sheet's left edge, never growing it", () => {
    const spec = addWidget(stacked(), "s_policy", { ...createWidget("heading", { x: 432, y: 16, w: 200, h: 48 }, stacked()), id: "w_title" })

    // Within Policy, 136 tall: where it fits it goes, keeping its size and its place in the order.
    const moved = moveWidget(spec, "w_boxes", { x: 40, y: 8 })
    expect(findWidget(moved, "w_boxes")).toMatchObject({ section: { id: "s_policy" }, index: 0, widget: { x: 40, y: 8, w: 400, h: 120 } })
    expect(heights(moved)).toEqual([136, 232, 48])
    // Past its bottom it stops there, above its top at the top, and left of the sheet's edge at the edge.
    expect(findWidget(moveWidget(spec, "w_boxes", { x: 16, y: 64 }), "w_boxes")?.widget).toMatchObject({ x: 16, y: 16 })
    expect(findWidget(moveWidget(spec, "w_boxes", { x: -8, y: -24 }), "w_boxes")?.widget).toMatchObject({ x: 0, y: 0 })
    // However far down, it stays in its section, which keeps its height.
    const far = moveWidget(spec, "w_boxes", { x: 16, y: 400 })
    expect(placed(far)).toEqual([["w_boxes", "w_title"], ["w_grid"], []])
    expect(findWidget(far, "w_boxes")?.widget.y).toBe(16)
    expect(heights(far)).toEqual([136, 232, 48])
    expect(() => moveWidget(spec, "missing", { x: 0, y: 0 })).toThrow("No sheet has a component missing")
  })

  it("moves a component taller than its section to its top, the section growing to hold it", () => {
    // Notes, 48 tall, written holding a note 80 tall.
    const spec = stacked()
    spec.pages[0].sections[2] = section("s_notes", "Notes", 48, [{ ...createWidget("heading", { x: 16, y: 16, w: 480, h: 80 }, blank()), id: "w_note" }])

    const moved = moveWidget(spec, "w_note", { x: 24, y: 24 })
    expect(findWidget(moved, "w_note")?.widget).toMatchObject({ x: 24, y: 0, h: 80 })
    expect(heights(moved)).toEqual([136, 232, 80])
  })

  it("copies a component into its own section just after it, 16 right and down but kept inside it, never growing it", () => {
    const spec = stacked()

    // 16 below the boxes would reach 152, past Policy's 136: the copy stops at its bottom, 16 down, and Policy stays 136.
    const copied = duplicateWidget(spec, "w_boxes")
    expect(findWidget(copied.spec, copied.id)).toMatchObject({ section: { id: "s_policy" }, index: 1, widget: { x: 32, y: 16 } })
    expect(heights(copied.spec)).toEqual([136, 232, 48])
    // The Table's copy, 32 down, reaches 232, its section's bottom already.
    const gridCopy = duplicateWidget(spec, "w_grid")
    expect(findWidget(gridCopy.spec, gridCopy.id)?.widget).toMatchObject({ x: 32, y: 32 })
    expect(heights(gridCopy.spec)).toEqual([136, 232, 48])
    // With room below, the copy goes the whole 16 down.
    const roomy = duplicateWidget(setSectionHeight(spec, "s_policy", 400), "w_boxes")
    expect(findWidget(roomy.spec, roomy.id)?.widget).toMatchObject({ x: 32, y: 32 })
    expect(heights(roomy.spec)).toEqual([400, 232, 48])
  })

  it("adds a new component at the first place free in a section, the section growing to hold it and the sheet's width kept", () => {
    const spec = stacked()
    const added = (next: { spec: FormSpec; id: string }) => findWidget(next.spec, next.id)

    // Beside Policy's Collection, Policy growing to hold it.
    const chart = addWidgetInFreePlace(spec, "s_policy", "chart", { w: 480, h: 280 })
    expect(added(chart)).toMatchObject({ section: { id: "s_policy" }, widget: { type: "chart", x: 432, y: 8, w: 480, h: 280, title: "", fields: [] } })
    expect(heights(chart.spec)).toEqual([288, 232, 48])
    // No room beside Equipment's Table: below it, Equipment growing.
    const table = addWidgetInFreePlace(spec, "s_equipment", "tableInput", { w: 720, h: 200 })
    expect(added(table)?.widget).toMatchObject({ x: 8, y: 232 })
    expect(heights(table.spec)).toEqual([136, 432, 48])
    // Into the empty Notes.
    expect(added(addWidgetInFreePlace(spec, "s_notes", "heading", { w: 480, h: 48 }))?.widget).toMatchObject({ x: 8, y: 8, text: "" })
    // Wider than its sheet: as wide as the sheet, which keeps its width.
    const narrow = { ...blank(), pages: [{ ...blank().pages[0], width: 600 }] }
    const wide = addWidgetInFreePlace(narrow, narrow.pages[0].sections[0].id, "tableInput", { w: 720, h: 200 })
    expect(added(wide)?.widget).toMatchObject({ x: 0, y: 8, w: 600 })
    expect(wide.spec.pages[0].width).toBe(600)
    expect(() => addWidgetInFreePlace(spec, "missing", "chart", { w: 480, h: 280 })).toThrow("No sheet has a section missing")
  })

  it("pastes a copy where its component sat, past one already there, into any section, kept inside it, the original untouched", () => {
    const spec = stacked()
    const boxes = findWidget(spec, "w_boxes")!.widget
    const at = (pasted: { spec: FormSpec; id: string }) => findWidget(pasted.spec, pasted.id)

    // Into its own section, over its original: 16 right, and as far down as Policy's 136 lets it, last there.
    const once = pasteWidget(spec, boxes, "s_policy")
    expect(at(once)).toMatchObject({ section: { id: "s_policy" }, index: 1, widget: { ...boxes, id: once.id, name: "collection_2", x: 32, y: 16 } })
    expect(once.id).not.toBe("w_boxes")
    expect(findWidget(once.spec, "w_boxes")?.widget).toEqual(boxes)
    expect(heights(once.spec)).toEqual([136, 232, 48])
    // Again, past that copy too.
    const twice = pasteWidget(once.spec, boxes, "s_policy")
    expect(at(twice)?.widget).toMatchObject({ x: 48, y: 16 })
    // With room below, the whole 16 down.
    expect(at(pasteWidget(setSectionHeight(spec, "s_policy", 400), boxes, "s_policy"))?.widget).toMatchObject({ x: 32, y: 32 })

    // Into another section where it sat, kept inside it: Notes, 48 tall, grows to hold the 120 it is.
    const notes = pasteWidget(spec, boxes, "s_notes")
    expect(at(notes)).toMatchObject({ section: { id: "s_notes" }, widget: { x: 16, y: 0 } })
    expect(heights(notes.spec)).toEqual([136, 232, 120])
    // Onto another sheet's section, nothing there: where it sat.
    const sheets = addPage(spec, createPage(spec))
    const elsewhere = pasteWidget(sheets, boxes, sheets.pages[1].sections[0].id)
    expect(at(elsewhere)).toMatchObject({ page: { id: sheets.pages[1].id }, widget: { x: 16, y: 16 } })

    // Held at its section's bottom right corner, it sits over the one there.
    const full = { ...boxes, id: "w_full", x: 0, y: 0, w: 1280, h: 48 }
    const corner = addWidget(spec, "s_notes", full)
    expect(at(pasteWidget(corner, full, "s_notes"))?.widget).toMatchObject({ x: 0, y: 0 })
    expect(() => pasteWidget(spec, boxes, "missing")).toThrow("No sheet has a section missing")
  })

  it("keeps a component inside its sheet's width as it is added, placed, moved or copied, the sheet widening only for one wider than it or resized past its right edge", () => {
    // 1280 wide.
    const spec = stacked()
    const width = (form: FormSpec) => form.pages[0].width
    const note = { ...createWidget("heading", { x: 1000, y: 0, w: 480, h: 48 }, blank()), id: "w_note" }

    // Past the right edge it stops there, 1280 less its width across, and the sheet keeps its width.
    expect(findWidget(addWidget(spec, "s_notes", note), "w_note")?.widget.x).toBe(800)
    expect(findWidget(placeWidget(spec, "w_boxes", "s_equipment", { x: 1000, y: 16, w: 400, h: 120 }), "w_boxes")?.widget.x).toBe(880)
    const moved = moveWidget(spec, "w_grid", { x: 900, y: 16 })
    expect(findWidget(moved, "w_grid")?.widget.x).toBe(560)
    expect(width(moved)).toBe(1280)
    // A copy of one at the edge stays at it, 16 below its original.
    const copied = duplicateWidget(moved, "w_grid")
    expect(findWidget(copied.spec, copied.id)?.widget).toMatchObject({ x: 560, y: 32 })
    // Wider than the sheet, it sits at its left edge, and the sheet widens to hold it.
    const wide = addWidget(spec, "s_notes", { ...note, w: 1500 })
    expect(findWidget(wide, "w_note")?.widget.x).toBe(0)
    expect(width(wide)).toBe(1500)
    // Resized past the right edge, the sheet widens to hold it, and never narrows of its own accord.
    const resized = updateWidget(spec, "w_grid", { x: 16, y: 16, w: 1400, h: 200 })
    expect(width(resized)).toBe(1416)
    expect(width(updateWidget(resized, "w_grid", { w: 400 }))).toBe(1416)
  })

  it("sets a sheet's width in whole pixels, never under what its components reach or 240, the form as given while it is that already or for a width the file cannot hold", () => {
    // Its Table reaches 736 across.
    const spec = stacked()
    const width = (form: FormSpec) => form.pages[0].width

    expect(width(setPageWidth(spec, "p", 1600))).toBe(1600)
    expect(width(setPageWidth(spec, "p", 900.4))).toBe(900)
    expect(width(setPageWidth(spec, "p", 500))).toBe(736)
    expect(width(setPageWidth(blank(), "p", 100))).toBe(240)
    // Its components stay where they are.
    expect(setPageWidth(spec, "p", 1600).pages[0].sections).toEqual(spec.pages[0].sections)
    expect(setPageWidth(spec, "p", 1280)).toBe(spec)
    expect(setPageWidth(spec, "p", Infinity)).toBe(spec)
    expect(setPageWidth(spec, "p", NaN)).toBe(spec)
    expect(setPageWidth(spec, "p", 2 ** 53)).toBe(spec)
    expect(() => setPageWidth(spec, "missing", 1000)).toThrow("The form has no sheet missing")
  })

  it("sets a sheet's height, its sections' heights summed, through its last section's, never under what that one's components reach or 48, the form as given while it is that already", () => {
    // 136 + 232 + 48, Notes empty.
    const spec = stacked()

    expect(heights(setPageHeight(spec, "p", 600))).toEqual([136, 232, 232])
    expect(heights(setPageHeight(spec, "p", 600.4))).toEqual([136, 232, 232])
    expect(setPageHeight(spec, "p", 300)).toBe(spec)
    expect(setPageHeight(spec, "p", 416)).toBe(spec)
    expect(setPageHeight(spec, "p", NaN)).toBe(spec)
    // A component in the last section keeps it as tall as it reaches, 100 + 40.
    const noting = addWidget(setSectionHeight(spec, "s_notes", 200), "s_notes", { ...createWidget("heading", { x: 16, y: 100, w: 480, h: 40 }, blank()), id: "w_note" })
    expect(heights(setPageHeight(noting, "p", 400))).toEqual([136, 232, 140])
    expect(() => setPageHeight(spec, "missing", 1000)).toThrow("The form has no sheet missing")
  })

  it("leaves its input untouched", () => {
    const before = stacked()
    const snapshot = JSON.stringify(before)

    addSection(before, "p", createSection(before.pages[0]), 0)
    renameSection(before, "s_policy", "Cover")
    setSectionShowWhen(before, "s_policy", { match: "any", conditions: [] })
    setSectionHeight(before, "s_policy", 400)
    fitSection(before, "s_equipment")
    moveSection(before, "p", 0, 2)
    splitSection(before, "s_equipment", 8, createSection(before.pages[0]))
    removeSection(before, "s_notes")
    addWidget(before, "s_notes", { ...createWidget("heading", { x: 0, y: 0, w: 480, h: 480 }, blank()), id: "w_note" })
    updateWidget(before, "w_boxes", { y: 400 })
    placeWidget(before, "w_boxes", "s_notes", { x: 0, y: 400, w: 400, h: 120 })
    moveWidget(before, "w_boxes", { x: 0, y: 400 })
    duplicateWidget(before, "w_grid")
    pasteWidget(before, findWidget(before, "w_grid")!.widget, "s_equipment")
    removeWidget(before, "w_grid")
    setPageWidth(before, "p", 2000)

    expect(JSON.stringify(before)).toBe(snapshot)
  })
})

describe("when sheets and components show", () => {
  const always = (): ShowWhen => ({ match: "all", conditions: [] })
  const ticked: Condition = { table: "policy", column: "bi", op: "ticked", values: [], field: null, days: 0 }
  const collection = (id: string, title: string, columns: [string, string][], showWhen: ShowWhen = always()) => ({
    name: id,
    id,
    type: "collection" as const,
    x: 0,
    y: 0,
    w: 720,
    h: 120,
    title,
    fields: columns.map(([tableId, columnId]) => ({ table: tableId, column: columnId })),
    show_when: showWhen,
    columns: 3, ...COLLECTION_OPTIONS, column_looks: [], spacers: [],
  })
  /**
   * A tick box and a class on the main sheet, in its section "Policy", and a sheet of
   * business interruption shown while the box is ticked, its limit in its section "Limits".
   */
  const covered = (): FormSpec => ({
    ...blank(),
    schema: {
      tables: [
        table("policy", {
          inputs: [
            column("bi", { type: "bool", label: "BI cover" }),
            column("class", { options: ["Motor", "Fleet"] }),
            column("start", { type: "date" }),
            column("extra"),
          ],
        }),
        table("bi", { inputs: [column("limit", { type: "float" })] }),
      ],
    },
    pages: [
      { id: "p", title: "Main", width: 1280, show_when: always(), sections: [section("s_main", "Policy", 136, [collection("w_policy", "Policy", [["policy", "bi"], ["policy", "class"]])])] },
      { id: "p_bi", title: "BI", width: 1280, show_when: { match: "all", conditions: [ticked] }, sections: [section("s_bi", "Limits", 136, [collection("w_bi", "Limits", [["bi", "limit"]])])] },
    ],
    sample: { bi: [{ limit: "500,000" }] },
  })

  it("creates sheets, sections and components always shown, each with a show_when of its own", () => {
    const spec = covered()
    expect(createPage(spec).show_when).toEqual(always())
    expect(createSection(spec.pages[0]).show_when).toEqual(always())
    const first = createWidget("collection", { x: 0, y: 0, w: 200, h: 100 }, blank())
    const second = createWidget("tableInput", { x: 0, y: 0, w: 200, h: 100 }, blank())
    const third = createWidget("heading", { x: 0, y: 0, w: 200, h: 40 }, blank())
    expect([first.show_when, second.show_when, third.show_when]).toEqual([always(), always(), always()])
    expect(first.show_when).not.toBe(second.show_when)
  })

  it("sets when a sheet, a section or a component shows, leaving its input untouched", () => {
    const spec = covered()
    const either: ShowWhen = { match: "any", conditions: [ticked, { table: "policy", column: "class", op: "equals", values: ["Fleet"], field: null, days: 0 }] }

    const next = setPageShowWhen(spec, "p_bi", either)
    expect(next.pages[1].show_when).toEqual(either)
    expect(next.pages[1].show_when).not.toBe(either)
    expect(spec.pages[1].show_when.conditions).toEqual([ticked])
    expect(() => setPageShowWhen(spec, "missing", either)).toThrow("The form has no sheet missing")
    expect(findSection(setSectionShowWhen(spec, "s_bi", either), "s_bi")?.section.show_when).toEqual(either)
    expect(findWidget(updateWidget(spec, "w_bi", { show_when: either }), "w_bi")?.widget.show_when).toEqual(either)
  })

  it("takes the conditions testing a column or a table out with it, wherever they are, a section's among them", () => {
    const onClass: Condition = { table: "policy", column: "class", op: "equals", values: ["Fleet"], field: null, days: 0 }
    let spec = updateWidget(covered(), "w_bi", { show_when: { match: "all", conditions: [onClass] } })
    spec = setSectionShowWhen(spec, "s_bi", { match: "any", conditions: [ticked, onClass] })
    expect(conditionUses(spec, "policy", "bi").map((holder) => holder.id)).toEqual(["p_bi", "s_bi"])
    expect(conditionUses(spec, "policy", "class").map((holder) => holder.id)).toEqual(["s_bi", "w_bi"])
    expect(conditionUses(spec, "policy").map((holder) => holder.id)).toEqual(["p_bi", "s_bi", "w_bi"])
    expect(conditionUses(spec, "bi")).toEqual([])

    const withoutBox = removeSchemaColumn(spec, "policy", "bi")
    expect(withoutBox.pages[1].show_when.conditions).toEqual([])
    // The section keeps its other condition, and its match.
    expect(findSection(withoutBox, "s_bi")?.section.show_when).toEqual({ match: "any", conditions: [onClass] })
    expect(findWidget(withoutBox, "w_bi")?.widget.show_when.conditions).toEqual([onClass])

    const withoutPolicy = removeSchemaTable(spec, "policy")
    expect(withoutPolicy.pages[1].show_when.conditions).toEqual([])
    expect(findSection(withoutPolicy, "s_bi")?.section.show_when.conditions).toEqual([])
    expect(findWidget(withoutPolicy, "w_bi")?.widget.show_when.conditions).toEqual([])
  })

  it("counts a test against another field among that field's uses, and takes it out with the field or its table", () => {
    const later: Condition = { table: "bi", column: "limit", op: "above", values: [], field: null, days: 0 }
    const againstExtra: Condition = { table: "policy", column: "class", op: "contains", values: [], field: { table: "policy", column: "extra" }, days: 0 }
    const againstLimit: Condition = { ...later, field: { table: "bi", column: "limit" } }
    let spec = updateWidget(covered(), "w_bi", { show_when: { match: "all", conditions: [againstExtra] } })
    spec = setSectionShowWhen(spec, "s_bi", { match: "all", conditions: [againstLimit] })
    expect(conditionUses(spec, "policy", "extra").map((holder) => holder.id)).toEqual(["w_bi"])
    expect(conditionUses(spec, "policy").map((holder) => holder.id)).toEqual(["p_bi", "w_bi"])

    const withoutExtra = removeSchemaColumn(spec, "policy", "extra")
    expect(findWidget(withoutExtra, "w_bi")?.widget.show_when.conditions).toEqual([])
    expect(findSection(withoutExtra, "s_bi")?.section.show_when.conditions).toEqual([againstLimit])
    // A condition whose field's table goes goes with it, though its own table stays.
    const fieldOnBi: Condition = { ...againstExtra, field: { table: "bi", column: "limit" } }
    const withoutBi = removeSchemaTable(updateWidget(spec, "w_policy", { show_when: { match: "all", conditions: [fieldOnBi] } }), "bi")
    expect(findWidget(withoutBi, "w_policy")?.widget.show_when.conditions).toEqual([])
  })

  it("gives a field a Show when of its own in its look, which its uses count and its column takes out with it", () => {
    const bi = { table: "policy", column: "bi" }
    const klass = { table: "policy", column: "class" }
    const onClass: Condition = { table: "policy", column: "class", op: "equals", values: ["Fleet"], field: null, days: 0 }
    const policy = (form: FormSpec) => findWidget(form, "w_policy")?.widget as Extract<Widget, { type: "collection" }>
    const spec = setColumnLook(covered(), "w_policy", bi, { show_when: { match: "any", conditions: [onClass] } })
    expect(policy(spec).column_looks).toEqual([{ ...bi, ...PLAIN_COLUMN_LOOK, show_when: { match: "any", conditions: [onClass] } }])
    expect(hasOwnLook(columnLook(policy(spec), bi))).toBe(false)
    expect(conditionUses(spec, "policy", "class").map((holder) => holder.id)).toEqual(["w_policy"])

    // Clear puts back its look and keeps its Show when; emptied of conditions, it always
    // shows, so a look that sets nothing else goes.
    const bold = setColumnLook(spec, "w_policy", bi, { bold: true })
    expect(hasOwnLook(columnLook(policy(bold), bi))).toBe(true)
    expect(policy(setColumnLook(bold, "w_policy", bi, "clear")).column_looks).toEqual(policy(spec).column_looks)
    expect(policy(setColumnLook(spec, "w_policy", bi, { show_when: { match: 2, conditions: [] } })).column_looks).toEqual([])
    expect(policy(setColumnLook(bold, "w_policy", bi, { show_when: { match: 2, conditions: [] } })).column_looks).toEqual([
      { ...bi, ...PLAIN_COLUMN_LOOK, bold: true, show_when: { match: "all", conditions: [] } },
    ])

    // Its conditions go with the column they test, and its look with them while it sets nothing else.
    expect(policy(removeSchemaColumn(spec, "policy", "class")).column_looks).toEqual([])
    expect(policy(removeSchemaColumn(setColumnLook(spec, "w_policy", bi, { bold: true }), "policy", "class")).column_looks).toEqual([
      { ...bi, ...PLAIN_COLUMN_LOOK, bold: true, show_when: { match: "all", conditions: [] } },
    ])
    expect(policy(removeSchemaColumn(spec, "policy", "start")).column_looks).toEqual(policy(spec).column_looks)

    // Pasted after the column it tests is gone, the copy holds no condition on it.
    const copied = policy(spec)
    const pasted = pasteWidget(removeSchemaColumn(spec, "policy", "class"), copied, "s_main")
    expect((findWidget(pasted.spec, pasted.id)?.widget as Extract<Widget, { type: "collection" }>).column_looks).toEqual([])

    // A field waiting on itself is named on its component, by its label.
    const own = setColumnLook(covered(), "w_policy", klass, { show_when: { match: "all", conditions: [onClass] } })
    expect(widgetProblems(own).map((p) => p.message)).toEqual([
      'Collection "Policy"\'s field "Class" waits on class, which is only on fields that hide with it, so it could not show again once hidden',
    ])
  })

  it("counts a Heading's conditions as any component's, and takes them out with their column or table", () => {
    const onClass: Condition = { table: "policy", column: "class", op: "equals", values: ["Fleet"], field: null, days: 0 }
    const heading = { ...createWidget("heading", { x: 0, y: 0, w: 480, h: 40 }, blank()), id: "w_head", text: "Fleet", show_when: { match: "all" as const, conditions: [onClass] } }
    const spec = addWidget(covered(), "s_main", heading)
    expect(conditionUses(spec, "policy", "class").map((holder) => holder.id)).toEqual(["w_head"])

    expect(findWidget(removeSchemaColumn(spec, "policy", "class"), "w_head")?.widget.show_when.conditions).toEqual([])
    expect(findWidget(removeSchemaTable(spec, "policy"), "w_head")?.widget.show_when.conditions).toEqual([])
    expect(findWidget(removeSchemaColumn(spec, "policy", "bi"), "w_head")?.widget.show_when.conditions).toEqual([onClass])
  })

  it("says what stops a sheet's or a component's conditions doing what they say", () => {
    const spec = covered()
    expect([...pageProblems(spec), ...widgetProblems(spec)]).toEqual([])

    // Retyped under its condition: the test no longer fits.
    expect(pageProblems(changeSchemaColumnType(spec, "policy", "bi", "str")).map((p) => p.message)).toEqual([
      'Sheet "BI" tests bi with "is ticked", which a Text column cannot take',
    ])
    // A value no allowed value can match.
    const property = updateWidget(spec, "w_bi", { show_when: { match: "all", conditions: [{ table: "policy", column: "class", op: "one_of", values: ["Fleet", "Property"], field: null, days: 0 }] } })
    expect(widgetProblems(property).map((p) => p.message)).toEqual([
      'Collection "Limits" tests class against "Property", which isn\'t one of its allowed values',
    ])
    // Tested only on the sheet it shows, or on no component: nothing could show the sheet again.
    expect(pageProblems(setPageShowWhen(spec, "p_bi", { match: "all", conditions: [{ table: "bi", column: "limit", op: "filled", values: [], field: null, days: 0 }] })).map((p) => p.message)).toEqual([
      'Sheet "BI" waits on limit, which is only on components that hide with it, so it could not show again once hidden',
    ])
    expect(pageProblems(setPageShowWhen(spec, "p_bi", { match: "all", conditions: [{ table: "policy", column: "extra", op: "filled", values: [], field: null, days: 0 }] })).map((p) => p.message)).toEqual([
      'Sheet "BI" waits on extra, which is on no Table or Collection',
    ])
    // A Chart only plots, so a column only a Chart plots is on no Table or Collection either.
    const plotted = addWidget(changeSchemaColumnType(spec, "policy", "extra", "float"), "s_main", {
      ...createWidget("chart", { x: 0, y: 240, w: 480, h: 280 }, blank()),
      fields: [{ table: "policy", column: "extra" }],
    })
    expect(pageProblems(setPageShowWhen(plotted, "p_bi", { match: "all", conditions: [{ table: "policy", column: "extra", op: "filled", values: [], field: null, days: 0 }] })).map((p) => p.message)).toEqual([
      'Sheet "BI" waits on extra, which is on no Table or Collection',
    ])
    // A Heading's conditions are checked as any component's, and it is named by its text.
    const headed = addWidget(spec, "s_bi", {
      ...createWidget("heading", { x: 0, y: 160, w: 480, h: 40 }, blank()),
      text: "Business interruption",
      show_when: { match: "all", conditions: [{ table: "policy", column: "gone", op: "filled", values: [], field: null, days: 0 }] },
    })
    expect(widgetProblems(headed).map((p) => p.message)).toEqual(['Heading "Business interruption" tests a column that is no longer in the schema'])
  })

  it("names a condition on the price on what takes values typed, and never on what takes nothing typed", () => {
    const base = covered()
    const premium = table("premium", { outputs: [column("referral_count", { type: "int" })] })
    const spec = { ...base, schema: { tables: [...base.schema.tables, premium] } }
    const referred: Condition = { table: "premium", column: "referral_count", op: "above", values: ["0"], field: null, days: 0 }
    const never = "tests referral_count, a part of the price, which hides only what takes nothing typed: here it is never applied"
    // The section holds the policy's Collection, which takes values typed, and so do both.
    expect(sectionProblems(setSectionShowWhen(spec, "s_main", { match: "all", conditions: [referred] }))).toEqual([{ sectionId: "s_main", message: `Section "Policy" ${never}` }])
    expect(widgetProblems(updateWidget(spec, "w_policy", { show_when: { match: "all", conditions: [referred] } })).map((p) => p.message)).toEqual([`Collection "Policy" ${never}`])

    // A Heading takes nothing typed: there it is no problem.
    const note = { ...createWidget("heading", { x: 0, y: 0, w: 200, h: 40 }, blank()), id: "w_note", text: "Refer", show_when: { match: "all" as const, conditions: [referred] } }
    const noted = addWidget(spec, "s_bi", note)
    expect(widgetProblems(noted).filter((p) => p.widgetId === "w_note")).toEqual([])
  })

  it("says what stops a section's conditions doing what they say, naming the section by its title", () => {
    const spec = covered()
    const showing = (id: string, condition: Condition) => sectionProblems(setSectionShowWhen(spec, id, { match: "all", conditions: [condition] }))
    expect(sectionName(spec.pages[1].sections[0])).toBe('Section "Limits"')
    expect(sectionProblems(spec)).toEqual([])

    // A test its column's type does not take.
    expect(showing("s_main", { table: "policy", column: "class", op: "ticked", values: [], field: null, days: 0 })).toEqual([
      { sectionId: "s_main", message: 'Section "Policy" tests class with "is ticked", which a Text column cannot take' },
    ])
    // A value no allowed value can match.
    expect(showing("s_bi", { table: "policy", column: "class", op: "equals", values: ["Property"], field: null, days: 0 })).toEqual([
      { sectionId: "s_bi", message: 'Section "Limits" tests class against "Property", which isn\'t one of its allowed values' },
    ])
    // Tested only inside the section it shows, or on no component: nothing could show the section again.
    expect(showing("s_bi", { table: "bi", column: "limit", op: "filled", values: [], field: null, days: 0 })).toEqual([
      { sectionId: "s_bi", message: 'Section "Limits" waits on limit, which is only on components that hide with it, so it could not show again once hidden' },
    ])
    expect(showing("s_main", { table: "policy", column: "extra", op: "filled", values: [], field: null, days: 0 })).toEqual([
      { sectionId: "s_main", message: 'Section "Policy" waits on extra, which is on no Table or Collection' },
    ])
  })

  it("reads conditions as sentences by their columns' labels", () => {
    const spec = covered()
    const onClass: Condition = { table: "policy", column: "class", op: "one_of", values: ["Motor", "Fleet"], field: null, days: 0 }
    expect(conditionText(spec, ticked)).toBe("BI cover is ticked")
    expect(conditionText(spec, onClass)).toBe("Class is one of Motor, Fleet")
    expect(conditionText(spec, { table: "policy", column: "start", op: "above", values: ["2026-01-01"], field: null, days: 0 })).toBe("Start is after 2026-01-01")
    expect(conditionText(spec, { table: "policy", column: "gone", op: "filled", values: [], field: null, days: 0 })).toBe("A missing column is filled")

    expect(showWhenText(spec, always())).toBe("Always shows")
    expect(showWhenText(spec, { match: "all", conditions: [ticked] })).toBe("Shows when BI cover is ticked")
    expect(showWhenText(spec, { match: "any", conditions: [ticked, onClass] })).toBe(
      "Shows when any of these are true: BI cover is ticked; Class is one of Motor, Fleet",
    )
  })

  /** `covered`, with a many-row table of drivers, its ages on a Table in `sectionId` and its covers on none. */
  const listed = (sectionId = "s_main"): FormSpec => {
    const spec = covered()
    const columns = [column("age", { type: "int", label: "Age" }), column("cover", { options: ["Full", "Partial"] })]
    spec.schema.tables.push(table("drivers", { rows: "many", inputs: columns }))
    return addWidget(spec, sectionId, { name: "w_drivers",
      id: "w_drivers",
      type: "tableInput",
      x: 0,
      y: 0,
      w: 720,
      h: 120,
      title: "Drivers",
      rows: 3,
      ...TABLE_OPTIONS,
      fields: [{ table: "drivers", column: "age" }],
      show_when: always(),
    })
  }
  const young: RowsCondition = { table: "drivers", rows: "any", where: [{ column: "age", op: "below", values: ["25"], field: null, days: 0 }] }
  const twoDrivers: RowCount = { table: "drivers", where: [], op: "at_least", count: 2 }
  const aged: RowCount = { table: "drivers", where: [{ column: "age", op: "filled", values: [], field: null, days: 0 }], op: "at_least", count: 1 }
  const ageSum: RowTotal = { table: "drivers", total: "sum", column: "age", where: [], op: "above", value: "50" }

  it("takes what a group's conditions test of a column out with it, a group left with none with it, and a count out with its table alone", () => {
    const onClass: Condition = { table: "policy", column: "class", op: "equals", values: ["Fleet"], field: null, days: 0 }
    const spec = setSectionShowWhen(listed(), "s_bi", {
      match: "all",
      conditions: [onClass, { match: "any", conditions: [young, twoDrivers, aged, ageSum] }, { match: "any", conditions: [ticked] }],
    })
    expect(conditionUses(spec, "drivers", "age").map((holder) => holder.id)).toEqual(["s_bi"])
    expect(conditionUses(spec, "drivers").map((holder) => holder.id)).toEqual(["s_bi"])
    expect(conditionUses(spec, "policy", "bi").map((holder) => holder.id)).toEqual(["p_bi", "s_bi"])
    const shown = (next: FormSpec) => findSection(next, "s_bi")?.section.show_when

    // In any row with no test left goes, as does a total of the column; a count keeps counting.
    expect(shown(removeSchemaColumn(spec, "drivers", "age"))).toEqual({
      match: "all",
      conditions: [onClass, { match: "any", conditions: [twoDrivers, { ...aged, where: [] }] }, { match: "any", conditions: [ticked] }],
    })
    expect(shown(removeSchemaColumn(spec, "policy", "bi"))).toEqual({
      match: "all",
      conditions: [onClass, { match: "any", conditions: [young, twoDrivers, aged, ageSum] }],
    })
    expect(conditionUses(spec, "drivers", "cover")).toEqual([])
    expect(shown(removeSchemaTable(spec, "drivers"))).toEqual({ match: "all", conditions: [onClass, { match: "any", conditions: [ticked] }] })
  })

  it("says what stops a group's conditions and a count doing what they say", () => {
    const spec = listed("s_bi")
    expect([...pageProblems(spec), ...sectionProblems(spec), ...widgetProblems(spec)]).toEqual([])
    const showing = (next: FormSpec, showWhen: ShowWhen) => pageProblems(setPageShowWhen(next, "p_bi", showWhen)).map((p) => p.message)

    // A condition in a group that cannot hold is named as any other.
    const classTicked: Condition = { table: "policy", column: "class", op: "ticked", values: [], field: null, days: 0 }
    expect(showing(spec, { match: "all", conditions: [{ match: "any", conditions: [ticked, classTicked] }] })).toEqual([
      'Sheet "BI" tests class with "is ticked", which a Text column cannot take',
    ])
    // Rows typed only on the sheet the count shows, or on no Table: nothing could show it again.
    expect(showing(spec, { match: "all", conditions: [twoDrivers] })).toEqual([
      'Sheet "BI" waits on the rows of drivers, which are only on components that hide with it, so it could not show again once hidden',
    ])
    expect(showing(removeWidget(spec, "w_drivers"), { match: "all", conditions: [twoDrivers] })).toEqual(['Sheet "BI" waits on the rows of drivers, which are on no Table'])
    // A condition on rows with tests waits on each column it tests, named while it is on no Table.
    expect(showing(spec, { match: "all", conditions: [young] })).toEqual([
      'Sheet "BI" waits on the rows of drivers, which are only on components that hide with it, so it could not show again once hidden',
    ])
    expect(showing(removeWidget(spec, "w_drivers"), { match: "all", conditions: [young] })).toEqual(['Sheet "BI" waits on age, which is on no Table'])
    // A test of a row against a value no allowed value can match.
    const uncovered: RowsCondition = { table: "drivers", rows: "any", where: [{ column: "cover", op: "equals", values: ["None"], field: null, days: 0 }] }
    expect(showing(spec, { match: "all", conditions: [uncovered] })).toEqual([
      'Sheet "BI" tests cover against "None", which isn\'t one of its allowed values',
      'Sheet "BI" waits on cover, which is on no Table',
    ])
  })

  it("reads a test against another field by that field's label, with its days", () => {
    const spec = listed()
    const field = (column: string) => ({ table: "drivers", column })
    expect(conditionText(spec, { table: "drivers", column: "age", op: "above", values: [], field: field("cover"), days: 0 })).toBe("Age is greater than Cover")
    const start: Condition = { table: "drivers", column: "age", op: "above", values: [], field: field("gone"), days: -1 }
    expect(conditionText(spec, start)).toBe("Age is greater than A missing column - 1 day")
    const rows: RowsCondition = { table: "drivers", rows: "any", where: [{ column: "age", op: "at_least", values: [], field: "cover", days: 30 }] }
    expect(conditionText(spec, rows)).toBe("Age is at least Cover + 30 days in any row of drivers")
  })

  it("reads a condition in any or every row, a count and a group as sentences", () => {
    const spec = listed()
    expect(conditionText(spec, young)).toBe("Age is less than 25 in any row of drivers")
    expect(conditionText(spec, { ...young, rows: "every", where: [{ column: "age", op: "filled", values: [], field: null, days: 0 }] })).toBe("Age is filled in every row of drivers")
    const full = { column: "cover", op: "equals" as const, values: ["Full"], field: null, days: 0 }
    expect(conditionText(spec, { ...young, where: [...young.where, full] })).toBe("Age is less than 25 and Cover equals Full in any row of drivers")
    expect(conditionText(spec, twoDrivers)).toBe("Number of rows in drivers is at least 2")
    expect(conditionText(spec, { ...twoDrivers, where: young.where })).toBe("Number of rows in drivers where Age is less than 25 is at least 2")
    expect(conditionText(spec, { table: "gone", where: [], op: "equals", count: 0 })).toBe("Number of rows in a missing table equals 0")
    expect(conditionText(spec, ageSum)).toBe("Sum of Age in drivers is greater than 50")
    expect(conditionText(spec, { ...ageSum, total: "average", where: [full] })).toBe("Average of Age in drivers where Cover equals Full is greater than 50")
    expect(conditionText(spec, { ...ageSum, total: "min", column: "gone" })).toBe("Smallest of A missing column in drivers is greater than 50")

    expect(showWhenText(spec, { match: "all", conditions: [ticked, { match: "any", conditions: [young, twoDrivers] }] })).toBe(
      "Shows when all of these are true: BI cover is ticked; any of (Age is less than 25 in any row of drivers, Number of rows in drivers is at least 2)",
    )
    expect(showWhenText(spec, { match: "all", conditions: [{ match: "any", conditions: [ticked] }] })).toBe("Shows when BI cover is ticked")
  })

  it("says when at least a number asks for more conditions than its Show when or a group holds", () => {
    const spec = listed()
    const showing = (showWhen: ShowWhen) => pageProblems(setPageShowWhen(spec, "p_bi", showWhen)).map((p) => p.message)
    const motor: Condition = { table: "policy", column: "class", op: "equals", values: ["Motor"], field: null, days: 0 }

    expect(showing({ match: 2, conditions: [ticked, motor] })).toEqual([])
    expect(showing({ match: 3, conditions: [ticked, motor] })).toEqual(['Sheet "BI" needs at least 3 conditions to hold but has only 2, so it never shows'])
    // With none it always shows, whatever the number.
    expect(showing({ match: 3, conditions: [] })).toEqual([])
    expect(showing({ match: "any", conditions: [ticked, { match: 2, conditions: [motor] }] })).toEqual([
      'Sheet "BI" has a group that needs at least 2 conditions to hold but holds only 1',
    ])
  })

  it("reads at least a number as a sentence, however many conditions it holds", () => {
    const spec = listed()
    expect(showWhenText(spec, { match: 2, conditions: [ticked, young, twoDrivers] })).toBe(
      "Shows when at least 2 of these are true: BI cover is ticked; Age is less than 25 in any row of drivers; Number of rows in drivers is at least 2",
    )
    expect(showWhenText(spec, { match: 2, conditions: [ticked] })).toBe("Shows when at least 2 of these are true: BI cover is ticked")
    expect(showWhenText(spec, { match: "all", conditions: [ticked, { match: 2, conditions: [young, twoDrivers] }] })).toBe(
      "Shows when all of these are true: BI cover is ticked; at least 2 of (Age is less than 25 in any row of drivers, Number of rows in drivers is at least 2)",
    )
    expect(showWhenText(spec, { match: "all", conditions: [{ match: 1, conditions: [ticked] }] })).toBe("Shows when at least 1 of (BI cover is ticked)")
  })

  it("prices what the sheets show: a condition that hides or shows a column changes the basis, a move does not", () => {
    const spec = covered()
    expect(pricingBasis(setPageShowWhen(spec, "p_bi", always()))).not.toBe(pricingBasis(spec))
    expect(pricingBasis(updateWidget(spec, "w_bi", { x: 100 }))).toBe(pricingBasis(spec))
    // A section's conditions hide its components' columns too, while its height changes nothing.
    const onFleet: ShowWhen = { match: "all", conditions: [{ table: "policy", column: "class", op: "equals", values: ["Fleet"], field: null, days: 0 }] }
    expect(pricingBasis(setSectionShowWhen(spec, "s_main", onFleet))).not.toBe(pricingBasis(spec))
    expect(pricingBasis(setSectionHeight(spec, "s_main", 400))).toBe(pricingBasis(spec))
    // A column the sheets hide is still declared to the pipeline, so one renamed or retyped
    // is priced anew, though the quote reads the same.
    expect(sheetVisibility(spec, spec.sample).hidden).toContain(columnKey("bi", "limit"))
    expect(pricingBasis(updateSchemaColumn(spec, "bi", "limit", { name: "cover_limit" }))).not.toBe(pricingBasis(spec))
    expect(pricingBasis(updateSchemaColumn(spec, "bi", "limit", { type: "int" }))).not.toBe(pricingBasis(spec))
  })
})

describe("charts", () => {
  /**
   * A one-row policy; equipment typed in many rows keyed by its index, each item's rate priced
   * in the same table; premiums priced for each row, a table of outputs alone keyed alike; and
   * claims keyed by an index of another name.
   */
  const schema = (): FormSchema => ({
    tables: [
      table("policy", {
        inputs: [
          column("sum_insured", { type: "float" }),
          column("excess", { type: "int" }),
          column("state"),
        ],
      }),
      table("equipment", {
        rows: "many",
        inputs: [
          column("table_index", { type: "int", index: "numbered" }),
          column("item", { label: "Item" }),
          column("value", { type: "float" }),
        ],
        outputs: [column("rate", { type: "float" })],
      }),
      table("premiums", {
        rows: "many",
        inputs: [],
        outputs: [column("table_index", { type: "int", index: "typed" }), column("premium", { type: "float" })],
      }),
      table("claims", {
        rows: "many",
        inputs: [column("claim", { type: "int", index: "numbered" }), column("paid", { type: "float" })],
      }),
    ],
  })
  const ref = (tableId: string, columnId: string): FieldRef => ({ table: tableId, column: columnId })
  const chart = (fields: FieldRef[], options: Partial<ChartWidget> = {}): ChartWidget => ({
    id: "w_chart",
    name: "w_chart",
    type: "chart",
    x: 0,
    y: 0,
    w: 480,
    h: 280,
    title: "Premiums",
    fields,
    show_when: { match: "all", conditions: [] },
    ...CHART_OPTIONS,
    ...options,
  })
  /** The schema with one sheet holding `widget` in its section. */
  const charted = (widget: ChartWidget): FormSpec => ({
    ...blank(),
    schema: schema(),
    pages: [{ ...blank().pages[0], sections: [section("s", "Section 1", 560, [widget])] }],
  })
  const problems = (widget: ChartWidget) => widgetProblems(charted(widget)).map((problem) => problem.message)
  const category = (spec: FormSpec) => {
    const found = findWidget(spec, "w_chart")?.widget
    return found?.type === "chart" ? found.category : undefined
  }

  it("counts the column labelling a Chart's rows as one it shows, and numbers the rows again once it is removed", () => {
    // Plotting premiums, its rows labelled by equipment's items.
    const spec = charted(chart([ref("premiums", "premium")], { category: ref("equipment", "item") }))

    expect(fieldUses(spec, "equipment", "item").map((w) => w.id)).toEqual(["w_chart"])
    expect(fieldUses(spec, "equipment").map((w) => w.id)).toEqual(["w_chart"])
    expect(fieldUses(spec, "equipment", "value")).toEqual([])

    expect(category(removeSchemaColumn(spec, "equipment", "value"))).toEqual(ref("equipment", "item"))
    expect(category(removeSchemaColumn(spec, "equipment", "item"))).toBeNull()
    expect(category(removeSchemaTable(spec, "equipment"))).toBeNull()
  })

  it("takes a Chart's rows from its first field's table, else from the column labelling them", () => {
    const spec = charted(chart([]))

    expect(chartGrain(spec.schema, chart([ref("equipment", "value")]))).toBe("numbered:equipment")
    // A table's inputs and outputs are one grain: its outputs' rows are its own.
    expect(chartGrain(spec.schema, chart([ref("equipment", "rate")]))).toBe("numbered:equipment")
    expect(chartGrain(spec.schema, chart([ref("policy", "sum_insured")], { category: ref("equipment", "item") }))).toBe("one")
    expect(chartGrain(spec.schema, chart([], { category: ref("premiums", "table_index") }))).toBe("typed:table_index=int")
    expect(chartGrain(spec.schema, chart([ref("gone", "x"), ref("claims", "paid")]))).toBe("numbered:claims")
    expect(chartGrain(spec.schema, chart([]))).toBeNull()
  })

  it("plots number columns other than the index", () => {
    const types: SchemaColumn["type"][] = ["int", "float", "str", "bool", "date"]
    const t = table("t")
    expect(types.map((type) => plottable(t, column("a", { type })))).toEqual([true, true, false, false, false])
    expect(plottable(t, column("table_index", { type: "int", index: "numbered" }))).toBe(false)
    // Nor the quote's option, an Integer at the head of a table holding the identity.
    const held = createSchemaTable(blank())
    expect(plottable(held, held.inputs[1])).toBe(false)
  })

  it("labels a many-row Chart's rows by the columns of the tables keyed alike, an output's included, but never the index", () => {
    const spec = charted(chart([]))
    const labels = (widget: ChartWidget) =>
      labelColumns(spec, widget).map(({ table: shown, columns }) => [shown.name, columns.map((c) => c.name)])

    expect(labels(chart([ref("equipment", "value")]))).toEqual([
      ["equipment", ["item", "value", "rate"]],
    ])
    const typed = setIndexKind(spec, "equipment", "typed")
    expect(labelColumns(typed, chart([ref("equipment", "value")])).map(({ table: shown, columns }) => [shown.name, columns.map((c) => c.name)])).toEqual([
      ["equipment", ["table_index", "item", "value", "rate"]],
      ["premiums", ["table_index", "premium"]],
    ])
    expect(labels(chart([ref("policy", "sum_insured")]))).toEqual([])
    expect(labels(chart([]))).toEqual([])
  })

  it("says what stops a Chart plotting what it should", () => {
    expect(widgetName(chart([], { title: "" }))).toBe("A Chart")
    expect(problems(chart([]))).toEqual(['Chart "Premiums" shows no fields'])
    expect(problems(chart([ref("policy", "sum_insured"), ref("policy", "gone")]))).toEqual([
      'Chart "Premiums" shows a column that is no longer in the schema',
    ])
    expect(problems(chart([ref("policy", "state")]))).toEqual(['Chart "Premiums" plots State, which is not a number'])
    expect(problems(chart([ref("equipment", "item")]))).toEqual(['Chart "Premiums" plots Item, which is not a number'])
    expect(problems(chart([ref("equipment", "table_index")]))).toEqual(['Chart "Premiums" plots Table index, which numbers the rows'])
    expect(problems(chart([ref("equipment", "value")], { category: ref("equipment", "gone") }))).toEqual([
      'Chart "Premiums" labels its rows by a column that is no longer in the schema',
    ])
    expect(problems(chart([ref("equipment", "value"), ref("claims", "paid")]))).toEqual([
      'Chart "Premiums" shows tables whose rows do not line up',
    ])
    expect(problems(chart([ref("equipment", "value")], { category: ref("claims", "paid") }))).toEqual([
      'Chart "Premiums" shows tables whose rows do not line up',
    ])
    expect(problems(chart([ref("equipment", "value"), ref("equipment", "rate")], { chart_type: "pie" }))).toEqual([
      'Chart "Premiums" is a pie of many rows, so it plots only its first field',
    ])
  })

  it("finds nothing wrong with a Chart of one-row tables, or of input and output tables keyed alike", () => {
    expect(problems(chart([ref("policy", "sum_insured"), ref("policy", "excess")]))).toEqual([])
    expect(problems(chart([ref("policy", "sum_insured"), ref("policy", "excess")], { chart_type: "pie" }))).toEqual([])
    expect(
      widgetProblems(setIndexKind(charted(chart([ref("equipment", "value"), ref("equipment", "rate"), ref("premiums", "premium")], { category: ref("premiums", "table_index") })), "equipment", "typed")),
    ).toEqual([])
  })
})

describe("outputs lined up with a grid's rows", () => {
  // The grid holds rows by column name, as the pricing answers them.
  const claims = table("claims", { rows: "many", inputs: [column("claim_number", { type: "int", index: "numbered" }), column("claim")] })
  // Equipment's items typed and each one's premium priced: one table, keyed by its index.
  const equipment = table("equipment", {
    rows: "many",
    inputs: [column("table_index", { type: "int", index: "typed" }), column("item"), column("value", { type: "float" })],
    outputs: [column("premium", { type: "float" })],
  })
  // Outputs alone keyed alike, and keyed otherwise.
  const charges = table("charges", { rows: "many", inputs: [], outputs: [column("table_index", { type: "int", index: "typed" }), column("charge", { type: "float" })] })
  const fees = table("fees", { rows: "many", inputs: [], outputs: [column("fee", { index: "typed" })] })
  const schema: FormSchema = { tables: [claims, equipment, charges, fees] }
  const price = (typed: Record<string, unknown>[]) => ({
    sample: { equipment: typed },
    tables: {
      equipment: [{ table_index: 3, premium: 20 }, { table_index: 1, premium: 10 }],
      charges: [{ table_index: 1, charge: 5 }],
      fees: [{ fee: "x" }],
    },
  })
  const typed = [{ table_index: 1, item: "A", value: 1 }, { table_index: 3, item: "B" }]

  it("lines a table's own outputs up with its typed rows by key, and another's through the first input table keyed alike", () => {
    const held: Record<string, Record<string, string>[]> = { equipment: [{ table_index: "1", item: "A", value: "1" }, {}, { table_index: "3", item: "B" }] }
    const lined = linedUpOutputs([claims, equipment], [equipment, charges, fees], held, 4, price(typed), schema)

    expect([...lined.keys()]).toEqual(["equipment", "charges"])
    // The answer came in another order: each row by its key value, never its place.
    expect(lined.get("equipment")).toEqual([{ table_index: 1, premium: 10 }, undefined, { table_index: 3, premium: 20 }, undefined])
    expect(lined.get("charges")).toEqual([{ table_index: 1, charge: 5 }, undefined, undefined, undefined])
    expect(linedUpOutputs([claims, equipment], [equipment], held, 4, null, schema)).toEqual(new Map())
  })

  it("lines outputs alone up with the first one's answer, the others by its keys, nothing before a price", () => {
    // Premiums keyed by item; a second output keyed alike, answered in another order and short a row.
    const premiums = table("premiums", { rows: "many", inputs: [], outputs: [column("item", { index: "typed" })] })
    const byItem = table("by_item", { rows: "many", inputs: [], outputs: [column("item", { index: "typed" })] })
    const answered = answeredOutputs([premiums, byItem], {
      sample: {},
      tables: { premiums: [{ item: "B", premium: 20 }, { item: "A", premium: 10 }], by_item: [{ item: "A", charge: 1 }] },
    })

    expect([...answered.keys()]).toEqual(["premiums", "by_item"])
    expect(answered.get("premiums")).toEqual([{ item: "B", premium: 20 }, { item: "A", premium: 10 }])
    expect(answered.get("by_item")).toEqual([undefined, { item: "A", charge: 1 }])
    // A different index name gives no matching row.
    const renamed = { ...premiums, outputs: premiums.outputs.map((c) => ({ ...c, name: "other_item" })) }
    expect(answeredOutputs([renamed, byItem], { sample: {}, tables: { premiums: [{ other_item: "B" }, { other_item: "A" }], by_item: [{ item: "A" }] } }).get("by_item")).toEqual([undefined, undefined])
    expect(answeredOutputs([premiums], null)).toEqual(new Map())
    expect(answeredOutputs([], price([]))).toEqual(new Map())
    // A table with inputs shown by its outputs alone: its answer's rows, another matched by its key, carried in the answer.
    const own = answeredOutputs([equipment, charges], price(typed))
    expect(own.get("equipment")).toEqual([{ table_index: 3, premium: 20 }, { table_index: 1, premium: 10 }])
    expect(own.get("charges")).toEqual([undefined, { table_index: 1, charge: 5 }])
  })

  it("reads the grid's rows as the quote does: a value in a column it leaves out fills no row", () => {
    const quoted: FormSchema = { tables: [{ ...equipment, inputs: equipment.inputs.filter((c) => c.name !== "value") }, charges] }
    const held: Record<string, Record<string, string>[]> = { equipment: [{ value: "5" }, { table_index: "2", item: "A" }] }
    const lined = linedUpOutputs([equipment], [equipment], held, 2, { sample: { equipment: [{ table_index: 2, item: "A" }] }, tables: { equipment: [{ table_index: 2, premium: 10 }] } }, quoted)

    expect(lined.get("equipment")).toEqual([undefined, { table_index: 2, premium: 10 }])
  })
})

describe("Imports and Exports", () => {
  const rect = { x: 16, y: 16, w: 160, h: 40 }
  const details = table(QUOTE_DETAILS_NAME, {
    inputs: [column("quote_reference"), column("quote_option", { type: "int" }), column("insured"), column("stage")],
  })
  const layers = table("layers", {
    rows: "many",
    inputs: [
      column("quote_reference"),
      column("quote_option", { type: "int" }),
      column("table_index", { type: "int", index: "numbered" }),
      column("limit", { type: "float" }),
      column("excess", { type: "float" }),
    ],
    outputs: [column("layer_premium", { type: "float" })],
  })
  const premiums = table("premiums", { outputs: [column("total", { type: "float" })] })
  /** A form with quote_details, a many-row input table and an output table, and an Import and an Export on its sheet. */
  const buttons = (): FormSpec => {
    let spec = blank()
    for (const added of [details, layers, premiums]) spec = addSchemaTable(spec, added)
    spec = addWidget(spec, "s", { ...createWidget("import", rect, spec), id: "w_in" })
    return addWidget(spec, "s", { ...createWidget("export", { ...rect, x: 192 }, spec), id: "w_out" })
  }
  const imported = (spec: FormSpec) => findWidget(spec, "w_in")!.widget as ImportWidget
  const exported = (spec: FormSpec) => findWidget(spec, "w_out")!.widget as ExportWidget
  const parameters = (spec: FormSpec) => (imported(spec).source as SqlImport).parameters
  const problems = (spec: FormSpec, id: string) => widgetProblems(spec).flatMap((problem) => (problem.widgetId === id ? [problem.message] : []))

  it("starts an Import from a CSV filling no table and an Export of no tables to a CSV, each labelled with its kind", () => {
    const spec = buttons()

    expect(imported(spec)).toEqual({
      id: "w_in",
      name: "import_1",
      ...rect,
      type: "import",
      label: "Import",
      show_when: { match: "all", conditions: [] },
      source: IMPORT_SOURCES.csv,
      table: null,
      mode: "replace",
      column_names: [],
      lookup: null,
    })
    expect(exported(spec).target).toEqual({ file_name: "{quote_reference}-{quote_option}", headers: "names", values: "raw", format: "csv", delimiter: "comma" })
    expect(showsFields(imported(spec))).toBe(false)
    expect(shownFields(spec.schema, imported(spec))).toEqual([])
    expect(problems(spec, "w_in")).toEqual(['Import "Import" fills no table'])
    expect(problems(spec, "w_out")).toEqual(['Export "Export" exports no tables'])
    expect(problems(updateWidget(spec, "w_in", { label: "  " }), "w_in")).toEqual(["An Import has no label", "An Import fills no table"])
    expect(() => updateWidget(spec, "w_in", { title: "x" })).toThrow("An Import has no title")
    const withHeading = addWidget(spec, "s", { ...createWidget("heading", { ...rect, y: 80 }, spec), id: "w_head" })
    expect(() => updateWidget(withHeading, "w_head", { label: "x" })).toThrow("Only an Import or an Export has label")
  })

  it("starts a format's settings afresh, keeping an Import's table and an Export's file between a CSV and a workbook", () => {
    let spec = setImportTable(buttons(), "w_in", "layers")
    spec = setColumnName(spec, "w_in", "limit", "Limit (GBP)")
    spec = updateImportSource(spec, "w_in", { delimiter: "tab" })
    spec = setImportFormat(spec, "w_in", "excel")
    expect(imported(spec).source).toEqual({ format: "excel", sheet: "", header_row: 1 })
    expect(imported(spec).column_names).toEqual([{ column: "limit", name: "Limit (GBP)" }])
    expect(setImportFormat(spec, "w_in", "excel")).toBe(spec)
    expect(() => updateImportSource(spec, "w_in", { delimiter: "comma" })).toThrow("An Import from excel has no delimiter")

    spec = updateExportTarget(spec, "w_out", { file_name: "{insured}", headers: "labels" })
    spec = setExportFormat(spec, "w_out", "excel")
    expect(exported(spec).target).toEqual({ file_name: "{insured}", headers: "labels", values: "raw", format: "excel" })
    expect(updateExportTarget(spec, "w_out", { file_name: "{insured}" })).toBe(spec)
  })

  it("drops an Import's column names as its table changes and takes a blank name away", () => {
    let spec = setImportTable(buttons(), "w_in", "layers")
    spec = setColumnName(spec, "w_in", "limit", "Limit")
    spec = setColumnName(spec, "w_in", "excess", "XS")
    spec = setColumnName(spec, "w_in", "limit", "Limit (GBP)")
    expect(imported(spec).column_names).toEqual([
      { column: "limit", name: "Limit (GBP)" },
      { column: "excess", name: "XS" },
    ])
    expect(setColumnName(spec, "w_in", "excess", "XS")).toBe(spec)
    spec = setColumnName(spec, "w_in", "excess", "  ")
    expect(imported(spec).column_names).toEqual([{ column: "limit", name: "Limit (GBP)" }])
    spec = setImportTable(spec, "w_in", QUOTE_DETAILS_NAME)
    expect(imported(spec).column_names).toEqual([])
  })

  it("fills only the columns an underwriter types, and gives a parameter a one-row input table's columns", () => {
    expect(importColumns(layers).map((c) => c.name)).toEqual(["limit", "excess"])
    expect(importColumns(details).map((c) => c.name)).toEqual(["insured"])
    expect(parameterColumns(details).map((c) => c.name)).toEqual(["quote_reference", "quote_option", "insured", "stage"])
    expect(parameterColumns(layers)).toEqual([])
    expect(parameterColumns(premiums)).toEqual([])
  })

  it("finds a query's parameters outside its quoted text and comments, a cast none", () => {
    const query = "select * from t where a = :ref and b=:ref and c in (:opt, ':quoted', \"x:col\") -- :comment\n/* :block */ and d::int = :Day_1"
    expect(queryParameters(query)).toEqual(["ref", "opt", "Day_1"])
    expect(queryParameters("select 'it''s :not' as x, :yes")).toEqual(["yes"])
    expect(queryParameters("")).toEqual([])
  })

  it("keeps a parameter's column while its query holds it, and says what a database's settings lack", () => {
    let spec = setImportTable(setImportFormat(buttons(), "w_in", "sql"), "w_in", "layers")
    expect(problems(spec, "w_in")).toEqual(['Import "Import" names no connection', 'Import "Import" has no query'])
    spec = updateImportSource(spec, "w_in", { connection: "policy_db" })
    spec = setImportQuery(spec, "w_in", "select * from layers where policy = :ref and option = :opt")
    spec = bindParameter(spec, "w_in", "ref", { table: QUOTE_DETAILS_NAME, column: "quote_reference" })
    spec = bindParameter(spec, "w_in", "opt", { table: "layers", column: "limit" })
    expect(problems(spec, "w_in")).toEqual(['Import "Import" gives :opt a column of a many-row table'])
    spec = bindParameter(spec, "w_in", "opt", null)
    expect(problems(spec, "w_in")).toEqual(['Import "Import" gives :opt no column'])
    spec = bindParameter(spec, "w_in", "opt", { table: QUOTE_DETAILS_NAME, column: "stage" })
    expect(problems(spec, "w_in")).toEqual([])
    expect(bindParameter(spec, "w_in", "opt", { table: QUOTE_DETAILS_NAME, column: "stage" })).toBe(spec)

    spec = setImportQuery(spec, "w_in", "select * from layers where policy = :ref")
    expect(parameters(spec)).toEqual([{ name: "ref", table: QUOTE_DETAILS_NAME, column: "quote_reference" }])
    const stray = structuredClone(spec)
    parameters(stray).push({ name: "gone", table: QUOTE_DETAILS_NAME, column: "insured" })
    expect(problems(stray, "w_in")).toEqual(['Import "Import" gives a column to :gone, which its query does not hold'])
  })

  it("gives an API's path parameters, and for a POST those it sends, a column, and says what its settings lack", () => {
    let spec = setImportTable(setImportFormat(buttons(), "w_in", "http"), "w_in", "layers")
    expect(imported(spec).source).toEqual(IMPORT_SOURCES.http)
    expect(problems(spec, "w_in")).toEqual(['Import "Import" names no connection'])
    spec = updateImportSource(spec, "w_in", { connection: "crm", rows: "data.layers" })
    spec = setImportPath(spec, "w_in", "/policies/{ref}/layers")
    expect(pathParameters("/a/{ref}/{opt}/{ref}")).toEqual(["ref", "opt"])
    expect(problems(spec, "w_in")).toEqual(['Import "Import" gives :ref no column'])
    spec = bindParameter(spec, "w_in", "ref", { table: QUOTE_DETAILS_NAME, column: "quote_reference" })
    expect(problems(spec, "w_in")).toEqual([])
    // A GET's path no longer holding a parameter drops its column; a POST sends every one given.
    expect(parameters(setImportPath(spec, "w_in", "/policies"))).toEqual([])
    spec = setImportPath(updateImportSource(spec, "w_in", { method: "POST" }), "w_in", "/quote")
    spec = bindParameter(spec, "w_in", "insured", { table: QUOTE_DETAILS_NAME, column: "insured" })
    expect(heldParameters(imported(spec).source as HttpImport)).toEqual(["ref", "insured"])
    expect(problems(spec, "w_in")).toEqual([])
    expect(() => setImportQuery(spec, "w_in", "select 1")).toThrow("which has no query")
  })

  it("offers an Import beside one of its parameters' fields, the field followed as it is renamed and dropped as it goes", () => {
    let spec = setImportTable(setImportFormat(buttons(), "w_in", "sql"), "w_in", "layers")
    spec = updateImportSource(spec, "w_in", { connection: "db" })
    spec = bindParameter(setImportQuery(spec, "w_in", "select :ins"), "w_in", "ins", { table: QUOTE_DETAILS_NAME, column: "insured" })
    spec = setImportLookup(spec, "w_in", { table: QUOTE_DETAILS_NAME, column: "insured" })
    expect(problems(spec, "w_in")).toEqual([])
    expect(setImportLookup(spec, "w_in", { table: QUOTE_DETAILS_NAME, column: "insured" })).toBe(spec)
    expect(buttonUses(spec, QUOTE_DETAILS_NAME, "insured").map((w) => w.id)).toEqual(["w_in"])
    expect(problems(setImportLookup(spec, "w_in", { table: QUOTE_DETAILS_NAME, column: "stage" }), "w_in")).toEqual([
      'Import "Import" looks up beside a column that is none of its parameters',
    ])
    expect(imported(updateSchemaColumn(spec, QUOTE_DETAILS_NAME, "insured", { name: "named" })).lookup).toEqual({ table: QUOTE_DETAILS_NAME, column: "named" })
    expect(imported(removeSchemaColumn(spec, QUOTE_DETAILS_NAME, "insured")).lookup).toBeNull()
  })

  it("says what stops an Import filling its table", () => {
    const spec = buttons()
    expect(problems(setImportTable(spec, "w_in", "premiums"), "w_in")).toEqual(['Import "Import" fills a table with no inputs, which pricing fills'])
    expect(problems(setImportTable(spec, "w_in", "missing"), "w_in")).toEqual(['Import "Import" fills a table that is no longer in the schema'])
    const index = structuredClone(setImportTable(spec, "w_in", "layers"))
    imported(index).column_names = [
      { column: "table_index", name: "Row" },
      { column: "gone", name: "Gone" },
    ]
    expect(problems(index, "w_in")).toEqual([
      'Import "Import" reads into a column that is no longer in the schema',
      'Import "Import" reads into a column an underwriter does not type',
    ])
    const perils = updateSchemaColumn(setIndexKind(setImportTable(spec, "w_in", "layers"), "layers", "values"), "layers", "table_index", { type: "str", options: ["Fire", "Flood"], options_source: { file: "perils.csv", column: "peril" } })
    expect(problems(perils, "w_in")).toEqual(['Import "Import" replaces the rows of layers, which has a row for each allowed value; only Update by key keeps them'])
    expect(problems(setImportMode(perils, "w_in", "update"), "w_in")).toEqual([])
  })

  it("exports each table once in the order ticked, names a database's tables, and says what stops it", () => {
    let spec = toggleExportTable(buttons(), "w_out", "layers")
    spec = toggleExportTable(spec, "w_out", QUOTE_DETAILS_NAME)
    expect(exported(spec).tables).toEqual(["layers", QUOTE_DETAILS_NAME])
    expect(problems(spec, "w_out")).toEqual(['Export "Export" exports more than one table to a CSV, which holds one'])
    spec = updateExportTarget(spec, "w_out", { file_name: "{insured}-{broker}" })
    expect(problems(setExportFormat(spec, "w_out", "excel"), "w_out")).toEqual(['Export "Export" names its file by {broker}, which is not a column of quote_details'])
    expect(fileNameTokens("{a}-{b}{a}")).toEqual(["a", "b", "a"])

    spec = toggleExportTable(spec, "w_out", "layers")
    expect(exported(spec).tables).toEqual([QUOTE_DETAILS_NAME])
  })

  it("finds the Imports and Exports a table or a column is used by, and removing it takes it out of them", () => {
    let spec = setImportFormat(setImportTable(buttons(), "w_in", "layers"), "w_in", "sql")
    spec = setColumnName(spec, "w_in", "excess", "XS")
    spec = setImportQuery(spec, "w_in", "select :ref, :ins")
    spec = bindParameter(spec, "w_in", "ref", { table: QUOTE_DETAILS_NAME, column: "quote_reference" })
    spec = bindParameter(spec, "w_in", "ins", { table: QUOTE_DETAILS_NAME, column: "insured" })
    spec = setExportFormat(toggleExportTable(spec, "w_out", "layers"), "w_out", "excel")

    expect(buttonUses(spec, "layers").map((w) => w.id)).toEqual(["w_in", "w_out"])
    expect(buttonUses(spec, "layers", "excess").map((w) => w.id)).toEqual(["w_in", "w_out"])
    expect(buttonUses(spec, "layers", "limit").map((w) => w.id)).toEqual(["w_in", "w_out"])
    expect(buttonUses(spec, QUOTE_DETAILS_NAME, "insured").map((w) => w.id)).toEqual(["w_in"])

    expect(parameters(removeSchemaColumn(spec, QUOTE_DETAILS_NAME, "insured")).map((p) => p.name)).toEqual(["ref"])
    expect(imported(removeSchemaColumn(spec, "layers", "excess")).column_names).toEqual([])
    const noLayers = removeSchemaTable(spec, "layers")
    expect(imported(noLayers)).toMatchObject({ table: null, column_names: [] })
    expect(exported(noLayers)).toMatchObject({ tables: [] })
    // Haute's own table stays, and what it gives an Import with it; a project's takes it out.
    expect(removeSchemaTable(spec, QUOTE_DETAILS_NAME)).toBe(spec)
    const given = bindParameter(setImportQuery(addSchemaTable(spec, table("policy", { inputs: [column("state")] })), "w_in", "select :st"), "w_in", "st", { table: "policy", column: "state" })
    expect(parameters(given).map((p) => p.name)).toEqual(["st"])
    expect(parameters(removeSchemaTable(given, "policy"))).toEqual([])
  })

  it("counts an Import as using each column it reads, by its own name or another, and an Export each column of a table it exports", () => {
    let spec = setImportTable(buttons(), "w_in", "layers")

    expect(buttonUses(spec, "layers", "limit").map((w) => w.id)).toEqual(["w_in"])
    expect(buttonUses(spec, "layers", "table_index")).toEqual([])
    expect(buttonUses(spec, "premiums", "total")).toEqual([])

    spec = toggleExportTable(spec, "w_out", "premiums")
    expect(buttonUses(spec, "premiums", "total").map((w) => w.id)).toEqual(["w_out"])
    expect(buttonUses(spec, "layers", "table_index")).toEqual([])
  })

  it("pastes an Import or an Export without what the schema has lost since it was copied", () => {
    let spec = setImportFormat(setImportTable(buttons(), "w_in", "layers"), "w_in", "sql")
    spec = setColumnName(spec, "w_in", "excess", "XS")
    spec = bindParameter(setImportQuery(spec, "w_in", "select :ins"), "w_in", "ins", { table: QUOTE_DETAILS_NAME, column: "insured" })
    spec = toggleExportTable(spec, "w_out", "layers")
    const copiedIn = imported(spec)
    const copiedOut = exported(spec)
    spec = removeSchemaColumn(removeSchemaColumn(spec, "layers", "excess"), QUOTE_DETAILS_NAME, "insured")

    const pastedIn = pasteWidget(spec, copiedIn, "s")
    expect(findWidget(pastedIn.spec, pastedIn.id)!.widget).toMatchObject({ table: "layers", column_names: [], source: { parameters: [] } })
    const withoutLayers = removeSchemaTable(spec, "layers")
    const pastedOut = pasteWidget(withoutLayers, copiedOut, "s")
    expect(findWidget(pastedOut.spec, pastedOut.id)!.widget).toMatchObject({ tables: [] })
    const pastedInto = pasteWidget(withoutLayers, copiedIn, "s")
    expect(findWidget(pastedInto.spec, pastedInto.id)!.widget).toMatchObject({ table: null, column_names: [] })
  })

  it("names an Import or an Export by its label", () => {
    const spec = updateWidget(buttons(), "w_out", { label: "Send to rating" })
    expect(widgetName(exported(spec))).toBe('Export "Send to rating"')
    expect(widgetName(imported(updateWidget(spec, "w_in", { label: "" })))).toBe("An Import")
  })

  describe("an Excel workbook of cells", () => {
    const cellsOf = (spec: FormSpec) => (exported(spec).target as ExcelCellsExport).cells
    const blocksOf = (spec: FormSpec) => (exported(spec).target as ExcelCellsExport).blocks
    const named = (spec: FormSpec) => problems(spec, "w_out").map((message) => message.replace(/^Export "Export" /, ""))
    const insured = { table: QUOTE_DETAILS_NAME, column: "insured" }
    const total = { table: "premiums", column: "total" }
    /** The Export to Excel laid out as cells, the insured's name and the total premium in its first two. */
    const cells = (): FormSpec => {
      let spec = setExcelLayout(setExportFormat(toggleExportTable(buttons(), "w_out", "layers"), "w_out", "excel"), "w_out", "cells")
      spec = addExportCell(spec, "w_out", insured)
      return addExportCell(spec, "w_out", total)
    }

    it("lays Excel out as cells and back, the file name kept, the other layout's settings started afresh and the tables gone", () => {
      let spec = updateExportTarget(setExportFormat(toggleExportTable(buttons(), "w_out", "layers"), "w_out", "excel"), "w_out", { file_name: "{insured}", headers: "labels" })

      spec = setExcelLayout(spec, "w_out", "cells")
      // Formatted to start, whatever the other layout's values.
      expect(exported(spec)).toMatchObject({ tables: [], target: { format: "excel_cells", file_name: "{insured}", values: "formatted", cells: [], blocks: [] } })
      expect(excelLayout(exported(spec).target as ExcelCellsExport)).toBe("cells")
      expect(setExcelLayout(spec, "w_out", "cells")).toBe(spec)
      // The Format still shows Excel, and choosing it changes nothing.
      expect(exportFormatShown(exported(spec).target.format)).toBe("excel")
      expect(setExportFormat(spec, "w_out", "excel")).toBe(spec)

      spec = setExcelLayout(spec, "w_out", "tables")
      expect(exported(spec).target).toEqual({ file_name: "{insured}", headers: "names", values: "raw", format: "excel" })
      expect(() => setExcelLayout(setExportFormat(spec, "w_out", "csv"), "w_out", "cells")).toThrow("not Excel")
    })

    it("keeps the file name of a workbook of cells to a CSV, starting its headers and values afresh", () => {
      const spec = updateExportTarget(cells(), "w_out", { file_name: "{insured}" })

      expect(exported(setExportFormat(spec, "w_out", "csv")).target).toEqual({ file_name: "{insured}", headers: "names", values: "raw", format: "csv", delimiter: "comma" })
      expect(() => updateExportTarget(spec, "w_out", { headers: "labels" })).toThrow("An Export to excel_cells has no headers")
    })

    it("writes a workbook of cells' numbers raw once its values are, the form as given while nothing changes", () => {
      const spec = cells()
      expect((exported(spec).target as ExcelCellsExport).values).toBe("formatted")
      expect(updateExportTarget(spec, "w_out", { values: "formatted" })).toBe(spec)
      const raw = updateExportTarget(spec, "w_out", { values: "raw" })
      expect(exported(raw).target).toMatchObject({ format: "excel_cells", values: "raw", cells: cellsOf(spec) })
    })

    it("adds a cell under the last on its sheet, its label under the last's label, the first on Sheet1 at A1 with no label", () => {
      let spec = cells()
      expect(cellsOf(spec)).toEqual([
        { ...insured, sheet: FIRST_CELL_SHEET, cell: "A1", label_cell: "", label: "", empty_text: "", true_false: null },
        { ...total, sheet: FIRST_CELL_SHEET, cell: "A2", label_cell: "", label: "", empty_text: "", true_false: null },
      ])

      spec = updateExportCell(spec, "w_out", 1, { sheet: "Slip", cell: "AB99" })
      spec = addExportCell(spec, "w_out", insured)
      expect(cellsOf(spec)[2]).toEqual({ ...insured, sheet: "Slip", cell: "AB100", label_cell: "", label: "", empty_text: "", true_false: null })
      const labelled = updateExportCell(spec, "w_out", 2, { label_cell: "AA100" })
      expect(cellsOf(addExportCell(labelled, "w_out", total))[3]).toEqual({ ...total, sheet: "Slip", cell: "AB101", label_cell: "AA101", label: "", empty_text: "", true_false: null })
      // Under a label's address that is no cell, or on the last row: no label.
      for (const label_cell of ["Insured", `A${LAST_CELL_ROW}`]) {
        expect(cellsOf(addExportCell(updateExportCell(spec, "w_out", 2, { label_cell }), "w_out", total))[3].label_cell).toBe("")
      }
      // Under a last cell that is no cell, or on the last row: A1.
      spec = updateExportCell(spec, "w_out", 2, { cell: "B03" })
      expect(cellsOf(addExportCell(spec, "w_out", total))[3].cell).toBe("A1")
      spec = updateExportCell(spec, "w_out", 2, { cell: `C${LAST_CELL_ROW}` })
      expect(cellsOf(addExportCell(spec, "w_out", total))[3].cell).toBe("A1")
      expect(nextCellAddress("Z9")).toBe("Z10")
    })

    it("changes a cell's column, sheet, address or label's address and takes a cell away, each the form as given while nothing changes", () => {
      let spec = cells()

      expect(updateExportCell(spec, "w_out", 0, { sheet: FIRST_CELL_SHEET })).toBe(spec)
      expect(updateExportCell(spec, "w_out", 0, { label_cell: "" })).toBe(spec)
      expect(setExportCellColumn(spec, "w_out", 0, insured)).toBe(spec)
      spec = setExportCellColumn(spec, "w_out", 0, { table: QUOTE_DETAILS_NAME, column: "quote_reference" })
      spec = updateExportCell(spec, "w_out", 0, { sheet: "Slip", cell: "B3", label_cell: "A3" })
      expect(cellsOf(spec)[0]).toEqual({ table: QUOTE_DETAILS_NAME, column: "quote_reference", sheet: "Slip", cell: "B3", label_cell: "A3", label: "", empty_text: "", true_false: null })
      expect(updateExportCell(spec, "w_out", 0, { cell: "B3", label_cell: "A3" })).toBe(spec)
      // A label of its own, taken away with the column it named.
      const named = updateExportCell(spec, "w_out", 0, { label: "Our reference" })
      expect(cellsOf(named)[0]).toMatchObject({ label_cell: "A3", label: "Our reference" })
      expect(updateExportCell(named, "w_out", 0, { label: "Our reference" })).toBe(named)
      expect(setExportCellColumn(named, "w_out", 0, { table: QUOTE_DETAILS_NAME, column: "quote_reference" })).toBe(named)
      expect(cellsOf(setExportCellColumn(named, "w_out", 0, insured))[0]).toMatchObject({ ...insured, label_cell: "A3", label: "" })
      spec = removeExportCell(spec, "w_out", 0)
      expect(cellsOf(spec)).toEqual([{ ...total, sheet: FIRST_CELL_SHEET, cell: "A2", label_cell: "", label: "", empty_text: "", true_false: null }])
      expect(() => removeExportCell(spec, "w_out", 3)).toThrow("has no cell 3")
      expect(() => addExportCell(buttons(), "w_out", insured)).toThrow("which writes no cells")
    })

    it("groups an Export's cells by sheet, whatever its case, in the order first named, and writes them grouped as it places, adds and renames", () => {
      const at = (field: FieldRef, sheet: string, cell: string, label_cell = "") => ({ ...field, sheet, cell, label_cell, label: "", empty_text: "", true_false: null })
      const holding = (list: ExcelCellsExport["cells"], blocks: ExportBlock[] = []): FormSpec => {
        const spec = structuredClone(cells())
        const target = exported(spec).target as ExcelCellsExport
        target.cells = list
        target.blocks = blocks
        return spec
      }
      const where = (spec: FormSpec) => cellsOf(spec).map((cell) => `${cell.sheet}!${cell.cell}`)
      // Slip, Other, then slip again: Slip's two together, first, as Excel makes Slip first.
      const interleaved = [at(insured, "Slip", "B1", "A1"), at(total, "Other", "C1"), at(total, "slip", "B2", "A2")]
      expect(cellsBySheet(interleaved).map((cell) => `${cell.sheet}!${cell.cell}`)).toEqual(["Slip!B1", "slip!B2", "Other!C1"])
      expect(cellSheets(interleaved)).toEqual(["Slip", "Other"])
      const grouped = holding(cellsBySheet(interleaved).map((cell) => ({ ...cell, sheet: cell.sheet === "slip" ? "Slip" : cell.sheet })))
      expect(groupExportCells(grouped, "w_out")).toBe(grouped)
      expect(exportCellsOf(grouped, "w_out")).toBe(cellsOf(grouped))
      // Grouped, each sheet under the spelling its cells first name it by, a table written to it too.
      const layers: ExportBlock = { table: "layers", sheet: "SLIP", cell: "D1", header: "labels", columns: ["limit"], true_false: null, column_texts: [] }
      const regrouped = groupExportCells(holding(interleaved, [layers]), "w_out")
      expect(where(regrouped)).toEqual(["Slip!B1", "Slip!B2", "Other!C1"])
      expect((exported(regrouped).target as ExcelCellsExport).blocks[0].sheet).toBe("Slip")

      // Placed within its sheet, into another (the order written grouped), and the form as given while it stays.
      expect(where(placeExportCell(holding(interleaved), "w_out", 1, 0, "slip"))).toEqual(["Slip!B2", "Slip!B1", "Other!C1"])
      expect(where(placeExportCell(holding(interleaved), "w_out", 1, 1, "OTHER"))).toEqual(["Slip!B1", "Other!B2", "Other!C1"])
      expect(where(placeExportCell(holding(interleaved), "w_out", 2, 2, "Slip"))).toEqual(["Slip!B1", "Slip!B2", "Slip!C1"])
      expect(where(placeExportCell(holding(interleaved), "w_out", 2, 2, "Notes"))).toEqual(["Slip!B1", "Slip!B2", "Notes!C1"])
      expect(placeExportCell(grouped, "w_out", 2, 2, "Other")).toBe(grouped)
      expect(() => placeExportCell(grouped, "w_out", 3, 0, "Slip")).toThrow("has no cell 3")

      // Added under the sheet's last cell and its label, or at A1 with no label on a sheet with none, last.
      expect(cellsOf(addExportCellTo(holding(interleaved), "w_out", "SLIP", insured))[2]).toEqual(at(insured, "Slip", "B3", "A3"))
      expect(cellsOf(addExportCellTo(holding(interleaved), "w_out", "Other", insured))[3]).toEqual(at(insured, "Other", "C2"))
      expect(cellsOf(addExportCellTo(holding(interleaved), "w_out", "Notes", insured))[3]).toEqual(at(insured, "Notes", "A1"))

      // Renamed on its cells and its tables, whatever their case; the form as given while nothing changes.
      const renamed = renameExportSheet(holding(interleaved, [layers]), "w_out", "slip", "Summary")
      expect(where(renamed)).toEqual(["Summary!B1", "Other!C1", "Summary!B2"])
      expect((exported(renamed).target as ExcelCellsExport).blocks[0].sheet).toBe("Summary")
      expect(renameExportSheet(grouped, "w_out", "Notes", "Summary")).toBe(grouped)
    })

    it("says what a workbook of cells writes to one place twice: cells, labels, a sheet in another case, and tables running over them", () => {
      const spec = cells()
      const at = (field: FieldRef, sheet: string, cell: string, label_cell = "") => ({ ...field, sheet, cell, label_cell, label: "", empty_text: "", true_false: null })
      const block = (sheet: string, cell: string, columns: string[]): ExportBlock => ({ table: "layers", sheet, cell, header: "labels", columns, true_false: null, column_texts: [] })
      const found = (cells: ExcelCellsExport["cells"], blocks: ExportBlock[] = []) => cellClashes(spec, { ...(exported(spec).target as ExcelCellsExport), cells, blocks })
      const clashes = (cells: ExcelCellsExport["cells"], blocks: ExportBlock[] = []) => found(cells, blocks).map((clash) => clash.text)

      expect(clashes([at(insured, "Slip", "B1", "A1"), at(total, "Slip", "B2", "A2")])).toEqual([])
      // A cell over a cell, and a label over a cell, a sheet matched whatever its case.
      expect(clashes([at(insured, "Slip", "B1"), at(total, "Slip", "B1")])).toEqual(["Slip!B1 is written by cell 1 (Insured) and cell 2 (Total)"])
      expect(clashes([at(insured, "Slip", "B1", "B2"), at(total, "slip", "B2", "A2"), at(total, "Slip", "C9", "A2")])).toEqual([
        "Slip!B2 is written by the label of cell 1 (Insured) and cell 2 (Total)",
        "slip!A2 is written by the label of cell 2 (Total) and the label of cell 3 (Total)",
      ])
      // Each with its sheet, in lower case, so the sheet can be marked.
      expect(found([at(insured, "Slip", "B1"), at(total, "SLIP", "B1")]).map((clash) => clash.sheet)).toEqual(["slip"])
      // An address that is not a cell clashes with nothing; its problem is its own.
      expect(clashes([at(insured, "Slip", "b 1"), at(total, "Slip", "b 1")])).toEqual([])
      // A table runs down from its address over its columns: over a cell, and over an earlier table.
      expect(
        clashes([at(insured, "Slip", "C9")], [block("Slip", "B3", ["limit", "layer_premium"]), block("SLIP", "C40", ["limit"]), block("Other", "C1", ["limit"]), block("Slip", "A1", [])]),
      ).toEqual([
        "Table 1 (layers) from Slip!B3 runs over Slip!C9, written by cell 1 (Insured)",
        "Table 2 (layers) from SLIP!C40 runs over table 1 (layers) from Slip!B3",
      ])
      // A cell above a table's address is clear of it.
      expect(clashes([at(insured, "Slip", "C1")], [block("Slip", "C2", ["limit"])])).toEqual([])

      // The footer and the export's problems read one pass: each finds a clash where the other does.
      const overlap = /more than once| over (the table |[A-Z]+[0-9]+, which)/
      const cases: [ExcelCellsExport["cells"], ExportBlock[]][] = [
        [[at(insured, "Slip", "B1", "A1"), at(total, "Slip", "B2", "A2")], []],
        [[at(insured, "Slip", "B1"), at(total, "slip", "B1")], []],
        [[at(insured, "Slip", "B1", "B2"), at(total, "Slip", "B2")], []],
        [[at(insured, "Slip", "b 1"), at(total, "Slip", "b 1")], []],
        [[at(insured, "Slip", "C9")], [block("Slip", "B3", ["limit", "layer_premium"])]],
        [[at(insured, "Slip", "C1")], [block("Slip", "C2", ["limit"])]],
        [[], [block("Slip", "B3", ["limit"]), block("SLIP", "B40", ["limit"])]],
        [[], [block("Slip", "B3", ["limit"]), block("Other", "B3", ["limit"])]],
      ]
      for (const [list, blocks] of cases) {
        const problems = cellsProblems(spec, { ...(exported(spec).target as ExcelCellsExport), cells: list, blocks })
        expect(found(list, blocks).length > 0).toBe(problems.some((problem) => overlap.test(problem)))
      }
    })

    it("finds the cell above, under, left or right of an address, none past the sheet's edge, and where a cell's label is", () => {
      expect(LABEL_POSITIONS.map((held) => labelAddress("B3", held.value))).toEqual(["B2", "B4", "A3", "C3"])
      expect(labelAddress("Z9", "right")).toBe("AA9")
      expect(labelAddress("AA9", "left")).toBe("Z9")
      expect(labelAddress("AZ1", "right")).toBe("BA1")
      expect(labelAddress("XFC1", "right")).toBe("XFD1")
      for (const [address, position] of [["XFD1", "right"], ["A1", "left"], ["A1", "above"], [`A${LAST_CELL_ROW}`, "under"], ["b3", "left"], ["", "under"]] as const) {
        expect(labelAddress(address, position)).toBeNull()
      }
      expect(labelPosition({ cell: "B3", label_cell: "" })).toBe("none")
      expect(labelPosition({ cell: "B3", label_cell: "A3" })).toBe("left")
      expect(labelPosition({ cell: "B3", label_cell: "B2" })).toBe("above")
      // Anywhere else, or typed unclean, is no position.
      for (const label_cell of ["D9", "a3", "A 3"]) expect(labelPosition({ cell: "B3", label_cell })).toBeNull()
      expect(labelPosition({ cell: "b 3", label_cell: "A3" })).toBeNull()
    })

    it("offers a cell the columns a sheet shows of the one-row tables", () => {
      const spec = cells()
      const offered = spec.schema.tables.flatMap((held) => cellColumns(held).map((shown) => `${held.name}.${shown.name}`))

      expect(offered).toContain(`${QUOTE_DETAILS_NAME}.insured`)
      expect(offered).toContain("premiums.total")
      expect(offered.filter((name) => name.startsWith("layers."))).toEqual([])
      // Another table's identity is not its own.
      expect(offered).not.toContain("premiums.quote_reference")
    })

    it("counts an Export as using the columns its cells and blocks write, which a rename renames and a removal keeps, named as a problem", () => {
      let spec = addBlockColumn(addExportBlock(cells(), "w_out", "layers"), "w_out", 0, "limit")

      expect(buttonUses(spec, "premiums").map((w) => w.id)).toEqual(["w_out"])
      expect(buttonUses(spec, "premiums", "total").map((w) => w.id)).toEqual(["w_out"])
      expect(buttonUses(spec, QUOTE_DETAILS_NAME, "stage")).toEqual([])
      expect(buttonUses(spec, "layers").map((w) => w.id)).toEqual(["w_out"])
      expect(buttonUses(spec, "layers", "limit").map((w) => w.id)).toEqual(["w_out"])
      expect(buttonUses(spec, "layers", "excess")).toEqual([])
      // An Export of cells keeps what it writes, so it is counted apart; an Export of tables is not.
      expect(keptUses(spec, "layers", "limit").map((w) => w.id)).toEqual(["w_out"])
      expect(keptUses(spec, "premiums").map((w) => w.id)).toEqual(["w_out"])
      expect(keptUses(setExportFormat(spec, "w_out", "csv"), "premiums")).toEqual([])

      spec = updateSchemaColumn(spec, "premiums", "total", { name: "gross" })
      expect(cellsOf(spec)[1]).toMatchObject({ table: "premiums", column: "gross" })
      spec = updateSchemaTable(spec, "premiums", { name: "price" })
      expect(cellsOf(spec)[1]).toMatchObject({ table: "price", column: "gross" })
      spec = updateSchemaTable(updateSchemaColumn(spec, "layers", "limit", { name: "cover" }), "layers", { name: "tiers" })
      expect(blocksOf(spec)).toEqual([{ table: "tiers", columns: ["cover"], sheet: "layers", cell: "A1", header: "labels", true_false: null, column_texts: [] }])
      expect(named(spec)).toEqual([])

      // Removed, a column or a table stays where it was written, each a problem until changed.
      const noInsured = removeSchemaColumn(spec, QUOTE_DETAILS_NAME, "insured")
      expect(cellsOf(noInsured)).toEqual(cellsOf(spec))
      expect(named(noInsured)).toEqual([`writes ${QUOTE_DETAILS_NAME}.insured, which is no longer in the schema`])
      const noPrice = removeSchemaTable(spec, "price")
      expect(cellsOf(noPrice)).toEqual(cellsOf(spec))
      expect(named(noPrice)).toEqual(["writes price.gross, which is no longer in the schema"])
      const noCover = removeSchemaColumn(spec, "tiers", "cover")
      expect(blocksOf(noCover)).toEqual(blocksOf(spec))
      expect(named(noCover)).toEqual(["writes tiers.cover, which is no longer in the schema"])
      const noTiers = removeSchemaTable(spec, "tiers")
      expect(blocksOf(noTiers)).toEqual(blocksOf(spec))
      expect(named(noTiers)).toEqual(["writes the table tiers, which is no longer in the schema"])
      // A copy pasted once its tables are gone keeps them too.
      const pasted = pasteWidget(removeSchemaTable(noTiers, "price"), exported(spec), "s")
      expect((findWidget(pasted.spec, pasted.id)!.widget as ExportWidget).target).toMatchObject({ cells: cellsOf(spec), blocks: blocksOf(spec) })
    })

    it("adds a block of a table with no columns, headed by labels, at A1 of a sheet named by it, and changes and takes it away, each the form as given while nothing changes", () => {
      let spec = addExportBlock(cells(), "w_out", "layers")
      expect(blocksOf(spec)).toEqual([{ table: "layers", columns: [], sheet: "layers", cell: "A1", header: "labels", true_false: null, column_texts: [] }])
      expect(cellsOf(spec)).toEqual(cellsOf(cells()))

      expect(updateExportBlock(spec, "w_out", 0, { sheet: "layers", header: "labels" })).toBe(spec)
      spec = updateExportBlock(spec, "w_out", 0, { sheet: "Slip", cell: "A12", header: "names" })
      expect(blocksOf(spec)[0]).toMatchObject({ sheet: "Slip", cell: "A12", header: "names" })
      for (const column of ["limit", "layer_premium", "table_index"]) spec = addBlockColumn(spec, "w_out", 0, column)
      expect(blocksOf(spec)[0].columns).toEqual(["limit", "layer_premium", "table_index"])
      expect(addBlockColumn(spec, "w_out", 0, "limit")).toBe(spec)

      expect(moveBlockColumn(spec, "w_out", 0, 1, 1)).toBe(spec)
      expect(blocksOf(moveBlockColumn(spec, "w_out", 0, 2, 0))[0].columns).toEqual(["table_index", "limit", "layer_premium"])
      expect(blocksOf(moveBlockColumn(spec, "w_out", 0, 0, 2))[0].columns).toEqual(["layer_premium", "table_index", "limit"])
      expect(blocksOf(removeBlockColumn(spec, "w_out", 0, 1))[0].columns).toEqual(["limit", "table_index"])
      expect(() => moveBlockColumn(spec, "w_out", 0, 5, 0)).toThrow("has no column 5")
      expect(() => removeBlockColumn(spec, "w_out", 0, 5)).toThrow("has no column 5")

      expect(blocksOf(removeExportBlock(spec, "w_out", 0))).toEqual([])
      expect(() => removeExportBlock(spec, "w_out", 1)).toThrow("has no block 1")
      expect(() => addExportBlock(buttons(), "w_out", "layers")).toThrow("which writes no cells")
    })

    it("writes a tick's True/False text in a cell or for a block, the form as given while it holds that text, a cell given another type's column losing it", () => {
      const declined = { table: "premiums", column: "declined" }
      const referred = { table: "premiums", column: "referred" }
      // Two ticks the pricing gives and one typed into the layers.
      const withTicks = (spec: FormSpec): FormSpec => {
        const next = structuredClone(spec)
        next.schema.tables.find((held) => held.name === "premiums")!.outputs.push(column("declined", { type: "bool" }), column("referred", { type: "bool" }))
        next.schema.tables.find((held) => held.name === "layers")!.inputs.push(column("covered", { type: "bool" }))
        return next
      }
      let spec = setExportCellColumn(withTicks(cells()), "w_out", 1, declined)
      expect(cellsOf(spec)[1].true_false).toBeNull()
      expect(setExportCellTrueFalse(spec, "w_out", 1, null)).toBe(spec)

      spec = setExportCellTrueFalse(spec, "w_out", 1, { true: "X", false: "" })
      expect(cellsOf(spec)[1].true_false).toEqual({ true: "X", false: "" })
      expect(setExportCellTrueFalse(spec, "w_out", 1, { true: "X", false: "" })).toBe(spec)
      expect(named(spec)).toEqual([])
      // Each preset by its name, a text of its own none.
      expect(TRUE_FALSE_PRESETS.map((preset) => [preset.value, trueFalsePreset(preset.text)])).toEqual(TRUE_FALSE_PRESETS.map((preset) => [preset.value, preset.value]))
      expect(trueFalsePreset({ true: "Ja", false: "Nein" })).toBeNull()

      // Another tick keeps the text; a column that is not True/false takes it away.
      expect(cellsOf(setExportCellColumn(spec, "w_out", 1, referred))[1].true_false).toEqual({ true: "X", false: "" })
      expect(cellsOf(setExportCellColumn(spec, "w_out", 1, total))[1].true_false).toBeNull()
      // Retyped in the schema, the column keeps its cell's text, named as a problem, after the
      // column's own and before its sheet's, as the server names them (tests/test_workbench_export.py).
      const retyped = updateSchemaColumn(spec, "premiums", "declined", { type: "str" })
      expect(cellsOf(retyped)[1].true_false).toEqual({ true: "X", false: "" })
      expect(named(retyped)).toEqual(["writes premiums.declined with True/False text, but it is not a True/false column"])
      expect(named(updateExportCell(retyped, "w_out", 1, { sheet: "History" }))).toEqual([
        "writes premiums.declined with True/False text, but it is not a True/false column",
        'writes to the sheet "History", which is a name Excel keeps for itself',
      ])
      // Gone from the schema, the column's own problem stands alone.
      expect(named(removeSchemaColumn(spec, "premiums", "declined"))).toEqual(["writes premiums.declined, which is no longer in the schema"])

      // A block's text, for each of its True/false columns; a problem while it writes none.
      let blocked = addBlockColumn(addExportBlock(spec, "w_out", "layers"), "w_out", 0, "limit")
      expect(blocksOf(blocked)[0].true_false).toBeNull()
      blocked = setExportBlockTrueFalse(blocked, "w_out", 0, { true: "Yes", false: "No" })
      expect(blocksOf(blocked)[0].true_false).toEqual({ true: "Yes", false: "No" })
      expect(setExportBlockTrueFalse(blocked, "w_out", 0, { true: "Yes", false: "No" })).toBe(blocked)
      expect(named(blocked)).toEqual(["writes the table layers with True/False text, but none of its columns is True/false"])
      expect(named(addBlockColumn(blocked, "w_out", 0, "covered"))).toEqual([])
      expect(named(addBlockColumn(blocked, "w_out", 0, "nope"))).toEqual(["writes layers.nope, which is no longer in the schema"])
      expect(blocksOf(setExportBlockTrueFalse(blocked, "w_out", 0, null))[0].true_false).toBeNull()
    })

    it("keeps a cell's empty text and a block's column's own texts, takes them away with what they were for, and names an empty text on a tick as the server does", () => {
      const declined = { table: "premiums", column: "declined" }
      // A tick the pricing gives and one typed into the layers.
      const withTicks = (spec: FormSpec): FormSpec => {
        const next = structuredClone(spec)
        next.schema.tables.find((held) => held.name === "premiums")!.outputs.push(column("declined", { type: "bool" }))
        next.schema.tables.find((held) => held.name === "layers")!.inputs.push(column("covered", { type: "bool" }))
        return next
      }
      // A cell's empty text, as typed, the form as given while nothing changes, taken away
      // with the column it was for.
      let spec = withTicks(cells())
      expect(cellsOf(spec)[1].empty_text).toBe("")
      expect(updateExportCell(spec, "w_out", 1, { empty_text: "" })).toBe(spec)
      spec = updateExportCell(spec, "w_out", 1, { empty_text: "Not Covered" })
      expect(cellsOf(spec)[1]).toMatchObject({ ...total, empty_text: "Not Covered" })
      expect(named(spec)).toEqual([])
      expect(cellsOf(setExportCellColumn(spec, "w_out", 1, insured))[1]).toMatchObject({ ...insured, empty_text: "" })
      // On a tick it is a problem, after its column's own and before its sheet's, as the
      // server names them (tests/test_workbench_export.py).
      const ticked = updateExportCell(setExportCellColumn(spec, "w_out", 1, declined), "w_out", 1, { empty_text: "None" })
      expect(named(ticked)).toEqual(["writes premiums.declined with a text for when it is empty, but it is a True/false column"])
      expect(named(updateExportCell(ticked, "w_out", 1, { sheet: "History" }))).toEqual([
        "writes premiums.declined with a text for when it is empty, but it is a True/false column",
        'writes to the sheet "History", which is a name Excel keeps for itself',
      ])
      expect(named(removeSchemaColumn(ticked, "premiums", "declined"))).toEqual(["writes premiums.declined, which is no longer in the schema"])

      // A block's column's texts: none until set, each kept over the other, for a column it holds.
      let blocked = addExportBlock(spec, "w_out", "layers")
      for (const name of ["limit", "covered"]) blocked = addBlockColumn(blocked, "w_out", 0, name)
      expect(blockColumnText(blocksOf(blocked)[0], "limit")).toEqual({ label: "", empty_text: "" })
      expect(setBlockColumnText(blocked, "w_out", 0, "limit", { label: "" })).toBe(blocked)
      expect(() => setBlockColumnText(blocked, "w_out", 0, "layer_premium", { label: "Premium" })).toThrow("does not write layer_premium")
      blocked = setBlockColumnText(blocked, "w_out", 0, "limit", { label: "Layer limit" })
      blocked = setBlockColumnText(blocked, "w_out", 0, "covered", { label: "Cover given" })
      blocked = setBlockColumnText(blocked, "w_out", 0, "limit", { empty_text: "Not Covered" })
      const texts = [
        { column: "limit", label: "Layer limit", empty_text: "Not Covered" },
        { column: "covered", label: "Cover given", empty_text: "" },
      ]
      expect(blocksOf(blocked)[0].column_texts).toEqual(texts)
      expect(blockColumnText(blocksOf(blocked)[0], "limit")).toEqual({ label: "Layer limit", empty_text: "Not Covered" })
      expect(setBlockColumnText(blocked, "w_out", 0, "limit", { label: "Layer limit" })).toBe(blocked)
      expect(named(blocked)).toEqual([])
      // A move keeps them, a rename carries them, a column taken out takes its own, and an
      // entry goes once both its texts are blank.
      expect(blocksOf(moveBlockColumn(blocked, "w_out", 0, 1, 0))[0]).toMatchObject({ columns: ["covered", "limit"], column_texts: texts })
      expect(blocksOf(updateSchemaColumn(blocked, "layers", "limit", { name: "cover" }))[0]).toMatchObject({ columns: ["cover", "covered"], column_texts: [{ ...texts[0], column: "cover" }, texts[1]] })
      expect(blocksOf(removeBlockColumn(blocked, "w_out", 0, 0))[0]).toMatchObject({ columns: ["covered"], column_texts: [texts[1]] })
      const cleared = setBlockColumnText(setBlockColumnText(blocked, "w_out", 0, "limit", { label: " " }), "w_out", 0, "limit", { empty_text: "" })
      expect(blocksOf(cleared)[0].column_texts).toEqual([texts[1]])
      // A column renamed onto a name the block still holds, for a column the schema has lost:
      // its own texts go with it and that name's give way, so no column has two entries,
      // which the server refuses, and the block is whole once one of the two is taken out.
      const reused = updateSchemaColumn(removeSchemaColumn(blocked, "layers", "limit"), "layers", "covered", { name: "limit" })
      expect(blocksOf(reused)[0]).toMatchObject({ columns: ["limit", "limit"], column_texts: [{ ...texts[1], column: "limit" }] })
      expect(named(reused)).toEqual(["writes layers.limit more than once in its table"])
      const single = removeBlockColumn(reused, "w_out", 0, 0)
      expect(blocksOf(single)[0]).toMatchObject({ columns: ["limit"], column_texts: [{ ...texts[1], column: "limit" }] })
      expect(named(single)).toEqual([])
      // With no texts of its own, the renamed column has those the name holds.
      const bare = setBlockColumnText(blocked, "w_out", 0, "covered", { label: "" })
      expect(blocksOf(updateSchemaColumn(removeSchemaColumn(bare, "layers", "limit"), "layers", "covered", { name: "limit" }))[0]).toMatchObject({ columns: ["limit", "limit"], column_texts: [texts[0]] })
      // An empty text on a block's tick is a problem naming it; a column gone is its own alone.
      const tickedBlock = setBlockColumnText(blocked, "w_out", 0, "covered", { empty_text: "None" })
      expect(named(tickedBlock)).toEqual(["writes layers.covered with a text for when it is empty, but it is a True/false column"])
      expect(named(removeSchemaColumn(tickedBlock, "layers", "limit"))).toEqual(["writes layers.limit, which is no longer in the schema"])
    })

    it("names each problem of a block as the server does, after the cells', each against all before it", () => {
      const withBlocks = (spec: FormSpec, ...blocks: ExportBlock[]): FormSpec => {
        const next = structuredClone(spec)
        ;(exported(next).target as ExcelCellsExport).blocks = blocks
        return next
      }
      const block = (table: string, columns: string[], sheet: string, cell: string): ExportBlock => ({ table, columns, sheet, cell, header: "labels", true_false: null, column_texts: [] })
      const layersA12 = block("layers", ["limit", "excess"], "Slip", "A12")
      // The insured's name at Slip!B3, the total at Sheet1!A2.
      const slip = updateExportCell(cells(), "w_out", 0, { sheet: "Slip", cell: "B3" })

      expect(named(withBlocks(slip, layersA12))).toEqual([])
      expect(named(withBlocks(slip, block("nowhere", ["limit"], "Slip", "A12")))).toEqual(["writes the table nowhere, which is no longer in the schema"])
      expect(named(withBlocks(slip, block("layers", [], "Slip", "A12")))).toEqual(["writes the table layers with no columns"])
      expect(named(withBlocks(slip, block("layers", ["limit", "nope"], "Slip", "A12")))).toEqual(["writes layers.nope, which is no longer in the schema"])
      expect(named(withBlocks(slip, block("layers", ["excess", "limit", "excess"], "Slip", "A12")))).toEqual(["writes layers.excess more than once in its table"])
      expect(named(withBlocks(slip, block("layers", ["limit"], " ", "A12")))).toEqual(["writes to a sheet with no name"])
      expect(named(withBlocks(slip, block("layers", ["limit"], "History", "A12")))).toEqual(['writes to the sheet "History", which is a name Excel keeps for itself'])
      expect(named(withBlocks(slip, block("layers", ["limit"], "slip", "A12")))).toEqual(['names the sheets "Slip" and "slip", which Excel holds as one'])
      expect(named(withBlocks(slip, block("layers", ["limit"], "Slip", "a12")))).toEqual(['writes the table layers to "a12" on "Slip", which is not a cell like B3'])
      expect(named(withBlocks(slip, block("layers", ["limit", "excess"], "Slip", "XFD1")))).toEqual(['writes the table layers from XFD1 on "Slip" past XFD, the last column'])
      expect(named(withBlocks(slip, block("layers", ["limit", "excess"], "Slip", "XFC1")))).toEqual([])
      // A block takes its columns from its top row down: a value or a label there, or
      // another block's columns, is under it; above it, beside it or on another sheet is not.
      expect(named(withBlocks(slip, block("layers", ["limit", "excess"], "Slip", "A1")))).toEqual(['writes the table layers from A1 on "Slip" over B3, which is written already'])
      expect(named(withBlocks(slip, block("layers", ["limit", "excess"], "Slip", "B3")))).toEqual(['writes the table layers from B3 on "Slip" over B3, which is written already'])
      expect(named(withBlocks(updateExportCell(slip, "w_out", 0, { label_cell: "A900" }), layersA12))).toEqual(['writes the table layers from A12 on "Slip" over A900, which is written already'])
      expect(named(withBlocks(updateExportCell(slip, "w_out", 0, { cell: "C900", label_cell: "C12" }), layersA12))).toEqual([])
      // Blocks on a sheet holding no cell, as the cells come first.
      expect(named(withBlocks(cells(), layersA12, block("premiums", ["total"], "Slip", "B2")))).toEqual(['writes the table premiums from B2 on "Slip" over the table layers from A12'])
      expect(named(withBlocks(cells(), layersA12, block("layers", ["excess"], "Slip", "A900")))).toEqual(['writes the table layers from A900 on "Slip" over the table layers from A12'])
      expect(named(withBlocks(slip, layersA12, block("premiums", ["total"], "Slip", "C12")))).toEqual([])
      expect(named(withBlocks(slip, layersA12, block("layers", ["limit", "excess"], "Summary", "A12")))).toEqual([])
      // A block alone, with no cell, writes something.
      expect(named(withBlocks(setExcelLayout(setExportFormat(buttons(), "w_out", "excel"), "w_out", "cells"), layersA12))).toEqual([])
      // In the order the server names them (tests/test_workbench_export.py).
      const all = withBlocks(setExportCellColumn(cells(), "w_out", 1, { table: "policy", column: "nope" }), block("layers", ["nope", "excess", "excess"], "History", "A0"))
      expect(named(all)).toEqual([
        "writes policy.nope, which is no longer in the schema",
        "writes layers.nope, which is no longer in the schema",
        "writes layers.excess more than once in its table",
        'writes to the sheet "History", which is a name Excel keeps for itself',
        'writes the table layers to "A0" on "History", which is not a cell like B3',
      ])
    })

    it("names each of its problems as the server does, once each", () => {
      const at = (spec: FormSpec, index: number, patch: Parameters<typeof updateExportCell>[3]) => updateExportCell(spec, "w_out", index, patch)

      expect(named(cells())).toEqual([])
      expect(named(setExcelLayout(setExportFormat(buttons(), "w_out", "excel"), "w_out", "cells"))).toEqual(["writes no cells or tables"])
      expect(named(at(cells(), 1, { sheet: " " }))).toEqual(["writes to a sheet with no name"])
      expect(named(at(cells(), 1, { sheet: "A".repeat(32) }))).toEqual([`writes to the sheet "${"A".repeat(32)}", which is longer than ${SHEET_NAME_LIMIT} characters`])
      expect(named(at(cells(), 1, { sheet: "History" }))).toEqual(['writes to the sheet "History", which is a name Excel keeps for itself'])
      expect(named(at(cells(), 1, { sheet: "sheet1" }))).toEqual(['names the sheets "Sheet1" and "sheet1", which Excel holds as one'])
      expect(named(at(cells(), 1, { cell: "A1" }))).toEqual(['writes more than once to A1 on "Sheet1"'])
      // A label's address is a cell too, typed in capitals, never the label's text; blank is no label.
      expect(named(at(cells(), 1, { label_cell: "a3" }))).toEqual(['writes the label of premiums.total to "a3" on "Sheet1", which is not a cell like B3'])
      expect(named(at(cells(), 1, { label_cell: "Total" }))).toEqual(['writes the label of premiums.total to "Total" on "Sheet1", which is not a cell like B3'])
      expect(named(at(cells(), 1, { label_cell: " " }))).toEqual([])
      expect(named(at(cells(), 1, { label_cell: "B2" }))).toEqual([])
      // A label takes its cell as a value does: on its own value, an earlier value or label,
      // or a later value on it.
      expect(named(at(cells(), 1, { label_cell: "A2" }))).toEqual(['writes more than once to A2 on "Sheet1"'])
      expect(named(at(cells(), 1, { label_cell: "A1" }))).toEqual(['writes more than once to A1 on "Sheet1"'])
      expect(named(at(at(cells(), 0, { label_cell: "B2" }), 1, { label_cell: "B2" }))).toEqual(['writes more than once to B2 on "Sheet1"'])
      expect(named(at(at(cells(), 0, { label_cell: "B2" }), 1, { cell: "B2" }))).toEqual(['writes more than once to B2 on "Sheet1"'])
      // Labels of one address on two sheets are two cells.
      expect(named(at(at(cells(), 0, { label_cell: "B2" }), 1, { sheet: "Slip", label_cell: "B2" }))).toEqual([])
      // A cell's problems in the server's order (tests/test_workbench_export.py).
      const all = at(setExportCellColumn(cells(), "w_out", 1, { table: "policy", column: "nope" }), 1, { sheet: "History", cell: "B03", label_cell: "x" })
      expect(named(all)).toEqual([
        "writes policy.nope, which is no longer in the schema",
        'writes to the sheet "History", which is a name Excel keeps for itself',
        'writes to "B03" on "History", which is not a cell like B3',
        'writes the label of policy.nope to "x" on "History", which is not a cell like B3',
      ])
      expect(named(at(cells(), 1, { cell: "XFE1" }))).toEqual(['writes to "XFE1" on "Sheet1", which is not a cell like B3'])
      expect(named(updateExportTarget(cells(), "w_out", { file_name: " " }))).toEqual(["has no file name"])
      expect(named(updateExportTarget(cells(), "w_out", { file_name: "{agent}" }))).toEqual(["names its file by {agent}, which is not a column of quote_details"])
      expect(named(setExportCellColumn(cells(), "w_out", 1, { table: "layers", column: "limit" }))).toEqual(["writes layers.limit, a column of a many-row table"])
      expect(named(setExportCellColumn(cells(), "w_out", 1, { table: "premiums", column: "gone" }))).toEqual(["writes premiums.gone, which is no longer in the schema"])
      // Two cells with one problem name it once.
      const twice = addExportCell(setExportCellColumn(cells(), "w_out", 1, { table: "premiums", column: "gone" }), "w_out", { table: "premiums", column: "gone" })
      expect(named(twice)).toEqual(["writes premiums.gone, which is no longer in the schema"])
    })

    it("reads an address and a sheet's name as the server does", () => {
      expect(cellAddress("B3")).toEqual({ column: 2, row: 3 })
      expect(cellAddress("XFD1048576")).toEqual({ column: LAST_CELL_COLUMN, row: LAST_CELL_ROW })
      for (const notACell of ["XFE1", "A1048577", "A0", "B03", "b3", "$B$3", "B", "3", ""]) expect(cellAddress(notACell)).toBeNull()
      expect(sheetNameProblem("S".repeat(SHEET_NAME_LIMIT))).toBeNull()
      expect(sheetNameProblem("Slip: final")).toBe("holds :")
      expect(sheetNameProblem("a\\b")).toBe("holds \\")
      expect(sheetNameProblem("'Slip")).toBe("starts or ends with '")
      expect(sheetNameProblem("Histories")).toBeNull()
    })
  })
})

describe("Text Boxes", () => {
  const rect = { x: 16, y: 16, w: 480, h: 120 }
  const details = table(QUOTE_DETAILS_NAME, {
    inputs: [column("quote_reference"), column("quote_option", { type: "int" }), column("insured"), column("stage")],
  })
  const policy = table("policy", {
    inputs: [column("quote_reference"), column("quote_option", { type: "int" }), column("uw_comments", { label: "Comments" }), column("limit", { type: "int" })],
    outputs: [column("wording")],
  })
  const layers = table("layers", { rows: "many", inputs: [column("table_index", { type: "int", index: "numbered" }), column("note")] })
  /** A form with quote_details, a one-row table and a many-row one, and a Text Box on its sheet. */
  const withBox = (): FormSpec => {
    let spec = blank()
    for (const added of [details, policy, layers]) spec = addSchemaTable(spec, added)
    return addWidget(spec, "s", { ...createWidget("textBox", rect, spec), id: "w_box" })
  }
  const box = (spec: FormSpec) => findWidget(spec, "w_box")!.widget as TextBoxWidget
  const problems = (spec: FormSpec) => widgetProblems(spec).flatMap((problem) => (problem.widgetId === "w_box" ? [problem.message] : []))

  it("starts a Text Box holding no column, named by its kind, and offers it the one-row tables' Text inputs alone", () => {
    const spec = withBox()

    expect(box(spec)).toEqual({ id: "w_box", name: "text_box_1", ...rect, type: "textBox", fields: [], show_when: { match: "all", conditions: [] } })
    expect(problems(spec)).toEqual(["A Text Box has no field"])
    // The insured, typed; never the stage the app sets, a number, an output or a many-row table's text.
    expect(textBoxColumns(spec.schema).map(({ table, columns }) => [table.name, columns.map((held) => held.name)])).toEqual([
      [QUOTE_DETAILS_NAME, ["insured"]],
      ["policy", ["uw_comments"]],
    ])
  })

  it("holds one column, given and taken away, the form as given while it holds that one already", () => {
    let spec = setTextBoxField(withBox(), "w_box", { table: "policy", column: "uw_comments" })

    expect(box(spec).fields).toEqual([{ table: "policy", column: "uw_comments" }])
    expect(setTextBoxField(spec, "w_box", { table: "policy", column: "uw_comments" })).toBe(spec)
    expect(problems(spec)).toEqual([])
    expect(widgetName(box(spec))).toBe('Text Box "uw_comments"')
    expect(fieldUses(spec, "policy", "uw_comments").map((widget) => widget.id)).toEqual(["w_box"])
    spec = setTextBoxField(spec, "w_box", null)
    expect(box(spec).fields).toEqual([])
  })

  it("follows its column's rename, leaves it as the column goes, and names a column that takes no text", () => {
    let spec = setTextBoxField(withBox(), "w_box", { table: "policy", column: "uw_comments" })

    spec = updateSchemaColumn(spec, "policy", "uw_comments", { name: "comments" })
    expect(box(spec).fields).toEqual([{ table: "policy", column: "comments" }])
    expect(removeSchemaColumn(spec, "policy", "comments") === spec).toBe(false)
    expect(box(removeSchemaColumn(spec, "policy", "comments")).fields).toEqual([])
    spec = updateSchemaColumn(spec, "policy", "comments", { type: "int" })
    expect(problems(spec)).toEqual(['Text Box "comments" shows a column that is not a Text input of a one-row table'])
  })
})

describe("the quote's reference under the project's own name", () => {
  const rect = { x: 16, y: 16, w: 160, h: 40 }
  /** The quote's identity as Haute makes it, the reference under `reference`. */
  const identity = (reference: string): SchemaColumn[] => [column(reference), column(QUOTE_OPTION, { type: "int" })]
  /** Haute's quote_details, as every form holds it, its reference under `reference`. */
  const detailsOf = (reference: string): SchemaTable => table(QUOTE_DETAILS_NAME, { inputs: detailsColumns(reference).map(([name, type]) => column(name, { type })) })
  const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b)

  describe("as the form names it", () => {
    it("is quote_details' first column, whatever it is named, and quote_reference where the form holds none", () => {
      expect(referenceName(addSchemaTable(blank(), detailsOf("policy_number")))).toBe("policy_number")
      expect(referenceName(addSchemaTable(blank(), detailsOf(DEFAULT_REFERENCE)))).toBe("quote_reference")
      expect(referenceName(blank())).toBe(DEFAULT_REFERENCE)
      expect(referenceName(null)).toBe(DEFAULT_REFERENCE)
      // A quote_details starting with a column of Haute's own holds no reference yet.
      const bare = table(QUOTE_DETAILS_NAME, { inputs: detailsOf("x").inputs.slice(1) })
      expect(referenceName(addSchemaTable(blank(), bare))).toBe(DEFAULT_REFERENCE)
      expect(tableReference(bare)).toBeNull()
      expect([...identityNames("policy_number")]).toEqual(["policy_number", "quote_option"])
    })

    it("heads a new table and names a new Export's file", () => {
      const spec = addSchemaTable(blank(), detailsOf("policy_number"))

      expect(createSchemaTable(spec).inputs).toEqual(identity("policy_number"))
      expect(exportFileName(spec)).toBe("{policy_number}-{quote_option}")
      expect((createWidget("export", rect, spec).target as { file_name: string }).file_name).toBe("{policy_number}-{quote_option}")
      // Each new Export's settings are its own: changing one changes no other's.
      const [one, other] = [createWidget("export", rect, spec), createWidget("export", rect, spec)]
      expect(one.target).not.toBe(other.target)
      expect(exportFileName(blank())).toBe("{quote_reference}-{quote_option}")
    })

    it("is given a table as its columns settle, and is what a column of a table's own clashes with", () => {
      let spec = addSchemaTable(addSchemaTable(blank(), detailsOf("policy_number")), table("t"))
      spec = addSchemaColumn(spec, "t", "outputs", column("premium", { type: "float" }))
      expect(spec.schema.tables[1].outputs.map((c) => c.name)).toEqual(["policy_number", "quote_option", "premium"])
      spec = addSchemaColumn(spec, "t", "inputs", column("limit"))
      expect(spec.schema.tables[1].inputs.map((c) => c.name)).toEqual(["policy_number", "quote_option", "limit"])
      expect(messages(spec)).toEqual([])

      // Another form's name for it is a column like any other here; this form's is the clash.
      spec = addSchemaColumn(spec, "t", "inputs", column("quote_reference"))
      expect(messages(spec)).toEqual([])
      spec = addSchemaColumn(spec, "t", "outputs", column("policy_number", { label: "Policy" }))
      expect(spec.schema.tables[1].inputs.map((c) => c.name)).toEqual(["limit", "quote_reference"])
      expect(messages(spec)).toEqual([
        "t.policy_number has a name Haute keeps for the quote's identity in every table: rename it, and the table takes policy_number and quote_option at the next save",
      ])
    })
  })

  describe("read from a table alone", () => {
    /** A table's block as a reader holding the form reads it: led by the identity when its first two columns are the form's, as Haute makes them. */
    const ownByForm = (block: SchemaColumn[], reference: string): SchemaColumn[] => (same(block.slice(0, 2), identity(reference)) ? block.slice(2) : block)
    /** A form naming the reference `reference`: tables led by the identity in either block, heads given settings, and tables holding a clash. */
    const tablesOf = (reference: string): SchemaTable[] => [
      detailsOf(reference),
      table("led_inputs", { inputs: [...identity(reference), column("limit")] }),
      table("led_outputs", { outputs: [...identity(reference), column("premium", { type: "float" })] }),
      table("many", { rows: "many", inputs: [...identity(reference), column("item", { type: "int", index: "numbered" }), column("value")], outputs: [column("charge", { type: "float" })] }),
      table("bare", { inputs: identity(reference) }),
      // A head column given a label, a rule or another type is the table's own.
      table("labelled", { inputs: [column(reference, { label: "Ref" }), column(QUOTE_OPTION, { type: "int" }), column("limit")] }),
      table("ruled", { inputs: [column(reference), column(QUOTE_OPTION, { type: "int", required: true })] }),
      table("retyped", { outputs: [column(reference, { type: "int" }), column(QUOTE_OPTION, { type: "int" })] }),
      // Columns of either name anywhere but the head are the table's own.
      table("clash_after", { inputs: [column("limit", { type: "float" }), ...identity(reference)] }),
      table("option_alone", { inputs: [column("limit", { type: "float" }), column(QUOTE_OPTION, { type: "int" })] }),
      table("plain", { inputs: [column("scheme"), column("option", { type: "int" })], outputs: [column("premium", { type: "float" })] }),
    ]

    it.each(["quote_reference", "policy_number", "Quote_Ref"])("agrees with a reading that holds the form, on every table of a form naming it %s", (reference) => {
      const form = { ...blank(), schema: { tables: tablesOf(reference) } }
      expect(referenceName(form)).toBe(reference)
      // No table reads as led by the identity under another name: the server takes the form.
      expect(messages(form).filter((message) => message.includes("under another name"))).toEqual([])

      for (const each of form.schema.tables.slice(1)) {
        const led = !same(ownByForm(each.inputs, reference), each.inputs) || !same(ownByForm(each.outputs, reference), each.outputs)
        expect([each.name, ownInputs(each)]).toEqual([each.name, ownByForm(each.inputs, reference)])
        expect([each.name, ownOutputs(each)]).toEqual([each.name, ownByForm(each.outputs, reference)])
        expect([each.name, identityCount(each)]).toEqual([each.name, led ? 2 : 0])
        expect([each.name, tableReference(each)]).toEqual([each.name, led ? reference : null])
        for (const held of [...each.inputs, ...each.outputs]) {
          const head = led && (held.name === reference || held.name === QUOTE_OPTION)
          expect([each.name, held.name, isIdentityColumn(each, held), isQuoteKey(each, held)]).toEqual([each.name, held.name, head, head])
        }
        // A table led by it stays as it is when the identity is placed again.
        if (led) expect(withIdentityPlaced(each, reference)).toBe(each)
      }
      expect(form.schema.tables.filter((each) => identityCount(each) > 0).map((each) => each.name)).toEqual(["led_inputs", "led_outputs", "many", "bare"])
    })

    it("reads quote_details' reference and option as its keys, and the columns the app sets under its own name for the reference", () => {
      const details = detailsOf("policy_number")

      expect(tableReference(details)).toBe("policy_number")
      // Its own columns, never an identity Haute leads it with.
      expect(identityCount(details)).toBe(0)
      expect(ownInputs(details)).toEqual(details.inputs)
      expect(details.inputs.filter((held) => isQuoteKey(details, held)).map((held) => held.name)).toEqual(["policy_number", "quote_option"])
      expect(details.inputs.filter((held) => !isManagedDetail(details, held)).map((held) => held.name)).toEqual([
        "quote_name", "insured", "broker", "inception_date", "expiry_date", "is_renewal", "effective_date", "cancellation_reason", "cancellation_fee",
      ])
      expect(isManagedDetail(table("policy", { inputs: identity("policy_number") }), { name: "policy_number" })).toBe(false)
      // What an Import fills and a Text Box takes leave the app's own out under that name, and an Import what a change is.
      expect(importColumns(details).map((held) => held.name)).toEqual(["quote_name", "insured", "broker", "inception_date", "expiry_date", "is_renewal"])
      expect(textBoxColumns({ tables: [details] })[0].columns.map((held) => held.name)).toEqual(["quote_name", "insured", "broker", "cancellation_reason"])
    })

    it("names a table led by the identity under another name among the schema's problems, in the server's words, and leaves it as it is", () => {
      // A column of the table's own named quote_option straight after a bare Text one.
      const own = table("t", { inputs: [column("scheme"), column(QUOTE_OPTION, { type: "int" }), column("limit")] })
      // A rename carried to some tables and not others.
      const left = table("u", { outputs: [...identity("quote_reference"), column("premium", { type: "float" })] })
      const form = { ...blank(), schema: { tables: [detailsOf("policy_number"), own, left] } }

      expect(ledBy(own.inputs)).toBe("scheme")
      expect(messages(form)).toEqual([
        "t leads with scheme and quote_option, the quote's identity under another name: quote_details names the quote's reference policy_number. " +
          "Name it policy_number there too, or rename t.quote_option if that column is the table's own",
        "u leads with quote_reference and quote_option, the quote's identity under another name: quote_details names the quote's reference policy_number. " +
          "Name it policy_number there too, or rename u.quote_option if that column is the table's own",
      ])
      // Placing the identity strips only the form's own, so neither head is taken for it.
      expect(withIdentityPlaced(own, "policy_number")).toBe(own)
      expect(withIdentityPlaced(left, "policy_number")).toBe(left)
      // Under the name its head holds, each is led by the identity and no problem.
      expect(messages({ ...form, schema: { tables: [detailsOf("quote_reference"), left] } })).toEqual([])
    })
  })

  describe("renamed", () => {
    const show = (conditions: ShowWhen["conditions"] = []): ShowWhen => ({ match: "all", conditions })
    /**
     * A form naming the reference `reference` and using it everywhere a column is used: shown
     * in a Collection with a look of its own, labelling a Chart's rows, tested by a sheet's, a
     * section's, a component's and a field's conditions and tested against, given a query's
     * parameter, looked up beside, named for an Import, written into an Export's cell and
     * block, naming two Exports' files, and held in the sample. `legacy` holds a column of
     * its own, labelled, under `kept`, with uses of its own: under the reference's own name it
     * keeps the identity from the table, as the server reads such a form.
     */
    const used = (reference: string, kept = "quote_reference"): FormSpec => {
      const ref = { table: QUOTE_DETAILS_NAME, column: reference }
      const own = { table: "legacy", column: kept }
      const tested: Condition = { ...ref, op: "filled", values: [], days: 0, field: null }
      const against: Condition = { table: QUOTE_DETAILS_NAME, column: "insured", op: "equals", values: [], days: 0, field: ref }
      let spec = blank()
      for (const added of [
        detailsOf(reference),
        table("policy", { inputs: [...identity(reference), column("limit", { type: "float" })] }),
        table("premiums", { rows: "many", outputs: [...identity(reference), column("table_index", { type: "int", index: "numbered" }), column("premium", { type: "float" })] }),
        table("legacy", { inputs: [...(kept === reference ? [] : identity(reference)), column(kept, { label: "Old reference" }), column("note")] }),
      ]) spec = addSchemaTable(spec, added)
      spec = setPageShowWhen(spec, "p", show([tested]))
      spec = setSectionShowWhen(spec, "s", show([{ match: "any", conditions: [tested, against] }]))
      spec = addWidget(spec, "s", {
        ...createWidget("collection", rect, spec),
        id: "w_boxes",
        fields: [ref, { table: QUOTE_DETAILS_NAME, column: "insured" }, own],
        column_looks: [{ ...PLAIN_COLUMN_LOOK, ...ref, bold: true, show_when: show([tested]) }, { ...PLAIN_COLUMN_LOOK, ...own, bold: true }],
        show_when: show([against]),
      })
      spec = addWidget(spec, "s", { ...createWidget("chart", rect, spec), id: "w_chart", fields: [{ table: "policy", column: "limit" }], category: ref })
      spec = addWidget(spec, "s", {
        ...createWidget("import", rect, spec),
        id: "w_in",
        table: QUOTE_DETAILS_NAME,
        column_names: [{ column: reference, name: "Ref" }, { column: "insured", name: "Client" }],
        source: { format: "sql", connection: "book", query: "select * from quotes where ref = :ref", parameters: [{ name: "ref", ...ref }, { name: "old", ...own }] },
        lookup: ref,
      })
      spec = addWidget(spec, "s", { ...createWidget("export", rect, spec), id: "w_csv", tables: ["policy"] })
      spec = addWidget(spec, "s", {
        ...createWidget("export", rect, spec),
        id: "w_cells",
        target: {
          format: "excel_cells",
          // Its token twice, beside others' and beside text that only looks like it.
          file_name: `{${reference}}_{insured}_{${reference}}-${reference}-{${reference}_2}-{${kept}_old}`,
          values: "formatted",
          cells: [
            { ...ref, sheet: "Slip", cell: "B3", label_cell: "A3", label: "", empty_text: "", true_false: null },
            { ...own, sheet: "Slip", cell: "B4", label_cell: "", label: "", empty_text: "", true_false: null },
          ],
          blocks: [
            { table: QUOTE_DETAILS_NAME, columns: [reference, "insured"], sheet: "Slip", cell: "D1", header: "names", true_false: null, column_texts: [] },
            { table: "legacy", columns: [kept, "note"], sheet: "Slip", cell: "G1", header: "names", true_false: null, column_texts: [] },
          ],
        },
      })
      spec = withSampleCell(spec, QUOTE_DETAILS_NAME, 0, reference, "Q-1")
      spec = withSampleCell(spec, QUOTE_DETAILS_NAME, 0, "insured", "Acme")
      return withSampleCell(spec, "legacy", 0, kept, "L-1")
    }
    const csvName = (spec: FormSpec) => (findWidget(spec, "w_csv")!.widget as ExportWidget).target.file_name

    it("renames quote_details' column, every table's head and every use of it, in one step that leaves the form it was made from as it was", () => {
      const before = used("quote_reference")
      const renamed = renameReference(before, "policy_number")

      // One new form: undoing it is one step back to the form as it was.
      expect(before).toEqual(used("quote_reference"))
      expect(referenceName(renamed)).toBe("policy_number")
      expect(renamed.schema.tables.map((each) => [each.name, [...each.inputs, ...each.outputs].slice(0, 3).map((held) => held.name)])).toEqual([
        [QUOTE_DETAILS_NAME, ["policy_number", "quote_option", "quote_name"]],
        ["policy", ["policy_number", "quote_option", "limit"]],
        ["premiums", ["policy_number", "quote_option", "table_index"]],
        // The column of its own that kept the identity from it clashes no more: it takes it, and keeps its column.
        ["legacy", ["policy_number", "quote_option", "quote_reference"]],
      ])
      expect(csvName(renamed)).toBe("{policy_number}-{quote_option}")
      expect((findWidget(renamed, "w_cells")!.widget as ExportWidget).target.file_name).toBe("{policy_number}_{insured}_{policy_number}-quote_reference-{quote_reference_2}-{quote_reference_old}")
      expect(renamed.sample).toEqual({ quote_details: [{ policy_number: "Q-1", insured: "Acme" }], legacy: [{ quote_reference: "L-1" }] })

      // The form as it would have been built under the new name, where the table's own column is no clash.
      const expected = used("policy_number")
      // The file name's text that only looks like the token is no use of the column.
      const cells = findWidget(expected, "w_cells")!.widget as ExportWidget
      cells.target.file_name = "{policy_number}_{insured}_{policy_number}-quote_reference-{quote_reference_2}-{quote_reference_old}"
      expect(renamed).toEqual(expected)
      expect(messages(renamed)).toEqual([])
      // Each Export's file is named by what it was: its columns of quote_details still are.
      const fileProblems = (spec: FormSpec) => widgetProblems(spec).filter((problem) => problem.message.includes("names its file")).map((problem) => problem.message)
      expect(fileProblems(renamed)).toEqual(fileProblems(before))
      expect(fileProblems(renamed)).toEqual([
        'Export "Export" names its file by {quote_reference_2}, which is not a column of quote_details',
        'Export "Export" names its file by {quote_reference_old}, which is not a column of quote_details',
      ])
    })

    it("leaves no use of the old name anywhere in a form whose tables hold none of their own under it", () => {
      const renamed = renameReference(used("quote_reference", "old_reference"), "policy_number")

      expect(JSON.stringify(renamed).replaceAll("-quote_reference-", "").replaceAll("{quote_reference_2}", "")).not.toContain("quote_reference")
      // The other table's uses of its own column are its own.
      expect(renamed.schema.tables[3].inputs.map((held) => held.name)).toEqual(["policy_number", "quote_option", "old_reference", "note"])
      expect(fieldUses(renamed, "legacy", "old_reference").map((widget) => widget.id)).toEqual(["w_boxes"])
      // And back again is the form as it was.
      expect(renameReference(renamed, "quote_reference")).toEqual(used("quote_reference", "old_reference"))
    })

    it("takes a change of case alone, and a name another form gave it", () => {
      const spec = used("quote_reference", "old_reference")

      expect(referenceNameProblem(spec, "Quote_Reference")).toBeNull()
      expect(referenceName(renameReference(spec, "Quote_Reference"))).toBe("Quote_Reference")
      expect(renameReference(spec, "Quote_Reference").schema.tables[1].inputs[0].name).toBe("Quote_Reference")
      for (const name of ["policy_number", "reference", "submission_no", "x".repeat(63)]) expect(referenceNameProblem(spec, name)).toBeNull()
      // The name it has changes nothing.
      expect(renameReference(spec, "quote_reference")).toBe(spec)
    })

    it.each([
      ["quote_option", "The quote's reference cannot be named quote_option: quote_details holds a column of that name"],
      ["stage", "The quote's reference cannot be named stage: quote_details holds a column of that name"],
      ["Insured", "The quote's reference cannot be named Insured: quote_details holds a column of that name"],
      ["saved_at", "The quote's reference cannot be named saved_at: the quote store keeps a column of that name beside it"],
      ["actor", "The quote's reference cannot be named actor: the quote store keeps a column of that name beside it"],
      ["Source_Reference", "The quote's reference cannot be named Source_Reference: the quote store keeps a column of that name beside it"],
      ["currency", "The quote's reference cannot be named currency: quote_details held a column of that name in an earlier Haute, which a form drops"],
      ["Valid_Until", "The quote's reference cannot be named Valid_Until: quote_details held a column of that name in an earlier Haute, which a form drops"],
      ["class", "The quote's reference cannot be named with a Python keyword"],
      ["policy number", "The quote's reference needs a name of letters, digits and _"],
      ["", "The quote's reference needs a name of letters, digits and _"],
      ["p".repeat(64), `The quote's reference cannot be named ${"p".repeat(64)}: it has 64 characters, and a name is at most 63, the longest every database keeps whole`],
      ["haute_reference", "The quote's reference cannot be named haute_reference: it starts haute_, which the quote store keeps for its own names"],
      // A column of a table's own, whatever its case, its index included.
      ["LIMIT", "The quote's reference cannot be named LIMIT: policy holds a column named limit"],
      ["Table_Index", "The quote's reference cannot be named Table_Index: premiums holds a column named table_index"],
      ["old_reference", "The quote's reference cannot be named old_reference: legacy holds a column named old_reference"],
    ])("refuses the name %s, saying why, the form left as it was", (name, why) => {
      const spec = used("quote_reference", "old_reference")

      expect(referenceNameProblem(spec, name)).toBe(why)
      expect(renameReference(spec, name)).toBe(spec)
    })

    it("refuses a name quote_details' sample already holds a value under, as any column's rename does", () => {
      const spec = withSampleCell(used("quote_reference", "old_reference"), QUOTE_DETAILS_NAME, 0, "policy_number", "kept from before")

      expect(sampleHolds(spec, QUOTE_DETAILS_NAME, "policy_number")).toBe(true)
      expect(referenceNameProblem(spec, "policy_number")).toBe("The sample already holds values under policy_number in quote_details")
      expect(renameReference(spec, "policy_number")).toBe(spec)
    })

    it("is the only way its name changes: quote_details' reference and option take no other edit, and stay first", () => {
      const spec = used("policy_number", "old_reference")

      for (const name of ["policy_number", "quote_option"]) {
        expect(updateSchemaColumn(spec, QUOTE_DETAILS_NAME, name, { name: "renamed" })).toBe(spec)
        expect(updateSchemaColumn(spec, QUOTE_DETAILS_NAME, name, { label: "Label", required: true })).toBe(spec)
        expect(changeSchemaColumnType(spec, QUOTE_DETAILS_NAME, name, "float")).toBe(spec)
        expect(removeSchemaColumn(spec, QUOTE_DETAILS_NAME, name)).toBe(spec)
        expect(moveSchemaColumn(spec, QUOTE_DETAILS_NAME, name, "inputs", 4)).toBe(spec)
        expect(moveSchemaColumn(spec, QUOTE_DETAILS_NAME, name, "outputs", 0)).toBe(spec)
      }
      // Nothing goes above them, which would make another column the reference.
      expect(moveSchemaColumn(spec, QUOTE_DETAILS_NAME, "insured", "inputs", 0)).toBe(spec)
      expect(moveSchemaColumn(spec, QUOTE_DETAILS_NAME, "insured", "inputs", 1)).toBe(spec)
      // Every other table's head follows quote_details', and is no more renamed on its own.
      expect(updateSchemaColumn(spec, "policy", "policy_number", { name: "renamed" })).toBe(spec)
      // A form with no quote_details, or one holding no reference, has none to rename.
      expect(renameReference(blank(), "policy_number")).toEqual(blank())
      const bare = addSchemaTable(blank(), table(QUOTE_DETAILS_NAME, { inputs: detailsOf("x").inputs.slice(1) }))
      expect(renameReference(bare, "policy_number")).toBe(bare)
    })
  })
})
