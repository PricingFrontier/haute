# Deploy — High-Level Specification

## Purpose

A Haute pipeline is authored as a graph that mixes training-time branches (data joins,
exports, model-fitting inputs) with the live scoring path. The deploy component turns
that graph into a **live pricing API**: a deployment artefact that accepts one quote
(or a batch) as JSON and returns a premium, with the same node-execution semantics the
pipeline used during development.

Haute deploys a **pricing API**, not a single ML model in the MLOps sense. Models
(CatBoost, GLMs, optimiser ratebooks) are internal nodes in the graph; the deployed
artefact is the whole scoring path from API input to output node. This distinguishes the
component from a typical "log model to registry" workflow — it prunes an arbitrary
pipeline graph down to only what live scoring needs, bundles its supported local artefacts,
and re-executes the graph at request time with live-injected input instead of
file reads.

The insurance-pricing domain adds a hard constraint that shapes the whole component: a
silently wrong deploy can misprice a large book of business before anyone notices. The
component is built to fail loudly rather than degrade gracefully — an unpinned base
image, a missing model artefact, a schema that drifted since training, or a modelScore
node with no usable source are all deploy-time errors, not warnings.

## Scope

In scope:
- Resolving a `haute.toml` + pipeline file into a fully validated, deployment-ready
  object (`ResolvedDeploy`).
- Pruning the full pipeline graph to the ancestors of the declared output node, and
  collapsing `liveSwitch` nodes onto their live branch.
- Discovering and bundling supported local artefacts (model files, file-backed optimiser
  artefacts, static data sources, feature contracts) the pruned graph needs. A Model Scoring
  node's model and an Optimiser Apply's result chosen from an MLflow run or registered model
  are resolved and bundled when the bundle is built, so a deployed pipeline never reads
  MLflow.
- Inferring the input schema from the request input (a Quote Input's from its sample, a
  Workbench Input's from its tables) and the output schema by a one-quote dry-run through
  the pruned graph.
- Runtime scoring of the pruned graph against a request's quotes, shared identically by
  every deploy target.
- Packaging and shipping to two implemented backends: Databricks (MLflow pyfunc + Model
  Serving) and generic Docker containers (FastAPI app); build plus optional registry push for
  two container-platform variants (AWS ECS, GCP Cloud Run); Azure Container Apps, whose
  deploy builds, pushes and updates the container app itself.
- Pre-deploy validation, including golden test-quote scoring with tolerance-based
  expected-output checks.
- Post-deploy impact analysis: comparing staging vs production predictions over a sample
  dataset.

A workbench project hosts no scoring API: what it releases is the underwriter app, whose
release `haute app build` bundles through this component's resolution and validation, so
`haute deploy` refuses in one, a dry run included, naming `haute app build`
([workbench](../workbench/high-level.md)). A Workbench Input's deployment, below, is the
bundle the app prices with.

Out of scope (owned elsewhere):
- Parsing the pipeline `.py` file into a `PipelineGraph` — see
  [pipeline-config](../pipeline-config/high-level.md).
- The general node-execution engine (`_build_node_fn`, lazy graph execution, dataframe
  caching) that deploy's scorer reuses — see
  [execution-engine](../execution-engine/high-level.md).
- Model training, feature-contract generation, and MLflow artefact logging at training
  time — see [mlflow-model-registry](../mlflow-model-registry/high-level.md) and
  [modelling](../modelling/high-level.md).
- `haute.toml` parsing mechanics beyond deploy's own schema section, and the `deploy`,
  `smoke`, `impact`, `status` CLI commands themselves (`src/haute/cli/_deploy.py`,
  `_smoke.py`, `src/haute/cli/_impact.py`, and `_status.py`) — see
  [cli](../cli/high-level.md).
- Optimiser ratebook artefact format and application logic — see
  [optimiser](../optimiser/high-level.md).

## Behaviour

**Resolution.** Given a `DeployConfig` (loaded from `haute.toml`, CLI args, or
constructed programmatically), `resolve_config()` first resolves the pipeline through
the canonical project resolver and rejects a configured-project pipeline that resolves
outside that project (including through a symlink). It then parses the pipeline into the graph that runs, each
submodel occurrence expanded into its own nodes as `haute run` and the editor expand it,
finds the single node marked as output, prunes the graph to that node's ancestors (keeping only the live
branch of any `liveSwitch` it reaches; a switch it does not reach is never inspected), identifies the request input (refusing a pipeline with none), collects supported artefacts
the pruned path references, and dry-runs the graph once to infer input and output
schemas. The result is a `ResolvedDeploy` — the single handoff object every backend
target consumes. Snapshot-backed Data Inputs hold a cache-generation lease from
resolution through backend shipment; the result owns that lifetime and records the
selected generation's signed provenance in the deploy manifest. The lease holds across
processes: while it is held, a marker naming the holding process sits in the generation's
directory, and refresh, clear and retirement in any process leave a generation with a
live holder's marker in place.

Every local file read needed by the pruned deploy graph is resolved by the rule the editor
and a run read by, the project root's file first and then the one under the pipeline folder
([IO layer](../io-layer/low-level.md), "The anchoring rule"), and must remain inside the
resolved project root, so the bundle ships, and the dry runs read, the file the preview read.
This includes API sample inputs, external/static data, file-backed optimiser artefacts,
model files and explicit model feature contracts. A relative path that names a file, a
folder or a matching glob under both the project root and the pipeline folder is refused
when the two copies differ, the refusal naming both: the analyst checked one of them, and
the service must not price from the other. Identical copies pass. Which file a path names
and whether that file may ship are two questions: a Data Input the quote output depends on
must lie in the pipeline folder, judged on the file the rule names, so a project-root copy
is refused even when an identical copy lies in the pipeline folder. MLflow artefact identifiers are not local paths, but absolute or
parent-traversal-shaped identifiers are rejected before download. A configured
`feature_contract_path` is bundled under the canonical model-sidecar name and takes
precedence over an adjacent downloaded sidecar.

