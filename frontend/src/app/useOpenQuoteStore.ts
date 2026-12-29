/**
 * The quote open in the underwriter app (specs/workbench): a quote as the store keeps it,
 * opened to read or to edit, held by its editor while it is edited (`editAppQuote`, renewed by
 * `keepEditing`, let go by `stopEditing`), read only while someone else is; its values on the
 * sheets through Preview's store, read only while the quote may not change; its saves and changes, each over the version the values were opened
 * or saved at (`base`), a change's details taken onto the sheets, and each answer the open
 * quote's alone, dropped when another was opened meanwhile; the values kept in this browser
 * while they are not saved; what a save or change that could not be made offers instead; and
 * its amendment, opened over the quote's stored rows, typed on the sheets as a draft is and
 * priced as it is typed, kept in this browser apart from values to save, and applied
 * (`amending.ts`).
 * A quote under a new reference is made in the New quote window (`useNewQuoteStore`).
 */
import { create } from "zustand"
import {
  editAppQuote,
  amendAppQuote,
  exportAppQuote,
  fetchAppQuoteActivity,
  openAppQuote,
  openToAmend,
  releaseAppQuote,
  saveAppQuote,
  type QuoteChange,
  type QuoteChangeFields,
} from "../api/app"
import { contentWithout, keyedWriteSettled, sendHeld, type KeyedHold, type KeyedTicket } from "../api/keyedWrites"
import type { CellsExporter } from "../api/workbench"
import { commitOpenDrafts } from "../components/form/useCommittedDraft"
import { apiErrorMessage, apiErrorRawDetail, isStaleRevision } from "../api/errors"
import type { FormSpec, WorkbenchAppQuote, WorkbenchAppQuoteActivityResponse, WorkbenchAppQuoteResponse } from "../api/types"
import useWorkbenchFormStore from "../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore from "../stores/useWorkbenchPricingStore"
import { answer, ask, newest, requestKind, under, watch, type Part } from "../utils/answers"
import { QUOTE_DETAILS, referenceName, transactionType } from "../utils/quoteIdentity"
import { appSetColumns, basisOf, quoteEligible, quoteIndexProblems } from "../utils/sheetVisibility"
import { chargedAmounts } from "../utils/transactionDetails"
import {
  applyBlock,
  amendmentKey,
  amendmentPricer,
  keptSheets,
  readAmendment,
  restored,
  withoutRowKeys,
  type AmendmentDraft,
  type AmendmentOutcome,
  type AmendmentWrite,
  type Amending,
  type AnsweredAmendment,
} from "./amending"
import { amendBlock, isRenewed, savedBlock, takesAmendment } from "./quoteActions"
import { sendChange } from "./quoteChanges"
import {
  appDetails,
  appErrorMessage,
  cellPlaces,
  clearDraft,
  beingEditedBy,
  draftKey,
  lostPlaces,
  onSheets,
  operationKey,
  readDraft,
  refusalOf,
  releaseMoved,
  sameQuote,
  savedAt,
  savedPrice,
  withOtherRates,
  storeRefused,
  valuesKey,
  withAppDetails,
  withHiddenCells,
  withoutPlace,
  writeDraft,
  writeKept,
  writeSuperseded,
  type Draft,
  type PendingWrite,
  type QuoteWrite,
  type Refusal,
  type SavedAt,
  type Values,
} from "./quoteValues"
import { editPath, navigate, routePart, type QuoteMode } from "./route"
import useAppStore from "./useAppStore"
import useToastStore from "../stores/useToastStore"

/**
 * Why the quote's values may not change, or null when they may: one who may only read quotes,
 * opened to read, someone else editing it, archived, being amended, when its sheets take the
 * amendment's typing alone, its stage, or, an MTA or a cancellation at quote, something done
 * since that it would undo.
 */
export type ReadOnlyReason = "reader" | "read" | "editing" | "archived" | "amending" | "final" | "bound" | "actioned" | "declined" | "not_taken_up" | "out_of_date" | null

