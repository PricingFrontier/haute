# Pipeline settings

The **Pipeline** button in the toolbar, under the source dropdown, opens **Pipeline settings**. It sets when previews are calculated and how much they show, what Haute caches, and the memory and time a run may use. Its last section lists what is cached for each node.

## Calculation

When a node's preview is calculated:

| Choice | What it does |
|---|---|
| **Automatic** | Clicking a node calculates its preview. |
| **Manual** | Clicking a node shows its last result. Press **Refresh** (Ctrl+Enter) to calculate. |

## Preview

| Setting | What it does |
|---|---|
| **Preview rows** | Rows shown in a node preview, from 1 to 10,000. It starts at 100. |
| **Chunk rows** | Rows per streaming chunk, 500,000 unless you set it. Lower this if a wide dataset runs out of memory ([Memory and large datasets](../getting-started/polars.md#memory-and-large-datasets)). |

## Caching

| Setting | What it does |
|---|---|
| **Caching** | Previews and runs reuse and store node results. On unless you switch it off. |
| **Cache size** | Disk kept for automatically cached results, in GB. Unless you set it, 20 GB, or a tenth of the free disk when that is less. It cannot be changed while **Caching** is off. |

## Memory

| Setting | What it does |
|---|---|
| **Previews** | Memory one preview may use, in GB. |
| **Kept free** | Memory left for the system and other apps, in GB. |
| **In memory** | Previews hold their data in memory, which is faster when the data is small. It starts on in a workbench project and off in any other ([Pricing in memory](nodes/workbench-input.md#pricing-in-memory)). |

## Time limits

How long each kind of run may take, in minutes, up to 10,080 (a week):

| Setting | What it limits | Unless you set it |
|---|---|---|
| **Pipeline** | Previews, Data Output runs, imports, cache builds and Explore. | 30 minutes |
| **Modelling** | Training runs. | 60 minutes |
| **Optimisation** | Optimiser solves and frontier ranges. | No limit |

## Automatic figures

Every number but **Preview rows** shows the figure Haute works out, with **Auto** beside it, until you set your own. Type a number to set it. To go back to the automatic figure, clear the box or click the circular arrow beside it.

## Where the settings are kept

Under **Time limits** the dialog names the file the settings are saved in: `.haute/pipeline-settings.json` in your project folder. It holds **Chunk rows** and the settings under **Caching**, **Memory** and **Time limits**.

The `.haute` folder is not committed, so these settings belong to this copy of the project on this computer. A colleague's copy has its own.

**Calculation** and **Preview rows** are not in that file. They go back to **Automatic** and 100 when the editor's page is reloaded.

## Cached data

The table at the bottom lists each node of the pipeline with what Haute has cached for it. **Refresh** reads the list again.

| Column | What it shows |
|---|---|
| **Node** | The node. A line under its name says when it reads another node's cached data or shares it with one. |
| **Status** | **Cached**, **Out of date**, **Some columns**, **Not cached**, **Caching** or **Unreadable**. A source Haute reads where it lies, with no cache, shows **Read directly**. |
| **Size** | The disk the cached data takes. Hover over it for the number of rows. |
| **Cached** | When the data was cached. |
| **Time** | How long caching it took. |

A row that holds cached data ends with a cross: click it to clear that node's cache. Cached data left by a node that is no longer in the pipeline is listed under **Not in this pipeline**, and is cleared the same way.
