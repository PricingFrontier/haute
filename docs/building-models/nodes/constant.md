# Constant

You have values that don't change per quote: expense loadings, tax rates, minimum premiums, effective dates. The Constant node stores them in one place, available to every downstream node.

!!! info "When to use"
    Use this to store values that don't change per quote. To read a value in any node without joining it on, or to give it a different value per source, use a [global constant](#global-constants) instead.

A Constant has no inputs. Its output is a single-row table with one column per value. The panel has two tabs: **CONFIG** and **COLUMNS**.

## The CONFIG tab

**VALUES** lists the constants, one row each:

| Field | What it does |
|---|---|
| Name (placeholder "name") | The column the value becomes. Every value needs its own name: clearing a name is refused ("Enter a name"), so the value keeps its last name until you type a new one, and a name another row uses is refused ("Another value is named expense_loading"). |
| Value (placeholder "value") | The value: a number or text, decided by what you type (see below). |

A value is a number only when you type it in the plain form a number is saved in. Anything else is text, kept as typed:

| You type | The value is |
|---|---|
| A whole number with no leading zero or plus sign, such as `250` | A whole number, which stays whole |
| A decimal with a digit on each side of the point, no extra zeros at the end and no exponent, such as `1.15` or `1.0` | A decimal, which stays a decimal |
| Anything else, such as `0123`, `1E5`, `1.50`, `.5` or `True` | Text, as typed. A code with a leading zero keeps it. |
| `nan`, `inf`, or a whole number too large for a 64-bit integer | Refused ("Enter a finite number, or text.") |

So type a loading as `1.5`, not `1.50`: with the extra zero it is text.

The value runs as it is saved: what you see in the settings file is what the node outputs.

- **Add value** adds a row with the value `0`, named with the first free `constant_<n>` (`constant_2`, `constant_3` and so on).
- The bin at the end of a row (its tooltip reads "Remove") deletes it.

A new node starts with one value, `constant_1` = `1.0`. With no named values at all, the node outputs a single column called `constant`.

!!! note "Dates"
    A value is a number or text, never a date. For dates, type them as text (e.g. `2025-01-01`) and convert them in a downstream Transform node if needed, for example with a **Change types** step to **Date (date)**.

## The COLUMNS tab

The **COLUMNS** tab chooses which of the constants the node passes on (see [Working with any node](index.md#working-with-any-node)).

## Connecting to other nodes

The Constant node produces a single-row table. To give every row of your main data access to every constant, cross-join the two:

- **With an [Edge Join](edge-join.md)**: drag the Constant's output onto the connection that carries your data, then set **JOIN TYPE** to **Cross**.
- **In a [Transform](transform.md) node**: connect both, start from your data and add a **Join another input** step that joins the Constant's input with **cross: every combination of rows**. Then add steps that use the constants, such as an **Add column** step that multiplies `base_premium` by `expense_loading`.

## Example

1. Add a Constant node called `params`. Change the first row to `expense_loading` = `1.15`.
2. Click **Add value** twice and fill in `tax_rate` = `0.12` and `min_premium` = `250`.
3. Connect `params` and your data, `quotes`, to a Transform node.
4. In the Transform node, **Start from** `quotes`.
5. Add **Join another input** with **cross: every combination of rows** and `params`.
6. Add **Formula** with **Column name** `loaded_premium` and the formula `base_premium * expense_loading`.

The Constant's preview is one row:

```
| expense_loading | tax_rate | min_premium |
|-----------------|----------|-------------|
| 1.15            | 0.12     | 250         |
```

and the Transform node's **Generated code** panel shows:

```python
df = quotes
df = df.join(params, how="cross", suffix="_right", maintain_order="left_right")
df = df.with_columns(
    (pl.col("base_premium") * pl.col("expense_loading")).alias("loaded_premium")
)
```

## Global constants

Global constants belong to the pipeline rather than to a node: every node can read them without a join, and each can hold a different value per [source](source-switch.md), such as a different expense loading for `live` and `batch`. The toolbar's **Constants** button opens the **Global Constants** pane, a table with one row per constant:

| Column | What it does |
|---|---|
| **NAME** | The name nodes read it by: a letter, then letters, digits and underscores. |
| **TYPE** | **Integer**, **Decimal**, **Text**, **True/false** or **Date**. Changing the type keeps each value that converts exactly and empties the rest. |
| **SPLIT** | Off, one value serves every source; on, each source has its own value. Switching it off keeps the `live` value, and asks first if another source's value differs. |
| One column per source | The value, in the source's column. A constant that is not split has one box across them all. |
| **USED BY** | How many nodes read the constant; point at the number to see which. |
| The bin | Deletes the constant. |

- **Add constant** adds an empty **Decimal** constant named `constant_1`, `constant_2` and so on.
- **What blocks a save.** A name that is invalid or already used, or a value that is invalid or left empty, is outlined and listed under the table. The pipeline cannot be saved until it is fixed. Empty text is allowed.
- **A value missing for one source.** A split constant with no value for a source is marked as missing but can be saved. A node that reads it under that source fails, and the message names the constant and the source.
- **Renaming or deleting** a constant that nodes read asks first, naming those nodes.

A run reads each constant's value for the source it runs under:

- Previews and traces use the toolbar's source.
- A Data Output write or a solve uses the source it runs on (see [Source Switch](source-switch.md)).
- The deployed pipeline uses `live`.

To use a constant in a node:

- **In a step**, choose **Constant** as the kind of a value (offered where a constant of the right type exists), then pick the constant. In a formula, type the constant's name, or `global_constants.<name>` when a column has the same name.
- **In code**, such as a **Free code** step, write `global_constants.<name>`, for example `pl.col("base_premium") * global_constants.expense_loading`.

The constants are saved in `config/global_constants.json`, beside the node settings.

??? note "In the pipeline file"
    The node's settings are stored in a JSON sidecar, `config/constant/<node name>.json`, which the node's decorator in the pipeline's `.py` file names: `@pipeline.constant(config="config/constant/<node name>.json")`.

    | Setting in the editor | Stored as |
    |---|---|
    | **VALUES** | `values`: a map from each constant's name to its value, one a line: a number as a number, anything else as typed |
    | **COLUMNS** tab | `selected_columns` |

    ```json
    {
      "values": {
        "expense_loading": 1.15,
        "tax_rate": 0.12,
        "min_premium": 250
      }
    }
    ```

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `values` | list of object | The values, one column each; the config file writes them as a map from each name to its value. |
    | `values[].name` | text | The column the value is written to. |
    | `values[].value` | text or number or `true` or `false` or `null` | The value, read as a number where it is one and kept as it is otherwise. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Edge Join](edge-join.md)  - to join the constants onto your data without a Transform node
- [Transform](transform.md)  - for calculations that use the constants
