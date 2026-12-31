# Frontend Git UI — High-Level Specification

## Purpose

Pricing analysts using Haute are not git-fluent, so the product never shows them a raw
git CLI. This component is the visual surface for the working-branch version-control model:
a persistent toolbar indicator, a slide-out panel with a branch manager and a save/milestone
history (drawn as a small commit-graph "rail"), and the handful of modals that gate
branch selection, milestone commits, divergence recovery, and remote pushes. Its job is to
make "save my work", "record a version", "go back", "try a parallel idea", and "share with
a remote" feel like ordinary product actions rather than version-control operations.

It is a pure consumer of [git-integration](../git-integration/high-level.md): every button
here calls one of that layer's HTTP endpoints and renders the guardrailed result. This
component owns no git logic of its own — only presentation, client-side layout of the graph
rail, optimistic/cached read paths, and the client-side undo/redo bookkeeping for a handful
of branch operations.

## Scope

In scope:
- The toolbar working-branch indicator (`BranchIndicator`) — the branch name, and the entry
  point into the panel.
- The Git side panel (`GitPanel`): pending save list, milestone list with
  expandable folded saves, the graph rail (lanes, spawn stubs, magnifiers), right-click
  context menus for forking/viewing/restoring/switching, and the fork-naming dialog.
- The branch manager (`BranchManager`), embedded in the panel: list/create/switch/archive/
  delete/restore of working branches, with their confirmation dialogs, and the teammates'
  branches each remote holds, with Refresh and Open; creating a branch from a remote's latest
  default.
- `BringInDialog`: bringing a remote's latest default into the working branch, with what comes
  in and the analyst's choice for each conflict.
- The five git modals: `WorkingBranchModal` (branch selection at startup / save-gate),
  `MilestoneCommitModal` (commit a milestone, including the fork-warning override),
  `DivergenceModal` (recover when the recorded working branch and HEAD disagree),
  `RestoreConfirmModal` (the save/discard/confirm prompt before a restore — see
  Behaviour), and the
  push surface `RemotePushControl` (remote selection, ahead/behind, explicit publication
  including empty-remote default-branch bootstrap, fast-forward catch-up, the non-fast-
  forward rejection recovery flow, and the Bring in <default> button).
- `CommitBreadcrumb`, the small version-relative label used on comparison canvases.
- Client-side state for this surface: `useGitStore` (readiness plus retryable load errors,
  shared branch metadata, modal routing, peek/compare/restore targets, refresh nonces) and the
  session-lived read caches in `gitPanelCache.ts`.
- Pure layout of the graph rail from the graph-topology payload (`panels/gitgraph/`).

Out of scope (owned by neighbouring components):
- All git mutation and guardrail logic (branch create/save/commit/fork/archive/delete,
  protected-branch enforcement, push/fetch, error taxonomy) — see
  [git-integration](../git-integration/high-level.md).
- `frontend/src/api/client.ts` and `ApiError` are owned by
  [frontend-shared](../frontend-shared/high-level.md). The Git request/response wire
  contract is owned by [git-integration](../git-integration/high-level.md). Backend HTTP
  routing and status behaviour are owned by [server-api](../server-api/high-level.md).
- Shared chrome this component builds on but does not own: `PanelShell`, `ModalShell`,
  `Tooltip`, toast notifications — see
  [frontend-shared](../frontend-shared/high-level.md).
