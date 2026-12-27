/**
 * The Quotes page (specs/workbench): where the underwriter app opens. On the left, what its one
 * list is filtered by, each on or off with its count of references: the statuses and Archived,
 * and My work; above the list the search, an assignee, the order
 * and New quote, which opens the New quote window over the list as it is; the list itself a table
 * at Haute's density, a page at a time, each reference once, by its leading entry, with where it
 * stands and what is in progress under it, Archive, for one at Draft, and Open, which opens its
 * policy's page. What the list shows is in the page's address.
 */
import { Archive, Ban, BadgeCheck, CircleDashed, CircleX, FileText, Lock, Plus, RotateCw, Search, UserRound, UserX, type LucideIcon } from "lucide-react"
import { useEffect, useRef, useState, type MouseEvent } from "react"
import { archiveAppPolicy, restoreAppPolicy, type PoliciesQuery, type PolicyFilter } from "../api/app"
import type { FormSpec, WorkbenchAppPolicyEntries, WorkbenchAppPolicyRow } from "../api/types"
import { QUOTE_DETAILS } from "../utils/workbenchForm"
import { inModalDialog, isFormControl } from "../hooks/keyboardTargets"
import { useRequestKind } from "../hooks/useRequestKind"
import useToastStore from "../stores/useToastStore"
import { answer, requestKind, under, type RequestKind } from "../utils/answers"
import { relativeTime } from "../utils/relativeTime"
import { archiveAllBlock, entryName } from "./quoteActions"
import { appErrorMessage, detailLabel, fullTime, listColumns, listValue, QUOTES_RECHECK_MS, referenceLabel, referenceWords, STATUS_LABEL } from "./quoteValues"
import { FILTERS, navigate, newQuotePath, policyPath, quotesPath, quotesQueryOf, SHOWN } from "./route"
import { ArchiveRowButton, BUTTON, Collapsible, FILL_BUTTON, FILL_STYLE, ICON_BUTTON, PolicyStatusChip, ROW, ROW_FILL_BUTTON } from "./ui"
import useAppStore from "./useAppStore"
import useNewQuoteStore from "./useNewQuoteStore"
import useQuoteListStore from "./useQuoteListStore"

const FILTER_LABEL: Record<PolicyFilter, string> = { ...STATUS_LABEL, archived: "Archived" }
const FILTER_ICON: Record<PolicyFilter, LucideIcon> = { draft: CircleDashed, final: BadgeCheck, bound: Lock, cancelled: Ban, declined: CircleX, not_taken_up: UserX, archived: Archive }
/** The orders: by when saved, by the quote's reference, or by the insured. */
const SORTS: ReadonlyArray<PoliciesQuery["sort"]> = ["saved", "reference", "insured"]
/** An order's name: the quote_details column it is by, as the release's form names it, the reference among them, or when saved. */
const sortLabel = (sort: PoliciesQuery["sort"], form: FormSpec | null): string =>
  sort === "saved" ? "Newest saved" : sort === "reference" ? referenceLabel(form) : detailLabel(form, QUOTE_DETAILS.insured)
const SELECT = "focus-ring rounded-md px-1.5 py-1 text-xs"
const SELECT_STYLE = { border: "1px solid var(--border)", color: "var(--text-primary)" }

/** New quote's link: the window over the list; a press with a modifier opens its address as the browser would. */
function openNewQuote(event: MouseEvent): void {
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  useNewQuoteStore.getState().openNew()
}

/** An Undo pressed on what said a reference was archived, which outlives the page it was archived on, so what came of it is said there too. */
const undone = requestKind()

/** Archive a reference from its row, everything under it, with Undo on what says it is done: under the `page`'s life, as the row leaves the list. */
function ArchivePolicy({ policy, page }: { policy: WorkbenchAppPolicyRow; page: RequestKind }) {
  const { reference, version } = policy
  const addToast = useToastStore((s) => s.addToast)
  const [working, setWorking] = useState(false)
  const send = (request: Promise<WorkbenchAppPolicyEntries>, done: (entries: WorkbenchAppPolicyEntries) => void, failed: string, life = page) =>
    answer([under(life)], request, {
      ok: (entries) => {
        done(entries)
        void useQuoteListStore.getState().reload()
      },
      failed: (error) => {
        addToast("error", `${failed}: ${appErrorMessage(error, { oneLine: true })}`)
        void useQuoteListStore.getState().reload()
      },
    }, { pending: setWorking })
  const restore = (archived: WorkbenchAppPolicyEntries) => void send(restoreAppPolicy(reference, archived), () => addToast("success", `Restored ${reference}`), `Could not restore ${reference}`, undone)
  const archive = () => void send(archiveAppPolicy(reference, version), (archived) => addToast("success", `Archived ${reference}`, { label: "Undo", run: () => restore(archived) }), `Could not archive ${reference}`)
  const why = archiveAllBlock(policy)
  return <ArchiveRowButton of={reference} title={why ?? "Archive"} disabled={why !== null || working} onPress={archive} />
}

