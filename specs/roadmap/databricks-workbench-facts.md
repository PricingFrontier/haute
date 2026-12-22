# The underwriter app on Databricks Apps: fact sheets

**Status (21 December 2026):** the three fact sheets behind [the exploration of 20 December 2026](databricks-workbench.md), filed with it. They state facts and propose nothing, and they own no work. Line numbers are those of commit `f71a61479`, and the Azure Databricks docs were fetched on 20 December 2026. Both go out of date, so check a fact again before building on it.

The designs cite these sheets by section: `W` or `WB` for the first, `A` or `Apps` for the second, `D` or `Data` for the third.

## The workbench underwriter app as the repository holds it

The repository at commit `f71a61479`, read on 20 December 2026. Facts only, each with `path:line` from the repo root. "Not found" names the search that came back empty.

Short names: **APP** `src/haute/_workbench_app.py` · **ROLL** `src/haute/_workbench_rollout.py` · **IMP** `src/haute/_workbench_impact.py` · **CFG** `src/haute/_workbench_config.py` · **QS** `src/haute/_quote_store` · **SCAF** `src/haute/_scaffold.py` · **CONT** `src/haute/deploy/_container.py` · **CLI** `src/haute/cli/_app.py` · **WBD** `docs/workbench-deployment` · **SETUP** `docs/workbench-deployment/setting-up-on-azure.md` · **ROAD** `specs/roadmap/workbench.md` · **LEARN** `databricks_app/LEARNINGS.md`

### 1. The app at run time

- **Framework and entry.** A FastAPI app from `create_app(release_dir, …)` (APP:754-762). A release's own `app.py` is `app = create_app(release, store=partial(hosted_store, release))` (APP:134-143).
- **Hosted start.** The image's Dockerfile: `WORKDIR /app`, `EXPOSE {port}`, `CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "{port}"]` (CONT:1114, 1139-1141). The port is `[deploy.container] port`, default 8080 (`src/haute/deploy/_config.py:134-146`).
- **Local start.** `haute app serve` builds the same release into `.haute/app/release` with no checks and no image context, and runs uvicorn on `127.0.0.1:8001`, signed in as the git identity (`--reader`: read-only); it needs neither Docker nor uv (CLI:43-47, 95-96, 334-380, 461-462; APP:429-435).
- **A release folder holds** `deploy_manifest.json`, `artifacts/` (model files), the project's utility package, `form.json`, `release.json`, `app.py` (APP:1-14, 302-331; CONT:137-190). With `[deploy.container] base_image` set it is also the image's build context: `Dockerfile`, `requirements.lock`, `haute.lock`, `dependency_lock.json` (APP:501-509; CONT:105-107, 318-344).
- **`release.json`** holds `id`, `form_revision`, `pipeline_name`, `haute_version`, `created_at`, `host`, `edit_role`, and each store environment's provider and sign-in (APP:158-178). The id is a content hash of the form, the pricing parts of the manifest, the artifacts, utility code and runtime (APP:259-277).
- **Image contents.** A locked scoring runtime installed with `--require-hashes`, then haute `--no-deps` (CONT:55-70, 1123-1132); the engines the bundled models load and the distributions the project's served code imports (CONT:1327-1340); `sqlalchemy`, `alembic`, each declared provider's driver, and `azure-identity` for an Entra sign-in (APP:130, 709-720); ODBC system libraries when a store is `sqlserver` (APP:508; CONT:1109).
- **Browser bundle.** `app.html` and `/assets` come from `src/haute/static/app` inside the installed haute package, not from the release (APP:105, 146, 1095, 1107-1114); Vite builds it there (`frontend/vite.app.config.ts:22`) and the wheel ships it (`pyproject.toml:184-187`).
- **Pricing is in-process.** `POST /api/app/price` runs `score_graph` on the bundled graph in a thread pool (APP:937-1031). Four pricings at once (`HAUTE_APP_PRICING_WORKERS`), a further one refused 503, 60 seconds then 504 (APP:109-115, 863-865). Nothing is priced while the store is closed (APP:1003-1031).
- **Routes.** `/health` (no sign-in; answers `status`, `release`, `revision`), `/api/app/release`, `form`, `price`, `import`, the quote routes, then one page for every other address (APP:914-931, 1037, 1081-1114).
- **Variables read.** `HAUTE_ENVIRONMENT`; `HAUTE_STORE_SERVER` and `HAUTE_STORE_DATABASE`, or `HAUTE_STORE_URL`; optional `HAUTE_STORE_SCHEMA` (CFG:70-76); the sign-in variables the release names (QS/_environment.py:79-103); `HAUTE_APP_PRICING_WORKERS` (APP:113); `CONTAINER_APP_REVISION` (APP:118); `HAUTE_CONNECTION_<NAME>_URL`, `_USERNAME`, `_PASSWORD`, `_TOKEN` for an Import (`src/haute/_workbench_import.py:135-140`). The Dockerfile sets `HAUTE_EXECUTION_MEMORY_POLICY=strict_server` (CONT:1118). A hosted app never reads `connections.toml` (`src/haute/_connections.py:44-46`).
- **State in memory.** Who is editing each quote is an in-process lease table, lost on restart, right only while the app is one process (`src/haute/_workbench_app_editing.py:1-12`). Docs require at most one replica for that reason: "Nothing warns you if this is missed" (SETUP:945, 1813).
- **Disk writes.** Excel exports are built in memory (`src/haute/_workbench_export.py:600-602`); incidents go to the log (`src/haute/_failure_answers.py:968-976`); Polars spilling is kept off (CONT:1120-1121). A `sqlite` store writes its file with a rollback journal (QS/_store.py:11-15). Other run-time writes: not found.
- **Memory and CPU.** A one-quote pricing runs under the `DEPLOY_LIVE` profile, default limit 1024 MiB (`src/haute/deploy/_scorer.py:171`; `src/haute/_execution_admission.py:44`). The docs' examples give each app 0.5 CPU and 1 GB, more for large models (SETUP:195, 915). An app nobody uses stops; `--min-replicas 1` keeps one running (SETUP:972).

### 2. Sign-in and identity

- **Who the user is.** Only when `release.host == "azure-container-apps"`: header `x-ms-client-principal-name`, else `x-ms-client-principal-id`. Any other host gives no principal, and every route but `/health` answers 401 (APP:121-125, 799-804, 877-896).
- **Roles.** Header `x-ms-client-principal`, role claims (APP:127, 280-299). With `[workbench.app] edit_role` set, holders may change quotes and everyone else the host signs in can only read; without it everyone may change; unreadable roles are refused (APP:806-819; WBD/targets/azure-container-apps.md:48-50).
- **Trust.** "The principal Azure asserts is trusted because the app is reachable only through Azure's front, which strips those headers … not one the app can check" (ROAD:86-88). WB-25 (planned): an explicit trust variable set by the rollout (ROAD:319-337).
- **WB-07 (planned, P3)** names a Databricks App as the first other host: "the release packed as the App's source bundle, its `app.yaml` starting the same entry point; models past the per-file limit held in storage the App reads, checked against the digest the release records; and the user the workspace proxy asserts" (ROAD:52, 90-98).
- **What a user sees.** Lists are `mine` (assigned to the user), `team` (every live quote) and `archived` (QS/_book.py:617-676). A per-user read restriction: not found.
- **Database identity.** Underwriters never sign in to the database; the app reads and writes as itself (WBD/targets/azure-container-apps.md:38). The principal is stored as text, `saved_by` and `haute_activity.actor`, up to 320 characters (QS/_book.py:1052; QS/_schema.py:66).
- **CI's identity.** `AZURE_SUBSCRIPTION_ID` with a service principal's three variables, or the Azure CLI's sign-in (ROLL:52-59, 307-340). It reads the app's Entra registration client ID from the Container App's authentication, takes a token for `{client_id}/.default`, and sends it as `Authorization: Bearer` (ROLL:1114-1136, 1225-1227; IMP:129). `Quotes.Check` is an Entra app role for applications, named only in docs (SETUP:1408-1438); no code names it.

