# Setting Up on Azure

A workbench project is released as an app. The app is a container that serves the underwriters' quote screens, prices each quote with the project's pricing calculation, and keeps the quotes in a SQL database. Each of the project's three environments, `dev`, `staging` and `prod`, has an app and a database of its own. Azure DevOps builds each release, rolls the staging app out to it, compares staging with production on saved quotes, and rolls production out when someone starts it. The pricing team tries a branch on the dev app before merging it.

This page sets all of that up by hand, in the order to do it. Each step has two panes: **Browser**, in the Azure portal, the Microsoft Entra admin center and Azure DevOps; and **Terminal**, with the Azure CLI. Both make the same thing: use whichever your team prefers, and choosing a pane on one step shows it on every step. Where Azure's default is already what Haute needs, the step leaves it out, or says to leave it as it is where changing it would break the setup. Each section is one team's work, in numbered steps.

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

The **Terminal** panes run in Bash, with the Azure CLI signed in through `az login`, or in Cloud Shell, which the portal opens from its top bar. In each new shell, choose the subscription and set the names the commands use:

```bash
az account set --subscription "<subscription>"
RG=<resource group>                       # the identities', the environment's and the apps'
REGION=<region>                           # your virtual network's, such as uksouth
VNET_RG=<virtual network resource group>
VNET=<virtual network>
REGISTRY=<registry>                       # its name, without .azurecr.io
SQL_RG=<SQL server resource group>
INSTANCE=<Managed Instance>
```

Section 8's commands also need Azure DevOps' extension and defaults:

```bash
az extension add --name azure-devops
az devops configure --defaults organization=https://dev.azure.com/<organization> project="<project>"
ADO_URL=https://dev.azure.com/<organization>/$(az devops project show --project "<project>" --query id --output tsv)
ADO=499b84ac-1321-427f-aa17-267ca6975798  # Azure DevOps' own ID, for az rest to sign in to it
```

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

The registry is Premium, the only tier that takes a private endpoint, with public network access disabled. It has a private endpoint in a subnet that both the agents and the Container Apps environment reach, and the zone `privatelink.azurecr.io` holds the endpoint's two A records: one for the registry, `<registry>`, and one for its data endpoint, `<registry>.<region>.data`. Without them, neither the agents nor the apps reach the registry.

=== "Browser"

    Open the registry in the Azure portal.

    - **Settings** → **Properties**: **Pricing plan** is **Premium**.
    - **Settings** → **Networking** → **Public access**: **Public network access** is **Disabled**.
    - **Settings** → **Networking** → **Private access**: it has a private endpoint. Without one, choose **Create a private endpoint connection**, and on its **DNS** tab leave **Integrate with private DNS zone** at **Yes**, with the zone `privatelink.azurecr.io`.
    - **The zone `privatelink.azurecr.io`**, under **Private DNS zones**, holds the two A records.
    - **Settings** → **Properties** → **Role assignment permissions mode**: see below.

=== "Terminal"

    ```bash
    az acr show --name $REGISTRY \
      --query "{sku:sku.name, publicNetworkAccess:publicNetworkAccess, roleAssignmentMode:roleAssignmentMode}" --output json
    az acr private-endpoint-connection list --registry-name $REGISTRY \
      --query "[].{endpoint:privateEndpoint.id, state:privateLinkServiceConnectionState.status}" --output table
    az network private-dns record-set a list --resource-group <zone resource group> --zone-name privatelink.azurecr.io \
      --query "[].{name:name, ip:aRecords[0].ipv4Address}" --output table
    ```

    Expect `Premium` and `Disabled`, an endpoint that is `Approved`, and the two records. A registry without a private endpoint gets one in the portal: see the **Browser** pane. `roleAssignmentMode` `LegacyRegistryPermissions` is the portal's **RBAC Registry Permissions**.

