/**
 * What a quote takes as it stands (specs/workbench, the store's table of actions by stage), as
 * the page offers it: each rule answers null when the quote takes the action, else why not, in
 * the words its control says it in. The server's answer is the one that counts.
 */
import type { QuoteSource } from "../api/app"
import type { FormSpec, WorkbenchAppPolicyEntry, WorkbenchAppPolicyQuote, WorkbenchAppPolicyResponse, WorkbenchAppPolicyRow, WorkbenchAppQuote } from "../api/types"
import { ENTRY_DETAILS, entryType, lastDay, QUOTE_DETAILS, type TransactionType } from "../utils/quoteIdentity"
import { dayText } from "../utils/isoDate"
import type { PolicyChange } from "../utils/policyChange"
import { detailLabel, STAGE_LABEL, STATUS_LABEL } from "./quoteValues"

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
const A_CHANGE: Readonly<Record<PolicyChange, string>> = { mta: "An MTA", cancellation: "A cancellation" }

/** An entry by its option, as its reference numbers it, and what it is if no quote: `Option 2`, `MTA, option 3`. */
export const entryName = (entry: Pick<WorkbenchAppPolicyEntry, "kind" | "option">): string =>
  entry.kind === "quote" ? `Option ${entry.option}` : `${CHANGE_LABEL[entry.kind]}, option ${entry.option}`

type Versions = Pick<WorkbenchAppQuote, "reference" | "option" | "bound_option" | "current_option">

/** What of `quote`'s term stands in the way of another entry: that its current version is another, naming it; null while it is this quote or there is none. */
function supersededBy(quote: Versions): string | null {
  if (quote.current_option === null || quote.current_option === quote.option) return null
  return `${quote.reference}/${quote.current_option} is ${quote.current_option === quote.bound_option ? "bound" : "actioned"}`
}

/** That another quote has taken `quote`'s reference since it was archived, naming it; null while none has. */
const takenSince = (quote: Pick<WorkbenchAppQuote, "reference" | "taken_by">): string | null =>
  quote.taken_by === null ? null : `${quote.reference} is now used by ${quote.reference}/${quote.taken_by}`

/** Why no quote is made from `quote` as a `relation` of it (`QuoteBook._made_of`). */
export function madeBlock(quote: WorkbenchAppQuote, relation: Relation): string | null {
  const kind = quoteKind(quote)
  const cancels = `${quote.label} is a cancellation`
  switch (relation) {
    case "duplicate":
      return kind === "cancellation" ? cancels : null
    case "renewal":
      return quote.stage === "quote" ? (outOfDate(quote) ?? "Action it first") : supersededBy(quote)
    case "alternative":
      if (kind === "cancellation") return cancels
      if (quote.taken_by !== null) return takenSince(quote)
      if (quote.stage === "quote") return outOfDate(quote)
      return quote.bound_option === null ? null : `${quote.reference}/${quote.bound_option} is bound`
    case "mta":
    case "cancellation":
      if (quote.current_option === null) return "Bind it first"
      return supersededBy(quote) ?? (kind === "cancellation" ? "The policy is cancelled" : null)
  }
}

/** That `quote`, an MTA or a cancellation at quote, is out of date and what was done since; null while it is in date. */
export const outOfDate = (quote: Pick<WorkbenchAppQuote, "out_of_date">): string | null => (quote.out_of_date === null ? null : `Out of date: ${quote.out_of_date}`)

/** Why `quote` is not archived: a version of a policy stands. */
export const archiveBlock = (quote: WorkbenchAppQuote): string | null => (quote.stage === "bound" || quote.stage === "actioned" ? `${quote.label} is ${quote.stage}` : null)

type Entry = Pick<WorkbenchAppPolicyQuote, "reference" | "option" | "label" | "kind" | "stage" | "taken_by" | "source_option" | "renewed_from_reference" | "renewed_from_option">

/**
 * Why `entry`, archived, is not restored among the `entries` of its policy
 * (`QuoteBook._refuse_restore`): another quote has its reference now, or what it rests on there was
 * undone since, the version an MTA or a cancellation changes or the change its term was renewed
 * from; null where nothing there stops it.
 */
export function restoreBlock(entry: Entry, entries: readonly Entry[]): string | null {
  if (entry.taken_by !== null) return takenSince(entry)
  const changes = entry.kind !== "quote"
  const rests = changes ? entry.source_option : entry.renewed_from_reference === entry.reference ? entry.renewed_from_option : null
  const source = entries.find((one) => one.option === rests)
  // A renewal is made of any quote but a change that is not actioned; a change, of a version alone.
  const stands = source === undefined || (changes ? source.stage === "bound" || source.stage === "actioned" : source.stage !== "quote")
  return stands ? null : `${source.label} was undone: ${source.kind === "quote" ? "bind" : "action"} it first`
}

