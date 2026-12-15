# Setting Up on Azure

A workbench project is released as an app. The app is a container that serves the underwriters' quote screens, prices each quote with the project's pricing calculation, and keeps the quotes in a SQL database. Each of the project's three environments, `dev`, `staging` and `prod`, has an app and a database of its own. Azure DevOps builds each release, rolls the staging app out to it, compares staging with production on saved quotes, and rolls production out when someone starts it. The pricing team tries a branch on the dev app before merging it.

This page sets all of that up on Azure Container Apps, Azure SQL and Azure DevOps, in the order to do it. Each section is one team's work, in numbered steps.

| Section | Who does it |
|---|---|
| [What your company may already have](#what-your-company-may-already-have) | Your IT team checks it |
| 1. The project | The pricing team |
| 2. The apps' identities | Your IT team |
| 3. The network | Your IT team's network engineers |
| 4. The databases | Your database's owners |
| 5. The Container Apps environment | Your IT team |
| 6. The apps | Your IT team |
| 7. Underwriters' sign-in | Your IT team, with a Microsoft Entra ID administrator |
| 8. Azure DevOps | Your IT team, with an Azure DevOps administrator |
| 9. The project's settings and the tables | The pricing team |
| 10. The first release | The pricing team |

Three things on this page are called environments: the project's own (`dev`, `staging`, `prod`); Azure DevOps' environments (`dev`, `staging`, `production`), which the pipeline deploys to; and the one Container Apps environment that holds the three apps.

The examples name the apps `marine-dev`, `marine-staging` and `marine`, and their identities `id-marine-dev`, `id-marine-staging` and `id-marine`: use your own names.

!!! note "On GitHub or GitLab"
    These steps follow a repository on Azure DevOps. On GitHub or GitLab, CI signs in as two
    service principals held in the repository's secrets or variables, in place of section 8's
    service connections ([What your IT team sets up](targets/azure-container-apps.md#what-your-it-team-sets-up)),
    and the workflows are set up as [GitHub Actions](ci/github-actions.md) or
    [GitLab](ci/gitlab.md) says. Their jobs run on runners of your own on your network,
    in place of section 8's agents ([GitHub](../deployment/ci/github-actions.md#running-the-jobs-on-your-own-runners),
    [GitLab](../deployment/ci/gitlab.md#running-the-jobs-on-your-own-runners)).

---

## What your company may already have

These are shared pieces of your company's Azure that Haute builds on. For each one you have, check it has what Haute needs. Make any you don't have as described. Once all are in place, skip to [section 1](#1-the-project).

### Downloads from the internet: check this first

Haute's jobs download packages and images directly from the internet: PyPI, Docker Hub, Debian's and Ubuntu's package sources, and Microsoft's container registry ([section 3](#3-the-network), step 4). Haute has no setting for a proxy or an internal package mirror. Where your company allows downloads only through a mirror, the agents need an exception for these hosts. Arrange it before you start, since it may take longest.

### Your virtual network and DNS

- **A virtual network** that the agents and the Container Apps environment are on or reach, and that reaches the registry's and the databases' private endpoints. It needs room for a subnet of the environment's own, `/27` or more ([section 3](#3-the-network)).
- **Underwriters' and your team's machines** reach it, from the office or over its VPN.
- **Private DNS.** The agents and the environment resolve `privatelink.azurecr.io`, for the registry. The agents and those machines resolve a zone for the environment's domain, which section 5 makes. Where your company holds its private DNS zones centrally, they are linked or forwarded there.
- **Azure Policy** that allows what the sections below make: a Container Apps environment, a private DNS zone or record for its domain, and a route table on its subnet. Some companies have yet to approve Container Apps.

### The container registry

- **Premium**, the only tier that takes a private endpoint, with **Public network access** set to **Disabled**.
- **A private endpoint** in a subnet that both the agents and the Container Apps environment reach.
- **Its DNS.** The private DNS zone `privatelink.azurecr.io` holds the endpoint's two A records: one for the registry, `<registry>`, and one for its data endpoint, `<registry>.<region>.data`. A private DNS zone group on the endpoint writes both: check they are there. Without them, neither the agents nor the apps reach the registry.
- **Its Role assignment permissions mode** (`az acr show --name <registry> --query roleAssignmentMode`). Sections 2 and 8 give the apps **AcrPull** and the pipeline **AcrPush**, which only **RBAC Registry Permissions** honours. Under **RBAC Registry + ABAC Repository Permissions**, give Microsoft's equivalents in their place: **Container Registry Repository Reader** with **Container Registry Repository Catalog Lister** for AcrPull, and **Container Registry Repository Writer** for AcrPush ([Microsoft's ABAC repository permissions](https://learn.microsoft.com/azure/container-registry/container-registry-rbac-abac-repository-permissions)).

### The SQL server

- **An Azure SQL Managed Instance, or an Azure SQL logical server**, with a Microsoft Entra ID administrator ([Azure SQL Managed Instance](database/access.md#azure-sql-managed-instance)). **Microsoft Entra-only authentication** can be on ([Signing in on Azure](database/access.md#signing-in-on-azure)).
- **On a Managed Instance, a managed identity for the instance, holding the Directory Readers role** in Microsoft Entra ID, or the lower-level permissions Microsoft lists in its place. A Privileged Role Administrator assigns it ([Microsoft's Directory Readers for Azure SQL](https://learn.microsoft.com/azure/azure-sql/database/authentication-aad-directory-readers-role)). Section 4's `CREATE USER ... FROM EXTERNAL PROVIDER` needs it to find the apps' identities, and an instance long in use can still lack it. An instance made from the Azure CLI or a template has no identity unless one is asked for: `az sql mi update --assign-identity` gives it a system-assigned one. Without an identity, `CREATE USER` fails with "Server identity is not configured"; with one that holds neither, with "Server identity does not have Azure Active Directory Readers permission".
- **On a logical server, Public network access set to Disabled**, with its databases reached through private endpoints. Adding a private endpoint leaves public access on ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview#disable-public-access-to-your-logical-server)).

### Azure DevOps and its agents

- **Azure DevOps Services**, not Azure DevOps Server: the production stage is started by hand, which Azure DevOps Server doesn't offer.
- **A project**, with the repository in Azure Repos.
- **An agent pool of self-hosted agents** on your network: Microsoft-hosted agents can't reach the registry or the apps. Each agent needs ([Where the jobs run](../deployment/ci/azure-devops.md#where-the-jobs-run)):
    - Ubuntu or Debian, with Docker, which the agent's user can run without `sudo`;
    - permission to install packages unattended, with `sudo apt-get`;
    - the project's Python version in the agent's tool cache, which the pricing team gives you in section 1 ([Python in the agent's tool cache](../deployment/ci/azure-devops.md#python-in-the-agents-tool-cache));
    - the Azure CLI.

    A shared pool locked down without Docker or `sudo` can't run Haute's jobs: give Haute a pool of its own.

### Logs

- **A Log Analytics workspace** for the Container Apps environment's logs (section 5).

## 1. The project

1. **Make the project.** Run `haute init` and answer:

    | It asks | Answer |
    |---|---|
    | How the project prices quotes | **Workbench** |
    | Where the repository is | **Azure DevOps** |
    | Where the app runs | **Azure Container Apps** |
    | The database that holds the saved quotes | **SQL Server** |
    | How you sign in to it | **Microsoft Entra ID** |

    It writes `haute.toml`, `connections.toml`, `.env.example` and `azure-pipelines.yml`.

2. **Push it** to its repository in Azure Repos.
3. **Tell your IT team:**
    - the project's Python version, the `versionSpec` in `azure-pipelines.yml`, for the agents' tool cache;
    - whether only some underwriters may change quotes, and if so the app role's value, such as `Quotes.Edit` ([Signing underwriters in](targets/azure-container-apps.md#signing-underwriters-in));
    - the hosts each Import in your workbench reaches, if any, and its connection variables ([An Import's connections](database/quote-store.md#an-imports-connections));
    - whether your pipeline takes a model or an optimiser result from MLflow on Databricks, and if so the Databricks workspace's host, which the agents must reach.

## 2. The apps' identities

Each app signs in to the registry and to its database as a user-assigned managed identity. Your IT team makes it apart from the app, so it can be given its access before the app exists, and it is kept if the app is made again.

1. **Make three user-assigned managed identities**, one for each app: `id-marine-dev`, `id-marine-staging` and `id-marine`. Note each one's client ID and resource ID: section 6 uses both.
2. **Give each one AcrPull** on the registry, or its equivalents under ABAC repository permissions ([The container registry](#the-container-registry)).

With system-assigned identities instead, skip this section. An app's system-assigned identity exists only once section 6 makes the app: give it AcrPull and its database user (section 4, step 3) then.

## 3. The network

The environment's subnet comes first: the rules name it, and the environment's static IP address is taken from it.

1. **Choose the environment's subnet.**
    - **To use a Container Apps environment your company already has**, use its subnet. The environment must meet section 5, step 1: its network, its accessibility and its type can't be changed once it is made.
    - **Otherwise allocate one** on a virtual network that reaches the databases and the registry's private endpoint. It is `/27` or more, delegated to `Microsoft.App/environments` ([Microsoft's virtual network requirements](https://learn.microsoft.com/azure/container-apps/custom-virtual-networks)). Neither the network nor the subnet's size can be changed once section 5 makes the environment on it.
2. **Allow the traffic inside your network**, all of it TCP:

    | From | To | Port | For |
    |---|---|---|---|
    | The environment's subnet | A Managed Instance's whole subnet, at its VNet-local endpoint: an inbound rule on the network security group of the instance's subnet | 1433 | The apps' quotes |
    | The environment's subnet | A Managed Instance's private endpoint | 1433 | The apps' quotes |
    | The environment's subnet | An Azure SQL Database's private endpoint | 1433 to 65535, with the Redirect connection policy | The apps' quotes |
    | The environment's subnet | The registry's private endpoint | 443 | Pulling each release's image |
    | The agents | The registry's private endpoint | 443 | Pushing each release's image |
    | The agents | The environment's subnet | 443 | Checking each rollout, and comparing staging with production |
    | Underwriters' and your team's machines | The environment's subnet | 443 | Opening the apps |
    | Your team's machines | The databases, as the apps reach them | As for the apps | **Schema**, the tables' SQL, and `haute app serve` |

    At a Managed Instance's VNet-local endpoint, port 1433 to the instance's whole subnet is all either connection type needs, Redirect as well as Proxy ([Microsoft's connection types](https://learn.microsoft.com/azure/azure-sql/managed-instance/connection-types-overview)). Microsoft recommends the Redirect connection policy for an Azure SQL Database reached through a private endpoint, and gives the port range it needs ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview)).

3. **The environment's outbound traffic**, when it goes through a firewall. Put a route table on its subnet that sends `0.0.0.0/0` to the firewall ([Microsoft's outbound traffic control](https://learn.microsoft.com/azure/container-apps/user-defined-routes)). Allow what Microsoft's [Use Azure Firewall with Azure Container Apps](https://learn.microsoft.com/azure/container-apps/use-azure-firewall) lists for every environment and for managed identity. When the logs go to Log Analytics, also allow the `AzureMonitor` service tag on TCP port 443 ([Microsoft's network requirements](https://learn.microsoft.com/azure/container-apps/firewall-integration#outbound)). The apps reach nothing else outside your network, apart from the hosts the pricing team named for its Imports (section 1).
4. **The agents' outbound traffic**, when it goes through a firewall. Allow what Microsoft lists for [self-hosted agents](https://learn.microsoft.com/azure/devops/organizations/security/allow-list-ip-url), and for Haute's jobs:

    | For | Hosts | Port |
    |---|---|---|
    | Python packages | `pypi.org`, `files.pythonhosted.org` | HTTPS 443 |
    | The image's base image | Its registry. For the official `python` image on Docker Hub: `registry-1.docker.io`, `auth.docker.io` and the hosts Docker serves image layers from. Docker's own list names `production.cloudfront.docker.com` and Microsoft's names `production.cloudflare.docker.com`: allow both | HTTPS 443 |
    | Packages the image installs | `deb.debian.org` | HTTP 80 |
    | The packaged app test's SQL Server, which runs in a container on the agent | `mcr.microsoft.com`, `*.data.mcr.microsoft.com` | HTTPS 443 |
    | The agent's own package sources | Every source the agent's `apt-get` reads: a job runs `sudo apt-get update`, which fails if one is refused. On Azure's Ubuntu image, `azure.archive.ubuntu.com` on HTTP 80, and `esm.ubuntu.com` and `packages.microsoft.com` on HTTPS 443 | Each source's own |
    | Signing in to Azure and changing the apps | `login.microsoftonline.com`, `management.azure.com` | HTTPS 443 |
    | A model or optimiser result from MLflow on Databricks, when the pricing team named one in section 1 | The Databricks workspace's host | HTTPS 443 |

    The package sources on HTTP port 80 are served without TLS: `apt` verifies their signed repository metadata, and each package's hash against it. A job's `UsePythonVersion` step may also ask `api.github.com`; refusing it does no harm once the project's Python is in the agent's tool cache.

## 4. The databases

1. **Make a database for each environment** on your company's SQL server ([The SQL server](#the-sql-server)), such as `marine_dev`, `marine_staging` and `marine_prod`. Environments can instead share a database, each in a SQL schema of its own (`HAUTE_STORE_SCHEMA`).
2. **Check the way in.** Section 3's rules let the environment's subnet and your team's machines reach the databases. A Managed Instance's VNet-local endpoint name is in public DNS and resolves to its address inside your network, so it needs no private DNS zone. A private endpoint needs its private DNS zone set up as Microsoft describes, for a [Managed Instance](https://learn.microsoft.com/azure/azure-sql/managed-instance/private-endpoint-overview) or an [Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview).
3. **Make a user for each app's identity** in its environment's database, as a Microsoft Entra ID administrator of the server. The user takes the identity's name:

    ```sql
    CREATE USER [id-marine-staging] FROM EXTERNAL PROVIDER;
    GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO [id-marine-staging];
    ```

    The grant is on the whole schema: more than the app needs, and it covers tables added later. The least the app needs is in [What the database's owners set up](database/access.md#what-the-databases-owners-set-up). An environment in a schema of its own takes that schema in place of `dbo`. The app checks every permission as it starts, and names each one it lacks.

4. **Give your team access** through a Microsoft Entra ID group, `CREATE USER [Pricing Analysts] FROM EXTERNAL PROVIDER;` in each database ([Signing in on Azure](database/access.md#signing-in-on-azure)). The group has:
    - on `dev`, what the apps' users have;
    - on staging and production, read access to their tables, to compare the schema with them;
    - on every database, the right to create and change its tables, when the pricing team runs the tables' SQL in section 9. Otherwise you run it.
5. **Give the pricing team** the server's address, `tcp:<instance>.<dns-zone>.database.windows.net,1433` for a Managed Instance, and each database's name, with its schema when environments share one.

## 5. The Container Apps environment

When the apps go in an environment your company already has (section 3, step 1), check it meets step 1 and go on to step 2. Otherwise make one.

1. **Make the environment** on the subnet from section 3, step 1:
    - a workload profiles environment, Azure's default type, which a route table to a firewall needs;
    - **Internal** accessibility, so its apps have no public address;
    - its logs sent to your Log Analytics workspace.
2. **Note its static IP address and its default domain.**
3. **Give its domain a private DNS zone**, named for the environment's default domain, holding two A records to the static IP address: a wildcard, `*`, and one for the domain itself, `@`. The agents and underwriters' and your team's machines must resolve it, through links to their virtual networks or through your company's DNS.
4. **Keep its logs** as your company keeps other applications' logs. When the app gives an underwriter an incident id, the details of that incident are only in the app's log.

## 6. The apps

1. **Make three Container Apps** in the environment, `marine-dev`, `marine-staging` and `marine`, each with:

    | Setting | Value |
    |---|---|
    | Identity | Its user-assigned identity from section 2 |
    | Image | Any image to start from, such as Microsoft's sample `mcr.microsoft.com/dotnet/samples:aspnetapp`: the first rollout replaces it |
    | Ingress | Enabled and external. In an internal environment, external means reachable from your virtual network, outside the Container Apps environment, not from the internet. The CI jobs must reach the app's address, and each release's own address beside it under the environment's domain |
    | Target port | `8080`, the `port` in `[deploy.container]` as `haute init` writes it |
    | Revision mode | Single |
    | CPU and memory | Enough for the pricing calculation's models, as the pricing team asks. An app may scale to zero: its first request then waits while a replica starts |
    | Scale | At most **one** replica: a minimum of 0 or 1 and a maximum of 1. Single revision mode doesn't limit replicas, and Azure allows up to ten by default. The app keeps who is editing each quote in its own memory, so a second replica would let two underwriters edit the same quote at once |

2. **Set each app to pull from the registry as its identity.** Without it, a new release never starts:

    ```bash
    az containerapp registry set --name <app> --resource-group <resource group> \
      --server <registry>.azurecr.io --identity <the identity's resource ID>
    ```

3. **Set each app's environment variables** ([Where the database is](database/quote-store.md#where-the-database-is)):

    | Variable | `marine-dev` | `marine-staging` | `marine` |
    |---|---|---|---|
    | `HAUTE_ENVIRONMENT` | `dev` | `staging` | `prod` |
    | `HAUTE_STORE_SERVER` | The server's address, from section 4 | The same | The same |
    | `HAUTE_STORE_DATABASE` | `dev`'s database | Staging's database | Production's database |
    | `QUOTES_IDENTITY_CLIENT_ID` | `id-marine-dev`'s client ID | `id-marine-staging`'s client ID | `id-marine`'s client ID |
    | `HAUTE_STORE_SCHEMA` | Only when environments share a database: `dev`'s schema | Staging's schema | Production's schema |

    The client ID's variable is the one the pricing team names in `client_id_env` (section 9): agree the name with them. A workbench with Imports also needs each Import's connection variables ([An Import's connections](database/quote-store.md#an-imports-connections)).

4. **Note each app's address**, `<app>.<default domain>`, for section 7.

With system-assigned identities, turn on each app's identity in step 1, then give it AcrPull and its database user (section 4, step 3). In step 2, give `--identity system`, and leave out `QUOTES_IDENTITY_CLIENT_ID` in step 3.

## 7. Underwriters' sign-in

1. **Make one app registration** in Microsoft Entra ID, which signs underwriters and your team in to all three apps. It has:
    - a redirect URI for each app, `https://<the app's address>/.auth/login/aad/callback`, with ID tokens issued;
    - version 2 access tokens (`api.requestedAccessTokenVersion` 2 in its manifest), so that a token CI asks for names the registration's client ID as its audience;
    - a client secret, which the apps' built-in authentication holds. It expires, so note the date ([What your IT team looks after](targets/azure-container-apps.md#what-your-it-team-looks-after)).
2. **Decide who may sign in.** To admit only some people, turn on **Assignment required** on the registration's enterprise application, and assign the underwriters' and your team's users or groups to it. Then grant admin consent for your tenant: with assignment required, nobody can consent for themselves, and they are asked for an administrator's approval instead of signing in. As at least a Cloud Application Administrator, open **Enterprise apps**, the application, **Permissions**, and press **Grant admin consent** ([Microsoft's admin consent](https://learn.microsoft.com/entra/identity/enterprise-apps/grant-admin-consent)). CI's identities need assigning too (section 8, step 4). Without assignment required, anyone in your Microsoft Entra ID tenant can sign in.
3. **Decide who may change quotes.** When the pricing team named an app role in section 1, make it on the registration and assign it to the underwriters who quote ([Setting up the app role](targets/azure-container-apps.md#setting-up-the-app-role)). Without one, everyone the apps sign in can change quotes.
4. **Turn on built-in authentication on each app**, with Microsoft as its identity provider:
    - the registration's client ID and secret, with the issuer `https://login.microsoftonline.com/<tenant ID>/v2.0`;
    - allowed token audiences: the client ID and `api://<client ID>`;
    - **Restrict access** set to **Require authentication**, with a request that isn't signed in redirected to the sign-in page, and HTTPS required. In the Azure CLI, that is `az containerapp auth update --action RedirectToLoginPage --require-https true`.

CI signs in through this registration too, to check each rollout and to compare staging with production. Section 8, step 4, lets it.

## 8. Azure DevOps

1. **Make the service connection `haute-azure`**, which rolls out staging and production: **Azure Resource Manager**, signing in by **Workload identity federation**, scoped to the subscription the registry and the apps are in ([Signing in to Azure](../deployment/ci/azure-devops.md#signing-in-to-azure)). Give its identity:
    - **AcrPush** and **Reader** on the registry;
    - **Container Apps Contributor** on `marine-staging` and `marine`.
2. **Make the service connection `haute-azure-dev`** the same way, for the dev app alone. Give its identity **AcrPush** and **Reader** on the registry, and **Container Apps Contributor** on `marine-dev` alone.
3. **Allow only `main` to use `haute-azure`.** Under its **Approvals and checks**, add a branch control check allowing `refs/heads/main` alone. The dev stage runs on any branch, whose pipeline file whoever pushes the branch can change, so it uses `haute-azure-dev` instead.
4. **Let both identities sign in to the apps**, where the sign-in registration's enterprise application requires assignment. Without the assignment, CI gets no token to check the app. The role to assign depends on the registration:
    - **It has no app roles:** the default access role, `00000000-0000-0000-0000-000000000000`.
    - **It has app roles, such as the one for changing quotes:** give it an app role that applications can hold, and assign that one. Don't assign the role for changing quotes: CI only prices and reads quotes.

    With Microsoft Graph PowerShell, as a Cloud Application Administrator, for each connection's identity. `AppRoleId` is the role chosen above: `00000000-0000-0000-0000-000000000000` for default access, or the app role's ID.

    ```powershell
    Connect-MgGraph -Scopes "AppRoleAssignment.ReadWrite.All", "Application.Read.All"
    New-MgServicePrincipalAppRoleAssignedTo -ServicePrincipalId "<the registration's service principal ID>" -BodyParameter @{
      PrincipalId = "<the connection identity's service principal ID>"
      ResourceId  = "<the registration's service principal ID>"
      AppRoleId   = "<the role's ID>"
    }
    ```

5. **Make three Azure DevOps environments**, `dev`, `staging` and `production`, under **Pipelines** → **Environments** → **New environment**, each with Resource **None**. Under each one's **Approvals and checks**, add an **Exclusive lock**, so one rollout of it runs at a time. Add an **Approvals** check on `production` if someone other than whoever starts the stage must approve it. Make `staging` and `production` before the first run on `main`: a run that a push starts can't make them.
6. **Make the pipeline** from `azure-pipelines.yml` ([Step 3](../deployment/ci/azure-devops.md#step-3-create-the-pipeline) under API Deployment):
    - On Azure Repos, the editor's Push may already have made it, with the build validation branch policy on `main` that checks pull requests. Where it couldn't, add the policy as Step 3 describes, or pull requests aren't checked.
    - Skip Step 3's release-tag permission: a workbench release is recorded on the app, not as a Git tag.
    - When the pipeline takes a model or an optimiser result from MLflow on Databricks (section 1), add the pipeline variables `DATABRICKS_MLFLOW_HOST` and `DATABRICKS_MLFLOW_TOKEN`, with **Keep this value secret** ticked on each.
    - Save it without running it: its first run is the first release, in section 10.
7. **Let the pipeline use** both service connections, the three environments and the agent pool, under each one's **Security** settings. Otherwise the first run asks for each.

The full detail of each item is on [Azure DevOps Pipelines](ci/azure-devops.md#setting-up).

## 9. The project's settings and the tables

1. **Fill in the project's two files** with what your IT team made:

    | What | Where it goes | From |
    |---|---|---|
    | The registry's login server, with a repository name for the image, such as `pricingacr.azurecr.io/pricing` | `registry` in `[deploy.container]` in `haute.toml` ([The image](targets/azure-container-apps.md#the-image)) | Your IT team |
    | Each app's name and resource group | `container_app` and `resource_group` in `[workbench.app.dev]`, `[workbench.app.staging]` and `[workbench.app.prod]` in `haute.toml` ([The apps](targets/azure-container-apps.md#the-apps)) | Section 6 |
    | With user-assigned identities, the variable that holds each app's identity's client ID, such as `QUOTES_IDENTITY_CLIENT_ID`. Leave it out with system-assigned identities | `client_id_env` in each `[workbench.store.<environment>]` in `haute.toml` ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)) | Section 6, step 3 |
    | The app role's value, when only some underwriters may change quotes | `edit_role` in `[workbench.app]` in `haute.toml` | Section 7 |
    | The service connections' names, when they aren't `haute-azure` and `haute-azure-dev` | `service_connection` in `[ci]`, and in `[ci.dev]` for the dev app's, in `haute.toml` | Section 8 |
    | The agent pool's name | `runner` in `[ci]` in `haute.toml` | Your IT team |
    | Each database's server address and name, and its schema when environments share a database | `server`, `database` and `schema` in `[dev]`, `[staging]` and `[prod]` in `connections.toml` ([On your machine](database/quote-store.md#on-your-machine)) | Section 4 |

2. **Update the pipeline file.** After changing `[ci]` or `[ci.dev]`, run `haute ci update` ([Where the jobs run](../deployment/ci/azure-devops.md#where-the-jobs-run)). Commit `haute.toml`, `connections.toml` and `azure-pipelines.yml` on a branch: merging it is the first release, in section 10.
3. **Make the tables** before the first release:
    1. Open **Schema** in the editor and choose `dev` in **Database**.
    2. Press **Export SQL** and download the script.
    3. Run it on `dev`, staging and production, or give it to your database's owners to run.

    One script serves all three when their tables are in the same SQL schema. An environment with a schema of its own needs its own script ([Changing an environment's tables](database/changes.md#changing-an-environments-tables)). A release whose database lacks its tables opens no quote, and its run fails ([When the tables don't fit the release](database/changes.md#when-the-tables-dont-fit-the-release)).

4. **Try the app on your machine.** `haute app serve` opens it on `dev`'s database, signed in as you ([Trying the app on your machine](index.md#trying-the-app-on-your-machine)).

## 10. The first release

1. **Merge the settings to `main`** through a pull request. The pull request's run validates them. The merge's run builds the image, pushes it, rolls the staging app out to it and checks it. Its impact report says there is nothing to compare yet, since production has no release.
2. **Check staging.** Open the staging app's address and sign in as an underwriter would.
3. **Start the production stage** from the run's page ([Releasing](ci/azure-devops.md#releasing)).
4. **Check production.** Open the production app's address and sign in.
5. **Try a branch on the dev app.** Choose **Run pipeline**, pick the branch and tick **Deploy this branch to the dev app** ([Trying a branch on the dev app](releasing.md#trying-a-branch-on-the-dev-app)). The branch must hold `haute.toml` with `[workbench.app.dev]` filled in: merge `main` into a branch made before that change. Then open the dev app's address.
