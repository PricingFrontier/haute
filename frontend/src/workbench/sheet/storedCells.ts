/**
 * The values Excel stores for the cells it copies, where the text it copies holds them as shown
 * (specs/workbench, A range pasted): read from the workbook of the range Excel puts on the
 * clipboard for web pages, and each held to the text beside it before it is used.
 */
import { pastedDay, pastedFigure, trimmedCell, type StoredCell } from "./gridPaste"

/** The clipboard type Excel gives its workbook of the range under: JSON holding an .xlsx in base64. */
const WORKBOOK_TYPE = "web data/shadow-workbook"

/** Whether copied HTML is Excel's own. */
export const fromExcel = (html: string): boolean => html.includes("urn:schemas-microsoft-com:office:excel") || html.includes("Excel.Sheet")

/** The files of a zip by name, each inflated only when asked for. */
function zipFiles(bytes: Uint8Array<ArrayBuffer>): Map<string, () => Promise<string>> {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  let end = bytes.length - 22
  while (end >= 0 && view.getUint32(end, true) !== 0x06054b50) end -= 1
  if (end < 0) throw new Error("The copied workbook is not a zip")
  const files = new Map<string, () => Promise<string>>()
  let at = view.getUint32(end + 16, true)
  for (let left = view.getUint16(end + 10, true); left > 0; left -= 1) {
    const method = view.getUint16(at + 10, true)
    const size = view.getUint32(at + 20, true)
    const nameLength = view.getUint16(at + 28, true)
    const local = view.getUint32(at + 42, true)
    const name = new TextDecoder().decode(bytes.subarray(at + 46, at + 46 + nameLength))
    files.set(name, () => {
      const start = local + 30 + view.getUint16(local + 26, true) + view.getUint16(local + 28, true)
      const packed = new Response(bytes.slice(start, start + size))
      if (method === 0 || packed.body === null) return packed.text()
      return new Response(packed.body.pipeThrough(new DecompressionStream("deflate-raw"))).text()
    })
    at += 46 + nameLength + view.getUint16(at + 30, true) + view.getUint16(at + 32, true)
  }
  return files
}

