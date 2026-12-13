# Azure Container Apps

This guide covers preparing a Haute pipeline for **Azure Container Apps**.

!!! info "What is Azure Container Apps?"
    Azure Container Apps is Microsoft's serverless container service. You give it a Docker image and it runs it for you - handling scaling, load balancing, and HTTPS certificates automatically. It can even scale to zero when there's no traffic, so you only pay when the API is being used.

!!! note "This target needs your IT team first"
    Azure Container Apps involves cloud infrastructure (a container registry, a Container Apps environment, two container apps, a service principal) that an IT or platform team sets up once. If that hasn't been done yet, send them [Infrastructure setup](#infrastructure-setup-one-time-done-by-it) at the bottom of this page, which is written for them. Once they've done it, they'll give you the values you need for the steps below.

    As an analyst, your role is to configure `haute.toml` and merge to main. CI does the rest: it builds the image, updates the staging container app to it, checks it, and updates production when you release.

    If your organisation uses Databricks, the [Databricks target](databricks.md) is simpler and doesn't involve containers.

---

## Prerequisites

- **Python 3.11+** and **Haute** installed on your machine
- An **Azure subscription** (your IT team manages this)
- A Haute project initialised with the Azure Container Apps target - open your VS Code terminal and run:

```powershell
haute init --target azure-container-apps --ci github
```

!!! tip "Your team may have already done this"
    If you cloned an existing project that already has a `haute.toml` file, skip this step - it's already initialised.

---

## Step 1: Configure `haute.toml`

Here's the `haute.toml` that `haute init` writes for a project named `motor-pricing` on Python 3.11:

