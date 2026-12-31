/**
 * What the underwriter app works out of a quote's values (specs/workbench): whether two sets
 * of values are the same quote, the details the app sets on a quote's sheets, the price a
 * saved quote shows on them, what the quote store's refusals name, the quote_details columns
 * the Quotes page lists and how each value shows in them, a moment in full, what was done to a
 * quote, and the values kept in the browser until they are saved or discarded. What a quote
 * takes as it stands is `quoteActions`'.
 */
import type { QuoteSave, QuoteSource } from "../api/app"
import { apiErrorCode, apiErrorMessage, apiErrorRawDetail, apiErrorStatus } from "../api/errors"
import type { FormSpec, SchemaColumn, SchemaTable, WorkbenchAppPolicyRow, WorkbenchAppQuote, WorkbenchAppQuoteActivityEntry, WorkbenchAppQuoteResponse, WorkbenchAppRelatedQuote } from "../api/types"
import type { PricedQuote } from "../api/workbench"
import type { SamplePrice } from "../stores/useWorkbenchPricingStore"
import { canonicalJson } from "../utils/canonicalJson"
import { formatValue } from "../utils/formatValue"
import { dayText } from "../utils/isoDate"
import { operationKey } from "../utils/operationKey"
import { keptWhole } from "../utils/entryTyping"
import { detailsHome, type EntryDetailName, hasInputs, tableIndex, TRANSACTION_NAME, TRANSACTION_TYPES, transactionType, type TransactionType } from "../utils/quoteIdentity"
import { formattedNumber, indexKey, KEPT_KEY, ROW_KEY, valuesIndex, withPresetRows } from "../utils/sheetValues"
import { basisOf, columnKey, sheetVisibility } from "../utils/sheetVisibility"
import { QUOTE_DETAILS, QUOTE_DETAILS_NAME, detailsColumns, managedDetails, readableName, referenceName, type QuoteDetailName, type SampleRow } from "../utils/workbenchForm"

export type Values = Record<string, SampleRow[]>

export { KEPT_KEY }


/** `values` without what is not a value: blank cells, rows left empty at the end, tables with none. */
export function normalisedValues(values: Readonly<Record<string, readonly SampleRow[]>>): Values {
  const kept: Values = {}
  for (const [table, rows] of Object.entries(values)) {
    const cleaned = rows.map((row) => Object.fromEntries(Object.entries(row).filter(([, value]) => value !== "")))
    while (cleaned.length > 0 && Object.keys(cleaned[cleaned.length - 1]).length === 0) cleaned.pop()
    if (cleaned.length > 0) kept[table] = cleaned
  }
  return kept
}

/** What identifies `values` as a quote: the same for the same values, however blanks were left. */
export const valuesKey = (values: Readonly<Record<string, readonly SampleRow[]>>): string => canonicalJson(normalisedValues(values))

/**
 * `values` on `form`'s sheets: the cells of its tables' inputs alone, by name, and each
 * row's kept field and the stored row it says it is, as values typed into other sheets, a draft kept before a release, are put back.
 */
export function onSheets(form: FormSpec, values: Values): Values {
  const kept: Values = {}
  for (const table of form.schema.tables) {
    const rows = values[table.name]
    if (!hasInputs(table) || rows === undefined) continue
    const columns = new Set(table.inputs.map((column) => column.name))
    kept[table.name] = rows.map((row) => Object.fromEntries(Object.entries(row).filter(([id]) => id === KEPT_KEY || id === ROW_KEY || columns.has(id))))
  }
  return kept
}

/** Where each value of `values` sits on `form`'s sheets, by `table:column`, named `table.column`. */
export function cellPlaces(form: FormSpec, values: Values): Record<string, string> {
  const places: Record<string, string> = {}
  for (const table of form.schema.tables) {
    for (const row of values[table.name] ?? []) {
      for (const columnId of Object.keys(row)) {
        const column = table.inputs.find((candidate) => candidate.name === columnId)
        if (column !== undefined) places[columnKey(table.name, columnId)] = `${table.name}.${column.name}`
      }
    }
  }
  return places
}

