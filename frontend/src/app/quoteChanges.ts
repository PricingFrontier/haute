/**
 * The changes made of a quote besides a save (specs/workbench), alike on its own page and on its
 * policy's: what each that is asked about first asks, and says once it is made, and any change
 * sent, a Bind, an Action or an Undo once.
 */
import { changeAppQuote, changeAppQuoteOnce, fetchAppPolicy, type KeyedQuoteChange, type PlainQuoteChange, type QuoteChange, type QuoteChangeFields } from "../api/app"
import { contentWithout, memoryHold, sendHeld } from "../api/keyedWrites"
import type { WorkbenchAppQuote, WorkbenchAppQuoteChangeResponse } from "../api/types"
import useQuestionStore, { type QuestionAsked } from "../stores/useQuestionStore"
import { dayText } from "../utils/isoDate"
import { ENTRY_DETAILS } from "../utils/quoteIdentity"
import { isClosed, quoteKind, type QuoteOutcome } from "./quoteActions"
import { operationKey, STAGE_LABEL } from "./quoteValues"

/** A change asked about before it is made. */
export type AskedChange = "final" | "amend" | QuoteOutcome | "bind" | "action" | "undo"

interface Asked {
  question: QuestionAsked
  /** That it is made. */
  done: string
  /** That it could not be, before why. */
  failed: string
}

const UNTIL_AMENDED = "It takes no save or bind until someone amends it, giving a reason."

/** What is asked before `change` is made of `quote`, and what is said after. */
export function changeAsked(change: AskedChange, quote: WorkbenchAppQuote): Asked {
  const { label } = quote
  switch (change) {
    case "final":
      return {
        question: { title: `Mark ${label} final?`, text: "It becomes the final quotation, and takes no save until someone amends it, giving a reason.", confirm: "Mark final" },
        done: `${label} is final`,
        failed: `Could not mark ${label} final`,
      }
    case "amend":
      return {
        question: {
          title: `Amend ${label}?`,
          text: isClosed(quote.stage) ? "It goes back to draft, to be changed or marked final." : "It goes back to draft, and its next save replaces the final quotation.",
          confirm: "Amend",
          reason: { label: "Why it is being amended" },
        },
        done: `${label} is a draft again`,
        failed: `Could not amend ${label}`,
      }
    case "declined":
      return {
        question: { title: `Decline ${label}?`, text: UNTIL_AMENDED, confirm: "Mark declined", reason: { label: "Why it is declined" } },
        done: `${label} is declined`,
        failed: `Could not decline ${label}`,
      }
    case "not_taken_up":
      return {
        question: { title: `Mark ${label} not taken up?`, text: UNTIL_AMENDED, confirm: "Mark not taken up", reason: { label: "Why it was not taken up" } },
        done: `${label} is marked not taken up`,
        failed: `Could not mark ${label} not taken up`,
      }
    case "bind":
      return {
        question: {
          title: `Bind ${label}?`,
          text: `It becomes the bound quote of ${quote.reference}, its values and price kept as they are. No other option of its term can then be bound or renewed.`,
          confirm: "Bind",
        },
        done: `${label} is bound`,
        failed: `Could not bind ${label}`,
      }
    case "action": {
      const from = dayText(String(quote.details[ENTRY_DETAILS.effective_date]))
      return {
        question: {
          title: `Action ${label}?`,
          text:
            quoteKind(quote) === "cancellation"
              ? `It cancels the policy from ${from}, its values and price kept as they are. The policy then takes no other change.`
              : `It changes the policy from ${from}, its values and price kept as they are. Any other MTA or cancellation at quote is then out of date.`,
          confirm: "Action",
        },
        done: `${label} is actioned`,
        failed: `Could not action ${label}`,
      }
    }
    case "undo": {
      const [done, stage, back] = quote.stage === "bound" ? ["bind", "final", "final"] : ["action", "quote", "at quote"]
      return {
        question: { title: `Undo the ${done} of ${label}?`, text: `It goes back to ${stage}, its values and price kept as they are.`, confirm: `Undo ${done}`, reason: { label: "Why it is being undone" } },
        done: `${label} is ${back} again`,
        failed: `Could not undo the ${done} of ${label}`,
      }
    }
  }
}

/** Ask `question`: what the change it is of sends, its reason where it asks for one, or null for no. */
export async function askChange(question: QuestionAsked): Promise<QuoteChangeFields<AskedChange> | null> {
  const given = await useQuestionStore.getState().ask(question)
  if (given === null) return null
  return question.reason === undefined ? {} : { reason: given.reason }
}

/** A change made once, as it is sent under its operation key. */
interface KeyedChange {
  change: KeyedQuoteChange
  reference: string
  option: number
  version: number
  fields: QuoteChangeFields<KeyedQuoteChange>
  operation: string
}

const isKeyed = (change: QuoteChange): change is KeyedQuoteChange => change === "bind" || change === "action" || change === "undo"

/** A hold for one keyed change. */
const changeHold = () => memoryHold<KeyedChange>((made) => made.operation, (made) => contentWithout(made, "operation"))

/** The hold of the keyed change sent last, which may have landed unanswered. */
let heldChange = changeHold()

/**
 * Send `change`, a Bind, an Action or an Undo, once: asked for again as it was after its answer was lost,
 * it goes under the key it was first sent under. Anything else, another quote or version among
 * them, goes under a key and a hold of its own, the one before left to its own: each names the
 * version it is made on, so of two over one version the server takes one, and an answer come
 * late to the first lets go of nothing of the second's.
 */
function changeOnce(asked: Omit<KeyedChange, "operation">): Promise<WorkbenchAppQuoteChangeResponse> {
  const held = heldChange.held()
  const made = { ...asked, operation: operationKey() }
  const again = held !== null && heldChange.content(held) === heldChange.content(made)
  if (!again) heldChange = changeHold()
  return sendHeld(heldChange, again ? held : made, (made, ticket) =>
    changeAppQuoteOnce(made.reference, made.option, made.change, made.version, made.fields, made.operation, ticket))
}

/** Send `change`, with its `fields`, of `quote` as it was at `version`. */
export function sendChange<C extends QuoteChange>(change: C, { reference, option }: Pick<WorkbenchAppQuote, "reference" | "option">, version: number, fields: QuoteChangeFields<C>): Promise<WorkbenchAppQuoteChangeResponse> {
  return isKeyed(change)
    ? changeOnce({ change, reference, option, version, fields: fields as QuoteChangeFields<KeyedQuoteChange> })
    : changeAppQuote(reference, option, change as PlainQuoteChange, version, fields as QuoteChangeFields<PlainQuoteChange>)
}

/**
 * Archive every entry under `reference` that is not, answering each as it then is: none while one
 * still open is past Draft, as the entries stand now. One refused leaves those before it archived.
 */
export async function archiveAll(reference: string): Promise<WorkbenchAppQuote[]> {
  const entries = (await fetchAppPolicy(reference)).entries.filter((entry) => !entry.archived)
  const past = entries.find((entry) => entry.stage !== "draft" && !isClosed(entry.stage))
  if (past !== undefined) throw new Error(`${past.label} is ${STAGE_LABEL[past.stage].toLowerCase()}`)
  const archived: WorkbenchAppQuote[] = []
  for (const entry of entries) archived.push((await changeAppQuote(reference, entry.option, "archive", entry.version, {})).quote)
  return archived
}

/** Restore `quotes`, as `archiveAll` answered them. */
export async function restoreAll(quotes: readonly WorkbenchAppQuote[]): Promise<void> {
  for (const quote of quotes) await changeAppQuote(quote.reference, quote.option, "restore", quote.version, {})
}
