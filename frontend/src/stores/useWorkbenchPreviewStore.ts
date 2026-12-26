/**
 * Zustand store for the underwriter app's quote (specs/workbench): the quote keyed into the
 * sheets, never undone, and what pricing it through the app's quote pricer gave, with the
 * basis it was priced for, or why there is no price. The quote is priced as soon as a value
 * is entered, whatever its cells hold, and as it opens while it may change and has no price; a
 * quote with nothing typed in the cells the sheets show, the details the app sets and the
 * defaults a new quote starts with aside, is not priced. The app opens a saved quote into it, with its price, and holds it read only while
 * the quote may not change. What takes no typing follows from what the quote is, its
 * transaction_type (`lockedColumns`), or, for a quote being amended, from what the app gives
 * (`amend`): such a quote is never priced, its price the one it was agreed at.
 */
import { create } from "zustand"
import { apiErrorMessage } from "../api/errors"
import type { CellsExporter } from "../api/workbench"
import type { RowsImporter } from "../api/workbenchImport"
import { transactionType } from "../utils/quoteIdentity"
import { appSetColumns, basisOf, columnKey, lockedColumns, quoteEligible, quoteIndexProblems, withLocked } from "../utils/sheetVisibility"
import { withCell, withTyped, type SampleRow, type SampleValue } from "../utils/workbenchForm"
import useWorkbenchFormStore from "./useWorkbenchFormStore"
import { pricingLoop } from "./pricingLoop"
import useWorkbenchPricingStore, { type SamplePrice } from "./useWorkbenchPricingStore"
import { answer, newest, requestKind, watch } from "../utils/answers"

/** What the sheets of a quote being amended take, as the app works it out. */
export interface AmendingSheets {
  /** The columns, by `columnKey`, whose cells take no typing. */
  locked: ReadonlySet<string>
  /** The tables whose rows stay the rows they are, none added, taken off or moved. */
  fixedRows: ReadonlySet<string>
  /** Whether a cell of `row` is held to its column's rules: one the amendment changes. */
  held: (table: string, row: SampleRow, column: string) => boolean
  /** Whether a table takes `rows` in place of those it has: any, but for one of `fixedRows` its own alone. */
  takesRows: (table: string, rows: readonly SampleRow[]) => boolean
}

interface WorkbenchPreviewState {
  /** The quote, by table name, rows keyed by column name, as typed. */
  quote: Record<string, SampleRow[]>
  /** What the last pricing of the quote gave, for the basis it was priced for. */
  price: SamplePrice | null
  /** Why the quote has no price, as the toolbar says it, until a pricing succeeds. */
  error: string | null
  pricing: boolean
  /** The quote may not change: its cells take no typing and it is not priced. */
  readOnly: boolean
  /** What the sheets take of the quote being amended, whose price stands; null while none is. */
  amending: AmendingSheets | null
  /**
   * The earliest day the quote, an MTA or a cancellation, can take effect on, which its checks
   * hold its date to, as the app answers it; null for any other quote.
   */
  earliest: string | null
  /** Whether the quote is of a term after its reference's first, a renewal whatever is typed (`lockedColumns`). */
  laterTerm: boolean
  /**
   * How many quotes have been opened (`open`, never `adopt`): what the view keeps for one
   * quote, the sections the underwriter opened and closed, starts again at the next.
   */
  opened: number
  /** Set one cell, adding empty rows up to it, and price it; a locked column's is not set. */
  setCell: (tableId: string, row: number, columnId: string, value: SampleValue) => void
  /** Replace tables' rows, as a grid adds and deletes a row in every table it shows, and price them. */
  setRows: (rowsByTable: Record<string, SampleRow[]>) => void
  /**
   * Put a quote in place of the one there, with the price it was saved with (null when
   * unpriced), read only or not; a pricing under way is nobody's, and a quote that may
   * change and has no price is priced once the pause has passed.
   */
  open: (quote: Record<string, SampleRow[]>, price: SamplePrice | null, readOnly: boolean) => void
  /**
   * As `open`, for the quote open already: its own values put back, as a save's answer or a
   * draft restored leaves them, so the view keeps what it keeps for it (`opened` unmoved).
   */
  adopt: (quote: Record<string, SampleRow[]>, price: SamplePrice | null, readOnly: boolean) => void
  /** As `adopt`, for the quote open being amended at `price`, its sheets taking what `amending` says. */
  amend: (quote: Record<string, SampleRow[]>, price: SamplePrice | null, amending: AmendingSheets) => void
  /** Hold the quote read only, or let it change, pricing it then if it has no price. */
  setReadOnly: (readOnly: boolean) => void
  /** Take what the app knows of the quote that its cells do not say. */
  setStanding: (standing: { earliest: string | null; laterTerm: boolean }) => void
  /** What runs an Export of the quote the sheets show, which the app sets while it may be exported; null while none may run. */
  exporter: CellsExporter | null
  setExporter: (exporter: CellsExporter | null) => void
  /** What runs an Import on a quote's values, which the app sets for its release; null while none may run. */
  importer: QuoteImporter | null
  setImporter: (importer: QuoteImporter | null) => void
  /** Price the quote on the next task (`pricingLoop`'s `schedule`). */
  schedule: () => void
  /**
   * Price the quote as it is now, through the quote pricer the host set, the underwriter
   * app's, unless it is read only or being amended, already priced for these values, or holds nothing typed
   * in the cells the sheets show, the details the app sets and the defaults aside, when it has no price and
   * nothing to say: a deployed request never holds a blank quote. While a typed index has a
   * problem (`quoteIndexProblems`) it has no price and its first message as the error. The
   * quote is read as the server makes it, the cells the sheets hide left out, and priced
   * whatever else its cells hold. One pricing runs at a time: asked again meanwhile, it prices once more when it
   * finishes, on the quote as it is then. An answer that arrives after another quote was
   * opened, or after the host dropped its pricer, is nobody's.
   */
  priceNow: () => Promise<void>
  /**
   * Price now what waits for typing to pause, and wait for the pricing under way to finish,
   * again for a value entered meanwhile, until nothing waits and nothing runs: a save keeps
   * the price the quote has once it settles.
   */
  settle: () => Promise<void>
}