### 3. The quote store

- **Interface.** `open_book(url, form, …)` returns a `QuoteBook` (QS/__init__.py:57-88) with `get`, `read`, `page`, `create`, `save`, `record_export` and the stage, assignment and archive operations (QS/_book.py:482-1323).
- **How SQL is issued.** SQLAlchemy Core statements (QS/_book.py:1036-1056); the catalogue read through SQLAlchemy's `Inspector` (QS/_catalogue.py:7); change scripts rendered through Alembic operations (QS/_migrate.py:28-30). Drivers: `pysqlite`, `mssql+mssqlpython`, `postgresql+psycopg`; any other dialect is refused (QS/_providers.py:128-169).
- **Stated requirement.** Each engine "enforces keys, runs a transaction across tables and runs DDL inside one, so a migrate that fails part way changes nothing" (QS/_providers.py:8-9).
- **Tables.** One SQL table per schema table (QS/_schema.py:1-15). Primary key: reference, `quote_option`, plus the index in a many-row table; every other table has a foreign key to `quote_details` (QS/_schema.py:363-385). `haute_activity` has an identity column, a unique `operation_key` and a foreign key (QS/_schema.py:389-416).
- **A save** is one transaction: `UPDATE quote_details … WHERE quote_version = :v AND stage = 'draft' AND archived = false`, accepted only when `rowcount == 1`; then every other table's rows deleted and inserted; then an activity row (QS/_book.py:8-13, 1024-1072, 1143-1155).
- **Statements per action.** A save: one read before the transaction; inside it a column probe per table, the `UPDATE`, a `DELETE` and `INSERT` per table, a re-read of every table and an `UPDATE` of `validation_passed`, the activity `INSERT`, and a re-read of the whole quote (QS/_book.py:1019-1072, 515-531, 1300-1310). A list page: the page query and five counts (QS/_book.py:652-658). Opening a quote: one `SELECT` per table and a version re-read, repeated while the version moves (QS/_book.py:487-500, 604-615).
- **Idempotency.** A repeated write is caught by the unique `operation_key` raising `IntegrityError` (QS/_book.py:934-941, 1073-1078).
- **Uniqueness and locking.** A taken reference is found by a read, backed by the primary key (QS/_book.py:905-947, 1182-1197). The next option number holds option 1's row with a no-op `UPDATE`, then reads the maximum (QS/_book.py:1199-1214). SQLite writes start `BEGIN IMMEDIATE` (QS/_store.py:11-13). A read the database ends as a deadlock's victim or a serialisation failure (SQLSTATE 40001, 40P01) is run again, three times at most (QS/_store.py:64, 331-365).
- **Fit check.** On open, and every 10 seconds while closed, the app compares the database's catalogue with the release's tables, primary, unique and foreign keys included; a misfit closes the quotes that need it (QS/_store.py:396-438, 465-517; QS/_catalogue.py:772-835; `src/haute/_workbench_app_store.py:32`). Privileges are probed with `HAS_PERMS_BY_NAME` or `has_table_privilege` (QS/_providers.py:356-397).
- **Deadlines.** Connect 10 s, statement 30 s, pool wait 10 s (QS/_providers.py:40-46).
- **Who changes tables.** "Haute never changes an environment's tables" (WBD/database/changes.md:3). The Schema pane's **Export SQL** writes a one-transaction script that the pricing team or the database's owners run on each environment, outside the release, in a stated order per kind of change (WBD/database/changes.md:7-13, 55-65; QS/_store.py:4-9).
- **App-to-database sign-in.** `managed-identity`, `service-principal`, `password` (CFG:58-62); Entra tokens from azure-identity, handed to the driver at connect (QS/_providers.py:72-106, 230-263). `haute init` writes `managed-identity` (SCAF:788-824). On the analyst's machine: `connections.toml`, secrets in `.env` (WBD/database/quote-store.md:59-90).
- **Location and secrets** are refused in `haute.toml`; the host's variables give them (CFG:91-107; QS/_environment.py:165-224).
- **`postgresql`.** Defined, offered by `haute init`, tested in CI on a `postgres:16` container (QS/_providers.py:139-147; `src/haute/cli/_init_cmd.py:493`; SCAF:1601-1609). Its only token scope is Azure's `ossrdbms-aad`; otherwise `password` (QS/_providers.py:145). "Databricks Lakebase" is named in a docstring, the docs and the spec (QS/_providers.py:6-7; WBD/database/quote-store.md:21; `specs/workbench/high-level.md:3618-3644`); Lakebase-specific code or tests: not found (grep `Lakebase`). Planned PostgreSQL items: WB-57, WB-58, WB-77 (ROAD:64-68).
- **Roadmap ids.** WB-30, WB-44, WB-45 are absent from ROAD; WB-30 appears only in `specs/workbench/low-level.md:3099, 3117`.

### 4. The release pipeline's gates

- **`haute app build`** (pull requests and merges). Validates the pipeline, prices every test quote and refuses the build when one fails, refuses a project with no store environment or an unpinned base image, locks the image's packages, writes a test quotes report (APP:458-494; CLI:154-171). Needs uv (APP:429-435).
- **`--push`.** Needs a Dockerfile, Docker and `[deploy.container] registry`; pushes `<registry>/<name>:<short commit>` and prints the image by digest as its last line (APP:587-657; CLI:174-202).
- **The lock.** `uv pip compile`, hashed, wheels only, for `x86_64-manylinux_2_28`; refused without uv (`src/haute/deploy/_lock.py:82-92, 113-187`). The module comment: "Databricks Model Serving and Databricks Apps run on it" (`_lock.py:30-32`).
- **`haute app test`.** Serves the release on loopback against a store made for the run from Haute's own SQL: SQLite, or a throwaway database on a CI service container of the production engine. Reaches no host (`src/haute/_workbench_app_test.py:1-12, 102-170`; SCAF:1589-1610).
- **`haute app rollout <env> --image <digest>`.** Refuses a non-digest image; preflight requires single revision mode, one container, external ingress and an Entra registration; sets the image on a new revision, waits up to 600 s, then runs the hosted check; failure puts the previous image back (ROLL:68-74, 793-826, 857-922, 949-991).
- **The hosted check.** At the new revision's own address: `/health` names the revision; a request forging Easy Auth headers must be refused; the signed-in `/api/app/release` must answer the same release with quotes open; then the app's own address must answer as that revision. Quotes closed by `quote_store_mismatch` leave the release running and recorded (ROLL:269-286, 651-768).
- **Production** is `haute app rollout prod --from staging`: the image in staging's record, refused when the record is missing, names another commit, or staging no longer runs it (SCAF:1660; ROLL:434-466).
- **`haute app impact`.** Signed in as CI, prices up to 100 (maximum 1,000) of production's final quotes on both apps over HTTP, and writes `impact_report.md` (IMP:1-15, 48-59, 319-461; CLI:243-273).
- **Approval.** GitHub: a separate hand-run workflow that first checks the commit is on main (SCAF:3327-3395). Azure DevOps: a `trigger: manual` stage under environment `production`, with an optional Approvals check (SCAF:3745-3755; WBD/ci/azure-devops.md:38-40).
- **Release record.** Azure tags `haute-image`, `haute-release`, `haute-commit` on the Container App, not a git tag (ROLL:92-96, 1206; WBD/ci/azure-devops.md:44).
- **One rollout at a time** comes from CI concurrency groups or environment locks (SCAF:1673-1675; WBD/ci/azure-devops.md:39).
- **Rollback** is a revert pull request on `main`, released again (WBD/releasing.md:76-97).
- **Triggers.** A push to `main` changing `rating`, `tests/quotes`, `haute.toml`, `pyproject.toml` or `uv.lock` (SCAF:298-312, 3273-3324).

