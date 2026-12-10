# Rating Step

You have a set of rating factors  - area, age band, NCD level  - and a table of relativities for each. The Rating Step looks up the right factor for each row and combines them into a single multiplier (or sum). This is how you build a traditional multiplicative or additive rating structure.

!!! info "When to use"
    - Building a traditional multiplicative or additive rating structure.
    - Recreating factor tables from another rating tool.
    - Looking up relativities based on one, two, or three dimensions.
    - Use [Banding](banding.md) first if your tables expect banded inputs rather than raw values.

A Rating Step takes a single input and outputs it with one new column per rating table, plus any combined columns. The panel has four tabs: **TABLES**, **COMBINED**, **TRANSFORM** and **COLUMNS**.

## The TABLES tab

The **INPUT** chip at the top names the node's connection; its × removes the connection.

When a table rates on a column of the input, a line says where the column's levels come from:

| The line reads | When |
|---|---|
| **Levels from all rows ·** and the row count | The node's input data is cached. |
| **Levels from a sample ·** and the number of preview rows | Until the data is cached. |
| "Caching the data…" | While the data is being cached. |
| "Cached data is out of date · Refresh this node to read all rows" | The cached data is out of date. |
| Why there is no data | The node has no data to read yet. |
| "Couldn't read the data:" and the reason | Reading the data failed. Refresh tries again. |

If a Banding node's output has no labelled rule, a warning names it: "Banding outputs … have no valid levels. Add a labelled Banding rule before using them as rating factors."

The list shows one row per table. A row holds:

- the table's name, which is its output column: the column the looked-up value goes into. Errors and logs identify the table by it.
- a dot, green when the table is healthy and amber when it is not
- the number of factors and the number of entries
- a bin to remove the table, when there is more than one

Hover a row for its problems, such as "Output column is required", "Table 2 also writes age_factor", "Add at least one factor" or "Add at least one rating entry". The selected table's problems are also listed above its factors.

- The search box finds a table by its output column or factors; **All** and **Issues** filter the list.
- **Add table**, under the list, adds a table with no output column, on **ON MISS** **Leave empty**.
- Drag a row onto another, or use **Alt+Up** and **Alt+Down**, to reorder: the tables' output columns come out in list order.
- A table's name is its output column, and the selected table's name sits in a box. To name or rename it, click in the box, double-click any row, or press **F2** on a row, then type in the row. **Enter** or clicking away keeps the new name, and **Escape** keeps the old one. Two rows cannot write the same column, so a name another table or a combined output already writes is refused, with the reason under the box.

Click a table in the list to edit it below.

**FACTORS (N/3)** holds the columns the table looks up, up to three. They sit side by side in order on one line, each taking a third of the line however many there are.

- **Adding and removing.** With none yet, choose the first from **Select factor...**. After that, **Add factor**, beside the factors, adds another, and the × beside a factor removes it.
- **What you can choose.** Each factor is a dropdown of the columns with known levels: the output columns of every Banding node, whose levels are their band names, and the text columns of the input. Each column is listed with its number of levels, and you can type in the dropdown to search. Each dropdown leaves out the table's other factors.
- **What a factor shows.** Its name alone. Hovering it gives its name and number of levels. A saved factor that is no longer among the columns keeps showing, its box marked.
- **A column named `value`** cannot be a factor, since each entry keeps its relativity under `value`. Rename it upstream, in a Transform node for example.
- **Adding or removing a factor** rebuilds the entries for every combination of levels, keeping the values already entered.

Under the factors, the table itself:

- **One factor**: one row per level, with its **RELATIVITY**.
- **Two factors**: a grid, with the first factor's levels as rows and the second's as columns. **Copy visible table as TSV**, at the right of the line under the grid, copies it; pasting tab-separated values into a cell fills the grid from that cell.
- **Three factors**: a list for the third factor chooses which level's grid to show; the grid is the first factor by the second, as for two factors.

To fill the table in:

- Type a relativity into a cell. It is saved when you leave the cell.
- An emptied cell takes the table's **DEFAULT** (`1` when **DEFAULT** is empty).
- A value that is not a number, such as `1,5` (write `1.5`), is not saved. The cell is marked in red and keeps what you typed until you correct it.
- Drag across cells to select several, and **Ctrl+C** copies their values.
- A line under the table gives the number of rates and their lowest, average and highest.

A factor with many levels can make a table too large to edit: past 20,000 cells the editor says how big it would be, for example "area (2000) × vehicle_model (400) would be 800,000 cells - too many to edit here. Band the column first, or rate it in a table of its own."

Under the table, **↻ Rebuild from factor levels** rebuilds its entries from the factors' current levels - after a Banding node gains a band, for example - keeping the values already entered. It is greyed out while the table is too large to edit.

