# Workbench Input

When your quotes are keyed in through the project's [workbench](../../building-the-workbench/index.md), its [schema](../../building-the-workbench/schema.md) already defines the quote's tables. The Workbench Input is the pipeline's entry point for those quotes. Its tables are the workbench's input tables. The node reads them from the workbench's files wherever the pipeline runs, so they change as you save the schema.

!!! info "When to use"
    While the project's workbench is enabled in `haute.toml` (`[workbench] enabled = true`, which `haute init --workbench` writes), the palette offers the Workbench Input in place of the [Quote Input](quote-input.md). Use it as the entry point for live pricing of keyed-in quotes. Without a workbench, use the Quote Input and build its tables from a sample file.

A Workbench Input has no inputs: nothing connects into it. Its outputs come from the workbench's schema.

- Each table of the schema that has inputs is a separate output, holding the table's inputs. The output is named by the table's name with `_input` (`ce_equipment_input`). Connect each output to the node that uses it.
- A pipeline has only one Quote Input or Workbench Input. Once it has either, the palette entry is greyed out with "Only one Quote Input or Workbench Input allowed per pipeline".
- Enabling or disabling the workbench changes only what the palette offers. To swap a Quote Input for a Workbench Input, delete the Quote Input and drag in the Workbench Input.

The panel has no tabs.

## TABLES FROM THE WORKBENCH

The section lists the workbench's tables that have inputs, each holding its inputs. You can't edit them here:

| Shown | What it means |
|---|---|
| The table's name with `_input` | The output's name, and the input name downstream nodes see. |
| **one per quote** or **many per quote** | Whether a quote has one row of the table or a list of them. |
| Its columns | Each column's name and type. |
| A warning under the name | The name can't be an output: it isn't an identifier, it's a Python keyword, or another table has it. Rename the table in the workbench. |
| **No columns yet, so no port.** | The table has no inputs, so there is nothing to read into it. Add its inputs in the workbench. |

The tables are the workbench's schema, edited in the Workbench view. **Edit in Workbench** in this section opens it, and the switcher at the bottom of the node palette brings you back to **Pricing**.

When you save (**Save**, or Ctrl+S, from either view):

1. The workbench's files are saved.
2. The editor fetches the tables again, and the node's outputs follow.
3. The pipeline is saved.

The editor fetches the tables too when the workbench's files change on disk, by hand or with a branch switch.

Connections follow table names:

- A connection to a table that keeps its name stays.
- A connection to a table that was renamed or removed is removed, with a message. An undo never brings it back.

