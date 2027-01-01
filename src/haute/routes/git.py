"""Git panel endpoints — working-branch management, milestones, and history.

Provides a simplified git workflow for pricing analysts who don't use
git directly.  All operations go through ``haute._git`` which enforces
guardrails (no writes to protected branches, no egress except the
deliberate push surface).

All handlers are plain ``def`` (not ``async def``) so that FastAPI runs
them in a thread pool, avoiding event-loop blocking on slow git operations.

``_git`` returns Pydantic response models directly, so each route body
collapses to a single ``return _git.<op>(...)`` — no dataclass-to-dict-to-model
shim here. A ``GitError`` a route does not map itself is answered by
``haute._failure_answers``: a guardrail 403 and a domain refusal 400 with their own words,
git's own refusal 400 with an incident under which its message is recorded.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Query, Request

from haute import _ci_lock_offer, _lock_notice, _project_storage
from haute._artifact_paths import ProjectWriteRefusedError, ordinary_path_problem
from haute._ci_lock_offer import CiLockError, turn_on_ci_lock
from haute._ci_lock_run import CiLockNotTakenError
from haute._ci_pipeline import CiPipelineError, sign_in_to_pipelines
from haute._ci_secrets import CiSecretsError, push_with_ci_secrets, set_missing_ci_secrets
from haute._event_bus import default_bus
from haute._git import (
    GitDomainError,
    GitError,
    GitInterruptedError,
    GitMilestoneForkError,
    GitPushRejectedError,
    archive_working_pair,
    bring_in,
    catch_up_from_snapshot,
    check_bring_in,
    commit_context,
    commit_milestone,
    create_working_branch,
    delete_working_pair,
    get_prefs,
    graph_topology,
    list_remotes,
    milestone_saves,
    open_remote_branch,
    pending_ledger_saves,
    prepare_bring_in,
    prepare_from_default,
    prepare_open_remote_branch,
    prepare_remote_pair,
    refresh_remotes,
    remote_access,
    repair_working_pair,
    restore_version,
    restore_working_pair,
    retry_interrupted,
    same_as_checked,
    set_identity,
    set_prefs,
    set_working_branch,
    settle_unrecorded,
    sign_in,
    snapshot_for_bring_in,
    spin_off_from_snapshot,
    start_from_default,
    undelete_working_pair,
    version_labels,
    working_branch_status,
    working_branches,
    working_milestones,
)
from haute._git_lock import repository_mutation
from haute._git_package_lock import prepare_ci_lock, start_ci_lock_run, take_in_ci_lock
from haute._git_state import read_operation
from haute._logging import get_logger
from haute._project_context import current_project
from haute._project_layout import pipeline_folder
from haute.errors import (
    ConfigError,
    ConflictError,
    InvalidRequestError,
    RequestRefusedError,
)
from haute.graph_utils import PipelineGraph
from haute.hosted import FORWARDED_USER_SCOPE_KEY
from haute.routes._helpers import (
    commit_pipeline_graph,
    discover_pipelines,
    pause_watcher,
)
from haute.routes._save_pipeline import capture_save_in_ledger, refuse_another_branch
from haute.schemas import (
    GitArchiveRequest,
    GitArchiveResponse,
    GitBindStorageRequest,
    GitBindStorageResponse,
    GitBranchAwayRequest,
    GitBranchAwayResponse,
    GitBringInCheck,
    GitBringInCheckRequest,
    GitBringInRequest,
    GitBringInResponse,
    GitCaptureRequest,
    GitCiLockRequest,
    GitCiLockResponse,
    GitCiSecrets,
    GitCiSecretsRequest,
    GitCommitContext,
    GitCommitRequest,
    GitCommitResponse,
    GitCreateWorkingBranchRequest,
    GitCreateWorkingBranchResponse,
    GitDeleteBranchRequest,
    GitDeleteBranchResponse,
    GitFastForwardRequest,
    GitFastForwardResponse,
    GitForkStorageRequest,
    GitForkStorageResponse,
    GitGraphResponse,
    GitLedgerSavesResponse,
    GitMilestoneFork,
    GitMilestonesResponse,
    GitPackageLock,
    GitPrefs,
    GitPushRejection,
    GitPushRequest,
    GitPushResponse,
    GitRemoteAccess,
    GitRemoteRefreshResponse,
    GitRemotesResponse,
    GitRepairPairRequest,
    GitRepairPairResponse,
    GitRestoreRequest,
    GitRestoreResponse,
    GitRestoreVersionRequest,
    GitRestoreVersionResponse,
    GitSetIdentityRequest,
    GitSetIdentityResponse,
    GitSettleUnrecorded,
    GitSetWorkingBranchRequest,
    GitSetWorkingBranchResponse,
    GitSignInRequest,
    GitStorageBind,
    GitStorageClaim,
    GitStorageSync,
    GitUndeleteRequest,
    GitUndeleteResponse,
    GitUpstreamPullRequest,
    GitUpstreamStatusResponse,
    GitVersionLabelsResponse,
    GitWorkingBranchesResponse,
    GitWorkingBranchResponse,
    SaveCapture,
)

logger = get_logger(component="server.git")

router = APIRouter(prefix="/api/git", tags=["git"])


def _with_storage_state(status: GitWorkingBranchResponse) -> GitWorkingBranchResponse:
    """Attach durable-storage state, the project's lock notice (``haute._lock_notice``) and
    whether the editor offers to have CI make the package lock (``haute._ci_lock_offer``), to
    a readiness response: every readiness answer goes through here, so none drops either.

    Never raises: storage is additive to git readiness, and a storage
    fault must not blank the branch indicator. The failure surfaces
    through the sync state instead.
    """
    binding = _project_storage.active_binding()
    lineage = _project_storage.active_lineage()
    sync = _project_storage.push_queue().status()
    bind = _project_storage.bind_task().status()
    return status.model_copy(
        update={
            "ci_lock_offer": _ci_lock_offer.offered(current_project().root),
            "lock_notice": _lock_notice.pending(current_project().root),
            "storage": _project_storage.storage_state(),
            "storage_remote": binding.remote_url if binding is not None else None,
            "storage_forked_from": lineage.parent_url if lineage is not None else None,
            "sync": GitStorageSync(
                state=sync.state,
                pending=sync.pending,
                failure=sync.failure,
                message=sync.message,
            ),
            "storage_bind": GitStorageBind(
                state=bind.state,
                outcome=bind.outcome,
                message=bind.message,
                claim=_claim_model(bind.claim, bind.message),
                remote_url=bind.remote_url,
            ),
        }
    )


def _claim_model(
    claim: _project_storage.UCClaim | None, message: str | None
) -> GitStorageClaim | None:
    """Render a lease holder for the client, or ``None`` when unheld."""
    if claim is None:
        return None
    return GitStorageClaim(
        app_name=claim.app_name,
        user=claim.user,
        refreshed_at=claim.refreshed_at,
        message=message or "",
    )


# ---------------------------------------------------------------------------
# GET /api/git/working-branch — readiness signal for the startup flow
# ---------------------------------------------------------------------------


@router.get("/working-branch", response_model=GitWorkingBranchResponse)
def git_get_working_branch() -> GitWorkingBranchResponse:
    """Repository readiness, identity, durable-storage state, and the
    branches choosable as a working branch — everything the startup modal and
    toolbar indicator need in one call."""
    status = working_branch_status(current_project().root)
    return _with_storage_state(status)


# ---------------------------------------------------------------------------
# POST /api/git/lock-notice/dismiss — the analyst has read the lock notice
# ---------------------------------------------------------------------------


@router.post("/lock-notice/dismiss", response_model=GitWorkingBranchResponse)
def git_dismiss_lock_notice(background: BackgroundTasks) -> GitWorkingBranchResponse:
    """Forget the project's notice that a git action changed its ``requirements.lock.txt``,
    and answer the readiness without it. Every other tab is told to read its readiness
    again, so the notice leaves them too."""
    _lock_notice.dismiss(current_project().root)
    background.add_task(default_bus.publish, "git.branch.changed", {"lock_notice": True})
    return _with_storage_state(working_branch_status(current_project().root))


# ---------------------------------------------------------------------------
# POST /api/git/ci-lock — Have CI make the package lock
# ---------------------------------------------------------------------------


@router.post("/ci-lock", response_model=GitCiLockResponse)
def git_turn_on_ci_lock(body: GitCiLockRequest, background: BackgroundTasks) -> GitCiLockResponse:
    """Have CI make the package lock (``haute._ci_lock_offer.turn_on_ci_lock``): the setting,
    the CI files for it and, where the project locks an older Haute, the requirement raised,
    recorded as one save. A refusal is 400 in its words, with nothing written, but for one
    that stopped part-way, which leaves the clone interrupted for Retry; a project that
    another tab or a terminal has moved off the working branch the asking tab shows is 409
    ``branch_changed``, checked under the repository lock before anything is written, as a
    save is. Every tab is told to read its readiness again, so the offer leaves them too."""
    root = current_project().root
    try:
        with _rewriting_tree(
            background, None, lambda: refuse_another_branch(root, body.working_branch)
        ):
            turned_on = turn_on_ci_lock(root)
    except CiLockError as exc:
        raise InvalidRequestError(str(exc)) from exc
    background.add_task(default_bus.publish, "git.branch.changed", {"ci_lock_offer": True})
    return GitCiLockResponse(files=turned_on.files, haute_requirement=turned_on.haute_requirement)


@router.post("/ci-lock/dismiss", response_model=GitWorkingBranchResponse)
def git_dismiss_ci_lock_offer(background: BackgroundTasks) -> GitWorkingBranchResponse:
    """Not now: the offer to have CI make the package lock is not made again until the server
    restarts. Answers the readiness without it; every other tab is told to read it again."""
    _ci_lock_offer.decline(current_project().root)
    background.add_task(default_bus.publish, "git.branch.changed", {"ci_lock_offer": True})
    return _with_storage_state(working_branch_status(current_project().root))


# ---------------------------------------------------------------------------
# POST /api/git/interrupted/retry — finish or put back an operation that stopped
# ---------------------------------------------------------------------------


@router.post("/interrupted/retry", response_model=GitWorkingBranchResponse)
def git_retry_interrupted(background: BackgroundTasks) -> GitWorkingBranchResponse:
    """Finish the operation that stopped part-way, or put it back, from its record,
    and answer the readiness after. Files still held are 400, naming them; so is a file
    changed since it stopped, and refs moved since."""
    with _rewriting_tree(background):
        retry_interrupted(current_project().root)
    return _with_storage_state(working_branch_status(current_project().root))


# ---------------------------------------------------------------------------
# POST /api/git/working-branch — adopt (optionally create) a working branch
# ---------------------------------------------------------------------------


@contextmanager
def _rewriting_tree(
    background: BackgroundTasks,
    settle: GitSettleUnrecorded | None = None,
    before_settle: Callable[[], None] | None = None,
    *,
    announce_now: bool = False,
) -> Iterator[None]:
    """Run a git action that may rewrite the files, with the watcher paused through
    it; once the response is sent, the server broadcasts what is on disk
    (``_broadcast_tree_change``). The pipelines on disk before the action go with
    the announcement, so one it took away is named even when no cache still holds
    it (a save invalidates them). A refused action raises out of the block and
    announces nothing.

    *settle* is what the analyst chose for the files the action was refused over
    (409 ``unrecorded_files``): they are recorded or put back first, under the
    repository lock the action then takes, so nothing lands between the two.
    *before_settle* runs under that lock first: a check that refuses before any file is
    settled (a bring-in's, that the project is still on the branch it checked).

    In a local session it reads the project's ``requirements.lock.txt`` under that lock
    before anything runs and again once the action has answered or failed: a change is kept
    as the project's lock notice (``haute._lock_notice``), and every tab is told to read its
    readiness again. Bytes on disk, not HEAD's: a restore over an unrecorded edit, a Put back
    or a Retry change the file with HEAD the same.

    *announce_now* announces the change as the block ends rather than with the response: an
    action that goes on after the block (Push's take-in of CI's lock) may fail, and a failed
    response runs no background task, though the files changed (second branch review
    P06-2)."""
    root = current_project().root
    if settle is not None:
        for path in settle.files:
            if ordinary_path_problem(root, path)[1] is not None:
                raise InvalidRequestError(f"{path} is not a file in the project.")
    try:
        before = [str(path.resolve()) for path in discover_pipelines()]
    except (OSError, ConfigError) as exc:
        # The configured pipeline missing or damaged is what a restore or a switch
        # may be repairing: the action goes ahead, the server's caches alone naming
        # what it takes away.
        logger.warning("git_pipeline_inventory_failed", error=str(exc))
        before = []
    # A hosted session's packages are its app's, not the project's lock file's.
    watch_lock = not _project_storage.state_volume_configured()
    settled = False
    noticed = False
    try:
        with pause_watcher(), repository_mutation(root):
            lock_before = _lock_notice.look(root) if watch_lock else None
            try:
                if before_settle is not None:
                    before_settle()
                if settle is not None:
                    settle_unrecorded(
                        settle.choice, list(dict.fromkeys(settle.files)), settle.token, root
                    )
                    settled = True
                yield
            finally:
                if lock_before is not None:
                    notice = _lock_notice.notice_for(lock_before, _lock_notice.look(root))
                    if notice is not None:
                        _lock_notice.record(root, notice)
                        noticed = True
    except BaseException:
        # The files the settlement recorded or put back changed with the watcher paused:
        # say so although the action after it was refused, since no background task runs.
        if settled:
            default_bus.publish("git.tree.changed", {"pipelines_before": before})
        if noticed:
            default_bus.publish("git.branch.changed", {"lock_notice": True})
        raise
    if announce_now:
        default_bus.publish("git.tree.changed", {"pipelines_before": before})
        if noticed:
            default_bus.publish("git.branch.changed", {"lock_notice": True})
        return
    background.add_task(default_bus.publish, "git.tree.changed", {"pipelines_before": before})
    if noticed:
        background.add_task(default_bus.publish, "git.branch.changed", {"lock_notice": True})


@router.post("/working-branch", response_model=GitSetWorkingBranchResponse)
def git_set_working_branch(
    body: GitSetWorkingBranchRequest, background: BackgroundTasks
) -> GitSetWorkingBranchResponse:
    """Adopt a working branch for this clone, spawning its ledger and recording
    the association. Confirms both the startup modal and the save-gate. With *remote*,
    open the teammate's branch that remote holds: its tips are read before the
    repository lock is taken, and the pair is created at them under it."""
    root = current_project().root
    if body.remote is not None:
        snapshot = prepare_open_remote_branch(body.branch, body.remote)
        with _rewriting_tree(background, body.settle):  # M4: opening checks out its ledger
            return open_remote_branch(snapshot, root)
    with _rewriting_tree(background, body.settle):  # M4: adopting a branch checks out its ledger
        response = set_working_branch(body.branch, root, create=body.create)
    return response


# ---------------------------------------------------------------------------
# POST /api/git/restore-version — an earlier version back as a new save
# ---------------------------------------------------------------------------


@router.post("/restore-version", response_model=GitRestoreVersionResponse)
def git_restore_version(
    body: GitRestoreVersionRequest, background: BackgroundTasks
) -> GitRestoreVersionResponse:
    """Restore a milestone or save of the current branch as one new save on it.

    The watcher is paused while the files are rewritten (S30). What is on disk is
    recorded first, the restore save next, the files last; the branch is not left.
    The new saves are published like any save's when the project is bound to
    durable storage."""
    with _rewriting_tree(background):
        response = restore_version(
            body.sha,
            current_project().root,
            pipeline_folder=pipeline_folder(current_project().root),
        )
    _project_storage.enqueue_push()
    return response


# ---------------------------------------------------------------------------
# POST /api/git/identity — set commit identity (repo-local, or global)
# ---------------------------------------------------------------------------


@router.post("/identity", response_model=GitSetIdentityResponse)
def git_set_identity(body: GitSetIdentityRequest) -> GitSetIdentityResponse:
    """Set git user.name / user.email — repo-local by default, global on request."""
    return set_identity(body.user_name, body.user_email, set_global=body.set_global)


# ---------------------------------------------------------------------------
# POST /api/git/capture — capture what earlier writes left off the ledger
# ---------------------------------------------------------------------------


@router.post("/capture", response_model=SaveCapture)
def git_capture(body: GitCaptureRequest) -> SaveCapture:
    """Capture on the save ledger, as they are on disk now, the files earlier writes
    reported ``uncaptured``: the editor's retry once a git identity is set, and at the next
    Save. A path that is not an ordinary one inside the project is refused, 400. Under the
    repository's lock, as every write's own capture is: the capture writes no file."""
    root = current_project().root
    for path in body.paths:
        if ordinary_path_problem(root, path)[1] is not None:
            raise InvalidRequestError(f"{path} is not a file in the project.")
    warnings: list[str] = []
    with repository_mutation(root):
        if body.working_branch is not None:
            refuse_another_branch(root, body.working_branch)
        captured = capture_save_in_ledger(root, list(dict.fromkeys(body.paths)), warnings)
    return SaveCapture(warnings=warnings, **captured._asdict())


# ---------------------------------------------------------------------------
# POST /api/git/commit — milestone-merge the ledger onto the working branch
# ---------------------------------------------------------------------------


@router.post(
    "/commit",
    response_model=GitCommitResponse,
    responses={409: {"model": GitMilestoneFork}},
)
def git_commit(body: GitCommitRequest) -> GitCommitResponse:
    """Record a milestone on the working branch (save & commit): merge the
    ledger's accumulated saves with the user's message + optional version tag.

    When the working branch is behind its remote, a milestone would fork it; the
    route returns **409** with a structured :class:`GitMilestoneFork` body so the
    UI can warn (U4/D4). ``allow_fork`` is the user's "commit anyway" override."""
    try:
        response = commit_milestone(
            body.message,
            current_project().root,
            version_label=body.version_label,
            allow_fork=body.allow_fork,
            pipeline_folder=pipeline_folder(current_project().root),
        )
        # Publish the milestone (and any ledger saves it folded in) when the
        # project is bound to durable storage. A no-op for local sessions.
        _project_storage.enqueue_push()
        return response
    except GitMilestoneForkError as e:
        logger.info("git_commit_would_fork", remote=e.fork.remote)
        raise ConflictError(e.fork.model_dump())


# ---------------------------------------------------------------------------
# GET /api/git/milestones — working-branch milestone history (first-parent)
# ---------------------------------------------------------------------------


@router.get("/milestones", response_model=GitMilestonesResponse)
def git_milestones(
    limit: int = Query(20, ge=1, le=500), branch: str | None = Query(None)
) -> GitMilestonesResponse:
    """Milestone history (first-parent chain). Defaults to the working branch;
    ``?branch=`` peeks at another branch without switching."""
    return working_milestones(current_project().root, limit=limit, branch=branch)


@router.get("/version-labels", response_model=GitVersionLabelsResponse)
def git_version_labels() -> GitVersionLabelsResponse:
    """The version labels taken, the clone's own and those the last fetch brought,
    newest first: what the Commit dialog lists and numbers its next label from."""
    return version_labels(current_project().root)


# ---------------------------------------------------------------------------
# GET /api/git/graph — whole-forest topology for the panel's graph rail
# ---------------------------------------------------------------------------


@router.get("/graph", response_model=GitGraphResponse)
def git_graph(limit: int = Query(50, ge=1, le=500)) -> GitGraphResponse:
    """Every working pair's first-parent spine with ancestry-derived fork
    attachments — the data behind the graph rail. Entries are windowed to
    ``limit`` per branch; fork points come from full spines and are reported
    even when outside the window. Read-only (no checkout, no HEAD change)."""
    return graph_topology(current_project().root, limit=limit)


# ---------------------------------------------------------------------------
# Ledger expansion — the per-save commits behind a milestone, and the pending
# saves on the ledger ahead of the working tip (next-milestone preview).
# ---------------------------------------------------------------------------


@router.get("/milestones/{sha}/saves", response_model=GitLedgerSavesResponse)
def git_milestone_saves(sha: str) -> GitLedgerSavesResponse:
    """The ledger saves a milestone folded in (its second-parent run)."""
    return milestone_saves(sha)


@router.get("/pending-saves", response_model=GitLedgerSavesResponse)
def git_pending_saves(branch: str | None = Query(None)) -> GitLedgerSavesResponse:
    """Saves on a branch's ledger ahead of its tip — the next milestone preview.
    Defaults to the working branch; ``?branch=`` peeks at another."""
    return pending_ledger_saves(current_project().root, branch=branch)


# ---------------------------------------------------------------------------
# POST /api/git/archive
# ---------------------------------------------------------------------------


@router.post("/archive", response_model=GitArchiveResponse)
def git_archive(body: GitArchiveRequest, background: BackgroundTasks) -> GitArchiveResponse:
    """Archive a working branch and its ledger together (S32, pair-aware)."""
    with _rewriting_tree(background, body.settle):  # M4: archiving the active pair switches away
        response = archive_working_pair(body.branch, current_project().root)
    return response


# ---------------------------------------------------------------------------
# DELETE /api/git/branches
# ---------------------------------------------------------------------------


@router.delete("/branches", response_model=GitDeleteBranchResponse)
def git_delete_branch(
    body: GitDeleteBranchRequest, background: BackgroundTasks
) -> GitDeleteBranchResponse:
    """Delete a working branch and its ledger together; refuses on unmerged
    ledger saves unless ``confirm`` (§8, pair-aware)."""
    with _rewriting_tree(background):  # M4: deleting the active pair switches away
        response = delete_working_pair(
            body.branch, current_project().root, seen=body.seen, confirm=body.confirm
        )
    return response


# ---------------------------------------------------------------------------
# POST /api/git/undelete
# ---------------------------------------------------------------------------


@router.post("/undelete", response_model=GitUndeleteResponse)
def git_undelete(body: GitUndeleteRequest) -> GitUndeleteResponse:
    """Restore a deleted working pair from its trash refs + tombstone (the
    inverse of DELETE /branches). Pure ref/state ops — no checkout, no HEAD
    movement — so no watcher pause is needed."""
    return undelete_working_pair(body.id, current_project().root, as_name=body.as_name)


# ---------------------------------------------------------------------------
# GET /api/git/working-branches — branch manager view (version lines)
# ---------------------------------------------------------------------------


@router.get("/working-branches", response_model=GitWorkingBranchesResponse)
def git_working_branches() -> GitWorkingBranchesResponse:
    """List working branches (active + archived) for the branch manager, and the
    teammates' branches the remotes held at the last fetch (no fetch)."""
    return working_branches(current_project().root)


@router.post("/remote-branches/refresh", response_model=GitRemoteRefreshResponse)
def git_refresh_remote_branches() -> GitRemoteRefreshResponse:
    """Fetch every configured remote, never under the repository lock, and list the
    teammates' branches again; a remote that cannot be reached is named."""
    return refresh_remotes()


@router.post("/restore", response_model=GitRestoreResponse)
def git_restore(body: GitRestoreRequest) -> GitRestoreResponse:
    """Un-archive a working branch and its ledger together (inverse of archive)."""
    return restore_working_pair(body.branch, current_project().root)


# ---------------------------------------------------------------------------
# POST /api/git/repair-pair — make whole a pair a crash split
# ---------------------------------------------------------------------------


@router.post("/repair-pair", response_model=GitRepairPairResponse)
def git_repair_pair(body: GitRepairPairRequest) -> GitRepairPairResponse:
    """Make whole a pair readiness lists in ``broken_pairs``: finish a half-done archive,
    or give an orphan ledger its working branch back at its last milestone. Refs only —
    no checkout, so no watcher pause."""
    return repair_working_pair(body.ledger, current_project().root)


# ---------------------------------------------------------------------------
# POST /api/git/working-branches — fork a new working branch (P5d/S38)
# ---------------------------------------------------------------------------


@router.post("/working-branches", response_model=GitCreateWorkingBranchResponse)
def git_create_working_branch(
    body: GitCreateWorkingBranchRequest, background: BackgroundTasks
) -> GitCreateWorkingBranchResponse:
    """Fork a new working branch off the current one. ``at`` selects the fork
    point, ``move`` whether in-progress work is relocated onto it, and ``switch``
    whether the new branch is opened (S38). With ``from_remote`` the branch starts
    instead where that remote's default branch is now, and is opened: the remote is read
    first, before the repository lock (``prepare_from_default``)."""
    root = current_project().root
    if body.from_remote is not None and (body.at is not None or body.move):
        raise InvalidRequestError(
            "A branch started from a remote's default branch takes no fork point and moves no work."
        )
    prepared = None if body.from_remote is None else prepare_from_default(body.from_remote, root)
    with _rewriting_tree(background, body.settle):  # M4: move and switch check out the new ledger
        if body.from_remote is not None:
            return start_from_default(body.name, body.from_remote, root, prepared=prepared)
        response = create_working_branch(
            body.name, root, at=body.at, move=body.move, switch=body.switch
        )
    return response


# ---------------------------------------------------------------------------
# GET/POST /api/git/prefs — per-clone UI preferences (S38)
# ---------------------------------------------------------------------------


@router.get("/prefs", response_model=GitPrefs)
def git_get_prefs() -> GitPrefs:
    """This clone's local UI preferences (e.g. switch-confirm 'don't ask again')."""
    return get_prefs(current_project().root)


@router.post("/prefs", response_model=GitPrefs)
def git_set_prefs(body: GitPrefs) -> GitPrefs:
    """Persist this clone's local UI preferences."""
    return set_prefs(body, current_project().root)


# ---------------------------------------------------------------------------
# GET /api/git/remotes — existing remotes for the deliberate-push dropdown (S16)
# ---------------------------------------------------------------------------


@router.get("/remotes", response_model=GitRemotesResponse)
def git_remotes() -> GitRemotesResponse:
    """Configured remotes + the working branch's ahead/behind vs each (no fetch)."""
    return list_remotes(current_project().root)


# ---------------------------------------------------------------------------
# GET /api/git/remote-access — the git panel's prompt-free check of one remote
# POST /api/git/sign-in — the one remote command that may ask the analyst
# POST /api/git/pipeline-sign-in — the sign-in Azure DevOps' pipelines take
# ---------------------------------------------------------------------------


@router.get("/remote-access", response_model=GitRemoteAccess)
def git_remote_access(remote: str = Query(min_length=1, max_length=512)) -> GitRemoteAccess:
    """Whether *remote* answers, needs the analyst to sign in, or could not be reached:
    an advertisement read that cannot prompt, fetches nothing and moves no ref."""
    root = current_project().root
    return remote_access(remote, cwd=root)


@router.post("/sign-in", response_model=GitRemoteAccess)
def git_sign_in(body: GitSignInRequest) -> GitRemoteAccess:
    """Sign in to *remote*: the credential helper may open its sign-in window, and the
    request waits for the analyst to finish in it (``_SIGN_IN_TIMEOUT_SECONDS``)."""
    root = current_project().root
    return sign_in(body.remote, cwd=root)


@router.post("/pipeline-sign-in", response_model=GitRemotesResponse)
def git_pipeline_sign_in(body: GitSignInRequest) -> GitRemotesResponse:
    """Sign in to the Azure DevOps pipelines of *remote*'s repository: Microsoft's page opens
    in the browser, and the request waits for the analyst to finish on it
    (``haute._azure_devops_sign_in.SIGN_IN_TIMEOUT_SECONDS``). Answers the remotes as they are
    then listed; a sign-in that was not made or not kept is a 400 naming why."""
    root = current_project().root
    try:
        sign_in_to_pipelines(body.remote, root)
    except CiPipelineError as e:
        raise InvalidRequestError(str(e)) from e
    return list_remotes(root)


# ---------------------------------------------------------------------------
# GET /api/git/show/{sha} — read-only view of a commit's pipeline (S11)
# ---------------------------------------------------------------------------


@router.get("/show/{sha}", response_model=PipelineGraph)
def git_show(sha: str, source_file: str = Query(min_length=1)) -> PipelineGraph:
    """Parse the pipeline *source_file* as it was at commit *sha* — a read-only
    view (view ≠ move): no checkout, no HEAD change, any number of visits (S11)."""
    return commit_pipeline_graph(sha, source_file)


# ---------------------------------------------------------------------------
# GET /api/git/commit-context/{sha} — a commit's nearest ancestor milestone +
# distance ("breadcrumb context") for the version-compare UI. Read-only.
# ---------------------------------------------------------------------------


@router.get("/commit-context/{sha}", response_model=GitCommitContext)
def git_commit_context(sha: str, base: str | None = Query(None)) -> GitCommitContext:
    """A commit's nearest ancestor milestone and the distance from it — the
    breadcrumb shown in the version-compare UI. ``?base=`` additionally reports the
    commit delta ``base..sha`` (the historic↔current span). Read-only (no checkout)."""
    return commit_context(current_project().root, sha, base=base)


# ---------------------------------------------------------------------------
# POST /api/git/push — deliberately push the working/ledger pair (S16/S33)
# ---------------------------------------------------------------------------


@router.post(
    "/push",
    response_model=GitPushResponse,
    responses={409: {"model": GitPushRejection}},
)
def git_push(body: GitPushRequest, background: BackgroundTasks) -> GitPushResponse:
    """Deliberately publish managed history to a chosen existing remote.

    An advertised-empty remote first receives its resolved default branch on its
    own, then the working/ledger pair atomically.  Established remotes receive only
    the pair, after their default branch has been fetched and validated.  Existing
    refs are never force-updated (S16/S33), and plain saves never invoke this route.

    A non-fast-forward rejection returns **409** with a structured
    :class:`GitPushRejection` body (per-leg divergence + a leg-naming message) so
    the client can show the honest fork instead of a dead-end (M7).

    On a GitHub remote the response's ``ci_secrets`` reports the deploy's secrets
    there; a first publication sets the missing ones before the default branch is
    created (:func:`haute._ci_secrets.push_with_ci_secrets`).

    First, the package lock a CI run of the branch kept is brought in
    (:func:`_bring_in_package_lock`), so the push sends it; the response's ``package_lock``
    says what became of it. Once the push has landed on Azure DevOps, CI's Package lock run
    is started where the branch needs one (:func:`_start_package_lock_run`), which that
    report says when the take-in had nothing to say."""
    root = current_project().root
    package_lock = _bring_in_package_lock(body.remote, root, background)
    try:
        response = push_with_ci_secrets(body.remote, root)
    except GitPushRejectedError as e:
        logger.warning("git_push_rejected", remote=body.remote, message=e.rejection.message)
        raise ConflictError(e.rejection.model_dump())
    # The run that checks a lock this Push brought in is started and not said: the pull
    # request's own lock check says the same of that commit.
    run = _start_package_lock_run(response, root)
    return response.model_copy(update={"package_lock": package_lock or run})


def _start_package_lock_run(pushed: GitPushResponse, root: Path) -> GitPackageLock | None:
    """CI's Package lock run on Azure DevOps, started once the push has landed where the
    branch needs one (``haute._git_package_lock.start_ci_lock_run``), of the branch and the
    commit *pushed* published: ``pending`` with what is awaited, ``not-taken`` with why none
    could be started, or nothing to say. A hosted session starts none, its packages being
    its app's."""
    if _project_storage.state_volume_configured():
        return None
    try:
        return start_ci_lock_run(pushed.remote, root, pushed.working_branch, pushed.working_sha)
    except (GitError, OSError) as exc:
        return _lock_not_taken(pushed.remote, exc, _LOCK_RUN_NOT_STARTED)


#: What Push says of a lock it could not read or write when git's own words, which may hold
#: paths and addresses, are not shown: the log keeps them.
_LOCK_NOT_READ = (
    "Git could not read the project's package files, so the package lock CI made was not "
    "brought in. Push again to try once more."
)
_LOCK_NOT_WRITTEN = (
    "Git could not write the package lock CI made, so neither file was changed. Push again to "
    "try once more."
)
_LOCK_RUN_NOT_STARTED = (
    "Git could not read the project's package files, so CI's Package lock run was not "
    "started. Push again to try once more."
)


def _lock_not_taken(remote: str, failure: Exception, reason: str) -> GitPackageLock:
    """``not-taken`` with *reason*, *failure* logged: the push goes ahead (X4-5)."""
    logger.warning("package_lock_not_taken", remote=remote, error=str(failure))
    return GitPackageLock(state="not-taken", reason=reason)


def _bring_in_package_lock(
    remote: str, root: Path, background: BackgroundTasks
) -> GitPackageLock | None:
    """The package lock a CI run of a commit the working branch holds kept, saved and
    written, and committed on its own when nothing else waits (``haute._git_package_lock``),
    with the lock notice raised when ``requirements.lock.txt`` changed. The take-in announces
    the tree change and the notice as its block ends, so a push that then fails still does
    (second branch review P06-2). A hosted session takes none, its packages being its app's.

    A lock that could not be read or was made for other files (``CiLockNotTakenError``), and
    a take-in refused with nothing changed (a lock file that is a link, one another program
    holds open), answer ``not-taken`` with the reason, logged, and never stop the push
    (second branch review X4-5); so does a git failure reading or writing the files, in
    Haute's words, git's kept in the log. But for an operation's record there, before the
    take-in or after it (``read_operation``): a clone already interrupted, or a take-in
    stopped part-way, refuses the Push here with ``GitInterruptedError``, before anything is
    published or any secret set. Any other failure is a defect and propagates."""
    record = read_operation(root)
    if record is not None:
        raise GitInterruptedError(record)
    if _project_storage.state_volume_configured():
        return None
    try:
        lock = prepare_ci_lock(remote, root)
    except (CiLockNotTakenError, GitDomainError) as exc:
        return _lock_not_taken(remote, exc, str(exc))
    except (GitError, OSError) as exc:
        return _lock_not_taken(remote, exc, _LOCK_NOT_READ)
    if lock is None:
        return None
    try:
        with _rewriting_tree(background, announce_now=True):
            return take_in_ci_lock(lock, root)
    except (ProjectWriteRefusedError, GitError, OSError) as exc:
        record = read_operation(root)
        if record is not None:
            raise GitInterruptedError(record) from exc
        said = isinstance(exc, ProjectWriteRefusedError | GitDomainError)
        return _lock_not_taken(remote, exc, str(exc) if said else _LOCK_NOT_WRITTEN)


# ---------------------------------------------------------------------------
# POST /api/git/ci-secrets — set the deploy's missing GitHub secrets from .env
# ---------------------------------------------------------------------------


@router.post("/ci-secrets", response_model=GitCiSecrets)
def git_set_ci_secrets(body: GitCiSecretsRequest) -> GitCiSecrets:
    """The push panel's Set from .env: store the deploy's secrets the remote's GitHub
    repository lacks, from ``.env``, never overwriting one.

    A remote they do not apply to, or a step that cannot be taken (a value unset or
    a placeholder, a pair Databricks refuses, no ``gh``), is a 400 naming why."""
    try:
        return set_missing_ci_secrets(body.remote, current_project().root)
    except CiSecretsError as e:
        logger.info("git_ci_secrets_not_set", remote=body.remote)
        raise InvalidRequestError(str(e))


# ---------------------------------------------------------------------------
# POST /api/git/storage/bind — bind this project to durable storage
# ---------------------------------------------------------------------------


@router.post("/storage/bind", response_model=GitBindStorageResponse)
def git_bind_storage(body: GitBindStorageRequest, request: Request) -> GitBindStorageResponse:
    """Start making this hosted project's history durable.

    Only the instant, local checks run here — a malformed URL, an
    already-bound project, a deployment with nowhere to record a binding
    — because those are the answers that belong beside the input field.
    The network work (claim the location, inspect it, publish the whole
    project, record the binding) then runs in the background, so a bind
    never holds the session open for the length of a publish. Progress
    and the real outcome arrive on the readiness response's
    ``storage_bind``."""
    try:
        remote_url = _project_storage.precheck_bind(body.remote_url)
        _project_storage.bind_task().start(
            remote_url,
            current_project().root,
            # Platform-authenticated visitor, when hosted behind an SSO proxy.
            bound_by=request.scope.get(FORWARDED_USER_SCOPE_KEY),
        )
    except _project_storage.StorageConfigError as e:
        raise InvalidRequestError(str(e))
    except _project_storage.StorageUnavailableError as e:
        raise RequestRefusedError(str(e), status_code=503)

    return GitBindStorageResponse(
        remote_url=remote_url,
        message="Saving this project to storage — you can keep working.",
    )


# ---------------------------------------------------------------------------
# POST /api/git/storage/bind/ack — clear a finished bind result
# ---------------------------------------------------------------------------


@router.post("/storage/bind/ack", response_model=GitWorkingBranchResponse)
def git_acknowledge_bind() -> GitWorkingBranchResponse:
    """Clear a finished bind result once the UI has shown it.

    The result persists after the bind completes so a slow poll cannot
    miss it; this is how the UI says it no longer needs it."""
    _project_storage.bind_task().acknowledge()
    return _with_storage_state(working_branch_status(current_project().root))


# ---------------------------------------------------------------------------
# POST /api/git/storage/fork — copy a held location's published state
# ---------------------------------------------------------------------------


@router.post("/storage/fork", response_model=GitForkStorageResponse)
def git_fork_storage(body: GitForkStorageRequest, request: Request) -> GitForkStorageResponse:
    """Fork a uc:// location's latest published generation to an empty one.

    The honest way past a location someone else holds: work on a copy,
    with provenance recorded so the fork is signposted, not silent. Takes
    no claim — binding to the target afterwards claims it."""
    try:
        lineage = _project_storage.fork_uc_location(
            body.source_url,
            body.target_url,
            current_project().root,
            forked_by=request.scope.get(FORWARDED_USER_SCOPE_KEY),
        )
    except _project_storage.StorageConfigError as e:
        raise InvalidRequestError(str(e))
    except _project_storage.StorageUnavailableError as e:
        raise RequestRefusedError(str(e), status_code=503)

    target = _project_storage.validate_remote_url(body.target_url)
    return GitForkStorageResponse(
        target_url=target,
        parent_url=lineage.parent_url,
        parent_generation=lineage.parent_generation,
        message=(
            f"Forked generation {lineage.parent_generation} into {target}. "
            "Bind this session to the new location to work on the copy."
        ),
    )


# ---------------------------------------------------------------------------
# POST /api/git/storage/upstream/{check,pull} — a fork's parent relationship
# ---------------------------------------------------------------------------


def _upstream_message(status: _project_storage.UpstreamStatus) -> str:
    """Hand-authored prose for the upstream dialog.

    The three states the dialog serves: nothing to do, a clean catch-up, and
    the honest dead end where both sides moved (no merge exists yet — see the
    approved change contract).
    """
    behind = max(status.working.behind or 0, status.ledger.behind or 0)
    ahead = max(status.working.ahead or 0, status.ledger.ahead or 0)
    if status.can_fast_forward:
        changes = "change" if behind == 1 else "changes"
        return (
            f"The parent project has {behind} {changes} this copy doesn't have yet. "
            "Catching up brings them in without touching your own work."
        )
    if status.working.status in ("ahead", "diverged") or status.ledger.status in (
        "ahead",
        "diverged",
    ):
        if ahead and behind:
            return (
                f"Both projects have moved since the fork — {ahead} change(s) here and "
                f"{behind} in the parent. Catching up would need a merge, which this "
                "version can't do for you."
            )
        return (
            f"This copy is {ahead} change(s) ahead of its parent and the parent has "
            "nothing new — there is nothing to catch up to."
        )
    if status.working.status in ("unknown", "untracked") or status.ledger.status in (
        "unknown",
        "untracked",
    ):
        return (
            "This copy's relationship to its parent couldn't be measured — the parent's "
            "stored project may not carry the same branches."
        )
    return "This copy is up to date with the project it was forked from."


@router.post("/storage/upstream/check", response_model=GitUpstreamStatusResponse)
def git_check_upstream() -> GitUpstreamStatusResponse:
    """Measure this fork against the parent it was forked from.

    On demand only — it downloads the parent's whole stored bundle, which
    is why it is deliberately absent from the polled readiness response."""
    try:
        status = _project_storage.check_upstream(current_project().root)
    except _project_storage.StorageConfigError as e:
        raise InvalidRequestError(str(e))
    except _project_storage.StorageUnavailableError as e:
        raise RequestRefusedError(str(e), status_code=503)

    return GitUpstreamStatusResponse(
        parent_url=status.parent_url,
        parent_generation=status.parent_generation,
        working=status.working,
        ledger=status.ledger,
        can_fast_forward=status.can_fast_forward,
        checked_at=status.checked_at,
        message=_upstream_message(status),
    )


@router.post("/storage/upstream/pull", response_model=GitFastForwardResponse)
def git_pull_upstream(
    body: GitUpstreamPullRequest, background: BackgroundTasks
) -> GitFastForwardResponse:
    """Catch this fork up to its parent by fast-forward only.

    One-directional by design (parent → fork). The watcher is paused for
    the wholesale tree replacement, exactly as the remote catch-up does, and files off
    version history are settled first as the analyst chose (*settle*)."""
    root = current_project().root
    try:
        tips = _project_storage.prepare_pull_upstream(root)  # the download, before the lock
        with _rewriting_tree(background, body.settle):
            response = _project_storage.pull_upstream(root, tips)
        return response
    except _project_storage.StorageConfigError as e:
        raise InvalidRequestError(str(e))
    except _project_storage.StorageUnavailableError as e:
        raise RequestRefusedError(str(e), status_code=503)


# ---------------------------------------------------------------------------
# POST /api/git/storage/retry — retry a failed publication now
# ---------------------------------------------------------------------------


@router.post("/storage/retry", response_model=GitWorkingBranchResponse)
def git_retry_storage_sync() -> GitWorkingBranchResponse:
    """Retry publishing after a failure, returning the refreshed readiness."""
    _project_storage.push_queue().retry_now()
    return _with_storage_state(working_branch_status(current_project().root))


# ---------------------------------------------------------------------------
# POST /api/git/fast-forward — conflict-free catch-up to the remote (D1/D2)
# ---------------------------------------------------------------------------


@router.post("/fast-forward", response_model=GitFastForwardResponse)
def git_fast_forward(
    body: GitFastForwardRequest, background: BackgroundTasks
) -> GitFastForwardResponse:
    """Catch the working pair up to a remote's tips by fast-forward only (D1/D2) —
    a pure ref advance, never a merge. Refuses anything that isn't a clean
    fast-forward (the user spins off a copy instead). The watcher is paused for
    the wholesale tree replacement (S30/M4)."""
    root = current_project().root
    snapshot = prepare_remote_pair(body.remote, root)  # the fetch, before the lock
    with _rewriting_tree(background, body.settle):
        response = catch_up_from_snapshot(snapshot, root)
    return response


# ---------------------------------------------------------------------------
# POST /api/git/bring-in/check and /api/git/bring-in — the latest default into the branch
# ---------------------------------------------------------------------------


@router.post("/bring-in/check", response_model=GitBringInCheck)
def git_check_bring_in(body: GitBringInCheckRequest) -> GitBringInCheck:
    """What bringing in the remote's latest default would do: the fetch, before the
    repository lock, then the merge worked out without changing the project."""
    root = current_project().root
    snapshot = prepare_bring_in(body.remote, root)
    return check_bring_in(snapshot, root)


@router.post("/bring-in", response_model=GitBringInResponse)
def git_bring_in(body: GitBringInRequest, background: BackgroundTasks) -> GitBringInResponse:
    """Bring in the default's commit the Check showed, with a choice for every conflict:
    one save and one milestone, then the merged files. The project must still be on the
    branch and tip the Check showed, before any file is settled."""
    root = current_project().root
    snapshot = snapshot_for_bring_in(body.remote, body.default_branch, body.working_branch)
    with _rewriting_tree(background, body.settle, lambda: same_as_checked(body, root)):
        response = bring_in(body, snapshot, root)
    _project_storage.enqueue_push()
    return response


# ---------------------------------------------------------------------------
# POST /api/git/branch-away — set the local fork aside, adopt the remote (M3)
# ---------------------------------------------------------------------------


@router.post("/branch-away", response_model=GitBranchAwayResponse)
def git_branch_away(
    body: GitBranchAwayRequest, background: BackgroundTasks
) -> GitBranchAwayResponse:
    """Resolve a remote fork by setting the local pair aside under a dated name and
    repointing the canonical name to the remote's tips (M3) — both lineages kept,
    nothing rewritten, never a merge. The watcher is paused for the tree
    replacement (S30/M4)."""
    root = current_project().root
    snapshot = prepare_remote_pair(body.remote, root)  # the fetch, before the lock
    with _rewriting_tree(background, body.settle):
        response = spin_off_from_snapshot(snapshot, root)
    return response
