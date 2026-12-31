# MTAs and Cancellations

Once a quote is bound it is a policy, and the policy can change before it expires. A mid-term adjustment (MTA), also called an endorsement, changes what it covers from a day. A cancellation ends it on a day. Underwriters make both in the [app](underwriter-app.md#mtas-and-cancellations). Soon after binding, a policy that was bound wrong can be [amended](underwriter-app.md#amending-a-quote) instead. [Quote Administration](quote-administration.md) shows the stages of each, and which to use.

Your pipeline prices the policy for its **full term**, the same way for a new quote, a renewal and an MTA. Haute works out what each one charges or refunds. You build nothing for the days left, the refund or the version before.

---

## What your pipeline gives

Every workbench has Haute's table [`transaction_details`](schema.md#transaction-details). Connect a node to **transaction_details_output** on the [Workbench Output](../building-models/nodes/workbench-output.md), with these columns:

| Column | What to give |
|---|---|
| `full_term_premium` | What the policy costs from its inception to its expiry, without any fees. Include everything that is part refunded with it, such as a levy |
| `fee` | The fee for a new quote or a renewal. Give 0 if you charge none |

A new quote can't be marked final while either is empty, so a fee your pipeline failed to find is never taken for no fee.

The underwriter types the fee of an MTA or a cancellation. Your pipeline can go on giving `fee` on an MTA: Haute doesn't read it there.

- **Price the policy's own dates**, from its inception to its expiry. If your rates are for a year, allow for a term that is shorter or longer.
- **Never cut the premium down for the days an MTA has left.** Haute does that. If the pipeline does it too, the charge is cut twice.
- **Never put a fee in the premium.** Part of it would be refunded with the premium. A fee for making an MTA would also be missed, as Haute charges only what the MTA changes.
- **Allow for a new field being empty.** On an MTA of a policy bound before you added a field, the field is null until the underwriter fills it in, and a tick box until it is ticked. A value you have since allowed in an index has no row until something is typed in it.
- **Go on pricing what you hide.** A field you hide with a new condition is still given to your pipeline on an MTA of a policy that holds it, so an MTA with nothing typed on it charges nothing.
- **Take a premium agreed with the insured as a percentage** on or off the one you work out, so that cover an MTA adds is charged for. If it is typed as an amount instead, the underwriter has to type the new amount for the full term on each MTA, or the MTA charges nothing.

## What Haute works out

| | Premium | Fees |
|---|---|---|
| **New quote or renewal** | The full-term premium | The fee your pipeline gives |
| **MTA** | The change in the full-term premium, pro rata for the days left: an additional premium, or a return premium where it goes down | Its own fee, typed by the underwriter |
| **Cancellation** | A return premium: the unused part of everything charged so far, pro rata | Its own fee, typed by the underwriter. Fees already charged are kept unless the underwriter chooses to refund them |

- The first and last days of cover both count. Whether the last is the expiry date or the day before it is set by [**Cover ends**](schema.md#when-cover-ends).
- For an MTA, Haute runs your pipeline twice on the same day's rates: once on the policy as it was, and once as it is now. The two differ only by what the underwriter changed.
- For a cancellation it doesn't run your pipeline. The refund comes from what the policy was charged.
- The underwriter can type over the premium, giving a reason.
- To start the underwriter off with your standard fees, set the fee's [defaults](schema.md#what-it-charges): one for MTAs and one for cancellations.

## The example

A policy covers a list of vessels. Its fee is 100.

### The schema

| Table | Rows | Inputs |
|---|---|---|
| `vessels` | Many | `vessel`: Text, the table's **Typed** index<br>`vessel_type`: Text<br>`hull_value`: Decimal |

`transaction_details` needs nothing added.

### The nodes

| Node | Type | Reads | What it does |
|---|---|---|---|
| `rates_in_force` | [Banding](../building-models/nodes/banding.md) | `transaction_details_input` | Names the rates in force on the quote's rating date |
| `vessels_to_rate` | [Transform](../building-models/nodes/transform.md) | `vessels_input`, `rates_in_force` | Puts the name of the rates on each vessel |
| `vessel_rate` | [Rating Step](../building-models/nodes/rating-step.md) | `vessels_to_rate` | Looks up each vessel's rate |
| `total_premium` | Transform | `vessel_rate` | Adds up the vessels' premiums |
| `amounts` | Transform | `quote_details_input`, `total_premium` | Gives the premium and the fee |

`amounts` connects to the **transaction_details_output** input of the Workbench Output.

On each Transform, choose the input named under **Start from**, then add a **Free code** step holding the code.

### 1. The rates in force

`rates_in_force` bands the `rating_date` column of `transaction_details` into a `rates` column:

| Up to | Band name |
|---|---|
| `2026-06-30` | January 2026 |
| | July 2026 |

`vessels_to_rate` starts from `vessels_input`:

```python
df = df.join(
    rates_in_force,
    on=["quote_reference", "quote_option"],
    how="left",
    validate="m:1",
)
```

`vessel_rate` looks up `rate` by `rates` and `vessel_type`:

| rates | Ferry | Tug |
|---|---:|---:|
| January 2026 | 0.010 | 0.020 |
| July 2026 | 0.011 | 0.022 |

### 2. The amounts

`total_premium` starts from `vessel_rate`:

```python
df = df.group_by("quote_reference", "quote_option").agg(
    full_term_premium=(pl.col("hull_value") * pl.col("rate")).sum(),
)
```

`amounts` starts from `quote_details_input`:

```python
df = df.join(
    total_premium,
    on=["quote_reference", "quote_option"],
    how="left",
    validate="1:1",
)
df = df.with_columns(fee=pl.lit(100))
```

Nothing here asks whether the quote is an MTA.

- **Say how each join's keys match**: `validate` in code, or **Check key cardinality** on a **Join another input** step. Without it, Haute has to allow for every row of one matching every row of the other, and can refuse to join two long tables.
- **Join a node or a table as it comes in**, as these do. A join to something worked out inside the join, such as `total_premium.select(...)`, is refused when the app is built.

### What it charges

The policy runs from 1 January to 31 December 2026 and covers two vessels:

| vessel | vessel_type | hull_value |
|---|---|---:|
| Kittiwake | Ferry | 800,000 |
| Razorbill | Tug | 200,000 |

An MTA from 8 August, with 146 of the 365 days left, adds a tug worth 150,000. The underwriter types a fee of 25:

| Entry | Rates | Premium | Fee | Total |
|---|---|---:|---:|---:|
| New quote | Inception | 12,000 | 100 | 12,100 |
| MTA | Inception | 1,200 | 25 | 1,225 |
| MTA | Effective date | 1,320 | 25 | 1,345 |

The tug adds 3,000 to the full-term premium on the January rates, and 146/365 of that is 1,200.

If the policy is then cancelled, after the MTA on the inception rates:

| Cancellation | Premium | Fee | Total |
|---|---:|---:|---:|
| From 8 August, with a fee of 50 | -6,000 | 50 | -5,950 |
| The same, refunding the fees | -6,000 | -75 | -6,075 |
| From inception, refunding the fees, with no fee of its own | -13,200 | -125 | -13,325 |

Refunding the fees gives back the 100 and the 25, less the cancellation's own 50: 75 in all.

Workbench cannot start a new MTA or cancellation sample. To try one, use the [underwriter app](underwriter-app.md#mtas-and-cancellations) with a test policy. You can also open [saved changes in Preview](preview.md#an-mta-or-a-cancellation) and check how a pipeline change affects their charges.

## Which day's rates

The underwriter chooses the rates for each MTA, and sees what it would charge on each before choosing:

- **Inception**: the rates the policy was sold on.
- **Effective date**: the rates on the day the MTA takes effect.

The rates chosen also price what the MTA takes off. **Inception** refunds it at what was paid, for cover held since inception. **Effective date** refunds it at that day's rates, which may have moved since the policy was sold. For cover that an earlier MTA added on other rates, type what goes back under **Override**.

The choice reaches your pipeline as **rating_date** in `transaction_details`. It is the inception date on a new quote and a renewal.

- **Look rates up by `rating_date`**, never by today's date. If the pipeline takes no notice of it, both choices charge the same.
- **Keep the old rates in the pipeline** while a policy sold on them can still change, and with them any model or logic that has changed since. Choose between the versions by the rating date, as `rates_in_force` does.

## MTAs made out of order

An MTA can take effect before one already made. Say the insured tells you in October of a change from June, and the policy has already had an MTA from September. The underwriter types the change on the policy as it now stands, and nothing already made is changed.

Haute charges what brings the policy to the premium it would have if the MTAs had been made in the order of their dates. So the policy costs the same whichever was made first, and refunds the same if it is cancelled, unless the MTAs change the same thing: a box both type in, one that one of them hides and the other fills or shows, or a row that one empties and the other fills.

Where one took a row off a **Numbered** table and the other puts one in the same place, nothing says which was above the other. Haute prices the policy each way round. If your pipeline doesn't price a row by its number or its neighbours, those agree. If they don't, the app asks the underwriter for the premium.

For example, a policy for 2027 costs 10,000. An MTA from 1 September adds a tug, which takes the full-term premium to 15,000, and charges 1,671.23. The next raises the limit from 1 June, which makes the whole policy 10% dearer. The app sets out what it charges like this:

| In date order | Full term before | Full term after | Charge |
|---|---:|---:|---:|
| Quote, from 1 January | | 10,000.00 | 10,000.00 |
| This MTA, from 1 June | 10,000.00 | 11,000.00 | 586.30 |
| Option 2, from 1 September | 11,000.00 | 16,500.00 | 1,838.36 |
| **Total to be charged** | | | 12,424.66 |
| **Charged so far** | | | 11,671.23 |
| **This MTA charges** | | | 753.43 |

Made in the order of their dates, the two charge 586.30 and 1,838.36, which comes to the same 12,424.66.

Nobody typed a policy that costs 11,000. It is the policy as it was from June to August, with the higher limit and without the tug, and Haute prices it to work the charge out.

- **Each later MTA is priced again** on the rates it was made at, so the charge takes longer to show. One whose premium was typed over keeps that premium, and shows no full-term premium.
- **What is typed last holds** from its MTA's date to the expiry date, over anything a later-dated MTA put in the same box. To go back to that from its own date, make another MTA from then.
- **MTAs from the same day** take effect in the order they are made.
- **A cancellation** can be dated before an MTA too. All the premium that MTA charged goes back, as its cover never began.

## Levies, commission and other fees

Haute charges one premium and one fee. Put any other amount inside one of them:

| Amount | Where it goes |
|---|---|
| A levy, terrorism cover, or anything else that is a share of the premium | Inside `full_term_premium`. It is then charged and refunded pro rata with the rest |
| The broker's commission | Inside `full_term_premium`, where the customer pays it |
| A second fee, such as a survey fee | Added to `fee` |
| An extra premium for one voyage or a few days, kept if the policy is cancelled | The MTA's **Fee**, typed by the underwriter. On the cancellation, leave **Refund fees** unticked, as it gives back every fee, and type any other fee to refund under **Fee**, below 0. Typed over the premium instead, part of it goes back if the policy is cancelled |

To show or report one of these on its own, add an output for it to `transaction_details` ([Columns of your own](schema.md#columns-of-your-own)) and fill it from your pipeline too. Haute stores it and never charges it.

## When an amount can't be worked out

Its line in the app says **Could not be worked out**, with the reason, and the change can't be actioned as it stands.

| What it says | Why | What to do |
|---|---|---|
| An error from your pipeline | The policy as it was before the MTA can't be priced any more: the pipeline has dropped its rates, or refuses a value it used to take | Type the premium under **Override**, with a reason |
| "ABC-1/1 holds no amounts" | Haute has no charges for that quote or MTA, so it can't work out a refund of them | Type the premium under **Override**, with a reason. To refund its fees as well, untick **Refund fees** and type them under **Fee**, below 0 |
| "ABC-1/2: " and an error from your pipeline | The MTA is [dated before](#mtas-made-out-of-order) that one, which can't be priced again | Type the premium under **Override**, with a reason |
| "ABC-1/2: it took too long" | The MTA is dated before more MTAs than Haute had time to price again | Type the premium under **Override**, with a reason |
| "which rows of vessels an MTA changed cannot be told apart" | The MTA is dated before another, and Haute can't tell which rows of a **Numbered** table one of them changed, so it doesn't know what the policy covered that day | Type the premium under **Override**, with a reason |
| "the order of the rows of vessels is not known" | The MTA is dated before another. One took rows off a **Numbered** table and the other put rows in the same place. Your pipeline prices them differently by which was above which, or there are too many ways round to price | Type the premium under **Override**, with a reason |
| "the policy held perils row 2 (War) before, which the form no longer allows" | The MTA is dated before another, and on that day the policy held a value your schema has dropped since | Type the premium under **Override**, with a reason |
| "The pipeline gave it no value" | The pipeline left **full_term_premium** empty for the MTA itself | Correct the details, or the pipeline, and price it again. An override doesn't stand in for it |

## What the underwriter is warned of

None of these stops the change:

| Warning | Why |
|---|---|
| "This refunds more premium than was charged." | A premium typed over, or cover taken off at dearer rates, gives back more than the policy has paid |
| "This refunds more in fees than was charged." | A fee typed below 0 gives back more than the policy has paid in fees |
| "This cancellation charges the customer." | Its fee is more than its refund |

## What a deployed endpoint does

An endpoint from [`haute deploy`](../deployment/index.md) prices new quotes only. It answers `transaction_details` as your pipeline filled it. A request for an MTA or a cancellation is refused.