Schema changes not yet saved in the Workbench are priced on the Workbench's own sheets but don't reach the pipeline until saved. The sample reaches it at once ([The sample quote](#the-sample-quote)).

A Workbench Input inside a submodel takes the same tables.

A Workbench Input needs the project's workbench: in a project whose workbench is not enabled, its previews and runs stop with "The Workbench Input reads its tables from the project's workbench, which haute.toml does not enable."

## Previous version

Turn on **Previous version** when the pipeline prices mid-term adjustments (MTAs) or cancellations. Each is priced from the version of the policy it changes: an MTA charges for what changed, and a cancellation returns what is left.

The node then also gives each of the workbench's tables as that version held it:

| Output | What it holds |
|---|---|
| The table's name between `previous_` and `_input` (`previous_ce_equipment_input`) | The table's inputs in the version being changed |
| The table's name between `previous_` and `_output` (`previous_premium_output`) | The table's outputs in that version, as they were priced |

- **Joining them.** Every row carries the reference and option of the quote being priced. Join a previous table to the current one on the reference, **quote_option** and, for a table with many rows, its index. Say how the keys match (`validate="1:1"`), without which a quote with many rows is refused when it is priced. The rows come in the index's order.
- **On a new quote.** There is no earlier version. A table with one row per quote is one row of nulls, and a table with many rows has none. Fill the nulls (a previous premium of 0, for example), so one set of steps prices a new quote and an MTA alike.
- **What a quote is.** `quote_details.transaction_type` says it: `new`, `mta` or `cancellation`.
- **Turning it off.** The outputs go, with the connections to them. **Undo** brings both back.

[MTAs and Cancellations](../../building-the-workbench/mtas-and-cancellations.md) builds a pipeline that prices all three, step by step. Preview the pipeline on one by making the sample an MTA or a cancellation in the workbench's Preview ([An MTA or a cancellation](../../building-the-workbench/preview.md#an-mta-or-a-cancellation)).

Building the app and deploying stop while **Previous version** is on and nothing the response is made from reads one of these outputs, since an MTA would then be priced as a new quote. Connect one, or turn the setting off.

If a table of your own is named like one of them (`previous_policy` beside `policy`), the two outputs have the same name and the message names both. Rename the table, or turn the setting off.

## The sample quote

The node reads no data file. While you build, it runs on the workbench's sample quote: the values typed into the workbench's Tables and Collections in its [Preview](../../building-the-workbench/preview.md), saved or not.

### When a typed value reaches the pipeline

- A value you type in the workbench shows in the pipeline's previews when you switch back to **Pricing**, with no save.
- Back in **Pricing**, the preview on screen runs again when the sample has changed. In manual calculation it is marked out of date until you press **Refresh**.
- Once you have opened the Workbench, the editor sends the sample it holds with each preview, trace and data panel (a Rating Step's levels, Banding's statistics, Explore, the cache report).
- Until you have opened it, the sample is read from the workbench's files ([Workbench Files](../../building-the-workbench/files.md)) for each preview, so a change to the files reaches the next one.

### What still needs a save

- Only the sample is live. The tables, their columns and the sheets' **Show when** rules are the saved ones. A table or column you have added or renamed but not saved isn't in the pipeline yet, and values typed under it read as nothing typed until you save.
- Writing a Data Output, training a model, running an optimiser, the Assistant and `haute run` read the sample as saved.
- Test quotes don't read the sample: each prices the request saved with it, so changing the sample doesn't change what a test quote prices.
- Deploy and the app's build don't read the sample either. Their checks price a quote of their own whose values are all empty, so filling a value in the sample doesn't make a check pass.

### How the sample becomes tables

Each table is the sample's rows for it, with the types the workbench declares, read as a request is read:

- A table with one row per quote that you typed nothing into is one row whose values are all null.
- A table with many rows and nothing typed has no rows, as it has in a request.
- Before anything is typed at all, every table is one row of nulls.

### Nulls downstream

Nodes downstream run on those rows, so a preview shows every node's values as the sample gives them.

- A node that can't take a null fails on a null as it would on any.
- A [Rating Step](rating-step.md) table whose factor is null finds no entry and does what its **ON MISS** says. **Leave empty** leaves the rate empty, and **Use default** takes the table's **DEFAULT**.

### A value that doesn't fit its column

A value that doesn't fit its column, such as text in a number column, stops the previews with "The workbench's sample does not fit this Workbench Input's tables: ...". Correct it in the workbench, and save it so that runs reading the saved sample take it too.

### A live request

A live request never uses the sample. It holds one quote the same way, each table under its name: an object for a table with one row per quote, a list of objects for one with many. It is read into the tables the same way.

A request for an MTA or a cancellation says so in its `quote_details`, and gives the version it changes under `haute_previous`, its inputs and its outputs by table:

```json
{
  "quote_details": {
    "quote_reference": "ABC-1",
    "quote_option": 3,
    "transaction_type": "mta",
    "effective_date": "2026-08-08"
  },
  "policy": {"sum_insured": 500000},
  "haute_previous": {
    "inputs": {
      "quote_details": {"inception_date": "2026-01-01", "expiry_date": "2026-12-31"},
      "policy": {"sum_insured": 400000}
    },
    "outputs": {"premium": {"annual_premium": 12000}}
  }
}
```

The two go together, so a change is never priced as a whole new policy. A request is refused when it is:

- an MTA or a cancellation without `haute_previous`, or with one that lacks either policy date or holds no output;
- an MTA or a cancellation while **Previous version** is off;
- a new quote with `haute_previous`.

## The quote's reference and option

`quote_details` is Haute's own table in every workbench's schema ([Quote details](../../building-the-workbench/schema.md#quote-details)). Every table but `quote_details` leads with the quote's reference (**quote_reference**, or the name the schema gives it) and **quote_option**.

- **In a request.** A request names them in its `quote_details` and nowhere else, and the node puts them on every row of the other tables.
    - A request without them, or giving them in another table, is refused, and the message names the spot ("quote_details.quote_reference is None: the request names the quote's reference, a text").
    - A request with no `quote_details` at all is told what to add.
    - A request may leave out the other columns of `quote_details`, and they are then null. That includes the ones the underwriter app sets: its stage and who made and last changed the quote.
- **In the sample.** The sample is read as quote `PREVIEW`, option 1.

To join the tables, see [Joining the schema's tables](../../building-the-workbench/schema.md#joining-the-schemas-tables).

## Pricing in memory

A quote and its rating tables are small, so pricing one gains nothing from writing intermediate data to disk to save memory.

- **A request of one quote is always priced in memory.** That is a test quote, the underwriter app's price and a deployed pipeline's request, wherever they run. There is nothing to switch on.
- **A workbench project's previews keep their data in memory too.** **In memory** in [Pipeline settings](../pipeline-settings.md#memory) (the toolbar's **Pipeline** button) is on unless you switch it off.
- **Switch it off for a pipeline whose previews read large data.** With it on, such a preview holds all its data in memory, and a preview that outgrows its memory limit stops.
- **In a project without a workbench, In memory starts off**, since its previews may read large data.

??? note "In the pipeline file"
    A pipeline holds one Workbench Input, so the node is always named `workbench_input`, and it has no rename.

    The node's decorator in the pipeline's `.py` file names its JSON sidecar, `@pipeline.workbench_input(config="config/workbench_input/workbench_input.json")`, which holds none of its tables: they and the sample are the workbench's files, the pipeline folder's `workbench/`, which the pipeline reads wherever it runs from its source, in the editor, in `haute run` and in its own `run()`.

    | Setting in the editor | Stored as |
    |---|---|
    | Previous version | `previous_version` in the sidecar |
    | The tables | the workbench's files, a table each in `workbench/schema/`, never the sidecar |
    | The sample | the workbench's files, a table's rows each in `workbench/sample/`, never the sidecar |

    A sidecar holding `tables` or `sample`, as one an earlier Haute wrote holds copies of them, is refused naming them ("workbenchInput config contains the removed tables and sample fields."); open the pipeline in the editor and repair the node, or delete the two keys.

    The pipeline reads a request, and its previews and `run()` the sample, into one dataframe per table. `haute deploy` and `haute app build` read the workbench's files once and carry the tables in what they build, never the sample. Deploying takes the request's shape from the tables too, so it needs no sample file, and never reads `sample`: it checks the pipeline on one quote with nothing filled in, one row of nulls per table under the reference `PREVIEW` and option 1, so a node that can't take a null stops the deploy as it stops a preview of a table with no values. A served request is read from the records as they were sent, so a value that doesn't fit answers the request with a 422 naming it, and a quote may leave a table out.

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `previous_version` | `true` or `false` | Whether the node also gives the version of the policy an MTA or a cancellation is made from, each of the form's tables again under `previous_<table>_input` and `previous_<table>_output`. Off unless `true`. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Quote Input](quote-input.md)  - the entry point whose tables you build from a sample file
- [Quote Response](output.md)  - for the columns the API returns
- [Workbench Output](workbench-output.md)  - for the output tables the workbench defines
