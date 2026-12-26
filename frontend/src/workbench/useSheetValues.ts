/**
 * What a sheet's cells hold and show (specs/workbench), given to the components on it
 * through a context: a new quote while building, its defaults alone and nothing priced; the
 * form's sample in Preview; and the underwriter app's quote in the app. Each gives the
 * rows by table, how a cell or a grid's rows change, what the last pricing of those values
 * gave with the basis it was priced for, the cells that break their column's rules, which
 * sheets and components the values show, and the schema as the values' quote reads it,
 * without the columns the sheets hide. Each reads a table a column gives its rows as those
 * rows (`withPresetRows`), as the server prices them. Each is made only while `active`, as
 * the sheet uses one at a time, and stays the same object through a change that leaves
 * what it holds and shows alone, as dragging a component makes, so the components on the
 * sheet are not drawn again. Preview and the app lock the same cells, the quote_details
 * columns the app sets (`appSetColumns`), with those that are the earlier version's on an MTA
 * and a cancellation (`lockedColumns`), a quote being amended taking what the app says and
 * keeping its price (`AmendingSheets`), and in both the cells Haute works out are worked
 * out, whatever the values hold for them (`withWorkedOut`). Preview shows the identity its
 * sample is priced under and what change it is (`withStandIn`).
 */
import { createContext, useContext, useMemo, useState } from "react"
import type { FormSchema, FormSpec, Page } from "../api/types"
import { exportWorkbenchFile, isCharged, type CellsExporter } from "../api/workbench"
import { importWorkbenchRows, type RowsImporter } from "../api/workbenchImport"
import useWorkbenchFormStore from "../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore, { NOTHING_LOCKED, type AmendingSheets } from "../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore, { previewBasis, usePricingContext, type SamplePrice } from "../stores/useWorkbenchPricingStore"
import useWorkbenchViewStore, { activePage } from "../stores/useWorkbenchViewStore"
import { watch, type Part } from "../utils/answers"
import { checkedPrice, quoteChecks } from "../utils/quoteChecks"
import { ENTRY_DETAILS, entryDetails, TRANSACTION_NAME, QUOTE_DETAILS, QUOTE_DETAILS_NAME, ratingDate, referenceName, transactionType } from "../utils/quoteIdentity"
import { sampleEarliest } from "../utils/policyChange"
import { indexProblemCells, newQuoteValues, quoteProblems, withPresetRows, type RowsByTable } from "../utils/sheetValues"
import { appSetColumns, basisOf, columnKey, lockedColumns, quoteEligible, quoteIndexProblems, quotedSchema, sheetVisibility, withLocked, withPrice, type SheetVisibility } from "../utils/sheetVisibility"
import { amountCharged, chargedAmounts, isChargeWorkedOut, isFee, isPricedOn, isTransaction } from "../utils/transactionDetails"
import { withSampleCell, withSampleRows, type SampleRow, type SampleValue } from "../utils/workbenchForm"
import { holdsOutput } from "../utils/workbenchTables"

export interface SheetValues {
  rows: RowsByTable
  /** Set one cell, adding empty rows up to it. */
  setCell: (tableId: string, row: number, columnId: string, value: SampleValue) => void
  /** Replace tables' rows, as a grid adds and deletes a row in every table it shows. */
  setRows: (rowsByTable: Record<string, SampleRow[]>) => void
  /** What the last pricing of these values gave; null before the first, and after a failure. */
  price: SamplePrice | null
  /** What pricing the values depends on now; a price for another basis is out of date. */
  basis: string
  /** The cells that break their column's rules, or a typed index's, by `cellKey`; none while nothing is typed. */
  problems: Readonly<Record<string, string>>
  /** The sheets and components these values show, and the columns they hide. */
  visibility: SheetVisibility
  /** The schema as these values' quote reads it: without the columns the sheets hide. */
  quoted: FormSchema
  /** The values may not change: the cells take no typing and rows are not added or deleted. */
  readOnly: boolean
  /** The columns, by `columnKey`, whose cells take no typing: those the underwriter app sets, and those an MTA or a cancellation takes from the version it changes. */
  locked: ReadonlySet<string>
  /** The tables whose rows stay the rows they are, none added or taken off: a quote's being amended that hold outputs. */
  fixedRows: ReadonlySet<string>
  /** The columns, by `columnKey`, the underwriter app sets, which nothing counts as typed. */
  appSet: ReadonlySet<string>
  /**
   * What runs an Export to an Excel workbook of cells on these values: in Preview on the
   * sample's price while it is the price of the sample as it stands, in the app on the
   * quote while it may be exported; null while none runs, and while building.
   */
  exportCells: CellsExporter | null
  /**
   * What runs an Import on these values: in Preview on the sample, in the app on the quote
   * while it may change; null while building, while the values may not change, while the
   * quote is amended and on a cancellation, where its own cells alone take typing.
   */
  importRows: RowsImporter | null
}

