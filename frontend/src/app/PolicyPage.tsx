/**
 * The policy's page (specs/workbench): everything under one reference. Its head says who it is
 * for and where it stands; beneath, a table for each term, newest first, under its dates, of its
 * entries, an option a row for every step of its life with the premium at it and a change one row
 * alone. The last is the entry as it stands, with Copy link and Read and, for one who may change quotes, Archive, Edit and
 * Actions, a menu of what is done to the entry, each off saying why while the entry does not take
 * it (`quoteActions`). What is archived is on a screen of its own, opened from the head.
 */
import { Archive, ArrowLeft, BadgeCheck, CalendarX2, CheckCheck, ChevronDown, CircleX, FilePenLine, GitBranchPlus, Link2, Lock, LockOpen, PenLine, RefreshCcw, RotateCw, Undo2, UserX } from "lucide-react"
import { type ReactNode, useEffect, useState } from "react"
import type { QuoteChange, QuoteChangeFields } from "../api/app"
import { apiErrorStatus } from "../api/errors"
import type { FormSpec, WorkbenchAppPolicyQuote, WorkbenchAppPolicyResponse, WorkbenchAppPolicyStep, WorkbenchAppQuote } from "../api/types"
import { useRequestKind } from "../hooks/useRequestKind"
import useQuestionStore from "../stores/useQuestionStore"
import useToastStore from "../stores/useToastStore"
import { answer, requestKind, under } from "../utils/answers"
import { columnOf, valueText } from "../utils/changeWords"
import { dayText } from "../utils/isoDate"
import { ENTRY_DETAILS, fromInception, QUOTE_DETAILS, type QuoteDetailName, TRANSACTION_NAME } from "../utils/quoteIdentity"
import { relativeTime } from "../utils/relativeTime"
import { FULL_TERM_PREMIUM, PREMIUM_CHARGED } from "../utils/transactionDetails"
import { readableName } from "../utils/workbenchForm"
import AppHeader from "./AppHeader"
import { archiveBlock, bindBlock, CHANGE_LABEL, amendBlock, isClosed, madeBlock, outOfDate, quoteKind, restingBlock, restoreBlock, savedBlock, stageBlock, undoBlock, type EntryStep, type Relation } from "./quoteActions"
import { askChange, changeAsked, sendChange, type AskedChange } from "./quoteChanges"
import { appErrorMessage, detailLabel, fullTime, QUOTES_RECHECK_MS, readDraft, referenceLabel, referenceWords, writeSuperseded } from "./quoteValues"
import { followLink, listPath, navigate, policyPath, quotePath } from "./route"
import { ArchiveRowButton, BUTTON, FILL_STYLE, FROM_INCEPTION, Menu, PolicyStatusChip, ROW, ROW_BUTTON, ROW_FILL_BUTTON, ROW_ICON_BUTTON, StageChip, type MenuItem } from "./ui"
import useAppStore from "./useAppStore"
import useNewQuoteStore from "./useNewQuoteStore"
import { editQuote, openDraftKey } from "./useOpenQuoteStore"
import usePolicyStore from "./usePolicyStore"

const MUTED = { color: "var(--text-secondary)" }

/** The day an entry takes effect on: a change's own, an option's inception. */
const startOf = (entry: WorkbenchAppPolicyQuote): unknown => entry.details[quoteKind(entry) === "quote" ? QUOTE_DETAILS.inception_date : ENTRY_DETAILS.effective_date]

/** The border round the version its term stands at. */
const CURRENT = { outline: "2px solid var(--accent)", outlineOffset: -2 }
const day = (value: unknown): string => (typeof value === "string" && value !== "" ? dayText(value) : "—")

/** What `entries` of one term stand at: its current version, or, that not among them, the one saved last, one still open before any closed. */
const standing = (entries: readonly WorkbenchAppPolicyQuote[]): WorkbenchAppPolicyQuote =>
  entries.find((entry) => entry.option === entry.current_option) ??
  entries.reduce((last, entry) => ((isClosed(entry.stage) === isClosed(last.stage) ? entry.saved_at >= last.saved_at : isClosed(last.stage)) ? entry : last))

/** The entry that stands for the whole of its policy, as the Quotes page lists it. */
const leadingOf = ({ entries, leads }: WorkbenchAppPolicyResponse): WorkbenchAppPolicyQuote => entries.find((entry) => entry.option === leads) ?? entries[0]

