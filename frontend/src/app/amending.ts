/**
 * What the underwriter app works out of an amendment (specs/workbench, Amend): the price its
 * sheets show as it is typed; why Apply is off; what was typed kept in this browser until it is
 * applied or discarded, and put back; what is asked before one that moves the price is made; and
 * what one did, in words.
 */
import type { FormSpec, SchemaTable, WorkbenchAppAmendmentAnswer, WorkbenchAppAmendmentCheck, WorkbenchAppQuote, WorkbenchAppQuoteChanged, WorkbenchAppQuoteAmendRequest } from "../api/types"
import type { PricedQuote } from "../api/workbench"
import type { QuestionAsked } from "../stores/useQuestionStore"
import type { QuotePricer, SamplePrice } from "../stores/useWorkbenchPricingStore"
import { canonicalJson } from "../utils/canonicalJson"
import { bothTexts, cellPlace, columnLabel, columnOf, rowText, valueText } from "../utils/changeWords"
import { checkedPrice, newlyFailing, quoteChecks } from "../utils/quoteChecks"
import { hasInputs, tableIndex, TRANSACTION_NAME } from "../utils/quoteIdentity"
import { indexKey, isStoredRow, isTyping, KEPT_KEY, ROW_KEY, rowFilled, valuesIndex, withPresetRows } from "../utils/sheetValues"
import { columnKey, enteredValue, lockedColumns, quoteIndexProblems } from "../utils/sheetVisibility"
import { FULL_TERM_PREMIUM } from "../utils/transactionDetails"
import type { SampleRow } from "../utils/workbenchForm"
import { cellPlaces, readKept, valuesKey, type Values } from "./quoteValues"

/** The amendment being typed: the changes at quote it leaves out of date, and the price the quote has until it is applied. */
export interface Amending {
  leaves: string[]
  agreed: SamplePrice | null
}

// ── Its price ────────────────────────────────────────────────────────────

/** Whether `a` and `b` charge the same premium and the same fee, each as it was rounded, or are alike in having none. */
const chargesAlike = (a: PricedQuote, b: PricedQuote): boolean =>
  (["premium", "fee"] as const).every((amount) => (a.charge?.[amount].charged ?? null) === (b.charge?.[amount].charged ?? null))

/** Whether `values` hold the rows `opened` did of every table the pipeline prices the rows of, none added, taken off or given another index: only then can the quote keep its price (`Amended.keeps`). */
const keepsPricedRows = (form: FormSpec, opened: Values, values: Values): boolean =>
  form.schema.tables.filter((table) => table.rows === "many" && hasInputs(table) && table.outputs.length > 0).every((table) => {
    const index = tableIndex(table)
    // A numbered row is told by the number its place gives it, any other by its index's value.
    const rows = (held: Values) => (held[table.name] ?? [])
      .flatMap((row, at) => (rowFilled(table, row) ? [index === null || index.index === "numbered" ? `${at} ${String(row[ROW_KEY])}` : (indexKey(index, row[index.name]) ?? "")] : []))
      .sort()
    return canonicalJson(rows(values)) === canonicalJson(rows(opened))
  })

/**
 * What prices an amendment of the quote `opened`, which has the price `agreed`, through the app's
 * own pricer `price`, as the server does once it is applied (`_amend_check.checked`): what is
 * typed shows its new price, unless the quote as it is stored comes to the same premium and fee
 * today, when only the rates have moved and the quote keeps the price it has, shown with the checks
 * what is typed breaks. The quote as it is stored is priced once, and only where it is needed.
 */
export function amendmentPricer(price: QuotePricer, opened: Values, agreed: SamplePrice): QuotePricer {
  let today: Promise<PricedQuote> | null = null
  return async (form, values) => {
    const amended = await price(form, values)
    if (chargesAlike(amended, agreed) || !keepsPricedRows(form, opened, values)) return amended
    today ??= price(form, opened)
    let stored: PricedQuote
    try {
      stored = await today
    } catch {
      // With no price as it is stored, nothing says the rates moved it: asked again next time.
      today = null
      return amended
    }
    if (!chargesAlike(amended, stored)) return amended
    const checks = (held: Values, at: PricedQuote) => quoteChecks(form, held, checkedPrice(at))
    // What the changes break, and not what the rates did, where the price that stands passes it.
    const broken = newlyFailing(checks(opened, stored), checks(values, amended))
    const { tables, sample, charge } = agreed
    return { tables, sample, charge, breaks: newlyFailing(checks(values, agreed), broken) }
  }
}