```toml
[project]
name = "motor-pricing"
pipeline = "rating/main.py"

[deploy]
target = "azure-container-apps"
model_name = "motor-pricing"
endpoint_name = "motor-pricing"

[deploy.container]
registry = ""
base_image = "python:3.11.18-slim"

# A deploy updates the container app this table names to the image it pushed, then
# waits until the new revision serves. Staging's app is this name followed by
# [ci.staging] endpoint_suffix.
[deploy.azure-container-apps]
resource_group = ""
container_app_name = "motor-pricing"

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

Fill in the two empty lines with what your IT team gives you:

- `registry`: the registry address (the ACR login server, such as `pricingregistry.azurecr.io`).
- `resource_group`: the Azure resource group the two container apps are in.

`container_app_name` is your production container app. Staging is a second app, named with the staging suffix after it: `motor-pricing-staging` for this file. Both have to exist before your first merge ([Infrastructure setup](#infrastructure-setup-one-time-done-by-it)). A deploy changes an app's image and nothing else about it.

There is no address to fill in: the smoke test and the impact analysis read each app's address from Azure.

### What each setting means

| Setting | What it does | Example |
|---|---|---|
| `target` | Tells Haute to deploy to Azure Container Apps | `"azure-container-apps"` |
| `model_name` | Used as the Docker image name | `"motor-pricing"` |
| `endpoint_name` | The name the smoke and impact steps print for the service. It names nothing in Azure | `"motor-pricing"` |
| `registry` | Your ACR login server | `"pricingregistry.azurecr.io"` |
| `base_image` | The base Docker image to build from. `haute init` writes one that works. A replacement must name an exact patch version (`python:3.11.18-slim`) or a digest (`python@sha256:…`), and an official `python` image must run your project's Python (its `.python-version`) | `"python:3.11.18-slim"` for a 3.11 project |
| `port` (`[deploy.container]`) | The port your API listens on. `haute init` leaves it out, and the API listens on 8080 | `8080` |
| `resource_group` | The Azure resource group both container apps are in | `"rg-pricing"` |
| `container_app_name` | The production container app. The staging app is this name with `endpoint_suffix` after it. Azure allows lower-case letters, digits and single hyphens, 32 characters at most, the suffix included | `"motor-pricing"` |
| `dir` (`[test_quotes]`) | Where the [test quotes](../index.md#test-quotes) are, when not in `tests/quotes`. `haute init` leaves it out | `"tests/quotes"` |
| `impact_dataset` | The Parquet portfolio sample the impact step scores. Left unset, as `haute init` leaves it, the impact step compares your test quotes instead. CI can read only files in the repository, and `haute init` gitignores the project root's `files/`, so commit a sample you are allowed to share somewhere else (for example `tests/impact/portfolio_sample.parquet`) and point this at it | `"tests/impact/portfolio_sample.parquet"` |
| `min_approvers` | A record of how many approvals your team expects. Nothing in Haute enforces it: set the approval rule in your CI provider ([Who can start production](../ci/index.md#who-can-start-production)) | `2` |
| `provider` | The CI provider `haute init` generated workflows for | `"github"` |
| `endpoint_suffix` | Added to `container_app_name` for a staging deploy, so it names the staging container app. On this target it takes lower-case letters, digits and hyphens only. The generated workflows hold it, so after changing it run `haute ci update` and commit the workflows | `"-staging"` |

---

## Step 2: Add credentials to CI

CI signs in to Azure to push the image and to update the container apps. How it signs in depends on your CI provider.

**On GitHub or GitLab**, CI signs in as a service principal: an account made for CI, which your IT team creates ([setup below](#infrastructure-setup-one-time-done-by-it)). Add its credentials as four secrets:

| Secret name | Value |
|---|---|
| `AZURE_SUBSCRIPTION_ID` | Your Azure subscription ID |
| `AZURE_TENANT_ID` | Your Azure tenant ID |
| `AZURE_CLIENT_ID` | Your service principal app ID |
| `AZURE_CLIENT_SECRET` | Your service principal password |

How to add them: [GitHub Actions](../ci/github-actions.md#step-1-add-your-credentials-as-github-secrets) or [GitLab](../ci/gitlab.md#step-1-add-your-credentials-as-cicd-variables). [Step 4 of the setup](#infrastructure-setup-one-time-done-by-it) says where each of the four values comes from.

The service principal needs two things in Azure. Contributor on the resource group that holds the registry and the apps, which the setup below gives it, covers both:

| Role | On | Why |
|---|---|---|
| `AcrPush` | The container registry | The deploy pushes the image |
| Container Apps Contributor | Both container apps | The deploy changes each app's image and records the release on it, and the smoke test and the impact analysis read each app's address |

**On Azure DevOps**, the pipeline reads none of these variables. It signs in through a service connection, whose identity needs `AcrPush` and `Reader` on the registry and Container Apps Contributor on both container apps ([Signing in to Azure](../ci/azure-devops.md#signing-in-to-azure)).

**If a model or an optimiser result is chosen from MLflow on Databricks**, add two more: `DATABRICKS_MLFLOW_HOST` and `DATABRICKS_MLFLOW_TOKEN`, the pair the editor reads ([what the token must be able to do](databricks.md#what-each-token-must-be-able-to-do)). A deploy fetches the model or result when it runs, and so does the dry run that checks each pull request, so the generated files give both to every step that resolves your pipeline. A project that reads no MLflow there leaves them unset. On GitHub the editor's Git panel counts them as missing once your pipeline needs them, and **Set from .env** stores them. On Azure DevOps, which has no variable group for this target, add the two as variables of the pipeline itself (open the pipeline, select **Edit**, then **Variables**, and tick **Keep this value secret** on each).

**Your project needs Haute's Azure packages.** `haute init --target azure-container-apps` writes `haute[azure]` into `pyproject.toml`, and the deploy job installs it with the rest of your project. A project set up before Haute updated the container app itself adds it with `uv add "haute[azure]"`.

---

## Step 3: Deploy by merging to main

You don't run any deploy command. When you merge to main, CI automatically:

1. Validates your pipeline and scores test quotes
2. Generates a FastAPI app and Dockerfile
3. Builds the Docker image and pushes it to your ACR
4. Updates the staging container app to that image, waits until the new revision takes the app's requests and answers its health check, then records the release on the app
5. Smoke-tests the new revision with your test quotes, at the revision's own address
6. Compares staging with production in an impact report ([what these are](../ci/index.md#validation-and-release-controls))
7. Publishes the run's record of the image those checks passed, with the report, for production to release

Steps 2 to 7 are one staging job. The deploy records the image and the revision it put on staging, and the smoke test and the impact analysis each check that the staging app still runs exactly that revision, before they score and again after.

**What the image holds.** Haute's scoring runtime (Polars and NumPy among it), the packages your model files need, and every package your own code imports: the pipeline's imports (**Imports** in the Utility panel), its utility files and its nodes' code. Each is installed at the version your project has, so a package you add with `uv add` and import is in the image without a setting. A package your project has and the pipeline never imports is left out.

**If the new revision does not serve.** The deploy gives the new revision ten minutes to take the app's requests, and Azure keeps sending them to the release the app had until it does. The revision then has five minutes to answer its health check. When it fails either, CI puts back the image the app ran before and the deploy job fails.

**Releasing to production** is your CI provider's production step ([GitHub Actions](../ci/github-actions.md), [GitLab](../ci/gitlab.md) or [Azure DevOps](../ci/azure-devops.md)). It builds nothing. It takes the image the run's smoke test and impact report checked, from the run's record, and updates the production container app to it the same way, so what you tested is what goes live. It releases that image even if staging has been deployed again since ([when it stops](#the-production-step-refuses-to-release)).

!!! success "What does success look like?"
    The staging deploy's log shows the revision it started, then that the revision takes the app's requests and answers `/health`, and ends with `Deployed: motor-pricing at a1b2c3d`, the image, and the address the app serves at. The smoke and impact steps then check that revision at its own address. A production release's log starts with the image the run checked (`The run checked ... for commit ...`), where a staging deploy's shows a build.

---

## Step 4: Test the API

Find your app URL in the Azure Portal: **Container App** → **Overview** → **Application Url**.

It will look like: `https://motor-pricing.nicemeadow-abc12345.uksouth.azurecontainerapps.io`

