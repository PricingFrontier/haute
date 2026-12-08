# Quote Store

The app keeps quotes in the database of an environment, as your schema's tables: `dev` for `haute app serve` and the dev app, and the hosted apps' own, `staging` and `prod`. This page covers declaring the environments, where their databases are, who signs in to them and how, and reading quotes with SQL. Changing their tables when your schema changes is in [Database Changes](database-changes.md).

---

## Environments

Declare each environment in `haute.toml` by name, with its database's provider. All three are on the database you chose when `haute init` made the project:

| `provider` | Databases |
|---|---|
| `sqlserver` | SQL Server 2019 and later, Azure SQL Database and Azure SQL Managed Instance |
| `postgresql` | PostgreSQL, Azure Database for PostgreSQL, Amazon RDS and Aurora, Cloud SQL and Databricks Lakebase |
| `sqlite` | A file |

A server database also says how the hosted app signs in, `auth`, naming the environment variable that holds each thing it needs, never the value. Where the database is never goes in the file ([Where the database is](#where-the-database-is)).

```toml
[workbench.store.staging]
provider = "sqlserver"
auth = "managed-identity"

[workbench.store.prod]
provider = "sqlserver"
auth = "service-principal"
tenant_id_env = "QUOTES_TENANT_ID"
client_id_env = "QUOTES_CLIENT_ID"
client_secret_env = "QUOTES_CLIENT_SECRET"
```

| `auth` | Signs in with | Names |
|---|---|---|
| `managed-identity` | The app's managed identity, through Microsoft Entra ID | `client_id_env` for a user-assigned identity; none for the system-assigned one |
| `service-principal` | A service principal, through Microsoft Entra ID | `tenant_id_env`, `client_id_env` and `client_secret_env` |
| `password` | A database login | `username_env` and `password_env` |

On `postgresql`, `managed-identity` and `service-principal` also name `username_env`, the role your IT team mapped the identity to.

## Where the database is

The host says which environment the app is, and where its database is, in environment variables on the app:

| Variable | Holds |
|---|---|
| `HAUTE_ENVIRONMENT` | The environment's name |
| `HAUTE_STORE_SERVER` | On a server, the server as SQL Server's or PostgreSQL's own clients take it, such as `tcp:quotes.database.windows.net,1433` or `quotes.postgres.database.azure.com:5432` |
| `HAUTE_STORE_DATABASE` | The database on that server; for `sqlite`, the file's path |
| `HAUTE_STORE_URL` | In place of those two: a whole connection URL, with no sign-in in it |
| `HAUTE_STORE_SCHEMA` | Optional: the SQL schema the tables are in, so environments can share a database |

Install `haute[sqlserver]` or `haute[postgresql]` wherever you build the release: the image installs the versions installed there.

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
| The hosted app | As itself | `auth = "managed-identity"` in each hosted environment ([Environments](#environments)) |
| You, in the editor and `haute app serve` | As yourself | `auth = "entra"` in `connections.toml` ([On your machine](#on-your-machine)) |
| Underwriters | Never | They sign in to the app ([Hosting](hosting.md#signing-underwriters-in)), which reads and writes their quotes as itself |
| CI | Never | The packaged app test runs on a throwaway database of its own, and a rollout and the impact report reach the apps, not their databases |

- **A user-assigned identity** is made by your IT team apart from the app, so it can be given its database user before the app exists, and is kept when the app is made again. Either kind of identity works.
- **Your team's own access** is simplest given to a Microsoft Entra ID group rather than to each person: `CREATE USER [Pricing Analysts] FROM EXTERNAL PROVIDER;`. On `dev`, give it what the app's user needs (above). On staging and production, if you compare your schema with them in **Schema**, give it read access to their tables. The database's owners run the schema's SQL ([Database Changes](database-changes.md)).
- **Your machine must reach the server**, as the app does: a server inside your company's network is reached over that network or its VPN.

## Azure SQL Managed Instance

A Managed Instance is reached differently from an Azure SQL Database. Confirm these with your IT team, who manage the instance:

- **No firewall rules.** The instance sits in a subnet of your network, so the Container Apps environment must be on a network that reaches it: the same network, one peered with it or joined to it by a VPN gateway, or a private endpoint into it. An environment's network is chosen when the environment is made. The subnet's network security group must let the environment in on port 1433.
- **Its address.** `HAUTE_STORE_SERVER` names the instance as SQL Server's own clients do, `tcp:<instance>.<dns-zone>.database.windows.net,1433`. Its public endpoint, which most companies leave switched off, is `tcp:<instance>.public.<dns-zone>.database.windows.net,3342`.
- **Directory Readers.** The instance's own identity needs the Directory Readers role in Microsoft Entra ID, or the Microsoft Graph permissions it stands for, to find the app's identity when `CREATE USER ... FROM EXTERNAL PROVIDER` runs.
- **Logins.** `CREATE USER ... FROM EXTERNAL PROVIDER` works as on Azure SQL Database. A Managed Instance also takes Microsoft Entra ID logins on the server, `CREATE LOGIN [motor-staging] FROM EXTERNAL PROVIDER;`, with a user made from the login in each database, `CREATE USER [motor-staging] FROM LOGIN [motor-staging];`.

## On your machine

The editor and `haute app serve` reach each environment's database through `connections.toml` at the project root. `haute init` writes it with the sign-in you chose, and you commit it, so your team shares it.

Each connection is named as its environment is, and says where the database is and how **you** sign in, by the names of the variables that hold your sign-in. Their values go in your `.env`, which git ignores; `.env.example` names them. Fill in each server and database:

```toml
[dev]
provider = "sqlserver"
server = "tcp:pricing-dev.database.windows.net,1433"
database = "pricing_dev"
auth = "password"
username_env = "HAUTE_DEV_USERNAME"
password_env = "HAUTE_DEV_PASSWORD"
```

| `auth` | Signs in with | Names |
|---|---|---|
| `password` | A database login | `username_env` and `password_env` |
| `entra` | Your own Microsoft Entra ID account, in the browser the first time a connection is made | Nothing on SQL Server; `username_env`, your role, on PostgreSQL |
| `service-principal` | A service principal, through Microsoft Entra ID | `tenant_id_env`, `client_id_env` and `client_secret_env` |

- `schema`, optionally, is the SQL schema the tables are in.
- A `sqlite` connection names only its `database`, the file's path from the project root.
- A password or a connection string written into the file is refused, as is `managed-identity`, which is the hosted app's own.
- The hosted app never reads `connections.toml`.

## An Import's connections

An [Import](../building-the-workbench/imports-and-exports.md)'s connections are in `connections.toml` too, named as the Import names them. Besides the databases above, a connection can be:

- a Databricks SQL warehouse, signed in with the `DATABRICKS_*` variables a Databricks Data Input uses;
- an API, whose `base_url` is the only host the Import reaches, with `headers` naming the variable that holds each header's value.

```toml
[warehouse]
provider = "databricks"
http_path = "/sql/1.0/warehouses/abc123"

[crm]
provider = "http"
base_url = "https://crm.example.com/api"
headers = { Authorization = "HAUTE_CRM_AUTHORIZATION" }
```

The hosted app reads an Import's connection from variables named for it, `<NAME>` being the connection's name in capitals with `-` as `_` (so `policy-db` and `policy_db` can't both be connections):

| Variable | Holds |
|---|---|
| `HAUTE_CONNECTION_<NAME>_URL` | A database's URL with no sign-in in it (`postgresql+psycopg://host/db`), a Databricks warehouse as `databricks://<host>/<http_path>`, or an API's base URL |
| `HAUTE_CONNECTION_<NAME>_USERNAME`, `_PASSWORD` | A database login. Without them the app signs in with its own managed identity |
| `HAUTE_CONNECTION_<NAME>_TOKEN` | A Databricks token, or an API's bearer token |

## Reading quotes with SQL

The app keeps each quote in your schema's own tables, so a report reads them with plain SQL. Each table of the schema is a table of the same name, `quote_details` included, with the schema's columns under their names, its inputs and then its outputs, so an item and its price are one row.

| Schema type | Database type |
|---|---|
| Integer | A 64-bit integer |
| Decimal | A double-precision number |
| Text | Text |
| True/false | A boolean |
| Date | A date |

Every row holds the quote's reference (**quote_reference**, or the name your schema gives it) and **quote_option**. A row of a many-row table holds its index too, under the name you gave it:

- a numbered index: the row's place on its sheet, blank rows counted, or in a table of outputs alone its place in the pricing;
- a typed index: its value;
- a row for each value: the value its row is for.

Read an item and its price from one table, and join tables on the reference and **quote_option**:

```sql
SELECT equipment_type, SUM(final_premium) AS premium
FROM ce_equipment
GROUP BY equipment_type;

SELECT d.broker, SUM(p.total_premium) AS premium
FROM quote_details AS d
JOIN premium AS p ON p.quote_reference = d.quote_reference
                 AND p.quote_option = d.quote_option
WHERE d.stage = 'final'
GROUP BY d.broker;
```

### What the tables hold

A table holds each quote as it was last saved: a save replaces the quote's rows, and the outputs hold the price it was saved with, or none when it was saved unpriced. A value a Show when hid is saved blank, and an output that wasn't a number, such as infinity, is saved empty.

`quote_details` also holds what the app keeps about each quote. The schema shows these under each table, locked:

| Column | Holds |
|---|---|
| **quote_version** | A number every change moves on |
| **saved_at**, **saved_by** | The last save |
| **priced_release** | The release that priced it |
| **source_reference**, **source_option**, **source_relation** | The quote it was made from, and how |
| The handover note | The note, who wrote it and when |

Beside your tables sits `haute_activity`, a row for each thing done to a quote, who did it and when.

!!! note "Gaps in a numbered grid"
    A numbered input grid can have up to 10,000 empty gaps between its stored rows,
    however many rows hold values. Saving or reopening a quote with more gaps is refused,
    and the quote is left unchanged. If a typed business ID was switched to Numbered,
    restore Typed, or migrate its stored keys to consecutive row numbers: large IDs are not
    expanded into enormous grids. Remove excessive empty rows from a new grid before saving
    it.

### Names

Names reach the database as the schema writes them, so the schema refuses a name the database couldn't keep:

- two columns of a table whose names differ only in case;
- a name longer than 63 characters;
- a name starting `haute_`;
- a table named starting `sqlite_`.

Renaming the index renames the database's key column in the script **Export SQL** writes. Renaming any other column adds a new, empty column beside the old one ([Changing an environment's tables](database-changes.md#changing-an-environments-tables)).

### Renaming the quote's reference

A schema that [names the reference](../building-the-workbench/schema.md#naming-the-quotes-reference) **policy_number** holds it under that name in every table and in `haute_activity`. **source_reference** and **source_option** keep their names: they say which quote this one was made from.

In a database that already holds quotes, the columns are renamed in SQL, as every change to its tables is. In the schema pane, **Compare** against the environment marks the reference renamed in every table, and **Export SQL** writes one script that renames it:

- in `quote_details`, in every other table (those the schema no longer has included) and in `haute_activity`;
- keeping every quote, the keys and each table's link to its quote;
- as one transaction: a statement that fails leaves every table as it was.

Views, triggers, procedures and reports of your own that name the old column are yours to check: SQL Server's rename rewrites none of them.

The app checks its tables against the release it runs, so an environment's quotes are closed while the two name the reference differently. To keep that short, roll the release out first, then run the script: the app opens its quotes again within ten seconds, with nothing to restart. Run the script first instead, and the old release's quotes are closed until the new one is out.

The script is refused, saying why, when a table still has another column under the new name, or when a table links to `quote_details` by two foreign keys and Haute can't tell which column holds the reference. Rename or drop the column, or drop the extra foreign key, and export again.
