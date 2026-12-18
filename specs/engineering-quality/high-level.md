# Engineering Quality — High-Level Specification

## Purpose

Engineering quality is the repository's executable assurance system. It makes
code style, static typing, backend/frontend tests, coverage, package viability,
performance, mutation resistance, and selected dependency/order regressions
observable before or after a change reaches `main`.

The component also records the distinction between active gates and repository
evidence. Tests and maintained automation define current verification
behaviour; the component roadmaps, reproduction programs, generated reports,
and runtime outputs may preserve valuable context but do not themselves define
the current product contract.

## Scope

In scope:

- GitHub Actions workflows, pre-commit hooks, and project configuration for
  Ruff, mypy, pytest, coverage, and critical-coverage thresholds.
- Maintained operational scripts for preflight, smoke, mutation, performance,
  frontend E2E support, coverage checking, deterministic cross-stack contract
  generation, fixture regeneration, and worktree setup.
- Frontend lint/type/test/coverage/E2E configuration and the corresponding npm
  commands.
- The active backend test corpus, frontend unit corpus, E2E corpus, fixtures,
  mutation configuration, and performance test groups.

Out of scope:

- Package composition, static-asset build policy, and documentation publication,
  owned by [build-and-distribution](../build-and-distribution/high-level.md).
- Product behaviour described by individual component specs.
- `specs/roadmap/`, `scripts/benchmarks/`, and generated directories such as `site/`,
  `dist/`, coverage reports, mutation run output, test reports, caches, and
  local runtime/model outputs. Roadmaps record intended delivery rather than a
  quality gate or product contract; none of these paths promise current
  behaviour unless a live workflow, test, or configuration explicitly consumes
  a named file.

## Behaviour

- Pull requests and pushes to `main` run early lint/format and core-test canary
  checks, backend static/type/package checks, sharded coverage with a global
  90% floor, per-file floors for the safety-critical modules, and the
  changed-code coverage check. They also run supported Python compatibility
  tests, package/install smoke tests, optional-dependency checks, frontend
  checks, browser E2E, the strict documentation build, and the named auxiliary
  lanes in the CI workflow. The jobs that run the whole backend suite are on
  Linux; the platform smoke job's Windows and macOS legs run the modules and tests
  it names, among them every test that is skipped off Windows (by its module or
  itself), so no such test is left to no job. Every gate runs on every run: a gate that combines
  other jobs' results (the coverage gate, the mutation gate) runs whether they
  passed or not and fails explicitly when one did not, so a red shard can never
  turn it into a skipped check.
- Coverage is gated by risk. The changed-code gate (100% statement and branch
  coverage of changed lines), the per-file critical floors and the mutation
  targets apply only to the safety-critical modules, whose silent failure
  changes a computed price or corrupts persisted work. Under `src/haute/` they
  are:
  - rating: `_rating.py`, `_rating_step_config.py`, `_banding_config.py`;
  - deploy scoring: `deploy/_scorer.py`, `deploy/_batch_scoring.py`,
    `deploy/_model_code.py`, `deploy/_pruner.py`, `deploy/_schema.py`,
    `_model_scorer.py`, `_output_assembler.py`, `_jsonpath.py`,
    `modelling/_native_pyfunc.py`;
  - feature contracts: `modelling/_feature_contract.py`,
    `modelling/_native_encoding.py`, `modelling/_signature.py`;
  - cache identity: `src/haute/_cache.py`, `_stat_gated_cache.py`,
    `_hashing.py`, `_json_shred/_source_proof.py`,
    `_json_shred/_inference_cache.py`;
  - snapshot publication: `_source_cache.py`, `_node_snapshots.py`,
    `_file_lock.py`, and the rest of the API-input snapshot package
    (`_json_shred/_snapshots.py`, `_json_shred/_writer.py`,
    `_json_shred/_shred.py`, `_json_shred/_records.py`,
    `_json_shred/_runtime_storage.py`, `_json_shred/_inference.py`,
    `_json_shred/_inference_filter.py`, `_json_shred/_cache.py`);
  - the workbench's tables: `_workbench_tables.py`, `_workbench_input.py` and
    `_workbench_output.py`, which type a quote's tables and build its response,
    and `_workbench_visibility.py`, which decides which input columns a quote
    leaves out.

  `[tool.haute.changed_coverage].paths` and `[tool.haute.critical_coverage]` in
  `pyproject.toml` list exactly this set, which a `meta` test
  (`tests/test_safety_critical_lists.py`) holds equal to the list above, and
  the mutation targets are `output-assembler`, `jsonpath` and `json-shred`. The general execution engine
  (`executor.py`, `execution.py`, `projection.py`, the node builders) is not on
  the list: the deploy-scoring and snapshot tests run through it, and its own
  coverage is judged in review. Changed code in any other file under
  `src/haute/` is listed in the coverage job's summary with its changed-line
  coverage but does not fail the build; coverage there is judged in review
  against risk. The global 90% floor applies to all of `src/haute/`.