/** Each place of a value in `values` that `kept` left out, named as `places` names it, once each. */
export function lostPlaces(values: Values, kept: Values, places: Readonly<Record<string, string>>): string[] {
  const lost = new Set<string>()
  for (const [tableId, rows] of Object.entries(normalisedValues(values))) {
    rows.forEach((row, index) => {
      for (const columnId of Object.keys(row)) {
        if (kept[tableId]?.[index]?.[columnId] === undefined) lost.add(places[columnKey(tableId, columnId)] ?? `${tableId}.${columnId}`)
      }
    })
  }
  return [...lost]
}

// ── A quote's identity and the details the app sets ─────────────────────

/** Whether `a` and `b` are one quote: the same reference, case included, and option. */
export const sameQuote = (a: Pick<WorkbenchAppQuote, "reference" | "option">, b: Pick<WorkbenchAppQuote, "reference" | "option">): boolean =>
  a.reference === b.reference && a.option === b.option

/**
 * `values` with the cells of the entry's details the app sets taken from `saved`, the rest as
 * typed: the app sets the quote's reference, under `reference`, the form's name for it, among
 * them (`managedDetails`).
 */
export function withAppDetails(values: Values, saved: Values, reference: string): Values {
  const managed = managedDetails(reference)
  const pick = (row: SampleRow | undefined, set: boolean): SampleRow =>
    Object.fromEntries(Object.entries(row ?? {}).filter(([id]) => managed.has(id) === set))
  const merged = { ...values }
  for (const table of [QUOTE_DETAILS_NAME, TRANSACTION_NAME]) {
    const row = { ...pick(values[table]?.[0], false), ...pick(saved[table]?.[0], true) }
    if (Object.keys(row).length === 0) delete merged[table]
    else merged[table] = [row]
  }
  return merged
}

/** `values` without the cells of the entry's details the app sets: a quote's, which a quote made from it does not take (`without_app_details`). */
export const withoutAppDetails = (values: Values, reference: string): Values => withAppDetails(values, {}, reference)

/**
 * `saved`, the values a save of `sent` answered, with the cells the quote left out as it was
 * written taken from `sent`: the store keeps nothing of one, so what was typed into
 * it stays on the sheets while the quote is open (specs/workbench). What was left out is decided as
 * the server decided it, on `sent` with the details the app set on the save, as who saved
 * it, since those decide what shows as any value does. A hidden cell goes back on the row it
 * was typed on (`sentRows`); one on a row the answer does not hold stays on its own row in a
 * table whose rows are in their places, blank rows before it, and after the rows answered in
 * one keyed by an index typed or of values, a value the index gave its row there with it.
 * Haute's own columns are stored whole, so they are the answer's.
 */
export function withHiddenCells(form: FormSpec, saved: Values, sent: Values): Values {
  const { leftOut } = sheetVisibility(form, withAppDetails(sent, saved, referenceName(form)))
  if (leftOut.size === 0) return saved
  const placed = withPresetRows(form.schema, sent)
  const merged: Values = { ...saved }
  for (const table of form.schema.tables) {
    if (!hasInputs(table)) continue
    const kept = new Set(table.inputs.filter((column) => !keptWhole(table, column) && leftOut.has(columnKey(table.name, column.name))).map((column) => column.name))
    if (kept.size === 0) continue
    const hiddenOf = (row: SampleRow | undefined): SampleRow => Object.fromEntries(Object.entries(row ?? {}).filter(([id]) => kept.has(id)))
    const typed = (placed[table.name] ?? []).slice(0, table.rows === "one" ? 1 : undefined)
    const answered = saved[table.name] ?? []
    const from = sentRows(table, answered, typed)
    const rows = answered.map((row, place): SampleRow => ({
      ...Object.fromEntries(Object.entries(row).filter(([id]) => !kept.has(id))),
      ...hiddenOf(from[place]),
    }))
    if (keyedRows(table)) {
      const placedRows = new Set(from)
      const given = valuesIndex(table)
      for (const row of typed) {
        const cells = hiddenOf(row)
        if (placedRows.has(row) || Object.keys(cells).length === 0) continue
        rows.push(given === null ? cells : { [given.name]: row[given.name], ...cells })
      }
    } else {
      // Rows in their places: one past those answered stays on its row, blank rows before it.
      typed.forEach((row, place) => {
        const cells = hiddenOf(row)
        if (place < rows.length || Object.keys(cells).length === 0) return
        while (rows.length < place) rows.push({})
        rows.push(cells)
      })
    }
    if (rows.length > 0) merged[table.name] = rows
  }
  return merged
}

