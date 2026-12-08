# Sheets

A sheet is a canvas on a snap grid, as long as its sections. Sections are strips across the sheet's whole width, one under the next, each holding the components placed in it. A new sheet is one section.

The sheet stays beside the palette and under the sheet tabs: zoomed out, it is drawn smaller from that corner, and wider than the window, it scrolls across.

---

## Sheet tabs

Sheets have tabs along the top:

- **+** adds a sheet, as wide as the last (1280 pixels for the first).
- The Left and Right arrows, Home and End move from tab to tab.
- Double-click a tab, or press F2, to rename its sheet.
- Drag a tab onto another, or press Alt+Left and Alt+Right on it, to move its sheet.
- The settings mark on the showing tab opens the sheet's panel: its title, when it shows ([Show When](show-when.md)), and under **Layout** its width and height.

The sheet's height is its sections' heights added up, so changing it changes the last section's. While the sheet's panel is open, the sheet has a handle on the middle of its right edge and one under the middle of its bottom: drag them to set its width and height.

**Delete sheet** at the foot of the panel deletes the sheet once you confirm it in the box that opens, which says how many components go with it. The schema and the sample stay, and Ctrl+Z brings the sheet back. The last sheet can't be deleted.

## Sections

While building, each section sits under a slim bar with its title, so the sheet is a little taller than in Preview.

- To add a section, drag **Section** from the palette onto the sheet. A line shows where it will start: never through a component (it moves to the nearer edge), and never in the top 48 pixels of a section. Dropped inside a section, it splits it there, and what sits below the line moves into the new section, keeping its place. Dropped on a section's bar it goes in above that section, and below the last section it adds an empty one at the end.
- Click a section's bar to open its panel: its **Title** (yours, for finding your way: put a Heading in the section for what the underwriter reads), when it shows, whether it collapses, and under **Layout** its **Height** with **Fit**, **Add section below** and **Delete section**.
- Drag a bar up or down, or press Alt+Up and Alt+Down on it, to move its section. Delete removes it, asking first when components are in it; a sheet keeps at least one section.
- A selected section has a handle under the middle of its bottom: drag it to set the height, or double-click it to fit the section to what it holds. A section never shrinks by itself.

### Collapsing sections

To keep a busy sheet tidy, let underwriters close the sections they only sometimes fill in. Set the section's **Collapse** to **Starts open** or **Starts closed**. In Preview and the app, the section then sits under a bar showing its title and its **Description**, set in the same panel. Clicking the bar, or pressing Enter or Space on it, opens or closes the section, and the sections below move up when it closes.

- A closed bar shows how many of its fields have changed from a new quote, with a warning mark when a value breaks its rules.
- Closing a section only hides it from view: its values are still priced, saved and exported.
- A section that starts closed opens by itself once one of its fields changes from a new quote (unticking a box that starts ticked, or clearing a default, counts), so a saved quote opens showing what was changed.
- Opening another quote in the app returns every section to how it starts.
- The title and description are what the underwriter reads, so a collapsing section doesn't need a Heading at its top.
- While building, every section is drawn open, and a collapsing section's bar carries a fold mark.

A Table or a Collection can collapse on its own too ([Collapsing a Table or a Collection](components.md#collapsing-a-table-or-a-collection)).

## Placing components

The palette on the left offers the components ([Components](components.md)) and a section. Drag a component onto the sheet: a ghost shows where it lands, and it goes into the section under the top of the ghost. From the keyboard, Tab to a palette item and press Enter. A component goes into the selected section (or the selected component's, else the sheet's first) at the first free place, selected so the arrow keys move it; a section goes in after the selected one.

Drag a component to move it, and any of its eight handles to resize it. Everything snaps to the grid. A component stays inside its section and moves into another only once its top is over it. Resizing it past its section's bottom pushes the section's border down, and past the sheet's right edge widens the sheet.

With a component selected (click it, or Tab to it):

| Keys | What they do |
|---|---|
| Arrow keys | Nudge it; with Shift, by a pixel |
| Ctrl and the arrow keys | Resize it from its bottom-right corner; with Ctrl+Shift, by a pixel |
| Ctrl+D | Duplicate it |
| Ctrl+C | Copy it |
| Ctrl+V | Paste what you copied, on this sheet or another |
| Delete or Backspace | Remove it |
| Escape | Deselect it |
| Ctrl+Z, Ctrl+Y | Undo and redo |
| Ctrl+1 | Fit the sheet to the window |

A pasted component goes into the section you have selected (or the selected component's, else the section it came from, else the sheet's first), where the original sat, moved down and right past one already there, and stays selected so you can drag it into place. A column deleted from the schema since you copied is left out, except in an Export of cells, which keeps it as a problem.

A component with a problem gets a dashed frame that names the problem:

- no fields, a column no longer in the schema, a table of the other kind, or tables whose rows don't line up;
- a Heading with no text;
- a Text Box with no field, or one that isn't a Text input of a one-row table;
- a Chart's field that isn't a number or is a numbered index, or a pie of many rows with more than one field;
- an Import or an Export with no label, or missing what its format needs.

Tab and screen readers go through the sheet section by section: each section's bar, then its components as they sit, row by row from the top and left to right, whatever order you added them in.

## Colours

**Display** in the toolbar opens the sheets' colours. They apply wherever the sheets show, Preview and the underwriter app included:

- the **Sheet background**;
- the **Component background** of framed Tables, Collections and Charts, and their **Borders**;
- the **Font** of Headings and of components' titles, labels and values;
- the fill of **Input cells** and **Output cells**.

Each is a button showing its colour, **Auto** until you choose one. Press it for **Automatic**, the swatches (white, light grey, dark grey and black, then eight hues), or a colour of your own from the rainbow square; the sheet shows a colour as you pick it. Choosing a swatch, or pressing Escape, closes it. Every colour in a component's properties is the same kind of button.

## The sheets while building

While building, the sheets look as they will when an underwriter starts a new quote: every input empty except where a default fills it, every output a dash, each Table with the rows it starts with, each Chart with only defaults to chart, and only what a new quote shows unfaded. Cells take no typing: clicking one selects its component. Nothing is priced while building. To type a quote and see it priced, use [Preview](preview.md).