### 5. Seams for another host or store

- `APP_HOSTS = {"azure-container-apps"}`; `STORE_PROVIDERS = {"sqlite", "sqlserver", "postgresql"}` (CFG:51-53).
- **Rollout protocol.** `ContainerAppHost`: `state`, `revision`, `deactivate`, `limit`, `set_image`, `record`, `token` (ROLL:177-204). `AzureContainerApps` is its only implementation (ROLL:1028-1227). The impact reads through `AppReader`: `state`, `token` (IMP:104-109).
- **Hard-coded Azure.** The CLI builds `AzureContainerApps` and `azure_sign_in()` directly (CLI:221-232, 255-260); `app_environment` refuses any other host (ROLL:372-396); `[workbench.app.<env>]` keys are `resource_group` and `container_app` (CFG:78, 185-193); `principal()` has one branch (APP:799-804); the release's runtime is `"container"` (APP:351).
- **Store seam.** A `PROVIDERS` entry (dialect, driver, name limit, token scope, packages) plus dialect branches in the connect hook, deadlines and privilege probes (QS/_providers.py:128-148, 230-290, 356-397).
- **CI generation** checks `host in APP_HOSTS` and reads credentials from the scaffold's `TARGETS` table, which has a `databricks` entry for the pricing API (SCAF:37-50, 97-109, 3812-3815). The Azure DevOps generator refuses a host with no service-connection sign-in (SCAF:3674-3675).
- **`haute init`** asks "Where will the app run?" and "Which database holds the saved quotes?", or takes `--host` and `--store` (`src/haute/cli/_init_cmd.py:490-493, 741-751, 1301-1308`).

### 6. What already runs on Databricks

- **The editor on Databricks Apps**, not the underwriter app. `haute.hosted.create_app` wraps the editor's server, reads `DATABRICKS_APP_NAME`, `DATABRICKS_APP_URL`, `DATABRICKS_WORKSPACE_ID`, strips `X-Forwarded-*`, rewrites `Host` to loopback and refuses cross-site writes (`src/haute/hosted.py:42-46, 162-176, 203-239`). It keeps `X-Forwarded-Email` in the request scope (`hosted.py:51, 183-184`), read as a session's owner and by the git routes (`src/haute/routes/_helpers.py:363-367`; `src/haute/routes/git.py:900, 945`). Access is by workspace permissions on the app (`specs/hosted-databricks-app/high-level.md:62-67`).
- **Its bundle.** `app.yaml` runs `python app.py`, which installs a hashed lock and a digest-checked haute wheel, then serves on `0.0.0.0:$DATABRICKS_APP_PORT` (`databricks_app/app.yaml:1-19`; `databricks_app/app.py:18-74`).
- **Platform observations** (deployed 29 July 2026, LEARN:61-66): Python 3.11, `requirements.txt` installed at deploy, a sign-in proxy adding `X-Forwarded-*` (LEARN:129-135); unauthenticated requests redirected to workspace sign-in (LEARN:117-119); a 10 MB per-file upload limit (LEARN:225-227); no filesystem mounts, so data access is by API (LEARN:146-149); writable but disposable local disk (LEARN:139-140; `specs/hosted-databricks-app/high-level.md:103-105`); the app's service principal injected as `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET`, `DATABRICKS_HOST` (LEARN:153-157); `apps stop` kills without shutdown hooks (LEARN:28-33); CI/CD by Asset Bundle is an open item (LEARN:249-250).
- **The underwriter app's one reach into Databricks:** an Import from a SQL warehouse. Hosted, `HAUTE_CONNECTION_<NAME>_URL` is `databricks://<host>/<http_path>`, signed in by `_TOKEN` or the process's `DATABRICKS_*` credentials of that workspace (`src/haute/_workbench_import.py:135-172, 729-743`), under the server's identity (`specs/workbench/high-level.md:2337-2342`). Without the connector it is refused: "install haute[databricks]" (`_workbench_import.py:744-749`). Neither of the image's dependency lists names the connector (CONT:55-70; APP:709-720); it is in the `databricks` extra with `databricks-sdk` (`pyproject.toml:123-126`).
- **A `databricks` connection** is "an Import's source alone, never a store's" (`src/haute/_connections.py:42, 69-70`).
- **Unity Catalog tables.** Data Inputs read through a SQL warehouse (`src/haute/_databricks_io.py:34, 219`). Data Outputs write in bulk: staged on a volume, then one statement, "a single Delta transaction" (`src/haute/_databricks_output.py:98-115`). Delta Lake is also a Polars file format (`src/haute/_polars_io_registry.py:265-271`).
- **Auth code.** `DATABRICKS_HOST` with `DATABRICKS_TOKEN`, or the service-principal pair by OAuth machine-to-machine (`src/haute/_databricks_credentials.py:44-66`; `_databricks_io.py:89-112`). Reading a user's forwarded token: not found (grep `x-forwarded-(access-token|user|groups)`).
- **Pricing API target.** `[deploy] target` defaults to `databricks`: a Unity Catalog model on Model Serving (`src/haute/deploy/_config.py:51, 302`; `src/haute/deploy/_mlflow.py:98, 196-215, 508-532`).

### 7. The analyst's loop today

- **In the editor.** Change the pipeline, schema or sheets; **Preview** prices a sample live and holds the test quotes (`docs/building-the-workbench/preview.md:3, 46, 103`); **Export SQL** from the Schema pane (WBD/database/changes.md:55-65); save, **Commit**, **Push** (`docs/building-models/versions.md:44-50`). The Git panel's **Set from .env** stores CI secrets (WBD/ci/github-actions.md:30). On Azure Repos, Push creates the pipeline and starts the package-lock run, which needs `az login` once (WBD/ci/azure-devops.md:42, 71-80).
- **On the repository's site.** Open the pull request, merge, read the `impact-report`, start production (WBD/releasing.md:7-22; WBD/ci/github-actions.md:22-24).
- **At a terminal today.** `haute init`, one `git clone`, `haute app serve`, `haute ci secrets`, `haute ci update` (WBD/index.md:46-56, 76; `docs/building-models/versions.md:140-141`; WBD/ci/github-actions.md:28; WBD/targets/azure-container-apps.md:29). An editor control starting `haute app serve`: not found (grep `app serve` in `frontend/src`).
- **Other people.** IT sets up registry, apps, sign-in and CI access (WBD/index.md:58-66; WBD/targets/azure-container-apps.md:93-125); database owners make the app's user and permissions (WBD/database/access.md:38-53).

### 8. Azure-specific assumptions

Detailed above; cites here are those not already given.

- **Image and registry** (sections 1, 4): `docker login` or `az acr login` in CI (SCAF:118, 606).
- **Revisions** (section 4): suffixes, a per-revision address, `CONTAINER_APP_REVISION` (ROLL:499-502; APP:910-912).
- **Easy Auth** (sections 2, 4): `/.auth/login` and Microsoft sign-in redirects count as refusals (ROLL:99-100, 753-768).
- **Managed identity to SQL** and Azure token scopes (section 3).
- **Azure tags as the release record** (section 4): at most 50 tags, 256 characters (ROLL:87-88).
- **Management SDK and roles:** `azure-mgmt-appcontainers` (`pyproject.toml:147-150`); AcrPush and Container Apps Contributor for CI (WBD/ci/github-actions.md:28).
- **Build agent:** Docker and uv on Ubuntu, plus a database service container (SETUP:530; SCAF:452-453).
- **Starting from stopped:** the impact allows an app 300 s to start (IMP:52).

## Databricks Apps on Azure

Fetched 2026-12-20 from the Azure Databricks docs. Facts only, no design.

- `APPS/x` = `https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/x`; `ADB/x` = `https://learn.microsoft.com/en-us/azure/databricks/x`; `NET/x` = `ADB/security/network/x`; `SNS/x` = `NET/serverless-network-security/x`.
- Quotes are exact (apostrophes normalised, link markup removed). A bullet with no URL shares the URL above it. "Not found" = not found in docs.
- "Databricks Apps is now generally available (GA)", 13 May 2025 (`ADB/release-notes/product/2025/may`). "Databricks apps require a Premium tier workspace." (`APPS/`)

