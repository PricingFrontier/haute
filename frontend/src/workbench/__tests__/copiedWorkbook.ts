/** Excel's clipboard workbook as it writes one, for tests: `rows` a sheet's `<row>`s, whose styles are 1 a number of two decimals, 2 a date and 3 an amount. */
import { deflateRawSync } from "node:zlib"

const NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'

export function copiedWorkbook(rows: string, strings: readonly string[] = [], from1904 = false): string {
  const files = {
    "xl/workbook.xml": `<workbook ${NS}><workbookPr${from1904 ? ' date1904="1"' : ""}/></workbook>`,
    "xl/worksheets/sheet1.xml": `<worksheet ${NS}><sheetData>${rows}</sheetData></worksheet>`,
    "xl/styles.xml": `<styleSheet ${NS}><numFmts><numFmt numFmtId="164" formatCode="dd/mm/yyyy"/><numFmt numFmtId="165" formatCode="&quot;£ sterling&quot;#,##0;[Red]\\s(#,##0)"/></numFmts><cellStyleXfs><xf numFmtId="0"/></cellStyleXfs><cellXfs><xf numFmtId="0"/><xf numFmtId="2"/><xf numFmtId="164"/><xf numFmtId="165"/></cellXfs></styleSheet>`,
    "xl/sharedStrings.xml": `<sst ${NS}>${strings.map((text) => `<si><t>${text}</t></si>`).join("")}</sst>`,
  }
  const bodies: Buffer[] = []
  const directory: Buffer[] = []
  let offset = 0
  for (const [name, text] of Object.entries(files)) {
    const packed = deflateRawSync(Buffer.from(text))
    const local = Buffer.alloc(30)
    local.writeUInt32LE(0x04034b50, 0)
    local.writeUInt16LE(8, 8)
    local.writeUInt16LE(name.length, 26)
    const entry = Buffer.alloc(46)
    entry.writeUInt32LE(0x02014b50, 0)
    entry.writeUInt16LE(8, 10)
    entry.writeUInt32LE(packed.length, 20)
    entry.writeUInt16LE(name.length, 28)
    entry.writeUInt32LE(offset, 42)
    bodies.push(local, Buffer.from(name), packed)
    directory.push(entry, Buffer.from(name))
    offset += 30 + name.length + packed.length
  }
  const end = Buffer.alloc(22)
  end.writeUInt32LE(0x06054b50, 0)
  end.writeUInt16LE(Object.keys(files).length, 10)
  end.writeUInt32LE(offset, 16)
  return JSON.stringify({ shadowWorkbookBase64: Buffer.concat([...bodies, ...directory, end]).toString("base64") })
}
