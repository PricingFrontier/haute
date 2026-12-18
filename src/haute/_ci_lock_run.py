"""The package lock a GitHub Actions run of the analyst's own commit kept, read through
GitHub's API with the analyst's own sign-in (specs/git-integration, The lock a CI run kept;
second branch review P04-1).

The generated Package lock workflow (``.github/workflows/lock.yml``) runs ``haute ci lock`` on
each push of a branch that changes the project's packages, and keeps the lock it made with the
run as the artifact ``haute-lock-<attempt>``. A push's run executes the pushed commit's own
workflow file, with no merge, and GitHub writes a run's artifacts from that run's own jobs
alone: a run of a commit the analyst's working branch holds made its lock running code from the
analyst's own history. A pull request's run executes the pull request merged with ``main``,
whose workflow someone else may have changed, so it is never read, nor is a run started any
other way.

Everything read is held to what the generated workflow writes. An answer missing a field the
reading needs, or holding one of another type, and every request that fails, is
:class:`CiLockNotTakenError` in words; an exception of any other kind is a defect of Haute's
and propagates. The sign-in is the one Git holds for github.com (``git credential fill``, never
interactive), sent as Basic as Git sends it, to ``api.github.com`` alone, and taken out of
every message.
"""

from __future__ import annotations

import base64
import io
import json
import re
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlencode, urlsplit

from haute._ci_pipeline import API_TIMEOUT_SECONDS, _NoRedirect
from haute._ci_secrets import github_repository
from haute._credential_security import redact_sensitive_text
from haute._git_core import _is_ancestor, _is_full_sha, _remote_env, _run_git_process
from haute._logging import get_logger
from haute._package_lock import CI_LOCK_FOLDER, KEY_FILE
from haute._scaffold import _GITHUB_LOCK_WORKFLOW
from haute._scaffold_files import REQUIREMENTS_LOCK_FILE
from haute.errors import HauteError

__all__ = ["CiLockNotTakenError", "RunLock", "run_lock"]

logger = get_logger(component="ci.lock_run")

#: At most this many runs that meet the rules are looked at, newest first, and no listing is
#: read past this many pages: the newest finished run decides, so only runs under way are
#: passed over, and a longer search would hold the Push.
_RUNS_READ = 20
#: The most of an artifact's zip read into memory.
_ZIP_LIMIT = 64 * 1024 * 1024
#: The most of one file in the zip read, as it inflates.
_FILE_LIMIT = 32 * 1024 * 1024

_API_HOST = "api.github.com"
_PAGE_SIZE = 100
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
# How much of a refusal's body is read for its message.
_REFUSAL_LIMIT_BYTES = 64 * 1024
#: The two lock files and the key: the artifact's whole content.
_LOCK_FILES = ("uv.lock", REQUIREMENTS_LOCK_FILE)
_MEMBERS = (*_LOCK_FILES, KEY_FILE)
_ARTIFACT = re.compile(rf"{re.escape(CI_LOCK_FOLDER)}-([1-9][0-9]*)")
_KEY = re.compile(rb"[0-9a-f]{64}\n")
_FILE_TYPE = 0o170000
_SYMLINK = 0o120000
_NOT_READ = "so the package lock CI made was not read"


class CiLockNotTakenError(HauteError):
    """The lock a CI run kept could not be read, or was made for other files than the
    project's: the message says why and what to do, and holds no credential."""


@dataclass(frozen=True)
class RunLock:
    """The lock a run kept: its *key*, the two lock files' bytes by name, the *commit* the
    run was of, and the *run* it was read from, named for the log and the messages."""

    key: str
    files: Mapping[str, bytes]
    commit: str
    run: str


# ── The sign-in Git holds ──────────────────────────────────────────