### 1. Deployment input, runtime, app.yaml

- Source code only: "**Workspace folder**" or "**Git repository**"; "Deployment builds your app, installs dependencies, and runs it" (`APPS/deploy`). Container image as input: not found.
- Runtime: "Ubuntu 22.04 LTS"; "Python 3.11, running in a dedicated virtual environment"; "Apps that use `uv` can specify a different Python version"; Node.js 22 (`APPS/system-env`).
- Only "If `package.json` is present" at the root: `npm install`, then "Run the `build` script if one is defined in `package.json`" (`APPS/deploy`).
- `app.yaml` (optional, at the root): `command` ("Azure Databricks doesn't run the command in a shell"), `env`, `health_check` (timeout: "The default and maximum value is `300`") (`APPS/app-runtime`).
- FastAPI and uvicorn: the runtime sets `UVICORN_PORT`, `UVICORN_HOST=0.0.0.0` (`APPS/system-env`); the docs show a `react-fastapi-app` Vite build (`APPS/dependencies`). Static file serving: not discussed.
- "Your app must listen on `0.0.0.0` and use the port specified in the `DATABRICKS_APP_PORT` environment variable"; "requires apps to support HTTP/2 cleartext (H2C)"; "You can't install system-level packages" (`APPS/best-practices`).
- Positioning: "Don't configure your app to access or process data directly."

### 2. Package installation

- Databricks installs at deploy: "If `requirements.txt` exists, run `pip install -r requirements.txt`"; otherwise, if "both `pyproject.toml` and `uv.lock` exist, run `uv sync`" (`APPS/deploy`).
- uv installs "from the lock file". "The pre-installed Python libraries are deprecated." (`APPS/dependencies`)
- Per-app private index: `PIP_INDEX_URL` in `app.yaml` from a secret; "Your workspace network configuration must allow access to the private repository."
- Workspace default index: "apps in that workspace install Python and Node.js packages from the workspace-configured repositories instead of the public PyPI and npm registries".
- Its admin setting: "**Enable Workspace Repo Configuration for Databricks Apps** (Generally available)" (`ADB/admin/workspace-settings/default-package-repositories`).
- Unity Catalog volume wheels: add the volume as an app resource, then "Add the path directly to your `requirements.txt`" (a `/Volumes/...whl` path); "You must hard-code the full wheel file path." (`APPS/dependencies`)
- "App files can't exceed 10 MB." (`APPS/app-development`)
- Vendored wheels, pip hash checking, total size limit: not found.

### 3. Where the install runs; its egress

- "Azure Databricks installs libraries ... directly on the container running on your dedicated compute." (`APPS/dependencies`) Apps run "on the serverless compute plane" (`APPS/networking`), "which is managed by Azure Databricks" (`SNS/`).
- Egress follows the account network policy: "**Allow access to all destinations**: Unrestricted outbound internet access" or "**Restricted access to specific destinations**". "Network policies also enforce egress restrictions on Databricks apps." Only account admins manage it; allowed FQDNs are "limited to 100 per policy" (`SNS/manage-network-policies`).
- Egress control covers "Databricks Apps with limited support" (`SNS/network-policies`). The default policy's starting mode: not found on either page.
- Restricted: "you must allowlist specific domains for app builds or runtime to succeed": `pypi.org`, `files.pythonhosted.org`, `registry.npmjs.org`; denials appear in `system.access.outbound_network` (`APPS/networking`).

### 4. Ways to start a deployment

- UI: **Deploy**, "From workspace" or "From Git". CLI: `databricks apps deploy <app>` with `--source-code-path` or `--git-branch|--git-tag|--git-commit` (`APPS/deploy`).
- Git-backed: "The app reads code from the configured Git reference (branch, tag, or commit) each time you deploy." Providers include `azureDevOpsServices`.
- Deploy on push, no CI system: "GitHub and Azure DevOps are the supported providers for automatic deployments." Databricks "registers a webhook (called a service hook on Azure DevOps) on your Git repository and redeploys your app each time the configured branch receives a new commit". The enabling user's credential needs "the **Edit subscriptions** permission for service hooks". "Tags aren't compatible with automatic deployments."
- Admin setting "**Only allow app deployments from Git**": "Users can only deploy from Git, not from workspace folders."
- Private repo: the app's service principal needs a Git credential; "You must have `CAN MANAGE` permissions on the app's service principal to add a Git credential."
- Bundles, now "Declarative Automation Bundles (formerly known as Databricks Asset Bundles)" (`ADB/dev-tools/bundles/workspace`): `databricks bundle deploy` "uploads source code and updates resources, but it doesn't restart the app process". CI principal: "Grant the service principal `CAN MANAGE` permission on the app, or workspace permission to create apps if the app doesn't exist yet." (`APPS/cicd-github-actions`)
- Bundles in the workspace UI ("(Public Preview)" in the May 2025 release notes): "You do not have to install anything locally"; other workspaces from the editor: "No, this is not supported." (`ADB/dev-tools/bundles/workspace`). A deploy "executes code as the current user" (`ADB/dev-tools/bundles/workspace-deploy`). Under restricted egress it needs `github.com`, `releases.hashicorp.com`, `registry.terraform.io` and others (`SNS/manage-network-policies`).
- REST `POST /api/2.0/apps/{app_name}/deployments` (`https://docs.databricks.com/api/azure/workspace/apps/deploy`, paraphrased); SDK `w.apps.deploy(app_name, app_deployment)` (`https://databricks-sdk-py.readthedocs.io/en/latest/workspace/apps/apps.html`).
- A job, notebook or another app calling that API: no documented pattern. Related: user-authorization scopes include `apps` (`APPS/auth`); an app can hold a job resource with "Can manage and run" (`APPS/lakeflow`).
- Permission: "`CAN BUILD` - Can edit, deploy, start, stop, and delete the app, but can't change its permissions"; "The creator of an app in the default App Space gets `CAN BUILD`"; "Any user in a workspace can create Databricks Apps" (`APPS/permissions`).

### 5. Git folders

- UI: clone, "Create a new branch", switch, "**Commit & Push**" (one action), "**Pull**", merge, rebase, reset, conflict resolution. Pull requests: "use your Git provider's interface to create a pull request" (`ADB/repos/git-operations-with-repos`).
- "Git folders support only HTTPS, not SSH"; "Azure Databricks temporarily clones repository contents to disk in the control plane" (`ADB/repos/limits`).
- Conditional access: "add an exclusion to the conditional access policy (CAP) for Azure Databricks IP addresses or users".
- Azure DevOps: "If you authenticate using Microsoft Entra ID, Azure DevOps Services authentication happens automatically. Your Azure DevOps Services organization must be linked to the same Microsoft Entra ID tenant"; otherwise a personal access token (`ADB/repos/get-access-tokens-from-git-provider`).
- Provider IP allow-lists: "Find your Databricks control plane network address translation (NAT) IP address for your region" (`ADB/repos/repos-setup`).
- Admin URL allow-list: with Entra and Azure DevOps "the default allowlist restricts Git URLs to" `dev.azure.com`, `visualstudio.com`.
- Docs' position: "For CI/CD and production deployments, use Declarative Automation Bundles".

### 6. Environments, approval, history, rollback

