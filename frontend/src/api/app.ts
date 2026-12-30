/**
 * The underwriter app's routes (specs/workbench): the release it serves with who the host
 * signed in (GET /api/app/release), the release's form with its revision
 * (GET /api/app/form), a quote priced through the release's pipeline
 * (POST /api/app/price), which a page drawn for another revision of the form or another
 * release is refused, and the quotes it keeps (/api/app/quotes), each named by its
 * reference, URL-encoded, and its option. A route the store cannot be used for answers 503
 * with the store's refusal, which the page shows where it was met (`appErrorMessage`).
 */

import type { SampleRow } from "../utils/workbenchForm"
import { expectGeneratedContract } from "../types/generatedContractValidation"
import { post, postRawStream, request, sendKeyed } from "./client"
import { exportedFile, type ExportedFile } from "./workbench"
import { fileText, importedRows, IMPORT_TIMEOUT_MS } from "./workbenchImport"
import type { KeyedTicket } from "./keyedWrites"
import type {
  WorkbenchAppPoliciesResponse,
  WorkbenchAppPolicyArchive,
  WorkbenchAppPolicyEntries,
  WorkbenchAppPolicyResponse,
  WorkbenchAppPolicyRow,
  WorkbenchAppEditing,
  WorkbenchAppEditingResponse,
  WorkbenchAppFormResponse,
  WorkbenchAppImportRequest,
  WorkbenchAppPeopleResponse,
  WorkbenchAppPriceRequest,
  WorkbenchAppPriceResponse,
  WorkbenchAppQuoteEntry,
  WorkbenchAppQuoteActivityResponse,
  WorkbenchAppQuoteReopen,
  WorkbenchAppQuoteAssign,
  WorkbenchAppQuoteBind,
  WorkbenchAppQuoteChange,
  WorkbenchAppQuoteChangeResponse,
  WorkbenchAppQuoteCreateRequest,
  WorkbenchAppQuoteAmendRequest,
  WorkbenchAppQuoteAmendResponse,
  WorkbenchAppQuoteAmending,
  WorkbenchAppQuoteNote,
  WorkbenchAppQuoteOutcome,
  WorkbenchAppQuoteResponse,
  WorkbenchAppQuoteSaveRequest,
  WorkbenchAppQuoteSource,
  WorkbenchAppQuoteUndo,
  WorkbenchAppReleaseResponse,
  WorkbenchImportResponse,
} from "./types"

const workbenchValidators = () => import("../generated/api-contracts.workbench-app.validators.mjs")

/** The app answers a pricing within its own time limit; the browser waits a little longer. */
const PRICE_TIMEOUT_MS = 90_000

export async function fetchAppRelease(): Promise<WorkbenchAppReleaseResponse> {
  const data = await request<unknown>("/api/app/release")
  return expectGeneratedContract(
    "WorkbenchAppReleaseResponse",
    (await workbenchValidators()).validateWorkbenchAppReleaseResponse,
    data,
  )
}

export async function fetchAppForm(): Promise<WorkbenchAppFormResponse> {
  const data = await request<unknown>("/api/app/form")
  return expectGeneratedContract(
    "WorkbenchAppFormResponse",
    (await workbenchValidators()).validateWorkbenchAppFormResponse,
    data,
  )
}

/**
 * The rows the Import `componentId` gives its table, run on the quote typed, `values`, drawn for
 * that revision of release `release`, with `entry` as `priceAppQuote` takes it.
 */
export async function importAppRows(
  revision: string,
  release: string,
  componentId: string,
  values: Record<string, SampleRow[]>,
  entry: WorkbenchAppQuoteEntry | null,
  file: File | null,
): Promise<WorkbenchImportResponse> {
  const body: WorkbenchAppImportRequest = {
    form_revision: revision,
    release,
    component: componentId,
    values,
    entry,
    file: file === null ? null : await fileText(file),
  }
  return importedRows(await post<unknown>("/api/app/import", body, { timeout: IMPORT_TIMEOUT_MS }))
}

