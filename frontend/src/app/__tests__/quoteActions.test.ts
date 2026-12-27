/**
 * What a quote takes as it stands (specs/workbench, the store's table of actions by stage), as
 * the page offers it: what may be made of it at each stage, a bind, an undo and an archive, and
 * why not when it takes none.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { FormSpec, WorkbenchAppQuote } from "../../api/types"
import { dayText } from "../../utils/isoDate"
import { detailsTable, sheetForm } from "../../workbench/__tests__/fixtures"
import { amendBlock, archiveBlock, bindBlock, continueBlock, madeBlock, quoteKind, restoreBlock, takesAmendment, undoBlock, underSource, type Relation } from "../quoteActions"
import { appQuote, changeQuote, policyOf } from "./fixtures"

const RELATIONS: readonly Relation[] = ["duplicate", "renewal", "alternative", "mta", "cancellation"]
/** Why each relation is ruled out of `quote`, those it takes left out. */
const ruledOut = (quote: WorkbenchAppQuote) => Object.fromEntries(RELATIONS.map((relation) => [relation, madeBlock(quote, relation)]).filter(([, why]) => why !== null))
const policy = (overrides: Partial<WorkbenchAppQuote> = {}) => appQuote({ reference: "ABC-1", ...overrides })

describe("madeBlock", () => {
  it.each([
    ["a draft", policy(), { mta: "Bind it first", cancellation: "Bind it first" }],
    ["a final quote", policy({ stage: "final" }), { mta: "Bind it first", cancellation: "Bind it first" }],
    [
      "an archived quote whose reference another has",
      policy({ archived: true, taken_by: 2 }),
      { alternative: "ABC-1 is now used by ABC-1/2", mta: "Bind it first", cancellation: "Bind it first" },
    ],
    ["the bound option", policy({ stage: "bound" }), { alternative: "ABC-1/1 is bound" }],
    [
      "another option than the bound one",
      policy({ option: 2, bound_option: 1, current_option: 1 }),
      { renewal: "ABC-1/1 is bound", alternative: "ABC-1/1 is bound", mta: "ABC-1/1 is bound", cancellation: "ABC-1/1 is bound" },
    ],
    [
      "the bound option once an MTA is actioned",
      policy({ stage: "bound", current_option: 3 }),
      { renewal: "ABC-1/3 is actioned", alternative: "ABC-1/1 is bound", mta: "ABC-1/3 is actioned", cancellation: "ABC-1/3 is actioned" },
    ],
    ["an MTA at quote", changeQuote(), { renewal: "Action it first", mta: "ABC-1/1 is bound", cancellation: "ABC-1/1 is bound" }],
    [
      "an MTA out of date",
      changeQuote({ current_option: 3, out_of_date: "ABC-1/3 was actioned since" }),
      { renewal: "Out of date: ABC-1/3 was actioned since", alternative: "Out of date: ABC-1/3 was actioned since", mta: "ABC-1/3 is actioned", cancellation: "ABC-1/3 is actioned" },
    ],
    ["the current MTA", changeQuote({ stage: "actioned", current_option: 2 }), { alternative: "ABC-1/1 is bound" }],
    [
      "a cancellation at quote",
      changeQuote({}, "cancellation"),
      { duplicate: "ABC-1/2 is a cancellation", renewal: "Action it first", alternative: "ABC-1/2 is a cancellation", mta: "ABC-1/1 is bound", cancellation: "ABC-1/1 is bound" },
    ],
    [
      "a cancellation actioned",
      changeQuote({ stage: "actioned", current_option: 2 }, "cancellation"),
      { duplicate: "ABC-1/2 is a cancellation", alternative: "ABC-1/2 is a cancellation", mta: "The policy is cancelled", cancellation: "The policy is cancelled" },
    ],
  ])("says what %s rules out", (_what, quote, why) => {
    expect(ruledOut(quote)).toEqual(why)
  })
})

