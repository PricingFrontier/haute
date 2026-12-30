/**
 * The conditions on the sheets, sections, components and fields (specs/workbench): the tests
 * each column's type takes and their words, what stops a condition holding as written, and
 * which sheets, sections, components and fields show for values typed into the sheets, none
 * while building, the sample or the underwriter app's quote in Preview, and so which input
 * columns a quote leaves out: those that hide for what is typed, and not those that hide only
 * for what the entry is, which it holds as it did. The server applies the same rules in
 * src/haute/_workbench_visibility.py, and both are held to the cases in
 * __tests__/fixtures/sheetVisibility.json.
 */
import type { Condition, ConditionGroup, FieldRef, FormSchema, FormSpec, Page, RowCount, RowsCondition, RowTest, RowTotal, SchemaColumn, SchemaTable, Section, ShowWhen } from "../api/types"
import { detailsHome, ENTRY_DETAILS, entryDetails, entryType, fromInception, hasInputs, isOutputColumn, managedDetails, ownInputs, QUOTE_DETAILS, QUOTE_DETAILS_NAME, ratingDate, referenceName, sheetColumns, tableColumns, tableIndex, TRANSACTION_NAME, transactionType, typedInputs, type TransactionType } from "./quoteIdentity"
import { isHautes, isLockedInput, isUntested, keptWhole, requestInputs, typedOn } from "./entryTyping"
import { isDay } from "./isoDate"
import {
  filled,
  type IndexProblem,
  isTyping,
  presetRows,
  quoteTyped,
  rowFilled,
  startingValue,
  typedIndexProblems,
  valuesBasis,
  withPresetRows,
  type RowsByTable,
} from "./sheetValues"
import { isFee, isHauteColumn, isTransaction } from "./transactionDetails"
import { readTypedNumber, readTypedWhole, trimTyped } from "./typedNumbers"

export type ConditionTest = Condition["op"]
export type CountTest = RowCount["op"]
export type TotalKind = RowTotal["total"]
/** One condition: on a one-row table's column, or on a many-row table's rows. */
export type SingleCondition = ConditionGroup["conditions"][number]
/** An entry of a `show_when`: one condition or a group of them. */
export type ShowWhenEntry = ShowWhen["conditions"][number]
/** A condition on a many-row table's rows: in any or every row, how many, or a total over them. */
export type ListCondition = RowsCondition | RowCount | RowTotal
/** A test of a column's value: a one-row table's condition, or a test of a row. */
export type ColumnTest = Condition | RowTest
type ColumnType = SchemaColumn["type"]
type Widget = Section["widgets"][number]
type Row = RowsByTable[string][number]
type Cell = Row[string]

/** A column's key in a set of columns: its table id and column id. */
export const columnKey = (tableId: string, columnId: string): string => `${tableId}:${columnId}`

/** A field's key from its component's id and its column's `columnKey`, the `:` between them in no id. */
const keyOfField = (widgetId: string, column: string): string => `${widgetId}:${column}`

/** No column's, as a set of `columnKey`s. */
const NONE: ReadonlySet<string> = new Set()

/** A field's key in a set of fields: its component's id and its column's `columnKey`. */
export const fieldKey = (widgetId: string, tableId: string, columnId: string): string => keyOfField(widgetId, columnKey(tableId, columnId))

/** When a new sheet, section, component or field shows: always. */
export const ALWAYS: Readonly<ShowWhen> = { match: "all", conditions: [] }

/** Whether an entry of a `show_when` is a group, told by its fields as the server tells it. */
export const isGroup = (entry: ShowWhenEntry): entry is ConditionGroup => "conditions" in entry

/** Whether a condition is on a many-row table's rows, with the tests a row must pass. */
export const isListCondition = (condition: ShowWhenEntry): condition is ListCondition => "where" in condition

/** Whether a condition counts the rows of a many-row table passing its tests. */
export const isRowCount = (condition: ShowWhenEntry): condition is RowCount => "count" in condition

/** Whether a condition totals a column over the rows of a many-row table passing its tests. */
export const isRowTotal = (condition: ShowWhenEntry): condition is RowTotal => "total" in condition

/** Whether a condition holds in any of a many-row table's rows passing its tests, or in every one. */
export const isRowsCondition = (condition: ShowWhenEntry): condition is RowsCondition => "rows" in condition

/** The ids of the columns a condition on a list's rows tests: its tests of a row's, those they test against included, and a total's. */
export const listColumns = (condition: ListCondition): string[] => {
  const tested = condition.where.flatMap((test) => (test.field === null ? [test.column] : [test.column, test.field]))
  return isRowTotal(condition) ? [...tested, condition.column] : tested
}

/** A `show_when`'s conditions, each group's in its place. */
export const leafConditions = (showWhen: ShowWhen): SingleCondition[] =>
  showWhen.conditions.flatMap((entry) => (isGroup(entry) ? entry.conditions : [entry]))

/** The values each test takes: none, exactly one, or one or more. */
export const CONDITION_TESTS: Readonly<Record<ConditionTest, { values: "none" | "one" | "some" }>> = {
  ticked: { values: "none" },
  not_ticked: { values: "none" },
  filled: { values: "none" },
  empty: { values: "none" },
  equals: { values: "one" },
  not_equals: { values: "one" },
  contains: { values: "one" },
  not_contains: { values: "one" },
  starts_with: { values: "one" },
  ends_with: { values: "one" },
  one_of: { values: "some" },
  not_one_of: { values: "some" },
  above: { values: "one" },
  at_least: { values: "one" },
  below: { values: "one" },
  at_most: { values: "one" },
}

const TESTS: Readonly<Record<ColumnType, readonly ConditionTest[]>> = {
  bool: ["ticked", "not_ticked"],
  str: ["equals", "not_equals", "contains", "not_contains", "starts_with", "ends_with", "one_of", "not_one_of", "filled", "empty"],
  int: ["equals", "not_equals", "above", "at_least", "below", "at_most", "one_of", "not_one_of", "filled", "empty"],
  float: ["equals", "not_equals", "above", "at_least", "below", "at_most", "one_of", "not_one_of", "filled", "empty"],
  date: ["equals", "not_equals", "above", "at_least", "below", "at_most", "filled", "empty"],
}

/** The tests a column's type takes, in the order the editor offers them. */
export const testsFor = (type: ColumnType): readonly ConditionTest[] => TESTS[type]

/** The most days a Date's test against another Date adds to its day or takes away (`DAYS_MAX`). */
export const DAYS_MAX = 36_500

/** The tests a count of rows or a total takes, in the order the editor offers them: a number's. */
export const COUNT_TESTS: readonly CountTest[] = ["equals", "not_equals", "above", "at_least", "below", "at_most"]

const COUNTS: Readonly<Record<CountTest, (found: number, wanted: number) => boolean>> = {
  equals: (found, wanted) => found === wanted,
  not_equals: (found, wanted) => found !== wanted,
  above: (found, wanted) => found > wanted,
  at_least: (found, wanted) => found >= wanted,
  below: (found, wanted) => found < wanted,
  at_most: (found, wanted) => found <= wanted,
}

/** A total's kinds and their words, in the order the editor offers them. */
export const TOTALS: ReadonlyArray<{ value: TotalKind; label: string }> = [
  { value: "sum", label: "Sum" },
  { value: "min", label: "Smallest" },
  { value: "max", label: "Largest" },
  { value: "average", label: "Average" },
]

const LABELS: Readonly<Record<ConditionTest, string>> = {
  ticked: "is ticked",
  not_ticked: "is not ticked",
  filled: "is filled",
  empty: "is empty",
  equals: "equals",
  not_equals: "does not equal",
  contains: "contains",
  not_contains: "does not contain",
  starts_with: "starts with",
  ends_with: "ends with",
  one_of: "is one of",
  not_one_of: "is not one of",
  above: "is greater than",
  at_least: "is at least",
  below: "is less than",
  at_most: "is at most",
}

const DATE_LABELS: Readonly<Partial<Record<ConditionTest, string>>> = {
  equals: "is on",
  not_equals: "is not on",
  above: "is after",
  at_least: "is on or after",
  below: "is before",
  at_most: "is on or before",
}

/** A test's words for a column of the type: a Date's comparisons read as days. */
export const testLabel = (test: ConditionTest, type: ColumnType): string =>
  (type === "date" ? DATE_LABELS[test] : undefined) ?? LABELS[test]

const TYPE_WORDS: Readonly<Record<ColumnType, string>> = {
  bool: "a True/false",
  str: "a Text",
  int: "an Integer",
  float: "a Decimal",
  date: "a Date",
}

