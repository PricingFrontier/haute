# Pipeline Config — Low-Level Specification

## Module map

| File | Responsibility |
|---|---|
| `src/haute/pipeline.py` | `Node` / `NodeRegistry` / `Pipeline` / `Submodel`: the decorator API, `connect()`, the standalone `run()`/`score()` executor, `to_graph()` (live-object → React-Flow dict). A configured node's `Node` classifies its function as a declaration or a hook at registration (`function_kind`) and runs its configured work through `run_configured_node`; `_runs_node` is what a configured node's decorator returns. `Pipeline` takes a keyword-only `global_constants` argument (only `config/global_constants.json`), and every registry's `global_constants` property returns the standalone sentinel; `Pipeline.run(source=...)` and `score()` call each node function as a copy that binds the run's constants (`Node._invoke`, `Pipeline._run_constants`). |
| `src/haute/_node_bindings.py` | The one rule binding a node's parameters to its inputs (READ-01): `input_parameters` gives the parameters that name inputs and whether the decorator takes the first (a frame hook's `df`; a Data Input hook's `df` names none); `bind_node_inputs` returns the inputs in the order the parameters read them, or raises naming the node and the parameter. The parser (`src/haute/_parser_bindings.py`) and the standalone run (`src/haute/pipeline.py::_bind_edges`) both call it. |
| `src/haute/_standalone_nodes.py` | What each configured node type does in a standalone run or score: `run_configured_node(node_type, kind, name, config, fn, frames, pipeline_dir)` performs the node's work through `_STANDALONE_WORK`, a `node_type_table` with one handler per node type calling the shared helper canvas execution uses (`resolve_api_input_from_config`, `resolve_data_input_from_config`, `constant_frame`, `select_live_switch_input`, `execute_edge_join`, `apply_banding_from_config`, `apply_rating_step_from_config`, `expand_scenarios_from_config`, `score_from_config`, `apply_optimiser_apply_from_config`, `assemble_output_from_config`, `selected_input_index`, `load_external_object_from_config`; a structural type or the Transform has no standalone behaviour); `is_configured` says whether a registered node's decorator acts on its settings (`_ALWAYS_CONFIGURED`: an Edge Join, and an Explore, which a run refuses without its sidecar; any other configured type once it names `config=`); `function_kind` classifies a function as a declaration or hook; `has_empty_body` recognises a body that does nothing from its bytecode; `pipeline_directory` finds the directory a function's `config=` paths resolve against (the defining file's directory joined with its registry's `pipeline_dir`); `seeded_workbench_input_tables` gives the tables of a Workbench Input a score seeds with frames, its sidecar read and given the project form's tables. |
| `src/haute/_config_builder.py` | The config of a node that keeps its settings on its decorator, an Edge Join or a transform, from the decorator kwargs and function body (`_build_node_config`, reading `_DECORATOR_CONFIG`); sidecar resolution, an Explore node's included (READ-43), the steps rebuilt from a stepped node's body (`_with_lifted_steps`, READ-44) and the parse-time `contract=` cross-check (`_resolve_node_config`; `_PARSE_TIME_CONTRACT` derives a Model Scoring's outputs alone, and `_AFTER_PARSE` holds a type's last parse step: a Source Switch's inputs, an Edge Join's required order). For Live Switch nodes, `config["inputs"]` records only positional edge parameters (frame labels for apiInput edges, sanitised source labels otherwise), the same strings referenced by the input-to-scenario mapping; keyword-only configuration parameters are excluded. It consumes the per-type user-code extractors from `src/haute/_code_extraction.py` (owned by [codegen](../codegen/low-level.md)). |
| `src/haute/_config_io.py` | Sidecar JSON path conventions (`NODE_TYPE_TO_FOLDER`), read/write helpers (a node's JSON config is read as strict UTF-8 by `_load_json_object`, and a byte that is not UTF-8 is a `ConfigError` naming the file and the byte; `node_configs_read_through` installs another byte reader for a block, which editor recovery uses so its revision authenticates the config bytes it read; `node_config_json` is the one sidecar text every save path writes), `collect_node_configs` (graph → sidecar files), per-type validation/normalisation of canonical configs (`_SIDECAR_CODECS`, each type's sidecar form: how it is read back, checked and written, the settings it leaves out at their default, and its records written one to a line: a Banding's bands, a Rating Step's grids, a Constant's map, a Quote Input's columns, an Explore node's settings), and the Windows-reserved-filename guard. It also owns the global constants file: `parse_global_constants` validates its strict UTF-8 bytes (which `src/haute/parser.py::load_declared_global_constants` reads) and `global_constants_json` writes it canonically. |
| `src/haute/_typed_numbers.py` | The one grammar for a typed number, the server's half (specs/frontend-shared high-level, "Typed numbers"): `TYPED_SPACES` and `trim_typed`; `read_typed_number` and `read_typed_whole`, the numeric field's reading; `setting_number`, a numeric setting held as a JSON number or as typed text (a Rating Step's relativities, Default and base value, a Banding rule's thresholds); `canonical_number` and `canonical_text`, a number's canonical text both ways (a Constant's values, a Banding sidecar's band edges); `number_text`; `constant_value` and `ConstantValueError`, the Constant's reading. Held with `frontend/src/utils/typedNumbers.ts` to `frontend/src/utils/__tests__/fixtures/typedText.json` by `tests/test_typed_numbers.py`; `scripts/mypy_typed_numbers.py` refuses `float`, `int` and `Decimal` on text outside it but its named exceptions. |
| `src/haute/_constant_config.py` | A Constant node's sidecar as a map from each constant's name to its value (READ-28): `constant_held(name, value)`, a value as it runs and as the sidecar holds it (`haute._typed_numbers.constant_value`, refused as a `NodeConfigError` naming the constant when no column can hold it), from which the node's frame builder in `src/haute/_node_apply.py` builds each column too; `constants_for_sidecar` writes the editor's list of `{name, value}` entries as that map, each value as `constant_held` holds it, and `constants_from_sidecar` reads it back, a number as its canonical text (`canonical_text`), refusing the list form an earlier Haute wrote with a message naming the map form. Called by the node config module, `src/haute/_config_io.py`, on every Constant sidecar written and read. |
| `src/haute/_json_files.py` | The one printer of every JSON file Haute writes (READ-10): `render_json(value, one_line=, vertical=)` indents two spaces, keeps keys in the order given and text as typed (`ensure_ascii=False`), writes a list or mapping of numbers alone on one line unless `vertical` names it, and puts on one line whatever `one_line` names; `at(*patterns)` names places by key path, `ANY` (`*`) matching any key or index; `render_json_bytes` gives the UTF-8 bytes with a final newline. Node sidecars, global constants, the editor's sidecar, the workbench form folder and test quotes are written through it. |
| `src/haute/_global_constants.py` | Global constants analysis and the standalone sentinel: `code_constant_reads`, `step_constant_reads`, `node_code_sources` and `node_constant_reads` (what a node reads, from its steps' Constant operands and the AST of its code, or `EVERY_CONSTANT`), `code_binds_global_constants`, `preamble_binds_global_constants`, `module_binding_lines` and `is_generated_binding` (what would shadow the reserved name), `STANDALONE_GLOBAL_CONSTANTS`, the sentinel every registry's global-constants property returns, `reference_problem` and `node_step_constant_problems` (whether a step's Constant operand can read its constant: defined, of a type its slot takes, and at least zero for every source where required), and the run-time table: `GlobalConstantsNamespace` (one source's values and its per-code views), `node_code_globals`, `bind_code_view`, `function_constant_reads` and `bind_function_view`. |
| `src/haute/_node_config_models.py` | Each node type's config model: its config `TypedDict` (Quote Input, Workbench Input and Output, the Data Input and Data Output provider branches, Transform, Edge Join, Model Score, Banding, Rating Step, Quote Response, Explore, Load File, Source Switch, Model Training, Optimiser, Optimiser Apply, Scenario Expander, Constant, Submodel, Submodel Port) and the nested shapes it holds, each closed (`extra="forbid"`) and strict under Pydantic, with each key's description as its attribute docstring; `NodeConfigModel` (the node type, its shape, its `TypeAdapter`, its declared keys, and its `check`, `check_inputs` and `completeness` hooks into the engine's value rules); and `NODE_CONFIG_MODELS`, one per `NodeType`, complete at import. |
| `scripts/generate_node_config_reference.py` | Writes each node reference page's config-keys table (`docs/building-models/nodes/*.md`, between `<!-- config-keys:start -->` and `<!-- config-keys:end -->` inside its "In the pipeline file" note) from the node type's config model: one row per key, a nested key under its parent's path (`factors[].banding`), its type in words and its attribute docstring, a provider branch's own key naming its branches, the universal keys last and a workbench node's form-given keys left out; `--check` fails when a page's table is stale. `NODE_REFERENCE_PAGES` is the one map from node type to page. |
| `src/haute/_config_validation.py` | `validate_node_config`, the one validation boundary over `NODE_CONFIG_MODELS`; `selected_input_index` (the input a `selected` pass-through returns, resolved by `resolve_optimiser_data_input`); and `CONFIG_REFUSALS`, every error it raises for a refused config, which each boundary answers as the request's refusal; `VALID_KEYS` (each node type's declared keys, from its model), `unrecognized_config_keys` and `reject_unrecognized_config_keys`. `removed_node_instance_error` supplies the shared refusal and one-node-submodel remediation; `reject_removed_config_keys` refuses ordinary-node `instanceOf` and each type's retired fields (`REMOVED_CONFIG_KEYS`), `reject_form_given_keys` a workbench node's `FORM_GIVEN_KEYS`, `validate_optimiser_input_selectors` checks a type's exact-edge selectors (`_INPUT_SELECTORS`), and `reject_removed_node_reuse_kwargs` refuses the removed keywords in parsed and live node decorators. |
| `src/haute/_keyword_parameters.py` | A code transform's keyword-only parameters: `keyword_parameters_from_signature` (the parse's record and located refusal), `validate_keyword_parameters` (a submitted config's contract), `reject_input_named_keyword_parameters` (codegen and the builder) and `keyword_parameter_values` (the values a run binds). |
| `src/haute/_polars_steps.py` | Low-code Polars step schema: `validate_polars_steps`, `render_polars_steps` (one statement per structured step, laid out over several lines by `src/haute/_polars_steps_layout.py` when its single-line form does not fit in 88 columns at the function body's indentation, optional input-name validation, a required `start` mode of `input` or `frame`, `PolarsStepError` with the step index; a structured step's optional `comment`, its comment and blank lines verbatim with each line ending in a newline, printed above its statement and outside the step's line range, each line empty or a comment with no whitespace at its end; a free-code step holding only comments accepted, one holding nothing refused; `MAX_EXPR_DEPTH` counting a chain of one operator as one level, where a binary's left operand is a binary of the same operator among `+ - * / // %`, never regrouped; and a variable step refused when a free-code step above it binds its name, read by `_code_bound_names`), `stepped_surface_for` (each stepped node type's `src/haute/_node_specs.py::SteppedSurface` from `src/haute/_node_specs.py::STEPPED_NODE_TYPES`: start mode plus input eligibility `edges`/`none`; a message about a node's steps names it by its specification's display name), `step_input_names`, `is_stepped_config`, `stepped_surface_allows_input_references` (the gate for rewriting step references on a rename), `referenced_step_inputs`, `rename_step_inputs` for boundary renames, `OPERAND_KINDS` (a column, a literal, a nested expression, a step variable or a global constant; a Constant operand renders as the bare `global_constants.<name>` in value position and `pl.lit(global_constants.<name>)` in expression position, checks only the name rule, and is reported in `RenderedSteps.constant_references` as a `ConstantReference` with its step, the `CONSTANT_TYPES` its slot takes, a string operator's value taking `text` and a typed function argument following its expected type, and whether every value must be at least zero), and `resolve_free_code_columns` (the schema of `df` after each free-code step, for the free-code columns endpoint, which runs it in the interactive preview worker: the rendered prefix run through `_exec_user_code` over empty frames of the columns the editor supplied and only its schema read, or a one-line reason when it cannot be resolved). `render_polars_steps` keeps each rendering by its arguments' exact structure (`_RENDERED`, the 512 most recently used): a rendering depends on nothing but its arguments, and a pipeline's step lists are rendered by several readers on every preview and every quote (three times a node on a preview, twice on a quote, 250 ms of a preview of 21 stepped nodes). The key (`_render_key`, `_exact`) tells apart what equality would merge and the renderer would not: every scalar carries its type and a float its printed form (the integer 1, the float 1.0 and the boolean true are three renderings, as are zero and negative zero), a mapping keeps its order, a list is not a tuple, and the input names are a set, as the renderer reads them. Arguments that are not exactly JSON types (a string subclass, a tuple, a key that is not a string, names in anything but a list or tuple) are rendered every time, and a refusal is never kept, so a broken step list names its step each time. Consumed by the node data model, the parser, the executor builder, codegen, the save service, the assistant's authoring checks, the deploy interceptors, submodel flattening, and the render endpoint. |
| `src/haute/_polars_steps_lift.py` | The step renderer's inverse (READ-21), with which READ-22 rebuilds a stepped node's steps on load. `lift_steps` rebuilds the steps from a body: a statement becomes a step only when the renderer, placing that step after the steps rebuilt before it, prints exactly the statement's text, the comment and blank lines above it becoming the step's `comment`; each run of other statements, with the comments and blank lines among them, becomes one free-code step; comment lines after the last statement become a comment-only free-code step; the result must render back byte for byte, trailing newlines apart, or `StepLiftError` is raised. `canonical_steps` gives the canonical form a step list rebuilds as (`specs/codegen/structured-syntax-boundary.md`, Rebuilding steps from code). |
| `src/haute/_polars_steps_layout.py` | `restyle_statement` rewrites one rendered structured-step statement in common Python style on one line: `ast.unparse` keeps exactly the brackets operator precedence needs, every string takes double quotes unless single ones need fewer escapes, and every number keeps the text the statement writes it as, in ruff's form (`number_spelling`), so a number the renderer writes as its `text` stays so (CGEN-09); the rewrite must parse to the same syntax tree or it is refused. `layout_statement` restyles, then lays out the statement through the document printer shared with codegen (`src/haute/_source_layout.py`) as `ruff format` lays it out inside a function body at its default 88 columns: the last call's brackets break first, a list or dict that still does not fit puts one entry per line with a trailing comma, a call chain with two or more links after a call or parentheses breaks before each such link (ruff's fluent layout), a binary expression breaks before its weakest operators, a long name or literal on the right of `=` is parenthesised only when that makes it fit, and doubled parentheses collapse to one pair. One choice is the renderer's own: a broken call always puts one argument per line with a trailing comma, where ruff would keep arguments that fit on one indented line together, and ruff keeps that layout because it reads the trailing comma as a magic trailing comma. The rendered body, indented as a function body, is therefore a fixed point of `ruff format --line-length 88` with its default quote style. It parses only the renderer's closed vocabulary and refuses anything else with a value error; free-code steps never pass through it. |
| `src/haute/_builders.py` | Cross-component dependency owned by [execution-engine](../execution-engine/low-level.md): pipeline configuration consumes its `NODE_REGISTRY` registration contracts. |
| `src/haute/_node_builder.py` | Cross-component dependency owned by [execution-engine](../execution-engine/low-level.md): pipeline configuration documents its builder-interception seam. |
| `src/haute/_contracts.py` | Pipeline-config-owned `Contract`/`ColumnContract` model and registry-backed `get_node_contract()` lookup used by parse-time validation and execution. |
| `src/haute/_node_type.py` | `NodeType`, the node-type enum, alone in a standard-library-only leaf so the specification below can import it without the cycle through `haute._types` (which imports `haute._graph_utils` before it would define the enum); `haute._types` re-exports it. |
| `src/haute/_node_specs.py` | The node specification: `NodeSpec`, `NODE_SPECS` (one entry per `NodeType`, validated at import), `node_spec` and `known_node_spec` (no entry for a value that is not a node type, which only recovery and unset string arguments meet), the derived category views (`REQUEST_INPUT_NODE_TYPES`, `RESPONSE_NODE_TYPES`, `SINK_ONLY_NODE_TYPES`, `SOURCE_NODE_TYPES`, `CODE_NODE_TYPES`, `STEPPED_NODE_TYPES`, `STANDALONE_PASSTHROUGH_TYPES`, `PASS_THROUGH_NODE_TYPES`, `WORKBENCH_NODE_TYPES`, `STRUCTURAL_NODE_TYPES`, `SINGLETON_NODE_GROUPS`, `SINGLETON_NODE_NAMES`, `REQUEST_INPUT_KINDS`, the decorator and sidecar-folder maps, `DEFAULT_NODE_TYPE`), `singleton_name_problem`, and `node_type_table` (a concern's exhaustive per-type table). Imports only `haute._node_type` and the standard library. |
| `src/haute/_registry.py` | Pipeline-config-owned `NODE_REGISTRY` storage shared with execution and codegen: each node type's callables (exec builder, code template, column contract). |
| `src/haute/_graph_builders.py` | AST node-skeleton discovery separated from resolution; the strict builder resolves every skeleton fail-loud before producing canonical `GraphNode`/`GraphEdge`, while editor recovery resolves skeletons independently. |
| `src/haute/_pipeline_recovery.py` | [server-api](../server-api/low-level.md)-owned editor-only recovery orchestration and availability diagnostics, forbidden to canonical parser consumers. |
| `src/haute/_graph_shape.py` | Topology-only invariants independent of any single node's config (`validate_graph_shape_contracts`, `validate_pipeline_graph_shape_contracts`), including submodel child graphs. |
| `src/haute/_scaffold.py` | `haute init` template strings: `haute.toml` (`haute_toml` for an automated project, `workbench_haute_toml` for a workbench one), `.env.example` (`env_example`, `app_env_example`), `connections.toml` (`connections_toml`), CI YAML for 3 providers × 7 deploy targets (`ci_files`, which `haute ci update` also writes) and a workbench project's for 3 providers (`workbench_ci_files`, likewise), the CI secrets a target or an app host needs and their `.env.example` placeholders (`ci_secret_names`, `env_example_placeholders`), whose of the two a project's CI reads (`ci_credentials`), starter pipeline/tests/utilities, pre-commit hook. |
| `src/haute/_ci_environment.py` | A CI job's environment read as its provider means it: `drop_unexpanded_macros` removes each variable whose value is its own Azure DevOps macro, `$(NAME)`, which a step given `NAME: $(NAME)` holds for a variable the pipeline lacks, and `missing_credentials_hint` words what a CI job with no MLflow credentials has to add (**What resolving a pipeline reads**, below). |
| `src/haute/_scaffold_files.py` | How `haute init` writes a project's files (READ-03): `lf_bytes` and `write_lf` write UTF-8 text with LF line endings whatever the platform, and `ensure_gitattributes` adds to the project's `.gitattributes` each of `GITATTRIBUTES_ENTRIES` it lacks (LF for the Python, JSON, TOML, YAML and Markdown files, the LightGBM model text (`*.lgbm`), the pre-commit hook and `.env.example` Haute writes, and `requirements.lock.txt` (`REQUIREMENTS_LOCK_FILE`), CSV left out, `uv.lock` and `requirements.lock.txt` marked generated), answering what it added. |
| `src/haute/_package_lock.py` | `haute ci lock`, CI's half of the package lock of a project whose computers bar uv (`[ci] requirements_lock`): `check_lock(project_root, say, provider=...)` locks with uv (`haute.deploy._lock.run_uv`), exports `requirements.lock.txt` (`REQUIREMENTS_LOCK_EXPORT`), compares both with HEAD and, when either differs, writes them with their key to `CI_LOCK_FOLDER` (`haute-lock/`) for the Package lock run (GitHub's `lock.yml` workflow, the Azure DevOps pipeline's Package lock stage) to keep as its artifact, and says what to press in the editor; a folder an earlier run left is removed before uv runs; it refuses a GitLab project, which has no CI lock. |
| `src/haute/_without_uv.py` | What a message suggesting a uv command adds for a computer whose policy bars uv: `ADD_WITHOUT_UV` after a `uv add` (add it to `pyproject.toml`, which CI locks) and `SYNC_WITHOUT_UV` after a `uv sync` (reinstall from `requirements.lock.txt`), so no hint offers a pip command as doing what the uv one does. |
| `src/haute/_project_python.py` | The project's Python, one version for local development, CI and the deployed model: `.python-version`'s pin, else the Python Haute is running on, else, when `requires-python` excludes that, the lowest release it admits, the last two at minor precision only when it admits the whole minor (`project_python_version`, which `haute init` and `haute ci update` write to `.python-version` when there is none and pin CI to, and `haute init` a container's base image), the deployed model's Python (`deployed_python_version`), the checks deploy runs on the interpreter and a container's base image (`deploy_python_mismatch`, `admits`, `base_image_python_version`), and `ProjectPythonError` for a declaration it cannot read or that contradicts the other. |
| `src/haute/_project_settings.py` | The one parse of `haute.toml`: `read_project_settings(folder)` (the file read now, none without one) returns `ProjectSettings` (`path`, `text` with a leading byte-order mark taken off, `table(name)` a copy of a top-level table, `document()`, `path_setting(table, key)` a path setting by the node-path rule (`PATH_SETTINGS`: `[project].pipeline`, `[test_quotes].dir`, `[mlflow].folder`; a backslash a separator), `configured_pipeline`); a file that is not UTF-8 (named by byte position), malformed TOML (TOML's line and column), an unknown table or key across the whole file (`_schema`, the assistant's and the workbench's key sets imported from their readers, a sub-table the project names, a workbench environment's, checked against one schema, a key refused in its reader's own words), a table that is not one, a path that is not text or starts or ends with a space, or a configured pipeline outside the project raises `ProjectSettingsError` (a `ConfigError` carrying `path`, `text`, `line`, `column`). `settings_path`/`has_settings` name the file; `write_settings_text` (a whole file, checked) and `write_settings_table` (one table replaced through tomlkit, the rest kept) are its writers; `settings_text_with(folder, table, key, value)` is the text with one key of a top-level table set through tomlkit, in the shape the file gives the table (a header, only its sub-tables' headers, a header other tables split from its sub-tables, whose first part takes the key, or inline) and the table made where there is none, the rest of the file, the table's other keys, its sub-tables and comments kept, checked by the one parse and refused when the key does not read back set and written by no one here (the editor's offer to have CI make the package lock writes it with the files it goes with). Nothing is cached: each call reads the file. |
| `src/haute/_project.py` | The one finder (`find_project_root(start)`: the first folder at or above *start* holding a `haute.toml`, none without one, `ProjectOutsideGitError` for one outside a git repository; `get_project_root(start)`, which raises `NoProjectError` where none is found; `is_haute_project`), the configured pipeline checked (`configured_pipeline_file(root)`: `PipelineFileError` for a file missing, unreadable (with the system's reason), or, only for a file read without `haute.Pipeline`, not a pipeline; the extension in any letter case) and pipeline-file resolution (`resolve_pipeline_file(path)`, 4-tier fallback in a folder; the CLI passes the shell's working directory when no path is given). |
| `src/haute/_project_context.py` | The project a call works in. `ProjectContext` (frozen, slotted, picklable: the absolute, resolved `root`; `ProjectContext.at(root)` takes the root as given; the `pipeline_dir` property reads the root's `haute.toml` through the settings parse when used: the folder of `[project].pipeline`, or the root without one, a file the parse refuses raising the parse's refusal), `find_project(start)` (the finder's project, or none without a `haute.toml`), `resolve_project(start)` (the finder for a caller that needs a project, raising where none is found), `project_scope(context)` (a context manager over one `ContextVar`, the one accessor's installer) and `current_project()` (the installed context, `NoProjectContextError` when none; `installed_project()`, for an entry point that installs its own, reports that nothing is installed instead of raising), `standalone_project_scope(source_file)` and `project_holding(folder)` (a standalone run's or a file-given CLI command's project: an installed one, else the project holding the file's folder, else that folder when no `haute.toml` is above it, a `haute.toml` outside git refused; no file: the working directory, the one entry-point read of it), `graph_pipeline_dir(graph)` (the folder of `graph.source_file`, a relative one under the project root), `context_thread` (a `threading.Thread` running its target in a copy of the starting context) and `ProjectContextMiddleware` (ASGI, installs an app's context for every HTTP request, websocket and lifespan). |
| `src/haute/_project_layout.py` | The project's folder layout: `FILES_FOLDER` (`files`, the name of the pipeline folder's versioned files folder and of the project root's local one), `PIPELINE_FILES_SUBFOLDERS` (the pipeline folder's `files/` holds `data/`, `models/` and `params/`), `LOCAL_FILES_SUBFOLDERS` (the root's unversioned `files/` holds `data/` and `outputs/`), `LOCAL_OUTPUTS_FOLDER` (`files/outputs`, where runs write a bare filename), `VERSIONED_FILE_LIMIT_BYTES`, `versioned_name` (whether a path names a file the project versions through Haute), `pipeline_folder` (the configured pipeline folder when it lies below the project root), `pipeline_files_folder` and `default_model_folder`. |
| `haute.toml` (repo root) | Concrete instance of the schema emitted by `src/haute/_scaffold.py::haute_toml`, read by `src/haute/_project_settings.py::read_project_settings`, the one parse behind pipeline binding, `src/haute/_project_context.py::ProjectContext.pipeline_dir` and every table's reader. |

## Key types and data structures

- **`Node`** (dataclass, `src/haute/pipeline.py`) — `name`, `description`, `fn`, `is_source`,
  `config: dict`, and `kind` (`"transform"`, `"declaration"` or `"hook"`, fixed at
  registration). Derived properties: `is_deploy_input` (the node's type is a request input, a Quote
  Input or a Workbench Input: `REQUEST_INPUT_NODE_TYPES`; no keyword marks another type as
  one), `is_live_switch`, `n_inputs`, `input_arity` (an `_InputArity` computed by
  inspecting `fn`'s signature — keyword-only params are config, not edges; positional params
  with defaults are optional edges; a hook's `df` stands for its first input, and a source's
  arity is zero). `__call__` validates the number of wired DataFrame arguments against
  `input_arity`, then calls a transform's `fn` directly; for a configured node it runs the
  configured work and returns it for a declaration, or calls the hook with it.
- **`_InputArity`** (frozen dataclass) — `min_inputs`, `max_inputs: int | None` (`None` means
  unbounded via `*args`). `accepts(received)` / `describe()`.
- **`RegisteredEdge`** (frozen dataclass) — `source`, `target`, `source_port`, `target_port`:
  the in-memory edge representation `NodeRegistry`/`Pipeline` operate on. Distinct from the
  Pydantic `GraphEdge` (`haute._types`) that `_graph_builders.py` produces for the parsed
  source graph.
- **`RegisteredSubmodel`** (frozen dataclass, `src/haute/pipeline.py`) — `definition` (the
  `Submodel` the pipeline file imported), `name`, `instance_of: str | None`, and
  `registered_in: str | None` (the `__file__` of the module that made the registration): one
  submodel occurrence registered on a pipeline.
- **`NodeRegistry`** — base class for `Pipeline` and `Submodel`; holds `_nodes: list[Node]`,
  `_node_map: dict[str, Node]`, `_edges: list[RegisteredEdge]`,
  `_submodel_registrations: list[RegisteredSubmodel]`.
- **`Pipeline(NodeRegistry)`** — adds `run()`, `score()`, `to_graph()`, `submodel()`,
  `submodel_registrations`. A live
  `Pipeline.submodel(definition, /, name, *, instance_of=None)` call takes the definition a
  pipeline file imports, `from modules import <module>` then `<module>.submodel`, positionally
  (so a `file=` keyword is Python's own `TypeError`). It raises
  `TypeError` for a string, the removed file-path form, with a message naming the import
  form, and for anything else that is not a `Submodel`, such as the module itself. It then
  validates that `name` is a non-empty unpadded string and a canonical identifier, is not a
  reserved or built-in name (`reserved_or_builtin`), comes, when its defining file is in a
  `modules` folder, from the one beside the registering pipeline (`ImportError` otherwise: a
  process that imported another project's `modules` first gets that project's module from
  Python's cache), and does not equal, ignoring case, a
  registered node name or an existing registered submodel name, and that `instance_of` (when
  provided) is a non-empty unpadded string (the signature has no `definition_id=`,
  `instance_id=`, `alias=` or `label=`, which the static parser refuses too). It appends
  `RegisteredSubmodel(definition, name, instance_of, registered_in)` to
  `_submodel_registrations`; it does not register the `Submodel` object's nodes onto the live
  `Pipeline`, which `run()` and `score()` expand (below). Static parsing reads the same imports
  and registrations from the source, importing nothing, into the hierarchical/flat graph used
  by the full executor.
- **`Submodel(NodeRegistry)`** — no `run`/`score`/`to_graph`. Its constructor requires keyword-only
  arguments `definition_id: str`, `input_ports: list[dict | SubmodelInputPort]`, and
  `output_ports: list[dict | SubmodelOutputPort]`. `definition_id` must be a non-empty unpadded string.
  Ports are validated into `SubmodelInputPort` (`name`, `targets`) and `SubmodelOutputPort` (`name`, `source`)
  models, exposed as `definition_id`, `input_ports`, and `output_ports` defensive-copy properties;
  a port declaring `label` or `portId` raises `ValueError`.
- **`NodeBuildContext`** (frozen dataclass, slots — `src/haute/_builders.py`, owned by
  execution-engine) — the parameter bundle
  shared by every per-type exec builder: `node`, `source_names`, `source_ids`,
  `target_handles`, `row_limit`, `node_map`, `orig_source_names`, `preamble_ns`, `source`,
  `upstream_ids`, `required_output_columns`, `reuse_loaded_model`, `execution_profile`,
  `source_ports`. `func_name` and `config` are derived properties.
- **`ColumnContract`** (`src/haute/_contracts.py`) =
  `tuple[set[str] | None, set[str] | None]` — `(produced, referenced)`;
  `None` on either side means opaque for that side. `OPAQUE_CONTRACT = (None, None)` is the
  explicit "declared opaque" sentinel, distinct from "no contract registered at all".
  `Contract` mirrors it and adds `optional_inputs`: columns a node reads when its input has
  them and never requires (a Model Score's exposure offset, which a quote without it prices as
  a full policy term; an additive offset stays a required input). The tuple form folds them into the referenced side, so projection keeps them
  where they exist; `Contract.inputs`, which the boundary check enforces, excludes them. A
  registered callback returns the tuple, or a `Contract` when it has optional inputs.
- **`NodeSpec` / `NODE_SPECS`** (`src/haute/_node_specs.py`) — the node specification, the index
  of a node type: one frozen, slotted `NodeSpec` per `NodeType` holding every fact about the type
  that more than one module reads, in one literal table (`NODE_SPECS`, a `MappingProxyType`).
  `node_spec(node_type)` returns an entry and raises `KeyError` for an unknown type;
  `known_node_spec(value)` returns `None` instead, for the places that legitimately meet a value that
  is not a node type (a recovered file's node of a type this install does not know, an unset `str`
  argument). A validated node's type is read with `node_spec`. A field with
  a default is defaulted only where the default means the type has none of it. The fields:
  - `node_type`.
  - `display_name`: the editor's name ("Quote Input", "Transform", "Model Scoring", "Load File",
    "Expander", ...), held equal to `frontend/src/utils/nodeTypes.ts`'s `NODE_TYPE_META[...].name`
    by test. It replaces the assistant's display-name table and the stepped-surface labels, so the
    assistant and the messages about a node's steps name a type as the editor does ("Load File" for
    "External File", "Model Scoring" for "Model Score", "Expander" for "Scenario Expander"). Other
    messages keep their wording.
  - `decorator`: the `pipeline.<decorator>` name, `None` for the Submodel and its Port.
  - `sidecar` and `config_folder`: where the settings live. `required` with a `config/<folder>/`
    for the 17 sidecar types, Explore's included (READ-43); `decorator` for the Edge Join, whose
    settings are decorator keywords, and the Transform, whose steps are its code (READ-22) and whose
    column settings are decorator keywords; `none` for the Submodel and Port.
  - Graph role (booleans):
    - `request_input`: Quote Input, Workbench Input.
    - `response`: Quote Response, Workbench Output.
    - `source`: the configured sources, a source whatever their function's signature (the request
      inputs, Data Input, Constant).
    - `sink_only`: nothing may be wired downstream (Quote Response, Workbench Output, Data Output,
      Explore, Model Training, Optimisation).
    - `structural`: Submodel, Port.
    - `workbench`: Workbench Input and Output, given their tables from the form.
  - `inputs`: how many inputs the type takes, descriptively (no backend validation follows from it).
    - `none`: the sources.
    - `exactly_one`: Data Output, Explore, Banding, Expander, Rating Step, Model Training, Model
      Scoring.
    - `exactly_two`: Edge Join.
    - `zero_or_more`: Load File.
    - `one_or_more`: Transform, Quote Response, Workbench Output, Source Switch, Optimisation, Apply
      Optimisation, Submodel.
    - `structural`: Port.
    - The editor's `maxInputs` is `1` exactly for `exactly_one` and `2` exactly for `exactly_two`,
      held by test.
  - `input_count_enforced`: Explore alone. The saved graph must give it exactly its one input,
    which its function binds as `df` (`_graph_shape`'s check).
  - `input_roles`: the target ports a two-input type's edges carry (Edge Join `("base", "join")`).
  - `input_selectors`: the config fields that name an input (Optimisation `data_input`,
    `banding_source`, `analysis_input`; Apply Optimisation `ratebook_input`).
  - `pass_through_selector`: the field naming the input a `selected` pass-through returns
    (Optimisation `data_input`).
  - `scenario_router`: Source Switch. `runs_unconnected`: Workbench Output.
  - `singleton_group`: `request_input` (Quote Input, Workbench Input) or `response` (Quote Response,
    Workbench Output). A pipeline holds at most one node of a group.
  - `singleton_name`: the one name a singleton group's type has, since a pipeline holds one
    (READ-46): `quote_input`, `workbench_input`, `quote_response`, `workbench_output`.
    `singleton_name_problem` gives the refusal of any other name, naming the type by its
    `display_name`.
  - `code`: where the user's code lives.
    - `transform`: the Transform, whose function is the code.
    - `frame_hook`: Data Input, Rating Step, Model Scoring, Expander, Explore, whose hook
      post-processes `df`.
    - `object_hook`: Load File, whose hook receives the loaded object as `obj`.
    - `none` otherwise.
  - `stepped`: the `SteppedSurface` (`start`, `inputs`) of a type authored with structured steps
    (Transform, Data Input, Load File, Rating Step, Model Scoring, Expander, Explore), `None` otherwise.
  - Runtime:
    - `behavioural`: a stateful transform whose standalone run must route through the executor's
      shared helper.
    - `recompute_cost`: `cheap`, `costly`, `code` or `source`.
    - `slice_transparent`: false only for the Expander.
    - `pass_through`: the builder returns an input unchanged. `first` for Data Output and Model
      Training; `selected` for Optimisation; `none` otherwise.
    - `standalone_passthrough`: a standalone run returns an input (Data Output, Explore, Load File,
      Model Training, Optimisation).
    - `batch_scored`: Model Scoring, whose scorer scores its input a batch at a time and drains its
      whole output into a capture of its own (the seed plan, the walker and the lazy executor read
      it).
  - `structural_role`: the part of a submodel a structural type is: `occurrence` for the Submodel
    (named by its alias, an `instance_of` another occurrence, its outputs on `out__<port>` handles,
    expanded into its definition's nodes), `port` for the Port (a definition's public input, named
    by its handle); `None` for every executed type.
  - Other facts several modules read join as fields when they are moved, each with its membership
    stated here.

  Import-time invariants, each a `RuntimeError` naming the type:
  - each entry is keyed under its own `node_type`;
  - non-null decorators are unique, and non-null config folders are unique;
  - `request_input` implies `source`, and `response` implies `sink_only`;
  - `decorator is None` iff `structural`;
  - `sidecar` is `required` iff `config_folder` is set;
  - `singleton_name` is set iff `singleton_group` is;
  - `exactly_two` iff `input_roles` holds two distinct roles;
  - `pass_through == "selected"` iff `pass_through_selector` is set, and that selector is one of the
    type's `input_selectors`;
  - a `stepped` type has a `code` surface (`code != "none"`);
  - a `pass_through` type is `standalone_passthrough`;
  - a `behavioural` type is never `standalone_passthrough`;
  - exactly the `structural` types have a `structural_role`.

  The config model is not a field. It is `NODE_CONFIG_MODELS[node_type]` (`_node_config_models.py`),
  the specification's config column: keyed by every type and validated alike, read by node type, so
  `_node_specs` stays a standard-library leaf.
- **Derived category views** (`_node_specs.py`) — each computed once from the fields, under the name
  callers already import, and pinned membership-equal to its pre-specification set by test:
  - `REQUEST_INPUT_NODE_TYPES` (`request_input`), `RESPONSE_NODE_TYPES` (`response`),
    `SINK_ONLY_NODE_TYPES` (`sink_only`), `SOURCE_NODE_TYPES` (`source`);
  - `CODE_NODE_TYPES` (`code` is a hook: the configured hook-bearing types, without the Transform);
  - `STEPPED_NODE_TYPES` (`stepped`, as a mapping to the surface);
  - `STANDALONE_PASSTHROUGH_TYPES`, `PASS_THROUGH_NODE_TYPES`, `WORKBENCH_NODE_TYPES`,
    `STRUCTURAL_NODE_TYPES`;
  - `DECORATOR_TO_NODE_TYPE` / `NODE_TYPE_TO_DECORATOR`, `NODE_TYPE_TO_FOLDER` /
    `FOLDER_TO_NODE_TYPE` (sidecar folders);
  - `REQUEST_INPUT_KINDS` (the request inputs' values);
  - `SINGLETON_NODE_GROUPS` (each group with its message label, its display names joined by "or"
    with the workbench type last: "Quote Input or Workbench Input", "Quote Response or Workbench
    Output");
  - `SINGLETON_NODE_NAMES` (`singleton_name`, each singleton type's one name; the editor's
    `SINGLETON_NODE_NAMES` in `frontend/src/utils/nodeTypes.ts` is the twin);
  - `DEFAULT_NODE_TYPE` (the Transform: a node declared without a type).

  A set whose membership deliberately differs from every field stays its concern's table (for
  example projection's user-code types, which include the request inputs and Apply Optimisation and
  exclude Explore).
- **`node_type_table(name, entries)`** (`_node_specs.py`) — the one form of a concern's per-type
  behaviour or data. `entries` must hold every `NodeType` and nothing else; a missing or extra key is a
  `RuntimeError` at import naming the table and the types. It returns a `MappingProxyType`. A type
  the concern does not apply to is listed explicitly, with `None` or a named not-applicable entry,
  so a new type cannot fall through. Duplicate keys are rejected by the ratchet's AST check, since a
  dict has dropped them before the call. The concern tables:
  - the standalone runtime's work per type (`src/haute/_standalone_nodes.py::_STANDALONE_WORK`);
  - the decorator-held config readers, the parse-time contract and the last parse step
    (`src/haute/_config_builder.py::_DECORATOR_CONFIG`, `_PARSE_TIME_CONTRACT`, `_AFTER_PARSE`);
  - the sidecar codecs (`src/haute/_config_io.py::_SIDECAR_CODECS`);
  - the retired config keys, the form-given keys and the input-selector checks
    (`src/haute/_config_validation.py::REMOVED_CONFIG_KEYS`, `FORM_GIVEN_KEYS`,
    `_INPUT_SELECTORS`), and the deploy scorer's private keys
    (`src/haute/_contracts.py::DEPLOY_PRIVATE_CONFIG_KEYS`);
  - execution planning's per-type facts: runtime inputs (`execution`), the write recipe and
    projectable scans (`_execute_lazy`), separate-query reads (`_graph_walker`), source costs
    (`_seed_plans`), data points (`_data_points`), input snapshots (`_input_preparation`),
    preview rendering (`executor`), scenario fanout (`_builders`) and presentation fields
    (`_cache`);
  - recovery, naming, the workbench form and submodel instances (`_node_config_recovery`,
    `_pipeline_recovery`, `_executable_names`, `_workbench_nodes`, `_submodel_instances`,
    `routes/_submodel_ops`);
  - projection's rule coverage (`projection`);
  - the RAM estimate's row cardinality (`_ram_estimate`);
  - trace edge alignment, carried values, enrichment and row lineage (the `_trace_*` modules);
  - deploy request rows, deploy interception and artifact collection (`deploy/`);
  - the assistant's node descriptions (`assistant/_node_descriptions.py`).
  - Each is named in its owning component's specification.
- **`NODE_REGISTRY`** (`src/haute/_registry.py`, populated on the execution side via
  `haute._builders._register` and on the codegen side via `haute._codegen_builders._register_codegen`)
  — each `NodeType`'s callables: the exec builder, the code template and the column-contract
  callback, each required for every type and enforced at import by `validate_registry_complete`.
  The flags it used to carry (`is_behavioural`, `recompute_cost`, `slice_transparent`) are
  `NodeSpec` fields. Both `_config_builder.py`'s parse-time contract check and (out of scope here)
  the executor/codegen read this registry; a `NodeType` with no exec entry is treated as a
  registration bug (`KeyError`), never silently skipped.
- **One interpretation per behavioural type** — a saved file's standalone runtime and the canvas
  builder share the function that interprets the config. Each keeps what genuinely differs.
  - **Model Scoring**: `_model_scorer.model_scorer(config, model_source, *, base_dir, source,
    **options)` maps a config to its `ModelScorer` (task, output column, feature-contract path,
    base directory). Both callers use it and keep their own rules:
    - the canvas: projection-required columns, fanout, row limit and preamble; the incomplete-steps
      check first; a config with no source chosen passes through; post-code runs inside the scorer.
    - the standalone `score_from_config`: a config with no source is refused
      (`require_model_source`); its hook runs once after the configured work.
    - Deploy scores a bundled model under its packaged contract (`deploy/_scorer.py`) and is not
      part of this.
  - **Apply Optimisation**: `src/haute/_node_apply.py::optimiser_apply_source` classifies the
    source (none chosen, an MLflow run or registered model with an optional artifact path, or a
    file) as an `OptimiserApplySource`, `complete` once its identifying field is set, for the
    builder, its column contract, `load_configured_optimiser_artifact` and the deploy bundler. The
    runtime callers refuse an `artifact_path` without a `source_type` first, and pass the first
    frame through for a source that is not complete.
    - The bundler keeps its refusal of a non-empty `artifact_path` unless `source_type` is `file`.
    - The runtime tolerates an MLflow source's `artifact_path` but ignores it: it downloads the run's
      fixed `optimiser_result.json` (`_optimiser_io`).
    - That disagreement is recorded, not resolved here; classification does not start honouring the
      field.
  - **Optimisation's returned input**: `_config_validation.selected_input_index(node_type, config,
    input_names, *, node_label)` reads `pass_through_selector` and resolves it with
    `resolve_optimiser_data_input`, its zero, one, many, missing and stale rules unchanged. The
    builder, the standalone runtime and `pass_through_selected_edge` call it.
  - **Data Input**: the builder keeps calling `resolve_data_input` with its in-memory config from
    the project's pipeline directory; the standalone `resolve_data_input_from_config` anchors the
    sidecar's path first, from the saved file's own directory. Both resolve a relative path by
    `resolve_node_input_path` (the project root's file first, then the pipeline directory's), so
    they read one file when the saved file sits in the project's pipeline directory; a file
    elsewhere anchors at its own directory standalone.
- **The ratchet** (`tests/test_node_spec_ratchet.py`) — outside `_node_type.py` and `_node_specs.py`,
  a module may name a node type only in a permitted form. The scanner reads every `src/haute` module.
  - It flags:
    - an enum member through any alias the module binds to `NodeType`;
    - `NodeType("<value>")` with a literal;
    - a camelCase node-type string (`ratingStep`, `dataInput`, ...) anywhere outside a docstring;
    - a single-word node-type string (`output`, `banding`, `constant`, `explore`, `polars`,
      `modelling`, `optimiser`, `submodel`) in a comparison, a dict-literal key, a set literal, a
      `match` case, or a node-type argument position. That position is any parameter of a
      `src/haute` function annotated `NodeType`, `NodeType | str` or `str | NodeType`, matched by
      callee name and by positional index or keyword. So `validate_node_config("banding", cfg)` is
      flagged, while `config.get("banding")` (a config key) is not.
  - It permits:
    - the keys of a dict literal passed directly to `node_type_table` (every key `NodeType.<MEMBER>`,
      no `**` unpacking, no repeated key). A table passed any other way (a comprehension,
      `dict.fromkeys`, a variable) is itself flagged, since it would fill in a new type silently;
    - the node-type argument of a registration call (the first positional argument of `_register`,
      `register_exec`, `_register_codegen`, `register_codegen`, `set_codegen` and `NodeConfigModel`,
      and `Pipeline._register_node`'s `_node_type=` keyword);
    - a single-type endpoint listed in `SINGLE_TYPE_ENDPOINTS` with its one member and a reason.
      Inside it (not in a nested function) only `==`, `!=`, `is` or `is not` against that member, or
      that member as a call argument, is permitted.
  - A string use that is not about node types is listed in `NOT_NODE_TYPES`.
    - Each entry is bound to its function, its literal and its exact syntactic site: the other
      operand of the comparison, the dict, the set, or the callee.
    - It also holds a count, so the exemption for `column == "output"` covers neither a new
      `node_type == "output"` nor a second identical occurrence.
  - A listed entry that no longer holds its reference fails as stale.
  - `_node_type.py` and `_node_specs.py` are exempt from these rules but not from duplicate keys: the
    test checks the `NODE_SPECS` literal for a repeated key, as it checks every `node_type_table`
    literal. Coverage and identity are checked at import; duplicate keys by the test.
- **Adding a node type** — the type's `NodeSpec` entry, its config model, its builder and code
  template registrations, a row in each concern table (each fails at import, naming itself, until
  the type is listed) and the frontend editor.
- **Config shapes** (`_node_config_models.py`) — one config `TypedDict` per node type (the
  Data Input and Data Output types a union of provider branches tagged by `input_type` /
  `output_type`), every one inheriting `NodeConfigBase`, which declares the universal keys any
  node type may carry: `input_mapping` (logical to connected input names), `contract` (the
  column-contract annotation, `"opaque"` or `{inputs, outputs, inputs_by_parent?}` with lists
  of column names; the parse and the live decorator hold a declared contract, whatever spelling
  declared it (`Contract(...)`, an `(inputs, outputs)` pair, a dict of tuples or sets), in that
  JSON form, `_contracts.declared_contract_json`, a list keeping its authored order and a set
  sorted),
  `selected_columns` and `column_renames`. A code-surface type (Transform, Data Input, Load
  File, Rating Step, Model Score, Scenario Expander, Explore) also declares `code`.
  `instance_of` belongs to a submodel occurrence's config alone. Each shape and nested shape
  carries `__pydantic_config__` = `ConfigDict(extra="forbid", strict=True,
  use_attribute_docstrings=True)`: an undeclared key, a value of another type (a bool for an
  integer, a string for a number, an integer where a whole number is not meant), and a value
  outside a `Literal` enumeration are refused; an integer is a valid number. A key's type is
  the one its engine already requires: a `Literal` only where the engine refuses every other
  value, and `""` in it where the editor writes `""` for "not chosen" (a Data Input's `mode`, a
  Model Score's or Optimiser Apply's `source_type`, an Optimiser Apply's `optimiser_mode`). Every
  key is optional unless the shape marks it `Required` (a provider branch's tag; an Edge
  Join's `maintain_order` is required by its join rules, whose refusal names the values it
  takes, and a submodel occurrence's identity by its instance rules):
  an absent key is an unset setting, and a key holds `null` only where its type says so, which
  is exactly where Haute writes `null` for a cleared setting: a banding factor's `default`, a
  rating table's `default_value`, a pivot placement's `decimal_places` and
  `color_scale_split_by` and its options' `sort_by`, a Quote Input table's `display_path` and
  `row_id_column` and a column's `levels`, an Edge Join's `validate` and `coalesce` (its "Not set"), and Model Training's
  `tuning`, `loss_function`, `regularization`, `alpha`, `max_iter`, `tol`,
  `robust_standard_errors`, `theta`, `var_power`, `variance_power`, `offset`,
  `monotone_constraints` and `row_limit` (each written by an editor control that clears to
  `null`, or by a cleared number input, which JSON writes as `null`). An MLflow destination is
  `"databricks"` or `"server"`; `""` and an absent key mean the local folder. The shapes
  are read by the engine code that handles a config (`_keyword_parameters.py`, the Explore
  pivot service, the Quote Input schema codec), so the model and the code's types are one
  definition.
- **`NodeConfigModel`** (frozen dataclass, `_node_config_models.py`) — `node_type`, `shape`,
  `adapter` (its `TypeAdapter`), `keys` (the top-level keys any of its branches declares),
  `check(config)` (the engine's value rules beyond the shape, refusing malformed values:
  `_polars_io_registry.validate_data_input_config` / `validate_data_output_config` with
  `require_complete=False`, `_rating.validate_banding_config`,
  `_rating_step_config.normalise_rating_step_config` and
  `_rating.normalise_combined_outputs`, `_output_assembler.validate_v2_output_mapping`, the Explore overview,
  pivot and chart validators, `_edge_join.build_edge_join_kwargs`,
  `_node_apply.scenario_step_count`, `_node_apply.constant_frame`'s name rules,
  `_keyword_parameters.validate_keyword_parameters`, Model Training's pure rules
  (`modelling/_train_config`: `validate_modelling_config_values`, `parse_evaluation_config` for a present `evaluation`, each setting the Split pane leaves blank given a stand-in its rules accept (`evaluation_with_blanks_filled`) so every other value is checked,
  `parse_tuning_config` for a present `tuning`, checked whether or not an evaluation is chosen
  (its one rule that needs the split, a validation fit, waits for one), and
  `validate_training_device`, which refuses a
  GPU on a CPU-only family), `validate_optimiser_analysis_config`, the Optimiser's reserved
  constraint names (`RESERVED_OPTIMISER_CONSTRAINT_NAMES`, which moves here from the optimiser
  service) and positive solver controls, the registered-model alias rule,
  `_model_source.parse_model_source` once a source's identifying field is set, Optimiser
  Apply's `source_type` for an `artifact_path`, and a Source Switch's non-empty scenario names), `check_inputs(config, input_names, node_label)` (the rules
  that need the node's connected input names: the Optimiser's and Optimiser Apply's exact input
  selectors, whose refusal names the node by `node_label`, its name on the canvas: save passes
  each node's label, never its type) and `completeness(config, input_names)` (what an unfinished but valid config lacks
  before the node can run: a Data Input/Output provider's locator, a Model Score's or Optimiser
  Apply's model for its chosen source, a Load File's path or `file_type`, a Quote Input's tables
  that `_api_input_schema.validate_v2_schema` refuses (a run applies it in full before it reads a
  request), a Transform's code or a
  stepped node's steps that do not render, a Quote Response's `output_mapping`, Model Training's
  target, objective (`training_objective_issue`) and, for a tree family, features
  (`feature_selection_issue`) and its evaluation's blank settings, the Optimiser's objective and a
  ratebook's factor groups, and a
  Source Switch scenario mapped from an input no longer connected; an input with no scenario is
  not a gap: the editor removes an input set to `-` from the map, and a switch none of whose
  inputs is mapped passes its first input through),
  each `None` for a type without such rules. Training keeps only the checks that need the
  node's materialised input schema, and an absent `algorithm` trains CatBoost, as before.
  **`NODE_CONFIG_MODELS`**
  (`dict[NodeType, NodeConfigModel]`) holds one per `NodeType`; a type with none is an import
  error. It is the node specification's config column: `NodeSpec` does not hold the model, which is
  read as `NODE_CONFIG_MODELS[node_type]`.
- **`VALID_KEYS`** (`_config_validation.py`) — `dict[NodeType, frozenset[str]]`, each node
  type's `NodeConfigModel.keys`, including the universal keys.
- **`NODE_TYPE_TO_FOLDER` / `FOLDER_TO_NODE_TYPE`** (derived in `_node_specs.py` from each
  `NodeSpec`'s `config_folder`; `_config_io.py` reads them) — the bidirectional
  map between a `NodeType` and its `config/<folder>/` sidecar directory name. 17 of the 21
  node types store external config (`sidecar == "required"`: all except `edgeJoin`,
  `polars`, `submodel`, and `submodelPort`; a transform's steps live in its code, READ-22),
  and `node_emits_sidecar(node)` is `has_config_folder` of its type:

  | Node type | Sidecar folder |
  |---|---|
  | `apiInput` | `config/quote_input/` |
  | `workbenchInput` | `config/workbench_input/` |
  | `dataInput` | `config/data_input/` |
  | `dataOutput` | `config/data_output/` |
  | `liveSwitch` | `config/source_switch/` |
  | `modelScore` | `config/model_scoring/` |
  | `banding` | `config/banding/` |
  | `ratingStep` | `config/rating_step/` |
  | `output` | `config/quote_response/` |
  | `workbenchOutput` | `config/workbench_output/` |
  | `externalFile` | `config/load_file/` |
  | `modelling` | `config/model_training/` |
  | `optimiser` | `config/optimisation/` |
  | `optimiserApply` | `config/apply_optimisation/` |
  | `scenarioExpander` | `config/expander/` |
  | `constant` | `config/constant/` |
  | `explore` | `config/explore/` |
- **`TARGETS`** (`_scaffold.py`) — `dict[str, _TargetConfig]`, the 5-entry registry (one per
  offered `--target`) that every scaffold template dispatches through: `label` (for the
  `.env.example` header), `env_body` (literal credential block), `secrets` (ordered CI
  secret/env-var names), `toml_section` (a `Callable[[str], str]` building that target's
  `[deploy.*]` TOML block from the project name), and for a container-based target
  `registry_login`, the shell command that logs in to its registry. `_get_target` raises `ValueError` on an
  unknown target rather than returning a default. The Databricks `env_body` separates three
  credential spaces — data access (`DATABRICKS_HOST`/`DATABRICKS_TOKEN`), MLflow tracking and
  registry (`DATABRICKS_MLFLOW_HOST`/`DATABRICKS_MLFLOW_TOKEN`), and the serving endpoint
  (`DATABRICKS_RATING_HOST`/`DATABRICKS_RATING_TOKEN`) — and its `secrets` list both deploy-time
  pairs, MLflow and rating.
- **`NodeEditorState`** (`haute._types`) — what the server knows about a node for its
  editor, carried beside the config as `NodeData.editor` and the editor document's
  `RecoveryPipelineNode.editor`, never inside the config: `steps_error` (derived from the
  node's `steps` whenever its data is built, so a value a request carries back is
  recomputed) and `steps_discarded` (why the parse dropped a stepped surface's
  steps). No config therefore holds editor state, so no config writer, validator or
  hash strips any: an underscore-prefixed config key is an undeclared key like any other.
  A request may carry the field back, as a transform of the graph echoes it, but a save
  reads neither parse finding from it: it reparses the file on disk.
- **`GraphNode` / `GraphEdge` / `NodeData` / `PipelineGraph`** (`haute._types`, not owned by
  this component but constructed here in `_graph_builders.py`). `NodeData` materialises a
  stepped config's `code` from its `steps` on construction (`_materialise_steps`, for every
  node type in `STEPPED_NODE_TYPES`, rendering in that type's start mode against an empty
  eligibility list for an `inputs="none"` surface, so a Data Input join or concat already
  materialises with a steps error, and against no list for an `edges` surface, whose names
  only the graph knows; writing empty code and the error into its editor state when they
  cannot be rendered; a non-list `steps` on a stepped type is a `ValueError`, and a `steps`
  key on a type outside the table is left alone), and `GraphNode.with_config` is the
  validated replacement helper every in-process
  config rewrite uses instead of `model_copy`. `TransformConfig.steps` and
  `_DataInputCommon.steps` are the persisted step lists.

## Control flow

There are two independent ways to arrive at "a graph", and they use different heuristics:

**1. Live Python object graph (`src/haute/pipeline.py`).** A `Pipeline` instance is built directly by
decorator calls at import time. `Pipeline.run()`/`Pipeline.score(df)` topologically sort the
in-memory `_edges`/`_nodes` via `haute.graph_utils.topo_sort_ids` (raising `CycleError` on a
cycle). With no edges, `_topo_order` returns registration order; it does not create a chain.
Execution then fails at `_execute_transform` if a non-source node has no inbound edge, rather
than inferring one from its parameter names. Otherwise it executes each `Node` — a transform's
`fn`, or a configured node's work followed by its hook (see "Standalone configured nodes"),
threading
DataFrames along declared edges — each edge's frame resolved port-aware through the shared
`_pick_source_frame` selection on `RegisteredEdge.source_port` — and resolves the return value
through `_resolve_output_node`: an explicit `@pipeline.output` node wins if there is exactly one;
otherwise the single node with no outgoing edge; otherwise raise, naming every candidate node.
A lazy output is collected by `_collect_standalone_output` through Haute's
`execution_collect` inside the call's scenario context, so `run()` and `score()` always return a
`pl.DataFrame`, a node reading the scenario context during collection observes the run's
source (`run(source=...)`) or `live` (`score()`), and typed Haute errors raised while collecting (such as `RatingExtremaUndefinedError` from a
rating combination's min/max guard) keep their types; the scenario context is reset whether collection
succeeds or fails. An eager output is returned unchanged.
`Pipeline.to_graph()` converts the same live objects into a React-Flow-shaped plain `dict`,
taking each node's display type from `config["_node_type"]` (defaulting to `POLARS` when absent).
It delegates node and edge construction to the same `_build_rf_nodes`/`_build_edges` path as static
parsing, so explicit connections and positional parameter-name inference are represented
consistently; keyword-only parameters remain configuration rather than edges.

**2. Strict static source graph (`_graph_builders.py` + `_config_builder.py`).**
`parse_pipeline_file` and `parse_submodel_file`, and the parse of every submodel file a
pipeline registers, read their source through `src/haute/_io.py::read_user_source`: strict
UTF-8, with a leading byte order mark dropped as Python drops it. A byte that is not UTF-8 is a
`ParseError` naming the file and the byte with its line and column, as Python itself refuses to
compile such a file; a source is never decoded with replacement characters, which the next save
would write over the author's bytes. A node's JSON config is read the same way, with no byte
order mark, and a byte that is not UTF-8 is a `ConfigError` naming the file and the byte. Given an
already-parsed AST module and pre-extracted function bodies, skeleton discovery records each
decorated function's identity, decorator token/kwargs, parameters, body, and source span
without loading external config. A body (`haute._ast_helpers._function_body_source`) starts at
the comment lines above its first statement, not at the statement `ast` reports first:
the walk back takes the comment-only and blank lines indented at least as far as that
statement and stops at the first line holding code, at the latest the header's closing
line, so it never takes a comment from the signature or a decorator. A free-code step
whose code opens with a comment therefore reloads with its steps on every surface. The strict `_extract_decorated_nodes` path then resolves
every skeleton and propagates any failure. For each skeleton it calls `_resolve_node_config`, which
either: loads and normalises a `config=` sidecar via `_config_io.load_node_config` and
attaches code parsed from the function body (`_attach_code_from_body`), then for a
stepped node type rebuilds its steps from that body (`_with_lifted_steps(config,
func_name, node_type)`, READ-44), its sidecar holding none: `load_node_config` refuses
one that does. A transform takes no `config=`, which is refused, saying the steps go in
the function's body: its steps are rebuilt from its extracted body
by `_with_lifted_steps` (`lift_steps`), except for one with no code, the placeholder an
unfinished step list is saved with included, or one with an `input_mapping`, which stay
code-only (READ-22); a frame surface whose function is a declaration has an empty step
list instead (READ-43, READ-44); raises
`_sidecar_required_error` if the node type is folder-backed but no `config=` was given,
an Explore node with its settings or steps on its decorator included; or,
for the two types that keep their settings on the decorator (Edge Join and
transform), builds the config from the decorator kwargs and body in `_build_node_config`. Before any of this, `_validate_node_function` enforces the
declaration/hook shapes the standalone runtime relies on: for a configured node a body that
is only `...` or `pass` (after an optional docstring, `is_declaration_body`) is a declaration
and must not take `df` (for an External File, `obj`); any other body is a hook and must take
it, on a type that accepts code; each violation is a `ParseError` naming the node and the
shape expected. `_resolve_node_config` also pops a `contract=` kwarg before
delegating (so per-type builders don't flag it as unrecognised), cross-checks it via
`_validate_user_contract`, and re-attaches it to the config afterwards. A node with a
`config=` sidecar takes every other setting from the sidecar, so once `config=` and
`contract=` are popped, any decorator keyword left is a `ConfigError` naming the node and
the keywords: the node opens unavailable for Recover rather than the keyword being dropped
by the parse and by the next save. For Data Input/Output
nodes it then validates the resolved config through the io-layer contract in
completeness-tolerant mode (`require_complete=False`): structural and branch violations still
raise `ConfigError`, while missing required locator values (the empty string treated as
absence) no longer fail the parse. Field-level completeness is not a parse artefact; the
editor document loader recomputes it from the same validators, and execution, preview, and
deploy still validate strictly before running. An Edge Join's row order has no incomplete
form (a new join carries its type's, `DEFAULT_JOIN_ORDER`), so the parse refuses an Edge
Join whose `maintain_order` is missing or not one of `none`, `left`, `right`, `left_right` and
`right_left`, with a `ConfigError` naming the node, through
`haute._edge_join.require_edge_join_order`, the check `build_edge_join_kwargs` runs for save
and execution. A pipeline file written before the order was required therefore opens in the
editor for recovery, and Recover settings gives each such join the order for its type. A join
inside a submodel makes the submodel's definition unavailable, and the submodel's inspector
lists the join with its own Recover settings. A `config=` that is not a string and a
`contract=` that cannot be read are refused the same way, with a `ConfigError` naming the node,
so each is that node's own failure in the editor rather than an error the whole document
fails on.

**Keyword-only parameters (`src/haute/_keyword_parameters.py`).** A node function's
parameters after `*` are configuration, never inputs. Only a transform written as code (a
`polars` node without `config=`) carries them as settings, and each needs a default that is an
immutable scalar literal: `None`, `True`/`False`, an `int`, a finite `float` or a `str`. A list
or dict default is one object every call of a Python function shares, while a canvas run binds
the stored value afresh, so code that changed it would compute differently in the two; it is
refused rather than carried. `keyword_parameters_from_signature`, called from
`_resolve_node_skeleton`, records them in signature order as the config's
`keyword_parameters`, a list of `{"name": ..., "default": ...}` records; a transform without one
has no such key. The value is the binding, not its spelling: an annotation and the default's
layout are not kept, as a positional parameter's annotation is regenerated. Codegen writes
them back after a bare `*`, and the transform builder binds each value beside the inputs, so a
parameter shadows a preamble name or global constant of the same name, as a function parameter
does, in the generated module and in canvas execution alike; it also shadows the physical name
an `input_mapping` renamed its input from, which the canvas binds as well, since the signature's
inputs are the logical names.
Every other keyword-only form is a `ParseError` naming the node, the parameter and its line,
raised before any graph is built: the strict parse refuses the file, the editor opens the
node unavailable, and no save rewrites the source. The refused forms are a keyword-only
parameter without a default; a default that is not such a literal (a name, a call, an
operator expression, a list, a dict, a tuple, a set, bytes, a complex or non-finite number); a parameter named `df` or a name in `RESERVED_NAMES`; a keyword-only
parameter on a stepped transform, whose body is rendered from its steps, or on any other node
type, apart from an External File hook's `obj`, which takes no default; and a `**kwargs`
parameter on any node function. `validate_keyword_parameters` holds a submitted config to the
same contract (a non-empty list of such records with unique identifier names, never beside
`steps`), and `validate_node_config` runs it for a transform, so the full save and the
node-scoped save refuse a malformed binding naming the node before anything is written.
Codegen and the builder also refuse, with a `ConfigError` naming the node, a binding named
like one of the node's logical inputs, which Python would refuse as a signature.

**What a recover cannot fix.** The editor's Recover settings action
(`src/haute/_pipeline_repair_actions.py::_recover_node`, over
`src/haute/_node_config_recovery.py::reconcile_config`) never reports an unresolved problem as
fixed. It reads a sidecar-backed node's settings as the parser does
(`src/haute/_recovery_sources.py::read_raw_node_settings`): from the sidecar alone, with each
other decorator keyword reported as a removed field and never written over the sidecar
(`contract=` stays on the decorator). It converts no spelling: a `source_type` key is an
unknown key like any other. A present value the config model's shape refuses is reconciled
field by field (a nested shape key by key, a list item by item). A value its `check` refuses (a
`step_count` of `0`, a breakpoint that is not a boundary) is repaired as narrowly as the refusal
can be isolated: a refused list or map keeps every entry the check does not refuse *at that
setting* when the entry stands alone in it and loses each it does (reported `removed`, with its
original value), so one malformed banding factor never takes a valid sibling with it, and a
refusal another setting draws (an invalid combined output beside a valid rating table) is that
setting's, repaired in its turn; a refused scalar takes its own branch's
palette default where that default passes (`defaulted`, with a warning) and is otherwise
removed (`needs_input`). A top-level field the saved configuration lacks takes its
palette default, reported as `defaulted`, when the palette belongs to the configuration's branch
(an Edge Join's absent `maintain_order` the order of its join type), as a new node would, except
one the kept settings exclude: when the engine's `check` refuses the filled configuration and
accepts it without one filled default, that key stays absent (a Model Score's `version` beside the
`alias` it kept); a stepped
node's absent `steps` stays absent, and recover never takes a default from another provider branch
([node recovery actions](../server-api/node-recovery-actions.md)). The candidate must then pass
the model's shape and `check`, so a recovered config always loads: one that does not (an unknown
provider branch, a rule across a list's entries such as two factors writing one column, which no
single entry fails) is refused, nothing is written,
and Reset remains the explicit replacement with palette defaults. For a candidate that passes,
every `completeness` gap (a required value the engine will not invent) is reported as a
completeness entry on the target: the gap's field path, its code and the engine's own message,
beside the Data Input/Output provider gaps; the node panel shows them with the recover summary.
The recover applies and the node is visibly unfinished, like a declared-incomplete Data Input.

**One validation boundary.**
`src/haute/_config_validation.py::validate_node_config(node_type, config, *,
require_complete=False, persisted=True, node_label=None, input_names=None, at_run=False,
shape_only=False)` holds a config to its node type's
`NodeConfigModel`, in this order: the removed-key refusals (`reject_removed_config_keys`, whose
messages name the replacement, Model Training's `split` and `cross_validation` among them), the form-given keys when `persisted`
(`reject_form_given_keys`: a run's Workbench config holds its form's tables, a persisted one
never does), the undeclared keys (`reject_unrecognized_config_keys`, context
`unrecognized_config_keys`), the shape (the model's `TypeAdapter`), `check`, `check_inputs`
when the connected `input_names` are given, and `completeness` when `require_complete`. Two
flags narrow it: `at_run` (a run) leaves `check` to a node type whose builder applies it as its
first step (`NodeConfigModel.builder_checks`, the Rating Step alone: its builder normalises
its tables and combined outputs before anything else, unfinished steps included, once per
build, which a deployed endpoint does per request, and checking them twice would double that
cost), and `shape_only` checks the keys and the shape alone. A
shape refusal is a `NodeConfigError` whose `setting` is the refused value's path in the config
(`factors[0].banding`, `tables[1].entries`; recovery locates the field by it) and whose message
names the node (its label, else its type), the path, and Pydantic's reason. A hook
raises the engine's own error (`PolarsIoConfigError`, `ConfigError`, `NodeConfigError`,
`TrainingConfigError`, `ApiInputSchemaError`, `OutputMappingSchemaError`), unchanged. It
returns a copy of the config: validation never adds, removes, reorders or converts a value, so
a sidecar, an execution fingerprint and a cache key read the config the author wrote.

Every boundary calls it, and no boundary has a per-type list:

| Boundary | Call |
|---|---|
| Parse (`_config_builder._resolve_node_config`, every node of the pipeline and its submodels) | `require_complete=False` |
| Save (`SavePipelineService.validate_graph`, every node of the root graph and each embedded submodel graph, with each node's connected input names) | `require_complete=False`; a refusal is a 400 naming the node, before anything is staged |
| Node-scoped save (`apply_scoped_node_save`) | `require_complete=False`; an undeclared key keeps its 400 `node_config_undeclared_keys`, any other refusal its 409 `repair_action_unsupported`; a path another checkout reads otherwise is then refused with 400 `node_path_not_portable` |
| Sidecar write (`_config_io._prepare_config_for_sidecar`) | `require_complete=False`, a backstop: save has refused such a graph already |
| Recovery (`_node_config_recovery.validate_recovery_config`, `reconcile_config`) | the model's shape per field, then its hooks; see below |
| Building a node to run it: `_builders._build_node_fn` (preview, trace, run, training and optimiser input, the assistant's data check) and `_node_builder.wrap_builder`, which checks before its interception hook and tells the base builder the config is checked, so a deploy scorer's intercepted build is checked once | `persisted=False`, `require_complete=False`, `at_run=True`: the whole model, the Rating Step's `check` applied by its builder as its first step; a builder reports an incomplete setting when it runs, as before. `persisted=False` also admits the deploy scorer's private transport keys on its annotated graph copy (`_contracts.DEPLOY_PRIVATE_CONFIG_KEYS`): on a Model Score, the served model's required and optional input columns, and on a file-sourced Optimiser Apply, its artifact's input columns, each a list of distinct non-empty column names; and on a Quote Response, `__haute_deploy_answer_per_row` (`true`: a batch answered as one frame keeps one answer per row). A persisted config never holds them, and a key admitted on one node type is undeclared on another |
| A standalone run: `_config_io.load_node_config`, which every configured node's run reads its sidecar through (passing its node type, since a sidecar may sit in any folder), a passthrough's too (Model Training, Data Output and a declaration-only Load File, whose sidecar a run reads only to check it), and the live decorator's keywords for an Edge Join or an Explore at registration | `require_complete=False`, `at_run=True`: the same refusal a build gives, before any data or object file is read; a missing sidecar fails the run |
| A route that answers with a graph it transformed rather than saved (`routes/submodel.py`: create a submodel, create an instance, dissolve) | `validate_graph_configs`: the request graph's every node, its embedded submodel graphs included, as persisted (so no private key reaches a response), `shape_only=True`: a refusal is a 422 naming the node (a removed node-level reuse form, `instanceOf`, stays the application's 400), so a response never carries a config whose keys or shape its model refuses; the save that follows holds it to the whole model |
| An action on one node's config: training start, an optimiser solve, estimate or frontier auto-range, an input-cache build, a Data Output write | `require_complete=True` (`persisted=False` for a request's config): a malformed value, then the first thing the config lacks (`completeness`), refuses the action with the model's message (400; a training or optimiser start answers it as an invalid request) before any data is read; training then derives its default metrics and checks the materialised input schema |

A config that is legitimately unfinished therefore saves, and one that is malformed is refused
wherever it first appears:

| Node type | Unfinished form (saved; `completeness` names it) | Refused as malformed |
|---|---|---|
| Data Input / Data Output | an absent or empty provider locator (`path`, table, query, ...) | a value the provider branch, format, mode or Polars call does not accept |
| Model Score | a `source_type` picked before its `run_id` / `registered_model` / `model_path` | an unknown `source_type`; both `version` and `alias` |
| Optimiser Apply | a `source_type` picked before its run, registered model or file | an unknown `source_type`; an `artifact_path` without a `source_type`; both `version` and `alias` |
| Load File | an absent or empty `path` | a `file_type` other than `pickle`, `json` or `joblib` |
| Quote Input | tables the v2 schema rules refuse: a table or column not yet named, a path still to set, a label not yet unique (the panel shows each row) | a value of the wrong type (the shape) |
| Transform | no code, or steps that do not yet render | `keyword_parameters` not records with a literal default and a usable name, or beside `steps` |
| Model Training | `{}`; an unset target, algorithm or objective; an evaluation setting the Split pane leaves blank (`modelling/_train_config.blank_evaluation_settings`: a group or date column, a temporal boundary) | an untrainable `algorithm`, GLM `family`/`link`/solver setting or `loss_function` |
| Optimiser | an unset objective | an unknown `mode`; a reserved constraint name; a solver control that is not positive; more than twelve or reserved analysis columns |
| Source Switch | a scenario mapped from an input no longer connected | a scenario that is not a non-empty string |
| Banding, Rating Step, Quote Response, Explore, Scenario Expander, Constant, Edge Join | none | anything their engine rules refuse (a boundary, a rating row, a mapping path, a pivot, a grid size, a duplicate constant name, a join without keys); a Rating Step's `base_value` is the editor's text of a number or a number |

`timeout` and `auto_range_timeout` are not config keys: training and the optimiser read their
time limits from the pipeline settings alone.

**Recovery reads the model.** `_node_config_recovery` walks the model's shape field by field:
a top-level key the model does not declare is an unknown field (removed from the candidate,
kept in the evidence), each declared field is reconciled against its annotation (a nested
shape key by key, a list item by item, a map entry by entry), and a value is valid when the
annotation's strict `TypeAdapter` accepts it. A discriminant (`input_type`, `output_type`,
`source_type`, `algorithm`, `mode`) is the tag of the model's union or its `Literal`; an unknown
one is never replaced with a default. The engine issues of a candidate are the model's `check`,
`check_inputs` and `completeness` refusals, each at the setting it names, a nested setting
(`values[1].name`) as its JSON pointer (`/values/1/name`), `required` where the value there is
absent or empty. Recovery keeps no
rule of its own for any node type.

Modelling's malformed-value check is
`src/haute/modelling/_train_config.py::validate_modelling_config_values`, the pure check
training starts with, so the editor and the assistant save under one rule. Algorithm and
family names are case-sensitive (`glm`, `poisson`). Checks that need the node's resolved
input schema (a target, weight, offset or feature column the input lacks) are not save
rules: training runs them against the materialised schema, and the assistant's dry-run runs
them for the modelling nodes its plan adds or updates.

The resulting raw node
dicts feed `_build_edges` (explicit `connect()` tuples in one four-field
`(source, target, source_port, target_port)` form,
plus implicit parameter-name-matching edges; edges are never invented, so a file declaring no
wiring parses as a disconnected graph; a hook's leading `df` on a code-accepting type other
than External File names the frame its decorator produced, not an input, so it never matches
a node called `df` — on a code-less type `df` is an input name like any other) and `_build_rf_nodes` (assigns x-spaced GUI positions) to
produce
the final `list[GraphNode]`/`list[GraphEdge]` — the graph the frontend, codegen, and the real
executor operate on.

`parse_pipeline_source()` converts `SyntaxError` into a contextual `ParseError`. Given no
`source_file`, it records none (the graph's `source_file` stays empty) rather than naming a
file that does not exist.
`parse_pipeline_file()` inherits that strict behaviour. The separate editor recovery service
consumes the same AST skeletons when syntax is valid (a syntax-invalid file yields a
`source_only` document), catches expected authored failures per named node, and
constructs only recovery DTOs. No recovery value can be passed to `_build_rf_nodes`, codegen,
execution, lint, deploy, or strict post-save verification.

**Sidecar write path.** `_config_io.collect_node_configs(graph)` walks a `PipelineGraph`,
skips nodes that emit no sidecar (`node_emits_sidecar`: no config folder, or a `polars`
node without a `steps` list), preserves exact incoming-edge names in Optimiser and Optimiser Apply config
without node-id remapping. Before allowlist filtering, known removed identity fields are rejected:
Edge Join's `baseInput`/`joinInput` and Optimiser's `scored_input`/`factors_input` never become a
silent write-time migration. A Quote Response's removed `outputFormat` (the response document is
always JSON) is refused the same way wherever a config is parsed, saved or read, naming the key to
remove. Each accepted config is then filtered through
`_prepare_config_for_sidecar` (holds the config to its model through `validate_node_config` —
a backstop, because save validation has already refused such a graph, so an undeclared key, an
underscore-prefixed one included, or a malformed value never reaches a file — then strips
`code` and the `contract` annotation, which lives on the decorator so a sidecar copy could
only go stale, then per-type canonicalisation for `BANDING`/`RATING_STEP`), and serialises the result
to `{relative_path: json_string}` through `node_config_json`: the config record's own keys
sorted, a setting at the default its loader reads for an absent key left out
(its `_SIDECAR_CODECS` row's `defaults`: a Rating Step's empty `combined_outputs`, a Data
Input's or Data Output's empty `arguments`), a rating table's keys in their order (`name`, `factors`,
`factor_dtypes`, `output_column`, `default_value`, `entries`, then any other as
given) and each entry's factors in the table's order then `value`, each entry on one line,
written by the one printer every committed JSON file goes through
(`src/haute/_json_files.py::render_json`, high-level **JSON files Haute writes**).
Recover, Reset
and the node-scoped save write their sidecar through the same function, so both save paths
write byte-identical sidecars for one configuration whatever order its keys arrived in; the
next save of an older sidecar rewrites it in that form once. When one of those three rewrites a
transform that no longer emits a sidecar (it left step mode) while its decorator named one, the
file the reference resolves to (relative to the file holding the node) is deleted in the same
repair transaction, so a failure later in it restores the file, unless another node's reference
in the document resolves to the same file, which keeps it. Each node's `config=` literal is read
on its own (`_candidate_from_ast`), so another keyword the parse cannot evaluate never hides
which file a node names. Nested user mappings keep their
order, since they are data. Rating-step canonicalisation always emits ordered entry rows.
Banding canonicalisation removes underscore-prefixed properties from expanded rule records,
which is where the editor's rule-row `_id` sits; a factor record holds only its declared keys,
so one the model has refused never reaches it. Compact category maps are data and retain those
same keys. All other nested dictionaries and payloads retain user keys verbatim, including
underscore-prefixed schema fields, inline records, rating factor names, feature maps,
constraints, and category declarations. A rating table's entry holds its levels and its
rate alone, which is what its grid keeps (READ-26): an entry holding any other key is refused
at save, naming the key, rather than the key lost. Serialization does not mutate the input graph.
Shared column settings (`COLUMN_CONFIG_KEYS`) are accepted and parsed consistently across
node types; inline decorators and JSON sidecars preserve the same authored values.
Any validation error is raised while collecting/staging content, before an existing sidecar is
replaced.

**Registry-driven contract lookup.** `haute._builders._register(node_type, columns=..., opaque=...)`
decorates roughly twenty per-type builder functions, registering both the
exec builder and — mutually exclusive — either a column-contract callback or the `opaque=True`
sentinel into `NODE_REGISTRY`. `haute._contracts.get_node_contract(node_type, config)`, called from
`_config_builder._derive_parse_time_contract` during the parse-time contract cross-check (and by
the executor, codegen and projection), looks up and invokes the registered callback and returns a
`Contract`; `Contract.to_tuple()` gives its tuple form. A `NodeType` with none registered raises
`KeyError` rather than silently falling back to opaque, so a new node type added without a
contract registration is caught immediately.

**Project/pipeline resolution (`src/haute/_project.py`).** `resolve_pipeline_file(path)`: an
existing directory → `_resolve_default_in` scoped to it (the CLI passes the shell's working
directory when no path is given); an existing file → resolved as-is, no discovery; a
non-existent path → `FileNotFoundError`.
`_resolve_default_in` tries, in order: `[project].pipeline` from `haute.toml` (existence and
"looks like a pipeline" both checked — either failure raises `FileNotFoundError` naming the
configured path, so a typo never silently falls through to auto-discovery); a root-level
`main.py`; the single root-level `.py` file containing the literal substring
`"haute.Pipeline"`; otherwise raise, enumerating zero or multiple candidates.
Malformed/unreadable TOML raises `ConfigError` before discovery. Deploy resolves the selected
project through this helper immediately before binding a pipeline. The plural GUI discovery API
shares the configured-path checks but additionally lists valid sibling pipelines.

**Project layout (`_project_layout.py`).** `pipeline_folder(project_root)` reads
`[project].pipeline` through the settings parse (so a file it refuses, a pipeline
named outside the root among them, raises `ProjectSettingsError`) and returns the parent folder, relative to the root in POSIX form, when that
folder lies strictly below the root. It returns `None` when nothing is configured or the
pipeline sits at the root, because then there is no folder to version as a whole.
`pipeline_files_folder(project_root)` is that folder's `files/` (`FILES_FOLDER`), or
`None`. `default_model_folder(project_root)` is `<pipeline folder>/files/models`, or `models`
without a pipeline folder: the folder a bare model or optimiser-result filename lands in.
`VERSIONED_FILE_LIMIT_BYTES` is 100 MiB (104,857,600 bytes); Commit refuses to version a
larger file from the pipeline folder ([git-integration](../git-integration/low-level.md)).
`versioned_name(relative)` says whether a `/`-separated path names a file the project
versions through Haute: no part a dot-name or `__pycache__`, and not a `*.pyc` file. The
Files panels show and take only such names, and a milestone sweeps in only such new files.
The project root's folder of the same name, `FILES_FOLDER`, holds the local folders
`LOCAL_FILES_SUBFOLDERS`, `data` and `outputs`, which stay out of version history;
`LOCAL_OUTPUTS_FOLDER` (`files/outputs`) is where a bare Data Output filename, a training
frame the editor exports and a scripted training job's files land.

**Scaffold generation (`src/haute/_scaffold.py`, driven by `src/haute/cli/_init_cmd.py::handle_init`).** Every
template function is parameterised by `target`/`ci` and looks up per-target facts through
`TARGETS`/`_get_target` rather than branching on the target string directly, so adding a
target means adding one registry entry, not touching every template function.
`starter_pipeline(name)` emits imports plus a named `haute.Pipeline` declaration and no decorated
nodes. `starter_test(name)` parses that file and asserts only the configured pipeline name.
`handle_init` creates a populated `rating/utility/` package (with generated `rating/utility/__init__.py` and
`rating/utility/features.py`) alongside an empty `rating/config/` and the empty
`rating/files/data/`, `rating/files/models/` and `rating/files/params/` folders
(`PIPELINE_FILES_SUBFOLDERS`), but no node sidecars or `prompts/` directory, and removes
any root `main.py` before writing `rating/main.py`.
`haute_toml()` assembles `[project]`/`[deploy]`/`[safety]`/`[safety.approval]`
(`min_approvers` hardcoded to 2 in the template — solo users lower it by hand)/`[ci]`/
`[ci.staging]` sections, splicing in `_target_section()`'s
`[deploy.<target>]` block. Neither writes a setting at its default: no `[test_quotes] dir` (its
folder is `tests/quotes` when it names none) and no `[deploy.container] port` (8080) (READ-41). A workbench project's `haute.toml` is `workbench_haute_toml()`'s
instead: `[project]`, `[deploy.container]` (registry and the base image on the project's
Python) and no other `[deploy]` key, `[ci]` and `workbench_table()`'s
`[workbench]`, `[workbench.app] host` and the three store environments on one provider, with
no `[safety]` or `[ci.staging]`, which only an endpoint's smoke and impact read. Its
`[safety]` table names no `impact_dataset`: `haute impact` compares the test quotes until a
portfolio sample is committed, and a commented example names a Parquet sample under
tests/impact/, outside the gitignored `files/` (BUG-23: the old
default named `data/portfolio_sample.parquet`, which CI never sees). A container-based target's
`haute smoke` and `haute impact` call the services at `[ci.staging]` and `[ci.production]`
`endpoint_url`, which only IT can supply, so its `haute.toml` holds both commented out, the
second in a `[ci.production]` table of its own (`_service_addresses`): until they are set,
smoke stops with "No staging endpoint URL configured". A target in
`SERVICE_UPDATED_TARGETS` (`azure-container-apps`, the set
`haute.deploy._config.SERVICE_UPDATED_TARGETS` holds, a test keeping them equal) writes
neither: its deploy updates the service, and the two commands read each service's address
from the platform. Such a target is not in `BUILD_AND_PUSH_ONLY_TARGETS` (`aws-ecs`,
`gcp-run`), so its files carry no build-and-push-only notice and its staging job holds the
smoke-test and impact-analysis steps; its deploy jobs may run `_deploy_timeout_minutes` of 45, the update's
wait and its recovery within them. On Azure DevOps, where it signs in through the service
connection, its deploy, smoke and impact steps are each an `AzureCLI@2` task
(`_azure_cli_step`) whose script exports the subscription the connection signs in to
(`_AZURE_CLI_SUBSCRIPTION`) before the command, and its stages name no variable group.
`haute init` writes `haute[azure]` as such a project's requirement. Both commands refuse
`--endpoint-suffix` for every target but Databricks, and refuse it beside `--staged`, so no
generated smoke or impact step passes it (a promoting target's take the run's record, which
names staging; the generic container target's call its configured addresses); every staging
deploy step does;
`starter_form(name)` renders the blank form `haute init --workbench` writes as the form
folder's files, path to text, under the pipeline folder's `workbench/`
([workbench](../workbench/low-level.md)). `[server].host`, the optional
closed `[assistant]` plus `[assistant.egress]` tables and the optional `[workbench]` table are
part of the whole-file schema the settings parse (`haute._project_settings._schema`) checks,
which every reader shares, as are `[ci]`'s `provider`, `runner`, `service_connection` and
`requirements_lock` beside its `staging`, `production` and `dev` tables (`dev` holding
`service_connection` alone, `CIConfig.dev_service_connection`, default empty). The assistant key sets are owned by `haute.assistant._config` and the
workbench's (with its retired keys) by `haute._workbench_config`, so the parse and each reader
cannot drift.
`env_example()`, `app_env_example()` and the CI-YAML generators (`github_ci_yml`/
`github_deploy_yml`/`github_deploy_prod_yml`, `gitlab_ci_yml`, `azure_devops_yml`, and the
workbench's `github_app_ci_yml`/`github_release_yml`/`github_release_production_yml`/
`github_release_dev_yml`, `gitlab_app_ci_yml`, `azure_devops_app_yml`, whose validate stage
each provider's two sets share) all pull the same `secrets`
list out of `TARGETS` through provider-specific formatters (`_github_secrets_env`,
`_gitlab_secrets_env`, `_azure_devops_secrets_env`) so a target's credential list is defined
once and rendered three ways, and a workbench's dev stage reads the same list under its own
names (`dev_secret_name`, `DEV_SECRET_PREFIX` before each: `_github_dev_secrets_env`, a
job-level `env:`, and `_gitlab_dev_sign_in_lines`, exports at the head of the job's script,
give each name the commands read the value of its `DEV_` secret);
`ci_secret_names(target, ci, *, dev=False)` hands the same list, and with `dev` the `DEV_`
names after it, to `haute ci secrets` and
to `haute init`'s next steps, empty where the provider's jobs read none: `azure-container-apps`
on Azure DevOps (`uses_service_connection(target, ci)`), whose pipeline signs in to Azure
through `[ci] service_connection`, so its stages name no `haute-credentials` group, its
steps no `env` of secrets, and `haute init`'s next steps the connection in the secrets'
place, and `env_example_placeholders` the stand-in values `.env.example` gives (a token
placeholder, the example workspace; never a usable default such as an AWS region), which
`haute ci secrets` refuses to upload. Every production job's **Tag release** step
(`_release_tag_script`) takes the tag from `haute ci release-tag`, given `released.json`
where the target is in `PROMOTING_TARGETS` and nothing otherwise, a failure of it failing the
step; reads the commit the tag names on origin (`git ls-remote --tags origin`, the peeled
`^{}` line before the tag's own); tags and pushes when there is none, says the tag already
names the commit when it names `HEAD`, and fails naming both commits when it names another.
It reads no registry, so a Databricks production job's step is given no secret (BUG-25's
`haute status --version-only` read is gone). Azure DevOps' production checkout sets
`persistCredentials: true` so the tag push authenticates, and its staging job's checkout does too,
so `haute impact` can read origin's `deploy/` tags (`RELEASE_TAG_PREFIX`, the prefix both share). A Databricks deploy job may run 60
minutes and any other 15 (`_deploy_timeout_minutes`), longer than a Databricks deploy's wait
for its endpoint. GitLab's file keeps `.cache/uv` between runs and sets `UV_CACHE_DIR` to
`$CI_PROJECT_DIR/.cache/uv` in its top-level `variables:`, one path (`_GITLAB_UV_CACHE`), so
uv writes its package cache where the cache is kept rather than in `~/.cache/uv`.

**The staging job and the release record.** Each provider's API file has one staging job
(specs/deploy, One checked release per run): GitHub's `staging` job of `deploy-staging.yml`,
named `Staging` (`STAGING_JOB_NAME`), `needs: validate`; GitLab's `staging` job in a `staging` stage, holding
`resource_group: deploy`; Azure DevOps' `Staging` stage (`dependsOn: Validate`, on main
alone) with one `deployment` job, `staging`, under `environment: "staging"`, whose steps
open with `- download: none`, and `lockBehavior: sequential` at the head of the file
(`_azure_devops_head(sequential=True)`). The job's timeout is `_deploy_timeout_minutes` plus
`_CHECK_MINUTES` (the two checks' 10 minutes each). For a target in `PROMOTING_TARGETS` its
steps are, in order: `uv run haute ci check-run` on GitHub (the job given
`permissions: {actions: read, contents: read}` and the step `GITHUB_TOKEN:
${{ github.token }}`) and Azure DevOps (the step given `SYSTEM_ACCESSTOKEN:
$(System.AccessToken)`), before anything else that reaches staging; the registry login where
the target has one; `haute deploy --endpoint-suffix "-staging" --record staged.json`;
`haute smoke --staged staged.json --record smoked.json`; `haute impact --staged smoked.json
--record checked.json`; then, on success, `checked.json` and `impact_report.md` published
together as `checked-release` by a step named `PUBLISH_STEP_NAME` ("Publish the checked
release", which `check-run` looks for in earlier attempts: the step's `name` on GitHub, its
`displayName` on Azure DevOps, whose staging `deployment` job's `displayName` is
`STAGING_JOB_NAME` too; GitHub's upload with
`overwrite: false`; Azure DevOps a
`publish` of a folder holding the two), and on failure `impact_report.md` as
`impact-report-<attempt>` (`${{ github.run_attempt }}` under `if: failure()`;
`$(System.JobAttempt)` under `condition: failed()`, published only once a step has seen the report there, `_REPORT_WRITTEN` set by `_LOOK_FOR_REPORT`, since a job stopped before the impact analysis has none and a publish of a missing file fails); GitLab keeps `checked.json` and
`impact_report.md` as the job's artifacts, `when: always`. A target outside
`PROMOTING_TARGETS` has the same job without `check-run`, `--record` or `--staged`, keeping
its report as `impact-report-<attempt>` whether it passes or fails; a build-and-push-only
target's holds the deploy alone. Where Azure DevOps signs in through the service connection,
the deploy, smoke and impact steps are `AzureCLI@2` tasks (`_azure_cli_step`). One job
holds the deploy's and the checks' time together: a Databricks staging job's 80 minutes and
an Azure Container Apps one's 65 pass the 60 minutes after which Azure DevOps stops a job on
its free Microsoft-hosted agents in a private project, whatever `timeoutInMinutes` says, so a
deploy that waits out its whole budget there is stopped during its checks (nothing published,
the run then run again); a paid parallel job or a self-hosted agent (`[ci] runner`) gives
the job its whole timeout, which the CI pages say.

GitHub's production workflow for a target in `PROMOTING_TARGETS` (`_github_promote_prod_yml`)
takes one `workflow_dispatch` input, `run`, required. Its `verify` job runs on
`ubuntu-latest` with no `environment`, no secret and `permissions: {actions: read,
contents: read}`, and one step, `shell: python3 {0}`, a script of Python's standard library
alone (`_GITHUB_VERIFY_SCRIPT`: the helpers it shares with the workbench's production
verify step, `_GITHUB_API_HELPERS`, among them the hold to main, then its own body) given `GITHUB_TOKEN: ${{ github.token }}`, `RUN:
${{ inputs.run }}` and GitHub's own `GITHUB_API_URL`, `GITHUB_REPOSITORY` and
`GITHUB_OUTPUT`: the input reaches it as an environment value and is never written into the
script. It reads the run ID (the digits after `/actions/runs/` in an address, or the input
when it is digits alone, anything else refused); holds the run's `workflow_id` to the `id`
of `repos/{repo}/actions/workflows/deploy-staging.yml`, its `head_branch` to `main`
(`CI_PUBLISH_BRANCH`) and its `head_repository.full_name` to `GITHUB_REPOSITORY`; holds
`repos/{repo}/compare/{head_sha}...main`'s `status` to `identical` or `ahead`, taking the
commit from its `base_commit.sha`; holds the job named `STAGING_JOB_NAME` in
`repos/{repo}/actions/runs/{id}/jobs` (the latest attempt's, the API's default, every page)
to the conclusion `success`; lists `repos/{repo}/actions/runs/{id}/artifacts?name=checked-release`,
refusing none, more than one, or one `expired`; downloads that one by its
`archive_download_url` with the token, following GitHub's redirect to the storage address
without the token; and reads `checked.json` out of the archive, refusing an archive without
it. Every answer but the one each check needs, an HTTP error, a timeout or an answer that is
not JSON exits 1 naming the check. Only when every check has passed does it write its outputs,
`commit` and `record` (the record's text, one line), to `GITHUB_OUTPUT`, so a refusal leaves
none; the job's `outputs` are those two.
The `deploy-production` job `needs: verify`, keeps its environment line and secrets, checks
out `needs.verify.outputs.commit` with its whole history (`fetch-depth: 0`, which the
production step's comparison with the commit production runs needs: specs/deploy, Never
behind what production runs), sets the project up, writes the record from an `env:`
value (`printf '%s' "$RECORD" > checked.json`), runs `haute deploy --from-staging
checked.json --record released.json`, uploads `released.json` as
`production-release-${{ github.run_attempt }}`, then tags; it holds no download step and
calls no API, so a production job run again on its own releases the record `verify`
handed it. The workflow's own
`permissions: contents: write` stays for the tag push. A target outside `PROMOTING_TARGETS`
keeps `_github_deploy_prod_yml`'s `sha` input and builds, the input reaching its check
as the environment value `STAGED_SHA`, never written into the script: no generated
workflow writes an input into a script's text.

GitLab's file for a target in `PROMOTING_TARGETS` has the stages `validate`, `staging` and
`deploy-production`; its manual `deploy-production` job `needs: [{job: staging, artifacts:
true}]`, so it is given that job's artifacts and no other's, clones the whole history
(`GIT_DEPTH: "0"` among its variables), runs `haute deploy
--from-staging checked.json --release-code "$HAUTE_RELEASE_CODE" --record released.json`,
then tags, and keeps `released.json` as its artifact, `when: always` (uploaded after the
script, so kept when the tag push fails but not after a timeout or a cancel). Azure DevOps'
`DeployProduction` stage `dependsOn: Staging`; its `deployment` job's steps open with
`- download: current` and `artifact: checked-release`, the one artifact it takes, check the
repository out with its whole history (`fetchDepth: 0`), and run
`haute deploy --from-staging $(Pipeline.Workspace)/checked-release/checked.json --record
released.json`, then `publish: released.json` as `production-release-$(System.JobAttempt)`,
then the tag.
`haute deploy` pushes a container image with a plain `docker push` and logs in to
nothing, so a container-based target's deploy jobs that build, staging's and, except for a
target in `SERVICE_UPDATED_TARGETS`, production's, log in
first (BUG-24): after `uv sync --frozen`, a **Log in to the registry** step (GitHub,
Azure DevOps) or script entry (GitLab), given the deploy step's secrets, runs
`_registry_login_script`. `uv run haute ci registry-host` prints the host of
`[deploy.container] registry` as its last line, which the step reads since a log line
may come first, and an empty line when the registry is empty and the push needs none (a
`container` image then stays local); where it needs one, a platform target's scoring image
or a workbench project's app image, the command exits 1 in the push's own words
(`push_registry_problem`), which ends the step before any login. With `set -eo pipefail` (no
`-u`: on GitLab the lines share the job's shell), a failed command fails the step, and the
target's `registry_login` command pipes its credential to `docker login "$registry"
--password-stdin`: for `container` the `DOCKER_USERNAME`/`DOCKER_PASSWORD` pair; for
`aws-ecs` an ECR password, which lasts 12 hours, that `aws ecr get-login-password`
fetches with the AWS keys in `AWS_DEFAULT_REGION`, as user `AWS` (the AWS CLI v1, which
`uvx` runs from `awscli>=1.18,<2`, the one tool the jobs install unlocked besides uv);
for `azure-container-apps` the service principal, `AZURE_CLIENT_ID` and
`AZURE_CLIENT_SECRET`, which needs AcrPush on the registry, but on Azure DevOps, where the
login is an `AzureCLI@2` step under the service connection (`_azure_cli_step`) running
`az acr login --name "$registry"` as the connection's identity, which needs AcrPush and,
since the login looks the registry up in Azure for its address, Reader on it (without that
read the login falls back to a host made from the bare name, which is not the address of
a registry with a domain name label): the
Azure CLI is given the registry's whole login server and reads the registry's name from
it, since a name is not always the host's first label (`pricing-a1b2c3.azurecr.io` is the
registry `pricing`); and for `gcp-run` the
`GCP_SERVICE_ACCOUNT_KEY` JSON as user `_json_key`. No platform target lists the
`DOCKER_*` pair. GitLab's job image has no Docker, so its container deploy jobs extend a
hidden `.docker` job: a `docker:<version>-dind` service reached over TLS (`DOCKER_HOST`
`tcp://docker:2376`, certificates under `/certs`, so the runner must be privileged and
share `/certs/client`, as GitLab.com's instance runners do), and a `before_script`, which
replaces the default one, that installs the static Docker CLI of the same version
(`_GITLAB_DOCKER_VERSION`) from download.docker.com for the runner's architecture and
then runs the default's uv install and sync. The static CLI has no buildx, so `docker
build` uses the classic builder, deprecated but still shipped, which the generated
Dockerfile's plain instructions suffice for.
The release inputs that start a deploy are listed once
too (`_RELEASE_INPUT_DIRS`, the pipeline folder of `PIPELINE_FILE`, the file the
scaffolded `haute.toml` names, which holds the form folder too, and the test quotes'
folder, and `_RELEASE_INPUT_FILES`) and rendered by
`_github_trigger_paths` and `_azure_devops_trigger_paths`, the same with or without a
workbench.
Every action a generated GitHub workflow runs is pinned to a 40-hex commit with its tag in a
comment (`_CHECKOUT`, `_SETUP_UV`, `_UPLOAD_ARTIFACT`, the commits Haute's own CI runs), so
a tag moved to other code never runs in a job holding the deploy's secrets;
`scripts/lint_pins.py`'s action rule holds the generated workflows to it.

A project's GitHub workflows say each thing once, so a reviewer reads it once and a change is
made in one place:

- **Setup.** `<project>/.github/actions/setup/action.yml` (`github_setup_action_yml`), a
  composite action, installs uv with its cache and runs `uv sync --frozen`. Every job that runs
  the project's code checks the project out and uses it. The one exception is `release-production.yml`: its production job checks out the commit
  its `verify` job held to main, which may predate the action, so it runs those two steps itself.
- **Python.** No GitHub job names a Python. uv reads the project's `.python-version`, which
  `haute init` and `haute ci update` write when the project has none, whatever its CI. So
  that CI and every other computer see it, it is one of the project's own files
  (`src/haute/_scaffold.py::PROJECT_FILES`), which a new repository's first commit and every
  save take when new, and a re-run of `haute init`
  and `haute ci update` record it when Git does not track it yet, leaving its content alone.
- **Checks.** `ci.yml` holds them, in the jobs `lint`, `typecheck`, `test` and
  `pipeline-validate`. It runs on a pull request and, through `workflow_call`, as the `validate`
  job of `deploy-staging.yml` and `release.yml`, which is `uses: ./.github/workflows/ci.yml`
  and the secrets a pipeline is resolved with (`_GITHUB_PASSED_SECRETS`), no other. The job that deploys or publishes `needs: validate`, so
  a failure in any of `ci.yml`'s jobs stops it; a workbench's `release-dev.yml` calls no
  `ci.yml`, since it runs by hand on a branch whose pull request runs the checks, and its
  publish runs the release's own (`haute app build`). A called workflow can hold no more than its
  caller gives it, so `ci.yml` asks for `contents: read` alone and declares those two
  secrets, optional, under `workflow_call` (`_GITHUB_CALLED_SECRETS`).
- **What resolving a pipeline reads.** `PIPELINE_READ_SECRETS` names the credentials MLflow
  on Databricks takes. A step whose command resolves the pipeline (`haute deploy`, a dry run
  included, and `haute app build`; not `haute deploy --from-staging`, the production step of
  a target in `PROMOTING_TARGETS` (`_production_command`), which builds nothing,
  resolves no pipeline and is given none beyond its target's own) is given each of them its job's own secrets do not hold
  (`_read_secrets`): on GitHub as a step-level `env:` from the repository's secrets
  (`_github_read_env`), on Azure DevOps among the step's `env:` (`_azure_devops_env`; an
  `AzureCLI@2` step's through `_azure_cli_step`'s `env`), the Validate stage naming the
  `haute-credentials` group with `_azure_devops_head`'s `group`, which an automated project
  passes unless it signs in through a service connection. GitLab's file names none.
  `pipeline_read_secrets(project_root)` parses, flattened, the pipeline a deploy run in the
  project's folder resolves (`_project.resolve_pipeline_file`: `[project] pipeline`, else
  `main.py`, else the folder's one pipeline file), and answers
  the names while a node's config has `mlflow_destination` `databricks` and a `source_type` of
  `run` or `registered`, none for a pipeline that cannot be read; `project_ci_secrets` puts
  them after the project's own. `haute._ci_environment` holds `drop_unexpanded_macros`
  (every variable whose value is `$(<its own name>)` removed, called by the `cli` group
  before any command) and `missing_credentials_hint` (what `haute deploy` adds to a
  resolution failure that is `MlflowDestinationUnconfigured` while `CI` is set).
- **Ruff.** The `lint` job runs `_RUFF_CHECKS` (with the lock check inside it when
  `[ci] requirements_lock` is on, below), one POSIX snippet every provider's lint job
  shares: `ruff check --output-format=concise .` and `ruff format --diff .`, each run whatever
  the other found, so both reports are printed, and a failure of either fails the job. It
  ends in a test, not `exit`: GitLab runs a job's `script:` entries as one shell, where an
  `exit 0` would end the job as passed before its later checks. Each provider writes it as one
  block scalar, a step (GitHub, Azure DevOps) or a script entry (GitLab).
- **Secrets.** A job that reads the target's secrets declares them once, in a job-level `env:`
  (`_github_secrets_env`), and all its steps have them. No step declares its own, and no other
  job holds them.

These replace the `env:` on each step, the `python-version` on each setup-uv step, and the
copies of the checks in the merge-to-main workflows. Nothing reads a workflow back, so `haute
ci update` is the whole conversion.

`pre_commit_hook` runs each staged Python file's staged content through ruff's standard input: the fixes ruff
makes safely (`ruff check --fix --exit-zero`, whose own report of what is left goes to a file
the hook prints only when that pass fails, since the check below reports it once, concise),
then `ruff format` (whose warnings, such as a rule that conflicts with the formatter, print as
they come), and writes the result back
to the index (`git update-index --cacheinfo`), so an unstaged hunk of a partially staged file
stays out of the commit; a file with nothing unstaged takes the result in the working tree
too (`git checkout-index`). It then checks the result (`ruff check --output-format=concise`)
and prints each problem left as `<file>:<line>:<column>: <code> <message>`, at the lines of
the content it wrote; any problem, or ruff failing to fix or format, exits non-zero and stops
the commit, and a failure to fix or format adds one line, once, saying that if uv can't run
on this computer, taking it off PATH leaves ruff's checks to wherever uv is installed. It
runs ruff through `uv run`, so after listing the staged Python (and exiting 0 when there is
none) it looks for uv (`command -v uv`): where none is on its PATH it prints
`CHECKS_LEFT_TO_CI_NOTE` ("pre-commit: uv wasn't found on this hook's PATH, so ruff didn't
check this commit; check it where uv is installed, such as CI, before merging") to stderr and
exits 0, the index and files untouched. It never runs a bare `ruff`, which may not be the
project's. A uv that is on PATH but fails to run is ruff failing to run, which stops the
commit: the hook tells apart only a uv it cannot find. The note promises no CI, since a
project made with `--ci none` has none. A Haute save never runs it: it runs at a milestone and at a person's own `git
commit` (specs/git-integration), and a milestone refusal says its problems node by node. It
lists the staged files with `core.quotePath=false`, so a non-ASCII name is read as it is, and
refuses a name git still quotes (one holding a quote, a backslash or a control character),
asking for a rename.
GitLab's and Azure DevOps' CI generators also take `python_version`
(default `DEFAULT_CI_PYTHON`, `haute._project_python.DEFAULT_PYTHON`, 3.11):
`_pin_ci_python` moves each job's Python pin (Azure's
`versionSpec`, GitLab's job `image`) to it, and `haute_toml` takes the same
`python_version` for a container target's `base_image` (`container_base_image`, a
patch-pinned `python:<x.y.z>-slim`: a version that names its patch keeps it, and a minor
alone takes `_CONTAINER_PATCH`'s patch for it, the newest with a published official
`python:<patch>-slim` image when haute was released. The table is refreshed at each release,
`.github/workflows/release.yml` says so, since a running interpreter's patch may not have an
image yet). `handle_init` passes the project's own Python (`project_python_version`):

- `.python-version`, at the precision it is written in;
- with no `.python-version`, the Python Haute is running on (`running_python_version`), when
  `requires-python` admits it or there is none. The project's environment was made from it, so
  it is the one Python the computer is known to have: a project started without uv, on a
  computer whose one Python is 3.14, is on 3.14, as `uv init` would have pinned it;
- when `requires-python` excludes that, the lowest release from 3.11 it admits.

The last two are written `3.x` when every release of that minor is admitted and `3.x.y` when
the range splits it, so on Python 3.12 `>=3.13.5` gives `3.13.5`. `handle_init` and
`ci_update` write `.python-version` with it when the project has none, whatever the CI
provider: the version is chosen once, on one computer, and a later run on another reads it.
An unreadable
`.python-version` (anything but one `3.x` or `3.x.y` from 3.11), an invalid
`requires-python`, one admitting no Python from 3.11, or a pin it excludes raises
`ProjectPythonError`, which `handle_init` reports as a CLI error before writing any file.
So uv's local environment, every CI job and the deployed model
(see [deploy](../deploy/low-level.md)) run one Python.
The staging deploy, smoke and impact steps' generators also take `staging_suffix` (default
`DEFAULT_STAGING_ENDPOINT_SUFFIX`, `-staging`, which the scaffolded `[ci.staging]
endpoint_suffix` records and `CIConfig` defaults to; `haute ci update` passes the recorded
one): `_pin_staging_suffix` moves each `--endpoint-suffix` to it. It raises `ValueError` with
`staging_suffix_problem`'s reason for an empty suffix, which would deploy staging over
production, or one holding anything but ASCII letters, digits, `-` and `_`, the characters a
Databricks endpoint name takes, which also keeps the value inert in the generated YAML and
shell.
The production generators take `production_environment` (`[ci.production] environment`,
`CIConfig.production_environment`, default empty): when it is set, GitHub's `deploy-production`
job and GitLab's `deploy-production` job name it as their `environment`, and Azure DevOps'
production deployment names it in place of `production`; when it is empty, the GitHub and
GitLab jobs name no environment and Azure DevOps keeps `production`. The name is written
quoted, so one such as `true` or `001` stays a string. `_production_environment` raises
`ValueError` with `production_environment_problem`'s reason for a value that is not a
string, or one that is not an ASCII letter or digit followed by up to 254 letters, digits,
`-` and `_`. That is a name every provider reads as one environment, inert in the generated
YAML; a dot is refused because Azure DevOps reads `a.b` as resource `b` of environment `a`.
`staging_suffix_problem` likewise refuses a suffix that is not a string.
Every generator, an automated project's and a workbench's, takes `runner` (`[ci] runner`,
`CIConfig.runner`, default empty): where the jobs run. The templates are written with each
provider's hosted Ubuntu (`runs-on: ubuntu-latest`, `vmImage: ubuntu-latest`, and no tag on
GitLab, where whichever runners take untagged jobs then run them), and `_pin_ci_runner(text, ci, runner)`
moves every job to a runner that is named: GitHub's `runs-on: "<runner>"` in each job of each
workflow, Azure DevOps' `name: "<runner>"` in each job's `pool` in place of `vmImage`, and
on GitLab `tags` holding `"<runner>"` in the `default` job, which every job inherits. Empty,
the text is returned as it is. `service_connection` (`[ci] service_connection`,
`CIConfig.service_connection`, default empty) reaches the Azure DevOps generators alone, and
is read only where `uses_service_connection(target, ci)`: there it is every `AzureCLI@2`
step's `azureSubscription`, written quoted, and an empty one raises `ValueError` saying
that on Azure DevOps the project signs in to Azure through a service connection and to
name it. The generators' own default for it is `DEFAULT_SERVICE_CONNECTION`, the name
`haute init` writes, as their staging suffix's is the scaffolded one; `haute ci update`
passes the project's. `haute_toml` and `workbench_haute_toml` write `service_connection =
"haute-azure"` (`DEFAULT_SERVICE_CONNECTION`) under `[ci]` for such a project and no key for
any other, and `haute init` generates the files with it. `runner_problem` and
`service_connection_problem` refuse a value that is not a string, or (when not empty) not
an ASCII letter or digit followed by up to 99 letters, digits, spaces, `.`, `-`, `_`, `(` and
`)`, the last no space (`_CI_NAME_PATTERN`): a name each provider takes, inert in the
generated YAML, where it is written double-quoted. An empty runner names none;
`service_connection_problem`, asked only where a pipeline uses the connection, refuses an
empty one too. `workbench_ci_files` also takes `dev_service_connection` (`[ci.dev]
service_connection`, `CIConfig.dev_service_connection`), read only where the pipeline uses
service connections: there it is the dev stage's two `AzureCLI@2` steps' `azureSubscription`,
written quoted, and no other step's, an empty one raising `ValueError` as an empty
`service_connection` does. Its generator default is
`DEFAULT_DEV_SERVICE_CONNECTION` (`haute-azure-dev`), which `workbench_haute_toml` writes
under `[ci.dev]` beside `[ci] service_connection` for an Azure DevOps project, and
`haute ci update` passes the project's after `service_connection_problem` has passed it.
Both `ci_files` and `workbench_ci_files` take `requirements_lock` (`[ci] requirements_lock`,
`CIConfig.requirements_lock`, a bool, default false). When it is true,
`_with_ci_lock(files, ci, python_version=...)` changes GitHub's generated set in the three
ways below and Azure DevOps' in the three after them, and raises `ValueError` for GitLab,
which has no CI lock (`haute ci update` refuses the setting there first, in words:
specs/cli). GitLab's generated files hold no lock check, no lock step and no credential kept
for one. `CI_LOCK_PROVIDERS` is `{"github", "azure-devops"}` (Ralph, 2026-12-17, reversing
the 13 December decision that left Azure DevOps out: "The priority is making haute easy to
get working").

1. **The checks lock first** (`uv lock` ahead of their `uv sync --frozen`, which fails without
   a lock and installs a stale one as it is). The setup action
   takes a `lock` input its `uv lock` step runs under, and each job of the checks' workflow
   passes it. No other job locks: a deploy job installs with `uv sync --frozen` from the lock its commit
   holds, or fails for want of one.
2. **The lint job's ruff block holds the lock check** (`_LOCK_AND_RUFF_CHECKS`): `status=0`
   once, before every check; then `_LOCK_CHECK`, `uv run haute ci lock || status=1`; then the
   two ruff commands; then the final `[ "$status" -eq 0 ]`. In one block a failed lock check
   never hides ruff's reports: the step (`bash -e` on GitHub) runs both and fails at the end; the step is named "Lock file and ruff
   checks".
3. **A workflow of its own keeps the lock.** `_with_ci_lock` adds
   `<project>/.github/workflows/lock.yml` (`_GITHUB_LOCK_WORKFLOW`), headed by `CI_FILE_MARK` as every
   generated file is and listed in `GENERATED_CI_FILES`, so `haute ci update` removes it with
   the setting off or another provider: `name: Package lock`; `on: push` with
   `branches-ignore: [<CI_PUBLISH_BRANCH>, "**-save"]` (`_GITHUB_SAVE_BRANCHES`: the editor's
   save branches, whose runs Push never reads, Haute refusing a working branch whose name
   ends `-save`; found rehearsing on GitHub, 2026-12-13) and `paths:` `pyproject.toml`, `uv.lock`,
   `requirements.lock.txt`, and the workflow's own file and the setup action's (as
   `_GITHUB_LOCK_WORKFLOW` and `_GITHUB_SETUP_ACTION_DIR` name them), so the push that brings the workflow in (Have CI make
   it, `haute ci update`, `haute init`) starts its first run even where no package file
   changed, as does a push that repairs the workflow or its setup (Codex's design review,
   round 3); `permissions: contents: read`; one job, `lock`, on the runner the
   other jobs run on (`[ci] runner`), that checks out the pushed commit, sets up through the
   setup action with `lock: true`, runs `uv run haute ci lock`, and then keeps the folder it
   writes (`CI_LOCK_FOLDER`, `haute-lock/`) as the run's artifact with
   `actions/upload-artifact` (`_UPLOAD_ARTIFACT`): `if: failure()`, `name:
   haute-lock-${{ github.run_attempt }}` (named for the attempt as the impact report is, so a
   job run again never collides with an earlier attempt's), `path: haute-lock/`,
   `if-no-files-found: ignore`. A push run executes the pushed commit's own workflow file, with
   no merge, so the run that made a lock ran that commit's code (Codex's design review, round
   2: a pull request's run executes its merge with `main`). The lint job keeps its check and
   keeps nothing; no job is given permission to push.

On Azure DevOps there is one file, `azure-pipelines.yml`, and no file is added: a second
pipeline would need its own registration and its own permission on the agent pool, and no
push starts a run for a working branch there (the file's `trigger:` names `main`). The lint
job's block is replaced as on GitHub (item 2), and `_azure_devops_with_lock_run(text,
python_version)` then makes three changes, raising `RuntimeError` for a text that is not the
generated pipeline's shape (no `Validate` stage, no install line in it, no `trigger:`, lines
after `stages:` that are not its stages):

1. **The Validate stage's jobs lock first.** Within the `Validate` stage alone (from
   `  - stage: Validate` to the next stage, comment or template expression at the stages'
   depth, `_AZURE_NEXT_STAGE`), each `pip install "uv>=0.5,<1" && uv sync --frozen`
   (`_PIP_UV_SYNC`) becomes `pip install "uv>=0.5,<1" && uv lock && uv sync --frozen`
   (`_PIP_UV_LOCK_AND_SYNC`). No later stage locks: a deploy installs the lock its commit
   holds.
2. **A run parameter.** `packageLock` (`AZURE_DEVOPS_LOCK_PARAMETER`; `displayName: Make the
   package lock`, `type: boolean`, `default: false`) is declared under `parameters:`, after
   the parameters the pipeline has already (a workbench's `deployToDev`), in a block added
   before `trigger:` where it has none.
3. **A run holds the lock stage or every other stage.** Under `stages:` the file holds two
   template expressions and nothing else: `${{ if eq(parameters.packageLock, true) }}:` over
   the one stage `PackageLock` (`AZURE_DEVOPS_LOCK_STAGE`, `_azure_devops_lock_stage`), and
   `${{ if ne(parameters.packageLock, true) }}:` over every stage the file held, each
   indented two spaces more and otherwise as it was (the dev stage's own expression nested
   inside). Azure DevOps expands template expressions as it queues a run, before any stage
   is planned, so a run started with the parameter on holds no stage that names an
   environment, a service connection or a variable group, on any branch, and no other run
   holds the lock stage. The stage has one job, `lock` (`timeoutInMinutes: 10`, the pool
   every job has, which `_pin_ci_runner` then replaces with `[ci] runner`): `checkout: self`
   with `clean: true`, since a kept build machine's folder holds what the last run left and
   the lock is made from the commit's files alone; `UsePythonVersion@0` at *python_version*,
   the project's; the install line that locks first; a script, "Lock file check", that runs
   `uv run haute ci lock` and exits 0 when it passes, and otherwise sets the job variable
   `lockMade` (`##vso[task.setvariable variable=lockMade]true`) when `haute-lock/` is there
   and exits 1; and `publish: haute-lock` as `artifact: haute-lock-$(System.JobAttempt)`
   (named for the attempt, as GitHub's is) under `condition: and(failed(),
   eq(variables['lockMade'], 'true'))`, so a run that fails before making a lock keeps none
   and its job still fails. No checkout is kept signed in (`persistCredentials` is absent
   from the stage and from Validate): no job pushes.

`haute ci lock` is `haute._package_lock.check_lock(project_root, say, provider=...)`. It
refuses a provider outside `CI_LOCK_PROVIDERS` in words before it runs uv: CI cannot make
the package lock on GitLab. It first removes `haute-lock/` where an earlier run left one (a
folder, or a file or a link at its path, never written through), so a check that fails
before making a lock, and one that passes, leaves none for a run on a build machine that
keeps its checkout to keep. It locks (`uv lock`, which leaves a current lock as it is) and exports
`requirements.lock.txt` (`REQUIREMENTS_LOCK_EXPORT`), then compares each file's blob id in
the working tree (`git hash-object`, so git's own line-ending rules decide what is the same)
with the one `HEAD` holds. Both the same, it says so and returns true. Otherwise it writes
`haute-lock/` afresh (one already there removed first): `uv.lock` and `requirements.lock.txt`
as it made them, and `key`, the lock's key and a newline. The key (`lock_key`) is a SHA-256 of
the blob ids `HEAD` holds for `pyproject.toml`, `uv.lock` and `requirements.lock.txt`, `none`
for one it lacks, so it names the committed state the lock was made for, which the editor
holds the files on disk to. It then says, in one message for the lint job and the Package
lock run alike, worded for the provider (`_STALE`): on GitHub that the Package lock workflow
makes both on each push that changes them, and to press Push in the editor once it has run;
on Azure DevOps that the Package lock run makes both and Push in the editor starts it, and
to press Push again once it has finished. It returns false, which the command exits 1 on.
It pushes
nothing and reads no kept lock: nothing in CI does.
`REQUIREMENTS_LOCK_EXPORT` is `uv export --locked
--no-dev --no-emit-project --no-header --format requirements-txt -o requirements.lock.txt`:
every package's hash and markers, so one file serves Windows laptops and Linux CI, without the
`dev` group (whose ruff is `ruff.exe`), the project itself, or the header that records the
command line. The file is for installing with pip where uv is barred (the installation docs'
"When uv itself is barred"). False, the files are as they were. `haute ci update` passes the
project's setting, `haute init` turns it on for a GitHub project started with no uv on `PATH`
([cli](../cli/low-level.md)), and the editor's offer passes it true when it turns the setting
on ([git integration](../git-integration/low-level.md), `haute._ci_lock_offer`).
`ci_files(target, ci, workbench=..., python_version=..., staging_suffix=..., production_environment=...)` returns exactly the files of the
chosen `ci` value, path to content (`"none"` has none, an unknown provider raises), which
`handle_init` and `haute ci update` both write through `write_generated_files`, `haute ci
update` and a re-run of `handle_init` first calling `remove_stale_ci_files(project_dir,
keep=...)` (defined in `src/haute/_ci_update.py`) with the set about to be written (a new
project's `handle_init` prunes nothing: its folder's workflows are the team's own),
which deletes every other generated path (`haute._scaffold.GENERATED_CI_FILES`) whose file
Haute wrote, `haute._scaffold.is_haute_ci_file`: it holds `CI_FILE_MARK`, the line
`ci_files` and `workbench_ci_files` head every file with (`_marked`), so a file at a listed
path without it is the team's and is left; it then removes the folders that leaves empty under
`.github/`, and `.github/` itself, before writing the new provider's files. Each file removed
is named as removed in the command's report.
Every generator result must parse as one complete YAML document for every
`TARGETS` entry. Structural tests locate the actual validate, staging, smoke,
impact, and production jobs/stages, assert their branch/manual conditions, and
compare each consuming step's environment/variables mapping, the login step's
included, with the target's registry-derived secret list. Header-only parsing and substring checks are not
accepted as evidence for this boundary.

`tests/test_docs_accuracy.py` builds a real Databricks/GitHub scaffold on
`tmp_path`, inventories its before/after tree, parses the generated starter
pipeline for its node count, and compares marker-delimited documentation facts
with those results. It also extracts documented `haute <command>` names and
checks them against the commands printed by root `haute --help`; Python import
statements in documentation examples are resolved with `importlib`. Pure
comparison helpers accept supplied text so negative tests can prove that a
drifted tree, stale node count, phantom command, or nonexistent public import
produces a violation.

**Standalone configured nodes (`src/haute/pipeline.py`,
`src/haute/_standalone_nodes.py`).** A node is configured when it has settings for its
decorator to act on (`is_configured`): Edge Join and Explore always, every other type except
`polars` when it names a `config=` sidecar. Anything else — a transform, or a sidecar-typed
node registered without `config=` — is called as written. Registration classifies every
configured node's function once. A function whose first positional parameter is `df` — or, for an External
File, a function with the keyword-only parameter `obj` — is a hook; any other function is a
declaration. `has_empty_body` reads the function's bytecode (`dis.get_instructions`, ignoring
`RESUME`, `NOP` and `CACHE`): a body that only returns `None` — `...`, `pass` or a docstring
alone — is empty, on every supported Python version. Only a type that accepts code
(`CODE_NODE_TYPES`) has hooks; on API Input, Data Output, Edge Join, Banding, Output, Live
Switch, Modelling, Optimiser, Optimiser Apply and Constant every function is a declaration and
a `df` parameter is just an input. Registration raises `ConfigError` naming the node when a
declaration's body is not empty (its code would never run; on a code-less type the message
names the type) or when a hook's body is empty. Configured API Input, Data Input and Constant
nodes are sources whatever their signature. `_register_node` returns the function itself for
a transform and otherwise a `functools.wraps` wrapper that calls the `Node` with its
positional frames, so calling a configured node's name runs the node exactly as `run()`
does; `Node.fn` stays the user's function. `NodeRegistry` gives every node its `pipeline_dir`: `.` for a `Pipeline`, the
constructor's validated value for a `Submodel` (`is_pipeline_dir`: `.` or `..` segments).

When `run()`/`score()` executes a configured node, `run_configured_node` performs its work
from the wired frames, the node's input names (a declaration's positional parameter names; a
hook's parameters after `df`) and the decorator's keywords. A `config=` path resolves against
`pipeline_directory(fn, name, pipeline_dir)` — the directory of the `__file__` in the
function's globals joined with the node's `pipeline_dir` — read when the node runs, not at
import; a function defined without a file fails with `ConfigError` once it needs its sidecar.
The work per type:

| Node type | Work |
|---|---|
| API Input | `resolve_api_input_from_config(config, base_dir)` (a seeded `score()` source is not run) |
| Data Input | `resolve_data_input_from_config(config, base_dir, project_root=get_project_root(base_dir))` |
| Constant | `constant_frame(values)` from the sidecar — the conversion canvas execution uses |
| Data Output, Explore, External File, Modelling | the first input |
| Optimiser | the input named by `resolve_optimiser_data_input`, otherwise the first |
| Edge Join | `execute_edge_join(base, join, keywords, collect_eager=True)` |
| Live Switch | `select_live_switch_input(sidecar map, active scenario, frames by input name, input names, switch=name)` |
| Banding / Rating Step / Scenario Expander | `apply_banding_from_config` / `apply_rating_step_from_config` / `expand_scenarios_from_config` on the first input |
| Model Score | `score_from_config(first input, config=path, base_dir=base_dir)` |
| Optimiser Apply | `apply_optimiser_apply_from_config(*frames, config=path, base_dir=base_dir, source_names=input names)` |
| Output | `assemble_output_from_config(*frames, config=path, base_dir=base_dir, source_names=input names)` |

A hook is then called with that result as `df` and the node's remaining inputs; an External
File hook is called with every input and `obj=load_external_object_from_config(config,
base_dir=base_dir)` instead. A hook that returns anything but a `LazyFrame` or `DataFrame`
raises `ExecutionError` naming the node.

**Live arity and switch dispatch (`src/haute/pipeline.py`,
`src/haute/_builders.py`).** `Node`
computes frozen `_InputArity` once from `inspect.signature(fn)` at
registration/construction. `POSITIONAL_ONLY` and
`POSITIONAL_OR_KEYWORD` parameters become edge inputs, defaults lower the
minimum, `KEYWORD_ONLY` parameters are ignored as configuration, and
`VAR_POSITIONAL` makes the maximum unbounded; other variadic shapes are
rejected. Live-switch dispatch distinguishes no mapping (default-source
fallback) from a present mapping (mandatory active-scenario lookup). A miss
raises `LiveSwitchScenarioError(ExecutionError)` with deterministic
`available_mappings`; the public contract adapter supplies the same stable
code and fields to synchronous 422 and background `contract_error` paths.

**Canonical Data I/O construction.** `NodeType`, `DataInputConfig`,
`DataOutputConfig`, and `DECORATOR_TO_NODE_TYPE` define the same 19-value
vocabulary. `NodeRegistry.data_input()`/`.data_output()` allow multiple
instances; `_resolve_output_node` still treats multiple terminal writers as
ambiguous without an explicit `OUTPUT`. `_config_io.py` assigns only the
`config/data_input/` and `config/data_output/` folders,
`_config_validation.py` enforces their discriminated branches, and
`_config_builder.py` extracts only a Data Input hook's post-read Polars body into
`code`.

**Retained input resolution.** A standalone run of an `apiInput` or `externalFile`
node passes only its sidecar path and pipeline directory to
`resolve_api_input_from_config` or `load_external_object_from_config`;
declarative fields are never interpolated into source. The helpers
also accept the executor's already-resolved inline mapping. Path inputs go
through `load_node_config` and shared project/pipeline resolution. API input
validates non-empty paths and JSON `tables[]` before reading/shredding and
forwards projection/profile fields; external-file resolution validates
`path`/`file_type`. Invalid tables raise
`ApiInputSchemaError`, which the HTTP contract adapter maps to 422.

**Global constants.** `src/haute/parser.py::load_declared_global_constants` loads the file a
pipeline constructor declares, from the pipeline's folder or through an injected byte reader,
and returns no constants with the reason when the file is missing, unreadable or invalid, or
resolves outside the pipeline folder (a link that leaves it, checked with
`src/haute/_sandbox.py::contained_path`), which never fails the parse. Save refuses with HTTP 400
any config file whose path resolves outside the pipeline folder rather than skipping its write. `src/haute/_config_io.py::parse_global_constants` decodes the
bytes as strict UTF-8, rejects duplicate keys and validates each entry through
`src/haute/_types.py::GlobalConstant`, naming the entry and the field in a `ConfigError`.
The reads analysis in `src/haute/_global_constants.py::node_constant_reads` takes the
configuration a node executes: each Constant operand in its steps contributes its name, and its
`code` and free-code steps are parsed as a function body (so a closing `return` parses), where
every attribute of the name `global_constants`, an f-string's expressions included, contributes
the attribute; any other use of the name, or code that does not parse, means
`EVERY_CONSTANT`. Strings and comments are not inspected. The binding checks walk module scope
(a function or class contributes its name, decorators and defaults but not its body) for any
binding of the reserved name; only `global_constants = <receiver>.global_constants` is exempt.

**Global constants at run time (`src/haute/_global_constants.py`, `src/haute/pipeline.py`).**
`GlobalConstantsNamespace` is one run's table: the graph's constants and load error resolved for
one source as concrete values (`int`, `float`, `str`, `bool` or `datetime.date`). Nothing in it
consults a context variable or the calling thread, and it pickles. `restricted_to(reads)` returns
the view one piece of code may use (all of it for `EVERY_CONSTANT`). Reading a name through a
view returns its value or raises `src/haute/errors.py::GlobalConstantError`, checked in this
order:

- `Global constants could not be loaded from config/global_constants.json: <error>`;
- `Global constant 'x' is not defined. Define it in the Constants pane.` followed by the
  defined names, or by `This pipeline has no global constants.`;
- `Code read global constant 'x' without naming it. Write global_constants.x so its value is
  tracked.`, for a defined constant outside the view's reads; or
- `Global constant 'x' has no value for source 'nb_batch'. Set its nb_batch value in the
  Constants pane.`

A name starting with an underscore raises an ordinary `AttributeError`, so copy, pickle and
display probes behave as on any object; setting or deleting an attribute raises the error.
`dir()` lists the view's names and `repr()` names the source. The error is an `ExecutionError`
subclass with no public `error_code`, carrying the constant and the source, so a preview shows
it on the reading node instead of aborting the walk, and every other run propagates it.

- `node_code_globals(namespace, graph, source)` returns a new mapping: the cached preamble
  namespace, never mutated, plus the run's table under `global_constants`. The graph walker's
  build step and the chain builder in `src/haute/execution.py` call it with the run's routing
  source, never a per-node builder override, so every path that builds node functions through
  them reads it (see [execution-engine](../execution-engine/low-level.md#global-constants)), and
  `src/haute/trace.py` builds its formula names the same way for the trace's source.
- `src/haute/_user_exec.py::_exec_user_code` binds `bind_code_view(namespace, code)`, the view
  for the code's own reads, in place of the table. That covers every builder's code (Transform,
  Data Input, External File, Rating Step, Scenario Expander and Explore), Model Score
  post-processing code in `src/haute/_model_scorer.py::_run_score_pipeline` (beside `model`;
  the builder hands the table to `ModelScorer` as `global_constants`), deployed External File
  code in `src/haute/deploy/_scorer.py` (beside `obj`) and free-code column resolution. Lazy
  Polars callbacks the code creates close over that view, so they read the run's values on any
  thread.
- `PolarsFreeCodeColumnsRequest` in `src/haute/schemas.py` carries `global_constants`,
  `global_constants_error` and `source`, and
  `src/haute/_polars_steps.py::resolve_free_code_columns` builds the table from them.
- Save validation checks every node's Constant operands with
  `node_step_constant_problems`, unless the constants file failed to load, and refuses the first
  that cannot read with HTTP 400 `Node 'n', step k: <reason>`; the reason is `Global constant 'x'
  is not defined.`, `Global constant 'x' is float; this value takes integer.` or `Global constant
  'x' must be zero or more; it is -1 for source 'nb_batch'.`. The render request
  (`PolarsStepsRenderRequest`) takes optional `global_constants`; given them, the first failing
  reference is the response's step problem.
- `Pipeline.run` takes a keyword-only `source`, which it requires: without one it raises
  `TypeError` from `Pipeline._missing_source_message`, which names the sources of the
  `.haute.json` sidecar beside the pipeline's file (`Pipeline._pipeline_file`: the first
  node's file, or, for a pipeline with no node of its own, the file that made a submodel
  registration) (read by
  `src/haute/_sidecar.py::read_sidecar_state`; `live` when there is none). It and `Pipeline.score`
  (which uses `live`) set `_scenario_ctx` to that source for the run and build the table with
  `Pipeline._run_constants`, which loads a declared file through
  `src/haute/parser.py::load_declared_global_constants` from the pipeline directory that
  `src/haute/_standalone_nodes.py::pipeline_directory` derives from the first node's function.
  A load failure is carried in the table, so only reads fail. `Node._invoke` calls the node's
  function (a transform's function, or a configured node's hook through
  `src/haute/_standalone_nodes.py::run_configured_node`) as the copy
  `bind_function_view(fn, table)` returns: the same code, defaults and closure, with globals
  that are the module's plus `global_constants` bound to the view for
  `function_constant_reads(fn)`, the reads of the function's source (every constant when its
  source cannot be read). Two runs therefore never share a binding. Calling a node's decorated
  name outside a run binds nothing, so its code reads the sentinel.
- A pipeline with submodel registrations runs through `Pipeline._with_submodels_expanded`,
  which takes each occurrence's definition from its registration
  (`RegisteredSubmodel.definition`, the `Submodel` the pipeline file's
  `from modules import <module>` imported) and imports nothing itself;
  each definition node becomes a `dataclasses.replace` copy named `<occurrence>.<node>`;
  boundary edges come from `_submodel_input` / `_submodel_output` (an unknown port is an
  `ExecutionError` listing the ports); and `_bind_edges` binds every node, the definitions'
  and the pipeline's own, by the parser's rule: each input is named as its parameter must
  name it (the input port's name for an edge into an occurrence, which the definition's file
  states no `connect()` for; an occurrence's output as `_graph_utils.executable_input_name`
  names it; a Quote Input frame by its frame handle), and the node receives its inputs in
  its parameters' order. A definition module stays in `sys.modules` as any import does (a
  `dataclass` with string annotations in it resolves through that entry), and expanding the
  occurrences imports nothing.

## Edge cases and invariants

- `Pipeline.to_graph()` materialises live registrations through `_build_rf_nodes` and
  `_build_edges`; it does not maintain a second node-type or edge-inference implementation.
- A static `connect()` call takes the live `connect()` signature's arguments and nothing else
  (expression-parsing's `_connect_call_edge`): a malformed call is a `ParseError` naming its
  line and argument, not a skipped edge or a port read as `None`.
- A static `pipeline.connect()` endpoint must be a root node or a registered occurrence alias
  with a declared public port. A definition-owned child id, like any other unknown endpoint,
  raises `ParseError` from the parser's conservation gate with the authored connection in
  `dangling_edges`; the document loads as non-ready with that diagnostic and Save is refused
  until the source is repaired. The live `Pipeline.connect()` rejects the same mistake
  immediately because live submodel children are not registered there.
- Every node's positional parameters bind its connected inputs by name, by the rule in
  [high-level](high-level.md) (**Binding parameters to inputs**), which
  `src/haute/_node_bindings.py::bind_node_inputs` implements for the parser and the
  standalone run alike: an
  ordinary source contributes its sanitised node name, an API input its frame handle, and an
  occurrence its output's name (its sanitised public output port name from an owner; from an
  instance, the instance's name, or `<instance>_<port>` when the definition has several
  outputs);
  a declared `input_mapping={logical: connected}` lets the code keep another name. A Polars
  node's or External File's parameter is a variable its code reads, so it names its input
  exactly; any other node's parameter only names the input, so a parameter spelled with
  non-ASCII letters (`données`) also names the input of its sanitised name (`donn_xe9_es`).
  The parser infers nothing else: a parameter that matches no connected input or a duplicate, a
  connected input with no parameter that the decorator does not take, a parameter naming an
  input no `connect()` states while a stated input goes unnamed, or stated inputs connected
  in another order than the parameters read them raises `ParseError` (`node_id`,
  `unbound_parameters`, `unconsumed_inputs`, `disagreeing_parameters`, `connected_inputs`,
  `parameter_order`, `connect_order`, `remediation`) from the binding gate
  (`src/haute/_parser_bindings.py::bind_parameters`); the document loads as non-ready with that
  diagnostic and Save is refused, so a Save can never rewrite the authored signature (F13).
  A node that binds has its incoming edges put in the order its parameters read them, the
  order codegen writes its signature and `connect()` calls in and every run gives it its
  frames. The standalone `run()`/`score()` first adds the edges parameters imply, inferred as
  `_build_edges` infers them, then binds every node (`src/haute/pipeline.py::_bind_edges`),
  naming each input as the parser does (an ordinary source by its sanitised name, stated
  or implied) and reading an External File's `input_mapping` from its `config=` sidecar
  both to infer its edges and to bind them (`_raw_node`, `_input_mapping`),
  refusing the same shapes as an `ExecutionError` before any node runs. A submodel file's nodes are checked when that file is parsed, so
  the failure is the submodel's own: the editor marks the node unavailable inside its
  definition, and the submodel's inspector lists it with Recover settings, which rebinds it. Because the parser also infers an edge from any parameter named
  like a node, an API input's frame handle must not equal another node's sanitised name: Save
  validation (`SavePipelineService.validate_graph`, which assistant dry-run also runs) refuses
  that collision before anything is written, so the binding gate never meets it.
- Duplicate node function names are rejected twice, independently: at live registration
  (`NodeRegistry._register_node`, `ValueError`) and at static parse time
  (`_extract_decorated_nodes`, `ParseError`) — because the function name becomes the graph
  node id and a silent collision would drop a node's config entirely.
- `async def` node bodies are rejected only in the static parse path. A live `Pipeline` can
  register an `async def`-defined function via a decorator with no error; the rejection only
  fires once that same source file is parsed by `_graph_builders`.
- `_build_node_config` builds only an Edge Join, an Explore and a transform. Every other type
  is folder-backed, so `_resolve_node_config` loads its sidecar, or refuses the node for
  lacking one, first; given one anyway, the builder raises `ValueError` rather than reading
  it as a transform and giving it a `code` config.
- `unrecognized_config_keys(node_type, config)` returns, sorted, every top-level key that is
  not declared for the node type (`code` is declared by the code-surface types alone, and an
  underscore-prefixed key is undeclared like any other).
  `reject_unrecognized_config_keys(node_type, config, node_label=...)` raises `ConfigError`
  naming the node, its type and those keys (context `unrecognized_config_keys`).
  `validate_node_config` runs it before the shape, so every boundary refuses an undeclared
  key with this message; the node-scoped save maps it to HTTP 400
  `node_config_undeclared_keys`, because code generation would otherwise keep only the
  declared keys of a code-only node.
- Windows-reserved device filenames (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`)
  are matched on the stem before the first dot, casefolded, with trailing dots/spaces
  stripped — and rejected on every OS, not gated behind a platform check, so a project saved
  on Linux/macOS stays loadable on a Windows checkout.
- `parser._infer_parse_base_dir` finds a file's project by the finder: a `haute.toml` outside a
  git repository is refused unless an entry point installed a project (a release or deployed
  bundle carries its `haute.toml` without a repository and parses from the file's folder).
- The settings parse raises `ProjectSettingsError` for malformed TOML, a
  `[project]` that is not a table, a `pipeline` value that is not a string (an empty
  string counts as absent), one that starts or ends with a space, or one naming a path
  outside the project root, absolute or through `..` or a link (checked by
  `src/haute/_sandbox.py::contained_path`), so
  `resolve_pipeline_file` cannot silently discard the configured tier, bind another file,
  or bind a file outside the project.
- Ambiguous auto-discovery (2+ root `.py` files matching, no `main.py`, no configured TOML
  pipeline) raises rather than picking one alphabetically — deliberate, per the module
  docstring's "never silently picks a random file" contract.
- `_looks_like_pipeline_file` is a literal substring check for `"haute.Pipeline"` in the file
  text, not an AST/import check, so the string appearing in a comment or docstring would
  false-positive; an `OSError` reading one candidate file is silently skipped rather than
  failing discovery for the whole directory.
- Every `NodeType` has a config model, `SUBMODEL_PORT` included: a submodel port is a
  structural node whose config declares only the universal keys.
- Config read/write accepts only each node type's current schema. It neither
  classifies nor upgrades earlier emitted fields; where a canonical normaliser
  exists, both paths call it directly rather than a migration-named wrapper.
- A polars node with a self-contained code body and no upstream wiring (`_build_transform` in
  `_builders.py`) is treated as a source (`is_source=True`) rather than requiring an input —
  the code is expected to construct its own frame (e.g. `pl.DataFrame(...)`).
- `_azure_devops_secrets_env` takes an explicit `indent` because the same secrets block is
  spliced into the generated YAML at two different nesting depths: job-level `env:` blocks
  sit at 12 spaces (so keys need 14), while the `DeployProduction` stage's `runOnce.deploy`
  strategy nests `env:` at 18 spaces (so keys need 20). `azure_devops_yml` calls the helper
  twice with different `indent` values for this reason — sharing one indent across both call
  sites would under-indent the production secrets block into unparseable YAML.
- **Approval boundary.** A generated workflow only names an environment
  (Azure DevOps always, `production` by default; GitHub and GitLab when
  `[ci.production] environment` is set); its approval check is configured in
  the provider, not emitted by `_scaffold.py`. A freshly scaffolded project's
  production deploy runs unapproved until an operator configures that check,
  and on GitHub or GitLab until the project also names the environment.

## Error handling

- **`NoProjectContextError`** (`haute._project_context`, a `HauteError`) — a call that needs
  the project made with none installed: it names `project_scope` and the CLI and server as
  the ways to install one, and is never answered from the working directory.
- **`NoProjectError`** (a `ConfigError`) from `resolve_project` — no `haute.toml` at or above
  the start (a `project` command ends in its sentence, exit 1); **`ProjectOutsideGitError`**
  (a `ConfigError`) from the finder — a `haute.toml` outside a git repository, refused by
  every caller, naming the folder and `git init`.
- **`ProjectSettingsError`** (a `ConfigError`) from the settings parse — a `haute.toml` it
  refuses, in its own words; the editor's load answers it as the source-only document of
  `haute.toml` (`project_settings_editor_document`, diagnostic `project_settings_invalid`).
- **`ConfigError`** (`haute.errors`) — missing/unreadable/invalid-JSON sidecar; a sidecar
  that is not UTF-8, naming the file and the first byte that is not; a decorator keyword
  beside `config=` and `contract=` on a sidecar-backed node, naming the node and the
  keywords; a config key the node type does not declare (`reject_unrecognized_config_keys`,
  through `validate_node_config` at every boundary); a
  folder-backed node type used without `config=`;
  `optimiserApply` misconfiguration (`artifact_path` set without `source_type`); `modelScore`
  misconfiguration (a blank `run_id`/`registered_model`/`model_path` for the declared source
  when the node runs); project
  root not found, or found without a surrounding git repository.
- **`NodeConfigError`** (`haute.errors`) from the config model — a config value its node
  type's model refuses: a value of another type, one outside its enumeration, `null` where the
  key does not take it, or a nested key a nested shape does not declare. Its `setting` is the
  value's path in the config (`factors[0].banding`), and its message names the node, the path
  and the reason. Raised by `validate_node_config` wherever a config is parsed, saved,
  recovered, written or built; a preview of a node holding one answers HTTP 422
  `node_config_invalid`.
- **`ParseError`** (`haute.errors`) — `async def` node body; duplicate node function name;
  Explore-node topology violations (`_graph_shape.py`); a pipeline or submodel source that is
  not UTF-8, naming the file and the byte with its line and column.
- **`NodeConfigError`** (`haute.errors`, setting `values`) — a Constant node with two
  entries of one non-empty name, or an entry whose name is not text, raised by
  `_node_apply.constant_frame` (canvas builder and standalone run alike) before any frame is
  built.
- **`ContractMismatchError`** (`haute.errors`) — a user-declared `contract=` disagrees with
  the config-derived contract on the inputs and/or outputs side; the message lists which
  columns are missing from, or extra in, the builder-derived side.
- **`CycleError`** (`haute._topo`) — a cycle in the live `Pipeline` graph, propagated from
  `topo_sort_ids` through `Pipeline._topo_order` with the participating node names.
- **`ConfigError`** (`haute.errors`) — at registration: a configured node's declaration with
  a body (on a code-less type, any body) or a hook without one; at run time: a configured
  node that needs its sidecar but whose function was not defined in a file.
- **`ValueError`** (builtin) — a `Submodel` constructed with a `pipeline_dir` other than `.`
  or `..` segments.
- **`ExecutionError`** (`haute.errors`) — a hook returning something other than a frame; a
  source called with input frames; live node arity mismatch; multiple explicit output
  nodes; ambiguous terminal nodes; a `score()` of a pipeline whose response no request input
  leads to, or two do; a bare-frame `score()`
  seed against a source with two or more distinct connected `source_port`s; a dict seed whose
  keys do not exactly match the distinct connected ports (missing and unknown port names are
  both listed in the message — a one-port source accepts only the exact one-key dict); and a
  dict seed of any content against a zero-port source (source-only pipelines take a bare
  frame).
- **`NodeConfigError`** (`haute.errors`; a `ConfigError` and a `HauteValidationError`, so
  also a `ValueError`) — a node setting the builder cannot run with, raised by
  `scenario_step_count` for a missing, non-whole or non-positive `step_count`. It carries the
  stable public code `node_config_invalid` and the safe field `setting`, so the shared
  contract adapter returns it as HTTP 422 / background `contract_error` with the message.
  Bare `ValueError`s that signal an internal invariant (registry misuse, optimiser input
  wiring, ratebook artifact arity) stay bare and remain a sanitized 500. The retained-input
  `path` and external-file `file_type` checks run when the node executes, where preview already
  reports the failure on the node, so they stay `ValueError`.
- **`ValueError`** — empty live pipeline; an unwired non-source node or missing upstream result
  during `Pipeline.run()`/`score()`; unknown source or target node in `connect()`; empty-string
  port name; submodel identity errors (an empty or padded submodel name or `instance_of`, a
  non-canonical, reserved or built-in submodel name, name conflicting with a registered
  node name, duplicate submodel name, or a submodel port declaring `portId`/`label`); duplicate key in a sidecar JSON object
  (`reject_duplicate_keys_hook`); non-`dict` sidecar JSON content; a resolved config path
  escaping the `config/` directory (`config_path_for_node`); a node name containing path
  separators or `..`.
- **`FileNotFoundError`** — `resolve_pipeline_file`/`_resolve_default_in`: a configured-but-
  missing `[project].pipeline` path; a configured path that doesn't look like a pipeline file;
  ambiguous or absent auto-discovery, enumerating what was tried either way.
- **`KeyError`** — `get_node_contract` when a `NodeType` has no registered contract callback
  (a registration bug, not a runtime/user-facing condition); a `NODE_REGISTRY` lookup miss in
  the exec-builder dispatcher.
- **`TypeError`** — an invalid (non-`str`, non-`None`) `source_port`/`target_port` passed to
  `connect()`, raised from `_validate_port`; `Pipeline.submodel()` given a string, the removed
  file-path form (the message names `from modules import <module>` and
  `pipeline.submodel(<module>.submodel, ...)`), or any other definition that is not a
  `Submodel`, such as the imported module, or given a non-string name or `instance_of`.
- **`AttributeError`** (Python's own) — importing a pipeline file whose
  `pipeline.submodel(<module>.submodel, ...)` names a module that defines no `submodel`.

## Testing

- `tests/test_node_specs.py` verifies the node specification:
  - `NODE_SPECS` holds every `NodeType` once, keyed under its own type;
  - each import-time invariant refuses a planted violation;
  - each derived view equals a literal of its members before the specification, so moving a set
    changed no membership;
  - `SINGLETON_NODE_GROUPS`' labels;
  - `node_type_table` refuses a missing, an extra and a non-`NodeType` key, and returns a read-only
    mapping;
  - `selected_input_index` keeps `resolve_optimiser_data_input`'s rules (none, one, several, a
    missing, a stale and an ambiguous selector) and node label;
  - in a fresh interpreter, `haute._node_type` and `haute._node_specs` alone import neither Polars nor
    Pydantic;
  - separately, `haute._node_specs`, `haute._graph_utils`, `haute._types` and `haute` initialise in
    each order without an import cycle.
- `tests/test_node_spec_ratchet.py` holds every `src/haute` module to the ratchet:
  - no unlisted per-type reference;
  - no stale `SINGLE_TYPE_ENDPOINTS` or `NOT_NODE_TYPES` entry;
  - meta-tests that plant each escape and require the scanner to flag it:
    - a comparison;
    - a set literal;
    - an aliased enum;
    - `NodeType("ratingStep")`;
    - a raw `== "banding"`;
    - a string-keyed dispatch dict;
    - a `match` case;
    - a comprehension-built or `**`-filled table;
    - a repeated table key, and a repeated `NODE_SPECS` key;
    - a camelCase literal as a direct call argument;
    - a single-word literal in a node-type argument position (`validate_node_config("banding", ...)`);
    - a new dispatch comparison beside an already-exempt literal;
    - an endpoint comparing a second type;
    - a nested function inside an endpoint.
  - It also requires the scanner to accept each permitted form.
- `tests/test_behavioural_equivalence.py` runs one config and frame through the canvas builder and
  through `run_configured_node` and requires equal frames, for each behavioural type, and a Data
  Input's relative path read alike from a root and a nested pipeline. It also pins each caller's
  own rule.
  - Model Scoring:
    - with no source it passes through on the canvas and is refused standalone;
    - an incomplete chosen source is refused alike;
    - incomplete steps are reported before the source is read;
    - a non-idempotent hook runs exactly once.
  - Apply Optimisation:
    - with no source both pass the first frame through;
    - the incomplete selections tolerated today stay tolerated;
    - an `artifact_path` without a `source_type` is refused;
    - an MLflow source with a non-default `artifact_path` is accepted at runtime (and still loads the
      run's `optimiser_result.json`) and refused by the deploy bundler, today's recorded
      disagreement.
  - The bundled deploy scorer is unchanged, held by its existing tests.

- `tests/test_project_settings.py` verifies the settings parse: a byte-order mark read through,
  a byte that is not UTF-8 named by position, malformed TOML by line and column, every unknown
  table or key named where it is with what that place takes, a retired key in its words, a
  table that is not one, a backslash read as a separator, a path ending in a space and one
  outside the project refused, each call reading the file afresh, a reader's copy not
  reaching another's, every table `haute init` writes read, and the writers keeping the rest
  of the file and refusing what the parse refuses.
- `tests/test_project_settings_lint.py` fails when a module other than the parse names
  `haute.toml` as a path or parses TOML, apart from the readers of other TOML files it lists,
  or takes `settings_path` beside the listed uses.
- `tests/test_project_finding.py` runs every command, and the editor's load, on a table of
  projects (from a folder inside the project, a byte-order mark, a misspelt key, a misspelt
  table, a backslash in a path, no git repository, no `haute.toml`, a second pipeline beside
  the configured one): one reading or one refusal in the same words for every command with
  the same need, `run` and `lint` on a file in a bare folder, a setting edited between two
  calls to a running server read by the second, `haute serve` ending in one line for a
  missing pipeline file; a command without a row fails it.
- `tests/test_project_context.py` verifies the project context: `resolve_project` walking up
  to the first `haute.toml` inside git and its `ConfigError` outside one, the pipeline folder
  from `[project].pipeline` and the root without it, `current_project()` raising
  `NoProjectContextError` with nothing installed and never reading the working directory,
  `project_scope` nesting and restoring, `context_thread` running in the starting context,
  `standalone_project_scope` (an installed project wins; else the file's project; else its
  folder; no file: the working directory's project), a standalone `run()` and a configured
  node called directly reading a relative path from the file's project with the working
  directory elsewhere, an app built for project A serving A after the test installs and
  changes directory to project B, two apps for two projects in sequence each listing their
  own pipelines without a cache reset, `haute serve` outside a project exiting 1 with the
  resolver's message, the uvicorn factory refusing without `HAUTE_PROJECT_ROOT`, interactive
  and isolated worker requests running in the submitting call's project with the worker's
  working directory elsewhere and two projects' requests on one warm worker each reading
  their own (their `utility` too, A then B then A with a cached preamble and a deferred
  import), a job thread reading its request's project, a worker request after `PUT
  /api/mlflow/settings` using the new destination, and `validate_project_path` anchoring a
  relative path at the root rather than the working directory, and (through
  `tests/_working_directory_cases.py`, run in a nested pytest) the test after a strict test
  that undoes its own monkeypatch starting where the process started.
- `tests/test_project_context_lint.py` holds the ratchets, each an exact list of allowed
  sites with the reason: no `os.chdir` or `monkeypatch.chdir` in the tests apart from
  `tests._project.use_project` (which installs a test's project and runs the test in its
  folder, as `haute serve` runs in its project's root), the harness (a strict test runs in
  its project; every test ends in the directory its test process started in, even after a
  strict test undoes its own monkeypatch) and tests of code that itself changes or
  reads the working directory (the spawned interpreter's relative path, the Databricks
  bootstrap), and
  no `Path.cwd()` / `os.getcwd()` in `src/haute` apart from the CLI group's one read of the
  shell's directory, the Polars spill folder fixed at import, the standalone entry point for
  a pipeline with no defining file (`standalone_project_scope`) and the underwriter app's
  guard that a release never replaces the working directory.
- `tests/test_column_contracts_adoption.py` verifies builder contract adoption, parser/executor boundary enforcement and the boundary checks' messages, a draft banding factor passing through without a contract error, codegen metadata, model-score exceptions, and overhead benchmark.
- `tests/test_registry_contracts.py` verifies exec/codegen registration metadata, duplicate/missing-entry failures, readiness/idempotence, and behavioural-body detection.
- `tests/test_sidecar_golden.py` verifies canonical sidecar JSON emission and loader round-trip.
- `tests/test_polars_steps_rendering.py`, `tests/test_polars_steps_expressions.py`, `tests/test_polars_steps_execution.py`, `tests/test_polars_steps_persistence.py`, `tests/test_polars_steps_routes.py` and `tests/test_polars_steps_frame_starts.py` verify the step schema (every invalid payload names its step), golden rendering per step kind and expression type (a cast's required `strict` flag
writing `strict=False` on a cast and a text parse when false and nothing when true; a statement too long for one line read back through its step's line range; the restyle's brackets, quoting and escapes), the multi-line layout of a long select, a two-aggregation group-by and a join one column too wide for the function body beside the golden join that fits exactly (`test_long_statements_break_one_argument_per_line`), a long free-code statement kept as authored (`test_free_code_keeps_its_authored_layout_however_long`), a long text variable parenthesised only when that makes it fit (`test_a_long_variable_is_parenthesised_only_when_that_makes_it_fit`), the layout's refusal of any statement outside the renderer's vocabulary (`test_the_layout_refuses_a_statement_outside_the_renderer_vocabulary`), every golden and corpus rendering, inside a function body, left unchanged by `ruff format --isolated --line-length 88` with quotes preserved (`test_rendered_code_is_a_fixed_point_of_ruff_format`), exponent floats written without the `+` ruff drops (`test_floats_with_an_exponent_render_as_ruff_writes_them`), free code whose lines end in whitespace keeping its steps through `ruff format` while a multiline string keeps its spaces at run time (`test_free_code_trailing_whitespace_survives_ruff_format_with_its_steps`), a frame-mode body opening with a bare string staying a fixed point with its value (`test_a_leading_bare_string_step_is_a_fixed_point_with_its_value`), value-versus-expression operand positions, the extraction fixpoint, `NodeData` materialisation, chunk classification of the materialised code, assistant re-materialisation, executor runs of every step kind, incomplete and unknown-input run-time errors, `input_mapping` rejection, codegen/parse round trip with no `config=` and no steps file, the steps lifted back with ids from kind and place (READ-22), a hand edit keeping the other steps (an edited or respelled statement, an older spelling, an unstable sort, each loading as a code step, an edited comment kept on its step, line-end spaces taken off as `ruff format` takes them), a transform with keyword-only parameters staying code, an unfinished list kept in `.haute.json` behind the placeholder, the `config=` refusal saying where the steps go, no polars file collected or written, save-time warnings, the node-scoped save of a transform's code, submodel flattening rewrites (downstream and internal stepped consumers, the latter executed), the render and free-code columns endpoints, and the extended vocabulary (golden renders, step-indexed rejections, and an executed program covering ordered windows, date arithmetic, string parsing, quantile and filtered aggregates, whole-frame summaries, null literals, and join validation), and nested expressions (golden renders for every operand position, the depth cap, literal-only positions, and an executed program), the expression additions (golden renders, step-indexed refusals and an executed program for a window's expression value and row filter, operand function arguments, `divide`, conditional branches and `sum_horizontal`, a window filter refused on a positional aggregate and a row count refusing `of`, and the generated shapes proved by the lineage and cardinality models), reshaping and dtype selectors (golden renders and rejections for select/drop types, dtype aggregations, pivot and unpivot; a cell-for-cell parity check of the pivot lowering against `LazyFrame.pivot` for every offered aggregate on populated, all-null, absent and empty inputs; an executed program; and a check that the generated shapes stay inside the lineage and cardinality models with and without dtypes). Its frame-start cases cover the required `start` argument, an empty frame-mode list rendering to empty code, a `source` step refused at any frame-mode position, `join`/`concat` refused against an empty eligibility list, byte-identical rendering of every other kind in both modes, `NodeData` materialisation for a Data Input (empty list, valid list, broken list, and a Scenario Expander's integer `steps` left alone), a stepped Data Input's validation carrying `steps` while its sidecar writes none (`test_data_input_validation_carries_steps_and_its_sidecar_writes_none`), a Data Input's codegen/parse round trip (the rendered code after the load scaffold, and a lone `df = (df.head(2))` free-code step reloading in step mode), the placeholder round trip keeping unrenderable steps behind empty code, with the list in `.haute.json`, read back by the parse `haute run` and a deploy use and refused, naming the node, when that file does not hold it (`test_data_input_incomplete_steps_fail_on_every_path`), the save warning naming the Data Input's step, the render endpoint in frame mode, every corpus translation without inputs reloading unchanged on a Data Input, and a free-code step whose code opens with a comment keeping its steps on every frame-start surface through the editor's save and the assistant's apply (`test_comment_first_free_code_keeps_its_steps_through_the_editor_save`, `test_comment_first_free_code_keeps_its_steps_through_the_assistant_apply`).
- Global constants: `tests/test_config_io.py` covers the file's round trip and every
  refusal; `tests/test_parser_roundtrip.py` the byte-identical round trip of every kind of
  constant, with and without a submodel file, and a missing file as a load error that keeps its
  lines; `tests/test_parser_fail_loudly.py` the constructor keyword and every refused binding;
  `tests/test_pipeline.py` the keyword, the sentinel and importing generated files;
  `tests/test_polars_steps_persistence.py` the reserved step variable name.
- `tests/test_polars_steps_catalogue.py` reads the editor's `catalogue.ts` and holds its step kinds and required fields, operators, aggregates, join and fill vocabularies, cast types, function argument shapes and depth cap equal to the renderer's. It also holds the step shapes fixture (`frontend/src/panels/editors/polarsSteps/__tests__/fixtures/stepShapes.json`) equal, byte for byte, to what `scripts/regen_step_shapes_fixture.py` writes: each case a step list rendered by `render_node_steps` and read back by `lift_steps`, as `_config_builder` gives a node's steps to the editor, built from the renderer's vocabularies (every aggregate, with and without a row filter and over every column of a type, every window aggregate, function, operator, condition operator, number, operand and literal type, cast type, fill strategy, join type, row order and validation, pivot aggregate) with each optional setting present and left out, plus the corpus translations; and it requires every entry of those vocabularies, and every expression type the renderer dispatches on, to appear in the fixture, so a new entry cannot go unchecked. A change to the renderer or reader that changes a case fails until the fixture is regenerated; the editor's `frontend/src/panels/editors/polarsSteps/__tests__/stepShapes.test.ts` then checks it.
- The free-code cases in `tests/test_polars_steps_rendering.py`, `tests/test_polars_steps_persistence.py` and `tests/test_polars_steps_routes.py` cover multiline rendering and inclusive line ranges, syntax and control-flow validation without executing code, execution between structured steps, actual runtime error locations, helper-return and trailing-comment round trips, and render API responses, including the columns resolved after each free-code step (a column the code creates, a `Datetime` column's type carried through, a frame-mode `df`) and the reason given when they cannot be (an input with no known columns, code that fails on an empty frame).
- `tests/test_polars_steps_corpus.py` executes the 47-snippet equivalence corpus in `tests/fixtures/polars_steps_corpus/` (hand-written Polars across 18 categories and each snippet's step translation, auxiliary upstream nodes included) on a normal and a hard synthetic dataset (`tests/assistant_eval/_frames.py`, shared with the assistant evaluation), comparing exact dtypes, null patterns and row order (order-free only where the snippet leaves it unspecified) and requiring the same exception class when the snippet raises; the two snippets the vocabulary does not express (Enum categories, `cut` banding) are listed with their reasons and the suite asserts those constructs are still absent from the vocabulary.

Tests live under `tests/`, predominantly as behavioural unit tests against the real decorator
API and real JSON round-trips rather than mocks:

- **`test_pipeline.py`** — `Node`/`Pipeline`/`Submodel` decorator registration, `run()` and
  `score()` refusing an empty pipeline,
  arity validation (`TestNodeArityValidation`), edge wiring and topo-order delegation, output
  resolution (`TestOutputResolution`), duplicate-name rejection
  (`TestDuplicateNodeName`), instance-reference fail-loud behaviour
  (`TestInstanceReferencesFailLoud`), the API-input deploy-seed marker
  (`TestApiInputDecoratorMarksSeed`), `score()` refusing a pipeline with no request input
  leading to its response in deploy's sentence and never seeding a Data Input
  (`TestScoreSeedsARequestInputAlone`), and `to_graph()` shape/inference (`TestPipelineEdgeCases`
  and scattered `to_graph` tests across other classes). The input-identity release adds the
  full `score()` seed matrix here: an unnamed (`None`) source edge is the whole-output
  channel and does not create a labelable port; bare frame accepted at zero named ports
  (including that unnamed-edge case) and one named port; bare frame rejected at 2+ named
  ports; exact one-key dict accepted at one named port; dict
  rejected with missing keys, with unknown extra keys, and against a zero-port source — every
  rejection an `ExecutionError` naming the ports — plus `run()` port-aware frame selection
  for one- and many-frame apiInput sources. `test_run_raises_typed_rating_miss_from_a_lazy_output`
  and `test_lazy_output_is_collected_inside_the_scenario_context` pin lazy-output collection.
  `Pipeline.submodel()` records the imported definition, refuses (`ImportError`) one defined
  in another project's `modules/` folder (a `Submodel` records its defining file, and one
  from a `modules` folder must come from the folder beside the registering pipeline: in a
  process that imported another project's `modules` first, `from modules import` returns
  that project's module from Python's cache), and refuses a file path and a module
  with `TypeError`; `TestStandaloneSubmodels` runs pipeline files that import their
  definition modules from `modules/`: a run and `score()` through an occurrence match
  `haute run`, two occurrences of one definition each run, a pipeline whose nodes all live in
  a submodel runs, a port input takes its parameter's place, the module is an ordinary
  import that a run adds nothing to, and a module without a `submodel` fails the import with
  Python's `AttributeError`.
- **`test_standalone_nodes.py`** — the standalone configured-node runtime: a sidecar-typed node without `config=` is
  called as a plain function; every configured type run as a declaration returns what its work produces (a Data Input's loaded rows, a Model
  Score's predictions, an Output's assembled document, a Live Switch's scenario-selected
  frame (`run()` and `score()` never running the inactive branch's source or the node between
  it and the switch), an Edge Join's joined rows, a Constant's frame from its sidecar, and a Constant with two
  entries of one name refused as the executor refuses it); a Data Input, Model
  Score, Rating Step, Scenario Expander and Explore hook receives the configured result as
  `df` and an External File hook its inputs and `obj`; a sidecar edit changes the next run
  without re-importing the module; `has_empty_body` accepts `...`, `pass` and a docstring and
  rejects a body that does anything; registration rejects a declaration with a body, a hook without one
  and any body on a code-less type, whose `df` parameter is just an input; a hook returning
  `None` raises `ExecutionError`; a configured node defined without a file fails loudly when
  it needs its sidecar; calling a configured node's decorated name runs the node while a
  transform's decorator returns the function itself; and a submodel definition's
  `pipeline_dir` resolves its sidecars from the owning pipeline's directory, with an invalid
  value rejected at construction.
- **`test_read_user_text.py`** — a pipeline file and a submodel file that are not UTF-8
  refused by the parser naming the file, the line and the byte, a byte order mark dropped, and
  a node's JSON config that is not UTF-8 refused naming the file and the byte, at the parse and
  where the node runs; `tests/test_pipeline_recovery.py` the editor's side of the same files.
- **`test_pipeline_repair_actions.py`** — the whole-document save (`collect_node_configs`)
  and Recover writing byte-identical sidecars, without `contract`, for one configuration
  whatever its key order.
- **`test_config_io.py`** + **`test_config_io.py`** — sidecar save/load
  round-trips, path conventions (`TestConfigPathForNode`), Windows-reserved-filename rejection
  (`TestIsWindowsReservedFilename`), `collect_node_configs` (including filename
  sanitisation of the node label without node-id remapping), banding compaction, rating canonical-row validation/emission,
  and preservation of the prior sidecar when validation fails.
- **`test_config_validation.py`** — `VALID_KEYS` registry completeness
  (`TestValidKeysRegistry`), `unrecognized_config_keys` / `reject_unrecognized_config_keys`
  behaviour, and alignment between the decorator kwargs of the three types
  `_build_node_config` builds and the config keys it produces
  (`TestBuildNodeConfigProducesValidKeys`, `TestConfigKeyTupleAlignment`).
- **`test_node_config_models.py`** — `NODE_CONFIG_MODELS` has a model for every `NodeType`,
  each shape closed and strict with a description on every key; every palette default
  (`node_defaults.json`) passes its shape, and every one but the Edge Join's (a new join has
  no keys until the user picks them) passes the whole model; every sidecar and decorator config
  of the bundled example projects, the assistant's example pipelines and the test fixture
  projects validates; per node type, a value of the wrong type, one outside its enumeration,
  `null` where the key does not take it, and an undeclared nested key are refused with a
  `NodeConfigError` whose `setting` is the value's path, and each key that takes `null` accepts
  it; validation returns the config unchanged (an integer in a number field stays an integer,
  key order is kept); Model Training's `check` refuses a malformed `evaluation`, a `tuning`
  its family cannot run and a GPU on a CPU-only family, and its `completeness` names a missing
  target, objective and tree features, a malformed `tuning` is refused with no `evaluation`
  chosen and a valid one passes (its trial-fit budget waits for the split); a Source Switch with no input mapped passes, one with an empty
  scenario is refused (a build of it too, though the empty scenario is on an inactive input),
  and a build of a Rating Step with a malformed table and unfinished steps refuses the table,
  and one mapping a disconnected input is unfinished.
- **Boundaries** (`test_node_config_models.py` and each boundary's own module) — each refuses
  one malformed config of a type it did not check before: the parse a malformed banding
  sidecar (`test_pipeline_recovery.py`: the node opens unavailable with the model's message),
  the save a Quote Response with an invalid mapping path and a Source Switch with an empty
  scenario (400, nothing written), the node-scoped save an Optimiser Apply with an unknown
  `source_type` (409), a preview of a request graph with a wrong-typed value (422
  `node_config_invalid` on that node), a standalone `Pipeline.run()` of a pipeline whose
  Constant sidecar holds a non-text `name`, or whose Model Training, Data Output or
  declaration-only Load File sidecar is missing or malformed (refused before any data is read),
  each action start on an unfinished config (training without a target, a solve without an
  objective, a Data Output write without a path: refused with the gap's message), and a submodel
  route given a graph with an undeclared key (422); and each still accepts the unfinished
  forms (an incomplete Model Score source saves, which the save-time contract derivation used
  to refuse). Clearing each editor control that writes `null` saves, reparses and reloads. The
  deploy scorer's private keys pass on a built node and are refused at save, and a deployed
  multi-quote request answered as one frame keeps one answer per row even where two answers
  coincide. `timeout` in a Model Training or Optimiser config is an undeclared key.
- **Recovery** (`test_pipeline_repair_actions.py`, `test_node_config_recovery.py`) — Recover
  settings on a `step_count` of `0` takes the palette's `21`, reported `defaulted` with a
  warning, and writes a config that loads; on two banding factors, one valid and one with a
  boundary that is not a number, keeps the valid one, removes the other and reports exactly
  that; on a Rating Step with a valid table, a table whose value is not a number and a combined
  output with no column, keeps the valid table and removes the other two; on an unknown provider
  branch, or two factors writing one output column, it is refused
  and writes nothing; an Edge Join without `maintain_order` takes its join type's order; an issue
  the model's `completeness` names is reported as a completeness entry.
- **`test_node_reference_docs.py`** — beside the page checks below, every node page's
  generated config-keys table matches what `scripts/generate_node_config_reference.py`
  writes from the models (`--check`).
- **`test_parser_helpers.py`** — AST extraction (`TestExtractDecoratedNodes`),
  function-body extraction keeping the comments above the first statement and none from a
  multi-line signature (`TestFunctionBodySource`), decorator kwarg parsing, `_build_node_config`
  for the Edge Join, Explore and transform it builds (`TestBuildNodeConfigExtended`),
  `_resolve_node_config` sidecar and contract paths (`TestResolveNodeConfig`, including every
  folder-backed type parsed from its palette-default sidecar while the inline builder refuses
  it, and a sidecar-backed node's other decorator keywords refused by name), and edge/GraphNode building (`TestBuildEdges`,
  `TestBuildRfNodes`), including deferred cross-boundary endpoints and fail-loud rejection of
  genuinely dangling connects.
- **`test_graph_shape_contracts.py`** — Explore in/out-degree contracts
  (`TestExploreGraphShape`), single-node and empty-graph edge cases, submodel boundary handle
  matching, and round-trip drift (`TestRoundTripDrift`).
- **`test_scaffold.py`** — with `[ci] requirements_lock`, GitHub's set holding the Package
  lock workflow (`on: push`, `main` left out, its `paths:` naming the three package files,
  the workflow itself and the setup action, so a push that only brings the workflow in starts
  a run; its job on the configured runner, keeping `haute-lock/` on failure), the lint job's
  check keeping nothing and no job allowed to push; Azure DevOps' one file with the setting
  on: the `packageLock` parameter last and off by default, the stages under the two template
  expressions (the lock stage alone under one, every stage the file has with the setting
  off, each but Validate unchanged, under the other), the lock job's steps as written above
  on the project's Python and runner, the lock check's script run in a POSIX shell for a
  current lock, a stale one, a failure before a lock was made and a folder left by an
  earlier run (the mark set only when a lock was made), Validate's jobs locking before they
  install, no later stage locking, and a text that is not the generated pipeline refused;
  GitLab's set refused (`ValueError`); `[ci] runner` held by every job of each provider's files, for
  every deploy target and every workbench store: the jobs found by walking the parsed
  files, never from a list of their names (GitHub's every job with steps, through each
  workflow a job calls; Azure DevOps' every job and deployment of every stage; GitLab's
  every job, none naming `tags` of its own or switching the default's inheritance off),
  each asserted to run on the runner named, and without one on the hosted Ubuntu or
  untagged; a name the YAML cannot hold refused; Azure DevOps' `azure-container-apps` pipeline logging in to the
  registry through an `AzureCLI@2` step under the service connection, naming no
  `haute-credentials` group and no secret of Azure's, an empty connection refused, and every other
  target's pipeline as it was; for every provider, a target in `PROMOTING_TARGETS` has one
  staging job whose steps run in the order the staging job's contract gives (`check-run`
  first on GitHub and Azure DevOps and absent on GitLab, `--record` and `--staged` chaining
  `staged.json`, `smoked.json` and `checked.json`), publishing `checked-release` on success
  alone and `impact-report-<attempt>` on failure, by the step `check-run` looks for, and
  every other target one staging job with no record; GitHub's `staging` job and `verify` job
  holding exactly `actions: read` and `contents: read`, `verify` holding no secret and no
  environment, the `run` input reaching the script only as an environment value, and the
  production job checking out `verify`'s commit with `fetch-depth: 0`, holding no download
  step and no API call,
  and uploading `production-release-<attempt>` before its Tag release step; the verify
  script, taken out of the generated workflow and run with this interpreter against a
  stand-in of GitHub's API on a local port, refusing with no output written: an input that
  is neither an ID nor a run's address, a run of another workflow, of another branch, from
  another repository, a commit main no longer holds (`behind`, `diverged`), a latest attempt
  whose `Staging` job failed after an earlier one passed, a `Staging` job missing, no
  `checked-release`, two, an expired one, an archive without `checked.json`, and each of a
  401, a 404, a 500, a timeout and an answer that is not JSON; and for a run that passes,
  writing exactly the compare's commit and the downloaded record, the storage address asked
  for without the token; GitLab's production
  job needing the `staging` job alone, cloning with `GIT_DEPTH: "0"` and passing
  `HAUTE_RELEASE_CODE`; Azure DevOps'
  `Staging` stage one `deployment` under `staging` with `download: none`, the file's
  `lockBehavior: sequential`, and `DeployProduction` downloading `checked-release` alone
  and releasing it from `$(Pipeline.Workspace)/checked-release/checked.json`, its checkout
  with `fetchDepth: 0`; the Tag release
  script, run in a scratch repository with a stand-in `uv`, tagging a new tag, leaving one
  on `HEAD` and failing on one naming another commit, an annotated one read by its peeled
  commit; every CI provider × deploy target combination, complete
  YAML/TOML structural validation (including release conditions and exact secret
  placement, the deploy triggers naming only the pipeline
  folder and the test quotes' folder among folders), blank starter pipeline/test content, root-`main.py` removal, and absence of
  generated prompts and node sidecars.
- **`test_docs_accuracy.py`** — executable deployment-documentation parity for the
  real scaffold tree and starter node count, registered CLI commands, public Python
  imports, target secrets, and configured pipeline path, plus negative drift fixtures.
- **`test_project_root.py`** + **`test_project_root.py`** — `get_project_root` walk-up
  behaviour, `is_haute_project`, and the full `resolve_pipeline_file` four-tier fallback
  (`TestResolvePipelineFile`, `TestTomlConfiguredPipeline`, `TestLooksLikePipelineFile`), and
  the configured pipeline's real cause (`TestConfiguredPipelineCause`: `.PY`, a trailing space,
  a file held open, a file read without a pipeline).
- **`test_project_layout.py`** — the pipeline folder for a nested, a root-level and an
  unconfigured pipeline, a malformed `haute.toml` refused, and the default model folder in
  each case.
- **`test_node_builder.py`** — `NodeBuildHooks`/`wrap_builder` interception semantics.
- **`test_executor_builders.py`** + **`test_codegen_builders*.py`** — per-`NodeType` builder
  and column-contract behaviour; this is shared fixture territory between this component's
  registry and execution-engine/codegen, since all three read the same `NODE_REGISTRY`.
Property/round-trip style coverage (`TestRoundTripDrift` in `test_graph_shape_contracts.py`,
`test_codegen_roundtrip_property.py`) asserts that parse → build → save → parse is stable for
generated graphs.

- `tests/test_polars_steps_expressions.py` covers Constant operands: both positions' golden renders and
  references, each slot's constant types (comparison, string operator, fill, branch and every
  typed function argument), the refusal of a type argument and of an invalid name,
  `reference_problem` on an undefined constant, a wrong type and a negative source value, and the
  render route's and save's refusals; `tests/test_polars_steps_catalogue.py` holds the editor's
  `OPERAND_KINDS` equal to the renderer's.
- `tests/test_global_constants_runs.py` verifies that one graph run under `live` and `nb_batch`
  reads each source's value in Transform, Data Input and External File code; that `getattr` and
  f-string reads resolve while an `eval` of a string fails with the untracked-read message; that
  a missing source value, an undefined name and a load error fail only the reading node; that a
  Data Output write started under `live` reads the batch scenario's values; that the Model Score
  builder hands the run's table to `ModelScorer` and deployed Model Score code reads `live`
  values; that the cached preamble namespace is not mutated; the deploy validator's refusals;
  that a view pickles; that a trace formula shows and computes a constant's value; and that
  a standalone `run(source=...)` agrees with the executor and `score()`, through a Quote
  Input, reads the `live` values, two runs on two threads
  with a grouped lazy callback each read their own values, a missing source value and a file
  that fails to load fail the reading node, and a module-level read says where constants are
  read.
