# Components

Components are what you place on a sheet's sections. The palette offers seven:

| Component | What it shows |
|---|---|
| **Table** | Columns of many-row tables as a grid, starting with the number of rows you set |
| **Collection** | Columns of one-row tables as labelled boxes, as many across as you set |
| **Chart** | Number columns, typed or priced |
| **Heading** | Text that names a section of the sheet, or the sheet itself |
| **Text Box** | A box the underwriter types free text into, such as their comments |
| **Import** | A button that fills an input table from a file, a database or an API ([Imports and Exports](imports-and-exports.md)) |
| **Export** | A button that takes the quote out to a CSV or an Excel workbook ([Imports and Exports](imports-and-exports.md)) |

Select a component to open its properties on the right. The first is its **Component name**:

- It names the component's file in `workbench/components/`. Underwriters never see it.
- A new component is named after its kind (`table_1`, `chart_1`) and a copy after its original (`layers_2`), so rename one to say what it holds.
- A name is letters, digits and `_`, and can't start with a digit. It can't be another component's name, whatever its case.

---

## Tables and Collections

A Table's and a Collection's properties are in two panes:

- **Config**: its **fields**, the schema columns it shows. Tick them from the schema's tables of its kind (many-row tables for a Table, one-row tables for a Collection), and set their **order** (drag, or Alt+Up and Alt+Down). **Search fields** over them shows only the columns whose name or label holds what you type.
- **Display**: its title, when it shows ([Show When](show-when.md)), whether it collapses, its **Layout** and its look.

On **Display**, the title, when it shows and whether it collapses are always open. **Layout** and each part of the look are folds under them:

- Folds are closed to start. Press a fold's header to open or close it.
- A fold you open stays open as you select the next component of the same kind, so you can style one Table after another.
- Each fold's header says what in it differs from a new component's, such as "Capitals · Fill" on a Table's **Header**. **Layout** always says the size, such as "6 rows".
- A sheet's and a section's **Layout**, a Chart's **Chart** and a Heading's **Look** fold the same way.

**Layout** sets:

- for a Table: the rows it starts with, whether they are **fixed** (no rows inserted or deleted) and whether it is **transposed** ([Transposed Tables](#transposed-tables));
- for a Collection: its columns across.

Output columns are shaded.

### Which tables share a grid

A grid holds one kind of row, so once a Table or a Chart shows a field, tables whose rows don't line up with it are greyed out. What lines up depends on each table's [index](schema.md#the-index):

- A table's inputs and outputs always line up.
- A numbered index lines up with no other table.
- Two typed indexes line up when they have the same name and type.
- Two indexes that take a row for each value line up when they read the same column of the same params file and have the same type. Each row can then show its premium.

### Transposed Tables

A transposed Table turns its grid on its side:

- Each field is a line across the grid, labelled at its left.
- Each row is a column, numbered along the top. The columns are all the same width.
- If the Table shows its table's index, the index heads the columns instead of taking a line. Its label sits in the top-left corner, and each row's value sits over its column, where a typed index is typed.
- Stripes shade every other line.
- **Between rows** draws a rule between the columns, because those are the rows. **Full grid** draws a rule between the fields' lines too.
- The grid is as wide as its labels and columns, so a wide frame leaves space to its right.

### Groups and spacers

With **groups** ticked, the columns side by side in one schema group share a heading over their labels; a column in no group has none. On a transposed Table, the groups sit in a column before the labels. Order the fields so each group's columns are together.

To group a Collection's fields, press **Add spacer** under its order and drag the spacer between two fields (or move it with Alt+Up and Alt+Down). The Collection leaves a gap there, and the fields after it start a new row. Two spacers together make a wider gap, and a spacer's cross removes it.

### Collapsing a Table or a Collection

Set its **Collapse** on the **Display** pane. In Preview and the app:

- Its title row opens and closes it.
- When closed, it shrinks to that row, which shows the same count and warning mark as a section's bar.
- The space under it stays, so nothing else on the sheet moves. To close the space up as well, put it in a [collapsing section](sheets.md#collapsing-sections) instead.
- It starts, opens by itself and resets in the same way as a section.

While building it is drawn open, with a fold mark on its title row.

## A Table's look

Each part of a Table's look is a fold on its **Display** pane. Any colour you leave on **Automatic** follows the sheets' colours ([Colours](sheets.md#colours)); a colour you set on a Table, or on one of its columns, is drawn over them.

| Fold | What it sets |
|---|---|
| **Text and rows** | **Compact** or **Comfortable** rows, the **Text size** of its values, and **Row numbers**, **groups** and **Striped rows** |
| **Header** | Labels **As written** or in **Capitals**, their **Size** (**Auto** is the values' size, a pixel smaller in capitals), **Direction** and **Align**, a **Fill** and **Font** colour for the whole header, **Bold** and **Wrap** |
| **Lines** | Which **Gridlines** to draw (**Between rows**, a **Full grid** or none), their **Style** (solid, dashed or dotted), **Weight** (thin, medium or thick) and **Colour**. The weight and colour also apply to the rule under the header and the line before the output columns, which stay solid |
| **Frame** | Whether it is framed and, if so, the frame's **Weight** and **Colour**. The rule under its title takes the colour too |
| **Columns** | Each column's own look ([below](#a-columns-look)) |

On the **Header**:

- **Rotated up** and **Rotated down** turn the labels to run up or down their column, and **Stacked** puts their letters one under another. Turned labels sit at the foot of the header, so set narrow column widths to fit more columns across.
- Wrapped labels break between words onto more lines rather than being cut off; a turned label that wraps starts a new line beside itself.
- **Align** on **Auto** leaves each label as its column's look places it.
- Group names stay level and centred.

### A column's look

Under **Columns**, click a column to open its own look, one column at a time:

| Setting | What it does |
|---|---|
| Header **Fill**, **Font** and **Align** | The column's header. **Align** on **Auto** follows the header's **Align**. If that is on **Auto** too, the column's header sits as its cells sit |
| Cells' **Fill**, **Font** and **Align** | The column's cells. **Align** on **Auto** puts numbers on the right. A column's fill covers the stripes and the output shade in its cells |
| **Width** | In pixels, from 24 to 1000, or blank for Auto. Once every column has a width, the grid is as wide as its columns rather than its frame |
| **Bold** | Bold cells |
| **Show when** | The column's own conditions ([Show When](show-when.md)). An eye marks a column that has conditions |

**Clear** takes the column's look away and leaves its conditions; a dot marks a column that has a look. When you stop showing a column, its look and its conditions go with it.

On a transposed Table:

- A column's look applies along its field's line: its header colours on the line's label, and its cell colours across the line.
- An index's look applies to the row heading the columns. Its values are centred while its cells' **Align** is **Auto**.
- The header's **Bold** makes that row bold. The labels down the side are never bold.
- Widths don't apply, so **Width** is hidden.

## A Collection's look

A Collection's **Display** pane sets its look the way a Table's does, and its colours work the same way: one left on **Automatic** follows the sheets' colours, and one you set on the Collection, or on one of its fields, is drawn over them.

| Fold | What it sets |
|---|---|
| **Text and spacing** | **Compact** or **Comfortable** boxes, and the **Text size** of the values in them |
| **Labels** | Their **Position** (**Above** or **Beside** the boxes), **Width**, **As written** or **Capitals**, **Size**, **Align**, **Fill** and **Font** colour, **Bold** and **Wrap** |
| **Boxes** | Their borders' **Style**, **Weight** and **Colour**, their **Align** (**Auto** puts numbers on the right), and their **Width** in pixels (24 to 1000, or blank for Auto). Labels and boxes are aligned separately: labels on the left with values centred, say |
| **Frame** | Whether it is framed and, if so, the frame's **Weight** and **Colour** |
| **Fields** | Each field's own look ([below](#a-fields-look)) |

On **Labels**:

- **Width** applies while the labels are beside the boxes. It is a percentage of the field (1 to 99, or blank for Auto), and always leaves the box at least 24 pixels.
- **Align** on **Auto** puts the labels at the left.
- A label with a fill is drawn as a shaded cell, as tall as its box when it sits beside it.

With labels beside the boxes:

- With both widths on Auto, each label takes two fifths of its field and its box the rest.
- Give the labels a width, say 80%, and the boxes take the rest.
- Give the boxes a width instead, and the labels take the rest.
- For a Collection of tick boxes in one column, set the boxes' **Width** to about 40 for wide labels and small boxes.

A box never grows wider than its field. With labels above, a box narrower than its field sits at the field's left, or where the boxes' **Align** puts it.

### A field's look

Under **Fields**, each field has its own look:

- its label's and its box's **Fill**, **Font** and **Align** (each on **Auto** follows the Collection's);
- its box's **Width** (blank for the Collection's);
- **Bold**;
- its own **Show when**.

**Clear** and the dot work as for a Table's columns. A field's fill covers the output shade in its box.

## Charts

A Chart plots number columns, typed or priced. Its fields come from any table: number columns other than a numbered index.

- For one-row tables, it gives a point per field.
- For many-row tables, it gives a series per field over the rows.

Its settings are under **Chart**:

| Setting | What it does |
|---|---|
| **Type** | Column, Line, Area or Pie |
| **Rows** | The column that labels the rows of many-row tables, or Row number |
| **Legend** | Where the legend sits |
| **Stacked**, **Horizontal** | Stack the series, or lay the chart on its side. Neither applies to a pie |
| **Data labels** | Show the values on the chart |

A pie shows parts of a whole, so given a value below 0, or only 0s, it says so instead of drawing slices. A pie of many rows takes one field.

## Headings

A Heading names a section of the sheet, or the sheet itself, in text on the sheet. Its properties are:

- its **Text**
- an optional **Description** under the text, saying what the section is for
- when it shows ([Show When](show-when.md))
- under **Look**, its **Size** (**Large** for a title, **Medium** for a section's heading, **Small** for a label) and its **Align** (left, centre or right)

A Heading holds no values. Give it the conditions of the section it names, and it hides with that section.

## Text Boxes

A Text Box is a box the underwriter types free text into, such as their comments, over as many lines as they like. It holds one Text input of a one-row table, shown as the column's label over the box. What is typed is that column's value, saved and stored as any input's, so the comment reaches the quote store with the rest of the quote.

Add the column to the schema first (a Text input, such as `uw_comments`), then choose it in the Text Box's **Field**. Its other property is when it shows.
