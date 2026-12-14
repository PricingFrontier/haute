# Edge Join

An Edge Join is a compact node that joins another table into an existing connection. Use it to add columns to the table already travelling along a connection without adding a Transform node.

!!! info "When to use"
    - Adding external scores, lookup columns, or reference data to an existing table.
    - Keeping a common join visible on the canvas without writing custom Polars code.
    - Joining into a branch that already continues downstream.

An Edge Join takes exactly two inputs and has one output, the joined table. The inputs have fixed roles:

- **Dominant input**: the table already flowing along the connection.
- **Joining input**: the table being joined in.

The panel has two tabs: **CONFIG** and **COLUMNS**.

## Creating an Edge Join

Create an Edge Join in one of two ways:

- by dragging a connection onto an existing edge (an edge is a connection that is already between two nodes), or
- by connecting the output of one node to the output of another node, when there is no edge to drop onto.

Haute inserts a small join node on the canvas.

While you drag a connection over an edge it can join into, that edge is highlighted before you release the pointer, and a screen reader announces "Release to insert an Edge Join on this connection". If you move away or cancel, the highlight goes and nothing changes. An edge is not offered where a join would not be valid, for example where it would join a node's data to itself or make a loop.

## Canvas handles

On the canvas, the node is a compact marker with three handles:

- a **base input on the left**, for the dominant input
- a **join input above or below**, for the joining input
- one **output on the right**

The join handle sits on the side the joining input comes from: above the marker when that node is above it, and below when it is below. Before the joining input is connected, both the top and bottom join-handle candidates are available; either one connects the joining input.

## The CONFIG tab

If the node's settings or connections cannot work, a red box at the top, **EDGE JOIN CONFIG NEEDS ATTENTION**, lists what to fix, for example "Connect exactly one input to the join handle.", "Non-cross joins need join keys." or "Base key policy_ref is not in the current upstream columns."

!!! warning "Errors"
    A run stops with an error at this node when the join cannot work: a dominant or joining input is missing, two inputs have the same role, a join other than **Cross** has no keys, or Polars reports a problem with the columns, such as a missing join column.

### INPUT ROLES

| Control | What it does |
|---|---|
| **DOMINANT INPUT** | The input on the base handle, by name, or "Not connected". Its bin removes that connection. |
| **JOINING INPUT** | The input on the join handle, by name, or "Not connected". Its bin removes that connection. |
| **Swap** | Swaps the two inputs' roles. It is available once each role has exactly one input. |

Each input is shown by the name its data goes by. This is usually the upstream node's name. For a Quote Input table it is the table's label (for example, `quote_info`). For a submodel's output ([Ports](submodel.md#ports)), it is the output's port name when the output comes from the submodel's owner (for example, `factored`). From an instance it is the instance's name (for example, `motor_factors_2`), or `<instance>_<port>` when the submodel has more than one output (for example, `motor_factors_2_factored`). A Quote Input table never shows as the Quote Input's own name, `quote_input`.

### Join settings

| Field | What it does |
|---|---|
| **JOIN TYPE** | How rows are matched: **Left** (the default), **Inner**, **Full**, **Right**, **Semi**, **Anti** or **Cross**. Choosing **Cross** clears the join keys, because a cross join pairs every row with every row. Changing the type also changes **MAINTAIN ORDER** to the new type's order, unless you chose a different one. |
| Key mode | **Same-name keys** when both tables use the same key names, or **Paired base/join keys** when they differ. Hidden for **Cross**. Switching mode carries your keys across where they fit. |
| **SAME-NAME KEY 1**, 2, … | The key columns, chosen from the columns both inputs share. **Add same-name key** adds another; the bin removes one. When both inputs are first connected, the first shared column is filled in for you. |
| **BASE KEY 1** and **JOIN KEY 1**, … | Paired keys: a column of the dominant input and the column of the joining input it must equal. **Add key pair** adds another pair. |
| **SUFFIX** | Added to a joining-input column whose name clashes with a dominant-input column. Defaults to `_right`. |
| **COALESCE** | Whether each pair of key columns is merged into one column in the result: **True** or **False**, where the join type supports it. **Not set** leaves it to the join type, as Polars does. |
| **VALIDATE** | A check, made when the join runs, on whether a key may repeat in each input (Polars calls this cardinality): **1:1**, **1:m**, **m:1** or **m:m**. The first figure is for the dominant input and the second for the joining input: 1 means each key appears once there, and m means it may repeat. **Not set** checks nothing. The run fails when the data breaks it. |
| **MAINTAIN ORDER** | The order of the joined rows: **None**, **Left**, **Right**, **Left then right** or **Right then left**. A new join keeps both inputs' order: **Left then right** for Left, Inner, Full and Cross joins, **Right then left** for a Right join and **Left** for Semi and Anti joins. |

What each **JOIN TYPE** keeps:

- **Left**: every row of the dominant input, with matches from the joining input added.
- **Inner**: only the rows that match.
- **Full**: every row of both inputs.
- **Right**: every row of the joining input, with matches from the dominant input added.
- **Semi**: the rows of the dominant input that have a match. It adds no columns from the joining input.
- **Anti**: the rows of the dominant input with no match. It adds no columns from the joining input.
- **Cross**: every combination of a row of the dominant input with a row of the joining input.

Supported join types are `inner`, `left`, `right`, `full`, `semi`, `anti`, and `cross`.

What the **MAINTAIN ORDER** choices mean:

- **Left then right**: the joined rows follow the dominant input's order, and where one row has several matches, they follow the joining input's order. The same inputs always give the same rows in the same order. A Full join puts the joining input's unmatched rows last, in their own order.
- **Left**: keeps the dominant input's order, but not the order of one row's several matches.
- **None**: leaves the order to Polars, which can change from run to run. Choose it only when nothing after the join depends on row order, for example when a group-and-aggregate follows.

A key box lists columns once the inputs have been previewed, and is a text box before that. A key that is empty, or no longer among the input's columns ("Missing column (…)"), is outlined in red.

For bespoke joins, expression-based keys, or custom post-processing, use a normal [Transform](transform.md) node before or after the Edge Join.

## The COLUMNS tab

The **COLUMNS** tab chooses which of the joined columns the node passes on (see [The node panel](index.md#the-node-panel)).

## Example

To add competitor scores to your policies by `quote_id`:

1. Drag a connection from the `competitor_scores` node onto the connection that leaves `policies`. Haute inserts an Edge Join with `policies` as the **DOMINANT INPUT** and `competitor_scores` as the **JOINING INPUT**.
2. Leave **JOIN TYPE** on **Left**.
3. Under **Same-name keys**, check that **SAME-NAME KEY 1** is `quote_id`.

If the scores table calls the key `id` instead, choose **Paired base/join keys** and set **BASE KEY 1** to `quote_id` and **JOIN KEY 1** to `id`.

!!! note "Keep the join keys"
    Do not remove or rename a join key before this node. When Haute works out which columns a run needs to read, it keeps the join keys as well as the columns that later nodes use.

    Where Haute cannot tell which columns the code in an earlier node uses, the join still gives the right result, but the run may read more columns or need more memory. See [Execution Strategy](../execution-strategy.md) for how to read that result.

??? note "In the pipeline file"
    An Edge Join has no JSON sidecar. Its settings are arguments of the `@pipeline.edge_join` decorator in the pipeline's `.py` file, on a one-line declaration, and its inputs are ordinary `pipeline.connect(...)` calls whose `target_port` gives each input's role. The decorator performs the join when the file runs on its own:

    ```python
    @pipeline.edge_join(how="left", on=["quote_id"], maintain_order="left_right")
    def join_scores(policies, competitor_scores): ...


    pipeline.connect("policies", "join_scores", target_port="base")
    pipeline.connect("competitor_scores", "join_scores", target_port="join")
    ```

    The role handles are important: `base` and `join` tell the parser, executor, preview, and code generator which incoming dataframe has which role. The graph is the source of truth for input roles, so the settings contain only the join itself.

    | Setting in the editor | Stored as |
    |---|---|
    | **DOMINANT INPUT** / **JOINING INPUT** | the `target_port` of each connection: `"base"` or `"join"` |
    | **JOIN TYPE** | `how`: `"inner"`, `"left"`, `"right"`, `"full"`, `"semi"`, `"anti"` or `"cross"` |
    | **SAME-NAME KEY** | `on`: the same-name join keys, for example `["quote_id"]` |
    | **BASE KEY** / **JOIN KEY** | `left_on` / `right_on`, written `left_on` / `right_on` in the decorator |
    | **SUFFIX** | `suffix`, left out at its default `"_right"` |
    | **COALESCE** | `coalesce`: `true` or `false` (absent when not set) |
    | **VALIDATE** | `validate`: `"1:1"`, `"1:m"`, `"m:1"` or `"m:m"` (absent when not set) |
    | **MAINTAIN ORDER** | `maintain_order`, written `maintain_order` in the decorator: `"none"`, `"left"`, `"right"`, `"left_right"` or `"right_left"`. Required: a pipeline file that leaves it out opens for recovery, and **Recover settings** gives the join the order for its type. For a join inside a submodel, select the submodel: its panel lists the join with its own **Recover settings** |
    | **COLUMNS** tab | `selected_columns` |

    In the node's settings, same-name keys look like this:

    ```json
    {
      "how": "left",
      "maintain_order": "left_right",
      "on": ["quote_id"]
    }
    ```

    and paired keys like this:

    ```json
    {
      "how": "left",
      "maintain_order": "left_right",
      "left_on": ["quote_id"],
      "right_on": ["id"]
    }
    ```

    Cross joins do not use keys: `on`, `left_on`, and `right_on` must all be absent. Every other join type requires either a non-empty `on` value or both `left_on` and `right_on` with the same non-zero number of keys. Do not combine `on` with `left_on`/`right_on`.

    Input roles live only on the connections. A `baseInput`, `joinInput`, `base_input` or `join_input` setting or decorator argument is rejected: those removed role fields have no compatibility path.

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `how` | `"inner"` or `"left"` or `"right"` or `"full"` or `"semi"` or `"anti"` or `"cross"` | The join type. |
    | `on` | text or list of text | The key column or columns both inputs share; or use `left_on` and `right_on`. |
    | `left_on` | text or list of text | The key column or columns on the base input. |
    | `right_on` | text or list of text | The key column or columns on the join input, matched in order with `left_on`. |
    | `suffix` | text | The suffix added to a join-input column whose name the base input already has. |
    | `coalesce` | `true` or `false` or `null` | Whether key columns of the same name are merged into one; `null` leaves it to the join type, as Polars does. |
    | `validate` | `"1:1"` or `"1:m"` or `"m:1"` or `"m:m"` or `null` | The cardinality the keys must have, checked when the join runs; `null` checks none. |
    | `maintain_order` | `"none"` or `"left"` or `"right"` or `"left_right"` or `"right_left"` | Which input's row order the result keeps; required, which the engine's join rules check with the values it takes. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:** [Transform](transform.md) for custom table logic and
[Execution Strategy](../execution-strategy.md) for planning diagnostics.
