# What an MTA or a cancellation charges

The specification of [WB-83](workbench.md#wb-83--haute-works-out-what-an-mta-or-a-cancellation-charges),
the rules under In short settled with the product owner on 23 December 2026 and the rest worked out
from them. Nothing here is built. When it is, these rules move into the
[workbench specification](../workbench/high-level.md) in the same change and this file goes.

## In short

- The pipeline prices a policy for its **full term**, the same for a new quote and an MTA. It never
  sees the version before, the days left or the refund.
- The analyst ticks **Premium** on one output column. That is all a project builds.
- On an MTA the underwriter chooses the **effective date** and the **rates**, inception or the
  effective date's. Haute prices the old and the new details on those rates and charges the
  difference for the days left.
- On a cancellation Haute refunds the unused part of the premium in force, or, **cancelled from
  inception**, everything the policy was charged. There is an optional fee.
- Either amount can be **overridden**, with a reason.
- **Previous version** goes.

## The amounts

Every amount is a full-term amount or a charge. A charge is signed: a refund is a negative one.

| Name | What it is |
|---|---|
| days | Expiry date − inception date + 1: the first and last days both count |
| days left | Expiry date − effective date + 1 |
| old, new | What the pipeline prices the version being changed, and the MTA, at for a full term |
| premium in force | The full-term premium the policy stands at after an entry |
| premium charged | What an entry charges, its cancellation fee apart |
| charged so far | The sum of premium charged over the bound and actioned entries of the term, to the version being changed |

| Entry | Premium charged | Premium in force after it |
|---|---|---|
| New quote, renewal | premium, rounded | premium, rounded |
| MTA | (new − old) × days left ÷ days, rounded | before + (new − old), rounded |
| MTA, overridden | What was typed, rounded | before + typed × days ÷ days left, rounded |
| Cancellation | −(before × days left ÷ days), rounded | 0 |
| Cancelled from inception | −(charged so far) | 0 |
| Either cancellation, overridden | −(the refund typed), rounded | 0 |

- **Rounding.** A charge and a premium in force are each rounded once, half away from zero, to the
  premium column's decimal places, and an override before it is put back to a full term. Old and new
  are not. The premium in force is so what the page shows, what the database holds and what the next
  change starts from, and anyone can work a refund out again from it. It costs at most half of the
  last decimal place for each amount rounded.
- **Exact arithmetic.** The sums are made on exact fractions of the numbers as they are written
  (`Fraction(repr(value))`), never on binary floats, so a half is a half. A rounded amount is the
  same number back from a database's double, from JSON and from a file. One module does the sums,
  `src/haute/_workbench_charge.py`; the browser never does, and shows what the server answers.
- **The fee** is `cancellation_fee`, charged as typed and never part of premium charged. A policy's
  cost is the sum of premium charged and cancellation fee over its bound and actioned entries.

### Worked examples

A policy from 1 January to 31 December 2026 costs 12,000: a ferry for 8,000 and a tug for 4,000.
From 8 August 146 of its 365 days are left. The effective date's rates are all 10% higher.

| Change on 8 August | Rates | Old | New | Charged | In force after |
|---|---|---:|---:|---:|---:|
| A second tug, worth 3,000 | Inception | 12,000 | 15,000 | 1,200 | 15,000 |
| The same | Effective date | 13,200 | 16,500 | 1,320 | 15,300 |
| The first tug taken off | Inception | 12,000 | 8,000 | −1,600 | 8,000 |
| The same | Effective date | 13,200 | 8,800 | −1,760 | 7,600 |
| The first tug swapped for its like | Inception | 12,000 | 12,000 | 0 | 12,000 |
| The same | Effective date | 13,200 | 13,200 | 0 | 12,000 |
| The same, 160 typed over it | Effective date | 13,200 | 13,200 | 160 | 12,400 |
| Cancelled | | | | −4,800 | 0 |

After the second tug is added on inception rates, a cancellation the same day refunds 6,000, and one
from inception refunds 13,200, the 12,000 and the 1,200 charged. With a fee of 50 the policy then
costs 50.

## The premium column

`SchemaColumn` gains `premium`, false unless ticked, shown as **Premium** beside Validation in an
output column's settings.

- It is a Decimal or an Integer output of a one-row table. One column of the form has it: ticking a
  second unticks the first, in the same undo step. A form holding two, or one on an input, a
  many-row table or another type, is refused naming each.
- Changing the column's type to one that cannot have it, moving it to the inputs, or making its
  table many rows unticks it, as a validation is.
- Ticking a Decimal column with no number of decimal places sets 2. While it is ticked the number
  cannot be cleared, only changed, 0 included, and a form without one is refused. An Integer
  column's is 0.
- It takes no `required`, which it is already: an empty premium stops Mark final and Action, said as
  Required is.

With no column ticked, MTA and Cancel policy are greyed out in the app and in Preview: "No output is
marked as the premium". Everything else works as it does without one.

## The columns of quote_details

After `cancellation_fee`, in this order:

| Column | Type | Set by | On | In a request |
|---|---|---|---|---|
| `cancelled_from_inception` | True/false | The underwriter | A cancellation | Yes |
| `rates_basis` | Text, `Inception` or `Effective date` | The underwriter | An MTA | Yes |
| `rating_date` | Date | Haute | Every entry | Yes |
| `charge_override` | Decimal | The underwriter | An MTA, a cancellation | Yes |
| `override_reason` | Text | The underwriter | An MTA, a cancellation | Yes |
| `premium_charged` | Decimal | Haute | Every entry | No |
| `premium_in_force` | Decimal | Haute | Every entry | No |

- The four the underwriter types join `CHANGE_DETAILS`: empty and taking no typing on any other
  entry, taking no rule or default in the schema, and unchanged by an amendment of a bound quote.
  The other three are `managed_details`. The last two are `QUOTE_DETAILS_STORE_ONLY` as well, as
  `validation_passed` is: they come from the price and are never an input to it.
- An alternative of an MTA starts with that MTA's rates.
- `charge_override` is signed as a charge is, so SQL adds it up. Haute's own box for a cancellation
  asks for the refund, and turns its sign.
- `haute_activity` gains `charge`, JSON text (What the history keeps, below).
- `quote_details` also gains `charge_version`, one of the store's own columns: the `content_version`
  both amounts were worked out for. **An amount counts only while the two are equal.** A release
  from before this saves a quote without knowing the amounts, moving `content_version` on and
  leaving them, so after going back to one and forward again such a quote holds no amount rather
  than an old one. An amendment moves both on together while they are equal, and leaves
  `charge_version` alone when they are not.
- A project's hosted tables gain these through the SQL the schema pane exports, as any column Haute
  adds. Until it is run the app opens no quote, naming them.

**`rating_date`** is the day whose rates price the entry: the effective date on an MTA whose
`rates_basis` is `Effective date`, and the inception date on every other entry, so a renewal is on
its own. One function works it out, `rating_date(details)`, for the reader, the store and the
sheets. A request can leave it out; one giving another day than Haute works out is refused, naming
both. It is stored as every column of `quote_details` is, so SQL can group a book by the rates it was
sold on, and every write of a quote's details sets it.

The pipeline looks its rates up by it. One that takes no notice of it prices both choices alike, and
rates from inception are there only as long as the pipeline keeps them.

## Pricing an MTA

A request holds the version being changed under `haute_previous`, which Haute reads and no node does:

```json
{
  "quote_details": {"quote_reference": "ABC-1", "quote_option": 3, "transaction_type": "mta",
                    "effective_date": "2026-08-08", "rates_basis": "Effective date"},
  "policy": {"sum_insured": 500000},
  "haute_previous": {
    "inputs": {"quote_details": {"inception_date": "2026-01-01", "expiry_date": "2026-12-31"},
               "policy": {"sum_insured": 400000}},
    "premium_in_force": 12000,
    "charged": 12000
  }
}
```

`inputs` is as it is now. `outputs` goes, and the two amounts take its place: the version's premium
in force, and what was charged so far.

*The two prices.* They differ by what the underwriter changed and by nothing else:

- **New** is the request without `haute_previous`.
- **Old** is the same request with every input the version holds in place of the MTA's own, but what
  says what the change is: the identity, `transaction_type`, `CHANGE_DETAILS`, `rating_date` and what
  else Haute sets stay the MTA's. So a pipeline that adds an amount on an MTA adds it to both, and
  it is not charged. An amount charged once for a change is typed as an override, or is an output of
  its own that no refund includes.

*Both rates.* A Refresh prices the two on the rates chosen, then again on the other, so the
underwriter sees each charge before choosing: four pricings, or two when the effective date is the
inception date. They run one after the other within the one time limit a pricing has. The first two
are the answer. The other two are only for comparing, so whatever happens to them, running out of
time among them, that choice shows why and the answer stands. A pricing left running past the limit
keeps its place until it ends, as now.

A save prices the first two alone. The page keeps the other choice's charge from its last Refresh,
unless the save says the price moved: that charge is then cleared until the next Refresh.

| What cannot be priced | What happens |
|---|---|
| New, on the rates chosen | The MTA is not priced, refused as any quote is, naming why |
| New, with an empty premium | It is priced, and Haute works out no charge. The premium is Required, so Action is stopped, with an override or without |
| Old, on the rates chosen, or its premium is empty | It is priced, and Haute works out no charge, saying why. The underwriter can type one |
| Either, on the other rates, or no time is left for them | That choice shows why in place of its charge |
| An app too busy to price | Refused to be tried again, as any pricing is |

The MTA's outputs are those of **new** on the rates chosen, saved as the pipeline answered them. On
the effective date's rates the premium column so holds 16,500 where the policy's premium in force is
15,300: the first is what the policy would cost sold that day, the second what it stands at.

## A cancellation

It is not priced: no pipeline runs, so it needs no release's price and its outputs are empty. Its
charge is worked out as it is made, and again at every save and whenever its panel's boxes change.

- Its inputs are the cancelled version's, as now.
- An Export writes its details with its outputs empty, and the workbook names no release.
- Its validations are the pipeline's, so none is checked.

### Cancelled from inception

Ticked, the server sets `effective_date` to the inception date and it takes no typing, so the two
never disagree. Unticked, the date is emptied to be typed.

- **The refund** is everything charged so far. The premium in force would refund an MTA for a full
  term: 15,000 in the example where 13,200 was charged.
- **Its date** can be before the MTAs and amendments already made. It is the one change that can,
  and only by the tick: the same date typed is refused as before the last change. The version it
  cancels keeps its own earliest day, so Undo leaves the dates as they were.
- **The term** reads **Cancelled from inception** as soon as it is actioned, even where its
  inception is still to come, and is in force on no day. So does the policy in the Quotes list where
  that term is the one it is listed by, counted under Cancelled. No other term changes: with next
  year's renewal cancelled from inception, this year's cover still reads Bound.
- **The next term** can begin from the inception date, as from any cancellation's date.
- Undo action, the fee and the override are as on any cancellation. One that keeps the premium is a
  refund of 0 typed over it.

## What the underwriter sees

*Making a change.* The window asks an MTA's effective date and its rates, **Inception** chosen, with
the details that take typing as now; and a cancellation's **Cancelled from inception**, effective
date, reason and fee.

*The charge panel.* Under the bar of an MTA or a cancellation, in the app and in Preview, above the
sheets and part of no sheet. An analyst places nothing for it.

| On an MTA | On a cancellation |
|---|---|
| Effective date | Cancelled from inception |
| Rates: Inception and Effective date, each with its charge | Effective date |
| Charge | Reason |
| Override, and its reason once typed | Fee |
| Premium in force, before and after | Refund |
| What changed, folded, with how many | Override, and its reason once typed |
| Notices | Returned after the fee |
| | Notices |

- Its boxes are the cells of `quote_details`, so one an analyst also put on a sheet holds the same
  value. They take typing exactly when the sheets do.
- **What changed** lists every input that differs between the two versions: the table, the row, the
  column and both values, a row added or taken off whole. A field added to the form since the policy
  was bound is empty on the old version, and is here. Rows match by their index; in a Numbered table
  two rows holding the same match first, so deleting the first row does not list all those after it.
- Unpriced since it was typed in, the amounts show as the prices do then.
- Actioned, or opened again later, it shows what the last save worked out.

*Notices*, none of which stops anything:

| When | Said |
|---|---|
| On inception rates, old rounded is not the premium in force rounded | "The old details now price at 12,150, and the policy stands at 12,000. The charge may not be what was paid." |
| On the effective date's rates, a row is taken off or the charge is below 0 | "What is taken off is refunded at 8 August's rates, not at what was paid." |
| The premium in force after it is below 0 | "The policy would stand at a premium below 0." |
| A cancellation's refund is below 0 | "This cancellation charges the customer." |

The first has three causes, which the docs give: the pipeline no longer keeps the old rates, a charge
was typed over, or an earlier MTA was on its effective date's rates.

## What the store keeps

*A save* writes `premium_charged` and `premium_in_force` with the prices, in its one transaction. A
save without a price leaves both empty, but on a cancellation, which has no price to wait for. The
figures rest on the version being changed as it was read. A save made after that version moved on is
refused as out of date, as now, so an amount never rests on one that has.

`QuoteBook.previous` answers the version's inputs and both amounts, read in one transaction. Charged
so far is summed over the bound and actioned entries of the term up to that version.

*Checks.* `quote_checks` holds these beside those there are:

| Entry | Check |
|---|---|
| Any but a cancellation | The premium column holds a value |
| MTA | `effective_date`: Required, and the period. `rates_basis`: Required, and one of its two values |
| Cancellation | `effective_date`: Required, and the period unless from inception. `cancellation_reason`: Required |
| Either | `override_reason`: Required once `charge_override` is typed. `premium_charged` holds a value: "ABC-1/3's charge could not be worked out: type one" |

The rules of the columns a change is typed in stay: a cancellation's reason is one of its allowed
values and its fee within its smallest and largest, as now. None of a cancellation's outputs or
validations is checked. `validation_passed` says what they come to. The view's copy,
`frontend/src/utils/quoteChecks.ts`, makes the same checks.

*What each step needs:*

| Step | Rule |
|---|---|
| Mark final | As now, with the premium held |
| Bind | Refused while the form has a premium column and the quote holds no premium in force that counts, as one marked final before the tick: "ABC-1/1 holds no premium in force: amend it, then save it and mark it final again" |
| MTA, Cancel policy | A premium column, and a version that holds a premium in force that counts; to cancel from inception, every bound and actioned entry of the term holds a premium charged that counts |
| Action | In date and passing its checks; an MTA priced on the running release, as now; a cancellation needs no release's price |
| Amend a bound quote or an MTA | Prices what is stored and what is typed on the entry's own rating date, with no `haute_previous`. None of the amounts or choices changes |
| Undo | As now; the amounts are kept |

*What the history keeps.* A save's row holds in `charge` what was worked out: the rates chosen, their
rating date, old and new or why not, days and days left, Haute's own figure, the override
and its reason, the premium in force before and after, charged so far, and the notices. The history
shows its charge, and the override with its reason. The panel of a saved entry is drawn from it, the
other choice's charge left out until the next Refresh.

### Policies bound before the tick

They hold neither amount, so they take no MTA or cancellation: "ABC-1/1 holds no premium in force".
The docs give the SQL that fills them in, for each bound and actioned entry its `premium_charged`,
its `premium_in_force`, and `charge_version` set to its `content_version`: one alone would leave the
policy's cost wrong, or a change refused. They also give the query listing every bound and actioned
entry whose amounts are missing or do not count, for the first release with this and for any return
from an earlier one.

A policy filled in at 1,000 with 1,000 charged, and cancelled halfway through, then costs 500.

## Where a change is priced

One module makes the requests and the sums, given a way to price one request. Everything that prices
a change goes through it, so all of them charge alike:

| Where | What changes |
|---|---|
| The app's price route | Answers `charge` beside the tables: the panel's amounts, what changed and the notices. For a new quote, its two amounts. A cancellation's `tables` are empty |
| The app's save | The same on the rates chosen, worked out again on the server. What the page shows is never saved: it sends both amounts it shows (`shown_charge`) beside its tables, and the save says the price moved when either differs, as when only the old details' price did |
| Preview | A route of its own, `POST /api/workbench/price`, taking what a preview of the Workbench Output takes, runs each pricing on the pipeline open in the editor and answers the tables and `charge`. Preview prices every sample through it |
| A test quote | Its `input` holds `haute_previous`, and its `expected` a `haute_charge` with both amounts, compared as any number is, within its tolerance. A cancellation's `expected` holds that alone |
| `haute app test`, and the test-quote run of a workbench project's CI | Price a change as above |
| `haute deploy`, `haute smoke` and `haute impact`, which send test quotes to an endpoint | Leave out those that are an MTA or a cancellation, saying how many: "2 test quotes are MTAs or cancellations, which the endpoint does not price: left out". A folder holding nothing else is refused as an empty one is |
| The impact report | Compares the two amounts too. `GET .../previous` answers the new shape, so a change on an app from an earlier Haute is not compared, saying so |

*Preview.* MTA asks the date and the rates, and Cancel policy the date or the tick; the rest is typed
in the panel. The version it changes is what was priced: its inputs, the premium in force after it,
and what was charged so far, its own charge added to that of the version before it when it is an MTA.
`previous.json` keeps it in the new shape. Close MTA and Close cancellation are as now.

*In the editor*, a Workbench Input on a sample that is a change gives the sample's own details with
its `rating_date`, and nothing of the version before. A cancellation's sample previews at the full
term, as a new quote on its details would.

*A deployed endpoint* refuses `transaction_type` `mta` and `cancellation`, and `haute_previous`: "this
endpoint prices new quotes; an MTA or a cancellation is priced by the underwriter app". It never
prices one as a new quote. Haute's own pricings say so to the reader (`QuoteRequest`), so a caller
cannot. Its schema no longer holds `haute_previous`.

## What goes

- The Workbench Input's **Previous version** setting, its panel, and its `previous_<table>_input` and
  `previous_<table>_output` ports, with the refusal to build while nothing reads them. The node then
  has no settings.
- A config file still holding `previous_version` has it removed as a retired field, as any setting
  Haute no longer has. A connection from a port that is gone is refused naming it, to be deleted in
  the editor.
- The version before as an earlier Haute kept it, with `outputs` and no amounts. In `previous.json` it
  is read as holding none, so the project opens, and Preview refuses to price the sample until it is
  closed, naming the buttons of what it is: "The sample is an MTA of a quote an earlier Haute kept:
  press Close MTA, then MTA again", or "a cancellation", **Close cancellation** and **Cancel policy**. A
  test quote holding one fails, saying to open it in Preview, make it again the same way and save it.
  Nothing is converted, as the two amounts are not in it.
- `previous_version` in the app's release answer: the page reads the premium column from the form.
- The example pipeline of `docs/building-the-workbench/mtas-and-cancellations.md`, and the tests of
  the ports.

A pipeline built for Previous version has to stop working out part of a year itself, or a change is
cut down to the days left twice. Haute cannot see that it does, so the docs lead with it.

## Building it

One package on one branch, in this order, each step leaving its tests green:

1. **The tick.** `SchemaColumn.premium`, its rules in the schema pane, its check.
2. **The columns.** The seven of the form, `charge_version` and `charge`, `rating_date` in the reader, and both
   amounts on new quotes, with Bind's rule.
3. **The sums.** `_workbench_charge.py`, with every figure in this file as its tests.
4. **The change over.** The app's routes, the store, Preview, the test quotes, the impact report and
   the endpoint price a change through it, and Previous version goes, in one commit: with both in
   place a change could be charged two ways.
5. **The panel and the windows**, in the app and in Preview, with Cancelled from inception.
6. **The docs.**

## For the docs

- `docs/building-the-workbench/mtas-and-cancellations.md`, rewritten around the tick: what Haute
  works out, the rates and `rating_date` with a Banding of it into a rate table's versions, the
  notices and what causes each, a flat fee as an output of its own, and what a pipeline built for
  Previous version takes out.
- `underwriter-app.md`: the panel, the override, Cancelled from inception.
- `schema.md`: **Premium**, and the new columns. `preview.md`: the windows and the test quotes.
- `reading-quotes.md`: the two amounts and when they count; what each term of a policy cost (below);
  the SQL for policies bound before the tick; and that the premium column is what a policy would cost
  sold on its rating date, which is not always its premium in force.
- `docs/building-models/nodes/workbench-input.md`: the setting removed.

A term's cost is a sum only while every entry in it holds a charge that counts, and `NULL` otherwise,
so a missing or old amount is never read as 0:

```sql
SELECT quote_reference, COALESCE(term, 1) AS term,
       CASE WHEN COUNT(*) = COUNT(CASE WHEN charge_version = content_version
                                       THEN premium_charged END)
            THEN SUM(premium_charged + COALESCE(cancellation_fee, 0)) END AS cost
FROM quote_details
WHERE stage IN ('bound', 'actioned')
GROUP BY quote_reference, COALESCE(term, 1);
```

## Set aside

- **Re-rating the whole policy** on the effective date's rates and charging the difference from the
  premium in force: the customer pays a rate rise on cover already bought, 1,800 in the second row
  of the examples where the tug costs 1,320.
- **Pricing what is taken off and what is added apart**, or a rating date for each row. Each puts a
  few cases right and makes every product harder. The override covers those.
- **Charging the premium in force scaled** by new ÷ old: a policy at 0, or a change of what is
  covered, has no ratio.
- **The pipeline reading the version before.** Every project builds the same arithmetic, and a slip
  in it mis-prices without saying so.
- **Guessing the premium column** from its name or a currency format.
- **Tax, levies and commission.** They differ by country and change, and Haute keeps none.

*Not in the first version:* an amount for each vessel or other row; short-period scales and minimum
retained premiums that Haute works out; more than one premium column; a change that extends the
policy; and an MTA or a cancellation through a deployed endpoint.

## Tests

1. Each row of the worked examples charges what it says in the app, in Preview and as a test quote,
   from one form with one column ticked and nothing else built.
2. Two MTAs and a cancellation, on both rates and with an override among them, sum to the policy's
   cost worked out day by day, to within half of the last decimal place for each amount rounded.
3. On a 365-day policy at 365: 10 typed with two days left leaves 2,190 in force; an MTA worth 365 on
   the last day charges 1; cancelling that day refunds 7.
4. Rounding: a charge of exactly half a penny goes away from zero on both signs, and with 0 decimal
   places. A sum that a binary float gets wrong is right. On a 365-day policy at 3,650, 1.01 typed
   with six days left stores 3,711.44 in force, and cancelling with three days left refunds 30.50,
   the same worked out from the store, from a request, from `previous.json` and by hand.
5. An MTA whose old version cannot be priced shows why, is actioned on a typed charge with a reason,
   and not without either. One whose own details cannot be priced, or whose premium is empty, is not
   actioned on a typed charge.
6. A pipeline that adds 50 on every MTA charges nothing for it. One that reads no `rating_date` shows
   one charge twice. Rates missing for the other choice, or a pipeline that hangs on them until the
   time limit, show why there, and the chosen charge is answered and saved. A save prices twice.
7. Each notice shows on the examples it is for and on no other.
8. What changed lists a field added to the form since, a row added and one taken off, and one row,
   not every row, when the first of a Numbered table is deleted.
9. Cancelled from inception after an MTA and an amendment dated later, a policy costs 0, or its fee;
   the same date typed is refused; undone, the MTA stands as it did. A renewal cancelled before it
   begins leaves the term in force Bound. The next term is bound from the same day.
10. A cancellation is made, saved, actioned, undone and exported with the pipeline failing on every
    quote.
11. With the new outputs unchanged and only the old details' price moved since the page was priced, a
    save says the price moved, and the page clears the other choice's charge. With the version amended, or changed by another's Action, while an MTA
    is priced, the save is refused and nothing is written.
12. A policy with neither amount takes no change until SQL fills both in. A final quote from before
    the tick is not bound until it is saved again. A quote saved by a release from before this, after
    one with it, holds no amount: it is not bound, and takes no change, until it is saved again or
    filled in, and stays so when it is bound by the earlier release and amended by this one. The query
    of what a term cost answers `NULL` for it, and the sum once it is filled in. The app opens no quote
    before its SQL is run, and an earlier release still saves after.
13. A deployed endpoint refuses an MTA, a cancellation, and a new quote sent with `haute_previous`, on
    the container and on Databricks, and a `rating_date` that is not the inception date. With an MTA
    among the test quotes, `haute deploy`, `haute smoke` and `haute impact` pass on the rest, saying
    it was left out.
14. An amended bound quote and an amended MTA keep every amount, and are warned of on their own
    rating dates.
15. The premium column renamed (WB-82) loses no amount.
16. The view's checks and the server's agree on each case above, from one set of examples, a fee
    past its largest and a reason not among its allowed values with them.
17. A project whose sample an earlier Haute made an MTA, and one it made a cancellation, each opens,
    names the buttons to press, and prices once it is closed and made again.
