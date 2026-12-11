# Optimisation

You've generated candidate prices with the Expander. Now you want to find the best price for each quote  - or the best set of rating factors  - subject to portfolio-level constraints like premium floors or claims caps.

**Online mode** optimises per-record using a Lagrangian solver  - a mathematical method that balances your objective against constraint penalties. You provide a grid of candidate prices (from an [Expander](scenario-expander.md)) and the optimiser selects the best price per quote while respecting portfolio-level constraints.

**Ratebook mode** optimises factor tables using coordinate descent  - an iterative method that adjusts one factor at a time while holding the others fixed. Instead of per-quote prices, it finds the best set of rating factors that satisfy your constraints. The candidate values for each factor come from the scenario values in the scored grid (see [Expander](scenario-expander.md)); there are no separate candidate settings.

Connect the scored, scenario-expanded data to the node. In ratebook mode, also connect the [Banding](banding.md) node that defines the rating factors; you can connect another input to take validation factors from (columns to break the result down by). The node has no output.

!!! warning "The node saves nothing by itself"
    This node does not pass data to downstream nodes, and it saves nothing automatically. To use a result:

    1. Run a solve and wait for it to finish.
    2. Publish the result from the **EXPORT** pane: **Save to file** writes it to a JSON file, and **Log to MLflow** logs it to an MLflow experiment. On a frontier, the point you select is what gets published.
    3. Load the published result in an [Apply Optimisation](optimiser-apply.md) node, which is how your production pipeline applies it. After a save, **Use in Apply node** points a chosen Apply Optimisation node at the saved file. A result logged to MLflow is chosen in the Apply Optimisation node's own panel.

The node's settings are split across five panes, **DATA**, **FACTORS**, **CONSTRAINTS**, **SOLVE** and **EXPORT**, described below in that order. A pane whose settings stop the solve shows a warning mark on its tab, and the **SOLVE** tab shows a running indicator during a solve. The node has no **COLUMNS** tab.

## The DATA pane

| Field | What it does |
|---|---|
| **MODE** | **Online** (the default) optimises a price per quote; **Ratebook** optimises factor tables. |
| **OBJECTIVES & CONSTRAINTS** | The connected input carrying the scored, scenario-expanded data. With one input connected it is used as it is; with several, choose one (**Select the Objectives & Constraints input to enable solving.** until you do). A choice that is no longer connected shows **The configured Objectives & Constraints input is not connected.** |
| **Column to maximise** | Under **OBJECTIVE**: the column the optimiser maximises, for example `predicted_income`. The solve is blocked until it is chosen. |
| **Row ID** | Under **COLUMN MAPPINGS**: the column identifying each quote. Defaults to `quote_id`. |
| **Scenario Index** | The column with the scenario step index, created by the [Expander](scenario-expander.md). Defaults to `scenario_index`. |
| **Scenario Value** | The column with the scenario value, created by the Expander. Defaults to `scenario_value`. |

If a mapped column is not in the input, the **SOLVE** pane names it (for example **Row ID uses "quote_id", which the input does not have.**).

The rows must reach the optimiser in the order the [Expander](scenario-expander.md) writes them: each quote's scenario rows together, one quote after another, in **Scenario Index** order.

A step between the Expander and the optimiser can mix quotes' rows if it leaves row order to Polars, such as an [Edge Join](edge-join.md) with **MAINTAIN ORDER** set to **None**. The solve then stops with a message naming the **Row ID** and **Scenario Index** columns and the first quote out of place.

Every quote must have the same scenario values, rising with the **Scenario Index**. The solve stops when they do not:

- **Values that fall or stay the same**, which an Expander whose **Min** is not below its **Max** gives. The message names the **Scenario Value** column, the first step that does not rise and its value.
- **A quote whose values differ from the first quote's.** The message names that quote, the step and both values.

## The FACTORS pane

In **Ratebook** mode the pane opens with **RATING FACTOR SOURCE**: the connected [Banding](banding.md) input that supplies the rating-factor levels. Choosing it ticks every factor it defines for optimisation. With no Banding node connected the pane says **No Banding nodes found. Add a Banding node to define rating factors.**; a Banding output with no valid levels is named, asking you to add labelled rules before selecting it.

**FACTORS** then starts with **Validation input**. Validation factors are columns the result is broken down by after the solve (see the table below), and **Validation input** chooses the connected input they come from. It defaults to the **OBJECTIVES & CONSTRAINTS** input. If you choose another input, it must contain the **Row ID** column. A ticked validation factor that is not a column of the chosen input shows a warning with **Remove**.

