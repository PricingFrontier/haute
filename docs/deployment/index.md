# API Deployment

Deployment packages your pricing pipeline for a **target**: the place where it runs and answers quotes as an API. What Haute does next depends on the target:

- **Databricks**: Haute also registers the model and creates or updates a Model Serving endpoint.
- **Docker** (the `container` target): Haute builds an image, and pushes it when a registry is configured. Your platform team runs that image.
- **Azure Container Apps**: Haute builds the image, pushes it to your registry and updates your container app to it.
- **AWS ECS and GCP Cloud Run**: Haute builds the image, pushes it to your registry and finishes there. Updating the service is a manual step until Haute updates these targets too.

New to images, registries and endpoints? [Before You Start](before-you-start.md) explains them.

!!! tip "Is this the right page?"
    - **A workbench project** releases the underwriter app, not an API: see [Workbench Deployment](../workbench-deployment/index.md).
    - **Haven't installed Haute yet?** Start with [Getting Started](../getting-started/index.md). It covers installing everything and running your first `haute serve`.
    - **Haven't built your pipeline yet?** These docs assume a working pricing pipeline (`rating/main.py`). Start with [Building the Pipeline](../building-models/index.md), then come back here when you're ready to deploy.
    - **Does your pipeline take requests?** A deployed pipeline takes each request through its [Quote Input](../building-models/nodes/quote-input.md) and answers through its [Quote Response](../building-models/nodes/output.md). A [Data Input](../building-models/nodes/data-input.md) never takes requests: it supplies data the deployment carries, such as a lookup table. A pipeline with no Quote Input connected through to its Quote Response is refused when you deploy it.
    - **Don't know what a pull request, CI/CD or staging means?** Read [Before You Start](before-you-start.md) next. It explains every deployment concept in plain English.

---

## Your workflow

As a pricing analyst, your day-to-day workflow is:

1. **Edit your pipeline** - change your Python file, update a model, adjust a transform
2. **Preview it** - run `haute serve` to open the visual editor and check everything looks right
3. **Push and open a pull request** - CI (an automated checker - see [Before You Start](before-you-start.md#what-is-cicd)) automatically validates your pipeline
4. **Merge to main** - the generated workflow's staging job deploys to staging, then runs a smoke test and an impact analysis, in that order ([what these are](ci/index.md#validation-and-release-controls)). On AWS ECS and GCP Cloud Run it stops once the image is pushed
5. **Review the result** - check the logs and the impact report, if there is one
6. **Start the production deploy** - run the production workflow, or the deployment process your team has configured. On Databricks and Azure Container Apps it releases exactly what the run whose report you read checked

Who has to approve a production deploy is set once, in your CI provider: see [Who can start production](ci/index.md#who-can-start-production).

You never need to run `haute deploy`, install Docker, or manage cloud credentials on your machine. The CI runner handles all of that.

---

## Which page should I read?

Setting up for the first time, read and do these in order:

1. **New to the terminal, the command line and Git?** Start with [Before You Start](before-you-start.md). It explains them, and the other new concepts.
2. **Pick your target** in [Choosing a target](#choosing-a-target), below, and follow its setup guide. The table there links the guides.
3. **Set up CI/CD**, the automatic testing and deployment. You need to know where your team's repository lives. **Ask your IT team or tech lead if you're not sure.** Then pick the guide that matches where your code is hosted:

    | If your project is on... | Set up CI/CD with... |
    |---|---|
    | **github.com** | [GitHub Actions](ci/github-actions.md) |
    | **gitlab.com** (or a company GitLab server) | [GitLab CI/CD](ci/gitlab.md) |
    | **dev.azure.com** | [Azure DevOps Pipelines](ci/azure-devops.md) |

Two more pages are for reference:

- [Requests](requests.md) says what a quote may leave out and how a request with several quotes is answered. It is for whoever builds the system that calls your API.
- [CI/CD](ci/index.md) says what the generated workflows check, who can start a production deploy, where the jobs run and how to keep the generated files up to date.

---

## Choosing a target

A **target** is where your pipeline will run in production. Haute supports several:

| Target | Best for | What it takes |
|---|---|---|
| [**Databricks**](targets/databricks.md) | Teams already using Databricks | A Databricks workspace - the simplest option, no containers involved |
| [**Docker**](targets/docker.md) | Companies without Databricks, local testing, or IT-managed infrastructure | A portable image your IT team can deploy anywhere: IT takes the image and deploys it on their infrastructure |
| [**AWS ECS**](targets/aws.md) | Teams on AWS (with IT support) | An AWS account, a registry and a manual ECS service-update handoff: Haute pushes the image and prints its tag |
| [**Azure Container Apps**](targets/azure.md) | Teams on Azure (with IT support) | An Azure subscription, a registry and two container apps that IT creates once: Haute pushes the image and updates each app to it |
| GCP Cloud Run | Teams on GCP (with IT support) | A registry and a manual Cloud Run service update: Haute pushes the image and prints its tag |
| SageMaker / Azure ML | Planned targets | Not offered by `haute init`; a `haute.toml` naming one is rejected before deployment with `NotImplementedError` |

!!! tip "Not sure which target to pick?"
    **Start with Databricks** if your organisation uses it, or if you're a pricing analyst doing this for the first time. It is the most common target and the most mature. It is also the simplest: it requires the least infrastructure setup, and no Docker or cloud infrastructure knowledge.

    If you don't have Databricks, use **Docker** to start and move to a cloud target later. The Docker, AWS, and Azure pages are designed for teams with IT support or technical colleagues who can help with the infrastructure setup.

You pick your target once, when you set up the project:

```powershell
haute init --target databricks
```

This generates all the deployment files you need. You don't write them by hand.

- `--ci` picks the CI/CD provider the workflow files are written for: `github` (the default), `gitlab`, `azure-devops`, or `none` for no workflow files.
- Run `haute init` in a terminal without these options and it asks for each answer as a numbered list: how the project prices quotes, where your repository is, and where the API will run.

To the first question, answer **Automated** for a pipeline other systems call, which is what these pages deploy. A **Workbench** project, where underwriters price quotes in an app, hosts no API. `haute deploy` refuses to run in one, and its workflows check and publish the underwriter app instead ([Workbench Deployment](../workbench-deployment/index.md)).

Here's what your project folder looks like before and after:

<!-- scaffold-tree-before:start -->
Before `haute init`:

```
my-project/
  main.py
  pyproject.toml
```
<!-- scaffold-tree-before:end -->

<!-- scaffold-tree-after:start -->
After `haute init --target databricks --ci github`:

```
my-project/
  .env.example
  .gitattributes
  .githooks/
  .githooks/pre-commit
  .github/
  .github/actions/
  .github/actions/setup/
  .github/actions/setup/action.yml
  .github/workflows/
  .github/workflows/ci.yml
  .github/workflows/deploy-production.yml
  .github/workflows/deploy-staging.yml
  .gitignore
  .python-version
  files/
  files/data/
  files/outputs/
  haute.toml
  pyproject.toml
  rating/
  rating/__init__.py
  rating/config/
  rating/files/
  rating/files/data/
  rating/files/models/
  rating/files/params/
  rating/main.py
  rating/utility/
  rating/utility/__init__.py
  rating/utility/features.py
  tests/
  tests/quotes/
  tests/quotes/example.json
  tests/test_pipeline.py
```
<!-- scaffold-tree-after:end -->

What `haute init` does to files already in the folder:

| File | What happens |
|---|---|
| A root `main.py` that is still the placeholder `uv init` wrote | Removed, since Haute uses `rating/main.py` as the project pipeline |
| A root `main.py` you have changed or written yourself | Kept |
| `pyproject.toml` | Updated to list `haute` as a dependency |
| Shared files such as `.gitignore` | Updated in place, not replaced |
| A starter pipeline or test | Written only where the folder has none, so a `rating/main.py` already there is kept |

<!-- starter-pipeline-node-count:start -->
The starter pipeline contains **0 nodes**, giving you a blank canvas.
<!-- starter-pipeline-node-count:end -->

### Changing your answers later

To change the CI provider, the deploy target or the kind of project, run `haute init` again. It asks the same questions, with your project's current answers as the defaults. Then it writes afresh:

- `haute.toml`
- the workflow files for your answers, removing the previous provider's
- `.env.example`

It never changes `rating/` or `tests/`.

!!! warning "Your own `haute.toml` settings go back to their defaults"
    This covers anything you set in `haute.toml` yourself, such as the registry or the Databricks catalog, and the MLflow settings saved from the app. Copy what you need back from the previous version (`git diff haute.toml`).

---

## The configuration file

The most important generated file is `haute.toml`: a plain text file that says **what** gets deployed and **where**. It never contains passwords or secrets. Here's the one `haute init` writes for a Databricks project named `motor-pricing` on GitHub:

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

Each section is explained in detail on the target-specific pages.

`min_approvers` does not make anyone approve a deploy: see [Who can start production](ci/index.md#who-can-start-production).

One optional setting is shared by every target: `output_fields` under `[deploy]` lists the output columns the deployed API returns, for example `output_fields = ["quote_id", "technical_price"]`. Without it, the API returns every column of the [Quote Response](../building-models/nodes/output.md). A name that is not an output column fails the deploy, listing the columns there are.

---

## Credentials

Every target needs credentials to authenticate - for example, a Databricks access token or a Docker registry password. These are **never** stored in `haute.toml` or committed to your repository.

Credentials live in **two places**:

- **On your laptop** - in a `.env` file. Copy `.env.example` to `.env` and fill in the values you have. This file is gitignored and never shared. Two things load it:
    - the editor, when `haute serve` starts
    - every Haute command that reads `haute.toml`. One of them, `haute ci secrets`, copies the deploy's credentials from `.env` into your CI provider.
- **In your CI provider** - as encrypted secrets (GitHub Secrets, GitLab CI/CD Variables, or Azure DevOps Variable Groups), so the automated deploy pipeline can use them. CI never sees `.env`, since it is never committed. Your IT team or tech lead usually sets these up once.

The two places hold the same values, but CI needs only some of them. `.env.example` also holds variables no CI step reads, such as Databricks' data-access pair, `DATABRICKS_HOST` and `DATABRICKS_TOKEN`. On Databricks, `.env.example` holds three pairs of variables: [Step 3 of the Databricks guide](targets/databricks.md#step-3-add-credentials-to-ci) says what reads each pair.

`haute init` ends by printing the secrets your CI needs - give those names to whoever sets up the CI secrets. On GitHub, `haute ci secrets --check` lists which of them the repository has.

The target-specific pages and the [CI/CD setup guides](ci/github-actions.md) explain exactly which secrets to add and how.

---

## Test quotes

Before every deployment, Haute scores your **test quotes** - example requests your API will receive, with the answers you expect where you know them. If any of them fail, the deployment is blocked.

Test quotes live in `tests/quotes/` as JSON files, each holding a list of cases:

```json
[
  {
    "_description": "Typical 42-year-old driver",
    "input": {"IDpol": 99001, "VehPower": 7, "DrivAge": 42, "Area": "C", "VehBrand": "B12"},
    "expected": {"technical_price": 536.12},
    "tolerance_pct": 0.01
  }
]
```

- `input` is the request, as your API receives it. For a [Workbench Input](../building-models/nodes/workbench-input.md), that includes the quote's reference (`quote_reference`, or the name the schema gives it) and `quote_option` in its `quote_details`, as `{"quote_details": {"quote_reference": "TEST-1", "quote_option": 1}, ...}`.
- `expected` (optional) lists outputs the response must match.
    - A number must match within `tolerance_pct`. This is a fraction, so `0.01` is 1%, and it can be at most `1`. The default, `0`, means the number must match exactly.
    - Any other value must be equal.
- Keys starting with `_` are notes and are ignored.

After a deploy to staging, the smoke test ([`haute smoke`](ci/index.md#validation-and-release-controls)) sends each `input` to the staging endpoint as a request of its own, and checks its `expected` outputs the same way.

!!! warning "Replace the starter example"
    The `tests/quotes/example.json` that `haute init` writes is a placeholder in the shape above, with made-up fields and no `expected` output. Replace it with your own quotes, and the prices you expect for them, before your first deploy.

This catches problems early: schema mismatches, missing model files, runtime errors, and prices that drift from the ones you expect. Think of it as a sanity check that runs automatically before every deploy.

---

## What happens behind the scenes?

When a CI runner invokes `haute deploy`, Haute:

1. **Parses your pipeline** - reads your Python file and builds a graph of all the steps
2. **Prunes to the scoring path** - removes training steps, data exports, and anything not needed for live scoring
3. **Collects artifacts** - finds all the model files (e.g. `.cbm`, `.pkl`) and data files your pipeline's scoring path references and bundles them, together with your pipeline's `utility/` package. See [What the deployment carries](#what-the-deployment-carries)
4. **Validates** - runs your test quotes through the pruned pipeline to make sure it works. Your preamble can import from `utility/`; an import of any other file in your project is refused, because the deployed pipeline would not have it, so keep shared helpers in `utility/`
5. **Packages and uploads** - wraps everything into the format the selected target expects and uploads it where supported. The package pins the exact Haute and Polars versions the deploy ran, because a Polars release can change a pipeline's results, and a Databricks model refuses to load under another Polars
6. **Hands over to the target** - what happens next depends on the target, as listed at the top of this page

### What the deployment carries

**Where the data must be.** The data the quote output reads must be in the pipeline folder (`rating/files/data/`).

- A [Data Input](../building-models/nodes/data-input.md) on the scoring path that reads from `files/data/`, or anywhere else outside `rating/`, stops the deploy and names the node.
- A relative path names the file the editor reads: the one under the project root if there is one, otherwise the one under `rating/`. When the same path names a file in both places and the two hold different data, the deploy stops and names both, so the deployed model never prices from a copy you didn't check.
- Anything the quote output doesn't depend on is dropped in step 2, so it can read data from anywhere: model training, optimisation, data exports, or the batch input of a [Source Switch](../building-models/nodes/source-switch.md).

**What state the data ships in.**

- A data file that is not parquet is copied into a fresh snapshot first, so the deployment carries the file as it is now.
- A lakehouse table ships as last imported. Haute can't detect its changes, so click **Import** on its Data Input before deploying.
- Results cached by running the pipeline in the editor are never deployed. The deployed model works out every step from the data and models it carries.