/**
 * The quote typed into the sheets drawn from form revision `revision` of release `release`,
 * priced; `entry` names the MTA or the cancellation it is, null for any other, which the
 * server prices with the version of the policy it changes.
 */
export async function priceAppQuote(
  revision: string,
  release: string,
  values: Record<string, SampleRow[]>,
  entry: WorkbenchAppQuoteEntry | null,
): Promise<WorkbenchAppPriceResponse> {
  const body: WorkbenchAppPriceRequest = { form_revision: revision, release, values, entry }
  const data = await post<unknown>("/api/app/price", body, { timeout: PRICE_TIMEOUT_MS })
  return expectGeneratedContract(
    "WorkbenchAppPriceResponse",
    (await workbenchValidators()).validateWorkbenchAppPriceResponse,
    data,
  )
}

/** A list of the Quotes page as the address holds it. */
export type PolicyFilter = WorkbenchAppPolicyRow["status"] | "archived"
export interface PoliciesQuery {
  /** What the list is filtered by: the references at any of them. */
  statuses: readonly PolicyFilter[]
  search: string
  assignee: string | null
  sort: "saved" | "reference" | "insured"
}

/** The quote a new quote is made from, by its reference and option, and how. */
export type QuoteSource = WorkbenchAppQuoteSource

/** What a creation sends besides its source and reference: the values on the sheets drawn from `form_revision` of `release`, under its operation key. */
export type QuoteCreation = Omit<WorkbenchAppQuoteCreateRequest, "source" | "reference">

/** What a save sends besides the version it is saved over: the values on the sheets drawn from `form_revision` of `release`, and the prices shown for them or null. */
export type QuoteSave = Required<Omit<WorkbenchAppQuoteSaveRequest, "version">>

/** Each change a quote takes besides a save, by its route's name, and the body its route reads. */
interface QuoteChangeBodies {
  assignee: WorkbenchAppQuoteAssign
  archive: WorkbenchAppQuoteChange
  restore: WorkbenchAppQuoteChange
  final: WorkbenchAppQuoteChange
  reopen: WorkbenchAppQuoteReopen
  declined: WorkbenchAppQuoteOutcome
  not_taken_up: WorkbenchAppQuoteOutcome
  note: WorkbenchAppQuoteNote
  bind: WorkbenchAppQuoteBind
  action: WorkbenchAppQuoteBind
  undo: WorkbenchAppQuoteUndo
}

/** A change a quote takes besides a save, by its route's name. */
export type QuoteChange = keyof QuoteChangeBodies

/** A change made once under an operation key, sent through `sendHeld` (`changeAppQuoteOnce`). */
export type KeyedQuoteChange = "bind" | "action" | "undo"

/** Any other change, sent as it is asked for (`changeAppQuote`). */
export type PlainQuoteChange = Exclude<QuoteChange, KeyedQuoteChange>

/** What change `C` sends besides the version it is made on, and its operation key when it has one. */
export type QuoteChangeFields<C extends QuoteChange> = Omit<QuoteChangeBodies[C], "version" | "operation">

/** The quote `reference`/`option`'s route. */
const quoteRoute = (reference: string, option: number): string => `/api/app/quotes/${encodeURIComponent(reference)}/${option}`

/** A page of `query`'s list, after `cursor` when given. */
export async function fetchAppPolicies(query: PoliciesQuery, cursor: string | null = null): Promise<WorkbenchAppPoliciesResponse> {
  const params = new URLSearchParams({ sort: query.sort })
  for (const status of query.statuses) params.append("status", status)
  if (query.search.trim() !== "") params.set("search", query.search.trim())
  if (query.assignee !== null) params.set("assignee", query.assignee)
  if (cursor !== null) params.set("cursor", cursor)
  const data = await request<unknown>(`/api/app/policies?${params.toString()}`)
  return expectGeneratedContract("WorkbenchAppPoliciesResponse", (await workbenchValidators()).validateWorkbenchAppPoliciesResponse, data)
}

