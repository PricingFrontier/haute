/**
 * A quote in the underwriter app (specs/workbench): the sheets under the quote's bar (back
 * to its policy, its reference and option, name, the change it is and its stage, Save over
 * History, Validation over Mark final, Amend, Undo bind, Action or Undo action, a final quote's
 * Bind or a bound one's Amend, the zoom, and why it has no
 * price; while it is endorsed, Apply, Cancel and the effective date), a line of who saved it,
 * where it came from and who it is with, and the notices of
 * anything that stands in the way. The quote is priced as it is typed. Values not saved are
 * kept in the browser and leaving with them asks first.
 */
import { ArrowLeft, BadgeCheck, CheckCheck, History, Lock, LockOpen, PenLine, Undo2, X } from "lucide-react"
import { Fragment, useEffect, useMemo, useRef, useState } from "react"
import { ToolbarButton, ToolbarColumn, ZoomInOut } from "../haute-ui"
import { hasModifier, inModalDialog, saveCommittingField } from "../hooks/keyboardTargets"
import useQuestionStore, { confirmed } from "../stores/useQuestionStore"
import useToastStore from "../stores/useToastStore"
import type { WorkbenchAppQuote } from "../api/types"
import useWorkbenchPreviewStore from "../stores/useWorkbenchPreviewStore"
import useWorkbenchViewStore, { ZOOM_STEP } from "../stores/useWorkbenchViewStore"
import { answer } from "../utils/answers"
import { canonicalJson } from "../utils/canonicalJson"
import { relativeTime } from "../utils/relativeTime"
import { dayText } from "../utils/isoDate"
import { transactionType } from "../utils/quoteIdentity"
import { appSetColumns, basisOf, quoteEligible, quoteIndexProblems } from "../utils/sheetVisibility"
import { QUOTE_DETAILS } from "../utils/workbenchForm"
import PageTabs from "../workbench/PageTabs"
import SheetCanvas from "../workbench/SheetCanvas"
import { quoteChecks, type Period } from "../utils/quoteChecks"
import ValidationButton from "../workbench/ValidationButton"
import AppHeader from "./AppHeader"
import { applyBlock, endorsedPeriod, warningTexts, type ConfirmedEndorsement, type EndorsementDraft } from "./endorsing"
import HistoryPanel from "./HistoryPanel"
import { bindBlock, CHANGE_LABEL, endorseBlock, madeBlock, ownEarliest, quoteKind, takesEndorsement, undoBlock } from "./quoteActions"
import { EDIT_RENEW_MS, fullTime, QUOTES_RECHECK_MS, valuesKey } from "./quoteValues"
import { editPath, followLink, listPath, navigate, policyPath, quotePath, setLeaveGuard, type AppRoute } from "./route"
import { BUTTON, ChangeLabel, Notice, ReleaseNotice, StageChip } from "./ui"
import useAppStore from "./useAppStore"
import useNewQuoteStore from "./useNewQuoteStore"
import useOpenQuoteStore, { busy, canEdit, openQuotePart, readOnlyReason, takesChanges } from "./useOpenQuoteStore"

type QuoteRoute = Extract<AppRoute, { page: "quote" }>

const RELATION_LABEL = { duplicate: "Duplicate", renewal: "Renewal", alternative: "Alternative", ...CHANGE_LABEL } as const

/** The quote_details column that names a quote, given as it is made and never changed. */
const NAME_COLUMN = QUOTE_DETAILS.quote_name

/** Save the open quote. */
async function saveOpen(): Promise<void> {
  await answer([openQuotePart()], useOpenQuoteStore.getState().save(), {
    ok: (saved) => {
      if (saved !== null) useToastStore.getState().addToast("success", `Saved ${saved.label}`)
    },
  })
}

/**
 * Apply the endorsement on the open quote's sheets, or the one `confirmed`: what it is warned of
 * is asked about, and confirmed with a reason, sent again as it was.
 */
async function applyOpen(confirmed?: ConfirmedEndorsement): Promise<void> {
  await answer([openQuotePart()], useOpenQuoteStore.getState().applyEndorsement(confirmed), {
    ok: async (answered) => {
      if (answered === null) return
      if ("endorsed" in answered) {
        useToastStore.getState().addToast("success", `Amended ${answered.endorsed.label}`)
        return
      }
      const { form } = useAppStore.getState()
      const { quote } = useOpenQuoteStore.getState()
      if (form === null || quote === null) return
      const given = await useQuestionStore.getState().ask({
        title: `Amend ${quote.label} at its agreed price?`,
        text: "Priced again with these changes, it differs.",
        list: answered.check.warnings.flatMap((warning) => warningTexts(form, warning)),
        confirm: "Apply",
        reason: { label: "Why the agreed price stands" },
      })
      if (given !== null) await applyOpen({ sent: answered.sent, confirm: answered.check.confirm, reason: given.reason })
    },
  })
}

