# Data Output

You want to save results  - scoring a full dataset and writing the output to parquet, CSV, a database table or a Databricks table for downstream analysis.

!!! info "When to use"
    Use this for batch scoring  - processing a full dataset and saving the results. For live API responses, use [Quote Response](output.md) instead.

This node takes a single input and passes it on unchanged.

- It writes only when you click **Write**. Running or previewing the pipeline passes data through a Data Output without writing anything.
- A deployed pricing API never writes: its Data Output nodes pass data through without invoking the writer.
- You can have multiple Data Output nodes in a pipeline, for example to write both a parquet file and a CSV, or to save results at different stages.
- A Data Output cannot be reused with **Create Instance** ([Reusing a node](instances.md)): two writers to the same destination are refused. Add a separate Data Output with its own destination.

## The CONFIG tab

**PROVIDER** comes first, then **FORMAT** and **MODE** for every provider but Databricks:

| Field | What it does |
|---|---|
| **PROVIDER** | Where the data goes: **File** (the default), **Database**, **Lakehouse** or **Databricks**. Changing it keeps only the settings the new provider uses. |
| **FORMAT** | The format to write, from the formats the provider supports (see the table below). A format whose writer needs a package that is not installed is listed with **needs one of:** and the package, and a format Polars marks as unstable is listed with **(unstable)**. |
| **MODE** | **sink** streams the data to the destination; **write** collects it all in memory, then writes it. Shown when the format supports more than one mode, or once a mode is set (a new node starts on **sink**). Each format offers only the modes Polars supports for it. |

The formats each provider offers:

| **PROVIDER** | **FORMAT** |
|---|---|
| **File** | **Parquet**, **CSV**, **NDJSON**, **JSON**, **Arrow IPC / Feather**, **Arrow IPC stream**, **Avro**, **Excel** |
| **Lakehouse** | **Delta Lake**, **Iceberg** |
| **Database** | **Database (URI)** |
| **Databricks** | none: the output is always loaded as a table |

A finished output is put in place in one step, so the destination never holds half an output:

- A file is written to a temporary file beside the destination, and takes the destination's place once it is complete.
- A lakehouse or database table gets its rows through the table's own commit.

The other fields depend on the provider.

### File

| Field | What it does |
|---|---|
| **FILENAME OR PATH** | The file to write. Type a name or pick one from the file browser. The rules for a name or path are under this table. |

What you type in **FILENAME OR PATH** is read as follows:

- **A bare file name** goes in the project's `files/outputs/` folder. The format's extension is added when the name has none: `scored_policies` with Parquet selected writes `files/outputs/scored_policies.parquet`.
- **A relative path**, such as `exports/scored.parquet`, is taken from your project folder, not from the pipeline file's folder.
- **An absolute path** is refused on saving, and the message gives the path from the project folder to write instead.
- Missing folders are created.

### Database

| Field | What it does |
|---|---|
| **CONNECTION ENVIRONMENT REFERENCE** | The name of an environment variable that holds the database URI. |
| **CREDENTIAL-FREE URI** | A database URI without credentials, used instead of the connection reference. |
| **TABLE** | The table to write. |