/** Everything under `reference`, for the policy's page. */
export async function fetchAppPolicy(reference: string): Promise<WorkbenchAppPolicyResponse> {
  const data = await request<unknown>(`/api/app/policies/${encodeURIComponent(reference)}`)
  return expectGeneratedContract("WorkbenchAppPolicyResponse", (await workbenchValidators()).validateWorkbenchAppPolicyResponse, data)
}

async function policyEntries(reference: string, change: "archive" | "restore", body: WorkbenchAppPolicyArchive | WorkbenchAppPolicyEntries): Promise<WorkbenchAppPolicyEntries> {
  const data = await post<unknown>(`/api/app/policies/${encodeURIComponent(reference)}/${change}`, body)
  return expectGeneratedContract("WorkbenchAppPolicyEntries", (await workbenchValidators()).validateWorkbenchAppPolicyEntries, data)
}

/** Archive every entry under `reference` as it was listed, at `version`, all or none, answered with those it archived, as they then are. */
export const archiveAppPolicy = (reference: string, version: number): Promise<WorkbenchAppPolicyEntries> => policyEntries(reference, "archive", { version })

/** Restore the entries of `reference` that `archived`, `archiveAppPolicy`'s answer, names, all or none. */
export const restoreAppPolicy = (reference: string, archived: WorkbenchAppPolicyEntries): Promise<WorkbenchAppPolicyEntries> => policyEntries(reference, "restore", archived)

async function quoteResponse(data: unknown): Promise<WorkbenchAppQuoteResponse> {
  return expectGeneratedContract("WorkbenchAppQuoteResponse", (await workbenchValidators()).validateWorkbenchAppQuoteResponse, data)
}

/**
 * A new quote, made unpriced, under `reference`, the reference the underwriter keyed, made
 * from `source` when given; one under its source's reference, an alternative, an MTA, a
 * cancellation or a renewal that continues it, names none.
 */
export async function createAppQuote(creation: QuoteCreation, source: QuoteSource | null, reference: string | null, ticket: KeyedTicket): Promise<WorkbenchAppQuoteResponse> {
  const body: WorkbenchAppQuoteCreateRequest = { ...creation, source, reference }
  return quoteResponse(await sendKeyed<unknown>("/api/app/quotes", body, ticket, { timeout: PRICE_TIMEOUT_MS }))
}

/**
 * The workbook the Export `componentId` writes of the quote `reference`/`option` at
 * `version`, from its values and prices as the store keeps them, recorded in its activity
 * (POST /api/app/quotes/{reference}/{option}/export): a refusal throws with its reason.
 */
export async function exportAppQuote(reference: string, option: number, componentId: string, version: number): Promise<ExportedFile> {
  return exportedFile(await postRawStream(`${quoteRoute(reference, option)}/export`, { component: componentId, version }))
}

/** The quote `reference`/`option`, with what it holds. */
export async function openAppQuote(reference: string, option: number): Promise<WorkbenchAppQuoteResponse> {
  return quoteResponse(await request<unknown>(quoteRoute(reference, option)))
}

/** The quote saved over `version` of it: unpriced while `save.shown` is null, else priced again by the server. */
export async function saveAppQuote(reference: string, option: number, save: QuoteSave, version: number, ticket: KeyedTicket): Promise<WorkbenchAppQuoteResponse> {
  const body: WorkbenchAppQuoteSaveRequest = { ...save, version }
  return quoteResponse(await sendKeyed<unknown>(`${quoteRoute(reference, option)}/save`, body, ticket, { timeout: PRICE_TIMEOUT_MS }))
}

async function changeResponse(data: unknown): Promise<WorkbenchAppQuoteChangeResponse> {
  return expectGeneratedContract("WorkbenchAppQuoteChangeResponse", (await workbenchValidators()).validateWorkbenchAppQuoteChangeResponse, data)
}

/**
 * A change to the quote at `version`, with what it changes, answered with the quote as it
 * left it. A note moves no version: it is written over whichever the quote is at.
 */
