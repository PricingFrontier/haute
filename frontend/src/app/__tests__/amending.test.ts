/**
 * What the underwriter app works out of an amendment (specs/workbench, Amend): the cells
 * its sheets lock and the tables whose rows stand; the cells held to their columns' rules; why
 * Apply is off; what this browser keeps of one, apart from a draft, and puts back; and what one
 * changed and was warned of, in words.
 */
import { afterEach, describe, expect, it } from "vitest"
import type { FormSpec, WorkbenchAppAmendmentWarning, WorkbenchAppQuoteChanged } from "../../api/types"
import { inputRowLayout } from "../../utils/sheetRowAlignment"
import { withPresetRows } from "../../utils/sheetValues"
import { columnKey } from "../../utils/sheetVisibility"
import { transactionTable, column, detailsTable, indexColumn, sheetForm, table } from "../../workbench/__tests__/fixtures"
import { withGridCells } from "../../workbench/sheet/gridCells"
import { applyBlock, changeText, amendmentKey, amendingSheets, keptSheets, readAmendment, restored, warningTexts, withoutRowKeys, type AmendmentDraft } from "../amending"
import { draftKey, readDraft, valuesKey, writeDraft, writeKept, type Values } from "../quoteValues"

const named = (form: FormSpec, name: string) => form.schema.tables.find((each) => each.name === name)!

/** Sheets with Haute's own tables, the policy, the equipment, whose rows hold no output, items priced by an index typed, and perils priced a row to each value. */
function amendedForm(): FormSpec {
  const form = sheetForm()
  form.schema.tables.unshift(detailsTable(), transactionTable())
  form.schema.tables.push(
    table("items", { rows: "many", inputs: [indexColumn("item_id", "typed"), column("note")], outputs: [column("premium", { type: "float", label: "Premium", number_format: "currency_gbp", decimal_places: 0 })] }),
    table("perils", { rows: "many", inputs: [column("peril", { index: "values", options: ["AOP", "FLOOD", "EQ"], options_source: { file: "perils.csv", column: "peril" } }), column("clause")], outputs: [column("rate", { type: "float" })] }),
  )
  return form
}

const OPENED: Values = {
  quote_details: [{ quote_name: "Fleet", inception_date: "2026-01-01", expiry_date: "2026-12-31" }],
  policy: [{ state: "NY", year: "2020" }],
  equipment: [{ $row: "1", item: "Crane", value: "100" }, { $row: "2", item: "Lift" }],
  items: [{ $row: "7", item_id: "7", note: "a" }, { $row: "9", item_id: "9", note: "b" }],
  perils: [{ $row: "EQ", peril: "EQ", clause: "x" }, { $row: "AOP", peril: "AOP" }],
}

afterEach(() => window.localStorage.clear())

