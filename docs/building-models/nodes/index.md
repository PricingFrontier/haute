# Node Types

Every step in a Haute pipeline is a node. You connect nodes on the canvas to define how data flows from source to output. Each node type is described on its own page.

!!! tip "First pipeline?"
    If you're building your first pipeline, a common path is: [Quote Input](quote-input.md) or [Data Input](data-input.md) → [Transform](transform.md) (clean your data) → [Banding](banding.md) and [Rating Step](rating-step.md) (build your rating structure) → [Quote Response](output.md). You don't need every node type to get started.

!!! info "How these pages are written"
    Each page walks through the node's panel in the editor: what each tab, field and button is for. A closed **In the pipeline file** section at the end of each page shows how the same settings are stored in the pipeline file, for when you read the generated code or review a change.

---

## Quick reference

### Inputs

Nodes that bring data into your pipeline. They have no upstream connections.

| Node | Use it to |
|---|---|
| [Quote Input](quote-input.md) | Bring in quote data. It is the entry point for live pricing, and reads a preview file during development. |
| [Workbench Input](workbench-input.md) | Price quotes keyed in through the project's workbench. It is the entry point for those quotes, and runs on the workbench's sample while you build. |
| [Data Input](data-input.md) | Read files (parquet, CSV and more), lakehouse, database or Databricks tables, or inline records. |
| [Constant](constant.md) | Store fixed parameters, such as expense loadings or tax rates. For a value every node can read, use a [global constant](constant.md#global-constants). |

### Transforms

| Node | Use it to |
|---|---|
| [Transform](transform.md) | Join, filter, or calculate new columns. This is the general-purpose node. |
| [Edge Join](edge-join.md) | Join another table into an existing connection. It is a compact join node created from canvas connections. |
| [Banding](banding.md) | Convert ages or values into bands: numeric or date values by breakpoints, or categorical values by mapping. |
| [Rating Step](rating-step.md) | Look up rating factors from tables and combine them. |
| [Expander](scenario-expander.md) | Generate a range of candidate values for each row. Use it with [Optimisation](optimiser.md) to optimise prices subject to constraints. |
| [Source Switch](source-switch.md) | Switch between live and batch data sources. |

### Models

| Node | Use it to |
|---|---|
| [Model Training](model-training.md) | Train a new model: CatBoost, XGBoost, LightGBM, t-boost, EBM or GLM. [Training a GLM](training-a-glm.md) covers a GLM's own settings, and [Reading a Training Result](reading-a-training-result.md) the result tabs. |
| [Model Scoring](model-score.md) | Score data with a trained model: one from a training run, the MLflow model registry or a model file in your project. |
| [Load File](external-file.md) | Load a pickle, joblib or JSON file, such as a colleague's model or a lookup, for you to apply in code. This is another way to score data with a trained model. |

### Optimisation

| Node | Use it to |
|---|---|
| [Optimisation](optimiser.md) | Find the best price per quote (or the best factor table) subject to your constraints. Use it with an [Expander](scenario-expander.md). |
| [Apply Optimisation](optimiser-apply.md) | Apply the saved optimisation results to new data at deployment time. |

### Pipeline outputs

| Node | Use it to |
|---|---|
| [Quote Response](output.md) | Choose which columns to return in the API response. |
| [Workbench Output](workbench-output.md) | Fill the output tables the project's workbench defines, one frame per table. |
| [Data Output](data-output.md) | Save results to a file, lakehouse or database table. |

### Analysis

| Node | Use it to |
|---|---|
| [Explore](explore.md) | Profile the data at any step, and build pivot tables and charts, without feeding the pipeline. |

### Organisation

| Node | Use it to |
|---|---|
| [Submodel](submodel.md) | Group nodes into a collapsible, reusable block. |
| [Reusing a node](instances.md) | Reuse a node's logic with different inputs. |

---

## Example: your first pricing pipeline

Below is a simple motor pricing pipeline that takes in quote data, enriches it, applies rating factors, and returns a premium. Each box is a node on the canvas, and the arrows show the direction data flows.

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│ Quote Input   │────▶│   Transform   │────▶│   Banding     │
│ (load quotes) │     │ (vehicle_age) │     │ (driver_age)  │
└──────────────┘     └──────────────┘     └──────────────┘
                                                  │
                                                  ▼
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│Quote Response │◀────│   Transform   │◀────│ Rating Step   │
│ (return cols) │     │ (premium)     │     │ (factors)     │
└──────────────┘     └──────────────┘     └──────────────┘
```

**Step by step:**

1. **[Quote Input](quote-input.md)**  - Loads sample quotes containing `driver_age`, `area`, `vehicle_value`, and `year_of_manufacture`. This is the entry point of the pipeline.

2. **[Transform](transform.md)**  - Calculates `vehicle_age` from `year_of_manufacture` (e.g. current year minus manufacture year). This adds a new column to the table.

3. **[Banding](banding.md)**  - Bands `driver_age` into groups: 18–25, 26–65, and 65+. The output is a new column (`driver_age_band`) that the rating step can look up against.

4. **[Rating Step](rating-step.md)**  - Looks up `area_factor` and `age_factor` from rating tables using `area` and `driver_age_band`, then multiplies them into a `combined_factor`.

5. **[Transform](transform.md)**  - Calculates the final premium: `final_premium = base_rate * combined_factor`. This is a single expression that produces the price.

6. **[Quote Response](output.md)**  - Selects the columns to return from the API: `quote_id`, `final_premium`, `area_factor`, and `age_factor`.

!!! tip "Try it yourself"
    You can recreate this pipeline on the canvas in a few minutes. Start with a Quote Input node, then chain each step by dragging a connection from one node's output to the next node's input.

---

## Working with any node

### Adding and connecting nodes

Drag a node from the **NODES** palette on the left onto the canvas, then drag a connection from one node to the next.

A connection carries the data of the node it comes from (the upstream node). The node it goes to refers to that data by the upstream node's name, with two exceptions:

- Data from a Quote Input table goes by the table's label, and from a Workbench Input table by the table's name with `_input` (`ce_equipment_input`).
- Data from a submodel's owner goes by the output's port name. Data from an instance goes by the instance's name, or `<instance>_<port>` when the submodel has more than one output (see [Ports](submodel.md#ports)).

### The node panel

Click a node to open its panel on the right. Most nodes have tabs along its top:

- **CONFIG** holds the node's own settings, described on its page. On a Transform node this tab is called **TRANSFORM**, because the node's settings are its steps; a Rating Step splits it into **TABLES** and **COMBINED**.
- **TRANSFORM**, on Data Input, Load File, Expander, Rating Step and Model Scoring nodes, adds optional steps that run on the node's result, built the same way as a Transform node's (see [Building the node from steps](transform.md#building-the-node-from-steps)).
- **COLUMNS** lists the node's **OUTPUT COLUMNS**: untick a column to stop the node passing it on. **Filter columns...** finds a column by name, and **All** and **None** tick or clear every box. The list appears once the node has been previewed. Quote Input, Quote Response, Workbench Input, Workbench Output, Model Training, Optimisation, Explore and Submodel nodes have no Columns tab.

Model Training, Optimisation and Explore nodes split their settings into panes instead, described on their pages.

### The preview

Under the canvas, the preview shows the selected node's output.

- **Calculation**, in [Pipeline settings](../pipeline-settings.md) (the **Pipeline** button in the toolbar, under the source dropdown), sets when a preview is calculated. Set to **Automatic**, clicking a node calculates its preview. Set to **Manual**, a node shows its last result until you click **Refresh** (Ctrl+Enter).
- **Preview rows**, also in Pipeline settings, sets how many rows a preview shows, from 1 to 10,000.
- **Search columns...** narrows the columns shown.
- Click a cell to trace how its value was calculated (see [Price tracing](../price-tracing.md)).

### Typing numbers

Every number box, in the editor and in the Workbench, reads what you type the same way, whatever language your browser is set to.

- Write decimals with a point (`1.5`).
- A comma only groups thousands (`1,000`, `1,234.5`), as a space may (`1 000`).
- A currency sign before the number is allowed (`£12,000`).

A box refuses three kinds of entry. It says why under the box, and nothing is saved until you correct it:

- Text that could be two numbers, such as `1,5` (one and a half, or fifteen): "Use a point for decimals."
- Text that is not a number at all.
- A number outside the box's range. The message names the range: "Enter a whole number from 1 to 12."

### Renaming, copying and deleting

Right-click a node for **Rename**, **Duplicate** and **Delete**. A node's name is also the name downstream nodes use for its data, so names are unique: **Rename** refuses a name another node already has, saying why under the name, and **Duplicate** gives the copy the first free name (`quotes copy`, then `quotes copy 2`).

---

## Key terms

A quick glossary for terms you'll see throughout these docs.

| Term | What it means |
|---|---|
| **Pipeline** | A chain of connected steps that transforms data into a price. |
| **Node** | A single step in the pipeline. It might be a data source, a calculation, a model score, or an output. Each node type has its own page in this section. |
| **Canvas** | The visual editor workspace where you drag, drop, and connect nodes to build your pipeline. |
| **Upstream / downstream** | The upstream node of a connection is the node the data comes from. The downstream node is the node the data goes to. |
| **DataFrame / df** | A table of data (rows and columns). In code, `df` is shorthand for this. |
| **Polars** | The data engine Haute uses under the hood. When you see `pl.col("x")` in code, it means "the column called x." Think of it as a formula language for tables. |
| **Parquet** | A file format for tabular data, like CSV but faster and smaller. You don't need to understand the internals  - just know it's a data file. |
| **MLflow** | An open-source platform Haute uses to track model training experiments and store trained models. Think of it as version control for models. |
| **JSON** | A text-based data format. Haute uses it for configuration files and preview data. You won't usually write it by hand  - the UI generates it. |