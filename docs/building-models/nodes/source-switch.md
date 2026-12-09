# Source Switch

You want your pipeline to use live API data in production but a batch file during development. The Source Switch lets you wire up both paths and toggle between them.

!!! info "When to use"
    Use this when your pipeline has to read different data depending on where it runs. You won't need this for your first pipeline.

A **source** is a named mode of the pipeline, such as `live` or `batch`. The Source Switch takes one input per source you want to support, and outputs whichever input is mapped to the active source. The switch does not make its inputs' columns match, so give every input the columns the nodes after the switch read. Those nodes then work whichever source is active.

A pipeline can have several Source Switches, for example one for policies and one for claims. Every Source Switch follows the same active source, so switching the source in the toolbar switches them all. The panel has two tabs: **CONFIG** and **COLUMNS**.

## Choosing the active source

The active source is chosen for the whole pipeline in the toolbar's source dropdown (the first button in the toolbar), not in the node. Only `live` exists at first:

- **Add source**, at the foot of the dropdown, asks for a name (such as `batch`); press **Enter** to create it and make it active. A name that clashes with an existing source is refused with "Matches existing source" and that source's name.
- **Remove "batch"** (named after the active source) deletes the active source. The `live` source cannot be removed.

## The CONFIG tab

A banner reads "Routes inputs based on the active source". Below it:

| Field | What it does |
|---|---|
| **ACTIVE SOURCE** | Shows the active source, read-only ("Change the active source in the toolbar dropdown"). |
| **INPUT → SOURCE MAPPING (N)** | One row per connected input, with a list of the pipeline's sources. Choose the source each input serves; `-` means the input serves no source. The row mapped to the active source is highlighted and marked **active**. |

!!! note "At deployment"
    The deployed pipeline runs with the `live` source active, so every Source Switch must map one input to the source named exactly `live`.

## The COLUMNS tab

The **COLUMNS** tab chooses which columns the node passes on (see [Working with any node](index.md#working-with-any-node)).

## Example

1. Connect your Quote Input's `quotes` table and a Data Input called `batch_data` to a Source Switch.
2. In the toolbar's source dropdown, click **Add source** and create `batch`.
3. In the Source Switch's **INPUT → SOURCE MAPPING**, set `quotes` to `live` and `batch_data` to `batch`.

When the active source is `live`, the node outputs data from the `quotes` input. When you switch the toolbar to `batch`, it outputs data from the `batch_data` input.

!!! warning "Unmatched source"
    If the active source doesn't match any input mapping, the Source Switch node itself fails with an error naming the missing source, such as `Live switch 'switch' has no input for scenario 'batch'`. (The message calls the node a "Live switch" and the source a "scenario".)

    The exception is a Source Switch with no input mapped at all, whether new or with every input set back to `-`: it passes through its first input.

!!! note "Writing outputs and optimising"
    A Data Output write and an optimiser solve never run on `live`. Which source they run on depends on the toolbar's source:

    | The toolbar's source | The write or solve runs on |
    |---|---|
    | Not `live` | The toolbar's source. |
    | `live`, and the Source Switches map one other source | That other source. |
    | `live`, and the Source Switches map no other source | `batch`. |
    | `live`, and the Source Switches map several other sources | Nothing. It is refused with a message naming them: choose one of them in the toolbar and run again. |

??? note "In the pipeline file"
    The node's settings are stored in a JSON sidecar, `config/source_switch/<node name>.json`, which the node's decorator in the pipeline's `.py` file names: `@pipeline.live_switch(config="config/source_switch/<node name>.json")`. The pipeline's sources themselves are not part of the node.

    | Setting in the editor | Stored as |
    |---|---|
    | **INPUT → SOURCE MAPPING** | `input_scenario_map`: each input's name and the source it serves, e.g. `{"quotes": "live", "batch_data": "batch"}`; an input set to `-` is left out |
    | **COLUMNS** tab | `selected_columns` |

    With no editor control: `inputs`, the names of the connected inputs, which Haute records from the canvas.

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `input_scenario_map` | map of text to text | For each connected input, the source that routes to it, such as `live` or `batch`. |
    | `inputs` | list of text | The connected inputs, in the order of the function's parameters (recorded by the parse). |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Quote Input](quote-input.md)  - the live entry point
- [Data Input](data-input.md)  - for batch data