/** Whether `table`'s rows are keyed by an index typed or of values, not in their places. */
const keyedRows = (table: SchemaTable): boolean => {
  const index = table.rows === "many" ? tableIndex(table) : null
  return index !== null && index.index !== "numbered"
}

/**
 * For each of `answered`, a table's rows as a save answered them, the row of `typed`, its
 * rows as they were sent, that it is: in a table keyed by an index typed or of values, the
 * row whose index names the same row (`indexKey`), since the server answers such rows in its
 * index's order, not as typed; else the row in its place, as the server numbers rows.
 */
function sentRows(table: SchemaTable, answered: readonly SampleRow[], typed: readonly SampleRow[]): (SampleRow | undefined)[] {
  const index = table.rows === "many" ? tableIndex(table) : null
  if (index === null || index.index === "numbered") return answered.map((_, place) => typed[place])
  const byKey = new Map<string, SampleRow>()
  for (const row of typed) {
    const key = indexKey(index, row[index.name])
    if (key !== null && !byKey.has(key)) byKey.set(key, row)
  }
  return answered.map((row) => {
    const key = indexKey(index, row[index.name])
    return key === null ? undefined : byKey.get(key)
  })
}

/**
 * The quote_details cells the app sets, as the quote's `details` (its row by column name)
 * hold them, for `form`'s sheets, as a save's values hold them: a whole number as its text, a
 * date as its ISO text, a tick for true, and no cell for false or a blank. None on sheets
 * without quote_details.
 */
export function appDetails(form: FormSpec, details: WorkbenchAppQuote["details"]): Values {
  if (!form.schema.tables.some((table) => table.name === QUOTE_DETAILS_NAME)) return {}
  const row: SampleRow = {}
  const reference = referenceName(form)
  const managed = managedDetails(reference)
  for (const [name] of detailsColumns(reference, form.schema.reference_format?.type)) {
    const value = details[name]
    if (!managed.has(name) || value === undefined || value === null || value === false || value === "") continue
    row[name] = value === true ? true : String(value)
  }
  return { [QUOTE_DETAILS_NAME]: [row] }
}

/** Each row of the quote `answer` holds that has no place on the current sheets, `table row N (value)`: its value no longer allowed, or nothing of it shown. */
export const withoutPlace = ({ dropped, unshown }: WorkbenchAppQuoteResponse): string[] => [...dropped, ...unshown]

/** A quote as the app's routes answer it, by what its last save priced it at and worked out that it charges. */
export type SavedQuote = Pick<WorkbenchAppQuoteResponse, "values" | "tables" | "request" | "rows_held" | "charge">

/** What a quote was saved at: its output tables, the rows priced, and what it charges. */
export type SavedAt = Pick<PricedQuote, "tables" | "rows_held" | "charge">

/**
 * What `saved`, whose own values are `values`, was saved at: null for one saved unpriced. A
 * cancellation, which nothing prices, holds no tables: it is saved at what it charges.
 */
export function savedAt(values: Values, { tables, rows_held, charge = null }: SavedQuote): SavedAt | null {
  const held = tables ?? (charge !== null && transactionType(values) === "cancellation" ? {} : null)
  return held === null ? null : { tables: held, rows_held, charge }
}

