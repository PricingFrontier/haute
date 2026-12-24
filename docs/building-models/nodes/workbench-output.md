# Workbench Output

When your quotes are keyed in through the project's [workbench](../../building-the-workbench/index.md), its schema also defines what a priced quote fills in: its tables' outputs. The Workbench Output is the pipeline's response for those quotes.

- Its tables are the outputs of the workbench's tables, read from the workbench's files wherever the pipeline runs.
- Each table is an input of the node, and you connect a frame (a table of data) to it.
- When the pipeline runs, each table is filled from its frame, and the filled tables are the response.

!!! info "When to use"
    While the project's workbench is enabled, the palette offers the Workbench Output in place of the [Quote Response](output.md). Use it as the response for live pricing of keyed-in quotes. Without a workbench, use the Quote Response and map its columns yourself.

A Workbench Output has no outputs: nothing connects out of it. Its inputs come from the workbench's schema.

- Each table of the schema that has outputs is a separate input, named by the table's name with `_output` (`ce_equipment_output`). Drag a connection from the node whose frame fills the table onto that input.
- **transaction_details_output** is there in every workbench. It takes the premium and the fees, in Haute's own table ([Transaction details](../../building-the-workbench/schema.md#transaction-details)). Until it is connected no quote can be marked final.
- A table takes one connection, and a node fills one table. To fill two tables from the same data, give each its own node.
- A pipeline has only one Quote Response or Workbench Output. Once it has either, the palette entry is greyed out with "Only one Quote Response or Workbench Output allowed per pipeline".
- Enabling or disabling the workbench changes only what the palette offers. To swap a Quote Response for a Workbench Output, delete the Quote Response and drag in the Workbench Output.

## TABLES FROM THE WORKBENCH

The panel lists the outputs of the workbench's tables and shows how the frames connected to them fill them. Nothing in it can be changed here:

| Shown | What it means |
|---|---|
| The table's name with `_output` | The input's name. |
| **one per quote** or **many per quote** | Whether a quote has one row of the table or a list of them. |
| **From** ... or **Not connected** | The node whose frame fills the table, or that nothing does yet. |
| Each column's name and type, in a box | The box's border is coloured when the connected frame doesn't fill the column (see below). |
| A warning under the name | The name can't be an input: it isn't an identifier, or another table has it. Rename the table in the workbench. |
| **No columns yet, so no port.** | The table has no outputs, so there is nothing to fill. Add its outputs in the workbench. |

A column's box has a coloured border when its frame doesn't fill it:

| Border | What it means |
|---|---|
| **red** | The column is missing: the connected frame has no column of exactly that name, or nothing is connected to the table. |
| **orange** | The frame has the column, but of a type that doesn't fit. Hold the pointer over the box to see the frame's type. |

- Either way, the column is left empty when the pipeline runs.
- The borders show the frame as it was when the node it comes from was last previewed. Preview that node to bring them up to date.
- A table's **quote_reference** and **quote_option**, which the response fills, are never red or orange.

