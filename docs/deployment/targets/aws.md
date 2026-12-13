# AWS ECS

This guide covers preparing a Haute pipeline for **AWS Elastic Container Service (ECS)**.

!!! info "What is AWS ECS?"
    ECS is Amazon's service for running Docker containers in the cloud. You don't manage individual servers - AWS handles that. You tell it which Docker image to run and how much compute to allocate, and it keeps your API available. Think of it as a managed hosting service for your pricing API.

!!! warning "Haute does not update the ECS service yet"
    `haute deploy` validates the pipeline, builds its Docker image, pushes it to the configured registry, and finishes there. Haute's ECS service-update adapter is not implemented yet, so:

    - Updating the ECS service is a manual step. The CI deploy job succeeds once the image is pushed and prints the image tag. That tag is the handoff to your IT team, who point the service at it ([Step 3](#step-3-deploy-by-merging-to-main)).
    - A registry is required. Without one, `haute deploy` stops before building.
    - The generated CI's staging job has no smoke test or impact analysis for this target, because nothing runs the new image until the service is updated.

!!! note "This target needs your IT team first"
    AWS ECS involves cloud infrastructure (an ECR repository, an ECS cluster, IAM policies and credentials) that an IT or platform team sets up. If that hasn't been done yet, send them [Infrastructure setup](#infrastructure-setup-one-time-done-by-it) at the bottom of this page, which is written for them. Once they've done it, they'll give you the values you need for the steps below.

    As an analyst, your role is to configure `haute.toml` and merge to main. CI and IT handle the rest.

    If your organisation uses Databricks, the [Databricks target](databricks.md) is simpler and doesn't involve containers.

---

## Prerequisites

- **Python 3.11+** and **Haute** installed on your machine
- An **AWS account** with ECS, ECR, and IAM access (your IT team manages this)
- A Haute project initialised with the AWS ECS target - open your VS Code terminal and run:

```powershell
haute init --target aws-ecs --ci github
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
target = "aws-ecs"
model_name = "motor-pricing"
endpoint_name = "motor-pricing"

# Build and push only: for AWS ECS, `haute deploy` builds the
# scoring image, pushes it to the registry [deploy.container] names (required),
# and finishes without updating the service, which is not implemented yet.
# Point the service at the image yourself; the deploy output names the image tag.
# The generated CI stops after the push: a smoke test or impact analysis would
# test the service before it runs the new image, so run `haute smoke` and
# `haute impact` once it does.
[deploy.container]
registry = ""
base_image = "python:3.11.18-slim"

[deploy.aws-ecs]
region = "eu-west-1"
cluster = ""
service = "motor-pricing"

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

Your IT team gives you the registry address. Put it in `registry`, without the image name on the end: `123456789012.dkr.ecr.eu-west-1.amazonaws.com`, not `123456789012.dkr.ecr.eu-west-1.amazonaws.com/motor-pricing`.

`region`, `cluster` and `service` are recorded for the future service-update adapter. They do not affect the current deploy.

Leave the two `endpoint_url` lines commented out until your IT team runs the services ([Step 3](#step-3-deploy-by-merging-to-main)).

### What each setting means

| Setting | What it does | Example |
|---|---|---|
| `target` | Tells Haute to deploy to AWS ECS | `"aws-ecs"` |
| `model_name` | Used as the Docker image name | `"motor-pricing"` |
| `endpoint_name` | The name `haute smoke` and `haute impact` print for the service. It names nothing in AWS | `"motor-pricing"` |
| `registry` | Your ECR repository URI (without the image name) | `"123456789012.dkr.ecr.eu-west-1.amazonaws.com"` |
| `base_image` | The base Docker image to build from. `haute init` writes one that works. A replacement must name an exact patch version (`python:3.11.18-slim`) or a digest (`python@sha256:…`), and an official `python` image must run your project's Python (its `.python-version`) | `"python:3.11.18-slim"` for a 3.11 project |
| `port` (`[deploy.container]`) | The port your API listens on. `haute init` leaves it out, and the API listens on 8080 | `8080` |
| `region` | AWS region where your ECS cluster lives | `"eu-west-1"` |
| `cluster` | Name of your ECS cluster | `"pricing-cluster"` |
| `service` | Name of your ECS service | `"motor-pricing"` |
| `dir` (`[test_quotes]`) | Where the [test quotes](../index.md#test-quotes) are, when not in `tests/quotes`. `haute init` leaves it out | `"tests/quotes"` |
| `impact_dataset` | The Parquet portfolio sample `haute impact` scores. Left unset, as `haute init` leaves it, it compares your test quotes instead. `haute init` gitignores the project root's `files/`, so commit a sample you are allowed to share somewhere else (for example `tests/impact/portfolio_sample.parquet`) and point this at it | `"tests/impact/portfolio_sample.parquet"` |
| `min_approvers` | A record of how many approvals your team expects. Nothing in Haute enforces it: set the approval rule in your CI provider ([Who can start production](../ci/index.md#who-can-start-production)) | `2` |
| `provider` | The CI provider `haute init` generated workflows for | `"github"` |
| `endpoint_suffix` | The suffix the generated staging deploy passes. Staging and production push an image of the same name and tag, the commit's, so on this target it changes only the name `haute impact` prints for staging. The generated workflows hold it, so after changing it run `haute ci update` and commit the workflows | `"-staging"` |
| `endpoint_url` (`[ci.staging]`, `[ci.production]`) | The addresses of the running staging and production services, which `haute smoke` and `haute impact` call ([Docker](docker.md#step-4-give-smoke-and-impact-their-endpoints)) | `"https://motor-pricing-staging.example.com"` |

---

## Step 2: Add credentials to CI

CI needs AWS credentials to push images to ECR. It needs none for updating the ECS service: your IT team does that by hand, with its own tools and its own credentials.

| Secret name | Value |
|---|---|
| `AWS_ACCESS_KEY_ID` | Your AWS access key |
| `AWS_SECRET_ACCESS_KEY` | Your AWS secret key |
| `AWS_DEFAULT_REGION` | e.g. `eu-west-1` |

**If a model or an optimiser result is chosen from MLflow on Databricks**, add two more: `DATABRICKS_MLFLOW_HOST` and `DATABRICKS_MLFLOW_TOKEN`, the pair the editor reads ([what the token must be able to do](databricks.md#what-each-token-must-be-able-to-do)). A deploy fetches the model or result when it runs, and so does the dry run that checks each pull request, so the generated files give both to every step that resolves your pipeline. A project that reads no MLflow there leaves them unset. On GitHub the editor's Git panel counts them as missing once your pipeline needs them, and **Set from .env** stores them.

ECR passwords last 12 hours, so there is no registry password to store. Before each staging and production deploy, the generated workflow uses these keys to fetch a fresh password, then logs in to the `registry` in `haute.toml`.

How to add them depends on your CI provider - see [GitHub Actions](../ci/github-actions.md#step-1-add-your-credentials-as-github-secrets), [GitLab](../ci/gitlab.md#step-1-add-your-credentials-as-cicd-variables), or [Azure DevOps](../ci/azure-devops.md#step-1-create-a-variable-group-for-credentials).

---

## Step 3: Deploy by merging to main

You don't run any deploy command. When you merge to main, CI automatically:

1. Validates your pipeline and scores test quotes
2. Generates a FastAPI app and Dockerfile
3. Builds the Docker image
4. Pushes the image to your ECR repository
5. Finishes without updating the ECS service, printing the pushed image tag

**What the image holds.** Haute's scoring runtime (Polars and NumPy among it), the packages your model files need, and every package your own code imports: the pipeline's imports (**Imports** in the Utility panel), its utility files and its nodes' code. Each is installed at the version your project has, so a package you add with `uv add` and import is in the image without a setting. A package your project has and the pipeline never imports is left out.

The deploy job succeeds once the image is pushed. It does not update ECS, so a green deploy job is not an ECS deployment. Until the adapter exists, the rest is done by hand after each merge:

1. **Find the image tag.** In your CI provider the deploy job is green after the image build and push. Its log shows `Image pushed: 123456789012.dkr.ecr.eu-west-1.amazonaws.com/motor-pricing:a1b2c3d`, followed by `The aws-ecs service was not updated` and the tag to point it at.
2. **Give the tag to your IT team.**
3. **IT registers a new task-definition revision** whose image is that tag. With the AWS CLI, that is the task definition's JSON file with its `image` changed to the tag:

    ```bash
    aws ecs register-task-definition \
      --cli-input-json file://motor-pricing-task.json
    ```

4. **IT deploys that revision to the service**, waits for the service to settle on it, then verifies the service's health:

    ```bash
    aws ecs update-service \
      --cluster pricing-cluster \
      --service motor-pricing \
      --task-definition motor-pricing

    aws ecs wait services-stable \
      --cluster pricing-cluster \
      --services motor-pricing
    ```

    `--task-definition` takes the task definition's family name, `motor-pricing` here, and deploys its latest active revision, the one just registered. The wait checks every 15 seconds and gives up after ten minutes.

5. **Check the new version**, once the service runs the new image. Set the service addresses in `haute.toml` (see [Docker](docker.md#step-4-give-smoke-and-impact-their-endpoints)), then run `haute smoke` and `haute impact`. Those commands do not accept `--endpoint-suffix` for this target.

`aws ecs update-service --force-new-deployment` alone does not do this. It restarts the service's tasks on the task definition the service already has, so the image stays the same.

---

## Step 4: Test the API

Once the service is running, find the endpoint URL in the AWS Console (**ECS** → **Services** → your service → **Tasks** → **Public IP** or load balancer URL).

```python
import requests

response = requests.post(
    "http://<your-endpoint>:8080/quote",
    json=[{"IDpol": 99001, "VehPower": 7, "DrivAge": 42, "Area": "C", "VehBrand": "B12"}],
)
print(response.json())
```

---

## Troubleshooting

### "Access denied" when pushing to ECR

Your AWS credentials don't have permission to push images. Check the IAM policy includes the ECR actions listed in the infrastructure setup section.

### ECS service was not updated by Haute

Haute does not update the service. Your IT team does, with the two commands in [Step 3](#step-3-deploy-by-merging-to-main): register a task-definition revision whose image is the tag CI printed, then update the service with `--task-definition`.

If the service still runs the old image after an update, the update named no new revision. `aws ecs update-service --force-new-deployment` alone restarts the tasks on the revision the service already has.

### Container keeps restarting

Check the task logs in the AWS Console: **ECS** → **Clusters** → your cluster → **Tasks** → click the task → **Logs**. Common causes are missing dependencies or model files.

### The deploy refuses a package your pipeline imports

`haute deploy` stops before it builds anything, naming the module and where it is imported, in two cases:

- **"which no installed package provides"**. The module imports on the machine that runs the deploy but belongs to no installed package, a loose file on Python's path for example, so there is nothing for the image to install. Move the code into the pipeline's utility package ([The Utility button](../../building-models/project-files.md#the-utility-button)), or install it as a package.
- **"installed from ... and not from a package index"**. The package was installed from a folder or a URL. The image installs packages from the index by version, which would not be the same code. Install a released build of the package, or move the code into the utility package.

### Health check failing

Make sure the health check path is `/health` and the port matches your `haute.toml` `port` setting.

---

## Infrastructure setup (one-time, done by IT)

As an analyst, **you can skip this section entirely** - send this page to whoever manages your AWS account and they'll set things up for you.

??? note "1. Create an ECR repository (click to expand)"

    ECR (Elastic Container Registry) is where Docker images are stored:

    ```bash
    aws ecr create-repository \
      --repository-name motor-pricing \
      --region eu-west-1
    ```

    Note the repository URI - it looks like:
    ```
    123456789012.dkr.ecr.eu-west-1.amazonaws.com/motor-pricing
    ```

??? note "2. Create an ECS cluster (click to expand)"

    ```bash
    aws ecs create-cluster --cluster-name pricing-cluster
    ```

    Or create one in the AWS Console: **ECS** → **Clusters** → **Create Cluster**.

??? note "3. Create a task definition and service (click to expand)"

    This defines how the container runs (CPU, memory, port mappings) and keeps it running. Set this up through the AWS Console or CloudFormation.

    Key settings:

    - **Container port:** match the `port` in `haute.toml` (default 8080)
    - **Health check path:** `/health`
    - **CPU/Memory:** 256 CPU / 512 MB is fine for small workloads

??? note "4. Create an IAM user for deployments (click to expand)"

    Create an IAM user (or role) with permissions to push images and update services:

    ```json
    {
      "Version": "2012-10-17",
      "Statement": [
        {
          "Effect": "Allow",
          "Action": [
            "ecr:GetAuthorizationToken",
            "ecr:BatchCheckLayerAvailability",
            "ecr:GetDownloadUrlForLayer",
            "ecr:PutImage",
            "ecr:InitiateLayerUpload",
            "ecr:UploadLayerPart",
            "ecr:CompleteLayerUpload"
          ],
          "Resource": "*"
        },
        {
          "Effect": "Allow",
          "Action": [
            "ecs:UpdateService",
            "ecs:DescribeServices"
          ],
          "Resource": "*"
        }
      ]
    }
    ```

    Generate an access key for this user and give the **Access Key ID** and **Secret Access Key** to whoever is setting up CI secrets.