- The user-facing documentation is checked by `mkdocs build --strict` on every
  pull request and push to `main` (the CI workflow's `docs-build` job, and again
  in the documentation workflow before it deploys), by the generated
  node-reference tables
  (`tests/test_node_reference_docs.py`), and by the `docs/` checks in
  `tests/test_docs_accuracy.py`: the execution-strategy, managed Windows setup
  and edge-join guides, the exclusion of internal engineering documents from the
  published site, and the deployment guides' secret names, scaffold paths and
  trees, starter-node count, commands and importable Python surfaces.
- An internal governance check stays only if it guards something a user or a
  later change relies on. A check that only pins the wording of a
  specification sentence is not kept. The retained checks and their reasons:
  - roadmap structure (`tests/test_docs_accuracy.py`: flat, complete,
    self-contained component roadmaps, package bijection, the history guard):
    the roadmap is the work queue a later change starts from;
  - module maps, required documents and headings, and relative links in
    `specs/`: a later change finds the specification it must update first
    through them;
  - specification facts derived from code (the node-type count and table, the
    pipeline-config sidecar count and folder table, exact test-count claims):
    they keep statements a later change relies on true;
  - temporary change contracts, live-defect note linkage and the missing
    repository-reference ratchet: a specification that describes behaviour not
    yet true must name the active package that makes it true, and a file a
    change is told to edit must exist;
  - the workflow coverage ledger (below): every supported user workflow keeps a
    live, collectable test witness, so deleting or skipping the test that
    protects a workflow fails;
  - test debt (`tests/test_test_debt.py`): a skipped, expected-failure or
    focused test silently stops protecting users, so each one is budgeted;
  - the specification inventory (`scripts/spec_corpus_inventory.py`,
    `specs/corpus.toml`): broad specification reviews rely on its fingerprint
    and coverage record, and the documentation and ledger checks rely on its
    declared supplemental documents;
  - the property manifest check (`scripts/property_test_files.txt`): the
    scheduled exploration lane runs only the modules it lists.
- Production runs previews, traces, free-code steps and the optimiser estimate
  in warm worker processes; the suite runs them in threads, because most tests
  patch in-process seams a worker process would not see. A CI lane runs a route
  slice in production's process mode, so a defect that shows only across the
  process boundary is red; a test in the slice that patches a seam says so with
  the `in_process` marker.
- Fixture git commands raise at the call with git's error, so a failed setup
  step is not first seen as an unrelated assertion.
- Python 3.14 is a non-blocking forward probe. A failure in that lane reports
  compatibility information but does not become a required green result.
- Pre-commit runs Ruff fix/format and repository-local mypy/frontend
  typecheck/lint hooks for matching source files. The hooks do not replace CI.
- The default pytest configuration excludes only `perf`-marked tests, treats
  xfails/config/markers strictly, and turns most runtime warnings into errors.
  No lane and no recorded ledger evidence unloads the warnings plugin
  (`-p no:warnings`), so that filter holds everywhere a result is relied on,
  the weekly exploration lane included.
  Performance tests run through dedicated scripts/workflows with explicit time
  budgets instead.