// ── Its sheets ───────────────────────────────────────────────────────────

/** `values` as the sheets of a quote not being amended hold them, no row saying which stored row it is. */
export const withoutRowKeys = (values: Values): Values =>
  Object.fromEntries(Object.entries(values).map(([table, rows]) => [table, rows.map((row) => Object.fromEntries(Object.entries(row).filter(([id]) => id !== ROW_KEY)))]))

/** Why the amendment `values` make of the quote opened as `baseline` identifies (`valuesKey`) cannot be applied as it is typed; null when it can be sent. */
export function applyBlock(form: FormSpec, values: Values, baseline: string): string | null {
  if (valuesKey(values) === baseline) return "Nothing is changed yet"
  // A typed index blank, repeated or too long keys no row.
  const [unkeyed] = quoteIndexProblems(form, values)
  return unkeyed === undefined ? null : unkeyed.message
}

// ── Kept in the browser ──────────────────────────────────────────────────

/** An amendment as it is sent, under its operation key, held while no answer settles it. */
export interface AmendmentWrite {
  reference: string
  option: number
  body: WorkbenchAppQuoteAmendRequest
}

/** What came of sending one: the quote amended, or what it is asked about first, with nothing written. */
export type AmendmentOutcome = { amended: WorkbenchAppQuote } | { sent: AmendmentWrite; check: WorkbenchAppAmendmentCheck }

/** One asked about and answered: what was sent, and the answer to send with it. */
export interface AnsweredAmendment {
  sent: AmendmentWrite
  answer: WorkbenchAppAmendmentAnswer
}

/** How the rows of a table are told apart: it has one alone, or an index typed or of values, or they go by their places, as a table with no index has them. */
type RowsBy = "one" | "typed" | "values" | "numbered"

const rowsBy = (table: SchemaTable): RowsBy => (table.rows === "one" ? "one" : (tableIndex(table)?.index ?? "numbered"))

/** An amendment typed and not applied, kept in this browser as it was left, apart from any values typed to save. */
export interface AmendmentDraft {
  values: Values
  /** The quote's contents it was typed over, by their version (`content_version`): its rows are rows of these alone. */
  contents: number
  /** What the sheets it was typed into opened with, which what was typed is told from. */
  opened: Values
  /** How the rows of each table of those sheets were told apart. */
  told: Record<string, RowsBy>
  /** Where each value sat on them, as a draft keeps them (`cellPlaces`). */
  places: Record<string, string>
  keptAt: string
  /** The amendment sent and not answered as it was kept, which may have been made. */
  pending: AmendmentWrite | null
}

/** Where a quote's amendment is kept: one per app, person and quote, beside its draft (`draftKey`). */
export const amendmentKey = (app: string, principal: string, quote: string): string => `haute-app-amendment:${app}:${principal}:${quote}`

/** The amendment kept under `key`, or null. */
export function readAmendment(key: string): AmendmentDraft | null {
  const kept = readKept<AmendmentDraft>(key)
  if (kept === null || typeof kept.contents !== "number" || typeof kept.opened !== "object" || kept.opened === null || typeof kept.told !== "object" || kept.told === null) return null
  const body = kept.pending?.body
  return { ...kept, pending: typeof body?.operation === "string" && typeof body.values === "object" ? kept.pending : null }
}

/**
 * What this browser keeps of `values`, typed on `form`'s sheets, which opened with `opened`: both
 * as those sheets show them, an index of values giving a table its rows, so a row the sheets
 * filled in as another was typed on is no change.
 */
export const keptSheets = (form: FormSpec, opened: Values, values: Values): Pick<AmendmentDraft, "values" | "opened" | "told" | "places"> => ({
  values: withPresetRows(form.schema, values) as Values,
  opened: withPresetRows(form.schema, opened) as Values,
  told: Object.fromEntries(form.schema.tables.map((table) => [table.name, rowsBy(table)])),
  places: cellPlaces(form, values),
})