interface OpenQuoteState {
  status: "idle" | "loading" | "ready" | "error"
  loadError: string | null
  /** The quote whose opening the quote store refused, which a check past its bound may lift; asked for again quietly. */
  refusedOpen: { reference: string; option: number } | null
  /** The quote; null until it is read or made. */
  quote: WorkbenchAppQuote | null
  /**
   * The quote's version the values on the sheets are edited over, which a save and a change
   * name: the version as it was opened, saved or moved on by a change made here. Anything
   * else that refreshes the quote, a note, leaves it, so a save over a quote moved on
   * meanwhile is refused rather than written over it. Null while no quote is open.
   */
  base: number | null
  /** The values as the quote holds them: as opened or last saved, with the details a change made here set since. */
  savedValues: Values
  /** `savedValues` as a quote (`valuesKey`), which the values on the sheets are compared with. */
  baseline: string
  /** What the quote was last saved at: its output tables, as its pricing rendered them, and what it charges; null while it was saved unpriced. */
  savedAt: SavedAt | null
  saving: boolean
  /** A change other than a save is being made. */
  changing: boolean
  /** Why the last save or change failed, when no other notice says. */
  error: string | null
  /**
   * The quote moved on since it was opened, or a save repeated after a lost answer landed and
   * it moved on since: who moved it, and the quote as it is now when the refusal holds it.
   */
  conflict: { message: string; quote: WorkbenchAppQuote | null } | null
  /** The last save or Mark final was refused for the places it names. */
  refusal: Refusal | null
  /** The last save's price, made again on the server, was not the one the sheets showed. */
  moved: boolean
  /**
   * What has no place on the current sheets: each row of the quote, `table row N (value)`,
   * and each value restored from this browser, `table.column`.
   */
  dropped: string[]
  /** Values kept in the browser, not saved, offered back. */
  recovered: Draft | null
  /**
   * The write a save sent and has no answer to, or a server failure for: it may have landed,
   * so it is held, and repeated exactly, before anything else is saved.
   */
  pending: PendingWrite | null
  /** The amendment being typed on the sheets; null while none is. */
  amending: Amending | null
  /** An amendment kept in this browser and not applied, offered back. */
  offered: AmendmentDraft | null
  /** The amendment sent from the sheets with no answer to it, or a server failure for one: it may have been made, so it alone is sent until it is answered. */
  unanswered: AmendmentWrite | null
  /** What was done to the quote, and the quotes it came from and that were made from it; null until read. */
  activity: WorkbenchAppQuoteActivityResponse | null
  historyOpen: boolean
  /** How the quote open was opened: to read it, or to edit it. */
  mode: QuoteMode
  /** Who else is editing the quote opened to edit, which holds it read only; null when no one is. */
  editedBy: string | null
  /** The lease's renewals answered, each the page's cue to renew it again: no two at once. */
  renewals: number
  /** What became of values typed and not saved as someone else took the quote: kept in this browser, or lost to it; null with none. */
  heldTyping: "kept" | "lost" | null
  /** The quote this page holds to edit, or asked to, under its session: what is renewed and let go. */
  lease: { reference: string; option: number; session: string } | null
  /** Open the quote `reference`/`option` to read it, or to edit it, held as it opens unless someone else is editing it. */
  openQuote: (reference: string, option: number, mode?: QuoteMode) => Promise<void>
  /** Renew the lease of the quote open to edit; one someone else took holds it read only, what was typed kept. */
  keepEditing: () => Promise<void>
  /**
   * Take the quote again as the page is shown again as it was (the browser's back/forward
   * cache), under a new session: the release sent as it was hidden, and any renewal of the
   * session before, say nothing of this one whenever they are answered.
   */
  resumeEditing: () => Promise<void>
  /** Let the quote open to edit go, as the page leaves it; `keepalive` as the page closes. */
  stopEditing: (options?: { keepalive?: boolean }) => void
  /** Save the values on the sheets, once their pricing settles, over the version they are edited over. */
  save: () => Promise<WorkbenchAppQuote | null>
  /**
   * Make `change` to the open quote over the version its values are edited over. Given
   * `asked`, the quote the change was asked about (a question may be answered after the page
   * moved on), it is made only while that quote is the one open, and refused saying so otherwise.
   */
  change: <C extends QuoteChange>(change: C, fields: QuoteChangeFields<C>, asked?: WorkbenchAppQuote) => Promise<WorkbenchAppQuote | null>
  /**
   * Open the quote's sheets to an amendment: the quote read again as it is stored, at the price
   * it has, with `kept`, one kept in this browser, typed back on them.
   */
  startAmending: (kept?: AmendmentDraft) => Promise<void>
  /**
   * Apply the amendment on the sheets, one sent before with no answer to it in its place, or
   * one asked about and `answered`: the quote as it now stands, or what it is asked about first,
   * with nothing written; null when it was not made.
   */
  applyAmendment: (answered?: AnsweredAmendment) => Promise<AmendmentOutcome | null>
  /** Put the sheets back as the quote is stored, what was typed of an amendment gone. */
  stopAmending: () => void
  /** Forget the amendment offered back. */
  discardAmendment: () => void
  /**
   * Keep the values on the sheets, or the amendment typed on them, in this browser while
   * they are not saved, and drop what it kept once they are; false when the browser would
   * not keep them.
   */
  keepDraft: () => boolean
  /** Whether it was opened to be amended, which its page starts at once and then lets go of (`started`). */
  starting: boolean
  started: () => void
  /** Leave the quote: what is typed kept in this browser, and any answer still to come dropped. */
  close: () => void
  restoreDraft: () => void
  discardDraft: () => void
  loadActivity: () => Promise<void>
  setHistoryOpen: (open: boolean) => void
  dismiss: (notice: "error" | "conflict" | "refusal" | "moved" | "dropped") => void
}

type Closed = Omit<OpenQuoteState, "status" | "loadError" | "refusedOpen" | "historyOpen" | { [K in keyof OpenQuoteState]: OpenQuoteState[K] extends (...args: never[]) => unknown ? K : never }[keyof OpenQuoteState]>

/** Nothing open: what each open starts from. */
const CLOSED: Closed = {
  quote: null,
  base: null,
  savedValues: {},
  baseline: valuesKey({}),
  savedAt: null,
  saving: false,
  changing: false,
  error: null,
  conflict: null,
  refusal: null,
  moved: false,
  dropped: [],
  recovered: null,
  pending: null,
  amending: null,
  offered: null,
  unanswered: null,
  activity: null,
  mode: "read",
  editedBy: null,
  renewals: 0,
  heldTyping: null,
  lease: null,
  starting: false,
}

/** Why `quote` may not change. */
export function readOnlyReason(state: Pick<OpenQuoteState, "quote" | "mode" | "editedBy" | "amending">): ReadOnlyReason {
  if (!canEdit()) return "reader"
  if (state.mode === "read") return "read"
  if (state.editedBy !== null) return "editing"
  const { quote } = state
  if (quote === null) return null
  if (quote.archived) return "archived"
  if (state.amending !== null) return "amending"
  if (quote.stage !== "draft" && quote.stage !== "quote") return quote.stage
  return quote.out_of_date === null ? null : "out_of_date"
}

/** Whether a quote read only for `reason` still takes changes of its details: one open to edit, whatever its stage, unless it is archived or being amended. */
export const takesChanges = (reason: ReadOnlyReason): boolean => reason !== "reader" && reason !== "read" && reason !== "editing" && reason !== "archived" && reason !== "amending"

/**
 * Open `quote` to edit when no one else is editing it, held as the asker's; else say who is,
 * the page staying where it is. One that takes an amendment (`takesAmendment`), opened as it
 * `amends`, has its details amended at once.
 */
export async function editQuote(quote: Pick<WorkbenchAppQuote, "reference" | "option" | "label">, amends = false): Promise<void> {
  const { reference, option } = quote
  const session = operationKey()
  const letGo = () => void releaseAppQuote(reference, option, session).catch(() => undefined)
  // The page's own answer: one that comes once the page has moved on opens nothing, and
  // lets go of what it took.
  await answer([routePart()], editAppQuote(reference, option, session), {
    ok: async () => {
      // The quote's page holds it under the session that took it.
      handedOver = { reference, option, session, amends }
      if ((await navigate(editPath(reference, option))) !== "moved") {
        handedOver = null
        letGo()
      }
    },
    failed: (error) => {
      const editor = beingEditedBy(error)
      const said = editor !== null ? `${editor} is editing ${quote.label}` : appErrorMessage(error, { oneLine: true })
      useToastStore.getState().addToast("error", said)
    },
    stale: (settled) => {
      if ("value" in settled) letGo()
    },
  })
}

