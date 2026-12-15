# Setting Up on Azure

A workbench project is released as an app. The app is a container that serves the underwriters' quote screens, prices each quote with the project's pricing calculation, and keeps the quotes in a SQL database. Each of the project's three environments, `dev`, `staging` and `prod`, has an app and a database of its own. Azure DevOps builds each release, rolls the staging app out to it, compares staging with production on saved quotes, and rolls production out when someone starts it. The pricing team tries a branch on the dev app before merging it.

This page sets all of that up by hand, in the order to do it: in the Azure portal, the Microsoft Entra admin center and Azure DevOps. One step uses Cloud Shell, the command line the portal opens in your browser, for a setting the portal can't make before the first release. Where Azure's default is already what Haute needs, the step leaves it out, or says to leave it as it is where changing it would break the setup. Each section is one team's work, in numbered steps.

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
| 8. Azure DevOps | Your IT team, with an Azure DevOps administrator and a Microsoft Entra ID administrator |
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

These are shared pieces of your company's Azure that Haute builds on. For each one you have, check it as described, and leave it as it is where it already passes. Make any you don't have. Once all are in place, skip to [section 1](#1-the-project).

### Downloads from the internet: check this first

Haute's jobs download packages and images directly from the internet: PyPI, Docker Hub, Debian's and Ubuntu's package sources, and Microsoft's container registry ([section 3](#3-the-network), step 4). Haute has no setting for a proxy or an internal package mirror. Where your company allows downloads only through a mirror, the agents need an exception for these hosts. Arrange it before you start, since it may take longest.

### Your virtual network and DNS

- **A virtual network** that the agents and the Container Apps environment are on or reach, and that reaches the registry's and the databases' private endpoints. It needs room for a subnet of the environment's own, `/27` or more ([section 3](#3-the-network)).
- **Underwriters' and your team's machines** reach it, from the office or over its VPN.
- **Private DNS.** The agents and the environment resolve `privatelink.azurecr.io`, for the registry. The agents and those machines resolve a zone for the environment's domain, which section 5 makes. Where your company holds its private DNS zones centrally, they are linked or forwarded there.
- **Azure Policy** that allows what the sections below make: a Container Apps environment, a private DNS zone or record for its domain, and a route table on its subnet. Some companies have yet to approve Container Apps.

### The container registry

Open the registry in the Azure portal.

- **Settings** → **Properties**: **Pricing plan** is **Premium**, the only tier that takes a private endpoint.
- **Settings** → **Networking** → **Public access**: **Public network access** is **Disabled**.
- **Settings** → **Networking** → **Private access**: it has a private endpoint, in a subnet that both the agents and the Container Apps environment reach. Without one, choose **Create a private endpoint connection**, and on its **DNS** tab leave **Integrate with private DNS zone** at **Yes**, with the zone `privatelink.azurecr.io`.
- **The zone `privatelink.azurecr.io`** holds the endpoint's two A records: one for the registry, `<registry>`, and one for its data endpoint, `<registry>.<region>.data`. Without them, neither the agents nor the apps reach the registry.
- **Settings** → **Properties** → **Role assignment permissions mode.** Sections 2 and 8 give the apps **AcrPull** and the pipeline **AcrPush**, which only **RBAC Registry Permissions** honours. Under **RBAC Registry + ABAC Repository Permissions**, leave the mode as it is and give Microsoft's equivalents in their place: **Container Registry Repository Reader** with **Container Registry Repository Catalog Lister** for AcrPull, and **Container Registry Repository Writer** for AcrPush ([Microsoft's ABAC repository permissions](https://learn.microsoft.com/azure/container-registry/container-registry-rbac-abac-repository-permissions)).

### The SQL server

On an **Azure SQL Managed Instance**, open the instance in the Azure portal:

- **Settings** → **Microsoft Entra ID** names a Microsoft Entra ID administrator. Without one, choose **Set admin**, pick a user or group, and save. **Microsoft Entra-only authentication** can be on ([Signing in on Azure](database/access.md#signing-in-on-azure)).
- **Security** → **Identity**: **System assigned managed identity** has **Status** **On**. Azure gives an instance one when it is made, but an instance made from the Azure CLI or a template may have none. Without it, set **Status** to **On** and save.
- **The identity holds the Directory Readers role** in Microsoft Entra ID. Where it doesn't, **Settings** → **Microsoft Entra ID** shows a banner asking for it: a Privileged Role Administrator selects it and chooses **Grant permissions** ([Microsoft's Directory Readers for Azure SQL](https://learn.microsoft.com/azure/azure-sql/database/authentication-aad-directory-readers-role)).

Section 4's `CREATE USER ... FROM EXTERNAL PROVIDER` needs both to find the apps' identities, and an instance long in use can still lack them. Without an identity, `CREATE USER` fails with "Server identity is not configured"; with one that lacks Directory Readers, with "Server identity does not have Azure Active Directory Readers permission".

On an **Azure SQL logical server** (Azure SQL Database), open the server: it has a Microsoft Entra ID administrator, and under **Security** → **Networking** → **Public access**, **Public network access** is set to **Disable**, with its databases reached through private endpoints. Adding a private endpoint leaves public access on ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview#disable-public-access-to-your-logical-server)).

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

1. **Make three user-assigned managed identities**, one for each app. In the Azure portal, search for **Managed Identities**, choose **Create**, and fill in the subscription, resource group, region and name: `id-marine-dev`, `id-marine-staging` and `id-marine`. Then **Review + create** and **Create**.
2. **Note each one's client ID**, from its **Overview** page. Section 6 uses it.
3. **Give all three AcrPull** on the registry. Open the registry, **Access control (IAM)** → **Add** → **Add role assignment**. On **Role**, choose **AcrPull**. On **Members**, choose **Managed identity**, then **Select members**, and pick the three identities. Then **Review + assign**. Under ABAC repository permissions, give their equivalents instead ([The container registry](#the-container-registry)).

With system-assigned identities instead, skip this section. An app's system-assigned identity exists only once the app is made, in section 5 or 6: give it AcrPull and its database user (section 4, step 3) then.

## 3. The network

The environment's subnet comes first: the rules name it, and the environment's static IP address is taken from it.

1. **Choose the environment's subnet.**
    - **To use a Container Apps environment your company already has**, use its subnet. The environment must meet section 5, step 1: its network, its accessibility and its type can't be changed once it is made.
    - **Otherwise make one** on a virtual network that reaches the databases and the registry's private endpoint. Open the virtual network, **Settings** → **Subnets** → **+ Subnet**. Give it a **Name**, and a **Starting address** and a **Size** of `/27` or more. Under **Subnet Delegation**, set **Delegate subnet to a service** to `Microsoft.App/environments`. Then **Add** ([Microsoft's virtual network requirements](https://learn.microsoft.com/azure/container-apps/custom-virtual-networks)). Leave **Enable private subnet (no default outbound access)** as the portal sets it: Microsoft says private subnets don't apply to a subnet delegated to a service, which manages its own outbound traffic ([Microsoft's default outbound access](https://learn.microsoft.com/azure/virtual-network/ip-services/default-outbound-access)). Neither the network nor the subnet's size can be changed once section 5 makes the environment on it.
2. **Allow the traffic inside your network,** where your company blocks it. Azure's default network security group rules already allow all traffic between a virtual network's subnets, and from the networks peered or connected to it. Change nothing where those defaults still hold. Where your network security groups deny traffic between subnets, or a firewall sits between your networks, allow this, all of it TCP:

    | From | To | Port | For |
    |---|---|---|---|
    | The environment's subnet | A Managed Instance's whole subnet, at its VNet-local endpoint | 1433 | The apps' quotes |
    | The environment's subnet | A Managed Instance's private endpoint | 1433 | The apps' quotes |
    | The environment's subnet | An Azure SQL Database's private endpoint | 1433 to 65535, with the Redirect connection policy | The apps' quotes |
    | The environment's subnet | The registry's private endpoint | 443 | Pulling each release's image |
    | The agents | The registry's private endpoint | 443 | Pushing each release's image |
    | The agents | The environment's subnet | 443 | Checking each rollout, and comparing staging with production |
    | Underwriters' and your team's machines | The environment's subnet | 443 | Opening the apps |
    | Your team's machines | The databases, as the apps reach them | As for the apps | **Schema**, the tables' SQL, and `haute app serve` |

    For a rule on a network security group, such as the one on a Managed Instance's subnet: open the group, **Settings** → **Inbound security rules** → **+ Add**. Set **Source** to **IP Addresses** with the source's address range, **Destination** to **IP Addresses** with the destination's, **Service** to **Custom**, **Destination port ranges** to the port, **Protocol** to **TCP** and **Action** to **Allow**, with a **Priority** ahead of the rule that denies the traffic, and give it a **Name**. Then **Add**.

    At a Managed Instance's VNet-local endpoint, port 1433 to the instance's whole subnet is all either connection type needs, Redirect as well as Proxy ([Microsoft's connection types](https://learn.microsoft.com/azure/azure-sql/managed-instance/connection-types-overview)). Microsoft recommends the Redirect connection policy for an Azure SQL Database reached through a private endpoint, and gives the port range it needs ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview)).

3. **The environment's outbound traffic**, when it goes through a firewall. Send it to the firewall with a route table on its subnet ([Microsoft's outbound traffic control](https://learn.microsoft.com/azure/container-apps/user-defined-routes)):
    1. Search for **Route tables** and choose **Create**. Give the subscription, resource group, region and a name, and set **Propagate gateway routes** to **No**. Then **Review + create** and **Create**.
    2. In the route table, **Settings** → **Routes** → **+ Add**: a **Route name**, **Destination type** **IP Addresses**, **Destination IP addresses/CIDR ranges** `0.0.0.0/0`, **Next hop type** **Virtual appliance**, and **Next hop address** the firewall's private IP address, from the firewall's **Overview**. Then **Add**.
    3. **Settings** → **Subnets** → **+ Associate**: the environment's virtual network and subnet.

    On the firewall, allow what Microsoft's [Use Azure Firewall with Azure Container Apps](https://learn.microsoft.com/azure/container-apps/use-azure-firewall) lists for every environment and for managed identity. For the environment's logs (section 5, step 2), also allow the `AzureMonitor` service tag on TCP port 443 ([Microsoft's network requirements](https://learn.microsoft.com/azure/container-apps/firewall-integration#outbound)). The apps reach nothing else outside your network, apart from the hosts the pricing team named for its Imports (section 1).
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

1. **Make a database for each environment** on your company's SQL server ([The SQL server](#the-sql-server)), such as `marine_dev`, `marine_staging` and `marine_prod`: on the server's **Overview** page in the Azure portal, choose **New database** on a Managed Instance, or **Create database** on a logical server. Environments can instead share a database, each in a SQL schema of its own (`HAUTE_STORE_SCHEMA`).
2. **Check the way in.** On a Managed Instance there is nothing to do: its VNet-local endpoint's name is in public DNS and resolves to its address inside your network. A private endpoint needs its private DNS zone, as Microsoft describes for a [Managed Instance](https://learn.microsoft.com/azure/azure-sql/managed-instance/private-endpoint-overview) or an [Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview).
3. **Make a user for each app's identity** in its environment's database. Run this as a Microsoft Entra ID administrator of the server, in SQL Server Management Studio or Visual Studio Code's SQL Server extension, on a machine inside your network: the portal's query editor is for Azure SQL Database alone. The user takes the identity's name:

    ```sql
    CREATE USER [id-marine-staging] FROM EXTERNAL PROVIDER;
    GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO [id-marine-staging];
    ```

    The grant is on the whole schema: more than the app needs, and it covers tables added later. The least the app needs is in [What the database's owners set up](database/access.md#what-the-databases-owners-set-up). An environment in a schema of its own takes that schema in place of `dbo`. The app checks every permission as it starts, and names each one it lacks.

4. **Give your team access** through a Microsoft Entra ID group, `CREATE USER [Pricing Analysts] FROM EXTERNAL PROVIDER;` in each database ([Signing in on Azure](database/access.md#signing-in-on-azure)). The group has:
    - on `dev`, what the apps' users have;
    - on staging and production, read access to their tables, to compare the schema with them;
    - on every database, the right to create and change its tables, when the pricing team runs the tables' SQL in section 9. Otherwise you run it.
5. **Give the pricing team** the server's address and each database's name, with its schema when environments share one. A Managed Instance's address is `tcp:<host>,1433`, with the **Host** its **Overview** shows, such as `<instance>.<dns-zone>.database.windows.net`.

## 5. The Container Apps environment

The portal makes an environment only along with an app, so you make it with the first app, `marine-dev`.

When the apps go in an environment your company already has (section 3, step 1), check it instead: its **Overview** shows **Environment type** **Workload profiles**, and its **Settings** → **Networking** shows **Virtual IP** **Internal**. Then skip steps 1 and 2, and make all three apps in section 6. Come back for steps 3 and 4 where its domain has no DNS zone yet, with the first of those apps in place of `marine-dev`.

1. **Make the environment with `marine-dev`.** In the Azure portal, search for **Container Apps**, choose **Create** → **Container App**, and fill in its **Basics** as section 6, step 1, describes for `marine-dev`, with **Region** your virtual network's. Then, under **Container Apps environment**, choose **Create new environment**. The environment is made in the app's subscription, resource group and region. Fill in:
    - **Basics:** its **Environment name**.
    - **Monitoring:** leave **Logs Destination** at **Azure Monitor**, which step 2 sends to your Log Analytics workspace. Microsoft calls **Azure Log Analytics** a legacy destination ([Microsoft's announcement](https://aka.ms/aca/azure-log-analytics-announcement)).
    - **Networking:** **Use your own virtual network** **Yes**, then the **Virtual network** and the **Subnet** from section 3, step 1. Set **Virtual IP** to **Internal**, so its apps have no public address.

    Leave its **Workload profiles** tab as it is: the environment has the type a route to a firewall needs. Choose **Create**, which takes you back to the app. Fill in the app's **Container** and **Ingress** tabs as section 6, step 1, describes, then **Review + create** and **Create**. The environment is made with the app.
2. **Send its logs to your Log Analytics workspace.** Open the environment: `marine-dev`'s **Overview** links it, under **Container Apps Environment**. **Monitoring** → **Diagnostic settings** → **+ Add diagnostic setting**, refreshing the page if it isn't there yet. Give a **Diagnostic setting name**, tick **allLogs** under **Category groups**, and tick **Send to Log Analytics workspace** with your workspace. Then **Save** ([Microsoft's log options](https://learn.microsoft.com/azure/container-apps/log-options)). When the app gives an underwriter an incident id, the details of that incident are only in the app's log there.
3. **Note its static IP address and its default domain.** The environment's **Overview** shows its **Static IP**. Its default domain is `marine-dev`'s **Application Url**, on the app's **Overview**, without `https://marine-dev.`: for `https://marine-dev.purplesea-1a2b3c4d.uksouth.azurecontainerapps.io`, it is `purplesea-1a2b3c4d.uksouth.azurecontainerapps.io`.
4. **Give its domain a private DNS zone.** The agents and underwriters' and your team's machines must resolve it. Where your company's DNS is held centrally, add the zone and its records there instead.
    1. Search for **Private DNS zones** and choose **Create**. Give the subscription and resource group, and as its **Name** the environment's default domain. Then **Review + create** and **Create**.
    2. In the zone, **DNS Management** → **Recordsets** → **+ Add**: **Name** `*`, **Type** **A**, and **IP address** the environment's static IP address. Then **Add**.
    3. Add a second A record the same way, with **Name** `@`.
    4. **DNS Management** → **Virtual Network Links** → **+ Add**: a **Link name** and the **Virtual Network**. Then **Create**. Add a link for each virtual network the agents and those machines resolve names from.

## 6. The apps

1. **Make the other two Container Apps**, `marine-staging` and `marine`: section 5 made `marine-dev` with the environment. In an environment your company already had, make all three. In the Azure portal, search for **Container Apps**, choose **Create** → **Container App**, and fill in only these. Leave everything else as it is.
    - **Basics:** the subscription, the resource group and the app's name. Leave **Deployment source** at **Container image**. Set **Region** to the environment's, and **Container Apps environment** to the one from section 5.
    - **Container:** make sure **Use quickstart image** is unticked, and give the container a **Name**, such as the app's. Set **Image source** to **Docker Hub or other registries**, **Image type** to **Public**, **Registry login server** to `mcr.microsoft.com`, and **Image and tag** to `dotnet/samples:aspnetapp`. This is Microsoft's sample, which serves on port 8080 like Haute's app, and the first rollout replaces it. Set **CPU and memory** to what the pricing calculation's models need, as the pricing team asks. Under **Environment variables**, add the app's variables from the table below ([Where the database is](database/quote-store.md#where-the-database-is)).
    - **Ingress:** tick **Ingress**, and set **Ingress traffic** to **Accepting traffic from anywhere**. In an internal environment, that means from your virtual network, never the internet: the CI jobs reach the app's address, and each release's own address under the environment's domain. Set **Target port** to `8080`, the `port` in `[deploy.container]` as `haute init` writes it. Leave **Insecure connections** unticked: sign-in needs HTTPS.

    Then **Review + create** and **Create**.

    | Variable | `marine-dev` | `marine-staging` | `marine` |
    |---|---|---|---|
    | `HAUTE_ENVIRONMENT` | `dev` | `staging` | `prod` |
    | `HAUTE_STORE_SERVER` | The server's address, from section 4 | The same | The same |
    | `HAUTE_STORE_DATABASE` | `dev`'s database | Staging's database | Production's database |
    | `QUOTES_IDENTITY_CLIENT_ID` | `id-marine-dev`'s client ID | `id-marine-staging`'s client ID | `id-marine`'s client ID |
    | `HAUTE_STORE_SCHEMA` | Only when environments share a database: `dev`'s schema | Staging's schema | Production's schema |

    The client ID's variable is the one the pricing team names in `client_id_env` (section 9): agree the name with them. A workbench with Imports also needs each Import's connection variables ([An Import's connections](database/quote-store.md#an-imports-connections)).

2. **Give each app its identity.** In the app, **Security** → **Identity** → **User assigned** → **+ Add**, pick its identity from section 2, and **Add**.
3. **Set each app to pull from the registry as its identity, and to run at most one replica.** The portal sets an app's registry only along with an image already in it, and the registry holds none until the first release. So open **Cloud Shell** from the portal's top bar, in Bash, and run this for each app, with its own name and its identity's. The second command sets the replicas, which saves a trip to each app's **Scale** page:

    ```bash
    az containerapp registry set --name marine-staging --resource-group <resource group> \
      --server <registry>.azurecr.io \
      --identity $(az identity show --name id-marine-staging --resource-group <resource group> --query id --output tsv)
    az containerapp update --name marine-staging --resource-group <resource group> --max-replicas 1
    ```

    - **The registry:** without it, a new release never starts.
    - **One replica at most:** Azure's default is up to ten. The app keeps who is editing each quote in its own memory, so a second replica would let two underwriters edit the same quote at once. An app may scale to zero, Azure's default minimum: its first request then waits while a replica starts. To keep one running, add `--min-replicas 1`.
    - **Leave the revision mode at Single,** Azure's default, which doesn't limit replicas.

4. **Note each app's address**, its **Application Url** on its **Overview** page, for section 7.

With system-assigned identities, in step 2 choose **System assigned**, set **Status** to **On** and **Save**, then give the identity AcrPull and its database user (section 4, step 3). In step 3, give `--identity system`, and leave out `QUOTES_IDENTITY_CLIENT_ID` in step 1.

## 7. Underwriters' sign-in

One app registration in Microsoft Entra ID signs underwriters and your team in to all three apps.

1. **Make the registration.** In the Microsoft Entra admin center, **App registrations** → **New registration**. Give it a name for all three apps, such as `marine-sign-in`, and leave its supported account types as they are. Under **Redirect URI**, choose **Web** and enter `https://<marine-dev's address>/.auth/login/aad/callback`. Then **Register**.
2. **Finish its sign-in settings.** In the registration, **Authentication**:
    - **Add Redirect URI** → **Web**, once for `marine-staging` and once for `marine`, the same way, so each app has one;
    - tick **ID tokens (used for implicit and hybrid flows)**, on the **Settings** tab where the page has tabs, and save.
3. **Give it version 2 access tokens.** **Manifest**: in `api`, set `"requestedAccessTokenVersion": 2`, and save. A token CI asks for then names the registration's client ID as its audience, which every app accepts.
4. **Give it a client secret.** **Certificates & secrets** → **New client secret**: choose when it expires, and **Add**. Copy its **Value** now: it is shown only once. Note the expiry date: the apps stop signing anyone in when the secret expires ([What your IT team looks after](targets/azure-container-apps.md#what-your-it-team-looks-after)).
5. **Turn on sign-in on each app.** In the Azure portal, open the app, **Security** → **Authentication** → **Add identity provider**, and choose **Microsoft** as the **Identity provider**. Leave **Tenant type** at **Workforce**. Under **App registration type**, choose **Provide the details of an existing app registration**, and fill in:
    - **Application (client) ID**: the registration's, from its **Overview**;
    - **Client secret (recommended)**: the value from step 4;
    - **Issuer URL**: replace what the portal fills in with `https://login.microsoftonline.com/<tenant ID>/v2.0`, with the **Directory (tenant) ID** from the registration's **Overview**.

    Leave **Allowed token audiences** empty: the client ID is always allowed. Under **Additional checks**, set **Client application requirement** to **Allow requests from any application (Not recommended)**. CI asks for its token as its own identity, and the portal's default, **Allow requests only from this application itself**, accepts only tokens the registration obtained itself. Step 6 then limits who can get a token at all: without it, any person and any application in your Microsoft Entra ID tenant can. Leave **Identity requirement**, and under **Container App authentication settings**, **Restrict access** at **Require authentication** and **Unauthenticated requests** at **HTTP 302 Found redirect**. Then **Add**.
6. **Decide who may sign in.** Without this step, anyone in your Microsoft Entra ID tenant can sign in. To admit only some people:
    1. In the Microsoft Entra admin center, **Enterprise apps** → **All applications** → the registration's application → **Properties**. Set **Assignment required?** to **Yes**, and save.
    2. **Users and groups** → **Add user/group**: pick the underwriters' and your team's users or groups, and **Assign**.
    3. **Security** → **Permissions** → **Grant admin consent**, as at least a Cloud Application Administrator. With assignment required, nobody can consent for themselves, and they are asked for an administrator's approval instead of signing in ([Microsoft's admin consent](https://learn.microsoft.com/entra/identity/enterprise-apps/grant-admin-consent)).

    CI's identities then need access too (section 8, step 5).
7. **Decide who may change quotes.** When the pricing team named an app role in section 1, make it on the registration and assign it to the underwriters who quote ([Setting up the app role](targets/azure-container-apps.md#setting-up-the-app-role)). Without one, everyone the apps sign in can change quotes.

CI signs in through this registration too, to check each rollout and to compare staging with production. Section 8, step 5, lets it.

## 8. Azure DevOps

1. **Make the two service connections.** `haute-azure` rolls out staging and production, and `haute-azure-dev` the dev app alone. In Azure DevOps, **Project settings** → **Service connections** → **New service connection** → **Azure Resource Manager** → **Next**, then:
    - **App registration (automatic)**, with the credential **Workload identity federation**;
    - **Scope level** **Subscription**, and the subscription the registry and the apps are in;
    - **Resource group** left empty;
    - **Service Connection Name** `haute-azure`, and the second time `haute-azure-dev`;
    - **Grant access permission to all pipelines** left unticked: step 8 lets this pipeline alone use them.

    Then **Save** ([Signing in to Azure](../deployment/ci/azure-devops.md#signing-in-to-azure)). The automatic option needs you to be an Owner of the subscription. Without that, an Owner makes the connections, or you make them with Microsoft's manual option ([Microsoft's manual workload identity federation](https://learn.microsoft.com/azure/devops/pipelines/release/configure-workload-identity)), which gives the identity no role: skip step 2, and in step 3 give it the roles there in place of the Contributor role Microsoft's page suggests.
2. **Replace their Contributor role.** Azure DevOps makes each connection's identity a Contributor on the subscription. That is far more than Haute needs, and on `haute-azure-dev`, which any branch's run uses, it would reach production. In the Azure portal, open the subscription's **Access control (IAM)** → **Role assignments**, and remove the Contributor assignment of each connection's identity. Its name is its app registration's: the connection's page in Azure DevOps links to it as **Manage App registration**.
3. **Give each identity its roles.** On each resource, **Access control (IAM)** → **Add** → **Add role assignment**: choose the role, then on **Members** choose **User, group, or service principal**, **Select members**, and pick the connection's identity. Then **Review + assign**.

    | Role | On | `haute-azure` | `haute-azure-dev` |
    |---|---|---|---|
    | **AcrPush**, or its equivalent under ABAC repository permissions | The registry | ✓ | ✓ |
    | **Reader** | The registry | ✓ | ✓ |
    | **Container Apps Contributor** | `marine-staging` and `marine` | ✓ | |
    | **Container Apps Contributor** | `marine-dev` | | ✓ |

4. **Allow only `main` to use `haute-azure`.** In Azure DevOps, open the connection, and on its **Approvals and checks** tab choose **+** → **Branch control**. Allow `refs/heads/main` alone, and **Create**. The dev stage runs on any branch, whose pipeline file whoever pushes the branch can change, so it uses `haute-azure-dev` instead.
5. **Let both identities sign in to the apps**, where section 7, step 6, required assignment. Without it, CI gets no token to check the app.
    1. **Make a role for CI.** In the Microsoft Entra admin center, **App registrations** → the sign-in registration → **App roles** → **Create app role**. Set **Allowed member types** to **Applications**, and give it a **Display name**, a **Value**, such as `Quotes.Check`, and a **Description**. Leave **Do you want to enable this app role?** ticked, and **Apply**.
    2. **Give it to each connection's identity.** Open the connection's own app registration → **API permissions** → **Add a permission** → **My APIs**, or **APIs my organization uses** searching its name, and pick the sign-in registration. Under **Application permissions**, tick the role, and **Add permissions**.
    3. **Grant admin consent for** your tenant, on the same page, and **Yes**, as at least a Cloud Application Administrator.

    The role only lets CI sign in: CI prices and reads quotes, and never changes one.
6. **Make three Azure DevOps environments**, `dev`, `staging` and `production`: **Pipelines** → **Environments** → **New environment** (**Create environment** in a project with none). Give the **Name**, leave **Resource** at **None**, and **Create**. Then on each one's **Approvals and checks** tab, choose **+** → **Exclusive lock** → **Create**, so one rollout of it runs at a time. Add an **Approvals** check on `production` if someone other than whoever starts the stage must approve it. Make `staging` and `production` before the first run on `main`: a run that a push starts can't make them.
7. **Make the pipeline**, unless the editor's Push made it: on Azure Repos it may have, with the build validation policy below. Look under **Pipelines** first.
    1. **Pipelines** → **New pipeline** → **Azure Repos Git** → the repository → **Existing Azure Pipelines YAML file**, and choose `/azure-pipelines.yml` on `main`. Then, from **Run**'s menu, **Save**, without running it: its first run is the first release, in section 10.
    2. **Check pull requests.** **Repos** → **Branches** → `main`'s **More options** → **Branch policies** → **+** beside **Build validation**: choose the pipeline as its **Build pipeline**, and **Save**. Without it, pull requests aren't checked.
    3. **When the pipeline takes a model or an optimiser result from MLflow on Databricks** (section 1), open it with **Edit** → **Variables** → **New variable**, and add `DATABRICKS_MLFLOW_HOST` and `DATABRICKS_MLFLOW_TOKEN`, with **Keep this value secret** ticked on each. Then save.
8. **Let the pipeline use** both service connections, the three environments and the agent pool. On each, **⋮** → **Security** (on the agent pool, **Project settings** → **Agent pools** → the pool → **Security**), and under **Pipeline permissions** add the pipeline. Otherwise the first run waits for someone to permit each one.

The full detail of each item is on [Azure DevOps Pipelines](ci/azure-devops.md#setting-up).

## 9. The project's settings and the tables

1. **Fill in the project's two files** with what your IT team made:

    | What | Where it goes | From |
    |---|---|---|
    | The registry's login server, with a repository name for the image, such as `pricingacr.azurecr.io/pricing` | `registry` in `[deploy.container]` in `haute.toml` ([The image](targets/azure-container-apps.md#the-image)) | Your IT team |
    | Each app's name and resource group | `container_app` and `resource_group` in `[workbench.app.dev]`, `[workbench.app.staging]` and `[workbench.app.prod]` in `haute.toml` ([The apps](targets/azure-container-apps.md#the-apps)) | Section 6 |
    | With user-assigned identities, the variable that holds each app's identity's client ID, such as `QUOTES_IDENTITY_CLIENT_ID`. Leave it out with system-assigned identities | `client_id_env` in each `[workbench.store.<environment>]` in `haute.toml` ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)) | Section 6, step 1 |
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