export const SheetValuesContext = createContext<SheetValues | null>(null)

/** The values of the sheet a component is on. */
export function useSheetValues(): SheetValues {
  const values = useContext(SheetValuesContext)
  if (values === null) throw new Error("The sheet's values are not provided")
  return values
}

/** The parts of an answer (`utils/answers.ts`) that may be written only over the values the sheets hold now: the form with its sample, and the app's quote. */
export const valuesStanding = (): [Part, Part] => [watch(useWorkbenchFormStore, (s) => s.form), watch(useWorkbenchPreviewStore, (s) => s.quote)]

const NO_PROBLEMS: Readonly<Record<string, string>> = {}

/**
 * The cells the values' quote marks, by `cellKey`: those breaking their column's rules
 * (`quoteProblems`), and a typed index's blank, repeated or too long (`quoteIndexProblems`),
 * which stops the quote's pricing and its save. Of a quote being amended, only the cells it
 * changes are held to their columns' rules (`held`).
 */
const cellProblems = (form: FormSpec, quoted: FormSchema, rows: RowsByTable, held?: AmendingSheets["held"]): Readonly<Record<string, string>> => ({
  ...quoteProblems(quoted, rows, held),
  ...indexProblemCells(quoteIndexProblems(form, rows)),
})
const NO_ROWS: RowsByTable = {}
/**
 * Nothing shown and nothing hidden: the visibility of values not read yet, and of what draws
 * fields apart from any sheet, the New quote window.
 */
export const NO_VISIBILITY: SheetVisibility = { pages: new Set(), sections: new Set(), widgets: new Set(), fields: new Set(), hidden: new Set() }
// Before the form is read nothing draws a sheet; this only fills the shape.
const NO_SCHEMA: FormSchema = { tables: [] }
const TYPE_NOTHING = () => {}

const sameMembers = (a: ReadonlySet<string>, b: ReadonlySet<string>): boolean => a.size === b.size && [...a].every((id) => b.has(id))

/**
 * The visibility last given while `next` shows and hides the same sheets, sections,
 * components, fields and columns, else `next`: a change that shows and hides nothing new
 * keeps the values the same object.
 */
function useSteadyVisibility(next: SheetVisibility): SheetVisibility {
  const [kept, setKept] = useState(next)
  if (
    kept === next
    || (sameMembers(kept.pages, next.pages)
      && sameMembers(kept.sections, next.sections)
      && sameMembers(kept.widgets, next.widgets)
      && sameMembers(kept.fields, next.fields)
      && sameMembers(kept.hidden, next.hidden))
  ) {
    return kept
  }
  setKept(next)
  return next
}

/** The reference and the option the server prices a sample under, whatever it holds (`STAND_IN_REFERENCE` and `STAND_IN_OPTION` in `src/haute/_workbench_input.py`). */
const STAND_IN_REFERENCE = "PREVIEW"
const STAND_IN_OPTION = "1"

/** `rows` with quote_details' identity as `form`'s sample is priced under it, the reference under the form's name for it, and in `transaction_details` what change it is priced as, `quote` for a cell left empty. */
function withStandIn(form: FormSpec, rows: RowsByTable): RowsByTable {
  const [details = {}, ...rest] = rows[QUOTE_DETAILS_NAME] ?? []
  const standIn = { [referenceName(form)]: STAND_IN_REFERENCE, [QUOTE_DETAILS.quote_option]: STAND_IN_OPTION }
  return {
    ...rows,
    [QUOTE_DETAILS_NAME]: [{ ...details, ...standIn }, ...rest],
    [TRANSACTION_NAME]: [{ ...rows[TRANSACTION_NAME]?.[0], [ENTRY_DETAILS.transaction_type]: transactionType(rows) }],
  }
}

