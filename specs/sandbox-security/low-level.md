# Sandbox Security — Low-Level Specification

## Module map

| File | Responsibility |
| --- | --- |
| `src/haute/_sandbox.py` | The accident guard for project code (`validate_user_code`), the execution namespace (`safe_globals`), the one path-containment check (`contained_path`), its answer as a boolean (`is_contained`) and its project-root form (`validate_project_path`), and the restricted pickle/joblib unpicklers (`safe_unpickle`, `safe_joblib_load`). |
| `src/haute/_user_exec.py` | The single dynamic-execution call site for pipeline node code (`_exec_user_code`): namespace assembly, validation call, execution, and traceback line annotation, which `user_code_line` reads back for error reporting. |
| `src/haute/_local_security.py` | Local-session protection for the FastAPI/WebSocket server: session-token generation/comparison, exact authority parsing, loopback/forwarded-header middleware, HttpOnly-cookie bootstrap policy, HTTP middleware, and WebSocket pre-accept rejection helper. |
| `src/haute/_path_resolution.py` | Cross-platform runtime path normalization, project/pipeline candidate resolution, symlink-aware containment, and the context-local execution root shared by eager/lazy builders. |
| `src/haute/_temp_folder.py` | Haute's own folder under the system temporary folder: `haute_temp_root` (made, checked and answered at each use, the temporary folder read each time as `tempfile.gettempdir` reads it) and `TemporaryFolderError`. Every file Haute keeps in the temporary folder under a fixed name is under it; `tempfile.gettempdir` is called nowhere else in `src/haute`. |
| `src/haute/_gitignore_guard.py` | The shared `.gitignore` guard-entry tuple and the idempotent append-if-missing writer (`ensure_gitignore_guards`) used by both `haute init` and the unborn-repo commit seed. |
| `src/haute/_env.py` | Fail-fast positive numeric environment-variable parsing helpers (`float_env`, `int_env`, `optional_int_env`) used by request-timeout, concurrency, source-cache limits, optimiser chunk/partition, solver-timeout, training-history, assistant-loop, execution-admission, and preview/trace cache-budget accessors. Callers choose lazy call-time or deliberate process-wide import-time resolution. Component-owned parsers remain only where positive-numeric semantics do not apply. |

## Key types and data structures

- **`UnsafeCodeError`** (`_sandbox.py`) — a `HauteError` subclass raised by
  `validate_user_code` for a server-stopping call or unparseable code. Carries the
  original `SyntaxError` as `__cause__` when validation failed because the code could
  not be parsed at all.
- **`ArtifactVersionMismatchError`** (`_sandbox.py`) — a `HauteError` subclass raised
  when a persisted scikit-learn estimator's `_sklearn_version` does not match the
  runtime environment's installed version.
- **`_AccidentGuard(ast.NodeVisitor)`** (`_sandbox.py`) — constructed per
  validation call with the names the code binds (`_bound_names`). Overrides only
  `visit_Call`: a call whose callee is a bare `ast.Name` in `_SERVER_STOPPING_CALLS`
  and not bound by the code raises `UnsafeCodeError`; every other construct is allowed.
- **`_SERVER_STOPPING_CALLS: dict[str, str]`** (`_sandbox.py`) — `input`, `exit`,
  `quit` and `breakpoint`, each mapped to the reason the rejection message gives.
  **`_EXEC_BUILTINS`** is `vars(builtins)` without those four names, copied by every
  `safe_globals` call, which also sets `__name__` to a numbered
  `haute_project_code_<n>` (**`PROJECT_CODE_MODULE`** is the prefix), unique per
  namespace so concurrent executions never resolve each other's names.
- **`project_code_module(namespace)`** (`_sandbox.py`) — a context manager that
  registers the namespace in `sys.modules` under its `__name__` (as a stand-in object
  whose `__dict__` is the namespace) while node code or the preamble runs, and removes
  it afterwards. `dataclasses` and `typing.get_type_hints` resolve string annotations
  through that entry; removing it keeps a long-lived server from accumulating modules.