describe("amendingSheets", () => {
  it("locks what the app sets, the quote's name and dates, what a change is and a priced table's typed index, and nothing else", () => {
    const { locked, fixedRows } = amendingSheets(amendedForm(), OPENED)
    for (const name of ["quote_reference", "quote_name", "inception_date", "expiry_date"]) expect(locked.has(columnKey("quote_details", name)), name).toBe(true)
    for (const name of ["transaction_type", "effective_date", "rates_basis", "rating_date", "cancelled_from_inception", "cancellation_reason"]) {
      expect(locked.has(columnKey("transaction_details", name)), name).toBe(true)
    }
    expect(locked.has(columnKey("items", "item_id"))).toBe(true)
    expect([columnKey("items", "note"), columnKey("policy", "state"), columnKey("equipment", "row_number"), columnKey("perils", "peril"), columnKey("quote_details", "insured")].filter((key) => locked.has(key))).toEqual([])
    expect([...fixedRows]).toEqual(["items", "perils"])
  })

  it("locks that it is a renewal in a term after its reference's first alone", () => {
    const renewal = columnKey("quote_details", "is_renewal")
    expect([false, true].map((laterTerm) => amendingSheets(amendedForm(), OPENED, laterTerm).locked.has(renewal))).toEqual([false, true])

  })

  it("locks what the entry charges, a fee typed on it among them, which only pricing it again changes", () => {
    const form = amendedForm()
    form.schema.tables.splice(1, 1, transactionTable({ inputs: [column("laid_up_days", { type: "int" })] }))
    const { locked } = amendingSheets(form, OPENED)
    for (const name of ["fee", "premium_override", "premium_charged", "refund_fees", "total_charged"]) expect(locked.has(columnKey("transaction_details", name)), name).toBe(true)
    // The project's own column charges nothing, so it is changed as any other table's is.
    expect(locked.has(columnKey("transaction_details", "laid_up_days"))).toBe(false)
  })

  it("takes any rows of a table without outputs, and a priced one's own rows alone", () => {
    const { takesRows } = amendingSheets(amendedForm(), OPENED)
    const [seven, nine] = OPENED.items

    expect(takesRows("equipment", [{ item: "New" }])).toBe(true)
    expect(takesRows("items", [{ ...seven, note: "changed" }, nine])).toBe(true)
    expect(takesRows("items", [seven])).toBe(false)
    expect(takesRows("items", [nine, seven])).toBe(false)
    expect(takesRows("items", [seven, nine, {}])).toBe(false)
    expect(takesRows("items", [seven, { item_id: "9", note: "b" }])).toBe(false)
  })

  it("takes nothing typed in a gap between a priced table's numbered rows", () => {
    const form = amendedForm()
    form.schema.tables.push(table("locations", { rows: "many", inputs: [indexColumn("location", "numbered"), column("address")], outputs: [column("charge", { type: "float" })] }))
    const [first, third] = [{ $row: "1", address: "1 High St" }, { $row: "3", address: "3 High St" }]
    const { takesRows } = amendingSheets(form, { ...OPENED, locations: [first, {}, third] })

    expect(takesRows("locations", [first, {}, { ...third, address: "33 High St" }])).toBe(true)
    expect(takesRows("locations", [first, { address: "2 High St" }, third])).toBe(false)
  })

  it("takes the rows an index of values places, in its order, a value allowed since among them only while blank", () => {
    const { takesRows } = amendingSheets(amendedForm(), OPENED)
    const [eq, aop] = OPENED.perils

    expect(takesRows("perils", [aop, { peril: "FLOOD" }, { ...eq, clause: "y" }])).toBe(true)
    expect(takesRows("perils", [aop, { peril: "FLOOD", clause: "new" }, eq])).toBe(false)
    expect(takesRows("perils", [aop, { peril: "FLOOD" }])).toBe(false)
  })

  it("holds to its rules a cell that is changed, one of a row added, and one the sheets hid as they were opened", () => {
    const { held } = amendingSheets(amendedForm(), OPENED)
    expect(held("policy", { state: "NY", year: "20" }, "year")).toBe(true)
    expect(held("policy", { state: "NY", year: "20" }, "state")).toBe(false)
    // Told by the row it is stored as, wherever it now is.
    expect(held("equipment", { $row: "2", item: "Lift" }, "item")).toBe(false)
    expect(held("equipment", { item: "Lift" }, "item")).toBe(true)

    const form = amendedForm()
    form.pages[0].sections[0].widgets[0].show_when = { match: "all", conditions: [{ table: "policy", column: "year", op: "equals", values: ["1900"], field: null, days: 0 }] }
    expect(amendingSheets(form, OPENED).held("policy", { state: "NY", year: "1900" }, "state")).toBe(true)
  })
})

describe("applyBlock", () => {
  const form = amendedForm()
  const changed: Values = { ...OPENED, policy: [{ state: "CA", year: "2020" }] }
  const block = (values: Values) => applyBlock(form, values, valuesKey(OPENED))

  it("asks for a change, and then nothing", () => {
    expect(block(OPENED)).toBe("Nothing is changed yet")
    expect(block(changed)).toBeNull()
  })

  it("names a typed index with a problem first", () => {
    expect(block({ ...OPENED, items: [{ $row: "7", item_id: "9" }, { $row: "9", item_id: "9" }] })).toMatch(/item/i)
  })
})

