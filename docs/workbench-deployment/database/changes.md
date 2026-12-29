# Database Changes

Haute never changes an environment's tables, `dev` included. When your schema changes, you change each environment's tables in SQL, from a script the editor's **Schema** pane writes. This page covers the order that keeps quotes open, how to get the script, renaming the quote's reference, and what the app does while its tables don't fit.

Who looks after the databases differs from company to company. This page assumes your team can change the tables in every environment's database. If someone else runs SQL for you, send them the script. What your team needs for it is under [Signing in on Azure](access.md#signing-in-on-azure).

| You changed | The script | Order |
|---|---|---|
| Added a field | Adds a column that allows blanks | The script first, then the release: quotes never close ([A new field without closed quotes](#a-new-field-without-closed-quotes)) |
| Renamed a field | Adds a new, empty column. The old column and its values stay | As for a new field. Moving the values across is manual work in SQL |
| Changed a field's type | Converts the column, each value as it stands | The script first, then the release straight away: quotes are closed in between ([Changing a field's type](#changing-a-fields-type)) |
| Renamed a many-row table's index | Renames the key column, keeping its values and the key | The release first, then the script, as for the quote's reference: quotes are closed in between ([Renaming the quote's reference](#renaming-the-quotes-reference)) |
| Changed how an index gets its values | Has nothing to do | The release alone. An index you make **Numbered** has an order of its own, which keeps the values it held ([Making an index Numbered](#making-an-index-numbered)) |
| Upgraded Haute to a version with new columns or a new table of its own | Adds them, the columns allowing blanks | As for a new field, with the script **Export SQL** writes for each environment |
| Renamed the quote's reference | Renames it in every table and in `haute_activity` | The release first, then the script ([Renaming the quote's reference](#renaming-the-quotes-reference)) |

**Check the app's permissions when a script adds a table, and when you upgrade Haute.** The grant on the whole SQL schema shown for Azure SQL covers both. If yours were given table by table, a new table has none, and a new version of Haute can need more than the last. Compare them with [what the app's user needs](access.md#what-the-databases-owners-set-up) and grant the rest before the release goes out. Until the app has them all, it opens no quote.

---

## A new field without closed quotes

A field you add to the schema needs a column in each environment's database. Release it in this order and underwriters never see quotes close:

1. Add the field in **Schema**, use it on your sheets and in your pipeline, and save. Quotes saved before the field existed open with it empty, so give the pipeline something to price them with: `pl.col("deductible").fill_null(0)`, for example.
2. In **Database**, choose an environment whose database does not hold the new column yet, since the script adds only what that database lacks. Press **Export SQL**, download the script and keep the file. For an added field it is one `ALTER TABLE ... ADD`, and the new column allows blanks.
3. Run the script on every environment's database: `dev`, staging and production. An environment whose tables are in a SQL schema of its own needs its own script ([One script, several databases](#running-it)).
4. Commit, push and merge as usual.

The release that is running takes no notice of a column it doesn't know, so it keeps taking quotes while the databases are changed, and the new release finds its tables ready.

This order is for a field you add. A change of type and a rename each close quotes for a time, and have an order of their own, below.

## Changing a field's type

The script for a type change alters a column the running release reads. In each environment, quotes are closed between the script and the release, whichever of the two comes first.

Run the script first, then roll the release out straight away, one environment at a time:

1. Change the type in **Schema**, export the script and keep the file ([Exporting the SQL](#exporting-the-sql)).
2. Run the script on the environment's database. It converts every value or none: if a value can't convert, or would be another value once converted, it stops with nothing changed and no quote closed, so you can put the value right and run it again ([Exporting the SQL](#exporting-the-sql) lists what it stops at).
3. Roll the release out to that environment. Its quotes are closed from when the script has run until the release is out.

On `dev`, run the script when you make the change, so `haute app serve` opens your quotes. On staging, run it just before you merge. On production, run it just before you start the production rollout.

The release could go first instead, as for a rename, and quotes would be closed for less time. But a script that then stopped on a value would leave them closed until the value was put right.

## Making an index Numbered

A **Typed** index, or one that gives **A row for each value**, holds a value on each row, such as a vessel's name. Once you make it **Numbered**, the sheets show 1, 2, 3 in its place and nobody sees the names again. To keep them, give them a field of their own, and rename the index in the same release. The new name closes each environment's quotes while you copy the names across, so none can be saved without them.

1. In **Schema**, add a field for the names to the table, such as **vessel_name**, and put it on the sheets. Export the script and run it on every environment's database, as for any [new field](#a-new-field-without-closed-quotes). Then copy the names in each:

    ```sql
    UPDATE vessels SET vessel_name = vessel;
    ```

    You copy them again in step 3, for the quotes saved in between. Copying them now as well lets the [impact report](../releasing.md#the-impact-report) price production's quotes with their names.

2. Make the index **Numbered** and rename it, to **vessel_no** for example. Leave its type as it is, because it still holds the names of the quotes already saved. Export the script again, which now renames the index, and keep the file. Open each test quote that has rows in the table in [Preview](../../building-the-workbench/preview.md#test-quotes), type its names in the new field and press **Replace**, as [the packaged app test](../releasing.md#the-packaged-app-test) fails on one that still has the old index. If it is an MTA or a cancellation, [make it again](../../building-the-workbench/preview.md#a-test-quote-of-an-mta-or-a-cancellation) instead, or the names are charged as part of the change. Then commit, push and merge as usual.
3. Once the release is out in an environment, its quotes close, and the rollout's run fails naming the difference, with the release left running ([Rolling out](../releasing.md#rolling-out)). On that environment's database, run the `UPDATE` from step 1 again, then the script from step 2 straight away. The app opens its quotes within ten seconds, each row with its name. Then run the failed stage again.

On the sheets, a row whose index held a number goes on that line, and the others go below those, in the order of their names.

**If you number an index without keeping its names**, a row that held only a name has nothing left to show, so the next save, or a renewal, leaves it out. The app [names such rows](../../building-the-workbench/underwriter-app.md#saving-a-quote) as a quote opens, with the name each held. Until the quote is saved again, the row still has its name in the database. So add the field, release it, and copy the names that the quote's rows have:

```sql
UPDATE vessels SET vessel_name = vessel
WHERE quote_reference = 'ABC-1' AND quote_option = 1 AND vessel IN ('Bristol', 'Leeds');
```

The same goes for a field you make an output, where it was all that was typed in a row.

## Changing an environment's tables

### Comparing the tables

Open **Schema** and choose an environment in **Database** to compare its tables with your working schema. **Local** shows the schema without a database comparison. Haute remembers the tables it fetched from each database, from one session to the next. Press **Refresh** to fetch the current tables. **Refresh**'s tooltip shows when they were fetched.

- Each field shows its status against the database: **Matches**, **New column**, **Type change**, **Rename**, **Key change** or **Needs attention**. Click the status to open the field's database details, which say what differs and what resolves it.
- For a field the database lacks, you can choose in **Renamed from**, in the field's database details, the database column that held its values under an old name. The comparison then checks that column as the field's. It moves no data, and the script still adds a new, empty column for the field ([Exporting the SQL](#exporting-the-sql)).
- **Database changes** lists missing columns, type changes and key changes grouped by table, and its heading counts them. It labels missing tables **New table**, type changes **Type change**, a key column renamed for its index **Rename**, and a table given a new key **Key change**.
- **No additions** means all schema names are present and no column needs converting. Keys, the type of an index or of a `quote_details` column, or other details can still differ.

### Exporting the SQL

**Export SQL**, beside **Refresh**, opens the query for the selected database and your current working schema, including unsaved edits. Use **Copy SQL** or **Download SQL**.

The script:

- creates new tables and columns;
- changes a column the database holds under the field's name to the field's type, converting each value as it stands. That works on SQL Server and PostgreSQL. SQLite can't change a column's type, so there the script says how to rebuild the column instead;
- runs as one transaction: if a value can't convert (`n/a` in a column becoming Integer), or the new type would change it, the script stops and nothing changes, additions included.

A type change stops at these values, naming the column:

| The field becomes | It stops at |
|---|---|
| Integer | A number that isn't whole (`12.5`). A text not written like `1250`: blank, `1,250`, `007` |
| Decimal | A text not written like `1250.5`, or of more than 15 digits |
| True/false | A number other than 0 and 1. On SQL Server, a text other than `true`, `false`, `1` and `0` |
| Date | A text not written like `2026-02-08`: databases differ on whether `08/02/2026` is in February or August |
| Text | A number the database would write differently. SQL Server keeps six digits, so it stops at `1234567.89` and at a round million |

Put the values right in SQL and run it again. Where you can't, add a field under a new name instead, and copy the values into it yourself.

No database turns a number or a True/false into a Date, or a Date into either. The script leaves such a column as it is and says so: change the type back, or give the field a new name.

A renamed field becomes a new, empty column of its type. The old column and its values stay intact, even if you chose it in **Renamed from**. Moving the values across is manual work in SQL.

**A many-row table's index** is its rows' key, and Haute knows it by its place in the table's primary key, whatever it is called. If you rename the index, the script renames the key column to match, keeping its values and the key.

??? note "Tables made before 5 November 2026"
    A table made by a version of Haute from before 5 November 2026 is keyed by Haute's own
    row number, `quote_row`, with the index in a column beside it. The script makes that
    column the key instead:

    - A numbered index takes `quote_row`'s number. A store of that age never wrote a
      numbered index's value, so the index's column is empty. If a numbered index's column
      already holds values, its key isn't moved.
    - The index's type is converted, and the primary key is dropped and made again on the
      index.
    - `quote_row` stays, allowing blanks, with its `DROP` left commented out.
    - If an index value is missing or appears twice in a quote, the script stops and nothing
      changes.

    SQLite can't change a table's key, so there the script says how to rebuild the table
    instead.

**What the script leaves alone.** The script does not change:

- `quote_details`' types;
- the type of an index whose name is new;
- other keys.

Making those changes, transferring data and removing old names are manual work in SQL.

The SQL adds missing columns even when existing keys or row structure differ. If a name can't be added, its reason appears in **Database changes** and in SQL comments; the other additions can still be exported.

### Running it

1. **Download the script and keep the file before anyone runs it.** Once a database holds a column, the comparison has nothing left to add for it, and the script for that database is gone.
2. Review the script and run it.
3. Press **Refresh** to compare the actual tables again.

Copying the SQL or saving the schema doesn't change the database or verify that it fits the release.

Coordinate manual structural changes with the app release, since a running app may still use the old structure.

**One script, several databases.**

- **The script names no database.** One exported against staging also runs on a database your computer can't reach, such as production, when the two hold the same tables in the same SQL schema.
- **The script does name the SQL schema.** Each table is written in the schema of the environment the script was exported against. An environment whose tables are in a schema of its own, such as one sharing a database with another, needs a script exported against it. Or change the schema the script names by hand.

## Renaming the quote's reference

A schema that [names the reference](../../building-the-workbench/schema.md#naming-the-quotes-reference) **policy_number** holds it under that name in every table and in `haute_activity`. **source_reference** and **source_option** keep their names: they say which quote this one was made from.

An environment's quotes are closed while its release and its tables name the reference differently, because the app checks its tables against the release it runs. To keep that short, work in this order. It is the reverse of [a new field](#a-new-field-without-closed-quotes):

1. Rename the reference in the schema, export the script as below, and keep the file.
2. Roll the release out to the environment. Its quotes close, and the rollout's run fails naming the difference, with the release left running ([Rolling out](../releasing.md#rolling-out)).
3. Run the script on that environment's database straight away. The app opens its quotes again within ten seconds, with nothing to restart. Then run the failed stage again.

If the script is run first instead, the old release's quotes are closed until the new one is out.

A many-row table's renamed index goes in the same order: its release first, then its script.

In a database that already holds quotes, the columns are renamed in SQL, as every change to its tables is. In **Schema**, choose the environment in **Database**. The comparison marks the reference renamed in every table, and **Export SQL** writes one script that renames it:

- in `quote_details`, in every other table, including tables the schema no longer has, and in `haute_activity`;
- keeping every quote, the keys and each table's link to its quote;
- as one transaction: a statement that fails leaves every table as it was.

Views, triggers, procedures and reports of your own that name the old column are yours to check: SQL Server's rename rewrites none of them.

The script is refused, saying why, when a table still has another column under the new name, or when a table links to `quote_details` by two foreign keys and Haute can't tell which column holds the reference. Rename or drop the column, or drop the extra foreign key, and export again.

## When the tables don't fit the release

The app starts whatever its database holds. Until the tables fit its release, it opens no quote, new or saved, and prices none, and the page says quotes are unavailable and why. The tables don't fit when there is:

- a table or column missing;
- a column of another type, or holding less than the app keeps in it: a `REAL` for a Decimal field, shorter text, `VARCHAR` for `NVARCHAR` on SQL Server;
- a primary key, unique key or foreign key other than the one the schema's SQL makes;
- a permission the app's identity lacks ([What the database's owners set up](access.md#what-the-databases-owners-set-up)), a database it can't reach, or no environment named.

These are fine: a column holding more than the schema's SQL makes, a key or index named otherwise, and a missing index that isn't unique. The one exception is the quote's reference on SQL Server: keep it at the length the SQL gives it, or a script that adds a table fails.

Each part of the app checks only the tables it uses: the Quotes page's list needs `quote_details`, and a policy's page or a quote needs every table. It checks again at most every 10 seconds, so once the tables are put right, quotes open with no restart.

The app's identity needs to read, insert and change `quote_details`, to read, insert, change and delete in the form's other tables, and to read and insert in `haute_activity`.