/** Whether a number format shows a date or a time: Excel's own by their numbers, else one with a date's letters outside its quotes and brackets. */
const showsDate = (id: number, code: string | undefined): boolean =>
  code === undefined
    ? (id >= 14 && id <= 22) || (id >= 27 && id <= 36) || (id >= 45 && id <= 47) || (id >= 50 && id <= 58)
    : /[dmyhs]/i.test(code.replace(/"[^"]*"|\\.|_.|\*.|\[[^\]]*\]/g, ""))

const xml = (text: string): Document => new DOMParser().parseFromString(text, "application/xml")
const all = (within: Document | Element, name: string): Element[] => [...within.getElementsByTagNameNS("*", name)]

/** A cell of the copied workbook: its value, whether a formula gave it, and whether its format shows a date. */
interface WorkbookCell {
  /** Null for a value that is neither: true or false, or an error. */
  value: number | string | null
  formula: boolean
  date: boolean
}

/** A column's place from its letters, A being 0. */
const columnPlace = (letters: string): number => [...letters].reduce((place, letter) => place * 26 + letter.charCodeAt(0) - 64, 0) - 1

/** The numbers and text of the copied workbook's one sheet, by row and column, its range starting at A1, and whether it counts days from 1904. */
export async function workbookCells(json: string): Promise<{ rows: Map<number, Map<number, WorkbookCell>>; from1904: boolean }> {
  const { shadowWorkbookBase64 } = JSON.parse(json.replace(/\0+$/, "")) as { shadowWorkbookBase64: string }
  const files = zipFiles(Uint8Array.from(atob(shadowWorkbookBase64), (letter) => letter.charCodeAt(0)))
  const sheets = [...files.keys()].filter((name) => /^xl\/worksheets\/[^/]+\.xml$/.test(name))
  if (sheets.length !== 1) throw new Error("The copied workbook does not hold one sheet")
  const read = async (name: string): Promise<Document> => xml((await files.get(name)?.()) ?? "<none/>")
  const [sheet, styles, strings, workbook] = await Promise.all([read(sheets[0]), read("xl/styles.xml"), read("xl/sharedStrings.xml"), read("xl/workbook.xml")])
  const codes = new Map(all(styles, "numFmt").map((format) => [Number(format.getAttribute("numFmtId")), format.getAttribute("formatCode") ?? ""]))
  const dates = all(styles, "cellXfs").flatMap((formats) =>
    all(formats, "xf").map((format) => {
      const id = Number(format.getAttribute("numFmtId"))
      return showsDate(id, codes.get(id))
    }),
  )
  // A string's text is its runs', without the phonetic guide beside them.
  const texts = all(strings, "si").map((item) => all(item, "t").filter((run) => run.parentElement?.localName !== "rPh").map((run) => run.textContent).join(""))
  // An array formula's results past its first cell, and a data table's, are written as if typed: the formula names their range.
  const worked = all(sheet, "f").flatMap((formula) => {
    const [from, to = from] = (formula.getAttribute("t") === "shared" ? "" : (formula.getAttribute("ref") ?? "")).split(":").map((at) => /^([A-Z]+)(\d+)$/.exec(at))
    return from ? [{ left: columnPlace(from[1]), top: Number(from[2]) - 1, right: columnPlace(to![1]), bottom: Number(to![2]) - 1 }] : []
  })
  const rows = new Map<number, Map<number, WorkbookCell>>()
  for (const cell of all(sheet, "c")) {
    const place = /^([A-Z]+)(\d+)$/.exec(cell.getAttribute("r") ?? "")
    const formula = all(cell, "f").length > 0
    const type = cell.getAttribute("t") ?? "n"
    const text = (type === "inlineStr" ? all(cell, "is") : all(cell, "v"))[0]?.textContent ?? ""
    if (place === null || (text === "" && !formula)) continue
    const row = Number(place[2]) - 1
    const cells = rows.get(row) ?? new Map<number, WorkbookCell>()
    const column = columnPlace(place[1])
    cells.set(column, {
      value: type === "n" && text !== "" ? Number(text) : type === "s" ? (texts[Number(text)] ?? "") : type === "str" || type === "inlineStr" ? text : null,
      formula: formula || worked.some(({ left, top, right, bottom }) => row >= top && row <= bottom && column >= left && column <= right),
      date: dates[Number(cell.getAttribute("s") ?? "0")] ?? false,
    })
    rows.set(row, cells)
  }
  const from1904 = all(workbook, "workbookPr").some((each) => /^(1|true)$/.test(each.getAttribute("date1904") ?? ""))
  return { rows, from1904 }
}

const DAY_MS = 86_400_000

/** The day a workbook's number is, as ISO text; null before March 1900, whose days Excel miscounts. */
function dayOf(serial: number, from1904: boolean): string | null {
  const days = Math.floor(serial) + (from1904 ? 1462 : 0)
  if (days < 61 || days > 2_958_465) return null
  return new Date(Date.UTC(1899, 11, 30) + days * DAY_MS).toISOString().slice(0, 10)
}

/** Whether `shown` is how Excel shows the value: true or false, or null when the text cannot tell. */
function agrees(cell: StoredCell, shown: string): boolean | null {
  if (cell.kind === "day") {
    const days = [pastedDay(shown, ["day", "month", "year"]), pastedDay(shown, ["month", "day", "year"])].filter((day) => day !== null)
    return days.length === 0 ? null : days.includes(cell.day)
  }
  const figure = pastedFigure(shown)
  if (figure === null) return null
  // Within half of the last digit shown, and what a double cannot tell apart.
  return Math.abs(cell.number - figure.number) <= figure.unit * 0.5 + Math.abs(cell.number) * 1e-12
}

/**
 * The stored value of each cell of `range`, Excel's text of what it copied, null where none is
 * sure. A formula's never is: Excel works the copied workbook's formulas out again without the
 * cells outside the range, and one may come to another value that shows the same. Excel also
 * keeps in the workbook the hidden rows its text leaves out, so none is given at all unless the
 * same cells are filled in both, which a hidden row's would not be, and each typed value the
 * text can tell of is the one it shows.
 */
export async function storedCells(json: string, range: readonly (readonly string[])[]): Promise<(StoredCell | null)[][] | null> {
  const { rows, from1904 } = await workbookCells(json)
  // A formula fills its cell whatever it comes to again: one come to nothing would hide a hidden row.
  const filled = ({ value, formula }: WorkbookCell) => formula || typeof value !== "string" || trimmedCell(value) !== ""
  const shows = (row: number, column: number) => trimmedCell(range[row]?.[column] ?? "") !== ""
  if (range.some((line, row) => line.some((_, column) => shows(row, column) && !rows.get(row)?.has(column)))) return null
  const stored = range.map((line) => line.map((): StoredCell | null => null))
  for (const [row, cells] of rows) {
    for (const [column, held] of cells) {
      if (filled(held) !== shows(row, column)) return null
      const { value, formula, date } = held
      if (!filled(held) || formula || value === null) continue
      const text = trimmedCell(range[row][column])
      if (typeof value === "string") {
        if (trimmedCell(value.replace(/\r\n?/g, "\n")) !== text) return null
        continue
      }
      const day = date ? dayOf(value, from1904) : null
      if (date && day === null) continue
      const cell: StoredCell = day === null ? { kind: "number", number: value } : { kind: "day", day }
      if (agrees(cell, text) === false) return null
      stored[row][column] = cell
    }
  }
  return stored
}

/** Excel's workbook of the range on the clipboard; null when it gives none, or the browser does not let the page read it. */
export async function readCopiedWorkbook(): Promise<string | null> {
  // The browser gives the clipboard to a page on https or this machine alone.
  if (navigator.clipboard === undefined) return null
  try {
    for (const item of await navigator.clipboard.read()) {
      if (item.types.includes(WORKBOOK_TYPE)) return await (await item.getType(WORKBOOK_TYPE)).text()
    }
    return null
  } catch (error) {
    // Refused by the reader or their browser: the paste goes on with what Excel shows, and says so.
    if (error instanceof DOMException) return null
    throw error
  }
}
