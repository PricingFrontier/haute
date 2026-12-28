/**
 * What the underwriter app works out of an amendment (specs/workbench, Amend): the price its
 * sheets show, the one agreed while only the rates have moved; why Apply is off; what this
 * browser keeps of one, apart from a draft, and puts back; what is asked before one is made; and
 * what one did, in words.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import type { FormSpec, WorkbenchAppAmendmentCheck, WorkbenchAppQuoteChanged } from "../../api/types"
import type { PricedQuote } from "../../api/workbench"
import type { QuotePricer, SamplePrice } from "../../stores/useWorkbenchPricingStore"
import { shownChecks } from "../../utils/quoteChecks"
import { inputRowLayout } from "../../utils/sheetRowAlignment"
import { withPresetRows } from "../../utils/sheetValues"
import { columnKey } from "../../utils/sheetVisibility"
import { transactionTable, column, detailsTable, indexColumn, sheetForm, table } from "../../workbench/__tests__/fixtures"
import { withGridCells } from "../../workbench/sheet/gridCells"
import { amendmentKey, amendmentPricer, amendmentQuestion, applyBlock, changeText, keptSheets, keptText, readAmendment, restored, withoutRowKeys, type AmendmentDraft } from "../amending"
import { draftKey, readDraft, valuesKey, writeDraft, writeKept, type Values } from "../quoteValues"
import { charging } from "./fixtures"

const named = (form: FormSpec, name: string) => form.schema.tables.find((each) => each.name === name)!

/** Sheets with Haute's own tables, the policy, the equipment, whose rows hold no output, items priced by an index typed, perils priced a row to each value and locations priced by their number. */
function amendedForm(): FormSpec {
  const form = sheetForm()
  form.schema.tables.unshift(detailsTable(), transactionTable())
  form.schema.tables.push(
    table("items", { rows: "many", inputs: [indexColumn("item_id", "typed"), column("note")], outputs: [column("premium", { type: "float", label: "Premium", number_format: "currency_gbp", decimal_places: 0 })] }),
    table("perils", { rows: "many", inputs: [column("peril", { index: "values", options: ["AOP", "FLOOD", "EQ"], options_source: { file: "perils.csv", column: "peril" } }), column("clause")], outputs: [column("rate", { type: "float" })] }),
    table("locations", { rows: "many", inputs: [indexColumn("location", "numbered"), column("address")], outputs: [column("charge", { type: "float" })] }),
  )
  return form
}

const OPENED: Values = {
  quote_details: [{ quote_name: "Fleet", inception_date: "2026-01-01", expiry_date: "2026-12-31" }],
  policy: [{ state: "NY", year: "2020" }],
  equipment: [{ $row: "1", item: "Crane", value: "100" }, { $row: "2", item: "Lift" }],
  items: [{ $row: "7", item_id: "7", note: "a" }, { $row: "9", item_id: "9", note: "b" }],
  perils: [{ $row: "EQ", peril: "EQ", clause: "x" }, { $row: "AOP", peril: "AOP" }],
  locations: [{ $row: "1", address: "1 High St" }, { $row: "2", address: "2 High St" }],
}

afterEach(() => window.localStorage.clear())

