# Workbench — High-Level Specification

## Purpose

The workbench is where a pricing team lays out the quote an underwriter keys in: a schema
of typed tables, the sheets, each a stack of sections holding Tables and Collections that
show those tables' columns, Charts that plot them, Headings that name them and Imports
and Exports, the buttons laid out to fill them from a file or a database and to take them
out, and the sample quote typed into them in Preview. It is part of Haute, switched on per
project in `haute.toml`, and its form is a folder of files in the pipeline folder,
`workbench/`, versioned with the pipeline.

The workbench's schema is where the pipeline's quote tables come from. A schema table holds
inputs, the columns an underwriter types, and outputs, the columns pricing fills, either of
them alone or both, so an equipment schedule and its premiums are one table, row by row. The
pipeline reads the inputs through a Workbench Input, a node type of its own beside the Quote
Input, which takes them, and the sample quote its previews run on, from the form folder
wherever the pipeline runs (the editor's previews take the sample as the view holds it,
saved or not), each table's as a port named `<table>_input`. The outputs are
what a priced quote fills in: the pipeline fills them through a Workbench Output, a node type
of its own beside the Quote Response, whose input ports are each table's outputs, named
`<table>_output`, read from the form folder alike.

This component owns the switch, the form folder with its reading, its saving and its
revision, the routes that serve the form and its tables to the editor, the
`haute init --workbench` scaffold, the Workbench view in which the form is edited inside
Haute (its host beside the pipeline editor, its toolbar and shortcuts, its schema editor,
its sheets, drawn while building as an underwriter's new quote opens, and Preview, the
sheets as an underwriter uses them, with the sample typed into them and priced live), and
the two workbench node types: where their tables come from, how the editor shows them,
what a Workbench Input gives without a request and how a Workbench Output's frames fill
the response.

## Scope

In scope:

- The `[workbench]` table of `haute.toml`: whether the project's workbench is enabled.
- The form: its canonical shape. The form folder: the files that spell the form in the
  pipeline folder, how they are read and written, and the blank folder
  `haute init --workbench` scaffolds.
- The workbench's tables as the pipeline holds them: each schema table's inputs as a table
  of its own, its port's name, its rows per quote and its typed columns, the sample quote as
  a request holds it, and each table's outputs in the same shape, with the key that puts
  each output row on its input row.
- `GET /api/workbench`, the status the editor reads, and `GET /api/workbench/tables`, the
  tables, sample and response tables as the saved form defines them now.
- `GET /api/workbench/form`, the form with its folder's revision, and
  `PUT /api/workbench/form`, which writes the form's files unless one changed since they
  were read.
- `POST /api/workbench/store-sql`, the SQL that brings each environment the project
  declares to a form the view holds, from the form as the project's default branch holds it
  or from none, saying that columns a new version of Haute adds to its own tables are found by
  comparing the database alone, as both forms hold them; `POST /api/workbench/store-catalogue`, the tables an environment's database
  holds, read through its connection in `connections.toml`; and
  `POST /api/workbench/store-compare`, a form the view holds compared with those tables, with
  the SQL that brings them to it.
- `GET /api/workbench/params`, a params file's header and a column's distinct values,
  which a column's allowed values are read from (and Banding's categorical rules imported).
- The Workbench view: how it is shown beside the pipeline editor and what the pipeline
  editor does meanwhile, its toolbar and keyboard shortcuts, its schema editor, its sheets
  (the canvas and its sections, the Table, the Collection, the Chart, the Heading, the
  Import and the Export, their palette and properties panel, and the sheet tabs), drawn
  while building as a new quote,
  Preview, where the sample is keyed into the sheets as an underwriter keys a quote and
  priced live on the pipeline, and how the form is read into it and saved from it.
- The Workbench Input, the node type that reads the tables and sample from the form folder,
  which the editor shows, and previews on.
- The Workbench Output, the node type that reads the output tables from the form folder,
  which the editor shows, and whose ports take the frames that fill them.
- The quote store: saved quotes as rows of the form's own tables, each quote's latest
  state, its tables derived from the form and the activity of each quote: the declared
  environments (`dev`, `staging`, `prod`), whose tables are changed in SQL starting from the
  SQL Haute writes, compared live in the schema pane through `connections.toml` and checked
  by the app before its quotes open.

Out of scope:

- The toolbar's pipeline controls ([frontend-shared](../frontend-shared/high-level.md)) and
  the canvas, palette and keyboard shortcuts
  ([frontend-graph-canvas](../frontend-graph-canvas/high-level.md)).
- The Host, Origin and session-cookie checks
  ([sandbox-security](../sandbox-security/high-level.md)), which apply to the workbench
  routes exactly as to any other `/api/` route.
- How a deployed pipeline reads a request into its tables ([deploy](../deploy/high-level.md)).
- The underwriter app on hosts other than Azure Container Apps
  ([WB-07](../roadmap/workbench.md#wb-07--the-underwriter-app-on-other-hosts)).
- The underwriter app's host-side delivery: rolling a host to a release and checking it
  there ([WB-08](../roadmap/workbench.md#wb-08--the-workbench-projects-cicd)).
- Running an Export but to an Excel workbook of cells, in Preview and in the underwriter
  app ([WB-11](../roadmap/workbench.md#wb-11--exports-from-templates)).
- Of a policy: undoing an amendment, which another corrects, or any entry but the current
  version; reinstating a policy cancelled; changing the policy's period from a day; a policy
  bound outside the workbench; carrying what was typed on an entry gone out of date onto a new
  one; typing on a cancellation beyond `transaction_details`; an amount for each
  vessel or other row; short-period scales and minimum retained premiums that Haute works out; an
  override that moves the fields worked out from it; an MTA or a cancellation through a deployed
  endpoint; keeping the file an Export made; and a permission of its own to bind, action or undo.
- `haute init`'s other scaffolding ([cli](../cli/high-level.md),
  [pipeline-config](../pipeline-config/high-level.md)).

## Behaviour

- **Enabling.** A project's workbench is switched on in `haute.toml`:

  ```toml
  [workbench]
  enabled = true
  ```

  Without the table the project has no workbench and the editor looks exactly as it does
  without this component. With the table, `enabled` is required and `true` or `false`; any
  other key is refused by name, and `form`, where an earlier Haute named the form's one
  file, is refused saying that the form is the pipeline folder's `workbench/` now. The
  form is the folder `workbench/` in the pipeline folder, the folder of the pipeline file
  `[project]` names (`rating/workbench/` in a new project), never configured. `haute
  deploy`'s whole-file check of `haute.toml` accepts the table, and deploy's resolution, which
  `haute app build` runs, reads the form a
  pipeline's Workbench nodes take their tables from strictly, refusing one it cannot read or
  that does not fit the pipeline ([deploy](../deploy/high-level.md)). A workbench project
  hosts no scoring API, so `haute deploy` itself refuses in one, naming `haute app build`.
  `haute init` answered for workbench pricing (`--workbench`, or picked at a terminal) makes a
  workbench project, which hosts no scoring API, with the database the saved quotes are on
  (SQL Server or PostgreSQL) and how the analyst signs in to it (a password, their Microsoft
  Entra ID sign-in or a service principal) asked with it, or given as `--store` and
  `--sign-in` ([cli](../cli/high-level.md)). It writes the table (with `[workbench.app] host`,
  the host answered, `[workbench.app.dev]`, `[workbench.app.staging]` and
  `[workbench.app.prod]`, the Container App each hosted environment's app runs as, their
  `resource_group` and `container_app` left empty for the project's IT team to fill in (dev's
  app is the project's choice: while both are empty it has none, The dev app below), and
  `[workbench.store]` declaring `dev`, `staging` and `prod`, all three
  on the one database answered, each signed in to by the hosted app's managed identity, which
  on `postgresql` also names `username_env`, `HAUTE_STORE_USERNAME`, the role the identity is
  mapped to), `[deploy.container]` (the app image's base image, on the project's Python, its
  registry and port) and no endpoint settings, `[ci]` (the repository's `provider`, and for
  Azure DevOps `service_connection`, `haute-azure`, the service connection its pipeline signs
  in to Azure through, and `[ci.dev] service_connection`, `haute-azure-dev`, the one its dev
  stage signs in through), a blank form folder and `connections.toml` (a
  `[dev]`, `[staging]` and `[prod]` connection on that database with its server and database
  left empty for the analyst to fill in and the analyst's sign-in, each naming its own
  variables, `HAUTE_<ENVIRONMENT>_USERNAME` and the like, which `.env.example` names beside
  the host's credentials, where the provider's jobs read any (Azure DevOps' read none), as
  `haute ci update` writes it again), `haute[sqlserver,azure]` or
  `haute[postgresql,azure]` as the project's dependency when it lists no `haute`, and those
  extras added to a `haute` it lists without them (the release
  installs the database's driver, which `haute app build` refuses to build without, and
  `haute app rollout` reaches the host through the Azure management packages), and
  the workbench's workflows. A path reached through a link or a junction refuses it,
  nothing written. A
  project that already has a `haute.toml` is set up again by `haute init`, its current
  answers the defaults, the pipeline and tests left as they are: an automated project
  answered for the workbench gets the blank form folder, `connections.toml` where it has
  none, the extras its `haute` requirement lacks and the summary naming the Quote Input and
  Quote Response its pipeline still has to replace by a Workbench Input and a Workbench
  Output. Nothing else makes the folder. The
  workflows `haute init` generates for GitHub or Azure DevOps start when a file in the
  pipeline folder changes, the form's files among them; a re-run of `haute init` writes
  `haute.toml` afresh from its answers, while the form folder is left as it is, written only
  when absent, and `connections.toml` too, unless its `dev`, `staging` or `prod`
  connection is on another database than the one answered, SQLite included, when it
  is written afresh for the new one. A nested `[workbench.app]` table says where
  the underwriter app runs: `host` is `azure-container-apps`, and `edit_role`, when given,
  is the role the host signs underwriters in with that may change quotes, every other
  underwriter reading them; any other key, host or role that is not a name is refused by
  name. Each hosted environment's app is a table under it, named as the store environment it
  keeps its quotes in (`[workbench.app.staging]`, say), holding the `resource_group` and the
  `container_app` the host runs it as, either left empty until IT fills it in; a table naming
  no environment `[workbench.store]` declares, a key other than those two, or a value that is
  not text is refused by name.
- **The workbench's CI/CD.** A workbench project's workflows (`.github/workflows/ci.yml`,
  `release.yml` and `release-production.yml`, or the one `.gitlab-ci.yml` or
  `azure-pipelines.yml`) validate, publish and roll out the underwriter app; none deploys a
  scoring endpoint. On a pull request, and again on a
  push to the default branch that changes a release input, the validate job (on GitHub, `ci.yml`, which `release.yml`
  calls, so the two run the same checks) lints,
  type-checks and tests the project, lints the pipeline and runs `haute app build`, which
  resolves, validates and bundles the pipeline as a deploy does, with the form, its test
  quotes priced and compared (Test quotes, below) and their report kept as the job's
  artifact whether it passes or fails, then `haute app test`, which tests the packaged app
  on SQLite (Testing the packaged app, below); and a second job builds the release again
  and tests it on the server engine production's store runs, else staging's (none when
  both are files), in a throwaway service container of that engine, given its login in
  `HAUTE_APP_TEST_URL`, `HAUTE_APP_TEST_USER` and `HAUTE_APP_TEST_PASSWORD`, the system
  libraries SQL Server's driver loads installed first. No step changes a hosted database's
  tables or a saved quote, and no migration is rehearsed: its SQL is the analysts' to
  write and run. On that push, and on a manual run of the default branch alone, the publish job,
  given the host's credentials, logs in to the
  registry `[deploy.container] registry` names (the host `haute ci registry-host` prints)
  and runs `haute app build --push`, which builds the release's image once, pushes it and
  prints the reference by digest it pushed, then `haute app rollout staging --image` with that
  reference and `haute app impact` (below), whose `impact_report.md` the job keeps as its
  artifact whether it passes or fails. Production follows only by hand, after whatever approval the provider is set to
  ask for: GitHub's `release-production.yml`, run from the Actions tab for a commit of the
  default branch (its head unless another is given), which a job holding no secret holds
  to the default branch before the job holding production's secrets checks it out, so
  code the default branch does not hold never runs beside them (confirmation round of the
  second branch review), GitLab's manual `deploy-production` job
  and Azure DevOps' `DeployProduction` stage, a deployment under its `production`
  environment, triggered by hand whatever approvals it has (a stage started by hand
  names no stage it depends on, which Azure DevOps refuses beside it: a condition holds
  it to runs of main), each run `haute app rollout prod
  --from staging`, which rolls production to the release staging runs, refusing when staging
  runs another commit than the one being promoted. Each job that rolls out is given the
  host's credentials and time for a build, a rollout, a recovery and the impact (an hour for
  the publish job, forty-five minutes for production), and the jobs that roll one environment out never
  run at once (GitHub's concurrency group, GitLab's resource group, Azure DevOps' one
  pipeline run at a time on the environment's exclusive lock, which IT sets on it).
  The host's credentials are, on GitHub and GitLab, the repository's secrets: the CI service
  principal's `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET`, and
  `AZURE_SUBSCRIPTION_ID`. On Azure DevOps the pipeline holds no secret and reads no variable
  group: it signs in to Azure through the Azure Resource Manager service connection
  `[ci] service_connection` names (`haute-azure` as `haute init` writes it), whichever way IT
  made the connection, with a secret or with workload identity federation. Each step that
  reaches Azure is an `AzureCLI@2` task under that connection, signed in as it starts: one
  logs in to the registry (`az acr login`, given the registry's whole login server, which
  the Azure CLI reads its name from) and runs `haute app build --push`, one runs the
  staging rollout, one the impact, and the production stage's one the production rollout,
  the last three taking the subscription the connection signs in to (`az account show`) as
  `AZURE_SUBSCRIPTION_ID`. They are separate steps because a federated connection's
  sign-in can ask for a token it does not hold yet only in its first minutes: each command
  asks for every token it needs as it starts (Rolling the hosted app out, below), within
  seconds of its step's sign-in. `haute ci update` refuses an Azure DevOps project whose
  `[ci] service_connection` is empty. The jobs run on GitHub's and Azure DevOps' hosted
  Ubuntu, and untagged on GitLab, unless
  `[ci] runner` names where they run, a self-hosted runner's label on GitHub, a runner tag on
  GitLab, an agent pool on Azure DevOps, whose whole contract is pipeline-config's
  ([pipeline-config](../pipeline-config/high-level.md)): Ubuntu or Debian with Docker and
  packages installed unattended, and on Azure DevOps the Azure CLI and the project's Python
  where `UsePythonVersion` finds it.
  An export template's change starting the release waits on templates
  ([WB-08](../roadmap/workbench.md#wb-08--the-workbench-projects-cicd)).
- **The dev app.** A branch is tried on a hosted app before it is merged by the dev stage,
  which rolls out the Container App `[workbench.app.dev]` names to that branch's release. It
  runs only when someone starts it, on any branch or pull request: several may be open at
  once, and the one dev app runs one of them, whichever was rolled out last, its record (the
  Container App's `haute-commit` tag, Rolling the hosted app out, below) naming the commit.
  The workflows hold the stage whether or not the project has a dev app, so filling in
  `[workbench.app.dev]` (which `haute init` writes empty) changes no CI file. Run where the
  project has none set up, the stage fails: on GitHub and GitLab at once, before anything is
  built, naming the first `DEV_` secret the repository lacks; on Azure DevOps as the run is
  queued, naming the first of the `dev` environment and the dev service connection that does
  not exist; and where the credentials
  are there but `[workbench.app.dev]` names no app, or one of its keys alone, at the rollout,
  after the build, `haute app rollout dev` refusing it naming the empty keys. A branch runs
  the stage as it holds it, so a branch made before the stage was added has none until it
  takes the default branch's change; GitHub offers a workflow to run by hand only once the
  default branch holds it. The stage builds and pushes the image of the
  commit it runs on as the publish job does (`haute app build --push`, its checks and test
  quotes' report included) and rolls dev out to it with `haute app rollout dev --image`, which
  checks the release there and puts the one before it back when it fails, as staging's
  rollout does; nothing compares it with another app. It does not wait on the validate job
  and nothing waits on it: a pull request's checks run as before, and a dev stage left unrun
  holds up no merge, nor one that failed on GitHub, where it is a run of its own, or on
  GitLab, where it is allowed to fail; on Azure DevOps it is in a run started by hand for it,
  never in a pull request's own run. On GitHub it is
  `release-dev.yml`, run from the Actions tab on the branch chosen there; on GitLab the manual
  `deploy-dev` job, in a merge request's pipeline, on the default branch and in a pipeline run
  by hand on any branch (Run pipeline, where on a branch other than the default it is the
  only job, and on the default branch's the default branch's jobs run beside it as they do
  today), allowed to fail; on Azure DevOps the `DeployDev` stage, in a run of the pipeline
  started by hand on any branch with its box, Deploy this branch to the dev app, ticked, and
  in no other run, as a deployment under its `dev` environment. Azure DevOps checks every
  environment and service connection a run names as the run is queued, so a stage in every
  run, started by hand when wanted, would fail every run of a project with no dev app, its
  pull requests' and main's included (rehearsed on 7 December 2026: such a pipeline was
  refused, `Job dev: Environment dev could not be found`, before any stage ran): the stage is
  put in the run by a template expression on that run parameter instead, and waits on no
  other stage. Dev's
  rollouts run one at a time, as staging's and production's do (GitHub's concurrency group,
  GitLab's resource group, the exclusive lock IT sets on the `dev` environment), in the order
  the provider takes them up, which need not be the order they were started in. The dev app keeps its quotes in the `dev`
  environment, the database `[workbench.store.dev]` names, where `haute app serve` keeps the
  analyst's, so its tables must fit the branch's form, as staging's must fit main's: a release
  whose form they do not fit stays, its quotes closed, and the stage fails naming each
  difference (Rolling the hosted app out, below).
  A branch's pipeline runs the workflow as that branch holds it, which whoever pushes the
  branch can change. The dev stage therefore signs in with credentials of its own, which IT
  gives rights on the dev app and the registry alone, and no other job reads them, so that the
  release credentials, staging's and production's, can stay held to the default branch where
  the provider holds them, which a dev stage signing in with them would have to open to every
  branch: on GitHub and GitLab the host's secrets each named with `DEV_` before it
  (`DEV_AZURE_CLIENT_ID` and the rest), which the job gives its commands under the names they
  read; on GitLab they are left unprotected, since a merge request's pipeline on an
  unprotected branch is given no protected variable, while staging's and production's stay
  protected; on Azure DevOps the service connection `[ci.dev] service_connection` names,
  which `haute ci update` refuses empty, the pipeline always naming it, apart from
  `[ci] service_connection`'s, which a branch control check IT sets on that connection holds
  to the default branch. Haute does not hold the release credentials to the default branch:
  that is the provider's setting (GitLab's protected variables, Azure DevOps' branch control
  check), which the workbench deployment guide names as IT's to make. GitHub gives repository
  secrets to a workflow on any branch, so there the dev stage's own keep the release ones out
  of the dev stage but not out of a branch's reach; holding them to main would take
  environment secrets, which the generated workflows do not use.
- **Testing the packaged app.** `haute app test [RELEASE]` (`.haute/app/release` unless
  another is named) serves the release `haute app build` wrote, through the app it ships
  as its `app.py` serves it, on loopback, signed in as the run, on a quote store made for
  the run alone: the tables of the release's form made by the SQL Haute writes for that
  engine, on a SQLite file in a folder of the run's own, or, with `--server-url`
  (`HAUTE_APP_TEST_URL`), on a database the run makes on that server (its `master` or
  `postgres` database, signed in with `HAUTE_APP_TEST_USER` and `HAUTE_APP_TEST_PASSWORD`,
  a login that may make and drop databases) and drops after. A server that does not take
  the run's first connection, a service container still starting, is asked again, every two
  seconds for up to two minutes, before the run fails with its last refusal: no provider
  holds a job's steps until a database inside its service container answers, so the run
  waits itself. Its store must open as a
  hosted app's does (the store's check). Then, through the app's own routes, each of the
  project's test quotes (`[test_quotes] dir`) is put on the sheets as opening it in
  Preview puts it there, made a quote, priced under the identity the app gave it, saved
  priced, opened again and checked to hold what was saved, then marked final and
  exported by each Export to an Excel workbook of cells the form holds, the answer a
  workbook. Each step is printed; one that fails, a quote that cannot be put on the sheets
  among them, fails the command after them all, and a quote that cannot be marked final
  is said and left unexported. A row kept by a name before its table's index was numbered goes on
  its line, as that of a quote the app keeps does: the name left off is said and fails nothing.
  Rows kept by numbers further apart than a sheet takes fail it, whether the test quote's own or those
  of the version it changes: the app opens no such quote, and so makes no change of one. An MTA's or
  a cancellation's test quote is priced and charged from
  the version it holds under `haute_previous`, and nothing of
  it is saved: the app makes one only from a policy it keeps. A project with no test quotes opens its store and saves
  nothing. Nothing of a hosted environment is reached.
- **Rolling the hosted app out.** `haute app rollout ENVIRONMENT` rolls the Container App
  that `[workbench.app.<ENVIRONMENT>]` names to one image and checks the release there, for
  the workbench's CI. It creates nothing and changes no database's tables. Before it changes
  anything it refuses a project whose app host is not `azure-container-apps`, an environment
  the table does not name or whose `resource_group` or `container_app` is empty, an image
  named other than by digest (`<repository>@sha256:<64 hex digits>`, since a tag can be
  pointed at other bytes), a checkout whose commit git cannot name, `AZURE_SUBSCRIPTION_ID`
  unset, a sign-in to Azure it is not given whole (below), and
  an app that does not keep one revision active at a time (single revision mode), run one
  container, take requests at an address outside its Container Apps environment (external
  ingress) and sign requests in through Microsoft Entra
  ID, an app with no room for the record (below: Azure takes 50 tags on a resource and 256
  characters in a tag's value, so an image reference longer than that is refused too), or one
  its sign-in cannot get a token for. It signs in to Azure one of two ways, by what the job
  gives it: as the service principal `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and
  `AZURE_CLIENT_SECRET` name, when all three are set; or, when none of the three is set,
  through the Azure CLI's own sign-in (`az`), which is what an Azure DevOps service
  connection's step gives it, and `az login` a person, each token asked of `az` for the
  account `AZURE_SUBSCRIPTION_ID`'s subscription is in, whatever `az`'s current one is. One or two of the three set is refused
  naming those unset, and none set where no `az` is on the path is refused naming both ways.
  A job given nothing at all, its secrets never set, is told the subscription and both
  ways in one refusal, and an Azure CLI with no sign-in to give, which a run finds as it asks
  for its first token, is refused naming both ways too, since the variables a job was not
  given are the likelier cause;
  a sign-in the job gives is never set aside for the other when Azure refuses it. The
  project's IT team gives the identity CI signs in as (that service principal, or the
  service connection's) the Container Apps Contributor role on the
  apps (beside AcrPush on the registry, and for a service connection's identity Reader on it
  too: the Azure CLI's login reads the registry's address from Azure, and without that read a
  registry whose address carries a domain name label cannot be logged in to) and lets it
  sign in to them through Azure's built-in
  authentication, which takes a token for the app registration's client ID. The address is
  the app's own, as Azure names it: whether the internet reaches it or only the company's
  network is IT's choice, and the jobs run where it is reached (`[ci] runner`). `--image` names
  the image; `--from SOURCE` takes the release SOURCE's app runs, as its record (below) says,
  refused when the record is missing or malformed, names another commit than the one checked
  out, or names an image SOURCE's app is not running.

  A rollout leaves the switch from one release to the next to Azure, as single revision mode
  makes it, so that an app can be updated release after release without being taken down
  for it. The container's image is set to the new one with a revision suffix of its own
  (the time and a random part, so no two rollouts share one), so a new revision always
  starts, beside the old one. Nothing is stopped first: Azure goes on sending every request
  to the old revision until the new one is ready, then sends every request to the new one
  and stops the old one itself, so requests are never split between two releases, and a new
  revision that never becomes ready never takes one. (Stopping the old revision first does not
  hold on Azure: as the new revision is made, Azure starts the old one again to serve until
  the new one is ready.) The rollout waits until Azure names the new revision the app's latest
  ready one, which is when it takes the requests: a revision Azure calls provisioned is not
  serving yet. Azure's update and that wait together have ten minutes, and only their end
  fails the wait. A revision Azure reports failed, degraded or failed to activate is not ready yet, and is never
  taken for ready while it is so reported, but the report alone fails nothing: Azure reports
  a healthy revision failed for the seconds it restarts one of its containers, as it does
  when a health probe of its own did not complete, and running again after. One still
  reported so when the ten minutes end fails, saying what Azure reports. The cost is stated:
  a release that cannot start is reported after the ten minutes, not at once, the release
  before it serving throughout (on the rehearsal of one, Azure reported it activating for
  five minutes, the tries its startup probe has, then as failed to activate to the end; the
  wait does not end on that report, which Azure documents as a first replica that did not
  start and not as final); and a revision Azure made ready and then reports unhealthy
  to the end has taken the app's requests until then, since Azure stops the revision before
  it once it has switched. An app whose latest revision is active and provisioned on
  the image already is not rolled again: a re-run waits on it the same way, checks it and
  records it, and changes nothing when the wait or the check fails. (That test is one
  reading: a revision of the image caught mid-restart, not reported provisioned, gets a new
  revision of the same image.) The hosted check then
  holds the new revision to its release, each request given thirty seconds and every one sent
  to the revision's own address, which Azure gives each revision beside the app's under its
  Container Apps environment's domain and where that revision alone answers, so that no
  answer can come from the revision before it: `/health`, signed in as the service principal,
  is asked until it answers naming the revision and its release, within five minutes (the app
  says in `/health` which revision of its host it runs as, on Azure Container Apps the
  `CONTAINER_APP_REVISION` Azure gives each container; an answer that names another revision,
  or none, is never taken for it); a request for `/api/app/release` that forges, unsigned, a
  whole principal the app itself would accept is refused by the host, with 401, 403 or a
  redirect to its sign-in, which shows the host's authentication stands in front of that
  revision; and the same request signed in answers the release `/health` named and finds its
  quotes open. Either request is asked again, within the same five minutes, while it gets no
  answer or a 5xx: a host restarting a container answers so for a moment, which says nothing
  of the app, and one dropped request does not put a good release back. An answer of the
  app's is judged as it comes, whatever came before it: a forged request the host let
  through fails at once, as does a signed-in one answered anything but the release. Requests
  that were never answered fail saying the app gave no answer, not that it took a forged
  principal or refused the sign-in. A `/health` the host refuses to the end (401, 403 or a
  redirect to its sign-in) fails saying so: that the app refused the service principal's
  sign-in, and that IT lets it sign in through the built-in authentication. The app's own
  address, the one its underwriters use, is then asked for
  `/health` until the new revision answers it, within the same five minutes, since Azure's
  routes follow its switch (no request of the check starts once the five minutes have
  passed, and one started within them may finish); two revisions of one release, whose id says what it prices and
  not which image runs it, are told apart by the revision's name. The machine that runs the
  rollout so reaches each revision's address as well as the app's, and a check nothing
  answered names the address it could not reach. A new revision that fails to become ready or
  fails a check is replaced by the previous release: the image the app's serving revision
  served (Azure's latest ready one) is set again with a suffix of its own and waited on as a
  rollout's is, within ten minutes more, Azure moving the requests to it and stopping the
  failed revision, and the run fails naming
  what failed and that it rolled back. A revision that fails a check has taken the app's
  requests meanwhile, for as long as the check ran (five minutes at most) and the time Azure
  takes to move them back: single revision mode gives no way to check a revision before
  Azure sends it the requests; an app with no revision serving before is left with the
  failed revision deactivated. A release whose quotes are closed because the environment's tables do not fit
  its form stays, its quotes closed, once the app's own address has answered as its
  revision like any release that stays, the run failing naming each difference: the people who
  own the database change the tables in SQL, and the app opens its quotes once they fit, with
  no new run. A failure before the new revision exists, Azure refusing the update, say, finds
  the previous release still serving, and sets its image again all the same, since an update
  Azure answered late may still land. The rollout undoes
  and records only its own revision or the one it started from: when another change has made
  a third revision the app's latest, the run fails saying so and leaves the app as it is. That
  guard sees only a change made before it looks, since Azure takes no conditional update of a
  Container App; what keeps two rollouts of one app apart is the generated jobs, which never
  run at once for one environment, and a rollout run by hand beside them is not guarded
  against. The
  release that stays is recorded on the Container App, as its Azure tags `haute-image` (the
  image by digest), `haute-release` (the release's id) and `haute-commit` (the commit), which
  `--from` reads. The command says each step as it takes it and prints the release's id last.
- **Impact on saved quotes.** `haute app impact` compares the release the staging app runs
  with the release production runs, on quotes production keeps, for whoever approves
  production; the workbench's publish job runs it after the staging rollout. It changes
  nothing: it lists and opens production's quotes and prices their values on each app through
  the app's own routes (a pricing saves nothing), signed in as the service principal
  `haute app rollout` signs in as. Before it reaches a host it makes the rollout's refusals: an
  app host other than `azure-container-apps`, `[workbench.app.staging]` or
  `[workbench.app.prod]` not naming its app, `AZURE_SUBSCRIPTION_ID` unset, or a sign-in to
  Azure not given whole. It then reads
  each app's address and Entra ID registration from Azure as the rollout does, takes a token
  for each before it asks either app anything (staging's, and production's when it records
  a whole release: a sign-in can ask for a token it does not hold yet only in its first
  minutes, and an app's answers can outlast them), and reads each app's release and form
  revision from `/api/app/release` and its
  form from `/api/app/form`; an app that cannot be reached or refuses the service principal,
  or whose quotes are closed, stops the run, which fails. An app its host has scaled to
  nothing starts as it is asked, and its first answer can take longer than a request has
  (seen on the rehearsal: forty-three seconds before Azure had so much as started the
  container of a production app left idle): the first request to each app is asked again
  while it gets no answer or a 5xx (Azure answers 502 or 503 while it pulls and starts a
  container), no request beginning once five minutes have passed, and only then is the app
  one that cannot be reached. A sign-in refused, a redirect or any other answer of the
  app's is taken at once. Once an app has answered, a request it leaves unanswered stops the run
  as before. When production has no
  `haute-release` tag it has never been rolled out: there is no baseline, production is not
  reached, and the candidate answers only for the test quotes `haute app build` scored in the
  validate job. A production app whose record is incomplete (one or two of `haute-image`,
  `haute-release` and `haute-commit`, which the rollout sets together) stops the run. When
  staging and production run the same release the report says so and nothing is priced; when
  production lists no final, bound or actioned quote there is no baseline either, nor when
  production's app was built with a Haute from before an app gave a quote as its database holds it
  (below): there is one again once a release built with a later Haute is rolled out to it.

  The sample is production's final, bound and actioned quotes together, archived ones left
  out, newest saved first: 100 by default, `--sample N` from 1 to 1,000. Drafts, and changes
  at quote, are left out, as a half-typed quote says nothing of a release. The list is asked
  for the three stages with `final` last: production may run a Haute from before Bind, whose
  list takes one stage and reads the last named.

  Each quote is read from production as its database holds it
  (`GET /api/app/quotes/{reference}/{option}/held`), and never as production's sheets show it: a
  quote can have been saved many releases ago, and its sheets leave out what was taken off the form
  since, or show by its line a row that was kept by a name. That is every row it has in each table of
  production's form, each value under its column; those tables as the database has them; and for an MTA
  or a cancellation the version of the policy it changes, held so too, with what its term was charged
  and, for an MTA dated before others, every version of the term. A table staging's form has and
  production's does not is asked for beside, as an earlier release can have left one with rows in it. It
  is sent as it came to production's app and then to staging's to price (`POST /api/app/held/price`),
  one request at a time, each with that app's own release and form revision, and each app opens it by
  its own form, as production's own store would once it had that form.

  What a quote will hold then is for the release's own script to say: the SQL that Export SQL writes to
  bring production's database to the form. So the app makes that script's plan of the tables it was
  given, for the kind of database production is on, by the code that writes the script, and does to the
  quote's rows what each step of the plan does. A row keeps what it was kept by however its index gets
  its values now, an index holds under its new name what it did under its old one, a
  column whose type changes holds what the script converts its value to, a column the release brings
  back holds what it did, one it drops is left out, and one it adds holds nothing typed, read as the
  form reads a blank (an unticked box in a filled row is false, say). The report therefore says what
  production would charge for each quote after the release. What a change charges is compared too (What
  each entry charges, below).

  Where the script does not settle what a quote will hold, the report does not guess: the quote is not
  compared, and the report says why, naming the table and the column and no value.

  - The script leaves part of the change to be done by hand, in a table the quote has rows in or one the
    database lacks: a table of one row a quote made one of many, or many made one; an index of another
    type, or a Numbered one made of another column; a column of a type no form has (a DECIMAL its owners
    chose, say); a name that differs from the database's by its case alone; and on SQLite any change of
    type or of which column is the index. What whoever does it will do is theirs to choose.
  - The script would stop at a value the quote holds: one its column's new type does not take, or a row
    with no value, two with one, or one longer than an index takes, in the column that becomes its
    table's index.
  - The release renames the quote's reference. The script does that in every table of the database, or in
    none where one has another column of the new name, and the table that stops it can be one that
    neither release's form has any more. Nothing else the script does to a table hangs on another.
    Giving every table's columns with each quote was set aside: a project makes that rename once, if it
    does at all, and as a rule before its first quote.
  - Production's app cannot say what the quote holds in a table the release brings back: its sign-in may
    not read that table, or may not be shown whether there is one. With SELECT granted there the quotes
    are compared; a release that brings no table back needs no such grant.

  Two things a reader of the report is to know. The script runs on the whole database and the report
  reads one quote at a time, so a value of a quote outside the sample can still stop it. And a column a
  release renames, paired in Compare, is to the script a new and empty one, so the quotes are priced
  with it empty.

  A 503 is sent again after its `Retry-After`, five seconds without
  one and ten at most, three tries in all.

  An answer that says an app, rather than a quote, is failing stops the run, which fails: no
  answer within the request's bound, 401, 403 or a redirect (the sign-in refused, or the
  host sending the request to its sign-in), 409 (the app now runs
  another release than the one the run read) or 503 after its three tries (still busy, or its
  quotes closed), from production or from staging, while listing, reading or pricing; so does
  a quotes page production does not answer with 200, a 404 for a quote that is not its app's own
  answer, and a 200 that is not the route's
  answer (a release without its id, a page of quotes without its list, a quote without its rows,
  a pricing without its tables or what it charges), which never reads as values left
  empty. The quotes listed before a run stops are reported, not compared. Any other
  answer is the quote's. A quote
  production cannot give (other than gone, 404, which is not compared) or price is left out
  of the comparison, counted. A quote production prices and staging answers 422 is named as
  refused by the release (an MTA of a policy with a row the release no longer allows, say, or rows
  further apart than a numbered sheet takes), but for one staging does not open, above, which is
  not compared; one staging answers any other way (500, its pipeline failing
  on it; 504, too long; 507, too much memory; 413, too large) is named as failed, and fails
  the run. A price's move never fails a run: it is the approver's to weigh.

  The run has ten minutes from its start (`IMPACT_TIMEOUT_SECONDS`), checked before each
  request and each wait, a wait that would pass it not taken: a request started runs to its
  own bound, thirty seconds, or seventy-five for a pricing (longer than the app's own sixty,
  so its 504 comes first), and Azure's reads and the sign-in's tokens to the
  rollout's bound on each call (thirty seconds to connect and to read each attempt, two
  retries at most, a retry's wait ten seconds at most; a token asked of the Azure CLI,
  thirty seconds for its answer).
  When time runs out once quotes are listed, the quote being priced and those after it are
  not compared, the report says time ran out, and the run passes on what it compared; time
  running out before the quotes are listed stops the run.

  It compares each quote's outputs as the price route answers them, on the fields the
  two releases share: each table both forms give outputs, with the same `rows`, and in
  it each column both answer. The tables and columns only one release has, and a table
  one release has one row per quote and the other many (not compared), are listed once, at
  the head of the report, never against each quote. A field an answer leaves out is empty. A
  one-row table's row is compared column by column. A many-row table's rows are matched by
  its index in each release, whatever its name there (The form, below, which its answer
  carries), each row by its index's value, a numbered index of outputs alone never
  compared as a value, a row only one side holds named as added or removed, a number in an
  index matched by its value (`1` is `1.0`, and true is no number); two releases whose
  indexes get their values in different ways, or are of different types, cannot match the
  table's rows, and each quote holding it is named as no longer comparing. A number (an integer or a
  decimal, not true or false) has moved when it differs from production's by more than a
  millionth of a percent of it, or, from zero, by anything; any other value, an empty one
  against a value included, has moved when it is not the same. A moved number is shown as
  production's value, staging's and the difference, and, when production's is not zero, the
  difference as a percentage of production's size (its absolute value); a move from zero,
  from or to empty, or between a number and another kind of value has no percentage and is
  counted in no rise or fall. A quote whose rows cannot be matched (an index value held
  twice on one side, an index empty, or indexes that differ as above) is named as
  no longer comparing, with the table and why.

  The report, `impact_report.md` in the working directory, is written on every run that
  passes the refusals before a host is reached, the first release, one that stops and one
  that fails included. It names each app's release and the commit its record names, whether
  the run passes and why not, the sample and how much of it was priced, the fields only one
  release has, then for each shared field the number of quotes it moved in and its largest
  rise and fall in percent; then each quote that moved, with the fields that moved (output
  values and the key values of the rows they are in); the quotes that no longer compare; and
  those refused by the release, those staging failed on, those production could not price
  and those not compared, each with its status and what the status means, never the app's
  own words, which can quote the values typed; but where either app says why a quote of production's
  is not opened by staging's, which names tables and columns alone. Quotes with one reason are named
  together. It names quotes by reference and option and
  holds no input but the keys of the rows that moved, so nothing of `quote_details` (the
  insured, the broker). It is a CI
  artifact, readable by whoever can read the repository's runs and kept as long as the
  provider keeps artifacts; the output values it holds are as sensitive as the form's
  outputs. The command says each step as it takes it and exits 1 when the run stops or
  staging failed on a quote, after writing the report.
- **The form.** The form is one document as the editor, the routes, a release and the
  quote store hold it: `version` (1), `name`, `schema` (its tables), `pages` (its sheets,
  at least one), `sample` (the quote typed while building, `{}` for none) and `previous`
  (the version of the policy that quote changes, null for none; Pricing an MTA, below). The form
  folder spells it as files (below). Every field has one canonical spelling and an unknown
  field is refused. A schema table has a name, which identifies it, no two in a form
  differing only in case, `rows` (`one` per quote, such as policy details, or `many`,
  such as an equipment schedule) and its columns in two blocks: its `inputs`, sent to the
  pricing engine, which an underwriter types, and its `outputs`, returned by it, which
  pricing fills, either of them empty (a table with no column of its own, as one just added,
  holds the quote's identity, below, among its inputs). A table holding inputs is an input
  table and one holding outputs an output table, so a table with both is both: an equipment
  schedule's items and each item's premium are one table, whose outputs pricing fills on the
  rows the underwriter typed. Each column has a name, which identifies it in
  its table, no two there differing only in case whichever block holds them, a `type` of the
  Quote Input's column types (`str`, `int`, `float`, `bool`, `date`), a `label`, its
  `group` (a name it shares with the columns grouped with it, `""` for none, which a
  Table showing groups draws over its labels), its rules (`required`, `min`,
  `max`, `options`, and `options_source`, the `file` in the pipeline folder's
  `files/params/` and the `column` the allowed values were read from, `null` for none,
  or for values typed in, which only an older form holds), whether it is the table's
  `index` and how the index gets its values (`numbered`, `typed` or `values`, below; null
  for any other column), and how the sheets show it: its `help`, shown beside its label, its
  `placeholder`, what an empty input cell shows, its `default_value`, what a new quote
  starts with in it (text as typed, or `true` for a tick, `""` for none; only a one-row
  input table's columns start a new quote with theirs), its `cancellation_default` (the
  second default of `fee`: What each entry charges, below), and a number's format as an Explore
  pivot's values take one, `number_format` (`general`, `number`, `percent`,
  `currency_gbp`, `currency_usd`, `currency_eur`), `decimal_places` (0 to 10, or null for
  automatic) and `use_grouping`. An output holds no rule but `required`, no
  `default_value` and is the index only in a table of outputs alone, whose index of values
  holds its allowed values and their source. A True/false output may be a validation
  (`validation`, with `validation_message`, what an underwriter is told while it fails,
  `""` for none): the pipeline fills it, true where the quote passes, and a quote is
  marked final only while it holds true (the store, below). A validation takes no
  `required`, which it is already; an input, and an output of any other type, is no
  validation, and only a validation holds a message.

  Every many-row table has exactly one index, `table_index` until renamed, an Integer or
  Text column straight after the quote's identity: among the outputs of a table of outputs
  alone (one holding outputs of its own, the index aside, and no typed input), and among
  the inputs of any other (a table holding no column of its own yet, as one just switched
  to many rows, has its index among its inputs and no rows). A one-row table has no index.
  The index gets its values one of three ways:
  - **Numbered** (`numbered`, a new index's): Haute numbers the rows 1, 2, 3, an input
    table's as the sheets' grids number them, blank rows counted, and a table of outputs
    alone's in the order pricing gives its rows; a Text index holds the numbers as text,
    `"1"`, `"2"`, and is ordered by them as numbers. Nobody types it and no pipeline fills it.
  - **Typed** (`typed`): an input table's index is typed by the underwriter on each row,
    such as a location's name, and must be filled on every row and different on each row of
    a quote: a row holding anything without it, or two rows holding one value, are named
    as the sheets show them, and the quote is neither saved nor priced while one stands. A
    table of outputs alone's typed index is the pricing's to fill, each answer row's its own.
  - **A row for each value** (`values`): the index takes its allowed values from a params
    file's column (`options_source`), in their order, and each quote has exactly one row for
    each of them (A row for each value, below), the index holding its row's value.

  The index is each row's own column in the quote store, whose key for a many-row table is
  the quote's identity with the index, so the project names it for what its rows are
  (`item_number`, `location_name`, `peril`) and the store's column takes that name; there is
  no other row number. A Text index's values are at most 255 Unicode characters and
  366 UTF-16 code units (a supplementary Unicode character uses two units). Together
  with the longest quote reference and its option this fits SQL Server's 900-byte
  primary key: 160 bytes for the reference, 8 for the option and 732 for the index. A params
  file's value longer than that refused as the file is read. The index takes a label, a
  group, help and, an Integer, a number format as any column does, a typed one a
  placeholder, and the values kind its allowed values, which give its rows; it takes no
  `required` (it is always filled), no range and no default. A numbered index is the
  sheets' numbering, never a value a condition tests, a Chart plots or labels its rows by
  or an Import fills; a typed index or one of values is a value like any column's.

  A table's key says which of its rows is which: the quote's identity is the key of every
  table, and of a many-row table with its index; nothing else is a key. The schema editor
  outlines these key columns' name cells in light blue. A table with both blocks carries its index to its outputs: the pipeline's frame of
  its outputs holds the index, and each output row pricing gives belongs to the input row
  holding its index's value (The Workbench Output, below). Every schema holds Haute's own table of a quote's
  details, `quote_details`, first: one row, inputs alone, a quote's administration whatever the
  company or line of business, its columns the quote's reference (`quote_reference` until
  the project renames it: The quote's reference, below), `quote_option`,
  `quote_name`, `insured`, `broker`, `inception_date`, `expiry_date`, `is_renewal`,
  `stage`, `assignee`, `archived`, `created_date`, `created_by`, `modified_date`,
  `modified_by`, `haute_version` and `validation_passed`, in that order, `inception_date`, `expiry_date`,
  `created_date` and `modified_date` Dates, `is_renewal`,
  `archived` and `validation_passed` True/false, `quote_option` an Integer and
  the rest Text. Second is `transaction_details`, Haute's table of an entry's transaction: what it
  is, and what it charges (What each entry charges, below). A form
  read or saved without it takes it on, and one holding it as an earlier Haute made it is
  brought to today's: one Haute makes no more is dropped (`valid_until` and
  `currency`), those it holds keep what the project gave them, the missing ones are added,
  the reference as `quote_reference` where the table starts with a column of Haute's own,
  and all take today's order, the data it was read from left as it was. That holds wherever
  a form is read: the project's folder, the editor's save and a release's form. A field, a column
  look or a chart category on a column dropped shows Missing column in the editor and is
  not drawn in Preview or the app, a condition on it is false, and sample values under its
  name are ignored. One whose
  `quote_details` is not Haute's (its rows, keys or index changed, an output given it, or a
  column of another name, or one of its own retyped) is
  refused, as is a rule or a default on the quote's reference, `quote_option`, `stage`,
  `assignee`, `archived`, `created_date`, `created_by`, `modified_date`, `modified_by`,
  `haute_version` or `validation_passed`, which the underwriter app sets. Its labels, groups,
  help and placeholders are the project's, as are the rules and defaults of the other columns
  the underwriter types; the sheets show its columns, and the pipeline receives it, as any
  other input table's.

  **When cover ends.** The form says of every policy whether cover ends as its `expiry_date` ends,
  `end_of_day`, as a new form does, or as that day starts, `start_of_day`. A policy's *last day
  covered* is so its expiry date or the day before it, and from 1 January 2026 to 1 January 2027 is 366 days or
  365. Whatever counts a policy's days, or holds a date within them, goes by the last day covered. The
  pipeline receives the dates as they are typed. The setting is the running form's, for policies bound
  before it was changed as for any other.

  **What change an entry is.** Six columns lead `transaction_details`, in this order:
  `transaction_type`, `effective_date`, `rates_basis`, `rating_date`, `cancelled_from_inception` and
  `cancellation_reason`. `transaction_type` says what a quote is: `quote` for an option, a renewal's
  among them, which Renew makes with `is_renewal` ticked, `mta` for a mid-term adjustment of one and `cancellation`
  for a cancellation of one, set by the app as the entry is made. It is no stage: an MTA not yet
  actioned is an `mta` at the stage `quote`. `effective_date`, the day a change takes effect, is typed on
  an MTA and a cancellation, `rates_basis`, the day whose rates it is at, `Inception` or `Effective
  date`, on an MTA, and `cancellation_reason` and `cancelled_from_inception` on a cancellation; each is
  empty, taking no typing, on any other entry (Which columns take typing, below). `rating_date`, the day
  whose rates price the entry, is Haute's and on every one. The two dates are Dates,
  `cancelled_from_inception` is True/false and the rest are Text. All six are in every request, whatever
  the sheets hide, and reach the pipeline. Their labels, groups, help and placeholders are the project's.
  None takes a default, and none a rule but `cancellation_reason`, which takes allowed values;
  `rates_basis`' two are Haute's. None of `quote_details`' columns, its reference among them, nor any
  column the project adds to the table, takes one of their names. A `transaction_type` left out or null, in the store as in a request, reads as `quote`,
  so no frame, sheet or condition finds it empty; any other text is refused, naming the
  three. Whatever a page sends, a save writes the type the entry was made with, and empties
  what that type does not hold.

  Every other table leads with the quote's identity: the quote's reference
  (Text) and `quote_option` (Integer), named as `quote_details` names them, with nothing
  else of theirs set, at the head of its inputs, or of its outputs when it has no inputs,
  and the pipeline's frame of each of its blocks leads with them. A form read or saved
  without them gives them to
  each table at that head, unless the table holds a column of its own under either name,
  in either block, which keeps its place and values, the table going without them: that
  clash is named
  among the schema's problems and refused by building the app and by deploying
  (`identity_clashes`), and renaming the column gives the table the identity at the next
  read or save. The identity as Haute makes it at the head of a table's other block, where
  an edit that gave the table its first input or took its last left it, is moved to the
  head of its first block as the form is read or saved; a form holding it anywhere else is
  refused.

  **The quote's reference.** A book whose quotes are already known by another key (a
  policy number, a submission number) names the reference so: the name is the project's
  to give, once, on `quote_details`, and every table, the database, the pipeline's frames
  and the underwriter app take it. `quote_option` keeps its name. The reference is
  `quote_details`' first column, whatever it is named, `quote_reference` until renamed, a
  Text, with `quote_option` after it; every other table leads with a Text column of that
  name and `quote_option`. No id and no marker says which column it is in the form: it
  is the column before `quote_option` at the head. What reads one table of the form with
  no form to ask (a table's own inputs and outputs, in the server and in the view) takes a
  block as led by the identity when its first two columns are a Text column and an
  Integer named `quote_option`, neither holding anything else: a head column given a
  label or a rule is the table's own. The form holds that to itself: a table whose block
  reads so under a name other than `quote_details`' reference is refused where the form
  is read or saved, naming the table and both names, which a rename carried to some
  tables and not others, or a column of a table's own named `quote_option` straight after
  a bare Text column, leaves. A pipeline node's tables hold names and types alone, so
  they do not read by place: each says which column is the reference (`reference`, none
  for a table that leads with no identity), given from the form's own reading as the
  tables are made, and a request's columns, the reading of a quote and the Workbench
  Output's identity go by it. The reference's name is held to what every column's is,
  and, whatever its case, is none of `quote_details`' other columns, Haute's columns of
  `transaction_details`, the store's own
  columns of `quote_details` or `haute_activity`'s columns: the form refuses those
  wherever it is read or saved, saying which. A column of a table's own under the
  reference's name or named `quote_option` is the clash it always was
  (`identity_clashes`), under whatever the reference is named, and the old name is an
  ordinary column name once the reference has another. The name an earlier Haute gave
  the column, `reference`, is a name like any other. In the form's files the identity is
  written in no table's file, and `schema/quote_details.json` holds `reference`, the
  reference's name, only when it is not `quote_reference`.

  The pipeline's frames lead with the reference under the form's name, a request names it
  under that name in `quote_details`, the stand-in `12345` is given under it, and each
  refusal names it; a step of the pipeline that names the old column, a join on it, is the
  analyst's to change, as after any column's rename. No test quote is rewritten either: its
  stored request names the reference as the form did when it was saved, so after a rename
  it fails to price, refused naming `quote_details` and the reference's new name, in
  Preview's Run and in `haute app build`, until it is opened and replaced. The underwriter
  app reads the reference by its release's form: its Quotes page heads its list and names
  its sort by the reference's name read as words ("Policy number"), as a policy's page names it
  in its head, the New quote window's
  field is labelled so, and the search box, the Create alternative tip and the refusals of a
  keyed reference say it in place of "reference"; a quote's address, the routes and their
  `reference` field are unchanged. `haute app impact` compares no quote with a release that renames
  the reference (Impact on saved quotes, below).

  A sheet has a title, its `width` in pixels, when it
  shows (`show_when`) and its sections (`sections`, at least one): strips across the sheet's
  whole width, stacked in
  their order, each with a `title`, its `height` in pixels, when it shows
  (`show_when`), whether the underwriter can close it to a bar naming it and how it
  starts (`collapse`: `never`, the default, `open` or `closed`), the `description` after
  its title on that bar (`""` for none), and its components (`widgets` in the document): a Table (`tableInput`, a grid of at
  least `rows` rows showing columns of many-row tables, with its look, whether its rows
  are fixed and whether it is transposed: `row_numbers`, `density` (`compact` or
  `comfortable`), `gridlines` (`rows`, `all` or `none`), `striped`, `fixed_rows`,
  `transposed` and `groups`, and its look set as a spreadsheet's is: `font_size` (10, 11,
  12, 13, 14, 16 or 18), its header's `header_font_size` (one of those, or null for its
  text's size, a pixel smaller in capitals), `header_bold`, `header_wrap`,
  `header_orientation` (`horizontal`, `up`, `down` or `stacked`), `header_color`,
  `header_font_color` and `header_align`, where its labels sit, its lines' `grid_color`, `grid_weight` (`thin`, `medium` or
  `thick`, 1, 2 or 3px) and `grid_style` (`solid`, `dashed` or `dotted`), its frame's
  `frame_color` and `frame_weight`, each colour `#RRGGBB` in capitals or null for the
  theme's, and `column_looks`, the looks of the columns given one of their own, each the
  column it shows by `table` and `column`, its label's `header_color`,
  `header_font_color` and `header_align`, its cells' `cell_color` and `font_color`, `bold`,
  `align` (each align `auto`, `left`, `center` or `right`), `width` (24 to 1000 pixels, or null)
  and `show_when`, when the column shows in the Table, as a component's (below), one for each
  column at most, none for a column it does not show and none that changes nothing), a
  Collection (`collection`, boxes
  showing columns of one-row tables, `columns` across, its `spacers`, the gaps among
  them, each the number of fields before it, in order and none past the last, and its
  look: `labels` (`above` or `beside`), `density` and `frame`, and, as a Table's are
  set, `font_size`, its labels' `header`, `header_font_size`, `header_bold`,
  `header_wrap`, `header_color` (their fill), `header_font_color` and `header_align`, and
  `label_width`,
  the percentage of its field a label beside its box takes; its boxes' borders' `box_style`, `box_weight` and
  `box_color`, as a Table's gridlines' are, `box_align`, where their values sit, and
  `box_width`; its frame's `frame_color`
  and `frame_weight`; and `column_looks`, its fields' own looks, as a Table's columns'
  are, a field's label's `header_color`, `header_font_color` and `header_align`, its box's
  `cell_color` and `font_color`, `bold`, `align`, its box's `width`, each width 24 to 1000 pixels
  or null, and its `show_when`), a Chart (`chart`, plotting number
  columns, with what labels the rows of its many-row tables, `category`, a schema column
  named as a field is or null to number them, and how it draws: `chart_type` (`column`,
  `line`, `area` or `pie`), `orientation` (`vertical` or `horizontal`), `stacked`, `legend`
  (`bottom`, `top`, `left`, `right` or `none`) and `data_labels`), a Heading (`heading`,
  its `text`, naming a section of the sheet, the `description` under it, its `size`,
  `large`, `medium` or `small`, and its `align`, `left`, `center` or `right`), an Import
  (`import`, a button an underwriter presses to fill an input table: its `label`, the text
  on it; its `source`, by `format`, a CSV (`csv`, its `delimiter`, `auto`, `comma`,
  `semicolon` or `tab`), an Excel workbook (`excel`, its `sheet` by name, `""` for its
  first, and its `header_row`, 1 to 100, the row naming its columns) or a database (`sql`,
  its `connection`, a named connection whose credentials the environment holds, `""` for
  none chosen, its `query`, and its `parameters`, each a `:name` in the query, by `name`,
  an identifier, given the value of a column by `table` and `column`, no name twice) or an
  API (`http`, its `connection`, a named connection of `provider = "http"`, its `method`,
  `GET` or `POST`, its `path` after the connection's base URL, each `{name}` in it a
  parameter's value, its `parameters` as a query's, each a `{name}` of the path or, for
  `POST`, a key of the body, and `rows`, where the answer's rows are, a dotted path of
  keys, empty for the answer itself); the
  input table it fills, `table` by name, or null for none; how it fills a many-row table,
  `mode`, `replace`, `append` or `update` (its rows matched by the table's key);
  `column_names`, the columns of that table read from a column named otherwise, each by
  `column` with that `name`, never blank, one each at most and none while it fills no
  table; and `lookup`, a column of a one-row table by `table` and `column` beside whose
  cell it is also offered, one of its parameters' columns, or null for none) or an Export (`export`, a button an underwriter presses to take the quote's tables
  out: its `label`; the `tables` it exports, by name, in the order chosen, none twice; and its
  `target`, by `format`, a CSV (`csv`) or an Excel workbook of a sheet per table (`excel`),
  each with its
  `file_name`, its extension left out, `{name}` in it standing for the value of that column
  of `quote_details`, whether a column is headed by its name or its label (`headers`,
  `names` or `labels`) and whether its values are as the quote holds them or as the sheets
  show them, in their columns' formats (`values`, `raw` or `formatted`), and a CSV with the
  `delimiter` that splits its fields (`comma`, `semicolon` or `tab`); or an Excel workbook
  of cells (`excel_cells`), with its `file_name`, its `values`, how it shows its dates
  (`dates`, `yyyy-mm-dd`, `mm/dd/yyyy` or `dd/mm/yyyy`, the first while its file gives
  none) and whether it writes them as text (`dates_as_text`), and its `cells`, each a column of a
  one-row table by `table` and `column`, written into the cell `cell` (an address such as
  `B3`) of the sheet named `sheet`, and its `label`, or its column's name while that is
  blank, into the cell `label_cell` of that sheet (`A3`, say; empty for none), and its
  `empty_text`, the text written in place of an empty value, blank for none, in the order
  chosen, a column in as many cells as it is given; its `blocks`, each a table's rows
  written from a cell, in the order chosen: the `table` by name, its `columns` by name in the order chosen, the cell `cell` of the
  sheet named `sheet` at the block's top-left corner, its `header`, its columns headed
  by their `labels`, their `names` or, with `none`, not at all, and its `column_texts`,
  the texts of its own one of its columns has, by its `column`, none twice: its `label`,
  heading it in place of its label or name, and its `empty_text`, as a cell's, at least
  one of the two not blank, a column renamed in the schema taking its texts with it,
  over any the block still holds under that name for a column the schema no longer has;
  and no `tables`, since its
  cells and blocks say what it writes), an Export writing a file alone, since a saved quote
  is in the store's database already (decided 22 November 2026),
  each placed in its section by its `x`, `y`, `w`, `h`, measured from the section's top-left
  corner and inside it, its `y` plus its `h` at most the section's `height` and its `x` plus
  its `w` at most the sheet's `width`, and with a
  `show_when` of its own, and each Table, Collection and Chart with a `title` and showing
  its `fields`, schema columns each named by its table's name and its own. A `show_when`
  holds `conditions` and whether `all`
  of them must hold, `any`, or at least a whole number of them, 1 or more (`match`); with
  none, the sheet, section, component or field always shows.
  Each is a condition or a group, which holds `conditions` of its own, at least one and no
  group among them, and whether all of those must hold, any, or at least a number of them
  (`match`). A
  condition names a column of a one-row table by its table's name and its own, a test (`op`) and the test's `values`,
  as text: `ticked` or `not_ticked`, with no value, for a True/false column; `filled` or
  `empty`, with no value, and `equals` or `not_equals`, with one, for any other; `one_of` or
  `not_one_of`, with one or more, for a Text or number column; and `above`, `at_least`,
  `below` or `at_most`, with one, for a number or a Date column. A condition on a many-row
  table's rows names the table and the tests a row must pass, all in the same row
  (`where`), each a column of the table other than a numbered index by name, a test and its values,
  every test's column, and a total's, of one block, its inputs or its outputs,
  as a one-row table's condition has them; and which rows: `any` of them or `every` one
  (`rows`), with one test or more; how many, by a test (`op`, `equals`, `not_equals`,
  `above`, `at_least`, `below` or `at_most`) and a whole number of rows, 0 or more
  (`count`); or the `sum`, `min`, `max` or `average` (`total`) of a number column's values
  in them (`column`, not a numbered index), by such a test and a number typed as text (`value`).
  The sample holds, by table
  name, rows keyed by column name, each an input's value as typed: text or a tick. The blank form, which
  `haute init --workbench` writes, is one sheet 1280 wide holding one section 560 tall,
  Haute's own tables alone, `quote_details` and `transaction_details`, and no sample.
- **The form folder.** The form is kept in the pipeline folder's `workbench/`, as files a
  reviewer reads:
  - `form.json`, the index: `version` (3, the folder's format, which fixes what each file
    holds and each setting's default; 2 gave each table a role and its columns in one list,
    and 1 kept each sheet's components in its own file and
    where they sat in a layout file beside it), `name`, `theme` holding the colours set (left out
    while none is), `cover_ends` (left out at `end_of_day`), `amend_days` (left out at 30),
    `schema`, the tables' names in their
    order, `quote_details` first, and `sheets`, the sheets' names in their tabs' order.
  - `schema/<table>.json` for each table the index names, named by the table's name in
    lower case (no two tables' names differ only in case; the index keeps the name as
    spelled): its `rows`, then its `inputs` and its `outputs`, each a list of columns, a
    block with none of its own left out (a file with neither is a table of inputs with no
    column of its own), each column its `name` and `type` and what
    else is set on it:

    ```json
    {
      "rows": "many",
      "inputs": [
        {"name": "item_number", "type": "int", "index": "numbered"},
        {"name": "limit", "type": "float"}
      ],
      "outputs": [
        {"name": "final_premium", "type": "float"}
      ]
    }
    ```

    `schema/quote_details.json` holds only what the
    project sets on Haute's table: each column given something, by `name`, with what it is
    given (a label, group, help, placeholder or number format on any of them; a rule or a
    default on those the underwriter types); the table's rows and blocks and its columns'
    types and order are Haute's and never written. The identity columns are written in no
    table, and a table's index only where it stands, first among its inputs, or first among
    the outputs of a table of outputs alone, though the pipeline's frame of its outputs holds
    it too, with how it gets its values (`"index": "numbered"`, `"typed"` or `"values"`). An
    output holds no rule but `required` (no `min`, `max`, `options` or `options_source`) and
    no `default_value`, but an output-only table's index of values its `options_source`,
    and a True/false output its `validation` and `validation_message`;
    nothing is written as a `key`.
  - `sheets/<sheet>.json` for each sheet the index names, named by its title made a name
    (below): its `title`, `width`, `show_when` and `sections`, each section its `title`,
    `height`, `show_when`, `collapse`, `description` and `components`, where its components sit: each by its name
    with its place, `{"component": "layers", "x": 8, "y": 312, "w": 832, "h": 192}` on one
    line, in the section's order, which is the order they are drawn in where two overlap.
  - `components/<component>.json` for each component a sheet places, named by the
    component's name in lower case: its `type` (`table`, which the document calls
    `tableInput`, `collection`, `chart`, `heading`, `import` or `export`) and its settings,
    but not its name, which is its file's, nor where it sits, which is its sheet's. A pull
    request that only moves or resizes things changes only sheet files, and one that
    changes what a component shows or how it looks changes only that component's file.
  - `sample/<table>.json` for each input table the sample has rows in, named as its schema
    file is: the rows as they stand, an empty row kept, since a row's place numbers it and
    lines it up with the values a column gives its table; each row's values by their
    columns' names and as typed, text or a tick, in the table's column order. A table with
    no rows has no file. A value under a name its table does not hold is kept as written
    and priced nowhere, as a value under a column dropped always was. A column given
    that name later takes the value at the next read; a row that holds the column's own
    value as well is refused at save, naming the row, since a file holds a name once.
  - `previous.json`, while the sample is an MTA or a cancellation: the version of the policy
    it changes, as a request's `haute_previous` holds it (Pricing an MTA, below).

  Only what is set is written. The keys that say what a thing is are always written: the
  index's `version`, `name`, `schema` and `sheets`; a table's `rows`, and its `inputs` and
  `outputs` while each holds a column; a column's `name` and `type`; a sheet's `title` and `width` and a section's
  `title` and `height`, with their `sections` and `components`; each placed component's
  `component`, `x`, `y`, `w` and `h`; a component's `type`. A setting with no default, such as an Import's source or an Export's
  target, is always written. Any other setting is written only when it is not its default,
  and a default written out by hand reads as that setting and is left out at the next
  save. The defaults are the folder format's: a different default is a new `version`.

  Files name things by name. A column is `table.column` (`br_rating.aop_deductible`) in a
  field, a Chart's `category`, a condition on a one-row table, a column look and a query
  parameter, and its bare name where its table is said: in the tests and the total's
  column of a condition on a many-row table's rows, and in an Import's `column_names`. An
  Import names the table it fills, and an Export the tables it writes, by name. A table is
  known by its name and a column by its name in its table, which says its block too, since
  no two of a table's columns share a name: no file, release or quote holds
  an id for either. A rename is a table or column removed and another added: the editor
  changes the name and every reference to it in the form, the quote store keeps the
  removed column, in which saved quotes keep their values through later saves (`$kept`),
  and the renamed column starts empty. Two tables, or two columns of one table, whose
  names differ only in case are refused at save and at read. A reference to a name the schema does not hold is kept as written: the editor shows
  it where it is, as it shows a field on a column dropped, `haute app build` and `haute
  deploy` refuse the form naming it, and nothing reads it as another column. A sheet, a
  section and a component hold no id in a file or a release: a sheet is known by its
  file's name, a section by its title, unique on its sheet, and a component by its name,
  unique in the form whatever its case. A component sits in one place, a section of one
  sheet, and keeps its name wherever it is moved. The editor
  gives each part an id in memory as it reads the form, for selecting and moving it, and
  none reaches a file. A read refuses two sections of one title on a sheet; a component
  placed twice, on one sheet or two, or two placed whose names differ only in case; a
  placed component the folder holds no file for; and a component file no sheet places.
  Two branches that each add a component under one name, or a file left behind by a hand
  edit, can make these, and the message names the files and the component.

  A sheet's name is its title in lower case, each run of characters other than ASCII
  letters and digits one `_`, none at either end, at most 64 characters: "BR Coverages" is
  `br_coverages`. A component's name is the builder's, set in its panel and never shown to
  an underwriter: an identifier, as a table's name is. A component added is named by its
  kind and the first free number from 1, `table_1`, `collection_1`, `chart_1`,
  `heading_1`, `import_1` or `export_1`; a copy, duplicated or pasted, by its original's
  name without a final `_` and digits and the first free number from 2, so `layers`
  copied is `layers_2` and `table_1` copied is `table_2`; a name is free while no
  component has it whatever its case. Save refuses a form the folder cannot hold, naming
  each problem: two tables of one name whatever their case, two columns of one name in a
  table, in one block or one in each, two components of one name whatever their case, a
  table, column or component
  name that is not an identifier (letters, digits and underscores, not starting with a
  digit), a table, sheet or component name Windows keeps (`con`, `prn`, `aux`, `nul`,
  `com1` to `com9`, `lpt1` to `lpt9`, whatever their case), a sheet title that gives no
  name or another sheet's, two sections of one title on a sheet, and a file whose full
  path would pass 240 characters. Every path a save
  writes or deletes is held to the project's write rules first, as every file Haute writes
  is: none through a link, a junction or a reserved name. Files are named in lower case, so
  a rename that changes only a name's case changes no file's name.

  Each file is JSON: UTF-8 text with LF line ends and a final newline, indented two
  spaces, its keys in one order, text as typed, a list of numbers on one line and a list of
  text or of objects one item a line, so every column, field and allowed value is a line
  of its own. Haute reads the folder whole whenever it needs the form and never keeps it,
  so an edit made outside the view reaches the next request; a read takes the files the
  index and its sheets name and refuses any other file in the folder (Failure model). A read takes each
  file's bytes once and the revision is the hash of those bytes; every reader, in the
  editor, another Haute process or the command line, holds the form folder's lock, which
  every save holds while it writes, and reads again when the folder changed while it was
  being read by a writer that takes no lock, such as git outside Haute, so no read mixes
  two saves. A folder that does not exist is refused, pointing to version history, never taken
  for a blank form.
- **Status.** `GET /api/workbench` answers `enabled` and, while enabled, `form`, the form
  folder's path from the project root (`rating/workbench`). The editor reads it once when it starts. While the workbench is not
  enabled nothing in the editor changes on its account.
- **The tables.** `GET /api/workbench/tables` answers each input table's inputs as `tables`, without
  what is typed of a charge in `transaction_details`, as no node reads it, the
  sample quote as `sample`, each output table's outputs as `response_tables`, as the
  pipeline holds them (The tables as the pipeline holds them, below) and as the form defines
  them now. It answers nothing of the columns the quote store keeps beside the form's, which
  the schema editor lists none of (its schema view, below, hides the storage-only fields;
  the field that named them, `store_columns`, was removed on 10 December 2026, nothing
  having read it since the view stopped listing them). It answers 404 while the workbench is not enabled; the tables and the
  response tables are checked as the pipeline takes them (a port's name, `<table>_input` or
  `<table>_output`, a frame label, a column's
  name a frame column's, no name twice) and a breach answers the structured 422 of a public
  contract error; the sample is served unchecked, since a sample that does not fit fails the
  previews that read it and never stops the tables updating. One that is a change its version
  cannot have made to it (An MTA or a cancellation in Preview, below) is served as why, for
  whatever runs the pipeline on it to be refused saying so.
- **Params files.** `GET /api/workbench/params` with a `file` answers the header of that
  CSV in the pipeline folder's `files/params/` and, given a `column`, the column's
  distinct values: each as written, every value text, read as UTF-8 or else
  Windows-1252 (as Excel saves a CSV on Windows), chosen from the file's bytes, trimmed,
  blanks left out, in the order the file first gives them; a column name holding a
  character an earlier save lost (U+FFFD) is refused, naming it, rather than offered as it
  reads. It writes nothing.
- **The form, served and saved.** `GET /api/workbench/form` answers the form as its folder
  holds it now and its `revision`, the content hash of every file in the folder, its path
  and its bytes, and of every params file (each CSV directly in `files/params/`), its name
  and its bytes: a column's allowed values can come from any of them, so a params file that
  changes, as a colleague's pull changes one, makes a form read before it, and a test quote
  typed against it, stale. The form is parsed from the params bytes its revision signs, never
  from the working tree read again. `PUT /api/workbench/form` takes the whole form and the
  `base_revision` it was read at and, under the pipeline save's lock, as every write to the
  project is, so two saves never pass the revision check together, writes each of the
  form's files whose bytes differ from the file's, making the folders it needs, and deletes
  the form's own files it no longer has (a table's or a sheet's that went, a sheet's under
  its old name, a sample whose table's rows went), never a file the index did not name
  (a folder holding one is refused 409, nothing written);
  every write and delete is staged, and when one fails every file is put back as it was. It
  answers the form with its new revision. The files written and deleted are one
  save on the clone's save ledger, captured as the pipeline's save captures the files it
  wrote and through the same capture: no repository, no capture; no working branch
  chosen leaves the files uncaptured with a warning; a missing git identity leaves the
  files uncaptured and is reported for the editor to ask for; a capture that fails is a
  warning, and leaves the files uncaptured too. The response says what the
  capture gave (`git_sha`, `warnings`, `identity_required` and the files left
  `uncaptured`, as every write's response has them), the editor keeps an uncaptured file
  until the one capture route takes it, and from its first captured save on each file is
  tracked, so a milestone's sweep takes an edit made to it by hand. A folder whose revision
  is no longer `base_revision`, edited by hand or by a branch switch, is left as it is and
  the save is refused with 409 and a `stale_document_revision` detail, as the pipeline's
  save refuses a stale document; the view, when its last save lost its answer and the
  folder holds exactly what that save sent, takes the folder's revision and saves again,
  since that save is what changed it. A save always names a revision: the folder is there
  before the first one, made by `haute init --workbench`. The check, the writes and the
  capture hold the repository's lock, as a branch switch does. A form that is not one,
  that the folder cannot hold (The form folder), or whose files would not read back as a
  form, is refused 422 with the place and reason
  of each refusal, never the form sent back, and a form giving one id to two sheets,
  sections or components is refused naming the id. Both routes
  answer 404 while the workbench is not enabled.
- **The view.** While the workbench is enabled, a view switcher at the bottom of the left
  palette offers "Pricing", the pipeline editor, and "Workbench".
  - **Showing it.** The Workbench view covers the area below the toolbar: its own left
    column, the component palette with the switcher back, and the sheets, which the
    schema's pane slides over from the left when the toolbar's Schema opens it. Meanwhile the pipeline editor stays mounted (live sync, the document and its
    undo history go on) but invisible and inert, its keyboard shortcuts, Ctrl/Cmd+Enter and
    React Flow's delete and pan keys off and its floating menus closed, so a key pressed in
    the view never edits the hidden pipeline. The Git, Assistant and Files panels open
    beside the view, in the properties panel's place. The Workbench Input's and Workbench
    Output's panels offer "Edit in Workbench", which shows the view.
  - **The toolbar** keeps the brand, the pipeline toolbar's source selector over its
    Pipeline control, and the project's controls (Pipeline files and Local files,
    Assistant, Help, the branch, Save and Commit) and shows the view's own, the same in
    both modes, so the toolbar keeps its layout as the mode changes: the form's Undo and
    Redo and Zoom In over Zoom Out, where the pipeline toolbar has its own Undo and Redo and
    zoom, then Build over Preview, Schema over Display, Reset over Test quotes, MTA over
    Cancel policy and Validation, then, in
    Preview, why pricing the sample last failed; there is no Price and no Clear. Validation
    says whether the sample would be marked final and lists what it fails
    (Validation, under the underwriter app's quote, below). Reset
    starts the sample again as a new quote (the sample, below), and Test quotes opens and
    closes the test quotes' panel (Test quotes, below), pressed while it is open. Schema opens and closes the
    schema's pane in either mode, pressed while it is open. A control the mode has no use
    for stays in its place, disabled, as the palette's components are in Preview:

    | Control | Disabled |
    |---|---|
    | Display | In Preview |
    | Reset | While building, and while the sample holds a new quote's values and nothing else |
    | MTA, Cancel policy | While building, and while the sample is not priced as it stands, lacks an inception or an expiry date, or is a cancellation |
    | Close MTA in MTA's place, Close cancellation in Cancel policy's, while the sample is one | While building |
    | Test quotes | While building, and until the form is read |
    | Validation | While building, and until the form is read |

  - **The schema's pane.** Schema opens the schema editor in a pane that slides in from
    the left over the sheet, under the sheet tabs, covering the sheet's left part without
    moving it; the part it covers takes no presses and no drops while it is open. Every
    column-name cell in `quote_details` uses the existing grey locked-field background,
    including its non-key columns; labels, help and permitted rules remain editable. Its
    right edge is dragged to resize it, from 320px to half the window, or to the width its
    fields take at full stretch where that is wider, and never wider than the sheet's area
    beside the palette, so a narrow window keeps its right edge in view; it opens at that
    width, kept while the editor is open, and its Close, or Schema again, closes it. Opened
    again, it is as it was closed: scrolled where it was, the same tables collapsed, the same column's label
    and rules open and the same search. A search box at its top filters the schema as it is
    typed: only the columns whose name or label holds the text, whatever its case, show, in
    the tables holding one, each open though it was collapsed; with none, "No fields
    match". While it filters nothing is added, moved or collapsed (no Add column, Add table
    or index, no grips, no Alt+Up or Alt+Down, Enter in a name only committing it, the
    collapse toggles off), so each edit is to a column it shows; emptying it, by its clear
    button or Escape, shows the whole schema again as it was. Its environment strip
    chooses one of the environments `haute.toml` declares and compares the form
    with the tables that environment's database holds: Haute reads them through the
    environment's connection in `connections.toml` (the quote store, below) as an unchecked
    environment is chosen and as Check again is pressed, never as the form is edited, counting the
    quotes holding values in each table and column, and changes nothing; the form the view
    holds, saved or not, is compared with what was read as it changes. Each table and column
    of the form is marked where it differs there (missing, renamed from another name, of
    another kind or holding less than the store's type, a table of other rows, taking a null
    otherwise, keyed, holding unique or referring otherwise, under another collation on SQL
    Server, the store's own columns missing, of another kind or holding less), each mark
    saying how, with the quotes holding values it concerns;
    `haute_activity` missing is said above the tables; each table of the store's (one
    holding the quote's reference, as the database names it, and `quote_option`: The
    database's names for the reference, below) and each column of the form's tables
    that the database holds and the form does not is listed with the quotes holding values
    in it, and such a column is paired with a column of its table that the form has and the
    database lacks, chosen beside it, as a rename; a many-row table's index the database
    holds under another name, its key column after the quote's identity, is paired with
    the form's index without being chosen, marked renamed, and the table's key compared
    under the form's names; a table the database keys by the identity alone is one row, and
    by one more column many; the database matching the form is said.
    An environment with no connection, one that cannot be read
    or a database that cannot be reached or refuses the sign-in is said, naming the file and
    the variables to set, never a server, a database, a user, a credential or a value read.
    The comparison is the view's own, neither saved nor undone. Each environment keeps
    its own last read and comparison while this project is open; closing the pane keeps
    them. Explicit column rename choices are shared across these environments and checked
    against each one's catalogue. A choice no longer applicable is reported, never silently
    replaced by adding an empty column. A destination already present with its source absent
    needs no rename, without claiming that a migration ran. Adopting another pipeline
    document, reloading the form, or changing the configured environment list clears this
    session state and ignores its outstanding answers.
    It stays open as the mode changes and as another
    sheet shows, and opening it keeps the selection and the properties panel. While building
    it edits the schema; in Preview it shows the schema read only: a table still collapses
    and expands and a column's label and rules still open, but no field takes typing, no
    select takes a choice, and no table or column is added, removed or moved. Keys pressed
    in it are its own, never the sheet's.

  - **Reviewing database changes.** One compact Database selector sits to the right of
    Search fields on the same row, followed by Refresh and Export SQL. Both actions use
    raised, bordered buttons matching the library toolbar controls.
    Refresh shows a small spinning circle while fetching or comparing, exposes its busy
    state accessibly, and stops on success or failure without changing its label or width.
    The search box is shorter to leave room for the actions, with wrapping on narrow panes.
    Controls shrink with the pane; database failures appear below the shared row. There is no separate database
    toolbar. Local is the neutral choice for editing without a database selected. Other
    choices show only their environment names, coloured red until fetched, orange when
    fetched but differences, unresolved checks or repairs remain, and green when the
    current comparison matches. Refreshing clears the previous result: red while fetching,
    then orange until comparison completes. Status explanations remain available to
    assistive technology and in tooltips. A labelled Refresh button beside the selector
    checks the selected database again; it is disabled for Local and while fetching or
    comparing. Choosing one reads it only if it has not been loaded in the session, reusing the project's persisted
    snapshot when available.
    Editing the shared
    schema compares it with those snapshots without rereading databases. A comparison is
    current only for the form, rename choices and catalogue it was requested for. Each
    successful database fetch is cached locally per project and environment under
    `.haute_cache/workbench/catalogues/`, surviving page reloads and server restarts.
    Snapshots hold schema metadata and counts, not quote values or credentials. The
    database target and sign-in identity are fingerprinted: a changed connection never
    reuses a snapshot of another target. Refresh always reads the
    database and replace its snapshot only on success. There is no automatic expiry;
    the original fetch time is shown as the snapshot time, never the time it was loaded
    from cache. A failed refresh is shown as failed, without displaying an old match;
    the last successful disk snapshot remains intact. Invalid/unreadable cache files
    give an actionable error and can be replaced by an explicit Refresh. Comparisons
    and SQL are recalculated from the current form and rename choices, never cached.
    Compatible means the snapshot's tables support this
    schema, including permitted retained columns; it does not establish compatibility with
    a running app, permissions to run that app, or which migrations were executed.

    With a database selected, each field's usual configuration-summary area shows its
    database status, including matches and pending/failed checks. Hidden managed and
    storage columns remain in every database comparison; missing schema columns enter the
    additions plan. Their differences
    identify the affected field in the table's collapsed Database details and contribute
    to its warning, with no field configuration or rename controls. Manual-repair notes
    remain in the field/table database details. Local, a pending comparison or a failed check hides stale
    table details and warnings. Each visible field's status opens its own database
    details, separate from field configuration. These explain the difference (including
    creation of a missing table) and accept
    the information needed to resolve it. A missing field offers Create a new column or
    an explicit rename from an available database-only column of that table; a shared
    rename can be changed or removed there. Pending comparisons never show an old match
    or accept a new pairing. The configuration button opens only label, help, rules and
    format controls; the database status opens only database information and choices.
    One detail view is open at a time: selecting the other control or another field
    switches views, and pressing the active control closes it. Each control reports
    only its own expanded state. The selected view follows table/column renames and
    survives closing the schema pane. Fixed identity keys offer only database details.
    Database detail cards use short issue titles, plain-language explanations and a
    concrete next step. SQL type names, collation diagnostics and quote counts remain
    available under a collapsed SQL details disclosure. A new column that replaces a
    differently named database field is explained once, with both names and readable
    types: Export SQL adds the new column; moving values and updating a row key remain
    manual work. Type/collation differences on that old column do not become duplicate
    repair tasks when the addition supplies the new definition. Existing-column type,
    blank-value and text-comparison differences explain the required manual change;
    they never imply Export SQL changes existing columns. A column of the field's type that
    holds less than Haute keeps (a `REAL` for a Decimal) is named by its database type and
    widened by hand, never by changing the field's type. Fixed Haute field types direct
    the user to database repair, not an unavailable schema edit. A blocked addition retains
    its specific reason and is never presented as ready to export.
    Without a database selected the normal configuration summaries return. Database-only fields
    are listed in a collapsed section inside their table, with their retention behavior.
    They remain listed during a manual table reshape, where preserving their values is
    part of that migration. A planned field change never hides a separate manual repair
    on the same field. A stale rename remains removable if its target name is reused by
    an index, even though index columns do not offer new rename choices.
    Missing additions are summarised in the collapsed Database changes section.

    Database controls follow the library's existing field sizes, rounded corners,
    focus and hover treatments, muted labels and status colours. Field statuses keep
    their compact dots; failures use the error colour. Expandable database details use
    the same chevron treatment as the schema tables, retaining native keyboard behavior.
    The export dialog aligns its header, content and footer to the standard modal gutter;
    only its content scrolls, keeping Close and Download SQL visible on short screens.
    Secondary actions use the existing quiet icon actions and all controls use theme tokens.

    The schema pane's collapsed Database changes section lists only missing columns, type
    changes and key changes, grouped by table, missing tables labelled New table, type
    changes Type change, a key column renamed for its index Rename and a table keyed by its
    index Key change. Its heading counts columns and tables to add, type changes and key
    changes instead of saying Needs attention; a field the export re-keys reads Rename or Key
    change, not Needs attention, while the change is the SQL's. With none it says No
    additions, not that the database is compatible. It has no migration-review prose,
    retained-field lists, rename decisions, provider/revision metadata or Check environments
    action. The original snapshot time is available in Refresh's tooltip. It uses only the
    current comparison, hiding stale additions during a refresh or schema edit.

    Live SQL export and this list use the same name-based additions plan: each Haute schema
    column absent from its database table is added, and each missing table is created.
    An existing column held under the field's name and of another type (or holding less, a
    REAL for a Decimal) is changed to the field's type in place, each value converted as it
    stands, on SQL Server and PostgreSQL; SQLite, which cannot, gets a note and the change is
    manual (2026-11-23, reversing 2026-11-07's additions only for types). The script is one
    transaction, so a value that does not convert stops it and nothing changes, additions
    included; so does one the new type would change, which the engines convert without a
    word: SQL Server cuts 12.5 to 12, takes a blank or a lone minus for 0 and any number for a
    tick, and writes a number as text to six digits, and either reads 08/02/2026 by its own
    setting. So before a type changes the script holds the table and looks for a value that is
    another once converted, by converting it back or by how it is written: a text becoming a
    number is written plainly, and one becoming a Date year first. No engine turns a number or
    a True/false into a Date or a Date into either, so such a change is manual on every one, as
    any is on SQLite: a note says to change the type back or give the field a new name. quote_details' and the
    identity's types and a table of other rows are never changed. A many-row table's index, known by its place in the primary key whatever it is
    named, moves the key with it (2026-11-23, reversing 2026-11-07's rule for keys too): a
    key column of the index's type and comparison under another name, no column holding the
    index's name, is renamed for the index, keeping its values and the key; a table keyed by
    a column beside one holding the index's name, as a store keyed by its row number made it
    before 2026-11-05 (`quote_row`, the index a column of its own, a numbered one left
    empty), is keyed by that column, a numbered index's only while its column holds no values
    (values there, as a swap of two names leaves them, would be taken for the rows' numbers):
    a numbered index filled from the old key's row number where empty, the index typed as
    the store types it and made to take no null, the primary
    key dropped by whatever name it has and made again as the store makes it, the old key
    column kept taking a null, its DROP commented out. An index value missing or held twice
    in a quote stops the script, changing nothing. SQLite, which cannot change a key, gets a
    note and the change is manual. An index under a new name whose type differs from the key
    column's is added beside it with its note, as before: converted row numbers would match
    no allowed value. The comparison's refusals of such an index's rename, and its notes of
    the old key column, are not blockers while the export re-keys the table. Other columns
    are never renamed or removed, regardless of key, row structure or explicit rename
    choices, and a column the analyst pairs is not converted: renaming a field adds its new
    name empty, at its type, if absent.
    Index/row conflicts cannot suppress unrelated additions within the same table. Matching
    ignores column-name case when deciding whether adding another would duplicate a name.
    New columns on existing tables are nullable; existing data and keys remain intact.
    SQL omits migration, retention and unresolved-rename commentary. Only a problem that
    prevents an addition, such as an invalid provider name, is shown beside that addition
    and in SQL comments. Valid additions remain exportable. The shared renderer still writes
    the script, and the offline API keeps additions and type changes; its plan from an
    earlier form has no catalogue, so an index's rename there is still added with its note.
    Full compatibility checks, saved fields, schema editing and field/table difference
    details remain separate from this additions list; no additions does not imply the
    current app can use the database. Operational guidance belongs in documentation.

    Export SQL validates the connection before showing the query for the selected database,
    with Copy SQL, Download SQL and Close. It has no environment/source selector, refresh
    action, options or change-review disclosures. Opening it never changes the selected
    database or initiates a database fetch. The target is explicitly the current working
    schema, labelled as saved or unsaved, never presented as the deployed release. A plain
    database name identifies the query's destination. General instructions belong in the
    workbench documentation: the window has no explanatory banner or instructional footer,
    and Database changes has no generic manual-work or release-coordination paragraphs.
    Specific change details, SQL comments, unavailable-state errors and action feedback remain.
    Export SQL always opens the query window; it is beside Refresh, not in the pane header.
    When SQL is unavailable, the window explains why. Copy and Download remain disabled
    for Local, Preview, a stale form or a pending/failed comparison.
    The window is rendered above the editor through a document-body portal, keeping the
    schema and workbench open underneath. Closing returns focus to Export SQL.
    If any of these invalidates an
    already-open window, stale SQL is removed or export disabled with an explanation.
    No offline source is offered in this UI; the existing offline SQL API remains available.
    Copy and download failures are actionable errors. Download names the environment and database source.
    Neither export nor saving the schema changes the database or marks it compatible;
    after the database owner runs the SQL, Refresh on the schema pane verifies the actual tables. Changes
    to the form, pairings or environment invalidate earlier displayed SQL until the current
    answer arrives. Project/form adoption and changes to the configured environment list
    clear the comparison and cannot auto-select another database. With no environments
    declared the export window explains that a database must be configured. Rename changes,
    Copy SQL and Download SQL are disabled in Preview. Direct execution, saved migration packages and deployed-release
    selection are outside this workflow.

    Reusing a session snapshot must also check its connection identity. Choosing a
    database or reopening the pane loads its persisted snapshot through the server,
    which validates the current target before reuse. Comparisons carry the snapshot's
    opaque target fingerprint; a changed target or sign-in refuses the comparison and
    asks for Refresh. Opening Export SQL and each Copy/Download revalidate the comparison
    without reading the database. Pending validation hides the previous query; a failed
    or superseded validation cannot copy or download it.

    Compatibility details are independent of the additions plan. Each database-only
    field explains whether its values survive saves, are cleared in an output-only
    table, or need preserving during a manual table reshape. Adding a new column never
    resolves a NOT NULL constraint on a retained source column: the field's resolution
    keeps that separate repair, naming the old column. A collapsed Database checks
    section shows activity-table defects, comparison blockers and unused tables that
    have no field in the editor. Rename choices whose target field or table was renamed
    or deleted remain visible there with Remove rename choice; valid choices on other
    fields and environments are preserved. These details disappear while comparison
    is pending or failed and never enter the additions list or SQL.

  - **Save.** Save and Ctrl/Cmd+S save the project, the same from either toolbar, with a
    focused field's edit included: the form is saved first when it holds unsaved edits or
    a save the ledger did not capture (for want of an identity, or because the capture
    failed), then the tables are fetched afresh, so the Workbench Input's and Workbench
    Output's ports are the saved form's and a connection to a table it no longer has is
    removed (the Workbench Input, below), and then the pipeline is saved, so what is saved
    runs on the form that was saved. A fetch that fails refuses the pipeline's save, with a
    toast saying the pipeline was not saved, rather than save connections the form may not
    hold. A form save refused, as stale or failed, saves no pipeline, so the pipeline is
    never saved over a form the view does not show; and a save of a pipeline document that
    cannot be saved (read-only, or changed on disk under unsaved edits), one asked for
    inside a submodel, or one asked for while the assistant's turn runs, is refused before
    the form is saved, with the pipeline save's own reason, so the form is never saved
    ahead of a pipeline that is not: the fence that disables Save in both toolbars holds
    for Ctrl/Cmd+S and the git flows too, and is read again after each wait, so a submodel
    opened, the assistant's turn started or the document changed while the form was being
    saved or the tables fetched refuses the rest of the save, the pipeline unsaved until
    the next Save. A Save pressed while one runs waits for it and then saves the project
    as it stands, as the form's own saves queue behind one another. Save passes the pipeline
    editor's git readiness gate first, as it does there: with no working branch chosen, or
    a divergent one, the gate's modal opens and the save follows its confirmation. Each
    save is reported as the pipeline's is: "Saved → rating/workbench", the form folder as
    the status names it, and the pipeline's own toast, the ledger commit on the branch indicator, each warning in a
    toast of its own, and the git-identity prompt when the capture waits on one, once per
    session. Which view shows never decides what a save records.
  - **Commit** runs the project's milestone flow, the same from either toolbar: the project
    is saved as Save saves it, and then the milestone is asked for, so what the milestone
    records runs on the form it records; a save refused asks for no milestone. The identity
    prompt's retry, a move's Save first and the Git panel's save before a switch save the
    project the same way.
  - **Guards.** A move, a branch switch, an archive or a delete that would replace the
    working tree asks about unsaved edits in the form as it asks about the canvas, and a
    switch chosen over them reads the destination's form in their place once it has
    succeeded.
  - **Reading the form.** The view reads the form when it first shows and keeps it, with
    its unsaved edits and history, across a trip to the pipeline editor, and reads the
    folder again whenever the pipeline editor adopts its document anew, as a branch
    switched by hand or a change on disk brings: a folder at the same revision changes
    nothing; a changed one replaces the form, its history dropped, while the form is as
    saved, and otherwise the view says the form changed on disk and offers Reload. A
    document adopted while the folder is still being read is read again after it, so the form never ends on the branch
    the read began on. A move reloads the page, and the view reads the form anew when it
    next shows; a switch in place from the Git panel reads the destination's form through
    that adoption, or at once when the switch was chosen over the form's unsaved edits. A
    form that cannot be read is reported in the view, with what is wrong and a way to try
    again.
- **The schema editor.** The form's tables, each with its name, its rows (One row per quote,
  or Many rows) and its columns under three headings: Keys,
  Inputs (sent to the pricing engine) and Outputs (returned by it). Keys comes first and
  shows the quote's identity and, for a many-row table, its index once, with no copies in
  Inputs or Outputs. This includes the identity in `quote_details`. The index keeps its
  existing editing controls; Keys offers no Add action or column reordering. While building,
  every editable table shows both Inputs and Outputs headings, each with Add column even
  when empty. There are no separate Add inputs or Add outputs actions. A new table has
  both empty blocks, with its automatic identity and any index visible under Keys above
  them. Add column in an empty block adds its first Text column, focuses its name, and
  places the keys with the chosen canonical block in one undo step. A block with no
  ordinary columns is semantically absent: it creates no input or output port, and its
  heading and Add column alone do not change the form. Removing or moving away the last
  ordinary column makes that side absent again while leaving its heading and Add column
  available. The automatic keys alone never enable a block, and Enter in an index name
  only commits. Either block's heading and Add column accept a column dragged from the
  other side, including into an empty block, using the same move operation. Preview and
  search offer no Add actions and hide blocks with no visible ordinary fields;
  quote_details keeps its fixed Inputs block.
  This changes only the presentation: the canonical schema still places an empty table's
  keys among its inputs until the existing column operations place them with its blocks.
  Each column has its type, drawn as the step editor's marker for
  the kind (a number, text, true/false, a date) in the data preview's colour and changed
  from it, and its name. The name cells of the quote's reference, `quote_option` and the table's
  index have a thin light blue outline, including the identity in `quote_details`.
  The index is identified by its role, so a renamed
  index keeps the outline and an ordinary column named `table_index` does not acquire it.
  Ordinary fields and store-only columns keep their normal border. The outline remains
  in Preview, preserves the existing fills, and leaves keyboard focus visible; there is
  no key icon or toggle. A many-row table's index offers how it gets its values,
  Numbered, Typed or A row for each value, inside its config panel, and its type is Integer or
  Text alone. A column's label, group
  and help open beside it, the group offered from those its table's columns have, the boxes
  holding no hint text; for an Integer or a Decimal other than the index, its format, decimal
  places and thousands separators, separators ticked under General making it a Number as
  an Explore pivot does; and, for an input, its default in a one-row table (ticked or
  not for True/false, one of the allowed values while it has some, a date for a Date, else
  typed, a number's default, and the allowed values the default offers, shown in its
  format, as a cell's are, and the default as typed while it is typed in), its
  placeholder for any type but
  True/false and Date and its rules: required, which an output takes too, as marking a
  quote final needs a value in it; for a True/false output, Validation in Required's
  place, and, once ticked, the message an underwriter reads while it fails; a range for
  an Integer or a Decimal; and the
  allowed values for any type but True/false and Date, never typed in but read from a
  CSV in the pipeline folder's `files/params/`: its file chosen, then its column from the
  file's header, and the column's distinct values, as written, trimmed, blanks left out
  and in the order the file first gives them, copied in with where they came from as one
  edit; the refresh button beside them reads them again, an edit only when they changed,
  and the blank file takes them away, values typed in as an older form holds them
  included, which the choice shows as typed in. A read answers only while the column's
  source is still the one it began from, so one an undo overtakes changes nothing. What
  stops a file or a column giving them shows under them. Changing a
  column's type drops the rules and the format the new type cannot have, a validation
  and its message when it stops being True/false among them, and its default
  when it becomes or stops being True/false, or becomes a Date while it is not a day.
  Ticking Validation unticks Required. Required's and Validation's boxes show no words
  beside them: their row's name says what each is.
  To the right of a column's name and its buttons, a line sums it up whenever there is
  something to say, cut short as the pane narrows and whole on hover: for any
  column, required, or validation for one; for an input, its range in its own format, its default (in its format, or
  "ticked" for True/false), its allowed values counted with the file they came from and
  "a row each" for an index of values; and, for any column, the format of
  a number column other than a numbered index unless it shows numbers as typed (General with
  automatic decimals): the format's name, a currency's as its sign and code, its decimal
  places when chosen, and "no separators" when they are off.
  Every text field
  commits on blur or Enter, so an edit is one undo step; Enter in the last column's name
  of a populated block adds the next column there, and in any other only commits it, a new column, by
  Enter or its block's Add column, taking the type of the column above it, Text first in
  its block or under its index; a column is dragged by its grip within its block or into
  the other block of its table, or moved by Alt+Up and Alt+Down in its name within its
  block, a table likewise by the grip beside its name or Alt+Up and Alt+Down in it, and a
  new table's or column's name takes the focus. A column moved to the outputs loses what
  only an input takes, its rules but Required and its default, and its values in the
  sample, which only what is typed takes; one moved to the inputs loses its validation
  and its message. A table left with no inputs, its last moved to
  the outputs or removed, loses its rows in the sample, which holds input tables' alone and
  whose save refuses any other's.
  Each change is one edit. A many-row table's index (above) is first after the quote's
  identity in the block it belongs to, `table_index` until renamed, which neither a drag
  nor Alt+Up and Alt+Down moves or passes and which has no remove; it is renamed as any
  column is, its label is what the sheets show, its type is Integer or Text, and how it
  gets its values is chosen inside the panel opened by its config button: Numbered, Typed (the underwriter's in an input
  table, the pricing's in a table of outputs alone) or A row for each value, whose params
  file and column appear in that same panel, chosen as allowed values are and refreshed
  the same way. The kind choice is shown only while the config panel is open, never
  beside the field name; opening or closing it changes no schema or undo history, and
  in Preview it opens with its controls disabled. Taking its
  values away, or choosing Numbered or Typed, leaves it numbered or typed, its allowed
  values gone; it takes no Required, range or default, and a placeholder while it is typed
  alone. The editor gives a table its index, numbered, in the same edit, as it switches to
  many rows; moves it, its name and its settings kept, to the head of the outputs after the
  identity as a table holding outputs loses its last typed input, and back to the inputs as
  it gains one or loses its last output but the index; and takes it away, with what shows
  it, as the table switches to one row. Switching a table to many rows clears its columns'
  defaults.
  Removing a column or a table a sheet shows, a
  sheet's, a section's or a component's condition tests, or an Import or an Export uses,
  asks first, and takes it off the
  sheet, out of those conditions, out of the Imports and Exports and out of the sample: a
  column takes a test of a list's
  rows on it alone, the list's condition going with it once it has no test while it needs
  one (in any or every row) or when it totals the column; a group left with none goes with
  them; a table takes every condition on its rows; a column takes the name an Import
  read it from and the parameters it gave a value; and a
  table leaves the Import that
  filled it filling none, its column names gone too, takes the parameters its columns
  gave, and stops being exported, with the name it was written to. An Export to a
  workbook of cells keeps them: its cells and its blocks' columns, and a removed table's
  blocks, still name them, each a problem until it is changed or taken away, so nothing
  the workbook held goes from it unseen, and the question says which Exports keep them;
  a column or a table given the name again is the one they write. Renaming a table or a
  column renames it wherever it is used, an Export's cells and blocks too. The editor says what would stop
  the schema being the pipeline's tables: a table's name is an identifier, unique whatever
  its case, and its ports, the name with `_input` and with `_output`, are held to the port
  rules the Quote Input's labels are held to (an identifier, none of the document's
  reserved labels), a column's name is an identifier that is not a Python keyword,
  as the server holds it, unique in its table across its blocks, an input
  column's range must not be inverted and its allowed values must be of its type and
  read from a params file, not typed in, as an older form may hold them, True/false and
  Date columns can have none, an index of values must have allowed values that stay
  distinct in its type, a Text one's each within the character and UTF-16 limits above, and a default must be a value its column
  takes: a tick for True/false, else text of its type, within its range and one of its
  allowed values. Haute's `quote_details` table, first, keeps
  its structure and its place: its name and rows, its inputs alone and its columns' names,
  types and order are fixed, it is neither deleted nor given a column, and no table moves
  above it. Its schema view shows nine fields: the quote's reference and `quote_option`
  under Keys, without configuration buttons, `quote_option` locked and the reference's
  name cell taking typing while building, and `quote_name`, `insured`, `broker`,
  `inception_date`, `expiry_date` and `is_renewal` under Inputs, with labels, groups, help,
  defaults, placeholders and rules where applicable, `expiry_date`'s holding too, as **Cover ends**,
  whether cover ends at the End of the day or the Start of the day, and
  `validation_passed`, which the app sets, with a label, group and help and no default or
  rule, shown so a sheet can show
  whether the saved quote passes its checks. Its field count is nine. `transaction_type`, in
  `transaction_details`, holds the form's other setting, as **Amend for**, the days after binding
  a quote can be amended for, which its line in the schema view says. The
  remaining managed fields (`stage`, `assignee`, `archived`, `created_date`, `created_by`,
  `modified_date`, `modified_by`, `haute_version`) and the storage-only fields are
  hidden in Build, Preview and schema search. Existing forms, field settings, sheets,
  runtime behavior and SQL definitions are preserved; this is schema-pane visibility
  only. A user column with the same name in another table remains visible and editable.
  `transaction_details`, second, keeps its name, rows and place likewise, and takes columns of the
  project's own: its schema view lists the ten of Haute's columns the underwriter or the app fills under
  Inputs and `full_term_premium` under Outputs, the project's own after them in each, and the three Haute
  works out under **Worked out by Haute** (What each entry charges, below).
  Renaming the reference there is one undo step that renames `quote_details`' column, the
  head of every table and every use in the form: a field, a chart's category, a
  condition, a column look, a query parameter, an Import's column names, an Export's
  cells and blocks, the sample, and an Export's file name, whose `{quote_reference}`
  becomes the new name in braces. A name the reference cannot take (above), or one a
  column of any table's own holds whatever its case, its index included, is refused
  saying why, as a column's rename is, the name left as it was. It keeps its key
  outline, takes no label or rule, and is not moved or removed.
  Every other table's reference and
  `quote_option` appear in Keys, locked,
  their names on a grey lighter than the pane's: not
  renamed, retyped, moved or removed, and taking no label, group, help, rule, default or
  format; a table added has them at once, under Keys, and an index goes after them. Their
  canonical placement and their presence in the pricing request and response are unchanged.
  The sheets are
  never offered them: a component's fields, a Show when's columns and a
  Chart's rows leave them out. Storage-only columns are not listed as schema rows.
  Database problems with hidden columns remain accessible in the table's database details.
  Keys follows
  the same name-or-label search as other fields and is hidden when none of its columns match;
  it remains visible in Preview with its controls read only. Label and rules is shown
  for configurable fields; fixed identity keys have no configuration button. Where
  it's used, an eye beside it on every field, keys and quote_details' included and in
  Preview too, opens under the field the sheets that use it, in the sheets' order, each
  by its title over what on it does: the sections whose own Show when tests it and the
  components that show it, a Chart labelling its rows by it among them, those whose
  Show when tests it, and the Imports and Exports that read it, give a parameter it or
  export its table, each by its name beside its kind's mark alone; a sheet whose own
  Show when tests it is listed too; what Remove counts, sheet by sheet. A
  field nothing uses says so. Opening it closes the field's other details, and it
  changes nothing. Remove
  is shown only for removable columns, never for keys or quote_details fields.
- **The sheets.** A sheet is a canvas on an 8px snap grid as wide as its width and as
  long as its sections, drawn at the zoom from its viewport's top-left corner, so it
  stays beside the palette and under the tabs: zooming out draws it smaller, the canvas
  to its right and below it, and it is scrolled across while wider than the viewport. Its tabs run along the top: the sheet showing is
  marked, a plus adds a sheet named in turn, double-click renames one, a tab dragged onto
  another moves its sheet there, as Alt+Left and Alt+Right move the focused tab's sheet a
  place, the tab keeping the focus, each move one undo step and the sheet showing still
  the one that shows, and the showing sheet's own panel
  deletes it (the properties panel, below), while another sheet remains; the
  schema and the sample are untouched. A sheet is a stack of its sections, each a strip
  across its whole width as tall as its height, one under the next in their order, the
  sheet ending where the last one ends, so a taller section is a longer sheet; a new
  sheet is as wide as the last and holds one section, 560 tall, so the whole sheet is one
  section until another is added. A
  section is added from the palette (below) like a component, and drawn on the sheet:
  while building, each section sits under a bar 24 tall across the sheet that names it,
  with a grip, its title, an eye while it has conditions (Shown when, below), a fold mark
  while the underwriter can close it (Collapsing, below) and a mark in
  the warning colour while it has a problem, so the sheet is 24 taller per section while
  building than in Preview. Pressing a bar, or Enter or Space on it, selects its section
  and opens the section's panel, the section outlined in the accent colour; a bar dragged
  up or down past others moves its section there, a line marking where it would go, as
  Alt+Up and Alt+Down move the focused bar's section a place, the bar keeping the focus;
  the selected section has a handle under the middle of its bottom whose drag sets its
  height, on the grid, never less than its components reach nor than 48, and a
  double-click on it fits the section, 16 below its lowest component, or 48 with none.
  While the sheet's own panel is open (the properties panel, below), the sheet has a
  handle at the middle of its right edge whose drag sets its width, on the grid, never
  less than its components reach nor than 240, and one under the middle of its bottom
  whose drag sets its height through its last section's, so the sheet ends where it is
  dragged to, on the grid, never less than that section's components reach nor than 48
  for it. While a section's handle or the sheet's is dragged, the viewport scrolls over no
  less than the sheet as pressed, so a sheet growing shorter or narrower never scrolls the
  edge away from the pointer; the scroll settles once the drag ends. Each is one undo step. A component stays inside its section: dragged, nudged, dropped
  or copied, it stops at the section's top and bottom, never lying across a border, and
  moves into another section only as its top edge goes over that one; resized past the
  bottom, it grows the section, pushing the sections under it down, as does a component
  dropped or moved into a section shorter than itself. A section never shrinks of its own
  accord. So a component stays inside the sheet's width: dragged, nudged, dropped or
  copied, it stops at the sheet's left and right edges, one dropped beside the sheet
  landing at the nearer; resized past the right edge, it widens the sheet, as does
  a component dropped onto a sheet narrower than itself, and the sheet never narrows of
  its own accord. A component is drawn in its
  section where the form places it: a Table as a grid of its rows with a column per field it shows, an
  input table's numbered index numbering the rows as the grid does, a typed one taking the
  underwriter's typing as any input does, one of values showing each row's value, and a table of outputs
  alone's index showing the value of the answer row the grid row lines up with, a dash
  before a price and on a row no answer row reaches, under a header of its labels, as written unless `header` is
  `caps`, in capitals, that stays in view as
  the rows scroll and is ruled off from them whatever the gridlines, drawn as its options
  say: its rows numbered in a column of their own unless `row_numbers` is off, compact rows
  (28px) or comfortable ones (36px), a line between rows and before each output column
  (`rows`), between every column too (`all`) or none at all (`none`), every other row
  shaded unless `striped` is off;
  transposed (`transposed`), the same grid on its side: a line
  per field, labelled at its start in the header's look but never bold, the labels
  staying in view as the rows scroll across and ruled off from them, and a column per
  row, 160 pixels wide, the grid as wide as its labels and columns rather than its frame,
  numbered above unless `row_numbers` is off; an index it shows heads the columns instead
  of taking a line, its label starting a header row under the numbers and each row's
  value, typed there while the index is typed, centred over its column in the header's
  weight; the numbers and the index's row stay in view as the fields scroll down, ruled
  off from them under the last; its stripes are its lines', its gridlines run between its
  columns, the rows as drawn (`rows`), between its lines too (`all`) or nowhere (`none`),
  and an output field is ruled off above its line; showing groups (`groups`), while a field
  it shows is in a schema group, each run of fields side by side in one group headed
  by one cell naming it, the name centred whatever its `header_align`, a row of them
  over the labels with each name ruled under inside its cell, so groups side by side
  stay apart, and a blank cell over a field in none and the numbers, or, transposed, a
  column of them before the labels, which stay in view beside it; and its look as a spreadsheet's is set: its values
  at its `font_size`; its labels at their size, bold unless `header_bold` is off (transposed,
  the index's row heading its columns bold and the labels down its side not), wrapping
  across their column with whole words kept rather than cut off while `header_wrap`, and
  turned as `header_orientation` says, reading upwards, downwards or their letters stacked
  one under another, at the header's foot, centred across their column and setting it no
  least width, a turned label that wraps starting a line beside it past 128px, the group
  names staying level; its lines, the gridlines, the rule under its header, the line
  before an output and a group's rule, in its `grid_color` and `grid_weight`, the
  gridlines in its `grid_style`, the rules solid; its frame in its `frame_color` and
  `frame_weight`, the rule under its title in that colour; its header strip in its
  `header_color`, its labels and group names in its `header_font_color`, its labels across
  their column as its `header_align` says; and each column's
  own look over the Table's: its label's fill and font, its cells' fill, drawn over the
  stripes and the output shade, their font, on an index's numbers and a dash too, and
  weight, where its values sit across it, as its type puts them while `auto`, and where its
  label does, as the Table's `header_align` says while its own is `auto`, and as its values
  do while both are, and its width, exactly that wide, the
  grid as wide as its columns rather than its frame once every column has one;
  transposed, a column's look is its field's line, or an index's row heading the columns,
  its values there centred while its `align` is `auto`, its label the line's label, and
  it has no width; a Collection as boxes, its columns across, their labels above
  them or, while `labels` is `beside`, beside them, a tick box in a box as the other fields
  are, the boxes compact (28px) or comfortable (36px) as its `density` says, and each
  spacer a gap across its whole width where it sits among the fields, the fields after it
  starting a new row below the gap; and its look as a Table's is set: its values at its
  `font_size`; its labels at their size, in capitals or as written, bold only while
  `header_bold`, wrapping with whole words kept rather than cut off while `header_wrap`,
  in their `header_font_color`, across their field as `header_align` says, at its start
  while `auto`, and, given a fill, drawn as a cell, padded, and beside its box as tall as
  it; a label beside its box `label_width` percent of its field wide,
  else two fifths of it, either never leaving its box narrower than 24 pixels, or what its
  box leaves while the box has a width; its boxes' borders in their
  `box_style`, `box_weight` and `box_color`, and each box `box_width` wide, else what its
  label leaves, never wider than its field, its value across it as `box_align` says, as
  its type puts it while `auto`, and a narrower box under its label across the field
  likewise, at its start while `auto`; its frame in its `frame_color` and `frame_weight`, the
  rule under its title in that colour; and each field's own look over the Collection's:
  its label's fill and font, its box's fill, over the input and output fills, font and
  weight, where its label and its value sit across it, each as the Collection's sit while
  `auto`, and its box's width; each of the two in a frame, a border round the panel's
  colour, unless `frame` is off, when it sits on the sheet as its title and fields alone,
  all in the sheets' colours (below);
  a Chart as its type draws the values it plots (Charts, below); a Heading as its
  text (Headings, below). Each field of a
  Table or a Collection shows its label (its column's, or the name made readable), a star for
  a required input, a mark showing its help when it has some, a hint at its type (a
  dropdown's chevron, a date's calendar), an empty cell blank or showing its column's
  placeholder (a number column's, while it is a number, in its format), a number in its
  column's format (a percent the value times 100, so a
  fraction typed into an input, 0.125, shows as 12.5%; an input as typed while it is typed
  into), an output column shaded, and "Missing column" when its
  column is gone.
  Dragging a component moves it, into the section its top edge is over (the first while
  above them all, the last while below them all), kept inside that section; selected, it
  has eight handles that resize it, no smaller than its kind's minimum and never above its
  section's top, a resize past its bottom growing the section. Positions snap to the grid, pointer movement is
  divided by the zoom, and a move or a resize is one undo step, a click that does not
  move, or a drag held at a limit or brought back where it began, recording nothing, so
  redo still stands. A field in the panel typed into and not yet committed commits, as an
  undo step of its own, as any drag on the sheet or out of the palette starts, and as the
  empty sheet is pressed. Pressing the empty sheet deselects. A component takes the
  keyboard's focus too: reached by Tab, it is selected, so the sheet's keys work without a
  pointer. The components are read, and reached by Tab, in the order they sit on the sheet,
  section by section and, within a section, row by row from the top and left to right along
  each row, whatever order they were added
  in: a row is the topmost component not yet read and every one beside it, starting above
  its middle, so a Heading placed above a section is read before it and a label a little
  lower than the box beside it is read with it. Where two overlap, the one added later is
  drawn over the other (a copy just over its original) and the selected one over both. A component with a problem (no fields, a Heading with no text, a column no longer in the schema, a table
  of the other kind, tables whose rows do not line up, a Chart's field that is not a number
  or is an index, a pie of many rows with more than one field, an Import's or an Export's
  (Imports and Exports, below), or one of its conditions',
  Shown when below) gets a dashed frame in the warning colour naming the problem, on hover and to
  a screen reader. One with no fields asks for them, while building, from the panel on
  the right; in Preview, which has no panel, it is its frame alone, as a Heading with no
  text is. The zoom runs from 25% to
  200% in steps of 10%; the sheet showing is fitted across the viewport, never past 100%,
  when the sheets first show for a form read (a zoom chosen since is kept across a trip to
  the schema or the pipeline editor) and on Ctrl/Cmd+1.
- **The palette.** The view's left column is Haute's palette shell with a Section and a
  Heading, in the structure colour, a Collection, a Table and a Text Box, in the entry colour, a Chart,
  in Explore's colour, an Import and an Export, in the data colour the Data Input and the
  Data Output have, and the switcher under them. A Section dragged onto the sheet
  shows a line across it where the new section would start, and released there starts it:
  inside a section, at the grid line nearest the pointer, moved to the nearer edge of any
  component the line would cut through, so it never runs through one, and never less than
  48px down the section, the least the section above can be (nearer its top than that,
  before the section or at the first clear line that far down, whichever is nearer the
  pointer), so the line drawn is where the section starts, it splits that
  section there, the components below the line moving into the new one and keeping their
  places on the sheet, the section above keeping the height above the line; on a
  section's bar or at its very top it goes in before it, at its very bottom after it, and
  below the last section at the end, empty and 160 tall. Either way it is named in turn,
  "Section N", always shown, selected and one undo step. A component is dragged out of it onto the
  sheet: a chip follows the pointer until the sheet shows a ghost where the component would
  land; released there, it is added to the section the ghost's top edge is over, as a
  dragged component moves (a Table 720 by 200 with 3 rows, numbered, compact,
  lined between rows, striped and not fixed, a Collection 720 by 120 with 3 columns
  across, a Chart 480 by 280 of columns, upright, unstacked, its rows numbered, its legend
  at the bottom and no data labels, a Heading 480 by 48 of medium size, aligned left, a
  Text Box 480 by 120 holding no column, an
  Import 160 by 40 labelled "Import", from a CSV whose delimiter is found from the file,
  filling no table and replacing a many-row table's rows, an Export 160 by 40 labelled
  "Export", of no tables, to a CSV named by the form's reference and option in braces
  (`{quote_reference}-{quote_option}` in a form that renames nothing), headed by the
  columns' names, its values as held and its fields split by commas),
  showing nothing yet, named by its kind and the first free number (`table_1`), and
  selected.
  A click adds nothing. Each item is a button in the tab order: Enter or Space adds its
  component, at that size, into the selected section, else the selected component's,
  else the sheet's first, at the first place free there (a grid step in from its top and
  left, 16px clear of the others, row by row from the top, else below them all, the
  section growing to hold it), selected and given the focus so the arrow keys move it, one
  undo step; Section adds a section after the selected one, or the selected component's,
  else at the sheet's foot, selected. The palette shares the node palette's open state, so collapsing it
  in either view collapses both; collapsed, it is the reveal strip with the compact
  switcher under it.
- **The properties panel.** Selecting a component opens its panel on the right, Haute's
  side panel resized from its left edge, where the Git and Assistant panels open while
  they are closed: the component's kind and its title; its Show when (below); once it shows a field, its layout,
  the rows a Table's grid starts with (1 to 50), whether they are fixed and whether it is
  transposed, or a Collection's columns across (1
  to 12), a value outside the range refused at the field, a Table's look (its density,
  its text size, its row numbers, its groups and its stripes; its header's Case,
  Capitals or As written, its Size, Auto or one of the sizes, its Direction, Horizontal,
  Rotated up, Rotated down or Stacked, its Fill and Font, and whether it is Bold and
  wraps; its Lines, the Gridlines, their Style, Weight, Thin, Medium or Thick, and Colour;
  its Frame and, while framed, the frame's Weight and Colour; and its Columns, each in its
  order opened in turn to its own look, its header's Fill, Font and Align, its cells' Fill
  and Font and Align, each Align Auto, Left, Centre or Right, its Width, blank for Auto, a whole number of
  pixels from 24 to 1000 otherwise refused at the field, not while transposed, and Bold,
  with Clear while it has a look, which leaves its Show when, and then its Show when, edited
  as a component's is, a column with a look marked in the list and one with conditions
  carrying an eye there; a colour picked
  as the sheets' colours are, shown as it is picked and one undo step, a pick that an undo
  or a redo made while its picker has the focus finishes first committing nothing more as
  the picker is left, and a column that stops being shown losing its look and its Show
  when), a
  Collection's look, set as a Table's is (its density and its text size; its Labels,
  their Position, Above or Beside, while beside their Width, blank for Auto, a whole
  percentage of the field from 1 to 99 otherwise refused at the field, their Case, Size,
  Align, Fill and Font, and whether they are Bold and wrap; its Boxes, their borders'
  Style, Weight and Colour, their Align, and their Width, blank for Auto, a whole number
  of pixels from 24 to 1000 otherwise refused at the field; its Frame and, while framed, the frame's
  Weight and Colour; and its Fields, each in its order opened in turn to its own look, its
  label's Fill, Font and Align, its box's Fill, Font and Align, Width and Bold, with Clear while
  it has a look, and its Show when, as a Table's columns have them, marked in the list as
  theirs are; its colours picked as a Table's are, and a field that stops being shown losing
  its look and its Show when), a
  Chart's chart (its type, Column, Line,
  Area or Pie; while it plots many-row tables, what labels its rows, "Row number" or a
  column of a table whose rows line up with its fields, other than a numbered index, by
  table and label; its legend, Bottom, Top, Left, Right or None; and whether it is stacked, horizontal
  and shows its values as data labels, a pie being neither stacked nor horizontal), and
  the order of the fields it shows, moved
  by dragging or Alt+Up and Alt+Down, each with a cross that stops showing it, and in a
  Collection's its spacers among them, each a row moved as a field is, with a cross that
  removes it, and Add spacer under them adding one after the last field; and its
  fields, ticked from
  the schema tables of its
  kind, many-row tables for a Table, one-row tables for a Collection and any table for a
  Chart, each table
  collapsible with how many of its columns show, its inputs and then its outputs under
  those headings, each column with its type's
  icon, its name and its label, a Chart's columns other than numbers and a numbered index
  disabled,
  since a Chart plots numbers. A search box over the tables filters them as it is typed,
  as the schema's does: only the columns whose name or label, as the list shows it,
  holds the text, whatever its case, show, in the tables holding one, each open though
  it was collapsed and its collapse toggle off; with none, "No fields match". Emptying
  it, by its clear button or Escape, shows them all again; it is the component's own,
  kept as its panes change and empty for the next component selected. A ticked column
  the search hides stays ticked, the component still showing it. Fields are held by table and column name, in the order
  ticked, and a rename changes them with it. A Collection's spacers keep their places among its
  fields: a field it stops showing, unticked, crossed out or gone from the schema, takes
  its place in the count with it, a field ticked goes after any spacer at the end, and
  one left showing no fields keeps no spacers.
  A grid holds one kind of row, so once a Table shows a
  field, tables whose rows do not line up with it are greyed out with their unticked
  columns disabled; a table's inputs and outputs always line up, row by row, a table whose
  index is numbered with no other, two tables whose typed indexes share a name and a type
  line up by value, and two whose indexes take their values from the same params file's
  column and are of one type line up by value. A Chart's fields and the column labelling its rows line up the
  same way, the first of them deciding, and one-row tables all line up with one another.
  With several input tables, the first table's rows give the display order; an index
  found only in a later table adds a row at the end. A missing row shows blank cells,
  never another row's values. Typing into such a cell creates that table's row with the
  displayed index. Edits and row deletion target the underlying rows by this mapping.
  Unkeyed rows remain editable placeholders, shared in order while their indexes are blank;
  repeated indexes remain separate rows and keep their validation errors.
  With no table of the component's kind in the schema, the panel says so and offers the
  schema. A Table's and a Collection's panel puts these in two panes under its header, as
  Haute's node panel puts an Explore node's in panes: **Config**, the data it shows, its
  order and its fields, and **Display**, how it shows them, its title, its Show when, its
  layout and its look; the tabs are drawn in the component's colour, Config first,
  and the pane chosen for a component is kept for it while the editor is open. A Chart's
  panel stays one list. Every component's panel starts with its **Component name**, at
  the top of its Config pane, or of its one list for a Chart, a Heading and a Text Box: a text field
  committed on blur or Enter as one undo step, a name that is not an identifier or that
  another component has, whatever its case, refused at the field saying which, the
  component keeping its name. A Heading's panel has its text in the title's place and its description under
  it, each committed on blur or Enter, its Show when, and its look: its size, Large, Medium
  or Small, and its alignment, Left, Centre or Right, one of three toggles the arrow keys
  also move between. A Text Box's panel has its Field, a select of every one-row table's
  Text inputs, grouped by table and each by its label, but those the underwriter app sets
  ("Choose a Text column" for none, a column it holds that it can no longer take shown
  first, disabled), and its Show when. An Import's and an Export's panels are in the two panes too:
  **Config**, what it does, and **Display**, its Label, committed on blur or Enter, and its
  Show when. Config starts with its Format, CSV, Excel or SQL, three toggles the arrow keys
  also move between, a format chosen starting with a new component's settings for it but
  for an Export's file name, which every file keeps, and its headers and values, which a
  CSV and an Excel workbook of a sheet per table share. An Export's Excel holds either
  layout; choosing Excel from another format starts a sheet per table.
  An Import's then holds its format's settings: a CSV's Delimiter (Auto, Comma, Semicolon
  or Tab); a workbook's Sheet, blank for its first, and Header row, a whole number from 1
  to 100 otherwise refused at the field; or a database's Connection and Query, each
  committed on blur, and Parameters, a row for each `:name` the query holds outside its
  quoted text and comments (a `::` cast is none), in the order it first holds them, each
  with a select of the inputs of the one-row tables, by table, each by its label,
  "None" while it has none, a parameter the query stops holding losing its column with the
  same edit, and a column given a parameter it does not hold, as a hand edit can leave
  one, a row of its own with a cross that takes it away. Then Into, a select of the input
  tables, "None" first, a table chosen
  dropping the column names given for the last; while it fills a many-row table, Rows,
  Replace, Append or Update by key; and while it fills a table, Columns, a row for each of
  the table's inputs an underwriter types (neither the quote's identity, a numbered index
  nor an index of values, nor an output, and in quote_details no column the app sets, but
  a typed index), each with its type's icon, its label, and
  the name it is read from in a text field showing the column's own while it has none,
  committed on blur or Enter, a blank one taking the column's name away, and a name given
  a column it cannot fill a row of its own, the column's label or "Missing column", with a
  cross that takes the name away. An Export's then
  holds, to Excel, its Layout, Sheet per table or Cells, a select, a layout chosen keeping
  the file name and starting the other's settings afresh; a file's File name, a CSV's
  Delimiter (Comma, Semicolon or Tab), but for Cells Headers (Names or Labels), and
  Values (Raw or Formatted, a workbook of cells Formatted until Raw is chosen), and for Cells Dates (yyyy-mm-dd,
  mm/dd/yyyy (US) or dd/mm/yyyy (UK)) and a Dates as text tick; or a
  database's Connection. Then, of Cells, Cells: the workbook's sheets, as the
  workbook makes them, those its cells name in the order first named, then those only its
  tables are written to, then those added and holding nothing yet (a name matched whatever
  its case, as Excel matches it, shown as first spelled), each a group that is opened and
  closed, open to start: its header, a toggle, its name in a text field committed on blur
  or Enter (a new name, refused while blank, while Excel would refuse it or while another
  sheet, one a table alone is written to included, holds it, renaming the sheet of each of
  its cells and of each table written to it, in one change, whether or not it holds cells,
  the focus staying in the name while it was there), how many cells it holds and, while
  any table is written to it, how many tables, and a warning mark while one of its cells or
  tables clashes; under it, while
  open, a row for each of its cells in order, as a schema column's row is drawn: a grip it
  is dragged by, and Alt+Up and Alt+Down moving it, the order the cells of every sheet in
  turn, a cell moved past its sheet's first or last going to the sheet before or after,
  dropped on another sheet's cell taking its place in that sheet, or on another sheet's
  header going last in that sheet; its number in that order; its column's label, or
  "Missing column" for one the schema no longer holds; on one line after it, its address
  (`B3`), its label's address and its True/False text while it has them; a settings
  button opening its settings under it, one cell's at a time, the open cell staying open
  as it or another moves, is added or is taken away, and none open after a change from
  outside the list (an undo's); and, under its cells, Add a cell to the sheet, a
  `ColumnSelector` of the columns a cell can be given drawn as a quiet "+ Add a cell" text
  action, a column chosen
  adding a cell of it under the sheet's last cell, in the cell under that cell's, its label
  in the cell under that cell's label while that cell has one, or in `A1` with no label in
  a sheet with none. A sheet keeps what its rows hold (a cell's open Custom) while the
  sheets around it change. Under the sheets Add a sheet, a dashed add button as wide as the
  pane, a sheet named `SheetN` (the first such
  name no sheet holds) shown last, open and holding no cells until a cell is added to it
  or moved into it, with a cross while it holds no cells and no table is written to it,
  that takes it away and forgets it was closed; a sheet holding no cells is not saved. A cell's settings: Field, a searchable
  `ColumnSelector` of the one-row tables' columns as a sheet shows them, each as
  `table.column` with its label and its type, searched by any of them, a column the schema
  no longer holds, or no longer of a
  one-row table, shown and marked but never offered; Cell, in a text field committed on
  blur or Enter, the address trimmed and taken in capitals; Label position, a select of
  None, Above, Under, Left, Right and Custom, read from where the label is (None while it
  has none, one of the four while it is that cell next to the cell, Custom anywhere else),
  a position past the sheet's edge, or any while the cell's address is not a cell,
  disabled; a position chosen puts the label in that cell, None takes it away, and Custom
  shows Label cell, its address in a text field committed on blur or Enter, trimmed and
  taken in capitals, staying shown until another choice; while the label is in a position,
  a new address for the cell takes its label with it to the same position, in one change,
  the label left where it is when the new address has no such cell; while Label position
  is not None, Label, the text written there (decided 16 December 2026), in a text field
  showing the column's name while it has none of its own, committed on blur or Enter,
  trimmed, a blank one going back to the column's name, kept while Label position is None
  and taken away when the cell is given another column, as it named the last; while its
  column is not True/false or it holds one, When empty, the text written in place of an
  empty value (decided 16 December 2026), in a text field committed on blur or Enter,
  trimmed, a blank one leaving the cell empty, taken away too when the cell is given
  another column; and, while
  its column is True/false or it holds True/False text, True/False: a select of
  TRUE / FALSE (Excel's own), X / blank, blank / X, Yes / No and Custom, Custom showing a
  True and a False text field committed on blur or Enter, Custom chosen from TRUE / FALSE
  writing the blank True and False its fields show, a cell given a column that is not
  True/false losing its text; and at their foot Remove cell, in the danger colour, asking
  "Remove cell n, its label?" with where it stops writing (its sheet and address, and its
  label's address while it has one), Remove in the danger colour, and taking the cell away
  only on Remove. The cells are written in the order shown, each sheet's together: a form
  whose cells interleave sheets is shown grouped, and written grouped at its next change of
  the cells, which leaves the workbook as it was, each sheet then written under the
  spelling its cells first name it by, its tables' too, as Excel holds two spellings as
  one sheet. A sheet stays closed or open as it was left, while the editor is open. Then Tables: for each block in order, its table's name, or
  "Missing table", with a cross that takes the block away; its Sheet and its Cell, the
  address of its top-left corner, in text fields as a cell's are; its Header, a select of
  Labels, Names or None; while one of its columns is True/false or it holds True/False text,
  its True/False, as a cell's, for every True/false column it writes; its columns in order, each by its label, or "Missing column",
  with a settings button and a cross that takes it out, its texts with it, dragged or
  moved with Alt+Up and Alt+Down into a new order; the settings button opens, one
  column's at a time, the column's texts (decided 16 December 2026): while the block's
  Header is not None, Label, the text heading it, in a text field showing what the Header
  gives it, its label or its name, while it has none of its own, committed on blur or
  Enter, trimmed, a blank one going back to that, and kept while the Header is None; and,
  while the column is not True/false or it holds one, When empty, as a cell's; a column
  neither is shown for has no settings button; and Add a column, a select of its table's columns as a sheet shows them (the
  index among them) that it does not hold yet. Under them Add a table, a select of the
  schema's tables, a table chosen adding a block of it with no columns, headed by labels,
  at `A1` of a sheet named by the table. At the pane's foot, held there as the pane scrolls,
  while a workbook of cells writes two things to one place, Clashes, in the warning colour:
  how many, and a line for each, saying what clashes: an address written by more than one
  cell or label (`Slip!B2 is written by cell 1 (Limit) and the label of cell 2 (Region)`),
  a table running over an address written already, or a table running over another table
  on its sheet (a table runs down from its address over its columns, as its rows are not
  known until it is written), each cell by its number and its field's label, each table by
  its number, its table and where it starts, a sheet's name matched whatever its case, as
  Excel matches it; these are the clashes the export's problems name. Otherwise Tables, a
  checkbox per schema table, ticked in order; and a table it exports that is no longer
  in the schema a row of its own, "Missing table", with a cross. Each change is one undo
  step. While building, the showing sheet's tab has a settings
  mark, and no delete of its own, that opens the sheet's own panel in the same place, with its
  title, its Show when and its layout, its width in whole pixels (no less than 240 or
  than its components reach, a value below that refused at the field) and its height in
  whole pixels, its sections' heights summed, the bars drawn while building no part of
  it, set through its last section's (no less than the other sections' heights and what
  the last one's components reach, or 48, a value below that refused at the field), and at its foot
  Delete sheet, disabled while it is the only sheet, which asks first in a dialog of the
  editor's own, never the browser's: it names the sheet and how many components go with
  it, the schema and the sample staying; Cancel, Escape or a press outside it keeps the
  sheet, and Delete deletes it as one undo step, the first sheet left showing and its
  panel closed. A section's
  bar opens the section's panel there: its
  title, committed on blur or Enter (a blank one kept out), its Show when, its Collapse,
  a select of Never, Starts open and Starts closed, with, while it is not Never, its
  Description, committed on blur or Enter, and its layout,
  its height in whole pixels (no less than 48 or than its components reach, a value below
  that refused at the field) with Fit beside it, Add section below, adding a section 160 tall
  under it, selected, and Delete section, asking first when components are in it, disabled
  while it is the sheet's only section. Pressing the empty sheet, Escape, the panel's close,
  or selecting a component or another section closes either. Show when reads "Always" while there are no
  conditions, and Add condition adds one on the first column of a one-row input table, else
  on any row of a many-row one with a test of its first column but a numbered index,
  with the first test its type takes and no value yet; Add group adds a group holding such
  a condition, its conditions all needed while the Show when needs any and any while it needs
  all, in a frame of its own with its own Add condition and a cross that removes it, as
  removing its last condition does. Each condition is a row of its
  column (a select of the one-row tables' inputs, by table, each by its label, and of
  each many-row input table's rows, "Rows of" the table, and, in the Show when of what takes
  nothing typed, below, the outputs, by table, and the rows of a many-row table of outputs
  alone, tested on the price; a test of a row offers its table's inputs, and where the price
  is tested its outputs too, until one test names a column, the rest then offered from
  that column's block alone), its
  test (for True/false "is ticked" and "is not ticked"; for Text "equals", "does not
  equal", "contains", "does not contain", "starts with", "ends with", "is one of", "is not
  one of", "is filled" and "is empty"; for a number those but the four on text within text and
  "is greater than", "is at least", "is less than" and "is at most"; for a Date "is on",
  "is not on", "is after", "is on or after", "is before", "is on or before", "is filled"
  and "is empty"), its value, the control the column's cell is (a dropdown of the allowed
  values, a date picker, else a text field, committing on blur or Enter), or for "is one
  of" and "is not one of" a tick box per allowed value, or the values typed comma-separated
  when the column allows any, a number's written without a thousands separator, which the
  comma would split: "1,000" in a number column's list is refused, saying to write 1000,
  and never read as 1 and 0; and a cross that removes it. A test of one value may take
  another field of its column's type in place of a value typed: beside the test, while
  there is such a field, a select of "Value" and those fields, a one-row table's
  inputs by table, or, in a test of a row, the other columns of its block but a numbered
  index;
  a Date tested against another Date then takes a whole number of days added to that
  date, a negative number taking them away, up to 36,500 either way, `completion_date`
  "is after" `start_date` + 365 days. There is no test against today: a saved quote would
  show other sheets, and be priced otherwise, on another day, so a date field on the
  form stands in for it. A condition on a table's rows
  says which rows, Any row, Every row, Number of rows, or the Sum, Smallest, Largest or
  Average of a number column of the table other than a numbered index, chosen beside it,
  then its tests of a row, all passing in the same row, each a column of the table other
  than a numbered index with its test and value as above and a cross, and Add test; Any
  row and Every row
  need a test, so their only one has no cross; Number of rows and a total end with their
  test, a number's ("equals" to "is at most"), and a whole number of rows, 0 or more, or a
  number, typed into a field that refuses anything else.
  Choosing another column, for a condition or a test of a row, keeps
  the test while the column's type takes it, else the type's first, the values while
  they fit the test, and the field it is tested against while that is of the column's
  type and not the column itself; a test that takes no value or several leaves the field
  and its days. Choosing a table's rows starts Any row with a test of its first column
  but a numbered index, or, for a condition on a column of the table, a test of that column as
  the condition has it, against the same field while that is another column of the table;
  choosing a one-row table's column for a condition on rows keeps its test of that column,
  if it has one, against the same column of the table, which a test of a row names alone.
  Choosing Number of rows starts it at "is at least"
  1, a total at "is greater than" with no value, and Any row or Every row adds a test of the
  first column while there is none, each keeping the tests there are. While a condition's
  table has switched between one row and many since, its column select holds it, not
  offered, and its fault says so: choosing the table's rows, or a column, puts it right.
  With two or more conditions the section reads "Show when [all|any|at least] of
  these are true", and a group with two or more "[all|any|at least] of these are true", at
  least with a select of its number beside it, 1 to as many conditions as there are (or to
  the number, while it asks for more), choosing it starting at 2; one condition reads so
  too while the match is a number, as fewer conditions than it asks for is a problem to put
  right. Each change is one undo step.
- **The sheet's keyboard.** With a component selected: Escape
  deselects it, Delete or Backspace removes it, Ctrl/Cmd+D duplicates it (16px below and
  to the right, named as a copy is, selected), Ctrl/Cmd+C copies it, a note saying so, and the arrow keys nudge it by a grid step, or a pixel with
  Shift, and with Ctrl/Cmd resize it from its bottom-right corner by as much, never under
  its kind's least size, its section and the sheet growing to hold it as the handle's
  resize grows them, a burst of nudges or resizes within 800ms being one undo step, kept
  inside its section, a nudge or resize that cannot change it recording nothing. Selected or not,
  Ctrl/Cmd+V pastes a copy of the component copied, as it was when copied but for the
  columns and tables the schema has lost since, which it no longer shows, tests, reads,
  gives a parameter or exports, as removing them takes them from it (an Export of cells
  keeping them, as removing them leaves them in it), onto the sheet
  showing: into the section selected, else the selected component's, else the section it
  was copied from while it is on that sheet, else the sheet's first; where it sat, moved
  16px down and to the right while a component there sits at exactly that place, kept
  inside the section and the sheet's width, a new component named as a copy is, selected
  and one undo step.
  The copy is held while the editor is open, neither saved nor undone. With a section's bar focused: Enter or Space
  opens its panel, Alt+Up and Alt+Down move the section, and Delete or Backspace deletes it,
  asking first when components are in it, while another section remains on the sheet; with
  the section's panel open, Escape closes it. None of that from a text
  field or a select, whose own keys pick an option. Delete, Backspace, Ctrl/Cmd+D,
  Ctrl/Cmd+C and the arrows act on the selected component only from the sheet, or with
  nothing focused, as after a press on a component; from the properties panel, the
  toolbar or a tab they are the focused element's own.
- **The panel's folds.** Every panel keeps at its top, always open, what its part is and
  when it shows: its Component name, its title, text, description, field or label, its
  Show when and its Collapse. A Table's and a Collection's Config pane, a Chart's Order
  and Fields, and an Import's and an Export's panes stay open too. The settings that size
  a part or set how it looks are folds under them: a sheet's and a section's **Layout**; a
  Table's **Layout**, **Text and rows**, **Header**, **Lines**, **Frame** and **Columns**;
  a Collection's **Layout**, **Text and spacing**, **Labels**, **Boxes**, **Frame** and
  **Fields**; a Chart's **Chart**; and a Heading's **Look**. A fold's header opens and
  closes it. A fold is closed until it is opened, and then stays as it was last left for
  that kind of panel while the editor is open: a Table's Header opened stays open as the
  next Table is selected, while a Collection's Labels stays closed until it is opened. A
  fold's header shows, after its title, what in it differs from a new part's, a word or
  two each: a choice by its label, a box ticked away from how it starts
  by what that means ("No row numbers", "Wrap"), and a colour by its label with a swatch
  of it. Its sizes and counts always show ("6 rows", "1280 × 2400 px"), as they have no
  start of their own, and a Table's Columns and a Collection's Fields count those with a
  look of their own and those with conditions. A Table's columns, and a Collection's
  fields, open to their looks one at a time: opening one closes the one open.
- **Colours.** Every colour the panel sets, and each of the sheets' colours, is a button
  showing it, a swatch of the colour or Auto while it is Automatic, that opens its
  swatches under it: Automatic, the swatches and a colour of its own from the rainbow
  square, as an Explore chart's colour is chosen. Choosing Automatic or a swatch closes
  them, the focus back on the button. A colour of its own shows on the sheet at each step
  of its pick, and the whole pick is one undo step, committed as its picker is left;
  a press outside the swatches, Escape, or a scroll that moves the button closes them,
  committing a pick under way first. Escape gives the focus back to the button and goes
  no further, so the box or panel the colour is in stays open.
- **The sheets' colours.** While building, Display in the toolbar opens a box under it,
  Haute's toolbar dropdown rather than a dialog so the sheet stays in view, holding the
  sheets' colours: the sheet's background, the components' background, their borders, the
  font, the input cells and the output cells, each a colour button (above) whose swatches
  offer Automatic (the editor's own), white, light grey, dark grey and black and then
  Haute's eight hues, or a colour of its own from a square of a colour wheel's rainbow; a
  colour
  of its own shows on the sheet at each step of its pick, and the whole pick is one undo
  step. Pressing outside the box, or Escape, closes it. The colours are the form's `theme`,
  each `#RRGGBB` in capitals or null for the editor's own, and colour the sheets wherever
  they show, the underwriter app's included: the sheet's background behind its sections, its
  dots and outline staying the editor's; the background of framed components, Tables,
  Collections and Charts, an unframed one sitting on the sheet; their borders, a frame's,
  the rule under a title, a Table's header rule, its gridlines and the line before an output
  column, and a Collection's boxes'; the font, the text of Headings, their descriptions too,
  and of components' titles, labels and values, an output's label too, while a column that
  is gone stays amber, a required input's star red and the index's numbers muted, and a
  Chart's text stays the chart's own; the fill of input cells and boxes; and that of output
  cells and boxes, in place of their shade. A Table's header strip takes the components'
  background while one is set, or the sheet's while the Table is unframed, else keeps its
  own; its stripes, a light shade, show whatever is under them. A Table's own colours, its
  lines', its frame's, its header's and its columns', are drawn over the theme's, as a
  Collection's own are, its labels', its boxes', its frame's and its fields'.
- **A new quote while building.** While building, the sheets are drawn as an underwriter's
  new quote opens: every input cell empty but those a column's default fills, every output
  a dash, every Chart with nothing but defaults to chart, each grid showing the rows it
  starts with, and what shows decided by a quote holding its defaults alone (Shown when,
  below). The cells are inert, drawn as a new quote's
  rather than as a read-only quote's: they take no typing, and a press on one is a press
  on its component, which selects and moves it. Nothing is priced while building.
- **Defaults.** A new quote starts with each one-row input table's row holding its
  columns' defaults, as if typed: while building, and in the underwriter app's new quote.
  The sample keeps what was typed into it, and a quote made from another quote its
  values. The quote store keeps nothing of a cell the quote leaves out (Shown when, below),
  so a quote the app opens starts each such cell of a one-row input table at its column's default too, as a
  new quote does: a sheet hidden as the quote is made, such as a cover's sheet before the
  cover is ticked, shows its defaults once it shows. Only where that changes nothing that
  shows, though: a box ticked by default can show the sheet it is on, which would show and
  price what the quote was not saved with, so it opens as saved. A box saved unticked stays
  unticked, and `quote_details` is kept whole, so its cells read back as saved. The store
  cannot tell a cell left blank while it showed from one saved blank because it hid, so a
  cell left blank and hidden since, by a change to the details the app sets or by a new
  release, opens at its default too. An MTA starts with what its version holds, not with
  what that version opens as: a cell the version left out is empty on it, not at that default, as
  the policy holds none of it and the MTA would be charged for it with nothing typed, and a cell
  the version holds stays as it is, though it is the default. One the MTA leaves out too opens at
  its default, as on any quote. A default is not typing: a quote holding nothing else typed, the
  details the app sets aside, is neither marked nor priced nor saved, as a blank one is not, and
  a value typed equal to its column's default counts as the default. A many-row table's columns take no default.
- **A row for each value.** A many-row input table whose index takes its values from a
  params file (`values`, The form, above) has a row for each of them, in their order, such
  as a coverage table with a row for each peril: the table then has those rows, each
  holding its value in its index, a new quote's included, and the rows follow a refresh of
  the values and `haute app build`. The rows are read so wherever a table's values are read,
  on the sheets and in what the server prices, whatever the sample or a quote holds: each
  value's row is the first holding it there, the rows holding nothing there fill the rows
  left in order, and any other row is left out. Each row is filled by its value, so once
  anything else in the quote is typed every one goes to the pipeline, its value too
  whatever the sheets hide, since it keys the row; a Chart plots each and a Table's output
  columns line up with each; but a row's value is not typing: a quote holding nothing else
  typed, a row left out included, is neither marked nor priced nor saved, and the server
  takes it as the empty quote, as it takes a blank one. A grid showing the table shows its
  rows, whatever its rows and fixed rows, with no row inserted or deleted, the index's
  cells showing each row's value as text, which takes no typing, and a value typed into the
  grid writes all its rows. A grid showing it beside another many-row table whose rows are
  not the same shows every row of each, a table's cells past its own rows taking no typing,
  and says its tables' rows do not line up. The values key the rows, so they must be
  distinct in the index's type: two that read as one number (`1` and `01` in an Integer
  index) are a schema problem, refused by `haute app build` and `haute deploy`, naming the
  values and the params file to correct. A table of outputs alone whose index takes values
  holds a row for each value the pricing answers, each value answered at most once and none
  but its own. Taking the index's values away makes it numbered, its rows staying as
  numbered rows.
- **The sample.** Typing into a component's input columns in Preview types the form's
  sample: the quote an analyst keys in as an underwriter would, saved with the form and
  what the pipeline's previews run on (the Workbench Input, below). A Collection's boxes
  hold its one-row tables' one row; a Table's grid holds its
  many-row tables' rows, row by row, with a delete on each row and a menu a right-click on
  a row opens, unless its rows are fixed or a column gives them (above): Insert, which
  offers Insert Row Above, Insert Row Below, Insert Multiple Rows Above and Insert
  Multiple Rows Below, the last two asking in a box how many rows, a whole number from 1,
  and Delete Row; transposed, the menu opens on a row's column, its number too, and says
  Column, Columns, Left and Right for Row, Rows, Above and Below. Rows are inserted, empty,
  and deleted in every input table the grid shows at once, as one undo step, so
  their cells stay side by side; a one-row table's column in a grid shows that table's one
  value on every row. A grid starts with its rows: while its input tables hold no rows it
  shows that many empty ones, which the first value typed into it keeps; once they hold
  rows it shows every row they hold, so a row can be deleted below its rows, deleting the
  last starting it again, and a grid of fixed rows never shows fewer than its rows.
  Changing a Table's rows starts its grid in the sample again at them, so Preview shows
  the change: each of its input tables keeps its rows up to the last holding anything,
  a box said to be unticked among it, as that can be all a row of the policy an MTA changes
  shows, empty rows making up the rest, in the same undo step; nothing typed is dropped. Each
  cell is the control its column calls for: a tick box
  for True/false, a dropdown of the allowed values, a date picker, else a text field, a
  number's right-aligned. A text field and a date commit on blur or Enter, so a year typed
  digit by digit is one edit, a dropdown and a tick box on change, each commit one undo
  step. A dropdown holding a value its options no longer give shows that value, marked,
  since it is priced as held. Values are held as typed, text or a tick, by
  table name and column name, a rename taking them with it; the server types them by their columns when the tables are made.
  Pressing a cell types there.
- **A range pasted.** Copied cells of a spreadsheet, text holding a tab or a line break,
  pasted into a cell of a Table's grid fill the grid from that cell rightwards and down, in
  Preview and the app, as one undo step priced once. A range from Excel lands as it shows
  at once, since the browser may ask the reader before it gives the page the stored values
  (below) and the question may go unseen. Once it answers, the paste is made again with
  those, a second undo step where a figure differs, but only over the values the first
  left: after any change since (an edit, an Undo, another paste, another quote or a cell
  being typed in) the values shown stay, and a message says so. Another says what is
  waited for after 1.5 seconds without an answer. They fall on the cells as drawn, so
  transposed, the range's columns run along the rows. A cell that takes no typing (an
  output, a numbered index, an index of values, a column the app sets) keeps what it
  shows, the pasted value over it passed by, so a range copied with a calculated column
  still lines up; an empty pasted cell clears the one it lands on. Rows past the last are
  added to every input table the grid shows, as Insert adds them, unless its rows are
  fixed; what falls past the grid's edge is left out and a warning says how much. A paste
  that would make more than 10,000 rows changes nothing and says so. Any other text is one
  value: pasted as the browser pastes into a text field, and set as a range of one cell in
  a dropdown, a date or a tick box, which take no text of their own. A spreadsheet
  copies what it shows, so each value is read as its column holds one: a percent as its
  fraction (`12.5%` is `0.125`), a number in brackets as a negative, TRUE, yes and 1 a
  tick and FALSE, no and 0 none, an allowed value by its text whatever its case, by its
  format or by its number, and a date with its month named, or in figures in the order the
  browser writes one, which is the order the date's own cell shows, so what shows is what
  was copied. Excel also puts on the clipboard, for web pages, a workbook of the range with
  the values it stores, which the browser gives the page once the reader or their
  administrator allows it: a number column takes the stored number and a Date column the
  stored day, whatever Excel shows. A formula's value is pasted as shown,
  since Excel works that workbook's formulas out again without the cells outside the
  range; and no stored value is used where the workbook's cells and the text's do not
  line up, since it keeps the hidden rows the text leaves out. A warning says how many numbers and dates
  were pasted as shown, or that the page could not read the stored ones. Nothing is asked
  of the browser for text from anywhere but Excel, or for a grid with no number or date to
  type. Anything else is held as pasted and marked where it breaks its column's
  rules, never guessed at: a date whose figures do not fit that order is not a date.
- **The sample kept.** The sample is part of the form: saved with it, undone like
  any edit, in Preview as while building, and dropped with a column or table removed from
  the schema. The toolbar's Reset, in Preview, starts it again as a new quote, as one
  undo step and without asking: each one-row input table holding its columns' defaults,
  nothing else, changing no version of a policy, so each grid shows its starting rows, empty; a
  new quote's values alone are not priced (below).
- **An MTA or a cancellation in Preview.** The toolbar's MTA and Cancel policy make the
  sample a change to the quote it holds. MTA asks for the effective date and the rates, Effective
  date chosen, and Cancel policy for the effective date or **Cancelled from inception**; the date is any the
  policy covers. It then takes the sample as it was priced as the version changed, and
  makes the sample an MTA or a cancellation from that date, starting with the defaults of what is typed
  of its charges, all in one undo step; the analyst types the change on the sheets, and what it
  charges in the charge panel (below). The version is what was priced: its inputs and the term's
  charges, which are those the version was given, if it is an MTA itself, and then its own. So a
  cancellation of an MTA refunds both entries. The sheets then hold all of that version, as the app
  opens a change of one it keeps: each value as the server writes it (`1000`, not the `1,000` typed),
  what the version's own sheets hid of it too, and nothing typed there that was left out of its price.

  While the sample is an MTA, its button is Close MTA, and while it is a cancellation Cancel
  policy's is Close cancellation. Closing makes the sample a new quote again, in one undo
  step: the sheets keep what they hold, and what said what the change was, what was typed of its
  charges and the version it changed go. It needs no price, so a change that cannot be priced is closed
  all the same. So the toolbar makes no MTA of an MTA, nor one dated before another; the underwriter
  app does.

  An MTA's inception date, expiry date and name are the earlier version's and take no
  typing. On a cancellation only the inputs of `transaction_details` do, what says what it is, what it
  charges and the project's own: no other cell takes
  typing, no row is added or deleted and no Import runs. The version it changes is part of the form:
  saved with the sample, undone as any edit, following a rename of a table or a column and
  losing one removed, as the sample does; a column moved between its table's inputs and
  outputs leaves the version as it leaves the sample's typing, an output being nothing typed: the
  version is held only as what an MTA is priced against, which its inputs are. Another change of the schema, as a column given
  another type or a table made many rows, does not rewrite it: it is what was priced, so one
  that no longer fits is refused naming the spot until Reset. So is an MTA holding a row whose
  value its table's index no longer allows, naming the row, which the change would read as
  taken off, wherever the pipeline runs on the sample and as a test quote is saved from it; a
  value allowed since gives a cancellation no row, as its version has none, and is a row of an
  MTA once something is typed in it (*An MTA is its policy and what is typed on it*, below). An
  Export in Preview is of the
  sample as it was priced, the version it changes included: one of another is refused as
  another sample is. A browser cannot hold a whole number past 2^53, so
  one is text there and in its file, and is read back as its column's number wherever the
  form gives it, as are the same digits held as text by a column that is a number's since; a
  request a deployed pipeline takes still refuses text for a number.
- **Priced live.** While Preview shows, the sample is priced on the pipeline open in the
  editor whenever the schema, the sample or which of the sample's values are left out
  (Shown when, below) changes, as soon as a value is entered (a text, number or date
  cell's when Enter or Tab is pressed or the cell is left, a tick or a choice as it is
  made), whenever what it is priced on changes while Preview shows (the pipeline, the
  Assistant's edits included, a submodel's definition, the active source, the document
  read again or another branch's, and a data file written through Files or a Data Input's
  source imported anew), and when Preview shows, as
  the pipeline may have changed meanwhile; a price made on anything since changed is
  dimmed until the next answer, and an answer to a pricing that started before such a
  change is shown dimmed too. Laying the sheet out differently prices
  nothing, but while the sample is an MTA or a cancellation any change of the sheets prices it
  again, as what they hide of the policy it changes says what it holds of that too; and
  nothing is priced while building. A pipeline without a Workbench Input, which
  alone is given the sheets' values, is not priced: Preview says to replace the Quote Input
  the sheets never fill, or to add a Workbench Input. There is no Price and no Clear; Reset (above) starts
  the sample again as a new quote. The
  sample is priced whatever its cells hold, a value that breaks its column's rules
  included; with nothing typed in the cells the sheets show, the defaults a new quote
  starts with aside, it is not priced, as a deployed request never holds a blank quote,
  and its outputs show dashes with nothing said. Whether anything is typed is one rule,
  which Preview, the app's pricing and its Save, and the server all apply:
  a value in a column the sheets show, other than a column the app sets, a numbered
  index, an index of values and a column's default; a typed index's value is typing. A pricing asks `POST /api/workbench/price`, sending
  the document as the editor holds it, the whole pipeline even while a submodel is open, with the active
  source and the form as it stands. The server prices them: every Workbench
  Input and Workbench Output of that request, at the top level or
  inside a submodel, takes the tables and sample the form sent defines, rather than the
  folder's, and nothing is written. The pipeline runs once to its Workbench Output as the
  underwriter app runs a release, so the answer is the one the app would give, to the last
  digit. It answers every table whole, with what the entry charges, pricing an
  MTA on both choices of rates within the one time limit the pipeline has (What each entry charges,
  below). A table of over 10,000 rows fails the pricing,
  naming the table, rather than being priced
  from its first rows, and is read no further than tells it. A step that fails is named. One pricing runs at a time; asked again meanwhile,
  it prices once more when it finishes, on the form as it is then. A Collection's output
  column shows its table's value in the answer in its column's format, or as the data
  preview formats a value while that format is General with automatic decimal places,
  dimmed while a newer answer is on its way, and a dash before the first answer, for
  a column nothing filled, and after pricing fails, when the toolbar says why ("Pricing
  failed: …") until a pricing succeeds. An answer whose rows do not fit their table's
  inputs, an index value empty, given twice or held by no input row priced (The Workbench
  Output, below), is a pricing that fails, the toolbar saying which table and values. A
  Table's output column shows, on each grid row, the value of the row in the answer keyed
  like it: of a table with inputs, its answer's row holding the grid row's index value; of
  a table of outputs alone, the row whose index holds what the server typed for the grid
  row's, found through the first many-row input table the grid shows whose index lines up
  with it and which has a record on that display row (below);
  a grid row with nothing typed, or none keyed like it, shows a dash, but for one of a Numbered table
  that was priced though the sheets send nothing of it, which shows the outputs of its number
  (*Rows matched as the server typed them*, below); and a price for other
  values is dimmed on every row. A Table of output columns alone has no typed rows to line
  up with: it shows a row for each of its first field's table's answer, another
  table's row matched by index, as a Chart of them plots them, none added or deleted; before
  an answer it shows its starting rows of dashes, so it reads as not yet priced or
  connected.
- **Charts.** A Chart plots its fields' values as the sheets hold them, a new quote's
  defaults alone while building, and in Preview the sample or the underwriter app's
  quote, with what pricing them gave. An input column's value
  is read as the server reads it, a number typed with a currency sign or separators being
  that number; text that is not a number, a cell left blank and a value the sheets hide
  (Shown when, below) are gaps. An output column's value is the last answer's, nothing
  before the first answer and after a pricing fails, and the whole chart is dimmed while it
  plots a price for other values, or names its rows by one, as an output cell is. Of one-row tables, each field is a
  column, a point of the line or the area, or a slice of the pie, named by its label, in
  the fields' order. Of many-row tables, each field is a series over the rows: while it
  shows an input, the rows typed into the tables whose inputs it shows, a row counting while
  something the quote takes is typed in it or it was priced, in their order, and an output's values
  those of the row in the answer keyed like each, as a Table's output columns are matched;
  showing only outputs, the rows its first field's table's answer holds, another's matched
  by key. Each row is named by its value in the column that labels the rows, as the sheets
  show it (a priced value for an output column), or by its number while none does; a pie of
  many rows is a slice per row of its first field. Each value is shown in its column's
  format, in the tooltip and as a data label, and the value axis takes the format its
  columns share, or a compact number when they differ. Columns, lines and areas stack while
  `stacked` is set and run across while `orientation` is `horizontal`, the first row at the
  top; the legend is drawn where `legend` says while there are two series or more, and for
  a pie. A Chart with nothing to plot says "Nothing to chart yet". A pie shares out a
  whole, so it draws no slices that would misstate its values: given a value below 0 it
  says so, naming the first and its value as its column shows it, and
  given nothing above 0, "Every value is 0, so there is no pie to draw"; a 0 or a gap
  beside others is no slice. While building, a Chart
  is laid out like any component; in Preview pointing at a column, a point or a slice names
  it and its value.
- **Headings.** A Heading is text placed on a sheet to name a section of it, or the sheet
  itself: large (20px) for a title, medium (16px) for a section's heading and small (12px,
  in the secondary text colour) for a label, each semibold, with its description, while it
  has one, under it in 12px regular type in the secondary text colour, to say what the
  section is for. It is drawn as its text alone, with no frame or background of its own,
  aligned left, centred or right as its `align` says, the description with it, wrapping
  within its width and centred in its height, and is a heading to a screen reader, its
  size giving the level. It holds no values: it shows no schema columns and takes nothing
  typed. While building, a Heading with no text says "Type its text in the panel on the
  right", its description not drawn; in Preview it shows no text, only the dashed frame
  any component with a problem has.
- **Text Boxes.** A Text Box is a box an underwriter types free text into, such as their
  comments on the risk, over as many lines as they like. It holds one column, a Text input
  of a one-row table, chosen in its panel, and is drawn as that column's label, with its
  required mark and help as a Collection's field has them, over a box filling the rest of
  the component, in the sheets' colours as a Collection's box is (the input cells' fill, the
  borders' colour and the font's), which wraps what is typed and scrolls past its height.
  A draft is kept to its column: given another column while typing, the box starts afresh. What is typed is the column's value, committed as the box is left, as a
  Collection's box commits it: saved, priced and stored as any input's, so a comment goes
  to the quote store as Text (`NVARCHAR(max)` on SQL Server), however long, and breaks the
  column's rules (required, its options) as a box's value does, marked the same way. The
  box is read only while the values are or the app sets the column, and while the column
  it holds is no longer a Text input of a one-row table. Hidden, its column is left out of
  the quote, as a Collection's field is. While building, a Text Box with no column says
  "Choose its field in the panel on the right"; in Preview it shows nothing, only the
  dashed frame any component with a problem has. A Text Box with no column, a column no
  longer in the schema, or one that is not a Text input of a one-row table is a problem.
- **Imports and Exports.** An Import and an Export are buttons on a sheet: each fills its
  box, its label centred beside its format's mark (a CSV's, a workbook's or, for an
  Import, a database's or an API's, a globe), with no label its mark alone, in a frame of the sheets' border colour on the
  components' background, in their font, and is a button to a screen reader, named by its
  label. Neither shows schema columns nor takes anything typed. While building each is
  inert, as every component's picture is. In Preview and in the underwriter app an Import
  runs (Running an Import, below), pressable while it has no problems and nothing it
  fills is read only, and an Export to an Excel workbook of cells runs, in Preview and on a
  quote in the app that takes one (below); any other Export is drawn disabled, faded, and a press does
  nothing ([WB-11](../roadmap/workbench.md#wb-11--exports-from-templates)). An Export in
  Preview can
  be pressed while it has no problems and the sample's price is the price of the sample as
  it stands, not out of date; in the app while it has no problems and the quote open is
  final, bound, not taken up or actioned, or is an MTA or a cancellation at quote that could be actioned as
  it stands, which has no stage before that to be sent out from; otherwise, and while a
  press is answered, it is drawn disabled. An entry at quote can be saved again after, so the
  Export's row of the activity holds the quote's version and the release that priced it,
  checked and written while its reference is held, and the History says when a later save
  changed what was sent; the file is not kept. In the app a press sends the Export and the
  quote's version: the server writes the workbook from the quote's values and prices as
  the store keeps them, whatever its sheets have shown of them since, as Preview's from its
  sample, the quote's own reference and option
  among them, and the details the quote store keeps alone too, which no request holds (its
  stage, who it is with, whether it is archived, when it was last changed and by whom, the
  Haute version and whether it passed its checks), each as the store holds it for the
  quote and typed as every other detail is, in a cell, a block and the file name alike
  (decided 10 December 2026: a slip names them, and read from the quote's request a cell of
  one was always empty and a True/false one given True/False text always wrote its False
  text, so the workbook of a quote that passed its checks said it had not), names the
  release that priced it in the workbook's `Haute release` custom
  property, and records the export in the quote's activity, by who pressed it, moving no
  version (anyone signed in may export, as anyone may read the quote); a draft is refused
  (409, `quote_not_ready`, "Mark Q-000001/1 final before exporting it.") and a quote
  changed since it was opened refused as a stale change is, nothing recorded. Preview's
  run: a press sends the form as the view holds it,
  the Export and what that pricing gave (what it priced, the priced tables and what it
  charges), and the browser downloads the workbook the server writes, named by its file
  name with `.xlsx`; a refusal shows as an error naming why, as when the sample changed
  meanwhile. The workbook holds a sheet for each sheet name its cells and then its blocks
  give, in the order first given, Excel holding two names that differ only in case as one (a problem,
  below), and each cell its column's value as that pricing's quote holds it: an input as
  it was priced, so without those a new quote leaves out (Shown when, below), and of an MTA
  or a cancellation all it holds of its policy, whatever its sheets show of that,
  `quote_details` held whole; an output as priced; and nothing for one holding no value
  or, in Preview, one only the app sets, which Preview's sample holds none of, but for
  three: the quote's reference and option, Preview's stand-in, `12345` and 1, and
  `validation_passed`, which holds what the checks come to on the sample and that price,
  as its cell on Preview's sheets shows it, in a cell, a block and the file name alike
  (decided 10 December 2026: a slip is proved in Preview first, and a workbook saying No
  under a ticked box proves nothing). The server makes the checks itself, those marking a
  quote final makes, on the rows a save of the sample would write: each table's inputs as
  a request holds them whatever is typed, a new quote's defaults among them, and its
  outputs as priced, lined up and typed as the workbook's are, the rules of an input the
  sheets hide for the sample left unchecked; it never takes the view's word for it. In
  the app each holds what the store keeps for the quote, as above. A number
  is a number, a date a date shown as its `dates` says, or that text while it has `dates_as_text`, a tick TRUE or FALSE, or, where its cell
  or block gives True/False text, that text, as text: the True text for a ticked box and the
  False text for one unticked or empty, a blank text leaving the cell empty; and text is always
  text, never read as a formula or an error value, whatever it starts with; a whole number
  past 2^53, which Excel cannot hold exactly as a number, is written as its digits, as text,
  so no digit is lost. A value that is none leaves its cell empty. Where its cell, or its
  column's texts in its block, give an `empty_text`, an empty value, one that is none or
  text that is blank, holds that text in its place, as typed, as text (decided
  16 December 2026: a slip reads "Not Covered" where a limit is not given), a 0 still
  the number; a True/false column takes none, its
  True/False text saying what an empty box holds, so an `empty_text` on one is a problem
  naming it. A cell's label cell holds the cell's own `label`, as
  typed, or, while that is blank, its column's name as the schema holds it (`sum_insured`),
  whatever label the sheets give it (decided 1 December 2026; a label of its own,
  16 December 2026), always as text. A block writes its header, but for `none`, along its top-left cell's
  row, each column's own `label` where its texts give it one, as typed (decided
  16 December 2026), else its label as the sheets label it (its label, else its name made
  readable, `sum_insured` as `Sum insured`), or its name, as text, and under it a row for
  each of its table's rows in the quote, its columns in turn rightward, each value as a
  cell holds it: a one-row table's one row; an input table's rows as the quote holds them,
  those anything is typed in or was priced of, in their order, or, for a table with a row for each
  value, one for every value allowed when it was saved, in the values' order; of an MTA or a
  cancellation those of its policy, and of an MTA any typed in since; each output that of the
  priced row of the same index; a table of outputs alone its priced rows in their order. A many-row table with no rows writes its header alone. A block whose rows would
  run past row 1,048,576 is refused, naming it. While its Values are Raw, a number is
  written as it is in Excel's General format, with no currency sign, grouping or fixed
  places (10000, a percent as its fraction, 0.175), for a system that reads the workbook;
  a date is still shown as its `dates` says. While they are Formatted, a number cell
  takes its column's format as the sheets show it (decimal places fixed when set, a
  percent shown as the value times 100, a currency's sign before it, thousands grouped
  unless the column says not), the value itself written unrounded; where the sheets trim
  a value's trailing zeros, which Excel's formats cannot, the cell shows the places its
  value has: a number's own, a percent's up to two, a currency always two. The file
  name's `{name}` is the value of that column of `quote_details` as text (a whole number
  without a point, a date `yyyymmdd`, nothing for none), and each character a file name
  cannot hold (`\ / : * ? " < > |` and control characters) is written `_`. What its settings say it is for: an Import reads the file the underwriter
  picks as they press it, a CSV split by its delimiter, found from the file while Auto, or
  a workbook's sheet under its header row, or runs its query on its connection, each
  parameter given the value its column holds, and fills its table, each column from the
  column of the name given it, else of its own name or label, whatever its case; a
  one-row table from the first row, a many-row table's rows replaced, added to, or
  updated by its index (as the file's column holds each row's number, typed value or value:
  for a typed index the column it is read from, else that of the index's name or label),
  the rows no index value matches added, but for an index of values, whose rows are fixed,
  left out. An Export writes
  the tables it exports, each with its inputs and its outputs, a CSV of its one table or a
  workbook of a sheet per table named by it, under
  the file name with each `{name}` the quote's value for it, headed and filled as it says,
  or each to a table of the database of its own name or the name given it, the quote's
  rows there written again. The view names an Import's problems on its frame as any
  component's: no label; no table, a table no longer in the schema or a table with no
  inputs, which pricing fills; a column named that is no longer in the schema or that an
  underwriter does not type, an output among them; replacing or adding to the rows of a table with a row for
  each allowed value, which only Update by key keeps; from a database, no
  connection, no query, a parameter given no column, a column no longer in the schema or
  not an input of a one-row table, or a column given to a parameter its query does not hold;
  from an API the same of its path's `{name}`s and, for `POST`, of the parameters it sends,
  and no connection; and a lookup on a column that is no longer in the schema or that is
  none of its parameters' columns.
  And an Export's: no label; no tables, but to a workbook of cells; a table no longer in
  the schema; more than one
  table to a CSV, which holds one; a file with no name or naming a column `quote_details`
  does not have; and to a workbook of cells, no cells and no
  blocks, a cell's column no longer in the schema or of a many-row table, which holds a
  value per row (a block writes its rows), a block's table or one of its columns no longer
  in the schema, a block with no columns or with one twice, a sheet name Excel refuses
  (blank, longer than 31 characters, holding one of `[ ] : * ? / \`, starting or ending
  with `'`, or `History` in any case), an address that is not a cell (a column from `A`
  to `XFD` then a row from 1 to 1,048,576, as `B3`), for a value, a label or a block, a
  label's address left blank meaning no label, a block's columns running past `XFD`, two
  values or labels at one address of one sheet, a block over a value, a label or another
  block, as a block takes its columns from its top-left cell's row to the foot of the
  sheet, however many rows a quote gives it, and two sheet names that differ only in
  case. The cells' problems come first, in their order, then the blocks', in theirs, each
  checked against all before it. None is refused: the form is saved as it is. The server
  refuses an export whose file name, cells or blocks have any of these problems, naming
  each.
- **Running an Import.** Decided with the owner on 22 November 2026: an Import is declared,
  never Python; it runs in Preview and in the underwriter app, never while building; it
  runs on the server, under the identity of whoever runs the server (the analyst in the
  editor and `haute app serve`, the hosted app's own identity), never the signed-in
  underwriter's, so a database's row-level permissions are the server's; and no
  credential reaches the browser, the form, `haute.toml`, an answer or a log. Its sources:
  - **A file.** A CSV or an Excel workbook the underwriter picks as they press it, sent to
    the server whole (at most the request body limit), read there: a CSV in UTF-8 (a byte
    order mark dropped), split by its delimiter, found from its first line while Auto (the
    one of comma, semicolon and tab it holds most of), its first row its columns' names; a
    workbook's sheet named, else its first, its columns named by its header row, the table
    as wide as the header names (at most 1,024 columns), and its rows those under it, a row
    empty across the header's columns ending them; a workbook holding more than 64 MiB once
    unzipped, counted as it unzips, one whose files unzip to more than they state, and one
    compressed otherwise than Excel compresses one, are refused before it is read, as its
    text is read whole.
  - **A database.** Its query run on the named connection (below), on Databricks SQL, SQL
    Server, PostgreSQL or a SQLite file: one statement, starting `SELECT` or `WITH`, with no
    `;`, no comment and none of the words that change a database (`INSERT`, `UPDATE`,
    `DELETE`, `MERGE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`, `GRANT`, `REVOKE`, `EXEC`,
    `EXECUTE`, `CALL`, `INTO`), its quotes closing and its parentheses balancing, each
    refused naming why before anything is sent. SQL Server runs a batch of statements with
    no `;` between them, so there the query is first compiled as the body of a derived
    table (`SELECT TOP (0) * FROM (...) AS haute_import_check`, its list of named queries,
    `WITH ... AS (...)`, kept before it and `OFFSET 0 ROWS` after an `ORDER BY` ending it
    unless the query has `TOP`),
    which SQL Server compiles only around one query, and a batch that does not compile runs
    none of it: the query runs only once that has compiled. It is run
    read-only where the engine allows (a PostgreSQL transaction `READ ONLY`, a SQLite file
    opened read-only, so nothing of it is written and a file not there is not made), within
    the statement deadline the quote store's connections keep, each `:name` bound to its
    parameter's value, never written into the text, a `:name` in a string or a quoted name
    being none.
  - **An API.** A request to a named connection of `provider = "http"`, whose `base_url`
    is the only host it reaches (an allow-list of one): its `method`, `GET` or `POST`, its
    `path` after the base URL, each `{name}` in it the URL-encoded value of that parameter,
    and for `POST` a JSON body of the parameters by name; answered within 30 seconds and
    in at most 32 MiB, a redirect never followed, the answer JSON, its rows found at `rows`, a dotted path of
    keys (`data.items`), empty for the answer itself: a list of objects, or one object as
    one row.

  A parameter is given the value its column, an input of a one-row table, holds in the request
  that prices the entry: on a quote what is typed and shows, and on an MTA what its policy holds too,
  though a sheet hides it. One holding nothing is refused, naming the field to fill. The rows read are at most 10,000, more refused naming the count. Each
  column of the table the Import fills, an input an underwriter types, is read from the
  column of the source named for it, else of its name or its label, whatever its case;
  a column the source does not hold is left as it is, and one the table does not have is
  never read, and a source holding none of the columns the Import reads is refused, since
  it would fill nothing and a Replace would empty the table; only the columns read are
  kept. Each value becomes the cell text the sheets hold it as: a file's text as written,
  trimmed; a database's or an API's value as a saved quote's comes back (`1000.00` for one
  of a column's allowed values, else a number as its shortest text, a date as ISO text,
  true a tick), a date and time going into a Date column its day (as a workbook's date
  cells are read) and 0 or 1 into a True/false column false or true; and a value that is
  empty, null or false an empty cell, unticked in a True/false column, so an update clears
  the cell it lands on, while a key an API's object does not hold leaves its cell as it is. Nothing is priced on the server for the Import: its rows
  land on the sheets as typing does, priced as typing is, each cell marked where it breaks
  its column's rules. A one-row table takes the first row's values, its other values
  kept; a many-row table's rows are replaced, added after the last holding anything, a box
  said to be unticked among it, or updated by its
  index (each source row's index value naming the row it updates, a row none names added
  after them, but in a table with a row for each allowed value, whose rows are fixed,
  where it is left out), each row in its place on the sheet, a numbered index's number its
  row there, blank rows and a row holding only values the store keeps outside the form
  kept. Replacing rows holding anything asks first. In Preview the rows land
  in the sample, one undo step; in the app, in the quote open, which the underwriter then
  saves. A refusal (no connection of that name, a query or a host refused, a source that
  does not answer, more rows than the cap, a parameter with no value, a column of the
  Import no longer in the schema) is said as an error naming why; a database's or an API's
  own failure is said in the editor and `haute app serve`, where the analyst reads it, and
  in a hosted app as an incident, its words in the app's log, as a failed pricing is.
  - **Its connections.** In the editor and `haute app serve` a connection is a table of
    `connections.toml` under the name the Import gives (Connections, below), which gains a
    `databricks` provider (its `http_path`; the workspace's host and sign-in from the
    `DATABRICKS_*` variables, as a Databricks Data Input reads them; a hosted app's,
    without its own token, refused while those variables are another workspace's) and an `http` one (its
    `base_url`, and `headers`, each header's name and the variable holding its value). A
    hosted app reads a connection from the host's variables named for it alone,
    `HAUTE_CONNECTION_<NAME>_URL` (a database's credential-free URL, a Databricks
    `databricks://<host>/<http_path>`, an API's base URL), with `_USERNAME` and `_PASSWORD` for a
    password sign-in (without them the app signs in to SQL Server with its managed identity,
    and a PostgreSQL connection is refused naming the two, since PostgreSQL takes an identity's
    token only beside the role mapped to it, which the app does not know), `_TOKEN` for a
    Databricks token or an API's bearer token: no file a
    release carries says where a source is or how to sign in to it. `<NAME>` is the
    connection's name in capitals, each `-` an `_`, so `connections.toml` refuses two names
    making one, as `policy-db` and `policy_db` would.
  - **A lookup.** An Import that names a column of a one-row table as its `lookup`, one
    of its parameters, is also offered beside that column's cell wherever the sheets show
    it, a search button that runs the same Import, so an underwriter keys a reference and
    looks it up where they keyed it.
- **Preview.** The toolbar's Build over Preview switches the view between building and
  the sheets as an underwriter uses them: the same sheets, their sections that show stacked
  one under the next and each component where it sits in its section, read and
  tabbed through in the order they sit, no section bars, their
  tabs only switching sheets, the components neither selected nor moved, the palette's
  components and the toolbar's Display disabled (the toolbar, above), no properties
  panel, the schema's pane read only while it is open, and the zoom. Either button leaves
  nothing selected and the schema's pane as it was. The sheets are drawn as the
  underwriter app draws them, through the same components. The analyst keys the sample in
  as an underwriter keys a quote, through the same controls, and it is priced live
  (above), read as a request is, so it prices as it would deployed: every output column
  shows its value, a Collection's its table's one row and a Table's the row keyed like each
  grid row, and every Chart plots it. A value typed in a column since removed, in a second
  row of a table now with one row per quote, or in a column the quote leaves out (Shown
  when, below) counts for nothing. Once anything is typed, each cell that
  breaks its column's rules is outlined, naming its problem on hover: a required cell left
  empty, text that is not a number in a number column or not a whole number in a
  whole-number column, text that is not a day in a Date column, a number outside the
  column's range, a value that is not one of the
  allowed values, a tick left in a column that is no longer True/false, and text left in
  one that now is, which the server would send as held and the pipeline refuse; a one-row
  table's one row is always checked, a many-row table's filled rows only, a cell the
  sheets hide never, nor one that takes no typing on an MTA or a cancellation, as Validation
  checks neither, a numbered index or one of values never, and a typed index when it
  is blank on a row holding anything else, holds a value another row holds or, a Text
  one, a value beyond either Text index limit. The other marks never stop the pricing, but a
  typed index's stop it and a save, as the server refuses both (The quote store, below;
  The Workbench Input). Ctrl/Cmd+S still saves the project in Preview, Ctrl/Cmd+1
  fits the sheet, and Ctrl/Cmd+Z and Ctrl/Cmd+Shift+Z (or Ctrl/Cmd+Y) undo and redo
  outside a text field, as Undo and Redo do; the sheet's editing keys do nothing.
- **Test quotes.** An analyst keeps test quotes: quotes priced again as the pipeline changes,
  so a change to the pricing shows on quotes they know. Each is a file in the project's
  test-quote folder, `[test_quotes] dir` of `haute.toml` (`tests/quotes` when it names
  none), where deploy's test quotes are kept: `<name>.json`, the one-row array deploy's test
  quotes take, `[{"input": ..., "expected": ...}]`. `input` is the request the sheets'
  values build as a pricing builds it (without what a quote leaves out, `quote_details`
  whole but for the columns the quote store keeps alone), tables and columns by name, under
  the identity Preview prices a quote under (reference `12345`, option 1), so the file
  prices as it stands wherever it is read; an MTA's or a cancellation's holds
  `haute_previous`, so it is priced and charged from the same version however the project moves.
  `expected` is the Workbench Output's answer as the underwriter app's price route gives it:
  every output table's outputs by its name as a list of its rows, each a table with inputs
  holding its index, a one-row table's included, values as JSON carries them (a date as ISO
  text, a number that is not finite as null) and a value left empty left out, and, under
  `haute_charge`, what the quote charges by `premium_charged`, `fee_charged` and `total_charged`, all a
  cancellation's holds. A file in the folder
  holding anything else (several rows, a row without `expected`, an `expected` that is not
  tables of rows) is one of deploy's test quotes, which the panel lists as one it cannot
  open and the build scores as deploy does. The toolbar's Test quotes, in Preview, opens a
  panel beside the sheets listing them by name:
  - **Priced as saved.** Test quotes are priced on the project as saved, resolved as
    `haute app build` resolves it (the pipeline file, the form folder and the allowed
    values its params files give, and refused as it refuses, a base image on a Python other
    than the project's included) but without deploy's dry run, so each quote prices or
    fails on its own, through the scorer the underwriter app prices with, one
    quote a request and its answer whole: no row limit, and a quote too large for a
    request, or one that runs out of memory or time, fails, named so. While the project
    has unsaved changes, each of the panel's actions that prices saves it first, the
    sample with it, as Save does.
  - **Saved.** Save as test quote saves the quote typed in Preview, the sample, under a
    name the analyst gives: letters, digits, spaces, hyphens and underscores, at most 100
    characters, refused when another test quote's file has that name in any case. Its
    request is built from the sample as saved; one with nothing typed is
    refused ("Type the quote first"), and one that does not price is refused saying why;
    otherwise its answer is its `expected`. A save is refused once the form has been saved
    again since, from another tab, so the quote saved is always the one typed here.
  - **Opened.** Opening a test quote puts its request's values on the sheets in the
    sample's place, one undo step, onto the form as the view holds it, unless the sample
    was typed into or another quote opened while it was being read, by table and column name as the sheets hold values
    (true and false as ticks, a number as plain text, a date as ISO text, a column's
    preset rows placed by their values, wherever the allowed values now put them); each
    value whose table or column the form no longer has, or that its column's type or
    allowed values no longer take, compared as the column's type reads both, is listed as
    not opened, and a row whose index value is no longer allowed is listed and left out
    whole. So is the index of a Numbered table whose rows are numbered further apart than a sheet
    takes, which has them in the order they are held, and of one the version it changes holds. The
    version an MTA or a cancellation changes opens with it, as it is held, and a
    cancellation as it holds its own: each box that is unticked, and no row for a value
    allowed since. What
    is opened can be changed and saved as a new test quote, or replace
    the one opened, after asking.
  - **Run.** Run prices every test quote, or those ticked, one at a time, showing how far
    it has come and able to be stopped, each from its stored request (never rebuilt from
    the sheets, so an MTA's two sides are both as they were kept, and it is charged for
    nothing that only the form has changed since), and compares each answer with its
    `expected` on the outputs of the
    form as saved: a one-row table column by column, one answering more than one row
    no longer comparing; a many-row table's rows matched by
    its index's value (The form, above), a row only one side holds named as added or
    removed, so a table of outputs alone's numbered index, renumbered as each answer runs,
    matches its rows by their places, and any other index, a table with inputs' numbered
    one included, which its answer carries from the request, by their values, its rows
    unchanged however the answer orders them; a
    number moved when it differs from the expected value by more than a millionth of a
    percent of it (from zero, by anything), or by more than the row's `tolerance_pct` (a
    fraction, as deploy reads it) when it gives one, and anything else when it differs; a
    table or column `expected` holds that the form no longer has is named as removed,
    and one the form has gained reads as empty in `expected`. Each quote shows
    unchanged, moved (each field and its row, the expected value beside the new), no
    longer compares (an index value held twice or empty) or failed, with why: the
    quote is compared on the form as it is, so a change of how an index gets its values
    is seen by `haute app impact` between two releases alone.
  - **Accepted.** Accepting a moved or no-longer-comparing quote, or all of them, prices it
    again on the server and writes that answer as its `expected`; Accept all names any it
    did not accept.
  - **Deleted.** Deleting a test quote, after asking, removes its file.

  Saving, replacing, accepting and deleting are project writes, as the form's save is: each
  takes its turn with every other save and a branch switch, and is captured on the save
  ledger as a save of the file, so a milestone's sweep commits it; one that wrote but could
  not be captured, or that needs the git identity, says so as the form's save does. Each is
  decided on what the panel read: replacing, accepting and deleting act only while the file
  is still the revision the panel read (a digest of its bytes), accepting also only while
  what the run priced on is unchanged (the pipeline, its helper code, the form, the outputs
  it answers and its artifacts' contents), and none on another branch than the one it was
  read on, so an edit from another tab or outside the editor is never overwritten; one
  refused is named, nothing written, to be run again.

  `haute app build` prices each test quote the same way, on the form the release ships, and
  compares it by the same rule. In a workbench project a test quote whose outputs moved, or
  that no longer compares, is listed and the build still passes; one that fails to price, a
  file that is not test quotes, or one of deploy's test quotes whose expected output does not
  match, fails it, as deploy fails it. The build writes `test_quotes_report.md` in the
  working directory whatever the outcome, which the workbench's validate jobs keep as an
  artifact. A workbench project with no test quotes builds, and `haute init` writes none for
  one. An automated project's dry run and deploy keep failing on any expected output that
  does not match ([deploy](../deploy/high-level.md)).
- **The underwriter app.** The sheets reach underwriters through an app Haute builds from
  the project, apart from the builder. `haute app build` writes a release: the pipeline's
  bundle as a deploy builds it (the sample left out), the form without its sample
  (`form.json`), each input column's allowed values from a params file read again from
  the file as the project holds it, what the release is (`release.json`: an id taken from the form, the
  bundle as it prices (where its nodes sit on the canvas names nothing) and the runtime it
  prices on, the installed versions an image would pin, the form's revision, the
  pipeline's name, the Haute version that built it and when) and an entry point,
  `app.py`, serving it through the app Haute maintains. A release whose files are not
  one is refused naming the file and what is wrong; a pipeline failing on a quote is
  answered with its reason.
  A project whose `haute.toml` declares no environment of the quote store, no
  `[workbench.store.<name>]` table at all, is refused its release, the build saying to
  declare one for each database the app keeps its quotes in: an app built from it could
  keep no quotes in any environment, so the pull request's build fails. The rule is the
  build's own. `haute app serve` asks for more before it builds, the `dev` environment and
  its connection (the quote store, below), and an app started with no environment named
  still opens, its quotes closed.
  The release goes into a folder of its own: one that is or holds the project or the
  working directory, a file, or a folder holding anything but an earlier release is
  refused, and an earlier release is replaced only once the new one has built beside it,
  so a build that fails leaves it as it was.
  With `[deploy.container] base_image` set, pinned as a container deploy pins it and on the
  project's Python, which the checks ran on (another is refused, as a container deploy refuses
  it), the release is also the image's build context, the container's Dockerfile copying it,
  and `haute app build --image TAG` builds the image with Docker; the image installs
  what a scoring container installs and the quote store's packages, SQLAlchemy and
  Alembic, with the driver of each provider the release's environments declare (mssql-python,
  which carries ODBC Driver 18, for `sqlserver`, psycopg for `postgresql`, and azure-identity
  for a Microsoft Entra ID sign-in), pinned as the scoring runtime is and locked with it for
  the image's Python and Linux x86_64 (so building the release needs `uv`, as a deploy does;
  [deploy](../deploy/high-level.md), Dependency locks), nothing more.
  `haute app build --push` builds that image as `<registry>/<name>:<short commit>`, the
  registry `[deploy.container] registry` names, which it refuses to run without, as it does
  a project whose commit git cannot name, never tagging an image with no commit, and the
  project's name in lower case, as Docker takes a repository's, pushes it there and prints,
  as its last line, the reference by digest the registry holds for it,
  `<registry>/<name>@sha256:...`: what the workbench's CI publishes once per release
  and what a host is pointed at. The app
  serves the sheets on a page of their own, drawn as Preview draws them, with the same
  components filled from the app's routes rather than the builder's and nothing of the
  builder mounted: the sheets' tabs, the sheet showing, the release and who is signed in,
  and no Price and no Clear. A quote keyed in is marked against the columns' rules as
  Preview marks the sample, and priced as Preview prices it, as soon as a value is
  entered,
  whatever its cells hold, a quote with nothing typed in the cells the sheets show, the
  details the app sets and its defaults aside, marked nowhere and priced not at all; the app prices it through
  `POST /api/app/price`, which takes the values and the form revision and release the page
  was loaded with. An MTA's or a cancellation's price names the quote too (`entry`, its
  reference and option), and is refused for any other quote and for one out of date: the
  server prices the values as a save of it would keep them, with the version it changes read
  from the store, as a save prices it, so what is shown and what is saved rest on the same
  rows. The page is never sent that version and never sends it. `haute app test` prices a test
  quote, which the app does not keep, and gives the version it holds instead (`previous`, as a
  request's `haute_previous` holds it), never both; it is priced and not kept. A page drawn for another
  revision or another release is refused (409), so a page loaded from an earlier release
  reloads rather than price on a newer contract or model, a release that changed the
  model alone included: the page says it was drawn for an earlier release and offers
  Reload. While the store cannot take a quote (below) it prices nothing. The request is built
  as Preview's pricing builds it and priced through the deployed
  pipeline's engine, one quote per request, off the server's event loop, under the deploy's
  admission limit and a timeout, and answered whole: each output table's rows, with the
  request priced. A pricing the pipeline fails on is answered as the deployed pricing API
  answers one: 500 with a fixed sentence naming an incident, under which the app's log holds
  what failed, never what the node raised, whose text can hold paths, internal names and
  secrets; `haute app impact` names that incident and the app whose log holds it. A quote a
  public contract refuses (values the Workbench Input does not take, a rating factor
  missing) is answered 422 in its words, and one past the app's memory 507. The app prices at most a bounded number of quotes at once, four unless
  `HAUTE_APP_PRICING_WORKERS` says otherwise, a save's pricing among them: a pricing past
  its timeout is answered 504 but cannot be stopped, so it holds its place until it ends,
  and a pricing asked for while every place is held is refused at once (503, `Retry-After`
  saying when to try again) rather than queued behind them to time out too. `GET /api/app/release` and `GET /api/app/form` serve the release and the
  form; `GET /health` answers without sign-in, for the host's probes, with the release's id
  and, on Azure Container Apps, the revision the app runs as (Azure's `CONTAINER_APP_REVISION`),
  which a rollout reads to know which revision answered. Every other route
  needs the principal the host signed in. The identity follows `[workbench.app] host`:
  `azure-container-apps` reads the principal Azure's built-in authentication sets on each
  request, which the host strips from what a client sends, and refuses a request without
  it (401); a release built with no host refuses every request but the health check. A
  release with an `edit_role` reads the roles from the principal Azure passes whole
  (`X-MS-CLIENT-PRINCIPAL`, its claims of the type its `role_typ` names, an app role's
  when it names none): one holding the role may change quotes and any other reads them,
  `GET /api/app/release` saying which (`can_edit`), every change and save refused to a
  reader (403); a request whose roles cannot be read is refused (401), naming the header,
  since who may change quotes cannot be told. `haute app serve` builds a release of the
  project as it is saved and serves it on the analyst's machine, the principal the
  analyst's git identity, able to change quotes unless `--reader` signs them in as a
  reader, so the sheets underwriters will see are checked before a merge. It builds that
  release without the checks a deploy runs: no test quote is priced and the pipeline is
  not dry-run, so the app opens whatever those would find, and `haute app build`, which CI
  runs, and deploy still run them. Nor does it make the image's build context, which locks
  the image's dependencies with uv: `haute app serve` needs no uv, so it works on a
  computer whose policy bars uv, and `haute app test` runs on the release it leaves.
  `haute app build` still makes that context, and needs uv, so CI's build fails a pull
  request whose dependencies cannot be locked for the image. Served so, the
  app binds loopback and takes a request only for a loopback host (`localhost`,
  `127.0.0.1` or `::1`, on any port) and only without forwarded metadata (`Forwarded` or
  an `X-Forwarded-*` header), refusing any other (400) before it signs the request in:
  loopback keeps other machines out, and the host keeps out a page of a site whose name
  resolves to the analyst's machine, whose requests the browser counts as that page's own.
  No credential reaches the page.
  The app keeps the quotes saved in its quote store as rows of the form's own tables (the
  quote store, below). A hosted app keeps them in the environment its host names in
  `HAUTE_ENVIRONMENT`, one its release declares, at the database the host's own variables say
  it is at; `haute app serve` keeps its quotes in the `dev` environment its release declares,
  at the database `connections.toml` names for `[dev]` and signed in from `.env` or Microsoft
  Entra ID. In every environment, the people who own that database make and change its tables
  in SQL, starting from the SQL the schema's pane writes.
  The app starts whatever its store holds, and its page opens whatever the store holds too:
  the store is checked where it is used, for the tables that use reads and writes. The
  Quotes page's list and the people quotes are with read `quote_details` alone; a policy's
  page, the impact report's quotes and everything
  done with one quote (making, opening, saving, assigning, noting, archiving, restoring,
  marking final, amending, binding, undoing and exporting it, and reading its activity) are
  held to every
  table of the release's form and the store's activity table, and the pricing is held to
  them too, since nothing is priced that could not be saved. Each use is answered 503 naming
  why while what it uses cannot be used: `quote_store_mismatch` with each way the tables it
  uses differ from the release's form and each privilege its sign-in lacks on them, so the
  list is read while a table only a quote reads differs, `quote_store_read_only` for a SQLite store whose file, or the folder it is in, the app
  cannot write to, naming the file, since no save could land,
  `quote_store_unreachable` for a server database the app cannot reach or that refuses its
  sign-in, said naming the variables that place it and sign in to it, never what the driver
  said, which names the server, its port and the user, and logged without it, and the same
  for one that stopped answering: a connection is made and signed in within 10 seconds, a
  statement runs within 30 before it is cancelled, and a request waits 10 for a connection
  while every one is taken, so a database that never answers is refused in seconds, every
  request waiting on the one check under way, rather than when the operating system gives
  up; and
  `quote_store_environment` for an app started with no environment named, naming
  `HAUTE_ENVIRONMENT`, or one whose environment or database cannot be resolved, naming the
  variable to set; the last three refuse every use. A mismatch's refusal holds each misfit by
  its table, its column when it is one, and what is wrong (`misfits`), beside the text of
  each (`differences`, as `policy_details.is_renewal is missing`), and names the environment
  whose database it is. `GET /api/app/release` says whether the whole store fits (`quotes`),
  every table and privilege, as a rollout checks it; the page does not close on it. The page
  shows a refusal where it was met, each thing wrong said once with everything it is wrong
  of after it, a column by its table's and its name in the database ("Missing fields:
  policy_details.is_renewal, policy.excess", "Missing tables: drivers",
  any other by its own words, as "Holds string, not integer: policy.year"), and
  nothing more, as whoever
  reads it knows who looks after the database: the Quotes page says why where its list would
  be, and a policy's page where its entries would, and each asks again every 10
  seconds until it is read; a quote that cannot be opened says why where it would open, and
  asks for it again on the same bound, still saying why, until it opens; one that cannot be
  made says why in the New quote window, nothing made or kept; and a quote open when its pricing or a save is refused stays open, saying why, its
  values kept in the browser as unsaved values are (below). A store whose tables do not fit,
  or that cannot be used, is checked again at most once every 10 seconds, a request in
  between answered with the last check's refusal, so tables put right in SQL are used with no
  restart, no new image and no reload. A statement the database refuses
  because a table or column is not as the check found it makes the app check again at once:
  the request is refused as above when the check finds a difference, and when it finds none
  is answered 422 `quote_store_refused`, saying the store refused the change and the quote's
  values are kept, with an incident under which the database's own message is logged (a
  trigger's, a constraint's). What the database does is said in words, by the failure
  answers every edge uses: a SQLite file another program holds is `quote_store_busy` and a
  read-only one `quote_store_read_only` (409, the change not saved, the quote's values kept,
  the quotes left open), a file that is not a database `quote_store_damaged`, and a connection
  lost part-way through a write `quote_store_connection_lost` (503: nothing was saved, send it
  again, or, lost at the last step, as the database was told to keep the change, that it may
  have been saved, to be checked before it is sent again: a change of a quote sent twice lands
  once, but an export is one more, and a note takes the place of one left meanwhile). A
  connection never made was not lost: that is a database the app cannot reach, as above. Any
  other failure of the app's own is answered with words and an incident, never a bare "Internal
  Server Error". `GET /health` answers throughout.
  A quote is named by its reference and option, the reference URL-encoded. The Quotes page
  reads a page of policies (`GET /api/app/policies`: the filters on, search, assignee,
  order, cursor and size) and the policy's page one (`GET /api/app/policies/{reference}`:
  its entries, each with its number, which of them leads, and the references it was renewed
  to), archives everything under one as it was listed (`POST /api/app/policies/{reference}/archive`,
  sent the version its row had, answering
  with the entries it archived and their versions) and restores what that answer names
  (`.../restore`), each one write of the store. The quote routes name the entries at any of the stages
  asked for, archived ones left out, newest saved first and a page at a time, for the impact
  report (`GET /api/app/quotes`), create one (`POST /api/app/quotes`, made from another
  quote when it names
  one), open one (`GET /api/app/quotes/{reference}/{option}`: its values, its outputs as the
  pricing answered them, the request its values price as, and any preset row that no longer
  fits), save it (`POST /api/app/quotes/{reference}/{option}/save`), assign, note, archive,
  restore, mark final, reopen, bind, action and undo it (`.../assignee`, `note`, `archive`,
  `restore`, `final`, `reopen`, `bind`, `action` and `undo`, each answering with the quote as
  it left it), read its activity (`.../activity`), all the database holds of it
  (`.../held`, for the impact report, which has an app price one so held,
  `POST /api/app/held/price`; anyone signed in may ask for it, as they may open the quote, and it
  gives that quote's rows alone, in a table the form does not have only where the table holds a
  quote's reference and option and the app's sign-in may read it) and the people quotes are with
  (`GET /api/app/people`). A creation, a save, a bind, an action and an undo each carry an
  operation key, and one repeated with its key is answered first, before anything else is checked;
  then a creation and a save each name the sheets' revision and the release they were
  drawn for, refused (409) for another. The details the app sets, the quote's reference,
  `quote_option`, `stage`, `assignee`, `archived` and the quote's administration, are set
  over whatever the page sent, which is not read, a save stamped with one instant read
  before it is priced, and with nothing else typed there is nothing to save (422), what the
  sheets show decided with the app's details in place, as the page decides it, save a
  creation, which makes the quote holding what it starts with, unpriced, priced as it opens.
  A creation names the reference the underwriter keyed
  (`reference`), every creation but an alternative's, an MTA's, a cancellation's or that of a
  renewal which says it `continues` its source's, each of which
  takes its source's and names none (422 otherwise); a reference
  missing or breaking its rules is refused (422), and a reference holding a quote not
  archived is refused (409, `reference_taken`) naming that quote. A save keeps the quote unpriced, or,
  given the prices the page showed, checks its values' types, prices it again on the server
  and keeps that pricing, saying whether it moved from what the page showed, so a price kept
  is always the release's own. Each change but a note names the quote's version and is
  refused (409) with the quote as it is now when the quote has moved on, or (409) naming what
  would let it when the quote does not take it as it stands; Mark final is refused (409)
  naming each check the quote fails (`failing`), or the release that priced the quote; a quote
  the app does not keep is 404. A write whose browser says it came from another site, or,
  from a browser that does not say, whose origin is not the app's host, is refused (403). The
  app has one page, which reads its route in the browser, and the app answers every address
  with it but its API's and its files', as the editor's server does: no list of pages is kept
  beside the browser's routes, so an address the page moves to (`/policies/{reference}`,
  `/quotes/new`,
  `/quotes/{reference}/{option}`, `/quotes/{reference}/{option}/edit`) opens the same after a
  reload, from a bookmark or as a link sent to a colleague, and an address the page does not
  know is its own Not found, with the way back to Quotes. An address under `/api/` that no
  route takes is a 404 in JSON, never the page.
- **The Quotes page.** With a quote store, the app opens on the Quotes page, at `/`. It
  lists each reference once, however many options, MTAs and cancellations are under it, a
  quote not yet bound as a policy in its third term is. It is one list,
  filtered (decided 2026-12-24, in place of the lists All policies, My work and Archived): on the
  left are Draft, Final, Bound, Cancelled, Declined, Not taken up and Archived, each on or off
  with its count of references, those on highlighted in the accent blue, the first three as the page opens. A reference is at one of
  them: Archived once every entry under it is archived, whatever its status, else its status, and its
  row, and its page's head, say that one alone (decided 2026-12-28). The
  counts are of what the search and assignee find, those off among them, so a search says where
  else it matches. Below them is My work, on or off, which narrows the list to the references with
  an entry in progress that the signed-in underwriter has, as picking them as the assignee does. Above the list
  are a search box (`/` focuses it), which finds a reference by any one of its
  entries matching every word typed in the reference, quote name, insured or broker
  (`ABC-1/2` matching that option alone, a reference matched whatever the case of its
  letters), an assignee to narrow it to the references with an entry in
  progress they have, the order (newest saved, by the newest save of any of its entries;
  quote reference, A to Z; or insured, the leading entry's; ties in the references' order)
  and New quote (`N`), which opens the new quote's window over the list; neither key acts
  from a control it is typed or picked in, so `N` in a select picks its option. The list is
  a table at Haute's density, 50 references at a time with Load more, each listed once, though it
  moved from one page to another as they were read, read from the entries'
  `quote_details`: each reference with what its leading entry holds, its title (its quote
  name, else its insured, else its reference and option), insured, broker and inception
  date, under their columns' names as the schema names quote_details' columns (its label,
  else its name read as words: Quote reference, Quote name), as the order names them too,
  the date as a day; its status; what is in progress under it; the date and time any of its
  entries was last saved, with who saved it beneath, as each row of the policy's page has them
  (decided 2026-12-28); Archive, an icon; and Open, a filled button in the
  accent blue, which opens the policy's page and is the one thing in a row that opens anything.
  Archive puts by every entry under the reference, with Undo, so that the row is under Archived alone.
  It is for a reference at Draft (decided 2026-12-24): off, saying why, while the row's status is
  any other, while an entry in progress is past Draft, or once all of it is archived. Pressed, the
  entries not archived are archived together, a declined or not taken up one with the rest, or none
  is: refused while anyone else is editing one, naming it, while one is past Draft by then, and where
  anything under the reference, an archived entry among it, was made or changed since it was listed, so
  that nothing is put by that whoever pressed it had not seen. Undo restores
  the entries it archived and no other, together too, refused once one of them has changed since.
  Relative times in the app read as everywhere in Haute: "just now" under a minute, then
  minutes, hours and days ago ("5m ago", "3h ago", "2d ago") below a week, then the day and
  month, with the year when it is not this year.

  *The leading entry* is, once a term (the store, below) has a bound option, the version its
  policy stands at: of the newest term begun by today, by its bound option's inception, or
  of the first where none has begun. While none is bound it is the option saved last, one
  neither declined nor not taken up before any that is, so a closed quote never hides one still
  open. An archived entry leads only where every entry is archived. So a policy renewed under its own
  reference is listed by the term it is in until a bound renewal begins, and a renewal not
  bound is work in progress under it, whatever its dates. Today is the store's day, in UTC,
  as its other dates are.

  *Its status* is the leading entry's: Draft, Final, Bound, Declined or Not taken up, a policy
  an MTA has changed being Bound; and, from when a cancellation is actioned, Cancelled,
  with no day, whether or not the day it takes effect has come (decided 2026-12-28). "Renewed from 1 Jan 2027"
  stands beside it where the next term is bound.

  *In progress* is each entry someone may still act on: an option at draft or final of a
  term with none bound, and an MTA or a cancellation at quote and in date, none of them
  archived. Each is named by its option, as everything else names it, and by its type where it is
  no quote, `Option 2` or `MTA, option 3`, and its term before that where it is not the leading
  entry's, `Term 2, Option 4`, with who has it, "You" for the underwriter's own. So a bound policy
  with nothing in progress is not in My work, and is in it again with an
  MTA at quote of theirs, whoever has the bound entry.

  The filters, search, assignee and order are in the page's address, so Back returns to
  the list as it was. Loading shows placeholder rows, a failure says why with Retry, and an
  empty list says why: no quotes yet, with New quote; or none matching, with Show every status
  where some are at a filter that is off, and Clear search where a search or an assignee narrows it.
- **The policy's page.** Open on a row of the Quotes page opens the policy's page, at
  `/policies/{reference}`, the reference URL-encoded, so a policy whose reference is `new`
  opens as any other does; a reference with one entry has the same page. Its head holds the
  reference after the form's label for it, large, as no row repeats it, its status, and,
  each after its label, the leading entry's insured and broker, or its quote name where it holds
  neither. Which version is in force today is not said (decided 2026-12-24): the border below marks
  what the term stands at. What is done to an entry is in its row's Actions (below); the head's one button, **Archive**
  with how many entries are, opens a screen of the archived entries alone, each term's in a table
  as below, where each is restored, and **Back** returns to the rest. An archived entry is on that
  screen and no other. The button is off while nothing is archived, and the page opens on the
  archive where everything is.

  Beneath, for each term with an entry on the screen, newest first, are its number and dates, a
  link to each policy those entries were renewed from or to under another reference, and a table of
  them in the order they were made. The dates are the current version's or, on a screen without it,
  those of the option saved last, one still open before any closed. So each screen says what its own
  entries say, as the archived may be of another policy than the rest (References, below); and as the
  head names the leading entry's insured on both, an archived one for another says whose it was beneath
  its type, by its insured or, holding none, its quote name. The table
  holds each one's option, its transaction type (Quote, MTA or Cancellation, under the
  form's label for the column), its stage or, once it is archived, Archived in its place, with what the
  stage's own reason was for named beside it ("Declined: Too many losses"), and, for an MTA or a
  cancellation out of date, that it is and what was done since; its effective date (an
  option's inception), its full-term premium, its premium charged and the total charged, under Validation **Pass** in green where its `validation_passed` is true and,
  where it is false, how many checks it fails in red, "1 Fail" or "2 Fails" (neither for one whose
  row holds none), who it is with, and
  the date and time the step that left it there was made, written as the browser's language writes
  them (28 Dec 2026, 22:58 or Dec 28, 2026, 10:58 PM) and in its time zone, with who made it beneath
  and how long ago on pointing at it. Above an option's, fainter, is a row for each step
  it has moved on from (An entry's steps, below). The term's current version, its bound quote or the change actioned last, has a
  border in the accent blue; a term with nothing bound has none. Each entry shows, a little apart, Copy link and Archive, or Restore once
  archived, each an icon, then Read, Edit, a filled button in the accent blue, and Actions, a
  button of that word opening a menu of what else is done to an entry, the same list for each:
  Mark final, Bind, Mark not taken up, Mark declined, Reopen, Action, Amend, MTA, Cancel policy,
  Renew, Create alternative, Duplicate as new quote, Undo bind and Undo action; Copy link and Read alone for one who
  may only read quotes. An action, Archive among them, the entry does not take as it stands
  (the store, below) is off, saying why: its stage or its type, as that a draft is marked
  final before it is bound; that an option of its term is bound; that something on the page
  rests on an entry to undo, naming it; or that what an archived entry rests on was undone since,
  which Restore names. Where a step would make the action available, the reason gives that
  step. Renew on an out-of-date change says what made it stale. The keyboard reaches an action that is off, its reason shown under it. Mark final, Bind, Mark not taken up, Mark declined, Reopen, Action
  and both Undos ask on this page what the quote's own bar asks, and are made of the
  entry as it was last saved, the page staying where it is: Mark final, Mark declined and
  Action say so while this browser keeps values typed on it and never saved. Amend opens the
  entry to edit, as its new details are typed on its sheets. What
  is made from an entry is the policy's page's alone: a quote open is for working on it. The
  page is read again, once answered, after a change made or refused here, if it still shows
  that policy; one that had no answer is sent again as it was, and so made once. A question still
  open as the page moves to another policy or is left is dropped, changing nothing. The Undo
  offered as an entry, or on the Quotes page a reference, is archived outlives the page, and says
  what came of it wherever it is pressed. Back to
  Quotes returns to the list as it was last shown. Loading shows placeholder rows, a failure
  says why with Retry, a refusal of the quote store asked again as the list's is, and a
  reference the app keeps nothing under says so.
- **An entry's steps.** An option of a policy has a row on its page for each step of its life, the
  oldest first: made, marked final, reopened, bound, undone, amended, declined and marked
  not taken up. The last is the option as it stands. An MTA or a cancellation has one row, as it
  stands, which says Quote and then Actioned (decided 2026-12-28), and once undone Quote again with
  the reason; its History has each step it took. Whatever else is done to it, as assigning it or archiving it, begins no row, and a
  save writes over the one it finds, which says when it was last saved and by whom. Each row says
  the stage the step left the entry at and, where that doesn't, what was done, "Reopened",
  "Amended", "Bind undone" or "Action undone", with any reason given; when, and by whom; and what the
  policy's premium comes to with it, without fees, as the form shows its amounts:
  - its full-term premium, which a cancellation has none of, alone, with nothing of what it moved by
    (decided 2026-12-28);
  - its premium charged, what the entry charges itself: an option's premium, and what an MTA or a
    cancellation adds or, below 0, gives back, with no plus sign;
  - the total charged, Haute's own heading: what the policy is charged in all with the entry, an
    option's premium and, for a change, what was charged up to the version it changes with its own
    charge added. Like the premium charged it leaves out fees, so the one column adds up to the other
    (decided 2026-12-28), and it is not the store's `total_charged`, one entry's premium and fee.

  The premiums are what the entry's tables hold and, on a row a save or an amendment has written over
  since, what the history kept of what it held, blank where it kept nothing. A row the entry has moved on from
  says no more, as the history holds no more of it, and opens nothing. One whose stage was changed
  with SQL, or whose history says nothing of it, still has its row as it stands.
- **A quote in the app.** A quote opens to read at `/quotes/{reference}/{option}`, the
  address Copy link copies, and to edit at `/quotes/{reference}/{option}/edit`, a new quote
  opening to edit once it is made. Read shows the quote as saved, its price as saved, taking
  no typing and no change, under the bar a quote opened to edit has, each button where it is
  there and Save greyed out: the bar holds no Edit, which its row on
  the policy's page has. One person edits a quote at a time, the same
  person from any tab: Edit holds the quote for its editor, and pressed on a quote someone
  else is editing it says who and opens nothing. The hold is a lease the page renews every 30
  seconds while the quote is open to edit, let go as the page leaves the quote or the tab
  closes, and lapsing three minutes after the page stops renewing it, so a closed laptop
  frees the quote; it is kept in the app's memory, right for an app running as one replica,
  and a restart frees every quote. While it is held every save and change from anyone else is
  refused naming its editor, and a page whose lease someone else took once it lapsed holds
  the quote read only, saying who is editing it, what was typed kept in the browser. Nothing
  is lost when a lease lapses early: a save over a version the quote moved past is refused
  as ever. A quote read only says so beside its stage, its Save, Mark final, Reopen, Bind,
  Undo bind, Action and Undo action saying to press Edit, and shows that it is final, bound,
  actioned, declined, not taken up, archived or out of date however it was opened, a closed one
  with who closed it, when and why; the notice
  naming who is editing it offers Try again, which takes the quote once it is free, and says
  what was typed is kept only when something was. The bar leads back to the policy's page, and
  Back to Quotes from there to the list as it was last shown, its statuses, search, assignee and
  order. The bar names the environment the app
  keeps its quotes in beside the release. Once the release is read, an app whose environment
  is not `prod` (dev, staging, any other name, or none named) is framed in a thin red border
  on every page, so a test app is never taken for production; prod's has none. Mark final on a quote saved without a price says
  the quote has no price yet. The quote is on the sheets,
  under its bar: back to its policy, its reference and option, its name (its
  `quote_details.quote_name`, given in the New quote window as the quote is made and
  never changed after), that it is an MTA or a Cancellation when it is one, its stage or,
  when archived, Archived in its place
  (restored from the policy's page alone, as its notice says), who it is with (reassigned
  from the people quotes are with, or a name typed), Save with History under it, beside them
  Validation with, under it, Mark final or, for a final, declined or not taken up quote, Reopen,
  which asks why, or,
  for a bound one, Undo bind, which asks why too, or, for an MTA or a cancellation, Action
  and, once it is actioned, Undo action, which asks why, beside them, for a final quote alone,
  Bind, and why the quote has no price. Bind asks first, and is off, saying why, while
  another option of its term is bound, while the term before it has none bound or ends after
  the quote's inception, or while the quote's inception and expiry dates are
  missing or cover no day. Action asks first, and is off for what Mark final is off
  for. Undo bind and Undo action are off, naming it, while a later version of the term
  stands or anything else in the policy rests on it, as on the policy's page. The server's answer is the one that counts. Validation
  is outlined green while the quote on the sheets passes every check marking it final, or
  actioning it, makes (the store, below), red while it fails any, and says how many fail; pressed, it
  opens a box under it listing the checks failing, and none of those passing: a
  required column (needs a value), a column with a range (the range) or allowed values,
  a change's effective date (the days it is held to) and a validation (its message), each by its table's name and its column's label, one of a
  many-row table naming its rows; with nothing failing it says so. The checks are
  made in the browser on what the sheets hold, the values typed and the price as last made,
  which follows the typing once it pauses, so the button does not turn red at each key, by
  the rules the server marks a quote final by
  (`frontend/src/utils/quoteChecks.ts` and `src/haute/_workbench_checks.py`, both held to
  `frontend/src/utils/__tests__/fixtures/quoteChecks.json`), so the button says what Mark
  final, or Action, would for the quote once saved as it stands; the server's answer is the one that
  counts. A form with nothing to check is green. Pressing outside the
  box, or Escape, closes it. Preview's toolbar has the same button over the sample.
  Beneath are who saved it
  and when and the quote it came from. The quote is priced as it is
  typed, and as it opens while it may change and has no price of this release, unpriced or
  priced on an earlier one. Save waits for that pricing to settle, a value entered while it
  waits priced too, and keeps the quote priced when the values settle on a price, and
  unpriced when they could not be priced, its label Save either way;
  with nothing typed, the details the app sets and the defaults aside, there is nothing to
  save, and nothing new to save while the values are as saved and priced as saved on this
  release (a price made since, or one of an earlier release, is new). A save holding a value
  not of its column's type is refused, naming each, its values kept on the sheets unsaved.
  A save keeps on the sheets what was typed into the cells the quote left out as it was
  written, the details the app sets on it, such as who saved it, deciding as any value does,
  though the store keeps nothing of them: a sheet hidden, saved and shown again shows what was typed while
  the quote stays open, and a quote opened again starts those cells as Defaults says.
  Mark final is off while the quote has unsaved values or no price of this release, and
  while Validation says it fails a check ("The quote does not pass Validation"), so the
  press is not offered to be refused; the server still checks, and a refusal names each
  check the quote fails. Whether a saved quote is priced is
  for Mark final alone: neither the page nor its history says priced or unpriced, as an
  underwriter cares whether a quote is final, and a pipeline run is not a quotation
  (decided 2026-11-05). Mark final's reasons and refusals ask for the quote to be saved, or
  saved again on this release, without saying priced. If the app reopens the store before or
  during pricing and its tables still fit, the same Save completes once with the price it
  obtained. A save and a change name the version
  the values were opened or saved at, which a note does not move, so a save over a quote a
  colleague moved on meanwhile is refused rather than written over theirs; an answer
  arriving once another quote is open, or the quote was left, is that quote's no longer and
  is dropped, and a quote being opened takes nothing typed and saves nothing until it is
  read. A question asked about a quote (Mark final, Reopen, Bind, Action, either Undo, a name for who it
  is with) is
  dropped as the page moves to another quote or is left, and a change only ever changes the
  quote it was asked about, refused naming it once another is open. A save is written once
  whatever is lost on the way: its operation key stays bound to what it sent, and a save
  whose answer never came, or came as a server failure (a status of 500 or more), is kept as
  it was sent, in this browser's draft too, so the next Save repeats it exactly before
  saving anything typed since; only a refusal (a status below 500) lets it go, and a repeat
  that landed and was changed since by someone else is let go as done, the page offering
  the newest. A Bind, an Action and an Undo are written once in the same way while the quote
  stays open: pressed again after a lost answer, one goes under the key it was first sent
  under. While a save or a change is being made, Save and every control that changes
  the quote are off. The cells of the columns the app sets take no typing, nor, once the quote is made,
  does its name's, which every save keeps as it was made, nor any cell an MTA or a
  cancellation takes from the version it changes (the store, below); assigning,
  restoring, marking final, reopening, binding, actioning and undoing each change the quote's details,
  its values and prices kept, which the sheets take on, what was typed kept. A new quote is
  keyed in a window before it is made. New quote opens it over the Quotes page, its list as
  it was; Duplicate as new quote, Renew, Create alternative, MTA and Cancel policy over the policy's page
  they are pressed
  on; and Save as new, after a save conflict, over the quote, its unsaved values kept. Duplicate as new quote opens the existing window from the chosen
  option. It warns about rows the form cannot copy and creates a draft under a new reference.
  The original is unchanged. Cancellations cannot be duplicated. The window
  holds the quote's reference and the other columns of `quote_details` the underwriter types on
  a new quote
  (`quote_name`, `insured`, `broker`, `inception_date`, `expiry_date` and `is_renewal`) in
  the table's order, each drawn as a Collection draws its column, every one shown and
  checked whatever the sheets show or hide: the reference required and fitting its rules,
  the quote's name required, as it is never changed after, and every value fitting its
  column, a required one left empty for Mark final to ask for;
  Create waits on them, and Cancel or `Escape` closes a window that has sent nothing,
  leaving the page behind it as it was. MTA's and Cancel policy's are of
  the policy their title names, so they hold neither the reference nor, on an MTA, `is_renewal`,
  each the version's: first the columns saying what the change is
  that are typed on one (`effective_date` and an MTA's `rates_basis`, on Effective date; a cancellation's
  `cancelled_from_inception`, `effective_date`, `cancellation_reason`, `fee` and
  `refund_fees`), and nothing of quote_details, as the insured and broker among it are the policy's
  (decided 2026-12-24): the date required and within the days a change of the version can
  take effect on, or the inception date where the cancellation is from it, the reason required, one of
  its list where it has one, and the fee left
  empty or within its range. The rest is the version's, as the window was filled from it;
  an MTA names and refuses a row whose value is no longer allowed. A cancellation
  names the row and retains it. Neither window warns about
  a row a release leaves nothing of (*An MTA is its policy and what is typed on it*, below), which
  the windows of an alternative and a renewal name too, as what they make is without it. Renew's asks
  first which reference the renewal goes under, Continue `ABC-1`, its source's, or New
  reference, with neither picked, and Create waits for one: continued, it is the next option
  of its source's reference, in the term after its source's, and the reference takes no
  typing; under a new one it is a policy of its own, its reference keyed. Continue is off,
  naming it, once that next term has a bound option, which is the one to renew, or another quote
  has the reference now. New quote's starts as a new quote's defaults;
  a duplicate's, Renew's and Create alternative's are filled from the source as it is kept,
  without the details the app set for it, its name kept, its reference blank, but
  for an alternative, or a renewal that continues it, whose reference is the source's and
  takes no typing (an MTA's, which
  is another MTA, has an MTA's window, its date filled in), a renewal's inception and expiry
  dates empty, since the old term's are never its own and one bound for them would insure the same days
  twice; Save as new's from
  the values on the sheets. Renew's window has no box for `is_renewal`, nor has that of an alternative
  of a renewal, as the app ticks it on both (Terms, below); on any other quote the underwriter says it.
  A reference is trimmed and kept as keyed, in Unicode's composed
  form, 1 to 40 characters, no `/`, which the app puts before the option, no control
  character, and not `.` or `..`; two are one reference only when they are the same, case
  included, so `ABC-1` and `abc-1` are two. Create makes the quote from what the window holds
  over a new quote's defaults, the source's values or the sheets' values, under the reference
  keyed as option 1, or, where every quote under it is archived, the option after them, an
  alternative or a renewal that continues under its source's as its
  next option, and moves to its own address; a reference in use is refused naming the
  quote holding it, with Open it. The whole creation is kept in the tab before it is sent:
  while unanswered the window takes no typing; a refusal lets it go and opens the window for
  typing again; an answer lost, or a failure of the server, offers Try again, which sends
  the creation as it was, and Close, which keeps it, and a kept creation is offered back
  with Try again and Discard the next time the app opens in the tab, so a quote is made once
  and nothing typed is lost. `/quotes/new` is the Quotes page with the window open,
  `/quotes/new?from=…&option=…&as=` `duplicate`, `renewal`, `alternative`, `mta` or
  `cancellation` the Quotes page with the window filled from that quote. A quote made from another names what it was made from and any row of it that
  no longer fits. Made, it is clean: left as it opened it keeps no draft and asks nothing on
  leaving, and one left with nothing typed stays a draft; an answer arriving once the page
  moved on does not move it, nor does leaving a quote whose unsaved values the leave guard
  keeps, and a quote made where the page did not move says so, "Made" and its label; one who
  may only read quotes makes none. The sheets take no typing and are not priced, and Save is
  off, while the quote is final, bound, actioned, archived or, an MTA or a cancellation, out
  of date, which a notice says with what was done since. A save the server priced differently from the
  sheets says so and shows the server's price. A save or change over a quote moved on since
  it was opened names who moved it, keeps the underwriter's values, and offers to open the
  newest or to save the values as a new quote, keyed in the window filled from them, made
  unpriced as a duplicate is and priced as it opens, off on a cancellation, which none
  is made of; a page drawn for an earlier
  release says so and offers to reload. Values not yet saved are kept in the browser as they
  are typed, again as the quote is left, whatever another tab of it did with what was kept
  meanwhile, and again after a save for what was typed during
  it, and offered back when the quote is opened again, or restored or reopened, as not saved
  to the server, or, where a save of them had no answer, as one that may have been made, until
  they are saved or discarded; only a quote that may change offers
  them, and they are put back on its sheets' columns alone, the details the app sets as the
  quote has them. What is being typed in a field is among them before the field is left: it shows
  as unsaved and can be saved, and leaving the quote, closing its tab and someone else taking the
  quote each put it on the sheets first. A change of a quote's stage is made of it as saved, so its
  question is withdrawn once anything else is on the sheets, as the rows of an Import run before
  it are when they land, and the sheets take nothing from when it is sent until it is answered.
  Leaving a quote with unsaved values asks first, Back and Forward too, the
  history's entries kept as they were, and closing the tab warns. Archiving says so with
  Undo, which restores the quote archived whichever is open by then. History, on the right,
  holds the handover note, edited there, the quotes it came from or that were made from it,
  and what was done to the quote, by whom and when, newest first, with the reasons given
  for a Reopen, an Undo and an Amend, and an export saying so once a later save or amendment has
  changed what was sent.
  Ctrl+S saves.
  While its store cannot be used the app still opens: the Quotes page says why its list
  cannot be read, and a policy's page why it cannot, each asking again until it can, and a
  quote says why it cannot be opened, made,
  priced or saved, naming each table and column that does not fit. One who may only read quotes is offered nothing that changes them: no
  New quote on the Quotes page, nothing but Read and Copy link on a policy's, and every
  quote read only, saying that changing it needs the app's edit role.
- **Amending a quote in the app.** Amend changes a quote that is final or bound, its premium too, and
  leaves it at its stage. It is on the bar of a quote opened to edit that is final or bound, and off
  on a bound one, saying why, once a later version of the term stands or the days the project gives
  have passed since it was bound. Pressed, it reads the quote again and its sheets take typing as a
  draft's do, rows, Imports and the marks on what breaks a rule among it: what the app sets and the
  quote's name alone take none, nor, on one made with Renew, that it is a renewal. The bar then says
  Amending, with
  Apply in Save's place, which Ctrl+S presses, and Cancel in place of Amend, Bind, Reopen and
  either Undo, and every other change of the quote is off, its Exports too, as the sheets hold what
  the store does not. A notice names each MTA and cancellation at
  quote that the amendment will leave out of date.
  The quote is priced as it is typed, on the running release, and the sheets show that price, but for
  one that only the rates have moved. Where what is typed comes to another premium or fee than the
  quote has, the quote as it is stored is priced too, once, and while the two come to the same the
  sheets go on showing the price the quote has, which it will keep. So an address put right on a
  policy sold at older rates never seems to change its premium.
  Apply is off, saying why, until something is changed. Where the changes move the premium or the
  fee, a question shows each as it is and as it would be, with what would then fail, and offers
  Change the premium and Keep the premium, or the one of them the quote can take. Where they move
  neither and something then fails, it lists that and offers Apply. Both ask for a reason, and
  Cancel goes back to the sheets as they were typed. It is asked of what the sheets held as they
  were sent, so once they hold anything else, as when an Import's rows land, it is withdrawn, and
  the page says the amendment was not applied. Where the server refuses, as it does a final quote
  details it could not be marked final with, the page says why whole and keeps what was typed. Applied, the
  quote is read as it now stands. Cancel on the bar puts the quote's own price back, and asks first
  when anything was typed.
  What is typed is kept in the browser as unsaved values are, marked as an amendment, with what its sheets opened with, so what was typed is told from what was there.
  Opened to edit again, the quote offers it back and is amended again: the cells typed, the rows
  added and the rows taken off are put back on the sheets as they open now, and everything else is
  as they open. So one kept across a release changes nothing nobody typed: a row the form allows
  again, a new column, what the store keeps outside the form and the order of rows nobody moved are
  as the quote has them. What was typed into a column or a row the sheets no longer show is named
  and left out. Rows go back as rows, added, taken off or moved, only on a table that tells its
  rows apart as it did, by an index typed, by an index's allowed values, each with a row of its own,
  or by their numbers, which are their places, where those are the same; on any other they are
  named and left out, the cells typed on the rows it still has going back. One typed over
  contents the quote no longer has is only discarded, its rows being those of other contents.
  An amendment whose answer was lost may have been made, so it is sent again as it was, as a
  save is: until it is answered its sheets take no typing, Cancel is off and Apply sends that
  one, and after a reload the quote offers it back to send again or discard. One the quote moved
  on from is refused with the newest offered and, unlike a save, no new quote made of it.
  History shows an amendment's reason, each cell changed with both values, the premium and the fee
  among them, each row added or taken off, and, marked, a premium or a fee kept beside what it was
  priced at, what then failed, and why there was no price.
- **Shown when.** A sheet, a section, a component, or a Table's column or a Collection's
  field, with conditions shows only while they
  hold on the values typed into the sheets: a new quote's defaults alone while building, and in
  Preview the sample or the underwriter app's quote; a section on a sheet that does not
  show does not show either, nor does a
  component in a section that does not show, nor a field of a component that does not show.
  - **A condition holds** while its column is an input of a one-row table and on a Table or a
    Collection that shows it, the component showing and so does its field, and the value
    typed into it passes the test, read as the server types it:
    text without the spaces around it, compared exactly; a tick box ticked or not, one
    never touched unticked; a number read as the sample's numbers are (a currency sign,
    separators and spaces allowed) and compared as a number; a date as the day it names;
    and a cell blank or untouched as empty. Text within text compares as equals does:
    `contains`, `starts_with` and `ends_with` pass a value holding the text tested for,
    at its start or at its end, exactly, without the spaces around either. Of the tests
    other than the ticks, an empty value passes `empty`, `not_equals`, `not_contains`
    and `not_one_of` alone, and a value not of its column's type (text in a number
    column, or a tick left in a column since retyped) `filled`, `not_equals`,
    `not_contains` and `not_one_of` alone. A test against another field holds only while
    that field shows too, as its own column must, so hiding still only hides more, and
    reads the other field's value as it reads its own: one in a one-row table's first
    row, or, in a test of a row, the same row's. A value there that is not one of its
    type, blank among them, gives nothing to test against, which `not_equals` and
    `not_contains` alone pass. A Date against another Date compares the day with that
    day and its days added. A condition on an output column holds here whatever the price
    (On the price, below). A condition that cannot hold as written
    never holds: one naming a column that is not in a one-row table (gone, or a many-row
    table's), one testing `quote_details`' `validation_passed` or testing against it (the
    checks work it out from the rules of what shows, so it never decides what shows: were
    it to, the answer a save wrote would change what marking final reads of the same
    values), one testing or testing against one of the seven inputs of `transaction_details` that hold
    what an entry charges, its `full_term_premium` an output as any other (What each entry charges,
    below), a condition on rows naming a table that is not a many-row table, a test of a
    row naming a column that is not its table's or is a numbered index, a condition on rows whose
    tests and total name both inputs and outputs, a condition on an output
    tested against another field, a total of a column that is not a number column of its table other than its
    numbered index or against a value that is not a number, a test its column's type does not take, a number of
    values its test does not take (none for the ticks, `filled` and `empty`, at least one
    for `one_of` and `not_one_of`, else one), or a value its column could not hold (blank,
    not a number, a fraction for an Integer, not a `YYYY-MM-DD` day); a test against
    another field that takes no value or several, that has values typed too, whose field
    is not an input of a one-row table (in a test of a row, a column of its block other than
    a numbered index) or not of its column's type; and days added but to another Date field.
  - **On a list.** A condition on a many-row input table's rows, its tests and total naming
    inputs alone or nothing, holds while each column it
    tests, and a total's column, is on a Table that shows it (for a count without tests,
    one of its table's columns other than a numbered index), and its rows pass: any of the table's rows
    passing all of its tests, every one of them passing them all and there being at least
    one, the number of rows passing them all by its test, compared as whole numbers, or the
    total of its column's numbers in those rows by its test, compared as numbers to 15
    significant digits (so 0.1, 0.2 and 0.3 sum to 0.6), each row's value read as a one-row
    table's is. A sum of no numbers is 0; a least, greatest or
    average of none is empty and fails every test; a cell that is blank or not a number adds
    nothing to a total. A
    table's rows are those a grid showing it holds (an index of values gives every one of
    those) with anything but a numbered index in them, whatever
    the sheets hide: a row with nothing typed in it is no row, as the quote leaves it out.
  - **At least some.** A `show_when` or a group whose `match` is a number holds while at
    least that many of its conditions hold, a group counting as one: a section that shows
    while two or three of three cover boxes are ticked needs at least 2 of the three
    boxes' conditions. Asking for more than it holds, it never holds.
  - **Groups.** A group holds while all of its conditions hold, any, or at least a number
    of them, as its `match` says, and counts as one of its `show_when`'s conditions: a
    section that shows while the cover is Comprehensive and either a driver is under 25 or
    the claims count is at least 2 needs all of the cover's condition and a group needing
    any of the other two.
  - **On the price.** A condition on an output, on a table's rows whose tests or total
    name an output, or on the rows of a table of outputs alone, tests
    the price the sheets show, in the Show when of what takes nothing typed: a Heading, a
    Chart, a Collection or a Table of output columns alone, a field of an output column,
    or a section or a sheet holding only those. What shows is decided from the inputs
    first, such conditions holding, so the price never decides what is priced; they are
    then applied to the price the sheets show, the last one while a new one is on its way,
    and, before the first and after a pricing that fails, every output read as empty,
    hiding what holds them as any condition hides. An output's value is tested as a typed
    one is (a number as a number, a tick as a tick), a many-row table's priced rows, the
    rows its answer gives, as a list's, against values typed alone, never another field,
    whether or not a component
    that shows has the output. A Table of referral reasons shown while `referral_count` is
    above 0 is hidden until a price gives a count above 0, and again once one gives none.
    The server, which decides what a quote leaves out, holds them all, as they change
    nothing there. One on what takes values typed, or on a section or a sheet holding such
    a component, a Collection of input fields or a section holding one placed there later,
    is a problem the view names, and is never applied: hiding by the price there would hide
    values still priced.
  - **Fields.** A Table's column or a Collection's field with a Show when of its own hides
    by it as a component does, within its component: a Collection's fields after it close
    up, flowing on through its columns, a spacer going with the fields after it, up to the
    next spacer, while it has some and all of them hide; a Table leaves the column out of
    its grid, and a transposed Table the field's line. Its conditions may test its
    component's other fields, which is what they are for: the earthquake fields of a
    Collection shown while its earthquake box is ticked. A field that its own value alone
    shows could never show again once hidden, as a section's own tick box inside it could
    not.
  - **Decided at once.** What shows is decided for the whole form together: everything
    starts shown and anything whose conditions fail is hidden, which may hide a column another
    condition tests, until nothing more hides. So a sheet that shows when a box on a
    hidden sheet is ticked is hidden too, whatever the box holds, as is a section that
    shows when a box in a hidden section is ticked, and the order of the sheets, sections,
    components and fields decides nothing.
  - **A quote is what the sheets show.** A value typed into an input column that is on
    Tables or Collections, none of which shows it, is left out of the quote, as if it had never
    been typed: a row with nothing typed in it but such values is left out as an empty row
    is; the index, which nothing is typed into, is never left out, nor is the column
    giving a table its rows while it keys the table; a column on no Table
    or Collection is not left out; and nor is a column of `quote_details` the app sets,
    which every request holds, so a sample holding only such a value counts as typed in
    Preview, though in the app, where they are locked, it does not. A Chart takes nothing typed, so the columns it plots
    count for nothing here: a value only hidden components take is left out however a Chart
    that shows plots it, and a condition on a column only a Chart plots never holds. A
    Heading shows no columns, so it counts for nothing here either, while it hides and
    shows by its own conditions, its section's and its sheet's as any component does. The
    values are kept, not cleared: they stay in the sample and the
    quote as typed, the sample saved with them, and are in the quote again once their
    column shows. The server leaves them out where it makes a quote of the form's values,
    so the sample priced in Preview, the sample a Workbench Input previews on and the
    app's quote leave out the same values. What is left out is what the sheets hide for the
    values typed. What they hide only for what the entry is is held all the same, priced and
    stored, its rules unchecked as those of anything hidden are. An MTA is what it is by the
    whole of its `transaction_details`, the project's own columns among them, and by the
    details the app sets, its stage and its option among them. So what an MTA hides by a
    condition on any of those, or against one, the policy has still, and an MTA with nothing
    typed on it is priced on all its version was, at either of its rates. The same goes for what
    the policy's own sheets hide, as by a condition added since it was sold. A quote is a draft
    or past it: what it hides only for a stage past draft it holds as it did as one. A
    project's own column of `transaction_details` is left out however it hides, being the one
    entry's. A cancellation leaves out nothing else, holding every other input as the version
    it cancels does (What it takes from its version, below).
  - **While building** a new quote decides, its defaults alone typed: a hidden sheet's tab, a hidden section, a
    hidden component and a hidden field are drawn faded, still shown, selected and edited
    like any other, the sheet's sections and a component's fields keeping their places;
    the sheet being built is decided as if it showed, so its own conditions fade nothing on
    it, its tab alone marking it hidden, and what is on it fades for its own conditions; and
    a sheet, a section, a component or a field with conditions carries an eye (a section's
    in its bar, a field's after its label, or a column's in its header), struck through
    while it is hidden, that names its conditions on hover.
  - **In Preview** the values decide as they are typed, the sample or the app's quote: a hidden sheet has no tab; a hidden
    section is not drawn and the sections under it move up to close the space it took;
    a hidden component is not drawn, its place in its section left empty, since the
    components are placed freely in it; and a hidden field is not drawn, its component
    closing up around it (Fields, above). While the sheet chosen is hidden, the first sheet
    that shows is shown in its place, and while none shows the view says "No sheet shows
    for this quote." Fitting takes the components that show. While a pointer's primary
    button is pressed on the sheet, what shows and where, the sheet showing included, stays
    as it was when it was pressed, and changes once the press ends (released, cancelled, or
    taken by a context menu or another window), so a value committed by the press (a text
    cell left for a tick box) never moves the press's target from under it. A press on a
    dropdown holds nothing: its menu opens where it is and takes the release. When what shows
    changes above the section holding the focus, or else above the first section reaching
    into view, the sheet scrolls by as much as that section moved, so the underwriter's
    place stays where it was; nothing scrolls when that section itself closes.
  - **Problems.** The view names, on the dashed frame of a component, on a section's bar
    and in the warning colour on a sheet's tab, on hover and to a screen reader, what stops
    a sheet's, a section's, a component's or a field's conditions doing what they say, a
    field's on its component's frame naming the field: a condition
    that cannot hold as written, saying why; a value that is not one of its column's
    allowed values; a `show_when` or a group asking for at least more conditions than it
    holds; and a sheet, section, component or field that nothing could show again once
    hidden, since each column its conditions need (for a count without tests, each of its
    table's columns but the index) is on no Table or Collection, or only on
    itself, on its own components or on components or fields that cannot show without it,
    as a tick box in the very section it shows is. None is refused: the form is saved as it is.
- **Collapsing.** A section whose `collapse` is `open` or `closed` is one the underwriter
  closes and opens, in Preview and in the underwriter app. It is drawn under a bar 32 tall
  across the sheet, part of what the underwriter reads, in the sheets' colours (the
  components' background, the border colour, the font colour): a chevron, pointing down
  while the section is open and right while it is closed, its `title`, its `description`
  after it while it has one, and, while it is closed, how many of its fields have
  changed from what a new quote starts them with, "3 changed": a value where none starts,
  a default changed, cleared or, for a True/false column ticked to start, unticked, but
  never a box left unticked or text left blank where nothing starts, a table holding no
  row, an index the sheets give or a column the app sets, a field counting once however
  many rows change it, and a mark in the warning colour while
  a value in one of its fields breaks its column's rules, titled with how many do. The
  bar is a button, its section's first stop for Tab and a screen reader, telling whether
  the section is open (`aria-expanded`); pressing it, or Enter or Space on it, closes or
  opens the section. Closed, the section is its bar alone: its components are not drawn
  and the sections under it move up, as they do for a hidden section, the underwriter's
  place kept as it is then (In Preview, above). A section whose `collapse` is `never`, the
  default, has no bar and cannot close. Closing changes only what is drawn: a closed
  section's components and fields still show for every other purpose, their values kept,
  priced, saved and exported as typed, where a hidden section's may be left out (A quote is
  what the sheets show, above), and a section that does not show has no bar. Each section starts as its
  `collapse` says, and one that starts closed opens of itself once a field of it that
  shows has changed as "changed" counts it, so a quote opened with changes there shows
  them, a default unticked among them, and a value an Import puts there comes into view;
  from then it stays as the underwriter leaves it, opened or closed, changed back or not. Opening another quote in the underwriter app starts
  every section again as its `collapse` says, and saving the quote, or restoring what this
  browser kept of it, does not; Preview keeps the sample's sections as they were left.
  Pressing a bar first leaves the field being typed into, so what was typed in a section
  being closed is entered, whichever browser. Which sections are open is no part of the form or the quote, so it is never
  saved or undone, and a quote saved or exported is the same whichever are. While
  building, every section is drawn open under its building bar, which carries a fold mark
  while the section collapses, titled with how it starts, Build's layout unchanged.
- **Collapsing a Table or a Collection.** A Table or a Collection has a `collapse` too,
  `never` by default, set on its Display pane after Show when. One that collapses always
  has its title row, titled or not, marked while building with how it starts; in Preview
  and the underwriter app the row is a button, a chevron before its title, telling
  whether it is open (`aria-expanded`), and pressing it closes or opens the component.
  Closed, it is drawn as that row alone, ending in its count and warning mark as a closed
  section's bar does, counted over its own fields; the space it leaves under it is kept,
  nothing on the sheet moving, so a component that should close up as well is put in a
  collapsing section. Closing is display only, as a section's is, and it starts, opens of
  itself and starts again for a quote the app opens as a section does (`widgetsOpen` in
  the view store, beside `sectionsOpen`).
- **Saved.** A successful save of the form adopts the folder's new revision; the project
  save then fetches the tables afresh, so the Workbench Input's and Workbench Output's
  ports follow the schema, as after any fetch, and saves the pipeline. A save refused
  as stale keeps the edits and says so, in a toast and in a banner in the view whose
  Reload reads the folder again, dropping the edits and the history.
- **The tables as the pipeline holds them.** Each input table's inputs are a table of the
  Workbench Input's, in schema order, and each output table's outputs a table of the
  Workbench Output's, in schema order and in the same shape: each its schema table's name,
  its port, that name with `_input` or with `_output` (`ce_equipment_input`,
  `ce_equipment_output`, `quote_details_input`), `one` row per quote or `many`, and its
  columns, each its name and its type: the input side the quote's identity and the table's
  inputs, its index among them in its type; the output side the identity, then, for a
  many-row table with inputs, its index under its name and in its type, then the table's
  outputs, a many-row table of outputs alone's index first among them (below). A table's two ports are never one name, so a node named as the output side it
  fills never clashes with the input side's port. The form's labels, rules and allowed
  values stay in the form: the pipeline has no use for them, and of how an index gets its
  values it holds only what the Workbench Output acts on: a numbered index of outputs alone,
  which it numbers, and the values an output-only index of values holds. In each quote a one-row table is
  an object under its schema table's name and a many-row table a list of objects under it;
  a request is one quote, holding the tables' inputs, and a response one quote, holding their
  outputs. A block with no column of its own is not a port: there is nothing to read into
  it or fill. The
  sample is one quote: each input table with values
  under its name, an object for a one-row table and a list of its filled rows for a many-row
  one, rows with nothing typed left out, a numbered index numbering them as they stand and
  a typed one or one of values holding its row's value. Each value
  is as its column's type holds it: a number typed with a currency sign or separators is a
  number, whole digits in an Integer column read exactly however large, an unticked box in
  a filled row is false, and a value that is not of its column's type stays as typed, for
  the Workbench Input to report.
- **The Workbench Input.** A pipeline takes the tables through the Workbench Input:
  `workbenchInput` in the pipeline document, declared in the pipeline file with
  `@pipeline.workbench_input(config=...)` (a submodel's file uses `@submodel.workbench_input`)
  and configured in `config/workbench_input/<function>.json`, which holds neither its tables
  nor its sample. In the editor it is "Workbench Input", badged "WORKBENCH IN", in the entry
  group with the Quote Input's colour and shape and an icon of its own. Its tables are the
  form's input tables and its sample the form's sample quote (The tables as the pipeline
  holds them), read from the form folder wherever the pipeline runs (below).
  - **Read as dataframes.** A Workbench Input has one port per input table, `<table>_input`, and reads a quote
    into them with no JSON path, each table under its own name in the quote: a one-row table
    is its one row (of nulls when the quote does not hold it) and a many-row table the rows
    the quote holds.
    Each value is read as its column's type holds it: a whole number for an Integer, a
    number for a Decimal, text for Text, true or false, and a `YYYY-MM-DD` date; a value that
    is not, a part of the quote that is not of its table's shape, or a quote that is not an
    object, is refused naming the spot. A key the tables do not name is not read, and a column
    a row does not hold is null. `Pipeline.score` takes frames already split per table, by
    port (`ce_equipment_input`); a
    deployed pipeline's `/quote`, deploy's test quotes (each case scored as a request of its
    own) and its dry run read the request through the same reader, one quote per request,
    each table under its name, from the records as they were sent (a frame built from them
    by inference would type them first, and refuse a misfit as Polars does rather than as
    the input does), so a deployed Workbench Input gives each port its table, as a
    deployed Quote Input with tables does ([deploy](../deploy/high-level.md)).
    The memory estimate of a deployed run sizes each consumer from the table that feeds it,
    not from the one-row request that holds them all. None of them reads the sample. Haute calls the two the request inputs and decides this
    once, from one set holding both types; tests fail when a check in the code names the Quote
    Input alone where it means a request input.
  - **The quote's identity.** A request and a frame differ in shape. A request's tables
    hold their own columns, and the quote's reference and option are named in its
    `quote_details` alone: a request without them, with an option below 1, or giving either
    in another table, is refused naming the spot, and one holding no `quote_details` at all,
    as a test quote written before the pipeline read a workbench's does, is told the shape to
    add. Reading it puts them on every row of every
    table leading with them. Every quote has them: the sample, read in editor runs, previews
    and `run()`, and the null quote, which an empty sample and deploy's dry run read, are
    priced under the stand-in, `12345` and option 1, which the form never keeps; deploy's
    request schema holds them in `quote_details` alone. The app's own requests hold the
    quote's, whatever its sheets hide, as they hold every column of `quote_details` the app
    sets and the six of `transaction_details` saying what the entry is. Those others a request may
    leave out, null then: a deploy caller's values are
    priced as sent, the null quote holds them null and the sample holds what the analyst
    typed.
  - **An MTA or a cancellation.** The node reads one quote's details, for the full term, whatever that
    quote is: what is typed of its charges and the version it changes are Haute's to read (What each
    entry charges, below), and none of either reaches a node. What the transaction is does, in
    `transaction_details_input`: one row, holding the quote's identity, the six columns that say it and
    the project's own inputs, `quote` and the inception date's rates for a request that says nothing of it. Its `rating_date` is given a request that
    leaves it out, and one that gives another day than Haute works out is refused.
  - **No data file; the sample.** A Workbench Input reads no data file. Without a request, in editor
    runs and previews and in generated code's `run()`, it reads its sample as it reads a
    request, so the sample prices as the quote it stands for would when deployed: each port
    is the rows the sample gives its table, typed as declared, a many-row table the sample
    does not hold has no rows, and a one-row table it does not hold is its one row of nulls.
    While there is no sample (none, or nothing typed in it), every table is one row of
    nulls, the null quote, but for a many-row input table's key, which its row holds as it
    holds any row's (the index 1, or the first of the values giving the table its rows), so
    the pipeline previews before the workbench supplies values, and the output rows it
    gives on that row fit it.
    The sample is read whole, whatever a preview asks of it: every port and every column,
    then cut to what is asked. What the tables do not read (keys under no table, columns no
    table declares) is ignored, as a request's is. Downstream nodes run on
    those rows, so a calculation previews on the sample's values, and a node that cannot take
    a null, such as a rating lookup on a null key, reports it in its preview as it would for
    any null input. The editor builds nothing for a Workbench Input: its tables have no input
    snapshots, a node that reads one of them as its data, such as Explore, reads its rows
    with nothing to cache, build or clear, and the cache report shows its tables together as
    current and read directly. Where deploy reads a Quote Input's sample file, to learn the
    request's schema and to dry-run the pipeline on one row, it derives both from a Workbench
    Input's tables, never its sample: the schema holds each table under its name, an object of
    its columns for a one-row table and a list of them for a many-row one, with their declared
    types, and the dry run reads one quote with nothing filled in, the null quote's one row
    per table under the stand-in identity, the rows a preview runs on before the workbench
    supplies values, its answer held to them as any request's is (Each output row on its
    input row, below). A node that cannot take a
    null fails that dry run with its own error. The response's schema is the Workbench
    Output's tables', each under its name as a quote holds it, so nothing is priced to
    learn it, and the dry run is a check that the pipeline prices: deploy and `haute app
    build` run it, `haute app serve` and the Preview's test quotes do not, and the release
    is the same either way. Nothing deployed reads the sample, so the
    bundle leaves it out and carries the tables alone: the quote an analyst typed while
    building stays in the project. Deploy's test quotes are not held to the
    tables as a Quote Input's are to its columns: a quote may leave a table out, and the
    reader says what does not fit when it is scored; their expected outputs are compared
    into the response's tables, a number inside one held to the tolerance and a boolean to a
    boolean. A Databricks deployment's MLflow signature holds each table as a map of any
    values, or an array of them, a table allowed to be left out of a request, since a quote
    may carry columns the tables do not name, which the reader leaves unread and which
    MLflow's typed object would refuse; the table's columns are in the manifest's input
    schema, and the reader holds a served request to them as it holds the container's,
    reading the records MLflow passed rather than a frame inferred from them, which a
    column of mixed types the tables do not name would fail.
  - **One request input per pipeline.** A pipeline holds at most one Quote Input or Workbench
    Input, counting those inside its submodels. Saving or deploying a pipeline with two is
    refused with "Only one Quote Input or Workbench Input node is allowed per pipeline (found
    2).", deploy refusing before it prunes or builds anything, and `Pipeline.score` refuses to
    score one. While the pipeline has either, the palette greys out the request input it
    offers, titled "Only one Quote Input or Workbench Input allowed per pipeline", and dropping
    or pasting another is refused.
  - **The palette.** While the workbench is enabled, the palette shows the Workbench Input
    where the Quote Input was, and otherwise the Quote Input; never both. A Workbench Input
    dragged from it has the tables fetched as its ports at once, or none until the first
    fetch finishes. Enabling or disabling the workbench changes only what the palette
    offers: a pipeline keeps the request input it has, and a Quote Input becomes a Workbench
    Input, or back, only by deleting it and dragging in the other.
  - **Read from the form folder.** Wherever the pipeline runs from its source, a Workbench
    Input's tables and sample are those the form folder of its project defines, as
    `GET /api/workbench/tables` answers them, the tables checked as the pipeline takes them:
    in the editor's previews, runs and traces, each request reading the folder anew, so an
    edit made outside the view reaches the next one, the sample the view holds taking the
    saved sample's place once the form is read into the view (Live sample, below), and
    Preview's pricing giving the whole form the view holds instead (above); in the pipeline
    file's own `run()` and `score()`, from the
    project the file is in, `score()`, which gives the Workbench Input the frames it is
    given, still reading its config file and the form and refusing a connection to a table
    the form does not have; and in `haute deploy` and `haute app build`, which read the
    folder once and carry the tables in the bundle, the sample left out (No data file;
    the sample, below), so a deployed pipeline and a release run on the tables they were built
    with and never read a folder. A Workbench Input inside a submodel reads the same form.
    Its config holds neither, as it has no settings: `tables` or `sample` in it
    is refused (Failure model).
  - **Live sample.** The pipeline editor previews what the sheets hold, saved or not: a
    value typed into Preview reaches the Workbench Input's previews with no save. Once the
    form is read into the view, each of the editor's reads of the pipeline's data sends the
    sample the view holds, with the version it changes when it is an MTA or a
    cancellation, and the Workbench Input takes it in place of the saved sample,
    over the saved form: the schema, the sheets and their Shown when rules stay as saved,
    so a table or column added, renamed or removed in the view reaches the pipeline only
    with a save, and a value held under a name the saved schema does not have reads as
    nothing typed until then. The reads that send it are a node's preview and the request
    that prepares it, a trace, the Rating Step's levels, Banding's statistics, the data a
    node reads (its point, run, profile and clear), the cache report, Explore's pivots,
    members and relationships, and the Quote Response's assembly dry run, so each answers
    for the same quote; Preview's pricing sends the whole form instead (above), and a
    request sends one or the other, never both. Every other run that reads the sample reads
    the folder alone, the sample as saved: a data output written, a model trained, an
    optimiser run, a recovery document's preview, the Assistant's reads and `haute run`. Test
    quotes read no sample (each prices the request saved with it,
    `_workbench_test_quotes.check_test_quote`), nor do deploy and the app's build, whose
    checks price a quote of nulls (`deploy/_schema.py::_read_sample_row`). Nothing is
    written: the sample reaches the folder with the next save, as before. The pipeline editor stays mounted behind the workbench, so the sample changing
    there runs nothing; when the pipeline editor shows again, or at once when the sample
    changes while it shows, a sample unlike the one the editor's reads last took raises the
    node-data epoch: the preview on screen runs again in automatic calculation, and is
    marked out of date until Refresh in manual, and every other reader of node data asks
    again when it next shows. A sample changed and changed back raises nothing, and the
    graph's structural version never moves for it: the sample is no part of the pipeline,
    and no job reads it.
  - **Shown in the editor.** The editor fetches the tables, with the sample, when it finds
    the workbench enabled, each time it adopts a pipeline document (opening one, or reloading
    it after a branch switch or a change on disk), whenever the form folder changes on disk
    and after each save of the form; only the newest fetch counts. A Workbench Input's ports
    are the tables fetched, at the top level and inside a submodel alike. Nothing of them is
    in the node, so an edit of the graph, an undo and a redo never change them, and a fetch
    never changes a Quote Input.
  - **Connections follow port names.** A connection to a port the tables
    fetched still have stays, however the tables were reordered or replaced; one to a port
    that has gone is removed and reported, as removals are for any request input edit,
    once the tables are fetched, in the graph the editor shows while the document can
    change, as a change of its own outside the undo history, and again whenever an undo or a
    redo brings one back, since the tables are the form's and not the history's. A renamed
    table is a new port, and a table that loses its last input loses its port. A connection
    to a port the tables do not have, as one written into
    the pipeline file by hand can be, fails the run naming the port. A Quote Input's
    connections still follow a renamed table by position.
  - **Its panel** shows the tables fetched, read-only,
    under "Tables from the workbench", each by its port's name, with whatever the editor finds wrong with it as a port (not an
    identifier, a reserved word, a repeat), and a note on what previews run on: "Previews run on the
    workbench's sample values, read as a request is: a table with many rows and nothing
    typed has none." while the sample has values, and "Previews run on one row of nulls per
    table until the workbench supplies values." while it has none. Saving the pipeline
    refuses a connection from a table named like another node, which the saved file could
    not be read back with. The Quote Input's panel is its table editor, whatever the
    project enables.
  - **The assistant** reads a Workbench Input and connects nodes to its tables, or removes
    such connections, as it does a Quote Input's, but cannot add, change, rename or delete one,
    nor edit its steps: its node card says the tables are the workbench's and the analyst adds
    the node from the palette.
- **The Workbench Output.** A pipeline fills the output tables through the Workbench Output:
  `workbenchOutput` in the pipeline document, declared in the pipeline file with
  `@pipeline.workbench_output(config=...)` (a submodel's file uses `@submodel.workbench_output`)
  and configured in `config/workbench_output/<function>.json`, which holds none of its
  tables: they are the form's output tables' outputs, read from the form folder as a
  Workbench Input's tables are. In the editor it is "Workbench Output", badged "WORKBENCH OUT", in the
  exit group with the Quote Response's colour and shape and an icon of its own.
  - **A port per table.** A Workbench Output has one input port per output table,
    `<table>_output`, in the tables' order, and nothing downstream. A connection lands on
    one table's port: its `targetHandle` is the port's name, and the pipeline file says
    `pipeline.connect("<node>", "<workbench output>", target_port="<table>_output")`. A
    table takes one connection, and a node fills one table: its frame reaches the Workbench
    Output under the node's own name, as it reaches any node, so a second connection from
    the same node is refused, saying which table that node already fills. A node named as
    the port it fills (`ce_equipment_output`) never shares its name with an input side's
    port, which a connection from that port would need.
  - **Filled by name.** Each table column is filled from the column of exactly its name, case
    included, in the frame connected to its table's port; nothing else of the frame is taken
    and no column is filled from another of a different name. The index of a many-row
    table with inputs is filled so too, from the frame's column of its name, which the frame
    carries through from the input side, as is a typed or valued index of outputs alone,
    which the pipeline fills. A column the frame lacks, one
    whose type does not fit its declared type (below) and every column of a table nothing is
    connected to are filled with nulls, and the panel flags each, so the pipeline runs while
    it is being built: a one-row table nothing is connected to holds one row of nulls and a
    many-row one no rows. None of them stops a run, nor a release: `haute app build` builds
    one, and the app answers that field null and every other priced (decided 22 November
    2026: a renamed or retyped column upstream blanks its own field, not the quote); an index
    filled with nulls fails pricing a quote instead (Each output row on its input row,
    below). A table leading with the quote's
    reference and option holds the quote's on every row whatever its frame holds, read from
    the `quote_details` of the Workbench Input the node reads from: in the editor, `haute run`
    and a trace the sample's, under the stand-in identity, `12345` and 1, and where it is
    given a request the request's; null when the node reads from no Workbench Input. The
    panel never flags them, and a pipeline need not carry them through.
  - **Its tables are its result.** When the node runs, its result is its tables, one frame per
    table with a column, under its port's name, each holding the table's columns in the tables' order with
    their declared types, and nothing else of the frames it was given. A column fits its
    declared type when it is of that type or null throughout, when it is any integer for an
    Integer column or any number for a Decimal one, and when it is categorical for a Text one.
    A one-row table holds exactly one row; a many-row table holds any number, in the order
    its frame delivers them, so a step upstream that leaves row order to Polars can list
    them differently from one run to the next. Clicking the node
    previews its tables as dataframes, one at a time, chosen from the preview's table picker
    when there are several, the first table first. Clicking a value in them traces it from
    the node connected to its table: the same row of that node's frame, and its column of the
    value's column's name. A value filled with nulls, its column missing from the frame or of
    a type that does not fit, its table not connected, or the quote's reference and option,
    which the quote gives, has no value to trace, and tracing it says so.
  - **The response.** The tables are what a priced quote's outputs are filled with. Where
    the pipeline answers a request, its tables become the response for one quote: a list of one
    object holding each one-row table as an object under its schema table's name, not its
    port's, and each many-row table as a
    list of objects under that name, each column under its name, as a quote holds its tables.
    The response is the tables as they are, every row and every column, save that every row
    of a table leading with the quote's reference and option takes the quote's, read from
    the run's `quote_details` frame where the response is built (the request's in deployed
    scoring, the source's in `Pipeline.run`, the frame given to `Pipeline.score`, null
    without one), by the one rule the node's tables follow, so every way of running the
    pipeline answers one quote under one identity; where it is rendered as JSON a
    null value or an empty list is left out, as a Quote Response's are.
  - **Each output row on its input row.** A many-row table with inputs and outputs is one
    table, so each row pricing gives it belongs to one of the quote's rows of it: the row
    of the request holding its index's value, numbered as the grid numbers the row, typed
    by the underwriter, or the value giving the row. Where the response is built for a
    request (deployed scoring, `Pipeline.run` and `Pipeline.score`, and so the app's
    pricing, its save and the test quotes), and where Preview lines the answer up with the
    sample, every row of such a table's answer must hold an index value, no two the same,
    each held by a row of the request's table; otherwise the pricing fails, naming the table
    and the values: "ce_equipment_output does not fit ce_equipment's rows: 2 rows have no
    item_number; item_number 3 is given twice; item_number 7 is on no row priced." Values
    compare as the index's type holds them, the answer's cast to it as every column is. A
    request can hold no row for a value its table's index allows, as an MTA's holds none for one
    allowed since its policy was bound (*An MTA is its policy and what is typed on it*, below), so a pipeline
    answers the rows it is given, not every value allowed. A row of the request the answer gives no row has
    its outputs empty, as a row typed after the price is, and an answer row holding no
    output value (each null, or a number that is not finite, which the store keeps empty)
    is no row: the response and Preview leave it out, since the store keeps outputs on
    the input row and cannot tell the two apart. A request's own rows of such a table must
    each hold their index's value, no two the same, which the sheets always give a request
    they price (a typed index's blank or repeated value stops a quote's pricing before it is
    sent): a request built otherwise, or frames given to `Pipeline.score` so, are refused
    before anything is priced, naming the table, the index and the rows. A one-row table's
    one row of outputs is its one row. A table of outputs alone takes the rows pricing
    gives as they come: a numbered index numbered 1, 2, 3 in that order whatever the frame
    holds under its name, so the pipeline never fills it; a typed one's values the
    pipeline's, every row holding one, no two the same, a Text one's at most 255
    characters, as the store keys the rows by them; and one of values the pipeline's too,
    each one of the index's values, no two the same, a value not answered being no row. A
    row breaking those fails the pricing as a misfit does, naming the table and the values:
    "product_premium_output does not fit product_premium's rows: product "Fire" is given
    twice; product "Hail" is none of its values.", a value too long saying "product "…" is
    longer than 255 characters", the value cut to forty. A node preview of the Workbench Output in the
    pipeline editor checks nothing of this but numbers a numbered index the same, so the
    pipeline previews while it is being built.
  - **A response node.** A Workbench Output is the pipeline's response as a Quote Response is:
    `Pipeline.run` and `Pipeline.score` return its response, deploy prunes the pipeline to it
    and takes the response's schema from it, and a deployed pipeline answers `/quote` with its
    response. Haute calls the two the response nodes. A pipeline holds at most one, counting
    those inside its submodels: saving or deploying a pipeline with two is refused with "Only
    one Quote Response or Workbench Output node is allowed per pipeline (found 2).",
    `Pipeline.run` and `Pipeline.score` refuse to run such a pipeline, and while it has either,
    the palette greys out the response node it offers, titled "Only one Quote Response or
    Workbench Output allowed per pipeline", and dropping or pasting another is refused.
  - **One quote per request.** A request read through a request input gives each one-row table
    one row per quote, and its many-row tables' rows say nothing of their quote, so a
    Workbench Output answers one quote: a deployed pipeline refuses a request of several
    quotes at its Workbench Input first ("A Workbench Input reads one quote per request, and
    this request holds 2."); a frame that reaches a one-row table with other than one row,
    as `Pipeline.score` with split frames or a Quote Input upstream can bring, fails it on
    that table, and a pipeline whose Workbench Output has only many-row tables puts every
    row of every quote under one.
  - **The palette.** While the workbench is enabled, the palette shows the Workbench Output
    where the Quote Response was, and otherwise the Quote Response; never both. A Workbench
    Output dragged from it has the response tables fetched as its ports at once, or none
    until the first fetch finishes. Enabling or disabling the workbench changes only what
    the palette offers: a pipeline keeps the response node it has.
  - **Shown in the editor.** The fetch that gives each Workbench Input its ports gives each
    Workbench Output its tables, at the same moments and in the same way: its ports are the
    response tables fetched, at the top level and inside a submodel alike, nothing of them
    is in the node, and a fetch never changes a Quote Response.
  - **Connections follow port names.** A connection to a port the tables
    fetched still have stays, wherever the table has moved; one to a port that has
    gone is removed and reported, as for a Workbench Input. A renamed table is a new port,
    and a table that loses its last output loses its port.
  - **Its panel** shows each table: its port's name, whether it has one row per quote or many, the
    node connected to it or "Not connected", and whatever the editor finds wrong with its name
    as a port; then each of its columns, its name and type in a box of its own, a table
    with inputs' index first. The box's
    border is red while the column is missing (the connected frame has no column of its name,
    or nothing is connected to the table) and orange while the frame's column is of a type
    that does not fit, judged by the columns and types the frame's last preview recorded; a
    connected frame not previewed yet is judged by neither. The panel changes nothing: the
    tables themselves are read-only, under the Workbench Input panel's title.
  - **The assistant** reads a Workbench Output and connects nodes to its tables, or removes
    such connections, but cannot add, change, rename or delete one: its node card says the
    tables are the workbench's and the analyst adds the node from the palette.
- **The quote store.** The quotes the underwriter app keeps are rows of the form's own tables
  in a database, saved and read with plain SQL: the database of the environment the app runs
  in, `dev` for `haute app serve`, whose tables the people who own it make and change. Each
  table of the form's schema is a table of the same name: `quote_details` and every other,
  its columns the schema's under their names and in their types, its inputs and then its
  outputs, side by side in one row, so a table of both holds each item and its price
  together; an
  Integer a 64-bit integer, a Decimal a double, Text unbounded text, True/false a boolean and
  a Date a date. Every column of the project's own is nullable, so a draft saves with any of
  them empty; Required is checked as a quote is marked final, never by the database. Every
  row holds the quote's identity, its reference under the form's name for it
  (`quote_reference` until renamed) and `quote_option`, with which every
  table but `quote_details` leads, and a row of a many-row table holds its index (the
  schema, above) under the index's name: numbered, in a table with inputs its input row's
  place on its sheet, blank rows counted, so a grid opens as it was saved, and in a table of
  outputs alone its place in the pricing's answer; typed, the underwriter's value; of values,
  its row's value. The identity, with the index in a many-row table, is each table's primary
  key, a Text index held to the character and UTF-16 limits above
  (Text elsewhere is unbounded, which SQL Server keys no row by), and each table's
  identity refers to its quote's `quote_details` row. A one-row table holds one row for each
  quote, null where nothing was typed. A table with inputs holds a row for each row the
  quote holds of it, its outputs those of its answer's row of the same index value, empty
  while the quote is unpriced or the answer gave that row none. A report reads an item and its price
  from one table, and joins the tables on the identity, saying which quotes it means, as each
  MTA holds the whole policy again; here the premium written with each broker, in a form that
  renames nothing:

  ```sql
  SELECT d.broker, SUM(t.premium_charged) AS written_premium
  FROM quote_details AS d
  JOIN transaction_details AS t ON t.quote_reference = d.quote_reference
                               AND t.quote_option = d.quote_option
  WHERE d.stage IN ('bound', 'actioned')
  GROUP BY d.broker;
  ```

  `haute_activity` holds the reference under the form's name too, its reference to its
  quote and its index with it; the store's own columns keep their names, `source_reference`
  and `source_option` among them, which name the quote this one was made from. The
  reference's SQL type and its exact comparison go with the column, whatever it is named.

  Beside them the app keeps `haute_activity`; a database holds no record of its tables'
  shape, so Haute keeps nothing there of what made them. `haute_activity` grows by a row for
  each thing done to a quote (made, saved, assigned, archived, restored, marked final,
  reopened, bound, actioned, undone, declined, not taken up, amended, noted, exported), holding who did it and when, the quote's
  version after it (for an export the version exported, and for a note none), its operation
  key, and the reason, note, assignee or pricing release it carried, and in `changes` what an
  amendment changed (Amend, below) or what a quote undone, or given a new price by one, held
  (Undo, below), JSON text;
  nothing changes or removes a row. Haute writes no other table. `quote_details` also holds the store's own
  columns, which the schema editor does not list and no request or frame
  holds: `quote_version`, which every write but a note moves on; `saved_at` and `saved_by`,
  when the newest save was made, in UTC, and by whom; `priced_release`, the release whose
  pricing the outputs hold, null while the quote is unpriced; `source_reference`,
  `source_option` and `source_relation`, the quote this one was made from and how (a
  duplicate, a renewal, an alternative, an MTA or a cancellation); `term`, which of its
  reference's terms it is of, from 1 (Terms, below), null on a quote written before the column
  and then read as 1; `content_version`, the
  quote's version when what it holds last changed, by its creation, a save or an amendment
  and by nothing else, and `source_version`, the `content_version` of the quote this one was made from as
  it was made, each null on a quote written before the column and then read as 0, which no
  write gives, so two of them compare as the versions they are with nothing filled in; the
  note as it stands, `handover_note` with `note_by` and `note_at`, so a quote's note is read
  whole; and `change_date` and `change_from_inception`, an MTA's or a cancellation's
  `effective_date` and `cancelled_from_inception` as `transaction_details` holds them, written
  with them by every write that does and null on any other entry, so what lists quotes reads
  `quote_details` alone. No other table holds a column
  of the store's own: a many-row table's rows are numbered by its index, the form's column.

  The details the app changes over a quote's life, `stage`, `assignee`, `archived`,
  `modified_date`, `modified_by` and `haute_version`, are columns of `quote_details` that no
  request holds, so changing them never leaves a stored price its stored inputs no longer
  give, and so is `validation_passed`, which is read from the price and never an input to
  it: whether the quote as last saved passes every check marking it final, or actioning it,
  makes, set by the store as it writes the quote's rows (a new quote's, each save's and those of an
  amendment that gives the quote a new price), from
  those rows read back as marking final reads them, so a quote that can be marked final or
  actioned says true and one that cannot for a check says false; nothing else changes it, an
  amendment that keeps the price neither, whose entry passed when that was agreed, so a quote saved
  before the column was added holds none until its next save, and one final since before
  then, which takes no save, holds none unless whoever adds the column sets it in SQL
  (true for each final quote, which passed the checks to become one). Preview and the app
  act alike on a sheet: the cells of the columns the app sets, and of `quote_name`, take
  no typing in either, rows set whole, as an Import sets them, changing none of them, Preview showing the identity its sample is priced under (`12345`
  and 1) whatever the sample holds, its transaction type, and the rest as the sample holds them. The
  `validation_passed` cell shows what the checks come to on the
  values the sheets hold and the price they were last given, as Validation says it,
  whatever the sample or the quote holds for it: unticked until priced where a
  validation is the pipeline's to fill; the quote's reference, `quote_option`, `created_date`, `created_by` and the details the
  underwriter types do. Every column of `quote_details` is stored, and each that reaches the
  pipeline is priced, whatever the sheets hide; any other cell the quote leaves out is saved
  blank, so the input tables hold what the quote was priced on.
  Read back, such a cell of a one-row table, null in the store, holds its column's default
  (`cells`), as a new quote starts it, where the defaults change nothing that shows: they
  are filled together when together they change nothing, else one at a time in the
  schema's order, each that would change it left empty. A stored value, false included, is
  read as stored.

  A save is priced first, then written in one transaction: the quote's `quote_details` row
  updated where its `quote_version` is the one the page opened or saved it at and the quote
  is a draft, or an MTA or a cancellation at quote and in date, not archived, the version
  moved on, its `content_version` with it, when and by whom it was saved, the release
  that priced it and the administration set; then, in each other table, the quote's rows
  deleted and its new rows inserted: a table with inputs a row for each of the quote's
  rows, its outputs filled from the pricing's row of its index's value (Each output row on
  its input row, above), a table of outputs alone its rows from the pricing, each value that is
  not finite empty, and no output when the quote is saved unpriced; what a new quote charges,
  worked out by the server from what it is priced at and never read from the page, none of it
  when it is saved unpriced, and counting once every amount is known; then its activity row. Rows
  are written from typed values, never from the copies made for JSON, so an integer past
  2^53 is kept exactly, and the clock is read once, before the pricing, so the priced
  request and the rows hold one instant. A save is refused, with nothing written, when a
  value is not of its column's type, naming each table, row (as the sheet numbers it) and
  column, and when a typed index is blank on a row holding anything else, holds one value
  on two rows or, a Text one, a value beyond either Text index limit, naming each table, row
  and value, the index keying the stored rows, before
  anything is priced; otherwise only when the quote has moved on since the
  page read it, naming who moved it, what they did and when, when it is final, bound, actioned,
  archived or out of date, for one who may only read quotes, and when nothing is typed. Nothing else a quote's cells
  or outputs hold refuses a save: a required input or output left empty, a value outside its
  range or allowed values, and a non-finite output all save. A quote's name (`quote_name`)
  is at most 200 characters, a longer one refused naming the limit.

  A quote is `draft`, `final` or `bound`, or, once it will not be bound, `declined` or
  `not_taken_up`, the two *closed* stages; and an MTA or a cancellation of one is `quote` or
  `actioned`. What is done to an entry, and made from it, goes by its stage, the current
  version being the bound or actioned entry the policy now stands at (below):

  | Action | Draft | Final | Bound | Declined | Not taken up | Quote | Actioned |
  |---|---|---|---|---|---|---|---|
  | Save | Yes | No | No | No | No | Yes | No |
  | Mark final | Yes | No | No | No | No | No | No |
  | Mark declined | Yes | Yes | No | No | No | No | No |
  | Mark not taken up | No | Yes | No | No | No | No | No |
  | Reopen | No | Yes | No | Yes | Yes | No | No |
  | Bind | No | Yes | No | No | No | No | No |
  | Action | No | No | No | No | No | Yes | No |
  | Undo | No | No | Current | No | No | No | Current |
  | Amend | No | Yes | Current, for the project's days | No | No | No | No |
  | MTA, Cancel policy | No | No | Current | No | No | No | Current MTA |
  | Create alternative | Yes | Yes | No | Yes | Yes | MTA only | No |
  | Duplicate | Yes | Yes | Yes | Yes | Yes | MTA only | MTA only |
  | Renew | Yes | Yes | Current | Yes | Yes | No | Current |
  | Export | No | Yes | Yes | No | Yes | Once it could be actioned | Yes |
  | Archive | Yes | Yes | No | Yes | Yes | Yes | No |
  | Assign, handover note | Yes | Yes | Yes | Yes | Yes | Yes | Yes |

  Mark final makes a draft final once it is priced on the
  running release and passes every check of its form (`quote_checks`), and is refused
  naming each it fails. The checks are one for each rule a column holds, in the schema's
  order: Required, on an input or an output, that it holds a value, as every amount the
  pipeline fills in Transaction details is on the entries it is charged on; a range, that a value
  held is within it; allowed values, that a value held is one of them, compared as the
  column's type reads them; and a validation, that it holds true, false and null both
  failing, so a validation the pipeline leaves unfilled stops the quote. A check holds
  when, in a one-row table, the table's one row passes it, and in a many-row table, every
  row does, a table without rows passing, a failing check naming its rows by their index;
  text of spaces alone is empty, zero and false are values and null is not (an
  unticked box in a filled row is false; a True/false output left unfilled is null). An MTA
  holds what its policy does of what nobody typed on it (*An MTA is its policy and what is typed on
  it*, below), which is checked as its sheets show it: a box the policy holds nothing in as unticked;
  a value allowed since it was bound as a row left blank, so a field Required in it fails; and a row
  of a Numbered table on which nothing typed shows any more as no row, so it is asked for nothing.
  What is priced is checked on the rows the entry holds, whatever its sheets show. One of the policy
  it changes was priced, so a validation the pipeline does not pass on it stops the entry, and names
  it, whether the pipeline failed it, left it empty or gave the row nothing at all. The blank row of
  a value allowed since is no row of the entry until something is typed in it, so nothing priced is
  asked of it: an MTA of an older policy is not stopped by a value the list has gained. A row kept
  for a value the list has lost since has none on the sheets, so nothing typed on it is asked about,
  but what was priced of it is, until the quote is priced and saved again without it. The page is
  told which rows those are beside every price and saved quote. An
  empty value passes a range and allowed values, which are Required's to ask for. A
  range is a number column's rule, and the schema view takes one away when a column
  stops being a number, but a form written by hand can give one to a Text or a Date
  column: there text is read as the number it is, as the view reads a typed cell, and a
  value that is no number, a date or text that reads as none, is within no range, so the
  check fails and nothing is refused for it, a save and an Export alike. An
  input the sheets hide for the quote's values (`visibility`) is one nobody can reach on
  them, so its checks are not made: a required field hidden stops nothing. An
  output's are always made, whatever the sheets place or show, as the pipeline fills it
  either way, but on a cancellation, which no pipeline fills. An MTA and a cancellation have checks of their own, made whatever the sheets
  hide: that `effective_date` holds a value, and a cancellation's `cancellation_reason` one
  too; and the period, that the `effective_date` held is a day the policy covers, whatever was made
  before it (An MTA dated before another, below). The rules of an input the entry takes from its
  source, which nobody can put right on it, are not checked. An amendment has no date.
  A final quote takes no save. Amend changes it, its price too, and it stays final;
  Reopen takes it back to draft, giving a reason, and its next
  save overwrites what was offered. Assigning works in every stage, and archiving in draft,
  final, the closed stages and quote, and each changes the quote's details alone, its values and
  prices kept; an archived quote takes no change but being restored. Each change is one
  compare-and-swap on the quote's row over
  the version it names, refused with nothing written when the quote has moved on, its
  activity row written in the same transaction. A note moves no version, so it never
  conflicts with another write, and is refused on an archived quote. The last written is the
  quote's, each before it kept by its activity row; the same words sent again by the person whose
  they are, as after an answer that never came, write nothing.

  Bind makes a final quote `bound`: the policy as it was sold. It changes the stage and
  nothing the quote holds, pricing nothing and making no check again, whichever release is
  running, as the price and wording bound are the ones offered. It needs the quote's
  inception and expiry dates, the first no later than the last day covered, and amounts that count, which
  one marked final by a Haute without them has not, and is refused without them, saying to
  reopen the quote. A bound quote takes no save, is not taken back to draft and is not archived. It
  is still assigned, noted, exported, duplicated and renewed, and says who marked it final
  as well as who bound it, and when. A term has one bound quote: once an option is
  bound, no other option of the term is bound or renewed, and no alternative is made
  of any of them, each refused naming the one bound. A draft beside it still saves and is
  marked final, and any option can be duplicated.

  *Closed.* A quote that will not be bound says how it ended, each option on its own and with a
  reason: declined, the insurer will not offer the risk, from draft or final; or not taken up,
  the insured did not take what was offered, from final alone, as a draft was never offered. It
  keeps its values, its prices, the release that priced it and what `validation_passed` said, and
  closing it prices nothing and makes no check, so a draft is declined with fields empty,
  unpriced or priced on an earlier release. It holds until Reopen takes it back to draft, giving a
  reason, to be marked final again by Mark final's own rules before it is bound: as it stands
  while its price is of the running release and passes its checks, else saved first. It can be
  closed beside a bound option, and what that option rules out for the rest of its term it rules
  out for a closed one. It is work in progress for nobody, and rests on what it was renewed from
  as any other entry does until it is archived; archived, it keeps its stage and is restored to
  it. One not taken up is exported, as it holds what was offered, and still says who marked it
  final; one declined may never have been final, and is not. The reason is kept in the history,
  and the quote says who closed it, when and why (`closed_by`, `closed_at`, `closed_reason`).
  Refused, with nothing written, are: no reason; a draft marked not taken up ("Mark ABC-1/2 final
  before marking it not taken up."); a bound quote and an actioned change, saying to undo that
  first; a change at quote ("ABC-1/2 is an MTA: archive it instead."); and one closed already,
  saying, as a save, a Mark final, a Bind and an Amend of a closed quote do, to reopen it
  ("ABC-1/2 is declined: reopen it, giving a reason, to change it.").

  *Terms.* A policy renewed can keep its reference, so what is under a reference is in
  terms, its periods in order, each with options, one of them bound, and a current version
  of its own. A new quote, a duplicate and a renewal under a reference of its own are in
  term 1; an alternative, an MTA and a cancellation are in their source's term; and a
  renewal that continues its source's reference is in the term after its source's, a draft,
  another option of it where it has others, and refused, naming it, where it has one bound,
  which is the one to renew. The terms before it are left as they are, and an earlier term
  still takes MTAs once the next is bound. A term that Renew made, continuing the reference or
  taking one of its own, is a renewal: the app keeps `is_renewal` ticked on every entry of it, its
  alternatives, MTAs and cancellations among them, whatever a page sends, and it takes no typing
  there. On any other quote, a duplicate of a renewal included, it is the underwriter's to say.
  Terms are bound in order: an option of a later
  one can be drafted and marked final, but is not bound until the term before it has a bound
  option, nor when its inception is before the first day that term does not cover: the date of its
  actioned cancellation, else the day after its last day of cover, which is its expiry date itself
  where cover ends as that day starts. So no day is covered, or charged for, by two terms.

  The policy page and open quote show the actions available to the underwriter and explain
  refusals. The server checks again at the time of the write. The project's amendment
  period runs from binding on the server clock. A change during pricing must never replace
  a newer version, and a repeated save with the same key must never charge twice.

  An MTA and a cancellation each change a policy, and each is an entry of its own under the
  policy's reference, its next option, charged against the version of the policy it was made
  from (What each entry charges, below). A term's *current version* is its entry, bound or
  actioned,
  that no other bound or actioned entry was made from: the bound quote, then each change
  actioned in turn. As each is made from the one before it, it is always the highest option
  of the term's. It alone is changed, renewed or undone, and once it is a cancellation the
  term takes no other change.

  One is made at `quote`, unpriced, holding what the underwriter keyed of the entry itself and
  everything else as the store holds it of its version, whatever the page sends, and its creation
  names the `content_version` of the version its window was filled from. It is refused when that
  version is no longer the current one; when its `content_version` is another by then, to be
  opened again, as the underwriter was looking at other contents, or when an entry or charge
  check fails. An MTA also requires every preset row of the policy to fit the sheets. Name
  any missing row and refuse creating, pricing, saving or making an alternative of that MTA. The version is its
  source, with the relation `mta` or `cancellation`, from which its `transaction_type` is
  set, so the two never differ. A version takes any number of them at quote. Create
  alternative of an MTA makes another MTA of the same version, holding what the first holds:
  its source and `source_version` are the first's, so it names no `content_version` and is
  refused only while the first is out of date. A duplicate of an MTA is a new quote under
  a reference of its own, holding nothing that says what a change is.

  *What it takes from its version.* An MTA's `inception_date`, `expiry_date` and `quote_name`
  are its version's, and so is every input of a cancellation but its own of `transaction_details`,
  a row's kept values among them. When a preset value disappears, cancellation keeps the
  stored input rows, including that value, even for a draft made under the earlier release.
  The same source governs the refund, export, Preview, test quotes and impact. Refuse a
  stale source or a write that cannot preserve those rows. The server writes them over whatever a page sends, as
  it does the details it sets, as the entry is made and at every save. What a cancellation
  holds does not depend on what its sheets show: wherever it is priced, charged, kept, written
  by an Export or read by a node in Preview, it is its version, with its own of
  `transaction_details`. An input they hide on the cancellation alone,
  as a condition on `transaction_type` can, or a row left showing nothing by a column taken off
  the form, is as the version holds it. One
  the version holds nothing in holds nothing: no default is filled in, a value its table's
  index allows since gives it no row, and a tick box is
  unticked only where the version's is, which the cells of a change say with `false`, an MTA's
  too, where a quote's leave an unticked box out. An MTA is typed, so it leaves out what its
  sheets hide for what is typed on it, such as the limit of a cover unticked on it, as
  any quote does. What they hide only for what the MTA is it holds (Shown when, above): left out,
  that would be charged for as if it had been taken off the policy. A field typed in while it
  showed, at one of the MTA's rates say, and hidden at the other stays priced and is listed among
  what the MTA changed, as nothing typed of the policy says it no longer applies.

  *An MTA is its policy and what is typed on it.* The sheets of an MTA don't show all its policy
  holds. A box the policy holds nothing in, as its sheets hid it or the form has gained it since,
  looks like an unticked one. A value a table's index allows since has a blank row. A field, a box
  or a row can be on the policy and not on the sheets at all, hidden by a condition added since or
  left showing nothing by a column taken off the form. So what an MTA holds is never read off its
  sheets alone. Wherever it is priced, compared, kept, changed again, written by an Export or read
  by a node in Preview, it is what the version it changes holds, but for what is typed on it:

  - A cell is typed once it says something else than the policy's own sheets would, and the MTA
    holds what it says. An empty box ticked is charged from what the policy was sold at; ticked and
    unticked again, it is as one never touched.
  - What is typed acts on the rest as on any quote. What it hides, as the limit of a cover
    unticked, is left out. A box it brings into view, as by ticking the cover that shows it, is
    unticked, and so is each box of a row the MTA adds, or of a one-row table the policy holds
    nothing in, once something is typed there.
  - Everything else is as the policy holds it, whatever the form shows, hides or has lost since.
  - Text with nothing in it, or spaces alone, says nothing, by one rule for the sheets, the store and
    each version of the policy. No sheet sends any, but a pipeline can write it in an output, and a
    release can make that output an input. Taken for something on the policy and for nothing on the
    sheets, it would be charged for as taken off.
  - A row left blank for a value the policy has no row of is no row of the MTA. Once anything is
    typed in it, a box ticked among them, it is a row the MTA adds.
  - A line of the sheets is the row of the policy its index names. In a Numbered table, where
    deleting a row moves those below it, lines and rows are matched by what they hold, as What
    changed matches rows, both as the MTA's sheets leave them: so a line is the same row once the
    MTA is saved and opened again, when it no longer holds what those hide. A line that shares
    nothing with any row is one the MTA puts on, and a row no line is matched with one it takes
    off. There too, a row on which nothing typed shows any more, where something did, is no row, as
    on a quote: a line put on in its place is a new one, and so is that line once something else is
    typed on it, unless it still holds something hidden.
  - A row a release leaves nothing of is on neither side of what the MTA charges. A Numbered table's
    row is told from a blank line by what is typed in it. Where all of that was its index, before that
    was numbered, or a field made an output or taken off the form since, the sheets show a blank line,
    which nothing prices, whatever text that says nothing the pipeline left on it. That is the
    release's doing and no part of the change, so the MTA is made and charged as one of a policy sold
    with that line left blank, and says nothing of it (decided 2026-12-29). The quote that holds the row names it as it opens, but for one that held only a field
    since taken off the form, which a save keeps for the value the store still has. A row left with
    only an unticked box is a blank line of a quote's sheets too, which say nothing of the box, so the
    quote names it, and a save or a renewal leaves it out; an MTA's sheets say of each box that it is
    unticked, so there it is a row still, on both sides.

  So an MTA with nothing typed on it charges nothing, one saved as it opens is as it was, and the
  same MTAs come to one total in whatever order they are made, but where one types on what another
  types on, hides what another types on or shows, or leaves nothing of a row another types on or
  shows a box of. Where both put a row in the same place of a Numbered table, which is above is what
  the MTA made second says, as it is typed with the other in view. Where one put a row in and another
  took one off there, nothing says which was above, and the premium is the same either way or is typed
  (Following a row).
  The policy is read by its lines too: a row stored under another key than its number on the sheet,
  as one saved before its index was numbered is, is given to the pipeline under that number, as the
  row of the MTA is. Both are read so as the MTA is made of its sheets, and so is every version of
  the term where it is dated before another, and all are priced as its request
  then holds them: a row numbered on one side alone would be charged for as a change. A request kept
  from before the table was numbered, as a test quote is, holds its rows by the keys they had, and is
  priced by those on every day of its term. The request the sheets themselves send, which holds the
  box as unticked and the blank row, is what a price answers with, whose rows are the sheets' own, so
  each output lines up with its row.
  Preview's answers with what it priced beside it, which its Export writes and which a further
  change of the sample is made from, and with that in the cells such a change opens with, so the page
  puts them on the sheets and works out none.

  *Out of date.* An entry at quote is out of date once the version it was made from is no
  longer the current one, or that version's `content_version` is no longer its
  `source_version`: what it holds would undo the other change. It is worked out each time the
  entry is read, no column holding it, and the entry is answered with what happened
  (`out_of_date`), so the page opens it read only and asks for no price. While it is, it is
  not priced, saved, actioned, exported or given an alternative, each refused saying so
  (`quote_out_of_date`); it is still assigned, noted, archived and, an MTA, duplicated, and the
  underwriter makes the change again from the current version. An Undo of the other change
  puts it back in date.

  Action makes an entry at quote `actioned`, the current version from then, as it was last
  saved and priced: nothing it holds changes and nothing is priced again. It needs every
  check passed, as marking final does, that the entry is not out of date and, of an MTA, a price
  of the running release: a cancellation is priced by none. An actioned entry takes no save or archiving, and says who
  actioned it, and when.

  Undo corrects a mistaken Bind or Action: the current version goes back from bound to final,
  or from actioned to quote, holding what it held, giving a reason, and can then be reopened or
  saved. A save writes over what was sold, and nothing else of it would be left, so the Undo's
  activity row keeps in `changes`, as JSON text under `held`, every row the entry held, by table,
  as it stood: every column the database holds and every table of it that keeps quotes, one the
  form has dropped since among them, as a dropped output's value stays only until the next save,
  and a dropped table's until a release whose form still has it saves the entry. So an Undo, and
  an amendment that gives the quote a new price, is refused, with nothing written, while the app's
  sign-in may not read a dropped table, naming it and what to ask for: what the quote holds there
  would be kept nowhere. SQL Server shows a sign-in no table it may do nothing to, so there each is
  refused too while the sign-in may not be shown every table of the store's SQL schema, which it
  is asked for as the app opens (the app's check, below). While it is bound or actioned nothing changes it but an
  amendment, which keeps each detail it changed and, where it gave the quote a new price, every
  row it held as an Undo does, so from the two what was agreed on any day can be told, its prices too. The page shows none of
  it: it is for whoever reads the database. It is refused, naming the entry, while one not archived rests on it: an MTA or a
  cancellation made from it, any entry of the next term, or any entry of a reference that a
  renewal of it took, so an alternative of that renewal counts though the renewal
  itself is archived, and a quote that has taken the reference since does not. Of one that is
  bound or actioned it says to undo it and then archive it, as
  it takes no archiving until it is undone. Duplicates rest on nothing. Nothing not archived comes to rest on an
  entry undone, either: an MTA or a
  cancellation is not restored while the version it was made from is neither bound nor
  actioned, and no option of a term renewed from an entry at quote, nor any later term under a
  reference taken by such a renewal, is made, bound, restored or
  renewed, as that entry could not be renewed. An
  option beside it, renewed from an earlier version, is another matter: one MTA undone does
  not stop a policy being renewed. A final option can be renewed too, so a
  renewal restored, or made, after the Undo of a Bind is one of a final quote.

  Amend puts right a quote already final or bound: an address, a limit typed wrong, a vessel left
  off, and the premium with them (decided 2026-12-26). It has
  no effective date (decided 2026-12-24): it corrects what the entry has said since its own, and a
  change of the policy from a day is an MTA. Two entries take one (decided 2026-12-26). A final
  quote does, beside a bound option too, as it takes a Reopen. So does a bound quote its term
  still stands at, for the days the form's `amend_days` gives, 30 unless the project sets another
  number: any later change of the policy is an MTA, which can be made before then too. The days are
  each 24 hours by the store's clock, so no time zone
  comes into it and 0 is no time at all, from the moment the quote was last bound, whatever
  amended it since. They are counted as the quote is opened to amend, as the amendment is worked
  out and as it is written, and a quote whose history does not say when it was bound, as SQL can
  leave one, takes none. An MTA actioned takes none either: another MTA changes it, or its Undo.
  The entry keeps its stage, so a final quote stays final, and who saved it and when. It is given a
  new price, which can come to the premium it has, or keeps the one it has, below. Its version
  and its `content_version` move on, so an MTA or a cancellation at quote made of it is out of date,
  which the app says before the amendment is made, naming them.

  *What it changes* is worked out once, by the server, from what the sheets send and the rows
  stored, and that one list is what is checked, priced, written and kept in the history:

  - An entry opened to amend is read again, each row of a many-row table carrying its stored
    index as text in a field of its own, `$row`, which no sheet shows and no pricing reads and
    which stays with its row as `$kept` does. The row that carries it is that stored row,
    wherever it is on the sheet and whatever its index now is. A row that carries none is a
    row added, unless a typed index, or one of values, gives it the value of a stored row that
    no row carries. A stored row that opened on the sheets and is on none of them is a row taken
    off, as is one left with nothing in it. A `$row` that names no stored row of the table, or
    is on two, is refused.
  - A cell is changed when its text is not what the stored value reads as, and the value it
    types to is not the one stored. So a number typed again with its separators changes
    nothing, and nor does a stored value the form reads otherwise than it is held.
  - A cell the quote leaves out, for the values as amended, is no change of theirs. An entry given a new
    price is written whole, which clears it as a save would, and the history lists it then;
    one that keeps its price keeps it too, as that price was made with it. One it left out before and
    no longer does is written as a save would write it, its default or false for a box left
    unticked, and is checked as a changed cell is.
  - What the sheets cannot hold is no change either: a row the form no longer allows, and the
    columns of the store the form does not hold, which stay with their row. What the app sets
    of the quote, its name, and on one made with Renew that it is a renewal, are taken as stored,
    whatever the page sends, and so is what no one types on a
    quote, what a change is and what it charges.

  *What refuses one*, before anything is priced: a changed
  cell, or a cell of an added row, whose value is not of its column's type or breaks a rule of
  its column, each named; a typed index left blank or on two rows; on a bound quote, policy dates it
  could not have been bound with, as Bind would say, or any other at all once the next term is
  bound, which begins as this one ends; the entry having moved on since it was opened; and
  nothing changed. A field left alone is not checked, so one made required since stops
  nothing. The dates of a final quote are checked as it is bound.

  *What it does to the price.* The entry is priced twice on the running release, as amended and as
  stored, each on its own rating date, so what the changes do is told from what only the rates have
  done since. What is compared is the full-term premium and the fee, each as rounded to be charged,
  and the checks Mark final makes. No other output is listed or asked about (decided 2026-12-24):
  one change of a limit moves dozens of figures the premium is made of, and the premium is what was
  agreed.

  | As amended, the quote | What happens |
  |---|---|
  | Comes to the premium and the fee it has, or to those it comes to as stored, only the rates having moved | It is made at once, at the premium and the fee it has. Where the changes break a check, what then fails is asked about first |
  | Comes to another premium or fee | It is asked first: **change** it, the new one being the whole quote on the running release, or **keep** it |
  | Has no price, whether the sheets, the pipeline or its time ran out | A bound quote is asked first and keeps the price it has, where it can. A final one is refused, saying why |

  - *Changing it* writes the entry whole, as a save writes it: its details, its outputs, what it
    charges and the release that priced it. It is what an amendment that moves nothing does too,
    where the quote would come to what it has and fail nothing but what the changes break, so its
    other outputs are of its details as they now stand. It cannot be done while a row the form no
    longer allows is stored, which the sheets do not hold and a write whole would drop: the row is
    named and the price can only be kept.
  - *Keeping it* writes the cells and the rows changed and nothing else, so every output, the
    charges and the release that priced it stay. It cannot be done where a table that holds
    outputs has a row added, taken off or given another index, as the price kept is of the rows it
    had: there a premium that only the rates have moved is asked about too, to be changed.
  - *A final quote* stays fit to bind, as Bind makes no check again: a new price is taken only where
    it passes every check, and one kept only where the changes break none. An amendment with
    neither way left is refused, naming what would not pass, saying to reopen the quote. A bound
    quote is the policy whatever it now fails, so what fails is asked about.
  - *A check the changes break* is one that fails as amended and not as stored, or on rows it did not
    fail on, so what the rates alone have done since is not laid at the amendment's door.
  - *While it is typed*, the sheets show the price agreed where only the rates have moved, and the
    cells and Validation count failing beside it each check the changes break, whichever price breaks
    it. So nothing is first said to fail as Apply is pressed.
  - *An app too busy to price* is an error to try again, and says nothing of the quote.

  What is asked is answered with the way chosen and a reason. The question carries a digest of what
  it asks: the changes, both premiums and both fees, what fails, whether there was a price and the
  ways offered. The amendment is sent again with it, and priced again: one that would now be asked
  something else, or nothing at all, as after a release between the two, is asked anew. So the history
  never says that someone agreed to a premium they were not shown, nor is a premium they chose to keep
  given another release's outputs.

  *What it writes*, in one transaction that finds the entry at the version opened and still one
  that takes an amendment, is what the way it is made says, above. A row of a numbered index moves up as
  one above it is taken off, which is no change and is not listed. A quote saved before its index was
  numbered opens with the rows it had then below any known by their lines, so once an amendment adds,
  takes off or moves a row of that table, each takes its line's number, and what it was known by goes
  into the history; until then each keeps that, and so does one left showing nothing, which holds
  nothing else. With it go
  `modified_date`, `modified_by` and `haute_version`, and an activity row, `amended`, holding
  the reason where one was given, for a new price the release that priced it and what it charges as
  a save's row holds them, and as JSON text in `changes` each cell
  changed, by its table, its row's index as it was before, its column and its values before and
  after, null for none, the premium and the fee it moved among them; each row added or taken off,
  whole; the premium and the fee it kept, beside what they were priced at; what then failed; and why
  there was no price. One that gave the entry a new price keeps there too, under `held` as an Undo
  does (below), every row the entry held, since a write of it whole leaves none of the prices it had.
  The tables hold the newest details alone, and `changes` the earlier.

  Two of these at once leave what one after the other would. Every write of a quote the
  store keeps, a save and a note among them, and making a quote from another are each one
  transaction that first holds the option 1 row of the reference it acts on or makes from,
  and only then writes, or reads what it could be refused for. So the second reads what the
  first wrote, and no two of them each hold a row the other waits for, as a save that held
  its own option and then read which is bound would against a Bind. Across references, one
  held waits only for those made from it: a reference in use is
  refused before the source is held, Undo reads the rows of the references made from its
  quote and no others, and making, binding, restoring or renewing an option of a reference that was
  renewed from another holds that other first; which it is
  is read before either is held, as nothing changes what a quote was made from. A creation that
  takes a reference again holds it after its source's, so two at once, each under the reference of
  the other's source, each hold what the other waits for: the database ends one, which is run again
  (below). For that the app's
  connections to a server database read what is committed (`READ COMMITTED`), which the app
  sets on each whatever the database's own default, as one reading a snapshot from before it
  waited would miss it. Which option is bound is read by a statement of its own, so that on
  a SQL Server whose reads lock, opening a quote as it is bound ends neither, and a
  page of the report's quotes whose entries and versions disagree, one having been bound,
  actioned or undone between the two, is read again, and so is a policy's page when any entry
  under its reference was changed or made between the first of its statements and the last. The
  Quotes page's list is one
  reading of `quote_details` a statement, joined to nothing, for the same reason. Its rows, its
  counts and its cursor are of one moment: one statement chooses the references with the counts,
  a second reads their rows, and a page an entry of which was changed or made between the two is
  read again. A SQL Server whose reads lock reads many quotes a row at a time, so what one write
  changes in two of them could be read in one and not the other, and rows it still holds could be
  what the write it waits for waits for. So there each of the two asks for the whole table, waiting
  for the writes under way and holding back those that come until it is read. It holds nothing else
  as it waits, so ends no write. A page asked for after another is of its own moment, so a reference saved between
  the two can be on both, or on neither.

  A database can still end one of two writes at once that share no reference, each having come
  to rows the other holds: a SQL Server reads the whole of a small table to find a few of its
  rows, and on one whose reads lock it waits for each row it comes to. Everything the app asks
  of the store is a read or one transaction, of which nothing is then kept, so what a database
  ends to be run again, as a deadlock's victim or a serialization failure, is run again, at most
  three times more, and lands with nobody told of it.

  A release on a Haute from before Bind knows neither these stages nor what is recorded of
  them, nor a closed quote: its Quotes page fails while it would list a quote at bound, declined,
  not taken up, quote or actioned, and so
  does the History of any quote ever at one of them, taken back since or not. So once a quote
  has been bound or closed, a release is undone
  on the Haute it runs, putting back the pipeline and not the Haute. A rollout that fails
  its checks puts the whole release before it back, Haute included, so while the first
  release with Bind is rolling out, the few minutes until its run ends, nothing is to be
  bound or closed; one that is then is lost to nobody, and shows again once a release with Bind runs.
  Such a Haute saves a quote without its charge and leaves the amounts of the save before as
  they are, so Bind asks for the charge the last save kept, never for amounts alone.

  Each creation, save, amendment, bind, action and undo carries an operation key, bound to who sent it, the quote
  and what
  it does, and the first write under a key is the one that counts. One repeated under its
  key, as the page repeats one whose answer was lost, answers what the first did, before
  the release it was drawn for is checked, with nothing priced or written again: a
  creation the quote it made as it stands, any other the quote while that write is still its
  newest change, an export being none, and otherwise a refusal of its own
  (`write_superseded`) saying when the write landed and who changed the quote after it, which the page takes as done; two sent at
  once under one key are one write, both answered with it, a creation finding its
  reference taken looking its key up again before it says so, since the copy that took
  it may be its own. The key of another person, another quote or another kind of write is
  refused.

  *References.* A new quote, a duplicate and a renewal take the reference the underwriter keys, and
  option 1; an alternative, an MTA, a cancellation and a renewal that continues take their source's
  reference and the next option, its option 1 held while the highest option is read, so two
  made at once take two. A reference is
  trimmed, 1 to 40 characters, holds no `/` or control or format character, and is not `.`
  or `..`; it is kept in Unicode's composed form (NFC), and two references are one only when
  they are the same, case included, so `ABC-1` and `abc-1` are two quotes. A quote is made unpriced,
  and priced as it opens.

  A reference is in use while any entry under it is not archived, a declined or a not taken up one
  among them, and one in use is refused, naming the first. Once every entry is archived the
  reference can be keyed again. What takes it is its next option, in term 1, and has nothing to do
  with what was there before: it can be another insured's. So whatever is not archived under a
  reference was made from one quote, the one that took it. A bound quote and an actioned change take
  no archiving, so a policy keeps its reference.

  While another quote has the reference, an archived one stays as it is. It is not restored, and no
  alternative of it and no renewal that continues it is made, each refused naming the quote that has
  the reference now: archiving that one frees the reference for either. It can still be duplicated,
  and renewed under a reference of its own. Where a page restores a whole reference it restores what
  it archived; entries that had the reference one after the other are refused together.

  Where an entry comes from is worked out from the relation and source each holds, not kept: one made
  as an alternative, an MTA, a cancellation or a renewal that continues goes back through its source
  to the quote that took the reference, and any other took it itself.

  A quote opens from its rows, read together and read again when the quote moved on while
  they were read: each typed value as the cell text it reads as (one of its column's allowed
  values as that value is written, so a Decimal chosen as `1000.00` shows chosen, else an
  Integer its digits, a Decimal the shortest text that reads back as it, a Date its ISO
  text, True/false a tick or none, and null a blank), a many-row table's rows in their places by its index (numbered,
  each in its numbered place, a gap a blank row, and a row whose index is not a number as
  Haute writes one (digits with no sign or leading zero, so `"01"` is none), as one saved
  before the index was numbered holds, after them in the order it was stored, so no row
  is lost, a row stored as `"1"` keeps place 1 whichever was stored first, and each keeps
  its kept values; its number there, not the value it is stored under, is what its stored
  outputs line up by, and what a check that fails it, a price that lists it and an Export say;
  typed, in the index's order, by number for
  an Integer and by text for Text, since nothing else keeps the order they were typed in; of
  values, each in its value's place), and its outputs as the pricing answered them: a table
  with inputs gives a row of its answer, its index and its outputs, for each row holding an
  output value, and a table of outputs alone its rows in its index's order as an input
  table's are, a numbered one's by its numbers and one of values' by its value's place.
  SQL gives numbers held as Text in the order of text, 10 before 2, so a table's rows are put in
  this order as they are read, for all that goes by them: a line of an MTA is matched with its row
  of the policy by the order of both.
  A numbered input grid may contain at most 10,000 blank gaps between its stored rows;
  this does not limit the number of populated rows. Opening or saving a grid that would
  exceed that allowance is refused before expanding the gaps, naming the table, index,
  gap count and limit. The message directs the user to remove empty rows, restore a Typed
  index, or migrate the stored keys to consecutive row numbers. Preview prices no sample holding such
  a grid either, as the version an MTA changes can, since no change of it could be opened. In
  particular, changing
  a typed business ID such as 1000000000 to Numbered never allocates a billion rows,
  silently renumbers saved records, or changes stored data on a refused open or save. A
  value comes back as its value,
  so `£1,000` comes back as `1000`, which its column's format shows. A preset row whose
  value is no longer allowed is named as having no place on the sheets, and so is a row of a
  numbered table that they show nothing of, a release having taken from it all that was typed in
  it (*An MTA is its policy and what is typed on it*, above): by its number, and by the name it is
  still stored under where its index held one, `locations row 2 (Leeds)`. The Quotes page's list reads
  `quote_details` alone, each row's leading entry, status and entries in progress worked out
  in the database as it is read and kept in no column, since nothing writes a row on the day
  a renewal or a cancellation takes effect; it is grouped by reference there, and answered a
  page of references at a time with the count at each status and of the reader's own work (The
  Quotes page, above).

  A project's quotes live in the environments its `haute.toml` declares (`dev`, `staging`,
  `prod`), each a `[workbench.store.<name>]` table naming its database's
  provider: `sqlserver` (SQL Server 2019 and later, Azure SQL Database and Azure SQL Managed
  Instance, through mssql-python, which carries ODBC Driver 18), `postgresql` (PostgreSQL and its
  hosted forms, Azure Database for PostgreSQL, Amazon RDS and Aurora, Cloud SQL and
  Databricks Lakebase, through psycopg) or `sqlite`, a file on the host, which takes no
  sign-in. A server's environment says how a hosted app signs in, `auth`, naming the variable
  that holds each thing it reads, never its value: `managed-identity` (with `client_id_env`
  for a user-assigned identity), `service-principal` (`tenant_id_env`, `client_id_env` and
  `client_secret_env`) or `password` (`username_env` and `password_env`); on `postgresql` an
  Entra ID sign-in names with `username_env` the role it takes. A managed identity or a
  service principal signs in through Microsoft Entra ID, a token asked for as each connection
  is made, and a variable that holds nothing is refused naming it. A host picks an environment
  with `HAUTE_ENVIRONMENT`, and the host's own environment says where its database is: on a
  server, `HAUTE_STORE_SERVER` as the engine's own clients take it and
  `HAUTE_STORE_DATABASE`, or `HAUTE_STORE_URL`, a whole connection URL holding no sign-in,
  never both, and optionally `HAUTE_STORE_SCHEMA`, the SQL schema every name of the store is
  qualified with, the connection's default when none is named, so a project lays its
  environments out as it likes, a database each, a schema each or both; for a SQLite file,
  `HAUTE_STORE_DATABASE`, the file's path, or `HAUTE_STORE_URL`, never both. No credential,
  server or database name is in `haute.toml`: a `[workbench.store.<name>]` table naming where
  a database is, or holding a secret's value, is refused naming the variable it belongs in.
  A release carries the declarations with it, so a hosted app reads them from the release it
  runs, never from a project checkout or `connections.toml`, and an environment the release
  does not declare closes its quotes naming those it does. A project declaring none gets
  no release: `haute app build` refuses it, naming the table to declare (The
  underwriter app, above).

  On the analyst's machine the editor and `haute app serve` reach each database through
  `connections.toml` at the project root, committed with the project, so the team shares one
  set of connections: a `[<name>]` table for each, its name as an environment's is, holding
  its `provider` (`sqlserver`, `postgresql` or `sqlite`); for a server its `server`, as the
  engine's own clients take it, its `database`, optionally its `schema`, and how the analyst
  signs in, `auth`, by the names of the variables that hold what it needs: `password`
  (`username_env` and `password_env`), `service-principal` (`tenant_id_env`, `client_id_env`
  and `client_secret_env`) or `entra`, the analyst's own Microsoft Entra ID sign-in, made in
  the browser as the connection is first made, naming with `username_env` on `postgresql` the
  role it takes; and for `sqlite` its `database` alone, the file's path from the project root.
  Each variable's value is read from the clone's `.env`, which git ignores, or from the
  environment, which wins, and `.env.example` names each; a variable that holds nothing is
  refused naming it. The file holds no secret: a key that would hold one's value
  (`password`, `user`, `username`, `client_id`, `client_secret`, `secret`, `token`,
  `connection_string`, `url`) is refused naming the key that names its variable, as is
  `managed-identity`, which is a hosted app's sign-in, and any other key; a server or
  database left empty, as `haute init --workbench` writes them, is refused as the connection
  is used, naming the key to set. A connection named as a declared environment is that
  environment's, its provider the one the environment declares. `haute app serve` keeps its
  quotes in `dev` at the database its connection names, signed in as it says, and refuses to
  start, naming what to set, while `haute.toml` declares no `dev` or `connections.toml`
  holds no `[dev]`. A hosted app and a release never read the file, so a pull request that
  changes it repoints no hosted app. Nothing in any database says which environment it is:
  each environment's own sign-in keeps an app off another's database, and a copy of one
  environment's tables serves another as it stands.

  Haute never changes a database's tables, in any environment, and nothing in CI does: the
  people who own the database make and change them in SQL. To start them off, the schema's
  pane compares the form with the tables an environment's database holds (the schema's pane,
  above), and writes the SQL (the tables' SQL, above) that brings an environment's tables to
  the form being built, for the engine the environment declares, from the tables its
  database holds, from the form as the project's default branch holds it, or from none for
  a database that holds no store yet: a table the form gains made with the store's own
  columns, its keys and its reference to its quote, and, where the database lacks it,
  `haute_activity` with them; a column it gains added taking a null; a table or column
  the form renamed is one removed, which the SQL keeps, and one added, but a column paired
  in the pane with the database's is renamed through the engine's own rename, in two steps through
  temporary names so a change of case or a swap of two names works, and a many-row table's
  index is paired by what it is, never left to the pane: with the earlier form's index of
  the table in a plan from the default branch's form, and with the database's key column
  after the quote's identity in a plan from the database, paired before any column is
  matched by its name, so renaming the index renames the column, its values and the
  table's primary key kept, its old name free for a new column, and a plan never adds an
  index beside the key column it keeps; a rename of the index onto a name another of its
  table's columns holds, as a swap of two names makes, is refused, in a plan from the
  default branch's form with every change of the table until it is resolved, so no column
  the swap moved is retyped, and in a plan from the database with a column added under the
  name the refused rename keeps, the database's other column kept as an extra; a type
  change as the
  engine's ALTER in place, the column taking a null or none as it did, with a note that a
  value which does not convert stops it, and on
  SQLite, which cannot change a column's type, a note alone; a change of a table's rows or
  of its index's type as a note of what the table needs, since either changes the key its
  rows are held by; a change of how its index gets its values (numbered, typed or a row
  for each value) as nothing, its column and key the same and its rows reopening by the
  new way (A quote opens from its rows, below), which a plan from the database could not
  tell from the catalogue anyway; and a column moved between a table's inputs and outputs
  as nothing, its column the same; a table or column the form does not have as a DROP
  left commented out, since the check passes a column that takes a null. Such a column of an
  input table keeps its values through saves: opening a quote gives each of its rows a `$kept`
  field, the row's values in the store's columns of the kinds Haute writes that the form does
  not hold, as JSON text no sheet shows and no pricing reads; the row keeps it through
  inserts, deletes, edits made while a save is pending and the answer to a save replayed, and
  a save writes it back, refusing it, by name, for a column the form holds, one the store
  does not hold, or a value its column's kind does not hold. A column of any of the store's
  tables added, renamed, dropped or given another type while an app runs is seen before the app
  next reads a quote's rows or writes them: the store opens again on the tables as they are, as
  after a statement the database refused, and the read or save is made once more, nothing
  written before. So an app opened before a column was added keeps the values another release
  wrote there, and one whose form gives a column the type it had refuses its quotes, as at its
  start, where reading the values as what they no longer are would write them back so: text of
  a False is True to a column taken for True/false. A new row has none; a deleted row
  takes its values with it, and only deleting it does: a row whose cells are all emptied
  keeps its `$kept` values and is saved as a row with empty cells. An index of values moves
  each row, with its `$kept` field, to its value's place.
  In a table with inputs that holds every column the form no longer holds, a former output's
  too, until its owners drop it. `quote_details` is updated in place, and a table of outputs
  alone is
  written afresh by each pricing, so a column of it the form no longer holds is cleared by
  the quote's next save, priced or not; from the database,
  a column of the store's own it lacks, in `quote_details` or `haute_activity`, added as the
  store types it where the store lets it take a null, as every column of the store's own
  added since its first release does;
  each other way its tables differ (a column taking a null otherwise, a table keyed,
  holding unique or referring otherwise, a collation, another column of the store's own
  missing, or one of another kind or holding less) as a
  note that the SQL does not change it, and each note on a table or column that holds
  values with the quotes holding them; and a name its engine does not keep whole
  (PostgreSQL's 63 bytes), or a table or column taking the name of one the form removes, as
  a note. The same plan writes the same SQL, line for line. The SQL is one transaction, so a statement that fails leaves the tables as they
  were, and holds nothing of Haute's beyond the tables: nothing reads it back or records
  that it ran, and the check alone judges the tables. No location, credential or value read
  from a database is shown, logged or written to the project. A Haute release that adds
  columns of the store's own is prepared for as a form that adds a field is: its SQL is
  exported against each database and run before the release.

  **The database's names for the reference.** What reads a database's catalogue takes its
  names from the catalogue, never from a form. The database's reference is the column of
  its `quote_details`' primary key that is not `quote_option`, where that key is those
  two columns. Each other table, `haute_activity` among them, holds the reference under
  the column its foreign key on the identity pairs with that one: a foreign key that
  refers to `quote_details` in the store's own SQL schema, by exactly `quote_details`'
  two key columns, and constrains the table's own `quote_option` to `quote_details`'
  `quote_option`; any other foreign key is not one. Where a table holds more than one of
  them on different columns, its reference is the one of those columns in its own
  primary key, and where that does not leave exactly one it cannot be told: that is
  said, naming the table and the columns, the table is not counted by quote, and the
  SQL renames the reference in no table until the owners resolve it. No first match is
  taken. A table with no such foreign key holds the reference under a column of the
  database's name for it, where it has one. A table of the database is the store's,
  listed and counted by quote, when it holds its reference so and `quote_option`: a
  table the form no longer holds, kept under an older name for the reference, is still
  found by its foreign key. A database that holds no `quote_details`, or one keyed
  otherwise (by nothing, one column, a key without `quote_option`, three columns), names
  no reference: nothing is paired on its own, every table is compared under the form's
  names, no table is counted by quote, the difference says `quote_details` is missing
  or how it is keyed, and no rename of the reference is written. No name is assumed.

  The comparison pairs the form's reference with each table's own name for it before
  any column is matched by name, in `quote_details`, every other table of the form and
  `haute_activity`, as it pairs a many-row table's index; an analyst's pairing never
  takes an identity column, and a column holding the reference's new name is one the
  analyst can pair. Where the names differ the reference is marked renamed, saying the
  database's name, `haute_activity`'s above the tables, and everything else of the table
  is compared under the form's names: its primary key, its unique constraints and both
  ends of its foreign key. A store that differs only in what it names the reference
  shows that rename in each table and nothing else. The answer names each database
  table's column for the reference (`references`), which a field's database details
  read, and its changes name the rename (`rename reference`).

  The SQL renames the reference in every table of the store that names it otherwise:
  `quote_details`, the form's other tables, the tables the database keeps that the form
  no longer holds, and `haute_activity`. A plan from the form as the default branch
  holds it sees no catalogue: it renames it in every table that form holds, those this
  form removes among them, and in `haute_activity`, and its script says that a table the
  database keeps from before that form still names the reference as it did, for Compare
  against the database to find and rename. Each is the engine's own rename of the
  column, keeping its values, the primary keys, the index on `haute_activity` and both
  ends of every foreign key, written in every export, of additions too, since a key
  column cannot be added beside the one it replaces. The renames go with the other
  column renames, through their temporary names, before anything is added: a change of
  case alone works, and the old name is free for a column of the project's own added by
  the same script. A table holding another column under the new name, whatever its
  case, that the script does not itself rename away refuses the reference's rename in
  every table, naming the table and the column, and the script makes no table either,
  which would refer to the reference under its new name; a whole plan carries an
  analyst's pairing of that column as a rename, and an export of additions, which keeps
  a paired column, does not. The script notes that the owners' own views, triggers,
  procedures and reports naming the old column are theirs to check, since what a rename
  rewrites of them differs by engine and SQL Server's rewrites none.

  The app's check is exact, so an environment's quotes are closed from when its tables
  and its running release name the reference differently until they agree, as after a
  many-row table's index is renamed. The order that keeps that shortest: roll the
  release out, which stays with its quotes closed, the run failing naming each
  difference; then run the SQL, and the app opens its quotes within ten seconds with no
  new run. No store opens under either name.

  The app's check reads the database's own catalogue against its release's form, as the
  store derives the tables from it, the tables the SQL Haute writes makes line for line:
  every table and column the release uses there and `haute_activity`'s, of its kind and
  holding every value the store writes in it, taking a null as the store's does, and
  `haute_activity.activity_id` numbered by the database as the store's is; each table keyed
  as the store keys it, `haute_activity` holding its `operation_key` unique (by a unique
  constraint, or a unique index that filters no rows), and each table but `quote_details`, `haute_activity`
  among them, referring by the quote's identity to `quote_details`' own identity in the
  store's SQL schema; every other column of those tables taking a null; and, on SQL Server,
  each text the store compares exactly under its binary collation. On PostgreSQL and SQL
  Server a column holds less than the store's that keeps a narrower integer, a Decimal in
  single precision, shorter text, text padded to its length or, on PostgreSQL, a moment read
  in the session's time zone, and on SQL Server text that cannot hold every character
  (`VARCHAR` for `NVARCHAR`); SQLite keeps any integer, double, text and moment whatever
  its declared type. A type holding more than the store's, a constraint or an index named
  otherwise, a moment kept to fewer digits of a second (Haute shows moments to the minute)
  or a missing index that is not unique (it decides how fast a read finds rows, never what
  is stored or read) is no difference. On a server the check reads each privilege the store
  needs (reading,
  inserting, changing and emptying the form's tables as each needs, and reading and inserting
  in `haute_activity`). SQL Server shows a sign-in no table it holds no privilege on, so there a
  table not found is said to be missing or without permission, and the sign-in needs one more:
  `VIEW DEFINITION` on the store's SQL schema, or `SELECT` on all of it, either of which shows it
  every table. Without that nobody could say which tables a quote is kept in, so what an Undo
  writes down of it could leave one out unsaid (decided 28 December 2026: named as the app
  opens, with the rest, and not found out by the first Undo). A table the owners then deny it by
  name is theirs to hide. Each difference it finds is named, and closes the quotes (the app,
  above). Every table and column name is quoted in the SQL Haute writes, so
  a reserved word (`order`, `group`) is a name like any other; refused wherever the form is
  saved, naming each, are two columns of one table whose names differ only in case, a name
  longer than 63 characters, a name starting `haute_` (Haute's own `haute_version` aside)
  and a table named starting `sqlite_`. A
  SQLite store keeps foreign keys on and its rollback journal, never write-ahead logging, so
  the file stands alone between writes; its DDL runs in the transaction it is part of, and
  it needs SQLite 3.35 or later.

  Every store engine enforces primary, unique and foreign keys, runs a transaction across
  tables and runs DDL inside one, so a plan or a script that fails part way changes nothing. On SQL
  Server the quote's reference and Haute's other exactly compared texts are kept under the
  binary collation `Latin1_General_100_BIN2`, so `ABC-1` and `abc-1` are two quotes whatever
  the database's default, and are sized in UTF-16 units so every character fits; text of any
  length is `NVARCHAR(max)`, a Decimal `FLOAT(53)`, a moment `DATETIME2(6)` and True/false
  `BIT`. On PostgreSQL text is `TEXT`, a Decimal `DOUBLE PRECISION` and a moment `TIMESTAMP`.
  A non-finite number is kept empty on every engine. Each connection to a server is checked
  before it is used, since a hosted database closes idle ones. A read of the database's
  catalogue, the app's check's and the schema pane's, that the database ends as a
  deadlock's victim or a serialization failure, as SQL Server's catalogue reads can be
  beside DDL its owners run, is run again on a fresh connection, at most three times more,
  and so is the schema pane's read when a table or column it counts quotes in is gone by the
  time it counts them, saying the tables changed while it read them should they change under
  every run; so DDL run beside a running app neither fails a request nor reads as a sign-in
  that cannot read the tables. MySQL, MariaDB and Oracle,
  whose DDL commits as it runs, and Databricks SQL and Snowflake, whose keys are not
  enforced, are not store engines, though any of them can read the store's tables.

### What each entry charges

Haute works out what each entry of the quotes charges: a new quote, a renewal, an MTA or a
cancellation. The pipeline prices the **full term** of the policy an entry holds, the same for each,
and never sees the version before, the days left or the refund. Settled with the owner on 23 December
2026.

- `transaction_details`, a table of every schema, holds what the policy costs for the full term, which
  the pipeline prices, and what this entry **charges**, which Haute works out.
- On an MTA the underwriter chooses the effective date and the rates, inception or the effective
  date's. Haute prices the old and the new details on those rates and charges the difference for the
  days left.
- MTAs can be made in any order. One dated before another already made is charged as though it had been
  made first, so a term charges the same in whatever order MTAs of different dates are made.
- A cancellation refunds the unused part of what was charged, which is all of it where it is
  cancelled from inception, with or without the fees.
- What Haute works out can be typed over, with a reason.

#### The table

`transaction_details` holds one row for each entry: first what the entry is, the six columns the
quote's own details once held (What change an entry is, above), then what it charges. It is Haute's own
table, second in every schema after `quote_details`, and a project's own table cannot take its name.

Eight columns hold what it charges, the same eight in every project (decided with the owner on
24 December 2026):

| Column | Holds | Set by |
|---|---|---|
| `full_term_premium` | The premium of the policy the entry holds, for the full term. Charged pro rata | The pipeline |
| `fee` | The entry's own fee. Charged whole | The pipeline on a new quote or a renewal, the underwriter on an MTA or a cancellation |
| `premium_override` | What is typed over the premium Haute worked out, signed as a charge | The underwriter, on an MTA or a cancellation |
| `override_reason` | Why it was typed over | The underwriter, on an MTA or a cancellation |
| `refund_fees` | Whether a cancellation refunds the fees the term was charged | The underwriter, on a cancellation |
| `premium_charged` | The premium this entry charges | Haute |
| `fee_charged` | The fee this entry charges, less the fees it refunds | Haute |
| `total_charged` | The two together | Haute |

- **What goes where.** Everything changed and refunded for unused days is inside `full_term_premium`: a
  levy or terrorism cover that is a share of the premium among them. Everything charged once is inside
  `fee`, and never inside the premium: a share of it would be refunded with it.
- **The full term** is the policy's own, inception to expiry, whether six months or eighteen.
- **`fee` is an input the pipeline fills on a new quote or a renewal.** It is the one column with two
  fillers, and which of them fills it is said by what the entry is and by nothing else. What the
  pipeline answers for it on an MTA is dropped before anything reads the answer, and what a page
  sends for it on a new quote is dropped too.
- **`fee` takes** Required, a smallest and a largest value, and two defaults, `default_value` for an MTA
  and `cancellation_default` for a cancellation, as the two are seldom the same. They hold only on
  the entries it is typed on, and Required and the range are one for both. No other column of any
  table holds the second default. A fee below 0 gives money back, unless its range stops it.
- **How the money shows** is set on `full_term_premium` for all six amounts: the number format, the
  thousands separator and the decimal places, 2 until changed, 0 included, and never none. Every
  amount is rounded to those places once, half away from zero, as it enters the table: one the pipeline
  fills by the Workbench Output as it fills it, a typed one as it is read, a charge as it is worked
  out. So what the pipeline's answer shows, what a sum uses, what is stored and what a later change
  reads are one number. One typed on a cancellation is stored and checked as it was typed, and
  charged to the places the cancellation is rounded to (Rounding, below).
- **Each of Haute's fourteen columns**, the six before these and the eight, is made as the form
  loads, as the quote's identity is, keeps its name, type and place, and takes a label, a group, help
  and a placeholder from the project. They are placed on sheets and exports as any column.
- `full_term_premium` is headed **Full-term premium**, and any other by its name, until the project labels it.
- The schema pane lists the columns filled by the underwriter or the app under **Inputs**, the premium
  under **Outputs**, and the three Haute works out in a group of their own after them, **Worked out by
  Haute**.

*A project's own columns* are added to the table's Inputs and Outputs as to any other table's, after
Haute's, and are columns like any other table's: of any type, with the same settings, stored, shown,
tested by a Show when and exported. **Haute never charges one**: a column named `levy_charged` is a
column. So an analyst who wants a levy beside the premium adds an output for it, and the pipeline puts
the levy inside `full_term_premium` too.

- **An input is of the one transaction**, as the table is: who asked for it, or the surveys made for it.
  Each MTA, cancellation and renewal starts with its own, empty or at the column's default, whatever
  the one it is made from holds, and an alternative and a duplicate copy it. It takes typing on every
  entry, a cancellation among them, where its rules hold as on any other and a sheet can hide it.
- **It reaches the pipeline**, in `transaction_details_input`, and an MTA's old details are priced with
  the MTA's (Pricing an MTA, below). So a pipeline may price on it, and a change of it charges nothing
  by itself and is not under What changed. What belongs to the policy, and is charged for as it
  changes, goes in a table of the project's own.
- **Amend** can change it.
- An output is what the pipeline answered for the full term, and is empty on a cancellation.
- Its name is none of the table's other columns', whatever its case.

`schema/transaction_details.json` holds what the project sets on Haute's columns in `columns`, in
Haute's order, one given nothing left out, and the project's own in `inputs` and `outputs`, as any
other table's file does.

*Filling it.* The table has outputs, so the Workbench Output has `transaction_details_output`. The
frame connected to it holds `full_term_premium`, `fee` and each output the project adds, by name. What is
typed of its charges is never sent to the pipeline: a request holds it under `transaction_details`
beside the other columns, and the Workbench Input's `transaction_details_input` holds the six
saying what the entry is and the project's own inputs. Haute reads the rest, and no node does.

*How it is held.* The six columns saying what the entry is are inputs, held as `quote_details`' are. Each
of the eight is of one of three kinds, held once in Python and once in the view, and everything that
reads or writes the table goes by it:

| | Typed | Priced | Worked out |
|---|---|---|---|
| Columns | `premium_override`, `override_reason`, `refund_fees`, and `fee` on an MTA or a cancellation | `full_term_premium`, and `fee` on a new quote or a renewal | `premium_charged`, `fee_charged`, `total_charged` |
| Block of the form | Inputs | Outputs; `fee`, Inputs | Inputs, as `validation_passed` is |
| In a request | Yes | No | No |
| Port | None | `transaction_details_output` | None |
| A save writes | What the page sent | What was priced | The server's sums, whatever the page sent |
| Amend | Leaves it | As a save, where the quote is given a new price; else leaves it | As a save, where the quote is given a new price; else leaves it |
| On the sheets, in an export and in a quote opened again | As an input | As an output, none while the quote holds no price | As an input, so a cancellation shows them with no price |

Haute's columns are kept whole whatever the sheets hide, as `quote_details`' are: the panel above the
sheets shows them whatever the sheets do. The project's own are
left out of a request while the sheets hide them, for what the entry is too, since they are of that
entry alone.

*An amount left empty:*

| Empty | Means |
|---|---|
| `full_term_premium` on every entry but a cancellation, and `fee` on a new quote or a renewal | It is Required: the quote prices and saves as a draft, and Mark final and Action are stopped. A pipeline with no fee answers 0 |
| `fee` on an MTA or a cancellation | 0, unless the project made it Required |

So a fee the pipeline failed to look up is never taken for no fee.

#### The sums

A charge is signed: a refund is a negative one.

| Name | What it is |
|---|---|
| days | Last day covered − inception date + 1: the first and last days both count |
| days left | Last day covered − effective date + 1; on a new quote or a renewal, days |
| old, new | What the pipeline prices the version being changed, and the MTA, at for the full term |
| the term's charges | What the term was charged for each of its bound and actioned entries, to the version being changed |

| | The premium | The fee |
|---|---|---|
| New quote, renewal | `full_term_premium` | `fee` |
| MTA | (new − old) × days left ÷ days; one dated before another, what the term comes to with it less without it (An MTA dated before another, below) | `fee` |
| Cancellation | −(the sum of each of the term's `premium_charged` × its unused share) | `fee`, and with `refund_fees` ticked −(the sum of the term's `fee_charged`) beside it |
| Either change, overridden | `premium_override` | It takes no override |

A charge's **unused share** is the days left on the cancellation ÷ the days left when that charge took
effect, and never more than 1. A charge dated after the last day covered, as one on the expiry date is
once cover ends as that day starts, had a day left: all of it is unused. An MTA dated before another
changes what the later one charged, and that change counts here with the later one's charge, from its day.

- **Why each charge by its own days.** 12,000 charged for 365 days and 1,200 charged for the last 146
  are both part used. With 146 left, 4,800 of the first is unused and all 1,200 of the second: 6,000,
  what the policy's full-term premium of 15,000 comes to for those days. No premium in force has to
  be kept, nor an override put back to a full term.
- **A cancellation's own fee and the fees it gives back** are two amounts of one column. Charging 50
  and giving back 40, `fee` holds 50 and `fee_charged` 10, and the panel has a line for each. The
  term's fees go back whole or not at all. To give back part, or one of several, the underwriter
  leaves `refund_fees` unticked and types what goes back in `fee`, below 0.
- **Rounding.** Old, new and the term's charges are already rounded, as they entered the table. The
  sum is rounded once, and an unused share never. A cancellation is rounded to as many places as any
  charge of its term holds, where the project has shown fewer since, so a policy that never was gives
  back all it was charged and nothing is left on it. What is typed on one is too: a refund of
  1,234.56 typed in a project that has shown whole amounts since goes back as 1,234.56.
- **Exact arithmetic.** The sums are made on exact fractions of the numbers as they are written, never
  on binary floats, so a half is a half. An amount is a Decimal as any other in Haute is, a 64-bit
  number, which holds 15 significant digits exactly: one with more, typed or worked out in Polars' own
  Decimal type, is the nearest such number, and is rounded from that. One module does the sums; the
  browser never does, and shows what the server answers.
- **Charges that can be used.** A cancellation uses an entry's charges while they count (What the store
  keeps, below). While any entry of the term has none that count, no refund of the premium is worked
  out, and none of the fees while `refund_fees` is ticked, saying which entry: "ABC-1/1 holds no
  amounts". The underwriter types the premium's, and unticks `refund_fees` and types the fees' in
  `fee`.

*Worked examples.* A policy from 1 January to 31 December 2026 costs 12,000: a ferry for 8,000 and a
tug for 4,000. From 8 August 146 of its 365 days are left. The effective date's rates are all 10%
higher. The premium:

| Change on 8 August | Rates | Old | New | Charged | Refund if cancelled that day |
|---|---|---:|---:|---:|---:|
| None | | | | | 4,800 |
| A second tug, worth 3,000 | Inception | 12,000 | 15,000 | 1,200 | 6,000 |
| The same | Effective date | 13,200 | 16,500 | 1,320 | 6,120 |
| The first tug taken off | Inception | 12,000 | 8,000 | −1,600 | 3,200 |
| The same | Effective date | 13,200 | 8,800 | −1,760 | 3,040 |
| The first tug swapped for its like | Inception | 12,000 | 12,000 | 0 | 4,800 |
| The same | Effective date | 13,200 | 13,200 | 0 | 4,800 |
| The same, 160 typed over it | Effective date | 13,200 | 13,200 | 160 | 4,960 |

With a fee of 100 on the new quote and of 25 on the MTA, and the second tug added on inception rates:

| Entry | `premium_charged` | `fee_charged` | `total_charged` |
|---|---:|---:|---:|
| New quote | 12,000 | 100 | 12,100 |
| MTA | 1,200 | 25 | 1,225 |
| Then cancelled on 8 August, fees kept, with a fee of 50 | −6,000 | 50 | −5,950 |
| Or with fees refunded | −6,000 | −75 | −6,075 |
| Or cancelled from inception, fees refunded and no fee | −13,200 | −125 | −13,325 |

#### Which columns take typing

One rule over both of Haute's tables says on which entries a column takes typing, held once in Python
and once in the view, and everything that asks it asks the rule: the cells the sheets lock, what a save
empties, what a cancellation takes from its version, the checks, the columns Amend leaves alone and
those an Import does not read.

| Column | Takes typing on |
|---|---|
| `cancelled_from_inception`, `cancellation_reason`, `refund_fees` | A cancellation |
| `rates_basis` | An MTA |
| `effective_date`, `fee`, `premium_override`, `override_reason` | An MTA and a cancellation |

On any other entry each of these takes no typing, whatever a page sends, and is empty but for `fee`,
which the pipeline gives on a quote or a renewal. `effective_date` takes none on a cancellation from
inception either. `rating_date`, `premium_charged`, `fee_charged` and
`total_charged` take no typing on any entry and are of every one: a charge or a total is empty only
where it is not worked out yet, or cannot be. `full_term_premium` takes none, as an output does.

- **Amend** changes none of them, as it is of a quote alone.
- **Import** reads none of them.
- **An MTA's rates.** An MTA starts on Effective date (decided 2026-12-28), one made with none sent among
  them, and `rates_basis` offers no blank choice while it holds one of its two, in the window or on a sheet.
- **A quote made from another.** An alternative of an MTA takes its rates and its fee, and no override.
  An MTA and a cancellation start with the fee's default. None takes a charge. A project's own columns
  start afresh on an MTA, a cancellation and a renewal, and are copied to an alternative and a duplicate.

`rating_date` is the day whose rates price the entry: the effective date on an MTA whose `rates_basis`
is `Effective date`, and the inception date on every other entry, so a renewal is on its own. A request
can leave it out; one giving another day than Haute works out is refused, naming both. It is stored,
so SQL can group a book by the rates it was sold on, and every write
of what a quote holds sets it. The pipeline looks its rates up by it. One that takes no notice of it
prices both choices alike, and rates from inception are there only as long as the pipeline keeps them.

#### Pricing an MTA

A request holds the version being changed under `haute_previous`, a name no table can take, which Haute
reads and no node does:

```json
{
  "quote_details": {"quote_reference": "ABC-1", "quote_option": 3},
  "transaction_details": {"transaction_type": "mta", "effective_date": "2026-08-08",
                          "rates_basis": "Effective date", "fee": 25},
  "policy": {"sum_insured": 500000},
  "haute_previous": {
    "inputs": {"quote_details": {"inception_date": "2026-01-01", "expiry_date": "2026-12-31"},
               "transaction_details": {"transaction_type": "quote", "rating_date": "2026-01-01"},
               "policy": {"sum_insured": 400000}},
    "charges": [{"option": 1, "from": "2026-01-01", "premium_charged": 12000, "fee_charged": 100}]
  }
}
```

- `inputs` is each input table as the version holds it, `transaction_details` holding what the version is
  and the project's own inputs, and nothing of what it charged.
- `charges` is the term's charges, a line for each entry in the order they were made: its option; the day
  it took effect, which is the inception date on a new quote or a renewal; and the `premium_charged` and
  the `fee_charged`, one that holds no amounts holding neither. An MTA dated before another changes what
  the later one charged, and that change is on the later one's line, as it runs from its day. Once the term
  has an MTA, each line also holds the policy's full-term premium on its day before it and after it,
  `full_term_before` and `full_term_after`, as the last MTA made was saved with. An MTA uses all of this
  only for what is shown.
- `versions` is there for an MTA dated before another and for nothing else: every version of the term in
  the order they were made, the bound quote first and the one being changed last, each its `option`, the
  day it took effect (`from`), whether its premium was typed over (`overridden`) and its `inputs`. Such an
  MTA is refused without them, as it would be charged as though it came last.

*The two prices.* They differ by what the underwriter changed and by nothing else:

- **New** is the request without `haute_previous`.
- **Old** is the same request with every input the version holds in place of the MTA's own, but the
  identity, what else Haute sets and the whole of `transaction_details`, a project's own columns among
  it, which stay the MTA's. So a pipeline that adds an amount to `full_term_premium` on every MTA, or
  for what the MTA holds in one of those columns, adds it to both, and it is not charged.

*The fee* is never a difference. The `fee` a pipeline answers on an MTA is not read, so one that takes no
notice of `transaction_type` does not charge a new quote's again, nor in place of the one typed.

*Both rates.* A pricing in the app or in Preview prices the two on the rates chosen, then again on the
other, so the underwriter sees each total before choosing: four pricings, or two when the effective date
is the inception date. The other two are of what the sheets would send with those rates chosen, so a
project's own column that shows at one of them counts there alone, and the total shown is what choosing
them charges. They run one after the other within the one time limit a pricing has, the MTA
itself first, as without it there is no answer. The other rates are only for comparing, so whatever
happens to theirs, that choice shows why and the answer stands. None is begun that would likely end past
the limit, going by the longest so far and a quarter more. In the app one there is no time for, whether it
was not begun or was still running when the limit came, counts as one that failed, saying "it took too
long", so an MTA that has priced itself can always be saved, its premium typed. A pricing left running past
the limit keeps its place until it ends. Preview, which saves nothing, says that the pricing timed out when
its own limit comes before old is priced.

A save compares nothing. The page keeps the other choice's total from its last pricing, unless the save
says the price moved: that total is then cleared until the next one.

*Shown again, and saved afresh.* An underwriter typing an MTA waits for what they change and not for the
policy it changes: the app keeps what each policy it has priced came to for the full term. So once an MTA
has been priced, an edit of it prices the MTA on each of the rates and nothing else.

A save goes by none of that, nor by what another pricing works out while it runs. It prices the MTA itself,
and everything its charge is worked out from, on the rates chosen, as a pipeline may read more than its
request: what day it is, or a file its own code opens. A premium priced before such a rate moved, taken from
one priced after, would charge the insured for the rate moving. What is shown until then can be ten minutes
behind, and the save says so where it moved. Nor does the price of a quote as a database holds it go by
any of it: `haute app impact` gives two apps one, and the one may have priced that policy minutes before and
the other never.

- The MTA itself is always priced, whatever is kept, as its answer is what the quote keeps. Of any other
  request only the premium is kept, never an answer.
- Two requests are one when they hold the same in `quote_details` and in the tables the pipeline's nodes
  take from the Workbench Input, as nothing else of a request reaches a node. So a pipeline that takes
  nothing of `transaction_details`, which cannot price by either day's rates, is priced once for both.
- What failed, or that there was no time for, is tried again: a pricing on the sheets that ran out of
  time goes on from what is known by then. A save that runs out of it does so again each time, so the
  premium is typed.
- A premium is shown again for ten minutes, by the app that worked it out, which prices one release for
  as long as it runs. Preview keeps none, as the pipeline changes under it, nor does a test quote, which
  is priced once. Within one pricing nothing is priced twice, a save's among them.

| What cannot be priced | What happens |
|---|---|
| New, on the rates chosen | The MTA is not priced, refused as any quote is, naming why |
| New, with `full_term_premium` empty | It is priced, and Haute works out no charge for the premium. The output is Required, so Action is stopped, with an override or without |
| Old, on the rates chosen, or no time is left for it, or its `full_term_premium` is empty | It is priced, and Haute works out no charge for the premium, saying why. The underwriter can type it |
| Any of these, by an app too busy to price or refused memory for it | Refused as any pricing is, to be tried again, and nothing more is priced |
| Either, on the other rates, whatever stops it: no time left for them or memory refused, among others | That choice shows why in place of its total, and the MTA's own price stands |

The MTA's outputs are those of **new** on the rates chosen, saved as the pipeline answered them. On
the effective date's rates `full_term_premium` so holds 16,500: what the policy would cost sold that day.

#### An MTA dated before another

An MTA takes any date its policy covers, whatever was made before it, so it can take effect before one
already actioned. A term charges the same, to the penny, in whatever order MTAs of different dates are
made (asked for by the owner on 27 December 2026), so long as they leave the policy the same on each of
those dates and no premium is typed over: where two change one cell the one made last holds, and an
override is what was agreed, whatever else is made. The underwriter makes it as any other: what changes
is typed over the policy as it now stands, which is what its entry holds, and nothing made before it is
changed or made again.

It charges what the term comes to with its MTAs made in the order of their dates, less what it comes to
without this one, which is what the term was charged so far. Each is by the policy's full-term premium from
each date, so this one changes two things:

| | What it charges | From |
|---|---|---|
| Itself | (Full-term premium after it − before it, both of the policy in force on its date) × its days left ÷ days | Its effective date |
| Each later MTA | What that one charges with this one made before it, less what it charges without it | The later MTA's |

- **The policy in force on a date** is the bound quote with the changes of the MTAs dated by then, in the
  order they were made: where two changed one cell, the one made last holds. MTAs of one date take effect
  in the order they were made, each charged on its own rates for what it changes of the policy the one
  before it left, as no date says which came first. Made the other way round, two of one date on
  different rates can come to another total, and two on the same rates to one a penny apart.
- **A later MTA is charged as it was made**: on its own rates, with its own `transaction_details`, for its
  own days left, and rounded by itself. Both of its charges are priced now, so rates that moved since
  move neither alone. One whose premium was typed over keeps it, and is not moved.
- **The MTA being made charges it all.** Its `premium_charged` is the whole difference, and the later MTAs'
  own rows are as they were. The change to each of theirs is kept with it, and a cancellation gives that
  back by the later one's days, so it refunds what it would had they been made in the order of their
  dates.
- **An override** stands in place of it all, from the MTA's own date.
- **Between the two dates** no entry holds the policy as it was: this one holds what the later MTA put on
  from its own date too. Its panel says what that policy costs for the full term, and what is charged from when.

*Worked example.* A policy for 2027 costs 10,000. An MTA adds a crane from 1 September, 5,000 a year with 122
days left, and charges 1,671.23. The next raises the limit from 1 June, with 214 days left, which makes
everything on the policy 10% dearer:

| In date order | Full term before | Full term after | Charge |
|---|---:|---:|---:|
| Quote, from 1 January | | 10,000.00 | 10,000.00 |
| This MTA, the limit, from 1 June | 10,000.00 | 11,000.00 | 586.30 |
| Option 2, the crane, from 1 September | 11,000.00 | 16,500.00 | 1,838.36 |
| Total to be charged | | | 12,424.66 |
| Charged so far | | | 11,671.23 |
| This MTA charges | | | 753.43 |

Made the other way round the limit charges 586.30 and the crane 1,838.36, which comes to 12,424.66 too, and
cancelling on 1 September gives back 5,515.07 after either. The 11,000 is the policy with the higher limit and
without the crane, which no entry holds, so it is rebuilt and priced for this (Following a row). Priced once,
on the policy as it stands, the limit would have charged 879.45: 10% of the crane from June, for a crane that
comes in September.

*Following a row.* The policy on a date is rebuilt from the versions the term holds: it is the bound quote with
what was typed on each MTA made by then laid on it, in the order they were made. What was typed on one is how its
version differs from the one before as its sheets would leave that with nothing typed, so what a condition hid is
not taken for typing. A row is the one its index
names. In a Numbered table it is followed from each version to the next as What changed matches rows,
and of rows holding exactly the same, the one an MTA changed is one the policy held. One both moved and
changed may look taken off with another put on, or like another row. So two rows taken for one are not sure
where one of them and a row elsewhere in the table share as many cells with each other as each does with what
it was taken for, and more than one of them does. Two that are closer still to each other stay sure: an MTA
that takes one row off and changes another is charged as any other, unless what the second became is as close
to the first. A change to a row that is not
on the policy yet is left out until it is. Each policy rebuilt is priced as it is.

A row of a Numbered table is numbered by its line of the sheet, the blank ones among them, and a pipeline can
price it by that, so a policy rebuilt needs its lines in their order too. Counted afresh instead, a row below a
blank line would have another number on a day than in every version that holds it. So what each MTA did to the
lines of its own sheet is laid on the policy's as two edits of one text are put together: between two lines that
both sheets have, what only one of them changed is as that one left it.

Where both changed what is between the same two lines, nothing says how theirs were ordered. Of three voyages,
one MTA takes off the second and another, dated before it and made after it, puts one in there. The policy
between their dates holds all four, and the new voyage was above the second or below it. No order is chosen: the
policy is priced in each that its lines could have been in. Where all of those come to one premium, as they do
unless the pipeline prices a row by its number or by the rows beside it, that is the premium. Where they do not,
or there are more than 24, none is worked out. Three rows taken off where two are put in could be in 10 orders,
and four where three are in 35.

- **Every order, not two.** The highest and the lowest a row could be can come to one premium while a place
  between them comes to another, so two orders that agree say nothing of the rest.
- **Priced first, not typed at once.** Asking for the premium wherever two MTAs changed one place would need no
  orders at all. But one MTA taking the last row off and another putting one on the end is ordinary, and few
  pipelines price a row by its number.
- **What no version shows is taken as not done.** A saved sheet opens without the blank lines below its last
  row, so nothing tells of one an MTA put in there. Nor does anything tell of a line it put in where it took one
  off, either of them blank: that is read as the one line filled or cleared, which looks the same. Nor of a row it
  both typed and cleared. And rows that hold exactly the same stand for each other.

Haute never guesses a premium: where one of these matters to the policy on a date it is needed for, none is worked
out, saying why, and the underwriter types it.

| What stops it | Said |
|---|---|
| An MTA changed a row that could be one of several, left one with less than half of what it held, or may have both moved and changed one | "which rows of equipment an MTA changed cannot be told apart" |
| The rows of a Numbered table could have been in more than one order, which come to different premiums or are too many to price | "the order of the rows of equipment is not known" |
| The policy held a row the form no longer allows | "the policy held perils row 2 (War) before, which the form no longer allows" |
| A version's rows are further apart than a sheet takes, as one saved before its index was numbered can hold them | "equipment.item_no would create 10,001 empty rows in its numbered grid (limit 10,000)" |
| A later MTA cannot be priced again | "ABC-1/2: " and why |
| No time is left to price a later MTA again, there being so many | "ABC-1/2: it took too long" |

*Its pricings.* Beside **new**, two for its own day and four for each later MTA's, and no **old**, as it is
not charged from the policy as it now stands; each of those is one for every order the policy's lines could be
in. The other rates take two more: what a later MTA charges does
not go by them. After an edit half of those are known, being the policy without the MTA. Once one of them
cannot be priced no later MTA is priced after it, as the premium then cannot be worked out. Where that was
one of the two for its own day, the other rates price the later MTAs themselves, so their total is never
short of what those come to.

#### A cancellation

It is not priced: no pipeline runs, so it needs no release's price and its outputs are empty. Its
charges are worked out as it is made, and again at every save and whenever its panel's boxes change.

- Its inputs are the cancelled version's, but for the columns typed on a cancellation.
- `haute_previous` holds what an MTA's does.
- Its date is any the policy covers. An MTA dated after it never began, so all the premium it charged is
  given back.
- An Export writes its details with its outputs empty, and the workbook names no release.
- Its validations are the pipeline's, so none is checked.
- **Fees.** `refund_fees` starts unticked, so fees are kept. Ticked, every fee of the term is refunded
  whole.

*Cancelled from inception.* Ticked, the server sets `effective_date` to the inception date and it takes
no typing, so the two never disagree. Unticked, the date is emptied to be typed.

- **The refund** needs no rule of its own: no charge is part used, so every unused share is 1. So it is of
  a policy left covering no day by a change of **Cover ends**, which no other change can be dated in.
- **Its fees.** Ticking it also ticks `refund_fees` and empties the cancellation's `fee`, and
  unticking it undoes both, putting the fee's default back. Each happens once, as the box is pressed, and
  can be changed after.
- **The term** reads **Cancelled from inception** once it is actioned, and is in force on no day. So does
  the policy in the Quotes list where that term is the one it is listed by. No other term changes: with next
  year's renewal cancelled from inception, this year's cover still reads Bound, and no longer says it
  is renewed.
- **The next term** can begin from the inception date, as from any cancellation's date.

#### The charge panel

Under the bar of an MTA or a cancellation, in the app and in Preview, above the sheets and part of no
sheet, stands what it charges. An analyst places nothing for it.

| On an MTA | On a cancellation |
|---|---|
| Effective date | Cancelled from inception |
| Rates: Inception and Effective date, each with its total | Effective date and reason |
| The term in date order: a line for the quote and for each MTA of it, this one among them and highlighted, by the full term before, the full term after and what the term is charged from its date | Refund fees |
| Total to be charged, charged so far, and what this MTA charges, with the override | The return premium: charged so far, refund, override. The fees refunded. The fee |
| The fee, with what fees the term was charged so far, and its box. Total | Total refunded, or to pay |
| The reason, once anything is typed over | The reason, once anything is typed over |
| What changed, folded, with how many | Notices |
| Notices | |

- **An MTA is set out by the policy's totals** (asked for by the owner on 27 December 2026): the full-term
  premium from each date, what the term is to be charged for them, and less what it was charged so far,
  what the MTA charges. What any one change adds by itself is not shown, as nothing is charged by it.
  - *An MTA dated before this one*, or on its day, keeps the figures the last MTA made was saved with. *One
    dated after it* shows what it is charged with this one made before it.
  - *Typed over*, all this one charges is on its own line, and the lines after it say what they were
    charged so far. A later one that was typed over was not priced again, so it has its charge alone.
  - *Where it cannot be worked out*, its own line and those after it have no charge, and there is no total.
- **The heads, and the totals with their boxes, stay in view** on a term of many MTAs: the panel is at most
  45% of the screen's height, and the lines of the entries scroll between them.
- **Each line is on the rates its MTA was made at**, so a full term before can differ from the full term
  after on the line above: on other rates, where the version was amended and its price kept, and where the
  pipeline no longer keeps the old rates. That is no notice (decided 2026-12-24), as the two lines show it.
- **The fees refunded** are a line of their own on a cancellation, with what the term was charged and what
  goes back, beside the line of the cancellation's own fee, so the two are never shown as one figure.
  It shows while the term was charged a fee, and while what goes back could not be worked out.
- **Insurance's own words** (asked for by the owner on 24 December 2026). The premium the pipeline
  gives is `full_term_premium`, in the schema, the pipeline and the store alike, and an amount changed
  for the days left is charged pro rata. On a
  cancellation the premium's line is **Return premium**, whatever its label, as what goes back is no
  full-term premium. The schema says "full-term premium, charged pro rata" beside it, "charged once"
  beside the fee and "charged on this transaction" beside each charge.
- **Signs.** A cancellation's premium box asks for the refund, and turns its sign to be stored. An MTA's
  asks for the charge, as the fee's does on both.
- Its boxes are the cells of the two tables, so one an analyst also put on a sheet holds the same
  value. They take typing exactly when the sheets do.
- **What changed** lists every input that differs between the two versions but those of
  `transaction_details`: the table, the row, the column and both values, a row added or taken off
  whole. A field added to the form since the policy was bound is empty on the old version, and is
  here once it is typed in or ticked. Rows match by their index. In a Numbered table two rows
  holding the same match first, those alike from the top and from the bottom each with its own, so
  deleting the first row does not list all those after it; then those that share the most cells. A
  row with nothing to share, as one of unticked boxes alone, is the next left in its place.
- Unpriced since it was typed in, the amounts show as the prices do then.
- Actioned, or opened again later, it shows what the last save worked out.

*Notices*, none of which stops anything:

| When | Said |
|---|---|
| The charge would take what the term was charged of the premium, or of its fees, below 0 | "This refunds more premium than was charged.", or "This refunds more in fees than was charged." |
| A cancellation's total is above 0 | "This cancellation charges the customer." |

#### What the store keeps

`transaction_details` is a table of the database as every table of the schema is, keyed by the reference
and the option.

*A save* writes its whole row, in the save's one transaction: what is typed as the page sent it, the outputs
as priced, and the columns Haute works out from the server's own sums, whatever the page sent under their
names. A save without a price leaves its outputs and Haute's columns empty, but on a cancellation, which
has no price to wait for. The charges rest on the version being changed as it was read. A save made after
that version moved on is refused as out of date, so a charge never rests on one that has.

**An entry holds its amounts while its row's `total_charged` is filled**, and nothing else says so: every
save writes the row whole, an unpriced one empty. An amendment writes it whole with a new price, which
always fills it, and leaves it alone where the price is kept. A save that
passes the checks below always fills it, so every bound and actioned entry has it.

The version a change is priced from, `haute_previous`, is read from the store in one transaction: the
version's inputs and the term's charges, and for an MTA dated before another every version of the term.

*Checks.* A change and a quote are held to these beside those there are (Validation, above):

| Entry | Check |
|---|---|
| New quote, MTA | `full_term_premium` is Required, and so is `fee` on a new quote |
| MTA, cancellation | The rules the project gives `fee` |
| MTA | `effective_date`: Required, and the period. `rates_basis`: Required, and one of its two values. `premium_charged`: "Could not be worked out: type what it charges", but not where the pipeline left `full_term_premium` empty, which no charge typed stands in for |
| Cancellation | `effective_date`: Required, and the period unless from inception. `cancellation_reason`: Required. `premium_charged`, said as an MTA's, and `fee_charged`: "Could not be worked out: untick Refund fees" |
| Either change | `override_reason`: Required once the premium is typed over |

None of a cancellation's outputs or validations is checked. `validation_passed` says what the checks come
to. The view's copy makes the same.

*What each step needs:*

| Step | Rule |
|---|---|
| Mark final | The outputs held, beside what it needs of any quote |
| Bind | Refused while the quote holds no amounts from its last save: one marked final before Haute kept them, or saved since by a Haute that keeps none, which leaves the amounts of the save before. "ABC-1/1 holds no amounts from its last save: reopen it, then save it and mark it final again." The server's refusal alone says it: the page does not grey Bind for what no save leaves |
| Action | In date and passing its checks; an MTA priced on the running release; a cancellation needs no release's price |
| Amend | Prices what is typed and what is stored, each on its own rating date. The amounts are those of the new price, or, where that is kept, as they were |
| Undo | The amounts are kept |

*What the history keeps.* A save's row of `haute_activity`, and that of an amendment that gives the quote
a new price, holds in `charge`, JSON text, the Haute version
that did the sums, since a quote's own `haute_version` is that of its latest change, and what was worked
out: the rates chosen and their rating date, days and days left, the premium's old and new or why not,
Haute's own figure and what was typed over it, the reason, the fee, the term's charges, the total and the
notices as they were said then. Read back, its notices are worked out again from those amounts, so an entry opened
later says what the release running says and nothing one before it did. The history shows its total, and the override with the reason. The panel of a saved entry is drawn from
it, the other choice's total left out until the next pricing. It holds an MTA's lines in date order too, with
what it charged from each date. A refund of one dated before another goes by those: where they cannot be read
it holds no amounts, never all of its charge from its own date. The next MTA shows each entry's full-term
premiums from them too, blank where they cannot be read. The history outlives the release that wrote it,
so what a release does not know of a kept charge it passes over, a field added since has a default for those
kept without it (a saved copy of what the first release kept is read in the tests), and one it cannot read at
all is logged and shown as none.

*Projects and databases from before the table.* A project takes the table when it is opened, and is
written with it at its next save. A pipeline
fills nothing until a frame is connected, so its quotes save as drafts and are not marked final:
"transaction_details.Full-term premium needs a value". A hosted database gains the table and the columns
through the SQL the schema pane exports, and until it is run the app opens no quote, naming them. A policy
that holds no amounts, as one brought into the database with SQL can, takes an MTA, and a cancellation of
it asks for the refund to be typed.

#### Where a change is priced

One module makes the requests and the sums, given a way to price one request. Everything that prices a
change goes through it, so all of them charge alike:

| Where | What it does |
|---|---|
| The app's price route | Answers `charge` beside the tables: the premium's and the fee's amounts, the totals, what changed and the notices. For a new quote, its charges. A cancellation's `tables` are empty |
| The app's save | The same on the rates chosen, worked out again on the server. What the page shows is never saved: it sends the charges it shows (`shown_charge`) beside its tables, and the save says the price moved when any differs, as when only the old details' price did |
| Preview | `POST /api/workbench/price` runs each pricing on the pipeline open in the editor, as the app runs a release's, and answers the tables and `charge`. Preview prices every sample through it |
| A test quote | Its `input` holds `haute_previous`, and its `expected` a `haute_charge` of any of `premium_charged`, `fee_charged` and `total_charged`, each compared as any number is, within its tolerance. A cancellation's `expected` holds that alone |
| `haute app test`, and the test-quote run of a workbench project's CI | Price a change as above |
| `haute deploy`, `haute smoke` and `haute impact`, which send test quotes to an endpoint | Leave out an MTA or a cancellation, saying how many: "2 test quotes are MTAs or cancellations, which the endpoint does not price: left out". A new quote's expected outputs are compared without `haute_charge`. A folder holding nothing else is refused as an empty one is |
| The impact report on saved quotes | Compares the charges too |

*In the editor*, a Workbench Input on a sample that is a change gives the sample's own details, with
what the change is and its `rating_date`, and nothing of the version before. A cancellation's sample previews at the full term, as a
new quote on its details would.

*A deployed endpoint* answers `transaction_details` with the outputs the pipeline filled and its
`fee`, and works nothing out. It refuses `transaction_type` `mta` and `cancellation`, `haute_previous`, and a
request's `transaction_details` holding anything typed of a charge: "this endpoint prices new quotes; an MTA or a cancellation is priced by
the underwriter app". It never prices one as a new quote. Haute's own pricings say so to the reader, so a
caller cannot. Its schema does not hold `haute_previous`.

*A Show when* tests the six columns saying what the entry is and the project's own as any other table's,
and `full_term_premium` as any other output, on the price shown. It tests none of the seven inputs that
hold what an entry charges, as it tests no `validation_passed`: the fee is the pipeline's on a new quote,
and what an entry charges decides nothing that shows. The editor offers none of them, and one named in a
form's file is refused, naming it.

## Design rationale

- **A project setting, not an installed package.** Whether a project's quotes come through a
  workbench is a fact about the project, so it is recorded with the project's other facts in
  `haute.toml`, versioned and reviewed with them, and every clone of the project agrees. The
  workbench was first a separate package, Obverse, that Haute found through a Python
  entry-point group and never imported by name, so that installing the package was the whole
  switch; that made the switch a fact about a machine's environment rather than about the
  project, left Haute hosting a second React and a second stylesheet in shadow roots to share
  one page, and kept two copies of the kit the two toolbars were built from. One built-in
  workbench with one switch replaces it.
- **The form is a folder in the pipeline folder.** The pipeline's quote tables come from the
  form and the underwriter app ships it with the pipeline, so the form belongs with the
  pipeline, in its history, where a reviewer sees the schema change that changed the
  pipeline's ports. In the pipeline folder it is no special case: the seed, Commit's sweep
  of new files, the release and the CI triggers already take that folder whole. Haute
  reads it from disk on every request that needs it rather than caching it, so a hand edit
  and a branch switch each reach the next fetch without a restart or a stale copy.
- **Named files, as the pipeline's are.** The pipeline is a file of nodes and a settings
  file per node, named by the node; the form is an index and a file per table, per sheet
  and per component, named by the table, the sheet or the component, so a pull request's
  list of files says what changed and a commit message can name it. A component is named
  by the builder, as a node is, so its file says which component changed; a section is
  not, its title being only the builder's label, so it stays in its sheet's file.
- **Names, no ids.** A reviewer reads `br_rating.aop_deductible`, and a search finds every
  use of a column by its name. A fixed id beside each name would let a rename keep a
  column's saved values, but every file, release and quote would carry ids nobody reads,
  and a name typed by hand would need an id made up to match. So a table or column is its
  name: a rename is a removal and an addition, the store keeping the removed column with
  the values saved in it and the renamed one starting empty, and a database rename the
  analyst asks for is paired in the schema pane's Compare. A reference to a name the schema does not hold is
  kept, shown and refused before anything is priced, never matched to another column:
  after a merge, the analyst says what it meant.
- **Only what is set.** A column at its defaults is a name and a type; written out in full
  it is twenty lines nobody chose, and a reviewer skimming defaults misses the one setting
  that changed. What a file holds is what someone set.
- **Components apart from where they sit.** Where components sit is what the editor
  changes most and a reviewer reads least, and what a component shows and how it looks is
  what a reviewer reads most, so a sheet's file holds its sections and where each
  component sits, by name, and a component's file what it is: a pull request that only
  moves things lists only sheet files, and a component file's history is a history of
  what that component shows. How a component looks stays with it, read in context and
  changed on purpose. A component is placed by its name, which the builder gives it and
  which stays with it as it moves, so a hand edit to a sheet file lines up with the
  component files and a moved box says what it is. A number in its section, which
  version 1 of the folder keyed boxes by, changed as a component moved and said nothing
  of it. A component sits on one sheet: one shown on two would be changed on both by an
  edit made on one, and gain the editor a way to place it a second time and a choice of
  what deleting it does, for a need no form has shown. Two branches that each add a
  component under one name leave git a conflict in its file or, where the two files
  match, the component placed twice, which a read refuses, naming it.
- **A missing folder is a loss, not a new form.** A form does not go missing in the
  ordinary course of work; when it does, version history holds it, and a blank form in its
  place would invite a save that commits the loss. A new workbench comes from
  `haute init --workbench` alone.
- **Read per request, fail where it can be fixed.** The status and tables routes read
  `haute.toml` and the form each time. A bad `[workbench]` table or an invalid form
  answers 409 with what to fix, which the editor shows as a toast, and the pipeline editor goes
  on working; a server that refused to start would hide the pipeline for a typo in the
  workbench's settings.
- **One view host, natively.** The view is shown the way the extension host showed
  Obverse's: the pipeline editor stays mounted, so nothing it holds is lost, and only its
  keyboard and React Flow's document-level keys are fenced. A second React or a shadow root
  bought nothing once the view was Haute's own, so the host returned natively with it.
- **One revision rule.** The form's revision is the content hash of its folder's files,
  each path and its bytes, as the pipeline's manifest hashes its files, and a stale save
  answers the pipeline save's code, so the editor matches one refusal. The bytes are hashed
  rather than the parsed form, so a hand edit that changes only whitespace still counts as
  a change, and so does a file added to the folder or taken out: the view read other files,
  and a save over them must say so. The release and the quote store keep hashing the one
  compiled document they hold, as before, since a release ships one document.
- **The form's files on the ledger.** The form is captured through the pipeline save's own
  capture rather than a capture of its own, so one place decides what a save on the ledger
  means: no working branch, a missing identity, a failed capture. Commit's sweep takes
  tracked files and the pipeline folder's new ones, so a hand edit to the form reaches the
  milestone without the view's help.
- **One Save.** The form and the pipeline are one project on one ledger, so Save, Ctrl/Cmd+S
  and Commit save both, the same from either toolbar, and which view shows never decides
  what a save records. A pipeline saved alone would run on a form the view does not show,
  and its connections would follow tables the folder may no longer hold; one save, the
  form before the pipeline with the tables fetched afresh in between, records a pipeline
  that runs on the form it records and connects only to tables it has. The
  form is saved only when there is something to save, unsaved edits, so a save from the
  pipeline editor costs the form no request and no toast while it is as saved; a form
  file left uncaptured is captured as it is, never written again.
- **Commit on blur.** The schema editor's fields commit as Haute's editors commit, once
  per edit, so an undo step is an edit rather than a keystroke and no timer decides where
  one edit ends and the next begins.
- **A gesture is one step.** A drag replaces the form on each move without history, as
  the graph store's raw setters do for the canvas, and records the form as pressed once
  it is released, so undo reverses the whole drag, and a drag that changed nothing, held
  at a limit or brought back, records nothing and leaves redo standing; a burst of nudges
  is grouped the same way. An undo, a redo or another edit made during a drag finishes the
  drag first, so undo and redo never change direction: Ctrl+Z during a drag undoes the
  drag, and the release does nothing more.
- **One reorder.** The step editor's cards, a component's fields and the sheets' tabs are
  dragged into order through one hook, a row dropped on another put there, rather than a
  second drag model with markers of its own.
- **Priced once entered.** The sample and the app's quote are priced as soon as a value is
  entered, as a spreadsheet recalculates once a cell is entered: a text or number
  cell's value reaches the quote on Enter, Tab or leaving the cell, so a half-typed number
  is never priced and each entry is one undo step. There is no pause after it (until
  2 December 2026 there was one of 300ms, which let a run of entries price once): one
  pricing runs at a time, and entries made while it runs are priced once more after it, on
  the values as they are then. While a cell is being typed in, the sheets show the
  pipeline's answer for the values entered.
- **The form as it stands.** Pricing sends the server the unsaved form
  rather than reading the saved file, so a Collection shows the pipeline's answer for what
  is on the sheet now, as a rater's cell would.
- **The sample as it stands, the schema as saved.** The pipeline editor's reads send the
  sample the view holds, laid over the saved form, so a value typed on the sheets shows in
  every node's preview with no save to remember, as a rater's cell shows on every sheet
  that reads it, and the server stays without state of the view's: the sample travels with
  each request, as the graph the editor holds does. Only the sample travels: the
  pipeline's ports and connections follow the saved tables, so an unsaved table or column
  would reach a Workbench Input whose connections do not follow it yet. Saving on each
  value instead would put a step on the save ledger for every number typed and write the
  pipeline with it. Every other run reads the saved folder, so a save is still what changes
  what a job, a test quote or a release prices.
- **Test quotes priced as saved.** Pricing the sample sends the unsaved form, so
  the sheets answer what is typed now; test quotes are priced on the project as saved, as
  `haute app build` prices them in CI, through the scorer the app prices with, so a quote
  Preview shows unchanged is one CI shows unchanged, and Preview's row limit never
  cuts a kept answer short. A test quote replays its stored request rather than the sheets
  rebuilding it, so what is accepted is always the answer to the request kept beside it.
- **Preview prices as the app does, not as the canvas previews.** The canvas previews one
  step for a person looking at it: every step it works out is kept as a snapshot for the
  next preview to start from, and stands beside its columns and counts. A price has no use
  for any of that, and it was most of the time a pricing took, spent again on every value
  typed; and working the same pipeline out another way could leave a price differing from
  the app's in its last digit. Preview therefore runs the pipeline as the app's scorer runs
  a release: one quote in memory, answered through the same code. A lazy run cannot always
  say which step failed, since a value that will not convert is only found as the answer is
  read, so a pricing that fails, and only that one, is run again a step at a time, and the step
  that fails of the same is named. One that fails of something else there is not: a step run by
  itself works out every column, one no price needs among them. A price refused memory is run
  no second time, as it would be refused again.
- **What an MTA is worked out from is remembered, not priced as a batch.** An MTA dated before
  others needs the policy priced on many days, most of them as they were before the last value
  typed. One request holding every one of them as its rows would price them together, but a
  pipeline written for one quote may add up across whatever it is given, and every answer
  would then be wrong without saying so. Nor are two entries' requests taken for one when only
  the option differs: a request also says who made the entry and when, which a pipeline may
  price on.
- **One file a test quote, in deploy's shape.** A JSON file each, in the folder deploy's test
  quotes already use and the shape they already take, so git diffs and merges test quotes
  as text, a pull request shows an accepted change as the lines of `expected` it changes,
  and every reader (the panel, the build, deploy's check) reads one format; the first
  version's single SQLite file needed diff and merge drivers of its own.
- **Moved is reported, not failed.** In a workbench project a test quote whose prices moved
  is the change the pull request makes, for its reviewers to read in the report, so the
  build lists it and passes; a quote that cannot be priced is a broken pipeline, and fails.
- **One sheet, three sets of values.** The components draw a new quote, the sample and
  the app's quote through one set of values given to the sheet, rather than a body for
  each: what a cell holds, how it changes, what the last pricing gave and which cells are
  marked come from a new quote's defaults while building, from the form store in Preview and from the
  Preview store in the underwriter app, so a change to how a cell looks or a row is
  matched is made once.
- **Build is a new quote, Preview the quote.** Building draws the sheets as an
  underwriter first meets them, so a layout is judged on what a new quote shows, and the
  values an analyst keys in live in Preview, which draws the sheets as the app does. The
  sample is typed there because it is the quote Preview prices and the pipeline's previews
  run on: one set of values, saved with the form, rather than a sample and a second quote
  that lasts only while the editor is open.
- **A default starts a new quote, and is not typing.** A default is what a quote holds
  before the underwriter types, so it fills a new quote alone: the sample is a quote
  already typed, and a quote made from another carries that one's values. Counting a
  default as typing would price a new quote, and mark its required cells, before anyone
  touched it, so a quote holding only its defaults waits as a blank one does. A many-row
  table's rows are started by typing into them, and defaults for them would make a row of
  defaults alone a row priced, so its columns take none for now.
- **Priced as typed, never stopped by the rules.** The sample and the app's quote are
  priced once entered, so what the sheets show is always the pipeline's answer for
  what is entered on them and nothing needs pressing, and an underwriter's Save keeps the price the
  values settle on. A column's rules mark the cells that break them but never stop a
  pricing or a save: they, and the validations, stop Mark final alone. The one exception is the
  new quote's window, whose required columns of `quote_details` are an entry requirement
  of the quote's making alone: every save after keeps a quote its rules mark. Clear is gone: it emptied a quote
  at one press, after asking, and could not be undone. Preview's quote is the saved
  sample, so Reset starts it again as a new quote through the form's history instead:
  one undo step, so it asks nothing, and a new quote's defaults rather than nothing, as
  Build draws the sheets and an underwriter's New quote opens.
- **Rows matched as the server typed them.** A Table's output rows are matched through
  the typed sample the pricing answers with, not the text in the grid: the server leaves
  empty rows out and numbers the index as the grid does, so the filled grid rows are its
  typed rows in order, each keyed by its index's value, and an index value of a table of
  outputs alone that an input table lined up with it types as "$1,000" matches an output
  row holding 1000. An entry can hold a price for a row its sheets send nothing of: an MTA one of its
  policy that shows an unticked box alone, and a saved quote one whose fields a release since has
  taken off the form. In a Numbered table, whose
  rows are numbered as they stand, such a row takes the outputs of its number, unless a row the
  sheets sent has it, and a Chart counts it. So the panel's premium is never more than the rows shown
  add up to, for want of one that was priced.
- **A Chart is a picture of the sheets.** A Chart plots the values the components are
  given, the sample in Preview or the app's quote, with their price, rather than
  values of its own, so it shows what was typed and what it priced at together, its rows
  lined up as a Table's are and dimmed as its output cells are. Its fields are held and
  lined up as a Table's are, by table and column name, so a column renamed, retyped or
  removed reaches it as it reaches them, and its numbers take their columns' formats,
  since how a column shows is the column's; a value axis shared by columns of different
  formats can take none of them, so it shows compact numbers.
- **What shows is what is priced.** A hidden value the pipeline still received would price
  what the underwriter switched off unless the pipeline repeated every condition, and a
  quote ticked, filled and unticked again would price differently from one never ticked.
  Leaving hidden values out makes a quote what its sheets show, whatever order it was
  typed in; keeping them, rather than clearing them, means hiding a section and showing it
  again loses nothing: in the sample, and in the app's quote while it stays open, saved or
  not, each kept value on the row it was typed on, which a table keyed by an index typed or
  of values knows by its index, since a save answers such rows in the index's order, and
  any other table by its place, a row holding hidden values alone staying in its place
  though the save answers no row for it. The
  store keeps only what was priced, so a quote opened again starts a hidden cell
  at its default (decided 2026-11-05: what was typed is kept for the session, not in the
  database). The server leaves them out where it makes the quote, the one place
  the sample priced in Preview, the Workbench Input's sample and the app's quote all come
  from, and the view, which hides and shows as each value is typed, applies the same
  rules, the two held to one set of cases both test against.
- **What an entry is takes nothing off a policy.** Sheets can hide for what an entry is: a
  sheet of a new quote's own questions, shown while `transaction_type` is `quote`; a field
  shown by a tick the project adds to `transaction_details`, which every MTA starts with
  unticked; or one shown at one of an MTA's rates alone. Were their values left out as an
  unticked cover's are, any MTA would take them off the policy and charge for that with nothing
  typed, and the next entry would hold the policy without them. So an MTA's values are asked
  what they would show if every condition on which entry it is held, whichever would: hidden
  even so, its values switched it off; shown, the policy has it still, and the MTA holds, prices
  and stores it (decided 28 December 2026). Two were set
  aside. Leaving out a component by which columns its conditions test, since one Show when can
  test both what the entry is and what is typed. And asking what a draft of a new quote would show,
  which has no tick of the project's, nor an MTA's rates. Its total at the other rates is so what
  choosing them charges.
- **An MTA is its policy and what is typed on it.** The sheets are a view of a policy, and a form
  can change between its being sold and its being changed. A pipeline can price an empty box and an
  unticked one differently, gives a row for whatever row it is sent, and is asked for whatever the
  policy holds that the sheets no longer show. An MTA read off its sheets would so charge for what
  nobody touched, and the same MTAs would come to another total in another order, as the next one
  made would hold the policy as the first had left it. So an MTA is worked out as the version it
  changes with what was typed on it, once, for every use of it (decided 28 December 2026). Four were
  set aside. Correcting what the sheets send one difference at a time, an empty box, then a
  blank row, then a row that shows nothing: each way a form can change is another. Reading the
  policy as its sheets would send it too, so that both sides hold the same: ticking an empty box
  would then be charged from a price the policy was never sold at. Showing an empty box apart from
  an unticked one on the sheets: one ticked and unticked again would be charged for. And sending
  every hidden box as `false`: a quote would no longer be what its sheets show, and a hidden box
  opened again would have lost its default.
- **What an entry holds is not what its sheets send.** The two are one on a new quote, and part
  once a condition, or a release since, hides some of it. An Export read off the sheets lost a
  row they send nothing of, a cancellation or a second MTA made of an MTA in Preview lost what the
  MTA's hide, a Table's Rows, set again, took a row off the policy that showed an unticked box alone,
  an Import on an MTA asked for a field its policy held, and an MTA the pipeline had failed on such a
  row passed its checks. So whatever writes, changes, prices, trims, checks or looks something up by
  an entry goes by what it holds, which the server alone works out: the store's rows in the app, and
  in Preview what it priced, answered beside what the sheets sent, which only lines the outputs up
  with their rows, and in the cells a change of it opens with (decided 28 December 2026).
  Three were set aside. Answering with what was priced alone, and lining a sheet's rows up with it: a
  blank row for a value allowed since is on the sheets and not in it, so every Table and Chart
  would have to tell which rows are missing. Working out in the browser what a change holds, or the
  cells it opens with: the rule would be kept twice. And giving an Import the sheets beside what was
  priced: it would choose between them, as each of those did.
- **A price's answer does not say which rows were priced.** It leaves out a row the pipeline gave
  nothing (*Each output row on its input row*, above), so a page that checked the rows answered passed
  an MTA whose policy holds one its sheets show nothing of and the pipeline never passed. A price, and
  a quote read back, say which rows of a Numbered table were priced beside the answer (decided 28
  December 2026). Set aside: answering such a row by its number alone. A Table of output columns alone
  would draw a line for it, and a condition on every row of the answer would fail, on any quote. And
  sending the app's page all that was priced, which is the quote again for a list of numbers.
- **The price decides what shows, never what is priced.** A section of referral reasons
  matters only once the price gives some, but the price is made of what the sheets show:
  letting it hide what takes values would make what is priced depend on its own price. So
  what takes values is decided from the inputs alone, and the price only hides what takes
  nothing typed, after, where hiding changes nothing priced.
- **Decided at once, by hiding.** Conditions test the values as typed, except that a
  condition on a column no component that shows has, or tested against such a field,
  never holds, so hiding only ever hides more: starting from everything shown and hiding until nothing changes gives one answer
  whatever the order of the sheets and components, a chain of conditions (a sheet shown by
  a box on a sheet shown by another box) is followed without being written twice, and no
  value the underwriter cannot see decides what they see.
- **One level of groups, all or any.** A group in the Show when says each mix of all and
  any a sheet asks for, a cover and either of two extras or either of two covers each
  with its own, since a test's opposite stands in for a "not"; a deeper tree would say
  nothing more and be harder to read and to lay out in the panel. Neither takes "none of
  these": a condition fails once its column hides, so "none" could come to hold as hiding
  went on and show something again, and hiding has to only ever hide more.
- **Hiding, never reading a hidden value as empty.** Reading a hidden value as empty in
  the form's dependency order would allow "none of", "at most", "exactly" and "not" over a
  group, but let that order decide what shows; the rounds stay (decided 2026-10-20). Rules
  named once and used by many sheets were offered then and not taken, nor were a Table's
  cells shown row by row through "this row" tests, offered again on 2026-10-22.
- **At least, never at most.** "At least 2 of these" says two or three of three boxes
  without writing out every pair as a group of its own. Neither takes "at most" or
  "exactly", for the reason neither takes "none": hiding a column makes fewer conditions
  hold, so "at most 1" could come to hold as hiding went on.
- **A list's rows are its typed rows.** A condition on a many-row table counts each row
  with anything typed in it, whatever the sheets hide, because counting only what shows
  would let hiding a column drop a row, so that every row left passes or the count falls
  under a limit, and show something again. Only a row typed into a Table that hides, while
  its table is on another that shows, counts without showing, which a table's rows,
  inserted and deleted in every table a grid shows at once, rarely come to. Every row
  needs at least one row, as nothing typed decides nothing: a list nobody has filled
  shows no section waiting on all of it.
- **A row's tests together.** A condition on a list's rows takes every test a row must pass
  at once, since two conditions in any row can be met by two different rows: the EQ peril
  is included only when one row holds both the peril and its cover ticked. Counting and
  totalling the rows that pass says the rest, at least two perils included or the
  jobsites' costs above a figure, where the number of a table's rows alone says nothing of
  a table whose index gives a row for each value, as every one of those is typed.
- **A Chart takes nothing.** A quote holds what can be typed into the sheets that show, so
  a column counts for Shown when only on the components it is typed into. Were a Chart's
  columns to count, a Chart that plots a section's values would keep them in the quote
  after the underwriter switched the section off, and a condition could hold on a box
  nobody can tick.
- **Drawn as Explore draws.** A Chart draws through the ECharts runtime Explore's charts
  load, in SVG with their theme, decals and reduced motion, and only once a sheet shows a
  Chart, so the editor pays nothing for charts until then; it builds its own options,
  since it plots a sheet's values rather than a pivot's result. The runtime registers Pie
  beside Bar and Line for it.
- **A Heading names a section.** A section of a sheet is often several components, the
  cover's details in a Collection beside its schedule in a Table, so the name above them is
  a component of its own rather than one of their titles, placed, hidden and shown as they
  are, so a section's heading can hide with it. It is drawn as text on the sheet, not in a
  frame, so it reads as the sheet's structure rather than something to fill in, and it
  takes one of three sizes, a title, a heading and a label, and one of three alignments,
  rather than a free font size or position of its text, so the sheets look alike however
  many hands lay them out. Its description is the line a section often needs under its
  name, what to enter there or what it covers, kept with the name so the two move, align
  and hide together; it is the Heading's, never a heading of its own, so a Heading without
  text is a problem whatever its description says. A section's own title is the builder's,
  for its bar and its panel; what the underwriter reads at its top is a Heading in it,
  which hides with it. A section the underwriter can close is the exception: its title
  and description are on the bar the underwriter presses, so a Heading at its top would
  say them twice.
- **Sections close up, components keep their place.** A component hidden in the middle of
  a freely laid out sheet leaves a hole. Working out from free positions what may close up
  fails somewhere in every rule tried: a hole stays beside a tall component that still
  shows, a component moves because of what hid in another column, or the reading order
  changes. Other free canvases show the same: Retool and Appsmith close up a hidden
  component column by column, and components laid side by side drift apart, while
  Grafana refuses show/hide rules on its free layout to avoid the gaps. A section is a
  strip the builder draws across the whole sheet, so closing one moves everything under it
  by the same amount: rows stay aligned, the reading order stays and nothing comes to
  overlap, and the underwriter never sees a layout the builder did not make. One Show when
  on a section hides its heading, its fields and its chart together, rather than the same
  conditions written on each. A hidden component keeps its place within its section, which
  suits one beside another that stays; the builder gives what should close up a section of
  its own. A section is added from the palette like any component and dropped where it
  should start, its line never cutting through a component, so cutting an existing sheet
  into sections is one drag per cut, and it is named, selected, moved and sized on the
  sheet itself, by its bar and its handle, not by controls beside the sheet. A component
  moved stays inside its section, so a move never lays one across a border or moves a
  border; a component that grows, resized, pushes its section's border down, and a section
  never shrinks of its own accord. While building, every section keeps its place under its
  bar, faded while hidden, so it can be edited; Preview stacks those that show, with no
  bars.
- **Sections collapse and close up; Tables and Collections collapse in place.**
  Underwriters found the sheets busy: many tables are filled for some risks only, and
  some seldom at all. Show when hides what a value already says does not apply; what may
  apply but is seldom filled has no value to decide it, so the underwriter closes and
  opens it. Only a section closes up the space it leaves, for the reason it is what
  closes up under Show when: closing up the height a component leaves is the free-canvas
  inference set aside above. A Table or a Collection collapses to its title row with the
  space under it kept, which tidies the sheet without moving anything else on it; one
  that should close up as well is given a collapsing section of its own. Closing changes
  what is drawn, never what is priced, which keeps it apart from Show when: a closed
  section's values are priced as typed, so its bar counts what has changed from a new
  quote and marks a broken rule, and one that starts closed opens of itself once
  something in it changes, so nothing the underwriter changed is out of sight unless they
  closed it. A change is counted against what a new quote starts with, not against
  blank, so a default unticked or cleared opens the section too, where the pricing's
  count of typing (`quoteTyped`) would see nothing typed. It stays open once opened,
  changed back or not, so clearing the last value never closes the section under the
  underwriter's pointer. The bar sits above the section's components rather than over them, so their
  places are the same open, in Build and in Preview.
- **Fields close up within their component.** A field that applies only while a box is
  ticked, such as the four earthquake fields of a building's rating under its earthquake
  box, would otherwise need a section of its own for each such box, a dozen for one table.
  A Collection already flows its fields through its columns and a Table lays its columns
  side by side, so a field that hides is one fewer in that flow, and closing it up moves
  only the fields after it within the same component, in their order: nothing outside the
  component moves, and nothing overlaps. The component keeps its size, so a section's
  layout stays as the builder made it. A field's conditions are written as a component's
  are and decided in the same rounds, so a field hiding only ever hides more, and a value
  only hidden fields take is left out of the quote as one only hidden components take is.
  The conditions that apply are a whole column's: a Table's cell does not hide row by row
  by its own row's values.
- **Nothing moves under the underwriter.** A section that opens or closes moves what is
  under it while the underwriter works. A text cell commits as it is left, and pressing a
  tick box or a button leaves it, so the commit could move the press's target between
  press and release and the browser would drop the click: the layout holds while the
  pointer is pressed. A section opening or closing above the place being worked on would
  move it off the screen, and the browser's own scroll anchoring does nothing for
  components placed by position, so the view scrolls by as much itself. Neither animates,
  as a target moving under the pointer is easier to miss.
- **Read as laid out.** A screen reader reads the sheet, and Tab moves through its
  components and cells, in the order the page holds them, while a builder adds components
  in whatever order the work goes. Holding them in the order they sit, section by section,
  then row by row and left to right along each row, as other canvas builders order theirs,
  means a Heading placed
  above a section is read before it and an underwriter tabbing through a quote moves down
  the sheet. Rows rather than a strict top-to-bottom sort, because components laid side by
  side are rarely snapped to one top: a Table a grid step higher than the Collection to its
  left would otherwise be read first. Which component is drawn over another where two
  overlap stays the form's order, the order they were added in but for a copy, just over
  its original, set apart from the reading order, so laying a sheet out never changes what
  covers what.
- **Problems, not refusals.** A condition is written against the schema, which changes
  under it as columns are retyped, given other allowed values or their table moved between
  one row and many, so a condition that no longer fits is reported where it is, as a field
  showing a table of the other kind is, and never holds until it is fixed, rather than
  refusing the form or quietly dropping the condition and showing what it hid. Removing a
  column is the one change that takes its conditions with it, as it takes its fields,
  after the schema editor has asked, and a group it empties, which would hold nothing to
  test, goes too.
- **The view's state is the view's.** Which sheet shows and which of the view's own
  sections (the sheets, the schema or Preview), the selection (a component, a sheet's
  section or the sheet's own panel), the zoom and the panel's width are neither saved with
  the form nor undone with it: they live in a store of their own, read against the form, so
  a sheet, a section or a component that disappears from the form is simply no longer the
  one showing or selected.
- **Canonical only.** The form has one shape. A field is always written, so a file never says
  one thing by presence and another by absence, and an unknown field is refused by name rather
  than carried or dropped; nothing migrates an older spelling, as the repository's
  canonical-only policy requires.
- **A type of its own.** A Quote Input whose tables the workbench supplied did a different job
  from one whose tables are built in its panel, yet both read the same in the pipeline file and
  the editor branched on the difference everywhere. The Workbench Input says in the pipeline
  file where its tables come from, and the Quote Input keeps one job.
- **Read as what they are.** A Quote Input's request is a JSON document, read through its
  tables' paths by the Quote Input's reader; a Workbench Input's is the workbench's tables,
  read as dataframes with no path, by a few rules a pricing analyst can hold in their head.
  The two share one decision, that either is the request input, and nothing else: the Quote
  Input's reader stays its own, the workbench's tables carry nothing derived, and a test
  reports a check that names the Quote Input alone where it means a request input.
- **Haute works out a charge, not the pipeline.** A pipeline once read the version of the policy before,
  behind a setting, and worked out the days left, the refund and the fee itself. Every project built the
  same arithmetic, and a slip in it mis-prices without saying so. Decided with the owner on 23 December
  2026, who wanted an MTA to be a transaction as any other is, in a table of the schema with standard
  fields a project adds to.
- **When cover ends is one setting of the form** (decided with the owner on 26 December 2026). Practice
  differs by market: an American policy runs from 12:01 a.m. to 12:01 a.m., so its expiry date is the
  first day not covered, while a London one is written with both days inclusive. A year typed as each
  market types it is 365 days only where the count follows it. A project sells on one basis, so it is a
  setting of the project and not a detail of each quote, which every underwriter would have to get
  right. It is not kept with each policy: a project chooses it before its first is bound, and the days
  a charge was made on stay in the history.
- **Archiving a quote frees its reference** (decided with the owner on 26 December 2026). What a
  reference must not do is stand for two quotes in use. A quote keyed wrongly, or opened the wrong
  way, is archived and made again under the reference the business knows it by, so nothing has to edit
  a reference, which links, exports and other systems hold. The new quote takes the next option, never
  an archived one's, so an option names one quote for good and the archived one's rows and history
  stay as they were. A declined or a not taken up quote was offered or considered, and keeps its
  reference until someone archives it.
- **What is made with Renew is a renewal** (decided with the owner on 26 December 2026). It names the
  policy it renews, so unticking `is_renewal` on it would contradict the link beside it. New business
  opened with Renew by mistake is archived and made again with New quote, under the same reference.
  A renewal of a policy the app doesn't hold is a new quote, which the underwriter ticks.
- **Amending a final quote keeps it final** (decided with the owner on 26 December 2026). Reopen was
  the only way to put an address right on a quote already sent, so it went back to draft, to be
  priced and marked final again, for a change that moved nothing. Amend and Reopen part by what the
  quote is meanwhile: an amendment is one change, made whole or not at all to a quote that stays the
  final quotation, and Reopen takes it back to draft to be worked on. What a final quote was held to
  goes on holding of it, so an amendment that would fail a validation is refused there. On a bound
  quote it is confirmed with a reason, as the policy is sold whatever it now fails.
- **A bound quote is amended for some days, and changed by MTA after** (decided with the owner on
  26 December 2026). An amendment puts right what was typed wrong, which comes to light soon after
  the policy is sold; any change after that is one of the policy, with a day of its own and an entry
  that says it was made. How soon differs by business, so the days are a setting of the project, and
  it is on `transaction_type`, as it says when a change is an MTA. An MTA takes no amendment: it is a
  change of the policy already, which another changes or an Undo takes back. A change of the policy
  from a day is an MTA from the day the quote is bound, so the days hold back no MTA.
- **An amendment can change the premium** (decided with the owner on 26 December 2026, in place of an
  Amend that only changed details). A policy bound at the wrong limit was bound at the wrong premium
  too, and an MTA of it would say that it changed on a day when it never had. The premium is still
  never changed unasked: rates move between the day a quote is priced and the day it is amended, so
  the quote is priced as amended and as stored, and one whose changes move nothing keeps the premium
  that was agreed. Set aside: pricing it once, which asks about the premium on every address
  put right after the rates moved, until nobody reads the question; asking without a live price,
  which shows what a change comes to only once it is applied; and an answer the server signs, under a
  secret of its own process, in place of a digest, which kept an editor from forging an agreement to
  what they could have agreed to, and asked again after every restart.
- **An entry's steps are rows of its page, read from its history** (asked for by the owner on
  26 December 2026, to follow a quote's history). The store still holds an entry once, as it
  stands. Rows of the tables for each step would make every query of a project's data choose among
  them, and an option made at each would move a quote's own address and what an MTA of it was made
  from. The history already keeps each step, and what each save charged, so the rows need nothing
  more kept, and a quote made before they were shown has them too. What it doesn't keep is the rest
  of what an entry held at each, so a row it has moved on from can't be opened.
- **One premium and one fee, and no more** (decided 24 December 2026). A project could first add amounts
  of its own, each saying how it was charged, on which entries and whether the total counted it. Haute
  then made two columns for each, held rules on their names, kept which fields each total was made of,
  and asked for every refund to be typed once a field had changed since the policy was bound. Everything
  charged is either part used, which is the premium, or charged once, which is the fee, so two amounts do
  the sums of any number. What is lost is Haute's own split of an MTA's charge or a refund between the
  premium and a levy inside it, and between two fees. The owner chose the simpler set, as an
  underwriter can type over a special case.
- **A table of amounts, in Haute's own names.** Ticking Premium on a column of the project's own was set
  aside: its name differs from project to project, so no one query or screen could name it, and fees
  needed more ticks. So was a row for each amount in place of a column: the pipeline would fill a
  many-row table, and every line of a report would join it.
- **One fee, filled by what the entry is** (decided 24 December 2026). Haute first had three:
  `policy_fee`, `mta_fee` and `cancellation_fee`, each empty on every entry but its own kind. They were
  kept apart so that a pipeline taking no notice of `transaction_type` would not charge its
  new-business fee on every MTA. That is stopped without them: what the pipeline answers for `fee`
  is read on a new quote or a renewal alone. So the kind of entry says whose fee it is, three
  columns do the work of nine, and a query adds up one `fee_charged`.
- **Fees are no part of the difference.** Worked out as a difference of old and new they would cancel
  out, as both are priced as an MTA.
- **Two amounts and no premium in force.** The charges and their dates give the same refund, and a third
  amount had to be rounded, and an override put back to a full term, to keep it.
- **One rate basis for a whole MTA, chosen by the underwriter.** Re-rating the whole policy on the
  effective date's rates and charging the difference has the customer pay a rate rise on cover already
  bought: 1,800 in the second row of the worked examples, where the tug costs 1,320. Pricing what is taken
  off and what is added apart, or a rating date for each row, puts a few cases right and makes every
  product harder. The overrides cover those.
- **An MTA dated before another moves what the later one charges, and makes nothing again** (asked for by
  the owner on 27 December 2026). Some policy systems take the later MTA off and issue it again behind the new
  one, so that each entry holds the policy from its own day. A policy would gain two entries nobody
  made for each later MTA, and the insured papers for a change they already have. What has to come out right is the
  premium, and the difference it makes to each later charge does that on the one entry. Set aside too: an id
  on every row, to follow it from version to version, as rows are matched by what they hold and the few that cannot be
  are said; and pricing the policy as it stands from the earlier date, which charges what a later MTA added
  for days before it.
- **What each change adds is not shown** (asked for by the owner on 27 December 2026). An MTA dated before
  another once listed under its premium what it added by itself and to each later MTA. The policy's totals
  from each date say what is charged, and an insured or a broker can check it by them.
- **No rules for a kind of amount**, such as a tax's or a commission's. They differ by country and change,
  and Haute knows only how an amount is charged.
- **Read from the form folder, not copied.** A Workbench Input and a Workbench Output once
  kept copies of the tables in their configs, and the Input a copy of the sample, so that
  runs, tests, generated code and deploy never read the form; the editor kept the copies
  current and deploy held them to the form. Every schema change then showed twice in a pull
  request, and a copy out of step was a failure that existed only because there was a copy.
  The reason for the copies went once the form was a folder in the pipeline folder,
  versioned with the pipeline file and read by deploy anyway, so the nodes read the folder
  wherever the pipeline runs from its source (decided 2026-10-28): the schema gives the
  ports and the request's shape, and the sample is made as the sheets make a quote, its
  hidden values and preset rows as they give them, never its typed rows read raw. A
  deployed pipeline and a release run from a bundle, which carries the tables they were
  built with, so nothing deployed reads a folder. The tables and sample a node runs on are
  in its cache key, so no cached result outlives them, while the pipeline's own revision,
  which its saves are checked against, stays its own files: a form saved, edited by hand or
  switched with a branch reaches the editor as the form's own change does, and saving the
  form never makes the pipeline's save that follows it stale.
- **The workbench's sample, not a file.** Quotes keyed in through a workbench leave no sample
  file, and the workbench is where the quote's tables are laid out, so it is where a pricing
  analyst types the quote previews run on. Read from the form folder like the tables, it is
  the quote Preview shows and prices, saved with the form; read as a request is, it gives
  the rows a request would; read whole, every reader finds the same misfit, and resolving
  points, which reads only the tables, never does. A table it gives no rows is one row of
  nulls rather than none, so every node's expressions still run on a row and its preview
  shows one. Deploy takes the request's shape from the tables, as a deployed pipeline never
  sees the sample.
- **Connections follow names.** The form may reorder or replace its tables wholesale, so a
  table's position says nothing about which table it is, and matching by position would
  quietly reconnect a downstream input to another table. A table's name is also its key in
  the request and the response.
- **One table, two blocks.** An equipment schedule and the premium of each item were two
  tables, an input and an output keyed alike, so the store kept them apart and a report
  joined them on a key the underwriter typed, which nothing held unique or filled: a key
  typed twice doubled the rows the join gave and a blank one lost its row. A table holds
  inputs and outputs instead, the store keeps each item and its price in one row, and the
  sheets line them up without a join. The pipeline still sees two tables, since it reads
  the inputs and fills the outputs, under ports of their own names: one name for both
  would put the node filling the outputs, named as is usual after what it fills, under the
  input's name. A row's key is its index: numbered, filled and unique by construction; of
  values, a coverage table keyed by its coverage, which survives a refresh that reorders
  the values; or typed, which the sheets hold filled and unique before a quote is priced
  or saved. An output row the pricing gives on no row typed, or twice, has nowhere to
  go in that one row, so it fails the pricing rather than being dropped; a row the pricing
  leaves out is empty, as a row typed since the price is. A table of outputs alone is keyed
  by its index too, since its rows are the pricing's: numbered in the pricing's order, or
  given by the pricing, as a breakdown of a premium by peril is. The store's primary key
  is the identity with the index, whatever its kind: a Text index is held to 255
  characters, as unbounded text keys no table on SQL Server.
- **One index, three ways to fill it.** A many-row table's rows were numbered twice, by
  the index the sheets number and by a column of the store's own (`quote_row`, then
  `table_index`) holding the same number, so two columns said one thing and only one could
  be named; a table with a row for each value of a params file had a third, the column
  giving its rows, marked as its key beside an index it did not need, and a table of
  outputs alone marked keys of its own. Every many-row table now has one index,
  `table_index` until renamed so its name says what the rows are (`item_number`, `peril`,
  `location_name`), and nothing else is a key: the quote's identity keys every table and
  the index a many-row one, so none can be left off; the schema editor outlines their
  name cells in light blue without a key toggle. The index is
  numbered by Haute, takes a row for each value of a params file's column, or is typed by
  the underwriter, as a schedule of locations named by the broker is, which the sheets
  hold filled and unique as no column marked a key ever was. An input table's index is
  among its inputs and a table of outputs alone's among its outputs, so no table needs a
  column of the store's own, and the store keys the rows by it under the project's name
  for it, so the column a report reads is the one the editor shows; renaming it renames
  the store's column, a rename the store's SQL carries. An index is an Integer or Text, as
  a decimal or a date rounds or reformats into another value and true or false gives two
  rows; numbered Text still holds the numbers, ordered as numbers, so "10" follows "9".
  Haute had no users when this changed, so a store made under the store's own column is
  not carried over: its owners re-key it by hand. The store's key, the quote's identity with the index, is the
  one a run of many quotes at once would match its rows on, so pricing a portfolio later
  needs no change of the tables; a store holds each quote as last saved, never its earlier
  versions.
- **The tables are the form's, not the history's.** Fetches can settle out of order, so only
  the newest publishes, and graph edits, undo and redo never start one. Nothing of the
  tables is in the graph, so the history never holds them and an undo never puts back
  tables the form no longer has; a connection the history puts back to a table that has
  gone is removed again, as it was when the table went.
- **Preview's drawing, the app's data.** Preview already shows the sheets as an
  underwriter uses them: nothing selected or moved, the tabs read-only, no section bars.
  The app mounts the same components over the same stores, which it fills from its own
  routes, its quote in the sample's place, priced as it is typed as the sample is, so what
  an analyst sees in Preview is what an underwriter sees, and the builder's palette,
  toolbar, schema editor, panels and shortcuts are never mounted.
- **One release.** The form, the sheets and the pipeline ship in one release, so form
  v12 prices on pipeline v12 by construction, and a page that holds another release's
  form is refused rather than priced on a contract it was not drawn for.
- **The form's own tables.** Analysts read the quotes underwriters save for their own
  reporting, so a quote's data is the form's tables in the user's database, typed as the
  schema says and joined on the quote's identity, rather than a schema of Haute's holding
  JSON a report would have to parse. A quote is its current state: a save replaces its rows,
  no revision is kept, and what happened to it is the activity log, so a copy of an offer is
  kept by making an alternative of the quote.
- **One store across every environment.** A quote saved by `haute app serve` in `dev` and
  one saved by a hosted app in `staging` or `prod` go through the same code and the same
  catalogue check; only where the connection is read from differs (`connections.toml` and
  `.env` on the analyst's machine, `HAUTE_ENVIRONMENT` and `HAUTE_STORE_*` on a host).
  SQLAlchemy Core, which MLflow already installs with Haute, speaks to SQLite and the server
  engines alike.
- **Database tables are their owners'.** The people who own a project's databases (`dev`,
  `staging` and `prod` alike) change the store's tables in SQL, as they change every other
  table they own, and neither `haute app serve` nor CI changes them automatically. A planner
  that changed tables itself, recording their shape in a `haute_store` table of its own, was
  taken out: a change made in SQL left its record behind, so the app refused tables the
  change had put right; it could not convert a column's values, so a column holding values
  could not change type and keep them; and its record named the environment, so a copy of
  prod's tables could not serve test. Instead, the schema's pane compares the form with any
  configured environment's live catalogue, writes the migration SQL from the live tables as
  they are (with quote counts on affected columns and tables), and the app's gate checks the
  tables it finds, which is all the app needs: that each table and column it reads and writes
  is there as it reads and writes it. An app whose store does not fit stays up rather than
  refusing to start, so the tables put right are used with no new image. At first such an
  app closed its whole page, opening no quote and listing none; reversed on 23 November
  2026, since an analyst running `haute app serve` on a database they could not reach yet,
  or whose tables lagged the form, could not see the app at all: the page always opens, each
  use of the store is checked for the tables it uses, so the list is read while a table only
  a quote reads differs, and a refusal names each table and column that does not fit by its
  label and name. Nothing is keyed or priced that could not be saved still: a quote the store
  cannot take is neither made, opened nor priced.
- **The dev app is deployed by CI, by hand, with credentials of its own.** Decided with the
  owner on 7 December 2026, for a client whose analysts' computers have no uv. Publishing to
  dev from the analyst's computer was set aside: an image's build locks its dependencies with
  uv, builds with Docker or asks the registry to build, and rolls out signed in to Azure with
  rights on the app and the registry, each of which a company's computers and IT may refuse,
  and the first client's refuse uv. CI holds all of them already and publishes staging with
  them, so dev is one more stage of the same commands. It runs by hand because several
  branches and pull requests are open at once and one dev app shows one of them: a stage on
  every push would put each over the others. Its credentials are its own because a branch's
  pipeline runs that branch's workflow file, which anyone who pushes a branch can change: had
  it staging's or production's, they could not be held to the default branch, and any branch
  could roll those apps out. Turned on by filling in the
  table IT's other apps are named in, with no question at `haute init` and no workflow
  written again (the owner, the same day): the workflows hold the dev stage with a dev app or
  without one, and it fails when run without one. On Azure DevOps, which checks a run's
  service connections as it is queued, the stage is in a run only when the box asking for it
  is ticked, so a project with no dev connection fails only that run.
- **A row a policy, and its entries on its page.** Decided with the owner on 22 December
  2026. The list held every option, MTA and cancellation as a row of its own, with nowhere
  that showed a policy whole, and underwriters work on each other's policies more than on a
  list of their own, so it lists each reference once and opens on everyone's. What an
  underwriter still has to do is said on the row and is what My work is, since who a bound
  entry is with asks nothing of them.
- **How a quote ended is a stage of it.** Decided with the owner on 23 December 2026, who wanted
  Declined and Not taken up, the same in every project. A column of its own for the outcome was
  set aside: it and the stage could disagree, and every rule that goes by stage would have to
  read both. So was an Undo back to final, as Reopen is there already and the menu is long. A list
  of reasons to pick from, closing every option of a quote at once and closing one by itself some
  days on each wait until they are asked for.
- **A renewal's term is a number under its reference.** The owner wanted a renewal to keep
  the policy's reference or take a new one, asked each time. Kept, two bound options stand
  under one reference, so which period each entry is of is held in a column: `is_renewal`
  says only that a quote is a renewal of something, ticked by hand on one from another
  platform too, and an entry's dates can be wrong until it is bound.
- **The rules gate final, never a save.** An underwriter saves whenever they like, a draft
  with any field empty or out of its range; only a value the store cannot hold as its
  column's type refuses a save, since writing it would lose it. The rules are what a quote
  needs before it is offered, so Mark final checks them, Required on inputs and outputs
  alike, a range and allowed values with it, and what later work gates behind final,
  exports first, never sees a quote breaking one. A rule on an input the sheets hide for
  the quote is not checked: nobody could put it right (decided 2026-11-25).
- **A validation is a column the pipeline fills.** A project's own conditions on a quote
  (a premium above its minimum, a schedule within the line) are True/false outputs marked
  Validation, not conditions written on the form. The pipeline is where an analyst
  already writes a quote's logic, with every step it has, so a validation can test
  anything a price can depend on; there is one evaluator, the pipeline, where conditions
  on the form would need a second kept alike in Python and the browser; and the answer is
  stored with the quote as any output is, so a final quote records what it passed, a test
  quote covers it and an export can show it. The cost is a column and a step for even a
  simple rule. Null fails with false, so a pipeline that does not fill a validation stops
  the quote instead of letting it through. There is no warning an underwriter may pass
  over yet: every check stops Mark final (decided 2026-11-25; warnings are `WB-78`).
- **Validation is shown before it is asked.** Mark final's refusal alone would tell an
  underwriter what a quote lacks only once they asked, one press at a time. The toolbar's
  button says it as the quote is typed, red or green, and lists what fails alone: what
  passes asks nothing of the underwriter (decided 2026-11-25). It is worked out in the browser, since Preview prices the
  sample on the pipeline open in the editor and the app its own release, and neither
  answer holds the values typed as the server would store them; the server's check at
  Mark final is the one that counts, and one set of cases holds the two alike.
- **What the pipeline sees never moves under a price.** The details the app changes over a
  quote's life (its stage, who it is with, whether archived, who changed it last and on which
  Haute) never reach the pipeline, so assigning or archiving a quote leaves its stored price
  the one its stored inputs give.
- **The response's tables, filled by name.** The workbench defines what a priced quote fills
  in as it defines the quote, so the pipeline's part is to connect to each table a frame that
  holds its columns under the schema's names and types. Matching names exactly leaves the
  schema the one place a column is named. A column missing or of the wrong type, and a table
  not connected yet, are visible in the panel and as nulls in the preview rather than stopping
  every run while the pipeline is being built; a report of them is later work.
- **Tables, not a document.** The workbench's outputs are tables, and a pricing analyst
  checks them as tables, so the node's result is its tables and its preview a dataframe per
  table, as a Workbench Input's is per input table. The response document is how the tables
  travel in a request's answer, so it is built where the pipeline answers one, and the
  outputs are matched to the inputs' rows there, where both are at hand, rather than in a
  node that sees only the frames connected to it.
- **The tables are the response.** A Workbench Output's response is its tables under their
  schema names, as a quote holds its tables, built where the pipeline answers a request and rendered
  as a Quote Response's is; nothing is placed at a path, so the response has exactly the
  tables' shape and deploy serves it unchanged.
- **One quote per request.** A workbench prices one quote at a time, so a Workbench Output
  answers one, and a one-row table with other than one row fails rather than joining rows
  by position. Its tables' rows carry the quote's reference and option, which say whose
  they are once rows of many quotes are put together: the app's kept quotes, exports and
  any pricing of a book of quotes again.
- **Ports are the tables, inputs are the nodes.** Every node receives a frame under its
  source's name, and codegen, parsing, projection and tracing rely on it, so the table a frame
  fills is the connection's target port, as an Edge Join's role is, rather than its input
  name. The price is that a node fills one table.
- **Buttons laid out before they run.** Where an Import or an Export sits, what it says
  and which tables and columns it touches are the sheets' design, decided with them and
  kept in the form beside the schema whose names they hold, so a rename changes them and a
  removal takes them away as it takes a field; how they run (the route, the drivers and
  the credentials) is decided on that shape (An Import run on the server, and An Excel
  workbook of cells, below). They are two
  kinds rather than one Button with an action, or one per format: an Import names one
  input table and where its inputs come from, an Export the tables it writes, and a
  format is a choice within either, changed without laying the button out again. A
  connection is a name the environment resolves, never a credential, as a Data Input's
  is. A button that cannot run is drawn disabled, rather than hidden, so a sheet is laid
  out as it will be used.
- **An Import run on the server, declared, its rows landing as typing.** An Import is
  settings, never code, so the form a release carries runs nothing an analyst wrote in
  the underwriter's session, and its query is held to one read. It runs on the server
  under the server's identity, never the underwriter's: no credential reaches the browser,
  and the hosted app reaches a source as a service does, one variable set per connection
  by whoever hosts it, rather than through each underwriter's own permissions, which a
  pricing session cannot hold or delegate. Its rows land on the sheets as typed values do,
  priced as typing is and marked where they break a rule, rather than priced on the
  server: pricing stays the pure function of the sheets' values it is, so a quote priced
  again from its kept values gives the same price whether or not a source has changed
  since. It runs in Preview and the app, never while building, since building holds no
  quote to fill. A source's own failure is the analyst's to read in the editor and an
  incident in the hosted app, as a failed pricing is, since an underwriter can do nothing
  with a driver's words and they may name a server. The cap of 10,000 rows is the
  request's own limit on a table, so an Import never fills a quote that cannot be saved.
- **An Excel workbook of cells, made by Haute, run in Preview first.** A workbook a
  system reads, or a person checks, at fixed cells is the first export WB-11 takes on:
  each field written where its reader looks for it. Haute makes the workbook, so nothing
  but the form is kept for it; a template, the analyst's styled workbook filled in place,
  is a later slice, and the cells it fills are given the same way. Its own `format`,
  `excel_cells`, rather than a layout of `excel`, keeps every target holding only the
  settings it uses: a workbook of cells has no raw or formatted values, nor the Export's
  tables, and each block heads its own columns. The server writes it (openpyxl, a direct dependency, which a template will
  also need), so the app's run, the next slice, writes the same file from a kept quote.
  Preview sends what its last pricing gave, so a workbook holds the values the sheets
  show beside it; the server types the sample again from the form and refuses the export
  when that sample is not the one priced. Values are written typed, text as text, so an
  underwriter's typing never becomes a formula in the file.
- **A table's rows as a block that takes its columns to the foot of the sheet.** A block
  holds as many rows as the quote, which the form alone cannot know, while its problems
  are the form's, named alike by the server and the view as it is built. So a block takes
  its columns from its top-left cell's row down, and anything placed there is a problem
  before any quote is priced, rather than an export refused for a quote with more rows
  than the analyst allowed for; tables sit side by side or on sheets of their own. A
  limit of rows per block, which would let them stack, is not taken. A block's columns
  are chosen and ordered, so a reader's layout is followed rather than the schema's, and
  each block heads them as its reader needs: by label for a person, by name for a
  system, or not at all.
- **What a removed column or table leaves in an Export of cells.** Every other use of a
  removed column goes with it, but a workbook of cells is laid out for a reader that
  looks for a value at its place: a cell or a column of a block dropping out would move
  nothing, yet leave the reader without it and no one told. So the Export keeps it,
  named as a problem, which stops the export until the analyst picks another or takes it
  out.
- **The panel's looks in closed folds, its colours behind buttons.** A Table's Display
  pane held some thirty settings at once, among them four colours each drawn as two lines
  of swatches, so finding one meant reading the pane from the top. Folds that start closed
  turn the pane into a list of its parts, each header saying what in it was changed, and a
  colour drawn as one button keeps a row to a line. What a part is and when it shows stay
  open, as they are set on nearly every part and are one or two rows each. A fold is
  remembered for its kind of panel rather than for its part, so styling one Table after
  another keeps the fold being worked in open. Grouping by part (Header, Lines, Frame)
  rather than by kind of setting (all the colours together) follows the sheet, where a
  header is changed as one thing, and the columns' own looks could not follow the other.

## Interactions

- [server-api](../server-api/high-level.md): `haute.server` includes the workbench router
  with its feature routers and owns the response and request models; the failure answers
  (`haute._failure_answers`) answer a workbench problem as 409, and the underwriter app
  answers every failure through them as the editor does (`install_failure_answers`), and a stale save answers the
  pipeline save's `stale_document_revision` code.
- [cli](../cli/high-level.md): `haute init --workbench` writes the table and the blank form
  folder, in a new project or in one that has a `haute.toml` without them.
- [pipeline-config](../pipeline-config/high-level.md): the `[workbench]` table in the shared
  `haute.toml` schema, the starter form folder among the scaffold's templates, and the
  `workbench_input` and `workbench_output` decorators and their config folders, whose
  files hold neither tables nor a sample.
- [deploy](../deploy/high-level.md): the settings parse's whole-file check, which deploy
  reads through, accepts the `[workbench]` table; save and deploy refuse a second request input or response node, deploy
  reads the form's tables into the bundle, takes a Workbench Input's request schema and
  dry-run quote from them and reads a served request into them, and a deployed pipeline
  answers with a Workbench Output's response as with a Quote Response's; deploy refuses a
  form it cannot read, one that does not fit the pipeline and one that names a column its
  schema does not hold.
- [git-integration](../git-integration/high-level.md): an unborn repository's seed commit
  takes the pipeline folder's `workbench/` with the pipeline's files; a form save is one
  save on the clone's ledger through the pipeline save's capture, its commit message naming
  the tables and sheets it changed, reported in the editor through the shared save-capture
  report, and a milestone's sweep takes the form's tracked files and the pipeline folder's
  new ones.
- [frontend-git-ui](../frontend-git-ui/high-level.md): the navigation guards (a move, a
  switch, an archive, a delete) ask about the form's unsaved edits through the workbench
  store's mirror of them, and the Git panel's save before a switch is the project's save.
- [sandbox-security](../sandbox-security/high-level.md): the local Host, Origin and session
  middleware gate the workbench routes.
- [frontend-shared](../frontend-shared/high-level.md): the API client validates the four
  workbench responses with the generated contract; the workbench's toolbar is built from
  the kit's brand, Undo/Redo and Zoom In/Zoom Out and the project's controls the pipeline
  toolbar ends with; its palette is the kit's palette shell, whose reveal strip takes a
  label; its properties panel is the kit's side panel; the schema editor's and the panel's
  fields are the shared form primitives (the committed and validated text fields, the
  checkbox and the icon select); and the fields' order and the sheets' tabs use the
  list-reorder hook the step editor's cards use.
- [engineering-quality](../engineering-quality/high-level.md): the generated contract bundle
  carries the `workbench` response group and the underwriter app's `workbench-app`.
- [json-shredding](../json-shredding/high-level.md): the Quote Input's reader, which the
  Workbench Input leaves alone; its columns' types are the Quote Input's, held equal by a test,
  and a table's name follows the one rule a Quote Input's labels follow.
- [frontend-node-editors](../frontend-node-editors/high-level.md): the palette's Workbench
  Input and Workbench Output and their panels.
- [frontend-graph-canvas](../frontend-graph-canvas/high-level.md): the editor shell hosts
  the view, hiding and fencing the pipeline editor while it shows, hands it the whole
  document as it holds it for pricing the sample, and its keyboard shortcuts register
  nothing then; the request inputs share one singleton slot and the response nodes
  another, a workbench node's ports are the tables the workbench store fetched, its
  connections to a table they no longer have removed outside the undo history, and a
  Workbench Output's connections land on its tables' ports.
- [caching](../caching/high-level.md): the tables and sample a Workbench Input runs on, and
  the tables a Workbench Output fills, are given to the node from the form before it runs
  and classified as node config, so they are in its cache key, and a Workbench Input's
  tables have no input snapshots.
- [assistant](../assistant/high-level.md): the Workbench Input's and Workbench Output's node
  cards and the operations that refuse to author either.
- [frontend-preview-explore](../frontend-preview-explore/high-level.md): a Chart draws
  through the lazy chart runtime and the theme Explore's charts use.

## Failure model

- A `[workbench]` table that is not a table, lacks `enabled`, gives `enabled` something other
  than `true` or `false`, or holds any other key, and a `haute.toml` that cannot be read, is
  not UTF-8 text or cannot be parsed when a workbench route reads it, each fail that route
  with 409 and a message naming the key or the file and what to set; `form` is refused
  with "[workbench].form was removed: the form is the pipeline folder's workbench/ folder;
  delete the key". The form folder is held to the project as every path is: a `workbench`
  folder, or a file in it, that is a symlink or junction to somewhere outside the project is
  refused. The editor shows the message as one error toast and goes on; the
  table is read again on the next request. `haute deploy` refuses an unknown key under
  `[workbench]` as it refuses any unknown `haute.toml` key.
- While the workbench is enabled, a form folder that cannot be read fails
  `GET /api/workbench/tables` and `GET /api/workbench/form` with 409 naming the file and the
  first thing wrong with it. The folder does not exist: "<folder> does not exist: restore it
  from version history (a project starts its workbench with haute init --workbench)"; it has
  no `form.json`; `version` is not 3 ("<folder>/form.json is version 2: this Haute reads
  version 3, which gives each table its inputs and outputs", and for version 1 "...: this
  Haute reads version 3, which keeps each component in components/ and gives each table
  its inputs and outputs"); a table or sheet the index
  names, or a component a sheet places, has no file; a file is in the folder that neither
  the index nor a sheet names, a component file no sheet places among them ("<file> is
  placed on no sheet: place it in a sheet's section or remove it"); the index names a
  table or sheet twice, or two whose names differ only in case; a component is placed
  twice, on one sheet or two, or two placed components' names differ only in case,
  naming the sheet files and sections; a file's name on disk is not its table's, sheet's
  or component's name in lower case; a file cannot be
  read, is not UTF-8 text, is not JSON, holds a key twice, holds `NaN` or an infinity for a
  number or does not fit its shape, the
  message naming the place; an identity column is written, a table's file names two
  columns alike, in one block or one in each, `schema/quote_details.json`
  sets something Haute's, an output holds a rule but `required` (or allowed values, the
  index of values of a table of outputs alone) or a default, a column that is not a
  True/false output is a validation, a validation is required, a column that is no
  validation holds a validation's message, a column
  holds a `key` or a `row_per_value`, which a form no longer holds; a many-row table has no
  index or more than one, or its index is in the other block (among the inputs of a table
  of outputs alone, or among the outputs of any other table); a one-row table has one; an
  index is neither an Integer nor Text, takes `required`, a range or a default, a
  placeholder while not typed, or allowed values while not of values, or is of values
  without them; a
  sample file is for a table the schema does not hold or for a table with no inputs
  ("rename it after its table or remove it"), or holds no rows; the folder
  changed each of three times it was read ("<folder> changed while it was being read: try
  again"). A section that a component reaches below (its `y` plus its `h` above the
  section's `height`), or a sheet one reaches past (its `x` plus its `w` above the
  sheet's `width`), as a merge or an edit by hand can leave them, is grown to hold it
  as the folder is read, nothing moved, and the editor says what grew; a save of a form
  laid out so is refused, naming the section or the sheet and the component. A fetch of the
  tables that fails shows one error toast and leaves the ports as the last fetch gave them,
  removing no connection; only the newest fetch counts. A read of the form that fails is
  shown in the view in place of the sheets, with a way to try again.
- `GET /api/workbench/params` answers whether or not the workbench is enabled, since
  Banding's Import from params reads it too, and 409
  with why a file or a column cannot give values: the project has no pipeline folder,
  the name is not a CSV directly in `files/params/`, the file does not exist, is empty,
  is neither UTF-8 nor Windows-1252 or cannot be read as a CSV, or the column is not in its header, holds no
  values or holds more than 5,000. `haute app build` refuses a form with an input column,
  or an index of values in either block, whose file can no longer give its values, naming
  the form and the column, before the release directory is touched, and refreshes an index
  of values' values, a table of outputs alone's included, as it refreshes an input's.
- `haute app build` and `haute deploy` refuse a form whose sheets, conditions, Imports or
  Exports name a table or column its schema does not hold, naming each file, place and
  name, before anything is built or deployed; the editor opens such a form and shows each
  where it is, as it shows a field on a column dropped. A sample value under a name its
  table does not hold stops neither: the sample prices it nowhere, and a release ships no
  sample.
- `haute app build` refuses a workbench project whose `haute.toml` declares no environment
  of the quote store, once the project has resolved and before anything is written:
  "haute.toml declares no quote store environment, so the app could keep no quotes: declare
  [workbench.store.<name>] for each database it keeps its quotes in." An earlier release in
  the directory is left as it was. Nothing else refuses such a project for it: the editor
  opens it, and Preview and the test quotes price in it. `haute app serve` refuses it
  before it builds, in its own words, for the `dev` environment it keeps its quotes in.
- `PUT /api/workbench/form` answers 404 while the workbench is not enabled; 409
  "stale_document_revision: <form> or a params file changed on disk after the workbench read
  it. Reload the workbench before saving." when the form's revision (its folder's files and
  every params file) is not the `base_revision` quoted
  (the folder gone included), writing nothing; 409 "<form> could not be written: <reason>"
  when a file cannot be written or deleted, every file put back as it was, the message
  naming any file that could not be put back, to restore from version history; 422 naming each
  thing the folder cannot hold (The form folder), writing nothing; and FastAPI's 422 for
  a body that is not a form, as any typed body answers. A sample cell that is not text or a
  tick (a number, a null) is not a form.
  Saves take turns under the pipeline save's lock: of two quoting one revision, the second
  finds the first's and is refused. The
  view reports a stale refusal in a toast and a banner, keeping the edits until Reload, and
  any other failed save in one error toast naming the cause. A save that lands but whose
  capture failed or was skipped answers 200 with the warning, as the pipeline's save does;
  the view toasts it, and asks for a git identity once per session when the capture waits
  on one. A folder that could not be read again after the pipeline's document was adopted
  leaves the form as it is, said in one error toast.
- A sheet's components are deleted with it, after a confirmation; the last sheet cannot
  be removed, and the view never offers to. A section's components are deleted with it
  too, after a confirmation; a sheet's last section cannot be removed, and the view never
  offers to. A layout value outside its range (a Table's
  rows 1 to 50, a Collection's columns 1 to 12, a section's height below 48 or below what
  its components reach, a sheet's width below 240 or below what its components reach) is
  refused at the field, which says the
  range. A component dropped outside the sheet's viewport is not added. Fit never takes
  the zoom below its minimum: a sheet too wide to fit at 25% fits at 25%.
- A Chart's problems are refused nowhere: the form reads and saves with them, and the view
  names each on the dashed frame while building. A field that is not a number or is a
  numbered index, a field whose rows do not line up with the first field's and a field gone from
  the schema plot nothing; a column labelling the rows that does not line up, or is gone,
  leaves them numbered; a pie of many rows plots its first field. A Chart that cannot be
  drawn, its runtime failing to load or its options refused, says why in its place, and the
  rest of the sheet is drawn as ever.
- A Heading with no text (none, or only spaces) is a problem refused nowhere either: the
  form reads and saves with it, the view names it on the dashed frame, and Preview draws
  no text in its place, only that frame.
- A pricing that fails for any reason, a pipeline
  without a Workbench Output, a sample that does not fit
  its tables or the pipeline's own failure, shows as the toolbar's reason and empties the
  output columns, never as a toast; an answer that arrives after the view has left is
  dropped.
- `POST /api/workbench/export` answers 404 while the workbench is not enabled and
  FastAPI's 422 for a body that is not a form with an Export's id, a sample and priced
  tables. It refuses with 422, naming why: an id no component of the form has, or one
  that is not an Export to an Excel workbook of cells; the Export's file name or cells
  with a problem, each named; a value not of its column's type, naming the field,
  wherever the sample or the priced tables hold it, in a cell the Export writes or not,
  since the checks behind `validation_passed` read every column; text
  holding a character Excel cannot hold, and text or a label longer than the 32,767
  characters a cell holds (rather than cut, as openpyxl would), each naming the field. It
  refuses with 409, "The
  sample changed after it was priced: export once it is priced again.", a sample that is
  not the form's as the server types it. It writes nothing to disk: the workbook is made
  in memory and answered. The view shows a refusal as an error toast, and the Export can
  be pressed again.
- A quote that breaks a column's rule (Required, a range, the allowed values) is priced all
  the same: its cells are marked once
  anything is typed, and nothing is refused. A pricing of the app's quote that fails shows
  "Pricing failed: …" in its bar and empties the output columns, as the sample's does, and
  a save then keeps the quote unpriced; a pricing refused because the store cannot take the
  quote says why in its bar, naming what does not fit, its values kept unsaved.
- An app whose quote store does not fit its release's form, cannot be reached, signs in
  without a privilege the store needs or was started with no environment named starts all
  the same and its page opens: the Quotes page lists the quotes while `quote_details` fits
  and may be read, else says why where the list would be; making, opening, pricing and
  saving a quote, and each other change to one, answer 503 naming each table and column
  that does not fit, or why the store cannot be used, until a check finds the tables fit.
- An app served by `haute app serve` refuses a request for a host that is not loopback, or
  one carrying `Forwarded` or an `X-Forwarded-*` header, with 400 before it signs the
  request in, so such a request reads, prices and changes nothing as the analyst, the
  health check included. A hosted app is reached through its host's front, which sets
  those headers, and is not held to it.
- The schema editor refuses nothing: a problem is shown beside its table, and a save
  writes the form as it is. The tables route then answers the structured 422 for a table
  the pipeline cannot take, which the tables fetch shows as one toast, so the problem is
  visible in both views until it is fixed.
- A condition that cannot hold as written is refused nowhere: the form reads, saves and
  serves its tables with it, the condition never holds, so what it is on stays hidden and
  the values only hidden components or fields show are left out of the quote, and the view
  names the problem on the sheet or component while building. A condition on the price on
  what takes values typed is named so too, and never applied. A `show_when`, a condition or a
  test the form's shape does not have (an unknown `op`, a `values` entry that is not text,
  a group with no conditions or with a group among them, a condition in any or every row
  with no test, a total that is not a sum, least, greatest or average, a count that is not a
  whole number of 0 or more, days that are not a whole number from -36,500 to 36,500)
  is a form that does not fit, refused as any other.
- `GET /api/workbench/tables` answers 404 while the workbench is not enabled; the editor
  never asks then. Tables or response tables the pipeline cannot take, such as a table named
  with a Python keyword, two tables of one name or two that differ only in case, answer the
  structured 422 of a public contract error (`workbench_tables_invalid`), the message naming
  the table.
- A failed status request shows one error toast; the editor behaves as it does with the
  workbench not enabled.
- A Workbench Input and a Workbench Output take their tables from the project's form, so
  previewing or running either in a project whose workbench is not enabled fails with "The
  Workbench Input reads its tables from the project's workbench, which haute.toml does not
  enable." (the Workbench Output's alike), one whose form folder cannot be read fails with
  the folder's own reason (above), and deploying either and building a release are refused
  the same way.
- A Workbench Input with no tables has no ports, and nor has one whose tables have no
  columns yet. Previewing either fails with "This Workbench Input has no tables: add input
  tables to the workbench's schema and save it." or "This Workbench Input's tables have no
  columns yet: add their columns in the workbench's schema and save it.", and deploying it
  fails for the same reason. A config holding `tables` or `sample`, as one an earlier Haute
  wrote holds its copies of them, is refused wherever it is read, the pipeline file running
  on its own included, with "workbenchInput config contains the removed tables and sample
  fields. A Workbench Input reads its tables and sample from the form folder: delete them.",
  naming the keys it holds; the editor opens such a pipeline in recovery, where the node's
  repair removes them. A connection out of a Workbench Input from a port it does not
  have, as one written into the pipeline file by hand can be, fails the run naming the
  port.
- A sample that does not fit its Workbench Input's tables fails whatever reads its rows
  (previews, `run()`, leasing a table point), and planning a preview that sizes the tables,
  with "The workbench's sample does not fit this Workbench Input's tables: <reason>. Correct
  it in the workbench and save it." It does not fit when a value is not of its column's
  declared type (`policy.limit is 'lots', not 'int'`), when something other than a list
  stands where a many-row table's rows belong, when something other than an object stands
  where a one-row table's belongs, or when a many-row table's list holds anything but rows (a
  value, `null` or a list). Resolving a table point and the cache report read the tables
  alone, so a misfit sample never stops them. A sample the view holds that does not fit
  fails the editor's previews alike, before it is saved.
- A quote whose type and version changed do not go together (Pricing an MTA) is refused by whatever
  prices it: "transaction_details.transaction_type is 'mta' and haute_previous is not given: an MTA charges for
  what it changes", or "haute_previous is given and transaction_details.transaction_type is 'quote': a new quote
  changes no version". A part of the version that does not fit is refused naming the spot. A deployed
  endpoint refuses each of these requests whole: "transaction_details.transaction_type is 'mta', and this
  endpoint prices new quotes; an MTA or a cancellation is priced by the underwriter app".
- A charge that cannot be worked out fails nothing. Its line says why, its total is not known, and Action
  is stopped until it is settled (What each entry charges).
- A preview request whose sample has cells that are not text or ticks, or is past the
  request's bounds, is refused with the request's standard 422.
- A request whose rows of a many-row input table do not each hold its index's value, or
  hold one twice, is refused before it is priced: "ce_equipment's rows 2 and 5 hold item_number 3;
  each row's item_number is its own." A deployed `/quote` answers it as a quote that does
  not fit (422). A Preview answer longer than a quote's could be fails the pricing:
  "ce_equipment_output answers more than the 10,000 rows Preview shows: a
  quote's answer must fit." Allowed values that read as one value in their column's type,
  on a column giving its table's rows, are named among the schema's problems and refused
  by `haute app build` and `haute deploy`.
- A deployed pipeline's request of other than one quote fails with "A Workbench Input reads
  one quote per request, and this request holds <n>.", and a quote that does not fit the
  tables with "The request does not fit this Workbench Input's tables: <reason>.", the reasons
  the sample's are. Either answers `/quote` as 422 with the input's own code,
  `workbench_input_invalid`, a value Polars itself could not build a frame from included,
  since the request is read from its records.
- Two request inputs of either type, at the top level or in a submodel, fail save and deploy
  with "Only one Quote Input or Workbench Input node is allowed per pipeline (found 2)." and
  `Pipeline.score` as two Quote Inputs do. `Pipeline.score` refuses a Workbench Input
  connected on a port its form does not have with "Workbench Input '<node>' is connected
  on '<port>', which the workbench's form does not have.". A config key a Workbench Input does not declare,
  `path` among them, is refused as it is for any node type.
- Running a Workbench Output, in a preview, `run()`, `score()` or a deployed pipeline, fails
  with a message naming its table:
  - with no tables, "This Workbench Output has no tables: add output tables to the
    workbench's schema and save it.", and with tables that have no columns yet, "This
    Workbench Output's tables have no columns yet: add their columns in the workbench's
    schema and save it.";
  - for a connection to a port that is no table of the node's, naming the port;
  - for a one-row table whose frame has other than one row, saying how many it has.

  A table nothing is connected to, a column its frame lacks and a column whose type does
  not fit fill with nulls and fail nothing. A config key a Workbench Output does not
  declare is refused as it is for any node type; `mapping`, which it no longer has, is
  refused wherever its config is read, the pipeline file running on its own included,
  saying each column is filled from the frame's column of exactly its name, and `tables`
  is refused as a Workbench Input's is, saying the tables are read from the form folder.
- A pricing whose answer does not fit a table's rows (Each output row on its input row)
  fails as a pipeline failing on the quote fails, wherever a request is answered: a
  deployed `/quote` and the app's price route answer it as they answer a run that fails, a
  save keeps the quote unpriced, a test quote is named as failing with it, and Preview's
  toolbar says it. The message names the output side and the table, then each way it does
  not fit, in this order and each only when it holds: "ce_equipment_output does not fit
  ce_equipment's rows: 2 rows have no item_number; item_number 3 is given twice;
  item_number 7, 8 are on no row priced.", at most ten values in a list, then "and <n>
  more".
- Two response nodes of either type, at the top level or in a submodel, fail save and deploy
  with "Only one Quote Response or Workbench Output node is allowed per pipeline (found 2).",
  and `Pipeline.run` and `Pipeline.score` refuse the pipeline, naming both.
