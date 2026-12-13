# Model Training

The Model Training node trains a machine learning model on your pipeline data. It offers six model families:

- **CatBoost**, **XGBoost** and **LightGBM**: gradient-boosted trees.
- **t-boost**: gradient boosting whose model is exactly a set of rating tables.
- **EBM**: the Explainable Boosting Machine, from InterpretML.
- **GLM**: the generalised linear model, via RustyStats.

You choose the family when you add the node, and it stays fixed: a different family is a new node.

Every run records reproducible evaluation evidence. It saves the model in its family's own file format, with its **feature contract**: a file that names the model's features, categories and offset. A completed result can then be logged to MLflow as a candidate run and scored by a [Model Scoring](model-score.md) node.

!!! note "What is MLflow?"
    [MLflow](https://mlflow.org) is an open-source platform for tracking experiments and storing models. If you're new to MLflow, the key concepts are: an **experiment** groups related training runs, a **run** is a single training attempt with its metrics and parameters, and the **model registry** stores production-ready models by name and version.

The node takes a single input and passes no data on: nothing connects after it.

Training in the editor keeps the model and its evaluation files with that training result. Nothing leaves the result until you act in the node's **EXPORT** pane:

- Log it to MLflow.
- Save it to a project file. Do this to use the model in Model Scoring and deployment.

What you do, in order:

1. [Choose the model family](#choosing-the-model-family).
2. Set the target, the weight and offset, and the metrics in [the TARGET pane](#the-target-pane).
3. Choose the features in [the FEATURES pane](#the-features-pane).
4. Set or tune the parameters in [the PARAMETERS pane](#the-parameters-pane).
5. Choose the validation and test rows in [the SPLIT pane](#the-split-pane).
6. Train the model in [the TRAIN pane](#the-train-pane).
7. Read the result. Its tabs are described on [Reading a Training Result](reading-a-training-result.md).
8. Log the run or save the model in [the EXPORT pane](#the-export-pane).

A GLM has its own **TARGET**, **FEATURES** and **PARAMETERS** panes. They are described on [Training a GLM](training-a-glm.md), with a worked example.

## Choosing the model family

A new Model Training node opens on **Select algorithm**, with one button per family:

| Button | Description on the button |
|---|---|
| **CatBoost** | Gradient boosting - handles categoricals natively, fast GPU training |
| **EBM** | Explainable boosting - additive shape functions and pairwise interactions you can read directly |
| **GLM** | Generalised linear model - interpretable coefficients, regulatory-friendly |
| **LightGBM** | Gradient boosting - fast leaf-wise trees with native categoricals and early stopping on CPU |
| **t-boost** | Rating-table boosting - gradient boosting whose model is exactly a set of rating tables |
| **XGBoost** | Gradient boosting - histogram trees with native categoricals and early stopping on CPU |

Choosing a family sets the node up:

- A tree family, t-boost or an EBM gets its starting parameters (see [The PARAMETERS pane](#the-parameters-pane)).
- Every family gets a default split: a random split with seed 42, a 20% holdout validation set and no test set.

The panel then shows six panes, described below in this order: **TARGET**, **FEATURES**, **PARAMETERS**, **SPLIT**, **TRAIN** and **EXPORT**. The node has no **COLUMNS** tab.

- A pane whose settings stop the model training shows a warning mark on its tab.
- The **TRAIN** tab shows a running indicator while a model trains.

### Model families

| | CatBoost | XGBoost | LightGBM | t-boost | EBM | GLM |
|---|---|---|---|---|---|---|
| Tasks | Regression, binary classification | Regression, binary classification | Regression, binary classification | Regression, binary classification | Regression, binary classification | Regression |
| Losses | RMSE, MAE, Poisson, Tweedie, Logloss, CrossEntropy | RMSE, MAE, Poisson, Gamma, Tweedie, Logloss | RMSE, MAE, Poisson, Gamma, Tweedie, Logloss | RMSE, Poisson, Gamma, Tweedie, Logloss | RMSE, Poisson, Gamma, Tweedie, Logloss | **Family** and **Link Function** |
| Tuning | Yes | Yes | Yes | Yes | Yes (`max_rounds` searchable) | No |
| Monotone constraints | Yes | Yes, except with MAE | Yes, except with MAE | Yes, with `prune_main_effects` set to `false` | Yes, not on an interaction | Per term |
| Interactions | Learned by trees | Learned by trees | Learned by trees | Learned, up to `max_interaction_order` features per table | Chosen count or explicit pairs | Explicit cards |
| Trace explanation | SHAP values | Native contributions | Native contributions | Table values (an interaction is one table) | Term scores (an interaction is one term) | Term contributions |
| Compute | CPU, optional GPU | CPU, optional CUDA GPU | CPU | CPU | CPU, one thread | CPU |

Tree families and t-boost train on several threads. By default they use every logical CPU the computer has. To set the number yourself, set `HAUTE_TRAINING_THREADS` to a whole number of threads. It is an environment variable, a named setting kept outside the pipeline: set it in the project's `.env` file, which the editor reads when it starts ([Credentials](../../deployment/index.md#credentials)), then restart `haute serve`.

On macOS, XGBoost and LightGBM need one extra install step: see [Installing Haute](../../getting-started/installing-haute.md#macos-xgboost-or-lightgbm-will-not-load).

## The TARGET pane

The pane opens with the chosen family (for example **Algorithm: CatBoost**). For CatBoost,
XGBoost, LightGBM, t-boost and EBM it has three sections; the GLM's version is described in
[GLM target](training-a-glm.md#glm-target).

### Target and objective

| Field | What it does |
|---|---|
| **Target column** | The column the model predicts. Pick it from the searchable list (**Select target…** until you do). Training is blocked with **Select a target column.** until it is set. |
| **Objective** | The training loss, one button per loss the family supports (see the table above). Choosing a loss also sets the task (regression or classification) and switches on that loss's usual metrics; clicking the selected loss again clears it. Training is blocked until a loss is chosen, because an unset loss would silently train under the library default. MAE is not offered for t-boost or an EBM. |
| **Variance power** | Shown for the **Tweedie** loss: a slider with a number box beside it, between 1 (Poisson) and 2 (Gamma), exclusive. A new Tweedie selection starts at 1.5. A saved value outside that range shows **Saved variance power must be greater than 1 and less than 2.** |
| **Positive class** | Shown for a classification loss when the target is not Boolean: the label the model predicts the probability of. For a numeric target the label reads **Positive class (only if the labels are not 0/1)**; for text labels it is required and shows **Choose which label is the positive class.** until set, and training is blocked until it is. |

Binary classification needs exactly two target classes. A Boolean or 0/1 target is
positive at `True`/`1`; any other pair needs a **Positive class**. Every family labels a
prediction positive when its positive-class probability is above 0.5.

### Weight and offset

| Field | What it does |
|---|---|
| **Weight column (optional)** | A numeric column that weights each row in the loss (for example exposure). **None** leaves rows unweighted. |
| **Offset column (optional)** | A numeric column the model folds in through its link function. It is different from the weight, which weights the loss. How it is used depends on the link (below). The info icon beside the label gives a shorter version of this. |

One column plays one role: the target is never offered as the weight or offset, and the
weight and offset lists hold numeric columns only.

How the offset is used:

- **Under a log link** (a log-link GLM, or a `Poisson`, `Gamma` or `Tweedie` loss) it is a strictly positive exposure multiplier: 2× exposure gives 2× the expected count. A constant column of 1 is the unit basis: every row counts as one unit of exposure, so the offset changes no prediction.
    - When training: null, zero, or negative values are refused.
    - When the model scores: a missing exposure column or an empty value is an exposure of one (a full policy term). Zero or negative values are refused.
- **Under any other link** it is added to the model's score on the link scale, before the inverse link: to the prediction itself under an identity link, and to the log-odds under a logit link. When the model scores, the column must be present, with no empty values.
- **With the Logloss loss**, XGBoost, LightGBM, t-boost and EBM take no offset: training stops as soon as it starts and asks you to remove the offset column.

Each family takes the offset in its own way:

| Family | How it takes the offset |
|---|---|
| CatBoost | Baseline |
| XGBoost | `base_margin` |
| LightGBM | `init_score` (added at prediction) |
| t-boost | Exposure (Poisson, Gamma, Tweedie); added to the raw score (RMSE) |
| EBM | `init_score` |
| GLM | Offset term |

### Metrics

The evaluation metrics, as toggle buttons: **Gini**, **RMSE**, **MAE**, **MSE**, **R²**,
**Poisson Deviance**, **Tweedie Deviance**, **Gamma Deviance**, **AUC** and **Logloss**.
Only the metrics that suit the chosen loss can be switched on: regression losses offer every metric except **AUC** and **Logloss**, and classification losses offer only those two. **Tweedie Deviance** is measured
at the model's variance power, so only a **Tweedie** loss offers it. Hovering over a disabled metric
says why (for example **AUC is not available with Poisson**, or **Choose an objective to
enable compatible metrics**).

!!! tip "Choosing a metric"
    For frequency models (Poisson), use Poisson deviance. For severity models, use Gamma deviance with a Gamma loss or Tweedie deviance with a Tweedie loss. For general regression, RMSE or Gini are common choices. For classification, use AUC or Logloss.

## The FEATURES pane

For CatBoost, XGBoost, LightGBM, t-boost and EBM the pane lists every column that could be a
feature, with a count of how many are included and excluded. Every feature starts
unticked on a new node: tick the ones the model should learn from. Columns that already have a
role (target, weight, offset, and the group or date column the split uses) are left out
of the list and are never features.

A GLM's pane is different: its features are terms and interaction cards, described in [GLM terms and interactions](training-a-glm.md#glm-features).

- **Search features** narrows the list by name.
- **All**, **Included** and **Excluded** filter the list by membership; each shows its count.
- **Include all** and **Exclude all** tick or clear every feature, including any that the search or filter is hiding.
- The tick box beside each feature includes or excludes it.
- **Monotonicity** sets a constraint on an included numeric feature: **↓** decreasing, **−**
  no constraint (the default) and **↑** increasing. The buttons are disabled for a
  non-numeric feature (**Monotonicity is only available for numeric features.**) and for an
  excluded one (**Include this feature to set monotonicity.**).
- A ticked column that is no longer upstream shows as **<name> - not found** with a
  button to remove it.

Feature selection is explicit:

- Haute trains on exactly the columns you tick. A column that appears upstream later stays unticked until you tick it.
- Until at least one feature is ticked, the pane shows **Tick at least one feature on the Features pane.** and training is blocked.
- If you later give a ticked column a role (for example make it the target), it stops being a feature while it has that role, and is ticked again once it no longer does.
- Leave ID columns, dates and columns derived from the target unticked to prevent data leakage.

The training result records the final ordered feature set, the retained metadata (the columns kept for their role, such as the target and the weight), and every excluded column with its reason.

Haute validates feature selection before collecting training data, so a missing, invalid,
or unsuitable feature fails clearly before a large collection begins. See
[Execution Strategy](../execution-strategy.md) for reading execution diagnostics.

XGBoost and LightGBM refuse monotone constraints with the MAE loss: training is blocked
with a message asking you to remove them here or choose another loss. XGBoost's
absolute-error objective re-fits each leaf after the tree is built, which breaks the
constraint.

CatBoost also takes feature weights, which no other family does. They are set in the pipeline file only (see **In the pipeline file**).

### Pairwise interactions (EBM)

An EBM adds a **Pairwise interactions** section. Every included feature is a main effect;
interactions add two-feature terms, each kept as one term in results and explanations. A
monotone-constrained feature cannot take part in an interaction.

- **Let EBM choose** (the default): **Up to** a number of interactions (10 to start), the
  strongest pairs EBM finds on the training rows. 0 means main effects only.
- **Choose pairs**: fix the pairs yourself. **Add interaction** adds a row with two feature
  lists; a monotone feature is listed but disabled, marked **(monotone)**. A pair needs two
  different features, and a pair listed twice is refused.

## The PARAMETERS pane

For CatBoost, XGBoost, LightGBM, t-boost and EBM, **Parameter strategy** chooses between
**Fixed parameters** and **Tune parameters**. The GLM's version is described in
[GLM penalty and solver](training-a-glm.md#glm-parameters).

### Fixed parameters

**Parameters JSON** holds the family's fixed parameters as a JSON object. A new node starts
from:

| Family | Starting **Parameters JSON** |
|---|---|
| CatBoost | `iterations` 1000, `learning_rate` 0.05, `depth` 6, `l2_leaf_reg` 3, `early_stopping_rounds` 50, `one_hot_max_size` 10 |
| XGBoost | `num_boost_round` 1000, `eta` 0.1, `max_depth` 6, `early_stopping_rounds` 50 |
| LightGBM | `num_iterations` 1000, `learning_rate` 0.05, `num_leaves` 31, `early_stopping_round` 50 |
| t-boost | `n_trees` 4000, `max_interaction_order` 3, `n_bags` 8, `interaction_gain_hurdle` 2, `prune` true, `prune_main_effects` true, `band_tolerance` 0.75, `graduate` true. This is t-boost's own recommended recipe, written out so you can see and change it. The one difference is `prune_main_effects`, which is not part of that recipe: a new node switches it on. |
| EBM | `max_rounds` 2000, `learning_rate` 0.02, `interactions` 10 |

How each family sets its round budget and stops early:

| Family | Round budget (in **Parameters JSON**) | Early stopping |
|---|---|---|
| CatBoost | `iterations` | `early_stopping_rounds` |
| XGBoost | `num_boost_round` | `early_stopping_rounds` |
| LightGBM | `num_iterations` | `early_stopping_round` |
| t-boost | `n_trees` (required ceiling) | On the validation rows, each bag at its own round; else on its own holdout |
| EBM | `max_rounds` (required) | Never |
| GLM | — | — |

Invalid JSON, or a key Haute sets itself, shows **Parameters JSON:** with the reason under
the box and blocks training. Haute sets the objective, threads, seed, offset and categorical
handling: choose the loss in the **TARGET** pane and monotonicity in the **FEATURES** pane.
For CatBoost, GPU training is set in the **TRAIN** pane rather than here.

??? info "CatBoost parameters"
    Any CatBoost constructor parameter can go in **Parameters JSON**, except the ones Haute
    sets: the loss and metric, threads, seed, class order and training-file output. The
    starting keys are:

    | Key | Description |
    |---|---|
    | `iterations` | Maximum boosting rounds; tuning uses this as its ceiling |
    | `depth` | Tree depth |
    | `learning_rate` | Step-size shrinkage: smaller values are slower but often more accurate |
    | `l2_leaf_reg` | L2 regularisation of leaf values |
    | `early_stopping_rounds` | Stop a validation fit when its metric stops improving |
    | `one_hot_max_size` | Categorical columns with up to this many levels are one-hot encoded; above it CatBoost uses target statistics, which are much slower to train. The **TRAIN** pane's run summary shows the resulting **Categorical encoding**. |

??? info "XGBoost parameters"
    XGBoost trains CPU histogram trees. **Parameters JSON** accepts `num_boost_round`,
    `early_stopping_rounds`, `eta`, `max_depth`, `max_leaves`, `grow_policy`,
    `min_child_weight`, `gamma`, `max_delta_step`, `subsample`, `colsample_bytree`,
    `colsample_bylevel`, `colsample_bynode`, `lambda`, `alpha`, `max_bin`,
    `max_cat_to_onehot` and `max_cat_threshold`. Other names for the same parameter, such
    as `learning_rate` or `n_estimators`, are refused, and the message gives the name to
    use. Categories are encoded against the levels the
    model was trained on, and a value the model never saw scores as a missing value (see
    [Values the model was not trained on](model-score.md#values-the-model-was-not-trained-on)).

??? info "LightGBM parameters"
    LightGBM trains CPU leaf-wise trees. **Parameters JSON** accepts `num_iterations`,
    `early_stopping_round`, `learning_rate`, `num_leaves`, `max_depth`, `min_data_in_leaf`,
    `min_sum_hessian_in_leaf`, `feature_fraction`, `bagging_fraction`, `bagging_freq`,
    `lambda_l1`, `lambda_l2`, `min_gain_to_split`, `max_bin`, `max_cat_to_onehot`,
    `max_cat_threshold`, `cat_smooth`, `cat_l2` and `min_data_per_group`. LightGBM itself
    silently accepts conflicting aliases, so Haute refuses every alias (for example
    `num_boost_round` or `eta`). A fit that runs out of useful splits before its round
    budget records `native_exhaustion` as its stopping reason.

??? info "t-boost parameters"
    **What the model is.** A t-boost model is gradient boosting on symmetric trees whose
    fitted model is exactly a set of rating tables:

    - There is one table per main effect and per interaction. Each couples at most
      `max_interaction_order` features (3 to start).
    - On the model's link scale, the prediction is a base value plus one value from each
      table, with no approximation, and the prediction is that sum through the inverse link
      (under a log link, a base times one factor from each table). So the tables you read in
      the result are the model that scores.

    **How a fit stops.** `n_trees` is required: it is the ceiling every fit stops early within.

    - When a fit has validation rows (from the **SPLIT** pane), every bagged fit (`n_bags`)
      stops at its own best round on them (`early_stopping_rounds`). The validation rows
      never train, prune or shape the tables.
    - With **No validation**, the one fit holds out a share of its own rows to stop on
      (`validation_fraction`).
    - That early-stopped fit is the model. t-boost is never refit, so its **SPLIT** pane has
      no **Refit on training + validation** box and no **Cross-validation** option.
    - When the **SPLIT** pane groups rows by an entity column, t-boost's own holdouts keep
      each entity on one side.

    **Pruning.**

    - `prune`: t-boost prunes tables that do not improve its own held-out deviance.
    - `prune_main_effects`: a new node also lets pruning drop a main effect, so a feature
      that earns no place leaves the model. Set it to `false` to keep every main effect.
    - A fit with monotonicity constraints must set `prune_main_effects` to `false`. While it
      is `true`, training is blocked if a feature has a monotonicity constraint or `prune`
      is `false`.
    - To switch pruning off, set `prune`, `prune_main_effects` and `graduate` to `false`,
      because t-boost refuses `graduate` without pruning when the fit starts.

    **Other behaviour.**

    - A fit gives the same model whatever the number of threads.
    - The **Loss** view draws each round's training and early-stopping deviance, averaged
      over the bags still boosting.

    The starting keys are:

    | Key | Description |
    |---|---|
    | `n_trees` | The ceiling on boosting rounds. Every fit stops early within it. Required. |
    | `max_interaction_order` | The most features one table can couple |
    | `n_bags` | The number of bagged fits. Each boosts on its own and stops at its own best round. |
    | `interaction_gain_hurdle` | The hurdle a split must clear to bring another feature into a tree, which is how an interaction starts. `0` removes the hurdle. |
    | `prune` | Whether t-boost prunes tables that do not improve its own held-out deviance |
    | `prune_main_effects` | Whether pruning may drop a main effect too |
    | `band_tolerance` | After pruning, t-boost merges the cells of each interaction table into bands. This sets how far the banding may move the predictions. |
    | `graduate` | Whether t-boost smooths the pruned tables along their numeric features (Whittaker-Henderson graduation). It needs `prune`. |

    **Parameters JSON** also accepts `learning_rate`, `lambda_`, `max_depth`,
    `max_interaction_order`, `max_bin`, `min_data_in_leaf`, `min_sum_hessian_in_leaf`,
    `min_split_gain`, `l1_leaf`, `path_smooth`, `colsample_bytree`, `subsample`, `n_bags`,
    `bag_subsample`, `validation_fraction`, `early_stopping_rounds`,
    `early_stopping_adaptive`, `leaf_refine_steps`, `interaction_gain_hurdle`, `prune`,
    `prune_se_rule`, `prune_n_folds`, `prune_min_stability`, `prune_main_effects`, `band_tolerance`, `graduate`, `cat_smooth`,
    `cat_min_data_per_group` and `cat_direct_max_levels`. t-boost checks their values itself
    when training starts.

    **Offset.**

    - Under Poisson, Gamma or Tweedie the offset is an exposure: the model learns a rate and
      scores the rate times the offset.
    - Under RMSE the offset is added to the prediction as it is.
    - Logloss takes no offset.

    CrossEntropy is not available.

    **Values at scoring.**

    - A categorical value the model never saw never fails. Examples are a make that only
      appears in the validation rows, or one that arrives after training. t-boost scores it
      in its pooled rare level, like the levels too thin to model alone. On a feature where
      nothing was pooled, it scores in the default level.
    - t-boost scores numeric features as 32-bit floats.

    **Model file.** The `.tboost` file is t-boost's own JSON model with Haute's record in
    its metadata, so it describes its own inputs and offset, and plain t-boost (0.8 or
    later) can read it too.

??? info "EBM parameters"
    An Explainable Boosting Machine is a sum of one learned shape per feature plus chosen
    pairwise interactions, so the model is readable term by term.

    EBM never stops early. Every fit trains on its own training rows only, for exactly
    `max_rounds` rounds; validation rows never enter an EBM fit. `max_rounds` is required:
    training is blocked until it is a positive whole number.

    **Parameters JSON** also accepts `learning_rate`,
    `interactions`, `max_bins`, `max_interaction_bins`, `min_samples_leaf`, `min_hessian`,
    `max_leaves`, `smoothing_rounds`, `interaction_smoothing_rounds`, `greedy_ratio`,
    `cyclic_progress`, `reg_alpha`, `reg_lambda`, `max_delta_step`, `gain_scale`,
    `min_cat_samples`, `cat_smooth` and `missing`.

    `interactions` is either a count (EBM picks up to that many of the strongest pairs) or
    a list of feature pairs; the **FEATURES** pane's **Pairwise interactions** section sets
    it for you.

    An `.ebm` file loads only under the exact version of `interpret-core` (the package the
    EBM comes from) that trained it, which the file records. If a different version is
    installed, for example after an upgrade, the file is refused with a message naming
    both versions. Train the model again, or install the version the file records.

### Tune parameters

Every family except the GLM can tune its parameters. Haute tries a limited number of parameter combinations (trials) and scores each one on the validation rows set in the **SPLIT** pane.

Choosing **Tune parameters** hides **Parameters JSON**, ticks **Refit on
training + validation** in the **SPLIT** pane (tuning requires the refit; t-boost has no
refit) and shows:

- A note saying whether a test set is held out during tuning, with **Review split →**. When
  none is, it reads **No test set is reserved. Reserve one in Split for an independent
  evaluation.**
- The fit budget, in the **TRAIN** pane's words. For example, 20 trials over 5
  cross-validation folds show **101 total fits: 100 tuning fits + 1 final fit**. t-boost's
  last fit is **1 winning validation fit**, since it is never refit.
- **Trial count**: how many trials to run, from 5 to 50 (20 to start). Trial zero is always
  your current fixed parameters, so the search must beat the model you would otherwise
  train.
- **Seed**: the sampler's seed (42 to start).
- **Selection metric**: the metric that picks the winner, from the metrics switched on in
  the **TARGET** pane (the first of them to start).
- **Search space JSON**: the values to search, keyed by the family's own parameter names.
  It starts from a small family-specific search: CatBoost `depth`, `learning_rate` and
  `l2_leaf_reg`; XGBoost `max_depth`, `eta` and `lambda`; LightGBM `num_leaves`,
  `learning_rate` and `min_data_in_leaf`; t-boost `learning_rate`,
  `max_interaction_order` and `lambda_`; EBM `max_rounds`, `learning_rate` and
  `interactions`.

**Search space JSON** is a JSON object with one entry per parameter to search:

```json
{
  "depth": [4, 6, 8, 10],
  "learning_rate": [0.01, 0.03, 0.05, 0.1, 0.2],
  "grow_policy": ["SymmetricTree", "Depthwise"],
  "min_data_in_leaf": {
    "choices": [10, 25, 50, 100],
    "when": {"grow_policy": ["Depthwise"]}
  }
}
```

- An ordinary entry lists every candidate value directly. Values keep their JSON type, so the family's library receives numbers, strings, or Booleans exactly as written.
- A conditional entry uses `{"choices": [...], "when": {...}}` instead, as `min_data_in_leaf` does above. It is searched only in trials where each parameter named under `when` has one of the values listed for it. Above, `min_data_in_leaf` is searched only when `grow_policy` is `Depthwise`. The parameter named can be another entry in the search space or one of the node's fixed parameters.

Haute rejects:

- unknown fields
- a list that does not hold two to fifty values, all different and all finite
- invalid conditions, and conditions that depend on each other in a loop
- keys Haute owns, such as a tree family's round budget, loss/objective, device, threads, callbacks, write directories, or random seed

Training is blocked until tuning is complete:

- 5–50 trials
- a selection metric
- a search space of 1 to 32 entries
- at most 200 tuning fits in total: the trial count times the validation fits each trial runs

What a tuned run does:

1. It needs holdout validation or cross-validation, set in the **SPLIT** pane.
2. It evaluates every trial in turn with a deterministic seeded sampler.
3. It refits the selected parameters once on all development data (the training and validation rows together):
    - A tree family refits with the winner's validation-weighted round count (the **final tree count**), which [The SPLIT pane](#the-split-pane) explains.
    - An EBM refits with the winner's `max_rounds` unchanged.
    - t-boost is not refitted. After the trials it runs one fit that reproduces the winning trial's holdout fit exactly from the winning parameters, and publishes that fit.
4. It then evaluates the test set once, when there is one.

Choosing **Fixed parameters** again turns tuning off.

## The SPLIT pane

The **SPLIT** pane decides which rows the model is trained, validated and tested on. It
separates three roles:

- **Development data** is every row outside the test set: the training and validation rows together. It is used for model selection and the final refit.
- **Validation data** is the part of the development data that candidate settings are scored on: a holdout validation set or cross-validation folds. You can also choose no validation.
- An optional **test set** remains unseen until model selection is complete and is evaluated exactly once.

| Field | What it does |
|---|---|
| **Row limit** | Trains on a seeded random sample of at most this many rows. The sample depends on the order the pipeline delivers the rows in (see below). Blank (**All rows**) uses every row. |
| **Split strategy** | **Random split** (the default), **Group split** or **Time-based split**. |
| **Group column** | Group split: the column whose rows must stay together, such as a customer, policyholder, household, or claim identifier. |
| **Date column** | Time-based split: the date the split boundaries apply to. |
| **Validation strategy** | **Holdout validation** (the default), **Cross-validation** or **No validation**. |
| **Validation set (%)** | Holdout validation with a random or group split: the share of source rows held out, above 0 and below 100 (20 to start). |
| **Validation starts** | Holdout validation with a time-based split: rows from this date on form the validation set. |
| **Fold count** | Cross-validation: from 2 to 10 folds (5 to start). With a time-based split the folds use an expanding window. |
| **Refit on training + validation** | Holdout validation only, ticked by default: refits the final model on all development rows. More under the table. |
| **Test set (%)** | Random or group split: the share of source rows reserved as the test set, from 0 (no test set) to below 100. |
| **Test starts** | Time-based split: rows from this date on form the test set; leave it blank for none. |

**Refit on training + validation**:

- Untick it to keep the one model trained on the training rows during validation, with no second fit. Without a test set, its diagnostics are then labelled as validation diagnostics.
- Cross-validation and no validation always perform their final fit.
- Tuning requires the refit, so the box is ticked and locked while **Tune parameters** is on.
- A t-boost node has no box: its early-stopped validation fit is always the model.

What the final refit uses, when there is one:

| Family | Final refit (when refitting) |
|---|---|
| CatBoost, XGBoost, LightGBM | Validation-weighted round count: the median of the validation fits' best rounds, weighted by each fit's validation rows, and never above the round budget |
| t-boost | Never: the early-stopped validation fit is the model |
| EBM | Winning `max_rounds`, unchanged |
| GLM | Same settings |

Above the strategies, a bar shows the **Target allocation** of training, validation and test
rows. Once the split settings are complete and the pipeline's rows can be counted, it becomes
the **Exact allocation**: the planned development and test row counts and the range of
training and validation rows per fit. A time-based split shows **Awaiting preview** until the
counts arrive.

How the strategies split the rows:

- **Random split**: classification is stratified by the target; regression is seeded but
  unstratified. Every requested partition must contain rows.
- **Group split**: the planner assigns complete groups while balancing row counts, so rows
  for the same entity never appear in different partitions. The group column is kept as
  split metadata and is not offered as a feature.
- **Time-based split**: explicit date boundaries, and a later date never appears in a
  validation fit's training data. Equal dates always stay together; null or invalid dates
  fail with an actionable error.

Every strategy puts the same rows in the same sets on every run, whatever order the rows arrive in. The samples the charts draw from are the same on every run too.

A **Row limit** sample is the exception: it depends on the order the pipeline delivers the rows in. If a step before the node leaves row order to Polars, such as an [Edge Join](edge-join.md) with **MAINTAIN ORDER** set to **None**, the sample can hold different rows from one run to the next.

With **No validation**, Haute performs one final fit and tuning is unavailable.

When the split cannot be used, the pane shows the reason:

- **Validation and test must total below 100% so training retains some rows.**
- **Validation must start before the test set.**
- **Complete the split settings: split strategy, validation strategy, and required group/date fields.**

## The TRAIN pane

**Run summary** lists what will train:

- **Model**: the family and loss.
- **Target**.
- **Inputs**: the feature count.
- **Categorical encoding**: CatBoost with categorical features.
- **Evaluation**: the validation strategy and the allocation.
- **Fit budget**: the total fits and, for a cross-validated GLM penalty, the internal folds each fit uses.
- **Compute**: **CPU** or **GPU (CUDA)**.

### GPU training

Which families can train on a GPU:

- CatBoost trains on a GPU when its **GPU training** box is ticked.
- XGBoost trains on an NVIDIA GPU when its **GPU training** box is ticked. The box names the device once the server has found one.
- LightGBM, t-boost, EBM and the GLM train on the CPU only.

For CatBoost and XGBoost alike:

- Before launch, Haute estimates the GPU memory the data needs and refuses a job that does not fit.
- Switching the device marks the last result as out of date.

XGBoost on a GPU:

- **Set-up.** Haute installs XGBoost's CPU-only build, so XGBoost trains on the CPU with no extra setup. GPU training is an optional extra: if you want it, run `haute gpu-setup` once in the project (see [Installing Haute](../../getting-started/installing-haute.md#xgboost-gpu-training)) and restart `haute serve`. Until the server can train on a CUDA GPU, the XGBoost box is disabled and says why.
- **No silent fallback.** XGBoost never falls back to the CPU silently. A GPU training request fails before the fit when no GPU can be used, and fails afterwards if XGBoost trained somewhere else; nothing is saved in either case.
- **What is recorded.** The run summary shows **GPU (CUDA)** and the result's fit evidence records the device used (for example `cuda:0`).
- **Scoring.** A GPU model is saved for CPU scoring, so it scores the same in every deployment, including ones with only the CPU build.
- **A different model.** A GPU fit is a different model from a CPU fit with the same settings: XGBoost's device algorithm finds different splits, so the predictions differ.

### Memory estimate

Before training, the pane estimates the RAM the data needs (**Estimating dataset size...**
while it counts). How the estimate is made:

- Haute reads the source files' metadata (row count, column count, file size) without loading any data. It uses this to estimate how much memory the full training run will need.
- The estimate comes from measurements of training jobs of the same model family: a fixed amount for the library and the job, plus an amount for each row.
- The estimate works on Windows, macOS, and Linux. If you're training on a GPU, it checks GPU memory as well.

What the pane shows:

- **Dataset fits in memory** shows the **Source rows**, the **Est. training RAM** and the
  **Available RAM** (and, for a GPU fit, **Est. GPU VRAM** against the **GPU VRAM** free).
- **Will downsample** means the estimate exceeds the computer's available memory, so the data would not fit. Training uses a seeded random sample of rows capped at a limit that fits, shown as **Training rows**. The result records the downsampling, and the run tells you it did: "Dataset downsampled to ... rows to fit in available RAM". A **Row limit** you set in the **SPLIT** pane still applies when it is lower.
- **Will train in chunks** replaces **Will downsample** for a GLM, and for XGBoost on the CPU:
    - The model trains on every row, reading them from disk instead of holding them in memory.
    - It gives the same model, to the last digit, as fitting them in memory.
    - It takes longer, because the rows are read again from disk.
    - **Est. in-memory RAM** is what fitting in memory would have needed.
    - The result, the model card and the MLflow run record the fit mode and, for a GLM, the number of passes.
- **Row count not proven** appears when the data passes through a join that does not check whether its keys can repeat. Such a join could return many more rows than went in. The pane names each such join, says it does not validate its join keys, and shows the upper bound instead of a verdict, with an **Open "…"** button for each.
    - On an [Edge Join](edge-join.md), that is **VALIDATE** left at **Not set**, or set to **m:m**. Set it to **m:1**.
    - On a [Transform](transform.md)'s **Join another input** step, it is **Check key cardinality** left at **no check**, or set to **many to many**. Set it to **many to one**.
    - Either setting tells Haute that each key appears at most once in the table being joined in, and the run fails if it doesn't. A left or inner join then returns no more rows than the table it joins into (an Edge Join's dominant input). A right or full join also keeps the joined-in table's rows that have no match, so it returns no more rows than the two tables together.
- **Memory estimate unavailable** appears when the rows or columns reaching the node cannot
  be known before it runs, for example when the source sizes cannot be read from metadata. Haute reports the estimate as unavailable rather than guessing.

A GLM can also train in chunks when the pane said **Dataset fits in memory**. The estimate cannot see how many levels each categorical feature has, and a GLM's memory grows with them, so the job counts the levels when training starts. If fitting in memory would not fit the memory it has, it trains in chunks instead and gives the same model. The result records the fit mode it used.

When a GPU fit would need more memory than the GPU has free, the pane says so and suggests
selecting the CPU or reducing rows or features.

### Training

- **Train Model** (or **Tune & Train** while tuning is on) trains the model. While Haute
  collects the data the button reads **Preparing training data...**; then it shows the
  progress message. If anything blocks training, a **Complete before training** list names
  each problem with a **Go to …** link to the pane that fixes it.
- **Cancel training** stops a run in progress.
- While a CatBoost, XGBoost, LightGBM or t-boost model trains, the pane draws its loss curve live:
    - It draws every fit in the run: each validation fit, cross-validation fold and tuning trial, then the final fit.
    - Each fit starts a fresh chart whose axes are set from its first round: rounds from 0 to the fit's round budget, and loss from 0 to a little over the starting loss, so the curve fills in as the fit trains.
    - A tuned run also shows the trial and fold it is on and the best objective so far.
    - t-boost's bags boost side by side, so its live curve is the mean of each bag's latest deviance; the **Loss** tab draws the exact per-round bag mean once it finishes.
- **Config changed since last training** appears when you change a training setting after
  training, with **Re-train** to train again.

A finished run shows **Model trained - results in preview panel below**; a failed or
cancelled run shows **Training failed** or **Training cancelled** with the reason.

[Reading a Training Result](reading-a-training-result.md) describes the tabs of the results panel.

## The EXPORT pane

The **EXPORT** pane acts on the node's last completed training result. Nothing is logged or
saved automatically. Both actions stay disabled until the model has been trained and while a
new training run is in progress (**Training is running - export is available when it
completes.**). If you change training settings after training, the pane warns **Training
settings changed since this model was trained. Exports use the last trained model.**

A training result keeps its own files, published together: the model, feature contract, evaluation plan, results and report, and the optional tuning plan, trials and report. A later training run never changes what an earlier result exports. MLflow logging attaches the same evidence and selected final parameters to one final run.

### MLFLOW LOGGING

| Field | What it does |
|---|---|
| MLflow destination | **Databricks**, **MLflow server** or **Local folder** (the default, the project's local MLflow folder). A remote that is not configured is greyed out, and clicking it opens MLflow settings instead. A node keeps its choice even when other destinations are configured later. |
| **Experiment path** | The MLflow experiment the run is logged into. On Databricks it is a workspace folder path; on an MLflow server or local folder it is a plain name. Leave it blank to use the default shown in the box: the node's name, or `/Shared/haute/<node name>` on Databricks. |

- **Log run to MLflow** logs the run. If the chosen destination is unavailable, the pane says
  why with a **Configure MLflow** link. If the destination cannot be reached or rejects its
  credentials, the pane shows why with **Test connection in MLflow settings**, and nothing is
  logged anywhere else instead.
- After a log, the pane shows **Last logged to …** with **Open run**, and the button becomes
  **Log again**. Logging a result that is already logged asks first
  (**Log as a new run** or **Cancel**) and creates a new run.
- If a log fails because the response never arrived, **Retry** repeats the same log rather
  than risking a duplicate run.

Every logged run has the same layout, so that a separate process outside Haute can find it, compare it and promote it (see the note below). Haute calls this layout its candidate-run contract. A run carries:

- tags such as `haute.node_id`, `haute.trained_at` and `haute.evaluation_plan_sha256`
- metrics named by evaluation set (`final_test_gini`, `development_gini`, `selection_gini_mean`)
- the model, feature contract and evaluation evidence, attached as the run's files (MLflow calls them artifacts)

!!! note "Registering and promoting models"
    Haute logs candidate runs but never registers a trained model. Registering a run in the MLflow model registry, and promoting it (for example after comparing it with the current champion and moving an alias), is a separate process outside Haute. A [Model Scoring](model-score.md) node can then load the registered version or alias, or score a logged run directly.

### MODEL FILE

**FILENAME OR PATH** chooses where **Save model to file** writes a copy of the trained model and its feature contract. It works the same way a Data Output writes a file: type a name or pick a file.

- A bare filename saves in the pipeline folder's `files/models/`, where Commit versions it ([Project Files](../project-files.md)).
- Paths are relative to the project root.
- The model's extension is added if you leave it off. It goes by family: `.cbm` for CatBoost, `.ubj` for XGBoost, `.lgbm` for LightGBM, `.tboost` for t-boost, `.ebm` for an EBM and `.rsglm` for a GLM.

The pane:

- shows the **Destination:** before you save
- refuses an extension that does not match the model format
- asks before replacing a file that already exists (**Replace existing file**)
- shows, after saving, where the model and its **Feature contract** went

The pane remembers where the result was last logged and saved, including after you reload
the page while the server still holds the training result. After a server restart the pane
says the result is no longer available and asks you to train again.

??? note "A Model Training node inside a submodel"
    When the node is in a [submodel](submodel.md) that has [instances](instances.md), the owner and each instance train on their own connected data. Each result keeps its own model, feature contract and evaluation files, and training one occurrence does not replace another's. Artifact filenames use the node's executable name, with the occurrence prefix for an instance, unless the pipeline file names the model (see **In the pipeline file**).

A worked example, a Poisson claim-frequency GLM with an exposure offset, is on [Training a GLM](training-a-glm.md#example).

??? note "In the pipeline file"
    The node's settings are stored in a JSON sidecar, `config/model_training/<node name>.json`,
    which the pipeline's `.py` file names in the node's decorator:
    `@pipeline.modelling(config="config/model_training/<node name>.json")`.

    | Setting in the editor | Stored as |
    |---|---|
    | **Select algorithm** | `algorithm`: `"catboost"`, `"xgboost"`, `"lightgbm"`, `"tboost"`, `"ebm"` or `"glm"` |
    | **Target column** | `target` |
    | **Objective** | `loss_function` (the loss name, for example `"Poisson"`), and `task`: `"regression"` or `"classification"` |
    | **Variance power** (tree, t-boost and EBM Tweedie) | `variance_power` |
    | **Positive class** | `positive_class` (a Boolean, an integer or a string label) |
    | **Weight column (optional)** | `weight` |
    | **Offset column (optional)** | `offset` |
    | **Metrics** | `metrics`: `"gini"`, `"rmse"`, `"mae"`, `"mse"`, `"r2"`, `"auc"`, `"logloss"`, `"poisson_deviance"`, `"tweedie_deviance"`, `"gamma_deviance"` |
    | Feature tick boxes | `feature_columns` (the ticked columns; tree, t-boost and EBM families) |
    | **Monotonicity** | `monotone_constraints`, a map of column to `-1` or `1` (tree, t-boost and EBM families) |
    | **Pairwise interactions** | `params.interactions` (EBM) |
    | **Parameters JSON** | `params` |
    | **Tune parameters** | `tuning` (absent while **Fixed parameters** is chosen) |
    | **Row limit** | `row_limit` |
    | **SPLIT** pane | `evaluation` (see below) |
    | **Refit on training + validation** | `refit_on_development` (absent means ticked) |
    | **GPU training** (CatBoost) | `params.task_type`: `"GPU"` |
    | **GPU training** (XGBoost) | `device`: `"gpu"` (absent means CPU) |
    | MLflow destination | `mlflow_destination`: `"databricks"` or `"server"`; absent for the local folder |
    | **Experiment path** | `mlflow_experiment` (absent or blank uses the default) |
    | **FILENAME OR PATH** | `model_export_path` |
    | **Family** (GLM) | `family`: `"gaussian"`, `"poisson"`, `"quasipoisson"`, `"binomial"`, `"quasibinomial"`, `"gamma"`, `"tweedie"` or `"negbinomial"` |
    | **Link Function** (GLM) | `link`: `"identity"`, `"log"` or `"logit"`; blank for the canonical link |
    | **Variance power** (GLM Tweedie) | `var_power` |
    | **Dispersion theta** (GLM) | `theta` |
    | **Intercept** (GLM) | `intercept` (defaults to true) |
    | Term cards (GLM) | `terms`, a map of term name to term spec |
    | Interaction cards (GLM) | `interactions`, a list of cards |
    | **Regularization** (GLM) | `regularization`: `"ridge"`, `"lasso"` or `"elastic_net"`; absent for **None** |
    | **Penalty**, **Alpha** (GLM) | `alpha`: a positive number fixes the penalty; absent or 0 cross-validates it |
    | **Folds**, **Selection rule** (GLM) | `cv_folds` (2 to 20), `cv_selection` (`"min"` or `"1se"`) |
    | **L1 ratio** (GLM) | `l1_ratio` |
    | **Maximum iterations**, **Tolerance** (GLM) | `max_iter`, `tol` |
    | **Robust standard errors** (GLM) | `robust_standard_errors`: `"HC0"`, `"HC1"`, `"HC2"` or `"HC3"` |

    These keys have no editor control:

    | Key | What it does |
    |---|---|
    | `name` | Names the training artifacts; when absent, uses the node's executable name, including its instance prefix. |
    | `feature_weights` | CatBoost feature weights. |
    | `fold_column`, `id_columns` | Columns kept as training metadata rather than features. |
    | `output_dir` | Where scripted training writes its files (`files/outputs` by default). Editor training keeps files with the job until you export them. |
    | `cv_seed` | The GLM penalty's cross-validation seed; the editor writes 42 when you choose a regularisation. |
    | `evaluation.seed` | The split seed; the editor writes 42. |
    | `evaluation.validation.window` | `"expanding"` for time-based cross-validation; the editor sets it. |

    `feature_columns` and `monotone_constraints` apply to the tree, t-boost and EBM
    families (`feature_weights` to CatBoost only) and are ignored for a GLM, whose features
    are its terms and interaction factors. A node file with the removed `exclude` key is
    refused when the pipeline loads; list the features in `feature_columns` instead.

    **Evaluation.** Every node has one versioned `evaluation` object. The retired top-level
    `split` and `cross_validation` fields are not accepted. A random split reserving 20% of
    source rows as a test set, with five validation folds, then one refit on all development
    rows:

    ```json
    {
      "evaluation": {
        "schema_version": 1,
        "strategy": "random",
        "seed": 42,
        "test": {"size": 0.2},
        "validation": {"method": "cross_validation", "fold_count": 5}
      }
    }
    ```

    A group split uses `"strategy": "group"` with a `group_column`, and a time-based split
    uses `"strategy": "temporal"` with a `date_column` and date boundaries, for example
    `"test": {"start": "2025-01-01"}`. Fractions are source-relative numbers from 0
    (inclusive) to 1 (exclusive). The `validation` shapes are:

    | Shape | Behaviour |
    |---|---|
    | `{"method": "none"}` | No candidate validation; perform one final fit. Tuning is unavailable. |
    | `{"method": "single", "size": 0.2}` | One random or group validation fit using a source-relative fraction. |
    | `{"method": "single", "start": "2024-07-01"}` | One time-based validation fit at an explicit boundary. |
    | `{"method": "cross_validation", "fold_count": 5}` | Two to ten random or group validation fits. |
    | `{"method": "cross_validation", "fold_count": 5, "window": "expanding"}` | Two to ten expanding time-based validation fits. |

    **Tuning.** `trial_count` includes the baseline and must be 5–50; total trial-validation
    fits may not exceed 200. A search entry is either a list of values or a conditional
    entry:

    ```json
    {
      "tuning": {
        "schema_version": 1,
        "trial_count": 20,
        "seed": 42,
        "metric": "gini",
        "search_space": {
          "depth": [4, 6, 8, 10],
          "learning_rate": [0.01, 0.03, 0.05, 0.1, 0.2],
          "grow_policy": ["SymmetricTree", "Depthwise"],
          "min_data_in_leaf": {
            "choices": [10, 25, 50, 100],
            "when": {"grow_policy": ["Depthwise"]}
          }
        }
      }
    }
    ```

    **GLM terms and interactions.** GLM settings sit directly on the node config, not inside
    `params`. The example on [Training a GLM](training-a-glm.md#example) is stored as:

    ```json
    {
      "algorithm": "glm",
      "task": "regression",
      "target": "claim_count",
      "offset": "exposure",
      "family": "poisson",
      "terms": {
        "driver_age":   { "type": "bs", "df": 5 },
        "vehicle_age":  { "type": "linear", "monotonicity": "decreasing" },
        "area":         { "type": "categorical", "reference": "urban" }
      },
      "interactions": [
        { "factors": ["driver_age", "area"], "specs": {"driver_age": {"type": "linear"}, "area": {"type": "categorical"}}, "include_main": true }
      ],
      "intercept": true,
      "regularization": "ridge",
      "cv_folds": 5,
      "cv_selection": "min",
      "cv_seed": 42
    }
    ```

    A native term is keyed by the column it fits; an `"expression"` term
    (`{"type": "expression", "expr": "age ** 2"}`) or a second encoding
    (`{"type": "frequency_encoding", "variable": "area"}`) is keyed by a name that is not a
    column. Term types are `linear`, `categorical`, `bs`, `ns`, `ms`, `target_encoding`,
    `frequency_encoding` and `expression`; spline settings are `df`, `degree`, `k`, `knots`
    and `boundary_knots`, categorical settings `reference` and `levels`, target-encoding
    settings `prior_weight` and `n_permutations`, and `monotonicity` is `"increasing"` or
    `"decreasing"`. An interaction has `factors` (two or more columns), `include_main`,
    optional per-feature `specs`, and `encoding`: absent for **Product**, or
    `"target_encoding"` or `"frequency_encoding"`:

    ```json
    {
      "factors": ["brand", "region"],
      "encoding": "target_encoding",
      "include_main": false
    }
    ```

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `name` | text | The model's name, used for its run and exported file. |
    | `target` | text | The column the model predicts. |
    | `weight` | text | The column weighting each row, such as exposure. |
    | `feature_columns` | list of text | The columns the model trains on. |
    | `algorithm` | text | The model family: `catboost`, `glm`, `xgboost`, `lightgbm`, `ebm` or `tboost`; CatBoost when absent. |
    | `task` | `"regression"` or `"classification"` | Whether the model predicts a value or a class. |
    | `params` | map of text to any JSON value | The family's own parameters, by name. |
    | `evaluation` | map of text to any JSON value | How the model is evaluated: the holdout or cross-validation split. |
    | `tuning` | map of text to any JSON value or `null` | Hyperparameter tuning settings; `null` or absent trains with `params` as set. |
    | `refit_on_development` | `true` or `false` | Whether the final model is refit on all development rows (`true`, the default) or keeps the holdout fit. |
    | `metrics` | list of text | The evaluation metrics reported. |
    | `mlflow_experiment` | text | The MLflow experiment a logged run goes to. |
    | `output_dir` | text | The folder a trained model is written to. |
    | `model_export_path` | text | The Export pane's file path; empty or absent uses the default. |
    | `row_limit` | whole number or `null` | The most rows trained on; `null` trains on every row. |
    | `terms` | map of text to any JSON value | For a GLM, each feature's term: linear, categorical, a spline or a banded factor. |
    | `family` | text | For a GLM, the error distribution, such as `poisson` or `gamma`. |
    | `link` | text | For a GLM, the link function, such as `log`. |
    | `offset` | text or `null` | For a GLM, the offset column; `null` for none. |
    | `interactions` | list of map of text to any JSON value | For a GLM, interaction terms between features. |
    | `regularization` | text or `null` | For a GLM, the penalty: `ridge`, `lasso` or `elastic_net`; empty or `null` for none. |
    | `alpha` | number or `null` | For a GLM, the penalty strength; `null` chooses it by cross-validation. |
    | `l1_ratio` | number | For an elastic-net GLM, the share of the L1 penalty, from 0 to 1. |
    | `cv_folds` | whole number | For a GLM, the cross-validation folds that choose the penalty strength (2 to 20). |
    | `cv_selection` | `"min"` or `"1se"` | For a GLM, which cross-validated strength is chosen: the minimum or one standard error above it. |
    | `cv_seed` | whole number | For a GLM, the seed of the cross-validation split. |
    | `max_iter` | whole number or `null` | For a GLM, the most solver iterations; `null` takes the solver's default. |
    | `tol` | number or `null` | For a GLM, the solver's convergence tolerance; `null` takes the solver's default. |
    | `robust_standard_errors` | `"HC0"` or `"HC1"` or `"HC2"` or `"HC3"` or `null` | For a GLM, the robust standard error type; `null` for model-based errors. |
    | `intercept` | `true` or `false` | For a GLM, whether the model has an intercept. |
    | `var_power` | number or `null` | For a Tweedie GLM, the variance power (1 to 2); `null` when not set. |
    | `theta` | number or `null` | For a negative binomial GLM, the dispersion; `null` when not set. |
    | `loss_function` | text or `null` | The loss trained on, from the family's own losses; `null` takes the task's default. |
    | `variance_power` | number or `null` | For a Tweedie loss, the variance power; `null` when not set. |
    | `monotone_constraints` | map of text to whole number or `null` | For each constrained feature, `1` (increasing) or `-1` (decreasing); `null` for none. |
    | `feature_weights` | map of text to number | For each weighted feature, its weight in feature selection. |
    | `fold_column` | text | The column assigning rows to cross-validation folds. |
    | `id_columns` | list of text | Columns identifying rows, kept with the predictions but never trained on. |
    | `mlflow_destination` | `""` or `"databricks"` or `"server"` | The MLflow server or Databricks workspace a run is logged to; empty or absent is the local folder. |
    | `positive_class` | text or number or `true` or `false` | For a binary classifier, the label trained as positive; `true` or `1` when absent. |
    | `device` | `"cpu"` or `"gpu"` | For XGBoost, whether it trains on the CPU or a GPU; the CPU when absent. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Training a GLM](training-a-glm.md)  - a GLM's own panes, with a worked example
- [Reading a Training Result](reading-a-training-result.md)  - the tabs of a finished result
- [Model Scoring](model-score.md)  - to score data with your trained model
- [Execution Strategy](../execution-strategy.md)  - how training data is collected and diagnosed
