# Azure Container Apps

This guide covers preparing a Haute pipeline for **Azure Container Apps**.

!!! info "What is Azure Container Apps?"
    Azure Container Apps is Microsoft's serverless container service. You give it a Docker image and it runs it for you - handling scaling, load balancing, and HTTPS certificates automatically. It can even scale to zero when there's no traffic, so you only pay when the API is being used.

!!! warning "Haute does not update the container app yet"
    `haute deploy` validates the pipeline, builds its Docker image, pushes it to the configured registry, and finishes there. Haute's Container Apps service-update adapter is not implemented yet, so:

    - Updating the container app is a manual step. The CI deploy job succeeds once the image is pushed and prints the image tag. That tag is the handoff to your IT team, who point the app at it ([Step 3](#step-3-deploy-by-merging-to-main)).
    - A registry is required. Without one, `haute deploy` stops before building.
    - The generated CI has no smoke-test or impact-analysis job for this target, because nothing runs the new image until the app is updated.

!!! note "This target needs your IT team first"
    Azure Container Apps involves cloud infrastructure (a container registry, a Container Apps environment, a container app, a service principal) that an IT or platform team sets up. If that hasn't been done yet, send them [Infrastructure setup](#infrastructure-setup-one-time-done-by-it) at the bottom of this page, which is written for them. Once they've done it, they'll give you the values you need for the steps below.

    As an analyst, your role is to configure `haute.toml` and merge to main. CI and IT handle the rest.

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

# Build and push only: for Azure Container Apps, `haute deploy` builds the
# scoring image, pushes it to the registry [deploy.container] names (required),
# and finishes without updating the service, which is not implemented yet.
# Point the service at the image yourself; the deploy output names the image tag.
# The generated CI stops after the push: a smoke test or impact analysis would
# test the service before it runs the new image, so run `haute smoke` and
# `haute impact` once it does.
[deploy.container]
registry = ""
base_image = "python:3.11.18-slim"

[deploy.azure-container-apps]
resource_group = ""
container_app_name = "motor-pricing"
environment_name = ""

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
# The services the smoke test and impact analysis call: uncomment both addresses
# once IT runs them.
# endpoint_url = "https://motor-pricing-staging.example.com"

[ci.production]
# endpoint_url = "https://motor-pricing.example.com"
```

Your IT team gives you the registry address (the ACR login server, such as `pricingregistry.azurecr.io`). Put it in `registry`.

`resource_group`, `container_app_name` and `environment_name` are recorded for the future service-update adapter. They do not affect the current deploy.

Leave the two `endpoint_url` lines commented out until your IT team runs the apps ([Step 3](#step-3-deploy-by-merging-to-main)).

### What each setting means

| Setting | What it does | Example |
|---|---|---|
| `target` | Tells Haute to deploy to Azure Container Apps | `"azure-container-apps"` |
| `model_name` | Used as the Docker image name | `"motor-pricing"` |
| `endpoint_name` | The name `haute smoke` and `haute impact` print for the service. It names nothing in Azure | `"motor-pricing"` |
| `registry` | Your ACR login server | `"pricingregistry.azurecr.io"` |
| `base_image` | The base Docker image to build from. `haute init` writes one that works. A replacement must name an exact patch version (`python:3.11.18-slim`) or a digest (`python@sha256:…`), and an official `python` image must run your project's Python (its `.python-version`) | `"python:3.11.18-slim"` for a 3.11 project |
| `port` (`[deploy.container]`) | The port your API listens on. `haute init` leaves it out, and the API listens on 8080 | `8080` |
| `resource_group` | Azure resource group containing your container app | `"rg-pricing"` |
| `container_app_name` | Name of the container app | `"motor-pricing"` |
| `environment_name` | Name of the Container Apps environment | `"pricing-env"` |
| `dir` (`[test_quotes]`) | Where the [test quotes](../index.md#test-quotes) are, when not in `tests/quotes`. `haute init` leaves it out | `"tests/quotes"` |
| `impact_dataset` | The Parquet portfolio sample `haute impact` scores. Left unset, as `haute init` leaves it, it compares your test quotes instead. `haute init` gitignores the project root's `files/`, so commit a sample you are allowed to share somewhere else (for example `tests/impact/portfolio_sample.parquet`) and point this at it | `"tests/impact/portfolio_sample.parquet"` |
| `min_approvers` | A record of how many approvals your team expects. Nothing in Haute enforces it: set the approval rule in your CI provider ([Who can start production](../ci/index.md#who-can-start-production)) | `2` |
| `provider` | The CI provider `haute init` generated workflows for | `"github"` |
| `endpoint_suffix` | The suffix the generated staging deploy passes. Staging and production push an image of the same name and tag, the commit's, so on this target it changes only the name `haute impact` prints for staging. The generated workflows hold it, so after changing it run `haute ci update` and commit the workflows | `"-staging"` |
| `endpoint_url` (`[ci.staging]`, `[ci.production]`) | The addresses of the running staging and production services, which `haute smoke` and `haute impact` call ([Docker](docker.md#step-4-give-smoke-and-impact-their-endpoints)) | `"https://motor-pricing-staging.example.com"` |

---

## Step 2: Add credentials to CI

What CI needs depends on your CI provider.

**On GitHub or GitLab**, CI pushes images to ACR as a service principal: an account made for CI, which your IT team creates ([setup below](#infrastructure-setup-one-time-done-by-it)). Add its credentials as four secrets:

| Secret name | Value |
|---|---|
| `AZURE_SUBSCRIPTION_ID` | Your Azure subscription ID |
| `AZURE_TENANT_ID` | Your Azure tenant ID |
| `AZURE_CLIENT_ID` | Your service principal app ID |
| `AZURE_CLIENT_SECRET` | Your service principal password |

How to add them: [GitHub Actions](../ci/github-actions.md#step-1-add-your-credentials-as-github-secrets) or [GitLab](../ci/gitlab.md#step-1-add-your-credentials-as-cicd-variables).

Before each staging and production deploy, the generated workflow logs in to the registry (the ACR login server in `registry`) as the service principal, with `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET`. The service principal must be allowed to push there. It needs the `AcrPush` role on the registry, or Contributor on the registry's resource group. The setup below gives it Contributor on the resource group.

Nothing in the deploy reads the other two yet, `AZURE_SUBSCRIPTION_ID` and `AZURE_TENANT_ID`. They are the rest of the service principal's sign-in to Azure, which Haute will need once it updates the container app itself. Set all four anyway: on GitHub, `haute ci secrets` and the editor's Push treat the four as the deploy's secrets, and report any that is missing.

[Step 4 of the setup](#infrastructure-setup-one-time-done-by-it) says where each of the four values comes from.

**On Azure DevOps**, the pipeline reads none of these variables. It logs in through a service connection, whose identity needs `AcrPush` and `Reader` on the registry ([Signing in to Azure](../ci/azure-devops.md#signing-in-to-azure)).

**If a model or an optimiser result is chosen from MLflow on Databricks**, add two more: `DATABRICKS_MLFLOW_HOST` and `DATABRICKS_MLFLOW_TOKEN`, the pair the editor reads ([what the token must be able to do](databricks.md#what-each-token-must-be-able-to-do)). A deploy fetches the model or result when it runs, and so does the dry run that checks each pull request, so the generated files give both to every step that resolves your pipeline. A project that reads no MLflow there leaves them unset. On GitHub the editor's Git panel counts them as missing once your pipeline needs them, and **Set from .env** stores them.

On Azure DevOps, which has no variable group for this target, add the two as variables of the pipeline itself (**Edit** → **Variables**), kept secret.

On any provider, CI needs no credentials for updating the container app: your IT team does that by hand, with its own tools and its own credentials.

---

## Step 3: Deploy by merging to main

You don't run any deploy command. When you merge to main, CI automatically:

1. Validates your pipeline and scores test quotes
2. Generates a FastAPI app and Dockerfile
3. Builds the Docker image
4. Pushes the image to your ACR
5. Finishes without creating a Container Apps revision, printing the pushed image tag

**What the image holds.** Haute's scoring runtime (Polars and NumPy among it), the packages your model files need, and every package your own code imports: the pipeline's imports (**Imports** in the Utility panel), its utility files and its nodes' code. Each is installed at the version your project has, so a package you add with `uv add` and import is in the image without a setting. A package your project has and the pipeline never imports is left out.

The deploy job succeeds once the image is pushed. It does not create a revision, so a green deploy job is not a Container Apps deployment. Until the adapter exists, the rest is done by hand after each merge:

1. **Find the image tag.** In your CI provider the deploy job is green after the image build and push. Its log shows `Image pushed: pricingregistry.azurecr.io/motor-pricing:a1b2c3d`, followed by `The azure-container-apps service was not updated` and the tag to point it at.
2. **Give the tag to your IT team.**
3. **IT creates a revision that runs that image.** In the Azure Portal:

    1. Go to your **Container App** → **Revisions**
    2. Click **Create new revision**
    3. Update the image to the tag CI printed (e.g. `pricingregistry.azurecr.io/motor-pricing:a1b2c3d`)
    4. Click **Create**

    Or using the Azure CLI:

    ```bash
    az containerapp update \
      --name motor-pricing \
      --resource-group rg-pricing \
      --image pricingregistry.azurecr.io/motor-pricing:a1b2c3d
    ```

4. **IT verifies the revision's health.**
5. **Check the new version**, once the app runs the new image. Set the service addresses in `haute.toml` (see [Docker](docker.md#step-4-give-smoke-and-impact-their-endpoints)), then run `haute smoke` and `haute impact`. Those commands do not accept `--endpoint-suffix` for this target.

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

??? note "3. Create a Container App (click to expand)"

    1. Search for **Container Apps** → click **Create**
    2. Fill in:
        - **Container app name:** e.g. `motor-pricing`
        - **Resource group:** same as above
        - **Container Apps Environment:** select the one you just created
    3. Under **Container**:
        - **Image source:** Azure Container Registry
        - **Registry:** select your ACR
        - **Image:** you can use a placeholder for now; your platform team replaces it with the image tag printed by CI after each Haute build
    4. Under **Ingress**:
        - **Ingress:** Enabled
        - **Ingress traffic:** Accepting traffic from anywhere (or limited, depending on your security needs)
        - **Target port:** `8080` (match the `port` in `haute.toml`)
    5. Click **Review + Create** → **Create**

??? note "4. Create a Service Principal for deployments (click to expand)"

    A service principal is like a special account that CI uses to push images and update the app:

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