def _credential_question(remote_url: str, repository: str) -> dict[str, str]:
    """What ``git credential fill`` is asked for: ``https://github.com/<path>`` of the
    remote's repository, an ssh remote's too; an https remote's own path and user name, as Git
    asks for them when it reaches the remote."""
    asked = {"protocol": "https", "host": "github.com", "path": f"{repository}.git"}
    parts = urlsplit(remote_url) if "://" in remote_url else None
    if parts is not None and parts.scheme.lower() == "https":
        asked["path"] = unquote(parts.path).strip("/") or asked["path"]
        if parts.username:
            asked["username"] = unquote(parts.username)
    return asked


def _git_credential(question: Mapping[str, str], cwd: Path) -> tuple[str, str] | None:
    """The user name and password Git holds for *question* (``git credential fill``), run
    under the remote environment, which lets nothing ask the analyst, with a deadline.
    ``None`` for a fill that fails, does not finish or answers no password: no sign-in. It
    never approves or rejects a credential, so the analyst's stored sign-ins stay as they
    are, and its answer is never logged."""
    if any("\n" in value or "\0" in value for value in question.values()):
        return None
    asked = "".join(f"{name}={value}\n" for name, value in question.items()) + "\n"
    try:
        result = _run_git_process(
            "credential",
            "fill",
            binary=True,
            cwd=cwd,
            env=_remote_env(cwd),
            timeout=API_TIMEOUT_SECONDS,
            input=asked.encode("utf-8"),
        )
    except OSError:  # a timeout is an OSError
        logger.warning("ci_lock_sign_in_unanswered")
        return None
    if result.returncode != 0:
        return None
    try:
        answer = result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None
    fields: dict[str, str] = {}
    for line in answer.splitlines():
        name, equals, value = line.partition("=")
        if equals:
            fields.setdefault(name, value)
    password = fields.get("password")
    if not password:
        return None
    return fields.get("username", ""), password


# ── GitHub's API ───────────────────────────────────────────────────


def _open(request: urllib.request.Request) -> Any:
    """*request* answered, no redirect followed: a redirect is an answer
    (:class:`urllib.error.HTTPError`), the next hop the caller's to judge."""
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=API_TIMEOUT_SECONDS)


def _bounded(response: Any, run: str) -> bytes:
    """*response*'s body, an artifact's zip, refused past :data:`_ZIP_LIMIT`."""
    data: bytes = response.read(_ZIP_LIMIT + 1)
    if len(data) > _ZIP_LIMIT:
        raise CiLockNotTakenError(
            f"The lock CI kept with {run} is larger than {_ZIP_LIMIT // (1024 * 1024)} MiB, "
            "more than haute ci lock writes, so it was not brought in."
        )
    return data


def _message(exc: urllib.error.HTTPError) -> str:
    """The ``message`` a refusal's JSON body holds, else nothing."""
    try:
        answer = json.loads(exc.read(_REFUSAL_LIMIT_BYTES).decode("utf-8"))
    except (OSError, ValueError):
        return ""
    found = answer.get("message") if isinstance(answer, dict) else None
    return found.strip() if isinstance(found, str) else ""


def _unreachable(exc: BaseException, where: str) -> CiLockNotTakenError:
    reason = getattr(exc, "reason", exc)
    return CiLockNotTakenError(
        f"{where} could not be reached, {_NOT_READ}: {reason}. Push again once it can be."
    )


