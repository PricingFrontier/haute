# Database Changes

Haute never changes an environment's tables, `dev` included. When your schema changes, the database's owners change each environment's tables in SQL, from a script the editor's **Schema** pane writes. This page covers what the app does while its tables don't fit, how to get the script, the order that keeps quotes open, and renaming the quote's reference.

---

## When the tables don't fit the release

The app starts whatever its database holds. Until the tables fit its release, it opens no quote, new or saved, and prices none, and the page says quotes are unavailable and why. The tables don't fit when there is:

- a table or column missing;
- a column of another type, or holding less than the app keeps in it: a `REAL` for a Decimal field, shorter text, `VARCHAR` for `NVARCHAR` on SQL Server;
- a primary key, unique key or foreign key other than the one the schema's SQL makes;
- a permission the app's identity lacks, a database it can't reach, or no environment named.

These are fine: a column holding more than the schema's SQL makes, a key or index named otherwise, and a missing index that isn't unique.

Each part of the app checks only the tables it uses: the Quotes page's list needs `quote_details`, and a quote needs every table. It checks again at most every 10 seconds, so once the tables are put right, quotes open with no restart.

The app's identity needs to read, insert, update and delete in the form's tables, and to read and insert in `haute_activity`.

## Changing an environment's tables

### Comparing the tables

Open **Schema** and choose an environment in **Database** to compare its tables with your working schema. **Local** shows the schema without a database comparison. Database schemas fetched before are cached across sessions: press **Refresh** to fetch the current tables. The fetch time is in **Refresh**'s tooltip.

- Field statuses open the corresponding database details.
- For a field the database lacks, **Renamed from** names the database column that held its values under an old name, so the comparison checks that column as the field's. It moves no data.
- **Database changes** lists missing columns, type changes and key changes grouped by table, and its heading counts them. It labels missing tables **New table**, type changes **Type change**, a key column renamed for its index **Rename**, and a table given a new key **Key change**.
- **No additions** means all schema names are present and no column needs converting. Keys, the type of an index or of a `quote_details` column, or other details can still differ.

### Exporting the SQL

**Export SQL**, beside **Refresh**, opens the query for the selected database and your current working schema, including unsaved edits. Use **Copy SQL** or **Download SQL**.

The script:

- creates new tables and columns;
- changes a column the database holds under the field's name to the field's type, converting each value as it stands. That works on SQL Server and PostgreSQL. SQLite can't change a column's type, so there the script says how to rebuild the column instead;
- runs as one transaction: if a value can't convert (`n/a` in a column becoming Integer), it stops and nothing changes, additions included.

A renamed field becomes a new, empty column of its type. The old column and its values stay intact, even if you chose it in **Renamed from**.

**A many-row table's index** is its rows' key, and Haute knows it by its place in the table's primary key, whatever it is called. If you rename the index, the script renames the key column to match, keeping its values and the key.

??? note "Tables made before 5 November 2026"
    A table made by a Haute from before 5 November 2026 is keyed by Haute's own row number,
    `quote_row`, with the index in a column beside it. The script makes that column the key
    instead:

    - A numbered index takes `quote_row`'s number; that store never wrote one, so its column
      is empty. If a numbered index's column already holds values, its key isn't moved.
    - The index's type is converted, and the primary key is dropped and made again on the
      index.
    - `quote_row` stays, allowing blanks, with its `DROP` left commented out.
    - If an index value is missing or appears twice in a quote, the script stops and nothing
      changes.

    SQLite can't change a table's key, so there the script says how to rebuild the table
    instead.

**What the script leaves alone.** `quote_details`' types, the type of an index whose name is new, and other keys are unchanged. Data transfers, those changes and removing old names are manual work for the database owner. The SQL adds missing columns even when existing keys or row structure differ. If a name can't be added, its reason appears in the list and in SQL comments; the other additions can still be exported.

### Running it

Have the database owner review and run the script, then press **Refresh** to compare the actual tables again. Coordinate manual structural changes with the app release, since a running app may still use the old structure. Copying the SQL or saving the schema doesn't change the database or verify that it fits the release.

**Download the script and keep the file before anyone runs it.** Once a database holds a column, Compare has nothing left to add for it, and the script for that database is gone.

**One script, several databases.** The script names no database, so one exported against staging also runs on a database your computer can't reach, such as production, when the two hold the same tables in the same SQL schema. It names each table in the schema of the environment it was exported against, so an environment whose tables are in a schema of its own, such as one sharing a database with another, needs a script exported against it, or the database's owners change the schema the script names.

## A new field without closed quotes

A field you add to the schema needs a column in each environment's database. Release it in this order and underwriters never see quotes close:

1. Add the field in **Schema**, use it on your sheets and in your pipeline, and save.
2. Choose an environment in **Database**, press **Export SQL** and download the script. For an added field it is one `ALTER TABLE ... ADD`, and the new column allows blanks.
3. Have the database's owners run the script on every environment's database: `dev`, staging and production. An environment whose tables are in a SQL schema of its own needs its own script ([One script, several databases](#running-it)).
4. Commit, push and merge as usual.

The release that is running takes no notice of a column it doesn't know, so it keeps taking quotes while the databases are changed, and the new release finds its tables ready. Quotes saved before the field existed open with it empty, so give the pipeline something to price them with: `pl.col("deductible").fill_null(0)`, for example.

This order is for a field you add. Changing a field's type alters a column the running release reads, so agree the moment with the database's owners, and expect quotes to be closed between the script and the release.

## Renaming the quote's reference

A schema that [names the reference](../../building-the-workbench/schema.md#naming-the-quotes-reference) **policy_number** holds it under that name in every table and in `haute_activity`. **source_reference** and **source_option** keep their names: they say which quote this one was made from.

In a database that already holds quotes, the columns are renamed in SQL, as every change to its tables is. In the schema pane, **Compare** against the environment marks the reference renamed in every table, and **Export SQL** writes one script that renames it:

- in `quote_details`, in every other table (those the schema no longer has included) and in `haute_activity`;
- keeping every quote, the keys and each table's link to its quote;
- as one transaction: a statement that fails leaves every table as it was.

Views, triggers, procedures and reports of your own that name the old column are yours to check: SQL Server's rename rewrites none of them.

The app checks its tables against the release it runs, so an environment's quotes are closed while the two name the reference differently. To keep that short, roll the release out first, then run the script: the app opens its quotes again within ten seconds, with nothing to restart. Run the script first instead, and the old release's quotes are closed until the new one is out.

The script is refused, saying why, when a table still has another column under the new name, or when a table links to `quote_details` by two foreign keys and Haute can't tell which column holds the reference. Rename or drop the column, or drop the extra foreign key, and export again.