/** Who `entry` is for, else what its quote is called. */
const titleOf = ({ details }: WorkbenchAppPolicyQuote): string => String(details[QUOTE_DETAILS.insured] || details[QUOTE_DETAILS.quote_name] || "")

/** How many checks an entry saved as failing them fails; none where the form running has changed so that it would pass, saved again. */
const failsText = (failing: number | null): string => (failing ? `${failing} ${failing === 1 ? "Fail" : "Fails"}` : "Fail")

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

  // A question asked about an entry of the policy the page has left is nobody's now.
  useEffect(() => () => useQuestionStore.getState().answer(null), [reference])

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
          <PolicyShown key={policy.reference} policy={policy} />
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
  const leading = leadingOf(policy)
  const terms = [...new Set(entries.map((entry) => entry.term))].sort((a, b) => b - a)
  const held = (...names: QuoteDetailName[]): [string, string][] =>
    names.flatMap((name): [string, string][] => (leading.details[name] ? [[detailLabel(form, name), String(leading.details[name])]] : []))
  const [parties, named] = [held(QUOTE_DETAILS.insured, QUOTE_DETAILS.broker), held(QUOTE_DETAILS.quote_name)]
  const put = entries.filter((entry) => entry.archived)
  // Null until it is chosen: the archive where there is nothing else to show.
  const [chosen, setChosen] = useState<boolean | null>(null)
  if (chosen !== null && put.length === 0) setChosen(null)
  const archive = put.length > 0 && (chosen ?? put.length === entries.length)
  const shown = entries.filter((entry) => entry.archived === archive)
  return (
    <>
      <header className="flex flex-wrap items-start gap-x-6 gap-y-2 pb-3" data-testid="policy-head">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex items-center gap-2">
            <h2 className="flex flex-wrap items-baseline gap-x-2 font-semibold wrap-anywhere">
              <span className="text-[15px]" style={{ color: "var(--text-primary)" }}>
                {referenceLabel(form)}
              </span>{" "}
              <span className="font-mono text-[20px]" style={{ color: "var(--text-accent)" }}>
                {policy.reference}
              </span>
            </h2>
            <PolicyStatusChip policy={policy} />
          </div>
          <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
            {/* Who the policy is for, else what its quote is called. */}
            {(parties.length > 0 ? parties : named).map(([label, value]) => (
              <span key={label} className="wrap-anywhere">
                <span className="text-[13px]" style={MUTED}>
                  {label}
                </span>{" "}
                <span className="text-[16px] font-semibold" style={{ color: "var(--text-primary)" }}>
                  {value}
                </span>
              </span>
            ))}
          </div>
        </div>
        <button type="button" className={`${ROW_BUTTON} ml-auto gap-1.5`} onClick={() => setChosen(!archive)} disabled={put.length === 0} title={put.length === 0 ? "Nothing here is archived" : undefined} data-testid="policy-archive">
          {archive ? <ArrowLeft size={14} aria-hidden="true" /> : <Archive size={14} aria-hidden="true" />}
          {archive ? "Back" : `Archive (${put.length})`}
        </button>
      </header>
      {archive && (
        <h3 className="pb-2 text-[13px] font-semibold" style={{ color: "var(--text-primary)" }}>
          Archive
        </h3>
      )}
      {shown.length === 0 && <p style={MUTED}>Everything here is archived.</p>}
      {terms.map((term) => (
        <Term key={term} term={term} policy={policy} entries={shown.filter((entry) => entry.term === term)} />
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

/** A column's title, wrapped in its fixed width: the form names the option, the dates and the amounts, at any length. */
const HEAD = "h-7 px-2 py-1 font-semibold wrap-anywhere"
/** The columns' widths, the same for every term, so that one term reads beneath another; the stage's takes what is left. */
const WIDTHS = [64, 104, null, 90, 98, 98, 98, 86, 76, 130, 278] as const
const amountColumn = (form: FormSpec | null, name: string) => (form === null ? null : columnOf(form, TRANSACTION_NAME, name))

/** A term of the policy as its `entries` on the screen are of it: its dates, the policies they were renewed from and to, and each, in the order they were made; nothing while there are none. */
function Term({ term, policy, entries }: { term: number; policy: WorkbenchAppPolicyResponse; entries: WorkbenchAppPolicyQuote[] }) {
  const form = useAppStore((s) => s.form)
  if (entries.length === 0) return null
  const from = [...new Set(entries.flatMap(({ renewed_from_reference: of }) => (of === null || of === policy.reference ? [] : [of])))]
  const to = policy.renewed_to.filter((renewal) => entries.some((entry) => entry.option === renewal.source_option)).map((renewal) => renewal.reference)
  const stands = standing(entries)
  const dates = datesOf(stands)
  const renewals = (said: string, references: string[]) =>
    references.length > 0 && (
      <span className="flex flex-wrap gap-x-1.5" style={MUTED}>
        {said}{" "}
        {references.map((reference) => (
          <a key={reference} href={policyPath(reference)} onClick={(event) => followLink(event, policyPath(reference))} className="font-mono text-[11px]" style={{ color: "var(--text-accent)" }}>
            {reference}
          </a>
        ))}
      </span>
    )
  return (
    <section aria-label={`Term ${term}`} data-testid={`term-${term}`} className="pb-4">
      <div className="flex flex-wrap items-baseline gap-x-3 pb-1">
        <h3 className="text-[12px] font-semibold" style={{ color: "var(--text-primary)" }}>
          Term {term}
        </h3>
        {dates !== "" && <span style={MUTED}>{dates}</span>}
        {stands.stage === "actioned" && fromInception(stands.details) && <span style={MUTED}>{FROM_INCEPTION}</span>}
        {renewals("Renewed from", from)}
        {renewals("Renewed to", to)}
      </div>
      <table className="w-full min-w-[1232px] table-fixed border-collapse text-[13px]" aria-label={`Term ${term}`}>
        <colgroup>
          {WIDTHS.map((width, column) => (
            <col key={column} style={width === null ? undefined : { width }} />
          ))}
        </colgroup>
        <thead style={{ background: "var(--bg-elevated)" }}>
          <tr className="text-left text-[11px] tracking-wider uppercase" style={{ color: "var(--text-primary)" }}>
            <th className={HEAD}>{detailLabel(form, QUOTE_DETAILS.quote_option)}</th>
            <th className={HEAD}>{detailLabel(form, ENTRY_DETAILS.transaction_type)}</th>
            <th className={HEAD}>Stage</th>
            <th className={HEAD}>{detailLabel(form, ENTRY_DETAILS.effective_date)}</th>
            {[FULL_TERM_PREMIUM, PREMIUM_CHARGED].map((name) => (
              <th key={name} className={`${HEAD} text-right`}>
                {amountColumn(form, name)?.label || readableName(name)}
              </th>
            ))}
            <th className={`${HEAD} text-right`}>Total charged</th>
            <th className={HEAD}>Validation</th>
            <th className={HEAD}>With</th>
            <th className={HEAD}>When</th>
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

/** What was done to `entry` at `step`, where the stage that left it at does not say, and the reason given. */
function doneText({ kind }: WorkbenchAppPolicyQuote, { action, reason }: WorkbenchAppPolicyStep): string {
  const done = action === "undone" ? `${kind === "quote" ? "Bind" : "Action"} undone` : action === "reopened" ? "Reopened" : action === "amended" ? "Amended" : ""
  return [done, reason].filter(Boolean).join(": ")
}

/** What `entry` is, in a cell with `children` beneath. */
const KindCell = ({ entry, children }: { entry: WorkbenchAppPolicyQuote; children?: ReactNode }) => (
  <td className="px-2 whitespace-nowrap">
    {entry.kind === "quote" ? "Quote" : CHANGE_LABEL[entry.kind]}
    {children}
  </td>
)

/** The stage `entry` was at from `step`, faint once it is `past`, with `children` beside it and what was done beneath. */
function StageCell({ entry, step, past, children }: { entry: WorkbenchAppPolicyQuote; step: WorkbenchAppPolicyStep; past?: boolean; children?: ReactNode }) {
  const done = doneText(entry, step)
  return (
    <td className="px-2 py-1">
      <span className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
        <span className={past ? "opacity-60" : undefined}>
          <StageChip stage={step.stage} />
        </span>
        {children}
        {done !== "" && (
          <span className="line-clamp-2 text-[11px]" style={MUTED} title={done}>
            {done}
          </span>
        )}
      </span>
    </td>
  )
}

/** The premiums at `step` of `entry`, as the form shows its amounts: the policy's for the full term, with what it differs by beneath unless that is nothing; what `entry` charges itself, a change's with its sign; and what is charged in all with it. */
function PremiumCells({ entry, step }: { entry: WorkbenchAppPolicyQuote; step: WorkbenchAppPolicyStep }) {
  const form = useAppStore((s) => s.form)
  const text = (amount: number) => valueText(amountColumn(form, FULL_TERM_PREMIUM), amount)
  const signed = (amount: number) => (amount > 0 ? `+${text(amount)}` : text(amount))
  const { full_term_premium: fullTerm, full_term_difference: by, premium_charged: total, charged_difference: own } = step
  const cell = "px-2 text-right whitespace-nowrap tabular-nums"
  return (
    <>
      <td className={cell}>
        {fullTerm !== null && text(fullTerm)}
        {by !== null && by !== 0 && (
          <div className="text-[11px]" style={MUTED}>
            {signed(by)}
          </div>
        )}
      </td>
      <td className={cell}>{entry.kind === "quote" ? total !== null && text(total) : own !== null && signed(own)}</td>
      <td className={cell}>{total !== null && text(total)}</td>
    </>
  )
}

/** The date and time `step` was done, and by whom. */
function WhenCell({ step }: { step: WorkbenchAppPolicyStep }) {
  const principal = useAppStore((s) => s.release?.principal ?? "")
  return (
    <td className="px-2" style={MUTED} title={`${relativeTime(new Date(step.at))} by ${step.by}`}>
      <div className="text-balance">{fullTime(step.at)}</div>
      <div className="truncate text-[11px]">{step.by === principal ? "You" : step.by}</div>
    </td>
  )
}

/** An Undo pressed on what said an entry was archived, which outlives the page it was archived on, so what came of it is said there too. */
const undone = requestKind()

/** An entry's rows: one for each step an option has moved on from, and the entry as it stands, with what is done to it as a whole. */
function Entry({ entry, policy }: { entry: WorkbenchAppPolicyQuote; policy: WorkbenchAppPolicyResponse }) {
  const form = useAppStore((s) => s.form)
  const principal = useAppStore((s) => s.release?.principal ?? "")
  const editor = useAppStore((s) => s.release?.can_edit ?? true)
  const addToast = useToastStore((s) => s.addToast)
  const derive = useDerive(entry)
  const page = useRequestKind()
  const { label } = entry
  const passed = entry.details[QUOTE_DETAILS.validation_passed]

  const reload = () => void usePolicyStore.getState().reload(entry.reference)
  /** `change` made of the entry as it was at `version`, its answer taken for the `life` given, while the page shows unless said, the policy read again after it. */
  const make = <C extends QuoteChange>(change: C, version: number, fields: QuoteChangeFields<C>, failed: string, ok: (quote: WorkbenchAppQuote) => void, life = page) =>
    answer([under(life)], sendChange(change, entry, version, fields), {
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
    make("archive", entry.version, {}, `Could not archive ${label}`, ({ version }) => addToast("success", `Archived ${label}`, { label: "Undo", run: () => void restore(version, undone) }))
  const restore = (version = entry.version, life = page) => make("restore", version, {}, `Could not restore ${label}`, () => addToast("success", `Restored ${label}`), life)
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
  const archiveWhy = entry.archived ? restoreBlock(entry, policy.entries) : archiveBlock(entry)
  const putBack = entry.archived ? "Restore" : "Archive"
  const stale = outOfDate(entry)
  const release = useAppStore((s) => s.release?.id)
  /** `step`, done by `run`: off for the entry's stage, as archived, or for the step's own `rule`. */
  const step = (name: EntryStep, run: () => void, rule: string | null, title: string) => {
    const why = stageBlock(entry, name) ?? (entry.archived ? "Restore it first" : rule)
    return { run, disabled: why !== null, title: why ?? title }
  }
  const undoWhy = undoBlock(entry) ?? restingBlock(entry, policy)
  // The same list for every entry, what it does not take off and saying why; one who may only read quotes has no menu.
  const items: MenuItem[] = [
    { label: "Mark final", icon: BadgeCheck, ...step("final", () => void ask("final"), savedBlock(entry, release), "Pin the quote as the final quotation") },
    { label: "Bind", icon: Lock, ...step("bind", () => void ask("bind"), bindBlock(form, entry), "Make this the bound quote of its term") },
    { label: "Mark not taken up", icon: UserX, ...step("not_taken_up", () => void ask("not_taken_up"), null, "The insured did not take what was offered") },
    { label: "Mark declined", icon: CircleX, ...step("declined", () => void ask("declined"), null, "The insurer will not offer this risk") },
    { label: "Reopen", icon: LockOpen, ...step("reopen", () => void ask("reopen"), null, "Take it back to draft, giving a reason") },
    { label: "Action", icon: CheckCheck, ...step("action", () => void ask("action"), stale ?? savedBlock(entry, release), "Make this what the policy holds") },
    // Its new details are typed on its sheets.
    { label: "Amend", icon: PenLine, ...step("amend", () => void editQuote(entry, true), amendBlock(form, entry), "Change it, priced again as you type") },
    { label: "MTA", icon: FilePenLine, ...derive("mta", "A mid-term adjustment of this policy") },
    { label: "Cancel policy", icon: CalendarX2, ...derive("cancellation", "A cancellation of this policy") },
    { label: "Renew", icon: RefreshCcw, ...derive("renewal", "A new quote renewing this one, from its values") },
    { label: "Create alternative", icon: GitBranchPlus, ...derive("alternative", `A new option under this ${referenceWords(form)}, from this quote's values`) },
    { label: "Undo bind", icon: Undo2, ...step("undo bind", () => void ask("undo"), undoWhy, "Take it back to final, giving a reason") },
    { label: "Undo action", icon: Undo2, ...step("undo action", () => void ask("undo"), undoWhy, "Take it back to quote, giving a reason") },
  ]
  const now = entry.steps[entry.steps.length - 1]
  // A change goes from Quote to Actioned alone, so it is one row, as it stands.
  const past = quoteKind(entry) === "quote" ? entry.steps.slice(0, -1) : []
  const current = entry.option === entry.current_option
  // One that had the reference before can be for another insured than the head names.
  const title = titleOf(entry)
  const other = entry.archived && title !== titleOf(leadingOf(policy)) ? title : ""
  return (
    <>
      {past.map((was, place) => (
        <tr key={place} data-testid={`step-${label}`} className={ROW} style={MUTED}>
          <td className="px-2 font-mono">{entry.option}</td>
          <KindCell entry={entry} />
          <StageCell entry={entry} step={was} past />
          <td />
          <PremiumCells entry={entry} step={was} />
          <td colSpan={2} />
          <WhenCell step={was} />
          <td />
        </tr>
      ))}
      <tr data-testid={`entry-${label}`} className={ROW} aria-current={current ? "true" : undefined} style={{ color: "var(--text-primary)", borderBottom: "1px solid var(--border-subtle)", ...(current ? CURRENT : {}) }}>
        <td className="px-2 font-mono" style={{ color: "var(--text-accent)" }} title={label}>
          {entry.option}
        </td>
        <KindCell entry={entry}>
          {other !== "" && (
            <div className="truncate text-[11px]" style={MUTED} title={other}>
              {other}
            </div>
          )}
        </KindCell>
        <StageCell entry={entry} step={now}>
          {entry.archived && <StageChip stage="archived" />}
          {stale !== null && (
            <span className="text-[11px]" style={{ color: "var(--warning)" }}>
              {stale}
            </span>
          )}
        </StageCell>
        <td className="px-2 whitespace-nowrap" style={MUTED}>
          {day(startOf(entry))}
        </td>
        <PremiumCells entry={entry} step={now} />
        <td className="px-2">
          {/* A quote saved before the store held the column says neither. */}
          {passed === true && <span style={{ color: "var(--success)" }}>Pass</span>}
          {passed === false && <span style={{ color: "var(--danger-text)" }}>{failsText(entry.failing)}</span>}
        </td>
        <td className="truncate px-2" style={MUTED} title={entry.assignee}>
          {entry.assignee === principal ? "You" : entry.assignee}
        </td>
        <WhenCell step={now} />
        <td className="px-2">
          <span className="flex items-center justify-end gap-1.5">
            <button type="button" className={ROW_ICON_BUTTON} onClick={() => void copyLink()} title="Copy link" aria-label={`Copy link to ${label}`}>
              <Link2 size={14} aria-hidden="true" />
            </button>
            {editor && (
              <ArchiveRowButton
                of={label}
                restores={entry.archived}
                title={archiveWhy === null ? putBack : `${putBack}: ${archiveWhy}`}
                disabled={archiveWhy !== null}
                onPress={() => void (entry.archived ? restore() : archive())}
              />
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
    </>
  )
}