- "Use different workspaces to separate development, staging, and production apps." (`APPS/best-practices`)
- Built-in approval or promotion of a deployment: not found. The docs use the Git provider (GitHub "required reviewers", `APPS/cicd-github-actions`).
- "Databricks recommends deploying production apps from Git so that every version maps to a specific commit or tag" (`APPS/deploy`).
- History: **Deployments** page, `databricks apps list-deployments`. Retention: not stated.
- Rollback: "Databricks Apps has no single rollback action. To roll back, redeploy a previous stable version". The SDK reference (URL in 4) lists `rollback(name, deployment_id)`: "Rolls back an app to a previously succeeded deployment." They disagree.
- Zero-downtime deployments (default for new apps since 18 Dec 2026, `ADB/release-notes/product/2026/december`): "If the new deployment fails, your app keeps running the previous deployment." (`APPS/zero-downtime-deployments`)

### 7. Who can open an app

- "Users don't need to belong to the same workspace, but they must be part of the same Azure Databricks account." (`APPS/key-concepts`)
- "You can't make Databricks apps public. Anonymous access and bypassing single sign-on (SSO) are not supported." (`APPS/permissions`)
- "You can grant these users `CAN USE` access to apps, even if they don't have access to any workspace." But "if PrivateLink is enabled, Azure Databricks might fall back to workspace-level authentication".
- Entitlements page: Consumer access users "can view and run the dashboards, Genie Agents, and Databricks Apps shared with them"; its table leaves "View shared Genie Agents and Databricks Apps" unticked for account users without workspace membership (`ADB/security/auth/entitlements`). The two pages conflict.

### 8. Identity the app receives

- Headers: `X-Forwarded-Email` ("The user email provided by the IdP"), `X-Forwarded-User`, `X-Forwarded-Preferred-Username` (`APPS/http-headers`). Groups: no header.
- User authorization (on-behalf-of-user): "Azure Databricks forwards the user's access token to the app" in `x-forwarded-access-token`; "Users consent one time per app and set of scopes"; admins can restrict it ("Selecting **None** disables user authorization") (`APPS/auth`).
- App identity: "Each Azure Databricks app automatically receives a dedicated service principal"; "You can't customize it during creation, replace it, or share it across multiple apps." It arrives as `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET`.
- Status of user authorization: no preview banner on that page; the bundle reference marks `user_api_scopes` "(Public Preview)" (`ADB/dev-tools/bundles/resources`).
- Token callers need `CAN USE` and reach only `/api/` routes; "You can't call a Databricks app directly using an Azure Entra ID token." (`APPS/connect-local`)

### 9. Ingress

- "**IP access lists:** Restrict workspace and app access to known and trusted IP ranges"; "**Front-end private connectivity:** Route ingress traffic through an Azure Private Link connection" (`APPS/networking`).
- Sign-in: "Initial user requests to an Azure Databricks app initiate OAuth authentication with the control plane".
- Private Link: "You must configure conditional DNS forwarding for the `databricksapps.com` domain".
- URL: `https://<app-name>-<workspace-id>.<cloud>.databricksapps.com`; "You can't change the URL after you create the app." (`APPS/key-concepts`) Custom domains: not found.
- Context-based ingress has an "**Apps runtime**" access type (`NET/front-end/context-based-ingress`).
- Front-end Private Link needs Premium, "Your workspace uses VNet injection", and a `browser_authentication` endpoint (`NET/front-end/front-end-private-connect`).

### 10. Reaching private Azure resources

- "configure serverless private endpoints for Azure resources or route traffic through an Azure load balancer in your VNet" (`APPS/networking`).
- Targets include "Azure SQL Database", "Azure SQL Managed Instance", "Resources behind a Standard Load Balancer"; an account admin creates the rule and the resource owner approves it (`SNS/manage-private-endpoint-rules`).
- Doubt: "NCC private endpoints are supported from SQL warehouses, jobs, notebooks, Lakeflow pipelines, and model serving endpoints." Apps are not named (`SNS/serverless-private-link`).
- Restricted egress: endpoints "such as Azure Key Vault, Azure SQL Database ... aren't implicitly allowlisted"; add each FQDN (`SNS/manage-network-policies`).
- Private network gateway (GA 15 Dec 2026, `ADB/release-notes/product/2026/december`; billed): "connects Azure Databricks serverless compute to one or more resources in your VNet", including "on-premises systems over ExpressRoute or a VPN"; `ALL_TRAFFIC` mode is for when "you need all egress to pass through your own firewall" (`SNS/private-network-gateway`). Apps not named.

### 11. Locked workspace and Microsoft-hosted agents

- "**No public access**: This configuration disables all public access to the workspace. All user traffic must originate from a VNet connected through a private endpoint." "**Hybrid access**: Private Link is active, but public access remains enabled with context-based ingress controls and IP access lists." (`NET/front-end/front-end-private-connect`)
- CI/CD: "don't allow the provider's shared IP ranges. Instead, have the workload authenticate as a service principal with workload identity federation, and add an allow rule for that service principal identity." (`NET/front-end/context-based-ingress`)
- With public network access off, "all public ingress is blocked and workspace public ingress policies are not evaluated".
- Azure DevOps federation exists (`azure-devops-oidc`); the example uses "my self-hosted pool" (`ADB/dev-tools/auth/provider-azure-devops`). The Azure DevOps tutorial runs on a Microsoft-hosted agent, with no network caveat (`ADB/dev-tools/ci-cd/azure-devops`).
- Coming: "An API request must be governed by context-based ingress, IP access lists, or frontend private connectivity with public access disabled"; existing accounts "starting March 15, 2027"; "It doesn't restrict the UI." (`ADB/release-notes/whats-coming`)
- Microsoft-hosted agents against a private-only workspace: not found.

### 12. Limits and operations

- Sizes: Medium "Up to 2 vCPUs", 6 GB, 0.5 DBU per hour (default); Large "Up to 4 vCPUs", 12 GB; XLarge "Up to 12 vCPUs", 48 GB, "available only in some regions" (`APPS/compute-size`).
- "**Number of instances** (1–5)"; "Each workspace can have at most 20 horizontally scaled apps." (`APPS/horizontal-scaling`) Autoscaling: not found; the API has `compute_min_instances` and `compute_max_instances`, and the docs set both to one number.
- Idle stop: not found for ordinary apps. Genie App Builder apps (Beta) scale "to zero after a period of inactivity" (`APPS/genie-app-builder`).
- A stopped app "doesn't incur any costs" (`APPS/key-concepts`).
- Disk: "Local file system for temporary files during app execution. This data is lost when the app restarts or redeploys."
- Request timeout: no figure; "Avoid synchronous requests that wait for operations to complete, which can time out." (`APPS/best-practices`)
- Start-up time, disk size, WebSockets: not found.
- "Databricks apps | 100 | Workspace" (`ADB/resources/limits`).
- Regions: ticked for `uksouth`, `northeurope`, `westeurope` and others; not `ukwest` (`ADB/resources/feature-region-support`).

### 13. Attachable resources

- Types: SQL warehouse, Unity Catalog table, volume, function, connection, secret, Lakeflow job, serving endpoint, Lakebase database, another app and others. Adding one needs "`Can manage` permission on the resource and the app" (`APPS/resources`).
- Values arrive as environment variables via `valueFrom`: warehouse ID, table name, volume path, secret ("Decrypted secret value"); Lakebase also sets `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` (`APPS/environment-variables`).
- Tables: "Can select" or "Can select and modify"; "Combine table resources with a SQL warehouse resource when your app needs to run SQL queries against the table" (`APPS/tables`). Direct Delta file access: not documented.
- "Apps must use existing resources and can't create new ones." (`APPS/key-concepts`)

### 14. Logs, audit, billing

- Logs: stdout and stderr in the **Logs** page, `databricks apps logs`, `<app-url>/logz`. "Azure Databricks doesn't persist logs when app compute shuts down." Usage: `system.billing.usage`, `billing_origin_product = 'APPS'` (`APPS/monitor`).
- Audit: `system.access.audit`, service `apps`: `createApp`, `deployApp` ("A user deploys an app using the Apps UI or API"), `startApp`, `stopApp`, `deleteApp`, `changeAppsAcl` (`ADB/admin/account-settings/audit-logs`).
- "Apps are billed per hour of compute time while running, based on provisioned capacity." (`APPS/`)

