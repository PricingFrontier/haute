# Git Integration — Low-Level Specification

## Module map

| File | Responsibility |
|---|---|
| `src/haute/_git.py` | Stable import facade. Re-exports the route/public Git API and exception taxonomy from the cohesive domain modules below; owns no subprocess, mutable state, cache, or branch transaction. |
| `src/haute/_git_core.py` | Sole Git command and repository-mutation boundary: exception taxonomy, prompt-proof subprocess adapters, fetch serialization, ref validation and branch-pair naming (`_free_pair_name`), guardrails, the classification of every git command it runs as one that moves a local ref or not (`_moves_local_refs`, refusing one it does not know) and the refusal of a ref move outside a recorded operation's step or a save's one commit (`_ref_moves_permitted`, `_save_commit`), immutable object/ref queries, content-addressed primitive caches (including parsed graph-log rows), and the tree fence every working-tree-rewriting command runs through (`_rewrite_tree`, `_tracked_changes`, `GitFilesInUseError`), and `_tree_with(base_tree, entries, cwd)`, a tree made from *base_tree* with each path set to a mode and blob or removed, in a scratch index of its own, removed after, which a bring-in's merged tree and a save of the project's own files are built with. Domain modules depend on this layer; it depends on none of them but the clone-state leaf, whose operation record its lock decorator reads. |
| `src/haute/_process_tree.py` | The process-tree deadline the Git command core and the Azure CLI's chokepoint (`src/haute/_ci_pipeline.py`, [cli](../cli/low-level.md)) share: `run_process_tree` runs a command with closed stdin and, at its timeout, kills every process it started before draining the output pipes (`_communicate_until`), a session's process group on POSIX and a job object the command joins before it runs on Windows (`_job_holding`). It owns no tool's arguments, environment or errors. |
| `src/haute/_git_operation.py` | Recorded operations: `Operation`, the ordered steps of a git action that moves a ref (ref transactions, checkouts, a fast-forward, file writes, HEAD, the recorded working branch, trash entries), its record in `.haute/operation.json` written before the first step and removed after the last, the commit point, and `recover`, the one routine that finishes or puts back an operation from its record, for a caught failure and for Retry alike. Its files are named from the repository's top level and its file commands run there, wherever the project sits in the repository. It is the only module whose code runs a ref-moving git command. |
| `src/haute/_git_setup.py` | Repository and clone setup: repository readiness, identity, default/working-branch association, unborn-repository seeding, and Git preferences. |
| `src/haute/_git_transactions.py` | Working/ledger branch-pair transactions: path-scoped saves (`commit_save`), the save that writes a project's own files (`save_project_files`: what is on disk recorded first, the save built with plumbing before any file or ref changes, then the save history moved and the files written from it as one recorded operation; A save that writes the project's own files, below), invariant checks, the sweep of unrecorded project files, milestone merge/ref transaction, version restore, and branch creation/fork replay, each a recorded operation, and Retry of an interrupted one. |
| `src/haute/_lint_refusal.py` | `explain_lint_refusal`: a milestone refused by the scaffolded pre-commit hook, said node by node from ruff's concise diagnostics (`lint_problems`, `LintProblem`), each line quoted, with the fix-or-`noqa` instruction and `REFUSAL_GUIDE_URL`; nothing for output holding no diagnostic. |
| `src/haute/_git_read_models.py` | Immutable panel read models for repository/working-branch readiness and managed working-branch listings, and the project-file reads behind the Pipeline files panel: `pipeline_file_states` (how each file in a folder stands against version history: `new`, `changed` or `ignored`) and `ignore_rule` (the `.gitignore` rule that ignores a path). It performs no mutation or fetch. |
| `src/haute/_git_history.py` | Immutable history projection and safe historical materialisation: milestones, ledger saves, commit context, forest topology, use of the core's object-addressed log cache, and bounded archive extraction. |
| `src/haute/_git_remote.py` | Deliberate remote synchronization and transport: remote configuration/listing, clone/bundle flows, pair divergence, fetch, push/bootstrap, fast-forward, branch-away resolution, the remote's default (`remote_default`, the one resolution Push, starting from the latest default and bringing it in share), teammates' branches (`remote_branches`, `refresh_remotes`) and opening one (`open_remote_branch`, which hosted storage's restore of a cloned project calls). It uses the core command boundary and never owns clone-state files. |
| `src/haute/_git_sign_in.py` | A remote's access and the one remote command that may ask the analyst anything: `remote_access` (the git panel's prompt-free check, `_check`: an ls-remote of the remote's HEAD and, when the clone has a commit, the dry run of a push, under the one `_ACCESS_TIMEOUT_SECONDS`, answered as a `GitRemoteAccess`) and `sign_in` (the same check with the credential helper's interaction allowed, one at a time, under `_SIGN_IN_TIMEOUT_SECONDS`, refused in hosted mode). It holds no lock and moves no ref. |
| `src/haute/_azure_devops_sign_in.py` | The analyst's own Microsoft sign-ins to Azure DevOps, made in the browser and held in this process's memory, one for each organization: `sign_in(organization, tenant, accept)`, which opens the page, waits, and holds the sign-in once *accept* has taken its token; `held(organization)`, the `HeldSignIn` a Push uses, whose `token()` is renewed as it ages and never asked for and whose `drop()` lets it go; `clear`, the test suite's reset. Its one failure is `SignInError`, in the library's or Microsoft's own words, redacted. It asks through azure-identity over the certificates and proxy this computer uses, and knows nothing of repositories or the panel: `src/haute/_ci_pipeline.py` ([cli](../cli/low-level.md)) says who may sign in, what a sign-in must reach and when the panel offers one (Signing in to Azure DevOps' pipelines, below). |
| `src/haute/_git_merge.py` | Bringing in a remote's default: `check_bring_in` (the authoritative fetch, the refusals, the merge worked out without changing the project) and `bring_in` (the choices applied, the merged tree built in a scratch index (`_git_core._tree_with`), the one-parent save and three-parent milestone made with `commit-tree`, the `bring-in` recorded operation). Merges with `merge-tree --write-tree`; never runs `git merge`, never touches the real index before the operation's file write. |
| `src/haute/_pipeline_merge.py` | The node-by-node three-way merge of the project's pipelines as one: each version read with the strict parser from a scratch folder (`read_version`), the files the save owns for them (`pipeline_set_paths`), nodes, connections, positions, submodel interfaces and module parts compared, conflicts named (`GitMergeConflict`), and, once chosen, the merged graphs (`PipelineSetMerge`), which the bring-in writes through the save. Pure over its three inputs; no git subprocess, no ref or project file. |
| `src/haute/_git_archive.py` | Local branch-pair archive lifecycle: archive, delete/tombstone, undelete, un-archive and repair, each a recorded operation. |
| `src/haute/_git_lock.py` | Reentrant per-repository mutation-lock registry shared by the engine and clone-state helpers. Uses a bounded marker-aware identity cache, a stable project-path key across `git init`, a common-Git-directory key for linked worktrees, and weak lock values so idle repositories are evicted. It never invokes Git. |
| `src/haute/_git_state.py` | Per-clone, untracked JSON state under `<project_root>/.haute/`: working-branch association (`state.json`), UI preferences (`prefs.json`), last-pushed SHAs (`pushed.json`), delete tombstones (`trash.json`), and the record of a git operation in progress (`operation.json`, read by `read_operation`, worded by `operation_words`). Fail-soft parsing plus lock-scoped atomic replace; no git subprocess calls. |
| `src/haute/_git_package_lock.py` | The package lock CI made for a project whose computers bar uv (`[ci] requirements_lock`), and Push's take-in of it. `LOCK_FILES` and `KEY_FILES`; `lock_key(blobs)`, a SHA-256 of the three files' blob ids (`none` for one absent); `head_blobs` and `disk_blobs`, the ids HEAD holds (read as `HEAD:./<name>` from the project's folder, which may sit in a folder of its repository) and `git hash-object` gives for the files on disk. `prepare_ci_lock(remote, project_root)`, the editor's prepare half outside the repository lock: none when the setting is off or `[ci] provider` is not one whose runs keep a lock Push reads (`_lock_provider`, `CI_LOCK_PROVIDERS`: `github` and `azure-devops`), `[ci]` read as `CIConfig` reads it (a provider left out is `github`, as the offer and `haute ci update` write it), the project has no working branch or `pyproject.toml`, or the remote is not one of the project's (`_remote_names`); otherwise the remote's branches fetched as Push's own fetch does (`_fetch_refs`), its failure raised in its own words, which Push answers `not-taken` with (second branch review X4-5, confirmation round), none when the remote holds no working branch or its tip is not in the clone's working branch's history (`_is_ancestor`); then the provider's reader for the working branch (`reader.run_lock`), the one in `src/haute/_ci_lock_run.py` for GitHub (The lock a CI run kept, below) and the one in `src/haute/_azure_lock_run.py` for Azure DevOps (The lock an Azure DevOps run kept, below), each held to the same lock afterwards: none when no run of a commit the branch holds kept a lock or the lock is what the files on disk hold already, `CiLockNotTakenError` when its key is not the key of the files on disk ("The package lock CI made is for other files than the project's: pyproject.toml or a lock file changed since the push CI locked. Commit and Push them, and once CI's Package lock run has finished, Push again.") or the run's lock could not be read, else a `CiLock` (the remote, the working branch, the remote's tip as fetched and the commit the run was of, the key, the two files' bytes by name, and the run, named for the log). `take_in_ci_lock(lock, project_root)` (`_serialized_mutation`), the apply half, which holds the lock to what it was read for before anything is written: the working branch no longer the lock's, the remote's copy of it, as the prepare half fetched it, no longer the tip the lock was read with or no longer in the working branch's history, or the run's commit no longer in the working branch's history (a tab or a terminal moved the project while the run was read), and the files on disk read again under another key, each take nothing and write nothing (none); so does a checkout on neither the working branch nor its save history (a terminal moved it); the lock's bytes saved and written through `_git_transactions.save_project_files` as the `take-in-lock` operation (a refusal for a lock file that is a link), then `merge_to_working` with "Lock the project's packages" when the save's parent is in the working branch's history, that is when the save history holds nothing beyond the lock. The save changes the two files alone; a project file in no save yet, or a lock file changed by hand, is recorded by the first save as a save of its own, which leaves the lock a save. It answers a `GitPackageLock` of `committed` or `saved`; a milestone refused after the save (a `GitError`, git's or Haute's own, with no operation's record left) answers `saved`, logged, since the save stands. A stop between the save and the milestone leaves the lock a save for the next Commit, as a lock taken over other saves is; the next Push finds the files hold it and takes nothing. Nothing is taken when the remote's copy of the working branch or its save history, as just fetched, holds a commit the clone lacks, since that push is refused and a milestone made first would leave Catch up refusing too. No git object is read for the lock: its bytes come from the artifact, checked whole before either is written (second branch review P04-3). |
| `src/haute/_ci_lock_run.py` | The lock a GitHub Actions run of the analyst's commit kept, read through GitHub's API with the analyst's own sign-in (The lock a CI run kept, below). `run_lock(remote_url, working, project_root)`: a `RunLock` (the key, the two files' bytes by name, the commit the run was of, the run named for the log), none when no run of a commit the working branch holds kept a lock, `CiLockNotTakenError` in words for every reading that fails; `_git_credential`, the sign-in Git holds; `_github_run_lock`, the run and its artifact; `_lock_files`, the artifact's zip held to what `haute ci lock` writes. |
| `src/haute/_azure_lock_run.py` | The lock a Package lock run of the project's Azure DevOps pipeline kept, read through Azure DevOps' REST API, and the starting of such a run once a Push has landed (The lock an Azure DevOps run kept, below). `run_lock(remote_url, working, project_root)`, as the one in `src/haute/_ci_lock_run.py`; `lock_run_after_push(remote, project_root, working, tip) -> GitPackageLock | None`, which starts the run of the branch and commit a Push published where the branch needs one and says what is awaited; `_signed_in`, Git's sign-in then the analyst's own (`_ci_pipeline.as_the_analyst`); `_lock_runs`, the branch's Package lock runs; `_artifact_zip`, the zip behind its one redirect. It asks through `_ci_pipeline`'s session (`_Session`, which carries either sign-in), `_ask` and `_every`. |
| `src/haute/_ci_lock_offer.py` | The editor's offer to have CI make the package lock (`[ci] requirements_lock`). `offered(project_root)`: true in a local session (`_project_storage.state_volume_configured()` false) with no uv on the path (`shutil.which`), a working branch chosen, a `[ci]` table that reads (`CIConfig.from_settings`, `[ci]` alone: a deploy setting the deploy configuration refuses, an unpinned container base image say, is not this question), a `[ci] provider` of `github` or `azure-devops` (`CI_LOCK_PROVIDERS`; GitLab has no CI lock), the setting off, the offer not declined since the server started (`decline`, kept by project root under a lock; `clear` is the test suite's reset), and no operation's record there (`read_operation` answers none: an interrupted clone is offered nothing until Retry, which may leave the setting on); never raises. `turn_on_ci_lock(project_root) -> CiLockTurnedOn`: the files worked out first (`_plan`), then, inside the route's tree-rewriting block, the changed files written and the stale ones removed as one save, "Have CI make the package lock", through `_git_transactions.save_project_files` as the `ci-lock` operation, which holds every path to the project's rules and records each as it is first, before anything else changes. What it raises is told apart by whether the operation's record is there after it (`read_operation`), never by reading the save history's tip: with no record, nothing of the save is left, and `ProjectWriteRefusedError`, `GitFilesInUseError` and an operating-system error are `CiLockError` refusals (the path rules' words; "The files could not be written, so none was changed: <their words>" for the other two), while any other git failure propagates as every git failure does (Haute's own words as they are, git's sanitised at the HTTP layer); with the record there, the clone is interrupted and Retry decides whether the save stands, so it is `CiLockError` "<`interruption_message(record)`> Choose Retry to finish it or put it back.", the cause chained and logged. Nothing after a finished save raises (second branch review X5-1's "saved, then failed" has no case left): the empty GitHub folders are then removed (`_ci_update.remove_empty_github_folders`, which leaves a folder reached through a link; a folder it cannot remove is logged, since git records no folder). The plan is `haute.toml` with the key set (`_project_settings.settings_text_with`), `_ci_update.ci_update(..., requirements_lock=True)`'s files, `stale_ci_files` to remove, and, among those files, `pyproject.toml` when `ci_update` raised its haute requirements (`CiUpdate.haute_requirement`): the one preparation `haute ci update` and `haute init` make too (specs/cli, the `src/haute/_ci_update.py` row; second branch review P05-3), which raises every haute requirement in `[project].dependencies` (each one a project splits by markers) to `>=` the running version when any Haute uv.lock locks is older, or when the requirement's specifier does not contain it whatever the lock holds, its lower bound alone, keeping an upper bound, an exclusion, the extras and the markers (second branch review P05-1, P05-2). The plan refuses a development or local version of Haute itself, before `ci_update`, whether or not a raise is needed, since no package index serves it. `CiLockError` carries each refusal: the deploy settings' own refusal (a `DeployError`, since the CI files are written from them), a development or local version, each `HauteRequirementError` said of this editor's Haute and turning it on (`said`): a newer locked Haute (any of the versions a lock split by markers holds), a requirement asking for a newer one or one raising its lower bound cannot satisfy, no haute requirement in `[project].dependencies`, one taken from a link or a `[tool.uv.sources]` entry that is more than a package index, and a `pyproject.toml` that does not read; every other `CiUpdateError` in its words, a generated path whose file Haute did not write (`is_haute_ci_file`), a path that is a link or leads out (in the path rules' words), a file that could not be written, no working branch, no git identity. `CiLockTurnedOn(files, haute_requirement)`: the paths recorded, and the requirement written when it was raised. |
| `src/haute/_lock_notice.py` | Whether an editor git action changed the project's `requirements.lock.txt`: `look` reads the file at a project's root as bytes, absent, or unreadable with the reason (never raising), `notice_for(before, after)` names the change (`changed`, `removed`, `unreadable`, or none), and the server's notices by project root (`record`, `pending`, `dismiss`, under a lock) until dismissed or the server stops. Local sessions only: a hosted session's packages are its app's, not the project's file's. |
| `src/haute/_gitignore_guard.py` | Shared `.gitignore` deny-list owned by [sandbox-security](../sandbox-security/low-level.md) and append-only `ensure_gitignore_guards()` used both by project initialization and unborn-repository seeding; preserves tracked `*.haute.json` sidecars while excluding per-clone/cache/data/venv state. |
| `src/haute/routes/git.py` | FastAPI router at `/api/git`. One `def` (sync) handler per Git endpoint, each a thin call into the Git domain; a git error the route does not map itself is answered by the server API's failure answers. The `/api/git/storage/*` endpoints hosted in this router are owned by [hosted-project-storage](../hosted-project-storage/low-level.md). `POST /api/git/push` publishes through `haute._ci_secrets.push_with_ci_secrets`, and `POST /api/git/ci-secrets` is `set_missing_ci_secrets`; the deploy's-secrets step they add is owned by [cli](../cli/low-level.md). |

## Key types and data structures

All public types are Pydantic models defined in `src/haute/schemas.py` (not owned by this
component but returned directly by `_git` functions — no dataclass-to-dict-to-model
conversion in the routes).