const NOT_A_VALUE: Readonly<Record<ColumnType, string>> = {
  bool: "a value",
  str: "text",
  int: "a whole number",
  float: "a number",
  date: "a day written YYYY-MM-DD",
}

/** Whether stripped text is of a column's type: a whole number for an Integer; a number; a day; any text. */
function ofType(type: ColumnType, text: string): boolean {
  if (type === "int") return readTypedWhole(text) !== null
  if (type === "float") return readTypedNumber(text) !== null
  if (type === "date") return isDay(text)
  return true
}

/**
 * Whether a condition's value is one the column could hold: text other than blank; for a
 * number column a number as the server types one, whole for an Integer; for a Date a real
 * YYYY-MM-DD day. A True/false column holds a tick, never text, and its tests take none.
 */
export function valueFits(column: SchemaColumn, value: string): boolean {
  const text = trimTyped(value)
  if (column.type === "bool" || text === "") return false
  return ofType(column.type, text)
}

const tableOf = (schema: FormSchema, tableId: string): SchemaTable | undefined =>
  schema.tables.find((table) => table.name === tableId)

const columnOf = (schema: FormSchema, tableId: string, columnId: string): SchemaColumn | undefined => {
  const table = tableOf(schema, tableId)
  return table === undefined ? undefined : tableColumns(table).find((column) => column.name === columnId)
}

/** The columns a condition on a list's rows names, its tests' and its total's, which say its block (`_list_columns` on the server). */
const namedColumns = (condition: ListCondition): string[] => [...condition.where.map((test) => test.column), ...(isRowTotal(condition) ? [condition.column] : [])]

const countFits = (test: ConditionTest, count: number): boolean => {
  const takes = CONDITION_TESTS[test].values
  return takes === "none" ? count === 0 : takes === "one" ? count === 1 : count >= 1
}

/** A table's inputs a condition can test or test against: what is typed into it (`typedInputs`) but those of Haute's none tests (`isUntested`). */
export const conditionInputs = (table: SchemaTable): SchemaColumn[] => typedInputs(table).filter((column) => !isUntested(table, column))

/** What a condition cannot test in `column` of `table`, one of Haute's (`isUntested`). */
const untestedAs = (table: SchemaTable, column: SchemaColumn): string =>
  `${column.name}, which ${table.name === QUOTE_DETAILS_NAME ? "the checks work out from what shows" : isFee(table, column.name) ? "the pipeline fills on a new quote" : "holds what an entry charges"}`

/**
 * What stops a condition holding as written, or null when it fits: a clause completing a
 * sentence that starts with its sheet's or component's name. A one-row table's condition
 * is checked by its column, then its table's rows, then the field it is tested against
 * (`otherFault`), then as a test (`testFault`); one on a list's rows by its table, then
 * each test of a row, then a total's column and value (`listFault`); the first fault is
 * reported.
 */
export function conditionFault(spec: FormSpec, condition: SingleCondition): string | null {
  const table = tableOf(spec.schema, condition.table)
  if (isListCondition(condition)) return listFault(table, condition)
  const column = table === undefined ? undefined : tableColumns(table).find((candidate) => candidate.name === condition.column)
  if (table === undefined || column === undefined) return "tests a column that is no longer in the schema"
  if (isUntested(table, column)) return `tests ${untestedAs(table, column)}`
  if (table.rows === "many") return `tests ${column.name}, which is in a table with many rows`
  const { field } = condition
  if (field === null) return testFault(column, condition, null)
  if (isOutputColumn(table, column)) return `tests ${column.name}, a part of the price, against another field: the price is tested against values typed alone`
  const other = otherFault(column, tableOf(spec.schema, field.table), field.column)
  return typeof other === "string" ? other : testFault(column, condition, other)
}

/**
 * The field a one-row table's condition is tested against, or what stops it being one: gone,
 * or not an input of a one-row table, which a condition's own column must be too.
 */
function otherFault(column: SchemaColumn, table: SchemaTable | undefined, columnId: string): SchemaColumn | string {
  const other = table === undefined ? undefined : tableColumns(table).find((candidate) => candidate.name === columnId)
  if (table === undefined || other === undefined) return `tests ${column.name} against a field that is no longer in the schema`
  if (isUntested(table, other)) return `tests ${column.name} against ${untestedAs(table, other)}`
  if (isOutputColumn(table, other)) return `tests ${column.name} against ${other.name}, which is an output`
  if (table.rows === "many") return `tests ${column.name} against ${other.name}, which is in a table with many rows`
  return other
}

/**
 * What stops a test of a column's value holding as written: a test its type does not take,
 * the wrong number of values, or a value it could not hold; or, tested against `other`, a
 * test that takes no value or several, values typed too, a field of another type, or days
 * added but to a Date.
 */
function testFault(column: SchemaColumn, test: ColumnTest, other: SchemaColumn | null): string | null {
  const name = column.name
  const label = testLabel(test.op, column.type)
  if (!testsFor(column.type).includes(test.op)) {
    return `tests ${name} with "${label}", which ${TYPE_WORDS[column.type]} column cannot take`
  }
  const takes = CONDITION_TESTS[test.op].values
  if (other !== null) {
    if (takes !== "one") return `tests ${name} with "${label}" against ${other.name}, where it takes ${takes === "none" ? "no value" : "values typed"}`
    if (test.values.length > 0) return `tests ${name} against both a value typed and ${other.name}`
    if (other.type !== column.type) return `tests ${name} against ${other.name}, which isn't ${TYPE_WORDS[column.type]} column`
    if (test.days !== 0 && column.type !== "date") return `adds days to ${other.name}, which isn't a Date column`
    return null
  }
  if (test.days !== 0) return `adds days to its test of ${name} without another Date to add them to`
  const count = test.values.length
  if (takes !== "none" && count === 0) return `needs a value for its test of ${name}`
  if (takes === "none" && count > 0) return `tests ${name} with "${label}", which takes no value`
  if (takes === "one" && count > 1) return `tests ${name} with "${label}", which takes one value`
  for (const value of test.values) {
    if (trimTyped(value) === "") return `has a blank value for ${name}`
    if (!valueFits(column, value)) return `tests ${name} against "${value}", which isn't ${NOT_A_VALUE[column.type]}`
  }
  return null
}

/**
 * What stops a condition on a list's rows holding as written: its table not a many-row
 * table, its tests and its total naming both inputs and outputs, a test of a row, or a
 * total's column or value.
 */
function listFault(table: SchemaTable | undefined, condition: ListCondition): string | null {
  const verb = isRowCount(condition) ? "counts" : isRowTotal(condition) ? "totals" : "tests"
  if (table === undefined) return `${verb} the rows of a table that is no longer in the schema`
  if (table.rows === "one") return `${verb} the rows of ${table.name}, which has one row`
  if (new Set(namedColumns(condition).map((name) => isOutputColumn(table, name))).size > 1) {
    return `${verb} both inputs and outputs of ${table.name}: a condition on its rows tests one or the other`
  }
  const columns = tableColumns(table)
  for (const test of condition.where) {
    const column = columns.find((candidate) => candidate.name === test.column)
    if (column === undefined) return "tests a column that is no longer in the schema"
    if (column.index === "numbered") return `tests ${column.name}, the index, which nothing is typed into`
    if (isOutputColumn(table, column) && test.field !== null) return `tests ${column.name}, a part of the price, against another column: the price is tested against values typed alone`
    const other = test.field === null ? null : columns.find((candidate) => candidate.name === test.field)
    if (other === undefined) return `tests ${column.name} against a column that is no longer in the schema`
    if (other?.index === "numbered") return `tests ${column.name} against ${other.name}, the index, which nothing is typed into`
    if (other !== null && isOutputColumn(table, other)) return `tests ${column.name} against ${other.name}, which is an output`
    const fault = testFault(column, test, other)
    if (fault !== null) return fault
  }
  if (!isRowTotal(condition)) return null
  const column = columns.find((candidate) => candidate.name === condition.column)
  if (column === undefined) return "totals a column that is no longer in the schema"
  if (column.index === "numbered") return `totals ${column.name}, the index, which nothing is typed into`
  if (column.type !== "int" && column.type !== "float") return `totals ${column.name}, which is not a number column`
  const value = trimTyped(condition.value)
  if (value === "") return `needs a number to compare its total of ${column.name} with`
  if (!ofType("float", value)) return `compares its total of ${column.name} with "${value}", which isn't a number`
  return null
}

/** Stripped text as the server types it for a column: an Integer's whole numbers exactly, a number column's other numbers as numbers. */
function typed(type: ColumnType, text: string): bigint | number | string {
  const stripped = trimTyped(text)
  if (type === "int") return readTypedWhole(stripped) ?? readTypedNumber(stripped) ?? stripped
  if (type === "float") return readTypedNumber(stripped) ?? stripped
  return stripped
}

