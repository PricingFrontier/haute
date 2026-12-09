# Submodel

As your pipeline grows, the canvas gets crowded. Submodels let you collapse a group of nodes into a single block. Double-click to step inside; click the breadcrumb to come back out.

!!! info "When to use"
    Use this when your canvas is getting crowded and you want to group related nodes into a single collapsible block. Also useful for reusing the same logic, within one pipeline or across multiple pipelines (see [Reuse across pipelines](#reuse-across-pipelines)).

This node takes multiple inputs and produces multiple outputs, defined by its ports.

## Terms

This page and [Reusing a node](instances.md) use these words:

- **Definition**: the nodes inside a submodel, together with its ports. It is kept in its own file, `modules/<name>.py`.
- **Occurrence**: a submodel block on the canvas. It runs a definition on its own inputs, and one definition can have several occurrences.
- **Owner**: the occurrence through which you edit the definition. Each definition has one, the block made when the submodel was created.
- **Instance**: any other occurrence of the same definition. It runs the same nodes on its own inputs, and it opens read-only.
- **Port**: a named input or output of the definition, where data passes between the pipeline and the nodes inside. A public input is an input port, and a public output is an output port.
- **Boundary**: the Input and Output nodes shown inside a submodel. They stand for its input ports and its output ports.
- **Frame**: a table of data. Each connection carries one frame, and each output of a submodel is one. A frame has a name, and the node that reads it knows it by that name.

## Creating a submodel

1. Select two or more nodes on the canvas.
2. Click **Submodel** in the toolbar (or press Ctrl+G).
3. In the **Create Submodel** dialog, type a **Submodel name** and click **Create**.

Haute creates the ports from the existing connections. The canvas changes immediately, and **Save** writes the definition file.

Inside a submodel:

- **Save** works, and saves the whole pipeline.
- If the pipeline changes on disk while you are inside, the submodel stays open and shows the change.
- If the submodel was removed, you are returned to the main pipeline.

## Reusing one node

To reuse a single node with different inputs, select it in the parent pipeline and click **Instance**. Haute wraps the node in a one-node submodel and places an instance beside it. [Reusing a node](instances.md) has the steps, how the pieces are named, the node types that support it and an example.

## The panel

A submodel's panel has no tabs. It shows:

- **Submodel** and the number of nodes inside it.
- **FILE**: the definition's file, `modules/<name>.py`.
- **INPUTS**: every public input, with a selector of this occurrence's incoming connections or **not connected**. Choosing a connection moves it to that input. If another connection already feeds the input, that connection is removed. The edit takes one Undo.
- **OUTPUTS**: the definition's public output ports, in the order the node shows them. On the owner, drag an output to move it, or select it and press Alt+Up or Alt+Down. The new order applies to every occurrence, and the first output is the one a preview opens on. Connections stay with their outputs. The move takes one Undo.
- **MISSING COLUMNS**, on an instance after preview: the columns its inputs lack compared with the owner's, listed by public input. Only inputs connected on both occurrences are compared. If an input's schema cannot be resolved, its error appears instead. The section is absent when there are no warnings.

Double-click the node on the canvas to step inside.

On an instance you can still change the **INPUTS** selectors, although the nodes inside it are read-only. The selectors set which incoming connection feeds each public input, and the connection's name does not have to match the input's. These choices belong to that occurrence alone and do not change the shared definition.

## Previewing outputs

Click an owner or instance on the canvas to preview its first output, the first in its panel's **OUTPUTS** list. The preview uses that occurrence's inputs and shows the output's name. When the occurrence has several outputs, choose another from the list of outputs in the preview's header. When two outputs come from the same node inside the submodel, because that node produces several tables, each output shows the rows of its own table.

**Refresh** re-runs the output currently shown. Each output keeps its own cached preview and shows its own errors. Click a cell to trace its value in the output shown. A submodel with no public outputs has no preview. The Input and Output boundary nodes inside a submodel do not offer Refresh.

`haute run` reports the columns of each expanded internal node it runs. Missing-column warnings appear in the instance's panel; the CLI does not print them or add a separate result row for the occurrence.

## Ports

Input ports define what data flows into the submodel from the parent pipeline. The frame from each output goes by a name that depends on the occurrence:

| Occurrence | What its output frame is called |
|---|---|
| The owner | Each output's public port name. |
| An instance of a definition with one output | The instance's name, such as `rating_ie`. |
| An instance of a definition with several outputs | `<instance>_<port>` for each, such as `rating_ie_premium`. |

An output counts even when nothing is connected to it. The submodel's block on the canvas labels each output with this name, which is the name the nodes that read the output use.

Renaming an instance, adding a second output or removing all but one changes what its outputs are called. Haute updates the input names of the nodes that read them, including Quote Response mappings, in the same undoable edit. Code in those nodes keeps the input names it was written with. A rename that would give one of those nodes two inputs with the same name is refused.

You can add and remove ports afterwards, on the owner:

- **To add an input port**, drop a new connection on the collapsed submodel's single `inputs` socket.
- **To add an output port**, wire a node to the Output boundary inside the submodel.
- **To remove an input**, select the Input boundary inside the submodel. Its panel lists the **INPUTS**, and each input's **×** removes that public input, with its internal routes and every occurrence's connection.

An instance opens as a read-only view of the shared definition, and it can only use the ports the definition already has. Edit the definition through the owner.

Drop a connection on an instance's `inputs` socket to connect it to one of the definition's public inputs. An instance never creates a new public input.

| When you drop a connection | What happens |
|---|---|
| A public input has the same name as the incoming frame, and is not connected | The connection feeds that input. |
| A public input has the same name, but is already connected | The drop is refused. |
| No public input has that name, and one input is not connected | The connection feeds that input. |
| No public input has that name, and several are not connected | A picker of those inputs appears at the drop. |
| Every input is connected | The drop is refused. |

## Dissolving a submodel

To ungroup a submodel and expand its nodes back into the parent pipeline, either:

- select the submodel node on its own and click **Dissolve** in the toolbar (the **Submodel** button reads **Dissolve** while a single submodel is selected), or
- right-click the submodel node and choose **Dissolve Submodel**.

The owner cannot be dissolved while instances still reference it: delete or dissolve the instances first.

Dissolving an instance names the nodes that were inside it `<instance>__<child>` and preserves the input names their code reads. Dissolving the owner keeps its nodes' names. A name collision must be resolved before saving.

## Reuse across pipelines

Each submodel's definition lives in its own `modules/<name>.py` file.

- **In the same pipeline**, create another instance of the submodel on the canvas: right-click it and choose **Create Instance**, or select it and click **Instance** in the toolbar. Every instance shares the one definition, so editing the submodel updates them all. See [Reusing a node](instances.md).
- **In another pipeline**, the editor has no control that adds an existing definition. The other pipeline's `.py` file has to be edited by hand, to import the definition's module and register an occurrence of it, and the two pipeline files must be in the same folder. "In the pipeline file", at the foot of this page, shows the two lines.

!!! warning "Shared definitions"
    Because reused submodels share a single definition file, changes made in one pipeline will affect every pipeline that references it.

## Example

Grouping the scoring steps:

1. Select the Model Scoring nodes and the Transform node that combines their predictions.
2. Click **Submodel** in the toolbar, type `model_scoring` as the **Submodel name**, and click **Create**.
3. The nodes collapse into one `model_scoring` block, wired to the rest of the pipeline through its ports. Its panel shows **FILE** `modules/model_scoring.py` and its **INPUTS** and **OUTPUTS**.

??? note "In the pipeline file"
    A submodel has no JSON sidecar. Its definition is a Python module, `modules/<name>.py` beside the pipeline: the submodel's nodes, and a `haute.Submodel(...)` header with its `definition_id` and its `input_ports` and `output_ports`. The pipeline's `.py` file imports the module and registers each occurrence of its definition:

    ```python
    from modules import model_scoring

    pipeline.submodel(model_scoring.submodel, "model_scoring")
    ```

    The first argument is the imported definition, the second the occurrence's name on the canvas. An instance adds `instance_of="<name of the owning occurrence>"`. Because it's an ordinary import, your editor's go-to-definition and type checker follow it, and `python main.py` runs the submodel. Haute writes the import and the registrations when it saves; a submodel registered by its file path, `pipeline.submodel("modules/model_scoring.py", ...)`, is no longer read.

    | Setting in the editor | Stored as |
    |---|---|
    | **Submodel name** | the definition module's name (`modules/<name>.py`, imported as `from modules import <name>`), and the occurrence's first name |
    | Renaming the node | `alias`: the occurrence's name, used in connections and in its instance output names; the second argument of `pipeline.submodel(...)` |
    | **INPUTS**, **OUTPUTS** | the `input_ports` and `output_ports` of the definition file's `haute.Submodel(...)` header |
    | **Create Instance** | `instance_of`: the owning occurrence's name, written as `instance_of="…"` in the instance's `pipeline.submodel(...)` |

    `definitionId`, the definition's stable identity, has no editor control: Haute sets it when
    you create the submodel and writes it as `definition_id` in the definition file.

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `definition_id` | text | The submodel definition this occurrence runs. |
    | `alias` | text | The occurrence's name in the pipeline. |
    | `instance_of` | text | For an instance, the occurrence whose definition it shares. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Pipeline structure](../../building-models/index.md)  - how nodes connect in a pipeline
- [Reusing a node](instances.md)  - reuse a node's logic with different inputs