### 15. Compliance and security notes

- "Databricks Apps is turned on by default for workspaces with the compliance security profile enabled" (`APPS/`); "You are solely responsible for ensuring your own compliance" (`ADB/security/privacy/security-profile`).
- Such workspaces got features later: user authorization "In late September 2026", horizontal scaling "In early October 2026", workspace package repositories "Starting November 13, 2026" (`ADB/release-notes/whats-coming`).
- "Azure Databricks stores app code in workspace files and uses the same encryption as notebooks"; user traffic "uses Transport Layer Security (TLS) 1.3 encryption" (`APPS/networking`).
- Git folders: "Customer-managed keys are only supported for encrypting Git credentials." (`ADB/repos/limits`)
- "App names and deployment history are visible to all workspace users." (`APPS/create-custom-app`)
- Who may create apps: App Spaces (Beta) has `CAN CREATE APP`, but "You can't change the permissions on the default App Space." (`APPS/app-spaces`) A workspace switch that stops users creating apps: not found.

### Not found / unclear

1. Container image as deployment input.
2. Vendored wheels in the source folder; pip hash enforcement; total source size limit.
3. Where uv gets a non-3.11 Python, and the egress that needs.
4. Starting mode of the default egress policy; what "limited support" for Apps excludes.
5. Whether a Git-backed deploy fetches from the control plane or serverless compute, and whether private Git settings apply.
6. Whether the Azure DevOps service hook passes workspace ingress controls or Private Link.
7. Job, notebook or app-to-app deployment, and its minimum permission.
8. Whether NCC private endpoints and the gateway cover Apps (Apps page: yes; product lists omit Apps).
9. Microsoft-hosted Azure DevOps agents against a workspace with public access disabled.
10. Request timeout, WebSockets, start-up time, disk size, history retention.
11. Custom domains; per-user licensing; group claims.
12. Whether account users without workspace membership can open apps.
13. Rollback: the Learn page says none; the SDK lists `rollback`.
14. GA status of user authorization and of bundles in the workspace UI.

## Databricks data services as the record store behind an interactive app

Fetched 2026-12-20 from the Azure Databricks docs (learn.microsoft.com/azure/databricks). Every quote was checked against the fetched page text, except the two release-note quotes in section 4, which a second worker relayed. Each bracketed key links to the page quoted. "No label" means the page carries no preview banner.

### Delta tables behind an interactive app

#### 1. How an app reads and writes Delta tables

- An app attaches a SQL warehouse and tables as resources. Table level "Can select and modify: Grants the app permission to insert, update, and delete data in the table." [apps-tbl]
- Every documented SQL path needs running compute. Python connector: "An existing all-purpose compute or SQL warehouse." [pyconn] SQLAlchemy dialect: "An existing cluster or SQL warehouse." [sqlalchemy]
- Statement Execution API: "run SQL statements on Databricks SQL warehouses and fetch their results over REST". [sea]
- Without a warehouse, route 1: "Databricks Connect for Python and Scala support connecting to serverless compute." An Apps tutorial reads a table this way; writing: not found in docs. [dbc] [dbc-apps]
- Without a warehouse, route 2, external engines through the Unity REST API: writes "Supported for managed Delta tables with catalog commits." An app or delta-rs on this route: not found in docs. [unity-rest]
- The docs' compute-choice table ("Use the following table to choose compute for a workload") sends "Transactional workloads with frequent row-level inserts, updates, and deletes" to "Lakebase". [rt]
- Apps "App state" options: "Azure Databricks tables using Databricks SQL for persistent structured data and analytics workloads." and "Lakebase database instances for persistent relational data with PostgreSQL compatibility." [apps-key]

#### 2. Serverless SQL warehouse behaviour

- Start-up: "Rapid startup time (typically between 2 and 6 seconds)." Pro and classic: "typically about 4 minutes". [wh-types]
- Auto-start: "Running a query against a stopped warehouse starts it automatically". [wh]
- Auto-stop: serverless "The default is 10 minutes"; "The minimum is 5 minutes when you use the UI"; by API "as low as 1 minute". [wh-create]
- Idle cost: "Idle SQL warehouses continue to accumulate DBU and cloud instance charges until they are stopped." [wh-create]
- Concurrency: "Azure Databricks recommends a cluster for every 10 concurrent queries."; without capacity "the query is placed in a queue". A per-size figure for serverless: not found in docs. [wh-create] [wh-behav]
- Latency of small queries or single-row INSERT/UPDATE/MERGE: not found in docs.
- Lakehouse Real-Time warehouses (Public Preview) are read-only: "Write and ETL commands are not supported". [rt]

#### 3. Concurrency control

- Optimistic, no locks: "there are no locks on reading or writing against a table, and deadlock is not a possibility." [acid]
- Isolation: "snapshot isolation on reads and write-serializable isolation on writes." [acid]
- A losing writer fails: "If there are conflicts, the write operation fails with a concurrent modification exception." [acid]
- Row-level concurrency (no label) is automatic when: "Using Databricks Runtime 14.3 LTS and above. The source table doesn't use partitions. The source table has deletion vectors enabled." [rlc]
- Different rows, with it: it works by "automatically resolving conflicts that occur when concurrent writes update or delete different rows in the same data file." [rlc]
- Different rows, without it: "two concurrent operations can conflict when they modify the same data files, even if they change different rows." [rlc]
- Same row: UPDATE, DELETE or MERGE pairs "Can conflict when modifying the same row" at both isolation levels. No lock-wait or last-writer-wins behaviour is described. [rlc]
- Plain inserts: the INSERT with INSERT row reads "Cannot conflict". [rlc]
- Exceptions: `ConcurrentAppendException`, `ConcurrentDeleteReadException`, `ConcurrentDeleteDeleteException`, `MetadataChangedException`, `ConcurrentTransactionException`, `ProtocolChangedException`. [rlc]
- Retry belongs to the application: "A transaction can fail at any time because of a conflict. Build retry logic into your application". [txn]

#### 4. Transactions

- Default: "By default, each SQL statement executes as its own atomic transaction against one table." [acid]
- Multi-statement, multi-table transactions are GA for Delta (22 July 2026): "Transactions that write to Unity Catalog managed Delta tables are now generally available." [rn-jul]
- Tables written must "Be Unity Catalog managed tables (Delta Lake or Iceberg)" and "Have Catalog commits enabled". [txn] "Catalog commits are now generally available." (8 May 2026) [rn-may]
- Modes: `BEGIN ATOMIC ... END` (one statement) and `BEGIN TRANSACTION ... COMMIT`; "For interactive transactions, use any SQL warehouse." [txn]
- Python: "use interactive transactions with the Databricks SQL Connector for Python by setting autocommit=False". The Statement Execution API is shown only with `BEGIN ATOMIC`. [txn-modes]
- Conflict grain: "Non-interactive transactions support row-level concurrency." "Interactive transactions support table-level concurrency." [txn]
- Limits: "Interactive transactions roll back after 10 minutes of inactivity"; no DDL and no time travel inside a transaction. [txn]

#### 5. Constraints and keys

- "Primary key, foreign key, and unique constraints are informational only and aren't enforced." [constraints]
- Enforced: `NOT NULL` and `CHECK`; "When a constraint is violated, the transaction fails with an error." [constraints]
- `UNIQUE` is "available in Public Preview" and also informational. [constraints]
- "By default, declaring an identity column on a Delta Lake table disables concurrent transactions." [gen-cols]
- Concurrent identity columns are Beta ("Databricks Runtime 19 and above"); transactions "can read from, but not write to, tables with concurrent identity columns." [gen-cols]
- Uniqueness of a business key rests on the write statement, such as MERGE: "WHEN NOT MATCHED clauses insert a row when a source row does not match any target row". [merge-sql]
- Whether two concurrent MERGEs inserting the same new key can both commit: not found in docs.

#### 6. Many small writes