The tables are the workbench's schema, edited in the Workbench view, which **Edit in Workbench** in this section opens. They follow a save as a Workbench Input's tables do ([TABLES FROM THE WORKBENCH](workbench-input.md#tables-from-the-workbench)): the node's inputs follow the saved tables, and a connection to a table that was renamed or removed is removed.

A Workbench Output needs the project's workbench, as a [Workbench Input](workbench-input.md) does.

## Filling the tables

Each table is filled from the frame connected to it.

### Columns

Each of the table's columns is filled from the frame's column of exactly the same name, capitals included; the frame's other columns are left out. Each column takes the type the workbench declares: an integer column can fill a Decimal one, and a categorical column a Text one. An amount in `transaction_details` is rounded to the table's decimal places as it is filled.

### What is left empty

Two things are left empty. Neither stops the run, so the pipeline previews and prices while you are still building it.

- **A column the frame doesn't have**, or has with a type that doesn't fit (a Text column for a Decimal one, say). Its values are null, and the panel flags it ([TABLES FROM THE WORKBENCH](#tables-from-the-workbench)).
- **A table nothing is connected to.** A table with one row per quote gets one row of nulls, and a table with many rows gets none.

To fill a column, give the frame a column of its name and type before the Workbench Output, for example in a [Transform](transform.md) node.

### Rows and the index

How many rows a table takes:

- A table with one row per quote takes exactly one row from its frame.
- A table with many rows per quote takes all of its frame's rows, in the order the frame delivers them. A step before the Workbench Output that leaves row order to Polars, such as an [Edge Join](edge-join.md) with **MAINTAIN ORDER** set to **None**, can list the rows in a different order from one run to the next.

A many-row table that also has inputs takes its [index](../../building-the-workbench/schema.md#the-index) too, in a column of the index's name. Keep the index on the frame all the way from the Workbench Input's table to here, because each output row is put on the quote's row that holds the same index value.

When the quote is priced, each of these stops the pricing:

- an output row with no index value
- an index value given twice
- an index value that no row of the quote holds

The message names the table and the values, such as "ce_equipment_output does not fit ce_equipment's rows: item_number 3 is given twice." The node's own preview shows the rows as they are.

If the pipeline returns nothing for a row of the quote, that row's outputs are empty.

A many-row table with no inputs fills its index as the schema says it gets its values:

| Index values | What the table takes |
|---|---|
| **Numbered** | The rows are numbered 1, 2, 3 in the order the frame delivers them, whatever the frame holds under the index's name. |
| **Typed** | The frame's values, one on every row and no two the same. |
| **A row for each value** | The frame's values too. Each must be one of the index's values, and none may appear twice. |

A value missing, given twice, not one of the values, or, for Text, longer than 255 characters, stops the pricing with a message naming the table and the values.

### The quote's reference and option

A table's reference (**quote_reference**, or the name the schema gives it) and **quote_option** are left empty in the node's own tables, whatever its frame holds. The response gives every row the quote's reference and option (see [The response](#the-response)), so a pipeline need not carry them through.

## The node's preview

Click the node to preview its tables, filled for the workbench's sample quote.

- **One table at a time.** Each table is a dataframe. When there are several, the table picker at the top of the preview chooses which one shows. The preview keeps the table you picked when you refresh it, when the pipeline recalculates and when you come back to the node.
- **Tracing a value.** Click a value to trace it back through the pipeline. It is traced from the node connected to its table, through the frame's column of the same name. A null the Workbench Output filled in, for a column the frame doesn't fill or a table nothing is connected to, has nothing to trace.

In Preview, the workbench prices the sample live and shows the answer in its output columns (see [Preview](../../building-the-workbench/preview.md)). The node's own preview runs on the same sample as you typed it, saved or not, and on the tables as saved ([The sample quote](workbench-input.md#the-sample-quote)).

## The response

When the pipeline answers a request, the tables become the response for one quote. This is so through a deployment's `/quote`, and through `pipeline.run()` and `pipeline.score()` in code.

- Each one-row table is an object under the table's name (without `_output`).
- Each many-row table is a list of objects under the table's name.
- Every row holds the quote's **quote_reference** and **quote_option**.

For example:

```json
[
  {
    "transaction_details": { "quote_reference": "Q-000123", "quote_option": 2, "full_term_premium": 1300.0, "fee": 25.0 },
    "layers": [
      { "quote_reference": "Q-000123", "quote_option": 2, "layer": 1, "premium": 800.0 },
      { "quote_reference": "Q-000123", "quote_option": 2, "layer": 2, "premium": 500.0 }
    ]
  }
]
```

The reference and option are the request's, read from its `quote_details`. In code:

- `run()` answers as quote `PREVIEW`, option 1.
- `score()` answers with the `quote_details` frame it is given. Without one, it leaves the reference and option out.

Values that are null, and tables with no rows, are left out of the response, as in a Quote Response's.

A Workbench Output answers one quote per request.

- A deployed pipeline refuses a request of several quotes at its Workbench Input ("A Workbench Input reads one quote per request, and this request holds 2.").
- A frame that brings more or fewer than one row to a table with one row per quote stops the run with "The Workbench Output's '...' table has one row per quote, but the frame connected to it has 2 rows." `pipeline.score()` can bring such a frame.

??? note "In the pipeline file"
    A pipeline holds one Workbench Output, so the node is always named `workbench_output`, and it has no rename.

    The node's decorator in the pipeline's `.py` file names its JSON sidecar, `@pipeline.workbench_output(config="config/workbench_output/workbench_output.json")`, which holds none of its tables: they are the workbench's files, read as a [Workbench Input](workbench-input.md)'s are, and a sidecar holding `tables` is refused.

    | Setting in the editor | Stored as |
    |---|---|
    | The tables | the workbench's files, a table each in `workbench/schema/`, never the sidecar |
    | The table each connection fills | the `target_port` of each `pipeline.connect("priced", "workbench_output", target_port="pricing_output")` |

    Deploying refuses a connection to a table the workbench does not have.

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

- [Workbench Input](workbench-input.md)  - the entry point whose tables the workbench defines
- [Quote Response](output.md)  - the response whose columns you map yourself
