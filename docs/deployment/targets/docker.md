# Docker

This guide covers packaging a Haute pipeline as a **Docker container** - a self-contained image that can run anywhere. The `container` target builds the image and pushes it when a registry is configured; it deliberately does **not** provision a host, create an endpoint, or start the container. Your IT team (or a separate platform workflow) runs it from there.

!!! info "What is Docker?"
    Docker is a tool that packages your application and everything it needs (Python, libraries, model files) into a single **container** - like a shipping container for software. Anyone with Docker installed can run it, regardless of what's on their machine. You don't need to understand Docker to use this target.

**Choose this target** if your company **doesn't use Databricks** and your IT team has asked you for a container image, or has said they'll handle the hosting and just need a package from you. It is also the right choice if your IT team uses Kubernetes, Docker Compose, or any other container platform you haven't heard of: you don't need to know what those are. If your organisation uses Databricks, the [Databricks target](databricks.md) is simpler and doesn't involve containers at all.

| Who | Does what |
|---|---|
| You, the analyst | **Configure `haute.toml`** and **merge to main**. You never need to install Docker, build images, or run containers yourself |
| CI | Builds the Docker image and pushes it, automatically. Docker runs on the **CI runner**, not your machine |
| Your IT team | Everything else: the registry, the hosting, the infrastructure. They take the built image and deploy it to their infrastructure |

**Steps 1-5 are for you**. The "For your IT team" section at the bottom is reference material for IT.

---

## How it works

1. **You edit your pipeline** locally and preview with `haute serve`
2. **You merge to main** - CI automatically builds a Docker image containing your pipeline and pushes it to a container registry when `registry` is configured
3. **Your IT team** (or an automated platform) runs the image as a service, exposing the API