/** A filter in the rail, highlighted while it is on: its icon, name and how many references it holds. */
function Filter({ icon: Icon, label, count, on, onToggle, testId }: { icon: LucideIcon; label: string; count: number | undefined; on: boolean; onToggle: () => void; testId: string }) {
  return (
    <button
      type="button"
      data-testid={testId}
      aria-pressed={on}
      onClick={onToggle}
      className="focus-ring flex h-7 w-full items-center gap-2 rounded-md px-2 text-left text-xs transition-colors hover:bg-[var(--bg-hover)]"
      style={{ color: on ? "var(--text-accent)" : "var(--text-primary)", background: on ? "var(--accent-soft)" : undefined }}
    >
      <Icon size={13} aria-hidden="true" style={{ color: on ? "var(--text-accent)" : "var(--text-secondary)" }} />
      <span className="flex-1 truncate">{label}</span>
      <span className="tabular-nums text-[11px]" style={{ color: "var(--text-muted)" }}>
        {count ?? ""}
      </span>
    </button>
  )
}

export default function QuotesPage({ query }: { query: PoliciesQuery }) {
  const form = useAppStore((s) => s.form)
  const release = useAppStore((s) => s.release)
  const people = useAppStore((s) => s.people)
  const loadPeople = useAppStore((s) => s.loadPeople)
  const policies = useQuoteListStore((s) => s.policies)
  const counts = useQuoteListStore((s) => s.counts)
  const status = useQuoteListStore((s) => s.status)
  const error = useQuoteListStore((s) => s.error)
  const storeRefused = useQuoteListStore((s) => s.storeRefused)
  const refusals = useQuoteListStore((s) => s.refusals)
  const next = useQuoteListStore((s) => s.next)
  const loadingMore = useQuoteListStore((s) => s.loadingMore)
  const load = useQuoteListStore((s) => s.load)
  const more = useQuoteListStore((s) => s.more)
  const [typed, setTyped] = useState(query.search)
  const searchBox = useRef<HTMLInputElement>(null)
  const page = useRequestKind()
  const columns = listColumns(form)
  const principal = release?.principal ?? ""
  // One who may only read quotes is offered nothing that changes them.
  const editor = release?.can_edit ?? true
  const go = (change: Partial<PoliciesQuery>, options: { replace?: boolean } = {}) => {
    void navigate(quotesPath({ ...query, ...change }), options)
  }

  // The list follows the address; the query is read anew each render, so its address is the key.
  const address = quotesPath(query)
  useEffect(() => {
    void load(quotesQueryOf(address.slice(address.indexOf("?") + 1)), true)
  }, [load, address])

  // A list the quote store refused is asked for again on the store's own bound, so tables
  // put right in SQL list the quotes with no reload; each answer that refuses it again
  // arms the next (`refusals`), the same refusal as the last among them.
  useEffect(() => {
    if (status !== "error" || !storeRefused) return
    const timer = window.setTimeout(() => void useQuoteListStore.getState().reload(), QUOTES_RECHECK_MS)
    return () => window.clearTimeout(timer)
  }, [status, storeRefused, refusals])

  // A search reached from the address, by Back or a link, replaces what was typed.
  const [searched, setSearched] = useState(query.search)
  if (query.search !== searched) {
    setSearched(query.search)
    setTyped(query.search)
  }

  useEffect(() => {
    void loadPeople()
  }, [loadPeople])

  // The search typed reaches the address, and so the list, after a pause.
  useEffect(() => {
    if (typed === query.search) return
    const timer = window.setTimeout(() => go({ search: typed }, { replace: true }), 250)
    return () => window.clearTimeout(timer)
  })

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // A key pressed in a window over the page, New quote's among them, is the window's, and
      // one in a control is the control's: a select's type-ahead takes its letters.
      if (event.defaultPrevented || inModalDialog(event.target) || isFormControl(event.target) || event.ctrlKey || event.metaKey || event.altKey) return
      if (event.key === "/") {
        event.preventDefault()
        searchBox.current?.focus()
      } else if ((event.key === "n" || event.key === "N") && editor) {
        event.preventDefault()
        useNewQuoteStore.getState().openNew()
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [editor])

  const { statuses, assignee } = query
  const toggled = (filter: PolicyFilter) => FILTERS.filter((each) => (each === filter ? !statuses.includes(each) : statuses.includes(each)))
  const mine = principal !== "" && assignee === principal
  const narrowed = query.search !== "" || assignee !== null
  // What the search and assignee find at a filter that is off.
  const hidden = FILTERS.some((each) => !statuses.includes(each) && (counts[each] ?? 0) > 0)
  // One the address names is offered though the app knows no quote of theirs.
  const offered = assignee === null || people.includes(assignee) ? people : [assignee, ...people]
  const span = 6 + columns.length

  return (
    <div className="flex min-h-0 flex-1" data-testid="quotes-page">
      <nav aria-label="Filters" className="flex w-[200px] shrink-0 flex-col gap-3 overflow-y-auto p-2" style={{ borderRight: "1px solid var(--chrome-border)", background: "var(--bg-panel)" }}>
        <Collapsible title="Status">
          {FILTERS.map((each) => (
            <Filter key={each} testId={`status-filter-${each}`} icon={FILTER_ICON[each]} label={FILTER_LABEL[each]} count={counts[each]} on={statuses.includes(each)} onToggle={() => go({ statuses: toggled(each) })} />
          ))}
        </Collapsible>
        {principal !== "" && (
          <Collapsible title="In progress">
            <Filter testId="filter-mine" icon={UserRound} label="My work" count={counts.mine} on={mine} onToggle={() => go({ assignee: mine ? null : principal })} />
          </Collapsible>
        )}
      </nav>

      <main className="flex min-w-0 flex-1 flex-col" aria-label="Quotes">
        <div className="flex flex-wrap items-center gap-2 px-4 py-2" style={{ borderBottom: "1px solid var(--border)" }}>
          <h2 className="text-[13px] font-semibold" style={{ color: "var(--text-primary)" }}>
            Quotes
          </h2>
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1.5 rounded-md border border-[var(--border)] px-1.5 focus-within:border-[var(--accent-ring)] focus-within:shadow-[0_0_0_2px_var(--accent-soft)]" style={{ background: "var(--bg-input)" }}>
              <Search size={12} aria-hidden="true" style={{ color: "var(--text-muted)" }} />
              <input
                ref={searchBox}
                aria-label="Search quotes"
                value={typed}
                onChange={(event) => setTyped(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") setTyped("")
                }}
                placeholder={`Search ${referenceWords(form)}, name… ( / )`}
                maxLength={200}
                className="w-56 bg-transparent py-1 text-xs outline-none"
                style={{ color: "var(--text-primary)" }}
              />
            </label>
            <select aria-label="In progress with" value={assignee ?? ""} onChange={(event) => go({ assignee: event.target.value || null })} className={SELECT} style={SELECT_STYLE}>
              <option value="">Anyone</option>
              {offered.map((person) => (
                <option key={person} value={person}>
                  {person === principal ? `${person} (you)` : person}
                </option>
              ))}
            </select>
            <select aria-label="Order" value={query.sort} onChange={(event) => go({ sort: event.target.value as PoliciesQuery["sort"] })} className={SELECT} style={SELECT_STYLE}>
              {SORTS.map((sort) => (
                <option key={sort} value={sort}>
                  {sortLabel(sort, form)}
                </option>
              ))}
            </select>
            <button type="button" className={ICON_BUTTON} onClick={() => void load(query, true)} title="Refresh the list" aria-label="Refresh the list">
              <RotateCw size={12} />
            </button>
            {editor && (
              <a href={newQuotePath()} onClick={openNewQuote} className={FILL_BUTTON} style={FILL_STYLE} title="Start a new quote (N)" data-testid="new-quote">
                <Plus size={13} aria-hidden="true" /> New quote
              </a>
            )}
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-auto">
          <table className="w-full border-collapse text-[13px]" aria-label="Quotes">
            <thead className="sticky top-0 z-10" style={{ background: "var(--bg-elevated)" }}>
              <tr className="text-left text-[11px] font-semibold tracking-wider whitespace-nowrap uppercase" style={{ color: "var(--text-secondary)" }}>
                <th className="h-7 px-3 font-semibold">{referenceLabel(form)}</th>
                <th className="h-7 px-2 font-semibold">{detailLabel(form, QUOTE_DETAILS.quote_name)}</th>
                {columns.map((column) => (
                  <th key={column.key} className="h-7 px-2 font-semibold">
                    {column.label}
                  </th>
                ))}
                <th className="h-7 w-20 px-2 font-semibold">Status</th>
                <th className="h-7 px-2 font-semibold">In progress</th>
                <th className="h-7 w-24 px-2 font-semibold">Saved</th>
                <th className="h-7 px-2" aria-label="Open" />
              </tr>
            </thead>
            <tbody>
              {status === "loading" &&
                Array.from({ length: 6 }, (_, row) => (
                  <tr key={`placeholder-${row}`} aria-hidden="true" className="h-11" style={{ borderBottom: "1px solid var(--border-subtle)" }}>
                    <td colSpan={span} className="px-3">
                      <div className="h-2.5 animate-pulse rounded" style={{ background: "var(--bg-hover)", width: `${60 + ((row * 13) % 35)}%` }} />
                    </td>
                  </tr>
                ))}
              {status === "error" && (
                <tr>
                  <td colSpan={span} className="px-3 py-6 text-center">
                    {/* A refusal naming what does not fit reads as it is written: a table to a line, its columns under it. */}
                    <span role="alert" className="inline-block whitespace-pre-wrap text-left align-top" style={{ color: "var(--danger-text)" }} data-testid="quotes-error">
                      The quotes could not be read: {error}
                    </span>{" "}
                    <button type="button" className={BUTTON} onClick={() => void load(query, true)}>
                      <RotateCw size={12} /> Retry
                    </button>
                  </td>
                </tr>
              )}
              {status === "ready" && policies.length === 0 && (
                <tr>
                  <td colSpan={span} className="px-3 py-10 text-center" style={{ color: "var(--text-secondary)" }} data-testid="quotes-empty">
                    {narrowed || hidden ? (
                      <span className="inline-flex items-center gap-2">
                        None match.
                        {hidden && (
                          <button type="button" className={BUTTON} onClick={() => go({ statuses: FILTERS })}>
                            Show every status
                          </button>
                        )}
                        {narrowed && (
                          <button type="button" className={BUTTON} onClick={() => { setTyped(""); go({ search: "", statuses: SHOWN, assignee: null }) }}>
                            Clear search
                          </button>
                        )}
                      </span>
                    ) : (
                      <>
                        No quotes yet.{" "}
                        {editor && (
                          <a href={newQuotePath()} onClick={openNewQuote} className={BUTTON}>
                            <Plus size={12} /> New quote
                          </a>
                        )}
                      </>
                    )}
                  </td>
                </tr>
              )}
              {status !== "loading" &&
                policies.map((policy) => (
                  // A row opens nothing, its reference included: Open opens the policy.
                  <tr
                    key={policy.reference}
                    data-testid={`policy-row-${policy.reference}`}
                    className={ROW}
                    style={{ borderBottom: "1px solid var(--border-subtle)" }}
                  >
                    <td className="px-3 font-mono whitespace-nowrap" style={{ color: "var(--text-accent)" }}>
                      {policy.reference}
                    </td>
                    <td className="max-w-[280px] truncate px-2 font-medium" style={{ color: "var(--text-primary)" }} title={policy.title}>
                      {policy.title}
                    </td>
                    {columns.map((column) => {
                      const value = listValue(column, policy[column.key])
                      return (
                        <td key={column.key} className="max-w-[200px] truncate px-2 whitespace-nowrap" style={{ color: "var(--text-secondary)" }} title={value}>
                          {value}
                        </td>
                      )
                    })}
                    <td className="px-2">
                      <PolicyStatusChip policy={policy} />
                    </td>
                    <td className="px-2" style={{ color: "var(--text-secondary)" }}>
                      {policy.in_progress.map((entry) => (
                        <span key={entry.option} className="mr-3 inline-block whitespace-nowrap" title={entry.assignee}>
                          {entry.term !== policy.term && `Term ${entry.term}, `}
                          {entryName(entry)} · {entry.assignee === principal ? "You" : entry.assignee}
                        </span>
                      ))}
                    </td>
                    <td className="px-2 whitespace-nowrap" style={{ color: "var(--text-secondary)" }} title={fullTime(policy.saved_at)}>
                      {relativeTime(new Date(policy.saved_at))}
                    </td>
                    <td className="px-2">
                      <span className="flex items-center justify-end gap-1.5">
                        {editor && <ArchivePolicy policy={policy} page={page} />}
                        <button type="button" className={ROW_FILL_BUTTON} style={FILL_STYLE} onClick={() => void navigate(policyPath(policy.reference))} aria-label={`Open ${policy.reference}`}>
                          Open
                        </button>
                      </span>
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
          {status === "ready" && policies.length > 0 && (
            <div className="flex items-center gap-2 px-3 py-2 text-[11px]" style={{ color: "var(--text-muted)" }}>
              <FileText size={12} aria-hidden="true" />
              {next === null ? `${policies.length} ${policies.length === 1 ? "reference" : "references"}` : `First ${policies.length}`}
              {next !== null && (
                <button type="button" className={BUTTON} onClick={() => void more()} disabled={loadingMore}>
                  {loadingMore ? "Loading…" : "Load more"}
                </button>
              )}
              {error !== null && <span style={{ color: "var(--danger-text)" }}>{error}</span>}
            </div>
          )}
        </div>
      </main>
    </div>
  )
}
