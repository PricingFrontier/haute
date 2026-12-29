# Preview

**Preview** in the toolbar shows the sheets as an underwriter uses them, drawn as the underwriter app draws them:

- The sections that show are stacked one under the next.
- Each component is where it sits in its section.
- Nothing can be moved. Only a section the underwriter can close shows a bar, to close and open it.
- The palette's components and the toolbar's building controls are greyed out.

In Preview you type the **sample**, a quote you key in as an underwriter would.

- The sample is saved with the sheets.
- It is what the [Workbench Input](../building-models/nodes/workbench-input.md)'s previews run on, whether you have saved it or not. Switch back to **Pricing** and the pipeline's previews show what you typed.
- Those previews use the schema as saved.

---

## Typing the sample

- A Collection's boxes hold its tables' one row, and a Table's grid holds its tables' rows.
- Each cell is the control its column calls for: a tick box, a dropdown of the allowed values, a date picker, or a text field. An empty cell is blank, or shows its column's placeholder. A number column shows a placeholder that is a number in the column's format.
- **Save** writes the sample with the project, and **Undo** and **Redo** take back what you type, as while building. Ctrl+S still saves the project in Preview.
- **Reset** in the toolbar takes the sample back to a new quote, its columns' defaults and nothing else; **Undo** brings back what it cleared.

### Rows

Unless a Table's rows are fixed, right-click a row for its menu:

- **Insert** opens **Insert Row Above**, **Insert Row Below**, **Insert Multiple Rows Above** and **Insert Multiple Rows Below**. The last two ask how many.
- **Delete Row** deletes the row.

On a transposed Table, right-click a column, or its number, and the menu inserts columns to the left or right.

Rows are inserted and deleted in every input table the grid shows, so the cells stay side by side.

A Table starts with the rows its **Layout** sets, all empty.

