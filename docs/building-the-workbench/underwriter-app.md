# The Underwriter App

Underwriters fill in quotes in an app of their own, separate from the Haute editor. The sheets look as they do in [Preview](preview.md), with none of the editor around them, and the pipeline packed into the app prices the quotes. Underwriters save and manage their quotes there too. The app keeps them in its quote store, a database ([Quote Store](../workbench-deployment/database/quote-store.md)).

Trying the app on your machine, hosting it, releasing it and where its quotes are kept are covered in [Workbench Deployment](../workbench-deployment/index.md).

The bar at the top names the release and, beside it, the environment the app keeps its quotes in. Every app but production's (the dev and staging apps, and the app you try on your machine) has a thin red border round the page, so nobody takes it for the one underwriters quote in.

---

## The Quotes page

The app opens on the Quotes page, one list of every reference. Each is in it once, however many options, MTAs and cancellations are under it. On the left you choose what the list shows, each with its count:

- **Status**: press **Draft**, **Final**, **Bound**, **Cancelled**, **Declined**, **Not taken up** or **Archived** to show it, and again to hide it, as many as you like. Those showing are highlighted in blue, the first three when the page opens. A reference is under **Archived**, and no other, once everything in it is archived.
- **My work**: press it to see only the references with something in progress that is with you.

Each row shows:

