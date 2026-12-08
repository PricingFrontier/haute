# Imports and Exports

An **Import** is a button that fills an input table from a CSV or an Excel workbook the underwriter picks, from a database, or from an API. An **Export** is a button that takes the quote's tables out to a CSV or an Excel workbook, or writes chosen fields into the cells of an Excel workbook. A saved quote is already in the quote store's database, so an Export only writes files.

Their properties are in two panes:

- **Display**: the **Label**, the text on the button, and when it shows ([Show When](show-when.md)).
- **Config**: starts with the **Format**: CSV, Excel, SQL or API for an Import, CSV or Excel for an Export. Changing the format starts that format's settings afresh, though an Export keeps its file name, and its headers and values between CSV and Excel with a sheet per table.

An Import or an Export with no label, or missing what its format needs, gets a dashed frame naming the problem.

---

## Running an Import

In Preview and the underwriter app, press the Import. A file Import asks for the file; one of a database or an API reads it.

- What it reads lands on the sheets as if typed: priced as typing is, and marked where it breaks a column's rules.
- Replacing rows already typed asks first.
- A value the source leaves empty clears the cell it lands on. A column the source doesn't have leaves its cells as they are.
- In Preview the Import is one step of Undo. In the app it fills the open quote, which you then save.
- An Import reads at most 10,000 rows.
- It is greyed out while it has a problem, and while a quote in the app may not change.

