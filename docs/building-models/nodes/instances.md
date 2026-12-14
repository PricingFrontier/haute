# Reusing a node

You have a node that does exactly what you need  - but you want to apply the same logic to a different input. Instead of duplicating the node (and maintaining two copies), you create an **instance** that reuses the original's configuration with different inputs.

!!! info "When to use"
    - You have the same cleaning or transformation logic applied to multiple datasets (e.g. normalising column names on both policies and claims).
    - You want to score the same model against different data splits (e.g. training vs validation).
    - You want to keep logic in one place so a change to the original automatically updates every instance.

Making an instance of a node gives you two blocks on the canvas:

- The **owner** takes the place of your node. It is a one-node [submodel](submodel.md) with your node inside it, and it is where you edit the node.
- The **instance** runs the same node on other data. Connect different data to its public inputs, one for each input your node read, to run the same logic on different rows.

What the two share (the node and its settings) is called the definition. Editing the definition through the owner updates every instance. The Submodel page explains these words under [Terms](submodel.md#terms).

## Creating an instance

In the parent pipeline, select one node and click **Instance** in the toolbar. Haute wraps the node in a one-node submodel and places an unconnected instance beside it. The action takes one Undo and writes files only when you click **Save**. [Which node types support instances?](#which-node-types-support-instances) lists the nodes this works on.

After the action, the pieces are named like this:

| Piece | Its name |
|---|---|
| The owner | The original node's name. It also keeps the node's position, connections and output name. |
| The node inside the owner | `<name>_node`, with a numeric suffix if needed. Any config file follows that inner name. |
| The definition and its module, the file `modules/<name>.py` | The original name, suffixed when another definition or module already uses it. |
| The instance | Normally `<name>_2`. |

Connect the instance to the data you want to process. Each public input keeps the name the original node read. If an input would have the same name as the output, its public name takes a suffix; the code inside still reads its original name. A node that takes no input needs no connections, and a node that passes nothing on (an Explore, Model Training or Optimisation node) has no public output.

For an existing submodel, **Instance** adds another occurrence of its definition. You can also right-click a submodel and choose **Create Instance**. Plain nodes use the toolbar.

## The panel

An instance uses the [Submodel](submodel.md) panel, and is connected, named and previewed like any submodel. See [The panel](submodel.md#the-panel), [Ports](submodel.md#ports) and [Previewing outputs](submodel.md#previewing-outputs).

Two things are particular to an instance:

- It shares its code and configuration with the owner. Double-click the owner to edit them.
- After a preview, its panel can list **MISSING COLUMNS**: the columns its inputs lack compared with the owner's.

## Example

Suppose a Transform named `clean_policies` reads `policies` and you want to apply its logic to `claims_data`:

1. Select `clean_policies` and click **Instance**.
2. Connect `claims_data` to the new `clean_policies_2` occurrence's `policies` input.
3. Click the instance to preview `claims_data` through the shared code.
4. Double-click the owner and edit `clean_policies_node`; the instance's preview uses the changed logic.
5. Save. Haute writes `modules/clean_policies.py` and the public input binding in the pipeline file.

Renaming the instance changes the name its output goes by in the nodes that read it. The owner's output stays `clean_policies`. To dissolve the owner, first delete or dissolve its instances; its plain node returns under the inner name `clean_policies_node`.

## Which node types support instances?

| Node type | Instances? |
|---|---|
| Transform, Load File, Data Input, Constant, Banding, Rating Step, Model Scoring, Edge Join, Expander, Model Training, Explore, Optimisation, Apply Optimisation | Yes. |
| Submodel | Yes; see [Submodel](submodel.md). |
| Data Output | No: two writers to the same destination are refused. Add a separate Data Output with its own destination instead. |
| Quote Input, Workbench Input, Quote Response, Workbench Output, and a submodel that contains one of them | No, because a pipeline holds only one of each. |
| Source Switch | No, because it routes by its own input names. Add another Source Switch instead. |

??? note "In the pipeline file"
    For a wrapped node, the pipeline imports the definition and registers both occurrences:

    ```python
    from modules import clean_policies

    pipeline.submodel(clean_policies.submodel, "clean_policies")
    pipeline.submodel(clean_policies.submodel, "clean_policies_2", instance_of="clean_policies")
    pipeline.connect("claims_data", "clean_policies_2", target_port="policies")
    ```

**See also:**

- [Transform](transform.md)  - the most common node type to create instances of
- [Model Scoring](model-score.md)  - reuse scoring configuration with different data