describe("an amendment kept in this browser", () => {
  const form = amendedForm()
  /** `values` as this browser keeps them, typed on the sheets of `on`, opened with `opened`. */
  const kept = (values: Values, { on = form, opened = OPENED, ...extra }: Partial<AmendmentDraft> & { on?: FormSpec } = {}): AmendmentDraft => ({
    ...keptSheets(on, opened, values), contents: 1, keptAt: "2026-10-12T09:00:00Z", pending: null, ...extra,
  })

  it("is kept apart from a draft of the same quote, and only read whole", () => {
    const [amendment, draft] = [amendmentKey("motor", "ana", "Q-1/1"), draftKey("motor", "ana", "Q-1/1")]
    writeKept(amendment, kept(OPENED))
    expect(readDraft(draft)).toBeNull()
    expect(readAmendment(amendment)).toEqual(kept(OPENED))

    writeDraft(draft, { values: {}, version: 1, places: {}, keptAt: "", pending: null })
    expect(readAmendment(draft)).toBeNull()
  })

  it("puts back the cells typed, the rows added and the rows taken off, and nothing else", () => {
    const typed: Values = {
      ...OPENED,
      policy: [{ state: "", year: "2020" }],
      equipment: [{ item: "Winch", hired: false }, { $row: "2", item: "Hoist" }],
    }
    // What nobody typed reads otherwise on the sheets of now: they are right.
    const opened: Values = { ...OPENED, policy: [{ state: "NY", year: "2020.0" }], quote_details: [{ ...OPENED.quote_details[0], assignee: "jo" }] }
    const since = amendedForm()
    named(since, "equipment").inputs.push(column("hired", { type: "bool" }))

    const back = restored(since, opened, kept(typed))

    expect(back.values).toEqual({ ...opened, policy: [{ state: "", year: "2020.0" }], equipment: typed.equipment })
    expect(back.dropped).toEqual([])
  })

  it("unticks no renewal in a term after its reference's first, naming it as left out", () => {
    const opened: Values = { ...OPENED, quote_details: [{ ...OPENED.quote_details[0], is_renewal: true }] }
    const unticked: Values = { ...opened, quote_details: [{ ...opened.quote_details[0], is_renewal: false }] }
    const back = (laterTerm: boolean) => restored(form, opened, kept(unticked, { opened }), laterTerm)

    expect(back(false)).toEqual({ values: unticked, dropped: [] })
    expect(back(true).values).toEqual(opened)
    expect(back(true).dropped).toHaveLength(1)
  })

  it("leaves as it is stored a row the sheets have gained", () => {
    const flood = { $row: "FLOOD", peril: "FLOOD", clause: "As agreed" }
    const [eq, aop] = OPENED.perils
    const typed: Values = { ...OPENED, perils: [{ ...eq, clause: "y" }, aop] }

    const back = restored(form, { ...OPENED, perils: [aop, flood, eq] }, kept(typed))

    expect(back.values.perils).toEqual([aop, flood, { ...eq, clause: "y" }])
    expect(back.dropped).toEqual([])
  })

  /** The sheets with a crew, a table without outputs, its rows told apart by a berth: typed, numbered or of `options`. */
  const crewed = (index: "typed" | "numbered" | "values", options: string[] = []) => {
    const sheets = amendedForm()
    const berth = index === "values" ? column("berth", { type: "int", index, options, options_source: { file: "berths.csv", column: "berth" } }) : column("berth", { type: "int", index })
    sheets.schema.tables.push(table("crew", { rows: "many", inputs: [berth, column("name")] }))
    return sheets
  }
  const [two, one] = [{ $row: "2", berth: "2", name: "Bo" }, { $row: "1", berth: "1", name: "Al" }]
  const since = crewed("numbered")
  const are: Values = { ...OPENED, crew: [one, two] }

  it("leaves the rows of a table nobody rearranged where the quote has them now", () => {
    // The index lost its allowed values, whose order its rows were in, so a row's place is now its number.
    const [on, were] = [crewed("values", ["2", "1"]), { ...OPENED, crew: [two, one] }]
    const elsewhere = restored(since, are, kept({ ...were, policy: [{ state: "CA", year: "2020" }] }, { on, opened: were }))
    expect(elsewhere).toEqual({ values: { ...are, policy: [{ state: "CA", year: "2020" }] }, dropped: [] })

    const cell = restored(since, are, kept({ ...were, crew: [{ ...two, name: "Cy" }, one] }, { on, opened: were }))
    expect(cell).toEqual({ values: { ...are, crew: [one, { ...two, name: "Cy" }] }, dropped: [] })
  })

  it("takes no row the sheets filled in for an allowed value as one added", () => {
    const on = crewed("values", ["1", "99", "2"])
    const crew = on.schema.tables.filter(({ name }) => name === "crew")
    // Typed as the grid types it: every allowed value then has its row.
    const held = withPresetRows(on.schema, are)
    const grid = { inputs: crew, held, layout: inputRowLayout(crew, held), start: 3 }
    const typed: Values = { ...are, ...withGridCells(grid, [{ table: "crew", row: 0, column: "name", value: "Ed" }]) }
    expect(typed.crew).toHaveLength(3)
    const draft = kept(typed, { on, opened: are })

    expect(restored(since, are, draft)).toEqual({ values: { ...are, crew: [{ ...one, name: "Ed" }, two] }, dropped: [] })
    expect(restored(amendedForm(), OPENED, draft).dropped).toEqual(["crew.name"])
  })

  it("puts a row added back among the others only while its place says what it did", () => {
    const on = crewed("typed")
    const crew = [one, { berth: "9", name: "Di" }, { ...two, berth: "3" }]
    const added = kept({ ...are, crew }, { on, opened: are })
    expect(restored(on, are, added)).toEqual({ values: { ...are, crew }, dropped: [] })

    // The index numbers its rows now: put between them, the row would take the second one's number.
    const back = restored(since, are, added)
    expect(back.values.crew).toEqual([one, two])
    expect(back.dropped).toEqual(["crew.berth", "crew.name"])
  })

  it("puts nothing under a value the sheets give no row, a stored row keeping its own", () => {
    const rekeyed = kept({ ...are, crew: [{ ...one, berth: "9" }, two] }, { on: crewed("typed"), opened: are })
    expect(restored(crewed("values", ["1", "2"]), are, rekeyed)).toEqual({ values: are, dropped: ["crew.berth"] })

    const filled = kept({ ...are, crew: [one, { berth: "99", name: "Di" }, two] }, { on: crewed("values", ["1", "99", "2"]), opened: are })
    expect(restored(crewed("values", ["99", "2", "1"]), are, filled)).toEqual({ values: { ...are, crew: [one, two, { berth: "99", name: "Di" }] }, dropped: [] })
    expect(restored(crewed("values", ["1", "2"]), are, filled)).toEqual({ values: are, dropped: ["crew.name"] })
  })

  it("puts back on a table priced since the cells typed alone, its rows and their index standing", () => {
    const priced = crewed("typed")
    priced.schema.tables.at(-1)?.outputs.push(column("cost", { type: "float" }))
    const back = (crew: Values["crew"]) => restored(priced, are, kept({ ...are, crew }, { on: crewed("typed"), opened: are }))

    expect(back([{ ...one, berth: "9", name: "Ed" }, two])).toEqual({ values: { ...are, crew: [{ ...one, name: "Ed" }, two] }, dropped: ["crew.berth"] })
    expect(back([one, two, { berth: "9", name: "Di" }])).toEqual({ values: are, dropped: ["crew.berth", "crew.name"] })
    expect(back([two])).toEqual({ values: are, dropped: ["crew"] })
  })

  it("shows on any sheets everything typed on any others, or names it, and nothing nobody typed", () => {
    const single = amendedForm()
    single.schema.tables.push(table("crew", { inputs: [column("berth"), column("name")] }))
    const priced = (sheets: FormSpec) => {
      sheets.schema.tables.at(-1)?.outputs.push(column("cost", { type: "float" }))
      return sheets
    }
    const values = ["1", "99", "2"]
    const kinds = {
      typed: crewed("typed"), numbered: since, values: crewed("values", values), other: crewed("values", ["2", "7", "99"]), single, none: amendedForm(),
      pricedTyped: priced(crewed("typed")), pricedNumbered: priced(crewed("numbered")), pricedValues: priced(crewed("values", values)),
    }
    type Kind = keyof typeof kinds
    /** The crew as the sheets of `kind` open them: of a table of values, those allowed, and of one of one row, that row. */
    const opens = (kind: Kind): Values => {
      if (kind === "none") return OPENED
      if (kind === "single") return { ...OPENED, crew: [{ berth: "1", name: "Al" }] }
      return kind === "other" ? { ...OPENED, crew: [two] } : are
    }
    const cell = [[{ ...one, name: "Ed" }, two]]
    const edits: Record<Exclude<Kind, "none">, Values["crew"][]> = {
      typed: [[one, two], [{ ...one, name: "Ed" }, two], [{ ...one, name: "" }, two], [one, { ...two, berth: "3" }], [two], [two, one], [{ berth: "99", name: "Di" }, one, two], [{ ...two, name: "Ed" }, { berth: "7", name: "Di" }]],
      numbered: [[one, two], [{ ...one, name: "Ed" }, two], [two], [two, one], [one, { name: "Di" }, two], [one, two, { name: "Di" }]],
      values: [[one, two], [{ ...one, name: "Ed" }, two], [one, { berth: "99", name: "Di" }, { ...two, name: "" }]],
      other: [[two], [{ ...two, name: "Ed" }, { berth: "7", name: "Di" }], [{ berth: "99", name: "Di" }, two]],
      single: [[{ berth: "1", name: "Al" }], [{ berth: "5", name: "" }]],
      pricedTyped: cell, pricedNumbered: cell, pricedValues: cell,
    }
    const cells = (row: Record<string, unknown> | undefined) => ["berth", "name"].map((name) => row?.[name] || "")
    for (const [told, typings] of Object.entries(edits) as [Exclude<Kind, "none">, Values["crew"][]][]) {
      for (const crew of typings) {
        for (const by of Object.keys(kinds) as Kind[]) {
          const said = `${JSON.stringify(crew)} typed on ${told}, put back on ${by}`
          const [was, now] = [opens(told).crew, opens(by).crew ?? []]
          const back = restored(kinds[by], opens(by), kept({ ...opens(told), crew }, { on: kinds[told], opened: opens(told) }))
          const { dropped } = back
          const shown = by === "none" ? [] : (withPresetRows(kinds[by].schema, back.values) as Values).crew
          for (const row of crew) {
            const stood = told === "single" ? was[0] : was.find((held) => held.$row === row.$row && "$row" in row)
            const typed = (["berth", "name"] as const).filter((cell) => (row[cell] || "") !== (stood?.[cell] || "") && !(cell === "berth" && kinds[told].schema.tables.at(-1)?.inputs[0].index === "values"))
            const at = by === "single" ? shown[0] : row.$row === undefined ? shown.find((held) => held.$row === undefined && typed.every((cell) => held[cell] === row[cell])) : shown.find((held) => held.$row === row.$row)
            for (const cell of typed) expect((at !== undefined && (at[cell] || "") === (row[cell] || "")) || dropped.includes(`crew.${cell}`), `${said}: ${cell}`).toBe(true)
          }
          // A stored row is there as it stands but for what was typed on it, unless it was taken off.
          for (const stands of now.filter((row) => row.$row !== undefined)) {
            const left = crew.find((row) => row.$row === stands.$row)
            const off = left === undefined && was.some((row) => row.$row === stands.$row)
            const at = shown.find((row) => row.$row === stands.$row)
            expect(at !== undefined || off, `${said}: row ${stands.$row}`).toBe(true)
            if (off && at !== undefined) expect(dropped, said).toContain("crew")
            for (const [place, value] of cells(at ?? stands).entries()) expect([cells(stands)[place], cells(left)[place]], said).toContain(value)
          }
          // A row moved where its place is its number is where it was put.
          const moved = told === "numbered" && was.some((row, at) => crew[at]?.$row !== row.$row)
          if (moved && crew.some((row, at) => row.$row !== shown[at]?.$row)) expect(dropped, said).toContain("crew")
          // The sheets take it, to be typed on and applied.
          const takes = amendingSheets(kinds[by], opens(by))
          if (by !== "none") expect(takes.takesRows("crew", shown), said).toBe(true)
          if (takes.locked.has(columnKey("crew", "berth"))) expect(shown.map((row) => row.berth), said).toEqual(now.map((row) => row.berth))
          // Kept as it now is and put back on the same sheets, it is the same.
          if (by !== "none") expect(restored(kinds[by], opens(by), kept({ ...back.values, crew: shown }, { on: kinds[by], opened: opens(by) })), said).toEqual({ values: back.values, dropped: [] })
        }
      }
    }
  })

  it("names of a table the sheets no longer have what was changed alone", () => {
    const without = amendedForm()
    const places = { [columnKey("crew", "name")]: "crew.name", [columnKey("crew", "berth")]: "crew.berth" }
    const lost = (crew: Values[string]) => restored(without, OPENED, kept({ ...are, crew }, { on: crewed("typed"), opened: are, places })).dropped

    expect(lost([two, one])).toEqual([])
    expect(lost([two, { ...one, name: "Ed" }])).toEqual(["crew.name"])
    expect(lost([one])).toEqual(["crew"])
  })

  it("leaves out a row the sheets no longer open, naming what was typed on it alone", () => {
    const [eq, aop] = OPENED.perils
    const typed: Values = { ...OPENED, perils: [{ ...eq, clause: "y" }, aop] }
    const places = { [columnKey("perils", "clause")]: "perils.clause", [columnKey("perils", "peril")]: "perils.peril" }

    const back = restored(form, { ...OPENED, perils: [aop] }, kept(typed, { places }))

    expect(back.values.perils).toEqual([aop])
    expect(back.dropped).toEqual(["perils.clause"])
    expect(restored(form, { ...OPENED, perils: [aop] }, kept(OPENED, { places })).dropped).toEqual([])
  })

  it("carries what the store keeps of a row outside the sheets as the quote has it now", () => {
    const was: Values = { ...OPENED, equipment: [{ $row: "1", $kept: '{"ledger":"A1","crew":"4"}', item: "Crane" }] }
    const typed: Values = { ...was, equipment: [{ ...was.equipment[0], item: "Hoist" }] }
    // The release has made the ledger an input.
    const since = amendedForm()
    named(since, "equipment").inputs.push(column("ledger"))
    const opened: Values = { ...OPENED, equipment: [{ $row: "1", $kept: '{"crew":"4"}', item: "Crane", ledger: "A1" }] }

    expect(restored(since, opened, kept(typed, { opened: was })).values.equipment).toEqual([{ $row: "1", $kept: '{"crew":"4"}', item: "Hoist", ledger: "A1" }])
  })

  it("clears nothing in a column the sheets have gained, and names what has no place on them", () => {
    const since = amendedForm()
    named(since, "policy").inputs = [column("state"), column("territory")]
    const opened: Values = { ...OPENED, policy: [{ state: "NY", territory: "North" }] }
    const places = { [columnKey("policy", "year")]: "policy.year" }

    const back = restored(since, opened, kept({ ...OPENED, policy: [{ state: "CA", year: "2021" }] }, { places }))
    expect(back.values.policy).toEqual([{ state: "CA", territory: "North" }])
    expect(back.dropped).toEqual(["policy.year"])

    // A year nobody typed has nothing to lose.
    expect(restored(since, opened, kept({ ...OPENED, policy: [{ state: "CA", year: "2020" }] }, { places })).dropped).toEqual([])
  })

  it("leaves no row saying which stored row it is once the sheets are the quote's again", () => {
    expect(JSON.stringify(withoutRowKeys(OPENED))).not.toContain("$row")
    expect(withoutRowKeys(OPENED).equipment).toEqual([{ item: "Crane", value: "100" }, { item: "Lift" }])
  })
})