An Import runs on the server, signed in as the server is: in the editor and `haute app serve` with your sign-in, its connections in `connections.toml` ([An Import's connections](../workbench-deployment/database/quote-store.md#an-imports-connections)), and in the hosted app with the app's own. When a database or an API fails, the editor says what it answered, and the hosted app gives an incident to pass on, its details in the app's log.

## Import settings

These apply to every format:

| Setting | What it does |
|---|---|
| **Into** | The input table it fills |
| **Rows** | For a many-row table: whether the rows it brings **Replace** the table's rows, **Append** to them, or **Update by key**, matching rows on the table's index. A table with a row for each value only takes **Update by key**, and leaves out a row whose value isn't one of its values |
| **Columns** | The table's columns an underwriter types, a typed index included. A column is read from the column of the same name or label, whatever its case, unless you type the name it has in the file or the query's answer |

### CSV and Excel

- **CSV**: a **Delimiter** (**Auto** finds it from the file).
- **Excel**: the **Sheet** to read (blank for the first) and the **Header row** that names its columns. Its rows are those under the header, down to the first row empty across the columns the header names. The header can name at most 1,024 columns, and a workbook over 64 MiB once unzipped is refused.

### SQL

- **Connection**: a name your environment supplies the credentials for, never the credentials themselves.
- **Query**: one read. It starts with `SELECT` or `WITH` and holds no `;`, no comment and no word that changes a database (`INSERT`, `UPDATE`, `DELETE`, `MERGE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`, `GRANT`, `REVOKE`, `EXEC`, `EXECUTE`, `CALL`, `INTO`).
- **Parameters**: a row for each `:name` in the query, where you choose the one-row input column whose value it takes.

Even so, give an Import's connection a login that may only read. On SQL Server, Haute also has the server compile the query as one query before it runs it.

### API

- **Connection**: as for SQL.
- **Method**: GET or POST.
- **Path**: the part after the connection's address, where `{name}` takes a parameter's value.
- **Rows**: where the answer's rows are, keys joined by dots (`data.items`), or blank for the answer itself, a list of objects or one object.
- **Parameters**: a row for each `{name}` in the path. A POST sends its parameters as JSON, and **Send a field** adds another.

### Lookup

From SQL or an API, **Lookup** offers the Import again beside one of its parameters' fields, as a search button. An underwriter types a reference and looks it up where they typed it.

## Running an Export

Most Exports don't run yet: in Preview and the underwriter app they are greyed out, and pressing one does nothing. The exception is an Export to Excel laid out as **Cells**:

- In Preview, press it and your browser downloads the workbook of the sample as it was last priced. It is greyed out from the moment you change the sample until its new price arrives.
- In the underwriter app, it runs on a final quote. The workbook holds the quote as it was saved and records the release that priced it as the workbook's **Haute release** property, and the quote's history shows who exported it. It is greyed out while the quote is a draft.

It is greyed out anywhere while the Export has a problem.

## Export settings

An Export tick-lists the **Tables** it writes, inputs and outputs alike. To a **CSV** (one table) or **Excel** (a sheet per table) it has:

- a file **Name**, where `{name}` stands for that column of `quote_details` (the reference and the option to start, `{quote_reference}-{quote_option}`);
- **Headers**: the columns' names or labels;
- **Values**: raw, or formatted as the sheets show them;
- for a CSV, a **Delimiter**.

An Export to **Excel** has a **Layout**: **Sheet per table**, as above, or **Cells**.

## An Export of cells

**Cells** writes chosen fields into chosen cells of a workbook Haute makes. The workbook's name is the file **Name** with `.xlsx`; a character a file name can't hold becomes `_`.

### Sheets

Fields are grouped by the workbook's sheets. **Add a sheet** adds one, named `Sheet2` and so on until you rename it in its header. Each sheet opens and closes, so a long export stays easy to move around. Sheets are made in the order shown, and a sheet with no rows isn't saved.

### Cells

Under a sheet, each row is a field of a one-row table, numbered, with where it goes beside it, such as `B3`.

- **Add a cell**: type to search the fields by `table.column` or label, and pick one. It goes in the cell below the sheet's last row, its label below that row's label.
- The row's settings button opens its **Field**, the **Cell** it goes in, and where its **Label** goes: **None**, **Above**, **Under**, **Left** or **Right** of the cell, or **Custom**, which shows **Label cell** for an address of your own, such as `A3`. A label above, under, left or right moves with the cell when you change the cell's address. The label written is the field's name in the schema, such as `sum_insured`.
- **Remove cell** at the foot of the settings takes the row away once you confirm.
- Drag a row by its grip, or use Alt+Up and Alt+Down, to change the order. Past a sheet's first or last row it goes into the sheet before or after.
- A field can go in more than one cell, but a cell holds one field or one label.

Each cell holds the field's value as the sheets hold it:

- Numbers stay numbers, in the field's number format while **Values** is **Formatted**, or plain while it is **Raw** (10000 rather than US$10,000, for a system that reads the workbook).
- Dates are dates, and text is always text, even if it starts with `=`.
- Ticks are TRUE or FALSE. Under a True/false field, **True/False** chooses what its tick writes instead: **X / blank**, **blank / X** (an X when the box is not ticked, for a "not provided" box), **Yes / No**, or **Custom**, a **True** and a **False** text of your own. A box that is empty, such as one on a hidden cover, writes the False text, and a blank text leaves the cell empty.
- A whole number too long for Excel to hold exactly (over 9,007,199,254,740,992) is written as its digits, as text, so none is lost.
- A field that holds nothing, or that only the underwriter app sets, leaves its cell empty. In Preview the quote's reference and option are `PREVIEW` and 1.

### Tables

Under **Tables**, an Export of cells writes whole tables, a row for each row of the quote. Pick a table under **Add a table**: it goes at `A1` of a sheet named after it. Then set its:

- **Sheet**;
- **Cell**: the top-left corner it starts from;
- **Header**: the columns' **Labels**, their **Names**, or **None**, which starts the rows at that cell;
- **True/False**, for a table with a True/false column, as a cell's has, for every True/false column it writes;
- columns: pick them under **Add a column**, the index among them, and drag them (or use Alt+Up and Alt+Down) into their order, left to right.

A table of many rows writes the rows the quote has (a table with a row for each value, every value's row), each output beside the inputs of its row. A one-row table writes its one row. As a quote can have any number of rows, a table takes its columns from its top row to the foot of the sheet: put anything else above it, beside it, or on another sheet.

### Clashes and problems

When two things would land in one place (two cells, a cell and a label, or a table running over a cell or another table), **Clashes** at the foot of the pane says what clashes and where, and the sheet it's on is marked. The Export's problems also include:

- a sheet name Excel refuses: blank, over 31 characters, holding `[ ] : * ? / \`, starting or ending with `'`, or `History`;
- two sheet names that differ only in case;
- an address that isn't a cell, for a field, its label or a table;
- a table's columns past `XFD`, or a table with no columns.

Removing a column or a table from the schema leaves it in an Export of cells, named as a problem until you pick another or take it out, so nothing the workbook holds goes missing without you seeing it.
