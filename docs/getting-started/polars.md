# Polars

Haute uses [Polars](https://pola.rs/) as its data engine. If you've worked with data in SAS, Emblem, Radar or any other pricing platform, Polars fills the same role - it's the thing that holds your data and does the calculations. The difference is that it's open source, extremely fast, and designed for modern hardware.

---

## What Polars actually is

Polars is a dataframe library. A dataframe is a table - rows and columns. When Haute loads your data, transforms it, joins it, filters it, or scores it through a model, Polars is doing that work underneath.

You don't need to write Polars code to use Haute. The visual editor handles that: you build each transformation from steps named in plain English, and Haute turns them into Polars code. When you look at the generated code beside the steps, or at the generated Python file, the expressions you see are Polars expressions. Understanding the basics helps you read what's happening, even if you never write it from scratch.

---

## Why Polars

Polars processes entire columns at once. When you apply a rating factor to a million rows, it doesn't loop through them one at a time. It applies the operation to the whole column in a single pass, using all your CPU cores in parallel.

This is why previewing data at any node in Haute feels instant. It's not a trick of the interface - the engine underneath is genuinely that fast.

Polars is also strict about types. A column of ages is always integers. A column of premiums is always decimals. A text value in a numeric column, a date formatted as a string, a missing value treated as zero - Polars catches these rather than silently allowing them through. In pricing work, where a subtle data error can propagate through an entire rating structure, this strictness is a feature.

---

## Lazy evaluation

When you build a pipeline in Haute, the transforms don't execute immediately. Instead, Polars builds a plan - a description of everything that needs to happen. It then optimises that plan before running it.

If your pipeline selects ten columns but only three are used downstream, Polars drops the other seven before it even reads them. If you filter rows early and join later, Polars pushes that filter as far upstream as possible so it processes less data at every step.

This is called lazy evaluation. You describe what you want; Polars figures out the fastest way to get there.

In practice, this means Haute's batch execution - processing a full dataset end to end - is significantly faster than running each step individually. The engine optimises across the pipeline's nodes rather than treating each node as an isolated calculation, and stores intermediate results only at the few points described under [Memory and large datasets](#memory-and-large-datasets).

This is why batch runs are fast even on large datasets: the engine is doing less work, not more.

---

## Each node's output is its own table

Every transform in the pipeline produces a new table. The input is never changed.

So you can click any node and be confident you're seeing exactly what that node produced, unaffected by anything that happened after it.

In tools where data is modified in place, tracing a calculation backwards means mentally undoing every step. In Haute, each node's output is its own snapshot.

---

## How this connects to what you already know

If you're used to building rating structures in proprietary software, most of the concepts translate directly:

| What you know | What Polars calls it |
|---|---|
| A table | A DataFrame |
| Filtering rows | `.filter()` |
| Adding or changing a column | `.with_columns()` |
| A lookup table | A join (`.join()`) |
| Sorting | `.sort()` |
| Selecting specific columns | `.select()` |
| Grouping and summarising | `.group_by().agg()` |

The syntax is different. The concepts are the same. When you see these expressions in the generated code, this is what they mean.

---

## Memory and large datasets

Polars can process a large file in chunks, so it doesn't need to load everything into memory at once. This is its streaming mode, and Haute's batch execution uses it automatically where it can:

- When it writes to a file format that supports streaming, Haute uses streaming mode.
- When it writes to a database, or to a file format that can only be written in one go, Haute loads the result into memory before writing it.
- At a few points in the pipeline, for example where a node feeds a join or several other nodes, Haute writes the intermediate result to its shared snapshot store and continues from there.

Together, this means you can process datasets that are larger than your machine's available memory.

The number of rows in each chunk is the **Chunk rows** setting in Pipeline settings (500,000 by default). Lower it if a wide dataset runs out of memory.

For preview, Haute caches each node's output based on a fingerprint of your pipeline's structure and configuration. Click between nodes and the data appears instantly - it's already been calculated. Change a node's configuration and the cache refreshes on the next run, but only the work needed for your current view is re-executed.

---

## Steps and code in nodes

Most of the time, you don't write Polars code at all. You build a transformation from **steps** named in plain English, and each step becomes Polars code.

**Where you build steps:**

- in the Transform node;
- on the **TRANSFORM** tab of the Data Input, Load File, Rating Step, Model Scoring and Expander nodes;
- in the **TRANSFORM** pane on an Explore node.

**The steps:** **Filter rows**, **Add column**, **Keep columns**, **Drop columns**, **Rename columns**, **Change types**, **Sort rows**, **Remove duplicates**, **Group and aggregate**, **Join another input**, **Append inputs**, **Fill missing values**, **Limit rows**, **Define variable**, **Pivot to columns** and **Unpivot to rows**. [Transform](../building-models/nodes/transform.md#what-each-step-does) says what each one does.

**Seeing the code.** The **Generated code** panel under the steps shows the code they produce.

**Finding a step.** You can search the **Add step** menu by a step's name or by its Polars method. Typing `with_columns` finds **Formula**, which adds an **Add column** step, and `clip` finds **Clip**.

When no step does what you need, add a **Free code** step and write Python statements that assign their result to `df`, the current table:

```python
df = df.filter(pl.col("vehicle_age") < 20).with_columns(
    (pl.col("base_premium") * pl.col("area_factor")).alias("adjusted_premium")
)
```

A **Free code** step sits among the other steps, so the rest of the node stays as steps. Code always assigns its result to `df`; do not end it with `return`.

For more involved logic, you can write your own Python functions in your project's `rating/utility/` folder and edit them with the toolbar's **Utility** button ([Project Files](../building-models/project-files.md#the-utility-button)).

---

## How rating tables and banding work

Two of the most common operations in pricing - rating table lookups and banding - are handled by dedicated node types. Both use Polars under the hood.

**Rating tables** are lookups. You define a table of factors and values, and Haute joins it to your data on the factor columns. The join is a standard Polars left join: every row in your data gets matched to the corresponding value in the lookup table.

A row that doesn't match never stops the run. What happens to it is the table's **ON MISS** setting (see [Rating Step](../building-models/nodes/rating-step.md#what-happens-on-a-miss)):

- **Leave empty**, a new table's setting, leaves the value empty and logs a warning naming the missing keys.
- **Use default** prices every such row at the table's **DEFAULT** instead.

The lookup table is validated before the join runs. Entries with NaN or infinite values are rejected, because a silent bad value in a rating table can corrupt an entire book of prices.

**Banding** maps numeric, date or categorical values into groups. Both kinds produce a new column with the banded result.

- **Numeric** banding (for age, sum insured or a policy start date) uses breakpoints. Each breakpoint has an upper boundary and a band name. The boundaries are numbers, dates (`YYYY-MM-DD`) or dates and times, one kind per factor. **Generate even bands** fills in evenly spaced breakpoints for you, in calendar steps for a date column. Under the hood, numeric banding builds a chain of conditional expressions, the Polars equivalent of nested IF statements.
- **Categorical** banding (for vehicle type) maps exact values to groups. Under the hood, it uses strict value replacement.

---

## Price tracing

Click a cell in a preview to trace how its value was calculated, step by step. [Price Tracing](../building-models/price-tracing.md) describes the trace panel.

---

## Memory estimation

Before training a model on a large dataset, Haute reads the file's metadata - row count, column count, file size - without loading any data. It uses this to estimate how much memory the full training run will need. The estimate comes from measurements of training jobs of the same model family: a fixed amount for the library and the job, plus an amount for each row.

If the estimate exceeds your machine's available memory:

- Haute trains on as many rows as fit and tells you it did ("Dataset downsampled to ... rows to fit in available RAM"). A smaller row limit you set yourself still wins.
- **A GLM is the exception.** It trains on every row, reading them from disk in chunks, and gives the same model it would have fitted in memory.

When the source sizes cannot be read from metadata, Haute reports the estimate as unavailable rather than guessing.

The estimate works on Windows, macOS, and Linux. If you're training on a GPU, it checks GPU memory as well.