- Tests leave the source tree alone. `SourceTreeGuard` in
  `tests/_source_files.py` records the files under `src/` (bytecode caches
  excluded) when the controlling pytest session starts and fails a passing run,
  naming each file, when any new one appears by the end, including files that
  tests on xdist workers write; on a worker it does nothing. Every test that
  walks a repository tree that can hold Python (`src/`,
  `tests/`, `examples/`) goes through `source_files`, which prunes bytecode and
  tool caches before entering them and raises when any other directory cannot
  be listed. A hygiene test rejects any recursive walk (`rglob`, `os.walk`,
  `Path.walk`, a `**` glob) that can take a root derived from a module's
  `__file__` outside `docs/`, `specs/` and `frontend/`; it follows
  assignments, loop and comprehension variables, function parameters and names
  imported from the test package, and judges each possible root separately.
- A versioned workflow coverage ledger, `tests/workflow_coverage.toml`, records
  every supported workflow family, node type, and component with the scenarios
  that carry its executable witnesses. Each scenario is `covered`, `gap`,
  `decision`, or `not-applicable`, and every scenario anchors the specification
  heading that states its invariant; every workflow names the specification
  documents it exercises, including the supplemental documents declared in
  `specs/corpus.toml`. The validator in `tests/test_workflow_coverage.py` fails
  on an unknown component, an unmapped component, node type, or supplemental
  document, a contract whose file or heading does not exist, a `gap` or
  `decision` without an active roadmap package, a `not-applicable` without a
  reason, a test reference that is not a collectable test under the repository's
  pytest, Vitest, or Playwright discovery rules, a referenced test the test-debt
  scanners classify as skipped, expected-failure, or focused, a `covered`
  record without commit-stamped execution evidence, and evidence whose command
  unloads pytest's warnings plugin. Static discovery rules and
  evidence establish existence and scheduling; assertion quality stays in
  review, and a green result from another snapshot is never carried forward
  silently.
- Frontend commands use TypeScript build-mode type checking, ESLint, Vitest,
  critical coverage validation, and Playwright. Browser E2E serialises workers,
  retries only in CI, and starts the repository's E2E server with readiness
  checking. A browser test that passes only on a retry fails a push to `main`
  and is named in a pull request's job summary. Vitest's blocking global coverage floors are 80% statements, 75%
  branches, 80% functions, and 80% lines, followed by the configured
  source-specific critical-coverage ratchet. ESLint treats useless assignments,
  discarded caught-error context, unsafe hook refs, state updates in effects, and
  job-polling loops or intervals outside the shared poller, local copies of
  the shared error-text, formatting and object-guard helpers, and, in browser
  source outside tests, a promise that is neither awaited, handled nor dropped
  with `void`, or a promise-returning function passed where a void callback is
  expected, as errors; the
  pre-existing file/rule pairs `frontend/eslint.config.js` lists remain visible
  as narrow config exceptions until their owning changes land.
- Production code that nothing calls fails the build. In the frontend, knip
  (`npm run lint:dead`, configured by `frontend/knip.json`) fails on an unused
  file, dependency or export; an export used only inside its own module is not
  reported, the generated contract bundle is the generator's to prune, and a
  deliberate export no module imports carries a `@public` tag with its reason.
  In the backend, `scripts/check_dead_code.py` runs vulture at 60% confidence
  over `src/haute` and the Databricks app folder and fails on a function, method, class
  or import nothing names; what a framework calls by convention is ignored by
  decorator or name, and every other exception is listed with its reason in the
  script's allowlist, which itself fails on an entry nothing reports any more.
  Production modules hold no hooks for tests: the fixtures in
  `tests/_process_state.py` reset or read each module's process-local state from
  outside, under the owner's own lock.
- Execution-strategy diagnostics, Explore chart configuration and the API
  responses of each converted module group use a two-stage, reviewed contract
  pipeline. Canonical domain Pydantic models emit one committed JSON Schema
  bundle; pinned frontend tooling derives committed TypeScript declarations,
  schema constants, and self-contained runtime validators. Response models are
  emitted as the server serializes them: every field it always sends is
  required, and only a field the model drops from its output (`exclude_if`) is
  optional. Python and frontend checks compare generated bytes without rewriting
  the checkout.
  Generated schemas own structural fields, literals, unions, versions, and scalar
  bounds; handwritten boundary code continues to own cross-field relationships,
  ordering, canonical identities, stable error presentation, and compatibility
  policy.
