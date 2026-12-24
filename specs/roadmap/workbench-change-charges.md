# What an MTA or a cancellation charges

The specification of [WB-83](workbench.md#wb-83--haute-works-out-what-an-mta-or-a-cancellation-charges).
Nothing here is built. When it is, these rules move into the
[workbench specification](../workbench/high-level.md) in the same change and this file goes.

The product owner settled the points under In short on 23 December 2026. The rest is worked out from
them.

## In short

- Haute adds a table to every schema, **`transaction_amounts`**: a row for each quote, MTA and
  cancellation, holding what it charges. It has a standard set of fields, and a project adds its own.
- Each field has two amounts: what it is **for the full term**, which the pipeline prices, and what
  this transaction **charges**, which Haute works out.
- Fees are separate from the premium, so a cancellation refunds the premium with or without them.
- The pipeline prices the **full term**, the same for a new quote and an MTA. It never sees the
  version before, the days left or the refund.
- On an MTA the underwriter chooses the **effective date** and the **rates**, inception or the
  effective date's. Haute prices the old and the new details on those rates and charges the
  difference for the days left.
- A cancellation refunds the unused part of what was charged. **Cancelled from inception**, that is
  all of it.
- What Haute works out can be **overridden**, with a reason.
- **Previous version** goes.

## transaction_amounts

One row for each entry: a new quote, a renewal, an MTA or a cancellation. It is Haute's own table,
second in every schema after `quote_details`, and a project's own table cannot take its name.

### The fields

| Field | Filled by | Charged | On |
|---|---|---|---|
| `premium` | The pipeline | Over the term | |
| `policy_fee` | The pipeline | Once | New quotes and renewals |
| `mta_fee` | The underwriter | Once | MTAs |
| `cancellation_fee` | The underwriter | Once | Cancellations |

`cancellation_fee` moves here from `quote_details`. A project adds fields of its own, such as a levy,
an inspection fee or the broker's commission, to the table's **Inputs** (typed by the underwriter) or
its **Outputs** (filled by the pipeline). Every field is a Decimal. An added one has these settings:

| Setting | Choices | A new field starts with |
|---|---|---|
| **Charged** | **Over the term**: changed and refunded for the days left. An output only. **Once**: charged whole, and kept or refunded whole | Over the term for an output, Once for an input |
| **On** | Which entries a Once field is charged on: New quotes and renewals, MTAs, or both; or, for an input, Cancellations alone. An output has no Cancellations, as no pipeline runs on one | New quotes and renewals |
| **Counts in the total** | Off for an amount already inside another, as a commission is inside the premium: worked out and kept, and no part of what the customer pays | On |

The four standard fields show the same settings, fixed.

- **What goes where.** An amount refunded for unused days is Over the term, a percentage of the
  premium among them. An amount charged once is Once, and is never inside `premium`: a share of it
  would be refunded with it.
- **The full term** is the policy's own, inception to expiry, whether six months or eighteen.
- **An MTA fee a pipeline works out** is an added output, Once, on MTAs, with `mta_fee` left empty.
- **Input fields** take Required, a smallest and a largest value and a default, `mta_fee` and
  `cancellation_fee` among them, which hold only on the entries the field is charged on. The default
  is its standard amount.
- **Decimal places.** `premium` holds the table's, 2 until changed, 0 included, and never none. Every
  amount is rounded to it once, half away from zero, as it enters the table: an output by the
  Workbench Output as it fills it, a typed amount as it is read, a charge as it is worked out. So
  what the pipeline's answer shows, what a sum uses, what is stored and what a later change reads
  are one number.
- **A name** is refused when it, or a column Haute makes from it, is one the table already has, and
  when the longest of those would pass the 63 characters a database keeps.

### The columns Haute makes

For a field `levy`, beside it:

| Column | Holds | Set by |
|---|---|---|
| `levy_override` | What is typed over what Haute worked out, signed as a charge | The underwriter, on an MTA or a cancellation |
| `levy_charged` | What this entry charges | Haute |

Every field has both, and an override is held to none of the field's own rules. Then, once in the
table:

| Column | Holds | Set by |
|---|---|---|
| `refund_fees` | Whether a cancellation refunds the Once fields | The underwriter, on a cancellation |
| `override_reason` | Why anything was typed over | The underwriter, on an MTA or a cancellation |
| `total_charged` | The sum of `_charged` over the fields that count in the total | Haute |

- They are made as the form loads, as the quote's identity is, and never written in the project's
  files. The schema pane lists the fields alone, and each field's settings name the columns it has.
  They are placed on sheets and exports as any column.
- `premium` is headed **Full-term premium**, and any other by its name, until the project labels it.
- `schema/transaction_amounts.json` holds what the project sets on Haute's fields, and its own.

**Filling it.** The table has outputs, so the Workbench Output has `transaction_amounts_output`. The
frame connected to it holds `premium`, `policy_fee` and each output the project adds, by name.

**What is typed here is never sent to the pipeline.** The Workbench Input has no
`transaction_amounts_input`. A request holds the typed columns under `transaction_amounts`, which
Haute reads and no node does.

### How it is held

Each column is of one of three kinds, said by one function in Python and one in the view, and
everything that reads or writes the table goes by it:

| | Typed | Priced | Worked out |
|---|---|---|---|
| Columns | The input fields, `_override`, `refund_fees`, `override_reason` | The output fields | `_charged`, `total_charged` |
| Block of the schema | Inputs | Outputs | Inputs, as `validation_passed` is |
| In a request | Yes | No | No |
| Port | None | `transaction_amounts_output` | None |
| A save writes | What the page sent | What was priced | The server's sums, whatever the page sent |
| Amend | Leaves it | Leaves it | Leaves it |
| On the sheets, in an export and in a quote opened again | As an input | As an output, none while the quote holds no price | As an input, so a cancellation shows them with no price |

- The table is kept whole whatever the sheets hide, as `quote_details` is.
- `input_tables` still gives it, as the reader of a request and the store's `input_rows` take the
  columns' types from there. It says that it has no port, and `port_tables` leaves it out.
- A save puts the worked out columns on the row after `with_outputs`, which fills the outputs alone.
- A removed field's columns are out of the form, so they are carried with the row through a save, as
  any column the store keeps is.

### An amount left empty

| Empty | Means |
|---|---|
| An output, on an entry it is charged on, Over the term ones on every entry but a cancellation | It is Required: the quote prices and saves as a draft, and Mark final and Action are stopped. A pipeline with no fee answers 0 |
| An output, on any other entry | Nothing: it is not read |
| A typed field | 0, unless the project made it Required |
| `_charged`, on an entry whose amounts count | 0: the field was added since |

So a fee the pipeline failed to look up is never taken for no fee.

## What each entry charges

A charge is signed: a refund is a negative one.

| Name | What it is |
|---|---|
| days | Expiry date − inception date + 1: the first and last days both count |
| days left | Expiry date − effective date + 1; on a new quote or a renewal, days |
| old, new | What the pipeline prices the version being changed, and the MTA, at for the full term |
| the term's charges | What each bound and actioned entry of the term charged, to the version being changed |

| | An Over the term field | A Once field |
|---|---|---|
| New quote, renewal | The amount | The amount, if it is charged on one; else 0 |
| MTA | (new − old) × days left ÷ days | The amount **new** came with, or typed, if it is charged on one; else 0 |
| Cancellation | −(the sum of each of the term's charges × its unused share) | The amount typed, if it is charged on one; else 0, or with `refund_fees` ticked −(the sum of the term's charges) |
| Either change, overridden | What is typed | What is typed |

A charge's **unused share** is the days left on the cancellation ÷ the days left when that charge took
effect, and never more than 1.

- **Why each charge by its own days.** 12,000 charged for 365 days and 1,200 charged for the last 146
  are both part used. With 146 left, 4,800 of the first is unused and all 1,200 of the second: 6,000,
  what the policy's full-term premium of 15,000 comes to for those days. No premium in force has to
  be kept, nor an override put back to a full term.
- **Rounding.** Old, new and the term's charges are already rounded, as they entered the table. The
  sum is rounded once, and an unused share never.
- **Exact arithmetic.** The sums are made on exact fractions of the numbers as they are written
  (`Fraction(repr(value))`), never on binary floats, so a half is a half. One module does them,
  `src/haute/_workbench_charge.py`; the browser never does, and shows what the server answers.
- **Charges that can be used.** Each entry keeps the names of the fields its total was made of:
  those that counted in the total and charged other than 0. A cancellation uses an entry's charges
  while they count ([below](#what-the-store-keeps)) and while those names are the ones today's
  settings give: the fields that count in the total, are not charged on cancellations, and hold other
  than 0 on that entry. A field removed, renamed, moved in or out of the total or moved to
  cancellations since it was charged leaves the two apart. So with a premium of 100 and a commission
  of 20 outside the total, for which the customer paid 100, counting the commission later never
  refunds 120. While any entry of the term has charges that cannot be used, no refund is worked out
  for any field, saying which entry and why, and the underwriter types each.
- **Once or Over the term** is by the field's setting on the day of the cancellation. Neither refunds
  more than was charged.

### Worked examples

A policy from 1 January to 31 December 2026 costs 12,000: a ferry for 8,000 and a tug for 4,000. From
8 August 146 of its 365 days are left. The effective date's rates are all 10% higher. `premium`:

| Change on 8 August | Rates | Old | New | Charged | Refund if cancelled that day |
|---|---|---:|---:|---:|---:|
| None | | | | | 4,800 |
| A second tug, worth 3,000 | Inception | 12,000 | 15,000 | 1,200 | 6,000 |
| The same | Effective date | 13,200 | 16,500 | 1,320 | 6,120 |
| The first tug taken off | Inception | 12,000 | 8,000 | −1,600 | 3,200 |
| The same | Effective date | 13,200 | 8,800 | −1,760 | 3,040 |
| The first tug swapped for its like | Inception | 12,000 | 12,000 | 0 | 4,800 |
| The same | Effective date | 13,200 | 13,200 | 0 | 4,800 |
| The same, 160 typed over it | Effective date | 13,200 | 13,200 | 160 | 4,960 |

With a policy fee of 100, an MTA fee of 25 and an added levy of 5% of the premium, Over the term, and
the second tug added on inception rates:

| Entry | `premium_charged` | `levy_charged` | Fees charged | `total_charged` |
|---|---:|---:|---:|---:|
| New quote | 12,000 | 600 | 100 | 12,700 |
| MTA | 1,200 | 60 | 25 | 1,285 |
| Then cancelled on 8 August, fees kept, with a fee of 50 | −6,000 | −300 | 50 | −6,250 |
| Or with fees refunded | −6,000 | −300 | −75 | −6,375 |
| Or cancelled from inception, fees refunded and no fee | −13,200 | −660 | −125 | −13,985 |

## The columns of quote_details

What a change is, beside its date and reason:

| Column | Type | Set by | On |
|---|---|---|---|
| `cancelled_from_inception` | True/false | The underwriter | A cancellation |
| `rates_basis` | Text, `Inception` or `Effective date` | The underwriter | An MTA |
| `rating_date` | Date | Haute | Every entry |

They come after `cancellation_reason`, where `cancellation_fee` was. All three are in a request.

**`rating_date`** is the day whose rates price the entry: the effective date on an MTA whose
`rates_basis` is `Effective date`, and the inception date on every other entry, so a renewal is on its
own. One function works it out, `rating_date(details)`, for the reader, the store and the sheets. A
request can leave it out; one giving another day than Haute works out is refused, naming both. It is
stored as every column of `quote_details` is, so SQL can group a book by the rates it was sold on, and
every write of a quote's details sets it.

The pipeline looks its rates up by it. One that takes no notice of it prices both choices alike, and
rates from inception are there only as long as the pipeline keeps them.

## Which columns take typing

`CHANGE_DETAILS` says it for `quote_details` alone, by column name. It becomes one rule over both of
Haute's tables, `typed_on(table, column)`, held once in Python and once in the view, and everything
that names `quote_details` for it asks the rule: `locked_inputs`, `untyped_details`, `as_cancelled`,
`CHANGE_CHECKS`, the columns Amend leaves alone, and those an Import does not read.

| Column | Takes typing on |
|---|---|
| `cancelled_from_inception`, `cancellation_reason`, `refund_fees` | A cancellation |
| `rates_basis` | An MTA |
| `effective_date`, `override_reason`, `_override` | An MTA and a cancellation; but on an MTA, no override of a field typed on MTAs or charged on cancellations |
| A typed field | The entries it is charged on |

On any other entry each of these is empty and takes no typing, whatever a page sends. `rating_date`,
`_charged` and `total_charged` take no typing on any entry and are of every one: a `_charged` amount or
a total is empty only where it is not worked out yet, or cannot be.

- **Amend** changes none of them on a bound quote or an MTA.
- **Import** reads none of them.
- **A quote made from another.** A duplicate, a renewal and an alternative of a quote take its typed
  fields charged on new quotes. An alternative of an MTA takes its rates and its typed fields, and no
  override. An MTA and a cancellation start with their typed fields' defaults. None takes a
  `_charged` amount.

## Pricing an MTA

A request holds the version being changed under `haute_previous`, which Haute reads and no node does:

```json
{
  "quote_details": {"quote_reference": "ABC-1", "quote_option": 3, "transaction_type": "mta",
                    "effective_date": "2026-08-08", "rates_basis": "Effective date"},
  "transaction_amounts": {"mta_fee": 25},
  "policy": {"sum_insured": 500000},
  "haute_previous": {
    "inputs": {"quote_details": {"inception_date": "2026-01-01", "expiry_date": "2026-12-31",
                                 "rating_date": "2026-01-01"},
               "policy": {"sum_insured": 400000}},
    "earliest": "2026-01-01",
    "priced": {"premium": 12000, "policy_fee": 100},
    "charges": [{"option": 1, "from": "2026-01-01", "counted": ["policy_fee", "premium"],
                 "amounts": {"premium": 12000, "policy_fee": 100}}]
  }
}
```

- `inputs` is as it is now, without `transaction_amounts`.
- `earliest` is the first day a change of the version can take effect on, the last amendment's date
  among what decides it. It is what the store works out now and hands its checks (`_earliest`), so a
  change made in Preview or a test quote is refused the same days.
- `priced` is the version's own outputs of `transaction_amounts`, for the first notice below.
- `charges` is the term's charges, an entry each in the order they were made: its option; the day it
  took effect, which is the inception date on a new quote or a renewal; the names its total was made
  of; and in `amounts` each field's `_charged` by the field's name. One whose amounts do not count
  holds its option and day alone. An MTA uses it only for what is shown.

*The two prices.* They differ by what the underwriter changed and by nothing else:

- **New** is the request without `haute_previous`.
- **Old** is the same request with every input the version holds in place of the MTA's own, but what
  says what the change is: the identity, `transaction_type`, the columns above that take typing on an
  MTA, `rating_date` and what else Haute sets stay the MTA's. So a pipeline that adds an amount to
  `premium` on every MTA adds it to both, and it is not charged.

*Once fields* are never a difference. An output charged on MTAs is what **new** came with. The
`policy_fee` a pipeline answers on an MTA is not read, so one that takes no notice of
`transaction_type` does not charge it again.

*Both rates.* A Refresh prices the two on the rates chosen, then again on the other, so the
underwriter sees each total before choosing: four pricings, or two when the effective date is the
inception date. They run one after the other within the one time limit a pricing has. The first two
are the answer. The other two are only for comparing, so whatever happens to them, running out of
time among them, that choice shows why and the answer stands. A pricing left running past the limit
keeps its place until it ends, as now.

A save prices the first two alone. The page keeps the other choice's total from its last Refresh,
unless the save says the price moved: that total is then cleared until the next Refresh.

| What cannot be priced | What happens |
|---|---|
| New, on the rates chosen | The MTA is not priced, refused as any quote is, naming why |
| New, with an output it is charged for empty | It is priced, and Haute works out no charge for that field. The output is Required, so Action is stopped, with an override or without |
| Old, on the rates chosen, or an Over the term amount of it is empty | It is priced, and Haute works out no charge for those fields, saying why. The underwriter can type each |
| Either, on the other rates, or no time is left for them | That choice shows why in place of its total |
| An app too busy to price | Refused to be tried again, as any pricing is |

The MTA's outputs are those of **new** on the rates chosen, saved as the pipeline answered them. On
the effective date's rates `premium` so holds 16,500: what the policy would cost sold that day.

## A cancellation

It is not priced: no pipeline runs, so it needs no release's price and its outputs are empty. Its
charges are worked out as it is made, and again at every save and whenever its panel's boxes change.

- Its inputs are the cancelled version's, as now, but for the columns typed on a cancellation.
- `haute_previous` holds `inputs`, `earliest` and `charges`, and no `priced`.
- An Export writes its details with its outputs empty, and the workbook names no release.
- Its validations are the pipeline's, so none is checked.
- **Fees.** `refund_fees` starts unticked, so fees are kept. Ticked, every Once field of the term is
  refunded whole. To refund some of them, or part of one, the underwriter types over it: 0 to keep
  one, or what goes back.
- **An entry whose charges cannot be used**, as one bound before this was built, leaves the refund of
  every field unworked out: "ABC-1/1 holds no amounts, so type each refund", or "ABC-1/1 was charged on
  fields that have changed since, so type each refund".

### Cancelled from inception

Ticked, the server sets `effective_date` to the inception date and it takes no typing, so the two
never disagree. Unticked, the date is emptied to be typed.

- **The refund** needs no rule of its own: no charge is part used, so every unused share is 1.
- **Its fees.** Ticking it also ticks `refund_fees` and empties the cancellation's typed fields, and
  unticking it undoes both, putting their defaults back. Each happens once, as the box is pressed, and
  can be changed after.
- **Its date** can be before the MTAs and amendments already made. It is the one change that can,
  and only by the tick: the same date typed is refused as before the last change. The version it
  cancels keeps its own earliest day, so Undo leaves the dates as they were.
- **The term** reads **Cancelled from inception** as soon as it is actioned, even where its
  inception is still to come, and is in force on no day. So does the policy in the Quotes list where
  that term is the one it is listed by, counted under Cancelled. No other term changes: with next
  year's renewal cancelled from inception, this year's cover still reads Bound.
- **The next term** can begin from the inception date, as from any cancellation's date.
- Undo action and the overrides are as on any cancellation.

## What the underwriter sees

*Making a change.* The window asks an MTA's effective date and its rates, **Inception** chosen, with
the details that take typing as now; and a cancellation's **Cancelled from inception**, effective
date, reason, `cancellation_fee` and **Refund fees**.

*The charge panel.* Under the bar of an MTA or a cancellation, in the app and in Preview, above the
sheets and part of no sheet. An analyst places nothing for it.

| On an MTA | On a cancellation |
|---|---|
| Effective date | Cancelled from inception |
| Rates: Inception and Effective date, each with its total | Effective date and reason |
| A line for each field: before, after, charged, override | Refund fees |
| Total | A line for each field: charged so far, refund, override |
| The reason, once anything is typed over | Total refunded, or to pay |
| What changed, folded, with how many | The reason, once anything is typed over |
| Notices | Notices |

- **A line** shows for every Over the term field, every Once field charged on the entry, and on a
  cancellation every Once field the term was charged. A field typed on the entry has its own box in
  place of an override, and an override beside it only on a cancellation of a term charged it, as
  one moved to cancellations since. An MTA has **Add a fee or refund**, which shows the other Once
  fields, so a policy fee can be given back or charged. A field outside the total is below it.
- **Signs.** A cancellation's boxes ask for the refund, and turn its sign to be stored. An MTA's ask
  for the charge.
- Its boxes are the cells of the two tables, so one an analyst also put on a sheet holds the same
  value. They take typing exactly when the sheets do.
- **What changed** lists every input that differs between the two versions but those of
  `transaction_amounts`: the table, the row, the column and both values, a row added or taken off
  whole. A field added to the form since the policy was bound is empty on the old version, and is
  here. Rows match by their index; in a Numbered table two rows holding the same match first, so
  deleting the first row does not list all those after it.
- Unpriced since it was typed in, the amounts show as the prices do then.
- Actioned, or opened again later, it shows what the last save worked out.

*Notices*, none of which stops anything:

| When | Said |
|---|---|
| The version's own `rating_date` is the MTA's, and an Over the term field of old is not what it was priced at, in `priced` | "The old details now price at 12,150, and were priced at 12,000. The charge may not be what was paid." |
| On the effective date's rates, a row is taken off or the premium's charge is below 0 | "What is taken off is refunded at 8 August's rates, not at what was paid." |
| A field's charge would take what the term was charged for it below 0 | "This refunds more premium than was charged." |
| A cancellation's total is above 0 | "This cancellation charges the customer." |

The first has two causes, which the docs give: the pipeline no longer keeps the old rates, or the
version was amended since it was priced.

## What the store keeps

`transaction_amounts` is a table of the database as every table of the schema is, keyed by the
reference and the option.

*A save* writes its whole row, in the save's one transaction: the typed fields the page sent, the
outputs as priced, and the columns Haute works out from the server's own sums, whatever the page sent
under their names. A save without a price leaves its outputs and Haute's columns empty, but on a
cancellation, which has no price to wait for. The charges rest on the version being changed as it was
read. A save made after that version moved on is refused as out of date, as now, so a charge never
rests on one that has.

*`charge_version`* is one of the store's own columns of `quote_details`, beside `content_version`,
which it is set to when the amounts are worked out. **An entry's amounts count only while the two
are equal.** A release from before this saves a quote without knowing the table, moving
`content_version` on and leaving the amounts, so after going back to one and forward again such a
quote holds no amounts that count rather than old ones. An amendment changes no amount, and moves
both on together while they are equal, and leaves `charge_version` alone when they are not.
*`charge_fields`*, beside it, is the names the entry's total was made of, in order and separated by
commas, written with the amounts.

*`QuoteBook.previous`* answers `haute_previous` for an entry: the version's inputs, what it was priced
at and the term's charges, read in one transaction.

*Checks.* `quote_checks` holds these beside those there are:

| Entry | Check |
|---|---|
| New quote, MTA | Each output charged on it is Required |
| Each | A typed field's rules, on the entries it is charged on and no other |
| MTA | `effective_date`: Required, and the period. `rates_basis`: Required, and one of its two values. Each field charged on an MTA, over the term or once, has its `_charged`: "Could not be worked out: type what it charges" |
| Cancellation | `effective_date`: Required, and the period unless from inception. `cancellation_reason`: Required. Every field's `_charged`, said as an MTA's |
| Either change | `override_reason`: Required once anything is typed over |

None of a cancellation's outputs or validations is checked. `validation_passed` says what the checks
come to. The view's copy, `frontend/src/utils/quoteChecks.ts`, makes the same.

*What each step needs:*

| Step | Rule |
|---|---|
| Mark final | As now, with the outputs held |
| Bind | Refused while the quote's amounts do not count, as those of one marked final before this was built: "ABC-1/1 holds no amounts: amend it, then save it and mark it final again" |
| MTA, Cancel policy | As now, and no longer off for a setting |
| Action | In date and passing its checks; an MTA priced on the running release, as now; a cancellation needs no release's price |
| Amend a bound quote or an MTA | Prices what is stored and what is typed on the entry's own rating date, with no `haute_previous`. None of the amounts or choices changes |
| Undo | As now; the amounts are kept |

*What the history keeps.* `haute_activity` gains `charge`, JSON text. A save's row holds in it what was
worked out: the rates chosen and their rating date, days and days left, each field's old and new or
why not, Haute's own figure and what was typed over it, the reason, the term's charges, the total and
the notices. The history shows its total, and each override with the reason. The panel of a saved
entry is drawn from it, the other choice's total left out until the next Refresh.

### Fields changed while policies run

| Change | What follows |
|---|---|
| A field added | Entries saved before hold nothing for it, which is 0. An MTA charges the difference between old and new on it, as on any field |
| A field in the total removed | Its columns stay in the database. The refund of a policy charged it is typed, as its total was made of a field there is no longer |
| A field renamed | In the schema pane its columns are renamed with it wherever they are used: the sheets, the exports, the sample and `previous.json`. In the database they are new columns, as any renamed field's is, and until the old values are moved to them it is as one removed |
| **Counts in the total** changed | As one removed, for a policy charged it |
| **On** changed to Cancellations | As one removed, for a policy charged it |
| **Charged** or **On** changed otherwise | Charges already saved stay as they are. A later cancellation refunds them by the new setting |

So the docs say to have the pipeline answer 0 for a field no longer wanted until the policies charged
it have ended, and to add a new field rather than change what one means.

### Projects and databases from before

- **A project** takes the table when it is opened, and is written with it at its next save.
  `quote_details.cancellation_fee` is retired, and a field placed on a sheet for it shows **Missing
  column**, as one for any column taken out does. Its label and limits are set again on the new one.
- **A pipeline** fills nothing until a frame is connected, so its quotes save as drafts and are not
  marked final: "transaction_amounts.Full-term premium needs a value".
- **A hosted database** gains the table and the columns through the SQL the schema pane exports. Until
  it is run the app opens no quote, naming them.
- **Policies already bound** hold no amounts. They take an MTA. A cancellation of one asks for each
  refund to be typed. The docs give the SQL that fills them in from the project's own premium
  column, a row of `transaction_amounts` for each bound and actioned entry with its `_charged`
  columns, its total and the old `cancellation_fee`, `charge_fields`, and `charge_version` set to
  its `content_version`; and the query listing the entries whose amounts are missing or do not
  count, for the first release with this and for any return from an earlier one.

## Where a change is priced

One module makes the requests and the sums, given a way to price one request. Everything that prices
a change goes through it, so all of them charge alike:

| Where | What changes |
|---|---|
| The app's price route | Answers `charge` beside the tables: each field's amounts, the totals, what changed and the notices. For a new quote, its charges. A cancellation's `tables` are empty |
| The app's save | The same on the rates chosen, worked out again on the server. What the page shows is never saved: it sends the `_charged` amounts it shows (`shown_charge`) beside its tables, and the save says the price moved when any differs, as when only the old details' price did |
| Preview | A route of its own, `POST /api/workbench/price`, taking what a preview of the Workbench Output takes, runs each pricing on the pipeline open in the editor and answers the tables and `charge`. Preview prices every sample through it |
| A test quote | Its `input` holds `haute_previous`, and its `expected` a `haute_charge` of any of the `_charged` columns and `total_charged`, each compared as any number is, within its tolerance. A cancellation's `expected` holds that alone |
| `haute app test`, and the test-quote run of a workbench project's CI | Price a change as above |
| `haute deploy`, `haute smoke` and `haute impact`, which send test quotes to an endpoint | Take them through one function, `endpoint_cases`. It leaves out an MTA or a cancellation, saying how many: "2 test quotes are MTAs or cancellations, which the endpoint does not price: left out". A new quote is sent without its `transaction_amounts`, and its expected outputs are compared without `haute_charge`. A folder holding nothing else is refused as an empty one is |
| The impact report | Compares the `_charged` amounts too. `GET .../previous` answers the new shape, so a change on an app from an earlier Haute is not compared, saying so |

*Preview.* MTA asks the date and the rates, and Cancel policy the date or the tick; the rest is typed
in the panel. The version it changes is what was priced: its inputs, its outputs of
`transaction_amounts`, the earliest day it can be changed from, and the term's charges, which are
those the version was given, if it is an MTA itself, and then its own. `previous.json` keeps it in the
new shape. The buttons are as now: a new quote can be made an MTA or a cancellation, and a priced MTA
a cancellation, which refunds both entries. Preview makes no MTA of an MTA, as **Close MTA** is in its
place; the app does.

*In the editor*, a Workbench Input on a sample that is a change gives the sample's own details with
its `rating_date`, and nothing of the version before. A cancellation's sample previews at the full
term, as a new quote on its details would.

*A deployed endpoint* answers `transaction_amounts` with the outputs the pipeline filled, and works
nothing out. It refuses `transaction_type` `mta` and `cancellation`, `haute_previous`, and a
`transaction_amounts` in a request: "this endpoint prices new quotes; an MTA or a cancellation is
priced by the underwriter app". It never prices one as a new quote. Haute's own pricings say so to the
reader (`QuoteRequest`), so a caller cannot. Its schema no longer holds `haute_previous`.

*A Show when* tests the table's fields as any column, and none of the columns Haute makes in it, as it
tests no `validation_passed`.

## What goes

- The Workbench Input's **Previous version** setting, its panel, and its `previous_<table>_input` and
  `previous_<table>_output` ports, with the refusal to build while nothing reads them. The node then
  has no settings.
- A config file still holding `previous_version` has it removed as a retired field, as any setting
  Haute no longer has. A connection from a port that is gone is refused naming it, to be deleted in
  the editor.
- The version before as an earlier Haute kept it, with `outputs` and no charges. In `previous.json` it
  is read as holding none, so the project opens, and Preview refuses to price the sample until it is
  closed, naming the buttons of what it is: "The sample is an MTA of a quote an earlier Haute kept:
  press Close MTA, then MTA again", or "a cancellation", **Close cancellation** and **Cancel policy**. A
  test quote holding one fails, saying to open it in Preview, make it again the same way and save it.
  Nothing is converted, as the charges are not in it.
- `previous_version` in the app's release answer.
- The example pipeline of `docs/building-the-workbench/mtas-and-cancellations.md`, and the tests of
  the ports.

A pipeline built for Previous version has to stop working out part of a year itself, or a change is
cut down to the days left twice. Haute cannot see that it does, so the docs lead with it.

## Building it

One package on one branch, in this order, each step leaving its tests green:

1. **The table.** `transaction_amounts` in every form, its fields and settings in the schema pane and
   the project's files, the columns Haute makes, and `typed_on`. `cancellation_fee` stays where it is.
2. **What a new quote charges.** The table in the store, `charge_version`, the outputs Required, and
   Bind's rule.
3. **The sums.** `_workbench_charge.py`, with every figure in this file as its tests.
4. **The change over.** `quote_details`' three columns, `cancellation_fee` moved, and the app's routes,
   the store, Preview, the test quotes, the impact report and the endpoint pricing a change through
   the module, and Previous version gone, in one commit: with both in place a change could be charged
   two ways.
5. **The panel and the windows**, in the app and in Preview, with Cancelled from inception.
6. **The docs.**

## For the docs

- `docs/building-the-workbench/mtas-and-cancellations.md`, rewritten around the table: what Haute
  works out, `premium` for the full term and without fees, adding a levy and a commission, an MTA fee
  the pipeline works out, the rates and `rating_date` with a Banding of it into a rate table's
  versions, the notices and what causes each, and what a pipeline built for Previous version takes
  out.
- `schema.md`: **Transaction amounts**, its fields, the settings and the columns Haute makes; the new
  columns of `quote_details`; changing a field while policies run. It says to show Haute's `premium`
  on the sheets rather than a second one of the project's own.
- `underwriter-app.md`: the panel, the overrides, refunding fees, Cancelled from inception.
- `workbench-output.md`: `transaction_amounts_output`. `workbench-input.md`: the setting removed.
  `preview.md`: the windows and the test quotes.
- `reading-quotes.md`: the two amounts and when they count; what each term of a policy cost (below);
  and the SQL for policies already bound.

A term's cost is a sum only while every entry in it holds amounts that count, and `NULL` otherwise, so
missing or old amounts are never read as 0. The same query serves every project:

```sql
SELECT d.quote_reference, COALESCE(d.term, 1) AS term,
       CASE WHEN COUNT(*) = COUNT(CASE WHEN d.charge_version = d.content_version
                                       THEN a.total_charged END)
            THEN SUM(a.premium_charged) END AS premium,
       CASE WHEN COUNT(*) = COUNT(CASE WHEN d.charge_version = d.content_version
                                       THEN a.total_charged END)
            THEN SUM(a.total_charged) END AS total
FROM quote_details AS d
LEFT JOIN transaction_amounts AS a
  ON a.quote_reference = d.quote_reference AND a.quote_option = d.quote_option
WHERE d.stage IN ('bound', 'actioned')
GROUP BY d.quote_reference, COALESCE(d.term, 1);
```

## Set aside

- **Ticking Premium on a column of the project's own.** Its name differs from project to project, so
  no one query or screen could name it, and fees needed more ticks.
- **A premium in force kept beside the two amounts.** The charges and their dates give the same
  refund, and it had to be rounded and an override put back to a full term to keep it.
- **One fee field for every entry.** A pipeline that takes no notice of `transaction_type` would
  charge its new-business fee on every MTA.
- **Fees as a difference of old and new.** Both are priced as an MTA, so an MTA's own fee would cancel
  out.
- **A row for each amount** in place of a column. The pipeline would fill a many-row table, and every
  line of a report would join it.
- **Re-rating the whole policy** on the effective date's rates and charging the difference: the
  customer pays a rate rise on cover already bought, 1,800 in the second row of the examples where the
  tug costs 1,320.
- **Pricing what is taken off and what is added apart**, or a rating date for each row. Each puts a
  few cases right and makes every product harder. The overrides cover those.
- **The pipeline reading the version before.** Every project builds the same arithmetic, and a slip
  in it mis-prices without saying so.
- **Rules for a kind of amount**, such as a tax's or a commission's. They differ by country and change,
  and Haute knows only how an amount is charged.

*Not in the first version:* an amount for each vessel or other row; short-period scales and minimum
retained premiums that Haute works out; an override that moves the fields worked out from it; a change
that extends the policy; and an MTA or a cancellation through a deployed endpoint.

## Tests

1. Each row of both worked examples charges what it says in the app, in Preview and as a test quote,
   from one form with a levy added and nothing else built.
2. MTAs on both rates with overrides among them, then a cancellation, sum to the policy's cost worked
   out day by day, to within half of the last decimal place for each amount rounded.
3. On a 365-day policy at 365: 10 typed with two days left and an MTA worth 365 on the last day, which
   charges 1; cancelling that day refunds 7. A policy of 6,000 from 1 January to 30 June 2026
   cancelled on 2 April refunds 2,983.43.
4. Rounding: a charge of exactly half a penny goes away from zero on both signs, and with 0 decimal
   places. A sum that a binary float gets wrong is right. On a 365-day policy at 3,650, 1.01 typed
   with six days left and a cancellation with three left refund 30.51, the same worked out from the
   store, from a request, from `previous.json` and by hand. Old at 100.004 and new at 100.006, on an
   MTA from the inception date, are 100.00 and 100.01 and charge 0.01: at a Refresh, saved, opened
   again, in Preview and from `previous.json`; and a deployed endpoint answers 100.01 for the second.
5. Fees: a cancellation keeps them, refunds them all with the tick, and with one typed over refunds the
   rest. An MTA charges its fee once, whatever the pipeline answers for `policy_fee`, and gives a
   policy fee back when it is typed. The default of `mta_fee` is on a new MTA and on no other entry.
6. An added field: Over the term, and outside the total; Once, answered by the pipeline on MTAs; Once,
   typed on cancellations. Each is charged and refunded by its settings in the app, in Preview and as a
   test quote.
7. The schema refuses a table named `transaction_amounts`, a field named as a column Haute makes,
   one named `total`, one that would make another field's column, one too long, an Over the term
   input, a Once output on cancellations, a Once field on cancellations and on anything else, one on
   nothing, and a type other than Decimal.
8. An output left empty stops Mark final on the entries it is charged on and no other, and a typed one
   left empty charges 0.
9. An MTA whose old version cannot be priced shows why, is actioned with each charge typed and a
   reason, and not without either. One whose own details cannot be priced, or whose premium is empty,
   is not actioned on a typed charge.
10. A pipeline that adds 50 to `premium` on every MTA charges nothing for it. One that reads no
    `rating_date` shows one total twice. Rates missing for the other choice, or a pipeline that hangs
    on them until the time limit, show why there, and the chosen charge is answered and saved. A save
    prices twice.
11. Each notice shows on the examples it is for and on no other.
12. What changed lists a field added to the form since, a row added and one taken off, and one row,
    not every row, when the first of a Numbered table is deleted.
13. Cancelled from inception after an MTA and an amendment dated later, a policy costs 0, or the fees
    kept; the same date typed is refused, and so is any day before the amendment, in the app and from
    a test quote; undone, the MTA stands as it did. A renewal cancelled before
    it begins leaves the term in force Bound. The next term is bound from the same day.
14. A cancellation is made, saved, actioned, undone and exported with the pipeline failing on every
    quote.
15. Whatever a page sends as a `_charged` amount or a total, the save keeps the server's. Saved,
    opened, amended and exported, an entry keeps every amount, with the fields hidden on the sheets
    and with a removed field's columns beside them; a cancellation shows its own with no price. With
    the new outputs unchanged and only the old details' price moved since the page was priced, a save
    says the price moved, and the page clears the other choice's total. With the version amended, or
    changed by another's Action, while an MTA is priced, the save is refused and nothing is written.
16. A policy bound before this takes an MTA, and a cancellation with each refund typed; filled in with
    SQL, its refund is worked out. A final quote from before is not bound until it is saved again. A
    quote saved by a release from before this, after one with it, holds no amounts that count, and
    stays so when it is bound by the earlier release and amended by this one. The query of what a term
    cost answers `NULL` for it, and the sum once it is filled in. The app opens no quote before its SQL
    is run, and an earlier release still saves after.
17. A field added after a policy is bound counts as 0 on it: the policy's cost and its refund are
    what they were. With a premium of 100 and a commission of 20 outside the total, counting the
    commission after it was charged works out no refund, and neither does removing or renaming a
    levy that was charged, moving a typed fee that was charged to cancellations, or taking a fee of
    20 out of the total while a commission of 20 is counted; each is typed. The fee moved, charged
    at 20 with a smallest value of 0, is refunded by typing 20 over it, and the cancellation is
    actioned. The renamed levy's values and name moved in the database, the refund is worked out
    again. A field named `option` is charged and refunded as any.
18. A deployed endpoint answers the outputs of `transaction_amounts`, and refuses an MTA, a
    cancellation, a request holding `transaction_amounts`, a new quote sent with `haute_previous`, and
    a `rating_date` that is not the inception date, on the container and on Databricks. With an MTA
    among the test quotes, and a new quote holding a typed fee and a `haute_charge`, `haute deploy`,
    `haute smoke` and `haute impact` leave the first out, saying so, and pass on the second.
19. An amended bound quote and an amended MTA keep every amount, and are warned of on their own rating
    dates. An Import, a duplicate, a renewal and an alternative take what is said above and no more.
20. The view's rules of what takes typing, and its checks, agree with the server's on each case above,
    from one set of examples.
21. In Preview a new quote made an MTA, reloaded, and made a cancellation refunds both entries once.
22. A project whose sample an earlier Haute made an MTA, and one it made a cancellation, each opens,
    names the buttons to press, and prices once it is closed and made again.