describe("in words", () => {
  const form = amendedForm()
  const change = (made: Partial<WorkbenchAppQuoteChanged>): WorkbenchAppQuoteChanged => ({ table: "policy", row: null, column: null, before: null, after: null, added: null, removed: null, ...made })
  const warning = (made: Partial<WorkbenchAppAmendmentWarning>): WorkbenchAppAmendmentWarning => ({ kind: "output", table: "items", column: "premium", rows: [], more: 0, which: null, problem: null, ...made })

  it.each([
    [change({ column: "state", before: "NY", after: "CA" }), "policy · State: NY → CA"],
    [change({ table: "equipment", row: "2", column: "item", before: null, after: "Hoist" }), "equipment row 2 · Item: blank → Hoist"],
    [change({ table: "equipment", row: "3", added: { item: "Hoist", value: "5" } }), "equipment row 3 added: Item Hoist, Value 5"],
    [change({ table: "equipment", row: "1", removed: {} }), "equipment row 1 taken off: blank"],
    // Alike as its format shows them, so each is shown whole.
    [change({ table: "items", row: "7", column: "premium", before: "100.1", after: "100.2" }), "items row 7 · Premium: 100.1 → 100.2"],
    // A column the form has lost since.
    [change({ column: "old_name", before: true, after: false }), "policy · Old name: Yes → No"],
  ])("says what was changed", (made, said) => {
    expect(changeText(form, made).toLowerCase()).toBe(said.toLowerCase())
  })

  it("says each output that differs, each validation that fails and why there is no price", () => {
    expect(warningTexts(form, warning({ rows: [{ row: "7", stored: 1200, amended: 1350 }], more: 2 }))).toEqual([
      "items row 7 · Premium: £1,200 as stored, £1,350 as amended",
      "items · Premium: 2 more rows",
    ])
    const checked = amendedForm()
    named(checked, "items").outputs.push(column("ok", { type: "bool", validation: true, validation_message: "Refer to a senior" }))
    expect(warningTexts(checked, warning({ kind: "validation", column: "ok", rows: [{ row: "7", stored: true, amended: false }] }))[0]).toMatch(/^items row 7 · Ok: Refer to a senior$/i)
    expect(warningTexts(form, warning({ kind: "unpriced", table: null, column: null, which: "amended", problem: "The pipeline failed." }))).toEqual(["No price as amended: The pipeline failed."])
  })
})