- The project-isolated Chromium canvas-assurance module owns the high-risk
  Banding-to-Rating and optimiser/MLflow-boundary journeys, keyboard operation,
  and reviewed screenshots at 1440×900 and 1024×768. Firefox remains a smoke
  compatibility project rather than a visual oracle. User-reported canvas
  defects receive the smallest regression at the owning tier before a fix.
- Scheduled dependency, frontend-order, property-exploration, step round-trip and
  container-smoke lanes are
  deliberately non-PR monitoring checks: on a scheduled failure, or a dispatch asked to prove
  the alarm rings (`force_fail`), they create or update a labelled GitHub issue carrying
  diagnostic/reproduction context. Mutation and
  performance workflows likewise operate through maintained scripts/artifacts.
- Python performance reports use schema 4, recording deterministic workload and
  profile descriptors, environment versions, independent resource counters,
  explicit unavailable values, and a checked wall-time partition. The CI-small
  Polars join-plus-training scenario exercises every supported execution profile;
  1m/10m variants remain opt-in and no hardware-specific throughput threshold is
  a normal CI gate.
- Execution-engine performance certification adds same-machine, isolated-process
  comparisons rather than portable raw-throughput claims. The wide-Parquet case
  proves semantic parity and an exact physical-width reduction, then requires the
  projected collection's incremental resident memory to remain below a versioned
  fraction of the full-width control. API-input and uncached JSONL cases additionally
  record port/column width, checkpoint distance, output size, and lifecycle evidence.
  A certification run is valid only when every named scenario executes and its
  structured evidence is retained in the normal performance report.
- The specification inventory recursively closes over every `.md` and `.toml`
  below `specs/`. Conventional component pairs and root/roadmap documents are
  automatic; `specs/corpus.toml` explicitly declares supplemental component
  documents and their required headings. An undeclared supported-suffix file,
  malformed declaration, or missing declared document fails instead of being
  omitted from the fingerprint or review coverage.
- Internal improvement work is self-contained in one flat component catalogue:
  `specs/roadmap/README.md` plus one `specs/roadmap/<component>.md` file per
  component. Each package records its problem, implementation direction,
  acceptance criteria, dependencies, and current code/test evidence. The
  catalogue remains non-normative: an item must be re-verified against `HEAD`,
  specified, and regression-tested before implementation. Each component
  roadmap names its own starting package, a non-deferred one, or none when every
  remaining package is explicitly deferred. The README holds the catalogue's
  protocol, not a list of its files, so a branch that adds, edits or retires one
  component's roadmap touches no file another component's branch does.
- Dated supporting findings may sit beside the component roadmaps when explicitly
  enumerated by the documentation checks and linked from the README. These reports
  preserve snapshot evidence, use repository-relative links, and do not own work
  packages or substitute for current verification. They remain part of the corpus
  inventory; the component roadmap retains delivery status. When the last package
  a report supports is retired, the report is removed in the same change and the
  documentation-check enumeration is updated; durable evidence lives in the
  owning component Testing sections.
- Each roadmap package has exactly one priority row and one package heading.
  Delivered package/history sections and review-outcome narratives are folded
  into current component specs or removed. A temporary approved-change section
  remains valid only while it names an unresolved target and links directly to
  an active package; the component specification README is the sole lifecycle
  authority.
- Test writes are confined to a per-test scratch directory by three layers: a
  named scratch fixture, an AST lint gate over the test tree with a
  both-direction allowlist ratchet, and an autouse runtime guard that runs
  strict for converted modules and observe-and-census elsewhere. The low-level
  specification states the modes, the known interception gaps, and the ratchet.
- Tests are organised by component and behaviour. A backend module is
  `tests/test_<component>[_<behaviour>].py` and covers one component's
  behaviour; a frontend file sits beside what it tests as
  `<Module>[.<behaviour>].test.ts(x)`. Helpers and fixtures several modules
  share live in private modules (`tests/_<component>_helpers.py`), never copied.
  No module is named after the coverage campaign or fix wave that produced it,
  and none exceeds 5,000 lines; a module that grows past that is split by
  behaviour. `tests/test_test_layout.py` holds both rules over the backend and
  frontend test trees, with the few names that read as campaign words but name
  behaviour listed with their reason.

