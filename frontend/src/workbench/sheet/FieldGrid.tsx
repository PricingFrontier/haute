/** A Table on a sheet: its fields as a grid of rows, or on its side, with its groups, drawn as its look says (specs/workbench). */
import { useLayoutEffect, useRef, useState, type ClipboardEvent, type CSSProperties, type MouseEvent } from "react"
import { flushSync } from "react-dom"
import { commitOpenDrafts, draftPart } from "../../components/form/useCommittedDraft"
import { pastedCells } from "../../panels/editors/shared/tableClipboard"
import useToastStore from "../../stores/useToastStore"
import { answer as whenAnswered } from "../../utils/answers"
import { isOutputColumn } from "../../utils/quoteIdentity"
import { inputRowLayout } from "../../utils/sheetRowAlignment"
import { cellKey, formattedNumber, isStoredRow, valuesIndex } from "../../utils/sheetValues"
import { columnKey, rowsLocked } from "../../utils/sheetVisibility"
import {
  answeredOutputs,
  gridInputTables,
  linedUpOutputs,
  padRows,
  withCell,
  type ColumnLookOptions,
  type SampleRow,
  type SampleValue,
  type ShownField,
  type TableOptions,
} from "../../utils/workbenchForm"
import { isNumeric } from "../columnTypes"
import { ShowWhenMark } from "../ShowWhenEditor"
import { useSheetValues, valuesStanding } from "../useSheetValues"
import { Cell, FieldLabel } from "./Cell"
import {
  type FieldMark,
  type Fillable,
  type Found,
  HIDDEN_OPACITY,
  LINE_WIDTH,
  ROW_HEIGHT,
  fieldLabel,
  fieldTitle,
  fillable,
  headerText,
  labelFont,
  looksByKey,
  shown,
  typeHere,
} from "./fieldCells"
import { withGridCells, type GridCell } from "./gridCells"
import { asShownText, CHANGED_TEXT, dayOrder, GRID_ROW_LIMIT, holdsFigures, isRange, leftOutText, pastedValue, sameFigure, takesStored, UNANSWERED_TEXT, type StoredCell } from "./gridPaste"
import { RowMenu } from "./RowMenu"
import { type SheetColours } from "./sheetColours"
import { fromExcel, readCopiedWorkbook, storedCells } from "./storedCells"

/** How long the browser may take to give the page the clipboard before a paste says it is waiting: a reader may miss its question. */
const ANSWER_WAIT_MS = 1500

/** How wide a transposed grid's column of groups is, so its labels stay in view beside it. */
const GROUP_COLUMN_WIDTH = 96

/** How wide each row's column of a transposed grid is: room for a date, a choice or a limit, the grid no wider than its labels and columns. */
const RECORD_COLUMN_WIDTH = 160

/** A cell exactly `width` pixels wide, its least and most widths too, so a grid wider than its frame neither squeezes nor stretches it. */
const exactly = (width: number): CSSProperties => ({ width, minWidth: width, maxWidth: width })

/** Whether a field heads a transposed grid's columns rather than taking a line: its table's index, whatever its kind. */
const headsColumns = ({ found }: ShownField): boolean => found !== null && found.column.index !== null

/** How a turned label's letters run: up the column, down it, or upright one under another. */
const TURNS: Record<Exclude<TableOptions["header_orientation"], "horizontal">, CSSProperties> = {
  up: { writingMode: "vertical-rl", transform: "rotate(180deg)" },
  down: { writingMode: "vertical-rl" },
  stacked: { writingMode: "vertical-rl", textOrientation: "upright" },
}

/** How long a turned label that wraps runs before it starts another line beside it. */
const TURNED_WRAP_LENGTH = 128

/** A grid's fields under their schema groups, in order: each run of fields side by side in one group, and each field in none alone. */
function groupRuns(fields: ShownField[]): { group: string; start: number; size: number }[] {
  const runs: { group: string; start: number; size: number }[] = []
  fields.forEach(({ found }, start) => {
    const group = found?.column.group ?? ""
    const last = runs.at(-1)
    if (group !== "" && last?.group === group) last.size += 1
    else runs.push({ group, start, size: 1 })
  })
  return runs
}