- The canvas-side comparison view that `openComparison` drives (the dual-
  canvas overlay itself, diffing, and the historic↔current delta rendering beyond
  `CommitBreadcrumb`'s `ComparisonDelta`) — owned by the graph-canvas surface, see
  [frontend-graph-canvas](../frontend-graph-canvas/high-level.md).
- The websocket sync that lands a branch switch on the canvas after `setWorkingBranch`
  resolves.
- Any hosting-provider control plane used to select a repository-level default branch;
  this UI reports git-ref publication only and does not claim to reconfigure GitHub,
  GitLab, or another remote host.

## Behaviour

**Toolbar indicator.** While the first readiness request is in flight it shows a quiet
checking state. A transport/server failure produces a visible "Git unavailable" state with
the backend detail and a Retry action; it is not confused with a project that has no
repository. When the compact toolbar truncates the detail, the complete diagnostic remains
available in a tooltip on hover over the error or keyboard focus on Retry, and describes
the Retry button for assistive technology. Successful responses render distinct labels and
remediation for no repository, unset working branch, invalid state, attached divergence,
and a detached HEAD, which reads "Viewing an earlier version". An interrupted clone, one whose git operation
stopped part-way, reads "Unfinished", with the operation and its files in its tooltip and a
Retry that asks the server to finish the operation or put it back. A repository git refuses
to work in, a folder it does not trust or settings it cannot read, reads "Git refused", with
the cause and what to do in its tooltip, and never offers `git init`; startup opens no chooser
for it, Save still writes to disk (its capture warning gives the same cause), and Commit
toasts the cause. Every git
action that can rewrite the files (restore, switch, branch creation, archive, delete, catch
up, spin off, the undo of a branch operation, Have CI make it, and a Push, whose take-in of
CI's lock writes the lock files) reads the readiness again when it fails,
so an interruption shows at once. After a git action succeeds, the readiness is read with a request issued after it (`loadStatus({ refresh: true })`), never by joining a read already under way, which may describe the project before the action. Startup opens no chooser for an interrupted clone, and neither do Save and Commit: each refuses with a toast naming what stopped, from readiness's line, and asking for Retry in the toolbar first ("<line> Choose Retry in the toolbar before saving."), since a save then would record the files as the operation left them. A ready state shows the working branch name
alone; clicking it opens the panel on the current branch. The indicator carries no save
SHA — the commit code belongs to the history panel, which shows it in context.

**Panel — save history.** The panel shows, top to bottom: the remote push control, the
branch manager, an optional "peeking another branch" banner, the pending saves in a
highlighted box headed "Saves since the last milestone (n)", then the milestone list. Every milestone can be expanded to
reveal the individual saves folded into it. Milestones and saves each carry: a version
label or "init" tag, message, short SHA with a tooltip, a relative time, a view (read-only
compare) affordance, and — when a branch was spawned from that exact point — clickable
branch chips ("fork links") back to the spawned branch. The relative time follows the rule
every panel shares: "just now" under a minute, then whole minutes, hours and days ago
("5m ago", "3h ago", "2d ago") below a week, then the day and month, with the year when it
is not this year; `CommitBreadcrumb` reads its time the same way.

On the user's own (non-peeked) branch every row also carries "Start a branch from this
version", and every row except the current version carries "Restore this version". The
current version is the newest pending save, or with none pending the newest milestone and
the newest save folded into it. Start a branch opens a naming step, creates the branch at
that version and opens it.

Right-clicking any row opens a context menu with "View side-by-side". On the user's own
branch it also offers:
- "Restore this version", except on the current version;
- "Start a branch from this version";
- "New branch from here, stay on this branch";
- on the branch tip only, "Move the later saves to a new branch", which winds this branch
  back to the chosen point.

**Graph rail.** When the whole-forest graph topology loads successfully, each row in the
history additionally draws a small rail: a coloured lane for the viewed branch and its
ancestor chain, dots for milestones and saves, a dotted "siding" alongside an expanded
milestone's folded saves, and short curved "spawn stubs" for branches that fork off the
visible history without owning their own lane. A magnifier toggle sits beside any
milestone that folds saves. A header strip above the list shows one clickable chip per
branch departing the visible spine, plus an overflow count for departures whose anchor
falls outside the loaded window. The rail is chrome: if the graph fetch fails, the panel
still renders the row list without it, silently.

**Branch manager.** Lists the current branch in its own box, other live branches, then
archived branches, then the 20 most recent deletions, collapsed until opened. Each deletion
carries a Restore, and a name box when its name is taken again, including by a ledger the
list doesn't show (the server's refusal opens it). The manager has a "Create" / "Create & Move" split
control, whose menu also lists, for each remote the project has, "Create from <remote>'s
default branch": the new branch starts where that remote's default branch is now and is
opened, the way to the next change once a pull request has merged. It is opened as a
switch is, in the app, with no page reload: it asks about unsaved edits first, the
checkout lands on the canvas through live sync, and since reading the remote takes time,
what is dropped is what was chosen over when it was asked, so an edit made while it ran
keeps every unsaved edit. The request carries no browser deadline, as Catch up's does not:
the server bounds the fetch. Files changed outside Haute are asked about as for every
operation that replaces the files. The remotes are read when the menu opens; a read that
fails lists none. Peeking (viewing
another branch's history) never switches the working branch; switching, archiving,
deleting, and restoring do, each behind role-appropriate confirmation (switch has a
persistable "don't ask again", and a preference that cannot be saved is reported in an
error toast while the switch goes ahead; archiving the current branch with files changed on
disk outside Haute asks to record them or put them back, as every operation that replaces the
files does).
An open tab follows the project's branch when another tab or a terminal moves it: the
server says so over live sync, and the tab reads its readiness again, so the toolbar shows
the new branch and a project moved off its working branch opens its dialog without a reload.
A save from a tab that has not heard yet is refused naming both branches, the edits kept.
A switch, opening a new branch, Catch up, Spin off a copy or an archive refused over files
changed outside Haute (a CSV saved in Excel, or a file copied in where the destination has
one) asks, naming the files, whether to record them as a save or put them back as version
history has them, and then goes on; Cancel leaves the refusal shown. Delete always confirms. A delete keeps the branch in the trash, so the dialog says it goes
to Deleted and can be restored from there, with its saves not yet in a milestone when it
has some, and names the one thing it loses: on the current branch, the project's changes
since the last save, which the delete discards. The delete names the branch as the dialog
showed it, its two tips and whether it was the current one, so a branch another page has
switched onto or saved to since is not deleted: the refusal says what changed ("'<branch>'
changed since you chose to delete it: the project is on it now. Look again, then retry."),
the dialog closes and the manager lists the branch as it now is. A row's badges read "not saved" (project
files changed since the last save) and "saves to commit" (saves not yet in a milestone). A switch or Create & Move that would replace
unsaved edits, in the canvas or the workbench's form, always requires Cancel, Discard, or
Save first; the persisted
preference to skip clean switch confirmation never bypasses this dirty-work guard.
Current-branch archive and delete
use the same guard before their mutation/reload path, including when the branch also has
saved work awaiting a milestone. Save first must complete successfully before the Git
mutation starts, and a Cancel while it saves drops the mutation.

An in-app switch reloads no page. The server publishes the new branch's documents and form
once the switch has answered. When the analyst chose Discard, the switch drops the canvas's
edits and asks for the document again only after it succeeds, so a failed switch keeps them.
What it drops is what was chosen over when it was asked: an edit made on the canvas or in the
form while the switch ran keeps every unsaved edit, and the new branch's documents wait behind
the sync banner, as for Catch up below.

The toolbar's Undo or Redo of a switch is a switch too, and asks the same question about
unsaved edits before it checks out the other branch. The git panel may be closed, so the
page's question dialog asks it: "Switch back to <branch>?" (Undo) or "Switch to <branch>?"
(Redo), with Cancel, Save first and Discard. Cancel leaves the entry on the toolbar's undo
stack to try again; Save first saves the edits on the branch being left and asks again if
the save fails; Discard drops them once the switch has succeeded, as an in-panel switch does.

Known gap: the startup chooser adopting an existing branch from an unset project also
checks out that branch's files, and a Save queued behind it meets them.

**Teammates' branches.** Below the archived branches, in a project with a remote, the manager
lists the branches each remote holds that the project does not, under the remote's name: each row the branch name and
who saved it last and when, as the history's rows read time, with **Open**. The list is the
one the last fetch left, read with the branch list, so opening the panel never touches the
network; **Refresh** on the section's header fetches every remote, toasts a remote it could
not reach with the server's message, and shows the lists it read. Open is a switch: it passes
the same unsaved-edits guard and, for files changed outside Haute, the same record-or-put-back
question, then opens the branch as a switch does, with no page reload. A refusal (the name now
a branch here, the branch gone from the remote) toasts and reads the list again. The branch
chooser lists the same branches under their remote beside the project's own, so a fresh clone
opens a teammate's branch at startup.

**Bringing in the latest default.** The remote control's **Bring in <default>** opens
`BringInDialog` for the selected remote. It first asks the server to check: while it fetches
and works the merge out the dialog shows that it is checking. The check's answer is one of:
- the branch already has the latest default: said, with nothing to bring in;
- saves since the last milestone: the dialog closes and the milestone dialog opens, and once
  the milestone is committed the check runs again;
- a refusal (catch up first, spin off a copy first, no shared history, git too old): said in
  the dialog;
- what comes in: the default's milestones listed newest first (subject, who, when), then the
  conflicts.

Conflicts are grouped by the module file they are in (a pipeline, or a submodel shared by
several), then the other files. Each reads by what it is, with **Yours** and **<default>** to
choose between: a node conflict as the node's name; a module conflict as the file's module code;
an interface conflict as the submodel's inputs and outputs; a submodel or pipeline conflict as
the submodel or the pipeline, kept or deleted; a file conflict as its files' paths. Each conflict opens to show both versions
side by side: a node's code and settings, the module code, the interface, or each file's text (a
file shown as text only when the server sent it; otherwise its name and whether that side
changed, added or deleted it). When the pipelines were merged node by node, **Keep all your
pipelines** and **Take all of <default>'s pipelines** settle every pipeline conflict at once; when
the merge left no conflict of any kind but would not load, the dialog shows the server's message
and these two are the choice to make. **Bring in** stays disabled until every conflict has a choice, and, when the
Check said the merged pipelines would not load, until one of the two is chosen. It
then passes the unsaved-edits guard ("Save them before bringing in <default>?") and the record-
or-put-back question as Catch up does, and on success closes the dialog, toasts "Brought in the
latest <default>", drops the edits chosen over, and reads the readiness, the branch list and
the history again; the merged files arrive on the canvas over live sync. A merged pipeline that
would not load keeps the dialog open with the server's message beside the pipeline, so the
analyst chooses again; a branch that changed since the check runs the check again; and a Bring
in refused over saves since the last milestone (Save first, or recording files changed outside
Haute, made one) closes the dialog for the milestone dialog, as the Check's refusal does.

**Broken branches.** A branch a crash left in two parts (the readiness's `broken_pairs`,
[git-integration](../git-integration/high-level.md)) reads as "Branch '<name>' is missing,
though its saves are kept." or "Archiving '<name>' stopped part way: its saves were not
archived with it.", each with a Repair. The branch manager lists them above the branches,
and so does the branch chooser when it opens at startup. When startup opens no chooser
(the project is ready, interrupted or divergent), each is reported in an error toast,
which stays until dismissed, with its Repair. Repair toasts its outcome and reads the
readiness, the branch list and the history again. A Repair in the chooser that leaves the
project ready answers the chooser as choosing a branch does, running the save or commit it
was opened for.

**Modals.** `WorkingBranchModal` gates first use (and any save attempted with no working
branch set): choose among eligible branches or create one, optionally set git identity
inline. Startup opens it when the project is unset, invalid or detached. On an invalid
project it lists every reason the readiness gives, one per line, not only the first.

On a detached project, left on an earlier version by a checkout outside Haute:
- it starts on "Create new branch…";
- it says "Choosing an existing branch opens its latest save; the version open now is kept
  only by a new branch.";
- the branch it creates starts at that version, as an anchoring milestone when the version
  is a save. `MilestoneCommitModal` records a message (required, at most 500 characters with
visible validation when exceeded) and version label (optional) against the accumulated
ledger saves. Under the label box one line names the current version, the highest numbered
label taken (`getVersionLabels`: an optional `v` and up to three dot-separated numbers; labels
of other shapes are neither shown nor counted), as it is written, and the date and time it was
made, in the browser's locale and time zone: "Current version: 2.0 · 25 Nov 2026, 10:00", its
milestone's message on hover. There is no line when no label is numbered. **Major**, **Minor** and
**Patch** fill the box with one past the current version, keeping its `v` and its number of
parts where the size allows: from 2.0 they give 3.0, 2.1 and 2.0.1; from 2.0.1, 3.0.0, 2.1.0
and 2.0.2; with no numbered label, 1.0, 0.1 and 0.0.1. The button whose label is in the box
shows pressed. The line and the buttons wait for the labels, and a read that fails is said in
a toast and leaves the box to be typed in; Commit is never held by it. A typed label that is taken is refused by the server, as before; a 409 from the server surfaces a "committing now
would fork the remote" warning with an explicit "commit anyway" override rather than a
dead-end error. A commit whose pre-commit hook left ruff unchecked (`checks_left_to_ci`,
[git integration](../git-integration/high-level.md)) is announced by a warning that stays
until dismissed, in place of the success toast: "Committed milestone <short sha>. uv wasn't
found on this computer, so ruff didn't check this commit. Check it where uv is installed,
such as CI, before merging." `DivergenceModal` appears when the recorded working branch and the actual
HEAD disagree (the repo was moved outside Haute) and offers three resolutions: return to
the recorded branch, adopt the current one (only if attached and eligible), or defer to the
branch manager. A detached HEAD reads "Viewing an earlier version", never a branch called
`HEAD`; Haute leaves HEAD detached only after archiving or deleting the current branch, at
its last milestone, so otherwise it comes from a checkout outside Haute.

**Words.** The git UI's visible text uses the analyst's words: version, save, milestone,
branch and project. It never shows "detached", "repo", "ledger", "fold" or "hexadecimal",
and a save's short SHA is its "commit code". How versions work is explained in the
guide `docs/building-models/versions.md`, not on screen.

`RestoreConfirmModal` gates every restore (`GitPanel`'s row button and row menu item):
- The title is "Restore <label>?" and the line below it reads "Your branch carries on from
  this version. The saves since then stay in the history."
- On a clean project it is a single confirm, "Restore this version".
- When the canvas or the workbench's form has unsaved edits, it forces an explicit choice:
  "Save & restore" saves them onto the current branch first, "Discard & restore" drops
  them. A restore rewrites the files, and in-memory-only edits, which never reached disk,
  would otherwise be lost silently.
- Once a restore starts, the modal ignores Cancel, Escape and backdrop dismissal until the
  asynchronous operation settles.

After a restore succeeds the page reloads, and a toast then reads "Restored <label> as a
new save." Until then a failed save or a failed restore toasts and closes the modal. The
toolbar's undo records no restore, because the reload clears its stacks. Restoring the save
before undoes it.

**Remote push.** `RemotePushControl` requires a deliberate remote selection (no default
push target unless exactly one remote exists), shows the working branch's and save-ledger's
last-known ahead/behind/diverged state per remote, and warns (overridably) before pushing
out-of-version saves. Merely opening or refreshing the panel never fetches. Nothing remote
is triggered by project initialization, server startup, working-branch creation, or a list
request; Push, Catch up, and Spin off a copy are the deliberate freshness/network boundaries.
The one exception is the access check described below, a prompt-free read of the selected
remote that fetches nothing.
An initial remote-listing failure is shown as an error, not as "No remotes configured"; a
failed refresh retains the last good remote list and cannot hide an already-open push
rejection modal.

The Push tooltip says: "Push your branch and save history. If the remote is empty, Haute
also publishes the default branch as your merge target." It opens above the button: the
pointer is still there once a Push has ended, and what the Push brings up, a **Sign in**
among it, is below. When that explicit push reports
`bootstrapped_default=true`, success is surfaced with the distinct toast `Published
<default_branch> and your branch history to <remote>`. Otherwise the ordinary pushed-
branch-count toast remains. On a non-fast-forward rejection the control shows an honest
recovery modal: fast-forward catch-up when the fork is behind-only, or "spin off a copy"
(never a local merge) when it has genuinely diverged. The modal's actions act on the remote
that refused the push, the one it names, even if the dropdown has moved to another remote
since; the standalone Catch up acts on the remote selected when it is clicked. While a
push, a catch-up or a spin-off runs, neither Push nor Catch up can start.

Catch up and Spin off a copy rewrite the project's files from the remote, so, like a
switch, both pass the dirty-project guard: with unsaved edits in the canvas or the
workbench's form, the standalone Catch up button and the rejection dialog's actions first
ask "Save them before catching up?" or "Save them before spinning off a copy?", naming the
remote whose files replace the project's (the question sits inside the rejection dialog
when that is open, and closing the dialog drops it; on the control's row, selecting another
remote drops it). Cancel sends nothing, Discard goes
ahead, and Save first goes ahead only once the save has succeeded. Once either succeeds,
the edits chosen over are dropped as after a switch, and the readiness, the branch list
and the history are read again. What is dropped is what was chosen over when the button was
pressed: an edit made on the canvas or in the form while the request ran is kept, unsaved, with
any text still being typed when it answers, and the remote's files wait behind the sync banner
as any change on disk under unsaved edits does. A canvas as saved takes the remote's document
whenever it arrives, before the answer or after, as it takes any change on disk, and the form
edits chosen over are still dropped. A catch-up that brought only version labels (one a colleague
published for a milestone already here) wrote no file: its toast names them, "Caught up -
added version label 2.0 from <remote>", the edits on the canvas stay, and the history is
read again to show them.

A Push to a GitHub repository also reports the deploy's secrets there
([cli](../cli/high-level.md)). When the Push set some, a success toast says `Set <n> deploy
secret(s) on <repository> from .env`; when a first publication could not set them, or could
not read the repository's secrets, a warning toast gives the reason. While the repository
lacks any, the control shows `<n> deploy secret(s) missing on GitHub`, naming them in its
tooltip, beside a **Set from .env** button that sets the missing ones and toasts the outcome.
The line goes once they are set, or when a later Push for that remote reports none missing,
and shows only while that remote is selected. A later Push that cannot read the secrets says
nothing: the secrets may be managed by someone without the editor.

A Push to an Azure Repos repository also reports whether its pull requests are checked
([cli](../cli/high-level.md)). When the Push made the policy that checks them, a success
toast says `Pull requests are now checked on <repository>`. While the repository lacks the
pipeline or the policy, the control shows `Pull requests not checked on Azure DevOps`, and
when the Push could not read Azure DevOps, `Pull request checks not confirmed on Azure
DevOps`, each with the reason in its tooltip. Neither is a toast: a repository whose checks
someone else manages, or has turned off, would warn on every Push. The line never stays
silent, though, because an unchecked pull request fails nothing and is otherwise found only
by noticing. It goes when a later Push for that remote finds both, and shows only while that
remote is selected.

**Signing in to the remote.** When the control shows a selected remote (on opening the panel,
and whenever the selection changes), it checks that remote's access once
([git-integration](../git-integration/high-level.md)). Until the check answers, and after it
answers that the remote is reachable or that it could not be reached, the control shows nothing
more: an offline remote is said by the action that needs it. When the check answers that the
analyst must sign in, the control shows `Not signed in to <host>` beside a **Sign in** button.
A Push, a Catch up or a Spin off a copy that fails with `sign_in_required` shows the same line
for that remote, beside its error toast. Bring in's dialog shows its own refusal. The line shows only while that remote is selected.

**Sign in** asks the server to sign in to the remote, and the line says `Finish signing in in
the window that opened` while it waits. On Windows the server opens Git Credential Manager's
window over the browser ([git-integration](../git-integration/high-level.md)); another
helper's window can still open behind it, which is why the line names it. Once the remote
answers, the line goes and a success toast says
`Signed in to <host>`. When the server adds that the host refused permission to push, the
line still goes, since signing in again would change nothing, and a warning toast says the
server's words in place of the success. A sign-in that did not finish keeps the line and
toasts the server's message, which names the terminal command for a helper with no window.
A remote that could not be reached, for its read or for a push, toasts the server's words as
an error and shows no line, since there is nothing to sign in to. While a sign-in runs,
Sign in cannot start again; Push, Catch up and Bring in can, and answer for themselves.

**Signing in to Azure DevOps' pipelines.** What a Push does on Azure DevOps beside git, making
the pipeline and its pull request policy and starting CI's Package lock run, takes the
analyst's own sign-in, which the one above is not
([git-integration](../git-integration/high-level.md)). While the server lists a remote as
needing one, the control shows `Not signed in to Azure DevOps pipelines` beside a **Sign in**
button as soon as that remote is selected, so an analyst who signs in first pushes once. It
gives way to the line for signing in to the remote itself, without which there is no Push.

This **Sign in** has the server open Microsoft's page in the browser, and the line says
`Finish signing in in the browser` while the server waits. The button stays pressable
meanwhile, since nothing tells Haute that the page was closed: pressed again it opens a new
page, and nothing is said of the earlier one. The second click of a double click is no press
of its own. Once signed in the line goes, and a success toast says `Signed in to Azure DevOps
pipelines. Your next Push uses it.`: nothing is pushed by itself. A sign-in that was not made
or not kept keeps the line and toasts `Couldn't sign in:` with the reason. Push, Catch up and
Bring in work meanwhile.

**Invariants.**
- A plain save never changes the panel's selection; a milestone commit does (selects the
  new milestone), but only when viewing the current branch's own history.
- Peeking a branch never mutates working-tree state; only "switch" (branch manager /
  lane context menu, and the toolbar's undo or redo of one), opening a teammate's branch,
  "Start a branch from this version", "Create from <remote>'s default branch" and Create & Move
  perform a real checkout, and only "restore this version", Catch up, Spin off a copy and
  Bring in rewrite the files on the current branch. Each of them asks
  first when the canvas or the workbench's form holds unsaved edits.
- The rail's row list and the graph payload are fetched independently and may transiently
  disagree; the rail withholds rendering rather than mislabel rows during that window
  (see Failure model).
- Right-clicking any history row always calls `preventDefault` — the browser's native
  context menu never appears over the panel. An open menu, or the fork-naming step, sits
  over a full-window backdrop: a click on it closes the menu, and so does a right-click,
  which also calls `preventDefault`.

## Design rationale

**Rail is derived, not fetched pre-shaped.** The graph endpoint returns raw ancestry
(branches, fork points, tip SHAs) rather than a pre-laid-out rail, and `computeGitGraphLayout`
does the lane/slot/dot assignment client-side (see
[low-level.md](low-level.md#control-flow)). This keeps the server oblivious to panel
presentation and lets the same payload serve any future row ordering without a new
endpoint.

**Session cache, not a persistent one.** `gitPanelCache.ts` exists purely because the panel
is conditionally mounted — every open would otherwise re-run four fetches behind a loading
flash. It is deliberately permissive (module-level, no invalidation beyond LRU eviction and
sha-content-addressing) because `GitPanel` always revalidates after hydrating from it and a
byte-identical revalidate is a no-op; staleness is bounded to one round trip. Nothing here
is durable across a page reload — that would risk showing branch state from before an
external change.

**Two refresh-triggering nonces (`historyNonce` vs `commitNonce`), not one.** A background
save must not disturb what the user is looking at; a milestone commit is a deliberate
action whose result the user wants to see. Both refetch identically but only the latter
drives a selection, so they're kept as separate store fields rather than one refresh
signal with a flag.

**One shared branch-list load.** `useGitStore` owns branch metadata and de-duplicates an
in-flight request. `GitPanel` derives fork chips from that shared result and `BranchManager`
renders it; they do not independently call the same endpoint. A mutation or save/commit
event schedules one branch-list refresh and one history refresh, not a refetch chain from
each mounted consumer.

**One Git error-message policy.** Git UI actions use a shared formatter that prefers a
human-readable string `ApiError.detail`, then ordinary `Error.message`, then a stable
fallback. A serialized structured detail is reserved for the dedicated rejection parsers;
if it does not match one of those contracts, the formatter uses the plain error message
instead of displaying raw JSON. Consequently protected-branch, duplicate-label, ledger,
and dirty-state messages authored by the backend survive every relevant toast and inline
banner.

**One menu, one guard, one clock.** The panel's right-click menus (row, rail dot, rail
lane) and the branch manager's row menu are one primitive (`BackdropMenu`), whose backdrop
the fork-naming step uses too; the panel and the branch manager guard unsaved edits through
one hook (`useDirtyNavigation`); and every relative time in the app comes from one function
(`utils/relativeTime.ts`, owned by [frontend-shared](../frontend-shared/low-level.md)). A
copy could drift in its dismissal, its Save-first sequence or its wording, so none is kept.

**Peek is separate from working-branch state.** `peekBranch` lives in `useGitStore` (not
component state) specifically so the toolbar indicator can return the panel to "current"
without the panel being mounted — a component-local peek couldn't survive the panel being
closed and reopened mid-peek.

**Generation-guarded refresh, not request cancellation.** Concurrent refreshes (a peek
followed immediately by a switch, for instance) are common given how many triggers call
`refresh()`. Rather than aborting in-flight fetches, each refresh stamps a monotonic
generation counter and any response that lands after a newer refresh started is discarded
un-applied — simpler than plumbing `AbortController` through every call site, at the cost
of a wasted network round-trip on the superseded request.

**Fork/push rejections get dedicated recovery UI, not generic error toasts.** Both
`MilestoneCommitModal`'s 409 and `RemotePushControl`'s non-fast-forward 409 carry
structured per-leg divergence data from the server; the UI parses it and offers the exact
next action (commit-anyway, catch-up, spin-off-a-copy) rather than leaving the user at a
dead end. A parse failure (unexpected body shape) falls back to a plain toast rather than
crashing the modal.

**One merge, asked for and shown first.** Every divergence-recovery path (branch-away,
spin-off-a-copy, catch-up) either fast-forwards or forks off a new branch. The one merge is
Bring in, which the analyst starts, which shows what comes in and every conflict before
anything changes, and which records nothing until each conflict has a choice. Combining two
analysts' lines of one branch, and a branch with the default, is the host's pull request.

**Choices between whole versions.** A conflict is settled by choosing a version of the node,
the module code or the file, not by editing in the dialog: the analyst edits the merged
pipeline afterwards in the editor they already use, before its next milestone, so the dialog
needs no editor of its own and stays in a lazy chunk.

**Sign in is offered, never started.** A sign-in window the server opens unasked is one the
analyst is not looking for, which is how a Push ended in "Could not refresh 'origin'" with a
window still open behind the browser. So the panel only checks access, with a check that
cannot prompt, and the analyst starts the sign-in, with the control saying what it waits on.

**Bootstrap uses the existing explicit Push.** A separate automatic onboarding push would
make `init`, `serve`, or branch selection depend on remote availability and credentials.
Using the already-deliberate Push action keeps the remote boundary understandable while the
response metadata lets the UI explain the one extra ref published only for a genuinely
empty remote. The UI reads `default_branch`; it never hardcodes `main`.

## Interactions

- Depends on [git-integration](../git-integration/high-level.md) for every Git read and
  mutation and for the Git request/response wire contract consumed by the git-prefixed
  functions and `Git*` types.
- Depends on [frontend-shared](../frontend-shared/high-level.md), which owns
  `frontend/src/api/client.ts` and `ApiError`, for transport and 409 error delivery.
- Depends on [server-api](../server-api/high-level.md) for backend HTTP routing and status
  behaviour, not for ownership of the frontend transport.
- Depends on shared chrome — see [frontend-shared](../frontend-shared/high-level.md):
  `PanelShell` (the sliding panel frame), `ModalShell` (modal frame/backdrop/focus),
  `Tooltip`, `ConfigCheckbox`, the toast store (`useToastStore`), and the page's question
  (`useQuestionStore`, drawn by `QuestionDialog`), which asks the toolbar undo's and redo's
  unsaved-edits question for a switch.
- Depends on `useGraphStore` (owned by
  [frontend-graph-canvas](../frontend-graph-canvas/high-level.md)) for `pushVcEntry` —
  recording branch switch/archive/restore/delete as undoable history entries
  (`frontend/src/utils/vcHistory.ts`) — and for `RestoreConfirmModal`'s read of the `dirty`
  flag, which decides whether the prompt forces a save/discard choice or offers a single
  plain confirm.
- Depends on `useUIStore` for the panel's open/closed chrome state (`gitOpen`).
- `useGitStore.openComparison` is consumed by
  [frontend-graph-canvas](../frontend-graph-canvas/high-level.md) to drive the read-only
  comparison overlay; this component only sets the target, it does not render the
  comparison itself. `useGitStore.requestRestore`/`restoreTarget`, by contrast, drives this
  component's own `RestoreConfirmModal` — rendered directly by `App.tsx` alongside the other
  git modals, not by the graph canvas.
- `CommitBreadcrumb` is rendered by the comparison canvas top bar, sourced from a
  git-integration commit-context endpoint.

## Failure model

This codebase prefers loud failure over silent fallbacks; within that, this component
draws a hard line between **history/chrome reads**, which degrade silently because they
are not the user's data, and **mutations**, which always surface an error.

- **Readiness load (`loadStatus`)** distinguishes a successful `no-repository` response
  from transport/server failure. The latter records a visible, retryable error while
  retaining any previous successful status; Retry is always a user action. Pipeline Save
  remains available without a repository, while Git Commit remains unavailable.
- **History reads** (`getMilestones`, `getPendingSaves`) on the
  panel's main `refresh()` path show an error toast on failure — this is the user's saved
  work, so a failure is not silent — but a *superseded* refresh's failure is dropped
  without a toast (the newer refresh owns reporting). The failure also stays in the panel:
  with no history rows on screen, the panel shows the error and a Retry in place of "No
  milestones yet", so after the toast fades a transport failure never reads as a branch
  with no milestones. The next refresh, Retry's or any other, clears it; a superseded
  refresh's failure never shows. Shared branch-list loads
  (`loadBranches()`, calling `getWorkingBranches`) record failure in `branchesError`
  rather than toasting on the history path.
- **Graph topology fetch** is explicitly best-effort: it is caught separately from the
  row-data fetch, never toasts on failure, and a failed refetch keeps the last-good graph
  rather than nulling it (nulling would flip the whole list between rail and no-rail
  layouts on a transient blip).
- **Remote listing** (`RemotePushControl`) degrades to an explicit "No remotes configured"
  message after a successful empty response rather than an empty, confusing dropdown. A
  cold-load failure is shown separately; a later refresh failure retains the last-good
  remotes so transient chrome failure cannot erase an active divergence-recovery modal.
- **Milestone-save expansion** (`toggleExpand`) shows an error toast and rolls the row
  back to collapsed on failure, rather than leaving a permanent "loading" placeholder.
- **Mutations** (create/switch/archive/delete/restore branch, commit milestone, restore a
  version, push, fast-forward, branch-away, fork) always surface a toast on failure, and several also
  persist the error inline (`BranchManager`'s `actionError` banner) since a modal or panel
  dismiss elsewhere in the app should not silently swallow it. The banner is the panel's to
  keep, not the manager's: the manager is made afresh whenever the panel moves to another
  branch, and the readiness read after a refusal can itself show that move (a delete refused
  because another page switched the project onto the branch). The banner stays through
  that, until it is dismissed, the next branch action starts (one of the manager's, a switch
  from the history's lane menu, or a branch created from a version), or the panel closes.
  A branch created from a version says its refusal in the naming step, which closes with
  the same move: when the readiness read after the refusal shows that move, the refusal
  is said in a toast, so it is never said nowhere.
- **Push inspection/validation failures** use that mutation path: authentication, timeout,
  non-empty-missing-default, or unrelated-history refusal shows the push error toast, does
  not show the bootstrap success toast, and is never retried automatically.
- **Structured 409 bodies** (fork warning, push rejection) are read defensively
  (`parseGitMilestoneFork`, `parseGitPushRejection`, checked by the generated git
  contract); an unparseable body falls through to the generic error-toast path rather than
  throwing.
- Nothing in this component retries automatically; every recovery (catch-up, branch-away,
  retry a switch) is a distinct user-initiated action.

**Shared switch policy, separate entry points.** `GitPanel.performSwitch` and
`BranchManager.switchNow` remain separate mutations for the rail lane menu and branch manager,
but both guard through `useDirtyNavigation` (one confirmation component, one Save-first
sequence) and use the same Git error formatter.