- the reference;
- its quote name (or its insured when it has no name, or its reference and option when it has neither);
- its insured, broker and inception date, under the labels the sheets give them;
- its status. A policy shows as **Cancelled** as soon as its cancellation is actioned, one that never began as **Cancelled from inception**, and a [renewal](#renewing-a-policy) bound for the next term as **Renewed from 1 Jan 2027**. One with everything in it archived shows as **Archived** instead;
- under **In progress**, each quote, MTA and cancellation still to be finished, and who it is with (**Option 2 · You**, or **MTA, option 3 · You**). One in another term than the row's says which (**Term 2, Option 4 · You**);
- under **Saved**, the date and time anything in it was last saved, in your browser's language and time zone, and by whom.

A bound policy's row reads from the policy as it now stands. Before anything is bound, it reads from the option saved last, passing over any [declined or not taken up](#a-quote-that-wont-be-bound) while another is still open.

To find a policy:

- The search matches every word you type against the reference (however its letters are cased), the quote name, insured and broker. `ABC-1/2` finds the reference holding that option.
- Pressing `/` jumps to the search. It looks in the statuses that are showing. The counts say what it finds in the others.
- You can narrow the list to who has something in progress, and order it by when it was saved, by **Quote reference** (A to Z) or by its insured.
- What is showing, the search and the order are in the page's address, so a link or Back returns to the same list.

**Open** opens the policy's page; clicking the row itself opens nothing.

**Archive**, the box, puts away a reference still at **Draft**, with every option under it, and a [new quote](#new-quote) can then use the reference. You can undo it from the message it shows, or press **Archived**, open it and press **Restore**. It is greyed out, saying why, once anything under the reference is final or bound.

## The policy's page

A policy's page shows everything under one reference, before it is bound and after. At the top are its reference, its status, and its insured and broker. Beneath is a table for each term, the newest first, headed by the term's dates. It lists the term's options, MTAs and cancellations in the order they were made.

Each option has a row for every step it has been through, such as **Draft**, **Final** and **Bound**, so you can follow its history down the page. The last of its rows is how it stands now, with its buttons. The fainter rows above it are how it stood before.

An MTA or a cancellation has one row, which goes from **Quote** to **Actioned**. When it was made, actioned or undone is in its own **History**.

Every row shows:

- its option number, and its transaction type: **Quote**, **MTA** or **Cancellation**;
- its stage, or **Archived** in its place once it is archived. If it was reopened, amended, undone or closed, that and the reason are beside it;
- its [full-term premium, premium charged and total charged](#premiums-at-each-step);
- the date and time the step was taken, in your browser's language and time zone, and by whom. While it is still being worked on, that is its last save.

The last row also shows:

- whether it is out of date, and the day it takes effect;
- under **Validation**, **Pass** in green when it passes every check as last saved, or how many it fails in red, such as **2 Fails**;
- who it is with.

A blue border marks the row the policy now stands at: the bound quote or, once it has been changed, its latest actioned MTA or cancellation. Nothing has one until a quote is bound.

The last row of each has these buttons and an **Actions** menu:

- **Copy link**, the chain, copies the quote's address.
- **Archive**, the box, moves the quote off this screen and into the policy's archive; it opens read only until restored. To get it back, undo it from the message it shows, or press **Archive** at the top of the page and then **Restore** on its row. **Back** returns to the quotes in use. A bound quote and an actioned change can't be archived. If a new quote has used the reference since, archive that one before you restore this one.
- **Read** opens the quote to look at it, changing nothing.
- **Edit** opens it to work on it. One person edits a quote at a time: **Edit** on a quote someone else is editing says who, and **Read** still opens it. A quote is free again as its editor leaves it, or a few minutes after their page closes.

The **Actions** menu holds the rest of what you do to a quote. It is the same list for every quote: one the quote can't take as it stands is greyed out, and says why when you point at it. **Mark final**, **Bind**, **Mark not taken up**, **Mark declined**, **Reopen**, **Action** and the two **Undo** actions ask you to confirm on the page you are on. They act on the quote as it was last saved. **Amend** opens the quote, for you to type what changes. [Quote Administration](quote-administration.md) has charts of what each stage takes, and of which action to use.

| Action | What it does |
|---|---|
| **Mark final** | On a draft: makes it the final quotation |
| **Bind** | On a final quote: makes it the policy as sold ([Binding a quote](#binding-a-quote)) |
| **Mark not taken up** | On a final quote: records that the insured didn't take it ([A quote that won't be bound](#a-quote-that-wont-be-bound)) |
| **Mark declined** | On a draft or a final quote: records that you won't offer the risk ([A quote that won't be bound](#a-quote-that-wont-be-bound)) |
| **Reopen** | On a final, declined or not taken up quote: takes it back to draft |
| **Action** | On an MTA or a cancellation at **Quote**: makes the change to the policy ([MTAs and cancellations](#mtas-and-cancellations)) |
| **Amend** | On a final quote, or a recently bound one: changes it, its premium too ([Amending a quote](#amending-a-quote)) |
| **Undo bind**, **Undo action** | Takes a bound quote back to **Final**, or an actioned change back to **Quote** |
| **Renew** | Opens the window to [renew](#renewing-a-policy) the quote. Once an option of the term is [bound](#binding-a-quote), only the policy as it now stands can be renewed |
| **Create alternative** | Opens the window filled from the quote with its reference already in place. **Create** makes a new option under that reference (`ABC-1/2` from `ABC-1/1`) and opens it. Greyed out while an option of the term is bound. An alternative of an MTA is another MTA of the same policy |
| **MTA**, **Cancel policy** | Make a [mid-term adjustment or a cancellation](#mtas-and-cancellations) of a bound policy |

A quote made from another is linked to it.

### Premiums at each step

The three premium columns show the policy's premium at each step, without fees.

| | Full-term premium | Premium charged | Total charged |
|---|---|---|---|
| **Quote** | The quote's | The quote's premium | The same |
| **MTA** | The policy's with the MTA | What the MTA itself charges, or gives back, below 0 | What the policy is charged in all with the MTA |
| **Cancellation** | Empty | What the cancellation gives back, below 0 | What is left of the premium charged |

For example, a marine policy is bound at 10,000, and an MTA with 40% of the term left takes its full-term premium to 12,000. The MTA's row shows a full-term premium of 12,000, a premium charged of 800 and a total charged of 10,800.

What an MTA charges isn't always a share of the change in the full-term premium. It is worked out from the old details priced again on the rates you chose, which can differ from the premium the policy was sold at. The MTA's own page shows [both](#what-it-charges).

### New quote

**New quote** (or `N`) on the Quotes page opens a window over the list asking for the quote's reference and the quote details your underwriters type: its name, insured, broker, inception and expiry dates, and whether it is a renewal. They are labelled and checked as on the sheets, and start with the columns' defaults.

- The reference is up to 40 characters, without `/` (which the app puts before the option), and isn't `.` or `..`. It is kept as you key it, so `ABC-1` and `abc-1` are two references. A reference already in use is refused, naming the quote that holds it, with **Open it**. Once every quote under a reference is archived you can use it again, and the new quote is its next option (`ABC-1/2` after `ABC-1/1`).
- The quote's name must be keyed too, as it can't be changed once the quote is made. Any other detail the analyst made required can be left empty here: the quote asks for it when it is marked final.
- **Create** makes the quote, a **Draft** holding what you keyed, and opens it. One left with nothing more typed stays a **Draft** until archived.
- **Cancel** or Escape closes the window and makes nothing.
- If the answer is lost while the quote is being made, the window offers **Try again**, which sends exactly what was sent the first time. If you close the window instead, the app keeps what was sent. The next time the app opens in that tab, it offers the quote back, with **Try again** or **Discard**. So a quote is never made twice.

## A quote

A quote opens at its own address: read only from **Read** (with **Save** greyed out), or held as yours from **Edit**. A new quote opens to edit. **← Policy** returns to its policy's page, and **← Quotes** from there to the list as you left it.

While you edit a quote, the app holds it for you, and nobody else can save or change it.

- If your page stops renewing its hold, say after the laptop slept, and someone else starts editing, your page turns read only and names them. What you typed is kept in the browser.
- If someone else is editing the quote, **Try again** takes it once they have left.
- The app keeps these holds in its memory, so a restart frees every quote.

The bar holds the quote's reference and option (`ABC-1/2`), its name (its `quote_name`, given in the New quote window and never changed after), its stage, and:

| Button | What it does |
|---|---|
| **Save** | Saves the quote with its price ([Saving a quote](#saving-a-quote)) |
| **Mark final** | Makes the quote the final quotation, once it is saved with a price of the running release and passes every check the analyst set: required columns, ranges, allowed values and validations ([Validation](preview.md#validation)). Until then it is greyed out, and **Validation** lists what fails |
| **Bind** | On a final quote: makes it the policy as sold ([Binding a quote](#binding-a-quote)) |
| **Reopen** | On a final, declined or not taken up quote, in **Mark final**'s place: takes it back to draft, giving a reason, so it can be changed and priced again |
| **Amend** | On a final quote, or a recently bound one: changes it, its premium too ([Amending a quote](#amending-a-quote)) |
| **Action** | On an MTA or a cancellation, in **Mark final**'s place: makes the change to the policy ([MTAs and cancellations](#mtas-and-cancellations)). It is greyed out for the same reasons as **Mark final** |
| **Validation** | Outlined green while the quote on the sheets passes every check, and red, with the number failing, while it fails any. Press it to list what fails. It reads what is on the sheets now, saved or not |
| **History** | The handover note, the quotes it came from or that were made from it, and what was done to the quote, by whom and when, with the reasons given for reopening it, undoing it, closing it or amending it, and what each amendment changed. The handover note is what a colleague picking the quote up should know: type it under **Note** and press **Save note** |

A final quote can't be saved. To change it and leave it **Final**, [amend](#amending-a-quote) it. To work on it as a draft again, press **Reopen**, which asks for a reason. The quote's next save then replaces the final quotation.

Beneath the bar are:

- who saved the quote and when
- where it came from
- who it is with, which you can change

Assigning, archiving, restoring, marking final, reopening, binding and actioning a quote, and undoing either of the last two, change those details alone: its values and price are kept. **Activity**, under **History**, shows when it moved.

### Saving a quote

The quote is priced as you enter it, as Preview prices the sample, with no **Price** to press and no **Clear**. A quote opened to edit is priced again when it was saved unpriced, or priced on another release.

- **Save** (or Ctrl+S) waits for that pricing and keeps the quote with its price, or without one when it couldn't be priced (the bar says why). The app prices it again as it saves, and says so if the results it keeps changed.
- A save replaces what the quote held, so to keep an offer as it stood, use **Create alternative** on its policy's page first and work on the new option.
- A save is refused only when a value isn't of its column's type, naming each one. A required value left empty, or a value outside its range, saves.
- The app never shows underwriters whether a quote is priced: what they see is whether it is final.

A quote opens on the sheets of the release the app is running, whichever release it was saved on. In a table with [a row for each value](schema.md#a-row-for-each-value), a row whose value the running release no longer allows is left off the sheets, and the app names it as having no place on them. To make or save an MTA, restore the missing value in the release first. You can still cancel the policy. The app keeps every stored cover, including any missing from the grid, and works out the refund from the policy you sold.

The app also names a row of a **Numbered** table that the running release leaves with nothing to show. That happens when all the row held was its index, before you made it **Numbered**, or a field you have since made an output. A save or a renewal leaves such a row out, and an MTA neither charges nor refunds anything for it. To avoid it, [keep what the index held](../workbench-deployment/database/changes.md#making-an-index-numbered) as you release the change.

### Binding a quote

When the insured takes a final quote up, press **Bind**. The quote becomes **Bound**: the policy as it was sold, with the details and price of the final quote.

- It needs an inception date and an expiry date, in that order. If one is missing, **Bind** is greyed out: [amend](#amending-a-quote) the quote and fill the date in.
- One option of a term is bound at a time. While one is, no other option of it can be bound or renewed, and no alternative of a quote can be made in it. Options already there can still be saved and marked final.
- A bound quote can't be saved or archived. You can still assign it, write its note, run its Exports, renew it and make an MTA or a cancellation of it. You can also [amend](#amending-a-quote) it for the first 30 days, unless your project sets another number.

If a quote was bound by mistake, **Undo bind** takes it back to **Final** and asks for a reason. It is refused while the quote has a renewal, an MTA or a cancellation that isn't archived, naming it. Undo one that is bound or actioned before you archive it.

### A quote that won't be bound

Record how a quote ended from **Actions** on its policy's page:

| | When | On |
|---|---|---|
| **Mark declined** | You won't offer the risk | A draft or a final quote |
| **Mark not taken up** | The insured didn't take what you offered | A final quote |

A reason is optional for both actions. The quote and its **History** show any reason you enter. The quote leaves **My work** and keeps its values and price.

- **To carry on with it,** use **Reopen**, giving a reason. It goes back to **Draft**, and can be marked final and bound again.
- **Until then** it can't be saved, marked final or bound. You can still make an alternative or a renewal of it, archive it, assign it and write its note. The Exports of a quote not taken up still run.
- **Each option is marked on its own,** whether or not another option of the quote is bound.
- **An MTA or a cancellation** the insured doesn't go ahead with is archived instead. A bound policy is [cancelled](#mtas-and-cancellations).

### Renewing a policy

1. On the policy's page, press **Renew**.
2. Choose the reference the renewal goes under:

    | | |
    |---|---|
    | **Continue ABC-1** | The renewal keeps the policy's reference. It is the next option under it (`ABC-1/4`), in a new term |
    | **New reference** | The renewal is a policy of its own. Key its reference |

3. Key the new term's inception and expiry dates, change anything else that differs, and press **Create**.

The renewal is a quote like any other: price it, save it, mark it final and bind it. Each term has its own bound quote, MTAs and cancellations, and you can still make an MTA of a term once the next is bound.

- A renewal that keeps the reference can be bound once the term before it has a bound quote. It must start after that term's [last day of cover](schema.md#when-cover-ends) or, if that term was cancelled, on or after the date it was cancelled from.
- You can make several options of a renewal, by renewing again or with **Create alternative**. Once one of them is bound, renew that one.
- A renewal starts from the policy as it stands when you press **Renew**. An MTA actioned after that isn't in it, and the app doesn't say so: before you bind the renewal, type the change into it too, or renew again from the MTA.
- The Quotes page lists the policy by the term it is in, and moves on to the renewal the day it begins.
- **To extend a policy,** renew it under its own reference from the day after its [last day of cover](schema.md#when-cover-ends), for the extra days, and check that the premium is for those days alone. Its own dates change only by [amending](#amending-a-quote) it, to put right dates keyed wrongly.
- A renewal under a new reference is linked both ways: **Renewed to** on the old policy's page and **Renewed from** on the new one's.
- **is_renewal** is ticked on every quote made with **Renew**, and on any option or change made from it. It can't be unticked.

### Putting a mistake right

| What went wrong | What to do |
|---|---|
| A detail of a draft is wrong | Type over it |
| A final or bound quote is wrong, in its details or its premium | **[Amend](#amending-a-quote)** it. Once a bound quote is too old to amend, make an [MTA](#mtas-and-cancellations) |
| An actioned MTA is wrong | **Undo action**, change it and action it again. If anything has been made from it since, make another MTA instead |
| The quote's name is wrong, before it is bound | Press **Create alternative**, key the right name, and archive the wrong one |
| The reference is wrong, before it is bound | Open **Actions** on the right option and choose **Duplicate as new quote**. Enter the right reference, check the draft, then archive the original if you no longer need it |
| The name or the reference of a bound quote is wrong | [**Undo bind**](#binding-a-quote), and put it right as above. It can't be undone while an MTA, a cancellation or a renewal has been made from it |
| A renewal was started with **New quote** | Tick **is_renewal**. To link it to the policy it renews as well, archive it and press **Renew** on that policy instead. You can key the same reference again |
| New business was started with **Renew** | Archive it, and start again with **New quote**. If you keyed a new reference for it, you can key the same one again |
| A quote was marked final, declined or not taken up by mistake | **Reopen** |
| A quote was bound, or a change actioned, by mistake | **Undo bind** or **Undo action** |

For an underwriter to tick **is_renewal** on a quote already made, one of your sheets has to show it.

### Amending a quote

Amending changes a quote that is already final or bound, its premium too, and leaves it **Final** or **Bound**.

- **A final quote** can be amended at any time.
- **A bound quote** can be amended for 30 days after it was bound, unless your project [sets another number](schema.md#how-long-a-bound-quote-can-be-amended). After that, any change to the policy is an [MTA](#mtas-and-cancellations).
- **An actioned MTA** can't be amended. Make another MTA, or undo it if it was wrong.

An amendment has no effective date: what you change stands from the policy's inception. For a change from a later day, make an MTA, which you can do at any time after binding.

1. Choose **Amend** in the quote's **Actions**, or open it with **Edit** and press **Amend**. Its sheets take typing again, and the bar says **Amending**.
2. Type what changes. The quote is priced again as you type.
3. Press **Apply** (or Ctrl+S). **Cancel** leaves the quote as it was.

What happens to the premium depends on your changes:

- **They don't move it.** The quote keeps the premium it has, even if your rates have changed since it was priced.
- **They move it, or the fee.** The app shows the old and the new. Press **Change the premium** or **Keep the premium**, with a reason. The new one is the whole quote, priced again by the release the app is running. If you added or deleted rows in a grid that has prices, the premium can only be changed.

Your changes could also fail a validation, or leave the quote with no price:

- **On a final quote,** the app refuses them, as a final quote passes every check. **Reopen** it to make them.
- **On a bound quote,** the app lists what fails, and you can go ahead with a reason. With no new price, it keeps the premium it has.

What else to know about amending:

- **The policy's dates.** A bound quote's inception and expiry dates can be amended to any it could have been [bound](#binding-a-quote) with. Once the next term is bound, they stand.
- **What can't be amended.** The quote's reference and its name. Exports are off until you apply or cancel.
- **In History.** Who amended it, when and why, each value before and after, and a premium you kept beside what it came to.
- **What it puts out of date.** An MTA or a cancellation of the policy still at **Quote** was made from the old details, so an amendment puts it out of date. A notice names each one before you apply.
- **Once a policy has an actioned MTA,** the quote it was made from can't be amended. Make another MTA.
- **To correct one,** amend the quote again. An amendment has no undo.

### MTAs and cancellations

A mid-term adjustment (MTA) changes a bound policy from a day, and a cancellation ends it on a day. Haute works out what each one charges or refunds ([MTAs and Cancellations](mtas-and-cancellations.md)).

1. On the policy's page, choose **MTA** or **Cancel policy** in **Actions** on the row the policy now stands at: the bound quote or, once it has been changed, its latest actioned MTA.
2. Key the **Effective date**, any day from the policy's inception to its [last day of cover](schema.md#when-cover-ends). It can be before the date of an MTA already made ([MTAs made out of order](mtas-and-cancellations.md#mtas-made-out-of-order)).
    - An MTA also asks for its **Rates basis**, which day's rates to price it on. It starts on **Effective date**.
    - A cancellation needs its **Cancellation reason**, and can take a **Fee**. Tick **Cancelled from inception** for a policy that should never have begun: it needs no date.
3. **Create** makes the change the policy's next option (`ABC-1/2` from `ABC-1/1`), at the stage **Quote**, and opens it.
4. For an MTA, type what changes. [What it charges](#what-it-charges) shows above the sheets as you type. **Save** keeps it, as it does a quote.
5. When the insured agrees, press **Action**. The change becomes **Actioned**, and the policy now stands as it says.

| | What you can type |
|---|---|
| **MTA** | Everything but the inception date, the expiry date and the quote's name |
| **Cancellation** | Its date, its reason, what it refunds, and any [columns you added to `transaction_details`](schema.md#columns-of-your-own) |

An MTA's sheets show the full-term premium. What the change costs the customer is above them.

- **Several at once.** A policy can have any number of changes at **Quote**, such as two versions of an MTA for the insured to choose from. Once one is actioned, or the bound quote is amended, the others are out of date: they open read only, and a notice says what was done. Make the change again from the policy as it now stands, or archive it.
- **An actioned change** can't be saved, amended or archived. You can still assign it, write its note and run its Exports, renew the policy from it and make the next change from it. A cancelled term takes no other change. A renewal of it that is already bound stays bound: cancel that on its own.
- **Undo action**, in **Action**'s place, takes a change actioned by mistake back to **Quote** and asks for a reason. Changes are undone last first: it is refused while a later change, a renewal of it or anything in the next term isn't archived, naming it.

#### What it charges

A panel above the sheets of an MTA or a cancellation shows what it charges, line by line, with the total.

**On an MTA:**

- **Rates basis** has **Inception**, the rates the policy was sold on, and **Effective date**, the rates on the day of the change. Each shows its total, so you can see both before you choose.
- The policy is set out **in date order**: the quote, each MTA made already, and this one, highlighted. Each line shows the policy's premium for the **Full term before** and the **Full term after** it, and the **Charge** from its date, pro rata for the days left.
- **Total to be charged** is what those lines come to. Take off what was **Charged so far**, and the rest is what **This MTA charges**. Below 0, that is a return premium.
- Each line is on the rates its MTA was made at. So **Full term before** can differ from **Full term after** on the line above: when you choose other rates, when the policy was amended and its premium kept, or when the pipeline no longer has the rates it was sold on.
- An MTA dated before one already made takes its place among the lines, and changes the charge of those after it ([MTAs made out of order](mtas-and-cancellations.md#mtas-made-out-of-order)).
- Type the MTA's own fee on its line, which also says what fees the policy was charged so far.
- **What changed** lists everything that differs from the policy as it was.

**On a cancellation:**

- Each line shows what has been **Charged so far** and the **Refund**. The premium's line is **Return premium**.
- **Fee** is what the cancellation itself charges: type it on its line. **Fee refunded** is what goes back of the fees charged before it.
- Fees are kept unless you tick **Refund fees**, which refunds them all. To refund only some, leave it unticked and type what goes back under **Fee**, below 0.
- **Cancelled from inception** refunds everything. It ticks **Refund fees** and clears the cancellation's own fee, and you can change either after.

**To charge or refund a different premium,** type it under **Override**, on the line **This MTA charges** or **Return premium**, and say why. On a cancellation, type what goes back to the customer. Clear it to go back to the amount worked out.

If that line says **Could not be worked out**, type the premium before you press **Action**. The exception is an MTA the pipeline gives no premium for: that has to be put right and priced again ([When an amount can't be worked out](mtas-and-cancellations.md#when-an-amount-cant-be-worked-out)). If the fees refunded couldn't be, untick **Refund fees** and type them under **Fee**, below 0. A warning in the panel tells you something to check, and doesn't stop you ([What the underwriter is warned of](mtas-and-cancellations.md#what-the-underwriter-is-warned-of)).

**History** shows what each save charged, and a premium typed over with its reason.

### When someone else saved it

If a colleague saves a quote while you have it open, your save is refused. The message names who saved it, and your values are kept. You can then:

- open the newest; or
- save yours as a new quote, keying its reference in the window filled from your values. It is priced as it opens, and **Save** keeps its price.

If your save's answer was lost and a colleague saved the quote after it landed, the app says your save was made and offers the newest.

Values you haven't saved, or an amendment you haven't applied, are kept in the browser and offered back when you open the quote again, and leaving with them asks first.
