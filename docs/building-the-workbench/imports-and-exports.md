# Imports and Exports

An **Import** is a button that fills an input table from a CSV or an Excel workbook the underwriter picks, from a database, or from an API. An **Export** is a button that takes the quote's tables out to a CSV or an Excel workbook, or writes chosen fields into the cells of an Excel workbook. A saved quote is already in the quote store's database, so an Export only writes files.

!!! note
    Most Exports don't run yet. Only an Export to Excel laid out as **Cells** does ([Running an Export](#running-an-export)).

Their properties are in two panes:

- **Display**: the **Label** (the text on the button) and when it shows ([Show When](show-when.md)).
- **Config**: starts with the **Format**. An Import's is CSV, Excel, SQL or API, and an Export's is CSV or Excel. Changing the format starts that format's settings afresh. An Export keeps its file name, though, and keeps its headers and values between CSV and Excel with a sheet per table.

An Import or an Export with no label, or missing what its format needs, gets a dashed frame naming the problem.

---

## Running an Import

In Preview and the underwriter app, press the Import. An Import of a file asks for the file. An Import of a database or an API reads from it.

- What it reads lands on the sheets as if typed: priced as typing is, and marked where it breaks a column's rules.
- Replacing rows already typed asks first.
- A value the source leaves empty clears the cell it lands on. A column the source doesn't have leaves its cells as they are.
- In Preview the Import is one step of Undo. In the app it fills the open quote, which you then save.
- An Import reads at most 10,000 rows.
- It is greyed out while it has a problem, and while a quote in the app may not change.

An Import runs on the server and signs in as the server does:

- In the editor and `haute app serve`, it uses your sign-in. Its connections are in `connections.toml` ([An Import's connections](../workbench-deployment/database/quote-store.md#an-imports-connections)).
- In the hosted app, it uses the app's own sign-in.

When a database or an API fails:

- The editor says what the database or API answered.
- The hosted app gives an incident to pass on. The incident's details are in the app's log.

## Import settings

These apply to every format:

| Setting | What it does |
|---|---|
| **Into** | The input table it fills |
| **Rows** | For a many-row table: whether the rows it brings **Replace** the table's rows, **Append** to them, or **Update by key**, matching rows on the table's index. A table with a row for each value only takes **Update by key**, and leaves out a row whose value isn't one of its values |
| **Columns** | The table's columns an underwriter types, a typed index included. Each is read from the source's column of the same name or label, whatever its case, unless you type the name it has in the file or the query's answer |

### CSV and Excel

- **CSV**: a **Delimiter** (**Auto** finds it from the file).
- **Excel**: the **Sheet** to read (blank for the first) and the **Header row** that names its columns. Its rows are those under the header, down to the first row empty across the columns the header names. The header can name at most 1,024 columns, and a workbook over 64 MiB once unzipped is refused.

### SQL

- **Connection**: the name of a connection, never the credentials themselves. Your environment supplies the credentials for that name ([An Import's connections](../workbench-deployment/database/quote-store.md#an-imports-connections)).
- **Query**: one read. It starts with `SELECT` or `WITH` and holds no `;`, no comment and no word that changes a database (`INSERT`, `UPDATE`, `DELETE`, `MERGE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`, `GRANT`, `REVOKE`, `EXEC`, `EXECUTE`, `CALL`, `INTO`).
- **Parameters**: a row for each `:name` in the query, where you choose the one-row input column whose value it takes.

Even with those limits on the query, give an Import's connection a login that may only read. On SQL Server, Haute also has the server compile the query as one query before it runs it.

### API

- **Connection**: as for SQL.
- **Method**: GET or POST.
- **Path**: the part after the connection's address, where `{name}` takes a parameter's value.
- **Rows**: where the rows are in the answer, as keys joined by dots (`data.items`). Leave it blank when the answer itself is the rows: a list of objects, or one object.
- **Parameters**: a row for each `{name}` in the path. A POST sends its parameters as JSON, and **Send a field** adds another.

### Lookup

On an Import from SQL or an API, **Lookup** offers the Import a second time, as a search button beside the field one of its parameters takes its value from. An underwriter types a reference in that field and looks it up where they typed it.

## Running an Export

Most Exports don't run yet: in Preview and the underwriter app they are greyed out, and pressing one does nothing. The exception is an Export to Excel laid out as **Cells**:

- In Preview, press it and your browser downloads the workbook of the sample as it was last priced. It is greyed out from the moment you change the sample until its new price arrives.
- In the underwriter app, it runs on a quote that is final, bound or not taken up. The workbook holds the quote as it was saved and records the release that priced it as the workbook's **Haute release** property, and the quote's history shows who exported it. It is greyed out while the quote is a draft, is declined or is being amended.
- An [MTA or a cancellation](underwriter-app.md#mtas-and-cancellations) exports once it is actioned, and before that whenever **Action** could be pressed, so you can send the insured what it charges. A cancellation's workbook has no **Haute release**, as no release priced it.

It is greyed out anywhere while the Export has a problem.

## Export settings

Tick the **Tables** an Export writes, inputs and outputs alike. A **CSV** holds one table, and **Excel** a sheet per table. Either has:

- a file **Name**, where `{name}` stands for that column of `quote_details`. The name starts as the reference and the option, `{quote_reference}-{quote_option}`;
- **Headers**: the columns' names or labels;
- **Values**: raw, or formatted as the sheets show them;
- for a CSV, a **Delimiter**.

An Export to **Excel** has a **Layout**: **Sheet per table**, as above, or **Cells**.

## An Export of cells

**Cells** writes chosen fields into chosen cells of a workbook Haute makes. The workbook's name is the file **Name** with `.xlsx`; a character a file name can't hold becomes `_`, and a date is written without dashes, as in `20270101`.

### The workbook's sheets

Fields are grouped by the workbook's sheets. **Add a sheet** adds one, named `Sheet2` and so on until you rename it in its header. Each sheet opens and closes, so a long export stays easy to move around. Sheets are made in the order shown, and a sheet with no rows isn't saved.

### Cells

Under each sheet, the pane lists the fields that go on it. Each row of the list is a field of a one-row table, numbered, with the cell it goes in beside it, such as `B3`.

- **Add a cell**: type to search the fields by `table.column` or label, and pick one. The field goes in the cell below the last row's cell, and its label goes below that row's label.
- The row's settings button opens:
    - its **Field**
    - the **Cell** it goes in
    - its **Label position**: **None**, **Above**, **Under**, **Left** or **Right** of the cell, or **Custom**. **Custom** shows **Label cell** for an address of your own, such as `A3`.
    - its **Label**: the text written there, once it has a position. It is the field's name in the schema, such as `sum_insured`, until you type your own. Clear it to go back to the field's name.
    - **When empty**: a text to write when the field holds nothing, such as `Not Covered`. Leave it blank to leave the cell empty. A True/false field has none, because its **True/False** text says what an empty box writes.
- A label above, under, left or right moves with the cell when you change the cell's address. Picking another **Field** clears a label and a **When empty** text you typed, since they were for the last one.
- **Remove cell** at the foot of the settings takes the row away once you confirm.
- Drag a row by its grip, or use Alt+Up and Alt+Down, to change the order. Past a sheet's first or last row it goes into the sheet before or after.
- A field can go in more than one cell, but a cell holds one field or one label.

Each cell of the workbook holds the field's value as the workbench's sheets hold it:

- Numbers stay numbers, in the field's number format while **Values** is **Formatted**, or plain while it is **Raw** (10000 rather than US$10,000, for a system that reads the workbook).
- Dates are real dates. **Dates**, under **File**, chooses how they are shown: **yyyy-mm-dd**, **mm/dd/yyyy (US)** or **dd/mm/yyyy (UK)**. It applies to every date in the workbook, raw or formatted, and not to the file name. Tick **Dates as text** to write them as text in that format instead, for a system that reads the date as typed.
- Text is always text, even if it starts with `=`.
- Ticks are TRUE or FALSE. Under a True/false field, **True/False** chooses what its tick writes instead:
    - **X / blank**
    - **blank / X**: an X when the box is not ticked, for a "not provided" box
    - **Yes / No**
    - **Custom**: a **True** and a **False** text of your own
- A box that is empty, such as one on a hidden cover, writes the False text. A blank text leaves the cell empty.
- A whole number too long for Excel to hold exactly (over 9,007,199,254,740,992) is written as its digits, as text, so none is lost.
- A field that holds nothing leaves its cell empty, or writes its **When empty** text, as text. A 0 is a value, so it is written as 0.
- In the underwriter app, the `quote_details` columns the app sets ([Quote details](schema.md#quote-details)) hold what the saved quote holds: its **stage**, its **assignee**, whether it passed its checks, and the rest.
- In Preview the sample is not a saved quote, so the columns the app sets are empty, and a True/false one with a **True/False** text writes its False text. The exceptions are the quote's reference and option, which are `12345` and 1, and **validation_passed**, which is written as its box shows on the sheet.

### Whole tables

Under **Tables**, an Export of cells writes whole tables, a row for each row of the quote. Pick a table under **Add a table**: it goes at `A1` of a sheet named after it. Then set its:

- **Sheet**;
- **Cell**: the top-left corner it starts from;
- **Header**: the columns' **Labels**, their **Names**, or **None**, which starts the rows at that cell;
- **True/False**, for a table with a True/false column: the same choices as a cell has, applied to every True/false column the table writes;
- columns: pick them under **Add a column**, the index among them, and drag them (or use Alt+Up and Alt+Down) into their order, left to right.

A column's settings button opens the texts of its own:

- **Label**: the text that heads the column, in place of its label or name. It shows what **Header** gives the column until you type your own, and it isn't shown while **Header** is **None**.
- **When empty**: a text to write in the rows where the column holds nothing, as a cell has. A True/false column has none.

Taking a column out of the table takes its texts with it.

Which rows are written depends on the table:

- A table of many rows writes the rows the quote has, each output beside the inputs of its row. In a table with a row for each value, a quote has one for every value allowed when it was saved. An MTA has none for a value allowed since its policy was sold, unless something was typed in it.
- A one-row table writes its one row.

A quote can have any number of rows, so a table takes up its columns from its top row to the foot of the sheet. Put anything else above it, beside it, or on another sheet.

### Clashes and problems

When two things would land in one place (two cells, a cell and a label, or a table running over a cell or another table), **Clashes** at the foot of the pane says what clashes and where, and the workbook sheet it's on is marked. The Export's problems also include:

- a sheet name Excel refuses: blank, over 31 characters, holding `[ ] : * ? / \`, starting or ending with `'`, or `History`;
- two sheet names that differ only in case;
- an address that isn't a cell, for a field, its label or a table;
- a table's columns past `XFD`, or a table with no columns.

Removing a column or a table from the schema leaves it in an Export of cells, named as a problem until you pick another or take it out, so nothing the workbook holds goes missing without you seeing it.
