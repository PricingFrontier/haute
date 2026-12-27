# Building the Workbench

The workbench is where you lay out the quote an underwriter keys in. It has two parts:

- **The schema**: typed tables of **Inputs**, which the underwriter fills in and the pipeline reads, and **Outputs**, which pricing returns.
- **The sheets**: pages built from **sections**. Each section holds components that show the schema's columns. The components are Tables, Collections, Charts, Headings, Text Boxes, Imports and Exports.

The workbench is saved in the pipeline folder and versioned beside the pipeline. A workbench project doesn't release an API: it releases the [underwriter app](underwriter-app.md).

---

## Where to start

If the project has no workbench yet, begin with [Turning it on](#turning-it-on) below. The table then lists the pages in the order you build a first workbench.

| I want to... | Read this |
|---|---|
| Add the tables and columns the underwriter types and pricing returns | [Schema](schema.md) |
| Lay out sheets and sections | [Sheets](sheets.md) |
| Show columns as grids, boxes or charts, and style them | [Components](components.md) |
| Type a sample quote and see it priced | [Preview](preview.md) |
| Set the checks a quote must pass before it is marked final | [Validation](preview.md#validation) |
| Keep test quotes and price them again as the pipeline changes | [Test quotes](preview.md#test-quotes) |
| Show a sheet, section or field only when the quote needs it | [Show When](show-when.md) |
| Price a change to a policy, or its cancellation | [MTAs and Cancellations](mtas-and-cancellations.md) |
| Fill a quote from a file, a database or an API, or export it to Excel | [Imports and Exports](imports-and-exports.md) |
| See what underwriters see | [The Underwriter App](underwriter-app.md) |
| See what can be done to a quote, an MTA or a cancellation at each stage | [Quote Administration](quote-administration.md) |
| Read a workbench change in a pull request, or see what each file holds | [Workbench Files](files.md) |
| Host and release the app | [Workbench Deployment](../workbench-deployment/index.md) |

## Turning it on

Answer **Workbench** to `haute init`'s first question (or pass `--workbench`) when you start the project. It then asks which database holds the saved quotes (the quote store) and how you sign in to it.

It writes:

- The workbench's settings in `haute.toml`: where the app runs, and the quote store's `dev`, `staging` and `prod` environments on that database ([Quote Store](../workbench-deployment/database/quote-store.md)).
- A blank workbench.
- `connections.toml`, through which the editor reaches each environment's database ([On your machine](../workbench-deployment/database/quote-store.md#on-your-machine)).
- The workflows that check, publish and roll out the app ([Workbench Deployment](../workbench-deployment/index.md)).
- Your sign-in variables in `.env.example`.

To add a workbench to a project you started as **Automated** (a pipeline other systems call), run `haute init` again and answer **Workbench**. Your pipeline is kept. Replace its Quote Input and Quote Response with a [Workbench Input](../building-models/nodes/workbench-input.md) and a [Workbench Output](../building-models/nodes/workbench-output.md).

While the workbench is on, the node palette offers the Workbench Input and Workbench Output in place of the Quote Input and Quote Response, and **Workbench** appears beside **Pricing** at the bottom of the palette.

??? note "In the pipeline file"
    `haute init` turns the workbench on in `haute.toml`:

    ```toml
    [workbench]
    enabled = true
    ```

## Switching views

**Workbench** at the bottom of the node palette opens the workbench over the pipeline editor, and **Pricing** brings the pipeline back. **Edit in Workbench** on either workbench node's panel opens it too. The pipeline editor keeps everything it had while the workbench shows, but its keyboard shortcuts are off, so nothing you press in the workbench edits the pipeline.

## The toolbar

The toolbar keeps Haute's project controls (**Pipeline files**, **Local files**, Assistant, Help, the branch, **Save** and **Commit**) and the source dropdown over the **Pipeline** button, and adds the workbench's own:

| Control | What it does |
|---|---|
| **Undo**, **Redo** | Undo and redo workbench changes |
| **Zoom In**, **Zoom Out** | Zoom the sheet, from 25% to 200%; Ctrl+1 fits it to the window |
| **Build**, **Preview** | Switch between laying out the sheets and using them ([Preview](preview.md)). Preview prices the sample quote on the source chosen in the source dropdown |
| **Schema** | Open the schema pane ([Schema](schema.md)) |
| **Display** | Set the sheets' colours ([Sheets](sheets.md#colours)). Greyed out in Preview |

## Saving

**Save** and Ctrl+S save the whole project from either view: the workbench's changed files first, then the pipeline. Each save shows in the Git panel's history, and **Commit** records a milestone after it ([Versions](../building-models/versions.md)).

A save is refused if one of the workbench's files has changed on disk since the workbench read it. [When a file changes outside the workbench](files.md#when-a-file-changes-outside-the-workbench) says what to do.

## The workbench's files

The workbench is saved as JSON files in the pipeline folder's `workbench/` folder (`rating/workbench/`). [Workbench Files](files.md) says what each file holds.
