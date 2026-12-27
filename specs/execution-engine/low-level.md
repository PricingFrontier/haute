# Execution Engine — Low-Level Specification

## Module map

| File | Responsibility |
|---|---|
| `src/haute/_cpu_performance.py` | Process-local Windows HighQoS read/set/verify policy, invoked at CLI, server and worker startup; preserves unrelated power-policy bits and reports unsupported or rejected native operations. |
| `src/haute/executor.py` | GUI-facing eager entry point: `execute_graph()` (preview, with the `_preview_cache` `LRUCache`), `write_data_output()` (batch/data-output writes), preamble compilation + single-flight cache (`_compile_preamble`), preview-column projection/schema-warning assembly, and output-destination containment. A preview's rows are rendered by `_PREVIEW_ROWS` (the Quote Response's as its document), and `_ALIASES_PREVIEW_VALUE_COLUMN` names the types whose renamed value column a preview may ask for by its default name (Apply Optimisation). |
| `src/haute/execution.py` | Execution facade and implementation module: re-exports lower-level execution helpers; directly owns strategy-planner entry points, runtime-input fingerprints, `preview_lineage_cache_key`, and `PREVIEW_EXECUTION_SEMANTICS_VERSION`. It is the stable application import boundary, but is not currently a thin re-export module. What each node type reads from outside the graph, and so what its runtime-input entry signs, is its `_RUNTIME_INPUTS` row (none for a type that reads nothing, a Workbench Input among them). |
| `src/haute/_project_imports.py` | The project's `utility` package imported without editing `sys.path`: `utility_search_dirs` (the pipeline directory, then the current project's root, one entry when they coincide), `find_utility_spec` (the project's `utility` an import loads: in a project those directories alone, listed afresh, so a project namespace package is found as an import finds it, and a `utility` found only elsewhere on the path is an installed library; outside a project the import system's own search). The directories are the pipeline folder, the project root and, for a deployed bundle, the folder it ships `utility` in (`ProjectContext.utility_root`: an MLflow model's `code` folder, which `deploy/_model_code.py` sets), the meta-path finder that answers `utility` and every `utility.*` name from the project `bind_project_utility` last bound (installed ahead of every other finder on first use), its source-only loader, and `evict_utility_modules`. The cache fingerprint (`src/haute/_cache.py`) hashes what `find_utility_spec` resolves, and the deploy bundle (`src/haute/deploy/_project_modules.py`) reads `utility` from the same directories. |
| `src/haute/_path_resolution.py` | Cross-component dependency owned by [sandbox-security](../sandbox-security/low-level.md); canonical local-runtime-path resolution: separator normalization, project/pipeline candidate choice, symlink-aware containment against the current project's root, which eager and lazy builders read from the installed project context ([pipeline-config](../pipeline-config/low-level.md)). |
| `src/haute/_execute_lazy.py` | Node-boundary machinery the graph walker uses: `PreparedExecutionRequest`/`PreparedExecution` (one canonical eager/lazy graph, identity, routing and contract-policy preparation result), `NodeBoundaryRunner` (shared per-node contract resolution, input-frame routing, invocation and boundary assertions), `_build_funcs` (per-node callable construction), and `_PlannedCaptures` (seed-plan closures and captures), with the contract, column-shaping, recipe and runtime-demand helpers each node step uses, and the recorded-failure line helpers `_extract_error_line` and `_located_step`. Its per-type facts are `node_type_table`s: `_SLICES_ITS_CODE` (a Transform's or a Data Input's code over its one frame, which a write recipe slices) and `_PROJECTABLE_SCAN` (the request inputs', Data Input's and Load File's scans, which a runtime edge demand projects). |
| `src/haute/_graph_walker.py` | The graph walker: `walk_graph(graph, build_node_fn, *, policy: CollectPolicy, ...)` walks a graph once and returns a `WalkResult` (each built node's frame, the prepared order, parents, names, and the join and write recipes and pre-shaping frames it built). `WalkRequest` holds the execution-independent inputs, `CollectPolicy` what the walk collects, at which row and column limits, whether it records node failures, and its purpose (`WalkPurpose.SINK` hands lazy frames to a sink; `WalkPurpose.DISPLAY` reports schemas and collects for a person; `WalkPurpose.MEASURE` builds a lineage as a display walk does but, at each checked node, collects the caller's `MeasurementQueries` over its input frames and then its output ports, each cut to a row bound, and returns one `NodeMeasurement` per checked node, never a frame, with each failure an `AttributedFailure` naming the node it is attributed to). The Data Output sink, every lazy execution through the execution facade, the preview, the trace and the assistant's data check walk through it. No function in the module exceeds a cyclomatic complexity of 15, held by ruff's C901 rule scoped to this module alone. `_READS_INPUT_IN_SEPARATE_QUERY` is the `node_type_table` of the builders that read their input in a query of their own. |
| `src/haute/_contracts.py` | Cross-component dependency owned by [pipeline-config](../pipeline-config/low-level.md): execution consumes the shared column-contract model and registry lookup. |
| `src/haute/_registry.py` | Cross-component dependency owned by [pipeline-config](../pipeline-config/low-level.md): execution reads the canonical node registry. |
| `src/haute/projection.py` | Shared execution-strategy planner: backward column demand, profile-independent projection decisions, fan-in edge demands, materialisation/opaque boundaries, derivation of each code node's recompute facts (`recompute_facts_by_node(...)`), demand-only source-scan projection (a node's configured column selection bounds what may be demanded but is never pushed into or validated against a physical read), and bounded strategy diagnostics. How it plans each node type is one row of its `node_type_table`, `_PROJECTION_BY_NODE_TYPE`: the type's rules (exported as `projection_rule_coverage_by_node_type()`, and a rule applies to a node exactly when its type's row names it) and the facts those rules read (whether its code is user code to prove, whether its builder runs post-code over its own output, whether its contract loads a model, how a scanning source's post-load code is planned, whether its terminal demand is its output mapping). Its user-code types are its own membership, not the node specification's code surface. |
| `src/haute/_execution_schemas.py` | Canonical Pydantic API DTOs for execution-strategy diagnostic boundaries, reasons, provenance, bounded collections, calibration, and the versioned diagnostic payload. `src/haute/schemas.py` re-exports the public models so existing imports remain stable. |
| `src/haute/_column_lineage.py` | Fail-closed AST interpreter for linear Polars frame programs: exact forward schema transfer, per-input backward column demand, and a closed row-effect class (row-preserving, row-non-increasing, bounded-expansion, or unavailable) for the supported operation vocabulary, plus the audited per-namespace registry of `str`/`dt` expression methods whose bare string arguments Polars parses as literals and the audited `_LITERAL_ARGUMENT_EXPRESSION_METHODS` registry of plain-expression replacement methods whose arguments it parses as literals. |
| `src/haute/_polars_operations.py` | The closed, receiver-aware registry of recognised Polars operations (`PolarsOperation` entries keyed by receiver, namespace, and name) with their class, recompute cost (`costly_to_recompute=`), slice transparency (`slice_transparent=`), evidence-backed policy, expansion, chunk-proof status, lineage support, and materialisation memory factor in basis points, plus the lookup helpers the chunk classifier, the lineage/cardinality analyser, and the planner derive their vocabularies from. Import-time validation rejects duplicate keys and class/policy/expansion combinations that contradict each other. |
| `src/haute/_polars_call_shapes.py` | The literal call-shape rules shared by the chunk classifier, the row-semantics classifier and the planner's recompute analysis: `replace_call_has_literal_mapping`, `replace_strict_call_has_literal_mapping`, and the literal-scalar, literal-collection and `pl`-dtype helpers. |
| `src/haute/_polars_selectors.py` | Literal Polars column selectors: `preamble_selector_aliases` (the preamble's `polars.selectors` import aliases), `literal_selector` (the closed grammar that rebuilds a selector written with literal arguments as the Polars object, accepted only when Polars reports a pure column selection), `selector_root` (the selector a computation starts from), and `expand_literal_selector` (expansion against a column set by Polars, refusing positional selectors and dtype-dependent selectors without every dtype). |
| `src/haute/_execution_context.py` | `ExecutionContext`, the thin per-run composition, and its parts: `ExecutionCancellationToken`, `ExecutionMemoryBudget` (limits, RSS probe, enforcement and memory-pressure thresholds), `ExecutionLease` (cleanup precedence and the one admission release), `ExecutionMetricsRecorder`, `ExecutionEvidence` (aggregate counters, cancellation latency and estimate calibration), `ExecutionProvenance` (input preparation, snapshot seeds and captures, write outcomes and warnings, exchanged with workers) and `ExecutionTelemetry` (bounded opt-in terminal telemetry); plus `ExecutionProfile`. No class in the module exceeds 300 lines. Contexts created directly may be unbudgeted; admitted contexts carry the resolved limits. |
| `src/haute/_execution_admission.py` | Resolves an `ExecutionBudget` per `ExecutionProfile` (the pipeline settings' preview memory / fixed default / explicit env override / adaptive fraction of available RAM above the settings' kept-free memory), performs pre-flight admission (`create_admitted_execution_context`), and tracks a process-wide in-flight reservation for "heavy" profiles. |
| `src/haute/_pipeline_settings.py` | The per-clone pipeline settings file `.haute/pipeline-settings.json`: the `PipelineSettings` keys and their validation, stat-gated reads (`read_pipeline_settings`), locked atomic updates (`update_pipeline_settings`), the current automatic figures (`automatic_pipeline_settings`), the time limits and byte sizes its consumers read, `PipelineSettingsError`, and the server process following the file's chunk rows (`follow_chunk_rows`). See "Pipeline settings" below. |
| `src/haute/_chunked_writes.py` | Bounded chunked writes: `sliceable` (positive proof on Polars' optimised IR that slicing a frame equals slicing its single Parquet/IPC scan or in-memory input), `write_parts` (a node output as ordered `part-NNNNN.parquet` files: a chunked edge join, one native sink per slice, an input-sliced write, or one native sink), `JoinRecipe`, `WriteRecipe`, `part_paths`/`scan_parts`. |
| `src/haute/_polars_environment.py` | The Polars settings every process Haute starts runs under (see "Polars process settings" below): `polars_process_environment`, `polars_spill_root`, `apply_polars_process_environment`, `release_polars_spill_dir`, which every worker path calls beside its private-cgroup cleanup once the child has ended, and `reap_polars_spill_dirs`, which removes the folders of ended processes. |
| `src/haute/_polars_utils.py` | Shared with [io-layer](../io-layer/low-level.md): Polars materialisation seams. `execution_collect` collects on the engine its caller names, `streaming` or `in-memory` (a required argument; every collect in `src/haute/` names one), and automatically polls a native background query whenever an execution context is active; without one it remains synchronous. `streaming_collect` and `cancellable_streaming_collect` are streaming-engine wrappers over that same contract; `execution_collect` and `streaming_collect` take optional Polars `optimizations` that replace Polars' defaults for that one query. All three preserve checkpoint, collect-count, and typed-error telemetry. `bounded_collect_batches` streams batches from a query run on a dedicated thread, so an engine panic raises instead of ending the stream early. It also owns the Python scans that expose opaque Python steps to Polars pushdown (`row_local_python_scan`, `fanout_python_scan`, `limited_python_scan`, `key_prefix_python_scan`), whose exceptions reach every seam as themselves. |
| `src/haute/_node_apply.py` | Config-driven implementations of External File object loading (`load_external_object_from_config`, after `validate_external_file_config` refuses an empty `path` or a missing or unsupported `file_type` with a `ConfigSettingError` naming the setting, the check Recover reports too), `liveSwitch` input selection, `scenarioExpander` row expansion (`expand_scenarios_from_config`, and `expand_scenarios_bounded` for the interactive form a preview row limit reaches through), `optimiserApply` artifact dispatch, output response-document assembly (`assemble_output_from_config`), a node's Columns settings (`shape_node_output`: its selected columns in their order, then its column renames, the one implementation the walker and a standalone run both call), and a Workbench Input's frames and a Workbench Output's tables (`resolve_workbench_input_from_config`, `assemble_workbench_output_from_config`: given a config, the one a run gives the node with its tables; given a sidecar path, as generated code passes it, the sidecar read and given the tables of the form folder of the project holding `base_dir`, through `_workbench_node_config`) — the single code path both the canvas executor (via `_builders.py`) and codegen-generated `.py` files call. `optimiser_apply_source` classifies an Apply Optimisation's source once (`OptimiserApplySource`) for every caller. |
| `src/haute/_builders.py` | Registers every per-`NodeType` runtime builder and column-contract callback in `NODE_REGISTRY` (each type's recompute cost, slice transparency and behavioural flag are its specification entry's, `src/haute/_node_specs.py::NODE_SPECS`); `_build_node_fn` holds each node's config to its node type's config model before dispatching (`validate_node_config(..., persisted=False, require_complete=False)`, [pipeline config](../pipeline-config/low-level.md)), so a request graph's malformed config fails on its node with a `src/haute/errors.py::NodeConfigError` and a builder reads only a config its model accepts; owns runtime closures shared by eager, lazy, chunked, and deploy execution, including online/ratebook optimiser-apply artifact dispatch consumed by the optimiser component, and `pass_through_selected_edge`, which states the incoming edge a pass-through node's built function returns (the pass-through types are `src/haute/_node_specs.py::PASS_THROUGH_NODE_TYPES`, the edge `src/haute/_config_validation.py::selected_input_index`'s). A node built without an input (an unconnected Rating Step, Banding, Scenario Expander, Model Score or Optimiser Apply, an unsaved Data Input, and the deploy scorer's external and model placeholders) starts from `pl.LazyFrame()`, which has no rows, and so returns none: a constant it adds gives no row either (Polars 1 invented one). It imports the incomplete-transform message from `src/haute/_code_extraction.py` (owned by [codegen](../codegen/low-level.md)). A stepped Polars transform's function carries `transform_fn.failed_step`, which replays the schemas of the steps' prefixes on the run's input frames to name the step a run failed on and, for something Polars 2 refuses only on rows, what to change (`_failed_step`, `StepFailure`). `_SCENARIO_FANOUT` gives the types whose rows a Model Scoring's input fanout multiplies (the Expander's step count). |
| `src/haute/_node_builder.py` | `NodeBuildHooks` and `wrap_builder`, the interception seam used by deploy scoring while preserving the canonical runtime builders. |
| `src/haute/_topo.py` | Strict `topo_sort_ids` (graphlib-backed topological sort with a custom multi-cycle reporter), `canonical_topological_order` (the same graphlib sorter driven lexically: the smallest ready node id always comes next, so it is independent of input order; projection diagnostics rank nodes by it), and `ancestors` (a node and its ancestors over reversed edges, walked by `upstream_node_ids`). The default sorter never silently ignores an unknown endpoint. It is the one topological sort; `_find_cycle_nodes` peels in-degrees only to report every node in a cycle. |
| `src/haute/graph_utils.py` | Canonical outward re-export facade for graph models, execution helpers, topo helpers, and IO helpers used by generated pipeline code and application modules. Low-level engine modules import canonical graph models from `_types.py` and pure helpers from `_graph_utils.py` directly; importing back through this heavyweight facade would re-enter `_execute_lazy.py` and create an execution/RAM-estimation cycle. |
| `src/haute/_graph_utils.py` | Pure-function graph helpers decoupled from the Pydantic models: `build_parents_of`, `upstream_node_ids` (the one ancestor walk, over any parents mapping, in depth-first preorder from the node's parents; `ancestors`, the trace waterfall's lineage check, the recovery route's ancestor closure and the optimiser's upstream node-type search all use it), `_sanitize_func_name`, `edge_input_name` (the single edge->input-name derivation: apiInput-frame edge -> its frame label verbatim, submodel-output edge -> its sanitised public output port name from an owner and, from an instance, the instance's sanitised name (one output) or `<instance>_<port>` (several), else sanitised source-node label; consumed by the executor, codegen, projection, and the deploy scorer so all four agree byte-for-byte), `resolve_orig_source_names`, and edge-id construction (`_edge_id`, the injective four-field encoding the browser's `edgeId` mints identically; frontend-graph-canvas, Failure model). |
| `src/haute/_worker_isolation.py` | `run_isolated_worker()` — spawn a child process for one function call with an optional address-space resource cap, timeout, and cooperative stop-reason polling; it raises the `_worker_failures.py` family for every terminal state. |
| `src/haute/_worker_failures.py` | The one worker-failure family every worker mechanism raises — the one-shot isolated worker, the warm interactive pool, the dedicated worker and the version-1 job transport: `WorkerError` (its `terminal_reason` the job's end state) and `WorkerStartError`, `WorkerHostError`, `WorkerRemoteError` (type, module, message, traceback, the child's curated public payload, whether it was a memory error), `WorkerCrashedError`, `WorkerRestartedError` (the warm pool's worker had stopped while idle and was started again before the request reached it), `WorkerTimeoutError`, `WorkerStoppedError`, `WorkerMemoryLimitError`, `WorkerMemoryLimitUnsupportedError`, `WorkerTerminationError`, `WorkerProtocolError`, `WorkerBusyError` and `WorkerPreemptedError`; `remote_failure_terminal_reason()` and `exitcode_looks_memory_limited()`, the two rules every parent classifies a child's end by; and the shared supervisor helpers `worker_failure_is_memory()` (RSS breach, unsupported cap, memory-looking crash exit code, or a remote exception the child found to be a memory error or whose native cap was unavailable) and `worker_memory_detail()` (the closed memory-limit payload whose reason is one of worker_rss_limit_exceeded, native_memory_cap_unavailable, worker_may_have_exceeded_memory_limit, or worker_memory_limit). |
| `src/haute/_native_memory_limit.py` | Required/best-effort native memory enforcement for isolated workers: aggregate Linux cgroup and Windows Job Object leases, single-process RLIMIT compatibility, fork-safe ownership, and the context-local active-backend proof used to prevent unaccounted descendant parallelism. |
| `src/haute/routes/_isolated_worker_async.py` | Async route bridge for cancellable isolated-worker transactions: runs the blocking supervisor off-loop, propagates route cancellation/timeout without thread-compute fallback, drains the supervisor to termination, preserves the primary failure when cleanup also fails, and provides the shared linearizable cancellation/publication gate. |
| `src/haute/chunking.py` | The chunk-local classifiers only: the receiver-aware AST row-local user-code classifier (`classify_chunk_local_polars_code()` returning a `ChunkLocalDecision`; `is_chunk_local_polars_code()` is its boolean view) with its frame-method, expression-method, namespace-method, and Polars-function allowlists, admitting only chunk-proven operations; lazy execution's input-sliced write recipe (`_execute_lazy.py`) and trace edge alignment (`_trace_correlation.py`) use it. `classify_row_local_expression()` runs the same walk and argument guards over one expression in a row-semantics mode, admitting every operation the operation registry classes as row-local (and a `when` chained on a conditional) rather than only the chunk-proven ones; trace formula evaluation (`_expression_parser.py`) uses it. There is no chunk planner or runner. |
| `src/haute/_host_memory.py` | Host memory observation: `available_ram_bytes()` (psutil's available memory, clamped to Linux cgroup v2/v1 headroom resolved at the process's own cgroup with ancestor-min semantics — a real measurement, or no value with the reason logged, never fabricated capacity), `available_vram_bytes()` (the training GPU's free VRAM via nvidia-smi — the first visible CUDA device entry when set, else the first listed GPU; the CatBoost and XGBoost single-device sizing basis — or nothing when no GPU is present; detection failures other than an absent binary are logged with a reason), and `nvidia_gpu_name()` (the first GPU `nvidia-smi` lists, for `haute gpu-setup`). Owns the nvidia-smi subprocess chokepoint. |
| `src/haute/_ram_estimate.py` | Workload-side estimation: `estimate_safe_training_rows()` (parquet-metadata-based peak-memory estimate and downsample decision), `estimate_gpu_vram_bytes()`, and the `MaterialisationEstimate` contract consumed by strategy planning. Its per-estimate graph index canonicalises the submitted graph with the executor's own runtime path resolver (`canonical_dataframe_execution_graph()`) before indexing nodes, so every estimate describes the files execution actually opens rather than a copy a differently anchored relative locator would name. It imports graph models directly from `_types.py` so admission and route cold imports do not re-enter the execution facade. Its per-type rules are `node_type_table`s: `_ROW_CARDINALITY` proves each node type's output and peak rows (a source from its own metadata; every other type after its incoming edges, so an unproven parent blocks it, and the Quote Response and Workbench Output are listed as unsupported row semantics), and `_SOURCE_METADATA_READERS` reads a sized source's metadata (the request inputs and the Data Input). |
| `src/haute/_frame_bytes.py` | What a Polars frame or series holds in memory, string and binary views included (`series_bytes`, `frame_bytes`, `series_bytes_per_row`): the one source of every memory figure taken from a frame, since Polars 2's own size estimate omits views. |
| `src/haute/_cardinality.py` | Pure, overflow-safe join row-bound formulas for every supported join strategy. It validates finite non-negative input bounds and the closed Polars uniqueness contract (`m:m`, `1:1`, `1:m`, `m:1`) and returns both the upper bound and auditable evidence. |
| `src/haute/_estimate_calibration.py` | Process-local, upward-only per-`ExecutionProfile` calibration of materialisation estimates: conservatively rounds calibrated bytes, ratchets observed underestimates with a capped safety margin, exposes immutable diagnostic state, and clears inherited state after fork. |
| `src/haute/_step_progress.py` | A preview's step progress: `StepProgress(done, total, label)`, the `ProgressCell` a warm worker writes (shared memory under its own lock; the parent only ever tries the lock without blocking), and the job binding (`bind_job_progress`, `current_job_progress_reporter`). |
| `src/haute/_dedicated_workers.py` | `DedicatedWorker`: one long-lived spawn worker pinned to a single owner (the optimiser's solver session), whose native cap is re-applied per command and never lifted, with parent-process death watching, shutdown fencing, never-replaced deaths (`WorkerDeath`) and limit evidence (`LimitEvidenceCounter`, `record_job_notification`, `read_limit_evidence`). See "Dedicated workers" below. |
| `src/haute/_parent_watch.py` | Workers that end with their server: the worker-isolation spawn helper records the server's pid in the environment variable named by `PARENT_PID_ENV` for every spawn, and each worker entrypoint (one-shot isolated, job protocol, warm pool, dedicated) calls `exit_with_parent`, whose daemon thread waits on the parent *process* (Windows process handle, Linux pidfd, else a `getppid` poll) and exits the worker when it is gone. |
| `src/haute/_memory_errors.py` | `memory_error_in`: the memory error behind any chain of translated exceptions, so running out of memory is never recorded as something else: a memory error, or one standing for (and caused by) an allocation the operating system refused, an OS error for no memory (ENOMEM) or Windows' commit limit, or a Polars or PyArrow error carrying the operating system's refusal ("Cannot allocate memory (os error 12)"). A Haute error or a user's own exception that mentions memory is none. |
| `src/haute/_interactive_workers.py` | Warm, killable spawn-worker pool for interactive preview and trace execution (and the optimiser input estimate): validates process/thread mode, resolves the per-worker Polars thread cap (`resolve_interactive_polars_threads()`), runs affinity-bound serialisable jobs, supervises readiness, timeout, cancellation and RSS limits, and replaces failed workers without leaking stale results. |
| `src/haute/_process_memory.py` | The one process-memory probe, read through psutil on every platform: this process's resident, private (Windows commit) and virtual bytes and thread count, another process's resident bytes, and liveness. A figure the operating system will not give is unobservable (no value), never zero. It keeps one handle on this process, by its id, as a run reads its memory at every step. The execution context, worker supervision, the native caps' baselines and the modelling memory log all read it. |

## Key types and data structures

- **`ExecutionContext`** (`_execution_context.py`, slotted class) — per-run controls,
  constructed from `operation`, `profile: ExecutionProfile`, `job_id`,
  `cancellation_token`, `memory_limit_bytes`/`memory_baseline_bytes`/`rss_limit_bytes`,
  `admission: ExecutionAdmission | None`, `projection_plan`, `metrics:
  ExecutionMetricsRecorder`, `memory_sampler`, `memory_pressure_callback`,
  `admission_release`, `telemetry_enabled`, and optional bounded `telemetry_sink`. It
  builds its parts from them — `budget: ExecutionMemoryBudget`, `lease:
  ExecutionLease`, `evidence: ExecutionEvidence`, `provenance: ExecutionProvenance`,
  `telemetry: ExecutionTelemetry` — and keeps only the identity, `projection_plan`,
  `memory_pressure_callback`, and the per-thread stage stack itself. The limits,
  admission, and sampler read through to the budget (the sampler can also be reassigned
  there, as before the split), and every recording method
  delegates to the part that owns the record. `stage(name,
  node_id=...)` is a context manager that times the block, samples RSS at entry/exit,
  records an `ExecutionStageMetric`, and raises `ExecutionMemoryLimitExceededError`
  before entering the block if already over budget. Stage exit always restores the
  context-local stage stack. If the body is already propagating an exception, an
  exit-sampling or metric-recording failure is attached to that primary exception
  instead of replacing it; without a primary exception the exit failure remains loud.
  A stage makes its context current (`current_execution_context()`). Work that runs for an
  execution without being a stage of it (a walk given an execution context, a trace)
  reads for it inside `reading_for(context)`, which sets nothing but the execution its
  input reads belong to (`reading_execution()`: the running stage's, else
  `reading_for`'s, else none), so an
  input's snapshot lease is released with the context (`ExecutionLease`) and not by the
  garbage collector; no budget is checked there and nothing is recorded.
  `checkpoint(label=...)` is the cheap variant used between statements (no stage timing) — both call
  `cancellation_token.throw_if_cancelled()` first. `ExecutionMemoryBudget.effective_rss_limit_bytes` is
  `rss_limit_bytes` if set, else `memory_baseline_bytes + memory_limit_bytes`, else
  `memory_limit_bytes` alone, else unbounded.
- **`ExecutionProfile`** (`StrEnum`) — `PREVIEW_EAGER`, `LAZY_SINK`, `TRAINING_PREP`,
  `OPTIMISER_SETUP`, `OPTIMISER_SOLVE`, `EXPLORE_ANALYSIS`, `DEPLOY_LIVE`, `DEPLOY_BATCH`,
  `NODE_SNAPSHOT`. Keys every default memory budget, adaptive-policy entry, and
  environment-variable pair in `_execution_admission.py`. Frontier auto-range has no
  profile of its own: it admits under `OPTIMISER_SOLVE`, as solve setup does.
- **`ProjectionEdgeKey` / `ProjectionPlan`** (`src/haute/projection.py`, frozen
  dataclasses) — immutable execution-strategy identity and result. A key contains
  the persisted edge id plus source, target, visible handles, and retained boundary
  ports. `edge_demands` and edge diagnostics use that key, never a lossy
  `(source_node_id, target_node_id)` pair; the mappings accept complete keys only.
  `ProjectionPlan.demand_for_edge()` is the runtime lookup.
  The plan also carries `needed_by_node`, materialisation/opaque boundaries,
  `optional_by_edge` (per edge, the demanded columns only optional readers ask for through
  it) and bounded diagnostics. When any planned node has `Contract.optional_inputs`,
  `compute_prepared_plan` runs its sweep a second time with every contract's optional
  inputs left out (`_READS_OPTIONAL_INPUTS`, read by `_node_column_contract`); an edge's
  optional columns are its demand less that sweep's demand for it. A graph with no optional
  reader is swept once.
- **`ColumnLineageAnalysis`** (`src/haute/_column_lineage.py`, frozen dataclass) —
  the reusable result of parsing a Polars node's linear frame program. It reports an
  exact output schema when proven, per-input backward demands when proven, a closed
  rule/reason code, and the unsupported operation when the proof stops. The planner
  uses the same result for one-input expressions, group-bys, and fan-in joins.
  `strategy_summary_payload()` reports projected/full-width/schema-derived/
  materialisation-boundary choices without shipping the full column sets.
- **`ExecutionStrategyDiagnostic` / `ExecutionStrategyResult`** (`projection.py`,
  frozen dataclasses) — the internal planning result. The corresponding public
  API DTOs are the `ExecutionStrategy*Payload` models in
  `_execution_schemas.py`; those Pydantic models are the generated structural
  authority for the schema-version-1 network payload. Non-negative ranks,
  counts, byte values, and headroom are capped at JavaScript's maximum safe
  integer; boundary/reason collections cap at 32 items and provenance at 128.
  The closed internal vocabulary is
  `projected`, `schema-all-except`, `full-width-admitted-eager`,
  `unprojected-streaming-boundary`, `materialisation-boundary`,
  `full-width-conservative`, and
  `not-planned`; it maps exactly to API statuses `projected`, `admitted_eager`,
  `boundary`, `warned`, and `not_planned`
  (`full-width-conservative` is the only `warned` strategy). No strategy or
  status stands for a refused run:
  `src/haute/execution.py::_finalise_execution_strategy` raises
  `GroupByExecutionUnsupportedError` before a diagnostic is built, so a refusal
  reaches its caller as that typed error and never as a diagnostic. The addition of
  `full-width-conservative`/`warned` was made within schema version 1: the Pydantic
  DTO, the generated frontend contracts, and the frontend guards changed together,
  and every other unknown value stays invalid. Required fields also include profile,
  `bounded|unbounded|unknown`, reason code, and
  `available|unavailable|truncated` detail state.
- **`ExecutionAdmission`** (frozen dataclass) — the immutable admission decision
  (`memory_limit_bytes`, `rss_at_admission_bytes`, `rss_limit_bytes`,
  `process_rss_limit_bytes`, `headroom_bytes`, `config_key`, `budget_policy`,
  `available_ram_bytes`, `os_reserve_bytes`, and `in_memory`, whether the run keeps in
  memory a frame it would otherwise stage: see Pipeline settings), serialisable via
  `to_dict()`, which the metrics payload carries as `admission`.
- **`ExecutionBudget`** (`_execution_admission.py`, frozen dataclass) — the resolved
  per-profile budget before an admission attempt: `memory_limit_bytes`, `config_key`,
  optional `process_rss_limit_bytes`, `budget_policy`
  (`"explicit_env"`/`"fixed_default"`/`"adaptive_local"`), `available_ram_bytes`,
  `os_reserve_bytes`.
- **`ExecutionStageMetric`**/`ExecutionStageSummary`/`ExecutionTraceSummary`/
  `ExecutionMemoryPressureEvent` (frozen dataclasses) — the bounded, serialisable
  timing/memory record produced by `ExecutionMetricsRecorder`; `ExecutionTraceSummary`
  is the top-level payload (`metrics_summary()`/`metrics_payload()` on
  `ExecutionContext`) with per-stage retention capped at `_DEFAULT_MAX_RETAINED_STAGES`
  (200) and memory-pressure events capped at 32, with `truncated_*_count` properties
  so a caller can tell a summary is partial without re-deriving it.
- **`CollectPolicy` / `WalkResult`** (`_graph_walker.py`, frozen dataclasses) — a walk's
  policy and its result. The policy holds `purpose` (`WalkPurpose.SINK`, `DISPLAY` or
  `MEASURE`), `collect` (the nodes collected into DataFrames, or measured; `None` collects
  every node the walk builds), `row_limit`, `row_limits_by_node`, `column_limits_by_node`,
  `record_failures` and, for a measuring walk, its `queries`; `CollectPolicy.sink()`,
  `CollectPolicy.display(...)` and `CollectPolicy.measuring(checked=, row_bound=, queries=)`
  build the three kinds, and a limit that is not a positive integer keyed by a node id raises
  `ValueError`. The result holds `frames` (each built node's frame as its consumers read
  it: a sink walk's lazy frames, a display walk's uncapped plans, per-port plans for a
  multi-frame node), `order` (the prepared order), `run_order` (what the walk visited),
  `parents_of`, `node_map`, `id_to_name`; for a display walk `collected`
  (`dict[node_id, DataFrame | dict[label, DataFrame] | None]`), `errors`, `timings`,
  `memory_bytes`, `error_lines`, `available_columns`, `output_columns` and
  `frame_columns` (per-`(node_id, port_label)` schema for multi-frame emitters); and for a
  sink walk `join_recipes`, `write_recipes` and `unshaped_frames`.
- **`PreparedExecutionRequest` / `PreparedExecution`** (`_execute_lazy.py`, frozen
  dataclasses) — the single eager/lazy preparation boundary. The request carries
  the authored graph, selected target/source, required-column seeds, and active
  execution profile. The result carries the canonical path-resolved graph, one
  `PreparedGraph`, normalized required columns, strict/degraded contract policy,
  child/fan-out indexes, complete-parent identity, and both relevant-edge and
  all-edge incoming-route indexes. The result is consumed directly by both engines;
  neither engine rebuilds these indexes.
- **`NodeBoundaryRunner` / `NodeBoundary`** (`_execute_lazy.py`) — request-local
  shared node orchestration. It resolves the effective contract once when a node
  boundary opens, narrowing its declared outputs to the columns the builder was asked
  to produce when the plan asks for some (a source scanning only what the execution
  reads owes only those), records the common execution checkpoint/column-demand metrics,
  routes source frames from the prepared incoming edges, invokes the registered
  callable, and applies identical input/output contract assertions. Eager-only
  materialisation, lazy-only checkpoint/cache policy, and preview-only error
  swallowing remain outside the runner and therefore remain explicit.
- **`ChunkLocalDecision`** (`chunking.py`, frozen dataclass) — one classification:
  `eligible`, `reason` (a closed vocabulary: `eligible`, `empty_code`, `no_frame_names`,
  `syntax_error`, or the walk's rejection reason), `blocking_operator`, and the 1-based
  `line`/`column` of the construct that stopped the walk.
- **`IsolatedWorkerConfig`** (frozen dataclass) — `timeout_seconds`,
  `memory_limit_bytes`, `require_memory_limit`, `stop_reason`
  (polled callback returning a `WorkerTerminalReason | None`),
  `stop_poll_interval_seconds`, `process_name`, `address_space_allowance_bytes`,
  `preload_modules` (module names the protocol worker imports before installing its cap;
  empty by default), `environment` (variables set for the child at spawn only, through
  `start_process_with_environment`, by the one-shot and the protocol worker alike; the parent's
  environment is restored); validates positivity
  in `__post_init__`.
- **`RamEstimate`** (`_ram_estimate.py`, frozen dataclass) — `safe_row_limit`,
  `total_rows`, `estimated_bytes`, `available_bytes`, `bytes_per_row`,
  `was_downsampled`, `warning`, `probe_columns`, `unavailable_reason`,
  `blocking_node_id`, `unbounded_join_node_ids`. `unbounded_join_node_ids` names, in graph
  order, the joins without a key contract that the row total depends on (an Edge Join or a
  Polars join declaring no `validate`, which carries the row product); the row total is then
  a worst case, so the estimate has no downsampling verdict or warning, only the RAM row
  limit (`safe_row_limit`) training applies if more rows arrive. An unavailable estimate has one
  `TrainingEstimateUnavailableReason` (`row_count_unprovable` with the blocking node and
  no row total, or `schema_unresolvable` with the row total) and `None` memory figures;
  construction rejects any other combination.
- **`MaterialisationEstimate`** (`_ram_estimate.py`, frozen dataclass) — explicit
  `available|unavailable` state with `estimated_peak_bytes`. Available requires a
  non-negative integer (zero is a legitimate empty-input estimate); unavailable
  requires `None` and a reason. One strategy request shares a single graph index
  across all of its materialisation boundaries, memoises metadata/schema lookups,
  accounts conservatively for variable-width columns, and lets unexpected failures
  propagate. A column's width comes from its type (`_fixed_width_bytes`: one to 32 bytes
  for each fixed-width Arrow or Polars type, read from the type's own name before its
  parameters); any other type (text, binary, a dictionary, every nested type) is variable
  width and measured, from the column's uncompressed Parquet size and a bounded head probe
  of the rows, never assumed to be one 8-byte value. The probe, like every memory figure
  Haute takes from a frame or series (an injected frame's column sizes, the preview cache
  budget, a training job's freed bytes, the optimiser's buffered pieces,
  `decoded_frame_row_width_bytes`), comes from `haute._frame_bytes`: Polars 2's
  `estimated_size` counts every String and Binary payload byte but none of the 16-byte views
  that hold them, so a column of 7-character codes reads at 7 bytes a row where it holds 16
  (measured at 17.9 bytes a row resident on Polars 2.0). `series_bytes` counts a String or
  Binary column exactly (its views, the payloads longer than the 12 bytes a view inlines, its
  validity). It counts a nested column (list, array or struct) as the union of the address
  ranges of the Arrow buffers the column holds. Chunks and children can share one
  allocation, whole or as a slice, and each byte counts once whatever the chunk order. A
  null over a nested row keeps that row's children underneath,
  and neither `estimated_size` nor an `explode` sees them. `tests/test_frame_bytes.py` holds
  both counts to Arrow's buffers, masked nested rows included, and refuses `estimated_size`
  anywhere else in `src/haute`. A node's columns are its own output's:
  a Polars node with code resolves them from its column lineage over its inputs' resolved
  columns (`_resolve_code_node_columns`). A column it carries unchanged under an input
  column's name is sized as that column. A column the code computes
  (`ColumnLineageAnalysis.recomputed_columns`: a `select`/`with_columns` output that is not
  the unchanged input column, an aggregate, a rename's target, a produced column, or every
  column after a `fill_null` from a column), under
  a new name or an input column's, and any other output (a join's suffixed column) is sized
  as the widest input column its value is computed from (`analyze_polars_lineage(...,
  value_dependencies=True)`, which leaves out what a `select`'s other expressions, a filter,
  a sort or a join's keys read to run, keeps what a `fill_null` fills from, and takes the
  execution demand for an operation it does not model), so
  `pl.col("description").alias("risk_text")` is as wide as `description`, never as the
  `risk_text` it replaced. None is less than one 8-byte value, since a computed column can
  be wider than what it reads (a one-byte column cast to eight bytes). Only computed
  columns ask the lineage again, so a wide frame is not analysed once per column. When
  the lineage cannot follow the code,
  a node with several inputs is sized as all of them. A node that is neither (nor an Edge Join, nor
  a selection) takes its input's columns, walking up to a sized source.
- **`RowCardinalityAnalysis`** (`_column_lineage.py`, frozen dataclass) — the
  fail-closed row analogue of column lineage for a linear Polars program. It reports
  the output and peak finite upper bounds plus operation evidence, or the exact
  unsupported operation/reason. Every accepted operation has a closed row-effect
  class. `filter`, `fill_null`, `drop`, `drop_nulls`, `rename`, `with_columns`,
  `with_row_index`, `sort`, `cast`, `shift`, row-only slicing, and `select` are
  row-preserving or row-non-increasing (`pl.all()` and `pl.exclude()` are
  row-preserving selectors, so a selection built from them is proven) (a scalar `select`/`with_columns` still materialises one row
  over an empty frame); `unique` and `group_by(...).agg(...)` are row-non-increasing;
  `unpivot` with a literal non-empty `on` list is bounded expansion by exactly that
  column count and records `unpivot_factor=<count>` in its evidence; join operations
  carry their literal `validate` contract into the shared formulas. `explode`,
  `unpivot` without a literal `on` list (`dynamic_unpivot`), and the audited
  row-expanding expression methods are unavailable because no length evidence
  exists. A top-level Polars constructor inside a `select`/`with_columns`
  expression is unavailable for the same reason unless it is allow-listed as
  row-bounded; `pl.int_range` has one algebraic exception. Each positional bound
  is read as `m * pl.len() + c` (a non-negative int literal, `pl.len()`, or
  `pl.len()` plus a non-negative int literal; subtraction is never accepted
  because `pl.len()` is unsigned and `pl.len() - k` wraps past zero rather than
  clamping), the range has `(m_end - m_start) * pl.len() + (c_end - c_start)`
  values, and the range keeps the frame's (or the window partition's) bound
  exactly when `m_end - m_start == 1` and `c_end - c_start <= 0` (the row-number
  idioms `pl.int_range(pl.len())` and `pl.int_range(1, pl.len() + 1).over(...)`).
  `pl.int_range(pl.len() + 100)` (a hundred rows more than the input from a
  `select`), `pl.int_range(pl.len(), 100)`, `pl.int_range(0, pl.len() - 1)`, a
  literal-only range, any keyword argument (`step`, `dtype`), and any other bound
  expression keep the constructor's `row_expansion_unbounded` verdict. `pl.lit` is
  allow-listed, but `pl.lit` of anything but a literal scalar or list (a preamble Series,
  say) is `row_expansion_unbounded` in a `select` that may not keep its rows by the chunk
  classifier's rule (`column_free_select_argument`): there it takes the Series' length,
  while beside a column read by name, or in `with_columns`, it must match the frame's
  height or be one row. Cardinality analysis
  shares the lineage parser but never an input schema,
  so it cannot resolve an omitted `on` list from upstream columns.
- **Available RAM** (`_host_memory.available_ram_bytes`) — reads
  `psutil.virtual_memory().available` (Linux `MemAvailable`, macOS free plus
  inactive pages, Windows available physical memory). The observation is
  clamped once to any finite Linux cgroup headroom:
  cgroup v2 `memory.max - memory.current`, else the v1
  `memory.limit_in_bytes - memory.usage_in_bytes` pair. The controller files
  are read at the process's **own** cgroup, resolved from `/proc/self/cgroup`
  and `/proc/self/mountinfo` (v2 unified and v1 hybrid; the v2 resolution,
  `own_unified_cgroup`, is the one the native lease uses), not just the mount
  root — a systemd service slice or a container sharing the host cgroup
  namespace keeps its binding limits below `/sys/fs/cgroup`. Headroom is the
  **minimum** across the process's cgroup and its ancestors up to the mount
  point (a parent's limit binds its children; a level whose controller files
  are absent contributes nothing). With several mounts of one hierarchy the
  mount whose root most specifically contains the cgroup path wins. mountinfo
  octal decoding is restricted to the kernel's escape set
  (space/tab/newline/backslash) and decoded path fields are rejected on
  traversal or NUL content, so a hostile mount record cannot redirect
  controller reads. Known limitation, accepted: the proc files are re-parsed
  per probe call (admission is per-execution, not per-row, and caching would
  mis-locate a process migrated between cgroups). `max` and the v1 unlimited
  sentinel do not clamp; negative headroom clamps to zero. Resolution and
  read failures degrade per the Degraded-observation contract below.
- **Degraded-observation contract** — one policy governs every degraded memory
  state, split by whether the value is a capacity *source* or a best-effort
  *refinement* of an independent observation:
  - *Unreadable/malformed/incomplete cgroup state fails open, by decision.*
    The cgroup clamp refines a host measurement that was independently
    observed; a controller whose files are missing, unreadable, or
    non-numeric is logged (`cgroup_memory_state_incomplete` /
    `cgroup_memory_state_malformed`) and leaves the host value unchanged.
    Self-cgroup resolution failures degrade a step at a time before reaching
    that fail-open floor: an unresolvable cgroup path still reads at the
    **parsed** mount point (`cgroup_self_path_unresolved`), and only unusable
    proc files fall back to the compiled-in default mount
    (`cgroup_self_state_unreadable`). An ancestor walk deeper than the depth
    limit fails open outright (`cgroup_ancestor_walk_truncated`) — a partial
    chain must never pass for a complete observation, because the dropped
    levels nearest the mount point hold the broadest limits.
    Failing closed would refuse all adaptive admission on any host with an
    odd cgroup mount for a harm that is conditional (a real limit must exist
    *and* be smaller than the estimate), while the runtime defence-in-depth
    (per-context RSS budgets, the in-flight reservation, the OS reserve, and
    the memory-pressure sampler) bounds the over-admission cost. This is an
    availability-over-strictness trade taken deliberately.
  - *An observed zero is exhaustion, not absence.* `available_ram_bytes()`
    returning `0` means the host or cgroup memory limit is configured and
    fully consumed *right now* — an honest measurement, never conflated with
    unobservable. Capacity-deriving consumers (adaptive admission, the
    in-flight limit, `estimate_safe_training_rows`) all validate through one
    shared helper (`_host_memory.require_positive_available_ram`) and refuse
    a zero with the exhaustion remedy ("available memory is exhausted (the
    host or cgroup memory limit is currently fully used); free memory and
    retry"). The remedy deliberately does **not** offer configuring an
    explicit limit: an explicit limit bypasses the zero observation rather
    than creating capacity, so it belongs only to the unobservable remedy
    ("physical RAM is unavailable; configure an explicit execution memory
    limit"). Because cgroup v2 `memory.current` includes reclaimable page
    cache, a zero can be transient I/O pressure that self-heals — hence
    retry guidance rather than a configuration change. Consumers never floor a
    zero budget up into fabricated capacity: a zero observation is refused,
    while a tiny positive budget floors to the minimum-safe-rows constant (the
    deliberate minimum-viability floor, applied only to capacity that was
    actually observed). A *negative* value is a probe
    defect, not exhaustion — the cgroup clamp floors real headroom at zero,
    so no honest observation is negative; the helper routes negatives to the
    defect remedy ("memory probe defect; configure an explicit execution
    memory limit").
  - *Host availability itself never fabricates.* When every applicable probe
    fails the result is `None`; no synthetic capacity is returned, and
    capacity sources fail closed on it with the unobservable remedy above.
  - *Unknown VRAM warns, observed-insufficient VRAM refuses.* The GPU VRAM
    pre-check is advisory ahead of CatBoost's own device errors: when
    `available_vram_bytes()` is `None` on a GPU-selected training path, the
    check attaches a user-visible warning (estimated need, detection
    unavailable) but does not refuse the launch (`_VramCheck.insufficient`
    stays false); only VRAM actually observed and smaller than the estimate
    blocks GPU training with the switch-to-CPU remedy. An internal failure
    of the pre-check itself is likewise swallowed but surfaced as a job
    advisory, never silently.
  - *Visibility bar per refinement.* "Fails open, visibly" means a different
    surface per refinement, matched to who can act on it: the cgroup clamp's
    failure is an operator condition and logs server-side warnings only; the
    VRAM pre-check's unknown state is a user decision point and surfaces in
    the job warning and the `/estimate` response (`gpu_warning`).
- **macOS available RAM** — psutil's darwin figure comes from the Mach VM page
  counters: available is free plus inactive pages. Speculative read-ahead pages
  are already inside the free count and contribute no separate term. Purgeable
  pages are **excluded**:
  purgeable is an attribute of pages that remain on the active/inactive queues
  rather than a disjoint pool, so adding it would double-count pages already
  inside `inactive_count` and over-admit work. The value is an optimistic
  bound — `inactive_count` includes dirty pages reclaimable only through
  compression or swap, and compressor-held memory is not subtracted; the
  admission OS reserve and safety factor absorb that gap. Total installed RAM
  is never substituted for availability. psutil multiplies the page counts by
  the POSIX page size, but they count host VM pages, and the two differ for a
  translated (Rosetta) process (4 KiB against 16 KiB). `_darwin_page_scale()`
  therefore scales the figure by Mach `host_page_size` over the POSIX page
  size, releasing the host port it took; when the host page size cannot be read
  it logs `darwin_host_page_size_unavailable` and leaves the figure unscaled.
- **Unobservable availability** — when psutil cannot read availability the
  single `available_ram_unavailable` warning records why and the result is
  `None`, never a fabricated capacity.
- **`ExecutionTelemetryEvent`** (`_execution_context.py`) — schema-versioned,
  identifier-free terminal telemetry with a bounded scalar attribute allow-list.

## Control flow

**Preview (`executor.execute_graph`).** Calls
`execution.preview_lineage_cache_key()`, which prepares the selected target lineage and
passes a `LineageCacheKeyRequest` to `_cache.lineage_cache_key()`. The versioned payload
includes `PREVIEW_EXECUTION_SEMANTICS_VERSION`, target/source/port selection, requested
and initial columns, row limit, selected live-switch path, runtime-input evidence, and a
contract fingerprint over enforcement plus target-only/full materialisation scope.
File-backed input changes and input-snapshot pointer moves (a Data Input's snapshot,
or each emitting table of a structured API Input) therefore invalidate the selected
lineage without unrelated graph state changing the key. There is no separate preview-projection
cache suffix.

The resulting key addresses `_preview_cache` (an `LRUCache`, one entry per unique
lineage request). Runtime identity is computed after automatic input preparation and
before strategy planning so a full hit does not repeat graph projection or source/footer
estimation while a refreshed generation is keyed by its new pointer. Every retained entry
therefore carries the immutable `ExecutionStrategyResult` that produced it; a full hit
installs that result on the new `ExecutionContext`, preserving the same visible bounded
diagnostic and provenance without re-planning. The current context still reports its
own admission metrics, while the cached diagnostic describes the execution that created
the cached data. A miss always plans against the current context before any
execution. On a full hit, cached `eager_outputs`/`errors`/`timings` are served directly.
An entry under the request's key that lacks a node or column the request needs (the key
names the target, so only an entry stored under a forced key can) is a miss
(`preview_cache_miss` with `partial=True`): the request executes in full and its result
replaces the entry, nothing merged from the old one. There is no cache extension: one
would have to run the whole graph anyway, since the eager executor seeds from no cached
frame. `_eager_execute()` compiles the preamble (`_compile_preamble`, tolerant
of failure: the walk then builds through `_refusing_code_without_preamble`, which gives
every node that runs code, a `POLARS` node or one with code of its own, a function raising
the preamble's error as an `ExecutionError`, so it is recorded on that node without its
code running and without the preamble's line as its error line) and runs a display walk (`walk_graph` with
`CollectPolicy.display(collect=materialize_node_ids, row_limit=..., column_limits_by_node=...,
record_failures=True)`), returning its collected frames, run order, errors, timings and schemas.
When the caller omits an execution context, `execute_graph()` creates its admitted
`PREVIEW_EAGER` context before any preview-cache work. Cache lookup, hit, extension,
and miss stages therefore always use a concrete context and always record telemetry;
there is no silent no-op stage path.

**Previews under a seed plan.** With `shared_snapshots=True` (the preview route), caching
on in the pipeline settings of the current project (read in whichever process runs the
preview, which runs in the requesting project), and a
target whose lineage `preview_lineage_admitted` accepts, `execute_graph()` opens a
`PREVIEW_EAGER` seed plan — preparing only the inputs it executes, under the caller's
`staging_token` — holds it for the rest of the request, and runs `_execute_graph_core()`
under it; any other preview, including every preview while caching is off, runs the same
core without a plan, preparing its lineage as before. Under a plan the strategy is planned for what the plan builds only
(`materialising_node_ids`), estimated from its seeds' generations (`estimation_graph`),
so a seed covering work that could not be admitted if recomputed keeps the preview
admitted. The core reads the lineage's runtime-input identity once
(`lineage_runtime_input_identity`) and keys the entry by it together with the plan's
seed fingerprint (`_seeded_fingerprint`: `None` when nothing is seeded, so a preview
that seeds nothing is keyed like one without a plan). Every entry records the
generations its rows were computed from (`SeedPlan.read_generations`: seeds, and
captures published and read), in execution order, and a hit first re-validates them
(`_preview_entry_is_current`): each is leased for the rest of the request and must still
be its identity's latest generation, under the identity the graph produces at that point;
a missing or retired generation, a replaced one, or a changed identity evicts the entry
and executes, while corruption and every other storage error propagate. A plan with
captures never stores under its pre-execution key: after executing, the core reads the
runtime inputs again and stores nothing if they moved; otherwise it resolves the plan a
new request would choose and stores under the key built from the first read and that
plan's seeds only when every one is a generation it read. The generations are recorded on the context
(`record_preview_seed_plan`) for the response's `seed_plan`; a hit reports every generation it
re-validated as `seeded`, since it publishes none, so the canvas raises no node-data epoch for a
repeated preview.

An API input bundle containing exactly one labelled frame has one canonical flat
frame, so that frame remains the node's ordinary preview without requiring
`port_label`. A valid multi-frame target with no `port_label` has no canonical flat
frame to preview. Its `NodeResult` is therefore `status="ok"` with empty flat
`columns` and `preview`, while `frame_columns` carries every labelled frame schema.
Supplying `port_label` selects exactly that frame for the flat preview; a label the
target does not emit fails the target as an unknown `port_labels` label does, naming the
tables it has, and never falls back to an arbitrary first frame. Supplying
`port_labels` instead previews each of those frames from the same run into the
target's `port_previews` (a `PortPreview` each, its rows through `_frame_preview`, as
the flat preview's are, and its columns through the same column reading, read from the
frame since a bundle records no flat schema of its own), so each is
what a `port_label` preview of that frame alone answers; a label the target does not
emit fails the target ("<node> has no table '<label>' to preview; its tables are
'<a>', '<b>'."). The frames asked
for are not in the cache key: the bundle holds every frame whichever are previewed.

Before fingerprinting or building functions,
`canonical_dataframe_execution_graph()` resolves every local runtime input field
with `enforce_project_root=True` against the current project's root.
`_resolve_runtime_data_path` repeats the same check at the final builder seam.
Relative, absolute, traversal, mixed-separator, and symlink spellings therefore share
one resolved containment decision on both strategies. A path
spelled inside the configured project cannot acquire that exception by resolving
through a symlink, and HTTP graph payloads are validated against the configured
project before execution so only a direct/operator-controlled caller can select
an external pipeline.

**Shared preparation and node boundaries.** `_prepare_execution()` consumes a
`PreparedExecutionRequest` before either engine starts policy-specific planning. It
canonicalises runtime paths, calls `projection_planner.prepare_graph` once, validates
graph-shape contracts for exactly the executed subset (routes can submit raw frontend
graphs that bypass the parser), normalises required-column seeds, fixes the active
strict/degraded contract policy, and builds child, full-parent, and incoming-edge
indexes. Ancestor/live-switch filtering is explicit in `prepare_graph`; the strict
topological sorter receives only the resulting relevant edges. A node subset sorted with a
broader edge set is refused (`UnknownEdgeEndpointError`); a caller filters the edges first.

**Automatic input preparation.** Between `_prepare_execution()` and strategy planning, the
lazy engine calls `haute._input_preparation.prepare_input_snapshots()` over the pruned
order (and `executor.execute_graph` calls it before its request planning), so a missing or
stale snapshot generation is built or refreshed — under the current native cap in-process,
or in a spawned hard-capped worker admitted from the execution's budget — before the RAM
estimator reads generation metadata, and before the preview path computes its runtime
identity, so a refreshed generation's pointer is the one keyed. `schema_only` executions,
executions without an admitted context, and planned executions skip it (a seed plan
is opened only after preparing exactly the inputs it reads). The IO-layer specification owns the
lifecycle, the cap gate, the single-flight, and the `InputPreparationError` reason codes;
the engine owns the call order, the `input_snapshot_auto_build` warning, and the
`input_preparation` list in `ExecutionContext.metrics_payload()`, typed by
`InputPreparationRecordPayload` on `haute._execution_schemas.ExecutionMetricsPayload` and
regenerated into the frontend contracts. A planned execution adds, the same way,
`shared_snapshot_seeds` (node, identity digest, generation id, the columns read),
`shared_snapshot_captures` (node, identity digest, capture kind, outcome `published`,
or `superseded`, the published generation id or null, the columns written),
`shared_snapshot_capture_skips` (node and reason, `cheap_segment` or
`slice_transparent_feeder`, recorded from the plan's `skipped_captures` when the plan is
entered and carried through worker evidence like the other lists), and
`warnings` (`code`, `node_id`, `reason`), which carries
`snapshot_capture_superseded` for every capture that kept its own
data. `_runtime_input_paths` signs a snapshot-backed
input by its generation pointer and its current source signature.

Both engines construct one `NodeBoundaryRunner` from that result and their common
function table. Opening a boundary resolves its effective column contract
(`_resolve_effective_contract`; only `PREVIEW_EAGER` degrades known
`ConfigError`/`OSError`/MLflow boundary failures to opaque), records the shared
checkpoint/demand metric, and supplies edge-aligned frame routing. The runner applies
the same pre-call input contract and simple-join schema checks and the same post-call
output contract on both paths. It does not own collection, projection refinement,
cache/checkpoint decisions, timings, or error adaptation.

**Display walks (preview and trace).** A display walk consumes the shared prepared
execution, computes a backward column-projection plan when required-column seeds are
supplied, and builds per-node callables via `_build_funcs()`. It then walks `run_order`
once: for each node, the shared runner checks input columns against the contract before
calling the node function, calls it, checks the columns of the frame it returned against the
output contract, applies `selected_columns`/`column_renames`, and either materialises the result (`streaming_collect`) or — when
the policy's `collect` restricts collection to a target-only preview — keeps it lazy
and reports schema via `collect_schema()` without collecting. Sources and API-input ports
are never capped. A materialised node collects its own plan limited to
`row_limits_by_node[node]`, or `row_limit` when unset, after projection and column-limit
selection (each frame of a multi-frame node), and a limited collection never feeds a
consumer, nor one narrower than the columns its consumers need: consumers then read the
node's uncapped plan, which `WalkResult.frames` also exposes. A display walk decides
which frames its collects share (`_frames_to_share`), and collects with Polars'
common-subplan elimination off (`_DISPLAY_COLLECT_OPTIMIZATIONS`), whose own cache in a
simple diamond stops the row limit reaching the source. A cache in a collected query holds
the whole frame and stops the row limit reaching what produced it, while recomputing the
frame once per path reads only the rows the limit lets through, so a frame several edges
read is shared only when two of those edges reach one collected node and that collection
has no row limit, or the frame's lineage holds a node whose `limit_blocker` names an
operation the limit cannot reach (an aggregation, a window, `unique`, opaque Python). A
lineage runs up only the inputs the limit reaches (`_inputs_the_limit_reaches`): a node's one
input, unless its code joins frames (`NodeRecomputeFacts.joins_frames`: it may join its
input as the lookup side, read whole); an Edge Join's probe side, the side whose rows it
keeps (its base input for a left, semi or anti join, its join input for a right join), the
other side being read whole either way, and neither side of an inner, full or cross join;
and of a node with several inputs none, as the analysis cannot tell which the limit
reaches. A limited collection feeds its consumers its plan, so a path runs on
through it; one without a limit feeds them its DataFrame, so a path stops there; and a node
whose builder reads its input through a Python scan, which collects it in a query of its
own (`src/haute/_graph_walker.py::_READS_INPUT_IN_SEPARATE_QUERY`: Model Score,
Optimiser Apply, Scenario Expander, Output, Workbench Output; a Rating Step, which reports
no miss, is a plain left join), ends every path into it. A seeded node is read from its
snapshot, so the lineage stops at it, and a frame the analysis cannot classify is
recomputed. A shared frame reaches every edge through one `cache()` per source frame,
picked by port. Polars scopes a cache to one query, so separate collections never share
one; consumers of a collected node share its DataFrame instead, when it holds every row and
column they need. A measuring walk shares nothing, and a sink walk only what one quote holds
(**What one quote holds**, below).

Under a leased `snapshot_plan` (`haute._seed_plans`, resolved for this exact execution
by `_check_snapshot_plan`) a display walk runs only the plan's seeds and executed nodes,
in `order`, and returns that order: nothing above a seed is built. A seeded node's frame
is `SeedPlan.seed_frame` — its generation projected to its demand — and is reported and
collected like any output but never selected, renamed, contract-checked, or captured
again; each seed is recorded as `shared_snapshot_seeds` evidence. A pass-through node's
output is its selected edge's frame (`decision.pass_through_edges`); its builder, wired
for every input, is not called. Projection is planned from the plan's negotiated
`planning_required_columns` — API-input ports load that demand too, never the caller's
pre-planned strategy — so a capture writes every column its generation must keep, while
each collected node collects only the caller's own demand. Every source is bound first
and the plan's inputs verified (`_PlannedCaptures.verify_inputs`) before anything is
collected. Each executed node records its dependency closure, and a capture point is
written by the chunked writer through the same `_PlannedCaptures.capture` the lazy engine
uses — an edge join with the recipe of the frames its builder received — right after its
output is formed and before anything below it is collected: consumers and the
node's own collection read the publication, or, on supersession, the
request-owned artifact (`snapshot_capture_superseded`). The row limit still applies only at
collection, so every capture holds the node's full output — the only builder that
consumes the limit is Model Score, whose row-local scan scores every row a consumer pulls.
A capture's `SourceCacheError` or `OSError` is the store's failure and propagates even
when the walk records failures; any other failure while capturing is the node's own computation
failing and is recorded at the node like any other. A bare `MemoryError` is never recorded: it
is native code (CatBoost's `bad allocation`) failing an allocation the process's memory cap
refused, which is the run exceeding its budget rather than a fault of the node that happened to
allocate. Under a context with a memory limit and a working sampler it ends the walk as
`ExecutionMemoryLimitExceededError` naming the budget; otherwise it propagates as it is.

A recorded failure's message (`WalkResult.errors`, which the preview response carries as
`error`, and which a node below it quotes after `Upstream node(s) failed:`) is the exception's
text, except that a Polars error's stops where Polars appends what it was resolving to a lazy
plan's failure: the `Resolved plan until failure:` dump of the plan (whose scans print the
cache's absolute paths) and the `This error occurred with the following context stack:` list of
operations. A missing column (`ColumnNotFoundError`) reads `Column "x" does not exist.`,
whichever of its two wordings Polars used (`"x" not found`, or `unable to find column "x";
valid columns: [...]`, whose list of the frame's other columns is dropped); any other Polars
sentence stays as it is. The `node_failed` log event keeps the whole
text, and the exception itself is unchanged (`_execute_lazy.node_failure_message`, which a job
or a write uses for the pipeline's own errors too: server-api, "Error handling").

A recorded failure's error line (`WalkResult.error_lines`, which the preview response carries as `error_line`) is what `_extract_error_line` finds: a `SyntaxError`'s line, the innermost `NODE_CODE_FILENAME` frame line `_exec_user_code` stashes on an exception raised while the code runs, or a `line N` in the message. A stepped Polars transform's plan error (a missing column, a type mismatch) carries none of these, because its lazy plan fails only when the walker resolves the node's schema, after the code ran. For that case the walker keeps a stepped transform's input frames until it has collected: when the node fails while it is built and shaped, where a display walk resolves every node's schema, and on its `_NodeFrame` (`inputs`) through its collect, where a step Polars 2 refuses only on rows fails. When the recorded failure has no line and is a Polars error, `_located_step` asks the node's function for the step. Only `_builders._build_transform` gives a function that locator (`failed_step`, which returns a `StepFailure`: the step's first line and, when Haute knows it, what to change): an input-mode `polars` transform whose steps contain no `free_code` step, since free code can replace the frame and replaying it would run authored code a second time. The frame-mode surfaces (Data Input, External File, Rating Step, Model Score, Scenario Expander, Explore) have none: their steps start from a frame the node builds itself, which replaying would rebuild. `_builders._failed_step` first resolves the schema of the node's full plan, executing the rendering through the same `_exec_user_code` call the transform made, on the same input frames. When it does not resolve, it renders each prefix of the steps with `render_polars_steps`, executes it the same way and resolves its schema, which reads no rows; the first prefix that fails names its last step, and the error line is the first line of that step's range in the node's code. When it resolves, the failure came once rows arrived: each step is checked against the schema before it (`_polars_steps.step_refusal`), and the first that does something Polars 2 refuses only on rows (a cast in `CAST_REFUSALS`, a parse of a column that is not text, std or var of a duration) is named with what to change; otherwise the failure was the data's (a strict cast meeting a bad value) and no line is added. The exception is unchanged: the walker records what to change on the first line of the node's error and Polars' own message after it, so the card's badge shows what to change. A successful run renders and executes nothing more.

`selected_columns` has exactly one interpreter: this shared post-call filter, applied to
every node's output in every execution profile. Source builders never push it into the
physical read and never validate it against the file schema, so a Data Input's post-load
code may add or consume any column — a column the code creates can be selected — and a
stale selected column is simply absent from the output rather than fatal, identically in
preview and bounded profiles. A selection none of whose columns the frame still has (an
upstream rename) is refused as a `NodeConfigError` on `selected_columns` naming the node and
the columns: keeping every column instead would silently widen the node's output. Projection's
static output schema (`_configured_output_schema`) proves none for such a selection. A node may deselect or rename a column it creates: its output contract
describes what its builder creates, so every walk checks it against the frame the node
returned, before the node's own selection and renames, while the node's reported, cached and
downstream columns are the shaped ones. A builder that fails to create a promised column
still fails with the output-side message, whether or not the node shapes its output; a
consumer that needs a column its parent deselected or renamed fails with the input-side
message, naming the consumer. The physical scan projection comes from planner demand only, carried
back through the node's post-load code (see "Data Input post-load code participates in
projection planning").
A target-only preview therefore limits only the target with SQL `LIMIT` semantics — Polars
pushes the slice upstream only where the result is unchanged — a full materialisation
gives every node its own limited output, and trace passes its head-frame prefixes.
The Polars floor (`polars>=2.0`) keeps this contract: releases before 1.43 (measured on
1.39.3) buffer a left join's entire probe side before a downstream slice stops it, so a
100-row preview below a join on a 10-million-row input held about 8 GB, where 1.43.2 and
later stream it in under 1 GB.
Non-positive limits raise `ValueError`, and `PREVIEW_EXECUTION_SEMANTICS_VERSION`
(`preview-materialisation:v2`) keeps older cache entries from being served. Exceptions are
captured per-node when `swallow_errors=True`, except
`ContractMismatchError` and `SchemaMismatchError`, any `HauteError` whose class
declares a stable public `error_code`, plus `ExecutionCancelledError` and
`ExecutionMemoryLimitExceededError`, which always propagate. The preview route
adapts either explicit mismatch to the same in-situ error response.

**Python scans (`_polars_utils.py`).** Polars treats a Python UDF (`map_batches`) as
opaque, so no limit passes below it. A registered IO source is a scan instead, and Polars
hands it the limit, projection, and predicate it may push — only where doing so leaves the
query result unchanged; its contract reads `n_rows` source rows, then applies the
predicate, then the projection.

- `row_local_python_scan(input_lf, transform, *, schema, generated_columns,
  required_input_columns, input_predicates_allowed, elide_transform_when_unused,
  input_schema=None, execution_context=None, node_id=None)` wraps one input plan and one
  row-local transform. `schema` is the exact output schema, and every non-generated column
  must be an input column of the same dtype; construction validates the declarations and
  raises `ValueError` on any mismatch. For each call the source caps the input at
  `n_rows`; pushes the predicate into the input when permitted and none of its root columns
  is generated, otherwise keeps it for the output; decides the transform is needed unless
  elision is permitted and neither the requested columns nor the kept predicate reference a
  generated column; narrows the input to the requested non-generated columns, the kept
  predicate's non-generated roots, and — when the transform runs — the required input
  columns, retaining one carrier column for an empty projection; collects ordered bounded
  streaming batches with execution checkpoints (stage `row_local_python_scan`); and yields
  each transformed (or elided) batch after the kept predicate and the projection. Eager
  preview/trace model scoring and the optimiser ratebook's miss guard use it.
- `fanout_python_scan(input_lf, expand, *, schema, fanout, generated_columns,
  required_input_columns, input_schema=None, execution_context=None, node_id=None)` wraps one
  input plan and an expansion that turns every input row into exactly `fanout` output rows in
  input order. Polars pushes no slice below an `explode`, so the expression form of a
  row-expanding node expands every input row before a preview's `head(n)` keeps its first few;
  the scan form reads `ceil(n / fanout)` input rows for a pushed limit of `n`. It validates the
  same declarations `row_local_python_scan` does (plus a positive integer `fanout`); narrows the
  input to the requested non-generated columns, the predicate's non-generated roots, and the
  required input columns, retaining one carrier column for an empty projection; reads the input
  in `chunk_size // fanout` batches so an expanded batch stays within the caller's chunk size
  (stage `fanout_python_scan`); and yields each expanded batch capped at the remaining limit,
  then the predicate, the projection applied by `_register_python_scan`, closing once the
  limit is met. The eager preview
  builds `scenarioExpander` with it (`_node_apply.expand_scenarios_bounded`); a run without an
  interactive row limit expands through the expression.
- `limited_python_scan(produce, *, schema)` runs a `produce(n)` callable whose first `n`
  rows equal the unlimited result's and casts its output strictly to the declared schema
  (OUTPUT assembly). `key_prefix_python_scan(input_lf, apply, *, schema, key_column)` runs a
  per-key computation emitting one row per non-null key in ascending `Utf8` key order; a
  pushed limit `n` reads only the key column to pick the first `n` keys and applies to those
  keys' rows (sum-constraint online optimiser apply).
- `_register_python_scan` runs every source in the caller's copied context variables on
  engine threads and hands it the pushed predicate unchanged. It alone applies the pushed
  projection to what a source yields (`_projected`): asked for no columns, as a cross join
  or a count reading a scan's rows alone asks, a batch keeps its height with no columns,
  since a frame selected down to none has no rows. The `polars>=2.0` floor
  guarantees that predicate is evaluable: releases before 1.44.2 also pushed a sort-limit's
  engine-only `dynamic_pred` bound into IO sources, which panicked when evaluated.
- A sink started inside a Python scan runs on the scan's own thread, never in the
  background. Polars runs a background sink (`collect(background=True)` of a lazy sink
  plan) on a thread of its pool and holds that thread until the sink ends; a background
  collect holds none (measured on Polars 2.0.0). A scan stages a frame it cannot slice
  with such a sink (`bounded_collect_batches`), and that sink reads the scans below it:
  run in the background, the sink of each scan in a chain held a pool thread while it
  waited for the scan below, and a chain deeper than the pool never finished (rating
  tables with no default, each guarded by a scan behind the last, stopped an 8-thread
  preview worker and a scorer in a pool of 16). `_register_python_scan` therefore marks
  the copied context each source call runs in, and the collect seam collects a plan
  declared a sink (`sink=True`) directly when that mark is set. One function builds every
  lazy sink and declares it, `execution_sink(lf, target, *, fmt, execution_context=None,
  **options)`, so no call site can build a sink and collect it undeclared. Such a sink is
  not cancelled natively: its cancellation and memory checks are the checkpoints before
  and after it and the poll of the query that reads the scan, which stays a background
  query. `tests/test_collect_engines.py` holds the four places the rule rests on: only
  `_cancellable_collect` passes `background=True`, only `_register_python_scan` registers
  an IO source, only `execution_sink` builds a lazy sink (any `sink_*` call whose `lazy`
  is not the constant false), and only `execution_sink` says `sink=True`.
- An exception raised while producing a batch propagates as itself. Polars hands a source's
  own exception, class and attributes intact (a `BaseException` such as a cancellation, or a
  `MemoryError` subclass, included), to `execution_collect`, the background cancellable
  collect, `bounded_collect_batches`, every sink, and a direct `.collect()`, under every
  engine, so typed errors (including cancellation and memory-limit signals raised by nested
  checkpoints) keep their types with no translation by Haute.

**Chunked writes (`_chunked_writes.py`).** Polars' streaming engine does not bound the
memory of one long query over a large input: a single native sink's peak grows with the
rows it reads (1.3 / 3.0 / 5.4 GiB for 1M / 3M / 10M rows of a 60-column frame), and an
equi-join holds its whole lookup side's hash table whatever the other side holds (4.8 GiB
for 10M String keys joined to one row). No Polars setting — streaming chunk size,
`maintain_order`, row-group size or prefetch, buffer sizes, the out-of-core budget — changes
that. What stays bounded is a driver loop of one small query per chunk, each sunk natively
into its own part file (a single file appended chunk by chunk is seven times slower).
`write_parts(directory, frame, *, join=None, recipe=None, chunk_rows=None, fast_checkpoint=True,
execution_context=None, node_id=None)` writes a node output that way as ordered
`part-NNNNN.parquet` files and returns its `ChunkedWrite` (`strategy`, `parts`,
`staged_inputs`, `native_reason`, `blocking_operator`, `input_slices`, `digests`),
checkpointing between parts; each part's
xxh64 digest is computed while the part is written (a `HashingWriter` around the sink,
and around `write_parquet` for an in-memory part), returned as `ChunkedWrite.digests`,
and handed to the capture's artifact before publication; a prewritten scored capture's
digests, one per part, come from its `ScoreOutputDestination`; an explicit node-data build
hands over its write's digests the same way:

- **`sliceable(lf)`** walks Polars' optimised IR of `lf.slice(1, 1)` through Polars' private
  plan visitor (`LazyFrame._ldf.visit()`), at the IR major version `_SUPPORTED_IR_MAJOR` names
  (15, Polars 2's); another version answers False, so an unread plan costs a staging write but
  never a wrong row. It reads each node's kind, a `MapFunction`'s function name, a `Scan`'s
  `scan_type` and `file_options.n_rows` (an `(offset, length)` pair once the slice reaches
  it); the optimiser's projected-parquet borrow reads the same visitor, gated on the same
  major. A test pins the gate to the installed Polars' IR major, so a Polars release that
  moves it fails that test instead of silently staging every write. It is True only for one chain of
  `HStack`, `Select`, `SimpleProjection`, or `rename`/`unnest` map nodes down to one leaf that
  received the slice — a Parquet/IPC `Scan` whose `n_rows` is set, or a `DataFrameScan`. Polars
  pushes a slice through a projection only when its expressions are row-local and otherwise
  keeps a `Slice` node; `Distinct`, `GroupBy`, and `Sort` absorb a slice and recompute a
  global result per slice, so any node outside the chain answers False.
- **Chunked join** (`join=JoinRecipe(base, join, config, finish)`): the base drives every join
  but `right`, which the join side drives. A side that cannot be sliced is first staged by the
  writer itself and removed before returning. The writer resolves the native join's schema
  first, so a `validate` Polars rejects at schema resolution (`right`/`semi`/`anti`) raises
  Polars' own error and writes nothing; `cross` ignores `validate` as Polars does; on
  `inner`/`left`/`full` the whole checked side is proven unique before any part — non-null
  keys only, a hash-partitioned group-by of about `chunk_rows` keys at a time, which filters
  the checked side once per partition — and a violation raises Polars'
  `ComputeError("join keys did not fulfill <v> validation")`. Each
  driving chunk probes its lookup matches (`semi` on the chunk's keys, `head(chunk_rows + 1)`);
  when they fit and their keys are unique the chunk joins them directly, otherwise per-key
  match counts split the chunk into consecutive groups of at most `chunk_rows` expected output
  rows, and a driving row whose matches exceed a part is written a window at a time. A window
  is an index range, not an offset: the writer reads the lookup with a row index (a reserved
  name made unique against the lookup's own columns), each window is the `chunk_rows` smallest
  indices above the previous window's maximum, and the collected window is sorted by that index
  and the index dropped before it is joined. The windows are disjoint and complete whatever
  order the engine returns rows in, and the sort restores the lookup's own order, which
  `bottom_k` does not promise. The writer counts the rows it wrote for that driving row and
  raises `RuntimeError` naming the expected and written counts if they disagree, so a short or
  over-long read fails loudly instead of publishing a wrong part.
  A `semi`/`anti` join reads only the lookup's distinct keys. A `full` join adds the lookup
  rows no driving row matched, once each and in the lookup's order, after every driving
  row, as the full join of an empty base with them: where an ordered full join places them.
  To find them it semi-joins the base's key columns against each `chunk_rows` slice of the
  lookup, so a full join reads its base keys once per lookup slice: bounded in memory, but
  slower than one native sink as both sides grow. Measured on 24 September 2026 with
  500,000-row chunks and half the lookup keys unmatched, at a similar peak: 0.17 s against
  0.09 s native at one million rows a side, 1.09 s against 0.35 s at five million, 2.66 s
  against 0.74 s at ten million. A larger streaming chunk size in the pipeline settings
  reads the base fewer times. A cross join whose lookup is larger than one chunk is likewise
  bounded but slow, re-reading each lookup slice for every driving slice of one row (67.3 s
  against 8.4 s native at 2,000 × 600,000 rows). A lookup that fits one chunk is collected
  once and joined with each driving slice (28.3 s against 19.3 s native at one million ×
  1,000 rows, 0.46 s against 0.20 s at one million × 12): a scenario expander's small lookup
  stays within 2.5 times native.
  Every join states its order (`maintain_order` is required), and so does every frame join
  in `src/haute/`, the assistant's examples included: `"none"` where nothing reads the
  order (a count, a table keyed by id, a sort after it), held by `tests/test_join_orders.py`.
  An order naming the driving side keeps Polars' order: each part is sunk on the streaming engine, which keeps a
  `maintain_order` join's order on Polars 2, its matches read in the lookup's order, so the
  parts read back as the native join row for row and in order; an order led by the lookup
  side is written natively (`native_reason="ordered_by_lookup_side"`). Measured on Polars
  2.0 with 500,000-row parts: sinking an ordered part instead of collecting it in memory
  peaked 13% to 21% lower at the same time (four million rows against 1.2 million), and
  chunking an ordered full join peaked 29% to 36% lower than one native sink at 2.2 to 2.6
  times the time (five and twenty million rows against 2.4 million), the trade this
  writer makes. The whole-join native path below applies to ordered joins too.
- **Sliced**: a sliceable frame is written one `slice(offset, chunk_rows)` per part.
- **Input-sliced** (`recipe=WriteRecipe(input, fn, finish, reason, blocking_operator)`): when the frame itself is not sliceable, but the node is proven chunk-local, the recipe applies its builder function and post-shaping to each `slice(offset, chunk_rows)` of `recipe.input`. Before writing, equivalence between `recipe.native()` and `frame` is verified by schema and `explain(optimized=False)` (two in-memory frames of equal schema being indistinguishable this way). If `recipe.input` is not sliceable, the write falls back to native with `input_not_sliceable`. A rejected recipe (no function) falls back to native carrying the decision's reason and blocking operator. A `select` that reads no input column (`df.select(pl.lit(1).alias('one'))`) is one row whatever its input, so the classifier refuses it with `column_free_select` and it is written natively, never one row per slice.
- **Native**: anything else is one native sink into `part-00000.parquet`.

Precedence is explicit: a join recipe first, then `sliced` when the frame is sliceable, then
`input_sliced` when a write recipe with a function is present, then `native`.

A sliced write, a keyed chunked join and an input-sliced write report the resolved
`chunk_rows` as their
rows-per-part bound. A native write and a cross join report none, because neither applies
that bound: a native write is one sink at the ambient streaming chunk size, and a cross join
sizes its parts by the lookup side. An input-sliced write additionally reports `input_slices`;
a native fallback records `native_reason` and `blocking_operator`.

Every part is conformed to the output's schema; an empty output is one empty part. Sink
and display walks build a recipe for every edge join they build, from exactly the
frames they hand its builder (roles from the edges' target handles) plus the node's own
`selected_columns`/`column_renames` step; `execute_lazy_graph(join_recipes=...)` hands them
to a caller that writes a node in full, and `unshaped_frames=...` hands it, for every node
that shapes its columns, its frame before that step. Beside edge joins, the lazy engine builds
write recipes for single-input `NodeType.POLARS` nodes by classifying their code with
`classify_chunk_local_polars_code` (with bound source frame names and preamble selector aliases)
using the prepared boundary's source nodes directly. A Data Input with post-load code gets one
too: its builder returns a `SourceWithCode`, whose `open_scan` opens and projects the source's
scan and whose `apply_code` runs the code on a frame (calling it does both). A sink walk opens
the scan once, builds the output from it, and records a recipe whose input is that scan and
whose function is the code, classified with the frame name `df`. So a filter in a Data Input's
code is written `input_sliced`, a slice of the source at a time, as the same filter in a
Transform is, where before it was written natively; a Data Input whose code Polars can slice
through (adding columns) is still written `sliced`, and one whose code is not chunk-local
(a sort) still natively, carrying the classifier's reason. Missing source nodes are invalid prepared
state and must fail, never silently omit a recipe input name. An edge from a request input
(API, Quote or Workbench Input) with no `sourceHandle` names no table: `_build_funcs` gives its
consumer a function that raises `ConfigError` naming the consumer and the input instead of
building it, since the builder binds names to frames by position and the edge's frame would
reach it without a name. A multi-frame input's edge fails first, when the consumer's frame is
picked, naming the tables it has.
The recipe composes the node's column shaping step as finish; an ineligible node carries the decision's
reason and blocking operator without a function, and `write_recipes` hands them to callers that
write a node in full (`_PlannedCaptures.capture` composing its own column step, and
`_build_node_snapshot`). For pass-through nodes (`src/haute/_node_specs.py::PASS_THROUGH_NODE_TYPES`), the engine composes
a pass-through's recipe forward from its parent's (`parent_recipe.then(project).then(column_step)`)
across the selected edge (`pass_through_selected_edge`), gated by frame identity or the equivalence
check (`check_recipe_equivalence`); a rejected parent recipe rejects the child with the parent's
reason and blocking operator.

The recomputation classifier appends diagnostic calls only in report mode.
Its internal report collector requires an active report; invoking it without
one is an invariant failure, rather than a silently discarded diagnostic.

**Batch collection (`_polars_utils.py`).** `bounded_collect_batches(lf, *, chunk_size,
maintain_order=False, execution_context=None, stage_name="collect_batches", node_id=None)`
is the one seam that streams a query's result as batches of at most `chunk_size` rows
(the deploy container's scoring spool, the frontier auto-range reducer, which reads the
optimiser stage's data-input frame in batches of `current_streaming_chunk_size()` rows,
online optimiser apply explanation, and row-local Python scans). Polars applies no
backpressure to `sink_batches`, `collect_batches`, or a Python source, so a consumer slower
than the engine let it materialise the whole frame (8.3 GiB for a 10M-row, 60-column
frame). Every batch is therefore its own query, issued only when the consumer asks, in the
caller's thread and context, under one strategy fixed before the first batch:

- **sliced** — `sliceable(lf)`: each batch is `lf.slice(offset, chunk_size)` collected,
  after one query that counts the rows. A failure in batch k raises after batches 0..k-1
  were delivered; closing early issues no further query.
- **in-memory** — the frame cannot be sliced, and its run keeps its frames in memory
  (`ExecutionContext.in_memory`: a request of one quote, or a preview under the `in_memory`
  pipeline setting, see Pipeline settings): the frame is collected once, in the stage
  `stage_name`, and sliced, with no row budget, since the whole frame is already held. A
  failure raises before any batch. In any other run a derived in-memory plan is staged
  like any other: its output can expand.
- **staged** — anything else is written once by `write_parts` into a private temporary
  directory and its parts are sliced: a failure raises before any batch, and the directory
  is removed on exhaustion, close, or failure.

Batches follow the frame's order under every strategy (`maintain_order` is always
honoured). An engine failure is never a short result: it raises, a Python-scan exception
as itself. Each batch query of a sliced or staged frame runs inside the
execution stage `stage_name`; checkpoints run before the first batch and after each one.

Before `_build_funcs()` constructs a JSON `apiInput`, eager and lazy execution
derive a per-source `{port_label: columns | None}` demand from the prepared
lineage's complete edge keys and actual `sourceHandle` values. Only ports
on relevant edges are requested. A concrete edge demand is used only when every
demanded column belongs to that declared port; otherwise that port remains
full-width and its unprojected boundary remains diagnostic. Multiple consumers
of one port union their proven columns, while one opaque consumer makes that port
full-width. Previewing an API-input source without a selected port requests the
full bundle. Demand-scoped ancestors continue to report the complete declared
schema through flat `columns` for a single port and through `frame_columns` for
every configured multi-port frame; schema visibility never requires loading an
unused parquet payload.

The runtime-input fingerprint (`_stat_gated_runtime_path_fingerprint`, for every node
kind) and the snapshot-freshness checks of automatic input preparation and data-point
resolution all read the shared content signature (`_source_proof.file_signature`), so
their independently initiated calls share one process-wide proof behind an unchanged
freshness token, and a restarted process reuses the durable record of a proof made under a
native revision ([caching](../caching/low-level.md#durable-source-proofs)). A file's runtime record is `{path, exists, is_file, size, mtime_ns,
hash_algo: "xxh64", content_hash}` from that signature; a missing path or a directory is
signed by its stat. A direct Parquet Data Input whose path is a folder or glob pattern
also signs every file it names (`_source_proof.source_files`) as `path:<n>`, so a
rewritten, added or removed file changes the identity although the folder's own stat or a
pattern that names no single path does not. A structured `apiInput` record also signs each emitting table's
generation pointer (`snapshot_pointer:<label>`), so publishing a new generation of any
table changes the identity even when the source is unchanged. This is a versioned
`RUNTIME_GRAPH_INPUT` byte-layout change. The first observation or any token movement
performs the full content hash, and a path without a native revision stays visible
through the proof's `source_revision_unavailable` warning. The strategy planner and the
runtime loader read the published table generations, never the source.

An exact empty edge demand means that the consumer needs row cardinality but no
user column (for example `select(pl.len())`). A projection is a `select`, and a
`select` with no column has no rows (Polars 2 keeps the height only of a frame a
`drop` leaves with no column), so source, edge, and capture projection retain
exactly one deterministic schema-ordered carrier column. The carrier is a
physical execution detail, not a logical demand: it is removed naturally by the
consumer and must never broaden to the whole source or collapse the row count.

**The graph walker (`_graph_walker.walk_graph`).** One walk runs one execution: it
prepares the graph (`_prepare_execution`), checks a seed plan against the execution
(`_check_snapshot_plan`), prepares inputs, binds each seed's leased generation, plans the
strategy and column demand, builds the functions of every node it will invoke (not
seeds, not pass-through nodes), and visits `run_order` — the prepared order, restricted
under a plan to its seeds and executed nodes. A sink walk (`CollectPolicy.sink()`) is the
lazy execution described next; under a plan every source is built (invoked, shaped and
contract-checked) before the walk, the plan's inputs are verified, and the walk then
visits `run_order` as written, so a captured source is captured in walk order after the
check and records its pre-shaping columns like any other capture. `WalkResult.order` is
the prepared order. The Data Output sink (`prepare_data_output`) runs through
`walk_graph` and slices its own write by `WalkResult.write_recipes`;
`execution.execute_lazy_graph` returns the walk's frames, order, parents and names, and
copies its join and write recipes and pre-shaping frames into the caller's dictionaries
once the walk has finished. A walk that does not record node failures marks an exception
raised while it builds or runs a node with that node's id
(`errors.mark_failing_node`, read by `errors.failing_node`; the innermost node wins) and
re-raises it unchanged, so a caller can say which node failed; a failure a lazy frame
raises only when a later caller reads its schema carries no mark. A walk given an
execution context runs inside `reading_for(context)`: only a sink walk builds its nodes
in a stage, and an input a display or measuring walk reads outside one (the preview's
schema walk after its stage, the assistant's data check) is still its execution's,
released with it.

A display walk (`CollectPolicy.display(...)`) is described under **Display walks** below;
the preview and the trace run one. Its caller plans the strategy
and prepares inputs; the walk plans demand from the caller's own required columns (under
a plan, the negotiated ones), narrows an edge only to a demand the parents' built
schemas prove, reports every node's schema before and after its own shaping
(`WalkResult.available_columns`/`output_columns`/`frame_columns`), collects the nodes the
policy names under its row and column limits (`WalkResult.collected`), keeps every
node's uncapped plan (`WalkResult.frames`), and records a node's failure against the node
when the policy says so. Under a plan each source is built
whole (invoked, shaped and contract-checked) before the input check, and a failure there is
held until the walk reaches the node; a pass-through node's builder is neither built nor
called, and its boundary is not opened, so it resolves no contract and records no demand
metric; a multi-frame source's closure is recorded like any node's; and a seed's frame is
bound before the walk.

**Sink/lazy execution (`execution.execute_lazy_graph` → a sink walk of `walk_graph`).**
Consumes the same `PreparedExecution` and `NodeBoundaryRunner` as eager execution,
plus: a fuller backward projection analysis (a seed plan, a
non-live source, or explicit required columns triggers it; the execution profile
never does), then `_build_funcs()` for the nodes still needing construction. Each node's lazy
frame is built by the walk's node step (contract-checked the same way as eager) and —
under a seed plan — captured when it is one of the plan's capture points (below), after
which `_release_consumed_parents()` drops parent frames with no remaining consumer (a
source, a preserved output, or a captured or seeded node — a cheap scan of a held file — is
kept). Without a plan nothing is captured into shared snapshots and nothing is
checkpointed. `gc.collect()`/`_malloc_trim()` run every
`_GC_BATCH_INTERVAL` (3) materialisations, not every one, since Polars/Arrow buffers are
freed immediately on `del` and full GC only matters for cyclic Python garbage.

**What one quote holds.** A sink walk without a plan whose run keeps its frames in memory
(`ExecutionContext.in_memory`: a request of one quote) works out a node once, as it reaches
it, when the node is below the request input and more than one edge of the run reads it
(`_nodes_to_hold`); its readers then start from its rows (`_hold`). Nothing else is held: a
node one edge reads, one worked out from reference tables alone, anything in a schema-only
walk, and anything in a run that bounds its memory, a caller that names its profile among
them. The held frame has the columns its readers' planned demands name (every column where
one of them reads the frame whole), and `column_cache` keeps all the node puts out, so a
reader that lacks a column is told a similar one it does have. It is collected on the
streaming engine under the run's context, so a cancellation, or a sample over the memory
limit, ends the walk there. Any other failure leaves the node a plan (`frame_not_held`, its
error's type alone): the query that reads what failed raises it as it does of any lazy frame,
naming no node, and one that does not read it answers.

When a seed plan's negotiated demand names a broader concrete column set than the
immediate runtime request, backward projection is planned from their union, so source
and intermediate projections retain every passthrough column a capture needs. If a
column required only by that broader demand is absent from the actual runtime schema, it
is removed from the edge projections and the capture is written without it. A missing
capture-only column never fails otherwise-valid runtime execution; a missing
runtime-required column still raises the typed contract mismatch at the first proven
boundary. A column in an edge's `optional_by_edge` (one only nodes that read it where it
exists, such as a Model Score's exposure offset, ask for through that edge) is demanded like
any other, so projection keeps it where a parent has it, but it is not runtime-required there:
the edge drops it from the projection instead of failing. Another node that requires a column
of the same name (a Polars node computing from the exposure) keeps it required on its own
edges, so a parent that lacks it is refused there by name.

**Planned executions (`snapshot_plan`).** A sink walk given a leased
[seed plan](../caching/low-level.md#seed-plans) runs exactly that plan. The plan must have
been resolved for this target, source, profile, and lineage fingerprint (`ValueError`
otherwise). Planning demand is the plan's negotiated demand, handled as above: a negotiated
column the run itself does not need is best-effort. Each seed enters as its leased generation projected to its demand (carrier-preserving), and only the
plan's executed nodes and seeds are built. A pass-through node is not built: its output is
its selected edge's frame (`select_edge_source_output`, then the edge projection,
`selected_columns`, and renames). Admission and materialisation estimation see only the
plan's executed nodes (`materialising_node_ids` on both strategy planners), so a
materialisation on an unselected branch or covered by a seed is neither estimated nor
refused, and estimates run on the plan's estimation graph — each seed read as a direct
Parquet input of its leased generation — so a materialisation below a seed is sized from
that generation's metadata rather than from computation the run skips. Projection is still
planned on the full graph, exactly as the seed planner planned it. Source nodes are built first — they have no parents, so the order stays
topological — and only once every source is bound is the runtime-input fingerprint of the
executed nodes recomputed; if it no longer equals the plan's, the run raises
`SnapshotPlanInputsChangedError` before anything is collected. A source that is itself a
capture point is captured only after that check. The one case that check cannot cover is a
change that happens after it ran: a capture that finds the fingerprint moved before it
publishes raises the same error rather than keeping its artifact and continuing, which would
read a seed signed for the old inputs beside a branch recomputed from the new ones — the mix
the check exists to prevent. The unfinished staging is discarded; whatever published before
the change stays published, under the identities it was computed for, and nothing after it is
published.

Every capture point is written by `write_parts` (`fast_checkpoint=True`, in chunks of the
process streaming chunk size, `current_streaming_chunk_size()`) into a staging directory
under the plan's token, and its capture record (`shared_snapshot_captures` evidence) carries
the write's `write_strategy`, `write_parts`, `write_chunk_rows` (the rows-per-part bound the
capture's write applied, null for a native write, a cross join, and a prewritten scored capture),
and `write_staged_inputs` (a batch Model Score's own scored parts are `prewritten`): all columns
for an all-column demand, otherwise the negotiated columns present in the schema,
carrier-preserving. Each part's xxh64 digest is
computed while the part is written (a `HashingWriter` around the sink, and around
`write_parquet` for an in-memory part), returned as `ChunkedWrite.digests`, and handed to the
capture's artifact before publication; a prewritten scored capture's digests, one per part,
come from its `ScoreOutputDestination`; an explicit node-data build hands over its write's
digests the same way. A captured Model Score is built inside `model_score_whole_output`, so it
scores every row through the batched scorer, a batch at a time, even under a display walk's
row limit. A batch Model Score
(any scenario but `live`) whose output is exactly its scored parts — no post-processing
`code`, `selected_columns`, or `column_renames` — is not sunk at all: its capture is staged
before the node is built, the node is built inside `model_score_output_destination` with the
artifact's directory, and the scorer's parts are published as the generation, holding the
columns the scorer wrote. A Model Score with its own post-processing is sunk like any other
capture, from a parquet scan of its scored parts, so its write is sliced. A negotiated column the
node does not produce is logged (`snapshot_capture_column_unavailable`) and dropped; a
missing column the run itself reads raises `ContractMismatchError`. After the write and
a second runtime-input check, the capture is published as an automatic generation whose `dependencies` are the closure the plan
recorded for the node: every seed and published capture read upstream along effective
edges, each with its own recorded dependencies, and for a capture that kept its own data,
only what it was built from. Execution continues from the publication's frame, so a run stopped later (by the pipeline time limit, a failure or a cancellation) keeps every capture it had published and discards only an unfinished capture's staging. A superseded
publication or a changed input continues from the
run's own staged artifact, which the plan owns and removes when it closes; any other store
error propagates after the staged artifact is removed. The consumed nodes are preserved
outputs. A capture's storage never interpolates a node id: the store keys it by the
identity digest of its slot, so traversal syntax, platform-reserved names, overlong ids,
and case-distinct ids all get their own opaque generation directory.

A Data Output run executes under a seed plan (`executor.data_output_seed_plan_request`: the
batch source, the Data Output node consumed — a pass-through, so its producer is seeded or
captured with the node's `selected_columns` — `LAZY_SINK`). `POST /api/pipeline/write-output`'s
parent prepares inputs and opens the plan under its admitted context, bounded by the sink
timeout (`open_seed_plan(..., deadline=)`), and hands it to the sink worker, which adopts it
(`prepare_data_output(..., seed_plan=)`) and so stages its captures under the parent's token;
the parent closes the plan after the worker exits, which removes whatever a killed worker left
staged. The worker receives what preparation left of the sink timeout, a preparation failure
after the deadline is the sink's timeout (504), and the request's cancellation reaches parent
preparation through the cancellation gate (`WorkerCancellationGate.on_request` cancels the
parent context), so a cancelled preparation starts no worker — and the gate is checked again
once the plan is open, so neither does a preparation that completed after the request went
away. The worker's response metrics
carry the parent's input preparation ahead of its own evidence
(`ExecutionContext.metrics_with_worker_evidence`). An in-process write (`write_data_output`)
prepares inputs and opens its own plan. Either way the plan is held until the output is
written, under the process streaming chunk size; no checkpoint directory is written.

`executor.write_data_output()` then writes the terminal lazy frame. A sink-capable `dataOutput`
format uses a bounded Polars sink. Writer-only formats and
database outputs use `write_polars_output()`, whose `streaming_collect()` evaluates
with Polars' streaming engine but returns a fully materialised `DataFrame` before the
eager writer/database API is called; it never performs a second broad `.collect()`.
A Polars error raised by the write is data-dependent (a strict cast meeting a bad value):
it surfaces only when the write collects the plan, after every node was built, so no node
was running. `prepare_data_output` raises it as a `DataOutputRowsError` (an
`ExecutionError`) naming the Data Output ("Writing Data Output 'X' failed while computing its
rows: ..." with the Polars error's message as a node records it, `node_failure_message`),
marked as that node's failure (`mark_failing_node`), with the Polars error as its cause.

Every Data Output destination is resolved through the current I/O registry and contained
inside the selected project root. When the root is not passed explicitly, it is inferred
from the graph source using the same canonical project-root resolver as runtime inputs.
There is no uncontained direct-executor output mode or separate sink-path façade.

**Admission (`_execution_admission.create_admitted_execution_context`).**
Admission first reads the [pipeline settings](#pipeline-settings) of the execution's
project (`current_project().root`), so an invalid settings file refuses the run
with `PipelineSettingsError` before anything is sampled or reserved.
`execution_budget_for_profile()` then resolves an `ExecutionBudget` for the run's profile.
`PREVIEW_EAGER` — every preview, trace, Output dry run and other interactive eager
execution, whether or not it captures node output — has one budget: the settings'
`preview_memory_gb` when set (`budget_policy="pipeline_settings"`,
`config_key="preview_memory_gb"`), else the profile's adaptive or fixed default below. No
environment variable sizes a preview budget. Every other profile checks profile-specific
then global environment overrides first (`budget_policy="explicit_env"`). Otherwise — for
profiles in `_ADAPTIVE_LOCAL_PROFILES` under the default `local_adaptive` memory
policy — admission computes `usable = available_ram_bytes() - os_reserve` then
`limit = usable * basis_points / 10_000`, clamped to the profile's floor/ceiling and to
`usable` (`budget_policy="adaptive_local"`); otherwise it takes the fixed per-profile default
(`_DEFAULT_MEMORY_LIMIT_BYTES`). `PREVIEW_EAGER` is adaptive at 7,000 basis points with a
4 GiB floor and no ceiling, and its fixed default is 4 GiB: the budget a preview that
captures a join needs, so no preview is admitted with less. `os_reserve` is the settings'
`kept_free_gb` exactly when set, else `min(2 GiB, available/2)`; no environment variable
sets it. Both `fixed` and `strict_server` select the fixed
defaults; an unknown `HAUTE_EXECUTION_MEMORY_POLICY` value raises `RuntimeError`. A
profile in `_IN_FLIGHT_PROFILE_SET` reserves its budget whole against
`available - os_reserve` below, so under a fixed policy its default is clamped to that
usable memory from one availability sample, which the budget keeps
(`available_ram_bytes`, `os_reserve_bytes`) for the reservation to check against
(`_fixed_default_memory_limit`): a container of 2 GiB gives `DEPLOY_BATCH` what it can
rather than refusing a 4 GiB reservation that could never fit with nothing else running.
An environment override is never clamped; one larger than the usable memory is refused
as `in_flight_memory_budget_exceeded` with nothing reserved. `memory_limit_setting(profile)`
names the setting that sizes a profile's budget (the variable in force, else the
profile's own variable in MiB), as `process_rss_limit_setting` names the cap's.
Admission then samples current RSS; refuses
(`ExecutionAdmissionError`) if the sampler is unavailable or RSS already exceeds any
configured process-RSS cap. For profiles in `_IN_FLIGHT_PROFILE_SET` (the "heavy"
batch-shaped profiles), `_reserve_in_flight_budget()` adds this run's
`memory_limit_bytes` to a process-global running total under `_IN_FLIGHT_LOCK` and
refuses if the total would exceed `available - os_reserve`; the returned
`admission_release` callable (also wired to `weakref.finalize` on the context) removes
the reservation exactly once and notifies `_IN_FLIGHT_RELEASED`. Each reservation
(`_InFlightReservation`: profile, bytes, operation, `job_id`) records the job its admission
was given, `None` for request-scoped work, so the test suite can tell a job that records its
outcome while it still holds memory (background-jobs, "An outcome follows its release"). A caller may name
short-lived holders in `wait_out_holders` (`"profile:operation"`): while every holder
blocking its reservation is one of them, admission waits on `_IN_FLIGHT_RELEASED` up to
`wait_seconds`, re-checking its cancellation token at least every
`_IN_FLIGHT_WAIT_SLICE_SECONDS`; any other holder refuses at once. Waiting and
reserving are separate steps, so a refusal while only waitable holders remain returns
to waiting until the same deadline. Training, dispersion
and GLM-schema admissions wait out `training_prep:training_evaluation_preview`, because
the server finishes an estimate preview the browser has already superseded.
Bounded work that can estimate its own peak passes a `WorkEstimate(estimated_bytes, subject,
remedy)`: admission refuses it when the estimate exceeds the allowance (the budget, capped by
any process-RSS cap, less the sampled RSS), with a reason naming the subject, the estimate, the
allowance and the remedy, and reserves the estimate rather than the whole `memory_limit_bytes`
in flight, so several small bounded operations fit side by side; the context's RSS limit is the
budget's as before. The optimiser's choice queries and in-process frontier point applies
(OPT-V09B) use it.

**Growth grants (`_execution_admission.admit_growth_grant`).** The optimiser's solver session
(OPT-W01, profile `OPTIMISER_SOLVE`) admits each command with a grant instead of a whole budget,
so a command gets as much of the machine as is free when it starts. The grant waits out its
`wait_out_holders` first and only then, under `_IN_FLIGHT_LOCK`, samples a fresh
`available_ram_bytes()`, computes `usable_now = available - os_reserve` (the reserve resolved
as above) and
grants `G = min(profile_limit(usable_now), usable_now - Σ other reservations, process-RSS
headroom when an absolute process-RSS limit is configured)`, where `profile_limit` is the
adaptive, fixed or env-resolved limit recomputed from `usable_now`. Any positive `G` is reserved
exactly and becomes the context's `headroom_bytes` (and its RSS limit is `rss_at_admission +
G`); there is no minimum grant — execution decides whether it suffices. Competing reservations
shrink the grant rather than refuse it. `G <= 0` refuses with the binding cause:
`process_rss_limit_exceeded` when the process-RSS term binds, `in_flight_memory_budget_exceeded`
when other reservations take all of `usable_now`, otherwise `no_memory_available` ("the machine
has no free memory beyond the OS reserve"). `OPTIMISER_SOLVE` is an adaptive, in-flight profile:
10,000 basis points, floor 4 GiB, no ceiling, fixed default 4 GiB, env
`HAUTE_OPTIMISER_SOLVE_MEMORY_LIMIT_*` and `HAUTE_OPTIMISER_SOLVE_PROCESS_RSS_LIMIT_*`.
`preview_growth_grant_bytes(profile, operation=...)` resolves the same terms from the same kind
of sample (`_growth_grant_terms`, one code path) and returns `max(G, 0)` without reserving
anything: what a grant started now would get. The optimiser's input estimate reports it beside
its solve-memory forecast (OPT-W02).
`ExecutionAdmissionError` carries `estimated_bytes` when a `WorkEstimate` (or the optimiser's
thread-mode solve-memory gate) refused, and the shared user message names the estimate and the
allowance.

**Chunk-local classification (`chunking.py`).** The module holds only the classifiers.
`classify_chunk_local_polars_code(code, frame_names=..., selector_aliases=...)` walks a
node's user Polars code and admits it only when every construct is a registered row-local,
chunk-proven operation on a frame-derived receiver, returning a `ChunkLocalDecision`.
Lazy execution's write recipe (`_execute_lazy.py`) asks it whether a single-input Polars
node may be written `input_sliced` (its function applied to each row slice of its input);
an ineligible decision is logged (`write_recipe_refused`) and the node is written natively.
Trace correlation asks it whether a code edge is row-aligned. It reads nothing but the code,
the frame names and the selector aliases, the registry being fixed at import, so its decision
is memoised per process by them (`_chunk_local_decision`). `classify_row_local_expression`
runs the same walk in row-semantics mode for the expression parser's single-row values. No
caller plans, sizes, or runs chunks: there is no chunk planner, runner, capability registry,
or chunked map-reduce profile.

**Windows CPU performance policy.** Haute requests HighQoS for its CLI process,
server lifespan, and every isolated, protocol, warm interactive, and parallel JSON
inference/shredding worker before work begins. JSON process pools install the
same helper as their process initializer. The shared `configure_process_high_qos()` helper in
`_cpu_performance.py` operates on the current process only. Windows startup reads
`ProcessPowerThrottling`, sets the `PROCESS_POWER_THROTTLING_EXECUTION_SPEED`
control bit and clears its state bit, preserving all unrelated control/state
bits. It verifies the resulting policy before reporting `high`; an already
HighQoS process requires no write. This prevents automatic background-window
power policies from slowing previews, caching, Explore, optimisation, training,
and other Haute work. The policy lasts for that Haute process; it does not change
the parent application's policy, scheduling priority, CPU affinity, machine power
plan, or registry. Importing the Python package does not change host policy.

Linux/macOS (including Databricks Apps) return `not_applicable` without loading
Windows APIs. HighQoS is a performance enhancement, not an execution prerequisite:
an unavailable API, rejected native call, or unsuccessful read-back returns
`unavailable` with a structured warning containing the operation/reason and native
error code when available. Work continues under the host policy, with no elevation
attempt or claim that HighQoS succeeded. Unexpected programming errors propagate.
Successful configuration is logged with the process ID. HighQoS requests CPU
performance; it cannot guarantee throughput or override host resource/thermal
limits. Each spawned process configures itself; inheritance is not relied upon.
The cross-platform CI smoke job includes CPU-policy unit/startup coverage and
Windows-only native spawn tests, which first reset the child's execution-speed
policy to automatic and verify HighQoS from within the actual worker workload.

**Polars process settings (`_polars_environment.py`).** `polars_process_environment(spill_root)`
turns Polars' out-of-core spilling off with `POLARS_OOC_MEMORY_BUDGET_FRACTION` set to
1,000,000 and `POLARS_OOC_MEMORY_BUDGET_MB` alongside (the threshold is the smaller of the
MB value and the fraction times total memory, so the MB value alone does not turn it off,
and an MB value of 0 spills everything); sets `POLARS_OOC_DISK_BUDGET_MB` to 1,024, so
anything that does spill aborts its query rather than filling the disk; points
`POLARS_OOC_SPILL_DIR` at `polars_spill_root(project)`, the project's
`.haute_cache/polars-spill`, where Polars makes one folder per process id; and sets
`POLARS_UNKNOWN_EXTENSION_TYPE_BEHAVIOR=load_as_storage`. `apply_polars_process_environment`
writes them into `os.environ` before Polars is imported, which the extension behaviour
needs because Polars reads it only at import; applied after, it goes through
`pl.Config.load`, which reloads the spilling settings only. `haute.cli` imports
`cli/_polars_startup.py` first, which applies them for the working directory's project and
reaps that spill root, so the editor server, every command and every worker they spawn run
under them, and `haute serve` logs them. The scoring container's Dockerfile sets the same
variables for `/app`. A process Haute does not own keeps its own settings.

**Streaming chunk size (`_polars_utils.py`).** `current_streaming_chunk_size()` reads
Polars' process value from the variable `pl.Config.set_streaming_chunk_size` writes,
`POLARS_IDEAL_MORSEL_SIZE` on Polars 2 (named once, as `STREAMING_CHUNK_SIZE_ENV`, and
pinned by a test that sets it through Polars' own setter), falling back to
`DEFAULT_STREAMING_CHUNK_SIZE` (500,000). The server process sets that value from the
pipeline settings' `chunk_rows` (see Pipeline settings below); a value already in the
environment is not a setting and is replaced. `set_streaming_chunk_size(n)` validates `n`
(an integer from 1 to 10,000,000; a bool is refused) and sets it with
`pl.Config.set_streaming_chunk_size`, which writes the environment variable a spawned
child inherits. `streaming_chunk_size_cap(rows)` lowers the value Polars sees while its
block runs: under a module lock it records the cap, applies the smallest active cap
below the setting, and on exit applies the next smallest or the setting again (unset
stays unset). `current_streaming_chunk_size()` keeps reporting the setting while a cap
is active, and `set_streaming_chunk_size` during a cap changes the setting the cap
returns to. Its one caller is the batch Model Score input sink (the mlflow-model-registry
low-level spec); the configuration is process-wide, so a query another thread starts
meanwhile runs with the smaller chunk, which changes its memory and speed, never its
result. `start_process_with_environment` holds the chunk-size lock while a child spawns
(`streaming_chunk_size_for_spawn`), so no cap starts or ends mid-spawn, and never touches
this process's `POLARS_IDEAL_MORSEL_SIZE`, so a sink already running under a cap keeps
it. Under an active cap the child inherits the capped variable but is also handed the
setting as `HAUTE_SPAWN_STREAMING_CHUNK_SIZE`, which the isolated-worker and worker-protocol
entry points apply first (`apply_spawned_streaming_chunk_size`); warm interactive and
dedicated workers already apply the server's setting with every task. The server lifespan
applies the settings' chunk rows (500,000 when unset) once, before the interactive worker
pool starts. `InteractiveWorkerPool.run` captures the current value with each task, and the
warm worker applies it before running that task. `bounded_sink` and
`bounded_hashed_sink` take no chunk size: native sinks run under the process value, and
a chunked write slices at it unless its caller names `chunk_rows`. No production code
saves, scopes or restores Polars configuration around an execution; the input-sink cap
scopes one sink.

**Worker isolation (`run_isolated_worker`).** Starts a `spawn`-context child process
running `_isolated_worker_entrypoint`. Before user work begins, Linux prefers a
delegated cgroup-v2 child with a finite `memory.max` and otherwise applies
`RLIMIT_AS`. The worker's own v2 cgroup is found as the headroom probe finds it
(`_host_memory.own_unified_cgroup`: `/proc/self/cgroup` mapped through the cgroup2 mount
`/proc/self/mountinfo` names, so cgroup2 at a hybrid host's `/sys/fs/cgroup/unified`
counts) and must resolve inside that mount; a cgroup that cannot be found leaves the
cgroup backend unavailable rather than guessed at `/sys/fs/cgroup`; Windows assigns the child to a Job Object with a finite aggregate
job-memory commit limit, so descendants cannot each consume the complete admitted
budget. Limits are growth budgets: the native baseline is measured before the
hard ceiling is installed. Whether `RLIMIT_AS` exists is answered in one place,
`_resource_api()`: it is `None` where `resource` lacks the API and on macOS, whose kernel
accepts the limit but does not enforce it, and the caps-support check and the fallback
both ask it rather than the platform. The `RLIMIT_AS` fallback first runs
`start_polars_thread_pools()` once per process — one small query on each Polars engine,
so every pool thread and its allocator arena exist — and only then reads the address-space
baseline; its ceiling is that baseline plus the growth budget plus the lease's
`address_space_allowance_bytes` (zero except for the training and dispersion fits' protocol
workers, which pass `model_thread_address_space_allowance()`: 2.5 GiB plus 192 MiB per
`os.cpu_count()` CPU, for the model library's pools, arenas and runtime state). The
allowance applies to `RLIMIT_AS` only; a cgroup or Job Object counts charged or
committed memory, not reservations. The same two workers pass
`preload_modules=(algorithm_descriptor(algorithm).engine_module,)`, and
`_protocol_entrypoint` imports each named module before `NativeMemoryLease.apply()`, so the
library's mapped code and static data sit in the measured baseline on every backend. A
module that fails to import there ends the worker before any cap exists or the job's function
runs, with a curated remote failure (`_preload_failure_payload`): terminal reason `error`, the
exception's type, and the message "Haute could not load <module> (<type>). The full error is
recorded in the job's error details.", also marked as the payload's `user_message` so the
supervisor shows it as the job's message. The module name is Haute's own; the library's text,
which can carry internal paths, stays in the payload's `error` field and its traceback, as
`_training_failure_answer` keeps it out of a fit's failure. The allowance's figures were measured through a spawned child that loads the engine,
starts the Polars pools, then fits 10,000 rows with the engine's default thread count, on
Fly machines with 4 and 16 CPUs and with 32 and 64 online CPUs presented to the kernel's
count. CatBoost's reservation above that baseline was 2.1, 2.2, 2.8, 3.7, 4.9, 6.0 and
8.3 GiB at 1, 2, 4, 8, 16, 32 and 64 CPUs (1, 2 and 8 on WSL with the online count
narrowed); LightGBM's and XGBoost's 1.7 GiB at 4 CPUs and at most 6.3 GiB at 64,
RustyStats' under 1.2 GiB, and interpret's 1.9 GiB at 4. Those uncapped peaks are an upper
bound: under a cap the allocator falls back to an existing arena when it cannot map a new one,
so a capped fit needs less. Haute's own CatBoost training of the same data on a 4-CPU host,
under a 650 MiB budget, failed with the old 768 MiB (`pthread_create has failed`) and trained
from 1,536 MiB. The formula clears every uncapped peak by at least 350 MiB; it is generous on
large hosts, where the slope falls to about 72 MiB per CPU (a thread's stack and allocator
arena), and that excess only loosens an address-space cap the parent RSS watchdog backs.

**Bounded malloc arenas.** glibc gives a thread that allocates its own malloc arena, a
64 MiB address-space reservation, up to eight per CPU, and keeps every one for the life of
the process; `RLIMIT_AS` counts each in full. On Polars 2.0 the IO runtime's blocking pool
starts threads on demand, after the cap: on a 22-CPU Linux host (24 November 2026) a warm
worker held 5.1 GB of address space, and a streaming scan of eight Parquet files started 83
threads that reserved 5.6 GB more, which a later scan repeated once they had idled out.
`start_process_with_environment` therefore gives every Linux child
`MALLOC_ARENA_MAX=2` (`spawned_malloc_arena_environment`), unless the server already runs
under an operator's own value, which the child keeps. With two arenas the same worker held
0.6 GB and the scan added 0.4 GB (thread stacks). Two cost no measurable time: canonical
400,000-row CatBoost, XGBoost and EBM jobs ran within 4% of their default-arena times and
peaks. They also shrink what a fit reserves: at 22 CPUs CatBoost's reservation above its
baseline fell from 14.4 GB to 5.1 GB and XGBoost's from 9.4 GB to 2.9 GB, both inside the
6.6 GiB `model_thread_address_space_allowance()` gives that host, which is left as measured
above. Polars' `polars-ooc-cleaner` thread starts when Polars is imported, so it is in every
baseline whatever the spilling settings.
`tests/test_training_worker_protocol.py::test_real_spawn_catboost_training_runs_under_the_rlimit_fallback`
runs a four-thread CatBoost job under a 650 MiB `RLIMIT_AS` base on Linux. It completes with
the model-library allowance, and with no allowance at all under the child's two arenas. It
fails with no allowance when an operator's `MALLOC_ARENA_MAX=64` is kept, which shows the cap
binds and that the arena limit is what holds the job within it.

Known gaps, left for follow-ups: an allowance that is still too small does not fail
cleanly. CatBoost, under a cap it cannot fit, stalls until the worker's timeout rather than
raising, so an undersized figure costs the whole training timeout. A pre-flight probe or a
progress watchdog would bound that. The optimiser session's protocol worker
(`_optimiser_session.py`) and interactive preview scoring run model libraries under the same
fallback without the preload or the allowance. `_protocol_entrypoint` installs its cap through the
same `NativeMemoryLease` as the other entrypoints, with the caller's `require_memory_limit`;
a required cap the host cannot install is its `contract_error`, as it is for a one-shot worker,
and `run_worker_protocol` removes the joined child's private cgroup as `run_isolated_worker` does.
Its teardown records a failure the same way too: a failed join, queue close or feeder join is
a note on the primary error, or the error when there was none, never swallowed. The dedicated
worker, which raises nothing as it ends, logs `dedicated_worker_queue_close_failed`.
Every entrypoint starts its result queue's feeder thread (and the protocol worker its progress
queue's) with `start_worker_queue_feeder()` before installing the cap, so reporting never needs
a new thread under it. When a cap is active, `memory_error_for_thread_start_failure()` turns an
exception that reports a thread could not start (`can't start new thread`, Polars' `could not
spawn threads`) into a `MemoryError`, which every entrypoint, and the training fits' own
failure mapping, reports as the memory-limit outcome. `NativeMemoryLease.apply()` clears its recorded backend
before attempting an installation and `restore()` clears it after releasing the
cap, so `lease.backend` is non-`None` only while a cap installed by the current
request is active; `_isolated_worker_entrypoint` and the warm interactive worker
loop enter `native_memory_backend_scope` with that backend only when `apply()`
returned `True`; the scope also exposes the lease itself, so
`native_headroom_bytes()` answers the cap's ceiling minus its current charge
inside a capped call (`None` elsewhere). Independently, the parent samples child RSS and
terminates it when the configured cap is crossed; this watchdog is secondary
defence and observability, never evidence that a hard kernel cap exists.

**Readiness.** A one-shot (`run_isolated_worker`) or protocol (`run_worker_protocol`)
child imports what it runs, starts its Polars thread pools (`prepare_worker_for_job`,
when a memory limit is configured) and attempts its native cap, then reports ready
(`report_worker_ready`: `("ready", pid)` on its result queue) and waits on a `go` event
before it runs the job. The parent supervises that startup with `await_worker_ready`: the
wait ends at `IsolatedWorkerConfig.startup_timeout_seconds` (default
`WORKER_STARTUP_TIMEOUT_SECONDS`, 120 s), or the job's own earlier deadline, raising
`WorkerStartError` ("did not report ready") or the job's timeout; at the stop
reason; and the child's RSS must stay under `startup_rss_ceiling_bytes` (default
`WORKER_STARTUP_RSS_CEILING_BYTES`, 1 GiB), or it is terminated with
`WorkerMemoryLimitError` noting the startup ceiling. The heaviest supported
import set (Polars with CatBoost, LightGBM, XGBoost and the training worker) held 212 MiB
after 3.8 s on a development host, which the defaults clear by about five and thirty
times. Once the child is ready the parent samples its RSS as the watchdog's baseline
(`_create_worker_rss_watchdog`), so the job's growth allowance is measured from the child
with its imports, as its native cap is, and no allocation of the job is in the baseline;
then it sets `go`. A failure the child reports before it is ready (a required cap it could
not install, a preload it could not import) is its result, and no watchdog is armed; a
child that ends without a word is classified as it would be after the job. Readiness never
disables supervision: when the ready child's RSS cannot be sampled, a required limit
without an address-space cap still fails with `WorkerMemoryLimitUnsupportedError`.
`NativeMemoryLease.baseline_bytes` is never read as RSS: it is address space under
`RLIMIT_AS`, private commit under a Windows Job Object and cgroup usage under a cgroup.
The warm pool and dedicated workers sample a child that is already warm and have no
separate handshake.
`process_memory_caps_supported()` therefore means a native hard cap is available,
not merely that RSS can be sampled. The child calls the target function and
putting `("ok", result)` or `("error", (type, message, traceback))` on a
maxsize-1 queue. The parent polls `process.is_alive()` in `_wait_for_worker()`,
checking `config.stop_reason()` and the timeout deadline each iteration. While the
child remains alive, the parent opportunistically drains and retains the single
result envelope from the maxsize-1 queue; this lets the multiprocessing feeder finish
even when a serialized result exceeds the pipe buffer. The envelope is interpreted
only after the child has stopped, preserving exit/crash classification. A stop or
deadline terminates the process and raises a typed stopped/timeout error. Teardown
(terminating and joining the child, removing its private cgroup and spill directory,
closing the queue) always runs, even when the primary path already failed; a teardown
failure is attached to the primary error via `add_note()` rather than replacing it, and
is the error when there was none. Work the caller owns (staged files, admission) is
released by the caller, not through the worker's configuration.

`HAUTE_WORKER_MEMORY_ENFORCEMENT` has only `best_effort|required`. Unset,
`resolve_worker_memory_enforcement()` resolves `required` where
`process_memory_caps_supported()` and `best_effort` where not (macOS), logging
`worker_memory_supervised_without_cap` once per process for the latter. Configuration is
resolved before spawn from plain admitted-context fields; the child constructs a
fresh context rather than receiving the parent object. The envelope carries the
parent's effective admitted growth headroom (which may be narrower than the profile
default under an absolute process cap) and that optional absolute cap. The child and
parent watchdog both enforce the narrower of those limits against the warm child's
own RSS baseline. `required` rejects a missing positive native growth limit or an
unsupported cap before process creation; an absolute RSS watchdog value alone never
satisfies that contract. A native-cap setup failure is a contract error before user
work begins. `best_effort` is an explicit compatibility override that continues with
any platform-supported cap plus child RSS checkpoints, without claiming hard
enforcement. A failed best-effort programming attempt clears its active-backend evidence;
the request cannot advertise or restore a limit that was never installed, including when
a warm Windows worker retains an otherwise reusable Job Object handle. Native cgroup
directories and Job Object handles are scoped to the
worker and cleaned after exit. Cancellation or
timeout terminates, escalates to kill, joins, and verifies death; a surviving child is
`WorkerTerminationError`, never reported as successful cancellation.

macOS exposes resource-limit symbols but does not provide a dependable hard
per-process memory ceiling for this contract. Required mode therefore rejects it, and
the unset default there is `best_effort`, retaining RSS supervision without claiming
native enforcement. The test suite pins `required` (`tests/conftest.py`) so a test
means the same on every host; a test of supervision sets `best_effort`, and a test of
the host-dependent default removes the variable.

The active native lease exposes only its bounded backend kind within the worker's
execution context. Code that may create descendants can do so only under an aggregate
`cgroup` or Windows Job Object lease. `RLIMIT_AS`, an unavailable best-effort lease,
and an ordinary in-process execution context are not descendant-wide evidence; those
paths must retain a single-process bounded algorithm instead of multiplying the
admitted budget across a process pool.

The native lease covers result construction, synchronous pickle serialization, and
transport-buffer publication—not merely the user callable. A one-shot child closes and joins
its result-queue feeder before it exits and never widens its finite lease first; OS teardown and
the joined parent's exact native-resource cleanup end that lease. A warm child sends one
serialized result while the lease remains active, waits for `("ack", job_id)`, restores the
lease, and returns a matching release acknowledgement. The parent validates both envelopes
before returning or reusing the slot. Any missing, stale, malformed, or failed release kills and
replaces that exact worker, so queue buffering cannot become an unaccounted post-request memory
spike.

**Warm interactive worker pool.** `InteractiveWorkerPool` owns a fixed number of
long-lived `spawn` workers (default two, configured by
`HAUTE_INTERACTIVE_WORKER_COUNT`). Each slot has a single request in flight and a
bounded result queue. Each slot index has one scheduling lock, created with the pool and
kept across worker generations: `run` takes its index's lock (counting itself as pending
while it waits, under the pool's state lock) and then submits to the index's current
slot, so a request that waited through a replacement submits to the replacement, which is
installed while the job that ended the old worker still holds the lock. A request's
`timeout_seconds` sets one deadline for its wait for the lock and its job alike: a wait
still held at the deadline raises `WorkerTimeoutError`, and the wait also ends
at the request's stop reason or the pool's shutdown, so a caller with no stop reason (the
optimiser estimate) never waits unbounded. A worker is replaced only when its state is
unknown or its memory was the failure: a timeout, a stop, a crash, a pre-emption, an RSS
breach, a protocol, acknowledgement or release failure, or a remote error whose terminal
reason is `memory_limited`. An ordinary remote error (a bad expression) is the job's: the
worker answered it and was acknowledged and released, so it stays warm for the next
request. A replacement that fails to start leaves the closed slot in place and its error
as a note on the error the request ends with; the next request on the index starts the
slot again under its lock (`_current_slot`), so one failed start costs one request, not
the slot for the server's life. A worker that stopped while idle (ended outside Haute, or
by the system when memory ran short) is found by `_current_slot` before any request is
sent to it: the slot is closed and replaced under its lock, and the request that found it
raises `WorkerRestartedError` (503 `worker_restarted`: the background process had
stopped while idle and was started again, try again), so the next request runs on the
new worker; when the replacement fails to start, the request ends with that start's own
failure (503 `worker_unavailable`, noting the idle death) and the next request starts the
slot again; `run_preemptible` refuses such a slot as not running and leaves it to the
next interactive request. Closing a slot whose worker is dead never waits on the request
queue's feeder: a request the worker never read is still in that thread, blocked writing
into a pipe whose only reader left is the parent's own end, so `_close_slot` cancels the
join (`cancel_join_thread`) and abandons what was not sent. A request, a replacement and
the pool's own close therefore end within their bounds after any worker death, however
large the request. `_start_slot` creates its queues and progress cell inside
the guard that closes what it opened on any failure, an `WorkerHostError`
included. The optimiser estimate route answers a worker that could not start, or a host
that cannot start one, 503 with the reason, and a protocol failure an internal 500.
`run_preemptible` (the assistant's data check) never waits and never starts the pool: it
is refused at once (`WorkerBusyError`) when the pool has not started, the lock
is held or any interactive request is pending for the index, so a pre-empting request's
handoff is reserved; it runs under one absolute deadline that bounds its submission, its
result wait and its release acknowledgement; and while it runs, a pending interactive
request marks it pre-empted, which stops and replaces its worker before the lock is
released (`WorkerPreemptedError`), so the waiting request runs next on the
replacement. A stable, non-user-visible affinity digest maps the same
graph/source lineage to the same slot so `_preview_cache` and trace cache hits survive
between clicks. The server starts the pool after environment/project initialisation
and closes it during lifespan teardown; a lazy start is retained for non-ASGI callers.
Worker readiness is polled at the configured supervisor interval. If a child exits
before publishing its ready envelope, startup fails immediately with its exit code;
it never waits out the full startup deadline for a process that is already dead.
The wire request is `(job_id, module-level callable, pickle-safe args/kwargs,
IsolatedExecutionBudget)`. A worker constructs a fresh local `ExecutionContext` from
that budget (its memory limit and whether the run keeps its frames in memory, `in_memory`)
and returns only the route result/metrics envelope. Parent locks,
cancellation tokens, callbacks, Polars frames, and contexts never cross the process
boundary.

**Step progress.** Each slot has a `ProgressCell`: shared memory guarded by its own
`multiprocessing.Lock`, created with the slot and replaced with it, passed to the
worker at start. While a job runs, `bind_job_progress` makes
`current_job_progress_reporter()` write whole `{job, seq, done, total, label}` updates
to it under the lock; the preview worker target installs that reporter as its
context's `step_progress`. `run(..., on_progress=...)` reads the cell on each poll with
`acquire(block=False)`, skips the poll when the lock is held, and accepts an update only
for the running job id with a newer sequence, so a warm worker's previous job is never
read as this one's and a worker that dies holding the lock never stalls supervision,
timeouts, crash handling or Stop. Progress never enters the result, acknowledgement
or release envelopes. The display walk counts its heavy steps once the plan is fixed
(`_Walk._start_step_progress`): the planned captures in its run order that are not
seeds, plus the nodes its policy collects (a Quote Input bundle's collection counts
once). It reports `done=0` with that total, then each step's start ("Caching X",
"Computing X") and completion. A failed capture or skipped collection simply never
completes, so progress stops short and the response carries the error; a walk without
a reporter reports nothing.

### Global constants

The graph walker's build step (`src/haute/_graph_walker.py`) and the chain builder in
`src/haute/execution.py` hand every node builder
`src/haute/_global_constants.py::node_code_globals` of the cached preamble namespace: a new
mapping that adds the run's global-constants table, resolved for the run's routing source and
never for a per-node builder override. Previews, Explore, training, the optimiser, Data Output
writes, the assistant's checks and deployed scoring all build node functions through these two,
so each reads the constants of the source it routes on: the request's source, the batch source
(`executor.batch_source`, below) for the optimiser and a Data Output write, and `live` for
deployed scoring. `_exec_user_code` then binds each code's own view.
[Pipeline-config](../pipeline-config/low-level.md) owns the table, its views and their errors.

### Batch source

A Data Output write and every optimiser execution (solve, auto-range, estimate) never run on
`live`, because model scoring then takes the disk-batched path. `executor.batch_source(graph,
source)` is the one place that chooses what they run on, and their requests all carry the
toolbar's active `source` as preview and trace do. A source that is not `live` is taken as it
is. Under `live` the run takes the one non-live source the graph's Source Switch maps name, in
one switch or across several, or `"batch"` when they name none. When they name more than one,
there is no such source: `BatchSourceAmbiguousError` (a `ConfigError`, public code
`batch_source_ambiguous`, field `sources`, HTTP 422) is raised before any node runs, naming
the sources and saying to choose one in the toolbar. The settings check accepts any source
names; no rule asks switches to agree. A solve records the source it ran on as its
`input_provenance.data_source`, and the estimate's `total_rows` reads the same source as its
counts. An auto-range resolves its source when it starts and records it as the job's
`data_source`: a start reuses a running auto-range on the node only for the same source, and
one for another source is the node's setup conflict (409). The editor's auto-range run
carries the source it started on and is retired when the toolbar's source changes, so ranges
found on one source are never written while another is active.

### Pipeline settings

`src/haute/_pipeline_settings.py` owns the pipeline settings: one JSON object in
`<project root>/.haute/pipeline-settings.json` holding what the Pipeline settings pane
shows. `.haute/` is the per-clone directory the git guards keep untracked, so the settings
belong to this clone on this machine and survive a server restart; nothing else stores them.
The file may be edited by hand, and the pane writes the same file. Every key is optional, and
an absent key or `null` means automatic:

| Key | Value | Automatic | Governs |
|---|---|---|---|
| `chunk_rows` | integer, 1 to 10,000,000 | 500,000 | the Polars streaming chunk size |
| `caching` | boolean | `true` | whether previews and runs read and write node-output snapshots ([caching](../caching/high-level.md)) |
| `cache_size_gb` | number > 0 | 20, or a tenth of the free disk under the project's `.haute_cache` when that is smaller | the automatic captures' byte budget ([IO layer](../io-layer/low-level.md)) |
| `preview_memory_gb` | number > 0 | the `PREVIEW_EAGER` adaptive limit (above) | every `PREVIEW_EAGER` admission |
| `kept_free_gb` | number >= 0 | 2, or half the available memory when that is smaller | the OS reserve under every adaptive budget and in-flight limit |
| `in_memory` | boolean | on in a workbench project (`[workbench] enabled` in `haute.toml`), off in any other | whether a preview (`PREVIEW_EAGER`) keeps in memory a frame it would otherwise stage on disk (Batch collection, above); a request of one quote always does, whatever this says |
| `pipeline_time_limit_minutes` | number > 0, at most 10,080 | 30 | previews, traces, preview input resolution, Output dry runs, Data Output runs, input imports and automatic input preparation, node cache builds, Explore profiles, and the optimiser input estimate |
| `modelling_time_limit_minutes` | number > 0, at most 10,080 | 60 | a training job whose node config sets no `timeout` |
| `optimisation_time_limit_minutes` | number > 0, at most 10,080 | no limit | an optimiser solve whose config sets no `timeout`, and a frontier auto-range whose config sets no `auto_range_timeout` |

A GB here is 1024³ bytes. A number is a JSON integer or finite float, never a bool; a time
limit is converted to seconds and a size to whole bytes where it is used. No environment
variable sets or overrides any of these keys; the variables that used to
(`HAUTE_PREVIEW_MEMORY_LIMIT_*`, `HAUTE_EXECUTION_OS_RESERVE_*`,
`HAUTE_AUTOMATIC_CAPTURE_MAX_BYTES`, `HAUTE_PREVIEW_TIMEOUT`, `HAUTE_TRACE_TIMEOUT`,
`HAUTE_SINK_TIMEOUT`, `HAUTE_BUILD_TIMEOUT`, `HAUTE_INPUT_PREPARATION_TIMEOUT_SECONDS`,
`HAUTE_NODE_SNAPSHOT_TIMEOUT`, `HAUTE_NODE_DATA_PROFILE_TIMEOUT`,
`HAUTE_OUTPUT_DRY_RUN_TIMEOUT`, `HAUTE_OPTIMISER_ESTIMATE_TIMEOUT`, `HAUTE_TRAIN_TIMEOUT`,
`HAUTE_SOLVER_TIMEOUT`, `HAUTE_AUTO_RANGE_TIMEOUT`) are gone and nothing reads them.

**Which runs keep their frames in memory.** Staging a frame on disk bounds memory that a
quote and its rating tables never need bounding, and costs such a run most of its time (while a
Rating Step still reported its misses through a Python scan, a preview of one quote through ten
of its tables staged 84 times, 469 ms of 875; the underwriter app's price 0.7 s, half of it
staging). Two kinds of run therefore keep in
memory a frame they would otherwise stage (`_keeps_frames_in_memory`):

- **A request of one quote, always.** Its admission says so (`one_quote`):
  `admit_deploy_execution` given exactly one row and no profile. A test quote, the
  underwriter app's price, a deployed pipeline's `/quote` and a served model's one-row
  request price the same way wherever they run, and a release needs to carry no setting
  (the settings file is this clone's alone, and two clones building one commit build one
  release). No setting turns it off. The profile a quote runs under, `DEPLOY_LIVE`, does
  not say it: the build's lookup check (`check_lookups`) names that profile and reads a
  whole lookup side, so it stages, as does a caller that names any profile, and an empty
  frame.
- **A preview (`PREVIEW_EAGER`), while `in_memory` is on.** A preview may read large data,
  so the clone says whether its previews are small enough. Where its file does not say, a
  workbench project's previews do (`automatic_in_memory`: `[workbench] enabled = true` in
  the project's `haute.toml`), since they price quotes, which are small; any other
  project's stage. `preview_in_memory(settings, project_root)` answers the setting or that
  default, and admission asks it of the current project (`project_preview_in_memory`).

Every other profile stages whatever the setting says: a run to an output (`LAZY_SINK`), a
batch (`DEPLOY_BATCH`), training, the optimiser, Explore and a snapshot build. The answer is
decided at admission: `create_admitted_execution_context` records it on the
`ExecutionAdmission` (`in_memory`; a growth grant runs only under profiles that bound
memory, so it never does), `IsolatedExecutionBudget` carries it to a worker, and
`ExecutionContext.in_memory` reads it. A context with no admission bounds its memory. The
memory limit stands either way: a run that keeps too large a frame fails on it as any run
over its limit does.

`read_pipeline_settings(project_root)` returns the frozen `PipelineSettings` (each key's
value, `None` when automatic). Reads are cheap and current: the parsed file is kept per
resolved path with its stat signature (`st_mtime_ns`, `st_size`, `st_ino`), and a read
parses the file again only when that signature changes, so a hand edit, or an atomic
replacement within one timestamp tick, reaches the next read. A
missing file, or a missing `.haute/`, is all automatic. An unreadable file, invalid JSON,
anything but a JSON object, an unknown key, or an invalid value raises
`PipelineSettingsError` (a `ValueError`) whose message names the file
(`.haute/pipeline-settings.json`) and the offending key — never a partial result and never
automatic in its place. Readers propagate it, so a broken file stops admission, previews and
runs with that message until it is fixed, and the server answers it as 409.

`update_pipeline_settings(project_root, changes)` takes a mapping of keys to new values
(`None` restores automatic) and, under one process lock, reads the current file (an invalid
file refuses the update with the same error), applies the changes, validates the whole
result, and replaces the file atomically (`atomic_write_text`), creating `.haute/` when it
is missing. The file lists only the keys that are set, in the table's order, as two-space
indented JSON with a trailing newline (`{}` when none is set). It returns the new settings.

`automatic_pipeline_settings(project_root)` computes each key's automatic figure now, the way
its consumer does: `chunk_rows` 500,000; `caching` true; `cache_size_gb` from the free
disk under `.haute_cache/inputs` (the project root when that does not exist yet); `kept_free_gb`
`min(2 GiB, available/2)`; `in_memory` whether the project's workbench is enabled (`automatic_in_memory`); `preview_memory_gb` the `PREVIEW_EAGER` limit admission would
compute now under the current memory policy, against the effective reserve (the
`kept_free_gb` override when set); the three time limits 30, 60 and none. An unobservable
available memory propagates as admission's own error does.

The server process follows the file's `chunk_rows`. The lifespan applies them before any
worker spawns; `PATCH /api/pipeline-settings` applies them after writing; and every read of
the server's own project settings that parses a changed file applies its chunk rows when
they differ from the process value, so a hand edit reaches the next admission, which reads
the settings first. Only the server process does this (the lifespan marks it with
`follow_chunk_rows(project_root)`); a worker takes the server's value from its spawn
environment or its task, as above, never from the file. A file that is invalid when the
server starts is logged (`pipeline_settings_invalid_at_startup`) and the server starts with
the default chunk rows, so the pane can show the error; every admission refuses until the
file is fixed, and the first read of the fixed file applies its chunk rows.

### Dedicated workers

`DedicatedWorker` (`src/haute/_dedicated_workers.py`) is one long-lived `spawn` worker pinned
to a single owner — the optimiser's solver session (OPT-W01) — that keeps state between
requests. It reuses the warm pool's error family (`InteractiveWorker*Error`), its failure
evidence (`failure_evidence` builds it in the child, `remote_error_from_evidence` reads it in
the parent, a malformed one being a protocol failure), exit-code memory heuristic,
`ProgressCell` and termination helpers, and differs from a pool slot in five
ways:

- **The cap is re-applied per command and never lifted.** Each `run` request carries the
  command's admitted growth; before calling the command the child calls
  `NativeMemoryLease.apply(growth)` again, which re-measures the backend baseline and replaces
  the ceiling on the same Job Object or private cgroup (or `RLIMIT_AS` soft limit). The child
  never calls `restore()`, so between commands the last ceiling stays installed, and never
  calls `close()`: the process holds its cap until it dies, a Windows job ends with its last
  process, and the parent removes a private cgroup after joining. The result envelope carries
  `{backend, baseline_bytes, ceiling_bytes, oom_events}` for the command (`oom_events` is the
  cgroup's `memory.events.local` `oom` count when the cap was installed). There is no
  acknowledgement/release round trip.
- **Failures are not replaced.** A crash, stop, timeout or protocol failure marks the worker
  dead with a structured `death` (`kind`, `exit_code`, `memory_evidence`) and raises the
  existing error; the owner decides what the death means. `terminate(reason)` bypasses any
  caller-side slot, sets the stop flag, then terminates → kills → joins and removes the
  worker's private cgroups; it is idempotent. `start` registers the worker, then opens its
  queues and shared cells and spawns inside the one guard that terminates it on any failure,
  so a failed allocation closes what was opened and leaves the registry.
- **The child exits when the server does**, as every haute worker does (`_parent_watch`): the
  parent passes its pid and the child's watcher thread follows the parent *process* (Windows
  `OpenProcess(SYNCHRONIZE)` + `WaitForSingleObject`, Linux ≥ 5.3 `pidfd_open` + `poll`,
  otherwise a one-second `getppid()` poll) and `os._exit`s when it is gone; the wait closes the
  process handle or pidfd it opened once the parent has gone. `PR_SET_PDEATHSIG` is
  not used: it follows the spawning thread, and sessions are spawned from short-lived job
  threads. The module
  registry holds every live worker; the server lifespan and `atexit` set shutdown fencing
  (new starts refused) and terminate them.
- **A memory failure ends the worker.** A remote exception the child found a
  `MemoryError` leaves the worker's state suspect, so it is terminated with
  `memory_evidence` `watchdog` for the child's own sampled checkpoint
  (`ExecutionMemoryLimitExceededError`), otherwise `cap_confirmed` when the limiter
  recorded a refusal during the command, or `suspected`.
- **Limit evidence is collected.** On Windows the child associates an I/O completion port with
  its Job Object and a watcher thread counts `JOB_OBJECT_MSG_JOB_MEMORY_LIMIT` notifications
  (`record_job_notification`) into a parent-owned `multiprocessing.Value`; the parent reads it
  with a bounded lock acquire (`read_limit_evidence`), treating an unreadable counter as no
  record. On Linux cgroup hosts the parent reads the dead child's private group's
  `memory.events.local` before removing it. The owner turns these into the optimiser's
  `memory_evidence` levels.
- **A command can be cancelled without ending the worker.** `run(..., cancellation_token=)`
  watches the token while it waits for the result. Once the token is cancelled, the parent
  writes the command's id into the worker's `CommandCancelCell` (shared memory beside the
  `ProgressCell`, created at start) and keeps waiting. It never terminates the worker for it.
  In the child, a command registers a callback with `on_command_cancel(callback)`, a context
  manager whose watcher thread polls the cell every few milliseconds and calls the callback
  once when the cell names the running command. The command decides what cancelling means
  (the optimiser's `apply_point` cancels price-contour's token). A command that registers
  nothing runs to completion, and its value or error returns as usual. Outside a dedicated
  worker's command, `on_command_cancel` raises. The parent's write takes the cell's lock with
  a bounded acquire and retries on its next poll, so a child that holds the lock, or died
  holding it, never keeps the parent from its death and deadline checks. The child drops a
  failed command's exception once the error envelope (text only) is built, so the traceback
  never keeps that command's frames alive into the next command.

`start(start_timeout_seconds, stop_reason)` registers the worker before spawning, waits for
`ready` bounded by the timeout and polling `stop_reason`, and fails with the pool's start,
timeout or stopped errors. `run(fn, *args, growth_bytes, required, allowance_bytes, deadline,
stop_reason, on_progress, cancellation_token)` applies the RSS watchdog as the pool does (baseline + growth), forwards
the `ProgressCell` to `on_progress` each poll, terminates on the stop signal or deadline, and
returns the value or raises; a remote exception with a `to_payload()` carries it as
`public_payload`.

The supervisor starts a request deadline only after its affinity slot is acquired. It
polls the result channel, worker liveness, parent cancellation/supersession, and child
RSS at the configured interval. Timeout, cancellation, supersession, memory excess,
protocol mismatch, or an unresponsive termination kills and joins that exact worker;
the slot is synchronously replaced before another request can acquire it.
If required RSS sampling becomes unavailable while the process still reports alive,
the supervisor gives it one bounded exit-observation interval (at most 50 ms) to
publish its exit status: process teardown can release memory before the exit is
observable. A confirmed exit retains the crash classification and exit-code memory
heuristic; a still-live process fails required memory enforcement. This check never
disables the native memory cap or continues work in an unobservable live worker.
Successful results and structured remote errors carry a matching job id. A stale result
from a previous worker generation is a protocol error, never accepted for a later request.
Pool shutdown signals every in-flight slot; active work is killed and joined at the
next supervisor poll without starting a replacement, so ASGI teardown cannot wait for
the request deadline or leave computation behind. Slot cleanup is idempotent across
the request and teardown paths.
Only the closed public contract-error identities and Haute's two structured memory
errors may contribute an HTTP detail payload; an arbitrary exception that happens to
define `to_payload()` is still an internal 500 and cannot smuggle child data into a
response. Three additional memory outcomes are classified from parent-side evidence
and answered with a parent-authored, data-free 507 detail (never the child payload):
an `WorkerCrashedError` whose exit code looks memory-limited under a
configured growth cap (the same `SIGKILL`/`SIGABRT`/Windows fail-fast/stack-overflow heuristic as one-shot workers,
recorded as `terminal_reason="memory_limited"` on the exception), a remote error
whose exact identity is `builtins.MemoryError`, and a remote
`haute._native_memory_limit.NativeMemoryLimitUnsupportedError`. A remote exception
merely *named* like one of these from another module remains an internal 500.
`HAUTE_INTERACTIVE_EXECUTION_MODE` is the closed set `process|thread`; production
defaults to `process`. `thread` exists as an explicit compatibility/test mode and
retains the documented non-killable timeout semantics—it is never an automatic
fallback after a process failure.

Each `process`-mode worker caps its own Polars thread pool at
`HAUTE_INTERACTIVE_POLARS_THREADS`, defaulting to `min(cores, 8)`. An interactive
preview is latency-bound by fixed per-request costs rather than by join width, while
Polars' streaming join reserves build-side memory per thread — so on a many-core host
the extra threads buy committed memory rather than speed and push the worker into its
native cap. Measured on a 22-core machine, a small preview through three left joins
committed 4.6 GB at 22 threads and 3.3 GB at 8, with no latency change on either the
preview or a join-plus-aggregation over ten million rows. Several interactive workers
also share the host with each other and the server, so a full-core pool in each
oversubscribes regardless. Polars reads `POLARS_MAX_THREADS` only when it is imported,
which happens during the child's module import before its entrypoint runs, so the cap
is placed in the environment the child inherits: `_start_slot` spawns through
`start_process_with_environment()` in `_worker_isolation.py`, which applies the
override to the parent's environment under a module-wide spawn lock and restores every
touched variable before releasing it. The one-shot isolated worker starts through the
same helper with an empty mapping, so no worker of either kind can inherit another's
override. The cap is interactive-only: sink, training and optimiser workers and the
server itself keep full parallelism. Every child the helper starts runs a pool of at
least `MIN_POLARS_THREADS` (2) threads (`haute._polars_environment.spawned_polars_threads`):
a requested or inherited `POLARS_MAX_THREADS` below it is raised to it, and with none the
child is given it only when this process's own pool (`pl.thread_pool_size()`) is smaller,
so it sizes its pool as the parent did otherwise. A streaming sink run in the background
(`collect(background=True)`, as every cancellable sink outside a Python scan is) holds one
pool thread until it ends, and a query that a Python scan in its plan runs (the OUTPUT
node's assembly, a model's scoring) needs another: in a pool of one, which Polars sizes
for a one-CPU container, the sink waits for itself until the worker's timeout. A sink
inside a Python scan holds none (Python scans, above), so two threads are enough at any
depth of nesting. A process Haute does not spawn (the
server, the container's service) keeps the pool Polars gives it: Polars sizes it when it
is imported, before Haute runs. `thread` mode cannot cap at all, because it shares
the server process's already-initialised Polars pool.

### Assistant interaction

`src/haute/assistant/_tools.py::node_schema`, the schema part of the assistant's
`inspect_node` tool, is a cross-component caller of
the public lazy-execution facade. It validates the target against the original
hierarchical graph, flattens submodels for execution, compiles the saved
preamble with the pipeline directory, selects the graph's saved active source,
and calls `execute_lazy_graph` with `target_node_id`, `preserve_node_ids`, and
contract enforcement. It reads only lazy schemas; a dict-shaped multi-frame
result is rendered per port and no frame is collected.

The assistant application service owns the post-save verification tiers (see
[assistant high-level](../assistant/high-level.md)): a plan that affects
executable flow declares `schema`, which reparses and validates the saved graph,
evaluates the closed structural postconditions, and resolves exact lazy-schema
evidence for the affected nodes through this component's lazy facade; only a
mutation with no executable target may declare `structural`. Schema evidence is
not row-level execution or model-quality proof, and a schema failure is never
reported as successful verification. This component does not own assistant
project revisions, plan hashes or save authority, and no assistant tool may
present a structural or schema result as execution evidence.

## Edge cases and invariants

- **Frame sources are uniform from one frame up.** An `apiInput` with ≥1
  emit-eligible table returns `dict[frame_label, Frame]` — there is no bare-frame
  single-table special case, so one frame and eight frames route identically. Every
  `apiInput` edge carries its frame label as `sourceHandle`/`source_port`. Both eager
  and lazy paths route per-edge via `_pick_source_frame(source_output, edge)`, keyed
  on `edge.sourceHandle`; a `None` `sourceHandle` against a dict source raises
  `ValueError` (an invalid edge that names no frame), an unknown
  `sourceHandle` raises `KeyError`, and an empty-dict source (no eligible tables
  configured) raises a `RuntimeError` blaming the source node, not the edge. Column
  caches for these are keyed `(node_id, frame_label)` instead of just `node_id` so
  two consumers of different frames from the same source don't collide on
  contract-check state.
- **Polars lineage is structural, compositional, and fail-closed.** The analyser
  accepts a plain sequence assigning the live frame to `df`, including an identity
  program, with inert imports, docstrings, and scalar literal helpers. It turns each
  supported call into an
  operation with a forward schema transfer and a backward demand transfer. Literal
  `select`/`select_seq`, `with_columns`, `rename`, `filter`, `fill_null`, literal
  `drop`, `drop_nulls`, `with_row_index`, row-only slicing, `sort`, literal `cast`,
  literal `shift`, literal-subset
  `unique`, literal `explode`, literal `unpivot`, closed `group_by(...).agg(...)`, and
  supported literal-key joins can be composed in one chain. Every expression or
  aggregate that Polars executes contributes its input columns even if a later
  select omits its output. A select, an aggregate, or an `unpivot` whose `on` and
  `index` are both literal establishes an exact schema without requiring an upstream
  schema; rename, join, `with_row_index`, and `unpivot` collision decisions use exact
  schemas and otherwise fail closed (`invalid_rename`, `join_schema_ambiguous`,
  `invalid_with_row_index`, `invalid_unpivot`). A strict `drop` demands every dropped
  column because Polars requires them at runtime, and `drop(strict=False)` demands
  none; a `cast` with a literal `{name: dtype}` mapping keeps the schema and demands
  every mapped column (Polars raises `ColumnNotFound` for one that is missing) while a
  whole-frame `cast(<dtype>)` demands nothing extra, and `shift` with a literal period
  keeps the schema and passes demand through unchanged (`dynamic_cast`,
  `dynamic_shift` for any other argument); `drop_nulls` without a subset and `unpivot` without a literal `on` list
  demand the exact upstream schema and fail closed without one
  (`drop_nulls_schema_unknown`, `unpivot_schema_unknown`); `with_row_index` produces
  its index column and demands nothing, and without an exact schema it fails closed
  (`with_row_index_schema_unknown`) because Polars raises on a duplicate index name
  and projecting that column away could otherwise hide the failure. Non-literal
  arguments to any of these operations return the operation's `dynamic_<method>`
  reason. A bare `*` or `^...$` string is selector syntax wherever Polars accepts a
  column name and expands to zero or many columns on the lazy path, so it never
  proves one literal column: every bare-string column read (`select`/`with_columns`
  names, `drop`, `drop_nulls`, `sort`, `unique`, `explode`, `unpivot`, group-by keys
  and aggregate names, `filter` predicates, and horizontal helpers, the `*_horizontal`
  calls and `pl.coalesce`, each named after its first argument) returns the
  operation's dynamic reason for it, exactly as `pl.col('^...$')` already did.
  Expression methods are attributable only when their bare string arguments are
  provably literals. The closed `_LITERAL_STRING_ARGUMENT_METHODS` registry names,
  per `str` or `dt` receiver namespace, the methods Polars parses with
  `str_as_lit=True` or as plain format/configuration strings (for example
  `str.contains`, `str.starts_with`, `str.replace`, `str.strip_chars`,
  `str.to_date`, `dt.truncate`, `dt.offset_by`, `dt.convert_time_zone`); the match
  is receiver-aware, so a same-named method on another namespace does not inherit
  it. A method outside the registry with a direct string argument remains
  unsupported. Configuration keywords are closed in the same way:
  `_LITERAL_STRING_KEYWORDS` names, per method, the keyword arguments whose
  string values are settings rather than column references (`rank(method=)`,
  `fill_null(strategy=)`, `quantile(interpolation=)`), `_LITERAL_HELPER_KEYWORDS`
  does the same for horizontal helpers (`concat_str(separator=, ignore_nulls=)`),
  a horizontal helper's `exprs=` keyword names columns exactly as its positional
  arguments do while any other sequence-valued keyword is refused, and a window
  `over(...)` accepts `order_by=` partition-order columns together with
  literal-boolean `descending=`/`nulls_last=` flags; a non-literal value in any of
  these positions fails closed. `tests/test_column_lineage.py` verifies the
  registry against the
  pinned Polars source, so an upgrade that changes a registered method's string
  semantics fails the suite instead of silently under-demanding. The same audit covers
  `_LITERAL_ARGUMENT_EXPRESSION_METHODS`, the plain-expression `replace` and
  `replace_strict`, whose mapping, list, and default arguments Polars parses as literals,
  and `is_in` given one list, tuple or set display of constants (with a constant
  `nulls_equal`), which Polars makes one literal of values while it reads a bare string
  as a column, or one typed list exactly as the step renderer writes dates and decimals
  (`pl.Series` of text constants, `.str.to_date()` or `.str.to_decimal(scale=<int>)`,
  `.implode()`; `_typed_members`), whose calls both the column and the row-count models
  pass over (`_is_in_value_nodes`): an "is one of" condition of any type in a window or
  filter is read like any other (`_is_in_values`); no other `Series` is.
  A non-literal argument — a name, attribute, subscript, or any other value that could
  evaluate to a Python string, directly or as a member of a list, tuple, or set — counts as
  a direct string argument, because Polars reads a string held in a variable or iterated
  out of a collection as a column exactly as it reads a literal one (`then(label)`,
  `clip(bound)`, `is_in(levels)`, `sort_by({'b'})`), and a helper assignment, a preamble
  constant, or an External File's `obj` can hold one. A mapping argument is always a literal
  (a struct value or a replacement mapping), and Polars dtype references (`pl.Float64`, a
  literal dtype call) and lambdas are never strings, so all three stay admitted; unpacking a
  mapping with `**` passes its items as ordinary arguments (`sort_by(**{'by': 'b'})`), so a
  method call that unpacks one is unsupported. Row-count proofs never use the references, so they keep refusing only literal
  string arguments. Output names must be literal in the same way: an `alias` whose argument
  is not a literal string and every `name` or `struct` namespace method other than a literal
  `name.suffix` leave the expression without a provable name, so its operation is
  unsupported rather than mistaken for a pass-through column. The pinned Polars appends
  `name.suffix` to the output name of the expression it closes (`pl.col('a').alias('x')`
  becomes `x_s`, `pl.lit(1) + pl.col('a')` becomes `literal_s`), so the suffix is readable
  exactly when that output name is. A comparison with a literal scalar on its left
  (`0 < pl.col('a')`) runs as the expression's reflected comparison and keeps the
  expression's name, while reflected arithmetic (`2 * pl.col('a')`) is named `literal`; a
  comparison whose left operand is neither a literal nor a provable expression is unnamed, and
  so is a chained comparison, whose scalar prefix can evaluate to `True` and hand back its last
  comparison (`0 < 1 < pl.col('a')` is named `a`).
  Every name a frame statement uses must resolve to a value the analyser can see: `pl`, an
  input frame or `df`, a preamble `polars.selectors` alias, a lambda's own parameter inside
  its body, an earlier helper assignment whose value uses only literals and such names, or a
  value the node itself binds and declares to the analyser (`value_names`; an External File's
  `obj`). Any other name — a preamble constant or expression, an imported module, a builtin, a
  comprehension variable — could hold a Polars expression that reads columns the walk cannot
  see (`pl.col('premium') * weight` with `weight = pl.col('exposure')` in the preamble), so an
  otherwise supported program is reported `unresolved_name` and keeps its full-width
  boundary. Row-count proofs do not apply this rule.
- **Lineage inputs are incoming edges, not parent node ids.** Each input binding
  carries its complete `ProjectionEdgeKey`, executable `edge_input_name`, and exact
  schema when one is available. Exact API schemas are resolved per source handle;
  exact structural Polars outputs propagate in topological order. This permits two
  ports of one `apiInput` to join one another and permits several joins in one linear
  transform without conflating their demands. Generic contracts that address only a
  parent node id remain usable when that id identifies exactly one incoming edge;
  duplicate-parent ambiguity is an observable boundary.
- **Concrete registered contracts propagate exact single-input schemas.** In the
  same topological forward pass, a non-opaque registered builder contract with one
  exact incoming edge transfers `input columns ∪ produced columns` to the node's
  exact output. This is the schema counterpart of the existing backward contract
  algebra, which treats non-produced output columns as passthrough. It lets a
  terminal identity preview (including `modelling`) turn an unseeded all-column
  request into a concrete demand without claiming that any columns were pruned.
  An `AllExceptColumns(required_columns, excluded_columns)` seed is resolved whenever
  that exact output is available as
  `(exact output - excluded_columns) ∪ required_columns`; the resolved seed is
  unioned with any independent downstream demand and propagated through ordinary
  edge/port algebra, so a schema-relative demand becomes a physical source projection
  rather than a post-load dataframe drop. Without an exact output schema the seed
  remains schema-dependent and conservative; the planner must not guess that
  `required_columns` alone is the complete input. CatBoost training seeds an exact
  set (its selected features and role columns), not an all-except demand.
  Declared annotations are not used as forward-schema evidence for arbitrary user
  code; missing input schemas, opaque registered contracts, and multi-input nodes
  remain unproven.
- **Configured output shaping participates in projection planning.** Exact output
  schemas apply the same optional selection and simultaneous renames as execution.
  Preview demands use final output names. A configured rename is an explicit
  full-width incoming boundary until its pre-rename schema is proven: propagating
  the new names upstream is invalid, and pruning can conceal rename collisions.
  The boundary is reported as `configured_column_renames`; target output projection
  remains available. Empty and identity-only rename mappings do not add a boundary.
  Runtime join refinement obeys the same boundary. Requested preview columns apply
  only to the target, even when the caller also requests ancestor preview rows.
- **Builder post-code participates in projection planning.** A Model Score, Rating Step, or
  Scenario Expander runs its optional `code` over the builder's own output as `df`. With a
  known demand, the planner first analyses that code's column lineage against the demand,
  then applies the contract of the builder's output before the code runs: a Rating Step's or
  Scenario Expander's code-free contract derived from config (a declared contract describes
  the whole node, post-code included, so it never fills these sides), or a Model Score's
  code-free scorer contract, which resolves the model's features (and offset) exactly as
  for a Model Score without code: from `feature_contract_path` (for a file source, the
  contract it scores under, explicit or discovered), the deploy scorer's annotation, or
  the loaded model, together with any declared inputs, which the executor
  still checks at the node's boundary after edge projection. Only when that names no
  features (an unconfigured scorer, or a model without feature names) does the registered
  scorer output stand with its inputs filled from the declared inputs. A classifier adds
  `<output>_proba` only when its model predicts probabilities and otherwise keeps an input
  column of that name, so post-code reading it is planned from the contract only when the
  contract proves the scorer produces it (a feature contract with class labels); otherwise
  the scorer's input stays whole. Columns the code computes are therefore never demanded from the
  parent, and columns it reads are, even when the declared inputs list only model features. Post-code outside the lineage model keeps a
  full-width boundary recorded as `builder_post_code`, with the lineage reason and the
  frame method it could not follow in the reason's details.
- **An online Optimiser Apply demands only the columns its artifact names.** The online
  apply returns a new frame built from the quote id, scenario index and value, objective,
  and constraint columns (a ratio constraint's numerator and denominator) its saved
  artifact names (`online_apply_input_columns`, the same list the apply casts), so with one
  input it owes exactly those whatever is demanded downstream
  (`optimiser_apply_parent_demand`). The planner loads the artifact as the apply does
  (cached). On the deploy scorer's copied graph a file-sourced apply instead carries the
  bundled artifact's input columns under a private config key (an empty list for any
  other artifact), so planning follows the artifact the served apply reads rather than
  the graph's original path. The key holds column names, never a path: planning with it
  loads no file, and a malformed value is a `ConfigError`. A ratebook apply, which passes its input through, an apply with several
  inputs, and an artifact that cannot be loaded or names no string columns keep the
  generic contract; the apply then reports a load failure on its own node when it runs.
  An Explore node with no code and an empty step list is an empty program and passes its
  demand through like any passthrough; code or a non-empty step list stays opaque.
- **Data Input post-load code participates in projection planning.** A Data Input's `code`
  runs over its scan as `df`, before `selected_columns` and renames. With a known demand, the
  planner, source builders, and runtime join refinement share one rule
  (`source_user_code_scan_columns`) for what the scan must read. Demanded names are first
  mapped back through the configured renames, because the code produces pre-rename names;
  row-only slicing (`limit`, `head`, `tail`, `slice`) then passes the demand through unchanged,
  and any other code is analysed with the same fail-closed column lineage as a Polars node.
  The scan therefore never reads a column the code creates, and always reads the columns the
  code consumes — a `filter` predicate column, for example, even under a rows-only demand.
  The source builder supplies the opened scan's schema to that rule, and a scan under
  projection-opaque code is narrowed only with it: the known schema lets lineage add a row
  carrier when the code's select, aggregation or unpivot would be left with no column (a
  `drop` of every demanded column keeps the frame's height and needs none), and lets
  the rule prove the full pre-shaping output. When the configured selection and renames would
  collide on that output, the scan stays full width, so the rename error is raised in bounded
  profiles exactly as in preview, with or without code. Planning and runtime join refinement
  ask the same rule without a schema, which decides only whether projection is provable; the
  builder's schema-aware answer can only widen the scan further. Code outside the lineage model
  (a whole-row `unique()` or `drop_nulls()`, a selector, a helper call) keeps a full-width
  source scan recorded as `unprojected_streaming_boundary`. An unknown demand leaves the scan
  full width whatever the code is.
- **External File code participates in projection planning as a transform.** An External
  File's `code` runs over its incoming frames with the loaded artifact bound as `obj`. It
  opens no scan of its own, so its demand is never forced full width the way a source scan's
  is. With a known demand the planner analyses the code with the same compositional column
  lineage as a Polars node, over the same incoming-edge bindings (edge input names and
  `input_mapping` aliases) plus `df`, which the builder binds to the first incoming frame.
  `obj` is the node's declared value name: the artifact comes from JSON, the restricted
  unpickler, or a model loader, so it is never a Polars expression or a frame. Code that uses
  `obj` as a scalar or a literal inside provable expressions (`pl.col('premium') *
  obj['factor']`, `pl.lit(obj['version'])`) is narrowed, while a model call
  (`obj.predict(...)`), `obj` supplying a column name, list, or output name
  (`select(obj['features'])`, `then(obj['name'])`, `alias(obj['name'])`), a join against
  `obj`, or a preamble name is outside the lineage model and keeps the node's inputs full
  width under `polars_lineage_unsupported`. A declared
  concrete contract and configured renames keep their existing precedence, as for a Polars
  node. The runtime selector and join refinements (`_runtime_lineage_demands`) remain
  Polars-node rules, so External File code that needs a runtime schema stays full width.
- **Unowned fan-in never uses ordinary contract algebra.** After the dedicated
  optimiser, edge-join, and compositional Polars fan-in rules have had an
  opportunity to assign columns to individual incoming edges, any remaining node
  with more than one distinct parent retains an unprojected streaming boundary.
  A generic passthrough contract cannot be broadcast to every parent because its
  output-column demand does not prove which parent owns each input column. An
  `edgeJoin` may receive its `base` and `join` roles through two distinct frame
  edges from the same multi-frame source node. Because a parent-id demand cannot
  distinguish those physical edges, the edge-join rule validates both role handles
  and keeps both edges full-width under edge-join diagnostics; it never overwrites
  one role's demand with the other or collapses their identities.
- **Projection decisions do not depend on the execution profile.** The planner has no
  strict-profile switch. A multi-parent polars node and user code with an unbounded
  projection contract keep a visible full-width boundary in every profile; a fan-in
  join whose code cannot be parsed or whose `how`/`suffix` is not literal, and a
  projection seed that cannot replace opaque demand from several downstream
  consumers, keep the boundary and record a `ProjectionReason` (`fan_in_join_unparsed`,
  `fan_in_join_dynamic_arguments`, `projection_seed_blocked_by_opaque_fan_out`) instead
  of raising. Only a contradictory declared contract is an error
  (`ContractMismatchError`), in every profile. Given the same graph and inputs, two
  profiles may differ in budgets, in eager-versus-streaming output mechanics, and in
  the diagnostic labels that describe those mechanics, never in which columns or
  boundaries the pre-execution plan keeps. A target-only preview additionally publishes a
  diagnostic re-planned from the frames it built (below).
- **Literal selectors resolve against the exact schema.** `src/haute/_polars_selectors.py`
  recognises a column selector written with literal arguments — `pl.all()`, `pl.exclude`,
  `pl.nth`, argument-free `pl.first()`/`pl.last()`, regex, wildcard, or dtype `pl.col`,
  `.exclude(...)` refinements, a `polars.selectors` function under a single top-level
  preamble import alias (`preamble_selector_aliases`), and selector set operators — rebuilds
  it as the Polars object from the literal values alone, and accepts it only when Polars
  reports a pure column selection (`meta.is_column_selection`), so `~pl.all()` is a
  computation while `~cs.numeric()` is a selector. `expand_literal_selector` expands it with
  `polars.selectors.expand_selector`; it refuses positional selectors (column order is not
  tracked) and dtype-dependent selectors without a dtype for every column. The registry
  records every form as a `SelectorForm`. The chunk classifier admits a literal selector
  wherever it admits `pl.col` (the preamble aliases reach it from the write recipe and
  trace alignment; an alias the node code rebinds is not an
  alias). Column lineage parses selector-bearing `select`/`with_columns` outputs (a pure
  selection, or a computation rooted at a selector whose only naming step is its outermost
  `alias`/`.name.suffix`/`.name.prefix`), horizontal-helper arguments, `group_by.agg`
  outputs (expanded without the grouping keys), `filter` predicates, and the column
  arguments of `drop`, `drop_nulls`, `unique`, and `sort` into `SelectorItem`s, validating
  each expression with every selector replaced by a placeholder column so call-context rules
  apply unchanged. `_evaluate_program` expands them against each operation's exact input
  columns and carried dtypes (kept through identity outputs, renames, grouping keys, joins,
  and value-preserving steps; unknown for computed columns) before the unchanged schema and
  demand transfers. Unsupported results name `selector_schema_unknown`,
  `selector_dtypes_unknown`, `selector_order_unknown`, `selector_nested`, or the operation's
  `dynamic_<method>` reason for a naming step deeper in the chain. Because the backward pass
  demands every column an expansion references, a projected input always contains the full
  expansion. A `pl.col` that lists plain names (a list, a tuple, or several arguments) is not
  a selector: the syntax fixes its columns, so a `select`/`with_columns` computation rooted at
  it, under the same outermost-only naming rule, becomes one output per listed name at parse
  time, each reading its own column plus the rest of the expression's references, with no
  input schema needed. An alias or keyword over several names, a regex or wildcard entry, a
  second multi-column input, or a list inside a horizontal helper keeps the operation's
  `dynamic_<method>` reason. The static planner passes column names and the preamble aliases; for a
  single-input Polars node whose static lineage fails only with `selector_schema_unknown` or
  `selector_dtypes_unknown`, `_runtime_lineage_demands` resolves the demand from the input
  frame's runtime names and dtypes, projects the input, and records a runtime-inferred
  edge demand through `with_runtime_inferred_streaming_edges`. The walk records every demand
  it infers on the run's diagnostic at once, when it ends or fails
  (`_Walk._refine_strategy`): nothing reads the diagnostic before then. The cardinality analysis
  accepts selector-bearing outputs without their names and treats `nth`, `first`, and
  `last` as row-count-safe.
- **Unsupported syntax stays visible.** Non-literal selectors/keys, dataframe-dependent
  helper assignments, unregistered expression functions, string-argument methods
  outside the audited `str`/`dt` literal-argument registry, non-literal method arguments
  and output names,
  branches/loops/functions, unsupported join options, schema-
  dependent ownership without an exact schema, and operations without a registered
  transfer return a structured unsupported lineage result. The planner retains the
  full-width edge/node boundary and its diagnostic; neither planning nor the UI
  silently treats it as projected.
- **A target-only preview re-plans its diagnostic from the frames it built.** Before
  execution the planner cannot route an Edge Join's demand to a parent whose schema is only
  known once built, so every node above such a join was reported as an unprojected boundary
  (and the preview warned at the first of them) even though the join's runtime demand is
  projected into the lazy plan and Polars pushes it to the scans. After a target-only preview
  (the policy collects exactly the target) has built every node, the display walk
  re-runs `compute_prepared_plan` with each built node's output column names (per port for
  a multi-frame node) as `known_output_columns` — seeding the target with the columns it
  collected when the preview named none — re-applies the runtime-inferred edge demands
  recorded during the run, and publishes the result with the executed plan's
  materialisation boundaries and the executed diagnostic's estimate, calibration, admission
  basis, headroom, assumptions, and materialising operators — and its strategy, reason, and
  remediation when admission decided them (a materialisation boundary or a conservative
  run). Known columns stand in
  for a parent's schema only where demand is routed — column-lineage input bindings and Edge
  Join ownership — and never replace an unknown demand, so a node outside the lineage model
  keeps its full-width boundary and diagnostic, as does any node that failed to build. Full
  materialisation, trace, and non-preview profiles keep the pre-execution plan because their
  collections and checkpoints consume it.
- **A preview that reads no diagnostic skips the re-plan.** `execute_graph(diagnose=False)`
  (Preview's pricing of the workbench's sample, which answers no execution metrics) walks
  under `CollectPolicy.display(diagnose=False)`, so `_replan_target_preview` keeps the
  pre-execution strategy. It still makes the re-plan's check that the executed plan's
  materialisation boundaries were reached (`ensure_boundaries_reached`, seeds aside), so a
  run that fails it with a diagnosis fails it without one. The run's preview cache entry
  records `diagnosed: False`; a request that diagnoses (the default) is not satisfied by
  such an entry and runs as a miss, replacing it, while a request that does not diagnose
  accepts either. The terminal telemetry of a run without diagnosis describes the
  pre-execution strategy. Every other caller of the executor and walker diagnoses as before.
- **The re-planned diagnostic describes the nodes the execution read.** It is planned over
  the execution's own order, so under a seed plan it stops at the seeds: a node above one is
  absent from the plan, its boundaries and demands, because this execution never opened it,
  and a seed is planned as a source, its own incoming edges dropped — the frame came from
  its generation, so those edges demanded nothing of its parents here. That matters when a
  seed's parent is built for a sibling branch: the parent then carries only the demand the
  branch that read it proved, where retaining the seed's unprovable edge would have reported
  it full width. A seed's own operator is never a materialisation boundary in the first
  place, because admission and estimation see only the plan's executed nodes (above), so the
  re-plan carries the executed diagnostic's boundaries through unchanged and raises if one
  falls outside what this execution ran. A seed whose consumers cannot prove what they read
  from it is still its own unprojected boundary: nothing then applies a projection Haute can
  prove to its generation. Without a seed plan that order is the whole lineage and nothing is
  scoped away. This is what stops a preview answered entirely from a seeded generation from
  warning that projection was limited at a source it never scanned: the pre-execution plan
  reports that boundary because an Edge Join's ownership is unprovable until its parents are
  built, and with nothing built there is no runtime demand to retire it. A boundary at a node
  the execution does read — including a materialisation it runs below a seed — is reported as
  it always was. The *executing* plan is still the whole lineage, edges into seeds included,
  so a shared parent can be reported narrower here than it was planned: that is what a lazy
  scan physically reads, pushdown coming from the only consumer evaluated, but an eagerly
  loaded source — an API-input port, a Data Input outside `scan` mode — still loads the
  executing plan's union demand.
- **Per-edge input names, not per-source names.** `_build_funcs` derives each
  node's `source_names` per incoming edge via `edge_input_name(edge, source_node)`
  (`_graph_utils.py`) — an apiInput edge contributes its frame label, every other
  edge its sanitised source label — in the same edge-declaration order the frames
  are bound in, so parameter i's name always describes frame i. `_build_funcs`
  requires incoming-edge metadata together with the complete graph's edge and node
  maps; the graph walker,
  `executor.py`'s preview path, and `execution.py`'s linear/optimiser execution all
  pass their node's incoming edges through the same derivation. There is no parent-name reconstruction path.
  Duplicate derived names among one node's incoming edges
  raise `ConfigError` naming the node and the colliding name (matching codegen's
  save-time rejection); the executor never suffixes or renames. Detection is
  the shared pure helper `duplicate_input_names(names)` (`_graph_utils.py`):
  given one target's derived input names in edge order it returns the names
  appearing more than once — each once, in first-duplicate-occurrence order,
  `[]` when all unique — and never raises itself; the executor wraps a
  non-empty result in `ConfigError`, codegen in `ParseError`, so both
  surfaces report the same collision identically.
- **The standalone `Pipeline.run()`/`score()` executor binds ports the same way.**
  `src/haute/pipeline.py`'s live-object runner consults each `RegisteredEdge`'s
  `source_port` through the shared `_pick_source_frame` selection before calling a
  node function — a generated one-frame apiInput pipeline run standalone receives
  its frame, not the `{label: frame}` dict — keeping the single-execution-engine
  invariant across in-process, standalone, and deploy contexts (see
  [pipeline-config](../pipeline-config/low-level.md) for the module owner). It runs
  each node as the walker does (high-level **Ways of running a pipeline**): every picked
  input and every node's output is a lazy frame; each output, a seeded source's
  included, goes through `Node.output`, which applies the node's Columns settings with
  `_node_apply.shape_node_output`, reading them from the node's sidecar or, for a
  Transform and an Edge Join, its decorator (`_standalone_nodes.output_settings`); and
  each bound edge keeps the name the parser gives its frame (`RegisteredEdge.input_name`,
  set by `_bind_edges`), which a configured node reads its inputs by
  (`run_configured_node(input_names=...)`) and a Source Switch routes by
  (`live_switch_routes` returns the sidecar's map alone).
  `score(df)`'s seed follows the complete shape × port-count matrix owned by
  [pipeline-config](../pipeline-config/high-level.md): bare frame for zero
  (source-only) or one connected port; an exactly-matching
  `{frame_label: DataFrame}` dict for one or more ports; everything else —
  bare frame at 2+ ports, missing/unknown dict keys, any dict at zero ports —
  raises `ExecutionError` naming the ports. Never a silent fan-out of one
  frame to every port.
- **Contract-resolution degradation is scoped narrowly.** In `PREVIEW_EAGER`,
  `_resolve_effective_contract()` converts `ConfigError`/`OSError`/`MlflowException`
  from the builder's contract callback to `Contract.opaque()` — skipping only the
  boundary check, not the node's actual execution. Strict and unprofiled execution
  raises `ContractResolutionError`; programmer errors always propagate unchanged.
- **`_should_check_contract` short-circuits fully-opaque contracts** so a pipeline
  dominated by unconfigured/opaque user-Polars nodes pays no per-node column-set
  computation cost — cited in the code as keeping contract enforcement under a <5%
  overhead budget.
- **Passthrough-runtime nodes skip output-contract checks.** A node builder-wired to
  `_passthrough_fn` (a `MODEL_SCORE` with no source type selected, or an
  unconfigured `OPTIMISER_APPLY`, "drag onto canvas, configure later") has a
  contract describing its *configured* shape, which
  the stub doesn't yet produce; the output check is skipped for exactly this state so
  the unconfigured UX doesn't look broken, while input checks and any contract that
  becomes concrete once the node IS configured still apply.
  Selecting `run` or `registered` is a configuration commitment: a missing `run_id`
  or `registered_model` is a loud `ConfigError` in both contract planning and the
  runtime builder, never an identity passthrough.
- **MLflow-sourced read nodes carry their own destination.** The `MODEL_SCORE`
  builder passes the node's `mlflow_destination` (absent or `""` = the local folder;
  `"databricks"|"server"` when chosen) into `ModelScorer`, and the
  `OPTIMISER_APPLY` builder's shared `apply_optimiser_apply_from_config` passes it
  into `load_mlflow_optimiser_artifact`, so a node without a destination loads from
  Local even when the environment configures a remote. Generated scripts read the
  same field from the node's config sidecar (`score_from_config`, the optimiser-apply
  config), and `validate_node_config` rejects any other value with `ConfigError`.
  The field is classified as an artifact input in the execution cache. The
  runtime-input fingerprint entry of an MLflow-sourced `MODEL_SCORE` node
  records `model`, the model resolution's `ResolvedModel.identity_record()`
  (the resolved backend identity, secret-free; the run; the artifact's path and
  the identity the store gives its bytes; the contract's), read through the
  operation's `model_resolution_scope`, so the identity the result is stored
  under is the model the execution scores. A changed server URL or local
  folder, a repointed profile, a node's changed destination, a moved alias, a
  newer `latest`, and a file logged again over its own path each miss the
  dataframe and preview caches instead of replaying predictions from the
  model they replaced. A destination that does not resolve records an
  "unresolved" marker with the configuration reason, and any other failed
  resolution one naming only the exception type and the resolved backend
  identity, so a failure at one destination is never another's. The operation's scope keeps
  that failure, so the load the same operation makes raises it and nothing is
  computed or stored under the marker; a store that stays unreachable reads the
  same identity when a seed plan opens and when its walk checks the inputs, so
  the run reports the store's failure, not changed inputs. An MLflow-sourced
  `OPTIMISER_APPLY` node, whose result is not a scoring model, records the
  resolved backend identity (`mlflow_backend`, or the configuration marker) and,
  for a `registered` source, `registered_version`, the concrete version its
  alias, `latest` or empty version resolves to through the registry at
  fingerprint time (a concrete version is recorded as given); a failed lookup
  records an "unresolved" marker naming only the exception type plus a random
  attempt id, so every failed lookup is a distinct identity and an entry cached
  after one failure is never served during another.
- **File-sourced Model Score nodes sign their model and contract.** A
  `MODEL_SCORE` node with `source_type: "file"` lists `model_path` among its
  local runtime input path fields (beside `feature_contract_path`), so
  `canonical_dataframe_execution_graph` contains and resolves it like any
  other local input and `_runtime_file_signature_paths` signs it. Without an
  explicit `feature_contract_path`, it also signs both
  `model_contract_candidates` of the resolved model (`contract_candidate:0`,
  `contract_candidate:1`), each first passed through `resolve_node_input_path`
  so one that leaves the project through a symlink is refused before it is
  hashed, a missing one by its stat, so replacing either
  sibling, adding the higher-priority one, or deleting the selected one
  changes the identity. A file source records no MLflow backend.
- **`_compile_preamble` single-flight cache.** Keyed on `(preamble text, project root,
  pipeline_dir, execution_fingerprint)`; a `_PreambleCell` per key is created under a
  tiny `_preamble_cells_guard` lock (never held during exec, so a hot cache hit never
  waits behind a slow compile in another thread) and populated under the coarser
  `_preamble_lock` with a double-check, so concurrent first-callers of the same key
  return the *same* namespace dict rather than each compiling their own. By default
  each call recomputes the dependency fingerprint (`preamble_execution_fingerprint`). A
  compile binds the project's `utility` finder (`_project_imports.bind_project_utility`)
  to the pipeline directory and the current project's root, and evicts every imported
  `utility` module, whatever imported it, when the binding changed or the `utility`
  generation the fingerprint names differs from the one whose modules are loaded; a hot hit
  makes the same check, so a namespace cached before an edit that was later undone runs
  beside the modules of its own generation. A pipeline with a blank
  preamble and a project `utility` compiles too (to an empty namespace), so a node's own
  `import utility` finds this project's package and follows its edits; with neither, the
  call returns an empty namespace, unbinds the finder (`unbind_project_utility`) and puts aside any `utility` module still loaded, so neither a package that was removed nor another pipeline's folder runs from a node's import. The finder's loader compiles each
  `utility` module from its source and never reads or writes bytecode, so a same-size,
  same-mtime edit, which changes the fingerprint, reaches the next compile. `sys.path` is never edited: a helper that imports `utility` while
  Polars collects resolves it through the finder, bound to the project of the last
  compile or cache hit: a hot hit whose project differs from the finder's binding rebinds
  it and evicts the other project's `utility` modules under `_preamble_lock`
  (`utility_bound_to`), so requests for projects A, then B, then A on one warm worker
  each import their own `utility`; one process collects one project's frames at a time;
  and
  Haute puts no project directory on the import path, so a file beside the pipeline cannot
  shadow an installed package and no project module but `utility` is imported through
  Haute, as only it is in a deploy bundle (a directory the interpreter itself puts on the
  path, such as the working directory under `python -m`, imports as in any Python
  process). A helper may import inside its body, which the preamble guard accepts. A
  project without a `utility` leaves the
  name to the normal import system, where a deploy runtime finds its bundled copy. A
  multi-chunk operation (data-output sink, optimiser estimate/solve/auto-range) resolves
  that fingerprint once at admission and passes it as `execution_fingerprint`, so every
  chunk of that operation reuses one namespace without re-hashing helper files, while the
  next operation resolves a fresh fingerprint and therefore sees helper edits. There is no
  process-lifetime marker: a namespace is never reused across operations under a
  dependency identity other than the one it was compiled for.
- **A transform's keyword-only parameters are bound like inputs.** `_build_transform`
  validates the config's `keyword_parameters` (pipeline-config's keyword-only parameters),
  and `_exec_user_code` binds their scalar values (`keyword_parameter_values`) after the
  input frames, over the preamble and global constants, so the code reads a parameter, not a
  same-named preamble value or the physical name an `input_mapping` renamed, as the generated
  function does. A binding named like a logical input is a `ConfigError` naming the node.
- **A Transform or Load File `input_mapping` preserves authored input identity across
  parent replacement.** Both are the surfaces whose code names its inputs
  (`stepped_surface_allows_input_references`). `resolve_orig_source_names` derives the current input names
  from the node's incoming edges, validates the mapping as a one-to-one
  `{logical_name: current_edge_name}` relation, and returns logical names in current
  edge order. `_exec_user_code` therefore exposes both the current binding and the
  stable logical alias during canvas execution. Aliases are bound from the original
  input frames together, so swapping two logical names cannot overwrite either
  frame before the other alias is bound. Stale, malformed, or colliding
  mappings raise `ConfigError`; they never fall back positionally. No node carries
  `instance_of`: an instance is a submodel occurrence, expanded before execution, and
  flattening records the `input_mapping` its nodes need when a bound frame's name differs
  from the public input their code reads.
- **An instance's missing-column warnings compare the frames its edges carry.** For
  each public input that an instance occurrence and its owner both bind (flattening
  carries each instance's shared bindings in the private
  `PipelineGraph._submodel_shared_bindings` attribute), every preview
  (full, target-only, a run of the whole graph) that reaches one of the instance's
  nodes reports as `missing`, under the occurrence's id and naming the input
  (`SchemaWarning.input`), the columns the owner's bound frame carries that the
  instance's does not. Columns come from schemas, never rows: the walk's recorded
  schemas, and a lazy schema-only resolution of a bound frame the walk did not
  reach; a frame whose schema cannot be resolved gives one `unavailable` warning
  for that input, carrying the error (`SchemaWarning.detail`). A schema
  warning has `input` and `detail`; only `unavailable` omits `column`,
  and it requires the input name and error detail. `executor._submodel_schema_warnings`
  reads the original walk's schemas first and uses the same `walk_graph` with
  `schema_only=True` and an empty collection set for unvisited sources, under
  `recording_schema_tiers`. It compiles the preamble at most once per warning pass,
  only when an unvisited lineage needs it, retaining a compilation failure for
  each affected input. Only `ValueError`, `OSError`, Polars errors and `HauteError`
  become `unavailable` warnings; missing endpoint nodes and other invariant or
  programming errors propagate. Comparisons run again on preview cache hits, so
  a change to an unvisited owner's lineage updates its instance's warnings.
  The occurrence has a metadata-only `NodeResult` carrying its warnings
  (including an empty list to clear an earlier comparison). These entries are
  excluded from per-node execution reports, node counts, statuses and timing/memory lists;
  preview responses retain them in `node_schema_warnings`. Occurrence output
  schemas still come from the expanded output source nodes.
  A request input emits one frame per table it declares, and its edge carries the
  declared schema of the frame its `sourceHandle` names (the schema the walk reports
  for that frame), never the bundle; an edge naming no table the input declares
  carries none, even from a one-frame source. Its consumer reports that binding as
  its own failure when it runs, and the warnings never choose a frame for it.
- **`topo_sort_ids`** is insertion-order deterministic (via `graphlib.TopologicalSorter`),
  so callers must pass `node_ids` as an
  insertion-ordered sequence, never a `set`, or tie-break order becomes
  hash-randomisation-dependent across process runs. An unknown endpoint raises
  `UnknownEdgeEndpointError`. `CycleError` reports
  every node participating in *any* cycle
  (via `_find_cycle_nodes`'s Kahn-style peel), not just the one `graphlib.CycleError`
  names.
- **Chunk AST whitelist treats frame names as chunk-safe only as a method-chain
  receiver.** A frame reference embedded in a call argument, subscript, or collection
  element reads the FULL frame under whole-frame execution but only the current slice
  when the code runs on row slices — `_row_local_subexprs_are_supported` rejects any sub-expression
  "derived from a frame" that isn't the direct receiver. `cast(...)` to
  `Categorical`/`Enum` is explicitly rejected (physical encoding depends on the
  process-global string cache, so first-appearance order differs across chunk
  boundaries); `fill_null`/`is_in` are admitted only in their literal-value /
  literal-collection forms (strategy fills and column-haystack membership read across
  rows or the full column, which a chunk boundary changes). A literal collection is a
  list, tuple or set of literal scalars, or the typed list the step renderer builds from
  one: `pl.Series([<literals>])` parsed with `.str.to_date()` or
  `.str.to_decimal(scale=<int>)` and passed with `.implode()`, which holds no column.
- **The operation registry is the single operation vocabulary.**
  `haute._polars_operations.POLARS_OPERATIONS` is a frozen mapping keyed by
  `(receiver, namespace, name)` where the receiver is `frame`, `expr`, `namespace`,
  or `polars_function`. Each `PolarsOperation` carries `operation_class`
  (`row_local`, `order_dependent`, `row_expanding`, `fan_in_stateful`, `opaque`),
  `policy` (`row_local`, `streaming`, `materialisation_boundary`, `opaque`),
  `expansion` (`none`, `bounded`, `unbounded`), `chunk_admitted`, `lineage_supported`,
  `materialisation_factor_basis_points`, `memory_evidence` (`measured` or `none`),
  and a one-line note. Import-time validation
  rejects duplicate keys, a missing note,
  a chunk admission outside `row_local`, a materialisation policy outside
  `fan_in_stateful` or `order_dependent`/`row_expanding`, an expansion outside
  `row_expanding` or `opaque` (an opaque
  callback such as `map_batches` may record its unbounded expansion), a
  materialisation boundary without a factor, and a streaming or row-local policy
  carrying any factor other than exactly 100 basis points (no multiplier). The chunk classifier's frame, expression,
  namespace, and `pl` allowlists are the registry's `chunk_admitted` names; the
  cardinality analyser's unbounded-expansion expression set is the registry's
  `unbounded` expressions; the planner's materialisation-boundary operators are
  `materialising_frame_methods()` — every frame method with the
  `materialisation_boundary` policy (`group_by`, `sort`, `unique`,
  `join`, `join_asof`, `top_k`, `bottom_k`, `reverse`, `shift`, `explode`) — plus
  `materialising_expression_methods()` (`over`, `shift`, `diff`, `pct_change`,
  `bin_quantiles`, `bin_ranks`, `approx_quantile`),
  matched receiver-aware in evaluation order, in Polars nodes' code only. A canvas Edge Join
  is not a planner boundary: its join is bounded by capture (a seed plan captures it into a
  shared snapshot through its `JoinRecipe`) and by the chunked writer, which writes it in
  keyed parts; an execution that captures nothing (caching off, deploy scoring) runs it as
  Polars' streaming join under the run's admission. Making it a boundary would put every
  deployed lookup join through an estimate, and refuse one whose estimate is unavailable on a
  host without a hard cap (a Constant's cross join reports `target_schema_unavailable`).
  Polars 2's deprecated binning spellings are registered as what they compute and run on
  its in-memory engine only: `cut` (`bin_intervals`' alias) as row-local without a chunk
  proof, `qcut` (`bin_quantiles`') as fan-in with an inherited, unmeasured streaming policy. Every entry also carries
  `costly_to_recompute: bool` and `slice_transparent: bool`. Class defaults are that
  `row_local` and `row_expanding` default cheap, while `order_dependent`, `fan_in_stateful`,
  and `opaque` entries must declare their cost explicitly, and construction raises for any
  entry that does not. Order-dependent entries declared costly are expression `arg_sort`,
  `rank`, `sort`, `sort_by`, `unique`, `n_unique`, `value_counts`; frame `sort`, `top_k`,
  `bottom_k`, `unique`; and function `arg_sort_by`. Order-dependent entries declared cheap are
  expression `backward_fill`, `forward_fill`, `cum_count`, `cum_max`, `cum_min`, `cum_prod`,
  `cum_sum`, `diff`, `pct_change`, `shift`, `reverse`, `ewm_mean`, `rolling_max`,
  `rolling_mean`, `rolling_min`, `rolling_std`, `rolling_sum`, `interpolate`, `implode`,
  `first`, `last`, `head`, `tail`; frame `gather`, `head`, `limit`, `slice`, `tail`, `sample`,
  `reverse`, `shift`, `with_row_index`; and function `arg_where`. Fan-in entries declared costly
  are expression `over`, `median`, `mode`, `quantile`, `bin_quantiles`, `bin_ranks`; and frame
  `agg`, `group_by`, `group_by_dynamic`, `join`, `join_asof`, `join_where`, `merge_sorted`,
  `pivot`, `rolling`, `upsample`. Fan-in entries declared cheap are expression `sum`, `mean`,
  `min`, `max`, `count`, `len`, `std`, `var`, `arg_max`, `arg_min`, `approx_quantile`; frame
  `interpolate`; namespace `str.join`; and function `len`. Opaque entries declared costly are
  expression `map_elements`, `map_batches`, `pipe`, `pipe_with_dtype`, `rolling_map`; frame
  `collect`, `collect_batches`, `iter_rows`, `lazy`, `map_batches`, `partition_by`, `pipe`,
  `rows`, `sink_csv`, `sink_parquet`, `to_numpy`, `to_pandas`; and function `pipe_with_dtype`,
  `fold`, `reduce`, `cum_fold`, `cum_reduce`, whose callbacks receive whole Series and may
  change the row count, while opaque entries declared cheap are function `all`, `exclude`,
  `first`, `last`, `nth`, `selectors`. The registry describes the installed Polars 2: the
  `map` and `ext` expression namespaces are namespaces (their methods unproven row-local
  entries), an expression method the registry does not name is read as row-bounded, so
  every one that can grow the frame (`reshape`, which flattens an array column, and
  `pipe_with_dtype` among them) is registered as expanding, and an operation Polars 2
  removed (`melt`, `fetch`, `with_context`, `flatten`, `from_json`, `register_plugin`,
  `str.concat`, the legacy `groupby`) is not registered.
  Slice transparency is true for every `row_local` entry of every receiver except frame
  `filter` and `drop_nulls`, and false for every other class; selector functions are decided by
  call form, where `pl.all()`, `pl.first()`, and `pl.last()` with no argument, `pl.nth(...)`,
  `pl.exclude(...)`, and `pl.selectors.*` are projections and slice-transparent, while
  `pl.all("flag")`, `pl.first("x")`, and `pl.last("x")` with a column argument are reductions
  and not transparent. `full_input_work` is a derived accessor returning true for an operation
  that is costly to recompute and whose class is not `opaque`. The accessors
  `costly_frame_methods()`, `costly_expression_methods()`, `recompute_cost(receiver, name,
  namespace=None)`, `slice_transparent(receiver, name, namespace=None)`, and
  `full_input_work(receiver, name, namespace=None)` query these policies, each returning
  `None` for an unregistered name. The memory policy, its factor, the boundary sets, and the
  estimator are independent of recompute cost. The
  classifier holds one fact for every simple name: a *proven frame* (one of
  the node's input frame names per incoming edge, as `_build_funcs` binds
  them, `df`, or a name definitely bound from a proven frame), a *provable
  non-frame* (`pl` itself, a literal, a comparison result, a `pl`-rooted
  expression chain through a registered `pl` function, a function or lambda
  object, or a name definitely rebound to one of those), an *expression
  namespace* (a `str`, `dt`, `list`, `arr`, `struct`, `cat`, `bin`, `name`, or
  `meta` attribute of a provable non-frame or namespace, or a name bound to
  one), or a *may-frame* (every other name: a preamble name, a function
  parameter, or a name bound from a call the analyser cannot see through, such
  as a user function, a preamble helper, or an unregistered `pl` constructor
  like `pl.concat`). A frame-method boundary counts unless its receiver is a
  provable non-frame or an expression namespace, so a preamble frame's
  `group_by`, a helper's returned frame, and a parameter inside a user function
  all admit a boundary, while `pl.col(...).list.group_by(...)` never does. An
  expression-level boundary method counts unless its receiver is a proven frame
  or an expression namespace, so a helper's parameter, a value that may be
  either a frame or an expression, and an expression built by a call the
  analyser cannot see through all admit one. Facts are captured in Python
  evaluation order (receiver before arguments, the first `and`/`or` operand
  and the first comparator before the rest, dictionary pairs in order, a
  comprehension's first iterable in the enclosing scope); one assignment binds
  all of its targets from the captured facts (parallel semantics, so a tuple
  swap moves the frame fact with the value); and function and lambda bodies
  are analysed in a scoped environment whose parameters are may-frames. A
  definite rebinding (a top-level statement, or a walrus in a position that is
  always evaluated) to a provable non-frame removes the frame fact only for
  the code that follows, so rebinding an alias after its group-by cannot hide
  the boundary. Bindings inside nested blocks, short-circuit operands,
  conditional branches, lambda and function bodies, and comprehensions are
  may-bindings that can add a frame fact but never remove one: a may-binding
  combines the name's existing fact with the bound value's, where equal facts
  stay, a non-frame and a namespace combine to a non-frame, and any other
  difference is a may-frame, as is an `and`/`or`, conditional expression, or
  operator whose operands differ; unresolvable
  shapes (unpacking from an unknown value, starred, loop, `with`, and
  comprehension targets) and every mutable container (a list, set, or dict
  display or comprehension, whatever it holds, since it may receive a frame
  later) yield may-frames, a tuple is a provable non-frame only when every
  element is, and a subscript, attribute, or augmented assignment marks the
  root name it mutates as a may-frame, so an unsupported shape can only add a
  boundary, never hide one. A frame method taken as a value, an unbound
  frame-class method called through `pl`, and any `pl` attribute that is not a
  registered expression helper are treated as frame receivers, so binding a
  method to a name or calling `pl.LazyFrame.group_by(frame, ...)` cannot hide a
  boundary within the node's own code. Calls into functions the analyser cannot
  see (a `utility` module import) are not boundaries; the process RSS watchdog
  remains the defence for those. A same-named method on a `pl` expression never
  creates a
  boundary. Expression-level boundary methods -- `over`, `shift`, `diff`,
  `pct_change`, `bin_quantiles`, `bin_ranks` and `approx_quantile` -- follow the
  expression rule above: they are written on a `pl`
  chain, so a call (or a method taken as a value) admits a boundary on any
  receiver that is not a proven frame, and the containing node records the
  method as its operator. `shift` is also a frame method, so it admits a boundary
  on every receiver except an expression namespace. A receiver that is an
  expression namespace -- written directly or through a name bound to one --
  never matches an expression-level boundary method: `list.shift`, `list.diff`,
  and `arr.shift` work within each row's value.
  `unpivot`, `rolling`, `group_by_dynamic`, `merge_sorted`,
  `interpolate`, and `filter` keep the `streaming`/`row_local` policy with the
  measurement that justifies it in the note; `join_where`, `pivot`, `upsample`,
  `gather`, and `sample` keep `streaming` with `memory_evidence=none` recorded.
  `memory_evidence` is what makes the lane self-checking: `measured_operation_names(receiver)`
  returns every entry claiming evidence, and the certification test requires each
  of them to have a probe plan, so a policy can never rest on a measurement that
  was never taken. `MEMORY_EVIDENCE_POLARS` names the Polars release (major.minor) the
  measured entries were certified on, Polars 2.0 on the Linux reference runner on
  18 October 2026, and `tests/test_polars_operations.py` holds it to the installed
  Polars, so an upgrade fails until the lane has measured them again. Each boundary entry's `materialisation_factor_basis_points` is
  derived from that evidence — measured peak divided by the estimator's
  rows × width × 3.0 figure for the same frame, with margin, rounded up to a whole
  multiple: `sort` 450 (its ratio reached 4.33 on Polars 2.0), `unique` 350, `join` 200,
  `join_asof` 250, `over` 250,
  `reverse` 250, `top_k`/`bottom_k` 100, `group_by` 100, `shift` 100 on both
  receivers, `diff` 100, `pct_change` 150, `bin_quantiles`, `bin_ranks` and
  `approx_quantile` 150 (the first two reached 0.98 and 0.99 of the 100-point estimate
  on the Linux reference runner). The neighbouring-row boundaries (frame and expression
  `shift`, `diff`, `pct_change`) and the whole-column binning boundaries
  (`bin_quantiles`, `bin_ranks`, `approx_quantile`, each a column of `v1` beside the
  full-width fact, which holds the frame until the column is read) carry no
  does-not-stream ratio witness: their growth is buffering whose size depends on scheduling (frame
  `shift` reaches 1.46x the scan control on the Linux reference runner but stays
  near 1.15x on Windows), so a fixed floor ratio would certify the platform rather
  than the operator. Each must instead show that it does not stream in either of two
  ways, and have its estimate bound the observation at both fixture sizes: at the
  lane's rows it exceeds the streaming ceiling (more than 1.3x the scan control,
  the same check a streaming policy must pass), or its extra memory over the scan
  control grows at least 1.5x when the rows grow four-fold. Either alone disproves
  streaming, and neither alone is steady enough to gate on: the growth of a single
  lag column or difference is only one or two streaming chunk-buffer steps on the
  four-thread reference runner (1.44x to 2.46x across three CI runs), while the
  ratio sits below the ceiling on hosts with a larger passthrough floor (frame
  `shift` near 1.15x on Windows, where its growth is 3x or more; the binning probes
  near 1.05x on Windows at the lane's rows, where their growth is 13x to 23x).
  `join_asof` holds its right (lookup) port while streaming its left, so its
  evidence is the big-right variant: a wide left against a small right sits near
  the streaming floor and proves nothing, while swapping the ports puts the large
  frame in the buffered position and shows the state plainly. `interpolate`
  streams: it measures about 1.1x its like-for-like control at 1.5M rows -- a
  passthrough of the same two columns with the same nullability (mean of
  interleaved pairs; observed 1.0 to 1.2 across fresh-process runs). Two earlier readings were
  measurement artefacts rather than the operator: one near 1.5x was the real-work
  verification running inside the sampled process, which is why that verification
  now runs in the parent, and one near 1.4x came from comparing a nullable read
  against a dense two-column scan. `explode` carries the
  default 100 that is never applied, because its estimate is unavailable. `tests/test_polars_operations.py` keeps
  every derived set equal to the registry, and
  `tests/performance/test_execution_engine_certification.py` keeps the policies
  equal to fresh-process measurements.
- **Code-node recompute facts.** `haute.projection.recompute_facts_by_node(order, node_map,
  relevant_edges=, submodels=, preamble=)` derives `NodeRecomputeFacts(cost,
  slice_transparent, full_input_work, reason, limit_blocker, joins_frames)` for every node whose config carries non-blank
  `code` (`POLARS`, `EXPLORE`, `SCENARIO_EXPANDER`, `MODEL_SCORE` post-code, `DATA_INPUT`
  post-load code, `EXTERNAL_FILE`). Its analysis of one node's code reads nothing but the
  code text, the node's input names, the preamble (text and facts) and the operation registry
  fixed at import, so it is memoised per process by those arguments
  (`functools.lru_cache(maxsize=512)`, as `_column_lineage._parse_program` is):
  `code_recompute_facts`, `_build_preamble_facts`, `preamble_selector_aliases` and
  `_materialising_operators_of` (one node's materialising operators, which
  `materialising_operator_sequences_by_input_names` asks for each transform). A pipeline
  priced again with only its data changed analyses no code again; an edit changes the text,
  so it misses. Results are immutable (frozen dataclasses, tuples, frozensets); a raised
  exception is not memoised, while a syntax error's conservative answer is, under its text.
  Which node types count (`node_spec`) is decided outside the memo. It reuses the receiver-aware AST walk with an optional
  report mode returning every call in evaluation order, categorized as:
  - **registered**: a frame-, expression-, namespace-, or `pl.`-function call attributed to
    a frame or expression receiver (or `pl` for a function), evaluated against its registry
    entry. Calls on `pl.<name>` for a registered `polars_function` are registered; any other
    (`pl.concat`, `pl.read_parquet`, `pl.DataFrame`) is unresolved
    (`unresolved_call:pl.<name>`). Callee chains rooted at `pl.selectors` or a selector
    alias (preamble alias or node `import polars.selectors as ...`) are selector
    constructions and not reported. A namespace receiver uses its `namespace` registry entry
    when registered, else is unregistered (cheap, not transparent). A non-frame receiver
    uses its `expr` entry when registered, else is unresolved when any argument is a proven
    or may-frame, else unregistered (cheap, not transparent). A `replace` or `replace_strict`
    call counts as registered only with a literal mapping (`_polars_call_shapes`, the rules
    the classifiers use): a mapping or default taken from an expression or a name reads whole
    columns, so the call is classified as an unregistered one is. A proven-frame receiver uses
    its `frame` entry when registered, else is an unregistered frame method (costly). A
    may-frame receiver checks all registered `frame` and `expr` entries for the name: costly
    if any is, transparent only if all are, full-input work if any is; if neither is
    registered it is unresolved (`unresolved_call:<name>`). A method taken as a value is
    reported like its call.
  - **scalar builtin**: a call whose callee is a `Name` in the closed list of
    scalar-returning builtins — `int`, `float`, `str`, `bool`, `len`, `round`, `abs`,
    `repr`, `isinstance`, `issubclass`, `hasattr`, `callable`, `id`, `hash`, `ord`, `chr`,
    `bin`, `hex`, `divmod`, `pow`, `format`, `print` — that is not shadowed. Top-level names
    bound by the preamble (`preamble_names`) are parsed from preamble assignments,
    definitions, and imports, where names a preamble `import`/`from … import` binds are
    provable non-frames and other preamble names stay may-frames. A builtin is shadowed when
    its name is bound anywhere in the node's code (assignment, walrus, loop or `with` target,
    `def`, `class`, `import`, or a function or lambda parameter) or anywhere in the
    preamble; a shadowed builtin is treated as an ordinary name. An unshadowed scalar
    builtin is a proven non-frame call, never reported, and its result is a proven
    non-frame.
  - **pass-through builtin**: a call whose callee is a `Name` in the closed list of
    container, iterator, and selection builtins — `next`, `iter`, `list`, `tuple`, `dict`,
    `set`, `frozenset`, `getattr`, `min`, `max`, `sorted`, `reversed`, `zip`, `enumerate`,
    `map`, `filter`, `any`, `all`, `sum`, `range` — unshadowed as above. It is never
    reported by itself, and its result takes the combined fact of its arguments (a may-frame
    when any argument is a proven or may-frame, else a non-frame). A callback argument
    handed to one of them — a positional callable argument of `map` or `filter`, or a `key=`
    argument of `sorted`, `min`, or `max` — is classified as if called: a `lambda` has its
    body walked with may-frame parameters; a `Name` or `Attribute` that is a scalar builtin
    or `pl`-rooted is a non-frame call; any other callable is reported as
    `unresolved_callback:<name>` and makes the node costly. A shadowed name or any builtin
    outside the two lists falls to the unresolved rule.
  - **unresolved**: a `Name` callee that is not an unshadowed listed builtin (a local `def`,
    a preamble helper, a class, a shadowed or unlisted builtin), or any other callee shape
    (`(fns[0])(df)`, `make()(df)`), is unresolved when any argument is a proven or may-frame,
    or when the call is the whole value of an assignment or walrus whose target name is `df`
    or is used anywhere in the node as the direct receiver of a method call. An unresolved
    call with neither is not reported.
  The cost rule marks a node **costly** when any reported call is registered with a costly
  entry, is an unregistered frame method, is unresolved (`unresolved_call`) or an unresolved
  callback, or when the code fails to parse; an unregistered expression or namespace method
  is cheap and not transparent; otherwise **cheap**. The slice-transparency rule marks a node
  slice-transparent when it is cheap and every reported call has `slice_transparent=True`
  (registered `polars_function` `all`, `first`, or `last` with any positional argument is a
  reduction and not transparent; with none it is a projection and transparent); empty code is
  cheap and transparent. The reason string names the first deciding call: `costly:<name>`,
  `unregistered_frame_method:<name>`, `unresolved_call:<name>`,
  `unresolved_callback:<name>`, `opaque:<name>`, `syntax_error`, `blank_code`, and `cheap`.
  `full_input_work` is true when a reported registered call is full-input work.
  `limit_blocker` names the first reported registered call that is costly to recompute and
  passes no row slice, other than `sort`, `top_k` and `bottom_k`, which a preview's row limit
  still reaches (it turns a sort into a top-k), and other than a call that says its function
  is elementwise (a literal `is_elementwise=True`, which passes the slice: a 1,000-row
  limit's function saw 5 of 5M rows); code holding a `join` or `join_asof` names none, since
  the limit reaches the join's probe side and the analyser cannot tell which side an
  aggregation in the same code feeds (measured over a 5M-row source, sharing a sort peaked
  17 % and a left join 34 to 56 % higher than recomputing them); and an unregistered,
  unresolved or unparseable call names none. (`LazyFrame.map_batches(..., slice_pushdown=True)`
  is not exempt: on Polars 2.0 its function still sees every row under a limit.)
  `joins_frames` is true when a reported registered call is a `join` or `join_asof`. The boundary
  walk's own output is unchanged: the report mode is an optional argument and builtin fact
  rules apply only in report mode.
- **Every node type declares its recompute cost.** Each type's `NodeSpec`
  (`src/haute/_node_specs.py::NODE_SPECS`) carries `recompute_cost` (`cheap`, `costly`, `code`
  or `source`, a required field) and `slice_transparent` (false only for the Expander).
  The declarations are: `API_INPUT`, `WORKBENCH_INPUT`, `DATA_INPUT`, `CONSTANT` are `source`;
  `POLARS`, `EXTERNAL_FILE` are `code`; `EDGE_JOIN`, `RATING_STEP`, `MODEL_SCORE`,
  `OPTIMISER_APPLY` are `costly`; `BANDING`, `OUTPUT`, `WORKBENCH_OUTPUT`, `DATA_OUTPUT`,
  `LIVE_SWITCH`, `OPTIMISER`, `MODELLING`, `SUBMODEL`, `SUBMODEL_PORT`, `EXPLORE`,
  `SCENARIO_EXPANDER` are `cheap`.
  `recompute_facts_by_node` returns facts for every node in `order` except a `source` type
  with blank `code`: a `code` type takes its code's facts (blank code: cheap, transparent,
  reason `blank_code`); a `costly` type is costly and not transparent (reason
  `builder:<type>`), taking its code's full-input work and limit blocker when it has code
  (the builder itself blocks no row limit: scoring, a rating lookup and an Edge Join take it
  through); a `cheap` type takes its registry transparency, combined with its
  code's facts when it has non-blank `code` (costly if either says so, transparent only if
  both); and a `source` type with code takes its code's facts. For builder slice transparency,
  `BANDING` (a `with_columns` of cut expressions), `OUTPUT`, `DATA_OUTPUT`, and every
  pass-through are transparent, `SCENARIO_EXPANDER` (an explode) is not, and costly types are
  never asked. Post-builder column shaping (`selected_columns`, `column_renames`) is
  transparent.
- **The chunk classifier is a receiver-aware AST walk with a closed decision
  vocabulary.** There is no textual prefilter: a comment or string literal containing
  `.sort(` cannot affect eligibility. Frame-level methods are admitted only when the
  receiver derives from a frame (`_ROW_LOCAL_DF_METHOD_NAMES`), bare expression methods
  only on an expression receiver (`_ROW_LOCAL_EXPR_METHOD_NAMES`), namespace methods only
  on their `str`/`dt` receiver (`_ROW_LOCAL_NAMESPACE_METHOD_NAMES`, keyed by namespace),
  and top-level helpers only from `pl.` (`_ROW_LOCAL_POLARS_FUNCTIONS`); a same-named
  method elsewhere is rejected, so `pl.col('x').list.sort()` never inherits a `sort`
  decision and `df.sort(...)` never inherits a `list.sort` one. Every admitted entry
  cites a chunked-equals-full proof case and the inventory test keeps the allowlists and
  proofs one-to-one. `Expr.replace` is admitted only with a literal scalar mapping (a
  dict of scalars, or literal `old`/`new` sequences; the deprecated `default=` form is
  rejected). `Expr.replace_strict` has no chunk proof and is never chunk-admitted; its
  validator (the same literal forms, plus a literal `default=` and a Polars-dtype
  `return_dtype=`) guards only the row-semantics mode; `str`/`dt` methods are admitted only with literal arguments, and
  `str.to_date`, `str.to_datetime`, `str.to_time`, and `str.strptime` additionally
  require an explicit non-empty literal `format`, because Polars otherwise infers the
  format from the data and two chunks can infer differently. Methods whose validator
  admits more than one materially distinct shape declare those shapes in
  `_ADMITTED_CALL_SHAPES` (for example `expr.replace`: `mapping`, `old_new`; the
  temporal parsers: `explicit_format_lenient`, `explicit_format_strict`; `df.select`:
  `named_column`, `selector_rooted`), and the proof
  inventory requires a chunked-equals-full proof per declared shape, comparing raised
  exception classes as well as frames. A frame-level `select` (or `select_seq`) whose
  arguments are all row-local is admitted only when it keeps its input's rows
  (`_column_lineage.column_free_select_argument`, the one rule the deploy request-row proof
  and the cardinality analysis share): one argument reads a column by its literal name (a bare
  string, positionally or as a named expression, a positional list of them, or a
  `pl.col`/horizontal-helper name inside an expression, never `*` or `^...$`), or every
  argument starts from a selector (which expands to columns of the frame's height or to
  none). Otherwise the first argument that is neither, typically a literal, is the
  blocker: it is one row whatever the input height, so written a slice at a time it would
  give one row per slice. `classify_chunk_local_polars_code(code, frame_names=...)`
  returns `ChunkLocalDecision(eligible, reason, blocking_operator, line, column)` with
  the closed reasons `eligible`, `empty_code`, `no_frame_names`, `syntax_error`,
  `unsupported_statement`, `assignment_not_frame_derived`,
  `frame_embedded_in_expression`, `unsupported_frame_method`,
  `unsupported_expression_method`, `unsupported_namespace_method`,
  `unsupported_polars_function`, `unsupported_call_shape`, `column_free_select`, and
  `unsupported_expression`; the operator is the method, function, frame, or AST node
  name that blocked the walk (for `column_free_select`, the blocking argument's source)
  and the location is its 1-based source line and column.
  The first blocking construct in source order wins: sibling children are visited by
  source position, so a dictionary value or a conditional body reports before a
  textually later key or test. `with_row_index`, forward or
  backward fills, column-derived `is_in`, categorical or Enum casts, joins, ordering,
  uniqueness, windows, group-bys, and global reductions stay rejected.
- **`_IN_FLIGHT_PROFILE_SET`** deliberately excludes `PREVIEW_EAGER` and
  `DEPLOY_LIVE` — only the batch-shaped "heavy" profiles reserve a process-wide
  in-flight memory share; interactive/low-latency paths are not throttled by
  concurrent heavy jobs.
- **Memory-pressure events are deduplicated per threshold per context instance**
  (the budget's `set[int]` of `threshold_percent` values, guarded by its lock) — each
  of the 50/75/90% thresholds fires at most once per `ExecutionMemoryBudget`, and so
  once per `ExecutionContext`, not once per checkpoint that happens to be above it.
- **A planned execution never switches to another writer's data.** Every capture
  continues from what this run wrote — its publication or its own staged artifact —
  never from a generation another run published meanwhile, and every capture is
  written by the bounded sink, never from collected batches.
- **Materialisation is a capture, never in memory.** No execution path performs an
  in-memory `.collect().lazy()` materialisation but a request of one quote, of the frames
  several nodes read (**What one quote holds**), and a run without a seed plan captures
  nothing and writes no checkpoint.
- **A capture's path is never a node id.** Captures are stored under their slot's
  identity digest, so no node-id spelling can escape or alias the store.
- **RAM estimation returns an unavailable estimate rather than guessing** when parquet
  metadata, the target row-cardinality proof, or the canonical detailed target schema is
  unavailable (for example Databricks sources or opaque row expansion). Its memory
  figures are `None` and its reason says which proof is missing; callers must treat it
  as "estimate unavailable," not "unlimited." `estimate_safe_training_rows()` uses the
  target node's proven output upper bound for training/pool sizing and user-facing row
  counts. It does not reuse the largest ancestor row count. The independent
  materialisation estimator uses the greatest intermediate bound and is admitted before
  the full-frame cache/checkpoint; a final target-row limit cannot conceal or mitigate an
  over-budget upstream join.
- **A JSON `apiInput` is sized per emitted table, not per node.** Its v2 cache is one
  parquet per emit-true table, so the node has no single `(row_count, column_count)`
  summary — but each table does, and an edge's source handle names the exact table it
  carries. Ancestor sizing therefore resolves one metadata record per source handle that
  actually feeds the target, and target-column resolution carries the arrival handle so a
  consumer — including a direct Edge Join base or join input — resolves its own table's
  columns; the per-estimate memo keys are
  `(node, handle)` accordingly. Sibling branches of the same input never inflate a
  boundary they do not feed. Layer preference (`working` then `committed`) and cache
  validity are delegated to the same reader the engine executes with, so a stale cache is
  rejected here exactly as it is at execution rather than silently sizing a boundary from
  the wrong data; an unreadable or unmatched cache still yields "estimate unavailable."
  Per-table sizing is what makes a group-by beneath an `apiInput` estimable at all,
  which is the ordinary shape of aggregating a shredded child table per quote.
- **Demand-scoped admission is proof-sensitive.** For each materialisation boundary,
  the planner inspects every relevant incoming edge. When all edge demands are exact,
  estimation uses the union of the physically required columns, including columns
  read only by grouping, filters, joins, and expressions. A cardinality-only demand
  retains one physical carrier column. If any edge is opaque, lacks exact schema, or
  cannot map a demanded column to source metadata, estimation uses the complete
  relevant source-port width. Unrelated sibling ports are never counted. Diagnostics
  record `projected_columns` or `complete_width_fallback` as the admission basis.
  JSON-port metadata first requires plausible schema metadata in a cache layer and
  only then computes the complete source-content proof needed to trust that layer.
  With no plausible cache generation, admission reports the estimate unavailable
  without hashing a source that uncached execution will immediately parse itself.
- **Cardinality-scoped admission is independently proof-sensitive.** Exact source or
  API-port row counts seed a memoised graph walk. Known row-preserving and
  row-reducing built-ins retain the incoming upper bound; scenario expansion applies
  its validated step multiplier; linear Polars code uses `RowCardinalityAnalysis`;
  and Edge Join uses its validated roles, strategy, and uniqueness contract directly.
  The estimator records both the output bound and the greatest bound reached while
  executing the materialising node. Join bounds are mathematical: Cartesian product
  for unconstrained inner/cross joins, one-side bounds when the opposite key is
  unique, left/right preservation for semi/anti and unique outer sides, and explicit
  unmatched-row terms for full joins. These formulas are not the empirical 3x
  lifecycle overhead factor, which is applied only after row count and physical row
  width are established. Fractional measured widths are multiplied as exact rational
  values and rounded upward, so very large finite join bounds neither overflow a float
  nor lose bytes through truncation. Missing row metadata, dynamic/unsupported join semantics,
  `explode`, opaque row-changing code, invalid input-name binding, or an unknown
  multi-input built-in returns `row_cardinality_unavailable:<node>:<reason>`; the
  normal materialisation-estimate-unavailable diagnostic surfaces that detail and
  refuses admission.
- **The boundary operator scales the estimate.** The planner passes the boundary
  operator it recorded for the node to
  `haute._ram_estimate::_estimate_materialisation_boundary_from_index`, which
  multiplies the rows × width × 3.0 figure by the registry's
  `materialisation_factor_basis_points` for that operator before calibration and
  the headroom comparison, and records `boundary_operator=<op>` and
  `materialisation_factor_basis_points=<n>` in the assumptions. `explode`'s
  unbounded row expansion keeps its cardinality — and therefore its estimate —
  unavailable, so it is the first admitted boundary that routinely reaches the
  unavailable-estimate contract rather than a number.
- **A declared join boundary is sized from its inputs, not its output.** A `join`
  or `join_asof` holds both ports' rows while it builds and probes; when a
  declared `1:1`, `1:m`, or `m:1` contract bounds its output by one of those
  operands, the joined rows it emits are the next node's problem, not this
  boundary's peak. The row term is therefore
  `max(operand_peak_rows, output_rows)`: for a declared join that is
  `operand_peak_rows` — the largest frame any operation in the node consumes, so
  a chained declared join is sized from the previous join's result rather than
  from the original sources — and for a many-to-many join (no `validate=`, or
  `m:m`) it is the row product, because nothing else bounds it. The
  certification lane measured a three-times fan-out join at about 1.57x the
  input-sized figure, which falsified input sizing for undeclared joins. The
  cardinality carries `depends_on_many_to_many_join`, set by the node's own
  program and inherited from every input, and the estimate carries it too. The
  width term sums each port's width once per *logical
  reference* rather than once per port (`operand_reference_counts`): a self-join,
  or a lookup table joined twice, is resident twice and is charged twice, with the
  count recorded as `boundary_resident_operand_count`. The estimate is that
  `operand_peak_rows × <referenced port widths> × 3.0 × <factor>`, where the factor
  is the maximum across the node's chained boundary operators, and the assumptions
  record both `boundary_input_rows_upper_bound=<n>` and
  `boundary_output_rows_upper_bound=<n>` so the two numbers can never be confused
  for one another. The output bound — the
  many-to-many row product for an undeclared join, the validation-bounded count
  for a declared one — still propagates to every downstream boundary, so a
  `group_by` after an undeclared `m:m` join estimates that product and inherits
  the flag. Whenever an estimate carrying `depends_on_many_to_many_join` exceeds
  the headroom, the planner does not report `materialisation_exceeds_headroom`:
  the product is the absence of an estimate, not a measured over-run. It takes
  the unavailable-estimate path with detail
  `<node_id>:join_cardinality_many_to_many` — `full-width-conservative`/`warned`
  with `proof_gap=<detail>` under a native worker cap, and the typed
  `materialisation_estimate_unavailable` rejection without one — and both
  remediations end with the advice to declare `validate='m:1'`, `'1:m'`, or
  `'1:1'` where a key side is unique. A product that fits the headroom is
  admitted as usual, since it over-estimates in the safe direction. An incoming port whose
  cardinality or width cannot be resolved keeps the whole estimate unavailable, as
  for any other boundary: a join sized from one readable port and one unreadable
  one would be an under-estimate, which is the one failure mode admission must
  never have. A cross join (`how='cross'`) with a frame whose row bound is at most
  one (a Constant, which the estimate sizes from the one-row frame it yields) cannot
  grow: it is the chain's rows with that row's columns added, bounded by the chain
  like a join on a unique key, so it is neither a cross join nor a many-to-many join
  to the planner and is estimated and admitted on every surface. Any other cross
  join is a boundary like any other join, but nobody has measured what it costs, so
  its estimate is unavailable with reason `cross_join_unmeasured`: under an active
  native worker cap it plans `full-width-conservative` with status `warned`, and
  without one it is the typed `materialisation_estimate_unavailable` rejection. Its
  row product still propagates to every downstream boundary, so a later `group_by`
  is estimated on that product and, when it does not fit, takes the same
  unavailable-estimate path as an undeclared many-to-many join.
- **A join's row bound reads only what can change its rows.** The cardinality
  reading of a Polars `join` (`_column_lineage._parse_join(..., cardinality_only=True)`)
  takes `how`, `validate`, the keys and `maintain_order`, and ignores the options
  that cannot change how many rows it returns: `coalesce`, `nulls_equal` (a
  `validate=` contract counts a null key as a key when nulls match, and Polars
  refuses a duplicated one on the unique side, so the contract's bound holds),
  `build_side`, `allow_parallel` and `force_parallel`. Column lineage reads the last
  three only: `coalesce` changes the key columns and `nulls_equal` the rows it
  proves. Any other argument is the reason `unsupported_join_option=<argument>`.
- **A deployed Data Input is sized from the files it is served from.** The deploy
  scorer serves a Data Input from its bundled snapshot parts (or its bundled
  Parquet file), not the project's source cache, and hands the planner each such
  node as `RuntimeSourceFiles` in `runtime_source_frames_by_node`, so the estimate
  reads those files' Parquet metadata, as the bundle-time dry run read the cache.

- **Estimate calibration only tightens admission.** A bounded process-local registry
  stores one basis-point multiplier per `ExecutionProfile`. On terminal metrics with
  a positive estimate and observable RSS growth, an observed/estimated ratio above
  the current multiplier ratchets that profile upward with a fixed safety margin, to
  an 80,000-basis-point (8x) cap. It never ratchets downward, never converts unavailable evidence
  into an estimate, and never keys on a graph, path, node, or column. Planning applies
  the current factor before the headroom comparison and exposes both raw/calibrated
  bytes and factor in diagnostic assumptions and aggregate telemetry. Test reset and
  snapshot seams make the state deterministic.
- **Version-1 strategy diagnostics are strictly bounded.** Boundary/reason collections
  retain at most 32 entries, provenance at most 128, and remediation/messages at most
  512 characters with deterministic truncation: entries are ordered by what names them, and
  those named alike by their content, and only what is retained is checked to be
  serialisable, as a plan can explain hundreds of columns. Missing/malformed required fields,
  unknown version-1 enums, and higher schema versions are invalid; callers may ignore
  only additive fields within version 1. When a plan contains more than one kind of
  boundary, `blocking_node_id` and `blocking_operator` identify the first boundary of
  the selected strategy kind: a `materialisation-boundary` diagnostic points at the
  admitted materialisation rather than an earlier projection boundary, while
  projection/full-width diagnostics point at the first unprojected boundary. The
  bounded `boundaries` collection reports capped, total-counted detail in
  topological order and, when truncated, retains the earliest representative of
  every boundary kind present before filling the remaining capacity. A mixed plan
  therefore cannot truncate away its only unprojected-boundary evidence.
  The additive `projection_cause` names the node that kept part of the plan full width,
  which is usually not the first boundary: a node whose own demand is concrete but that
  left an edge from a full-width parent without a demand (kind `input`, with the edge's
  rule, and `parent_node_id` when exactly one such input exists), or a full-width node
  none of whose outgoing edges lacks a demand, so its own rule and not a child made it so
  (kind `node`, with its node rule). An edge whose rule only passes the node's own
  full-width demand on (`opaque_demand`) names no cause. The furthest-downstream cause by
  topological rank (node id breaking ties) is reported with `total_count` of all causes,
  and `operation` carries the frame method the column-lineage model could not follow for
  `polars_lineage_unsupported` and `builder_post_code`. For an
  `unprojected-streaming-boundary` the remediation is written for that cause, canvas steps
  first: code Haute cannot follow is asked to refer to each column by name or move the step
  into its own node, a source whose code forces a full scan is asked to name the columns
  it reads, and any other rule points at simplifying the node or declaring its contract.
  The field is absent when nothing is full width, or when no node can be named (every
  unnarrowed edge only passes a full-width demand on, as a runtime-refined plan can leave);
  the remediation then keeps the generic wording.
- **Boundary admission is profile-independent** (every admitted materialisation
  operator, not only `group_by`):

  | Profile | Version-1 result |
  | --- | --- |
  | Every `ExecutionProfile` | `materialisation-boundary` when admission and estimate fit; `full-width-conservative` when admission is present, the estimate is unavailable, and `current_native_memory_backend()` reports an active cap; otherwise a typed rejection |

  The boundary remains a materialisation boundary inside the caller's admitted budget;
  a streaming sink or chunked consumer is not treated as proof that the operator
  itself streams. An admitted boundary's reason code is `materialisation_admitted`
  for every operator, and the diagnostic's `blocking_operator` names which one
  (`group_by`, `sort`, `unique`, `join`, `join_asof`, `top_k`, `bottom_k`,
  `reverse`, `explode`, or `over`); the remediation text names that operator too,
  so an analyst is told which call forced the boundary. `haute._execution_schemas`
  and the generated frontend contracts carry the same reason-code vocabulary.
  The executor's boundary lookups are named for the general case
  (`materialising_operators_by_node`, `materialising_operators_by_input_names`). An edge whose
  executable input name cannot be derived (a malformed apiInput edge with no frame label) is skipped
  conservatively by the classifier — an unnamed input never hides a boundary — because the node
  builder, not the planner, is the fail-loud point for that edge. The lazy executor runs the graph-aware request planner so the estimate
  is derived from the same prepared target lineage before any node executes. Every
  materialising profile requires a context with admission and positive
  memory/headroom. The ordinary admission branch additionally requires
  `MaterialisationEstimate(state=available)` satisfying
  `estimated_peak_bytes <= min(memory_limit_bytes, headroom_bytes)` (equality is
  admitted); the unavailable-estimate branch is the next bullet. Missing/non-positive
  admission yields `execution_admission_unavailable`; excess yields
  `materialisation_exceeds_headroom`, except where the estimate carries
  `depends_on_many_to_many_join`, which takes the unavailable-estimate branch
  with detail `<node_id>:join_cardinality_many_to_many` instead. There is no
  chunk/streaming fallback.
- **An unavailable estimate is warned under a native cap and rejected without one.**
  `_finalise_execution_strategy` consults
  `haute._native_memory_limit.current_native_memory_backend()`, which is set only
  while a worker's native lease is active. With an active backend the result is
  strategy `full-width-conservative`, status `warned`, boundedness `unbounded`,
  `reason_code="materialisation_estimate_unavailable_conservative"`; the projection
  plan still records the group-by as a materialisation boundary (so
  `blocking_node_id`/`blocking_operator` point at it exactly as for
  `materialisation-boundary`), `headroom_bytes` carries the reserved envelope
  `min(memory_limit_bytes, headroom_bytes)`, every estimate field
  (`estimated_peak_bytes`, `raw_estimated_peak_bytes`, calibration factor, admission
  basis) is `None`, and `assumptions` carries
  `proof_gap=<estimator detail>`, `reserved_envelope_bytes=<n>`,
  `hard_cap_backend=<cgroup|rlimit|windows_job>`, and
  `disabled_optimisations=estimate_based_admission`. The remediation (≤512 chars)
  states that the run continued under its full envelope because the estimate was
  unavailable, repeats the proof gap, and asks for readable source metadata or a
  provable rewrite of the blocking operator. The lazy executor's runtime projection
  rebuild passes the previous `full-width-conservative` strategy, reason, and
  remediation through unchanged; every other strategy is re-derived from the refined
  plan as before. Estimate calibration ignores conservative runs because they carry
  no estimate. Without an active backend the unavailable estimate is the typed
  `GroupByExecutionUnsupportedError` with `materialisation_estimate_unavailable`,
  and its remediation ends with the sentence "This surface runs without a hard
  worker memory cap, so Haute cannot run the plan conservatively here." In both
  outcomes the estimator's own reason (its `<node>:<reason>` detail, such as
  `source_row_count_unavailable`, `target_schema_unavailable`,
  `cross_join_unmeasured`, `unsupported_join_option=<argument>`, or the planner's
  own `join_cardinality_many_to_many`) is retained. A gap that readable source
  metadata cannot close has its own remedy, chosen in one place
  (`execution._estimate_gap_remedy`, by the detail's final reason): it ends the
  remediation in place of the "Provide readable source/schema metadata" sentence. A
  `join_cardinality_many_to_many` detail advises declaring `validate='m:1'`, `'1:m'`,
  or `'1:1'` where a key side is unique; `cross_join_unmeasured` says a cross join's
  memory cannot be estimated when both sides may hold more than one row, and to cross
  with a one-row input such as a Constant, use an Edge Join set to Cross, or run on a
  surface with a hard memory cap; `unsupported_join_option=<argument>` names the
  argument, and says to drop it or run on a surface with a hard memory cap. The
  deploy's refusals name the boundary's operator and node, never a group-by. The
  estimator already knows which node it could not measure and why; discarding that
  left an analyst with "provide readable metadata" and no way to tell an unreadable
  file from an unsummarisable source shape.
- **Runtime sources participate in group-by admission.** When an execution surface
  replaces graph inputs with in-memory frames, as deploy scoring does, the planner uses
  those exact frames as request-local source metadata for row cardinality, schema, and
  expanded variable-width sizing. Replaced inputs are not estimated from their persisted
  path configuration. Static inputs in the same graph continue to use their ordinary
  source metadata.
- **API Input ports are estimated from their published tables.** Automatic preparation
  publishes every emitting table before strategy planning, so a JSON API-input port's
  footer metadata is read from the parts of the generation the execution will lease
  (`_ram_estimate._json_api_input_port_metadata`); a table with no generation leaves its
  estimate unavailable, and a rebuilt table is read afresh through its new generation.
- **No boundary operator is chunk-local.** Aggregating, sorting, de-duplicating,
  joining, or taking a top-k per slice all differ from the global result, so the
  chunk-local allowlist excludes every registered materialisation-boundary frame method;
  an input-sliced write is therefore never taken through a global operation, which runs
  once under admission.
- **Context ownership follows materialisation lifetime.** Top-level helpers that own the
  complete materialising operation, including the compatibility `write_data_output`
  entry point, optimiser estimate route, and assistant column profiler, create and release
  an admitted context when the caller did not provide one. Helpers that return uncollected
  lazy frames continue to require a caller-owned context whose admission outlives
  collection.
- **Schema-only planning is orthogonal to group-by admission.**
  `execute_lazy_graph(..., schema_only=True)` and
  `plan_prepared_execution_strategy(..., schema_only=True)` declare that the caller
  reads `collect_schema()` and never collects a frame or invokes a sink. The gate
  above bounds peak memory *during materialisation*; a schema-only plan materialises
  nothing, so the whole gate — admission and estimate — is not
  evaluated, no materialisation boundary is inserted, and the ordinary derived
  strategy stands. The declaration relaxes nothing else: contract resolution,
  projection, and every other planning rule are unchanged, and the flag is honoured
  only for this gate. It exists because a caller that only resolves schemas would
  otherwise be refused for an operator it never runs — which made every
  aggregation invisible to the assistant's schema and dry-run boundaries.
- **Node builders receive the schema-only declaration.** `execute_lazy_graph`
  forwards its `schema_only` value to every builder through
  `NodeBuildContext.schema_only`, so a builder that would otherwise materialise
  while the graph is being built honours it. DATA_INPUT passes its node id when the read is
  schema-only to `resolve_data_input(..., schema_tier_node=...)`, which reaches the inferred schema tier
  only while an `_input_providers.recording_schema_tiers()` collector is active
  (the assistant's plan verification); the builder records each inferred input under
  its node id. API_INPUT passes the same through
  `resolve_api_input_from_config(..., read_snapshots=True, schema_tier_node=...)`
  to `load_v2_api_source`, which reaches the IO layer's declared schema tier for a table
  with no snapshot under the same collector and records it by node id and table label. Without a collector a missing snapshot keeps its `input_snapshot_missing`
  rejection, so a caller that cannot report the weaker tier (the GLM training column
  check) never validates against an inferred schema. There are two builders that would
  otherwise materialise.
  MODEL_SCORE passes it to `ModelScorer(schema_only=...)`, and `_run_score_pipeline`
  then scores through the lazy row-local scan (`_score_row_local_scan`), never the
  batched path, which sinks and scores the whole input at build time; the scan
  reads no input row until collected, and resolves output dtypes from declared model
  metadata or a one-row probe. OUTPUT:
  under the declaration `assemble_output_from_config` returns
  `pl.LazyFrame(schema=output_document_schema(source_schemas, mapping))` and the
  document is never assembled. `output_document_schema` is the **single schema
  authority** — the collected path declares that same schema over the assembled
  document instead of inferring it — so a schema-only execution and a collected
  execution report the identical OUTPUT schema by construction. OUTPUT dtypes come
  from `output_document_schema`, not Python inference: an all-null column keeps
  its source dtype rather than becoming `Null`, a narrow integer is not widened,
  and an empty document keeps the typed schema instead of reporting no columns
  at all.
  Rendering is unaffected, because `render_output_document` prunes the null
  padding a declared uniform schema introduces. A referenced source port or
  column that no incoming frame provides, and two entries mapping one output
  path from source columns of different dtypes, are
  `OutputMappingSchemaError` rejections.
- **Sampler and cleanup machinery is stable.** Windows RSS bindings initialize once
  per sampler-factory identity under concurrency, reset explicitly, and reinitialize
  after a factory change. Eager diamonds share one producer-side cached `LazyFrame`.
  Timings are milliseconds. Production code has no fault-injection points; tests fail
  or observe an execution at its checkpoints through `tests/_execution_faults.py`.
  Cleanup runs
  callbacks in reverse registration order and releases admission once; preserving a
  genuinely propagating primary exception is an explicit opt-in.
- **Terminal telemetry is opt-in and redacted.** `HAUTE_EXECUTION_TELEMETRY` is a
  strict boolean validated/warmed at startup and defaults false. One terminal event
  has at most 48 allow-listed scalar attributes and 128-character string values; it
  excludes identifiers, paths, columns, plans, user data, messages, and exception
  text. Overflow drops/logs the event rather than truncating the allow-list, and
  assembly/sink failures cannot alter execution status. New efficiency counters are
  additive: the existing V1 RSS, truncation, strategy, admission, streamability, and
  width-state attributes remain present.
- **Efficiency evidence carries only counters something records.** `ExecutionContext`
  counts direct cache fallbacks (a standalone JSON/XML shred that bypassed the input-snapshot
  store); every metrics payload carries that count as `cache_direct_fallbacks`, required on
  both the backend response model and the frontend guard, plus aggregate
  requested/scanned widths and estimate calibration. No payload carries a field that is
  always null or zero: there are no cache-proof hit/miss counters, no payload-level bytes
  read, and no per-stage row, byte or column counters. A width total is emitted only
  when that width is known for every recorded node; partial evidence remains `null`
  rather than looking like a deceptively narrow complete total. They never include cache paths,
  source identities, column names, graph ids, or exception messages.

- **The projected root frame never loses rows the full frame keeps.** Polars 2 keeps a
  frame's height when `drop` removes its last column, but a `select`, an aggregation or an
  `unpivot` left with no output column has no rows, and so does the projection itself, which
  is a `select`. A demand that names only generated columns (`select(pl.len())`, a
  `with_row_index` column, a literal projection) therefore needs a carrier column at the
  root, and so does a projected program whose `select`, aggregate or `unpivot` would be left
  with no column where the full one has some; a program that only drops the demanded columns
  (`drop_nulls(['a']).drop('a')...with_row_index()`) keeps its rows without one.
  `analyze_polars_lineage` re-evaluates the program over the projected root schema
  (`_ensure_root_carrier`) and, at the first such row-emptying step where the full frame still
  has columns but the projected frame has none, adds the first root column present in the
  full frame at that step, in sorted order, repeating until no row-emptying step is empty; a
  projected program that cannot be evaluated at all is reported unsupported
  (`carrier_unresolvable`). Demanding an extra column never changes a result, so the rule
  only widens. Without the root input's schema no carrier can be chosen, and none is needed:
  an empty demand is carried into the program by the one column the edge or scan keeps for
  it, a `drop` of every column, whichever it names, keeps the frame's height, and a
  row-emptying step names the same outputs narrowed or not, since a selector over an unknown
  schema has already failed the analysis. A Polars node whose parent schema is unknown,
  builder post-code (always analysed without a schema), External File code, and Data Input
  post-load code (planned without its scan's schema) are therefore narrowed like any other
  code. Other inputs keep an exact empty
  demand: an unused port has no rows to carry, and the runtime join path (`_execute_lazy.py`)
  keeps its own carrier for an empty-demand edge. Pinned by `tests/test_column_lineage.py`
  (including the drop-everything program the property test falsified) and the
  projected-versus-full property tests in `tests/test_column_lineage_properties.py`.
- **Canonical execution interfaces.** Under the
  [canonical-only format policy](../README.md#canonical-only-format-policy),
  maintained execution call sites use the current typed planner, admission, runtime-input, and
  diagnostic result objects directly. No private compatibility wrappers, tuple projections, or
  test-only call shapes remain; tests exercise the maintained interfaces.

## Error handling

- A submodel occurrence (`submodel`) or port (`submodelPort`) that reaches a builder raises
  `ExecutionError` naming it (`_builders._build_submodel`, `_build_submodel_port`). Every
  executor expands the occurrences first (`flatten_graph`); passing a placeholder's input
  through would answer without the submodel's nodes. Neither type is in
  `src/haute/_node_specs.py::PASS_THROUGH_NODE_TYPES`, so a cache plan never routes around one unbuilt.
- Every `HauteError` and `HauteValidationError` survives a process boundary: both bases
  pickle through `restore_exception` (`_validation_error.py`), which restores `args` and the
  instance attributes without calling `__init__`, so an error whose `__init__` takes
  keyword-only fields (`LiveSwitchScenarioError`, `NodeConfigError`, `ConfigSettingError`)
  reaches the parent of an interactive worker or a spawned evaluation case intact.
- `PreambleError` (`haute.errors`, extends `ExecutionError`) — preamble compile/exec
  failure with stable public code `preamble_failed` and optional public
  `source_line`. Its line is the innermost frame of the project's own code: a frame of the
  `utility` package the project bound (`_project_imports.is_bound_utility_file`, by the
  package's location, never a path substring) is reported as "Error in <file> line N",
  else the innermost `PREAMBLE_FILENAME` frame as "Preamble line N". A library frame is
  neither, wherever the project folder is, and code a library generates (a dataclass's
  `__init__`, compiled as `<string>`) is never taken for the preamble. Interactive preview catches it inside `_eager_execute` and fails
  only the nodes that run code with it, never running them, rather than aborting the
  whole preview; a Source Switch runs no code and is unaffected. Every non-preview
  profile propagates it through the shared HTTP/job contract-error adapter.
- `PreviewProjectionError` (`executor.py`, extends `HauteValidationError`, a
  `ValueError` subclass) — a requested
  preview-column projection references columns not present on the target frame.
- `SnapshotPlanInputsChangedError` (`haute.errors`, extends `ExecutionError`) — a
  planned execution's inputs moved between plan resolution and its sources being bound.
  Public code `snapshot_plan_inputs_changed` with `target_node_id`, adapted to
  422 / `contract_error` like every public contract error; the run is started again.
- `SnapshotCorruptError` (`haute.errors`, extends `ExecutionError`) — a node's cached data is
  unreadable. Raised where the node is known, which the store is not: plan resolution
  (`_Resolver.latest_for`) and the capture publication branch both translate the store's
  `SourceCacheCorruptError`, which reports against an identity. Public code `snapshot_corrupt`
  with `node_id` and `node_label`, adapted to 422 / `contract_error`; the message names the
  node and both remedies, so the frontend's existing authored-message path shows it with no
  code of its own. A corrupt generation is still reported rather than repaired: only an
  explicit build replaces one.
- `SeedPlanExpiredError` (`haute.errors`, extends `ExecutionError`) — a listed seed plan
  names a generation that is gone or a point whose identity the graph no longer produces.
  Public code `preview_seed_plan_expired` with `node_id`, adapted to 409; the preview it
  came from is refreshed.
- `CycleError` (`_topo.py`, extends `HauteError`) — raised from `topo_sort_ids` on a
  cyclic graph, listing every participating node.
- `UnknownEdgeEndpointError` (`_topo.py`, extends `HauteError`) — strict topology
  input contains an edge whose source or target is absent from `node_ids`. It carries
  deterministic `unknown_node_ids` and dropped-edge evidence.
- `ContractMismatchError` (`haute.errors`, extends `HauteError`) — raised by
  missing input/output columns and checkpoint/eager projection mismatches in
  `_execute_lazy.py` and the graph walker;
  it is re-raised with `SchemaMismatchError` even while a preview records node failures.
  The boundary checks (`_assert_inputs_satisfy_contract`,
  `_assert_outputs_satisfy_contract`) raise its subclass `ContractColumnsMissingError`,
  whose context keeps `node_id` and every missing column (sorted, as `missing`) for
  callers, while its rendered text, which a preview shows as it is, is the message and
  the node id only. The message names the node by its quoted label and at most five
  missing columns (then "and N more"). The input side reads `'<label>' needs the
  column 'x', which is not in its input.` (or `… but its input has no columns.` when
  the upstream frame has none) and adds `Its input has a similar column: 'y'.` for a
  close spelling match; the output side reads `'<label>' did not create the column 'x',
  which its contract says it outputs.` Neither lists the frame's other columns.
- `SchemaMismatchError` (`haute.errors`, extends `HauteError`) — raised for a
  simple inferred join whose parent key dtypes differ. It propagates on lazy,
  fail-fast eager, and swallow-mode eager calls through the same explicit branch
  as `ContractMismatchError`. The preview HTTP adapter catches either mismatch
  and returns the same target-node error response.
- `ContractResolutionError` (`haute.errors`, extends `ExecutionError`) — strict
  profiled and unprofiled execution could not resolve a node contract. It carries
  public code `contract_resolution_failed` and stable `node_id`, `node_type`, and
  `failure_kind` fields; only `PREVIEW_EAGER` may degrade supported boundary failures
  to an opaque contract.
- `GroupByExecutionUnsupportedError` (`haute.errors`, extends
  `BoundedMemoryUnsupportedError`) — a group-by cannot meet the active execution
  admission/memory contract. Its public payload names the node, operator, profile,
  stable reason/remediation, and any available estimate/headroom.
- `LiveSwitchScenarioError` (`haute.errors`, extends `ExecutionError`) — a configured
  live-switch scenario does not map to an available input. It carries a stable public
  code and named scenario/input fields instead of falling through to a generic
  selection error.
- `ExecutionCancelledError`/`ExecutionMemoryLimitExceededError`
  (`_execution_context.py`) — raised from `ExecutionContext.checkpoint()`/`stage()`;
  the latter carries `to_payload()` for route-layer serialisation and distinguishes
  `reason="rss_exceeds_memory_limit"` and `"process_rss_limit_exceeded"` from
  `"memory_sampler_unavailable"`. A sampler that becomes unavailable mid-run therefore
  fails loudly rather than silently disabling the remaining memory budget.
- `ExecutionAdmissionError` (`_execution_admission.py`, extends `MemoryError`) —
  raised before a bounded operation starts (the RSS sampler returned `None`, RSS has
  no positive headroom below a configured process cap, or the in-flight budget is
  exhausted);
  carries `to_payload()` with the same shape family as the mid-run variant. An
  in-flight refusal additionally carries `in_flight_reserved_bytes`,
  `in_flight_limit_bytes`, and `in_flight_operations`: the reservations held at the
  moment of refusal as `<profile>:<operation>` labels, deduplicated, sorted by code
  point, and truncated to the first `_MAX_REPORTED_IN_FLIGHT_OPERATIONS` (8) labels
  while the byte totals stay exact over every holder. The user-facing message names
  those labels ("reserved by ...") so a refusal identifies the work it lost to.
- `RuntimeError` from admission configuration — raised before context creation for
  an unknown `HAUTE_EXECUTION_MEMORY_POLICY`, a malformed/non-positive explicit
  memory or RSS limit, or a non-positive RAM sample.
  Each numeric environment candidate is read once through `_env.optional_int_env`
  before its byte/megabyte multiplier is applied, so a concurrent environment
  mutation cannot race a presence check against a second read.
- `PipelineSettingsError` (`_pipeline_settings.py`, extends `ValueError`) — the
  pipeline settings file is unreadable, is not a JSON object, names an unknown key, or
  holds an invalid value. The message names `.haute/pipeline-settings.json` and the key
  ("`.haute/pipeline-settings.json`: preview_memory_gb must be a number greater than 0").
  Raised by every read, so admission refuses before context creation and every time
  limit, caching and cache-size consumer stops with it; the server's exception handler
  answers 409 with the message as `detail`, and a job records it as its error.
- `WorkerError` hierarchy (`_worker_isolation.py`) —
  `WorkerStartError` (process failed to start), `WorkerRemoteError`
  (child raised a Python exception; carries `remote_type`/`remote_message`/
  `remote_traceback` and `is_memory`, the child's own `isinstance(exc, MemoryError)`.
  `remote_failure_terminal_reason` is the one rule the one-shot, pool and dedicated
  parents apply, and the protocol child applies the same `isinstance`: a
  `NativeMemoryLimit*` type is `contract_error`, a `MemoryError` of any name
  (`ExecutionAdmissionError`, `ExecutionMemoryLimitExceededError`) `memory_limited`,
  anything else `error`; an exception caused by a path Windows refused for its length is
  reported as the `PathTooLongError` behind it, with the original traceback, see
  [io-layer](../io-layer/low-level.md)), `WorkerCrashedError` (child exited without a result;
  reclassified to `terminal_reason="memory_limited"` when the exit code looks like
  `SIGKILL`/`SIGABRT`, or the Windows fail-fast status `0xC0000409` (exit code
  `3221226505`), under a configured cap. `SIGABRT` is deliberately kept in
  the set — under `RLIMIT_AS` a native allocator that cannot allocate raises
  `bad_alloc` and aborts, so `SIGABRT` is the cap's primary out-of-memory
  signature and `SIGKILL`-only would misroute exactly the failures the cap
  exists to catch. `0xC0000409` is its Windows counterpart: a native allocation
  that the Job Object cap (or an exhausted commit limit) refuses aborts through
  the fail-fast path — Polars prints `memory allocation of N bytes failed` and
  exits with it — while Python-level allocations raise `MemoryError` instead.
  `0xC00000FD` (`STATUS_STACK_OVERFLOW`, exit code `3221225725`) is in the set too: a
  thread whose next stack page the Job Object cap refuses to commit dies with it rather
  than with an allocation failure (a 10M-row preview join capture ended this way), and a
  genuine deep-recursion overflow under a cap reads the same, which the hedged wording
  accepts.
  The residual misdiagnosis vector (a native assertion, panic, or heap-corruption
  abort under a cap, which exit with the same status) is accepted because the
  wording hedges and the exit code is preserved. The message is parent-authored user-facing
  wording, since a crashed child left no payload to curate: a hedged
  may-have-run-out-of-memory phrasing for the reclassified case (the exit-code
  heuristic is indicative, not proof), an unexpected-stop phrasing otherwise,
  each carrying the exit code when available; the code also stays on the
  exception's `exitcode` attribute), `WorkerTimeoutError` (parent
  terminated a child that exceeded its timeout; its message is likewise
  parent-authored user-facing wording — a stopped-after-its-time-limit phrasing
  naming the limit, which also stays on `timeout_seconds`),
  `WorkerStoppedError` (parent-requested stop; raises `ValueError` if
  constructed with `terminal_reason="completed"`, which is not a valid stop reason),
  `WorkerMemoryLimitUnsupportedError` (neither a usable address-space cap nor
  observable child RSS is available for a required limit),
  `WorkerTerminationError` (the child remained alive after terminate
  and kill attempts).
- Other generic `ValueError`/`TypeError`/`RuntimeError` are used for internal-invariant
  violations that should never occur given the calling contract (e.g. a node
  returning a non-Polars-frame type, a seed plan resolved for a different execution, a
  missing sink output path) — these are not part of the
  typed-error surface external callers are expected to catch by type.

## Testing

- **A worker that died idle** — `tests/test_interactive_worker_pool.py::test_a_worker_that_died_idle_is_replaced_whatever_the_next_request_s_size`
  kills the idle worker of a real pool and sends a 4 kB and a 200 kB request: each is
  answered `WorkerRestartedError` (503 `worker_restarted`) within its time limit, the next
  request runs on the new worker and the pool closes;
  `test_a_dead_worker_s_unsent_request_does_not_hold_its_replacement` puts a 200 kB
  request to a dead worker and replaces its slot within a bound.

- **Replaced column width** — `tests/test_ram_estimate.py::TestWidthsFollowTheLineage::test_a_column_replaced_under_its_own_name_is_sized_as_what_it_reads`:
  a column selected from a 4,097-byte `description` under the name of a three-byte
  `risk_text`, and under a new name, both give a distinct step at least 4,097 bytes a row.

- **Join options and one-row cross joins** — `tests/test_column_lineage.py` holds the
  row bound of a join carrying each option that cannot change its rows, column lineage
  still refusing `coalesce` and `nulls_equal`, and an unknown argument named in its
  reason. `tests/test_run_parity.py::test_a_join_option_polars_accepts_answers_every_way`
  holds a Transform joining a lookup with each such option to one answer from the
  editor's preview, a trace, `haute run`, plain Python, the dry run and the deployed
  service (a full join at the node); `test_a_transform_crossing_a_constant_answers_every_way`
  the Constant page's example the same way; and
  `test_an_unmeasured_boundary_is_refused_without_a_cap` a cross join of two many-row
  inputs refused every uncapped way in one message naming the node, the join and the
  remedies. `tests/test_polars_backend_strategy_contract.py::test_a_gap_metadata_cannot_close_is_refused_with_what_works_instead`
  holds each gap's remedy in place of the metadata sentence.

- **Preamble failure lines** — `tests/test_executor.py::TestCompilePreamble`: in a project
  folder named `utility-pricing`, a preamble line failing inside a library is reported as
  that preamble line and a failure inside the real `utility` module at the module's line;
  a dataclass's generated `__init__` failing is reported at the preamble line that called
  it; and node code calling a failing preamble helper records the node code's own line.

- **Batch source** — `tests/test_executor.py::TestBatchSource` holds `batch_source`: a named
  source is taken whatever the switches map; under `live` the one non-live source, or
  `"batch"`, is taken; several are refused by `BatchSourceAmbiguousError` naming them.
  `TestExecuteSink::test_a_write_takes_the_chosen_source_among_several` writes the backtest
  rows under `backtest` and refuses a write under `live` before anything is written, and
  `tests/test_optimiser_routes_real_library.py::TestSolveResultContract::test_a_solve_runs_on_the_chosen_source_among_several`
  holds the same through `POST /api/optimiser/solve`, with the solve's recorded `data_source`.

- `tests/test_executable_names.py::test_execution_preserves_swapped_logical_input_bindings`
  checks the rows read through two swapped logical input names after ordinary
  input mappings have been resolved into edge order.

- **`tests/test_row_order_parity.py`** — a pipeline with an ordered Edge Join, a Join step
  and a Sort rows with ties over Parquet scans gives the same rows in the same order from a
  preview, `Pipeline.run`, `Pipeline.score`, a Data Output write and the deploy scorer on
  each of 20 runs, equal to the stable order computed in Python (the same graph with an
  unordered Edge Join fails it); an unpivot gives the same rows as a set on every run.
- **`tests/test_preview_snapshot_seeding.py`** — the eager engine under a preview plan: a
  seeded node builds nothing at or above it; a capture under a row limit holds the full
  output and the limited rows are read from it; the limit-boundary filter and sum over a
  seed; a superseded capture continues from its own artifact and is reported — both
  with the sources removed once the capture returns, so nothing below can recompute it; a
  filter and a rename capture nothing; a join below a row-limited Model Score captures
  every scored row; a store failure while capturing propagates while a node's own failure
  while captured stays that node's error; a pass-through reads only its selected edge,
  including an Optimiser selecting its second input; a capture widens a narrower
  generation to the negotiated columns while the target — below it, or the captured node
  itself — collects only its own demand, also when every node is collected without a limit;
  and an API-input port loads the negotiated demand even when the caller's strategy was
  planned narrower. Three cover the diagnostic's scope: a preview seeded at a fan-in join
  reports no boundary at the sources above it, a seed's unprovable edge carries no demand to
  a parent a sibling branch does read, and a materialisation the preview runs below a seed is
  still reported. Through the preview route it covers the acceptance scenarios: a first
  preview capturing the join and returning an unadmitted preview's rows, a second preview
  below it seeding and building no source, a join target, a training run seeding the
  preview's capture, a refreshed join missing the cache, a stale join recaptured, a clear
  never serving the cached response, corruption and a permission error on
  a listed generation propagating from a cache hit without executing, an input changed
  after a capture storing nothing, an input changed after the re-check keying the entry
  by the inputs executed, a post-capture plan naming an unread generation storing
  nothing, a partial hit under captures executing as a miss (as every partial hit does,
  reporting the generations of the plan it ran under), a killed worker's capture staging
  removed, the
  preview-inputs endpoint listing only what the seeded execution reads and never an
  unused unbuildable input, the key of a preview seeding nothing equalling one without a
  plan, a cached entry listing a cleared generation not being current, an Edge Join that
  selects and renames its columns computed again — as target or above one — with its
  columns before that shaping, and a requested column the target no longer produces
  refused with the same 400 as without a plan. Previews of an explode node and of a
  row-limited map_elements node capture nothing and record no skips, with the callback
  executed exactly row_limit times, while a join node is still captured.
- **`tests/test_snapshot_seeding.py`** — planned lazy executions: a re-run seeding the
  first run's capture builds nothing upstream and returns an equal frame; disjoint demand
  publishes one widened generation; a narrow upstream snapshot is not seeded and is
  widened in the same run; when publication is superseded a shuffled join is
  computed once and read back from its staged artifact; both paused-run diamonds (a
  seeded `A` refreshed, and an uncaptured random `A`) keep run 1 on its own data; recorded
  dependency closures include a seed's own dependencies; an empty demand keeps its row
  count seeded and cold; a batch Model Score publishes its scored file without a second
  write, a re-run seeding it makes no scoring calls, one with post-processing code or a
  rename is sunk after it, and a superseded publication keeps the scored file; a two-input
  modelling node never builds its unselected branch; a
  pass-through returns the selected API-input port; best-effort and strict missing
  columns; a corrupt latest generation fails the run naming the node; inputs changed before
  collection, and before publication, both stop the run, the second leaving an earlier
  capture published under the identity it was computed for; the metrics payload; and plan exclusivity and matching. A bounded
  run over a cheap consumed segment reads it directly, captures nothing with skip
  `cheap_segment`, and a second identical run recomputes it with an equal result. A captured
  chunk-local node writes `input_sliced` across more than one slice. In the recipe map, a
  pass-through whose parent is a chunk-local filter node composes the parent recipe forward with
  sliceable input and writes `input_sliced` across more than one slice matching native output; a
  shaped pass-through composes its column selection and renames forward and writes the selected
  subset under the new names in configured order; a pass-through chained over a pass-through
  parent composes across two hops with sliceable scan input; a pass-through whose parent's recipe
  was rejected gets an entry with no function carrying the parent's reason and blocking operator;
  a pass-through whose parent has no recipe gets no entry; a pass-through with multiple incoming
  edges follows `pass_through_selected_edge` with the selected parent's schema; and a parent whose
  output was replaced by a capture refuses the link proof and gets no entry for its pass-through
  child. A captured node whose code the classifier rejects writes `native` with that decision's
  reason and blocking operator, and a captured two-input node gets no recipe and records no
  classifier reason.
- `tests/test_node_snapshot_retention.py` (`test_publication_reads_no_part_in_full_after_writing_it`),
  `tests/test_model_scorer.py` (`test_prewritten_scored_generation_carries_a_digest_per_part`), and
  `tests/test_node_data_routes.py` (`test_explicit_build_publishes_with_write_time_digests`) verify
  that captured node outputs, prewritten model scoring outputs, and explicit node-data builds publish
  with write-time xxh64 digests without re-reading parts in full.
  `tests/test_snapshot_seeding.py` (`test_a_bounded_run_publishes_its_capture_without_rehashing_it`,
  `test_a_scored_capture_publishes_the_scorer_s_own_digest`) verifies that bounded run captures
  and prewritten scored captures publish without rehashing parts.
- `tests/test_polars_steps_expressions.py::test_generated_reshaping_code_stays_inside_the_lineage_model` — the step renderer's dtype selectors, pivot lowering, unpivot and nested windows are shapes the lineage and cardinality models prove (dtype selectors only with an upstream dtype schema).
- `tests/test_polars_steps_execution.py::test_executor_runs_every_step_kind` and `test_incomplete_steps_fail_at_run_time_naming_the_step` — every low-code step kind executes through `execute_graph` from its materialised code, and unrenderable or unknown-input steps raise the incomplete-transform error with the step number (`_builders._build_transform`).
- `tests/test_polars_steps_execution.py::test_a_plan_error_is_located_on_the_step_that_caused_it`, `test_the_step_locator_resolves_the_whole_plan_before_any_prefix`, `test_a_strict_cast_data_error_keeps_no_line`, `test_a_free_code_step_keeps_the_failure_unlocated`, `test_a_data_input_step_failure_stays_unlocated` and `test_a_successful_stepped_run_replays_nothing` — a stepped transform whose filter names a missing column fails through `execute_graph` with the message it reports without the locator and an error line at the first line of that filter's multi-line range; the locator returns no line and renders no prefix when the full plan resolves (a strict cast), and names the failing step's first line otherwise; a strict-cast data error, a transform with a `free_code` step and a Data Input whose steps name a missing column report no line and render or execute no prefix; and a successful run executes only the node's own code once, counted by spies on `_builders.render_polars_steps` and `_builders._exec_user_code`.
- `tests/test_polars_steps_frame_starts.py::test_data_input_steps_execute_and_round_trip` and `test_data_input_incomplete_steps_fail_on_every_path` — a stepped Data Input applies its frame-mode steps to the opened snapshot through `execute_graph`, and an unrenderable or input-referencing list raises the `INCOMPLETE_STEPS_MESSAGE` error with the step number from `_builders._build_data_input` and from the deploy scorer's `_reject_incomplete_stepped_nodes` guard alike (`_builders.stepped_code_problem`, shared by both).
- `tests/test_polars_steps_frame_starts.py::test_external_file_steps_reach_the_other_inputs_and_obj`, `test_rating_step_steps_execute_and_round_trip`, `test_scenario_expander_steps_execute_and_round_trip`, `test_model_score_steps_round_trip_and_fail_before_any_model_loads` and `test_recovery_and_save_report_incomplete_steps_on_every_surface` — the External File, Rating Step, Scenario Expander and Model Score builders apply the same guard (an External File's steps may join its other inputs and its free code reaches `obj`; a Model Score's column contract treats a nonempty step list as opaque so an incomplete list is refused by the builder rather than by a model lookup; an empty list retains ordinary model feature demand), the deploy scorer rejects an incomplete stepped node in `_reject_incomplete_stepped_nodes` before `_attach_bundled_model_contract_inputs` loads any model, and the recovery validator and the save warning name the failing step on every surface.
- `tests/performance/test_polars_scale_scenario.py` — bounded Polars join/training projection scale generation, modelling-menu demand propagation, and CI-small execution-profile smoke contracts.
- `tests/performance/test_spilling_memory.py` and `tests/performance/test_malloc_trim_memory.py` — measurements that decide a memory policy and assert none of their figures, marked `perf_evidence` as well as `perf`, so the Performance workflow runs them and the pull-request perf job leaves them out. The spilling test measures `sort`, `unique`, `group_by`, `join` and `over` through the certification lane's probe, three fresh processes each with spilling off as every Haute process runs and three at each of two budgets set from that mean incremental peak (a half and a quarter, at least 32 MB; the probe's `--spill-budget-mb` reloads Polars' settings through `pl.Config.load` and samples its own spill folder), and records each mean peak, its ratio to spilling off, the time ratio, the most it held on disk and, per budget, whether no peak rose more than 5% and whether one fell at least 20%. The trim test builds, frees and collects three kinds of allocation in fresh processes (`tests/performance/_malloc_trim_probe.py`: a Polars frame, 64 KiB NumPy arrays below glibc's mmap threshold, Python objects; about 256 MiB each) and records the resident set after the release and after `_malloc_trim`.
- `tests/performance/test_execution_engine_certification.py` — isolated projected-versus-full wide-Parquet RSS comparison, published API Input table projection and direct-JSONL checkpoint evidence, a fresh-interpreter restart certificate that reads a published table after its source is removed, telemetry privacy, and `test_global_operation_memory_policies_match_the_registry`, which measures every global operation's incremental peak RSS in a fresh process through `tests/performance/_operation_memory_probe.py` and `bounded_sink` and certifies it against the policy read from `haute._polars_operations::operation` at runtime. Its 1.5M-row fact fixture and 375k-row dimension table are written with 25,000-row row groups — 60 row groups, more than any host's thread count — so parallel Parquet decoding cannot hold the whole file resident and the control measures streaming rather than the reader. Four controls are measured in the same run: `scan` (full-width passthrough sink), `scan_head` (a 1000-row sink), `scan_narrow` (a dense two-column sink) and `scan_gaps` (the same two columns where one is nullable and carries the gap runs). A control matches the operation's input columns *and* their nullability: a dense two-column scan under-represents the validity-bitmap and gap-handling cost of the same read, so measuring a nullable-column operator against it charges the operator for a read cost the control never paid. That is a correctness requirement for the comparison, not an allowance -- `interpolate` reads the nullable gap column and is therefore floored by `scan_gaps`, while a dense narrow plan keeps `scan_narrow`. Every `streaming` or `row_local` policy is bound by its matched passthrough control -- incremental peak <= 1.3x -- because a streaming pipeline can never need more than the passthrough pipeline over the same input (decode buffers plus output buffers, and a reducing operator's output buffers are smaller); a wide plan is bound by `scan` however few rows it emits, since its output size does not change what it must read. This is the safety-critical direction, since an operator wrongly recorded as streaming is one the planner never admits. `scan_head` is used only as the matched floor for a reducing boundary operator's witness. A `materialisation_boundary` policy is certified against the planner instead of a ratio: the same fixture is planned as a `dataInput` -> `polars` graph through `plan_execution_strategy` under an ample admission, and the admission estimate must bound the observed peak. The join graph declares `validate='m:1'` because that is the practice the product asks of an analyst and because it keeps the bound this join propagates downstream realistic; the join's own estimate is sized from its input ports and does not depend on the declaration. The join probe executes that same `validate='m:1'` code, so the measurement and the estimate describe one plan rather than two. Because a *declared* join estimate is sized from its largest operand, the lane also measures `join_fanout` -- `fact.join(multi, on='key', how='inner')` against an `operation-multi.parquet` fixture holding three rows per dimension key, so the output is three times the fact rows -- as a variant of `join` against the `scan` control. That measurement is what falsified input sizing for undeclared joins (about 1.57x the input-sized figure), so `join_fanout` is certified through the planner's policy rather than against a number: planned under `native_memory_backend_scope("rlimit")` it must be `warned`/`full-width-conservative` with `proof_gap=op:join_cardinality_many_to_many`, and planned without a cap it must raise `materialisation_estimate_unavailable` naming that detail. Only the rows check and those two policy checks are asserted; the evidence payload still records its `rows_out` against the expected 3x, the incremental peak, and `exceeds_declared_join_estimate` -- whether the observed fan-out peak is above the declared `join` case's estimate. Being a variant rather than a registry name, it carries no does-not-stream witness. A fan-in Polars node also carries the declared per-parent contract production requires. `explode` is certified as the typed unavailable-estimate rejection instead, its expansion being unbounded. `sort`, `unique`, `join`, and `explode` additionally carry a does-not-stream witness at 1.25x their matched floor. Two boundaries cannot be witnessed by their own wide-frame measurement and each names the variant that does show its state: `over` is dominated by the passthrough's own buffers on a 12-column frame, so the `over_narrow` probe must exceed the 1.3x streaming ceiling against `scan_narrow`, where its partition state dominates (Polars 2.0 measures about 1.44x); and `join_asof` buffers its right (lookup) port and streams its left, so the wide-left case sits near the floor and the `join_asof_big_right` probe (`dim.join_asof(fact, ...)`, the large frame in the buffered position) must reach 1.25x `scan_head` — the wide case still certifies the estimate and the operator factor. `group_by`, `top_k`, `bottom_k`, and `reverse` are boundaries by construction or conservatism and carry no witness. The lane is registry-complete rather than a hand-kept list: for each receiver it asserts that every name `measured_operation_names` returns has a plan in the probe, so a new measured entry without a measurement fails here. Probe names are receiver-qualified where a name exists on both receivers: `shift` is the frame probe (`fact.shift(1)`), while `shift_expr`, `diff_expr`, and `pct_change_expr` add a lag, difference, or percentage-change column of `v1` to the full-width fact (`with_columns(...alias(...))`) and certify the expression entries, so a frame measurement can never stand in for an expression one; `bin_quantiles_expr`, `bin_ranks_expr` and `approx_quantile_expr` add a decile, a rank band or the approximate median of `v1` the same way. `test_whole_column_boundaries_grow_with_their_input` witnesses those boundaries and frame `shift` by growth: it writes the fact fixture at the lane's 1.5M rows and at four times that, measures each probe against `scan` at both sizes as paired means, requires the planner's estimate to bound the observed peak at both sizes, so the whole-frame estimate is shown to scale with the input as the operators do, and requires every probe to show it does not stream: either its paired-mean ratio at the lane's rows exceeds the 1.3x streaming ceiling (the CI runner measured 1.39x to 1.53x for the shift and difference probes and about 2.0x for `pct_change`) or its extra memory over the control at the larger size is at least 1.5x the extra at the smaller (a constant buffer stays near 1.0). The evidence payload records the ratio, the growth, and which of the two held. `interpolate`'s probe reads a dedicated `v1_gaps` column — a straight line with 50-row null runs punched across the row-group boundaries — so the measurement cannot be of a passthrough over a column with nothing to fill, and the test verifies that the sunk output has no interior nulls left and that the filled values equal the linear interpolation of their neighbours. That verification runs in the *parent*, lazily over the retained sink after `run_smoke` has returned, precisely so it cannot contaminate the measurement: every child does nothing but build its plan, sink it, and exit, because anything else a child does lands in the lifetime peak the parent attributes to the operator. The `join_asof` fixtures are written pre-sorted for the same reason: a leading `sort` would make the chained boundary take sort's larger factor and certify the wrong operator. The cross join is certified through the planner alone — the graph plans `how='cross'` and must report the unavailable estimate — since there is no measurement to compare it against. Every ratio in the lane is a paired mean rather than a single reading: each operation is run alternately with its control, three of each -- five for `interpolate`, whose narrow-frame ratio sits at about 1.24 against the 1.30 ceiling, close enough that three pairs let batch drift decide the result, and two for the binning probes, whose growth is an order of magnitude past their witness, which keeps the pull-request perf job inside its time budget -- and the ratio is the mean operation peak over the mean control peak. The per-operation sample count is recorded in the evidence payload. A control is re-run inside the pairs that use it and never sampled once and shared, because a single fresh-process sample drifted by about 20% between batches on the development host -- enough for a single-sample ratio to straddle a threshold and for a quoted figure to be noise rather than measurement. Pairing cancels that drift. The mean rather than the median is deliberate: peak RSS is bimodal, with samples clustering around two values about 35 MiB apart -- the granularity of a streaming chunk buffer, not continuous noise -- so a median of three snaps to whichever mode won two of the three samples and jumps between modes instead of settling, while the mean is the stable estimator of average cost over a discrete allocation pattern. Medians are still recorded for information. No threshold is widened to absorb the variance and no max-of-controls bias is applied. The residual is stated rather than hidden: a run can still fail when all three operation samples land in the high mode while all three control samples land in the low one, roughly a 1-in-64 event per operation, which is the accepted noise floor of an opt-in perf lane. The lane must be run through pytest, one fresh process per run: repeating the test inside a single interpreter reuses a warm page cache for the fixture and flatters every ratio, so an in-process repeat is not a valid measurement of this lane. This roughly triples the lane's runtime, to about 70 seconds, which is affordable for an opt-in perf marker. Polars version, thread count, row-group size, fixture rows, and every operation's rows out, all six paired samples, both means, both medians, the control it was paired against, the ratio, the estimate, and each check's outcome are recorded in the test's evidence payload, so the registry cannot claim a policy the measurements contradict.
- `tests/performance/test_write_strategy_memory.py` with
  `_write_strategy_memory_probe.py` — fresh-process evidence for the shipped budgeted sliced
  and input-sliced (`filter_with_recipe`) writer paths. Each runs the 40-column, 25,000-row-group
  fixture at 1.5M and 6M rows under an `ExecutionContext` with a pre-sink baseline and a 256 MiB
  incremental RSS limit, two Polars threads, and 5 ms parent RSS samples. Both cases must stay at
  or below the 256 MiB incremental peak and finish within `max(30 seconds, 8 * same-size native
  control time)`; row counts and reported strategies remain assertions. Native cases are retained
  as unbudgeted diagnostic measurements, with their RSS recorded but no required growth ratio.
  This is a workload-specific budget certificate, not a universal bounded-memory guarantee.
- `tests/performance/_execution_resilience_probe.py` plus
  `test_execution_engine_certification.py` — fresh-interpreter worker-pool soak with
  real crash replacement and RSS/descriptor-or-handle plateau evidence; three-phase
  API Input table build crash settlement (during the shred, before and after the
  generation pointer moves); `ENOSPC` rollback; multi-process same-table build
  contention; and metadata-only extreme-join rejection. The `ci`, `1m`, and `10m`
  scales use respectively bounded local counts, thousands of weekly executions, and
  ten thousand monthly executions with one thousand replacements.
- `scripts/run_perf_suite.py` — writes versioned JSON/Markdown/JUnit evidence and,
  when `--baseline-report` is supplied, validates one compatible retained report and
  applies configurable total-time, peak-RSS, and per-test regression thresholds plus
  a timing noise floor. Suite-wide metrics require identical test identity, while
  matching per-test comparisons survive ordinary suite additions. Baseline parse/schema
  errors are fatal; an environment or scale mismatch is retained as an explicit
  non-comparable result.
- `.github/workflows/performance.yml` — weekly one-million-row and monthly ten-million-row retained performance/resilience certificates, plus Linux/Windows/macOS process-kill, spill, cross-process cache, publication-crash, restart, native-memory, and lifecycle-plateau lanes. A successful scale-specific Python report is cached as the next historical baseline and retained as a workflow artifact used when the cache has expired; failed runs never replace either source. The baseline loader accepts only a timezone-stamped, successful, all-passed call-phase report whose collection/result counts, outcome totals, slowest-test projection, wall-time partition, RSS evidence, unique identities, and closed v4 test records reconcile exactly. Manual dispatch retains an explicit `ci|1m|10m` scale selector.
- `tests/test_bounded_collect_contracts.py` — bounded execution modules route collection through the streaming helper rather than direct Polars `.collect()`.
- `tests/test_builder_edge_cases.py` — builder edge cases for instance resolution, constants, outputs, live-switch/scenario expansion, banding, dispatch, and empty frames.
- `tests/test_column_renames.py` — column-rename application for configured, empty, missing, and edge-name mappings.
- `tests/test_compute_needed_columns.py` — topology, contract-algebra, and one-computation-per-node performance invariants for backward needed-column analysis.
- `tests/test_column_lineage.py` — operation-level schema/demand transfer, the
  row-effect bound of every accepted operation (including the `pl.len()`-bounded
  `int_range` acceptance and every other range's rejection, ordered windows, and
  the configuration-keyword registries), the executable audit of the
  literal-string-argument method registry against the pinned Polars source, and
  differential execution checks: running supported programs against projected
  inputs must equal running the same programs against full-width inputs.
  Its selector section pins name-selector resolution with executed projected-equals-full
  checks, argument references, `selector_nested` and bare-string call context, dtype
  rules, order-unknown refusals, output-name parity with Polars for composed
  expressions, the fail-closed reason for each selector expression whose outputs cannot
  be named, dtype transfer through joins, row indexes, and computed columns, the
  carried-column proof's selector rules and its refusal of every program shape it
  cannot name, and cardinality without selector names. `tests/test_polars_selectors.py` pins selector recognition, purity,
  preamble aliases, roots, and expansion parity with Polars.
- `tests/test_polars_environment.py` — under Polars' defaults a sort told the host is small
  spills; a fresh process that imports `haute.cli` and a worker it spawns run the same sort
  without spilling, under the reported settings; a spill forced in a worker lands in the spill
  root and its folder is gone once the worker ends; reaping removes only ended processes'
  folders; and a `Pipeline.run` in a user's own process leaves its Polars settings unchanged.
- `tests/test_polars_utils.py` — `TestRowLocalPythonScan` pins the Python-scan
  contract: limit before predicate, limited transform rows, projection elision and its
  refusal, input-predicate permission, generated-column predicates, typed exceptions with
  their attributes through every collect seam and a direct `.collect()` on both engines,
  context variables on engine threads, construction-time declaration checks, and
  sort-limits matching native Polars. It also pins the limited and key-prefix scans
  applying a pushed limit, predicate, and projection.
- `tests/test_cardinality.py` — overflow-safe join-cardinality formulas, uniqueness
  contracts, evidence payloads, invalid bounds, and row-cardinality lineage analysis.
- `tests/test_column_lineage_properties.py` — Hypothesis differential properties for the closed Polars column-lineage model, including projected-versus-full execution equivalence and row-count bounds that hold over empty, null-heavy, and NaN-heavy frames.
- `tests/test_polars_operations.py` — the operation registry against the installed Polars: every registered operation exists on it (a `then`, `otherwise` or `agg` on the chain object Polars returns), an entry naming a removed operation is reported, every public expression method, frame method, `pl` function (a class or a typing alias such as `CredentialProviderFunction` names a type, not an operation, on every Python) and namespace method is registered or recorded in the reviewed `tests/polars_unregistered_operations.json`, so an upgrade that adds or removes one fails until it is reviewed, and Polars' own `Expr.meta.is_row_separable()` agrees with every row-local entry and with no fan-in or order-dependent one, each built from its admitted shape (`tests/_polars_operation_samples.py`; five entries Polars builds from the column's dtype are recorded as unjudged); and the operation registry's invariants (frozen, unique receiver-aware keys, import-time validation of class/policy/expansion, a boundary without a memory factor, and a streaming policy carrying one), the consistency of every analyser's derived vocabulary with the registry, the derived boundary sets (`materialising_frame_methods`, `materialising_expression_methods`), and representative snippets per class proving the chunk classifier and the lineage/cardinality analyser agree with the registered class.
- `tests/test_polars_compatibility_corpus.py` — the version-pinned compatibility corpus: `tests/polars_compatibility_corpus.json` records, for representative shapes across every maintained namespace, the classification they receive today (lineage support, cardinality availability, chunk eligibility, and the planner strategy under an admitted context) together with the pinned Polars version; the test fails on any difference, so a Polars upgrade or analyser change cannot silently turn a working shape into a rejection, and every change to the corpus is a reviewed edit of that file. A registry policy change regenerates the corpus, and only the operators whose evidence changed may move.
- `tests/test_interactive_route_isolation.py` — preview and trace routes execute serialisable production targets through the spawn-worker boundary.
- `tests/test_interactive_worker_pool.py` — warm interactive-worker pool readiness, protocol, timeout, cancellation, RSS-limit, replacement, and execution-mode contracts, including with real workers that a remote `ValueError` leaves the same worker pid, that a child growing past its growth cap is replaced and the next request served, that the next request after one failed replacement starts the slot again, and that a wait for a held slot ends at the request's deadline; `tests/test_optimiser_estimate_routes.py` that the estimate route answers start and host failures 503 and a protocol failure 500.
- `tests/test_native_memory_limit.py` — native-backend selection, strict-policy
  rejection, Linux/Windows aggregate enforcement, active-backend scoping, lease
  cleanup, and fork-safe ownership contracts, and the model-thread allowance's fixed
  part plus its per-CPU part.
- `tests/test_worker_isolation.py` and `tests/test_worker_protocol.py` — also, with real
  workers, that a child holding 160 MiB from its import runs a 150 MiB job under a 256 MiB
  growth budget with the host's native cap and without one, that without a native cap the
  watchdog still stops a job past its budget, that a child past its startup ceiling before
  it is ready is stopped, and that one whose import hangs fails at its startup deadline;
  the fixture modules (`tests/_spawned_heavy_import.py`, `tests/_spawned_without_native_cap.py`,
  `tests/_spawned_slow_import.py`) act only in a spawned worker.
- `tests/test_parent_watch.py` — every kind of worker ends when its server process is killed,
  and a process waiting on its parent's exit holds no more handles or descriptors afterwards
  than before.
- `tests/test_worker_protocol.py` — also that a real protocol worker starts with its
  configured `environment` while the parent never holds it, that `_protocol_entrypoint` imports every
  `preload_modules` entry before `NativeMemoryLease.apply()`, and that a failed preload is
  the curated failure above, with the library's text only in its `error` field and traceback,
  no cap installed and the job's function never run.
- `tests/test_training_worker_protocol.py` — on Linux, a real spawn of the training
  entrypoint (`_run_training_process_job`, 10,000 rows with five 40-level categoricals,
  50 CatBoost iterations on 4 threads) that preloads CatBoost and installs the `RLIMIT_AS`
  fallback itself, with a 650 MiB budget, so a host's delegated cgroup cannot stand in for
  it: with `model_thread_address_space_allowance()` the job completes and CatBoost was
  already loaded when the cap went on; with no allowance the same job fails, which shows the
  cap binds on that host. On a 4-CPU host the old allowance fails it too.
- `tests/test_materialisation_calibration.py` — upward-only materialisation-estimate calibration, conservative rounding, profile isolation, and planner/admission integration.
- `tests/test_process_memory.py` — the psutil probe's real readings for this process and a child, the unobservable results for a gone or inaccessible process, pid validation, and liveness.
- `tests/test_projection_aware_admission.py` — materialisation-boundary admission estimates use exact projected edge demand and preserve conservative fallback behaviour.
- `tests/test_projection_recompute_facts.py` — classification of code-bearing and builder nodes into recompute cost, slice transparency, and full-input work: receiver-aware registered calls, pass-through and scalar builtins, unresolved calls and callbacks, reduction forms, and builder cost declarations combined with code facts.
- `tests/test_projection_lineage_integration.py` — edge-identity and API-port
  integration of compositional lineage, terminal modelling schema propagation,
  and fail-visible ambiguous/unsupported boundaries.
- `tests/test_extract_column_refs.py` — extraction of referenced columns across empty/minimal, selected/excluded, and node-config shapes.
- `tests/test_graph_input_identity.py` — edge-derived pipeline input-name derivation contract across source handles and graph edges.
- `tests/test_polars_backend_strategy_contract.py` — execution-strategy planning, boundedness/diagnostics payloads, projection, and error contracts, including the cross-profile table that plans each admitted Polars shape (row-preserving, row-reducing, bounded-expansion, and audited string/temporal predicates ahead of a group-by) under every `ExecutionProfile` with the real estimator and requires identical strategy diagnostics apart from the profile itself; it also proves that an unavailable estimate becomes the `warned` `full-width-conservative` strategy under an active native cap (`native_memory_backend_scope`) and the typed `materialisation_estimate_unavailable` rejection without one, with admission and headroom failures unchanged in both. It also covers every newly admitted boundary operator: `sort`, `unique`, `join`, `join_asof`, `top_k`, `bottom_k`, `reverse`, `shift`, an `over` inside `with_columns`, and `shift`, `diff`, and `pct_change` columns inside `with_columns` each plan `materialisation-boundary` with a positive estimate and identical diagnostics on every profile; `explode` plans `warned` `full-width-conservative` under a native cap and rejects without one; and `unpivot`, `rolling`, and `merge_sorted` plan no boundary at all. A `diff` built inside a user helper is still a boundary (its estimate unavailable, so conservative under a cap and rejected without one), while a `list` namespace method reached through an alias is not.
- `tests/test_executor.py` and `tests/test_apiinput_multi_port_runtime.py` — a preview whose
  preamble fails fails each Polars node with the preamble's error while a Source Switch
  previews, and a `port_label` the target does not emit fails it naming its tables.
- `tests/test_data_io_nodes.py` — sink execution and publication: a cast failing only on the data naming the Data Output being written, the isolated output worker's admission release and failure classification, atomic staging/commit, overwrite and race handling, and the end-to-end group-by sink, including a conservative (`warned`) run whose written frame equals plain Polars and whose metrics payload carries the warned strategy.
- `tests/test_scenario_propagation.py` — active scenario propagation through routes, executor, builders, and live-switch pruning.
- `tests/test_streaming_collect_contract.py` — static contract that bounded callers use `streaming_collect` across execution/deploy/training/optimiser modules.

Tests live in `tests/` (flat layout, no package-per-component subdirectories).

- **`test_graph_walker.py`** — also that a display walk computes a producer two branches of
  one collected query read once, with no `cache()` in its consumers' plans; and that one quote,
  and no other run, works out a frame several nodes read once, of what they read, below its
  request only, leaving one that cannot be worked out a plan.
- **`test_execute_lazy.py`** — the core suite: a Model Score reading the exposure optionally
  prices without it while a Polars node beside it that requires it is refused at its edge by
  name, `_prune_live_switch_edges`, shared
  `PreparedExecution`/`NodeBoundaryRunner` preparation and routing parity,
  lazy execution through `execute_lazy_graph`, `_build_funcs`, display walks (recorded
  vs. raised failures, timings, memory accounting), `_node_apply._apply_selected_columns`
  (a selection whose columns are all gone refused naming the node, in a sink walk and a
  preview, and a frame already narrowed to the selection put in the selection's order), and full-versus-planned equivalence for every admitted boundary operator —
  a graph executed through the real admitted executor equals the plain lazy result on
  ordering (`sort`, `reverse`, `top_k`), schema, row multiplicity (`unique`, a
  duplicate-key `join`, `explode`), and both ports' retained columns for a join.
- **`test_execute_lazy_contracts.py`** / **`test_execute_lazy_contracts.py`**
  — column-contract enforcement at node boundaries on both paths, including a caller of
  `execute_lazy_graph` that does not pass `enforce_contracts`, and the
  contract-resolution-degradation behaviour. `test_snapshot_seeding.py` fails the consumer of a
  request input's edge that names no table, never running it.
- **`test_graph_walker.py`** — the shared walker's policies, including a node's own
  shaping against its output contract on display and lazy walks: a Scenario Expander
  may deselect or rename the column it creates, a consumer of the deselected column
  fails at its own input, and a shaping node whose builder omits a promised column
  still fails at its output.
- **`test_execute_lazy_paths.py`**, **`test_capture_projection.py`**,
  **`test_projection_planner.py`** — backward column-projection analysis and its
  effect on capture/eager collection width. `test_capture_projection.py`'s
  `TestCaptureProjection` runs synthetic graphs under seed plans: a fan-out, join, or
  join-feeder capture holds only what its consumers read (a single carrier for a
  cardinality-only read; everything without a concrete demand); banding and
  `selected_columns` compose with it; a column the run reads that no node produces
  fails loudly, and so does a builder omitting a declared output at its capture; a
  capture's storage cannot be steered by a node id (traversal, nested, or case-distinct
  spellings); a two-parent live switch is captured; and a parent whose only consumer is
  captured is released.
- **`test_executor.py`** — `execute_graph`/`write_data_output`/preamble
  compilation end to end. `TestTargetPreviewRowLimit` pins the limit at the previewed node (a join, a filter, an
  aggregation, per-node limits under full materialisation, invalid limits), and
  `TestSelectorRuntimeProjection` the runtime-inferred source demand of a literal
  selector node.
- **`test_executor_critical_edges.py`**, **`test_executor_edge_cases.py`**,
  **`test_executor_mut_witnesses.py`** — focused/mutation-witness pins on the pure
  helper functions in `executor.py` (preview row-limit math,
  cache-satisfies-request logic) that the big integration suites don't
  exercise branch-by-branch.
- **`test_executor_builders.py`**, **`test_port_aware_executor.py`** — per-`NodeType`
  builder dispatch and multi-port/multi-frame routing through the executor; the
  input-identity scenarios live here: `edge_input_name` derivation (apiInput frame
  label verbatim incl. the single-frame dict source, sanitised label for ordinary
  nodes, flattened submodel child edges), per-edge `source_names` order matching
  frame binding order under edge reordering (delete + reconnect in reverse order
  keeps every name bound to its own frame), duplicate-input-name `ConfigError`, and
  the loud `ValueError` for a null-handle edge against a dict source.
- **`test_preview_cache_byte_awareness.py`**, **`test_preview_cache_regressions.py`**,
  **`test_preview_cache_hint.py`**, **`test_preview_json_serialization.py`** —
  preview-cache eviction-by-bytes, pinned regression scenarios, and JSON payload
  shape.
- **`test_trace_matches_preview.py`** — cross-checks that the preview cache and
  tracing's cache reconstruction agree on fingerprint/cache-key shape.
- **`test_execution_context_lifecycle.py`**, **`test_execution_metrics_payload.py`** and **`test_execution_admission.py`** — `ExecutionContext` stage/checkpoint
  behaviour, `ExecutionMetricsRecorder`, memory-pressure thresholding, the budget and
  lease working without either recorder, the 300-line class limit for the module,
  and (via imports) `_execution_admission` budget resolution.
- **`test_container.py`**, **`test_deploy_model_schema.py`**, **`test_deploy_score_graph.py`**, **`test_node_data_routes.py`**,
  **`test_optimiser_solve_routes.py`**, **`test_optimiser_estimate_routes.py`**, **`test_pipeline_route_supersession.py`**,
  **`test_schema_snapshots.py`**, **`test_train_service.py`**,
  **`test_training_memory_safety.py`** — exercise `_execution_admission` indirectly
  through the route/service layers that construct admitted contexts for real
  operations (training, optimiser setup, deploy).
- **`test_ram_estimate.py`** — also that a training estimate after a join widening a two-column
  frame to 502, after a join with nested list columns, and of a node taking the second of two
  inputs is within a factor of two of the frame's measured size, and that a nested column's
  width is measured.
- **`test_column_lineage.py`** — also that a column-free `select` of `pl.lit` holding a
  non-literal is `row_expansion_unbounded` while a literal, a lit beside a named column and a
  `with_columns` lit keep the bound; `test_polars_operations.py` that `cut` is registered
  row-local and `qcut` fan-in, neither chunk-proven nor measured.
- **`test_chunk_local_classifier.py`** — the retained classifiers' decision contract:
  comments and string literals cannot change eligibility, every rejection names its
  operator, closed reason, and source location (the textually first blocking construct),
  namespace admissions and group-by evidence are receiver-specific, every registered
  materialisation-boundary operator is not chunk-local, a `select` that reads no input
  column by name (a literal alone, or beside selectors that may match nothing) is refused
  as `column_free_select` naming the literal while one reading a named column or only
  selectors stays eligible, and the row-semantics mode admits
  registered row-local operations chunking has not proven while naming the operator of
  anything that needs other rows. `test_chunked_writes.py` writes a corpus of selects a
  slice at a time and gets each one's native height.
- **`tests/test_output_schema_only.py`** — the schema-only OUTPUT contract: a
  tripwire over every document shape (flat, nested objects, one array level, two
  array levels, a multi-port parent with sibling child arrays) proving a
  schema-only execution neither collects nor assembles and reports exactly
  `output_document_schema(...)`; derivation fidelity against the schema Python
  inference produced from the assembled document on an inference-exact corpus;
  dtype fidelity over a wide dtype matrix, container leaves (`List`, `Struct`,
  `Array`) included (declaring the derived schema is rendering-neutral and every
  leaf keeps its source dtype, all-null columns and an empty source frame
  included); container-valued identities and relation keys (equal container
  values group into one object, and a child carrying the same container key is
  nested under its parent through the ancestor index and scoped lookup while an
  unmatched child is dropped); equality by construction between the collected
  and schema-only frames; and the typed rejections for a missing port, a
  missing column, and conflicting dtypes on one output path.
- **`test_chunk_whitelist_proofs.py`** — the AST whitelist's correctness contract: de-
  whitelist regression pins for known silent-wrongness constructs, plus a
  `hypothesis`-driven property test per whitelisted construct
  (`test_whitelisted_construct_chunked_equals_full`) that runs the construct through
  the real executor on consecutive row slices of the source, concatenated, against
  one whole-frame run, on randomised, boundary-heavy
  frames (nulls/NaN/inf anywhere, empty strings and dates, single-row slices),
  including every namespace-keyed `str`/`dt` admission and the literal-mapping
  `replace` shape; the inventory test fails when an allowlist entry has no proof or
  a proof cites a retired entry. Selector forms carry their own chunked-equals-full cases (`selector_*`, including
  `polars.selectors` under a preamble alias) and rejection pins.
- **`test_streaming_chunk_size_setting.py`** — the chunk rows setting's reach: a changed
  value is observed by the server process, by a newly spawned isolated worker and by the
  next task on an already warm interactive worker; a hand edit of the settings file reaches
  the server process at its next admission, and a worker's own settings read never changes
  its chunk size; and an optimiser estimate completes while a solve blocks on another thread.
- **`test_pipeline_settings.py`** — the settings file: a missing file is all automatic; a
  written file round-trips; each key refuses its invalid values (a bool for a number, zero
  or a negative where a positive is required, a time limit past 10,080, a fractional or
  out-of-range `chunk_rows`, a non-boolean `caching`), an unknown key, a non-object and
  invalid JSON, every message naming the file and the key; an update merges into the
  existing keys, `None` removes a key, an invalid existing file refuses the update without
  rewriting it, and the written file lists only set keys in order; a hand edit is read on
  the next read (a changed size or mtime) and an unchanged file is not parsed again. The
  routes: `GET` returns the settings, the automatic figures and the path; `PATCH` changes
  only the keys it carries, restores automatic for `null`, refuses an invalid body with 422
  and an invalid file with 409; and an invalid file makes a preview answer 409 with the
  same message. Each consumer reads the file when it starts: every `PREVIEW_EAGER`
  admission takes the one preview budget (`preview_memory_gb`, else 70% of the memory above
  the kept-free reserve), the kept-free memory sets the reserve exactly, and the three time
  limits reach the routes and jobs that read them, a node `timeout` still winning over the
  setting. `test_optimiser_setup_worker.py` covers a frontier auto-range with no time limit
  running its worker unbounded.
- **`test_topo.py`**, **`test_topo_contracts.py`** — strict topological sort ordering,
  unknown-endpoint failure, explicit filtered-traversal evidence, cycle
  detection/reporting, and ancestor traversal.
- **`test_graph_utils.py`** — lazy execution through `execute_lazy_graph`,
  `_sanitize_func_name`, `ancestors`/`topo_sort_ids`
  via the `graph_utils` facade.
- **`test_host_memory.py`** — RAM/VRAM probing: a real availability reading,
  psutil failures reported as `None`, the cgroup clamp and its degraded states,
  and nvidia-smi detection.
- **`test_ram_estimate.py`** —
  source-metadata resolution (including edge-join key coalescing), the
  downsample decision, and the availability of a group-by estimate behind the
  proven row-preserving, row-reducing, bounded-expansion, and audited
  string/temporal shapes (with `unpivot` multiplying the resolved cardinality
  by its literal column count and an omitted `on` list staying unavailable). Per-port JSON `apiInput` sizing is exercised against
  table snapshots built by the same writer the engine reads — each emitted table
  sized from its own published generation, and an unemitted port, an unbuilt
  table and an unusable path each reported unavailable rather than guessed; plus
  ancestor sizing drawing only the tables that feed the target. Both
  `unavailable_reason` values are pinned by identity, because the group-by
  rejection now quotes them back to the analyst. The boundary operator's
  `materialisation_factor_basis_points` is proved applied to the estimate and
  recorded in the assumptions alongside `boundary_operator`, and a join boundary
  is proved to sum both ports' widths. These tests matter because
  estimates protect users from oversized runtime jobs,
  and an untested estimator is how a wrong number reaches a caller that treats
  "unknown" as "unlimited". Path agreement with the executor is pinned for a
  project whose pipeline sits below the root: a root-relative `dataInput`
  locator is sized from the project-root file, and where a
  stale pipeline-relative copy also exists the reported row count is asserted
  equal to that of the path `canonical_dataframe_execution_graph()` puts on the
  node, so the test pins "the same file execution opens" rather than a
  hard-coded preference.
- **`test_boundary_operator_equivalence.py`** — full-versus-planned equivalence for every
  admitted boundary operator (sort, reverse, shift, `shift`/`diff`/`pct_change` columns, `bin_quantiles`/`bin_ranks`/`approx_quantile` columns, top_k, bottom_k, unique, join inner/left with
  duplicate keys and `validate='m:1'`, join_asof, over, explode under a native cap): each graph
  materialises the boundary mid-graph through the real lazy executor under admission and a
  seed plan, asserts the boundary was planned (`materialisation_boundaries` and
  `blocking_operator`), captured as a `materialising` capture when costly to recompute
  and captured only where the graph makes it a structural capture point when cheap, and compares
  with plain Polars on ordering (exact in-order equality for the order-defining operators),
  schema (names and dtypes), row multiplicity (heights and multiset equality after a
  deterministic sort), and multi-input column retention (both join ports' columns, suffixes
  included).
- **`tests/test_input_preparation.py`** — automatic preparation through the engine: a
  missing generation is built and a stale one refreshed before strategy planning (the
  estimator then reads the generation), a fresh one is reused without a build, schema-only
  executions never build (store build poisoned), the in-process path is taken under a
  declared native cap and the worker path otherwise (a fake spawn receiving the budget), a
  missing admitted context skips preparation (the node reports `input_snapshot_missing`),
  a warmed preview cache returns the new rows after the
  source is rewritten, and the terminal payload's `input_preparation` records carry digests
  and counts only and validate through `ExecutionMetricsPayload`.
- **`test_worker_isolation.py`** — the shared `worker_failure_is_memory` predicate over every worker outcome; picklable-result round-trip, remote-exception
  reporting, live draining of a large result before child join (the pipe-feeder
  deadlock regression), crash-without-killing-parent, cleanup-on-failure, timeout,
  cooperative-stop, termination/kill escalation with a loud
  `WorkerTerminationError` if the child remains alive, memory-cap enforcement
  (including the "unsupported on this platform" path), and the isolated-job-supervisor
  wrapper.
- **`test_codegen_execution_equivalence.py`** — cross-checks that codegen-generated
  `.py` pipeline execution and the GUI executor produce identical results for the
  same graph, pinning the `_node_apply.py` shared-implementation guarantee.
- **`test_polars_execution_strategy_slice0.py`** — projection/streaming strategy
  selection (`plan_execution_strategy`/`plan_prepared_execution_strategy`).
- **`tests/test_chunked_writes.py`** — `test_a_hot_key_spanning_parts_equals_the_native_join`
  verifies that a lookup written to Parquet with several row groups and a hot key matching
  across parts equals the native join multiset.
  `test_a_heavy_rows_windows_survive_a_reordered_read` confirms that heavy-row index windows
  survive pre-selection match reordering without duplicating or dropping rows.
  `test_a_heavy_row_keeps_the_lookups_order_when_the_join_asks_for_it` verifies that an
  ordered chunked join restores the lookup's order even when windows are reordered before
  selection and reversed after collection.
  `test_a_heavy_row_that_loses_a_match_is_refused` verifies that a heavy row that loses a
  match raises a RuntimeError naming both the expected and written counts.
  `test_a_write_reports_the_rows_per_part_it_chunked_at` verifies that `ChunkedWrite.chunk_rows`
  reports the rows-per-part bound applied by a sliced write or keyed chunked join, None for
  native writes and cross joins, and the process streaming chunk size when the caller names none.
  `test_input_sliced_filter_and_derived_columns_equal_native_strict_order` verifies that an
  input-sliced write of filtered and derived columns preserves strict row order and matches
  native output.
  `test_unsupported_chunk_local_operations_stay_native_with_reason_and_operator` asks the
  classifier itself about `head`, `slice`, `with_row_index`, `unique`, `shift`, a window
  function, `group_by`, `unnest` and `explode`, asserts it rejects each one with a named reason
  and blocking operator, and asserts the write records exactly that decision and stays native.
  Admitting any of those operations to the allowlist fails this test, which is the point of it:
  read it before changing `chunk_admitted` in `_polars_operations.py`.
  `test_rejected_write_recipe_requires_reason_and_cannot_be_applied` verifies that a rejected
  recipe must carry a reason and refuses to produce a frame, so no native write reports an empty
  reason and no consumer can read the wrong computation from one.
  `test_recipe_input_not_sliceable_falls_back_to_native` verifies fallback to native with
  reason `"input_not_sliceable"` when the recipe's input cannot be sliced.
  `test_no_query_holds_more_than_one_input_slice` verifies via query interception that each
  query slice is bounded to one chunk.
  `test_recipe_equivalence_mismatch_raises_and_writes_no_part` verifies that an unfaithful
  recipe raises `RecipeEquivalenceError` before writing any part files.
  `test_write_strategy_precedence_join_over_recipe_and_sliced_over_input_sliced`
  verifies strategy precedence order (`join` > `sliced` > `input_sliced` > `native`).

**Known coverage note:** `_execution_admission.py` has no dedicated test file; its
behaviour is tested directly from `test_execution_admission.py` and through route/service
tests that construct real admitted contexts. The direct suite asserts complete
coverage of `_ADAPTIVE_MEMORY_POLICY`, `_PROFILE_MEMORY_ENV`, and
`_PROFILE_PROCESS_RSS_ENV` for every `ExecutionProfile`, and exercises adaptive,
fixed, strict-server, explicit-override, process-RSS, and in-flight-reservation paths.
# Chunked writer corrective contracts (PR #227)

Internal match counts use a temporary name absent from both join-key sets; user
columns named `__haute_chunk_matches` or its numbered variants remain valid.
Uniqueness validation follows the same rule. Duplicate-key multiplicity, native
join validation failures, schema and ordering are unchanged.

Part indices are non-negative integers, excluding booleans. Canonical filenames
use ASCII decimal digits padded to at least five places, with no redundant leading
zeros beyond that padding: `part-99999.parquet` precedes `part-100000.parquet`.
Discovery sorts by numeric index, and metadata validation accepts these same names.
Malformed names, signs, Unicode digits and noncanonical padding are rejected.

### Bounded cross joins and derived resident inputs

Cross-join writes slice both inputs and cap each produced part at `chunk_rows`.
For requested left or right ordering, the corresponding side drives the loop;
when the other side exceeds the row ceiling, process one driving row at a time
against successive lookup slices. Preserve native suffix/coalesce/schema and
empty-input behavior, and report the actual row bound for cross joins too.

`bounded_collect_batches` may collect slices directly only when source slicing
is proved safe. A plan with resident inputs can expand arbitrarily (cross joins,
explode); it receives no exemption from staging merely because its inputs are
in memory. Every other plan uses the existing temporary Parquet writer and yields
slices from that artifact, with existing context cancellation/memory checks and
cleanup on exhaustion, close and failure. This bounds returned/resident output
batches; the original operator still runs under its execution memory limits.

### Memory-aware write sizing and admitted native joins

When an execution context has a memory limit, size chunks from its remaining
RSS allowance and a bounded decoded sample of sliceable input, retaining the
requested row ceiling. Reserve half the remaining allowance for other live
state; allow four decoded buffers for input/output, conversion and encoding.
Use the greater of eight bytes per column or observed decoded bytes per value,
including variable-width values. The sample is an estimate, not a hard proof;
existing checkpoints and isolated worker limits remain authoritative.

A direct join recipe with sliceable inputs may run once natively when a
conservative estimate fits that working allowance. Initially admit only joins
whose output cardinality is bounded by the native validation contract (`1:1`,
`m:1`, `1:m`) or semi/anti semantics. Bound left/right/full unmatched rows too;
unknown many-to-many multiplicity continues through the current chunked path.
Keep custom finish recipes on that path until their expansion is established. A
join's stated order does not keep it off this path: Polars 2's sink keeps it.
Estimate three times the sum of decoded inputs and maximum decoded output, with a
64 MiB allowance for native reader/hash/allocator setup; this deliberately
exceeds the observed fixed-width test peaks. No context/budget means no such
fast-path admission. Native execution retains Polars validation and reports
`native_reason="join_within_memory_budget"`, with no claimed per-part row bound.

The existing execution context exposes its remaining allowance by sampling RSS
and enforcing its current memory limit; a missing sampler under an active limit
raises the same typed memory-limit error as a checkpoint. This is reuse of the
current admission policy, not another resource manager.
### Apply writer sizing consistently

Single-file training/adapter writes and bounded batch readers use the same
decoded-width sizing rule as multipart writes, under the explicit or current
execution context. The configured row count remains a ceiling. A row-local
recipe's bounded sample includes both input and produced widths so newly
created wide columns affect chunk sizing.

The independent-size join measurements support the native admission estimate
above; runtime memory enforcement remains required.