/** Why a reference is not archived whole from its row of the Quotes page: something under it, not closed, is past Draft, or all of it is archived. */
export function archiveAllBlock({ reference, status, archived, in_progress }: Pick<WorkbenchAppPolicyRow, "reference" | "status" | "archived" | "in_progress">): string | null {
  if (archived) return "Archived already: open it to restore it"
  if (status !== "draft") return `Only a draft can be archived: ${reference} is ${STATUS_LABEL[status].toLowerCase()}`
  const past = in_progress.find((entry) => entry.stage !== "draft")
  return past === undefined ? null : `Only a draft can be archived: ${reference}/${past.option} is ${STAGE_LABEL[past.stage].toLowerCase()}`
}

/** Whether `stage` is that of a quote that will not be bound: declined, or not taken up. */
export const isClosed = (stage: WorkbenchAppQuote["stage"]): stage is QuoteOutcome => stage === "declined" || stage === "not_taken_up"

/** That `quote` is closed, naming how; null while it is not. */
const closedAs = (quote: Pick<WorkbenchAppQuote, "label" | "stage">): string | null => (isClosed(quote.stage) ? `${quote.label} is ${STAGE_LABEL[quote.stage].toLowerCase()}` : null)

/** What is done to an entry on its own page, as the menu of its row lists it. */
export type EntryStep = "final" | "bind" | "action" | "reopen" | "amend" | QuoteOutcome | "undo bind" | "undo action"

/** Why `quote` is not at the stage `step` is done at, or is of a kind it is never done to; null where it is, and the step's own rule then answers. */
export function stageBlock(quote: WorkbenchAppQuote, step: EntryStep): string | null {
  const kind = quoteKind(quote)
  const { label, stage } = quote
  const closed = closedAs(quote)
  switch (step) {
    case "final":
      if (kind !== "quote") return `${A_CHANGE[kind]} is actioned, not marked final`
      if (closed !== null) return `${closed}: reopen it first`
      return stage === "draft" ? null : `${label} is ${stage} already`
    case "bind":
      if (kind !== "quote") return `${A_CHANGE[kind]} is actioned, not bound`
      // With an option of its term bound, that is why (`bindBlock`), whatever its stage.
      if (quote.bound_option !== null) return null
      if (closed !== null) return `${closed}: reopen it first`
      return stage === "draft" ? "Mark it final first" : null
    case "declined":
    case "not_taken_up":
      if (kind !== "quote") return step === "declined" ? "Only a quote is declined" : "Only a quote is marked not taken up"
      if (stage === "bound") return `${label} is bound`
      if (closed !== null) return stage === step ? `${closed} already` : `${closed}: reopen it first`
      return step === "not_taken_up" && stage === "draft" ? "Mark it final first" : null
    case "undo bind":
      if (kind !== "quote") return `${A_CHANGE[kind]} is actioned, not bound`
      return stage === "bound" ? null : `${label} is not bound`
    case "action":
      if (kind === "quote") return "Only an MTA or a cancellation is actioned"
      return stage === "actioned" ? `${label} is actioned already` : null
    case "undo action":
      if (kind === "quote") return "Only an MTA or a cancellation is actioned"
      return stage === "actioned" ? null : `${label} is not actioned`
    case "reopen":
      if (kind !== "quote") return "Only a quote is reopened"
      if (stage === "draft") return `${label} is a draft already`
      return stage === "bound" ? `${label} is bound: undo the bind first` : null
    case "amend":
      if (stage === "draft") return "Still a draft: edit it instead"
      if (closed !== null) return `${closed}: reopen it instead`
      if (stage === "quote") return outOfDate(quote) ?? "Still at quote: edit it instead"
      if (kind === "cancellation") return "The policy is cancelled"
      return kind === "mta" ? `${label} is actioned: make another MTA instead` : null
  }
}

/** Whether `quote` is at a stage it can be amended at, which `amendBlock` then answers for the quote itself. */
export const takesAmendment = (quote: Pick<WorkbenchAppQuote, "stage">): boolean => quote.stage === "final" || quote.stage === "bound"

type Saved = Pick<WorkbenchAppQuote, "priced_release" | "details">

/** Whether `quote` was last saved with no price, which a cancellation has no need of. */
export const savedUnpriced = (quote: Saved): boolean => quoteKind(quote) !== "cancellation" && quote.priced_release === null

/** Whether `quote`, last saved with a price, was priced on `release`, which a cancellation has no need of. */
export const savedOn = (quote: Saved, release: string | undefined): boolean => quoteKind(quote) === "cancellation" || quote.priced_release === release