/** Whether a cell is filled and equal to the value, typed alike: a tick never equals a value. */
const equals = (type: ColumnType, cell: Cell | undefined, value: string): boolean =>
  typeof cell === "string" && filled(cell) && typed(type, cell) === typed(type, value)

/**
 * How a cell orders against a fitting condition's value: below, at or above zero for a
 * cell less than, equal to or greater than it, numbers compared as numbers and days as
 * their YYYY-MM-DD text, which orders as the days do; NaN for a cell that is not a filled
 * value of the column's type, which no comparison passes.
 */
function order(type: ColumnType, cell: Cell | undefined, value: string): number {
  if (typeof cell !== "string") return NaN
  const text = trimTyped(cell)
  if (!ofType(type, text)) return NaN
  if (type === "date") {
    const day = trimTyped(value)
    return text < day ? -1 : text > day ? 1 : 0
  }
  // Neither is null: the cell is a number by ofType, and a fitting condition's value by valueFits.
  if (type === "int") {
    const [cellWhole, valueWhole] = [readTypedWhole(text) as bigint, readTypedWhole(value) as bigint]
    return cellWhole < valueWhole ? -1 : cellWhole > valueWhole ? 1 : 0
  }
  return Math.sign((readTypedNumber(text) ?? NaN) - (readTypedNumber(value) ?? NaN))
}

/**
 * A real `YYYY-MM-DD` day's number, counted from 1970-01-01 in whole arithmetic (days from
 * civil), which a Date tested against another Date compares with that day's plus its days,
 * so no day past the calendar's ends is ever made. The server counts as `date.toordinal`
 * does, from another day, which no comparison sees.
 */
export function dayNumber(day: string): number {
  const [year, month, date] = [Number(day.slice(0, 4)), Number(day.slice(5, 7)), Number(day.slice(8, 10))]
  const shifted = month <= 2 ? year - 1 : year
  const era = Math.floor(shifted / 400)
  const yearOfEra = shifted - era * 400
  const dayOfYear = Math.floor((153 * (month > 2 ? month - 3 : month + 9) + 2) / 5) + date - 1
  const dayOfEra = yearOfEra * 365 + Math.floor(yearOfEra / 4) - Math.floor(yearOfEra / 100) + dayOfYear
  return era * 146097 + dayOfEra - 719468
}

/** Whether a cell holds a value of the type: text other than blank that the type reads (`_of_type` on the server). */
const holdsValue = (type: ColumnType, cell: Cell | undefined): cell is string => typeof cell === "string" && trimTyped(cell) !== "" && ofType(type, trimTyped(cell))

/** Whether a cell holds `part`, at its start or its end, or does not, as `test` asks: both stripped and compared exactly, as `equals` compares text; an empty cell or a tick holds nothing. */
function textPasses(test: ConditionTest, cell: Cell | undefined, part: string): boolean {
  if (typeof cell !== "string" || !filled(cell)) return test === "not_contains"
  const [text, wanted] = [trimTyped(cell), trimTyped(part)]
  if (test === "contains") return text.includes(wanted)
  if (test === "not_contains") return !text.includes(wanted)
  return test === "starts_with" ? text.startsWith(wanted) : text.endsWith(wanted)
}

/** Whether a Date's cell passes `test` against a real day with `days` added, as day numbers; a cell not a real day passes `not_equals` alone. */
function dayPasses(test: ConditionTest, cell: Cell | undefined, day: string, days: number): boolean {
  if (typeof cell !== "string" || !isDay(trimTyped(cell))) return test === "not_equals"
  const [found, wanted] = [dayNumber(trimTyped(cell)), dayNumber(trimTyped(day)) + days]
  return test === "equals" ? found === wanted : test === "not_equals" ? found !== wanted : COUNTS[test as CountTest](found, wanted)
}

/**
 * Whether a fitting condition's test passes the cell typed into its column, against the
 * values typed or, tested against another field, `other`, the value typed into that field,
 * which, unless one of the column's type, leaves nothing to test against: `not_equals` and
 * `not_contains` alone pass then.
 */
function passes(type: ColumnType, condition: ColumnTest, cell: Cell | undefined, other?: Cell): boolean {
  switch (condition.op) {
    case "ticked":
      return cell === true
    case "not_ticked":
      return cell !== true
    case "filled":
      return filled(cell)
    case "empty":
      return !filled(cell)
    case "one_of":
      return condition.values.some((value) => equals(type, cell, value))
    case "not_one_of":
      return !condition.values.some((value) => equals(type, cell, value))
  }
  let value: string
  if (condition.field === null) value = condition.values[0]
  else if (holdsValue(type, other)) {
    value = other
    if (type === "date") return dayPasses(condition.op, cell, value, condition.days)
  } else return condition.op === "not_equals" || condition.op === "not_contains"
  switch (condition.op) {
    case "equals":
      return equals(type, cell, value)
    case "not_equals":
      return !equals(type, cell, value)
    case "contains":
    case "not_contains":
    case "starts_with":
    case "ends_with":
      return textPasses(condition.op, cell, value)
    case "above":
      return order(type, cell, value) > 0
    case "at_least":
      return order(type, cell, value) >= 0
    case "below":
      return order(type, cell, value) < 0
    case "at_most":
      return order(type, cell, value) <= 0
  }
}

/** Which sheets, sections, components and fields show for the values, and the input columns a quote leaves out. */
export interface SheetVisibility {
  /** The ids of the sheets that show. */
  pages: ReadonlySet<string>
  /** The ids of the sections that show, each on a sheet that shows. */
  sections: ReadonlySet<string>
  /** The ids of the components that show, each in a section that shows. */
  widgets: ReadonlySet<string>
  /** The fields that show, by `fieldKey`, each of a Table or a Collection that shows. */
  fields: ReadonlySet<string>
  /** The input columns the sheets hide, by `columnKey`: none of Haute's own of `transaction_details`, which the charge panel shows. */
  hidden: ReadonlySet<string>
  /**
   * Those of them the quote leaves out: every one that hides for what is typed. One that hides
   * only for what the entry is is held all the same (`heldColumns`); a column a project adds to
   * `transaction_details`, of the entry alone, is left out however it hides.
   */
  leftOut: ReadonlySet<string>
}

/** Whether a component takes values typed into its fields: a Table, a Collection or a Text Box. */
export const takesTyping = (widget: Widget): widget is Extract<Widget, { type: "tableInput" | "collection" | "textBox" }> =>
  widget.type === "tableInput" || widget.type === "collection" || widget.type === "textBox"

/**
 * The columns a component has values typed into: a Table's and a Collection's fields and a
 * Text Box's one, none of a Chart's, which it only plots, and none of a Heading, which has
 * no fields.
 */
export const fieldKeys = (widget: Widget): string[] => (takesTyping(widget) ? widget.fields.map((field) => columnKey(field.table, field.column)) : [])

/** When a Table's or a Collection's field shows with its component: as its look's `show_when` says, always without one (`_entered` on the server). */
export const fieldShowWhen = (widget: Widget, field: FieldRef): ShowWhen =>
  widget.type === "tableInput" || widget.type === "collection"
    ? (widget.column_looks.find((look) => look.table === field.table && look.column === field.column)?.show_when ?? ALWAYS)
    : ALWAYS

/** A component's fields that take values typed, each by its `fieldKey` and its column's `columnKey`, with when it shows. */
const enteredFields = (widget: Widget): { key: string; column: string; showWhen: ShowWhen }[] =>
  takesTyping(widget)
    ? widget.fields.map((field) => ({ key: fieldKey(widget.id, field.table, field.column), column: columnKey(field.table, field.column), showWhen: fieldShowWhen(widget, field) }))
    : []

/** Whether all of `entries` hold, any, or at least `match` of them (`_matches` on the server). */
const matches = <T,>(match: ShowWhen["match"], entries: readonly T[], holds: (entry: T) => boolean): boolean => {
  if (match === "all") return entries.every(holds)
  if (match === "any") return entries.some(holds)
  return entries.filter(holds).length >= match
}

/** Whether a `show_when` passes: with no conditions, always; else as its `match` says, a group as its own does. */
const showWhenPasses = (showWhen: ShowWhen, holds: (condition: SingleCondition) => boolean): boolean =>
  showWhen.conditions.length === 0 ||
  matches(showWhen.match, showWhen.conditions, (entry) => (isGroup(entry) ? matches(entry.match, entry.conditions, holds) : holds(entry)))

/**
 * A many-row table's rows as a grid holds them (`presetRows`), each with anything but a
 * numbered index in it (`rowFilled`), so every row an index of values gives is one, whatever
 * the sheets hide: counting only what shows would let hiding a column drop a row and show
 * something again (`_typed_rows` on the server).
 */