The two connection fields work as they do on a Data Input. Its [Database](data-input.md#database) section says where the environment variable is set and what a URI looks like.

### Lakehouse

| Field | What it does |
|---|---|
| **TABLE LOCATOR** | The folder the table is written to: the counterpart of a Data Input's, which names the table to read. Type it, or for Delta Lake open the folder in the file browser and click **Use this folder**. It is read as **FILENAME OR PATH** is: a bare name goes in the project's `files/outputs/` folder, and a path is taken from your project folder. No extension is added. |

### Databricks

| Field | What it does |
|---|---|
| **SQL WAREHOUSE** | The SQL warehouse that runs the write. The list loads when the panel opens and marks serverless warehouses; if the workspace has only one, it is chosen for you. **Enter HTTP path manually...** takes an all-purpose cluster's HTTP path instead. |
| **TABLE** | Choose a **Catalog** and **Schema**, then type a **Table name** or pick one of the schema's tables. A name that does not exist yet is created by the first write. Names may use letters, digits, underscores and hyphens. |
| **WRITE MODE** | **Replace table** (the default) replaces the table's rows and columns with the output; **Append rows** adds the output's rows, matched by column name, and creates the table if it is missing. |

A Databricks output has no **FORMAT**, **MODE** or **ARGUMENTS**.

### ARGUMENTS

A File, Database or Lakehouse output's fields end with **ARGUMENTS**: extra options for the Polars function that writes the output (its writer). **Add argument** adds a row with a **name** (suggested from the arguments the writer accepts) and a JSON value (for example `","` or `true`). Only arguments the writer accepts are allowed; an unknown name or a value that is not valid JSON is flagged.

## Writing

When the settings are complete, the panel shows the resolved **Destination:** before you write, and warns if the destination's extension does not match the selected format.

**Write** runs the pipeline up to the node and writes the full dataset to the destination. It is disabled until the settings are complete, and reads **Writing...** while it runs. When it finishes, the panel reports the result with the number of rows and the path.

If the destination already exists:

| Destination | What happens |
|---|---|
| A file | The panel asks you to confirm with **Replace existing file** before overwriting it. |
| A lakehouse or database table | The Polars writer's own behaviour, which you can set with **ARGUMENTS** (for example `if_table_exists` for a database table). |
| A Databricks table | **WRITE MODE** decides, so there is no separate confirmation. |

A Databricks write runs in four stages:

1. It streams the output to a Parquet file.
2. It uploads the file to a `haute_staging` volume in the target table's schema. The first write creates the volume.
3. It loads the file into the table on the chosen SQL warehouse.
4. It deletes the uploaded file.

The write uses the same `DATABRICKS_HOST` and `DATABRICKS_TOKEN` (or service-principal) credentials as a Databricks Data Input. Your token needs permission to create a volume and tables in the schema, or a `haute_staging` volume you have created for it.

## The COLUMNS tab

By default every input column is written; to write only some of them, untick the others on the **COLUMNS** tab, with no upstream node needed (see [The node panel](index.md#the-node-panel)).

## Example

Writing a scored dataset to parquet:

1. Connect the scored data to a Data Output node.
2. Leave **PROVIDER** on **File**, **FORMAT** on **Parquet** and **MODE** on **sink**.
3. Type `scored_policies` in **FILENAME OR PATH**. The panel shows the destination, `files/outputs/scored_policies.parquet`.
4. Click **Write**.

??? note "In the pipeline file"
    The node's settings are stored in a JSON sidecar, `config/data_output/<node name>.json`, which the pipeline's `.py` file names in the node's decorator: `@pipeline.data_output(config="config/data_output/<node name>.json")`. Every configuration chooses exactly one destination with `output_type`.

    | Setting in the editor | Stored as |
    |---|---|
    | **PROVIDER** | `output_type`: `"file"`, `"lakehouse"`, `"database"` or `"databricks"` |
    | **FORMAT** | `format`: `"parquet"`, `"csv"`, `"ndjson"`, `"json"`, `"ipc"`, `"ipc_stream"`, `"avro"` or `"excel"` for a file; `"delta"` or `"iceberg"` for a lakehouse; `"database"` for a database |
    | **MODE** | `mode`: `"sink"` or `"write"`; absent uses the format's usual mode |
    | **FILENAME OR PATH**, **TABLE LOCATOR** | `path` |
    | **CONNECTION ENVIRONMENT REFERENCE** | `connection` |
    | **CREDENTIAL-FREE URI** | `uri` |
    | **TABLE** | `table` (`catalog.schema.table` for Databricks) |
    | **SQL WAREHOUSE** | `http_path` |
    | **WRITE MODE** | `write_mode`: `"overwrite"` or `"append"`; absent replaces the table |
    | **ARGUMENTS** | `arguments`, a map of argument name to value |
    | **COLUMNS** tab | `selected_columns` |

    The column metadata any node may carry, `column_renames`, has no editor control on
    this node.

    A Databricks output has no `format`, `mode` or arguments:

    ```json
    {
      "output_type": "databricks",
      "http_path": "/sql/1.0/warehouses/abc123",
      "table": "main.pricing.scored_policies",
      "write_mode": "overwrite",
      "arguments": {}
    }
    ```

    The example above is stored as:

    ```json
    {
      "output_type": "file",
      "format": "parquet",
      "mode": "sink",
      "path": "scored_policies"
    }
    ```

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `arguments` | map of text to any JSON value | Arguments passed to the Polars write or sink call, by parameter name. |
    | `mode` | `"sink"` or `"write"` | Whether the frame is streamed to the destination (`sink`) or collected and written (`write`). With `output_type` `"file"`, `"database"`, `"lakehouse"`. |
    | `output_type` | `"file"` | The destination: a file. |
    | `format` | text | The file format, such as `parquet` or `csv`. With `output_type` `"file"`, `"database"`, `"lakehouse"`. |
    | `path` | text | The file written, from the project root: a save refuses an absolute path. With `output_type` `"file"`, `"lakehouse"`. |
    | `connection` | text | The name of the environment variable that holds the database URI; exactly one of `connection` and `uri`. With `output_type` `"database"`. |
    | `uri` | text | A credential-free database URI; exactly one of `connection` and `uri`. With `output_type` `"database"`. |
    | `table` | text | The table written. With `output_type` `"database"`, `"databricks"`. |
    | `http_path` | text | The SQL warehouse's HTTP path. With `output_type` `"databricks"`. |
    | `write_mode` | `"overwrite"` or `"append"` | Whether a load replaces the table's rows or adds to them. With `output_type` `"databricks"`. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Quote Response](output.md)  - define the API response for live pricing
