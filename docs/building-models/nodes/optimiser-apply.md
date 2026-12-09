# Apply Optimisation

You've run the [Optimisation](optimiser.md) node and saved the results. The Apply Optimisation node applies those results to fresh data: the per-quote optimisation parameters (online mode) or the factor tables (ratebook mode).

!!! info "When to use"
    Typically in your production pipeline. The Optimisation node itself is run during development; Apply Optimisation loads the saved results at deployment time.

An online result applies to the node's single input. A ratebook result may have several connected inputs and applies to the one you choose as its **RATEBOOK INPUT**. What the node outputs depends on the mode; see [What it does to the data](#what-it-does-to-the-data).

## The CONFIG tab

The **INPUT** strip at the top names the connected inputs; each **×** removes that connection.

Set **ARTIFACT SOURCE** first. Two fields appear above it, in this order, once they apply:

- **The MLflow destination buttons** (**Databricks**, **MLflow server** or **Local folder**), with **Registered** or **Experiment Run** chosen as the source. They choose where to look. Switching destination clears the selection and says **Selection cleared - run and model identifiers are not portable across destinations.**
- **RATEBOOK INPUT**, once the chosen result is known to be a ratebook: the connected input the factor tables are applied to (**Select input...** until you choose). It is required for a ratebook result, even with one input connected. A choice that is no longer connected shows **Missing input**.

**ARTIFACT SOURCE** chooses where the saved result comes from:

| Source | What it loads |
|---|---|
| **File Path** (the default) | A result saved with the Optimisation node's **Save to file** |
| **Registered** | A version in the MLflow model registry: a result logged with the Optimisation node's **Log to MLflow**, then registered by your promotion process |
| **Experiment Run** | A result logged to a specific MLflow run with the Optimisation node's **Log to MLflow** |

Every source works in your production pipeline, because a deployment carries the result itself:

- A **File Path** result is copied from the project when the deployment is built.
- With **Registered** or **Experiment Run**, a deployment downloads the result when it is built and carries it: the deployed app never reads MLflow.

With **File Path**:

| Field | What it does |
|---|---|
| **ARTIFACT PATH** | The saved optimiser result, a JSON file (placeholder `artifacts/optimiser_v1.json`). The Optimisation node's **Use in Apply node** fills it in for you. |

With **Registered** or **Experiment Run**:

| Field | What it does |
|---|---|
| **MODEL NAME** | Registered: the registered model (**Select a model...** until you choose). |
| **VERSION** | Registered: **latest** (the default), an alias such as **@champion → v3** (the node applies whichever version the alias targets), or a version. |
| **EXPERIMENT** | Experiment Run: the MLflow experiment to browse. |
| **RUN** | Experiment Run: the run, listed with its mode (for example `[ratebook]`) and total objective. |
| **RUN ID** | Experiment Run: the chosen run's ID. You can also paste one here. |

Then, for every source:

| Field | What it does |
|---|---|
| **VERSION COLUMN** | The column added to the output for monitoring and version tracking. Defaults to `__optimiser_version__`. |
| **OPTIMISED VALUE COLUMN** | The column holding the selected optimiser value: the chosen scenario value (online) or the combined factor (ratebook). A new node sets it to `optimised_value`. If you clear it, the column is named `optimal_scenario_value` (online) or `optimised_factor` (ratebook). |

At the foot of the tab, once a **File Path** result loads, a **LOADED ARTIFACT** summary shows its **Mode**, **Version**, **Created** date and **Objective**, with its **LAMBDAS** (online) or its **FACTOR TABLES** and their level counts (ratebook). A file that cannot be read shows **Could not load artifact file**.

## The COLUMNS tab

