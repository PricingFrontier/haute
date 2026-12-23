/**
 * The policy's page (specs/workbench): everything under one reference. Its head says who it is
 * for, its term's dates, where it stands and which version is in force today; beneath, a table
 * for each term, newest first, of its entries, each with Copy link and Read and, for one who may
 * change quotes, Archive, Edit and Actions, a menu of what is done to the entry, each off saying
 * why while the entry does not take it (`quoteActions`).
 */
import { Archive, ArchiveRestore, ArrowLeft, BadgeCheck, CalendarX2, Check, CheckCheck, ChevronDown, CircleX, FilePenLine, GitBranchPlus, Link2, Lock, PenLine, RefreshCcw, RotateCw, Undo2, UserX, X, type LucideIcon } from "lucide-react"
import { useEffect } from "react"
import type { QuoteChange, QuoteChangeFields } from "../api/app"
import { apiErrorStatus } from "../api/errors"
import type { WorkbenchAppPolicyQuote, WorkbenchAppPolicyResponse, WorkbenchAppQuote } from "../api/types"
import { useRequestKind } from "../hooks/useRequestKind"
import useToastStore from "../stores/useToastStore"
import { answer, under } from "../utils/answers"
import { dayText } from "../utils/isoDate"
import type { PolicyChange } from "../utils/policyChange"
import { relativeTime } from "../utils/relativeTime"
import { QUOTE_DETAILS } from "../utils/workbenchForm"
import AppHeader from "./AppHeader"
import { archiveBlock, bindBlock, CHANGE_LABEL, endorseBlock, entryName, isClosed, madeBlock, outOfDate, quoteKind, restingBlock, savedBlock, stageBlock, takesEndorsement, undoBlock, type EntryStep, type Relation } from "./quoteActions"
import { askChange, changeAsked, sendChange, type AskedChange } from "./quoteChanges"
import { appErrorMessage, detailLabel, fullTime, QUOTES_RECHECK_MS, readDraft, referenceLabel, referenceWords, writeSuperseded } from "./quoteValues"
import { followLink, listPath, navigate, policyPath, quotePath } from "./route"
import { BUTTON, FILL_STYLE, Menu, PolicyStatusChip, ROW, ROW_BUTTON, ROW_FILL_BUTTON, ROW_ICON_BUTTON, StageChip, type MenuItem } from "./ui"
import useAppStore from "./useAppStore"
import useNewQuoteStore from "./useNewQuoteStore"
import { editQuote, openDraftKey } from "./useOpenQuoteStore"
import usePolicyStore from "./usePolicyStore"

const MUTED = { color: "var(--text-secondary)" }

/** The day an entry takes effect on: a change's own, an option's inception. */
const startOf = (entry: WorkbenchAppPolicyQuote): unknown => entry.details[quoteKind(entry) === "new" ? QUOTE_DETAILS.inception_date : QUOTE_DETAILS.effective_date]

const day = (value: unknown): string => (typeof value === "string" && value !== "" ? dayText(value) : "—")

/** How far `entry` is from standing for its term while none is bound: one not archived before any that is, and of those one still open before any closed. */
const putBy = (entry: WorkbenchAppPolicyQuote): number => (entry.archived ? 2 : 0) + (isClosed(entry.stage) ? 1 : 0)

/** What the term `entries` are of stands at: its current version, or, none bound, the entry saved last of those least put by. */
const standing = (entries: readonly WorkbenchAppPolicyQuote[]): WorkbenchAppPolicyQuote =>
  entries.find((entry) => entry.option === entry.current_option) ??
  entries.reduce((last, entry) => ((putBy(entry) === putBy(last) ? entry.saved_at >= last.saved_at : putBy(entry) < putBy(last)) ? entry : last))

/** The policy dates `entry` holds. */
function datesOf(entry: WorkbenchAppPolicyQuote): string {
  const [from, to] = [entry.details[QUOTE_DETAILS.inception_date], entry.details[QUOTE_DETAILS.expiry_date]]
  return from || to ? `${day(from)} to ${day(to)}` : ""
}