/** The columns of a row whose cells were typed, `row` as it was left and `was` as it opened. */
const typedCells = (was: SampleRow, row: SampleRow): string[] =>
  [...new Set([...Object.keys(was), ...Object.keys(row)])].filter((name) => name !== ROW_KEY && name !== KEPT_KEY && enteredValue(was[name]) !== enteredValue(row[name]))

/** The row of `opened` that `row`, now at `at`, opened as: the stored row it names, else the row not stored in its place; one added opened as nothing. */
const openedAs = (opened: readonly SampleRow[], row: SampleRow, at: number): SampleRow =>
  (isStoredRow(row) ? opened.find((was) => was[ROW_KEY] === row[ROW_KEY]) : isStoredRow(opened[at]) ? undefined : opened[at]) ?? {}

/** Whether `a` and `b` are the same stored rows in the same places, the rows not stored between them too. */
const sameRows = (a: readonly SampleRow[], b: readonly SampleRow[]): boolean => a.length === b.length && a.every((row, at) => row[ROW_KEY] === b[at][ROW_KEY])

/**
 * What `kept` puts back on `form`'s sheets, the quote `opened` on them to amend again: the
 * cells typed, the rows added and the rows taken off, each told from what its own sheets opened
 * with, and everything else as it opens now, its rows in their places, so one kept across a
 * release changes nothing nobody typed. Its rows go back as rows only on a table that tells them
 * apart as its own did: by their places while those are the same, or by an index's values while
 * each still has its row; a number or a value the sheets give a row is never put back. Nothing
 * goes in a cell these sheets lock (`lockedColumns`). With it, each place it changed that is left
 * out.
 */
export function restored(form: FormSpec, opened: Values, kept: AmendmentDraft, renews = false): { values: Values; dropped: string[] } {
  const values: Values = { ...opened }
  const dropped = new Set<string>()
  const locked = lockedColumns(form, opened, renews)
  for (const [name, typed] of Object.entries(kept.values)) {
    const table = form.schema.tables.find((candidate) => candidate.name === name)
    const [was, now] = [kept.opened[name] ?? [], opened[name] ?? []]
    const told = kept.told[name]
    const by = table !== undefined && hasInputs(table) ? rowsBy(table) : null
    const typedOn = typed.map((row, at) => typedCells(openedAs(was, row, at), row))
    const typings = new Set((table?.inputs ?? []).filter((column) => isTyping(column) && !locked.has(columnKey(name, column.name))).map((column) => column.name))
    // Its rows go back as rows.
    const alike = by === told
    const lose = (cells: readonly string[]) => {
      for (const cell of cells) dropped.add(kept.places[columnKey(name, cell)] ?? `${name}.${cell}`)
    }
    const laidOn = (stands: SampleRow, row: SampleRow, cells: readonly string[]): SampleRow =>
      ({ ...stands, ...Object.fromEntries(cells.filter((cell) => typings.has(cell)).map((cell) => [cell, row[cell]])) })
    // A row taken off, or moved where its place is its number.
    const displaced = was.some((row, at) => isStoredRow(row) && !(told === "numbered" ? typed[at]?.[ROW_KEY] === row[ROW_KEY] : typed.some((left) => left[ROW_KEY] === row[ROW_KEY])))
    if (by === null || (by === "one") !== (told === "one")) {
      typedOn.forEach(lose)
      if (displaced) dropped.add(name)
      continue
    }
    if (by === "one") {
      const cells = typedOn[0] ?? []
      lose(cells.filter((cell) => !typings.has(cell)))
      if (cells.length > 0) values[name] = [laidOn(now[0] ?? {}, typed[0], cells)]
      continue
    }
    /** A row left as `row` with `cells` typed on it, over what it is stored as now; null for one these sheets do not open, which stays as it is stored. */
    const stored = (row: SampleRow, cells: readonly string[]): SampleRow | null => {
      const stands = now.find((held) => held[ROW_KEY] === row[ROW_KEY])
      lose(cells.filter((cell) => stands === undefined || !typings.has(cell)))
      return stands === undefined ? null : laidOn(stands, row, cells)
    }
    const back = typed.map((row, at) => (isStoredRow(row) ? stored(row, typedOn[at]) : null))
    const added = typed.map((row, at) => !isStoredRow(row) && typedOn[at].length > 0)
    if (alike && (by === "typed" || (by === "numbered" && sameRows(was, now))) && (added.includes(true) || !sameRows(typed, was))) {
      const gained = now.filter((row) => isStoredRow(row) && !was.some((held) => held[ROW_KEY] === row[ROW_KEY]))
      // A row added is as it was left, its boxes unticked among it.
      const left = typed.flatMap((row, at): SampleRow[] => {
        if (isStoredRow(row)) return back[at] === null ? [] : [back[at]]
        lose(typedOn[at].filter((cell) => !typings.has(cell)))
        return [laidOn({}, row, Object.keys(row))]
      })
      values[name] = [...left, ...gained]
      continue
    }
    const index = alike && table !== undefined ? valuesIndex(table) : null
    /** Whether `row`, added, has a row of its own among the index's values, none stored there. */
    const hasPlace = (row: SampleRow): boolean => {
      const key = index === null ? null : indexKey(index, row[index.name])
      return index !== null && key !== null && index.options.some((value) => indexKey(index, value) === key) && !now.some((held) => indexKey(index, held[index.name]) === key)
    }
    const placed = typed.flatMap((row, at): SampleRow[] => {
      if (!added[at]) return []
      const has = hasPlace(row)
      lose(typedOn[at].filter((cell) => !has || !typings.has(cell)))
      return has && index !== null ? [laidOn({ [index.name]: row[index.name] }, row, Object.keys(row))] : []
    })
    values[name] = [...now.map((row) => (isStoredRow(row) && back.find((left) => left?.[ROW_KEY] === row[ROW_KEY])) || row), ...placed]
    if (displaced) dropped.add(name)
  }
  return { values, dropped: [...dropped] }
}

