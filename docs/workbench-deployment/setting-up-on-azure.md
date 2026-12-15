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

- **If the registry, the databases or the apps are to have no public access**, read [Before you start: the network](#before-you-start-the-network) first. Some of the Container Apps environment's network settings can't be changed once it is made.
- **When your IT team has finished**, the pricing team needs the names and addresses in [What the pricing team fills in](#what-the-pricing-team-fills-in).

The examples name the staging app `marine-staging` and the production app `marine`, as `haute.toml`'s examples do: use your own names.

!!! note "On GitHub or GitLab"
    These steps follow a repository on Azure DevOps. On GitHub or GitLab, CI signs in as a
    service principal held in the repository's secrets or variables in place of step 6's
    service connection ([What your IT team sets up](targets/azure-container-apps.md#what-your-it-team-sets-up)),
    and the workflows are set up as [GitHub Actions](ci/github-actions.md) or
    [GitLab](ci/gitlab.md) says.

---

## Before you start: the network

Most companies keep the registry, the database and the apps off the internet, on an Azure virtual network of their own. Each step says what that needs. This section puts it in one place, so the network can be planned before step 2.

| What | With no public access | Step |
|---|---|---|
| The registry | Premium, with **Public network access** disabled and a private endpoint | 2 |
| The databases | A Managed Instance reached at its VNet-local endpoint, or a private endpoint. On an Azure SQL logical server, also **Public network access** set to **Disabled**: adding a private endpoint leaves it on | 3 |
| The Container Apps environment | On a subnet of your virtual network, with **Internal** accessibility | 4 |
| The pipeline's agents | Self-hosted agents, in an agent pool of your own, on a network that reaches the registry and the apps | 6 |

The traffic to allow inside your network, all of it TCP:

| From | To | Port | For |
|---|---|---|---|
| The Container Apps environment's subnet | A Managed Instance: its whole subnet, at its VNet-local endpoint, or its private endpoint | 1433 | The apps' quotes |
| The Container Apps environment's subnet | An Azure SQL Database's private endpoint | 1433 to 65535, with the Redirect connection policy | The apps' quotes |
| The Container Apps environment's subnet | The registry's private endpoint | 443 | Pulling each release's image |
| The agents | The registry's private endpoint | 443 | Pushing each release's image |
| The agents | The Container Apps environment's static IP address | 443 | Checking each rollout, and comparing staging with production |
| Your team's machines | The databases, as the apps reach them, or a Managed Instance's public endpoint | As for the apps; 3342 for the public endpoint | **Schema**, the tables' SQL, and `haute app serve` |
| Underwriters' and your team's machines | The Container Apps environment's static IP address | 443 | Opening the apps |

Microsoft recommends the Redirect connection policy for an Azure SQL Database reached through a private endpoint, and gives the port range it needs ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview)).

Private names resolve only where their private DNS zone is linked or forwarded. Link `privatelink.azurecr.io` (step 2) and the environment's own zone (step 4) to the virtual networks the agents and the environment are on. Underwriters' machines must resolve the environment's zone too, usually through your company's DNS.

Outbound traffic to the internet is in step 4 for the apps and step 6 for the agents.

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
- **With no public access:**
    - The registry is Premium, the only tier that takes a private endpoint, with **Public network access** set to **Disabled**.
    - Its private endpoint is in a subnet that both the agents (step 6) and the Container Apps environment (step 4) reach.
    - The private DNS zone `privatelink.azurecr.io` is linked to the agents' and the environment's virtual networks. It holds the endpoint's two A records: one for the registry, `<registry>`, and one for its data endpoint, `<registry>.<region>.data`. A private DNS zone group on the endpoint writes both: check they are there. Without them, neither the agents nor the apps reach the registry.

## 3. The databases

- **A server**: an Azure SQL logical server with a Microsoft Entra ID administrator, or a Managed Instance ([Azure SQL Managed Instance](database/access.md#azure-sql-managed-instance)). **Microsoft Entra-only authentication** can be on ([Signing in on Azure](database/access.md#signing-in-on-azure)).
- **A database for each environment**: `dev`, `staging` and `prod`. Environments can instead share a database, each in a SQL schema of its own (`HAUTE_STORE_SCHEMA`).
- **On a Managed Instance, a managed identity for the instance, holding the Directory Readers role** in Microsoft Entra ID or the Microsoft Graph permissions it stands for. Step 7's `CREATE USER ... FROM EXTERNAL PROVIDER` needs it to find the apps' identities in Microsoft Entra ID. An instance made from the Azure CLI or a template has no identity unless one is asked for: `az sql mi update --assign-identity` gives it a system-assigned one. Without an identity, `CREATE USER` fails with "Server identity is not configured"; with one that holds neither, with "Server identity does not have Azure Active Directory Readers permission".
- **Network access from your team's machines** to `dev`, and to each database they run the schema's SQL on or compare in **Schema** ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)).
- **Network access from the apps' Container Apps environment.** Decide how now, since step 4 fixes the environment's network when it makes it. Make the rule once the environment exists ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)):
    - **A Managed Instance at its VNet-local endpoint**, `<instance>.<dns-zone>.database.windows.net`: an inbound rule on the network security group of the instance's subnet, from the environment's subnet, on TCP port 1433, to the instance's whole subnet. That is all either connection type needs, Redirect as well as Proxy ([Microsoft's connection types](https://learn.microsoft.com/azure/azure-sql/managed-instance/connection-types-overview)).
    - **A Managed Instance through a private endpoint**: TCP port 1433 to the endpoint's address ([Microsoft's private endpoints](https://learn.microsoft.com/azure/azure-sql/managed-instance/private-endpoint-overview)).
    - **An Azure SQL Database**: a private endpoint, on the ports [Before you start](#before-you-start-the-network) gives, or a server firewall rule for the environment's outbound address. With a private endpoint and no public access, also set the server's **Public network access** to **Disabled**: adding the endpoint leaves it on ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview#disable-public-access-to-your-logical-server)).

## 4. The Container Apps environment and the two apps

**The Container Apps environment.**

- **Its network.** When the database or the registry has no public access, make the environment on a subnet of your virtual network that reaches them. That subnet is delegated to `Microsoft.App/environments`, and is at least `/27` for a workload profiles environment ([Microsoft's virtual network requirements](https://learn.microsoft.com/azure/container-apps/custom-virtual-networks)). Neither the network nor the subnet's size can be changed once the environment is made.
- **No public address.** If its apps must have no public address, give the environment **Internal** accessibility, which can't be changed later either. Its apps are then reached at the environment's static IP address. Give it a private DNS zone named for the environment's default domain, holding two A records to that address: a wildcard, `*`, and one for the domain itself, `@`. Link the zone as [Before you start](#before-you-start-the-network) says.
- **Outbound through a firewall.** Sending the environment's outbound traffic through a firewall needs a workload profiles environment, Azure's default type, and a route table on its subnet that sends `0.0.0.0/0` to the firewall ([Microsoft's outbound traffic control](https://learn.microsoft.com/azure/container-apps/user-defined-routes)). Allow what Microsoft's [Use Azure Firewall with Azure Container Apps](https://learn.microsoft.com/azure/container-apps/use-azure-firewall) lists for every environment and for managed identity, and for Azure Container Registry when the registry has no private endpoint. When the logs go to Log Analytics, also allow the `AzureMonitor` service tag on TCP port 443 ([Microsoft's network requirements](https://learn.microsoft.com/azure/container-apps/firewall-integration#outbound)). The apps reach nothing else outside your network, apart from an Import's connections.
- **Its logs.** Keep them. When the app gives an underwriter an incident id, the details of that incident are only in the app's log.

**Two Container Apps**, one for staging and one for production, each with:

| Setting | Value |
|---|---|
| Image | Any image to start from: the first rollout replaces it |
| Ingress | Enabled and external, which means reachable from outside the Container Apps environment, not necessarily from the internet. The CI jobs must reach the app's address, and each release's own address beside it under the environment's domain. Its target port is the `port` in `[deploy.container]` (8080 as `haute init` writes it) |
| Revision mode | Single |
| Identity | A managed identity: its system-assigned one, or a user-assigned one attached to it |
| Registry | **AcrPull** on the registry for that identity, and the registry set on the app to pull with that same identity, as below. Without it a new release never starts |
| Environment variables | `HAUTE_ENVIRONMENT` (`staging` or `prod`), `HAUTE_STORE_SERVER` and `HAUTE_STORE_DATABASE` ([Where the database is](database/quote-store.md#where-the-database-is)). Also `HAUTE_STORE_SCHEMA` when environments share a database, and, with a user-assigned identity, the variable that holds its client ID ([What the pricing team fills in](#what-the-pricing-team-fills-in)). A workbench with Imports also needs each Import's connection variables ([An Import's connections](database/quote-store.md#an-imports-connections)) |
| CPU and memory | Enough for your pipeline's models. An app may scale to zero: its first request then waits while a replica starts |
| Scale | At most **one** replica: a minimum of 0 or 1 and a maximum of 1. Single revision mode doesn't limit replicas, and Azure allows up to ten by default. The app keeps who is editing each quote in its own memory, so a second replica would let two underwriters edit the same quote at once |

Set each app's registry to pull with the app's identity. With its system-assigned identity:

```bash
az containerapp registry set --name <app> --resource-group <resource group> \
  --server <registry>.azurecr.io --identity system
```

With a user-assigned identity, give the identity's resource ID in place of `system`.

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
- **Restrict access** set to **Require authentication**, with a request that isn't signed in redirected to the sign-in page, and HTTPS required. In the Azure CLI, that is `az containerapp auth update --action RedirectToLoginPage --require-https true`.

**CI signs in through the registration too**, to check each rollout and to compare staging with production. If the registration's enterprise application requires assignment, assign CI's identity to it as well: the service principal or managed identity behind step 6's service connection. Do it through Microsoft Graph or PowerShell. Without the assignment, CI gets no token to check the app. The role to assign depends on the registration:

- **It has no app roles:** assign the default access role.
- **It has app roles, such as the one `edit_role` names:** give it an app role that applications can hold, and assign that one. Don't assign `edit_role`'s role: CI only prices and reads quotes.

## 6. Azure DevOps

Your IT team creates the service connection `haute-azure`, two environments (`staging` and `production`) and the pipeline. When the registry or the apps have no public access, they also set up self-hosted agents on your network, in an agent pool of your own. They give the connection's identity its roles, assign it to step 5's sign-in registration where that registration requires assignment, and give the pipeline permission to use each of these. [Setting up](ci/azure-devops.md#setting-up) on the Azure DevOps Pipelines page is the full list, with each item's settings.

Check two things there before starting: the production stage needs Azure DevOps Services, and both environments must exist before the first run on `main`.

Those two environments are Azure DevOps' own, which the pipeline's stages deploy to. They are not Haute's `staging` and `prod` environments, nor step 4's Container Apps environment.

**When the agents' outbound traffic goes through a firewall**, allow what Microsoft lists for [self-hosted agents](https://learn.microsoft.com/azure/devops/organizations/security/allow-list-ip-url), and for Haute's jobs:

| For | Hosts | Port |
|---|---|---|
| Python packages | `pypi.org`, `files.pythonhosted.org` | HTTPS 443 |
| The image's base image | Its registry. For the official `python` image on Docker Hub: `registry-1.docker.io`, `auth.docker.io` and the hosts Docker serves image layers from. Docker's own list names `production.cloudfront.docker.com` and Microsoft's names `production.cloudflare.docker.com`: allow both | HTTPS 443 |
| Packages the image installs | `deb.debian.org` | HTTP 80 |
| The packaged app test's SQL Server | `mcr.microsoft.com`, `*.data.mcr.microsoft.com` | HTTPS 443 |
| The agent's own package sources | Every source the agent's `apt-get` reads: a job runs `sudo apt-get update`, which fails if one is refused. On Azure's Ubuntu image, `azure.archive.ubuntu.com` on HTTP 80, and `esm.ubuntu.com` and `packages.microsoft.com` on HTTPS 443 | Each source's own |
| Signing in to Azure and changing the apps | `login.microsoftonline.com`, `management.azure.com` | HTTPS 443 |

The package sources on HTTP port 80 are served without TLS: `apt` verifies their signed repository metadata, and each package's hash against it.

A job's `UsePythonVersion` step may also ask `api.github.com`; refusing it does no harm once the project's Python is in the agent's tool cache.

**No proxy or package mirror.** Haute has no setting for either, so the jobs reach these hosts directly.

## 7. The databases' users

- In each hosted database, a user for its app's identity, with the privileges the app checks for as it starts ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)).
- Your team's access, best given to a Microsoft Entra ID group ([Signing in on Azure](database/access.md#signing-in-on-azure)).

## 8. Your machine and the tables

- Fill in each server and database in `connections.toml`: `dev` first, and the staging and production databases if you compare your schema with them ([On your machine](database/quote-store.md#on-your-machine)). A Managed Instance's server is `tcp:<instance>.<dns-zone>.database.windows.net,1433`.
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

- A third Container App, `marine-dev`, made as step 4's are, with `HAUTE_ENVIRONMENT` `dev` and `dev`'s database. Add its address as a redirect URI on step 5's registration, and set its built-in authentication as the others'.
- In `dev`'s database, a user for the dev app's identity (step 7).
- The second service connection, a branch control check on `haute-azure`, and the `dev` environment ([A dev app](ci/azure-devops.md#a-dev-app)).
- In `haute.toml`, name the app and its resource group in `[workbench.app.dev]`, commit, and merge to `main`; then merge `main` into the branches you want to try. The pipeline already holds the dev stage.

---

## What the pricing team fills in

What your IT team makes in the steps above, the pricing team names in the project's two files:

| What | Where it goes | Step |
|---|---|---|
| The registry's login server, with a repository name for the image, such as `pricingacr.azurecr.io/pricing` | `registry` in `[deploy.container]` in `haute.toml` | 2 |
| Each database's server address and name, and its SQL schema when environments share a database | `server`, `database` and `schema` in `[dev]`, `[staging]` and `[prod]` in `connections.toml` | 3, 8 |
| Each app's name and resource group | `container_app` and `resource_group` in `[workbench.app.staging]` and `[workbench.app.prod]` in `haute.toml` | 4 |
| With user-assigned identities: the name of the environment variable that holds the identity's client ID on the app, such as `QUOTES_IDENTITY_CLIENT_ID`. Your IT team sets the variable, under the name you agree | `client_id_env` in each `[workbench.store.<environment>]` in `haute.toml` ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)) | 4 |
| The app role's value, when only some underwriters may change quotes | `edit_role` in `[workbench.app]` in `haute.toml` | 5 |
| The service connection's name, when it isn't `haute-azure` | `service_connection` in `[ci]` in `haute.toml` | 6 |
| The agent pool's name, with agents of your own | `runner` in `[ci]` in `haute.toml` | 6 |
| For a dev app: its name and resource group, and its service connection's name | `[workbench.app.dev]` and `service_connection` in `[ci.dev]` in `haute.toml` | 10 |

After changing `[ci]` or `[ci.dev]`, run `haute ci update` and commit `azure-pipelines.yml` ([Where the jobs run](../deployment/ci/azure-devops.md#where-the-jobs-run)).
