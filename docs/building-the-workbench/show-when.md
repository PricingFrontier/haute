# Show When

A sheet, a section, a component, or one of a Table's columns or a Collection's fields can show only when the quote calls for it: a business interruption sheet only while its cover is ticked, a flood section only while flood is ticked, a referral note only while the sum insured is above a limit.

Set it under **Show when**:

- in a component's properties;
- in a sheet's or a section's own panel;
- in a column's or a field's own look, on its component's **Display** pane.

---

## Conditions

**Add condition** tests a column of an input table:

| Column | Tests |
|---|---|
| A tick box | **is ticked**, **is not ticked** |
| Any other column | **is filled**, **is empty**, **equals**, **does not equal** a value |
| Text | **contains**, **does not contain**, **starts with**, **ends with** some text, its letters cased as typed: an insured containing "Holdings" |
| Text or a number | **is one of**, **is not one of** some values, ticked from its allowed values or typed comma-separated, each number without its thousands separator |
| A number | **is greater than**, **is at least**, **is less than**, **is at most** a value |
| A date | **is after**, **is on or after**, **is before**, **is on or before** a date |

### Comparing with another field

A test of one value can compare with another field of the same type instead of a value you type: pick it beside the test, in place of **Value**. For example, a policy limit **is greater than** the MGA limit, or a completion date **is after** the start date **+ 365** days (a negative number of days takes them away).

In a test of a row, the other field is a column of the same row. The test holds only while both fields show. There is no test against today, since a saved quote would then show other sheets on another day: add a date field for it.

### Combining conditions

With two or more conditions, choose whether **all** or **any** of them must hold, or **at least** a number of them. A section shown while two or three of three cover boxes are ticked needs at least 2 of the three boxes' **is ticked** conditions. There is no "at most" or "exactly": hiding a box makes its condition fail, so those would show a section again as more of the form hid.

**Add group** adds a group of conditions that counts as one, with its own **Add condition** and its own **all**, **any** or **at least**. Use it to mix them: a section shown while the cover is Comprehensive and either a driver is under 25 or the claims count is at least 2 needs **all** of the cover's condition and a group needing **any** of the other two. A new group starts needing the opposite of the Show when around it, since one needing the same would change nothing. Removing a group's last condition removes the group.

## Testing a many-row table

A many-row table, such as the drivers on a motor quote, is tested by its rows. Choose **Rows of** the table, then which rows, and the tests a row must pass, each with its own column, test and value. **Add test** adds another, and a row must pass all of them at once. So a section for a covered earthquake can show while the perils table has a row whose peril is EQ and whose cover is ticked, where two separate conditions could be met by two different rows.

| Which rows | Example |
|---|---|
| **Any row** or **Every row** passing the tests | A young drivers section shown while any driver is under 25. **Every row** needs at least one row, so a list nobody has filled in shows nothing waiting on every row of it |
| **Number of rows** passing the tests, every row when there are no tests | A section shown while at least 2 perils have their cover ticked, or a second vehicle section while the vehicles table has at least 2 rows |
| **Sum**, **Smallest**, **Largest** or **Average** of a number column over the rows passing the tests | A large schedules section shown while the jobsites' hard costs add up past a figure. A blank cell, or one that isn't a number, adds nothing. The sum of no rows is 0, and the others of no rows fail every test |

Only rows with something typed in them count.

## Showing by the price

What shows nothing to type can also test an output column: a Heading, a Chart, a Table or Collection of output columns alone, an output's own column or field, or a section or sheet holding only those. For example, a referral reasons Table shown while **referral_count is greater than 0**.

What shows is decided from what is typed first, so the price never decides what is priced. These show and hide with the price on screen (the last one, while a new price is on its way), and stay hidden until there is one. A condition on the price on anything you type into is flagged and does nothing.

## Chains

A section on a hidden sheet is hidden too, as is a component in a hidden section and a field of a hidden component. A sheet, a section or a field waiting on a box that sits somewhere hidden is hidden with it, so a cover and its extensions hide and show in a chain.

A field's conditions can test the other fields of its own component. Put the earthquake box and its limit and deductible in one Collection, and give the limit and the deductible a Show when of **EQ included is ticked**. A field shown only by its own value could never show again once hidden, so it is named as a problem.

## What hiding does

While building, the sheets decide as a new quote holding its defaults alone would. A hidden sheet's tab, a hidden section, a hidden component and a hidden field are faded, their eye struck through (hover it to read the conditions), and you can still select and edit them. Every section keeps its place, and every field its place in its component. A sheet's own conditions never fade what is on it, so a hidden sheet stays easy to work on: its faded tab shows that it is hidden, and its sections, components and fields fade for their own conditions.

In Preview the sample decides as you type it, and in the underwriter app the quote does:

- a hidden sheet has no tab;
- a hidden section isn't drawn, and the sections under it move up to close the gap;
- a hidden component isn't drawn, and its space in its section is left empty, since components are placed freely;
- a hidden field isn't drawn, and its component closes up around it: a Collection's other fields move up through its columns, a spacer going with the fields after it when all of them hide, and a Table leaves out the column (or, transposed, the field's line). A whole column hides; its cells don't hide row by row.

So give a set of components that should close up a section of its own, with its Heading in it, and put the tick box that controls it just above it, where the underwriter is working. Fields that hide together with their box can stay in one Collection. While the underwriter holds a mouse button down on the sheet nothing moves, so a click is never pulled from under them, and when a section above them opens or closes, the sheet scrolls to keep their place.

### A quote is what the sheets show

Values typed into hidden cells are left out of what is priced, as if they had never been typed: for the sample priced in Preview (and what the Workbench Input's previews run on), and for a quote in the underwriter app. A hidden required cell is never marked, and a hidden cell's rules don't stop a quote being marked final. The values are kept, so ticking the cover again brings them back.

- A Chart takes nothing typed, so a column only a Chart plots never hides and a condition on it never holds. A value only a hidden component or field takes is left out even when a Chart that shows plots it.
- A Heading takes nothing either; it just hides and shows.

### Problems

A condition that can't work (its column gone or retyped, a missing value), and a sheet, a section or a field nothing could show again once hidden (its tick box only inside it), are named on the sheet's tab, the section's header, or the component's dashed frame, a field's by its label.
