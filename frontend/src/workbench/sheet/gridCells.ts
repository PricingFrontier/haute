/** Values set in a grid's cells, as the rows of the input tables it shows (specs/workbench). */
import type { SchemaTable } from "../../api/types"
import { tableIndex } from "../../utils/quoteIdentity"
import { type InputRowLayout } from "../../utils/sheetRowAlignment"
import { filled, valuesIndex, type RowsByTable } from "../../utils/sheetValues"
import { padRows, tableGrain, type SampleRow, type SampleValue } from "../../utils/workbenchForm"

/** A value set in a grid's cell: its input table, the row the grid shows it on, and its column. */
export interface GridCell {
  table: string
  row: number
  column: string
  value: SampleValue
}

/**
 * The rows of `inputs`, a grid's many-row input tables, once `cells` are set, for the tables
 * that change. `layout` lines the rows held up with the grid's, and `start` is how many empty
 * rows the grid shows while they hold none, which the first value set keeps. A cell with a
 * row is set there. One whose table lacks the row another shows adds it, holding that row's
 * index. Rows past those held are added, empty, to every table, so their cells stay side by
 * side; a row given a typed index among `cells` is added only to the tables given a value on
 * it, each holding that index, as an empty row would line up with no other.
 */
export function withGridCells(
  { inputs, held, layout, start }: { inputs: readonly SchemaTable[]; held: RowsByTable; layout: InputRowLayout; start: number },
  cells: readonly GridCell[],
): Record<string, SampleRow[]> {
  // Folded, not spread: a paste sets more cells than a call takes arguments.
  const lastOf = (set: Iterable<number>, from: number) => { let last = from; for (const row of set) last = Math.max(last, row + 1); return last }
  const reached = lastOf(cells.map(({ row }) => row), layout.count === 0 ? start : layout.count)
  const grows = reached > layout.count
  // The typed index each row is given, by how the tables sharing it are keyed.
  const keys = new Map<string, SampleValue>()
  const keyOf = (table: SchemaTable, row: number) => `${row} ${tableGrain(table)}`
  for (const table of inputs) {
    const index = tableIndex(table)
    if (index?.index !== "typed") continue
    for (const cell of cells) if (cell.table === table.name && cell.column === index.name && filled(cell.value)) keys.set(keyOf(table, cell.row), cell.value)
  }
  const changed: Record<string, SampleRow[]> = {}
  for (const table of inputs) {
    const set = new Map<number, GridCell[]>()
    for (const cell of cells) if (cell.table === table.name) set.set(cell.row, [...(set.get(cell.row) ?? []), cell])
    const given = valuesIndex(table) !== null
    if (set.size === 0 && (!grows || given)) continue
    const index = tableIndex(table)
    const numbered = index?.index === "numbered"
    const sources = layout.rows.get(table.name) ?? []
    let rows: SampleRow[] = [...(held[table.name] ?? [])]
    // A numbered row is known by its place, so a table short of one is filled up to it.
    if (numbered) rows = padRows(rows, grows ? reached : lastOf(set.keys(), 0))
    for (let row = 0; row < reached; row += 1) {
      const here = set.get(row) ?? []
      const key = keys.get(keyOf(table, row)) ?? layout.indexes.get(table.name)?.[row]
      let place = numbered ? row : sources[row]
      if (place === undefined) {
        const past = row >= sources.length
        if (given || (here.length === 0 && !(past && grows))) continue
        if (filled(key) && !here.some(({ value }) => filled(value))) continue
        place = rows.length
        rows.push({})
      }
      // In place, the array being this call's own: a copy for each cell would copy every row each time.
      if (here.length > 0) rows[place] = { ...rows[place], ...Object.fromEntries(here.map(({ column, value }) => [column, value])) }
      if (here.length > 0 && index?.index === "typed" && filled(key) && key !== undefined && !filled(rows[place][index.name])) {
        rows[place] = { ...rows[place], [index.name]: key }
      }
    }
    changed[table.name] = rows
  }
  return changed
}