/** The price `saved` shows on `form`, for `values`, its own as the sheets hold them; null for one saved unpriced. */
export function savedPrice(form: FormSpec, values: Values, saved: SavedQuote): SamplePrice | null {
  const at = savedAt(values, saved)
  return at === null ? null : { basis: basisOf(form, values), sample: saved.request, ...at }
}

/**
 * `saved` with what an MTA would charge on the rates it is not at, as `shown`, the page's own
 * pricing of the values saved, came to: a save prices none but its own.
 */
export const withOtherRates = (saved: SamplePrice | null, shown: SamplePrice | null): SamplePrice | null =>
  saved?.charge && shown?.charge?.other && saved.charge.other === null ? { ...saved, charge: { ...saved.charge, other: shown.charge.other } } : saved

// ── The quote store's refusals ───────────────────────────────────────────

/** One way the store's database does not fit, as a refusal names it: its table, its column when it is one, and what is wrong. */
export interface StoreMisfit {
  table: string
  column: string | null
  problem: string
}

/**
 * The misfits a 503 names when the tables a route uses do not fit the release's form, and
 * the environment whose database it is; null for any other failure, a store that cannot be
 * reached or a busy pricing among them.
 */
export function storeMisfits(error: unknown): { misfits: StoreMisfit[]; environment: string | null } | null {
  if (apiErrorStatus(error) !== 503 || apiErrorCode(error) !== "quote_store_mismatch") return null
  const detail = apiErrorRawDetail(error)
  const listed = Array.isArray(detail?.misfits) ? detail.misfits : []
  const misfits = listed.flatMap((each): StoreMisfit[] => {
    if (typeof each !== "object" || each === null) return []
    const { table, column, problem } = each as Record<string, unknown>
    if (typeof table !== "string" || typeof problem !== "string") return []
    return [{ table, column: typeof column === "string" ? column : null, problem }]
  })
  if (misfits.length === 0) return null
  return { misfits, environment: typeof detail?.environment === "string" ? detail.environment : null }
}

/** While the quote store refuses the Quotes page's list or a quote's opening, it is asked for again this often: the store's own bound. */
export const QUOTES_RECHECK_MS = 10_000

/** How often a quote open to edit renews its lease, well within the server's (`EDIT_LEASE_SECONDS`, 3 minutes). */
export const EDIT_RENEW_MS = 30_000

/** Who else is editing the quote, when `error` is a change refused as theirs (409 `quote_being_edited`); else null. */
export function beingEditedBy(error: unknown): string | null {
  if (apiErrorStatus(error) !== 409 || apiErrorCode(error) !== "quote_being_edited") return null
  const editor = apiErrorRawDetail(error)?.editor
  return typeof editor === "string" ? editor : null
}

/** Whether `error` is the quote store refusing a route (503 with a code of the store's), which a check past its bound may lift. */
export const storeRefused = (error: unknown): boolean =>
  apiErrorStatus(error) === 503 && (apiErrorCode(error) ?? "").startsWith("quote_store_")

/** What a misfit is of, by the name the database knows it by: a column as `table.column`, a table by its name. */
const misfitNamed = (misfit: StoreMisfit): string => (misfit.column === null ? misfit.table : `${misfit.table}.${misfit.column}`)

/** The server's words for a table or a column the database does not hold. */
const MISSING = "is missing"

/**
 * `misfits` grouped by what is wrong, in the order each is first met: what is wrong said
 * once ("Missing fields", "Missing tables", any other problem in its own words) before
 * everything it is wrong of. A table's problem and a column's are never one group.
 */
function misfitGroups(misfits: StoreMisfit[]): string[] {
  const groups = new Map<string, string[]>()
  for (const misfit of misfits) {
    const of = misfit.column === null ? "tables" : "fields"
    const wrong = misfit.problem === MISSING ? `Missing ${of}` : misfit.problem.charAt(0).toUpperCase() + misfit.problem.slice(1)
    const key = `${of}\n${wrong}`
    groups.set(key, [...(groups.get(key) ?? [wrong]), misfitNamed(misfit)])
  }
  return [...groups.values()].map(([wrong, ...named]) => `${wrong}: ${named.join(", ")}`)
}

