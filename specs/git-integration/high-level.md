# Git Integration — High-Level Specification

## Purpose

Haute is used by pricing analysts who are not git-fluent. This component gives them a
version-control workflow — "save my work", "commit a milestone", "go back to an earlier
version", "push to share", "open a teammate's branch", "bring in the latest main" — in the
analyst's words rather than git's: a merge is a milestone that brings the default branch in,
and a conflict is a choice between the analyst's version of a node or file and the default
branch's, never conflict markers, a rebase or a merge state left in the repository. A team
works the way a git team does: each analyst on a branch, shared through a remote, and every
branch reaching the default branch through a pull request on the host (GitHub, GitLab, Azure
DevOps), which Haute leaves to the host. Every git CLI interaction in the product goes through this
one layer, so guardrails (no writing to protected branches, no force-push, no silent
merges), user-friendly error translation, and safety nets (trash tombstones, transactional
rollback paths) are enforced in exactly one place rather than scattered across call sites.
All mutations and clone-state transactions for one repository are serialized by one
logical reentrant engine critical section. A pipeline save, the assistant's Apply and undo,
a node-scoped save and every repair apply enter that same section for their whole
transaction, from the revision check through the artifact writes, rollback and stale cleanup
to the capture on the save ledger, so a milestone, restore or switch sees all of a save's
files or none of them. Pure Git-object/history reads remain concurrent,
but reads of Haute's clone-state files acquire that same repository lock so they cannot
observe a state transaction halfway through. Lock identity lookup is bounded and cached so
readiness polling does not repeatedly walk the filesystem. A stable project-path key remains
part of the critical section after `git init`, while linked worktrees additionally share
their common-Git-directory key, so the initialization transition cannot split one project's
mutations across two locks.

The stable `haute._git` import is an orchestration facade. One lower-level command core owns
every Git subprocess and repository-lock entry, while repository setup, branch-pair
transactions, immutable read models, history/archive reads, remote synchronization, and
local archive lifecycle each have a single cohesive module. Domain modules never call back
through the facade, so the split does not create hidden state or circular imports.

The component owns the full lifecycle of a "working branch": creating one, saving
incremental progress to it, promoting saves to a named milestone, forking a parallel
version line from any earlier version, restoring an earlier version as a new save,
archiving/deleting/restoring branches,
and the deliberate (never automatic) push/fetch surface that shares work with a remote.

## Scope

In scope:
- The working-branch / save-ledger branch-pair engine (create, save, commit milestone,
  restore a version, fork, archive, delete, undelete, restore).
- Guardrails: protected-branch enforcement, ref-name injection prevention, unborn-repo
  seeding, git-op-in-progress detection, and the shared `.gitignore` deny-list asserted
  before a root commit can stage project files.
- Read paths for the panel: repository/working-branch readiness, branch listing, milestone
  history, ledger save expansion, whole-forest graph topology, and commit "breadcrumb"
  context. There is no separate generic status endpoint without a UI contract.
- Remote interaction: listing locally-known remotes, deliberate hardened fetch, deliberate
  publication of the resolved local default branch on its own (only when bootstrapping an
  advertised-empty remote) followed by the atomic working+ledger pair, fast-forward catch-up, and
  "branch away" fork resolution — never an automatic push, fetch-and-merge, or force-push.
- Working with teammates: listing the branches a remote holds that the clone does not, from
  the remote-tracking refs (no fetch), a deliberate Refresh of them, and opening one as the
  clone's working branch; starting a working branch at the remote default branch's latest
  commit; and bringing that commit into the working branch as a milestone, through a
  pipeline-aware three-way merge whose conflicts the analyst resolves node by node or file by
  file.
- Per-clone local state: which working branch this clone serves, local UI preferences,
  the fork-point map, trash tombstones, and last-pushed SHAs (all untracked, all living
  under `.haute/`).
- Error taxonomy and its translation to HTTP status codes.

Out of scope (owned by neighbouring components):
- The HTTP framework wiring, request/response schemas as Pydantic models, and the
  failure answers that keep git's own message out of every answer — see
  [server-api](../server-api/high-level.md).
- The panel UI that renders branch state, the graph rail, and the milestone/save history —
  see [frontend-git-ui](../frontend-git-ui/high-level.md).
- What files get committed as part of a pipeline save (config schema, pathspec meaning
  beyond the seed allow-list) — see [pipeline-config](../pipeline-config/high-level.md).
- Configuring a hosting provider's repository-level default-branch setting (for example,
  changing which branch GitHub selects for new pull requests). Haute publishes git refs;
  provider control-plane configuration remains outside this component.
- Merging a working branch into the default branch. That is a pull request on the host
  (GitHub, GitLab, Azure DevOps), reviewed and merged there; Haute never writes the default
  branch and opens no pull request.
- Cloning a project and adding or changing a remote, which analysts do in a terminal
  (`git clone`, `git remote add`); hosted mode's storage binding is owned by
  [hosted-project-storage](../hosted-project-storage/high-level.md).

## Behaviour