/**
 * `rows` with the cells Haute works out from `values` and the price they were given, whatever
 * each held: quote_details' validation_passed, ticked while every check passes (`quoteChecks`,
 * which Validation reads too, with the earliest day a change can take effect on); and in
 * `transaction_details` its rating_date (`ratingDate`), what the entry charges
 * (`chargedAmounts`) and the fee where the pipeline fills it (`isPricedOn`), empty where that is
 * not known. A quote held to reading with no charge worked out shows what it was
 * kept with.
 */
function withWorkedOut(form: FormSpec, values: RowsByTable, rows: RowsByTable, price: SamplePrice | null, earliest: string | null, readOnly: boolean): RowsByTable {
  const passed = quoteChecks(form, values, checkedPrice(price), earliest).every((check) => check.passed)
  const [details = {}, ...rest] = rows[QUOTE_DETAILS_NAME] ?? []
  const transaction: SampleRow = { ...rows[TRANSACTION_NAME]?.[0], [ENTRY_DETAILS.rating_date]: ratingDate(entryDetails(rows)) ?? "" }
  const settled = { ...rows, [QUOTE_DETAILS_NAME]: [{ ...details, [QUOTE_DETAILS.validation_passed]: passed }, ...rest], [TRANSACTION_NAME]: [transaction] }
  const table = form.schema.tables.find(isTransaction)
  const charge = price?.charge ?? null
  if (table === undefined || (charge === null && readOnly)) return settled
  const amounts = charge && chargedAmounts(charge)
  const [answered = {}] = price?.tables[TRANSACTION_NAME] ?? []
  const type = transactionType(values)
  const charged = table.inputs.flatMap(({ name }): [string, string][] => {
    if (isChargeWorkedOut(table, name)) return [[name, String(amountCharged(amounts, name) ?? "")]]
    return isFee(table, name) && isPricedOn(table, name, type) ? [[name, holdsOutput(answered[name]) ? String(answered[name]) : ""]] : []
  })
  return { ...settled, [TRANSACTION_NAME]: [{ ...transaction, ...Object.fromEntries(charged) }] }
}

/** The schema as a quote with `visibility` reads it, made again only when either changes. */
const useQuoted = (schema: FormSchema | null, visibility: SheetVisibility): FormSchema =>
  useMemo(() => (schema === null ? NO_SCHEMA : quotedSchema(schema, visibility.hidden)), [schema, visibility])

/** `form` with its sheet `page` always shown: the sheet's conditions set aside, the rest as they are. */
function withSheetShown(form: FormSpec, page: Page): FormSpec {
  if (page.show_when.conditions.length === 0) return form
  return { ...form, pages: form.pages.map((sheet) => (sheet === page ? { ...page, show_when: { ...page.show_when, conditions: [] } } : sheet)) }
}

/**
 * A new quote while building: the sheets as an underwriter's new quote opens them, holding
 * its columns' defaults and nothing priced, the sheet being built decided as if it showed,
 * so its own conditions fade nothing on it: its tab marks it hidden. Its cells are drawn as
 * a new quote's, not as a read-only quote's, and take no typing: the sheet holds them inert
 * while building.
 */