const typedRows = (table: SchemaTable, rows: readonly Row[], cancelled: boolean): readonly Row[] => presetRows(table, rows, cancelled).filter((row) => rowFilled(table, row))

/** The rows passing every test of a condition on a list's rows, in the same row, its columns fitting (`_passing_rows` on the server). */
function passingRows(table: SchemaTable, where: readonly RowTest[], rows: readonly Row[]): readonly Row[] {
  const types = new Map(tableColumns(table).map((column) => [column.name, column.type]))
  // A condition that fits tests columns its table has, and against them.
  return rows.filter((row) => where.every((test) => passes(types.get(test.column) as ColumnType, test, row[test.column], test.field === null ? undefined : row[test.field])))
}

/**
 * The sum, least, greatest or average of the numbers a total's column holds in the rows, a
 * cell blank, not a number of the column's type or too large for a Number left out, each
 * read as a Number, added in order and taken to 15 significant digits so that 0.1, 0.2 and
 * 0.3 sum to 0.6: the sum of none is 0, and the others of none are null, which no test
 * passes (`_total` on the server).
 */
function totalOf(table: SchemaTable, condition: RowTotal, rows: readonly Row[]): number | null {
  // A total that fits takes a number column its table has.
  const type = (tableColumns(table).find((column) => column.name === condition.column) as SchemaColumn).type
  const numbers = rows.flatMap((row) => {
    const cell = row[condition.column]
    const text = typeof cell === "string" ? trimTyped(cell) : ""
    const number = typeof cell === "string" && ofType(type, text) ? readTypedNumber(text) : null
    return number === null ? [] : [number]
  })
  if (numbers.length === 0 && condition.total !== "sum") return null
  let added = 0
  for (const number of numbers) added += number
  const found =
    condition.total === "sum"
      ? added
      : condition.total === "min"
        ? Math.min(...numbers)
        : condition.total === "max"
          ? Math.max(...numbers)
          : added / numbers.length
  return Number(found.toPrecision(15))
}

/**
 * The value of a one-row table's column, its first row's; an entry's transaction type left empty
 * is `quote`, as the pipeline is sent it, and the day whose rates price it, which nobody types, is
 * the day its dates and its rates come to (`_first_cell` on the server).
 */
function firstCell(rows: RowsByTable, tableId: string, columnId: string) {
  const value = rows[tableId]?.[0]?.[columnId]
  if (tableId !== TRANSACTION_NAME) return value
  if (columnId === ENTRY_DETAILS.rating_date) return ratingDate(entryDetails(rows)) ?? undefined
  return columnId === ENTRY_DETAILS.transaction_type ? (entryType(value) ?? value) : value
}

/** The keys of a counted table's inputs other than the index, any of which on a component that shows lets a count without tests hold. */
const countedKeys = (table: SchemaTable): string[] => table.inputs.filter((column) => column.index !== "numbered").map((column) => columnKey(table.name, column.name))

/**
 * Tests conditions on `rows`, each fitting once and each many-row table's typed rows read once:
 * a condition holds when it fits, each column it tests is among `shown` (for a count without
 * tests, one of its table's but the index), as is the field it is tested against, and the
 * values pass; with `shown` null, as the price is tested, wherever its columns are. Given the
 * price (`priced`), a many-row table's rows are those its answer gives, as they come.
 */
function conditionTester(spec: FormSpec, rows: RowsByTable, priced = false) {
  // Whether each condition fits: a condition that does not fit never holds.
  const fitted = new Map<SingleCondition, boolean>()
  const fits = (condition: SingleCondition): boolean => {
    let fit = fitted.get(condition)
    if (fit === undefined) {
      fit = conditionFault(spec, condition) === null
      fitted.set(condition, fit)
    }
    return fit
  }
  // A many-row table's typed rows, read once: they do not change as the rounds hide.
  const typed = new Map<SchemaTable, readonly Row[]>()
  const typedOf = (table: SchemaTable): readonly Row[] => {
    let held = typed.get(table)
    if (held === undefined) {
      held = priced ? (rows[table.name] ?? []) : typedRows(table, rows[table.name] ?? [], transactionType(rows) === "cancellation")
      typed.set(table, held)
    }
    return held
  }

  /** Whether a fitting condition on a list's rows holds: each column it tests among `shown`, and its rows passing as it says. */
  const listHolds = (table: SchemaTable, condition: ListCondition, shown: ReadonlySet<string> | null): boolean => {
    const tested = listColumns(condition)
    const showing = shown === null || (tested.length > 0 ? tested.every((id) => shown.has(columnKey(table.name, id))) : countedKeys(table).some((key) => shown.has(key)))
    if (!showing) return false
    const typed = typedOf(table)
    const passing = passingRows(table, condition.where, typed)
    if (isRowsCondition(condition)) return condition.rows === "any" ? passing.length > 0 : typed.length > 0 && passing.length === typed.length
    if (isRowCount(condition)) return COUNTS[condition.op](passing.length, condition.count)
    const found = totalOf(table, condition, passing)
    // A total that fits compares with a number.
    return found !== null && COUNTS[condition.op](found, readTypedNumber(trimTyped(condition.value)) as number)
  }

  /** Whether a condition holds: one that tests a column of `which`, or tests against one, while what it reads shows, whatever is there. */
  const holds = (condition: SingleCondition, shown: ReadonlySet<string> | null, which: ReadonlySet<string> = NONE): boolean => {
    if (!fits(condition)) return false
    // A condition that fits names a table, and the columns of it it tests, the schema has.
    const table = tableOf(spec.schema, condition.table) as SchemaTable
    if (isListCondition(condition)) return listHolds(table, condition, shown)
    const { field } = condition
    const tested = [condition, ...(field === null ? [] : [field])].map(({ table: name, column }) => columnKey(name, column))
    if (shown !== null && !tested.every((key) => shown.has(key))) return false
    if (tested.some((key) => which.has(key))) return true
    const column = columnOf(spec.schema, condition.table, condition.column) as SchemaColumn
    const other = field === null ? undefined : firstCell(rows, field.table, field.column)
    return passes(column.type, condition, firstCell(rows, condition.table, condition.column), other)
  }
  return { fits, holds }
}

/**
 * Whether a condition tests the price, which the rounds hold and `withPrice` tests
 * (`_on_price` on the server): an output; a table's rows whose tests or total name an
 * output; or the rows of a table with no inputs, a count without tests included. Never by
 * its table alone, so a count without tests of an input table counts its typed rows.
 */
export const onPrice = (spec: Pick<FormSpec, "schema">, condition: SingleCondition): boolean => {
  const table = tableOf(spec.schema, condition.table)
  if (table === undefined) return false
  if (!isListCondition(condition)) return isOutputColumn(table, condition.column)
  return namedColumns(condition).some((name) => isOutputColumn(table, name)) || !hasInputs(table)
}

/** A condition on the price on what takes values typed, as its problem says it: one never applied, since it would hide values still priced. */
export function priceProblem(spec: Pick<FormSpec, "schema">, condition: SingleCondition): string {
  const table = tableOf(spec.schema, condition.table)
  const tested = isListCondition(condition) ? `the rows of ${table?.name ?? "a missing table"}` : (columnOf(spec.schema, condition.table, condition.column)?.name ?? "a missing column")
  return `tests ${tested}, a part of the price, which hides only what takes nothing typed: here it is never applied`
}

/** The components of `spec`, each with its section. */
const placedWidgets = (spec: FormSpec): { section: Section; widget: Widget }[] =>
  spec.pages.flatMap((page) => page.sections.flatMap((section) => section.widgets.map((widget) => ({ section, widget }))))

/**
 * The sheets, sections, components and fields that show for `rows`, and the columns those fields
 * are of, by `columnKey`; a condition on any column of `which` holds while that shows (`_showing`
 * on the server).
 */