// ── In words ─────────────────────────────────────────────────────────────

/** What an amendment changed, in words: a cell with both its values, what the entry itself holds by its column alone, or a row with all it held. */
export function changeText(form: FormSpec, changed: WorkbenchAppQuoteChanged): string {
  const { table, row, column } = changed
  const whole = (cells: Readonly<Record<string, string | boolean>>): string =>
    Object.entries(cells).map(([name, value]) => `${columnLabel(form, table, name)} ${valueText(columnOf(form, table, name), value)}`).join(", ") || "blank"
  if (changed.added !== null) return `${rowText(table, row)} added: ${whole(changed.added)}`
  if (changed.removed !== null) return `${rowText(table, row)} taken off: ${whole(changed.removed)}`
  const name = column ?? ""
  const [before, after] = bothTexts(columnOf(form, table, name), changed.before, changed.after)
  return `${table === TRANSACTION_NAME ? columnLabel(form, table, name) : cellPlace(form, table, row, name)}: ${before} → ${after}`
}

/** A premium or a fee an amendment kept, in words, with what its changes came to. */
export function keptText(form: FormSpec, { table, column, before, after }: WorkbenchAppQuoteChanged): string {
  const [kept, priced] = bothTexts(columnOf(form, table, column ?? ""), before, after)
  return `${columnLabel(form, table, column ?? "")} kept at ${kept}, priced at ${priced}`
}

/** Why an amendment had no price, in words. */
export const problemText = (problem: string): string => `No price with these changes: ${problem}`

/**
 * What an amendment of the quote `label` is asked about before it is made: whether to change the
 * premium and the fee it moves or keep them, or, where they stand, whether to make it although
 * something then fails. `confirm` answers it by the first of `check`'s ways and `other` by the second.
 */
export function amendmentQuestion(form: FormSpec, label: string, { charges, fails, problem, ways }: WorkbenchAppAmendmentCheck): QuestionAsked {
  const amounts = charges.map(({ column }) => (column === FULL_TERM_PREMIUM ? "premium" : "fee")).join(" and ") || "premium"
  const said = { change: `Change the ${amounts}`, keep: `Keep the ${amounts}` }
  const [first, second] = ways
  const priced = charges.length > 0 || problem !== null
  return {
    title: priced ? `${said[first]} of ${label}?` : `Amend ${label}?`,
    list: [...charges.map((changed) => changeText(form, changed)), ...fails, ...(problem === null ? [] : [problemText(problem)])],
    confirm: priced ? said[first] : "Apply",
    ...(second === undefined ? {} : { other: said[second] }),
    reason: { label: "Reason" },
  }
}