export function useNewQuoteValues(active = true): SheetValues {
  const form = useWorkbenchFormStore((s) => (active ? s.form : null))
  const pageId = useWorkbenchViewStore((s) => s.pageId)
  const schema = form?.schema ?? null
  // A new quote holds the schema's defaults alone.
  const rows = useMemo(() => (schema === null ? NO_ROWS : withPresetRows(schema, newQuoteValues(schema))), [schema])
  const built = useMemo(() => (form === null ? null : withSheetShown(form, activePage(form, pageId))), [form, pageId])
  // Nothing is priced while building: every output is empty.
  const shown = useMemo(() => (built === null ? NO_VISIBILITY : withPrice(built, rows, sheetVisibility(built, rows), null)), [built, rows])
  const visibility = useSteadyVisibility(shown)
  const quoted = useQuoted(schema, visibility)
  return useMemo<SheetValues>(
    () => ({
      rows,
      setCell: TYPE_NOTHING,
      setRows: TYPE_NOTHING,
      price: null,
      basis: "",
      problems: NO_PROBLEMS,
      visibility,
      quoted,
      readOnly: false,
      locked: NOTHING_LOCKED,
      fixedRows: NOTHING_LOCKED,
      appSet: NOTHING_LOCKED,
      exportCells: null,
      importRows: null,
    }),
    [rows, visibility, quoted],
  )
}

/**
 * The form's sample in Preview: typed there, each edit undone like any other, priced live,
 * and checked against the columns' rules once anything is typed. Ordinary field problems
 * are marked; a typed index's problems also stop pricing.
 */
export function useSampleValues(active = true): SheetValues {
  const form = useWorkbenchFormStore((s) => (active ? s.form : null))
  const change = useWorkbenchFormStore((s) => s.change)
  const price = useWorkbenchPricingStore((s) => s.price)
  // A price made in another context (the pipeline, its data or source moved) shows stale.
  const context = usePricingContext()
  const schema = form?.schema ?? null
  const sample = form?.sample ?? null
  const rows = useMemo(
    () => (form === null || schema === null || sample === null ? NO_ROWS : withStandIn(form, withWorkedOut(form, sample, withPresetRows(schema, sample), price, sampleEarliest(form), false))),
    [form, schema, sample, price],
  )
  // What takes no typing on the sample as in the app: one set for the same schema and change.
  const type = transactionType(sample ?? NO_ROWS)
  const appSet = appSetColumns(form, type)
  const locked = lockedColumns(form, sample ?? NO_ROWS)
  const shown = useMemo(() => (form === null ? NO_VISIBILITY : withPrice(form, form.sample, sheetVisibility(form, form.sample), price)), [form, price])
  const visibility = useSteadyVisibility(shown)
  const quoted = useQuoted(schema, visibility)
  const eligible = useMemo(() => form !== null && quoteEligible(form, form.sample, appSet), [form, appSet])
  const problems = useMemo(() => (eligible && form !== null ? cellProblems(form, quoted, rows) : NO_PROBLEMS), [eligible, form, quoted, rows])
  const basis = useMemo(() => (form === null ? "" : previewBasis(form, context)), [form, context])
  // The workbook holds the sample as last priced, so it runs while that price is current.
  const exportCells = useMemo<CellsExporter | null>(
    () => (form === null || price === null || !isCharged(price) || price.basis !== basis ? null : (componentId) => exportWorkbenchFile(form, componentId, price)),
    [form, price, basis],
  )
  const importRows = useMemo<RowsImporter | null>(
    () => (form === null || type === "cancellation" ? null : (componentId, file) => importWorkbenchRows(form, componentId, form.sample, file)),
    [form, type],
  )
  return useMemo<SheetValues>(
    () => ({
      rows,
      setCell: (tableId, row, columnId, value) => {
        if (!locked.has(columnKey(tableId, columnId))) change((spec) => withSampleCell(spec, tableId, row, columnId, value))
      },
      // Rows set whole, as an Import sets them, change no cell of one either.
      setRows: (rowsByTable) => change((spec) => withSampleRows(spec, withLocked(spec.schema, spec.sample, rowsByTable, lockedColumns(spec, spec.sample)))),
      price,
      basis,
      problems,
      visibility,
      quoted,
      readOnly: false,
      locked,
      fixedRows: NOTHING_LOCKED,
      appSet,
      exportCells,
      importRows,
    }),
    [rows, change, locked, appSet, price, basis, problems, visibility, quoted, exportCells, importRows],
  )
}

/**
 * The underwriter app's quote: priced as it is entered, whatever its cells hold, checked
 * against the columns' rules once anything beyond its defaults is typed while it may
 * change, and read as the server makes the quote, without the values the sheets hide. One
 * being amended keeps its price for whatever is typed, and the cells Haute works out.
 */
