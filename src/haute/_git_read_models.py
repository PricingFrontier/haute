"""Immutable repository readiness and managed working-branch read models."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

# The command core is the sole process boundary.  Its helpers are imported
# explicitly into this domain's namespace so extracted functions retain their
# original signatures and semantics without a facade dependency.
from haute._git_core import (
    _ARCHIVE_PREFIX,
    GitBlockedError,
    _assert_git_repo,
    _branch_name_problem,
    _get_current_branch,
    _get_default_branch,
    _is_git_repo,
    _is_protected,
    _ledger_or_branch_sha,
    _list_branches_with_tips,
    _merge_base,
    _remote_names,
    _rev_parse,
    _run_git,
    _run_git_ok,
    _tree_of,
    branch_category,
    git_binary_available,
    is_eligible_working_branch,
    ledger_name,
    working_name,
)
from haute._git_setup import get_identity
from haute._git_transactions import check_invariants
from haute.schemas import (
    GitBranchListResponse,
    GitBrokenPair,
    GitDeletedBranch,
    GitKnownRemote,
    GitManagedBranch,
    GitWorkingBranchesResponse,
    GitWorkingBranchResponse,
)

__all__ = ["ignore_rule", "pipeline_file_states", "working_branch_status", "working_branches"]

#: How a project file stands against version history, as the Pipeline files panel marks it:
#: ``new`` has no committed version (untracked, or staged but never committed),
#: ``changed`` differs from its committed version, ``ignored`` is never versioned.
FileState = Literal["new", "changed", "ignored"]


def pipeline_file_states(folder: str, cwd: Path | None = None) -> dict[str, FileState]:
    """Every file under *folder* that version history does not hold as it is on disk,
    keyed by repo-relative path; a file missing from the answer is committed as it is.

    An ignored folder appears once, with a trailing ``/``: everything under it is ignored.
    Outside a git repository nothing is versioned, and the answer is empty.
    """
    if not _is_git_repo(cwd):
        return {}
    # Porcelain v2: every entry starts with its kind, so the stripped output loses nothing
    # (a v1 entry for a file changed only in the work tree starts with a space).
    listed = _run_git(
        "status",
        "--porcelain=v2",
        "-z",
        "--untracked-files=all",
        "--ignored=matching",
        "--",
        f":(literal){folder}",
        cwd=cwd,
    )
    states: dict[str, FileState] = {}
    tokens = iter(listed.split("\0"))
    for entry in tokens:
        kind = entry[:1]
        if kind == "?":
            states[entry[2:]] = "new"
        elif kind == "!":
            states[entry[2:]] = "ignored"
        elif kind in ("1", "2", "u"):
            # "1 XY sub mH mI mW hH hI path", "2 ... Xscore path" then the original path,
            # "u XY sub m1 m2 m3 mW h1 h2 h3 path".
            fields = entry.split(" ", {"1": 8, "2": 9, "u": 10}[kind])
            if kind == "2":
                next(tokens, None)
            code, path = fields[1], fields[-1]
            if "A" in code:
                states[path] = "new"
            elif "D" not in code:
                states[path] = "changed"
    return states


def ignore_rule(path: str, cwd: Path | None = None) -> str | None:
    """The ``.gitignore`` rule ignoring repo-relative *path*, as ``source:line:pattern``.

    ``None`` when nothing ignores it, including outside a git repository.
    """
    if not _is_git_repo(cwd):
        return None
    ok, out = _run_git_ok("check-ignore", "--verbose", "--no-index", "--", path, cwd=cwd)
    rule = out.partition("\t")[0]
    # A negated pattern ("!...") matching means the path is NOT ignored.
    if not ok or not rule or rule.rpartition(":")[2].startswith("!"):
        return None
    return rule


def _eligible_working_branches(
    listing: GitBranchListResponse, cwd: Path | None = None
) -> list[str]:
    """Names choosable as a working branch: not protected, ledger, archived, or
    the repo's default branch (which is deploy-only, like the protected set).

    Only names, archived flags and the listing's order are consumed — the
    startup modal preselects the FIRST eligible branch, so the order must match
    the branch listing's."""
    default = _get_default_branch(cwd)
    return [
        b.name
        for b in listing.branches
        if not b.is_archived and b.name != default and is_eligible_working_branch(b.name)
    ]


