"""The package lock a Package lock run of an Azure DevOps pipeline kept, read through Azure
DevOps' REST API, and the starting of such a run once a Push has landed
(specs/git-integration, The package lock CI made; specs/pipeline-config, ``[ci]
requirements_lock``).

A project whose computers bar uv has its lock made by CI. On Azure DevOps no push starts a
run for a working branch, so the generated ``azure-pipelines.yml`` takes a run parameter
(``haute._scaffold.AZURE_DEVOPS_LOCK_PARAMETER``) under which a run holds the one stage that
runs ``haute ci lock`` and keeps the lock it makes as the artifact ``haute-lock-<attempt>``.
The editor's Push starts that run (:func:`lock_run_after_push`) and a later Push reads the
lock from it (:func:`run_lock`).

Nothing on Azure DevOps proves which job kept a run's artifact: any project Contributor may
attach one to any build. That is accepted there (Ralph, 2026-12-17), so what is read is held
to everything else GitHub's is (``haute._ci_lock_run``): a run of the project's own pipeline,
of the working branch, of a commit the clone's working branch holds, and a zip that is
exactly what ``haute ci lock`` writes.

The sign-in is Git's for the remote first, sent as Git sends it, and the Azure CLI's when Git
holds none or Azure DevOps refuses it (Ralph, 2026-12-13). The token goes to ``dev.azure.com``
and to the one host under ``artifacts.visualstudio.com`` Azure DevOps sends an artifact's
download to, and is taken out of every message. Every failure here is
:class:`~haute._ci_lock_run.CiLockNotTakenError` in words; an exception of any other kind is a
defect of Haute's and propagates.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import quote, unquote, urlencode, urlsplit

from haute import _git
from haute._ci_lock_run import (
    _RUNS_READ,
    CiLockNotTakenError,
    RunLock,
    _attempt,
    _bounded,
    _field,
    _git_credential,
    _lock_files,
)
from haute._ci_pipeline import (
    _API_HOST,
    _API_VERSION,
    _EDITOR_STEP,
    _NOT_SIGNED_IN,
    API_TIMEOUT_SECONDS,
    PIPELINE_FILE,
    AzureRepository,
    CiPipelineError,
    _ask,
    _every,
    _NoRedirect,
    _Pipeline,
    _pipelines,
    _redacted,
    _refusal,
    _RefusedError,
    _repository_id,
    _Session,
    access_token,
    azure_repository,
    remote_pipeline,
    resolve_az,
)
from haute._git_core import _is_ancestor, _is_full_sha
from haute._git_package_lock import key_blobs
from haute._logging import get_logger
from haute._scaffold import AZURE_DEVOPS_LOCK_PARAMETER
from haute.schemas import GitPackageLock

__all__ = ["lock_run_after_push", "run_lock"]

logger = get_logger(component="ci.azure_lock_run")

_T = TypeVar("_T")

_WHO = "Azure DevOps"
#: The newest runs of the branch started by hand or through the API that are listed: the
#: Package lock runs are among them, with the runs that deploy a branch to the dev app.
_BUILDS_LISTED = 100
#: The hosts Azure DevOps sends an artifact's download to, which take the same sign-in.
_ARTIFACT_HOSTS = ".artifacts.visualstudio.com"
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
#: The answers that say a sign-in may not do this, on which the next sign-in is tried.
_SIGN_IN_REFUSED = _NOT_SIGNED_IN | {403}
#: The way without a sign-in that may read runs.
_BY_HAND = (
    "Or run the pipeline on Azure DevOps with Make the package lock ticked, and copy uv.lock "
    "and requirements.lock.txt from its haute-lock artifact into the project."
)


#: The pipeline file's declaration of the lock parameter, as ``haute ci update`` writes it.
_LOCK_PARAMETER_DECLARED = f"  - name: {AZURE_DEVOPS_LOCK_PARAMETER}\n"
_NO_LOCK_RUN = (
    f"{PIPELINE_FILE} on this branch was written before [ci] requirements_lock was on, so "
    "its pipeline has no Package lock run. Run `haute ci update`, commit what it changes, "
    "and Push again."
)


# ── The sign-in ────────────────────────────────────────────────────


def _credential_question(remote_url: str, repository: AzureRepository) -> dict[str, str]:
    """What ``git credential fill`` is asked for: the https address of the remote's
    repository, an ssh remote's too; an https remote's own host, path and user name, as Git
    asks for them when it reaches the remote."""
    path = f"{repository.organization}/{repository.project}/_git/{repository.name}"
    asked = {"protocol": "https", "host": _API_HOST, "path": path}
    parts = urlsplit(remote_url) if "://" in remote_url else None
    if parts is not None and parts.scheme.lower() == "https" and parts.hostname:
        asked["host"] = parts.hostname
        asked["path"] = unquote(parts.path).strip("/") or path
        if parts.username:
            asked["username"] = unquote(parts.username)
    return asked


def _signed_in(
    repository: AzureRepository,
    remote_url: str,
    project_root: Path,
    ask: Callable[[_Session], _T],
) -> _T:
    """*ask*'s answer under the first sign-in Azure DevOps lets do it: Git's for the remote,
    then the Azure CLI's. Git's is passed over when Git holds none or Azure DevOps answers
    that it may not (Git Credential Manager 2 holds a token for code alone). With neither,
    :class:`CiLockNotTakenError` says what each was refused and the way by hand. Any other
    refusal, and an Azure DevOps that cannot be reached, is one too, in its own words."""
    gits = "Git holds no sign-in for Azure DevOps."
    credential = _git_credential(_credential_question(remote_url, repository), project_root)
    if credential is not None:
        session = _Session(repository, credential[1], git_user=credential[0])
        try:
            return ask(session)
        except _RefusedError as exc:
            if exc.status not in _SIGN_IN_REFUSED:
                raise CiLockNotTakenError(str(exc)) from None
            gits = f"Azure DevOps refused the sign-in Git holds (HTTP {exc.status})."
        except CiPipelineError as exc:
            raise CiLockNotTakenError(str(exc)) from None
    try:
        session = _Session(repository, access_token(resolve_az(), project_root))
        return ask(session)
    except _RefusedError as exc:
        if exc.status not in _SIGN_IN_REFUSED:
            raise CiLockNotTakenError(str(exc)) from None
        clis = str(exc)
    except CiPipelineError as exc:
        clis = str(exc)
    raise CiLockNotTakenError(
        f"Push could not use the pipeline's runs on {repository.label} with a sign-in on "
        f"this computer. {gits} {clis} Then Push again. {_BY_HAND}"
    )


# ── The Package lock runs of a branch ──────────────────────────────


def _lock_runs(
    session: _Session, repository_id: str, pipelines: list[_Pipeline], working: str
) -> list[dict[str, Any]]:
    """The Package lock runs of *working* among the newest runs of *pipelines* started by
    hand or through the API, newest first: those started with the lock parameter on, of that
    branch, in this repository. A run of another kind is held to nothing."""
    answer, _ = _ask(
        session,
        "GET",
        "build/builds",
        query={
            "definitions": ",".join(str(pipeline.id) for pipeline in pipelines),
            "branchName": f"refs/heads/{working}",
            "reasonFilter": "manual",
            "queryOrder": "queueTimeDescending",
            "$top": str(_BUILDS_LISTED),
        },
    )
    listed = _field(answer, "value", list, who=_WHO)
    ours = {pipeline.id for pipeline in pipelines}
    runs = []
    for run in listed:
        parameters = run.get("templateParameters") if isinstance(run, dict) else None
        ticked = isinstance(parameters, dict) and parameters.get(AZURE_DEVOPS_LOCK_PARAMETER)
        if not isinstance(ticked, str) or ticked.lower() != "true":
            continue
        definition = _field(_field(run, "definition", dict, who=_WHO), "id", int, who=_WHO)
        held_in = _field(_field(run, "repository", dict, who=_WHO), "id", str, who=_WHO)
        branch = _field(run, "sourceBranch", str, who=_WHO)
        if (
            definition in ours
            and held_in.casefold() == repository_id.casefold()
            and branch == f"refs/heads/{working}"
        ):
            runs.append(run)
    return sorted(runs, key=lambda run: _field(run, "id", int, who=_WHO), reverse=True)


def _commit(run: Any) -> str:
    """The commit *run* ran, a full commit id."""
    sha = _field(run, "sourceVersion", str, who=_WHO)
    if not _is_full_sha(sha):
        raise CiLockNotTakenError(
            "Azure DevOps answered a run's sourceVersion in another form than a commit id, so "
            "the package lock CI made was not read."
        )
    return str(sha)


def _label(session: _Session, run: Any) -> str:
    return f"run {_field(run, 'id', int, who=_WHO)} of {session.repository.label}"


def _lock_artifact(session: _Session, run: Any) -> str | None:
    """The name of the lock among *run*'s artifacts: of those named ``haute-lock-<n>``, the
    one of the highest *n*, its latest attempt's."""
    run_id = _field(run, "id", int, who=_WHO)
    artifacts = _every(session, f"build/builds/{run_id}/artifacts", {}, "a run's artifacts")
    best: tuple[int, str] | None = None
    for artifact in artifacts:
        name = _field(artifact, "name", str, who=_WHO)
        attempt = _attempt(name)
        if attempt is not None and (best is None or attempt > best[0]):
            best = (attempt, name)
    return None if best is None else best[1]


