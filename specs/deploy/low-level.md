# Deploy — Low-Level Specification

## Module map

| File | Responsibility |
|---|---|
| `src/haute/deploy/__init__.py` | Public API surface (`deploy`, `deploy_resolved`, config/result re-exports); the up-front credential check (`check_credentials`, which `haute deploy` runs before parsing: a Databricks target's `_mlflow.check_databricks_credentials`); dispatch (`_dispatch_resolved`) by `config.target`, resolution having checked the target. |
| `src/haute/deploy/_config.py` | `DeployConfig` (user input), `check_deploy_settings` (resolution's first step: the settings no deploy can use, refused by name), `check_deploy_target` (a planned or unknown target, refused naming where it was set, also as the settings are read), `push_registry_problem` (an empty `[deploy.container] registry` where the push needs one: a workbench app image or a build-and-push-only target's; `haute app build --push`, the platform deploy and `haute ci registry-host` refuse in its words), target sub-configs (`DatabricksConfig`, `ContainerConfig`, `AzureContainerAppsConfig`, `AwsEcsConfig`, `GcpRunConfig`, `SafetyConfig`, `CIConfig`), `haute.toml` loading + schema validation (each table read through `_TomlTable`, whose
`get`/`optional`/`array` refuse a value of another type than its key takes, and a table that
is not one, naming `[section] key`; the test quotes' folder, `_test_quotes_dir`: `[test_quotes] dir` or `DEFAULT_TEST_QUOTES_DIR`, `tests/quotes`, when it names none, that default only while it holds test quotes (`test_quote_files`, its `*.json` files by name), a `dir` that is empty refused rather than read as none, a folder outside the project or
reached through a link refused through `ordinary_path_problem`; the `[mlflow]` table, owned by the MLflow settings endpoint, is accepted with exactly the tracking-uri and folder keys; the retired single-mode key is an unknown key), base-image pinning validation, `.env` loading, `resolve_config()` producing `ResolvedDeploy`, the bundled artefacts' digests and the `RequestRows` record among it. |
| `src/haute/deploy/_pruner.py` | Graph pruning to the output node's ancestors, walked backward from it (`_live_ancestry`) following only the live input's edges at each `liveSwitch` it reaches; discovery of the output node and of the request inputs. |
| `src/haute/deploy/_node_roles.py` | What a deployment reads off a node's type: `DEPLOY_ARTIFACTS`, a `node_type_table` naming for every node type what a node of it reads that the bundle carries (`DeployArtifact`: a Data Input's dataset, a Load File's file, a Model Scoring node's model, an Apply Optimisation's optimiser result, nothing for the rest), which the bundler collects by, the scorer's interception serves from the bundled copy, and validation checks a carried dataset by; `is_workbench_input` and `is_quote_input`, the two request inputs read off the node specification (its request-input and workbench fields). |
| `src/haute/deploy/_bundler.py` | Artefact discovery and collection (`collect_artifacts`): external files, file-backed optimiser artefacts, supported MLflow-sourced local models + feature contracts (each model-score node's stored mlflow_destination key, absent = the local folder, is resolved once through `resolve_backend` and that backend drives both the registry lookup and the download), and retained Data Inputs; path resolution plus canonical provider/schema validation and a bounded one-row readability probe. An Optimiser Apply chosen from an MLflow run or registered model has its `optimiser_result.json` downloaded once, at bundle time, into a folder the resolution's resources own (`download_mlflow_optimiser_result`), bundled, and served as a file source (`served_configs`). |
| `src/haute/deploy/_schema.py` | Input schema inference (read source file schema), a Workbench Output's schema from its tables (`workbench_output_schema`, none for any other output), output schema inference (dry-run scoring with the bundled artefacts) with an on-disk cache under the resolved project root (`SCHEMA_CACHE_FILE`, `.haute_cache/output_schema.json`: `{"entries": {fingerprint: schema}}`, one entry per graph-and-artefact fingerprint, the newest `_SCHEMA_CACHE_ENTRIES` kept, written by `atomic_write_text`, a file that is not such a cache warned as corrupt and recomputed), and bundle-time, target-aware batch strategy planning (`infer_deploy_execution_policy`) over the shared one-quote sample (`_read_sample_row`: a Quote Input with tables its sample file's first quote as a `QuoteRequest`, planned on its shredded tables), with a hard-capped-worker dry-run fallback (`_capped_worker_output_schema`) for an unprovable group-by. |
| `src/haute/deploy/_batch_scoring.py` | Multi-row `/quote` scoring in a hard-capped spawn worker: the picklable `BatchScoreRequest`/`BatchScoreOutcome` pair, the child entrypoint `score_batch_worker`, and the parent supervisor helpers `prepare_batch_scoring` (which admits the batch and stages its request) / `accept_batch_outcome` / `deploy_batch_timeout_seconds`; the child scores the batch as one frame, counting the rows it sank against the request's, or quote by quote as the deployment's `RequestRows` says. |
| `src/haute/deploy/_request_rows.py` | How a deployed pipeline answers a request of several quotes: as one frame, in request order, or quote by quote. `prove_request_rows` walks the pruned graph from the request input to the response with `_FrameFacts` per edge (one row per quote, one row, or any rows; from the request; built only from what the deployment carries), each node by its type's rule in `_REQUEST_ROWS` (a `node_type_table`, so a new type fails at import until the proof has a rule for it), each code box parsed by the column-lineage program parser (`_parse_program`, cardinality form) with every expression of a kept selection, column addition or null fill classified by `classify_row_local_expression` and a selection that reads no column (`column_free_select_argument`, a literal alone is one row whatever the quotes) refused as dropping quotes, and returns the refusals (`RowRefusal`: node, operation, effect), each a reason the batch cannot be one frame, and the joins to check (`LookupCheck`). `check_lookups` builds each checked side through `score_graph_lazy` over the bundled artefacts and runs the streaming duplicate check (or the one-row check for a cross join). `RequestRows` is the manifest record (`to_manifest`, `from_manifest`). `answers_quote_by_quote` routes a served request, and `check_answer_rows` and `check_quote_answer` are the count backstops of the two ways. `record_digests` and `copy_verified` bind the bundle to the digests resolution recorded. |
| `src/haute/deploy/_scorer.py` | Runtime scoring engine (`score_graph`, `score_graph_lazy`, taking a `QuoteRequest`, the quotes as their records, or a frame of them (`request_records` reads either: a Workbench Input's dry-run sample is a frame its tables type), which the request input reads, a Workbench Input or a Quote Input with its file chosen (`quote_input_with_tables`), any other input node refused by name; a Quote Input's shredded into a frame per port by `shred_request`, and `request_rows`, the deployment's `RequestRows`, under which `score_graph` answers a multi-quote request as one frame (counting its answer) or quote by quote (`score_quote_by_quote`), or None, the default, for a dry run; every served caller passes the manifest's; `reads_one_quote_per_request`) shared by every deploy target; `NodeBuildHooks` interception for live-input injection and artefact-path remapping; stat-gated model/contract caches; execution admission. |
| `src/haute/deploy/_project_modules.py` | Project-module resolution for the bundle (`resolve_project_modules`): the project-local `utility` package the preamble resolves, which deploy ships; every other project-local static import, which validation refuses; and the installed distributions the served code imports from (`ProjectModules.distributions`), which the deployment installs. Each import of the preamble, a utility file or a node is judged as execution resolves it (`_execution_path`: this process's path without the project's folders or the current directory, which Haute never puts on it): one that resolves there is an installed package's, whatever file of that name the project holds; one that does not, and a project file answers, is project code the bundle does not carry, refused; `utility` is skipped only while the project has a utility package. The resolution passes the pins of the runtime the release is built for (resolve_config's runtime_target, the config's target unless the caller builds another: a workbench release resolves for a container). |
| `src/haute/deploy/_validators.py` | Pre-deploy validation (`validate_deploy`): structural checks + exactly one test-quote scoring pass, returning successful per-file results to its caller, the pass left out with `test_quotes=False` (a workbench project's build, which checks its test quotes itself); `score_test_quote_file`, one file scored and compared as `score_test_quotes` scores each, answering its result; golden test-quote parsing and expected-output tolerance comparison, walked into a Workbench Output's tables (`_first_mismatch`); `score_test_quotes`; `_workbench_form_errors`, the form the Workbench nodes took their tables from, as resolution kept it, held to the pipeline's sheets; `price_test_quotes_live` (`LiveTestQuotes`), a file's cases priced one request each against a live endpoint by `haute smoke`, each expected output checked by `_response_errors` as `score_test_quotes` checks it; `response_changes` (`ResponseChange`), every place a priced response differs from an accepted one, both first rendered by `pruned_document` as a deployed pipeline renders a response (a request, which holds no null and no empty table, is unchanged by it), walked into objects and lists, a leaf compared by `_expected_value_matches`, which the underwriter app's check of a save's prices uses; both walks pass each leaf through `served_temporal`, so a date, date-time or time is compared, and reported, by the ISO text the response serves; `endpoint_cases`, a test-quote JSON file's rows (`_file_cases`) as `EndpointCases`, the `_TestQuoteCase`s an endpoint takes and how many hold a change it refuses: for a pipeline whose request input is a Workbench Input (`workbench`), no MTA or cancellation, and each other without what is typed of its charges and what it charges (`_as_endpoint_takes`), and for any other every row as it is written, whatever its fields are named; `asks_a_workbench`, which of the two the pipeline in a file is, read from its code with nothing resolved or run, for a command that prices on an endpoint already deployed; `test_quote_requests`, the same of every file `test_quote_files` (`src/haute/deploy/_config.py`) finds. |
| `src/haute/deploy/_utils.py` | Shared helpers: `get_user`, `get_haute_version`, `build_manifest` (the canonical deploy-manifest schema, `resolved.request_rows` and `resolved.artifact_digests` written in), `artifact_file_name` (the one flat file a bundle stores an artefact under: its key, or for a node inside a submodel, whose runtime id holds `/`, the key's digest and file name, so two occurrences of one definition never share a file), `shipped_graph` (the pruned graph as the bundle carries it, every Workbench Input's `sample` left out, submodels' graphs included), `owned_build_dir` (the fresh directory a build stages in under `<project root>/.haute_build`, `BUILD_DIR_NAME`, removed when the build ends unless kept). |
| `src/haute/deploy/_mlflow.py` | Databricks target: `deploy_to_mlflow`, `get_deploy_status`, no signature of its own (MLflow records the one `HauteModel.predict`'s type hints give, an object of any values per quote, in and out), conda-env building (`served_lock`: the served haute's whole closure with `mlflow`, Polars, pandas, NumPy and the bundled engines, locked for Model Serving; `_pip_requirements` names each locked distribution at its version), Databricks Model Serving endpoint create/update and the wait until it serves the registered version, connectivity pre-check, the up-front check that every Databricks credential is set (`check_databricks_credentials`), and the MLflow destination check (`_resolve_mlflow_databricks`) that binds its logging and registry calls; the artefacts MLflow logs are staged by `copy_verified` into a temporary directory, so the model carries the bytes resolution checked. |
| `src/haute/deploy/_release_record.py` | A run's release record (specs/deploy, Production releases what the approved run checked). `ReleaseRecord(step, target, model, commit, ci_job, staging, production, release_code)`, frozen; `Step`, one of `"staged"`, `"smoked"`, `"checked"` and `"released"`, the step that wrote a record, and `TAKES`, the record each step takes (the smoke test the `staged` record, the impact analysis the `smoked`, the production step the `checked`; `haute ci release-tag` reads the `released` one); the artefacts, `ModelVersion(endpoint, model, version, version_id, metastore_id)` and `AppImage(app, image, version, revision)`; `CiJob(provider, run, attempt)`, read by `ci_job()` from the provider's own variables (GITHUB_RUN_ID and GITHUB_RUN_ATTEMPT; BUILD_BUILDID and SYSTEM_JOBATTEMPT; CI_PIPELINE_ID and CI_JOB_ID), None outside CI; `write_record(path, record)`, the record as canonical JSON (`format: RECORD_FORMAT`, keys sorted, compact, UTF-8, written atomically); `read_record(path, *, written_by, target=None, model=None)`, the record the step *written_by* wrote, read through one validator whatever reads it, every refusal a `DeployError` naming the file: missing or unreadable, not JSON, another `format`, a field missing or of the wrong kind, an image not named by digest (`DIGEST_REFERENCE`), a commit not 40 lower-case hexadecimal digits, a release code on a record of a step before the impact analysis or none on the impact analysis's or the production step's, an impact analysis's record whose code is not the one its fields give (changed by hand), another target or model (when given), or another step's record, worded by the steps ("this is the staging deploy's record: the production step takes the impact analysis's"); `passed(record, step)`, the record *step* writes on the one it took, its `ci_job` the job writing it; `release_code(record)`, the first eight hexadecimal digits of the SHA-256 of the checked record's canonical JSON without its code, which `passed` sets on the impact analysis's record and the production record repeats; `released(record, production)`, the production step's record. |
| `src/haute/deploy/_promotion.py` | What the targets that release production from staging share: `STAGING`, the name a refusal gives the staging service; `commit_or_refuse(commit)`, the commit checked out, refused when git named none; `not_behind(commit, running, project_root, *, untag)`, the production step's rule that it never releases a commit behind what production runs (high-level, Never behind what production runs): *running* the commits production runs now, each passing when it is *commit* or an ancestor of it (`git merge-base --is-ancestor`), and refused, naming both, when *commit* is its ancestor, when neither is the other's, or when it is not in the history checked out, *untag* saying which tag to remove where a rewritten history is meant; `Check`, the smoke test or the impact analysis; `staged_artefact(config, result)`, the artefact a staging deploy's `DeployResult` names (its `artefact`: what a deploy put into service, by an identity nothing can point elsewhere), refused for a target outside `PROMOTING_TARGETS`; `hold_staging(config, record)`, refused unless staging serves exactly the record's artefact, which a check calls before it scores and again once scoring ends, each target's own (`_databricks_promotion.serves_record`, `_azure_container_apps.runs_record`); `check_address(config, record)`, where a check scores staging: the Databricks staging endpoint the record names, or the recorded revision's own address (`_azure_container_apps.revision_address`), never the app's. No pass is recorded anywhere: the checks write no tag on staging. |
| `src/haute/deploy/_databricks_promotion.py` | Production released to a copy of the staging version the run checked (`haute deploy --from-staging` on Databricks). `COMMIT_TAG` and `SOURCE_TAG`, the model-version tags, written for people reading the registry; `COMMIT_TAG` is read back only by the production step, as the commit each version the production endpoint serves was released from (`_running_commits`); `tag_commit(client, name, version, commit)`, which a deploy calls on the version it registers; `registry_workspace()`, the Databricks SDK client of the MLflow destination's own credentials (the DATABRICKS_MLFLOW_HOST and DATABRICKS_MLFLOW_TOKEN pair, or the destination's profile), the workspace the copy reads from; `version_identity(client, model, version)`, the `id` and `metastore_id` a workspace client's `model_versions.get` answers, refused when either is empty; `same_identity(model, version, *, registry, workspace)`, that identity read through the registry's workspace and through the serving workspace (`serving_workspace_client`), refused when the two differ, saying the endpoints and the registry resolve the model's name in different metastores; `staged_model_version(config, endpoint, model, version, *, registry, workspace)`, the `ModelVersion` a staging deploy registered, read by `same_identity` before a Databricks deploy points the staging endpoint at it, and put on that deploy's result as its artefact; `serves_record(record, *, workspace, registry)`: the staging endpoint the record names exists, is not updating and serves the record's version of the record's model and nothing beside it, and `same_identity` answers the record's identity; `promote_to_endpoint(config, project_root, record, progress, *, client, workspace, registry)`: the record's commit held to the commit checked out; the production endpoint (`_production_endpoint`) refused while Databricks updates it, before anything is made; the record's commit held by `not_behind` to the commit tag (`COMMIT_TAG`) of each version the production endpoint serves (`_running_commits`, none when there is no endpoint, it serves nothing, or a version has no tag), before anything is made; `same_identity` held to the record's; MLflow's copy of the version (`_copy`, inside `mlflow_fluent_operation` with the destination's tracking and registry addresses set, since MLflow downloads the version through its process-global registry address); `same_identity` read again and held, a change failing with the copy made and the endpoint untouched; the copy's own `same_identity`, refused, the endpoint untouched, when the two workspaces resolve it differently; the two tags; and `_mlflow._create_or_update_serving_endpoint` with this run's serving settings; its result names the copy's version and `id`. A copy is never looked for or reused: every run makes one. |
| `src/haute/deploy/_databricks_serving.py` | The Databricks serving endpoint as deploy, `haute smoke` and `haute impact` reach it: the serving pair (`RATING_HOST_ENV` and `RATING_TOKEN_ENV`, read by `serving_credentials`, every missing one named) and the PAT client built from it alone (`serving_workspace_client`, through `pat_workspace_client`, whose empty profile name stops the SDK reading an ambient profile variable or config file); `wait_for_endpoint`, which polls until the endpoint is ready, not updating and serving the version asked for, and fails a failed or cancelled update with each served entity's state message and the tails of its build and server logs, or a wait past `SERVING_READY_TIMEOUT_SECONDS` with the last state; `workspace_user`, the check `haute ci secrets` makes of a host and token; and `refusal_reason`, a refused request's message with the decision of Databricks' resource gatekeeper when the response carries one (a deactivated workspace says only "please try again later"; the gatekeeper's error info, a deny reason of INACTIVE, is the real one), which deploy's refused endpoint changes and `haute smoke`'s failed endpoint check report. |
| `src/haute/deploy/_served_haute.py` | The haute a served Databricks model installs (`served_haute`): a release pinned as `haute==<version>`; any other non-editable install repacked from its installed files into a wheel (`repack_installed_wheel`: the files the RECORD lists under the install root, read from the RECORD itself so a missing one is refused, without the installer's records, scripts or compiled files, a new RECORD last, fixed timestamps, the wheel named after the install's `.dist-info` folder) that the model carries as a code path and requires as `code/<wheel>`; an editable install refused. `packaged_haute_wheel` is the same repack for a container image: a wheel of any install the index does not hold (from a Git repository, an archive or a local wheel), and none for a release, which the image installs from the index by its version, or for an editable checkout, whose installed files only point at its working tree. The install's kind is `haute._install_source.install_source`'s. |
| `src/haute/_install_source.py` | `install_source`: where an installed distribution came from, read from its PEP 610 `direct_url.json` ("wheel" for an index install, "editable" with its path, "direct_url" with its URL or path). The served haute's choice between a pin and a wheel reads it, as the price-contour guard does ([optimiser](../optimiser/low-level.md)). |
| `src/haute/deploy/_model_code.py` | MLflow models-from-code entry point: `HauteModel` (`mlflow.pyfunc.PythonModel` subclass) wrapping `score_graph` under the manifest's `RequestRows`. `predict` takes the request's quotes as MLflow passed them from `inputs` (`list[dict[str, Any]]`, its type hint, which MLflow records as the signature and holds a request to: a list of objects, their values untyped) and hands them to the request input as a `QuoteRequest`, as a container's `/quote` does; it answers with the container's response rows as JSON values (`_response_json.response_values`). No pandas frame is built either way. |
| `src/haute/deploy/_azure_container_apps.py` | A pricing API on Azure Container Apps (`TARGET`). `container_app_name(config, *, suffix=None)`: `[deploy.azure-container-apps] container_app_name` followed by the deploy's endpoint suffix (or *suffix*), an empty resource group or app name in that table refused naming the key and a name `_APP_NAME` does not match (a lower-case letter, then at most 31 of lower-case letters, digits and single hyphens, ending in a letter or a digit) refused naming what it was made of. `open_app(config, app)`: the `AzureContainerApps` host of that app in the resource group, signed in by `azure_sign_in(reaching=...)`; a missing `azure` package is refused naming `uv add 'haute[azure]'`. `checked_app(host, app)`: the app's `AppState`, refused for several active revisions, more or fewer than one container, or no address outside its environment. `_record_fits(state, app, length)`: refused for an app with no room for `RECORD_TAGS` under `TAG_LIMIT` or an image reference longer than `TAG_VALUE_LIMIT`. `_can_pull(state, app, registry, config)`: refused for an app whose `AppState` names no settings for *registry* (`_registry`, the host of an image reference), read by a deploy before it builds and by a promotion before it updates, never by `checked_app`, which the smoke test and the impact analysis also call. `update_app(host, app, image, *, release, commit, say, get, clock)`: the image named by digest (`DIGEST_REFERENCE`) set on a revision suffixed `revision_suffix`, `wait_serving` within `ROLLOUT_TIMEOUT_SECONDS`, then `_healthy` (the revision's own address asked for `/health` every `POLL_SECONDS` until 200 with `status` `ok`, at most `HEALTH_TIMEOUT_SECONDS`, no request starting once it is spent); a failure runs `roll_back` within `RECOVERY_TIMEOUT_SECONDS` and raises with what was done; an app whose latest revision is active, provisioned and on that image is waited on and checked without a change; either way the release (`Recorded(image, release, commit)`) is then recorded on the app (`_record`: only while the revision checked is still the app's latest, a refusal of Azure's raised saying the app runs the image unrecorded); answers `Updated(address, revision)`: `https://<the app's address>` and the revision that serves the image. `app_address(config, *, staging)`: the staging app's (the `[ci.staging] endpoint_suffix` after the name) or the production app's address, read through `open_app` and `checked_app`. `deploy_to_container_app(resolved, progress, *, keep_build, host, get, clock)`: the commit checked out (`commit_or_refuse`, refused when git names none), `checked_app` and `_record_fits` before anything is built, `build_and_push_image`, `_docker_repo_digest` of the pushed tag, `update_app` recording the image's version and that commit, and a `DeployResult` whose endpoint URL is the address and whose `artefact` is the `AppImage` it put into service (`update_app` answers `Updated(address, revision)`, the revision it checked beside the address). `promote_to_container_app(config, project_root, record, progress, *, host, get, clock)`: production released to the record's image with nothing built, whatever staging runs now: the record's commit held to the commit checked out, the production app checked first (`checked_app`, `_record_fits`, `_can_pull` for the registry of the record's image) and the record's commit held by `not_behind` to the commit of the release recorded on it (`AppState.recorded`, none when it has no whole record), once `_record_describes` has refused an app serving (its ready, active revision's image) an image other than the record's that its record does not name, or, with none, any image outside `PLACEHOLDER_REPOSITORIES` (Microsoft's sample images, one of which the Azure page's setup puts on a new app, `PLACEHOLDER_IMAGE`), then `update_app` to that image recording its version and the record's commit; refused when `[ci.staging] endpoint_suffix` is empty, since staging and production are then one app (`_staging_app`); its result names the image and the revision that serves it. `runs_record(record, *, host)`, refused unless the record's app's latest revision is the record's, active, provisioned and on the record's image; `revision_address(record, *, host)`, `https://` and the recorded revision's own `fqdn`, read from that revision (`haute._workbench_rollout`'s revision resource), refused when it has none, and never the app's address or a label's. `_record_fits` counts `RECORD_TAGS` alone: the checks write no tag. Every host and sign-in failure (`WorkbenchError`) leaves as a `DeployError` (`_deploy_errors`). |
| `src/haute/deploy/_container.py` | Container build/push orchestration, the bundle a deploy and a workbench release share (`write_bundle`, into an empty directory only: the manifest with its artifacts at `artifacts/<file>` (`artifact_file_name`) and the caller's extras, the artifacts, each copied by `copy_verified` under the digest resolution recorded, and the utility package), build-directory preparation (`prepare_build_directory`, the bundle with the container's dependencies, its runtime locked (`requirements.lock`, `haute.lock`, `dependency_lock.json`) for the image's Python (`container_python_version`) and platform, bounded by haute's ranges (`haute_constraints`), with the reviewed `HAUTE_SCORING_OMISSIONS`, and a Dockerfile copying any extra files the caller writes beside `app.py`, a workbench release's, and locking any extra distributions it needs, pinned to the versions installed, the underwriter app's quote store's, and, with `sqlserver_odbc`, the system libraries the ODBC Driver 18 inside mssql-python's wheels loads first, from the base image's own distribution, `SQLSERVER_ODBC_STEPS`), generated FastAPI `/health` and `/quote` runtime, stable JSON/NDJSON response handling, Dockerfile generation (the locks installed with `--require-hashes`, then the runtime check), Docker subprocess calls (`docker build --platform linux/amd64`), and the platform service-update stub.; `runtime_versions`, the installed versions of the runtime a served pipeline prices on (the scoring runtime, the graph's and the artifacts' own, but `haute`), sorted, which the underwriter app's release id reads for any build, an image or not. |
| `scripts/container_smoke.py` | Standalone CLI script to verify the container deployment pipeline for an example (copy bundle, resolve deploy config, prepare build directory, and optionally execute a live uvicorn process smoke check). |
| `scripts/pyfunc_smoke.py` | Standalone script the weekly container-smoke lane runs on Linux x86_64: builds the minimal live quote example's Databricks model as a deploy logs it (its environment locked by `served_lock`, haute shipped as the given wheel), installs its `requirements.txt` with pip into a fresh virtual environment on the locked Python, runs `pip check`, compares the installed versions with the lock and scores the golden request through the loaded model. |
| `src/haute/deploy/_impact.py` | Impact analysis: an impact dataset's rows as the JSON values the requests carry (`dataset_records`, written by `response_json`, so a date or a time is its ISO text, a NaN or infinity refused naming its column), batched endpoint scoring (Databricks SDK or HTTP `/quote`), quote-envelope normalisation, a response's one-row tables flattened into `<table>.<column>` columns so they are compared (`_flatten_structs`, the schema inferred from every answer so a field first answered late is never dropped), an output left empty refused by name, percent-change statistics, categorical segment breakdown, terminal/Markdown report formatting. |
| `src/haute/_json_values.py` | JSON values checked against a Workbench column's dtype, which the Workbench Input's reader, the quote store's rows and an Export read a value by: `json_value(value, dtype)` returns the value as the dtype holds it or raises `JsonValueError`. The dtype is one of `COLUMN_DTYPES` (Int64, Float64, String, Boolean and Date), the only types a Workbench column has. Any other dtype is a programming error and raises TypeError whatever the value, never a `JsonValueError`, which a caller would report as a fault in the user's value. An integer is one within Int64's range and never a boolean. A float is finite, and an integer is taken only when Float64 holds it exactly. A date is ISO day text, a `date`, or a midnight `datetime` without a zone, as a pandas timestamp gives one. |
| `src/haute/deploy/_lock.py` | The one module that runs uv to resolve: `run_uv`, a uv command's exit code and stderr, for `haute ci lock`'s lock and export of a project's own lock (`haute._package_lock`); and the one resolver of every deployment's dependency lock: `lock_requirements` runs `uv pip compile` (`uv_command`, refused when `uv` is not on PATH) for a target's Python and `TARGET_PLATFORM` (`x86_64-manylinux_2_28`; `DOCKER_PLATFORM` is the image's `linux/amd64`) with `--only-binary :all:` and `--generate-hashes`, optionally `--no-deps` and constraints, a failure a `DeployError` naming the target; `DependencyLock` holds the requirements (index options turned into credential-free provenance comments), `pins` and `provenance()`. |
| `src/haute/deploy/_runtime_check.py` | The check a scoring image runs on its installed runtime (`python -m haute.deploy._runtime_check dependency_lock.json`): `runtime_problems` names every locked distribution missing or at another version, every installed one the lock, haute and the base image's tooling (`BASE_IMAGE_TOOLING`) do not account for, every requirement of a locked distribution (markers evaluated, the extras the roots select, `selected_extras`, and those a requirement names, such as `child[crypto]`, followed through the closure by `_active_extras`) not installed or not admitted, and each of haute's own not installed unless the record names it among haute's omissions. |
| `src/haute/deploy/_response_json.py` | A deployed response's rows as JSON, one encoding for both response modes: `response_json` (compact UTF-8; a date-time, time or duration reaches it from `render_output_document` already as its exact text, to the nanosecond, and a date, or a caller's own date, date-time or time, as its ISO 8601 text through `served_temporal`; a decimal as its exact digits in a string, a NaN or infinity refused); `refuse_non_finite(frame, first_quote=)` (a flat float column checked by Polars, a struct or list holding floats walked; the first non-finite value raised as `NonFiniteOutputError` naming its column path, its quote — `first_quote` plus the row when each row answers a quote, `0` when `first_quote=None`, every row answering the one quote sent — and the value, and logged under that error code); `response_rows` (that check, then `render_output_document`) and `ndjson_rows` (`response_rows`, one line each). The generated app's JSON envelope and its NDJSON spools render every row through `response_rows`/`ndjson_rows`, never `render_output_document` itself, and the Databricks model's `predict` runs `refuse_non_finite` on its answer. |
| `src/haute/deploy/_memory_answers.py` | `memory_answer(payload, profile=)`: a memory-limit payload with `message`, the limit that refused or stopped the request and the setting that changes it (`memory_limit_setting`, `process_rss_limit_setting`), by its `reason`: other requests holding the in-flight memory, a budget larger than the server can give, the process cap, a host without native caps, no free memory, else a run that needed more than its budget; logged with the same words. Every 507 the generated app sends is built by it. |
| `src/haute/deploy/_request_limits.py` | Deployed-container request-body size limiting: environment resolution, `Content-Length` and streamed-byte enforcement before JSON materialisation, and structured limit/header/parse errors. |

## Key types and data structures

- **`DeployConfig`** (`src/haute/deploy/_config.py`) — dataclass holding all user-provided settings:
  `pipeline_file`, `model_name`, `project_dir`, `target` (default `"databricks"`),
  `endpoint_name`/`endpoint_suffix`, `output_fields`, `test_quotes_dir`, and one nested
  config per target family (`databricks`, `container`, `azure_container_apps`,
  `aws_ecs`, `gcp_run`) plus `safety` and `ci`. `__post_init__` re-validates base-image
  pinning whenever `target` is one of the container-based targets. `effective_endpoint_name`
  is a computed property: `None` when no endpoint name or suffix was set (meaning "create
  no serving endpoint"), otherwise `(endpoint_name or model_name) + endpoint_suffix`.
  Constructed via `from_settings(settings)` (the settings parse's `ProjectSettings`,
  which has checked every table and key, each value typed by key; `from_project(folder)`
  reads them first; applies `.env` and the `HAUTE_*` env-var overrides of `_ENV_OVERRIDES`, a boolean
  one read by `_env_bool` from `true`/`false`, `1`/`0` or `yes`/`no` in any case and any
  other value a `ValueError` naming the variable), `from_cli_args()` (no-TOML path,
  requires `pipeline_file` + `model_name`), or `override()` (returns a deep copy with
  non-`None` CLI kwargs applied — highest-priority layer; a key that is not a field raises
  `TypeError` naming it). Resolution never writes to it: the caller's config is the same
  after `resolve_config` as before.
- **`ResolvedDeploy`** (`src/haute/deploy/_config.py`) — the target-agnostic handoff object, created only
  by `resolve_config()`: `config`, `pipeline_file` (the pipeline as resolved: canonical,
  inside the project), `project_root` (the resolved project root), `full_graph`, `pruned_graph`, `input_node_ids`,
  `output_node_id`, `artifacts` (`dict[str, Path]`), `input_schema`/`output_schema`
  (`dict[str, str]` of column name → Polars dtype string), `execution_policy` (the
  bundle-time batch strategy record from `deploy/_schema.py::infer_deploy_execution_policy`),
  `removed_node_ids`, `snapshot_provenance` (`dict[str, dict[str, Any]]`), `model_sources`
  (`dict[str, dict[str, Any]]`: each registered model-score node's `registered_model`,
  `alias`, resolved `version` and `run_id`), `project_modules` (`ProjectModules`: the
  `utility` package directory or `utility.py` file to bundle, or `None`, and one message
  per project-local import the bundle does not carry), `artifact_digests` (artefact name →
  the content digest recorded when it was collected), `request_rows` (`RequestRows`) and
  `workbench_form` (the `FormDocument` the Workbench nodes took their tables from, read
  once by resolution; `None` without a Workbench node). It owns
  an `_resources: ExitStack` released by idempotent `close()` (also implementing
  `__enter__`/`__exit__`), which `deploy()`/`deploy_resolved()` invoke in a
  `finally` to drop snapshot leases.
- **`RequestRows`** (`_request_rows.py`, frozen dataclass) — how the deployment answers a
  request of several quotes: `multi_quote` (`"in_request_order"`, one frame;
  `"quote_by_quote"`; or `"one_quote_per_request"` for a Workbench Input, whose reader
  refuses a batch), `refusals` (`RowRefusal`s, each a reason the batch cannot be one
  frame: `node_id`, `node_label`, `operation` as written, such as `filter`,
  `join (how='inner')` or `with_columns: sum`, and `effect`: `drops`, `repeats`,
  `reorders`, `replaces`, `mixes` or `unproven`), and `checked_lookups` (each
  `LookupCheck` the build ran: the join's node, the checked side's node and port, and its
  keys, empty for a cross join's one-row check). `multi_quote` is `"quote_by_quote"`
  exactly when `refusals` is non-empty. The manifest
  holds it under `request_rows` (`to_manifest`); the served runtimes read it back with
  `from_manifest`, which requires every key.
- **`_FrameFacts`** (`_request_rows.py`, frozen dataclass) — what the proof knows about one
  edge's frame: `rows` (`request`: one row per quote, in request order, each from its own
  quote; `one`: exactly one row; `other`), `from_request`, `carried` (built only from
  bundled artefacts, Constants and the preamble, so the build can read it).
- **`DeployResult`** (`_mlflow.py`) — returned by every backend: `model_name`,
  `model_version` (text: the registered version for Databricks, the image's tag, the commit
  it was built from, for a container), `model_uri`, `endpoint_url` (`None` if no endpoint
  configured/created), `build_dir` (the build's directory when `keep_build` kept it, else
  `None`).
- **`_TestQuoteCase`** (`_validators.py`, frozen dataclass) — `input` (dict),
  `expected` (dict or `None`), `tolerance_pct` (float fraction, e.g. `0.01` == 1%).
  Distinguishes plain quote rows from "golden" rows (any row containing `expected` or
  `tolerance_pct` keys).
- **`DeployScorePlan`** (`_scorer.py`, slotted dataclass) — lazy scoring result plus
  resources that must outlive collection: `lazy_frame`, `execution_context`,
  `temporary_paths` (registered-model temp files), `retained_lazy_frames` (kept alive
  when `output_fields` narrows the final select), `_cleaned_up` guard. `cleanup()` is
  idempotent and always releases execution admission.
- **`BatchScoreRequest`** (`_batch_scoring.py`, frozen dataclass) — the only evidence that
  crosses the spawn boundary: `graph`, `input_node_ids`, `output_node_id`,
  `artifact_paths`, `output_fields`, `input_path` (parent-written JSON rows),
  `result_path` (child-written parquet), and `request_rows`, the deployment's
  `RequestRows` (`None` for the schema dry run). The child hands the rows to the request
  input as a `QuoteRequest`, which types them.
  The child derives its operation label from the budget, so the request carries no
  `operation` field.
- **`BatchScoreOutcome`** (`_batch_scoring.py`, frozen dataclass) — the child's picklable
  return: `row_count`, `execution_metrics` (the child context's payload), and on failure
  `failure_kind` (`contract` | `bounded` | `memory` | `cancelled` | `error`), `detail`,
  `payload`.
- **`BatchScorePlan`** (`_batch_scoring.py`, slotted dataclass) — parent-owned resources
  for one supervised worker: `request`, `budget` (`IsolatedExecutionBudget`),
  `execution_context` (the admitted `DEPLOY_BATCH` parent context), `worker_config`,
  `temp_dir`. `cleanup(primary_error=...)` removes the temp directory and
  releases the parent admission exactly once (idempotent).
- **`BatchScoreResult`** / **`BatchScoreError`** (`_batch_scoring.py`) — the accepted
  result (`result_path`, `row_count`, `execution_metrics`) and the typed parent-side
  failure carrying `kind`, `detail`, `payload`.
- **`BatchScoreCleanupError`** (`_batch_scoring.py`) — raised when the batch temp
  directory (request rows plus scored parquet) could not be removed and no primary error
  is in flight; a data-retention defect is never swallowed.
- **Deploy execution policy** (`deploy/_schema.py::infer_deploy_execution_policy`) — the
  bundle-time record on `ResolvedDeploy.execution_policy`, in the manifest, and on
  `/health`: `schema_version`, `profile` (`"deploy_batch"`), `runtime`
  (`hard_capped_worker` | `in_process`), `status`, `strategy`, `reason_code`,
  `blocking_node_id`, `blocking_operator`, `remediation`.
- **`ContainerBuildResult`** (`_container.py`) — intermediate result of
  `build_and_push_image`: `image_tag`, `model_name`, `model_version` (the image's tag) and
  `build_dir` (the build's directory when it was kept, else `None`).
- **Impact dataclasses** (`src/haute/deploy/_impact.py`) — `ColumnStats` (per-output-column change
  statistics: the rows compared and changed, `n_from_zero` (the quotes production priced at zero
  and staging did not, counted among the changed and left out of the percent figures),
  mean/median/p5/p25/p75/p95 percent change, staging/prod means, total premium change, `None`
  when production's total is zero and staging's is not), `SegmentRow` (per-categorical-value
  breakdown, its mean change over the segment's quotes production priced above zero, `None`
  when it has none), `ImpactReport`
  (top-level result: `total_rows`, `sampled_rows`, `column_stats`, `segments`, and
  `first_deploy`, why production was not compared, `None` for a comparison);
  `ImpactEndpointError` (an endpoint that did not answer: `url`, `status`) and
  `ImpactAlignmentError` (a count other than one prediction per quote).
- **Deploy manifest** (`_utils.py::build_manifest`) — the canonical JSON schema shared by
  every target and the generated runtime code (`_container.py`'s `app.py` template,
  `_model_code.py`'s `HauteModel.load_context`): `haute_version`, `polars_version`
  (the editor's installed Polars), `pipeline_name`,
  `pipeline_file`, `target`, `created_at`, `created_by`, `input_node_ids`,
  `output_node_id`, `output_fields`, `input_schema`, `output_schema`, `execution_policy`,
  `artifacts` (name → posix path), `snapshot_provenance` (node id → `provider` plus
  the snapshot generation's metadata record: identity digest and identity, schema
  version, generation id, source signature, data checksum, size, row and column
  counts, columns, creation time, profile, build class), `model_sources` (node id →
  the registered model, alias, concrete version and run ID the bundle packaged),
  `pruned_graph` (`shipped_graph`: the full `model_dump()` with every Workbench Input's
  `sample` left out, inside submodels too), `nodes_deployed`,
  `nodes_skipped`, `nodes_skipped_names`, `request_rows` (`RequestRows.to_manifest()`) and
  `artifact_digests` (artefact name → content digest).

## Control flow

**Resolution (`src/haute/deploy/_config.py::resolve_config`)**
1. Re-validate base-image pinning (config may have been mutated after `__post_init__` via
   `.override()` or env overrides).
2. Load `.env` (idempotent), then `_validate_python_versions`: the interpreter running the
   deploy must be `.python-version`'s pin (or satisfy `requires-python` when there is no
   pin); the official `python:` base image of a container target, and of a workbench
   release, whose image is a container's whatever `[deploy] target` says (`runtime_target`),
   must run the pinned Python
   when there is a pin, and a release `requires-python` admits in every case (all of a
   minor-only tag's releases, since it floats) (`haute._project_python`), so local, CI and
   the deployed model run one Python. An unreadable `.python-version` or `requires-python`,
   or a pin `requires-python` excludes, raises `ProjectPythonError` before anything else.
   An image whose tag names no Python version is the project's to keep in step.
   The canonical pipeline path is resolution's own (`ResolvedDeploy.pipeline_file`); the
   caller's `DeployConfig` keeps the path it gave.
3. `parse_pipeline_file(pipeline_file, flatten=True)` → `full_graph`, the graph that
   runs: each submodel occurrence expanded into its own nodes, with runtime ids
   `submodel_runtime/<occurrence>/<node>`, as `haute run` and the editor execute it, so a
   response, a request input or an artefact inside a submodel is found, bundled and scored
   like any other node; error if empty; `validate_singleton_groups(full_graph)` refuses a
   second request input or response node, as save does. Then, with a Workbench node in it
   (`haute._workbench_nodes.form_owner`), the form is read once (`read_project_form`, or the
   caller's `form`, the one `haute app build` read for the release it ships) and every
   Workbench node given its tables (`with_tables` of `workbench_tables(form.spec)`), a
   disabled workbench, a folder that does not exist or a file that cannot be read raising
   as the reader words it; a connection to a table the given tables do not have
   (`connection_errors`) raises `DeployError` naming each, before the graph is pruned or run.
   The form read is kept on `ResolvedDeploy` as its `workbench_form`.
4. `find_output_node(full_graph)` — exactly one response node (`nodeType` `"output"` or
   `"workbenchOutput"`, `RESPONSE_NODE_TYPES`) or node with `config.output=True`, else
   `ValueError`.
5. `prune_for_deploy(full_graph, output_node_id)` → `pruned_graph`, kept ids, removed ids.
   Internally `_live_ancestry()` walks backward from the output node; at each
   `liveSwitch` it reaches it follows only the edges of the live input
   (`_live_input_edges`) — selection is **per edge**, matching `input_scenario_map`'s
   `"live"`-valued key against each edge's input name
   (`haute._graph_utils.edge_input_name`), never per source node, so two frames from
   one apiInput mapped `quotes=live, drivers=batch` keep exactly the `quotes` edge. A
   switch the output does not reach, or reaches only through another switch's non-live
   branch, is never inspected; one it reaches that maps no input to `live` raises a
   `ValueError` naming it, as does a live input matching no connected edge.
6. `find_deploy_input_nodes(pruned_graph)` — the request inputs, nodes whose type is in
   `REQUEST_INPUT_NODE_TYPES`. If none, `resolve_config` raises one `ValueError`,
   whatever sources the pruned graph holds (one Data Input, several, a Constant, none):
   "The pipeline has no Quote Input or Workbench Input leading to its response, so there
   is no request to price. Add a Quote Input (@pipeline.api_input(...)) or a Workbench
   Input (@pipeline.workbench_input(...)) and connect it through to the response." The
   sentence is `haute._node_specs.NO_REQUEST_INPUT`, which a file's own `Pipeline.score()`
   refuses the same pipeline in (pipeline-config). No other node takes a request: a Data
   Input the response reads is a table the deployment carries (step 7).
7. `collect_artifacts(pruned_graph, pipeline_dir, project_root=...)` →
   `artifacts` dict, an `ArtifactKeys` whose `add(node_id, key, path)` refuses, with a
   `DeployError` naming both nodes and files before anything is uploaded, a `<node>__<filename>`
   key equal to another artifact's or equal to it ignoring case: the scheme is not injective
   (node `a` with `b__c.pkl` and node `a__b` with `c.pkl` both give `a__b__c.pkl`), and keys
   differing only in case clobber each other on a case-insensitive file system. Adding the
   same file under the same key again is accepted. The pipeline and every local runtime input are already canonicalised
   and checked for project-root containment, each relative path by the one anchoring rule
   (`_path_resolution.resolve_node_input_path`). In the same pass, before anything is
   read, prepared or copied, a relative path that exists under both the project root and
   the pipeline folder is compared (`_path_resolution.node_input_path_copies` and
   `copies_differ`): the copies are one when they are the same file, or when they hold
   the same files at the same relative paths with the same bytes (a folder's files,
   followed through links, a link back to a folder above not entered again, or the files a
   glob matches, matched during the same walk with `**` for any number of folders; read in
   1 MiB chunks after the sizes, every time, with no cache). An entry a copy uses that leads
   outside the project root is never listed or opened: it raises the invalid-path
   `DeployError`. Copies that differ
   raise a `DeployError` naming the node, the field, both files relative to the project
   root and the one the editor reads, before `refuse_data_outside_pipeline_folder`;
   identical copies pass. Bundling repeats the
   containment check at the copy boundary. Explicit `modelScore.feature_contract_path` files are copied under the
   canonical `<node>__feature_contract.json` key and override an adjacent downloaded
   contract. MLflow artifact identifiers reject absolute and `..`-containing forms before
   download. Each model-score node's source is read through `parse_model_source`, the
   parser every other Model Scoring consumer uses: a node with no `source_type` is untouched
   and is not bundled (the preview passes it through too), a chosen source with an empty
   `run_id`/`registered_model` (`IncompleteModelSourceError`) is skipped with a warning, and
   any other invalid source raises its `ConfigError`. A file source (`source_type: "file"`) is copied from the
   project: its `model_path` resolves with scoring's rule (the project before the
   pipeline directory, unlike other local artefacts, so the bundle holds the file the
   preview scored) and must exist, and the model is bundled under
   `<node>__<configured file name>` (`artifact_basename`, splitting on either separator).
   Its contract, the explicit `feature_contract_path` (also project-first for every
   Model Scoring source) or else the first existing sibling (`model_contract_path`, which
   refuses a sibling that leaves the project through a symlink as a `DeployError`), is
   bundled under `<node>__feature_contract.json`; a file source never contacts MLflow. A run
   or registered source is answered by the model resolution
   (`haute._mlflow_model.resolve_model`, the answer the preview's loader scores), inside the
   `model_resolution_scope` `collect_artifacts` opens, so a run with no artifact path is
   resolved here, when the bundle is built, never when served. A reference that resolves to
   a pyfunc model folder is refused as a `DeployError` naming the node, the run and the
   folder: a bundle does not carry a pyfunc folder. Otherwise the model, and the contract the
   resolution found beside it when the node names no explicit contract, are fetched into the
   shared model disk cache under their identities (`fetch_resolved_files`), so an
   MLflow-sourced model is served bound to the contract the preview binds and each request is
   checked against it; a run that logged none bundles no contract, and its model is served
   against the features its file names, as the preview scores it. A node left unbundled is
   then refused by the deploy scorer's passthrough guard below. The bundler resolves each
   model-score node's `mlflow_destination` to one backend exactly once and passes that object
   to the resolution and the download, so the bundle is built from the destination the
   pipeline author browsed and a settings save mid-bundle cannot split lookup and download
   across backends; the download lands in the shared model disk cache under that backend's
   digest partition, and an unconfigured explicit destination fails with `MlflowConfigError`
   rather than resolving another backend.
   The downloaded model is bundled under `<node>__<its file name>`, and the node's config as
   it is served, `artifact_path` naming that file, is handed back through `served_configs`;
   `resolve_config` builds the shipped graph from it with `GraphNode.with_config`
   (`with_served_configs`), so the parsed graph, whose nodes the pruned graph shares, keeps
   the configs the pipeline file gave.
   Each registered model-score node's resolution is recorded in `model_sources`, written to
   the manifest, and printed by both deploy targets as `Model <node>: <model> @<alias> ->
   version <n> (run <id>)` (`model_source_line`), so the deployed version behind an alias is
   known after the alias moves.
   Before collection, `refuse_data_outside_pipeline_folder` resolves the path of every
   retained file or lakehouse Data Input (`_resolve_path`, as
   bundling resolves it) and raises a `DeployError` naming the node, the configured path and
   the pipeline folder (`pipeline_file.parent`, shown relative to the project root)
   for one outside that folder, with the remedy `<folder>/files/data`. It judges the file
   the anchoring rule names, the one the preview read: a project-root file is refused even
   when an identical copy lies at the same relative path in the pipeline folder, and the
   refusal then names that copy and says to point the path at it. The path counts as
   outside when, followed through links, it or any file it names (`named_source_files`,
   resolved) lies outside the resolved folder. Then
   `prepare_deploy_snapshots` runs `prepare_snapshots_before_reading`
   (`deploy_input_snapshots`, a `LAZY_SINK` admission of its own) over those inputs'
   snapshot configurations: each path as
   deploy resolved it, inside the runtime project-root scope. A missing snapshot is built
   and a stale one refreshed in a hard-capped worker; database and Databricks inputs are
   not prepared, and a failure raises its `InputPreparationError`. A shipped input's record
   whose `warning_code` is
   `cap_unavailable_stale_reused` (a changed file this host cannot rebuild inside a cap) or
   `source_unavailable` (the file is gone) raises a `DeployError` naming the node and its
   configured path, since its snapshot predates the file. A lakehouse snapshot's freshness
   is `unknown`, which preparation reuses, so it ships as last imported. `shipped_snapshot_config` names what each Data Input
   ships: `None` for a direct Parquet source of one file (`data_input_is_direct`), which
   bundles its validated source file; for a direct path naming several files (a folder or a
   glob pattern, `named_source_files`) the configuration with mode `"read"`, whose snapshot
   reads every file with a folder's partition columns; otherwise the configuration itself.
   A Data Input whose configuration `validate_data_input_config` refuses raises a
   `DeployError` naming the node and the refusal. Every snapshot it names acquires a
   `SourceCacheStore.lease()` (a snapshot that is missing or does not verify a `DeployError`
   asking for a ready one; any other lease failure keeps its own type) that
   is retained by `ResolvedDeploy` until dispatch completes, and records provider,
   identity, generation, signature, checksum, row/column counts, and creation time as
   manifest provenance. Then, before anything below reads an artefact, `record_digests`
   records each collected artefact's content digest (`HASH_ALGO` over its bytes).
8. `infer_input_schema()` (an `.xml` sample is refused first, as a `ValueError` saying it
   cannot be deployed yet and to choose a JSON sample, since `read_source` has no XML;
   otherwise call `collect_schema()` on the Quote Input's sample, read
   through `read_source` once `check_quote_input_path` has passed its path; the
   plain-JSON reader may parse eagerly). A Workbench Input has no source: its schema is `quote_schema` of its
   tables (`haute._workbench_tables`), and `_read_sample_row` gives `null_quote` of them,
   one quote with nothing filled in, one row of nulls per table
   ([workbench](../workbench/low-level.md)).
   Then `infer_deploy_execution_policy()` plans the served `DEPLOY_BATCH` strategy once,
   over the same one-row sample (`_read_sample_row`) and the same bundled-contract graph
   preparation `_scorer._score_graph_lazy` performs, under a short-lived
   `deploy_bundle_policy` admission released in `finally`. The record is target-aware:
   `resolve_config` passes `batch_runtime="hard_capped_worker"` for a target in
   `_CONTAINER_BASED_TARGETS` and `"in_process"` otherwise (Databricks pyfunc, which
   scores multi-row inputs in the serving process via
   `_model_code.py::HauteModel.predict`), and the value is recorded as the policy's
   `runtime`. Bundle time has no native cap, so a `GroupByExecutionUnsupportedError` with
   `reason_code == "materialisation_estimate_unavailable"` is translated — for
   `hard_capped_worker` only — into the policy that worker will actually apply
   (`status="warned"`, `strategy="full-width-conservative"`, the runtime
   `reason_code="materialisation_estimate_unavailable_conservative"`, a remediation naming
   the hard-capped envelope); for `in_process` it raises `DeployError`, because that
   runtime has no cap and would reject the same group-by on every request. Every other
   planning rejection raises `DeployError` naming the
   blocking node and operator for both runtimes. The record is logged once
   (`deploy_execution_policy`, warning when warned).
   Then the output schema. A Workbench Output's is its tables' (`workbench_output_schema`:
   `quote_schema` of `workbench_output_tables` of the node's config, the tables its
   response is framed by), so nothing is priced to learn it, and the dry run below is a
   check alone, run unless `resolve_config(..., dry_run=False)` (`haute app serve` and the
   Preview's test quotes); any other output's schema is the dry run's, which runs whatever
   `dry_run` says, since nothing else gives it.
   Only then `infer_output_schema()` (dry-run score up to one sample row through the
   pruned graph using the just-collected artefact paths, cached under the resolved project
   root by graph+artefact-identity fingerprint, one entry each).
   The dry-run scores uncapped under `DEPLOY_LIVE`, so a group-by whose materialisation
   estimate is unavailable is rejected there even though the served batch would run it
   conservatively. That one rejection
   (`GroupByExecutionUnsupportedError(reason_code="materialisation_estimate_unavailable")`)
   falls back to `_capped_worker_output_schema`: the same one-row dry-run re-run inside
   the *served* batch worker — `prepare_batch_scoring(...,
   operation="deploy_bundle_schema")` +
   `run_isolated_worker(score_batch_worker, ...)` +
   `accept_batch_outcome`, then `pl.read_parquet_schema()` over the parquet the worker
   wrote, with `plan.cleanup(primary_error=...)` on every path. The sample's rows reach the
   worker as JSON, where a date or date-time is written as its ISO
   string: the sample is read through `request_records`, so a frame's date-time is its exact
   text, to the nanosecond, and `prepare_batch_scoring` serialises a `date` (or a caller's
   `datetime`) so. The worker hands them to the request input as a `QuoteRequest`, exactly
   as a served batch's, typed by the input itself. The group-by therefore
   runs once under its full hard-capped envelope, exactly the policy the manifest records,
   and the schema is read from what the worker actually produced. The one-row sample
   bounds only the request-derived side of the graph — a group-by over a bundled static
   source still materialises that source in full — so the admission gate is never simply
   relaxed here; the cap is what keeps the bundle build bounded. A `BatchScoreError` from
   the child (the group-by exceeded the cap, say) or any `IsolatedWorker*Error`
   (including `WorkerMemoryLimitUnsupportedError` on a host that cannot install a
   cap) raises `DeployError` naming the node and operator from the original rejection: the
   bundle could not prove the served batch path can produce the schema, and the deployed
   endpoint would fail the same way on every batch request. Every other rejection
   propagates.
   This ordering is deliberate: policy inference needs only the sample, and an
   `in_process` target must refuse an unprovable group-by before any capped dry-run is
   attempted.
   Validate `output_fields` as a non-empty, duplicate-free list of non-empty strings
   present in that full schema, then retain the projected schema in configured order.
9. `prove_request_rows(pruned_graph, input_node_ids, output_node_id, artifact_paths)`
   (`_request_rows.py`). A Workbench Input gives `one_quote_per_request` and nothing else
   runs. Otherwise the walk visits the request input's descendants in topological order,
   computing each output edge's `_FrameFacts` from the node's type (its rule in
   `src/haute/deploy/_request_rows.py::_REQUEST_ROWS`) and its inputs' facts,
   and collects every refusal rather than stopping at the first:
   - The request input: a Quote Input's port for its root table (`$[:]`) carries a
     `request` frame and each other emitting table's port a frame from the request with
     any rows (facts are kept per port); a Quote Input with no tables carries one
     `request` frame.
   - Facts of a node no request frame reaches are `carried` unless it is an MLflow-sourced
     Optimiser Apply (read when served); a Constant is `one`, `carried`.
   - Passthrough by type: Data Output, Live Switch (pruned to its live input), Modelling,
     Optimiser (its `data_input`, else its first input), Banding (`with_columns` only), and
     a code-less External File or Explore. Rating Step keeps its input's rows (each lookup
     deduplicated and joined `maintain_order="left"`), then its code box. Model Score keeps
     the rows it scores, then its code box over the scored frame as `df` and its other
     inputs by name. A ratebook Optimiser Apply whose artefact is bundled (its `mode` read
     from the bundled file, whatever the source it was bundled from) keeps its
     `ratebook_input`'s rows; an online one is refused (`mixes`: it answers in quote-id
     order through `key_prefix_python_scan`), and one still naming an MLflow source (never
     a shipped graph's, whose MLflow sources are served from their bundled files) is refused
     (`unproven`). Scenario Expander (`repeats`) and any
     other type are refused; the deployed graph holds no submodel placeholder, since
     resolution expands every occurrence.
   - A code box binds its inputs as the executor does (`code_input_bindings`, shared with
     the RAM estimate) and is parsed by `_parse_program(cardinality_only=True)`; a parse
     failure is refused as `unproven` with the parser's reason. Its operations are walked
     in step with the AST calls they came from. From a `request` root, `select`,
     `select_seq`, `with_columns` and `fill_null` keep the rows when
     every argument is row-local by `classify_row_local_expression` (a `fill_null`
     `strategy` other than `zero` or `one` is not), and a `select` or `select_seq` only
     when it also reads a column, by the chunk classifier's rule
     (`column_free_select_argument`): one that does not, `quotes.select(pl.lit(100))` say,
     is one row however many quotes, and `drops`; `rename`, `drop` and `cast` keep them;
     `filter`, `drop_nulls`, `head`, `tail`, `limit`, `slice`, `top_k`, `bottom_k` and
     `unique` drop, `sort` and `reverse` reorder, `explode` and `unpivot` repeat, and
     `group_by`, `shift`, `with_row_index`, `interpolate` and `join_asof` mix; an
     expression the classifier rejects mixes when the registry knows its operation reads
     other rows, and is `unproven` otherwise (a helper's call, a `**` unpacking). A join keeps
     the rows under the join rule below; a frame that is not `request` stays as it is.
   - The join rule, for an Edge Join (base is the left side; with the request on the join
     side only a right join ordered `right` or `right_left` is driven by it) and a code
     box's join alike: the request side must drive it; `how` must be `left` or `cross`
     (`inner`, `semi` and `anti` drop, `full` repeats, `right` replaces), and
     `maintain_order` `left` or `left_right` (else `reorders`). An other side from the
     request `mixes`, whatever the join declares: two parts of the request can pair one
     quote with another's row with both sides' keys unique, so neither a `group_by` on the
     keys nor `validate` proves the join. A left join's other side passes when it is `one`,
     or `carried` and the join declares no `1:m` or `m:m`; otherwise it `repeats`. Every `left`,
     `inner` or `full` join the request drives against a `carried` side that declares no
     `1:m` or `m:m` adds a keyed `LookupCheck`, whether or not the join keeps the rows. A
     cross join's other side passes when it is `one`, or `carried` with a one-row
     `LookupCheck`.
   - The response: the `output_mapping` port that emits at the top level (array prefix
     `()`, `_output_assembler._array_prefix`) must carry a `request` frame; a mapping with
     no top-level port is refused (`replaces`). Every port emitting at a nested level
     whose frame is from the request is refused (`unproven`, "response nests '<port>'
     under each quote"): the assembler nests by key values, so in one frame two quotes
     sharing a key, or a node rewriting one, would give a quote another's rows, while
     quote by quote each quote's nested rows are its own; a nested port fed only by
     `carried` frames passes. A Workbench Output answers one quote per request and is
     refused (`unproven`) behind a Quote Input.
   Then `check_lookups` runs every `LookupCheck`, each under its own
   `deploy_lookup_check` admission: the checked side is built by `score_graph_lazy(..., output_node_id=<its
   node>, request_rows=None)` over the bundled artefact paths with an empty request
   frame, its port selected, and `streaming_collect` reads
   `select(keys).filter(no key null).group_by(keys).agg(pl.len()).filter(len > 1).head(1)`
   (a cross join's side: `select(pl.len())`). Every repeated key is collected into one
   `DeployError` naming the checked node, the join node and the key. A cross join's side
   holding other than one row adds a refusal (`repeats`, or `drops` for none), and so does
   a side whose build raises `BoundedMemoryUnsupportedError` (`unproven`, too large to
   check). The proof and the checks finish as `RequestRows`, whose `checked_lookups` are
   the checks that passed.
10. `resolve_project_modules(pruned_graph.preamble, pipeline_dir, node_code)`, run first, after the
   runtime path checks and before step 7, since nothing below may run the preamble before
   its project imports are known. The project directories
   are the pipeline directory and the project root, the directories the executor's
   `utility` finder searches (`_project_imports.utility_search_dirs`), searched once when
   they are the same directory. `utility` is looked up in those directories only
   (`importlib.machinery.PathFinder.find_spec`). A match is the package directory or
   `utility.py` file to bundle, and a namespace package spanning two distinct directories
   is refused with `DeployError`. Bundled files are decoded as the import system decodes
   them (`tokenize.open`: a byte-order mark or a coding declaration). Every static absolute import (`import a.b`,
   `from a.b import c`; relative imports skipped) in the preamble and in each `.py` file of
   a bundled package is then looked up the same way, skipping built-in and standard-library
   names and `utility` itself. Each one found is recorded as a message naming the module,
   the importing file (the preamble, or `utility/<path>`) and its line, and any found raise
   one `DeployError` joining them: the pipeline cannot run without the module, here (Haute
   imports no project code but `utility`) or in the bundle. A bundled file that
   does not parse raises `DeployError` naming it. Every other of those imports, and each
   static absolute import in a served node's own code (*node_code*: each pruned node's id
   with `_global_constants.node_code_sources` of its config, parsed as a function's body by
   `parse_node_body`, code that does not parse left to the dry run), is traced to what
   provides it. `importlib.metadata.packages_distributions` names the installed
   distributions that provide the import's top-level package. One is taken as it is; of
   several (a namespace package) those whose recorded files hold the most specific dotted
   name the import gives (`from a.b import c` gives `a.b.c`, `a.b`, `a`) are taken, and all
   of them when no file settles it. `haute` and the distributions the target's scoring
   runtime pins itself (*installed_anyway*, `_config.runtime_pins(target)`: a container
   image's whole runtime, `_container.runtime_distribution_names`, or the four a Databricks
   model's lock pins, `_mlflow.served_runtime_names`) are skipped, before either refusal
   below; so a package the image pins and Model Serving does not (`pyarrow`, `pydantic`,
   `joblib`) is pinned by this rule on Databricks. `ProjectModules.distributions` is
   the result: each distribution's canonical name with where it is imported, sorted. Two
   cases join the refusal above: a top-level package that imports here (`sys.modules`, or
   `importlib.util.find_spec`) and that no distribution provides, and a distribution
   installed from a path or a URL (PEP 610's `direct_url.json`), since `name==version` from
   the index is not that code. A package that does not import here is not judged: the dry
   run runs the code. The pipeline's `modules/` folder is never
   bundled: the pruned graph is expanded, so it holds the submodels' own nodes, and its
   preamble never holds the pipeline file's `from modules import ...`, which the parser
   leaves out as generated code. A `modules` import a definition file's preamble carries into
   the expanded preamble resolves from the pipeline directory and is recorded here like any
   other unbundled project import.
11. Assemble and return `ResolvedDeploy`, carrying the policy on `execution_policy`, the
    modules on `project_modules`, the digests on `artifact_digests` and the proof on
    `request_rows`.

**Validation (`_validators.py::validate_deploy`)** — called by `deploy()` after
`resolve_config()`, before dispatch. Runs seven structural checks (output, inputs,
source-ness, artefact existence, canonical Data Input direct readability or snapshot readiness, and non-empty input/output
schemas), refuses a pruned graph that reads a global constant with no `live` value, an
undefined constant, or any constant while the constants file failed to load
(`_global_constant_errors`, naming the constant or the file; a constant read only on a pruned
branch needs no `live` value), adds every `project_modules` import message (a project-local
import the bundle does not carry), rechecks the projected output-field invariant, checks
the form the Workbench nodes took their tables from against the pipeline
(`_workbench_form_errors`, with `resolved.workbench_form` set: a table a column of the
project's own keeps from the quote's identity refused through `identity_clashes`, and a
form naming a table or column its schema does not hold refused through
`unresolved_references`, naming each file, place and name), then — if
`config.test_quotes_dir` is configured — requires an existing directory containing at
least one `*.json` file, then reads each file once (`endpoint_cases`; a file that
cannot be read is reported and not scored), then scores the cases it read
(`_score_test_quote_cases`, the step `score_test_quote_file` runs after reading a file; the
requests it sends and the answers they price are `_price_requests`), each request handed
to the request input as the served app hands it one, its quotes as their records
(`QuoteRequest`), a value a Quote Input's quote leaves out reaching the
pipeline empty and a quote that does not fit the input's tables failing its file in the
input's own words. It scores them with
`config.output_fields`, the same
projection served at runtime, and collects per-file errors (a Quote Input's cases as one request when its
`request_rows` answers several quotes in request order, and otherwise one request each, as a
Workbench Input's always are, since it reads one quote per request, each case's expected
output compared with its own request's one row and reported by its row in the file;
[workbench](../workbench/low-level.md)). All
structural, form + test-quote errors are combined into one `DeployError` if any exist.
On success, `validate_deploy()` returns the per-file results of that one scoring pass so a
presentation caller can render timings/status without executing the scorer again.
`score_test_quotes()` remains a result-producing helper and returns an empty list when
called directly without a usable directory; `validate_deploy()` owns enforcement of the
configured gate. `validate_deploy(resolved, test_quotes=False)` makes the structural
and form checks alone, neither the folder's gate nor the scoring: a workbench project's
`haute app build` checks its test quotes itself, a Preview test quote by the
workbench's comparison and any other file through `score_test_quote_file`, the per-file
step `score_test_quotes` runs for each file
([workbench](../workbench/low-level.md), Control flow 37).

**Dispatch (`src/haute/deploy/__init__.py`)**
1. `deploy(config)`: `resolve_config()` → `validate_deploy()` → `_dispatch_resolved()`.
   `resolve_config` first runs `check_deploy_settings(config)` (`src/haute/deploy/_config.py`), before the
   pipeline is parsed, so a bad target fails fast rather than surfacing as an unrelated
   "no output node" error, and a dry run, which resolves too, refuses it the same way:
   a `DeployError` for a planned target (`sagemaker`, `azure-ml`) or one that is not a
   target (naming the implemented targets), an empty model name, a negative
   `safety.min_approvers`, a container target's unpinned base image or a port outside 1 to
   65535, or a Databricks `serving_workload_size` not in `DATABRICKS_WORKLOAD_SIZES`.
2. `deploy_resolved(resolved, progress=None, keep_build=False)`: the CLI's actual path — resolution and validation already
   happened, including validation's quote-scoring gate; the CLI renders the result list
   returned by that gate. This function dispatches the *same* resolved object, so the
   backend receives exactly what was validated. *progress* is handed to whichever backend
   ships, which says each step through it as it takes it; `haute deploy` passes one that
   prints the line, and `deploy(config)` none. A step is something done or under way: the
   outcome is the result's, which the caller words.
3. `_dispatch_resolved()`: `"databricks"` → `deploy_to_mlflow`; `"container"` →
   `deploy_to_container`; any other `_CONTAINER_BASED_TARGETS` member (`azure-container-apps`,
   `aws-ecs`, `gcp-run`) → `deploy_to_platform_container`, which raises `DeployError` before
   building when `container.registry` is empty, hands a target in
   `SERVICE_UPDATED_TARGETS` (`azure-container-apps`) to
   `_azure_container_apps.deploy_to_container_app`, and otherwise builds and pushes through
   `build_and_push_image` and returns the `DeployResult` with the image tag as
   `model_uri` and no `endpoint_url`, which is how a caller knows the service was not
   updated. `haute deploy` prints the image tag for every
   container-based target, and for the two build-and-push targets the manual service-update
   instruction; only a Databricks result prints the `mlflow models serve` hint.
4. `promote_staging(config, record_path, *, release_code=None, progress=None)`: `haute deploy
   --from-staging RECORD`. It runs `check_deploy_settings`, refuses a target outside
   `PROMOTING_TARGETS` naming them, reads the record with
   `_release_record.read_record(record_path, written_by="checked", ...)`, the impact
   analysis's alone, and, when *release_code* is not None, refuses an empty code (saying to
   give the code the impact report shows, on GitLab as the job's `HAUTE_RELEASE_CODE`
   variable) and one that is not the record's, compared without regard to case. It then
   hands an `azure-container-apps` project to
   `_azure_container_apps.promote_to_container_app` and a `databricks` one to
   `_databricks_promotion.promote_to_endpoint`, each given the record, and answers the
   `DeployResult` with the production artefact, from which the CLI writes `released.json`
   (`_release_record.released`) when `--record` names it. Nothing is resolved, validated or
   built: the image, or the model, was, for this commit, when staging was deployed.
   Before any of that, `deploy_resolved` given a record path by `--record` writes the
   staging deploy's record from its result's `artefact` (`_promotion.staged_artefact`); the CLI
   refuses `--record` for a dry run, for a target outside `PROMOTING_TARGETS`, and for a deploy
   whose endpoint suffix is not `[ci.staging] endpoint_suffix`, before anything is resolved.

**Container build (`_container.py::build_and_push_image`)** — shared by all
container-based targets. Stages the build in a directory it owns
(`_utils.owned_build_dir`: a fresh `tempfile.mkdtemp` named after the model under
`<project root>/.haute_build`, wherever the process runs from), removed when the build ends,
pushed or failed, unless `keep_build`, when the result names it; nothing else under
`.haute_build`, another build's directory or a file the user keeps there, is touched, so
consecutive and concurrent builds from one checkout each ship only their own files. Steps:
`prepare_build_directory` writes the bundle through `write_bundle`, which refuses a directory
that already holds files (a bundle carries its own build's files and nothing else): build
manifest via `_utils.build_manifest`, remap artefact paths to `artifacts/<file>`
container-relative paths (`_utils.artifact_file_name`, one flat file per artefact key), write `deploy_manifest.json`, copy every artefact file into
`artifacts/` through `copy_verified` (the bytes hashed as they are written and compared
with `artifact_digests`; a mismatch removes the copy and raises `DeployError` naming the
artefact), then copy the bundled `utility` package to `utility/` (or the module to
`utility.py`) without `__pycache__` directories, generate `app.py` from an f-string template, generate `Dockerfile` (base
image; the lock's roots: the scoring runtime `_SCORING_RUNTIME_DEPENDENCIES` and the
model-runtime packages each artefact needs (never `mlflow`: a shipped graph reads every model
and optimiser result from its bundle) — a Model Scoring artefact's
registered model family's `distributions` (`family_for_suffix`), a Load File artefact's entry
in `_LOAD_FILE_EXT_TO_DEPS` — and the distributions the served code imports from
(`ProjectModules.distributions`, which resolution keeps free of those the scoring runtime names), the two
joined by `_extra_deps`, each with what needs it; then `haute` itself without its dependencies; every root pinned
through `importlib.metadata` to the version installed in the deploying environment — the
container unpickles the model, so a runtime resolved fresh at image-build time could load it
under a different version than wrote it; a runtime the artefacts need that is not installed
raises `DeployError` naming the artefact and the package — with
`HAUTE_EXECUTION_MEMORY_POLICY=strict_server`) — those pins are the roots of the image's lock
(`_lock.lock_requirements` for `container_python_version` and `TARGET_PLATFORM`, bounded by
`haute_constraints`, haute's own core requirements), written beside the Dockerfile as
`requirements.lock`, with `haute.lock` (`_haute_lock`: the copied wheel by its sha256, or
`haute==<version>` resolved alone, hashed; the wheel is `haute_requirement`'s when a caller
names one, and otherwise `_served_haute.packaged_haute_wheel`'s for a haute the index does
not hold, so the image installs the haute that built it, as a served model does) and `dependency_lock.json` (the lock's provenance
and the reviewed `HAUTE_SCORING_OMISSIONS` less anything locked, the omissions the check accepts); the
Dockerfile copies them, installs each with `--no-deps --require-hashes` and runs
`python -m haute.deploy._runtime_check dependency_lock.json`. Record `haute` and every lock pin
in the manifest as `container_dependencies` and the provenance as `dependency_lock`, pick
an image tag (`<registry>/<model_name>:<git_sha>` or `<model_name>:<git_sha>`; the short
SHA is read through the git command core's `_run_git_ok`, falling back to `"local"` when
git is not installed or the directory is not a git repository), `docker build`, then
`docker push` only if a registry is configured. The deploy logs in to no registry: the
push uses whatever `docker login` ran before it, which a generated container workflow
runs ([pipeline-config](../pipeline-config/low-level.md)).

The manifest paths are resolved by the generated runtime against the image's
`WORKDIR /app`. `_container.py`'s `artifacts/<file>` remapping and the Dockerfile's
`WORKDIR /app` plus `COPY artifacts/ artifacts/` must change together; neither side is
an independently relocatable contract. A bundled `utility` gets its own `COPY` into
`/app`, which `uvicorn app:app` puts on `sys.path`, and the executor's `utility` finder
searches the working directory too. Spawned batch workers inherit the parent's `sys.path`.

**Generated container HTTP runtime (`_container.py::_generate_app_source`)**
00. The outermost middleware (`ProjectContextMiddleware`) installs the bundle's project, the
   folder `app.py` ships in (`ProjectContext.at(Path(__file__).parent)`), for every request,
   whatever the working directory the image starts in; the MLflow model does the same in
   `HauteModel.predict`, for the folder holding its manifest (set in `load_context`). The
   pipeline settings and every relative path the served pipeline reads resolve there.
0. An HTTP middleware gives every request a fresh id (`uuid4().hex`, on
   `request.state.request_id`) and sends it back as the `X-Request-ID` header. Every 500
   goes through `_internal_error`, which logs the failure in flight with
   `logger.exception("<event> request_id=<id>")` and answers
   `{"error_code": "deploy_internal_error", "error": <a fixed message>, "request_id": <id>}`,
   never the exception's text; the middleware answers so for an exception no route handled
   (`deploy_request_failed`).
1. Startup loads `deploy_manifest.json`, reconstructs `PipelineGraph`, and resolves the
   request-body limit. `GET /health` returns status, model/version, the manifest's
   `commit` (null when it holds none), deployed-node count,
   the manifest input/output schemas,
   `memory_enforcement="admission_rss_best_effort"` (this describes application
   admission/RSS checkpoints for single-row live scoring, not an OS or container hard
   memory limit), `batch_memory_enforcement`
   (`_worker_isolation.resolve_worker_memory_enforcement()` — `"required"` or
   `"best_effort"`, the hard-cap policy multi-row batches run under),
   `execution_policy` (the manifest's bundle-time strategy record) and `request_rows`
   (the manifest's record, read at startup by `RequestRows.from_manifest`).
   Startup is fail-closed on that record: `_require_fail_closed_batch_enforcement`
   raises `RuntimeError` at module load when the policy's `status` is `"warned"` — a
   promise that only holds while the batch worker runs under an enforced hard cap — and
   `resolve_worker_memory_enforcement()` is not `"required"`, and also when it *is*
   `"required"` but `_worker_isolation.process_memory_caps_supported()` is `False`,
   because a host that cannot install a native memory cap cannot keep the promise
   either. The message names the policy, the blocking node/operator, and either
   `HAUTE_WORKER_MEMORY_ENFORCEMENT=required` or the host's missing native memory cap.
   Without the gate, a `best_effort` host whose cap installation fails would start a
   child with no native backend, and the planner would reject the unavailable estimate on
   every batch request while `/health` still advertised conservative execution. Under
   `required` enforcement a host that cannot install a cap instead answers each batch
   with the typed 507 `native_memory_cap_unavailable` (`run_isolated_worker` raises
   `WorkerMemoryLimitUnsupportedError`, mapped through
   `worker_memory_detail`).
2. `POST /quote` reads JSON through `_request_limits.read_limited_json_body` before
   constructing a `DataFrame`. A JSON object becomes a one-row request; a JSON array is
   used as the batch; any other JSON top-level value returns HTTP 400. A body Python cannot
   read as JSON (malformed, not UTF-8, an integer past the interpreter's digit limit, or
   nesting past its recursion limit: any `ValueError` or `RecursionError` from `json.loads`)
   is the structured `invalid_json` parse-error envelope, answered 422.
3. A Workbench Input and a Quote Input read the quotes as their records (`QuoteRequest`),
   which the scorer hands the input: a Quote Input shreds them through its tables, a value
   a quote leaves out reaching the pipeline empty (a null in its column, no rows of a
   many-row table), and refuses only a quote that does not fit the tables
   (`api_input_schema_invalid`). Admission occurs before Polars
   materialisation of the score; `score_graph` releases the context in its `finally`, so a
   failure after admission leaves none held. Normal JSON requests call
   `score_graph()` and return an object containing rendered `rows`
   (`render_output_document`, encoded by `_response_json.response_json`), the full
   `row_count`, `returned_rows`, `truncated`, `limit`, and execution metrics. At most
   1,000 rows are returned in that envelope even though `row_count` records the full
   result.
4. A request with more than one row never scores in the service process. `_quote_batch`
   calls `_batch_scoring.prepare_batch_scoring` in the threadpool (admits one
   `DEPLOY_BATCH` context — the batch path always admits that profile whatever the
   row count, so the bundle's one-row schema dry-run runs under the served envelope
   and the batch `modelScore` contract —, derives `isolated_execution_budget`, creates a private
   `haute_deploy_batch_*` temp directory, writes `input.json`), then awaits
   `routes._isolated_worker_async.run_isolated_worker_async(score_batch_worker,
   request, budget, config=...)` — one spawn per batch, `process_name="haute-deploy-batch"`,
   `memory_limit_bytes` equal to the admitted headroom, `timeout_seconds` from
   `deploy_batch_timeout_seconds()` (`HAUTE_DEPLOY_BATCH_TIMEOUT`, default 300s). The
   child creates a worker-local context (`create_isolated_execution_context`), reads the
   rows as a `QuoteRequest` and, for a deployment answering in request
   order, scores it through `score_graph_lazy`, sinks the result to `result.parquet` under
   a `deploy_batch_sink` stage and checks the sunk row count against the request's
   (`check_answer_rows`, a `RequestRowCountError` naming both counts, the `error` kind, a
   500); for one answering quote by quote it scores the quotes one at a time under the
   same context (`score_quote_by_quote`) and sinks their answers. It returns the row count
   plus its own `metrics_payload`. Because the child runs under a native cap, an unavailable
   materialisation estimate is warned and run conservatively there instead of rejected.
   A child failure the classifier can only collapse to the untyped `error` kind is
   logged with `logger.exception("deploy_batch_scoring_failed", error_type=...)` before it
   is returned, so the child's traceback reaches the container logs instead of being lost
   behind the parent's one-line detail string.
   `accept_batch_outcome` validates the outcome type, re-reads the parquet's row count,
   and rejects a missing/unreadable/mismatched file. The parent renders the same JSON
   envelope from that parquet (`head(limit)`) with the child's `execution_metrics`, or
   streams every row as NDJSON through `bounded_collect_batches` into the same spool. The
   plan's `cleanup()` runs on every path.
5. Batch error mapping: parent-side `ExecutionCancelledError` → 499
   `execution_cancelled` (`operation`, `job_id`, `reason`),
   `ExecutionMemoryLimitExceededError` → 507 `to_payload()`,
   `BoundedMemoryUnsupportedError` → 422 (its public payload, else the typed
   `bounded_streaming_unsupported` envelope), and a public-contract `HauteError` → 422
   `to_payload()` — the same mapping the live single-row path uses.
   `BatchScoreError` kinds `contract`/`bounded` → 422 (the child's
   payload, else the typed bounded envelope), `memory` → 507, `cancelled` → 499,
   `error` → 500 `deploy_internal_error`; `WorkerMemoryLimitError`,
   `WorkerMemoryLimitUnsupportedError`, a crash whose exit code looks
   memory-bound, and a remote memory type → 507 carrying
   `_worker_isolation.worker_memory_detail(exc, operation="deploy_quote",
   memory_limit_bytes=plan.budget.memory_limit_bytes)`; `WorkerTimeoutError` →
   504 `{"error_code": "deploy_batch_timeout", "operation": "deploy_quote",
   "timeout_seconds": ...}`; every other worker death → logged 500.
6. An `Accept` header containing `application/x-ndjson` or `application/ndjson` selects
   `score_graph_lazy()` and ordered, bounded collection in 50,000-row chunks. Each chunk's
   rows are rendered and encoded as the JSON envelope's are (`_response_json.ndjson_rows`:
   `render_output_document`, then `response_json` per line), and written into a
   `SpooledTemporaryFile` from Starlette's worker threadpool before
   response headers are committed; the spool spills to disk above its memory threshold
   and is then streamed to the client. A late scoring error is therefore logged and
   returned as HTTP 500, never HTTP 200 with a truncated NDJSON body, while `/health`
   and other requests can continue to use the event loop. Plan and spool cleanup run on
   every path.

**Databricks deploy (`_mlflow.py::deploy_to_mlflow`)** — It
checks Databricks connectivity (HTTP GET with a short timeout: a 401 or 403 is a
credential problem and fails naming the token, any other HTTP answer means the
workspace is reachable, and no answer fails as unreachable), creates an
`MlflowClient` bound to the Databricks tracking URI and its Unity Catalog registry URI,
builds the manifest, writes it into a directory the deploy owns (`owned_build_dir`, under
`<project root>/.haute_build`, removed once the model is logged or the deploy fails, unless
`keep_build`; so deploys in one process share no files and need no lock), and selects or creates
the experiment (suffix-isolated for staging) on that client through
`ensure_experiment`, so a new experiment's missing Databricks workspace folder is created
first (see [modelling](../modelling/low-level.md)). The client creates the
`deploy-<model_name>` run and logs the manifest to it; then, inside
`mlflow_fluent_operation()` with the destination selected and attached to that run by
`mlflow.start_run(run_id=...)`, the one fluent call logs `HauteModel` as a `pyfunc`
model-from-code, with no signature passed: MLflow records the one `predict`'s type hints
give, an object of any values per quote in and out (`list[dict[str, Any]]`), so a request is
`inputs`, a list of quotes MLflow neither frames nor types, and no column of the pipeline's
request or response is in it (a Unity Catalog model needs a signature with both, which this
is). Haute's reader is the request's one typing, on Databricks as in a container: a value
that does not fit is refused by it, a decimal in an answer is written as the container writes
it (its exact digits, as text), a 128-bit integer too (whole, as a JSON number, which a client
reading numbers as doubles rounds past 2^53), and no column is refused at deploy for its MLflow
type, as none is for a container. The model is logged with the manifest + every bundled artefact attached (each staged first by
`copy_verified` into a temporary directory removed after logging, under its flat file name,
`artifact_file_name`, since MLflow copies a model's artefacts into one directory by file name, so a file changed since
resolution fails the deploy before MLflow copies it), the bundled `utility` package and, when
the served haute is a wheel, that wheel as its MLflow `code_paths` (MLflow copies each under the
model's `code/` directory and puts that on `sys.path` when the model loads), a `conda_env` with the project's Python (`_project_python.deployed_python_version`:
`.python-version`'s pin, else the Python the deploy runs on, which CI tested: its `major.minor`
when `requires-python` admits every release of it, else its exact release) and pip requirements
(`_pip_requirements`) of the haute that validated the deploy (`_served_haute.served_haute`:
`haute==<version>` for a release; for haute installed from Git, an archive or a local
directory, whose version number names other code on the index, the wheel repacked from its
installed files, required as `code/<wheel>`, the private-library route Model Serving documents;
an editable install is refused), resolved with its whole closure for Model Serving
(`served_lock`: Linux x86_64, the project's Python, wheels only; a served wheel resolved from
the wheel itself), whose every other distribution `_pip_requirements` names at its locked
version; the roots beside haute are, each pinned to the version installed where the deploy
runs, `mlflow` (Model Serving builds a model's container only with `mlflow` itself in its
environment), Polars (a Polars release can change a pipeline's results and memory behaviour, so
a range would let a later release change a deployed model without a redeploy), pandas and NumPy
(which MLflow's pyfunc runtime imports) and the engine each bundled artefact loads under
(`_container._extra_deps`, the list a container image pins, which holds the distributions the served code imports from too, so an XGBoost, LightGBM,
CatBoost, EBM, t-boost or GLM model serves under the release that trained it rather than whatever
haute's ranges resolve at build time; `_pinned_dockerfile_dependency` refuses a distribution not
installed here), each named once; the manifest records the lock as `dependency_lock`, and
`registered_model_name` set to the UC
three-level name. The client marks the run `FINISHED`, or `FAILED` when logging
raised. The version served is the one this call registered (`log_model`'s
`ModelInfo.registered_model_version`), never the registry's highest, which a concurrent
registration of the same name could own; no returned version fails the deploy. It then
creates or updates the
Databricks Model Serving endpoint (`_create_or_update_serving_endpoint`) if
`effective_endpoint_name` is set: created when it does not exist, otherwise refused while
another update is in progress and then pointed at the new version (a request Databricks
refuses, such as a workspace that takes no endpoint changes for now, fails with
`ServingEndpointError` naming the endpoint, the registered version and Databricks' reason,
never the SDK's traceback), and in either case waited
for (`_databricks_serving.wait_for_endpoint`) until it serves that version, so the deploy
reports Databricks' reason (state message, build and server log tails) for a model that
cannot be served instead of succeeding while the endpoint stays on the previous version. The
generated deploy jobs allow longer than the wait. The served entity carries Haute's Polars settings as
`environment_vars` (`_served_polars_environment`: spilling off, its directory under
`/tmp/haute`, an unknown Arrow extension loaded as its storage type), as the container
image's `ENV` lines do, so they apply before the served process imports Polars. When the
model loads, `HauteModel.load_context` compares the manifest's `polars_version` with the
installed Polars and refuses another, naming both, before anything is scored. The serving
endpoint is created or updated after the build's directory is removed.

**Databricks credentials.** Deploy uses two credential spaces. Its MLflow calls —
experiment setup, model logging, Unity Catalog registration and the version lookup in
`deploy_to_mlflow`, and the registry client in `get_deploy_status` — first resolve the
Databricks MLflow destination through `resolve_destination("databricks")`
([modelling](../modelling/low-level.md)). That enforces the `MLFLOW_ENABLE_DB_SDK` and
`DATABRICKS_CONFIG_PROFILE` rejections, requires `MLFLOW_TRACKING_URI=databricks://<profile>`
or the dedicated `DATABRICKS_MLFLOW_HOST`/`DATABRICKS_MLFLOW_TOKEN` pair, and binds MLflow's
credentials; a resolution failure raises `DeployError` with the non-secret reason before any
MLflow or HTTP request. The tracking URI and its Unity Catalog registry URI come from the
resolved destination, so a selected profile is honoured. The connectivity pre-check and the
Model Serving endpoint client keep the `DATABRICKS_RATING_HOST`/`DATABRICKS_RATING_TOKEN`
pair (`_databricks_serving.serving_credentials`), the client built from it alone with PAT auth;
`haute smoke` and `haute impact` reach the endpoints through the same client. Deploy never uses
the general `DATABRICKS_HOST`/`DATABRICKS_TOKEN` pair. `haute deploy` checks before parsing that
the MLflow destination resolves and the serving pair is set (`check_databricks_credentials`),
naming every gap at once; a profile `MLFLOW_TRACKING_URI=databricks://<profile>` selects is
read as MLflow reads it (`_profile_problem`, `get_databricks_host_creds`) and must give a host
and a personal access token, a failure reported by its exception type alone, since a malformed
config file's parse error quotes its lines. Before the model uploads, `_check_registry_schema`
looks up `<catalog>.<schema>` with the registry's own credentials and refuses a schema that does
not exist, listing the catalogs the token can see (many workspaces have no `main`). That lookup is
the registry token's first request, so a token Databricks refuses (401, the SDK's
`Unauthenticated`: an expired one) fails there naming `DATABRICKS_MLFLOW_TOKEN`, or the token of
the profile `MLFLOW_TRACKING_URI` selects, rather than as an SDK traceback.

**Runtime scoring (`_scorer.py::score_graph_lazy` → `score_graph`)**
0. A request of several quotes is answered as `request_rows` says (`answers_quote_by_quote`).
   `in_request_order`: the request is scored as one frame. The OUTPUT node's config on the
   scorer's graph copy gains the private `DEPLOY_ANSWER_PER_ROW_CONFIG_KEY`, so the
   assembler keeps one top-level object per row (`top_level_per_row`) and two quotes whose
   answers coincide are answered with a row each; the answer's row count is then checked
   (step 6). `quote_by_quote`: `score_quote_by_quote` scores each quote alone (a
   one-record `QuoteRequest`, or the frame's one-row slice) through `score_graph` with no
   `request_rows`, in order, under the caller's execution context when it has one,
   retaining its admission between quotes; it requires each answer to hold one row
   (`check_quote_answer`, `QuoteAnswerRowsError` with the request's quote count, the
   quote's place counted from one and its row count) and concatenates them.
   `one_quote_per_request`: the Workbench Input's reader refuses the batch itself.
   `request_rows=None` (the dry runs, the bundle's schema check and the lookup checks) is
   always one frame and never counted. `score_graph_lazy` takes a quote-by-quote request of
   one quote only; the batch child and `score_graph` route several.
1. Resolve the graph's relative path configs by the one anchoring rule, as bundling and
   the editor do: the project root first and then the directory of `graph.source_file`,
   backslashes read as separators, neither candidate leaving the project root
   (`_resolve_runtime_graph_paths`, through `_path_resolution.resolve_graph_source_path`,
   which `_schema._resolve_pipeline_path` shares for schema inference and the sample row;
   the root is the current project's. `resolve_config` runs everything after validating the
   project root (parsing, project modules, snapshot preparation, schema and policy inference)
   inside `project_scope(ProjectContext.at(<the validated root>))`, whoever calls it; every
   step on the resolved deployment (`validate_deploy`, `score_test_quotes`,
   `score_test_quote_file`, `deploy_to_mlflow` and the dispatch behind `deploy` and
   `deploy_resolved`) runs in that project too
   (`src/haute/deploy/_config.py::in_resolved_project`), so they
   read exactly the files its path validation admitted. Only a path scoring reads is resolved:
   a request input (its sample is replaced by the live request) and a node served from a
   bundled artifact (`_bundled_input_artifact`, which the Data Input intercept shares) keep
   their configured path, so a served bundle, whose original `source_file` need not exist
   where it is served, never fails on them) and attach bundled feature-contract paths to
   `modelScore` node configs (`_attach_bundled_feature_contracts`). When a remapped
   native model has no bundled feature-contract sidecar, load that local model through
   the shared stat-gated local-model cache (`load_local_model_cached`) and attach its
   feature names plus any offset column as
   the node's internal deploy-contract inputs before strategy planning. Projection and
   boundary checks therefore describe the artifact actually served and never contact
   the original MLflow run or registry merely to resolve a remapped model's columns.
   A bundled feature contract remains authoritative when present. Before live-input
   interception, every relevant `apiInput` edge is also validated through the shared
   edge-name resolver, so no request reaches a consumer without the required
   frame `sourceHandle`. An input node that is neither a Workbench Input nor a Quote
   Input with its file chosen takes no request and raises a `ValueError` naming it.
2. Build a `NodeBuildHooks(before_build=_intercept)` wrapper around the shared
   `_build_node_fn` builder. `_intercept` returns a replacement `(func_name, fn,
   returns_frame)` tuple — or `None` to fall through to the base builder — for these node
   categories (each read off the node's type through
   `src/haute/deploy/_node_roles.py::DEPLOY_ARTIFACTS`, the request inputs through
   `src/haute/_node_specs.py::REQUEST_INPUT_NODE_TYPES`): the request input (inject the
   frame per port read from
   the request's records: `workbench_request_frames` and `shred_request`, which refuses a
   quote that does not fit its tables with `ApiInputSchemaError`, a 422);
   retained direct-Parquet `dataInput` nodes (remap their configured path to the
   bundled source); retained snapshot-backed `dataInput` nodes with bundled
   `node_id__snapshot.part-NNNNN.parquet` parts (one artifact per part of the leased
   generation; scan them in part order through a deploy-only interception
   path while retaining the canonical config unchanged, user code,
   preamble namespace, and executor post-processing);
   `externalFile` with a remapped bundled path (the body every Load File runs,
   `_builders.external_file_node_fn`, its object read from the bundled copy by the node's
   `file_type` through `_node_apply.load_external_file_at`, the loader the builder's own
   path reads through: its steps or code, or a passthrough without either). The body
   takes the logical source names supplied by the shared `resolve_orig_source_names`
   builder context and the node's `input_mapping`, exactly as the editor's Load File
   builder does. These shared bindings apply to an owner or
   instance of any submodel, including a one-node wrapper; no deploy-specific
   logical-name binding is permitted. A file-sourced `optimiserApply` with a remapped
   bundled artifact loads it and applies it through `_node_apply.apply_optimiser_artifact`,
   the body every Optimiser Apply runs (its version column, `optimiser_apply_version_column`,
   read once). A shipped graph's Optimiser Apply chosen from MLflow is a file source
   naming its bundled result (the bundler's `served_configs`). An Optimiser Apply with a
   source that reaches the scorer without its bundled result, an MLflow source or a file
   the bundle does not hold, is refused at build with a `DeployError` naming the node and
   the remedy (`_refuse_unbundled_optimiser_result`): a deployed pipeline never loads an
   optimiser result from MLflow or the project. One with no source passes through, as the
   builder's does; `modelScore`, its
   task and output column read by `_model_source.model_score_task` and
   `model_score_output_column` as the builder reads them, in three sub-cases (remapped
   model artefact present, found by the basename of `model_path` for a file source and of
   `artifact_path` otherwise (`_remap_artifact` takes the basename with `artifact_basename`,
   so a path saved with backslashes on Windows is found on Linux) → score, loaded and bound to its bundled contract through
   `load_local_model_cached`; contract bundled but no model artefact → validate
   contract then raise `RuntimeError`; neither present → raise `DeployError` immediately
   (`_refuse_unbundled_model_score`): with no usable model source configured, naming the
   silent passthrough it refuses; with a configured run, registered or file source, naming
   the node and saying a deployed pipeline scores only the model its bundle carries, so a
   model is never loaded from MLflow or the project when served).
3. Compile the graph's preamble once so transform-node user code has access to the same
   namespace as at dev time.
4. The deployed scorer never disk-batches Model Score, for every profile (`DEPLOY_LIVE` and `DEPLOY_BATCH` alike): Model Score
   always scores in memory (`source="live"`), so no parquet is written between nodes for
   any request size. A batch too large to score in memory is refused by the batch worker's
   hard memory cap (`src/haute/deploy/_batch_scoring.py`) rather than streamed through disk.
   A request of one quote stages nothing at all: a frame a step cannot read in slices, as
   the frame behind the optimiser ratebook's miss guard is, is collected once in memory wherever
   the request is served, with no setting to carry
   ([execution engine](../execution-engine/low-level.md), Pipeline settings).
   `admit_deploy_execution` says which request that is: exactly one row and no profile
   named. A batch (`DEPLOY_BATCH`) still stages such a frame, and so does the build's
   lookup check, which names `DEPLOY_LIVE` and reads a whole lookup side.
5. `execute_lazy_graph()` runs the pruned graph to `output_node_id` with
   `prepare_inputs=False`: a deployed scorer serves a request against artefacts that were
   resolved and validated at deploy time, so it never builds or refreshes a source snapshot
   on the serving path — a missing generation is a deploy-time packaging failure to be
   raised, not a per-request build. If `output_fields`
   was requested, the output lazy frame is retained (kept alive against GC) and narrowed
   with `.select(output_fields)`.
6. Returns a `DeployScorePlan`; `score_graph()` additionally collects it via
   `streaming_collect()` under the plan's execution profile, checkpointing before/after,
   counts a multi-quote answer against the request under an `in_request_order`
   `request_rows` (`check_answer_rows`, `RequestRowCountError` with both counts), and
   always calls
   `plan.cleanup()` in a `finally` — passing `preserve_primary_error=True`
   if collection itself raised, so cleanup failures during error unwinding are logged
   rather than masking the original exception.

**Impact analysis (`src/haute/deploy/_impact.py::build_report`)** — `_run_batched` checks each
batch's answer as it arrives (`_batch_predictions`: quote envelopes unwrapped, a single value
accepted only for a one-quote batch, and any count but one prediction per quote sent an
`ImpactAlignmentError` naming the batch and both counts), and the HTTP scorer raises
`ImpactEndpointError` (its `url` and `status`) for an error status or no answer (`URLError`,
timeout). `build_report` takes the two prediction lists (Databricks
SDK responses or HTTP `/quote` JSON, both normalised through
`_normalise_http_prediction_payload` / `_unwrap_prediction_envelopes` to handle the
`{rows, row_count, ...}` quote-envelope shape transparently), refuses with
`ImpactAlignmentError` unless both hold one row per sampled quote (nothing is truncated),
computes `ColumnStats` for each numeric output production answers (`_compared_outputs`,
which raises `ValueError` naming one staging leaves out or answers as other than a number;
one staging answers null is refused by the missing-value check), and — for the first
numeric column only —
a `_segment_breakdown` over every categorical (`Utf8`, 2–50 unique values) input column
with at least 10 rows per segment value, keeping the top 10 by absolute mean change,
equal changes ordered by segment value.

**Wire-size limits (`_request_limits.py`)** — the default `/quote` JSON body limit is
8 MiB. `HAUTE_DEPLOY_QUOTE_REQUEST_BODY_LIMIT_BYTES` has first precedence;
`HAUTE_DEPLOY_QUOTE_REQUEST_BODY_LIMIT_MB` is used only when the bytes variable is absent.
Configured values must be positive base-10 integers. A declared `Content-Length` above
the limit is rejected before the body stream is consumed; absent or in-range headers do
not bypass the cumulative streamed-byte check. Malformed/negative headers and invalid
JSON have separate structured payloads. A body exactly at the configured limit is valid.

## Edge cases and invariants

- **A request's answer rows are its quotes' rows, in order, or it is refused.** The proof
  reads only the pruned graph and the bundled optimiser artefacts' `mode`, never a
  request, so it is the same for every request; a one-quote request is never refused or
  counted. The count backstop catches what a static proof cannot see, such as a
  selection that keeps no column (Polars 2 gives it no rows). A lookup check reads the
  checked side once at resolution, through the scorer, and holds no more than its
  distinct keys in memory; a key with a null part is not counted, as no quote matches it
  (Haute's joins never set `nulls_equal`).
- **Live scoring adds no per-request process spawn.** A one-row `/quote` (a JSON object,
  or a one-element array) scores in the service process; only
  `len(rows) > 1` reaches `_batch_scoring`. A warm worker pool is deliberately out of
  scope.
- **Exactly one worker per batch request**, launched with the parent's admitted headroom
  as its hard RSS cap. The child never re-admits: `create_isolated_execution_context`
  rebuilds the budget locally, and the parent context is released exactly once by
  `BatchScorePlan.cleanup`, on every success and every failure path.
- **The batch temp directory is private and always removed — loudly.** The parent owns
  `haute_deploy_batch_*/input.json` and `result.parquet`; the child removes a partial
  `result.parquet` on every classified failure, and `cleanup(primary_error=...)` removes
  the directory after the JSON envelope or the NDJSON spool has been materialised.
  Removal never uses `ignore_errors`: with no primary error in flight a failure raises
  `BatchScoreCleanupError` and the request is answered with a 500 instead of the computed
  response (a leftover copy of the request rows is a data-retention defect even after a
  good score); with a primary error in flight the failure is attached to it as a note and
  logged `deploy_batch_cleanup_failed`, so the original failure still reaches the client.
  `prepare_batch_scoring` cleans up a setup failure the same way. The parent admission is
  released exactly once either way.
- **The bundle's policy is only as strong as the target's runtime.** A `warned` /
  `full-width-conservative` record is issued only for `runtime == "hard_capped_worker"`;
  the in-process (Databricks) runtime fails the bundle instead of promising a cap it does
  not have. The serving host must honour the same promise: a container carrying a
  `warned` policy refuses to start unless `HAUTE_WORKER_MEMORY_ENFORCEMENT=required`, so
  the manifest can never advertise conservative execution that the running service would
  not actually perform.

- **One anchoring rule for every deploy reader**: the bundler (`_bundler.py::_resolve_path`),
  the path check in `resolve_config`, schema inference (`_schema._resolve_pipeline_path`)
  and scoring (`_scorer._resolve_runtime_graph_paths`) resolve a relative path by
  `_path_resolution.resolve_node_input_path`, the rule the editor and the engine use: the
  project root's file first, then the pipeline folder's. The resolver takes no preference,
  so no reader can put the pipeline folder first. An absolute, traversal, or
  symlink-resolved path outside the project raises `DeployError` before copy/load. Every
  accepted path is absolute, so the manifest never bakes in a re-resolution-dependent
  pointer. The rule's own first choice decides; two copies that differ are refused before
  it is applied (step 7).
- **Container manifest artefact paths are image-relative, not pipeline-relative**:
  every bundled path is rewritten to `artifacts/<file>` (`artifact_file_name`) and resolves against
  `WORKDIR /app`; the generated Dockerfile copies the same build-context directory to
  `/app/artifacts`.
- **Base image pinning is validated twice**: once in `DeployConfig.__post_init__` (catches
  the common case at construction time) and again in `resolve_config()` (catches
  mutation via `.override()`, env overrides, or direct attribute writes after
  construction — the actual last chokepoint before a build is committed).
- **`liveSwitch` live-branch resolution** matches `input_scenario_map`'s
  `"live"`-valued key against a connected edge's **input name**
  (`haute._graph_utils.edge_input_name` — the frame label for an apiInput-frame edge,
  the sanitised source label otherwise; the same derivation the executor, projection,
  and codegen use, so two frames from one apiInput are individually routable). The
  configured live input must match a connected edge, and a switch the output reaches must
  map an input to `live`.
- **`tolerance_pct` is a raw fraction, not a percentage.** `_validators.py::_parse_tolerance_pct`
  rejects any value `> 1` with a message suggesting the likely intended value divided by
  100 — guards against an operator writing `tolerance_pct: 5` meaning "5%" and
  accidentally accepting a 500%-tolerant (i.e. any-value-passes) golden quote.
- **Test-quote rows** use one envelope:
  `{"input": {...}, "expected": {...}?, "tolerance_pct": ...?}`, with only those keys
  plus `_`-prefixed metadata keys. A `tolerance_pct` without `expected` is an error
  because there is nothing to compare against tolerance.
- **A zero production value has no percent change, and is reported, not refused**: a row
  production prices at zero is no change when staging equals it exactly, and otherwise is
  priced from zero (`_from_zero`): null in the percent-change series, so it is left out of the
  column's percent figures and a segment's mean, and counted in `n_from_zero` and among the
  changed rows; both reports print the count when there is one, and a total from zero as
  "from zero". `_CHANGE_EPSILON` applies to changed-row counting and the aggregate total-zero
  comparison, not this row-level equality test.
- **Prediction/input length mismatch in impact reports** is refused, never truncated or
  padded: rows pair by position, so a batch with a missing middle prediction, or a short batch
  and a long one whose totals match, would compare the wrong quotes.
- **Model/contract artefact caches are freshness-gated and per-key-locked**
  (`src/haute/_stat_gated_cache.py::StatGatedCache`, instantiated in `_scorer.py`
  as `_local_model_cache`), so concurrent `/quote` requests on container start
  perform exactly one disk load per artefact and later requests short-circuit on the
  file's freshness token (its native revision; see [caching](../caching/low-level.md));
  failed loads are never cached. A resolution loads each bundled model once too: the
  policy and schema dry runs and the lookup checks share the
  slot `load_local_model_cached` keys on the model, its task and its contract.
- **Empty artefact set produces an empty fingerprint string** (`artifact_identity_fingerprint`
  returns `""` when `artifact_paths` is empty/`None`) specifically so graphs bundling no
  artefacts keep byte-identical cache keys across runs.
- **Container `output_fields` type check**: `score_graph_lazy` explicitly rejects
  `output_fields` passed as a bare `str`/`bytes` (which would otherwise silently iterate
  per-character) with `ValueError`.
- **Deploy contract validity is row-count invariant.** `DEPLOY_LIVE` and `DEPLOY_BATCH` retain
  different admission, cache, and bounded-I/O policies, but both use strict contract resolution.
  A known builder-contract resolution failure therefore returns the same typed failure for a
  single quote and a multi-row request. `score_graph_lazy` releases its owned execution context
  when plan construction fails before a `DeployScorePlan` can be returned.
- **Pyfunc answering is inside the admitted lifetime.** `HauteModel.predict()` admits before
  it hands the quotes to the request input and retains that same reservation through scoring
  and the answer's rows, written as JSON values in an execution stage (`deploy_answer_rows`),
  and every failure path releases
  the admission exactly once (including a failure before `score_graph` is entered). The scorer's
  opt-in retain-on-success mode still cleans its materialised-plan resources; the caller owns the
  final admission release and failures inside scoring continue to release immediately.
- **Static sources must support bounded batch reads.** Schema-declared static plain JSON
  is rejected during bundle verification under `DEPLOY_BATCH`; undeclared JSON can pass an
  at-most-one-row `DEPLOY_LIVE` schema dry-run but fail when a multi-row request selects
  `DEPLOY_BATCH`. Parquet/NDJSON and bounded-compatible declared CSV are the supported path.
- **Local model format boundary.** Registry resolution can discover an MLflow pyfunc
  directory, but deploy's download/bundle path requires a file and local scoring supports
  `.cbm` and `.rsglm`; such pyfunc directories are not deployable through this path.
- **Project-local preamble imports are not bundled, apart from `utility`.** The preamble
  embedded in graph JSON still executes in the served model, so resolving the deploy refuses
  any other project-local import it makes (as `resolve_project_modules` records them) rather
  than ship a bundle that cannot import it; Haute does not import one in the editor either.
  The pipeline's `modules/` folder is never needed: the expanded graph carries the
  submodels' nodes, and the pipeline file's `from modules import ...` is not preamble.
- **Request and response bounds are independent.** The request byte limit controls JSON
  materialisation and defaults to 8 MiB; the ordinary JSON response envelope independently
  returns at most 1,000 rows. NDJSON is the explicit all-rows streaming response.
- **Deploy scoring never performs persistence writes.** `dataOutput` is a
  pass-through in the served graph, its configured writer is never invoked, and
  persistence-only branches outside the output ancestry are removed by pruning.
- **Snapshot leases hold across processes.** `ResolvedDeploy` holds the selected
  generation's `SourceCacheStore.lease()` through shipment. The lease writes a marker
  naming the holding process's lock-file token into the generation directory, so refresh,
  clear and retirement in this or any other process skip that generation while its holder
  is alive.

## Error handling

| Exception | Raised where | Propagates to |
|---|---|---|
| `haute.errors.DeployError` | `src/haute/deploy/_config.py` (unpinned base image, escaped pipeline, unsupported live source, invalid output projection), `_bundler.py` (escaped/malformed artefact path, invalid or unreadable retained Data Input), `_scorer.py` (unscoreable `modelScore`), `_validators.py` (aggregated validation failure), `_container.py` / `_mlflow.py` (expected target operational failure) | `deploy()` / `resolve_config()` callers; carries structured `context` kwargs (for example `node_id`, `field`, and the underlying provider/schema `error`) rendered into `str()`. The CLI formats this expected domain family concisely. |
| `ValueError` | `_pruner.py` (missing/multiple output nodes, a configured `liveSwitch` input not connected to the graph, or a `liveSwitch` the output reaches that maps no input to `live`), `src/haute/deploy/_config.py` (no request input leading to the response, unknown TOML keys, missing `from_cli_args` required fields), `src/haute/deploy/__init__.py` (unknown target), `_scorer.py` (bad `output_fields` type, negative `row_count`, an input node that takes no request), `src/haute/deploy/_impact.py` (non-finite or missing predictions; `ImpactAlignmentError`, a count other than one prediction per quote) | Caller of `resolve_config`/`deploy`/scoring functions; container `/quote` endpoint catches the `BoundedMemoryUnsupportedError` subclass specially (422) but a bare `ValueError` from scoring falls into the generic 500 handler. |
| `FileNotFoundError` | `_bundler.py::_check_exists` (missing artefact on disk), `_mlflow_io._resolve_artifact_local` (MLflow download landed but file missing) | Propagates uncaught through `resolve_config()`. |
| `RuntimeError` | `_scorer.py` (`modelScore` contract matched but no model artefact — deliberately after the contract check), or an unexpected backend implementation defect | Uncaught to caller with its original type/traceback. Expected Docker, dependency-pinning, credential, connectivity, and backend-response failures use `DeployError` instead. |
| `FeatureMismatchError` | `_scorer.py::_assert_runtime_contract_matches`, through `modelling/_feature_contract.py::assert_schema_matches_contract`, the check the preview runs too (live schema disagrees with bundled training contract on feature set or dtype; a categorical value the model never saw is never one, the model scores it) | Uncaught through scoring; surfaces in the container's generic 500 handler or the MLflow `pyfunc` boundary. |
| `RequestBodyLimitError` / `RequestBodyHeaderError` / `RequestBodyParseError` | `_request_limits.py::read_limited_json_body` | Caught explicitly in the generated container `app.py`'s `/quote` handler → HTTP 413 / 400 / 422 with a structured `to_payload()` body. |
| `ExecutionAdmissionError` / `ExecutionMemoryLimitExceededError` | Raised by the execution-engine's admission layer, invoked via `admit_deploy_execution` | Caught in `/quote` → HTTP 507. |
| `ExecutionCancelledError` | Execution engine | Caught in `/quote` → HTTP 499 with `job_id`/`operation` context. |
| Public `HauteError` (`ContractResolutionError`, `PreambleError`, and other errors with a stable `error_code`) | Execution engine or preamble compilation during scoring | Caught in `/quote` → HTTP 422 with `to_payload()`; server routes use the same stable public payload contract. |
| `DeployError` (settings) | `src/haute/deploy/_config.py::check_deploy_settings`, resolution's first step: a planned or unknown target (`check_deploy_target`, which `DeployConfig.from_settings` runs first for every command reading the settings, naming `[deploy] target` or `HAUTE_TARGET`), an empty model name, a negative `min_approvers`, a container's unpinned image or bad port, an unknown Databricks workload size | The CLI's `Resolution failed:` line, exit 1, a dry run included. |
| `NonFiniteOutputError` (`DeployError`, `error_code="output_not_finite"`, public fields `column`, `quote`, `value`) | `_response_json.py::refuse_non_finite`, from every response mode of `/quote` and from the Databricks model's `predict` | A contract error: `/quote` → HTTP 422 with `to_payload()`; raised from `predict`. |
| `DeployError` (request rows) | `_request_rows.py::check_lookups` (a checked side holding a join key twice, or a cross join's side not holding exactly one row; every failure in one error) and `copy_verified` (an artefact's bytes differ from the digest resolution recorded) | Propagates from `resolve_config()` or the bundle copy; the build fails. |
| `QuoteAnswerRowsError` (`DeployError`, `error_code="quote_answer_rows"`, public fields `quotes`, `position` and `rows`) | `_request_rows.py::check_quote_answer`, called by `score_quote_by_quote` | A contract error: the batch child's `contract` kind and `/quote` → HTTP 422 with `to_payload()`; raised from the MLflow `pyfunc` predict. |
| `RequestRowCountError` (`ExecutionError`, no public code) | `_request_rows.py::check_answer_rows`, called by `score_graph` and the batch child for a request answered in request order | The batch child's `error` kind → HTTP 500 `deploy_internal_error`; the live path's catch-all → HTTP 500; raised from the MLflow `pyfunc` predict. |
| `DeployError` (capped schema dry-run) | `deploy/_schema.py::infer_output_schema` when the fallback's worker fails: a `BatchScoreError` from the child, or any `IsolatedWorker*Error` (`WorkerMemoryLimitUnsupportedError` on a host without native caps included) | Propagates from `resolve_config()`; names the blocking node/operator from the original group-by rejection and states that the served batch path could not be proven. |
| `RuntimeError` (startup) | Generated `app.py`'s `_require_fail_closed_batch_enforcement` at module load: a `warned` execution policy with `HAUTE_WORKER_MEMORY_ENFORCEMENT` other than `required`, or `required` on a host where `process_memory_caps_supported()` is `False` | Uncaught — the service refuses to start rather than failing every batch request. |
| `WorkerMemoryLimitUnsupportedError` | `run_isolated_worker` under `required` enforcement on a host that cannot install a native cap | Caught in `_quote_batch` → HTTP 507 with `reason: "native_memory_cap_unavailable"`. |
| `BatchScoreCleanupError` | `_batch_scoring.py::_remove_batch_temp_dir` (temp directory removal failed with no primary error in flight) | Caught in `_quote_batch`'s `finally`, logged `deploy_quote_batch_cleanup_failed` with the request id, replaces the computed response with HTTP 500 `deploy_internal_error` naming that id. With a primary error in flight it is attached to that error as a note instead. |
| `BatchScoreError` | `_batch_scoring.py::accept_batch_outcome` (classified child failure, wrong outcome type, missing/unreadable/row-count-mismatched result parquet) | Caught in `_quote_batch` → 422 (`contract`/`bounded`), 507 (`memory`), 499 (`cancelled`), 500 (`error`). |
| `WorkerMemoryLimitError` / `WorkerMemoryLimitUnsupportedError` / memory-bound `WorkerCrashedError` / memory-typed `WorkerRemoteError` | `_worker_isolation.run_isolated_worker` supervising the batch child | Caught in `_quote_batch` → HTTP 507 with `worker_memory_detail(...)`. |
| `WorkerTimeoutError` | Batch worker exceeded `deploy_batch_timeout_seconds()` | Caught in `_quote_batch` → HTTP 504 `deploy_batch_timeout`. |
| Any other `WorkerError` | Batch worker supervision | Caught in `_quote_batch`, logged `deploy_quote_batch_failed` with the request id, HTTP 500 `deploy_internal_error` naming it. |
| Any other non-Haute `Exception` | Runtime scoring inside `/quote` (live path) or parent-side batch supervision in `_quote_batch` (typed execution and public-contract Haute errors are mapped to 499/507/422 above and never reach here) | Caught by the container's catch-all, logged by `_internal_error` as `deploy_quote_failed` (live) or `deploy_quote_batch_failed` (batch, after `BatchScorePlan.cleanup`) with the request id, returned as HTTP 500 with `error_code: "deploy_internal_error"`, a fixed message and the `request_id` the log line carries, never the exception's text. The MLflow `pyfunc` predict path has no equivalent catch-all. |

`build_and_push_image` and `deploy_to_mlflow` both stage in `owned_build_dir`, which removes
the build's own directory on *every* exception type (including
`KeyboardInterrupt`/`SystemExit`), not just `Exception` subclasses, the original exception
always re-propagating unchanged, and after a build that shipped, unless it was kept.

## Testing

Tests live in `tests/`, one or more files per concern, all using `pytest` with plain
function/class-based tests (no property-based testing in this component). Key files and
what they cover:

- **`test_release_record.py`** — a record of every step written and read back equal through
  `read_record` (the production step's receipt among them), its bytes canonical
  (keys sorted, compact, LF); each refusal of `read_record` naming the file: missing, not
  JSON, another `format`, each required field missing and of the wrong kind, an image not by
  digest, a short or upper-case commit, another target, another project's model, and every
  step's record given to every step that does not take it, worded by the step that writes the
  one taken; `passed` keeping the artefact and the commit and setting the writing job;
  `release_code` stable for one record, different for another CI job or another artefact,
  and unchanged by the code being written into the record; `ci_job` read from each
  provider's variables, and None outside CI.
- **`test_deploy_databricks_promotion.py`** (MLflow, the serving workspace and the registry
  workspace as stand-ins) — a staging deploy's result naming the version, its `id` and
  `metastore_id` as the registry workspace answers them, an empty one refused, and the
  deploy failing before the staging endpoint is pointed at the version when the serving
  workspace answers another identity for the same name and version number;
  `serves_record` refusing a missing endpoint, one updating, another version, two versions
  served, another model, a version whose `id` is no longer the record's, and a serving
  workspace resolving the recorded name and version to another identity than the registry's,
  each refused before any quote is scored; the production
  step refusing a record of another commit, a production endpoint Databricks is updating,
  and a version whose `id` or `metastore_id` is not the record's, each before any copy is
  made (the stand-in's copy never called); an identity that changes while the copy runs
  failing with the endpoint never updated; a copy the serving workspace resolves to another
  identity than the registry's refused with the endpoint never updated; two production runs
  of one record making two
  copies, each tagged and served with the serving settings its run held, a change to scale to
  zero between them reaching the endpoint; no call searching the production model's versions;
  a staging deploy tagging nothing but `haute_commit`; and the production step, with the
  endpoint serving a version whose `haute_commit` the record's commit comes after, refused
  before any copy is made, released when it serves the record's own commit, one before it,
  nothing, or a version with no tag.
- **`test_deploy_azure_container_apps.py`** (the host as a stand-in) — a staging deploy's
  result naming the app, the image by digest, its version and the revision it checked, a
  deploy that changed nothing naming the revision already running; `runs_record` refusing a
  later revision, an inactive or unprovisioned one, and one on another image;
  `revision_address` reading the recorded revision's own address and refusing one without,
  never answering the app's; the production step taking the record's image while staging
  runs another, refusing a record of another commit, and writing no tag but `RECORD_TAGS`;
  and the production step refused before the app changes when the app's recorded release is
  of a commit the record's commit comes before, released when it is the same commit, one
  before it, or no record.
- **`test_deploy_promotion.py`** — the dispatch each target's side stands in for
  (`staged_artefact`, `hold_staging`, `check_address`), and `not_behind` on a real
  repository: production running nothing, the record's own commit and an ancestor of it each
  released; a descendant of it refused naming both commits and the revert; a commit on a
  diverged history refused naming the tag to remove; a commit missing from a shallow clone of
  the latest commit refused saying to check out the whole history.
- **`test_deploy_mlflow_credentials.py`** — deploy's credential split: `MLFLOW_ENABLE_DB_SDK=true`, a missing MLflow pair (general pair only) and a conflicting `DATABRICKS_CONFIG_PROFILE` each raise `DeployError` naming the variable before any connectivity request, MLflow call or model log; the MLflow pair form sets `databricks` / `databricks-uc`, a profile URI sets `databricks://<profile>` / `databricks-uc://<profile>`, the serving client receives only the rating host and token, and `get_deploy_status` resolves the same destination before constructing its registry client.
- **`test_databricks_serving.py`** — the serving pair read and every missing one named, the client
  built from it alone (BUG-22); `wait_for_endpoint` returning once the version is served,
  waiting through an update or an old version, failing a failed or cancelled update with its
  state message and the last 40 lines of its build log (a log it cannot read named), timing out
  with the last state, and leaving a missing endpoint to its caller; the endpoint created or
  updated and waited for, one already updating refused; and the deploy refused before parsing
  when its credentials are missing, naming each.
- **`test_deploy_submodels.py`** — a pipeline whose response sits behind a submodel,
  deployed and scored from its bundle, answers with the submodel's columns (the pruned graph
  holding its nodes under runtime ids); the artefacts of two occurrences of one definition
  bundled and staged for MLflow as flat files, one per key, each holding its source's bytes;
  a response inside a submodel found; the scorer refusing a graph that still holds an
  occurrence, naming it. `test_load_file_deploy_preserves_logical_inputs` checks
  grouped and wrapped Load File owners and instances whose code reads logical names
  preserved by `input_mapping`, comparing deployed rows with the editor's rows.
- **`test_served_haute.py`** — a container image given a wheel only of a haute the index does not
  hold, the bytes a served model carries, and none for a release or an editable checkout
  (`test_container_smoke_script.py`: such a wheel copied into the build, installed by its
  digest, no release asked of the index); a released haute pinned, an editable one refused, one installed from
  Git repacked into a wheel with its package and metadata but not the installer's records,
  scripts (one recorded by an absolute path among them) or compiled files, a valid RECORD that
  keeps a path it has to quote whole, the same bytes every time, a recorded file missing
  refused, as are an install without a RECORD, a RECORD without METADATA and a WHEEL file naming
  no tag; several tags compressed into the wheel's name; the served environment's pins (that
  haute, `mlflow`, Polars).
- **`test_deploy.py`** — broad unit coverage
  across nearly every module: `TestPruner` (ancestor walking, `liveSwitch` collapsing, a
  switch the output does not reach or reaches only through a non-live branch never
  inspected, a reachable one without a `live` input refused by name),
  `TestBundler` (artefact discovery per node type, path resolution precedence),
  `TestResolveRegisteredModel`, `TestScorer`, `TestSchema`, `TestValidators`,
  `TestConfig`, MLflow helpers (`TestBuildUcModelName`, `TestBuildExperimentName`,
  `TestDatabricksTracking`, `TestServingEndpoint`, `TestModelsFromCode`,
  `TestHauteModel`).
- **`test_deploy_config.py`** — `DeployConfig.from_settings` behaviour, `effective_endpoint_name`,
  env-var override precedence and the boolean vocabulary (`ture` refused),
  TOML-schema-vs-dataclass-field sync (guards against a dataclass field silently missing
  from the TOML allowlist or vice versa), unknown-key rejection, every wrong-typed value
  (`port = "x"`, `serving_scale_to_zero = "yes"`, `[test_quotes] dir = 5` or `""`, a
  section that is not a table) refused naming its key, `validate_deploy` structural checks,
  `override()` semantics (an unknown key a `TypeError`), a resolution leaving the caller's
  config unchanged, the test quotes'
  folder (`tests/quotes` once it holds a JSON quote when `haute.toml` names no folder, a
  folder outside the project refused).
- **`test_deploy_config_and_bundle.py`** — `TestBaseImageMustBePinned` (every accepted/
  rejected base-image tag form) and `TestBundledPathsAreAbsolute` (a bundled path is
  resolved against the project, never the working directory, and is absolute in the
  manifest).
- **`test_deploy_path_anchoring.py`** — a project with its pipeline in `rating/` and a
  relative path present under both the project root and the pipeline folder. Every
  path-bearing node setting (found from the engine's `_RUNTIME_INPUTS`, so a new one with no
  case fails) names the project root's copy through the engine's canonical graph, the
  bundler, schema inference and scoring. `resolve_config` with differing copies refuses
  naming both files for each setting, and for a Data Input's Parquet file, CSV, folder and
  glob; with identical copies a Load File ships the file the preview read, asserted by
  content and by its score, and a Data Input is refused by the pipeline-folder rule naming
  its copy in the folder; a single Load File copy at the root and a single Data Input copy
  in the pipeline folder ship.
- **`test_path_anchoring_by_hand.py`** — no function outside `_path_resolution.py` joins a
  configured path onto the pipeline directory, passes a `prefer` to a call, or imports the
  module's private resolver, apart from a list naming each place and its reason (a node's
  config sidecar beside the pipeline and a SQLite URI among them); the list may only
  shrink. The scan finds the deploy rule this replaced in the code before the change.
- **`test_deploy_container.py`** — Docker availability check, `docker build`/`push`
  subprocess handling, git-SHA detection, platform-container service-update stub.
- **`test_container.py`** — base-image/model-name hardening; consecutive and concurrent
  builds from one checkout each shipping only their own artefacts, a failed build removing
  only its own directory (a user's file and another build's directory under `.haute_build`
  kept), a shipped build leaving nothing behind and staging under the project from another
  cwd; generation and import of the
  actual generated `app.py`; `/health` and `/quote` requests through FastAPI `TestClient`;
  admission, cancellation, memory and bounded-streaming error mappings; a 500 naming the
  request id its log line and `X-Request-ID` carry and not the exception's text (a path); body-limit env
  precedence and streamed-byte enforcement; JSON response truncation/envelope boundaries;
  NDJSON streaming; Dockerfile dependency pins and build-directory cleanup.
- **`test_deploy_project_modules.py`** — scores a pipeline whose preamble imports
  `utility` through the built container bundle and through a saved pyfunc model, each in a
  separate process after the project's `utility` directory is deleted. It also checks that
  a project module outside `utility`, imported from the preamble or from a `utility` file,
  is refused when the deploy is resolved, naming the module and file, that a pipeline without
  project modules bundles none, and that a served haute wheel is logged under the model's
  `code/`, the path its `conda.yaml` and `requirements.txt` require it by. For the packages
  the served code imports it checks that an import in the preamble, in a `utility` file and
  in a node's code each names its distribution; that the distribution is among the image's
  pins and a Databricks model's lock roots; that such a pipeline is served with a 200 by an
  app in which nothing outside the image's lock can be imported; that of the distributions
  sharing a namespace package the one holding the imported module is taken; and that a
  module no distribution provides and a distribution installed from a path are each refused
  by name, while a module that does not import is left to the dry run.
- **`test_deploy_lock.py`** — the resolver run through `tests/_fake_uv.py` (the suite-wide
  `_offline_dependency_resolver` fixture: an offline uv that pins each root, so no test reaches
  an index): resolved for Linux x86_64 from wheels with hashes whatever the host, constraints
  passed, an index credential never in the lock or its record, a closure without wheels and a
  host without uv refused; `HAUTE_SCORING_OMISSIONS` reviewed against haute's own
  requirements; the runtime check on a fake site-packages (a missing transitive dependency, an
  incompatible version, an unlocked extra distribution, haute lacking more than its
  omissions, a root's selected extras, the command's exit status).
- **`test_deploy_wheels.py`** (marker `index`, run by the dependencies workflow when the
  dependencies or the deploy runtime change, and weekly) — every profile locked against the
  real index with the real uv for Python 3.11, 3.12 and 3.13: the union of every root a
  scoring image may carry (Linux-only `uvloop` among the closure), and haute's own closure
  with the `databricks` extra.
- **`test_container_smoke_script.py`** — covers the container deployment seam (`prepare_build_directory` writing artefacts and handling custom wheel requirements), `build_and_push_image` build-directory cleanup on Docker failure, the end-to-end `--serve-check` uvicorn subprocess smoke, and the scoring runtime: the generated app scores the smoke example's golden request in a fresh interpreter in which every package haute's dependencies provide and the Dockerfile does not install is unimportable.
- **`test_deploy_batch_scoring.py`** — the multi-row path end to end: a one-row request
  launching no worker; a two-row request launching exactly one
  `haute-deploy-batch` worker with the budget's memory limit and
  `deploy_batch_timeout_seconds()`; the unchanged JSON envelope carrying the child's
  metrics and the NDJSON stream over every sunk row; every `failure_kind`, every worker
  memory/timeout/crash mapping, and every unpublishable success outcome — each asserting
  one parent admission release and a removed temp directory; the child in process
  (parquet written, row count, `admission.profile == "deploy_batch"`, result file removed
  and child admission released on each failure kind); two real spawns (a scored batch,
  and an unprovable group-by completing as `warned` /
  `full-width-conservative` under the worker's cap); and
  `infer_deploy_execution_policy` (ok record, translated warning for the capped worker,
  `DeployError` for the in-process runtime and for other rejections, one bundle-time
  release) plus the manifest and `/health` fields. `TestOutputSchemaConservativeFallback`
  covers the capped-worker fallback on a cache miss (a real spawn admitted as
  `DEPLOY_BATCH`, the schema read from the worker's parquet) and proves a provable graph still scores
  its dry-run row; `TestBatchCleanupFailsLoud` injects an `rmtree` failure for a
  successful batch, a handled child failure, a setup failure, and a direct
  `plan.cleanup()`; `TestFailClosedBatchEnforcement` covers the startup gate (warned
  policy refused under `best_effort`, accepted under `required`, provable policy always
  accepted) and the typed 507 `native_memory_cap_unavailable` a cap-less `required` host
  returns. `TestOutputSchemaConservativeFallback` covers the capped-worker schema
  fallback: a real spawn (nothing patched across the boundary) asserting exactly one
  `haute-deploy-batch` worker ran and the aggregated column's dtype came back, a provable
  graph spawning nothing, and both failure mappings (`WorkerMemoryLimitUnsupportedError`
  and a child `BatchScoreError`) surfacing as `DeployError`. `tests/test_deploy_resolve_config.py` adds the two `resolve_config`
  cache-miss regressions (container target bundles the warning, Databricks refuses).
- **`test_deploy_data_location.py`** — a project with its pipeline in `rating/`: a Parquet or
  CSV the quote output reads from the project's `data/` is refused naming the node, the
  path and the folder, and so is one reached through a link (a junction on Windows) inside
  the folder, as a file, a glob under the link, or a glob inside the folder whose match
  lies through it, while one read only off the path to the quote output (a
  dangling branch, or a source switch's non-live input) is not shipped; a snapshot
  preparation could only reuse (the file edited with no memory cap, or deleted) is refused;
  a direct Parquet folder ships read with its scan's own `hidden_file_prefix`; a node
  output cached for the pricing node under the editor's own identity (a seed plan for the
  output seeds from it) is neither bundled nor read, the deployment pricing from the
  shipped data; a CSV in the pipeline folder deploys from an empty cache and an edited one
  ships its new rows; a direct Parquet glob ships every file and a partitioned folder its
  partition column, each scored from the bundled artefacts.
- **`test_deploy_quote_input_left_out.py`** — what a Quote Input's quote may leave out, on
  a home quote with a buildings section, a contents section and the contents' items: the
  tables the pipeline receives hold a null for a left-out column and for each column of a
  left-out one-to-one section, and no rows for a left-out many-row section; the served
  app's `/quote` prices a quote with both sections, buildings alone, contents alone and no
  postcode, one at a time and as one batch, never refusing one; the Databricks model, saved
  from `_model_code.py` and served by MLflow's own scoring server, answers the same quotes
  sent as `inputs`, one at a time and as one batch (a section, and a whole number, that one
  quote leaves out and another gives), exactly as the container does, reads quotes that
  give no field as the container reads them, and refuses `dataframe_records`.
  `test_deploy_project_modules.py` scores a model saved by `_pyfunc_model_arguments` through
  that server, its signature one object per quote in and out. `test_run_parity.py` holds the
  dry run to the service for a left-out column and a left-out exposure, priced as an
  exposure of one.
- **`test_deploy_quote_input_tables.py`** — a deployed Quote Input with a quote table
  and a drivers table (BUG-31): each port receives its own table's rows and declared
  types and the answer equals the editor's for the same quotes; a quote that is not an
  object, a driver of the wrong shape, drivers given as one object or a scalar instead of
  a list, and a value of the wrong type are refused naming the table or column; an XML
  sample's single `<drivers>` element reaches the dry run as a list of one, the JSON shape
  a served request takes; drivers nested under their quote, a drivers aggregate joined back and
  a drivers' mean answer a batch quote by quote (BUG-38), each quote as alone, where one
  frame would give each quote the drivers' mean over both, two quotes sharing a key each
  other's drivers, and a key a node's own column step rewrites the other quote's
  drivers; the dry run reads the sample's first quote into the tables; `/quote` answers
  one quote, three, and two sharing a key, each with its own drivers, through the
  tables, and refuses a misfit with `api_input_schema_invalid`; a single quote and a batch
  answered as JSON and as NDJSON give the same rows (a null premium's pricing object and a
  driverless quote's drivers left out, a date as ISO text); a body that is not UTF-8
  answers 422 `invalid_json`; the Databricks model
  hands the input the records.
- **`test_json_values.py`** — `json_value`'s rule for each Workbench column type: the
  values a type holds exactly and those it refuses (a fraction or numeric text for an
  integer, one outside Int64's range, a boolean for a number, an integer Float64 cannot
  hold exactly, a number for text, a number or text for a boolean, a malformed or
  impossible date, a date-time for a date), a null of every type, and a dtype no Workbench
  column has refused as a TypeError, whether the value is null or not.
- **`test_deploy_request_rows.py`** — the proof and its enforcement (PL2-04): ordered left
  joins against a bundled lookup with unique keys and no `validate`, an Edge Join and a
  Join step, answer a multi-quote request in request order through `score_graph`, the
  batch worker in process and the Databricks model; resolution refuses, naming the lookup,
  the join and the key, a lookup holding a key twice, one whose keys repeat only after its
  post-load code, and a cross join's side holding two rows, and a direct Parquet lookup
  replaced after resolution fails `write_bundle` and the MLflow staging copy naming it; the
  proof refuses, naming node and operation, a sort, an unordered join, a join whose other
  side is not proven unique (with no `validate`, `validate="1:m"` and `"m:m"`), an inner
  join, a filter, an unpivot, a non-row-local expression, a select reading no column (whose
  three quotes are then priced alone, three premiums), a Scenario Expander, an online or
  MLflow-sourced Optimiser Apply, a submodel placeholder and a Quote Input's other table
  answering at the top level, collecting every refusal; requests `A, B` against a lookup holding `A` twice are refused
  at build though the count would match; a join of two parts of the request is refused
  whatever it declares, where a key-shifting branch answers quote 2 with quote 1's row
  through a passing `m:1`; a Constant passes through a cross join; a deployment the
  proof does not cover answers a batch quote by quote, in process, through the batch
  worker and through the Databricks model, each answer the quote's alone (one frame would
  answer a sort's in rate order), a quote giving no row fails the batch with the 422
  `quote_answer_rows` payload naming its place, a quote-by-quote batch is never one lazy
  plan, its test quotes are scored one request each, and its refusals are recorded in the
  manifest and on `/health`; two identical quotes to a covered deployment are answered
  with a row each, in process and through the batch worker (BUG-39); a covered
  deployment whose answer has another row count fails the request with both counts; the
  manifest record reads back strictly.
- **`test_deploy_contract_integrity.py`** — static-data-source schema drift detection,
  `validate_deploy` failing on bad test quotes, feature-contract bundling end-to-end, a
  snapshot lease failing for another reason than a missing snapshot keeping its own type
  and a refused Data Input configuration named.
- **`test_deploy_dispatch.py`** — `_dispatch_resolved` routing for every target family
  (Databricks, container, platform-container, planned/`NotImplementedError`,
  unknown/`ValueError`) and `DeployResult` field population.
- **`test_deploy_expected_output_validation.py`** — canonical test-quote envelope parsing,
  every row of a file that misses columns named in one report with each file read once,
  tolerance comparison (numeric, boolean, Decimal,
  large-integer zero-tolerance), missing-expected-column and row-count-mismatch failure
  modes, malformed golden-row rejection, and end-to-end `validate_deploy` blocking on drift.
- **`test_scoring_metamorphic_properties.py`** — generated metamorphic relations for
  row-independent scoring (ENG-T11): over generated 1..8-row frames (float or null `x`, a
  label) and a small list of row-independent transforms, `score_graph` on a permuted frame
  equals the unpermuted result permuted the same way; the editor preview (`execute_graph`)
  and `score_graph` agree row-for-row and each derived column equals a plain-Python oracle
  computed from the input value; a cold and a warm `execute_graph` of the same graph agree,
  the warm run is proven to be a preview-cache hit (the cache's `get` is spied), and a code
  edit is computed afresh against the new transform's oracle. The `hypothesis.find`
  negative control shows an order-sensitive `cum_sum` transform breaking the permutation
  relation, which is why the property domain excludes order-sensitive operations.
- **`test_deploy_identity_parity.py`** — `artifact_identity_fingerprint` determinism, the
  output-schema cache folding artefact identity into its key, two pipelines alternating each
  reusing its own entry while a changed input misses, a resolution from another cwd writing
  the cache atomically under the project and nowhere else, the deliberate
  `modelScore`-passthrough-rejection behaviour, artefact threading through
  `score_test_quotes`.
- **`test_deploy_model_schema.py`**, **`test_deploy_score_graph.py`**, **`test_deploy_score_graph_artifacts.py`**, **`test_deploy_resolve_config.py`**, **`test_deploy_mlflow_packaging.py`**, **`test_deploy_impact_report.py`** and **`test_deploy_validation.py`** — `HauteModel.load_context`/`predict`,
  `infer_input_schema`/`infer_output_schema` (including cache hit/miss), `score_graph`
  reading a request's records into the Quote Input's tables and refusing an input node
  that takes no request, `output_fields` narrowing, static-data-source/external-file/
  optimiser-apply/model-score artefact remapping (each as its own large test class,
  `TestScoreGraphModelScoreRemap` being the biggest), missing-output and bad-input
  error paths, temp-file cleanup, `.env` loading, `resolve_config` edge cases (the one
  refusal of a pipeline with no request input leading to its response: a sole Data Input,
  two Data Inputs and a Constant alone, in the same words),
  `get_deploy_status`, the quotes MLflow hands `predict` as the Workbench Input reads them,
  conda-env building, Databricks connectivity
  checks, and, in `test_deploy_impact_report.py`, the full `src/haute/deploy/_impact.py` surface — batched scoring,
  `ColumnStats`/`SegmentRow`/report building, terminal/Markdown formatting — plus the
  `TestBugB4PrunerUsesOriginalEdges` and `TestBugB10LexicographicVersionComparison`
  regression classes.
- **`test_impact.py`** — dedicated impact arithmetic, prediction-envelope
  normalization, alignment refusals (a missing middle prediction, a short and a long batch with
  matching totals, a scalar for a multi-quote batch, either side short in `build_report`), the
  typed endpoint errors naming the address, quotes priced from zero counted and left out of the
  percent figures, a segment's mean and a total, and both reports printing them, segment selection, and
  terminal/Markdown report formatting.
- **`test_deploy.py`**, **`test_deploy_validators.py`** — targeted
  gap-filling for branches not hit by the main suites (progress callbacks, artefact copy,
  version selection, the MLflow deploy's own build directory removed on failure and after
  shipping unless kept; unparseable test-quote files,
  guard clauses in `score_test_quotes`); `test_deploy_validators.py` also holds the
  workbench form check: a form that fits the pipeline passes, a connection out of a
  Workbench Input or into a Workbench Output on a table the form does not have is named
  (`connection_errors`), a table whose own column takes an identity name and a form naming
  a column its schema does not hold are reported, and a pipeline without a Workbench node
  reads no form. `tests/test_workbench_nodes.py` covers resolution's read: the bundle
  carrying the form's tables and no sample, and a form folder that does not exist or a file
  in it that is not JSON refused before anything is built.
- **`test_deploy_scorer_artifact_cache.py`** — `StatGatedCache` behaviour specific to
  deploy: model loaded once per artefact across repeated scoring calls, cache
  invalidation on stat-gate (mtime/size) change, deploy artefact-path fingerprint
  determinism, byte-for-byte response equality across cache hits, and one load of a bundled
  CatBoost model with its contract in a whole `resolve_config`.
- **`test_mlflow_registered_alias.py`** (deploy part) — a registered model deployed by
  alias: the bundle records the alias's version and run, and resolution ships the graph
  naming the downloaded file while the parsed graph keeps the pipeline file's config, the
  shipped graph scoring the bundled model.
- **`test_deploy_scorer.py`** — canonical dtype mapping, runtime-vs-training
  contract matching (`_assert_runtime_contract_matches`), contract-only (no model
  artefact) scoring rejection, static-data-source remap edge cases, and the scorer's
  refusal, by name, of an input node that takes no request (a Data Input, and a Quote
  Input with no file chosen).
- **`test_deploy_utils.py`** — `get_user`/`get_haute_version` fallback behaviour,
  `build_manifest` field population, and a Workbench Input's sample left out of the
  shipped graph, a submodel's too, while the validated graph keeps it.
- **`test_cli_deploy.py`** — thin CLI-boundary tests (`TestDeploy`) — the deploy command
  wiring itself is specced in [cli](../cli/high-level.md), but this file exercises the
  handoff into `haute.deploy`'s public functions.
- **`_deploy_helpers.py`** — shared test fixtures/builders (not itself a test file) used
  across the above.

**Strategy**: overwhelmingly unit tests against the deploy module functions directly, with
real (small, synthetic) `PipelineGraph` objects and temp-directory artefacts rather than
mocked graph structures — `_scorer.py`'s tests in particular build real pruned graphs and
assert on actual scored output, since the scoring correctness is the component's core
risk surface. Docker subprocess/helpers and Databricks SDK calls are patched or faked
rather than requiring a live daemon or workspace. No dedicated integration test spins up a real container or a real
Databricks endpoint — the seam between "manifest + artefacts are correct" and "the
generated container actually serves them correctly" is not exercised end-to-end in this
suite.

**Known gaps**: the build-and-push platform targets (`aws-ecs`, `gcp-run`) have no
service-update path to test; their tests cover the registry requirement, the push and the
manual-update report. `azure-container-apps`' update is tested against a stand-in of the
host (`test_deploy_azure_container_apps.py`) and was rehearsed on Azure through the rig. Generated `app.py` is
imported and exercised in-process through `TestClient`; the weekly container-smoke lane
builds the real image (its runtime check included), builds it again from the same bundle and
compares the installed runtime, serves it, and installs the Databricks model's locked
environment with pip into a fresh virtual environment, runs `pip check`, compares the
installed versions with the lock and scores the golden request through the loaded model
(`scripts/pyfunc_smoke.py`). No test contacts a real registry or Databricks workspace, or
verifies a cloud service update.

## Canonical-only scoring inputs

Under the [canonical-only format policy](../README.md#canonical-only-format-policy),
generated deployment pruning and scoring bind inputs exclusively through the current named input
handle contract. There is no positional-first-input or bare-frame fallback. Deployment tests use
the same canonical handles produced by current graph/code generation.
