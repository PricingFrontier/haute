# Azure Container Apps

Where the app runs is in `haute.toml`, as `haute init` wrote it. Azure Container Apps is the only host Haute supports so far: the staging app and the production app are a Container App each, and so is the dev app, if you have one.

---

## The apps

For each environment, name the Container App its app runs as, and that Container App's resource group. Your IT team gives you both:

```toml
[workbench.app.dev]
resource_group = ""
container_app = ""

[workbench.app.staging]
resource_group = "pricing-rg"
container_app = "marine-staging"

[workbench.app.prod]
resource_group = "pricing-rg"
container_app = "marine"
```

The dev app is optional: it lets you try a branch on a hosted app before you merge it ([Trying a branch on the dev app](../releasing.md#trying-a-branch-on-the-dev-app)).

- While both of `[workbench.app.dev]`'s values are empty, as `haute init` writes them, the project has no dev app.
- Your workflows hold the dev stage either way. Until your IT team has made the dev app and you have filled both values in and committed them, it fails, saying what is missing ([Trying a branch on the dev app](../releasing.md#trying-a-branch-on-the-dev-app)).
- In a project made before Haute wrote `[workbench.app.dev]`, add that section to `haute.toml` yourself, as above. Then run `haute ci update`, as after any upgrade of Haute, to get the dev stage. On Azure DevOps, also name the dev stage's service connection ([A dev app](../ci/azure-devops.md#a-dev-app)):

```toml
[ci.dev]
service_connection = "haute-azure-dev"
```

## Signing underwriters in

Azure's built-in authentication signs underwriters in, and the app refuses anyone Azure has not signed in. Underwriters never sign in to the quote store's database: the app reads and writes their quotes as itself ([Signing in on Azure](../database/access.md#signing-in-on-azure)).

To limit who may change quotes, set `edit_role` to an app role:

```toml
[workbench.app]
host = "azure-container-apps"
edit_role = "Quotes.Edit"
```

- Underwriters who hold that app role can change quotes. Everyone else the host signs in can only read them.
- Without `edit_role`, everyone the host signs in can change quotes.
- When the app can't read a request's roles, it refuses the request rather than guess.

### Setting up the app role

Your IT team makes the app role and gives it to the underwriters who quote, in Microsoft Entra ID. Azure's built-in authentication then passes each signed-in person's roles to the app with every request, and the app reads them from there.

1. **Make the role** on each registration that signs underwriters in: one for staging and production, and one for the dev app ([section 11](../setting-up-on-azure.md#11-underwriters-sign-in)). In the Microsoft Entra admin center, open **App registrations**, choose **All applications**, and choose the registration. Under **App roles**, choose **Create app role** and fill in:

    | Field | What to enter |
    |---|---|
    | **Display name** | A name people will recognise, such as `Quote editors` |
    | **Allowed member types** | **Users/Groups** |
    | **Value** | Exactly what `edit_role` holds, such as `Quotes.Edit`. It can't contain spaces |
    | **Description** | What the role allows, such as `Changes quotes` |
    | **Do you want to enable this app role?** | Ticked |

2. **Give it to the underwriters who quote.** Open **Enterprise apps**, choose the same application, and under **Users and groups** choose **Add user/group**. Pick the people or a group, choose the role under **Select a role**, and press **Assign**. Giving the role to a group needs Microsoft Entra ID P1 or P2.
3. **Check each app.** `edit_role` names one role for every app, so both registrations hold it with the same value. Sign in as someone who holds the role and as someone who doesn't: the first can change a quote, and the second can only read it.

Once a registration has an app role, CI's identity needs an app role of its own wherever the application requires assignment ([section 12](../setting-up-on-azure.md#12-azure-devops)).

## The image

`[deploy.container]` holds the image's settings: the base image it is built on, which `haute init` pinned to your project's Python, and the registry it is published to.

```toml
[deploy.container]
registry = "pricingacr.azurecr.io/pricing"
port = 8080
base_image = "python:3.11.9-slim"
```

The base image must run the Python in `.python-version`, the one CI tests the project on. If you change that file, change `base_image` to match: the build refuses an official `python` image on another version, and says what to write.

The image is built from the release (in Docker's terms, the release is the image's build context):

- `haute app build --image <tag>` builds the image with Docker;
- `haute app build --push` builds it, pushes it to the registry and prints the image by digest, as the workflows do once a change merges ([Releasing](../releasing.md)).

The image installs the scoring runtime and the quote store's packages, with the driver of each database your environments name ([Quote Store](../database/quote-store.md#environments)). Install `haute[sqlserver]` or `haute[postgresql]` wherever you build the release: the image installs the versions installed there.

## What your IT team sets up

Your IT team sets these up once, in the order [Setting Up on Azure](../setting-up-on-azure.md) gives. This table says why each is needed. Where a section of Setting Up on Azure sets an item, the table names the section.

| What | Why |
|---|---|
| An identity for CI. On Azure DevOps, a service connection, so the pipeline holds no secret ([section 12](../setting-up-on-azure.md#12-azure-devops)). On GitHub and GitLab, one service principal, its tenant, client ID, secret and subscription in the CI secrets `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET` and `AZURE_SUBSCRIPTION_ID` | CI pushes the image, rolls the apps out and compares them as this identity |
| AcrPush on the registry, and Container Apps Contributor on both apps, for that identity. A service connection's identity needs Reader on the registry too | To push the image, and to change and tag the apps |
| Revision mode: Single ([section 10](../setting-up-on-azure.md#10-the-apps)) | One release takes requests at a time |
| Scale: at most one replica ([section 10](../setting-up-on-azure.md#10-the-apps)) | The app keeps who is editing each quote in its own memory, so a second replica would let two underwriters edit the same quote at once. Single revision mode doesn't limit replicas |
| Ingress: external ([section 9](../setting-up-on-azure.md#9-the-container-apps-environment)) | The check asks the new release at its own address, then at the app's |
| Built-in authentication on each app ([section 11](../setting-up-on-azure.md#11-underwriters-sign-in)), which CI's identity signs in through too ([section 12](../setting-up-on-azure.md#12-azure-devops)) | Underwriters sign in through it, and so do the check and the comparison |
| Identity and Registry ([section 10](../setting-up-on-azure.md#10-the-apps)) | The app pulls each release's image as itself: without it a new release never starts |
| Ingress target port ([section 9](../setting-up-on-azure.md#9-the-container-apps-environment)) | The image serves the app on that port |
| Environment variables ([section 9](../setting-up-on-azure.md#9-the-container-apps-environment)) | Which environment the app is, and where its database is ([Where the database is](../database/quote-store.md#where-the-database-is)) |

For a dev app, also:

| What | Why |
|---|---|
| The dev app (sections [9](../setting-up-on-azure.md#9-the-container-apps-environment) and [10](../setting-up-on-azure.md#10-the-apps)) | Branches are tried on it |
| A sign-in registration of the dev app's own ([section 11](../setting-up-on-azure.md#11-underwriters-sign-in)) | The dev stage's identity can read the dev app's settings, its registration's client secret among them. With the registration staging and production use, a branch could sign in to them as that registration |
| A second identity for CI, the dev stage's own, with AcrPush on the registry and Container Apps Contributor on the dev app alone. It signs in to the dev app as the first does to the others. On GitHub and GitLab its values go in the secrets `DEV_AZURE_TENANT_ID`, `DEV_AZURE_CLIENT_ID`, `DEV_AZURE_CLIENT_SECRET` and `DEV_AZURE_SUBSCRIPTION_ID`. On Azure DevOps it is the service connection `[ci.dev] service_connection` names ([A dev app](../ci/azure-devops.md#a-dev-app)) | The dev stage runs on any branch, whose workflow whoever pushes the branch can change, so it holds no rights on staging or production |
| The first identity restricted to `main`'s runs, where your CI provider can do that: protected variables on GitLab, a branch control check on the service connection on Azure DevOps | Only `main`'s runs should roll out staging and production. GitHub gives repository secrets to a workflow on any branch, so there the first identity stays within reach of a branch |

### Pasting from Excel without a prompt

The first time an underwriter pastes numbers from Excel, the browser asks whether the app may see the clipboard. To allow it for everyone, add the app's address, such as `https://quotes.example.com`, to the `ClipboardAllowedForUrls` policy of [Microsoft Edge](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-browser-policies/clipboardallowedforurls) and [Chrome](https://chromeenterprise.google/policies/#ClipboardAllowedForUrls), in Group Policy or Intune. Without it, or if an underwriter chooses **Block**, numbers are pasted as Excel shows them, and a message says so.

## What your IT team looks after

From then on, your IT team looks after:

| What | Why |
|---|---|
| The client secret of each sign-in registration, which its apps' built-in authentication holds | It expires on the date your IT team gave it. Once it has, nobody can sign in to its apps until it is renewed and set on each of them again ([Renewing a sign-in secret](../setting-up-on-azure.md#renewing-a-sign-in-secret)) |
| The secret of a service connection or service principal CI signs in with, if it has one | It expires too. A connection that signs in by workload identity federation has none |
| `base_image` in `[deploy.container]` | It is pinned to one Python patch release, which stops receiving fixes: raise it from time to time and release |
| The registry's images | An app starts each new replica from the image it runs, and a failed release is replaced by the image before it: a clean-up rule must leave both |

## How many quotes it prices at once

The app prices four quotes at a time. To change that, ask your IT team to set the environment variable `HAUTE_APP_PRICING_WORKERS` to another number on the Container App. Each quote being priced holds one of those places.

- A quote that takes more than 60 seconds to price is answered as timed out, but holds its place until the pricing ends.
- While every place is taken, a new quote is refused as busy, with a message to try again in a few seconds, rather than made to wait.
