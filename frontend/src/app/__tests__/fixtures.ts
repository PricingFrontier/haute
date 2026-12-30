/** Quotes as the underwriter app's routes answer them, for its tests. */
import { ApiError } from "../../api/client"
import type {
  EntryCharge,
  WorkbenchAppPolicyQuote,
  WorkbenchAppPolicyResponse,
  WorkbenchAppPolicyRow,
  WorkbenchAppPolicyStep,
  WorkbenchAppQuote,
  WorkbenchAppQuoteChangeResponse,
  WorkbenchAppQuoteResponse,
  WorkbenchAppQuoteStore,
  WorkbenchAppReleaseResponse,
} from "../../api/types"

/** The app's quotes open, as its release answers while the store's tables fit. */
export const OPEN: WorkbenchAppQuoteStore = { open: true, error_code: null, message: null, differences: [] }
/** The app's quotes closed, as an app started with no environment named answers. */
export const CLOSED: WorkbenchAppQuoteStore = {
  open: false,
  error_code: "quote_store_environment",
  message: "This app keeps no quotes: it was started with no quote store environment named (HAUTE_ENVIRONMENT).",
  differences: [],
}

/** A route the dev database's tables refuse: policy's state missing there. */
export const MISFIT = {
  message:
    "This database's tables do not fit the form: policy.state is missing. Change the dev database's tables in SQL to fit this release's form: the Workbench view's schema pane writes the SQL to start from.",
  error_code: "quote_store_mismatch",
  differences: ["policy.state is missing"],
  misfits: [{ table: "policy", column: "state", problem: "is missing" }],
  environment: "dev",
}
/** A route refused because the quote store's database cannot be reached. */
export const UNREACHED = {
  message: "The app cannot reach its quote store just now.",
  error_code: "quote_store_unreachable",
  differences: [],
  misfits: [],
  environment: null,
}
/** `detail` as a 503 of the store's refuses a route. */
export const storeRefusal = (detail: Record<string, unknown> & { message: string }): ApiError => new ApiError("HTTP 503", 503, detail.message, { detail }, detail)

export const release: WorkbenchAppReleaseResponse = {
  id: "rel-1",
  form_revision: "rev-9",
  pipeline_name: "motor",
  haute_version: "1.2.0",
  created_at: "2026-10-12T09:00:00+00:00",
  host: null,
  principal: "ana@example.com",
  quotes: OPEN,
  edit_role: null,
  can_edit: true,
  environment: "test",
}
export const VALUES = { policy: [{ state: "NY" }] }
export const TABLES = { premiums: [{ item: "Crane", premium: 120 }], transaction_details: [{ full_term_premium: 120, fee: 0 }] }

/** What an entry of `kind` charges, a premium alone, as the server answers it. */
export const charging = (premium: number | null, kind: EntryCharge["kind"] = "quote", overrides: Partial<EntryCharge> = {}): EntryCharge => ({
  kind,
  rates_basis: kind === "mta" ? "Inception" : null,
  rating_date: "2026-01-01",
  days: kind === "quote" ? null : 365,
  days_left: kind === "quote" ? null : 146,
  premium: { before: null, after: premium, worked_out: premium, why: null, charged: premium },
  premium_override: null,
  fee: { before: null, after: 0, worked_out: 0, why: null, charged: 0 },
  total: premium,
  reason: null,
  term: [],
  by_date: [],
  other: null,
  changed: [],
  notices: [],
  ...overrides,
})

export function appQuote(overrides: Partial<WorkbenchAppQuote> = {}): WorkbenchAppQuote {
  // Shown as its reference and option, unless the test names another label.
  const label = `${overrides.reference ?? "Q-000001"}/${overrides.option ?? 1}`
  // Priced on this release, unless the test names another or none.
  const pricedRelease = "priced_release" in overrides ? (overrides.priced_release ?? null) : "rel-1"
  const stands = overrides.stage === "bound" || overrides.stage === "actioned"
  return {
    reference: "Q-000001",
    option: 1,
    label,
    details: { quote_reference: "Q-000001", quote_option: 1, quote_name: "Fleet", insured: "Acme", stage: "draft", assignee: "ana@example.com", archived: false },
    stage: "draft",
    assignee: "ana@example.com",
    archived: false,
    version: 1,
    blocked_actions: {},
    content_version: 1,
    saved_at: "2026-10-12T09:00:00+00:00",
    saved_by: "ana@example.com",
    priced: pricedRelease !== null,
    priced_release: pricedRelease,
    term: 1,
    bound_option: overrides.stage === "bound" ? (overrides.option ?? 1) : null,
    current_option: stands ? (overrides.option ?? 1) : null,
    taken_by: null,
    // As the server reads it of a renewal; what is made from one names it itself.
    renewed_from_reference: overrides.relation === "renewal" ? (overrides.source_reference ?? null) : null,
    renewed_from_option: overrides.relation === "renewal" ? (overrides.source_option ?? null) : null,
    earliest_inception: null,
    next_bound: null,
    out_of_date: null,
    final_by: null,
    final_at: null,
    // Bound or actioned just now, by Ana, unless the test says more.
    locked_by: stands ? "ana@example.com" : null,
    locked_at: stands ? new Date().toISOString() : null,
    closed_by: null,
    closed_at: null,
    closed_reason: null,
    archived_by: null,
    archived_at: null,
    note: "",
    note_by: null,
    note_at: null,
    source_reference: null,
    source_option: null,
    source_label: null,
    relation: null,
    ...overrides,
  }
}