- Cost of a row change: "Without deletion vectors, modifying a single row requires rewriting the entire Parquet file containing that record." [dv]
- Deletion vectors are not on everywhere: "The default value for the Auto-Enable Deletion Vectors setting varies by region." [dv-admin]
- Upkeep is automatic on managed tables: "Predictive optimization automatically runs OPTIMIZE, VACUUM, and ANALYZE on Unity Catalog managed tables"; "Predictive optimization is enabled by default." [po]
- Without predictive optimization: "For tables experiencing many updates or inserts, Databricks recommends scheduling an OPTIMIZE job every one or two hours." [clustering]
- Liquid clustering (GA): "Databricks recommends liquid clustering for all new tables". [clustering]
- An explicit warning against frequent single-row writes on Delta: not found in docs. Nearest: the compute-choice table in section 1.

#### 7. History and audit

- Time travel by version or timestamp; "time travel queries are blocked if they request a version older than the deletedFileRetentionDuration table property (default 7 days)". [history]
- Commit history: "Table history retention is determined by the table setting logRetentionDuration, which is 30 days by default." [history]
- `DESCRIBE HISTORY` gives version, timestamp, userName and operation ("Use history information to audit operations"), but for JDBC, ODBC and REST writes "some columns aren't available". [history] [history-schema]
- RESTORE needs MODIFY on the table; after VACUUM "you can't restore a table to an older version that references those files." [history]
- Change data feed records row images but "is not intended to serve as a permanent record of all changes to a table." Who made a change: not found in docs. [cdf]
- Account audit table `system.access.audit` (Public Preview); statement text needs verbose logs: "By default, these logs are not enabled in workspaces." [audit] [verbose]

#### 8. Schema change

- Add: "Use ALTER TABLE statements to explicitly change a table's schema without writing new data." [schema]
- Rename and drop need column mapping: "To rename columns without rewriting any of the columns' existing data, you must enable column mapping". [schema]
- Column mapping needs "reader version 2 or above, and writer version 5 or above". [colmap]
- Type widening (no label): such tables "can only be read by Databricks Runtime 15.4 LTS and above." [widen]
- Effect on live use: "Schema updates conflict with all concurrent write operations."; a schema update "terminates any streams reading from that table". [schema]

#### 9. Unity Catalog permissions

- Read needs "USE CATALOG on catalog, USE SCHEMA on schema, SELECT on table or view"; write adds "MODIFY on table". [perm]
- App identity: with the service principal, "All users who interact with the app share the same permissions". User authorization (no label) "allows a Databricks Apps app to act with the identity of the app user". [apps-auth]
- Row filters and column masks (no label): "The filter is a SQL user-defined function (UDF)"; user-context functions such as `IS_ACCOUNT_GROUP_MEMBER` "run as the invoker". [filters] [filters-apply]
- Environments: "catalogs correspond to an environment scope, team, business unit, or some combination of these". [uc-bp] Apps: "Use different workspaces to separate development, staging, and production apps." [apps-bp]
- Workspace-catalog binding: "Access from an unbound workspace is denied, even for users with explicit privilege grants on the catalog." A read-only binding also exists. [binding]

### Managed Postgres on Databricks (Lakebase)

#### 10. What it is, status, generations

- "Lakebase is a fully managed Postgres database integrated into the Databricks platform." [lb]
- GA on Azure since 2 March 2026: "Lakebase is now generally available on Azure, with autoscaling compute, scale-to-zero, branching, and instant restore." [lb-rn]
- Two generations existed (Provisioned instances, Autoscaling projects); now one: "All Lakebase Provisioned instances have been upgraded to the Lakebase Autoscaling platform, now known simply as Lakebase." [lb-inst]
- Regions: 29 Azure regions listed, including `uksouth`, `northeurope`, `westeurope`; "Your Lakebase project is created in your Databricks workspace region." [lb-proj]
- Compliance: "Lakebase isn't available under compliance standards that aren't listed here." [lb-dp]

#### 11. Attaching an app, authentication, Postgres behaviour

- Adding the resource: "Azure Databricks creates a PostgreSQL role in the selected database. The role name matches the service principal's client ID." It grants "CONNECT and CREATE privileges on the selected database." [apps-lb]
- Injected: `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGSSLMODE`, `PGAPPNAME`; no password variable is listed. [apps-lb]
- Password is a token: "You generate a time-limited OAuth token and use it as a password when connecting to Postgres." [lb-auth]
- "OAuth tokens expire after one hour."; "Token expiration is enforced only at login." [lb-auth]
- Connections have a "24-hour idle timeout" and "3-day maximum connection life". [lb-auth]
- Other identities need roles: "you must create their Postgres roles using the databricks_auth extension and SQL."; a new role "has no database permissions." [lb-auth] [lb-perm]
- Pooler (PgBouncer, transaction mode): "A workspace OAuth token, such as the one a service principal gets with its client ID and secret, needs a direct connection." [lb-pool]
- Drivers and transactions: "Applications connect with standard Postgres drivers"; "full ACID transactions". [lb-sync]
- Enforced keys: no explicit sentence found; nearest "Lakebase remains standard Postgres." [lb-ltap]

#### 12. Moving data between Lakebase and Delta

- Delta to Postgres: "Synced tables are generally available." Each is "A Postgres table in Lakebase (read-only, queryable by your applications)". [lb-sync]
- Postgres into Unity Catalog: "Registration creates a read-only Unity Catalog catalog that mirrors your Postgres database structure"; serverless compute only, and queries "run on your Lakebase compute." [lb-uc]
- Postgres to Delta, Lakebase Change Data Feed (Public Preview): each change is "stored as a new row in a Unity Catalog managed Delta table, batched and flushed every ~15 seconds." [lb-cdf]
- It needs `REPLICA IDENTITY FULL` and is "not supported when the managed storage for your destination Unity Catalog catalog is reachable only through a private endpoint." [lb-cdf]

#### 13. Suspend, availability, restore, branching, size, billing

- Scale to zero: timeout "defaults to 24 hours and can be set between 60 seconds and 7 days"; it can be turned off. [lb-s2z]
- Wake-up: "reactivates within a few hundred milliseconds when you run a new query". [lb-s2z] Another page: "the first query after a long pause might take a few seconds to respond." [lb-apps]
- High availability: "one to three Secondary compute instances" in other zones; "Failover preserves all committed transactions."; it excludes scale to zero. [lb-ha]
- SLA: "99.99% Monthly Uptime Percentage SLA" with zone-redundant high availability; 99.9% for a single compute. [lb-ha]
- Restore window "from 2 days up to 30 days, with a default of 7 days"; a restore "creates a new root branch". Snapshots are kept "at most 35 days". [lb-pitr] [lb-snap]
- Branching: "Your branches appear instantly; the size of your database has no impact on branch creation time". [lb-branch]
- Size: "compute sizes from 0.5 CU to 112 CU"; 0.5 CU allows 105 connections. Storage quota per branch: "Adjustable on request". [lb-proj] [lb-comp]
- Billing: "you pay for compute and storage separately"; "You pay only for active compute hours." [lb-branch]

#### 14. Network

- Outside clients are supported: "You can connect to your Lakebase project using any standard PostgreSQL client or tool." [lb-clients]
- Public path: "For public Postgres connections to Lakebase, allow outbound TCP traffic on port 5432 from your network." [lb-conn]
- With Private Link, outside clients need "Inbound Private Link for performance-intensive services"; "Applications connecting from within the Azure Databricks workspace, such as Azure Databricks Apps ..., don't require this endpoint." [lb-pl]
- "OAuth tokens are workspace-scoped and must belong to the same workspace that owns the project." [lb-auth]

### Files

#### 15. Unity Catalog volumes from an app