export default function PolicyPage({ reference }: { reference: string }) {
  const shown = usePolicyStore((s) => s.reference)
  const status = usePolicyStore((s) => s.status)
  const policy = usePolicyStore((s) => s.policy)
  const error = usePolicyStore((s) => s.error)
  const refusals = usePolicyStore((s) => s.refusals)
  const load = usePolicyStore((s) => s.load)

  useEffect(() => {
    void load(reference)
  }, [load, reference])

  // One the quote store refused is asked for again on the store's own bound, as the list is.
  useEffect(() => {
    if (refusals === 0) return
    const timer = window.setTimeout(() => void load(reference), QUOTES_RECHECK_MS)
    return () => window.clearTimeout(timer)
  }, [load, reference, refusals])

  const ready = shown === reference && status === "ready" && policy !== null
  return (
    <>
      <AppHeader label="Policy toolbar">
        <a href={listPath()} onClick={(event) => followLink(event, listPath())} className="toolbar-btn toolbar-action w-auto" style={{ width: "auto" }} title="Back to Quotes" data-testid="back-to-quotes">
          <ArrowLeft size={13} aria-hidden="true" /> Quotes
        </a>
      </AppHeader>
      <main className="min-h-0 flex-1 overflow-auto px-4 py-3 text-xs" aria-label={`Policy ${reference}`} data-testid="policy-page">
        {ready ? (
          <PolicyShown policy={policy} />
        ) : shown === reference && status === "missing" ? (
          <p role="alert" className="py-10 text-center" style={MUTED} data-testid="policy-missing">
            {error}
          </p>
        ) : shown === reference && status === "error" ? (
          <p className="py-6 text-center">
            <span role="alert" className="inline-block whitespace-pre-wrap text-left align-top" style={{ color: "var(--danger-text)" }} data-testid="policy-error">
              The policy could not be read: {error}
            </span>{" "}
            <button type="button" className={BUTTON} onClick={() => void load(reference)}>
              <RotateCw size={12} /> Retry
            </button>
          </p>
        ) : (
          <div role="status" aria-label="Reading the policy" className="flex flex-col gap-3">
            {[40, 90, 75, 85].map((width) => (
              <div key={width} className="h-3 animate-pulse rounded" style={{ background: "var(--bg-hover)", width: `${width}%` }} />
            ))}
          </div>
        )}
      </main>
    </>
  )
}

function PolicyShown({ policy }: { policy: WorkbenchAppPolicyResponse }) {
  const form = useAppStore((s) => s.form)
  const { entries } = policy
  const leading = entries.find((entry) => entry.option === policy.leads) ?? entries[0]
  const inForce = entries.find((entry) => entry.option === policy.in_force)
  const terms = [...new Set(entries.map((entry) => entry.term))].sort((a, b) => b - a)
  const held = (name: string) => leading.details[name]
  return (
    <>
      <header className="flex flex-wrap items-start gap-x-6 gap-y-2 pb-3" data-testid="policy-head">
        <div className="flex min-w-0 flex-col gap-0.5">
          <div className="flex items-center gap-2">
            <h2 className="font-mono text-[14px] font-semibold" style={{ color: "var(--text-accent)" }}>
              {policy.reference}
            </h2>
            <PolicyStatusChip policy={policy} />
          </div>
          <span className="font-medium" style={{ color: "var(--text-primary)" }}>
            {[held(QUOTE_DETAILS.insured), held(QUOTE_DETAILS.broker)].filter(Boolean).join(" · ") || leading.title}
          </span>
          <span style={MUTED}>{datesOf(leading)}</span>
          {leading.current_option !== null && (
            <span style={MUTED} data-testid="policy-in-force">
              {inForce === undefined ? "Nothing in force today" : `In force today: ${entryName(inForce)} (${inForce.label})`}
            </span>
          )}
        </div>
      </header>
      {terms.map((term) => (
        <Term key={term} term={term} policy={policy} entries={entries.filter((entry) => entry.term === term)} referenceHeading={referenceLabel(form)} />
      ))}
    </>
  )
}

/** The New quote window for a quote made from `quote` as a `relation` of it, as a control's press opens it, and why it is off. */
function useDerive(quote: WorkbenchAppPolicyQuote) {
  return (relation: Relation, title: string) => {
    const why = madeBlock(quote, relation)
    return {
      run: () => void useNewQuoteStore.getState().openDerived({ reference: quote.reference, option: quote.option, relation }, { label: quote.label }),
      disabled: why !== null,
      title: why ?? title,
    }
  }
}

