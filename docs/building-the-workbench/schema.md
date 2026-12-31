# Schema

The schema holds the tables the sheets show and the pipeline reads. **Schema** in the toolbar opens it in a pane over the left of the sheet.

- Press **Schema** again, or the pane's close button, to close the pane. It opens again as you left it.
- Drag the pane's right edge to widen it.
- The pane stays open as you switch sheets or go to Preview, where you can read the schema but not change it.

**Search fields** at the top of the pane shows only the columns whose name or label holds what you type. While it filters, columns and tables can be edited or removed but not added or moved. Clear it, or press Escape in it, to see the whole schema again.

---

## Tables

Each table has a name and holds either:

- **One row** per quote, such as policy details
- **Many rows** per quote, such as an equipment schedule

The columns you add sit under two headings:

- **Inputs**: what the underwriter types, sent to the pricing engine;
- **Outputs**: what pricing returns.

A table can have either or both. An equipment schedule's inputs are each item's details and its outputs each item's premium, so the sheets, the saved quotes and your reports keep an item and its price on one row.

Above the two headings, **Keys** lists the table's keys: [the quote's reference and option](#the-quotes-reference-and-option) and, in a many-row table, [the index](#the-index).

**Add table** adds a table with both headings, each with **Add column** under it.

- A heading with no columns under it adds nothing: the table then has inputs only, or outputs only.
- To move a column to the other side, drag it onto that side's heading or its **Add column**.

A table or a column you add reaches the pipeline when you save: the Workbench Input's and Workbench Output's ports follow the saved schema.

Tables and columns are known by their names:

- Two tables, or two columns of one table, can't have names that differ only in case.
- Renaming a column changes every place in the workbench that uses it.
- In the [quote store](../workbench-deployment/database/quote-store.md), the renamed column starts empty. The old column stays, with the values saved quotes hold.

Switching a table to many rows clears its defaults and gives it its index. Switching it to one row takes the index away.

## Columns

Each column has a name and a type: Text, Integer, Decimal, True/false or Date, changed from its type marker. To the right of the name, a line sums up what is set on the column: required or validation, its range and default, its allowed values, and a number's format and decimal places.

- Pressing Enter in the last column's name under a heading adds the next column there. A column you add takes the type of the column above it, or Text when it is the first under its heading.
- Drag a column by the grip at its left, or press Alt+Up and Alt+Down in its name, to move it. Drag it to the other heading to move it there. A column moved to Outputs loses its default, its allowed values and range, and the values typed into it in the sample, which only an input has.
- Drag a table by the grip beside its name, or press Alt+Up and Alt+Down in its name, to move the table.
- Removing a column or a table a sheet shows asks first, and takes it off the sheet.
- **Where it's used**, the eye beside a column, lists the sheets and components that use it. These are the places the column would be taken out of if you removed it:
    - those that show the column
    - those whose **Show when** tests it
    - the Imports and Exports that read it, give it as a parameter or export its table

Changing a column's type drops:

- the rules and the format the new type can't have;
- the default, when the column becomes or stops being True/false, or becomes a Date while its default isn't a date.

### A column's details

**Label, help, rules and format** beside a column opens its details:

| Setting | What it does |
|---|---|
| **Label** | What the sheets show for the column |
| **Group** | A name you give the columns that belong together: type the same group on each. A Table can show it over their labels. The table's groups are offered as you type |
| **Help** | Shown as a small mark beside the label on the sheets |
| **Format** | Integers and Decimals: General, Number, Percentage or a currency, with decimal places and thousands separators |
| **Default** | Inputs: the value a new quote starts with ([Defaults](#defaults)) |
| **Placeholder** | Inputs other than True/false and Date: what an empty cell shows |
| **Required** | A value is needed before the quote can be marked final. Inputs and outputs |
| **Range** | Number inputs: the lowest and highest values allowed |
| **Allowed** | Inputs: the values allowed, read from a params file ([Allowed values](#allowed-values)) |
| **Validation** | True/false outputs, in Required's place: makes the column a check the pipeline answers, with the **Message** an underwriter reads while it fails ([Validation](preview.md#validation)) |

A number shows in its format wherever the sheets show it, and in its default. A percentage shows the value times 100, so you type 0.125 for 12.5%. While you type into a cell or the default it shows as typed, and what is typed is what is saved and priced.

### Defaults

A column's default is the value a new quote starts with, as if the underwriter had typed it. Only a one-row table's inputs take one.

How you give it depends on the column:

- a True/false: ticked or not
- a column with allowed values: one of them
- a Date: a date
- any other column: typed

What a default does:

- Build shows a new quote with its defaults, and the underwriter app's **New quote** window starts with them. The sample you type in Preview, and a quote made from another quote, keep their own values.
- A field of **transaction_details** starts with its default on each kind of entry it's typed on. **fee** has one default for MTAs and one for cancellations ([What it charges](#what-it-charges)).
- A quote holding nothing but its defaults isn't priced, marked final or saved until something is typed. A value typed equal to its default counts as the default.

### Allowed values

A column's allowed values come from a CSV in the pipeline's params folder (`rating/files/params/`, **params** in the Pipeline files panel). They are never typed in.

1. Choose the file beside **Allowed**.
2. Choose the column of the file that holds the values.

The distinct values in that column of the file become the allowed values, in the order the file first gives them:

- Each is kept as written (a code like `01234` keeps its zero).
- Each is trimmed.
- Blanks are left out.

A CSV saved from Excel reads as it is.

- The values are copied in when you choose them. After the file changes, the refresh button beside them reads them again, and `haute app build` always reads them from the file, so the underwriter app allows what the file holds.
- When a file or column can't give values (it is gone or unreadable, or has no values or more than 5,000), the reason shows under the allowed values, and `haute app build` stops.
- Choosing the blank file takes them away.
- Values typed in by hand, which a project saved by an earlier Haute may hold, show beside **Allowed** and are named among the schema's problems until they are read from a params file or taken away.

## Quote details

Every workbench has Haute's own table, `quote_details`. It is first in the schema and stays there.

It is one row of the quote's administration, the same for every company and line of business. The underwriter app keeps it with each saved quote and lists quotes by it.

Its columns are fixed, in this order:

| Column | What it holds |
|---|---|
| **quote_reference** | The quote's reference, keyed once in the window that makes the quote and never changed after. You can [choose the type](#choosing-the-reference-type) and [rename](#naming-the-quotes-reference) the column |
| **quote_option** | The option under the reference, set by the app |
| **quote_name** | The quote's name, keyed in the New quote window and never changed after |
| **insured**, **broker**, **inception_date**, **expiry_date** | Typed by the underwriter |
| **is_renewal** | A tick box: always ticked on a quote made with the app's [**Renew**](underwriter-app.md#renewing-a-policy), and ticked by the underwriter for a renewal started any other way |
| **stage**, **assignee**, **archived** | Set by the app |
| **created_date**, **created_by** | Set by the app: when the quote was made, and by whom |
| **modified_date**, **modified_by** | Set by the app: when the quote was last saved or changed, and by whom |
| **haute_version** | Set by the app: the version of Haute it ran then |
| **validation_passed** | Set by the app: ticked when the quote as last saved passes every check **Mark final** makes |

The schema pane lists nine of them: the reference and option under **Keys**, then **quote_name**, **insured**, **broker**, **inception_date**, **expiry_date**, **is_renewal** and **validation_passed**. It doesn't list the other columns the app sets.

Put the table's columns on the sheets as any other columns, with labels, groups, help and placeholders. The ones your underwriters type can have defaults and rules too. Anything else about a quote, such as its currency or how long the offer stands, goes in a table of your own.

The reference and the columns the app sets take no typing on the sheets, and no rules or default. **quote_name** takes no typing on the sheets either. Preview acts as the app does: none of these takes typing there, and the reference and option show `12345` and 1.

The pipeline receives `quote_details` as any other input, whatever the sheets hide, so a rule can read a quote's inception date or whether it is a renewal.

The exceptions are not sent to the pipeline. They stay with the quote, so assigning or archiving a quote never changes what it was priced on:

- **stage**, **assignee**, **archived**
- **modified_date**, **modified_by**
- **haute_version**
- **validation_passed**

The created and modified dates are in UTC, so near midnight they can differ by a day from the time the app shows.

**validation_passed** is set each time a quote is saved.

- On a sheet its box can't be ticked by hand, as it shows what the **Validation** button says.
- A **Show when** can't test it, since what shows decides which checks are made.

??? note "Projects and databases from an earlier Haute"
    **A database that held quotes before `validation_passed` was added.** The column is empty until a quote's next save. Set it to true in SQL for the quotes already final.

    **A project saved by an earlier Haute** takes today's columns when opened:

    - **valid_until** and **currency** are taken out.
    - The newer columns are added, and the table [`transaction_details`](#transaction-details).
    - The labels and rules you gave the other columns are kept.

    Before underwriters can mark a quote final, connect a node to **transaction_details_output** in the pipeline. Before the app opens on a database, run the SQL that **Export SQL** writes for it ([Changing an environment's tables](../workbench-deployment/database/changes.md#changing-an-environments-tables)).

    **A quote already final** was saved without what it charges. Before it can be bound, press **Reopen**, save it and mark it final again. It is priced again on the release that is running.

    A field on a column taken out shows **Missing column** while you build, for you to remove or move to a column of your own. It isn't shown in Preview or the app.

### When cover ends

A policy's last day of cover is either its expiry date or the day before. Choose which in the settings of **expiry_date**, under **Cover ends**:

| Cover ends | Last day of cover | 1 January 2026 to 1 January 2027 |
|---|---|---|
| **End of the day** | The expiry date. Every project starts with this | 366 days |
| **Start of the day** | The day before the expiry date, for cover that ends at 12:01 a.m. | 365 days |

Haute counts the days of every [MTA and cancellation](mtas-and-cancellations.md) this way, and neither can be dated after the last day of cover. If your pipeline counts a policy's days, count them the same way.

Choose it before the first policy is bound. A change applies to every policy, those already bound too.

### Choosing the reference type

In **Build**, open **Schema** and find **Keys** in `quote_details`. Click the type icon to the left of **quote_reference** or the name you gave it.

- **String** keeps letters, punctuation and leading zeros, as in `Q-001` or `00123`. This is the default.
- **Integer** accepts digits only, from `0` to `9223372036854775807`, without leading zeros.

The type applies to every table. If you already have a quote database, its reference columns must match the type you choose. If they differ, the app refuses to open the store and the schema SQL refuses to change the key type. Use a new database or migrate the existing keys before switching the app to the new schema.

### Naming the quote's reference

If your quotes are already known by another key, such as a policy number or a submission number, name the reference after it:

1. In the schema, click the name of **quote_reference** under **Keys** in `quote_details`.
2. Type the new name (**policy_number**) and press Enter.

Every table's first column takes the name at once. So do the fields, conditions, charts, Imports and Exports that use it, including an Export's file **Name**. Ctrl+Z takes it all back in one step. **quote_option** keeps its name.

The name then shows wherever the reference does:

- the database's tables
- the frames the pipeline receives
- a request to a deployed pipeline
- the underwriter app. Its Quotes page heads its list with the name read as words (**Policy number**), and its search box and New quote window use the name too.

A name is refused, and the editor says why, when:

- another column of `quote_details`, `transaction_details` or any table of yours already has it, whatever its case;
- the quote store keeps a column of that name beside the reference (**saved_at**, **actor** and the like);
- it is **currency** or **valid_until**, columns an earlier Haute's `quote_details` held.

After a rename:

- A step in the pipeline that names the old column, such as a join on **quote_reference**, fails until you change it. The error names the column it can't find.
- A test quote saved before the rename fails to price, naming the new reference, until you open it and replace it.
- A database that already holds quotes needs its columns renamed. In the schema pane, choose the environment in **Database**. The comparison marks the reference renamed in every table, and **Export SQL** writes the rename, which keeps every quote. See [Renaming the quote's reference](../workbench-deployment/database/changes.md#renaming-the-quotes-reference).

## Transaction details

`transaction_details` is Haute's second table, straight after `quote_details` in every workbench. In one row, it holds what each transaction is (a quote, a mid-term adjustment (MTA) or a cancellation) and what it charges. It is one place for the premium and the fees, so the app, your reports and Haute's own sums all read the same figures. You can't use the name for a table of your own.

### What the transaction is

The table starts with six columns:

| Column | What it holds |
|---|---|
| **transaction_type** | Set by the app: `quote` for a quote, a renewal among them, `mta` for an MTA of a policy, `cancellation` for a cancellation of one |
| **effective_date** | The day an MTA or a cancellation takes effect. Empty on a quote |
| **rates_basis** | The rates an MTA is priced on: **Inception** or **Effective date**. Empty on anything else |
| **rating_date** | Set by the app: the day whose rates price the quote. The effective date for an MTA on **Effective date**, and the inception date for everything else. [Look rates up by it](mtas-and-cancellations.md#which-days-rates) |
| **cancelled_from_inception** | A tick box: ticked for a cancellation of a policy as if it had never begun. Its effective date is then the inception date |
| **cancellation_reason** | Why a policy is cancelled. Empty on a quote and on an MTA |

You needn't put them on a sheet: the app shows the ones to fill in above the sheets of an MTA or a cancellation. If you do, they take labels, groups, help and placeholders. **cancellation_reason** also takes allowed values, which is the only rule any of them takes. None takes a default. On a quote none of them takes typing, in the app or in Preview.

The pipeline receives the six as `transaction_details_input`, whatever the sheets hide. **transaction_type** and **rating_date** are filled in on every quote that has an inception date. What the underwriter types of the charges is not among them, as Haute works the charges out itself.

### How long a bound quote can be amended

For 30 days after a quote is bound, an underwriter can [amend](underwriter-app.md#amending-a-quote) it, its premium too. After that, any change to the policy is an MTA.

Set the number of days in the settings of **transaction_type**, under **Amend for**:

- **0** means a bound quote can never be amended.
- The days are counted from the time the quote was last bound, so 1 is 24 hours.
- A change applies to every policy, those already bound too.

### What it charges

Eight columns hold what the transaction charges, the same in every workbench:

| Column | What it holds | Filled by |
|---|---|---|
| **full_term_premium** | What the policy costs from inception to expiry, without fees | Your pipeline |
| **fee** | The fee, charged once | On a new quote or a renewal, your pipeline. On an MTA or a cancellation, the underwriter: the fee for making it |
| **premium_override** | The premium typed over the one Haute worked out | The underwriter, on an MTA or a cancellation |
| **override_reason** | Why it was typed over | The underwriter |
| **refund_fees** | Whether a cancellation refunds the fees charged | The underwriter |
| **premium_charged** | The premium this one transaction charges: the full-term premium on a new quote, the additional or return premium on an MTA, and the return premium on a cancellation | Haute |
| **fee_charged** | The fee it charges, less any fees it refunds | Haute |
| **total_charged** | The two together | Haute |

A refund is negative. Added up over the bound quote and its actioned changes, **premium_charged** is the policy's written premium.

The schema lists the last three under **Worked out by Haute**. None of the eight can be renamed, given another type, moved or removed, and you can give each a label, a group and help. You needn't put the underwriter's on a sheet: the app shows them [above the sheets](underwriter-app.md#what-it-charges). To show the premium on a sheet, use **full_term_premium** from this table rather than keep a second one in a table of your own.

The format and decimal places you set on **full_term_premium** hold for every amount here, and each is rounded to them. If you show fewer places later, a cancellation still gives back exactly what was charged.

**fee** also takes these, for the fees the underwriter types:

- **MTA default** and **Cancellation default**: your standard fee for each. The underwriter can change it.
- A **Range** and **Required**, which hold on MTAs and cancellations alike.

A new quote needs a fee from your pipeline before it can be marked final. If you charge none, give 0.

A **Show when** can test **full_term_premium**, but none of the other seven.

### Columns of your own

Add inputs and outputs to the table as you would to any other. The pipeline receives your inputs in `transaction_details_input`, and fills your outputs through `transaction_details_output`.

An input here belongs to the one transaction, such as who asked for it or the surveys made for it:

- Each MTA, cancellation and renewal starts with its own: empty, or at the column's default. An alternative or a duplicate copies it.
- The underwriter can type it on a cancellation too.
- Changing it on an MTA charges nothing by itself, and it isn't listed under **What changed**. If your pipeline prices on it, Haute prices the policy as it was with the MTA's value too.
- Put anything that belongs to the policy, and that an MTA should charge for when it changes, in a table of your own.

Haute charges none of these columns. To charge a levy and show it on its own, put it inside **full_term_premium** and give it an output as well ([Levies, commission and other fees](mtas-and-cancellations.md#levies-commission-and-other-fees)).

## The quote's reference and option

Every table but `quote_details` starts with two columns Haute keeps for the quote: **quote_reference** and **quote_option**. A reference can hold several options, each an alternative of the quote: the underwriter app shows option 2 of `ABC-1` as `ABC-1/2` ([The Underwriter App](underwriter-app.md)). Together the two columns say which quote a row belongs to in the saved quotes, in exports and in joins.

They show once, under **Keys**, above Inputs and Outputs. Both sides share them: every row pricing returns carries them too.

They are locked, and their names show on grey:

- They can't be renamed here, given another type, moved or removed. The reference takes its [type](#choosing-the-reference-type) and [name](#naming-the-quotes-reference) from `quote_details`.
- They take no label, group, help, rules, default or format.
- A sheet can't show them. To show the quote's reference or option on a sheet, use `quote_details`' own columns.

The keys' names have a light blue outline. The keys are the reference, the option and a many-row table's index. The reference and option of `quote_details` have the outline too, and an index keeps it when renamed.

If a column of your own has the same name as the reference or **quote_option**, it keeps its values, but the table loses the quote's reference and option. The schema names it as a problem, and `haute app build` and deploying are refused until you rename it. Once it is renamed, the table gets the reference and option back at the next save.

## The index

A many-row table also has an **index**, named `table_index` until you rename it.

- Haute adds it when the table switches to **Many rows**, and takes it away when the table switches back to one row.
- The schema pane shows it under **Keys**, after the quote's reference and option. It is the table's only other key, and there is no key toggle to set.
- It goes with the table's inputs or, in a table of outputs alone, with its outputs. It moves between the two as the table gains or loses its inputs, keeping its name, its type and how it gets its values.

The index is also each row's key in the saved quotes ([Reading quotes with SQL](../workbench-deployment/database/reading-quotes.md)), so name it for what the rows are, such as `item_number`, `location_name` or `peril`. Its label is what the sheets show.

- It can be renamed, but not moved or removed.
- It takes a label, a group and help.
- An Integer index that isn't **Numbered** takes a number format, and a **Typed** index in a table with inputs takes a placeholder (the table below gives the choices).
- It takes no Required, range or default.

An index is an Integer or Text, and gets its values in one of three ways, chosen under **Index values** in its details (**Label, help, rules and format**, the sliders button beside it; see [A column's details](#a-columns-details)):

| Choice | In a table with inputs | In a table of outputs alone |
|---|---|---|
| **Numbered** (what a new index starts as) | Haute numbers the rows 1, 2, 3, as the sheets number them. Nobody types it and the pipeline never fills it | Numbered in the order pricing returns the rows |
| **Typed** | The underwriter types it on each row, such as each location's name. Every row holding anything needs one and no two rows of a quote can share one: the cell is marked and the quote is neither priced nor saved until it is put right | Pricing returns it, a value on each row and no two the same |
| **A row for each value** | Its allowed values come from a params file's column, and the table has exactly one row for each of them, in their order | Pricing returns a row for each value it prices, none twice and none outside the list |

A numbered Text index holds the numbers as text, still in number order.

A Text index's values are at most 255 characters.

??? note "The exact limit"
    A value is also at most 366 UTF-16 code units (a supplementary character takes two). The two limits keep the row's key within SQL Server's key size.

Each output belongs to the row holding the same index value, so the pipeline must carry the index through to the rows it returns. Pricing fails when a returned row's index value doesn't fit the quote's rows: [Workbench Output](../building-models/nodes/workbench-output.md#filling-the-tables) lists the cases.

If pricing returns nothing for a row, that row shows dashes.

### A row for each value

An index that gives a row for each value takes its allowed values as any column does ([Allowed values](#allowed-values)).

For example, take a `coverage` table. Its index is renamed `peril`, made Text, and takes its values from `perils.csv` (AOP, EQ, NW, WD, SCS, FLD). The table has exactly six rows, one for each peril, and the underwriter types the other columns on each.

- The Tables that show it have those rows. No rows can be inserted or deleted, and the peril cells show the peril and take no typing.
- Every row goes to the pipeline once the quote is priced, including a peril with nothing else typed. The perils on their own don't count as something typed, though: a quote holding nothing else isn't priced, marked final or saved.
- The rows follow the params file. Refresh the values, or build the app, and a new peril gets a row, while what was typed for a peril stays with it.
- Each output row pricing returns lines up with its peril's row.
- A Table showing it beside another table whose rows differ shows every row of both, and says their rows don't line up.

## Schema problems

The schema becomes the pipeline's tables, and the schema pane names anything that would stop that:

- A table's name must be an identifier (letters, digits and underscores), unique whatever its case. Its pipeline names, the name with `_input` and `_output`, follow the rules a [Quote Input](../building-models/nodes/quote-input.md)'s labels follow.
- A column's name must be an identifier that isn't a Python keyword (a word Python keeps for itself, such as `class` or `from`), unique in its table across both headings.
- An input's range must not be inverted.
- Allowed values must be of the column's type and read from a params file. A True/false or Date column can have none.
- An index that gives a row for each value needs allowed values. In an Integer index they must still differ once read as whole numbers: `1` and `01` are one value, so they can't key two rows.
- A default must be a value the column takes: of its type, in its range, and one of its allowed values.

## Joining the schema's tables

In the pipeline, every table but `quote_details` holds the quote's reference and option on every row. Join two of them on all three keys: the reference (**quote_reference**, or the name you gave it), **quote_option** and their own key. What the join keeps depends on its kind:

- A Left, Inner or Right join keeps one **quote_reference** and one **quote_option**.
- A Semi or Anti join keeps the first table's alone.
- A Full join keeps both tables' keys, the second's as `quote_reference_right` and `quote_option_right`. To keep one of each:
    - In an [Edge Join](../building-models/nodes/edge-join.md), set **COALESCE** to **True**.
    - After a Transform's **Join another input**, fill **quote_reference**, **quote_option** and your own key from their `_right` copies where a row came from the second table alone, then remove the copies.
- A cross join takes no keys: remove the second table's **quote_reference** and **quote_option** after it.

If you join two tables on their own key alone, the second table's reference and option are kept as `quote_reference_right` and `quote_option_right`. Joining a third table after that is refused, since `quote_reference_right` is there already.

**quote_option** is an Integer, so a step that takes every Integer column takes it too.