export function useQuoteValues(active = true): SheetValues {
  const form = useWorkbenchFormStore((s) => (active ? s.form : null))
  const quote = useWorkbenchPreviewStore((s) => s.quote)
  const price = useWorkbenchPreviewStore((s) => s.price)
  const setCell = useWorkbenchPreviewStore((s) => s.setCell)
  const setRows = useWorkbenchPreviewStore((s) => s.setRows)
  const readOnly = useWorkbenchPreviewStore((s) => s.readOnly)
  const amending = useWorkbenchPreviewStore((s) => s.amending)
  const earliest = useWorkbenchPreviewStore((s) => s.earliest)
  const laterTerm = useWorkbenchPreviewStore((s) => s.laterTerm)
  const exportCells = useWorkbenchPreviewStore((s) => s.exporter)
  const importer = useWorkbenchPreviewStore((s) => s.importer)
  const schema = form?.schema ?? null
  const rows = useMemo(
    () => {
      if (form === null || schema === null) return quote
      const placed = withPresetRows(schema, quote)
      return amending === null ? withWorkedOut(form, quote, placed, price, earliest, readOnly) : placed
    },
    [form, schema, quote, price, earliest, readOnly, amending],
  )
  const shown = useMemo(() => (form === null ? NO_VISIBILITY : withPrice(form, quote, sheetVisibility(form, quote), price)), [form, quote, price])
  const visibility = useSteadyVisibility(shown)
  const quoted = useQuoted(schema, visibility)
  // What takes no typing on the quote by what it is: one set for the same schema and change.
  const type = transactionType(quote)
  const appSet = appSetColumns(form, type)
  const locked = amending?.locked ?? lockedColumns(form, quote, laterTerm)
  const fixedRows = amending?.fixedRows ?? NOTHING_LOCKED
  // As the server counts typing: what the sheets show, the details the app sets and the defaults aside.
  const typed = useMemo(() => !readOnly && form !== null && quoteEligible(form, quote, appSet), [readOnly, form, quote, appSet])
  const problems = useMemo(() => (typed && form !== null ? cellProblems(form, quoted, rows, amending?.held) : NO_PROBLEMS), [typed, form, quoted, rows, amending])
  const typedBasis = useMemo(() => (form === null ? "" : basisOf(form, quote, visibility.hidden)), [form, visibility, quote])
  // The agreed price is current whatever an amendment types.
  const basis = amending !== null && price !== null ? price.basis : typedBasis
  const importRows = useMemo<RowsImporter | null>(
    () => (importer === null || readOnly || amending !== null || type === "cancellation" ? null : (componentId, file) => importer(componentId, quote, file)),
    [importer, readOnly, amending, type, quote],
  )
  return useMemo<SheetValues>(
    () => ({ rows, setCell, setRows, price, basis, problems, visibility, quoted, readOnly, locked, fixedRows, appSet, exportCells, importRows }),
    [rows, setCell, setRows, price, basis, problems, visibility, quoted, readOnly, locked, fixedRows, appSet, exportCells, importRows],
  )
}

/**
 * Which sheets and components show, for what draws outside the sheet (the tabs): a new
 * quote's while building, nothing priced; in Preview, the sample's, or the quote's in the
 * underwriter app, each with the price it shows.
 */
export function useSheetVisibility(): SheetVisibility {
  const form = useWorkbenchFormStore((s) => s.form)
  const previewing = useWorkbenchViewStore((s) => s.mode === "preview")
  const quote = useWorkbenchPreviewStore((s) => s.quote)
  const quotePrice = useWorkbenchPreviewStore((s) => s.price)
  const samplePrice = useWorkbenchPricingStore((s) => s.price)
  const underwriterApp = useWorkbenchViewStore((s) => s.underwriterApp)
  const values = form === null ? null : !previewing ? newQuoteValues(form.schema) : underwriterApp ? quote : form.sample
  const price = !previewing ? null : underwriterApp ? quotePrice : samplePrice
  return useMemo(() => (form === null || values === null ? NO_VISIBILITY : withPrice(form, values, sheetVisibility(form, values), price)), [form, values, price])
}
