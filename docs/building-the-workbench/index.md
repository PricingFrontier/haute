# Building the Workbench

The workbench is where you lay out the quote an underwriter keys in. It has two parts:

- **The schema**: typed tables of **Inputs**, which the underwriter types and the pipeline reads, and **Outputs**, which pricing returns.
- **The sheets**: pages built from **sections**, each holding components that show the schema's columns: Tables, Collections, Charts, Headings, Text Boxes, Imports and Exports.

The workbench is saved in the pipeline folder, versioned beside the pipeline, and released as the [underwriter app](underwriter-app.md). A workbench project hosts no API.

---

## Where to start

| I want to... | Read this |
|---|---|
| Add the tables and columns the underwriter types and pricing returns | [Schema](schema.md) |
| Lay out sheets and sections | [Sheets](sheets.md) |
| Show columns as grids, boxes or charts, and style them | [Components](components.md) |
| Fill a quote from a file, a database or an API, or export it to Excel | [Imports and Exports](imports-and-exports.md) |
| Show a sheet, section or field only when the quote needs it | [Show When](show-when.md) |
| Type a sample quote, see it priced, and keep test quotes | [Preview](preview.md) |
| See what underwriters see | [The Underwriter App](underwriter-app.md) |
| Host and release the app | [Workbench Deployment](../workbench-deployment/index.md) |

## Turning it on

Answer **Workbench** to `haute init`'s first question (or pass `--workbench`) when you start the project. It then asks which database holds the saved quotes and how you sign in to it, and writes:

- the workbench's settings in `haute.toml`, with where the app runs and the quote store's `dev`, `staging` and `prod` environments on that database ([Quote Store](../workbench-deployment/database/quote-store.md));
- a blank workbench, `connections.toml`, and the workflows that check, publish and roll out the app;
- your sign-in variables in `.env.example`.

To add a workbench to an automated project, run `haute init` again and answer **Workbench**. Your pipeline is kept: replace its Quote Input and Quote Response with a [Workbench Input](../building-models/nodes/workbench-input.md) and a [Workbench Output](../building-models/nodes/workbench-output.md).

While the workbench is on, the node palette offers the Workbench Input and Workbench Output in place of the Quote Input and Quote Response, and **Workbench** appears beside **Pricing** at the bottom of the palette.

??? note "In the pipeline file"
    `haute init` turns the workbench on in `haute.toml`:

    ```toml
    [workbench]
    enabled = true
    ```

## Switching views

**Workbench** at the bottom of the node palette opens the workbench over the pipeline editor, and **Pricing** brings the pipeline back. **Edit in Workbench** on either workbench node's panel opens it too. The pipeline editor keeps everything it had while the workbench shows, but its keyboard shortcuts are off, so nothing you press in the workbench edits the pipeline.

The toolbar keeps Haute's project controls (**Pipeline files**, **Local files**, Assistant, Help, the branch, **Save** and **Commit**) and the source dropdown over the **Pipeline** button, and adds the workbench's own:

| Control | What it does |
|---|---|
| **Undo**, **Redo** | Undo and redo workbench changes |
| **Zoom In**, **Zoom Out** | Zoom the sheet, from 25% to 200%; Ctrl+1 fits it to the window |
| **Build**, **Preview** | Switch between laying out the sheets and using them ([Preview](preview.md)). Preview prices the sample on the source the dropdown shows |
| **Schema** | Open the schema pane ([Schema](schema.md)) |
| **Display** | Set the sheets' colours ([Sheets](sheets.md#colours)). Greyed out in Preview |

## Saving

**Save** and Ctrl+S save the whole project from either view: the workbench's changed files first, then the pipeline. Each save shows in the Git panel's history, and **Commit** records a milestone after it ([Versions](../building-models/versions.md)).

- A save is refused when one of the workbench's files changed on disk since the workbench read them, such as an edit by hand or a branch switched outside Haute. The pipeline isn't saved either. **Reload** in the banner reads the files again, dropping your unsaved edits.
- When a file changes on disk (an edit by hand, a pull, or a branch switched), the workbench follows it, unless you have unsaved edits, when the banner appears instead.
- A sheet file that leaves a component outside its section or past its sheet's edge, as a merge or an edit by hand can, opens with that section or sheet grown to hold it. A notice says what grew, and the next save keeps it.

## The workbench's files

The workbench keeps what it holds in the pipeline folder's `workbench/` folder (`rating/workbench/`), a JSON file for each part, so a pull request shows each change in the file it touched. A save writes only the files that changed: moving or resizing components changes only their sheet's file, and changing what a component shows or how it looks changes only its own.

| File | What it holds |
|---|---|
| `workbench/form.json` | The project's name, the sheets' colours set under **Display** in the toolbar, and the order of the tables and of the sheets |
| `workbench/schema/<table>.json` | A table: its rows, its inputs and its outputs, each column with its settings. `quote_details.json` holds only what the project sets on Haute's own table |
| `workbench/sheets/<sheet>.json` | A sheet: its width and its sections, each with its height and, by name, the components in it and where each sits |
| `workbench/components/<component>.json` | A component: what it shows and how it looks |
| `workbench/sample/<table>.json` | The sample's rows for a table with inputs, while it has any |

- Files are named in lower case: a table's after the table, a component's after its **Component name**, and a sheet's after its title (**BR Coverages** is `br_coverages.json`).
- A file holds only what is set: a setting left at its default is not written.
- A component names a column as `table.column`, or by the column's name alone where its table is already given.
- The quote's reference and option lead every table without being written in its file.

The workbench opens only a folder whose files `form.json` lists. A file it doesn't list, a listed file that is missing, a file named in capitals, or a table's file naming two columns alike stops it opening, with a message naming the file. A missing folder is restored from version history: the workbench never starts it again blank. A column a sheet names that the schema doesn't hold, as an edit by hand can leave, shows as a missing column on the sheet, and deploying is refused until it is put right.
