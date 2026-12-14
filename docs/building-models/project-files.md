# Project Files

A Haute project keeps its files in two `files/` folders. The one in the pipeline folder,
`rating/files/`, is versioned with the pipeline. The one at the project root, `files/`, stays
on your machine.

## Where files go

| Folder | What goes in it | Versioned |
|---|---|---|
| `rating/` | The pipeline: `main.py`, its layout file, node settings in `config/`, shared Python in `utility/` | Yes |
| `rating/files/data/` | Tables and data the pipeline ships with, such as a postcode lookup | Yes |
| `rating/files/models/` | Model files with their feature contracts, and optimiser results | Yes |
| `rating/files/params/` | Parameter files the pipeline reads; a Workbench column's allowed values can come from one | Yes |
| `rating/workbench/` | The workbench's schema, sheets and sample, a file for each table and each sheet ([Workbench Files](../building-the-workbench/files.md)) | Yes |
| `files/data/` | Local data: portfolios, extracts, anything large or personal | No |
| `files/outputs/` | What runs write: Data Output files and exported data | No |

`rating/` is the pipeline folder of a new project. A project whose `haute.toml` names another
pipeline file uses that file's folder.

Everything in the pipeline folder goes into version history:

- Save records the pipeline's own files.
- Commit also records every other file you add to the pipeline folder, so a model or table
  in `rating/files/` reaches CI and deploys with the pipeline.

A file larger than 100 MiB can't be versioned (GitHub refuses it), so Commit stops and names
it. Keep a file that size in `files/data/`, or log the model to MLflow.

Data the quote output reads must be in the pipeline folder. If a Data Input that feeds
the quote output reads from `files/data/`, a deploy refuses it.

Anything else, such as model training or optimisation, can read from `files/data/`,
because a deploy drops every node the quote output doesn't depend on
([API Deployment](../deployment/index.md)).

`files/` stays on your machine. Moving to another version, catching up or branching away
leaves it as it is, so `files/outputs/` can hold what another version's runs wrote.

If you give **Save model to file**, or an optimiser result's **Save to file**, a filename
with no folder, the file is saved in `rating/files/models/`.

## The Files buttons

Two buttons in the toolbar open the project's files beside the canvas or the workbench:

- **Pipeline files** opens `rating/files/`. A file you add here is saved into version history
  straight away, and a file you delete is recorded the same way.
- **Local files** opens `files/`, with its `data/` and `outputs/`. Files here stay on your
  machine. You can add and delete files in `data/`. In `outputs/` you can only download,
  because runs write what is there.

The panel shows one folder at a time. Click a folder to open it, and click a name in the path
under the title to go back. Each file shows its size and when it last changed, with
**Download** and, where files can be added, **Delete** on the right of its row.

To add files, drag them from your computer onto the panel:

- onto the list, to add them to the folder that's open;
- onto a folder's row, to add them to that folder.

**Upload** at the top of the panel picks files instead. Dropped folders aren't added; drop
the files inside them. A file larger than 100 MiB can't be added to Pipeline files: put it
in Local files' `data/`.

In Pipeline files, a file can carry one of three marks:

| Mark | What it means | What happens next |
|---|---|---|
| **New** | The file isn't in version history yet, such as one copied in with your file explorer. | The next Commit adds it. |
| **Changed** | The file has been edited since it went into version history. | The next Commit records the change. |
| **Ignored** | The file is left out by your `.gitignore`. | It is never versioned. |

If a file with the same name is already there, Haute asks before replacing it. Whether a
replaced or deleted file can be got back depends on where it was, and the question says
which:

- A pipeline file stays in version history, unless it was **New**, **Changed** or
  **Ignored**.
- A local file can't be recovered.

When the editor itself runs as a hosted app rather than on your own machine, it keeps only
what version history keeps, and a file in Local files would be lost when the app restarts.
So Local files takes no files there: add them to Pipeline files instead.

!!! note "Projects made before this layout"
    Older projects keep local files in `data/` and `outputs/` at the project root. To move
    one to this layout:

    1. Move the files into `files/data/` and `files/outputs/`.
    2. Change the paths of the nodes that read them to match.
    3. In `.gitignore`, replace the `/data/` and `/outputs/` lines with `/files/`. Keep the
        leading slash: without it the line also ignores `rating/files/`.
    4. Delete any empty `rating/data/` and `rating/outputs/` folders. Older projects may
        have them, and nothing uses them.

## The Utility button

Your pipeline's code can use Python functions you write yourself.

**Where they live.** `haute init` creates a `rating/utility/` folder for them. It is the one
place in your project your code can import from, the same as in a deployed pipeline. Data
files your pipeline reads stay in the data folders listed under
[Where files go](#where-files-go).

**Editing them.** The toolbar's **Utility** button opens a panel where you can edit the
folder's files or create new ones.

**Importing them.** A utility's functions are available in your code once its import is
listed under **Imports**, the first entry in the Utility panel's file list, for example
`from utility.features import *`.

- A file you create in the Utility panel gets its import line added automatically.
- The starter `features.py` does not, so add its import yourself.

**Importing a package.** A package your code imports has to be installed in your project: add it with `uv add`, which records it in `pyproject.toml` and `uv.lock`. A deployed pipeline then holds the same package at the same version, whether the import is under **Imports**, in a utility file or in a node's code.

**Saving.** The panel saves your edit when you close it, when you open another file in it,
and when you press Ctrl+S (Cmd+S on a Mac).

- Each save is kept in version history like a pipeline save.
- A save runs none of your project's git hooks. They run when you **Commit**, as
  [Versions](versions.md) describes.
- Pipeline previews use the saved file, so press Ctrl+S to try a change without closing the
  panel.
- Closing the browser tab while an edit is unsaved asks first.

**When a save is refused.** A save is refused when the code has a syntax error, or when the
file has changed outside the panel since you opened it (in another tab or another editor).
The panel stays open and says why. Nothing opens in its place until the edit is saved or you
choose **Discard**, which closes the panel without saving.

For a file changed outside the panel, there are two more choices:

- **Reload** opens the file as it is now and drops your edit.
- **Overwrite** saves your edit over the change.