/** Why `quote`, as it was last saved, is not marked final or actioned on `release` (`QuoteBook._refuse_unready`): it has no price of that release, or failed its checks. */
export function savedBlock(quote: Saved, release: string | undefined): string | null {
  if (savedUnpriced(quote)) return "The quote has no price yet"
  if (!savedOn(quote, release)) return "Saved on an earlier release: save it again first"
  return quote.details[QUOTE_DETAILS.validation_passed] === false ? "The quote does not pass Validation" : null
}

const DAY_MS = 86_400_000

/**
 * Why such a `quote` is not amended (`QuoteBook._refuse_amend`): one bound, once its term stands
 * at another version or the days `form` gives an amendment have passed since, when any change of
 * the policy is an MTA. Never so of a final one, which is reopened beside a bound option too.
 */
export function amendBlock(form: Pick<FormSpec, "amend_days"> | null, quote: Versions & Pick<WorkbenchAppQuote, "label" | "stage" | "locked_at">): string | null {
  if (quote.stage === "final") return null
  const superseded = supersededBy(quote)
  if (superseded !== null || form === null) return superseded
  const days = form.amend_days
  if (quote.locked_at === null || days === 0) return `${quote.label} is bound: make an MTA instead`
  if (Date.now() - Date.parse(quote.locked_at) < days * DAY_MS) return null
  return `${quote.label} was bound more than ${days} ${days === 1 ? "day" : "days"} ago: make an MTA instead`
}

/** That an option of the term after `quote`'s is bound, naming it; null while none is. */
const nextBound = (quote: Pick<WorkbenchAppQuote, "reference" | "next_bound">): string | null =>
  quote.next_bound === null ? null : `${quote.reference}/${quote.next_bound} is bound for the next term`

/** Why a renewal of `quote` cannot continue its reference: another quote has it now, or the next term is bound. */
export const continueBlock = (quote: Pick<WorkbenchAppQuote, "reference" | "taken_by" | "next_bound">): string | null => takenSince(quote) ?? nextBound(quote)

/** Why the bound or actioned `quote` is not undone: a later version of its term stands, or the next term is bound. */
export const undoBlock = (quote: Versions & Pick<WorkbenchAppQuote, "next_bound">): string | null => supersededBy(quote) ?? nextBound(quote)

/**
 * What of `policy` rests on its entry `quote`, not archived, and keeps it from being undone
 * (`QuoteBook._refuse_undo`): an MTA or a cancellation made of it or an entry of the next term,
 * which is archived first, or a reference it was renewed to, bound or not; null while nothing does.
 */
export function restingBlock(quote: Pick<WorkbenchAppQuote, "option" | "term">, policy: Pick<WorkbenchAppPolicyResponse, "entries" | "renewed_to">): string | null {
  const resting = policy.entries.find((entry) => !entry.archived && (entry.term === quote.term + 1 || (entry.kind !== "quote" && entry.source_option === quote.option)))
  if (resting !== undefined) return `Archive ${resting.label} first`
  const renewal = policy.renewed_to.find((each) => each.source_option === quote.option)
  return renewal === undefined ? null : `Renewed to ${renewal.reference}`
}

/**
 * Why the final quote `quote` cannot be bound, as the server would refuse it: another option of
 * its term is bound, the term before it has none bound or covers the day it begins, or its
 * policy dates are missing or cover no days, each named as `form` labels it. One that holds no
 * amounts, which no save of this Haute leaves, the server alone refuses.
 */
export function bindBlock(form: FormSpec | null, quote: WorkbenchAppQuote): string | null {
  if (quote.bound_option !== null) return `${quote.reference}/${quote.bound_option} is bound already`
  if (quote.term > 1 && quote.earliest_inception === null) return `Bind an option of term ${quote.term - 1} first`
  const [inception, expiry] = [QUOTE_DETAILS.inception_date, QUOTE_DETAILS.expiry_date]
  const missing = [inception, expiry].filter((name) => !quote.details[name]).map((name) => detailLabel(form, name))
  if (missing.length > 0) return `The quote has no ${missing.join(" or ")}: amend it first`
  // ISO dates, which sort as the days they are.
  const [from, to] = [String(quote.details[inception]), String(quote.details[expiry])]
  if (from > (form === null ? to : lastDay(form, to))) {
    return `The quote's ${detailLabel(form, inception)} is ${from > to ? "after" : "on"} its ${detailLabel(form, expiry)}: amend it first`
  }
  if (quote.earliest_inception !== null && from < quote.earliest_inception) {
    return `The quote's ${detailLabel(form, inception)} is before ${dayText(quote.earliest_inception)}, the first day the term before it does not cover: amend it first`
  }
  return null
}
