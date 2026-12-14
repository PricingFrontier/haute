# Setting Up on Azure

Everything a workbench project needs on Azure DevOps, Azure Container Apps and Azure SQL before its first release, in the order to make it. Your IT team does most of it, once. Each step links to the page that explains it.

| Step | Who does it |
|---|---|
| 1. The project | The pricing team |
| 2. The registry | Your IT team makes it. The pricing team names it in `haute.toml` |
| 3. The databases | Your database's owners, with your IT team for the network |
| 4. The Container Apps environment and the two apps | Your IT team. The pricing team names the apps in `haute.toml` |
| 5. Underwriters' sign-in | Your IT team |
| 6. Azure DevOps | Your IT team |
| 7. The databases' users | Your database's owners |
| 8. Your machine and the tables | The pricing team |
| 9. The first release | The pricing team |
| 10. A dev app, if you want one | All three, as for steps 4 to 7 |

The examples name the staging app `motor-staging` and the production app `motor`, as `haute.toml`'s examples do: use your own names.

!!! note "On GitHub or GitLab"
    These steps follow a repository on Azure DevOps. On GitHub or GitLab, CI signs in as a
    service principal held in the repository's secrets or variables in place of step 6's
    service connection ([What your IT team sets up](targets/azure-container-apps.md#what-your-it-team-sets-up)),
    and the workflows are set up as [GitHub Actions](ci/github-actions.md) or
    [GitLab](ci/gitlab.md) says.

---

## 1. The project

- Run `haute init` and answer:

    | It asks | Answer |
    |---|---|
    | How the project prices quotes | **Workbench** |
    | Where the repository is | **Azure DevOps** |
    | Where the app runs | **Azure Container Apps** |
    | The database that holds the saved quotes | **SQL Server** |
    | How you sign in to it | **Microsoft Entra ID** |

    It writes `haute.toml`, `connections.toml`, `.env.example` and `azure-pipelines.yml`.

- Push the project to its repository in Azure Repos.

## 2. The registry

- Make an Azure Container Registry, where each release's image is pushed. In `haute.toml`, name it in `[deploy.container]` as `registry` ([The image](targets/azure-container-apps.md#the-image)).
- **With no public access**, the registry is Premium, with a private endpoint in a network that both the agents (step 6) and the Container Apps environment (step 4) reach. Link its private DNS zone, `privatelink.azurecr.io`, to that network, and check the zone holds the endpoint's two records: one for the registry and one for its data endpoint (`<registry>.<region>.data`). Without them, neither the agents nor the apps reach the registry.

## 3. The databases

- **A server**: an Azure SQL logical server with a Microsoft Entra ID administrator, or a Managed Instance ([Azure SQL Managed Instance](database/access.md#azure-sql-managed-instance)). **Microsoft Entra-only authentication** can be on ([Signing in on Azure](database/access.md#signing-in-on-azure)).
- **On a Managed Instance, an identity for the instance, holding the Directory Readers role** in Microsoft Entra ID or the Microsoft Graph permissions it stands for, before step 7 makes its users. An instance made from the Azure CLI or a template has no identity unless one is asked for (`az sql mi update --assign-identity` gives it one). Without an identity, step 7's `CREATE USER ... FROM EXTERNAL PROVIDER` fails with "Server identity is not configured"; with one that holds neither, with "Server identity does not have Azure Active Directory Readers permission".
- **A database for each environment**: `dev`, `staging` and `prod`. Environments can instead share a database, each in a SQL schema of its own (`HAUTE_STORE_SCHEMA`).
- **A way in from your team's machines** to `dev`, and to each database they run the schema's SQL on or compare in **Schema** ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)).
- **A way in from the apps' Container Apps environment.** Decide how now: the environment's network is chosen when step 4 makes it, and it must be one that reaches the database. Make the way in once that environment exists ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)). On a Managed Instance reached at its address inside your network, it is port 1433 from the environment's subnet to the instance's whole subnet, whichever connection type the instance uses ([Microsoft's connection types](https://learn.microsoft.com/azure/azure-sql/managed-instance/connection-types-overview)); through a private endpoint, port 1433 to the endpoint's address ([Microsoft's private endpoints](https://learn.microsoft.com/azure/azure-sql/managed-instance/private-endpoint-overview)).

## 4. The Container Apps environment and the two apps

**The Container Apps environment.**

- **Its network.** When the database or the registry can only be reached inside your network, make the environment on your network: its network is chosen when it is made.
- **No public address.** If its apps must have no public address, make the environment internal. Give it a private DNS zone for its domain, holding a wildcard record and a record for the domain itself, both pointing to the environment's static address.
- **Outbound through a firewall.** Sending an environment's outbound traffic through a firewall needs a workload profiles environment, which is chosen when the environment is made. Allow what Microsoft's [Use Azure Firewall with Azure Container Apps](https://learn.microsoft.com/azure/container-apps/use-azure-firewall) lists for every environment and for managed identity, and for Azure Container Registry when the registry has no private endpoint. When the logs go to Log Analytics, also allow the `AzureMonitor` service tag on port 443 from Microsoft's [network requirements](https://learn.microsoft.com/azure/container-apps/firewall-integration#outbound). The apps reach nothing else outside your network, apart from an Import's connections.
- **Its logs.** Keep them. When the app gives an underwriter an incident id, the details of that incident are only in the app's log.

**Two Container Apps**, one for staging and one for production, each with:

| Setting | Value |
|---|---|
| Image | Any image to start from: the first rollout replaces it |
| Ingress | Enabled and external, which means reachable from outside the Container Apps environment, not necessarily from the internet. The CI jobs must reach the app's address, and each release's own address beside it under the environment's domain. Its target port is the `port` in `[deploy.container]` (8080 as `haute init` writes it) |
| Revision mode | Single |
| Identity | A managed identity: its system-assigned one, or a user-assigned one attached to it |
| Registry | **AcrPull** on the registry for that identity, and the registry set on the app to pull with that same identity, for each app: `az containerapp registry set --name <app> --resource-group <resource group> --server <registry>.azurecr.io --identity system` with its system-assigned identity, or with `--identity <the user-assigned identity's resource ID>` in place of `system`. Without it a new release never starts |
| Environment variables | `HAUTE_ENVIRONMENT` (`staging` or `prod`), `HAUTE_STORE_SERVER` and `HAUTE_STORE_DATABASE`, and `HAUTE_STORE_SCHEMA` or a user-assigned identity's client ID when you use them ([Where the database is](database/quote-store.md#where-the-database-is)). A workbench with Imports also needs each Import's connection variables ([An Import's connections](database/quote-store.md#an-imports-connections)) |
| CPU and memory | Enough for your pipeline's models. An app may scale to zero: its first request then waits while a replica starts |
| Scale | At most **one** replica: a minimum of 0 or 1 and a maximum of 1. Single revision mode doesn't limit replicas, and Azure allows up to ten by default. The app keeps who is editing each quote in its own memory, so a second replica would let two underwriters edit the same quote at once |

In `haute.toml`, name each app and its resource group in `[workbench.app.staging]` and `[workbench.app.prod]` ([The apps](targets/azure-container-apps.md#the-apps)).

## 5. Underwriters' sign-in

One app registration in Microsoft Entra ID signs underwriters in to both apps. It has:

- a redirect URI for each app, `https://<the app's address>/.auth/login/aad/callback`, with ID tokens issued;
- version 2 access tokens (`api.requestedAccessTokenVersion` 2 in its manifest), so that a token CI asks for names the registration's client ID as its audience;
- a client secret, which the apps' built-in authentication holds. It expires, so note the date ([What your IT team looks after](targets/azure-container-apps.md#what-your-it-team-looks-after));
- if you set `edit_role`: the app role it names, which users and groups can hold, assigned to the underwriters who quote ([Signing underwriters in](targets/azure-container-apps.md#signing-underwriters-in)).

On each app, turn on built-in authentication with Microsoft as its identity provider:

- the registration's client ID and secret, with the issuer `https://login.microsoftonline.com/<tenant ID>/v2.0`;
- allowed token audiences: the client ID and `api://<client ID>`;
- authentication required, with a request that has none sent to the sign-in page, and HTTPS only.

**CI signs in through the registration too**, to check each rollout and to compare staging with production. If the registration's enterprise application requires assignment, assign CI's identity to it as well, through Microsoft Graph or PowerShell. Without the assignment, CI gets no token to check the app. The role to assign depends on the registration:

- **It has no app roles:** assign the default access role.
- **It has app roles, such as the one `edit_role` names:** give it an app role that applications can hold, and assign that one. Don't assign `edit_role`'s role: CI only prices and reads quotes.

## 6. Azure DevOps

Your IT team creates the service connection `haute-azure`, two environments (`staging` and `production`), the pipeline, and an agent pool of your own when the registry or the apps can only be reached inside your network. They also give the connection's identity its roles, assign it to step 5's sign-in registration where that registration requires assignment, and give the pipeline permission to use each of these. [Setting up](ci/azure-devops.md#setting-up) on the Azure DevOps Pipelines page is the full list, with each item's settings.

**When the agents' outbound traffic goes through a firewall**, allow what Microsoft lists for [self-hosted agents](https://learn.microsoft.com/azure/devops/organizations/security/allow-list-ip-url), and for Haute's jobs:

| For | Hosts |
|---|---|
| Python packages | `pypi.org`, `files.pythonhosted.org` |
| The image's base image | Its registry. For the official `python` image on Docker Hub: `registry-1.docker.io`, `auth.docker.io` and the hosts Docker serves image layers from. Docker's own list names `production.cloudfront.docker.com` and Microsoft's names `production.cloudflare.docker.com`: allow both |
| Packages the image installs | `deb.debian.org` |
| The packaged app test's SQL Server | `mcr.microsoft.com`, `*.data.mcr.microsoft.com` |
| The agent's own package sources | Every source the agent's `apt-get` reads: a job runs `sudo apt-get update`, which fails if one is refused. On Azure's Ubuntu image, `azure.archive.ubuntu.com`, `esm.ubuntu.com` and `packages.microsoft.com` |
| Signing in to Azure and changing the apps | `login.microsoftonline.com`, `management.azure.com` |

The registry and the apps are reached inside your network when they are private: each app's address and the names under its Container Apps environment's domain. A job's `UsePythonVersion` step may also ask `api.github.com`; refusing it does no harm once the project's Python is in the agent's tool cache. Haute has no setting for a proxy or a package mirror: the jobs reach these hosts directly.

Check two things there before starting: the production stage needs Azure DevOps Services, and both environments must exist before the first run on `main`.

Those two environments are Azure DevOps' own, which the pipeline's stages deploy to. They are not Haute's `staging` and `prod` environments, nor step 4's Container Apps environment.

## 7. The databases' users

- In each hosted database, a user for its app's identity, with the privileges the app checks for as it starts ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)).
- Your team's access, best given to a Microsoft Entra ID group ([Signing in on Azure](database/access.md#signing-in-on-azure)).

## 8. Your machine and the tables

- Fill in each server and database in `connections.toml`: `dev` first, and the staging and production databases if you compare your schema with them ([On your machine](database/quote-store.md#on-your-machine)).
- Make the tables before the first release:

    1. Open **Schema** and choose `dev` in **Database**.
    2. Press **Export SQL** and download the script.
    3. Run it on `dev`, staging and production.

    One script serves all three when their tables are in the same SQL schema. An environment with a schema of its own needs its own script ([Changing an environment's tables](database/changes.md#changing-an-environments-tables)).

    A release whose database lacks its tables opens no quote, and its run fails ([When the tables don't fit the release](database/changes.md#when-the-tables-dont-fit-the-release)).

- `haute app serve` then opens the app on `dev`'s database, signed in as you ([Trying the app on your machine](index.md#trying-the-app-on-your-machine)).

## 9. The first release

- Merge a change to `main`. The run builds the image, pushes it, rolls the staging app out to it and checks it. Its impact report says there is nothing to compare yet, since production has no release.
- Start the production stage from the run's page ([Releasing](ci/azure-devops.md#releasing)).
- Open each app's address and sign in as an underwriter would.

## 10. A dev app, if you want one

A dev app lets your team try a branch on a hosted app before merging it ([Trying a branch on the dev app](releasing.md#trying-a-branch-on-the-dev-app)):

- A third Container App, `motor-dev`, made as step 4's are, with `HAUTE_ENVIRONMENT` `dev` and `dev`'s database. Add its address as a redirect URI on step 5's registration, and set its built-in authentication as the others'.
- In `dev`'s database, a user for the dev app's identity (step 7).
- The second service connection, a branch control check on `haute-azure`, and the `dev` environment ([A dev app](ci/azure-devops.md#a-dev-app)).
- In `haute.toml`, name the app and its resource group in `[workbench.app.dev]`, commit, and merge to `main`; then merge `main` into the branches you want to try. The pipeline already holds the dev stage.