# ── The artifact's zip ─────────────────────────────────────────────


def _open(request: urllib.request.Request) -> Any:
    """*request* answered, no redirect followed: a redirect is an answer, the next hop this
    module's to judge."""
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=API_TIMEOUT_SECONDS)


def _hop(session: _Session, url: str, run: str) -> bytes | str:
    """The zip *url* answers with under *session*'s sign-in, or where it redirects to. An
    answer that the sign-in may not read it is :class:`_RefusedError`, as for any other
    request, so the next sign-in is tried (:func:`_signed_in`)."""
    # A sign-in the host does not accept is then answered 401, not sent to a sign-in page.
    headers = {"Authorization": session.authorization, "X-TFS-FedAuthRedirect": "Suppress"}
    try:
        with _open(urllib.request.Request(url, headers=headers)) as response:
            return _bounded(response, run)
    except urllib.error.HTTPError as exc:
        if exc.code in _REDIRECTS:
            return str(exc.headers.get("Location") or "")
        if exc.code in _SIGN_IN_REFUSED:
            raise _refusal(session, exc) from None
        raise CiLockNotTakenError(
            f"Azure DevOps answered HTTP {exc.code} for the lock CI kept with {run}, so it "
            "was not read. Push again later."
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = _redacted(str(getattr(exc, "reason", exc)), *session.secrets)
        raise CiLockNotTakenError(
            f"The lock CI kept with {run} could not be downloaded, so it was not read: "
            f"{reason}. Push again once it can be."
        ) from None


def _artifact_zip(session: _Session, run_id: int, name: str, run: str) -> bytes:
    """The zip of *run*'s artifact *name*. Azure DevOps answers the request with a redirect
    to its artifact host, which takes the same sign-in and answers with the zip. That one
    redirect is followed, to an https address of that host alone; any other address, and any
    further redirect, is refused, the sign-in going nowhere else."""
    organization = quote(session.repository.organization, safe="")
    project = quote(session.repository.project, safe="")
    asked = urlencode({"artifactName": name, "$format": "zip", "api-version": _API_VERSION})
    url = f"https://{_API_HOST}/{organization}/{project}/_apis/build/builds/{run_id}/artifacts"

    def refused(why: str) -> CiLockNotTakenError:
        return CiLockNotTakenError(
            f"Azure DevOps sent the lock CI kept with {run} {why}, which Push does not "
            "follow, so it was not read."
        )

    answer = _hop(session, f"{url}?{asked}", run)
    if isinstance(answer, bytes):
        return answer
    where = urlsplit(answer)
    host = (where.hostname or "").lower()
    if where.scheme != "https" or not host.endswith(_ARTIFACT_HOSTS):
        raise refused("to an address that is not Azure DevOps' artifact host")
    answer = _hop(session, answer, run)
    if isinstance(answer, bytes):
        return answer
    raise refused("through a second redirect")


# ── Reading the lock a run kept ────────────────────────────────────


def _finished_run_lock(session: _Session, run: Any, commit: str) -> RunLock | None:
    """The lock *run*, the newest finished Package lock run of a commit the branch holds,
    kept. ``None`` when it succeeded, the lock being current, and when it failed or was
    cancelled before keeping one."""
    if _field(run, "result", str, who=_WHO) == "succeeded":
        return None
    name = _lock_artifact(session, run)
    if name is None:
        return None
    label = _label(session, run)
    data = _artifact_zip(session, _field(run, "id", int, who=_WHO), name, label)
    key, files = _lock_files(data, label, under=name)
    logger.info("ci_lock_run_read", run=label, commit=commit)
    return RunLock(key=key, files=files, commit=commit, run=label)


def _read(session: _Session, path: str, working: str, project_root: Path) -> RunLock | None:
    """The lock the newest finished Package lock run of a commit the clone's *working*
    branch holds kept, as ``haute._ci_lock_run._github_run_lock`` reads GitHub's: a run of a
    commit the branch does not hold and one still under way are passed over, and no older
    run is read past a finished one."""
    repository_id = _repository_id(session)
    pipelines = _pipelines(session, repository_id, path)
    if not pipelines:
        return None
    looked = 0
    for run in _lock_runs(session, repository_id, pipelines, working):
        commit = _commit(run)
        if not _is_ancestor(commit, f"refs/heads/{working}", cwd=project_root):
            continue
        if looked == _RUNS_READ:
            raise CiLockNotTakenError(
                f"Push looked at the newest {_RUNS_READ} Package lock runs of the branch and "
                "none had finished: Push again once CI's Package lock run has finished."
            )
        looked += 1
        if _field(run, "status", str, who=_WHO) != "completed":
            continue
        return _finished_run_lock(session, run, commit)
    return None


def run_lock(remote_url: str, working: str, project_root: Path) -> RunLock | None:
    """The lock ``haute ci lock`` kept with the newest finished Package lock run of *working*
    on the Azure Repos repository at *remote_url*, of a commit the clone's *working* branch
    holds; ``None`` when that run kept none (the lock was current, or the run failed before
    making one), when none has finished, and when the branch holds no pipeline file or no
    pipeline runs it. Every reading that fails is :class:`CiLockNotTakenError` in words."""
    repository = azure_repository(remote_url)
    if repository is None:
        raise CiLockNotTakenError(
            "Push reads the lock Azure DevOps' CI made from a repository in Azure Repos, "
            "which this remote is not."
        )
    published = _git.branch_file(working, PIPELINE_FILE, project_root)
    if published is None:
        return None
    path = published[1]
    return _signed_in(
        repository,
        remote_url,
        project_root,
        lambda session: _read(session, path, working, project_root),
    )


# ── Starting a run once a Push has landed ──────────────────────────


def _pending(reason: str) -> GitPackageLock:
    return GitPackageLock(state="pending", reason=reason)


def _start(session: _Session, pipeline: _Pipeline, working: str, commit: str) -> int:
    """Start a Package lock run of *pipeline*, of *commit* by its id on *working*; its id."""
    answer, _ = _ask(
        session,
        "POST",
        "build/builds",
        body={
            "definition": {"id": pipeline.id},
            "sourceBranch": f"refs/heads/{working}",
            "sourceVersion": commit,
            "templateParameters": {AZURE_DEVOPS_LOCK_PARAMETER: "true"},
        },
    )
    run_id: int = _field(answer, "id", int, who=_WHO)
    logger.info("ci_lock_run_started", run=run_id, commit=commit, branch=working)
    return run_id


def _after_push(
    session: _Session, path: str, working: str, tip: str, project_root: Path
) -> GitPackageLock | None:
    """What became of the branch's lock run once *tip* was pushed. The newest Package lock
    run of a commit *tip* holds decides, whatever its state: only such a run's lock is one a
    Push reads (:func:`_read`), so a run of a commit the branch no longer holds, as after it
    was rebased and pushed over outside Haute, awaits and spares nothing. One of a commit
    that holds the three files as *tip* does is that state's run, awaited while it is under
    way and nothing to say once it found the lock current or kept one; any other, or none,
    has a run started of *tip*. A run of the same files that finished without a lock and
    without finding it current locked nothing, so another is started and the Push says the
    earlier one failed. One that has not started, of a commit whose pipeline file is not
    *tip*'s, is not awaited either (:func:`_waits_on_another_pipeline_file`): another is
    started, and the earlier one is left as it is."""
    label = session.repository.label
    repository_id = _repository_id(session)
    pipelines = _pipelines(session, repository_id, path)
    if not pipelines:
        raise CiLockNotTakenError(
            f"No pipeline runs {path} on {label} yet, so CI's Package lock run could not be "
            "started. Once someone allowed to has made the pipeline, Push again."
        )
    newest = next(
        (
            run
            for run in _lock_runs(session, repository_id, pipelines, working)
            if _is_ancestor(_commit(run), tip, cwd=project_root)
        ),
        None,
    )
    earlier = ""
    if newest is not None and key_blobs(_commit(newest), project_root) == key_blobs(
        tip, project_root
    ):
        status = _field(newest, "status", str, who=_WHO)
        if _waits_on_another_pipeline_file(newest, status, tip, project_root):
            earlier = (
                f"CI's Package lock run ({_label(session, newest)}) has not started, and "
                f"{PIPELINE_FILE} has changed since the commit it is of, so "
            )
        elif status != "completed":
            # True of a run that makes a lock and of one that checks the lock a Push has
            # just brought in, which the branch's files alone do not tell apart.
            # Azure DevOps answers notStarted alike for a run no build machine has taken
            # and one waiting for permission to use the pool (rehearsed 2026-12-18).
            waits = (
                "has not started: no build machine has taken it yet, or it waits for "
                "permission to use the agent pool, which someone who looks after the pool "
                "gives on the run's page"
                if status == "notStarted"
                else "has not finished"
            )
            return _pending(
                f"CI's Package lock run ({_label(session, newest)}) {waits}. If it makes a "
                "lock, the next Push after it has finished brings it in."
            )
        elif _field(newest, "result", str, who=_WHO) == "succeeded":
            return None
        elif _lock_artifact(session, newest) is not None:
            return None
        else:
            earlier = (
                f"CI's Package lock run ({_label(session, newest)}) failed before it made a "
                "lock, as its log on Azure DevOps says, so "
            )
    pipeline = next((pipeline for pipeline in pipelines if pipeline.runs), None)
    if pipeline is None:
        raise CiLockNotTakenError(
            f"The pipeline {pipelines[0].name} on {label} is {pipelines[0].status}, so CI's "
            "Package lock run could not be started. Once it is enabled, Push again."
        )
    run_id = _start(session, pipeline, working, tip)
    started = "another" if earlier else "CI's Package lock run"
    return _pending(
        f"{earlier}Push started {started} (run {run_id} of {label}). Push again once it has "
        "finished, in a few minutes, to bring the lock in."
    )


def _waits_on_another_pipeline_file(run: Any, status: str, tip: str, project_root: Path) -> bool:
    """Whether *run*, its *status* ``notStarted``, is of a commit whose pipeline file is not
    *tip*'s. Azure DevOps runs a commit's own pipeline file, so the run waits on the agent
    pool that file names, for a build machine or for permission to use it, and the branch
    has since changed the file: the pool, as ``haute ci update`` writes one newly set, may
    be what changed, in which case the wait never ends. A run that has started is awaited
    whatever its file: an agent has it, and it locks the same three files."""
    if status != "notStarted":
        return False
    return _git.commit_file(_commit(run), PIPELINE_FILE, project_root) != _git.commit_file(
        tip, PIPELINE_FILE, project_root
    )


def lock_run_after_push(
    remote: str, project_root: Path, working: str, tip: str
) -> GitPackageLock | None:
    """Start CI's Package lock run of *tip*, the commit a Push has landed on *remote*'s
    Azure Repos repository as *working*, where the branch needs one (:func:`_after_push`),
    and say what is awaited. The branch and the commit are the Push's own: the clone's
    working branch may be another by now, or hold a commit no Push has sent. ``None`` where
    there is nothing to say, and for a remote no pipeline applies to
    (``haute._ci_pipeline.remote_pipeline``). A run that could not be read or started is
    ``not-taken`` with why and what to do, never a raise: the push has landed."""
    found = remote_pipeline(remote, project_root, tip)
    url = _git.remote_url(remote, cwd=project_root)
    published = _git.commit_file(tip, PIPELINE_FILE, project_root)
    if found is None or url is None or published is None:
        return None
    if _LOCK_PARAMETER_DECLARED not in published[0]:
        # Started with a parameter the file does not declare, Azure DevOps refuses the run.
        return GitPackageLock(state="not-taken", reason=_NO_LOCK_RUN)
    path = found.path
    try:
        with _EDITOR_STEP:
            return _signed_in(
                found.repository,
                url,
                project_root,
                lambda session: _after_push(session, path, working, tip, project_root),
            )
    except CiLockNotTakenError as exc:
        logger.warning("ci_lock_run_not_started", remote=remote, error=str(exc))
        return GitPackageLock(state="not-taken", reason=_redacted(str(exc)))