/** Save the open quote, or apply its endorsement: what Ctrl+S does. */
const sendOpen = (): Promise<void> => (readOnlyReason(useOpenQuoteStore.getState()) === "endorsing" ? applyOpen() : saveOpen())

export default function QuoteView({ route }: { route: QuoteRoute }) {
  const status = useOpenQuoteStore((s) => s.status)
  const loadError = useOpenQuoteStore((s) => s.loadError)
  const refusedOpen = useOpenQuoteStore((s) => s.refusedOpen)
  const quote = useOpenQuoteStore((s) => s.quote)
  const baseline = useOpenQuoteStore((s) => s.baseline)
  const historyOpen = useOpenQuoteStore((s) => s.historyOpen)
  const values = useWorkbenchPreviewStore((s) => s.quote)
  const reason = useOpenQuoteStore(readOnlyReason)
  // Only a quote open, and as it may change, has values of its own not yet saved.
  const endorsing = reason === "endorsing"
  const dirty = status === "ready" && (reason === null || endorsing) && valuesKey(values) !== baseline
  const [unkept, setUnkept] = useState(false)

  const routeKey = JSON.stringify(route)
  useEffect(() => {
    // A question asked about the quote the page has left is nobody's now.
    useQuestionStore.getState().answer(null)
    void useOpenQuoteStore.getState().openQuote(route.reference, route.option, route.mode)
    // The route's key says all of it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeKey])

  // A quote open to edit is held while the page shows it: renewed, each renewal's answer
  // arming the next (`renewals`) so none waits on another, until someone else holds it.
  const renewals = useOpenQuoteStore((s) => s.renewals)
  const editedBy = useOpenQuoteStore((s) => s.editedBy)
  useEffect(() => {
    // Armed once the quote is open, however long its opening took.
    if (route.mode !== "edit" || editedBy !== null || status !== "ready") return
    const timer = window.setTimeout(() => void useOpenQuoteStore.getState().keepEditing(), EDIT_RENEW_MS)
    return () => window.clearTimeout(timer)
    // The route's key says the rest of it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeKey, renewals, editedBy, status])

  // Let go as the page leaves the quote or the tab closes.
  useEffect(() => {
    if (route.mode !== "edit") return
    const closing = () => useOpenQuoteStore.getState().stopEditing({ keepalive: true })
    // Shown again as it was, from the browser's back/forward cache, the page takes the quote
    // again under a new session, what was typed still on its sheets: read only, saying who,
    // when someone else took it meanwhile.
    const shownAgain = (event: PageTransitionEvent) => {
      if (event.persisted) void useOpenQuoteStore.getState().resumeEditing()
    }
    window.addEventListener("pagehide", closing)
    window.addEventListener("pageshow", shownAgain)
    return () => {
      window.removeEventListener("pagehide", closing)
      window.removeEventListener("pageshow", shownAgain)
      useOpenQuoteStore.getState().stopEditing()
    }
    // The route's key says all of it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeKey])

  // A quote the quote store refused is asked for again on the store's own bound, saying why
  // meanwhile, so tables put right in SQL open it with no reload; each answer that refuses
  // it again arms the next.
  useEffect(() => {
    if (status !== "error" || refusedOpen === null) return
    const { reference, option } = refusedOpen
    // As the route asked for it: a quote opened to edit is asked for again to edit.
    const timer = window.setTimeout(() => void useOpenQuoteStore.getState().openQuote(reference, option, route.mode), QUOTES_RECHECK_MS)
    return () => window.clearTimeout(timer)
  }, [status, refusedOpen, route.mode])

  // Leaving with values not saved asks first; closing the tab warns.
  useEffect(() => {
    if (!dirty) return
    setLeaveGuard(() =>
      confirmed({
        title: "Leave without saving?",
        text: endorsing
          ? "Your amendment of this quote is not applied. This browser keeps it, offered back when you open the quote again, until you apply or discard it."
          : "Your changes to this quote are not saved. This browser keeps them, offered back when you open the quote again, until you save or discard them.",
        confirm: "Leave",
      }),
    )
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener("beforeunload", warn)
    return () => {
      setLeaveGuard(null)
      window.removeEventListener("beforeunload", warn)
    }
  }, [dirty, endorsing])

  // Values not saved are kept in the browser as they are typed, and again as the quote is left or
  // the page goes: the last keys typed are kept too, and all of it where another tab of the
  // quote's, which keeps its own in the same place, has let that go since.
  const typing = useRef(false)
  // Typed back to the saved values, the draft is reconciled too: kept no more.
  const wasDirty = useRef(false)
  useEffect(() => {
    if (!dirty && !wasDirty.current) return
    wasDirty.current = dirty
    typing.current = true
    const timer = window.setTimeout(() => {
      typing.current = false
      setUnkept(!useOpenQuoteStore.getState().keepDraft())
    }, 400)
    return () => window.clearTimeout(timer)
  }, [dirty, values])
  useEffect(() => {
    const flush = () => {
      if (!typing.current && !wasDirty.current) return
      typing.current = false
      useOpenQuoteStore.getState().keepDraft()
    }
    window.addEventListener("pagehide", flush)
    return () => {
      window.removeEventListener("pagehide", flush)
      flush()
    }
  }, [routeKey])

  // Leaving the quote for the Quotes page ends it: an answer still to come opens nothing, and
  // a question asked about it is dropped.
  useEffect(() => () => {
    useQuestionStore.getState().answer(null)
    useOpenQuoteStore.getState().close()
  }, [])

  // Ctrl+S saves, or applies, a field being typed in committed first.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || inModalDialog(event.target) || !hasModifier(event)) return
      if (event.key.toLowerCase() === "s") {
        event.preventDefault()
        saveCommittingField(event.target, () => void sendOpen())
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [])

  return (
    <>
      <QuoteBar reference={route.reference} dirty={dirty} />
      {status === "loading" && (
        <div role="status" className="flex flex-1 items-center justify-center text-[13px]" style={{ color: "var(--text-muted)" }}>
          Opening the quote…
        </div>
      )}
      {status === "error" && (
        <div role="alert" className="flex flex-1 flex-col items-center justify-center gap-2 p-8 text-[13px]" style={{ color: "var(--danger-text)" }}>
          {/* A refusal naming what does not fit reads as it is written: a table to a line, its columns under it. */}
          <span className="whitespace-pre-wrap text-left" data-testid="quote-load-error">
            The quote could not be opened: {loadError}
          </span>
          <a href={listPath()} onClick={(event) => followLink(event, listPath())} className={BUTTON}>
            <ArrowLeft size={12} /> Back to Quotes
          </a>
        </div>
      )}
      {status === "ready" && (
        <div className="flex min-h-0 flex-1">
          <main className="relative flex min-h-0 min-w-0 flex-1 flex-col" aria-label="Sheets">
            <QuoteLine />
            <QuoteNotices unkept={unkept} dirty={dirty} />
            <div className="px-4 pt-2">
              <PageTabs />
            </div>
            <SheetCanvas />
          </main>
          {historyOpen && quote !== null && <HistoryPanel />}
        </div>
      )}
    </>
  )
}

/** The quote's bar: back to the policy of `reference`, its identity, its actions and the zoom. */
function QuoteBar({ reference, dirty }: { reference: string; dirty: boolean }) {
  const form = useAppStore((s) => s.form)
  const release = useAppStore((s) => s.release)
  const status = useOpenQuoteStore((s) => s.status)
  const quote = useOpenQuoteStore((s) => s.quote)
  const savedTables = useOpenQuoteStore((s) => s.savedTables)
  const saving = useOpenQuoteStore((s) => s.saving)
  const working = useOpenQuoteStore(busy)
  const historyOpen = useOpenQuoteStore((s) => s.historyOpen)
  const change = useOpenQuoteStore((s) => s.change)
  const setHistoryOpen = useOpenQuoteStore((s) => s.setHistoryOpen)
  const baseline = useOpenQuoteStore((s) => s.baseline)
  const offered = useOpenQuoteStore((s) => s.offered)
  const unanswered = useOpenQuoteStore((s) => s.unanswered)
  const values = useWorkbenchPreviewStore((s) => s.quote)
  const price = useWorkbenchPreviewStore((s) => s.price)
  const error = useWorkbenchPreviewStore((s) => s.error)
  const zoomBy = useWorkbenchViewStore((s) => s.zoomBy)
  const addToast = useToastStore((s) => s.addToast)
  const reason = useOpenQuoteStore(readOnlyReason)
  // The endorsement its sheets take, none while someone else holds the quote.
  const endorsing = useOpenQuoteStore((s) => (readOnlyReason(s) === "endorsing" ? s.endorsing : null))
  const editor = release?.can_edit ?? true
  const ready = status === "ready" && form !== null
  // As the server counts typing: what the sheets show, the details the app sets and the defaults aside.
  const typed = form !== null && quoteEligible(form, values, appSetColumns(form, transactionType(values)))
  // A typed index blank, repeated or too long keys no row, so the quote is not saved.
  const unkeyed = typed ? (quoteIndexProblems(form, values)[0]?.message ?? null) : null
  const priced = form !== null && price !== null && price.basis === basisOf(form, values)
  const closed = reason !== null
  // The quote's name as it was made: its quote_details.quote_name, which no save changes.
  const name = quote?.details[NAME_COLUMN]
  // A saved quote whose values are as saved, priced as saved on this release, or unpriced as
  // saved, has nothing new to save; a price made since, or one of another release, has.
  const samePrice = priced
    ? savedTables !== null && quote?.priced_release === release?.id && canonicalJson(price.tables) === canonicalJson(savedTables)
    : savedTables === null
  const nothingNew = quote !== null && !dirty && samePrice

  // Why a quote read only takes no change, in the words its controls say it in.
  const closedWhy =
    reason === "read"
      ? "Open this quote with Edit on its policy's page to change it"
      : reason === "editing"
        ? "Someone else is editing this quote"
        : reason === "out_of_date"
          ? "This quote is out of date"
          : reason === "endorsing"
            ? "This quote is being amended"
            : "This quote does not take changes as it is"
  const saveTitle = closed ? closedWhy : !typed ? "Type the quote first" : (unkeyed ?? "Save the quote (Ctrl+S)")

  // Whether the quote passes its checks is the server's to say as it is marked final, or
  // actioned; Validation says what it would say, of what the sheets hold, and Mark final and
  // Action are off while it says the quote fails one.
  const earliest = quote === null ? null : ownEarliest(quote)
  const failing = useMemo(() => form !== null && quoteChecks(form, values, price?.tables ?? null, earliest).some((check) => !check.passed), [form, values, price, earliest])
  const finalBlock = !editor
    ? "Changing quotes needs the app's edit role"
    : quote === null
      ? "The quote is not open yet"
      : closed
        ? closedWhy
        : dirty
          ? "Save your changes first"
          : quote.priced_release === null
            ? priced
              ? "Save the quote first"
              : "The quote has no price yet"
            : quote.priced_release !== release?.id
              ? "Saved on an earlier release: save it again first"
              : failing
                ? "The quote does not pass Validation"
                : null

  const markFinal = async () => {
    if (quote === null) return
    const yes = await confirmed({
      title: `Mark ${quote.label} final?`,
      text: "It becomes the final quotation, and takes no save until someone amends it, giving a reason.",
      confirm: "Mark final",
    })
    if (!yes) return
    await answer([openQuotePart()], change("final", {}, quote), {
      ok: (changed) => {
        if (changed !== null) addToast("success", `${quote.label} is final`)
      },
    })
  }

  const amend = async () => {
    if (quote === null) return
    const given = await useQuestionStore.getState().ask({
      title: `Amend ${quote.label}?`,
      text: "It goes back to draft, and its next save replaces the final quotation.",
      confirm: "Amend",
      reason: { label: "Why it is being amended" },
    })
    if (given === null) return
    await answer([openQuotePart()], change("amend", { reason: given.reason }, quote), {
      ok: (changed) => {
        if (changed !== null) addToast("success", `${quote.label} is a draft again`)
      },
    })
  }

  const bindTitle = reason !== "final" || quote === null ? closedWhy : bindBlock(form, quote)

  const bind = async () => {
    if (quote === null) return
    const yes = await confirmed({
      title: `Bind ${quote.label}?`,
      text: `It becomes the bound quote of ${quote.reference}, its values and price kept as they are. No other option of its term can then be bound or renewed.`,
      confirm: "Bind",
    })
    if (!yes) return
    await answer([openQuotePart()], change("bind", {}, quote), {
      ok: (changed) => {
        if (changed !== null) addToast("success", `${quote.label} is bound`)
      },
    })
  }

  const action = async () => {
    if (quote === null) return
    const cancels = quoteKind(quote) === "cancellation"
    const from = dayText(String(quote.details[QUOTE_DETAILS.effective_date]))
    const yes = await confirmed({
      title: `Action ${quote.label}?`,
      text: cancels
        ? `It cancels the policy from ${from}, its values and price kept as they are. The policy then takes no other change.`
        : `It changes the policy from ${from}, its values and price kept as they are. Any other MTA or cancellation at quote is then out of date.`,
      confirm: "Action",
    })
    if (!yes) return
    await answer([openQuotePart()], change("action", {}, quote), {
      ok: (changed) => {
        if (changed !== null) addToast("success", `${quote.label} is actioned`)
      },
    })
  }

  /** Undo the Bind or the Action the quote stands by, back at the stage before. */
  const undo = async () => {
    if (quote === null) return
    const [done, back] = quote.stage === "bound" ? ["bind", "final"] : ["action", "at quote"]
    const given = await useQuestionStore.getState().ask({
      title: `Undo the ${done} of ${quote.label}?`,
      text: `It goes back to ${back === "final" ? "final" : "quote"}, its values and price kept as they are.`,
      confirm: `Undo ${done}`,
      reason: { label: "Why it is being undone" },
    })
    if (given === null) return
    await answer([openQuotePart()], change("undo", { reason: given.reason }, quote), {
      ok: (changed) => {
        if (changed !== null) addToast("success", `${quote.label} is ${back} again`)
      },
    })
  }
  const undoTitle = quote === null || (reason !== "bound" && reason !== "actioned") ? closedWhy : undoBlock(quote)

  // Only a quote read only for its stage alone is endorsed, and one sent before is answered first.
  const endorseTitle = quote === null || reason !== quote.stage ? closedWhy : (endorseBlock(quote) ?? (offered !== null && offered.pending !== null ? "An amendment sent before has no answer yet" : null))

  // Opened from its policy's page to have something done to it, it is at once, where it takes it.
  const starting = useOpenQuoteStore((s) => (s.status === "ready" ? s.starting : null))
  useEffect(() => {
    if (starting === null || useOpenQuoteStore.getState().starting === null) return
    useOpenQuoteStore.getState().started()
    if (starting === "final" && finalBlock === null) void markFinal()
    if (starting === "action" && finalBlock === null) void action()
    if (starting === "bind" && bindTitle === null) void bind()
    if (starting === "amend" && reason === "final") void amend()
    if (starting === "endorse" && endorseTitle === null) void useOpenQuoteStore.getState().startEndorsing()
    if (starting === "undo" && undoTitle === null) void undo()
    // Once, as the quote opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [starting])

  const applyTitle = endorsing === null || form === null || quote === null || unanswered !== null ? null : applyBlock(form, quote, values, baseline, endorsing.effective)

  const stopEndorsing = async () => {
    if (dirty && !(await confirmed({ title: "Discard this amendment?", text: "What you typed is lost.", confirm: "Discard", danger: true }))) return
    useOpenQuoteStore.getState().stopEndorsing()
  }

  return (
    <AppHeader label="Quote toolbar">
      <a
        href={policyPath(reference)}
        onClick={(event) => followLink(event, policyPath(reference))}
        className="toolbar-btn toolbar-action w-auto"
        style={{ width: "auto" }}
        title={`Back to ${reference}`}
        data-testid="back-to-policy"
      >
        <ArrowLeft size={13} aria-hidden="true" /> Policy
      </a>
      <div className="flex min-w-[180px] max-w-[320px] flex-col gap-0.5" data-testid="quote-identity">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-[12px] font-semibold" style={{ color: "var(--text-accent)" }} data-testid="quote-reference">
            {quote?.label ?? "New quote"}
          </span>
          {quote !== null && <ChangeLabel quote={quote} />}
          {quote !== null && <StageChip stage={quote.stage} />}
          {quote?.archived && <StageChip stage="archived" />}
          {(reason === "read" || reason === "editing") && (
            <span className="text-[10px]" style={{ color: "var(--text-muted)" }} data-testid="quote-read-only">
              Read only
            </span>
          )}
          {endorsing !== null && (
            <span className="text-[10px]" style={{ color: "var(--text-secondary)" }} data-testid="quote-endorsing">
              Amending
            </span>
          )}
          {dirty && (
            <span className="text-[10px]" style={{ color: "var(--warning)" }} data-testid="quote-unsaved">
              Unsaved
            </span>
          )}
        </div>
        {typeof name === "string" && name !== "" && (
          <span className="truncate text-[12px]" style={{ color: "var(--text-primary)" }} title={name} data-testid="quote-name">
            {name}
          </span>
        )}
      </div>
      <ToolbarColumn role="group" aria-label="Save">
        {endorsing !== null ? (
          <button type="button" className="toolbar-fill toolbar-fill-save" onClick={() => void applyOpen()} disabled={!ready || working || applyTitle !== null} title={applyTitle ?? "Change the quote at its agreed price (Ctrl+S)"} data-testid="apply-endorsement">
            {saving ? "Applying…" : "Apply"}
          </button>
        ) : (
          <button type="button" className="toolbar-fill toolbar-fill-save" onClick={() => void saveOpen()} disabled={!ready || working || closed || !typed || unkeyed !== null || nothingNew} title={!closed && nothingNew ? "Nothing has changed since the quote was saved" : saveTitle} data-testid="save-quote">
            {saving ? "Saving…" : "Save"}
          </button>
        )}
        <ToolbarButton icon={History} onClick={() => setHistoryOpen(!historyOpen)} aria-pressed={historyOpen} disabled={quote === null} title="The quote's note, activity and related quotes">
          History
        </ToolbarButton>
      </ToolbarColumn>
      <ToolbarColumn role="group" aria-label="Validation">
        <ValidationButton form={form} values={values} tables={price?.tables ?? null} earliest={earliest} disabled={!ready} />
        {endorsing !== null ? (
          <ToolbarButton icon={X} onClick={() => void stopEndorsing()} disabled={working || unanswered !== null} title={unanswered === null ? "Leave the quote as it is" : "The amendment has no answer yet: apply it again"}>
            Cancel
          </ToolbarButton>
        ) : quote?.stage === "final" ? (
          <ToolbarButton icon={LockOpen} onClick={() => void amend()} disabled={working || reason !== "final"} title={reason === "final" ? "Take the quote back to draft to amend it, giving a reason" : closedWhy}>
            Amend
          </ToolbarButton>
        ) : quote?.stage === "bound" ? (
          <ToolbarButton icon={Undo2} onClick={() => void undo()} disabled={working || undoTitle !== null} title={undoTitle ?? "Take the quote back to final, giving a reason"}>
            Undo bind
          </ToolbarButton>
        ) : quote?.stage === "actioned" ? (
          <ToolbarButton icon={Undo2} onClick={() => void undo()} disabled={working || undoTitle !== null} title={undoTitle ?? "Take the quote back to quote, giving a reason"}>
            Undo action
          </ToolbarButton>
        ) : quote?.stage === "quote" ? (
          <ToolbarButton icon={CheckCheck} onClick={() => void action()} disabled={working || finalBlock !== null} title={finalBlock ?? "Make this what the policy holds"}>
            Action
          </ToolbarButton>
        ) : (
          <ToolbarButton icon={BadgeCheck} onClick={() => void markFinal()} disabled={working || finalBlock !== null} title={finalBlock ?? "Pin the quote as the final quotation"}>
            Mark final
          </ToolbarButton>
        )}
      </ToolbarColumn>
      {endorsing !== null && quote !== null && <EffectiveDate effective={endorsing.effective} period={endorsedPeriod(quote)} disabled={working || unanswered !== null} />}
      {endorsing === null && quote?.stage === "final" && (
        <ToolbarColumn role="group" aria-label="Bind">
          <ToolbarButton icon={Lock} onClick={() => void bind()} disabled={working || bindTitle !== null} title={bindTitle ?? "Make this the bound quote of its term"}>
            Bind
          </ToolbarButton>
        </ToolbarColumn>
      )}
      {endorsing === null && quote !== null && takesEndorsement(quote) && (
        <ToolbarColumn role="group" aria-label="Amend">
          <ToolbarButton icon={PenLine} onClick={() => void useOpenQuoteStore.getState().startEndorsing()} disabled={working || endorseTitle !== null} title={endorseTitle ?? "Change the quote's wording at its agreed price"}>
            Amend
          </ToolbarButton>
        </ToolbarColumn>
      )}
      <ZoomInOut onZoomIn={() => zoomBy(ZOOM_STEP)} onZoomOut={() => zoomBy(-ZOOM_STEP)} />
      {error !== null && (
        <span data-testid="app-pricing-error" className="max-w-96 truncate text-xs" style={{ color: "var(--warning)" }} title={error}>
          {error}
        </span>
      )}
    </AppHeader>
  )
}

/** The day an endorsement takes effect on, in the bar. */
function EffectiveDate({ effective, period: [first, last], disabled }: { effective: string; period: Period; disabled: boolean }) {
  return (
    <label className="flex flex-col gap-1 text-[10px]" style={{ color: "var(--text-secondary)" }}>
      Effective date
      <input
        type="date"
        value={effective}
        min={first ?? undefined}
        max={last ?? undefined}
        disabled={disabled}
        onChange={(event) => useOpenQuoteStore.getState().setEffective(event.target.value)}
        className="focus-ring rounded px-1 py-0.5 text-[12px]"
        style={{ background: "var(--bg-input)", border: "1px solid var(--border)", color: "var(--text-primary)" }}
      />
    </label>
  )
}

/** The line under the bar: who saved the quote, where it came from, who it is with. */
function QuoteLine() {
  const release = useAppStore((s) => s.release)
  const people = useAppStore((s) => s.people)
  const loadPeople = useAppStore((s) => s.loadPeople)
  const quote = useOpenQuoteStore((s) => s.quote)
  const working = useOpenQuoteStore(busy)
  const change = useOpenQuoteStore((s) => s.change)
  const reason = useOpenQuoteStore(readOnlyReason)

  useEffect(() => {
    void loadPeople()
  }, [loadPeople])

  const muted = { color: "var(--text-secondary)" }
  const assign = async (to: string) => {
    if (quote === null) return
    let assignee = to
    if (to === "") {
      const given = await useQuestionStore.getState().ask({
        title: `Assign ${quote.label}`,
        text: "Name who the quote is with now, as the app shows who is signed in.",
        confirm: "Assign",
        reason: { label: "Their sign-in name" },
      })
      if (given === null) return
      assignee = given.reason
    }
    if (assignee !== quote.assignee) void change("assignee", { assignee }, quote)
  }
  const choices = [...new Set([...(quote === null ? [] : [quote.assignee]), ...(release === null ? [] : [release.principal]), ...people])].sort()
  const sourcePath = quote === null || quote.source_reference === null || quote.source_option === null ? null : quotePath(quote.source_reference, quote.source_option)

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-1.5 text-[11px]" style={{ borderBottom: "1px solid var(--border)" }} data-testid="quote-line">
      {quote === null ? null : (
        <>
          <span style={muted} title={fullTime(quote.saved_at)}>
            Saved {relativeTime(new Date(quote.saved_at))} by {quote.saved_by}
          </span>
          {quote.relation !== null && sourcePath !== null && (
            <span style={muted}>
              {RELATION_LABEL[quote.relation]} of{" "}
              <a href={sourcePath} onClick={(event) => followLink(event, sourcePath)} style={{ color: "var(--text-accent)" }}>
                {quote.source_label}
              </a>
            </span>
          )}
          <label className="ml-auto flex items-center gap-1.5" style={muted}>
            With
            <select
              aria-label="Assigned to"
              value={quote.assignee}
              disabled={working || !takesChanges(reason)}
              onChange={(event) => void assign(event.target.value)}
              className="focus-ring rounded px-1 py-0.5 text-[11px]"
              style={{ border: "1px solid var(--border)", color: "var(--text-primary)" }}
            >
              {choices.map((person) => (
                <option key={person} value={person}>
                  {person === release?.principal ? `${person} (you)` : person}
                </option>
              ))}
              <option value="">Someone else…</option>
            </select>
          </label>
        </>
      )}
    </div>
  )
}

/** An endorsement of `quote` kept in this browser, offered back: to send again, to go on with, or, typed over contents the quote no longer has, to discard. */
function EndorsementOffer({ quote, offered }: { quote: WorkbenchAppQuote; offered: EndorsementDraft }) {
  const working = useOpenQuoteStore(busy)
  const startEndorsing = useOpenQuoteStore((s) => s.startEndorsing)
  const discard = useOpenQuoteStore((s) => s.discardEndorsement)
  const sent = offered.pending !== null
  const moved = offered.contents !== quote.content_version
  const blocked = endorseBlock(quote)
  return (
    <Notice
      tone="info"
      testId="notice-offered"
      actions={
        <>
          {sent ? (
            <button type="button" className={BUTTON} onClick={() => void applyOpen()} disabled={working}>
              Try again
            </button>
          ) : (
            !moved && (
              <button type="button" className={BUTTON} onClick={() => void startEndorsing(offered)} disabled={working || blocked !== null} title={blocked ?? undefined}>
                Restore it
              </button>
            )
          )}
          <button type="button" className={BUTTON} onClick={discard} disabled={working}>
            Discard
          </button>
        </>
      }
    >
      You have an amendment of this quote from {relativeTime(new Date(offered.keptAt))} that {sent ? "had no answer, so it may have been made." : "was not applied."}
      {!sent && moved && " The quote has changed since then, so it cannot be restored."}
    </Notice>
  )
}

/** The places a refusal names, each set apart, one after another. */
function Places({ places }: { places: readonly string[] }) {
  return (
    <>
      {places.map((place, index) => (
        <Fragment key={`${index}:${place}`}>
          {index > 0 && "; "}
          <span className="font-medium">{place}</span>
        </Fragment>
      ))}
      .
    </>
  )
}

/** What stands in the way, and what can be done about it, one notice each. */
function QuoteNotices({ unkept, dirty }: { unkept: boolean; dirty: boolean }) {
  const quote = useOpenQuoteStore((s) => s.quote)
  const conflict = useOpenQuoteStore((s) => s.conflict)
  const refusal = useOpenQuoteStore((s) => s.refusal)
  const releaseChanged = useAppStore((s) => s.releaseChanged)
  const error = useOpenQuoteStore((s) => s.error)
  const moved = useOpenQuoteStore((s) => s.moved)
  const dropped = useOpenQuoteStore((s) => s.dropped)
  const recovered = useOpenQuoteStore((s) => s.recovered)
  const working = useOpenQuoteStore(busy)
  const dismiss = useOpenQuoteStore((s) => s.dismiss)
  const restoreDraft = useOpenQuoteStore((s) => s.restoreDraft)
  const discardDraft = useOpenQuoteStore((s) => s.discardDraft)
  const offered = useOpenQuoteStore((s) => s.offered)
  const unanswered = useOpenQuoteStore((s) => s.unanswered)
  const endorsing = useOpenQuoteStore((s) => (readOnlyReason(s) === "endorsing" ? s.endorsing : null))
  const reason = useOpenQuoteStore(readOnlyReason)
  const editedBy = useOpenQuoteStore((s) => s.editedBy)
  const heldTyping = useOpenQuoteStore((s) => s.heldTyping)
  // A cancellation's values are the policy's: nothing is saved of them as a quote of its own.
  const unsaveable = quote === null ? null : madeBlock(quote, "duplicate")

  const openNewest = async () => {
    if (quote === null) return
    const { reference, option } = quote
    const { mode } = useOpenQuoteStore.getState()
    // Moved to the quote's address, as it was opened, its route opens it; there already,
    // nothing else will.
    const path = mode === "edit" ? editPath(reference, option) : quotePath(reference, option)
    if ((await navigate(path, { force: true })) === "here") {
      void useOpenQuoteStore.getState().openQuote(reference, option, mode)
    }
  }

  return (
    <>
      {releaseChanged && <ReleaseNotice kept />}
      {conflict !== null && (
        <Notice
          tone="warning"
          testId="notice-conflict"
          actions={
            <>
              <button type="button" className={BUTTON} onClick={() => void openNewest()}>
                Open the newest
              </button>
              {endorsing === null && (
                <button type="button" className={BUTTON} onClick={() => useNewQuoteStore.getState().openSaveAsNew()} disabled={working || unsaveable !== null} title={unsaveable ?? undefined}>
                  Save mine as a new quote
                </button>
              )}
            </>
          }
          onDismiss={() => dismiss("conflict")}
        >
          {conflict.message}
          {dirty && " Your changes are still on the sheets."}
        </Notice>
      )}
      {refusal !== null && (
        <Notice tone="danger" testId={refusal.of === "save" ? "notice-invalid" : "notice-not-ready"} onDismiss={() => dismiss("refusal")}>
          {refusal.of === "save"
            ? `Not ${endorsing === null ? "saved" : "amended"}, as these values are not of their columns' types: `
            : endorsing !== null
              ? "Not amended: "
              : quote?.stage === "quote"
                ? "Not actioned: "
                : "Not marked final: "}
          <Places places={refusal.places} />
        </Notice>
      )}
      {error !== null && (
        <Notice tone="danger" testId="notice-error" onDismiss={() => dismiss("error")}>
          <span className="whitespace-pre-wrap">{error}</span>
        </Notice>
      )}
      {unkept && (
        <Notice tone="warning" testId="notice-unkept">
          This browser could not keep your changes: {endorsing === null ? "save" : "apply"} them before you leave.
        </Notice>
      )}
      {recovered !== null && (
        <Notice
          tone="info"
          testId="notice-recovered"
          actions={
            <>
              <button type="button" className={BUTTON} onClick={restoreDraft}>
                Restore them
              </button>
              <button type="button" className={BUTTON} onClick={discardDraft}>
                Discard
              </button>
            </>
          }
        >
          You have changes to this quote from {relativeTime(new Date(recovered.keptAt))} that were not saved to the server.
          {quote !== null && recovered.version !== null && recovered.version !== quote.version && " The quote has changed since then."}
        </Notice>
      )}
      {endorsing !== null && unanswered !== null && !working && (
        <Notice
          tone="warning"
          testId="notice-unanswered"
          actions={
            <button type="button" className={BUTTON} onClick={() => void applyOpen()}>
              Try again
            </button>
          }
        >
          The amendment had no answer, so it may have been made.
        </Notice>
      )}
      {endorsing !== null && endorsing.leaves.length > 0 && (
        <Notice tone="warning" testId="notice-leaves">
          Applying this puts {endorsing.leaves.join(", ")} out of date.
        </Notice>
      )}
      {endorsing === null && offered !== null && quote !== null && <EndorsementOffer quote={quote} offered={offered} />}
      {quote !== null && quote.archived && (
        <Notice tone="info" testId="notice-archived">
          Archived{quote.archived_by !== null && ` by ${quote.archived_by}`}{quote.archived_at !== null && ` ${relativeTime(new Date(quote.archived_at))}`}, read only. Restore it from its policy's page to change it.
        </Notice>
      )}
      {reason === "editing" && editedBy !== null && (
        <Notice
          tone="warning"
          testId="notice-editing"
          actions={
            <button type="button" className={BUTTON} onClick={() => void useOpenQuoteStore.getState().openQuote(quote?.reference ?? "", quote?.option ?? 1, "edit")} disabled={quote === null}>
              Try again
            </button>
          }
        >
          {editedBy} is editing this quote, so it is open read only.
          {heldTyping === "kept" && " What you typed is kept in this browser."}
          {heldTyping === "lost" && " What you typed could not be kept in this browser: copy what you need before trying again."}
        </Notice>
      )}
      {!canEdit() && (
        <Notice tone="info" testId="notice-reader">
          You can read quotes in this app; changing them needs the {useAppStore.getState().release?.edit_role ?? "edit"} role.
        </Notice>
      )}
      {quote !== null && !quote.archived && endorsing === null && quote.stage === "final" && quote.final_at !== null && (
        <Notice tone="info" testId="notice-final">
          Marked final by {quote.final_by} {relativeTime(new Date(quote.final_at))}. Amend it, giving a reason, to change it.
        </Notice>
      )}
      {quote !== null && endorsing === null && (quote.stage === "bound" || quote.stage === "actioned") && quote.locked_at !== null && (
        <Notice tone="info" testId={`notice-${quote.stage}`}>
          {quote.stage === "bound" ? "Bound" : "Actioned"} by {quote.locked_by} {relativeTime(new Date(quote.locked_at))}.
        </Notice>
      )}
      {quote !== null && !quote.archived && quote.out_of_date !== null && (
        <Notice tone="warning" testId="notice-out-of-date">
          Out of date: {quote.out_of_date}. Make the change again from the policy as it is now.
        </Notice>
      )}
      {moved && (
        <Notice tone="warning" testId="notice-moved" onDismiss={() => dismiss("moved")}>
          The quote ran again as it was saved and its results changed: the sheets show the results saved.
        </Notice>
      )}
      {dropped.length > 0 && (
        <Notice tone="warning" testId="notice-dropped" onDismiss={() => dismiss("dropped")}>
          No place on the current sheets for: {dropped.join(", ")}.
        </Notice>
      )}
    </>
  )
}