function showing(spec: FormSpec, rows: RowsByTable, which: ReadonlySet<string> = NONE): Pick<SheetVisibility, "pages" | "sections" | "widgets" | "fields"> & { columns: ReadonlySet<string> } {
  const tester = conditionTester(spec, rows)

  const placed = placedWidgets(spec)
  const entered = placed.flatMap(({ widget }) => enteredFields(widget).map((field) => ({ widgetId: widget.id, ...field })))
  let pages = new Set(spec.pages.map((page) => page.id))
  let sections = new Set(spec.pages.flatMap((page) => page.sections.map((section) => section.id)))
  let widgets = new Set(placed.map(({ widget }) => widget.id))
  let fields = new Set(entered.map(({ key }) => key))
  // A field still shown is of a component, in a section and on a sheet, still shown: each
  // round hides a sheet's sections, a section's components and a component's fields with it.
  const shownColumns = (): Set<string> => new Set(entered.filter(({ key }) => fields.has(key)).map(({ column }) => column))

  // Hiding only ever hides more, so a condition that fails stays failed and the rounds end.
  let hiding = true
  while (hiding) {
    const shown = shownColumns()
    // The price never decides what is priced: a condition on it holds here, while it fits.
    const holds = (condition: SingleCondition): boolean => (onPrice(spec, condition) ? tester.fits(condition) : tester.holds(condition, shown, which))
    const nextPages = new Set(spec.pages.filter((page) => pages.has(page.id) && showWhenPasses(page.show_when, holds)).map((page) => page.id))
    const nextSections = new Set(
      spec.pages.flatMap((page) =>
        nextPages.has(page.id)
          ? page.sections.filter((section) => sections.has(section.id) && showWhenPasses(section.show_when, holds)).map((section) => section.id)
          : [],
      ),
    )
    const nextWidgets = new Set(
      placed
        .filter(({ section, widget }) => nextSections.has(section.id) && widgets.has(widget.id) && showWhenPasses(widget.show_when, holds))
        .map(({ widget }) => widget.id),
    )
    const nextFields = new Set(
      entered.filter(({ widgetId, key, showWhen }) => nextWidgets.has(widgetId) && fields.has(key) && showWhenPasses(showWhen, holds)).map(({ key }) => key),
    )
    hiding = nextPages.size < pages.size || nextSections.size < sections.size || nextWidgets.size < widgets.size || nextFields.size < fields.size
    pages = nextPages
    sections = nextSections
    widgets = nextWidgets
    fields = nextFields
  }
  return { pages, sections, widgets, fields, columns: shownColumns() }
}

/**
 * The columns, by `columnKey`, that say which entry of its policy an MTA is, and are its own
 * whatever the policy holds: the details the app sets, and the whole of `transaction_details`
 * (`_which_entry`).
 */
function whichEntry(spec: FormSpec): ReadonlySet<string> {
  const own = managedDetails(referenceName(spec))
  return new Set(
    spec.schema.tables.flatMap((table) =>
      isHautes(table.name) ? table.inputs.filter((column) => isTransaction(table) || own.has(column.name)).map((column) => columnKey(table.name, column.name)) : [],
    ),
  )
}

/**
 * The columns an entry holding `rows` holds though `hidden`, others that show among them: all of a
 * cancellation's, which holds what the version it cancels does; an MTA's that show once every
 * condition on which entry it is holds, whichever would; and those of a quote past draft that a
 * draft of it shows (`_held`).
 */
function heldColumns(spec: FormSpec, rows: RowsByTable, hidden: ReadonlySet<string>): ReadonlySet<string> {
  const type = transactionType(rows)
  if (hidden.size === 0 || type === "cancellation") return hidden
  if (type === "mta") return showing(spec, rows, whichEntry(spec)).columns
  const [details = {}] = rows[QUOTE_DETAILS_NAME] ?? []
  const { [QUOTE_DETAILS.stage]: stage } = details
  // A draft's stage is `draft` in the app, and Preview's sample holds none.
  if (!stage || stage === "draft") return NONE
  return showing(spec, { ...rows, [QUOTE_DETAILS_NAME]: [{ ...details, [QUOTE_DETAILS.stage]: "draft" }] }).columns
}

function decide(spec: FormSpec, rows: RowsByTable): SheetVisibility {
  const { columns, ...shown } = showing(spec, rows)
  const onWidgets = new Set(placedWidgets(spec).flatMap(({ widget }) => fieldKeys(widget)))
  const hidden = new Set<string>()
  const ofEntry = new Set<string>()
  for (const table of spec.schema.tables) {
    if (!hasInputs(table)) continue
    for (const column of table.inputs) {
      const key = columnKey(table.name, column.name)
      if (column.index || isHauteColumn(table, column.name) || !onWidgets.has(key) || columns.has(key)) continue
      hidden.add(key)
      if (isTransaction(table)) ofEntry.add(key)
    }
  }
  const held = heldColumns(spec, rows, hidden)
  return { ...shown, hidden, leftOut: new Set([...hidden].filter((key) => ofEntry.has(key) || !held.has(key))) }
}

const decided = new WeakMap<FormSpec, WeakMap<RowsByTable, SheetVisibility>>()

/**
 * Which sheets, components and fields show for the values typed into the sheets, and so
 * which input columns a quote leaves out: everything starts shown, then each round hides a
 * sheet whose conditions fail, a component whose sheet is hidden or whose conditions fail
 * and a field whose component is hidden or whose conditions fail, a condition holding only
 * while its column is a field still shown, until a round hides nothing. Memoised per form
 * and values, so the same pair gives the same answer.
 */
export function sheetVisibility(spec: FormSpec, rows: RowsByTable): SheetVisibility {
  let byRows = decided.get(spec)
  if (byRows === undefined) {
    byRows = new WeakMap()
    decided.set(spec, byRows)
  }
  let visibility = byRows.get(rows)
  if (visibility === undefined) {
    visibility = decide(spec, rows)
    byRows.set(rows, visibility)
  }
  return visibility
}

/** Whether as much shows, and is left out, by the one answer as by the other. */
export const sameVisibility = (one: SheetVisibility, other: SheetVisibility): boolean =>
  (Object.keys(one) as (keyof SheetVisibility)[]).every((part) => one[part].size === other[part].size && [...one[part]].every((id) => other[part].has(id)))

/**
 * What a pricing of `rows` on `spec`'s sheets is for (`valuesBasis`): the schema, the columns
 * the quote leaves out for those values, `leftOut` when they were read already, and the values. A
 * price for another basis is out of date.
 */
export const basisOf = (spec: FormSpec, rows: RowsByTable, leftOut: ReadonlySet<string> = sheetVisibility(spec, rows).leftOut): string =>
  valuesBasis(spec.schema, leftOut, rows)

/** A sheet, a section, a component or a field (by its column) whose `show_when` is a condition's holder. */
type Holder = Page | Section | Widget | FieldRef

/**
 * Whether a sheet, a section, a component or a field takes nothing typed: a Heading, a Chart,
 * a Collection or a Table of output columns alone, a field of an output column, and a section
 * or a sheet holding only those. A condition on the price hides only these, so the price
 * never hides a value it was priced on.
 */
export function takesNothingTyped(spec: Pick<FormSpec, "schema">, holder: Holder): boolean {
  if ("sections" in holder) return holder.sections.every((section) => takesNothingTyped(spec, section))
  if ("widgets" in holder) return holder.widgets.every((widget) => takesNothingTyped(spec, widget))
  if ("type" in holder) {
    if (holder.type === "heading" || holder.type === "chart") return true
    return takesTyping(holder) && holder.fields.every((field) => takesNothingTyped(spec, field))
  }
  const table = tableOf(spec.schema, holder.table)
  return table === undefined || isOutputColumn(table, holder.column)
}

/** A pricing's tables, by name, each row's values by column name, as a price gives them. */
export interface PricedTables {
  tables: Readonly<Record<string, readonly Readonly<Record<string, unknown>>[]>>
}

/**
 * The price as conditions test it: each output table's answer's rows by its name, each
 * value by its column's name as typed text (a number as it is written, a tick as a tick),
 * anything else, null among it, empty; and every output empty while there is no price.
 */
function priceRows(spec: FormSpec, price: PricedTables | null): RowsByTable {
  const read: Record<string, Row[]> = {}
  for (const table of spec.schema.tables) {
    if (table.outputs.length === 0) continue
    read[table.name] = (price?.tables[table.name] ?? []).map((answered) => {
      const row: Record<string, Cell> = {}
      for (const column of tableColumns(table)) {
        const value = answered[column.name]
        if (typeof value === "boolean") row[column.name] = value
        else if (typeof value === "number" || typeof value === "string") row[column.name] = String(value)
      }
      return row
    })
  }
  return read
}

/**
 * What shows once the price the sheets show is read: what `visibility` shows, less each
 * sheet, section, component and field that takes nothing typed whose conditions fail with
 * those on the price tested on `price` (every output empty while it is null) and the others
 * as the rounds left them; a section going with its sheet, a component with its section and a
 * field with its component. A condition on the price on anything else is a problem the view
 * names, never applied: it held in the rounds, so what takes values shows as they decided.
 * `hidden` and `leftOut` are the rounds'; and `visibility` itself while the form holds no
 * condition on the price.
 */
