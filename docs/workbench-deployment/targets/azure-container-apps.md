# Azure Container Apps

Where the app runs is in `haute.toml`, as `haute init` wrote it. Azure Container Apps is the host so far: the staging app and the production app are a Container App each, and so is the dev app, if you have one.

---

## The apps

Name the Container App each environment's app runs as, which your IT team gives you:

```toml
[workbench.app.dev]
resource_group = ""
container_app = ""

[workbench.app.staging]
resource_group = "pricing-rg"
container_app = "motor-staging"

[workbench.app.prod]
resource_group = "pricing-rg"
container_app = "motor"
```

The dev app is optional: it lets you try a branch on a hosted app before you merge it ([Trying a branch on the dev app](../releasing.md#trying-a-branch-on-the-dev-app)).

- While both of `[workbench.app.dev]`'s values are empty, as `haute init` writes them, the project has no dev app.
- Your workflows hold the dev stage either way. It fails, saying what is missing, until your IT team has made the dev app and you have filled both values in and committed them.
- A project made before Haute wrote `[workbench.app.dev]` adds the table itself, as above, and runs `haute ci update`, as after any upgrade of Haute, to get the dev stage. On Azure DevOps it also names the dev stage's service connection ([A dev app](../ci/azure-devops.md#a-dev-app)):

```toml
[ci.dev]
service_connection = "haute-azure-dev"
```

## Signing underwriters in

Azure's built-in authentication signs underwriters in, and the app refuses anyone it has not. Underwriters never sign in to the quote store's database: the app reads and writes their quotes as itself ([Signing in on Azure](../database/access.md#signing-in-on-azure)).

`edit_role`, if you set it, is the app role that may change quotes: everyone else the host signs in can only read them. Ask your IT team to give the app role to the underwriters who quote, and to pass roles to the app. The app refuses a request whose roles it can't read rather than guess.

```toml
[workbench.app]
host = "azure-container-apps"
edit_role = "Quotes.Edit"
```

## The image

The app's image is built on the base image `haute init` pinned to your project's Python, in `[deploy.container]`, where you also name the registry it is published to:

```toml
[deploy.container]
registry = "pricingacr.azurecr.io/pricing"
port = 8080
base_image = "python:3.11.9-slim"
```

The release is the image's build context:

- `haute app build --image <tag>` builds the image with Docker;
- `haute app build --push` builds it, pushes it to the registry and prints the image by digest, as the workflows do once a change merges ([Releasing](../releasing.md)).

The image installs the scoring runtime and the quote store's packages, with the driver of each database your environments name ([Quote Store](../database/quote-store.md#environments)).

## What your IT team sets up

Your IT team sets these up once, in the order [Setting Up on Azure](../setting-up-on-azure.md) gives. This table says why each is needed.

| What | Why |
|---|---|
| An identity for CI. On GitHub and GitLab, one service principal, its tenant, client ID, secret and subscription in the CI secrets `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET` and `AZURE_SUBSCRIPTION_ID`. On Azure DevOps, a service connection, so the pipeline holds no secret ([Signing in to Azure](../../deployment/ci/azure-devops.md#signing-in-to-azure)) | CI pushes the image, rolls the apps out and compares them as this identity |
| AcrPush on the registry, and Container Apps Contributor on both apps, for that identity; for a service connection's, Reader on the registry too | To push the image, and to change and tag the apps |
| Single revision mode on each app | One release takes requests at a time |
| External ingress on each app: an address outside its Container Apps environment, which need not be open to the internet as long as the CI jobs can reach it, with each release's own address beside it under the environment's domain | The check asks the new release at its own address, then the app's |
| Azure's built-in authentication with Microsoft Entra ID on each app, letting CI's identity sign in ([Underwriters' sign-in](../setting-up-on-azure.md#5-underwriters-sign-in)) | Underwriters sign in through it, and so do the check and the comparison |
| A managed identity on each app, with AcrPull on the registry, and the registry set on the app to pull with it | The app pulls each release's image as itself: without it a new release never starts |
| The ingress target port of each app, the `port` in `[deploy.container]` | The image serves the app on that port |
| `HAUTE_ENVIRONMENT`, `HAUTE_STORE_SERVER` and `HAUTE_STORE_DATABASE` on each app | Which environment the app is, and where its database is ([Where the database is](../database/quote-store.md#where-the-database-is)) |

For a dev app, also:

| What | Why |
|---|---|
| The dev app, made as the others are, with `HAUTE_ENVIRONMENT` `dev` and the `dev` database | Branches are tried on it |
| A second identity for CI, the dev stage's own, with AcrPush on the registry and Container Apps Contributor on the dev app alone, signing in to the dev app as the first does to the others. On GitHub and GitLab its values go in the secrets `DEV_AZURE_TENANT_ID`, `DEV_AZURE_CLIENT_ID`, `DEV_AZURE_CLIENT_SECRET` and `DEV_AZURE_SUBSCRIPTION_ID`; on Azure DevOps it is the service connection `[ci.dev] service_connection` names | The dev stage runs on any branch, whose workflow whoever pushes the branch can change, so it holds no rights on staging or production |
| The first identity held to `main` where your CI provider can hold it: protected variables on GitLab, a branch control check on the service connection on Azure DevOps | Only `main`'s runs should roll out staging and production. GitHub gives repository secrets to a workflow on any branch, so there the first identity stays within reach of a branch |

## What your IT team looks after

From then on, your IT team looks after:

| What | Why |
|---|---|
| The client secret of the sign-in registration, which each app's built-in authentication holds | It expires on the date your IT team gave it. Once it has, nobody can sign in to the app until it is renewed and set on each app again |
| The secret of a service connection or service principal CI signs in with, if it has one | It expires too. A connection that signs in by workload identity federation has none |
| `base_image` in `[deploy.container]` | It is pinned to one Python patch release, which stops receiving fixes: raise it from time to time and release |
| The registry's images | An app starts each new replica from the image it runs, and a failed release is replaced by the image before it: a clean-up rule must leave both |

## How many quotes it prices at once

The app prices four quotes at once; set `HAUTE_APP_PRICING_WORKERS` to change that.

- A pricing that runs past 60 seconds is answered as timed out, but keeps its place until it ends.
- While every place is taken, a quote is refused as busy, to be priced again in a few seconds, rather than waiting.