The **COLUMNS** tab chooses which output columns the node passes on; see [Working with any node](index.md#working-with-any-node).

## What it does to the data

In **online mode**, the node chooses each quote's scenario and outputs one row per quote. It does not keep the input columns; the output has a fixed set of columns:

- `quote_id`
- `optimal_step`: the chosen scenario index
- the chosen scenario value (for example a price multiplier), named by **OPTIMISED VALUE COLUMN**
- `optimal_objective`
- `optimal_<constraint>` for each constraint
- the **VERSION COLUMN**, when the saved result records a version

Join it back to your other data downstream if you need their columns.

In **ratebook mode**, the node applies the optimised factor tables. The output keeps every input column and adds:

- a `<table>_optimised_factor` column for each factor table
- the combined factor, the product of those columns, named by **OPTIMISED VALUE COLUMN**
- the **VERSION COLUMN**, when the saved result records a version

A level the tables have never seen rates `1.0`.

### The combined factor collar

The optimiser scored every quote at a scenario value inside the range of its scenario grid: when a quote's factor product fell outside that range, the solve priced it at the nearest end. The saved ratebook records that range as `combined_factor_bounds`, for example `{"min": 0.9, "max": 1.1}`, and the node clips the combined factor column to it. So a quote whose factors multiply to `1.2` deploys at `1.1`, the value the optimiser evaluated for it. The individual `<table>_optimised_factor` columns are not clipped.

If you take the factor tables into another rating engine, apply the same collar there. You download the tables with **Download factor tables (CSV)**, in the **PUBLISH** section of the Optimisation node's **EXPORT** pane; the CSV and the **PUBLISH** section both state the collar. A ratebook result without `combined_factor_bounds` is rejected when it is applied.

## Example

Applying the latest registered optimisation result in production:

1. Connect the scored data to an Apply Optimisation node.
2. Under **ARTIFACT SOURCE**, choose **Registered**, then choose `motor_pricing_optimiser` in **MODEL NAME** and leave **VERSION** on **latest**.
3. If the result is a ratebook, choose the input to rate in **RATEBOOK INPUT**.

The node loads the latest version of `motor_pricing_optimiser` from the registry and applies it to the incoming data.

??? note "In the pipeline file"
    The node's settings are stored in a JSON sidecar, `config/apply_optimisation/<node name>.json`, which the pipeline's `.py` file names in the node's decorator: `@pipeline.optimiser_apply(config="config/apply_optimisation/<node name>.json")`.

    | Setting in the editor | Stored as |
    |---|---|
    | **ARTIFACT SOURCE** | `source_type`: `"file"`, `"registered"` or `"run"` |
    | **ARTIFACT PATH** | `artifact_path`: required when `source_type` is `"file"` |
    | MLflow destination | `mlflow_destination`: `"databricks"` or `"server"`; absent for the local folder |
    | **MODEL NAME** | `registered_model`: required when `source_type` is `"registered"` |
    | **VERSION** | `version` (a version or `"latest"`), or `alias` for an alias such as `"champion"`; one of the two when `source_type` is `"registered"` |
    | **EXPERIMENT** | `experiment_id` (and `experiment_name`, the name the panel shows); required when `source_type` is `"run"` |
    | **RUN**, **RUN ID** | `run_id` (and `run_name`, the name the panel shows); required when `source_type` is `"run"` |
    | **RATEBOOK INPUT** | `ratebook_input`: the exact input name of the connected edge. **Required** for ratebook results, even with one connected input; ignored for online results. |
    | **VERSION COLUMN** | `version_column` (defaults to `"__optimiser_version__"`) |
    | **OPTIMISED VALUE COLUMN** | `optimised_value_column` |
    | **COLUMNS** tab | `selected_columns` |

    `optimiser_mode` (`"online"` or `"ratebook"`) has no editor control: the editor copies it from the chosen result so the pipeline file can wire up the ratebook input without reading the result.

    The example above is stored as:

    ```json
    {
      "source_type": "registered",
      "registered_model": "motor_pricing_optimiser",
      "version": "latest"
    }
    ```

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `source_type` | `""` or `"file"` or `"run"` or `"registered"` | Where the optimiser result comes from; empty or absent when none is chosen yet. |
    | `artifact_path` | text | For a file source, the saved optimiser result; for an MLflow source, its path in the run's artifacts. |
    | `version_column` | text | The column the applied result's version is written to. |
    | `optimised_value_column` | text | The column the chosen scenario value is written to. |
    | `optimiser_mode` | `""` or `"online"` or `"ratebook"` | The mode of the applied result, when known. |
    | `ratebook_input` | text | For a ratebook result, the connected input it is applied to, by its input name. |
    | `registered_model` | text | For a registered source, the registered model's name. |
    | `version` | text | For a registered source, the version applied, or `latest`; absent when `alias` is set. |
    | `alias` | text | For a registered source, the alias whose version is applied; excludes `version`. |
    | `experiment_id` | text | For a run source, the MLflow experiment's id. |
    | `experiment_name` | text | For a run source, the experiment's name, shown when the panel reopens. |
    | `run_id` | text | For a run source, the MLflow run holding the result. |
    | `run_name` | text | For a run source, the run's name, shown when the panel reopens. |
    | `mlflow_destination` | `""` or `"databricks"` or `"server"` | The MLflow server or Databricks workspace an MLflow source is read from; empty or absent is the local folder. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Optimisation](optimiser.md)  - run optimisation during development
- [Expander](scenario-expander.md)  - generate scenario combinations for optimisation
