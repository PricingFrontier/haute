# Preview

**Preview** in the toolbar shows the sheets as an underwriter uses them, drawn as the underwriter app draws them: the sections that show stacked one under the next, each component where it sits in its section, with no section bars and nothing to move. The palette's components and the toolbar's building controls are greyed out.

In Preview you type the **sample**, a quote you key in as an underwriter would. It is saved with the sheets, and it is what the [Workbench Input](../building-models/nodes/workbench-input.md)'s previews run on, saved or not: switch back to **Pricing** and the pipeline's previews show what you typed, over the schema as saved.

---

## Typing the sample

- A Collection's boxes hold its tables' one row, and a Table's grid holds its tables' rows.
- Each cell is the control its column calls for: a tick box, a dropdown of the allowed values, a date picker, or a text field. An empty cell is blank, or shows its column's placeholder, a number column's in its format when the placeholder is a number.
- **Save** writes the sample with the project, and **Undo** and **Redo** take back what you type, as while building. Ctrl+S still saves the project in Preview.
- **Reset** in the toolbar takes the sample back to a new quote, its columns' defaults and nothing else; **Undo** brings back what it cleared.

### Rows

Unless a Table's rows are fixed, right-click a row for its menu: **Insert** opens **Insert Row Above**, **Insert Row Below**, **Insert Multiple Rows Above** and **Insert Multiple Rows Below** (the last two ask how many), and **Delete Row** deletes it. On a transposed Table, right-click a column, or its number, and the menu inserts columns to the left or right. Rows are inserted and deleted in every input table the grid shows, so the cells stay side by side.

A Table starts with its rows, empty. The first value you type keeps them, and from then on the rows are yours to insert and delete, fewer than it started with too, though a Table of fixed rows never shows fewer. Change a Table's rows while building and Preview shows it: empty rows after the last one you typed into go, or more are added. A Table showing a table that gives [a row for each value](schema.md#a-row-for-each-value) shows those rows whatever its own rows say.

## Live pricing

The sample is priced live. As soon as the schema or the sample changes, and each time you open Preview, Haute prices it on the pipeline open in the editor, as it stands, saved or not, exactly as a deployed pipeline would price it, as quote `PREVIEW`, option 1. There is no **Price** to press.

- A value counts once it is entered: press Enter or Tab, or leave a text or number cell. A tick, a choice or a date counts as you make it.
- Every output column shows its value: a Collection its table's one row, and a Table the row of the answer keyed like each grid row. Values are dimmed while a newer answer is on its way, and every Chart plots the sample with the prices it gave.
- A Table of output columns alone, such as a premium by peril, shows a row for each row of the answer, as a Chart of them does. Until it is priced (or while its table has nothing connected) it shows its starting rows of dashes.
- A sample with nothing typed isn't priced, and its outputs show dashes.
- A table's outputs with nothing connected, or an output the pipeline doesn't fill, are priced all the same and show dashes ([Workbench Output](../building-models/nodes/workbench-output.md#filling-the-tables)).

The sample is priced whatever its cells hold. Once anything is typed, a cell that breaks its column's rules is outlined, naming the problem when you hover, and priced all the same: a required cell left empty, a number that isn't one, a whole number that isn't whole, a date that isn't one, a number outside its range, or a value that isn't one of the allowed ones. A typed index left blank on a row holding anything, repeated, or beyond either Text index length limit is outlined too, and stops the pricing until it is put right.

When pricing fails, the toolbar says why: no Workbench Output on the pipeline, a value that doesn't fit its column, or output rows that don't fit their table's rows (an index value missing, repeated or on no row).

## Validation

A quote can be saved whatever its cells hold. It can be marked final only once it passes every check the schema sets:

- each column marked **Required**, input or output, holds a value;
- each number with a **Range** is within it;
- each column with allowed values holds one of them;
- each validation is true.

A validation is a True/false output column that the pipeline fills: true where the quote passes, false where it doesn't. Use one for any check of your own, such as a premium at or above its minimum, or a schedule's total within the line:

1. Add a True/false column to an output table.
2. In its details, tick **Validation** and type its **Message**, which the underwriter reads while it fails.
3. Fill it in the pipeline as you fill any output, for example with a step that compares the premium with the minimum.

A validation the pipeline leaves empty fails, so a column nothing fills stops every quote. In a table with many rows every row must pass, and a table with no rows passes.

Required, ranges and allowed values aren't checked on a cell the sheets hide for the quote, as nobody could fill it in. A validation is always checked, whether or not a sheet shows it.

**Validation** in the toolbar is outlined green while the sample passes every check, and red, with the number failing, while it fails any. Press it to list the checks that fail: each by its table and column with what it asks for, the failing rows of a table with many rows, and a failing validation's message. An output's checks fail until the sample is priced. The underwriter app's quote has the same button.

## Test quotes

Test quotes are quotes you keep and price again as the pipeline changes, so a change to the pricing shows on quotes you know. **Test quotes** in the toolbar, in Preview, opens their panel beside the sheets. Each test quote is a file in `tests/quotes`, committed with the project, so a pull request shows a test quote you accepted as the lines of its answer that changed.

Test quotes are priced on the project as saved, exactly as the build prices them in CI, so the panel saves the project first when it has unsaved changes.

| Action | What it does |
|---|---|
| **Save as test quote** | Keeps the quote typed on the sheets under the name you give it: letters, digits, spaces, hyphens and underscores. Its answer as the pipeline prices it now is what it is compared with from then on |
| **Open** (the folder button) | Puts the test quote's values on the sheets in place of what you typed; **Undo** brings back what you had. Anything the sheets can no longer take, such as a column you removed, is listed |
| **Replace** | Saves what is on the sheets over the test quote you opened last |
| **Run all**, or **Run** with quotes ticked | Prices each one again, one at a time, and marks it **Unchanged**, **Moved**, **No longer compares** or **Failed**. Click a quote to see what moved: each field, with the value it was accepted at beside the new one. A schedule's rows are matched by its index's value. **Stop** ends a run after the quote being priced |
| **Accept** (the tick), or **Accept all** | Prices it again and keeps the new answer as the one it is compared with. A quote changed since the run, or a pipeline changed since, isn't accepted until you run again |
| **Delete** (the bin) | Removes the test quote's file |

When you build the app (`haute app build`, which CI runs on every pull request), every test quote is priced the same way. One whose answer moved is listed and the build still passes: it is the change the pull request makes, for its reviewers to read in `test_quotes_report.md`, which CI keeps with the run. One that doesn't price fails the build.