/**
 * Many-row columns as a grid that starts with `rows` rows. Its input columns take typing,
 * row by row, and rows are inserted, through the menu a right-click on a row opens
 * (`RowMenu`), and deleted in every input table the grid shows at once, so their cells
 * stay side by side; a one-row table's column, which the checks flag here,
 * shows that table's one value on every row. While its input tables hold no rows it shows
 * `rows` empty ones, which the first value typed into it keeps; once they hold rows it
 * shows every one, so rows can be deleted below `rows`, deleting the last starting it
 * again. An output column shows what pricing gave the row keyed like each grid row, by key
 * and never by place: an output of a table whose inputs it shows through that table's own
 * rows, any other through the first input table the grid shows that is keyed alike, dimmed
 * while the price is for other values. Showing output columns alone, it shows `rows` rows of
 * dashes until there is a price, then a row for each of its first output field's table's answer, the others'
 * matched by its keys (`answeredOutputs`), as a Chart of them plots them, none added or
 * deleted. Its options say whether the rows are numbered, how tall they are,
 * which lines it draws, whether every other row is shaded, whether its header's labels are
 * in capitals and whether rows can be inserted and deleted; fixed, it never shows fewer than
 * `rows`, and fixed or not, it shows every row the values hold. Showing a table a column
 * gives a row for each value, it shows those rows, fixed, that column's cells holding each
 * row's value as text, and a value typed writes them whole; beside a table whose rows
 * differ, it shows every row of each, a table's cells past its own rows taking no typing.
 * Transposed, its fields run down its side, each labelled at the start of its line, never
 * bold, and its rows across, each column `RECORD_COLUMN_WIDTH` wide, numbered above and
 * headed by any index it shows (`headsColumns`), a row's menu opening on its column; the
 * stripes are its lines', its gridlines run between its columns, the rows as drawn, and
 * between its lines too in a full grid, an output field ruled off above its line. Showing
 * groups, while a field it shows is in one, each run of fields side by side in a schema
 * group is headed by one cell naming it, over their labels, or beside them when
 * transposed (`groupRuns`).
 *
 * Its look, as a spreadsheet's is set: its text's size; its labels' size, weight, fill,
 * colour, place, wrapping and turn, the turned ones read upwards, downwards or stacked
 * and sitting at the foot of the header; its lines' colour and weight, which its
 * gridlines, the rule under its header, the line before an output and a group's rule all
 * take, and its gridlines' style, the rules staying solid; and each column's own look, its
 * label's fill and colour, its cells' fill, colour and weight, where its values sit across
 * it and its label, as the Table's labels do until it is given a place of its own and as
 * its values do while the Table gives none, and, unless transposed, its width. A colour it
 * sets is drawn over the theme's, and a
 * column's over the Table's; a column's fill hides the stripes and the output shade in its
 * cells. Transposed, a column's look is its field's line, or an index's row heading the
 * columns, its values there centred while it places them nowhere, its label the line's label.
 *
 * It draws the fields it is given, in Preview those that show, its rows those of the input
 * tables of every field it shows (`rowFields`), so a row inserted or deleted goes from each
 * of them whatever hides; while building, a column with conditions carries an eye after its
 * label, and one a new quote hides is faded, its label and its cells (`marks`).
 *
 * A range copied from a spreadsheet and pasted into a cell fills the grid from it, as drawn,
 * in one edit (`pasteAt`).
 */