/**
 * What the app says of a route's failure (specs/workbench): tables that do not fit said by
 * what is wrong, each thing wrong once with everything it is wrong of after it, a column by
 * its table's and its name in the database; any other failure as its message. On one line
 * with `oneLine`, as a bar shows it.
 */
export function appErrorMessage(error: unknown, { oneLine = false }: { oneLine?: boolean } = {}): string {
  const found = storeMisfits(error)
  if (found === null) return apiErrorMessage(error)
  const database = found.environment === null ? "The quote store's database" : `The ${found.environment} database`
  const groups = misfitGroups(found.misfits)
  if (oneLine) return `${database} doesn't match the form: ${groups.join("; ")}.`
  return [`${database} doesn't match the form:`, ...groups.map((each) => `  ${each}`)].join("\n")
}

/** A page drawn for another release than the one serving it: 409 without a code of the store's. */
export const releaseMoved = (error: unknown): boolean => apiErrorStatus(error) === 409 && apiErrorCode(error) === null

/**
 * A write repeated under its operation key that landed, the quote changed since by someone
 * else: it is done, and never sent again.
 */
export const writeSuperseded = (error: unknown): boolean => apiErrorCode(error) === "write_superseded"

/** A misfit cell as the store names it: `table, column`, or `table row N, column` in a many-row table. */
function misfitPlace(cell: unknown): string[] {
  if (typeof cell !== "object" || cell === null) return []
  const { table, row, column } = cell as { table?: unknown; row?: unknown; column?: unknown }
  if (typeof table !== "string" || typeof column !== "string") return []
  return [typeof row === "number" ? `${table} row ${row}, ${column}` : `${table}, ${column}`]
}

/** A save or a Mark final refused for what it names: each place, by the labels the sheets give it. */
export interface Refusal {
  of: "save" | "final"
  places: string[]
}

/**
 * The places a refusal names as stopping it: a save's values not of their columns' types
 * (`quote_values_invalid`), or the checks failed that kept a quote from being marked
 * final, each as the server says it (`quote_not_ready`); null for any other, and for one naming none.
 */
export function refusalOf(error: unknown): Refusal | null {
  const detail = apiErrorRawDetail(error)
  const code = apiErrorCode(error)
  const listed = (field: string): unknown[] => {
    const value = detail?.[field]
    return Array.isArray(value) ? value : []
  }
  if (code === "quote_values_invalid") {
    const places = listed("cells").flatMap(misfitPlace)
    return places.length === 0 ? null : { of: "save", places }
  }
  if (code === "quote_not_ready") {
    const places = listed("failing").filter((field): field is string => typeof field === "string")
    return places.length === 0 ? null : { of: "final", places }
  }
  return null
}

// ── The Quotes page's columns ────────────────────────────────────────────

/** The quote_details columns the Quotes page lists after the quote's reference and title. */
const LISTED = ["insured", "broker", "inception_date"] as const satisfies readonly QuoteDetailName[]

export interface ListColumn {
  /** The quote_details column's name, which a listed policy's own values are keyed by. */
  key: (typeof LISTED)[number]
  label: string
  /** The schema column, which says how a value shows; null when the sheets have none. */
  column: SchemaColumn | null
}

/** The column `key` of an entry's details in `form`'s schema, or null when it has none. */
function detailColumn(form: FormSpec | null, key: string): SchemaColumn | null {
  const table = form?.schema.tables.find((candidate) => candidate.name === detailsHome(key))
  return table?.inputs.find((candidate) => candidate.name === key) ?? null
}

/** A column of an entry's details of Haute's naming as the schema names it: its label, else its name read as words. */
export function detailLabel(form: FormSpec | null, key: QuoteDetailName | EntryDetailName): string {
  return detailColumn(form, key)?.label || readableName(key)
}

/**
 * The quote's reference as the release's form names it, which heads the Quotes page's list
 * and names its order: its label, else its name read as words, `policy_number` as "Policy
 * number".
 */
