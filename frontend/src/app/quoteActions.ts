/** Saved actions come from the same server rules that guard policy writes. */
import type { QuoteSource } from "../api/app"
import type { WorkbenchAppPolicyEntry, WorkbenchAppPolicyResponse, WorkbenchAppPolicyRow, WorkbenchAppQuote } from "../api/types"
import { ENTRY_DETAILS, entryType, type TransactionType } from "../utils/quoteIdentity"
import type { PolicyChange } from "../utils/policyChange"
import { STAGE_LABEL, STATUS_LABEL } from "./quoteValues"

/** How a quote that is never bound ends, by the stage it is then at. */
export type QuoteOutcome = Extract<WorkbenchAppQuote["stage"], "declined" | "not_taken_up">

/** How a quote is made from another. */
export type Relation = QuoteSource["relation"]

/** Whether the quote made from `source` goes under its reference, as its next option, and so names none (`Source.under`). */
export const underSource = (source: Pick<QuoteSource, "relation" | "continues"> | null): boolean =>
  source !== null && (source.continues === true || source.relation === "alternative" || source.relation === "mta" || source.relation === "cancellation")

/** Whether Renew made `quote`'s term, and it so is a renewal whatever anyone ticks (`renewal_details`). */
export const isRenewed = (quote: Pick<WorkbenchAppQuote, "renewed_from_reference">): boolean => quote.renewed_from_reference !== null

/** What `quote` is: a quote of its own, or an MTA or a cancellation of one. */
export const quoteKind = (quote: Pick<WorkbenchAppQuote, "details">): TransactionType => entryType(quote.details[ENTRY_DETAILS.transaction_type]) ?? "quote"

/** An MTA and a cancellation as the app names each. */
export const CHANGE_LABEL: Readonly<Record<PolicyChange, string>> = { mta: "MTA", cancellation: "Cancellation" }

/** An entry by its option, as its reference numbers it, and what it is if no quote: `Option 2`, `MTA, option 3`. */
export const entryName = (entry: Pick<WorkbenchAppPolicyEntry, "kind" | "option">): string =>
  entry.kind === "quote" ? `Option ${entry.option}` : `${CHANGE_LABEL[entry.kind]}, option ${entry.option}`

/** That `quote`, an MTA or a cancellation at quote, is out of date and what was done since; null while it is in date. */
export const outOfDate = (quote: Pick<WorkbenchAppQuote, "out_of_date">): string | null => (quote.out_of_date === null ? null : `Out of date: ${quote.out_of_date}`)

/** Why a reference is not archived whole from its row of the Quotes page: something under it, not closed, is past Draft, or all of it is archived. */
export function archiveAllBlock({ reference, status, archived, in_progress }: Pick<WorkbenchAppPolicyRow, "reference" | "status" | "archived" | "in_progress">): string | null {
  if (archived) return "Archived already: open it to restore it"
  if (status !== "draft") return `Only a draft can be archived: ${reference} is ${STATUS_LABEL[status].toLowerCase()}`
  const past = in_progress.find((entry) => entry.stage !== "draft")
  return past === undefined ? null : `Only a draft can be archived: ${reference}/${past.option} is ${STAGE_LABEL[past.stage].toLowerCase()}`
}

/** Whether `stage` is that of a quote that will not be bound: declined, or not taken up. */
export const isClosed = (stage: WorkbenchAppQuote["stage"]): stage is QuoteOutcome => stage === "declined" || stage === "not_taken_up"

export type EntryStep = "final" | "bind" | "action" | "reopen" | "amend" | QuoteOutcome | "undo bind" | "undo action"

export type QuoteAction = EntryStep | Relation | "restore" | "archive" | "continue" | "export"

/** Sibling changes can alter the decisions for the same saved version of a bound option. */
export function blocked(quote: WorkbenchAppQuote, action: QuoteAction, policy?: WorkbenchAppPolicyResponse | null): string | null {
  const latest = policy?.reference === quote.reference
    ? policy.entries.find((entry) => entry.option === quote.option && entry.version === quote.version)
    : undefined
  return (latest ?? quote).blocked_actions[action] ?? null
}

/** Whether `quote` is at a stage it can be amended at, before any reason specific to the option. */
export const takesAmendment = (quote: Pick<WorkbenchAppQuote, "stage">): boolean => quote.stage === "final" || quote.stage === "bound"

type Saved = Pick<WorkbenchAppQuote, "priced_release" | "details">

/** Whether `quote` was last saved with no price, which a cancellation has no need of. */
export const savedUnpriced = (quote: Saved): boolean => quoteKind(quote) !== "cancellation" && quote.priced_release === null

/** Whether `quote`, last saved with a price, was priced on `release`, which a cancellation has no need of. */
export const savedOn = (quote: Saved, release: string | undefined): boolean => quoteKind(quote) === "cancellation" || quote.priced_release === release