/** The session whose renewal is waiting for its answer. */
let renewing: string | null = null

/** A lease `editQuote` took for the quote's page to hold, and whether that page amends it at once, until it opens. */
let handedOver: { reference: string; option: number; session: string; amends: boolean } | null = null

/** A save or a change is being made: no other is started, and the controls that make one are off. */
export const busy = (state: Pick<OpenQuoteState, "saving" | "changing">): boolean => state.saving || state.changing

/** Whoever is signed in may change quotes: false for one who may only read them. */
export const canEdit = (): boolean => useAppStore.getState().release?.can_edit ?? true

/** What the open quote is kept under in this browser by `of`, a draft's key or an amendment's; null with no quote open. */
function keptKey(state: Pick<OpenQuoteState, "quote">, of: typeof draftKey): string | null {
  const { release } = useAppStore.getState()
  if (release === null || state.quote === null) return null
  return of(release.pipeline_name || "app", release.principal, state.quote.label)
}

/** The open quote's draft key in this browser; null with no quote open. */
export const openDraftKey = (state: Pick<OpenQuoteState, "quote">): string | null => keptKey(state, draftKey)

/** The open quote's amendment's key in this browser; null with no quote open. */
export const openAmendmentKey = (state: Pick<OpenQuoteState, "quote">): string | null => keptKey(state, amendmentKey)

/** The quote as a refusal holds it, when it does: as it is now, a stale save's or change's. */
function conflictQuote(error: unknown): WorkbenchAppQuote | null {
  const quote = apiErrorRawDetail(error)?.quote
  return typeof quote === "object" && quote !== null && "reference" in quote && "version" in quote ? (quote as WorkbenchAppQuote) : null
}

/** What `answer` says the quote holds: its values, `values` when given, as a quote's key too, and what it was saved at. */
function holding(answer: WorkbenchAppQuoteResponse, values: Values = answer.values as Values): Pick<OpenQuoteState, "savedValues" | "baseline" | "savedAt"> {
  return { savedValues: values, baseline: valuesKey(values), savedAt: savedAt(values, answer) }
}

/**
 * The details the app set in `saved` put on the sheets in place of those there, what was
 * typed kept, and a price shown for the values kept current, as the server kept the price.
 */
function takeAppDetails(form: FormSpec, saved: Values): void {
  const preview = useWorkbenchPreviewStore.getState()
  const values = withAppDetails(preview.quote, saved, referenceName(form))
  const { price } = preview
  const current = price !== null && price.basis === basisOf(form, preview.quote)
  useWorkbenchPreviewStore.setState({ quote: values, price: current ? { ...price, basis: basisOf(form, values) } : price })
}

/** Drop the draft kept under `key` when it holds the values of `sent`, a save that landed, unless it holds another save not answered yet, which it alone repeats after a reload. */
function forgetSaved(key: string | null, { body }: QuoteWrite): void {
  const draft = key === null ? null : readDraft(key)
  if (key === null || draft === null || valuesKey(draft.values) !== valuesKey(body.values)) return
  if (draft.pending === null || draft.pending.write.body.operation === body.operation) clearDraft(key)
}

/** Send `write`. */
const sendWrite = (write: QuoteWrite, ticket: KeyedTicket): Promise<WorkbenchAppQuoteResponse> => saveAppQuote(write.reference, write.option, write.body, write.version, ticket)

/**
 * The open quote's loads, newest wins: a save, a change or a read started under one load
 * answers that load alone, and its answer is dropped once another has started.
 */
const loads = requestKind()
/** The activity asked for last. */
const activityAsked = requestKind()

/**
 * The quote open now, as an answer's part (`utils/answers.ts`): it holds until another quote
 * is opened or made, or the quote is left.
 */
export const openQuotePart = (): Part => under(loads)

/** The values on the sheets as they are now, as an answer's or a question's part: it holds until any other is typed, imported or put there. */
export const sheetsPart = (): Part => watch(useWorkbenchPreviewStore, (state) => state.quote, (asked, now) => asked === now || valuesKey(asked) === valuesKey(now))

/**
 * Whether leaving the open quote now would leave something typed behind: values not saved, or an
 * amendment not applied. Only a quote open, and as it may change, has any. What is being typed in
 * a field is put on the sheets first, as leaving the field puts it.
 */
export function leavesUnsaved(): boolean {
  commitOpenDrafts()
  const state = useOpenQuoteStore.getState()
  const reason = readOnlyReason(state)
  return state.status === "ready" && (reason === null || reason === "amending") && valuesKey(useWorkbenchPreviewStore.getState().quote) !== state.baseline
}

