# Databricks

This guide walks you through setting up a Haute pipeline to deploy to **Databricks Model Serving**, step by step, from scratch. Databricks is the one target where Haute does the whole deploy: it registers the model and creates or updates its serving endpoint. CI does that only once your team has set up the generated workflow in your CI provider and added the credentials ([Step 3](#step-3-add-credentials-to-ci)).

!!! info "What is Databricks Model Serving?"
    Databricks is a cloud platform for data and AI. **Model Serving** is a feature that takes a model (in this case, your pricing pipeline) and hosts it as a live web address (called an [API](../before-you-start.md#what-is-an-api)) that accepts quote data and returns results. You don't need to manage any servers.

!!! tip "New to the command line?"
    This guide involves typing a few setup commands in a terminal. If you've never done that before, read [Before You Start](../before-you-start.md) first - it takes five minutes and will make everything below much clearer.

### What this guide covers

This guide has **9 steps**. You don't need to do them all in one sitting.

- **Steps 1-3** are **one-time credential setup** - get your workspace URL, create a token, and give them to CI. This takes 10 minutes.
- **Steps 4-6** are **Databricks infrastructure** - set up Unity Catalog, MLflow, and Model Serving. You or your data engineer do these once. If your workspace is already set up, you may be able to skip some of these.
- **Steps 7-9** are **your ongoing workflow** - review your config, deploy by merging to main, and call the API.

You will also set your CI provider's branch and environment protections ([Who can start production](../ci/index.md#who-can-start-production)). Haute does not enforce approval counts or create those protections.

---

## Prerequisites

Before you start, you need:

- A **Databricks workspace** (your organisation probably already has one)
- **Python 3.11+** installed on your machine
- **Haute** installed with Databricks extras (`uv add "haute[databricks]"` - see [Installing Haute](../../getting-started/installing-haute.md#installing-extras))
- A **pipeline with an output** and **test quotes of your own**. Build your pipeline, ending in a [Quote Response](../../building-models/nodes/output.md), and replace the starter `tests/quotes/example.json` with your own [test quotes](../index.md#test-quotes) before you push. CI's dry-run deploy fails on the empty starter pipeline with "No nodes found", and on a pipeline without an output with "No output node found"
- A **repository** on your CI provider for the project: "Starting a new repository" covers creating one for a new project on [GitHub](../ci/github-actions.md#starting-a-new-repository), [GitLab](../ci/gitlab.md#starting-a-new-repository) or [Azure DevOps](../ci/azure-devops.md#starting-a-new-repository)

If you haven't initialised your project yet, open your VS Code terminal and run:

```powershell
haute init --target databricks --ci github
```

!!! tip "Your team may have already done this"
    If you cloned an existing project that already has a `haute.toml` file, skip this step - it's already initialised. This command is only needed once per project, and whoever set up the repository probably ran it already.

---

## Step 1: Get your Databricks workspace URL

Your workspace URL is the web address you use to log into Databricks. It looks like one of these:

| Cloud | URL format |
|---|---|
| **Azure** (most common for UK insurance) | `https://adb-1234567890123456.12.azuredatabricks.net` |
| **AWS** | `https://dbc-abc12345-1234.cloud.databricks.com` |
| **GCP** | `https://1234567890123456.gcp.databricks.com` |

If you don't know your workspace URL, open Databricks in your browser and copy the URL from the address bar (just the part before any `/` path).

!!! tip "Don't have a Databricks workspace?"
    Ask your IT team - most insurance companies with a data platform already have one. If you need to create one, the cheapest option is Azure Databricks on the **Premium** tier (required for Model Serving).

---

## Step 2: Create a Personal Access Token

A **Personal Access Token** (PAT) is like a password that Haute uses to talk to Databricks on your behalf. To create one:

1. Open your Databricks workspace in a browser
2. Click your **user icon** in the top-right corner → **Settings**
3. Go to **Developer** → **Access tokens**
4. Click **Manage** → **Generate new token**
5. Fill in:
    - **Comment:** `haute-deploy` (so you remember what it's for)
    - **Lifetime:** 90 days (or whatever your organisation allows)
    - The scope type: choose **Other APIs**, which lets you pick the scopes, and add the ones the token needs, or more if your team prefers a wider token ([What each token must be able to do](#what-each-token-must-be-able-to-do)). **BI Tools** is Databricks' choice for tools that query SQL warehouses, such as Tableau or Power BI
6. Click **Generate**
7. **Copy the token immediately** - you won't be able to see it again

The token looks like: `dapi_your_token_here`

---

## Step 3: Add credentials to CI

Since deployment runs in CI (not on your laptop), your credentials need to be stored as **encrypted secrets** in your CI provider. This is a one-time setup.

The four values you need are:

| Secret name | Value |
|---|---|
| `DATABRICKS_MLFLOW_HOST` | The workspace URL that hosts your MLflow experiments and Unity Catalog models |
| `DATABRICKS_MLFLOW_TOKEN` | A personal access token whose scopes cover MLflow and the model registry |
| `DATABRICKS_RATING_HOST` | Your workspace URL from Step 1 |
| `DATABRICKS_RATING_TOKEN` | A personal access token whose scopes cover Model Serving and reading Unity Catalog |

**Only have the one token?** When one token's scopes cover everything, the MLflow pair and the `RATING` pair can both hold the same workspace URL and the same token. Only the names differ.

### What each token must be able to do

A token's scopes are the parts of Databricks it may use. Your team can give each token only what it needs, or use one token with wider scopes for both pairs. Either works, as long as each token covers this:

| Token | What Haute does with it | Scopes Databricks lists for it |
|---|---|---|
| `DATABRICKS_MLFLOW_TOKEN` | Creates the MLflow experiment when it is missing, and logs each staging deploy to it. Checks that the Unity Catalog schema exists, registers the model there and records the commit on the version. Reads the version's identity in Unity Catalog, so each later step can check it is the version the run deployed. For production, copies the version the run checked into the production model | `mlflow` and `unity-catalog`. Also `workspace` when Haute creates the experiment, since it creates the experiment's folder first |
| `DATABRICKS_RATING_TOKEN` | Creates and updates the serving endpoint and waits for it to serve. Scores quotes against it for the smoke test and the impact analysis. For the smoke test and the impact analysis, reads which version the staging endpoint serves. For the staging deploy, the two checks and production, reads the version's identity in Unity Catalog as the serving workspace resolves it | `model-serving`, and `unity-catalog` for reading the model version (its read-only form, `unity-catalog:read`, is enough) |

The scope names are read from [Databricks' list of scopes](https://docs.databricks.com/api/workspace/api/scopes), which describes what each one covers. The list is where to start, not a tested minimum. If Databricks refuses a call the token's scopes do not cover, the deploy stops with Databricks' reason: add the scope and deploy again.

Scopes say which parts of Databricks a token may call. What it may do there is still decided by its user's permissions, listed under ["PERMISSION_DENIED" on deploy](#permission_denied-on-deploy).

**The two workspaces must share a metastore.** Haute reads each model version's identity in Unity Catalog through the MLflow workspace (`DATABRICKS_MLFLOW_HOST`) and through the serving workspace (`DATABRICKS_RATING_HOST`), and stops when the two resolve the model's name to different versions: the endpoints would then serve something other than what the registry holds. When both pairs name the same workspace, this always holds.

!!! note "Why separate MLflow and `RATING` credentials?"
    A Databricks token's scopes (what it is allowed to do) can be narrow, so Haute reads three separate pairs of variables, and `.env.example` holds all three. One token can serve all three when its scopes cover them.

    | Pair | What reads it |
    |---|---|
    | `DATABRICKS_MLFLOW_HOST`, `DATABRICKS_MLFLOW_TOKEN` | MLflow: the editor's experiment tracking and model registry, and the deploy, which logs and registers the model through MLflow with this pair |
    | `DATABRICKS_RATING_HOST`, `DATABRICKS_RATING_TOKEN` | The serving endpoints: the deploy, which then creates or updates the serving endpoint with this pair, and `haute smoke` and `haute impact` |
    | `DATABRICKS_HOST`, `DATABRICKS_TOKEN` (data access) | The editor, to browse the workspace and read and write its tables. No CI step reads it, and MLflow and the deploy never use it |

The staging job's deploy, smoke and impact steps all read the four secrets, and so does the production step. The step that tags the release reads none: it takes the version from the production step's receipt. The dry run that checks each pull request reads the MLflow pair, and no other secret: it fetches a model or an optimiser result your pipeline takes from MLflow, as a deploy does. `haute deploy` names every one that is missing before it does anything else, so before it contacts Databricks.

### On GitHub: let Haute set them

On GitHub, Haute stores all four for you:

1. Copy `.env.example` to `.env` and fill in the four values. `.env` is gitignored, so it never reaches the repository.
2. Sign in to the [GitHub CLI](https://cli.github.com) once, with `gh auth login`.
3. Run this in your project:

    ```powershell
    haute ci secrets
    ```

It checks that Databricks accepts both pairs, by asking which user each token signs in as, then stores the four values as encrypted repository secrets, printing their names and never their values. If a token's scopes do not allow that question, the check refuses a token the deploy could use: `haute ci secrets --no-verify` stores the values unchecked. `haute ci secrets --check` lists which of the four the repository has.

With the GitHub CLI signed in, the editor does this for you too:

- **The first Push**, the one that publishes your project to an empty GitHub repository, stores whichever of the four the repository doesn't have. It does this before it publishes `main`.
- **A later Push** that finds some missing offers **Set from .env** in the Git panel.

The editor never replaces a secret the repository already has. To change one, run `haute ci secrets`.

### By hand, or on another CI provider

How to add them depends on your CI provider:

- **GitHub Actions** - see [Adding GitHub Secrets](../ci/github-actions.md#step-1-add-your-credentials-as-github-secrets)
- **GitLab CI/CD** - see [Adding CI/CD Variables](../ci/gitlab.md#step-1-add-your-credentials-as-cicd-variables)
- **Azure DevOps** - see [Creating a Variable Group](../ci/azure-devops.md#step-1-create-a-variable-group-for-credentials)

!!! tip "Don't know which CI provider you're using?"
    It depends on where your code is hosted. If you access your project on **github.com**, you're using GitHub. If it's **gitlab.com** (or a company GitLab server), you're using GitLab. If it's **dev.azure.com**, you're using Azure DevOps. If you're not sure, ask your IT team or tech lead: *"Where is our code repository hosted?"* They'll tell you GitHub, GitLab, or Azure DevOps.

!!! note "You never deploy from your laptop"
    You never run `haute deploy` locally: the CI runner has the credentials, and you just merge to main. The `.env` on your laptop serves the editor and `haute ci secrets` ([which pair does what](#step-3-add-credentials-to-ci)).

---

## Step 4: Set up Unity Catalog

**Unity Catalog** is where Databricks registers your deployed model. Think of it as a filing system - you need a **catalog** (like a cabinet) and a **schema** (like a folder inside it).

### Check if Unity Catalog is enabled

1. In your Databricks workspace, click **Catalog** in the left sidebar
2. If you see a catalog browser with tables and schemas, it's enabled
3. If you don't see it, ask your workspace admin to enable it

### Create a schema for your models

Most workspaces already have a `main` catalog. You just need a schema inside it.

To run the SQL command below, open your Databricks workspace in a browser and do one of the following:

- **Option A: SQL Editor** - click **SQL Editor** in the left sidebar, paste the command, and click **Run**
- **Option B: Notebook** - click **New** → **Notebook**, change the language to **SQL** (dropdown at the top), paste the command, and click **Run**

```sql
CREATE SCHEMA IF NOT EXISTS main.pricing;
```

You can name the schema anything you like - `pricing` is a sensible default.

!!! tip "No `main` catalog?"
    Newer workspaces often have no `main` catalog: theirs is usually called `workspace`. Use the catalog your workspace has, both in the `CREATE SCHEMA` command and in `haute.toml`. `haute deploy` checks the schema exists before it uploads the model, and if it does not, names the catalogs your token can see.

### Update `haute.toml`

Make sure your `haute.toml` matches:

```toml
[deploy.databricks]
catalog = "main"
schema = "pricing"
```

---

## Step 5: Set up an MLflow experiment

!!! info "What is MLflow?"
    MLflow is a logging system built into Databricks that keeps an audit trail of every version you deploy - think of it as a version history for your pricing models. Every staging deploy creates an **MLflow run** recording what was deployed, when, and by whom, and production releases the model version that run registered. These runs are grouped inside an **experiment** (which is just a named folder for runs).

### Option A: Let Haute create it automatically

If the experiment doesn't exist, Haute will create it on first deploy. Just set the path in `haute.toml`:

```toml
[deploy.databricks]
experiment_name = "/Shared/haute/motor-pricing"
```

### Option B: Create it manually

1. In Databricks, click **Experiments** in the left sidebar (under Machine Learning)
2. Click **Create Experiment**
3. Set the name to `/Shared/haute/motor-pricing-staging`: the path in `haute.toml` followed by the staging suffix
4. Click **Create**

Every deploy CI runs is a staging deploy, which logs to the path in `haute.toml` followed by the staging suffix. The production step logs no run, because it releases the version a staging run registered and checked, so nothing is logged to the path without the suffix.

!!! tip "Naming convention"
    We recommend `/Shared/haute/<your-model-name>` so all team members can access it:
    ```
    /Shared/haute/motor-pricing
    /Shared/haute/home-pricing
    /Shared/haute/commercial-property
    ```

---

## Step 6: Check that Model Serving is available

Databricks Model Serving is the feature that actually hosts your pipeline as an API. To check it's available:

1. Click **Serving** in the left sidebar
2. If you see the Serving page, you're good
3. If not, ask your workspace admin - Model Serving requires a **Premium** tier workspace

!!! note "Cost"
    Model Serving is billed per compute-second. With `serving_scale_to_zero = true` in your config, you only pay when the endpoint is actually receiving requests. A `Small` workload with occasional dev/test traffic costs little; check your Databricks pricing for the rate.

---

## Step 7: Review your full configuration

Here's the `haute.toml` that `haute init` writes for a project named `motor-pricing`:

```toml
[project]
name = "motor-pricing"
pipeline = "rating/main.py"

[deploy]
target = "databricks"
model_name = "motor-pricing"
endpoint_name = "motor-pricing"

[deploy.databricks]
experiment_name = "/Shared/haute/motor-pricing"
catalog = "main"
schema = "pricing"
serving_workload_size = "Small"
serving_scale_to_zero = true

[safety]
# `haute impact` compares staging with production on these quotes. Without a
# sample it compares the test quotes; commit a Parquet sample of your book (not
# under files/, which is gitignored) and name it here to compare that instead:
# impact_dataset = "tests/impact/portfolio_sample.parquet"

[safety.approval]
min_approvers = 2

[ci]
provider = "github"

[ci.staging]
endpoint_suffix = "-staging"
```

### What each setting means

| Setting | What it does | Example |
|---|---|---|
| `target` | Tells Haute to deploy to Databricks | `"databricks"` |
| `model_name` | The name of your model in the Databricks Model Registry | `"motor-pricing"` |
| `endpoint_name` | The name of the serving endpoint (becomes part of the API URL) | `"motor-pricing"` |
| `experiment_name` | Where MLflow logs each deployment | `"/Shared/haute/motor-pricing"` |
| `catalog` | Unity Catalog name | `"main"` |
| `schema` | Unity Catalog schema | `"pricing"` |
| `serving_workload_size` | How much compute to allocate - `Small`, `Medium`, or `Large` | `"Small"` |
| `serving_scale_to_zero` | Whether the endpoint shuts down when idle (saves money) | `true` |
| `dir` (`[test_quotes]`) | Where the [test quotes](../index.md#test-quotes) are, when not in `tests/quotes`. `haute init` leaves it out | `"tests/quotes"` |
| `impact_dataset` | The Parquet portfolio sample the impact step scores. Left unset, as `haute init` leaves it, the impact step compares your test quotes instead. CI can read only files in the repository, and `haute init` gitignores the project root's `files/`, so commit a sample you are allowed to share somewhere else (for example `tests/impact/portfolio_sample.parquet`) and point this at it | `"tests/impact/portfolio_sample.parquet"` |
| `min_approvers` | A record of how many approvals your team expects. Nothing in Haute enforces it: set the approval rule in your CI provider ([Who can start production](../ci/index.md#who-can-start-production)) | `2` |
| `provider` | The CI provider `haute init` generated workflows for | `"github"` |
| `endpoint_suffix` | Added to the endpoint, model and experiment names for staging deploys. The generated workflows hold it, so after changing it run `haute ci update` and commit the workflows | `"-staging"` |

---

## Checklist

Before your first deploy, confirm:

- [ ] You have your Databricks workspace URL
- [ ] You have a Personal Access Token
- [ ] All four are added as CI secrets (`DATABRICKS_MLFLOW_HOST`, `DATABRICKS_MLFLOW_TOKEN`, `DATABRICKS_RATING_HOST`, `DATABRICKS_RATING_TOKEN`): `haute ci secrets --check` confirms it on GitHub
- [ ] Unity Catalog is enabled with a catalog and schema
- [ ] `haute.toml` has the correct `experiment_name`, `catalog`, and `schema`
- [ ] Model Serving is available in your workspace
- [ ] Your pipeline ends in a [Quote Response](../../building-models/nodes/output.md), and `tests/quotes/` holds your own quotes, in the [test quote format](../index.md#test-quotes), in place of the starter `example.json`
- [ ] `impact_dataset` points at a portfolio sample committed to the repository, or is left unset to compare the test quotes
- [ ] CI/CD workflows are committed to your repository, with `pyproject.toml` and `uv.lock`
- [ ] CI validation passes on a pull request

---

## Step 8: Deploy by merging to main

Once your configuration is set up and the CI secrets are in place, you deploy through CI. The starter workflow runs commands in order. It does not enforce who approves a release.

1. **Push your changes** to a branch and open a [pull request](../before-you-start.md#4-ask-for-a-review-pull-request)
2. **CI validates automatically** - it lints your code, runs tests, and does a dry-run deploy to check your pipeline parses and your test quotes pass
3. **Merge the PR** - the generated staging job deploys to `motor-pricing-staging`. If the deploy succeeds, it runs the smoke test and then the impact comparison
4. **Review the impact report** - download it from CI if the impact step ran, and check the premium changes make sense
5. **Start the production deploy** - release the run whose report you read, under whatever approval rule your team has set in the CI provider

**The production step logs no new model.** It copies the model version that run's smoke test and impact analysis checked into the production model, `main.pricing.motor-pricing`, and points the `motor-pricing` endpoint at the copy. It takes the version from the run's record, not from what staging serves now, so a later deploy to staging changes nothing it releases. Databricks still builds the endpoint's environment for the copy, from the same model files and the same locked packages. When it cannot do this, the step stops and leaves the production endpoint as it was ([The production step stops](#the-production-step-stops)).

**Every production run makes a new copy.** Running the production step again makes another version of the production model, and Databricks builds its environment again. A copy is never reused, and that is deliberate: a version's tags and other details can be written by anyone who can make versions in the production model, so nothing on a version shows for certain that it holds the checked files. A run again also applies the production job's serving settings again, so a change to them takes effect.

`haute deploy` waits until the endpoint serves the new version before it finishes, so smoke and impact run against a ready endpoint.

- **How long it takes.** A first deploy builds the model's environment and starts its container, which can take **10–20 minutes**. Later deploys are usually quicker. The generated staging job allows 80 minutes for the deploy and both checks, and the production job an hour.
- **If it fails.** If Databricks cannot build or start the model, the deploy fails with its reason and the end of the build log, and the endpoint keeps serving the previous version.

!!! success "What does success look like?"
    After Databricks reports the endpoint **Ready** and the corresponding smoke and impact commands have run, you should see:

    1. **In your CI provider** - green validation and staging jobs. The staging job's smoke and impact steps pass only once the endpoint is ready and the endpoint's configuration is valid
    2. **In Databricks** - click **Serving** in the left sidebar and you'll see your endpoint with status **Ready** and a green indicator: `motor-pricing-staging` after a merge, and `motor-pricing` once the production workflow has run
    3. **In MLflow** - click **Experiments** in the left sidebar, navigate to your experiment, `/Shared/haute/motor-pricing-staging`, and you'll see a new run logged with the deployment details. The staging model is registered as `main.pricing.motor-pricing-staging`. Once the production workflow has run, `main.pricing.motor-pricing` holds a copy of that version, whose tags name the commit (`haute_commit`) and the staging version it was copied from (`haute_source`)

    If you see all three, your pipeline is live and serving premiums.

See your CI provider's setup guide for full details: [GitHub Actions](../ci/github-actions.md), [GitLab](../ci/gitlab.md), or [Azure DevOps](../ci/azure-devops.md).

---

## Step 9: Call the API

Once the endpoint is live, you can call it from any system that can make HTTP requests. After a merge, the endpoint is the staging one, `motor-pricing-staging`, which the examples below call. The production endpoint, `motor-pricing`, answers once the production workflow has run: drop the suffix from the name to call it.

A request sends its quotes under `inputs`: a list holding each quote as it is, one or several. The answer holds a row per quote, in the order the quotes were sent, under `predictions`. What a quote may leave out, and how a request with several quotes is answered, is on the [Requests](../requests.md) page.

### Using Python (recommended)

If you're more comfortable with Python than the command line, this is the easiest way to test:


```python
import requests

# Replace these with your actual values
url = "https://adb-xxx.12.azuredatabricks.net/serving-endpoints/motor-pricing-staging/invocations"
token = "dapi_your_token_here"  # Your Databricks personal access token from Step 2

headers = {
    "Authorization": f"Bearer {token}",
    "Content-Type": "application/json",
}
payload = {
    "inputs": [
        {"IDpol": 99001, "VehPower": 7, "DrivAge": 42, "Area": "C", "VehBrand": "B12"}
    ]
}

response = requests.post(url, json=payload, headers=headers)
print(response.json())
```

### Using the Databricks SDK

```python
from databricks.sdk import WorkspaceClient

w = WorkspaceClient()
response = w.serving_endpoints.query(
    name="motor-pricing-staging",
    inputs=[
        {"IDpol": 99001, "VehPower": 7, "DrivAge": 42, "Area": "C", "VehBrand": "B12"}
    ],
)
print(response.predictions)
```

### Using curl (advanced)

[`curl`](../before-you-start.md#what-is-curl) is a command-line tool for sending web requests. You don't need to use it - the Python examples above are easier and work the same on Windows - but it's included for reference:

```powershell
curl -X POST `
  "https://<your-workspace-url>/serving-endpoints/motor-pricing-staging/invocations" `
  -H "Authorization: Bearer <your-token-here>" `
  -H "Content-Type: application/json" `
  -d '{\"inputs\": [{\"IDpol\": 99001, \"VehPower\": 7, \"DrivAge\": 42, \"Area\": \"C\", \"VehBrand\": \"B12\"}]}'
```

!!! tip "Prefer the Python example above"
    The Python examples are simpler and avoid Windows command-line quoting issues. Use those unless you have a specific reason to use curl.

---

## Troubleshooting

### CI fails during validation

If CI reports errors during validation, the most common causes are:

- **Missing model files** - check that the files referenced in your pipeline (e.g. `models/freq.cbm`) exist
- **Test quote schema mismatch** - your test quote JSON fields don't match what your pipeline expects
- **Pipeline syntax error** - there's a bug in your Python file

### "PERMISSION_DENIED" on deploy

Your token needs these permissions:

- **Can Manage** on the MLflow experiment
- **USE CATALOG** and **USE SCHEMA** on Unity Catalog, and **CREATE MODEL** on the schema to register the model
- **Can Manage** on serving endpoints (or ask an admin to create the endpoint first)

A deploy records the commit on each model version it registers, and the production step copies the checked staging version into the production model. The user whose token registered a model owns it, and an owner can do both. When someone else owns a registered model, the MLflow token's user also needs:

- **APPLY TAG** on the staging model and on the production model
- **EXECUTE** on the staging model
- **CREATE MODEL VERSION** on the production model

The serving token's user (`DATABRICKS_RATING_TOKEN`) reads the model versions too, to check that each is the version the run deployed. It needs, unless it owns the models:

- **EXECUTE** on the staging registered model and on the production registered model
- **USE CATALOG** on their catalog and **USE SCHEMA** on their schema

Databricks' page for reading a model version ([Get a Model Version](https://docs.databricks.com/api/uc-registered-models/v1/get-model-version)) names these, and the `unity-catalog` scope. They are read from Databricks' documentation. They are where to start, not a tested minimum: if Databricks refuses the copy, the record or the read, the step stops with Databricks' reason.

Ask your Databricks admin to grant these if you see permission errors. This is usually someone in your IT or data engineering team - the person who set up the Databricks workspace.

### The smoke test or the impact analysis stops

The smoke test and the impact analysis check that the staging endpoint serves exactly the model version this run's deploy registered, before they score and again after. When it does not, the check stops and writes no record, so the run has nothing to release:

| The message says | What it means | What to do |
|---|---|---|
| `staging (...) does not exist` | The staging endpoint was deleted after this run's deploy | Run the staging job again, or start a new run |
| `staging (...) is being updated` | Another deploy, or a change in the workspace, is updating the staging endpoint | Wait until the staging endpoint is **Ready**, then run the staging job again, or start a new run |
| `serves ..., not version ... alone, which this run deployed` | Another deploy, or a change by hand, has put another version on staging | Run the staging job again, or start a new run |
| `is no longer the version this run deployed` | The staging model was renamed, or the version made again under the same number | Run the staging job again, or start a new run |
| `staging changed while the smoke test ran` or `staging changed while the impact analysis ran` | One of the changes above happened while the check scored. The rest of the message says which | Run the staging job again, or start a new run |

Running the staging job again deploys and checks again from the start.

### The production step stops

The production step releases the model version the run's record names: the one that run's smoke test and impact analysis checked, whatever staging serves now. When it cannot, it stops and leaves the production endpoint as it was:

| The message says | What it means | What to do |
|---|---|---|
| `The endpoint ... is being updated ... Nothing was copied.` | The production endpoint is still being updated: by an earlier production run, such as one cancelled while it waited, or in the workspace | Wait until the production endpoint is **Ready** on the **Serving** page, then run the production step again |
| `is no longer the version the run checked` | Since the run, the staging model was renamed, or the version made again under the same number. Nothing was copied | Release a new run |
| `changed while it was copied` | The staging version changed while the copy was made. The copy stays in the production model as a version no endpoint serves, and the endpoint was not changed | Release a new run |
| `Databricks refused to copy version ...` or `refused to record ...` | Databricks would not copy the checked version, or would not tag the copy. The message carries Databricks' reason. A copy that could not be tagged stays in the production model as a version no endpoint serves | When the reason is a permission, grant those under ["PERMISSION_DENIED" on deploy](#permission_denied-on-deploy), then run the step again |
| `could not be read from Unity Catalog` | A token's user may not read the model version. The message carries Databricks' reason | Grant those under ["PERMISSION_DENIED" on deploy](#permission_denied-on-deploy), then run the step again |

Each production run makes a new copy, so running the step again after it has released makes another version of the production model and points the endpoint at it ([Step 8](#step-8-deploy-by-merging-to-main)).

### "resolve version ... to different versions"

The full message starts "The MLflow workspace and the serving workspace resolve version ... of ... to different versions" and goes on "the two must share a metastore". The staging deploy, the checks and the production step each stop this way, before they change the endpoint.

The MLflow pair of secrets and the `RATING` pair name workspaces that resolve the model's name in different Unity Catalog metastores, so the endpoints would serve something other than what the registry holds. Point both pairs at workspaces that share a metastore, or at the same workspace ([The two workspaces must share a metastore](#what-each-token-must-be-able-to-do)), then start a new run.

### "git names none here"

The full message is "A deploy records the commit it puts into service, and git names none here: run it in a clone of the project with git installed and a commit checked out." A staging deploy records the commit it deploys, so it stops, before it logs anything, where git names no commit checked out.

### "Endpoint not found" when calling the API

A deploy that finished has already waited for its endpoint to serve, so waiting longer won't help: the name or the workspace is wrong. Check:

- **The name.** After a merge, call the staging name, `motor-pricing-staging`. The production name, `motor-pricing`, exists only once the production workflow has run.
- **The workspace.** The URL must be the workspace the deploy used, `DATABRICKS_RATING_HOST`.

The **Serving** page in the Databricks left sidebar lists the endpoints the workspace has.

### Token expired

Tokens have a lifetime (default 90 days). An expired token fails the deploy before it uploads anything, and the error names the token:

- `Databricks returned 401 Unauthorized. Check that your DATABRICKS_RATING_TOKEN is valid and has not expired.` - the serving endpoint's token
- `Databricks returned 401 Unauthorized to the model registry. Check that DATABRICKS_MLFLOW_TOKEN is valid and has not expired.` - the token MLflow registers the model with

Generate a new token (Step 2) and replace that secret in your CI provider. On GitHub, put the new value in `.env` and run `haute ci secrets`.

### Slow first request (cold start)

With `serving_scale_to_zero = true`, the endpoint shuts down when it's idle. The first request after idle can take 30–60 seconds. `serving_scale_to_zero = false` in `haute.toml` keeps an endpoint running, at the cost of paying for it while idle, and applies to staging and production alike: both deploys read the one `[deploy.databricks]` value.

To keep only production running:

1. Leave `haute.toml` as it is.
2. On the production deploy job, set the environment variable `HAUTE_SERVING_SCALE_TO_ZERO=false`. It overrides the `haute.toml` value for that deploy. Where the entry goes depends on your CI provider:

    | CI provider | Where the entry goes |
    |---|---|
    | GitHub Actions | The `env:` of the `deploy-production` job in `.github/workflows/deploy-production.yml` |
    | GitLab | The `variables:` of the `deploy-production` job in `.gitlab-ci.yml` |
    | Azure DevOps | The `env:` of the **Deploy production** step, in the `DeployProduction` stage of `azure-pipelines.yml` |

    A variable set for the whole project, such as a GitLab CI/CD variable or an entry in the Azure DevOps variable group, reaches the staging deploy too, so it would keep both endpoints running.

3. Add the entry again after every `haute ci update`: the update rewrites that file and removes it.

### The endpoint fails to build or start

`haute deploy` fails with Databricks' reason and the end of the endpoint's build log. The serving environment installs, on your project's Python (`.python-version`):

- the Haute that ran the deploy: `haute==<version>` from PyPI for a released Haute, or, when your project installs Haute from Git, that Haute itself, packed into the model as a wheel
- MLflow, Polars, pandas and NumPy at the versions the deploy ran, and the packages they need
- the engine each model in the pipeline loads under (CatBoost, XGBoost, LightGBM, EBM, t-boost or the GLM's), at the version installed where the deploy ran
- every package your own code imports (the pipeline's imports, its utility files and its nodes' code), at the version your project has

A package that cannot be installed usually means the workspace cannot reach PyPI, or a Python version that Model Serving cannot provide: the build log names which.

### "Databricks refused to create serving endpoint"

The deploy registered the model version, but Databricks would not create or update the endpoint. The message ends with Databricks' reason. "Cannot create or update model serving endpoints, please try again later" comes from the workspace, not from your pipeline. Databricks refuses the change before it builds anything, and Haute adds the reason Databricks gives with it:

- **"Databricks has marked the workspace inactive"**: Databricks has deactivated the workspace, so it refuses every compute and serving request, a SQL warehouse start included. Retrying won't help.
    1. Sign in to the workspace in a browser. A sign-in has brought a deactivated Free Edition workspace back, where requests from CI did not.
    2. Deploy again.
    3. If it's still inactive, ask its account admin or Databricks support.
- **No further reason**: on [Databricks Free Edition](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations), the number of active endpoints is limited, and a workspace that exceeds its usage quota has its compute shut down for the rest of the day. Wait, or delete an endpoint you no longer need on the **Serving** page, then deploy again.

The registered version stays registered, and the next deploy registers and serves a new one.

---

## Keeping the CI files up to date

The workflow files are generated by the Haute version that ran `haute init`. After upgrading Haute, run:

```powershell
haute ci update
```

It rewrites the generated workflow files and `.env.example` for the installed version, overwriting changes you made to them by hand. [Keeping the generated files up to date](../ci/index.md#keeping-the-generated-files-up-to-date) says what it rewrites and removes, and how to commit the result.
