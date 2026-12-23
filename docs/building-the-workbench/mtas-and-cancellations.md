# MTAs and Cancellations

Once a quote is bound it is a policy, and the policy can change before it expires. A mid-term adjustment (MTA) changes what it covers from a day. A cancellation ends it on a day. Underwriters make both in the [app](underwriter-app.md#mtas-and-cancellations), and your pipeline says what each one costs.

Haute gives the pipeline the policy as it was before the change. The arithmetic is yours: how much of the year to charge for, what a cancellation returns, and whether a change is priced on the rates the policy was sold on or on today's.

This page builds a pipeline that prices a new quote, an MTA and a cancellation with one set of nodes.

---

## Turning them on

1. Turn on **Previous version** in the [Workbench Input](../building-models/nodes/workbench-input.md#previous-version)'s panel. The node then also gives each table as the version being changed held it.
2. Connect at least one of those outputs, so that the change is priced from it.
3. Put **effective_date**, **cancellation_reason** and **cancellation_fee** from [quote_details](schema.md#quote-details) on a sheet, so underwriters can see and change them. The app also asks for them in the window that makes the change.

The app offers **MTA** and **Cancel policy** once it runs a release with the setting on.

## The example

A policy covers a list of vessels. The underwriter chooses whether a change is priced on the rates in force at the policy's inception or on those in force on the day of the change.

### The schema

| Table | Rows | Inputs | Outputs |
|---|---|---|---|
| `policy` | One | `rates_from`: Text, with **Inception** and **Effective date** as its allowed values | |
| `vessels` | Many | `vessel`: Text, the table's **Typed** index<br>`vessel_type`: Text<br>`hull_value`: Decimal | |
| `pricing` | One | | `annual_premium`: Decimal<br>`amount`: Decimal |

The two outputs are:

- **annual_premium**, what a full year of the policy costs as it now stands. The next change starts from it.
- **amount**, what this quote, MTA or cancellation charges, or returns when it is negative.

### The nodes

| Node | Type | Reads | What it does |
|---|---|---|---|
| `rating_date` | [Transform](../building-models/nodes/transform.md) | `quote_details_input`, `policy_input` | Works out the day whose rates to use |
| `rates_in_force` | [Banding](../building-models/nodes/banding.md) | `rating_date` | Names the rates in force on that day |
| `premium` | [Submodel](../building-models/nodes/submodel.md) | `vessels_input`, `rates_in_force` | Rates the vessels as they are now |
| `previous_premium` | An [instance](../building-models/nodes/instances.md) of `premium` | `previous_vessels_input`, `rates_in_force` | Rates the vessels as they were before the change |
| `charge` | Transform | `quote_details_input`, `premium`, `previous_premium`, `previous_pricing_output` | Works out the annual premium and the amount |

`charge` connects to the `pricing_output` input of the [Workbench Output](../building-models/nodes/workbench-output.md).

Inside `premium` are three nodes, in this order:

| Node | Type | Reads | What it does |
|---|---|---|---|
| `vessels_to_rate` | Transform | `vessels`, `rates_in_force` | Puts the name of the rates on each vessel |
| `vessel_rate` | [Rating Step](../building-models/nodes/rating-step.md) | `vessels_to_rate` | Looks up each vessel's rate |
| `total_premium` | Transform | `vessel_rate` | Adds up the vessels' premiums |

`vessels` and `rates_in_force` are the submodel's inputs, and `premium` is its output, from `total_premium`.

The Transform nodes' code is below. On each, choose the input named under **Start from**, then add a **Free code** step holding the code.

### 1. The day whose rates to use

`rating_date` starts from `quote_details_input`:

```python
df = df.join(
    policy_input,
    on=["quote_reference", "quote_option"],
    how="left",
    validate="1:1",
)
df = df.with_columns(
    starts=pl.coalesce("effective_date", "inception_date"),
)
df = df.with_columns(
    rating_date=pl.when(pl.col("rates_from") == "Effective date")
    .then(pl.col("starts"))
    .otherwise(pl.col("inception_date")),
)
```

A new quote has no effective date, so it starts, and is rated, on its inception date.

`rates_in_force` bands the `rating_date` column into a `rates` column:

| Up to | Band name |
|---|---|
| `2026-06-30` | January 2026 |
| | July 2026 |

### 2. Both versions on the same rates

`vessels_to_rate` starts from `vessels`:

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

`total_premium` starts from `vessel_rate`:

```python
df = df.group_by("quote_reference", "quote_option").agg(
    premium=(pl.col("hull_value") * pl.col("rate")).sum(),
)
```

Select the finished `premium` submodel and click **Instance**. Name the instance `previous_premium`, and connect `previous_vessels_input` to its `vessels` input and `rates_in_force` to its `rates_in_force` input. Both versions now go through the same tables, so the difference between them is what the change is worth, and nothing else.

### 3. What to charge

`charge` starts from `quote_details_input`:

```python
df = df.join(
    premium,
    on=["quote_reference", "quote_option"],
    how="left",
    validate="1:1",
)
df = df.join(
    previous_premium,
    on=["quote_reference", "quote_option"],
    how="left",
    validate="1:1",
    suffix="_before",
)
df = df.join(
    previous_pricing_output,
    on=["quote_reference", "quote_option"],
    how="left",
    validate="1:1",
)
df = df.with_columns(
    difference=pl.col("premium").fill_null(0) - pl.col("premium_before").fill_null(0),
    before=pl.col("annual_premium").fill_null(0),
    starts=pl.coalesce("effective_date", "inception_date"),
)
df = df.with_columns(
    days=(pl.col("expiry_date") - pl.col("inception_date")).dt.total_days() + 1,
    days_left=(pl.col("expiry_date") - pl.col("starts")).dt.total_days() + 1,
)
df = df.with_columns(
    part_left=pl.col("days_left") / pl.col("days"),
)
df = df.with_columns(
    annual_premium=pl.when(pl.col("transaction_type") == "cancellation")
    .then(0.0)
    .otherwise(pl.col("before") + pl.col("difference"))
    .round(2),
    amount=pl.when(pl.col("transaction_type") == "cancellation")
    .then(pl.col("cancellation_fee").fill_null(0) - pl.col("before") * pl.col("part_left"))
    .otherwise(pl.col("difference") * pl.col("part_left"))
    .round(2),
)
```

- **An MTA** adds the difference to the annual premium the policy already had, and charges the difference for the days left. The first and last days both count.
- **A cancellation** returns the annual premium for the days left, less the fee.
- **A new quote** has nothing before it. The previous vessels are none and the previous premium is empty, so the difference is the whole price and all of the days are left.

Start from the annual premium that was saved, as this does, and not from a new price of the whole policy. On rates that have gone up since inception, a new price would charge the increase on every vessel, when only one was added.

### What it charges

The policy runs from 1 January to 31 December 2026 and covers two vessels:

| vessel | vessel_type | hull_value |
|---|---|---:|
| Kittiwake | Ferry | 800,000 |
| Razorbill | Tug | 200,000 |

On the January rates it costs 12,000 a year. From 8 August, with 146 of its 365 days left, a tug worth 150,000 is added, or the policy is cancelled:

| Change | Rates from | amount | annual_premium |
|---|---|---:|---:|
| MTA adding the tug | Inception | 1,200 | 15,000 |
| MTA adding the tug | Effective date | 1,320 | 15,300 |
| MTA changing nothing that is rated | Either | 0 | 12,000 |
| Cancellation | Either | -4,800 | 0 |
| Cancellation with a fee of 50 | Either | -4,750 | 0 |
| Cancellation of the MTA on inception rates | Either | -6,000 | 0 |
| Cancellation of the MTA on effective date rates | Either | -6,120 | 0 |

To try it, type the policy into [Preview](preview.md#an-mta-or-a-cancellation) and press **MTA** or **Cancel policy**. Keep a few as [test quotes](preview.md#test-quotes), so a later change to the pipeline shows on them.

## Making it your own

- **What a cancellation returns** is this example's choice, not a rule. Many policies return less than the days left, or nothing. Change `amount` in `charge` to follow your wording.
- **Rates from inception** last only as long as you keep them. While a policy sold on old rates can still be changed, keep the old tables in the pipeline, and with them any old model and any logic that has changed since. Choose between the versions by the rating date, as `rates_in_force` does.
- **A policy's whole premium** is the sum of **amount** over its bound quote and its actioned changes. See [Reading Quotes with SQL](../workbench-deployment/database/reading-quotes.md#policies-and-their-changes).
- **Say how each join's keys match**: `validate` in code, or **Check key cardinality** on a **Join another input** step. Without it Haute has to allow for every row of one table matching every row of the other. The app still builds and prices a small quote, but refuses to price one with many rows, such as a schedule of a thousand vessels.
- **Rate the two versions apart**, as the instance does. Stacking them with **Append inputs** and then joining or grouping the result is refused by the build.

## Comparing a table row by row

When the price depends on which rows changed, join the table to its previous version on the reference, **quote_option** and the table's index. A Transform that starts from `vessels_input` and reads `previous_vessels_input`:

```python
df = df.join(
    previous_vessels_input,
    on=["quote_reference", "quote_option", "vessel"],
    how="full",
    coalesce=True,
    validate="1:1",
    suffix="_before",
)
df = df.with_columns(
    hull_value_change=pl.col("hull_value").fill_null(0)
    - pl.col("hull_value_before").fill_null(0),
)
```

- **Give the table a Typed index** ([The index](schema.md#the-index)). It names the row, so a vessel is matched to itself. A Numbered index holds the row's place, so deleting the first row makes every later row look changed.
- **Make the join a full one.** It keeps a row that was added, which has nothing before it, and a row that was taken off, which has nothing now. A left join loses the rows taken off.