describe("restoreBlock", () => {
  const renewed = (overrides: Partial<WorkbenchAppQuote> = {}) => policy({ option: 3, term: 2, relation: "renewal", source_reference: "ABC-1", source_option: 2, archived: true, ...overrides })
  it.each<[string, WorkbenchAppQuote[], string | null]>([
    ["an option of its own", [policy({ archived: true })], null],
    ["an MTA of the bound option", [changeQuote({ archived: true }), policy({ stage: "bound" })], null],
    ["an MTA of an option undone since", [changeQuote({ archived: true }), policy({ stage: "final" })], "ABC-1/1 was undone: bind it first"],
    ["an MTA of an MTA undone since", [changeQuote({ option: 3, source_option: 2, archived: true }), policy({ stage: "bound" }), changeQuote()], "ABC-1/2 was undone: action it first"],
    ["a renewal of an actioned MTA", [renewed(), policy({ stage: "bound" }), changeQuote({ stage: "actioned" })], null],
    ["a renewal of an MTA undone since", [renewed(), policy({ stage: "bound" }), changeQuote()], "ABC-1/2 was undone: action it first"],
    ["a renewal of an option no longer bound", [renewed({ option: 2, source_option: 1 }), policy({ stage: "final" })], null],
    [
      "an alternative of a renewal of an MTA undone since",
      [renewed({ option: 4, relation: "alternative", source_option: 3, renewed_from_reference: "ABC-1", renewed_from_option: 2 }), policy({ stage: "bound" }), changeQuote(), renewed()],
      "ABC-1/2 was undone: action it first",
    ],
    ["a renewal of another reference", [renewed({ option: 1, source_reference: "XYZ-2" }), changeQuote()], null],
    ["one whose reference another quote has", [policy({ archived: true, taken_by: 2 }), policy({ option: 2 })], "ABC-1 is now used by ABC-1/2"],
  ])("says of %s what it needs first", (_what, quotes, why) => {
    const { entries } = policyOf(quotes)
    expect(restoreBlock(entries[0], entries)).toBe(why)
  })
})

it("continues a reference while no other quote has it and its next term is not bound", () => {
  expect([policy(), policy({ taken_by: 2 }), policy({ stage: "bound", next_bound: 3 })].map(continueBlock)).toEqual([null, "ABC-1 is now used by ABC-1/2", "ABC-1/3 is bound for the next term"])
})

it("undoes the current version alone, and archives none that a policy stands by", () => {
  const bound = policy({ stage: "bound" })
  expect([undoBlock(bound), undoBlock({ ...bound, current_option: 2 }), undoBlock({ ...bound, next_bound: 3 })]).toEqual([null, "ABC-1/2 is actioned", "ABC-1/3 is bound for the next term"])
  expect([policy(), changeQuote(), bound, changeQuote({ stage: "actioned" })].map(archiveBlock)).toEqual([null, null, "ABC-1/1 is bound", "ABC-1/2 is actioned"])
})

it("reads what a quote is, and which are made under their source's reference", () => {
  expect([quoteKind(appQuote()), quoteKind(changeQuote()), quoteKind(changeQuote({}, "cancellation"))]).toEqual(["quote", "mta", "cancellation"])
  expect(RELATIONS.filter((relation) => underSource({ relation }))).toEqual(["alternative", "mta", "cancellation"])
  expect(underSource({ relation: "renewal", continues: true })).toBe(true)
  expect(underSource(null)).toBe(false)
})

