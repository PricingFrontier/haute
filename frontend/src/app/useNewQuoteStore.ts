/**
 * The New quote window (specs/workbench): where the underwriter keys a new quote's reference
 * and the quote_details columns they type before the quote is made, over the page it was
 * asked for from, which it leaves as it was. New quote starts it from a new quote's defaults;
 * Duplicate, Renew and Create alternative from a quote's values as the store keeps them on the
 * current sheets, its reference blank, a renewal ticked as one, an alternative under its
 * source's reference, which takes no typing; Save as new from the values on the open quote's
 * sheets. The reference and the quote's name must be keyed, the name as it is never changed
 * after: a required detail left empty is asked for as the quote is marked final. Create makes
 * the whole creation once and keeps it in the tab as it is sent: refused, it is let go and the
 * window takes typing again, saying why; unanswered, it may have been made, so it is kept and
 * sent again exactly as it was, and offered back the next time the app opens in the tab,
 * before anything else is made.
 */
import { create } from "zustand"
import { createAppQuote, openAppQuote, type QuoteSource } from "../api/app"
import { contentWithout, keyedWriteSettled, sendHeld, type KeyedHold } from "../api/keyedWrites"
import { apiErrorCode, apiErrorRawDetail } from "../api/errors"
import type { FormSpec } from "../api/types"
import useToastStore from "../stores/useToastStore"
import useWorkbenchPreviewStore from "../stores/useWorkbenchPreviewStore"
import { cellKey, cellProblem, newQuoteValues } from "../utils/sheetValues"
import { columnKey } from "../utils/sheetVisibility"
import { untypedDetails } from "../utils/quoteIdentity"
import { QUOTE_DETAILS, QUOTE_DETAILS_NAME, managedDetails, referenceName, type SampleRow, type SampleValue, type ShownField } from "../utils/workbenchForm"
import { answer, newest, requestKind, under } from "../utils/answers"
import {
  appErrorMessage,
  asRenewal,
  clearDraft,
  forgetCreation,
  keepCreation,
  keptCreationKey,
  operationKey,
  readDraft,
  readKeptCreation,
  referenceProblem,
  referenceWords,
  releaseMoved,
  valuesKey,
  withoutAppDetails,
  type KeptCreation,
  type Values,
} from "./quoteValues"
import { editPath, navigate } from "./route"
import useAppStore from "./useAppStore"
import useOpenQuoteStore, { openDraftKey } from "./useOpenQuoteStore"

/** The quote_details column of the quote's name, keyed in the window and never changed after. */
export const NAME_COLUMN = QUOTE_DETAILS.quote_name

/** The columns that say what a change is, which a new quote holds none of. */
const NOT_TYPED: ReadonlySet<string> = new Set(untypedDetails("new"))

/** A quote made from another in the window: a duplicate, a renewal or an alternative. */
export interface WindowOrigin extends QuoteSource {
  relation: "duplicate" | "renewal" | "alternative"
}

/**
 * Where the window is: being filled from a quote, or failing to be; taking typing; sending
 * its creation; sent with no answer, or a server failure, so its creation may have been made;
 * or offering back a creation kept in the tab.
 */
export type WindowStatus = "loading" | "failed" | "editing" | "sending" | "unknown" | "offered"

export interface NewQuoteWindow {
  title: string
  status: WindowStatus
  /** The reference keyed, as typed. */
  reference: string
  /** The window's quote_details cells, by column name: the columns the underwriter types. */
  details: SampleRow
  /** The values the creation is made over: a new quote's defaults, its source's values or the sheets'. */
  base: Values
  source: QuoteSource | null
  /** Each row of its source that has no place on the current sheets, `table row N (value)`. */
  dropped: string[]
  /** Why the last Create was refused or found no answer, or why the window could not be filled. */
  error: string | null
  /** The quote holding the reference keyed, when that refused it. */
  taken: { reference: string; option: number; label: string } | null
  /** The page was drawn for an earlier release: refused until reloaded. */
  releaseMoved: boolean
  /** Create was pressed with the reference empty: it says so too. */
  checked: boolean
  /** The creation sent and not answered, kept in the tab. */
  kept: KeptCreation | null
  /** The address the window opened at: moving elsewhere, Back or Forward, closes it. */
  address: string
  /** Opened at an address of its own, `/quotes/new`: closing it replaces that with `/`. */
  addressed: boolean
  /** Save as new: the open quote's draft of these values, let go once the quote is made. */
  savedFrom: { draftKey: string | null; values: Values } | null
}