/** A column's title, wrapped in its fixed width: the form names the reference and the dates, at any length. */
const HEAD = "h-7 px-2 py-1 font-semibold wrap-anywhere"
/** The columns' widths, the same for every term, so that one term reads beneath another; the stage's takes what is left. */
const WIDTHS = [165, 130, 70, 100, null, 92, 86, 90, 72, 285] as const

/** A term of the policy: its dates, the policies it was renewed from and to, and its entries in the order they were made. */
function Term({ term, policy, entries, referenceHeading }: { term: number; policy: WorkbenchAppPolicyResponse; entries: WorkbenchAppPolicyQuote[]; referenceHeading: string }) {
  const form = useAppStore((s) => s.form)
  const from = entries.find((entry) => entry.relation === "renewal" && entry.source_reference !== null && entry.source_reference !== policy.reference)?.source_reference ?? null
  const to = policy.renewed_to.filter((renewal) => entries.some((entry) => entry.option === renewal.source_option))
  const dates = datesOf(standing(entries))
  const link = (reference: string) => (
    <a key={reference} href={policyPath(reference)} onClick={(event) => followLink(event, policyPath(reference))} className="font-mono text-[11px]" style={{ color: "var(--text-accent)" }}>
      {reference}
    </a>
  )
  return (
    <section aria-label={`Term ${term}`} data-testid={`term-${term}`} className="pb-4">
      <div className="flex flex-wrap items-baseline gap-x-3 pb-1">
        <h3 className="text-[12px] font-semibold" style={{ color: "var(--text-primary)" }}>
          Term {term}
        </h3>
        {dates !== "" && <span style={MUTED}>{dates}</span>}
        {from !== null && <span style={MUTED}>Renewed from {link(from)}</span>}
        {to.length > 0 && <span className="flex flex-wrap gap-x-1.5" style={MUTED}>Renewed to {to.map(({ reference }) => link(reference))}</span>}
      </div>
      <table className="w-full min-w-[1240px] table-fixed border-collapse text-[13px]" aria-label={`Term ${term}`}>
        <colgroup>
          {WIDTHS.map((width, column) => (
            <col key={column} style={width === null ? undefined : { width }} />
          ))}
        </colgroup>
        <thead style={{ background: "var(--bg-elevated)" }}>
          <tr className="text-left text-[11px] tracking-wider uppercase" style={{ color: "var(--text-primary)" }}>
            <th className={HEAD}>Type</th>
            <th className={HEAD}>{referenceHeading}</th>
            <th className={HEAD}>{detailLabel(form, QUOTE_DETAILS.quote_option)}</th>
            <th className={HEAD}>{detailLabel(form, QUOTE_DETAILS.transaction_type)}</th>
            <th className={HEAD}>Stage</th>
            <th className={HEAD}>{detailLabel(form, QUOTE_DETAILS.effective_date)}</th>
            <th className={HEAD}>Validation</th>
            <th className={HEAD}>With</th>
            <th className={HEAD}>Saved</th>
            <th className="h-7 px-2" aria-label="Actions" />
          </tr>
        </thead>
        <tbody>
          {entries.map((entry) => (
            <Entry key={entry.option} entry={entry} policy={policy} />
          ))}
        </tbody>
      </table>
    </section>
  )
}