const useOpenQuoteStore = create<OpenQuoteState>()((set, get, api) => {
  /**
   * The quote open to edit held by `editor` now: what was typed kept in this browser first,
   * then the quote read only, saying who is editing it.
   */
  const heldBy = (editor: string): void => {
    const typed = leavesUnsaved()
    const kept = keepDraft()
    set({ editedBy: editor, heldTyping: typed ? (kept ? "kept" : "lost") : null })
    useWorkbenchPreviewStore.getState().setReadOnly(true)
  }

  /** Read what failed into the notice it calls for. */
  const failed = (error: unknown): void => {
    const refusal = refusalOf(error)
    const editor = beingEditedBy(error)
    if (editor !== null) {
      heldBy(editor)
    } else if (isStaleRevision(error) || writeSuperseded(error)) {
      set({ conflict: { message: apiErrorMessage(error), quote: conflictQuote(error) } })
    } else if (refusal !== null) {
      set({ refusal })
    } else if (releaseMoved(error)) {
      useAppStore.getState().noteReleaseChanged()
    } else {
      set({ error: appErrorMessage(error) })
    }
  }

  /** Show `answer` on the sheets: its values, its price, read only as the quote is. */
  const show = (answer: WorkbenchAppQuoteResponse): void => {
    const { form, release } = useAppStore.getState()
    if (form === null) return
    const values = answer.values as Values
    const readOnly = readOnlyReason({ ...get(), quote: answer.quote }) !== null
    // A quote that may change shows this release's price: one priced on another release is
    // priced again as it opens, as an unpriced one is.
    const ownPrice = readOnly || answer.quote.priced_release === release?.id
    useWorkbenchPreviewStore.getState().open(values, ownPrice ? savedPrice(form, values, answer) : null, readOnly)
    set({ quote: answer.quote, base: answer.quote.version, ...holding(answer), dropped: withoutPlace(answer) })
  }

  /**
   * Offer back what this browser kept of the open quote, when it differs from what is saved,
   * or holds a write whose answer was lost, and the quote may change.
   */
  const offerDraft = (): void => {
    const key = openDraftKey(get())
    const draft = key === null || readOnlyReason(get()) !== null ? null : readDraft(key)
    // Offered only when it differs from the sheet, values already there not offered back,
    // or when a write is held: restored, it is repeated, so it is written once.
    const shown = valuesKey(useWorkbenchPreviewStore.getState().quote)
    set({ recovered: draft !== null && (valuesKey(draft.values) !== shown || draft.pending !== null) ? draft : null })
  }

  /**
   * The write held after a lost answer: the open quote's own, else the one a draft offered
   * back and not yet answered holds, which a Save repeats first whether or not the draft's
   * values were restored, so it is written once.
   */
  const heldWrite = (): PendingWrite | null => get().pending ?? get().recovered?.pending ?? null

  /** The held write let go: never landed, it never will, or landed, it is done. The offer keeps its values. */
  const letGo = (): void => {
    const { recovered } = get()
    set({ pending: null, recovered: recovered === null ? null : { ...recovered, pending: null } })
  }

  /**
   * Where the open quote's save is held until an answer settles it (`sendHeld`): the store,
   * and the draft kept in this browser, so a reload repeats it. A write of the quote open
   * under `key` holds nothing once another is open.
   */
  const quoteHold = (key: string | null): KeyedHold<PendingWrite> => ({
    held: heldWrite,
    hold: (write) => {
      if (openDraftKey(get()) !== key) return
      if (write === null) {
        letGo()
        return
      }
      set({ pending: write })
      keepDraft()
    },
    key: (write) => write.write.body.operation,
    // The key is bound to what the write saves: the values, the version saved over and
    // priced or not (`basis`); the server prices the values again.
    content: (write) => write.basis,
  })

  /**
   * A save that failed, its pricing or its write, read as any failure, and the values kept in
   * the draft. Only the write's own answer lets a held write go, through its hold: refused,
   * it wrote nothing; with no answer, or a server failure, it may have landed, so it stays.
   */
  const sentFailed = (error: unknown): void => {
    failed(error)
    keepDraft()
  }

  const keepDraft = (): boolean => {
    if (readOnlyReason(get()) === "amending") return keepAmendment()
    const key = openDraftKey(get())
    // Only a quote open, and as it may change, has values of its own to keep.
    const { base } = get()
    if (key === null || base === null || get().status !== "ready" || readOnlyReason(get()) !== null) return true
    const values = useWorkbenchPreviewStore.getState().quote
    // Values as they opened keep nothing, unless a write of them is held: a quote saved as
    // it opened, its answer lost, is written once.
    if (valuesKey(values) === get().baseline && get().pending === null) {
      // A draft offered back and not yet answered stays offered, whole.
      if (get().recovered === null) clearDraft(key)
      return true
    }
    // Typed over a draft offered back and not yet answered: the write it held is kept.
    const pending = heldWrite()
    const sheets = useWorkbenchFormStore.getState().form
    return writeDraft(key, {
      values,
      version: base,
      // Named on the sheets installed, the ones typed into.
      places: sheets === null ? {} : cellPlaces(sheets, values),
      keptAt: new Date().toISOString(),
      pending,
    })
  }

  // ── An amendment ───────────────────────────────────────────────────

  /** What this browser keeps under `key` put back as the amendment `offered` was, or gone with none. */
  const keepOffer = (key: string, offered: AmendmentDraft | null): boolean => {
    if (offered !== null) return writeKept(key, offered)
    clearDraft(key)
    return true
  }

  /** The amendment on the sheets kept in this browser while it is not applied; false when the browser would not keep it. */
  const keepAmendment = (): boolean => {
    const { form } = useAppStore.getState()
    const { quote, amending, unanswered, offered, baseline, savedValues, status } = get()
    const key = openAmendmentKey(get())
    if (key === null || form === null || quote === null || amending === null || status !== "ready") return true
    const values = useWorkbenchPreviewStore.getState().quote
    if (valuesKey(values) === baseline && unanswered === null) {
      // One offered back and not yet answered stays offered, whole.
      return keepOffer(key, offered)
    }
    const kept: AmendmentDraft = {
      ...keptSheets(form, savedValues, values),
      contents: quote.content_version,
      keptAt: new Date().toISOString(),
      pending: unanswered,
    }
    return writeKept(key, kept)
  }

  /** Offer back what this browser kept of an amendment of the open quote, while the quote is one that takes them. */
  const offerAmendment = (): void => {
    const { quote } = get()
    const key = openAmendmentKey(get())
    const reason = readOnlyReason(get())
    const takes = quote !== null && reason === quote.stage && takesAmendment(quote)
    set({ offered: takes && key !== null ? readAmendment(key) : null })
  }

  /** The amendment sent and not answered: the one on the sheets, else the one offered back. */
  const heldAmendment = (): AmendmentWrite | null => get().unanswered ?? get().offered?.pending ?? null

  /** Where an amendment of the quote kept under `key` is held until an answer settles it: the store, and what this browser keeps of it, so a reload sends it again. */
  const amendmentHold = (key: string): KeyedHold<AmendmentWrite> => ({
    held: heldAmendment,
    hold: (write) => {
      if (openAmendmentKey(get()) !== key) return
      const { amending, offered } = get()
      if (amending !== null) {
        set({ unanswered: write })
        keepAmendment()
      } else if (offered !== null) {
        set({ offered: { ...offered, pending: write } })
        writeKept(key, { ...offered, pending: write })
      }
    },
    key: (write) => write.body.operation,
    content: (write) => contentWithout(write.body, "operation"),
  })

  /** Read what stopped an amendment into the notice it calls for. */
  const amendmentFailed = (error: unknown): void => {
    failed(error)
    if (!writeSuperseded(error)) return
    // Made, and the quote changed since: it is done with, and the newest is offered.
    set({ offered: null, unanswered: null })
    endSheets()
  }

  /** The amendment on the sheets ended, and forgotten by this browser: the sheets back as the quote was opened to it, read only, at the price it has. */
  const endSheets = (): void => {
    const { form } = useAppStore.getState()
    const { amending, offered, savedValues } = get()
    const key = openAmendmentKey(get())
    if (key !== null) keepOffer(key, offered)
    if (form === null || amending === null) return
    const values = withoutRowKeys(savedValues)
    const { agreed } = amending
    useWorkbenchPreviewStore.getState().adopt(values, agreed === null ? null : { ...agreed, basis: basisOf(form, values) }, true)
    set({ amending: null, savedValues: values, baseline: valuesKey(values), dropped: [] })
  }

  /** The quote read again as it is stored and its sheets opened to an amendment, `kept` typed back on them unless the quote's contents have changed since. */
  const openSheets = async (kept?: AmendmentDraft): Promise<void> => {
    const { quote } = get()
    const { form } = useAppStore.getState()
    if (quote === null || form === null) return
    await answer([under(loads)], openToAmend(quote.reference, quote.option), {
      ok: async (opened) => {
        // Someone else has it since it was asked for: it stays read only, and what was kept offered.
        if (readOnlyReason(get()) === "editing") return
        const values = opened.values as Values
        if (kept !== undefined && kept.contents !== opened.quote.content_version) {
          // Its rows are those of contents the quote no longer has, which its opening says.
          await get().openQuote(quote.reference, quote.option, get().mode)
          return
        }
        const renews = isRenewed(opened.quote)
        const back = kept === undefined ? { values, dropped: [] } : restored(form, values, kept, renews)
        const agreed = savedPrice(form, values, opened)
        const { quotePricer } = useWorkbenchPricingStore.getState()
        useWorkbenchPreviewStore.getState().amend(back.values, agreed, agreed === null || quotePricer === null ? null : amendmentPricer(quotePricer, values, agreed))
        set((state) => ({
          quote: opened.quote,
          base: opened.quote.version,
          ...holding(opened),
          amending: { leaves: opened.leaves, agreed },
          offered: kept === undefined ? state.offered : null,
          dropped: [...withoutPlace(opened), ...back.dropped],
        }))
        keepAmendment()
      },
      failed,
    })
  }

  /** Whether the sheets hold what the amendment `sent` was made of. */
  const holdsStill = (sent: AmendmentWrite): boolean => valuesKey(useWorkbenchPreviewStore.getState().quote) === valuesKey(sent.body.values)

  /** The amendment on the sheets as it is sent, or null while it cannot be (`applyBlock`). */
  const nextAmendment = (): AmendmentWrite | null => {
    const { form, revision, release } = useAppStore.getState()
    const { quote, base, amending, baseline } = get()
    if (form === null || release === null || quote === null || base === null || amending === null) return null
    const values = useWorkbenchPreviewStore.getState().quote
    if (applyBlock(form, values, valuesKey(values) !== baseline) !== null) return null
    const body = { operation: operationKey(), form_revision: revision, release: release.id, version: base, values }
    return { reference: quote.reference, option: quote.option, body }
  }

  /** The quote as an amendment left it, on the sheets read only, what this browser kept of the amendment gone. */
  const amended = (opened: WorkbenchAppQuoteResponse): void => {
    const { form } = useAppStore.getState()
    const key = openAmendmentKey(get())
    if (key !== null) clearDraft(key)
    const values = opened.values as Values
    if (form !== null) useWorkbenchPreviewStore.getState().adopt(values, savedPrice(form, values, opened), true)
    set({
      quote: opened.quote,
      base: opened.quote.version,
      ...holding(opened),
      amending: null,
      offered: null,
      unanswered: null,
      conflict: null,
      dropped: withoutPlace(opened),
      activity: null,
    })
    if (get().historyOpen) void get().loadActivity()
  }

  /**
   * The values on the sheets as a save sends them, saved as `to` says, or null when there is
   * nothing to save, or while a typed index has a problem (`quoteIndexProblems`), which the
   * server refuses and the Save button names. Its operation key is the held write's when
   * that saves the same, its `basis`: the values, what they are saved as, and priced or not
   * (the server prices them again), so a retry writes once.
   */
  const prepare = (to: string, write: (body: QuoteWrite["body"]) => QuoteWrite): PendingWrite | null => {
    const { form, revision, release } = useAppStore.getState()
    if (form === null || release === null) return null
    const preview = useWorkbenchPreviewStore.getState()
    const values = preview.quote
    // As the server counts typing: what the sheets show, the details the app sets and the defaults aside.
    if (!quoteEligible(form, values, appSetColumns(form, transactionType(values))) || quoteIndexProblems(form, values).length > 0) return null
    const price = preview.price
    const priced = price !== null && price.basis === basisOf(form, values) ? price : null
    const shown = priced === null ? null : (priced.tables as QuoteWrite["body"]["shown"])
    const shown_charge = priced?.charge ? chargedAmounts(priced.charge) : null
    const basis = `${valuesKey(values)}|${to}|${shown === null ? "unpriced" : "priced"}`
    const pending = heldWrite()
    const operation = pending !== null && pending.basis === basis ? pending.write.body.operation : operationKey()
    return { basis, write: write({ operation, form_revision: revision, release: release.id, values, shown, shown_charge }) }
  }

  /** The values on the sheets saved over the version they are edited over. */
  const nextSave = (): PendingWrite | null => {
    const { quote, base } = get()
    if (quote === null || base === null) return null
    return prepare(String(base), (body) => ({ kind: "save", reference: quote.reference, option: quote.option, version: base, body }))
  }

  /**
   * The quote a write held after a lost answer saved, taken on without touching the sheets,
   * which hold what was typed since: the details the app set put on them.
   */
  const adoptQuote = (answer: WorkbenchAppQuoteResponse): void => {
    const { form } = useAppStore.getState()
    if (form !== null) takeAppDetails(form, answer.values as Values)
    // An offer whose write this was keeps its values to restore, its write done.
    const { recovered } = get()
    set({
      quote: answer.quote,
      base: answer.quote.version,
      ...holding(answer),
      pending: null,
      recovered: recovered === null ? null : { ...recovered, pending: null },
      conflict: null,
      activity: null,
    })
    keepDraft()
    if (get().historyOpen) void get().loadActivity()
  }

  /**
   * Send the write `first` prepares, once the pricing settles; a write still held after a
   * lost answer, when it saves something else, is first repeated exactly, so it is written
   * once, and the values are then saved over the version it moved the quote to. Answered, the
   * write's quote is adopted; failed, it stays held or is let go as its answer settles it.
   */
  const commit = async (first: () => PendingWrite | null): Promise<WorkbenchAppQuote | null> => {
    // Another quote opened meanwhile is not this save's.
    const asked = ask([under(loads)])
    set({ saving: true, error: null, refusal: null, moved: false })
    let made: WorkbenchAppQuote | null = null
    /** Send `next`, held until its answer comes; saved, the quote as saved is adopted. */
    const hold = quoteHold(openDraftKey(get()))
    const send = async (next: PendingWrite): Promise<void> => {
      const key = openDraftKey(get())
      await asked.answer(sendHeld(hold, next, (write, ticket) => sendWrite(write.write, ticket)), {
        ok: (answer) => {
          saved(answer, next.write)
          made = answer.quote
        },
        failed: sentFailed,
        stale: (settled) => {
          if ("value" in settled) forgetSaved(key, next.write)
        },
      })
    }
    try {
      // The save keeps the price the values settle on.
      await asked.answer(useWorkbenchPreviewStore.getState().settle(), {
        ok: async () => {
          const next = first()
          const held = heldWrite()
          if (next === null || held === null || held.basis === next.basis) {
            if (next !== null) await send(next)
            return
          }
          await asked.answer(sendHeld(hold, held, (write, ticket) => sendWrite(write.write, ticket)), {
            ok: async (repeated) => {
              adoptQuote(repeated)
              const after = nextSave()
              if (after === null) made = repeated.quote
              else await send(after)
            },
            failed: async (error) => {
              // Still unknown, it stays held. Landed, and the quote moved on past the version
              // the values are edited over since: what was typed is not saved over a version
              // gone, and the newest is offered.
              if (!keyedWriteSettled(error) || (writeSuperseded(error) && held.write.version === get().base)) {
                sentFailed(error)
                return
              }
              // Refused, so it never landed and never will, or landed under a version the quote
              // was opened past: let go, and the values saved as asked.
              const again = first()
              if (again !== null) await send(again)
            },
          })
        },
        failed: sentFailed,
      })
    } finally {
      asked.apply(() => set({ saving: false }))
      asked.release()
    }
    return made
  }

  /**
   * A save's answer adopted: the quote as saved, its values and price on the sheets unless
   * typed over since, and what this browser keeps of them, the typing since kept again.
   */
  const saved = (answer: WorkbenchAppQuoteResponse, write: QuoteWrite): void => {
    forgetSaved(openDraftKey(get()), write)
    const sent = write.body.values
    const { form } = useAppStore.getState()
    const preview = useWorkbenchPreviewStore.getState()
    // What was typed into the cells the sheets hide, which the store keeps nothing of, stays.
    const values = form === null ? (answer.values as Values) : withHiddenCells(form, answer.values as Values, sent)
    if (form !== null && valuesKey(preview.quote) === valuesKey(sent)) {
      // Read only still, when someone else took the quote while the save was made; the
      // sections the underwriter opened and closed stay so.
      const price = savedPrice(form, values, answer)
      // What the other rates came to is still so unless the price moved as it was saved.
      const shown = answer.moved || preview.price?.basis !== basisOf(form, preview.quote) ? null : preview.price
      preview.adopt(values, withOtherRates(price, shown), readOnlyReason(get()) !== null)
    } else if (form !== null) {
      // Typed over since: what was typed stays, and the details the app set reach the sheets.
      takeAppDetails(form, values)
    }
    set({
      quote: answer.quote,
      base: answer.quote.version,
      ...holding(answer, values),
      moved: answer.moved,
      conflict: null,
      error: null,
      refusal: null,
      dropped: withoutPlace(answer),
      pending: null,
      recovered: null,
      activity: null,
    })
    keepDraft()
    if (get().historyOpen) void get().loadActivity()
  }

  /**
   * The quote a change left adopted: the details it set on the sheets in place of those
   * there, what was typed kept, a price shown for the values kept current, as the change kept
   * the quote's prices, and the values edited over the version it moved the quote to.
   */
  const adoptChange = (changed: WorkbenchAppQuote): void => {
    const { form } = useAppStore.getState()
    if (form === null || get().base === null) return
    // No change says otherwise what the entry is, which its `transaction_details` holds.
    const details = { ...get().savedValues, ...appDetails(form, changed.details) }
    takeAppDetails(form, details)
    const savedValues = withAppDetails(get().savedValues, details, referenceName(form))
    set({ base: changed.version, savedValues, baseline: valuesKey(savedValues) })
  }

  return {
    status: "idle",
    loadError: null,
    refusedOpen: null,
    historyOpen: false,
    ...CLOSED,

    openQuote: async (reference, option, mode = "read") => {
      const belongsTo = [newest(loads)] as const
      // The quote the store refused keeps saying why while it is asked for again; any other is
      // read afresh: until it is read, the sheets hold nothing of the quote before and take no
      // typing.
      const { status, refusedOpen, lease: held } = get()
      if (!(status === "error" && refusedOpen !== null && sameQuote(refusedOpen, { reference, option }))) {
        useWorkbenchPreviewStore.getState().open({}, null, true)
        set({ ...CLOSED, status: "loading", loadError: null, refusedOpen: null })
      }
      // Held under the session this page already holds the quote by, or the one Edit took it
      // under, else a new one: each opening's own, so another tab's leaving lets go of nothing
      // of this one's.
      const handed = handedOver
      handedOver = null
      const taken = handed !== null && sameQuote(handed, { reference, option }) ? handed : null
      const session = held !== null && sameQuote(held, { reference, option }) ? held.session : (taken?.session ?? operationKey())
      const lease = mode === "edit" && canEdit() ? { reference, option, session } : null
      set({ mode, editedBy: null, heldTyping: null, lease })
      const opening = ask(belongsTo)
      try {
        // Opened to edit, it is held before it is shown: someone else editing it holds it read
        // only. Any other failure is the open's to say, and the next renewal takes it. Taken
        // once another quote was opened, it is let go.
        if (lease !== null) {
          await opening.answer(editAppQuote(reference, option, session), {
            failed: (error) => set({ editedBy: beingEditedBy(error) }),
            stale: (settled) => {
              if ("value" in settled) releaseAppQuote(reference, option, session).catch(() => undefined)
            },
          })
        }
        await opening.answer(openAppQuote(reference, option), {
          ok: (answer) => {
            show(answer)
            set({ status: "ready", loadError: null, refusedOpen: null, starting: taken?.amends ?? false })
            offerDraft()
            offerAmendment()
            if (get().historyOpen) void get().loadActivity()
          },
          failed: (error) =>
            set({
              status: "error",
              loadError: appErrorMessage(error),
              refusedOpen: storeRefused(error) ? { reference, option } : null,
            }),
        })
      } finally {
        opening.release()
      }
    },

    resumeEditing: async () => {
      const { lease } = get()
      if (lease === null) return
      set({ lease: { ...lease, session: operationKey() } })
      await get().keepEditing()
    },

    keepEditing: async () => {
      const { lease, editedBy, status } = get()
      if (lease === null || editedBy !== null || status !== "ready" || !canEdit()) return
      // One renewal of a session at a time: its answer arms the next.
      if (renewing === lease.session) return
      renewing = lease.session
      const done = (): void => {
        if (renewing === lease.session) renewing = null
      }
      // Renewed for a page that has since let the session go, it is let go again: the server
      // may have taken the renewal after the release. A reopening of the quote under the
      // same session still holds it.
      const settled = (): void => {
        if (get().lease?.session !== lease.session) releaseAppQuote(lease.reference, lease.option, lease.session).catch(() => undefined)
      }
      // This opening's own answer: one for a quote since left or opened again says nothing of
      // the quote open now, and arms no renewal of it.
      await answer([under(loads)], editAppQuote(lease.reference, lease.option, lease.session), {
        ok: () => {
          done()
          settled()
          set((state) => ({ renewals: state.renewals + 1 }))
        },
        failed: (error) => {
          // Taken by someone else once its lease lapsed: read only now, what was typed kept.
          // No answer, or a server failure, says nothing of who holds it: the next renewal asks.
          done()
          const editor = beingEditedBy(error)
          if (editor !== null && get().lease?.session === lease.session) heldBy(editor)
          set((state) => ({ renewals: state.renewals + 1 }))
        },
        stale: (answered) => {
          done()
          if ("value" in answered) settled()
        },
      })
    },

    stopEditing: (options = {}) => {
      const { lease, editedBy } = get()
      if (lease === null || editedBy !== null) return
      // A page hidden may be shown again as it was (the browser's back/forward cache): it
      // keeps its lease, to take the quote again by (`resumeEditing`). One left is done.
      if (!options.keepalive) set({ lease: null })
      // Let go as the page leaves; one never let go lapses with its lease.
      releaseAppQuote(lease.reference, lease.option, lease.session, options).catch(() => undefined)
    },

    save: async () => {
      if (get().status !== "ready" || busy(get()) || readOnlyReason(get()) !== null) return null
      // Read only by now: nothing is saved.
      return commit(() => (readOnlyReason(get()) !== null ? null : nextSave()))
    },

    change: async (change, fields, asked) => {
      const { quote, base } = get()
      if (quote === null || busy(get()) || !canEdit()) return null
      // A quote opened to read, or held by someone else, takes no change from this page.
      const reason = readOnlyReason(get())
      if (reason === "read" || reason === "editing" || reason === "amending") return null
      if (asked !== undefined && !sameQuote(asked, quote)) {
        set({ error: `${asked.label} is no longer the quote open, so it was not changed.` })
        return null
      }
      const inQuote = ask([under(loads)])
      set({ changing: true, error: null, refusal: null })
      // Its stage is changed as it is saved: until that is answered its sheets take nothing more.
      const holds = reason === null && change !== "note" && change !== "assignee"
      if (holds) useWorkbenchPreviewStore.getState().setReadOnly(true)
      let made: WorkbenchAppQuote | null = null
      const { reference, option } = quote
      const version = base ?? quote.version
      const sent = sendChange(change, { reference, option }, version, fields)
      try {
        await inQuote.answer(sent, {
          ok: ({ quote: changed }) => {
            made = changed
            // Every change but a note moves the quote's version on.
            const moving = change !== "note"
            // A save held after a lost answer named the version this change moved on from: it
            // never landed, or this change would have been refused, and now it never will.
            if (moving) set({ pending: null })
            // An archive leaves the quote read only: what was typed, before the change or while
            // it was made, is kept in this browser while the quote may still change.
            keepDraft()
            const wasReadOnly = readOnlyReason(get()) !== null
            set({ quote: changed })
            if (moving) adoptChange(changed)
            useWorkbenchPreviewStore.getState().setReadOnly(readOnlyReason(get()) !== null)
            // Restored or reopened, it may change again: what this browser kept of it is offered
            // back. One that could change all along keeps what is typed over its new version.
            if (wasReadOnly && readOnlyReason(get()) === null) offerDraft()
            else keepDraft()
            offerAmendment()
            if (get().historyOpen) void get().loadActivity()
          },
          failed,
          // Made after another quote was opened, the change is made all the same.
          stale: (settled) => {
            if ("value" in settled) made = settled.value.quote
          },
        })
      } finally {
        inQuote.apply(() => {
          set({ changing: false })
          if (holds) useWorkbenchPreviewStore.getState().setReadOnly(readOnlyReason(get()) !== null)
        })
        inQuote.release()
      }
      return made
    },

    keepDraft,

    close: () => {
      keepDraft()
      loads.bump()
      set({ ...CLOSED, status: "idle", loadError: null })
    },

    restoreDraft: () => {
      const { recovered } = get()
      const { form } = useAppStore.getState()
      if (recovered === null || form === null) return
      set({ recovered: null })
      // Nothing typed is put back on a quote that may not change.
      if (readOnlyReason(get()) !== null) return
      // The write a save held when the values were kept comes back with them.
      set({ pending: get().pending ?? recovered.pending })
      // Kept on these sheets alone, the details the app sets as the quote has them now, and
      // what has no place on them named.
      const kept = onSheets(form, recovered.values)
      const values = withAppDetails(kept, useWorkbenchPreviewStore.getState().quote, referenceName(form))
      useWorkbenchPreviewStore.getState().adopt(values, null, false)
      set({ dropped: lostPlaces(recovered.values, kept, recovered.places) })
    },

    discardDraft: () => {
      const key = openDraftKey(get())
      if (key !== null) clearDraft(key)
      set({ recovered: null })
    },

    startAmending: async (kept) => {
      const { quote, status } = get()
      if (quote === null || status !== "ready" || busy(get()) || readOnlyReason(get()) !== quote.stage) return
      if (!takesAmendment(quote) || amendBlock(useAppStore.getState().form, quote) !== null || heldAmendment() !== null) return
      const inQuote = ask([under(loads)])
      set({ changing: true, error: null, conflict: null, refusal: null })
      try {
        await openSheets(kept)
      } finally {
        inQuote.apply(() => set({ changing: false }))
        inQuote.release()
      }
    },

    applyAmendment: async (answered) => {
      const { quote, status } = get()
      const key = openAmendmentKey(get())
      if (quote === null || key === null || status !== "ready" || busy(get())) return null
      const reason = readOnlyReason(get())
      if (reason !== "amending" && (reason !== quote.stage || heldAmendment() === null)) return null
      if (answered !== undefined && !holdsStill(answered.sent)) {
        set({ error: "What is on the sheets has changed since, so the amendment was not applied." })
        return null
      }
      const write =
        answered === undefined
          ? (heldAmendment() ?? nextAmendment())
          : { ...answered.sent, body: { ...answered.sent.body, operation: operationKey(), answer: answered.answer } }
      if (write === null || !sameQuote(write, quote)) return null
      const inQuote = ask([under(loads)])
      const sheets = () => useWorkbenchPreviewStore.getState()
      set({ saving: true, error: null, conflict: null, refusal: null })
      // What is sent is what is on the sheets until it is answered.
      sheets().setReadOnly(true)
      let made: AmendmentOutcome | null = null
      try {
        await inQuote.answer(sendHeld(amendmentHold(key), write, (sent, ticket) => amendAppQuote(sent.reference, sent.option, sent.body, ticket)), {
          ok: async ({ opened, check }) => {
            if (opened !== null) {
              amended(opened)
              made = { amended: opened.quote }
            } else if (check !== null) {
              // Nothing is written. One sent again as it was offered back goes on the sheets, to be gone back to.
              const { offered } = get()
              if (get().amending === null && offered !== null) await openSheets(offered)
              if (get().amending !== null) made = { sent: write, check }
            }
          },
          failed: amendmentFailed,
          stale: (settled) => {
            // Made after another quote was opened: what this browser kept of it is done with.
            if ("value" in settled && settled.value.opened !== null && readAmendment(key)?.pending?.body.operation === write.body.operation) clearDraft(key)
          },
        })
      } finally {
        inQuote.apply(() => {
          set({ saving: false })
          // Unanswered, it may have been made: the sheets stay as they were sent.
          if (readOnlyReason(get()) === "amending" && get().unanswered === null) sheets().setReadOnly(false)
        })
        inQuote.release()
      }
      return made
    },

    stopAmending: () => {
      if (get().unanswered !== null || busy(get())) return
      endSheets()
      set({ refusal: null, error: null })
    },

    discardAmendment: () => {
      const key = openAmendmentKey(get())
      if (key !== null) clearDraft(key)
      set({ offered: null })
    },

    loadActivity: async () => {
      const { quote } = get()
      if (quote === null) return
      // The activity asked for last is the one shown: an earlier answer lacks what came since.
      const belongsTo = [
        under(loads),
        newest(activityAsked),
        watch(api, (state) => state.quote, (_, open) => open !== null && sameQuote(open, quote)),
      ] as const
      await answer(belongsTo, fetchAppQuoteActivity(quote.reference, quote.option), {
        ok: (activity) => set({ activity }),
        failed: (error) => set({ error: `The quote's history could not be read: ${appErrorMessage(error)}` }),
      })
    },

    setHistoryOpen: (open) => {
      set({ historyOpen: open })
      if (open) void get().loadActivity()
    },

    started: () => set({ starting: false }),

    dismiss: (notice) => {
      if (notice === "error") set({ error: null })
      else if (notice === "conflict") set({ conflict: null })
      else if (notice === "refusal") set({ refusal: null })
      else if (notice === "moved") set({ moved: false })
      else set({ dropped: [] })
    },
  }
})

