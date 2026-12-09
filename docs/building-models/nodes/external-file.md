# Load File

You have a file you want to apply to your data: a pickle or joblib file from a colleague (a Python object, usually a model, saved to disk as `.pkl`, `.pickle` or `.joblib`), or a JSON lookup. The Load File node loads the file as `obj`. You then apply it in the node's **TRANSFORM** tab, in a **Free code** step.

!!! info "When to use"
    - Your model is a standalone file not tracked in MLflow (e.g. a `.pkl` from a colleague), and its class is one Haute can load (see the warning below).
    - You need to load a JSON lookup file and apply it with custom logic.
    - To score a model Haute trains (CatBoost, GLM, XGBoost, LightGBM, t-boost or EBM), from MLflow or from a file in the project, use [Model Scoring](model-score.md) instead: it checks the model's features and offset for you.

A Load File node takes the data to score as its first input and outputs that data with whatever your steps or code add. The panel has three tabs: **CONFIG**, **TRANSFORM** and **COLUMNS**.

## The CONFIG tab

The **INPUT** chips at the top name the node's connections; the × on a chip removes that connection. Below them:

| Field | What it does |
|---|---|
| **FILE TYPE** | How to read the file: **PICKLE** (the default), **JSON** or **JOBLIB**. |
| **FILE PATH** | The file, chosen in the file browser: a `.pkl`, `.pickle`, `.json` or `.joblib` file inside your project folder. Once a file is chosen, **change** opens the browser again. |

!!! warning "Pickle and joblib files load only known classes"
    For safety, Haute loads pickle and joblib files through an exact list of allowed classes:

    - NumPy arrays
    - pandas and Polars DataFrames and Series
    - plain Python values such as dictionaries and lists
    - CatBoost models
    - scikit-learn's `RandomForestRegressor`, `LinearRegression` and `DecisionTreeRegressor`
    - InterpretML's `ExplainableBoostingRegressor` and `ExplainableBoostingClassifier`

    A file saved under NumPy 1 loads too.

    Any other class fails naming the file and the class, for example "Cannot load …/models/model.pkl: it refers to xgboost.sklearn.XGBRegressor, which Haute does not load from a pickle or joblib file". That includes other scikit-learn estimators (classifiers among them) and pickled XGBoost or LightGBM models.

    What to do instead:

    - Save an XGBoost or LightGBM model in its own format (`.ubj` or `.lgbm`) and score it with [Model Scoring](model-score.md).
    - For data, use Parquet instead of a pickle.

A JSON file must be saved as UTF-8:

- A file in another encoding, such as Latin-1, is refused. The message names the file and the line and column of the first byte that is not UTF-8. Refusing it means no value or key is changed silently.
- A byte-order mark at the start of the file (an invisible marker some Windows tools write) is accepted and skipped.
- A key repeated in one object keeps its last value.

## The TRANSFORM tab

This is where you apply the loaded file: add a **Free code** step and use `obj`, the loaded file, in its code.

- Your steps and code see the first input as `df`.
- Any further inputs are available by their names, and **Join another input** and **Append inputs** steps can use them.
- Your code must assign its result to `df`, which Haute passes to the next node. Do not add `return df`: a **Free code** step refuses it ("Assign the result to df instead of using return.").