- **`compile_project_code(code, *, filename)`** (`_sandbox.py`) — compiles node code and the
  preamble for `exec()` with `dont_inherit=True`, so haute's own `from __future__
  import annotations` does not postpone the project's annotations (a dataclass
  `ClassVar` default and `get_type_hints` on an imported type work as in a module).
  The preamble is compiled as `PREAMBLE_FILENAME` (`<haute preamble>`) and node code as
  `NODE_CODE_FILENAME` (`<haute node code>`), never `<string>`, which code a library
  generates also carries, so a traceback's frames tell the preamble, node code and a
  library apart by exact name. The compiled code is memoised per process by the text and
  that name (`lru_cache`, 1,024 at most), so a node run again is not compiled again.
- **`_ALLOWED_PICKLE_GLOBALS: frozenset[tuple[str, str]]`** — exact
  `(module, qualname)` pairs for scaffolding *functions* (NumPy 2 `_core`
  reconstruction helpers, `copyreg` helpers, `_codecs.encode`, pandas block/index
  reconstruction helpers, builtin container/scalar constructors). Returned verbatim
  when matched.
- **`_NUMPY_1_SPELLINGS: dict[tuple[str, str], tuple[str, str]]`** — derived from the
  two tiers, never listed by hand: for each entry whose module is `numpy._core.<rest>`,
  its NumPy 1 spelling `("numpy.core.<rest>", qualname)` maps to the entry. A pickle
  written under NumPy 1 (`numpy.core.multiarray._reconstruct` and `.scalar`,
  `numpy.core.numeric._frombuffer`) is read through it.
- **`_ALLOWED_PICKLE_CLASSES: frozenset[tuple[str, str]]`** — exact
  `(module, qualname)` pairs for model/data *classes* (numpy `dtype`/`ndarray`,
  pandas `DataFrame`/`Series`/`Index`/`RangeIndex`/`BlockManager`/
  `SingleBlockManager`, polars `DataFrame`/`Series`, sklearn/catboost/InterpretML
  estimator classes, `joblib.numpy_pickle.NumpyArrayWrapper`). Resolved
  and then checked with `isinstance(obj, type)` before being trusted.
- **`_RestrictedUnpickler(pickle.Unpickler)`** — constructed with the file it reads
  (`source`); overrides `find_class` to call `_resolve_allowed_global` with it.
- **`_validation_cache: LRUCache[str, bool]`** — bounded at
  `_VALIDATION_CACHE_MAX_SIZE = 1024`, keyed on the code string, backed by
  the shared `haute._lru_cache.LRUCache` primitive (also used by the caching
  component's fingerprint cache — see
  [caching](../caching/low-level.md)).
- The project root every containment check below compares with is the current
  project's (`haute._project_context.current_project().root`; see
  [pipeline-config](../pipeline-config/low-level.md)): no process global holds it and
  it is never taken from the working directory.
- **`_BOOT_SESSION_TOKEN`** (`_local_security.py`) — a `secrets.token_urlsafe(32)`
  generated once at module import, used as the fallback session token when
  `HAUTE_LOCAL_SESSION_TOKEN` is unset.
- **`LocalTrustedHostMiddleware`** (plain ASGI callable, not Starlette's
  `BaseHTTPMiddleware`) — reimplements trusted-host checking with correct
  bracketed-IPv6 `Host` header parsing (Starlette's built-in
  `TrustedHostMiddleware` does not handle `[::1]:port` forms).
- **`LocalSessionMiddleware(BaseHTTPMiddleware)`** — exposes one credential-free
  path, `POST /api/session/bootstrap`, only to an explicit matching Origin; every
  other `/api/*` request requires the session cookie plus a trusted Origin
  or an already-valid credential for absent-Origin non-browser calls.
- **`web_origin(value)`** (`_local_security.py`) — the `(scheme, host, effective port)`
  an `http`/`https` origin names (through `_origin_authority`, so a path, a query,
  credentials or an opaque `null` give `None`), the default port filled in; two
  spellings of one origin compare equal. The hosted boundary compares request Origins
  with the app's URL through it.
- **`TemporaryFolderError(HauteError)`** (`_temp_folder.py`) — `haute_temp_root`'s
  refusal of a folder that is not the user's own, naming it and what to do.
- **`GITIGNORE_GUARD_ENTRIES: tuple[str, ...]`** (`_gitignore_guard.py`) — the
  ordered, fixed set of paths every project's `.gitignore` must contain:
  `.env`, `.haute/`, `impact_report.md`, `test_quotes_report.md`, `.haute_cache/`, `mlruns/`, `/data/`,
  `/outputs/`, `/.cache/`, `.haute_build/`, `__pycache__/`, `.venv/`. The root folders are anchored so
  nothing in the versioned pipeline folder is ignored
  ([git-integration](../git-integration/low-level.md)).

## Control flow

**Pipeline code execution (`_user_exec._exec_user_code`)**
1. Build the local dataframe bindings — seeds `pl` (polars), positional source
   dataframes under `src_names`. `df` is NOT pre-bound
   for polars transforms: inputs are only
   their named bindings and `df` is the output the code must assign. The name
   `df` is therefore reserved and rejected as a polars input, while a preamble
   binding named `df` is hidden from node code. Callers whose code box operates
   on one implicit frame named `df` — external files, explore, post-code
   hooks, and `_polars_steps.resolve_free_code_columns` for a frame-mode
   surface — opt in explicitly with `alias_first_input_as_df=True`. The
   free-code columns route runs `resolve_free_code_columns` in the interactive
   preview worker under a `PREVIEW_EAGER` admission and
   `FREE_CODE_COLUMNS_TIMEOUT_SECONDS`, so a snippet that never finishes is
   stopped with its worker rather than pinning a server thread.
2. Call `validate_user_code(code)`. On `UnsafeCodeError` whose `__cause__` is a
   `SyntaxError`, re-raise the bare `SyntaxError` instead — this normalizes the error
   type callers see for a plain typo versus a guard rejection.
3. Build one fresh execution namespace from `safe_globals(pl=pl, **extra_ns)` and
   `exec` `compile_project_code(code, filename=NODE_CODE_FILENAME)` in it inside `project_code_module`
   and then overlay the local dataframe bindings before calling `exec`. Input
   names therefore take precedence over same-named preamble globals and remain
   visible inside comprehensions and nested helpers, matching normal generated
   function semantics. The reserved `df` key is omitted from `extra_ns` so it
   cannot masquerade as a transform output.
4. On any exception, walk `exc.__traceback__` in reverse for the last frame whose
   `filename == NODE_CODE_FILENAME` and stash its `lineno` on `exc._user_code_line` before
   re-raising unchanged.
5. Read `execution_ns["df"]` as the result and coerce an eager
   `pl.DataFrame` to `.lazy()`. If the executed code never assigned `df`,
   raise `ExecutionError` naming the node's available inputs — never silently
   pass an input through as the result. Other values are returned unchanged
   despite the `_Frame` annotation (`# type: ignore` at the return); the
   execution engine's node-output check then raises `TypeError` if user code
   assigned `df` to a non-Polars value.

**Preamble and training-script distinction.** `executor._compile_preamble` calls
`validate_user_code(preamble)` and then `exec()`s
`compile_project_code(preamble, filename=PREAMBLE_FILENAME)`
with `safe_globals(pl=pl)` inside `project_code_module`, the same guard, compilation and
namespace as node code. `cli/_train.py`
executes the training script through `importlib`'s ordinary `exec_module()` path in
the CLI process without the guard. Imported module source is never validated; a
`utility` module executes with normal module builtins.
After preamble execution, the executor exports every name absent from the base
namespace, unfiltered: a binding from `os`, `sys`, `shutil` or any other module
reaches node code exactly as the preamble made it.

**Accident guard (`_sandbox.validate_user_code`)**
1. Look up `code` in `_validation_cache`; return immediately on a hit (the cache
   stores `True` only for accepted code).
2. `_try_parse_code(code)` — `ast.parse`; on `SyntaxError`, wrap as
   `UnsafeCodeError` with the original chained as `__cause__` (not cached).
3. `_AccidentGuard(_bound_names(tree)).visit(tree)` — a single full-tree walk; the
   first server-stopping call raises `UnsafeCodeError` naming the call and why it
   cannot run in the server. `_bound_names` collects every name bound anywhere in the
   tree (assignment targets, function/class definitions, arguments, import aliases,
   `except ... as name`, and the `match` binding forms `MatchAs`/`MatchStar`/
   `MatchMapping.rest`), so a call to the code's own `input` is not the builtin and
   passes.
4. On a clean walk, `_validation_cache.put(code, True)`.

**Restricted pickle/joblib load**
1. `safe_unpickle(path)` / `safe_joblib_load(path)` call
   `validate_project_path(path)` first — raises `PathOutsideProjectError` before any
   file I/O if the resolved path escapes the project root.
2. `validate_project_path` returns where *path* leads inside the current project's root:
   a relative path names a file under the root (never one under the working directory),
   an absolute one is resolved, and `contained_path` compares the result with the root.
   Callers read the returned path.
   `contained_path(root, path)`: a NUL byte → `InvalidPathError`; an absolute `path`
   not lexically under `root.resolve()` → `PathOutsideProjectError`; otherwise
   `(root.resolve() / path).resolve()` must be `is_relative_to` the resolved root,
   else `PathOutsideProjectError`.
3. `safe_unpickle` opens the file and drives `_RestrictedUnpickler(f).load()`
   inside `_estimator_version_mismatch_is_an_error()`. That context manager
   promotes scikit-learn's `InconsistentVersionWarning` — which
   `BaseEstimator.__setstate__` emits, and only emits, when the pickled
   `_sklearn_version` differs from the installed one — to
   `ArtifactVersionMismatchError`, carrying scikit-learn's own message with both
   versions. The filter is scoped to the load by `warnings.catch_warnings`, so
   process-wide filter state is untouched. A missing `sklearn` package means no
   promotion; any other failure importing it propagates.
   `_RestrictedUnpickler.find_class(module, name)` calls
   `_resolve_allowed_global(super().find_class, module, name)`.
4. `_resolve_allowed_global(resolver, module, name, *, source)`: a NumPy 1 spelling
   in `_NUMPY_1_SPELLINGS` is replaced by its entry first, so it resolves at the
   NumPy 2 path and never through NumPy's deprecated `numpy.core` stand-in. Then if
   `(module, name)` is in
   `_ALLOWED_PICKLE_GLOBALS`, resolve it through `_resolve_installed` and return
   it as-is. Else if `(module, name)` is in `_ALLOWED_PICKLE_CLASSES`, resolve it
   the same way and return it only if `isinstance(obj, type)`; otherwise raise
   `_blocked_pickle_error(source, ...)` saying that name is not a class in this
   environment. Else raise `_blocked_pickle_error(source, ...)` saying Haute does not
   load that name from a pickle or joblib file. Both say to write the file again from
   an environment with current library versions, the second also to keep data as
   Parquet.
   `_resolve_installed` calls `resolver(module, name)`; a `ModuleNotFoundError`
   whose `.name` is the entry's own top-level package (an allowed package that is not
   installed everywhere, such as CatBoost) becomes `_blocked_pickle_error(source, ...)`
   saying `` `<package>` is not installed in this environment `` and to install it, and
   a `ModuleNotFoundError` deeper in the tree — a broken install — propagates unchanged.
   `_blocked_pickle_error(source, detail)` is `Cannot load <source>: <detail>`; *source*
   is the file's resolved path.
5. `restricted_joblib_load` (which `safe_joblib_load` calls once the path is
   contained) defines a private `NumpyUnpickler` subclass whose
   `find_class` routes through `_resolve_allowed_global` with the file's resolved path
   as *source*, then uses joblib's
   file-object validation/decompression context and instantiates that subclass
   directly, driving its `load()` inside the same
   `_estimator_version_mismatch_is_an_error()` promotion as `safe_unpickle`. It
   never mutates `NumpyUnpickler.find_class` process-wide. Haute
   declares `joblib>=1.5,<2` directly because this restricted path requires the
   private file-object validator and native-byte-order constructor contract
   introduced in joblib 1.5. There is one code path: a `joblib` that cannot be
   imported raises the import's `ModuleNotFoundError`, and an installed joblib
   missing those private APIs, or exposing an incompatible unpickler
   constructor, raises `RuntimeError`.
   If joblib's file-object validator reports a legacy string-backed persistence
   format, the loader raises `ValueError` rather than bypassing the restricted
   subclass.

**Containment callers (`contained_path`)**

Every comparison of a path against a directory it must stay in calls `contained_path`,
or `is_contained(root, path)`, which returns the same check's answer as a boolean, where
the caller needs only the answer. A caller with its own contract translates
`PathOutsideProjectError` (or acts on `False`); an
`InvalidPathError` (a NUL byte, which only request input can carry this far, since
resolving a path that holds one raises `ValueError` first) propagates to the
application handler's 400. Request input is passed as received, so an absolute request
path outside the root is refused before anything resolves it:

- the file-browse, schema, read-json, recovery-preview, save, submodel, utility and
  optimiser-save routes and the assistant's dataset tools: 403 (400) from the handler;
- assistant apply's pipeline source (`PipelineApplicationService._source_path`):
  `AssistantOperationError` `project_source_forbidden`; the project-knowledge pipeline
  source (`_project_knowledge._graph_fact`): `ValueError`;
- a repair's source identity (`_pipeline_repair._resolve_project_file`):
  `PipelineRepairError` `repair_path_outside_project` (403);
- a model export destination (`resolve_model_export_destination`):
  `RuntimePathOutsideProjectError`;
- a static file of the built SPA (`server._spa_static_file`, which `serve_spa` asks):
  none is found, so the index page is served instead.

Every other caller holds a configured, project-file or server-made path. A relative one
is joined to the root and an absolute one is resolved before the call, so the comparison
is the resolved path against the resolved root:

- a project file before deserialising (`validate_project_path`):
  `PathOutsideProjectError`;
- runtime paths (`_path_resolution`): a relative candidate outside the root is
  dropped; an absolute configured path outside it, or a pipeline source spelled inside
  the project that resolves outside, raises `RuntimePathOutsideProjectError`;
- executor outputs: the sink path (`_contain_output_path`) raises
  `RuntimePathOutsideProjectError`; the final and staging paths before each
  publication (`_validate_output_publish_paths`) raise `ValueError`; a staging path
  outside at cleanup (`_cleanup_output_staging_path`) is logged and left in place;
- node config sidecars (`_config_io.config_path_for_node`, `load_node_config`) and the
  Model Score config (`_model_scorer.score_from_config`): `ValueError`;
- submodel references (`resolve_submodel_reference`): `SubmodelPathOutsideProjectError`;
- recovery: artifact paths (`_artifact_paths.safe_path`) give the repair 409; the
  editor document (`load_pipeline_editor_document`) and revision artifacts
  (`pipeline_recovery_revision`) raise `ValueError`; a config reference outside the
  root is not collected as a recovery artifact (`_recovery_artifacts`); a repair's
  config reference (`_resolve_config_reference`) raises `PipelineRepairError`
  `repair_config_outside_project` (403);
- the save service (`SavePipelineService`): a pipeline root outside the project root
  raises `ValueError`; a source file outside the pipeline root, a codegen output path
  and a config file outside the pipeline folder answer 400; a stale or on-disk
  config file outside the pipeline folder is skipped by the stale sweep;
- the assistant: a pipeline root outside the project root (`PipelineApplicationService`)
  and project knowledge's `haute.toml`, `docs/` and cache file raise `ValueError`, and a
  document resolving outside is left out; session storage (`_sessions_storage_dir`)
  raises `ConfigError`;
- the configured pipeline `haute.toml` names, refused by the one settings parse
  (`_project_settings.read_project_settings`, which the route helper `routes/_helpers.pipeline_dir`,
  pipeline binding and the project layout read through): `ProjectSettingsError`;
- worker artifacts (`WorkerRuntime.staged_path`, `validate_result_manifest`,
  `build_artifact_manifest`): `WorkerProtocolError`;
- the MLflow artifact cache (`_mlflow_io._artifact_cache_path`) and optimiser artifact
  handles (`_validate_server_owned_parquet_handle`): `ValueError`;
- deploy: a configured pipeline outside the project root (`resolve_config`) and a
  shipped Data Input file outside the pipeline folder
  (`refuse_data_outside_pipeline_folder`): `DeployError`;
- SQLite locators: `ValueError`; the MLflow settings write target: `MlflowConfigError`.

An `is_relative_to` or `commonpath` call that is not a containment check carries a
`# not contained_path: <reason>` comment on its line or the line above:

- choosing a root between two valid ones: `anchor_config_source_path`;
- classifying a path whose either answer is valid: the pipeline folder a project
  versions (`_project_layout.pipeline_folder`), a candidate run's provenance
  (`capture_provenance`), the artifacts a save governs (`_require_artifact_identity`),
  the folder deploy names in its message, and how the file watcher routes a change
  (`server._file_watcher`);
- overlap in the other direction: the underwriter app refuses a release folder that
  holds the project or the working directory (`_workbench_app._check_output`);
- names that are not filesystem paths, compared lexically: git's repository-relative
  names (`_git_transactions._refuse_unversionable`) and the case audit's walk bound
  (`_path_case_audit.case_equivalent_siblings`);
- the build hook's input and asset checks (`hatch_build.py`), which run before haute can
  be imported.

`tests/test_path_containment.py` parses `src/haute` and `hatch_build.py` and fails on a
call that is neither inside `contained_path` nor marked. `relative_to` is not scanned: it
computes a path's relative form, and the few calls whose `ValueError` refuses an outside
path (the workbench form folder in `_workbench_config` and `cli/_init_cmd`,
`assistant/_ops._project_relative_path`, `_pipeline_repair._wire_path`) compare resolved
paths.

**Local session enforcement (per-request, `server.py` + `_local_security.py`)**
1. `LocalTrustedHostMiddleware` runs first (outermost of the two added
   middlewares — Starlette applies middleware in reverse registration order, and
   `add_middleware(LocalTrustedHostMiddleware, ...)` is registered *after*
   `LocalSessionMiddleware`, so it wraps/executes before it). Non-HTTP/WebSocket
   scopes pass through. HTTP/WebSocket requests carrying `Forwarded` or any
   `X-Forwarded-*` authority/address header return `400`; a malformed or
   Host not present in the validated loopback `allowed_hosts` configuration does
   the same. Entries without a port allow any port on that exact host; entries
   with a port require it exactly. There is no wildcard/remote allow mode.
2. `LocalSessionMiddleware.dispatch`: passes a path that is not `/api/*`. With auth
   explicitly disabled it refuses (403) only an `untrusted` Origin and passes the rest
   without the cookie check. Otherwise `POST /api/session/bootstrap` and `OPTIONS` require
   `_origin_state(...) == "trusted"`; bootstrap then reaches the route that writes
   the token only as an HttpOnly, SameSite=Strict cookie. Other requests reject an
   untrusted Origin, then require `_request_token_matches` (constant-time match
   against the HttpOnly session cookie). A missing Origin is
   accepted only after that credential check succeeds.
3. `websocket_rejection_reason(headers, scope_scheme=...)` runs before
   `websocket.accept()`: with auth disabled, a reason only for an `untrusted` Origin;
   otherwise an explicit exact matching Origin, then the session cookie. Browser
   WebSockets receive the HttpOnly cookie automatically; URL query parameters are never
   read.
4. Behind the hosted entry point the platform proxy boundary
   (`src/haute/hosted.py::PlatformProxyBoundary`, [hosted-databricks-app](../hosted-databricks-app/low-level.md))
   runs outside both: it refuses another site's state-changing request and sync-socket
   handshake against the app's URL, and presents the app's own page's Origin as the
   loopback origin of the Host it writes, so steps 2 and 3 see the loopback shape they
   were written for.

The underwriter app (`_workbench_app.create_app`) given a `local_principal` adds
`LocalTrustedHostMiddleware(allowed_hosts=DEFAULT_TRUSTED_HOSTS)` after its sign-in
middleware, so the gate runs first and a foreign Host or forwarded header is refused
(400) before the analyst's identity is assigned. It installs no `LocalSessionMiddleware`:
the app's own origin check refuses another site's writes. Its tests are in
`tests/test_workbench_app_quotes.py`.

**Runtime local-file containment (`_path_resolution.py` + execution core)**
1. The execution root is the current project's root, installed by the entry point
   that started the work (the server for a request, the CLI for a command, a standalone
   run for its pipeline file, a worker for its request). HTTP routes require submitted
   `source_file` values to remain inside that project.
2. Every local runtime input field (`apiInput`/file or lakehouse `dataInput`,
   `externalFile`, model-score feature-contract files, and file-sourced
   optimiser artifacts) passes through `resolve_node_input_path`, which always
   holds both candidates inside the project root. Separator normalization happens before `Path`
   construction and `resolve()` follows symlinks before containment is checked.
   A path whose components include a DOS device name is rejected as
   `MalformedRuntimePathError` on **every** platform, using the same
   `is_windows_reserved_filename` predicate as the save-time guards. Windows
   resolves such a component to the device rather than to a file in its
   directory, so the path leaves its root and previously surfaced as a
   misleading containment failure, while the identical configured path was an
   ordinary file on Linux and macOS. Rejecting everywhere keeps one project
   behaving the same on every machine instead of failing only after it moves.
   The match is on the exact stem before the first dot, so `CONTRACT.json` and
   `COM10.json` remain ordinary names. Of the project-root and pipeline-directory
   candidates for a relative path, one that exists wins (a glob pattern exists where it
   matches a path, so a relative pattern anchors to the folder holding its files);
   when both do, the project root's wins, and when neither does the project-root
   candidate is kept. No caller chooses another order. Deploy's comparison of two
   copies (`_path_resolution.copies_differ`) holds every file a folder or glob copy
   names, followed through links, inside the project root before it opens any, and
   raises `RuntimePathOutsideProjectError` naming one that leads out.
3. `_builders._resolve_runtime_data_path` repeats the containment check against the
   current project's root at the final read seam.
   Database/Databricks/named-provider identifiers are not local path fields and
   retain their provider-owned external-resource semantics.
4. `_builders._build_data_input` invokes `_exec_user_code` exactly once for non-empty
   code after provider resolution. `DataOutputConfig` rejects `code`. Source-cache
   paths are derived only from validated digest/generation identifiers under the
   cache root; output execution validates both final and unique staging paths and
   rechecks containment before replace. Resolved secrets and live provider/cache
   objects are excluded from the user namespace, persisted metadata, and surfaced
   errors.

**Haute's temporary folder (`_temp_folder.haute_temp_root`)**
1. The root is `Path(tempfile.gettempdir()) / name`, the temporary folder read at each
   call (a test's redirect of it is followed), with *name* `haute-<os.getuid()>` on
   POSIX and `haute` on Windows.
2. On POSIX: `os.mkdir(root, 0o700)`, then `os.chmod(root, 0o700)` when this call made
   it (a umask cannot leave it otherwise); an existing root is not an error. Then
   `os.lstat(root)`, never following a link, must show a directory (`S_ISDIR`) owned by
   `os.getuid()` whose mode grants nothing to group or others
   (`st_mode & 0o077 == 0`), else `TemporaryFolderError`, naming the folder: a link or
   file there ("remove it"), another user's folder ("it belongs to user <uid>; remove
   it or set TMPDIR to a folder of your own"), or one open to others
   ("run `chmod 700 <root>`"). Haute never repairs a folder it did not just make.
3. On Windows the root is made with `mkdir(exist_ok=True)`; the user's temporary folder
   and its access list are the user's own, so no owner or mode is checked.
4. Callers join their own fixed names beneath the returned root and make them as they
   did: `artifacts/v1/<family>` (training and optimiser artifact roots),
   `project-locks/<hash>.lock`, `form-locks/<hash>.lock`, `output-locks/<hash>.lock`,
   `writers/<owner>.lock` and `incidents/<id>.txt` (a command outside a project).
   Anything beneath the root is reachable only by its owner, whatever its own mode.
   Each use calls it again, so a root removed or replaced after a first use is checked
   (or made private again) before the next: the form folder lock keeps one `FileLock`
   per lock file in the process, but finds that file through `haute_temp_root` at every
   call. A command's incident record treats a refused root, met choosing its folder
   outside a project or taking the process's writer lock for its write, as it treats an
   `OSError`: the record is printed with the reason.
5. The server's lifespan calls it first, so a refused root stops startup, and `haute
   serve` calls it before it starts the server, so the command ends with the message.

**`.gitignore` guard writer (`ensure_gitignore_guards`)**
1. If `project_dir/.gitignore` doesn't exist, write all `GITIGNORE_GUARD_ENTRIES`
   newline-joined (plus trailing newline) and return the full list as "added."
2. Else read existing content with `errors="replace"` (never raises on non-UTF-8
   bytes), split into a `set` of lines, and compute `missing` as the ordered
   subset of `GITIGNORE_GUARD_ENTRIES` not already present.
3. If anything is missing, append `"\n# Haute\n" + "\n".join(missing) + "\n"` to
   the file; return `missing` (empty list means byte-identical no-op).

## Edge cases and invariants

- **Polars spills only into the project's runtime storage.** Every process Haute starts
  sets Polars' spill directory to the project's `.haute_cache/polars-spill`, with spilling
  off and a small disk budget (`haute._polars_environment`), so Polars never writes into the
  system temporary folder from a Haute process, and a worker's folder is removed by its
  parent when the worker ends.
- **Containment compares resolved paths.** `contained_path` resolves both sides
  before `Path.is_relative_to`, which compares components (case-insensitively for
  Windows paths), so `..` segments, links and a sibling sharing a name prefix
  (`proj_evil` beside `proj`) cannot pass. A case-variant spelling on a
  case-insensitive POSIX volume is refused (fail closed), never accepted outside.
- **Restricted joblib loading is instance-scoped.** The restricted subclass
  preserves concurrent safety without a lock and without exposing a temporary
  process-wide shim to unrelated joblib callers.
- **The guard inspects calls by bare name only.** An alias (`f = input; f()`)
  passes the walk, and the namespace omits the four names, so the alias raises
  `NameError` when it runs. Reaching them deliberately (`import builtins`) is not an
  accident and is not stopped.
- **`safe_globals` never returns an aliased mutable namespace.** Each call builds
  a fresh `inner` dict copied from `_EXEC_BUILTINS`, copies its public names into the
  returned `ns` and sets `ns["__builtins__"] = inner` (so nested scopes like
  comprehensions resolve names correctly) — so mutating one exec call's builtins
  cannot leak into a subsequent `safe_globals()` call's namespace.
- **Restricted joblib loading has no fallback.** `joblib` is a required
  dependency, so a `joblib` that cannot be imported fails with the import's
  `ModuleNotFoundError`; the file is never read as a plain pickle instead, whose
  `safe_unpickle` would apply the project-root check `restricted_joblib_load`
  does not. An installed joblib with missing/incompatible private APIs fails
  loudly.
- **A validated-but-evicted cache entry is not "trusted by omission."**
  `_validation_cache` is bounded at 1024 entries; when it's flooded past that
  size, older entries (including ones already proven safe) are evicted and
  re-validated from scratch on next use rather than assumed safe — there is no
  code path that treats "not in cache" as "known safe."
- **IPv6 `Host`/`Origin` parsing handles the bracketed literal form
  correctly**, including rejecting malformed variants (`[::1]evil`,
  `[::1]:notaport`, a bracketed non-IPv6 literal like `[localhost]`) rather than
  silently accepting or crashing. `_normalise_authority` and
  `_origin_authority` return `None` for those inputs and catch `urlsplit` port
  failures.

## Error handling

- `UnsafeCodeError` (extends `HauteError`) — raised by `validate_user_code` for a
  server-stopping call and for unparseable code (chaining the `SyntaxError` as
  `__cause__`). Propagates uncaught through `_exec_user_code` except for the
  syntax-error case, which is unwrapped back to a plain `SyntaxError` before
  re-raising.
- `pickle.UnpicklingError` — raised by `_blocked_pickle_error` for every rejected
  pickle/joblib global, its message `Cannot load <file>: ...` naming the file, the
  rejected `module.qualname` and what the analyst can do (Control flow, Restricted
  pickle/joblib load, step 4), never Haute's source files. Not caught inside
  this component; propagates to the caller (`_io.load_external_object` and its
  callers).
- `TemporaryFolderError` (extends `HauteError`) — raised by `haute_temp_root` for a
  root that is not a private folder of the user's own. Propagates: the server's
  lifespan fails startup with it, a CLI command ends with its message, and a command's
  incident record outside a project says it could not be written and why.
- `PathOutsideProjectError` / `InvalidPathError` (`errors.py`) — raised by
  `contained_path` (and so `validate_project_path`); answered by
  the failure answers (`haute._failure_answers`) as 403 / 400 with the bare message. A caller with its
  own contract translates `PathOutsideProjectError` (see Containment callers);
  `InvalidPathError` propagates.
- `ValueError` — raised by `safe_joblib_load` when joblib exposes a legacy
  string-backed persistence format that cannot use the restricted unpickler. Not
  caught inside this component.
- `ModuleNotFoundError` — `joblib`, a required dependency, cannot be imported;
  propagated unchanged by `restricted_joblib_load` and `safe_joblib_load`.
- `RuntimeError` — raised when installed joblib lacks the private
  `NumpyUnpickler`/file-object validation APIs required to enforce the allowlist,
  or when its private unpickler constructor is incompatible with the supported
  joblib 1.x contract.
- Local-session/host failures never raise into application code — they are
  short-circuited as HTTP `400`/`403` `JSONResponse`s (or a plain-text `400` for
  the trusted-host check) or a WebSocket close before `accept()`; there is no
  exception type associated with a rejection at this layer.
- `_env.py` returns a default only for an unset variable. Explicit malformed,
  non-finite, zero, or negative values raise `RuntimeError`; an optional integer
  returns `None` only when the variable is absent.
- `ArtifactVersionMismatchError` (extends `HauteError`, defined in `_sandbox.py`) —
  raised by `_estimator_version_mismatch_is_an_error` during `safe_unpickle` or
  `safe_joblib_load` when a persisted scikit-learn estimator's `_sklearn_version`
  mismatches the installed library version. Propagates uncaught to the caller
  (`_io.load_external_object`).
- `ExecutionError` (extends `HauteError`, imported from `haute.errors`) — raised
  by `_exec_user_code` when the input name `'df'` conflicts with the reserved
  output name for polars node code, or when node code finishes without assigning
  its result to `'df'`. Propagates to the node executor or pipeline runner.
- `ensure_gitignore_guards` does not raise on non-UTF-8 existing `.gitignore`
  content (`errors="replace"` on read); ordinary filesystem errors (permission
  denied, disk full) propagate uncaught.

## Testing

- `tests/test_node_code_trust_boundary.py` — the ENG-T04 witnesses through the real
  `_exec_user_code` entry point: `input()`, `exit()`, `quit()` and `breakpoint()` are
  rejected before execution with a sentinel file untouched, ordinary Python (a class,
  `getattr`, `type`, `vars`, `global`, an import) runs in a node, a Polars transform
  runs, and (pinning the accepted trust decision, not a defect) a synthetic
  environment marker and an outside-project write remain reachable through the
  injected Polars module.

- `tests/test_host_binding.py` verifies loopback-only host validation, CLI/config precedence, trusted-host middleware, token non-exposure, and loopback URL formatting.

- `tests/test_sandbox.py` — the primary suite for `_sandbox.py`. `TestAccidentGuard`
  pins the guard: each server-stopping call is rejected, and classes,
  `global`/`nonlocal`, `getattr`/`type`/`vars`, imports, dunder access, `open` and a
  code-defined `input` pass and run. `TestSafeGlobals`, `TestSafeGlobalsIsolation` and
  `TestValidateUserCode` cover the namespace and the parse/cache behaviour;
  `TestBoundedValidationCache` pins the bounded cache. A "Gap analysis" section
  (`TestJoblibFindClassWeakerThanPickle`, `TestPickleAllowlistDotAnchoring`,
  `TestJoblibMonkeyPatchThreadSafety`) and the pickle classes pin the restricted
  unpickler. `TestNumpy1Pickles` loads an array, a float scalar and a dtype pickled by
  NumPy 1.26 (protocols 2 and 5, the bytes recorded in the test) through `safe_unpickle`
  with NumPy's deprecation warning made an error, and refuses a `numpy.core` name whose
  `numpy._core` form is not allowed; `TestBlockedPickleMessage` pins the refusal's words:
  the file and the rejected name, the remedy, and no Haute source file or allowlist.
- `tests/test_sandbox.py` — targets the *accept* arms of
  `_RestrictedUnpickler.find_class`/the restricted joblib subclass specifically (the exhaustive
  suite above concentrates on the *reject* arms): exact 2-tuple accepts for both
  the `_ALLOWED_PICKLE_GLOBALS` and `_ALLOWED_PICKLE_CLASSES` tiers, a hidden
  `joblib` failing `restricted_joblib_load` with `ModuleNotFoundError` for a file
  outside the project root (not with a containment refusal), and
  installed-private-API failure.

- `tests/test_user_exec_imports.py` — a structural regression pin (not a
  behavioral test of `_exec_user_code` itself): asserts no file under `src/haute`
  imports `_exec_user_code` from `haute.executor` (the old location) and that
  `haute.executor` does not re-export it, keeping the single canonical import
  path (`haute._user_exec`) from silently regressing after the module split.
- `tests/test_env_lazy_accessors.py` — unit tests for the three `_env.py` parse
  helpers directly, plus a parametrized behavioural sweep over lazy accessors
  and an AST-derived inventory of direct production environment reads. The AST
  guard resolves literal module constants and common `os` import aliases,
  requires positive numeric Haute knobs to use `_env.py`, and permits only a
  reviewed explicit exception set for semantics those helpers do not own. A
  new direct read therefore fails without updating a manually parallel list.
- `tests/test_gitignore_guard.py` — pins the guard-entry list's required
  contents (including the explicit "stable-layer JSON must NOT be ignored"
  assertion) and exercises `ensure_gitignore_guards`'s four behaviors: create,
  append-missing-only, no-op-when-complete, and non-UTF-8 tolerance.
- `tests/test_security_hardening.py::TestW8bLocalSessionProtection` — end-to-end
  `TestClient`/`websocket_connect` coverage of `_local_security.py` through the
  real FastAPI app: missing/empty token, foreign Origin, non-ASCII token bytes,
  malformed IPv6 Host/Origin variants, and a same-file check that a legitimate
  relative sink path *inside* the project root is allowed through once
  authenticated (proving the guards aren't over-broad). Also covers the
  project-root path-escape rejection at the executor level
  (`write_data_output`/`ValueError` match) as a companion to the HTTP-level checks.
- `tests/test_local_security.py` is the dedicated local-browser boundary suite:
  exact bootstrap Origin/Host matching, HttpOnly/no-store cookie creation,
  absent/mismatched/forwarded rejection, cookie-authenticated API/WebSocket
  success, absent-Origin WebSocket and query-token rejection, and a secret-corpus
  assertion over the served SPA and rejection surfaces. With the session gate
  switched off, a foreign Origin is still refused on a `POST` and a WebSocket
  handshake, while a loopback Origin and an absent one pass without a cookie, and
  `web_origin` equates an origin with and without its default port and refuses an
  opaque or pathed one.
- `tests/test_hosted.py` holds the hosted editor's cross-site rule (Trust boundary,
  Pages of other sites): its `TestCrossSiteRefusal` cases are in the
  [hosted-databricks-app](../hosted-databricks-app/low-level.md) Testing section.
- `tests/test_temp_folder.py` — on POSIX, the root and the folders and files its users
  make beneath it (an artifact directory, each lock, an incident) are owned by the
  user and the root is `0700`; a root that is another user's (`os.getuid` stood in), a
  link, a file or open to others is refused naming the folder, and so stops the
  server's startup and `haute serve`; a form lock taken before its root was removed
  makes it private again, and one taken before its root was replaced by a folder open
  to others is refused; an incident record says why it could not be written when the
  root cannot be made outside a project and when the writer lock is refused inside
  one; the Windows name and no ownership check there;
  and the scan that fails a `tempfile.gettempdir` call in `src/haute` outside
  `_temp_folder.py`.
- `tests/test_path_resolution.py`, `tests/test_path_resolution_properties.py`,
  `tests/test_execute_lazy_paths.py`, and the nested-input regressions cover
  direct eager/lazy containment, HTTP source confinement across pipeline,
  modelling, and optimiser route families, submodel flatten-before-validation,
  mixed separators, absolute/traversal/symlink escapes, and the explicitly
  selected direct-execution external-pipeline root exception.
- `tests/test_property.py` — metamorphic runtime-path properties: adding `.`
  components never changes the resolved file, parent traversal is always
  rejected, and DOS device names are rejected identically on every platform
  while names merely sharing a device prefix still resolve. The generated
  component strategy excludes device names, so the equivalence property states
  what it claims rather than colliding with that rejection.
- `tests/test_path_traversal_advanced.py` — adversarial config/model path resolution:
  symlink escapes, Windows mixed separators, null bytes, overlong paths,
  `config_path_for_node`, function-name lookup, and project-path edge cases.
- `tests/test_route_path_traversal.py` — route/config traversal regressions for
  optimiser save, submodel lookup/create/dissolve, dissolve-sidecar files, and the
  containment check.
- `tests/test_path_containment.py` — the containment matrix: for every caller in
  Containment callers, a `..` escape and a symlink escape are refused with the
  caller's own contract and an in-project path is accepted (a fixed path no input
  reaches, such as the assistant's session storage, has only the link case); the
  check's own policy (NUL byte, absolute input, resolution); and the marker scan,
  which fails on an `is_relative_to` or `commonpath` call in `src/haute` or
  `hatch_build.py` that is neither inside `contained_path` nor marked
  `# not contained_path:`. Deploy's shipped-data cases are in
  `tests/test_deploy_data_location.py`, and project knowledge's linked `docs/` and
  cache in `tests/test_assistant_project_knowledge.py`.
- `tests/test_write_sandbox_guard.py` and `tests/test_write_sandbox_lint.py` — prove
  restricted tests cannot write outside their per-test roots and statically enforce
  guarded filesystem APIs. The `strict` list in `tests/write_sandbox.toml` is the
  maintained converted-module index, and the CI `platform-smoke` lane exercises this guard on
  supported operating systems.
- Caller-level I/O/cache/executor regressions cover input/output traversal, symlink
  swaps, malformed cache digest/generation identifiers, staging-path containment,
  exactly-once input-code execution, output-code rejection, and secret-free
  namespaces/failures.

## Canonical sandbox payload

Under the [canonical-only format policy](../README.md#canonical-only-format-policy),
the sandbox accepts only the current generated payload namespace. Historical module aliases and
shim globals are removed; allow-list and containment behavior for the current payload is unchanged.