Below that, two fields set what a row gets when its factor values have no entry in the table (for example, an area code you haven't mapped). Such a row is called a miss.

| Field | What it does |
|---|---|
| **ON MISS** | What a missed row gets: **Leave empty** (a new table's choice) or **Use default**. A miss never stops the run. See [What happens on a miss](#what-happens-on-a-miss). |
| **DEFAULT** | The value a missed row takes on **Use default**: choosing **Use default** sets it to `1.0`, and you can change it. It is greyed out on **Leave empty**, and clearing it switches **ON MISS** back to **Leave empty**. |

A band's **DEFAULT** (unmatched rows) on the Banding node is not a level of the table, so rows that fall to it follow the table's **ON MISS**.

## The COMBINED tab

A combined output is one column that combines the values of every table, for example by multiplying them. Each combined output has a tab of its own, named by its column (with a dot, green when complete).

- The + button after the tabs adds one, named `combined_1`, `combined_2` and so on.
- The × on a tab removes it.
- With no combined output, the **COMBINED** tab says "No combined output". The individual factor columns are still created, but no combined column is produced.

Each combined output has three fields:

| Field | What it does |
|---|---|
| **COMBINED OUTPUT COLUMN** | The name of the combined column. Clearing it is refused ("Combined output column is required"), so the combined output keeps its last name until you type a new one, and a name a table or another combined output already writes is refused ("Table 1 also writes age_factor"). |
| **OPERATION** | How the tables' values are combined: **× Multiply**, **+ Add**, **Min** or **Max**. |
| **BASE VALUE** | The value the combination starts from. Choosing an operation sets it to `1.0` (or `0.0` for **+ Add**); change it if you need to. |

A line under the fields shows the formula, such as `location_age_factor = 1.0 × area_factor × age_factor`. Every table takes part.

## The TRANSFORM tab

The **TRANSFORM** tab holds optional steps that run on the rated data. They are built like a [Transform](transform.md#building-the-node-from-steps) node's steps, and [Steps on other nodes](transform.md#steps-on-other-nodes) says what differs here.

## The COLUMNS tab

The **COLUMNS** tab chooses which columns the node passes on (see [The node panel](index.md#the-node-panel)).

## Example

An area factor and an age factor, multiplied together, where `age_band` comes from an upstream Banding node:

1. Connect your data to a Rating Step. Double-click the first table in the list and name it `area_factor`, then choose `area` under **Select factor...**. Leave **ON MISS** on **Leave empty**, so an area the table does not list leaves `area_factor` empty.
2. Fill in the relativities: London `1.25`, Manchester `1.10`, Rural `0.85`.
3. Click **Add table** to add a second table, name it `age_factor` in the list, choose `age_band` as its factor, and fill in `18-25` → `1.40`, `26-65` → `1.00`, `65+` → `1.15`.
4. Open the **COMBINED** tab, click the + button, and change the **COMBINED OUTPUT COLUMN** to `location_age_factor`. Leave **OPERATION** on **× Multiply** and **BASE VALUE** at `1.0`.

**Before and after:**

```
BEFORE                                AFTER
| area       | age_band |            | area   | age_band | area_factor | age_factor | location_age_factor |
|------------|----------|            |--------|----------|-------------|------------|---------------------|
| London     | 18-25    |      →     | London | 18-25    | 1.25        | 1.40       | 1.75                |
| Rural      | 26-65    |            | Rural  | 26-65    | 0.85        | 1.00       | 0.85                |
| Manchester | 65+      |            | Man... | 65+      | 1.10        | 1.15       | 1.265               |
```

## What happens on a miss

A row whose factor value has no entry in the table is a miss. A miss never stops the run, so a live quote is still priced. **ON MISS** sets what the row gets, so nothing is logged:

- On **Leave empty** (where a new table starts), the table's output is empty for that row. A combined output gives the empty value no effect (×1 for **× Multiply**, +0 for **+ Add**; **Min** and **Max** skip it).
- On **Use default**, the row takes the table's **DEFAULT**.

A miss you did not mean, such as a band label renamed after the table was filled, prices as if the table had no effect. To find one, ask the assistant why the column is empty for some rows: its data check counts each table's misses (see [Checking the data](../../getting-started/assistant.md#checking-the-data)).

A **DEFAULT** that is not a number, such as one typed into the pipeline file by hand, is refused when the pipeline is loaded or saved, naming the table, rather than being ignored.

A table with a **DEFAULT** and no entries yet gives every row its **DEFAULT**. A table with neither, or with no factors, cannot price: the run is refused with a message naming the table and what it lacks, such as "Rating table 'area_factor' has no entries and no Default".

If a factor column has no values at all (Polars' Null type, such as a column a Transform adds as `pl.lit(None)` before it is filled), no entry can match it, and every row takes the table's **DEFAULT** or stays empty.

!!! warning "How entries match"
    Each entry's factor values are first converted to the type of the input column, then matched.

    - **On a text column**, entries are matched exactly as written, and matching is case-sensitive: if your data has `"London"` but your table has `"london"`, it won't match. Use a [Transform](transform.md) node upstream to normalise casing if needed.
    - **On a numeric column**, the value counts, not how it was typed. On a float column, entries `25`, `"25"` and `"25.0"` are the same key and all match `25.0`. On an integer column, `25`, `"25"` and `"25.0"` all match `25`.
    - **On a true/false column**, `true`, `"true"` and `1` are the same key.

    Two things are refused, so that nothing goes wrong silently:

    - An entry that is not a value of the column's type fails the run rather than silently never matching. The message names the table, the factor, the entry and the type. Examples are `"NE"` or `2.5` on an integer column, `"True"` on a true/false column, or a malformed date on a date column.
    - Two entries that become the same key are refused, naming the table and the levels, rather than one of them silently winning.

    A categorical Banding rule's value is read the same way, so a Banding rule and a table entry written alike match the same rows.

??? note "In the pipeline file"
    The node's settings are stored in a JSON sidecar, `config/rating_step/<node name>.json`, which the node's decorator in the pipeline's `.py` file names: `@pipeline.rating_step(config="config/rating_step/<node name>.json")`. Steps on the **TRANSFORM** tab are stored in the sidecar as `steps`, and the code they generate is the body of the node's function, which takes the rated data as `df`; code the other steps cannot hold goes in a **Free code** step.

    | Setting in the editor | Stored as |
    |---|---|
    | The tables | `tables`: a list with one object per table |
    | **FACTORS** | `tables[].factors`: the input columns to match on, at most 3 |
    | A table's name in the list | `tables[].output_column` |
    | **ON MISS** and **DEFAULT** | `tables[].default_value`: a number such as `1.0` on **Use default**, absent on **Leave empty** |
    | The relativities | a grid: with one factor, `tables[].rows` holds a line per level, the level and its relativity; with two or three, `tables[].columns` lists the last factor's levels and each line of `tables[].rows` holds the other factors' levels, then a relativity per column, `null` where there is no entry |
    | The combined outputs | `combined_outputs`: a list with one object per combined output |
    | **COMBINED OUTPUT COLUMN** | `combined_outputs[].output_column` |
    | **OPERATION** | `combined_outputs[].operation`: `"multiply"`, `"add"`, `"min"` or `"max"` |
    | **BASE VALUE** | `combined_outputs[].base_value`, as text such as `"1.0"` |
    | **TRANSFORM** tab | the function body, which Haute reads the steps back from |
    | **COLUMNS** tab | `selected_columns` |

    With no editor control:

    - `tables[].factor_dtypes`: the data types of the factor columns, which Haute records.

    Without a `default_value`, a combined output treats the table's empty output as the operation's neutral element (×1.0 / +0.0).

    A one-way area factor, as stored:

    ```json
    {
      "factors": ["area"],
      "output_column": "area_factor",
      "default_value": "1.0",
      "rows": [
        ["London", 1.25],
        ["Manchester", 1.1],
        ["Rural", 0.85]
      ]
    }
    ```

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `code` | text | The Polars code the node's function runs; when `steps` are present, their rendering. |
    | `steps` | list of map of text to any JSON value | The low-code steps, in order, rebuilt from the node's code each time it loads; the config file does not hold them. |
    | `tables` | list of object | The rating tables. |
    | `tables[].factors` | list of text | The factor columns the table is keyed by, at most three. |
    | `tables[].factor_dtypes` | map of text to map of text to any JSON value | For each factor, the type its levels are read as. |
    | `tables[].output_column` | text | The column the looked-up value is written to. |
    | `tables[].default_value` | text or number or `null` | The value every factor combination the table does not hold takes; absent or `null` leaves such a combination empty. |
    | `tables[].entries` | list of map of text to any JSON value | The table's rows, each a level of every factor and its `value`; the config file writes them as a grid of `columns` and `rows`. |
    | `combined_outputs` | list of object | Columns combined from the tables' values. |
    | `combined_outputs[].output_column` | text | The combined column. |
    | `combined_outputs[].operation` | `"multiply"` or `"add"` or `"min"` or `"max"` | How the tables' values are combined. |
    | `combined_outputs[].base_value` | text or number | The value the combination starts from: a number, or the editor's text of one. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Banding](banding.md)  - create the bands the tables look up
- [Polars (Getting Started)](../../getting-started/polars.md#how-rating-tables-and-banding-work)  - how rating tables work under the hood