```python
import requests

response = requests.post(
    "https://motor-pricing.nicemeadow-abc12345.uksouth.azurecontainerapps.io/quote",
    json=[{"IDpol": 99001, "VehPower": 7, "DrivAge": 42, "Area": "C", "VehBrand": "B12"}],
)
print(response.json())
```

---

## Troubleshooting

### "Access denied" when pushing to ACR

Check that `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET` are the service principal's app ID and password, and that it has the `AcrPush` role on the registry or Contributor on its resource group.

### The deploy stops before it builds anything

A deploy reads the container app first, and refuses, naming the app, when it could not update it:

| The message says | What to do |
|---|---|
| `keeps several revisions active` | Ask IT to set the app's revision mode to **Single** |
| `takes no requests from outside its Container Apps environment` | Ask IT to let ingress accept traffic from outside the environment. CI calls the app to check it |
| `has no registry ... set on it` | The app has not been allowed to pull from your registry. Ask IT to finish [step 3 of the setup](#infrastructure-setup-one-time-done-by-it): the message gives the command |
| `is not a name Azure allows a container app` | Change `container_app_name` or `[ci.staging] endpoint_suffix` in `haute.toml`: lower-case letters, digits and single hyphens, 32 characters at most together |
| `Azure could not read the Container App` | No app of that name is in `resource_group`, or CI's identity may not read it. The staging app is `container_app_name` with the suffix after it |
| a variable such as `AZURE_SUBSCRIPTION_ID` | A secret from [Step 2](#step-2-add-credentials-to-ci) is missing |
| `uv add 'haute[azure]'` | Your project lacks Haute's Azure packages ([Step 2](#step-2-add-credentials-to-ci)) |

### The container app cannot pull the image

A deploy checks, before it builds, that your registry is set on the container app ([The deploy stops before it builds anything](#the-deploy-stops-before-it-builds-anything)). It cannot see whether the identity set there may pull. When it may not, the deploy job fails with Azure's `UNAUTHORIZED: authentication required`, naming your registry: the image was built and pushed, but the app is not allowed to pull it. Ask IT to give each app's identity the `AcrPull` role on the registry ([step 3 of the setup](#infrastructure-setup-one-time-done-by-it)), then run the deploy job again.

On an app's first deploy the job takes about ten minutes to fail this way, and the message goes on to say that putting the previous release back failed too. The previous release there is the placeholder image IT created the app with, which never served, so nothing was lost.

### The smoke test or the impact analysis stops

The smoke test and the impact analysis check that the staging app runs exactly the revision this run's deploy started, on the image it pushed, before they score and again after. When it does not, the check stops and writes no record, so the run has nothing to release:

| The message says | What it means | What to do |
|---|---|---|
| `staging (...) no longer runs the revision ... this run deployed` | Another deploy, or a change by hand, started a newer revision of the staging app | Run the staging job again, or start a new run |
| `is not serving the image this run deployed` | The revision this run started is no longer active and provisioned on the image it pushed | Run the staging job again, or start a new run |
| `staging changed while the smoke test ran` or `staging changed while the impact analysis ran` | One of the changes above happened while the check scored. The rest of the message says which | Run the staging job again, or start a new run |

Running the staging job again deploys and checks again from the start.

### The production step refuses to release

The production step releases the image the run's record names: the one that run's smoke test and impact analysis checked, whatever the staging app runs now. It reads nothing from the staging app. It checks the production app first, as a staging deploy checks the staging app, and stops before it changes anything when the app cannot take the image ([The deploy stops before it builds anything](#the-deploy-stops-before-it-builds-anything)). For example, the production app may not have your registry set on it.

The release also needs the image to be in the registry still. When your registry's retention has deleted it, the production step fails at Azure's update of the production app: start a new run and release that one.

### The new revision did not serve

The deploy job's log ends with what Azure last reported and what was done, such as `The previous release (...) runs again`. The app runs the image it ran before. For why the new revision failed, see [Container app not starting](#container-app-not-starting).

### Container app not starting

Check the logs in the Azure Portal: **Container App** → **Log stream**. Common causes are missing dependencies or model files inside the image.

### The deploy refuses a package your pipeline imports

`haute deploy` stops before it builds anything, naming the module and where it is imported, in two cases:

- **"which no installed package provides"**. The module imports on the machine that runs the deploy but belongs to no installed package, a loose file on Python's path for example, so there is nothing for the image to install. Move the code into the pipeline's utility package ([The Utility button](../../building-models/project-files.md#the-utility-button)), or install it as a package.
- **"installed from ... and not from a package index"**. The package was installed from a folder or a URL. The image installs packages from the index by version, which would not be the same code. Install a released build of the package, or move the code into the utility package.

### Health check failing

Azure Container Apps probes your health endpoint automatically. Make sure:

- Ingress target port matches your `haute.toml` `port` setting (default 8080)
- The `/health` endpoint returns a 200 status code

### App URL not working

Check that ingress is enabled on the container app and that it's accepting external traffic (not just internal).

---

## Infrastructure setup (one-time, done by IT)

As an analyst, **you can skip this section entirely** - send this page to whoever manages your Azure subscription and they'll set things up for you.

??? note "1. Create an Azure Container Registry (click to expand)"

    ACR is where Docker images are stored. Create one in the Azure Portal:

    1. Go to the [Azure Portal](https://portal.azure.com)
    2. Search for **Container registries** → click **Create**
    3. Fill in:
        - **Registry name:** e.g. `pricingregistry` (must be globally unique)
        - **Resource group:** create one or use existing (e.g. `rg-pricing`)
        - **Location:** e.g. `UK South`
        - **SKU:** `Basic` is fine for dev/test
    4. Click **Review + Create** → **Create**

    Note the **Login server** - it looks like: `pricingregistry.azurecr.io`

??? note "2. Create a Container Apps Environment (click to expand)"

    The environment is the shared network space where container apps run:

    1. In the Azure Portal, search for **Container Apps Environments** → click **Create**
    2. Fill in:
        - **Environment name:** e.g. `pricing-env`
        - **Resource group:** same as above
        - **Location:** same as above
    3. Click **Review + Create** → **Create**

??? note "3. Create two Container Apps (click to expand)"

    Haute's CI updates a staging app after each merge and a production app at each release. Create both, named as `haute.toml` names them: the production app is `container_app_name` (e.g. `motor-pricing`), and the staging app is the same name with `-staging` after it (`motor-pricing-staging`).

    Your registry holds no image until the first deploy, so each app starts on Microsoft's sample image, which the first deploy replaces. Each app also has to be allowed to pull from your registry, or it cannot start the image CI gives it. From a terminal signed in to Azure (`az login`), run these three commands for `motor-pricing-staging`, then again with `APP=motor-pricing`:

    ```bash
    APP=motor-pricing-staging
    GROUP=rg-pricing
    REGISTRY=pricingregistry

    az containerapp create \
      --name $APP \
      --resource-group $GROUP \
      --environment pricing-env \
      --image mcr.microsoft.com/k8se/quickstart:latest \
      --ingress external \
      --target-port 8080 \
      --revisions-mode single \
      --system-assigned

    az role assignment create \
      --role AcrPull \
      --assignee-object-id "$(az containerapp show --name $APP --resource-group $GROUP --query identity.principalId --output tsv)" \
      --assignee-principal-type ServicePrincipal \
      --scope "$(az acr show --name $REGISTRY --resource-group $GROUP --query id --output tsv)"

    az containerapp registry set \
      --name $APP \
      --resource-group $GROUP \
      --server "$(az acr show --name $REGISTRY --resource-group $GROUP --query loginServer --output tsv)" \
      --identity system
    ```

    What each part is for:

    | Part | Why |
    |---|---|
    | `--image` | A placeholder. The first deploy replaces it, and each deploy after that changes the image and nothing else. It does not answer on port 8080, so the app answers nothing until the first deploy |
    | `--ingress external` | A deploy refuses an app limited to its Container Apps environment, since CI could not call it to check it |
    | `--target-port 8080` | The port the pricing API listens on (the `port` in `haute.toml`) |
    | `--revisions-mode single` | A deploy refuses an app that keeps several revisions active |
    | `--system-assigned`, the `AcrPull` role and `registry set` | The app pulls from your registry as its own identity, so no registry password is stored anywhere |

    Add your own sizing to `az containerapp create` (`--cpu`, `--memory`, `--min-replicas`, `--max-replicas`). A deploy changes none of it.

    A deploy records each release on its app as three Azure tags (`haute-image`, `haute-release` and `haute-commit`). Leave them: they show which release each app runs.

??? note "4. Create a Service Principal for deployments (click to expand)"

    A service principal is like a special account that CI uses to push images and update the two apps. Contributor on the resource group lets it do both:

    ```bash
    az ad sp create-for-rbac \
      --name "haute-deploy" \
      --role contributor \
      --scopes /subscriptions/<your-subscription-id>/resourceGroups/rg-pricing
    ```

    This outputs:

    ```json
    {
      "appId": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
      "displayName": "haute-deploy",
      "password": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
      "tenant": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
    }
    ```

    Give these values to whoever is setting up CI secrets. Each goes in one secret:

    | Value | CI secret |
    |---|---|
    | `appId` | `AZURE_CLIENT_ID` |
    | `password` | `AZURE_CLIENT_SECRET` |
    | `tenant` | `AZURE_TENANT_ID` |
    | The subscription ID you put in `--scopes` | `AZURE_SUBSCRIPTION_ID` |

    The subscription ID is not in the output. `az account show --query id --output tsv` prints it for the subscription you are signed in to.

    On Azure DevOps none of the four is needed: the pipeline signs in through a service connection ([Step 2](#step-2-add-credentials-to-ci)).
