# Requests

This page is for whoever builds the system that calls your deployed pipeline. It says what a quote in a request may leave out, and how a request with several quotes is answered.

---

## What a quote may leave out

A deployed pipeline reads each quote through its [Quote Input](../building-models/nodes/quote-input.md). A quote does not have to give every field the input reads. Not every caller has every field: a home quote for buildings alone has no contents section.

Whatever a quote leaves out reaches the pipeline empty, exactly as if the quote had sent `null` for it. The quote is priced; nothing is refused for being left out.

- **A value left out** is empty in its column.
- **A section left out that holds one set of values for the quote** (an object, such as `buildings`): every column read from it is empty.
- **A section left out that holds a list** (an array, such as the specified items of a contents section): the quote has no rows in that list's table, as when it sends an empty list.
- **A key the Quote Input does not read** is ignored.

What an empty value means for the price is decided in the pipeline, by the analyst who built it, so agree with the pricing team what leaving a field out means before you rely on it. A rating factor that is left out is priced as the pipeline prices an empty one. It is not refused, so a client that forgets a field gets a price, not an error.

In the pipeline, an analyst can give an empty value a meaning in several ways:

- a [Transform](../building-models/nodes/transform.md)'s **Fill missing values** step replaces it with a value;
- a [Rating Step](../building-models/nodes/rating-step.md)'s **ON MISS** sets what a factor with no entry gets;
- a [Model Scoring](../building-models/nodes/model-score.md) node prices an empty exposure (an offset the model applies through a log link) as a full policy term, and refuses an empty base premium (an additive offset).

What a quote does give must fit what the Quote Input reads. A value its column's type does not hold, such as text where a whole number is expected, or a section of the wrong shape, such as a number where an object is expected, is refused with HTTP 422 (error code `api_input_schema_invalid`).

On Databricks the rule is the same for a request of one quote, unless that quote gives no field at all. Model Serving turns a request's quotes into one table before Haute reads them, and a table with no columns holds no rows: a request whose quotes give no field at all reaches Haute as no quotes, and is answered with none. It also matters for a request with several quotes:

- A text, decimal or true/false value that one quote leaves out and another gives is still read as empty.
- A section, or a whole-number column, that one quote leaves out and another gives cannot be held in that table. Model Serving refuses the whole request before Haute reads it. Send such quotes one per request.

---

## Requests with several quotes

A request to a deployed pipeline can hold several quotes, sent as a JSON array. The answer then has one row per quote, in the order the quotes were sent, so the first row answers the first quote. `haute impact` sends a portfolio sample (`[safety] impact_dataset`) this way, in batches; without one, it sends each test quote as a request of its own.

### How Haute decides

Every deployment answers such a request, in one of two ways. When you deploy, Haute checks every node between the Quote Input and the Quote Response to make sure each quote keeps exactly one row, in its place, and that no quote's answer depends on the other quotes sent with it. `haute deploy` prints the result.

- **When the check passes**, the quotes run through the pipeline together, which is fast. Two quotes whose answers come out identical are still answered with a row each.
- **When it doesn't**, the deployment answers the quotes one at a time, each exactly as if it had been sent on its own, so the answer is the same either way and only slower.

### What stops the quotes running together

The deploy output names each node that stopped the check and what it does:

| In a node | Why it stops the check |
|---|---|
| **Filter rows**, **Limit rows**, **Remove duplicates**, or an inner, semi or anti join | It can drop a quote |
| **Sort rows**, or a join whose order is not the quotes' (see below) | It can reorder the quotes |
| **Unpivot to rows**, **Append inputs**, a full join, or an [Expander](../building-models/nodes/scenario-expander.md) | It can repeat a quote or add rows |
| A join that starts from another input instead of the quotes | It answers with that input's rows |
| **Group and aggregate**, **Pivot to columns**, a **Fill missing values** strategy that reads other rows, or a formula that does (a total, an average, a rank, a running total, the previous row's value) | One quote's answer would depend on the others |
| An [Apply Optimisation](../building-models/nodes/optimiser-apply.md) node in online mode | Online mode answers in quote-id order |
| A [Quote Response](../building-models/nodes/output.md) that nests a quote's own rows, such as its drivers, under it | Run together, each driver would go under every quote holding its key, so two quotes sharing a key would share drivers |
| Code the check can't follow | It can't be checked yet |

### Joins that keep each quote's row

A join keeps each quote's row when all four of these hold:

1. It starts from the quotes.
2. It is a left join, or a cross join with a single-row [Constant](../building-models/nodes/constant.md).
3. It keeps the quotes' order. In a **Join another input** step that is **left input order** or **left, then right**. In an [Edge Join](../building-models/nodes/edge-join.md) it is **Left** or **Left then right**.
4. The table it joins holds each key once. How that is handled depends on the table:
    - **A lookup the deployment carries** (a [Data Input](../building-models/nodes/data-input.md)) is checked when you deploy, after its post-load code runs. If a key appears twice, the deploy fails naming the lookup, the join and the key: remove the repeated rows. If a quote is meant to match several rows, set the join's validation to **many to many** (**m:m** in an Edge Join); the deployment then answers the quotes one at a time.
    - **A table built from the quotes themselves**, such as a node's result joined back to the quotes it came from, can pair one quote with another's rows, so the deployment answers the quotes one at a time. Add columns along one chain of nodes instead of splitting the quotes and joining them back.

### When quotes are answered one at a time

Answered one at a time, each quote must still give one row, so that the answers line up with the quotes. A quote that gives no row, or several, fails the request with HTTP 422 (error code `quote_answer_rows`), and the error names the quote's place in the request. A quote that a filter drops gives no row, for example. The same quote sent in a request of its own is answered with every row it gives. To decline a quote, keep its row and add a column saying so, for example `declined` set to true, instead of filtering the quote out.

A deployment that answers the quotes one at a time scores its test quotes one request each. A [Workbench Input](../building-models/nodes/workbench-input.md) reads one quote per request; its project is not deployed but released as the [underwriter app](../workbench-deployment/index.md), whose build scores each test quote as a request of its own.