export function withPrice(spec: FormSpec, rows: RowsByTable, visibility: SheetVisibility, price: PricedTables | null): SheetVisibility {
  const priced = (showWhen: ShowWhen): boolean => leafConditions(showWhen).some((condition) => onPrice(spec, condition))
  const looks = (widget: Widget): ShowWhen[] => (widget.type === "tableInput" || widget.type === "collection" ? widget.column_looks.map((look) => look.show_when) : [])
  const anyPriced = spec.pages.some(
    (page) => priced(page.show_when) || page.sections.some((section) => priced(section.show_when) || section.widgets.some((widget) => priced(widget.show_when) || looks(widget).some(priced))),
  )
  if (!anyPriced) return visibility
  const inputs = conditionTester(spec, rows)
  const outputs = conditionTester(spec, priceRows(spec, price), true)
  const shown = new Set(
    spec.pages.flatMap((page) =>
      page.sections.flatMap((section) => section.widgets.flatMap((widget) => enteredFields(widget).filter(({ key }) => visibility.fields.has(key)).map(({ column }) => column))),
    ),
  )
  // The price is read wherever its columns are; the inputs as the rounds read them.
  const holds = (condition: SingleCondition): boolean => (onPrice(spec, condition) ? outputs.holds(condition, null) : inputs.holds(condition, shown))
  const stays = (holder: Holder, showWhen: ShowWhen): boolean => !priced(showWhen) || !takesNothingTyped(spec, holder) || showWhenPasses(showWhen, holds)

  const pages = new Set<string>()
  const sections = new Set<string>()
  const widgets = new Set<string>()
  const fields = new Set<string>()
  for (const page of spec.pages) {
    if (!visibility.pages.has(page.id) || !stays(page, page.show_when)) continue
    pages.add(page.id)
    for (const section of page.sections) {
      if (!visibility.sections.has(section.id) || !stays(section, section.show_when)) continue
      sections.add(section.id)
      for (const widget of section.widgets) {
        if (!visibility.widgets.has(widget.id) || !stays(widget, widget.show_when)) continue
        widgets.add(widget.id)
        if (!takesTyping(widget)) continue
        for (const field of widget.fields) {
          const key = fieldKey(widget.id, field.table, field.column)
          if (visibility.fields.has(key) && stays(field, fieldShowWhen(widget, field))) fields.add(key)
        }
      }
    }
  }
  const same = pages.size === visibility.pages.size && sections.size === visibility.sections.size && widgets.size === visibility.widgets.size && fields.size === visibility.fields.size
  return same ? visibility : { ...visibility, pages, sections, widgets, fields }
}

/**
 * The schema without `columns` (by `columnKey`), each table's index (`tableIndex`) kept
 * whatever they hold, as it keys the table's rows: the schema itself when it holds none of them.
 */
function withoutColumns(schema: FormSchema, columns: ReadonlySet<string>): FormSchema {
  if (columns.size === 0) return schema
  let removed = false
  const tables = schema.tables.map((table) => {
    const index = tableIndex(table)
    const keep = (column: SchemaColumn) => column === index || !columns.has(columnKey(table.name, column.name))
    const [inputs, outputs] = [table.inputs.filter(keep), table.outputs.filter(keep)]
    if (inputs.length === table.inputs.length && outputs.length === table.outputs.length) return table
    removed = true
    return { ...table, inputs, outputs }
  })
  return removed ? { ...schema, tables } : schema
}

const unsentBySchema = new WeakMap<FormSchema, ReadonlySet<string>>()

/** The inputs of Haute's own tables no request holds (`requestInputs`), by `columnKey`; the same set for the same schema. */
function unsentColumns(schema: FormSchema): ReadonlySet<string> {
  const held = unsentBySchema.get(schema)
  if (held !== undefined) return held
  const made = new Set(
    schema.tables.filter((table) => isHautes(table.name)).flatMap((table) => {
      const sent = new Set(requestInputs(table))
      return table.inputs.filter((column) => !sent.has(column)).map((column) => columnKey(table.name, column.name))
    }),
  )
  unsentBySchema.set(schema, made)
  return made
}

/**
 * The schema without the columns no request holds, the quote's tables as the server reads
 * them: those it leaves out but Haute's own (`keptWhole`), which a request holds whatever the
 * sheets hide, and the inputs of its tables the quote store keeps alone or Haute works out
 * (`requestInputs`). Each table's index stays whatever the sheets hide, an index of
 * values with its allowed values, as the server sends it, so `presetRows` reads the table as
 * the server does.
 */
export function quotedSchema(schema: FormSchema, leftOut: ReadonlySet<string>): FormSchema {
  const whole = new Set(schema.tables.flatMap((table) => tableColumns(table).filter((column) => keptWhole(table, column)).map((column) => columnKey(table.name, column.name))))
  return withoutColumns(schema, new Set([...[...leftOut].filter((key) => !whole.has(key)), ...unsentColumns(schema)]))
}

const NO_COLUMNS: ReadonlySet<string> = new Set()

/**
 * `rowsByTable` with each locked column's cells as `held` holds them, row for row, and
 * without a table of `schema`'s whose rows are locked (`rowsLocked`): rows set whole, as an
 * Import or a grid's insert sets them, change no cell that takes no typing, in Preview as in
 * the app.
 */
export function withLocked<R extends Record<string, unknown>>(schema: FormSchema, held: Readonly<Record<string, readonly R[]>>, rowsByTable: Record<string, R[]>, locked: ReadonlySet<string>): Record<string, R[]> {
  if (locked.size === 0) return rowsByTable
  const fixed = new Set(schema.tables.filter((table) => rowsLocked(table, locked)).map((table) => table.name))
  return Object.fromEntries(
    Object.entries(rowsByTable).filter(([tableId]) => !fixed.has(tableId)).map(([tableId, rows]) => [
      tableId,
      rows.map((row, at) => {
        const before: Record<string, unknown> = held[tableId]?.[at] ?? {}
        const next: Record<string, unknown> = { ...row }
        for (const name of new Set([...Object.keys(row), ...Object.keys(before)])) {
          if (!locked.has(columnKey(tableId, name))) continue
          if (name in before) next[name] = before[name]
          else delete next[name]
        }
        return next as R
      }),
    ]),
  )
}

const appSetBySchema = new WeakMap<FormSchema, Partial<Record<TransactionType, ReadonlySet<string>>>>()

/** The columns of an entry's details the app sets whatever the entry, by `columnKey`: its managed ones (`managedDetails`), the reference under `reference` among them, and the quote's name. */
const managedColumns = (reference: string): string[] => [...managedDetails(reference), QUOTE_DETAILS.quote_name].map((id) => columnKey(detailsHome(id), id))

/**
 * The columns the app sets itself in `form` on an entry of `type`, by `columnKey`, which take
 * no typing on a sheet, in Preview as in the app: the managed columns of its details, the quote's
 * reference under the form's name for it among them; the quote's name, given in the New quote
 * window as the quote is made and never changed after; and, of the columns saying what a change
 * is or what an entry charges, those not typed on such an entry (`typedOn`), empty or worked
 * out there. The same set for the same schema and type.
 */
export function appSetColumns(form: Pick<FormSpec, "schema"> | null, type: TransactionType): ReadonlySet<string> {
  if (form === null) return new Set(managedColumns(referenceName(form)))
  const held = appSetBySchema.get(form.schema) ?? {}
  const made = held[type] ?? new Set([
    ...managedColumns(referenceName(form)),
    ...form.schema.tables.flatMap((table) => table.inputs.filter((column) => typedOn(table, column.name)?.includes(type) === false).map((column) => columnKey(table.name, column.name))),
  ])
  appSetBySchema.set(form.schema, { ...held, [type]: made })
  return made
}

const lockedBySchema = new WeakMap<FormSchema, Readonly<Record<string, ReadonlySet<string>>>>()

/**
 * The columns, by `columnKey`, whose cells take no typing on the entry `values` are of: those
 * the app sets (`appSetColumns`), those an MTA or a cancellation takes from the version it
 * changes (`isLockedInput`), the effective date of a cancellation from inception, which is
 * the inception's, and, where Renew made its term (`renews`), that it is a renewal, as every
 * entry there is. The same set for the same schema and kind of entry.
 */
export function lockedColumns(form: Pick<FormSpec, "schema"> | null, values: RowsByTable, renews = false): ReadonlySet<string> {
  const type = transactionType(values)
  const appSet = appSetColumns(form, type)
  if (form === null || (type === "quote" && !renews)) return appSet
  const undated = fromInception(entryDetails(values))
  const kind = `${undated ? "inception" : type}${renews ? " renewed" : ""}`
  const held = lockedBySchema.get(form.schema) ?? {}
  const made = held[kind] ?? new Set([
    ...appSet,
    ...form.schema.tables.flatMap((table) => table.inputs.filter((column) => isLockedInput(table, column, type)).map((column) => columnKey(table.name, column.name))),
    ...(undated ? [columnKey(TRANSACTION_NAME, ENTRY_DETAILS.effective_date)] : []),
    ...(renews ? [columnKey(QUOTE_DETAILS_NAME, QUOTE_DETAILS.is_renewal)] : []),
  ])
  lockedBySchema.set(form.schema, { ...held, [kind]: made })
  return made
}

