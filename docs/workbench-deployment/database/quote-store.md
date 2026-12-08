# Quote Store

The app keeps quotes in the database of an environment, as your schema's tables: `dev` for `haute app serve` and the dev app, and the hosted apps' own, `staging` and `prod`.

| Page | What it covers |
|---|---|
| Quote Store (this page) | Declaring the environments, where their databases are, and the connections on your machine |
| [Database Access](access.md) | Who signs in to the databases and how, what the database's owners set up, and Azure SQL Managed Instance |
| [Reading Quotes with SQL](reading-quotes.md) | How saved quotes are laid out in the tables, for your reports |
| [Database Changes](changes.md) | Changing an environment's tables when your schema changes |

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
- Your machine must reach the server, as the app does ([Database Access](access.md#signing-in-on-azure)).

## An Import's connections

An [Import](../../building-the-workbench/imports-and-exports.md)'s connections are in `connections.toml` too, named as the Import names them. Besides the databases above, a connection can be:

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
