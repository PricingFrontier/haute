# Workbench Files

The workbench is saved in the pipeline folder's `workbench/` folder (`rating/workbench/`), as one JSON file for each part, so a pull request shows each change in the file it touched.

A save writes only the files that changed:

- Moving or resizing components changes only their sheet's file.
- Changing what a component shows or how it looks changes only that component's file.

---

## What each file holds

| File | What it holds |
|---|---|
| `workbench/form.json` | The project's name, the sheets' colours set under **Display** in the toolbar, [when cover ends](schema.md#when-cover-ends) on a policy's expiry date, [how long a bound quote can be amended](schema.md#how-long-a-bound-quote-can-be-amended), and the order of the tables and of the sheets |
| `workbench/schema/<table>.json` | A table: its rows, its inputs and its outputs, each column with its settings. `quote_details.json` holds only what the project sets on Haute's own table |
| `workbench/sheets/<sheet>.json` | A sheet: its width and its sections, each with its height and, by name, the components in it and where each sits |
| `workbench/components/<component>.json` | A component: what it shows and how it looks |
| `workbench/sample/<table>.json` | The sample quote's rows for a table with inputs. The file is there only while the sample has rows for that table |
| `workbench/previous.json` | The version of the policy the sample changes. The file is there only while the sample is [an MTA or a cancellation](preview.md#an-mta-or-a-cancellation) |

- Files are named in lower case: a table's after the table, a component's after its **Component name**, and a sheet's after its title (**BR Coverages** is `br_coverages.json`).
- A file holds only what is set: a setting left at its default is not written.
- A component names a column as `table.column`, or by the column's name alone where its table is already given.
- Every table begins with the quote's reference and option columns ([Schema](schema.md#the-quotes-reference-and-option)). They are not written in the table's file.

## When a file changes outside the workbench

- When a file changes on disk (an edit by hand, a pull, or a branch switched), the workbench follows it. If you have unsaved edits, a banner appears instead.
- A save is refused when one of the workbench's files has changed on disk since the workbench read it, such as an edit by hand or a branch switched outside Haute. The pipeline isn't saved either. **Reload** in the banner reads the files again and drops your unsaved edits.
- A merge or an edit by hand can leave a sheet file with a component outside its section or past its sheet's edge. The sheet then opens with that section or sheet grown to hold the component. A notice says what grew, and the next save keeps it.

The workbench opens only a folder whose files `form.json` lists. Any of these stops it opening, with a message naming the file:

- a file `form.json` doesn't list
- a listed file that is missing
- a file named in capitals
- a table's file that names two columns alike

A missing folder is restored from version history. The workbench never replaces it with a blank one.

An edit by hand can leave a sheet naming a column the schema doesn't hold. The sheet shows it as a missing column, and deploying is refused until it is put right.