## Design rationale

- The assurance system layers cheap specific feedback before expensive broad
  evidence. Canary/static checks find common failures early; sharded coverage,
  fresh-install smoke, browser E2E, mutation, and performance check different
  failure classes without pretending that one test style is sufficient.
- A gate that demands 100% of every changed line everywhere rewards
  line-shaped tests and files named after coverage campaigns rather than
  behaviour. The strict gates are kept where a missed branch silently changes a
  price or corrupts persisted work; elsewhere the report keeps coverage visible
  to review without turning it into the goal.
- Critical coverage floors are per-file ratchets alongside the global floor for
  the safety-critical modules, instead of rewarding only aggregate coverage.
- Changed-code coverage complements those percentage ratchets: it intersects the
  version-control diff with Coverage.py's executable statements and branch arcs,
  so a large module does not hide one newly untested branch behind a high
  aggregate percentage. Comments, deleted lines, and non-executable formatting do
  not manufacture a target; for a safety-critical module, a changed executable
  line without coverage, a missing coverage artifact, a malformed diff, or an
  unavailable base revision fails closed.
- Locked dependencies prove the committed environment; the scheduled unlocked
  resolve lane separately exposes breakage from a later dependency release
  within published version caps. These answer different questions.
- Workflow actions run a pinned commit, not a tag. A tag is a ref its owner can
  move, and a moved tag would run with the release and container-registry
  secrets; a commit cannot be moved. The tag stays beside it as a comment, so a
  reader sees the version and Dependabot can propose the next one. The pin lint
  refuses a tag, a branch or a short commit.
- npm meta-findings use the affected package plus a stable transitive-advisory
  identity. A lockfile topology change must not invalidate a reviewed acceptance;
  a different package or concrete GHSA identity still does.
- Mutation targets are limited to safety-critical modules and sharded across
  isolated CI runners, avoiding an unbounded or environment-racy mutation gate
  while retaining threshold enforcement where a surviving mutant would mean a
  wrong price or a corrupt snapshot.
- Test debt is visible through one generated, committed health summary rather
  than scattered comments alone. Backend skip/xfail/flaky sites and frontend
  skipped/focused/expected-failure sites remain exact fingerprint ratchets.
  A skip whose condition is a file the repository does not hold (a frontend
  build, a model a local training left behind) is not accepted: such a test
  runs in no CI job, so it makes the file in its temporary folder instead.
  The same summary includes the pinned Playwright retry budget and every
  mutation target's survivor threshold. A stale generated summary fails
  ordinary tests. Because regenerating it scans the full backend and frontend
  test corpus, that assertion has an explicit bounded timeout with headroom for
  coverage tracing and parallel-runner contention; review is event-driven
  through the ratchet, with no calendar-expiry gate (ruled 2026-07-27).
- Point-in-time reproduction material is non-normative evidence. Treating it as
  a current product contract would create misleading claims.
- Component roadmaps preserve only the actionable conclusion and current
  code/test evidence needed to reverify it. Each change therefore has one
  visible owner, execution order, dependency boundary, and retirement decision
  without depending on a second review or remediation Markdown tree.
- A small declaration is preferable to a permissive recursive inventory: it
  lets accepted decision documents use a deliberate structure while ensuring
  an arbitrary nested Markdown file cannot silently become invisible to
  heading and coverage checks.
- Generating both static and runtime browser contracts from the same Pydantic
  schema removes independent structural authorities without weakening runtime
  validation. Committed outputs keep review and package builds deterministic;
  explicit regeneration and byte-for-byte stale checks avoid a hidden build-time
  fallback. Semantic rules remain handwritten where JSON Schema would obscure
  the product invariant or produce unstable user-facing failures.