class _GitHub:
    """GitHub's API for *repository* (``OWNER/REPO``), asked with the sign-in Git holds."""

    def __init__(self, repository: str, username: str, password: str) -> None:
        self.repository = repository
        pair = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
        self._authorization = f"Basic {pair}"
        #: Every form of the credential a message could repeat.
        self.secrets = (password, pair)

    def _refused(self, exc: urllib.error.HTTPError) -> CiLockNotTakenError:
        if exc.code in _REDIRECTS:
            return CiLockNotTakenError(
                f"GitHub answered with a redirect (HTTP {exc.code}), which Push does not "
                f"follow with your sign-in, {_NOT_READ}."
            )
        if exc.code in (401, 403, 404):
            # A 404 is GitHub's answer for a repository the sign-in may not see.
            return CiLockNotTakenError(
                "GitHub did not let the sign-in Git holds for github.com read the repository's "
                f"workflow runs (HTTP {exc.code}): press Sign in, then Push again."
            )
        said = _message(exc)
        return CiLockNotTakenError(
            f"GitHub answered HTTP {exc.code}{f': {said}' if said else ''}, {_NOT_READ}. "
            "Push again later."
        )

    def get(self, path: str, query: Mapping[str, str]) -> Any:
        """GitHub's answer to ``GET`` *path* with *query*, as parsed JSON."""
        url = f"https://{_API_HOST}{path}"
        if query:
            url = f"{url}?{urlencode(query)}"
        request = urllib.request.Request(
            url,
            headers={
                "Authorization": self._authorization,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with _open(request) as response:
                body = response.read()
        except urllib.error.HTTPError as exc:
            raise self._refused(exc) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise _unreachable(exc, "GitHub") from None
        try:
            return json.loads(body.decode("utf-8"))
        except ValueError:
            raise CiLockNotTakenError(
                f"GitHub answered with something other than JSON, {_NOT_READ}."
            ) from None

    def listing(self, path: str, query: Mapping[str, str], field: str) -> tuple[list[Any], bool]:
        """The entries of the listing at *path* under *field*, read a page at a time to its
        end or to :data:`_RUNS_READ` pages, and whether entries were left unread."""
        entries: list[Any] = []
        for page in range(1, _RUNS_READ + 1):
            answer = self.get(path, {**query, "per_page": str(_PAGE_SIZE), "page": str(page)})
            total = _field(answer, "total_count", int)
            items = _field(answer, field, list)
            entries.extend(items)
            if not items or len(entries) >= total:
                return entries, False
        return entries, True

    def artifact_zip(self, artifact_id: int, run: str) -> bytes:
        """The zip of artifact *artifact_id*, kept with *run*: asked of GitHub with the
        sign-in, and its one redirect followed over https, without it."""
        url = f"https://{_API_HOST}/repos/{self.repository}/actions/artifacts/{artifact_id}/zip"
        request = urllib.request.Request(url, headers={"Authorization": self._authorization})
        try:
            with _open(request) as response:
                return _bounded(response, run)
        except urllib.error.HTTPError as exc:
            if exc.code not in _REDIRECTS:
                raise self._refused(exc) from None
            location = exc.headers.get("Location") or ""
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise _unreachable(exc, "GitHub") from None
        where = urlsplit(location)
        if where.scheme != "https" or not where.hostname:
            raise CiLockNotTakenError(
                f"GitHub sent the lock CI kept with {run} to an address that is not https, so "
                "it was not read."
            )
        try:
            with _open(urllib.request.Request(location)) as response:
                return _bounded(response, run)
        except urllib.error.HTTPError as exc:
            if exc.code in _REDIRECTS:
                raise CiLockNotTakenError(
                    f"GitHub redirected the lock CI kept with {run} a second time, which Push "
                    "does not follow, so it was not read."
                ) from None
            raise CiLockNotTakenError(
                f"GitHub's storage answered HTTP {exc.code} for the lock CI kept with {run}, "
                "so it was not read. Push again later."
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise _unreachable(exc, "GitHub's storage") from None


def _field(entry: Any, name: str, kind: type, *, who: str = "GitHub") -> Any:
    """*entry*'s *name*, of *kind*; one missing or of another type is
    :class:`CiLockNotTakenError`, naming *who* answered. A bool is not an int."""
    value = entry.get(name) if isinstance(entry, dict) else None
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise CiLockNotTakenError(
            f"{who} answered without the {name} Push reads, or with one of another kind, "
            f"{_NOT_READ}."
        )
    return value


def _created(run: Any) -> datetime:
    """When *run* was created, read from its ``created_at``: a time with its zone, as GitHub
    gives every one, so any two compare."""
    try:
        created = datetime.fromisoformat(_field(run, "created_at", str))
    except ValueError:
        created = None
    if created is None or created.tzinfo is None:
        raise CiLockNotTakenError(
            f"GitHub answered a run's created_at in another form than a time, {_NOT_READ}."
        )
    return created


def _head_commit(run: Any) -> str:
    """The commit *run* ran, a full commit id."""
    sha = _field(run, "head_sha", str)
    if not _is_full_sha(sha):
        raise CiLockNotTakenError(
            f"GitHub answered a run's head_sha in another form than a commit id, {_NOT_READ}."
        )
    return str(sha)


def _of_the_branch(run: Any, repository: str, working: str) -> bool:
    """Whether *run* is the Package lock workflow's, started by a push to *working* within
    *repository*: a pull request's run executes a merge with ``main``, whose workflow file
    someone else may have changed, and a run of another event or file is not this one."""
    event: str = _field(run, "event", str)
    workflow: str = _field(run, "path", str)
    branch: str = _field(run, "head_branch", str)
    head: str = _field(_field(run, "head_repository", dict), "full_name", str)
    return (
        event == "push"
        and workflow == _GITHUB_LOCK_WORKFLOW
        and branch == working
        and head.casefold() == repository.casefold()
    )


def _attempt(name: str) -> int | None:
    """The attempt *name*, an artifact's, was kept by: the *n* of ``haute-lock-<n>``;
    ``None`` for an artifact of any other name."""
    named = _ARTIFACT.fullmatch(name)
    return None if named is None else int(named[1])


def _lock_artifact(artifacts: list[Any]) -> int | None:
    """The id of the lock among a run's *artifacts*: of those named ``haute-lock-<n>`` and
    not expired, the one of the highest *n*, its latest attempt's."""
    best: tuple[int, int] | None = None
    for artifact in artifacts:
        attempt = _attempt(_field(artifact, "name", str))
        if attempt is None or _field(artifact, "expired", bool):
            continue
        if best is None or attempt > best[0]:
            best = (attempt, _field(artifact, "id", int))
    return None if best is None else best[1]


def _finished_run_lock(github: _GitHub, run: Any, commit: str) -> RunLock | None:
    """The lock *run*, the newest finished Package lock run of a commit the branch holds,
    kept. ``None`` when it succeeded: the check passes on a current lock, and the workflow
    keeps one only when its job fails. ``None`` too when it failed or was cancelled before
    keeping one: its log says why, and the pull request's check fails."""
    if _field(run, "conclusion", str) == "success":
        return None
    run_id = _field(run, "id", int)
    label = f"run {run_id} of {github.repository}"
    artifacts, _ = github.listing(
        f"/repos/{github.repository}/actions/runs/{run_id}/artifacts", {}, "artifacts"
    )
    chosen = _lock_artifact(artifacts)
    if chosen is None:
        return None
    key, files = _lock_files(github.artifact_zip(chosen, label), label)
    logger.info("ci_lock_run_read", run=label, commit=commit)
    return RunLock(key=key, files=files, commit=commit, run=label)


def _github_run_lock(github: _GitHub, working: str, project_root: Path) -> RunLock | None:
    """The lock the newest finished Package lock run of a commit the clone's *working*
    branch holds kept, or ``None`` when it kept none (:func:`_finished_run_lock`). Runs are
    looked at newest first (created, then id), passing over one whose commit the branch does
    not hold and one still under way. No older run is read past a finished one: its lock was
    made for files a later push replaced, whose key the files, changed since another way,
    may never match, and it would warn at every Push. A search that ends at
    :data:`_RUNS_READ` runs with more left unread is :class:`CiLockNotTakenError`, never
    ``None``."""
    runs, more = github.listing(
        f"/repos/{github.repository}/actions/workflows/{_GITHUB_LOCK_WORKFLOW.rsplit('/', 1)[1]}"
        "/runs",
        {"branch": working, "event": "push"},
        "workflow_runs",
    )
    candidates = [run for run in runs if _of_the_branch(run, github.repository, working)]
    candidates.sort(key=lambda run: (_created(run), _field(run, "id", int)), reverse=True)
    looked = 0
    for run in candidates:
        commit = _head_commit(run)
        # The run ran code from the analyst's own history only when the branch holds it.
        if not _is_ancestor(commit, f"refs/heads/{working}", cwd=project_root):
            continue
        if looked == _RUNS_READ:
            more = True
            break
        looked += 1
        # A run under way has kept nothing yet, and an older one may have kept the lock.
        if _field(run, "status", str) != "completed":
            continue
        return _finished_run_lock(github, run, commit)
    if more:
        raise CiLockNotTakenError(
            f"Push looked at the newest {_RUNS_READ} Package lock runs of the branch and none "
            "had finished: Push again once CI's Package lock run has finished."
        )
    return None


# ── The artifact ───────────────────────────────────────────────────


def _lock_files(data: bytes, run: str, *, under: str = "") -> tuple[str, dict[str, bytes]]:
    """The key and the two lock files *data*, an artifact's zip, holds: exactly what
    ``haute ci lock`` writes, ``uv.lock``, ``requirements.lock.txt`` and ``key``, at its root
    or in the one folder *under* where the provider zips an artifact inside a folder of its
    name, each once, each a file of at most :data:`_FILE_LIMIT` as it inflates, the lock files
    UTF-8 and the key 64 lowercase hex digits and a newline. Anything else is
    :class:`CiLockNotTakenError`, with nothing written."""
    held_as = {f"{under}/{name}" if under else name: name for name in _MEMBERS}

    def wrong() -> CiLockNotTakenError:
        return CiLockNotTakenError(
            f"The lock CI kept with {run} is not what haute ci lock writes, so it was not "
            "brought in."
        )

    read: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if sorted(member.filename for member in members) != sorted(held_as):
                raise wrong()
            for member in members:
                kind = (member.external_attr >> 16) & _FILE_TYPE
                if member.is_dir() or kind == _SYMLINK:
                    raise wrong()
                # Read to its end, so the CRC is checked, and never past the limit.
                with archive.open(member) as content:
                    held = content.read(_FILE_LIMIT + 1)
                if len(held) > _FILE_LIMIT:
                    raise wrong()
                read[held_as[member.filename]] = held
    # RuntimeError is zipfile's word for an encrypted member, NotImplementedError among it.
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError) as exc:
        raise wrong() from exc
    try:
        for name in _LOCK_FILES:
            read[name].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise wrong() from exc
    if _KEY.fullmatch(read[KEY_FILE]) is None:
        raise wrong()
    return read[KEY_FILE].decode("ascii").strip(), {name: read[name] for name in _LOCK_FILES}


# ── The lock a run kept ────────────────────────────────────────────


def run_lock(remote_url: str, working: str, project_root: Path) -> RunLock | None:
    """The lock ``haute ci lock`` kept with the newest Package lock run, started by a push to
    *working* on the GitHub repository at *remote_url*, of a commit the clone's *working*
    branch holds, read through GitHub's API with the sign-in Git holds; ``None`` when the
    newest such run to finish kept none (none ran, none has finished, the lock was current,
    or the run failed before making one). Every reading that
    fails is :class:`CiLockNotTakenError` in words, the credential taken out of them."""
    repository = github_repository(remote_url)
    if repository is None:
        raise CiLockNotTakenError("Push reads the lock CI made from github.com.")
    sign_in = _git_credential(_credential_question(remote_url, repository), project_root)
    if sign_in is None:
        over_ssh = "://" not in remote_url or urlsplit(remote_url).scheme.lower() == "ssh"
        raise CiLockNotTakenError(
            "This remote is reached over SSH, and reading the lock CI made needs Git's sign-in "
            "for github.com over HTTPS, which Git does not hold: set the remote's address to "
            "its https:// one (git remote set-url), press Sign in, then Push again."
            if over_ssh
            else "Git holds no sign-in for github.com to read the repository's workflow runs "
            "with: press Sign in, then Push again."
        )
    github = _GitHub(repository, *sign_in)
    try:
        return _github_run_lock(github, working, project_root)
    except CiLockNotTakenError as exc:
        raise CiLockNotTakenError(
            redact_sensitive_text(str(exc), known_secrets=github.secrets)
        ) from None