- The first value you type makes those rows part of the sample. From then on the rows are yours to insert and delete, down to fewer than the Table started with. A Table of fixed rows never shows fewer.
- If you change a Table's rows while building, Preview follows: empty rows after the last one you typed into are removed, or more rows are added.
- A Table showing a table that gives [a row for each value](schema.md#a-row-for-each-value) shows those rows, whatever its own **Layout** says.

### Pasting from Excel

Copy a range in Excel, click the cell its top-left corner goes in, and press Ctrl+V. The range fills the Table to the right and down, and **Undo** takes the paste back, in two steps when Excel's stored values replaced the ones shown. It works the same in the underwriter app.

- Copy the values without their headings: every row you copy is pasted as a row.
- A Table gains the rows it needs, unless its rows are fixed. Anything past its last column, or past the last of its fixed rows, is left out, and a message says how much.
- Outputs, row numbers and other cells you can't type in keep what they show, so a range with a calculated column in it still lines up.
- An empty cell in the range clears the cell it lands on.
- On a transposed Table the range lands as you see it: its columns run along the Table's rows.

Numbers and dates are pasted as Excel stores them, not as it shows them: 0.12345 shown as 0.12 is pasted as 0.12345. For this the browser asks once whether the page may see your clipboard: choose **Allow**. Until you do, the Table holds the values as Excel shows them, and a message says so. If you see no question, look for a clipboard icon in the address bar. Your IT team can [allow it for everyone](../workbench-deployment/targets/azure-container-apps.md#pasting-from-excel-without-a-prompt).

A message says so when a value is pasted as Excel shows it, which may be rounded. That happens when:

- a formula works it out. To paste its exact value, paste the range as values somewhere in Excel first and copy that, or copy a filtered range, which Excel copies as values;
- the range has an array formula in it, or hidden rows or columns, or cells that show nothing though they hold a formula or a value;
- you change the sheet or type in a cell before the browser gives the page the stored values;
- you blocked the clipboard, the page's address starts with `http://` and isn't on your own machine, or your version of Excel or your browser doesn't offer the stored values.

Text from anything but Excel is pasted as it was copied.

| Column | What it reads |
|---|---|
| Number | `1,200`, `£1,200.50`, `(1,200)` as -1200, and `12.5%` as 0.125 |
| Date | `2026-12-22`, `22-Dec-26` and `22 December 2026`. A date in figures, such as `03/04/2026`, is read in the order your browser shows dates, unless Excel's stored date was read |
| True/false | TRUE, yes or 1, and FALSE, no or 0 |
| Allowed values | The value whatever its case, or as the dropdown shows it |

Any other text is pasted as it is, and marked where it breaks its column's rules. A date that doesn't fit your browser's order is marked **Not a date**.

## Live pricing

The sample is priced live. There is no **Price** to press.

- Haute prices it as soon as the schema or the sample changes, and each time you open Preview.
- It is priced on the pipeline open in the editor, as the pipeline stands, saved or not.
- It is priced exactly as a deployed pipeline would price it, as quote `12345`, option 1. Whichever source is chosen in the toolbar, its [Model Score](../building-models/nodes/model-score.md) nodes score as they do live, and it is priced [in memory](../building-models/nodes/workbench-input.md#pricing-in-memory).
- A value counts once it is entered: press Enter or Tab, or leave a text or number cell. A tick, a choice or a date counts as you make it.
- Every output column shows its value. A Collection shows its table's one row. In a Table, each grid row shows the row of the answer that has the same key. Values are dimmed while a newer answer is on its way, and every Chart plots the sample with the prices it gave.
- A Table of output columns alone, such as a premium by peril, shows a row for each row of the answer, as a Chart of them does. Until it is priced (or while its table has nothing connected) it shows its starting rows of dashes.
- A sample with nothing typed isn't priced, and its outputs show dashes.
- An answer with more than 10,000 rows in a table isn't shown: the toolbar says pricing failed, and names the table.
- A table's outputs with nothing connected, or an output the pipeline doesn't fill, are priced all the same and show dashes ([Workbench Output](../building-models/nodes/workbench-output.md#filling-the-tables)).

Once anything is typed, a cell that breaks its column's rules is outlined, and names the problem when you hover.

The sample is priced all the same when a cell is:

- a required cell left empty
- a number outside its range
- a value that isn't one of the allowed ones

Pricing fails when a cell holds a value its column's type can't take, and the toolbar says the value doesn't fit its column. A cell holds one when it is:

- a number that isn't one
- a whole number that isn't whole
- a date that isn't one

A typed index is outlined too when it is left blank on a row holding anything, is repeated, or is beyond either Text index length limit ([The index](schema.md#the-index)). It stops the pricing until it is put right.

When pricing fails, the toolbar says why: no Workbench Output on the pipeline, a value that doesn't fit its column, or output rows that don't fit their table's rows (an index value missing, repeated or on no row).

## An MTA or a cancellation

Make the sample a change to the policy it holds, to see what a mid-term adjustment (MTA) or a cancellation charges ([MTAs and Cancellations](mtas-and-cancellations.md) works through an example):

1. In Preview, type a quote with its inception and expiry dates, and wait for its price.
2. Press **MTA** or **Cancel policy**, enter the **Effective date**, and press **Apply**. It can be any day from the inception date to the policy's [last day of cover](schema.md#when-cover-ends). An MTA asks for its **Rates basis** too, which starts on **Effective date**, and a cancellation can be **Cancelled from inception** instead.
3. For an MTA, type the change. The sheets show the changed policy's price for the full term, and the panel above them [what the change charges](underwriter-app.md#what-it-charges), as in the app.

The quote as it was priced becomes the policy being changed. The button you pressed now says **Close MTA** or **Close cancellation**. Press it to make the sample a new quote again, with everything you've typed kept. To go back to the quote as it was before the change, press **Undo** instead.

| | What you can type |
|---|---|
| **MTA** | Everything but the inception date, the expiry date and the quote's name |
| **Cancel policy** | What is in the panel, its date, its reason and what it refunds, and any [columns you added to `transaction_details`](schema.md#columns-of-your-own) |

- Press **Cancel policy** on a priced MTA to cancel the policy as the MTA left it. A cancellation can't be changed.
- The sample holds one MTA at a time. To see what one charges after another, make them in the app.
- **Reset** clears the sheets as well, for an empty new quote.
- Renaming, moving or removing a table or a column does the same to the policy being changed. After another change to the schema, such as a column's type, that policy may no longer fit it, and pricing says where. Press **Reset** and make the change again.

**MTA** and **Cancel policy** are greyed out until the sample is priced with both its dates.

## Validation

A quote can be saved while it fails its checks. It can be marked final only once it passes every check the schema sets:

- each column marked **Required**, input or output, holds a value;
- each number with a **Range** is within it, and an empty cell passes: **Required** is what asks for a value;
- each column with allowed values holds one of them, or nothing;
- each validation is true.

A validation is a True/false output column that the pipeline fills: true where the quote passes, false where it doesn't. Use one for any check of your own, such as a premium at or above its minimum, or a schedule's total within the line:

1. Add a True/false column to an output table.
2. In its details, tick **Validation** and type its **Message**, which the underwriter reads while it fails.
3. Fill it in the pipeline as you fill any output, for example with a step that compares the premium with the minimum.

A validation the pipeline leaves empty fails, so a column nothing fills stops every quote. In a table with many rows every row must pass, and a table with no rows passes.

Required, ranges and allowed values aren't checked on an input cell the sheets hide for the quote, as nobody could fill it in. Outputs and validations are always checked, whether or not a sheet shows them.

**Validation** in the toolbar is outlined:

- green while the sample passes every check;
- red, with the number failing, while it fails any.

Press it to list the checks that fail. Each is listed by its table and column with what it asks for, along with the failing rows of a table with many rows and a failing validation's message.

An output's checks fail until the sample is priced. The underwriter app's quote has the same button.

## Test quotes

Test quotes are quotes you keep and price again as the pipeline changes, so a change to the pricing shows on quotes you know. **Test quotes** in the toolbar, in Preview, opens their panel beside the sheets. Each test quote is a file in `tests/quotes`, committed with the project. When you accept a new answer for a test quote (**Accept**, below), a pull request shows it as the lines of the answer that changed.

Test quotes are priced on the project as saved, exactly as the app's build prices them in CI ([What is CI/CD?](../deployment/before-you-start.md#what-is-cicd)), so the panel saves the project first when it has unsaved changes.

| Action | What it does |
|---|---|
| **Save as test quote** | Keeps the quote typed on the sheets under the name you give it: letters, digits, spaces, hyphens and underscores. Its answer as the pipeline prices it now is what it is compared with from then on |
| **Open** (the folder button) | Puts the test quote's values on the sheets, with the version it changes if it is an MTA or a cancellation, in place of what you typed; **Undo** brings back what you had. Anything the sheets can no longer take, such as a column you removed, is listed |
| **Replace** | Saves what is on the sheets over the test quote you opened last |
| **Run all**, or **Run** with quotes ticked | Prices each one again, one at a time, and marks it **Unchanged**, **Moved**, **No longer compares** or **Failed**. Click a quote to see what moved: each field, with the value it was accepted at beside the new one. A schedule's rows are matched by its index's value. **Stop** ends a run after the quote being priced |
| **Accept** (the tick), or **Accept all** | Prices it again and keeps the new answer as the one it is compared with. A quote changed since the run, or a pipeline changed since, isn't accepted until you run again |
| **Delete** (the bin) | Removes the test quote's file |

A run marks each test quote with one of four results:

- **Unchanged**: no output has moved from the value it was accepted at.
- **Moved**: an output has a new value, a row was added or removed, or the accepted answer holds an output the schema no longer has.
- **No longer compares**: the quote was priced, but its new answer can't be set beside the accepted one. For example, a table's index now gets its values another way, or holds a value twice. Click the quote to read why. **Accept** keeps the new answer.
- **Failed**: the quote couldn't be priced. Click the quote to read why.

When you build the app (`haute app build`, which CI runs on every pull request), every test quote is priced the same way:

- One whose answer moved is listed, and the build still passes. The move is the change the pull request makes. Its reviewers read it in `test_quotes_report.md`, which CI keeps with the run.
- One that no longer compares is listed too, with the reason, and the build still passes.
- One that doesn't price fails the build.

Deploying to an endpoint prices the test quotes too, but for the MTAs and cancellations, which an endpoint doesn't price. The deploy says how many it left out. Keep at least one test quote that is neither.

### A test quote of an MTA or a cancellation

A test quote saved from an MTA or a cancellation keeps the version of the policy it changes, so it is always priced from that same version. What it charges is compared as its outputs are.

When that version lacks something, such as a field you have added or renamed, make the MTA or cancellation again. Typed on the MTA's own sheets, it would be charged as part of the change.

1. Open the test quote. Note its date and what else is typed in its panel, and what the MTA changes, which the panel lists under **What changed**.
2. Press **Close MTA** or **Close cancellation**. The sheets now hold a new quote, with the MTA's changes in it.
3. Type the policy as it was before the change, with what it lacks.
4. Once it is priced, press **MTA** or **Cancel policy**, enter the date, and type the rest of what you noted. For a cancellation made after an MTA, make that MTA first.
5. Press **Replace**. It saves over the test quote you opened last, so open no other in between.
