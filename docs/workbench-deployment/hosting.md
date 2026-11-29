# Hosting

Where the app runs is in `haute.toml`, as `haute init` wrote it. Azure Container Apps is
the host so far: the staging app and the production app are a Container App each.

## Signing underwriters in

Azure's built-in authentication signs underwriters in, and the app refuses anyone it has
not. Underwriters never sign in to the quote store's database: the app reads and writes
their quotes as itself ([Signing in on Azure](quote-store.md#signing-in-on-azure)).

`edit_role`, if you set it, is the app role that may change quotes: everyone else the
host signs in reads them. Ask your IT team to give the app role to the underwriters who
quote, and to pass roles to the app; the app refuses a request whose roles it cannot
read rather than guess:

```toml
[workbench.app]
host = "azure-container-apps"
edit_role = "Quotes.Edit"
```

## The apps

Name the Container App each environment's app runs as, which your IT team gives you:

```toml
[workbench.app.staging]
resource_group = "pricing-rg"
container_app = "motor-staging"

[workbench.app.prod]
resource_group = "pricing-rg"
container_app = "motor"
```

## The image

The app's image is built on the base image `haute init` pinned to your project's Python
in `[deploy.container]`, where you also name the registry it is published to. The release
is the image's build context: `haute app build --image <tag>` builds it with Docker, and
`haute app build --push` builds it, pushes it to the registry and prints the image by
digest, as the workflows do once a change merges
([Releasing](releasing.md)). The image installs
the scoring runtime and the quote store's packages, with the driver of each database your
environments name ([Quote Store](quote-store.md#environments)):

```toml
[deploy.container]
registry = "pricingacr.azurecr.io/pricing"
port = 8080
base_image = "python:3.11.9-slim"
```

## What your IT team sets up

Your IT team sets up, once, for each app, in the order
[Setting Up on Azure](setting-up-on-azure.md) gives:

| What | Why |
|---|---|
| An identity for CI. On GitHub and GitLab, one service principal: its tenant, client ID, secret and subscription in the CI secrets `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET` and `AZURE_SUBSCRIPTION_ID`. On Azure DevOps, a service connection, so the pipeline holds no secret ([Signing in to Azure](../deployment/ci/azure-devops.md#signing-in-to-azure)) | CI pushes the image, rolls the apps out and compares them as it |
| AcrPush on the registry, and Container Apps Contributor on both apps, for that identity; for a service connection's, Reader on the registry too | to push the image, and to change and tag the apps |
| Single revision mode and external ingress on each app: an address outside its Container Apps environment, which need not be open to the internet as long as the CI jobs can reach it, and each release's own address beside it under the environment's domain | one release at a time, and addresses the check can reach: it asks the new release at its own address, then the app's |
| Azure's built-in authentication with Microsoft Entra ID on each app, letting that identity sign in ([Underwriters' sign-in](setting-up-on-azure.md#5-underwriters-sign-in)) | underwriters sign in through it, and so do the check and the comparison |
| A managed identity on each app, with AcrPull on the registry, and the registry set on the app to pull with it | the app pulls each release's image as itself: without it a new release never starts |
| The ingress target port of each app, the `port` in `[deploy.container]` | the image serves the app on that port |
| `HAUTE_ENVIRONMENT`, `HAUTE_STORE_SERVER` and `HAUTE_STORE_DATABASE` on each app | which environment the app is and where its database is ([Where the database is](quote-store.md#where-the-database-is)) |

And looks after, from then on:

| What | Why |
|---|---|
| The client secret of the sign-in registration, which each app's built-in authentication holds | it expires on the date your IT team gave it; once it has, nobody can sign in to the app until it is renewed and set on each app again |
| The secret of a service connection or service principal CI signs in with, if it has one | it expires too; a connection that signs in by workload identity federation has none |
| `base_image` in `[deploy.container]` | it is pinned to one Python patch release, which stops receiving fixes; raise it from time to time and release |
| The registry's images | an app starts each new replica from the image it runs, and a failed release is replaced by the image before it: a clean-up rule must leave both |

## How many quotes it prices at once

The app prices four quotes at once; set `HAUTE_APP_PRICING_WORKERS` to change that. A
pricing that runs past 60 seconds is answered as timed out but keeps its place until it
ends, and while every place is taken a quote is refused as busy, to be priced again in a
few seconds, rather than waiting.
