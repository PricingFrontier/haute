# The Underwriter App

Underwriters fill in quotes in an app of their own, separate from the Haute editor. The sheets look as they do in [Preview](preview.md), with none of the editor around them, and the pipeline packed into the app prices the quotes. Underwriters save and manage their quotes there too. The app keeps them in its quote store, a database ([Quote Store](../workbench-deployment/database/quote-store.md)).

Trying the app on your machine, hosting it, releasing it and where its quotes are kept are covered in [Workbench Deployment](../workbench-deployment/index.md).

The bar at the top names the release and, beside it, the environment the app keeps its quotes in. Every app but production's (the dev and staging apps, and the app you try on your machine) has a thin red border round the page, so nobody takes it for the one underwriters quote in.

---

## The Quotes page

The app opens on the Quotes page. On the left are **My work** (the quotes with you), **Team** and **Archived**. Also on the left are the stages of the list on screen, **Draft**, **Final** and **Bound**, each with its count. An app that prices [MTAs and cancellations](#mtas-and-cancellations) has their stages too, **Quote** and **Actioned**.

Each row shows:

- the quote's reference and option (`ABC-1/2`);
- its quote name (or its insured when it has no name, or its reference and option when it has neither);
- its insured, broker and inception date, under the labels the sheets give them;
- its stage, with **MTA** or **Cancellation** before it when it is one;
- under **Validation**, a green tick when the quote as last saved passes every check, and a red cross when it doesn't.

To find a quote:

- The search matches every word you type against the reference (however its letters are cased), the quote name, insured and broker. `ABC-1/2` finds that option alone.
- Pressing `/` jumps to the search.
- In **Team** you can narrow the list to who a quote is with, and order it by when it was saved, by **Quote reference** (A to Z, each reference's options in order) or by its insured.
- The list, the search and the order are in the page's address, so a link or Back returns to the same list.

Each row has **Read**, **Edit** and an **Actions** menu; clicking the row itself opens nothing.

- **Read** opens the quote to look at it, changing nothing.
- **Edit** opens it to work on it. One person edits a quote at a time: **Edit** on a quote someone else is editing says who, and **Read** still opens it. A quote is free again as its editor leaves it, or a few minutes after their page closes.

The **Actions** menu holds what you do to the quote as a whole:

| Action | What it does |
|---|---|
| **Duplicate**, **Renew** | Open the [New quote](#new-quote) window over the list, filled from the quote as it is saved, its name included, with the reference blank. For a renewal, **is_renewal** is ticked. Key the new reference and **Create**. Once an option of the reference is [bound](#binding-a-quote), only the policy as it now stands can be renewed |
| **Create alternative** | Opens the window filled from the quote with its reference already in place. **Create** makes a new option under that reference (`ABC-1/2` from `ABC-1/1`) and opens it. Greyed out while an option of the reference is bound. An alternative of an MTA is another MTA of the same policy |
| **MTA**, **Cancel policy** | Make a [mid-term adjustment or a cancellation](#mtas-and-cancellations) of a bound policy. In an app that prices them |
| **Archive** | Takes the quote out of the lists; it opens read only until restored. You can undo it from the message it shows, and in **Archived**, **Restore** brings it back. An archived quote is restored from this menu only. A bound quote and an actioned change can't be archived |
| **Copy link** | Copies the quote's address |

A quote made from another is linked to it.

### New quote

**New quote** (or `N`) opens a window over the list asking for the quote's reference and the quote details your underwriters type: its name, insured, broker, inception and expiry dates, and whether it is a renewal. They are labelled and checked as on the sheets, and start with the columns' defaults.

- The reference is up to 40 characters, without `/` (which the app puts before the option), and isn't `.` or `..`. It is kept as you key it, so `ABC-1` and `abc-1` are two references. A reference already in use is refused, naming the quote that holds it, with **Open it**.
- The quote's name must be keyed too, as it can't be changed once the quote is made. Any other detail the analyst made required can be left empty here: the quote asks for it when it is marked final.
- **Create** makes the quote, a **Draft** holding what you keyed, and opens it. One left with nothing more typed stays a **Draft** until archived.
- **Cancel** or Escape closes the window and makes nothing.
- If the answer is lost while the quote is being made, the window offers **Try again**, which sends exactly what was sent the first time. If you close the window instead, the app keeps what was sent. The next time the app opens in that tab, it offers the quote back, with **Try again** or **Discard**. So a quote is never made twice.

## A quote

A quote opens at its own address: read only from **Read** (with **Save** greyed out), or held as yours from **Edit**. A new quote opens to edit. **← Quotes** returns to the list as you left it.

While you edit a quote, the app holds it for you, and nobody else can save or change it.

- If your page stops renewing its hold, say after the laptop slept, and someone else starts editing, your page turns read only and names them. What you typed is kept in the browser.
- If someone else is editing the quote, **Try again** takes it once they have left.
- The app keeps these holds in its memory, so a restart frees every quote.

The bar holds the quote's reference and option (`ABC-1/2`), its name (its `quote_name`, given in the New quote window and never changed after), its stage, and:

| Button | What it does |
|---|---|
| **Save** | Saves the quote with its price ([Saving a quote](#saving-a-quote)) |
| **Mark final** | Makes the quote the final quotation, once it is saved with a price of the running release and passes every check the analyst set: required columns, ranges, allowed values and validations ([Validation](preview.md#validation)). Until then it is greyed out, and **Validation** lists what fails |
| **Bind** | On a final quote: makes it the bound quote of its reference ([Binding a quote](#binding-a-quote)) |
| **Endorse** | On a final quote, a bound quote or an actioned MTA: changes its wording at the agreed price ([Endorsing a quote](#endorsing-a-quote)) |
| **Action** | On an MTA or a cancellation, in **Mark final**'s place: makes the change to the policy ([MTAs and cancellations](#mtas-and-cancellations)). It is greyed out for the same reasons as **Mark final** |
| **Validation** | Outlined green while the quote on the sheets passes every check, and red, with the number failing, while it fails any. Press it to list what fails. It reads what is on the sheets now, saved or not |
| **History** | The handover note, the quotes it came from or that were made from it, and what was done to the quote, by whom and when, with the reasons given for amending it or undoing it, and what each endorsement changed. The handover note is what a colleague picking the quote up should know: type it under **Note** and press **Save note** |

A final quote can't be saved until someone amends it. On a final quote, **Amend** takes the place of **Mark final**. It asks for a reason and takes the quote back to **Draft**. The quote's next save replaces the final quotation.

Beneath the bar are:

- who saved the quote and when
- where it came from
- who it is with, which you can change

Assigning, archiving, restoring, marking final, amending, binding and actioning a quote, and undoing either of the last two, change those details alone: its values and price are kept. **Activity**, under **History**, shows when it moved.

### Saving a quote

The quote is priced as you enter it, as Preview prices the sample, with no **Price** to press and no **Clear**. A quote opened to edit is priced again when it was saved unpriced, or priced on another release.

- **Save** (or Ctrl+S) waits for that pricing and keeps the quote with its price, or without one when it couldn't be priced (the bar says why). The app prices it again as it saves, and says so if the results it keeps changed.
- A save replaces what the quote held, so to keep an offer as it stood, duplicate the quote from the Quotes page first.
- A save is refused only when a value isn't of its column's type, naming each one. A required value left empty, or a value outside its range, saves.
- The app never shows underwriters whether a quote is priced: what they see is whether it is final.

A quote opens on the sheets of the release the app is running, whichever release it was saved on. In a table with [a row for each value](schema.md#a-row-for-each-value), a row whose value the running release no longer allows is left off the sheets, and the app names it as having no place on them.

### Binding a quote

When the insured takes a final quote up, press **Bind**. The quote becomes **Bound**: the policy as it was sold, with the values and price it was marked final with.

- It needs an inception date and an expiry date, in that order. If one is missing, **Bind** is greyed out: amend the quote, fill the date in and mark it final again.
- One option of a reference is bound at a time. While one is, no other option can be bound or renewed, and no alternative of a quote can be made under the reference. Options already there can still be saved and marked final.
- A bound quote can't be saved, amended or archived. You can still assign it, write its note, run its Exports, [endorse](#endorsing-a-quote) it, duplicate it, renew it and make an MTA or a cancellation of it.

If a quote was bound by mistake, **Undo bind**, in **Amend**'s place, takes it back to **Final** and asks for a reason. It is refused while the quote has a renewal, an MTA or a cancellation that isn't archived, naming it.

### Endorsing a quote

An endorsement changes a quote's wording, such as an address or a clause, and leaves the price as it was agreed. You can endorse a final quote, a bound quote and an actioned MTA. To charge for a change, make an [MTA](#mtas-and-cancellations) instead.

1. Open the quote with **Edit** and press **Endorse**. Its sheets take typing again, and the bar says **Endorsing**.
2. Type what changes. The prices on the sheets stay as they are.
3. In the bar, give the **Effective date**: any day from the policy's inception to its expiry, and no earlier than the last endorsement's or, on an MTA, the MTA's own.
4. Press **Apply** (or Ctrl+S). **Cancel** leaves the quote as it was.

If your changes would move the price or fail a validation, or the quote can't be priced to find out, the app lists what differs before it changes anything. Give a reason and press **Apply** to go ahead at the agreed price, or **Cancel** to go back to the sheets.

- **What stays as it is.** The quote's name and its inception and expiry dates can't be endorsed. In a grid whose rows have prices you can change the cells, but not add or delete rows or change their index: a priced item added or taken off is an MTA. Imports and Exports are off until you apply or cancel.
- **From when.** The quote holds the new wording at once, whatever the effective date. **History** shows the date, who endorsed it, why, and each value before and after.
- **What it puts out of date.** An MTA or a cancellation of the policy still at **Quote** was made from the old wording, so an endorsement puts it out of date. A notice names each one before you apply.
- **Only the policy as it now stands.** Once a policy has an actioned MTA, endorse that and not the quote it was made from. A final quote can't be endorsed while another option of its reference is bound.
- **To correct one,** endorse the quote again. An endorsement has no undo.

### MTAs and cancellations

A mid-term adjustment (MTA) changes a bound policy from a day, and a cancellation ends it on a day. The app offers both once the pipeline prices them ([MTAs and Cancellations](mtas-and-cancellations.md)).

1. On the policy's row on the Quotes page, choose **Actions**, then **MTA** or **Cancel policy**. Start from the policy as it now stands: the bound quote or, once it has been changed, its latest actioned MTA. On any other row both are greyed out.
2. Key the **Effective date**, any day from the policy's inception to its expiry. After an MTA or an endorsement, the next change can't be dated before it. A cancellation needs its **Cancellation reason** too, and can take a **Cancellation fee**.
3. **Create** makes the change the policy's next option (`ABC-1/2` from `ABC-1/1`), at the stage **Quote**, and opens it.
4. For an MTA, type what changes. The price is the price of the change. **Save** keeps it, as it does a quote.
5. When the insured agrees, press **Action**. The change becomes **Actioned**, and the policy now stands as it says.

| | What you can type |
|---|---|
| **MTA** | Everything but the inception date, the expiry date and the quote's name |
| **Cancellation** | Its effective date, its reason and its fee |

- **Several at once.** A policy can have any number of changes at **Quote**, such as two versions of an MTA for the insured to choose from. Once one is actioned, or the policy is endorsed, the others are out of date: they open read only, and a notice says what was done. Make the change again from the policy as it now stands, or archive it.
- **An actioned change** can't be saved or archived. You can still assign it, write its note and run its Exports, and renew the policy from it. You can also endorse an actioned MTA, or make the next change from it. A cancelled policy takes no other change.
- **Undo action**, in **Action**'s place, takes a change actioned by mistake back to **Quote** and asks for a reason. Changes are undone last first: it is refused while a later change, or a renewal, that isn't archived was made from this one, naming it.

### When someone else saved it

If a colleague saves a quote while you have it open, your save is refused. The message names who saved it, and your values are kept. You can then:

- open the newest; or
- save yours as a new quote, keying its reference in the window filled from your values. It opens and prices as a duplicate does, and **Save** keeps its price.

If your save's answer was lost and a colleague saved the quote after it landed, the app says your save was made and offers the newest.

Values you haven't saved, or an endorsement you haven't applied, are kept in the browser and offered back when you open the quote again, and leaving with them asks first.