A deployment's request goes to a request input, a Quote Input (`apiInput`) or a Workbench
Input (`workbenchInput`), and to nothing else (decided 10 December 2026). A pipeline whose
response no request input leads to is refused in one message, whatever its sources are (a
Data Input, several of them, a Constant, or none): "The pipeline has no Quote Input or
Workbench Input leading to its response, so there is no request to price. Add a Quote Input
(@pipeline.api_input(...)) or a Workbench Input (@pipeline.workbench_input(...)) and connect
it through to the response." A Data Input never takes a request: it is the flat file or
database input, whose data a deployment carries as a lookup or reference table (below). A
pipeline with more than one request input, counting those inside its
submodels, is refused before anything is pruned. A Workbench Input reads no sample file: its
request schema comes from its tables, the dry run reads one quote with nothing filled in, one
row of nulls per table, and a served request is read into its tables from the records as they
were sent, one quote per request, each consumer sized by the memory estimate from the table
that feeds it; its test quotes are read as its requests are, and their expected outputs
are compared into the response's tables; a Databricks deployment's signature holds each
table as a map of any values or an array of them, the reader holding the request to the
tables' columns ([workbench](../workbench/high-level.md)). A Quote Input reads a JSON or XML
file (`.json`, `.jsonl`, `.ndjson` or `.xml`) and no other: a `path` that is not one is
refused by name wherever its settings are validated
([io-layer](../io-layer/high-level.md)), so no deployment has one. An XML sample is read
while a pipeline is built and is not deployed yet (the owner left XML deployment for later
on 10 December 2026): resolution reads the sample's top-level shape with a reader that has
no XML, so it refuses the pipeline, saying "A Quote Input that reads an XML sample cannot
be deployed yet: 'quotes.xml'. To deploy this pipeline, choose a JSON sample (.json, .jsonl
or .ndjson) in the node's PREVIEW DATA." A Quote Input reads a served request
as the editor reads its sample: the quotes, as they
were sent, are shredded in memory through its tables by the shared shredder, each port
receiving its own table's rows in its declared types, and its dry run reads its sample's
first quote the same way (an XML sample's single elements at the tables' arrays read as
lists of one, the JSON shape a served request takes). Where a build counts a skipped row, a served request is refused
instead, naming the quote, the place and the table (HTTP 422 from a container): a quote that
is not an object, an array element whose shape does not fit its table or that is not an
object where tables below it read objects (whether or not a table emits at its array), or a
value that does not fit its column's type would otherwise be answered without it
([JSON shredding](../json-shredding/high-level.md)). A null or an empty string inside a
quote (how a feed, or XML's empty element, says "none") holds nothing and is never
refused, and a date column reads dates in the format it declares.

**What a quote may leave out (a Quote Input).** A value a quote leaves out reaches the
pipeline empty, and what to do with an empty value is the analyst's choice, made in the
pipeline: not every caller sends every field (a home quote for buildings alone has no
contents section). Nothing is refused for being left out, on any target:

- a column the quote leaves out is a null in its table, as a value sent as null is;
- a one-to-one section the quote leaves out (an object whose fields are columns of the
  table above it) gives each of its columns a null;
- a many-row section the quote leaves out (an array a table reads) gives that table no
  rows for the quote, as an empty array does.

An exposure that one of the pipeline's models applies through a log link and that arrives
empty is priced for a full policy term (Model Score fills a missing or null log-link offset
with its full-term value, [modelling](../modelling/high-level.md)); an additive offset that
arrives empty is refused by the model's scoring, since a base premium has no default.

**Databricks takes a request as its quotes, never as a table.** `HauteModel.predict`
declares its input as a list of quotes, each an object of any values (`list[dict[str,
Any]]`), and its answer as a list of rows, so MLflow records a signature of one object per
quote, in and out, inferred from those type hints, and builds no pandas frame either way. A
caller sends `{"inputs": [quote, ...]}`; MLflow refuses `dataframe_records` for such a model,
and an `inputs` that is not a list. Each quote reaches the request input exactly as it was
sent, however many there are, and the reader a container's `/quote` uses types it and reads
what it leaves out as empty, whatever the request's other quotes give: a pandas frame would
have typed every quote by the batch (a section or a whole number one quote leaves out and
another gives refused the batch) and dropped quotes that give no field. The answer is the
container's response rows (`response_rows`: null fields left out, nested tables nested),
handed to MLflow as the JSON values `response_json` writes (a date or a time its ISO text, a
decimal its exact digits), which MLflow's own JSON writer cannot write from Python's values;
a pandas answer would have sent an empty number as `NaN`, which is not JSON. A model logged
by an earlier Haute reads `inputs` too, as a frame, so `haute smoke` and `haute impact` send
every Databricks endpoint `inputs`.

The dry run reads each test quote as the service reads a request, its records handed to
the request input, so it refuses a quote, or prices one that leaves out its exposure, as the
service does. A container's request body that is not UTF-8 is the 422 `invalid_json`
envelope.

The response node, a Quote Response (`output`) or a Workbench Output (`workbenchOutput`), is
the declared output node: deploy prunes to it, dry-runs its schema and serves its response
document, alike for either ([workbench](../workbench/high-level.md)).

**Validation.** Before anything ships, `validate_deploy()` checks structural invariants
(output/input nodes present in the pruned graph, input nodes are true sources, artefacts
exist on disk, schemas are non-empty, configured `output_fields` are distinct non-empty
column names present in the inferred output schema, and every retained Data Input has a
validated, deploy-ready direct Parquet source or snapshot), and every global constant the
pruned graph reads has a `live` value, since deployed scoring runs under `live`. A
pipeline's Workbench Input and Workbench Output hold none of their tables: resolution reads
the project's form folder once, strictly, and gives each its tables, the Workbench Input its
input tables and sample and the Workbench Output its output tables, a folder that does not
exist refused rather than read as the blank form the editor starts from, a form that cannot
be read refused naming the file and what is wrong, a project whose workbench is not enabled
refused naming the node, and a connection to a table the form does not have refused naming
it, each before anything is pruned, built or run; validation then refuses a table holding a
column of its own under a name of the quote's identity and a sheet naming a table or column
the schema does not hold. A pipeline with no Workbench node reads no form. The test quotes are read from `test_quotes.dir`, or
`tests/quotes` when `haute.toml` names none, which is checked only when it holds test
quotes; the folder is the project's own, one outside it or reached through a link or
junction refused naming why. When `test_quotes.dir` is configured, the path must exist, be
a directory, and contain at least one `*.json` quote; otherwise validation fails rather
than silently disabling the gate. Every quote is scored through the resolved graph. Every
test-quote row wraps its request as `input`, with an optional `expected` output and
`tolerance_pct` and any `_`-prefixed notes; a row without `input`, or with any other
top-level key, is refused naming the row, and any row whose actual output falls outside
tolerance fails the deploy. An expected value is compared with the output as the response
serves it: a date, a date-time or a time by its ISO 8601 text, the only form a JSON file
holds one in, and a number, a decimal included, as a number within the tolerance; a
mismatch names both values as the response writes them. Comparing a priced response with
an accepted one follows the same rule. Each file is read once. A `test_quotes.dir` that is not a string, or is an empty one,
is refused when `haute.toml` loads, never read as the default folder. The starter JSON quote `haute init` writes takes the row shape,
so a new project's test quotes parse before the analyst replaces them. A workbench
project, which `haute deploy` refuses, checks its test quotes in `haute app build`:
the test quotes saved from Preview by the workbench's comparison, a moved output
reported rather than failed, and any other file in the folder as here
([workbench](../workbench/high-level.md), Test quotes). All failures — structural,
form and test-quote — are collected and raised together as one `DeployError` so an
operator sees the whole picture in one pass, not a fix-rerun-fix cycle.

**Scoring.** The runtime scorer (`score_graph` / `score_graph_lazy`) executes the pruned
graph with the request's quotes, read into the request input's tables, in place of the
request input's read of its sample. An input node that is not a Workbench Input or a Quote
Input with its file chosen takes no request, and the scorer refuses it by name.
Every external, static, optimiser and model artefact and every explicit feature contract is
read from its bundled local copy. A Model Scoring or Optimiser Apply node chosen from an
MLflow run or registered model was resolved when the bundle was built and is served from
the file bundled for it, and the scorer refuses, naming the node, a configured Model
Scoring node without its bundled model and an Optimiser Apply without its bundled result:
nothing is loaded from MLflow or the project when served. This is the same
scoring path used by pre-deploy dry-runs, golden test-quote validation, the generated
FastAPI container, and the MLflow `pyfunc` model — deploy has exactly one scoring engine,
not one per target. Retained snapshot-backed `dataInput` nodes scan the exact immutable
generation bundled during resolution. A canonical direct Parquet input of one file bundles
and scans that file without first copying it through the source cache; a direct Parquet
folder or glob pattern bundles a snapshot read from every file it names, so a folder's
partition columns ship.

**Only data in the pipeline folder ships.** A file-based Data Input (a file or lakehouse
source) the quote output depends on, after pruning, must live inside the pipeline folder
(`rating/` in a new project; the folder holding `[project].pipeline`), where the project
versions it and CI checks it out. One outside it, such as the project's local `files/data/`, is
never shipped: resolution refuses the deployment naming the node, its configured path and
the folder, with the remedy (move the file into `<folder>/files/data`, or keep the input
off the path to the quote output). Each file is judged where it lies, so a link inside the
folder to data outside it is refused too. Pruning drops every node the quote output does not
depend on (a training or optimisation branch, a data export, a source switch's non-live
input), so a Data Input off that path may read from anywhere. Inside the folder the data
always ships:
resolution builds a missing snapshot and refreshes a stale one before bundling, as an
execution's automatic preparation does, so a clean checkout in CI deploys it and an edited
file never ships its old copy. No node output cached when the pipeline ran in the editor
(a preview's, Explore's, or what training and optimisation seed from) is shipped or read:
the dry run and the deployment compute every node from the data and models deploy ships.
A snapshot preparation could only reuse, its file gone or no
memory cap to rebuild it in, is refused rather than shipped. A lakehouse table's changes
cannot be detected (the Data Input's Import picks them up), so its snapshot ships as last
imported. A dry run on a clean checkout, as a CI job runs it, needs no `haute run` before
it. Load File nodes and model files are outside this rule.
`dataOutput` is a scoring pass-through
and its writer is never invoked; persistence-only branches outside the served
output's ancestry are pruned.

When `output_fields` is configured, resolution validates it against the full dry-run
schema and stores only the selected columns, in configured order, in the resolved schema.
Test-quote scoring applies the same projection. The deploy manifest, MLflow signature,
golden validation, and served response therefore describe one output contract.

**Answers in request order.** A request may hold several quotes (a JSON array; `haute
impact` sends batches), and the response answers quote *i* with row *i*
(`render_output_document`). Every deployment answers such a batch, in one of two ways
resolution decides from the pruned graph without running it:

- *As one frame*, when the proof shows that every node from the request input to the
  response keeps exactly one row per quote, in request order, each row computed from its
  own quote alone: the batch runs through the pipeline once. Its answer keeps one
  top-level object per row, so two quotes whose answers coincide are still answered with
  a row each (an editor's document merges top-level objects whose fields are all equal,
  [json-shredding](../json-shredding/high-level.md)).
- *Quote by quote*, otherwise: each quote is scored alone, one after another within the
  request, as if it had been sent in its own request, and each must be answered with one
  row. A quote answered with no row or several fails the request naming its
  place in the batch; sent alone, it is answered with every row it gives. A batch is
  never refused for its shape and never answered wrongly; one the proof does not cover
  costs time instead.

A Quote Input's root table (`$[:]`), one row per quote, starts the proof; a Quote Input's
other tables hold a quote's array rows (its drivers, say) and are derived from the request. Row-local expressions (the
operation registry's row-local class), renames, drops and casts keep the rows, and so do
Banding, Rating Step lookups (deduplicated and ordered by construction), Model Score, a
ratebook Optimiser Apply read from the bundle, a Data Output, a collapsed Live Switch and
the training nodes' passthrough, each node's own code proved in the same way. A join keeps
them when the request side drives it, as a left or cross join ordered `left` or
`left_right`, and its other side cannot repeat a quote: a side built only from what the
deployment carries is checked when the deployment is built (below), and a Constant is one
row. A side derived from the request is never proved, whatever the join declares: two
parts of the request joined back together can pair one quote with another's row even when
both sides' keys are unique (a branch that shifts the quote's key passes Polars'
`validate`). The response's top level must come from the request side, and no nested
level may hold rows derived from the request: the response places a nested row under
every quote whose key values it carries, so in one frame two quotes sharing a key, or a
node that rewrites one, would give a quote another's rows. A response nesting a quote's
drivers under it is therefore answered quote by quote, where each quote's drivers are its
own. A nested level built only from what the deployment carries is a lookup by the quote's
own key values and keeps one frame.

Any other operation makes the deployment answer quote by quote, named by its node and
operation and what it does to the quotes: a filter, a row limit, a duplicate removal or an
inner, semi or anti join can drop a quote; a sort or a join in another order can reorder
them; an explode, an unpivot, a full join, a join whose other side may hold a key twice or
a Scenario Expander can repeat one; a join driven by another input answers with that
input's rows; a group-by, an expression that reads other rows (an aggregate, a window, a
shift, a rank) or an online Optimiser Apply (which answers in quote-id order) makes one
quote's answer depend on the others, and so can a join with another part of the request;
and a response nesting rows derived from the request and code the proof cannot follow
cannot be proved; an Optimiser Apply's result is bundled, whatever its source, so its mode is
read from the bundled file. A declined quote is a flag column
on its answer rather than a filtered-out row, so a batch keeps one row per quote. A
Workbench Input reads one quote per request and its response is the workbench's tables,
which hold no row per quote, so its deployment answers one quote per request and its reader
refuses a batch. The result is recorded in the manifest as `request_rows`,
shown on `/health`, and printed by `haute deploy`.