With no steps and no code, the node passes its first input through unchanged. The steps are built as on a Transform node, with the differences listed under [Steps on other nodes](transform.md#steps-on-other-nodes).

## The COLUMNS tab

The **COLUMNS** tab chooses which columns the node passes on (see [Working with any node](index.md#working-with-any-node)).

## Example

To score your data with a model saved as `models/frequency.pkl`:

1. Connect your data to a Load File node. On the **CONFIG** tab, leave **FILE TYPE** on **PICKLE** and choose `models/frequency.pkl` under **FILE PATH**.
2. On the **TRANSFORM** tab, click **Add step** and choose **Free code**.
3. Type this in the step's code box:

```python
feature_columns = ["driver_age", "vehicle_age", "area"]  # columns your model was trained on
predictions = obj.predict(df.select(feature_columns).collect().to_pandas())
df = df.with_columns(pl.Series("prediction", predictions))
```

**Reading the code:**

| Expression | What it does |
|---|---|
| `obj` | The loaded file (your model, lookup table, etc.) |
| `df` | The input data as a table (dataframe) |
| `obj.predict(...)` | Asks the model to produce predictions |
| `feature_columns = [...]` | A list of column names your model was trained on  - replace with your own |
| `df.select(feature_columns)` | Picks those columns from the table |
| `.collect()` | Reads the data, so the model gets actual rows (`df` is a lazy table until then) |
| `.to_pandas()` | Converts the data to the format most models expect  - you'll see this in most scoring code |
| `pl.Series("prediction", predictions)` | Wraps the results as a new column called "prediction" |
| `df.with_columns(...)` | Adds the new column to the table |

The preview then shows your data with a new `prediction` column.

### JSON lookup example

If your file is a JSON dictionary (e.g. area factors), choose **JSON** as the **FILE TYPE** and use it as a lookup table in a **Free code** step. Areas missing from the dictionary get a factor of 1.0:

```python
# obj is a dict loaded from a JSON file, e.g. {"London": 1.25, "Rural": 0.85}
df = df.with_columns(
    pl.col("area").replace_strict(obj, default=1.0).alias("area_factor")
)
```

## Instances

**Instance** on a Load File node creates a shared one-node submodel, so the same file and steps can run on different inputs; see [Reusing a node](instances.md).

Inside a submodel, your code keeps the input names it was written with, even when different data is connected to the submodel's input. This applies to the owner and every instance, in previews and in the deployed pipeline.

??? note "In the pipeline file"
    The node's settings are stored in a JSON sidecar, `config/load_file/<node name>.json`, which the node's decorator in the pipeline's `.py` file names: `@pipeline.external_file(config="config/load_file/<node name>.json")`. Steps on the **TRANSFORM** tab are stored in the sidecar as `steps`, and the code they generate is the body of the node's function, which takes the node's inputs and the loaded object as `obj`; a body edited by hand so that it no longer matches the steps is the node's code, shown in a code box.

    | Setting in the editor | Stored as |
    |---|---|
    | **FILE TYPE** | `file_type`: `"pickle"`, `"json"` or `"joblib"` |
    | **FILE PATH** | `path`: the file, relative to your project folder |
    | **TRANSFORM** tab | the function body, which Haute reads the steps back from |
    | **COLUMNS** tab | `selected_columns` |

    <!-- config-keys:start -->

    Every key the config may hold:

    | Key | Type | Description |
    |---|---|---|
    | `code` | text | The Polars code the node's function runs; when `steps` are present, their rendering. |
    | `steps` | list of map of text to any JSON value | The low-code steps, in order, rebuilt from the node's code each time it loads; the config file does not hold them. |
    | `path` | text | The file, relative to the project root. |
    | `file_type` | `"pickle"` or `"json"` or `"joblib"` | How the file is loaded. |
    | `input_mapping` | map of text to text | The input names the node's code uses, each mapped to the connected input it reads. |
    | `contract` | `"opaque"` or object | The node's column contract as its decorator declares it: `"opaque"`, or the columns it reads and produces. |
    | `selected_columns` | list of text | The columns the node passes downstream, chosen on its **Columns** tab; absent passes all. |
    | `column_renames` | map of text to text | New names for columns passed downstream, from each column's name to its new one. |

    <!-- config-keys:end -->

**See also:**

- [Model Scoring](model-score.md)  - for models Haute trains, from MLflow or a project file
- [Transform](transform.md)  - for steps and code
- [Filesystem Portability](../filesystem-portability.md)  - if the file travels between operating systems, WSL, or network mounts