/** An entry's row, with what is done to it as a whole. */
function Entry({ entry, policy }: { entry: WorkbenchAppPolicyQuote; policy: WorkbenchAppPolicyResponse }) {
  const form = useAppStore((s) => s.form)
  const principal = useAppStore((s) => s.release?.principal ?? "")
  const editor = useAppStore((s) => s.release?.can_edit ?? true)
  const changesPolicies = useAppStore((s) => s.release?.previous_version ?? false)
  const addToast = useToastStore((s) => s.addToast)
  const derive = useDerive(entry)
  const page = useRequestKind()
  const { label } = entry
  const passed = entry.details[QUOTE_DETAILS.validation_passed]

  const reload = () => void usePolicyStore.getState().reload(entry.reference)
  /** `change` made of the entry as it was at `version`, while the page shows, the policy read again after it. */
  const make = <C extends QuoteChange>(change: C, version: number, fields: QuoteChangeFields<C>, failed: string, ok: (quote: WorkbenchAppQuote) => void) =>
    answer([under(page)], sendChange(change, entry, version, fields), {
      ok: ({ quote }) => {
        reload()
        ok(quote)
      },
      failed: (reason) => {
        const why = appErrorMessage(reason, { oneLine: true })
        // One that landed, its answer lost and the entry changed since, is done.
        addToast("error", writeSuperseded(reason) ? why : `${failed}: ${why}`)
        // Refused, the entry may no longer stand as the page shows it.
        if (apiErrorStatus(reason) !== null) reload()
      },
    })
  const archive = () =>
    make("archive", entry.version, {}, `Could not archive ${label}`, ({ version }) => addToast("success", `Archived ${label}`, { label: "Undo", run: () => void restore(version) }))
  const restore = (version = entry.version) => make("restore", version, {}, `Could not restore ${label}`, () => addToast("success", `Restored ${label}`))
  /** Ask whether to make `change` of the entry, here, and make it. */
  const ask = async (change: AskedChange) => {
    const { question, done, failed } = changeAsked(change, entry)
    const kept = change === "final" || change === "action" || change === "declined" ? openDraftKey({ quote: entry }) : null
    // What was typed on its page and never saved is no part of it.
    const unsaved = kept !== null && readDraft(kept) !== null
    const fields = await askChange(unsaved ? { ...question, text: `${question.text} Your unsaved changes to it are left out.` } : question)
    if (fields !== null) await make(change, entry.version, fields, failed, () => addToast("success", done))
  }
  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(`${window.location.origin}${quotePath(entry.reference, entry.option)}`)
      addToast("success", `Link to ${label} copied`)
    } catch {
      addToast("error", "This browser would not copy the link")
    }
  }
  const archiveWhy = archiveBlock(entry)
  const stale = outOfDate(entry)
  const release = useAppStore((s) => s.release?.id)
  /** `step`, done by `run`: off for the entry's stage, as archived, or for the step's own `rule`. */
  const step = (name: EntryStep, run: () => void, rule: string | null, title: string) => {
    const why = stageBlock(entry, name) ?? (entry.archived ? "Restore it first" : rule)
    return { run, disabled: why !== null, title: why ?? title }
  }
  /** A change of the policy made from the entry, off where the release prices none. */
  const ofPolicy = (relation: PolicyChange, title: string, unpriced: string) => ({ ...derive(relation, title), ...(changesPolicies ? {} : { disabled: true, title: unpriced }) })
  const undoWhy = undoBlock(entry) ?? restingBlock(entry, policy)
  // The same list for every entry, what it does not take off and saying why; one who may only read quotes has no menu.
  const items: MenuItem[] = [
    { label: "Mark final", icon: BadgeCheck, ...step("final", () => void ask("final"), savedBlock(entry, release), "Pin the quote as the final quotation") },
    { label: "Bind", icon: Lock, ...step("bind", () => void ask("bind"), bindBlock(form, entry), "Make this the bound quote of its term") },
    { label: "Mark not taken up", icon: UserX, ...step("not_taken_up", () => void ask("not_taken_up"), null, "The client did not take what was offered") },
    { label: "Mark declined", icon: CircleX, ...step("declined", () => void ask("declined"), null, "The insurer will not offer this risk") },
    { label: "Action", icon: CheckCheck, ...step("action", () => void ask("action"), stale ?? savedBlock(entry, release), "Make this what the policy holds") },
    {
      label: "Amend",
      icon: PenLine,
      ...(takesEndorsement(entry)
        ? // Its new wording is typed on its sheets.
          step("amend", () => void editQuote(entry, true), endorseBlock(entry), "Change its wording at its agreed price")
        : step("amend", () => void ask("amend"), null, "Take it back to draft, giving a reason")),
    },
    { label: "MTA", icon: FilePenLine, ...ofPolicy("mta", "A mid-term adjustment of this policy", "This app does not price MTAs") },
    { label: "Cancel policy", icon: CalendarX2, ...ofPolicy("cancellation", "A cancellation of this policy", "This app does not price cancellations") },
    { label: "Renew", icon: RefreshCcw, ...derive("renewal", "A new quote renewing this one, from its values") },
    { label: "Create alternative", icon: GitBranchPlus, ...derive("alternative", `A new option under this ${referenceWords(form)}, from this quote's values`) },
    { label: "Undo bind", icon: Undo2, ...step("undo bind", () => void ask("undo"), undoWhy, "Take it back to final, giving a reason") },
    { label: "Undo action", icon: Undo2, ...step("undo action", () => void ask("undo"), undoWhy, "Take it back to quote, giving a reason") },
  ]
  const mark = (Icon: LucideIcon, said: string, color: string) => <Icon size={14} role="img" aria-label={said} style={{ color }} />
  return (
    <tr data-testid={`entry-${label}`} className={ROW} style={{ borderBottom: "1px solid var(--border-subtle)" }}>
      <td className="px-2 font-medium whitespace-nowrap" style={{ color: "var(--text-primary)" }}>
        {entryName(entry)}
        {entry.endorsements > 0 && (
          <span className="font-normal" style={MUTED}>
            {" · "}
            {entry.endorsements === 1 ? "1 amendment" : `${entry.endorsements} amendments`}
          </span>
        )}
      </td>
      <td className="truncate px-2 font-mono" style={{ color: "var(--text-accent)" }} title={label}>
        {entry.reference}
      </td>
      <td className="px-2 font-mono" style={{ color: "var(--text-accent)" }}>
        {entry.option}
      </td>
      <td className="px-2 whitespace-nowrap" style={MUTED}>
        {entry.kind === "new" ? "Quote" : CHANGE_LABEL[entry.kind]}
      </td>
      <td className="px-2">
        <span className="inline-flex items-center gap-1.5">
          <StageChip stage={entry.stage} />
          {entry.archived && <StageChip stage="archived" />}
          {stale !== null && (
            <span className="text-[11px]" style={{ color: "var(--warning)" }}>
              {stale}
            </span>
          )}
        </span>
      </td>
      <td className="px-2 whitespace-nowrap" style={MUTED}>
        {day(startOf(entry))}
      </td>
      <td className="px-2">
        {/* A quote saved before the store held the column says neither. */}
        {passed === true && mark(Check, "Validation passed", "var(--success)")}
        {passed === false && mark(X, "Validation failed", "var(--danger)")}
      </td>
      <td className="truncate px-2" style={MUTED} title={entry.assignee}>
        {entry.assignee === principal ? "You" : entry.assignee}
      </td>
      <td className="px-2 whitespace-nowrap" style={MUTED} title={`${fullTime(entry.saved_at)} by ${entry.saved_by}`}>
        {relativeTime(new Date(entry.saved_at))}
      </td>
      <td className="px-2">
        <span className="flex items-center justify-end gap-1.5">
          <button type="button" className={ROW_ICON_BUTTON} onClick={() => void copyLink()} title="Copy link" aria-label={`Copy link to ${label}`}>
            <Link2 size={14} aria-hidden="true" />
          </button>
          {editor && (
            <button
              type="button"
              className={ROW_ICON_BUTTON}
              onClick={() => void (entry.archived ? restore() : archive())}
              disabled={archiveWhy !== null}
              title={entry.archived ? "Restore" : archiveWhy === null ? "Archive" : `Archive: ${archiveWhy}`}
              aria-label={`${entry.archived ? "Restore" : "Archive"} ${label}`}
            >
              {entry.archived ? <ArchiveRestore size={14} aria-hidden="true" /> : <Archive size={14} aria-hidden="true" />}
            </button>
          )}
          <button type="button" className={ROW_BUTTON} onClick={() => void navigate(quotePath(entry.reference, entry.option))} title={`Read ${label}, changing nothing`} aria-label={`Read ${label}`}>
            Read
          </button>
          {editor && (
            <button type="button" className={ROW_FILL_BUTTON} style={FILL_STYLE} onClick={() => void editQuote(entry)} title={`Edit ${label}, held as yours while you do`} aria-label={`Edit ${label}`}>
              Edit
            </button>
          )}
          {editor && <Menu label={`Actions for ${label}`} text="Actions" icon={ChevronDown} items={items} testId={`quote-actions-${label}`} />}
        </span>
      </td>
    </tr>
  )
}
