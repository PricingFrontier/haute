/**
 * The underwriter app's routes (specs/workbench): its one page reads where it is from the
 * address, so a quote has a link of its own, a reload stays on it and Back returns to the
 * list as it was. `/` is the Quotes page, its list in the query; `/policies/{reference}` the
 * policy's page, the reference URL-encoded; `/quotes/new` the Quotes
 * page with the New quote window open, filled from a quote to duplicate, renew, make an
 * alternative of, adjust or cancel when the query names one; `/quotes/{reference}/{option}` a quote opened to
 * read, its reference URL-encoded; and `/quotes/{reference}/{option}/edit` one opened to edit. A leave guard, set while
 * a quote has unsaved values, is asked before the page moves, Back included.
 */
import { useSyncExternalStore, type MouseEvent } from "react"
import type { PoliciesQuery, PolicyFilter, QuoteSource } from "../api/app"
import { answer, newest, requestKind, type Part } from "../utils/answers"

export type AppRoute =
  | { page: "quotes"; query: PoliciesQuery }
  | { page: "policy"; reference: string }
  | { page: "new"; from: Omit<QuoteSource, "continues"> | null }
  | { page: "quote"; reference: string; option: number; mode: QuoteMode }
  | { page: "missing" }

/** What the Quotes page's list is filtered by, in the order shown. */
export const FILTERS: readonly PolicyFilter[] = ["draft", "final", "bound", "cancelled", "declined", "not_taken_up", "archived"]
/** Those on as the page opens. */
export const SHOWN: readonly PolicyFilter[] = ["draft", "final", "bound"]
const NONE = "none"
const SORTS = ["saved", "reference", "insured"] as const
const RELATIONS = ["duplicate", "renewal", "alternative", "mta", "cancellation"] as const

const oneOf = <T extends string>(values: readonly T[], value: string | null): T | null =>
  value !== null && (values as readonly string[]).includes(value) ? (value as T) : null

/** The filters an address names, in their order; those the page opens on where it names none it knows. */
function filtersOf(value: string | null): readonly PolicyFilter[] {
  if (value === null || value === NONE) return value === null ? SHOWN : []
  const named = value.split(",")
  const known = FILTERS.filter((each) => named.includes(each))
  return known.length === 0 ? SHOWN : known
}

/** The list the Quotes page shows for `search`, a location's query. */
export function quotesQueryOf(search: string): PoliciesQuery {
  const params = new URLSearchParams(search)
  return {
    statuses: filtersOf(params.get("status")),
    search: params.get("q") ?? "",
    assignee: params.get("assignee") || null,
    sort: oneOf(SORTS, params.get("sort")) ?? "saved",
  }
}

/** The Quotes page's address for `query`, the defaults left out. */
export function quotesPath(query: PoliciesQuery): string {
  const params = new URLSearchParams()
  const statuses = query.statuses.join(",")
  if (statuses !== SHOWN.join(",")) params.set("status", statuses || NONE)
  if (query.search !== "") params.set("q", query.search)
  if (query.assignee !== null) params.set("assignee", query.assignee)
  if (query.sort !== "saved") params.set("sort", query.sort)
  // A comma is written as it is, as an address may hold one.
  const text = params.toString().replaceAll("%2C", ",")
  return text === "" ? "/" : `/?${text}`
}

/** The policy's page of `reference`. */
export const policyPath = (reference: string): string => `/policies/${encodeURIComponent(reference)}`

/** How a quote is opened: to read it, or to edit it, held by the one editing it. */
export type QuoteMode = "read" | "edit"

/** The quote `reference`/`option` opened to read, the address its link shares. */
export const quotePath = (reference: string, option: number): string => `/quotes/${encodeURIComponent(reference)}/${option}`

/** The quote `reference`/`option` opened to edit. */
export const editPath = (reference: string, option: number): string => `${quotePath(reference, option)}/edit`
export const newQuotePath = (from?: Pick<QuoteSource, "reference" | "option" | "relation">): string =>
  from === undefined
    ? "/quotes/new"
    : `/quotes/new?${new URLSearchParams({ from: from.reference, option: String(from.option), as: from.relation }).toString()}`

/** `text` decoded from an address, or null when it is not text an address encodes. */
function decoded(text: string): string | null {
  try {
    return decodeURIComponent(text)
  } catch {
    return null
  }
}

/** The Quotes page's address as it was last shown, its statuses, search, assignee and order. */
let lastList = "/"

/** The Quotes page as the underwriter left it: where Back to Quotes goes. */
export const listPath = (): string => lastList