interface NewQuoteState {
  /** The window open; null while none is. */
  shown: NewQuoteWindow | null
  /** Open the window for a new quote, from its columns' defaults. */
  openNew: (options?: { addressed?: boolean }) => void
  /** Open the window for a duplicate or a renewal of `from`, filled from it. */
  openDerived: (from: WindowOrigin, options?: { label?: string; addressed?: boolean }) => Promise<void>
  /** Open the window over the open quote, its save refused, filled from the values on its sheets. */
  openSaveAsNew: () => void
  /** Offer back a creation kept in the tab, its answer lost: true when there is one. */
  offerKept: () => boolean
  setReference: (reference: string) => void
  setDetail: (columnId: string, value: SampleValue) => void
  /** Make the quote, once every field fits; with a field that does not, mark them all. */
  create: () => Promise<void>
  /** Send the kept creation again, exactly as it was. */
  tryAgain: () => Promise<void>
  /** Close the window: one that has sent nothing makes nothing, one whose creation is unanswered keeps it. */
  close: () => void
  /** Close the window where it is, as the page moved on: nothing is sent and no address replaced. */
  leave: () => void
  /** Let the kept creation go, and close the window. */
  discard: () => void
}

/**
 * The window's fields: the reference, the quote_details column the release's form names it
 * (`referenceName`), keyed in the window alone, and the quote's name, both required, then the
 * other columns of quote_details the underwriter types on a new quote, in the table's order.
 */
export function windowFields(form: FormSpec): ShownField[] {
  const table = form.schema.tables.find((candidate) => candidate.name === QUOTE_DETAILS_NAME)
  if (table === undefined) return []
  const named = referenceName(form)
  const managed = managedDetails(named)
  const reference = table.inputs.find((column) => column.name === named)
  const typed = table.inputs
    .filter((column) => !managed.has(column.name) && !NOT_TYPED.has(column.name))
    .map((column) => (column.name === NAME_COLUMN ? { ...column, required: true } : column))
  const columns = [...(reference === undefined ? [] : [{ ...reference, required: true }]), ...typed]
  return columns.map((column) => ({ key: columnKey(table.name, column.name), found: { table, column } }))
}

/**
 * What stops each of `form`'s window's fields fitting, by `cellKey`: the reference's rules,
 * said of it as the form names it, the quote's name left empty, and each other column's
 * (`cellProblem`) but whether it is required, which marking the quote final asks, checked
 * whatever the sheets show and whatever else is typed.
 */
export function windowProblems(form: FormSpec, fields: readonly ShownField[], reference: string, details: SampleRow): Record<string, string> {
  const problems: Record<string, string> = {}
  const named = referenceName(form)
  for (const { found } of fields) {
    if (found === null) continue
    const { table, column } = found
    const problem =
      column.name === named ? referenceProblem(reference, referenceWords(form)) : cellProblem({ ...column, required: column.name === NAME_COLUMN }, details[column.name])
    if (problem !== null) problems[cellKey(table.name, 0, column.name)] = problem
  }
  return problems
}

/** The reference's name in the release's form the app holds, which the window's values are read by. */
const heldReference = (): string => referenceName(useAppStore.getState().form)

/** The quote_details cells of `values` the underwriter types on a new quote: the app's own left out, and what change the quote they are from is. */
function typedDetails(values: Values): SampleRow {
  const managed = managedDetails(heldReference())
  const row = values[QUOTE_DETAILS_NAME]?.[0] ?? {}
  return Object.fromEntries(Object.entries(row).filter(([id]) => !managed.has(id) && !NOT_TYPED.has(id)))
}

/** `base` with the window's details over its quote_details, the app's own left out: what the quote is made of. */
function creationValues(base: Values, details: SampleRow): Values {
  return { ...base, [QUOTE_DETAILS_NAME]: [{ ...typedDetails(base), ...details }] }
}

/** The quote holding a reference, as a `reference_taken` refusal names it. */
function takenBy(error: unknown): { reference: string; option: number; label: string } | null {
  const { reference, option, label } = apiErrorRawDetail(error) ?? {}
  return typeof reference === "string" && typeof option === "number" && typeof label === "string" ? { reference, option, label } : null
}