Below it the pane lists the columns you can use, with **Search factors** to narrow the list:

| Column | What it does |
|---|---|
| **Ratebook** | Tick a factor to optimise its table. Only the **RATING FACTOR SOURCE**'s factors can be ticked, and only in **Ratebook** mode. Ratebook mode needs at least one. |
| **Validation** | Tick up to 12 columns (for example a region or channel) to break the result down by segment after the solve. The solver never sees them. Each must hold one value per quote. |

## The CONSTRAINTS pane

**CONSTRAINTS** lists the constraints, each a bound on the total of one column across the portfolio. **Add** adds one on the first free column, starting at **at least** 0. With no constraints the pane says **No constraints: the optimiser maximises the objective alone. Add one to bound a column's total.**

Each constraint has:

| Field | What it does |
|---|---|
| Column | The column whose portfolio total is bounded. The list leaves out the objective and columns that already have a constraint. The **×** removes the constraint. |
| **at least** / **at most** | Whether the total must stay at or above the bound, or at or below it, as an absolute total. |
| **at least % of baseline** / **at most % of baseline** | The same, as a percentage of the column's baseline total (the portfolio priced at the scenario nearest 1.0): at least 95 keeps the total at 95% of where it is today or above. Switching between an absolute and a percentage bound starts the value afresh: at 100% for a percentage bound, at 0 for an absolute one. |
| **Fixed** / **Sweep** | **Fixed** (the default) holds the bound at the value you type. **Sweep** turns the constraint into a frontier axis (see [Efficient frontier](#efficient-frontier)). |
| Value | The bound: an absolute portfolio total, or a percentage for a % of baseline bound. Clearing it keeps the stored value, so a bound is never relaxed to 0 by accident. |
| **from** / **to** | For a swept constraint: the range of totals (or percentages) to sweep (**Required** until set). The minimum must be below the maximum. |
| **Auto range** | For a swept constraint: runs the pipeline and fills a viable range from the data. Click again (**Restart auto range**) to start over. Saving the pipeline meanwhile does not stop it. It fills absolute totals, so a % of baseline constraint's range is typed instead. |

Above the list, **Result:** says what the solve will produce: **single point**, or a frontier over the swept constraints with its number of solves.

### Efficient frontier

The efficient frontier shows the best achievable trade-off between your objective and your constraints.

- Switch a constraint to **Sweep** to see how the optimum changes as its absolute portfolio total bound is tightened or relaxed. Constraints you do not sweep stay at their bound at every frontier point.
- With nothing swept, the optimiser solves a single point.
- While a constraint is swept, the **FRONTIER** section shows **Points per swept constraint** (15 to start, at least 2).
- A frontier runs that many solves for each swept constraint, multiplied together. A frontier of more than 10,000 solves is refused: use fewer points or sweep fewer constraints.
- Frontier is available in both online and ratebook modes. Ratebook frontiers can be significantly more expensive because each frontier point may require another factor-table optimisation.

## The SOLVE pane

The pane opens with **SOLVER SETTINGS**:

| Field | What it does |
|---|---|
| **Max iterations** | Maximum solver iterations. Defaults to 50. It is not used by an **Online** solve with one constraint, which searches directly for that constraint's λ (its multiplier), as a frontier point does. |
| **Tolerance** | How close to optimal the solution needs to be before stopping. Smaller values give more precise results but take longer. Defaults to `1e-6`. |
| **CD iterations** | Ratebook mode: maximum coordinate descent iterations. Defaults to 10. |
| **CD tolerance** | Ratebook mode: coordinate descent convergence tolerance. Defaults to `1e-3`. |

The solver reads the scored scenarios in batches. The batch size is **Chunk rows** from [Pipeline settings](../pipeline-settings.md), raised for the solve when needed so that a batch holds at least one whole quote.

Below the settings:

- **Config changed since last solve** appears when you change a setting after a solve, with **Re-run** to solve again.
- Once the input can be counted, the pane shows its size: **Quotes**, **Scenarios / quote** and **Total rows**.
- **Estimated solve memory** is shown against the memory a solve started now would be given. The figure is an estimate from the input's size. A warning icon marks it when it is more than the machine can give. **Optimise** still runs: the solve stops only if it really runs out.
- The pane warns when each quote has one scenario (**Each quote has one scenario, so the optimiser has nothing to choose between. Check the Scenario Index mapping.**) or when quotes have different numbers of scenarios.
- **Optimise** runs the solve (Ctrl+Enter from anywhere in the node's panel does the same). If anything blocks the solve, the button is disabled and a **Complete before optimising** list names each problem with a **Go to …** link to the pane that fixes it.
- While the solve runs, the pane shows its progress and a **Stop** button.
- A finished solve reports **Converged** (or **Did not converge**) with the iterations, the number of quotes and the number of steps.
- A solve that did not converge also shows **Solver did not converge** with the reason:
    - For an **Online** solve with one constraint: a bound beyond what the scenario grid allows. Only a wider scenario range or a looser bound helps.
    - Otherwise: its iterations used up. More iterations or a looser tolerance may help.
- A solve can converge and still end short of a bound, a ratebook solve above all. It then adds **1 bound breached** (or **2 bounds breached**, and so on) to that line, with a warning naming each constraint, what the solve achieved and how far it is from the bound, for example **volume 1,835.1 is 1.78% under its minimum of 1,868.27.**
- A failed solve shows **Optimisation failed** and the reason.

## The EXPORT pane

**PUBLISH** acts on the node's last finished solve. Before there is one it says **Nothing to publish yet. Run the optimiser from the Solve pane; its result can then be saved for an Apply Optimisation node or logged to MLflow.**

| Field | What it does |
|---|---|
| **Result to publish** | **Solved result**, or on a frontier one of the **Frontier point N (objective …)** entries. It follows the point selected in the results panel, and changing it here selects that point there too. |
| **File path** | Where **Save to file** writes the result, relative to the project folder. Leave it blank to use the suggested `optimiser_<node name>_<node id>.json` shown in the box. A filename without a folder saves in the pipeline folder's `files/models/`, where Commit versions it ([Project Files](../project-files.md)). |
| **Version label** | The version recorded in the saved file, which an Apply Optimisation node can add to its output. Blank (**Automatic**) uses the node name and the time of the save. |

- **Save to file** writes the result as a JSON file. If the file already exists, the pane asks before replacing it (**Replace existing file** or **Cancel**). After a save, the pane shows where it went, with a list of the pipeline's Apply Optimisation nodes (**Choose an Apply Optimisation node...**) and **Use in Apply node**, which points that node at the saved file.
- **Log to MLflow** logs the result to the experiment set under **MLFLOW LOGGING**, and shows the run with **Open run** (or **Open in Databricks**). If the chosen destination is unavailable the pane says why with **Configure MLflow**; a connection or credentials failure offers **Test connection in MLflow settings**.
- **Download factor tables (CSV)** (ratebook results) downloads the factor tables. For a frontier point, click **Load factor tables for CSV** first.
- When the configuration has changed since the solve, the pane warns **The configuration has changed since this result was solved. Publishing records it as outdated.**, and the buttons read **Save outdated result** and **Log outdated result**.

A ratebook result also states its **Combined factor collar**: the range of factor products the optimiser scored. It scored nothing outside that range, so:

- The Apply Optimisation node clips each quote's product of factors to the collar.
- Apply the same collar in any other rating engine that uses the factors.

The CSV repeats the collar on every row (see [The combined factor collar](optimiser-apply.md#the-combined-factor-collar)). A ratebook result without a collar cannot be published and asks you to re-run the solve.

**MLFLOW LOGGING**

| Field | What it does |
|---|---|
| MLflow destination | **Databricks**, **MLflow server** or **Local folder** (the default, the project's local MLflow folder). A remote that is not configured is greyed out, and clicking it opens MLflow settings instead. |
| **Experiment path** | The MLflow experiment the result is logged into. On Databricks it is a workspace folder path; on an MLflow server or local folder it is a plain name. Leave it blank to use the default shown in the box: the node's name, or `/Shared/haute/<node name>` on Databricks. |

## Reading the result

A finished solve opens in a results panel under the canvas. Its header shows whether the solve converged, how many bounds it breached when it breached any, its iterations and its number of quotes; a breach also shows as a warning under the header. Every figure is an expected value from the scoring models on the solve's quotes, not an observed outcome. The views:

- **Frontier** (when a frontier was computed): each point is a solve at a different constraint target, the highest expected objective found at that level.
    - **Markers.** The line joins feasible points (converged, with every bound met). A hollow point did not converge, and a cross converged but breaches a bound. The ringed marker (**As solved** in the legend) is the node's own solve: every fixed constraint at its bound and each swept constraint at its **from** value. It is the **Solved result** of the **EXPORT** pane. Points that land on the same spot share one marker, which shows the selected point when it is one of them.
    - **Points table.** The table beside the chart lists each point's bound, achieved total, objective and status.
    - **Selecting a point**, in the chart or the table, makes it what the **EXPORT** pane publishes, and the summary under the chart describes it. The arrows in the panel header step to the previous or next point.
    - **More than one swept constraint.** **X axis:** chooses the constraint to plot against and **Holding … at** chooses the values the others are held at (a % of baseline constraint's as percentages).
- **Summary** (under the frontier chart, or a view of its own when nothing was swept):
    - The objective and, per constraint, the bound the result was solved at, the achieved total, the slack, whether the bound is met, and λ, the constraint's multiplier. An **at least** constraint (absolute or % of baseline) enters each quote's choice as +λ × its column, and an **at most** constraint as −λ × its column.
    - In ratebook mode, **Clamp rate** describes the search, not the result. The solver fits one factor at a time and, for each quote, tries every candidate value of that factor. Each trial gives the quote a product of factors. A product strictly outside the scenario range is scored at the nearest end of the range, and the clamp rate is the share of trials where that happened, averaged over every factor on every coordinate-descent pass. For example, 8 quotes and 3 candidate values make 24 trials for one factor on one pass; if 16 of them give a product outside the range, that factor's share on that pass is 67%. A high rate means the search often tried factor combinations the scenario range does not cover. It is not the share of quotes that finish at the edge of the range.
    - For the solved result, with no frontier point selected, it also shows the shares of quotes adjusted up, down and to the edge of the range, with a link to **Adjustments**.
    - A ratebook result adds a **MECHANICAL PRICE EFFECT** chart: a dot for each level of the factors whose rates move most (the top 8, or **All**), placed by the effect of its rate on a log scale and coloured by the level's value.
- **Rates** (ratebook): the rate chosen for each factor level. A quote's combined factor is the product of its levels' rates, collared to the scenario range the solve scored.
- **Adjustments**: how many quotes (or how much weight) sit at each scenario value of the grid, against 1.0, the base price with no adjustment.
- **Segments**: the mean chosen scenario value for each level of a validation or rating factor, with the shares adjusted up, down and at the edge of the range.
- **Quotes**: the scenario value chosen for each quote, with its expected objective and constraint values.
- **Convergence**: how the objective, each constraint total and each λ settled over the solve's iterations (a ratebook solve's coordinate-descent passes). A solve with one constraint, and a frontier point found by bisection, shows each λ probed within its bracket. With a frontier point selected, it shows that point's own solve.
- **Curves**, **Statistics**: the optimiser's input from the node's preview, per quote across its scenarios and per scenario across quotes. On these views the header describes the sampled input instead of the solve. Values a solve would refuse are handled like this:
    - A previewed row without a quote ID, scenario index or scenario value is left out of both views.
    - An objective or constraint value that is null, NaN or infinite is left out of its own series.
    - A line above the curves and the statistics counts those cells per column, in the same words a solve uses when it refuses them. Fix them upstream before you solve.
    - A value that is not a number at all (text in a numeric column) is shown in place of the curves and the statistics.

When the node's settings have changed since the solve, the results panel says so and offers **Re-run**.

## Example

Maximise income while keeping premium at or above 1,000,000 and claims at or below 650,000:

1. Connect the scored, scenario-expanded data to an Optimisation node.
2. In the **DATA** pane, leave **MODE** on **Online** and set **Column to maximise** to `predicted_income`.
3. In the **CONSTRAINTS** pane, click **Add**, choose `premium`, leave **at least** and type `1000000`. Click **Add** again, choose `claims`, pick **at most** and type `650000`.
4. In the **SOLVE** pane, click **Optimise**.

To see the trade-off instead, switch `claims` to **Sweep**, fill in **from** and **to** (or click **Auto range**), and optimise again: the result opens on the **Frontier** view.

??? note "In the pipeline file"
    The node's settings are stored in a JSON sidecar, `config/optimisation/<node name>.json`, which the pipeline's `.py` file names in the node's decorator: `@pipeline.optimiser(config="config/optimisation/<node name>.json")`.

    | Setting in the editor | Stored as |
    |---|---|
    | **MODE** | `mode`: `"online"` or `"ratebook"` |
    | **OBJECTIVES & CONSTRAINTS** | `data_input`: the exact input name of the connected edge. **Required** when more than one input is connected; a sole connected input is used as it is. |
    | **Column to maximise** | `objective` |
    | **Row ID** | `quote_id` |
    | **Scenario Index** | `scenario_index` |
    | **Scenario Value** | `scenario_value` |
    | **RATING FACTOR SOURCE** | `banding_source`: the exact input name of the connected Banding edge. **Required** in ratebook mode. |
    | **Ratebook** tick boxes | `factor_columns`: a list of factor groups, each a one-item list such as `[["driver_age_band"]]` |
    | **Validation input** | `analysis_input`: the exact input name of the connected edge; absent uses `data_input` |
    | **Validation** tick boxes | `analysis_columns`: up to 12 column names |
    | Constraints | `constraints`: a map of column to `{"min": …}` (**at least**), `{"max": …}` (**at most**), or `{"min_pct": …}` / `{"max_pct": …}` (the % of baseline bounds, as a fraction: `0.95` is 95%). May be empty. |
    | **Sweep**, **from**, **to** | `frontier_ranges`: a map of swept constraint to its `min` and `max`, absolute totals for an **at least**/**at most** bound and fractions of the baseline for a % of baseline bound (a 90–110% sweep is `{"min": 0.9, "max": 1.1}`); a frontier is computed when any constraint has one |
    | **Points per swept constraint** | `frontier_steps` (defaults to 15) |
    | **Max iterations** | `max_iter` (defaults to 50) |
    | **Tolerance** | `tolerance` (defaults to `1e-6`) |
    | **CD iterations** | `max_cd_iterations` (defaults to 10) |
    | **CD tolerance** | `cd_tolerance` (defaults to `1e-3`) |
    | **File path** | `result_export_path`; absent uses the suggested path |
    | MLflow destination | `mlflow_destination`: `"databricks"` or `"server"`; absent for the local folder |
    | **Experiment path** | `mlflow_experiment` |

    The **Version label** is not stored. The example above is stored as:

    ```json
    {
      "mode": "online",
      "objective": "predicted_income",
      "constraints": {
        "premium": { "min": 1000000 },
        "claims": { "max": 650000 }
      }
    }
    ```

    and sweeping both constraints adds, in absolute portfolio totals rather than multipliers:

    ```json
    {
      "frontier_ranges": {
        "premium": { "min": 900000, "max": 1200000 },
        "claims": { "min": 450000, "max": 650000 }
      }
    }
    ```

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `mode` | `"online"` or `"ratebook"` | Whether each quote is optimised (`online`) or a factor table is fitted (`ratebook`). |
    | `quote_id` | text | The column identifying each quote. |
    | `scenario_index` | text | The column holding each scenario's grid position. |
    | `scenario_value` | text | The column holding each scenario's value. |
    | `objective` | text | The column the optimiser maximises. |
    | `constraints` | map of text to map of text to number | For each constrained column, its bound: `min`, `max`, `min_pct` or `max_pct`. |
    | `max_iter` | whole number | The most solver iterations. |
    | `tolerance` | number | The solver's convergence tolerance. |
    | `frontier_ranges` | map of text to map of text to number | For each constraint swept by the frontier, its range. |
    | `frontier_steps` | whole number | The number of points on the frontier. |
    | `factor_columns` | list of list of text | For a ratebook, the factor groups the table is fitted over. |
    | `max_cd_iterations` | whole number | For a ratebook, the most coordinate-descent passes. |
    | `cd_tolerance` | number | For a ratebook, the coordinate-descent tolerance. |
    | `data_input` | text | The connected input optimised, by its input name; may be absent with one input. |
    | `banding_source` | text | For a ratebook, the connected input giving the factors' bands. |
    | `analysis_input` | text | The connected input the analysis columns come from; `data_input` when absent. |
    | `analysis_columns` | list of text | Up to 12 columns the result is broken down by; never given to the solver. |
    | `mlflow_experiment` | text | The MLflow experiment a logged result goes to. |
    | `mlflow_destination` | `""` or `"databricks"` or `"server"` | The MLflow server or Databricks workspace a result is logged to; empty or absent is the local folder. |
    | `result_export_path` | text | The Export pane's save path, relative to the project root. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Expander](scenario-expander.md)  - generate candidate prices for the optimiser
- [Apply Optimisation](optimiser-apply.md)  - apply saved results to fresh data at deployment