The generated CI workflow logs in to the registry with the credentials from [Step 2](#step-2-add-registry-credentials-to-ci), then builds the image and pushes it. IT handles the infrastructure.

CI's staging job also has a smoke step and an impact step, which call the running services ([what these are](../ci/index.md#validation-and-release-controls)). They can only run once IT has given you the services' addresses ([Step 4](#step-4-give-smoke-and-impact-their-endpoints)).

Nothing in CI starts the new image, so right after a merge the staging service still runs the release before. The smoke step checks for that: each image says which commit it was built from, and the step stops, sending no quote, until the staging service runs an image of this merge's commit. Once IT (or your platform) has started that image, run the staging job again. It builds and pushes the image again, then runs the smoke and impact steps.

---

## Prerequisites

Before you start, you need:

- **Python 3.11+** installed on your machine
- **Haute** installed (`uv add haute` - see [Installing Haute](../../getting-started/installing-haute.md#installing-extras))
- A **container registry** - this is an online storage service for Docker images (like a shared drive for containers). Ask your IT team which registry your company uses - they'll give you the registry URL and credentials

If you haven't initialised your project yet, open your VS Code terminal and run:

```powershell
haute init --target container --ci github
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
target = "container"
model_name = "motor-pricing"
endpoint_name = "motor-pricing"

[deploy.container]
registry = ""
base_image = "python:3.11.18-slim"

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

Set `registry` to the address your IT team gave you for where Docker images are stored, something like `ghcr.io/yourorg` or `myregistry.azurecr.io`. If you don't know it, ask them: *"What's our container registry URL?"*

Leave the two `endpoint_url` lines commented out until [Step 4](#step-4-give-smoke-and-impact-their-endpoints).

### What each setting means

| Setting | What it does | Example |
|---|---|---|
| `target` | Tells Haute to build a Docker container | `"container"` |
| `model_name` | Used as the Docker image name | `"motor-pricing"` |
| `endpoint_name` | The name the smoke and impact steps print for the service. It names nothing in the registry | `"motor-pricing"` |
| `registry` | Where to push the image. Leave empty for local-only. | `"ghcr.io/myorg"` or `""` |
| `base_image` | The base Docker image to build from. `haute init` writes one that works. The rules for changing it are below | `"python:3.11.18-slim"` for a 3.11 project |
| `port` (`[deploy.container]`) | The [port](../before-you-start.md#quick-glossary) the API server listens on inside the container (like an extension number on a phone system). `haute init` leaves it out, and the server listens on 8080 | `8080` |
| `dir` (`[test_quotes]`) | Where the [test quotes](../index.md#test-quotes) are, when not in `tests/quotes`. `haute init` leaves it out | `"tests/quotes"` |
| `impact_dataset` | The Parquet portfolio sample the impact step scores. Left unset, as `haute init` leaves it, the impact step compares your test quotes instead. CI can read only files in the repository, and `haute init` gitignores the project root's `files/`, so commit a sample you are allowed to share somewhere else (for example `tests/impact/portfolio_sample.parquet`) and point this at it | `"tests/impact/portfolio_sample.parquet"` |
| `min_approvers` | A record of how many approvals your team expects. Nothing in Haute enforces it: set the approval rule in your CI provider ([Who can start production](../ci/index.md#who-can-start-production)) | `2` |
| `provider` | The CI provider `haute init` generated workflows for | `"github"` |
| `endpoint_suffix` | The suffix the generated staging deploy passes. Staging and production push an image of the same name and tag, the commit's, so on this target it changes only the name the impact step prints for staging. The generated workflows hold it, so after changing it run `haute ci update` and commit the workflows | `"-staging"` |
| `endpoint_url` (`[ci.staging]`, `[ci.production]`) | The addresses of the running staging and production services, which the smoke and impact steps call ([Step 4](#step-4-give-smoke-and-impact-their-endpoints)) | `"https://motor-pricing-staging.example.com"` |

The rules for changing `base_image`:

- It must name an exact patch version (`python:3.11.18-slim`) or a digest (`python@sha256:…`). A floating tag such as `python:3.11-slim` is refused before the build.
- An official `python` image must run your project's Python (its `.python-version`), so the container runs the Python CI tested.

---

## Step 2: Add registry credentials to CI

!!! tip "This step is usually done by IT"
    Your IT team will know the registry URL and credentials. Ask them to add these as CI secrets, or give them the `.env.example` file from your project.

CI needs credentials to push the Docker image to your registry. Add these as encrypted secrets in your CI provider:

| Secret name | Value |
|---|---|
| `DOCKER_USERNAME` | Your registry username |
| `DOCKER_PASSWORD` | Your registry password or access token |

How to add them depends on your CI provider - see [GitHub Actions](../ci/github-actions.md#step-1-add-your-credentials-as-github-secrets), [GitLab](../ci/gitlab.md#step-1-add-your-credentials-as-cicd-variables), or [Azure DevOps](../ci/azure-devops.md#step-1-create-a-variable-group-for-credentials).

**If a model or an optimiser result is chosen from MLflow on Databricks**, add two more: `DATABRICKS_MLFLOW_HOST` and `DATABRICKS_MLFLOW_TOKEN`, the pair the editor reads ([what the token must be able to do](databricks.md#what-each-token-must-be-able-to-do)). A deploy fetches the model or result when it runs, and so does the dry run that checks each pull request, so the generated files give both to every step that resolves your pipeline. A project that reads no MLflow there leaves them unset. On GitHub the editor's Git panel counts them as missing once your pipeline needs them, and **Set from .env** stores them.

Before each staging and production deploy, the generated workflow logs in to your registry with the two registry secrets. Where it logs in depends on the `registry` you set in [Step 1](#step-1-configure-hautetoml):

| `registry` value | Where the workflow logs in |
|---|---|
| An address, such as `ghcr.io/myorg` | The site at the front of it, `ghcr.io` |
| A name with no site in front, such as `myorg` | Docker Hub |
| Empty | Nowhere. The image stays on the CI machine |

---

## Step 3: Deploy by merging to main

You don't run any deploy command. When you merge to main, CI automatically:

1. Validates your pipeline and scores test quotes
2. Generates an API app that wraps your pipeline (with two web addresses: `/quote` for scoring and `/health` for status checks)
3. Generates a Dockerfile (a recipe that tells Docker how to build the container)
4. Builds the Docker image
5. Pushes the image to your registry when `registry` is configured (otherwise the image remains only on that CI runner)

**What the image holds.** Haute's scoring runtime (Polars and NumPy among it), the packages your model files need, and every package your own code imports: the pipeline's imports (**Imports** in the Utility panel), its utility files and its nodes' code. Each is installed at the version your project has, so a package you add with `uv add` and import is in the image without a setting. A package your project has and the pipeline never imports is left out.

Once the image is in the registry, your IT team (or a separate platform workflow) can pull and run it.

!!! success "What does success look like?"
    After the `haute deploy` step succeeds, you should see:

    1. **In the CI logs** - `✓ Deployed: motor-pricing at a1b2c3d`, followed by `Image:` and the image tag, such as `ghcr.io/yourorg/motor-pricing:a1b2c3d`
    2. **From your IT team** - confirmation that the image is running and the endpoint URL to test
    3. **In the CI workflow** - the staging job's smoke and impact steps can pass only after your IT team runs this merge's image as the staging service and you have set its address ([Step 4](#step-4-give-smoke-and-impact-their-endpoints)); the impact report compares against production once its address is set too

    A passed deploy step confirms only that validation passed and the image was packaged and pushed. It is not evidence that a live endpoint exists, and it does not make the smoke and impact steps pass by itself. The pipeline is live only after your IT team has started the image and its health checks pass.

---

## Step 4: Give smoke and impact their endpoints

Do this step once your IT team is running the image that [Step 3](#step-3-deploy-by-merging-to-main) built.

The smoke and impact steps call the running staging and production services, so they need their addresses. `haute init` writes both into `haute.toml` commented out. Uncomment them and put in the real addresses:

```toml
[ci.staging]
endpoint_suffix = "-staging"
endpoint_url = "https://motor-pricing-staging.example.com"

[ci.production]
endpoint_url = "https://motor-pricing.example.com"
```

| Situation | What happens |
|---|---|
| The staging address is not set | The smoke step stops with "No staging endpoint URL configured" |
| The staging service still runs an earlier image | The smoke step stops, naming the commit the service runs and the commit it expected. Run the staging job again once the new image is started |
| Production has not been released yet | The impact step reports a first deployment instead of a comparison. It knows from your repository, where the production job tags each release `deploy/...` |
| After the first release | Production must answer at its address. An unset address, an error status (404 included) or no answer fails the impact step |

---

## Step 5: Test the deployed API

Once your IT team has the container running, you can test it with Python:

```python
import requests

# Replace with the actual URL your IT team gives you
url = "http://<your-endpoint>:8080"

# Score a test quote
response = requests.post(
    f"{url}/quote",
    json=[{"IDpol": 99001, "VehPower": 7, "DrivAge": 42, "Area": "C", "VehBrand": "B12"}],
)
print(response.json())

# Check the service is alive
health = requests.get(f"{url}/health")
print(health.json())  # {"status": "ok", "model": "motor-pricing", ...}
```

---

## Troubleshooting

### CI fails with "authentication required" on push

The registry refused the login or the push. Check that:

- `DOCKER_USERNAME` and `DOCKER_PASSWORD` are set correctly in your CI provider
- the account may push to the `registry` in `haute.toml`
- the **Log in to the registry** step ran before the deploy. A workflow generated by an older Haute has no such step: run `haute ci update`

### CI fails during image build

Check the CI logs for the build step. A common cause is a model file that is not found: ensure all model files referenced in your pipeline are committed to the repository.

### Container crashes on startup (reported by IT)

Ask your IT team for the container logs. Common causes:

- Missing dependencies inside the image
- Model files not found - ensure they're committed and referenced correctly in your pipeline

### The deploy refuses a package your pipeline imports

`haute deploy` stops before it builds anything, naming the module and where it is imported, in two cases:

- **"which no installed package provides"**. The module imports on the machine that runs the deploy but belongs to no installed package, a loose file on Python's path for example, so there is nothing for the image to install. Move the code into the pipeline's utility package ([The Utility button](../../building-models/project-files.md#the-utility-button)), or install it as a package.
- **"installed from ... and not from a package index"**. The package was installed from a folder or a URL. The image installs packages from the index by version, which would not be the same code. Install a released build of the package, or move the code into the utility package.

### API returns errors

If the container is running but `/quote` returns errors, the pipeline is likely failing at runtime. Check the container logs for Python tracebacks. The most common cause is a schema mismatch between the request JSON and what your pipeline expects.

---

## For your IT team

As an analyst, **you can stop reading here** - your job is done after Step 5 above. The sections below are reference material for whoever manages the container registry and hosting infrastructure.

??? note "What Haute generates (click to expand)"

    When Haute deploys, it builds the image from a directory of its own under the project's `.haute_build/`, containing:

    | File | Purpose |
    |---|---|
    | `app.py` | API application (built with FastAPI) that wraps the scoring pipeline |
    | `Dockerfile` | Instructions for building the Docker image |
    | `deploy_manifest.json` | Metadata about what was deployed (version, schemas, artifacts) |
    | `artifacts/` | Copies of model files |
    | `utility/` | Your project's utility package, when the pipeline imports it |
    | `requirements.lock`, `haute.lock` | Every Python package the image installs, pinned by version and hash, resolved for Linux (`linux/amd64`) and the image's Python when Haute deploys; the image installs exactly these and resolves nothing |
    | `dependency_lock.json` | What the lock was resolved for and from; the image checks its installed packages against it as it builds |

    These are generated fresh on every deploy, in a new directory each time, which is removed once the image is built and pushed. Run `haute deploy --keep-build` to keep it for inspection.

??? note "API contract (click to expand)"

    The generated container exposes two endpoints:

    | Endpoint | Method | Purpose |
    |---|---|---|
    | `/quote` | `POST` | Send quote data (JSON object or array), receive premium results in a stable envelope |
    | `/health` | `GET` | Returns a JSON object with `"status": "ok"`, the model name, the Haute version, the commit the image was built from (`commit`) and the input and output schemas - used by infrastructure to check the service is alive, and by the smoke step to check it runs the right image |

    **Request.** `/quote` accepts a JSON object, or an array of quote objects.

    **Response.** One row per quote, in the order sent:

    ```text
    { "rows": [...], "row_count": n, "returned_rows": n, "truncated": false, "limit": 1000, "execution_metrics": {...} }
    ```

    | Case | What the caller gets |
    |---|---|
    | An array of several quotes, sent to a pipeline whose quotes can't run together (see [Requests with several quotes](../requests.md#requests-with-several-quotes)) | Each quote is answered as if sent on its own, one row per quote in order. A quote that gives no row or several fails the request with HTTP 422 (`quote_answer_rows`), naming its place. `/health` reports which kind the deployment is, under `request_rows` |
    | A result larger than `limit` | `rows` is capped at `limit`, `row_count` reports the full result size, and `truncated` is `true`. Send `Accept: application/x-ndjson` to receive every row as newline-delimited JSON instead |
    | A request body over the size limit | HTTP 413 |
    | A failure while scoring | HTTP 500 with `"error_code": "deploy_internal_error"` and a `request_id`. The container's log holds the detail under that id |

    Every response carries its id in the `X-Request-ID` header. The API uses no MLflow and no pandas: JSON in, JSON out.

??? note "Registry options (click to expand)"

    | Registry | `registry` value in `haute.toml` | Credentials needed |
    |---|---|---|
    | **Docker Hub** | `docker.io/yourname` | Docker Hub username + access token |
    | **GitHub Container Registry** | `ghcr.io/yourorg` | GitHub username + personal access token |
    | **AWS ECR** | `123456789012.dkr.ecr.eu-west-1.amazonaws.com` | AWS credentials |
    | **Azure Container Registry** | `myregistry.azurecr.io` | Azure service principal |
    | **Local only** | `""` (empty) | None needed |

??? note "Handing off the image (click to expand)"

    The Docker image is pushed to the registry configured in `haute.toml`. On the machine that built it, you can also export it as a `.tar` file, using its full tag (which includes the registry when one is configured):

    ```bash
    docker save ghcr.io/yourorg/motor-pricing:a1b2c3d > motor-pricing.tar
    ```

    The image can run on any platform that supports Docker containers - Kubernetes, Docker Compose, AWS ECS, Azure Container Apps, or others. What the platform needs to know:

    - The container answers `POST /quote` and `GET /health` on the configured port (default 8080). Send traffic and health checks there.
    - It needs no environment variables at runtime. A model or an Apply Optimisation result taken from an MLflow run or registered model is packed into the image when Haute deploys, so the container needs no MLflow credentials. The deploy job does: [Step 2](#step-2-add-registry-credentials-to-ci) names them.
