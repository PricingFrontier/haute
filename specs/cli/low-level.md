# CLI — Low-Level Specification

## Module map

| File | Responsibility |
|---|---|
| `src/haute/__main__.py` | Package-module entry point; imports and invokes the canonical `haute.cli:cli` group for `python -m haute`. |
| `src/haute/cli/__init__.py` | Builds the Click command group (`cli`, a `HauteGroup`, the command line's one edge for failures: whatever a command raises past Click's own errors and its aborts ends in `answer_command_failure`'s one line and exit 1; `OutputClosed` ends it saying nothing, exit 1, and the command's last lines are flushed inside the edge, so the interpreter's own flush at exit has nothing left to fail on), registers all thirteen commands and command groups, exposes `--version`; the group's callback sets the process's output streams through `utf8_output` and then `guard_closed_readers` before any command prints. Its first import is the Polars startup module below, before anything imports Polars. |
| `src/haute/cli/_polars_startup.py` | Applies Haute's Polars settings (spilling off, its folder in the working directory's `.haute_cache/polars-spill`, unknown extension columns as storage; [execution engine](../execution-engine/low-level.md)) and reaps ended processes' spill folders; `SPILL_ROOT` and `POLARS_SETTINGS`, which `haute serve` logs. |
| `src/haute/cli/_helpers.py` | Cross-command utilities: `HauteCommand` (every command, built with its `need`, a `ProjectNeed`; `invoke` installs what `project_for` finds from the shell's folder and parses its settings once), `HauteCommandGroup` (the `ci` and `app` groups), `pipeline_file_project`, `command_settings` and `require_command_settings` (the command's project's settings, read now), `resolve_model_name` (from the parsed settings), `_open_browser`, `_node_env`, `_npm`, `_find_frontend_dir`, the `TransportInfo`/`resolve_transport` transport-dispatch helper, the shared `ENDPOINT_SUFFIX_HELP` string, `EXPECTED_FAILURES`, the failures a command reports in their own words (Haute's own errors, value errors and OS errors), and `answer_command_failure`, which ends a command on a failure in one line and exit 1: a failure `haute._failure_answers.classify_failure` names in its words, an expected one in its own, anything else as an incident whose traceback `_write_incident` writes to `.haute/incidents/<id>.txt` (`INCIDENTS_FOLDER`), or `incidents/` in Haute's temporary folder (`src/haute/_temp_folder.py::haute_temp_root`) outside a project, saying where, and printing it instead when the record cannot be written. `staged_check(deploy_config, staged, check)`, what `--staged` gives a check: the record it takes (`_release_record.read_record`, the deploy's for the smoke test, the smoke test's for the impact analysis), staging held to it (`_promotion.hold_staging`) and the address to score it at (`_promotion.check_address`); and `check_passed(deploy_config, record, check, path)`, staging held to the record again once scoring ends and only then the check's record written to *path* (`_release_record.passed`, `write_record`); each refusal is exit 1 in its words, and nothing is written when a check fails. `--record` without `--staged` is a usage error, and `--staged` for a target outside `PROMOTING_TARGETS` exits 1 naming them. |
| `src/haute/cli/_output.py` | `utf8_output`: the process's own stdout and stderr, when not UTF-8, written in UTF-8, or, when PYTHONIOENCODING chose the encoding or the stream is a terminal, kept with a mark it cannot hold replaced; a stream a caller put in the process's place left alone. `guard_closed_readers`: each of the process's own streams that is not a terminal replaced by a `_ReaderGuard` over the same buffer (its encoding, errors and buffering kept, `\n` written `\r\n` on Windows alone, as Python opens them), whose `write` and `flush` raise `OutputClosed`, a base exception as a keyboard interrupt is, when the reader has gone (a broken pipe, or on Windows the invalid-argument error a closed pipe gives) after pointing the descriptor at the null device, and re-raise any other OS error. |
| `src/haute/cli/_init_cmd.py` | `haute init` — project scaffolding, or an existing project set up again (a workbench project given no starter test quote, an automated one its example in tests/quotes, each starter file written only where none is there and none on a re-run): `InitConfig`, the questions (`_answers`, which takes each answer its flags give and, through `_pick`, asks a numbered list for the rest while `InitConfig.interactive` says the command runs at a terminal, `_at_terminal`, each question's default from `_Defaults`, a new project's `NEW_PROJECT_DEFAULTS` or the project's current answers, `_current_answers`; without one a question with a default takes it and one without, the workbench's database and sign-in on a new project, is a usage error naming its flag, as is a flag of the other kind of project; the sign-in asked only when `connections.toml` is to be written, `_writes_connections`; the answers as `_Answers`), `handle_init`, TOML-aware `pyproject.toml` dependency injection (`_haute_dependency_text`, the text, written once by `_ensure_haute_dependency`; and the extras a workbench needs added to a `haute` requirement already listed) with, when the CI files it writes run the lock check (`[ci] requirements_lock`), every haute requirement readied for it in the same write by `haute._ci_update.raised_haute_requirement` (`_readied_for_ci_lock`, each `HauteRequirementError` a Click error said of this Haute and `haute init`), CI-provider file generation (`haute._scaffold.ci_files` for an automated project, `haute._scaffold.workbench_ci_files` for a workbench one, written by `write_generated_files`, which `haute ci update` shares) and `FileReport`, the one record of what a re-run or `haute ci update` wrote, checked, removed or installed, which both print and capture from (`file_state` reading written, updated or unchanged), and pruning (`remove_stale_ci_files`, every file Haute generates that the set written does not hold), a workbench project's `haute.toml` (`haute._scaffold.workbench_haute_toml`), form (written only when absent) and `connections.toml` (written when absent or when the `dev`, `staging` or `prod` connection in it is on another database than the one answered, SQLite included, since the quote store refuses a connection of another provider than its environment's, and only to an ordinary file's path, `_root_file_problem`; a `connections.toml` already there read first, `ConnectionsError` refused before anything is written) ([workbench](../workbench/low-level.md)) and `.env.example` (`haute._scaffold.app_env_example`), and next steps that start the editor through the project's environment (`uv run haute serve`: the venv is not activated after `uv sync`) and name the CI secrets the first deploy or publication needs (`ci_secret_names`, of the target or of the app's host), with `haute ci secrets` on GitHub. |
| `src/haute/cli/_run.py` | `haute run` — `RunConfig` (`pipeline_file`, `node`, `source`, `rows`), `handle_run`: parses a pipeline, walks it lazily to its output node or `--node` (`execution.execute_lazy_graph`, under the lazy-sink profile), prints each walked node's plan width and collects only the target's output; a pipeline with a Workbench node is given its tables from the form folder of the project the file is in (`haute._workbench_nodes.with_form_tables`), a form that cannot be read reported as "Error reading the workbench's form: ...". |
| `src/haute/cli/_lint.py` | `haute lint` — `LintConfig`, `handle_lint`: the editor document's diagnostics, the editor's save-time validation (`SavePipelineService.validate_graph`) and structural checks of the flattened graph, without execution. |
| `src/haute/cli/_train.py` | `haute train` — `TrainConfig`, `handle_train`, loads a training script as a module, runs its `job`, prints a live progress bar. |
| `src/haute/cli/_serve.py` | `haute serve` — `ServeConfig`, `handle_serve`, host-safety checks, working-directory/editable-checkout frontend selection, dev/prod mode dispatch, Vite and uvicorn launch/cleanup. |
| `src/haute/cli/_deploy.py` | `haute deploy` — `DeployCliConfig`, `handle_deploy`, the workbench refusal, CI-gate check, resolve → validate-and-score-once → render quote results → deploy pipeline. |
| `src/haute/_ci_update.py` | The files `haute ci update` writes, shared with the editor's offer to have CI make the package lock (`haute._ci_lock_offer`), so both write one set, and the one preparation of the haute requirement CI's lock check installs, which `haute init` makes too (second branch review P05-3: only the offer made it, so the other two wrote lint jobs running `haute ci lock` over an older Haute the requirement allowed). `ci_update(project_dir, deploy_config, *, requirements_lock=None)`: a `CiUpdate` of `generated` (the provider's CI files, a workbench project's `workbench_ci_files` for its `[workbench.app] host` or an automated project's `ci_files` for its `[deploy] target`) and `files` (those, `.env.example`, `.python-version` with the project's Python for a project that has none, and `pyproject.toml` when its haute requirement is raised), with `haute_requirement` the requirement written when it was raised, else None; *requirements_lock* overrides `[ci] requirements_lock` when given. With it on and CI files to write, `pyproject.toml` is read and readied by `raised_haute_requirement(project_dir, pyproject_text)`: a `RaisedHaute` of the new text and the requirements raised (joined by `; `), or None when none needs raising, the file then left byte for byte. A requirement needs raising when its specifier does not contain the running Haute (`haute.__version__`, read when called) or when `uv.lock` locks an older one (`_locked_haute`: every `[[package]]` named `haute`, one per fork of a lock split by markers; none for no lock, no Haute in it or a lock that does not read, which CI locks again anyway); then every haute requirement in `[project].dependencies` (each one a project splits by markers) is raised by `raised_lower_bound` to `>=` the running version, through tomlkit, its lower bound alone: a `>=` or `>` gives way to it, as does a pin or a compatible release that excludes the running version, and an upper bound, an exclusion, the extras and the markers are kept. Its refusals are a `HauteRequirementError`, a `CiUpdateError` whose kind and facts `said(haute=..., then=...)` words for each caller's Haute and what the caller does next, its own message being `haute ci update`'s: a `pyproject.toml` that does not read, no haute requirement, one taken from a link or from a `[tool.uv.sources]` entry that is more than a package index (`_from_an_index`: only `index`, `marker`, `extra`, `group`); then, for a development or local build of Haute, a requirement that needs raising, since no package index serves that build (decided before any comparison of versions, so the `0.0.0-dev` of a checkout without metadata is never told a release is newer; one that needs none is left, so a checkout's own Haute still writes the files); otherwise a locked Haute newer than the running one, a lower bound above it (a newer Haute asked for), and a requirement whose other clauses still exclude it. Every other refusal `haute ci update` makes before writing is a `CiUpdateError` in the same words: a workbench configuration that cannot be read, `[ci.staging] endpoint_suffix`, `[ci.production] environment`, `[ci] runner`, `[ci] service_connection` and `[ci.dev] service_connection` (`<key> in haute.toml <problem>.`), the project's Python, an unknown provider, and a `connections.toml` that cannot be read. `stale_ci_files(project_dir, keep)` lists each of `GENERATED_CI_FILES` Haute wrote (`is_haute_ci_file`) that *keep* does not hold; `remove_stale_ci_files(project_dir, keep)` removes them, and `.github` and its folders when no GitHub file is kept and they are left empty, returning those removed. |
| `src/haute/_ci_run.py` | `check_run(environ, get)`, the history `haute ci check-run` reads: on GitHub Actions (GITHUB_ACTIONS), through GITHUB_API_URL for GITHUB_REPOSITORY and GITHUB_RUN_ID with GITHUB_TOKEN, the jobs of every earlier attempt of the run (`actions/runs/{id}/attempts/{n}/jobs` for each `n` below GITHUB_RUN_ATTEMPT, every page) read, refusing when the job named `STAGING_JOB_NAME` (`haute._scaffold`, the name the generated job carries) has a step named `PUBLISH_STEP_NAME` that was reached: it passes only a step not reached, `status` `queued` with no `conclusion`, or `status` `completed` with `conclusion` `skipped`, and refuses every other status and conclusion (one that succeeded, failed, was cancelled or is running may have published); and then the run's artifacts named checked-release listed, passing only on a total_count of 0; on Azure DevOps (TF_BUILD), through SYSTEM_COLLECTIONURI and SYSTEM_TEAMPROJECTID for BUILD_BUILDID with SYSTEM_ACCESSTOKEN, the build's timeline read (`_apis/build/builds/{id}/timeline`), the Job record named `STAGING_JOB_NAME` found and each of its previousAttempts read as the timeline it names (`.../timeline/{timelineId}`), refusing when a Task record under that attempt's job (parentId its recordId) named `PUBLISH_STEP_NAME` was reached: it passes only a task not reached, `state` `pending` with no `result`, or `state` `completed` with `result` `skipped` (the agent completes a task it skips), and refuses every other state and result; a staging job record missing refused; then the artifact checked-release looked up, passing only on a 404 whose typeKey is ArtifactNotFoundException; every other answer, a missing variable, an error or a timeout (`_TIMEOUT_SECONDS`) exits 1 in its words, an artifact found saying to start a new run; on GitLab (GITLAB_CI) and anywhere else it exits 1 naming the two providers and, on GitLab, the release code. `Get`, the HTTP function it is given (`http_get`, urllib with no redirect followed, so the token never leaves the provider's address; any status answered, a 404's body among them), `CheckRunError` for every refusal, `ALREADY_CHECKED` its words for a run that published, and `_TIMEOUT_SECONDS`. Each variable it reads into an address is held to its shape (a repository, a run's or a build's digits, a project's and a timeline's GUID, an https address), a token with a space or a control character refused without being shown, and the provider found by `_release_record.ci_job`. |
| `src/haute/cli/_ci.py` | `haute ci` — the `ci` group. `secrets`: `CiSecretsConfig` and `handle_ci_secrets`, which sets every one of the project's CI secrets (`haute._scaffold.project_ci_secrets`: the secrets of its CI credentials, a workbench project's `[workbench.app] host`, else the deploy target, with the dev stage's while a workbench project has a dev app), on GitHub from `.env`, else the environment, through `haute._ci_secrets` (each value refused unset or still `.env.example`'s placeholder, each Databricks pair checked unless `--no-verify`), printing where each came from; `--check` compares the repository's list; another provider is given the names and its guide, and a project with none is told so, an Azure DevOps project that signs in to Azure naming `[ci] service_connection`. Each of that module's failures is a Click error with its message. `update`: `handle_ci_update`, which writes the files `haute._ci_update.ci_update` gives for `[ci] provider` (each `CiUpdateError` a Click error in its words, before anything is written): a workbench project's for its `[workbench.app] host`, an automated project's for its `[deploy] target`, with the project's Python, `[ci] runner` and service connections, and `.env.example`, through a `FileReport` (`_init_cmd.py`), `pyproject.toml` among them when its haute requirement was raised for the lock check, which it then names, removing every other CI file Haute wrote (`remove_stale_ci_files`). `registry-host`: `handle_ci_registry_host`, which prints the host `docker login` takes for `[deploy.container] registry`, for the login step of a container target's generated deploy jobs and of a workbench project's publish job. `check-run`: `handle_ci_check_run`, which runs `_ci_run.check_run` (its own row) with this process's environment and the real request, printing its pass line or exiting 1 in its words. `release-tag`: `handle_ci_release_tag`, which prints the record's release tag (`release_tag`) for RECORD, read with `read_record(written_by="released")`, the production step's record alone, or, without one, `deploy/` and the short commit checked out (`haute.deploy._utils.checked_out_commit`), exit 1 when git names none. |
| `src/haute/_ci_secrets.py` | The deploy's CI secrets on GitHub, for `haute ci secrets` and the editor's Push. `CiSecretsError` (a step that could not be taken; its message says why and never holds a value) and its `DatabricksRefusedError`. The GitHub CLI's subprocess chokepoint: `resolve_gh` (`gh` on the search path) and `run_gh` (prompts disabled, `GH_TIMEOUT_SECONDS`, UTF-8 pinned, a failure raised with `gh`'s own message, known values redacted), under `github_secret_names` (`gh secret list`) and `set_github_secret` (`gh secret set NAME`, the value on standard input), each on the repository `--repo` names, else the one `gh` resolves from the project's remotes. `secret_values` (`.env`, else the environment, and where each came from), `usable_secret_values` (unset and placeholder values refused, `env_example_placeholders`) and `verify_databricks` (each pair through `haute.deploy._databricks_serving.workspace_user`). `github_repository`, the `OWNER/REPO` a `github.com` remote URL names. The Push's step: `RemoteSecrets` and `remote_secrets` (the secrets of the project's CI credentials, `project_ci_secrets`, the dev stage's among them while a workbench project has a dev app, on one remote's repository, or none where they do not apply), `push_with_ci_secrets` (`POST /api/git/push`) and `set_missing_ci_secrets` (`POST /api/git/ci-secrets`), whose outcome is a `GitCiSecrets`. |
| `src/haute/_ci_pipeline.py` | The Azure DevOps pipeline of a project's `azure-pipelines.yml` and the build validation policy that runs it on pull requests, for the editor's Push. `CiPipelineError` (a step that could not be taken; its message says why and never holds the token). `azure_repository`, the `AzureRepository` an Azure Repos remote URL names. The Azure CLI's subprocess chokepoint: `resolve_az` (`az` on the search path) and `access_token` (`az account get-access-token` for Azure DevOps' resource, fixed arguments, run through `haute._process_tree.run_process_tree` so every process `az` starts ends with it at `AZ_TIMEOUT_SECONDS`, its output read as UTF-8, a failure raised with `az`'s own message). Azure DevOps' REST API under `_ask` (the token as a bearer to `dev.azure.com` alone, no redirect followed, `API_TIMEOUT_SECONDS`, a refusal raised with its status and Azure DevOps' own message, the token redacted) and `_every` (a listing read to its last page). The analyst's sign-in ([git-integration](../git-integration/low-level.md), Signing in to Azure DevOps' pipelines): `as_the_analyst`, which asks under the one the Git panel made in the browser and then the Azure CLI's, `NotSignedInError` where Azure DevOps takes neither, `sign_in_offered` and `sign_in_to_pipelines`, the panel's offer and its Sign in. The Push's step: `RemotePipeline` and `remote_pipeline` (the pipeline a Push that landed one commit on one remote needs, or none where none applies) and `pipeline_after_push`, whose outcome is a `GitCiPipeline`. |
| `src/haute/cli/_app.py` | `haute app` — the `app` group and its `build`, `rollout`, `impact` and `serve` commands: `AppImpactConfig` (`sample`) and `handle_app_impact` (the staging and production apps compared through `src/haute/_workbench_impact.py::impact`, its steps said as they are taken, the report written as `src/haute/_workbench_impact.py::render_report` renders it, to impact_report.md, on every run past the refusals before a host is reached, a run that stopped or a quote staging failed on a Click error after it, as is any refusal); `AppRolloutConfig` (`environment`, `image`, `source`, one of the last two) and `handle_app_rollout` (the environment's Container App rolled to the image and checked through `src/haute/_workbench_rollout.py::rollout`, its steps said as they are taken, the release id printed last, a closed store or any refusal a Click error); `AppBuildConfig` and `handle_app_build` (the working directory's release through `build_release` into the directory given, `RELEASE_DIR` by default, a line printed for each test quote that did not stay unchanged and `src/haute/_workbench_test_quotes.py::render_test_quotes_report` written to test_quotes_report.md in the working directory once the test quotes were checked, the build passing or failing, and with `--image` its image through `build_image`, or with `--push` its image built and pushed through `push_image` as `image_reference` names it, the reference by digest printed last), `AppServeConfig` (with `reader`, `--reader`) and `handle_app_serve` (the git identity from `get_identity`, refused without one; the store of `SERVE_ENVIRONMENT`, `dev`, resolved before anything is built through `src/haute/_quote_store/_environment.py::connected_store` from the project's `[workbench.store]` and `connections.toml` with `src/haute/_connections.py::project_environ`, a project that does not place it refused naming what to set; the release built into `RELEASE_DIR` without the deploy's checks (`build_release(..., checks=False)`: no dry run, no test quote priced); then `create_app` with that identity as its local principal and that store, each use of the store refused by the app's gate while the tables it uses in dev do not fit the release's form, a reader with `--reader`, served by `uvicorn` on `SERVE_HOST` alone, naming where its quotes are kept by the store's named_by); any fault Haute or SQLAlchemy names (a release, a project or a store that is not as the command needs it) said as a Click error through `_said`, never a traceback, and a note when `[workbench.app] host` is unset. |
| `src/haute/cli/_smoke.py` | `haute smoke` — `SmokeConfig`, `handle_smoke`, waits for a Databricks endpoint through the serving pair's client (`haute.deploy._databricks_serving`), then sends each test quote an endpoint prices to a live endpoint (Databricks or HTTP), an MTA or a cancellation left out and counted, as a request of its own through `_smoke_files`, which reports each file from `price_test_quotes_live`. On an HTTP target `_other_build` first holds the commit the service's `/health` names to the checkout's (`haute.deploy._utils.checked_out_commit`). With `--staged RECORD`, the staging deploy's record, it scores staging at `_helpers.staged_check`'s address (an Azure app's recorded revision's own address, never the app's) in place of the endpoint the settings name, and with `--record FILE` writes the smoke test's record once every quote passed and staging still serves the record's artefact (`_helpers.check_passed`). Without `--staged` it scores as before and writes nothing. |
| `src/haute/cli/_status.py` | `haute status` — `StatusConfig`, `handle_status`, MLflow Model Registry lookup. |
| `src/haute/cli/_impact.py` | `haute impact` — `ImpactConfig`, `handle_impact`, staging-vs-production comparison report on `_impact_records` (the `[safety]` portfolio sample, else the test quotes); `_impact_databricks` (the serving pair's client)/`_impact_http` transport backends; with `--staged RECORD`, the smoke test's record and no other, staging scored at `_helpers.staged_check`'s address, an impact dataset of no rows refused before any request, and, once the report is written, `_helpers.check_passed` writing the impact analysis's record to `--record FILE` with its release code, which heads the report and is the last line it prints, exiting 1 when staging changed meanwhile. |
| `src/haute/cli/_gpu_setup.py` | `haute gpu-setup` — `GpuSetupConfig`, `handle_gpu_setup`, swaps `xgboost-cpu` for XGBoost's CUDA build (or back) in the running interpreter and verifies it in a fresh process. |

## Key types and data structures

Every command uses a plain mutable `@dataclass` as a configuration value bag consumed by a
`handle_*` function.

- `InitConfig(target, ci, workbench=False, host=None, store=None, sign_in=None, interactive=False)` — `_init_cmd.py`; `target`, `ci` and `workbench` are None when their flags were not given, which asks at a terminal and takes the default without one.
- `CiSecretsConfig(check_only, verify)` — `_ci.py`.
- `CiReleaseTagConfig(record)` — `_ci.py`.
- `RunConfig(pipeline_file: Path)` — `_run.py`.
- `LintConfig(pipeline_file: Path)` — `_lint.py`.
- `TrainConfig(training_script: Path)` — `_train.py`.
- `ServeConfig(port, no_browser, project_root, host="localhost")` — `_serve.py`. `project_root`
  is the project `serve` resolved; `handle_serve` passes it to the app factory in
  `HAUTE_PROJECT_ROOT`. The `host` default is on the
  dataclass itself (not just the Click option) so every non-CLI caller inherits the loopback-safe
  default too. The browser-facing default deliberately uses the hostname rather than a numeric
  loopback address because the local HttpOnly session-cookie flow must work in ordinary browsers
  with a bare `haute serve`.
- `DeployCliConfig(pipeline_file, model_name, endpoint_suffix, dry_run)` — `_deploy.py`. Distinct
  from `haute.deploy._config.DeployConfig`, which is the fully-resolved deploy configuration built
  from this plus `haute.toml`.
- `SmokeConfig(endpoint_suffix: str | None, staged: Path | None, record: Path | None)` — `_smoke.py`.
- `StatusConfig(model_name)` — `_status.py`.
- `ImpactConfig(endpoint_suffix, sample, batch_size, staged, record)` — `src/haute/cli/_impact.py`.
- `GpuSetupConfig(check_only, to_cpu, assume_yes)` — `_gpu_setup.py`.

Other notable types:
- `TransportInfo` (`src/haute/cli/_helpers.py`) — `__slots__`-based result of `resolve_transport(config)`. Fields:
  `kind` (`"databricks" | "http"`), `staging_url`, `prod_url`. `smoke` and `impact`
  both switch on `.kind` to pick a backend. A container-based target without
  `[ci.staging] endpoint_url` raises `click.ClickException` naming the setting (exit 1).
  An `azure-container-apps` project's addresses are read from Azure instead
  (`haute.deploy._azure_container_apps.app_address`), staging's always and production's
  unless `resolve_transport` is called with `production=False`, as `smoke` calls it; an
  `endpoint_url` set for that target in either table is refused naming the setting.
- `_Closable` (`_serve.py`) — a `typing.Protocol` describing the socket-like object the TCP
  readiness probe needs (`close()` only), used to type `_wait_for_tcp_ready`'s injectable `connect`
  callable for testability.
- `RemoteSecrets(project_dir, target, repository, names)` (`src/haute/_ci_secrets.py`) — a frozen
  dataclass: the deploy's secret names on one remote's GitHub repository (`OWNER/REPO`).
- `GitCiSecrets` (`src/haute/schemas.py`) — what a Push or Set from .env found:
  `repository`; `state`, one of `ready` (the repository has every one of the deploy's
  secrets), `missing` (it lacks those `missing` names) or `unknown` (its secrets could not be
  read); `newly_set`, the names this action set; and `problem`, why the secrets could not be
  read or set, else `null`.
- `AzureRepository(organization, project, name)` (`src/haute/_ci_pipeline.py`) — a frozen
  dataclass: a repository in Azure Repos. `label` is `ORGANIZATION/PROJECT/REPOSITORY`, and
  `same_as` compares two without regard to case, as Azure DevOps' names are.
- `RemotePipeline(project_dir, repository, path, branch)` (`src/haute/_ci_pipeline.py`) — a
  frozen dataclass: the pipeline a Push to one remote needs, the pipeline file's `path` from
  the repository's root and the `branch` whose pull requests it checks.
- `GitCiPipeline` (`src/haute/schemas.py`) — what a Push found or made: `repository`;
  `state`, one of `ready` (the repository has the pipeline and an enabled policy that runs it
  on pull requests), `missing` (it lacks those `missing` parts, each `pipeline` or `policy`)
  or `unknown` (they could not be read); `created`, the parts this Push made; and `problem`,
  why a part could not be read or made, else `null`.

### Command and option contract

Every command below can be invoked by replacing the leading `haute` token with
`python -m haute`. The module entry point performs no parsing of its own: Click
receives the original argument vector and retains the same options, validation,
handler, and exit-code behaviour. Click's usage prefix identifies which
invocation form the user selected.

Every subcommand also exposes Click's eager `--help` option, which prints usage and exits 0
without validating required positional arguments.

`haute run` reports the executable nodes it walks by the names `--node` takes
(`spelled_name`: a parsed node's id, its function's name; a submodel occurrence's node as
`<occurrence>/<node>`), never by runtime key, each with the
width of its lazy plan (`N cols`, or `N cols carried` for an ancestor, which projection
pushdown leaves only the columns the target needs), a failed node with its error and, when
the executor located it, `(line N)` of its code, and then the target's collected output.
Metadata-only submodel occurrence entries carry schema warnings, not frames, and are not
reported. The CLI does not print schema warnings.

| Command | Arguments and options | Exit and failure contract |
|---|---|---|
| `haute` | `--version`; `--help`. | Both print and exit 0. Unknown commands/options are Click usage errors (exit 2). |
| `haute init` | `--automated`/`--workbench` (how the project prices; asked at a terminal, else automated); `--ci` choice: `github` (the default), `gitlab`, `azure-devops`, `none`; `--target` choice, an automated project's: `databricks` (the default), `container`, `azure-container-apps`, `aws-ecs`, `gcp-run`; `--host` choice, a workbench project's: `azure-container-apps` (the default, the only host); `--store` choice, a workbench project's: `sqlserver`, `postgresql` (no default); `--sign-in` choice, a workbench project's: `entra`, `service-principal`, `password` (no default). The `--target` help labels `azure-container-apps`, `aws-ecs` and `gcp-run` build and push only; the planned `sagemaker` and `azure-ml` targets are not offered. At a terminal each answer a flag does not give is asked as a numbered list, its default the answer Enter takes; on a new project a workbench project's database and sign-in have none, so an answer must be picked. In a project with a `haute.toml` each default is the project's current answer instead, and a question it holds no answer to has none, save the host's. | Success 0. An existing `haute.toml` that does not read as TOML exits 1, before any question. With `[ci] requirements_lock` on for the CI files it writes (a project started where uv is not on `PATH`, or one that has it on), a haute requirement in `pyproject.toml` the lock check cannot run under (one from a path or a link, a locked or requested Haute newer than this one, a requirement whose other clauses exclude this Haute, or this Haute a development build where a raise is needed) exits 1 in `HauteRequirementError`'s words before anything is written; one that needs raising is raised in the same write as the dependency. Invalid choices exit 2 before the handler. Without a terminal, a question without a default and without its flag (a new workbench project's `--store` or `--sign-in`, or on a re-run any the project holds no answer to) exits 2 naming the flag, as does `--target` with `--workbench` or `--host`, `--store` or `--sign-in` with an automated project. File/TOML/scaffold write errors are not converted into a fallback. |
| `haute run [PIPELINE_FILE]` | Optional path; absent input uses `resolve_pipeline_file` project/discovery rules. `--node TEXT` (a name to run to instead of the output node, `resolve_spelled`: a pipeline node's id, an occurrence's name for its first declared output, shown as `<occurrence>[<port>]`, `<occurrence>/<node>`, or a child's id held by one occurrence); `--source TEXT` (default `live`); `--rows INTEGER` (minimum `1`; collect only the output's first rows). | Missing/ambiguous file, a `haute.toml` that is malformed or whose `[project].pipeline` leaves the project (`ConfigError`), parse failure, empty graph, no output node without `--node` (or several), a `--node` that names nothing (the names there are listed), a child of several occurrences (each spelling listed) or an occurrence without outputs (its nodes listed), an admission refusal, or an expected failure (`EXPECTED_FAILURES` or a Polars error), whether the walk attributes it to a node (printed `✗ <node> (line N): <error>` first) or it arises collecting the output, exits 1, a refusal that carries a remediation (an input that could not be prepared, an operation the lazy-sink profile cannot take) printing it on the next line; a failure the walk attributes to a node exits 1 after its `✗` line whatever it is, and memory and any other exception end at the `haute` group in one line (the process cap that refused the run named with the setting that raises it, anything unnamed an incident). Success exits 0 after printing the output. |
| `haute lint [PIPELINE_FILE]` | Optional path resolved exactly as `run`. | Missing/ambiguous file, a `haute.toml` that is malformed or whose `[project].pipeline` leaves the project (`ConfigError`), or parse failure exits 1; so does any collected problem: an error diagnostic of the editor document, a save-time validation refusal, or a structural issue. Save warnings are printed. A clean graph exits 0. |
| `haute train TRAINING_SCRIPT` | Required positional path. | Omission is a Click exit-2 usage error. Missing/unsafe/unloadable script, missing `job`, script exception, or `job.run` failure exits 1; successful training exits 0. |
| `haute serve` | `--host TEXT` (CLI → `[server].host` → `localhost`); `--port INTEGER` (effective default `8000`, not shown by current help); `--no-browser`. Port range is not Click-validated: negative/out-of-range integers reach socket setup and may raise rawly. | Port conflict or missing production static build exits 1; malformed `haute.toml` propagates `ConfigError`. A browser-launch failure prints the manual URL but leaves the running server path intact. |
| `haute deploy [PIPELINE_FILE]` | Optional path; `--model-name TEXT`; `--dry-run`; `--keep-build` (passed to `deploy_resolved(keep_build=True)`, the kept directory printed); `--endpoint-suffix TEXT`; `--record FILE` (the staging deploy's record written from the result's `staged`; exits 1 before anything is resolved for a dry run, a target outside `PROMOTING_TARGETS`, or an endpoint suffix other than `[ci.staging] endpoint_suffix`); `--from-staging RECORD` (a path: `haute.deploy.promote_staging` in place of resolving, validating and `deploy_resolved`, given the record; with `--dry-run`, `--endpoint-suffix`, `--model-name`, `--keep-build` or a pipeline file it exits 1 naming the first of them given, since it would use none; `--record FILE` then writes the production step's record); `--release-code CODE` (with `--from-staging` alone, else a usage error; an empty code exits 1 saying to give the code the impact report shows, on GitLab as the job's `HAUTE_RELEASE_CODE`, and one that is not the record's exits 1 naming both). The backend's steps are printed as it says them (`_say_step`, handed to `deploy_resolved` as `progress`): a line the backend set out, indented, as it is, a bare one under the command's own lines. | In a project whose `haute.toml` enables its workbench it exits 1 before anything else, a dry run included, naming `haute app build`; an unreadable `[workbench]` table exits 1 naming what is wrong. Non-dry-run outside recognised CI exits 1. A non-dry-run deploy whose target's credentials are not all set (`haute.deploy.check_credentials`) exits 1 before parsing, naming each. Resolution, validation, either validation's quote pass or the separately printed quote pass, missing backend dependency, unimplemented target, and backend failure all exit 1. Dry-run success exits 0 before backend dispatch. |
| `haute ci secrets` | `--check` (report, set nothing); `--no-verify` (skip the Databricks check). | GitHub only, through `gh`: another provider exits 1 naming the secrets to add and its guide; no `gh` on `PATH` exits 1 saying where to get it. A secret unset in `.env` and the environment, or still `.env.example`'s placeholder, exits 1 before anything is set, as does a Databricks pair the workspace refuses (its token redacted from the message). A `gh` failure, or a `gh` call still running after `GH_TIMEOUT_SECONDS`, exits 1 with its message. `--check` exits 1 naming each missing secret, 0 when all are set. Values are never printed. |
| `haute ci update` | None. | Exits 1 without `haute.toml`, for an unreadable Python declaration or `[workbench]` table, a workbench project whose `[workbench.app]` names no `host`, an unknown `[ci] provider`, a `[ci.staging] endpoint_suffix` that cannot name a staging endpoint (empty, not a string, or holding anything but ASCII letters, digits, `-` and `_`), a `[ci.production] environment` that cannot name an environment, a `[ci] runner` or `[ci] service_connection` the files cannot hold, or an Azure DevOps project signing in to Azure (a workbench, or the `azure-container-apps` target) whose `[ci] service_connection` is empty, writing nothing; with `[ci] requirements_lock` on, also for a `pyproject.toml` that does not read, lists no haute requirement or takes Haute from a path or a link, and for a locked or requested Haute newer than this one, a requirement whose other clauses exclude this Haute, or this Haute a development build where a raise is needed (`HauteRequirementError`). Otherwise rewrites the generated CI files, whose staging deploy steps pass that suffix, as a Databricks project's smoke and impact steps do (a container-based target's smoke and impact steps pass none and call the `[ci.staging]` and `[ci.production]` `endpoint_url` addresses), and whose production job runs under that environment when one is named, and whose checks lock the packages and whose lint job runs `haute ci lock` when `[ci] requirements_lock` is true, saying when the file is missing that CI makes it at the next push (the Package lock run; on Azure DevOps, in the Package lock run the editor's Push starts), with `pyproject.toml`'s haute requirements raised to `>=` this Haute when one does not allow it or `uv.lock` locks an older one, saying what it now asks for, and `.env.example`, writes `.python-version` with the project's Python when the project has none, reports each file written, updated, unchanged or removed through a `FileReport`, an existing `.python-version` among them, says the files are up to date only when none changed, records those Git does not track yet from the same report as a save on the working branch's ledger (`capture_new_files`) or names them as not yet in version history, and exits 0: a capture it cannot make is never a failure. A workbench project's are the workbench's set, which reads neither the suffix nor the environment, so neither is checked. |
| `haute ci check-run` | None. | Exits 0 only on the provider's answer that the run has no `checked-release` artifact; otherwise exits 1 (see `_ci.py`). |
| `haute ci release-tag [RECORD]` | Optional path. | Prints one line, the tag. A record that is not the production step's, or no commit without one, exits 1. |
| `haute ci lock` | None. | `haute._package_lock.check_lock` with the project's `[ci] provider`, its lines echoed. Exits 0 when `HEAD` holds `uv.lock` and `requirements.lock.txt` as a lock and an export of `pyproject.toml` give them; otherwise writes the two and their key to `haute-lock/` for the Package lock run (GitHub's workflow, the Azure DevOps pipeline's stage) to keep, and exits 1 saying to press Push in the editor, in the provider's words. A `haute-lock/` an earlier run left is removed before uv runs. Exits 1 in words for a GitLab project, which has no CI lock, and with uv's or git's words when uv is not on `PATH`, the lock cannot be resolved, or the folder is not a git checkout with a commit. |
| `haute smoke` | `--endpoint-suffix TEXT`; `--staged RECORD`; `--record FILE` (with `--staged` alone). | Missing config/quotes/endpoint, a missing serving pair (named before any request), an endpoint update Databricks reports failed or cancelled (with its state message and build and server log tails), an endpoint that does not exist (at once), missing Databricks SDK, an installed SDK too old to expose the required `NotFound` error type, a target no deploy can go to (refused as the settings are read), readiness timeout, health-request failure, an HTTP service whose `/health` names another commit than the one checked out or none (before any quote is sent), a checkout in which git names no commit, any scoring request failure, an unreadable test-quote file, or an expected output the answer does not match exits 1. Missing and outdated SDKs produce distinct install/upgrade guidance. A quote without an `expected` output passes on any answer. |
| `haute status [MODEL_NAME]` | Optional model name. | Missing resolvable name or MLflow dependency exits 1. A model not found prints “not found” and exits 0. |
| `haute impact` | `--sample INTEGER` (default `10000`; every value `<=0` currently means all, although help documents `0`); `--batch-size INTEGER` (default `500`, minimum `1`); `--endpoint-suffix TEXT`; `--staged RECORD`; `--record FILE` (with `--staged` alone). | Invalid batch size exits 2. With `--staged`, an impact dataset of no rows exits 1 before any request. Missing config/suffix, a named `impact_dataset` outside the project root (`contained_path`, refused before it is read) or that does not exist, no test quotes to compare without one, a missing serving pair or missing Databricks SDK exits 1. Endpoint/scoring/arithmetic/write failures propagate. A target no deploy can go to is refused as the settings are read, so every target reaches a transport; success writes `impact_report.md` and exits 0. |
| `haute gpu-setup` | `--check` (report only); `--cpu` (switch back to `xgboost-cpu`); `--yes`/`-y` (skip confirmation). | `--check` exits 0. Exactly one of `xgboost-cpu`/`xgboost` must be installed, else exit 1. The target build already installed exits 0 without changes. Any switch on macOS (which installs the standard `xgboost` package and has no CUDA build), or a CUDA request without an `nvidia-smi` GPU, exits 1 before installing. A declined confirmation, a failed uninstall/install step (the message names the command that restores the previous build), an XGBoost that no longer imports, or a fresh-process CUDA check that disagrees with the request exits 1. |

## Control flow

**The command's directory.** Every command is a `HauteCommand`
(`src/haute/cli/_helpers.py`), built with its `need` (`ProjectNeed`: `"none"`,
`"pipeline_file"`, `"project_if_any"` or `"project"`; the table in the high-level
specification). `HauteCommand.invoke` reads the shell's working directory once and installs
what the need finds there (`install_project_for`): the folder itself for `none` and
`pipeline_file`; for `project_if_any` the project the finder finds from it
(`haute._project_context.find_project`), or the folder when no `haute.toml` is above it; for
`project` the project `resolve_project` finds, or the `NoProjectError` it raises. Before the
command runs, the found project's settings are parsed once
(`haute._project_settings.read_project_settings`), so a file the parse refuses ends every
command that finds it in the parse's words. A caller that installed a project already, as a
test does, keeps it. Every command reads its directory from `current_project().root`, never
from the working directory again. `run` and `lint` then run in the project holding their
pipeline file (`project_holding`), whose settings are parsed the same way. The `ci` and
`app` groups are `HauteCommandGroup`s, whose commands are `HauteCommand`s.

**`init`**: `handle_init` takes each question's default (`_Defaults`): on a re-run, a project
with a `haute.toml`, the project's current answers (`_current_answers`; a file that does not
read as TOML exits 1 naming the error, before any question), the kind from `[workbench]
enabled`, the repository from `[ci] provider`, the target from `[deploy] target`, the host
from `[workbench.app] host`, the database from the `[workbench.store.*]` tables' `provider`
and the sign-in from `connections.toml`'s server connections' `auth`, each only when the
project holds exactly one that the question offers, else no default; on a new project
`NEW_PROJECT_DEFAULTS` (automated, GitHub, Databricks, no database or sign-in). It then
takes the answers (`_answers`: the flags', then, at a terminal, each question the flags
leave out asked through `_pick`, which lists its options numbered and takes a number, Enter
taking the default where the question has one, and without a terminal the default, a
question without one a usage error naming its flag; the five questions are how the project
prices, the repository, the host, and for a workbench project the database and the
analyst's sign-in, the last asked only when `connections.toml` is to be written,
`_writes_connections`: there is none, or the connection of an environment the new
`haute.toml` declares, `dev`, `staging` or `prod`, is on another database than the one
answered, SQLite included), resolves the project name (on a re-run the
existing `haute.toml`'s `[project] name`, else `pyproject.toml`'s, else the folder's as a
package name takes it: lower case, each run of characters other than letters, digits and
`.` made `_`, and leading and trailing `.` and `_` dropped, a folder that leaves none refused),
creates or patches `pyproject.toml` via `_ensure_haute_dependency`, which adds `haute`, or
for a workbench project `haute[<database>,azure]` (the database's driver its release
installs and the Azure management packages its rollout uses), when no `haute` requirement is
listed, gives one that is listed each of those extras it lacks, keeping its version
specifier, marker and other extras and taking none away, and edits the file through `tomlkit`
so existing content and formatting survive (`_haute_dependency_text`, the text, then one write
when it differs). When the CI files it writes run the lock check, `lock_in_ci` (decided
from the answers and the previous `haute.toml` before anything is written: a re-run keeps the
project's `[ci] requirements_lock`, a new project has it on where uv is not on `PATH`, and
only with `--ci github` or `--ci azure-devops` (`CI_LOCK_PROVIDERS`), a GitLab project started where uv is not on `PATH` being told that CI cannot make its lock, so `uv.lock` and `requirements.lock.txt` are made where uv is installed; the next steps then say where the lock comes from, on GitHub the Package lock run of the first push and on Azure DevOps the one the editor's Push starts, brought in by a Push once it has finished), that text is readied as `haute ci update` readies it
(`_readied_for_ci_lock`, through `haute._ci_update.raised_haute_requirement`): every haute
requirement raised to `>=` the running Haute when one does not allow it or `uv.lock` locks an
older one, in the same write. It is checked once before anything is written, on the text the
dependency edit gives, so a refusal (`HauteRequirementError`, a Click error said of this Haute
and `haute init`) leaves the project as it was, `uv init`'s leftovers included; the write,
after those leftovers go, readies the file as it then stands, which their removal does not
change where the raise reads. A new project's `pyproject.toml` asks for `haute` with no
version, which allows the running Haute, so with no `uv.lock` it needs no raise. It adds a
`[dependency-groups]` dev group of ruff, mypy and pytest and a `[tool.mypy]` table only when the
file has none: `mypy_path = "rating"` and `explicit_package_bases = true`, so the generated CI's
`uv run mypy .` resolves what `rating/main.py` imports from its own folder (`utility`, and
`modules` for its submodels) as Python does when it runs the file, and an override ignoring
missing imports for `haute`, `catboost`, `xgboost`, `lightgbm` and `sklearn`. On a new
project it creates the `rating/` package tree (including `rating/utility/__init__.py` and
`rating/utility/features.py`), an empty `rating/config/`, and the empty `rating/files/data/`, `rating/files/models/` and `rating/files/params/` folders where versioned data, model and parameter files go ([pipeline-config](../pipeline-config/high-level.md)). It writes `haute.toml` afresh, an automated project's via `haute._scaffold.haute_toml` for its target and
a workbench project's via `haute._scaffold.workbench_haute_toml` for its host and database
(then the blank form folder's files in `rating/workbench/` via `haute._scaffold.starter_form`
when absent, and `connections.toml` via `haute._scaffold.connections_toml` for its database
and the analyst's sign-in when `_writes_connections`),
writes `.env.example` (`env_example` for the target, `app_env_example` for the app's host,
each naming the variables `connections.toml` names), writes the starter tests on a new project, writes `.python-version` with the project's Python when it has none
(`haute._project_python.project_python_version`), writes CI workflow files for the chosen
provider on that Python, `ci_files` for the target or `workbench_ci_files` for the host
(on a re-run removing first each CI file Haute wrote, its first line `CI_FILE_MARK`, that the
new set does not hold: another provider's, or the other kind of project's, a team's own file at
one of those paths left; a new project prunes none, since its
folder's workflows are the team's own), writes the pre-commit hook to
`.githooks/` and, inside a git repository (`_install_hook`), installs it where git runs the
repository's: `haute._git_setup.pre_commit_location`, git's own answer
(`git rev-parse --git-path hooks/pre-commit`, the main repository's hooks for a linked
worktree), which a clone's first working branch installs by too. A `pre-commit` there that is
not Haute's (`haute._scaffold.is_haute_hook`: it does not hold the Haute hook's header
comment) is kept and reported. With `core.hooksPath` set, the team's choice of where its hooks
live, nothing is installed: the summary says git runs `.githooks/pre-commit` itself when that
is where the path leads, else that git runs the hooks in that folder and Haute's is not
installed. A `.git/hooks` folder outside any repository gets nothing. It appends `.gitignore` guard entries via
`haute._gitignore_guard.ensure_gitignore_guards`. On a new project each starter file
(`haute._scaffold.starter_files`: `rating/__init__.py`, `rating/main.py`,
`rating/utility/__init__.py` and `features.py`,
`tests/test_pipeline.py`, an automated project's example quote in tests/quotes) is written only
where none is there, the summary naming each one kept; its paths are part of the one list
version history takes the project's own files from (`haute._scaffold.PROJECT_FILES`,
[git-integration](../git-integration/low-level.md)), which records them with the editor's
next save, a first run recording none itself; a re-run writes none of them and
creates nothing in `rating/` or `tests/` but the form folder. A re-run's summary prints its
`FileReport`, the one record of the run's files that it captures from too: each file as it
was written or checked, `pyproject.toml`, `.python-version`, `haute.toml` (written afresh),
the form folder and `connections.toml` when written, `.env.example`, the hook and the
workflows (`FileReport.write_generated`), each workflow `remove_stale_ci_files` removed (it
returns them), the installed hook (shown from the project, or in full outside it),
`.gitignore` and `.gitattributes`
(`ensure_gitignore_guards` and `ensure_gitattributes` return the entries they added), each
`written`, `updated`, `unchanged`, `removed` or `installed`; `FileReport.capture` hands
every one but a removed or installed entry to `capture_new_files`. It says to copy back from
the previous `haute.toml` (in git) what was set by hand, the `[mlflow]` settings saved from
the app among them; says `rating/` and
`tests/` were left as they are; and, when the kind of project changed, names the input and
output nodes the pipeline still has, to replace. A root `main.py` is deleted and reported only when `_is_uv_init_placeholder` holds: its text, CRLF line endings read as LF, is the one `uv init` writes (`def main()` printing `Hello from <name>!`, run under `__main__`) for any project name. Any other is kept and the summary says it is not the placeholder. The generated pipeline declares only
`haute.Pipeline(name)` and therefore parses with zero nodes, which `haute lint` passes; its
starter test checks that parse and name contract without requiring execution data. The Python files init writes pass the generated
lint job's `ruff check` and `ruff format --diff` (`_RUFF_CHECKS`) under ruff's defaults, since the project
declares no `[tool.ruff]` and the pre-commit hook formats only what a milestone records, so a
starter file left as written reaches the first pull request unformatted. Init creates neither
`prompts/` nor node sidecars.

**`run`**: resolves the pipeline file via `haute._project.resolve_pipeline_file`, calls
`parse_pipeline_file(..., flatten=True)` (a Workbench node given its form's tables), takes the
target, `--node` resolved by `haute._node_addresses.resolve_spelled` against the flat
graph's expansion record (a key and, for an occurrence's output, the port read) or
`deploy._pruner.find_output_node`'s one output node, and admits a
`LAZY_SINK` execution context (`operation="cli_run"`). It compiles the preamble and walks the
target's ancestors once with `execute_lazy_graph(graph, _build_node_fn,
target_node_id=..., source=...)`, a sink walk that collects nothing, then prints one line per
walked node from its plan's `collect_schema()` (a multi-frame result one line per frame), and
collects only the target, through `streaming_collect` (`head(rows)` first with `--rows`); a
node whose result is already a DataFrame (a node whose builder materialises, a Quote
Response assembling its response among them) is printed as it is. A failure the walk or a
schema read attributes to a node (`errors.failing_node`) prints `✗ <node> (line N): <error>`
and exits 1: a node's own failure is the analyst's, whatever it is. Out of memory however it
arrives is not a node's, and ends at the `haute` group in the words every edge gives it. A
failure while collecting the target, which no node is to blame for, prints
`Error collecting the output of <frame>: <error>` and exits 1. An admission refusal is one
`Error:` line naming the process cap, what the process already holds and the setting that
raises it, and exit 1. The admission is released on every path.

**`lint`**: resolves the pipeline file and parses it as the editor loads it
(`routes._helpers.parse_pipeline_to_graph`, strict, under the root of the project holding the
file, or the file's folder in no project). Any syntax,
configuration, topology, or other parse failure is reported and exits 1. A graph of no nodes is
not one: the editor loads it ready and saves it, so it passes, its summary line
`✓ Pipeline '<name>': no nodes yet`. It then collects, before reporting, every problem a save would meet: the editor
document's error diagnostics (`load_pipeline_editor_document`), each as
`<file>:<line>: <message> <remediation>` (a module statement or comment a save would drop, a
damaged sidecar), plus one for a document that is not ready without one; the first refusal of
`SavePipelineService(root, pipeline_root=<file's folder>).validate_graph`, the save's dry run,
in the save's own words (executable and support-code names, singletons, sink edges, Edge Join
configs, optimiser selectors, declared config keys, strict node configs, the sidecar paths a
save writes, Quote Input tables shadowing nodes, global constants); and, on the flattened graph, edges referencing missing node
ids and, for multi-node graphs, orphan nodes with no edges at all. The document's warning
diagnostics and the save's warnings are printed as `!` lines and fail nothing.

**`train`**: validates the script exists, loads it as a module (trusted project code, run
without the server's accident guard) via `importlib.util`, looks up a module-level `job` attribute, and calls
`job.run(progress=_progress)` without an `isinstance(TrainingJob)` check. The documented/generated
shape is a `TrainingJob`, but at runtime any object implementing that call and returning the fields
the formatter reads is accepted. Execution and rendering have separate exception boundaries:
after `job.run()` returns, malformed result fields produce a “training succeeded, reporting
failed” error and never a “Training failed” message.
`_progress` renders a `\r`-carriage-return progress bar and explicitly flushes stdout after every
write (documented as load-bearing — `click.echo(nl=False)` alone can leave the line buffered).

**`serve`**: `handle_serve` runs, in order: `_require_loopback_host` (rejects every non-loopback
value before any startup side effect), `_configure_trusted_hosts` (clears any stale
`TRUSTED_HOSTS_ENV` remote-bind policy), `_detect_dev_frontend_dir` to choose dev vs. prod mode,
then `_abort_if_port_in_use` (pre-flight socket bind/close probe, `_port_is_available`, which
binds as the listener will: `SO_EXCLUSIVEADDRUSE` on Windows to avoid a false-negative from
`SO_REUSEADDR`, and `SO_REUSEADDR` on POSIX, as uvicorn and Vite bind, so a port that a stopped
server's connection still lingers on, a browser tab's in FIN-WAIT-2, is free while a second
listener is still refused; dev mode also runs `_abort_if_vite_port_in_use` to
pre-flight the fixed Vite listener at `127.0.0.1:5173`). Frontend detection first considers the
nearest `frontend/package.json` in the working directory's ancestor chain. If that candidate has
no installed `node_modules`, or no such candidate exists, it considers the `frontend/` beside the
imported package when that package is an editable source checkout. A viable working-directory
candidate wins; a wheel install or source checkout without installed dependencies selects prod
mode rather than serving source through an unrelated generated bundle.
  - **Dev mode** (`_run_dev_mode`): spawns `npm run dev` as a subprocess (`_start_vite_subprocess`,
    with `SIGINT`/`SIGTERM` handlers wired to terminate the child). It creates the backend's
    process-local session token but removes `VITE_HAUTE_SESSION_TOKEN` from the child environment,
    so the frontend cannot read the credential. The server-only `HAUTE_BACKEND_URL` carries the
    selected loopback host/port into Vite's same-origin `/api` and `/ws` proxy (including bracketed
    IPv6) without becoming client code. It schedules a background thread
    that polls both the backend TCP port and Vite's fixed TCP port and opens the browser only
    once both are accepting connections
    (`_open_browser_after_servers_ready` → `_wait_for_servers_then_open_browser` → `_wait_for_tcp_ready`),
    then runs `uvicorn.run(...,
    reload=True, reload_dirs=[haute package dir])`. The Vite subprocess is
    terminated in a `finally` block on every uvicorn exit path.
  - **Prod mode** (`_run_prod_mode`): checks `static_build_ready(STATIC_DIR)`, fails loudly with a
    build-hint message (`_missing_static_message`, which distinguishes a source checkout — "run npm
    build" — from an installed wheel — "reinstall haute") if not ready, starts a background wait
    that opens the browser once the backend accepts connections
    (`_open_browser_after_backend_ready` → `_wait_for_backend_then_open_browser` →
    `_wait_for_tcp_ready`, which on a timeout prints the URL to open instead), and runs plain
    `uvicorn.run(...)` with no autoreload.
  - The command's need is `project`, so outside a Haute project (no `haute.toml`, or one
    outside a git repository) it ends in the finder's sentence and exits 1 before anything
    starts. The Click wrapper checks the configured pipeline file first
    (`discover_pipelines`, which raises `PipelineFileError` for a file that is missing or
    holds no pipeline), so either ends the command in one line. It then changes
    into the project's root once, so the user's pipeline code, which reads a relative path from
    the working directory, names the files the project's configuration does.
  - Host resolution precedence (in the Click wrapper, before `ServeConfig` is built): `--host` flag
    → `[server] host` in the project's `haute.toml` (`_settings_server_host`, from the settings
    parse) → `"localhost"`.
    Therefore plain `haute serve` binds and opens `http://localhost:8000` without a `[server]`
    table.
  - uvicorn runs the factory `haute.server:create_app_from_environment` (`factory=True`), in dev
    mode with autoreload too, so the app is built for the resolved project in the process that
    serves it.

**`deploy`**: `handle_deploy` first reads the project's `[workbench]` table
(`read_workbench_config`): a workbench project hosts no scoring API, so an enabled workbench
refuses the deploy, a dry run included, naming `haute app build`, before anything else is read.
It then loads `DeployConfig` from `haute.toml` if present, else builds one from
CLI args via `resolve_pipeline_file` + `DeployConfig.from_cli_args`. Blocks non-dry-run deploys
outside CI (`_detect_ci_env`). A non-dry-run deploy then loads the project's `.env` and runs
`haute.deploy.check_credentials` before anything else: a Databricks deploy needs its MLflow
destination and the serving pair, and every one missing is named at once, in seconds rather than
after resolution and validation. A TOML-configured pipeline path is also normalised through
`resolve_pipeline_file`; all command paths therefore share one missing/ambiguous-path contract.
Applies CLI overrides (`pipeline_file`, `model_name`,
`endpoint_suffix`) on top of the loaded config via `.override(**overrides)`. Then: `resolve_config`
(parse/prune/collect artifacts/infer schemas) → `validate_deploy` (which scores configured
quotes once as part of its aggregate gate and returns the successful per-file results) → render
those returned timing/status results → (return early if `--dry-run`) → `deploy_resolved`.
The CLI never calls `score_test_quotes` directly. Each stage prints a `✓`/`✗`
progress line. Resolution keeps its existing user-facing failure boundary;
validation renders `DeployError`; target dispatch renders `DeployError`,
`ImportError`, and `NotImplementedError`. An unexpected target-backend
exception is deliberately not caught by the command: it ends at the `haute` group, an
incident whose record keeps its original type and traceback.

**`smoke`**: requires `haute.toml`; loads `DeployConfig`, applies an optional endpoint-suffix
override, requires a non-empty `tests/quotes/*.json` set, then dispatches on
`resolve_transport(deploy_config).kind`:
  - `"databricks"` (`_smoke_databricks`): reaches the endpoint with the serving pair's client
    (`serving_workspace_client`, as deploy does: BUG-22's default-credential client failed in CI) and
    waits with `wait_for_endpoint` until it is ready and not updating, then queries the endpoint once
    per test quote (`inputs=[input]`; `None` predictions are a failure). A deploy returns
    once its endpoint serves, so the wait is short. An update Databricks reports failed or cancelled
    stops at once with its reason and log tails; an endpoint that does not exist stops at once; every
    other lookup failure stops immediately with its cause.
  - `"http"` (`_smoke_http`): hits `<url>/health` once, then POSTs each test quote alone via
    `score_http_endpoint_batched(url, [input], batch_size=1)`. An explicit suffix is rejected
    because an HTTP deployment must supply its complete `[ci.staging].endpoint_url`.
  Both hand `_smoke_files` a `price` callable for one quote. `price_test_quotes_live`
  (`deploy/_validators.py`) reads the file's cases as an endpoint is sent them (`endpoint_cases`: where the project's
  pipeline asks a Workbench Input, `asks_a_workbench`, no MTA or cancellation, and a quote without
  what is typed of its charges; else as they are written), prices each, and checks a case's
  `expected` output against its own answer with `_response_errors`, the per-case check
  `score_test_quotes` uses, so a mismatch reads the same as the deploy check's. Every file
  and every quote runs even after a failure, and the run reports a combined pass/fail at
  the end.

**`status`**: resolves the model name with CLI > `HAUTE_MODEL_NAME` > TOML precedence
(`resolve_model_name`, which takes `[deploy].model_name` from the parsed settings), loads
catalog/schema from `haute.toml` if the finder found one (`DeployConfig.from_settings`) else
`DatabricksConfig()` defaults, calls
`haute.deploy._mlflow.get_deploy_status`.

**Reading the deploy settings.** `DeployConfig.from_settings` checks the target it read,
after the `HAUTE_` environment overrides, with `check_deploy_target`, the check resolution
(`check_deploy_settings`) also runs: a planned target and one Haute does not know are a
`DeployError` naming `[deploy] target`, or `HAUTE_TARGET` when the environment set it, and
the targets there are. Every command that reads the project's deploy (`ci`'s three,
`deploy`, `smoke`, `impact`, `status`) therefore ends on such a target in those words,
at the `haute` group, before anything else. `resolve_transport` runs the same check, so it has
no kind for a target without a transport.

**`ci secrets`**: `handle_ci_secrets` reads the project's `haute.toml`; the secrets
`project_ci_secrets` answers, `ci_secret_names` of its CI credentials (`ci_credentials`),
are the secrets its generated steps read: an
automated project's deploy target's, which its deploy, registry login, smoke, impact and tag
steps read, or a workbench project's `[workbench.app] host`'s, which its publish job's
registry login reads, a workbench project naming no host refused naming the key, with the
dev stage's beside them while `haute._workbench_config.dev_app` finds a dev app
(`ci_secret_names(credentials, ci, dev=True)`, each of the host's with `DEV_SECRET_PREFIX`
before it), a table filled in by half refused naming the empty key, and after them the
credentials its pipeline is resolved with while a node reads a model or an optimiser result
from MLflow on Databricks (`pipeline_read_secrets`), which every generated step that resolves
the pipeline is given. On
GitHub it needs `gh`: `--check` lists the repository's secrets (`gh secret list --json name`) and
marks each name set or missing. Otherwise each value is read from `.env`, else the environment,
refused unset or equal to `.env.example`'s placeholder, and for Databricks each pair is checked
against the workspace (`workspace_user`, `current_user.me()` with that host and token) unless
`--no-verify`; only then is each passed to `gh secret set NAME` on its standard input, a secret
the repository has included, so the command is how a changed value reaches CI. It names no
`--repo`: `gh` resolves the repository from the project's remotes. `haute._ci_secrets` is
`gh`'s subprocess chokepoint: `resolve_gh` finds it with `shutil.which`, and `run_gh` runs it in
the project with `GH_PROMPT_DISABLED=1`, a `GH_TIMEOUT_SECONDS` (60) timeout and UTF-8 pinned, a
non-zero exit or timeout raised as `CiSecretsError` with `gh`'s own message, every value
being set redacted from it.

**The deploy's secrets on Push** (`push_with_ci_secrets`, which `POST /api/git/push` calls).
`remote_secrets(remote, project_dir)` reads only local state. The remote comes first: its
fetch URL (`git remote get-url`) must be on `github.com` (`https://`, `ssh://` or scp-like
`git@github.com:OWNER/REPO`, with any userinfo, port, trailing `/` or `.git` dropped), and
every URL a push to it lands on (`remote_push_urls`) must name the same repository, compared
without regard to case as GitHub's names are, since the secrets belong where `main` arrives.
`github_repository` reads exactly two path segments, an owner of letters, digits and `-` and
a repository of letters, digits, `.`, `_` and `-`; another host, a local path or another
shape is not GitHub. Then the project's `haute.toml` must set `[ci] provider = "github"` and
its CI credentials (`ci_credentials`: a workbench project's `[workbench.app] host`, else the
deploy target) have secret names, a workbench project's with the dev stage's beside them
while it has a dev app, as `haute ci secrets` names them (`dev_app`; a table filled in by
half is a setting that cannot be used). Where they do not apply, the response carries no `ci_secrets`
and `gh` is never run. Settings that cannot be used (an unreadable or malformed `haute.toml`
or `.env`, or a value `DeployConfig.from_settings`, the workbench's table or the target lookup
refuses, an unknown target, an unpinned container image or a workbench naming no host, say)
are the response's `unknown` with that
`problem`, and the push goes ahead. Where
they apply, the remote is inspected first (`bootstrap_default`, the strict advertisement read
the Push itself makes and the default it would bootstrap, whose failure fails the Push as the
Push's own would). A remote with no object refs is a first publication, unless the Push will
refuse it for its default (below), which sets nothing: before `push_working_pair` creates the
default branch,
the repository's secrets are listed and the ones it lacks are set from `.env`, so the
workflow runs the default's creation starts already have them. Every one of the deploy's
secrets must be readable from `.env` or the environment and not a placeholder, and each
Databricks pair checked, before any is set; that check takes seconds, so the repository is
listed again after it, and a secret it gained meanwhile is left as it is. The editor's
secrets steps run one at a time (a process-wide lock). Nothing Haute lists is overwritten;
GitHub's API creates or updates, so a write by someone else between that last listing and
Haute's own cannot be excluded. The outcome is the response's `ci_secrets`: `ready` with
`newly_set` naming what was set (empty when the repository already had every one); `missing`
with the names still absent and `problem` saying why (a value unset or a placeholder, `.env`
unreadable, a pair Databricks refused, a `gh secret set` failure, after which the ones
already set stay set and are left out of `missing`); or `unknown` with `problem` saying why
the list could not be read (no `gh`, not logged in, no access to the repository's secrets, a
timeout). None of these stops the push. After any other Push the repository's secrets are
listed once the push has landed and reported `ready`, `missing` (with no `problem`) or
`unknown`; nothing is set. A push that fails raises as before, and secrets a first
publication set before it stay set. Whatever the remote, the Push hands `push_working_pair`
and `bootstrap_default` `default_needed=ci_default_branch`
([git-integration](../git-integration/low-level.md)). `haute._scaffold.ci_default_branch(read)`
answers `CI_PUBLISH_BRANCH` when *read*, a reader of one commit's files or of the folder's,
finds a GitHub workflow or the Azure DevOps pipeline among `GENERATED_CI_FILES` that Haute
wrote. Those files publish from `CI_PUBLISH_BRANCH` (`main`), the one name their triggers
and conditions are written with, because neither provider lets a trigger follow the
repository's default branch; so a first publication of a project that holds one can never
make another branch the remote's default. It answers `None` for GitLab's file, which
publishes from `$CI_DEFAULT_BRANCH` whatever that branch is called, for the setup action,
which names no branch, and for a file of the team's own.

`POST /api/git/ci-secrets {remote}` (`set_missing_ci_secrets`) sets the secrets the
repository lacks the same way, never overwriting one it lists, and answers `ready` with
`newly_set`. A remote the step does not apply to (not configured, not on `github.com`,
pushing somewhere other than it fetches from, a project whose provider is not GitHub or whose
target has no secrets), settings that cannot be read, and every `CiSecretsError` are a 400
naming why; a secret set before a later one failed stays set.

**The pipeline and its pull request policy on Push** (`pipeline_after_push`, which
`push_with_ci_secrets` calls once `push_working_pair` has returned, with the working
branch's commit as it published it, `GitPushResponse.working_sha`, never the branch read
again). `remote_pipeline(remote, project_dir, commit)` reads only local state. The
remote's fetch URL must name a repository in Azure Repos (`azure_repository`):
`https://dev.azure.com/ORG/PROJECT/_git/REPO`, the older
`https://ORG.visualstudio.com/[DefaultCollection/]PROJECT/_git/REPO`, either without its
project for the repository named as its project is, or over ssh
`git@ssh.dev.azure.com:v3/ORG/PROJECT/REPO`, scp-like or as an `ssh://` URL, on
`vs-ssh.visualstudio.com` too, with any userinfo, port or trailing `/` dropped and each
name's percent-encoding read; an organization is letters, digits and `-`, and a project or a
repository any name without a path separator. Another host, Azure DevOps Server's included, a
local path or another shape is not Azure Repos. Every URL a push lands on
(`remote_push_urls`) must name the same repository, compared without regard to case. And the
commit the Push published must hold the `azure-pipelines.yml` Haute wrote (`commit_file`,
[git-integration](../git-integration/low-level.md), and `is_haute_ci_file`): the file the
branch's pull request brings, read from the commit and not the folder, with its path from the
repository's root, which is not the file's name when the project is in a folder of its
repository. The team's own file at that path is theirs to register. Where none applies the
response carries no `ci_pipeline` and no sign-in is looked for.

Where one applies, the step runs one at a time (a process-wide lock) and asks Azure DevOps'
REST API (`https://dev.azure.com/ORG/PROJECT/_apis/…`, `api-version=7.1`) as the analyst
(`as_the_analyst`, [git-integration](../git-integration/low-level.md)): under the sign-in the
Git panel made in the browser, else the Azure CLI's. The repository's id and its pipelines are
read first, and whatever is then made is made under the sign-in that read them. For the Azure
CLI's, `resolve_az` finds `az` on the search path and `access_token` runs `az account
get-access-token --resource 499b84ac-1321-427f-aa17-267ca6975798 --query accessToken --output
tsv`, Azure DevOps' application in Microsoft Entra ID, with standard input closed and
`AZURE_CORE_ONLY_SHOW_ERRORS`, its output read as UTF-8. `az` starts another process, on
Windows the Python its batch file runs, so it is run through
`haute._process_tree.run_process_tree`
([git-integration](../git-integration/low-level.md)), which ends every process it started
at `AZ_TIMEOUT_SECONDS` (30): a timeout that ended the batch file alone would wait without
a deadline on the pipes its child holds, with the step's lock held. A non-zero exit, a
timeout or an empty answer is a `CiPipelineError` with `az`'s own message.
`az` is given only those fixed arguments: on Windows it is a batch file, whose arguments
`cmd.exe` rewrites ([Platform Divergence](../../docs/PLATFORM_DIVERGENCE.md)). Each request
(`_ask`) carries the token as a bearer and `X-TFS-FedAuthRedirect: Suppress`, so a token
Azure DevOps does not accept is answered 401 and not a sign-in page, follows no redirect, so
the token goes to `dev.azure.com` alone, and waits `API_TIMEOUT_SECONDS` (20). A 401 or a
redirect is a sign-in the organization does not take, on which the next is tried; any other
refusal carries its status and Azure DevOps' own `message`, the token redacted.

A listing is read to its end (`_every`). Azure DevOps cuts a long one short and names where
it goes on in the answer's `x-ms-continuationtoken` header, which the next request sends back
as `continuationToken`; what is not on the first page is still there, so nothing is called
absent, and nothing made beside it, until a page arrives without that header. A page that
cannot be read, and a listing that names the same page twice, fail the whole reading.

The step then takes, in order: the repository's id (`GET git/repositories/REPO`); its
pipelines with every property (`GET build/definitions?repositoryId=…&repositoryType=TfsGit
&includeAllProperties=true`), of which those whose `process.yamlFilename` is the file's
path, with or without a leading `/`, are the file's pipelines, in the order they were made,
each with its `queueStatus` (`enabled`; `paused` and `disabled` start no run); where there is
none, a new one named as the repository is, in the root folder (`POST pipelines` with
`configuration {type: "yaml", path, repository {id, type: "azureReposGit"}}`), which is
enabled; and the build validation policies that apply to `refs/heads/main` (`GET
git/policy/configurations` with `repositoryId`, `refName` and `policyType`
`0609b952-1397-4640-95ec-e00a01b2c241`, Azure DevOps' Build policy), the project's own among
them, of which those not deleted whose `settings.buildDefinitionId` is one of the file's
pipelines count. The branch is `CI_PUBLISH_BRANCH`, the one the generated file's triggers
name.

Pull requests are checked when a pipeline that starts runs has a policy that is enabled and
queues it without being asked (`settings.manualQueueOnly` not set). Otherwise what someone
has set up is their decision (`_set_aside`), and nothing is made beside it: where a policy
counts, the first listed says why, disabled, queued only by hand, or of a pipeline that is
paused or disabled; and where none counts and no pipeline of the file's starts runs, the
first made is named with its status. Only where no policy counts and a pipeline starts runs
is one made, for the first made of those (`POST policy/configurations`): enabled, not
blocking, named `Validate`, scoped to exactly that repository and branch, queued on every
update of a pull request. Nothing that exists is changed.

The outcome is the response's `ci_pipeline`: `ready`, with `created` naming what this Push
made (empty when the repository already had both); `missing` with `problem`, for a pipeline
Azure DevOps refused to make (`missing` both parts, since no policy can run a pipeline that
is not there), for a policy it refused to make (`missing` the policy, `created` the pipeline
when this Push made it), which is what a contributor without the permission to edit a
branch's policies is answered, for a policy that is disabled or queued only by hand
(`missing` the policy) and for a pipeline that is paused or disabled (`missing` the
pipeline); or `unknown` with `problem`, when the repository, its pipelines or its policies
could not be read to the end (no sign-in Azure DevOps takes, which is said as "Haute is not
signed in to Azure DevOps' pipelines. Press Sign in, then Push again." whatever each was
refused, what `az` said going to the log; no connection, a timeout, an answer that is not Azure
DevOps'). None of these stops the push, which has already landed.

**`app rollout`**: `haute app rollout ENVIRONMENT` takes `--image REFERENCE` or `--from
ENVIRONMENT`, exactly one (a usage error, exit 2, otherwise), into `AppRolloutConfig`;
`handle_app_rollout` runs the workbench's Control flow 35
([workbench](../workbench/low-level.md)) in the working directory and exits 1 with its message
on any refusal or failure, the closed-quotes failure included, having printed each step.

**`app impact`**: `haute app impact` takes `--sample N` (an integer from 1 to 1,000, 100
by default; any other a usage error, exit 2) into `AppImpactConfig`; `handle_app_impact`
runs the workbench's Control flow 36 ([workbench](../workbench/low-level.md)) in the
working directory, writes `impact_report.md` there on every run that passes the refusals
before a host is reached (the first release's, a stopped run's and a failed run's
included), and exits 1 on any refusal, a run that stopped (an app that could not be
reached or used) or a quote staging failed on, having printed each step.

**`ci registry-host`**: `handle_ci_registry_host` reads `[deploy.container] registry` from
the project's `haute.toml` and prints the host a `docker login` before the push takes: the
registry's first `/` segment when Docker reads it as a host (it holds a `.` or a `:`, or is
`localhost`), `docker.io` when the registry is a Docker Hub namespace such as `myteam`, and
an empty line when the registry is empty and the push needs none, a `container` target's,
whose image then stays local. Whether the push needs one is
`haute.deploy._config.push_registry_problem` (the project's `[workbench] enabled` and its
target), which `haute app build --push` (`image_reference`) and a container platform
target's deploy (`deploy_to_platform_container`) refuse by too: an empty registry for a
workbench project's app image or such a target's scoring image exits 1 with the push's own
message, before any host is printed, and the generated login step, `set -eo pipefail` and the
command substitution, ends there with it in the job's log. The host is the last line it prints: a log line
may come first (on Windows, the CPU QoS line), so a container-based target's generated
deploy jobs read the last line in their login step
([pipeline-config](../pipeline-config/low-level.md)).

**`ci update`**: `handle_ci_update` regenerates the CI files `haute init` would write for the
project's `[ci] provider`: a workbench project's (`read_workbench_config` enables it) for its
`[workbench.app] host`, refused naming the key when it names none, with its Python, and on
Azure DevOps `CIConfig.dev_service_connection` (`[ci.dev] service_connection`), which the
pipeline's dev stage always names, checked first by `service_connection_problem` and refused
naming `[ci.dev] service_connection`, plus `.env.example` through `app_env_example`; an
automated project's for its `[deploy] target`,
with its Python,
`[ci.staging] endpoint_suffix` and `[ci.production] environment`, plus `.env.example`; both
kinds of project's with `.python-version` when there is none
(`haute._project_python.project_python_version`), so the Python the files are generated on is
the project's on every computer, and a
project takes up a newer haute's workflows, a changed staging suffix or an environment that
gates production; both kinds of project's with `[ci] runner` and, on Azure DevOps, `[ci]
service_connection`, each checked first (`runner_problem`, `service_connection_problem`)
and refused naming its key, and with `[ci] requirements_lock`, under which the checks lock
first and the lint job runs `haute ci lock` (`_with_ci_lock`; on Azure DevOps the pipeline
also takes the `packageLock` run parameter and its Package lock stage), refused with
GitLab (`CiUpdateError`: CI cannot make the package lock there, so the setting is GitHub's and Azure DevOps'); with it on and no
`requirements.lock.txt` in the project, it says CI makes one at the next push, in its
Package lock run, and
the editor's Push brings it in; on Azure DevOps, that CI makes it in the Package lock run
the editor's Push starts, and that a Push once that run has finished brings it in. With it on, `ci_update` also readies `pyproject.toml`'s haute
requirements for the lock check (`raised_haute_requirement`, its row above): the file is in
`CiUpdate.files` only when one is raised, written through the same `FileReport` as updated,
and the command then says what it asks for (`CiUpdate.haute_requirement`), since CI installs
the Haute these files were written for; a `HauteRequirementError` is its `CiUpdateError`,
refused before anything is written; every other CI file Haute wrote is removed (another provider's, or the other
kind of project's: one holding `CI_FILE_MARK`, `remove_stale_ci_files`), each named as
removed, and nothing else is touched, a team's own workflow at one of Haute's paths included. The files it wrote go to `capture_new_files`
(`_init_cmd.py`, which a `haute init` re-run calls the same way), which records those Git does
not track yet as one ledger save through `capture_save_in_ledger`
([git integration](../git-integration/low-level.md)) and reports the capture, or prints its
warnings and names the files for `git status`.
For an automated project both values are checked first, each failure a CLI error naming its key before any file is
written: the suffix by `staging_suffix_problem` (an empty one would deploy staging over
production, and one holding anything but ASCII letters, digits, `-` and `_` cannot name a
Databricks endpoint) and the environment by `production_environment_problem`.

**`gpu-setup`**: `installed_xgboost` reads the installed distribution (exactly one of `xgboost-cpu` and `xgboost`, which own the same files); `haute._host_memory.nvidia_gpu_name` asks `nvidia-smi`; this module is the subprocess chokepoint for the installer and the fresh-interpreter check. `--check` prints both plus `xgboost_gpu_status()`. Otherwise the target is `xgboost` (or `xgboost-cpu` with `--cpu`) pinned to the installed version; `installer_commands` uninstalls the current distribution then installs the target into `sys.executable`, through `uv pip --python` when `uv` is on the PATH, else `python -m pip`. `fresh_cuda_build` then imports XGBoost in a new interpreter and checks `build_info()['USE_CUDA']` matches the request. The running server keeps its imported build until restarted, and `uv sync` restores the locked `xgboost-cpu`.

**`impact`**: requires `haute.toml`; resolves the staging suffix (CLI
flag wins, else `deploy_config.ci.staging_endpoint_suffix`, else loud error on Databricks transport;
on other transports an empty suffix yields `staging_name == prod_name`); `_impact_records` reads and
optionally samples (`df.sample(n=..., seed=42)`) the parquet `[safety].impact_dataset` names, or,
with none named, compares the test quotes' requests (`test_quote_requests`, as smoke sends them, saying how
many MTAs and cancellations it left out)
one quote per request as smoke sends them (an endpoint a Workbench Input answers takes exactly
one), every top-level scalar field (text, number or boolean) a column of the frame the report
segments by its text columns, and says so (BUG-23: the scaffold's default
sample sat in the gitignored `data/`); dispatches to
`_impact_databricks`/`_impact_http` based on `resolve_transport(...).kind`, each returning the
staging and production predictions and, when production was not compared, why. Databricks probes
the production endpoint first and skips it only on the SDK's `NotFound`/`ResourceDoesNotExist`.
HTTP first reads whether production has been released (`_production_released`:
`git ls-remote --tags origin 'refs/tags/deploy/*'` through `_git_core._run_git_process` in the
project root, under `_remote_env(project_root, inherit_askpass=True)` and
`remote_timeout()`, so nothing can prompt a CI job and the askpass its runner set still
answers; `RELEASE_TAG_PREFIX` from `haute._scaffold`; a failure to read exits 1, a timeout
saying that git ran out of time, and a cause outside Haute that git names, a folder it does not trust or damaged
settings (`_blocked_by`), is printed in those words with what to do); with no release it
scores staging alone and records the skip, and with one it requires
`[ci.production] endpoint_url` (exit 1 naming the key) and scores production, any
`ImpactEndpointError` propagating. Both then build an `ImpactReport` — a first-deploy
variant (`first_deploy`, the reason) with empty comparison data, otherwise a full
`build_report` diff; an `ImpactEndpointError` or `ImpactAlignmentError` from scoring or the report
exits 1 printing it, and writes no report; prints the terminal report, always writes `impact_report.md`, and additionally
appends to `$GITHUB_STEP_SUMMARY` when that env var is set.

## Edge cases and invariants

- **The hook is executable in every clone.** `_init_cmd.handle_init` skips `Path.chmod(0o755)`
  on the pre-commit hook on `win32`, where NTFS holds no POSIX bits and git reads none
  (`core.fileMode=false`), and on every system records it executable in git's index inside a
  repository (`_record_executable_files` → `haute._git_core.record_executable_files`: a
  tracked hook's mode alone, `git update-index --cacheinfo 100755,<its staged blob>,<its path from the repository's root>` (`--chmod=+x` would stage the file's content too, and git names index entries from the root, which the project may sit below), its staged content kept; an
  untracked one staged through `stage_paths`, `git add --chmod=+x`, unless an ignore rule covers it, as
  in a scratch project inside a checkout that ignores its folder, which git would never take). Git keeps an index
  entry's mode through every later `git add` where it reads no bit, so a person's own first
  commit, the editor's first-commit seed and a re-run's capture (both through `stage_paths`
  and an index-built save commit) all record 100755; `haute._scaffold_files.EXECUTABLE_FILES`
  lists the files. A folder git does not trust is said, and nothing is recorded.
- **A style-preserving `pyproject.toml` edit.** `_init_cmd._ensure_haute_dependency` edits an
  existing file through `tomlkit`, so the `[project]` table is found as TOML finds it (a quoted
  header, root dotted `project.*` keys, an inline table) and nothing outside the one entry it adds
  or extends changes: comments, ordering and escaping (PEP 508 markers with embedded quotes) are
  kept. `haute` goes first in `[project].dependencies`, and a one-line array it joins is laid out
  one entry a line, as the scaffold writes it. `[[project]]` and a `dependencies` that is not an
  array are refused, and what is written is read back with `tomllib` first.
- **CI marker falsy-value handling.** `_deploy._detect_ci_env` treats `"0"`, `"false"`/`"False"`/
  `"FALSE"`, and `"no"`/`"No"`/`"NO"` as *not* CI, even though the env var is present — a provider
  that sets its marker to a falsy string should not be treated as "running in CI".
- **Loopback detection covers the whole `127.0.0.0/8` range**, not just `127.0.0.1` — `_serve._is_loopback_host`
  parses via `ipaddress` and checks `.is_loopback`, so `127.0.0.42` counts as safe.
- **Wildcard and network-visible binds never reach probing.** `_require_loopback_host` runs before
  `_abort_if_port_in_use`, frontend detection, Vite, or uvicorn. The lower-level
  `_backend_probe_host` helper remains general-purpose, but `handle_serve` never calls it with a
  non-loopback host.
- **`_wait_for_tcp_ready` only swallows `ConnectionRefusedError`/`TimeoutError`.** Any other socket
  exception (e.g. an unresolvable hostname) propagates rather than being retried into a misleading
  timeout.
- **`impact`'s sampling only triggers when it would shrink the dataset** (`config.sample > 0 and
  total_rows > config.sample`) — a larger value, zero, or any negative value scores every row;
  the negative-value behaviour is an unvalidated current gap rather than a documented option.
- **The editor never overwrites a deploy secret it can see.** `push_with_ci_secrets` and
  `set_missing_ci_secrets` set only names the repository's list lacks, listed again after the
  Databricks check and one editor step at a time; only `haute ci secrets` replaces a value the
  repository has. GitHub's API creates or updates, so a write by someone else after the last
  listing is the one case Haute cannot rule out.
- **Secrets go where the push lands.** A remote whose push URLs name another repository than
  its fetch URL, or several, gets none: Haute will not guess which repository runs the deploy.
- **The secrets never block the push.** Settings or `.env` that cannot be read are reported
  in `ci_secrets`, and the push goes ahead.
- **The pipeline's step only adds.** `pipeline_after_push` makes a pipeline or a policy only
  where the repository's own listing holds none for the file and the branch, one editor step
  at a time, and never changes, enables or removes one that is there. Two people's Pushes can
  still each find none and each make one: the next Push then finds a policy that works and
  makes nothing.
- **Absent means the listing ended.** A pipeline or a policy is called absent, and one made,
  only when every page of the listing was read; a page that cannot be read reports
  `unknown` and makes nothing more.
- **`ready` means a pull request starts a run.** A policy that is disabled or queued only
  by hand, and a pipeline that is paused or disabled, are reported `missing` with the
  reason, and left as they are.
- **The pipeline's step follows the push.** It asks Azure DevOps only once
  `push_working_pair` has returned, so the branch whose file it registers is there, and none
  of its outcomes can undo or fail the push.
- **The token goes to Azure DevOps alone.** It is asked of `az` for one step, sent to
  `dev.azure.com` with no redirect followed, never written or logged, and redacted from
  every message.
- **A first publication sets the secrets before the default exists.** They are set ahead of
  `push_working_pair`, so a push that then fails leaves them set, and the next Push's listing
  finds them. A remote emptied between the inspection and the push is bootstrapped by the push
  without them; the listing after it reports them `missing`.
## Error handling

- Explicitly handled operational failures use `SystemExit(1)` (normally after
  `click.echo(..., err=True)`); Click argument parsing uses exit 2. This is not universal:
  `status` treats a missing registry model as an informational exit 0.
  The formatting catches take only `EXPECTED_FAILURES` (`HauteError`, `ValueError`,
  `OSError`); SDK, scoring and programming errors outside them end at the `haute` group in
  one line and exit 1, an unnamed one as an incident whose traceback is written beside the
  project. `train` prints that training succeeded
  before a result-reporting failure's line.
- `_serve._settings_server_host` reads `[server] host` from the settings parse, which
  refuses an unreadable or malformed `haute.toml` like every command: it never falls back to
  the loopback default, since that could mask a typo like a botched `0.0.0.0`.
- `_impact._is_databricks_not_found` is the only point where an exception is reclassified as
  "expected" (first deploy) rather than propagated, matching the SDK's class names across the MRO;
  an HTTP target's first deploy is read from origin's release tags, never from an error.
- `_deploy.handle_deploy`'s target-dispatch step distinguishes `ImportError` (missing optional
  extra — tells the user which `uv add haute[...]` to run), `NotImplementedError` (target not yet
  supported), and `DeployError` (expected target/configuration or operational failure). It has no
  catch-all fallback: implementation exceptions reach the `haute` group, an incident whose
  record keeps their original traceback.
- `CiSecretsError` is the deploy-secrets steps' one failure: `haute ci secrets` makes it a Click
  error, `POST /api/git/ci-secrets` a 400 with its message, and `push_with_ci_secrets` the
  `problem` of the response's `ci_secrets`, never a failed push. Anything else, a
  `GitError` from the remote inspection included, propagates.
- `CiPipelineError` is the pipeline step's one failure: no sign-in Azure DevOps takes
  (`NotSignedInError`: no `az`, an `az` that fails or outlasts its timeout, and none made in
  the browser), a refusal, no connection, and an answer that is not JSON or not the
  shape asked for. `pipeline_after_push` makes each the `problem` of the response's
  `ci_pipeline`, never a failed push, and `POST /api/git/pipeline-sign-in` a 400 with its
  message. Anything else propagates.
- Browser auto-open is the one explicit UX fallback: `_helpers._open_browser` catches a
  launcher exception or false return, prints the URL for manual opening, and does not stop
  the server. This does not substitute data or hide a server failure.

## Testing

- `tests/test_starter_pipeline_e2e.py` — hermetic `haute init` scaffold test proving the blank
  generated pipeline parses with the configured name and zero nodes, and that its generated test
  suite passes without source data.

Tests live under `tests/` as a flat set of `test_cli_*.py` files (plus `test_cli.py` and
`test_cli_no_shadow.py`), using `click.testing.CliRunner` for end-to-end command invocation and
direct calls into `handle_*` functions for unit-level coverage. `unittest.mock.patch`/`MagicMock`
stub external systems (MLflow, the Databricks SDK, `uvicorn.run`, `subprocess`, `webbrowser`);
no test hits a real deploy backend or remote endpoint. Port-conflict tests bind real loopback
sockets; other SDK/HTTP/uvicorn/subprocess/browser calls are mocked. Filesystem state goes through
pytest's `tmp_path`, and tests that need a specific cwd use `monkeypatch.chdir`.

Key files and what they cover:
- `test_submodel_instances.py` — real `haute run` reports, run to each occurrence's
  scoring node: only executable nodes appear, by `<occurrence>/<node>`, with the columns each
  carries; nodes grouped into a submodel found by their names with the rows they gave before,
  an occurrence run to its first output, and the refusals of a shared name, a submodel without
  outputs and a name that fits nothing.
- `test_cli_architecture.py::TestHandleRunCallable` — the real executor on a small pipeline:
  only the target is collected, the output node is the default target, `--rows`, `--source`
  reaching the walk, and the refusal without an output node.
- `test_cli.py` — end-to-end `CliRunner` coverage per command (`--version`, `init`, `run`, `lint`,
  `smoke`, `serve`; `run` naming a failed node with its line), plus real-subprocess parity coverage for `python -m haute`, `lint` and `run` in a subprocess whose output pipe's reader has gone ending with exit 1 and nothing on standard error, `OutputClosed` outside `EXPECTED_FAILURES` while a full disk stays an `OSError`, and a command
  piped under a locale that is not UTF-8 writing its marks in UTF-8, an encoding
  `PYTHONIOENCODING` chose kept with a mark it lacks shown as `?`, and a stream a caller put
  in the process's place left alone; uses a shared `project_dir` fixture that builds a real
  minimal pipeline.
- `test_cli_examples.py` — `lint`, `run` and `deploy --dry-run` run whole through `CliRunner`,
  nothing patched, on every shipped example as an analyst copies it: each exits as the
  example expects, raises nothing to the command line and says no unrecognised failure, and a
  refusal is one error line (`reference_join`'s deployment; `model_lifecycle`'s untrained run
  a strict expected failure owned by `MLR-04`); and one example's request file of a value of
  another type, cut short, empty or with a byte-order mark answered alike by the run and the
  dry run, in the IO layer's words, the run adding the input's remedy.
- `test_project_finding.py` — every command's need (`HauteCommand.need`) against the
  specification's table, and every command on the table of projects: one reading or one
  refusal in the same words per need; a command without a row fails it.
- `test_cli_architecture.py` — structural/contract tests: `resolve_model_name` precedence,
  `model_name` optionality across `deploy`/`status`, single shared `resolve_pipeline_file`, that no
  CLI module reimplements ad-hoc pipeline resolution (AST/source scan), that every command has a
  `handle_*` function, and that Click command bodies stay "thin" (AST-inspected line/statement
  budget) versus the `handle_*` function doing the real work.
- `test_cli_helpers.py` — `_open_browser` (including the `webbrowser.open` failure path) and
  `_find_frontend_dir` walking-up-parents behaviour.
- `test_cli_impact.py` — `impact` end-to-end and edge cases: Databricks SDK not installed, "not found" vs. genuine-error classification for the
  first-deploy check, and, with no portfolio sample, the test quotes compared (their requests,
  segmented by their text fields) or, with none, a refusal; with `--staged`, the smoke test's
  record taken and the deploy's refused, a dataset of no rows refused before any request,
  staging changed during scoring failing with no record written, and the impact analysis's
  record written with its release code, which heads the report and ends the output.
- `test_ci_run.py` — `haute ci check-run` against a stand-in of each provider's API: GitHub
  passing on a first attempt with no artifact and on an attempt after one whose `Staging`
  job failed before its publishing step started (the step `completed` and `skipped`, or
  `queued` with no conclusion); refusing an earlier attempt whose publishing step succeeded
  although the artifact has since been deleted (the run's artifact list empty), one
  `completed` and `failure`, `completed` and `cancelled`, `in_progress`, and a conclusion the
  check does not know, the artifact found, a
  second page of jobs holding the step, a 401, 403 and 500, a timeout, an answer that is not
  JSON and a missing `GITHUB_TOKEN`; Azure DevOps passing a first attempt and one after an
  attempt that failed before publishing, on its `ArtifactNotFoundException` 404 alone, and
  passing an earlier attempt's publishing task `pending` with no result and one
  `completed` and `skipped`; refusing one `completed` and `succeeded` with the artifact since
  gone (the 404 answered), `completed` and `failed`, `completed` and `canceled`,
  `inProgress`, and a result the check does not know, and a timeline without the staging
  job, the artifact found, a 404 of another kind, a 401 and a
  timeout; GitLab and no CI refused naming the two providers; the token sent
  only to the provider's own address and never printed. `haute ci release-tag`: a Databricks
  record's `deploy/v<version>`, an app record's `deploy/<short commit>`, the checkout's
  without a record, and another step's record refused.
- `test_cli_status.py` — `status` output formatting and that catalog/schema from `haute.toml` are
  threaded through to `get_deploy_status`.
- `test_cli_deploy.py` — deploy CI gating, dry-run, resolution/validation/quote failures,
  exact resolved-object dispatch, dependency/unsupported-target errors, and suffix overrides;
  `--record` refused for a dry run, a target that does not promote and a suffix other than
  staging's, and otherwise writing the deploy's record from the result; `--from-staging`
  given a record path, refusing each other option it would not use; `--release-code`
  refused without `--from-staging`, an empty code refused naming `HAUTE_RELEASE_CODE`, a
  wrong one naming both codes, the right one in any case released; and the production
  record written with the release code.
- `test_cli_smoke.py` — Databricks polling loop (including the "not ready" retry path), the client
  built from the serving pair alone (BUG-22) and refused before any request without it, a failed
  update or a missing endpoint failing at once, HTTP smoke
  path, a planned target refused naming its key, each test quote sent as a request of its own on both
  transports, an expected output checked within tolerance into a Workbench Output's tables
  (and refused for two rows or a non-object answer), a failed request reported by its row
  while the rest are priced, and an unreadable file; with `--staged`, the deploy's record
  taken and every other refused, the quotes sent to the recorded revision's address and not
  the app's, staging changed before scoring refused with no request sent, staging changed
  during scoring failing with no record written, a failing quote writing none, and the
  smoke test's record written on a pass; `--record` without `--staged` a usage error.
- `test_cli_ci.py` — `ci secrets`: every secret set from `.env` on `gh`'s standard input and never
  printed, `.env` winning over the environment that fills its gaps, an unset or placeholder value,
  a pair Databricks refuses (its token redacted) and a `gh` failure each setting nothing or
  failing, `--no-verify`, `--check` either way, no `gh`, and another provider given the names;
  `ci update` rewriting edited and missing generated files, writing a missing `.python-version`
  for every provider and following a change of provider;
  `ci registry-host` printing each host, an empty line for a local container image, and
  refusing an empty registry for a workbench project or a container platform target in the
  push's words, the generated login step stopping on it; a mistyped `[deploy] target` refused
  in one sentence naming it by every command that reads it;
  `init` naming the secrets the first deploy needs, and for an Azure DevOps project
  signing in to Azure the service connection in their place; `ci update` writing `[ci]
  runner` into every job, refusing a runner or a connection the files cannot hold and an
  Azure DevOps workbench naming no connection; `ci secrets` telling such a project it has
  none; `ci update` refusing `[ci] requirements_lock` with GitLab, writing nothing, and on Azure DevOps writing the pipeline with its `packageLock` parameter and lock check and saying the editor's Push starts the run; `ci update` with `[ci] requirements_lock` on, a released Haute running, raising a pin
  of an older one and saying so, leaving a requirement that needs no raise byte for byte,
  refusing in words a requirement asking for a newer Haute with nothing written, a missing
  `pyproject.toml` refused only with the setting on, a text that does not read refused in
  words, and, with a development build running, leaving one that needs no raise and refusing one that does
  (`0.0.0-dev` among them, never told a release is newer); and a ratchet failing when a
  module other than `_ci_update.py` and `_init_cmd.py`, the two that ready the haute
  requirement, calls `ci_files` or `workbench_ci_files`. The raise itself, its lower bound
  alone, every requirement a project splits by markers and each refusal, is held through the
  editor's offer in `tests/test_ci_lock_offer.py` (specs/git-integration).
- `test_ci_secrets.py` — the deploy's secrets on Push, through `POST /api/git/push` and
  `POST /api/git/ci-secrets` against a local bare remote that `remote_secrets` is told is a
  GitHub repository, with `gh` stubbed at its subprocess boundary: a first publication sets
  every missing secret before the default branch's receive session (one log written by the
  `gh` stub and the remote's pre-receive hook) and overwrites none; an unset or placeholder
  value, a refused pair and a failed `gh secret set` each report `missing` with the problem
  while the push still lands; no `gh` and a failed listing report `unknown`; a later Push lists
  and sets nothing; a secret someone sets during the Databricks check is left as it is, on
  Push and on Set from .env; a malformed `haute.toml`, an undecodable `.env`, an unknown
  target and an unpinned container image each report `unknown` and the push still lands; Set
  from .env sets the missing ones, for a remote whose URLs name its repository in another
  case too, and is a 400 for a remote off GitHub, one pushing to another repository, settings
  it cannot use or any failure; a remote off GitHub, one pushing elsewhere and a GitLab
  project run no `gh`.
  `github_repository` reads each URL form and refuses other hosts and shapes; `run_gh`
  redacts a value from `gh`'s message and turns a timeout into `CiSecretsError`.
- `test_ci_pipeline.py` — the pipeline and its pull request policy on Push, through `POST
  /api/git/push` against a local bare remote that reads as a repository in Azure Repos, with
  `az` stubbed at its subprocess boundary and Azure DevOps at the opener its requests go
  through, answering in the shapes the service gives: a Push to a repository with neither
  asks `az` for the token only once the branch has landed, then makes the pipeline and a
  policy that is enabled, not blocking and scoped to that repository's `main`, the exact
  bodies asserted; the next Push, and a repository whose pipeline (recorded with a leading
  `/`) and policy someone made, make nothing and change nothing; a policy for another
  pipeline and a deleted one do not count; a refused policy reports `missing` with Azure
  DevOps' message, the pipeline made and the push landed; a refused pipeline asks for no
  policy; a disabled policy and one queued only by hand are left so and said, as is a
  pipeline that is paused or disabled, with or without a policy, and none is given a policy;
  the policy is made for the first of the file's pipelines that starts runs, and a working
  policy of any of them makes nothing; a pipeline and a policy past a listing's first page
  are found, a later page that cannot be read and a listing that never ends report
  `unknown` and make nothing more; a real `az` that starts a child and never answers is
  ended with its child within the timeout; no `az`, an `az` with no sign-in, one
  that outlasts its timeout, cannot run or answers no token, a 401 or a redirect, a refusal
  that says nothing, no connection, an answer that is not JSON or not the repository and
  pipelines that are not pipelines each report `unknown` and the push still lands; policies
  that cannot be read report `unknown` with the pipeline made; a pipeline Azure DevOps does
  not answer with reports `missing`; the token is in no response, and the opener the
  requests go through answers a redirect without following it; a remote outside
  Azure Repos, one pushing to another repository and the team's own pipeline file get no
  report and run no `az`. `azure_repository` reads each URL form and refuses other hosts and
  shapes; `branch_file` and `commit_file` read a committed file with its path from the repository's root, a commit answering for itself whatever its branch became.
- `test_cli_ux.py` — cross-cutting UX contracts: shared `ENDPOINT_SUFFIX_HELP` string reused across
  commands, `train` progress-bar flushing,
  Windows pre-commit chmod skip (for the tracked hook and the copy installed where git runs
  hooks, git's answer given, since git runs through Windows' own process API under that
  platform). `test_cli_init.py::TestTheHookReachesEveryCloneExecutable`
  holds the hook 100755 under `core.fileMode=false` after a first init, the editor's seed and
  a re-run (untracked, or tracked without its bit), and
  `test_git_core_commands.py` fails on a `git add` outside `stage_paths` or a save commit
  by pathspec anywhere in `src/haute`.
- `test_cli_cleanup.py` — `_node_env` failing loudly without Node, single-call browser opening,
  `_find_frontend_dir` raising when absent, that `smoke`'s error style matches project convention,
  single-source-of-truth staging suffix resolution for `impact`.
- `test_cli_fail_loudly.py` — TOML-aware `pyproject.toml` parsing edge cases, structural (not
  substring) `haute` dependency detection, the exact wording of the missing-static-build install
  instruction, CI-provider detection, `serve` port-conflict detection, `impact` skipping
  production only on the workspace's NotFound or, over HTTP, against a real local origin with no
  `deploy/` tag (production then never contacted), and after a tagged release failing on a 404, an
  authentication failure, a timeout, no answer, an unset address or tags it cannot read.
- `test_workbench_rollout.py` — `haute app rollout` end to end through the CLI against a fake
  host and transport (specs/workbench, Testing).
- `test_workbench_impact.py` — `haute app impact` end to end through the CLI against fake
  hosts and a transport answering as two apps (specs/workbench, Testing).
- `test_cli_init.py` — full scaffold structure, project naming, every `--target`/`--ci` combination,
  the printed summary, `_ensure_haute_dependency` behaviour and its TOML-safety edge cases
  (including a real `mypy .` run under the scaffolded `[tool.mypy]` resolving `rating/main.py`'s
  imports of its own `utility` and `modules`), the extras added to a listed `haute`
  requirement, a new project keeping the starter files already there, a `pre-commit` hook
  that is not Haute's kept, the hook installed where git runs it (a linked worktree's main
  repository; nothing for a `.git/hooks` folder outside a repository, or with `core.hooksPath`
  set, which the summary names), and
  the re-run: `rating/` and `tests/` left byte for byte, every file the re-run writes named and recorded from one list (`.gitattributes`, `.gitignore` and `.python-version` deleted and written again among them), `haute.toml` written afresh keeping
  `[project] name`, each question defaulting to the project's current answer (with and
  without a terminal) and one it holds no answer to refused without its flag, a malformed
  `haute.toml` refused before any question, stale CI-file pruning (another provider's and the
  other kind of project's, a team's own file at one of Haute's paths left, `test_cli_ci.py`
  holding the same for `ci update`), the kind of project switched both ways naming the nodes to
  replace, and a changed database writing `connections.toml` afresh while an unchanged one
  keeps it unasked; and a workbench project: its `haute.toml`, connections and workflows for
  each database and sign-in, the questions asked at a terminal and their defaults, and the
  flags refused without one. `TestInitWithoutUv` holds `[ci] requirements_lock` on where uv is
  not on `PATH` and kept by a re-run, a re-run with it on raising an existing pin of an older
  Haute in `pyproject.toml` with its extras kept, a new project's bare `haute` left as it is,
  a requirement asking for a newer Haute refused before anything is written, an Azure
  DevOps project given it too, its pipeline holding the `packageLock` parameter and the next
  steps naming the run the editor's Push starts, a GitLab project left with it off and told
  why, and a re-run that moves a project with it on to GitLab leaving it off.
- `test_cli_no_shadow.py` — regression guard that `haute.cli` imports as a package and is not
  shadowed by a same-named module.
- `test_cli_serve.py` / `test_cli_train.py` — additional `serve`/`train` scenarios beyond what
  `test_cli.py` covers.
- `test_cli_lint.py` — lint edge cases beyond the happy path already covered in `test_cli.py`,
  and the pipeline `haute init` writes, an automated and a workbench project's, passing.
- `test_docs_accuracy.py` — extracts every `haute <command>` shown in the
  deployment guides/README and compares it with the command names emitted by
  root `haute --help`; a phantom-command fixture must fail the same helper.

Known gaps: no test boots a real Vite subprocess or uvicorn server. Readiness/open ordering and
`finally` cleanup after a mocked uvicorn interruption are covered, but no test invokes the
registered SIGINT/SIGTERM callbacks themselves. No test snapshots the root plus all ten generated
Click help surfaces, so defaults/types can drift; notably `serve` help currently omits its effective
port-8000 default.
