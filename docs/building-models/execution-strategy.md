# Execution Strategy

Before Haute runs a pipeline, it plans the run. Where that is safe, the plan reads only the
columns that are needed, and puts off the work until a result is asked for
([lazy evaluation](../getting-started/polars.md#lazy-evaluation)). Where a step is expensive
or unsupported, the plan says so rather than quietly changing how your model runs.

## Reading diagnostics

Most runs need no attention, and the editor then shows nothing about the strategy. It shows
a diagnostic for three of the outcomes listed under
[What the strategy means](#what-the-strategy-means):

| Outcome | In a node's preview | In the Explore, Model Training and Optimisation panels |
|---|---|---|
| **Streaming boundary** | A warning icon, **Column projection was limited** | Nothing |
| **Warned** | A warning icon, **Execution ran without a memory estimate** | A warning strip with the same message |
| **Rejected** | The preview stops with an error message. Where the run reports its strategy, an error icon reads **Execution could not use a safe strategy** | The run stops with an error message. Where it reports its strategy, a warning strip reads **Execution strategy rejected** |

- In a preview, the icon sits beside the row and column counts. Click it to read what
  happened, at which node and operator, and the **Suggested action**.
- In the panels, open **Execution strategy technical details** under the message. Read the
  **Blocking node** and **Operator** first, then the **Estimated materialisation cost** and
  the proposed **Remediation**.

For example, an estimate that exceeds headroom (the memory the run is allowed to use)
usually calls for narrowing columns, filtering rows earlier, or changing the workflow the
work runs in.

When a preview warns that column projection was limited, the warning names the
node that stopped Haute narrowing the columns, which is often below the nodes
that read every column, and suggests what to change there. For code Haute cannot
follow, referring to each column by name (for example `pl.col("premium")`) or
moving that step into a node of its own usually clears it.

The technical details are for support and deeper inspection. They include the planning
profile, the reasons and the available estimates, and they are limited in size:
they never hold a whole graph or a whole table. A counter that a backend cannot
provide is reported as unavailable or `null`; it is never presented as zero.

## Words used on this page

- **Projection**: reading only the columns the rest of the pipeline needs.
- **Boundary**: a node where Haute can no longer narrow the columns, or where it has to
  hold a complete result in memory.
- **Global operation**: an operation that needs all the rows before it can produce a
  result, such as a sort or a group-by.
- **Estimate**: Haute's figure for how much memory an operation will need.
- **Headroom**: the memory a run is allowed to use. An operation is **admitted** when its
  estimate fits the headroom.
- **Native memory cap**: a memory limit that the operating system enforces on the worker
  process doing the work.
- **Reserved memory envelope**: the whole of a run's headroom, which is also the size of
  its worker's native memory cap.
- **Workflow**: a kind of run, such as a preview, a Data Output write, training, an
  optimiser run, Explore or a deployment. The technical details call it the **Profile**.
- **Typed diagnostic**: an error that stops the run and names the node, the operator, the
  reason and a remediation.

## What the strategy means

Every run has exactly one of these outcomes:

| Outcome | What it means | Anything to do? |
|---|---|---|
| **Projected** | Haute knows the columns needed downstream and reads only that useful subset where the source supports it. | No. |
| **Schema all-except** | A node needs every column except a known set, as training does when it excludes columns. | No. Review the training exclusions if you want fewer columns read. |
| **Admitted eager** | A preview or a live scoring request that asks for every column runs through a node Haute cannot narrow the columns through. Haute runs it in memory with every column. | Only if the run is slow or short of memory: see [Column contracts and boundaries](#column-contracts-and-boundaries). |
| **Streaming boundary** | Haute can continue processing rows in a bounded stream, but cannot safely narrow the columns through this point, so that part of the pipeline reads every column. | Only if the run is slow or short of memory: see [Column contracts and boundaries](#column-contracts-and-boundaries). |
| **Materialisation boundary** | The operation needs a complete in-memory result. It is admitted when its estimate fits the headroom; see [Global operations](#global-operations) for what happens without an estimate. | No. |
| **Warned** (strategy `full-width-conservative`) | The operation needs a complete in-memory result, but Haute could not estimate it. The run executes inside a worker with a native memory cap, so Haute did not stop. It continued under the run's full reserved memory envelope and reported the missing proof as a warning. The result is correct, but the run may use more memory and time than an estimated plan. | Optional. The remediation says what would let Haute estimate the operation. |
| **Rejected** | Haute will not run the pipeline as it stands in this workflow, because it cannot establish a safe bounded strategy. | Yes. Follow the remediation: narrow the input, or remove the operator it names. |
| **Not planned** | This workflow does not yet use execution planning. It is not evidence that an eager or full-width run is safe. | No. |

## Column contracts and boundaries

A **column contract** is an explicit promise about which columns a node reads
or produces. Contracts let Haute project earlier sources safely. If code does
not provide a contract that Haute can prove, it retains the columns
conservatively rather than guessing.

Common causes of a boundary:

- custom Polars code whose column use cannot be proven;
- a node with several inputs that need different columns (a fan-in);
- joins, including their join keys;
- operations that require all rows before producing a result.

When a boundary is unexpectedly costly, try one of these:

- move simple column selection and filtering upstream;
- declare the columns a custom node needs, as its `contract` in the pipeline file (the
  "In the pipeline file" note on a node's page, such as [Transform](nodes/transform.md),
  lists it);
- move the code Haute cannot follow into a smaller line of nodes of its own.

### Global operations

Global operations (group-by, sort, unique, join, join_asof, top_k, bottom_k,
reverse, explode, and window expressions) are supported in every workflow.

Haute treats each one as a materialisation boundary. One admission rule applies in every
workflow: previews, Data Output writes, training, optimiser work, Explore,
assistant value profiling, and both live and batch deployment. A boundary is
admitted when its estimate fits the workflow's headroom.

In a deployment, Haute makes the estimate from the request data it is given. The
source the pipeline read during development does not need to stay readable.

Haute never computes a global operation independently in each generic chunk. When
a write is done in chunks, a node is split across the chunks only if its code is
proven to work row by row. A global operation always runs once, over all its rows,
under the same admission rule.

If the estimate is too large, Haute stops with a typed diagnostic. It never produces a
partial or approximate result.

If the estimate is unavailable, the outcome depends on whether the run executes under
a native memory cap:

| Where the operation runs | What happens without an estimate |
|---|---|
| Previews and traces, Data Output writes, Explore, JSON cache builds, training preparation, and multi-row batch scoring in a deployed container all run inside a worker with a native memory cap | Haute runs the operation once under the run's full reserved memory envelope and reports the **Warned** outcome naming the missing proof. |
| The same workflows on a host with no native memory cap (macOS) | The host cannot give that guarantee, so they return the typed diagnostic instead. |
| Optimiser stages and single-row live scoring run without that cap | They return the typed diagnostic, and its remediation says so. |
| A Databricks deployment, which scores every request in the serving process | An operation Haute cannot estimate fails the bundle at build time, with a correction that points at a container target. |

A join has no estimate when nothing limits its row count except the many-to-many
product of its two inputs.

Setting the join's `validate` to `1:1`, `1:m` or `m:1` on a key that is unique gives it
an estimate, at a cost:

- Polars runs a validated join holding both inputs in memory, which took 39% to 76%
  more peak memory than the same join without `validate` in Haute's measurements.
- The estimate counts both inputs.

A deployment does not need `validate` for a lookup, because it checks the lookup's keys
itself when the bundle is built.

A join's other options, such as `coalesce`, `nulls_equal` or `allow_parallel`, do not
change how many rows it returns, so they do not affect its estimate.

A cross join with a one-row input, such as a [Constant](nodes/constant.md), adds that
row's columns to every row, and is estimated like any other join. A cross join of two
inputs that can each hold more than one row has no estimate, because nobody has measured
what one costs. It runs under a native memory cap and is refused without one. To give every
row the same values, cross with a Constant, or use an [Edge Join](nodes/edge-join.md) set
to **Cross**.

## Spilling to disk

Polars can spill an operation's working data to disk when memory runs short. Haute
keeps this off in every process it starts: the editor, its workers, the scoring
container and a model served on Databricks. On Polars 2 it did not reliably lower peak
memory and made a spilled operation several times slower, while Haute's memory caps and
estimates already bound a run. Should anything spill, it goes into the project's
`.haute_cache/polars-spill` folder, which Haute clears when the process that wrote it
ends.

A pipeline you run from your own Python code with `Pipeline.run` uses your process's
Polars settings, which spill by default. To turn spilling off there, set the
environment variable `POLARS_OOC_MEMORY_BUDGET_FRACTION` to a very large number, such
as `1000000`, before Polars is imported. Setting `POLARS_OOC_MEMORY_BUDGET_MB` to `0`
does the opposite and spills everything. `POLARS_OOC_SPILL_DIR` chooses the folder.

## Related guides

- [Transform](nodes/transform.md) for custom transformations and joins.
- [Edge Join](nodes/edge-join.md) for a visible canvas join.
- [Model Training](nodes/model-training.md) for training feature selection.