describe("the price an amendment's sheets show", () => {
  const form = amendedForm()
  /** What a pricing answers: `premium` and `fee`, and a technical premium only it holds. */
  const at = (premium: number | null, fee = 0, technical = 0): PricedQuote => ({
    tables: { transaction_details: [{ full_term_premium: premium, fee }], rating: [{ technical }] },
    sample: {},
    row_numbers: {},
    charge: charging(premium, "quote", { fee: { before: null, after: fee, worked_out: fee, why: null, charged: fee } }),
  })
  const agreed: SamplePrice = { basis: "agreed", ...at(100) }
  /** The pricer over an app that prices `OPENED` at `today`, and anything else at `changed`. */
  const over = (today: () => Promise<PricedQuote>, changed: PricedQuote) => {
    const app = vi.fn<QuotePricer>((_, values) => (values === OPENED ? today() : Promise.resolve(changed)))
    return { app, price: amendmentPricer(app, OPENED, agreed) }
  }
  const typed: Values = { ...OPENED, policy: [{ state: "CA", year: "2020" }] }
  const { basis: _, ...priced } = agreed
  const kept = { ...priced, breaks: [] }

  it("is the new one where what is typed moves the premium or the fee, on today's rates as on any", async () => {
    for (const changed of [at(120), at(100, 5), at(null)]) {
      expect(await over(async () => at(100), changed).price(form, typed)).toBe(changed)
      expect(await over(async () => at(110), changed).price(form, typed)).toBe(changed)
    }
  })

  it("is the one agreed where only the rates have moved it, the quote as it is stored priced once to tell", async () => {
    const { app, price } = over(async () => at(110), at(110, 0, 7))

    expect(await price(form, typed)).toEqual(kept)
    expect(await price(form, { ...typed, equipment: [] })).toEqual(kept)
    // What was typed gone again, too.
    expect(await price(form, { ...OPENED })).toEqual(kept)

    expect(app.mock.calls.filter(([, values]) => values === OPENED)).toHaveLength(1)
  })

  it("is shown with the checks the changes break, and none that only the rates did", async () => {
    const checked = amendedForm()
    checked.schema.tables.push(table("rating", { outputs: [column("in_appetite", { type: "bool", validation: true }), column("in_authority", { type: "bool", validation: true })] }))
    named(checked, "items").outputs.push(column("insurable", { type: "bool", validation: true }))
    /** A pricing at `premium`, and whether the policy is in appetite, in authority, and items 7 and 9 insurable. */
    const passing = (premium: number, appetite: boolean, authority: boolean, seven: boolean, nine: boolean): PricedQuote => ({
      ...at(premium),
      tables: { ...at(premium).tables, rating: [{ in_appetite: appetite, in_authority: authority }], items: [{ item_id: "7", insurable: seven }, { item_id: "9", insurable: nine }] },
    })
    const app: QuotePricer = async (_, values) => (values === OPENED ? passing(110, true, false, true, false) : passing(110, false, false, false, false))

    const shown = await amendmentPricer(app, OPENED, { basis: "agreed", ...passing(100, true, true, true, true) })(checked, typed)

    expect(shown.charge?.premium.charged).toBe(100)
    const failing = shownChecks(checked, typed, shown).filter(({ kind, passed }) => kind === "validation" && !passed)
    expect(failing.map((check) => [check.column, check.rows])).toEqual([["insurable", ["7"]], ["in_appetite", []]])
  })

  it("is its own where it charges what was agreed, with nothing more to price", async () => {
    const same = at(100, 0, 7)
    const { app, price } = over(async () => at(110), same)
    expect(await price(form, typed)).toBe(same)
    expect(app).toHaveBeenCalledOnce()
  })

  it.each<[string, Values, boolean]>([
    ["a cell of a priced row", { items: [{ $row: "7", item_id: "7", note: "changed" }, OPENED.items[1]] }, true],
    ["a row of a table without outputs", { equipment: [{ item: "Hoist" }] }, true],
    ["a blank row beside the priced ones", { items: [...OPENED.items, {}], perils: [...OPENED.perils, { peril: "" }] }, true],
    ["a priced row under the index it had, typed again", { items: [{ item_id: "9" }, OPENED.items[0]] }, true],
    ["a priced row added", { items: [...OPENED.items, { item_id: "8" }] }, false],
    ["a priced row taken off", { items: OPENED.items.slice(1) }, false],
    ["a priced row given another index", { items: [{ ...OPENED.items[0], item_id: "8" }, OPENED.items[1]] }, false],
    ["a row of a value priced since", { perils: [...OPENED.perils, { peril: "FLOOD", clause: "y" }] }, false],
    ["a numbered row taken off from above another", { locations: OPENED.locations.slice(1) }, false],
  ])("stands only over the rows it is of: %s", async (_name, changes, stands) => {
    const changed = at(110)
    expect(await over(async () => at(110), changed).price(form, { ...OPENED, ...changes })).toEqual(stands ? kept : changed)
  })

  it("is the new one while the quote as it is stored has no price, which is asked for again", async () => {
    const today = vi.fn<() => Promise<PricedQuote>>().mockRejectedValueOnce(new Error("Busy")).mockResolvedValue(at(110))
    const changed = at(110)
    const { price } = over(today, changed)
    expect(await price(form, typed)).toBe(changed)
    expect(await price(form, typed)).toEqual(kept)
  })

  it("is none where the app gives none", async () => {
    const price = amendmentPricer(() => Promise.reject(new Error("The pipeline failed.")), OPENED, agreed)
    await expect(price(form, typed)).rejects.toThrow("The pipeline failed.")
  })
})