**The role assignment permissions mode.** Sections 2 and 8 give the apps **AcrPull** and the pipeline **AcrPush**, which only **RBAC Registry Permissions** honours. Under **RBAC Registry + ABAC Repository Permissions**, leave the mode as it is and give Microsoft's equivalents in their place: **Container Registry Repository Reader** with **Container Registry Repository Catalog Lister** for AcrPull, and **Container Registry Repository Writer** for AcrPush ([Microsoft's ABAC repository permissions](https://learn.microsoft.com/azure/container-registry/container-registry-rbac-abac-repository-permissions)).

### The SQL server

An **Azure SQL Managed Instance** needs a Microsoft Entra ID administrator and a managed identity of its own, which holds the Directory Readers role in Microsoft Entra ID, or the three Microsoft Graph permissions Microsoft gives in its place ([Microsoft's managed identities for Azure SQL](https://learn.microsoft.com/azure/azure-sql/database/authentication-azure-ad-user-assigned-managed-identity)). The identity is system-assigned, as Azure gives an instance when it is made, or user-assigned. **Microsoft Entra-only authentication** can be on ([Signing in on Azure](database/access.md#signing-in-on-azure)). An instance made from the Azure CLI or a template may have no identity, and an instance long in use can still lack the role. Haute reaches the instance at its VNet-local endpoint, never at its public endpoint.

=== "Browser"

    Open the instance in the Azure portal:

    - **Settings** → **Microsoft Entra ID** names a Microsoft Entra ID administrator. Without one, choose **Set admin**, pick a user or group, and save.
    - **Security** → **Identity**: **System assigned managed identity** has **Status** **On**, or the instance has a user-assigned identity as its primary identity. Without either, set **Status** to **On** and save.
    - **The identity holds the Directory Readers role**, unless it holds Microsoft's Graph permissions instead. Where it holds neither, **Settings** → **Microsoft Entra ID** shows a banner asking for the role: a Privileged Role Administrator selects it and chooses **Grant permissions** ([Microsoft's Directory Readers for Azure SQL](https://learn.microsoft.com/azure/azure-sql/database/authentication-aad-directory-readers-role)).
    - **Security** → **Networking**: **Public endpoint (data)** is at **Disable**. Where it is enabled for another of your company's systems, leave it to that system's owners: Haute doesn't use it.

=== "Terminal"

    ```bash
    az sql mi ad-admin list --resource-group $SQL_RG --managed-instance $INSTANCE --query "[].login" --output tsv
    az sql mi show --resource-group $SQL_RG --name $INSTANCE --output json \
      --query "{identity:identity.type, entraOnly:administrators.azureAdOnlyAuthentication, publicEndpoint:publicDataEndpointEnabled}"
    az rest --method get --query "value[].displayName" --output tsv \
      --url "https://graph.microsoft.com/v1.0/servicePrincipals/$(az sql mi show --resource-group $SQL_RG --name $INSTANCE --query identity.principalId --output tsv)/transitiveMemberOf"
    ```

    Expect an administrator, an identity of type `SystemAssigned`, `publicEndpoint` `false`, and **Directory Readers** in the last list. With a user-assigned identity, the type is `UserAssigned`, and the last command takes that identity's principal ID. Without the role, the identity holds Microsoft's Graph permissions instead. Set whatever is missing in the portal: see the **Browser** pane.

Section 4's `CREATE USER ... FROM EXTERNAL PROVIDER` needs both the identity and its directory permissions to find the apps' identities. Without an identity, `CREATE USER` fails with "Server identity is not configured"; with one that lacks Directory Readers, with "Server identity does not have Azure Active Directory Readers permission".

On an **Azure SQL logical server** (Azure SQL Database), open the server in the portal: it has a Microsoft Entra ID administrator, and under **Security** → **Networking** → **Public access**, **Public network access** is set to **Disable**, with its databases reached through private endpoints. Adding a private endpoint leaves public access on ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview#disable-public-access-to-your-logical-server)).

### Azure DevOps and its agents

- **Azure DevOps Services**, not Azure DevOps Server: the production stage is started by hand, which Azure DevOps Server doesn't offer.
- **A project**, with the repository in Azure Repos.
- **An agent pool of self-hosted agents** on your network: Microsoft-hosted agents can't reach the registry or the apps. Each agent needs ([Where the jobs run](../deployment/ci/azure-devops.md#where-the-jobs-run)):
    - Ubuntu or Debian, with Docker, which the agent's user can run without `sudo`;
    - permission to install packages unattended, with `sudo apt-get`;
    - the project's Python version in the agent's tool cache, which the pricing team gives you in section 1 ([Python in the agent's tool cache](../deployment/ci/azure-devops.md#python-in-the-agents-tool-cache));
    - the Azure CLI.

    A shared pool locked down without Docker or `sudo` can't run Haute's jobs: give Haute a pool of its own. The project lists the pools it may use under **Project settings** → **Agent pools**. An organisation's pool may be listed there already. Where it isn't, add it there with **Add pool**.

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

1. **Make three user-assigned managed identities**, one for each app: `id-marine-dev`, `id-marine-staging` and `id-marine`.

    === "Browser"

        In the Azure portal, search for **Managed Identities**, choose **Create**, and fill in the subscription, resource group, region and name. Then **Review + create** and **Create**.

    === "Terminal"

        ```bash
        for NAME in id-marine-dev id-marine-staging id-marine; do
          az identity create --resource-group $RG --name $NAME --location $REGION --output none
        done
        ```

2. **Note each one's client ID.** Section 6 uses it.

    === "Browser"

        It is the **Client ID** on the identity's **Overview** page.

    === "Terminal"

        ```bash
        az identity show --resource-group $RG --name id-marine-dev --query clientId --output tsv
        ```

3. **Give all three AcrPull** on the registry. Under ABAC repository permissions, give their equivalents instead ([The container registry](#the-container-registry)).

    === "Browser"

        Open the registry, **Access control (IAM)** → **Add** → **Add role assignment**. On **Role**, choose **AcrPull**. On **Members**, choose **Managed identity**, then **Select members**. In its panel, set **Managed identity** to **User-assigned managed identity**, pick the three identities, and **Select**. Then **Review + assign**, and **Review + assign** again on the last tab.

    === "Terminal"

        ```bash
        for NAME in id-marine-dev id-marine-staging id-marine; do
          az role assignment create --role AcrPull \
            --assignee-object-id "$(az identity show --resource-group $RG --name $NAME --query principalId --output tsv)" \
            --assignee-principal-type ServicePrincipal \
            --scope "$(az acr show --name $REGISTRY --query id --output tsv)" --output none
        done
        ```

With system-assigned identities instead, skip this section. An app's system-assigned identity exists only once the app is made, in section 5 or 6: give it AcrPull and its database user (section 4, step 3) then. This page's **Terminal** panes are for user-assigned identities.

## 3. The network

The environment's subnet comes first: the rules name it, and the environment's static IP address is taken from it.

1. **Choose the environment's subnet.** To use a Container Apps environment your company already has, use its subnet. The environment must meet section 5, step 1: its network, its accessibility and its type can't be changed once it is made. Otherwise make one, `/27` or more, on a virtual network that reaches the databases and the registry's private endpoint, delegated to `Microsoft.App/environments` ([Microsoft's virtual network requirements](https://learn.microsoft.com/azure/container-apps/custom-virtual-networks)). Neither the network nor the subnet's size can be changed once section 5 makes the environment on it.

    === "Browser"

        Open the virtual network, **Settings** → **Subnets** → **+ Subnet**. Give it a **Name**, and a **Starting address** and a **Size**. Under **Subnet Delegation**, set **Delegate subnet to a service** to `Microsoft.App/environments`. Then **Add**. Leave **Enable private subnet (no default outbound access)** as the portal sets it: Microsoft says private subnets don't apply to a subnet delegated to a service, which manages its own outbound traffic ([Microsoft's default outbound access](https://learn.microsoft.com/azure/virtual-network/ip-services/default-outbound-access)).

    === "Terminal"

        ```bash
        az network vnet subnet create --resource-group $VNET_RG --vnet-name $VNET --name aca-marine \
          --address-prefixes <subnet range> --delegations Microsoft.App/environments --output none
        ```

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

    A firewall between your networks sees the apps' traffic on port 443. A network security group on the environment's own subnet sees it after the environment's internal load balancer, where its edge proxy answers on 31443: allow 443 and 31443 from the agents and those machines, and the Azure Load Balancer's probes, as [Microsoft's inbound rules](https://learn.microsoft.com/azure/container-apps/firewall-integration#inbound) for a workload profiles environment list. Azure's default rules allow the probes.

    A rule on a network security group, such as the one on a Managed Instance's subnet, needs a priority ahead of the rule that denies the traffic:

    === "Browser"

        Open the group, **Settings** → **Inbound security rules** → **+ Add**. Set **Source** to **IP Addresses** with the source's address range, **Destination** to **IP Addresses** with the destination's, **Service** to **Custom**, **Destination port ranges** to the port, **Protocol** to **TCP** and **Action** to **Allow**, with a **Priority**, and give it a **Name**. Then **Add**.

    === "Terminal"

        ```bash
        az network nsg rule create --resource-group <NSG resource group> --nsg-name <NSG> \
          --name allow-apps-to-sql --priority 1100 --direction Inbound --access Allow --protocol Tcp \
          --source-address-prefixes <environment subnet range> --destination-address-prefixes <instance subnet range> \
          --destination-port-ranges 1433 --output none
        ```

    At a Managed Instance's VNet-local endpoint, port 1433 to the instance's whole subnet is all either connection type needs, Redirect as well as Proxy ([Microsoft's connection types](https://learn.microsoft.com/azure/azure-sql/managed-instance/connection-types-overview)). Microsoft recommends the Redirect connection policy for an Azure SQL Database reached through a private endpoint, and gives the port range it needs ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview)).

3. **The environment's outbound traffic**, when it goes through a firewall. Send it to the firewall with a route table on its subnet: a route for `0.0.0.0/0` to the firewall's private IP address, with gateway route propagation off ([Microsoft's outbound traffic control](https://learn.microsoft.com/azure/container-apps/user-defined-routes)).

    === "Browser"

        1. Search for **Route tables** and choose **Create**. Give the subscription, resource group, region and a name, and set **Propagate gateway routes** to **No**. Then **Review + create** and **Create**.
        2. In the route table, **Settings** → **Routes** → **+ Add**: a **Route name**, **Destination type** **IP Addresses**, **Destination IP addresses/CIDR ranges** `0.0.0.0/0`, **Next hop type** **Virtual appliance**, and **Next hop address** the firewall's private IP address, from the firewall's **Overview**. Then **Add**.
        3. **Settings** → **Subnets** → **+ Associate**: the environment's virtual network and subnet.

    === "Terminal"

        ```bash
        az network route-table create --resource-group $RG --name rt-aca-marine --location $REGION \
          --disable-bgp-route-propagation true --output none
        az network route-table route create --resource-group $RG --route-table-name rt-aca-marine \
          --name to-firewall --address-prefix 0.0.0.0/0 --next-hop-type VirtualAppliance \
          --next-hop-ip-address <firewall private IP> --output none
        az network vnet subnet update --resource-group $VNET_RG --vnet-name $VNET --name aca-marine \
          --route-table "$(az network route-table show --resource-group $RG --name rt-aca-marine --query id --output tsv)" \
          --output none
        ```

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

1. **Make a database for each environment** on your company's SQL server ([The SQL server](#the-sql-server)), such as `marine_dev`, `marine_staging` and `marine_prod`. Environments can instead share a database, each in a SQL schema of its own (`HAUTE_STORE_SCHEMA`).

    === "Browser"

        On the server's **Overview** page in the Azure portal, choose **New database** on a Managed Instance, or **Create database** on a logical server.

    === "Terminal"

        On a Managed Instance:

        ```bash
        for NAME in marine_dev marine_staging marine_prod; do
          az sql midb create --resource-group $SQL_RG --managed-instance $INSTANCE --name $NAME --output none
        done
        ```

        On a logical server, make them in the portal: see the **Browser** pane.

2. **Check the way in.** On a Managed Instance there is nothing to do: its VNet-local endpoint's name is in public DNS and resolves to its address inside your network. A private endpoint needs its private DNS zone, as Microsoft describes for a [Managed Instance](https://learn.microsoft.com/azure/azure-sql/managed-instance/private-endpoint-overview) or an [Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview).
3. **Make a user for each app's identity** in its environment's database. Run this as a Microsoft Entra ID administrator of the server, in SQL Server Management Studio or Visual Studio Code's SQL Server extension, on a machine inside your network. The portal's query editor doesn't work here: it connects over the server's public access, which this page leaves off. The user takes the identity's name:

    ```sql
    CREATE USER [id-marine-staging] FROM EXTERNAL PROVIDER;
    GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO [id-marine-staging];
    ```

    The grant is on the whole schema: more than the app needs, and it covers tables added later. The least the app needs is in [What the database's owners set up](database/access.md#what-the-databases-owners-set-up). An environment in a schema of its own takes that schema in place of `dbo`. The app checks every permission as it starts, and names each one it lacks.

4. **Give your team access** through a Microsoft Entra ID group, `CREATE USER [Pricing Analysts] FROM EXTERNAL PROVIDER WITH DEFAULT_SCHEMA = dbo;` in each database ([Signing in on Azure](database/access.md#signing-in-on-azure)). The default schema is where the tables' SQL makes its tables. Without it, SQL Server refuses that SQL from a member of the group, naming a schema after them. An environment in a schema of its own takes that schema in place of `dbo`. The group has:
    - on `dev`, what the apps' users have;
    - on staging and production, read access to their tables, to compare the schema with them;
    - on every database, the right to create and change its tables, when the pricing team runs the tables' SQL in section 9. Otherwise you run it.
5. **Give the pricing team** the server's address and each database's name, with its schema when environments share one. A Managed Instance's address is `tcp:<host>,1433`, such as `tcp:<instance>.<dns-zone>.database.windows.net,1433`.

    === "Browser"

        The **Host** is on the instance's **Overview**.

    === "Terminal"

        ```bash
        echo "tcp:$(az sql mi show --resource-group $SQL_RG --name $INSTANCE --query fullyQualifiedDomainName --output tsv),1433"
        ```

## 5. The Container Apps environment

The environment is internal, on section 3's subnet, so its apps have no public address. Its logs go to Azure Monitor, which step 2 sends to your Log Analytics workspace: Microsoft calls the other destination, **Azure Log Analytics**, a legacy one ([Microsoft's announcement](https://aka.ms/aca/azure-log-analytics-announcement)). It has the workload profiles type, which a route to a firewall needs. In the browser, the portal makes an environment only along with an app, so the **Browser** pane makes it with the first app, `marine-dev`.

When the apps go in an environment your company already has (section 3, step 1), check it instead, then skip steps 1 and 2, and make all three apps in section 6. Come back for steps 3 and 4 where its domain has no DNS zone yet, with the first of those apps in place of `marine-dev`.

=== "Browser"

    Its **Overview** shows **Environment type** **Workload profiles**, and its **Settings** → **Networking** shows **Virtual IP** **Internal**.

=== "Terminal"

    ```bash
    az containerapp env show --resource-group <its resource group> --name <environment> \
      --query "{workloadProfiles:properties.workloadProfiles[].name, internal:properties.vnetConfiguration.internal}" --output json
    ```

    Expect a workload profile, such as `Consumption`, and `internal` `true`.

1. **Make the environment.**

    === "Browser"

        In the Azure portal, search for **Container Apps**, choose **Create** → **Container App**, and fill in its **Basics** as section 6, step 1, describes for `marine-dev`, with **Region** your virtual network's. Then, under **Container Apps environment**, choose **Create new environment**: the portal picks an existing environment until you do. The environment is made in the app's subscription, resource group and region. Fill in:

        - **Basics:** its **Environment name**.
        - **Monitoring:** leave **Logs Destination** at **Azure Monitor**.
        - **Networking:** **Use your own virtual network** **Yes**, then the **Virtual network** and the **Subnet** from section 3, step 1. Set **Virtual IP** to **Internal**.

        Leave its **Workload profiles** tab as it is. Choose **Create**, which takes you back to the app. Fill in the app's **Container** and **Ingress** tabs as section 6, step 1, describes, then **Review + create** and **Create**. The environment is made with the app.

    === "Terminal"

        ```bash
        az containerapp env create --resource-group $RG --name cae-marine --location $REGION \
          --infrastructure-subnet-resource-id "$(az network vnet subnet show --resource-group $VNET_RG --vnet-name $VNET --name aca-marine --query id --output tsv)" \
          --internal-only true --logs-destination azure-monitor --output none
        ```

        This makes the environment alone: section 6 makes all three apps.

2. **Send its logs to your Log Analytics workspace**, with a diagnostic setting for all its logs ([Microsoft's log options](https://learn.microsoft.com/azure/container-apps/log-options)). When the app gives an underwriter an incident id, the details of that incident are only in the app's log there.

    === "Browser"

        Open the environment: `marine-dev`'s **Overview** links it, under **Container Apps Environment**. **Monitoring** → **Diagnostic settings** → **+ Add diagnostic setting**, refreshing the page if it isn't there yet. Give a **Diagnostic setting name**, tick **allLogs** under **Category groups**, and tick **Send to Log Analytics workspace**, choosing your workspace: the portal may offer another first. Then **Save**.

    === "Terminal"

        ```bash
        az monitor diagnostic-settings create --name to-log-analytics \
          --resource "$(az containerapp env show --resource-group $RG --name cae-marine --query id --output tsv)" \
          --workspace "$(az monitor log-analytics workspace show --resource-group <workspace resource group> --workspace-name <workspace> --query id --output tsv)" \
          --logs '[{"categoryGroup": "allLogs", "enabled": true}]' --output none
        ```

3. **Note its static IP address and its default domain**, such as `purplesea-1a2b3c4d.uksouth.azurecontainerapps.io`.

    === "Browser"

        The environment's **Overview** shows its **Static IP**. Its default domain is `marine-dev`'s **Application Url**, on the app's **Overview**, without `https://marine-dev.`: for `https://marine-dev.purplesea-1a2b3c4d.uksouth.azurecontainerapps.io`, it is `purplesea-1a2b3c4d.uksouth.azurecontainerapps.io`.

    === "Terminal"

        ```bash
        STATIC_IP=$(az containerapp env show --resource-group $RG --name cae-marine --query properties.staticIp --output tsv)
        DOMAIN=$(az containerapp env show --resource-group $RG --name cae-marine --query properties.defaultDomain --output tsv)
        echo "$STATIC_IP $DOMAIN"
        ```

4. **Give its domain a private DNS zone**, named the default domain, with two A records, `*` and `@`, to the static IP address, linked to each virtual network the agents and underwriters' and your team's machines resolve names from. They must resolve it. Where your company's DNS is held centrally, add the zone and its records there instead.

    === "Browser"

        1. Search for **Private DNS zones** and choose **Create**. Give the subscription and resource group, and as its **Name** the environment's default domain. Then **Review + create** and **Create**.
        2. In the zone, **DNS Management** → **Recordsets** → **+ Add**: **Name** `*`, **Type** **A**, and **IP address** the environment's static IP address. Then **Add**.
        3. Add a second A record the same way, with **Name** `@`.
        4. **DNS Management** → **Virtual Network Links** → **+ Add**: a **Link name** and the **Virtual Network**. Then **Create**. Add a link for each virtual network.

    === "Terminal"

        With `STATIC_IP` and `DOMAIN` from step 3:

        ```bash
        az network private-dns zone create --resource-group $RG --name "$DOMAIN" --output none
        az network private-dns record-set a add-record --resource-group $RG --zone-name "$DOMAIN" \
          --record-set-name '*' --ipv4-address "$STATIC_IP" --output none
        az network private-dns record-set a add-record --resource-group $RG --zone-name "$DOMAIN" \
          --record-set-name '@' --ipv4-address "$STATIC_IP" --output none
        az network private-dns link vnet create --resource-group $RG --zone-name "$DOMAIN" --name link-$VNET \
          --virtual-network "$(az network vnet show --resource-group $VNET_RG --name $VNET --query id --output tsv)" \
          --registration-enabled false --output none
        ```

        Add a link for each virtual network.

## 6. The apps

Each app starts on Microsoft's sample image, `mcr.microsoft.com/dotnet/samples:aspnetapp`, which serves on port 8080 like Haute's app: the first rollout replaces it. Its ingress takes traffic from your virtual network, never the internet, since the environment is internal: the CI jobs reach the app's address, and each release's own address under the environment's domain. It serves on `8080`, the `port` in `[deploy.container]` as `haute init` writes it, over HTTPS alone: sign-in needs HTTPS. It has the app's variables:

| Variable | `marine-dev` | `marine-staging` | `marine` |
|---|---|---|---|
| `HAUTE_ENVIRONMENT` | `dev` | `staging` | `prod` |
| `HAUTE_STORE_SERVER` | The server's address, from section 4 | The same | The same |
| `HAUTE_STORE_DATABASE` | `dev`'s database | Staging's database | Production's database |
| `QUOTES_IDENTITY_CLIENT_ID` | `id-marine-dev`'s client ID | `id-marine-staging`'s client ID | `id-marine`'s client ID |
| `HAUTE_STORE_SCHEMA` | Only when environments share a database: `dev`'s schema | Staging's schema | Production's schema |

The client ID's variable is the one the pricing team names in `client_id_env` (section 9): agree the name with them. A workbench with Imports also needs each Import's connection variables ([An Import's connections](database/quote-store.md#an-imports-connections)). Give each app the CPU and memory the pricing calculation's models need, as the pricing team asks.

1. **Make the Container Apps.** In the browser, section 5 made `marine-dev` with the environment, so make the other two, `marine-staging` and `marine`. In the terminal, or in an environment your company already had, make all three.

    === "Browser"

        In the Azure portal, search for **Container Apps**, choose **Create** → **Container App**, and fill in only these. Leave everything else as it is.

        - **Basics:** the subscription, the resource group and the app's name. Leave **Deployment source** at **Container image**. Set **Region** to the environment's, and **Container Apps environment** to the one from section 5.
        - **Container:** make sure **Use quickstart image** is unticked, and give the container a **Name**, such as the app's. Set **Image source** to **Docker Hub or other registries**, **Image type** to **Public**, **Registry login server** to `mcr.microsoft.com`, and **Image and tag** to `dotnet/samples:aspnetapp`. Set **CPU and memory**. Under **Environment variables**, add the app's variables from the table above ([Where the database is](database/quote-store.md#where-the-database-is)).
        - **Ingress:** tick **Ingress**, and set **Ingress traffic** to **Limited to VNet**. **Limited to Container Apps Environment** would shut the CI jobs out. Set **Target port** to `8080`. Leave **Insecure connections** unticked.

        Then **Review + create** and **Create**.

    === "Terminal"

        For `marine-staging`, and the same for `marine-dev` and `marine` with their own names, identities and variables:

        ```bash
        IDENTITY=$(az identity show --resource-group $RG --name id-marine-staging --query id --output tsv)
        az containerapp create --resource-group $RG --name marine-staging --environment cae-marine \
          --image mcr.microsoft.com/dotnet/samples:aspnetapp --target-port 8080 --ingress external \
          --cpu 0.5 --memory 1Gi --max-replicas 1 \
          --user-assigned "$IDENTITY" --registry-server $REGISTRY.azurecr.io --registry-identity "$IDENTITY" \
          --env-vars HAUTE_ENVIRONMENT=staging HAUTE_STORE_SERVER="tcp:<host>,1433" HAUTE_STORE_DATABASE=marine_staging \
            QUOTES_IDENTITY_CLIENT_ID="$(az identity show --resource-group $RG --name id-marine-staging --query clientId --output tsv)" \
          --output none
        ```

        `--ingress external` in an internal environment takes traffic from your virtual network alone. The command also gives the app its identity, its registry and its replicas.

2. **Give each app its identity** from section 2.

    === "Browser"

        In the app, **Security** → **Identity** → **User assigned** → **+ Add**, pick its identity, and **Add**.

    === "Terminal"

        Step 1's command did this.

3. **Set each app to pull from the registry as its identity, and to run at most one replica.**

    - **The registry:** without it, a new release never starts.
    - **One replica at most:** Azure's default is up to ten. The app keeps who is editing each quote in its own memory, so a second replica would let two underwriters edit the same quote at once. An app may scale to zero, Azure's default minimum: its first request then waits while a replica starts. To keep one running, add `--min-replicas 1`.
    - **Leave the revision mode at Single,** Azure's default, which doesn't limit replicas.

    === "Browser"

        The portal sets an app's registry only along with an image already in it, and the registry holds none until the first release. So open **Cloud Shell** from the portal's top bar. The first time, choose **Bash**, then **No storage account required** and your subscription, and **Apply**. Cloud Shell can start on another subscription, so choose yours first. Then run this for each app, with its own name and its identity's. The last command sets the replicas, which saves a trip to each app's **Scale** page:

        ```bash
        az account set --subscription "<subscription>"
        az containerapp registry set --name marine-staging --resource-group <resource group> \
          --server <registry>.azurecr.io \
          --identity $(az identity show --name id-marine-staging --resource-group <resource group> --query id --output tsv)
        az containerapp update --name marine-staging --resource-group <resource group> --max-replicas 1
        ```

    === "Terminal"

        Step 1's command did this.

4. **Note each app's address**, for section 7.

    === "Browser"

        It is the **Application Url** on the app's **Overview** page.

    === "Terminal"

        ```bash
        echo "https://$(az containerapp show --resource-group $RG --name marine-staging --query properties.configuration.ingress.fqdn --output tsv)"
        ```

With system-assigned identities, in step 2 choose **System assigned**, set **Status** to **On**, **Save** and **Yes**, then give the identity AcrPull and its database user (section 4, step 3). In step 3, give `--identity system`, and leave out `QUOTES_IDENTITY_CLIENT_ID` in step 1.

## 7. Underwriters' sign-in

Two app registrations in Microsoft Entra ID sign underwriters and your team in: one for `marine-staging` and `marine`, and one for `marine-dev` alone. The dev app has its own because the dev stage's identity, which a run from any branch uses, can read the dev app's settings, its copy of its registration's client secret among them. With one registration for all three apps, a branch could sign in to production as the registration itself. Each registration has a web redirect URI for each of its apps, `https://<app's address>/.auth/login/aad/callback`, issues ID tokens, and gives version 2 access tokens: a token CI asks for then names the registration's client ID as its audience, which its apps accept. Do each step for both registrations.

1. **Make the registrations**, such as `marine-sign-in` and `marine-dev-sign-in`, for your organisation's accounts alone.

    === "Browser"

        In the Microsoft Entra admin center, **App registrations** → **New registration**. Give it its name, and leave its supported account types as they are. Under **Redirect URI**, choose **Web** and enter its first app's: `marine-staging`'s for `marine-sign-in`, and `marine-dev`'s for `marine-dev-sign-in`. Then **Register**.

    === "Terminal"

        ```bash
        uris() {  # the sign-in redirect URI of each app named
          for APP in "$@"; do
            echo "https://$(az containerapp show --resource-group $RG --name $APP --query properties.configuration.ingress.fqdn --output tsv)/.auth/login/aad/callback"
          done
        }
        SIGN_IN_APP=$(az ad app create --display-name marine-sign-in --sign-in-audience AzureADMyOrg \
          --web-redirect-uris $(uris marine-staging marine) --enable-id-token-issuance true \
          --requested-access-token-version 2 --query appId --output tsv)
        DEV_SIGN_IN_APP=$(az ad app create --display-name marine-dev-sign-in --sign-in-audience AzureADMyOrg \
          --web-redirect-uris $(uris marine-dev) --enable-id-token-issuance true \
          --requested-access-token-version 2 --query appId --output tsv)
        az ad sp create --id $SIGN_IN_APP --output none
        az ad sp create --id $DEV_SIGN_IN_APP --output none
        ```

        This also does steps 2 and 3. The last two commands make each registration's application in **Enterprise apps**, which the portal makes along with the registration. `SIGN_IN_APP` and `DEV_SIGN_IN_APP` are the registrations' client IDs: the later steps use them.

2. **Finish their sign-in settings.**

    === "Browser"

        In each registration, **Authentication**:

        - on `marine-sign-in`, **Add Redirect URI** → **Web** for `marine`, the same way, so each app has one;
        - tick **ID tokens (used for implicit and hybrid flows)**, on the **Settings** tab where the page has tabs, and save.

    === "Terminal"

        Step 1's commands did this.

3. **Give them version 2 access tokens.**

    === "Browser"

        In each registration, **Manifest**: in `api`, set `"requestedAccessTokenVersion": 2`, and save.

    === "Terminal"

        Step 1's commands did this.

4. **Give each a client secret.** Note when they expire: an app stops signing anyone in when its registration's secret expires ([What your IT team looks after](targets/azure-container-apps.md#what-your-it-team-looks-after)).

    === "Browser"

        **Certificates & secrets** → **New client secret**: choose when it expires, and **Add**. Copy its **Value** now: it is shown only once.

    === "Terminal"

        ```bash
        SECRET=$(az ad app credential reset --id $SIGN_IN_APP --display-name container-apps-sign-in --years 1 \
          --append --query password --output tsv)
        DEV_SECRET=$(az ad app credential reset --id $DEV_SIGN_IN_APP --display-name container-apps-sign-in --years 1 \
          --append --query password --output tsv)
        for APP_ID in $SIGN_IN_APP $DEV_SIGN_IN_APP; do
          az ad app credential list --id $APP_ID --query "[].{name:displayName, expires:endDateTime}" --output table
        done
        ```

        The secrets stay in the shell variables, for step 5: nothing prints them.

5. **Turn on sign-in on each app**, with its registration's client ID and secret, and the issuer `https://login.microsoftonline.com/<tenant ID>/v2.0`. Unsigned-in visitors are sent to sign in. Each app then accepts only tokens that its registration obtained itself, which is how underwriters sign in. CI asks for its token as its own identity, which section 8, step 5, adds to each app.

    === "Browser"

        In the Azure portal, open the app, **Security** → **Authentication** → **Add identity provider**, and choose **Microsoft** as the **Identity provider**. Leave **Tenant type** at **Workforce**. Under **App registration type**, choose **Provide the details of an existing app registration**, and fill in:

        - **Application (client) ID**: its registration's, from the registration's **Overview**: `marine-dev-sign-in`'s for `marine-dev`, and `marine-sign-in`'s for the other two;
        - **Client secret (recommended)**: that registration's value from step 4;
        - **Issuer URL**: replace what the portal fills in with `https://login.microsoftonline.com/<tenant ID>/v2.0`, with the **Directory (tenant) ID** from the registration's **Overview**.

        Leave **Allowed token audiences** empty: the client ID is always allowed. Leave **Additional checks** as they are, with **Client application requirement** at **Allow requests only from this application itself**. Under **Container App authentication settings**, leave **Restrict access** at **Require authentication** and **Unauthenticated requests** at **HTTP 302 Found redirect**. Then **Add**.

        To change these later, the provider's **Edit** on the same page opens them again.

    === "Terminal"

        ```bash
        sign_in() {  # the app, its registration's client ID, and that registration's secret
          az containerapp auth microsoft update --resource-group $RG --name $1 --client-id $2 --client-secret "$3" \
            --issuer "https://login.microsoftonline.com/$(az account show --query tenantId --output tsv)/v2.0" \
            --yes --output none
          az containerapp auth update --resource-group $RG --name $1 --enabled true \
            --unauthenticated-client-action RedirectToLoginPage --redirect-provider azureactivedirectory --output none
          az containerapp auth update --resource-group $RG --name $1 --output none \
            --set "identityProviders.azureActiveDirectory.validation.defaultAuthorizationPolicy.allowedApplications=[$2]"
        }
        sign_in marine-dev $DEV_SIGN_IN_APP "$DEV_SECRET"
        sign_in marine-staging $SIGN_IN_APP "$SECRET"
        sign_in marine $SIGN_IN_APP "$SECRET"
        unset SECRET DEV_SECRET
        ```

        The function's last command does what the portal's **Client application requirement** does by default. Without it, the app accepts tokens from any application.

6. **Decide who may sign in.** Without this step, anyone in your Microsoft Entra ID tenant can sign in. To admit only some people, each registration's application requires assignment, the underwriters and your team are assigned to the applications of the apps they use, and an administrator grants consent for everyone, as at least a Cloud Application Administrator. With assignment required, nobody can consent for themselves, and they are asked for an administrator's approval instead of signing in ([Microsoft's admin consent](https://learn.microsoft.com/entra/identity/enterprise-apps/grant-admin-consent)). Assigning a group, rather than users one by one, needs Microsoft Entra ID P1 or P2.

    === "Browser"

        For each registration:

        1. In the Microsoft Entra admin center, **Enterprise apps** → **All applications** → the registration's application → **Properties**. Set **Assignment required?** to **Yes**, and save.
        2. **Users and groups** → **Add user/group**: pick the users or groups who use its apps, and **Assign**.
        3. **App registrations** → the registration → **API permissions** → **Grant admin consent for** your organisation, and **Yes**.

    === "Terminal"

        ```bash
        for APP_ID in $SIGN_IN_APP $DEV_SIGN_IN_APP; do
          az ad sp update --id "$(az ad sp show --id $APP_ID --query id --output tsv)" --set appRoleAssignmentRequired=true
          az ad app permission add --id $APP_ID --api 00000003-0000-0000-c000-000000000000 \
            --api-permissions e1fe6dd8-ba31-4d61-89e7-88639da4683d=Scope
          az ad app permission admin-consent --id $APP_ID
        done
        ```

        The permission is Microsoft Graph's **User.Read**, which the portal gives every registration it makes, and which the consent then grants. Then assign each person, or each group with P1 or P2, to the registration of the apps they use, `$SIGN_IN_APP` or `$DEV_SIGN_IN_APP`:

        ```bash
        SP=$(az ad sp show --id $SIGN_IN_APP --query id --output tsv)
        PRINCIPAL=$(az ad user show --id <sign-in name> --query id --output tsv)
        # or, for a group: PRINCIPAL=$(az ad group show --group "<group>" --query id --output tsv)
        az rest --method post --url "https://graph.microsoft.com/v1.0/servicePrincipals/$SP/appRoleAssignedTo" \
          --body "{\"principalId\": \"$PRINCIPAL\", \"resourceId\": \"$SP\", \"appRoleId\": \"00000000-0000-0000-0000-000000000000\"}"
        ```

    CI's identities then need access too (section 8, step 5).
7. **Decide who may change quotes.** When the pricing team named an app role in section 1, make it on both registrations, with the same value, and assign it to the underwriters who quote ([Setting up the app role](targets/azure-container-apps.md#setting-up-the-app-role)). Without one, everyone the apps sign in can change quotes.

CI signs in through these registrations too, to check each rollout and to compare staging with production. Section 8, step 5, lets it.

## 8. Azure DevOps

1. **Make the two service connections.** `haute-azure` rolls out staging and production, and `haute-azure-dev` the dev app alone. Each signs in to Azure as an identity of its own, through workload identity federation, with no secret to keep ([Signing in to Azure](../deployment/ci/azure-devops.md#signing-in-to-azure)). Neither is granted to all pipelines: step 8 lets this pipeline alone use them.

    === "Browser"

        In Azure DevOps, **Project settings** → **Service connections** → **New service connection** → **Azure Resource Manager** → **Next**, then:

        - **App registration (automatic)**, with the credential **Workload identity federation**;
        - **Scope level** **Subscription**, and the subscription the registry and the apps are in;
        - **Resource group**: the apps' resource group, as the form recommends. Azure DevOps makes the connection's identity a Contributor on it, which step 2 removes. With **All resource groups**, it makes it a Contributor on the whole subscription;
        - **Service Connection Name** `haute-azure`, and the second time `haute-azure-dev`;
        - **Grant access permission to all pipelines** left unticked.

        Then **Save**. Azure DevOps makes each connection's identity, an app registration it names after the organisation, the project and the connection's ID. The automatic option needs you to be an Owner of the subscription. Without that, an Owner makes the connections, or you make them with Microsoft's manual option ([Microsoft's manual workload identity federation](https://learn.microsoft.com/azure/devops/pipelines/release/configure-workload-identity)), as the **Terminal** pane does, which gives the identity no role: then skip step 2.

    === "Terminal"

        The terminal makes the connections the manual way: an app registration of your own for each, which trusts its connection through a federated credential. It has no role until step 3, so skip step 2.

        ```bash
        for NAME in haute-azure haute-azure-dev; do
          APP_ID=$(az ad app create --display-name $NAME --query appId --output tsv)
          az ad sp create --id $APP_ID --output none
          cat > $NAME.json <<EOF
        {
          "name": "$NAME",
          "type": "AzureRM",
          "url": "https://management.azure.com/",
          "authorization": {
            "scheme": "WorkloadIdentityFederation",
            "parameters": {"tenantid": "$(az account show --query tenantId --output tsv)", "serviceprincipalid": "$APP_ID"}
          },
          "data": {
            "environment": "AzureCloud",
            "scopeLevel": "Subscription",
            "subscriptionId": "$(az account show --query id --output tsv)",
            "subscriptionName": "$(az account show --query name --output tsv)",
            "creationMode": "Manual"
          },
          "serviceEndpointProjectReferences": [
            {"name": "$NAME", "projectReference": {"id": "$(az devops project show --project "<project>" --query id --output tsv)", "name": "<project>"}}
          ]
        }
        EOF
          ENDPOINT_ID=$(az devops service-endpoint create --service-endpoint-configuration $NAME.json --query id --output tsv)
          ISSUER=$(az devops service-endpoint show --id $ENDPOINT_ID --query authorization.parameters.workloadIdentityFederationIssuer --output tsv)
          SUBJECT=$(az devops service-endpoint show --id $ENDPOINT_ID --query authorization.parameters.workloadIdentityFederationSubject --output tsv)
          az ad app federated-credential create --id $APP_ID --output none \
            --parameters "{\"name\": \"$NAME\", \"issuer\": \"$ISSUER\", \"subject\": \"$SUBJECT\", \"audiences\": [\"api://AzureADTokenExchange\"]}"
        done
        ```

2. **Replace their Contributor role.** Azure DevOps' automatic option makes each connection's identity a Contributor on the resource group step 1 chose. That is far more than Haute needs, and on `haute-azure-dev`, which any branch's run uses, it would reach production.

    === "Browser"

        On each connection's page in Azure DevOps, **Manage service connection roles** opens the **Access control (IAM)** of the resource group, or of the subscription with **All resource groups**. On its **Role assignments** tab, remove the Contributor assignment of the connection's identity. Its name is its app registration's, which **Manage App registration**, on the connection's page, opens.

    === "Terminal"

        Nothing to remove: the identities step 1 made have no role.

3. **Give each identity its roles.**

    | Role | On | `haute-azure` | `haute-azure-dev` |
    |---|---|---|---|
    | **AcrPush**, or its equivalent under ABAC repository permissions | The registry | ✓ | ✓ |
    | **Reader** | The registry | ✓ | ✓ |
    | **Container Apps Contributor** | `marine-staging` and `marine` | ✓ | |
    | **Container Apps Contributor** | `marine-dev` | | ✓ |

    === "Browser"

        On each resource, **Access control (IAM)** → **Add** → **Add role assignment**: choose the role, then on **Members** choose **User, group, or service principal**, **Select members**, and pick the connection's identity. Then **Review + assign**.

    === "Terminal"

        ```bash
        CI_APP=$(az devops service-endpoint list --query "[?name=='haute-azure'].authorization.parameters.serviceprincipalid" --output tsv)
        ACR_ID=$(az acr show --name $REGISTRY --query id --output tsv)
        az role assignment create --assignee $CI_APP --role AcrPush --scope $ACR_ID --output none
        az role assignment create --assignee $CI_APP --role Reader --scope $ACR_ID --output none
        for APP in marine-staging marine; do
          az role assignment create --assignee $CI_APP --role "Container Apps Contributor" --output none \
            --scope "$(az containerapp show --resource-group $RG --name $APP --query id --output tsv)"
        done
        ```

        Then the same for `haute-azure-dev`, with `marine-dev` alone in the loop.

4. **Allow only `main` to use `haute-azure`**, with a Branch control check that allows `refs/heads/main` alone. The dev stage runs on any branch, whose pipeline file whoever pushes the branch can change, so it uses `haute-azure-dev` instead.

    === "Browser"

        In Azure DevOps, open the connection, and on its **Approvals and checks** tab choose **+** → **Branch control** → **Next**. Replace the `*` in **Allowed branches** with `refs/heads/main`, and **Create**.

    === "Terminal"

        ```bash
        cat > branch-control.json <<EOF
        {
          "type": {"id": "fe1de3ee-a436-41b4-bb20-f6eb4cb879a7", "name": "Task Check"},
          "settings": {
            "displayName": "Branch control",
            "definitionRef": {"id": "86b05a0c-73e6-4f7d-b3cf-e38f3b39a75b", "name": "evaluatebranchProtection", "version": "0.0.1"},
            "inputs": {"allowedBranches": "refs/heads/main", "ensureProtectionOfBranch": "false"}
          },
          "resource": {"type": "endpoint", "id": "$(az devops service-endpoint list --query "[?name=='haute-azure'].id" --output tsv)"},
          "timeout": 1440
        }
        EOF
        az rest --method post --resource $ADO --body @branch-control.json \
          --url "$ADO_URL/_apis/pipelines/checks/configurations?api-version=7.1-preview.1" --output none
        ```

5. **Let each identity sign in to its apps.** Each app accepts tokens from its own registration alone until its connection's identity is added: `haute-azure`'s to `marine-staging` and `marine`, and `haute-azure-dev`'s to `marine-dev`. Where section 7, step 6, required assignment, each identity also needs an app role for applications on its apps' registration, such as `Quotes.Check`, given with an administrator's consent, as at least a Cloud Application Administrator: without it, CI gets no token. The role only lets CI sign in: CI prices and reads quotes, and never changes one. Neither identity is given anything on the other's registration, so a branch's run can't sign in to staging or production.

    === "Browser"

        In the Azure portal, open each app, **Security** → **Authentication**, and the Microsoft provider's **Edit**. Set **Client application requirement** to **Allow requests from specific client applications**, and choose the pencil beside **Allowed client applications**. Keep its registration's own client ID, which section 7, step 5, left there, and add its connection identity's **Application (client) ID**, from the **Overview** of that identity's app registration, which **Manage App registration**, on the connection's page, opens. Then **OK**, and **Save**.

        Where section 7, step 6, required assignment, for each registration:

        1. **Make a role for CI.** In the Microsoft Entra admin center, **App registrations** → the sign-in registration → **App roles** → **Create app role**. Set **Allowed member types** to **Applications**, and give it a **Display name**, a **Value**, such as `Quotes.Check`, and a **Description**. Leave **Do you want to enable this app role?** ticked, and **Apply**.
        2. **Give it to its connection's identity**: `haute-azure`'s for `marine-sign-in`, and `haute-azure-dev`'s for `marine-dev-sign-in`. Open the connection's own app registration → **API permissions** → **Add a permission** → **APIs my organization uses**, search for the sign-in registration's name, and pick it: **My APIs** may not list it. Under **Application permissions**, tick the role, and **Add permissions**.
        3. **Grant admin consent for** your tenant, on the same page, and **Yes**.

    === "Terminal"

        ```bash
        SIGN_IN_APP=$(az ad app list --display-name marine-sign-in --query "[0].appId" --output tsv)
        DEV_SIGN_IN_APP=$(az ad app list --display-name marine-dev-sign-in --query "[0].appId" --output tsv)
        ci_app() {  # the client ID of a service connection's identity
          az devops service-endpoint list --query "[?name=='$1'].authorization.parameters.serviceprincipalid" --output tsv
        }
        allow() {  # the app, its registration's client ID, and its connection's name
          az containerapp auth update --resource-group $RG --name $1 --output none \
            --set "identityProviders.azureActiveDirectory.validation.defaultAuthorizationPolicy.allowedApplications=[$2,$(ci_app $3)]"
        }
        allow marine-staging $SIGN_IN_APP haute-azure
        allow marine $SIGN_IN_APP haute-azure
        allow marine-dev $DEV_SIGN_IN_APP haute-azure-dev
        ```

        Each list replaces the one section 7, step 5, set. Where section 7, step 6, required assignment:

        ```bash
        check_role() {  # a registration's client ID, and the connection whose identity it lets in
          az ad app update --id $1 --app-roles '[{"allowedMemberTypes": ["Application"], "displayName": "Quote checks", "value": "Quotes.Check", "description": "Lets CI sign in to check the apps", "isEnabled": true}]'
          ROLE_ID=$(az ad app show --id $1 --query "appRoles[?value=='Quotes.Check'].id" --output tsv)
          az ad app permission add --id "$(ci_app $2)" --api $1 --api-permissions $ROLE_ID=Role
          az ad app permission admin-consent --id "$(ci_app $2)"
        }
        check_role $SIGN_IN_APP haute-azure
        check_role $DEV_SIGN_IN_APP haute-azure-dev
        ```

        `--app-roles` replaces a registration's roles, and refuses to drop one that is still enabled. Where a registration already has a role, such as section 7, step 7's, make this one in the portal: see the **Browser** pane.

6. **Make three Azure DevOps environments**, `dev`, `staging` and `production`, each with an Exclusive Lock check, so one rollout of it runs at a time. Add an **Approvals** check on `production` if someone other than whoever starts the stage must approve it. Make `staging` and `production` before the first run on `main`: a run that a push starts can't make them.

    === "Browser"

        **Pipelines** → **Environments** → **New environment** (**Create environment** in a project with none). Give the **Name**, leave **Resource** at **None**, and **Create**. Then on each one's **Approvals and checks** tab, choose **+** → **Exclusive Lock** → **Next** → **Create**.

    === "Terminal"

        ```bash
        for NAME in dev staging production; do
          ENV_ID=$(az rest --method post --resource $ADO --body "{\"name\": \"$NAME\"}" \
            --url "$ADO_URL/_apis/distributedtask/environments?api-version=7.1-preview.1" --query id --output tsv)
          az rest --method post --resource $ADO --output none \
            --url "$ADO_URL/_apis/pipelines/checks/configurations?api-version=7.1-preview.1" \
            --body "{\"type\": {\"id\": \"2ef31ad6-baa0-403a-8b45-2cbc9b4e5563\", \"name\": \"ExclusiveLock\"}, \"resource\": {\"type\": \"environment\", \"id\": \"$ENV_ID\"}, \"timeout\": 43200}"
        done
        ```

7. **Make the pipeline**, unless the editor's Push made it: on Azure Repos it may have, with the build validation policy below. Look under **Pipelines** first. Its first run is the first release, in section 10, so save it without running it. Then make pull requests run it: without that, they aren't checked.

    === "Browser"

        1. **Pipelines** → **New pipeline** (**Create Pipeline** in a project with none) → **Azure Repos Git** → the repository. Azure DevOps finds `azure-pipelines.yml` and shows it for review. Where it asks instead, choose **Existing Azure Pipelines YAML file**, and `/azure-pipelines.yml` on `main`. Then, from **Run**'s menu, **Save**.
        2. **Repos** → **Branches** → `main`'s **More options**, at the end of its row → **Branch policies** → **+** beside **Build validation**. The pipeline is already the **Build pipeline**: leave the rest, and **Save**.

    === "Terminal"

        ```bash
        PIPELINE_ID=$(az pipelines create --name <pipeline> --repository <repository> --repository-type tfsgit \
          --branch main --yml-path /azure-pipelines.yml --skip-first-run true --query id --output tsv)
        az repos policy build create --repository-id "$(az repos show --repository <repository> --query id --output tsv)" \
          --branch main --build-definition-id $PIPELINE_ID --display-name <pipeline> \
          --blocking true --enabled true --queue-on-source-update-only true --manual-queue-only false \
          --valid-duration 720 --output none
        ```

        Where the editor's Push made the pipeline, take its ID in place of the first command, for step 8, and make the policy only if `main` has none:

        ```bash
        PIPELINE_ID=$(az pipelines show --name <pipeline> --query id --output tsv)
        ```

    **When the pipeline takes a model or an optimiser result from MLflow on Databricks** (section 1), open it with **Edit** → **Variables** → **New variable**, and add `DATABRICKS_MLFLOW_HOST` and `DATABRICKS_MLFLOW_TOKEN`, with **Keep this value secret** ticked on each. Then save.
8. **Let the pipeline use** both service connections, the three environments and the agent pool. Otherwise the first run waits for someone to permit each one.

    === "Browser"

        On each connection and environment, **⋮** → **Security**; on the agent pool, **Project settings** → **Agent pools** → the pool → its **Security** tab. Under **Pipeline permissions**, **+** and the pipeline.

    === "Terminal"

        With `PIPELINE_ID` from step 7:

        ```bash
        RESOURCES="queue/$(az pipelines queue list --queue-name <agent pool> --query '[0].id' --output tsv)"
        for NAME in haute-azure haute-azure-dev; do
          RESOURCES="$RESOURCES endpoint/$(az devops service-endpoint list --query "[?name=='$NAME'].id" --output tsv)"
        done
        for NAME in dev staging production; do
          RESOURCES="$RESOURCES environment/$(az rest --method get --resource $ADO --url "$ADO_URL/_apis/distributedtask/environments?name=$NAME&api-version=7.1-preview.1" --query 'value[0].id' --output tsv)"
        done
        for RESOURCE in $RESOURCES; do
          az rest --method patch --resource $ADO --output none \
            --url "$ADO_URL/_apis/pipelines/pipelinePermissions/$RESOURCE?api-version=7.1-preview.1" \
            --body "{\"pipelines\": [{\"id\": $PIPELINE_ID, \"authorized\": true}]}"
        done
        ```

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

4. **Try the app on your machine.** `haute app serve` opens it on `dev`'s database, signed in as you: it opens your browser for you to sign in to the database ([Trying the app on your machine](index.md#trying-the-app-on-your-machine)).

## 10. The first release

1. **Merge the settings to `main`** through a pull request. The pull request's run validates them. The merge's run builds the image, pushes it, rolls the staging app out to it and checks it. Its impact report says there is nothing to compare yet, since production has no release.
2. **Check staging.** Open the staging app's address and sign in as an underwriter would.
3. **Start the production stage** from the run's page: **Run stage** on its **Staging → Production** stage, then **Run** ([Releasing](ci/azure-devops.md#releasing)).
4. **Check production.** Open the production app's address and sign in.
5. **Try a branch on the dev app.** Choose **Run pipeline**, pick the branch and tick **Deploy this branch to the dev app**, then **Next: Resources** and **Run** ([Trying a branch on the dev app](releasing.md#trying-a-branch-on-the-dev-app)). The branch must hold `haute.toml` with `[workbench.app.dev]` filled in: merge `main` into a branch made before that change. Then open the dev app's address.
