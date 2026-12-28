/**
 * The Quotes page's list (specs/workbench): a page of the list the address names, the next
 * pages as they are asked for, and the count at each status and of the reader's own work; a list the quote store
 * refused says why, naming each table and column that does not fit, until a load is answered
 * (`appErrorMessage`). The newest load wins: an
 * answer to a list since left is dropped, and a further page belongs to the list loaded, so
 * loading another list ends its loading at once (specs/frontend-shared, "Late answers").
 */
import { create } from "zustand"
import { fetchAppPolicies, type PoliciesQuery } from "../api/app"
import type { WorkbenchAppPolicyRow } from "../api/types"
import { answer, newest, requestKind, under } from "../utils/answers"
import { canonicalJson } from "../utils/canonicalJson"
import { appErrorMessage, storeRefused } from "./quoteValues"

interface QuoteListState {
  /** The list loaded, as its query. */
  query: PoliciesQuery | null
  policies: WorkbenchAppPolicyRow[]
  counts: Record<string, number>
  next: string | null
  status: "idle" | "loading" | "ready" | "error"
  error: string | null
  /** The list's error is the quote store's refusal, which a load past its bound may lift. */
  storeRefused: boolean
  /**
   * The refusals answered in a row, each one the page's cue to ask again: a refusal the same
   * as the last changes nothing else.
   */
  refusals: number
  loadingMore: boolean
  /** Load `query`'s first page, unless it is the list already loaded and `again` is not asked. */
  load: (query: PoliciesQuery, again?: boolean) => Promise<void>
  /** Load the list shown again, whichever it is now. */
  reload: () => Promise<void>
  more: () => Promise<void>
}

const listAsked = requestKind()

/**
 * `rows` without each reference `newer` holds. A list is read a page at a time, so a reference that
 * a colleague changed since the page it was on is on a later one too, as it is now.
 */
function withoutAny(rows: readonly WorkbenchAppPolicyRow[], newer: readonly WorkbenchAppPolicyRow[]): WorkbenchAppPolicyRow[] {
  const read = new Set(newer.map((row) => row.reference))
  return rows.filter((row) => !read.has(row.reference))
}

const useQuoteListStore = create<QuoteListState>()((set, get) => ({
  query: null,
  policies: [],
  counts: {},
  next: null,
  status: "idle",
  error: null,
  storeRefused: false,
  refusals: 0,
  loadingMore: false,
  load: async (query, again = false) => {
    const { status, storeRefused: refused } = get()
    const same = get().query !== null && canonicalJson(get().query) === canonicalJson(query)
    if (same && !again && status !== "error") return
    const belongsTo = [newest(listAsked)] as const
    // A reload keeps the rows showing, and a list the store refused keeps saying why until it
    // is answered; another list shows placeholders while it loads.
    if (same && status === "ready") set({ error: null })
    else if (!(same && status === "error" && refused)) set({ query, status: "loading", error: null, storeRefused: false, policies: [], next: null })
    await answer(belongsTo, fetchAppPolicies(query), {
      ok: (page) => set({ query, policies: page.policies, counts: page.counts, next: page.next_cursor ?? null, status: "ready", storeRefused: false, refusals: 0 }),
      failed: (error) => {
        const refused = storeRefused(error)
        set((s) => ({ status: "error", error: appErrorMessage(error), storeRefused: refused, refusals: refused ? s.refusals + 1 : 0 }))
      },
    })
  },
  reload: async () => {
    const { query } = get()
    if (query !== null) await get().load(query, true)
  },
  more: async () => {
    const { query, next, loadingMore } = get()
    if (query === null || next === null || loadingMore) return
    await answer([under(listAsked)], fetchAppPolicies(query, next), {
      ok: (page) => set((s) => ({ policies: [...withoutAny(s.policies, page.policies), ...page.policies], counts: page.counts, next: page.next_cursor ?? null })),
      failed: (error) => set({ error: appErrorMessage(error, { oneLine: true }) }),
    }, { pending: (waiting) => set({ loadingMore: waiting }) })
  },
}))

export default useQuoteListStore