/** Where the creation is kept in this tab; null before the release is read. */
function keptKey(): string | null {
  const { release } = useAppStore.getState()
  return release === null ? null : keptCreationKey(release.pipeline_name || "app", release.principal)
}

const here = (): string => `${window.location.pathname}${window.location.search}`

/** A window for `title`, taking typing, over `base`. */
function opened(title: string, base: Values, source: QuoteSource | null, addressed: boolean): NewQuoteWindow {
  return {
    title,
    status: "editing",
    reference: "",
    details: typedDetails(base),
    base,
    source,
    dropped: [],
    error: null,
    taken: null,
    releaseMoved: false,
    checked: false,
    kept: null,
    address: here(),
    addressed,
    savedFrom: null,
  }
}

/** The window filling being read, newest wins: a quote read after the window closed or opened again fills nothing. */
const fills = requestKind()

const useNewQuoteStore = create<NewQuoteState>()((set, get) => {
  const update = (change: Partial<NewQuoteWindow>): void => {
    const { shown } = get()
    if (shown !== null) set({ shown: { ...shown, ...change } })
  }

  /** Whoever is signed in may make quotes, and the window is free for one. */
  const free = (): boolean => get().shown === null && (useAppStore.getState().release?.can_edit ?? true)

  /** Send `creation`, kept in the tab, and act on its answer. */
  const send = async (creation: KeptCreation): Promise<void> => {
    const key = keptKey()
    const sentFrom = here()
    update({ status: "sending", kept: creation, error: null, taken: null, releaseMoved: false })
    // Kept in this browser until an answer settles it: answered, or refused, it is made or
    // never will be, and the tab keeps it no longer.
    const hold: KeyedHold<KeptCreation> = {
      held: () => (key === null ? null : readKeptCreation(key)),
      hold: (kept) => {
        if (key === null) return
        if (kept === null) forgetCreation(key)
        else keepCreation(key, kept)
      },
      key: (kept) => kept.operation,
      content: (kept) => contentWithout(kept, "operation"),
    }
    // An alternative is made under its source's reference, so it names none of its own.
    const sending = sendHeld(hold, creation, ({ operation, form_revision, release, values, source, reference }, ticket) =>
      createAppQuote({ operation, form_revision, release, values }, source, source?.relation === "alternative" ? null : reference, ticket))
    // The window closes nothing while it sends (`shut`), and opens no other: its answer is always
    // the window's.
    await answer([under(fills)], sending, {
      ok: async (made) => {
        const done = get().shown
        set({ shown: null })
        const savedAsNew = done?.savedFrom != null
        // Saved as new: the open quote's values kept in this browser are in the new quote now.
        if (done?.savedFrom != null) {
          const { draftKey, values: sheets } = done.savedFrom
          const draft = draftKey === null ? null : readDraft(draftKey)
          if (draftKey !== null && draft !== null && valuesKey(draft.values) === valuesKey(sheets)) clearDraft(draftKey)
          useToastStore.getState().addToast("success", `Saved as ${made.quote.label}`)
        }
        // Answered once the page moved on, Back included, the quote is made and the page stays,
        // as it does when the leave guard keeps the quote behind the window: either says so.
        const opened = here() === sentFrom && (await navigate(editPath(made.quote.reference, made.quote.option), { force: savedAsNew })) === "moved"
        if (!opened && !savedAsNew) useToastStore.getState().addToast("success", `Made ${made.quote.label}`)
      },
      failed: (error) => {
        if (keyedWriteSettled(error)) {
          // Refused, it was not made and never will be: the window takes typing again, saying why.
          const moved = releaseMoved(error)
          if (moved) useAppStore.getState().noteReleaseChanged()
          update({
            status: "editing",
            kept: null,
            error: appErrorMessage(error),
            taken: apiErrorCode(error) === "reference_taken" ? takenBy(error) : null,
            releaseMoved: moved,
          })
        } else {
          // No answer, or a server failure: it may have been made, so it stays kept.
          update({ status: "unknown", error: appErrorMessage(error, { oneLine: true }) })
        }
      },
    })
  }

  const offerKept = (): boolean => {
    const key = keptKey()
    const kept = key === null ? null : readKeptCreation(key)
    if (kept === null || get().shown !== null) return false
    fills.bump()
    set({
      shown: {
        ...opened(kept.title, kept.values, kept.source, false),
        status: "offered",
        reference: kept.reference,
        details: typedDetails(kept.values),
        kept,
      },
    })
    return true
  }

  const shut = (replaceAddress: boolean): void => {
    const { shown } = get()
    if (shown === null || shown.status === "sending") return
    fills.bump()
    set({ shown: null })
    if (replaceAddress && shown.addressed) void navigate("/", { replace: true, force: true })
  }

  return {
    shown: null,

    openNew: (options = {}) => {
      // A creation kept, its answer lost, is offered back before anything else is made.
      if (!free() || offerKept()) return
      const { form } = useAppStore.getState()
      if (form === null) return
      fills.bump()
      set({ shown: opened("New quote", structuredClone(newQuoteValues(form.schema)) as Values, null, options.addressed ?? false) })
    },

    openDerived: async (from, options = {}) => {
      if (!free() || offerKept()) return
      const named = options.label === undefined ? "quote" : options.label
      const title = from.relation === "renewal" ? `Renew ${named}` : from.relation === "alternative" ? `Alternative of ${named}` : `Duplicate ${named}`
      const source = { reference: from.reference, option: from.option, relation: from.relation }
      const belongsTo = [newest(fills)] as const
      // An alternative is the source's next option, under its reference.
      const reference = from.relation === "alternative" ? from.reference : ""
      set({ shown: { ...opened(title, {}, source, options.addressed ?? false), reference, status: "loading" } })
      // Its values on the current sheets, without the details the app set for it.
      await answer(belongsTo, openAppQuote(from.reference, from.option), {
        ok: (read) => {
          const values = withoutAppDetails(read.values as Values, heldReference())
          const base = from.relation === "renewal" ? asRenewal(values) : values
          update({ status: "editing", base, details: typedDetails(base), dropped: read.dropped })
        },
        failed: (error) => update({ status: "failed", error: appErrorMessage(error) }),
      })
    },

    openSaveAsNew: () => {
      if (!free() || offerKept()) return
      const open = useOpenQuoteStore.getState()
      const origin = open.conflict?.quote ?? open.quote
      if (origin === null) return
      // The values on the sheets, unsaved ones and all, as they are now.
      const values = structuredClone(useWorkbenchPreviewStore.getState().quote) as Values
      const source = { reference: origin.reference, option: origin.option, relation: "duplicate" as const }
      fills.bump()
      set({ shown: { ...opened("Save as a new quote", values, source, false), savedFrom: { draftKey: openDraftKey(open), values } } })
    },

    offerKept,

    setReference: (reference) => {
      // An alternative's reference is its source's.
      const { shown } = get()
      if (shown?.status === "editing" && shown.source?.relation !== "alternative") update({ reference })
    },

    setDetail: (columnId, value) => {
      const { shown } = get()
      if (shown?.status === "editing") update({ details: { ...shown.details, [columnId]: value } })
    },

    create: async () => {
      const { shown } = get()
      const { form, revision, release } = useAppStore.getState()
      if (shown === null || shown.status !== "editing" || form === null || release === null) return
      if (Object.keys(windowProblems(form, windowFields(form), shown.reference, shown.details)).length > 0) {
        update({ checked: true })
        return
      }
      // Made once and kept in the tab as it is sent (`sendHeld`), never before: tried again,
      // after a reload too, it is sent as it was. A tab that keeps nothing sends it all the same.
      const creation: KeptCreation = {
        operation: operationKey(),
        form_revision: revision,
        release: release.id,
        reference: shown.reference.trim(),
        values: creationValues(shown.base, shown.details),
        source: shown.source,
        title: shown.title,
      }
      await send(creation)
    },

    tryAgain: async () => {
      const { shown } = get()
      if (shown === null || shown.kept === null || (shown.status !== "unknown" && shown.status !== "offered")) return
      await send(shown.kept)
    },

    close: () => shut(true),

    leave: () => shut(false),

    discard: () => {
      const key = keptKey()
      if (key !== null) forgetCreation(key)
      shut(true)
    },
  }
})

export default useNewQuoteStore