export function referenceLabel(form: FormSpec | null): string {
  const reference = referenceName(form)
  return detailColumn(form, reference)?.label || readableName(reference)
}

/**
 * The quote's reference in a sentence, as the release's form names it: its name read as
 * words in lower case, `policy_number` as "policy number", where the app says what it is.
 */
export const referenceWords = (form: FormSpec | null): string => readableName(referenceName(form)).toLowerCase()

/** The listed columns, as the release's sheets label and format them. */
export function listColumns(form: FormSpec | null): ListColumn[] {
  return LISTED.map((key) => ({ key, label: detailLabel(form, key), column: detailColumn(form, key) }))
}

/** A value as the list shows it: a date as a day, a number as its column formats it, a dash when blank. */
export function listValue(column: Pick<ListColumn, "column">, value: unknown): string {
  if (value === null || value === undefined || value === "") return "—"
  if (typeof value === "boolean") return value ? "Yes" : "No"
  if (column.column?.type === "date" && typeof value === "string") return dayText(value)
  if (column.column !== null) {
    const formatted = formattedNumber(column.column, value)
    if (formatted !== null) return formatted
  }
  return typeof value === "string" ? value : formatValue(value)
}

/** The stage as the app names it. */
export const STAGE_LABEL: Record<WorkbenchAppQuote["stage"], string> = {
  draft: "Draft",
  final: "Final",
  bound: "Bound",
  quote: "Quote",
  actioned: "Actioned",
  declined: "Declined",
  not_taken_up: "Not taken up",
}

/** A policy's status as the app names it. */
export const STATUS_LABEL: Record<WorkbenchAppPolicyRow["status"], string> = {
  draft: "Draft",
  final: "Final",
  bound: "Bound",
  cancelled: "Cancelled",
  declined: "Declined",
  not_taken_up: "Not taken up",
}

// ── Time ─────────────────────────────────────────────────────────────────

/** A moment in full, its date and its time of day. */
export const fullTime = (iso: string): string => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })

// ── Values kept in the browser ───────────────────────────────────────────

/** A write a save sends: the quote `reference`/`option` saved over `version`. */
export type QuoteWrite = { kind: "save"; reference: string; option: number; version: number; body: QuoteSave }

/**
 * A write sent and not answered, or answered by a server failure, so it may have landed:
 * its operation key is bound to what it saves, `basis` (the values, what they are saved as,
 * and priced or not), and it is repeated exactly before anything else is saved.
 */
export interface PendingWrite {
  basis: string
  write: QuoteWrite
}

/** Values typed and not yet saved, kept in this browser as they were left. */
export interface Draft {
  values: Values
  /** The quote's version they were typed over. */
  version: number
  /**
   * Where each value sat on the sheets it was typed into, by `table:column`, named
   * `table.column`, so a restore onto other sheets names what has no place on them.
   */
  places: Record<string, string>
  keptAt: string
  /** The write a save still held when they were kept. */
  pending: PendingWrite | null
}

const isPendingWrite = (value: unknown): value is PendingWrite => {
  if (typeof value !== "object" || value === null) return false
  const { basis, write } = value as Partial<PendingWrite>
  if (typeof basis !== "string" || typeof write !== "object" || write === null) return false
  const body = (write as { body?: Partial<QuoteSave> }).body
  if (typeof body !== "object" || body === null || typeof body.operation !== "string" || typeof body.values !== "object") return false
  return write.kind === "save" && typeof write.reference === "string" && typeof write.option === "number" && typeof write.version === "number"
}

const DRAFT_PREFIX = "haute-app-draft"

/** Where a quote's draft is kept: one per app, person and quote (its label, `ABC-1/2`). */
export const draftKey = (app: string, principal: string, quote: string): string => `${DRAFT_PREFIX}:${app}:${principal}:${quote}`