Each keyed join the request drives against a side the deployment carries is checked once,
when the deployment is resolved: the scorer builds that side with the pipeline's own code, a
Data Input's post-load code included, over exactly the bundled artefacts, and a streaming
group-by over the join keys looks for a key held twice. A key with a null part never matches
a quote and is not counted. A repeated key fails the deployment with a `DeployError` naming
the lookup, the join and the key, because it would repeat a quote even when the quote is
sent alone; a join meant to match several rows declares `validate="m:m"` (or `"1:m"`),
which skips the check and leaves the deployment answering quote by quote. A cross
join's carried side is counted the same way: one row answers each quote once, and any other
count (a table of product tiers, say) leaves the deployment answering quote by quote, as
does a side the build cannot read in bounded memory. Every bundled artefact's content
digest is recorded when it is collected, before the check and the dry runs read it, and
every copy into a bundle (the container's `artifacts/`, the Databricks model's staged
artefacts) recomputes the digest from the bytes it writes, so a file changed in between
fails the deployment naming it.

A proven deployment's answer to a request of several quotes is counted as a backstop: a
result whose row count differs from the request's fails the request with both counts. A
single-quote request needs neither the proof nor the count. When the proof does not cover a
Quote Input pipeline, its test quotes are scored one request each, as the deployment will
serve them.

**Project modules.** A preamble may import the project's `utility` package: the module
or package that `utility` resolves to from the pipeline directory or the working
directory, the same resolution the executor uses. Deploy ships that package with the
bundle. The container copies it beside `app.py`, and the Databricks model logs it as an
MLflow code path, so the served preamble imports the files that were validated. Any
other static absolute import, in the preamble or in a bundled `utility` file, that
resolves from the pipeline directory or the working directory is project code the bundle
does not carry, and Haute does not import it in the editor either. Resolving the deploy refuses it,
naming the module and the file that imports it. An import that resolves from an installed package is installed in the deployment, at the
version installed where the deploy runs (see **Scoring runtime**). The served preamble's names reach every code box, as in the editor: a bundled
External File's code sees them beside `obj`, and a Model Score's code beside `model`.
A pipeline's submodel modules are never bundled, and need not be: deploy serves the
expanded graph, which carries each occurrence's nodes itself, and runs only its preamble,
which never holds the pipeline file's `from modules import ...` (the parser leaves that
out as generated code). A `modules` import that reached the served preamble, written in a
definition file's own preamble, would be refused like any other unbundled project import.

**Packaging and shipping.** Two backends are implemented:
- **Databricks**: logs the pipeline as an `mlflow.pyfunc.PythonModel` (models-from-code),
  registers it in Unity Catalog, and creates/updates a Databricks Model Serving endpoint.
  Logging and registration authenticate with the dedicated MLflow credentials, the
  serving endpoint with the rating credentials.
  Multi-row scoring stays in the serving process there — there is no worker and no hard
  memory cap — so this target gets no conservative execution policy: a group-by whose
  materialisation cannot be estimated fails the bundle with a correction naming the node
  and pointing at a container target, rather than shipping a promise the runtime cannot
  keep.
- **Container**: generates a FastAPI app (`POST /quote`, `GET /health`) and a Dockerfile
  installing the dependency lock the bundle carries (see **Dependency locks**), builds the
  image for `linux/amd64`, and pushes it to a registry if one is configured. A deploy's
  image records the commit it was built from in its manifest (`commit`, in full; left out
  when git names none), and `/health` names it, so `haute smoke` can tell whether the
  service that answers is this commit's build. The image
  installs `haute` without its dependencies plus the locked scoring runtime (see **Scoring
  runtime**), so
  it carries no assistant, tuning or editor package. `/quote` accepts a single JSON
  object or an array, enforces a byte limit before materialisation, and either returns a
  stable JSON envelope capped at 1,000 returned rows or streams all rows as ordered NDJSON
  when requested through `Accept`. Either way the rows are the OUTPUT document as
  `render_output_document` renders it (a null field and an empty collection left out, a
  null inside an array kept) and encoded alike, a date or time as its ISO 8601 text and a
  decimal as its exact digits, so
  `Accept` changes the framing and the row limit, never a row. NDJSON is collected into a bounded-memory spooled
  temporary file in Starlette's worker threadpool before response headers are sent, so
  the event loop remains responsive during scoring and a scoring failure produces the
  same logged HTTP 500 contract as ordinary JSON instead of a misleading 200 with a
  truncated body.
  A single-row quote scores in the service process; a multi-row batch — the only request
  shape whose memory grows with the payload — is scored in one hard-capped spawn worker
  per request, transported to the parent as a parquet file and rendered into the same
  JSON or NDJSON response. Because that worker runs under a real memory cap, a group-by
  whose materialisation cannot be estimated runs conservatively there instead of being
  rejected; the bundle records what the served batch will do — including which runtime it
  was planned for — and ships it in the manifest. The build's own one-row schema check
  runs uncapped and would reject such a graph, so the bundle proves the served batch path
  can produce the schema by running that dry-run in the same hard-capped worker the
  service uses, and reads the schema from what the worker wrote. If that worker cannot
  run or cannot finish, the deploy fails at build time rather than at every request. The
  promise is also enforced at the far end: an image whose policy depends on that cap
  refuses to start unless the host is configured to enforce worker memory caps and can
  install one, so a
  container can never serve batches under weaker guarantees than its manifest
  advertises.
  Generated images select the fixed application admission policy
  `HAUTE_EXECUTION_MEMORY_POLICY=strict_server`, under which a request of several quotes
  is given the fixed 4 GiB batch budget or, in a container with less usable memory, what
  it can give (see [execution-engine](../execution-engine/high-level.md)), so a container
  of 2 GiB answers a batch rather than refusing every one; its batch worker, like every
  worker Haute spawns, runs a Polars pool of at least two threads, so a one-CPU container
  answers it in seconds; `/health` reports
  `memory_enforcement="admission_rss_best_effort"` for in-process live scoring, plus
  `batch_memory_enforcement` (whether the batch worker's hard cap is `required` or
  `best_effort` on this host), the bundle's `execution_policy` record and its
  `request_rows` record (see **Answers in request order**). The live figure
  is an application-level admission and sampled-RSS guarantee, not a substitute for a
  platform hard limit; the batch worker's cap is a real one.

Each build, of either backend, stages its bundle in a directory of its own under the
project's `.haute_build`, wherever the deploy runs from, and removes it once the build has
shipped or failed (`haute deploy --keep-build` keeps it); a bundle is written only into an
empty directory, so it ships its own build's files and nothing else, and consecutive or
concurrent builds from one checkout never share or remove each other's files.

Three further container-platform targets (Azure Container Apps, AWS ECS, GCP Cloud Run)
share the container build step and require `container.registry`, where the image is
pushed. AWS ECS and GCP Cloud Run are build and push only: the deploy finishes
successfully once the image is pushed, reporting that the service was not updated and
naming the image to point it at. Their service updates are not built.

