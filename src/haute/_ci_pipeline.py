"""The Azure DevOps pipeline of a project's ``azure-pipelines.yml``, and the policy that runs
it on pull requests, made by the editor's Push.

GitHub runs a committed workflow on a pull request by itself. Azure DevOps runs
``azure-pipelines.yml`` only once a pipeline is registered for it, and on a pull request
only through a build validation policy on the target branch: Azure Repos ignores the file's
``pr:`` trigger. Neither is in the repository, and a repository without them fails nothing:
its pull requests are simply not checked. A Push that lands on an Azure Repos repository
therefore makes the two where they are absent and reports what it found
(:func:`pipeline_after_push`). One that is there is never altered, and none of it fails the
push.

This module is the Azure CLI's subprocess chokepoint (docs/PLATFORM_DIVERGENCE.md §3):
:func:`resolve_az` finds ``az`` on ``PATH`` and :func:`access_token` asks it, under a
timeout, for a token of its sign-in (``az login``) that Azure DevOps accepts. Azure DevOps'
REST API is asked with that token (:func:`_ask`), which goes to ``dev.azure.com`` alone,
follows no redirect and is redacted from every message.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import quote, unquote, urlencode, urlsplit

from haute import _git
from haute._logging import get_logger
from haute.errors import HauteError

if TYPE_CHECKING:
    from haute.schemas import GitCiPipeline

logger = get_logger(component="ci.pipeline")

#: The file Azure DevOps runs, by its path from the project's root.
PIPELINE_FILE = "azure-pipelines.yml"

#: How long ``az`` may take to answer with a token before it counts as failed.
AZ_TIMEOUT_SECONDS = 30
#: How long one request to Azure DevOps may take. The step runs after a Push has landed, in
#: the Push's own request, so each wait is short.
API_TIMEOUT_SECONDS = 20

# Azure DevOps' application in Microsoft Entra ID: the resource a token is asked for.
_AZURE_DEVOPS_RESOURCE = "499b84ac-1321-427f-aa17-267ca6975798"
# Errors only, and no colour codes in them.
_AZ_ENV = {"AZURE_CORE_ONLY_SHOW_ERRORS": "true", "AZURE_CORE_NO_COLOR": "true"}

_API_HOST = "dev.azure.com"
_API_VERSION = "7.1"
# The policy type Azure DevOps calls Build, in every organization: a branch's build
# validation.
_BUILD_POLICY_TYPE = "0609b952-1397-4640-95ec-e00a01b2c241"
# What a pull request shows the check as: the stage of Haute's pipeline that runs on one.
_POLICY_NAME = "Validate"
# How much of a refusal's body is read for its message.
_REFUSAL_LIMIT_BYTES = 64 * 1024
# The answers that mean the token was not accepted. With the redirect to a sign-in page
# suppressed Azure DevOps answers 401; a proxy that drops the header leaves the redirect.
_NOT_SIGNED_IN = frozenset({301, 302, 303, 307, 308, 401})

_SSH_HOSTS = frozenset({"ssh.dev.azure.com", "vs-ssh.visualstudio.com"})
_LEGACY_SUFFIX = ".visualstudio.com"
_SCP_LIKE = re.compile(r"(?:[^@/:]+@)?(?P<host>[^/:]+):(?P<path>.+)")
_ORGANIZATION = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
# A project's or a repository's name: anything but a path separator or a control character.
_NAME = re.compile(r"[^/\\\x00-\x1f\x7f]+")

Part = Literal["pipeline", "policy"]

# The editor's steps run one at a time, so two Pushes never make the same pipeline twice.
_EDITOR_STEP = threading.Lock()


class CiPipelineError(HauteError):
    """A step toward the pipeline or its policy that could not be taken.

    The message says why and what to do, and never holds the token.
    """


class _RefusedError(CiPipelineError):
    """Azure DevOps answered a request with the HTTP *status* of a refusal."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


# ── The repository a remote names ───────────────────────────────────