describe("amendBlock", () => {
  const NOW = "2026-11-11T10:00:00+00:00"
  beforeEach(() => vi.useFakeTimers({ now: Date.parse(NOW) }))
  afterEach(() => vi.useRealTimers())

  it.each<[string, number, string | null, string | null]>([
    ["with some of its days left", 30, "2026-10-12T10:00:01+00:00", null],
    ["once they have passed", 30, "2026-10-12T10:00:00+00:00", "ABC-1/1 was bound more than 30 days ago: make an MTA instead"],
    ["once its one day has", 1, "2026-11-10T10:00:00+00:00", "ABC-1/1 was bound more than 1 day ago: make an MTA instead"],
    ["where the project gives none", 0, NOW, "ABC-1/1 is bound: make an MTA instead"],
    ["bound no one knows when", 30, null, "ABC-1/1 is bound: make an MTA instead"],
  ])("says whether a bound quote is amended %s", (_case, amend_days, locked_at, why) => {
    expect(amendBlock({ amend_days }, policy({ stage: "bound", locked_at }))).toBe(why)
  })

  it("names what a bound quote's term stands at first, and rules out no final quote", () => {
    expect(amendBlock({ amend_days: 0 }, policy({ stage: "bound", current_option: 2 }))).toBe("ABC-1/2 is actioned")
    expect(amendBlock({ amend_days: 0 }, policy({ stage: "final", bound_option: 2, current_option: 2 }))).toBeNull()
    // Until the form is read the server alone answers.
    expect(amendBlock(null, policy({ stage: "bound", locked_at: null }))).toBeNull()
  })

  it("is asked of a final and a bound quote alone", () => {
    const quotes = [policy(), policy({ stage: "final" }), policy({ stage: "bound" }), policy({ stage: "declined" }), changeQuote(), changeQuote({ stage: "actioned" })]
    expect(quotes.map(takesAmendment)).toEqual([false, true, true, false, false, false])
  })
})

describe("bindBlock", () => {
  const dated = (inception_date: string | null, expiry_date: string | null, overrides: Partial<WorkbenchAppQuote> = {}) =>
    appQuote({ stage: "final", details: { ...appQuote().details, inception_date, expiry_date }, ...overrides })

  it.each([
    ["both dates in order", dated("2026-11-01", "2027-10-31"), null],
    ["a policy of one day", dated("2026-11-01", "2026-11-01"), null],
    ["no expiry", dated("2026-11-01", null), "The quote has no Expiry date: amend it first"],
    ["neither date", dated(null, null), "The quote has no Inception date or Expiry date: amend it first"],
    ["an expiry before the inception", dated("2026-11-01", "2026-10-31"), "The quote's Inception date is after its Expiry date: amend it first"],
    ["another option bound", dated("2026-11-01", "2027-10-31", { bound_option: 2 }), "Q-000001/2 is bound already"],
    ["the term before with none bound", dated("2026-11-01", "2027-10-31", { term: 2 }), "Bind an option of term 1 first"],
    ["the first day the term before does not cover", dated("2026-11-01", "2027-10-31", { term: 2, earliest_inception: "2026-11-01" }), null],
    ["a day the term before covers", dated("2026-11-01", "2027-10-31", { term: 2, earliest_inception: "2026-11-02" }), `The quote's Inception date is before ${dayText("2026-11-02")}, the first day the term before it does not cover: amend it first`],
  ])("reads whether a final quote can be bound: %s", (_case, quote, why) => {
    expect(bindBlock(null, quote)).toBe(why)
  })

  it("binds no policy from a day to itself where cover ends as the expiry date starts", () => {
    const form: FormSpec = { ...sheetForm(), cover_ends: "start_of_day" }

    expect(bindBlock(form, dated("2026-11-01", "2026-11-01"))).toBe("The quote's Inception date is on its Expiry date: amend it first")
    expect(bindBlock(form, dated("2026-11-01", "2026-11-02"))).toBeNull()
  })

  it("names each date as the form labels it", () => {
    const details = detailsTable()
    const form = { ...sheetForm(), schema: { tables: [{ ...details, inputs: details.inputs.map((column) => (column.name === "expiry_date" ? { ...column, label: "Ends" } : column)) }] } }

    expect(bindBlock(form, dated("2026-11-01", null))).toBe("The quote has no Ends: amend it first")
  })
})