export async function changeAppQuote<C extends PlainQuoteChange>(
  reference: string,
  option: number,
  change: C,
  version: number,
  fields: QuoteChangeFields<C>,
): Promise<WorkbenchAppQuoteChangeResponse> {
  // A note names no version; every other change's fields are its body's but the version.
  const body = (change === "note" ? fields : { ...fields, version }) as QuoteChangeBodies[C]
  return changeResponse(await post<unknown>(`${quoteRoute(reference, option)}/${change}`, body))
}

/**
 * A change to the quote at `version` made once, however often it is sent under `operation`,
 * answered with the quote as it left it.
 */
export async function changeAppQuoteOnce<C extends KeyedQuoteChange>(
  reference: string,
  option: number,
  change: C,
  version: number,
  fields: QuoteChangeFields<C>,
  operation: string,
  ticket: KeyedTicket,
): Promise<WorkbenchAppQuoteChangeResponse> {
  return changeResponse(await sendKeyed<unknown>(`${quoteRoute(reference, option)}/${change}`, { ...fields, version, operation }, ticket))
}

/** The quote opened to amend, each row of a many-row table naming the stored row it is, with the changes at quote it would leave out of date. */
export async function openToAmend(reference: string, option: number): Promise<WorkbenchAppQuoteAmending> {
  const data = await request<unknown>(`${quoteRoute(reference, option)}/amend`)
  return expectGeneratedContract("WorkbenchAppQuoteAmending", (await workbenchValidators()).validateWorkbenchAppQuoteAmending, data)
}

/** The quote amended as `body` says, or what it is asked about first, with nothing written: priced twice, so the browser waits as for two pricings. */
export async function amendAppQuote(reference: string, option: number, body: WorkbenchAppQuoteAmendRequest, ticket: KeyedTicket): Promise<WorkbenchAppQuoteAmendResponse> {
  const data = await sendKeyed<unknown>(`${quoteRoute(reference, option)}/amend`, body, ticket, { timeout: 2 * PRICE_TIMEOUT_MS })
  return expectGeneratedContract("WorkbenchAppQuoteAmendResponse", (await workbenchValidators()).validateWorkbenchAppQuoteAmendResponse, data)
}

/** What was done to the quote, and the quotes it came from and that were made from it. */
export async function fetchAppQuoteActivity(reference: string, option: number): Promise<WorkbenchAppQuoteActivityResponse> {
  const data = await request<unknown>(`${quoteRoute(reference, option)}/activity`)
  return expectGeneratedContract("WorkbenchAppQuoteActivityResponse", (await workbenchValidators()).validateWorkbenchAppQuoteActivityResponse, data)
}

/**
 * The quote `reference`/`option` held to edit by this page's `session` for whoever is signed
 * in, taken or renewed: a refusal (409, `quote_being_edited`) names who else is editing it.
 */
export async function editAppQuote(reference: string, option: number, session: string): Promise<WorkbenchAppEditingResponse> {
  const body: WorkbenchAppEditing = { session }
  const data = await post<unknown>(`${quoteRoute(reference, option)}/edit`, body)
  return expectGeneratedContract("WorkbenchAppEditingResponse", (await workbenchValidators()).validateWorkbenchAppEditingResponse, data)
}

/** Let this page's `session` of the quote `reference`/`option` go; `keepalive` as the page closes. */
export async function releaseAppQuote(reference: string, option: number, session: string, options: { keepalive?: boolean } = {}): Promise<void> {
  const body: WorkbenchAppEditing = { session }
  await post<unknown>(`${quoteRoute(reference, option)}/edit/release`, body, options)
}

/** The people quotes are with, or were made, saved or changed by. */
export async function fetchAppPeople(): Promise<WorkbenchAppPeopleResponse> {
  const data = await request<unknown>("/api/app/people")
  return expectGeneratedContract("WorkbenchAppPeopleResponse", (await workbenchValidators()).validateWorkbenchAppPeopleResponse, data)
}