**Azure Container Apps.** A deploy to `azure-container-apps` updates the container app
itself (decided 11 December 2026: nobody runs a smoke test or an impact analysis by hand,
so CI has to put the image into service before it checks it). The app is the one
`[deploy.azure-container-apps]` names, in its resource group, its name followed by the
endpoint suffix when the deploy is given one, so staging is `<container_app_name>-staging`
as a Databricks staging endpoint is `<endpoint_name>-staging`. Both apps exist before the
first deploy: whoever runs the platform makes them once, and a deploy changes an app's
image and nothing else of it. The deploy signs in to Azure as a workbench project's rollout
does (`haute._workbench_rollout.azure_sign_in`: the CI service principal's four `AZURE_`
variables, or the Azure CLI's sign-in with `AZURE_SUBSCRIPTION_ID`), and reaches the app
through the same host, `ContainerAppHost`, with the `azure` extra.

Everything that can be refused is refused before the image is built: a registry or a
resource group left empty, an app name Azure does not allow (lower-case letters, digits and
single hyphens, starting with a letter, ending in a letter or a digit, at most 32
characters, which a staging suffix holding `_` or a capital breaks), no sign-in, the `azure`
extra not installed, an app that cannot be read, one that keeps several revisions active,
one running more than one container, one that takes no requests from outside its
Container Apps environment, an app or an image whose release could not be recorded
(Azure allows a resource 50 tags and a tag's value 256 characters), and an app that holds no
settings for the registry of the image it is about to be given (`_can_pull`). Azure refuses
that update only once the image is built and pushed, and the deploy then waits on putting
back what the app ran, ten minutes on a first deploy whose placeholder never serves; the
refusal names the app, the registry and what to ask IT for. The check reads that the
registry is set on the app, not whether the identity set there holds the role to pull,
which Azure still answers at the update; a registry that lets anyone pull needs no setting
and is refused wrongly, which Ralph accepted (2026-12-11). A promotion makes the same check
on the production app, for the registry of staging's image. A dry run reads none of
this and needs no Azure credentials.

Once the image is pushed the deploy names it by digest and sets it as the app's image on a
revision of its own, waits until Azure sends the app's requests to that revision
(`wait_serving`, at most `ROLLOUT_TIMEOUT_SECONDS`), then asks the revision's own address,
which reaches that revision alone, for `/health` until it answers 200 with `status` `ok`
(at most `HEALTH_TIMEOUT_SECONDS`). A revision that never serves or never answers is
replaced by the image the app served before (`roll_back`), and the deploy fails saying what
was done. A deploy whose image the app's latest revision already runs changes nothing and
checks that revision. The result names the app's address. `haute smoke` and `haute impact`
read each app's address from Azure the same way, staging's and production's, and from
nowhere else: `[ci.staging] endpoint_url` and `[ci.production] endpoint_url` are refused
for this target, naming the setting. Given a staged run's record, they score staging at the
recorded revision's own address instead (below).

Once the revision answers, the deploy records the release on the app as Azure tags
(`RECORD_TAGS`: the image by digest, its version and the commit it was built from), while
that revision is still the app's latest, as a workbench rollout records its own; a re-run
that changes nothing records it too. A record Azure refuses fails the deploy saying the app
runs the image unrecorded, and nothing is undone: a re-run records it.

**Production takes the image staging's checks passed.** Each deploy stage used to build its
own image, so the one the smoke test and the impact analysis checked was never the one
released. `haute deploy --from-staging RECORD` builds nothing and resolves no pipeline: it
takes the image, by digest, from the impact analysis's record of the run being released
(**Production releases what the approved run checked**, below) and updates the production app
to it with the same wait, health check, roll-back and record. It refuses, changing nothing,
a record whose commit is not the one checked out. The generated production step runs it.
Run against a fake of the host, and on Azure itself through the rehearsal rig's Azure DevOps
pipeline: on 2026-12-11 taking the image staging ran, and on 2026-12-13 (builds 70 and 71)
taking it from the run's record (below).

**Production serves the model version staging serves (Databricks).** A Databricks deploy
logged a model for each stage, so production served a second log of the commit, never the
version the smoke test and the impact analysis called. Every deploy now tags the version it
registers with the commit it was logged from (`haute_commit`; Unity Catalog allows a tag's
name no hyphen), before the endpoint is pointed at it; a tag Databricks refuses fails the
deploy naming the privilege, and the endpoint is left as it was.

`haute deploy --from-staging RECORD` logs no model and resolves no pipeline. It takes the
staging model's version from the impact analysis's record of the run being released, holds
the record's commit to the commit checked out, and refuses, before it copies anything, a
production endpoint Databricks is still updating (a production run cancelled while it waited
leaves Databricks' update going: wait for it, then run the step again) and a version that is
not the one the record names: the version's `id` and `metastore_id` must be the record's,
read both through the registry's own workspace (the MLflow destination's credentials, the
workspace the copy reads from) and through the serving workspace (the serving pair's, where
the endpoints resolve a model's name), so a model renamed or a version made again under the
recorded name, or two workspaces that resolve the name to different models, is refused
rather than copied. It reads them again once the copy is made and fails, the endpoint
untouched, when they changed while it copied, and reads the copy's own identity through both
workspaces before the production endpoint is pointed at it, refusing, the endpoint
untouched, a copy the serving workspace resolves to another version. It copies that version
into the production
registered model with MLflow's `copy_model_version` (Databricks' own way to promote a
version between environments: a new version of the production model holding the same model
files and dependency lock, the model made when it is not there yet; MLflow makes the copy
by downloading the version's files to the runner and uploading them, and finds the registry
for that download through its process-global address, so the copy runs inside
`mlflow_fluent_operation` with the destination's addresses set, as a deploy's one logging
call does), tags the copy with the commit and with the version it came from
(`haute_source`, for people reading the registry: nothing reads either tag back), and points
the production endpoint at it as a deploy does, with the serving settings (workload size,
scale to zero) of this run's configuration, waiting until it serves. Model Serving still
builds that version's environment, from the same lock.

Every production run makes a new copy and points the endpoint at it: a copy found in the
registry is never reused. A version's tags, its `source` and its `run_id` are all written by
whoever makes the version (MLflow's own copy writes `source` and `run_id` itself), so none
of them shows that a version holds the staging version's files, and a production step that
reused a version by them would serve one that anyone able to make versions in, or tag, the
production model had made. Run again, the step makes a second copy, serves it and applies
the serving settings again, so a change to the serving settings on the production job takes
effect on a re-run. Whether Unity Catalog keeps something only Databricks writes that would
let a re-run reuse its own copy is checked against a workspace (DPL-18). The targets whose
production step releases what staging's checks passed are `PROMOTING_TARGETS`: `databricks`
and the `SERVICE_UPDATED_TARGETS`. Run against fakes of the registry and the workspace only:
no Databricks workspace has met it.

**Impact analysis.** `haute impact` (via `src/haute/deploy/_impact.py`) scores a shared dataset through
both a staging and a production endpoint (Databricks serving or a container's `/quote`
HTTP endpoint), computes per-column percent-change statistics and categorical-segment
breakdowns, and renders a terminal or Markdown report. What it reports is advisory, not a
deploy gate — it exists so a human reviewer can see exactly what a release changes before
approving it. The quotes are paired by position, so every batch must be answered with one
prediction per quote sent and every source must hold one row per sampled quote: any other
count fails the analysis rather than comparing the wrong quotes. Production is left out only
on an authoritative record that it has never been released (see [cli](../cli/high-level.md)),
never because it could not be reached.

**Production releases what the approved run checked.** For a target whose production step
releases what staging's checks passed (`PROMOTING_TARGETS`), production used to take
whatever staging ran for the commit, gated by pass tags the checks wrote on it. Two passing
runs of one commit (an alias moved between them) left the second's artefact on staging, so
approving the first run's report released the second's; and the tags could be written by
anyone holding the staging model's APPLY TAG or the app's write access. Now a run's staging
job hands a release record from step to step (`haute.deploy._release_record`), a JSON file
each step writes and the next is given, and the production step releases exactly the
artefact the impact analysis's record names:

1. The staging deploy, `haute deploy --endpoint-suffix <suffix> --record staged.json`,
   records what it put into service: the target, the project's model name, the commit, the
   CI job that made the record (the provider's run, attempt or job, read from its own
   variables; none outside CI), and the artefact by an identity nothing can point
   elsewhere. On Databricks that is the staging endpoint, the staging registered model, the
   version this deploy registered, and the version's `id` and `metastore_id` as Unity Catalog
   gives them. The deploy reads them through the registry's own workspace and through the
   serving workspace before it points the staging endpoint at the version, and fails, the
   endpoint as it was, when the two differ: the endpoints and the registry then resolve the
   model's name in different places, so what staging serves would not be what production
   copies. On Azure Container Apps the staging
   app, the image by digest, its version and the revision that runs it.
2. The smoke test, `haute smoke --staged staged.json --record smoked.json`, refuses unless
   staging serves exactly that artefact. On Databricks the staging endpoint must serve that
   version alone and not be updating, and the version must still carry the recorded `id` and
   `metastore_id`, read through both workspaces.
   On Azure the app's latest revision must be the recorded one, active, provisioned and on
   the recorded image. It scores the test quotes against it: on Azure at the revision's own
   address, read from the revision itself and never from the app or a label, which reaches
   that revision alone, so an answer from the revision before it, which the app's address
   can still route to while traffic moves, is never taken for the new one's. It reads
   staging again once scoring ends and fails unless staging still serves the same artefact.
   Only then does it write its record: the deploy's, marked as the smoke test's.
3. The impact analysis, `haute impact --staged smoked.json --record checked.json`, takes only
   the smoke test's record, makes the same reads before and after it scores, and writes the
   record marked as its own, with its release code: the first eight hexadecimal digits of
   the SHA-256 of the record's canonical JSON, which names the artefact, the commit and the
   CI job that checked it. Two checks share a code only by a one-in-four-billion chance (32
   bits), which is the confirmation the code is for: that the person starting production read
   the report of the record being released, not a secret. The code heads the impact
   report and ends the step's log. An impact dataset of no rows is refused, since a
   comparison of no quotes passes nothing.
4. The production step, `haute deploy --from-staging checked.json --record released.json`,
   takes only the impact analysis's record and releases the artefact it names, whatever
   staging serves now: approval is of that run's checked artefact and its report, so a later
   deploy to staging neither changes what is released nor stops it. It holds the record's
   commit to the commit checked out, and refuses one behind the commit production runs
   (Never behind what production runs, below). Given `--release-code CODE` (GitLab's production job
   passes the code the person starting it typed), it refuses, changing nothing, an empty
   code, saying how to give one, and a code that is not the record's. It records the release
   it made (the production model's version and its `id`, or the image and the revision on the
   production app), with the release code, as `released.json`.

Each step refuses, changing nothing, a missing file, one that is not a release record (an
unknown format, a field missing or of the wrong kind), a record of another target or another
project's model, or a record of any step but the one before it ("this is the staging
deploy's record: the production step takes the impact analysis's"); none ever falls back to
reading what staging runs. A record says which step wrote it, not that the step ran: it is
checked so a mis-ordered or hand-edited pipeline fails in words, and what vouches for it is
the CI run that made it and the provider's artifact store that carried it (below). No pass is
recorded on staging any more: a new model version carries only `haute_commit`, and the app's
record only the release a deploy writes. `haute smoke` and `haute impact` run without
`--staged` score as before and write no record.

**One checked release per run.** On every provider the staging deploy, the smoke test and the
impact analysis run as one job, the records passing as files in its working directory: GitHub's
`staging` job of `deploy-staging.yml`, GitLab's `staging` job, and Azure DevOps' `Staging`
stage, one `deployment` job under the `staging` environment (below). Only the impact
analysis's record leaves the job, published once the job has passed together with the report
it was written beside, as the artifact `checked-release` (`checked.json` and
`impact_report.md`). A failed job publishes its report under a name of its attempt
(`impact-report-<attempt>`), so running it again never collides with what it published.
Running the job again deploys and checks again from the start: a check is never run again on
its own against an artefact another attempt deployed.

A run is bound to one checked release, so the report someone approved is of the artefact
production releases:
- On GitHub and Azure DevOps, before the staging deploy touches staging, `haute ci check-run`
  asks the provider whether this run has ever published `checked-release`, and refuses when
  it has: "This run has already checked a release for approval: start a new run to deploy
  staging again." What it asks is evidence the provider keeps for as long as the run, since
  an artifact that is merely absent now may have been published and deleted:
  - On GitHub, where a run's artifact can be deleted on its own and the run then run again,
    it reads every earlier attempt of the run (the jobs of each attempt, with their steps)
    and refuses when the `Staging` job's step publishing `checked-release` started in any of
    them, whatever it then concluded; it also refuses when the run holds the artifact now.
  - On Azure DevOps a pipeline artifact cannot be deleted or overwritten on its own, but the
    project's retention keeps artifacts for fewer days than it may keep runs (artifacts 60 at
    most, runs up to 731), and a passed stage can be run again, so an artifact absent now is
    no evidence either. It reads the build's timeline: the staging job's record lists its
    earlier attempts (`previousAttempts`), each the timeline of its own, and it refuses when
    the step publishing `checked-release` started in any of them, whatever it then
    concluded; it also refuses when the build holds the artifact now.

  It passes only on those answers; a token refused, any other error or no answer refuses,
  since a check that passed on a failure would let a second release into the run. A staging
  job run again after it published is therefore refused before it deploys, and one run again
  after it failed before publishing, which published nothing to approve, deploys and checks
  again.
- On GitLab a staging job run again is not refused: the job token lists a pipeline's jobs
  only where a project grants it that fine-grained permission, which is not GitLab's default,
  and `CI_JOB_RETRY_COUNT`, from GitLab 19.3, says a job is a retry but not whether the
  attempt before it published. The release code binds the approval instead, on every GitLab
  version and with the default permissions: whoever starts production gives the code of the
  report they read, the production job takes the staging job's latest record and nothing
  else, and a staging job run again since the report was read has made another code, which
  is refused.

**Starting production.** GitHub's production workflow, `deploy-production.yml`, is started
with the Deploy run to release: its address, or its run ID (the number after `/runs/` in it),
not a commit. Its first job, `verify`, holds no environment and no secret, is given the
workflow token's `actions: read` and `contents: read` alone, and checks, before anything of
the repository is checked out or installed:
- the run is of this repository's `deploy-staging.yml` (its workflow id is the one GitHub
  gives that file), ran on the main branch and from this repository;
- its commit is still on main: the repository's compare of that commit with main answers
  `identical` or `ahead`, and the commit checked out later is the one the compare names;
- the run's `Staging` job succeeded in the run's latest attempt;
- the run holds exactly one `checked-release` artifact, not expired.

It then downloads that artifact through the same API, by its id, and hands the record and
the commit to the production job as its outputs, written only once every check has passed,
so a refusal leaves the production job nothing to release. These checks and the download are
one step of Python's standard library alone, given the token, the repository and the input,
which reads GitHub's API itself: no action, no `gh`, no `jq`, and nothing of the repository.
The production job checks that
commit out, installs it and releases the record it was handed, so code never merged is
never installed beside production's secrets. A production job run again on its own uses
what `verify` handed it, checking nothing again; the whole workflow run again checks again.
GitLab's production job is played by hand and needs the `staging` job alone, so it is given
that job's artifacts and no other's; it is run from the job's page with the variable
`HAUTE_RELEASE_CODE` set, and its Run button, which gives no variable, is refused naming
that. Azure DevOps' `DeployProduction` stage depends on `Staging`, its `deployment` job under
the production environment downloads `checked-release` alone, and the environment's checks
are the approval. What the providers' documentation leaves open is rehearsed on the Azure
DevOps rig with Azure Container Apps before it is released (Ralph's yes, 13 December 2026):
`check-run`'s answers under `System.AccessToken`, a download step taking the one artifact in
place of a deployment job's automatic download, a failed staging stage run again and a passed
one run again, whether running a stage again runs `DeployProduction` again, a production
stage run again, and what the Exclusive lock with `lockBehavior: sequential` does when one
run's production stage waits for approval while a later run reaches it. GitHub's and GitLab's
files meet their providers only once a rig of theirs exists. Rehearsed on 13 December 2026
with Haute b84537103 (builds 70 and 71 of the rig's pipeline 6): the whole flow passed, the
checks scoring the new revision at its own address and production taking the image by the
digest the run checked; the passed Staging stage of build 70 run again was refused by
`check-run`, which read the earlier attempt's publishing task in the build's timeline, before
staging was touched, and running it again queued `DeployProduction` again, which was skipped;
build 71, a second run of the same commit, built and released its own image and left the
release tag, which named that commit; and build 71's production stage run again on its own
changed nothing, published `production-release-2` and left the tag. It also showed a failed
staging job's report step failing where no report was written, fixed since (719d3bd39).
Rehearsed the same day with Haute 3a45324d2 (builds 72 and 73, an approval check added to the
production environment for it): both runs staged and waited for approval at once; the later
was approved and released while the earlier still waited, so a run waiting for approval holds
no lock; the earlier, approved after it, released its own older build, which is what Never
behind what production runs, above, now refuses for an older commit. Rehearsed the same
evening with Haute e0a984ee1 (build 78): with production's ingress refusing every address,
the impact analysis failed naming production's address (HTTP 403), the step looking for a
report found none, so none was published and nothing was published for approval, and
production was skipped; with production answering again, the Staging stage run again passed
`check-run`, which found no publishing step in the earlier attempt, deployed, checked and
published, and production released the digest that attempt checked.

**Receipts and retention.** The production step's `released.json` is published before the
release tag is pushed, under a name of its attempt (`production-release-<attempt>`; on GitLab
the job's own artifact), so a tag push that fails leaves the receipt of what was released.
GitLab is the exception: it uploads a job's artifacts once its script has ended, so the
receipt of a job whose tag push fails is kept (`when: always`) but that of a job that times
out or is cancelled before the upload is not; the release itself stands, and the production
model's versions or the app's record show what it was. A
run can be released while its provider keeps its artifacts, for as long as the provider's
retention for them, which the generated files leave to the provider's settings. Once they
are gone the production step fails (GitHub's `verify` finds no `checked-release`; Azure
DevOps and GitLab fail the download), and a new run is made: nothing is ever rebuilt from
what staging serves or from a newer attempt. The release also needs what the record names to
be there still: Haute deletes no staging model version, and an image a registry's retention
has deleted fails Azure's update of the production app.

**The release tag.** `haute ci release-tag released.json` prints the tag the production job
pushes: on Databricks `deploy/v<the production model version the step recorded>`; on Azure
Container Apps `deploy/<short commit>`, which marks the commit released, not the image (two
runs of one commit build two images and share the tag); the receipt names the image. A tag
already there is left in place when it names the commit being released and fails the job
when it names another.

**Never behind what production runs.** Approving a run releases what that run checked even
after a later run has been released: on the rig, two runs waited for approval at once, the
later was approved and released, and the earlier, approved after it, then put its own older
build back. So before it changes anything the production step reads the commit production
runs now and holds the record's commit to it (Ralph, 13 December 2026): rolling production
back is a revert on main, released as any change is, never the approval of an older run.
- What production runs: on Databricks, the `haute_commit` of each production model version
  the production endpoint serves; on Azure Container Apps, the commit of the release recorded
  on the production app. Production runs nothing recorded when there is no endpoint or app
  yet, it serves no version, or what it serves carries no commit.
- An Azure record is written once its release serves, so a release whose record could not be
  written (its production step says so) leaves the app serving one image under the record of
  another, and the record's commit would say production runs the release before it. So the
  production step refuses, changing nothing, when the app serves an image other than the one
  it releases that its record does not name, or, with no record, any image but Microsoft's
  sample one: "The container app <app> serves <image>, which its record does not name ...:
  run the production step that released it again, which records it, then release this
  run." That step, given the image the app serves, changes nothing and records it. An
  image with no record is a release until it is known to be the placeholder the setup puts
  on a new app (`mcr.microsoft.com/k8se/quickstart`, or the portal's
  `mcr.microsoft.com/azuredocs/containerapps-helloworld`), which runs nothing recorded: a
  repository other than the released image's proves nothing, since a project may move its
  images, and the refusal of another unrecorded image says to put the sample image on the
  app first if it is no release (confirmation round of the second branch review).
- Released: when production runs nothing recorded; when it runs the record's own commit
  (another build of it, as a second run of one commit makes); and when its commit is an
  ancestor of the record's (`git merge-base --is-ancestor`), the release moving forward.
- Refused, changing nothing: a record whose commit is an ancestor of production's ("Production
  runs commit <production>, which comes after this run's commit <record>: releasing this run
  would put an older release back. To go back, revert the change on main and release the run
  that revert starts."); one whose commit and production's are each outside the other's
  history, as after main's history was rewritten, saying so and that removing the
  `haute_commit` tag from what production runs (the version, or the app's `haute-commit` tag)
  lets the next release through when that is meant; and one where production's commit is not
  in the history checked out, which a checkout of the latest commit alone gives, saying to
  check out the whole history.
- Each generated production job checks out the whole history for that comparison: GitHub's
  production job with `fetch-depth: 0`, Azure DevOps' `DeployProduction` job with
  `fetchDepth: 0`, GitLab's production job with `GIT_DEPTH: 0`.
- The commit production runs is read from tags that whoever may edit production's model
  versions or app can change. The rule guards against approving the wrong run, not against
  someone who can change production itself (Who these checks hold off).

**Who these checks hold off.** They keep a trusted pipeline from releasing an artefact other
than the one approved. They do not hold off someone who can change the pipeline: whoever can
edit the production workflow on a branch and start it there, or change the pipeline file on
main, can remove a check or write a record by hand. Those who can change workflows are
trusted, as the workbench pages already say
(`docs/workbench-deployment/targets/azure-container-apps.md`).
Where they are not, the control is one the YAML cannot change: production's credentials held
where only the main branch reaches them (a GitHub environment with a deployment branch rule,
a GitLab protected environment with protected variables, an Azure DevOps service connection
and environment with a branch control check).

## Design rationale

- **Loud failure over silent fallback**, consistent with the rest of the codebase. A
  `modelScore` node with neither a bundled model artefact nor a bundled feature contract
  is rejected at scoring-plan build time rather than falling through to an identity
  passthrough that would silently omit the model from every quote
  (`_scorer.py::_intercept`, the `not _model_score_has_configured_source` branch). A
  bundled feature contract with a missing model artefact still validates the contract and
  then raises — it never manufactures a null prediction.
- **One scoring engine, not one per target.** `_scorer.py` reuses the same
  `_build_node_fn` / lazy-graph-execution infrastructure as the development executor,
  intercepting only the handful of node types that need live-input injection or
  artefact-path remapping (`NodeBuildHooks(before_build=_intercept)`). This keeps
  dev/deploy behavioural drift structurally impossible for every other node type.
- **Request order is proved, not restored.** Deploy scoring has always collected on the
  streaming engine, which reorders an unordered join even at ten rows, so before the proof
  a multi-quote request through such a join could be answered against the wrong quotes.
  Carrying a private request identity through every node and realigning by it at the end
  was rejected: it adds a column to every operation and fails every pipeline whose code
  selects named columns or aggregates request rows. A count check alone was rejected: a
  dropped quote and a repeated one leave the count unchanged (requests `A, B` inner-joined
  to a lookup holding `A` twice give `A, A`). Polars' `validate` is not the uniqueness
  proof for a bundled lookup: it sends the join through the streaming engine's in-memory
  join node, at 39% to 76% more peak memory from 1,000 requests against a ten-million-row
  lookup to forty million rows against 5,000, where the build-time check reads the
  lookup's keys once. A batch the proof does not cover is answered quote by quote rather
  than refused: each quote alone gives the answer it would in its own request, so the
  cost is time, never a wrong answer, and nothing new runs through the pipeline's nodes
  (a nested level matched to its quote by key, which a node can rewrite, is the case
  that needs it). The proof tightens the contract: a pipeline that declines a quote by
  filtering it out answers a batch quote by quote, where that quote fails the batch.
- **The pruned graph JSON, not the `.py` file, is the deployment unit.** This was a
  deliberate design decision: `_utils.py::build_manifest` embeds `resolved.pruned_graph.model_dump()` into
  `deploy_manifest.json`, the Workbench nodes holding the form's tables resolution gave
  them and every Workbench Input's `sample` left out (`shipped_graph`; the quote typed while
  building, which nothing deployed reads), so a deployed pipeline never reads a form
  folder, and at runtime `HauteModel.load_context`
  (`_model_code.py`) reconstructs the graph via `PipelineGraph.model_validate(manifest["pruned_graph"])`
  rather than re-parsing any source file. The graph JSON is inspectable without the
  original source and cannot drift from what was validated. Its embedded preamble still
  executes at runtime, so the bundle carries the project's `utility` package with it
  (see **Project modules**).
- **Reproducible container builds.** `container.base_image` must be pinned to an explicit
  patch version or a digest (`src/haute/deploy/_config.py::_validate_base_image_pinning`) — floating tags
  like `python:3.11-slim` are rejected outright, because the image bytes tested today
  must be the image bytes served tomorrow. The same holds for the Python packages: every
  distribution the image installs is locked when the bundle is built (see **Dependency
  locks**), never resolved at the image's build, so two builds of one bundle install the
  same runtime.
- **Schema-cache identity tracks served bytes, not just graph shape.** The output-schema
  dry-run cache key folds in `artifact_identity_fingerprint()` — the runtime fingerprint
  of every bundled artefact's resolved path, size, mtime, and shared content signature — so retraining a model in
  place under an unchanged `run_id`/`version="latest"` config still busts the cache
  instead of baking a stale `ModelSignature` into the manifest. The cache is the
  project's (`<project root>/.haute_cache/output_schema.json`, wherever the deploy runs
  from), holds one entry per fingerprint, so a project deploying several pipelines reuses
  each unchanged one's, and is written atomically, so an interrupted or concurrent build
  never leaves a partial file.
- **Pipeline-relative source paths become container-relative manifest paths.**
  `_bundler.py::_resolve_path` deliberately prefers a source path resolved against the
  pipeline file's directory over one resolved against the developer process's working
  directory. During container packaging, `_container.py` remaps each bundled artefact to
  `artifacts/<name>`; the generated Dockerfile sets `WORKDIR /app` and copies the
  artefacts beneath `/app/artifacts`, so runtime manifest resolution is intentionally
  relative to `/app`. The remapping and Dockerfile `WORKDIR`/`COPY` instructions are one
  invariant.
- **Container-first, ML-platform-second.** This was a deliberate design decision: a
  container is just an API surface that any team already knows how to operate, needs
  no ML-platform lock-in or MLOps-specific knowledge, and runs anywhere (ECS,
  Container Apps, Cloud Run, Kubernetes, a VM, a laptop) instead of being tied to one
  platform's compute pricing — and it lets the implemented container-platform targets
  share one build instead of requiring a bespoke packaging pipeline per platform.
  SageMaker and Azure ML (`sagemaker`, `azure-ml`) are named future targets only:
  `haute init` does not offer them, and a `haute.toml` naming one is refused as its deploy
  settings are read (`DeployConfig.from_settings`, by every command that reads them) and by
  resolution's settings check (`check_deploy_settings`), a dry run included, which makes no
  promise about their eventual packaging design. `haute init` labels AWS
  ECS and GCP Cloud Run build and push only in its generated files and `--target` help,
  because their service update is not implemented. Databricks remains
  first-class for teams already on that platform; its model
  (`_model_code.py::HauteModel.predict`) takes and returns JSON values, a list of quotes and
  a list of rows, so no pandas frame stands between a request and the pipeline there either.
- **No target abstraction until three targets exist.** This was a deliberate design
  decision to avoid premature abstraction: with only two implemented targets
  (Databricks, container) plus scaffolded container-platform variants, any `Protocol`
  or base class would be guessing at a shape the codebase doesn't yet have enough
  concrete implementations to justify. Dispatch in
  `src/haute/deploy/__init__.py::_dispatch_resolved`
  is a plain if-chain; container-platform targets share `deploy_to_platform_container()`
  but there is no `Protocol` or base class because the concrete shape of a third
  genuinely different target isn't known yet.

## Interactions

- **[pipeline-config](../pipeline-config/high-level.md)** — supplies
  `haute.parser.parse_pipeline_file()` and the `PipelineGraph` model that
  `resolve_config()` consumes; deploy never re-implements pipeline parsing.
- **[execution-engine](../execution-engine/high-level.md)** — deploy's scorer
  (`_scorer.py`) is a thin `NodeBuildHooks` wrapper around `_build_node_fn` and
  `execute_lazy_graph()`; it depends on the engine's lazy-graph execution, dataframe
  execution cache, and execution-context/admission machinery
  (`haute._execution_admission`, `haute._execution_context`).
- **[mlflow-model-registry](../mlflow-model-registry/high-level.md)** — `_bundler.py`
  bundles the model and feature contract the model resolution answers for a run or
  registered `modelScore` node, at bundle time (`_mlflow_model.resolve_model`,
  `_mlflow_io.fetch_resolved_files`), refuses one that resolves to a pyfunc folder, and copies a
  file-sourced node's model file and contract from the project; `_mlflow.py`
  registers the deployed pipeline itself as a new MLflow model version. `_scorer.py`
  loads bundled models via `haute._mlflow_io.load_local_model_cached`, which binds each
  to its bundled contract exactly as the preview does.
- **[modelling](../modelling/high-level.md)** — `_scorer.py` and `_bundler.py` both
  depend on `haute.modelling._feature_contract` (contract loading, matching, and
  categorical-level declarations) to detect train-vs-score drift.
- **[optimiser](../optimiser/high-level.md)** — `_scorer.py` intercepts
  `optimiserApply` nodes and applies the bundled result through `haute._optimiser_io` and
  `haute._node_apply.apply_optimiser_artifact`; `_bundler.py` downloads a result chosen
  from MLflow at bundle time (`_optimiser_io.download_mlflow_optimiser_result`).
- **[io-layer](../io-layer/high-level.md)** — `_bundler.py` validates retained Data
  Inputs through the canonical provider registry and snapshot cache. `deploy/_schema.py`
  reads the top-level shape of a Quote Input's JSON sample
  through `read_source`, which takes the path alone and no execution profile.
- **[cli](../cli/high-level.md)** — `src/haute/cli/_deploy.py`, `_smoke.py`,
  `src/haute/cli/_impact.py`, and `_status.py` are the production CLI consumers of this
  component's callable surface (`deploy_resolved()`, `resolve_config()`,
  `validate_deploy()`, `score_test_quotes()`, endpoint scorers/status, and the
  impact formatters). Deploy itself has no Click concerns; it exposes plain
  functions and dataclasses.
- **Downstream consumers of a deployed pipeline** — the generated container's `app.py`
  and the MLflow `HauteModel` (`_model_code.py`) are themselves the runtime surface that
  policy-admin systems call; they are generated/packaged by this component but execute
  independently once shipped.

## Failure model

This codebase prefers loud failure over silent fallback, and deploy is where that matters
most: a silent wrong answer here mis-prices real policies.

- **Configuration errors** (unknown `haute.toml` keys, a value of the wrong type, a
  `[test_quotes] dir` that is empty, an environment override that is not a boolean where
  one is read, an override key `DeployConfig` does not have, missing required CLI fields, an
  unpinned `container.base_image`, an unknown or not-yet-implemented deploy target) raise
  `ValueError`, `TypeError`, or `haute.errors.DeployError` at config-construction or
  resolve time — before any expensive work (pipeline parsing, artefact download, Docker
  build) starts. Each names the key or variable at fault; none is defaulted away. `deploy()` explicitly validates the target *before* resolving the config,
  so an unknown target never gets misreported as "no output node found".
- **Missing, escaped, or drifted artefacts** raise `FileNotFoundError` (bundler: an
  in-project artefact file is absent on disk) or `haute.errors.DeployError` (a pipeline,
  local artefact, explicit feature contract, or MLflow artefact identifier violates the
  project/path policy; or a retained Data Input has an
  invalid provider config, cannot satisfy its canonical `arguments.schema` declaration,
  or cannot complete a bounded one-row readability probe; scorer:
  `FeatureMismatchError` when a live request schema disagrees with a bundled training-time
  feature contract).
- **Structural graph errors** split across the two stages: no/multiple output nodes and an
  explicitly mapped `liveSwitch` whose live input matches no connected node, or one the
  output reaches that maps no input to `live`, raise
  `ValueError` from `_pruner.py`; zero or ambiguous fallback source nodes raise
  `ValueError` from `_config.resolve_config()`. An input node with incoming edges is a
  validation finding aggregated into `DeployError`, not a resolution-time `ValueError`.
- **Unscoreable `modelScore` nodes** — a node with no bundled model artefact and no
  usable model source configured — raise `DeployError` at scoring-plan build time, never
  a silent identity passthrough. A node with a bundled contract but no bundled model
  artefact validates the contract, then raises `RuntimeError` naming the node: the
  contract check happens first so drift is reported precisely even though scoring is
  impossible either way.
- **Rows a deployment cannot answer in order.** A bundled lookup holding a join key twice
  fails resolution with one `DeployError` naming every such lookup, its join and an
  example key. An artefact whose bytes changed after resolution recorded its digest fails
  the copy into the bundle with a `DeployError` naming it. In a batch answered quote by
  quote, a quote answered with no row or several fails the request with
  `QuoteAnswerRowsError`, naming its place in the batch and its row count (HTTP 422
  `quote_answer_rows` from a container; the Databricks model's `predict` raises it): sent
  alone, it is answered with every row it gives. A deployment answering a batch as one
  frame whose answer has another row count fails that request with both counts (HTTP 500
  `deploy_internal_error` from a container).
- **Settings no deploy can use** are refused by resolution's first step
  (`check_deploy_settings`), before the pipeline is parsed, so `haute deploy --dry-run`
  refuses what a deploy would, exiting 1 and naming the setting: a target that is not one
  (naming the targets) or is only planned (`check_deploy_target`, which reading the
  settings runs first, so every command refuses such a target in these words), an empty model name (in `haute.toml`, or
  `--model-name ""`, which is applied rather than replaced by the file's), a negative
  `[safety.approval] min_approvers`, and the target's own settings: a container target's
  unpinned `base_image` or a `port` outside 1 to 65535, and a Databricks
  `serving_workload_size` other than `Small`, `Medium` or `Large`. A setting a CI job may
  supply from its environment, such as a registry, is checked by the deploy that reads it.
  A `haute.toml` naming a pipeline file that is not there, or a setting of the wrong
  type, is one `Error:` line and a hint, never a traceback.
- **Pre-deploy validation failures** (structural checks and test-quote
  scoring/expected-output mismatches) are all collected
  and raised together as a single `DeployError`
  listing every failure, rather than surfaced one at a time across repeated deploy
  attempts.
- **Expected backend operational failures** (missing credentials, unavailable Docker,
  and failed image build/push) are typed `DeployError` instances and receive the CLI's
  concise deployment-failure rendering. An unexpected backend exception is not converted
  into that user-error shape; it propagates with its original type and traceback so an
  implementation defect remains diagnosable.
- **Runtime request errors** in the generated container usually surface as structured JSON
  error envelopes: oversized bodies → 413, malformed `Content-Length` → 400, JSON syntax
  errors → 422, a body that is neither a quote nor an array of quotes → 400
  `quote_request_not_records`, admission/memory-limit rejection → 507, cancelled
  execution → 499, bounded-streaming-unsupported → 422, and other caught runtime failures
  → 500 with `error_code: "deploy_internal_error"` for anything else. Every 507 carries,
  beside its `memory_limit` payload, a `message` naming in words the limit that refused or
  stopped the request and the setting that changes it (for a batch,
  `HAUTE_DEPLOY_BATCH_MEMORY_LIMIT_MB`, or the variable in force), and the service logs
  it. An answer holding a NaN or an infinity, which JSON cannot carry (a division by a
  zero exposure, say), is refused before any byte is encoded as 422 `output_not_finite`
  naming the output column (a path into it when nested), the quote's index in the request
  and the value, in the JSON and the NDJSON modes alike, and logged with the same; the
  Databricks model's `predict` raises the same `NonFiniteOutputError`. A 500 never carries the
  exception's text, which can hold file paths and internal names: it gives a fixed message
  and the request's `request_id`, and the failure is logged via `logger.exception` with that
  id, so an operator finds the detail from the id a client reports. Every response carries
  its request's id as the `X-Request-ID` header, a fresh one per request. The MLflow `pyfunc` path (`_model_code.py`) has no equivalent
  envelope — exceptions propagate to whatever the Databricks serving runtime does with
  an unhandled `predict()` exception. A body that cannot be read as JSON (malformed, not
  UTF-8, an integer past Python's digit limit, nesting past its recursion limit) is the
  422 `invalid_json` envelope; invalid array element shapes can fail later during Polars
  materialisation.
- **Docker/subprocess failures** (`docker info`, `docker build`, `docker push`) raise
  `DeployError` with the captured stderr; a `DeployError` telling the caller to run in
  CI is raised specifically when Docker itself isn't available. The `haute deploy` CLI
  separately blocks every non-dry-run target outside a recognised CI environment;
  `smoke` and `impact` do not apply that CI guard and can be run wherever their endpoint
  credentials and configured datasets are available.
- **Platform-container service update** (AWS ECS / GCP Cloud Run) is manual: the deploy
  refuses to start without `container.registry` (a local-only image could never reach the
  service), and after a successful push it succeeds and names the image tag so the operator
  can update the service. A failed build or push fails the deploy. Azure Container Apps'
  deploy updates the container app itself (above), with the same registry refusal.
- **Known unsupported deploy inputs** fail rather than being made self-contained: plain
  JSON static sources are not batch-deployable; a project-local import other than the
  `utility` package is refused when the deploy is resolved; bundled local `modelScore` serving supports
  every family the model family registry loads from a file (CatBoost `.cbm`, RustyStats
  `.rsglm`, XGBoost `.ubj`, LightGBM `.lgbm`, EBM `.ebm`, t-boost `.tboost`), while a Model
  Scoring node whose MLflow reference resolves to a pyfunc model folder is refused for a
  bundle, naming the node, the run and the folder.
- **Impact-analysis arithmetic** raises `ValueError` rather than producing a misleading
  percentage when predictions contain non-finite or missing values
  (`src/haute/deploy/_impact.py::_raise_for_non_finite_predictions`). The outputs compared
  are every numeric output production answers: one staging leaves out, answers null on
  any quote, or answers as other than a number fails the command naming it, so a premium
  staging lost is never left out of the report as an output it does not compare. The
  quotes of an impact dataset are sent as the deployment writes JSON (`dataset_records`): a
  date, a date-time or a time as its ISO text, as a served request takes one, whichever
  transport sends them; a NaN or an infinity in the dataset, which no request carries, is
  refused naming its column. A quote production prices
  at zero and staging does not has no percentage either, but it is an ordinary release event (a
  newly priced cover, a reversed decline), so it is reported, not refused (decided
  2 November 2026): counted as priced from zero beside each output's statistics and left out of
  its percent figures, and a zero production total beside a non-zero staging total reads
  "from zero" (`_from_zero`, `_total_percent_change`).

## Scoring runtime

`pip install haute` is unchanged: it brings the editor, assistant, training, tuning and
MLflow stacks. A container image installs only what scoring imports (decided
24 September 2026). Its Dockerfile installs a pinned scoring runtime — `polars`,
`pyarrow`, `numpy`, `pydantic`, `fastapi`, `uvicorn[standard]`, `structlog`, `xxhash`,
`psutil`, `msgspec`, `joblib`, `packaging` (the price-contour guard's version check)
and `price-contour` — then `haute` itself with
`--no-deps`. To that it adds each bundled artefact's model runtime by file suffix. A Model
Scoring node or an Optimiser Apply chosen by run or registered model is resolved when the
bundle is built, a run with no artifact path included, so its file is bundled and a model's
engine follows from the file the resolution named; nothing a served graph reads comes from
MLflow, and no container image installs `mlflow` for it. Every one of these roots is pinned to the version installed in the deploying
environment, and their whole closure is locked for the image (see **Dependency locks**),
bounded by haute's own requirement ranges, since haute is installed beside it.
`price-contour` is pinned to the version haute's compatibility guard verified
(see [optimiser](../optimiser/low-level.md#the-price-contour-guard)); a build from an editable
checkout or a direct URL refuses to deploy with a `DeployError`, because the container
reinstalls from the package index by version and would not run the same solver code. To the runtime and the engines it adds what the served code itself imports (decided
11 December 2026: a package the project's code imports is installed in the project, and a
deployment is in line with it). The imports read are the static absolute imports of the
served preamble, of every bundled `utility` file and of each served node's own code (its
`code` and its free-code steps). Each is traced to the installed distribution that provides
its top-level package, and that distribution is a root of the lock beside the engines,
pinned to the version installed in the deploying environment. Where several distributions
share a top-level package (a namespace package), the ones that hold the imported module are
taken, and every one of them when none can be told apart. `haute` and the scoring runtime's
own distributions are roots already, pinned as they always were, and this rule does not judge
them: a machine whose Polars came from a local wheel deploys as before. A module that imports in the deploying environment and
that no installed distribution provides, or whose distribution was installed from a path or
a URL and so cannot be installed again from the package index by its version, is refused
when the deploy resolves, naming the module and where it is imported. A module that does not
import there is left to the dry run, which runs the same code. The same roots reach a
Databricks model's locked requirements and the release's recorded runtime
(`runtime_versions`), so every target serves the packages the editor ran. haute's own
requirements the image leaves out are a reviewed list (`HAUTE_SCORING_OMISSIONS`: the
editor (with `azure-identity`, its sign-in to Azure DevOps), assistant, training, tuning,
workbench-store, workbench-export (`openpyxl`) and registry stacks, and the engines no
artefact needs); `pip check` would report exactly those, so the image checks itself
instead (below). A test serves the container smoke example in process with every other
`haute` dependency made unimportable, and the weekly container-smoke lane builds and serves
the real image.

## Dependency locks

A deployment installs a lock, never a resolution made where it is built (decided
2 November 2026). One resolver (`haute.deploy._lock`, `uv pip compile`) locks each target's
closure for the platform it runs on, Linux x86_64 (`x86_64-manylinux_2_28`), and its Python:
a container image's (its official `python` base image's, else the project's) and the
Databricks model's (the project's). Only wheels are accepted: a dependency without one for
the target fails the build naming it, rather than being built from source there; a test
resolves every profile against the index for each supported Python whenever the
dependencies change, so a release without a wheel is caught before a deploy meets it. Every
distribution is pinned by version and hash, the index is recorded without its credentials,
and a deploying host on another platform (Windows, macOS) never decides what Linux installs:
the lock is resolved for the target, so a Linux-only dependency such as `uvloop` is in it.
Locking needs `uv` on the deploying host, which the generated CI installs.

- **Container**: the bundle carries `requirements.lock` (the runtime), `haute.lock` (haute
  alone: the index release, hashed, for a released haute; for one installed from a Git
  repository, an archive or a local wheel, a wheel repacked from its installed files and
  bundled, by its digest, since the index holds other code, or none, under that version
  number, and the image must run the haute that validated the release) and
  `dependency_lock.json`, the record of what was resolved, for which Python and platform,
  with which resolver and from which index. The image installs both locks with
  `--no-deps --require-hashes`, so a changed file fails the build, and then checks itself
  (`haute.deploy._runtime_check`): every locked distribution installed at its version and
  nothing else but haute and the base image's tooling; every requirement of every locked
  distribution, under this interpreter's markers and the extras the roots and the closure's
  own requirements select,
  installed at a version it admits; and each of haute's own requirements installed and
  admitted, or one of the reviewed omissions. A missing transitive dependency or an
  incompatible version fails the build. A rebuild of the bundle installs the same runtime.
- **Databricks**: the logged `conda_env` names every distribution of the closure locked for
  Model Serving (haute with all its dependencies, the served runtime and the bundled
  engines), each at its locked version, so Model Serving resolves nothing; the manifest
  records the lock. `pip check` holds for this full profile.
- **Hosted app**: its bundle script locks haute with the `databricks` extra with the same
  options ([hosted-databricks-app](../hosted-databricks-app/low-level.md)).

## Model families in deployment

A Databricks Model Serving deployment installs `haute` at the deploying version, whose core
dependencies bring each model family's engine with the platform marker: `xgboost-cpu`
(capped below 3.3) on Linux and Windows and `xgboost` on macOS, plus `lightgbm` (below 5),
`interpret-core` (0.7.x) and `t-boost` (0.8.x). A container image adds the engine each bundled model needs
from its suffix instead: `.cbm` → `catboost`, `.ubj` → the installed XGBoost distribution
plus `pandas`, `.lgbm` → `lightgbm` plus `pandas`, `.ebm` → `interpret-core` plus `pandas`,
`.tboost` → `t-boost` (it scores Polars frames, so no `pandas`), and `.rsglm` → `rustystats`. A pickled or joblib artefact (`.pkl`, `.pickle`, `.joblib`) may
hold an object of any third-party package haute's restricted unpickler allows, so it adds all
of them: `catboost`, `interpret-core`, `pandas` and `scikit-learn`. Both
score XGBoost, LightGBM, EBM and t-boost on CPU with no extra requirement. Bundling discovers `.ubj`, `.lgbm`, `.ebm` and `.tboost`
artifacts with the other native suffixes and carries each model's feature contract: a run or
registered model's is the contract its run logged beside it, when it logged one. A model whose
run logged none is served against the features its own file names, as the preview scores it.
The deployed scorer binds each model to its bundled contract when there is one. A macOS image
must provide `libomp`.