export function FieldGrid({
  fields,
  rowFields,
  marks,
  rows,
  options,
  colours,
}: {
  fields: ShownField[]
  rowFields: ShownField[]
  marks: ReadonlyMap<string, FieldMark>
  rows: number
  options: TableOptions
  colours: SheetColours
}) {
  const { rows: held, setCell, setRows, price, basis, problems, quoted, readOnly, locked, fixedRows } = useSheetValues()
  const oneRow = (found: Fillable) => found.table.rows === "one"
  const inputs = gridInputTables(rowFields)
  const inputTables = inputs.map((table) => table.name)
  // The rows an index of values gives each table that has one, a row for each value: a grid
  // showing one shows every row its tables hold, none added or deleted.
  const givenRows = new Map(
    inputs.flatMap((table) => {
      const column = valuesIndex(table)
      return column === null ? [] : [[table.name, column.options.length] as const]
    }),
  )
  const given = givenRows.size > 0
  const layout = inputRowLayout(inputs, held)
  const holding = layout.count
  const sourceAt = (table: string, row: number) => layout.rows.get(table)?.[row]
  // Each many-row table of every output field, whatever hides; showing no input table, their answer gives its rows once priced.
  const outputs = [
    ...new Map(
      rowFields.flatMap(({ found }) => (found !== null && isOutputColumn(found.table, found.column) && found.table.rows === "many" ? [[found.table.name, found.table] as const] : [])),
    ).values(),
  ]
  const answered = inputs.length === 0 ? answeredOutputs(outputs, price) : null
  const answer = outputs.length === 0 ? undefined : answered?.get(outputs[0].name)
  const count =
    answer !== undefined ? answer.length : given ? holding : holding === 0 ? rows : options.fixed_rows ? Math.max(rows, holding) : holding
  // A table a column gives its rows, or whose rows are fixed, has no cells past them, beside a table whose rows differ.
  const past = (found: NonNullable<Found>, row: number): boolean => (givenRows.has(found.table.name) || fixedRows.has(found.table.name)) && sourceAt(found.table.name, row) === undefined
  // Nor any in a row that is not one of its own, where its rows are fixed: a gap in its numbers, or a value of its index allowed since.
  const closed = (found: NonNullable<Found>, row: number): boolean => past(found, row) || (fixedRows.has(found.table.name) && !isStoredRow(held[found.table.name]?.[sourceAt(found.table.name, row) ?? -1]))
  // Each input table's rows as the grid shows them.
  const shownRows = (id: string) => padRows(held[id] ?? [], count)
  // Its rows as shown are written whole until its tables hold rows, and always while a column gives them.
  const setValue = (tableId: string, row: number, columnId: string, value: SampleValue) => {
    const source = sourceAt(tableId, row)
    if (!inputTables.includes(tableId)) setCell(tableId, row, columnId, value)
    else if (source !== undefined && !givenRows.has(tableId)) setCell(tableId, source, columnId, value)
    else setRows(withGridCells({ inputs, held, layout, start: count }, [{ table: tableId, row, column: columnId, value }]))
  }
  // Empty rows put in at `at` in every input table shown, as one edit.
  const insertRows = (at: number, added: number) => setRows(Object.fromEntries(inputTables.map((id) => {
    const own = holding === 0 ? shownRows(id) : held[id] ?? []
    const source = holding === 0 ? at : layout.rows.get(id)?.slice(at).find((row) => row !== undefined) ?? own.length
    return [id, [...own.slice(0, source), ...padRows([], added), ...own.slice(source)]]
  })))
  const deleteRow = (row: number) => setRows(Object.fromEntries(inputTables.map((id) => {
    const own = holding === 0 ? shownRows(id) : held[id] ?? []
    const source = holding === 0 ? row : sourceAt(id, row)
    return [id, own.filter((_, index) => index !== source)]
  })))
  const stale = price !== null && price.basis !== basis
  // Each many-row output table's rows lined up with the grid's.
  const matched = answered ?? linedUpOutputs(inputs, outputs, held, count, price, quoted, layout.rows)
  const pricedAt = (found: NonNullable<Found>, row: number): unknown =>
    found.table.rows === "one" ? price?.tables[found.table.name]?.[0]?.[found.column.name] : matched.get(found.table.name)?.[row]?.[found.column.name]

  const { row_numbers: numbered, gridlines, striped, transposed } = options
  // Rows are not inserted or deleted in a grid of fixed rows, of rows a column gives, of no input table or of one whose rows are fixed or no input of which takes typing, or while the values are read only.
  const fixed = options.fixed_rows || given || readOnly || inputs.length === 0 || inputs.some((table) => fixedRows.has(table.name) || rowsLocked(table, locked))
  // The fields in the order they are drawn, transposed the indexes heading the columns first.
  const drawn = transposed ? [...fields.filter(headsColumns), ...fields.filter((field) => !headsColumns(field))] : fields
  /**
   * A range pasted into the cell of the field `key` in `row`, or one value into a control that
   * takes no text: its cells land from there as drawn, those over a cell that takes no typing
   * passed by, rows added unless they are fixed and what falls past the grid left out and said.
   * Excel's land as it shows them at once, the browser's question perhaps never answered, then
   * with its numbers and dates as it stores them, if the browser answers before anything changes.
   */
  const pasteAt = (event: ClipboardEvent<HTMLElement>, key: string, row: number) => {
    const text = event.clipboardData.getData("text/plain")
    const anchor = fields.find((field) => field.key === key)?.found
    const takesText = anchor?.column.type !== "bool" && anchor?.column.type !== "date" && anchor?.column.options.length === 0
    if (readOnly || text === "" || (!isRange(text) && takesText)) return
    event.preventDefault()
    // Left first, so a draft in the cell is committed before the paste writes over it.
    flushSync(() => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
      commitOpenDrafts()
    })
    const range = pastedCells(text)
    // The grid as it stands before the paste, which its stored values land on again.
    const land = landing.current
    let landed = false
    flushSync(() => { landed = land(key, row, range, null) })
    if (!landed || !fromExcel(event.clipboardData.getData("text/html")) || !fields.some(({ found }) => found !== null && fillable(found) && holdsFigures(found.column))) return
    const { addToast } = useToastStore.getState()
    const waiting = window.setTimeout(() => addToast("warning", UNANSWERED_TEXT), ANSWER_WAIT_MS)
    // While the sheets hold what this paste left them, no edit, Undo, other quote or typing since: then the same paste made again is the paste it replaces.
    void whenAnswered([...valuesStanding(), draftPart()], async () => {
      try {
        const workbook = await readCopiedWorkbook()
        return workbook === null ? null : await storedCells(workbook, range)
      } finally {
        window.clearTimeout(waiting)
      }
    }, {
      ok: (stored) => land(key, row, range, stored ?? "unread"),
      failed: () => land(key, row, range, "unread"),
      stale: () => addToast("warning", CHANGED_TEXT),
    })
  }
  /**
   * `range` landed on this grid's cells from the field `key`'s in `row`; whether it was. As shown while `stored` is null; else landed so already, and
   * landed again with the values Excel stores where one differs, `unread` where the page could not read them.
   */
  const landRange = (key: string, row: number, range: string[][], stored: (StoredCell | null)[][] | "unread" | null): boolean => {
    if (readOnly) return false
    const height = range.length
    const width = range.reduce((widest, line) => Math.max(widest, line.length), 0)
    const fieldAt = drawn.findIndex((field) => field.key === key)
    if (fieldAt < 0) return false
    const [rowsIn, fieldsIn] = transposed ? [width, height] : [height, width]
    const rowsLeft = fixed ? Math.max(0, row + rowsIn - count) : 0
    const fieldsLeft = Math.max(0, fieldAt + fieldsIn - drawn.length)
    const { addToast } = useToastStore.getState()
    if (row + rowsIn - rowsLeft > GRID_ROW_LIMIT) {
      addToast("error", `Nothing was pasted: a table holds at most ${GRID_ROW_LIMIT.toLocaleString()} rows`)
      return false
    }
    const order = dayOrder()
    let asShown = 0
    let differs = stored === null
    const cells: GridCell[] = []
    const oneRowCells: Record<string, SampleRow[]> = {}
    for (let down = 0; down < rowsIn - rowsLeft; down += 1) {
      for (let across = 0; across < fieldsIn - fieldsLeft; across += 1) {
        const { found } = drawn[fieldAt + across]
        const pasted = transposed ? range[across][down] : range[down][across]
        if (pasted === undefined || found === null || !fillable(found) || closed(found, row + down) || locked.has(columnKey(found.table.name, found.column.name))) continue
        const kept = stored === null || stored === "unread" ? null : transposed ? stored[across][down] : stored[down][across]
        const asPasted = pastedValue(found.column, pasted, order)
        const exact = pastedValue(found.column, pasted, order, kept)
        // `1,200` stays as pasted over a stored 1200.
        const value = sameFigure(exact, asPasted) ? asPasted : exact
        if (value !== asPasted) differs = true
        if (stored !== null && holdsFigures(found.column) && pasted.trim() !== "" && (kept === null || !takesStored(found.column, kept))) asShown += 1
        // A one-row table's one value shows on every row: the range's first gives it.
        if (!oneRow(found)) cells.push({ table: found.table.name, row: row + down, column: found.column.name, value })
        else if (down === 0) oneRowCells[found.table.name] = withCell(oneRowCells[found.table.name] ?? held[found.table.name] ?? [], 0, found.column.name, value)
      }
    }
    if (differs) {
      setRows({ ...oneRowCells, ...(cells.length === 0 ? {} : withGridCells({ inputs, held, layout, start: count }, cells)) })
    }
    const leftOut = leftOutText(transposed ? fieldsLeft : rowsLeft, transposed ? rowsLeft : fieldsLeft)
    if (stored === null && leftOut !== null) addToast("warning", leftOut)
    if (asShown > 0) addToast("warning", asShownText(asShown, stored === "unread"))
    return true
  }
  // A paste lands on the grid as last drawn, its cell's own draft committed.
  const landing = useRef(landRange)
  useLayoutEffect(() => {
    landing.current = landRange
  })
  // The row whose menu is open, and where the right-click was.
  const [menu, setMenu] = useState<{ row: number; x: number; y: number } | null>(null)
  // A right-click on a row opens its menu, unless its rows are fixed: then the page it is on decides.
  const menuOn = (row: number) =>
    fixed
      ? undefined
      : (event: MouseEvent) => {
          event.preventDefault()
          setMenu({ row, x: event.clientX, y: event.clientY })
        }
  const height = ROW_HEIGHT[options.density]
  // Its lines, in its own colour while it sets one, else the theme's, else each line's own:
  // the gridlines in their style, the rules solid.
  const weight = LINE_WIDTH[options.grid_weight]
  const gridColour = options.grid_color ?? colours.gridline
  const ruleColour = options.grid_color ?? colours.headRule
  const gridLine = `${weight}px ${options.grid_style} ${gridColour}`
  const outputLine = `${weight}px solid ${options.grid_color ?? colours.frame}`
  // The line before a field's column: an output's, and every column's in a full grid; none
  // without gridlines, or at the grid's left edge.
  const ruleBefore = (found: Found, position: number): string | undefined => {
    if (gridlines === "none" || (position === 0 && !numbered)) return undefined
    if (found !== null && isOutputColumn(found.table, found.column)) return outputLine
    return gridlines === "all" ? gridLine : undefined
  }
  // Transposed, the line above a field's line: an output's, but for the first, under the
  // header or at the grid's top edge; the lines between fields are the rows' as drawn.
  const ruleAbove = (found: Found, position: number): string | undefined =>
    gridlines === "none" || position === 0 || found === null || !isOutputColumn(found.table, found.column) ? undefined : outputLine
  // Transposed, the line before a row's column, its rows' lines as drawn, but for the first, after the labels.
  const columnLine = (row: number): string | undefined => (gridlines !== "none" && row > 0 ? gridLine : undefined)
  // The line under a row, or transposed under a field's line, in a full grid alone.
  const rowLine = gridlines === "all" || (gridlines === "rows" && !transposed) ? gridLine : undefined
  const rowClass = `transition-colors ${striped ? "even:bg-[var(--workbench-stripe)] " : ""}hover:bg-[var(--bg-hover)]`
  const headRule = `${weight}px solid ${ruleColour}`
  const headFill = options.header_color ?? (options.frame ? colours.componentFill : colours.sheetFill) ?? "var(--bg-elevated)"
  const { className: headText, style: headStyle } = headerText(options)
  const wrap = options.header_wrap
  const turn = options.header_orientation === "horizontal" ? null : TURNS[options.header_orientation]
  // A rule along the inner edge of a header that stays in view is its cells' shadow: a table's
  // own border there stays behind as the grid scrolls under it.
  const ruleUnder = `inset 0 -${weight}px 0 ${ruleColour}`
  // Fields under their groups, while it shows them and a field among them is in one.
  const runsOf = (grouped: ShownField[]) => (options.groups && grouped.some(({ found }) => (found?.column.group ?? "") !== "") ? groupRuns(grouped) : null)
  const groupColour = options.header_font_color ?? colours.font ?? "var(--text-secondary)"
  const lookOf = looksByKey(options)
  // Every column set to a width: the grid is as wide as they are, not its frame.
  const sized = !transposed && fields.length > 0 && fields.every(({ key }) => lookOf(key).width !== null)
  // A column of a set width exactly that wide; transposed, every row's column alike.
  const widthOf = (look: ColumnLookOptions): CSSProperties =>
    transposed ? exactly(RECORD_COLUMN_WIDTH) : look.width === null ? {} : exactly(look.width)
  const labelColour = (found: Found, look: ColumnLookOptions): string => labelFont(found, look, options, colours.font)
  // Where a column's label sits across it, while anything sets it: its own place, else the
  // Table's, else its values'.
  const labelAcross = (look: ColumnLookOptions): CSSProperties["textAlign"] | null =>
    look.header_align !== "auto" ? look.header_align : options.header_align !== "auto" ? options.header_align : look.align !== "auto" ? look.align : null
  // A field's label, turned as the header says: a turned label wraps only past a set length.
  const labelText = (found: Found) =>
    turn === null ? (
      <FieldLabel found={found} />
    ) : (
      <span
        className="inline-block text-left"
        style={{ ...turn, whiteSpace: wrap ? "normal" : "nowrap", maxHeight: wrap ? TURNED_WRAP_LENGTH : undefined }}
      >
        <FieldLabel found={found} />
      </span>
    )
  // A column with conditions carries its eye after its label while building, and one a new quote hides is faded.
  const eyeOf = (key: string) => {
    const mark = marks.get(key)
    return mark === undefined ? null : (
      <span className="ml-1 inline-block align-middle">
        <ShowWhenMark hidden={mark.hidden} title={mark.conditions} />
      </span>
    )
  }
  const fadedOf = (key: string): boolean => marks.get(key)?.faded === true
  // How a value sits in its cell: the column's weight and place across it, and the Table's size.
  const valueText = (look: ColumnLookOptions): CSSProperties => ({
    fontSize: options.font_size,
    ...(look.bold ? { fontWeight: 600 } : {}),
    ...(look.align === "auto" ? {} : { textAlign: look.align }),
  })

  // How an index's value heading a transposed grid's column sits: at the values' size, in the
  // header's weight unless its column is bold, and centred unless its column places it.
  const headingText = (look: ColumnLookOptions): CSSProperties => ({
    fontSize: options.font_size,
    fontWeight: look.bold ? 600 : headStyle.fontWeight,
    textAlign: look.align === "auto" ? "center" : look.align,
  })

  /**
   * A field's cell in one of the grid's rows, ruled as `rules` say: one in its line, opening
   * its row's menu, when transposed; and transposed, an index's heading its row's column
   * (`heading`), a header cell in the header's fill and weight and its label's font, its
   * column's own look over them.
   */
  const valueCell = ({ key, found }: ShownField, row: number, rules: CSSProperties, heading = false) => {
    const look = lookOf(key)
    const text = heading ? headingText(look) : valueText(look)
    const Tag = heading ? "th" : "td"
    const scope = heading ? "col" : undefined
    const headingFill = heading ? headFill : undefined
    const headingFont = heading ? labelColour(found, look) : undefined
    const menuHere = transposed ? menuOn(row) : undefined
    const fade = fadedOf(key) ? HIDDEN_OPACITY : 1
    if (found !== null && valuesIndex(found.table)?.name === found.column.name) {
      // An index of values shows each row's value, and takes no typing.
      const source = sourceAt(found.table.name, row)
      const value = source === undefined ? undefined : held[found.table.name]?.[source]?.[found.column.name]
      return (
        <Tag
          key={transposed ? row : key}
          scope={scope}
          className={`${height} px-2.5 ${isNumeric(found.column.type) ? "text-right tabular-nums" : ""}`}
          style={{
            ...rules,
            ...widthOf(look),
            ...text,
            background: look.cell_color ?? headingFill,
            color: look.font_color ?? headingFont ?? colours.font ?? "var(--text-primary)",
            opacity: fade,
          }}
        >
          {typeof value === "string" ? (formattedNumber(found.column, value) ?? value) : null}
        </Tag>
      )
    }
    if (found !== null && fillable(found) && !closed(found, row)) {
      const at = oneRow(found) ? 0 : sourceAt(found.table.name, row)
      return (
        <Tag
          key={transposed ? row : key}
          scope={scope}
          className={`pointer-events-auto p-0 ${found.column.type === "bool" ? `${height} text-center` : ""}`}
          style={{
            ...rules,
            ...widthOf(look),
            textAlign: text.textAlign,
            background: look.cell_color ?? headingFill ?? colours.input ?? undefined,
            opacity: fade,
          }}
          onPointerDown={typeHere}
          onContextMenu={menuHere}
          onPaste={(event) => pasteAt(event, key, row)}
        >
          <Cell
            found={found}
            value={at === undefined ? undefined : held[found.table.name]?.[at]?.[found.column.name]}
            onChange={(value) => setValue(found.table.name, oneRow(found) ? 0 : row, found.column.name, value)}
            label={`${fieldLabel(found)} row ${row + 1}`}
            height={height}
            box={null}
            font={look.font_color ?? headingFont ?? colours.font}
            textStyle={text}
            problem={at === undefined ? null : problems[cellKey(found.table.name, at, found.column.name)] ?? null}
            disabled={readOnly || locked.has(columnKey(found.table.name, found.column.name))}
          />
        </Tag>
      )
    }
    const output = found !== null && isOutputColumn(found.table, found.column)
    const priced = output ? pricedAt(found, row) : undefined
    return (
      <Tag
        key={transposed ? row : key}
        scope={scope}
        data-testid={output ? `priced-${key}-${row + 1}` : undefined}
        data-stale={output && stale && priced !== undefined ? "true" : undefined}
        className={`${height} px-2.5 text-right tabular-nums transition-opacity`}
        style={{
          ...rules,
          ...widthOf(look),
          ...text,
          background: look.cell_color ?? headingFill ?? (output ? (colours.output ?? "var(--workbench-output-cell-bg)") : undefined),
          // The column's own font on anything it shows, an index's numbers and a dash too.
          color: look.font_color ?? headingFont ?? (priced === undefined || priced === null ? "var(--text-secondary)" : (colours.font ?? "var(--text-primary)")),
          opacity: (output && stale ? 0.5 : 1) * fade,
        }}
        onContextMenu={menuHere}
      >
        {/* A numbered index of an input table is the grid's row number; a table of outputs alone's index is its answer row's, as its other outputs are. */}
        {output ? shown(priced, found) : found?.column.index === "numbered" ? (past(found, row) ? null : row + 1) : null}
      </Tag>
    )
  }

  const rowMenu = menu !== null && (
    <RowMenu
      key={`${menu.row} ${menu.x} ${menu.y}`}
      row={menu.row}
      x={menu.x}
      y={menu.y}
      transposed={transposed}
      onInsert={(side, added) => insertRows(side === "above" ? menu.row : menu.row + 1, added)}
      onDelete={() => deleteRow(menu.row)}
      onClose={() => setMenu(null)}
    />
  )

  if (transposed) {
    // An index heads the columns, in a row under the numbers; the other fields are the lines.
    const heads = fields.filter(headsColumns)
    const lines = fields.filter((field) => !headsColumns(field))
    const runs = runsOf(lines)
    // The labels stay in view as the rows scroll across, and the header rows as the fields
    // scroll down, the corner over both and all of them under the component's marks.
    const ruleRight = `inset -${weight}px 0 0 ${ruleColour}`
    const ruleLeft = `inset ${weight}px 0 0 ${ruleColour}`
    // The header's rule goes under its last row: the index's last, else the numbers.
    const headerRows = (numbered ? 1 : 0) + heads.length
    const ruledUnder = (headerRow: number): boolean => headerRow === headerRows - 1
    /**
     * A field's label at the start of its line, never bold, or of the index's row heading
     * the columns (`heading`), bold as the header is, spanning the group column; kept in view at the left.
     */
    const labelCell = (field: ShownField, { heading, above, shadow }: { heading: boolean; above?: string; shadow: string }) => {
      const look = lookOf(field.key)
      return (
        <th
          scope="row"
          colSpan={heading && runs !== null ? 2 : undefined}
          title={fieldTitle(field.found)}
          className={`sticky z-[1] w-px px-2.5 ${turn === null ? (wrap ? "" : "whitespace-nowrap") : "py-1.5"} ${headText}`}
          style={{
            ...headStyle,
            fontWeight: heading ? headStyle.fontWeight : 400,
            left: heading || runs === null ? 0 : GROUP_COLUMN_WIDTH - 1,
            textAlign: labelAcross(look) ?? (turn === null ? "left" : "center"),
            background: look.header_color ?? headFill,
            boxShadow: shadow,
            borderTop: above,
            color: labelColour(field.found, look),
            opacity: fadedOf(field.key) ? HIDDEN_OPACITY : undefined,
          }}
          data-hidden={fadedOf(field.key) ? "true" : undefined}
        >
          {turn === null && wrap ? (
            // A level label that wraps does so past a set width, as the line's labels are as wide as the widest.
            <span className="block max-w-40 min-w-24 break-words">
              <FieldLabel found={field.found} />
            </span>
          ) : (
            labelText(field.found)
          )}
          {eyeOf(field.key)}
        </th>
      )
    }
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="min-h-0 flex-1 overflow-auto">
          <table className="w-max border-collapse" style={{ fontSize: options.font_size }}>
            {headerRows > 0 && (
              <thead className="sticky top-0 z-10" style={{ background: headFill }}>
                {numbered && (
                  <tr>
                    <th
                      scope="col"
                      colSpan={runs === null ? undefined : 2}
                      className="sticky left-0 z-[1] h-7 w-px px-2.5 text-left font-semibold"
                      style={{ background: headFill, boxShadow: ruledUnder(0) ? `${ruleRight}, ${ruleUnder}` : ruleRight, color: "var(--text-disabled)" }}
                    >
                      #
                    </th>
                    {Array.from({ length: count }, (_, row) => (
                      <th
                        key={row}
                        scope="col"
                        className="h-7 px-2 text-center text-[11px] font-normal tabular-nums"
                        style={{
                          ...exactly(RECORD_COLUMN_WIDTH),
                          background: headFill,
                          boxShadow: ruledUnder(0) ? ruleUnder : undefined,
                          borderLeft: columnLine(row),
                          color: "var(--text-disabled)",
                        }}
                        onContextMenu={menuOn(row)}
                      >
                        {row + 1}
                      </th>
                    ))}
                  </tr>
                )}
                {heads.map((field, at) => {
                  const under = ruledUnder((numbered ? 1 : 0) + at) ? ruleUnder : undefined
                  return (
                    <tr key={field.key}>
                      {labelCell(field, { heading: true, shadow: under === undefined ? ruleRight : `${ruleRight}, ${under}` })}
                      {Array.from({ length: count }, (_, row) => valueCell(field, row, { borderLeft: columnLine(row), boxShadow: under }, true))}
                    </tr>
                  )
                })}
              </thead>
            )}
            <tbody>
              {lines.map((field, position) => {
                const above = ruleAbove(field.found, position)
                const run = runs?.find(({ start }) => start === position)
                // A label in a group is ruled off from it on its own edge, so the label can
                // overlap the group's column by a pixel and leave no seam as the rows scroll under.
                const grouped = runs !== null && (field.found?.column.group ?? "") !== ""
                return (
                  <tr key={field.key} className={rowClass} style={{ borderBottom: rowLine }}>
                    {run !== undefined && (
                      <th
                        scope="row"
                        rowSpan={run.size}
                        className={`sticky left-0 z-[1] px-2.5 text-center [overflow-wrap:anywhere] ${headText}`}
                        style={{
                          ...headStyle,
                          // Its least width too, or a grid wider than its frame squeezes it.
                          width: GROUP_COLUMN_WIDTH,
                          minWidth: GROUP_COLUMN_WIDTH,
                          background: headFill,
                          borderTop: above,
                          color: groupColour,
                        }}
                      >
                        {run.group}
                      </th>
                    )}
                    {labelCell(field, { heading: false, above, shadow: grouped ? `${ruleLeft}, ${ruleRight}` : ruleRight })}
                    {Array.from({ length: count }, (_, row) => valueCell(field, row, { borderTop: above, borderLeft: columnLine(row) }))}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {rowMenu}
      </div>
    )
  }

  const runs = runsOf(fields)
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-auto">
        <table className={`border-collapse ${sized ? "w-max" : "w-full"}`} style={{ fontSize: options.font_size }}>
          <thead className="sticky top-0 z-10" style={{ background: headFill }}>
            {runs !== null && (
              // A group's name over its fields, ruled under it inside the cell's edges so
              // groups side by side stay apart whatever the gridlines.
              <tr className={headText} style={headStyle}>
                {numbered && <th />}
                {runs.map(({ group, start, size }) => (
                  <th
                    key={start}
                    scope="col"
                    colSpan={size}
                    className="h-7 px-1.5 pt-1 text-center align-bottom"
                    style={{ fontWeight: headStyle.fontWeight, borderLeft: ruleBefore(fields[start].found, start), color: groupColour }}
                  >
                    {group !== "" && (
                      <div className="truncate pb-1" style={{ borderBottom: headRule }}>
                        {group}
                      </div>
                    )}
                  </th>
                ))}
              </tr>
            )}
            <tr className={`text-left ${headText}`} style={headStyle}>
              {numbered && (
                <th scope="col" className="h-7 w-8 px-2 text-center font-semibold" style={{ boxShadow: ruleUnder, color: "var(--text-disabled)" }}>
                  #
                </th>
              )}
              {fields.map(({ key, found }, position) => {
                const look = lookOf(key)
                // Level, it cuts off or wraps across its column; turned, it sits at the header's foot.
                const shape = turn !== null ? "px-1.5 py-1.5 align-bottom" : wrap ? "px-2.5 py-1 break-words" : "truncate px-2.5"
                // As set, else centred turned, a number's on the right.
                const across = labelAcross(look) ?? (turn !== null ? "center" : found !== null && isNumeric(found.column.type) ? "right" : undefined)
                return (
                  <th
                    key={key}
                    scope="col"
                    title={fieldTitle(found)}
                    className={`h-7 ${look.width === null && turn === null ? "min-w-32" : ""} ${shape}`}
                    style={{
                      // A header cell's own weight: it does not take its row's.
                      fontWeight: headStyle.fontWeight,
                      ...widthOf(look),
                      textAlign: across,
                      background: look.header_color ?? undefined,
                      boxShadow: ruleUnder,
                      color: labelColour(found, look),
                      borderLeft: ruleBefore(found, position),
                      opacity: fadedOf(key) ? HIDDEN_OPACITY : undefined,
                    }}
                    data-hidden={fadedOf(key) ? "true" : undefined}
                  >
                    {labelText(found)}
                    {eyeOf(key)}
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {Array.from({ length: count }, (_, row) => (
              <tr key={row} className={rowClass} style={{ borderBottom: rowLine }} onContextMenu={menuOn(row)}>
                {numbered && (
                  <td className="text-center text-[11px] tabular-nums" style={{ color: "var(--text-disabled)" }}>
                    {row + 1}
                  </td>
                )}
                {fields.map((field, position) => valueCell(field, row, { borderLeft: ruleBefore(field.found, position) }))}
              </tr>
            ))}
          </tbody>
        </table>
        {rowMenu}
      </div>
    </div>
  )
}
