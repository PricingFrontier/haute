# Training a GLM

This page describes a GLM's own **TARGET**, **FEATURES** and **PARAMETERS** panes, and ends with a worked example. Everything a GLM shares with the other model families is on [Model Training](model-training.md): choosing the family, the **SPLIT**, **TRAIN** and **EXPORT** panes, and the pipeline file.

## GLM target { #glm-target }

A GLM's **TARGET** pane reads **Algorithm Rustystats** and has these controls:

| Field | What it does |
|---|---|
| **Target column** | As for every family: see [Target and objective](model-training.md#target-and-objective). |
| **Family** | The distribution, one button per family (table below). Hover over a button for its use. Choosing a family resets the link to the family's canonical one and switches on its usual metrics. Training is blocked until a family is chosen, because an unset family would silently train a Gaussian model. |
| **Link Function** | **auto (...)** uses the family's canonical link. The other buttons are the links RustyStats supports for the family (table below). |
| **Variance power (1.0=Poisson, 2.0=Gamma)** | Tweedie only, and required: click **Set variance power (required for Tweedie)** to start at 1.5, then adjust the slider between 1 and 2. **Estimate from data** profiles it on the node's training data. |
| **Dispersion theta (required for Neg. Binomial)** | Negative Binomial only: a positive dispersion (variance = mean + mean²/theta). RustyStats refuses to fit without it. Type a value or click **Estimate from data**, which profiles the likelihood on the node's training data. A value of 0 or less shows **Theta must be greater than 0.** |
| **Weight column (optional)**, **Offset column (optional)** | As for every family: see [Weight and offset](model-training.md#weight-and-offset). |
| **Intercept** | Whether to fit an intercept. Ticked by default. |
| **Metrics** | The same buttons as for every family ([Metrics](model-training.md#metrics)), offered by family: **AUC** and **Logloss** for Binomial and Quasi-Binomial, the regression metrics for the others, and **Tweedie Deviance** for Tweedie only. The usual metric for **Gamma** is Gamma deviance. |

If an estimate fails, the pane shows **Estimation failed:** and the reason.

The families, their uses and their links:

| Family | Use | Canonical link | Links offered |
|---|---|---|---|
| **Poisson** | Claim frequency | log | log, identity |
| **Gamma** | Claim severity | log | log, identity |
| **Tweedie** | Pure premium | log | log, identity |
| **Gaussian** | Linear regression | identity | log, identity |
| **Binomial** | Binary outcomes | logit | logit, log, identity |
| **Quasi-Poisson** | Overdispersed counts | log | log, identity |
| **Quasi-Binomial** | Overdispersed binary outcomes | logit | logit, log, identity |
| **Neg. Binomial** | Overdispersed counts with an explicit theta | log | log, identity |

## GLM terms and interactions { #glm-features }

A GLM's features are its terms and interaction cards; the feature tick boxes and
monotonicity buttons of the other families ([The FEATURES pane](model-training.md#the-features-pane)) do not apply to it.

The **FEATURES** list shows how many columns are in the model. Above it:

- **Search features** narrows the list by name.
- **Fit all with defaults** adds a term with its default fit for every column that has none.
- **Remove all terms** clears every term and interaction, after asking **Remove every term
  and interaction from this model?**
- **In model only** hides columns with no term.
- **Builder** and **JSON** switch between the cards and a JSON editor for the whole terms
  dictionary (saved when you leave the box).

Each column's dtype decides which fits it offers:

| Column dtype | Fits | Default |
|---|---|---|
| Float, Decimal | **Linear**, **B-spline**, **Nat. spline**, **Monotone spline**; numeric expressions | Linear |
| Integer | The float fits plus **Categorical**, **Target enc.** and **Frequency enc.** | Linear |
| Boolean | **Categorical**, **Target enc.**, **Frequency enc.** | Categorical |
| String, Categorical, Enum | **Categorical**, **Target enc.**, **Frequency enc.** | Categorical |

Dates, times, durations, lists, structs, and binary columns cannot be fitted; the pane hides them and says how many it hid.

Columns that already have a role cannot be terms, expression columns, or interaction features: the target, weight and offset, the group or date column the split uses, and the fold and identifier columns a pipeline file can declare.

**Add term** on a column adds its default fit. Clicking it again adds another term, which depends on the column:

- On a float, decimal or integer column it adds an **Expression** term (starting at `column ** 2`), and another on each further click. On an integer column, the new term's **Fit type** can then be switched to **Target enc.** or **Frequency enc.**
- On a Boolean, string, categorical or enum column it adds a second encoding: **Target enc.** first, then **Frequency enc.**

When a column has every fit it supports, the button is disabled and says why.

Each term card has:

| Field | What it does |
|---|---|
| **Fit type** | How the term is fitted (the fits in the table above). |
| **df mode**, **df** | Spline fits: **Auto** leaves the degrees of freedom to RustyStats, which chooses the smoothing (the Summary lists each smooth term's effective degrees of freedom); **Fixed** takes a **df**, an integer up to 20 and at least degree + 1 for B-splines or at least 2 for natural and monotone splines. |
| **Degree** | B-spline and monotone spline: the polynomial degree (3 unless set). |
| **Advanced** | Spline fits: **Basis size (k)** (Auto only), **Interior knots** (Fixed only; they replace df) and **Boundary knots**. Set only one of df, k and knots. Categorical fits: **Reference level** and **Levels** (below). Target encoding: **Permutations**, from 1 to 100 (default 4). |
| **Monotonicity** | Linear, B-spline, monotone spline and expression terms: increasing or decreasing. |
| **Reference level**, **Levels** | By default the base level of a categorical fit is its first level in sorted order: that level has no coefficient of its own and sits in the intercept. **Reference level** chooses a different base level. **Levels** instead fits an indicator only for each level you list, and every other level sits in the intercept. Set one or the other: each replaces the other. Levels the model did not see in training also sit in the intercept at scoring. Training refuses a reference or listed level the data does not contain and lists the observed labels. Quote numeric labels exactly as the column holds them, for example `"2"` for an integer column (or `"2.0"` if it also has nulls). |
| **Prior weight**, **Weight** | Target encoding: **Auto** leaves the prior weight to RustyStats; **Fixed** takes a non-negative **Weight**. |
| **Name**, **Expression** | Expression terms: the term's name and its expression. Expressions have one of the forms `x`, `x ** n`, `x + y`, `x - y`, `x * y`, or `x / y`, where `y` is a column or a number. Columns in an expression must be numeric and named with letters, digits, and underscores, starting with a letter or underscore; compute logs and other transforms in an upstream Transform node. |

Terms that cannot be fitted (a role column, a column no longer upstream, an unsupported
dtype, or an entry with no fit type) are listed under **Unresolved terms** with the reason.
Fix or remove them before training. Training is also blocked until at least one feature has
a term (**Add a term to at least one feature.**).

### INTERACTIONS

**Add interaction** adds a card. Pick at least two features with the feature lists and
**+ feature**, then choose the card's **Fit type**:

- **Product** fits the features' product. Each feature on the card is fitted by the first of these that applies:
    1. The fit you choose for it on the card: **Linear**, **Categorical**, **B-spline**, **Nat. spline** or **Target enc.**
    2. Its main-effect term, when it has exactly one and that term can be used inside an interaction (see below).
    3. The default fit for its dtype, when it has no main-effect term.
- **Target enc.** and **Frequency enc.** encode the combination of the raw feature values
  (for example brand and region). Joint encodings accept integer, boolean, and categorical
  features, and target encoding takes **Prior weight** and **Permutations**.

A feature's main-effect term cannot be used inside an interaction when it is any of these, so the card asks for an explicit fit:

- a monotone spline
- a monotone linear or B-spline term
- a categorical term with **Levels** or a **Reference level**
- a frequency encoding
- one of several main-effect terms for the same feature

The fits a card offers for a feature also depend on the feature's main-effect term:

- A feature whose main-effect term is **Categorical** can only be fitted **Categorical** on a card. A linear, spline or target-encoding fit is refused.
- A feature with any other main-effect term cannot be fitted **Categorical** on a card.
- A feature that can be target-encoded (an integer, Boolean, string, categorical or enum column) and has no **Categorical** main-effect term may use **Target enc.** on a card when every other feature on the card is **Linear**. This always adds the target-encoded main effect, even with **Include main effects** off.
- Different cards may fit the same feature with different splines: a spline chosen on a card applies to that card only.

**Include main effects** adds a main effect for each feature on the card that has none:

- It uses the fit the feature's cards agree on, and the feature list tags that feature "Main effect from Interaction N".
- A feature that already has a term keeps it.
- Cards that would add different main effects for one feature are all refused. Add a term for the feature yourself, or give the cards the same fit.

Product, target-encoded, and frequency-encoded interactions can coexist over the same features. A second card with the same features and the same **Fit type** shows **Duplicate interaction: another card fits these features the same way.**

## GLM penalty and solver { #glm-parameters }

A GLM has no tuning. Its **PARAMETERS** pane holds the penalty and the solver:

| Field | What it does |
|---|---|
| **Regularization** | **None** (the default), **Ridge**, **Lasso** or **Elastic Net**. It cannot be combined with automatically smoothed splines: the pane says which splines conflict and asks you to set **Fixed** df on them or turn regularisation off. |
| **Penalty** | With regularisation: **Cross-validated** chooses the penalty strength on held-out folds of the training data; **Fixed** uses the alpha you enter. |
| **Folds** | Cross-validated penalty: the number of folds, from 2 to 20 (5 to start). |
| **Selection rule** | Cross-validated penalty: **Minimum deviance** (the default) or **One standard error** (the largest penalty within one standard error). |
| **Alpha** | Fixed penalty: a positive number (1 to start). |
| **L1 ratio** | Elastic Net only, and required: a slider from 0 (ridge) to 1 (lasso), 0.5 to start. |
| **Solver** | Opens the solver settings in the next two rows. |
| **Maximum iterations**, **Tolerance** | **Maximum iterations** is 1 to 10000 and **Tolerance** is between 0 and 1. Leave them blank for RustyStats' defaults. |
| **Robust standard errors** | **Off**, or **HC0**, **HC1**, **HC2** or **HC3** heteroskedasticity-robust standard errors. Robust standard errors cannot be combined with regularisation, monotonicity constraints, or automatically smoothed splines, whose standard errors are not valid; the pane names the conflict. |

A cross-validated penalty also records a seed (42) so the same data selects the same
penalty; it has no field in the pane.

## Example

A Poisson claim-frequency GLM with an exposure offset:

1. Add a Model Training node, connect your training data to it and click **GLM**.
2. In the **TARGET** pane, set **Target column** to `claim_count`, click **Poisson** under
   **Family** (the link stays **auto (log)**), and set **Offset column (optional)** to
   `exposure`.
3. In the **FEATURES** pane, click **Add term** on `driver_age` and set its **Fit type** to
   **B-spline** with **df mode** **Fixed** and **df** 5. Add `vehicle_age` as **Linear** with
   decreasing monotonicity, and `area` as **Categorical** with **Reference level** `urban`
   (under **Advanced**).
4. Under **INTERACTIONS**, click **Add interaction**, pick `driver_age` and `area`, leave
   **Fit type** on **Product**, set `driver_age`'s fit on the card to **Linear** and `area`'s
   to **Categorical**, and keep **Include main effects** ticked. `area` needs its own fit
   because its main effect's reference level does not apply inside an interaction.
5. In the **PARAMETERS** pane, choose **Ridge** with a **Cross-validated** penalty,
   **Folds** 5 and **Selection rule** **Minimum deviance**.
6. In the **TRAIN** pane, check the run summary and click **Train Model**. The results panel
   opens with the **Summary**, **Coefficients** and **Relativities** tabs.

[Reading a Training Result](reading-a-training-result.md) describes those tabs.