/** What runs an Import, by its id, on the quote's `values`, with the file picked for a file Import. */
export type QuoteImporter = (componentId: string, values: Record<string, SampleRow[]>, file: File | null) => ReturnType<RowsImporter>

/** The pricing asked for last; an answer to an earlier one is dropped. */
const pricings = requestKind()

/** No column locked: every cell takes typing. */
export const NOTHING_LOCKED: ReadonlySet<string> = new Set()

const useWorkbenchPreviewStore = create<WorkbenchPreviewState>()((set, get) => {
  const priceOnce = async () => {
    const { form, status } = useWorkbenchFormStore.getState()
    const { quotePricer } = useWorkbenchPricingStore.getState()
    const { quote, readOnly, amending, price } = get()
    if (readOnly || amending !== null || form === null || status !== "ready" || quotePricer === null) return
    if (!quoteEligible(form, quote, appSetColumns(form, transactionType(quote)))) {
      set({ price: null, error: null })
      return
    }
    // A typed index blank, repeated or too long keys no row: the server refuses the quote.
    const [unkeyed] = quoteIndexProblems(form, quote)
    if (unkeyed !== undefined) {
      set({ price: null, error: unkeyed.message })
      return
    }
    const basis = basisOf(form, quote)
    if (price !== null && price.basis === basis) return
    // Another quote opened meanwhile, or the host left: the answer is nobody's.
    const belongsTo = [newest(pricings), watch(useWorkbenchPricingStore, (state) => state.quotePricer)] as const
    set({ error: null })
    await answer(belongsTo, () => quotePricer(form, quote), {
      ok: (priced) => set({ price: { basis, ...priced } }),
      failed: (error) => set({ price: null, error: `Pricing failed: ${apiErrorMessage(error)}` }),
    }, { pending: (pricing) => set({ pricing }) })
  }
  const loop = pricingLoop(priceOnce)
  // A quote put on the sheets, another than the one there (`opened` counting it) or its own values back.
  const put = (quote: Record<string, SampleRow[]>, price: SamplePrice | null, readOnly: boolean, another: boolean, amending: AmendingSheets | null = null) => {
    pricings.bump()
    loop.cancel()
    set((s) => ({ quote, price, error: null, pricing: false, readOnly, amending, opened: another ? s.opened + 1 : s.opened }))
    if (!readOnly && price === null) get().schedule()
  }
  /** The columns whose cells take no typing in the quote as it is now. */
  const lockedNow = (): ReadonlySet<string> => {
    const { amending, quote, laterTerm } = get()
    return amending?.locked ?? lockedColumns(useWorkbenchFormStore.getState().form, quote, laterTerm)
  }

  return {
    quote: {},
    price: null,
    error: null,
    pricing: false,
    readOnly: false,
    amending: null,
    earliest: null,
    laterTerm: false,
    opened: 0,
    exporter: null,
    importer: null,
    setCell: (tableId, row, columnId, value) => {
      const { quote, readOnly, amending } = get()
      if (readOnly || lockedNow().has(columnKey(tableId, columnId))) return
      const { form } = useWorkbenchFormStore.getState()
      const typed = form === null ? { [tableId]: withCell(quote[tableId] ?? [], row, columnId, value) } : withTyped(form.schema, quote, tableId, row, columnId, value)
      if (amending !== null && !amending.takesRows(tableId, typed[tableId])) return
      set({ quote: { ...quote, ...typed } })
      get().schedule()
    },
    setRows: (rowsByTable) => {
      const { form } = useWorkbenchFormStore.getState()
      const { readOnly, amending, quote } = get()
      if (readOnly || form === null) return
      const taken = amending === null ? rowsByTable : Object.fromEntries(Object.entries(rowsByTable).filter(([table, rows]) => amending.takesRows(table, rows)))
      set({ quote: { ...quote, ...withLocked(form.schema, quote, taken, lockedNow()) } })
      get().schedule()
    },
    open: (quote, price, readOnly) => put(quote, price, readOnly, true),
    adopt: (quote, price, readOnly) => put(quote, price, readOnly, false),
    amend: (quote, price, amending) => put(quote, price, false, false, amending),
    setReadOnly: (readOnly) => {
      set({ readOnly })
      if (!readOnly) get().schedule()
    },
    setStanding: ({ earliest, laterTerm }) => set({ earliest, laterTerm }),
    setExporter: (exporter) => set({ exporter }),
    setImporter: (importer) => set({ importer }),
    schedule: loop.schedule,
    priceNow: loop.priceNow,
    settle: loop.settle,
  }
})

export default useWorkbenchPreviewStore