**Exceptions** (`_git_core.py`, re-exported by `_git.py`), forming a strict hierarchy:
- `GitError(HauteError)` — base; wraps raw subprocess stderr.
  - `GitDomainError(GitError)` — hand-written, safe-to-surface message.
    - `GitGuardrailError(GitDomainError)` — guardrail block → HTTP 403.
    - `GitBlockedError(GitDomainError)` — git refused for a cause outside Haute that its
      message names (`_blocked_by`), carrying `cause`: `lock` ("Unable to create
      '<path>.lock': File exists"), `untrusted-folder` ("detected dubious ownership"),
      `damaged-config` ("bad config line <n> in file <file>", or "bad boolean config value
      '<value>' for '<setting>'") or `signing`, read only of a
      command that commits (`commit`, `commit-tree`), since an SSH key's words can be a
      push's ("failed to sign the data" from gpg or gpgsm; for the SSH format, no
      `user.signingkey` set, "Couldn't load public key", "No private key found for public
      key", a key that asks for a passphrase, an `ssh-keygen` too old to sign). Its message says the cause and what to do: "Another git program is
      using this project's repository: git found its lock file <file>. Wait for it to
      finish, then try again. If no git program is running, one that stopped left the file
      behind: delete <file>, then try again."; "Git does not trust this project's folder,
      because another account owns it (as on a network share), so it will not work in it.
      To trust the folder, run: git config --global --add safe.directory <the value git
      proposes>"; "Git can't read its settings: line <n> of <file> is damaged. Correct or
      remove that line, then try again." (for a setting that is neither true nor false: "Git
      can't read its settings: <setting> is set to '<value>', which is neither true nor
      false. Correct it, then try again."); "Git is set to sign every commit, and this one
      could not be signed, so nothing was recorded. Check that the signing key git uses is
      available and signs without asking for a passphrase, then try again." A file inside
      the project is named relative to it.
    - `GitUnrecordedFilesError(GitDomainError)` — an operation that replaces the project's
      files refused over files off version history (`_assert_way_clear`), carrying `files`;
      HTTP 409 `unrecorded_files`.
    - `GitTransactionError(GitDomainError)` — a recorded operation `recover` can neither
      put back nor finish: its refs are where no step of its record leaves them ("<operation>
      stopped part-way, and its branches have moved since. Inspect the repository before
      retrying."), git refuses the transaction that would set them ("<operation> could not
      be put back." or "finished."), or the record cannot be read. The record stays, and
      the operation's own failure is its cause. The milestone's hook pass raises it too
      when the hooks' operation cannot put HEAD back on the ledger.
    - `GitInterruptedError(GitDomainError)` — a git action asked for while
      `.haute/operation.json` is there: "<operation> stopped part-way. Choose Retry first."
      Every `_serialized_mutation` raises it once it holds the lock; Retry, identity and
      preferences (`_serialized_while_interrupted`) do not.
    - `GitHistoryReadError(GitDomainError)` — history git could not read (a milestone list
      or a range of saves), or historical archive/extraction/parsing could not produce a
      trustworthy pipeline graph.
    - `GitRemoteUnavailableError(GitDomainError)` — a deliberate remote read (inspection, the
      expected default's fetch, Catch up's and Spin off's refresh) or push could not reach
      the remote: a timeout, a launch failure, or a non-zero exit that is not a refusal.
      - `GitSignInRequiredError(GitRemoteUnavailableError)` — the non-zero exit was Git
        unable to read a username or password, or authentication failed (`_SIGN_IN_NEEDED`
        over stderr, in `remote_failure`). It carries `remote` and `host` (`remote_host`: the
        URL's host without userinfo, `None` for a URL with none). Message: "Sign in to
        <host> to reach '<remote>', then try again.", or with no host "Sign in to reach
        '<remote>', then try again.". HTTP 400 `sign_in_required`, its detail holding
        `remote` and `host`.
    - `GitPushRejectedError(GitDomainError)` — carries a `GitPushRejection`; constructed
      only by `_push_rejection()`.
    - `GitMilestoneForkError(GitDomainError)` — carries a `GitMilestoneFork`; constructed
      only by `commit_milestone()`.
    - `GitPendingSavesError(GitDomainError)` — a bring-in refused over saves since the last
      milestone; HTTP 409 `pending_saves`.
    - `GitMergeUnloadableError(GitDomainError)` — a Bring in whose merged pipeline does not
      load with the choices given, carrying the pipeline's path and the loader's message,
      which names the node; HTTP 400.

**Bring-in wire types** (`src/haute/schemas.py`). `GitMergeConflict {id, kind, module_file,
node, label, yours, theirs}`: *kind* is `"node" | "module" | "interface" | "submodel" | "pipeline" | "file"`;
*module_file* is the project-relative module file a node, module, interface or submodel
conflict is in (a pipeline's `.py` or a submodel's module), null for a file conflict; *node* the
node id for a node conflict, else null; *label* what the editor names it by (the node id, the
module file, the submodel's file, or the file conflict's paths joined with ", "). *yours* and
*theirs* are `GitConflictSide {state, code, settings, text, files}`: *state* is `"changed" |
"added" | "deleted" | "kept"` (`kept` only for a submodel or pipeline conflict's surviving
side); *code* and
*settings* the node's code and settings text for a node conflict, *inputs* its incoming
connections in order (each the source, with its ports when it has them), *text* the module code or the
interface as text for a module or interface conflict, each null where it does not apply or above
256 KiB, with `too_large` true then; *files* for a file conflict, one `GitConflictFile {path,
state, text, binary, too_large}` per path, else empty. `GitConflictChoice {id, take}`, *take*
`"yours" | "theirs"`, at most one per id. `GitBringInCheck.pipelines_merged` is true when the
pipeline set was merged node by node, and so whether `whole_pipelines` may be sent, conflicts or
not; `GitBringInCheck.unloadable` is a `GitMergeProblem {path, message}` when the rules' merge
left no conflict of any kind but does not load, else null.

**Branch-pair naming** (`_git_core.py`, re-exported by `_git.py`):
`LEDGER_SUFFIX = "-save"`. `ledger_name(working)` /
`working_name(ledger)` are pure string transforms and inverses of each other.
`branch_category(branch)` classifies any branch name into `"protected" | "ledger" |
"working"` by checking membership in `_protected_branches()` first, then the ledger-suffix
pattern; anything else is a working-branch candidate. `is_eligible_working_branch` and
`_assert_eligible_working` build on this classification. `_assert_eligible_working` first
refuses a name `_branch_name_problem` finds git cannot use. That check names the first rule
broken, in words: empty; `HEAD` or `@`; a leading `-` or `/`; a space or a control
character; `~ ^ : ? * [ \`; `..`, `@{` or `//`; a trailing `/`, `.lock` or `.`; a part
starting with `.` or ending in `.lock`. The refusal is a `GitDomainError`, "'<name>' can't be
used as a branch name: <rule>. Use letters, numbers, dashes and slashes.". A name the analyst
types (create, adopt-create, undelete under its own or another name) also passes
`_assert_new_branch_name` first: the same rules, then `git check-ref-format --branch` as the
authority, a name it refuses that the rules let through answering "git does not accept it as
a branch name". It then refuses, on every platform, a name with a part Windows keeps for a
device (`is_windows_reserved_filename`: `con`, `aux.v2`), "'<name>' can't be used as a branch
name: Windows keeps '<device>' for a device, so the branch could not exist there. Choose
another name.", and a name that cannot exist beside a local branch (`_branch_in_the_way`): git
keeps each branch as a file under `refs/heads/`, so a branch named as a folder of the name or
of its ledger (`motor` for `motor/renewal`), or one inside a folder either would be
(`team/home` for `team`), compared in any letter case as git on Windows and macOS keeps those
files, answers "'<name>' can't be used as a branch name: the branch '<existing>' exists, and
git can't keep both it and '<name>', since one would be a folder of the other. Choose another
name." Both refusals say "another name", which is what opens the branch manager's name box
for an undelete. A branch of exactly the name is each caller's "already exists". Un-archive
refuses a branch in the way of the restored name the same way ("Cannot restore '<name>':
… Delete '<existing>' first: Deleted keeps it, to restore under another name."), and
`_free_pair_name` (archive's `archive/<X>`, Spin off's aside) passes over a dated candidate
with a branch beneath it and refuses, naming it, a branch named as a folder of the stem
(`archive`), which is in the way of every candidate. All of these run before any git command
can fail on the name.

**Content-addressed cache keys**: every `@lru_cache`-decorated inner function
(`_merge_base_cached`, `_is_ancestor_cached`, `_first_parent_spine_cached`,
`_commit_parents_cached`, `_graph_log_cached`, `_tree_of_cached`)
takes `cwd_key: str` as its final argument — `str(cwd) if cwd else ""` — because a bare
path string is the explicit cache discriminator and two repos/worktrees sharing one
process must never share cache entries. (`Path` itself is hashable; string conversion is
not a hashability workaround.) `_FULL_SHA_RE` / `_is_full_sha()` gates the cached
path: only a full 40-hex SHA is guaranteed immutable; a ref name (branch, `HEAD`, a tag)
falls through to an uncached live subprocess on every call. `_get_default_branch` is also
uncached because the selected remote and its symbolic `HEAD` are mutable ref-name state.

**Domain import direction.** `_git_lock` and `_git_state` are leaves, and `_git_core`
imports only them. `_git_operation` imports the core and the clone state. Setup,
transactions, read models, history, remote synchronization, and archive lifecycle
may import those and narrowly import one another in the direction documented by the
control flows below; they never import the `_git` facade. `_git.py` imports domain modules
only to re-export their stable surface. This keeps the graph acyclic and prevents a second
subprocess or clone-state owner from appearing during future work.

**Process boundary.** `_git_core.py` is the sole module that imports or invokes
`subprocess` for Git, in the Git modules and everywhere else: a consumer outside the Git
component, such as the container deploy target's image tag, calls the core too, and a
repository-hygiene test rejects a Git argument list in any other subprocess-importing
module. Ordinary local commands use `_run_git`, `_run_git_ok`, or `_run_git_rc`.
Commands that need an explicit timeout, non-interactive remote environment, replacement
decoding, or binary output use the overloaded `_run_git_process` adapter. The adapter
returns an immutable typed result (`str` output by default, `bytes` when `binary=True`) and
translates only `subprocess.TimeoutExpired` into the core-owned
`_GitProcessTimeoutError`; operating-system and Unicode failures retain their native types
so each domain preserves its established fail/degrade policy. It launches through
`_run_process_group`, the core's one call of `haute._process_tree.run_process_tree`, the
deadline the Azure CLI's chokepoint shares ([cli](../cli/low-level.md)): with closed stdin,
it kills at the timeout every process the command
started before draining the output pipes (`_communicate_until`). On POSIX the processes share
a new session, so none has a controlling terminal, and `killpg` kills its process group. On
Windows git starts suspended (`CREATE_SUSPENDED`), joins a job object of its own
(`_job_holding`) and only then runs, so everything it starts belongs to the job, a child whose
parent already exited included, and `TerminateJobObject` ends them all. The job is not killed
when its handle closes, so a credential cache git starts outlives a command that finishes;
a git process the job cannot hold is killed before it runs, an `OSError` like a launch
failure. A transport's children therefore never outlive the deadline or hold its pipes open,
which Windows' pipe reader threads would otherwise wait on with the repository lock held. Text output is decoded as UTF-8 with the caller's error policy and universal newlines.
Domain modules never receive the `subprocess` module or construct a raw process call
themselves.

**Ref moves (`_git_core.py`).** Every git command the core runs is built by `_git_argv`,
which classifies it (`_moves_local_refs`) before anything starts. The refs that count are
HEAD and everything under `refs/` but `refs/remotes/`: local branches, the `version/`
labels under `refs/tags/`, and the trash pins under `refs/haute/`. Remote-tracking refs are
git's copy of another repository, which every fetch replaces, so a fetch or push that writes
only those, or a clone, moves none. `update-ref`, `branch`, `checkout`, `switch`, `merge`,
`reset`, `commit`, `rebase`, `cherry-pick`, `revert`, `pull`, `am`, `stash` and `worktree`
move refs; `symbolic-ref` with a new target or `--delete`, and `tag` other than a listing
(`-l`, `--list`, `--points-at`, `--merged`, `--contains`), move them. A `fetch` moves none
only when it follows no tags (`--no-tags`), applies no configured mapping (`--refmap=`)
and names every destination, each under `refs/remotes/`: by default git follows tags into
`refs/tags/`, and a remote's configured fetch refspecs, which may name any ref, update refs
beside the ones a command names unless `--refmap=` empties them. Its first operand is the
repository, a bundle's path on Windows holding a colon, and only the operands after it are
refspecs. Every fetch the core runs takes that form (`SAFE_FETCH`: `_fetch_refs`,
`fetch_bundle_refs`, the expected default's fetch): branches into
`refs/remotes/<remote>/`, and version labels into `LABELS_NAMESPACE`
(`refs/remotes/haute-labels/<remote>/version/`, `label_refspec`), beside the branches and
outside the clone's own labels. Read-only and index-only commands are
named one by one, and a subcommand the core does not know raises `GitError` naming it, so a
new kind of command is classified before it can run. A command that moves a ref raises
`GitError` ("git <subcommand> would move a ref outside a recorded operation") unless it runs
inside `_ref_moves_permitted()`, which only `_git_operation`'s steps and `recover` enter, or
is the one `commit` inside `_save_commit()`, which only `commit_save` enters. A structural
test holds both uses, and that `"git"` heads an argument list only in `_git_argv`.

**Remote commands are bounded where they are built.** `_git_argv(args, *, env=None,
timeout=None)` also refuses a command that talks to a remote (`_REMOTE_SUBCOMMANDS`: `clone`,
`fetch`, `ls-remote`, `pull`, `push`) unless *env* is a `_RemoteEnv` and *timeout* is set:
`GitError` "git <subcommand> talks to a remote: it runs under the remote environment and a
deadline". `_RemoteEnv` is a `dict` subclass that only `_remote_env` builds, so an inherited
environment that happens to set the same variables does not pass (hosted mode sets
`GIT_TERMINAL_PROMPT` for the whole process). Only `_run_git_process` hands `_git_argv` an
environment and a timeout, so no other runner starts a remote command.

**Remote environment (`_remote_env(cwd, *, interactive=False, inherit_askpass=False)`).**
Every remote command, best-effort or strict, runs with `GIT_TERMINAL_PROMPT=0`,
`SSH_ASKPASS_REQUIRE=never`, and `GIT_ASKPASS` set to the askpass Haute installed or to the
empty string. Hosted storage's `configure_git_credentials` installs its token helper with
`use_askpass(path)`. Git reads an empty `GIT_ASKPASS` as set, so it consults neither
`core.askPass` nor `SSH_ASKPASS` and runs no askpass program at all. One inherited from the
program that started Haute (VS Code's) is never run. Unless *interactive*, the environment
also sets `GCM_INTERACTIVE=never`. Git Credential Manager then answers with a credential it
holds, renewing it silently, or fails at once ("Cannot prompt because user interactivity has
been disabled.") instead of opening its sign-in window. Only `sign_in` passes
`interactive=True`, which leaves the helper's interaction as the analyst configured it. With
*interactive* the environment also sets `GCM_MODAL_PARENTHWND` to `_front_window()` when
that names one: the handle of the window at the front of the desktop (Windows'
`GetForegroundWindow`), in decimal, as Git Credential Manager reads it. Git Credential
Manager makes that window the owner of its sign-in window, before the console window it
would otherwise take, and Windows keeps a window above its owner. `_front_window()` answers
`None` off Windows and where no window is at the front, and the variable is then left as the
process inherited it. Git Credential Manager reads the handle as a 32-bit integer and ignores
one that is not (2.9.0), taking the console window as before; Windows' handles are within
that range in practice. No
setting here reaches a credential helper other than Git Credential Manager: one that asks by
itself (libsecret unlocking a keyring) is held only by the caller's deadline. With
*inherit_askpass* the environment leaves `GIT_ASKPASS` as the process inherited it. Only
`haute impact`'s `_production_released` passes it, for a command a CI job runs, whose runner's
askpass is how the job's credential reaches Git. When
the analyst has configured no ssh transport (`_ssh_command_configured`: `GIT_SSH_COMMAND` or
`GIT_SSH` in the environment, or `git config --get core.sshCommand` at the command's working
directory), it sets `GIT_SSH_COMMAND` to `ssh -oBatchMode=yes -oConnectTimeout=10`. A
configured transport is left as Git would run it, in Git's precedence, with nothing appended.

**A remote's failure (`remote_failure(remote, stderr, said, cwd, *, push=False)`).** This is
the one reading of a remote command's non-zero exit, in `_git_core`. Stderr matching
`_SIGN_IN_NEEDED` is a `GitSignInRequiredError` for the host the command went to
(`remote_host(remote, cwd, push=push)`: `git remote get-url`, with `--push` for a push, whose
address `remote.<name>.pushurl` may set apart; the first, when a remote has several push
addresses): `could not read (Username|Password) for`,
`unable to get password from user` (Git set never to ask, `credential.interactive=false`) or
`Authentication failed for`, Git's words under `_GIT_LOCALE_ENV`. Anything else is *said*,
the caller's own `GitRemoteUnavailableError`. Every strict remote read and push hands its
failing stderr through it: `_read_advertisement` and `_fetch_expected_default` through
`refresh_failed(remote, stderr)`, the pushes through `_push_failed`, and every `_fetch_refs`
caller. `_fetch_refs` answers `None` on success and the failure itself otherwise, so a caller
raises or reports what the fetch said. A timeout or a launch failure has no stderr and is
never a sign-in.

**Permission to push refused (`push_forbidden(remote, stderr, cwd)`).** Stderr matching
`_FORBIDDEN` (`The requested URL returned error: 403`, Git's words for a host that answered a
request 403) answers the clause "<host> refused permission to push to '<remote>' (HTTP 403)",
with the push address's host, or "'<remote>' refused permission to push to it (HTTP 403)" for
an address that names none; anything else answers `None`. It is never a sign-in, since Git
keeps the credential a 403 answered. `_push_failed` and the access check's dry run read it.

**The access check (`_check(remote, cwd, *, interactive, seconds)`, in `_git_sign_in`).** It
runs `_asks`, the read and with a commit the dry run, under one deadline, and stops at the
first that fails or outlasts it (`_Stopped`). The read's failure is `refresh_failed`. The
dry run's is, in order: a `GitSignInRequiredError` for the push address's host; a caution
when `push_forbidden` reads a 403, which stops nothing; nothing at all when Git ended with
status 1 (`_SOME_REFS_NOT_SENT`) and marked the offered ref `[rejected]` (`_REF_JUDGED`),
since Git then ran to the end and every push address answered for it to judge the ref; and
otherwise `_unreached`, a `GitRemoteUnavailableError` "Could not reach '<remote>' for a
push. Check your connection or credentials and try again." The status matters with several
push addresses: one that does not answer ends Git with 128 after an earlier one's
`[rejected]`, which is then no pass. A launch failure of the dry run answers `_unreached`
too. `_answer` turns what was found into the `GitRemoteAccess`, so a push service that did
not answer is `unreachable` from the check and from Sign in, and never `ready`. A command
that outlasts the deadline stops the check with no failure, and each caller answers it:
`remote_access` as `unreachable`, with the refresh words for the read and the for-a-push
words for the dry run, and `sign_in` as `sign_in` with the took-longer message for either,
so the analyst can press Sign in again.

**What a remote command said (`_remote_said(stderr)`).** Git repeats the remote's URL in what
it says of a failure, userinfo included, and a token often stands as the username ("could not
read Password for 'https://<token>@host'"). Every runner (`_run_git_process`, `_run_git`,
`_run_git_rc`) passes the stderr of a remote subcommand (`_REMOTE_SUBCOMMANDS`: `clone`,
`fetch`, `ls-remote`, `pull`, `push`) through `redact_sensitive_text` before it returns it,
so no log, incident or message built from it holds the credential, and `_SIGN_IN_NEEDED`
reads the same text.

**Per-clone state files** (`_git_state.py`), all siblings under `<project_root>/.haute/`:
`state.json` (`{"workingBranch": str}`), `prefs.json` (flat dict, currently one key:
`skipSwitchConfirm`), `pushed.json`
(`{"<remote>/<ref>": sha}`), `trash.json` (`{entry_id: {branch, branch_tip, ledger_tip,
working_pin, ledger_pin, was_archived, deleted_at}}`, capped at `_TRASH_MAX_ENTRIES = 20`,
insertion order = recency). An entry id is `<branch>@<UTC YYYYMMDDTHHMMSSZ>`, with `-2`,
`-3` and so on on a clash, and its pins are `refs/haute/trash/<entry_id>/working` and
`/ledger`. An entry written before ids were introduced is keyed by the bare branch name,
with no `branch` field. It is read with that name as its branch and its pins at
`refs/haute/trash/<name>` and `refs/haute/trash/<name>-save`. `operation.json` is the
record of a git operation in progress (`_git_operation.py`): `{operation, at, initial,
steps: [{kind, sets}], commit_point, files, wipes_caches}`. *operation* is one of `restore`, `catch-up`,
`select-branch`, `open-ledger`, `seed`, `create-branch`, `spin-off`, `archive`, `delete`,
`undelete`, `unarchive`, `repair`, `milestone`, `milestone-hooks`, `open-remote-branch`,
`bring-in`, `ci-lock` and `take-in-lock`, which
`operation_words` says as "Restoring a version", "Catching up", "Choosing a branch",
"Opening the working branch", "Making the first version", "Creating a branch", "Spinning
off a copy", "Archiving a branch", "Deleting a branch", "Restoring a deleted branch",
"Restoring an archived branch", "Repairing a branch", "Committing a milestone", "Running
the project's commit hooks", "Opening a teammate's branch", "Bringing in the latest
default", "Having CI make the package lock" and "Bringing in the package lock CI made". *initial* maps every slot the
operation changes, and HEAD and every branch HEAD names in any of its states whether the
operation changes them or not, to its value before the first step. Each entry of *steps*
gives its *kind* (`refs`, `checkout`, `fast-forward`, `files`, `head`, `branch`, `trash`
or `call`) and the slots it *sets*, in order, so the state after step *k* is *initial*
overlaid with the first *k* steps, and the steps whose kind writes files (`checkout`,
`fast-forward`, `files`) say which commit the files hold after each. A slot is `HEAD` (`"ref: refs/heads/<name>"` or a full SHA), a full ref name (a
full SHA, or `null` for no ref), `branch` (the working branch `state.json` records, or
`null`) or `trash:<entry id>` (the tombstone, or `null`); a step that sets none runs
something between two others (the hooks). *commit_point* is the number of steps after which
the operation goes forward, *files* the paths it writes, and *wipes_caches* whether it
clears `_VOLATILE_ARTEFACTS` once its files are in place. A record that cannot be read is
still an interruption, of an operation `read_operation` reports as `unknown`. Every writer holds the repository mutation lock, stages a complete UTF-8
document beside its destination, and atomically replaces the target. Every read-modify-write
helper holds that lock across both phases, preserving concurrent entries while readers
observe either the old complete document or the new complete document.

**Mutation-lock identity and lifetime** (`_git_lock.py`): the normalized absolute caller
path is a stable local key. Once `.git` exists, the resolved common Git directory is a
second key acquired after the local key; linked worktrees therefore meet on the common key,
while a mutation that began before `git init` still blocks a post-init mutation on the
unchanged local key. Path resolution and marker-aware identity lookup use separate bounded
256-entry LRU caches; the identity cache key includes the direct `.git` marker fingerprint.
In steady state a clone-state read performs one marker `stat` plus cache lookup, not
`resolve()` plus an ancestor walk and marker/`commondir` reads. The lock registry is a
`WeakValueDictionary`: active and waiting contexts retain a strong reference, while a
repository with no callers leaves no permanent registry entry.

**Gitignore guards** (`_gitignore_guard.py`): `GITIGNORE_GUARD_ENTRIES` is exactly
`.env`, `.haute/`, `impact_report.md`, `test_quotes_report.md` (the report `haute app build`
writes), `.haute_cache/`, `mlruns/`, `/files/`,
`/.cache/`, `.haute_build/`, `__pycache__/` and `.venv/`. `/files/` and `/.cache/` are
anchored to the project root, so the pipeline folder's `files/` stays versioned; an
unanchored `files/` or `data/` line in an existing project ignores it, and the project
fixes that line by hand.
`ensure_gitignore_guards(project_dir)` creates `.gitignore` with those lines when absent or
appends only missing exact lines under a `# Haute` block. Existing non-UTF-8 bytes are decoded
with replacement for membership testing. It deliberately does not ignore `*.haute.json`,
because pipeline position sidecars belong on the save ledger.

**`GitWorkingBranchResponse.state`** (computed by `working_branch_status`) is one of nine
literal values: `"git-unavailable"` (no Git binary on PATH; distinct from
`"no-repository"` so the UI does not offer init), `"no-repository"` (there is no Git
repository), `"blocked"` (a repository is there, but a probe raised `GitBlockedError`: a
folder git does not trust or settings it cannot read; `errors` holds its one message, and
the UI offers no init), `"interrupted"` (`.haute/operation.json` exists: an operation stopped
part-way, and `errors` holds one line naming it and up to five of its files, "<operation>
stopped part-way: <files>." or "<operation> stopped part-way." when it writes none; read
before every state below), `"unset"` (repository present, attached HEAD, no working branch recorded),
`"detached"` (HEAD has no branch; `head_sha` supplies the accurate commit context),
`"invalid"` (Git metadata or the recorded pair is missing / ineligible /
invariant-violating), `"divergent"` (attached HEAD is on neither the recorded branch nor
its ledger), or `"ready"`. This read is total for missing and invalid repository metadata;
transport/server failures remain non-200 responses.

**`GitWorkingBranchResponse.broken_pairs`** lists, in every state once a repository is
present, each pair a crash split (`_broken_pairs`, read from the same one `for-each-ref`
listing as `eligible_branches`), as `GitBrokenPair {kind, ledger, working}`. A ledger is a
local branch `<W>-save` whose `<W>` does not exist, `<W>` being a name a working branch may
have (protected names and names git cannot use are left out).
- **`half-archived`:** an archived working branch the old two-step archive moved without
  its ledger stands beside it. That is `archive/<W>`, or the dated `archive/<W>-<YYYYMMDD>`
  or `archive/<W>-<YYYYMMDD>-<n>` the archive chose when the name was taken, with no ledger
  of its own and history the ledger continues (their merge base has the archived tip's tree,
  as `check_invariants` requires of a pair). Exactly one such branch: `working` names it.
- **`orphan-ledger`:** no such branch, or more than one. `working` is the missing `<W>`.

**HTTP contracts.** Every handler is synchronous `def`, so FastAPI runs git subprocess work
in its thread pool. Request bodies are the named Pydantic models; omitted fields take the
defaults shown. Query bounds are enforced by FastAPI and invalid input uses its standard 422
validation envelope. The `/api/git/storage/*` endpoints hosted in this router and the post-commit push enqueue on `POST /api/git/commit` are owned by [hosted-project-storage](../hosted-project-storage/low-level.md). Every route that holds `pause_watcher()` does so through `_rewriting_tree(background)`, which lists the pipelines on disk first and publishes `git.tree.changed` on `default_bus`, with that list as `pipelines_before`, as a background task once the route has answered successfully. A listing that fails (the configured pipeline missing or damaged, which a restore or a switch may be repairing) is logged and sent empty, and the action goes ahead. These are working-branch selection (opening a teammate's branch included), branch creation, restore-version, archive, delete, fast-forward, branch-away and bring-in. The server then broadcasts what is on disk ([server-api](../server-api/low-level.md)).

| Method and path | Input | Success response |
|---|---|---|
| `GET /api/git/working-branch` | None | `GitWorkingBranchResponse` (nine-state readiness contract above, including `head_sha` when resolvable; augmented via `_with_storage_state` with durable-storage fields `storage`, `storage_remote`, `storage_forked_from`, `sync`, and `storage_bind` owned by [hosted-project-storage](../hosted-project-storage/low-level.md), and with `lock_notice: GitLockNotice {state: "changed" \| "removed" \| "unreadable", detail?} \| null`, the project's pending notice that a git action changed its `requirements.lock.txt` (The lock file, below), and with `ci_lock_offer: bool`, whether the editor offers to have CI make the package lock (`_ci_lock_offer.offered`)) |
| `POST /api/git/ci-lock` | `GitCiLockRequest {working_branch}`, the branch the asking tab shows | `GitCiLockResponse {files: string[], haute_requirement: string \| null}`: the editor's offer taken (`_ci_lock_offer.turn_on_ci_lock` inside `_rewriting_tree`, whose check under the repository lock, `refuse_another_branch`, makes a project another tab or a terminal has moved off that branch 409 `branch_changed` before anything is written), the paths recorded and the haute requirement written when it was raised; each `CiLockError` is 400 with its words, nothing written, but for one that stopped part-way, which leaves the clone interrupted for Retry; every tab is told to read its readiness again (`git.branch.changed`) |
| `POST /api/git/ci-lock/dismiss` | None | `GitWorkingBranchResponse`, the readiness with `ci_lock_offer` false until the server restarts (`_ci_lock_offer.decline`); every tab is told to read it again |
| `POST /api/git/lock-notice/dismiss` | None | `GitWorkingBranchResponse`, the readiness with the project's lock notice cleared; every tab is told to read it again (`git.branch.changed`) |
| `POST /api/git/working-branch` | `GitSetWorkingBranchRequest {branch,create=false,remote=null,settle=null}`; *remote* opens a teammate's branch, the one that remote holds under *branch* (`open_remote_branch`), and with `create` is 400; files off version history are 409 `unrecorded_files`, and *settle* is the choice for them ("Files changed outside Haute" above), as for the archive, branch creation, fast-forward and branch-away requests | `GitSetWorkingBranchResponse {working_branch,state,last_save_sha?}` |
| `POST /api/git/interrupted/retry` | None | `GitWorkingBranchResponse`, the readiness once `retry_interrupted` has finished the stopped operation or put it back and removed its record; files still held are 400 `GitFilesInUseError`, a file changed since it stopped is 400 naming it, and refs no step leaves are 400 `GitTransactionError`, the record kept in each case |
| `POST /api/git/restore-version` | `GitRestoreVersionRequest {sha}` | `GitRestoreVersionResponse {sha,short_sha,restored_from,working_branch}`: `sha` is the new save on the ledger, `restored_from` the full SHA of the version restored |
| `POST /api/git/identity` | `GitSetIdentityRequest {user_name,user_email,set_global=false}` | `GitSetIdentityResponse {user_name,user_email,scope}` |
| `POST /api/git/capture` | `GitCaptureRequest {paths,working_branch=null}`, *working_branch* the branch the tab shows, refused 409 `branch_changed` as the pipeline save is (`refuse_another_branch`): at least one file, relative to the project in POSIX form, as writes reported it `uncaptured` | `SaveCapture {warnings,git_sha,identity_required,uncaptured}`: the paths committed on the ledger as they are on disk, through the save capture, under the repository lock; a path `_artifact_paths.ordinary_path_problem` refuses (absolute, a drive, `..`, `.git`, `.haute`, a link on the way) is 400, nothing captured |
| `POST /api/git/commit` | `GitCommitRequest {message,version_label=null,allow_fork=false}` | `GitCommitResponse {sha,short_sha,working_branch,version_label?,checks_left_to_ci=false}`; would-fork is 409 |
| `GET /api/git/milestones` | Query `limit=20` (1..500), `branch=null` | `GitMilestonesResponse {working_branch?,entries:[GitMilestoneEntry...]}` |
| `GET /api/git/version-labels` | None | `GitVersionLabelsResponse {labels:[GitVersionLabel {label,timestamp,message}...]}` (`version_labels`): every `refs/tags/version/*` and every label a fetch kept under `refs/remotes/haute-labels/<namespace>/version/*`, one entry per name, newest first by the tag's date; *message* is the subject of the milestone the label names. One `for-each-ref`, no fetch |
| `GET /api/git/graph` | Query `limit=50` (1..500) | `GitGraphResponse {working_branch?,order:[],branches:[GitGraphBranch...]}` |
| `GET /api/git/milestones/{sha}/saves` | Commit SHA path | `GitLedgerSavesResponse {saves:[GitLedgerSave...]}` |
| `GET /api/git/pending-saves` | Query `branch=null` | `GitLedgerSavesResponse` |
| `POST /api/git/archive` | `GitArchiveRequest {branch,settle=null}` | `GitArchiveResponse {archived_as}` |
| `DELETE /api/git/branches` | `GitDeleteBranchRequest {branch,confirm=false,seen}`: *seen* is `GitBranchSeen {tip,ledger_tip,is_current,is_checked_out}`, the branch as the confirmation showed it | `GitDeleteBranchResponse {status="deleted",branch,trash_id}` |
| `POST /api/git/undelete` | `GitUndeleteRequest {id,as_name=null}`: a trash entry, rebuilt under its branch name or *as_name* | `GitUndeleteResponse {status="restored",branch}`, the name it was rebuilt under |
| `GET /api/git/working-branches` | None | `GitWorkingBranchesResponse {current?,branches:[GitManagedBranch {name,is_current,is_archived,has_unmerged_saves,has_uncommitted_changes,tip,ledger_tip,is_checked_out}...],deleted:[GitDeletedBranch {id,branch,deleted_at,was_archived}...],remote_branches:[GitRemoteBranch {remote,name,tip,ledger_tip?,recorded_by,recorded_at}...],remotes:[GitKnownRemote {name,default_branch?}...]}`, `deleted` newest first, `remote_branches` the teammates' branches from the remote-tracking refs (no fetch), by remote then name, `remotes` the configured remotes with each one's default as the project last knew it (`GitRemote.default_branch`'s reading), so the manager offers Refresh and Create from latest only where there is one |
| `POST /api/git/remote-branches/refresh` | None | `GitRemoteRefreshResponse {remote_branches:[GitRemoteBranch...],unreachable:[GitUnreachableRemote {remote,message}...]}`: every configured remote fetched in turn; one that could not be reached is listed with the refresh message and the others are read as fetched |
| `POST /api/git/restore` | `GitRestoreRequest {branch}` | `GitRestoreResponse {restored_as}` |
| `POST /api/git/repair-pair` | `GitRepairPairRequest {ledger}`: a ledger readiness lists in `broken_pairs` | `GitRepairPairResponse {working,ledger}`, the whole pair's names; a ledger that is no longer part of a broken pair is 400, nothing changed |
| `POST /api/git/working-branches` | `GitCreateWorkingBranchRequest {name,at=null,move=false,switch=false,from_remote=null,settle=null}` | `GitCreateWorkingBranchResponse {working_branch,moved,switched,last_save_sha?}`; `move` and `switch` together are 400. With `from_remote` the route runs `prepare_from_default` before the repository lock, then calls `start_from_default` (below) with it in place of `create_working_branch`, and `at` or `move` beside it is 400 |
| `GET /api/git/prefs` | None | `GitPrefs {skip_switch_confirm=false}` |
| `POST /api/git/prefs` | `GitPrefs {skip_switch_confirm=false}` | The persisted `GitPrefs` |
| `GET /api/git/remotes` | None | `GitRemotesResponse {remotes:[GitRemote {name,url,working,ledger,default_branch?,pipeline_sign_in}...],working_branch?}`; `working` and `ledger` are the sole per-leg divergence records and URL userinfo is redacted; `pipeline_sign_in` says whether the panel offers its Sign in to Azure DevOps' pipelines beside the remote (`_ci_pipeline.sign_in_offered`); `default_branch` is the remote's default as the project last knew it, for the UI's words only: `refs/remotes/<remote>/HEAD`'s target, else `main` then `master` when the remote's tracking refs hold it, else null. Actions resolve it again from the remote (`remote_default`) |
| `GET /api/git/remote-access` | Required query `remote` | `GitRemoteAccess {remote,host?,state,message?}`: *state* `ready` (the remote answered and nothing asked for a sign-in; *message* is then null, or the caution of a host that refused permission to push), `sign_in` (it needs the analyst to sign in to *host*, the push address's when the push asked) or `unreachable` (it could not be reached, *message* the refresh words, or "Could not reach '<remote>' for a push. Check your connection or credentials and try again." when the read answered and the push service did not); a prompt-free `ls-remote` of `HEAD` and dry run of a push under one `_ACCESS_TIMEOUT_SECONDS`, which write nothing |
| `POST /api/git/sign-in` | `GitSignInRequest {remote}` | `GitRemoteAccess` after the one check allowed to ask the analyst: `ready` once the remote answered both commands (with the same caution), `sign_in` with *message* saying the sign-in did not finish and the command that asks for the same credential in a terminal, or `unreachable` as the check answers it; 400 `git_refused` while another sign-in runs and in hosted mode |
| `POST /api/git/pipeline-sign-in` | `GitSignInRequest {remote}` | `GitRemotesResponse`, as `GET /api/git/remotes` answers it once the analyst has signed in to Azure DevOps' pipelines in the browser and the sign-in is held; 400 `invalid_request` with the reason when none was made or kept (`CiPipelineError`: not a repository in Azure Repos, a hosted app, Microsoft's refusal, the wait's end, an account that may not read the repository, or a later press that took over). It holds no lock while it waits |
| `GET /api/git/show/{sha}` | Commit SHA path; required query `source_file` (project-relative pipeline file) | Read-only `PipelineGraph` of that file at the commit |
| `GET /api/git/commit-context/{sha}` | Commit SHA path; query `base=null` | `GitCommitContext`, with `delta_from_base` only when `base` is supplied |
| `POST /api/git/push` | `GitPushRequest {remote}` | `GitPushResponse {remote,working_branch,working_sha,ledger_branch,default_branch,bootstrapped_default=false,pushed_refs=[],ci_secrets=null,ci_pipeline=null,package_lock=null}`; `package_lock` is `GitPackageLock {state: committed|saved|not-taken|pending, reason}` (`reason` set with `not-taken` and `pending` alone); on Azure DevOps, once the push has landed, `_start_package_lock_run` (`_git_package_lock.start_ci_lock_run`, none in a hosted session, for another provider, with the setting off or for a remote that is not the project's) starts CI's Package lock run of the response's `working_branch` and `working_sha`, neither read again from the clone, where the branch needs one, and its answer is `package_lock` when the take-in had none: `pending` with what is awaited, `not-taken` with why no run could be started (a git failure reading the branch among them, in Haute's words: "Git could not read the project's package files, so CI's Package lock run was not started. Push again to try once more."), never a failed Push; the take-in's own answer comes first, so the run that checks a lock just brought in is started and not said. Before the push, `package_lock` is set when the Push brought in the lock a CI run of the branch kept (`_git_package_lock`, prepared before and applied inside `_rewriting_tree`, so a changed `requirements.lock.txt` raises the lock notice; the block announces the tree change and the notice as it ends, not with the response, so a push that then fails still announces them: second branch review P06-2), or could not: `not-taken` with the reason for a lock that could not be read or was made for other files (`CiLockNotTakenError`) and for a take-in refused with nothing changed (a lock file that is a link, one another program holds open), each logged, the push going ahead (X4-5); but for a failure after which an operation's record is there (`_bring_in_package_lock` reads `read_operation`): a take-in stopped part-way, or a clone already interrupted, refuses the Push there, before anything is published or any secret set, with `GitInterruptedError` from the failure ("<operation> stopped part-way. Choose Retry first.", 400); `default_branch` and `bootstrapped_default` are required response members, `ci_secrets` is the deploy's secrets on a GitHub remote's repository and `ci_pipeline` the Azure DevOps pipeline and its pull request policy on an Azure Repos remote's ([cli](../cli/low-level.md)), working/ledger non-fast-forward is 409, a remote that needs the analyst to sign in is 400 `sign_in_required`, and an empty remote that would take a default other than `main` in a project holding Haute's GitHub or Azure DevOps CI (GitLab's follows the default branch) is refused before anything is published |
| `POST /api/git/ci-secrets` | `GitCiSecretsRequest {remote}` | `GitCiSecrets {repository,state,missing=[],newly_set=[],problem=null}` once the deploy's secrets the repository lacked are set from `.env`; 400 naming why when they do not apply or cannot be set ([cli](../cli/low-level.md)) |
| `POST /api/git/fast-forward` | `GitFastForwardRequest {remote,settle=null}` | `GitFastForwardResponse {remote,working_branch,fast_forwarded,labels_added}`: the branches that moved and the version labels (`2.0`, without `version/`) now held too |
| `POST /api/git/branch-away` | `GitBranchAwayRequest {remote,settle=null}` | `GitBranchAwayResponse {working_branch,set_aside_as}` |
| `POST /api/git/bring-in/check` | `GitBringInCheckRequest {remote}` | `GitBringInCheck {remote,default_branch,working_branch,default_sha,working_sha,up_to_date,incoming:[GitIncomingCommit {sha,short_sha,subject,author,timestamp}...],incoming_more,conflicts:[GitMergeConflict...],pipelines_merged,unloadable}`; saves since the last milestone are 409 `pending_saves` |
| `POST /api/git/bring-in` | `GitBringInRequest {remote,working_branch,default_branch,default_sha,working_sha,choices:[GitConflictChoice {id,take}...],whole_pipelines=null,settle=null}`, *take* and *whole_pipelines* `"yours" \| "theirs"` | `GitBringInResponse {sha,short_sha,working_branch,default_branch,labels_added}`: the milestone; a merged pipeline that does not load is 400 `GitMergeUnloadableError`, saves since the last milestone 409 `pending_saves` |

## Control flow

**Save.** `commit_save(paths, working, cwd, message)` → `_assert_no_git_op_in_progress`
(a pathspec commit would otherwise fail with git's "cannot do a partial commit during a
merge") → `resolve_ledger(working)` (find-or-
lazily-spawn the ledger at the working branch's current tip, checkout if not already
current: the `open-ledger` operation, nothing when both are so already; only from the working
branch itself, where the checkout changes no file: with HEAD on another branch or detached,
which the analyst moved it to in a terminal or another tab, it refuses, "The project is
checked out on '<branch>' | an earlier version (a detached HEAD), not on '<working>', so
nothing was recorded on '<working>'. Go back to '<working>', or make '<branch>' the working
branch.", which a save's capture answers as its warning, so a save never checks out a branch
the analyst left; a restore refuses the same way) → each path given
git's spelling (`_git_spelling`): git on Windows and macOS ignores letter case on disk but
compares paths letter for letter, so after `rating` is renamed `Rating` it keeps `rating` and
finds nothing under `Rating/main.py`; one `ls-files --cached` of `:(icase,literal)<top
folder>` pathspecs gives the tracked names, and a path takes the tracked name of the same file,
or a new file the spelling of its nearest tracked folder, when both spellings name one place
on disk (`os.path.samefile`; for a deleted file, its folders), which on a disk that keeps case
apart they never do, so two names differing only in case stay two files → unless
`project_files=False`, the project's own files that no save holds yet
(`_new_project_files`; The project's own files, below) join *paths*, so one commit records
both → *paths* kept to those on disk or in the index (`git ls-files -z -- <paths>`), which `git add` takes, and those staged against HEAD (`git diff --cached --name-only -z HEAD -- <paths>`), a deletion or a rename's old name already staged (`git rm`, `git mv`, an editor's git panel, or an earlier `git add` before the process stopped), which the path-scoped commit records as staged: one in none of them has nothing to record, as a file a save's record names that a stopped save never created, and is left out → `git status --porcelain -- <paths>` to check anything in *paths* actually
changed (idempotent no-op returns `None`; a status git cannot answer raises `GitError`,
never reads as no change) → `stage_paths` (`git add -- <the paths git add takes>`, the
project's executable files among them, the pre-commit hook, `git add --chmod=+x`:
`haute._git_core.stage_paths` is the one way Haute stages a file, the editor's first-commit
seed included, so the hook is recorded 100755 where the file system has no executable bit) →
`git diff --cached --name-only --no-relative --no-renames -z HEAD -- <paths>` re-check (`--no-relative`: names from the repository's root whatever `diff.relative` says) (returns `None` when no path is listed, reconciling a stale index entry that reported a spurious modification; the listed paths, in full and as git spells them, are what the commit takes and the default message names) → `_commit_staged_paths`: a commit
of exactly those changed paths as the index now holds them, regardless of what else the user
may have pre-staged, made from an index of its own (`GIT_INDEX_FILE` at the git dir's
`haute-save.index`, removed after): `read-tree HEAD`, each changed path's entry copied
from the index with its mode (`ls-files -s -z --full-name -- :(top,literal)<name>` into `update-index -z --index-info`, every path named from the repository's root as `git diff --name-only` lists it, the project perhaps below it; a mode-0 record removes) and one
the index no longer holds removed, then `git commit -m <msg>`. `git commit -- <paths>`
builds the same index but stats a file HEAD lacks again, and with `core.fileMode=false`, as
on Windows, would commit the hook 100644. The commit is the one ref move outside a recorded
operation, inside `_save_commit()` → `_refuse_unrecorded`, a net under any other way a path can miss
git's: each path's file on disk (`hash-object`, with its filters) is compared with the
ledger's copy (`ls-tree HEAD`), and any that differ raise `GitDomainError` ("Version history
did not take the change to <files>; the next save tries again.", at most five named), which
the capture answers as a failed capture, with the warning and the files `uncaptured` → returns
the new SHA, or `None` when nothing changed. The `git commit` passes
`-c core.hooksPath=/dev/null` (`_git_core.NO_HOOKS`): a save runs none of the project's
hooks, `prepare-commit-msg` and `post-commit` included (which `--no-verify` would still
run); they run at a milestone over every save it records. `git commit` signs a save when git
is set to sign every commit; every other commit Haute makes is
`src/haute/_git_core.py::_commit_tree`, which asks `commit-tree` (which reads no such
setting) for the signature with `-S` when `signs_commits` reads `commit.gpgsign` true. Only
a setting left unset or false signs nothing: one git cannot read as a boolean raises
`GitBlockedError` (`damaged-config`), so no unsigned commit is made. A copy `_replay_onto`
makes keeps its original's author and committer through the environment, so for GPG or X.509
with no `user.signingkey`, which git would pick by that committer, `_signature` names the
analyst's own identity (`git var GIT_COMMITTER_IDENT`, read before the copy's) as the key.
`tests/test_git_signing.py` fails any `commit-tree` named outside the git core. Every path reaches Git as a
`:(literal)` pathspec, so a filename holding `*`, `?` or `[` names only itself, as in the
unborn-repo seed. A canvas save passes no
message, so the default names the changed files, or is `PROJECT_FILES_SAVE` ("Added project
files") when the commit records the project's own; an assistant apply passes its change
headline and an assistant undo `Undo: ` and that headline, through
`SavePipelineService.save_graph_transactionally(commit_message=...)`.

**The project's own files.** `haute._scaffold` names them, from the project's root:
`PROJECT_FILES` (`haute.toml`, `pyproject.toml`, `uv.lock`, `.python-version`, `.gitignore`,
`.gitattributes`, `.env.example`, `connections.toml`, the pre-commit hook, and the paths of
`starter_files(name, workbench=...)` for both kinds of project, the function `haute init`
writes its starter files from), `PROJECT_FOLDERS` (`rating/workbench`, the form folder,
taken whole) and `GENERATED_CI_FILES`. `_new_project_files(cwd)`
(`_git_transactions.py`) lists those on disk and in no save yet, as git spells them from
*cwd*: nothing where the folder holds no `haute.toml` (`_project_settings.has_settings`),
which is no Haute project; else `git ls-files --others --exclude-standard` (untracked and not
ignored) and `git diff --cached --name-only --relative --no-renames --diff-filter=A HEAD`
(staged as an addition and never committed, as `haute init` leaves the hook it stages
executable) on their `:(literal)` pathspecs, a folder's matching every file under it, less
each one no longer on disk (staged, then removed, as a re-run of `haute init` removes the
workflow of the CI provider it leaves), each file under a folder that `_versioned_in_a_folder` refuses, the rule
`_pipeline_folder_new_files` keeps (`versioned_name`, so no dot-name such as `.env.local`,
and no `is_staging_name` file), and each CI file whose text lacks Haute's first line
(`is_haute_ci_file`), a team's own workflow at one of Haute's paths. One of them larger than
`VERSIONED_FILE_LIMIT_BYTES` raises `_refuse_too_large_for_history`'s `GitDomainError`
("... and save again."), which a save's capture answers as a failed capture. It keeps no
record that a project is complete: a file is listed whenever it is new. Its callers are
`commit_save`, which adds them to its own paths so that one commit holds the save and the
project's files (a save of their own made first would lack the save's files, and restoring
it would remove them), `commit_milestone`, which adds them to its sweep for a Commit no
save preceded, and `save_project_files`, whose first save takes them with the files it is
about to rewrite as they are on disk: a whole state of the project before the rewrite, so
restoring that save removes only what the rewrite adds (below). `commit_save` takes `project_files=False` from two callers only, each of
whose next step replaces the files on disk with a version that never held a file new now
and would remove it: a restore's sweep and `settle_unrecorded`.

**The lock a CI run kept (`_ci_lock_run`).** `run_lock(remote_url, working,
project_root)` reads the lock `haute ci lock` kept with a GitHub Actions run of the Package
lock workflow started by a push of a commit the clone's working branch holds, through
GitHub's API (second branch review P04-1; Ralph,
2026-12-13). Everything it reads is held to what the generated checks write, and an answer
missing a field it needs, or holding one of another type, is `CiLockNotTakenError`, as is every
request that fails. Only a reading that fails is: an exception of any other kind is a defect of
Haute's and propagates, as any failure of the Push does. GitLab is never read
(pipeline-config, `requirements_lock`). Azure DevOps' runs are read by `_azure_lock_run`
(below), where any project Contributor may attach an
artifact to any build, and any pipeline's job may write any build's timeline, so nothing there
says which job produced a lock: accepted there (Ralph, 2026-12-17).

- **The sign-in** (`_git_credential`) is `git credential fill` for `https://github.com/<path>`
  of the remote's repository, for an ssh remote too, run under `_git_core._remote_env` (no
  terminal prompt, Git Credential Manager never interactive) with a deadline. Its answer's
  user name and password go as Basic, as Git sends them; GitHub's API takes a token that way
  (probed 2026-12-13). A fill that fails or answers no password is no sign-in,
  `CiLockNotTakenError` ("Git holds no sign-in for github.com to read the repository's workflow
  runs with: press Sign in, then Push again."), as is one GitHub refuses (401, 403, or 404 for a
  repository it hides). A remote reached over SSH with no such sign-in says so instead
  ("This remote is reached over SSH, and reading the lock CI made needs Git's sign-in for github.com over HTTPS, which Git does not hold: set the remote's address to its https:// one (git remote set-url), press Sign in, then Push again."). It never approves or rejects a credential: the analyst's stored
  sign-ins are left as they are.
- **The hosts.** The token goes to `api.github.com` alone, for a remote on `github.com`
  (`_ci_secrets.github_repository`); a remote on another host is `CiLockNotTakenError` ("Push
  reads the lock CI made from github.com."). An artifact's zip is asked of
  `/repos/{owner}/{repo}/actions/artifacts/{id}/zip`, whose one redirect is followed over https,
  without the token; a redirect anywhere else, or a second, is unread. Every request has
  `_ci_pipeline.API_TIMEOUT_SECONDS`, and every message is redacted of the credential.
- **The run** (`_github_run_lock`): the runs of the Package lock workflow on the working
  branch started by pushes (`actions/workflows/lock.yml/runs` with `branch=<working>` and
  `event=push`), newest first (created, then id), keeping one whose event is `push`, whose
  workflow file (`path`) is the Package lock workflow's (`_GITHUB_LOCK_WORKFLOW`), whose head
  branch is *working* and head repository the remote's, and whose head commit the clone's working branch holds (present and
  an ancestor of, or equal to, its tip: `_is_ancestor`). A push's run executes the pushed
  commit's own workflow file, with no merge; a pull request's run executes the merge with
  `main`, and is never read, nor is a run of any other event or workflow file (Codex's design
  review, round 2). Of those runs, newest first, one under way (`status` other than
  `completed`) is passed over, and the first that has finished decides
  (`_finished_run_lock`):
  - one that found the lock current (`conclusion` `success`: the workflow keeps a lock only
    when its job fails) leaves nothing to take, its artifacts unread;
  - one that kept a lock gives it: of its artifacts (`runs/{id}/artifacts`) named
    `haute-lock-<n>` and not expired, the highest `n`'s. GitHub writes a run's artifacts
    from that run's own jobs alone, so the highest attempt's is that run's own;
  - one that failed or was cancelled without keeping a lock leaves nothing to take: its log
    says why, and the pull request's check fails. A failure not the project's (an index out
    of reach) is cleared by running it again, or, past GitHub's limits on that (30 days, 50
    attempts), by a push that changes a path the workflow watches, which starts a new run
    (Codex's design review, round 5).

  No older run is read past a finished one. Its lock was made for files a later push
  replaced, and where the files were since changed another way (a teammate's lock brought
  in), its key never matches, so every Push would warn until the artifact expired (found
  while building, 2026-12-13). Past a run under way an older lock is read, and its key
  decides: a mismatch then says to Push again once CI's Package lock run has finished,
  which is so.
- **At most `_RUNS_READ`** (20) runs that meet the rules above are looked at, newest first, and
  no listing is read past that many pages: the newest finished run decides, so the search
  passes over only runs under way, and a longer search would hold the Push. A search that ends at the bound with more
  left unread is `CiLockNotTakenError` ("Push looked at the newest 20 Package lock runs of
  the branch and none had finished: Push again once CI's Package lock run has finished."), never none: none is said only of a search that read every candidate.
- **The zip** (`_lock_files`) is read in memory, to at most `_ZIP_LIMIT` (64 MiB), refused past
  it. Its members are `uv.lock`, `requirements.lock.txt` and `key`, at its root (or, with *under*, in that one folder, where the provider zips an artifact inside a folder of its name), each once, each
  a file (no folder, no link) of at most `_FILE_LIMIT` (32 MiB) as read, the two lock files
  UTF-8 and the key 64 lowercase hex digits and a newline. Another member, a member twice or one
  missing is `CiLockNotTakenError` ("The lock CI kept with <run> is not what haute ci lock
  writes, so it was not brought in."), with nothing written.

None means there is nothing to take: no finished such run of a commit the branch holds, or
the newest finished one kept no lock. A run still under way, whose job has not kept its lock
yet, is passed over. `RunLock` carries the key, the two files' bytes by name, and the run, named for the log
and the messages.

**The lock an Azure DevOps run kept, and the run a Push starts (`_azure_lock_run`).** On
Azure DevOps no push starts a run for a working branch, so the generated pipeline takes the
run parameter `packageLock` (pipeline-config, `_azure_devops_with_lock_run`), the editor's
Push starts a run with it on once the push has landed, and a later Push reads the lock that
run kept. Every failure is `CiLockNotTakenError` in words, the credential taken out, and an
exception of any other kind propagates, as in `_ci_lock_run`.

- **The sign-in** (`_signed_in`) is Git's for the remote first, then the analyst's own
  (`_ci_pipeline.as_the_analyst`: the one made in the browser, then the Azure CLI's; Signing
  in to Azure DevOps' pipelines, below). Git's is `_ci_lock_run._git_credential` asked for
  `https://dev.azure.com/<organization>/<project>/_git/<repository>` (an https remote's own
  host, path and user name), sent as Basic, as Git sends it: Azure DevOps takes a Microsoft
  Entra token that way, and answers 401 for a pipeline's runs to the token Git Credential
  Manager makes by default, which is for code alone (probed 2026-12-17). Git holding none, or
  Azure DevOps answering 401 or 403 with it on any request (the artifact host's among them),
  moves on to the analyst's token, sent as a bearer token, and is logged.
  With no sign-in of the analyst's that Azure DevOps takes, the message is
  `NotSignedInError`'s and the way by hand ("Haute is not signed in to Azure DevOps'
  pipelines. Press Sign in, then Push again. Or run the pipeline on Azure DevOps with Make
  the package lock ticked, and copy uv.lock and requirements.lock.txt from its haute-lock
  artifact into the project."). An account Azure DevOps takes and answers 403 may not do it:
  "Your account may not use the pipeline's runs on <repository>. <Azure DevOps' answer> Once
  it may, Push again. Or run ...". Any
  other refusal, and an Azure DevOps that cannot be reached, is said in its own words and
  ends the reading. No credential is approved or rejected.
- **The hosts.** The sign-in goes to `dev.azure.com` and, for an artifact's zip, to the one
  host Azure DevOps redirects its download to, which must be https and end
  `.artifacts.visualstudio.com` (`_ARTIFACT_HOSTS`; an organization's own older address,
  `<name>.visualstudio.com`, does not). The zip is asked of
  `build/builds/{id}/artifacts?artifactName=<name>&$format=zip`; its one redirect is
  followed with the sign-in and `X-TFS-FedAuthRedirect: Suppress`, under which a sign-in the
  host does not accept is answered 401 and not sent to a sign-in page; a redirect anywhere
  else, or a second, is unread. urllib follows none (`_NoRedirect`).
- **The runs** (`_lock_runs`): the pipelines that run the branch's `azure-pipelines.yml` in
  the remote's repository (`_repository_id`, `_pipelines`), then the newest 100 runs of
  those pipelines on the working branch started by hand or through the API
  (`build/builds` with `definitions`, `branchName=refs/heads/<working>`,
  `reasonFilter=manual`, `queryOrder=queueTimeDescending`), keeping one whose
  `templateParameters.packageLock` reads `true` whatever its case (the service lists every
  parameter of a run: a box ticked on Run pipeline, and one the editor set, as `true`, and
  one left at its default with a capital, `False`), whose `definition.id` is one of those
  pipelines, whose
  `repository.id` is the repository's and whose `sourceBranch` is the working branch,
  newest first by id. A run that deploys the branch to the dev app, another pipeline's, and
  another branch's are held to nothing.
- **Reading** (`_read`) is GitHub's rule: of those runs whose `sourceVersion` the clone's
  working branch holds (`_is_ancestor`), newest first, one whose `status` is not
  `completed` is passed over and the first finished one decides (`_finished_run_lock`):
  `result` `succeeded` found the lock current, its artifacts unread; otherwise, of its
  artifacts named `haute-lock-<n>` the highest `n`'s zip is read (`_lock_files` with
  `under=<the artifact's name>`), and none means the run failed or was cancelled before it
  made a lock. At most `_RUNS_READ` runs are looked at, as on GitHub. None too when the
  branch holds no `azure-pipelines.yml` (no sign-in is then asked for) or no pipeline runs
  it.
- **Starting** (`lock_run_after_push`, under `_ci_pipeline._EDITOR_STEP`) applies where
  `_ci_pipeline.remote_pipeline` finds the project's pipeline file on a remote in Azure
  Repos; a file that does not declare the parameter (written before the setting was on) is
  `not-taken` saying to run `haute ci update`, with nothing asked of Azure DevOps. The
  branch and the commit are the Push's own (`GitPushResponse.working_branch` and
  `working_sha`, through `start_ci_lock_run(remote, project_root, working, tip)`) and the
  pipeline file is read from that commit (`commit_file`): the repository lock is released
  by then, so the clone's working branch may be another, or hold a commit no Push has sent
  (Codex's review, 2026-12-18). The branch's newest Package lock run of a commit the pushed
  tip holds decides (`_after_push`, by `_is_ancestor` as `_read` passes runs over): a run
  of any other commit has a lock no Push would read, so it neither is awaited nor spares
  another, the clone keeping a commit a rebase pushed over outside Haute left behind, with
  the very three files (the same review). Where the deciding run's commit holds
  `pyproject.toml`, `uv.lock` and `requirements.lock.txt` as the pushed tip does
  (`_git_package_lock.key_blobs`), a run under way is awaited (`pending`: it has not finished, or, its `status`
  `notStarted`, no build machine has taken it yet or it waits for permission to use the
  agent pool, which Azure DevOps answers alike; "If it makes a lock, the next
  Push after it has finished brings it in.", which holds too of the run that checks a lock
  just brought in), and one that succeeded or kept a lock leaves nothing to say. A run
  `notStarted` whose commit holds another pipeline file than the pushed tip
  (`_waits_on_another_pipeline_file`, by `commit_file` of each) is not awaited: Azure
  DevOps runs a commit's own pipeline file, so it waits on the pool that file names, and
  where the branch has since named another (`haute ci update` after `[ci] runner` was
  set) the wait never ends, every later Push saying only that the run has not started. A
  run is started of the tip ("CI's Package lock run (run M of <repository>) has not
  started, and azure-pipelines.yml has changed since the commit it is of, so Push started
  another (run N of <repository>). ..."); the earlier run is left queued, never cancelled
  (that needs a permission a Push has no other use for, and whoever runs the pool may yet
  allow it), and should it start late and keep a lock, that lock is of the same three
  files and the newest finished run's is still the one read. One under way is awaited
  whatever its pipeline file: an agent has it. The pipeline file is kept out of
  `KEY_FILES`: no lock depends on it. Any other
  newest run, none at all, and one of the same files that finished without a lock and
  without succeeding (it locked nothing: Codex's plan review, 2026-12-17) has a run
  started: `POST build/builds` with the first enabled pipeline's `definition.id`,
  `sourceBranch`, `sourceVersion` the pushed tip, so the run is of that commit whatever the
  branch holds when an agent takes it, and `templateParameters: {packageLock: "true"}`. It
  answers `pending` ("Push started CI's Package lock run (run N of <repository>). Push
  again once it has finished, in a few minutes, to bring the lock in.", led by "CI's
  Package lock run (run M of <repository>) failed before it made a lock, as its log on
  Azure DevOps says, so Push started another" after a failed one). A Push starts one run at
  most. No pipeline for the file, or none enabled, and Azure DevOps' refusal to start the
  run are `not-taken` with the reason.

**Signing in to Azure DevOps' pipelines (`_azure_devops_sign_in`, `_ci_pipeline`).** One sign-in is
held for each organization, in memory, under a lock taken only to read or change what is held:
never while the analyst, Microsoft or Azure DevOps is waited for.

- **Offered** (`sign_in_offered(url, project_dir)`, for each remote `list_remotes` lists):
  the remote's address names a repository in Azure Repos (`azure_repository`), the project
  folder's `azure-pipelines.yml` is Haute's (`is_haute_ci_file`), the app is not hosted, no
  sign-in is held for the organization, and `az` is not on the path or the last step that
  asked it found no sign-in Azure DevOps takes (`_az_not_taken`, a set of organizations in
  memory, which a step under `az`'s sign-in that is taken clears). It runs no process: the
  address is the one the listing read. A remote that pushes to another repository than it
  fetches from is offered it too, though no step runs there, since telling them apart takes
  git.
- **Made** (`sign_in_to_pipelines(remote, project_dir)`, for `POST
  /api/git/pipeline-sign-in`).
  `_tenant(repository)` asks Azure DevOps for the repository with no sign-in: a refusal names
  the organization's tenant in `X-VSS-ResourceTenant`. One value that is a non-zero GUID is
  taken; none, several (a public project answers without a refusal) or the zero GUID (an
  organization outside Microsoft Entra) leave the page to work the account's tenant out
  itself; and an Azure DevOps that cannot be reached is said before any page opens. Then
  `_azure_devops_sign_in.sign_in`: an `InteractiveBrowserCredential` with azure-identity's own
  application, the Azure CLI's (`04b07795-8ddb-461a-bbee-02f9e1bf7b46`), that tenant, a free
  port of this computer's for its `redirect_uri` (left to itself the library takes ports from
  8400 with address reuse on, and on Windows two waits can then share one),
  `disable_automatic_authentication=True`, so nothing but this call ever opens a page, and
  `SIGN_IN_TIMEOUT_SECONDS` (300); then `authenticate` for
  `499b84ac-1321-427f-aa17-267ca6975798/.default`. Each request to Microsoft waits 20 seconds
  and is made again once, where the library by itself waits five minutes for each of four.
  *accept* reads the repository with the token (`_repository_id`) before the credential is
  held; what Azure DevOps answers an account it does not take is "Azure DevOps did not accept
  that account for <organization>. Press Sign in to choose another."
- **Pressed again** while one waits: the later press takes over (`_waiting`, the press now
  waited for). The library takes no word to stop, so the earlier wait's own port is answered
  with an error (`GET /?error=replaced`, straight to `127.0.0.1` and never through a proxy)
  until that wait is over, and its request is refused: "Sign in was pressed again, so this
  sign-in was left.", which the panel does not show. One that had not yet opened its page
  opens none.
- **Used** (`as_the_analyst(repository, project_dir, ask)`): *ask* is run under the token held
  for the organization (`HeldSignIn.token`: azure-identity's `get_token`, which renews one
  that has aged and raises rather than open a page), then, where none is held, or Microsoft
  will not renew it, or Azure DevOps answers *ask* that it does not take it (a 401 or a
  redirect), either of which drops it, under the Azure CLI's (`access_token(resolve_az(),
  ...)`). With neither it
  raises `NotSignedInError`, a `CiPipelineError`: "Haute is not signed in to Azure DevOps'
  pipelines. Press Sign in, then Push again.", or in a hosted app, which offers none, "This
  hosted app has no sign-in to Azure DevOps' pipelines. A Push from Haute on your own computer
  can use one." What `az` said is logged (`azure_cli_sign_in_not_taken`). A
  renewal that could not reach Microsoft keeps the sign-in and says so, and any other failure
  of *ask*'s is its own, a 403 among them: the account is one Azure DevOps takes, so another
  sign-in is not what is missing.
- **Certificates and proxies.** azure-identity asks through `requests`, which trusts the list
  of certificates it is shipped with and not the computer's, so behind a company's own
  certificate it would fail where Haute's other requests (urllib) pass. The credential is
  given a transport whose adapter adds the computer's (`ssl.create_default_context()`), for a
  direct connection and through a proxy alike. azure-core's log of each request and answer,
  headers included, is kept out of the server's (`_logging`, at `WARNING`).

**A save that writes the project's own files (`save_project_files`).**
`save_project_files(writes, removes, working, *, operation, message, cwd) -> str | None`
(`_git_transactions.py`, a `_serialized_mutation`) is the one way the editor writes a
project's own files and records them: Have CI make it (`_ci_lock_offer.turn_on_ci_lock`, the
`ci-lock` operation) and Push's take-in of CI's lock
(`_git_package_lock.take_in_ci_lock`, `take-in-lock`). *writes* maps each path, from
*cwd*, the project's root, to its new bytes; *removes* lists the paths to remove. The save is
made before any file or ref changes, and one recorded operation then moves the save history
to it and writes the files from it (second branch review P04-2):
1. `resolve_ledger(working)` checks the save history out, as every save does first, so all
   that follows is of the files the save is made over.
2. Each path is given git's spelling once (`_git_spelling`), and that spelling is the only
   one used after: the rules check, the first save, the tree, the record and the files git
   writes. Each is held to the project's rules (`_artifact_paths.project_write_targets`): the
   first that is a link, a hard link, a folder or leads out raises `ProjectWriteRefusedError`
   naming it, before any object is made.
3. The first save: `commit_save` ("Updated project files") of those paths git takes
   (`ls-files --cached --others --exclude-standard`: tracked, or new and not ignored) and of
   the project's new files (`_new_project_files`), when there are any, records what is on
   disk as it is, so the rewrite loses nothing and every save from
   then on holds every project file (The project's own files, above); it records nothing
   when they are already as the save history has them. Each path must then be in step with
   the save history's tip: unchanged against it, index and disk, where the tip has it, and
   neither on disk nor in the index where it does not. One that is not, such as a file an
   ignore rule keeps out of every save, refuses with `GitDomainError` ("<files> could not be
   recorded as they are, so nothing was written."), nothing further changed.
4. The save, on the tip the first save leaves. Each write's blob is `hash-object -w
   --path=<path>` of its bytes, from *cwd*, the path's filters applied as `git add` applies
   them, so the blob is what a save of those bytes on disk would record; its mode is the
   tip's for that path, else 100755 for one of
   `EXECUTABLE_FILES`, else 100644. Each removal is a mode-0 entry. The tree is
   `_git_core._tree_with(<the tip's tree>, entries)`, each path named from the repository's
   root (`rev-parse --show-prefix`, then its spelling). A tree equal to the tip's returns
   `None` with nothing more done, as an idempotent save does. Otherwise the save is
   `_commit_tree(tree, <tip>, message=message)`: one parent, signed as every commit Haute
   makes is. It holds the writes and removals alone, since the first save took the
   project's new files.
5. The operation, `Operation(operation, cwd, cwd)`, is first told what the save was made
   over (`Operation.expect`): the ledger at the tip the save was built on, and HEAD naming
   the ledger. Its steps are `refs({"refs/heads/<ledger>": save})`, the ledger from that tip
   to the save, then `write_files(must=<the paths the save changes>)`, git writing the files from
   HEAD, now the save. Its commit point is its last step. Before it writes the record,
   `run()` holds the repository to what it was told and what its files step must write:
   - a slot `expect` names that no longer holds that value (a commit made to the ledger,
     or a branch checked out, from a terminal while the save was being made) refuses with
     `GitDomainError` ("The save history changed while the files were being prepared, so
     nothing was written: try again."), no record written and nothing moved, the commit
     and its files kept; without `expect`, a step's expected value is read when the step is
     added, which would take that newer tip as the start and replace it with a save built
     on the older one;
   - a path the files step names that `_written_files` leaves out, because it is no longer
     in step (edited after step 3), refuses with `GitDomainError` naming it ("<files> changed
     while the save was being made, so nothing was written: save again."), nothing moved and
     no file written, the edit kept. An operation's other steps keep the rule they have: a
     path not in step is the analyst's, carried through.
   Its *files* are then exactly the paths the save changes, and they are named in the
   interruption ("Having CI make the package lock stopped
   part-way: .github/workflows/ci.yml, haute.toml, pyproject.toml."). The record holds no bytes: the tip and the save hold both versions of every
   file, and the save's blobs are reachable from the ledger once it has moved. The save is
   returned.

What the index and the files hold:
- **Finished:** the ledger at the save; each changed path's index entry the save's, and its
  file as git writes the save's blob, with the line endings a checkout gives it (LF where
  `.gitattributes` says so, as the scaffolded one says for every file the two writers touch
  but `uv.lock`; otherwise as `core.autocrlf` has it, as after any checkout), so none of
  them is a tracked change. Every other index entry and file is untouched, content the
  analyst staged included.
- **A failure it catches** (a step that raises: the ref transaction refused, or
  `GitFilesInUseError` for a file another program holds): both steps come before the commit
  point, so `recover` moves the ledger back to the tip and writes the files from it, each
  path in the index and on disk as before the operation; the record is removed and the
  failure raised. The first save stays, having recorded what was on disk and changed no
  file.
- **A stop** (the process killed), or a put-back that cannot finish: the record stays and
  the clone is interrupted. Retry reads the ledger: at the tip it puts the operation back as
  above; at the save it goes forward and writes the files from it, so a stop after the
  ledger moved, whether no file or some of them had been written, ends as a finished save.
  A file holding neither the tip's version nor the save's is refused by name, as in any
  operation.

Nothing is put back in memory, the index is never read or restored by the caller's spelling
of a path, and whether the save landed is never read from the ledger's tip after a failure:
the record says it. `_refuse_unrecorded`, the net under `commit_save`, has no part in it:
the operation's own check of its files after writing them (`_files_out_of_step`) is the net.
`_artifact_paths.write_project_files`, `_file_ops.atomic_replace_files` (with the removals
`_file_ops._publish_together` took for it alone), `_index_entries` and
`_restore_index_entries` had no other callers and are removed, and so is
`_git_package_lock._changes_only`: the take-in's save changes the two lock files alone by
construction.

An assistant apply and undo save through the same service and answer the same fields: the
applied change's record (`AssistantChangeRecord`) and the undo's response
(`AssistantUndoResponse`) are each a `SaveCapture`.

Every route that writes project files captures them through the save module's
`capture_save_in_ledger(root, rel_paths, warnings, message)`, which returns a
`LedgerCapture` (`git_sha`, `identity_required`, `uncaptured`) and answers it in the shared
`schemas.SaveCapture` fields. No repository: no capture and nothing owed. A repository
with no working branch chosen: no capture, a warning ("Changes saved, but no working branch
is chosen, so version history doesn't have them yet. Choose a working branch to keep
them."), and every path `uncaptured`. A missing identity skips the commit with a warning
and `identity_required`; a `GitDomainError` or
`GitError` is a warning, the repository and identity probes included, so a
`GitBlockedError` they raise is the warning "Changes saved; version capture failed: <its
message>", never the identity prompt or nothing owed. A skipped or failed capture names its paths in `uncaptured`, since
the pathspec-scoped commit of a later save never takes them; `POST /api/git/capture` takes
them later.

`haute ci update` and a `haute init` re-run capture through it too, with
`capture_new_files` (`haute/cli/_init_cmd.py`): of the files they generate (every generated
file, so one an earlier run wrote and nobody committed is taken too) and the other files a
re-run wrote, those Git does not track yet, in one save whose default message names them:
untracked (`git ls-files --others --exclude-standard -z` on their literal paths) or staged as
an addition against `HEAD` and never committed (`git diff --cached --name-only
--diff-filter=A`), as a capture whose commit failed leaves its files, so the next run
still takes them. Their changes to tracked files, and the workflows they prune, are left on
disk for review and the milestone's sweep. Since `commit_save` checks the ledger out, the
capture is made only while the checkout is on the chosen working branch's ledger; on any other
branch, or a detached `HEAD`, it is skipped, saying where the checkout is, so no other
branch's files are replaced. A capture made is reported with the files it took; one skipped or
failed prints why and names its files as not yet in version history, pointing at `git
status`, which lists new files where `git diff` does not. Outside a repository there is
nothing to capture.

Every public mutation entry point acquires the reentrant repository lock before its first
precondition read and holds it through Git changes, clone-state writes, and any put-back.
Nested calls such as `commit_milestone` → `commit_save` → `resolve_ledger` reuse the same
lock. Pure Git history/object readers do not acquire the engine lock, but every clone-state
reader in `_git_state.py` acquires it for the file read so it cannot overlap an atomic state
transaction.

The project's writers hold the same lock across their whole transaction:
`SavePipelineService.save` (the canvas save, a save with persisted submodels, the assistant's
Apply and undo) from its base-revision check through every artifact write, the rollback of a
failed one, stale-config cleanup and the ledger capture, and
`_pipeline_repair._commit_repair_plan` (a node-scoped save and every repair apply) from its
revision and artifact re-checks through staging, verification and rollback. Both run in a
worker thread entered after the project's `save_lock`, the order `project_write` uses; no
holder of the repository lock waits for `save_lock`, so the order cannot deadlock, and the
capture's `commit_save` re-enters the lock its save already holds. A milestone, restore or
switch that arrives during a save therefore waits for it and then sees all of its artifacts,
or, after a failed save's rollback, none of them.

**The tree fence (`_rewrite_tree(*args, cwd)`).** Every command that rewrites the working
tree runs through it, and only as a checkout or fast-forward step of a recorded operation.
The fence:
1. checks for a git operation in progress, then records `_tracked_changes` (`status
   --porcelain -z --untracked-files=no`);
2. runs the command, keeping its stderr;
3. treats as out of step any tracked change that was not there before, and every file stderr
   names as not replaced (`unable to unlink old '<path>'`) or not removed (`unable to unlink
   '<path>'`). The stderr catches a file that was already changed before a forced checkout,
   and one left behind untracked, which the status comparison cannot. With none, a non-zero
   exit is an ordinary `GitError`.

When files are out of step it raises `GitFilesInUseError`, naming the files stderr reports,
else the out-of-step ones. It puts nothing back itself: the operation it is a step of does,
from its record.

**Recorded operations (`_git_operation.py`).** A mutator builds an `Operation(name,
project_root, cwd)` once every refusal has been checked and every commit object it needs has
been made (`commit-tree`), then adds its steps in order. Each step reads the value its slots
have after the steps before it (from the live repository for a slot no earlier step set,
unless `expect(slot, value)` named the value the caller built its steps from, which the
operation then expects instead, `run()` refusing before the record when the live slot
differs) and is dropped when it would change nothing:
- `refs({ref: sha | None})`: one `update-ref --stdin` transaction, `create`, `update` with
  the earlier value as the expected one, or `delete`, all or nothing;
- `checkout(branch)`, `checkout_detached(sha, force=False)`: HEAD to a branch or a commit,
  writing the files, through the fence;
- `fast_forward(sha)`: HEAD's branch to *sha* with `merge --ff-only`, through the fence;
- `write_files(must=())`: `restore --source=HEAD --staged --worktree` of the record's files
  (the write after the ledger moved of a restore, a bring-in and a save of the project's own
  files); a path in *must* that the record's files leave out, being out of step when `run()`
  computes them, refuses the operation before the record, by name, so a save of the
  project's own files never ends with one of its files silently left as it was;
- `head(ref)`: `symbolic-ref HEAD <ref>`, no files (the hooks' pass);
- `working_branch(name | None)`: `state.json`;
- `trash(entry_id, entry | None)`: one tombstone added or removed;
- `call(fn)`: runs *fn* between two steps, setting no slot; a call is never the last step,
  since only the refs show how far an operation got.

`committed()` puts the commit point after the steps added so far; by default it is after the
last. `run()` with no steps does nothing. Otherwise it refuses while another operation is in
progress in the thread, or a record is there (`GitInterruptedError`), puts HEAD and the
branches it names in *initial* (`_pin_head`), so the commits the files come from are the
record's and a branch moved after a stop is found, and works out *files*. The files hold
HEAD's commit before the first step (the empty tree for an unborn HEAD), then HEAD's commit
after each step that writes files, unchanged by one that does not (`_worktree_commits`): a
step that moves HEAD or a ref alone, as the hooks' pass does, names no file. *files* is
every path that differs between the first of those commits and any later one, less every
path not in step when the record is written, a tracked change (the analyst's own edit) or a
path the first commit lacks that is on disk (an untracked or ignored file). It then writes the record, performs
each step inside `_ref_moves_permitted()`, wipes the caches when the operation does, and
removes the record. On an `Exception` it calls `recover` with *failed_step*, the step
that raised. That step is unfinished, whatever its git command did before failing (a
checkout or fast-forward the fence refuses has moved its ref already): an operation whose
failing step comes before its commit point is put back before the call returns, and one
whose failing step is at or past it keeps the record. The original failure is re-raised,
from whatever `recover` raised when that could not finish. A stop that is not an `Exception` (the process killed, or
interrupted from the keyboard) leaves the record as it is.

*files* and every file command of the operation and of `recover` are the repository's top
level's: `_worktree(cwd)` is git's top level (`rev-parse --show-toplevel` from *cwd*, or
from the current project's root), never *cwd* itself, which for a project in a folder of its
repository is below it. The paths git reports (`diff`, `status --porcelain`, `ls-tree`) start
there, and the commands that take or print paths from where they run (`ls-files`,
`restore`, `hash-object --stdin-paths`) and the checks on disk run there too, so a project
below the repository's root has its files named, written and checked where git keeps them,
by an operation and by Retry alike. The caches an operation wipes are the project's
(*project_root*).

`recover(project_root, cwd, failed_step=None)` is the one routine that acts on a record, for
the caught failure and for Retry:
1. It reads every slot live and finds the steps whose state equals them all. With none,
   the refs moved after the operation stopped: `GitTransactionError`, the record kept.
2. For Retry (no *failed_step*), the last such step at or past the commit point goes forward
   from there to the last step; before it, back from the first such step to the first
   state. For a caught failure, *failed_step* decides:
   before the commit point back to the first state, at or past it the record is kept and
   nothing more is done.
3. Each of *files* on disk must hold one of the versions the commits the files hold in the
   record's states give it (`hash-object --stdin-paths`, with the path's filters); one that holds neither was
   changed after the operation stopped, and is refused by name ("<files> changed after
   <operation> stopped. Move the changes aside, then choose Retry."), nothing changed. A file
   git cannot read is left to the check in step 6.
4. It walks the slots there one recorded step at a time (`_walk`), undoing the steps in
   reverse order going back. Each step sets one kind of slot, so each transition is one
   `update-ref --stdin` transaction expecting the values of the state it leaves, one HEAD
   update (`symbolic-ref`, or `update-ref --no-deref` for a commit), or one write of the
   recorded working branch or of a tombstone (`_apply_transition`): a recovery that itself
   stops or fails leaves a state of the record, and the next Retry goes on from it. A git or
   file error here raises `GitTransactionError`, the record kept.
5. It writes *files* from HEAD: `restore --source=<HEAD's commit, or the empty tree for an
   unborn HEAD> --staged --worktree --pathspec-from-file=- --pathspec-file-nul` for each one
   the index or HEAD's tree holds, and removes one on disk that neither holds, a leftover of
   the operation; git's own words are logged when the restore fails.
6. It checks the result: every slot at its target, and each of *files* in step, tracked and
   unchanged where HEAD's tree has it, and neither indexed nor on disk where it does not.
   Files that are not raise `GitFilesInUseError`, the record kept.
7. It removes the record, and wipes the caches when it went forward in an operation that
   does.

**Interrupted (`.haute/operation.json`).** While the record exists, readiness answers
`"interrupted"`, and every `_serialized_mutation` refuses with `GitInterruptedError` once it
holds the lock: Commit, Restore, a save's capture, a switch, a catch-up, a push, a save of
the project's own files and every other git action; the offer to have CI make the lock is
not made meanwhile. `retry_interrupted(project_root, cwd)` (`_serialized_while_interrupted`)
calls `recover` with no *failed_step*, so the refs decide which way it goes. With no
record it does nothing. Its route runs under `pause_watcher()` and announces the tree change
like the other paused routes.

**Milestone.** `commit_milestone(message, project_root, version_label, cwd, allow_fork,
pipeline_folder)` → reads the recorded working branch from `_git_state.read_working_branch` →
refuses a git operation in progress (`_assert_no_git_op_in_progress`) →
unless `allow_fork`, calls `divergence_state(working)` (local-refs-only, no fetch) and raises
`GitMilestoneForkError` if the leg is `"behind"` or `"diverged"` → before the merge,
`_residual_tracked_changes` enumerates every modified path already tracked by Git, and
`_pipeline_folder_new_files(pipeline_folder)` adds every new file under the pipeline folder
(`git ls-files --others --exclude-standard -z` on its literal pathspec). That sweep takes
only the names `_project_layout.versioned_name` accepts, the rule the Files panels show and
take: a path with a dot-name part (`.env.local`, `.DS_Store`, an editor's lock file,
`.ipynb_checkpoints/`, `.haute_build/`) or a `__pycache__` part, or a `*.pyc` file, stays
out even where `.gitignore` lacks it, and a file `.gitignore` ignores stays out. So does an
atomic write's staging file (`src/haute/_file_ops.py::is_staging_name`, `<stem>.<8 hex>.tmp`),
which a writer killed before its rename leaves beside its target. The route passes `pipeline_folder` from
`_project_layout.pipeline_folder`; `None` (no pipeline folder below the root) adds nothing.
Any swept path inside the pipeline folder that is a file larger than
`VERSIONED_FILE_LIMIT_BYTES` raises `GitDomainError` naming it, its size and the root's
`files/data/` as the place for it, before anything is committed. A non-empty sweep is recorded in
one final ledger save with the fixed message `"Updated project files"`, without hooks; a new
file outside the pipeline folder is never included, the project's own files apart, which
join the sweep (`_new_project_files`) for a Commit no save preceded (The project's own
files, above) → `_run_commit_hooks` runs the project's
`pre-commit` and `commit-msg` hooks, the ones a `git commit` of the milestone would run, when
either is installed where git looks for it (`git rev-parse --git-path hooks/<name>`, which
follows `core.hooksPath`). The milestone's saves are already on the ledger, so for the hooks
HEAD names the working branch (`symbolic-ref`, no checkout; the `milestone-hooks` operation,
whose steps are HEAD to the working branch, the hooks, and HEAD back to the ledger) and a
scratch index
(`GIT_INDEX_FILE`, `read-tree` of the ledger) holds the ledger's tree: the milestone's changes
are what is staged, and the real index and files are untouched. Each hook runs through `git
hook run --ignore-missing` (git 2.36 or later; an older git with a hook installed is refused
with "This project has a <hook> hook, and running it needs git 2.36 or later. Update git,
then commit again."), bounded by `_HOOK_TIMEOUT_SECONDS` (300 s). A hook that exits non-zero
refuses the milestone with "The project's <hook> hook refused the milestone: <the end of what
it printed>", nothing recorded, except a `pre-commit` refusal whose output holds ruff's
concise diagnostics (`<path>:<line>:<column>: <code> <message>`, paths relative to the
repository's top level), which `haute._lint_refusal.explain_lint_refusal` says instead: "the
project's pre-commit hook found <n> problem(s) to fix first:", one line per problem (at most
five, the rest counted) naming the node whose decorated top-level function on `pipeline` or
`submodel` holds the line, or the file and line outside one, with the line quoted (cut to 60
characters) and ruff's message and code, then "Change each line, save, and commit again. To
keep a line as it is, end it with `# noqa: <code>` (its code). More: <docs URL>"
(`REFUSAL_GUIDE_URL`); output holding no such line, another hook's or ruff failing to run,
keeps the generic refusal; `commit-msg` gets the message in a file and may rewrite it,
and a message it empties is refused. A hook that succeeds has `_run_hook` return what it
printed, and `_run_commit_hooks` returns the message with `checks_left_to_ci`, true only
when the pre-commit hook ran, its output holds `haute._scaffold.CHECKS_LEFT_TO_CI_NOTE` as a
complete line (the scaffolded hook's line for finding no `uv` on its PATH), and the file git
ran, `git rev-parse --git-path hooks/pre-commit`, is Haute's (`haute._scaffold.is_haute_hook`:
it holds `PRE_COMMIT_HOOK_MARK`), read only once the line is there. Neither the tracked
`.githooks/pre-commit` nor whether `uv` is on the server's PATH decides it, since neither says
what the hook that ran did: a team's own hook printing the same line gives false.
`commit_milestone` returns it on `GitCommitResponse.checks_left_to_ci`. A hook that refuses, or anything else that ends the
hooks with an `Exception`, has the operation put HEAD back on the ledger; a server that
stops in them leaves the record, and Retry puts HEAD back. The scratch files are removed in
a `finally`. What `pre-commit` left changed
on disk, swept by the same rules, is recorded as one more save without hooks, "Changes made by
the project's pre-commit hook" → `merge_to_working`
validates the message (non-empty, no C0 control characters — a stray record-separator would
corrupt the ledger-save parser's delimiter), runs `check_invariants` (see below) and raises
`GitDomainError` on any violation, computes `merge_base(working_tip, ledger_tip)` and raises
if it already equals the ledger tip ("no new saves"), then requires
`refs/tags/version/<label>` to satisfy Git's complete full-ref format (invalid labels are a
user-facing `GitDomainError` rather than a raw plumbing failure), rejects any duplicate tag
before mutation, and builds the merge purely via
`commit-tree <ledger's tree> -p <working_tip> -p <ledger_tip> -m <message>`. With a label,
`hash-object --literally -t tag` writes the fully Haute-constructed annotated-tag payload
without invoking platform-dependent tag fsck. The `milestone` operation's one step is then
one `update-ref --stdin` transaction that applies the working-branch CAS and, with a label,
the tag-ref creation atomically — no checkout or index,
and a label conflict or ref race leaves both refs unchanged. `_run_git` passes stdin as
bytes so Windows cannot translate the transaction's required LF separators to CRLF.

**`check_invariants(working, cwd)`** — the healthy-state check run at every milestone and
exposed via `working_branch_status`. Pre-spawn (ledger doesn't exist yet) returns no
violations. Otherwise: `merge_base(working_tip, ledger_tip)` must exist (else "share no
history"); that base must be an ancestor of the ledger tip (else "merge-base is not on the
ledger"); and the working tip's TREE must equal the merge-base's tree (else "the working
branch was advanced outside haute"). This is deliberately NOT naive ancestry — it is false
from the first milestone onward by design, because the working tip's tree after a milestone
equals the last-merged ledger commit's tree, not an ancestor relationship.

**Fork (`create_working_branch`).** Two structurally different paths share one function:
- No recorded working branch yet → delegates to `set_working_branch(..., create=True)`
  (adopt-create off real HEAD; no fork bookkeeping).
- A working branch exists → resolves the fork point (`at=None` → current working tip;
  `at=<sha>` → that commit) and classifies it.
  - **Milestone:** on the current branch's first-parent spine.
  - **Pending save:** an ancestor of the ledger tip and not of the working tip.
  - **Folded save:** an ancestor of the working tip off the spine.

  Anything else is refused: "You can only branch from a milestone or a save on the current
  branch." For a save, `_crystallize_milestone(anchor, save, name)` synthesises an
  anchoring merge commit (parents `[anchor, save]`, the save's tree), so the new branch
  opens at a clean milestone. For a pending save the anchor is the working tip. For a
  folded save it is the first parent of the oldest spine milestone the save is an ancestor
  of (`_folding_anchor`). Then:
  Each way is one `create-branch` operation, put back whole when it fails.
  - `move=False, switch=False` (default): one ref transaction creating `name` and
    `ledger_name(name)` at the base; current HEAD and branch untouched.
  - `switch=True`: that transaction, then a checkout of the new ledger and the recorded
    working branch set to `name`, the current pair's refs untouched. It first refuses a git
    operation in progress, and files off version history (`_assert_way_clear`, below), since
    the checkout replaces the files.
  - `move=True`: only legal at the latest milestone or a pending save (not an older
    milestone or a folded save), and not with `switch`, which it implies. Refuses if the spawning ledger's later commits are already published on
    ANY remote and the rewind would orphan them (checked per-remote via `_is_ancestor`),
    steering the user to a parallel fork instead. Otherwise: computes the new ledger tip
    (reuse the pending chain, or `_replay_onto` the crystallized base via `commit-tree`
    per-commit, preserving author/committer identity and dates through `GIT_AUTHOR_*` /
    `GIT_COMMITTER_*` env vars). Before replay, every to-be-relocated commit must have
    exactly one parent; an external merge is rejected because linear replay would destroy
    topology. The operation then creates both new branches in one transaction and checks
    out the new ledger (its tree matches old HEAD's, so uncommitted edits carry across
    untouched), rewinds the spawning branch's ledger to the fork point, and records the new
    working branch.

**Open tabs and the branch.** The server's branch watcher (`server._branch_watcher`) watches
the git directory's `HEAD` (`rev-parse --absolute-git-dir`, not recursively), which every
checkout rewrites, a terminal's `git switch -c` included, which changes no file the file
watcher sees, and which that watcher skips with `.git`. `_tell_branch_change` reads the
checkout (`symbolic-ref -q HEAD`, else HEAD's commit) and the recorded working branch, and
publishes `git.branch.changed` (`{checkout, working_branch}`) when they differ from what it
last told; its first reading, at startup, is the baseline. A change while a git route holds
the watcher pause is skipped there and told once the route has answered (`_broadcast_tree_change`
calls it), so a tab never reads an operation half done. A project that has no repository
when the server starts is not watched. Each tab then reads its readiness again
([frontend-git-ui](../frontend-git-ui/low-level.md)). Each of the project Save's writes names
the branch the saving tab shows, and `routes._save_pipeline.refuse_another_branch` refuses
it, under the repository lock and before anything is written, when the project has moved:
the capture of files left uncaptured (`POST /api/git/capture`), the workbench form's save
([workbench](../workbench/low-level.md)) and the pipeline save
([server-api](../server-api/low-level.md), `POST /api/pipeline/save`). The working branch the
clone records is compared without git, so another one recorded refuses even in a repository
git refuses to work in; there the checkout alone is not checked, and the save lands on disk
with its capture's warning. The editor reads the branch once, when Save is pressed (before a Save queued behind another waits its turn), and names
it in all three writes; a capture refused as `branch_changed` ends the Save before the form
or the pipeline is written.

**Files changed outside Haute (`_assert_way_clear`, `GitUnrecordedFilesError`,
`settle_unrecorded`).** Every operation that replaces the project's files runs one check
before its operation is recorded: a switch (`set_working_branch` to an existing branch, the
destination its ledger tip, or its working tip before the ledger spawns), opening a new
branch (`create_working_branch(switch=True)`, the base), Catch up (when the ledger moves, the
remote ledger's tip), Spin off a copy (the adopted ledger's tip) and an archive or an
unconfirmed delete of the current pair (its last milestone). The files it names are every
tracked file that differs from HEAD (`_tracked_changes(with_sources=True)`, a CSV saved in
Excel among them, and both names of a staged rename, whose source's removal is part of it)
and every file on disk, untracked or ignored, where the destination has one that HEAD's tree
lacks (`diff --diff-filter=A HEAD <destination>`, which git's checkout would refuse or
overwrite). An operation leaving the branch the files were changed on (a switch, opening a
new branch, the archive or delete) is checked always; one staying on it (Catch up, Spin off)
only when the checkout changes HEAD's commit. Adopting the branch the project is already on
replaces nothing and is let through, as is Create & Move, which carries uncommitted edits by
design, and a confirmed delete, which discards them. Any file named raises
`GitUnrecordedFilesError` carrying every file, worded "<files> has/have changed on disk
outside Haute since the last save. Before <switching to 'other' | opening '<name>' | catching
up | spinning off a copy | archiving '<X>' | deleting '<X>'>, record it/them as a save on this
branch, or put it/them back as version history has it/them." (five named, the rest counted),
which the failure answers make 409 `unrecorded_files` with `files` and `token` beside the
message. *token* (`_unrecorded_token`) is a digest of what the files were when the analyst
was asked: the branch the checkout is on and, for each file, its blob on disk and at HEAD.
The five routes' requests, and the hosted parent catch-up's (`GitUpstreamPullRequest`), take
`settle: GitSettleUnrecorded {choice: "record" | "put-back", files, token}`, the analyst's
choice for those files: `_rewriting_tree(background, settle)` refuses a path that is not an
ordinary one inside the project (400), then, under the repository lock the operation
re-enters, calls `settle_unrecorded`, which first refuses, touching nothing, files whose token
differs ("<files> has/have changed since you were asked about it/them, so nothing was
recorded or put back. Look again, then retry.": another tab recorded them, switched branch
or edited them while the question was open), then records them as one save on the
working branch with the sweep's message, "Updated project files" (a working branch and an
identity required, each refused in words, and a file over the history limit refused by
name), or puts them back: `restore --source=HEAD --staged --worktree` for those HEAD has, and
for one it lacks the staged addition undone and the file removed. Only the named files are
touched; the operation then checks the way again and names any file changed since. Files the
settlement changed are announced (`git.tree.changed`) although the operation after it fails,
since the watcher was paused and no background task runs.

**The lock file.** Every route that may rewrite the files runs inside `_rewriting_tree`, so it
is where a change to the project's `requirements.lock.txt` (`REQUIREMENTS_LOCK_FILE`, at
`current_project().root`, a nested project's own root) is seen. In a local session
(`_project_storage.state_volume_configured()` false), under the repository lock and before
`before_settle` and the settlement, `_lock_notice.look` reads the file's bytes; in a `finally`
inside that lock, after the action whether it answered or failed, it reads them again. A
difference is recorded (`_lock_notice.record`): `changed` for bytes that differ or a file
added, `removed` for one gone, `unreadable` (with the reason) when it can no longer be read;
the same bytes, or absent both times, record nothing, and neither read raises. Bytes on disk,
not HEAD's blob, since a restore over an unrecorded edit, a Put back or a Retry can change the
file with HEAD the same. A recorded notice publishes `git.branch.changed`, so every tab reads
the readiness again (once the response is sent, or at once when the action failed). The notice
is kept in the server's memory by project root until `POST /api/git/lock-notice/dismiss` or
the server stops, which reinstalling needs anyway, so a reload, another tab, or a reload the
action itself makes still sees it. Dismissing publishes `git.branch.changed` too, so it leaves
every tab. `_with_storage_state` adds it to every readiness answer as
`lock_notice`. A hosted session records none: its packages are its app's. A
recorded save before Catch up is a save the remote lacks, so the catch-up refuses as for any
local save and offers Spin off a copy, which keeps it on the set-aside line; putting the
files back lets it complete.

**The volatile wipe (`_wipe_volatile_artefacts`).** Restore, Catch up and Spin off a copy
wipe `_VOLATILE_ARTEFACTS` once their files are in place, so a refused or failed one deletes
nothing. The wipe is best-effort and covers only reconstructable caches: the root's
`__pycache__`, `.haute_cache`, `.cache` and the tool caches. It never touches `files/`, the
analyst's local data and results, or `output/`, where Apply Optimisation reads published optimiser
results. `_assert_no_git_op_in_progress` checks `MERGE_HEAD`/`CHERRY_PICK_HEAD`/
`REVERT_HEAD`/`rebase-merge`/`rebase-apply` under the git dir.

**Restore a version (`restore_version`).** `restore_version(sha, project_root, cwd,
pipeline_folder)` holds the repository lock throughout. It refuses, with a `GitDomainError`
and no change, in this order:
1. The clone is interrupted, no working branch is recorded, a git operation is in progress,
   or no git identity is set
   ("Restoring a version needs a git identity. Set your name and email first.").
2. `_validate_ref_name` refuses a ref that could reach git as a flag. `resolve_ledger` then
   puts HEAD on the ledger, and `_rev_parse` refuses a ref that is not a commit ("No commit
   found for …").
3. The commit is neither an ancestor of the working tip (milestones and the saves folded in
   them) nor of the ledger tip (pending and earlier saves): "You can only restore a version
   from this branch's history."
4. `_unrecorded_project_files` (the milestone's sweep: tracked changes, new pipeline-folder
   files, the `VERSIONED_FILE_LIMIT_BYTES` refusal) is empty and the target's tree equals the
   ledger tip's tree: "This is already the current version."

Then:
5. A non-empty sweep is committed as one ledger save, "Updated project files".
6. A path the target's tree adds against HEAD's (`diff --name-only --no-renames
   --diff-filter=A -z HEAD <sha>`) that already exists on disk refuses, naming up to five
   paths ("…would overwrite a file that is not in version history: <paths>. Move or rename it
   first."). The sweep's save stays.
7. `commit-tree <sha>^{tree} -p <ledger tip>`, message `Restored <short sha>: <target
   subject>` with a `Restored-from: <sha>` trailer.
8. The `restore` operation: its first step, the commit point, advances the ledger by CAS to
   the restore save; its second writes the record's files from HEAD (`write_files`), which
   writes the target's files, brings back deleted ones and removes ones added since, leaving
   untracked and ignored files and `.haute/` alone. It then wipes `_VOLATILE_ARTEFACTS`.

A failure writing the files, or a server that stops after the ledger moved, leaves the
ledger at the restore save, so it is not undone, and the record stays: readiness reads
`interrupted`, and Retry writes the files. A file another program holds raises
`GitFilesInUseError`. The route runs it inside
`pause_watcher()`, then calls `_project_storage.enqueue_push()` as a save's
capture does. `commit_milestone` takes its sweep from the same
`_unrecorded_project_files`. A restore's sweep is saved with `project_files=False`: its
target holds none of the project's own files that are new now, so recording them first
would have step 8 remove them.

**The project's hook in a clone.** `set_working_branch`, once its arguments are valid and
before it changes anything, installs the project's `.githooks/pre-commit` (which `haute init`
scaffolds and the seed versions) as the repository's `pre-commit` hook, executable, when the
file exists, no `core.hooksPath` is configured and git's hook path holds nothing
(`pre_commit_location`, the one answer `haute init` installs the hook by too): a clone
carries no `.git/hooks`, so its first working branch brings the hook its saves and milestones
then run. A hook already there is left alone.

**Adopt-create's start (inside `set_working_branch`, `create=True`, a born repository).**
The new branch starts at HEAD, unless HEAD is a save of a working branch's ledger off every
working branch's first-parent spine. `_branch_start` reads every working branch whose ledger
exists from `_list_branches_with_tips`.
- **On a spine:** HEAD is a milestone, and the branch starts there.
- **A pending save of `W`:** an ancestor of `W-save`'s tip and not of `W`'s. The branch
  starts at `_crystallize_milestone(W tip, HEAD, branch)`.
- **A folded save of `W`:** an ancestor of `W`'s tip off its spine. It starts at
  `_crystallize_milestone(_folding_anchor(W tip, HEAD), HEAD, branch)`.

These helpers live in `_git_setup.py` and are shared with `create_working_branch`. The
anchoring commit's tree is HEAD's, so the checkout of the new ledger at it changes no file
and carries any uncommitted edit across. The `create-branch` operation's steps are one ref
transaction creating the branch and its ledger at the start, the checkout of the ledger, and
the recorded working branch set to the new branch.

**Unborn-repo seeding (inside `set_working_branch`, `create=True`).** Only triggers when
`HEAD` has no commits. If the current unborn branch is not `main`, it is renamed to `main`
first, so the seed root commit lands on `main`, the branch Haute's GitHub and Azure DevOps CI
files publish from (`CI_PUBLISH_BRANCH`), never on the branch about to be created or on the `master` that Git
for Windows' `init.defaultBranch` and a clone of an empty repository give — refusing with a domain error if a born `main` already exists
alongside an unborn HEAD (only reachable via `checkout --orphan` outside haute).
`ensure_gitignore_guards` is asserted against the repo toplevel (defence-in-depth for a
foreign `git init` repo). The index is cleared (`git rm -r -f -q --cached --ignore-unmatch
-- .`) so pre-staged content can't bypass the seed gate, then `git ls-files --others
--exclude-standard -- <_seed_pathspecs()>` lists what's both permitted (the pathspec allow-
list) and not `.gitignore`d (the deny gate). `_seed_pathspecs()` is the project's own files,
from the lists every save takes them from (`PROJECT_FILES`, `PROJECT_FOLDERS` and
`GENERATED_CI_FILES` of `haute._scaffold`), so a root commit cannot lack a file `haute init`
writes, `.gitattributes` among them, followed by `_SEED_PATHSPECS`, the pipeline's kinds of
file wherever the project keeps them (`*.py`, `*.haute.json`, `config/`, `workbench/`,
`prompts/`, `tests/`, `.githooks/`, `.github/`). `_outside_environments` then drops every file
under a folder below the top level that holds a Python environment's marker
(`_ENVIRONMENT_MARKERS`: `pyvenv.cfg`, `conda-meta/history`, listed with `ls-files --others`
and no ignore rules, since a rule hiding the marker need not hide the environment's files),
whatever the folder is called; a marker at the top level is the project folder itself and
drops nothing. More than `_SEED_FILE_LIMIT` (1,000)
files left is refused with a `GitDomainError` before staging, naming the count and the
top-level folder holding most of them: "The first version of this project would hold <n>
files, <m> of them in '<folder>/'. That is more than a project holds: move that folder out of
the project or add it to .gitignore, then try again." A file left larger than
`VERSIONED_FILE_LIMIT_BYTES` (100 MiB) is refused next by `_refuse_too_large_for_history`
(`_git_core`), the check the sweep before a milestone or restore applies to the pipeline
folder (`_refuse_unversionable`): "<path> (<size>) is too large for version history, which
takes files up to 100 MiB. Move it to the project's files/data/ folder, which stays on this machine,
and try again." A larger file the pathspecs leave out is never a candidate. The matched files are added through
`stage_paths`, with `:(literal)` prefixes so a filename containing glob characters can't re-expand the pathspec, the
pre-commit hook `--chmod=+x` so the root commit holds it executable on Windows too.
The staged index becomes the root commit's tree (`write-tree`), possibly the empty one, and
`commit-tree <tree> -m "Initial commit"` makes the root commit, which runs none of the
project's hooks, as a save does not. A `commit-tree` failure whose stderr mentions missing
author identity is translated to a `GitDomainError` steering the user to set identity first;
anything else re-raises as a plain `GitError`. The `seed` operation then renames the unborn
branch (`head("refs/heads/main")`) when it is not `main`, and creates the default branch
at the root commit, its commit point its last step. The *post-seed pair creation* is the
`create-branch` operation above, taken next.

A failure while seeding can leave newly appended `.gitignore` guards and index staging
changes, which leave working-tree file contents in place; a seed that finished is
deliberately permanent, whatever the pair creation after it does.

Adopting an existing pair is the `select-branch` operation: the ledger created at the
working branch's tip when there is none, the checkout of the ledger, and the recorded
working branch, each a step only when it changes something. Adopting a cloned project
(`adopt_cloned_lineage`) is opening a teammate's branch, the `open-remote-branch` operation
(below): one ref transaction setting the working branch and, when the remote has one, its
ledger to their remote-tracking tips, then the checkout of the ledger, else of the working
branch, and the recorded working branch.

**Milestone metadata and commit context.** Log rows use NUL-delimited fields, so tabs in
external commit subjects cannot shift the SHA/message/timestamp columns. Version labels are
read once per request with `for-each-ref`. The paginated milestone endpoint defaults to its
newest 20 entries, while `commit_context` explicitly reads the complete first-parent
milestone spine so commits older than that display window are still classified and anchored
correctly. It reads the target's ancestor set in batched commands, derives fold points from
the already returned parent columns, and never launches one subprocess per milestone. The
milestones' parents come from one `rev-list --parents --no-walk=unsorted --stdin` with the
SHAs on stdin, so a branch of any length stays within Windows' 32,767-character command line.

**Graph topology (`graph_topology`).** Reads every working pair's tip via one
`for-each-ref` call (`_list_branches_with_tips`), then for each branch reads its full
first-parent spine (`_first_parent_spine`, SHA-keyed cached). Branches are processed in a
deterministic order — the CURRENT working branch first (so a crystallized fork can never
have its spawning spine's tail mis-claimed as the current branch's own), then deepest-spine-
first, then name — greedily claiming spine commits into a shared `claimed: dict[sha,
branch_name]` map; the first already-claimed commit encountered walking a spine (newest to
oldest) becomes that branch's `fork_point_sha`/`fork_of`. `_fork_source_and_credit` then
distinguishes a genuine crystallized-fork spawn (whose oldest own commit is a synthetic
merge back into the parent's history) from an ordinary milestone-level fork, and — for a
genuine spawn — binary-searches the parent's spine (containment along a first-parent spine
is monotone) for the oldest parent milestone whose fold already contains the spawn source,
i.e. the row that should visually "take credit" for it.

**Push (`push_working_pair`).** This is the first and only publication boundary: `haute
init`, `haute serve`, `set_working_branch`, and `create_working_branch` perform no remote
mutation. The recorded working name must first pass the normal working-branch guardrails and
resolve specifically through `refs/heads/<working>`; an optional ledger likewise exists only
when `refs/heads/<ledger>` resolves, so a corrupted state value cannot reinterpret `HEAD`, a
tag, or another revision expression as a branch. Push then performs a strict `git ls-remote
--symref` inspection of the selected
remote using the noninteractive remote environment (`_remote_env`) and process launcher, with
`remote_timeout()` (the publication's own) as its deadline: a credential
helper may renew a credential it holds before the remote answers, and Git Credential
Manager's first sign-in after a quiet spell takes longer than ten seconds. When it would
have to ask the analyst it fails at once instead (`GCM_INTERACTIVE=never`). Unlike a best-effort poll, this helper must
preserve three outcomes: a successful advertisement with object refs, a successful
advertisement with zero object refs, and failure. An unborn symbolic `HEAD` without an
object SHA does not make the remote non-empty; any advertised branch or tag does. A timeout,
launch `OSError` or non-zero exit (authentication or network failure included) raises
`GitRemoteUnavailableError` with `refresh_failed`'s message, "Could not refresh '<remote>'.
Check your connection or credentials and try again." (a timeout, `timed_out=True`: "Could not
refresh '<remote>': git took longer than 5 minutes, so Haute stopped it. Check your connection
and try again."), the words Catch up and Spin off use;
stderr goes to the `git_remote_inspection_failed` log line. Output that does not decode or
parse raises a sanitized `GitError`. Either aborts before any push.

Advertisement parsing accepts only a `HEAD` symref to a Git-valid `refs/heads/*` target and
non-zero 40- or 64-hex object IDs attached to `HEAD` or Git-valid fully qualified refs; every
object ID in one advertisement must use the same width. A `^{}` pseudo-ref is allowed only
as the peeled form of a valid tag. Conflicting duplicate object lines, or an object `HEAD`
that disagrees with its advertised target branch, are
malformed. This validation is deliberately stricter than merely finding one usable branch:
an untrusted advertisement must be internally coherent before it can authorize publication.

Default resolution is selected-remote-aware and never accepts the current working or ledger
branch as a fallback. An advertised symbolic `HEAD` naming `refs/heads/<name>` is
authoritative for a non-empty remote; if that named ref is absent/dangling, the push refuses.
When a non-empty advertisement contains no `HEAD` symref, a distinct resolving local
`main` (then `master`) is an expectation: the matching advertised remote head is required,
and its absence refuses instead of selecting some other branch. If neither conventional
local branch exists, resolution considers names present both as advertised remote heads and
as distinct resolving base refs from either local branches or remote-tracking refs belonging
to that selected remote (never another remote): `main`, then `master`, then exactly one
remaining unmanaged intersection. No match or several matches refuses rather than guessing
which remote branch is the merge target. Including the selected remote-tracking namespace
keeps a normal clone usable when its remote `HEAD` is dangling and Git therefore created
`origin/main` but no local `main` branch.

For an empty remote, the symbolic target is used only when a distinct local branch of that
name resolves. Otherwise resolution checks a resolving local `main`, then `master`, then
requires exactly one remaining unmanaged local base branch after excluding the current
working/ledger pair, ledger-suffixed branches, archived branches, and branches that have a
managed ledger sibling. Zero or several remaining candidates is ambiguous and refuses.
The resulting `default_branch` is therefore deterministic, can be custom-named, and cannot
come from another canonical remote by accident.

For a zero-object-ref remote, the local default, working, and optional ledger refs are first
resolved to commit-SHA snapshots and must share history; a missing ref or missing merge base
refuses before mutation. `push_working_pair(remote, project_root, cwd, *,
default_needed=None)` then asks *default_needed*, a `DefaultNeeded`, which default the
project's files need, and refuses a bootstrap whose resolved default is another, before
either push, with a `GitDomainError`: "'<remote>' is empty, and pushing would make
'<default>' its default branch, but this project's CI runs on 'main'. Rename the branch,
then push: git branch -m <default> main" (`_bootstrap_refused`). A `DefaultNeeded` takes a
`ProjectFile`, a reader of one set of the project's files by their path from its root, and
answers a branch name or `None`. `_bootstrap_refused` asks it of the default's commit and
the working branch's (`_committed_file`: `git show <sha>:./<path>` from the project root)
and of the folder (`_folder_file`), and refuses at the first that needs another default.
The save ledger's commit is not asked. `commit_file(commit, rel, project_root)` reads one
file of a commit the same way and answers its text with its path from the
repository's root (`git rev-parse --show-prefix` from the project root, then *rel*), or
`None` where the file is not there: what a Push published, for the steps that act once it
has landed, the Azure DevOps pipeline's ([cli](../cli/low-level.md)) and the Package lock
run's, each asking by `GitPushResponse.working_sha`. `branch_file(branch, rel,
project_root)` answers the same for a local branch's commit, or `None` where the branch is
not there, for a step that reads before the push. The editor's Push (`push_with_ci_secrets`) passes
`haute._scaffold.ci_default_branch`, which answers `CI_PUBLISH_BRANCH` when a GitHub
workflow or the Azure DevOps pipeline among `GENERATED_CI_FILES` is one `is_haute_ci_file`
reads as Haute's, and `None` for GitLab's file, the setup action and a file of the team's
own; hosted publishing passes none. `bootstrap_default(remote, project_root, cwd, *,
default_needed=None)` makes the same decision for the step that sets secrets before a first
publication: it answers the default a bootstrap would give, or `None` when no bootstrap will
go ahead, a refusal by `_bootstrap_refused` included. Bootstrap then publishes in two pushes,
in order, with nothing else touching the network between them:

1. The default alone, through `_create_remote_default`: `git push --no-follow-tags
   --force-with-lease=refs/heads/<default>: <remote> <default_sha>:refs/heads/<default>`.
   The push that initialises a remote carries exactly one ref because GitHub was observed
   (27 October 2026) never to trigger `push` or `pull_request` workflows in a repository
   whose first push created more than one ref, atomic or not, while a repository initialised
   with one branch behaves normally; later pushes do not repair such a repository.
   `--no-follow-tags` stops a configured `push.followTags` from adding labels to this push.
   The create-only lease's empty expected value can never authorize updating an existing
   default. If a concurrent writer creates that ref at the exact validated `default_sha`, Git
   reports it up to date and bootstrap continues, because the required merge target is
   already identical. A different-SHA concurrent default fails the lease (`(stale info)`),
   answered "'<remote>' changed while Haute was publishing to it, so nothing was published.
   Push again." Every failure of this push goes through `_push_failed`, never through
   `_push_rejection`, and nothing from this call is published.
2. The working/ledger pair, with exactly the established-remote pair command below. Labels
   reachable from the pair travel with it, including labels on default commits the working
   line contains; a label reachable only from default commits outside the pair's history is
   not published.

When the default lands and the pair push fails, the remote holds only the validated default,
which is an established remote, and `GitBootstrapIncompleteError` (a `GitDomainError`) is
raised. Its hand-written message names the published default and never carries git stderr;
it describes a refusal only when the remote explicitly rejected the pair (`[remote rejected]`
in stderr), and an unconfirmed publication otherwise — a timeout, a launch failure, or any
other non-zero exit, since git also exits non-zero when the connection drops after the remote
applied the refs. A `non-fast-forward`, `fetch first` or `[rejected]` pair failure
is the structured rejection described below even during bootstrap, because a teammate's
same-named branch can only have landed after the default existed. The next Push takes the
established-remote path and completes the publication.
For a non-empty remote, the resolved expected default ref must be advertised; it is fetched
authoritatively with `--no-tags` and checked for a merge base with the local working history
and ledger when present. The existing remote default is validation-only and is omitted from the push
refspecs, so Haute never implicitly advances it. A non-empty remote without the expected
default, an unrelated history, or an inspection/fetch failure raises a domain or sanitized
git error before either pair ref is published. Haute does not configure the remote host's
repository-level default-branch setting.

`start_from_default(name, remote, project_root, *, prepared=None)` (`_git_transactions.py`)
starts the working branch *name* where *remote*'s default branch is now and opens it. It
applies the new-branch name checks `create_working_branch` applies
(`_assert_new_branch_name`, `_validate_ref_name`, `_assert_eligible_working`, neither the
name nor its ledger existing) and refuses a git operation in progress, before the remote is
read. The read is `prepare_from_default(remote)`, the route's prepare half run before the
repository lock (called here when *prepared* is not given, so never under that lock): an
unknown remote refuses; `remote_default` resolves the default with `_resolve_push_default`,
the rule Push uses, from the remote's advertisement (no object ref is a domain error); then,
under one hold of the fetch lock, `_fetch_refs(remote)` (a failure is `refresh_failed`)
fetches its branches and version labels and the default's tracking ref is read, answering a
`DefaultStart(remote, default, tip)`. It then calls `create_working_branch(name, ...,
switch=True, start=<that DefaultStart>)`, a serialized mutation. That commit must share
history with `HEAD` ("The remote default and local working history are unrelated."
otherwise). `_assert_way_clear(..., leaving=True)` then names files changed outside Haute,
and one `Operation("create-branch")` writes `refs/heads/<name>` and its ledger at the commit
with `labels_to_adopt(remote, tip)`, checks the ledger out and records the working branch (with
no working branch recorded yet, through `set_working_branch(..., create=True, start, labels)`,
the labels in the same operation); an interruption is put back or finished like any other
recorded operation. The commit is pinned:
a fetch in between changes nothing. The local default branch and the pair left are never
written. It answers a `GitCreateWorkingBranchResponse` with `switched=true`, `moved=false` and
the commit as `last_save_sha`.

After preflight, `_tag_collisions` still checks `version/*` labels (best-effort — git's tag
rejection remains the backstop). Then, after the bootstrap's default push when there is one,
the pinned-SHA pair refspecs `<working_sha>:refs/heads/<working>
[<ledger_sha>:refs/heads/<ledger>]` are submitted with `git push --atomic --follow-tags`; the
pair push never names the default and never carries a lease. No path supplies `--force`, a
force refspec, or a lease that expects an existing object. Every push subprocess runs through
`_run_push`, with the prompt-proof remote environment and `remote_timeout()` as its hard
ceiling; `TimeoutExpired` and process-launch `OSError` become `GitRemoteUnavailableError`,
"Could not push to '<remote>'. Check your connection or credentials and try again.", or for
the timeout "Could not push to '<remote>': git took longer than 5 minutes, so Haute stopped
it. Check your connection and try again." (for a
bootstrap's pair push, `GitBootstrapIncompleteError`), after which the repository mutation
lock is released. A push's other non-zero exit, outside the structured rejection below, goes
through `_push_failed`: `[remote rejected]` (a hook or branch rule) answers "'<remote>'
refused the push, so nothing was published and your work is unchanged. Its reason, for
example a branch rule or missing write access, is recorded under incident <id>.", the
lease's `(stale info)` the message above, a sign-in the push address needs
`GitSignInRequiredError` (`remote_failure(..., push=True)`), a 403 a `GitDomainError`
"<host> refused permission to push to '<remote>' (HTTP 403), so nothing was published and
your work is unchanged. Git's own message is recorded under incident <id>."
(`push_forbidden`), and anything else the could-not-push message
followed by "Git's own message is recorded under incident <id>." (`record_incident`, event
`git_push_unrecognised`, with the stderr; a refusal's event is `git_push_rejected` and a
403's `git_push_forbidden`). On a
host that takes an atomic push the working/ledger pair is atomic, so one pair ref never
lands without the other.

A host that takes none makes git end the atomic push itself, before it sends a ref, with
`the receiving end does not support --atomic push` (`_NOT_ATOMIC`; git's messages are in
English under `_GIT_LOCALE_ENV`). `_push_pair_in_order` then publishes the same pinned
commits through `_run_push`, each push naming exactly the refs it sends
(`--no-follow-tags`, since without atomicity a tag that followed a branch could land, or be
refused, apart from it): the ledger's branch when there is one, the working branch only
after it succeeded, and last, in one push of their own, the version labels on the working
branch's history that the remote does not hold at their commit (`_labels_to_send`: the
annotated `refs/tags/version/*` tags merged into its commit, less those
`_ls_remote_version_tags` finds on the remote at the same commit, whatever their tag
object; `--follow-tags` skips a tag the remote has, and a push naming one would ask to
replace it, which git refuses on every Push after). It stops at the first push that
fails and answers that push's result; each branch is added to the caller's `landed` list,
and its tip recorded (`record_pushed_shas`), as it lands, so what is published is known
even when a later push raises. A ledger push that fails is handled as a failed atomic
push is, since nothing landed. A labels push that fails leaves the pair published and
recorded, and says so (`_labels_failed`): a refusal, "Your branch and save history are on
'<remote>', but '<remote>' did not take its version labels. Its reason, for example a
label of that name already there, is recorded under incident <id>."; anything else, a
timeout or launch failure included, "Your branch and save history are on '<remote>', but
its version labels could not be pushed. Check your connection or credentials and push
again to finish.", with the incident sentence when git ended it; a timeout's says that git
ran out of time, as below. The next Push sends them.
A working push that fails after the ledger landed is
`_push_rejection` for a non-fast-forward, as ever; for `[remote rejected]`, "'<remote>' took
your save history but refused the branch '<working>', so the branch is not published yet
and your work is unchanged. Its reason, for example a branch rule or missing write access,
is recorded under incident <id>."; and for anything else, a timeout or launch failure
included, "Your save history is on '<remote>', but the branch '<working>' could not be
pushed. Check your connection or credentials and push again to finish.", with the incident
sentence when git ended it, and for a timeout (`_timed_out`, read from the failure's cause)
"... could not be pushed: git took longer than 5 minutes, so Haute stopped it. Check your
connection and push again to finish." During a bootstrap those two take the default's opening, "'<default>'
is now on '<remote>' as your merge target and your save history is published, but ...",
as a `GitBootstrapIncompleteError`, whose "Haute could not confirm that ... published" reads
"git took longer than 5 minutes, so Haute stopped it and could not confirm that ..." for a
timeout, of the branch alone and of the pair. A bootstrap default-push rejection, including a
different-SHA default winning the create-only race, follows a safe non-409 push-failure path
and is never misreported as working/ledger divergence. A
working/ledger non-fast-forward failure (`non-fast-forward` / `fetch first` / `[rejected]`
in stderr) is turned into `_push_rejection`, which force-fetches (a rejection is
authoritative) in the namespace form, so a pair leg the remote
lacks reads as a missing tracking ref instead of failing the fetch, recomputes both legs,
and checks `_is_rewrite` per leg using the last-pushed-SHA record. The same validated working/ledger SHA snapshots used
as push sources are recorded on success via `_git_state.record_pushed_shas`, so a concurrent
local branch move can neither publish an unvalidated tip nor record a tip that was not
submitted. The one-time default is deliberately omitted because
`pushed.json` is rewrite evidence only for pair refs Haute may publish again, while an
established default is validation-only and never Haute-owned.

`GitPushResponse.default_branch` is the selected-remote-aware default used by the preflight.
`GitPushResponse.working_sha` is the working branch's commit as this Push published it, read
under the repository lock before anything is sent: what a step after the push acts on, the
clone's branch being free to move once the lock is released.
`bootstrapped_default` is a required boolean response member whose model default is `false`;
it is `true` only when the call found a zero-ref remote, its default push created the default
(or found it already at `default_sha`), and its pair push succeeded. `pushed_refs` lists the
names from explicit branch refspecs, excluding annotated tags that `--follow-tags` may add; it
is not a claim that every named ref advanced. Bootstrap returns `[default, working]` plus the
ledger when that local ref exists, while an established remote returns `[working]` plus that
optional ledger. `ledger_branch` continues to name the managed ledger even when it has not
spawned and is therefore absent from `pushed_refs`. Repeating a successful push is idempotent
and reports `bootstrapped_default=false` once the remote advertises refs; so does the Push
that completes an interrupted bootstrap, since it finds an established remote.

**Empty remote (`remote_is_empty`).** `True` exactly when the strict advertisement read
(`_inspect_remote`) finds no object ref, the state in which the next Push bootstraps; an
inspection failure propagates. The editor's Push asks it before calling `push_working_pair`
to know a first publication is coming ([cli](../cli/low-level.md)); `push_working_pair`
inspects the remote again itself and owns the decision to bootstrap.

**Push destination (`remote_push_urls`).** Where a push to a remote lands: `git remote
get-url --push --all`, its `pushurl` entries when it has any, else its URL, with
`insteadOf` and `pushInsteadOf` applied; empty for an absent remote. `remote_url` is the
fetch URL. The editor's Push sets the deploy's secrets only when both name one repository.

**Adoptable remote (`remote_holds_other_history`).** Hosted binding asks whether a remote
holds history other than what this clone itself bootstraps there. The answer is `False` for
a zero-object-ref remote, and for exactly the state an interrupted bootstrap leaves: the only
object ref other than `HEAD` is `refs/heads/<default>`, where `<default>` is what the
empty-remote resolution rules above choose for this clone (using the advertised `HEAD`
target), that ref is at exactly the local default's tip, and an advertised `HEAD` object, if
any, agrees. Every other state — another branch, a tag, another tip (a descendant included),
an advertisement holding only an object-valued `HEAD` (hidden refs), or no working branch
recorded — answers `True`. It reads the same strict advertisement parse
as Push inspection (`_read_advertisement`, which `_inspect_remote` wraps), and an inspection
failure propagates: an unreachable remote never reads as adoptable.

**Fast-forward (`fast_forward_pair`).** Requires HEAD to currently be on the ledger (refuses
detached states). Once the legs are known, a catch-up whose ledger moves refuses files off
version history (`_assert_way_clear`); one of the working ref or of labels alone writes no
file and checks none. Fetches and prunes the remote's branches and
version labels (`_fetch_refs`), then aborts if that required refresh times out, cannot launch or exits non-zero
(`GitRemoteUnavailableError`, the refresh message) or shows that either managed remote leg is
missing (`GitDomainError`); transport failure and a deleted working/ledger branch have
distinct user-facing refusals. No cache
wipe, merge, or ref update may run on stale or incomplete tracking refs. It then requires
EVERY leg to be `"behind"` or already synced — any `"ahead"`/`"diverged"` leg refuses
outright (the user must reconcile via `branch_away` instead; this function never merges).
With both legs synced and no label to adopt it answers "Already up to date with
'<remote>'."; labels alone (one published for a milestone the clone holds) are a catch-up
of their one step, which writes no file and keeps the caches.
The `catch-up` operation's steps: the ledger (checked out) advances to its remote tip via
`git merge --ff-only <sha>` through the fence, then the working ref (not checked out) via a
CAS transaction, each only when that leg is behind, then one transaction creating the
version labels the remote has on the working branch's caught-up history that the clone has
no label of that name for (`labels_to_adopt`, read from `LABELS_NAMESPACE` with
`for-each-ref --merged`), so a colleague's labels appear as they did; its commit point is its
last step, and it wipes the caches only when a leg moved. Any
failure puts both refs and the files back from the record, so a file the remote deleted that
another program holds leaves the ledger, the working branch and every file as they were,
and the next catch-up, once the file is closed, removes it. A put-back that cannot finish
keeps the record, never a clean refusal or success.

**Branch away (`branch_away`).** The reconciliation path when a remote fork is detected.
It first fetches and prunes the remote's branches and version labels, aborting with
`GitRemoteUnavailableError` (the refresh message) on any transport/process failure before
choosing an aside name or mutating refs. This
authoritative snapshot lets an absent optional ledger remain a successful fetch while
removing a deleted tracking ref; an absent working branch is then a distinct domain
refusal. The `spin-off` operation detaches HEAD at the ledger's tip (no file changes), then
in one ref transaction creates a unique dated aside pair (`_free_pair_name`:
`<W>-local-<YYYYMMDD>`, then `-2`, `-3`… until it and its ledger are both free) at the
current pair's tips, moves `working`/`ledger` to the remote's tips and creates the version
labels the remote has on the adopted line that the clone lacks, then checks out the
ledger. It records the merge-base of the old and new working tips as the aside branch's fork
point (for the branch manager's back-link). If the remote has no ledger (`X2`), the local
ledger moves to the adopted working tip rather than adopting one. Any failure puts the pair,
the aside names and HEAD back from the record.

**The remote's default (`remote_default(remote, cwd)`).** The one resolution of a remote's
default branch: the strict advertisement read (`_read_advertisement`) and
`_resolve_push_default` over it, as Push's preflight makes them, with the recorded working pair
excluded when there is one. Push, starting from the latest default and bringing it in call it,
so the three can never name different branches. A remote with no object ref has no default to
start from or bring in ("'<remote>' is empty, so it has no default branch yet. Push first."), and
an inspection failure is `GitRemoteUnavailableError` with the refresh message. It is a network
read and is called before the repository lock is taken.

**The fetch lock and tracking snapshots (`_fetch_exec_lock`, `_tracking_snapshot`).** Every
`git fetch` Haute runs passes `--atomic` (`SAFE_FETCH`), so its tracking-ref updates and prunes
are one ref transaction and a fetch that fails moves none, and holds `_fetch_exec_lock` for its
whole run: `_fetch_refs`, `_fetch_expected_default` and `_push_rejection`'s fetch.
`_tracking_snapshot(remote, branches, cwd)` reads `refs/remotes/<remote>/<b>` for each branch in
one `for-each-ref` call while holding it, and answers `{branch: sha | None}`. Each action that
acts on a remote's tips has a prepare half, run before the repository lock, that fetches when the
action fetches and then takes its snapshot, both under one hold of the fetch lock, and an apply
half, run under the repository lock, that takes the snapshot's SHAs as arguments, checks its
local preconditions there, and creates or moves every ref from them by compare-and-swap. They are
opening a teammate's branch (snapshot only), Catch up and Spin off a copy (`fast_forward_pair`
and `branch_away`, each split so; the routes call the prepare half before `_rewriting_tree`),
starting from the latest default, and bringing in. No code path takes `_fetch_exec_lock` while
holding the repository lock, except Push, which holds the repository lock for its whole
publication as it always has and so may wait for a Refresh; a structural test fails a new
caller, and `_git_argv` refuses a `git fetch` run outside `fetch_lock()` (a thread-local the lock
sets), so a fetch path that goes round the lock fails as it runs. `_fetch_expected_default`
reads the commit it fetched under the same hold. The bundle fetch of hosted storage's parent
check (`fetch_bundle_refs`) holds the lock too, and its catch-up is split as Catch up is: the
route runs `_project_storage.prepare_pull_upstream` (the parent's bundle downloaded and fetched,
then the snapshot) before `_rewriting_tree`, and `pull_upstream(root, tips)` under it. A fetch paused between its ref updates holds the lock, and no snapshot sees half of it.

**Teammates' branches (`remote_branches(cwd)`).** One `for-each-ref` over `refs/remotes/`, under
`_fetch_exec_lock`, with each ref's name, tip, and tip's author name and committer date. A ref
belongs to the longest configured remote name it starts with (`_remote_names`; a remote may hold
`/`), and its rest is the branch. Left out: `HEAD`; a name `branch_category` reads as protected,
the remote's symbolic `HEAD` target among them; a name ending in `LEDGER_SUFFIX`; one under
`archive/`; and one the clone has as `refs/heads/<name>` or `refs/heads/<name>-save`. A branch's
`ledger_tip` is its remote ledger's tip when `refs/remotes/<remote>/<name>-save` exists, and
`recorded_by` and `recorded_at` are the ledger tip's author and time, else the branch tip's. It
runs no fetch. `working_branches` returns it as `remote_branches`.

**Refresh (`refresh_remotes(cwd)`).** For each configured remote in `_remote_names` order,
`_fetch_refs(remote)` in its namespace form (branches and version labels, pruned), holding
`_fetch_exec_lock` and not the repository lock, since it moves only `refs/remotes/*` and
`LABELS_NAMESPACE`. A fetch that fails is that remote's `GitUnreachableRemote` with
`refresh_failed`'s message, and the others go on. It then reads `remote_branches`.

**Opening a teammate's branch (`open_remote_branch(name, remote, snapshot, project_root,
cwd)`).** The route takes `_tracking_snapshot(remote, [name, name-save])` first, refusing a
missing branch ("'<name>' is no longer on '<remote>'. Refresh the list."). Then, under the
repository lock: refuses an interrupted clone, a git operation in progress, and a name the
working-branch guardrails refuse; then refuses a local
`refs/heads/<name>` or `refs/heads/<name>-save` at a commit other than the snapshot's for it, or a
local ledger where the remote has none ("'<name>' is already a branch here. Choose it from your
branches."). A local ref at exactly the snapshot's commit, as a cloned bundle leaves the branch
that was checked out, is kept. It installs the project's hook (`_install_project_hook`), then
`_assert_way_clear("opening '<name>'", destination, leaving=True)` with *destination* the
snapshot's ledger tip, else its branch tip. The `open-remote-branch` operation: one ref
transaction creating each pair ref the clone lacks at the snapshot's commit, with the version
labels the remote has on that history that the clone lacks (`labels_to_adopt(remote, <ledger or
branch tip>)`); the checkout of the ledger when there is one, else of the branch; and the
recorded working branch. Its commit point is its last step. With no remote ledger the first save
spawns one at the branch's tip (`resolve_ledger`). After the run, `record_pushed_shas` records the
snapshot's tips for that remote, so `_is_rewrite` reads a later rewrite of the teammate's branch
as one. Hosted storage's restore of a cloned project calls it for the branch its binding names
and no longer writes the working branch itself; it was `adopt_cloned_lineage`, which is removed.

**Bring in: the check.** The route calls `prepare_bring_in(remote)` before taking the repository
lock: `remote_default(remote)`, then `_fetch_refs(remote)` in its namespace form; a failed fetch
is `GitRemoteUnavailableError` with the refresh message; then, under the same hold of the fetch
lock, `_tracking_snapshot(remote, [default, W, W-save])` for the recorded working branch *W*.
Then `check_bring_in(remote, default, snapshot, project_root, cwd)` under the repository lock,
which changes no ref but what the fetch moved, and no HEAD, index or file. In order, refusing:
1. `git version` below 2.40 (read once per process): "Bringing in <default> needs git 2.40 or
   later. Update git, then try again."
2. An interrupted clone, a git operation in progress (`_assert_no_git_op_in_progress`), no
   recorded working branch *W*, or HEAD on neither *W* nor its ledger (the save's refusal words).
3. Saves since the last milestone, read from the refs without opening the ledger: the ledger tip
   (or *W*'s tip with no ledger) not an ancestor of *W*'s tip: `GitPendingSavesError`, "Commit your
   saves as a milestone before bringing in <default>."
4. A snapshot taken for another working branch than the one now recorded is "'<W>' changed since
   you checked. Check again."; *X* is the snapshot's default commit. Each of *W*'s legs against
   its snapshot tip (`_leg_state` over those SHAs): one `behind` with none `ahead` or
   `diverged` refuses "'<remote>' has changes to '<W>' that this project does not have. Catch up
   first."; one `diverged`, or one behind and the other ahead, refuses with "... Spin off a copy
   first."; `untracked`, `synced` and `ahead` legs go on.
5. `merge-base <W tip> X`; none: "<default> on '<remote>' shares no history with '<W>'." *X* an
   ancestor of *W*'s tip answers `up_to_date` with no conflicts.

Otherwise `_plan_merge(W tip, X)` gives the conflicts. When the pipeline set was merged node by
node and the plan has no conflict at all, of the pipeline set or of other files, the merged
pipelines are rendered and loaded as the Bring in would; one that does not load is the answer's
`unloadable` (`GitMergeProblem {path, message}`, the loader's message naming the node or port),
which the whole choice answers. With any conflict still to choose the Check reports no
`unloadable`, since the load depends on the choices: the Bring in loads the completed tree. And
`incoming` is `rev-list --first-parent
<X> ^<W tip>`, newest first, at most 200 (the rest counted in `incoming_more`), with subject,
author name and author time. The answer names `working_branch` (*W*), `working_sha` (*W*'s tip)
and `default_sha` (*X*), which the Bring in sends back.

**The merge plan (`_plan_merge(ours, theirs)`).** *ours* is *W*'s tip, a milestone whose tree is
the ledger tip's (no saves are pending; `check_invariants`), *theirs* the default's commit.
Merging *W*'s tip, not the ledger's, keeps the previous bring-in's default commit in *ours*'
history, so `merge-base` is the commit brought in last.
1. `git merge-tree --write-tree --messages -z <ours> <theirs>`: exit 0 is a clean merge, 1 a merge
   with conflicts, anything else a `GitError`. Its output, NUL-separated: the merged tree's OID;
   for exit 1, each unmerged entry (`<mode> <oid> <stage>\t<path>`, stages 1 base, 2 ours, 3
   theirs), then an empty field, then the informational records, each `<n>`, *n* paths, the
   conflict type and the message. Records whose type does not begin `CONFLICT` (`Auto-merging`)
   are logged only. The merged tree holds conflicted text files with conflict markers; it is only
   ever a starting point for the result and is never written to disk.
2. The pipeline set: every pipeline `discover_pipelines` finds in the merge base's tree, *ours*'
   or *theirs*' (each materialised by `archive_commit` into a scratch folder), and the files the
   save owns for them: each pipeline's `.py` and `.haute.json`, and everything under its folder's
   `modules/` and `config/` (node config files, global constants, submodel modules and sidecars),
   once however many pipelines share them (`_pipeline_merge.pipeline_set_paths`).
3. The pipelines are merged node by node (`_pipeline_merge.merge_pipelines`) when a `CONFLICT`
   record names a path in the pipeline set, an unmerged entry is in it, or the merged tree's
   pipelines do not all load with `parse_pipeline_to_graph`. That load, and every load the plan
   makes, materialises the merged tree with each path of a file conflict (below) taken from
   *ours*, never the provisional blob with git's conflict markers, since a pipeline's load reads
   files outside the pipeline set too (a utility module its code imports). The pipeline set then
   leaves the file conflicts.
4. Each other `CONFLICT` record is one file conflict (`kind="file"`) over the paths it names, its
   *id* `file:` and those paths sorted and joined by NUL; records naming an overlapping path are
   one conflict. An unmerged entry no record names is its own file conflict. A record naming no
   path, or a path neither in the pipeline set nor in either side's tree nor the base's, refuses
   the bring-in with `GitError` (logged with git's record), never read as merged. Each path's
   side is its blob in that side's tree: `deleted` when absent, `added` when the base lacks it,
   else `changed`, with its text when the blob is text (no NUL in its first 8,000 bytes, git's
   own test) and at most 256 KiB, else `binary` or `too_large`.

The plan is a pure function of the two commits: the Bring in computes it again from the pinned
commits and gets the same conflicts with the same ids.

**Node by node (`_pipeline_merge.merge_pipelines(base, ours, theirs)`).** Each argument is a
scratch folder holding one version's pipeline set (`archive_commit` of the merge base, *ours* and
*theirs*). A version without a pipeline reads it as absent. A version whose pipelines do not load
is a `GitMergeUnloadableError` naming that version and its message, since only loading versions
can be merged by node; *ours* and *theirs* are milestones, which loaded when they were made, so
this is the merge base or a version changed outside Haute. Each version is parsed with
`parse_pipeline_to_graph`, submodel definitions included. The merge is keyed:
- A **node** by its module file (the pipeline's `.py`, or the submodel's module) and id, and
  compared as `{type, code, settings, incoming}`, *incoming* the keys of the connections into
  it at that version in that version's order, the order its code binds them (an External File
  hook's first input is its `df`), so a reorder is a change: *code* the node's code as the load holds it
  (`config["code"]` for a code node, the steps' saved form for a stepped one, the raising
  placeholder's list for unfinished steps), *settings* the rest of its config as
  `_edited_parts.settings_text` writes it. A submodel occurrence in a pipeline is a node of that
  pipeline, its settings including `definition_id`, `alias` and `instance_of`.
- A **submodel definition** by its identity, `(pipeline folder, definition_id)`, from one
  registry per version built over every pipeline before any pipeline is merged, so a module
  several pipelines or nodes use is merged once and its presence decided once. Its content is
  compared without its `file`; its module file, project-relative (`module_path`: its `file`,
  which is its pipeline folder's, joined to that folder), merges as one more part, so a rename on
  one side takes the new file with the other side's changes, the old file removed from the
  scratch copy, and two different renames are a `kind="submodel"` conflict whose sides carry the
  two files in `text`. Its nodes and connections merge as a pipeline's, its module
  parts too (below, `module:<module file>`), and its interface is `{input_ports, output_ports}`
  as canonical JSON, one part. A definition present in one side only is added or deleted by the
  node rules; deleted on one side and changed (any node, connection or interface) on the other is
  a `kind="submodel"` conflict, its sides `kept` and `deleted`. Each merged pipeline carries the
  merged definitions its nodes use: a `submodel` node's `definition_id` with the pipeline's
  folder is the identity, so every node using a definition shares one merged definition, and two
  pipelines in different folders keep their own modules under one id; a module the merge deletes is
  removed from the scratch copy.
- A **pipeline** present in one side only is added, or deleted when unchanged on the other; one
  deleted on one side and changed on the other is a `kind="pipeline"` conflict, `pipeline:<path>`,
  its sides `kept` and `deleted`, keeping the changed pipeline whole or deleting it.
- **Inputs a node takes.** A kept node one of whose incoming connections comes from a node
  the merge drops is
  `GitMergeUnloadableError(<module file>, "'<node>' takes '<input>' as an input, which this merge
  drops. Choose the other version of '<node>' or of '<input>'.")`, before anything is written.
- A **connection** by source, target and handles, and belongs to its target node: the merged
  connections are each kept node's *incoming* at the version it was taken from, in that order.
- **Positions** (`.haute.json` `positions`): per node, the side that moved it from the base,
  *ours* when both did. `unfinished_steps` travels with its node. The sidecar's other keys
  (`sources`, `active_source`, `managed_parent`) are compared per key, a key both sides changed
  differently making part of that module file's module conflict.
- **Module parts** per module file, the parsed graph's own values: `pipeline_name` (the
  constructor's name), `pipeline_description` (the docstring), `preamble` (the analyst's imports
  and module code), `preserved_blocks`, `global_constants`, `sources` and `active_source`, each
  compared as one value across the three versions; the generated parts (`import polars as pl`,
  the submodel import, connect calls, registrations) are not graph values and are never compared,
  since the save renders them from the merged graph. Parts both sides changed differently make
  one `kind="module"` conflict per module file, its sides the clashing parts as text.

With every conflict chosen (`take` per conflict id), the merged graphs are each conflict's chosen
side and the merged rest. They are written by the save itself
(`routes._save_pipeline.SavePipelineService.save_graph_transactionally`, with no *before*
graph, so every node part is read from its saved form: the code-authority path,
[codegen](../codegen/low-level.md) "Which parts a request reads"), each node's code and settings
file its version's bytes, the sidecar, config files and submodel modules as a save writes them,
each pipeline into a scratch copy of the project of its own (`archive_commit` of the merged
tree with every pipeline file as *ours* has it, which the save then writes over; an empty
repository with no working branch, so a save there captures nothing; the copy holds the
tree's own bytes, `archive_commit(raw=True)`, `git -c core.autocrlf=false archive`, the setting the command's own so configuration the environment supplies still applies), so a module
several pipelines share, written by each, is never one save's clobber of another's. What each
save outputs is combined: every file it wrote, as `SavePipelineService.outputs` names them,
with its bytes whether or not the copy held them already (a pipeline's choice that keeps ours'
bytes is still its output), every file it removed, and any other file its copy changed. A write wins
over a removal (another pipeline still has the file), two writes of one file must be the same
bytes, except a shared module's sidecar whose writes differ only in `managed_parent`, where the
first pipeline in path order stays its parent; any other difference refuses
(`GitMergeUnloadableError` naming the file, telling the analyst to choose the same version for
the nodes that use it), before any ref moves. A pipeline the
merge deletes has its `.py` and sidecar removed. The module files the merge leaves behind
(`PipelineSetMerge.dropped_modules`: every definition's files at any version less the files
the merged definitions live in, so a rename onto another definition's old path keeps it) are
removed. The pipeline files are read back from the scratch folder into the merged tree, and the
result, materialised again, must load, every pipeline with `parse_pipeline_to_graph` (each scratch
folder is made an empty git repository, `git init`, since the parser finds a submodel's project
by its repository); a failure,
or a save that refuses, is `GitMergeUnloadableError(<pipeline path>, <the message>)`. The whole
choice (`whole_pipelines`) skips the merge and takes one side's pipeline set as it is, deleting
the files of the set the other side has and it lacks.

Conflict ids are stable strings: `file:<paths>` (a file conflict's paths, sorted, joined by
NUL), `module:<module file>`, `node:<module file>:<node id>`, `interface:<module file>`,
`submodel:<module file>` and `pipeline:<path>`, *module file* a pipeline's `.py` or a submodel's module, so a node of a
submodel several pipelines share has one id.

**Bring in (`bring_in(request, project_root, cwd)`).** The route enters `_rewriting_tree` with a
`before_settle` check, run under the repository lock before *settle* records or puts back any
file: the recorded working branch must be the request's `working_branch` and its tip the
request's `working_sha` ("'<W>' changed since you checked. Check again."). Then, under the same
lock, `bring_in` repeats checks 1 to 5 against a snapshot the route took before the lock,
without fetching, with *X* the request's `default_sha`, which must resolve to a commit; then:
1. No git identity: "Bringing in <default> needs a git identity. Set your name and email first."
2. `_plan_merge(W tip, X)`. Every conflict must have exactly one choice, by its id or, for a
   conflict of the pipeline set, through `whole_pipelines`: one without is "Choose a version for
   <n> conflicts first."; an id the plan does not have, an id chosen twice, a choice for a
   pipeline-set conflict beside `whole_pipelines`, or `whole_pipelines` when the pipeline set was
   not merged node by node, is a `GitDomainError` naming it. `whole_pipelines` is accepted
   whenever it was, with or without pipeline-set conflicts.
3. The merged tree: a scratch index (`GIT_INDEX_FILE` in the git dir, removed in a `finally`)
   holding `read-tree` of the plan's tree; each file conflict's paths set from the chosen side's
   tree (`update-index --index-info` with that side's mode and OID, a path the side lacks a
   removal); the pipeline set's rendered files written with `hash-object -w` and its files no
   longer rendered removed; then `write-tree`: *T*. *T* materialised into a scratch folder must
   load, every pipeline with `parse_pipeline_to_graph`, the file conflicts' chosen files among
   what they read; a failure is `GitMergeUnloadableError` naming the pipeline and the loader's
   message, nothing recorded. Before `write-tree` the index must hold no
   stage-1/2/3 entry, and each path of every conflict must hold exactly what its choice gives:
   the chosen side's mode and OID, or no entry where that side lacks the path, or the rendered
   blob. A choice whose side git's provisional tree already holds is set all the same, and the
   check is of the result against the choice, never of a change from the plan's tree.
4. The save *S*: `commit-tree T -p <ledger tip>`, the ledger tip being *W*'s tip when *W* has no
   ledger yet; the milestone *M*: `commit-tree T -p <W tip> -p S -p X`, both with the message
   "Brought in the latest <default> from <remote>" and a `Brought-in: <X>` trailer, through
   `_commit_tree`, which signs when git is set to.
5. `_assert_way_clear("bringing in <default>", S, leaving=False)`: anything the route's *settle*
   took care of is gone; anything still there refuses.
6. The `bring-in` operation: one ref transaction moving (or, with none, creating) the ledger at *S*
   and moving *W* to *M*, each expecting its tip, its commit point; with HEAD on *W*,
   `head(refs/heads/<W>-save)`, which moves HEAD to the ledger and writes no file; then
   `write_files()`, which writes the record's files from HEAD's commit, *S*, whose tree is *T*.
   A checkout is never used: *M* and *S* have one tree, so a checkout from one to the other would
   carry the old files forward as changes. Then one transaction creating the labels
   `labels_to_adopt(remote, M)` gives. A failure writing the files, or a stop after the commit
   point, leaves the record, and Retry writes them.
7. `_wipe_volatile_artefacts()`, then the route calls `_project_storage.enqueue_push()` as a
   restore's does.

**A milestone with three parents.** Only a bring-in makes one. Its first parent is the previous
milestone and its second the ledger save, so `milestone_saves` (`M^1..M^2`), `check_invariants`
(`merge-base(M, S)` is *S*, whose tree is *M*'s) and the ledger's first-parent chain read it as
any milestone. Readers that count parents read the second, never "the last": `milestone_saves`,
`_fork_source_and_credit` (a three-parent commit is never a crystallised fork's anchoring
milestone, which has two) and the milestone list's parent column. The default's commits brought
in are ancestors of the working tip off its first-parent spine; the panel lists none of them, and
`commit_context` classifies one as folded into the bring-in milestone. A branch's ahead/behind
against its remote copy (`_leg_state`) counts each side's first-parent commits the other side's
tip does not reach, so the default's commits are not counted as the analyst's.

**Archive/delete active pair.** HEAD detaches at the working branch's tip, its last
milestone, through the tree fence. A confirmed delete forces it over a dirty tree; an archive
or an unconfirmed delete refuses files off version history first (`_leave_if_active` through
`_assert_way_clear`, "Before archiving '<X>'…" or "deleting"), and the tree is left as it
was. The
ledger's later saves stay with the archived ledger or the trash pins. HEAD never moves to
another branch, so the analyst is not left on a default branch's unrelated files. Archive
moves the pair with one `update-ref --stdin` transaction: it creates `archive/<X>` (or,
when that or its ledger is taken, `_free_pair_name`'s dated `archive/<X>-<YYYYMMDD>`, then
`-2`, `-3`…) and its
ledger at their tips and deletes `<X>` and its ledger with their tips as expected values.
The `archive` operation's steps are that detach when the pair is active, the recorded working
branch cleared when it is this pair, and the transaction. Un-archive (`restore_working_pair`)
is the same transaction the other way, the `unarchive` operation's one step.

**Delete / trash (`delete_working_pair` / `undelete_working_pair`).** Delete takes *seen*,
the branch as its confirmation showed it (`GitBranchSeen`: the branch's and its ledger's
tips as the listing gave them, whether it was the recorded working branch, and whether HEAD
was on it or its ledger, `is_checked_out`, the two things `_leave_if_active` reads to leave
it), and refuses, under the repository lock and before anything else it checks, a branch that
is no longer so (`_change_since_seen`): "'<branch>' changed since you chose to delete it: <the
project is on it now | the project is no longer on it | the project is checked out on it now |
the project is no longer checked out on it | its milestones changed | its saves changed>. Look
again, then retry." A checkout made in a terminal since the confirmation is a change, so a
confirmed delete never forces HEAD off a branch it did not show as checked out, discarding
the changes on disk. The listing's `has_uncommitted_changes` is the tree's for the current
branch and for one checked out. *seen* is required, so no caller deletes a branch it has not described.
Delete refuses on
unmerged ledger saves, and on the active pair's tracked changes, unless `confirm=True`. It
takes a fresh entry id, then the `delete` operation:
1. detaches HEAD at the working tip when the pair is active, forced when confirmed, and
   clears the recorded working branch when it is this pair;
2. in one `update-ref --stdin` transaction pins both tips under the entry, plain refs
   outside `refs/heads` that shield the objects from gc, and removes the working and ledger
   refs with their tips as expected values;
3. writes the tombstone;
4. when the trash is then over its cap, removes the oldest tombstones and, in one
   transaction, their pins.

Its commit point is the transaction of step 2, or the detach when a confirmed delete's
checkout discards tracked changes: those cannot be put back, so a failure after it finishes
the delete on Retry. A failure before the commit point puts the branch, HEAD and the
recorded working branch back.

`undelete_working_pair(id, as_name=None)` rebuilds the pair under *as_name* or the entry's
branch. It refuses an unknown id, a name already taken by either ref ("Restore it under
another name."), and a recorded commit that no longer resolves. The `undelete` operation
creates both refs and deletes the entry's pins in one transaction, its commit point, then
removes the tombstone; a failed transaction leaves the tombstone, so the entry stays
restorable. The restored pair
is NOT auto-adopted as the working branch. `working_branches()` lists the tombstones, newest
first, as `deleted`.

**Repair (`repair_working_pair(ledger, project_root, cwd)`).** Under the repository lock it
reads the pair again (`_broken_pair`) and refuses a ledger that is not part of a broken pair
("'<ledger>' is not part of a broken branch."). It changes refs only, the `repair`
operation's one step, so HEAD, the files and clone state stay as they are.
- A `half-archived` pair is finished as the archive would have moved it: one `update-ref
  --stdin` transaction creates `<archived>-save` at the ledger's tip and deletes the ledger
  with that tip as its expected value.
- An `orphan-ledger` gets its working branch back with `create refs/heads/<W> <milestone>`
  in one transaction. *Milestone* is the ledger's last milestone (`_ledger_last_milestone`),
  the commit its saves were recorded on. Walking the ledger's first-parent chain back from
  its tip, it is the first commit that is a merge (a milestone, or the anchoring milestone of
  a branch started at a save), has no parent (the root), or lies on the first-parent chain
  of a local branch that is not a save ledger (the default branch's commit a branch was
  started at). Those chains come from one `rev-list --first-parent --stdin` of the branches'
  tips; with no such branch there is none. Another ledger's chain is no evidence: after Spin
  off a copy the set-aside ledger shares the saves before the fork.
- What the working branch's lost milestones held stays in the ledger's saves, which read as
  pending until the next Commit folds them into one milestone. A save is never taken for a
  milestone: saves have one parent and lie on no other branch's first-parent chain. That
  includes restore saves, sweep saves and saves replayed by Create & Move.

**Historical extraction (`src/haute/_git_history.py::archive_commit` / `src/haute/routes/_helpers.py::commit_pipeline_graph`).** Bounded extraction is owned by `archive_commit`, while the parse step `commit_pipeline_graph` is owned by [server-api](../server-api/low-level.md). `ls-tree` first
enumerates the selected commit and filters to `haute.toml`, Python modules, Haute sidecars,
and files below `config/` or `prompts/`; `git archive` receives only those literal paths,
which take no stdin, so `_path_batches` splits them into batches whose command lines stay
within `_ARCHIVE_COMMAND_BUDGET` (24,000 characters, under Windows' 32,767) and every batch
is archived before any is extracted. Tar extraction is implemented with
Python-3.11-compatible regular-file/directory handling and validates the complete member list
of every batch before writing. It rejects traversal, unsupported
members, more than `_HISTORY_ARCHIVE_MAX_MEMBERS = 10_000` entries, and cumulative
regular-file size above `_HISTORY_ARCHIVE_MAX_BYTES = 64 * 1024 * 1024`, both counted over
all the batches. Malformed or
over-limit tar data raises `GitHistoryReadError`. Parsing reads only the requested
`source_file` (contained to the extracted tree); a file absent at that commit or one that fails to parse raises the same typed failure rather than returning
`PipelineGraph()`. Temporary
directory cleanup retries transient Windows sharing violations and logs an exhausted cleanup
without replacing a successfully parsed response with a cleanup error.

## Edge cases and invariants

- **Unborn HEAD vs. unborn non-default branch collision** — handled explicitly in
  `set_working_branch`'s seed path (see Control flow); any other unborn/protected
  combination raises rather than guessing.
- **Ledger absent (pre-spawn)** — `check_invariants` short-circuits to "healthy" (nothing
  to check yet); `_has_unmerged_saves` and `_ledger_or_branch_sha` both treat a missing
  ledger as "fall back to the branch tip" rather than erroring.
- **No canonical remote** — `_canonical_remote` returns `origin` if present, the sole
  remote if exactly one exists, else `None` for genuine ambiguity (several non-origin
  remotes) or full offline. `None` propagates as "can't tell" through `divergence_state`
  (the fork-gate then degrades OPEN, never blocking a local-only user). Remote listings
  remain explicitly last-known rather than claiming an in-sync result.
- **Concurrent worktrees sharing one process** — linked worktrees resolve through their
  `.git` indirection and `commondir` to the same common-dir mutation key because they share
  refs and object storage. Every call also acquires its stable local-path key first; that
  key does not change when a previously uninitialized project gains `.git`, closing the
  pre-init/post-init identity transition. Distinct repositories use distinct locks, and
  their reads/mutations may proceed concurrently. `_fetch_exec_lock` remains process-wide
  because Git object writes for a shared store must not race.
- **Concurrent git mutations are serialized per repository** — FastAPI may run synchronous
  handlers on different worker threads, but only one can cross a repository's mutation
  boundary. Successful saves cannot be orphaned by an interleaved checkout, and state-file
  read/merge/write transactions cannot lose sibling updates. A pipeline save or repair holds
  that boundary through its artifact writes, so a concurrent milestone never records a
  pipeline whose Python references a configuration file the save had not written yet.
- **A slow / credential-walled remote** — routine readiness, branch, history, graph, and
  remote-list reads never perform network I/O. Every deliberate remote read runs through
  `_remote_env` and `_run_process_group`: no stdin, no terminal, no prompt, and a transport
  of the analyst's own run as configured. Each fetch, inspection and publication subprocess
  has `remote_timeout()`: `_REMOTE_TIMEOUT_SECONDS`, 300 seconds, since each is an action the
  analyst started and is waiting on (Push, Catch up, Spin off a copy), on a computer where
  git may run slowly, and a credential helper may renew a credential it
  holds first; or in a hosted app (`databricks_app_environment()`)
  `_HOSTED_REMOTE_TIMEOUT_SECONDS`, 60, whose publishes run by themselves after a save with
  the next save waiting. The limit is each command's own: a Push to Azure Repos runs up to
  eight. At the deadline the whole process tree goes, and every message says that git ran out
  of time and nothing of credentials (`what_to_check(timed_out=True)`, `ran_out_of_time()`).
  The panel's access check has `_ACCESS_TIMEOUT_SECONDS`
  (20 seconds) and Sign in `_SIGN_IN_TIMEOUT_SECONDS` (300 seconds, an analyst completing
  multi-factor sign-in, in a window a helper that takes no parent may open behind the
  browser), each shared by the
  check's two commands. A remote that needs the analyst to sign in fails within a second
  under the prompt-free environment, so no deadline is spent waiting on a window. A
  credential helper other than Git Credential Manager that asks by itself is the exception:
  nothing but the deadline holds it. `_git_argv` refuses a remote command given no
  `_RemoteEnv` or no timeout, so none runs outside both.
  Explicit Push inspection/publication, expected-default fetch, Catch up, and Spin off a
  copy are strict: timeout, launch failure, non-zero exit, or unreadable output refuses the
  operation and must never be reclassified as a zero-ref remote or successful refresh.
- **Remote baseline states at Push** — successful zero-object-ref advertisement is the sole
  bootstrap case; non-empty + expected default + related history publishes only the pair;
  non-empty + missing expected default and non-empty + unrelated default both refuse before
  submitting any refspec. “Empty” describes the strict preflight snapshot: a different
  branch or tag may appear afterward and coexist safely. A concurrently-created default at
  a different SHA fails the empty-value lease; one at the exact submitted SHA may be an
  up-to-date no-op and safely coexist with successful pair publication. The initialising push
  carries the default alone; the pair push's atomicity prevents a failure from creating one
  pair ref without the other, and a bootstrap whose pair push fails leaves only the validated
  default, which the next Push treats as an established remote. A host without atomic pushes
  can also be left holding the ledger, never the working branch alone.
- **Rename detection in ledger-save history** — `_parse_ledger_saves` runs `git log -M
  --name-status` so a renamed config file shows as one rename entry, not a delete+add pair.
- **Unicode / space-containing paths in log output** — `core.quotepath=false` is passed
  explicitly so git doesn't octal-escape and quote non-ASCII filenames in the parsed
  history output.
- **Tabbed or externally-authored commit subjects** — milestone, graph, ledger-save, and
  commit-context metadata use NUL-delimited fixed fields with the subject last. Tabs are
  preserved verbatim and cannot shift timestamps or SHAs. Haute-authored milestone messages
  still reject non-whitespace C0 controls.
- **Full-SHA vs. ref-name cache eligibility** — every cache-fronted helper
  (`_merge_base`, `_is_ancestor`, `_tree_of`, `_first_parent_spine`, `_commit_parents`)
  branches on `_is_full_sha()` first; only a resolved 40-hex SHA takes the memoized path,
  a ref name always takes a live, uncached subprocess.
- **Filename containing glob characters at seed time** — `_seed_pathspecs()`-matched files
  are staged with a `:(literal)` prefix specifically so a filename that happens to look
  like a glob can't re-expand into a broader pathspec than the literal file at `add` time.
- **A version-label tag reused for a different release** — `_tag_collisions` compares the
  underlying COMMIT each tag (local vs. remote peeled) resolves to, not the tag object
  SHA, so an idempotent re-push of an already-published label is not a false collision.
- **A teammate's branch named like one the clone has.** The clone's own branch wins: the
  remote one is not listed, so it is never opened over it. The clone's branch is the remote
  one's when they share history, and Catch up or Push reconciles them; when they do not, the
  first Push is refused as a fork, as for any two lines of one name.
- **A bring-in that conflicts only in generated parts.** Two branches that each add a node, or
  each add a connection, conflict in git's view of the `.py` (the connect block, the node
  placed above its first consumer) but not node by node: the pipeline merges with no conflict,
  since connections and imports are rendered from the merged graph.
- **A pipeline added or deleted on one side.** A pipeline only one version lists is part of the
  pipeline set and merges with the rest: one added on one side comes in whole, one deleted on
  one side and unchanged on the other goes, and one deleted on one side and changed on the other
  is one pipeline conflict, kept whole or deleted.
- **A bring-in on a branch with no ledger yet.** The Check reads the working tip in its place and
  opens nothing; the Bring in's ref transaction creates the ledger at the save, whose parent is
  the working tip, and checks it out, so the milestone's first two parents are the previous
  milestone and that save, as for any milestone.
- **Conflict text in the answer.** A side's text is capped at 256 KiB and never holds git's
  conflict markers: it is the side's own blob, or the node's code and settings at that side.

## Error handling

`_run_git` is the single subprocess chokepoint for anything expected to succeed; all text
Git processes receive `LC_ALL=C`, `LANG=C`, and `LANGUAGE=C` in addition to UTF-8 decoding,
so recognition of the small documented set of Git failure phrases is locale-independent.
When `_run_git` supplies byte-mode stdin for an LF-delimited plumbing protocol, it
replacement-decodes stdout/stderr as UTF-8 so malformed diagnostic bytes still reach the
normal sanitized `GitError` path instead of escaping as `UnicodeDecodeError`.
On a non-zero exit it logs `git_command_failed` (full stderr) and raises `GitBlockedError`
when `_blocked_by` recognises the cause in git's message, else plain `GitError`
(sanitize-by-default); the tree fence does the same for a command that wrote no file out of
step. `_run_git_ok` (returns `(bool, str)`) and `_run_git_rc` (returns
`(int, str)`) do not raise merely for a non-zero git exit — used wherever that exit is an expected, meaningful
outcome (e.g. `merge-base --is-ancestor` exiting 1 for "not an ancestor" vs. >1 for a
genuinely unreadable object, which `_is_ancestor_cached` still raises on, to avoid
memoizing a bad answer) — but raise `GitBlockedError` for a recognised cause, which no exit
code stands for: `rev-parse --is-inside-work-tree` in an untrusted folder, or `config
user.name` beside a damaged line, would otherwise read as no repository or no identity.
Outside the Git component a caller that must go on catches it by name: training
provenance records no commit (`provenance_git_blocked` logged), and `capture_new_files`
prints the cause and that nothing was recorded. None of these three general wrappers catches a subprocess-launch
`OSError`; that propagates to the route's generic 500 handler. Deliberate remote helpers,
including the final push subprocess, explicitly catch timeout/OS failures and convert
required refresh failures to a Git error.

Push-time remote inspection is not a polling helper and never degrades. It logs unsafe raw
stderr server-side and answers a transport failure with `GitRemoteUnavailableError`'s
hand-written message, hand-authored detail for a known domain condition, and the sanitized
`GitError` path for an advertisement it cannot read. Authentication, network,
timeout, launch, or advertisement-parse failure occurs before refspec submission and leaves
HEAD, local branch/tag refs, the index, working tree, and `.haute` state unchanged; it must
not be converted into an empty-remote bootstrap. A later authoritative default fetch may
update the selected remote-tracking ref and object database before validation refuses, but
never mutates those user-owned local surfaces.

`haute._failure_answers` is the sole error-to-HTTP mapping point for git, as for every
other failure, dispatched by `isinstance` in most-specific-first order:
`GitGuardrailError` → 403 (`git_guardrail`), `GitDomainError` → 400 (verbatim message,
`git_refused`), plain `GitError` → 400 `git_failed`, "Git refused this. Its reason is recorded
under incident <id>.", git's own message logged under the incident only (`git_refusal_answer`).
A save whose capture git refuses warns in the same words. A hand-written git message whose cause
only git's stderr names (a push the remote rejected, a bootstrap the remote refused, history git
could not read) names the incident its stderr is logged under (`record_incident`).
`GitPushRejectedError` and `GitMilestoneForkError` are caught BEFORE the generic `GitError`
handler in the two routes that can raise them (`git_push`, `git_commit`) and mapped to 409
with their structured payload's `model_dump()` as `HTTPException.detail`; the wire envelope
is `{"detail": <GitPushRejection|GitMilestoneFork object>}`. Anything that isn't a
`GitError` at all (e.g. a bug in this layer itself) reaches the server's unexpected-exception
handler, which logs its traceback and returns a plain 500 with the sanitized detail.

## Testing

Tests live under `tests/` and are synchronous. Workflow tests drive real git repositories in
temporary directories via the shared helpers in `tests/_git_helpers.py` (`git_run`,
`init_repo`); narrow subprocess seams are mocked only to make malformed advertisements,
process failures, and precise ref-movement races deterministic.

- **`tests/test_git_sign_in.py`** — signing in, against a local HTTP server that asks for
  Basic credentials (`WWW-Authenticate`) and serves a bare repository through
  `git http-backend` once they are given. A credential helper and an askpass program are
  stand-in scripts that record each run. Under the prompt-free environment, a remote that
  asks for credentials fails within a second as `GitSignInRequiredError`, naming the host
  without userinfo, while no askpass program runs (an inherited `GIT_ASKPASS`, `core.askPass`
  or `SSH_ASKPASS`) and `GCM_INTERACTIVE` reaches the helper as `never`. The askpass Haute
  installed (`use_askpass`) still answers, so hosted storage's token works as before. A
  helper holding the credential answers every command. `remote_access` answers `ready`,
  `sign_in` and `unreachable` (a remote nobody listens on). `sign_in` runs the helper with
  its interaction allowed and answers `ready` once it supplies the credential, `sign_in`
  with the did-not-finish message when it cannot. The helper Sign in runs is given the
  window at the front as `GCM_MODAL_PARENTHWND`, the access check's helper is given none,
  with no window at the front the variable is left as inherited, and `_front_window()`
  names a window that exists on Windows and none elsewhere. Sign in also stops at its
  deadline when a helper waits
  on a sign-in nobody finishes (its process tree ended, the next sign-in free to run),
  refuses a second sign-in while one runs, and refuses in hosted mode. Push answers
  `sign_in_required` through its route; the strict inspection, a fetch, Refresh and Catch
  up's prepare say the sign-in; and an ssh key refusal stays the caller's own words. The
  server can let anyone read and ask only for a push, or answer a push 403. On a repository
  anyone may read the check answers `sign_in` from its dry run alone, a Push refused
  `sign_in_required` lands after Sign in, and a sign-in the push needs names
  `git push --dry-run <remote> HEAD`. A remote whose `pushurl` is the server and whose fetch
  address is a folder answers `sign_in` for the server's host. The dry run runs no pre-push
  hook (a control shows git's own dry run does), posts nothing to the push service and
  leaves no branch; a clone with no commit is checked by its read alone. A push answered 403
  is `ready` with the caution from the check and from Sign in, keeps the helper's
  credential, and is refused by Push with the permission words and an incident. A push
  address nobody answers, behind a read that does, is `unreachable` with the for-a-push
  words from the check and from Sign in, which asks the helper for nothing; a branch of the
  offered name already on the remote, which Git marks `[rejected]` and ends on status 1, is
  still `ready`; and with two push addresses, that rejection at the first and a refused
  connection at the second (status 128) is `unreachable` from both. Every runner
  refuses each of `_REMOTE_SUBCOMMANDS` outside a `_RemoteEnv` and a timeout, an environment
  that only sets the same variables included, and `haute impact`'s read of the release tags
  runs the askpass its environment holds while the editor's check runs none.
- **`tests/test_git_operations.py`** also holds the structural half: the source hands a
  remote subcommand to no runner but `_run_git_process`, and there with a `timeout` and an
  `env` built by `_remote_env`.
- **`tests/test_ci_secrets.py`** also holds the bootstrap's required default, through
  `POST /api/git/push` on a project `haute init` made: a local `master` refused before
  anything reaches the empty remote, which stays empty, and let through once renamed; the
  same project on `main` bootstrapping `main`; CI deleted from the folder and still recorded
  refused; CI in the folder and in no commit refused; a project with no CI file of Haute's
  in its commits or its folder bootstrapping `master`; and a GitLab project bootstrapping
  `master`. `ci_default_branch` answers `main` for a GitHub workflow or the Azure DevOps
  pipeline Haute wrote and nothing for GitLab's file, the setup action or a file of the
  team's own.
- **`tests/test_service_domain_boundaries.py`** — structural contracts keep the
  Git facade explicit, the domain-module import graph acyclic, subprocess
  execution in `_git_core.py`, and the shared repository lock on every
  serialized mutator.
- **`tests/test_git_ledger.py`**, **`tests/test_git_working_branches.py`**, **`tests/test_git_working_tree.py`**, **`tests/test_git_remotes.py`** and **`tests/test_git_core_commands.py`** — the primary unit suite for the Git facade and domain
  modules, organized into
  focused test classes covering: branch-category naming, a typed name beside a branch git
  cannot keep with it (beneath, above, in another case, through the ledger) and a device
  name refused by name, an un-archive, an archive and an undelete into such a name, ledger
  resolve/spawn, `commit_save` (including idempotent-no-op saves, a
  filename with glob characters committing only itself, a save during a merge refused with
  the reason and a status check git cannot answer raising), a typed branch name refused
  naming each rule and git deciding one the rules let through, the milestone sweep of the pipeline
  folder (a new file there recorded, a new file outside it, an ignored file, `__pycache__/`,
  `.haute_build/`, bytecode and the names the Files panels hide left out, and a file over the
  limit refusing the Commit by name), a milestone and a restore after `git rm`, `git mv` and
  a staged deletion outside the pipeline folder, and a file delete stopped before its commit
  recorded by the next Commit, the milestone's run of the project's hooks (the
  pre-commit hook seeing only the milestone's changes and its rewrite recorded before the
  milestone, a refusing hook refusing it with HEAD back on the ledger, a commit-msg hook
  rewriting the message), the project's tracked hook installed in a clone and an analyst's
  own hook or hooks path left alone,
  milestone merge and its
  invariant checks, git identity get/set, working-branch status across all nine readiness states,
  `set_working_branch` including a branch created from a detached pending save, folded
  save and milestone (an anchoring milestone for a save, none for a milestone), the
  capture of a save made with no working branch chosen (warned and left uncaptured) and
  in a project with no repository (nothing owed), the unborn-repo seed path and its
  gitignore-guard
  interaction (`TestSeedGitignoreGuards`, `TestSetWorkingBranchUnbornNonDefault`; an unborn
  `master` seeded on `main` with no `master` left; a venv,
  an env and a conda environment left out of the root commit whatever their names, a
  seed over the limit refused naming its folder, and a seed holding a file too large to
  version refused naming it while a large file outside the pathspecs is left out), the
  project's own files in a repository that already has history
  (`TestTheProjectsOwnFiles`: the first save records them with its own file in one commit,
  named "Added project files" or by the message it was given, the hook `haute init` staged
  executable, and leaves out `.env`, data, notes and the analyst's own script and test; the
  default branch is not written; every save holds the whole of them, a save of one of them
  included; a Commit no save preceded records them; one recorded on its own does not end
  the taking of the rest; one that appears later is taken with the next save; a CI file is
  taken only when Haute wrote it; one an ignore rule covers is left; the form folder's
  dot-names and staging files are left; one too large refuses the save with nothing
  recorded; a folder with no `haute.toml` has none; restoring an earlier save leaves them
  in place; a Restore and the files settled before a branch is left record no new one; a
  project below the repository's root records its own files alone) and, read from a real
  `haute init` of each kind of project so no list is kept beside it
  (`tests/test_cli_init.py::TestAFirstInitsFilesReachVersionHistory`): nothing init wrote
  left out of the root commit of a new repository, of the first save of one with history
  (by name, before any Commit sweeps the pipeline folder) or of its first Commit, a re-run
  of `haute init` before the first Commit leaving nothing out, and every save on the
  ledger holding every file init wrote, an early one restored after the first Commit
  removing none of them, version
  restore (`TestRestoreVersion`: a pending save, a milestone and a folded save restored as
  one save on the same branch with later saves kept, files changed, deleted and added since
  put back, untracked files, `.haute/` and `files/outputs/` untouched and caches wiped,
  unrecorded changes and new pipeline files recorded first, the already-current,
  other-branch, overwrite, identity and in-progress refusals, and a failure writing the
  files leaving the restore recorded and the caches in place), milestone
  history and commit-context breadcrumbs, rename-preserving ledger
  expansion, the branch manager (archive/delete/undelete/restore; a name deleted, made
  again and deleted again keeping both entries, undelete under another name, the cap
  dropping the oldest entry's pins, a legacy bare-name tombstone restored, the active pair
  detached at its last milestone, an unconfirmed delete of it keeping a dirty tree),
  a delete refused when the branch was switched onto, saved to or committed since its
  confirmation, or checked out in a terminal with a change on disk (the change kept), with
  the branch, HEAD and the recorded working branch unchanged, the
  listing giving the tips a delete names, request-path no-fetch
  guarantees,
  the tree fence (`TestTreeFence`: a switch whose checkout exits 0 with a file left stale
  put back and refused by name, a file held too tightly to read leaving the clone
  interrupted until Retry, a forced checkout over a changed file it could not replace, and
  on Windows a real held file), canonical-remote resolution,
  fork/create-working-branch (parallel, switch and move, from
  a milestone, a pending save and a folded save, the switch refusing tracked changes and
  rolling back a failed checkout), archive-
  commit read-only extraction, remotes/push/fast-forward/branch-away, the milestone fork
  gate, protected-branch env-var configuration, and subprocess text-encoding. Push coverage
  includes the full unborn-repo → first working branch → explicit Push journey; default-first
  publication to a zero-object-ref remote, whose initialising receive session carries the
  resolved default alone (even with `push.followTags` set and a label on the default) before
  the pair and its labels follow atomically; a pair failure after the default landed reported
  as `GitBootstrapIncompleteError` with only the default left on the remote — worded as a
  refusal for an explicit remote rejection and as unconfirmed for a timeout, launch failure or
  lost connection — and the next Push completing the publication; a teammate's same-named
  working branch landing between the two pushes surfacing as the structured rejection with
  the working leg measured although the remote has no ledger;
  `remote_holds_other_history` answering `False` only for an empty remote or this clone's own
  default at its exact tip (a `HEAD`-only advertisement counts as content), and propagating
  an inspection failure; `remote_is_empty` answering `True` only for a zero-object-ref
  remote and propagating an inspection failure; `remote_push_urls` giving a remote's URL, its
  `pushurl` entries once it has any, and nothing for an absent remote;
  required response metadata and explicit-branch-refspec reporting; absent-ledger behavior;
  idempotent re-push; selected-remote and custom-default resolution; preservation of an
  existing related default; both outcomes of an empty-snapshot/concurrent-default race;
  pinned source-SHA refspecs and exact pair-only `pushed.json` snapshots; and refusal without
  partial publication for a tags-only or non-empty
  missing-default remote, unrelated history, malformed advertisement, remote-only tag
  auto-follow during a refused preflight,
  inspection/auth/timeout failure, or any ref rejection; an unreachable remote answered with the
  refresh message, a push transport failure with the could-not-push message, a hook that
  declines the push and a lost create-only lease each answered in words.
- **`tests/test_git_core_commands.py`** also holds each cause `GitBlockedError` names (a
  lock file, `GIT_TEST_ASSUME_DIFFERENT_OWNER`, a damaged `.git/config`, a signing program
  that cannot run) said by a save's capture warning and Commit's refusal, never `git init`
  nor the identity prompt, readiness `blocked` for the two that refuse the repository, and
  a failure with no recognised cause staying git's own.
- **`tests/test_git_working_tree.py::TestFilesChangedOutsideHaute`** — with a tracked file
  edited by hand, a switch, opening a new branch, an archive, Catch up and Spin off a copy
  each refused naming it, with no ref, HEAD or file moved and no "Save or discard"; each
  completing once it is put back, with the file as history has it; each but Catch up
  completing once it is recorded, the save on the branch it was made on (set aside or
  archived with it); a recorded save before Catch up refused with Spin off a copy; a file git
  does not track where the destination has one named, removed by a put-back and then the
  switch completing; recording refused with no working branch or no identity; a staged
  rename named by both its names and recorded or put back whole; and a Put back answered
  after another tab recorded the file, switched and edited it again refused, the other
  branch's edit kept. In
  `tests/test_git_routes.py`, the 409's `error_code` and `files`, the switch asked again with
  `settle` recording the file, a settled path outside the project refused 400, files put back
  announced although the Catch up after them fails, and the hosted parent catch-up settling
  the files before it runs. In
  `tests/test_git_operations.py`, Create & Move carrying the analyst's edit with none of it
  in its record or touched by a put-back, and a switch refusing it before any record.
- **Open tabs and the branch** — in `tests/test_git_ledger.py`, a save with HEAD on another
  branch or detached refused naming where the project is, with the checkout, the ledger and
  the file as they were; in `tests/test_save_git_serialization.py`, a save from a tab after
  another tab switched, a terminal checkout and a terminal `git switch -c`, each refused
  `branch_changed` naming both, writing nothing and leaving the checkout alone, and one from
  a tab on the project's branch recorded, a repeat of a committed save after a switch
  answered from its receipt, and a save while git refuses the repository written with the
  cause as its warning; in `tests/test_workbench_routes.py` and
  `tests/test_project_files_routes.py`, the form's save and the capture of files left
  uncaptured refused the same way, nothing written; in `tests/test_git_routes.py`, a switch through a
  route told once to the open tabs, and a `git switch -c` in a terminal told by the branch
  watcher.
- **`tests/test_git_letter_case.py`** — a save after the pipeline folder is renamed to other
  letter case, an upload into a renamed data folder, a replace of a renamed data file and a
  request naming a folder in other capitals, each recorded under git's spelling with nothing
  left changed, a switch then succeeding, the net warning and keeping a file a capture recorded
  nothing for, and two names that differ only in case kept apart where the disk keeps them so.
  A save of the project's own files (`save_project_files`) after git's `.github` folder is
  renamed `.GitHub`, writing `.GitHub/workflows/ci.yml` and removing
  `.GitHub/workflows/release.yml`: the path rules pass (they hold git's spelling, the folder
  git keeps), the save changes `.github/workflows/ci.yml` and removes
  `.github/workflows/release.yml` with no path under `.GitHub/`, and no tracked change is
  left; killed in a child process
  (as `TestSavesThatWriteTheProjectsOwnFiles` kills one) after the ledger moved, Retry writes
  the file through git's spelling, and killed before it moved, Retry leaves the file and its
  index entry as they were, nothing staged under either spelling (`git diff --cached
  --name-only` empty; second branch review P04-4).
  CI's platform smoke runs it on Windows and macOS, where the rename is real; elsewhere a link
  under the new spelling stands for a folder that ignores case.
- **`tests/test_git_remote_transport.py`** — real remote commands over `ssh://` through a
  fake ssh script, on every platform (CI's platform smoke runs it on Windows and macOS): a
  transport configured as `GIT_SSH_COMMAND`, `core.sshCommand` or `GIT_SSH` inspects and
  publishes with nothing added to its arguments, conflicting OpenSSH options reach it as
  written, a hanging transport and its child are ended within the deadline with the refresh
  message for Push and Catch up, a child its transport left behind, still holding the
  output pipe, is ended too, and a transport asking for a password cannot wait for one.
- **`tests/test_git_improvements.py`** — focused roadmap regressions for the shared
  repository lock (including cached lookup, `git init` identity stability, and weak-registry
  eviction), concurrent real saves, lock-scoped atomic clone-state updates,
  seven-state readiness, locale-stable Git execution, NUL-delimited history fields,
  batched commit context, merge-replay refusal, network-free remote listing, targeted
  historical extraction, archive member/byte ceilings, typed archive/parse failures, and
  Windows cleanup retries; commit context over 1,000 milestones and the extraction of a
  commit with 40,000 characters of paths, every command line launched within Windows' limit,
  and the member ceiling counted across batches with nothing written.
- **`tests/test_save_git_serialization.py`** — real saves and repairs against a real
  repository, each paused between two artifact writes while a milestone or restore runs on
  another thread: the Git action cannot take the repository lock until the save is done,
  then records the complete artifact set, which loads as the saved graph; a write failure
  injected at the pause rolls back before the waiting milestone proceeds, which then records
  none of the save. It covers the full save, a node-scoped config change and a reset that
  rewrites a pipeline and its configuration.
- **`tests/test_git_operations.py`** — recorded operations, over one table of every
  operation that moves a ref (`OPERATIONS`: restore, catch-up, choosing a branch, opening the
  ledger, the seed, creating a branch from the chooser and in each of the fork's three ways,
  spin-off, archive, delete unconfirmed and confirmed over a dirty tree, undelete,
  un-archive, repair, a milestone with a label, the hooks' pass, adopting a clone, and the
  two saves that write the project's own files: `ci-lock`, `turn_on_ci_lock` on a project
  arranged as `tests/test_ci_lock_offer.py`'s is, and `take-in-lock`, `take_in_ci_lock`
  over a lock arranged as `tests/test_package_lock.py` arranges one, with an older `uv.lock`
  committed so the save rewrites one file and adds the other; each two steps, its commit
  point the second, the editor's Haute set to a released version, and `_Call` naming the
  function's module where it is not `haute._git`). A meta test requires a row for every
  operation a record can name (`_git_state.OPERATIONS`), so a new one is stopped, failed
  and killed at each step before it ships. For
  each, the process is stopped after each step in turn, the record written and before the
  first step included: the record names the operation and its files, every ref, HEAD, the
  recorded working branch and the tombstones are exactly where the record says that step
  leaves them, readiness reads `interrupted` naming the operation and the files, Commit,
  Restore and a save's capture refuse, and Retry finishes the operation from a stop whose
  refs match a step at or past its commit point and otherwise puts every slot and file back,
  and removes the record. Which way Retry goes, and how many transitions it makes, the tests
  read from the record's states as `recover` does, never from the stop's step number alone:
  a step that sets no slot, such as a save's file write, leaves the refs as the step before
  it did, so `ci-lock` and `take-in-lock` stopped after their ledger moved (after step 1 of
  2, commit point 2) are finished by Retry, while the same step failing in-process is put
  back.
  A second test fails each step in turn and catches it: before the commit point the call
  returns with every slot and file as before and no record; after it, the steps done kept,
  the record there, and Retry finishing. A recovery is itself stopped and failed at each of
  its transitions, for a stop just before and at the commit point, and the next Retry
  finishes or puts back. A third fails each step before the commit point
  after its own git command has run (the fence refusing a checkout or fast-forward that
  moved its ref), and requires every slot and file as they began and no record. A child process killed with `os._exit` at the
  restore's, the catch-up's, the spin-off's and the confirmed delete's most dangerous step,
  and at every step of `ci-lock` and `take-in-lock`, leaves the same record and state as the
  stop (the child is given the module of the function it runs and the editor's Haute
  version, and prepares a take-in's lock itself). Further: a file holding neither version refused by
  Retry by name and kept, refs moved after the stop refused as `GitTransactionError` with
  the record kept, a branch HEAD names moved after a stop refused although the operation
  never changed it, a record that cannot be read reading `interrupted` with no operation
  named and Retry refusing it, a hook that rewrites a file and refuses leaving HEAD on the
  ledger and no record, a fetch adding no label nor a branch a configured mapping names, Catch
  up and Spin off bringing a colleague's labels as a recorded step, and Catch up bringing a
  label alone when both branches already match, the analyst's own edit and an untracked file never in a record nor
  touched by a put-back, a catch-up over a file the remote deleted that another program
  holds refused with the ledger, the working branch and the files as they were and the
  next catch-up removing it (on Windows with a real open handle), and the runners refusing
  a ref-moving command outside an operation's step, a second commit in a save, and a
  subcommand they do not know, with the structural test that only `_git_operation` enters
  `_ref_moves_permitted`, only `commit_save` enters `_save_commit`, and `"git"` heads an
  argument list only in `_git_argv`.
- **`tests/test_git_operations.py::TestSavesThatWriteTheProjectsOwnFiles`** — each writer
  (`ci-lock` and `take-in-lock`, arranged as in the table) run in a child process and killed
  with `os._exit(9)`, nothing in that process left to catch it or put anything back, then
  everything after done by the parent from the repository and the record alone. Each kill
  is a named point:
  1. **Before the record**, once the first save and the save's commit are made (the child
     exits in `write_operation`): no record, readiness not `interrupted`, the save history at
     the first save, every file byte for byte as before the call and nothing staged; the call
     run again in the parent succeeds.
  2. **After the record, before the ledger moves** (the first step not run).
  3. **After the ledger moves, before any file is written.**
  4. **Between two files**: the child's `restore` of the save's files given the first of
     them alone, then the exit, so one file holds the save's version and the rest the tip's.
  5. **After the files, before the record is removed.**

  At 2 to 5 the record names the operation and every file the save changes, readiness
  reads `interrupted` with `interruption_message` ("Having CI make the package lock stopped
  part-way: …", "Bringing in the package lock CI made stopped part-way: …"), and Commit,
  Restore, a save's capture, a Push and Have CI make it each refuse with
  `GitInterruptedError`; the offer is not made. Retry (`retry_interrupted(root)`, with no
  *cwd*, as its route calls it) then puts 2 back, leaving the save history at the first save
  and every path's file and index entry as before the call, with the offer made again (`ci-lock`) or
  the next Push taking the lock in (`take-in-lock`); and finishes 3, 4 and 5, leaving the save
  history at the save, each path's file as git writes the save's blob and its index entry
  the save's, no tracked change, the setting on and no offer (`ci-lock`), or the lock a save
  that the next Push does not take again (`take-in-lock`). Point 4 is the defect's own
  state, files part written by a process that died, which Retry finishes from the record
  alone. Further, in-process: a failure writing the files (the files step raising `GitFilesInUseError` after
  writing the first file, as a file another program holds makes it) puts the ledger, every
  file and every index entry back with no record, Have CI make it answering 400 "The files
  could not be written, so none was changed: …" with the offer still made, and the Push
  going on without the lock, the next Push taking it in; a put-back that cannot finish (the
  recovery's own file write failing too) keeps the record, Have CI make it answering 400
  with the interruption line and "Choose Retry to finish it or put it back.", the Push
  refused with `GitInterruptedError`'s words before anything is published (the remote's
  refs unchanged), and Retry, once the fault is gone, putting it back; and a project in a folder of its repository
  (`products/motor/`) whose take-in is killed at 3, Retry from the project's root writing
  `products/motor/uv.lock`, not a `uv.lock` at the repository's root, and an existing
  operation (a restore) in the same project killed after its files step began, Retry
  writing and checking its files under `products/motor/`. Between preparing and running
  (an injected call after the save is built, as a terminal would act): a commit made to the
  ledger refuses with nothing written, that commit and its files kept and the ledger at it;
  an edit to one of the paths refuses naming it, the edit kept, the ledger unmoved and no
  other path written. Push with a record already there, from an interrupted take-in or any
  other operation, refuses with `GitInterruptedError` before anything is published or any
  secret is set, also when the remote has no lock to take in.
- **`tests/test_git_lifecycle_improvements.py`** — failure-injection coverage for
  adopting an existing pair, deleting the only active pair, partial fast-forward,
  archive state replacement, archive restore and undelete, each put back from its record,
  and a put-back that cannot finish keeping the record.
- **`tests/test_git_rollback.py`** — branch-away guard conditions, and that
  unreachable-remote push preflight and fast-forward failures correctly raise rather than
  swallow.
- **`tests/test_git_content_caches.py`** — the SHA-keyed cache layer specifically: milestone
  version-label batching, cache freshness across branch moves, subprocess call-count
  assertions (proving the caches actually eliminate the N+1 they claim to), tree-SHA
  caching, fork-credit computation, and the `_list_branches_with_tips` enumeration.
- **`tests/test_git_graph.py`** — `graph_topology` and its route: rich multi-branch
  topology, fork-attachment claiming order, the "merge parents mean saves" semantics,
  entry metadata, window truncation, and that the whole path is read-only (no HEAD/ref
  mutation observed across calls).
- **`tests/test_git_state.py`** — malformed-input fallback behaviour for every
  `_git_state.py` reader: corrupt JSON, wrong top-level type, missing file — each must
  degrade to the documented empty/default value rather than raising; deterministic thread
  coordination additionally pins lossless concurrent pushed-tip updates and atomic
  reader-visible replacement.
- **`tests/test_gitignore_guard.py`** — exact deny-list membership (including the positive
  assertion that `*.haute.json` remains tracked), file creation, idempotent byte preservation,
  append-only missing-entry repair, and non-UTF-8 input handling.
- **`tests/test_azure_devops_sign_in.py`** — signing in to Azure DevOps' pipelines, with the real
  library against a stand-in for Microsoft's sign-in and Azure DevOps (`tests/_microsoft.py`): an
  HTTPS server that answers as `login.microsoftonline.com` and `dev.azure.com` under a
  certificate only a throwaway authority of the test's signs, behind a proxy, as a company
  that inspects its traffic is, with the browser stood in where it is opened. The panel's Sign
  in asks for the organization's tenant and the Azure CLI's application, keeps the sign-in,
  and the next Push makes the pipeline and its policy with it and opens no page; in a project
  whose package lock CI makes, where Azure DevOps refuses the sign-in Git holds, that Push
  starts the Package lock run with it too, and the one before said to sign in; without the
  test's authority trusted it fails naming the certificate. An account Azure DevOps does not
  take, Microsoft's own refusal (its words said), a page nobody finishes and a remote outside
  Azure Repos keep nothing; a second press ends the first wait and is the one kept; a sign-in
  Microsoft no longer renews, or Azure DevOps no longer takes, is dropped and offered again;
  the token is in no answer and no log. When the offer is made, each condition that withholds
  it, and a hosted app, which is refused.
- **`tests/test_azure_lock_run.py`** — `run_lock` and `lock_run_after_push` against a stand-in of Azure DevOps' API, of `git credential fill` and of `az` (`tests/_azure_runs.py`), never the network: the newest finished lock run's latest attempt read, with the listing asked as written above; Git's sign-in sent as Basic to `dev.azure.com` and the artifact host alone, `az` never run; the Azure CLI's used where Azure DevOps refuses Git's for the runs, where the artifact host alone refuses it, and where Git holds none; neither, in three ways, said with the way by hand; each run that is not the branch's lock run (the dev deploy's, the box unticked, no parameters, another pipeline, repository or branch, a commit the branch lacks) unread; a box ticked by hand read; a finished run without a lock, a run under way passed over, no older run read past a finished one, the bound, no pipeline file (no one asked) and no pipeline; each rule of the zip in Azure DevOps' folder shape; a redirect that is not https, to another host, to a look-alike, to an organization's own address or nowhere, and a second redirect, unread with the sign-in sent nowhere else; the artifact host's refusal, Azure DevOps out of reach and an answer in another shape, each in words without the credential. For the start: a branch with no lock run has one started of the pushed commit, with the body as written above; a run of the same three files under way or not started awaited with none started; one not started whose commit holds another pipeline file followed by another, that one then awaited, nothing cancelled, and its lock read past the earlier one's should that start late; one under way awaited whatever the pipeline file became; one that found the lock current or kept one leaving nothing to say; one that failed or was cancelled before making a lock followed by another; a change to any of the three files, and a newest run of a commit the clone lacks, starting one; a run of a commit the branch no longer holds, kept in the clone with the same three files, sparing no run whether it kept a lock, passed or is under way, and its lock unread; an older run of a commit the branch holds deciding past one it lacks; the run being of the branch and commit the Push published after the clone committed, rewrote its pipeline file and switched branch; the Azure CLI's sign-in starting it where Git's may not; no pipeline, a paused one, Azure DevOps' refusal in its words, no permission under either sign-in, and a pipeline file without the parameter (no one asked), each `not-taken`; a remote on another host and a file Haute did not write starting nothing.
- **`tests/test_ci_lock_offer.py`** — when the offer is made (no uv, GitHub's or Azure DevOps' CI, the setting off, a working branch, a local session, not declined) and each condition that withholds it, a GitLab project among them, for which Have CI make it, asked directly, is refused with nothing written, and an Azure DevOps project offered it, Have CI make it writing its pipeline with the Package lock run; Have CI make it writing the key with `[ci.staging]` and `[ci.production]` and their comments kept, the CI files `haute ci update` writes with the setting on, a stale CI file removed and one of the team's own refused, the haute requirement raised from an older locked Haute with its extras kept, left alone at the same version and raised at it when the requirement refuses the editor's version, its lower bound alone raised (`_ci_update.raised_lower_bound` with its `HauteRequirementError`, which `haute ci update` and `haute init` share: specs/cli), every requirement a project splits by markers raised, a newer locked Haute and a development build refused with nothing written, the refusals said of this editor's Haute, Haute from a path or a link refused and from a package index taken, a `haute.toml` hard-linked outside the project refused with neither written and no save made, a file that cannot be written and a stop part-way as `TestSavesThatWriteTheProjectsOwnFiles` holds them, a file's edit not yet in version history recorded before the rewrite, and the files recorded as one save holding them alone; no offer while the clone is interrupted, and the offer back after a Retry that puts the save back; the routes' 400s, the dismiss, and the readiness field. `tests/test_package_lock.py` holds the take-in to the same writer (a lock file hard-linked outside refused, nothing recorded), a project file in no save yet recorded first as a save of its own and the lock a save after it, holding the two files alone, with the working branch unmoved, a lock file changed by hand recorded first the same way, a remote the project has not set up never fetched from, the committed files read from a project in a folder of its repository, GitLab and the setting off reading no run and starting none, an Azure DevOps project's lock read by `_azure_lock_run.run_lock` and taken in the same way, its run started for the working branch and for no folder given as a remote, a GitHub project starting none, the Push on Azure DevOps answering `pending` with the run it started once the push had landed, a lock brought in answered `committed` with its checking run started unsaid, a run that could not be started answered `not-taken` in Haute's words with the push standing, a refused push starting none, `haute ci lock` on Azure DevOps keeping a stale lock with that provider's words, and a check that fails before making a lock, or passes, leaving no folder an earlier run left, the Push's `not-taken` reason for a lock that could not be read, one made for other files and a take-in refused, each with the push going ahead, a push that fails after a take-in still announcing the tree change and the lock notice, a milestone refused after the save answering `saved`, the working branch switched while the run was read (another branch holding the same three files) writing, saving and noticing nothing, a defect of Haute's propagating rather than read as nothing to take, and a correctly named `haute-lock/<key>` tag on the remote, with no run's lock, changing no file, history or notice (the original attack, P04-1); `tests/test_ci_lock_run.py` holds `run_lock` to The lock a CI run kept against a stand-in of GitHub's API, never the network: the run found and its newest attempt's lock read; each thing that disqualifies a run (a pull request's run, among them one whose merge with `main` carries a changed workflow and a correctly made artifact; another event or workflow file; a head commit the working branch does not hold; another branch or repository; an expired artifact) leaving its correctly named lock unread, and through Push the files, the history and the lock notice unchanged (second branch review P04-1); the token sent to `api.github.com` alone and the artifact's redirect followed without it; a 401, a 403 and a 404 each unread; no sign-in; a redirect that is not https, and a second redirect, unread; GitHub unreachable or answering a field of another type; a remote on another host; two runs, the newest with a lock read; a newer run under way or queued passed over and an older run's lock read; a newer finished run without a lock (it found the lock current, failed or was cancelled) ending the search, an older run's lock unread, and through Push nothing said where the files were changed another way, while a newer run under way leaves the mismatch said; the newest finished run's artifacts alone listed; more runs than the bound that found the lock current read as none, with no artifact listed; a run's status or conclusion of another kind unread; a run of an older commit the branch holds read; an SSH remote with no HTTPS sign-in told so; the bound reached with candidates left, which is not none; each rule of the zip (another member, a folder named `uv.lock`, a member twice, no key, a member past its limit, a lock file not UTF-8, a zip cut short, one whose CRC fails, one that inflates past the limit), each leaving the files, history and notice unchanged; and the credential in no message; `tests/test_artifact_paths.py` holds `project_write_targets` to the path rules.
- **`tests/test_lock_notice.py`** — the lock file: `look` and `notice_for` (bytes changed,
  added, removed, unreadable through a directory at the path, the same bytes, absent both
  times); through each route that rewrites the files, a lock file that differs after a
  switch (changed, and removed), opening a teammate's branch, Bring in, a restore (one over
  an unrecorded edit to the file, HEAD's blob the same before and after), a Put back that
  lands before a failed Catch up, a Retry that writes a stopped restore's files, archive and
  delete of the active branch, Catch up and Spin off records the notice, and a restore that
  leaves the file as it was and a new branch record none; through `_rewriting_tree`, a
  nested project reads its own root's file, a failed action whose change landed records it,
  an unreadable file never fails the action, and a hosted session records none; the notice
  survives a second readiness read, is cleared by the dismiss route, and both recording and
  dismissing tell every tab (`git.branch.changed`). A guard reads `routes/git.py`'s syntax
  tree: every function it imports from `haute._git` is classed as able to rewrite the files
  or not (unarchive, undelete and pair repair move refs only; a milestone's hook rewrites
  staged Python only), and every call of one that can, and of the hosted upstream pull, runs
  in the body of a `with _rewriting_tree(...)`; a call moved after the block or into its
  items is found.
- **`tests/test_git_routes.py`** — the HTTP layer: every route's happy path, that all
  handlers are genuinely sync `def` (not `async def`, to avoid event-loop blocking),
  general-exception-to-500 handling, the failure answers' status-code mapping
  for all three error families, and that ref-moving routes correctly wrap their `_git` call
  in `pause_watcher()` and publish `git.tree.changed` once they have answered (a switch
  broadcasting the destination's document, and the name→path index seeing a pipeline the
  destination adds). The push route pins `default_branch`,
  `bootstrapped_default`, and `pushed_refs` on bootstrap and established-remote responses,
  plus refusal/error mapping without partial publication.
- **`tests/test_git_routes_pydantic.py`** — a narrower contract-pinning suite (item #74)
  asserting `_git` functions return real Pydantic model instances (not dicts), that route
  bodies don't re-wrap what `_git` already returns, and that the wire shape of responses is
  pinned, including the two required default-bootstrap response members and their false-
  by-default semantics.
- **`tests/test_git_teammates.py`** — teammates' branches and starting from the latest default,
  over a bare remote with two clones. Listing: a branch another clone pushed listed with its
  remote, ledger tip, who saved it and when, and its ledger never listed on its own; the
  default, a protected name, an `archive/` name and a name the clone has (as a branch or a
  ledger) left out; a remote whose name holds `/`; a fresh clone listing every pushed branch
  with no fetch; the listing running no fetch (subprocess spy). Refresh: a branch pushed since
  appearing, one deleted on the remote leaving, one remote unreachable named with the refresh
  message while another remote's list updates. Opening: the pair created at the remote's tips,
  the ledger checked out, the branch recorded, the project's hook installed, the remote's labels
  on that history added, the tips recorded as pushed; then a save and Push publishing as a
  fast-forward, Catch up taking the other clone's later saves, and both clones saving giving the
  fork Spin off a copy answers; a remote branch without a ledger opened and its first save
  spawning one; a clone of a bundle holding the ledger at the remote's commit opened, and one at
  another commit refused; the refusals (a name the clone has at another commit, a tracking ref
  gone, files changed outside Haute settled by record and by put back, an interrupted clone, a
  merge in progress), each with refs, HEAD and files unchanged; a failure injected at each step
  put back whole; and hosted restore of a cloned project, and of a bundle, going through the same
  operation and publishing again (`tests/test_project_storage.py`'s restore-and-publish case
  kept). Latest default: a branch started at the remote default's tip after a teammate's pull
  request moved it, the clone's own default branch not moved, with and without a recorded
  working branch, opened and left as a parallel line; an unreachable remote and an empty remote
  refused with nothing changed.
- **`tests/test_git_fetch_snapshot.py`** — the fetch lock and snapshots, with a fetch held
  between two of its ref updates (a seam in the fetch runner that blocks after the first tracking
  ref moves): Open, Catch up, Spin off a copy and the bring-in's check wait for it and then read
  both legs from after it, never one from before; a fetch that fails after git began updating
  refs moving no tracking ref, and an Open after it creating the pair from the tips before it; and,
  through the HTTP routes, a save answered while a Refresh, a Catch up, a Spin off, a create from
  the latest default and a bring-in's check each hold a fetch, and while an Open waits for a
  Refresh's fetch (Refresh + waiting Open + Save); a structural test failing any code that takes
  `_fetch_exec_lock` under the repository lock outside Push.
- **`tests/test_git_bring_in.py`** — bringing in the default, over a bare remote whose default
  moves by pull requests merged in another clone as a merge commit, a squash and a rebase. A
  clean merge: one milestone with three parents (previous milestone, the save, the default's
  commit), one save with one parent holding the merged tree, the files on disk the merged tree's,
  `check_invariants` healthy, the milestone's saves just that save, the pending saves empty, the
  working leg ahead by one milestone, the remote's labels on the brought-in history added. A
  second bring-in after the first settled a conflict and the default then changed another file
  merging from the first's default commit with no conflict, for each host merge style. The Check
  changing no ref but tracking refs, and not HEAD, the index or a file, including with HEAD on the
  working branch and the ledger holding saves (409 `pending_saves`, nothing checked out) and with
  no ledger; `up_to_date` when the default is already in; `incoming` listing the default's
  first-parent commits. The refusals, each with nothing changed: a working leg behind (Catch up)
  and diverged (Spin off), unrelated history, git older than 2.40 (version seam), no identity, a
  merge in progress, an interrupted clone, the working tip moved since the Check, a missing
  choice, an unknown id, an id chosen twice, and files changed outside Haute settled first; and
  two branches at one milestone, the project switched from one to the other after the Check,
  refused before any file is settled. File conflicts, from real `merge-tree` output: a CSV changed
  on both sides, a file deleted on one side and changed on the other, a file added on both, a
  binary file, a rename/rename of one file and a rename/delete, each one conflict over all its
  paths resolved yours and theirs, including the side whose blob git's provisional tree already
  holds; a conflict record naming no path refusing the bring-in; no
  file in the result holding conflict markers. Pinned commits: a fetch between Check and Bring in
  that moves the tracking ref does not change what is brought in. A failure writing the files
  leaves the record and Retry writes them; a failure before the commit point leaves refs, HEAD
  and files as they were. From a clean project with HEAD on the working branch, with a ledger and
  without one, the Bring in leaves HEAD on the ledger and the index and every file equal to the
  merged tree. A signed bring-in signs both commits. The readers: a three-parent
  milestone read by the milestone list, the graph topology (never a crystallised fork's anchor),
  commit context, restore of a version before it and after it, Start a branch from it, Create &
  Move of the saves after it, and repair of a ledger whose working branch went missing after it.
- **`tests/test_pipeline_merge.py`** — `merge_pipelines` over three versions written by the
  editor's save: two nodes changed one on each side merged with both kept; the same node changed
  on both sides a node conflict whose sides carry code and settings, resolved each way; a node
  added on each side (different names) both kept and their connections kept; the same name added
  on both sides with different content a conflict; a node deleted on one side and changed on the
  other a conflict, resolved to keep and to delete; a connection into a dropped node removed;
  positions taking each side's moves with no conflict; unfinished steps travelling with their
  node; a module preamble changed on both sides one module conflict; two pipelines sharing a
  submodel module, its nodes changed on both sides, one conflict for the module that both
  pipelines load with whichever side is chosen; the shared module deleted on one side and changed
  on the other a submodel conflict; a submodel's interface changed on one side taken, changed on
  both an interface conflict, and a surviving port reaching a node the merge dropped refused
  naming the port; one side deleting a node the other side's port now reaches, with no conflict,
  answered by the Check as `unloadable` naming the port and brought in with the whole choice,
  through the route; two node changes, one on each side, beside a utility module the pipeline
  star-imports changed on both sides, answered by the Check with one file conflict and no
  `unloadable`, and brought in with either version of the utility keeping both node changes and
  no whole choice; the whole choice taking each side's pipeline set exactly; every node's code
  in the result byte-identical to its version's; a merge git reports clean whose result does not
  load (a node's code taking an input the other side renamed) merged node by node; a choice whose
  result does not load refused with `GitMergeUnloadableError` naming the node; and a version that
  does not load refused naming it. The conflict ids are the same for the same three versions on
  every run.
- **Known gaps**: provider control-plane behaviour is intentionally outside this suite;
  tests assert git refs only and do not claim that GitHub/GitLab/another host changes its
  repository-level default-branch setting after the bootstrap push. GitHub's response to the
  bootstrap's push shape (workflows trigger in a repository initialised by a single-ref push,
  and never in one whose initialising push created several refs) was qualified by hand
  against GitHub on 27 October 2026; the suite pins the git-level shape, one ref in the
  initialising receive session, not the host's behaviour.