- The test write sandbox was built detector-first: an observe-mode census
  enumerated the class empirically before any conversion — over 1,700
  out-of-sandbox write events in one suite run, the flagship a log path frozen
  at import time that 139 tests appended to in the real home directory. It has
  three layers because none subsumes another: the convention makes the right
  thing easy, the lint gate catches statically visible violations before they
  run, and the runtime guard catches computed destinations no static scan can
  resolve. The guard advertises its root in the environment so an external
  permission gate can scope "run the tests" without parsing test internals.
  The census, the lint allowlist and the strict set are a ratchet, so each list
  in it moves one way: the census is recorded on every coverage run and may not
  grow by a class of write, the lint allowlist names sites rather than counts,
  and a monthly survey run strict names the modules ready to join the strict
  set.

## Assistant evaluation

The assistant's evaluation is owned by the
[assistant evaluation](../assistant/evaluation.md). Deterministic CI replays
every case's reference trajectory through the real tools; live runs against a
configured provider are on demand and never substitute for, or are substituted
by, a scripted result.

## Interactions

- Every product component supplies source and tests to this component's gates;
  [build-and-distribution](../build-and-distribution/high-level.md) consumes the
  resulting package/frontend/docs verification in its delivery paths.
- [sandbox-security](../sandbox-security/high-level.md) is exercised by strict
  write-sandbox tests, but owns runtime write policy.
- [frontend-shared](../frontend-shared/high-level.md) and other frontend specs
  are tested through the frontend unit and browser-E2E harnesses.
- `mutation/targets.json` and `mutation/*.toml` configure selected mutation
  targets; they do not make mutation testing a runtime dependency of Haute.

## Failure model

- A failing CI command stops its job and makes the corresponding check red;
  package, test, lint, type, coverage, mutation-config, frontend, and E2E
  failures are surfaced rather than replaced with a passing fallback. GitHub
  branch protection, rather than these workflow files, decides which checks are
  required before a merge.
- Python 3.14 is held as 3.11 and 3.13 are: the whole suite runs on it in the
  compatibility lane, and a failure there makes the check red. A computer
  where uv is barred is held too: a Windows job on Python 3.14 with no uv
  installs a project from the package lock CI made and serves it.
- Scheduled dependency and frontend-shuffle failures are monitoring signals,
  with issue-creation logic rather than a claim that every historical run
  blocks a pull request.
- Strict pytest configuration fails unknown markers/configuration and unexpected
  xpasses; configured warning filters turn most runtime warnings into errors.
- The test-health gate fails on an unreviewed backend/frontend debt site, a
  missing static reason, a non-strict unbudgeted xfail, a stale aggregate
  summary, or malformed mutation-target metadata. Zero current backend flaky
  markers is an enforced budget, not an undocumented observation.
- The coverage gate runs after its shards whatever their result. A shard that
  did not pass fails the gate's first step explicitly, and the later steps still
  report the floors from the data the shards uploaded, since each shard uploads
  its coverage data and JUnit report whether its tests passed or not.
- Coverage merge/gate fails when shard data cannot satisfy the 90% global floor,
  `scripts/check_critical_coverage.py` finds a safety-critical file below its
  statement/branch thresholds, or the changed-code gate finds an uncovered changed
  statement/branch arc in a safety-critical module. A statement is changed when any
  of its lines is, not only the first, where Coverage.py records it. Uncovered changed code
  elsewhere is reported in the job summary and does not fail the job.
- E2E failures retain Playwright trace/screenshots/video according to its
  configuration. Benchmark/performance failures retain their workflow artifacts
  when the job reaches the upload step.
- The single mutation gate runs after its dependencies even when planning or a
  required shard fails. It fails explicitly when no valid plan/result set exists,
  so a failed planner cannot turn the required gate into a skipped check.
- Specification inventory fails on a missing/malformed declaration, undeclared
  supported-suffix path, incomplete component pair, or incomplete review ledger.
  Documentation accuracy fails on supplemental heading drift, roadmap
  row/heading mismatch or retained history, and untracked temporary contracts.
- Contract generation fails when the Pydantic-derived schema or any frontend
  declaration, constant, or standalone validator differs from its committed
  bytes. Runtime parsing fails matching-version structural violations before
  semantic checks; it does not regenerate, repair, migrate, or materialise
  defaults from schema metadata.
- Documentation-contract retirement requires positive delivery evidence from a
  resolvable target symbol or executable acceptance-test symbol. The existence
  of a file named as an intended edit is not delivery evidence.
