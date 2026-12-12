# Quote Input

In production, your pipeline receives live API requests. While you build, you need realistic data to test against. The Quote Input node handles both:

- **While you build**, it reads a preview file, so you can work with sample data on your machine.
- **When deployed**, it ignores the preview file and receives live JSON requests from your API instead.

The requests' schema should match your preview file, so your pipeline works identically in both modes.

!!! info "When to use"
    Use this as the entry point for live pricing. Use [Data Input](data-input.md) for loading historical data or reference tables.

A Quote Input has no inputs. It maps each request into one or more tables.

- Each table you emit is a separate output, named by the table's label. Connect each output to the node that uses it.
- A pipeline has only one Quote Input or [Workbench Input](workbench-input.md). Once it has either, the palette entry is greyed out with "Only one Quote Input or Workbench Input allowed per pipeline".
- While the project's workbench is enabled, the palette offers the Workbench Input in place of the Quote Input.

The panel has no tabs: you choose the columns inside the tables, so there is no **COLUMNS** tab. A banner at the top reads "This node receives live API requests at deploy time".

## Nested requests

Real quote requests are nested: a proposer object, a vehicle object, a list of additional drivers. The node's editor maps the request into tables, so downstream nodes work with ordinary columns and never with nested JSON.

The editor writes where a value sits in the request as a path. A path starts at `$`, the request. `[:]` means every item of a list, and `.name` steps into the field called `name`. So `$[:]` is every top-level record, and `$[:].drivers[:]` is every driver of every record.

Click **Infer Tables** and the editor reads the whole preview file and proposes the tables:

- **One table per level.** The top-level records become one table, labelled `quote_info`. Every array in the request  - an array of objects such as `additional_drivers`, or a scalar array such as `["TPFT", "comprehensive"]`  - starts its own child table, labelled from its field name (`$[:].proposer.claims[:]` becomes `claims`).
- **Columns from nested objects.** A field inside a nested object becomes a column of its table, named by its own field name: `proposer.date_of_birth` becomes `date_of_birth`. When two fields in one table share a name, both are named by their path with underscores instead, such as `proposer_date_of_birth` and `vehicle_date_of_birth`.
- **Types from every record.** Each column gets the type that fits all the records in the file: `int`, `float`, `str` or `bool`. Dates arrive as text: type such a column `date` yourself.

A table made from an array inside another table's records is that table's child, one level deeper: `$[:].drivers[:]` is deeper than `$[:]`, and `$[:].drivers[:].claims[:]` is deeper again. A table and the tables nested under it are one branch. A shallower table is a table's parent, or any table above the parent on the branch.

Two more ideas run through the editor:

- **Keys.** A child table needs its parent's key, such as `quote_id`, to join back.
- **Confirming.** Inferred columns stay marked as inferred until you confirm them.

Then shape the tables in the editor:

