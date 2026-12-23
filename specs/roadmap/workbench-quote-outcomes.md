# Declined and Not taken up

The specification of the first slice of [WB-13](workbench.md#wb-13--managing-quotes-in-the-underwriter-app),
asked for by the product owner on 23 December 2026. Nothing here is built. When it is, these
rules move into the [workbench specification](../workbench/high-level.md) in the same change and
this file goes.

## What an underwriter gets

A quote that will never be bound can say how it ended:

| | Declined | Not taken up |
|---|---|---|
| What it says | The insurer will not offer the risk | The client did not take what was offered |
| Marked from | Draft or final | Final, as a draft was never offered |

Both are the same in every project. Each option is marked on its own, with a reason, and **Amend**
takes either back to draft.

## The stages

`quote_details.stage` takes two more values, `declined` and `not_taken_up`, beside `draft`, `final`
and `bound`. The column is text of 20 characters with no list of values in the database, so no
table changes and no SQL is run. Together the two are the *closed* stages. An MTA or a cancellation
is never at one: at quote, it is archived.

A closed quote keeps everything it held: its values, its prices, the release that priced it, and
what `validation_passed` said. Closing it prices nothing and makes no check, so a draft can be
declined with fields empty, unpriced, or priced on an earlier release.

## What each stage takes

The two columns the table of stages gains (The store, in the workbench specification). The other
columns stay as they are, but for the two new rows.

| Action | Draft | Final | Bound | Quote, actioned | Declined | Not taken up |
|---|---|---|---|---|---|---|
| Mark declined | Yes | Yes | No | No | No | No |
| Mark not taken up | No | Yes | No | No | No | No |
| Save | | | | | No | No |
| Mark final | | | | | No | No |
| Amend | | | | | Yes | Yes |
| Bind | | | | | No | No |
| Endorse | | | | | No | No |
| MTA, Cancel policy | | | | | No | No |
| Create alternative | | | | | Yes | Yes |
| Duplicate | | | | | Yes | Yes |
| Renew | | | | | Yes | Yes |
| Export | | | | | No | Yes |
| Archive | | | | | Yes | Yes |
| Assign, handover note | | | | | Yes | Yes |

- **Beside a bound option.** The other options of its term can still be marked either. What a bound
  option rules out for the rest of its term (Create alternative and Renew among them) it rules out
  for a closed one too.
- **A bound quote** is marked neither. A policy the client never took up is cancelled from
  inception ([its own specification](workbench-change-charges.md#cancelled-from-inception)).
- **Amend** takes a closed quote back to draft, giving a reason, as it does a final one. It is marked
  final again before it is bound, by the rules Mark final has: as it stands while its price is of the
  running release and passes its checks, else saved first.
- **Export.** One not taken up holds what was offered, so it exports as a final quote does. One
  declined may never have been final, so it does not.
- **Undo bind.** A closed option of the next term, or a closed quote renewed under another
  reference, still stops the bound quote it was renewed from being undone, until it is archived, as
  any other does.
- **Archived**, a closed quote keeps its stage, and is restored to it.

## Closing a quote

`QuoteBook.record_outcome(reference, option, *, outcome, version, actor, reason)`, where `outcome` is
`declined` or `not_taken_up`, makes one compare-and-swap through `_change`, as `amend` does: the
stage set to the outcome, `archived` false, and `stages` those the outcome is marked from. The
reason is stripped, and a blank one is refused with "Give a reason for declining it." or "Give a
reason for marking it not taken up.".

Two routes, `POST /api/app/quotes/{reference}/{option}/declined` and `/not_taken_up`, take
`WorkbenchAppQuoteAmend`'s body, the version and the reason, and answer as every other change of a
quote does. They need the edit role and are refused (409) while someone else is editing the quote,
as every other is.

`amend` takes `declined` and `not_taken_up` beside `final`.

*Refusals*, in the order they are found, each writing nothing:

| When | Said |
|---|---|
| The quote has moved past the version | As for every other change, naming who and when |
| Archived | "ABC-1/2 is archived: restore it to change it." |
| An MTA or a cancellation | "ABC-1/2 is an MTA: archive it instead." |
| Bound | "ABC-1/2 is bound: undo that, giving a reason, to change it." |
| A draft marked not taken up | "ABC-1/2 was never marked final, so it was never offered." |
| Closed already | "ABC-1/2 is declined: amend it, giving a reason, to change it." |

The last is also what a save, a Mark final and a Bind of a closed quote say.

*The history.* `haute_activity.action` takes `declined` and `not_taken_up`, each row with its
reason. The quote's answer (`WorkbenchAppQuote`) gains `closed_by`, `closed_at` and
`closed_reason`, from the row that closed it, null at any other stage. One not taken up still says
who marked it final and when.

## The lists

- **Status.** `PolicyStatus` takes `declined` and `not_taken_up`. A reference led by a closed quote
  has that status, and the Quotes page lists both statuses with their counts after Cancelled.
- **In progress.** A closed quote is not, so it leaves My work and the row's list of what is in
  progress. All policies still lists its reference.
- **The leading entry.** While no option of a reference is bound, it is the option saved last of
  those not archived and not closed; where every one not archived is closed, the one saved last of
  those; and an archived one only where all are. A closed quote so never hides one still open. A
  term with a bound option is led as it is now, so a renewal not taken up under its policy's
  reference leaves the policy Bound.
- **A term's head** on the policy's page, while none is bound, takes its dates from the same option.
- **The impact report** asks production for actioned, bound and final quotes, so it leaves closed
  ones out.

## The pages

- **The row's Actions** gain **Mark not taken up** and **Mark declined**, after Bind, always listed
  and off with the reason where the entry takes neither: "Only a quote is declined" on an MTA or a
  cancellation, "ABC-1/2 is bound", "Mark it final first", "ABC-1/2 is declined already". Mark
  final and Bind are off on a closed one: "ABC-1/2 is declined: amend it first".
- **The question** each opens, on the page it was pressed on, as Amend's does:

  | | Title | Text | Reason |
  |---|---|---|---|
  | Mark declined | Decline ABC-1/2? | It takes no save or bind until someone amends it, giving a reason. | Why it is declined |
  | Mark not taken up | Mark ABC-1/2 not taken up? | It takes no save or bind until someone amends it, giving a reason. | Why it was not taken up |

- **The stage** reads **Declined** or **Not taken up** wherever a stage shows, in the muted look
  Archived has.
- **The quote's own page** opens read only, and its bar has Amend in place of Save. Beneath the bar:
  "Declined by A. Patel on 4 January 2027: outside our appetite."
- **The history** says "marked it declined" or "marked it not taken up", with the reason.

## For the docs

- `docs/building-the-workbench/underwriter-app.md`: how a quote ends, and the two statuses.
- `docs/workbench-deployment/database/reading-quotes.md`: the two values of **stage**, and a query
  counting the quotes bound, declined and not taken up by broker, with the reasons from
  `haute_activity`.
- The same page: a release from before this reads neither value and lists such a quote as Bound, so
  going back to one means setting those quotes to `final` or `draft` with SQL first.

## Set aside

- **A column of its own for the outcome**, beside the stage: two columns could disagree, and every
  rule that goes by stage would have to read both.
- **An Undo back to final.** Amend is there already, and the menu is long.
- **A list of reasons to pick from**; marking every option of a quote at once; and closing a quote
  by itself once it is some days old. Each waits until it is asked for.

## Tests

1. A draft is declined, and a final quote declined and marked not taken up, each with its reason in
   the history and in the quote's answer; without a reason each is refused with nothing written.
2. A draft marked not taken up, a bound quote, an MTA, an archived quote and a closed one are each
   refused with the words above.
3. A closed quote takes no save, Mark final, Bind or Endorse, and takes Amend, an alternative, a
   duplicate, a renewal, an archive, an assignee and a note. Amended, it is marked final and bound
   with no save while its price is of the running release, and not until one when it is not.
4. With one of two options declined, the reference is listed by the other, whichever was saved
   last; with both, as Declined; with one not taken up and the other archived, as Not taken up.
5. With one option bound, the other is marked not taken up and the reference still reads Bound. A
   renewal not taken up leaves its policy Bound, and undoing the policy's bind names the renewal.
6. A closed quote is in no one's My work, and each status's count is of what it lists, on SQLite,
   SQL Server and PostgreSQL.
7. One not taken up exports; one declined does not, saying why.
8. Two underwriters closing one quote at one version: one is taken, the other told who came first.
9. On the page, each Actions item is on, or off with its reason, at every stage and for each type.