- Path form "/Volumes/<catalog>/<schema>/<volume>/<path>/<file-name>". [volumes] App resource levels "Can read" and "Can read and write"; the app receives the volume path through `valueFrom`. [apps-vol] [apps-env]
- Access outside a cluster: Files API to "read, write, list, and delete files and directories by path"; Python SDK "use files within WorkspaceClient"; SQL connector `PUT`, `GET`, `REMOVE`. [files-api] [sdk] [pyconn]
- Whether `/Volumes` is mounted in an app's file system: not found in docs.
- Size: Files API "To upload a file of up to 5000 MiB, send it in a single request." Download and rate limits: not found in docs. [files-api]
- App limit: "App files can't exceed 10 MB." [apps-dev]

### Delta via SQL warehouse vs managed Postgres

| Topic | Delta via SQL warehouse | Managed Postgres (Lakebase) |
| --- | --- | --- |
| Enforced keys | No: primary key, foreign key and unique are "informational only and aren't enforced". `NOT NULL` and `CHECK` are enforced. | No explicit sentence found in docs; "Lakebase remains standard Postgres." |
| Multi-table transaction | GA since 22 July 2026 on Unity Catalog managed tables with catalog commits. Interactive mode conflicts at table level. | "full ACID transactions"; detail not found in docs. |
| Concurrent single-row writes | Optimistic, no locks. Different rows in one data file pass only with row-level concurrency. Same row: "Can conflict"; the losing write fails and the app retries. | Not found in docs. |
| Latency and cold start | Start "typically between 2 and 6 seconds"; auto-stop minimum 5 minutes (1 by API). Statement latency: not found in docs. | Wake "within a few hundred milliseconds" (elsewhere "a few seconds"); suspend can be turned off. Query latency: not found in docs. |
| History and audit | Time travel (7 days by default), commit history (30 days), change data feed, RESTORE. | Point-in-time restore over 2 to 30 days; snapshots; row-change history through Lakebase Change Data Feed (Public Preview). |
| Analysts querying the data | Directly, under Unity Catalog grants. | Read-only registered catalog on serverless compute, served by the Lakebase compute; or Change Data Feed history tables (Public Preview). |
| Status on Azure | GA. Unique constraints are Public Preview; concurrent identity columns are Beta. | GA since 2 March 2026, 29 regions. Synced tables GA; Change Data Feed Public Preview. |

### Not found / unclear

1. Latency of small reads and single-row writes on a SQL warehouse; billing granularity; a per-size concurrency figure for serverless.
2. Which exception a same-row conflict raises, and whether the platform retries a conflict itself.
3. Whether two concurrent MERGEs inserting the same new key can both commit.
4. Row-level concurrency minimum runtime: 14.3 LTS on one page [rlc], 14.2 on another [dv]. It depends on deletion vectors, whose default "varies by region". [dv-admin]
5. Whether Statement Execution API calls can share a session or transaction; key and identity behaviour of the SQLAlchemy dialect.
6. Writing tables from an app through Databricks Connect; delta-rs.
7. Which history columns are missing for connector writes, and whether a commit names the end user or the app's service principal.
8. Status labels for row filters, type widening and Apps user authorization (none on the pages).
9. Lakebase: an explicit statement that keys are enforced; locking behaviour; maximum database size; query latency; which wake-up figure holds; whether an admin must enable it; an IP allow list.
10. Volumes: whether `/Volumes` is mounted inside an app; download-size and rate limits.

[apps-tbl]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/tables
[apps-auth]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/auth
[apps-lb]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/lakebase
[apps-vol]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/uc-volumes
[apps-key]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/key-concepts
[apps-bp]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/best-practices
[apps-env]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/environment-variables
[apps-dev]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/app-development
[pyconn]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/python-sql-connector
[sqlalchemy]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/sqlalchemy
[sea]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/sql-execution-tutorial
[sdk]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/sdk-python
[dbc]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-connect/cluster-config
[dbc-apps]: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-connect/python/tutorial-apps
[unity-rest]: https://learn.microsoft.com/en-us/azure/databricks/external-access/unity-rest
[wh]: https://learn.microsoft.com/en-us/azure/databricks/compute/sql-warehouse/
[wh-types]: https://learn.microsoft.com/en-us/azure/databricks/compute/sql-warehouse/warehouse-types
[wh-create]: https://learn.microsoft.com/en-us/azure/databricks/compute/sql-warehouse/create
[wh-behav]: https://learn.microsoft.com/en-us/azure/databricks/compute/sql-warehouse/warehouse-behavior
[rt]: https://learn.microsoft.com/en-us/azure/databricks/compute/sql-warehouse/real-time
[acid]: https://learn.microsoft.com/en-us/azure/databricks/lakehouse/acid
[rlc]: https://learn.microsoft.com/en-us/azure/databricks/optimizations/isolation/row-level-concurrency
[txn]: https://learn.microsoft.com/en-us/azure/databricks/transactions/
[txn-modes]: https://learn.microsoft.com/en-us/azure/databricks/transactions/transaction-modes
[rn-jul]: https://learn.microsoft.com/en-us/azure/databricks/release-notes/product/2026/july
[rn-may]: https://learn.microsoft.com/en-us/azure/databricks/release-notes/product/2026/may
[constraints]: https://learn.microsoft.com/en-us/azure/databricks/tables/constraints
[gen-cols]: https://learn.microsoft.com/en-us/azure/databricks/tables/features/generated-columns
[merge-sql]: https://learn.microsoft.com/en-us/azure/databricks/sql/language-manual/delta-merge-into
[dv]: https://learn.microsoft.com/en-us/azure/databricks/tables/features/deletion-vectors
[dv-admin]: https://learn.microsoft.com/en-us/azure/databricks/admin/workspace-settings/deletion-vectors
[po]: https://learn.microsoft.com/en-us/azure/databricks/optimizations/predictive-optimization
[clustering]: https://learn.microsoft.com/en-us/azure/databricks/tables/clustering
[history]: https://learn.microsoft.com/en-us/azure/databricks/tables/history
[history-schema]: https://learn.microsoft.com/en-us/azure/databricks/tables/history-schema
[cdf]: https://learn.microsoft.com/en-us/azure/databricks/tables/features/change-data-feed
[audit]: https://learn.microsoft.com/en-us/azure/databricks/admin/system-tables/audit-logs
[verbose]: https://learn.microsoft.com/en-us/azure/databricks/admin/account-settings/verbose-logs
[schema]: https://learn.microsoft.com/en-us/azure/databricks/tables/update-schema
[colmap]: https://learn.microsoft.com/en-us/azure/databricks/tables/features/column-mapping
[widen]: https://learn.microsoft.com/en-us/azure/databricks/tables/features/type-widening
[perm]: https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/access-control/permissions-concepts
[uc-bp]: https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/best-practices
[filters]: https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/filters-and-masks/
[filters-apply]: https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/filters-and-masks/manually-apply
[binding]: https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/access-control/workspace-catalog-binding
[volumes]: https://learn.microsoft.com/en-us/azure/databricks/volumes/
[files-api]: https://learn.microsoft.com/en-us/azure/databricks/volumes/files-api
[lb]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/
[lb-rn]: https://learn.microsoft.com/en-us/azure/databricks/release-notes/lakebase/
[lb-inst]: https://learn.microsoft.com/en-us/azure/databricks/oltp/instances/
[lb-dp]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/data-protection
[lb-proj]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/manage-projects
[lb-comp]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/manage-computes
[lb-auth]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/authentication
[lb-perm]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/manage-roles-permissions
[lb-pool]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/connection-pooling
[lb-sync]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/sync-tables
[lb-ltap]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/ltap-overview
[lb-uc]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/register-uc
[lb-cdf]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/lakebase-cdf
[lb-s2z]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/scale-to-zero
[lb-apps]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/databricks-apps
[lb-ha]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/high-availability
[lb-pitr]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/point-in-time-restore
[lb-snap]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/snapshots
[lb-branch]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/branches
[lb-clients]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/postgres-clients
[lb-conn]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/connect
[lb-pl]: https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/private-link