/** Where `location` is. */
export function routeOf(location: { pathname: string; search: string }): AppRoute {
  const path = location.pathname.replace(/\/+$/, "") || "/"
  if (path === "/") {
    const query = quotesQueryOf(location.search)
    lastList = quotesPath(query)
    return { page: "quotes", query }
  }
  if (path === "/quotes/new") {
    const params = new URLSearchParams(location.search)
    const reference = params.get("from")
    const option = Number(params.get("option"))
    const relation = oneOf(RELATIONS, params.get("as"))
    const from = reference && Number.isInteger(option) && option >= 1 && relation !== null ? { reference, option, relation } : null
    return { page: "new", from }
  }
  const policy = /^\/policies\/([^/]+)$/.exec(path)
  const under = policy === null ? null : decoded(policy[1])
  if (under !== null) return { page: "policy", reference: under }
  const quote = /^\/quotes\/([^/]+)\/(\d+)(\/edit)?$/.exec(path)
  const reference = quote === null ? null : decoded(quote[1])
  if (quote !== null && reference !== null && Number(quote[2]) >= 1) {
    return { page: "quote", reference, option: Number(quote[2]), mode: quote[3] === undefined ? "read" : "edit" }
  }
  return { page: "missing" }
}

// ── Moving ─────────────────────────────────────────────────────────────────

/** Asked before the page moves: true lets it. */
type LeaveGuard = () => Promise<boolean>

let guard: LeaveGuard | null = null
const listeners = new Set<() => void>()
let current = `${window.location.pathname}${window.location.search}`

/** Each entry the app makes holds its place in the history, so Back and Forward know how far they went. */
const placeOf = (state: unknown): number =>
  typeof state === "object" && state !== null && typeof (state as { place?: unknown }).place === "number" ? (state as { place: number }).place : 0
let place = placeOf(window.history.state)
window.history.replaceState({ ...(window.history.state as object | null), place }, "")
/** A traversal the app made itself: back to where the page was while the guard asks, or on once it allows. */
let traversing: "back" | "on" | null = null
/** Each move of the page takes a turn: a move asked, or made, while the guard asks about an
 *  earlier one wins, and the earlier one's answer moves nothing. */
const moves = requestKind()

const notify = () => {
  current = `${window.location.pathname}${window.location.search}`
  for (const listener of listeners) listener()
}

/** Ask `leaving` before the page moves while it is set; null when nothing would be lost. */
export function setLeaveGuard(leaving: LeaveGuard | null): void {
  guard = leaving
}

/**
 * Where `navigate` left the page: moved to the path, there already, so nothing that follows
 * the address runs again, or kept where it was by the leave guard.
 */
export type Moved = "moved" | "here" | "kept"

/** Move to `path`, asking the leave guard first. */
export async function navigate(path: string, { replace = false, force = false } = {}): Promise<Moved> {
  if (path === current) return "here"
  const move = (): Moved => {
    if (replace) window.history.replaceState({ place }, "", path)
    else window.history.pushState({ place: ++place }, "", path)
    notify()
    window.scrollTo?.(0, 0)
    return "moved"
  }
  if (force || guard === null) {
    moves.bump()
    return move()
  }
  let moved: Moved = "kept"
  await answer([newest(moves)], guard(), {
    ok: (allowed) => {
      if (allowed) moved = move()
    },
  })
  return moved
}

/**
 * Back and Forward ask the leave guard too: the history goes back to where the page was
 * while the guard asks, then on to where it was going once it allows, its entries as they
 * were, so Forward still leads where it did.
 */
function onPopState(event: PopStateEvent): void {
  const target = placeOf(event.state)
  if (traversing === "back") {
    traversing = null
    return
  }
  const leaving = guard
  const delta = place - target
  if (traversing === "on" || leaving === null || delta === 0) {
    traversing = null
    place = target
    moves.bump()
    notify()
    return
  }
  traversing = "back"
  window.history.go(delta)
  void answer([newest(moves)], leaving(), {
    ok: (allowed) => {
      if (!allowed) return
      traversing = "on"
      window.history.go(-delta)
    },
  })
}

function subscribe(listener: () => void): () => void {
  if (listeners.size === 0) window.addEventListener("popstate", onPopState)
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0) window.removeEventListener("popstate", onPopState)
  }
}

const snapshot = () => current

/**
 * The page's address as it is now, as an answer's part (`utils/answers.ts`): it holds until
 * the page moves, so what an answer does on this page is not done on another.
 */
export function routePart(): Part {
  const at = window.location.href
  return { holds: () => window.location.href === at, subscribe }
}

/** Where the page is, read again whenever it moves. */
export function useAppRoute(): AppRoute {
  const where = useSyncExternalStore(subscribe, snapshot)
  const [pathname, search = ""] = where.split(/(?=\?)/)
  return routeOf({ pathname, search })
}

/** Follow a link inside the app without reloading the page; a press with a modifier opens it as the browser would. */
export function followLink(event: MouseEvent, path: string): void {
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  void navigate(path)
}