/** Whether `table`'s rows are what they are, none added, deleted or replaced: no input of it takes typing. */
export const rowsLocked = (table: Pick<SchemaTable, "name" | "inputs">, locked: ReadonlySet<string>): boolean =>
  table.inputs.length > 0 && table.inputs.every((column) => locked.has(columnKey(table.name, column.name)))

/**
 * Whether a quote has anything typed to price or save, as the server counts it: a value in
 * a column the quote holds, other than a column the app sets (`locked`, by `columnKey`),
 * a numbered index, an index of values (`withPresetRows`) and the default a new quote
 * starts a column with (`quoteTyped`), a typed index's value counting. Preview and the
 * app's pricing and its Save all ask this one rule, which the server's is held to by a
 * shared fixture.
 */
export function quoteEligible(form: FormSpec, values: RowsByTable, locked: ReadonlySet<string> = NO_COLUMNS): boolean {
  const { leftOut } = sheetVisibility(form, values)
  return quoteTyped(form.schema, withPresetRows(form.schema, values), (table, column) => {
    const key = columnKey(table.name, column.name)
    return !locked.has(key) && !unsentColumns(form.schema).has(key)
      && (keptWhole(table, column) || column.index !== null || !leftOut.has(key))
  })
}

/** A value as entered, to compare with another: text without the spaces around it, a tick, or null for a box unticked, blank text or nothing. */
export const enteredValue = (value: string | boolean | null | undefined): string | true | null =>
  value === true ? true : typeof value === "string" && trimTyped(value) !== "" ? trimTyped(value) : null

/**
 * The columns among `keys`, by `columnKey`, whose values in `values` differ from what a new
 * quote starts them with (`startingValue`), in any row: a tick taken off a column ticked to
 * start, or text cleared from a default, counts, as does a value where none starts; a box
 * left unticked or text left blank where nothing starts does not, nor does a table holding
 * no row, a column the app sets (`appSet`) or no request holds, a numbered index or an index
 * of values. What a closed section's bar counts, and what opens one that starts closed.
 */
export function changedColumns(schema: FormSchema, values: RowsByTable, keys: Iterable<string>, appSet: ReadonlySet<string>): Set<string> {
  const wanted = new Set(keys)
  const changed = new Set<string>()
  const unsent = unsentColumns(schema)
  for (const table of schema.tables) {
    for (const column of table.inputs) {
      const key = columnKey(table.name, column.name)
      if (!wanted.has(key) || appSet.has(key) || unsent.has(key) || !isTyping(column)) continue
      const held = values[table.name] ?? []
      const rows = table.rows === "one" ? held.slice(0, 1) : presetRows(table, held)
      const start = enteredValue(startingValue(table, column))
      if (rows.some((row) => enteredValue(row[column.name]) !== start)) changed.add(key)
    }
  }
  return changed
}

/**
 * A quote's typed indexes' problems (`typedIndexProblems`), its rows read as the server reads
 * them, a column the quote leaves out for these values holding nothing: while one stands, Preview
 * and the app price nothing and the app saves nothing, as the server refuses both.
 */
export function quoteIndexProblems(form: FormSpec, values: RowsByTable): IndexProblem[] {
  const { leftOut } = sheetVisibility(form, values)
  return typedIndexProblems(form.schema, values, (table, column) => !leftOut.has(columnKey(table.name, column.name)))
}

/**
 * The sheets, sections, components and fields (by `fieldKey`) that nothing could show again
 * once hidden, each with the first condition it waits on that nothing could make hold.
 * Which could show again is a least fixed point: a sheet, section, component or field can
 * when its conditions pass counting only those that fit and whose column is a field that can
 * show again other than itself, of a component other than itself (and, for a sheet or a
 * section, not one of its own components); a section needs its sheet too, a component its
 * section and a field its component. One in a sheet, section or component that can never
 * show is left to it, and one with a condition that does not fit is left out, as that fault
 * is reported already.
 */
export function neverShown(spec: FormSpec): ReadonlyMap<string, SingleCondition> {
  const canShow = new Set<string>()
  const fits = (condition: SingleCondition): boolean => conditionFault(spec, condition) === null
  const widgets = spec.pages.flatMap((page) => page.sections.flatMap((section) => section.widgets))
  // A condition needs as a field that can show again each column it tests, or for a count without tests any of its table's but the index.
  const reachable = (condition: SingleCondition, holder: string, own: ReadonlySet<string>): boolean => {
    if (!fits(condition)) return false
    // The rounds hold a condition on the price, which no hiding decides.
    if (onPrice(spec, condition)) return true
    // A field can show again only while its component can, so it stands for both.
    const onShown = (key: string): boolean =>
      widgets.some((widget) => widget.id !== holder && !own.has(widget.id) && fieldKeys(widget).includes(key) && canShow.has(keyOfField(widget.id, key)))
    if (!isListCondition(condition)) {
      const { field } = condition
      return onShown(columnKey(condition.table, condition.column)) && (field === null || onShown(columnKey(field.table, field.column)))
    }
    const tested = listColumns(condition)
    if (tested.length > 0) return tested.every((id) => onShown(columnKey(condition.table, id)))
    // A count that fits counts a table the schema has.
    return countedKeys(tableOf(spec.schema, condition.table) as SchemaTable).some(onShown)
  }
  // A sheet's own components are those in all its sections; a section's, those in it.
  const owned = new Map<string, ReadonlySet<string>>()
  for (const page of spec.pages) {
    owned.set(page.id, new Set(page.sections.flatMap((section) => section.widgets.map((widget) => widget.id))))
    for (const section of page.sections) owned.set(section.id, new Set(section.widgets.map((widget) => widget.id)))
  }
  const none: ReadonlySet<string> = new Set()
  const own = (id: string): ReadonlySet<string> => owned.get(id) ?? none
  let grew = true
  const shownAgain = (id: string, showWhen: ShowWhen, mine: ReadonlySet<string>): void => {
    if (!canShow.has(id) && showWhenPasses(showWhen, (condition) => reachable(condition, id, mine))) {
      canShow.add(id)
      grew = true
    }
  }

  while (grew) {
    grew = false
    for (const page of spec.pages) {
      shownAgain(page.id, page.show_when, own(page.id))
      if (!canShow.has(page.id)) continue
      for (const section of page.sections) {
        shownAgain(section.id, section.show_when, own(section.id))
        if (!canShow.has(section.id)) continue
        for (const widget of section.widgets) {
          shownAgain(widget.id, widget.show_when, none)
          if (!canShow.has(widget.id)) continue
          for (const field of enteredFields(widget)) shownAgain(field.key, field.showWhen, none)
        }
      }
    }
  }

  const causes = new Map<string, SingleCondition>()
  const report = (id: string, showWhen: ShowWhen, mine: ReadonlySet<string>): void => {
    const conditions = leafConditions(showWhen)
    if (conditions.some((condition) => !fits(condition))) return
    const waiting = conditions.find((condition) => !reachable(condition, id, mine))
    if (waiting !== undefined) causes.set(id, waiting)
  }
  for (const page of spec.pages) {
    if (!canShow.has(page.id)) {
      report(page.id, page.show_when, own(page.id))
      continue
    }
    for (const section of page.sections) {
      if (!canShow.has(section.id)) {
        report(section.id, section.show_when, own(section.id))
        continue
      }
      for (const widget of section.widgets) {
        if (!canShow.has(widget.id)) {
          report(widget.id, widget.show_when, none)
          continue
        }
        for (const field of enteredFields(widget)) {
          if (!canShow.has(field.key)) report(field.key, field.showWhen, none)
        }
      }
    }
  }
  return causes
}

/**
 * The columns of a table a condition can test, its inputs then its outputs: an input, a
 * many-row table's but a numbered index, which only numbers its rows, and an output, tested
 * on the price; never the quote's identity, which the sheets do not show.
 */
export const testableColumns = (table: SchemaTable): SchemaColumn[] => sheetColumns(table).filter((column) => column.index !== "numbered")

/** The columns of a many-row table a total takes: its number columns but a numbered index. */
export const totalColumns = (table: SchemaTable): SchemaColumn[] =>
  testableColumns(table).filter((column) => column.type === "int" || column.type === "float")