@dataclass(frozen=True)
class AzureRepository:
    """A repository in Azure Repos: its organization, its project and its own name."""

    organization: str
    project: str
    name: str

    @property
    def label(self) -> str:
        """``ORGANIZATION/PROJECT/REPOSITORY``, as a report names it."""
        return f"{self.organization}/{self.project}/{self.name}"

    def same_as(self, other: AzureRepository | None) -> bool:
        """Whether *other* is this repository: Azure DevOps' names disregard case."""
        return other is not None and self.label.casefold() == other.label.casefold()


def _https_names(host: str, segments: list[str]) -> tuple[str, str, str] | None:
    """The names an ``https://`` URL's *host* and path *segments* hold, else ``None``."""
    if host == _API_HOST:
        organization, rest = segments[0], segments[1:]
    elif host.endswith(_LEGACY_SUFFIX):
        organization = host.removesuffix(_LEGACY_SUFFIX)
        rest = segments[1:] if segments[:1] == ["DefaultCollection"] else segments
    else:
        return None
    if len(rest) == 3 and rest[1] == "_git":
        return organization, rest[0], rest[2]
    # The repository named as its project is: Azure DevOps leaves the project out.
    if len(rest) == 2 and rest[0] == "_git":
        return organization, rest[1], rest[1]
    return None


def _ssh_names(host: str, segments: list[str]) -> tuple[str, str, str] | None:
    """The names an ssh URL's *host* and path *segments* hold, else ``None``."""
    if host not in _SSH_HOSTS or len(segments) != 4 or segments[0] != "v3":
        return None
    return segments[1], segments[2], segments[3]


def azure_repository(url: str) -> AzureRepository | None:
    """The repository in Azure Repos a remote URL names, else ``None``.

    Reads ``https://dev.azure.com/ORG/PROJECT/_git/REPO`` and the older
    ``https://ORG.visualstudio.com/[DefaultCollection/]PROJECT/_git/REPO``, either without
    its project for the repository named as its project is; and over ssh
    ``git@ssh.dev.azure.com:v3/ORG/PROJECT/REPO``, scp-like or as an ``ssh://`` URL, on
    ``vs-ssh.visualstudio.com`` too. Userinfo, a port and a trailing ``/`` are dropped and
    each name's percent-encoding read. Another host (Azure DevOps Server's among them), a
    local path or another shape names none.
    """
    if "://" in url:
        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").lower()
        except ValueError:
            return None
        scheme = parts.scheme.lower()
        if scheme not in ("https", "ssh"):
            return None
        path, over_ssh = parts.path, scheme == "ssh"
    else:
        scp = _SCP_LIKE.fullmatch(url)
        if scp is None:
            return None
        host, path, over_ssh = scp["host"].lower(), scp["path"], True
    try:
        segments = [unquote(segment, errors="strict") for segment in path.strip("/").split("/")]
    except UnicodeDecodeError:
        return None
    names = _ssh_names(host, segments) if over_ssh else _https_names(host, segments)
    if names is None:
        return None
    organization, project, name = names
    if not _ORGANIZATION.fullmatch(organization):
        return None
    if not all(_NAME.fullmatch(part) and part not in (".", "..") for part in (project, name)):
        return None
    return AzureRepository(organization, project, name)


# ── The Azure CLI ───────────────────────────────────────────────────


def resolve_az() -> str:
    """The Azure CLI on ``PATH``."""
    found = shutil.which("az")
    if found is None:
        raise CiPipelineError(
            "The Azure CLI (az) is not installed: install it from "
            "https://learn.microsoft.com/cli/azure/install-azure-cli and run `az login`."
        )
    return found


def access_token(az: str, project_dir: Path) -> str:
    """A token of ``az``'s sign-in that Azure DevOps accepts.

    A non-zero exit, a launch failure, a call still running after ``AZ_TIMEOUT_SECONDS``
    or an empty answer raises :class:`CiPipelineError` with ``az``'s own message, which
    says to run ``az login`` when there is no sign-in.
    """
    command = "az account get-access-token"
    try:
        result = subprocess.run(  # az from PATH, fixed arguments
            [
                az,
                "account",
                "get-access-token",
                "--resource",
                _AZURE_DEVOPS_RESOURCE,
                "--query",
                "accessToken",
                "--output",
                "tsv",
            ],
            cwd=project_dir,
            input="",
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, **_AZ_ENV},
            timeout=AZ_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise CiPipelineError(
            f"`{command}` did not finish within {AZ_TIMEOUT_SECONDS} seconds."
        ) from exc
    except OSError as exc:
        raise CiPipelineError(f"`{command}` could not run: {exc}") from exc
    token = result.stdout.strip()
    if result.returncode != 0:
        detail = _redacted(result.stderr.strip() or "it gave no reason", token)
        raise CiPipelineError(f"`{command}` failed: {detail}")
    if not token:
        raise CiPipelineError(f"`{command}` answered with no token: run `az login`.")
    return token


