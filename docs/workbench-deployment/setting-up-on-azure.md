# Setting Up on Azure

This page takes a workbench project from nothing to its first release on Azure. Work through it from top to bottom. Each step says what to do and what to choose, and most sections end with a check that it worked, so a mistake shows while it is still easy to put right.

It covers one setup: the code in Azure DevOps, and everything else inside your company's private network, with no public addresses.

!!! note "On GitHub or GitLab"
    These steps follow a repository on Azure DevOps. On GitHub or GitLab, CI signs in as two
    service principals held in the repository's secrets or variables, in place of section 12's
    service connections ([What your IT team sets up](targets/azure-container-apps.md#what-your-it-team-sets-up)),
    and the workflows are set up as [GitHub Actions](ci/github-actions.md) or
    [GitLab](ci/gitlab.md) says. Their jobs run on runners of your own on your network,
    in place of section 6's agents ([GitHub](../deployment/ci/github-actions.md#running-the-jobs-on-your-own-runners),
    [GitLab](../deployment/ci/gitlab.md#running-the-jobs-on-your-own-runners)).

---

## What you will have at the end

Each workbench runs as three apps. Underwriters quote in the production app. The staging app gets each release first. The dev app is for trying a branch before it is merged. Azure DevOps builds each release, puts it on staging, compares staging with production on saved quotes, and puts it on production when someone starts that.

**Made once, and shared by every workbench:**

| What | What it is for | Section |
|---|---|---|
| Three subnets | Private addresses: one subnet for the apps, one for private endpoints, one for the build agents | 2 |
| A container registry | Stores each release as an image: the app, packaged | 3 |
| A SQL server. You need one already: this page checks it | Holds every workbench's databases | 4 |
| A Log Analytics workspace | Keeps the apps' logs | 5 |
| Build agents | Machines on your network that build and check each release | 6 |
| A Container Apps environment, with a private DNS zone | Runs the apps, and lets people open them by name | 9 |

**Made for each workbench:**

| What | How many | Section |
|---|---|---|
| A project, in a repository of its own | 1 | 1 |
| Managed identities: what each app signs in to Azure as | 3 | 7 |
| Databases | 3 | 8 |
| Container Apps: the apps themselves | 3 | 9 and 10 |
| Sign-in registrations: how Microsoft signs people in to the apps | 2 | 11 |
| In Azure DevOps: a pipeline, 2 service connections and 3 environments | | 12 |

The dev app can be added later ([Leaving the dev app until later](#leaving-the-dev-app-until-later)).

## Before you start

### Check these first

If the answer to any of these is no, sort it out before you make anything.

| Check | Why |
|---|---|
| Your code is in **Azure DevOps Services**, not Azure DevOps Server | Someone starts the production release by hand, which Azure DevOps Server doesn't offer |
| Someone can change your Azure network: add subnets, private endpoints and private DNS zones | Sections 2, 3 and 9 need it. If you buy Azure through a reseller, ask whether they do this or you can |
| You have an Azure SQL server, or someone who will make one | Section 4 checks the server but doesn't make it, because its size, cost and backups are for whoever will own it to decide |
| Underwriters' and the pricing team's computers reach that network, from the office or over its VPN | The apps have no public address, so nobody can open them otherwise. The network the apps are on can't be changed later. In the portal, a `GatewaySubnet` among the network's subnets, or an entry under its **Peerings**, suggests a way in: ask whoever runs the network to confirm it |
| Someone can change your company's DNS servers, if it runs its own | Computers in the office or on the VPN look the apps' names up there, so those servers must pass the names on to Azure ([section 2](#2-the-network), step 5) |
| Azure Policy allows Container Apps environments, private DNS zones and route tables, and apps with external ingress inside an internal environment | Some companies have yet to approve Container Apps |
| The build agents may download directly from the internet ([section 2](#2-the-network), step 4 lists the hosts) | Haute has no setting for a proxy or an internal package mirror. If your company allows downloads only through one, ask for an exception now: it may take longest |
| Managed DevOps Pools has quota in your region, if each job is to get a fresh machine ([A fresh machine for each job](#a-fresh-machine-for-each-job), step 1) | A subscription can start with none, and Microsoft may not grant a request at once |
| The build agents may run uv, a Python package installer | Every release's jobs install it with pip and use it. Your staff's own computers don't need it: where they can't run it, the agents make the project's package lock too |
| The pricing team's computers reach `pypi.org`, `files.pythonhosted.org` and `dev.azure.com` | They install Haute from the first two, and Git and the editor's Push use the third. [What the laptop reaches](../getting-started/installing-haute.md#when-uv-itself-is-barred) has the rest, for computers that can't run uv |
| The pricing team may sign in to Azure DevOps from Haute, if their computers can't run uv | The editor's Push uses that sign-in to start the run that makes the package lock, and to bring the lock in ([section 13](#13-the-projects-settings-and-the-tables), step 3). Haute opens Microsoft's sign-in page in the browser, under the name of the Azure CLI (application ID `04b07795-8ddb-461a-bbee-02f9e1bf7b46`): a conditional access policy that allows only some applications has to allow that one. Without it, someone starts that run by hand and copies the lock in, each time the project's packages change |

### Ask for this access now

Each of these may need someone's approval. Nobody needs to hold them all.

| Access | What it is for | Section |
|---|---|---|
| **Contributor** on the resource group you make things in | Making the registry, the identities, the environment and the apps | 3 to 10 |
| **Network Contributor** on the virtual network | Making the subnets, and putting things in them | 2, 3, 6 and 9 |
| **Role Based Access Control Administrator** on that resource group, or **Owner** | Letting the apps and the pipeline use the registry and the apps. Contributor can't give roles | 7 and 12 |
| **Owner** of the subscription, if you can have it | Making the service connections the shorter way. There is another way without it | 12 |
| **Microsoft Entra ID administrator** of the SQL server | Making the databases' users | 8 |
| **Privileged Role Administrator**, once | Letting the SQL server look identities up in Microsoft Entra ID | 4 |
| **Cloud Application Administrator**, or higher | The sign-in registrations, and consenting to them | 11 and 12 |
| **Administrator** of the Azure DevOps project | The agent pool, the service connections and the pipeline | 6 and 12 |

### Who does each section

| Section | Who does it |
|---|---|
| 1. The project | The pricing team |
| 2. The network | Network engineers |
| 3. The container registry | IT |
| 4. The SQL server | The database's owners |
| 5. The log workspace | IT |
| 6. The build agents | IT |
| 7. The apps' identities | IT |
| 8. The databases | The database's owners |
| 9. The Container Apps environment | IT |
| 10. The apps | IT |
| 11. Underwriters' sign-in | IT, with a Microsoft Entra ID administrator |
| 12. Azure DevOps | IT, with an Azure DevOps administrator and a Microsoft Entra ID administrator |
| 13. The project's settings and the tables | The pricing team |
| 14. The first release | The pricing team |

Sections 2 to 6 are the shared pieces. Do them once. Where your company already has one, its section says how to check it, and you move on. The SQL server has to be there already. For your second workbench, see [Adding another workbench](#adding-another-workbench).

### How to follow the steps

**Choose a way of working.** Each step has two panes. **Browser** uses the Azure portal, the Microsoft Entra admin center and Azure DevOps. **Terminal** uses the Azure CLI. Both end with the same setup, and choosing a pane on one step shows it on every step.

=== "Browser"

    Make a resource group to hold everything you make, if you don't have one: search for **Resource groups**, choose **Create**, and give the subscription, a name such as `pricing-rg` and your virtual network's region.

    Check that you can open **Cloud Shell** from the portal's top bar. Section 10 needs it for one setting the portal has no page for.

    On every form, check the **Subscription**, **Resource group** and **Region** yourself. The portal often fills in another one.

=== "Terminal"

    Use Bash, with the Azure CLI signed in through `az login`, or Cloud Shell. Save these lines in a file called `names.sh`, with your own values. Then run `source names.sh` in each new shell, because a shell forgets them when it closes.

    ```bash
    az account set --subscription "<subscription>"
    RG=<resource group>                       # holds everything you make, except on the network and the SQL server
    REGION=<region>                           # your virtual network's, such as uksouth
    VNET_RG=<virtual network resource group>
    VNET=<virtual network>
    SUBNET=snet-container-apps                # the subnet for the apps, from section 2
    REGISTRY=<registry>                       # its name, without .azurecr.io
    CAE=cae-pricing                           # the Container Apps environment, from section 9
    SQL_RG=<SQL server resource group>
    INSTANCE=<Managed Instance>               # leave it out on an Azure SQL logical server
    ```

    Make the resource group, if you don't have one:

    ```bash
    az group create --name $RG --location $REGION --output none
    ```

    In Git Bash on Windows, also run `export MSYS_NO_PATHCONV=1`. Otherwise Git Bash changes Azure's resource IDs, which start with `/`, into Windows paths.

    A few things are easier in the browser. Those steps say so.

**Use your own names.** The examples call the workbench `marine`. Put your workbench's name wherever you see it. Names without it, such as `cae-pricing`, are for things every workbench shares.

| Example | What it names |
|---|---|
| `marine-dev`, `marine-staging`, `marine` | The three apps |
| `id-marine-dev`, `id-marine-staging`, `id-marine` | Their identities |
| `marine_dev`, `marine_staging`, `marine_prod` | Their databases |
| `marine-sign-in`, `marine-dev-sign-in` | The sign-in registrations |

**Keep a note.** Several sections end with **Write down**: values a later section asks for. When different people do different sections, send them on.

**"Environment" means three things here.** The project's environments are `dev`, `staging` and `prod`. Azure DevOps' environments are `dev`, `staging` and `production`, which the pipeline releases to. The Container Apps environment is the one place in Azure that all the apps run in.

**If your company does something differently,** such as building with Bicep or Terraform, or sharing one database, read [If your setup is different](#if-your-setup-is-different) first. If you aren't sure, follow the steps as written.

---

## 1. The project

*The pricing team does this section. IT can start section 2 at the same time.*

1. **Make the project, or check the one you have.** In a terminal in the project's folder, run `haute init` and answer:

    | It asks | Answer |
    |---|---|
    | How the project prices quotes | **Workbench** |
    | Where the repository is | **Azure DevOps** |
    | Where the app runs | **Azure Container Apps** |
    | The database that holds the saved quotes | **SQL Server** |
    | How you sign in to it | **Microsoft Entra ID** |

    It writes `haute.toml`, `connections.toml`, `.env.example` and `azure-pipelines.yml`.

    If you made the project with these answers, go to step 2. If you gave other answers, run `haute init` again: it never changes `rating/` or `tests/`, but it writes `haute.toml` afresh, so put back any settings of your own ([Changing your answers later](../deployment/index.md#changing-your-answers-later)).

    Then look at `auth` under `[dev]`, `[staging]` and `[prod]` in `connections.toml`. It must be `"entra"` in each. A project that was already on SQL Server keeps the sign-in it had, without asking. If yours is `"password"` or `"service-principal"`, change it to `"entra"`, and delete that entry's lines that end in `_env`.

    If your company's computers can't run `uv`, `haute init` sets the project up so that a build machine makes its package lock (`requirements_lock = true` under `[ci]` in `haute.toml`) and the editor's Push brings it in. The first lock comes once the machine and the pipeline exist, in section 13, step 3, or sooner where your Azure DevOps organization has Microsoft-hosted agents to make it. Until then Push may say the Package lock run couldn't be started, or failed: carry on.

2. **Put it in Azure Repos.** Ask IT for an empty repository in your Azure DevOps project, and permission to push to it. Connect the project to it and press **Push** in the editor ([Starting a new repository](../deployment/ci/azure-devops.md#starting-a-new-repository)). Push may make the pipeline in Azure DevOps too. If it says it did, tell IT: section 12, step 7 asks.

    !!! warning "Don't merge to `main` until section 14"
        Merging to `main` starts a release, which fails until everything on this page is set up. Until then, keep your work on a branch.

3. **Send IT these answers.** Later sections ask for them.

    | What IT needs to know | Where to find it | Used in |
    |---|---|---|
    | A short name for the workbench, such as `marine` | You choose | Everywhere |
    | The project's Python version | `versionSpec` in `azure-pipelines.yml`, such as `3.14` | 2 and 6 |
    | Who in the pricing team needs the databases and the apps: their names, or a group your company already has | You decide | 8 and 11 |
    | Who runs the SQL that makes the tables: the pricing team, or the database's owners | Agree it with the database's owners | 8 and 13 |
    | Which underwriters may open the apps | You decide | 11 |
    | Whether all of them may change quotes. If only some may, which ones, and a name for that role, such as `Quotes.Edit` ([Signing underwriters in](targets/azure-container-apps.md#signing-underwriters-in)) | You decide | 11 |
    | Who must approve a production release, if anyone | You decide | 12 |
    | The CPU and memory each app needs | This page's examples give each app 0.5 CPU and 1 GB. Ask for more if your models are large. It can be changed later | 9 and 10 |
    | If your workbench has Imports: the hosts each one reaches, and its connection variables ([An Import's connections](database/quote-store.md#an-imports-connections)). Some hold passwords or tokens, so send those the way your company sends secrets | `connections.toml` | 2, 9 and 10 |
    | If your pricing calculation takes a model or an optimiser result from MLflow on Databricks: the Databricks workspace's host, and a token to sign in with, sent as a secret | Your `.env` | 2 and 12 |

## 2. The network

*Network engineers do this section.*

You need a virtual network that underwriters' and the pricing team's computers can reach, with three subnets:

| Subnet | What goes in it | Size | Delegated to |
|---|---|---|---|
| `snet-container-apps` | The running apps, and nothing else | `/27` | `Microsoft.App/environments` |
| `snet-private-endpoints` | Private endpoints: the registry's, and the database's if it has one | `/28` | Nothing |
| `snet-build-agents` | The build agents | `/28` | Nothing, unless you choose fresh machines in [section 6](#6-the-build-agents) |

- **Delegating a subnet** hands it to one Azure service. The apps' subnet must be delegated, and Azure then refuses to put anything else in it. That is why the others are separate.
- **A private endpoint** gives a service such as the registry a private address on your network, so nothing reaches it over the internet.

Everyone does steps 1, 4 and 5. Steps 2 and 3 are only for companies that control traffic inside their network, or on its way out.

1. **Make the three subnets**, or choose ones you have.

    - **The apps' subnet must be new or empty**, and kept for this alone. Section 9 fixes its size and its network for good. A `/27` holds far more than one workbench's three apps. A `/26` is larger, and a `/28` is too small.
    - **The other two can be subnets you already have**, or share one, as long as it isn't delegated and has room: the registry's endpoint takes two addresses, and a database's takes one. Don't use `GatewaySubnet`, `AzureFirewallSubnet` or `AzureBastionSubnet`, which Azure reserves.

    === "Browser"

        1. Open the virtual network, then **Settings** → **Subnets** → **+ Subnet**.
        2. Give the **Name**, a **Starting address** and the **Size**. The ranges mustn't overlap.
        3. For `snet-container-apps` only, under **Subnet Delegation**, set **Delegate subnet to a service** to `Microsoft.App/environments`.
        4. Leave everything else as it is, including **Enable private subnet (no default outbound access)**, and choose **Add**.

    === "Terminal"

        ```bash
        az network vnet subnet create --resource-group $VNET_RG --vnet-name $VNET --name $SUBNET \
          --address-prefixes <subnet range> --delegations Microsoft.App/environments --output none
        az network vnet subnet create --resource-group $VNET_RG --vnet-name $VNET --name snet-private-endpoints \
          --address-prefixes <subnet range> --output none
        az network vnet subnet create --resource-group $VNET_RG --vnet-name $VNET --name snet-build-agents \
          --address-prefixes <subnet range> --output none
        ```

2. **Allow the traffic inside your network, only if your company blocks it.** Azure allows all traffic between a virtual network's subnets, and from connected networks, unless someone has added rules. If no network security group on these subnets has rules of your company's own, and no firewall sits between your networks, go to step 3.

    Otherwise allow this, all of it TCP:

    | From | To | Port | For |
    |---|---|---|---|
    | The apps' subnet | The database: see the next table | | The apps' quotes |
    | The apps' subnet | The registry's private endpoint | 443 | Pulling each release's image |
    | The build agents | The registry's private endpoint | 443 | Pushing each release's image |
    | The build agents | The apps' subnet | 443 | Checking each release, and comparing staging with production |
    | Underwriters' and the pricing team's computers | The apps' subnet | 443 | Opening the apps |
    | The pricing team's computers | The database: see the next table | | **Schema**, the tables' SQL, and `haute app serve` |

    For the database, allow the one row that matches yours:

    | Your database | To | Port |
    |---|---|---|
    | A Managed Instance, at its own address (the usual way) | The instance's whole subnet | 1433 |
    | A Managed Instance, through a private endpoint | The private endpoint | 1433 |
    | An Azure SQL Database, through a private endpoint | The private endpoint | 1433 to 65535, with the Redirect connection policy, which Microsoft recommends ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview)) |

    At a Managed Instance's own address, port 1433 is all either connection type needs, Redirect as well as Proxy ([Microsoft's connection types](https://learn.microsoft.com/azure/azure-sql/managed-instance/connection-types-overview)).

    A new rule needs a lower priority number than the rule that blocks the traffic:

    === "Browser"

        Open the group, **Settings** → **Inbound security rules** → **+ Add**. Set **Source** to **IP Addresses** with the source's address range, **Destination** to **IP Addresses** with the destination's, **Service** to **Custom**, **Destination port ranges** to the port, **Protocol** to **TCP** and **Action** to **Allow**, with a **Priority**, and give it a **Name**. Then **Add**.

    === "Terminal"

        ```bash
        az network nsg rule create --resource-group <NSG resource group> --nsg-name <NSG> \
          --name allow-apps-to-sql --priority 1100 --direction Inbound --access Allow --protocol Tcp \
          --source-address-prefixes <apps' subnet range> --destination-address-prefixes <instance subnet range> \
          --destination-port-ranges 1433 --output none
        ```

    **If a network security group on the apps' own subnet blocks traffic**, it needs more than the table shows. On that group, allow:

    - ports 443 **and 31443**, from the build agents and from underwriters' and the pricing team's computers. The group sees the traffic after Azure's internal load balancer, which passes it on to port 31443;
    - the Azure Load Balancer's probes, as [Microsoft's inbound rules](https://learn.microsoft.com/azure/container-apps/firewall-integration#inbound) for a workload profiles environment list. Azure's default rules allow them already.

3. **Send the apps' outbound traffic through your firewall, only if your company requires it.** Otherwise go to step 4: Container Apps gives the apps their own way out, so there is nothing to set up. The apps need nothing from the internet except what Microsoft lists below, and the hosts of any Imports the pricing team named in section 1.

    Put a route table on the apps' subnet, with a route for `0.0.0.0/0` to the firewall's private IP address, and gateway route propagation off ([Microsoft's outbound traffic control](https://learn.microsoft.com/azure/container-apps/user-defined-routes)):

    === "Browser"

        1. Search for **Route tables** and choose **Create**. Give the subscription, resource group, region and a name, and set **Propagate gateway routes** to **No**. Then **Review + create** and **Create**.
        2. In the route table, **Settings** → **Routes** → **+ Add**: a **Route name**, **Destination type** **IP Addresses**, **Destination IP addresses/CIDR ranges** `0.0.0.0/0`, **Next hop type** **Virtual appliance**, and **Next hop address** the firewall's private IP address, from the firewall's **Overview**. Then **Add**.
        3. **Settings** → **Subnets** → **+ Associate**: the virtual network and the apps' subnet.

    === "Terminal"

        ```bash
        az network route-table create --resource-group $RG --name rt-container-apps --location $REGION \
          --disable-bgp-route-propagation true --output none
        az network route-table route create --resource-group $RG --route-table-name rt-container-apps \
          --name to-firewall --address-prefix 0.0.0.0/0 --next-hop-type VirtualAppliance \
          --next-hop-ip-address <firewall private IP> --output none
        az network vnet subnet update --resource-group $VNET_RG --vnet-name $VNET --name $SUBNET \
          --route-table "$(az network route-table show --resource-group $RG --name rt-container-apps --query id --output tsv)" \
          --output none
        ```

    On the firewall, allow what Microsoft's [Use Azure Firewall with Azure Container Apps](https://learn.microsoft.com/azure/container-apps/use-azure-firewall) lists for every environment and for managed identity. For the apps' logs, also allow the `AzureMonitor` service tag on TCP port 443 ([Microsoft's network requirements](https://learn.microsoft.com/azure/container-apps/firewall-integration#outbound)).

4. **Give the build agents a way out to the internet.** A subnet made in the portal has none until you add one, and Microsoft recommends adding one however the subnet was made ([Microsoft's default outbound access](https://learn.microsoft.com/azure/virtual-network/ip-services/default-outbound-access)). This is for the build agents' subnet alone. Either:

    - route the agents' subnet to your company's firewall, as step 3 does for the apps' subnet. If you did step 3, its route table serves both: in the terminal, run step 3's last command again with `snet-build-agents` in place of `$SUBNET`; or
    - put a NAT gateway on it, which lets the agents call out without giving them a public address ([Microsoft's NAT gateway](https://learn.microsoft.com/azure/nat-gateway/quickstart-create-nat-gateway)).

    If a firewall limits where they can go, allow what Microsoft lists for [self-hosted agents](https://learn.microsoft.com/azure/devops/organizations/security/allow-list-ip-url), and for Haute's jobs:

    | For | Hosts | Port |
    |---|---|---|
    | Python packages | `pypi.org`, `files.pythonhosted.org` | HTTPS 443 |
    | Python itself: on a machine you keep, unless the project's version is 3.12 (section 6, step 5); on a pool of fresh machines, see [A fresh machine for each job](#a-fresh-machine-for-each-job), step 4 | `raw.githubusercontent.com`, `github.com`, `release-assets.githubusercontent.com` | HTTPS 443 |
    | The image's base image | Its registry. For the official `python` image on Docker Hub: `registry-1.docker.io`, `auth.docker.io`, and both `production.cloudfront.docker.com` and `production.cloudflare.docker.com`, which serve the images' layers | HTTPS 443 |
    | Packages the image installs | `deb.debian.org` | HTTP 80 |
    | The packaged app test's SQL Server, which runs in a container on the agent | `mcr.microsoft.com`, `*.data.mcr.microsoft.com` | HTTPS 443 |
    | The agent's own package sources | Every source the agent's `apt-get` reads: a job runs `sudo apt-get update`, which fails if one is refused. On Azure's Ubuntu image, `azure.archive.ubuntu.com` on HTTP 80, and `esm.ubuntu.com` and `packages.microsoft.com` on HTTPS 443 | Each source's own |
    | The Azure CLI | `aka.ms` and `azurecliprod.blob.core.windows.net`, which its install uses once (section 6, step 3). `azcliprod.blob.core.windows.net`, which it asks at each release whether a newer version of itself is out: a release goes through with this last one refused | HTTPS 443 |
    | Signing in to Azure and changing the apps | `login.microsoftonline.com`, `management.azure.com` | HTTPS 443 |
    | A model or optimiser result from MLflow on Databricks, if the pricing team named one in section 1 | The Databricks workspace's host | HTTPS 443 |

    Microsoft's list for self-hosted agents has `*.blob.core.windows.net`, which covers the Azure CLI's two hosts under it: name them only if your firewall allows less than that.

    The package sources on HTTP port 80 are served without TLS: `apt` verifies their signed repository metadata, and each package's hash against it. A job may also ask `api.github.com`; refusing it does no harm.

5. **Let every computer look the private names up.** The names of the apps, the registry, and a database behind a private endpoint are held in private DNS zones, which sections 3, 4 and 9 make. Who can look them up depends on the DNS they use:

    - **A virtual network on Azure's own DNS** only has to be linked to each zone, which those sections do. To check yours, open the virtual network, **Settings** → **DNS servers**: it says **Default (Azure-provided)**.
    - **Anything else** asks your company's own DNS servers: computers in the office, computers on the VPN, and a virtual network set to **Custom**. A link does nothing for them. Those DNS servers must pass these names on to Azure:

    | Names ending in | Who looks them up |
    |---|---|
    | `azurecontainerapps.io` | The build agents, and underwriters' and the pricing team's computers |
    | `azurecr.io` | The build agents and the apps |
    | `database.windows.net`, if your database has a private endpoint | The apps and the pricing team's computers |

    On each DNS server, add a conditional forwarder for those names. In the office, it points at an Azure DNS Private Resolver in a virtual network that is linked to the zones ([Microsoft's Private Resolver](https://learn.microsoft.com/azure/dns/private-resolver-hybrid-dns)). On a DNS server that runs in such a network, it points at Azure's DNS, `168.63.129.16` ([Microsoft's DNS for private endpoints](https://learn.microsoft.com/azure/private-link/private-endpoint-dns-integration)).

**Write down:** the virtual network's name, resource group and region, and the names of the three subnets.

## 3. The container registry

*IT does this section.*

The registry stores each release as an image. It isn't a container itself, and it doesn't run in your network: its private endpoint gives it an address there. One registry holds every workbench's images, for dev, staging and production.

**Already have one?** Skip step 1, and check it in step 2.

1. **Make the registry.** Three of its settings can't be changed afterwards: its name, its region and its domain name label scope.

    === "Browser"

        Search for **Container registries** and choose **Create**. Leave anything not listed here as it is.

        On **Basics**:

        | Field | Choose |
        |---|---|
        | **Subscription**, **Resource group** | Your own |
        | **Registry name** | 5 to 50 lowercase letters and numbers, with no hyphens, such as `contosopricing`. It must be unique in all of Azure. Don't name it after one workbench, since they all share it |
        | **Location** | Your virtual network's region |
        | **Pricing plan** | **Premium**, the only plan that takes a private endpoint |
        | **Domain name label scope** | **Tenant Reuse**. It adds a code to the registry's address, so no other company can ever take the same one |
        | **Role assignment permissions mode** | **RBAC Registry Permissions** |

        On **Networking**:

        1. Set **Connectivity configuration** to **Private access (recommended)**, and choose **Create a private endpoint connection**.
        2. Give it a **Name**, such as `pe-registry`, and leave **Registry subresource** at **registry**.
        3. Choose your **Virtual network**, and `snet-private-endpoints` as the **Subnet**. The apps' subnet is refused, because it is delegated.
        4. Leave **Integrate with private DNS zone** at **Yes**, with the zone `privatelink.azurecr.io`, and choose **OK**.

        Then **Review + create** and **Create**.

    === "Terminal"

        ```bash
        az acr create --name $REGISTRY --resource-group $RG --location $REGION --sku Premium \
          --dnl-scope TenantReuse --public-network-enabled false --output none
        az network private-dns zone create --resource-group $RG --name privatelink.azurecr.io --output none
        az network private-dns link vnet create --resource-group $RG --zone-name privatelink.azurecr.io --name link-registry \
          --virtual-network "$(az network vnet show --resource-group $VNET_RG --name $VNET --query id --output tsv)" \
          --registration-enabled false --output none
        az network private-endpoint create --resource-group $RG --name pe-registry --location $REGION \
          --subnet "$(az network vnet subnet show --resource-group $VNET_RG --vnet-name $VNET --name snet-private-endpoints --query id --output tsv)" \
          --private-connection-resource-id "$(az acr show --name $REGISTRY --query id --output tsv)" \
          --group-id registry --connection-name registry --output none
        az network private-endpoint dns-zone-group create --resource-group $RG --endpoint-name pe-registry --name default \
          --private-dns-zone privatelink.azurecr.io --zone-name azurecr --output none
        ```

    If your company holds its private DNS zones centrally, don't make the zone here. Ask for the endpoint's records to be added to the central one.

2. **Check the registry**, new or old. Ask its owner before changing one that other systems use.

    === "Browser"

        Open the registry in the Azure portal.

        - **Settings** → **Properties**: **Pricing plan** is **Premium**.
        - **Settings** → **Networking** → **Public access**: **Public network access** is **Disabled**.
        - **Settings** → **Networking** → **Private access**: it has a private endpoint. Without one, choose **Create a private endpoint connection**, and on its **DNS** tab leave **Integrate with private DNS zone** at **Yes**, with the zone `privatelink.azurecr.io`.
        - **The zone `privatelink.azurecr.io`**, under **Private DNS zones**, holds two A records for the registry. One of the names ends in `.data`. Under the zone's **Virtual Network Links** is each network the apps or the build agents are on.
        - **Settings** → **Properties** → **Role assignment permissions mode**: note which it is.

    === "Terminal"

        ```bash
        az acr show --name $REGISTRY \
          --query "{sku:sku.name, publicNetworkAccess:publicNetworkAccess, roleAssignmentMode:roleAssignmentMode}" --output json
        az acr private-endpoint-connection list --registry-name $REGISTRY \
          --query "[].{endpoint:privateEndpoint.id, state:privateLinkServiceConnectionState.status}" --output table
        az network private-dns record-set a list --resource-group <zone resource group> --zone-name privatelink.azurecr.io \
          --query "[].{name:name, ip:aRecords[0].ipv4Address}" --output table
        ```

        Expect `Premium` and `Disabled`, an endpoint that is `Approved`, and two records for the registry, one ending in `.data`. `roleAssignmentMode` `LegacyRegistryPermissions` is the portal's **RBAC Registry Permissions**, and `AbacRepositoryPermissions` is the other mode.

    The **role assignment permissions mode** decides which roles sections 7 and 12 give:

    | Mode | The apps' role | The pipeline's role |
    |---|---|---|
    | **RBAC Registry Permissions** | **AcrPull** | **AcrPush** |
    | **RBAC Registry + ABAC Repository Permissions** | **Container Registry Repository Reader** and **Container Registry Repository Catalog Lister** | **Container Registry Repository Writer** |

    An existing registry can stay in either mode ([Microsoft's ABAC repository permissions](https://learn.microsoft.com/azure/container-registry/container-registry-rbac-abac-repository-permissions)).

**Write down:** the registry's name, its permissions mode, and its **Login server**, from its **Overview**. Copy the login server whole: with **Tenant Reuse** it holds a code, as in `contosopricing-a1b2c3d4.azurecr.io`, so you can't work it out from the name.

## 4. The SQL server

*The database's owners do this section.*

Azure has two kinds of SQL server. Either works. Find out which yours is, then do step 1 or step 2, not both.

**None yet?** Whoever will own it makes one first, in your virtual network's region. A logical server is the simpler of the two ([Microsoft's steps](https://learn.microsoft.com/azure/azure-sql/database/single-database-create-quickstart), where you can leave the sample data out). A Managed Instance needs a subnet of its own ([Microsoft's steps](https://learn.microsoft.com/azure/azure-sql/managed-instance/instance-create-quickstart)). Then check it here.

| Kind | In the portal it is called | Its address |
|---|---|---|
| A Managed Instance | **SQL managed instance** | `tcp:<instance>.<dns-zone>.database.windows.net,1433` |
| A logical server, which holds Azure SQL Databases | **SQL server** | `tcp:<server>.database.windows.net,1433` |

1. **Check a Managed Instance.** It needs:

    - **A Microsoft Entra ID administrator.**
    - **A managed identity of its own**, system-assigned or user-assigned. An instance made from the Azure CLI or a template may have none.
    - **Permission for that identity to look the apps' identities up in Microsoft Entra ID:** the Directory Readers role, or the three Microsoft Graph permissions Microsoft gives in its place ([Microsoft's managed identities for Azure SQL](https://learn.microsoft.com/azure/azure-sql/database/authentication-azure-ad-user-assigned-managed-identity)). An instance long in use can still lack it.

    **Microsoft Entra-only authentication** can be on or off.

    The apps reach it at its own address, inside your network, which works without a private endpoint. If your company uses a private endpoint for it instead, that needs its private DNS zone ([Microsoft's private endpoints for a Managed Instance](https://learn.microsoft.com/azure/azure-sql/managed-instance/private-endpoint-overview)).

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

        Expect:

        - an administrator;
        - an identity of type `SystemAssigned` or `UserAssigned`. For a user-assigned identity, run the last command again with that identity's principal ID;
        - **Directory Readers** in the last list. If it isn't there, check whether the identity holds Microsoft's Graph permissions instead. If it holds neither, section 8 fails: a Privileged Role Administrator has to grant the role;
        - `publicEndpoint` `false`. Where it is `true` for another of your company's systems, leave it to that system's owners: Haute doesn't use it.

        `entraOnly` can be either. Set whatever is missing in the portal, as the **Browser** pane describes.

2. **Check a logical server**, in the portal:

    - **Settings** → **Microsoft Entra ID** names a Microsoft Entra ID administrator.
    - **Security** → **Networking** → **Private access**: it has a private endpoint. Without one, choose **Create a private endpoint**, in `snet-private-endpoints`, with its private DNS zone `privatelink.database.windows.net` linked to the networks the apps and the pricing team's computers use.
    - **Security** → **Networking** → **Public access**: **Public network access** is set to **Disable**. Adding a private endpoint leaves public access on ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview#disable-public-access-to-your-logical-server)). Ask the server's owner first if other systems use it.

## 5. The log workspace

*IT does this section.*

The apps' logs go to a Log Analytics workspace. When an app gives an underwriter an incident id, the details of that incident are only in its log.

**Already have one?** Use it, and go to section 6.

1. **Make the workspace.**

    === "Browser"

        Search for **Log Analytics workspaces** and choose **Create**. Give the subscription, the resource group, a name such as `log-pricing`, and the region. Then **Review + Create** and **Create**.

    === "Terminal"

        ```bash
        az monitor log-analytics workspace create --resource-group $RG --workspace-name log-pricing --location $REGION --output none
        ```

**Write down:** the workspace's name and resource group.

## 6. The build agents

*IT does this section, with an administrator of the Azure DevOps project.*

Azure DevOps runs each release's jobs on machines called agents. Microsoft's own agents can't reach your private registry or apps, so you need your own, on your network.

**Choose the kind first.** The same machines run the jobs of every branch and the releases to production.

| Kind | How it works | Choose it when |
|---|---|---|
| A machine you keep | You make one and look after it. The steps below do this | Everyone who can push a branch is also trusted with production |
| A fresh machine for each job | Microsoft makes a machine for each job and discards it afterwards ([A fresh machine for each job](#a-fresh-machine-for-each-job)) | Some people can push a branch but must not be able to reach production |

The difference matters because whoever pushes a branch decides what its jobs run. On a machine you keep, a job could change the machine itself, and so take over a later release to production. The checks in section 12 don't stop that.

A fresh machine costs time: each job waits while its machine starts, so a release takes longer ([A fresh machine for each job](#a-fresh-machine-for-each-job) has the figures).

The steps below make one machine. Repeat steps 2 to 5 for each more you want.

**Already have a pool of agents on your network?** It will do if each agent has ([Where the jobs run](../deployment/ci/azure-devops.md#where-the-jobs-run)) Ubuntu or Debian, Docker that the agent's user can run without `sudo`, unattended `sudo apt-get`, the Azure CLI, the project's Python (step 5), and permission to run uv, which the jobs install themselves. A shared pool locked down without Docker or `sudo` can't run Haute's jobs. If other projects use the pool too, whoever can push to those can reach its machines as well.

1. **Make an agent pool.** In Azure DevOps, open **Project settings** → **Agent pools** → **Add pool**, and make a new self-hosted pool with a name such as `pricing-linux`. If your organisation already has a pool for this, add that one instead.

2. **Make the machine.** In the Azure portal, search for **Virtual machines** and choose **Create** → **Virtual machine**. It needs:

    - **Ubuntu Server 24.04 LTS**;
    - 2 CPUs, 4 GB of memory and a 64 GB disk, or more;
    - your virtual network, and the subnet `snet-build-agents`;
    - no public IP address, and no public inbound ports.

    Use it for nothing else: the agent's user can run Docker and install packages, so it controls the machine.

3. **Install what the jobs need.** Sign in to the machine as an administrator and run:

    ```bash
    sudo apt-get update
    sudo apt-get install -y docker.io curl git ca-certificates python3-venv
    curl -sL https://aka.ms/InstallAzureCLIDeb | sudo bash
    sudo useradd --create-home --shell /bin/bash --groups docker azagent
    echo 'azagent ALL=(ALL) NOPASSWD: /usr/bin/apt-get' | sudo tee /etc/sudoers.d/azagent
    ```

    Then run `az version`, which prints the Azure CLI's version. If it finds no `az`, the third line installed nothing: it does that without a word when a firewall refuses `aka.ms` (section 2, step 4).

    The last two lines make a user, `azagent`, that runs the jobs. It can use Docker, to build the image and test it against a SQL Server in a container, and it can install packages with `apt-get`.

4. **Install the agent.**

    1. In Azure DevOps, under your user settings, choose **Personal access tokens** and make a token with the scope **Agent Pools (read, manage)** alone. It is used once, to add the agent to the pool, so let it expire soon ([Microsoft's agent registration](https://learn.microsoft.com/azure/devops/pipelines/agents/personal-access-token-agent-registration)).
    2. Open the pool, then **Agents** → **New agent** → **Linux**, and copy the download's link.
    3. On the machine, run these. The fifth asks for the token, and for a name for the agent:

        ```bash
        sudo mkdir /opt/azagent && sudo chown azagent:azagent /opt/azagent && cd /opt/azagent
        sudo -u azagent curl -fsSL -o agent.tar.gz "<download link>"
        sudo -u azagent tar xzf agent.tar.gz
        sudo ./bin/installdependencies.sh
        sudo -u azagent ./config.sh --url https://dev.azure.com/<organization> --auth pat --pool pricing-linux --work _work --acceptTeeEula
        sudo ./svc.sh install azagent
        sudo ./svc.sh start
        ```

    [Microsoft's Linux agent](https://learn.microsoft.com/azure/devops/pipelines/agents/linux-agent) page has more on each.

5. **Give the jobs the project's Python.** Without it, every job stops at its first task. What to run depends on the version the pricing team sent you in section 1.

    === "Python 3.12"

        Ubuntu 24.04 comes with Python 3.12. These commands put it where the jobs look:

        ```bash
        TOOLS=/opt/azagent/_work/_tool
        VERSION=$(python3 -c 'import platform; print(platform.python_version())')
        sudo python3 -m venv --copies "$TOOLS/Python/$VERSION/x64"
        sudo touch "$TOOLS/Python/$VERSION/x64.complete"
        sudo chown -R azagent:azagent /opt/azagent/_work
        ```

    === "Any other version"

        The first job downloads the version it needs from GitHub and keeps it on the machine for later jobs. GitHub's copies of Python only start from the folder `/opt/hostedtoolcache`, so make that folder, tell the agent to use it, and restart the agent:

        ```bash
        sudo mkdir -p /opt/hostedtoolcache
        sudo chown azagent:azagent /opt/hostedtoolcache
        echo 'AGENT_TOOLSDIRECTORY=/opt/hostedtoolcache' | sudo tee -a /opt/azagent/.env
        cd /opt/azagent && sudo ./svc.sh stop && sudo ./svc.sh start
        ```

        If a firewall limits where the agents can go, it must allow the three GitHub hosts in section 2, step 4.

        On a machine already set up for Python 3.12 the other way, the jobs no longer look where that copy is. They download 3.12 from GitHub too.

**Check:** in Azure DevOps, the pool's **Agents** tab shows the agent **Online**.

**Write down:** the pool's name.

---

## 7. The apps' identities

*IT does this section.*

Each app signs in to the registry and to its database as a managed identity: an account in Azure that has no password to keep. You make the identities before the apps, so they can be given their access first.

1. **Make three user-assigned managed identities**, one for each app: `id-marine-dev`, `id-marine-staging` and `id-marine`.

    === "Browser"

        In the Azure portal, search for **Managed Identities**, choose **Create**, and fill in the subscription, resource group, region and name. Then **Review + create** and **Create**. Do this three times.

    === "Terminal"

        ```bash
        for NAME in id-marine-dev id-marine-staging id-marine; do
          az identity create --resource-group $RG --name $NAME --location $REGION --output none
        done
        ```

2. **Let all three pull from the registry**, with **AcrPull**. If the registry's permissions mode is the ABAC one, give the two roles [section 3](#3-the-container-registry), step 2 names instead, one after the other.

    === "Browser"

        Open the registry, **Access control (IAM)** → **Add** → **Add role assignment**. On **Role**, choose **AcrPull**. On **Members**, choose **Managed identity**, then **Select members**. In its panel, set **Managed identity** to **User-assigned managed identity**, pick the three identities, and **Select**. Then **Review + assign**, and **Review + assign** again on the last tab.

        If **Add role assignment** is greyed out, your account can't give roles: see [Ask for this access now](#ask-for-this-access-now).

    === "Terminal"

        ```bash
        for NAME in id-marine-dev id-marine-staging id-marine; do
          az role assignment create --role AcrPull \
            --assignee-object-id "$(az identity show --resource-group $RG --name $NAME --query principalId --output tsv)" \
            --assignee-principal-type ServicePrincipal \
            --scope "$(az acr show --name $REGISTRY --query id --output tsv)" --output none
        done
        ```

**Check:** on the registry, **Access control (IAM)** → **Role assignments** lists the three identities under **AcrPull**.

**Write down:** each identity's name, for the database's owners, and its **Client ID**, from its **Overview**, for section 9. In the terminal, the commands look the client IDs up themselves.

## 8. The databases

*The database's owners do this section, once IT has made the identities in section 7.*

1. **Make three databases** on the SQL server: `marine_dev`, `marine_staging` and `marine_prod`.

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

2. **Give each app a user in its own database.**

    Use SQL Server Management Studio, or Visual Studio Code's SQL Server extension, on a machine inside your network. Sign in as the server's Microsoft Entra ID administrator. The portal's query editor doesn't work here, because it needs the server's public access.

    Connect to each database in turn and run its two lines. Each user has its identity's name:

    ```sql
    -- In marine_dev:
    CREATE USER [id-marine-dev] FROM EXTERNAL PROVIDER;
    GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO [id-marine-dev];

    -- In marine_staging:
    CREATE USER [id-marine-staging] FROM EXTERNAL PROVIDER;
    GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO [id-marine-staging];

    -- In marine_prod:
    CREATE USER [id-marine] FROM EXTERNAL PROVIDER;
    GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO [id-marine];
    ```

    If `CREATE USER` fails on a Managed Instance, go back to section 4, step 1:

    | The error says | What is missing |
    |---|---|
    | "Server identity is not configured" | The instance's managed identity |
    | "Server identity does not have Azure Active Directory Readers permission" | That identity's Directory Readers role |

    The grant covers every table in the schema, including ones added later, which is more than the app needs. Once the tables exist, you can narrow it to what [What the database's owners set up](database/access.md#what-the-databases-owners-set-up) lists.

3. **Give the pricing team access**, through a Microsoft Entra ID group. The example's group is `Pricing Analysts`.

    In all three databases, make the group's user. The default schema is where their SQL makes its tables:

    ```sql
    CREATE USER [Pricing Analysts] FROM EXTERNAL PROVIDER WITH DEFAULT_SCHEMA = dbo;
    ```

    In `marine_dev`, let them read and change quotes, as the app does:

    ```sql
    GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO [Pricing Analysts];
    ```

    In `marine_staging` and `marine_prod`, let them read, so they can compare the tables with their schema:

    ```sql
    GRANT SELECT ON SCHEMA::dbo TO [Pricing Analysts];
    ```

    In each database where the pricing team runs the SQL that makes the tables (section 1, step 3), let them make and change tables:

    ```sql
    GRANT CREATE TABLE TO [Pricing Analysts];
    GRANT ALTER, REFERENCES ON SCHEMA::dbo TO [Pricing Analysts];
    ```

    Where your company keeps production's tables to the database's owners, leave those two lines out there, and run the pricing team's SQL yourself in section 13.

**Check:** in each database, this lists the app's user and the pricing team's group:

```sql
SELECT name, type_desc FROM sys.database_principals WHERE type IN ('E', 'X');
```

**Write down,** for IT and the pricing team: the three databases' names, and the server's address in the form [section 4](#4-the-sql-server) gives. A Managed Instance's address is `tcp:`, then the **Host** on its **Overview**, then `,1433`. In the terminal:

```bash
echo "tcp:$(az sql mi show --resource-group $SQL_RG --name $INSTANCE --query fullyQualifiedDomainName --output tsv),1433"
```

## 9. The Container Apps environment

*IT does this section.*

The environment is where the apps run. It goes in the apps' subnet from section 2, and every workbench's apps share it. It is **internal**, so nothing in it has a public address.

In the browser, the portal only makes an environment along with a first app, so you make `marine-dev` in the same form. In the terminal, you make the environment now and all three apps in section 10.

**Have these ready.** Each app is made with four variables:

| Variable | `marine-dev` | `marine-staging` | `marine` | From |
|---|---|---|---|---|
| `HAUTE_ENVIRONMENT` | `dev` | `staging` | `prod` | As written here |
| `HAUTE_STORE_SERVER` | The server's address | The same | The same | Section 8 |
| `HAUTE_STORE_DATABASE` | `marine_dev` | `marine_staging` | `marine_prod` | Section 8 |
| `QUOTES_IDENTITY_CLIENT_ID` | `id-marine-dev`'s client ID | `id-marine-staging`'s client ID | `id-marine`'s client ID | Section 7 |

A workbench with Imports also needs the variables the pricing team sent in section 1 for each Import.

1. **Make the environment.** Check the network settings before you create it. The network, the subnet and **Internal** can't be changed afterwards.

    === "Browser"

        Search for **Container Apps** and choose **Create** → **Container App**. Fill in only what is listed here, and leave everything else as it is.

        **On Basics:**

        | Field | Choose |
        |---|---|
        | **Subscription**, **Resource group** | Your own |
        | **Container app name** | `marine-dev` |
        | **Deployment source** | Leave at **Container image** |
        | **Region** | Your virtual network's |
        | **Container Apps environment** | Choose **Create new environment**. The portal picks an existing one until you do |

        **In the new environment's form:**

        | Tab | Choose |
        |---|---|
        | **Basics** | **Environment name**: `cae-pricing` |
        | **Workload profiles** | Leave as it is |
        | **Monitoring** | Leave **Logs Destination** at **Azure Monitor** |
        | **Networking** | **Use your own virtual network**: **Yes**. Then your **Virtual network**, and `snet-container-apps` as the **Subnet**. Set **Virtual IP** to **Internal** |

        Choose **Create**, which takes you back to the app's form.

        **On Container:**

        | Field | Choose |
        |---|---|
        | **Use quickstart image** | Unticked |
        | **Name** | `marine-dev` |
        | **Image source** | **Docker Hub or other registries** |
        | **Image type** | **Public** |
        | **Registry login server** | `mcr.microsoft.com` |
        | **Image and tag** | `dotnet/samples:aspnetapp`. This is a Microsoft sample: your first release replaces it |
        | **CPU and memory** | What the pricing team asked for in section 1 |
        | **Environment variables** | The four in the table above, from the `marine-dev` column, and any for Imports |

        **On Ingress:**

        | Field | Choose |
        |---|---|
        | **Ingress** | Ticked |
        | **Ingress traffic** | **Limited to VNet**. The other choice, **Limited to Container Apps Environment**, shuts out both people and the pipeline |
        | **Target port** | `8080` |
        | **Insecure connections** | Unticked |

        Then **Review + create** and **Create**. It takes a few minutes.

    === "Terminal"

        ```bash
        az containerapp env create --resource-group $RG --name $CAE --location $REGION \
          --infrastructure-subnet-resource-id "$(az network vnet subnet show --resource-group $VNET_RG --vnet-name $VNET --name $SUBNET --query id --output tsv)" \
          --internal-only true --logs-destination azure-monitor --output none
        ```

        It takes a few minutes. Section 10 makes the apps.

    If Azure says the subscription isn't registered for `Microsoft.App`, register it once: in the subscription, **Settings** → **Resource providers** → `Microsoft.App` → **Register**.

2. **Find its static IP address and its default domain.** The next step needs both.

    === "Browser"

        Open the environment, `cae-pricing`. Its **Overview** shows its **Static IP**.

        For the domain, open `marine-dev` and look at its **Application Url**. The domain is that address without `https://marine-dev.`. For `https://marine-dev.purplesea-1a2b3c4d.uksouth.azurecontainerapps.io`, it is `purplesea-1a2b3c4d.uksouth.azurecontainerapps.io`.

    === "Terminal"

        ```bash
        STATIC_IP=$(az containerapp env show --resource-group $RG --name $CAE --query properties.staticIp --output tsv)
        DOMAIN=$(az containerapp env show --resource-group $RG --name $CAE --query properties.defaultDomain --output tsv)
        echo "$STATIC_IP $DOMAIN"
        ```

3. **Make a private DNS zone for the domain**, so the apps' names lead to that address. The zone is named after the domain and has two A records, `*` and `@`, both to the static IP address.

    The `*` matters: each release also answers at a name of its own under the domain, which the pipeline calls to check it. A record for each app isn't enough.

    If your company's DNS is held centrally, ask that team to add the zone and both records there. Send them the domain and the static IP address, and ask that the build agents, underwriters' and the pricing team's computers can all look them up.

    Link the zone to each virtual network that the build agents use, or that your company's DNS servers or Private Resolver are in. Computers in the office or on the VPN also need section 2, step 5.

    === "Browser"

        1. Search for **Private DNS zones** and choose **Create**. Give the subscription and resource group, and as its **Name** the environment's default domain. Then **Review + create** and **Create**.
        2. In the zone, **DNS Management** → **Recordsets** → **+ Add**: **Name** `*`, **Type** **A**, and **IP address** the environment's static IP address. Then **Add**.
        3. Add a second A record the same way, with **Name** `@`.
        4. **DNS Management** → **Virtual Network Links** → **+ Add**: a **Link name** and the **Virtual Network**. Then **Create**. Do this for each network.

    === "Terminal"

        With `STATIC_IP` and `DOMAIN` from step 2:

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

        Run the last command again for each other network.

4. **Send its logs to your Log Analytics workspace** from section 5 ([Microsoft's log options](https://learn.microsoft.com/azure/container-apps/log-options)).

    === "Browser"

        Open the environment, then **Monitoring** → **Diagnostic settings** → **+ Add diagnostic setting**. Give a **Diagnostic setting name**, tick **allLogs** under **Category groups**, and tick **Send to Log Analytics workspace**, choosing your workspace: the portal may offer another first. Then **Save**.

    === "Terminal"

        ```bash
        az monitor diagnostic-settings create --name to-log-analytics \
          --resource "$(az containerapp env show --resource-group $RG --name $CAE --query id --output tsv)" \
          --workspace "$(az monitor log-analytics workspace show --resource-group <workspace resource group> --workspace-name <workspace> --query id --output tsv)" \
          --logs '[{"categoryGroup": "allLogs", "enabled": true}]' --output none
        ```

**Check:** on a build agent and on an underwriter's computer, run `nslookup check.<default domain>`. Any name under the domain works. It should answer with the static IP address. You can't sign in to a [fresh machine](#a-fresh-machine-for-each-job), so run the command there as a script step, in a small pipeline that uses the pool: step 5 of that section prints one. If it doesn't, that machine can't look the name up. On a virtual network with Azure's own DNS, look at step 3's links. Anywhere else, look at section 2, step 5.

## 10. The apps

*IT does this section.*

1. **Make the apps that are left.** In the browser, that is `marine-staging` and `marine`. In the terminal, it is all three.

    === "Browser"

        Fill in the same form as [section 9](#9-the-container-apps-environment), step 1, once for each app, with these differences:

        - **Container app name**, and the container's **Name**: the app's own.
        - **Container Apps environment**: choose `cae-pricing`, which you have just made.
        - **Environment variables**: that app's column of section 9's table. Check them twice: an app given another app's database reads and writes the wrong quotes.

    === "Terminal"

        ```bash
        STORE_SERVER="<the server's address, from section 8>"
        LOGIN_SERVER=$(az acr show --name $REGISTRY --query loginServer --output tsv)
        make_app() {  # the app, its identity, its HAUTE_ENVIRONMENT, and its database
          IDENTITY=$(az identity show --resource-group $RG --name $2 --query id --output tsv)
          az containerapp create --resource-group $RG --name $1 --environment $CAE \
            --image mcr.microsoft.com/dotnet/samples:aspnetapp --target-port 8080 --ingress external \
            --cpu 0.5 --memory 1Gi --max-replicas 1 \
            --user-assigned "$IDENTITY" --registry-server $LOGIN_SERVER --registry-identity "$IDENTITY" \
            --env-vars HAUTE_ENVIRONMENT=$3 HAUTE_STORE_SERVER="$STORE_SERVER" HAUTE_STORE_DATABASE=$4 \
              QUOTES_IDENTITY_CLIENT_ID="$(az identity show --resource-group $RG --name $2 --query clientId --output tsv)" \
            --output none
        }
        make_app marine-dev     id-marine-dev     dev     marine_dev
        make_app marine-staging id-marine-staging staging marine_staging
        make_app marine         id-marine         prod    marine_prod
        ```

        - The image is a Microsoft sample: your first release replaces it.
        - Change `--cpu` and `--memory` to what the pricing team asked for in section 1.
        - For Imports, add their variables after `HAUTE_STORE_DATABASE`.
        - `--ingress external` sounds public but isn't. The environment is internal, so it means reachable from your network.
        - Where the registry's login server holds a code (section 3), each `az containerapp create` warns "Role assignment failed ... could not be found", and says to assign a role and restart the app. Do neither: the Azure CLI looked for a registry named after the whole first part of the login server, and section 7 has already given the identity its role.

2. **Give each app its identity** (Browser only).

    === "Browser"

        In each of the three apps, **Security** → **Identity** → **User assigned** → **+ Add**, pick that app's identity from section 7, and **Add**.

    === "Terminal"

        Step 1's command did this.

3. **Set each app's registry, and limit it to one replica.**

    - **The registry:** without it, a new release never starts.
    - **At most one replica:** a replica is a running copy of the app, and Azure's default is up to ten. The app keeps who is editing each quote in its own memory, so with two copies, two underwriters could edit the same quote at once. Nothing warns you if this is missed.

    Leave each app's revision mode at **Single**, Azure's default. It doesn't limit replicas.

    === "Browser"

        The portal can't set an app's registry until there is an image in it, so this step uses Cloud Shell:

        1. Open **Cloud Shell** from the portal's top bar. The first time, choose **Bash**, then **No storage account required** and your subscription, and **Apply**.
        2. Fill in the first three lines, and run this. It does all three apps:

            ```bash
            az account set --subscription "<subscription>"
            RG=<resource group>
            REGISTRY=<registry's name>
            LOGIN_SERVER=$(az acr show --name $REGISTRY --query loginServer --output tsv)
            for NAME in marine-dev marine-staging marine; do
              az containerapp registry set --name $NAME --resource-group $RG --server $LOGIN_SERVER --output none \
                --identity "$(az identity show --name id-$NAME --resource-group $RG --query id --output tsv)"
              az containerapp update --name $NAME --resource-group $RG --max-replicas 1 --output none
            done
            ```

    === "Terminal"

        Step 1's command did this.

    An app that nobody uses for a while stops, and the next person waits while it starts again. To keep one running all the time, run `az containerapp update --name marine --resource-group <resource group> --min-replicas 1`.

**Check:**

- In the same shell, this shows `1` and the registry's login server for each app:

    ```bash
    for NAME in marine-dev marine-staging marine; do
      az containerapp show --name $NAME --resource-group $RG --output json \
        --query "{app:name, maxReplicas:properties.template.scale.maxReplicas, registry:properties.configuration.registries[].server}"
    done
    ```

- On an underwriter's computer, open each app's address. Microsoft's sample page appears. If the name isn't found, go back to section 9's check. If it is found but nothing answers, go back to section 2, step 2.

**Write down** each app's address. It is the **Application Url** on its **Overview**, such as `https://marine.purplesea-1a2b3c4d.uksouth.azurecontainerapps.io`. Section 11 and the pricing team need all three.

## 11. Underwriters' sign-in

*IT does this section, with a Microsoft Entra ID administrator.*

People sign in to the apps with their work account. That takes two app registrations in Microsoft Entra ID. Do each step for both.

| | `marine-sign-in` | `marine-dev-sign-in` |
|---|---|---|
| Signs people in to | `marine-staging` and `marine` | `marine-dev` |
| Redirect URIs | Two: one for each app | One |

An app's **redirect URI** is its address from section 10 followed by `/.auth/login/aad/callback`, such as `https://marine.purplesea-1a2b3c4d.uksouth.azurecontainerapps.io/.auth/login/aad/callback`.

??? note "Why the dev app has a registration of its own"
    A run from any branch uses the dev stage's identity. That identity can read the dev app's
    settings, including its copy of its registration's client secret. If all three apps shared one
    registration, a branch could sign in to production as that registration.

1. **Make the two registrations**, for your organisation's accounts alone.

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

        This also does steps 2 and 3. The last two commands make each registration's entry in **Enterprise apps**, which the portal makes by itself.

2. **Add the second redirect URI, and turn on ID tokens** (Browser only).

    === "Browser"

        In each registration, **Authentication**:

        - on `marine-sign-in`, **Add Redirect URI** → **Web** for `marine`, the same way, so each app has one;
        - tick **ID tokens (used for implicit and hybrid flows)**, on the **Settings** tab where the page has tabs, and save.

    === "Terminal"

        Step 1's commands did this.

3. **Give them version 2 access tokens** (Browser only), which is the kind the apps accept from the pipeline.

    === "Browser"

        In each registration, **Manifest**: in `api`, set `"requestedAccessTokenVersion": 2`, and save.

    === "Terminal"

        Step 1's commands did this.

4. **Give each a client secret.** Put the date it expires in someone's calendar: when a secret expires, nobody can sign in to its apps until it is renewed ([Renewing a sign-in secret](#renewing-a-sign-in-secret)).

    === "Browser"

        **App registrations** → **All applications** → each registration → **Certificates & secrets** → **New client secret**: choose when it expires, and **Add**. Copy its **Value** now, for the next step: it is shown only once.

    === "Terminal"

        Do this step and the next in the same shell. Only its variables hold the secrets, and nothing prints them.

        ```bash
        client_id() {  # the client ID of the one registration with this name
          local IDS=$(az ad app list --display-name $1 --query "[?displayName=='$1'].appId" --output tsv)
          [ $(echo $IDS | wc -w) = 1 ] && echo $IDS || echo "$1: $(echo $IDS | wc -w) registrations have this name, not one." >&2
        }
        SIGN_IN_APP=$(client_id marine-sign-in)
        DEV_SIGN_IN_APP=$(client_id marine-dev-sign-in)
        SECRET=$(az ad app credential reset --id $SIGN_IN_APP --display-name container-apps-sign-in --years 1 \
          --append --query password --output tsv)
        DEV_SECRET=$(az ad app credential reset --id $DEV_SIGN_IN_APP --display-name container-apps-sign-in --years 1 \
          --append --query password --output tsv)
        for APP_ID in $SIGN_IN_APP $DEV_SIGN_IN_APP; do
          az ad app credential list --id $APP_ID --query "[].{name:displayName, expires:endDateTime}" --output table
        done
        ```

        It takes a registration only if exactly one has the name. If it says that none has, or more than one, that registration gets no secret, and the steps below change nothing for its apps. With none, use the names you gave yours in step 1. With more than one, do this step and the next in the **Browser** pane, in the registration you made in step 1. If you came here to renew a secret, follow the **Browser** pane of [Renewing a sign-in secret](#renewing-a-sign-in-secret) instead, in the registration whose **Application (client) ID** the app's Microsoft provider holds.

5. **Turn on sign-in on each app**, with its registration's client ID and secret. Anyone not signed in is sent to sign in.

    Each app then accepts only what its own registration signed in. Section 12 adds the pipeline. Never leave the list of allowed applications empty: an app with no list accepts any application.

    === "Browser"

        In the Azure portal, open the app, **Security** → **Authentication** → **Add identity provider**, and choose **Microsoft** as the **Identity provider**. Leave **Tenant type** at **Workforce**. Under **App registration type**, choose **Provide the details of an existing app registration**, and fill in:

        | Field | Enter |
        |---|---|
        | **Application (client) ID** | Its registration's, from the registration's **Overview**: `marine-dev-sign-in`'s for `marine-dev`, and `marine-sign-in`'s for the other two |
        | **Client secret (recommended)** | That registration's secret **Value**, from step 4 |
        | **Issuer URL** | Replace what the portal fills in with `https://login.microsoftonline.com/<tenant ID>/v2.0`, with the **Directory (tenant) ID** from the registration's **Overview** |

        Leave **Allowed token audiences** empty: the client ID is always allowed. Leave **Additional checks** as they are, with **Client application requirement** at **Allow requests only from this application itself**. Under **Container App authentication settings**, leave **Restrict access** at **Require authentication** and **Unauthenticated requests** at **HTTP 302 Found redirect**. Then **Add**.

    === "Terminal"

        ```bash
        sign_in() {  # the app, its registration's client ID, and that registration's secret
          [ -n "$2" ] && [ -n "$3" ] || { echo "$1: no client ID or no secret, so nothing changed. Step 4 gives both, in this shell, or says why not."; return 1; }
          az containerapp auth microsoft update --resource-group $RG --name $1 --client-id $2 --client-secret "$3" \
            --issuer "https://login.microsoftonline.com/$(az account show --query tenantId --output tsv)/v2.0" \
            --yes --output none
          az containerapp auth update --resource-group $RG --name $1 --enabled true \
            --unauthenticated-client-action RedirectToLoginPage --redirect-provider azureactivedirectory --output none
          az containerapp auth update --resource-group $RG --name $1 --output none \
            --set "identityProviders.azureActiveDirectory.validation.defaultAuthorizationPolicy.allowedApplications=[$2]"
        }
        sign_in marine-dev "$DEV_SIGN_IN_APP" "$DEV_SECRET"
        sign_in marine-staging "$SIGN_IN_APP" "$SECRET"
        sign_in marine "$SIGN_IN_APP" "$SECRET"
        unset SECRET DEV_SECRET
        ```

        For each app, the Azure CLI warns that it "must be restarted in order for secret changes to take effect". Turning sign-in on starts the app again, so go on. If this section's check stops at an error page whose address ends `/.auth/login/aad/callback`, restart the app ([Renewing a sign-in secret](#renewing-a-sign-in-secret) has how).

6. **Decide who may sign in.** At this point, anyone in your company's Microsoft Entra ID can. If that is what you want, go to step 7.

    To let in only some people, do all three of these for both registrations:

    - **Require assignment**, so only the people you choose can sign in.
    - **Assign the underwriters and the pricing team**, each to the registration of the apps they use. Assigning a group, rather than people one by one, needs Microsoft Entra ID P1 or P2.
    - **Grant consent for everyone**, as at least a Cloud Application Administrator. Once assignment is required, people can't consent for themselves: they are asked for an administrator's approval instead of signing in ([Microsoft's admin consent](https://learn.microsoft.com/entra/identity/enterprise-apps/grant-admin-consent)). The consent is for Microsoft Graph's **User.Read** alone, which lets the app read the signed-in person's own profile.

    === "Browser"

        For each registration:

        1. In the Microsoft Entra admin center, **Enterprise apps** → **All applications** → the registration's application → **Properties**. Set **Assignment required?** to **Yes**, and save.
        2. **Users and groups** → **Add user/group**: pick the users or groups who use its apps, and **Assign**.
        3. **App registrations** → **All applications** → the registration → **API permissions** → **Grant admin consent for** your organisation, and **Yes**.

    === "Terminal"

        With `SIGN_IN_APP` and `DEV_SIGN_IN_APP` from step 4. The long IDs are Microsoft's own, so copy them as they are:

        ```bash
        [ -n "$SIGN_IN_APP" ] && [ -n "$DEV_SIGN_IN_APP" ] || echo "A client ID is missing, so its registration is left out. Step 4 gives both, in this shell, or says why not."
        for APP_ID in $SIGN_IN_APP $DEV_SIGN_IN_APP; do
          LISTED=$(az ad app permission list --id $APP_ID --query "[].resourceAccess[].id" --output tsv) ||
            { echo "Nothing changed for the registration with this client ID, because its permissions could not be read: $APP_ID"; continue; }
          az ad sp update --id "$(az ad sp show --id $APP_ID --query id --output tsv)" --set appRoleAssignmentRequired=true
          echo "$LISTED" | grep -q e1fe6dd8-ba31-4d61-89e7-88639da4683d ||
            az ad app permission add --id $APP_ID --api 00000003-0000-0000-c000-000000000000 \
              --api-permissions e1fe6dd8-ba31-4d61-89e7-88639da4683d=Scope
          az ad app permission admin-consent --id $APP_ID
        done
        ```

        A registration that doesn't list the permission yet is given it, with a warning that `az ad app permission grant` is needed: the last command, `admin-consent`, does that. One that lists it already isn't given it a second time, so the block can be run again. If it says that a registration's permissions could not be read, run the block again.

        Then assign each person, or each group with P1 or P2, to the registration of the apps they use, `$SIGN_IN_APP` or `$DEV_SIGN_IN_APP`. The row of zeros is the ordinary assignment, not a blank to fill in:

        ```bash
        SP=$(az ad sp show --id $SIGN_IN_APP --query id --output tsv)
        PRINCIPAL=$(az ad user show --id <sign-in name> --query id --output tsv)
        # or, for a group: PRINCIPAL=$(az ad group show --group "<group>" --query id --output tsv)
        az rest --method post --url "https://graph.microsoft.com/v1.0/servicePrincipals/$SP/appRoleAssignedTo" \
          --body "{\"principalId\": \"$PRINCIPAL\", \"resourceId\": \"$SP\", \"appRoleId\": \"00000000-0000-0000-0000-000000000000\"}"
        ```

        "EntitlementGrant entry already exists" means that person is assigned already. Granting consent assigns whoever ran it.

7. **Let only some people change quotes**, if the pricing team named a role for that in section 1. Otherwise skip this step: everyone who can sign in can change quotes.

    In the Microsoft Entra admin center, for both registrations:

    1. **App registrations** → **All applications** → the registration → **App roles** → **Create app role**. Give a **Display name**, such as `Quote editors`. Set **Allowed member types** to **Users/Groups**. The **Value** is exactly what the pricing team sent, such as `Quotes.Edit`, the same on both. Give a **Description**, leave **Do you want to enable this app role?** ticked, and **Apply**.
    2. **Enterprise apps** → the same application → **Users and groups** → **Add user/group**: pick the underwriters who quote, choose the role under **Select a role**, and **Assign**. Giving it to a group needs Microsoft Entra ID P1 or P2.

**Check:** on an underwriter's computer, open each app's address in a private browser window. It asks for a work account, then shows Microsoft's sample page. If it asks for an administrator's approval instead, go back to step 6.

## 12. Azure DevOps

*IT does this section, with an Azure DevOps administrator and a Microsoft Entra ID administrator.*

The pipeline signs in to Azure through two service connections, with no password to keep:

| Service connection | Releases to | Who can use it |
|---|---|---|
| `haute-azure` | `marine-staging` and `marine` | Runs of `main` only |
| `haute-azure-dev` | `marine-dev` | Runs of any branch |

Keep the two apart in every step below. Giving `haute-azure-dev` anything on staging or production would let any branch change them directly.

??? note "How this keeps the dev app away from production, for a security review"
    Any branch can be tried on the dev app, and whoever pushes a branch can change its pipeline
    file. So treat `haute-azure-dev` as something any of your developers can use.

    - It can push images, change the dev app and read that app's settings.
    - It can't change the staging or production app, sign in to them or read their client secret.
    - Pushing an image doesn't change what they run. Each runs its image by digest, which names one
      exact image, so a later push can't replace it.

    `haute-azure` can change staging and production, and only `main`'s runs can use it. So whoever
    can merge to `main` can reach production: require a reviewer on `main`.

    This holds only when each job gets a fresh machine. On a build machine you keep, a branch's job
    could change the machine, and so take over a later run of `main`. There, everyone who can push a
    branch has to be trusted with production (section 6).

=== "Browser"

    Work in your Azure DevOps project unless a step says otherwise.

=== "Terminal"

    This section's commands also need Azure DevOps' extension and these names, in each new shell:

    ```bash
    az extension add --name azure-devops
    az devops configure --defaults organization=https://dev.azure.com/<organization> project="<project>"
    ADO_URL=https://dev.azure.com/<organization>/$(az devops project show --project "<project>" --query id --output tsv)
    ADO=499b84ac-1321-427f-aa17-267ca6975798  # Azure DevOps' own ID, for az rest to sign in to it
    ```

    Outside a clone of the repository, each `az devops`, `az pipelines` and `az repos` command warns "Auto-detect was enabled but no Azure DevOps remote was found". It still uses the organization and project the second line named.

1. **Make the two service connections.**

    === "Browser"

        You need to be an Owner of the subscription. If you aren't, either:

        - ask an Owner to do this step; or
        - use Microsoft's manual option ([Microsoft's manual workload identity federation](https://learn.microsoft.com/azure/devops/pipelines/release/configure-workload-identity)), as the **Terminal** pane does. It gives the identity no role, so skip step 2.

        **Project settings** → **Service connections** → **New service connection** → **Azure Resource Manager** → **Next**, then:

        | Field | Choose |
        |---|---|
        | Identity type | **App registration (automatic)**, with the credential **Workload identity federation** |
        | **Scope level** | **Subscription**, and the subscription the registry and the apps are in |
        | **Resource group** | The apps' resource group |
        | **Service Connection Name** | `haute-azure`, and the second time `haute-azure-dev` |
        | **Grant access permission to all pipelines** | Unticked |

        Then **Save**.

        Azure DevOps makes an app registration for each connection, to be its identity. Their names differ only in a long ID, so note which is which now. On each connection's page, **Manage App registration** opens its registration:

        | Connection | Its registration's name | Its **Application (client) ID** |
        |---|---|---|
        | `haute-azure` | | |
        | `haute-azure-dev` | | |

    === "Terminal"

        This makes an app registration of your own for each connection, which trusts the connection through a federated credential. The registrations are `marine-haute-azure` and `marine-haute-azure-dev`: keep the workbench's name in them, because a registration's name is looked up across your whole Microsoft Entra ID, and `az ad app create` changes a registration that already has the name instead of making one. Replace `<project>` inside the JSON too. If it stops half-way, delete what it made, the registration and the connection, before you run it again.

        ```bash
        for NAME in haute-azure haute-azure-dev; do
          APP_ID=$(az ad app create --display-name marine-$NAME --query appId --output tsv)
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

2. **Remove their Contributor role** (Browser only).

    === "Browser"

        Azure DevOps made each connection's identity a Contributor on the resource group you chose. That is far more than Haute needs, and would let any branch reach production.

        On each connection's page, **Manage service connection roles** opens the **Access control (IAM)** of that resource group. On its **Role assignments** tab, remove the Contributor assignment of that connection's identity, by the name you noted.

    === "Terminal"

        Nothing to remove: the identities step 1 made have no role.

3. **Give each identity its roles.**

    | Role | On | `haute-azure` | `haute-azure-dev` | What it is for |
    |---|---|---|---|---|
    | **AcrPush** | The registry | ✓ | ✓ | Pushing each release's image |
    | **Reader** | The registry | ✓ | ✓ | Finding the registry's address |
    | **Container Apps Contributor** | `marine-staging` and `marine` | ✓ | | Putting a release on the app |
    | **Container Apps Contributor** | `marine-dev` | | ✓ | The same |

    If the registry's permissions mode is the ABAC one, give **Container Registry Repository Writer** in place of AcrPush.

    === "Browser"

        On the registry and on each app, **Access control (IAM)** → **Add** → **Add role assignment**: choose the role, then on **Members** choose **User, group, or service principal**, **Select members**, and pick the connection's identity by the name you noted in step 1. Then **Review + assign**.

    === "Terminal"

        ```bash
        CI_APP=$(az devops service-endpoint list --query "[?name=='haute-azure'].authorization.parameters.serviceprincipalid" --output tsv)
        DEV_CI_APP=$(az devops service-endpoint list --query "[?name=='haute-azure-dev'].authorization.parameters.serviceprincipalid" --output tsv)
        ACR_ID=$(az acr show --name $REGISTRY --query id --output tsv)
        for IDENTITY in $CI_APP $DEV_CI_APP; do
          az role assignment create --assignee $IDENTITY --role AcrPush --scope $ACR_ID --output none
          az role assignment create --assignee $IDENTITY --role Reader --scope $ACR_ID --output none
        done
        release_to() {  # the app, and the identity that releases to it
          az role assignment create --assignee $2 --role "Container Apps Contributor" --output none \
            --scope "$(az containerapp show --resource-group $RG --name $1 --query id --output tsv)"
        }
        release_to marine-staging $CI_APP
        release_to marine $CI_APP
        release_to marine-dev $DEV_CI_APP
        ```

4. **Allow only `main` to use `haute-azure`.**

    === "Browser"

        Open the connection `haute-azure`, and on its **Approvals and checks** tab choose **+** → **Branch control** → **Next**. Replace the `*` in **Allowed branches** with `refs/heads/main`, and **Create**.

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

5. **Let the pipeline sign in to the apps.** It checks each release, and compares staging with production, by signing in to them. It prices and reads quotes, and never changes one.

    | This connection's identity | Signs in to | Through the registration |
    |---|---|---|
    | `haute-azure`'s | `marine-staging` and `marine` | `marine-sign-in` |
    | `haute-azure-dev`'s | `marine-dev` | `marine-dev-sign-in` |

    **Everyone: add the identity to each of its apps.**

    === "Browser"

        In the Azure portal, open each app, **Security** → **Authentication**, and the Microsoft provider's **Edit**. Then:

        1. Set **Client application requirement** to **Allow requests from specific client applications**.
        2. Choose the pencil beside **Allowed client applications**.
        3. Keep the client ID that is there, which is the app's own registration. Add the connection identity's **Application (client) ID**, which you noted in step 1.
        4. **OK**, and **Save**.

    === "Terminal"

        ```bash
        client_id() {  # the client ID of the one registration with this name
          local IDS=$(az ad app list --display-name $1 --query "[?displayName=='$1'].appId" --output tsv)
          [ $(echo $IDS | wc -w) = 1 ] && echo $IDS || echo "$1: $(echo $IDS | wc -w) registrations have this name, not one." >&2
        }
        SIGN_IN_APP=$(client_id marine-sign-in)
        DEV_SIGN_IN_APP=$(client_id marine-dev-sign-in)
        ci_app() {  # the client ID of a service connection's identity
          az devops service-endpoint list --query "[?name=='$1'].authorization.parameters.serviceprincipalid" --output tsv
        }
        allow() {  # the app, its registration's client ID, and its connection's name
          local CI_APP=$(ci_app $3)
          [ -n "$2" ] && [ -n "$CI_APP" ] || { echo "$1: no client ID for its registration, or none for $3, so nothing changed."; return 1; }
          az containerapp auth update --resource-group $RG --name $1 --output none \
            --set "identityProviders.azureActiveDirectory.validation.defaultAuthorizationPolicy.allowedApplications=[$2,$CI_APP]"
        }
        allow marine-staging "$SIGN_IN_APP" haute-azure
        allow marine "$SIGN_IN_APP" haute-azure
        allow marine-dev "$DEV_SIGN_IN_APP" haute-azure-dev
        ```

        It takes a registration only if exactly one has the name, as in section 11, step 4. If it says that none has, or more than one, its apps are left as they were: with none, use the names you gave yours in section 11; with more than one, do this step in the **Browser** pane.

    **Only if you required assignment in section 11, step 6: also give the identity a role.** Without one, the pipeline can't sign in. An administrator has to consent to it, as at least a Cloud Application Administrator. To see whether assignment is required, open the registration's application under **Enterprise apps** → **Properties**.

    === "Browser"

        In the Microsoft Entra admin center, for each registration:

        1. **Make a role for the pipeline.** **App registrations** → **All applications** → the sign-in registration → **App roles** → **Create app role**. Set **Allowed member types** to **Applications**, and give it a **Display name**, a **Value**, such as `Quotes.Check`, and a **Description**. Leave **Do you want to enable this app role?** ticked, and **Apply**.
        2. **Give it to its connection's identity**: `haute-azure`'s for `marine-sign-in`, and `haute-azure-dev`'s for `marine-dev-sign-in`. Under **All applications** again, open the connection's own app registration → **API permissions** → **Add a permission** → **APIs my organization uses**, search for the sign-in registration's name, and pick it: **My APIs** may not list it. Under **Application permissions**, tick the role, and **Add permissions**.
        3. **Grant admin consent for** your tenant, on the same page, and **Yes**.

    === "Terminal"

        If you made a role in section 11, step 7, do all three steps of the **Browser** pane instead: the block makes the pipeline's role by replacing a registration's roles, and that fails if another role is already there.

        ```bash
        check_role() {  # a registration's client ID, and the connection whose identity it lets in
          local CI_APP=$(ci_app $2) LISTED ROLE_ID
          [ -n "$1" ] && [ -n "$CI_APP" ] || { echo "$2: no client ID for its registration, or none for its identity, so nothing changed. Run the block above again in this shell."; return 1; }
          LISTED=$(az ad app permission list --id $CI_APP --query "[].resourceAccess[].id" --output tsv) &&
            ROLE_ID=$(az ad app show --id $1 --query "appRoles[?value=='Quotes.Check'].id" --output tsv) ||
            { echo "$2: nothing changed, because its identity's permissions or its registration's roles could not be read."; return 1; }
          if [ -z "$ROLE_ID" ]; then
            az ad app update --id $1 --app-roles '[{"allowedMemberTypes": ["Application"], "displayName": "Quote checks", "value": "Quotes.Check", "description": "Lets CI sign in to check the apps", "isEnabled": true}]' ||
              { echo "$2: the Quotes.Check role could not be made on its registration, so its identity was given nothing."; return 1; }
            ROLE_ID=$(az ad app show --id $1 --query "appRoles[?value=='Quotes.Check'].id" --output tsv) && [ -n "$ROLE_ID" ] ||
              { echo "$2: the Quotes.Check role was made on its registration but could not be read, so its identity was given nothing. Run the block again."; return 1; }
          fi
          ROLE_ID=${ROLE_ID%$'\r'}  # a carriage return left on the ID would hide it from grep
          echo "$LISTED" | grep -q "$ROLE_ID" ||
            az ad app permission add --id $CI_APP --api $1 --api-permissions $ROLE_ID=Role
          az ad app permission admin-consent --id $CI_APP
        }
        check_role "$SIGN_IN_APP" haute-azure
        check_role "$DEV_SIGN_IN_APP" haute-azure-dev
        ```

        A registration with no `Quotes.Check` role is given one. An identity that doesn't list the role yet is given it, with a warning that `az ad app permission grant` is needed: the last command, `admin-consent`, does that. What is there already is left as it is, so the block can be run again. If it says that something could not be read, run the block again.

6. **Make three Azure DevOps environments**, named exactly `dev`, `staging` and `production`. Each has an **Exclusive Lock**, so one release to it runs at a time.

    Some may be there already, with no lock: Azure DevOps can make an environment itself once a pipeline names it, and the pricing team's Push in section 1 may have made the pipeline. Those need only the lock.

    === "Browser"

        1. **Pipelines** → **Environments**. For each of the three that isn't listed, **New environment** (**Create environment** in a project with none): give the **Name**, leave **Resource** at **None**, and **Create**.
        2. Open each of the three. On its **Approvals and checks** tab, choose **+** → **Exclusive Lock** → **Next** → **Create**.

    === "Terminal"

        This makes each environment that is missing, and gives each its lock:

        ```bash
        for NAME in dev staging production; do
          ENV_ID=$(az rest --method get --resource $ADO --query 'value[0].id' --output tsv \
            --url "$ADO_URL/_apis/distributedtask/environments?name=$NAME&api-version=7.1-preview.1")
          [ -n "$ENV_ID" ] || ENV_ID=$(az rest --method post --resource $ADO --body "{\"name\": \"$NAME\"}" \
            --url "$ADO_URL/_apis/distributedtask/environments?api-version=7.1-preview.1" --query id --output tsv)
          az rest --method post --resource $ADO --output none \
            --url "$ADO_URL/_apis/pipelines/checks/configurations?api-version=7.1-preview.1" \
            --body "{\"type\": {\"id\": \"2ef31ad6-baa0-403a-8b45-2cbc9b4e5563\", \"name\": \"ExclusiveLock\"}, \"resource\": {\"type\": \"environment\", \"id\": \"$ENV_ID\"}, \"timeout\": 43200}"
        done
        ```

        Run again, it answers "Exclusive Lock check already exists" for an environment that has its lock, and changes nothing.

    If the pricing team named someone in section 1 who must approve production releases, add an **Approvals** check to `production`, on the same tab.

7. **Make the pipeline, and have pull requests run it.** The editor's Push may have made one or both already. Look for each, and make whichever is missing:

    | Look for | Where | If it's missing |
    |---|---|---|
    | The pipeline | **Pipelines** | Make it, and save it without running it: its first run is in section 14 |
    | A **Build validation** policy | **Repos** → **Branches** → `main`'s **Branch policies** | Add it: without it, pull requests aren't checked |

    === "Browser"

        1. **The pipeline:** **Pipelines** → **New pipeline** (**Create Pipeline** in a project with none) → **Azure Repos Git** → the repository. Azure DevOps finds `azure-pipelines.yml` and shows it for review. Where it asks instead, choose **Existing Azure Pipelines YAML file**, and `/azure-pipelines.yml` on `main`. Then, from **Run**'s menu, **Save**.
        2. **The policy:** **Repos** → **Branches** → `main`'s **More options**, at the end of its row → **Branch policies** → **+** beside **Build validation**. The pipeline is already the **Build pipeline**: leave the rest, and **Save**.

    === "Terminal"

        ```bash
        PIPELINE_ID=$(az pipelines create --name <pipeline> --repository <repository> --repository-type tfsgit \
          --branch main --yml-path /azure-pipelines.yml --skip-first-run true --query id --output tsv)
        az repos policy build create --repository-id "$(az repos show --repository <repository> --query id --output tsv)" \
          --branch main --build-definition-id $PIPELINE_ID --display-name <pipeline> \
          --blocking true --enabled true --queue-on-source-update-only true --manual-queue-only false \
          --valid-duration 720 --output none
        ```

        If the pipeline is already there, use this in place of the first command:

        ```bash
        PIPELINE_ID=$(az pipelines show --name <pipeline> --query id --output tsv)
        ```

    A policy that the editor's Push made is **Optional**: a pull request can be completed while its check is failing. What fails is still not released, because a release's own run makes the same checks before staging, but `main` is left failing. To hold such a pull request back, make the policy **Required**:

    === "Browser"

        On `main`'s **Branch policies**, open the pipeline's policy under **Build validation**. Set **Policy requirement** to **Required**, and **Save**.

    === "Terminal"

        This finds the policy that runs the pipeline, whatever other pipelines' policies the branch has:

        ```bash
        PIPELINE_ID=$(az pipelines show --name <pipeline> --query id --output tsv)
        POLICY_ID=$(az repos policy list --branch main \
          --repository-id "$(az repos show --repository <repository> --query id --output tsv)" \
          --query "join(' ', [?type.displayName=='Build' && settings.buildDefinitionId==to_number('$PIPELINE_ID')].to_string(id))" --output tsv)
        az repos policy build update --id $POLICY_ID --blocking true --output none
        ```

        The last command changes nothing unless exactly one policy runs the pipeline. If it stops with "expected one argument", the branch has none: add it, as above. If it stops with "unrecognized arguments", the branch has more than one: choose which to change in the Browser tab.

    If the pricing team sent you a Databricks host and token in section 1, open the pipeline with **Edit** → **Variables** → **New variable**, and add `DATABRICKS_MLFLOW_HOST` and `DATABRICKS_MLFLOW_TOKEN`, with **Keep this value secret** ticked on each. Then save.

8. **Let the pipeline use** both service connections, the three environments and the agent pool. Otherwise the first run stops and waits for someone to permit each one.

    === "Browser"

        - On each connection and environment: **⋮** → **Security**.
        - On the agent pool: **Project settings** → **Agent pools** → the pool → its **Security** tab.

        Then, under **Pipeline permissions**, **+** and the pipeline.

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

9. **Send the pricing team what they need to finish:**

    - the registry's **Login server**, whole, from section 3;
    - the agent pool's name, from section 6;
    - the server's address and the three databases' names, from section 8;
    - each app's name, resource group and address, from section 10;
    - the role's name, if you made one in section 11, step 7;
    - the service connections' names, if they aren't `haute-azure` and `haute-azure-dev`.

## 13. The project's settings and the tables

*The pricing team does this section, once IT has sent the list at the end of section 12 and the workbench's form and pricing calculation are built ([Building the Workbench](../building-the-workbench/index.md)).*

1. **Fill in the project's two files**, on a branch:

    | What | Where it goes |
    |---|---|
    | The registry's login server, then `/` and a name for your images, such as `pricing` | `registry` in `[deploy.container]` in `haute.toml` ([The image](targets/azure-container-apps.md#the-image)) |
    | Each app's name and resource group | `container_app` and `resource_group` in `[workbench.app.dev]`, `[workbench.app.staging]` and `[workbench.app.prod]` in `haute.toml` ([The apps](targets/azure-container-apps.md#the-apps)) |
    | `QUOTES_IDENTITY_CLIENT_ID`. That is the name of the variable, not the ID it holds | `client_id_env` in each `[workbench.store.<environment>]` in `haute.toml` |
    | The role's name, only if some underwriters may not change quotes | `edit_role` in `[workbench.app]` in `haute.toml` |
    | The agent pool's name | `runner` in `[ci]` in `haute.toml` |
    | The service connections' names, only if they aren't `haute-azure` and `haute-azure-dev` | `service_connection` in `[ci]`, and in `[ci.dev]` for the dev app's, in `haute.toml` |
    | The server's address and each database's name | `server` and `database` in `[dev]`, `[staging]` and `[prod]` in `connections.toml` ([On your machine](database/quote-store.md#on-your-machine)) |

    `haute init` doesn't write `client_id_env`, `edit_role` or `runner`: add those lines yourself.

    ??? example "What the two files look like, filled in"
        These are only the lines you change or add. In `haute.toml`:

        ```toml
        [deploy.container]
        registry = "contosopricing-a1b2c3d4.azurecr.io/pricing"

        [ci]
        runner = "pricing-linux"

        [workbench.app]
        edit_role = "Quotes.Edit"          # only if some underwriters may not change quotes

        [workbench.app.staging]            # and the same for dev and prod
        resource_group = "pricing-rg"
        container_app = "marine-staging"

        [workbench.store.staging]          # and the same for dev and prod
        client_id_env = "QUOTES_IDENTITY_CLIENT_ID"
        ```

        In `connections.toml`:

        ```toml
        [staging]                          # and the same for dev and prod
        server = "tcp:<host>,1433"
        database = "marine_staging"
        ```

2. **Update the pipeline file.** Run `haute ci update`, which copies `[ci]` and `[ci.dev]` into `azure-pipelines.yml`.

3. **Bring in the package lock, if your computers can't run uv.** The steps after this need it: until you install from the lock, your computer has no SQL Server driver. The first pull request's checks need it too.

    1. Open the Git panel. If it says **Not signed in to Azure DevOps pipelines**, press **Sign in** ([Signing in to Azure DevOps pipelines](../building-models/versions.md#signing-in-to-azure-devops-pipelines)).
    2. Press **Commit**, then **Push**. Once your push has landed, Push starts the pipeline's **Package lock** run on your branch and says so. If the run waits for permission to use the agent pool, IT allows it (section 12, step 8). If Push says it brought the package lock in, a run of section 1's had already made it: go to step 4.
    3. When the run has finished, press **Push** again. The run shows as failed when it made a lock: that is how it says your branch didn't hold the lock yet. Push brings in `uv.lock` and `requirements.lock.txt`, commits them and pushes them. It then starts one more run, which finds the lock as it should be and passes. With a fresh machine for each job, each of the two runs waits some minutes for its machine first ([A fresh machine for each job](#a-fresh-machine-for-each-job)).
    4. Install from the lock on your computer ([When uv itself is barred](../getting-started/installing-haute.md#when-uv-itself-is-barred)).

    If Push says anything else, see [Bringing the lock in](../deployment/ci/azure-devops.md#bringing-the-lock-in).

4. **Make the tables**, in all three databases. A release whose database has no tables can open no quote, and its run fails ([When the tables don't fit the release](database/changes.md#when-the-tables-dont-fit-the-release)).

    1. Open **Schema** in the editor and choose `dev` in **Database**. Your browser may open for you to sign in to the database, and Schema says **Checking** while it waits. If it can't connect, the database's owners haven't given you access yet (section 8, step 3), or your computer isn't on your company's network.
    2. Press **Export SQL** and download the script. The same script does for all three databases.
    3. Run it on each database. Open SQL Server Management Studio, or Visual Studio Code's SQL Server extension, and connect to the server's address with your work account. Choose the database, open the script and run it. Where the database's owners run your SQL, send them the script.
    4. Back in **Schema**, choose each environment in **Database** and press **Refresh**. Every field says **Matches**.

5. **Try the app on your machine.** Run `haute app serve`. It opens your browser for you to sign in to the database, and then the app, on `dev`'s database ([Trying the app on your machine](index.md#trying-the-app-on-your-machine)).

6. **Commit and push your branch**, with `haute.toml`, `connections.toml` and `azure-pipelines.yml` in it. Merging it is the first release, in the next section.

## 14. The first release

*The pricing team does this section.*

1. **Open a pull request into `main`.** Its run checks the project. Watch it in Azure DevOps, under **Pipelines**, and wait for it to pass.
2. **Merge it.** The merge starts another run, which builds the image, pushes it, puts it on the staging app and checks it. Its impact report says there is nothing to compare yet, since production has no release.
3. **Check staging.** Open the staging app's address, sign in as an underwriter would, and save a quote.
4. **Release to production.** On the same run's page, choose **Run stage** on its **Staging → Production** stage, then **Run** ([Releasing](ci/azure-devops.md#releasing)).
5. **Check production.** Open the production app's address and sign in. If you use a role for changing quotes, sign in once as someone who has it and once as someone who doesn't: the first can change a quote, and the second can only read it.
6. **Try a branch on the dev app.** Choose **Run pipeline**, pick the branch and tick **Deploy this branch to the dev app**, then **Next: Resources** and **Run** ([Trying a branch on the dev app](releasing.md#trying-a-branch-on-the-dev-app)). The branch must hold section 13's settings: merge `main` into one made before them. Then open the dev app's address.

**You are finished when** all three apps open and save a quote, and the date each sign-in secret expires is in someone's calendar.

### If something goes wrong

Find what you see, and go back to the step. After fixing it, run the failed stage again.

| What you see | Where to look |
|---|---|
| The run waits for permission to use something | Section 12, step 8, for what it names |
| The run never starts, because no agent takes it | `runner` in `haute.toml` is the pool's name, and `haute ci update` was run after setting it (section 13). On a machine you keep, the agent is **Online** (section 6). On a pool of fresh machines, each job waits some minutes for its machine before it starts ([A fresh machine for each job](#a-fresh-machine-for-each-job)) |
| "Version spec ... did not match any version in Agent.ToolsDirectory" | The agent doesn't have the project's Python. On a machine you keep: section 6, step 5. On a pool of fresh machines, see which versions its image has ([A fresh machine for each job](#a-fresh-machine-for-each-job), step 4) |
| `uv sync` fails because there is no `uv.lock` | The package lock: section 13, step 3 |
| **Lock file and ruff checks** fails, saying the lock is missing or out of date | The package lock: section 13, step 3 |
| A download is refused, or times out | The agents can't reach the host it names: section 2, step 4 |
| A test or a test quote fails in **Validate** | Your project. Fix it on the branch and push again |
| The run can't sign in to Azure, or can't push the image | Section 12, steps 1 and 3 |
| The new release never starts, and the run fails after ten minutes | The app's registry (section 10, step 3), its identity's role on the registry (section 7, step 2), or port 443 to the registry (section 2, step 2) |
| The check can't sign in to the app. The run says "The revision's health check was not answered ... (last answer: HTTP 403)" | Section 12, step 5 |
| Azure gives the check no sign-in for the app. The run says "Azure could not give CI's sign-in a token for the app ... is not assigned to a role for the application ..." | The identity's role and its admin consent: section 12, step 5 |
| The quotes are closed, and the run names a table or a column | The tables: section 13, step 4 |
| The quotes are closed, and the run names a permission | The app's database user: section 8, step 2 |
| The quotes are closed because the database could not be reached, or refused the sign-in | The app's variables (section 9), its database user (section 8, step 2), or the way to the database (section 2, step 2) |
| Your browser can't find the app's address | The DNS zone (section 9, step 3), or how your computer reaches it (section 2, step 5) |
| Your browser finds the address, but nothing answers | Section 2, step 2 |
| Signing in asks for an administrator's approval | Section 11, step 6 |
| You can read quotes but not change them | You need the role: section 11, step 7 |

What a failed release leaves running is on [Releasing](releasing.md#rolling-out).

---

## Afterwards

[What your IT team looks after](targets/azure-container-apps.md#what-your-it-team-looks-after) lists what needs upkeep. From then on, [Releasing](releasing.md) covers each release.

A build machine you keep holds on to every image it builds, so clear old ones from time to time, or its disk fills ([What an agent of your own keeps](../deployment/ci/azure-devops.md#what-an-agent-of-your-own-keeps)).

### Renewing a sign-in secret

Do this before the secret expires. For each registration:

=== "Browser"

    1. Make a new secret, as in [section 11](#11-underwriters-sign-in), step 4.
    2. In each app that uses the registration, **Security** → **Authentication** → the Microsoft provider's **Edit**. Enter the new secret's **Value**, and **Save**.
    3. Restart each of those apps, so that it is using the new secret before the old one goes: **App** → **Revisions and replicas**, the revision listed under **Active revisions**, then **Restart revision** and **Continue**.
    4. Sign in to each app in a private browser window.
    5. Delete the old secret, under the registration's **Certificates & secrets**.
    6. Close every private window, and sign in to each app in a new one.

=== "Terminal"

    1. Run [section 11](#11-underwriters-sign-in)'s steps 4 and 5 again, in one shell.
    2. Run the first block of [section 12](#12-azure-devops), step 5 again. Section 11's step 5 resets each app's list of allowed applications, which takes the pipeline off it. Without this, the next release's check can't sign in.
    3. Sign in to each app in a private browser window.
    4. Delete the old secrets, which leaves each registration the one made last:

        ```bash
        for NAME in marine-sign-in marine-dev-sign-in; do
          APP_ID=$(az ad app list --display-name $NAME --query "[?displayName=='$NAME'].appId" --output tsv)
          for KEY_ID in $(az ad app credential list --id $APP_ID --query "sort_by(@, &startDateTime)[:-1].keyId" --output tsv); do
            az ad app credential delete --id $APP_ID --key-id $KEY_ID
          done
          az ad app credential list --id $APP_ID --query "[].{name:displayName, expires:endDateTime}" --output table
        done
        ```

        It deletes nothing unless exactly one registration has the name. If it stops with "expected one argument", none has: use the names you gave yours in section 11. If it stops with "unrecognized arguments", more than one has: use the Browser tab, and delete the old secret in the registration whose **Application (client) ID** the app's Microsoft provider holds.

    5. Close every private window, and sign in to each app in a new one.

An app that refuses that last sign-in, stopping at an error page whose address ends `/.auth/login/aad/callback`, is still using the old secret: an app takes up a changed secret when it restarts ([Microsoft's secrets](https://learn.microsoft.com/azure/container-apps/manage-secrets)). Restart it, and sign in again:

=== "Browser"

    Do step 3 again for that app.

=== "Terminal"

    ```bash
    for APP in marine-dev marine-staging marine; do
      az containerapp revision restart --resource-group $RG --name $APP \
        --revision $(az containerapp show --resource-group $RG --name $APP --query properties.latestReadyRevisionName --output tsv)
    done
    ```

An app that still refuses after its restart was never given the new secret: start again from step 1.

### Adding another workbench

The shared pieces are already there, so you only make what belongs to the new workbench. Give it a name of its own, and use it wherever these steps say `marine`.

1. Do section 1.
2. Skip sections 2 to 6, except for what the new project needs of its own:
    - its Python version on a build machine you keep (section 6, step 5);
    - if a firewall limits the apps, the hosts its Imports reach (section 2, step 3);
    - if a firewall limits the build agents, its Databricks workspace's host, its base image's registry if that differs, and the hosts its Python comes from (section 2, step 4).
3. Do sections 7 and 8.
4. Skip section 9, and make all three apps in section 10. In the browser, use section 9's form, choosing `cae-pricing` as the environment.
5. Do sections 11 to 14.

Give each workbench service connections of its own, so one workbench's pipeline has no rights on another's production app. If they share a build machine you keep, anyone who can push a branch to one can still reach the other through it: give each workbench its own agent pool, or use [fresh machines](#a-fresh-machine-for-each-job). An Azure DevOps project for each workbench keeps everything in section 12 apart. If two share a project, their connections need different names, which go in `haute.toml` (section 13, step 1), and both pipelines use the same three Azure DevOps environments.

## If your setup is different

The steps above are the usual route. Each of these changes part of it. Read the ones that apply before you start.

### Leaving the dev app until later

Nothing in the first release needs the dev app. To leave it, skip `id-marine-dev`, `marine-dev`, `marine-dev-sign-in`, `haute-azure-dev` and the Azure DevOps environment `dev`. In the **Terminal** commands, take the lines and names for dev out. Leave the values in `[workbench.app.dev]` in `haute.toml` empty.

Still make the `marine_dev` database, and the pricing team's access to it: they use it from their own computers.

In the browser, section 9 then makes the environment along with `marine-staging`.

### A fresh machine for each job

Microsoft's Managed DevOps Pools makes a build machine for each job and discards it afterwards, so nothing one job does is there for the next ([Microsoft's overview](https://learn.microsoft.com/azure/devops/managed-devops-pools/overview)). It can use the same machine images as Microsoft's own agents, which is what Haute's pipeline is written for, so there is nothing to install. Section 6's steps, and what [Where the jobs run](../deployment/ci/azure-devops.md#where-the-jobs-run) says of an agent of your own, are for a machine you keep: a pool's machines come with several versions of Python already, and keep nothing a job leaves.

**Each job waits while its machine starts.** Microsoft says the wait is anything from a few moments to 15 minutes ([Microsoft's scaling page](https://learn.microsoft.com/azure/devops/managed-devops-pools/configure-scaling)). When a workbench was released through a pool behind a firewall, it was about 4 minutes for each job. A release has several jobs: running one at a time, a merge reached staging in about 32 minutes, against about 8 on a machine you keep. The same page of Microsoft's has standby agents, machines kept ready for the next job. Haute hasn't been run with them.

1. **Get the subscription ready.** [Microsoft's prerequisites](https://learn.microsoft.com/azure/devops/managed-devops-pools/prerequisites) lists what a pool needs. It says which rights you need in Azure and in Azure DevOps, and that the Azure DevOps organisation must be connected to Microsoft Entra ID. Two things on it are easy to miss:

    - **Two resource providers.** Register them on the subscription, in a terminal or Cloud Shell:

        ```bash
        az provider register --namespace Microsoft.DevOpsInfrastructure
        az provider register --namespace Microsoft.DevCenter
        ```

    - **Quota.** Pools have a quota of their own, for each region and each family of machine sizes, and a subscription can start with none. In the portal, search for **Quotas**, choose **Managed DevOps Pools**, and set the subscription and region yourself: the page can open on another subscription. The pool's default size, `Standard D2ads v5`, has 2 cores and counts under **Standard DADSv5 Family vCPUs**. If the limit is less than 2 cores for each machine you want running at once, choose **Request adjustment**, give the new limit and **Submit**. A request can be granted in about a minute. Microsoft's page says what to do when one isn't.

2. **Give the pool a subnet of its own.** No other pool or resource can use a subnet that is delegated to a pool ([Microsoft's networking page](https://learn.microsoft.com/azure/devops/managed-devops-pools/configure-networking)). If nothing is in `snet-build-agents`, use it. If something is, such as a machine you keep or a private endpoint, make another subnet for the pool in the same virtual network. It needs an address for each machine that runs at once.

    The pool's subnet is the build agents' subnet in section 2. Do for it what that section does for the build agents, with its name wherever a step or a command says `snet-build-agents`: the rows from the build agents in step 2, if your company blocks traffic inside its network, and steps 4 and 5.

    Then delegate the subnet to `Microsoft.DevOpsInfrastructure/pools`, and give Microsoft's pool service the two roles its page asks for on the virtual network: **Reader** and **Network Contributor**, for the principal named `DevOpsInfrastructure`.

    === "Browser"

        Follow [Microsoft's networking page](https://learn.microsoft.com/azure/devops/managed-devops-pools/configure-networking), which shows the portal's steps for the delegation and for the roles.

    === "Terminal"

        ```bash
        POOL_SUBNET=snet-build-agents   # or the subnet you made for the pool
        az network vnet subnet update --resource-group $VNET_RG --vnet-name $VNET --name $POOL_SUBNET \
          --delegations Microsoft.DevOpsInfrastructure/pools --output none
        POOLS_ID=$(az ad sp list --filter "displayName eq 'DevOpsInfrastructure'" --query '[0].id' --output tsv)
        VNET_ID=$(az network vnet show --resource-group $VNET_RG --name $VNET --query id --output tsv)
        for ROLE in Reader "Network Contributor"; do
          az role assignment create --assignee-object-id $POOLS_ID --assignee-principal-type ServicePrincipal \
            --role "$ROLE" --scope $VNET_ID --output none
        done
        ```

3. **Make the pool**, in place of section 6's steps. In the Azure portal, search for **Managed DevOps Pools** and choose **Create**. [Microsoft's quickstart](https://learn.microsoft.com/azure/devops/managed-devops-pools/quickstart-azure-portal) goes through the form. Several of its settings start on a value that is wrong here, so check each tab:

    | Tab | What to set |
    |---|---|
    | **Basics** | **Location**: your virtual network's region. Your Azure DevOps organisation. **Maximum agents**: the most machines the pool runs at once. Each needs an address in the subnet, and quota for its cores |
    | **Images** | The list starts with a plain `Ubuntu Server 24.04 LTS` image, which isn't an Azure Pipelines image. Choose **Add from Image Library**, tick `Azure Pipelines - Ubuntu 24.04` on the **Azure Pipelines Images** tab, and **Add**. Then remove the plain image with its bin icon: until you do, it stays the **Default** |
    | **Scaling** | **Agent state** starts as **Fresh agent every time**. Leave it |
    | **Networking** | It starts as **Isolated virtual network**, which is outside your network and its firewall. Choose **Agents injected into existing virtual network**, then **Configure**, and choose your virtual network and the pool's subnet. Check the subnet: the pane can offer another one |
    | **Security** | **Add pool to all projects** starts as **Yes**, which gives the pool to every project of the organisation. To keep it to one, choose **No** and the project |

    Microsoft's quickstart also has you choose a dev center project. If the form has no such field, carry on: a pool made without one runs Haute's jobs.

    Then **Review + create** and **Create**.

    Section 6's check doesn't fit this pool: none of its agents is online until a job asks for a machine. Check that the pool is listed in Azure DevOps, under **Project settings** → **Agent pools**.

4. **Open the firewall, if one limits where the agents can go.** Allow what section 2, step 4 lists, and the hosts on Microsoft's networking page. On a pool behind a firewall that filtered by host name:

    - Before it took a job, each new machine asked for Microsoft's pool service (`*.prod.manageddevops.microsoft.com` and `*.queue.core.windows.net`), for Azure DevOps, and for the three package sources in section 2's table.
    - Nothing went through the firewall but HTTP on port 80 and HTTPS on port 443.
    - **`md-*.blob.storage.azure.net`**, which Microsoft lists for a pool with a data disk, was asked for by every machine of a pool without one. `*.blob.core.windows.net` doesn't cover it. With it refused, the jobs ran all the same. With it allowed, in the one run that tried it, the six jobs' waits had a median of about 2 and a half minutes, against about 4. A firewall that takes `*` only at the start of a name needs `*.blob.storage.azure.net`.
    - **The image's Python.** Microsoft's [list of the image's contents](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md) names the versions of Python it comes with, but a pool's image can be older than that list. The one Haute was run on had a version the list no longer named, and lacked the list's newest. To see what yours has, give step 5's pipeline the command `ls "$AGENT_TOOLSDIRECTORY/Python"`. Haute hasn't been run on a pool whose image lacks the project's version.
    - **Three of GitHub's hosts** were asked for, although the pipeline runs on Azure DevOps and the image had the project's Python: `github.com` and `release-assets.githubusercontent.com` in the jobs that build the release, and `raw.githubusercontent.com` in the jobs that use the Azure CLI. In the first, `haute app build` looks for the exact Python version of the app's base image. When the machine's copy is another version, uv downloads that one: from `releases.astral.sh`, or from GitHub when that is refused. With `releases.astral.sh` and all three GitHub hosts refused it carried on with the machine's copy. One release to the dev app went through that way, for a project on Python 3.14.

5. **Run a command on a fresh machine.** You can't sign in to one, so a check that says to run a command on a build agent, such as section 9's, runs as a step of a small pipeline. Save this as a file in a repository of the Azure DevOps project, with the command as its last line:

    ```yaml
    trigger: none
    pr: none

    pool:
      name: <agent pool>

    steps:
      - checkout: none
      - script: nslookup check.<default domain>
    ```

    Commit the file and push it, on any branch. Then make a pipeline from it, let that pipeline use the pool, and run it. Without the permission, the run waits and never starts.

    === "Browser"

        Use a repository with no `azure-pipelines.yml` at the root of its default branch. In one that has it, **New pipeline** opens that file and offers no other: use the Terminal pane there, which names the file.

        1. **Pipelines** → **New pipeline** → **Azure Repos Git** → the repository → **Existing Azure Pipelines YAML file**. Choose the file's **Branch**, then its **Path** from the list, and **Continue**.
        2. Choose **Run**. The run stops with "This pipeline needs permission to access a resource before this run can continue". Choose **View**, then **Permit**, and **Permit** again. That lets this pipeline use the pool and nothing else.

    === "Terminal"

        Run the lines at the start of [section 12](#12-azure-devops)'s Terminal pane first, for `ADO` and `ADO_URL`. Then:

        ```bash
        CHECK_ID=$(az pipelines create --name pool-check --repository <repository> --repository-type tfsgit \
          --branch <branch> --yml-path <file> --skip-first-run true --query id --output tsv)
        QUEUE_ID=$(az pipelines queue list --queue-name <agent pool> --query '[0].id' --output tsv)
        az rest --method patch --resource $ADO --output none \
          --url "$ADO_URL/_apis/pipelines/pipelinePermissions/queue/$QUEUE_ID?api-version=7.1-preview.1" \
          --body "{\"pipelines\": [{\"id\": $CHECK_ID, \"authorized\": true}]}"
        az pipelines run --id $CHECK_ID --branch <branch> --output none
        ```

    When the run has finished, open its **Job** in Azure DevOps, and the step **CmdLine**: its log has the command's answer.

6. **Give the pool's name where later sections ask for the agent pool's:** in section 12, step 8, and as `runner` in section 13, step 1.

**To move a workbench that already releases from a machine you keep,** make the pool with a subnet of its own, as above. Then let the pipeline use the new pool (section 12, step 8), set `runner` in `haute.toml` to the pool's name, run `haute ci update`, and commit, push and merge as for any change. The old pool and its machine stay as they are until you remove them.

### A Container Apps environment you already have

It can hold Haute's apps if all of these are true. None of the first three can be changed once an environment is made, so if one is wrong, make a new environment:

- its **Virtual IP** is **Internal**;
- its type is **Workload profiles**;
- it is on a network that reaches the registry's private endpoint and the databases, and that the build agents and people's computers reach;
- its logs go to a Log Analytics workspace. This one you can change: see step 4 below.

=== "Browser"

    Its **Overview** shows **Environment type** **Workload profiles**, and its **Settings** → **Networking** shows **Virtual IP** **Internal**.

=== "Terminal"

    ```bash
    az containerapp env show --resource-group <its resource group> --name <environment> \
      --query "{workloadProfiles:properties.workloadProfiles[].name, internal:properties.vnetConfiguration.internal}" --output json
    ```

    Expect a workload profile, such as `Consumption`, and `internal` `true`.

Then, in place of the usual route:

1. In section 2, use its subnet as the apps' subnet, and don't make one.
2. In section 9, skip step 1, and make all three apps in section 10, choosing this environment. If it is in another resource group than the apps, make them in the browser: the **Terminal** commands look for it in `$RG`.
3. Do section 9's steps 2 and 3 unless its domain already has a DNS zone. In the browser, do them once the first app is made, since the domain is part of its address.
4. If its logs don't go to a workspace, ask its owner, then set where they go. In the portal, open the environment, **Monitoring** → **Logging options**, choose **Azure Monitor** and **Save**. In a terminal, run `az containerapp env update --resource-group <its resource group> --name <environment> --logs-destination azure-monitor`. Then do section 9, step 4.

### One database for all three environments

The three environments can share a database, each in a SQL schema of its own. In section 8, make one database and three schemas. Where the steps say `dbo`, use each environment's schema. In section 9, add a fifth variable to each app, `HAUTE_STORE_SCHEMA`, which names its schema. In section 13:

- fill in `schema` beside `server` and `database` in `connections.toml`;
- export the SQL once for each environment, choosing each in **Database**, because each schema needs a script of its own ([Changing an environment's tables](database/changes.md#changing-an-environments-tables)).

### System-assigned identities

Section 7 makes identities apart from the apps. If your company requires each app's own, system-assigned identity instead, work in the browser, in this order:

1. Skip section 7, and in section 8 leave step 2 until the apps exist.
2. In sections 9 and 10, leave out `QUOTES_IDENTITY_CLIENT_ID`.
3. In section 10, step 2, choose **System assigned**, set **Status** to **On**, **Save** and **Yes**.
4. Give each app's identity **AcrPull** on the registry, as section 7, step 2 does.
5. In section 10, step 3, use `--identity system`.
6. Now do section 8, step 2. Each user has its app's name, such as `marine-staging`, not an identity's.
7. In section 13, leave out `client_id_env`.

### Bicep, Terraform or other templates

You can build all of this with templates of your own. These are the settings to keep:

| Setting | Must be | Otherwise |
|---|---|---|
| Replicas, on each app | At most 1 | Two underwriters can edit the same quote at once. Nothing warns you |
| Revision mode, on each app | Single | A release is refused |
| Ingress, on each app | `external`, which the portal calls **Limited to VNet**, on port 8080, over HTTPS alone | People and the pipeline can't reach the app, or can't sign in |
| Registry, on each app | Pulls as the app's own identity | A new release never starts |
| `HAUTE_ENVIRONMENT` | `dev`, `staging` or `prod` | `production` is the Azure DevOps environment's name, not this value |
| The Container Apps environment | Internal, of the workload profiles type | Neither can be changed once it is made |
| Its private DNS zone | A wildcard record, `*`, as well as `@` | The pipeline can't reach a new release at its own address |
| The sign-in registrations | ID tokens on, and version 2 access tokens | People, or the pipeline, can't sign in |
| Allowed client applications, on each app | Its own registration and its pipeline identity, and no others | With no list, the app accepts any application |
| `haute-azure` | A Branch control check for `refs/heads/main` alone | Any branch's run could change production |

**From the first release on, the pipeline changes three things on each app:** its image, its revision suffix, and the tags `haute-image`, `haute-release` and `haute-commit`. Have your template leave those as they are. One that sets the image again puts Microsoft's sample back in place of the running release.