def working_branch_status(project_root: Path, cwd: Path | None = None) -> GitWorkingBranchResponse:
    """Compute the working-branch readiness signal for a clone.

    state is one of:
      - "git-unavailable" — no git binary on PATH (hosted containers without
                      git); distinct from "no-repository" so the UI can say
                      "git is not available here" instead of offering init
      - "no-repository" — the project has no Git repository
      - "blocked"   — a repository is there, but git refuses to work in it for a
                      cause outside Haute (a folder it does not trust, settings it
                      cannot read); ``errors`` says which and what to do
      - "interrupted" — an operation stopped part-way and its record is still
                      there; ``errors`` names it and its files
      - "unset"     — no working branch recorded
      - "detached"  — HEAD resolves but is not attached to a branch
      - "invalid"   — recorded branch missing / ineligible / invariants violated
      - "divergent" — recorded branch fine, but HEAD is on neither it nor its
                      ledger (user moved the repo outside haute)
      - "ready"     — recorded branch is the current lineage and healthy
    """
    if not git_binary_available():
        return GitWorkingBranchResponse(
            state="git-unavailable",
            current_branch="",
            identity_set=False,
        )

    try:
        return _repository_status(project_root, cwd)
    except GitBlockedError as blocked:
        # Not "no-repository": the history is there, and `git init` repairs nothing.
        return GitWorkingBranchResponse(
            state="blocked", current_branch="", identity_set=False, errors=[str(blocked)]
        )


def _repository_status(project_root: Path, cwd: Path | None) -> GitWorkingBranchResponse:
    """The readiness of a clone with git available, every state but ``blocked``."""
    from haute._git_state import interruption_message, read_operation, read_working_branch

    if not _is_git_repo(cwd):
        return GitWorkingBranchResponse(
            state="no-repository",
            current_branch="",
            identity_set=False,
        )

    attached, current = _run_git_ok("symbolic-ref", "--short", "HEAD", cwd=cwd)
    current = current if attached else ""
    head_sha = _rev_parse("HEAD", cwd=cwd)
    name, email = get_identity(cwd)
    identity_set = name is not None and email is not None
    listing, tips = _list_branches_with_tips(cwd=cwd)
    eligible = _eligible_working_branches(listing, cwd)

    working = read_working_branch(project_root)
    base = GitWorkingBranchResponse(
        working_branch=working,
        current_branch=current,
        head_sha=head_sha,
        eligible_branches=eligible,
        identity_set=identity_set,
        user_name=name,
        user_email=email,
        broken_pairs=_broken_pairs(tips, cwd),
    )

    interrupted = read_operation(project_root)
    if interrupted is not None:
        base.state = "interrupted"
        base.errors = [interruption_message(interrupted)]
        return base

    if not attached:
        base.state = "detached"
        return base

    if working is None:
        base.state = "unset"
        return base

    base.last_save_sha = _ledger_or_branch_sha(working, cwd=cwd)

    if not is_eligible_working_branch(working):
        base.state = "invalid"
        base.errors = [f"'{working}' is no longer a valid working branch."]
        return base
    if _rev_parse(working, cwd=cwd) is None:
        base.state = "invalid"
        base.errors = [f"Working branch '{working}' no longer exists."]
        return base

    violations = check_invariants(working, cwd=cwd)
    if violations:
        base.state = "invalid"
        base.errors = violations
        return base

    if current not in (working, ledger_name(working)):
        base.state = "divergent"
        return base

    base.state = "ready"
    return base


def _broken_pairs(tips: dict[str, str], cwd: Path | None = None) -> list[GitBrokenPair]:
    """Every pair a crash split, from the ``{branch: tip}`` map of the local heads."""
    broken = (_broken_pair(name, tips, cwd) for name in sorted(tips))
    return [pair for pair in broken if pair is not None]


def _broken_pair(
    ledger: str, tips: dict[str, str], cwd: Path | None = None
) -> GitBrokenPair | None:
    """The broken pair *ledger* is part of, or None when it is no ledger missing its branch.

    An interrupted two-step archive left an archived working branch without its ledger
    beside it: ``archive/<W>``, or the dated name the archive took when that was taken.
    Exactly one such branch whose history the ledger continues makes the pair
    half-archived; otherwise the ledger is an orphan."""
    working = working_name(ledger)
    if (
        working is None
        or ledger not in tips
        or working in tips
        or _is_protected(working)
        or _branch_name_problem(working) is not None
    ):
        return None
    dated = re.compile(rf"{re.escape(f'{_ARCHIVE_PREFIX}/{working}')}(-\d{{8}}(-\d+)?)?")
    archived = [
        name
        for name in sorted(tips)
        if dated.fullmatch(name)
        and ledger_name(name) not in tips
        and _continues(tips[name], tips[ledger], cwd)
    ]
    if len(archived) == 1:
        return GitBrokenPair(kind="half-archived", ledger=ledger, working=archived[0])
    return GitBrokenPair(kind="orphan-ledger", ledger=ledger, working=working)


