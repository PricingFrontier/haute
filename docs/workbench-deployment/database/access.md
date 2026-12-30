# Database Access

Who signs in to each environment's database, and what the database's owners set up so the app can.

---

## Signing in on Azure

On Azure, nobody need hold a database password. The hosted app signs in with its managed identity, and each of your team with their own Microsoft Entra ID account. Your IT team can then turn on **Microsoft Entra-only authentication** on the server. That switches database logins off, so `auth = "password"` no longer works.

| Who | Signs in to the database | With |
|---|---|---|
| The hosted app | As itself | `auth = "managed-identity"` in each hosted environment ([Environments](quote-store.md#environments)) |
| You, in the editor and `haute app serve` | As yourself | `auth = "entra"` in `connections.toml` ([On your machine](quote-store.md#on-your-machine)) |
| Underwriters | Never | They sign in to the app ([Signing underwriters in](../targets/azure-container-apps.md#signing-underwriters-in)), which reads and writes their quotes as itself |
| CI | Never | The packaged app test runs on a throwaway database of its own, and a rollout and the impact report reach the apps, not their databases |

- **A user-assigned identity** is made by your IT team apart from the app, so it can be given its database user before the app exists, and is kept when the app is made again. Either kind of identity works.

- **Your team's own access** is simplest given to a Microsoft Entra ID group rather than to each person: `CREATE USER [Pricing Analysts] FROM EXTERNAL PROVIDER WITH DEFAULT_SCHEMA = dbo;`. A group has no default schema unless it is given one, and without it SQL Server refuses the schema's SQL from a member of the group, naming a schema after them. An environment in a schema of its own takes that schema in place of `dbo`. Give the group:
    - **on `dev`:** what the app's user needs ([What the database's owners set up](#what-the-databases-owners-set-up));
    - **on staging and production:** read access to their tables, to compare your schema with them in **Schema**;
    - **on every database:** the right to create and change its tables, since your team runs the schema's SQL ([Database Changes](changes.md)).

    If someone else runs that SQL for you, the group needs only the first two.

- **Your machine must reach the server**, as the app does: a server inside your company's network is reached over that network or its VPN.

## What the database's owners set up

Once, for each hosted environment's database:

| What | Why |
|---|---|
| A database user for the app's sign-in, with the permissions below | The app checks each permission as it starts. Until it has them all, it refuses whatever needs a missing one, and names each one it lacks |
| A way through from the app to the server: on Azure SQL Database, a private endpoint the Container Apps environment's network reaches, or a firewall rule for the environment's outbound address; on a Managed Instance, a route to its subnet ([Azure SQL Managed Instance](#azure-sql-managed-instance)). With the Redirect connection policy, a private endpoint to Azure SQL Database needs TCP ports 1433 to 65535 to the endpoint's network. With a private endpoint and no public access, the server's **Public network access** is also set to **Disabled**, since adding the endpoint leaves it on ([Microsoft's Private Link for Azure SQL Database](https://learn.microsoft.com/azure/azure-sql/database/private-endpoint-overview)) | The server refuses an address it has not been told of |

The app's user needs:

| On | To |
|---|---|
| `quote_details` | read, insert and change |
| The form's other tables | read, insert, change and delete |
| `haute_activity` | read and insert |
| A table that holds quotes and your form no longer has | read |
| On SQL Server and Azure SQL, the schema the tables are in | see every table in it: `VIEW DEFINITION`, or `SELECT` on the whole schema |

On Azure SQL, the user for a Container App's system-assigned managed identity takes the app's name, and a Microsoft Entra ID administrator of the server makes it in each database:

```sql
CREATE USER [marine-staging] FROM EXTERNAL PROVIDER;
GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO [marine-staging];
```

This grant is on the whole schema, so it gives more than the table above lists. It covers the tables your form adds later, and the ones it no longer has.

A user-assigned identity's user takes the identity's name instead. Two more things are then needed outside the database: in `haute.toml`, `client_id_env` names the variable that holds the identity's client ID, and your IT team sets that variable on the app:

```toml
[workbench.store.staging]
provider = "sqlserver"
auth = "managed-identity"
client_id_env = "QUOTES_IDENTITY_CLIENT_ID"
```

## Azure SQL Managed Instance

A Managed Instance is reached differently from an Azure SQL Database. Confirm these with your IT team, who manage the instance:

- **No firewall rules.** The instance sits in a subnet of your network, so the Container Apps environment must be on a network that reaches it: the same network, one peered with it or joined to it by a VPN gateway, or a private endpoint into it. An environment's network is chosen when the environment is made. At the instance's VNet-local endpoint, its address inside your network, the network security group on the instance's subnet must let the environment's subnet in on TCP port 1433, to the instance's whole subnet: that is all either connection type needs ([Microsoft's connection types](https://learn.microsoft.com/azure/azure-sql/managed-instance/connection-types-overview)). Through a private endpoint, the environment reaches the endpoint's address on port 1433 ([Microsoft's private endpoints](https://learn.microsoft.com/azure/azure-sql/managed-instance/private-endpoint-overview)).
- **Its address.** `HAUTE_STORE_SERVER` names the instance's VNet-local endpoint as SQL Server's own clients do, `tcp:<instance>.<dns-zone>.database.windows.net,1433`. Its public endpoint, which most companies leave switched off, is `tcp:<instance>.public.<dns-zone>.database.windows.net,3342`.
- **Its identity, with Directory Readers.** The instance needs a managed identity of its own, holding the Directory Readers role in Microsoft Entra ID or the Microsoft Graph permissions it stands for, to find the app's identity when `CREATE USER ... FROM EXTERNAL PROVIDER` runs. An instance made from the Azure CLI or a template has no identity unless one is asked for: `az sql mi update --assign-identity` gives it a system-assigned one. Without an identity, `CREATE USER` fails with "Server identity is not configured"; with one that holds neither, with "Server identity does not have Azure Active Directory Readers permission".
- **Reads that don't wait for saves.** A new Azure SQL Database has the setting `READ_COMMITTED_SNAPSHOT` on. Check an instance's database with `SELECT is_read_committed_snapshot_on FROM sys.databases WHERE name = DB_NAME();`. While it is 0, the app works, but the Quotes page waits for any save under way. `ALTER DATABASE CURRENT SET READ_COMMITTED_SNAPSHOT ON;` turns it on: run it before the app starts, as it waits until nothing else is connected.
- **Logins.** `CREATE USER ... FROM EXTERNAL PROVIDER` works as on Azure SQL Database. A Managed Instance also takes Microsoft Entra ID logins on the server, `CREATE LOGIN [marine-staging] FROM EXTERNAL PROVIDER;`, with a user made from the login in each database, `CREATE USER [marine-staging] FROM LOGIN [marine-staging];`.