/** `ABC-1/<option>`, an MTA of the policy bound as `ABC-1/1`, or a cancellation of it, which nothing prices, at quote. */
export function changeQuote(overrides: Partial<WorkbenchAppQuote> = {}, kind: "mta" | "cancellation" = "mta"): WorkbenchAppQuote {
  const quote = appQuote({
    reference: "ABC-1",
    option: 2,
    stage: "quote",
    bound_option: 1,
    current_option: 1,
    source_reference: "ABC-1",
    source_option: 1,
    source_label: "ABC-1/1",
    relation: kind,
    ...(kind === "cancellation" ? { priced_release: null, blocked_actions: { duplicate: "ABC-1/2 is a cancellation" } } : {}),
    ...overrides,
  })
  const held = { quote_reference: quote.reference, quote_option: quote.option, inception_date: "2026-01-01", expiry_date: "2026-12-31", transaction_type: kind, effective_date: "2026-08-08", stage: quote.stage, validation_passed: true }
  return { ...quote, details: overrides.details ?? { ...quote.details, ...held } }
}

/** A reference as the Quotes page's route lists it: one draft of Ana's, unless the test says more. */
export function policyRow(overrides: Partial<WorkbenchAppPolicyRow> = {}): WorkbenchAppPolicyRow {
  return {
    reference: "Q-000001",
    title: "Fleet",
    insured: "Acme",
    broker: null,
    inception_date: null,
    term: 1,
    status: "draft",
    cancelled_from_inception: false,
    renews_on: null,
    archived: false,
    in_progress: [{ option: 1, term: 1, kind: "quote", stage: "draft", assignee: "ana@example.com" }],
    saved_at: "2026-10-12T09:00:00+00:00",
    saved_by: "ana@example.com",
    version: 9,
    ...overrides,
  }
}

/** A step of an entry's life, made by Ana with no premium, unless the test says more. */
export const step = (stage: WorkbenchAppPolicyStep["stage"], overrides: Partial<WorkbenchAppPolicyStep> = {}): WorkbenchAppPolicyStep => ({
  stage,
  action: "created",
  at: "2026-10-12T09:00:00+00:00",
  by: "ana@example.com",
  reason: null,
  full_term_premium: null,
  premium_charged: null,
  charged_difference: null,
  ...overrides,
})

/** `quotes`, all of one reference, as its policy's page's route answers them, each with a step as it stands, led by the first unless the test names another. */
export function policyOf(quotes: WorkbenchAppQuote[], overrides: Partial<WorkbenchAppPolicyResponse> = {}): WorkbenchAppPolicyResponse {
  const seen = new Map<string, number>()
  const entries: WorkbenchAppPolicyQuote[] = quotes.map((quote) => {
    const kind = quote.relation === "mta" || quote.relation === "cancellation" ? quote.relation : "quote"
    const number = (seen.get(`${quote.term} ${kind}`) ?? 0) + 1
    seen.set(`${quote.term} ${kind}`, number)
    return { amend_remaining_ms: null, ...quote, kind, number, steps: [step(quote.stage)], failing: quote.details.validation_passed === false ? 1 : null }
  })
  return { ...policyRow({ reference: quotes[0].reference, term: quotes[0].term }), entries, leads: quotes[0].option, renewed_to: [], ...overrides }
}

/**
 * A quote's answer as the server gives it: the quote, its values, its prices and what it
 * charges (none while it is unpriced), the request its values price as, the rows it holds of a
 * numbered table with outputs, here none, and those with no place on the sheets or nothing on them.
 */
export function answer(quote: Partial<WorkbenchAppQuote> = {}, extra: Partial<Omit<WorkbenchAppQuoteResponse, "quote">> = {}): WorkbenchAppQuoteResponse {
  const made = appQuote(quote)
  return {
    quote: made,
    values: VALUES,
    tables: made.priced ? TABLES : null,
    charge: made.priced ? charging(120) : null,
    request: { policy: { state: "NY" } },
    rows_held: {},
    dropped: [],
    unshown: [],
    moved: false,
    ...extra,
  }
}

/** A change's answer as the server gives it: the quote alone, as the change left it. */
export function changed(quote: Partial<WorkbenchAppQuote> = {}): WorkbenchAppQuoteChangeResponse {
  return { quote: appQuote(quote) }
}
