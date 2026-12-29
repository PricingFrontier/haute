# Reading Quotes with SQL

The app keeps each quote in your schema's own tables, so a report reads them with plain SQL.

---

## How the tables are laid out

Each table in your schema is a database table of the same name, `quote_details` included. Its columns are the schema's columns under the same names, the inputs first and then the outputs. So an item and its price are in one row.

| Schema type | Database type |
|---|---|
| Integer | A 64-bit integer |
| Decimal | A double-precision number |
| Text | Text |
| True/false | A boolean |
| Date | A date |

Decimals are double-precision numbers, so a sum of them can end in `.0000000001`: round it in the report. Every time is in UTC.

## The key columns

Every row holds the quote's reference (**quote_reference**, or the name your schema gives it) and **quote_option**. A row of a many-row table holds its index too, in a column with the name you gave the index. What that column holds depends on the [kind of index](../../building-the-workbench/schema.md#the-index):

| Index | The column holds |
|---|---|
| **Numbered** | The row's place on its sheet, blank rows counted. In a table of outputs alone, the row's place in the order pricing returns the rows |
| **Typed** | The row's value: what the underwriter typed, or in a table of outputs alone what pricing returned |
| **A row for each value** | The value that the row is for |

Changing an index to **Numbered** leaves the rows already saved as they are: each keeps what was typed in it until its quote is saved again. The app shows and exports those rows by their place on the sheet, so a key read from the database can differ from the one on the screen.

## Example queries

