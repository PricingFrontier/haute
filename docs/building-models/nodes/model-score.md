# Model Scoring

The Model Scoring node loads a trained model, checks your data against the features the model was trained on, and adds its predictions, with no scoring code to write. The model is cached, and reloaded when its file changes.

!!! note "What is MLflow?"
    MLflow is an open-source platform for tracking model experiments and storing trained models  - think of it as version control for models. If your team has set up MLflow (or uses Databricks, which includes it), your trained models are stored in a model registry where they can be loaded by version.

!!! info "When to use"
    - Your models are managed in MLflow with versioning and a model registry.
    - Your model is a file in the project, saved with Model Training's **Save model to file** or handed over by a colleague.
    - You want the model's features checked and the model cached for you.

This node takes a single input. It outputs the input rows with the prediction added as a new column (two columns for a classification model).

## The CONFIG tab

The **INPUT** strip at the top names the connected input; its **×** removes the connection.

**MODEL SOURCE** chooses how the model is found:

- **Experiment Run**: one specific training run, picked by experiment. Useful during development, before a model is registered.
- **Registered Model** (the default): a named, versioned model in the registry. This is the most common setup.
- **Model file**: a model file in your project folder.

!!! warning "Check where a LightGBM model came from"
    Use a model from a training run you trust. Check who can replace the file in your project or the artifact in MLflow. A model can score successfully and still corrupt memory when [Price Tracing](../price-tracing.md) asks LightGBM for feature contributions. This affects [LightGBM through 4.7.0](https://github.com/advisories/GHSA-fhjh-xqqj-cjf5).

Below it, for **Experiment Run** and **Registered Model**, the destination buttons choose where the node browses for and loads the model:

- **Databricks**
- **MLflow server**
- **Local folder** (the default): the project's local MLflow folder

A remote that is not configured is greyed out, and clicking it opens MLflow settings instead. Switching destination clears the chosen model and says **Selection cleared - run and model identifiers are not portable across destinations.**

A **Model file** has no destination buttons, because the file is read from the project, not from MLflow.

With **Experiment Run**:

| Field | What it does |
|---|---|
| **EXPERIMENT** | The MLflow experiment to browse (**Select an experiment...** until you choose). |
| **RUN** | A finished run in that experiment that holds a model, at its top level, one folder down, or as an [MLflow pyfunc model](#models-trained-outside-haute) folder. An experiment without one shows **No finished runs with a model artifact in this experiment yet.** |
| **RUN ID** | The chosen run's ID. You can also paste one here. |
| **ARTIFACT PATH** | The model's path inside the run (for example `model.cbm`). Picking a run that holds one model fills it in. A run that holds several leaves it empty, and the node's error names the models so you can type the one to score. |

With **Registered Model**:

| Field | What it does |
|---|---|
| **MODEL NAME** | The registered model, from the destination's registry (**Select a model...** until you choose). With an empty registry the pane says **No registered models yet - haute logs training runs; your promotion process registers them.** |
| **VERSION** | **latest** (the default), an alias such as **@champion → v3**, or a version, listed as `v3` with its status and description. |

!!! tip "Following an alias"
    If your promotion process moves an alias such as `champion` to each newly approved version, pick the alias in the **VERSION** list (it shows as `@champion → v3`). The node then always scores the version the alias targets. Deploying records which version the alias pointed to at deploy time.

For both MLflow sources:

- A registered version scores the file it was registered from. Under MLflow 3, a version registered as `runs:/<run>/model` is registered from a logged model, not a file. The node then scores the model file that run holds; every Haute training run logs one beside the logged model.
- Each time you preview, run the pipeline or deploy, Haute asks MLflow what the training run holds now. So a model file logged again over the same path is the one that scores.
- The model is downloaded only when its file changed.
- A deployment carries the model file itself: the deployed app never reads MLflow.

With **Model file**:

| Field | What it does |
|---|---|
| **MODEL FILE** | The model file, chosen in the file browser, which lists only model files: `.cbm`, `.ebm`, `.lgbm`, `.rsglm`, `.tboost` and `.ubj`. Once a file is chosen, **change** opens the browser again. |

Under the file the panel shows what it found: the kind of model, its features, its offset (or **none**) and the feature contract it scores with. A file the node cannot score shows the reason here instead, the same message the preview would give.

Then, for every source:

| Field | What it does |
|---|---|
| **TASK** | **Regression** (the default) or **Classification**. |
| **OUTPUT COLUMN** | The name of the prediction column. Defaults to `prediction`. |

### Task type

Use **Regression** when your model predicts a number (frequency, severity, premium). Use **Classification** when your model predicts a category or probability (e.g. likelihood of claim, fraud detection).

A classification model also adds an `<output column>_proba` column (for example `prediction_proba`) beside the predicted class: the probability of the positive class, which is usually what you use downstream. It appears when the model can produce probabilities. The panel reminds you of the extra column when **Classification** is chosen.

Where the task comes from depends on the model:

- **A run logged by Haute's Model Training node** records its task. When you pick such a run or registered version, **TASK** shows it read-only with **Task recorded by the training run.**
- **A model file** records its task too, in the feature contract beside it or, for an XGBoost, LightGBM or t-boost file, in the file itself. The panel shows it with **Task recorded with the model.**
- **A model logged elsewhere** may not record one, so you choose the task yourself.

If the node's task and the recorded one disagree, the panel warns and offers a button to use the recorded task. Either way, scoring a model as the wrong task fails with an error naming the task it was trained for.

## The TRANSFORM tab

The **TRANSFORM** tab adds optional steps that run on the node's result, here the scored rows with the prediction in the output column; see [Steps on other nodes](transform.md#steps-on-other-nodes).

## The COLUMNS tab

The **COLUMNS** tab chooses which output columns the node passes on; see [The node panel](index.md#the-node-panel).

## Example

Scoring a registered frequency model:

1. Connect the data to score to a Model Scoring node.
2. Leave the destination on **Local folder** (or choose where your registry lives) and **MODEL SOURCE** on **Registered Model**.
3. Choose `frequency_model` in **MODEL NAME** and leave **VERSION** on **latest**.
4. Set **OUTPUT COLUMN** to `predicted_frequency`. **TASK** shows **Regression**, recorded by the training run.

The preview shows your input rows with a new `predicted_frequency` column.

## What scoring checks

Scoring checks the input against the model's features before it runs:

- A missing feature, or a numeric column where the model expects a categorical one, fails with an error listing what is wrong, rather than predicting from mismatched data.
- A model with a [feature contract](#model-files) also refuses a column whose type differs from training, such as whole numbers where it was trained on decimals, with the same error a deployed pipeline gives.
- The order the input's columns arrive in does not matter.

A CatBoost, XGBoost, LightGBM, t-boost, EBM or GLM model from a run or the registry scores
with the feature contract its training run logged beside it, in the editor and when
deployed, so its input is checked against the features and types it was trained on. A
model whose run logged no contract, such as one trained outside Haute, scores against the
features its own file names.

How an offset is treated depends on its link:

- **An exposure offset** (one the model applies through a log link) is optional. A quote is priced for a full policy term, so a missing exposure column, or a row whose exposure is empty, scores as an exposure of one. An exposure of zero or less is still refused.
- **An additive offset**, such as a base premium the model adds to, is required: a missing column or an empty value fails, naming it.
- Haute treats every log-link offset as an exposure. If yours is a base premium applied through a log link, give it in every quote: one left out would be priced as a full policy term.

## Values the model was not trained on

A categorical value the model's training data never held, such as a new vehicle make or
region code, never stops scoring, and neither does a missing value in a column that had
none in training. Each model family scores the value its own way:

| Family | A value it was not trained on scores |
|---|---|
| t-boost | in its pooled rare level, like the levels too thin to model alone (the default level on a feature where nothing was pooled) |
| LightGBM | as a missing value. At LightGBM's default categorical settings that is also where its thinnest levels go |
| XGBoost | as a missing value |
| EBM | at zero, the average across the training data |
| CatBoost | as a category with no history |
| GLM | at the reference level for a categorical term (with any level **Levels** leaves out), and at the overall average for a target-encoding term |

A feature that often meets new values suits a family that pools rare levels (t-boost,
or LightGBM at its default settings) or a GLM target-encoding term.

## Model files

Model Scoring loads the native model a Model Training run logged or **Save model to file** wrote: CatBoost (`.cbm`), XGBoost (`.ubj`), LightGBM (`.lgbm`), t-boost (`.tboost`), EBM (`.ebm`) or GLM (`.rsglm`).

A model file scores with the feature contract saved beside it. The contract names the model's features, categories and offset.

- Haute looks for `<model name>.feature_contract.json`, or else `feature_contract.json` in the same folder. **Save model to file** writes the first.
- Keep the contract next to the model when you copy the model elsewhere in the project.
- XGBoost, LightGBM, t-boost and EBM files describe their own inputs and offset.
- A contract that describes a different loss from the one the model was trained with is refused rather than scored. This holds for CatBoost, XGBoost, LightGBM, t-boost and EBM models.

An EBM file also records the version of `interpret-core` (the package EBM comes from) it was trained with, and loads only under that version.

## Models trained outside Haute

From MLflow, Model Scoring also loads an MLflow pyfunc model: MLflow's general format, which can hold a model of any kind.

- A pyfunc model reads the inputs its signature names (the signature is the list of inputs saved with the model). An input the signature marks optional, such as the exposure of a model Haute logged, is used when your input has it.
- It must return one prediction per row, or a classifier's `pred_label` and `pred_proba`, which fill the prediction and `_proba` columns.

An XGBoost, LightGBM or t-boost model trained outside Haute scores too, from what its own file records:

- Save an XGBoost booster as `.ubj`.
- Save a LightGBM model's text as `.lgbm`.

A LightGBM or t-boost model from outside Haute scores with no offset. An XGBoost model must say whether it was trained with a margin (`base_margin`), because the file cannot tell, and XGBoost scores a model trained with a margin wrongly when it is given none. It then scores with the offset it declares. Before saving, run the line that matches:

| The model was trained | Run before saving |
|---|---|
| without a margin | `booster.set_attr(haute_offset="none")` |
| with log-exposure margins | `booster.set_attr(haute_offset="exposure:log")` |
| with additive margins | `booster.set_attr(haute_offset="premium:identity")` |

The text before the colon names the offset column in your data. A feature contract that declares the offset works too.

A model file from outside Haute cannot tell Haute two things, so check them yourself:

- **A missing-value marker other than an empty value.** An XGBoost model trained with `missing=-999` reads -999 in the input as a number, so prepare the input as you did for training.
- **A custom XGBoost objective.** XGBoost saves it under the name of a built-in one.

Compare a few of Haute's prices with your own before relying on them.

What cannot be scored:

- An EBM saved outside Haute is not read. Log it with MLflow's sklearn flavour instead, and it scores as an MLflow pyfunc model.
- A multi-class or ranking model.
- An XGBoost model saved without feature names.

A category the model never saw still scores; see [Values the model was not trained on](#values-the-model-was-not-trained-on).

CatBoost's file format does not record the offset a model was trained with, so the offset has to be declared:

- A model Haute trained carries the declaration: Haute writes the offset into the model's metadata.
- For any other CatBoost model, a feature contract can say whether the model was trained with an offset (its `offset_column` and `offset_link`: `log` for an exposure or `identity` for an additive term) or without one.
- A CatBoost model whose offset nothing declares scores with no offset, whether it comes from a file, a run or the registry. The reason: a quote is priced for a full policy term, and an exposure of one adds nothing to a log-link model.
- A contract that disagrees with what the model records is refused.

## Instances

Instances let you reuse the same scoring configuration with different inputs  - for example, scoring the same model against both training and validation data. See [Reusing a node](instances.md) for full details.

??? note "In the pipeline file"
    The node's settings are stored in a JSON sidecar, `config/model_scoring/<node name>.json`, which the pipeline's `.py` file names in the node's decorator: `@pipeline.model_score(config="config/model_scoring/<node name>.json")`. When the node has **TRANSFORM** steps, their generated code is the body of the node's function, which receives the scored frame as `df`.

    | Setting in the editor | Stored as |
    |---|---|
    | MLflow destination | `mlflow_destination`: `"databricks"` or `"server"`; absent for the local folder |
    | **MODEL SOURCE** | `source_type`: `"registered"`, `"run"` or `"file"` |
    | **MODEL FILE** | `model_path`: the model file, relative to the project folder |
    | **MODEL NAME** | `registered_model` |
    | **VERSION** | `version` (a version number or `"latest"`), or `alias` for an alias such as `"champion"`; never both |
    | **EXPERIMENT** | `experiment_id` (and `experiment_name`, the name the panel shows) |
    | **RUN**, **RUN ID** | `run_id` (and `run_name`, the name the panel shows) |
    | **ARTIFACT PATH** | `artifact_path` |
    | **TASK** | `task`: `"regression"` or `"classification"` |
    | **OUTPUT COLUMN** | `output_column` (defaults to `"prediction"`) |
    | **TRANSFORM** tab | the function body, which Haute reads the steps back from |
    | **COLUMNS** tab | `selected_columns` |

    These keys have no editor control:

    | Key | What it does |
    |---|---|
    | `feature_contract_path` | An in-project feature-contract file the model scores with, in place of the one saved beside a model file, and bundled with the model when deploying. |

    The example above is stored as:

    ```json
    {
      "source_type": "registered",
      "registered_model": "frequency_model",
      "version": "latest",
      "task": "regression",
      "output_column": "predicted_frequency"
    }
    ```

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `code` | text | The Polars code the node's function runs; when `steps` are present, their rendering. |
    | `steps` | list of map of text to any JSON value | The low-code steps, in order, rebuilt from the node's code each time it loads; the config file does not hold them. |
    | `source_type` | `""` or `"run"` or `"registered"` or `"file"` | Where the model comes from; empty or absent when no source is chosen yet. |
    | `model_path` | text | For a file source, the model file in the project, such as `models/freq.cbm`. |
    | `experiment_name` | text | For a run source, the experiment's name, shown when the panel reopens. |
    | `experiment_id` | text | For a run source, the MLflow experiment's id. |
    | `run_id` | text | For a run source, the MLflow run whose model is scored. |
    | `run_name` | text | For a run source, the run's name, shown when the panel reopens. |
    | `artifact_path` | text | For a run source, the model's path inside the run's artifacts, such as `model.cbm`; empty for the run's one model. A registered version's source names its file. |
    | `registered_model` | text | For a registered source, the registered model's name, such as `catalog.schema.model`. |
    | `version` | text | For a registered source, the version scored, or `latest`; absent when `alias` is set. |
    | `alias` | text | For a registered source, the alias whose version is scored, such as `champion`; excludes `version`. |
    | `task` | `"regression"` or `"classification"` | Whether the model predicts a value or a class probability. |
    | `output_column` | text | The column the prediction is written to; `prediction` when absent. |
    | `feature_contract_path` | text | The feature contract the model scores under, when it is not beside the model. |
    | `mlflow_destination` | `""` or `"databricks"` or `"server"` | The MLflow server or Databricks workspace an MLflow source is read from; empty or absent is the local folder. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Load File](external-file.md)  - for pickle, joblib and JSON objects you apply with your own code
- [Model Training](model-training.md)  - to train models that can be scored here