describe("applyBlock", () => {
  const form = amendedForm()
  const changed: Values = { ...OPENED, policy: [{ state: "CA", year: "2020" }] }
  const block = (values: Values) => applyBlock(form, values, valuesKey(values) !== valuesKey(OPENED))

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

  it("unticks no renewal made with Renew, naming it as left out", () => {
    const opened: Values = { ...OPENED, quote_details: [{ ...OPENED.quote_details[0], is_renewal: true }] }
    const unticked: Values = { ...opened, quote_details: [{ ...opened.quote_details[0], is_renewal: false }] }
    const back = (renews: boolean) => restored(form, opened, kept(unticked, { opened }), renews)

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

  it("puts the rows of a priced table back as any other's, and none of the quote's name", () => {
    const typed: Values = { ...OPENED, items: [{ ...OPENED.items[1], item_id: "8" }, { item_id: "4", note: "new" }], quote_details: [{ ...OPENED.quote_details[0], quote_name: "Other", expiry_date: "2027-01-31" }] }

    const back = restored(form, OPENED, kept(typed))

    expect(back.values).toEqual({ ...typed, quote_details: [{ ...OPENED.quote_details[0], expiry_date: "2027-01-31" }] })
    expect(back.dropped).toHaveLength(1)
  })

  it("shows on any sheets everything typed on any others, or names it, and nothing nobody typed", () => {
    const single = amendedForm()
    single.schema.tables.push(table("crew", { inputs: [column("berth"), column("name")] }))
    const kinds = { typed: crewed("typed"), numbered: since, values: crewed("values", ["1", "99", "2"]), other: crewed("values", ["2", "7", "99"]), single, none: amendedForm() }
    type Kind = keyof typeof kinds
    /** The crew as the sheets of `kind` open them: of a table of values, those allowed, and of one of one row, that row. */
    const opens = (kind: Kind): Values => {
      if (kind === "none") return OPENED
      if (kind === "single") return { ...OPENED, crew: [{ berth: "1", name: "Al" }] }
      return kind === "other" ? { ...OPENED, crew: [two] } : are
    }
    const edits: Record<Exclude<Kind, "none">, Values["crew"][]> = {
      typed: [[one, two], [{ ...one, name: "Ed" }, two], [{ ...one, name: "" }, two], [one, { ...two, berth: "3" }], [two], [two, one], [{ berth: "99", name: "Di" }, one, two], [{ ...two, name: "Ed" }, { berth: "7", name: "Di" }]],
      numbered: [[one, two], [{ ...one, name: "Ed" }, two], [two], [two, one], [one, { name: "Di" }, two], [one, two, { name: "Di" }]],
      values: [[one, two], [{ ...one, name: "Ed" }, two], [one, { berth: "99", name: "Di" }, { ...two, name: "" }]],
      other: [[two], [{ ...two, name: "Ed" }, { berth: "7", name: "Di" }], [{ berth: "99", name: "Di" }, two]],
      single: [[{ berth: "1", name: "Al" }], [{ berth: "5", name: "" }]],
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
  const premium = change({ table: "transaction_details", column: "full_term_premium", before: "100", after: "120" })
  const fee = change({ table: "transaction_details", column: "fee", before: "5", after: "10" })

  it.each([
    [change({ column: "state", before: "NY", after: "CA" }), "policy · State: NY → CA"],
    [change({ table: "equipment", row: "2", column: "item", before: null, after: "Hoist" }), "equipment row 2 · Item: blank → Hoist"],
    [change({ table: "equipment", row: "3", added: { item: "Hoist", value: "5" } }), "equipment row 3 added: Item Hoist, Value 5"],
    [change({ table: "equipment", row: "1", removed: {} }), "equipment row 1 taken off: blank"],
    // Alike as its format shows them, so each is shown whole.
    [change({ table: "items", row: "7", column: "premium", before: "100.1", after: "100.2" }), "items row 7 · Premium: 100.1 → 100.2"],
    // A column the form has lost since.
    [change({ column: "old_name", before: true, after: false }), "policy · Old name: Yes → No"],
    // What the quote charges, by its column alone.
    [premium, "Full-term premium: 100.00 → 120.00"],
  ])("says what was changed", (made, said) => {
    expect(changeText(form, made).toLowerCase()).toBe(said.toLowerCase())
  })

  it("says what a premium was kept at, and what it came to", () => {
    expect(keptText(form, premium)).toBe("Full-term premium kept at 100.00, priced at 120.00")
  })

  const check = (made: Partial<WorkbenchAppAmendmentCheck>): WorkbenchAppAmendmentCheck => ({ charges: [], fails: [], problem: null, ways: ["change", "keep"], confirm: "asked", ...made })

  it.each<[string, Partial<WorkbenchAppAmendmentCheck>, object]>([
    ["whether to change the premium or keep it", { charges: [premium] }, { title: "Change the premium of M-1/1?", list: ["Full-term premium: 100.00 → 120.00"], confirm: "Change the premium", other: "Keep the premium" }],
    ["of the fee alone", { charges: [fee] }, { title: "Change the fee of M-1/1?", confirm: "Change the fee", other: "Keep the fee" }],
    ["of both, with what then fails", { charges: [premium, fee], fails: ["policy.Year must be from 1990 to 2030"] }, { title: "Change the premium and fee of M-1/1?", list: ["Full-term premium: 100.00 → 120.00", "Fee: 5.00 → 10.00", "policy.Year must be from 1990 to 2030"], other: "Keep the premium and fee" }],
    ["to change it, where it cannot be kept", { charges: [premium], ways: ["change"] }, { confirm: "Change the premium", other: undefined }],
    ["to keep it, where it cannot be changed", { charges: [premium], ways: ["keep"] }, { title: "Keep the premium of M-1/1?", confirm: "Keep the premium", other: undefined }],
    ["to keep it, with no price", { problem: "The pipeline failed.", ways: ["keep"] }, { title: "Keep the premium of M-1/1?", list: ["No price with these changes: The pipeline failed."], confirm: "Keep the premium" }],
    ["to go on, where the premium stands and something fails", { fails: ["policy.Year needs a value"], ways: ["change"] }, { title: "Amend M-1/1?", list: ["policy.Year needs a value"], confirm: "Apply", other: undefined }],
  ])("asks %s, for a reason", (_, made, asked) => {
    const question = amendmentQuestion(form, "M-1/1", check(made))
    expect({ other: undefined, ...question }).toMatchObject(asked)
    expect(question.reason).toEqual({ label: "Reason" })
  })
})