def _redacted(text: str, token: str) -> str:
    """*text* with *token* and anything credential-shaped taken out."""
    from haute._credential_security import redact_sensitive_text

    return redact_sensitive_text(text, known_secrets=(token,) if token else ())


# ── Azure DevOps' REST API ──────────────────────────────────────────


@dataclass(frozen=True)
class _Session:
    """One repository's project on Azure DevOps, asked as *token*'s account."""

    repository: AzureRepository
    token: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The token goes to Azure DevOps alone: a redirect is an answer, never followed."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _refusal(session: _Session, exc: urllib.error.HTTPError) -> _RefusedError:
    """What Azure DevOps' refusal *exc* says, in its own message where it gave one."""
    organization = session.repository.organization
    if exc.code in _NOT_SIGNED_IN:
        return _RefusedError(
            f"Azure DevOps did not accept the Azure CLI's sign-in for {organization}: run "
            "`az login` as an account of that organization.",
            exc.code,
        )
    message = ""
    try:
        answer = json.loads(exc.read(_REFUSAL_LIMIT_BYTES).decode("utf-8"))
        if isinstance(answer, dict) and isinstance(answer.get("message"), str):
            message = answer["message"].strip()
    except (OSError, ValueError):
        message = ""
    said = f": {_redacted(message, session.token)}" if message else "."
    return _RefusedError(f"Azure DevOps answered HTTP {exc.code}{said}", exc.code)


def _ask(
    session: _Session,
    method: Literal["GET", "POST"],
    resource: str,
    *,
    query: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
) -> Any:
    """Azure DevOps' answer to one request on the project's *resource*, as parsed JSON.

    A refusal raises :class:`_RefusedError` with its status and Azure DevOps' own message;
    no connection, a timeout or an answer that is not JSON raises :class:`CiPipelineError`.
    """
    organization = quote(session.repository.organization, safe="")
    project = quote(session.repository.project, safe="")
    asked = urlencode({**(query or {}), "api-version": _API_VERSION})
    url = f"https://{_API_HOST}/{organization}/{project}/_apis/{resource}?{asked}"
    headers = {
        "Authorization": f"Bearer {session.token}",
        "Accept": "application/json",
        # A token Azure DevOps does not accept is then answered 401, not a sign-in page.
        "X-TFS-FedAuthRedirect": "Suppress",
    }
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.build_opener(_NoRedirect).open(
            request, timeout=API_TIMEOUT_SECONDS
        ) as response:
            answer = response.read()
    except urllib.error.HTTPError as exc:
        raise _refusal(session, exc) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = _redacted(str(getattr(exc, "reason", exc)), session.token)
        raise CiPipelineError(f"Azure DevOps could not be reached: {reason}") from exc
    try:
        return json.loads(answer.decode("utf-8"))
    except ValueError as exc:
        raise CiPipelineError("Azure DevOps answered with something other than JSON.") from exc


def _listed(answer: Any, what: str) -> list[dict[str, Any]]:
    """The entries of a list *answer*, each an object."""
    entries = answer.get("value") if isinstance(answer, dict) else None
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise CiPipelineError(f"Azure DevOps answered with something other than {what}.")
    return entries


def _repository_id(session: _Session) -> str:
    """The repository's id, which a pipeline and a policy name it by."""
    name = quote(session.repository.name, safe="")
    answer = _ask(session, "GET", f"git/repositories/{name}")
    found = answer.get("id") if isinstance(answer, dict) else None
    if not isinstance(found, str) or not found:
        raise CiPipelineError("Azure DevOps answered with something other than the repository.")
    return found