/**
 * What runs an Export of `quote` on the sheets, at the version open: that of a quote final, bound,
 * actioned or not taken up, and an MTA's or a cancellation's at quote that could be actioned as it
 * stands (`savedBlock`), in date, and with nothing typed since it was saved (`edited`); null for
 * any other, and while the quote is being amended.
 */
export function quoteExporter(quote: WorkbenchAppQuote | null, edited: boolean): CellsExporter | null {
  if (quote === null || quote.stage === "draft" || quote.stage === "declined") return null
  if (quote.stage === "quote") {
    const ready = !edited && !quote.archived && quote.out_of_date === null && quote.details[QUOTE_DETAILS.validation_passed] === true
    if (!ready || savedBlock(quote, useAppStore.getState().release?.id) !== null) return null
  }
  return (componentId) => exportAppQuote(quote.reference, quote.option, componentId, quote.version)
}

/** The quote the sheets were last told of, and whether they held something of it not saved. */
let told: { quote: WorkbenchAppQuote | null; edited: boolean; amending: boolean } = { quote: null, edited: false, amending: false }

/** Tell the sheets what they show of the quote open and its cells do not say: what runs an Export of it, and whether it is a renewal whatever is typed. */
function tellSheets(): void {
  const { quote, baseline, amending: typed } = useOpenQuoteStore.getState()
  const sheets = useWorkbenchPreviewStore.getState()
  const amending = typed !== null
  // Any other quote an Export runs on is read only.
  const edited = quote?.stage === "quote" && valuesKey(sheets.quote) !== baseline
  if (quote === told.quote && edited === told.edited && amending === told.amending) return
  told = { quote, edited, amending }
  // The sheets of a quote being amended show what the store does not hold yet.
  sheets.setExporter(amending ? null : quoteExporter(quote, edited))
  sheets.setRenews(quote !== null && isRenewed(quote))
}

// Whatever opened, changed or saved the quote, or typed into it.
useOpenQuoteStore.subscribe((state, previous) => {
  if (state.quote !== previous.quote || state.baseline !== previous.baseline || state.amending !== previous.amending) tellSheets()
})
useWorkbenchPreviewStore.subscribe((state, previous) => {
  if (state.quote !== previous.quote) tellSheets()
})

export default useOpenQuoteStore