/** A new test of a row for the editor: the table's first column but a numbered index, its type's first test and no value; null without one. */
export function newRowTest(table: SchemaTable): RowTest | null {
  const column = testableColumns(table)[0]
  return column === undefined ? null : { column: column.name, op: testsFor(column.type)[0], values: [], field: null, days: 0 }
}

/** A field a test of one value may be tested against, with its table. */
export interface TestField {
  table: SchemaTable
  column: SchemaColumn
}

/**
 * The fields a test of `column` in table `tableId` may be tested against, of its type and
 * never itself: for a one-row table's condition, the one-row tables' inputs; for a test of a
 * row, the other inputs of its table but a numbered index. An output, tested on the price,
 * is tested against values typed alone.
 */
export function testFields(schema: FormSchema, tableId: string, column: SchemaColumn): TestField[] {
  const own = tableOf(schema, tableId)
  if (own === undefined || isOutputColumn(own, column)) return []
  const tables = own.rows === "many" ? [own] : schema.tables.filter((table) => table.rows === "one")
  return tables.flatMap((table) =>
    ownInputs(table)
      .filter((other) => other.index !== "numbered" && other.type === column.type && !(table.name === tableId && other.name === column.name) && !isUntested(table, other))
      .map((other) => ({ table, column: other })),
  )
}

/**
 * A new condition for the editor: the first input of the first one-row table with one,
 * else any row of the first many-row input table, a test of its first input but the index;
 * its type's first test and no value; or null when the schema has neither.
 */
export function newCondition(spec: FormSpec): SingleCondition | null {
  const one = spec.schema.tables.find((table) => table.rows === "one" && conditionInputs(table).length > 0)
  if (one !== undefined) {
    const column = conditionInputs(one)[0]
    return { table: one.name, column: column.name, op: testsFor(column.type)[0], values: [], field: null, days: 0 }
  }
  for (const table of spec.schema.tables) {
    const test = hasInputs(table) && table.rows === "many" ? newRowTest(table) : null
    if (test !== null) return { table: table.name, rows: "any", where: [test] }
  }
  return null
}

/**
 * A test kept for a column: its test while the column's type takes it, else that type's
 * first; its values while their number fits the test and each fits the column, else none.
 */
function keptFor(column: SchemaColumn, kept: { op: ConditionTest; values: string[] } | undefined): { op: ConditionTest; values: string[] } {
  const tests = testsFor(column.type)
  const op = kept !== undefined && tests.includes(kept.op) ? kept.op : tests[0]
  const previous = kept?.values ?? []
  const values = countFits(op, previous.length) && previous.every((value) => valueFits(column, value)) ? previous : []
  return { op, values }
}

/**
 * A list's test of a row on `columnId`, else its first, as a one-row table's condition on
 * its table: tested against the column of the same row as that column of the table.
 */
function asColumnCondition(condition: ListCondition, columnId: string): Condition | undefined {
  const test = condition.where.find((each) => each.column === columnId) ?? condition.where[0]
  return test === undefined ? undefined : { ...test, table: condition.table, field: test.field === null ? null : { table: condition.table, column: test.field } }
}

/**
 * A condition moved to a one-row table's column, keeping its test as `keptFor` keeps one:
 * a one-row table's condition its own, one on a list's rows its test of a row on that
 * column (its table switched to one row since), else its first.
 */
export function withConditionColumn(spec: FormSpec, condition: SingleCondition, tableId: string, columnId: string): Condition {
  const column = columnOf(spec.schema, tableId, columnId)
  if (column === undefined) throw new Error(`Column "${columnId}" of table "${tableId}" is not in the schema`)
  const kept = isListCondition(condition) ? asColumnCondition(condition, columnId) : condition
  const { op, values } = keptFor(column, kept)
  // The field it is tested against stays while this column may be tested against it.
  const field = kept?.field ?? null
  const against =
    field !== null && CONDITION_TESTS[op].values === "one" && testFields(spec.schema, tableId, column).some((each) => each.table.name === field.table && each.column.name === field.column)
  return against ? { table: tableId, column: columnId, op, values: [], field, days: column.type === "date" ? (kept?.days ?? 0) : 0 } : { table: tableId, column: columnId, op, values, field: null, days: 0 }
}

/**
 * A condition moved to a many-row table's rows: one on them kept; a one-row table's
 * condition on a column of the table (its table switched to many rows since) a test of a
 * row in any row, as it has it, against the same field while that is another column of the
 * row `testFields` gives; else any row with the table's first test of a row.
 */
export function withConditionRowsOf(spec: FormSpec, condition: SingleCondition, tableId: string): ListCondition {
  if (condition.table === tableId) {
    if (isListCondition(condition)) return condition
    const { field } = condition
    const column = columnOf(spec.schema, tableId, condition.column)
    // A test of a row names the field it is tested against by its column alone, so a field of another table goes.
    const against = field !== null && field.table === tableId && column !== undefined && testFields(spec.schema, tableId, column).some((each) => each.column.name === field.column)
    const test: RowTest = against
      ? { column: condition.column, op: condition.op, values: [], field: field.column, days: column.type === "date" ? condition.days : 0 }
      : { column: condition.column, op: condition.op, values: field === null ? condition.values : [], field: null, days: 0 }
    return { table: tableId, rows: "any", where: [test] }
  }
  const table = tableOf(spec.schema, tableId)
  const test = table === undefined ? null : newRowTest(table)
  if (test === null) throw new Error(`Table "${tableId}" has no column a condition can test`)
  return { table: tableId, rows: "any", where: [test] }
}

/**
 * A condition on a list's rows given which rows: any or every keeping its tests, with the
 * table's first while it has none; a count at least 1; a total of the table's first number
 * column, greater than no value yet, or a total kept with its kind changed; each keeping
 * the tests it has.
 */
export function withListKind(spec: FormSpec, condition: ListCondition, kind: RowsCondition["rows"] | "count" | TotalKind): ListCondition {
  const { table: tableId, where } = condition
  const table = tableOf(spec.schema, tableId)
  if (kind === "any" || kind === "every") {
    const test = where.length > 0 || table === undefined ? null : newRowTest(table)
    if (where.length === 0 && test === null) throw new Error(`Table "${tableId}" has no column a condition can test`)
    return { table: tableId, rows: kind, where: test === null ? where : [test] }
  }
  if (kind === "count") return isRowCount(condition) ? condition : { table: tableId, where, op: "at_least", count: 1 }
  if (isRowTotal(condition)) return { ...condition, total: kind }
  const column = table === undefined ? undefined : totalColumns(table)[0]
  if (column === undefined) throw new Error(`Table "${tableId}" has no number column to total`)
  return { table: tableId, total: kind, column: column.name, where, op: "above", value: "" }
}

/** A test of a row moved to another column of its table, keeping its test as `keptFor` keeps one. */
export function withTestColumn(spec: FormSpec, tableId: string, test: RowTest, columnId: string): RowTest {
  const column = columnOf(spec.schema, tableId, columnId)
  if (column === undefined) throw new Error(`Column "${columnId}" of table "${tableId}" is not in the schema`)
  const { op, values } = keptFor(column, test)
  const against = test.field !== null && CONDITION_TESTS[op].values === "one" && testFields(spec.schema, tableId, column).some((each) => each.column.name === test.field)
  return against ? { column: columnId, op, values: [], field: test.field, days: column.type === "date" ? test.days : 0 } : { column: columnId, op, values, field: null, days: 0 }
}

/**
 * A test of one value tested against another field in place of values typed (a one-row
 * table's condition's a `FieldRef`, a test of a row's a column id), its days kept only for a
 * Date; or, given null, back to values typed, its field and days dropped.
 */
export function withTestField<C extends ColumnTest>(condition: C, field: C["field"], date: boolean): C {
  return field === null ? { ...condition, values: [], field: null, days: 0 } : { ...condition, values: [], field, days: date ? condition.days : 0 }
}

/**
 * A test of a column given another test: no value for a test without values, the first
 * for a test of one and all for a test of one or more, each kept only while it fits the
 * column. One whose column is gone (`column` undefined) keeps its values by number alone.
 */
export function withConditionTest<C extends ColumnTest>(column: SchemaColumn | undefined, condition: C, test: ConditionTest): C {
  const fits = (value: string): boolean => column === undefined || valueFits(column, value)
  const takes = CONDITION_TESTS[test].values
  const [first] = condition.values
  const values =
    takes === "none" ? [] : takes === "one" ? (first !== undefined && fits(first) ? [first] : []) : condition.values.filter(fits)
  // Another field gives a test of one value alone.
  return takes === "one" ? { ...condition, op: test, values } : { ...condition, op: test, values, field: null, days: 0 }
}