@dataclass(frozen=True)
class _Pipeline:
    id: int
    name: str


def _as_pipeline(entry: dict[str, Any]) -> _Pipeline:
    found, name = entry.get("id"), entry.get("name")
    if not isinstance(found, int) or isinstance(found, bool) or not isinstance(name, str):
        raise CiPipelineError("Azure DevOps answered with something other than a pipeline.")
    return _Pipeline(found, name)


def _same_file(recorded: object, path: str) -> bool:
    """Whether a pipeline's *recorded* file is *path*: Azure DevOps keeps one with or
    without its leading ``/``, and either separator."""
    if not isinstance(recorded, str):
        return False
    return recorded.replace("\\", "/").lstrip("/") == path


def _pipeline(session: _Session, repository_id: str, path: str) -> _Pipeline | None:
    """The repository's pipeline that runs the file at *path*, the first made of several."""
    answer = _ask(
        session,
        "GET",
        "build/definitions",
        query={
            "repositoryId": repository_id,
            "repositoryType": "TfsGit",
            # A pipeline's file is among the properties a plain listing leaves out.
            "includeAllProperties": "true",
        },
    )
    running = []
    for entry in _listed(answer, "the repository's pipelines"):
        process = entry.get("process")
        if isinstance(process, dict) and _same_file(process.get("yamlFilename"), path):
            running.append(_as_pipeline(entry))
    return min(running, key=lambda pipeline: pipeline.id) if running else None


def _create_pipeline(session: _Session, repository_id: str, path: str) -> _Pipeline:
    """Register the file at *path* as a pipeline named as the repository is."""
    answer = _ask(
        session,
        "POST",
        "pipelines",
        body={
            "name": session.repository.name,
            "folder": "\\",
            "configuration": {
                "type": "yaml",
                "path": path,
                "repository": {"id": repository_id, "type": "azureReposGit"},
            },
        },
    )
    if not isinstance(answer, dict):
        raise CiPipelineError("Azure DevOps answered with something other than a pipeline.")
    return _as_pipeline(answer)


def _policies(
    session: _Session, repository_id: str, branch: str, pipeline: _Pipeline
) -> list[bool]:
    """Whether each build validation that runs *pipeline* on pull requests into *branch*
    is enabled: the repository's own policies and its project's."""
    answer = _ask(
        session,
        "GET",
        "git/policy/configurations",
        query={
            "repositoryId": repository_id,
            "refName": f"refs/heads/{branch}",
            "policyType": _BUILD_POLICY_TYPE,
        },
    )
    enabled = []
    for entry in _listed(answer, "the branch's policies"):
        settings = entry.get("settings")
        if not isinstance(settings, dict) or entry.get("isDeleted") is True:
            continue
        if settings.get("buildDefinitionId") == pipeline.id:
            enabled.append(entry.get("isEnabled") is True)
    return enabled


def _create_policy(session: _Session, repository_id: str, branch: str, pipeline: _Pipeline) -> None:
    """Have *pipeline* run on every pull request into *branch*, without holding one back:
    requiring the check to pass is an administrator's choice, as a branch rule is on GitHub."""
    _ask(
        session,
        "POST",
        "policy/configurations",
        body={
            "isEnabled": True,
            "isBlocking": False,
            "type": {"id": _BUILD_POLICY_TYPE},
            "settings": {
                "buildDefinitionId": pipeline.id,
                "displayName": _POLICY_NAME,
                "manualQueueOnly": False,
                "queueOnSourceUpdateOnly": False,
                "validDuration": 0,
                "scope": [
                    {
                        "repositoryId": repository_id,
                        "refName": f"refs/heads/{branch}",
                        "matchKind": "Exact",
                    }
                ],
            },
        },
    )


# ── The editor's Push ───────────────────────────────────────────────


@dataclass(frozen=True)
class RemotePipeline:
    """The pipeline a Push to one remote needs: the repository in Azure Repos, the pipeline
    file's *path* from that repository's root, and the *branch* whose pull requests it
    checks."""

    project_dir: Path
    repository: AzureRepository
    path: str
    branch: str


