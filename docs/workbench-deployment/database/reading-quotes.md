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

## The key columns

Every row holds the quote's reference (**quote_reference**, or the name your schema gives it) and **quote_option**. A row of a many-row table holds its index too, in a column with the name you gave the index. What that column holds depends on the [kind of index](../../building-the-workbench/schema.md#the-index):

| Index | The column holds |
|---|---|
| **Numbered** | The row's place on its sheet, blank rows counted. In a table of outputs alone, the row's place in the order pricing returns the rows |
| **Typed** | The row's value: what the underwriter typed, or in a table of outputs alone what pricing returned |
| **A row for each value** | The value that the row is for |

## Example queries

Read an item and its price from one table, and join tables on the reference and **quote_option**:

```sql
SELECT equipment_type, SUM(final_premium) AS premium
FROM ce_equipment
GROUP BY equipment_type;

SELECT d.broker, SUM(p.total_premium) AS premium
FROM quote_details AS d
JOIN premium AS p ON p.quote_reference = d.quote_reference
                 AND p.quote_option = d.quote_option
WHERE d.stage IN ('final', 'bound')
GROUP BY d.broker;
```

## What the tables hold

A table holds each quote as it was last saved:

- A save replaces the quote's rows.
- The outputs hold the price the quote was saved with. When it was saved unpriced they are `NULL`, and a table of outputs alone has no rows for the quote.
- A value that a **Show when** hid is saved as `NULL`.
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

Beside your tables sits `haute_activity`, a row for each thing done to a quote, who did it and when.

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
