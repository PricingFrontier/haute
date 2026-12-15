# Setting Up on Azure

What a workbench project needs on Azure DevOps, Azure Container Apps and Azure SQL before its first release. Your company's Azure foundations are usually in place already: the numbered steps make what is new for Haute, in the order to make it. Your IT team does most of it, once. Each step links to the page that explains it.

| Step | Who does it |
|---|---|
| 1. The project | The pricing team |
| 2. The registry | The pricing team names your company's registry in `haute.toml` |
| 3. The databases | Your database's owners, with your IT team for the network |
| 4. The Container Apps environment and the apps | Your IT team. The pricing team names the apps in `haute.toml` |
| 5. Underwriters' sign-in | Your IT team |
| 6. Azure DevOps | Your IT team |
| 7. The databases' users | Your database's owners |
| 8. Your machine and the tables | The pricing team |
| 9. The first release | The pricing team |

- **Your company's foundations.** [What your company may already have](#what-your-company-may-already-have) lists the shared pieces Haute builds on: the network, the registry, the SQL server, and Azure DevOps with its agents. Your IT team checks them once against what Haute needs, and makes what's missing. Once they have, skip to [step 1](#1-the-project).
- **Before step 3**, read [The network Haute needs](#the-network-haute-needs): the Container Apps environment's network can't be changed once it is made.
- **When your IT team has finished**, the pricing team needs the names and addresses in [What the pricing team fills in](#what-the-pricing-team-fills-in).

Each environment, `dev`, `staging` and `prod`, has a database and an app of its own. The examples name the apps `marine-dev`, `marine-staging` and `marine`: use your own names.

!!! note "On GitHub or GitLab"
    These steps follow a repository on Azure DevOps. On GitHub or GitLab, CI signs in as two
    service principals held in the repository's secrets or variables, in place of step 6's
    service connections ([What your IT team sets up](targets/azure-container-apps.md#what-your-it-team-sets-up)),
    and the workflows are set up as [GitHub Actions](ci/github-actions.md) or
    [GitLab](ci/gitlab.md) says. Their jobs run on runners of your own on your network,
    in place of step 6's agents ([GitHub](../deployment/ci/github-actions.md#running-the-jobs-on-your-own-runners),
    [GitLab](../deployment/ci/gitlab.md#running-the-jobs-on-your-own-runners)).

---

## What your company may already have

These are shared pieces of your company's Azure that Haute builds on. For each one you have, check it has what Haute needs. Make any you don't have as described. Once all are in place, skip to [step 1](#1-the-project).

### Your virtual network and DNS

- **A virtual network** that the agents, the Container Apps environment (step 4) and the registry's and databases' private endpoints are on or reach. It needs room for a subnet of the environment's own, `/27` or more.
- **Underwriters' and your team's machines** reach it, from the office or over its VPN.
- **Private DNS.** The agents and the environment resolve `privatelink.azurecr.io`, for the registry. The agents and those machines resolve a zone for the environment's domain, which step 4 makes. Where your company holds its private DNS zones centrally, they are linked or forwarded there.
- **Azure Policy** that allows what the steps make: a Container Apps environment, a private DNS zone or record for its domain, and a route table on its subnet. Some companies have yet to approve Container Apps.

### The container registry

- **Premium**, the only tier that takes a private endpoint, with **Public network access** set to **Disabled**.
- **A private endpoint** in a subnet that both the agents and the Container Apps environment reach.
- **Its DNS.** The private DNS zone `privatelink.azurecr.io` holds the endpoint's two A records: one for the registry, `<registry>`, and one for its data endpoint, `<registry>.<region>.data`. A private DNS zone group on the endpoint writes both: check they are there. Without them, neither the agents nor the apps reach the registry.
- **Its Role assignment permissions mode** (`az acr show --name <registry> --query roleAssignmentMode`). Steps 4 and 6 give the apps **AcrPull** and the pipeline **AcrPush**, which only **RBAC Registry Permissions** honours. Under **RBAC Registry + ABAC Repository Permissions**, give Microsoft's equivalents in their place: **Container Registry Repository Reader** with **Container Registry Repository Catalog Lister** for AcrPull, and **Container Registry Repository Writer** for AcrPush ([Microsoft's ABAC repository permissions](https://learn.microsoft.com/azure/container-registry/container-registry-rbac-abac-repository-permissions)).

### The SQL server

- **An Azure SQL Managed Instance, or an Azure SQL logical server**, with a Microsoft Entra ID administrator ([Azure SQL Managed Instance](database/access.md#azure-sql-managed-instance)). **Microsoft Entra-only authentication** can be on ([Signing in on Azure](database/access.md#signing-in-on-azure)).
- **On a Managed Instance, a managed identity for the instance, holding the Directory Readers role** in Microsoft Entra ID or the Microsoft Graph permissions it stands for. Step 7's `CREATE USER ... FROM EXTERNAL PROVIDER` needs it to find the apps' identities in Microsoft Entra ID, and an instance long in use can still lack it. An instance made from the Azure CLI or a template has no identity unless one is asked for: `az sql mi update --assign-identity` gives it a system-assigned one. Without an identity, `CREATE USER` fails with "Server identity is not configured"; with one that holds neither, with "Server identity does not have Azure Active Directory Readers permission".
- **On a logical server, Public network access set to Disabled**, with its databases reached through private endpoints. Adding a private endpoint leaves public access on ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview#disable-public-access-to-your-logical-server)).

### Azure DevOps and its agents

- **Azure DevOps Services**, not Azure DevOps Server: the production stage is started by hand, which Azure DevOps Server doesn't offer.
- **A project**, with the repository in Azure Repos.
- **An agent pool of self-hosted agents** on your network: Microsoft-hosted agents can't reach the registry or the apps. Each agent needs ([Where the jobs run](../deployment/ci/azure-devops.md#where-the-jobs-run)):
    - Ubuntu or Debian, with Docker, which the agent's user can run without `sudo`;
    - permission to install packages unattended, with `sudo apt-get`;
    - the project's Python version in the agent's tool cache;
    - the Azure CLI.

    A shared pool locked down without Docker or `sudo` can't run Haute's jobs: give Haute a pool of its own.

### Logs

- **A Log Analytics workspace** for the Container Apps environment's logs (step 4).

## The network Haute needs

These rules are new even where the foundations exist, since they reach Haute's own environment and databases. Steps 3, 4 and 6 say the same: this puts them in one place for whoever writes the rules. All of it is TCP, inside your network:

| From | To | Port | For |
|---|---|---|---|
| The Container Apps environment's subnet | A Managed Instance: its whole subnet, at its VNet-local endpoint, or its private endpoint | 1433 | The apps' quotes |
| The Container Apps environment's subnet | An Azure SQL Database's private endpoint | 1433 to 65535, with the Redirect connection policy | The apps' quotes |
| The Container Apps environment's subnet | The registry's private endpoint | 443 | Pulling each release's image |
| The agents | The registry's private endpoint | 443 | Pushing each release's image |
| The agents | The Container Apps environment's static IP address | 443 | Checking each rollout, and comparing staging with production |
| Your team's machines | The databases, as the apps reach them | As for the apps | **Schema**, the tables' SQL, and `haute app serve` |
| Underwriters' and your team's machines | The Container Apps environment's static IP address | 443 | Opening the apps |

Microsoft recommends the Redirect connection policy for an Azure SQL Database reached through a private endpoint, and gives the port range it needs ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview)).

The agents and the environment must resolve `privatelink.azurecr.io`. The agents and underwriters' and your team's machines must resolve the environment's own zone (step 4). Each resolves them through links to its virtual network or through your company's DNS.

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

- Each release's image is pushed to your company's registry ([The container registry](#the-container-registry)), in a repository of its own that the first push creates. In `haute.toml`, name both in `[deploy.container]` as `registry`, such as `pricingacr.azurecr.io/pricing` ([The image](targets/azure-container-apps.md#the-image)).
- The pipeline's identities get their roles on it in step 6, and each app's identity in step 4.

## 3. The databases

- **A database for each environment**, `dev`, `staging` and `prod`, on your company's SQL server ([The SQL server](#the-sql-server)). Environments can instead share a database, each in a SQL schema of its own (`HAUTE_STORE_SCHEMA`).
- **Network access from your team's machines**, over your network or its VPN, to `dev`, and to each database they run the schema's SQL on or compare in **Schema** ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)).
- **Network access from the apps' Container Apps environment.** Decide how now, since step 4 fixes the environment's network when it makes it. Make the rule once the environment exists ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)):
    - **A Managed Instance at its VNet-local endpoint**, `<instance>.<dns-zone>.database.windows.net`: an inbound rule on the network security group of the instance's subnet, from the environment's subnet, on TCP port 1433, to the instance's whole subnet. That is all either connection type needs, Redirect as well as Proxy ([Microsoft's connection types](https://learn.microsoft.com/azure/azure-sql/managed-instance/connection-types-overview)).
    - **A Managed Instance through a private endpoint**: TCP port 1433 to the endpoint's address ([Microsoft's private endpoints](https://learn.microsoft.com/azure/azure-sql/managed-instance/private-endpoint-overview)).
    - **An Azure SQL Database**: a private endpoint, on the ports [The network Haute needs](#the-network-haute-needs) gives.

## 4. The Container Apps environment and the apps

**The Container Apps environment.** The apps can go in one your company already has, if it meets everything below: its network, its accessibility and its type can't be changed once it is made. Otherwise make one.

- **Its network.** A subnet of your virtual network that reaches the databases and the registry's private endpoint. That subnet is delegated to `Microsoft.App/environments`, and is at least `/27` for a workload profiles environment ([Microsoft's virtual network requirements](https://learn.microsoft.com/azure/container-apps/custom-virtual-networks)). Neither the network nor the subnet's size can be changed once the environment is made.
- **Internal.** **Internal** accessibility, so its apps have no public address. It can't be changed later either. Its apps are then reached at the environment's static IP address. Give it a private DNS zone named for the environment's default domain, holding two A records to that address: a wildcard, `*`, and one for the domain itself, `@`. Make it resolvable as [The network Haute needs](#the-network-haute-needs) says.
- **Outbound through a firewall.** Sending the environment's outbound traffic through a firewall needs a workload profiles environment, Azure's default type, and a route table on its subnet that sends `0.0.0.0/0` to the firewall ([Microsoft's outbound traffic control](https://learn.microsoft.com/azure/container-apps/user-defined-routes)). Allow what Microsoft's [Use Azure Firewall with Azure Container Apps](https://learn.microsoft.com/azure/container-apps/use-azure-firewall) lists for every environment and for managed identity. When the logs go to Log Analytics, also allow the `AzureMonitor` service tag on TCP port 443 ([Microsoft's network requirements](https://learn.microsoft.com/azure/container-apps/firewall-integration#outbound)). The apps reach nothing else outside your network, apart from an Import's connections.
- **Its logs.** Send them to your Log Analytics workspace, and keep them. When the app gives an underwriter an incident id, the details of that incident are only in the app's log.

**Three Container Apps**, one for each environment: `marine-dev`, `marine-staging` and `marine`. Your team tries a branch on the dev app before merging it ([Trying a branch on the dev app](releasing.md#trying-a-branch-on-the-dev-app)). Each app has:

| Setting | Value |
|---|---|
| Image | Any image to start from: the first rollout replaces it |
| Ingress | Enabled and external. In an internal environment, external means reachable from your virtual network, outside the Container Apps environment, not from the internet. The CI jobs must reach the app's address, and each release's own address beside it under the environment's domain. Its target port is the `port` in `[deploy.container]` (8080 as `haute init` writes it) |
| Revision mode | Single |
| Identity | A managed identity: its system-assigned one, or a user-assigned one attached to it |
| Registry | **AcrPull** on the registry for that identity, and the registry set on the app to pull with that same identity, as below. Without it a new release never starts |
| Environment variables | `HAUTE_ENVIRONMENT` (`dev`, `staging` or `prod`), `HAUTE_STORE_SERVER` and `HAUTE_STORE_DATABASE` ([Where the database is](database/quote-store.md#where-the-database-is)). Also `HAUTE_STORE_SCHEMA` when environments share a database, and, with a user-assigned identity, the variable that holds its client ID ([What the pricing team fills in](#what-the-pricing-team-fills-in)). A workbench with Imports also needs each Import's connection variables ([An Import's connections](database/quote-store.md#an-imports-connections)) |
| CPU and memory | Enough for your pipeline's models. An app may scale to zero: its first request then waits while a replica starts |
| Scale | At most **one** replica: a minimum of 0 or 1 and a maximum of 1. Single revision mode doesn't limit replicas, and Azure allows up to ten by default. The app keeps who is editing each quote in its own memory, so a second replica would let two underwriters edit the same quote at once |

Set each app's registry to pull with the app's identity. With its system-assigned identity:

```bash
az containerapp registry set --name <app> --resource-group <resource group> \
  --server <registry>.azurecr.io --identity system
```

With a user-assigned identity, give the identity's resource ID in place of `system`.

In `haute.toml`, name each app and its resource group in `[workbench.app.dev]`, `[workbench.app.staging]` and `[workbench.app.prod]` ([The apps](targets/azure-container-apps.md#the-apps)).

## 5. Underwriters' sign-in

One app registration in Microsoft Entra ID signs underwriters and your team in to all three apps. It has:

- a redirect URI for each app, `https://<the app's address>/.auth/login/aad/callback`, with ID tokens issued;
- version 2 access tokens (`api.requestedAccessTokenVersion` 2 in its manifest), so that a token CI asks for names the registration's client ID as its audience;
- a client secret, which the apps' built-in authentication holds. It expires, so note the date ([What your IT team looks after](targets/azure-container-apps.md#what-your-it-team-looks-after));
- if you set `edit_role`: the app role it names, which users and groups can hold, assigned to the underwriters who quote ([Signing underwriters in](targets/azure-container-apps.md#signing-underwriters-in)).

On each app, turn on built-in authentication with Microsoft as its identity provider:

- the registration's client ID and secret, with the issuer `https://login.microsoftonline.com/<tenant ID>/v2.0`;
- allowed token audiences: the client ID and `api://<client ID>`;
- **Restrict access** set to **Require authentication**, with a request that isn't signed in redirected to the sign-in page, and HTTPS required. In the Azure CLI, that is `az containerapp auth update --action RedirectToLoginPage --require-https true`.

**CI signs in through the registration too**, to check each rollout and to compare staging with production. If the registration's enterprise application requires assignment, assign CI's two identities to it as well: the service principals or managed identities behind step 6's two service connections. Do it through Microsoft Graph or PowerShell. Without the assignment, CI gets no token to check the app. The role to assign depends on the registration:

- **It has no app roles:** assign the default access role.
- **It has app roles, such as the one `edit_role` names:** give it an app role that applications can hold, and assign that one. Don't assign `edit_role`'s role: CI only prices and reads quotes.

## 6. Azure DevOps

Your IT team creates, in your Azure DevOps project ([Azure DevOps and its agents](#azure-devops-and-its-agents)):

- **Two service connections.** `haute-azure` rolls out staging and production, and `haute-azure-dev` rolls out the dev app alone. The dev stage runs on any branch, whose pipeline file whoever pushes the branch can change. So it has a connection of its own, and a branch control check on `haute-azure` lets only `main`'s runs use that one.
- **Three environments**, `dev`, `staging` and `production`, which the pipeline's stages deploy to. They are Azure DevOps' own: not Haute's environments, nor step 4's Container Apps environment. `staging` and `production` must exist before the first run on `main`.
- **The pipeline**, run on your agent pool.

They give each connection's identity its roles, assign both identities to step 5's sign-in registration where that registration requires assignment, and give the pipeline permission to use each of these and the agent pool. [Setting up](ci/azure-devops.md#setting-up) and [A dev app](ci/azure-devops.md#a-dev-app) on the Azure DevOps Pipelines page are the full list, with each item's settings.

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

**No proxy or package mirror.** Haute has no setting for either, so the jobs reach these hosts directly. Where your company lets its agents download only through an internal mirror, allow these hosts for Haute's agents.

## 7. The databases' users

- In each environment's database, a user for its app's identity, with the privileges the app checks for as it starts ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)). On a Managed Instance, making it needs the instance's own identity ([The SQL server](#the-sql-server)).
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
- Open the staging and production apps' addresses and sign in as an underwriter would.
- Try a branch on the dev app: choose **Run pipeline**, pick the branch and tick **Deploy this branch to the dev app** ([Trying a branch on the dev app](releasing.md#trying-a-branch-on-the-dev-app)). The branch must hold `haute.toml` with `[workbench.app.dev]` filled in: merge `main` into a branch made before that change. Then open the dev app's address.

---

## What the pricing team fills in

What your IT team makes in the steps above, the pricing team names in the project's two files:

| What | Where it goes | Step |
|---|---|---|
| The registry's login server, with a repository name for the image, such as `pricingacr.azurecr.io/pricing` | `registry` in `[deploy.container]` in `haute.toml` | 2 |
| Each database's server address and name, and its SQL schema when environments share a database | `server`, `database` and `schema` in `[dev]`, `[staging]` and `[prod]` in `connections.toml` | 3, 8 |
| Each app's name and resource group | `container_app` and `resource_group` in `[workbench.app.dev]`, `[workbench.app.staging]` and `[workbench.app.prod]` in `haute.toml` | 4 |
| With user-assigned identities: the name of the environment variable that holds the identity's client ID on the app, such as `QUOTES_IDENTITY_CLIENT_ID`. Your IT team sets the variable, under the name you agree | `client_id_env` in each `[workbench.store.<environment>]` in `haute.toml` ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)) | 4 |
| The app role's value, when only some underwriters may change quotes | `edit_role` in `[workbench.app]` in `haute.toml` | 5 |
| The service connections' names, when they aren't `haute-azure` and `haute-azure-dev` | `service_connection` in `[ci]`, and in `[ci.dev]` for the dev app's, in `haute.toml` | 6 |
| The agent pool's name | `runner` in `[ci]` in `haute.toml` | 6 |

After changing `[ci]` or `[ci.dev]`, run `haute ci update` and commit `azure-pipelines.yml` ([Where the jobs run](../deployment/ci/azure-devops.md#where-the-jobs-run)).
