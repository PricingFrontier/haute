# Reading Quotes with SQL

The app keeps each quote in your schema's own tables, so a report reads them with plain SQL. Each table of the schema is a table of the same name, `quote_details` included, with the schema's columns under their names, its inputs and then its outputs, so an item and its price are one row.

| Schema type | Database type |
|---|---|
| Integer | A 64-bit integer |
| Decimal | A double-precision number |
| Text | Text |
| True/false | A boolean |
| Date | A date |

Every row holds the quote's reference (**quote_reference**, or the name your schema gives it) and **quote_option**. A row of a many-row table holds its index too, under the name you gave it:

- a numbered index: the row's place on its sheet, blank rows counted, or in a table of outputs alone its place in the pricing;
- a typed index: its value;
- a row for each value: the value its row is for.

Read an item and its price from one table, and join tables on the reference and **quote_option**:

```sql
SELECT equipment_type, SUM(final_premium) AS premium
FROM ce_equipment
GROUP BY equipment_type;

SELECT d.broker, SUM(p.total_premium) AS premium
FROM quote_details AS d
JOIN premium AS p ON p.quote_reference = d.quote_reference
                 AND p.quote_option = d.quote_option
WHERE d.stage = 'final'
GROUP BY d.broker;
```

---

## What the tables hold

A table holds each quote as it was last saved: a save replaces the quote's rows, and the outputs hold the price it was saved with, or none when it was saved unpriced. A value a Show when hid is saved blank, and an output that wasn't a number, such as infinity, is saved empty.

`quote_details` also holds what the app keeps about each quote. The schema shows these under each table, locked:

| Column | Holds |
|---|---|
| **quote_version** | A number every change moves on |
| **saved_at**, **saved_by** | The last save |
| **priced_release** | The release that priced it |
| **source_reference**, **source_option**, **source_relation** | The quote it was made from, and how |
| The handover note | The note, who wrote it and when |

Beside your tables sits `haute_activity`, a row for each thing done to a quote, who did it and when.

!!! note "Gaps in a numbered grid"
    A numbered input grid can have up to 10,000 empty gaps between its stored rows,
    however many rows hold values. Saving or reopening a quote with more gaps is refused,
    and the quote is left unchanged. If a typed business ID was switched to Numbered,
    restore Typed, or migrate its stored keys to consecutive row numbers: large IDs are not
    expanded into enormous grids. Remove excessive empty rows from a new grid before saving
    it.

## Names

Names reach the database as the schema writes them, so the schema refuses a name the database couldn't keep:

- two columns of a table whose names differ only in case;
- a name longer than 63 characters;
- a name starting `haute_`;
- a table named starting `sqlite_`.

Renaming the index renames the database's key column in the script **Export SQL** writes. Renaming any other column adds a new, empty column beside the old one ([Changing an environment's tables](changes.md#changing-an-environments-tables)). Renaming the quote's reference is covered in [Renaming the quote's reference](changes.md#renaming-the-quotes-reference).
