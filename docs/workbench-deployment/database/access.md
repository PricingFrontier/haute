# Database Access

Who signs in to each environment's database, and what the database's owners set up so the app can.

---

## What the database's owners set up

Your database's owners set up, once, for each hosted environment's database:

| What | Why |
|---|---|
| A database user for the app's sign-in, allowed to read, insert and change `quote_details`, to read, insert and delete in the form's other tables, and to read and insert in `haute_activity` | The app checks each as it starts, and refuses whatever needs one it lacks, naming each, until it has them |
| A way through from the app to the server: on Azure SQL Database, a private endpoint the Container Apps environment's network reaches, or a firewall rule for the environment's outbound address; on a Managed Instance, a route to its subnet ([Azure SQL Managed Instance](#azure-sql-managed-instance)) | The server refuses an address it has not been told of |

On Azure SQL, the user for a Container App's system-assigned managed identity takes the app's name, and a Microsoft Entra ID administrator of the server makes it in each database:

```sql
CREATE USER [motor-staging] FROM EXTERNAL PROVIDER;
GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO [motor-staging];
```

A user-assigned identity's user takes the identity's name instead. Name the variable that holds its client ID in `client_id_env`, and set that variable on the app:

```toml
[workbench.store.staging]
provider = "sqlserver"
auth = "managed-identity"
client_id_env = "QUOTES_IDENTITY_CLIENT_ID"
```

## Signing in on Azure

On Azure, nobody need hold a database password. The hosted app signs in with its managed identity, and each of your team with their own Microsoft Entra ID account. Your IT team can then turn on **Microsoft Entra-only authentication** on the server, which switches database logins off, and `password` with them.

| Who | Signs in to the database | With |
|---|---|---|
| The hosted app | As itself | `auth = "managed-identity"` in each hosted environment ([Environments](quote-store.md#environments)) |
| You, in the editor and `haute app serve` | As yourself | `auth = "entra"` in `connections.toml` ([On your machine](quote-store.md#on-your-machine)) |
| Underwriters | Never | They sign in to the app ([Signing underwriters in](../targets/azure-container-apps.md#signing-underwriters-in)), which reads and writes their quotes as itself |
| CI | Never | The packaged app test runs on a throwaway database of its own, and a rollout and the impact report reach the apps, not their databases |

- **A user-assigned identity** is made by your IT team apart from the app, so it can be given its database user before the app exists, and is kept when the app is made again. Either kind of identity works.
- **Your team's own access** is simplest given to a Microsoft Entra ID group rather than to each person: `CREATE USER [Pricing Analysts] FROM EXTERNAL PROVIDER;`. On `dev`, give it what the app's user needs (above). On staging and production, if you compare your schema with them in **Schema**, give it read access to their tables. The database's owners run the schema's SQL ([Database Changes](changes.md)).
- **Your machine must reach the server**, as the app does: a server inside your company's network is reached over that network or its VPN.

## Azure SQL Managed Instance

A Managed Instance is reached differently from an Azure SQL Database. Confirm these with your IT team, who manage the instance:

- **No firewall rules.** The instance sits in a subnet of your network, so the Container Apps environment must be on a network that reaches it: the same network, one peered with it or joined to it by a VPN gateway, or a private endpoint into it. An environment's network is chosen when the environment is made. The subnet's network security group must let the environment in on port 1433.
- **Its address.** `HAUTE_STORE_SERVER` names the instance as SQL Server's own clients do, `tcp:<instance>.<dns-zone>.database.windows.net,1433`. Its public endpoint, which most companies leave switched off, is `tcp:<instance>.public.<dns-zone>.database.windows.net,3342`.
- **Directory Readers.** The instance's own identity needs the Directory Readers role in Microsoft Entra ID, or the Microsoft Graph permissions it stands for, to find the app's identity when `CREATE USER ... FROM EXTERNAL PROVIDER` runs.
- **Logins.** `CREATE USER ... FROM EXTERNAL PROVIDER` works as on Azure SQL Database. A Managed Instance also takes Microsoft Entra ID logins on the server, `CREATE LOGIN [motor-staging] FROM EXTERNAL PROVIDER;`, with a user made from the login in each database, `CREATE USER [motor-staging] FROM LOGIN [motor-staging];`.
