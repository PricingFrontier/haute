# Setting Up on Azure

Everything a workbench project needs on Azure DevOps, Azure Container Apps and Azure SQL before its first release, in the order to make it. Your IT team does most of it, once. Each step links to the page that explains it.

The examples name the staging app `motor-staging` and the production app `motor`, as `haute.toml`'s examples do: use your own names.

!!! note "On GitHub or GitLab"
    These steps follow a repository on Azure DevOps. On GitHub or GitLab, CI signs in as a
    service principal held in the repository's secrets or variables in place of step 6's
    service connection ([What your IT team sets up](targets/azure-container-apps.md#what-your-it-team-sets-up)),
    and the workflows are set up as [GitHub Actions](ci/github-actions.md) or
    [GitLab](ci/gitlab.md) says.

---

## 1. The project

- Run `haute init` and answer **Workbench** to how the project prices quotes, **Azure DevOps** to where the repository is, **SQL Server** to the database that holds the saved quotes, and **Microsoft Entra ID** to how you sign in to it. It writes `haute.toml`, `connections.toml`, `.env.example` and `azure-pipelines.yml`.
- Push the project to its repository in Azure Repos.

## 2. The registry

- An Azure Container Registry, where each release's image is pushed. Name it in `[deploy.container]` as `registry` ([The image](targets/azure-container-apps.md#the-image)).

## 3. The databases

- **A server**: an Azure SQL logical server with a Microsoft Entra ID administrator, or a Managed Instance ([Azure SQL Managed Instance](database/access.md#azure-sql-managed-instance)). **Microsoft Entra-only authentication** can be on ([Signing in on Azure](database/access.md#signing-in-on-azure)).
- **A database for each environment**: `dev`, `staging` and `prod`. Environments can instead share a database, each in a SQL schema of its own (`HAUTE_STORE_SCHEMA`).
- **A way in** from the apps' Container Apps environment, and from your team's machines to `dev` and to whichever databases they compare in **Schema** ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)).

## 4. The Container Apps environment and the two apps

**The Container Apps environment.** When the database or the registry can only be reached inside your network, make the environment on your network: its network is chosen when it is made. If its apps must have no public address, make it internal, with a private DNS zone for its domain holding a wildcard record and a record for the domain itself, both pointing to the environment's static address. Keep the environment's logs: an incident an underwriter is given has its details only in the app's log.

**Two Container Apps**, one for staging and one for production, each with:

| Setting | Value |
|---|---|
| Image | Any image to start from: the first rollout replaces it |
| Ingress | Enabled and external, which means reachable from outside the Container Apps environment, not necessarily from the internet. Its target port is the `port` in `[deploy.container]` (8080 as `haute init` writes it) |
| Revision mode | Single |
| Identity | A managed identity: its system-assigned one, or a user-assigned one attached to it |
| Registry | **AcrPull** on the registry for that identity, and the registry set on the app to pull with it (`az containerapp registry set --server <registry> --identity system`). Without it a new release never starts |
| Environment variables | `HAUTE_ENVIRONMENT` (`staging` or `prod`), `HAUTE_STORE_SERVER` and `HAUTE_STORE_DATABASE`, and `HAUTE_STORE_SCHEMA` or a user-assigned identity's client ID when you use them ([Where the database is](database/quote-store.md#where-the-database-is)) |
| CPU and memory | Enough for your pipeline's models. An app may scale to zero: its first request then waits while a replica starts |

Name each app and its resource group in `[workbench.app.staging]` and `[workbench.app.prod]` ([The apps](targets/azure-container-apps.md#the-apps)).

## 5. Underwriters' sign-in

One app registration in Microsoft Entra ID signs underwriters in to both apps. It has:

- a redirect URI for each app, `https://<the app's address>/.auth/login/aad/callback`, with ID tokens issued;
- version 2 access tokens (`api.requestedAccessTokenVersion` 2 in its manifest), so that a token CI asks for names the registration's client ID as its audience;
- a client secret, which the apps' built-in authentication holds. It expires, so note the date ([What your IT team looks after](targets/azure-container-apps.md#what-your-it-team-looks-after));
- if you set `edit_role`, that app role, for users and groups, given to the underwriters who quote ([Signing underwriters in](targets/azure-container-apps.md#signing-underwriters-in)).

On each app, turn on built-in authentication with Microsoft as its identity provider:

- the registration's client ID and secret, with the issuer `https://login.microsoftonline.com/<tenant ID>/v2.0`;
- allowed token audiences: the client ID and `api://<client ID>`;
- authentication required, a request without it sent to the sign-in page, and HTTPS only.

## 6. Azure DevOps

- **The service connection** `haute-azure`, signing in by workload identity federation and scoped to the subscription the registry and the apps are in. Its identity has AcrPush and Reader on the registry and Container Apps Contributor on each app, and signs in to each app through its built-in authentication ([Signing in to Azure](../deployment/ci/azure-devops.md#signing-in-to-azure)).
- **Its access to the sign-in registration.** If step 5's registration's enterprise application requires assignment, assign the connection's identity to it too, through Microsoft Graph or PowerShell: without it CI gets no token to check the app. A registration without app roles assigns it the default access role. One with app roles, such as `edit_role`'s, needs a role for applications to assign it, not `edit_role`: CI only prices and reads quotes.
- **The environments** `staging` and `production`, each with an Exclusive lock, and an Approvals check on `production` if someone must approve it ([Setting up](ci/azure-devops.md#setting-up)).
- **The pipeline**, from `azure-pipelines.yml`, with the build validation branch policy on `main`. The editor's Push creates both for anyone allowed to, and says so when it could not ([Step 3](../deployment/ci/azure-devops.md#step-3-create-the-pipeline)).
- **An agent pool of your own** when the registry or the apps can only be reached inside your network ([Where the jobs run](../deployment/ci/azure-devops.md#where-the-jobs-run)).
- **The pipeline's permissions** to use the service connection, both environments and the agent pool: the first run asks for each, or allow them under each one's **Security** settings.

## 7. The databases' users

- In each hosted database, a user for its app's identity, with the privileges the app checks for as it starts ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)).
- Your team's access, best given to a Microsoft Entra ID group ([Signing in on Azure](database/access.md#signing-in-on-azure)).

## 8. Your machine and the tables

- Fill in each server and database in `connections.toml`: `dev` first, and the staging and production databases if you compare your schema with them ([On your machine](database/quote-store.md#on-your-machine)).
- Make the tables before the first release. Open **Schema**, choose `dev` in **Database**, press **Export SQL** and download the script, and have the database's owners run it on `dev`, staging and production. One script serves all three when their tables are in the same SQL schema; an environment with a schema of its own needs its own script ([Changing an environment's tables](database/changes.md#changing-an-environments-tables)). A release whose database lacks its tables opens no quote, and its run fails ([When the tables don't fit the release](database/changes.md#when-the-tables-dont-fit-the-release)).
- `haute app serve` then opens the app on `dev`'s database, signed in as you ([Trying the app on your machine](index.md#trying-the-app-on-your-machine)).

## 9. The first release

- Merge a change to `main`. The run builds the image, pushes it, rolls the staging app out to it and checks it. Its impact report says there is nothing to compare yet, since production has no release.
- Start the production stage from the run's page ([Setting up](ci/azure-devops.md#setting-up)).
- Open each app's address and sign in as an underwriter would.

## 10. A dev app, if you want one

A dev app lets your team try a branch on a hosted app before merging it ([Trying a branch on the dev app](releasing.md#trying-a-branch-on-the-dev-app)):

- A third Container App, `motor-dev`, made as step 4's are, with `HAUTE_ENVIRONMENT` `dev` and `dev`'s database. Add its address as a redirect URI on step 5's registration, and set its built-in authentication as the others'.
- In `dev`'s database, a user for the dev app's identity (step 7).
- The second service connection, a branch control check on `haute-azure`, and the `dev` environment ([A dev app](ci/azure-devops.md#a-dev-app)).
- Name the app and its resource group in `[workbench.app.dev]`, commit, and merge to `main`; then merge `main` into the branches you want to try. The pipeline already holds the dev stage.