**The branch-pair model.** Every working branch `<W>` the user creates is paired with a
save ledger `<W>-save`. Ordinary "saves" are commits on the ledger — one commit per save,
scoped to exactly the files that changed (and the project's own files no save held yet,
below): the pipeline's files, the workbench's form folder's files, or a
file added, replaced or deleted in the pipeline folder's `files/` through the Pipeline files
panel ([server-api](../server-api/high-level.md)). A save names each file as git spells it, so a folder renamed
to other letter case on Windows or macOS (`rating` to `Rating`, which git there keeps as
`rating`) is still recorded; a save that would leave a file on disk unlike the ledger's copy
is a failed capture. A save whose capture is skipped for want
of a git identity or of a chosen working branch, or fails, still lands on disk, and its
answer names the files it left off the ledger with a warning: no later save's pathspec takes
them, so the editor keeps them and one capture route takes them once an identity is set or a
branch chosen, and at each Save. A project with no repository owes nothing.
Haute's own generators capture what they add the same way: `haute ci update` and `haute init`
run again record each file they generate that Git does not track yet (one they just wrote,
or one an earlier run wrote and nobody committed), a workflow or `connections.toml`, as one
save, at once, so the run can say they are recorded; the next save would take them
otherwise (the project's own files, below). What they change in files Git already tracks stays on disk, for review and the next
Commit. A capture they cannot make names the new files as not yet in version history.
HEAD lives on the ledger during normal use, so
the user is always looking at their latest saved state. "Commit" (a milestone) first
sweeps into one final ledger save every modified file already tracked by Git and every new
file in the pipeline folder, which is versioned as a whole
([pipeline-config](../pipeline-config/high-level.md)). A new file elsewhere is never included
implicitly, the project's own files (below) apart: data, notes and scripts the analyst keeps
beside the pipeline (a Parquet or CSV file outside the pipeline folder) stay out of version
history until they add them. Neither is a file that `.gitignore` ignores nor one the Files panels hide (a
dot-name such as `.env.local`, `__pycache__/`, bytecode), so Commit never records a file the
analyst could not see in Haute. A file in the pipeline folder
larger than 100 MiB refuses the Commit, naming the file, before anything is recorded. Commit
then folds every pending ledger commit into
a single, always-real merge commit on the working branch, with the user's own message and an
optional version-label tag. The branch advance and optional annotated tag ref are one atomic
ref transaction, so a rejected or failed label cannot leave an unlabelled milestone behind.
A label names one milestone in the whole project: Commit refuses a label the clone already
has, and Push one the remote holds at another milestone. The labels taken, the clone's own and
those the last fetch brought from a remote, are read newest first, each with its date and its
milestone's message, so the Commit dialog can name the current version and offer the next. The
read fetches nothing. A label is only a tag: it changes no file, `pyproject.toml`'s version
included.
The working
branch's first-parent chain therefore reads as a clean sequence of deliberate milestones,
while every individual save remains reachable through each merge's second parent.

**The project's own files.** A Haute project (a folder with a `haute.toml`) has files of its
own beside the pipeline: `haute.toml`, `pyproject.toml` and uv's `uv.lock`,
`.python-version`, `.gitignore`, `.gitattributes`, `.env.example`, `connections.toml`, the
pre-commit hook, the starter pipeline, utility modules, test and test quote `haute init`
writes, the workbench's form folder (taken whole, under the rule the pipeline folder's
sweep keeps: no dot-name, no staging file), and each CI file at one of Haute's paths that
Haute wrote, which its first line records (a team's own workflow there is left). They are
one list, the names `haute init` writes its starter files from, so a file it writes cannot
be missing from it.

A first `haute init` records none of them. Version history takes each one that is new
(untracked and not ignored, or staged as an addition, as `haute init` leaves the hook it
stages executable) with the next save, in that save's own commit, which is named "Added
project files" unless the save came with a message of its own. A Commit with no save
before it takes them in its sweep. One too large for version history (100 MiB) refuses the
save before anything is recorded. So:

- **Every save of a project holds its own files.** They are never a save apart, which
  would lack the save's own files or hold part of the project. Restoring any save, or
  starting a branch from one, leaves the project its settings, lock and CI file.
- **A repository that already has history** (one made on GitHub, GitLab or Azure DevOps with
  a README and then cloned, or a team's own repository Haute is set up in) needs nothing
  added by hand: no root commit is seeded there, Haute never writes its default branch, and
  the working branch's first pull request brings the whole project, its CI file included.
- **Nothing says a project is complete.** A file is taken whenever it is new, so recording
  one of them (a re-run of `haute init` records `haute.toml`) never ends the taking of the
  others, and one that appears later (uv's lock, a workflow a newer Haute adds) is taken too.

A new repository's root commit holds them as well (the seed, below, which also takes the
pipeline's kinds of file wherever they are). Two saves leave them out, since the step after
each replaces the files on disk with a version that never held a file new now, and would
remove it: a Restore's sweep, and the files settled before a branch is left.

**The project's git hooks.** A save, and the root commit a first working branch makes, are
Haute's own commits and run none of the project's hooks: a save is recorded as it was
written, so nothing a hook checks keeps work out of version history, and a missing `uv` or a
problem in a node never fails a save. A milestone is the commit a person makes, so Commit runs
the `pre-commit` and `commit-msg` hooks a `git commit` of it would, over everything the
milestone records: the pre-commit hook sees the milestone's changes staged on the working
branch, what it rewrites is recorded as one more save before the milestone, and a hook that
fails refuses the Commit with what it printed. A refusal by the pre-commit hook `haute init`
scaffolds, which reports each problem ruff cannot fix safely as `<file>:<line>:<column>:
<code> <message>`, is said in the editor's terms instead: each problem under the node whose
code holds it (by file and line outside a node), its line quoted, then how to fix it or keep
it with `# noqa`, and the docs section on refused milestones. Where that hook finds no `uv`
on its PATH, a computer whose policy bars uv, it leaves the staged Python unchecked, prints
one line saying ruff didn't check the commit, and lets it through
([cli](../cli/high-level.md)). Commit then says so after it commits: the milestone was
committed, uv wasn't found, so ruff didn't check it, and to check it where uv is installed,
such as CI, before merging. It says so only when the pre-commit git ran is Haute's and printed
that line, so a team's own hook is never taken for it. A clone carries no installed hooks,
so choosing its working branch installs the project's tracked `.githooks/pre-commit` where
none is set up.

**The package lock CI made.** In a project whose computers bar uv (`[ci]
requirements_lock`, on GitHub or Azure DevOps), CI makes the lock and Push brings it in. On
GitHub, CI's Package lock workflow makes `uv.lock`
and `requirements.lock.txt` on each push that changes them, `pyproject.toml` or the
workflow itself, and keeps them with the run as an artifact, with the key of the
committed files they were made for ([pipeline-config](../pipeline-config/high-level.md)).
Push brings them in before it pushes, so a lock reaches the branch without a file made by hand
or a terminal command. It reads them from the CI run of the analyst's own commit, and from no
other (second branch review P04-1; Ralph, 2026-12-13):

- **The commit** is one the clone's working branch holds, pushed to the remote's working
  branch: the run ran code from the analyst's own history. A branch never pushed has had no
  run, and one whose remote copy holds a commit the clone lacks takes nothing, since the push
  is refused anyway.
- **The run** is one of the generated Package lock workflow
  (`<project>/.github/workflows/lock.yml`), started by a push of that commit to the working
  branch within the remote's own repository.
  GitHub runs a pushed commit's own workflow file, and writes a run's artifacts from that run's
  own jobs alone, so the lock is one that commit's own workflow made. A pull request's run,
  which executes the pull request merged with `main` (whose workflow someone else may have
  changed), and a run started any other way are never read. Of those runs, the newest that has
  finished decides, a run still under way being passed over: its latest attempt's lock is
  read when it kept one, and nothing is taken when it found the lock current or failed before
  making one. A lock an older run kept was made for files a later push replaced, and read past
  a finished run it would warn at every Push.
- **The sign-in** is the analyst's own: the one Git holds for `github.com` over HTTPS, which
  a remote reached over SSH may lack (Push then says to use the remote's https address and
  sign in). Git is never let ask: a sign-in it holds is used, renewed silently by Git
  Credential Manager, or there is none. The token goes to GitHub's API and nowhere else.
- **The lock** is the artifact's two files and key, read whole before either is written, and
  taken only when it is exactly what `haute ci lock` writes: those three files and nothing
  else, each a file of bounded size, the key 64 hex digits.

On Azure DevOps the lock comes from a Package lock run of the project's own pipeline, a run
of `azure-pipelines.yml` started with its `packageLock` parameter on
([pipeline-config](../pipeline-config/high-level.md)), which Push both starts and reads
(Ralph, 2026-12-17):

- **The run** is one of a pipeline of the project's `azure-pipelines.yml` on the remote's own
  repository in Azure Repos, started with `packageLock` on, of the working branch, whose
  commit the clone's working branch holds. Of those the newest that has finished decides, a
  run still under way being passed over, as on GitHub: its latest attempt's lock is read
  when it kept one, and nothing is taken when it found the lock current or failed before
  making one. Nothing proves which job kept a run's artifact there (pipeline-config), which
  is accepted.
- **Starting it.** Azure DevOps starts no run for a push to a working branch, so Push starts
  one, once its push has landed, of the commit it pushed, under the branch's name as it
  pushed it, whatever the clone's working branch has become by then (another tab may have
  switched branch or committed): when the branch has had no Package lock run of a commit the
  pushed one holds, or its `pyproject.toml`, `uv.lock` or `requirements.lock.txt` are not the
  ones the commit of the newest such run held, whatever became of that run. Only a run of a
  commit the pushed one holds counts, the rule a Push reads a lock by: a run of a commit the
  branch no longer holds, as after it was rebased and pushed over outside Haute, has a lock
  no Push would read, so it is neither awaited nor spares another. So each state
  of the three files is locked once, whoever pushed it, and a Push that changes none of them
  starts nothing. The push that sends a lock Push brought in starts the run that finds it
  current. A run that finished without finding the lock current and without keeping one (it
  failed or was cancelled first: an agent without the project's Python, a package index out
  of reach, a pipeline file since mended) locked nothing, so the next Push starts another, of
  the commit it pushed and so of that commit's pipeline file, and says the earlier one
  failed. A Push starts one run at most, so a failure that lasts adds a run a Push and never
  a loop. A run is started of the pushed commit by its id, with the branch's name, never of
  whatever the branch holds when the agent takes it. A push from a terminal starts none: the
  next Push from the editor does, or a person starts one from the pipeline's Run pipeline.
  Whether the Push could make the pull request policy has no bearing: a pipeline that is
  there and starts runs is enough.
- **The sign-in** is Git's for the remote first, sent as Git sends it, and never asked for.
  When Git holds none or Azure DevOps refuses it (Git Credential Manager 2 holds a token for
  code alone, which may read no run), the analyst's own is used, as the Push's
  pipeline step uses it: the one the Git panel made in the browser (Signing in to Azure
  DevOps' pipelines, below), then the Azure CLI's (`az login`). The token goes to
  `dev.azure.com`, and to the one host under `artifacts.visualstudio.com` that Azure DevOps
  sends an artifact's download to, and nowhere else.
- **The lock** is the artifact's two files and key under the folder the artifact is named
  for, held to what `haute ci lock` writes as GitHub's is.

Push says what it did there and what is awaited, since nothing but the editor moves this on.
Its one report of the lock (`package_lock`) is the take-in's when a lock was brought in
(`committed`, `saved`) or could not be (`not-taken`), and otherwise the run's:

- `pending`, with what is awaited: that it started CI's Package lock run, and to Push again
  once that has finished; that the earlier run failed before making a lock, as its log says,
  and another was started; that a run started earlier has not finished; and that one that
  has not begun waits for a build machine to take it, or for someone who looks after the
  agent pool to permit the pipeline on it, which Azure DevOps reports alike.
- `not-taken`, with why no run could be started and what to do: no pipeline runs the
  project's `azure-pipelines.yml` yet, or the one that does is paused or disabled; Azure
  DevOps refused to start the run; no sign-in is held that may read or start one, which
  the panel's Sign in makes; or the analyst's account may not, in Azure DevOps' words. The
  last two come with the way by hand (run the pipeline with **Make the package lock** ticked
  and copy the two files from its `haute-lock` artifact into the project).

The run a Push starts to check a lock it has just brought in is logged and not said, and so
is one that could not be started then: the pull request's own lock check says the same of
that commit. Nothing here stops the push, which has landed already.

When the key names the project's `pyproject.toml`, `uv.lock` and `requirements.lock.txt` as
they are on disk now, and the lock differs from them, the two files are recorded as a save and
written from it, both or neither, as one recorded operation (Operations recorded before they
start, below), and with nothing else waiting to be committed the save is committed on its own
as "Lock the project's packages", which the push then sends and CI checks. A project file in no
save yet, or a lock file changed by hand, is recorded first as a save of its own, as every save
of the project's own files does (Having CI make the lock, below); with that save or others
waiting, the lock stays a save, and the Push says it goes with the next Commit. A take-in that
stops part-way (the server stops, or a file can be neither written nor put back) leaves the
clone interrupted, and the Push is refused, naming it, until Retry finishes it or puts it back.
A lock taken in is announced as soon as it is taken, so a push that then fails still shows the
new save or milestone, and the lock notice (second branch review P06-2); a milestone that
cannot be made after the save leaves the lock a save, which the Push says. The lock is held to
what it was read for until it is written: a tab or a terminal that moves the project to
another branch while the run is read leaves it untaken, even where the other branch holds the
same files.

Push says what became of a lock it did not take, and pushes anyway: the push does not depend on
the lock, and CI asks again at its next run (second branch review X4-5). It says why when the
run's lock could not be read (no sign-in for the host, one the provider refuses, a provider
that cannot be reached or answers otherwise than expected, an artifact that is not what
`haute ci lock` writes), and what to do; when the lock was made for other files than the
project's, because `pyproject.toml` or a lock file changed since the push CI locked (a push
of the change resolves it, once its Package lock run has finished, followed by Push); and when the
take-in was refused with nothing changed, a lock file being a link or held open by another
program. It says nothing where there is nothing to take: the setting off, a hosted session, a
project checked out on another branch (a terminal moved it), a remote the project has not set
up, a branch with no finished Package lock run of a commit it holds, or whose newest kept no
lock (the lock was current, or the run failed before making one, as its log says), and a lock
the files hold already.

The lock notice is raised for a lock taken in, as for any change to `requirements.lock.txt`:
the lock is CI's own, made from code the analyst has, so reinstalling from it before CI checks
the commit that holds it installs nothing CI did not choose.

Rehearsed on GitHub on 13 December 2026, in a private repository, with Haute e0a984ee1 and
the editor's Push under Git Credential Manager's own sign-in: the first Push of a branch that
added a package brought nothing in and started the Package lock run, which failed and kept
`haute-lock-1`, the pull request's lock check failing with its words; the next Push read the
lock through GitHub's API, committed it as "Lock the project's packages" and pushed it, the
lock notice raised and the pull request's lock check then passing; that push's run found the
lock current, and a third Push brought nothing in, reading no artifact. A save branch's push
started a run too, which the Package lock workflow now skips (pipeline-config).

**Having CI make the lock.** A project started where uv is installed and worked on from
computers where it is not has the setting off, and such a computer has no
`requirements.lock.txt` to install from. So in a local session on a computer with no uv on
`PATH`, a project whose `[ci] provider` is `github` or `azure-devops` (GitLab has no CI lock) and
whose `[ci] requirements_lock` is off, with a working branch chosen, is offered it: a banner above the editor says uv isn't on
this computer and CI can make the project's package lock instead, with **Have CI make it**
and **Not now**. Not now hides it until `haute serve` restarts. Have CI make it does what a
maintainer would do with uv's help and a terminal, and nothing else
([pipeline-config](../pipeline-config/high-level.md)):

- it sets `requirements_lock = true` under `[ci]`, the rest of `haute.toml` kept as written;
- it writes the CI files and `.env.example` as `haute ci update` writes them with the setting
  on, and removes the CI files Haute wrote that the new set no longer holds;
- when the project's `uv.lock` locks an older Haute than the editor runs, or
  `pyproject.toml`'s haute requirement does not admit the editor's version whatever the lock
  holds (CI's `uv lock` keeps a locked version only while the requirement allows it), it
  raises each haute requirement's lower bound to that version (`>=`), keeping the rest of
  it (an upper bound, an exclusion, its extras and markers), and refuses in words a
  requirement that cannot be raised so, as `haute ci update` and `haute init` do through the
  same step ([pipeline-config](../pipeline-config/high-level.md)).

A change to any of those files that is not yet in version history, and every project file in
no save yet, is recorded first, as a save of its own, so the rewrite loses nothing. The save
"Have CI make the package lock" is then made from version history's copy of the project with
the new files in it, every path held to the project's path rules first; the save history
moves to it, and the files are written and removed from it, all or none, as one recorded
operation (Operations recorded before they start, below). The next Commit takes it and Push sends it; that push starts
CI's Package lock run (on Azure DevOps, Push itself starts it), which makes the lock, and the next Push brings it in; the empty GitHub folders a project on another
provider no longer needs are then removed, but for one reached through a link. Nothing is
written, and the editor says why, where `haute ci update` would refuse; where a path it would write holds a CI file Haute did not write, which is the team's
own; where a file it would write or remove is a link, or leads out of the project; where a
file cannot be written (another program holds it open), which puts the save and every file
back as they were; where `uv.lock` locks a newer Haute than the editor's, or the editor is a
development build, whose version no index serves; where `pyproject.toml` lists no haute
requirement, or takes Haute from a path or a link (a URL, or a `[tool.uv.sources]` entry
with a `path`, `url`, `git` or `workspace`; one that only names the package index it comes
from is a released package), which pip checking hashes refuses; and where no git identity is
set. Have CI make it stopping part-way (the server stops, or a file can be neither written nor
put back) says so, naming the files, and leaves the clone interrupted: the banner is not shown
until Retry finishes the save, which leaves the setting on, or puts it back, which offers it
again. Nothing is offered where uv is
installed, in a hosted session, or where the provider is `none`, since there is no CI to make
the lock.

**The lock file for pip.** On a computer that installs with pip from the project's
`requirements.lock.txt`, a git action in the editor that changes that file (Bring in, a
switch, a restore, opening a teammate's branch, Catch up, Spin off, a Retry: anything that
rewrites the files) leaves the computer's packages behind it. The editor says so in a banner
that stays until it is dismissed or `haute serve` restarts: the file changed, so stop
`haute serve`, run the setup's first two lines again (or `uv sync` where uv is installed) and
start it again; a file the action removed is said in its own words, naming the branch's
setup instructions or whoever maintains the project's dependencies. It reports only that
the file changed, never a comparison of what is installed. A change from a terminal `git
pull` is not seen; git's own output names the file. A hosted session says nothing: its
packages are its app's.

**Signed commits.** When git is set to sign every commit (`commit.gpgsign`, in the
repository's settings or the analyst's), every commit Haute makes is signed with the key and
format git is set to use: a save, a milestone, a restore, a branch's first milestone made at
a save, the copies of the saves Create & Move relocates (signed with the key of whoever moves
them, each keeping its original author and committer), and a new repository's root commit.
A signing setting git cannot read as true or false is refused, never read as "don't sign". Where an
audit asks who recorded each version, a team sets git to sign. Nothing is signed otherwise,
and a commit that cannot be signed records nothing and is refused with that cause
(`GitBlockedError`, below). Version labels, tag objects Haute writes itself, are not signed;
the milestone each names is.

**Guardrails.** The default-branch and a fixed set of protected names (`main`, `master`,
`develop`, `production`, or an operator-configured override) can never be written to
directly — any attempt raises a guardrail error, distinguished from an ordinary domain
error so the HTTP layer can return 403. Save ledgers cannot be chosen as a working branch.
Any user-supplied ref name (branch name, SHA, tag label) is validated against a
denylist of characters that could be interpreted as a CLI flag or contain control
characters, closing an argument-injection path from user input into the `git` CLI. A
branch name the analyst types is refused before any ref is made when git could not use
it, naming the rule it breaks (a space, `..`, a part starting with `.` or ending in
`.lock`, `//`, a trailing `/`, `@{`); git's own `check-ref-format --branch` decides. A name
git could not keep beside a branch that exists is refused naming that branch: git keeps
each branch as a file, so `motor` and `motor/renewal` cannot both exist, in any letter case.
So is a name Windows keeps for a device (`con`), on every platform. Restoring an archived
or deleted branch into such a name is refused in the same words, and a deleted branch is
then offered another name.
While a merge, rebase, cherry-pick or revert started outside Haute is in progress, a save's
capture, a milestone, a restore, Catch up, Spin off, opening a teammate's branch and
bringing in the default each refuse with that reason rather than git's own; the save itself
still lands on disk, its capture warning saying why. Haute itself never leaves such a state:
its one merge, bringing in the default, is made without the index or the working tree.

**Deliberate remote interaction.** No remote mutation or publication happens during `haute
init`, `haute serve`, or working-branch creation. Those stages may scaffold files, establish
the local default/working/ledger history, and perform existing prompt-proof remote status
reads, but only the user's explicit Push action may publish refs. This keeps offline startup
usable, avoids credential prompts during project setup, and makes the remote mutation
boundary visible to the user. The same boundary holds for the deploy's GitHub secrets: the
Push that first publishes a project to a GitHub repository sets the ones it lacks, a later
Push only reports them, and the push panel's Set from .env is the other explicit action that
sets them ([cli](../cli/high-level.md)). It holds too for an Azure Repos repository's
pipeline and the policy that runs it on pull requests, which only a Push makes, where they
are absent ([cli](../cli/high-level.md)).

Every remote command runs its transport noninteractively and against a deadline, and the one
place that builds a git command refuses a remote command given neither:
no stdin, no terminal (POSIX), no OpenSSH askpass or Git terminal prompt, no askpass program
of Git's (`GIT_ASKPASS`, `core.askPass`, `SSH_ASKPASS`) other than the one Haute itself
installs for hosted storage's token, and no sign-in window from Git Credential Manager, which
still answers with a credential it holds, renewing it silently, and fails at once when it
would have to ask the analyst. That is as far as the promise goes. A credential helper is a
program of the analyst's own, and one other than Git Credential Manager that asks by itself
(one that unlocks a keyring, say) reads none of these settings. It is held by the deadline
alone, and the command then fails as a remote that could not be reached. At the deadline
the whole process tree it started is ended, the transport's children included, on Windows
too. A transport the analyst configured (`GIT_SSH_COMMAND`, `core.sshCommand` or `GIT_SSH`,
in Git's order) runs exactly as configured, so an ssh remote that works in the shell works
in Haute; Haute's batch-mode OpenSSH command applies only when none is configured, and it
never appends OpenSSH options to another command, which OpenSSH would ignore (the first value
of an option wins) and a wrapper or Plink may not understand. An askpass program of the
analyst's own is not run, whatever it would answer: one inherited from the program Haute was
started from (an editor's) asks on a screen the analyst is not looking at. A credential
helper is how a token reaches a local editor's remote commands. A command a CI job runs
(`haute impact`'s read of origin's release tags) runs the same way, except that the askpass
its runner set stays in place: no editor stands behind it, and that askpass is how the job's
credential reaches Git.

**Signing in to a remote.** Sign in is the one remote command that may ask the analyst
anything. When a remote needs the analyst to sign in, every deliberate remote action answers
`GitSignInRequiredError`: "Sign in to <host> to reach '<remote>', then try again." It is
recognised from Git's own words, which say Git could not read a username or password, that
it is set never to ask for one, or that authentication failed. The host is read from the
remote's URL with its userinfo left out. Git repeats that URL, userinfo included, in what it
says of a failure, and a token often stands as the username: what a remote command said has
its credentials taken out before anything reads it, so no log, incident or answer holds
them. A remote whose ssh key is refused is not a sign-in: no window can fix it, so it keeps
the could-not-refresh and could-not-push words.

Opening the git panel checks the selected remote's access, as the push control shows it. The
check runs two commands under the prompt-free environment and one deadline of its own. It
reads the remote's `HEAD` advertisement, which answers for everything that fetches. Then,
when the clone has a commit, it runs the dry run of a push, which asks the remote's push
service for the advertisement a push starts from, runs no hook, signs nothing and sends
nothing. A host may guard its push service apart from its reads, as a repository anyone may
read does, and at another address (`remote.<name>.pushurl`). The read alone would call such
a remote reachable, and the Push after it would ask for a sign-in.

The check answers that the remote is reachable, that the analyst must sign in to a host, or
that it could not be reached. The host is the one the failing command went to: the push
address's for the dry run (the first, when a remote has several push addresses, whichever
of them asked). Reachable means the remote answered and nothing asked for a
sign-in. It does not mean the remote will take a Push, since some hosts refuse one only as
it is sent. The check runs no fetch, writes nothing and takes no lock.

A host that answers the dry run 403 has refused permission to push. That is not a sign-in:
Git keeps the credential it sent, so signing in again would open no window and change
nothing. The check still answers reachable, with a caution that names the host and its
answer: "<host> refused permission to push to '<remote>' (HTTP 403), so a Push will be
refused." A Push refused the same way says so too. The words give the answer and not a
cause, because missing write access, an organisation's single sign-on and a proxy all answer
403.

A dry run that fails any other way is a push service that did not answer: a connection or a
certificate refused, an ssh key the push address does not take. The check then answers that
the remote could not be reached, in words that say it was for a push ("Could not reach
'<remote>' for a push. Check your connection or credentials and try again."), and Sign in
answers the same and never that it signed in. One failure passes: Git's own refusal to send
the offered branch after comparing it with what the service advertised, which only a branch
of that name already on the remote causes. It passes only as the whole of what went wrong,
which Git's ending status says: Git then ran to the end and every push address answered,
which is all the dry run asks. With several push addresses, one that does not answer ends
Git at once with a fatal error, whatever an earlier address said, and the remote could not
be reached.

Sign in runs the same check with the credential helper's interaction allowed. Git Credential
Manager opens its sign-in window, and the helper keeps the credential the remote takes, so
every later command finds it. On Windows, Sign in names the window at the front of the
desktop Haute runs on as the parent of that window. With the browser and Haute on one
computer that is the browser the analyst pressed Sign in in, so the window opens over the
browser and stays above it. A helper that takes no parent can still open its
window behind the browser, and a sign-in can ask for a second factor, so Sign in waits
minutes rather than the remote reads' one: it holds neither
the repository lock nor the fetch lock while it waits. One sign-in runs at a time, and a
second is refused while it does. Hosted Haute has its deployment's token and no one at the
server's screen, so it refuses Sign in. Its two commands share the one wait. A sign-in that
does not finish answers that the sign-in did not finish, with the remedy for a helper that has
no window to open: sign in once from a terminal with the command that asks for the same
credential, `git ls-remote <remote>` for the read and `git push --dry-run <remote> HEAD` for
the push.

**Signing in to Azure DevOps' pipelines.** What a Push does on Azure DevOps beside git needs
another sign-in. The one Git Credential Manager makes by itself is for code alone: it may
neither make the pipeline and its pull request policy ([cli](../cli/high-level.md)) nor start
and read CI's Package lock run. What may is the analyst's own Microsoft sign-in, held in
either of two ways: made in the browser by the Git panel's own Sign in for it, or the Azure
CLI's (`az login`), which is used where the panel has made none.

The panel offers that Sign in beside a remote in Azure Repos when the project's
`azure-pipelines.yml` is the one Haute wrote and this computer is known to hold neither:
Haute has made none since it started, and the Azure CLI is not installed or its sign-in was
not one Azure DevOps took at the last Push. All of that is read from the project's folder and
from Haute's own memory, so the offer is there as the panel opens and asks no remote, however
slow Git is. It stands apart from signing in to the remote and never in its way: a Push lands
without it, and says what it could not do.

Sign in asks Azure DevOps which Microsoft Entra tenant the organization belongs to, so that a
guest's account is asked for a sign-in to that tenant and not to its own, then opens
Microsoft's sign-in page in the browser and waits up to five minutes. The sign-in is tried on
the remote's repository before it is kept, so an account that may not read it is said and
nothing is kept. One that may is kept for its organization in Haute's memory alone until
Haute stops, renewed as it ages: it is never written to disk. When Microsoft no longer renews
it, or Azure DevOps no longer takes it, it is dropped and the panel offers Sign in again.
Signing in sends nothing: the next Push does what the last one could not. A page closed by
mistake would leave Haute waiting, so Sign in may be pressed again at once, which opens a new
page and ends the earlier wait. Microsoft's refusal, a company's rule that bars the sign-in
among them, is said in Microsoft's own words.

Haute's requests to Microsoft trust the certificates this computer trusts and take its proxy,
as its requests to Azure DevOps do, so a company that inspects its traffic under a certificate
of its own is no obstacle. Hosted Haute has no one at its screen for the page to answer to,
so it offers no such Sign in and refuses one.

Before that push, Haute strictly inspects the selected remote. Only a successful
advertisement containing zero object refs means "empty"; an unborn symbolic `HEAD` alone is
still empty, while any branch or tag makes the remote non-empty. Timeout, authentication or
network failure, or an unreadable advertisement is an inspection failure and refuses the
push rather than being treated as an empty remote. A remote that cannot be reached answers
as Catch up and Spin off do: "Could not refresh '<remote>'. Check your connection or
credentials and try again." An empty remote first receives the resolved default branch on its own, then
the working branch and the save ledger when it exists in one atomic push, so the merge
target is created as the work is shared. The first push carries the default alone because
GitHub never triggers workflows in a repository whose first push created several branches. A
create-only lease on the default ref makes that bootstrap a compare-and-create: a default
branch that appears after inspection is never advanced or replaced. If the pair push then
fails, the remote holds only the default (on a host without atomic pushes, the default and
perhaps the save ledger) and Haute says so in its own words, with git having run out of time
when it did; the next Push publishes the pair.

For a non-empty remote, the expected default branch must already exist. Haute fetches that
ref and validates that it shares history with the local working line before publishing the
working+ledger pair. It never implicitly advances or replaces an existing remote default
branch. A non-empty remote missing the expected default, an unrelated default history, or
an inspection/fetch failure refuses before publication; the atomic push guarantees that a
later ref rejection cannot leave only part of the submitted set behind. The push subprocess
itself is prompt-proof and time-bounded, so a wedged transport cannot retain the repository
mutation lock indefinitely; a launch failure answers "Could not
push to '<remote>'. Check your connection or credentials and try again.", and a remote that
refuses the refs (a branch rule, missing write access) says it refused the push. A command
Haute ended at its limit, here and in every other remote command, says so and says nothing of
credentials: "Could not push to '<remote>': git took longer than 5 minutes, so Haute stopped
it. Check your connection and try again." A host
that answers the push 403 says that it refused permission to push. A push git
ends for a reason Haute does not recognise answers the could-not-push words too, and adds the
incident git's own message is recorded under, so the cause can be found when the connection
and the credentials are fine. A
working/ledger non-fast-forward rejection still surfaces as a structured "fork" the UI can
explain (which leg diverged, by how much) rather than a dead-end error. No path force-pushes.

Not every host takes an atomic push: Azure Repos answers that the receiving end does not
support one, before any branch is sent. Such a host is published to in two ordinary pushes,
the save ledger first and the working branch after it, each a plain non-force update of one
branch. The order leaves one half-way state, and a harmless one: the ledger on the remote
without its working branch, which no pull request can be opened from and no branch chooser
lists, and which the next Push completes. A ledger the host does not take ends the Push with
nothing published, as on any host. A working branch it does not take after the ledger landed
is said as that: a fork is the same structured rejection, naming the working branch, and a
refusal or a failure says the save history was published and the branch was not. No message
says nothing was published when the ledger was. Version labels, which an atomic push
carries with the pair, go last on such a host, in a push of their own after the branch
they mark: none is on the remote without its branch, and labels the host does not take
leave the pair published, said as that, for the next Push to send.

A remote fast-forward catch-up only ever advances refs when every leg is a clean fast-
forward; anything else is refused so the user spins off a copy instead of triggering a
silent merge. Routine listing and readiness requests never fetch. They report divergence
from locally-known remote-tracking refs; only deliberate Push, Catch up, Spin off a copy,
Refresh, starting a branch from a remote's default branch and bringing in the default perform
prompt-proof, time-bounded network refreshes. The git panel's access check is the one remote
read no action starts: it reads only advertisements, the remote's and its push service's,
without prompting, and moves no ref.
Remote URLs returned to the browser strip URL userinfo
(`user:password@`) while leaving scp-style `git@host:path` and local paths unchanged.

**The default branch.** Wherever this component speaks of "the default" for a remote, it is
the branch Push resolves as that remote's default: the advertised symbolic `HEAD`, else the
conventional and unmanaged-intersection rules below, never the working branch, a ledger or a
guess between several. The UI names it as it is called (`main`, `master`, `develop`), never a
hard-coded `main`. Haute reads it from the remote-tracking ref a fetch leaves and never moves
the clone's own default branch.

**A new project's default is `main`.** The GitHub and Azure DevOps files Haute writes
publish from `main`: neither provider lets a trigger follow the repository's default branch,
so the name is written into them ([cli](../cli/high-level.md)). The seed therefore plants a
new repository's first commit on `main`, whatever its unborn `HEAD` is called. Git names it from `init.defaultBranch`, which Git for
Windows sets to `master`, and a clone of an empty repository is on that name too. The first
Push then publishes `main`, and the remote takes it as its default.

A remote's default is decided by the push that bootstraps it, and Haute can never change it
afterwards: it never forces and never deletes a remote branch. So a Push from the editor
refuses to bootstrap an empty remote with any other default while the project holds one of
those files, before anything is published: "'<remote>' is empty, and pushing would make
'<default>' its default branch, but this project's CI runs on 'main'. Rename the branch, then
push: git branch -m <default> main". This catches a project whose first commit was made
outside Haute, or seeded before this rule. Haute never renames a branch that has commits
itself.

The files are looked for in three places. The default's commit is what the remote runs from
then on. The working branch's commit is what its first pull request brings there. The
project's folder is what the next milestone records. The folder alone would miss a file
deleted there and still recorded. The commits alone would miss a project whose first version
was made before `haute init` wrote its CI. The save ledger is not read: nothing merges it and
no pull request opens from it. A project with none of those files bootstraps whatever
default it resolves, as before. So does a GitLab project, since GitLab's file publishes from
the project's default branch (`$CI_DEFAULT_BRANCH`), whatever it is called.

**Teammates' branches.** The branches a remote holds that the clone has no branch of the same
name for are listed beside the clone's own, read from the remote-tracking refs the last fetch
left, so a listing never touches the network; a fresh `git clone` already holds them all. A
name is listed when it could be a working branch: not protected, not a save ledger, not under
`archive/`. Its save ledger travels with it and is never listed on its own. Each entry names
the remote, the branch, and its latest save or milestone (the ledger's tip when the remote has
a ledger, else the branch's): who recorded it and when. A branch on several remotes is listed
once per remote. **Refresh** is the deliberate network boundary for the list: it fetches and
prunes each configured remote's branches and version labels (the fetch Catch up makes), one
remote after another, each under its own deadline. A remote that cannot be reached is named in
the answer with the refresh message and keeps the list its last fetch left; the others are
read as fetched. A branch deleted on the remote leaves the list at the next Refresh. Refresh
never holds the repository lock, so a save waits for it only behind a Push, which holds that lock
for its whole publication as it always has.

**One picture of a remote.** A fetch moves several tracking refs, so an action that reads a
branch and its ledger on a remote while a fetch runs could see one before it and one after it,
and a fetch that failed part-way could leave one moved and not the other. Every fetch Haute runs
is atomic, so a failed one moves no tracking ref, and every fetch, and every read of a remote's
tips that an action then acts on (opening a teammate's branch, Catch up, Spin off a copy,
starting from the latest default, bringing in), is serialised by one fetch lock: the action
reads the tips it needs in one snapshot under that lock, before it takes the repository lock,
and acts on those commits only, never on the refs again. No action waits for the fetch lock, or
for the network, while it holds the repository lock, except Push, whose publication holds it
throughout.

**Opening a teammate's branch** makes it the clone's working branch: the branch and its save
ledger are created at the remote's tips, the ledger is checked out, the version labels the
remote has on that history are added, and the branch is recorded, as one recorded operation
put back whole on failure. Hosted storage's restore of a cloned project is the same operation,
for the branch its binding names. It installs the project's hook as choosing any working branch
does. A branch or ledger the clone already holds at exactly the commit the remote has, as cloning
a stored project's bundle leaves the branch that was checked out, is taken as it is. It refuses,
before anything changes: a name the clone has as a branch or ledger at another commit
("'<name>' is already a branch here. Choose it from your branches."); a remote-tracking ref
that has gone ("'<name>' is no longer on '<remote>'. Refresh the list."); and, as a switch
does, files changed outside Haute. A branch the remote holds without a ledger (one made outside
Haute) opens with a ledger spawned at its tip, as choosing any branch does. The tips it opened
at are recorded as last pushed to that remote, so from then on the branch is one this clone
shares: the analyst's next Push is a fast-forward, a teammate's new saves arrive with Catch up,
and when both have saved since, the Push is refused as a fork and Spin off a copy keeps the
analyst's saves on a copy beside the teammate's line. Those two lines come together through a
pull request on the host, as any two branches do.

**The next change after a merge.** A pull request is opened, reviewed and completed on the
hosting service, and what its completion leaves on the default branch is on no local
branch's history: a squash or a rebase puts new commits there, and a merge commit can come
with a colleague's work or an upgrade of Haute. A fork of the current branch, the only start
a new branch had, cannot reach it, so the next change carried the last one's commits again
and, after a squash, came up in conflict on the host. A new working branch can therefore
start where a remote's default branch is now: Haute reads the remote afresh, as Catch up
does, makes the branch and its ledger at that commit with the version labels on its line,
and opens it, as one recorded operation. The default is the one Push publishes beside. It
never merges: the branch left stays as it was, the local default branch is not written, a
remote that cannot be read or holds another project's history starts nothing, and files
changed outside Haute are named before any is replaced, as for any branch that is opened.

The remote is read, and its default resolved and fetched, before the repository lock is taken (the one picture of a remote, above); the branch is then made at the commit that read left, so a fetch in between changes nothing. With no remote configured there is no remote default to start from, so the choice is not offered; the startup chooser's create, from the commit the project is on, is unchanged.

**Bringing in the latest default.** Bringing in merges the latest commit of a remote's default
into the working branch, so the branch carries the teammates' work the host has merged and its
pull request shows only the analyst's own changes. It takes two deliberate steps:

1. **Check** fetches the remote's branches and labels (the authoritative fetch Catch up makes),
   resolves the default, and works out the merge without changing the project: no ref but the
   remote's tracking refs moves, and HEAD, the index and every file stay as they are. It answers
   that the branch already has the latest default; or what would come in (the default's
   first-parent commits since the branch last had it, each with its subject, author and time)
   and the conflicts, each with both versions so the analyst can choose.
2. **Bring in**, with a choice for every conflict, records the merge as one milestone, writes the
   merged files and wipes the volatile caches, as a restore does.

The milestone, "Brought in the latest <default> from <remote>", has three parents: the working
branch's last milestone, one new save on the ledger holding the merged files, and the default's
commit. The save is the ledger's next commit and has one parent, so saves keep one parent, the
ledger stays a straight line, and the milestone's saves are still its second parent's. The
default's commit as a parent is what tells git, and the host's pull request, that the default's
changes are already on the branch, so the next bring-in starts from it and the pull request does
not show them. The merged files reach disk only after the milestone and its save are recorded,
in the restore's way: a failure writing them leaves the clone interrupted until Retry writes
them. A bring-in runs none of the project's hooks, since the files it records are not on disk
while it is being made; the next milestone runs the pre-commit hook over what it records, and
the host's checks run on the pull request. It is signed as every commit is when git is set to
sign. A colleague's version labels on the history brought in are added, as Catch up adds them.

It refuses, before anything changes: saves since the last milestone ("Commit your saves as a
milestone before bringing in <default>."), which the editor answers by offering the milestone
first; a working branch whose copy on that remote has saves or milestones the clone lacks
("'<remote>' has changes to '<branch>' that this project does not have. Catch up first." when
the clone has nothing the remote lacks, else "... Spin off a copy first."); a default sharing no
history with the branch ("<default> on '<remote>' shares no history with '<branch>'."); git older
than 2.40 ("Bringing in <default> needs git 2.40 or later. Update git, then try again."); no git
identity; a git operation in progress or an interrupted clone; and files changed outside Haute,
settled first as for Catch up. The Bring in request names the branch, its tip and the default's
commit the Check showed. The default's commit is brought in as checked, whatever a later fetch
moved the tracking ref to. A project whose working branch is now another one, or whose branch tip
moved since, refuses before any file is settled ("'<branch>' changed since you checked. Check
again."), so two branches at one commit cannot stand in for each other; so does a conflict left
without a choice ("Choose a version for <n> conflicts first."), a choice for a conflict the merge
does not have, and two choices for one conflict.

**The merge.** Git's three-way merge of the working branch's last milestone and the default's
commit from their merge base (`merge-tree`), made in git's object store without the index or the
working tree. With no saves pending the milestone's files are the ledger tip's, and merging the
milestone, not the ledger, is what keeps each bring-in's default commit in the next one's
history: the next bring-in merges from the commit brought in last, so a conflict settled once is
never asked again, whichever way the host merged the pull requests in between (a merge commit,
a squash or a rebase). A file git merges cleanly takes the merged content.

The project's pipelines are then checked together, as one: every pipeline's `.py`, `.haute.json`
and nodes' config files, and every submodel's module and sidecar, a module several pipelines
share counted once. When any of those files is in a conflict git reports, or the merged files do
not load, the pipelines are merged node by node instead (below). Every other conflict git
reports is a **file conflict**, one per conflict git names, with all the paths it names: the
analyst takes their version of those paths or the default's, whole, a path the chosen side does
not have being deleted. So a file changed on both sides, a file one side deleted and the other
changed, a file both sides added, a file git cannot merge as text (a spreadsheet, a model file),
and a rename git could not settle (both sides renaming one file, or one renaming what the other
deleted) are each one choice between two whole versions. Git's own record of the merge decides
what is a conflict: a conflict it reports that names no file this rule can place, or a file it
leaves unmerged that no conflict names, refuses the bring-in as a failure of Haute's rather than
being taken as merged. No file ever holds conflict markers.

**Node by node.** The pipelines are read at their three versions, the merge base, the branch and
the default, and every node, its code, its settings and the connections into it together (its
code's inputs), is compared across the three, keyed by the module file it is in (a pipeline's
`.py` or a submodel's module) and its name:
- changed on one side only: that side's version;
- changed identically on both: that version;
- added on one side: added; deleted on one side and unchanged on the other: deleted;
- changed differently on both sides, deleted on one side and changed on the other, or added on
  both with different content: a **node conflict**, the analyst choosing their version of the
  node or the default's, code and settings together.

So a node keeps the connections into it that its version has: a side that rewired a node's
inputs changed the node, and one that changed its code with the old inputs changed it too, which
is one node conflict. A node whose version takes an input from a node the merge drops is
refused, naming the node and the input, so the analyst chooses the other version of one of them;
codegen would otherwise write the node a signature its code does not match. Node positions take each
side's moves, the analyst's where both moved the same node, and never conflict. The code outside
the nodes (imports, the module preamble, preserved blocks) merges part by part; a part both
sides changed differently is one **module conflict** for that module file.

A submodel is merged once, however many pipelines and nodes use it, by its identity: the
folder of the pipelines using it and its definition id. Its nodes and connections merge by the
rules above, its module code part by part as a pipeline's is, its interface (its input and
output ports with the nodes each reaches) as one part, and its module file as one more part: a
module one side renamed keeps the other side's changes, in the renamed file, and two different
renames are one choice between the two files. An interface one side changed
takes that side's; both changed differently is an **interface conflict** for the submodel. A
submodel added on one side is added; one deleted on one side and unchanged on the other is
deleted; one deleted on one side and changed on the other is a **submodel conflict**, keeping
the changed one or deleting it. Where a submodel is used in a pipeline is a node of that
pipeline, merged as any node is. A whole pipeline one side deleted and the other changed is one
**pipeline conflict**, keeping the changed pipeline as it is or deleting it.

The analyst can also keep all their pipelines or take all of the default's, which settles every
conflict above at once and always loads, since each side's pipelines loaded as they were. It is
offered whenever the pipelines were merged node by node, conflicts or not: changes the rules
take from each side can still fail to load together (one side deleting a node the other side's
submodel port now reaches), and the Check then says so, naming the node or port, so this is the
way through. The
merged pipelines are written as a Haute save writes them: each node's code byte for byte from
the version it came from, its settings file from that version, and the connections and imports
Haute generates rendered from the merged graph. Together they must load: when they do not (a node
whose code takes an input the merge dropped, a submodel port reaching a node the merge dropped)
the Bring in is refused with the loader's message naming the node or port, so the analyst chooses
the other version for it. Merged pipelines are never recorded unless they load.

**Merging into the default.** A branch reaches the default through a pull request on the host
after a Push, reviewed and merged there under the host's rules. Haute never writes the default
branch; bringing in the latest default first keeps the pull request to the analyst's own
changes, and once the host has merged it the analyst starts the next piece of work from the
latest default.

**History as read-only.** Viewing a historical commit's pipeline (`GET /show/{sha}`) never
touches HEAD or the working tree. The request names the pipeline file being compared, and
the view parses that file as it stood at the commit, never another pipeline in the same
project. The view extracts only pipeline artifacts required for
parsing, not unrelated datasets or build outputs. Extraction rejects unsafe member types and
paths, more than 10,000 members, or more than 64 MiB of regular-file content; malformed,
oversized, or unparseable historical pipelines fail explicitly instead of returning a
successful empty graph. Haute never checks out a historical commit detached: going back is
a Restore on the current branch, and trying an idea from an earlier version is a new branch
started there. A create-and-move operation preserves pending save topology; when external
merge commits make replay unsafe, it refuses and directs the user to create a parallel line.

**Starting a branch from a version.** A new working branch can start at any milestone or
save of the current branch: a milestone, a pending save, or a save folded inside a
milestone. A save is first crystallised into an anchoring milestone. For a pending save it
sits on the latest milestone; for a folded save it sits on the milestone before the one
that folds it. So the new branch's milestones read in the order the work was done. The new
branch can be left as a parallel line or opened at once, a switch that checks out its
ledger and leaves the current branch's refs as they were. A branch created from the branch
chooser on a project left on a save, by a checkout outside Haute, starts at the same
anchoring milestone, so its Milestones list never shows the old ledger's saves as
milestones.

**Restoring a version.** Going back to an earlier version and carrying on is a Restore.
Restoring a milestone or save of the current working branch writes that version's
files back as one new save on its ledger: the analyst stays on the branch, no other ref
moves, and the saves since stay in the history. A Restore is undone by restoring the save
before it. Its target is any commit in the current branch's history: a milestone, a pending
save, or a save folded inside a milestone. A commit of another branch, or one outside both
lines, is refused. A Restore runs in this order:

1. It records everything on disk first, as a Commit's sweep does: modified tracked files
   and new files in the pipeline folder become one save, "Updated project files". So nothing
   the Restore then replaces is lost, and a file too large for version history refuses the
   Restore before anything is recorded. The project's own files that are new (above) are
   left out and stay on disk.
2. It writes the restore save into history, built from the target's tree with plumbing as a
   milestone is: one parent, the ledger tip, and a message the engine writes from the
   target's short SHA and subject. The ledger then advances under a compare-and-swap.
3. Only then does it write the files: changed files take the target's content, files deleted
   since come back, and files added since are removed. Untracked and ignored files and
   `.haute/` are left alone, and the caches are cleared afterwards.

Restoring the current version with nothing on disk to record answers that it is already this
version. A Restore needs a git identity, and refuses while a git operation is in progress. It
also refuses when an untracked or ignored file sits where the target has a file, naming the
file, rather than overwriting it. The ledger's advance is the restore's commit point: if
writing the files then fails, or the server stops, history already holds the restore, and
the clone reads as interrupted until Retry writes them.

**Recoverability.** Deleting a working pair does not destroy it. Each deletion is its own
trash entry, keyed by the branch name and the moment of deletion, so deleting a name, making
it again and deleting it again keeps both.
- **Before the refs go:** both tips are pinned under the entry in a non-head ref namespace,
  and a tombstone is recorded.
- **The refs themselves:** the working and ledger refs are removed in one ref transaction,
  so no crash leaves half a pair. Archiving and un-archiving move the pair in one
  transaction too.
- **Restoring:** the branch manager lists the 20 most recent deletions and restores any of
  them exactly, under another name when its own is taken.
- **What was confirmed:** a delete names the branch as its confirmation showed it, both tips
  and whether it was the current one, and is refused when the branch has since moved or
  become or stopped being the current one, so a confirmation shown before another page
  switched onto the branch never deletes the branch the project is on.
- **The cap:** when it rolls over, the oldest entry's pins go with its tombstone, since
  nothing could reach them any more.
- **A pair broken before that:** delete and archive once moved the two refs one at a time,
  so a crash between them could leave a save ledger without its working branch, or a
  working branch archived while its ledger was not. Readiness lists every such pair at
  startup, and Repair makes each whole: a half-done archive is finished, and a ledger
  without its working branch gets it back at the ledger's last milestone, the saves since
  then pending again for the next Commit. Create, undelete and restore refuse a name such a
  pair holds, so Repair is the way back to it.

Every action that moves a branch is a recorded operation (below), so a failure or a
stopped server leaves either the state before it, the state after it, or a record that
says where it stopped; never a pair half moved with nothing said. Archiving or deleting the active pair
detaches at the working branch's tip, its last milestone, rather than checking out another
branch: the analyst stays on the work they had committed. Its later saves stay with the
archived ledger or the trash entry, and the branch chooser opens at the next startup. Files
changed since the last save refuse an archive, and a delete unless it is confirmed: only a
confirmed delete discards them with the branch. The seed is an operation of its own,
taken before the branch pair's: it renames an unborn branch of any other name to `main`, appends protective
`.gitignore` entries, clears and rebuilds the index, and creates a permanent root commit before
pair creation begins. A failure after the seed has finished leaves those safe preparatory
changes behind, although it does not deliberately remove working-tree files. Because the
root commit is permanent, it never takes a Python
environment below the project's top level (a folder holding a venv's `pyvenv.cfg` or a conda
environment's `conda-meta`, whatever the folder is called), a first version of more than
1,000 files is refused, naming the folder most of them are in, and so is one holding a file
larger than version history takes (100 MiB, GitHub's limit), naming the file; both refuse
before anything is committed.

**Files another program holds open.** On Windows git cannot replace a file another program
holds open, such as a CSV open in Excel, and it does not always say so. A checkout still
exits 0: HEAD moves to the new branch while that file keeps the old version, which the next
Commit's sweep would record as a change. A fast-forward over a file it cannot replace exits 1
with the other files already written; over a file the remote deleted that it cannot remove,
it exits 0 with the branch moved and the file left on disk, untracked. A restore stops
part-way.

So every git command that rewrites the working tree runs through one fence. It compares the
tracked changes before and after, and reads the files git names as not replaced or not
removed; any of them means the tree is out of step with HEAD, and the command fails with the
files named. The operation it is a step of then puts everything back from its record (below)
and refuses: "<files> are open in another program, so Haute could not replace them. Close
them and try again." A file held so tightly git cannot even read it, as Excel holds an open
CSV, cannot be checked until it is closed, so the clone reads as interrupted until Retry.

**Open tabs and the branch.** Every open tab learns when the project changes branch, whoever
changed it: a switch in another tab, or a checkout in a terminal, which the server sees on
the git directory's HEAD although it may change no file. The tab reads its readiness again,
so its toolbar follows, and a project moved off its working branch opens the dialog that
asks whether to go back or adopt where it is. A save from a tab names the working branch the
tab shows, and is refused before anything is written, naming both, when the project records
another or is checked out on neither that branch nor its ledger; the unsaved work stays in
the tab. A save never checks out a branch the analyst left: its capture is made only from the
working branch or its ledger, as `haute ci update`'s is.

**Files changed outside Haute.** A file edited by hand, a rate changed in Excel, is on disk
as version history does not have it, and the editor's Save, which writes only what the canvas
and the form hold, never records it. So every operation that replaces the project's files (a
switch, opening a new branch, Catch up, Spin off a copy, archiving or deleting the branch the
project is on) is refused first while such a file is there, naming it, as is a file git does
not track where the destination has one. The editor offers the two things an analyst can
want, to record the files as one save on the branch or to put them back as version history
has them, and then asks for the operation again, which settles exactly those files first and
goes on. Recording before Catch up makes a save the remote lacks, so the catch-up then offers
Spin off a copy, which keeps it. Create & Move carries edits to the new branch as it always
has, and a confirmed delete discards them.

**Operations recorded before they start.** Every action that moves a branch, HEAD, a version
label or a deleted branch's pin is an operation of known steps: catching up, restoring a
version, choosing a branch, creating one in any of its ways, spinning off a copy, archiving,
deleting, bringing back, un-archiving and repairing a branch, a milestone and its hooks' run,
the first version, opening a stored project, and the editor's saves that write the project's
own files (Have CI make it, and Push bringing in the lock CI made). Before its first step the operation writes
what it is about to do to `.haute/operation.json`: each ref it touches and the commit it is
at after every step, where HEAD is, the working branch the clone records, the trash entries
it adds or removes, and the files it writes. It removes the record after its last step. A
save's one commit to the ledger, of files already on disk, is the only ref move outside an
operation, and the git commands that move a ref refuse to run outside one.

The record names the operation's commit point, the step after which it goes forward and not
back: a restore's ledger advance; a delete's transaction that pins and removes the pair, or
its checkout when a confirmed delete discards changes; an undelete's transaction that
rebuilds the pair; for every other operation its last step. A failure that is caught before that point
is put back from the record, to the commits it holds, before the call returns, and the result
is checked against them. A failure after it keeps what was done, and the record stays. A
record still there, at the next start or after an operation that could be neither put back
nor finished, is the interruption: readiness answers `interrupted`, naming the operation and
its files ("Restoring a version stopped part-way: rating/main.py and 2 more."), and every
other action that changes version history, a save's capture included, refuses until the
analyst chooses Retry; setting the git identity and the preferences go on as usual. Retry
reads where the refs are, finishes the operation from there or puts it back, writes the
files, and checks the result. It never overwrites a file that holds neither version the
operation knew, which someone changed after it stopped; it names the file instead. A file
the operation did not change, the analyst's own edits among them, is never named in the
record and never touched by a put-back. A recovery moves the refs back or on one recorded
step at a time, so one that itself stops leaves a state its record knows.

A fetch never adds a label to the clone: the remote's version labels are kept beside its
branches, and Catch up and Spin off add those on the line they bring as a recorded step, so
a colleague's labels show as they always have.

**Crash-safe clone state.** Every `.haute/*.json` write is staged to a sibling temporary
file and atomically replaced while holding the same per-repository mutation lock used by the
engine. Read-modify-write helpers keep that lock for the whole transaction, so concurrent
preference, fork, trash, and pushed-tip updates cannot lose one another and readers see a
complete old or new document, never torn JSON.

## Design rationale

- **Branch-pair model over a single branch.** A single working branch that receives every
  save directly would make "milestone" indistinguishable from "save" in the history, and
  would force every save to be a meaningful commit message. Splitting saves onto a ledger
  lets saves be cheap and automatic (an auto-generated message) while milestones stay
  deliberate and named, without losing either granularity.
- **Real merge commits via plumbing, not a working-tree merge.** Milestones are built with
  `commit-tree` plus a ref transaction rather than `git merge`, so there is no checkout, no
  index, and by construction no possibility of a merge conflict landing in front of the
  user — the tree is exactly the ledger's tree, unconditionally. When a version label is
  supplied, its annotated tag object is prepared first and the working ref plus tag ref are
  committed together.
- **Restore as a save, history before files; no detached move.** A detached checkout
  unlinks the branch, and the next Save's chooser offered the branch's latest save, which
  undid the restore. A ledger
  rewind would drop saves and collide with a published ledger. A save keeps every commit
  reachable and leaves the analyst on the branch. Recording the restore before writing the
  files means a file the operating system refuses to replace cannot leave a part-written
  tree that the next milestone's sweep would record as if it were the restore.
- **Intent recorded before the first step, not repair after a failure.** Putting things
  back only from code that catches a failure leaves no mark when nothing catches it, a
  server process that dies between two steps, and puts back to whatever the code had noted
  along the way: a branch's name, when git moved that branch and exited 0. A record written
  before the first step names the commits every ref should be at after each step, so the
  next start finds the stop, and both the caught failure and Retry read the refs as they are
  and act on commits, never on flags set after a step returned. One routine does both.
- **A save that writes its own files is an operation, made before any file changes.** Writing
  the files first and committing them after, with a put-back held in memory for a failure,
  leaves nothing behind when the server stops between the two: files half written, perhaps
  the setting on without the CI files that use it, and nothing for Retry (second branch
  review P04-2). The save is made first from version history's copy and the new files' content, so
  the commits hold both versions of every file; then the save history moves and the files are
  written from the save under a record, and recovery is Retry's, from those commits alone.
  Every path is named once, as git spells it, so a put-back cannot miss a file a folder's
  letter case hides. Its commit point is its last step, not the ledger's move as a restore's
  is: both writers promise that a file another program holds leaves every file as it was, so
  a failure writing the files is put back, while a stop after the save history moved is
  finished by Retry, since the refs say how far it got.
- **Never force, never auto-merge remotely.** The product's trust model is that a user's
  local work is never silently discarded or rewritten. Push refuses on divergence rather
  than forcing; fast-forward refuses on anything but a clean fast-forward; a remote rewrite
  is detected and reported distinctly from ordinary divergence (`_is_rewrite`) using a
  locally-recorded last-pushed SHA, because gc can prune the reflog that would otherwise
  answer "was this rewritten". Bringing in the default is the one merge Haute makes: on the
  analyst's own branch, after a Check that shows what comes in, with every conflict the
  analyst's choice. Two analysts' lines of one branch, and a branch and the default, come
  together through the host's pull requests.
- **Bring in as a three-parent milestone over a one-parent save.** Every reader of the pair
  rests on two facts: saves have one parent, and a merge on the ledger's first-parent chain is a
  milestone. A two-parent save (ledger tip and default) would break both, so repair's search for
  the ledger's last milestone, Create & Move's replay, the save listings and the ledger's
  ahead/behind counts would all change meaning. A two-parent milestone (last milestone and
  default) cannot keep the ledger: either the ledger keeps its tip, whose tree is not the
  milestone's, or it moves onto the milestone and its first-parent chain runs into the milestone
  spine. A squash, the merged files as a save with no default parent, keeps the pair simple but
  leaves git unaware of the merge: the next bring-in would merge from the old base again, raising
  conflicts already settled, and the host's pull request would show the teammates' changes as
  the analyst's. The milestone that holds the one save and the default's commit keeps both facts
  and records the merge.
- **`merge-tree`, not `git merge`.** A merge in the working tree leaves conflict markers in
  files, a `MERGE_HEAD` and a half-merged index in front of the analyst, and a server that stops
  mid-merge leaves them for git to explain. Merging in the object store, as milestones are built,
  keeps the project's files unchanged until the recorded operation writes the result, so a
  bring-in is a restore-shaped operation: put back whole before its commit point, finished by
  Retry after it.
- **The project's pipelines merged as one.** Pipelines share submodel modules, so merging them
  one at a time would let two pipelines choose different versions of one module, or one take a
  whole version that drops a module the other still uses. Merging them together resolves each
  module once and loads the result as a whole.
- **Node by node for pipelines.** A pipeline with conflict markers no longer loads, so the
  analyst could not resolve it in Haute; and a node's change spans its function in the `.py` and
  its config file, so git's file-by-file view splits one decision in two and raises conflicts
  where Haute's own generated parts (connections, imports, signatures) differ. The node, code and
  settings together, is the unit the analyst edits and the unit they choose. Choosing between
  whole versions of a node rather than editing one in the merge keeps the merge a choice; the
  analyst edits the merged pipeline afterwards as any other, before its next milestone.
- **Commit before bringing in.** A milestone is the analyst's named record. Folding saves made
  since the last milestone into a milestone named after the bring-in would hide them under a name
  the analyst did not write, so they commit their own milestone first, as git asks a commit
  before a merge.
- **No rebase.** Rebasing the branch onto the default rewrites saves and milestones that may
  already be published, which the never-force rule forbids, and repeats each conflict once per
  save.
- **Teammates' branches from tracking refs.** The list is the remote as the last fetch saw it, so
  opening the branch manager stays offline and free of credential prompts; Refresh is the one
  deliberate step that asks the remote, as Catch up is for the branch the analyst is on.
- **Only Sign in asks.** A credential helper's sign-in window, opened from the editor's
  server, opens behind the browser, and Push ended it at its deadline, so the analyst read
  "Could not refresh 'origin'" with no window in sight. This was observed on 29 November 2026
  with Azure Repos and Git Credential Manager. An askpass program inherited from VS Code's
  terminal waits on VS Code instead. So every other remote command fails within a second
  when the analyst must sign in, and names Sign in. Sign in is the one place that waits, says
  what it waits on and allows minutes for it. A helper may still renew a credential it holds
  without asking, on every command. The
  promise covers Git's own prompts and Git Credential Manager. A helper of another kind that
  asks by itself takes no setting Haute can give it, so only the deadline holds it.
- **Five minutes for each remote command.** Every read of a remote and every push has the same
  limit, five minutes for each git command. They had one, and on a company computer
  where git runs slowly a Push that was going through was ended at it
  and the analyst was told to check their credentials (31 December 2026). What the limit is
  for is a remote that hangs, and a Push holds the repository lock, so a save waits as long:
  the command that hangs ends the Push, but for the read of the remote's version labels,
  which a Push goes on without. A hosted project keeps one minute. It publishes by itself
  after a save, the next save waits for it, and no such computer is behind it.
- **Azure DevOps' pipelines are signed in to in the browser.** They took the Azure CLI's
  sign-in alone, and a company's computers may have no Azure CLI and no way to install it:
  the first Push from one landed, but could neither make the pipeline nor start the run that
  makes the package lock, and only told the analyst to install the Azure CLI (31 December
  2026). Haute signs in to the workbench's databases in the browser already, so the same
  library does it here, as the Azure CLI's own application, which is allowed wherever `az
  login` is. The library comes with Haute itself and not with an extra, since that first Push
  is made with nothing installed but `haute`. The Azure CLI's sign-in still serves whoever
  has it. The panel asks and Push never does, for the reasons above. Set aside: keeping the
  sign-in on disk, a credential to guard for the sake of one choice of account each time
  Haute starts; having Git Credential Manager ask for more than code, a setting of every
  repository on the computer; and signing in with the database's sign-in, which may be
  another account's.
- **Sign in names its window's parent.** Sign in's window opened where the analyst could not
  find it: observed on 30 November 2026 with Azure Repos and Git Credential Manager 2.9.0,
  Haute started from VS Code's terminal. Git Credential Manager parents its sign-in window
  to the console window of the terminal it was started from, and an editor's terminal keeps
  that window hidden. The sign-in window then has an owner nobody can see: Windows gives it
  no taskbar button, places it at the corner of the main screen and leaves it behind the
  browser. Git Credential Manager takes a parent given in `GCM_MODAL_PARENTHWND` before the
  console's, and Windows keeps a window above its owner, so Sign in gives it the window at
  the front, which is normally the browser the analyst has just pressed Sign in in. Set aside:
  finding the helper's window after it opens and forcing it to the front (Windows lets a
  background program take the front only by faking a key press, and the window would still
  have no taskbar button once another covered it), and saying on screen where to look (a
  window with no taskbar button is not found by being named).
- **The refusal is where a git command is built.** A remote command that could prompt, or
  wait without end, is refused by the builder every runner uses, so a new call cannot forget
  the prompt-free environment or its deadline. `haute impact`'s read of origin's release
  tags ran outside both and now runs inside them.
- **The access check on opening the panel.** Without it, an analyst learns that they must
  sign in only when a Push fails. The check is two advertisement reads that cannot prompt,
  so an offline or slow remote costs the panel nothing but the check's own answer.
- **The check asks the push service too.** A read proves nothing of a push. On a repository
  anyone may read, a check and a Sign in made of the read alone both passed without a
  credential, and the Push after them asked for a sign-in again. A dry run of a push asks
  where a host asks for the push's credential and sends nothing; a real push of a scratch
  branch would write to the remote and run its rules.
- **A 403 is said, not offered as a sign-in.** Git keeps a credential a 403 answered, so
  Sign in would open no window. The line goes and the answer is said once, with what to do
  about it in the docs.
- **Seed on `main`, refuse the rest at bootstrap.** Haute's GitHub and Azure DevOps CI
  publishes from `main`, so a
  default with any other name runs no release, and a remote's default cannot be renamed
  without a remote deletion. Choosing the name where Haute makes the first commit removes
  the mismatch for every new project. The bootstrap refusal covers repositories whose
  first commit Haute did not make, where renaming the analyst's branch is theirs to do.
- **The project's own files with every save, by name.** `haute init` relied on the seed to
  record its files, and a repository that already had a commit (the usual one, made on the
  host with a README) never seeds: its first pull request held the pipeline folder and
  nothing else, with no CI file to run. Three designs were set aside. Recording them at the
  first Commit while `haute.toml` was new: any save of that one file (a re-run of
  `haute init`) ended it with the tests and lock still untracked, and the saves made before
  that Commit lacked the files, so restoring one removed the project's settings. Recording
  them when the working branch is created: it reaches neither a branch adopted rather than
  created nor a file that appears later. Having `haute init` record them: a first run has
  no working branch to save on. Taking each file whenever it is new needs no record of
  completion to go wrong, and taking them in the save's own commit means no save lacks
  them: a save of their own made first would lack the save's files, and restoring it would
  remove the pipeline it was made beside. The rule that a new file outside the pipeline folder is never included was
  written for the analyst's data beside the pipeline, which these files are not. One list
  names them for `haute init`, the saves and the seed, read from the starter files init
  writes: `.gitattributes`, which a list kept by hand beside init lacked, was left out of
  every root commit until a test read what a real init writes.
- **One adopt operation.** Opening a teammate's branch and hosted storage's restore of a cloned
  project both turn remote-tracking refs into the clone's working pair, so they are one operation;
  two would drift in how they check the way, record the branch and add labels.
- **Bootstrap at explicit Push, not project setup.** The local root/default commit is an
  input to branch creation, but publishing it is a remote side effect. Folding an empty-
  remote bootstrap into the already-deliberate Push gives a new project a merge
  target without making `init`, `serve`, or branch selection depend on a remote, network,
  or credentials. Existing remote defaults are validation inputs, never implicit push
  targets, so this convenience cannot rewrite or advance an established shared branch.
- **Create-only lease is not a force update.** Bootstrap attaches an empty expected value to
  the default ref. It can never authorize replacing or advancing an existing default. If a
  concurrent writer creates the exact commit Haute intended, Git may treat that default as
  already up to date and safely publish the pair; a different commit loses the lease and
  nothing is published. All branch sources are the validated commit snapshots, the working
  and ledger destinations remain ordinary non-force updates, and the pair is atomic.
- **The default goes first, alone.** A repository's first push decides whether GitHub ever
  runs its workflows: one whose first push created several refs never triggers `push` or
  `pull_request` workflows, atomic or not, while one initialised with a single branch behaves
  normally (observed 27 October 2026). Publishing the default by itself before the pair keeps
  every new repository in the working state on every host. The price is one partial state,
  the default without the pair, which is an ordinary established remote: the next Push
  completes it, and the failure is reported in hand-written words instead of being hidden.
  Rolling the default back instead would need a remote deletion, which the never-force rule
  forbids.
- **Content-addressed caching.** Git's own objects are immutable once written, so any pure
  function of a full 40-hex commit SHA (merge-base, ancestry, first-parent spine, a
  commit's tree, its parents) is cached forever with no invalidation story — only ref-name
  lookups (which can move) stay uncached. This turns the panel's read-heavy endpoints
  (graph, milestones, branch manager) from O(branches × history) subprocess calls into
  O(1) after the first request.
- **Guardrails as a distinct error subtype, not just a message string.** `GitGuardrailError`
  is a subtype of `GitDomainError` specifically so the HTTP layer can map it to 403 instead
  of 400 without string-matching the message.
- **One repository mutation lock, not scattered operation locks.** Git's index, HEAD, refs,
  working tree, and Haute's clone-state files form one logical engine state. A reentrant
  per-repository lock lets compound operations call smaller mutators without deadlock while
  preventing two request threads from interleaving successful-looking partial transactions.
  The registry holds locks weakly, and the path-to-repository lookup cache is bounded, so a
  long-running multi-project server does not retain one permanent lock per path it has ever
  observed. Pipeline writers join this lock rather than relying on the project's save lock
  alone: the save lock orders writers among themselves, and only the repository lock orders
  them against Git, so a milestone can no longer capture a save's Python without the
  configuration it references.
- **Untracked per-clone state.** The working-branch association, preferences, fork map,
  trash, and last-pushed SHAs all live in `.haute/*.json`, deliberately outside git's own
  history — HEAD itself cannot answer "which working branch does this clone serve" once
  HEAD lives on the ledger, so a side-channel is unavoidable, and keeping it untracked
  means it never conflicts or gets committed by accident.

## Interactions

- **[server-api](../server-api/high-level.md)** hosts this component's routes
  (`routes/git.py`) under `/api/git/*`, converts its typed exceptions to HTTP responses,
  and defines the Pydantic request/response schemas this component returns directly (no
  intermediate DTO layer).
- **[frontend-git-ui](../frontend-git-ui/high-level.md)** is the sole consumer of every
  route this component exposes: the startup working-branch modal, the save/commit
  controls, the branch manager, the history/graph rail, and the push/remote surfaces.
- **[pipeline-config](../pipeline-config/high-level.md)** defines what a "save" actually
  commits (the pipeline's config files) and is the reason `commit_save` is pathspec-scoped
  rather than committing the whole index.
- **[workbench](../workbench/high-level.md)** saves its form folder's files through the same
  capture as the pipeline save (`capture_save_in_ledger` in the save route module), one
  more pathspec-scoped save on the ledger whose message names the tables and sheets it
  changed, and reports it in the editor through the same save-capture report; a
  milestone's sweep takes the form's tracked files and, the folder being in the pipeline
  folder, its new ones.
- **[codegen](../codegen/high-level.md)** and the parser: the node-by-node merge reads each
  pipeline version with the strict parser (`parse_pipeline_source`, over the version's files in
  a scratch folder, as `GET /show/{sha}` does) and writes the merged pipeline through codegen's
  module renderer with every node built from its chosen version's saved code and settings, the
  code-authority path a save takes for parts its editor did not edit, so a node's code is
  written byte for byte and only the generated parts are rendered.
- **[pipeline-config](../pipeline-config/high-level.md)** defines which files belong to a
  pipeline (its sidecar, its nodes' config files, its submodels), the unit the merge checks.
- `haute._gitignore_guard.ensure_gitignore_guards` is shared with the CLI initializer and
  asserted again by `set_working_branch`'s unborn-repo seed path, as defence-in-depth
  against a foreign `git init` repo that lacks haute's guard entries.

## Failure model

Every git-facing failure surfaces through a `GitError` subclass (`GitError` itself is a
subclass of the project-wide `HauteError`):

- **`GitError`** — raw subprocess stderr. Treated as unsafe to show a user (it can embed
  absolute paths, remote URLs, SSL errors, or credentials); the HTTP layer collapses it to
  a sanitized constant while the full text is retained in a structured log line.
- **`GitDomainError`** — a hand-authored, user-facing message (e.g. "Not a git repository",
  "Branch already exists", "No changes to save"). Never wraps raw stderr. Surfaces
  verbatim to the client as HTTP 400.
- **`GitGuardrailError`** — a `GitDomainError` subtype specifically for guardrail blocks
  (protected branch, already-archived, save ledger used as a working branch). Surfaces
  verbatim as HTTP 403.
- **`GitBlockedError`** — a `GitDomainError` subtype for a refusal whose cause the analyst
  can remove outside Haute, recognised from git's own message: a lock file another git
  program holds or one that stopped left behind (`.git/index.lock`), a folder git does not
  trust because another account owns it, a settings file with a damaged line, and a commit
  that could not be signed (recognised only of a command that commits). Its message names the cause and what to do (wait or delete the
  lock file; the `safe.directory` command git proposes; the file and the line; that the
  commit could not be signed), never git's own words. A probe that asks git a yes-or-no
  question raises it rather than reading it as "no", so an untrusted folder or damaged
  settings is never "not a git repository" or a missing identity: readiness answers
  `blocked`, with the cause, and no answer mentions `git init`. Any other git failure stays
  "Git refused this" under an incident.
- **`GitUnrecordedFilesError`** — a `GitDomainError` subtype for an operation that replaces the
  project's files refused over files off version history; it carries every file, and the
  HTTP layer answers 409 with them so the editor can offer to record them or put them back.
- **`GitTransactionError`** — a `GitDomainError` subtype used when an operation failed and
  its refs are where no step of its record leaves them, so it can be neither put back nor
  finished, or when the project's commit hooks left HEAD off the ledger. The record stays and
  readiness reads `interrupted`; its safe message tells the user to inspect the repository,
  and the original failure remains server-side.
- **A refusal while interrupted** — a `GitDomainError` naming the operation that stopped
  ("<operation> stopped part-way. Choose Retry first."), raised by every git action but Retry
  while `.haute/operation.json` is there.
- **`GitHistoryReadError`** — a `GitDomainError` subtype for a history git cannot read, a
  malformed archive, or a historical tree that cannot produce a pipeline graph. It is a
  failed read, never an empty successful list or graph.
- **`GitRemoteUnavailableError`** — a `GitDomainError` subtype for a deliberate remote read
  or push that could not reach the remote: a timeout, an authentication or network failure,
  or a transport that would not start. Its message names the remote and the remedy; git's
  stderr stays in the log. Hosted publishing retries it like any transport failure.
- **`GitSignInRequiredError`** — a `GitRemoteUnavailableError` subtype for a remote that needs
  the analyst to sign in to its host, carrying the remote and the host. The HTTP layer answers
  it with the code `sign_in_required`, so the editor offers Sign in without reading the
  message. Hosted publishing retries it as it does its parent.
- **`GitPendingSavesError`** — a `GitDomainError` subtype for a bring-in refused over saves
  since the last milestone. HTTP 409 `pending_saves` with its message, so the editor offers
  the milestone first and then checks again.
- **`GitMergeUnloadableError`** — a `GitDomainError` subtype for a Bring in whose merged
  pipeline does not load with the choices given. HTTP 400 with the loader's message, naming
  the pipeline and the node, so the analyst chooses the other version for it; nothing is
  recorded.
- **`GitFilesInUseError`** — a `GitDomainError` subtype carrying the files a tree-rewriting
  command could not write because another program holds them open. HTTP 400 with its
  message, which names at most five of them.

Two operations carry structured, machine-readable failure payloads instead of a plain
message, because the UI needs to *act* on the failure, not just display it:

- **`GitPushRejectedError`** (carries a `GitPushRejection`) — a non-fast-forward push,
  reported as HTTP 409 with per-leg divergence counts and whether the remote history was
  rewritten, so the UI can draw the actual fork.
- **`GitMilestoneForkError`** (carries a `GitMilestoneFork`) — a milestone that would fork
  the remote working branch, reported as HTTP 409 with the divergence state, so the UI can
  offer "commit anyway" as a deliberate override (`allow_fork`).

Anything outside these families (an unexpected exception in a route handler) is caught by a
route-level `except Exception` and turned into a generic HTTP 500 with the same sanitized
detail constant, logged with a stack trace.

This codebase prefers loud failure over silent fallbacks. Consistent with that: an
unreadable object never populates a cache (every cached helper raises rather than memoizing
a failure); a milestone list or a set of saves git cannot read is a `GitHistoryReadError`,
never an empty, successful branch; a save whose status check fails is an error, never "nothing
changed"; a `_wipe_volatile_artefacts` failure is logged but not fatal, because volatile
caches are reconstructable by definition; and no routine read starts a network operation.
Deliberate remote operations abort on a required refresh/inspection failure and never
degrade to an assumed-empty, assumed-related, or successfully-updated remote.

**Process-wide content-cache scope.** The content-addressed caches
(`_merge_base_cached`, `_is_ancestor_cached`, `_first_parent_spine_cached`,
`_commit_parents_cached`, `_graph_log_cached`, `_tree_of_cached`) are
`functools.lru_cache` module-level globals rather than per-request or
per-repository state. Including `str(cwd)` in each key disambiguates repositories and
worktrees served by one process; `_clear_content_caches()` supports test isolation and
repository-reset hygiene. Mutable ref-name lookups, including default-branch discovery, remain
deliberately uncached.
