# Reading a Training Result

This page describes the tabs of a finished training result: what each one shows and how to read it. Training the model is on [Model Training](model-training.md), and a GLM's own panes are on [Training a GLM](training-a-glm.md).

## The tabs

The finished result opens in a results panel under the canvas, with these tabs; a tab
appears only when the result has something to show in it:

- **Summary**: the metrics, evaluation and tuning evidence. See [Summary](#summary).
- **Coefficients** and **Relativities** (GLM): each term's estimate and uncertainty, and
  its effect relative to a baseline of 1. See
  [Coefficients and Relativities (GLM)](#coefficients-and-relativities-glm).
- **Terms** (EBM): each main effect's shape and each interaction's score table. See
  [Terms (EBM)](#terms-ebm).
- **Tables** (t-boost): the model's rating tables. See [Tables (t-boost)](#tables-t-boost).
- **Loss**: training and validation loss across iterations. After a holdout validation fit
  and a refit, it draws the validation fit and says which fit it is.
- **Lift**: how well predictions separate lower and higher outcomes.
- **Residuals**: prediction errors and actual against predicted.
- **Features**: feature importance, with a button per measure. See
  [Features and SHAP](#features-and-shap).
- **AvE**: actual against expected across each feature's groups, with exposure.
- **PDP**: partial dependence, how predictions change as one feature varies.
- **SHAP curves** (CatBoost, XGBoost, LightGBM, t-boost): for each feature, the average SHAP
  value across its values. See [Features and SHAP](#features-and-shap).

In the **AvE**, **PDP**, **SHAP curves** and **SHAP beeswarm** charts, point at a bin, point,
band, level or dot, or move to it with the Tab key, and the line under the chart shows its
exact values; a closed table under each chart lists every value. In **Terms**, point at a
bin to see its score.

## Summary

The Summary keeps model-selection evidence distinct from final performance:

- **Test metrics** are the performance on the untouched test set, when one was reserved.
- **Test diagnostics**, **Validation diagnostics** or **Training diagnostics** are named
  after the rows they were evaluated on. Without a test set they are usually training
  diagnostics, which are in-sample performance and are marked as such.
- When a validation fit ran and no test set was reserved, the Summary leads with a
  **Validation, N rows** card (**Validation (K-fold mean), N rows** under
  cross-validation): the out-of-sample metrics used to select the model. The collapsed
  results bar shows the same metrics.
- **Candidate selection** holds the holdout or cross-validation metrics used to compare
  fixed and tuned candidates. Cross-validation summaries are weighted by the number of
  validation rows in each fit.

A tuned run shows:

- the baseline, the winning trial and the improvement
- the selected parameters
- by family: the final tree count (tree families), the winning round budget (EBM), or that it published the winning trial's fit (t-boost)
- the exact total fit count

**Use best as fixed parameters** copies the winning parameters into the node's **Parameters JSON** and turns tuning off, after asking.

A GLM shows its fit statistics, the penalty actually applied (with the folds, rule,
and seed when it was cross-validated), and each automatic spline's effective degrees
of freedom.

## Coefficients and Relativities (GLM)

Standard errors and p-values are valid only for an unpenalised,
unconstrained fit without automatic splines; otherwise the **Coefficients** view
shows dashes and says why.

Relativities (exponentiated coefficients) exist only for
log-link models, and a relativity too large to compute is reported as a diagnostic
error naming the terms.

## Terms (EBM)

The **Terms** view shows each term's additive scores on the model's link scale (log for Poisson, Gamma and Tweedie; log-odds for Logloss). On that scale, the intercept plus every term's score is the model's score for the row; the prediction is that score through the inverse link (`exp` under a log link, the sigmoid under log-odds). The scores are the model itself, not SHAP values.

Each term shows as a table, with **Chart** to draw it:

- A main effect lists its bins, the missing-value bin first. Numeric bins are ranges such as `[25, 40)`, each including its lower bound. Its chart is its shape; for a numeric feature, the score for missing values is stated above the chart.
- An interaction is a score grid, with **Rows** and **Columns** choosing its orientation. Its chart draws one line per cell of its **Lines** feature.

## Tables (t-boost)

The **Tables** view lists the model's rating tables, most important first, with the model's **base** value.

**How the tables make the prediction.** On the model's link scale, the base plus one value from every table is the model's score for the row, so the tables are the model itself. The prediction is that score, with the offset when the model has one, through the inverse link:

- For RMSE the prediction is the score, plus the offset when the model has one.
- For Logloss the score is in log-odds, and the prediction is its sigmoid: the probability of the positive class. A Logloss model takes no offset.
- For Poisson, Gamma and Tweedie the prediction is the base times one relativity from every table (`exp` of the score), times the exposure when the model has an offset.

**What the values are.**

- Under Poisson, Gamma and Tweedie (the log-link losses) the view shows relativities, with **Link scale** to switch to the additive log-scale values.
- For RMSE and Logloss it shows link-scale values (log-odds for Logloss).

**Reading a table.** Each table shows as a table, with **Chart** to draw it.

- A main effect lists its cells with their values and training mass. There is a cell per group of levels, or per numeric range:
    - Levels t-boost cannot tell apart share a cell, and missing values are their own level.
    - A numeric range such as `(25, 40]` includes its upper bound. The ranges come after a cell for missing numbers.
    - Its chart is a bar per group of levels, or a step line over the numeric ranges with the value for missing numbers stated above it.
- A table of two or more features is a value grid, with its feature with the most cells down the rows:
    - **Rows** and **Columns** choose the grid's features, and a list per remaining feature chooses its cell.
    - Its chart draws the rows' feature along the axis (**Across**) and one line per cell of the columns' feature (**Lines**).
- A factored effect, one too large for a dense table, is listed by name and importance only.

**Training mass.** Point at a cell to see its value and its training mass: the sum of weight times exposure over the training rows in it. The exposure is the offset under Poisson, Gamma and Tweedie; an RMSE offset does not count. So when the weight or the offset is the exposure, the training mass is the exposure.

**Importance.** **Importance** is each table's share of the model's variance. The **SHAP** importances and curves are t-boost's exact Shapley values, with an interaction shared equally among its features.

## Features and SHAP

The **Features** tab shows feature importance, with a button per measure:

- **Prediction** is the model's own importance.
- **Loss** (CatBoost) is how much the loss worsens without each feature. It can be negative, and features are ranked by its size.
- **SHAP** (CatBoost, XGBoost, LightGBM, t-boost) is each feature's mean absolute SHAP value.
- **SHAP beeswarm** shows the top 20 of those features, one dot per sampled row. How far right or left a dot sits is how much that row's value pushed its prediction up or down (on the model's link scale). Its colour runs from blue for a low value to red for a high one. A categorical feature's dots have no value order and take one colour; point at a dot to see its row's value.

SHAP is computed on a sample of up to 5,000 diagnostics rows, and the beeswarm draws 2,000 of them.

The **SHAP curves** tab (CatBoost, XGBoost, LightGBM, t-boost) shows, for each feature, the average SHAP value of the sampled rows in each band of its values (up to 20 bands) or in each of its 30 most common levels.

- A shaded range runs from the 10th to the 90th percentile, and the rows with a missing value are shown on their own.
- For a Poisson, Gamma or Tweedie loss the curve reads as a relativity around 1.0, like a GLM's relativities. For other losses it shows the average SHAP value around 0.
- Unlike PDP, which sets every row to the same value, it only uses the values the rows really have.