/** The values kept in this browser under `key`, a draft's or an amendment's, or null: none, or the browser keeps none. */
export function readKept<T extends Pick<Draft, "values" | "places">>(key: string): T | null {
  try {
    const text = window.localStorage.getItem(key)
    if (text === null) return null
    const kept = JSON.parse(text) as T
    if (typeof kept !== "object" || kept === null || typeof kept.values !== "object" || typeof kept.places !== "object") return null
    return kept
  } catch {
    return null
  }
}

/** Keep `kept` under `key`; false when the browser could not. */
export function writeKept<T extends Pick<Draft, "values" | "places">>(key: string, kept: T): boolean {
  try {
    window.localStorage.setItem(key, JSON.stringify(kept))
    return true
  } catch {
    return false
  }
}

/** The draft kept under `key`, or null: none, or the browser keeps none. */
export function readDraft(key: string): Draft | null {
  const draft = readKept<Draft>(key)
  // A held write that is not one is none: the values are still offered back.
  return draft === null ? null : { ...draft, pending: isPendingWrite(draft.pending) ? draft.pending : null }
}

/** Keep `draft` under `key`; false when the browser could not. */
export const writeDraft = (key: string, draft: Draft): boolean => writeKept(key, draft)

export function clearDraft(key: string): void {
  try {
    window.localStorage.removeItem(key)
  } catch {
    // Nothing kept, nothing to clear.
  }
}

/** A new operation key (`utils/operationKey.ts`), which the pipeline save shares. */
export { operationKey }

// ── A new quote keyed in the window ──────────────────────────────────────

/** The most characters a reference holds. */
export const REFERENCE_MOST = 40

/**
 * What stops `reference` being a quote's reference, as the server checks it, or null: it
 * is trimmed and, in Unicode's composed form, 1 to 40 characters, holding no `/`, which the
 * app puts before the option, and no control character, and more than `.` or `..`, which an
 * address reads as folders. It is kept as keyed: `ABC-1` and `abc-1` are two references.
 * `words` is what the release's form calls it (`referenceWords`), which the refusal says.
 */
export function referenceProblem(reference: string, words: string, rule?: FormSpec["schema"]["reference_format"]): string | null {
  const text = reference.trim().normalize("NFC")
  if (text === "") return "Required"
  if ([...text].length > REFERENCE_MOST) return `At most ${REFERENCE_MOST} characters`
  if (text.includes("/")) return `No / in the ${words}`
  if (text === "." || text === "..") return "Not . or .."
  if (/[\p{Cc}\p{Cf}]/u.test(text)) return "No control characters"
  if (rule?.type === "int") {
    if (!/^[0-9]+$/.test(text)) return "Use digits 0-9 only"
    if (text.length > 1 && text.startsWith("0")) return "No leading zeros"
    if (rule.digits !== null && text.length !== rule.digits) return `Use exactly ${rule.digits} digit${rule.digits === 1 ? "" : "s"}`
    if (BigInt(text) > 9223372036854775807n) return "At most 9223372036854775807"
  } else if (rule?.alphanumeric && !/^[a-zA-Z0-9]+$/.test(text)) return "Use letters A-Z, a-z and digits 0-9 only"
  return null
}

/**
 * A creation sent from the window, whole, kept in the tab until its answer comes: what it
 * sends again, exactly, when tried again.
 */
export interface KeptCreation {
  operation: string
  form_revision: string
  release: string
  reference: string
  values: Values
  source: QuoteSource | null
  /** What it makes: a quote of its own, or an MTA or a cancellation. */
  kind: TransactionType
  /** Whether it is a renewal with nothing to tick: one made with Renew, or an alternative of one. */
  renews: boolean
  /** The window's title, which it is offered back under. */
  title: string
}

const KEPT_PREFIX = "haute-app-creation"

/** Where the creation sent from the window is kept in this tab: one per app and person. */
export const keptCreationKey = (app: string, principal: string): string => `${KEPT_PREFIX}:${app}:${principal}`