1. **Rename and retype columns**, and untick the columns you don't need, in each table's column rows ([TABLES](#tables)).
2. **Emit the tables you use**, with each table's **emit** box.
3. **Carry keys into child tables.** Mark a field as a key with its key icon, then copy it into the tables that need it in the [Frames](#frames) box.
4. **Confirm what you've checked**, one column at a time or with **Confirm all**.

To build a table by hand instead, use **Add Table** ([TABLES](#tables)).

## PREVIEW DATA

| Field | What it does |
|---|---|
| **PREVIEW DATA** | The sample request file the node reads while you build, chosen in the file browser. Once a file is chosen, **change** opens the browser again. |

- The file is a `.json`, `.jsonl`, `.ndjson` (JSON Lines: one JSON object, one quote, per line) or `.xml` file in your project folder.
- The file should match the shape of the requests your deployed pipeline will receive.
- An `.xml` file works while you build, but a pipeline can't be deployed from one yet: the deploy stops and says so. Choose a JSON file before you deploy.

Until the node has tables, the panel shows the file's top-level schema under the **TABLES** section. **Show preview** shows the file's first rows. If the schema cannot be read, the panel says "Could not fetch schema:" with the reason, and **Retry schema** tries again.

## TABLES

The **TABLES** section maps the request into tables. Its header holds three controls:

- **salt names** - how a key copied into another table is named. Ticked (the default), `customer.id` becomes `customer_id`. Unticked, it keeps the bare `id`. A remaining clash gets a numeric suffix (`_2`).
- **Infer Tables** (shown once a preview file is chosen) - reads the whole preview file and proposes the tables and their columns. The first time, it fills the section directly. After that it asks before replacing anything (**Replace tables**): tables at the same path keep your labels and emit choices and your confirmed columns, and pick up newly found columns.
- **Add Table** - adds an empty table to fill in by hand. The first one is the root table, labelled `quote_info`; a later one gets the placeholder path `$[:].table_1[:]` and the label `table_1`. Set its path, rename it if you like, then add its columns.

With no tables yet, the section says "No tables yet. Click Infer Tables to auto-populate from the data file, or Add Table to start from scratch."

Each table is a box with these controls:

| Control | What it does |
|---|---|
| **emit** | Makes the table an output of the node. Only emitted tables reach the canvas, and each extra emitted table is an extra output. |
| Label (first box) | The table's name, and the input name downstream nodes see. It must be an ASCII identifier (letters, digits and underscores), not a Python keyword, and unique in the node, ignoring case; the box refuses anything else with a message such as "Duplicate label: "claims" is already used by another table." |
| Path (second box) | Which array of the request the table's rows come from: `$[:]` for the top-level records, `$[:].drivers[:]` for a nested array. A table path must end at an array. |
| × | Removes the table. |
| **Confirm all** | Confirms every column not yet confirmed (shown while there are some). |
| Table actions | Icon buttons that copy the columns as tab-separated text, copy or download the table's mapping as JSON, download the columns as CSV or TSV, and paste tab-separated `name`, `path`, `type`, `selected` rows in to replace the columns (**Apply paste**). |
| **Add Column** | Adds a blank column row. Type its path and the name fills in from the path. |

Each column row has, from left to right:

| Control | What it does |
|---|---|
| Tick box | Whether the column is kept. Untick the columns you don't need. |
| Name | The column's name in the table. It is required and must be unique in its table. A name used in another table for a different field is shaded, with a warning that a name should mean one field everywhere. |
| Path | Where the value sits in the request, such as `$[:].proposer.date_of_birth`. The rules for a path are under this table. |
| Type | `int`, `float`, `str`, `bool` or `date`. A column typed `date` arrives as a date, so no parsing code is needed downstream. |
| Date format | Shown for a `date` column: how the request writes its dates, as a strftime pattern such as `%d/%m/%Y` for `15/01/2024`. Set it when the request writes dates other than year first. Left empty, dates are read as ISO-8601 (`%Y-%m-%d`, such as `2024-01-15`). A value not written in the column's format stops the build with an error naming the column, the value and the format. |
| Key icon | Marks the column as a key: it is confirmed and moves into the keys at the top of the table. Click again to unmark it. |
| Origin chip | Where the column came from: **INFERRED**, **INHERITED** (a key copied from a shallower table) or **MANUAL** (typed in by hand), with a tick once confirmed. |
| Confirm tick | Confirms the column (shown until it is confirmed). Editing a column's name, path, type or date format also confirms it. |
| × | Removes the column. |

A column's path follows two rules:

- **It names a field at the table's own level or a shallower one.** A path deeper than the table, or on another branch, is flagged under the row.
- **Each field name is written after a dot and is an ASCII identifier**: letters, digits and underscores, not starting with a digit. A request whose field names hold a hyphen, a space or a dot, or start with a digit, cannot be read. **Infer Tables** stops, and its message names the field. Rename the field in the source data: in the preview file, and in the requests it stands for.

## Frames

Once the node has tables, a **Frames (N)** box sits above them, with one row per table (a frame is one of the node's tables). Click its title to show the rows. It is where keys are carried between tables:

- **Cascade keys** pushes keys into every deeper table on their branch.
- **Inherit**, on a table's row, pulls a key from a shallower table onto that table. It appears only when a shallower table has keys to offer.
- **Add keys**, on a table's row, adds keys from the fields Haute knows about, or a field you type in by hand.

All three open a picker that lists the candidate fields by level, with each field's name, path and type. Fields already present are ticked and greyed. In **Add keys**, **Enter a field by hand** takes a path such as `$[:].orders[:].currency` and a type, with **Add** and **Add & close**.

A row whose table has an invalid path is greyed, names the problem, and cannot take keys.

## Example

A preview file might look like this:

```json
[
  { "quote_id": "Q001", "driver_age": 22, "area": "London", "vehicle_value": 15000 },
  { "quote_id": "Q002", "driver_age": 45, "area": "Rural", "vehicle_value": 8000 }
]
```

1. Add a Quote Input node and choose `files/data/quotes.json` in **PREVIEW DATA**.
2. Click **Infer Tables**. The editor proposes one table, `quote_info`, at path `$[:]`, with the columns `quote_id` (`str`), `driver_age` (`int`), `area` (`str`) and `vehicle_value` (`int`).
3. Check the columns and click **Confirm all**, and make sure the table is ticked **emit**.
4. Connect the node's `quote_info` output to the next node. The preview shows:

```
| quote_id | driver_age | area   | vehicle_value |
|----------|------------|--------|---------------|
| Q001     | 22         | London | 15000         |
| Q002     | 45         | Rural  | 8000          |
```

## How the preview file is read

- **A byte-order mark.** A file that starts with a byte-order mark (Windows PowerShell 5.1 and some exports write one) is read as the same file without it.
- **A repeated field name.** A record that repeats a field name, such as `{"region": "north", "region": "south"}`, keeps the last value, `south`. The preview and a deployed pipeline do the same.
- **An empty file.** A `.json` file that holds nothing is refused, and the message names the file. Write `[]` for a file with no quotes. An empty `.jsonl` or `.ndjson` file is read as a file with no quotes.
- **An invalid file.** A file that is not valid JSON, or whose bytes are not UTF-8, is refused. The message names the file and the line and column of the fault. This is the same in the preview, the node's data preview and `haute run`.
- **XML namespaces.** An XML file with two elements of one name in two namespaces, such as `<a:code>` and `<b:code>`, is refused, and the message names both. Their fields cannot be told apart.
- **A null where a list or a nested object is expected** means there is none, and so does an empty element in XML (`<drivers/>`). It adds no row and is never an error.
- **A value of the wrong shape**, such as a number where a driver object is expected, is counted as a skipped row when the tables are built. A deployed pipeline refuses a request holding one, and its message names the quote and the place.

## When a request leaves a field out

Not every caller sends every field. A home quote for buildings alone may have no contents section at all. A deployed pipeline still prices it: nothing is refused for being left out. On Databricks there is a limit for a request of several quotes: when one quote leaves out a section, or a whole-number field, that another quote gives, Model Serving refuses the whole request before Haute reads it. Send such quotes one per request ([Requests](../../deployment/requests.md#what-a-quote-may-leave-out)).

- **A field left out** arrives empty in its column, exactly as if the request had sent `null`.
- **A nested object left out**, such as `contents`: every column read from it is empty.
- **A list left out**, such as `additional_drivers`: its table has no rows for that quote.

What an empty value means for the price is yours to decide in the pipeline:

- A [Transform](transform.md)'s **Fill missing values** step replaces it with a value.
- A [Rating Step](rating-step.md)'s **ON MISS** sets what a factor with no entry in its table gets.
- [Model Scoring](model-score.md#values-the-model-was-not-trained-on) says how each model family scores a missing value, and how an empty offset is treated.

To see what your pipeline does with one, leave the field out of a quote in the preview file and press **Refresh**: the preview reads the file as a deployed pipeline reads a request. [Requests](../../deployment/requests.md) says the same for whoever builds the system that calls your API.

## In the data preview

After you edit the preview file, press **Refresh** in the node's data preview. It reads the file again and caches the node's emitted tables again before showing them, whether or not the file has changed.

??? note "In the pipeline file"
    A pipeline holds one Quote Input, so the node is always named `quote_input`, and it has no rename.

    The node's settings are stored in a JSON sidecar, `config/quote_input/quote_input.json`, which the node's decorator in the pipeline's `.py` file names: `@pipeline.api_input(config="config/quote_input/quote_input.json")`.

    | Setting in the editor | Stored as |
    |---|---|
    | **PREVIEW DATA** | `path`: the preview file, relative to your project folder (e.g. `files/data/quotes.json`) |
    | The tables | `tables`: a list with one object per table |
    | A table's label | `tables[].label` |
    | A table's path | `tables[].path`, a JSONPath naming the array the table iterates (`$[:]`, `$[:].drivers[:]`) |
    | **emit** | `tables[].emit` (`true` or `false`) |
    | A table's columns | `tables[].columns`: one object per column row |
    | A column's tick box | `tables[].columns[].selected` (`true` or `false`) |
    | A column's name | `tables[].columns[].name` |
    | A column's path | `tables[].columns[].path` (its source JSONPath) |
    | A column's type | `tables[].columns[].type`: `"int"`, `"float"`, `"str"`, `"bool"` or `"date"` |
    | Confirmed or not | `tables[].columns[].status`: `"Confirmed"` or `"Inferred"` |
    | The origin chip | `tables[].columns[].origin`: `"inferred"`, `"inherited"` or `"manual"` |
    | The key icon | `tables[].columns[].key` (`true` or `false`) |

    With no editor control:

    - `tables[].row_id_column` names the column that identifies each record in execution traces; renaming that column in the editor carries the setting along.
    - `tables[].display_path` and `tables[].columns[].levels` are kept as they are.

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `path` | text | The sample request file, relative to the project root (a JSON, JSONL, NDJSON or XML file). |
    | `tables` | list of object | The tables read from the request file: each a path into the document, a label, and its columns. |
    | `tables[].path` | text | The JSONPath of the table's rows in the request document, such as `$[:]`. |
    | `tables[].label` | text | The table's name, which a connection's `source_port` names it by. |
    | `tables[].display_path` | text or `null` | The path the editor shows for the table, or `null` to show `path`. |
    | `tables[].emit` | `true` or `false` | Whether the table is one of the node's outputs. |
    | `tables[].row_id_column` | text or `null` | The column identifying each row, or `null` for none. |
    | `tables[].columns` | list of object | The table's columns. |
    | `tables[].columns[].name` | text | The column's name in the table. |
    | `tables[].columns[].path` | text | The JSONPath its values are read from, under the table's path. |
    | `tables[].columns[].type` | `"int"` or `"float"` or `"str"` or `"bool"` or `"date"` | The column's type: `int`, `float`, `str`, `bool` or `date`. |
    | `tables[].columns[].status` | `"Confirmed"` or `"Inferred"` | Whether the type was `Confirmed` by hand or `Inferred` from the sample. |
    | `tables[].columns[].selected` | `true` or `false` | Whether the column is part of the table the node reads. |
    | `tables[].columns[].levels` | list of text or `null` or `null` | The values a categorical column takes, or `null` when it has none listed. |
    | `tables[].columns[].format` | text | A date column's strftime pattern for its source values; ISO `%Y-%m-%d` when absent. |
    | `tables[].columns[].origin` | `"inferred"` or `"inherited"` or `"manual"` | Where the column came from: `inferred`, `inherited` from a parent table's key, or `manual`; the run never reads it. |
    | `tables[].columns[].key` | `true` or `false` | Whether the column serves as a key of its table; the run never reads it. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Data Input](data-input.md)  - for historical data and reference tables
- [Source Switch](source-switch.md)  - for switching between live and batch data
- [Quote Response](output.md)  - for the columns the API returns