def _continues(working_tip: str, ledger_tip: str, cwd: Path | None) -> bool:
    """Whether a ledger at *ledger_tip* continues the history of a working branch at
    *working_tip*, as ``check_invariants`` holds a pair to."""
    base = _merge_base(working_tip, ledger_tip, cwd=cwd)
    return base is not None and _tree_of(working_tip, cwd=cwd) == _tree_of(base, cwd=cwd)


def _has_unmerged_saves(
    working_tip: str | None, ledger_tip: str | None, cwd: Path | None = None
) -> bool:
    """Whether a pair's ledger holds saves not yet milestoned into its working
    branch (i.e. the ledger is ahead of the working branch). Takes resolved tip
    SHAs — callers already hold them (from the for-each-ref enumeration or a
    prior rev-parse), so the merge-base lands in the SHA-keyed cache and an
    unmoved pair costs no process on re-read."""
    if working_tip is None or ledger_tip is None:
        return False
    return _merge_base(working_tip, ledger_tip, cwd=cwd) != ledger_tip


def _normalize_to_working(branch: str) -> str:
    """A ledger name resolves to the working branch it serves; anything else is
    taken as the working name itself (archive/delete operate on the pair)."""
    return working_name(branch) or branch


def working_branches(project_root: Path, cwd: Path | None = None) -> GitWorkingBranchesResponse:
    """The branch manager's view: every working branch (active + archived),
    ledgers hidden, the repo's default deploy branch excluded — each with its
    current/archived flags and whether its ledger has unmerged saves."""
    from haute._git_state import read_working_branch

    _assert_git_repo(cwd)
    current = read_working_branch(project_root)
    default = _get_default_branch(cwd)
    # The working tree belongs to whatever HEAD points at (the current branch's
    # ledger); tracked, uncommitted changes block the switch-away that archive/
    # delete of the *current* pair needs. Compute once.
    ok_dirty, dirty_status = _run_git_ok("status", "--porcelain", "--untracked-files=no", cwd=cwd)
    tree_dirty = ok_dirty and bool(dirty_status.strip())
    checked_out = _get_current_branch(cwd)

    entries: list[GitManagedBranch] = []
    # Working AND ledger tips come from the single for-each-ref enumeration
    # (ledgers are local heads too) — no per-branch rev-parse pair, and the
    # unmerged-saves merge-base is SHA-keyed-cached. The enumeration carries no
    # ahead-behind counts, but it does preserve the yours-first ORDER the
    # manager view consumes.
    listing, tips = _list_branches_with_tips(cwd=cwd)
    for b in listing.branches:
        # Working branches only — ledgers (category "ledger") and protected
        # branches are not version lines; the default branch is deploy-only.
        if branch_category(b.name) != "working" or b.name == default:
            continue
        is_current = b.name == current
        is_checked_out = checked_out in (b.name, ledger_name(b.name))
        entries.append(
            GitManagedBranch(
                name=b.name,
                is_current=is_current,
                is_archived=b.is_archived,
                has_unmerged_saves=_has_unmerged_saves(
                    tips.get(b.name), tips.get(ledger_name(b.name)), cwd=cwd
                ),
                has_uncommitted_changes=(is_current or is_checked_out) and tree_dirty,
                tip=tips[b.name],
                ledger_tip=tips.get(ledger_name(b.name)),
                is_checked_out=is_checked_out,
            )
        )
    from haute._git_state import read_trash, trash_entry_branch

    # The trash, newest deletion first.
    deleted: list[GitDeletedBranch] = []
    for entry_id, entry in reversed(list(read_trash(project_root).items())):
        deleted_at = entry.get("deleted_at")
        deleted.append(
            GitDeletedBranch(
                id=entry_id,
                branch=trash_entry_branch(entry_id, entry),
                deleted_at=deleted_at if isinstance(deleted_at, str) else None,
                was_archived=bool(entry.get("was_archived")),
            )
        )
    from haute._git_remote import _known_default, remote_branches

    remotes = _remote_names(cwd)
    return GitWorkingBranchesResponse(
        current=current,
        branches=entries,
        deleted=deleted,
        remote_branches=remote_branches(cwd, remotes=remotes, local=set(tips)),
        remotes=[
            GitKnownRemote(name=name, default_branch=_known_default(name, cwd)) for name in remotes
        ],
    )