const isKeptCreation = (value: unknown): value is KeptCreation => {
  if (typeof value !== "object" || value === null) return false
  const kept = value as Partial<KeptCreation>
  return (
    typeof kept.operation === "string"
    && typeof kept.form_revision === "string"
    && typeof kept.release === "string"
    && typeof kept.reference === "string"
    && typeof kept.values === "object"
    && kept.values !== null
    && typeof kept.title === "string"
    && TRANSACTION_TYPES.some((kind) => kind === kept.kind)
    && typeof kept.renews === "boolean"
    && (kept.source === null || typeof kept.source === "object")
  )
}

/** The creation kept under `key`, or null: none, or the tab keeps none. */
export function readKeptCreation(key: string): KeptCreation | null {
  try {
    const text = window.sessionStorage.getItem(key)
    if (text === null) return null
    const kept: unknown = JSON.parse(text)
    return isKeptCreation(kept) ? kept : null
  } catch {
    return null
  }
}

/** Keep `creation` under `key` before it is sent; false when the tab could not. */
export function keepCreation(key: string, creation: KeptCreation): boolean {
  try {
    window.sessionStorage.setItem(key, JSON.stringify(creation))
    return true
  } catch {
    return false
  }
}

/** Let go of the creation kept under `key`: answered, refused or discarded. */
export function forgetCreation(key: string): void {
  try {
    window.sessionStorage.removeItem(key)
  } catch {
    // Nothing kept, nothing to let go.
  }
}

/** The dates of the policy a renewal is made from, which are never its own. */
const OLD_TERM: ReadonlySet<string> = new Set([QUOTE_DETAILS.inception_date, QUOTE_DETAILS.expiry_date])

/** A renewal's values: those of its source, its policy dates left to key. */
export function asRenewal(values: Values): Values {
  const [details = {}] = values[QUOTE_DETAILS_NAME] ?? []
  return { ...values, [QUOTE_DETAILS_NAME]: [Object.fromEntries(Object.entries(details).filter(([name]) => !OLD_TERM.has(name)))] }
}

// ── Activity ─────────────────────────────────────────────────────────────

/** How a quote was made from another, in a sentence. */
export const RELATION_TEXT = { duplicate: "a duplicate", renewal: "a renewal", alternative: "an alternative", mta: "an MTA", cancellation: "a cancellation" } as const satisfies Record<QuoteSource["relation"], string>

/**
 * What an entry of `quote`'s activity says was done, in a sentence after who did it: its making
 * as what it was made from, `source`, when it was, and an export whether what was sent has
 * changed since.
 */
export function activityText(entry: WorkbenchAppQuoteActivityEntry, quote: Pick<WorkbenchAppQuote, "content_version" | "stage">, source: WorkbenchAppRelatedQuote | null = null): string {
  const change = quote.stage === "quote" || quote.stage === "actioned"
  switch (entry.action) {
    case "created":
      return source === null ? "made it" : `made it as ${RELATION_TEXT[source.relation]} of ${source.label}`
    case "saved":
      return "saved it"
    case "assigned":
      return entry.assignee === null ? "assigned it" : `assigned it to ${entry.assignee}`
    case "noted":
      return entry.note ? "wrote the note" : "cleared the note"
    case "archived":
      return "archived it"
    case "restored":
      return "restored it"
    case "finalised":
      return "marked it final"
    case "reopened":
      return entry.reason ? `reopened it: ${entry.reason}` : "reopened it"
    case "amended":
      return entry.reason ? `amended it: ${entry.reason}` : "amended it"
    case "bound":
      return "bound it"
    case "actioned":
      return "actioned it"
    case "undone": {
      const undid = `undid the ${change ? "action" : "bind"}`
      return entry.reason ? `${undid}: ${entry.reason}` : undid
    }
    case "declined":
      return entry.reason ? `declined it: ${entry.reason}` : "declined it"
    case "not_taken_up":
      return entry.reason ? `marked it not taken up: ${entry.reason}` : "marked it not taken up"
    case "exported":
      return entry.version !== null && quote.content_version > entry.version ? "exported it, changed since" : "exported it"
  }
}
