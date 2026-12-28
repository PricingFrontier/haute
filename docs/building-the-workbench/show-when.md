# Show When

A sheet, a section, a component, or one of a Table's columns or a Collection's fields can show only when the quote calls for it: a business interruption sheet only while its cover is ticked, a flood section only while flood is ticked, a referral note only while the sum insured is above a limit.

What is hidden is also left out of the price: a value typed into a hidden cell is not priced ([Hidden values are not priced](#hidden-values-are-not-priced)).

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
| A date | **is on** and **is not on** in place of **equals** and **does not equal**, and **is after**, **is on or after**, **is before**, **is on or before** a date |

### Comparing with another field

A test of one value can compare with another field of the same type instead of a value you type: pick it beside the test, in place of **Value**. For example, a policy limit **is greater than** the MGA limit, or a completion date **is after** the start date **+ 365** days (a negative number of days takes them away).

- In a test of a row ([Testing a many-row table](#testing-a-many-row-table)), the other field is a column of the same row.
- The test holds only while both fields show.
- There is no test against today's date, since a saved quote would then show other sheets on another day. Add a date field to compare with instead.

### Combining conditions

With two or more conditions, choose whether **all** or **any** of them must hold, or **at least** a number of them. A section shown while two or three of three cover boxes are ticked needs at least 2 of the three boxes' **is ticked** conditions. There is no "at most" or "exactly". Hiding a box makes its condition fail, so either of those would show a section again as more of the form was hidden.

**Add group** adds a group of conditions that counts as one, with its own **Add condition** and its own **all**, **any** or **at least**. Use it to mix them.

For example, take a section shown while the cover is Hull and Machinery and either a vessel is over 25 years old or the claims count is at least 2. It needs **all** of two things: the cover's condition, and a group needing **any** of the other two.

- A new group starts needing the opposite of the Show when around it, since one needing the same would change nothing.
- Removing a group's last condition removes the group.

## Testing a many-row table

A many-row table, such as the vessels on a marine fleet quote, is tested by its rows:

1. Choose **Rows of** the table.
2. Choose which rows (the table below).
3. Give the tests a row must pass, each with its own column, test and value. **Add test** adds another.

A row must pass all of its tests at once. So a section for a covered earthquake can show while the perils table has a row whose peril is EQ and whose cover is ticked. Two separate conditions, by contrast, could be met by two different rows.

| Which rows | Example |
|---|---|
| **Any row** or **Every row** passing the tests | A condition survey section shown while any vessel is over 25 years old |
| **Number of rows** passing the tests, every row when there are no tests | A section shown while at least 2 perils have their cover ticked, or a fleet section while the vessels table has at least 2 rows |
| **Sum**, **Smallest**, **Largest** or **Average** of a number column over the rows passing the tests | A large schedules section shown while the jobsites' hard costs add up past a figure |

- Only rows with something typed in them count.
- **Every row** needs at least one row, so while nobody has filled in a list, nothing that waits on every row of it shows.
- In **Sum**, **Smallest**, **Largest** and **Average**, a blank cell, or one that isn't a number, adds nothing.
- The sum of no rows is 0. The smallest, largest and average of no rows fail every test.

## Showing by the price

Anything that shows nothing the underwriter types can also test an output column:

- a Heading
- a Chart
- a Table or Collection of output columns alone
- an output's own column or field
- a section or sheet holding only those

For example, a referral reasons Table shown while **referral_count is greater than 0**.

What shows is decided first, from what is typed, so the price never decides what is priced.

- What tests an output shows and hides with the price on screen. While a new price is on its way, that is the last price.
- It stays hidden until there is a price.
- A condition that tests an output, set on anything you type into, is flagged and does nothing.

## Chains

A section on a hidden sheet is hidden too, as is a component in a hidden section and a field of a hidden component. A sheet, a section or a field waiting on a box that sits somewhere hidden is hidden with it, so a cover and its extensions hide and show in a chain.

A field's conditions can test the other fields of its own component. Put the earthquake box and its limit and deductible in one Collection, and give the limit and the deductible a Show when of **EQ included is ticked**. A field shown only by its own value could never show again once hidden, so it is named as a problem.

## What hiding does

While building, what shows is decided as it would be for a new quote holding its defaults alone.

- A hidden sheet's tab, a hidden section, a hidden component and a hidden field are faded, with their eye struck through. Hover the eye to read the conditions. You can still select and edit them.
- Every section keeps its place, and every field keeps its place in its component.
- A sheet's own conditions never fade what is on it, so a hidden sheet stays easy to work on. Its faded tab shows that it is hidden, and its sections, components and fields fade for their own conditions.

In Preview the sample decides as you type it, and in the underwriter app the quote does:

- a hidden sheet has no tab;
- a hidden section isn't drawn, and the sections under it move up to close the gap;
- a hidden component isn't drawn, and its space in its section is left empty, since components are placed freely;
- a hidden field isn't drawn, and its component closes up around it:
    - A Collection's other fields move up through its columns. A spacer hides with the fields after it when all of them hide.
    - A Table leaves out the column (or, transposed, the field's line). A whole column hides; its cells don't hide row by row.

So when a set of components should close up as it hides, give the set a section of its own:

- Put the set's Heading in the section.
- Put the tick box that controls the section just above it, where the underwriter is working.

Fields that hide together with their box can stay in one Collection.

While the underwriter holds a mouse button down on the sheet nothing moves, so a click is never pulled from under them. When a section above them opens or closes, the sheet scrolls to keep their place.

### Hidden values are not priced

Values typed into hidden cells are left out of what is priced, as if they had never been typed. This holds for the sample priced in Preview, for what the Workbench Input's previews run on, and for a quote in the underwriter app. An MTA or a cancellation still holds what its policy did, as below.

- A hidden input's **Required**, range and allowed values aren't checked, so they don't stop a quote being marked final.
- An output's checks count whether or not it is shown: a hidden **Required** output the pipeline leaves empty, or a hidden validation that fails, stops a quote being marked final ([Validation](preview.md#validation)).
- The values are kept, so ticking the cover again brings them back.
- A Chart takes nothing typed. So a column that only a Chart plots is never left out of what is priced, and a condition that tests that column never holds. A value that only a hidden component or field takes is left out, even when a Chart that shows plots it.
- A Heading takes nothing either; it just hides and shows.
- An [MTA](mtas-and-cancellations.md) keeps, and is priced on, everything its policy holds that its sheets hide with nothing typed on it. So these take nothing off the policy:
    - a condition you add after the policy was bound;
    - a condition on the MTA itself, such as a sheet waiting on **transaction_type** **does not equal** `mta`, or on any other column of **transaction_details**, your own among them.

    An underwriter takes something off the policy by changing the policy's own fields: clearing it, or unticking the cover it shows under.
- A sheet that shows only while **stage** **equals** `draft` keeps its values, and they stay priced, once the quote is final.
- A [cancellation](mtas-and-cancellations.md) keeps everything the policy holds, whatever its sheets hide. Its refund is worked out from what the policy was charged, not by your pipeline.

### Problems

Two kinds of problem are named:

- a condition that can't work: its column is gone or has changed type, or a value is missing;
- a sheet, a section or a field that nothing could show again once hidden, because its tick box is only inside it.

They are named on the sheet's tab, the section's header, or the component's dashed frame. A field's problem is on its component's frame, which names the field by its label.