def remote_pipeline(remote: str, project_dir: Path, working: str) -> RemotePipeline | None:
    """The pipeline a Push of *working* to *remote* needs, or ``None`` where none applies.

    One applies when the remote fetches from and pushes to one repository in Azure Repos,
    since the pipeline belongs where the branch arrives, and *working*'s commit holds the
    ``azure-pipelines.yml`` Haute wrote: the file its pull request brings. Reads only local
    state.
    """
    from haute._scaffold import CI_PUBLISH_BRANCH, is_haute_ci_file

    url = _git.remote_url(remote, cwd=project_dir)
    repository = None if url is None else azure_repository(url)
    if repository is None:
        return None
    pushes = _git.remote_push_urls(remote, cwd=project_dir)
    if not all(repository.same_as(azure_repository(push)) for push in pushes):
        return None
    published = _git.branch_file(working, PIPELINE_FILE, project_dir)
    if published is None or not is_haute_ci_file(published[0]):
        return None
    return RemotePipeline(project_dir, repository, published[1], CI_PUBLISH_BRANCH)


def _report(
    found: RemotePipeline,
    state: Literal["ready", "missing", "unknown"],
    *,
    missing: list[Part] | None = None,
    created: list[Part] | None = None,
    problem: str | None = None,
) -> GitCiPipeline:
    from haute.schemas import GitCiPipeline

    if created:
        logger.info("ci_pipeline_made", repository=found.repository.label, made=created)
    if problem is not None:
        logger.warning("ci_pipeline_problem", repository=found.repository.label, state=state)
    return GitCiPipeline(
        repository=found.repository.label,
        state=state,
        missing=missing or [],
        created=created or [],
        problem=problem,
    )


def _ensured(found: RemotePipeline) -> GitCiPipeline:
    """Make what the repository lacks of the pipeline and its policy; what was found and
    done, never a raise of :class:`CiPipelineError`."""
    label, branch = found.repository.label, found.branch
    created: list[Part] = []
    try:
        session = _Session(found.repository, access_token(resolve_az(), found.project_dir))
        repository_id = _repository_id(session)
        pipeline = _pipeline(session, repository_id, found.path)
    except CiPipelineError as exc:
        return _report(found, "unknown", problem=str(exc))
    if pipeline is None:
        try:
            pipeline = _create_pipeline(session, repository_id, found.path)
        except CiPipelineError as exc:
            return _report(
                found,
                "missing",
                missing=["pipeline", "policy"],
                problem=f"No pipeline runs {found.path} on {label}, and one could not be "
                f"made: {exc}",
            )
        created.append("pipeline")
    unchecked = f"Pull requests into {branch} are not checked on {label}: the policy that runs"
    try:
        policies = _policies(session, repository_id, branch, pipeline)
    except CiPipelineError as exc:
        return _report(found, "unknown", created=created, problem=str(exc))
    if not policies:
        try:
            _create_policy(session, repository_id, branch, pipeline)
        except CiPipelineError as exc:
            return _report(
                found,
                "missing",
                missing=["policy"],
                created=created,
                problem=f"{unchecked} {pipeline.name} on them could not be made: {exc}",
            )
        created.append("policy")
    elif not any(policies):
        # A policy someone disabled is their decision: it is left as it is, and said.
        return _report(
            found,
            "missing",
            missing=["policy"],
            created=created,
            problem=f"{unchecked} {pipeline.name} on them is disabled.",
        )
    return _report(found, "ready", created=created)


def pipeline_after_push(remote: str, project_dir: Path, working: str) -> GitCiPipeline | None:
    """The pipeline and its pull request policy on *remote*'s repository once a Push of
    *working* has landed there: what the repository lacked is made, and the outcome is the
    report. ``None`` for a remote none applies to (:func:`remote_pipeline`), and ``az`` is
    then never run.

    Whoever pushes may lack the permission either takes, most often the one to edit a
    branch's policies; that, no ``az``, no sign-in and an Azure DevOps that cannot be
    reached are each the report's ``problem``, never a failed push.
    """
    found = remote_pipeline(remote, project_dir, working)
    if found is None:
        return None
    with _EDITOR_STEP:
        return _ensured(found)