Say which quotes you mean in every query. The tables hold drafts, offers, policies and archived quotes alike, and an MTA holds the whole policy again, so a sum over every row counts the same cover more than once. A reference can be [used again](../../building-the-workbench/underwriter-app.md#new-quote) once its quotes are archived, so an archived quote may be for a different insured from the one now under that reference.

The premium written with each broker, refunds taken off. Join tables on the reference and **quote_option**:

```sql
SELECT d.broker, SUM(t.premium_charged) AS written_premium
FROM quote_details AS d
JOIN transaction_details AS t ON t.quote_reference = d.quote_reference
                             AND t.quote_option = d.quote_option
WHERE d.stage IN ('bound', 'actioned')
GROUP BY d.broker;
```

The vessels on the quotes now on offer, with the price of each type. An item and its price are in one row:

```sql
SELECT v.vessel_type, COUNT(*) AS vessels, SUM(v.vessel_premium) AS premium
FROM quote_details AS d
JOIN vessels AS v ON v.quote_reference = d.quote_reference
                 AND v.quote_option = d.quote_option
WHERE d.stage = 'final'
  AND CAST(d.archived AS INTEGER) = 0
  AND NOT EXISTS (
    SELECT 1
    FROM quote_details AS b
    WHERE b.quote_reference = d.quote_reference
      AND COALESCE(b.term, 1) = COALESCE(d.term, 1)
      AND b.stage = 'bound'
  )
GROUP BY v.vessel_type;
```

A quote marked final stays `final` when it is archived, and when another option is bound instead of it, so the query leaves both out.

## Policies and their changes

A bound quote is a policy. Each [MTA and cancellation](../../building-the-workbench/underwriter-app.md#mtas-and-cancellations) of it is a quote of its own under the policy's reference, with the next **quote_option**. It holds the whole policy as the change leaves it, not only what changed.

| Column | Table | Holds |
|---|---|---|
| **transaction_type** | `transaction_details` | `quote` on a quote, a renewal among them, or `mta` or `cancellation`. **is_renewal**, in `quote_details`, is ticked on a quote made with **Renew** |
| **effective_date** | `transaction_details` | The day the change takes effect. Empty on a quote |
| **stage** | `quote_details` | `draft`, `final`, `bound`, `declined` or `not_taken_up` for a quote. An MTA or a cancellation is at `quote` until it is actioned, then `actioned` |
| **term** | `quote_details` | Which of the reference's terms it is in, from 1. A [renewal](../../building-the-workbench/underwriter-app.md#renewing-a-policy) that keeps the policy's reference is in the next. A term keeps its number whatever happens to the one before, so it isn't a count of years. It can be empty on a quote saved before Haute had the column, which is in term 1 |

The option of each policy in force on a day, here 8 August 2026:

```sql
SELECT d.quote_reference, d.quote_option
FROM quote_details AS d
JOIN transaction_details AS t ON t.quote_reference = d.quote_reference
                             AND t.quote_option = d.quote_option
WHERE d.stage IN ('bound', 'actioned')
  AND t.transaction_type <> 'cancellation'
  AND d.inception_date <= '2026-08-08'
  AND d.expiry_date >= '2026-08-08'
  AND COALESCE(t.effective_date, d.inception_date) <= '2026-08-08'
  AND NOT EXISTS (
    SELECT 1
    FROM quote_details AS v
    JOIN transaction_details AS w ON w.quote_reference = v.quote_reference
                                 AND w.quote_option = v.quote_option
    WHERE v.quote_reference = d.quote_reference
      AND v.stage IN ('bound', 'actioned')
      AND COALESCE(w.effective_date, v.inception_date) <= '2026-08-08'
      AND (COALESCE(v.term, 1) > COALESCE(d.term, 1)
           OR (COALESCE(v.term, 1) = COALESCE(d.term, 1)
               AND v.quote_option > d.quote_option))
  );
```

The one in force is the highest option to have started in the newest term to have begun. An MTA [made out of order](../../building-the-workbench/mtas-and-cancellations.md#mtas-made-out-of-order) holds what the later-dated one changed too, so between the two dates it shows that change early. A policy is not in force on the day its cancellation takes effect. If your project's [**Cover ends**](../../building-the-workbench/schema.md#when-cover-ends) is **Start of the day**, it is not in force on its expiry date either: write `d.expiry_date > '2026-08-08'` in place of `d.expiry_date >= '2026-08-08'`. Join your other tables on the reference and **quote_option** to read what the policy covered that day.

What each term of a policy has cost in all is the sum of what its bound quote and its actioned changes each charged:

```sql
SELECT d.quote_reference, COALESCE(d.term, 1) AS term,
       SUM(t.premium_charged) AS premium, SUM(t.total_charged) AS total
FROM quote_details AS d
JOIN transaction_details AS t ON t.quote_reference = d.quote_reference
                             AND t.quote_option = d.quote_option
WHERE d.stage IN ('bound', 'actioned')
GROUP BY d.quote_reference, COALESCE(d.term, 1);
```

## What each entry charged

[`transaction_details`](../../building-the-workbench/schema.md#transaction-details) has two figures for the premium:

- **full_term_premium** is what the policy costs from inception to expiry, as the quote or MTA leaves it. Adding these up counts the same cover more than once.
- **premium_charged** is what that quote, MTA or cancellation charged, negative for a refund. Added up over the bound quote and its actioned changes, it is the policy's written premium. **total_charged** is the same with the fees.

An MTA made out of order charges some of its premium from the date of the later one. The `by_date` in the **charge** of its last save, in `haute_activity`, holds each amount with the day it runs from: what this MTA charged in `charged`, and what the policy as a whole did in `total`.

Everything charged or refunded from a day in 2026:

```sql
SELECT COALESCE(t.effective_date, d.inception_date) AS from_day,
       d.broker, t.premium_charged, t.total_charged
FROM quote_details AS d
JOIN transaction_details AS t ON t.quote_reference = d.quote_reference
                             AND t.quote_option = d.quote_option
WHERE d.stage IN ('bound', 'actioned')
  AND COALESCE(t.effective_date, d.inception_date) BETWEEN '2026-01-01' AND '2026-12-31'
ORDER BY from_day, d.quote_reference, d.quote_option;
```

When each was bound or actioned, and by whom:

```sql
SELECT a.occurred_at, a.actor, d.quote_reference, d.quote_option,
       t.transaction_type, t.premium_charged, t.total_charged
FROM quote_details AS d
JOIN transaction_details AS t ON t.quote_reference = d.quote_reference
                             AND t.quote_option = d.quote_option
JOIN haute_activity AS a ON a.quote_reference = d.quote_reference
                        AND a.quote_option = d.quote_option
                        AND a.action = d.stage
WHERE d.stage IN ('bound', 'actioned')
  AND NOT EXISTS (
    SELECT 1
    FROM haute_activity AS later
    WHERE later.quote_reference = a.quote_reference
      AND later.quote_option = a.quote_option
      AND later.action = a.action
      AND later.activity_id > a.activity_id
  )
ORDER BY a.activity_id;
```

It reads the newest row of each, as a quote can be undone and bound again. Don't use **modified_date** for this: assigning, reopening or amending a quote moves it.

The sums above are of each policy as it now stands. An **Undo** takes a charge out of whatever month it was in, and an **Amend** that changes the premium or the fee changes it there. To report a month that never changes once it is closed, list each charge on the day it was made, what an amendment added to it on the day of the amendment, and what an undo took back on the day it was undone:

```sql
WITH done AS (
  SELECT h.activity_id, h.occurred_at, h.actor, h.quote_reference, h.quote_option, h.action,
         CAST(JSON_VALUE(h.charge, '$.total') AS FLOAT) AS total,
         SUM(CASE h.action WHEN 'bound' THEN 1 WHEN 'undone' THEN -1 ELSE 0 END)
           OVER (PARTITION BY h.quote_reference, h.quote_option
                 ORDER BY h.activity_id) AS is_bound
  FROM haute_activity AS h
)
SELECT a.occurred_at, a.actor, a.quote_reference, a.quote_option, a.action,
       CASE a.action WHEN 'undone' THEN -s.total
                     WHEN 'amended' THEN a.total - s.total
                     ELSE s.total END AS total
FROM done AS a
JOIN done AS s ON s.quote_reference = a.quote_reference
              AND s.quote_option = a.quote_option
WHERE (a.action IN ('bound', 'actioned', 'undone')
       OR (a.action = 'amended' AND a.is_bound = 1 AND a.total IS NOT NULL))
  AND s.activity_id = (
    SELECT MAX(x.activity_id)
    FROM done AS x
    WHERE x.quote_reference = a.quote_reference
      AND x.quote_option = a.quote_option
      AND x.activity_id < a.activity_id
      AND x.total IS NOT NULL
  )
ORDER BY a.activity_id;
```

An amendment that keeps the premium adds nothing, so it isn't listed. Nor is one made before the quote was bound, as the charge made at **Bind** already has it.

That is for SQL Server. The premium alone is `$.premium.charged`. Each database reads JSON its own way:

| Database | In place of the `CAST` |
|---|---|
| **PostgreSQL** | `CAST(h.charge::json ->> 'total' AS DOUBLE PRECISION)` |
| **SQLite** | `json_extract(h.charge, '$.total')` |

## Which policies were renewed

Each bound quote and the bound quote that renewed it, empty where none did:

```sql
WITH renewals (quote_reference, quote_option, from_reference, from_option) AS (
  SELECT quote_reference, quote_option, source_reference, source_option
  FROM quote_details
  WHERE source_relation = 'renewal'
    AND COALESCE(term, 1) = 1
  UNION ALL
  SELECT a.quote_reference, a.quote_option, r.from_reference, r.from_option
  FROM renewals AS r
  JOIN quote_details AS a ON a.source_reference = r.quote_reference
                         AND a.source_option = r.quote_option
  WHERE a.source_relation = 'alternative'
)
SELECT p.quote_reference, COALESCE(p.term, 1) AS term, p.expiry_date,
       n.quote_reference AS renewed_to, n.quote_option AS renewed_to_option
FROM quote_details AS p
LEFT JOIN quote_details AS n
  ON n.stage = 'bound'
 AND (
    (n.quote_reference = p.quote_reference AND n.term = COALESCE(p.term, 1) + 1)
    OR EXISTS (
      SELECT 1
      FROM renewals AS r
      JOIN quote_details AS s ON s.quote_reference = r.from_reference
                             AND s.quote_option = r.from_option
      WHERE r.quote_reference = n.quote_reference
        AND r.quote_option = n.quote_option
        AND s.quote_reference = p.quote_reference
        AND COALESCE(s.term, 1) = COALESCE(p.term, 1)
        AND CAST(s.archived AS INTEGER) = 0
    )
 )
WHERE p.stage = 'bound'
ORDER BY p.quote_reference, p.term;
```

That is for SQL Server and SQLite. On PostgreSQL, write `WITH RECURSIVE` in place of `WITH`.

A renewal that keeps the reference is its next term. One under a new reference holds the quote it renews in **source_reference** and **source_option**, and an alternative of it holds the option it was made from. `renewals` follows those back, so it finds the renewal whichever option was bound. The renewal of an archived quote is left out, as another policy may be using that quote's reference now.

The query goes by those links and not by **is_renewal**: a renewal started with **New quote** doesn't count, as it names no policy it renews.

## How quotes ended

How many of each broker's quotes were taken up, and how many were declined or [not taken up](../../building-the-workbench/underwriter-app.md#a-quote-that-wont-be-bound), counting each option:

```sql
SELECT d.broker, d.stage, COUNT(*) AS quotes
FROM quote_details AS d
WHERE d.stage IN ('bound', 'declined', 'not_taken_up')
GROUP BY d.broker, d.stage
ORDER BY d.broker, d.stage;
```

The reason given for each one is in `haute_activity`, in the newest row for the quote's stage:

```sql
SELECT d.broker, d.quote_reference, d.quote_option, d.stage, a.reason, a.actor, a.occurred_at
FROM quote_details AS d
JOIN haute_activity AS a ON a.quote_reference = d.quote_reference
                        AND a.quote_option = d.quote_option
                        AND a.action = d.stage
WHERE d.stage IN ('declined', 'not_taken_up')
  AND NOT EXISTS (
    SELECT 1
    FROM haute_activity AS later
    WHERE later.quote_reference = a.quote_reference
      AND later.quote_option = a.quote_option
      AND later.action = a.action
      AND later.activity_id > a.activity_id
  )
ORDER BY d.broker, d.quote_reference, d.quote_option;
```

## What the tables hold

A table holds each quote as it was last saved:

- A save replaces the quote's rows.
- The outputs hold the price the quote was saved with. When it was saved unpriced they are `NULL`, and a table of outputs alone has no rows for the quote.
- A value that a **Show when** [left out of the price](../../building-the-workbench/show-when.md#hidden-values-are-not-priced) is saved as `NULL`. A cancellation holds everything the policy did.
- An output that wasn't a number, such as infinity, is saved as `NULL`.

`quote_details`' own columns, such as **broker** and **stage** in the query above, are listed in [Quote details](../../building-the-workbench/schema.md#quote-details). In the database, `quote_details` also holds what the app keeps about each quote. The schema pane doesn't show these columns:

| Column | Holds |
|---|---|
| **quote_version** | A number every change moves on |
| **saved_at**, **saved_by** | The last save |
| **priced_release** | The release that priced it |
| **source_reference**, **source_option**, **source_relation** | The quote it was made from, and how |
| **content_version**, **source_version** | **quote_version** when its values last changed, and the same for the quote it was made from, as it was then |
| **handover_note**, **note_by**, **note_at** | The handover note, who wrote it and when |
| **change_date**, **change_from_inception** | Copies of an MTA's or a cancellation's **effective_date** and **cancelled_from_inception**, for the Quotes page. Read those in `transaction_details` instead |

Beside your tables sits `haute_activity`, a row for each thing done to a quote:

| Column | Holds |
|---|---|
| **action** | What was done, such as `saved`, `finalised`, `reopened`, `bound`, `declined`, `not_taken_up`, `actioned`, `undone` or `amended` |
| **occurred_at**, **actor** | When, and by whom |
| **quote_version** | The quote's **quote_version** after it, or the one exported |
| **reason** | Why, where the app asked |
| **charge** | On a save, and on an amendment that priced the quote again, even to the same premium, what was worked out, as JSON text: the premium and the fee, the premium typed over and why, the total, and the Haute version that worked it out |
| **changes** | On an [amendment](../../building-the-workbench/underwriter-app.md#amending-a-quote), `amended`: what it changed, a premium it kept and what then failed, as JSON text. On `undone`, and on an amendment that priced the quote again: every row the quote or the change held before it, by table, as JSON text |

In your tables a quote is one row of `quote_details`, whatever steps it has been through. The rows for its earlier steps on the [policy's page](../../building-the-workbench/underwriter-app.md#the-policys-page) come from `haute_activity`.

The page's [premium columns](../../building-the-workbench/underwriter-app.md#premiums-at-each-step) are without fees:

- **Premium charged** is the transaction's own `premium_charged`.
- **Total charged** is what the policy is charged in all with that entry. No column holds it. A quote's is its own `premium_charged`. An MTA's or a cancellation's adds up `premium_charged` over the bound quote, the changes actioned before it and itself, which for one not yet actioned is what it would charge. The `total_charged` column is one transaction's premium and fee together.

Your tables hold what a quote says now. What it said before is in **changes**: each value an amendment changed, everything a quote held before an amendment priced it again, and everything a bound quote or an actioned change held when its bind or its action was undone, however it is saved afterwards:

```sql
SELECT quote_reference, quote_option, occurred_at, actor, reason, changes
FROM haute_activity
WHERE action IN ('amended', 'undone')
ORDER BY quote_reference, quote_option, activity_id;
```

!!! note "Gaps in a numbered grid"
    A numbered input grid can have up to 10,000 empty gaps between its stored rows,
    however many rows hold values. Saving or reopening a quote with more gaps is refused,
    and the quote is left unchanged.

    - **A typed index that was switched to Numbered.** Large IDs are not expanded into
      enormous grids. Restore Typed, or migrate its stored keys to consecutive row numbers.
    - **A new grid.** Remove excessive empty rows before saving it.

## Names

Names reach the database as the schema writes them, so the schema refuses a name the database couldn't keep:

- two columns of a table whose names differ only in case;
- a name longer than 63 characters;
- a name starting `haute_`;
- a table named starting `sqlite_`.

When you rename the index, the script **Export SQL** writes renames the database's key column. Renaming any other column adds a new, empty column beside the old one ([Changing an environment's tables](changes.md#changing-an-environments-tables)). Renaming the quote's reference is covered in [Renaming the quote's reference](changes.md#renaming-the-quotes-reference).
