/** The values Excel stores for the cells it copies (specs/workbench, A range pasted), its workbook as Excel writes one. */
import { describe, expect, it } from "vitest"
import { fromExcel, storedCells } from "../sheet/storedCells"
import { copiedWorkbook } from "./copiedWorkbook"

const number = (value: number) => ({ kind: "number", number: value })

describe("storedCells", () => {
  it("gives the numbers and days the text shows, rounded or not, and none for text", async () => {
    const sheet = `<row r="1"><c r="A1" s="1"><v>0.12345</v></c><c r="B1" s="1"><f>A1*2</f><v>0.24690000000000001</v></c><c r="C1" s="2"><v>46115</v></c></row>
      <row r="2"><c r="A2" t="s"><v>0</v></c><c r="B2" t="b"><v>1</v></c><c r="C2" s="3"><v>-1234.5</v></c></row>`
    expect(await storedCells(copiedWorkbook(sheet, ["Tower crane"]), [["0.12", "25%", "03/04/2026"], ["Tower crane", "TRUE", "£(1,235)"]])).toEqual([
      [number(0.12345), number(0.2469), { kind: "day", day: "2026-04-03" }],
      [null, null, number(-1234.5)],
    ])
  })

  it("never gives what a formula came to again without the cells outside the range", async () => {
    const sheet = `<row r="1"><c r="A1"><f>H1*2</f><v>0</v></c><c r="B1" t="e"><f>#REF!*2</f><v>#REF!</v></c><c r="C1"><f>H1</f><v>0</v></c><c r="D1"><f>1/3</f><v>0.33333333333333331</v></c></row>`
    expect(await storedCells(copiedWorkbook(sheet), [["6.9", "14.3", "-", "0.3"]])).toEqual([[null, null, null, number(0.3333333333333333)]])
  })

  it("gives a value the text cannot tell of where it was typed: a dash for nought, a column too narrow", async () => {
    expect(await storedCells(copiedWorkbook(`<row r="1"><c r="A1"><v>0</v></c><c r="B1"><v>1234567.5</v></c></row>`), [["-", "####"]])).toEqual([[number(0), number(1234567.5)]])
  })

  it("gives nothing where the workbook holds a hidden row its text leaves out", async () => {
    const row = (at: number, value: number) => `<row r="${at}"><c r="A${at}"><v>${value}</v></c></row>`
    expect(await storedCells(copiedWorkbook(row(1, 3.1) + row(2, 4.1) + row(3, 5.1)), [["3"], ["5"]])).toBeNull()
    // One at the end empty, so as many rows as the text has.
    expect(await storedCells(copiedWorkbook(row(1, 3.1) + row(2, 4.1)), [["3"], [""]])).toEqual([[number(3.1)], [number(4.1)]])
    expect(await storedCells(copiedWorkbook(row(1, 3.1) + row(2, 4.1) + row(3, 5.1)), [["3"], ["5"], [""]])).toBeNull()
  })

  it("counts days from 1904 where the workbook does", async () => {
    const sheet = `<row r="1"><c r="A1" s="2"><v>44653</v></c></row>`
    expect(await storedCells(copiedWorkbook(sheet, [], true), [["03/04/2026"]])).toEqual([[{ kind: "day", day: "2026-04-03" }]])
  })

  it("knows Excel's own HTML", () => {
    expect([fromExcel('<html xmlns:x="urn:schemas-microsoft-com:office:excel">'), fromExcel("<table>"), fromExcel("")]).toEqual([true, false, false])
  })
})
