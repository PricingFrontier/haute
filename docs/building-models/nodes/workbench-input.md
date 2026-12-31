# Workbench Input

When your quotes are keyed in through the project's [workbench](../../building-the-workbench/index.md), its [schema](../../building-the-workbench/schema.md) already defines the quote's tables. The Workbench Input is the pipeline's entry point for those quotes. Its tables are the workbench's input tables. The node reads them from the workbench's files wherever the pipeline runs, so they change as you save the schema.

!!! info "When to use"
    While the project's workbench is enabled in `haute.toml` (`[workbench] enabled = true`, which `haute init --workbench` writes), the palette offers the Workbench Input in place of the [Quote Input](quote-input.md). Use it as the entry point for live pricing of keyed-in quotes. Without a workbench, use the Quote Input and build its tables from a sample file.

A Workbench Input has no inputs: nothing connects into it. Its outputs come from the workbench's schema.

- Each table of the schema that has inputs is a separate output, holding the table's inputs. Of Haute's `transaction_details` it holds only what the transaction is: Haute reads the typed amounts itself. The output is named by the table's name with `_input` (`ce_equipment_input`). Connect each output to the node that uses it.
- A pipeline has only one Quote Input or Workbench Input. Once it has either, the palette entry is greyed out with "Only one Quote Input or Workbench Input allowed per pipeline".
- Enabling or disabling the workbench changes only what the palette offers. To swap a Quote Input for a Workbench Input, delete the Quote Input and drag in the Workbench Input.

The panel has no tabs.

## TABLES FROM THE WORKBENCH

The section lists those tables, each holding its inputs. You can't edit them here:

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

## MTAs and cancellations

The node reads one quote, whatever change it is part of. Haute prices a mid-term adjustment (MTA) by running the pipeline on the policy as changed and as it was, each for the full term, and works out what to charge from the two. It never runs the pipeline for a cancellation. So the pipeline prices every quote for the full term and needs no steps of its own for either.

The `transaction_details_input` output says what a pipeline may need to know:

- **transaction_type** is `quote`, on a renewal too, or `mta`.
- **rating_date** is the day whose rates price the quote. Use it, not today's date, to choose the rates.

[MTAs and Cancellations](../../building-the-workbench/mtas-and-cancellations.md) covers what Haute charges.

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

A live request prices a new quote, and needn't hold `transaction_details`. One that asks for an MTA or a cancellation, or that gives an amount or an override there, is refused: the underwriter app prices those.

## The quote's reference and option

`quote_details` is Haute's own table in every workbench's schema ([Quote details](../../building-the-workbench/schema.md#quote-details)). Every table but `quote_details` leads with the quote's reference (**quote_reference**, or the name the schema gives it) and **quote_option**.

- **In a request.** A request names them in its `quote_details` and nowhere else, and the node puts them on every row of the other tables.
    - Match the [reference type](../../building-the-workbench/schema.md#choosing-the-reference-type) in the schema. For **String**, send JSON text such as `"00123"`. For **Integer**, send a JSON integer such as `123`, from `0` to `9223372036854775807`. Use String to keep leading zeros.
    - A missing key, a key in another table or a reference of the wrong type is refused. The message names the field.
    - A request with no `quote_details` at all is told what to add.
    - A request may leave out the other columns of `quote_details`, and they are then null. That includes the ones the underwriter app sets: its stage and who made and last changed the quote.
- **In the sample.** The sample is read as quote `"12345"` for String or `12345` for Integer, option 1.

To join the tables, see [Joining the schema's tables](../../building-the-workbench/schema.md#joining-the-schemas-tables).

## Pricing in memory

A quote and its rating tables are small, so pricing one gains nothing from writing intermediate data to disk to save memory.

- **A request of one quote is always priced in memory.** That is the sample priced in [Preview](../../building-the-workbench/preview.md#live-pricing), a test quote, the underwriter app's price and a deployed pipeline's request, wherever they run. There is nothing to switch on.
- **A workbench project's node previews keep their data in memory too.** **In memory** in [Pipeline settings](../pipeline-settings.md#memory) (the toolbar's **Pipeline** button) is on unless you switch it off.
- **Switch it off for a pipeline whose previews read large data.** With it on, such a preview holds all its data in memory, and a preview that outgrows its memory limit stops.
- **In a project without a workbench, In memory starts off**, since its previews may read large data.

??? note "In the pipeline file"
    A pipeline holds one Workbench Input, so the node is always named `workbench_input`, and it has no rename.

    The node's decorator in the pipeline's `.py` file names its JSON sidecar, `@pipeline.workbench_input(config="config/workbench_input/workbench_input.json")`, which holds none of its tables: they and the sample are the workbench's files, the pipeline folder's `workbench/`, which the pipeline reads wherever it runs from its source, in the editor, in `haute run` and in its own `run()`.

    | Setting in the editor | Stored as |
    |---|---|
    | The tables | the workbench's files, a table each in `workbench/schema/`, never the sidecar |
    | The sample | the workbench's files, a table's rows each in `workbench/sample/`, never the sidecar |

    A sidecar holding `tables` or `sample`, as one an earlier Haute wrote holds copies of them, is refused naming them ("workbenchInput config contains the removed tables and sample fields."); open the pipeline in the editor and repair the node, or delete the two keys.

    The pipeline reads a request, and its previews and `run()` the sample, into one dataframe per table. `haute deploy` and `haute app build` read the workbench's files once and carry the tables in what they build, never the sample. Deploying takes the request's shape from the tables too, so it needs no sample file, and never reads `sample`: it checks the pipeline on one quote with nothing filled in, one row of nulls per table under the reference `12345` and option 1, so a node that can't take a null stops the deploy as it stops a preview of a table with no values. A served request is read from the records as they were sent, so a value that doesn't fit answers the request with a 422 naming it, and a quote may leave a table out.

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Quote Input](quote-input.md)  - the entry point whose tables you build from a sample file
- [Quote Response](output.md)  - for the columns the API returns
- [Workbench Output](workbench-output.md)  - for the output tables the workbench defines
