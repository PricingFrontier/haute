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

Your IT team gives you the registry address (the ACR login server, such as `pricingregistry.azurecr.io`). Put it in `registry`.

`resource_group`, `container_app_name` and `environment_name` are recorded for the future service-update adapter. They do not affect the current deploy.

```toml
[project]
name = "motor-pricing"
pipeline = "rating/main.py"

[deploy]
target = "azure-container-apps"
model_name = "motor-pricing"

[deploy.container]
registry = "pricingregistry.azurecr.io"
port = 8080
base_image = "python:3.11.9-slim"

[deploy.azure-container-apps]
resource_group = "rg-pricing"
container_app_name = "motor-pricing"
environment_name = "pricing-env"

[test_quotes]
dir = "tests/quotes"
```

### What each setting means

| Setting | What it does | Example |
|---|---|---|
| `target` | Tells Haute to deploy to Azure Container Apps | `"azure-container-apps"` |
| `model_name` | Used as the Docker image name | `"motor-pricing"` |
| `registry` | Your ACR login server | `"pricingregistry.azurecr.io"` |
| `port` | The port your API listens on | `8080` |
| `base_image` | The base Docker image to build from. `haute init` writes one that works. A replacement must name an exact patch version (`python:3.11.9-slim`) or a digest (`python@sha256:…`), and an official `python` image must run your project's Python (its `.python-version`) | `"python:3.11.9-slim"` for a 3.11 project |
| `resource_group` | Azure resource group containing your container app | `"rg-pricing"` |
| `container_app_name` | Name of the container app | `"motor-pricing"` |
| `environment_name` | Name of the Container Apps environment | `"pricing-env"` |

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

**On Azure DevOps**, the pipeline reads none of these variables. It logs in through a service connection, whose identity needs `AcrPush` and `Reader` on the registry ([Signing in to Azure](../ci/azure-devops.md#signing-in-to-azure)).

On any provider, CI needs no credentials for updating the container app: your IT team does that by hand, with its own tools and its own credentials.

---

## Step 3: Deploy by merging to main

You don't run any deploy command. When you merge to main, CI automatically:

1. Validates your pipeline and scores test quotes
2. Generates a FastAPI app and Dockerfile
3. Builds the Docker image
4. Pushes the image to your ACR
5. Finishes without creating a Container Apps revision, printing the pushed image tag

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

    Give these values to whoever is setting up CI secrets.
