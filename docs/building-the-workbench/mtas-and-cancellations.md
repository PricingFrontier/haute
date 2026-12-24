# MTAs and Cancellations

Once a quote is bound it is a policy, and the policy can change before it expires. A mid-term adjustment (MTA) changes what it covers from a day. A cancellation ends it on a day. Underwriters make both in the [app](underwriter-app.md#mtas-and-cancellations).

Your pipeline prices the policy for its **full term**, the same way for a new quote, a renewal and an MTA. Haute works out what each one charges or refunds. You build nothing for the days left, the refund or the version before.

---

## What your pipeline gives

Every workbench has Haute's table [`transaction_details`](schema.md#transaction-details). Connect a node to **transaction_details_output** on the [Workbench Output](../building-models/nodes/workbench-output.md), with these columns:

| Column | What to give |
|---|---|
| `full_term_premium` | What the policy costs from its inception to its expiry, without any fees |
| `fee` | The fee for a new quote or a renewal. Give 0 if you charge none |

A new quote can't be marked final while either is empty, so a fee your pipeline failed to find is never taken for no fee.

The underwriter types the fee of an MTA or a cancellation. Your pipeline can go on giving `fee` on an MTA: Haute doesn't read it there.

- **Never cut the premium down for part of a term.** Haute does that. If the pipeline does it too, the charge is cut twice.
- **Never put a fee in the premium.** Part of it would be refunded with the premium. A fee for making an MTA would also be missed, as Haute charges only what the MTA changes.

## What Haute works out

| | Premium | Fees |
|---|---|---|
| **New quote or renewal** | The full-term premium | The fee your pipeline gives |
| **MTA** | The change in the full-term premium, pro rata for the days left: an additional premium, or a return premium where it goes down | Its own fee, typed by the underwriter |
| **Cancellation** | A return premium: the unused part of everything charged so far, pro rata | Its own fee, typed by the underwriter. Fees already charged are kept unless the underwriter chooses to refund them |

- The first and last days of the policy both count.
- For an MTA, Haute runs your pipeline twice on the same day's rates: once on the policy as it was, and once as it is now. The two differ only by what the underwriter changed.
- For a cancellation it doesn't run your pipeline. The refund comes from what the policy was charged.
- The underwriter can type over any amount, giving a reason.
- To start the underwriter off with your standard fees, set the fee's [defaults](schema.md#what-it-charges): one for MTAs and one for cancellations.

## The example

A policy covers a list of vessels. It carries a fee of 100 and a levy of 5% of the premium.

### The schema

| Table | Rows | Inputs | Outputs |
|---|---|---|---|
| `vessels` | Many | `vessel`: Text, the table's **Typed** index<br>`vessel_type`: Text<br>`hull_value`: Decimal | |
| `transaction_details` | One | | `levy`: Decimal, added to Haute's own fields and charged **Pro rata** |

### The nodes

| Node | Type | Reads | What it does |
|---|---|---|---|
| `rates_in_force` | [Banding](../building-models/nodes/banding.md) | `transaction_details_input` | Names the rates in force on the quote's rating date |
| `vessels_to_rate` | [Transform](../building-models/nodes/transform.md) | `vessels_input`, `rates_in_force` | Puts the name of the rates on each vessel |
| `vessel_rate` | [Rating Step](../building-models/nodes/rating-step.md) | `vessels_to_rate` | Looks up each vessel's rate |
| `total_premium` | Transform | `vessel_rate` | Adds up the vessels' premiums |
| `amounts` | Transform | `quote_details_input`, `total_premium` | Gives the premium, the levy and the fee |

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
df = df.with_columns(
    levy=pl.col("full_term_premium") * 0.05,
    fee=pl.lit(100),
)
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

| Entry | Rates | Premium | Levy | Fee | Total |
|---|---|---:|---:|---:|---:|
| New quote | Inception | 12,000 | 600 | 100 | 12,700 |
| MTA | Inception | 1,200 | 60 | 25 | 1,285 |
| MTA | Effective date | 1,320 | 66 | 25 | 1,411 |

The tug adds 3,000 to the full-term premium on the January rates, and 146/365 of that is 1,200.

If the policy is then cancelled, after the MTA on the inception rates:

| Cancellation | Premium | Levy | Fee | Total |
|---|---:|---:|---:|---:|
| From 8 August, with a fee of 50 | -6,000 | -300 | 50 | -6,250 |
| The same, refunding the fees | -6,000 | -300 | -75 | -6,375 |
| From inception, refunding the fees, with no fee of its own | -13,200 | -660 | -125 | -13,985 |

Refunding the fees gives back the 100 and the 25, less the cancellation's own 50: 75 in all.

To try it, type the policy into [Preview](preview.md#an-mta-or-a-cancellation) and press **MTA** or **Cancel policy**. Keep a few as [test quotes](preview.md#test-quotes), so a later change to the pipeline shows on them.

## Which day's rates

The underwriter chooses the rates for each MTA, and sees what it would charge on each before choosing:

- **Inception**: the rates the policy was sold on.
- **Effective date**: the rates on the day the MTA takes effect.

The choice reaches your pipeline as **rating_date** in `transaction_details`. It is the inception date on a new quote and a renewal.

- **Look rates up by `rating_date`**, never by today's date. If the pipeline takes no notice of it, both choices charge the same.
- **Keep the old rates in the pipeline** while a policy sold on them can still change, and with them any model or logic that has changed since. Choose between the versions by the rating date, as `rates_in_force` does.

## Amounts of your own

Add any other amount as a field of `transaction_details` ([Transaction details](schema.md#transaction-details)). Three common ones:

| Amount | Add it under | Charged | In the total |
|---|---|---|---|
| A levy, or anything else that is a share of the premium | Outputs | **Pro rata** | Ticked |
| The broker's commission, when it is already inside the premium | Outputs | **Pro rata** | Not ticked. It is worked out and kept, and isn't added to what the customer pays |
| An MTA fee your pipeline works out | Outputs | **Once**, on **MTAs** | Ticked. Leave **fee** empty on an MTA |

Your pipeline can fill a **Once** output on every quote. Haute reads it only on the entries it is charged on.

## When an amount can't be worked out

Its line in the app says **Could not be worked out**, with the reason. The change can't be actioned until the underwriter types the amount and gives a reason.

| What it says | Why |
|---|---|
| An error from your pipeline | The policy as it was before the MTA can't be priced any more: the pipeline has dropped its rates, or refuses a value it used to take |
| "ABC-1/1 holds no amounts, so type each refund" | That quote or MTA was last saved by a version of Haute without this table |
| "ABC-1/1 was charged on fields that have changed since, so type each refund" | A field in its total has been removed or renamed, or a setting of it has changed ([Changing a field](schema.md#changing-a-field-while-policies-run)) |

## What the underwriter is warned of

None of these stops the change:

| Warning | Why |
|---|---|
| "The old details now price at 12,150, and were priced at 12,000. The charge may not be what was paid." | The pipeline prices the same policy, on the same day's rates, differently than when it was sold. Check that the old rates are still in the pipeline. An amendment of the policy's wording since can cause it too |
| "What is taken off is refunded at 8 August 2026's rates, not at what was paid." | The MTA takes cover off on the effective date's rates. Choose **Inception** to refund it at the rates it was sold on |
| "This refunds more premium than was charged." | An amount typed over, or cover taken off at dearer rates, gives back more than the policy has paid |
| "This cancellation charges the customer." | Its fee is more than its refund |

## What a deployed endpoint does

An endpoint from [`haute deploy`](../deployment/index.md) prices new quotes only. It answers `transaction_details` as your pipeline filled it. A request for an MTA or a cancellation is refused.
