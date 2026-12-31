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

Azure DevOps is asked as the analyst (:func:`as_the_analyst`): under the sign-in they made in
the browser with the Git panel's Sign in (:func:`sign_in_to_pipelines`), else the Azure CLI's
(``az login``). This module is the Azure CLI's subprocess chokepoint
(docs/PLATFORM_DIVERGENCE.md §3): :func:`access_token` asks ``az``, with every process it
starts ended at a timeout, for a token of its sign-in that Azure DevOps accepts. Azure DevOps'
REST API is asked with the token
(:func:`_ask`), which goes to ``dev.azure.com`` alone, follows no redirect and is redacted from
every message.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypeVar
from urllib.parse import quote, unquote, urlencode, urlsplit

from haute import _azure_devops_sign_in, _git
from haute._logging import get_logger
from haute._process_tree import run_process_tree
from haute.errors import HauteError

if TYPE_CHECKING:
    from haute.schemas import GitCiPipeline

logger = get_logger(component="ci.pipeline")

_T = TypeVar("_T")

#: The file Azure DevOps runs, by its path from the project's root.
PIPELINE_FILE = "azure-pipelines.yml"

#: How long ``az`` may take to answer with a token before it counts as failed.
AZ_TIMEOUT_SECONDS = 30
#: How long one request to Azure DevOps may take. The step runs after a Push has landed, in
#: the Push's own request, so each wait is short.
API_TIMEOUT_SECONDS = 20

# Errors only, and no colour codes in them.
_AZ_ENV = {"AZURE_CORE_ONLY_SHOW_ERRORS": "true", "AZURE_CORE_NO_COLOR": "true"}

_API_HOST = "dev.azure.com"
_API_VERSION = "7.1"
# The policy type Azure DevOps calls Build, in every organization: a branch's build
# validation.
_BUILD_POLICY_TYPE = "0609b952-1397-4640-95ec-e00a01b2c241"
# What a pull request shows the check as: the stage of Haute's pipeline that runs on one.
_POLICY_NAME = "Validate"
# A pipeline's status that starts runs; ``paused`` and ``disabled`` start none.
_RUNS = "enabled"
# The header a listing cut short names its next page in.
_CONTINUATION_HEADER = "x-ms-continuationtoken"
# How much of a refusal's body is read for its message.
_REFUSAL_LIMIT_BYTES = 64 * 1024
# The answers that mean the token was not accepted. With the redirect to a sign-in page
# suppressed Azure DevOps answers 401; a proxy that drops the header leaves the redirect.
_NOT_SIGNED_IN = frozenset({301, 302, 303, 307, 308, 401})
# The header a refusal of a request without a sign-in names the organization's Microsoft Entra
# tenant in, all zeros for an organization outside Entra ID.
_TENANT_HEADER = "X-VSS-ResourceTenant"
_TENANT = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")

_SSH_HOSTS = frozenset({"ssh.dev.azure.com", "vs-ssh.visualstudio.com"})
_LEGACY_SUFFIX = ".visualstudio.com"
_SCP_LIKE = re.compile(r"(?:[^@/:]+@)?(?P<host>[^/:]+):(?P<path>.+)")
_ORGANIZATION = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
# A project's or a repository's name: anything but a path separator or a control character.
_NAME = re.compile(r"[^/\\\x00-\x1f\x7f]+")

Part = Literal["pipeline", "policy"]

# The editor's steps run one at a time, so two Pushes never make the same pipeline twice.
_EDITOR_STEP = threading.Lock()

# One sign-in at a time: a page opened late for one press would replace the sign-in another
# had just made.
_SIGNING_IN = threading.Lock()

# The organizations the Azure CLI was last found to hold no sign-in for that Azure DevOps
# takes, casefolded: kept until one is taken, or Haute stops.
_az_not_taken: set[str] = set()


class CiPipelineError(HauteError):
    """A step toward the pipeline or its policy that could not be taken.

    The message says why and what to do, and never holds the token.
    """


class _RefusedError(CiPipelineError):
    """Azure DevOps answered a request with the HTTP *status* of a refusal."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


class NotSignedInError(CiPipelineError):
    """This computer holds no sign-in of the analyst's that Azure DevOps takes; *az_said* is
    why the Azure CLI's would not do, where there is an Azure CLI."""

    def __init__(self, az_said: str = "") -> None:
        why = f"The Azure CLI's sign-in could not be used: {az_said.rstrip('.')}. "
        super().__init__(
            "This hosted app has no sign-in to Azure DevOps' pipelines. A Push from Haute on "
            "your own computer can use one."
            if _hosted()
            else "Haute is not signed in to Azure DevOps' pipelines. "
            f"{why if az_said else ''}Press Sign in, then Push again."
        )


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


def access_token(az: str, project_dir: Path) -> str:
    """A token of ``az``'s sign-in that Azure DevOps accepts.

    ``az`` starts another process, on Windows the Python its batch file runs, so it is run
    with every process it starts and all of them are ended at ``AZ_TIMEOUT_SECONDS``
    (:func:`haute._process_tree.run_process_tree`). A non-zero exit, a launch failure, a
    call still running then or an empty answer raises :class:`CiPipelineError` with ``az``'s
    own message, which says to run ``az login`` when there is no sign-in.
    """
    command = "az account get-access-token"
    try:
        result = run_process_tree(  # az from PATH, fixed arguments
            [
                az,
                "account",
                "get-access-token",
                "--resource",
                _azure_devops_sign_in.AZURE_DEVOPS,
                "--query",
                "accessToken",
                "--output",
                "tsv",
            ],
            cwd=project_dir,
            env={**os.environ, **_AZ_ENV},
            timeout=AZ_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise CiPipelineError(
            f"`{command}` did not finish within {AZ_TIMEOUT_SECONDS} seconds."
        ) from exc
    except OSError as exc:
        raise CiPipelineError(f"`{command}` could not run: {exc}") from exc
    token = result.stdout.decode("utf-8", "replace").strip()
    if result.returncode != 0:
        said = result.stderr.decode("utf-8", "replace").strip()
        raise CiPipelineError(
            f"`{command}` failed: {_redacted(said or 'it gave no reason', token)}"
        )
    if not token:
        raise CiPipelineError(f"`{command}` answered with no token: run `az login`.")
    return token


def _redacted(text: str, *secrets: str) -> str:
    """*text* with each of *secrets* and anything credential-shaped taken out."""
    from haute._credential_security import redact_sensitive_text

    return redact_sensitive_text(text, known_secrets=tuple(s for s in secrets if s))


# ── Azure DevOps' REST API ──────────────────────────────────────────


@dataclass(frozen=True)
class _Session:
    """One repository's project on Azure DevOps, asked as *token*'s account: the analyst's
    own token (:func:`as_the_analyst`), sent as a bearer token, or with *git_user* the
    password Git holds for the remote, sent as Git sends it (``haute._azure_lock_run``)."""

    repository: AzureRepository
    token: str
    git_user: str | None = None

    @property
    def _pair(self) -> str:
        return base64.b64encode(f"{self.git_user}:{self.token}".encode()).decode("ascii")

    @property
    def authorization(self) -> str:
        """The ``Authorization`` header's value."""
        return f"Bearer {self.token}" if self.git_user is None else f"Basic {self._pair}"

    @property
    def secrets(self) -> tuple[str, ...]:
        """Every form of the credential a message could repeat."""
        return (self.token,) if self.git_user is None else (self.token, self._pair)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The token goes to Azure DevOps alone: a redirect is an answer, never followed."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _refusal(session: _Session, exc: urllib.error.HTTPError) -> _RefusedError:
    """What Azure DevOps' refusal *exc* says, in its own message where it gave one."""
    organization = session.repository.organization
    if exc.code in _NOT_SIGNED_IN:
        whose = "your sign-in" if session.git_user is None else "the sign-in Git holds"
        return _RefusedError(f"Azure DevOps did not accept {whose} for {organization}.", exc.code)
    message = ""
    try:
        answer = json.loads(exc.read(_REFUSAL_LIMIT_BYTES).decode("utf-8"))
        if isinstance(answer, dict) and isinstance(answer.get("message"), str):
            message = answer["message"].strip()
    except (OSError, ValueError):
        message = ""
    said = f": {_redacted(message, *session.secrets)}" if message else "."
    return _RefusedError(f"Azure DevOps answered HTTP {exc.code}{said}", exc.code)


def _address(repository: AzureRepository, resource: str, query: dict[str, str]) -> str:
    """Where Azure DevOps answers for *resource* of the repository's project."""
    organization = quote(repository.organization, safe="")
    project = quote(repository.project, safe="")
    asked = urlencode({**query, "api-version": _API_VERSION})
    return f"https://{_API_HOST}/{organization}/{project}/_apis/{resource}?{asked}"


# What every request asks for: JSON, and a sign-in Azure DevOps does not take answered 401
# rather than sent to a sign-in page.
_ASKED_FOR = {"Accept": "application/json", "X-TFS-FedAuthRedirect": "Suppress"}


def _open(request: urllib.request.Request) -> Any:
    """*request* answered, no redirect followed: a redirect is an answer
    (:class:`urllib.error.HTTPError`), the next hop the caller's to judge, so a token goes
    nowhere but the address it was meant for."""
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=API_TIMEOUT_SECONDS)


def _ask(
    session: _Session,
    method: Literal["GET", "POST"],
    resource: str,
    *,
    query: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[Any, str | None]:
    """Azure DevOps' answer to one request on the project's *resource*, as parsed JSON, and
    the token that continues a listing it cut short, ``None`` where it is whole.

    A refusal raises :class:`_RefusedError` with its status and Azure DevOps' own message;
    no connection, a timeout or an answer that is not JSON raises :class:`CiPipelineError`.
    """
    url = _address(session.repository, resource, query or {})
    headers = {"Authorization": session.authorization, **_ASKED_FOR}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _open(request) as response:
            answer = response.read()
            more = response.headers.get(_CONTINUATION_HEADER)
    except urllib.error.HTTPError as exc:
        raise _refusal(session, exc) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = _redacted(str(getattr(exc, "reason", exc)), *session.secrets)
        raise CiPipelineError(f"Azure DevOps could not be reached: {reason}") from exc
    try:
        return json.loads(answer.decode("utf-8")), more or None
    except ValueError as exc:
        raise CiPipelineError("Azure DevOps answered with something other than JSON.") from exc


def _every(
    session: _Session, resource: str, query: dict[str, str], what: str
) -> list[dict[str, Any]]:
    """Every entry of the listing at *resource*, each an object, read to its last page.

    Azure DevOps cuts a long listing short and names where it goes on. What is not on the
    first page is still there, so nothing is called absent, and nothing made beside it,
    until the listing has ended; a page that cannot be read fails the whole reading.
    """
    entries: list[dict[str, Any]] = []
    continued: set[str] = set()
    asked = query
    while True:
        answer, more = _ask(session, "GET", resource, query=asked)
        page = answer.get("value") if isinstance(answer, dict) else None
        if not isinstance(page, list) or not all(isinstance(entry, dict) for entry in page):
            raise CiPipelineError(f"Azure DevOps answered with something other than {what}.")
        entries.extend(page)
        if more is None:
            return entries
        if more in continued:
            raise CiPipelineError(f"Azure DevOps' listing of {what} did not end.")
        continued.add(more)
        asked = {**query, "continuationToken": more}


def _itself(repository: AzureRepository) -> str:
    """The resource Azure DevOps describes the repository at."""
    return f"git/repositories/{quote(repository.name, safe='')}"


def _repository_id(session: _Session) -> str:
    """The repository's id, which a pipeline and a policy name it by."""
    answer, _ = _ask(session, "GET", _itself(session.repository))
    found = answer.get("id") if isinstance(answer, dict) else None
    if not isinstance(found, str) or not found:
        raise CiPipelineError("Azure DevOps answered with something other than the repository.")
    return found


@dataclass(frozen=True)
class _Pipeline:
    """A pipeline: its *status* is ``enabled``, or ``paused`` or ``disabled``, which start
    no run."""

    id: int
    name: str
    status: str

    @property
    def runs(self) -> bool:
        return self.status == _RUNS


def _as_pipeline(entry: dict[str, Any], status: object) -> _Pipeline:
    found, name = entry.get("id"), entry.get("name")
    if (
        not isinstance(found, int)
        or isinstance(found, bool)
        or not isinstance(name, str)
        or not isinstance(status, str)
    ):
        raise CiPipelineError("Azure DevOps answered with something other than a pipeline.")
    return _Pipeline(found, name, status)


def _same_file(recorded: object, path: str) -> bool:
    """Whether a pipeline's *recorded* file is *path*: Azure DevOps keeps one with or
    without its leading ``/``, and either separator."""
    if not isinstance(recorded, str):
        return False
    return recorded.replace("\\", "/").lstrip("/") == path


def _pipelines(session: _Session, repository_id: str, path: str) -> list[_Pipeline]:
    """The repository's pipelines that run the file at *path*, in the order they were made."""
    entries = _every(
        session,
        "build/definitions",
        {
            "repositoryId": repository_id,
            "repositoryType": "TfsGit",
            # A pipeline's file is among the properties a plain listing leaves out.
            "includeAllProperties": "true",
        },
        "the repository's pipelines",
    )
    running = []
    for entry in entries:
        process = entry.get("process")
        if isinstance(process, dict) and _same_file(process.get("yamlFilename"), path):
            running.append(_as_pipeline(entry, entry.get("queueStatus")))
    return sorted(running, key=lambda pipeline: pipeline.id)


def _create_pipeline(session: _Session, repository_id: str, path: str) -> _Pipeline:
    """Register the file at *path* as a pipeline named as the repository is. A pipeline
    just made is enabled."""
    answer, _ = _ask(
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
    return _as_pipeline(answer, _RUNS)


@dataclass(frozen=True)
class _Policy:
    """A build validation on the branch: the *pipeline* it runs by its id, whether it is
    *enabled*, and whether it queues the pipeline only *by_hand*."""

    pipeline: int
    enabled: bool
    by_hand: bool


def _policies(session: _Session, repository_id: str, branch: str) -> list[_Policy]:
    """The build validations that apply to pull requests into *branch*: the repository's
    own policies and its project's, which Azure DevOps lists with them."""
    entries = _every(
        session,
        "git/policy/configurations",
        {
            "repositoryId": repository_id,
            "refName": f"refs/heads/{branch}",
            "policyType": _BUILD_POLICY_TYPE,
        },
        "the branch's policies",
    )
    found = []
    for entry in entries:
        settings = entry.get("settings")
        if not isinstance(settings, dict) or entry.get("isDeleted") is True:
            continue
        pipeline = settings.get("buildDefinitionId")
        if isinstance(pipeline, int) and not isinstance(pipeline, bool):
            found.append(
                _Policy(
                    pipeline,
                    enabled=entry.get("isEnabled") is True,
                    by_hand=settings.get("manualQueueOnly") is True,
                )
            )
    return found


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


# ── The analyst's sign-in ───────────────────────────────────────────


def _hosted() -> bool:
    """Whether this is a hosted app, whose analyst is not at the computer Haute runs on."""
    from haute.hosted import databricks_app_environment

    return databricks_app_environment() is not None


def as_the_analyst(
    repository: AzureRepository, project_dir: Path, ask: Callable[[_Session], _T]
) -> _T:
    """*ask*'s answer under the analyst's own sign-in to *repository*'s organization: the one
    made in the browser with the Git panel's Sign in, else the Azure CLI's.

    One that Azure DevOps does not take (``_NOT_SIGNED_IN``) is passed over and the panel
    offers Sign in (:func:`sign_in_offered`): the browser's is held no longer, and the Azure
    CLI's is remembered as not taken. With neither it is :class:`NotSignedInError`. Whatever
    else *ask* raises is its own, among it the refusal of an account that is taken and may not
    do this. *ask* is run under each in turn, so it makes nothing before Azure DevOps has
    answered it once.
    """
    organization = repository.organization
    held = _azure_devops_sign_in.held(organization)
    if held is not None:
        try:
            token = held.token()
        except _azure_devops_sign_in.SignInError as exc:
            raise CiPipelineError(str(exc)) from exc
        if token is not None:
            try:
                return ask(_Session(repository, token))
            except _RefusedError as exc:
                if exc.status not in _NOT_SIGNED_IN:
                    raise
                logger.info("azure_devops_sign_in_not_taken", organization=organization)
                held.drop()

    az = shutil.which("az")
    if az is None:
        raise NotSignedInError

    def not_signed_in(why: CiPipelineError) -> NotSignedInError:
        _az_not_taken.add(organization.casefold())
        return NotSignedInError(str(why))

    try:
        session = _Session(repository, access_token(az, project_dir))
    except CiPipelineError as exc:
        raise not_signed_in(exc) from exc
    try:
        answer = ask(session)
    except _RefusedError as exc:
        if exc.status in _NOT_SIGNED_IN:
            raise not_signed_in(exc) from exc
        raise
    _az_not_taken.discard(organization.casefold())
    return answer


def sign_in_offered(url: str | None, project_dir: Path) -> bool:
    """Whether the Git panel offers Sign in to Azure DevOps' pipelines beside the remote at
    *url*: a repository in Azure Repos, in a project whose ``azure-pipelines.yml`` is Haute's,
    where this computer is known to hold no sign-in Azure DevOps takes. Reads the project's
    folder and this process's memory alone: it runs nothing and asks no one."""
    from haute._scaffold import is_haute_ci_file

    repository = None if url is None else azure_repository(url)
    if repository is None or _hosted():
        return False
    try:
        if not is_haute_ci_file((project_dir / PIPELINE_FILE).read_text(encoding="utf-8")):
            return False
    except (OSError, UnicodeError):
        return False
    if _azure_devops_sign_in.held(repository.organization) is not None:
        return False
    return shutil.which("az") is None or repository.organization.casefold() in _az_not_taken


def _tenant(repository: AzureRepository) -> str | None:
    """The Microsoft Entra tenant *repository*'s organization belongs to, as Azure DevOps
    names it in refusing a request without a sign-in. A guest's account is of another, so the
    page is asked for this one. ``None`` where Azure DevOps names no one tenant (an
    organization outside Entra ID, or a public project, which refuses nothing): the page then
    goes by the account."""
    request = urllib.request.Request(
        _address(repository, _itself(repository), {}), headers=_ASKED_FOR
    )
    try:
        with _open(request) as response:
            headers = response.headers
    except urllib.error.HTTPError as exc:
        headers = exc.headers
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise CiPipelineError(f"Azure DevOps could not be reached: {reason}") from exc
    named = headers.get_all(_TENANT_HEADER) or []
    tenant = named[0].strip() if len(named) == 1 else ""
    return tenant if _TENANT.fullmatch(tenant) and tenant.strip("0-") else None


def sign_in_to_pipelines(remote: str, project_dir: Path) -> None:
    """The Git panel's Sign in to Azure DevOps' pipelines: Microsoft's page opens in the
    browser, and the account the analyst chooses there is held for *remote*'s organization
    (:mod:`haute._azure_devops_sign_in`) once Azure DevOps has let it read the repository.

    :class:`CiPipelineError` says why none was made or kept: another is still waited for, a
    remote elsewhere, a hosted app, Microsoft's refusal or the wait's end, or an account that
    may not read the repository. It sends nothing, and no Push or save waits for it.
    """
    if _hosted():
        raise NotSignedInError
    if not _SIGNING_IN.acquire(blocking=False):
        raise CiPipelineError(
            "Haute is already signing in to Azure DevOps. Finish on the page in your browser. "
            "If you closed it, Haute stops waiting after "
            f"{_azure_devops_sign_in.SIGN_IN_TIMEOUT_SECONDS // 60} minutes, and you can try "
            "again then."
        )
    try:
        url = _git.remote_url(remote, cwd=project_dir)
        repository = None if url is None else azure_repository(url)
        if repository is None:
            raise CiPipelineError(
                f"'{remote}' is not a repository in Azure Repos, so it has no pipelines to "
                "sign in to."
            )
        _sign_in_to(repository)
    finally:
        _SIGNING_IN.release()


def _sign_in_to(repository: AzureRepository) -> None:
    """The account chosen on the page, held for *repository*'s organization."""

    def reads_the_repository(token: str) -> None:
        try:
            _repository_id(_Session(repository, token))
        except _RefusedError as exc:
            if exc.status not in _NOT_SIGNED_IN:
                raise
            raise CiPipelineError(
                f"Azure DevOps did not accept that account for {repository.organization}. "
                "Press Sign in to choose another."
            ) from exc

    tenant = _tenant(repository)
    try:
        _azure_devops_sign_in.sign_in(repository.organization, tenant, reads_the_repository)
    except _azure_devops_sign_in.SignInError as exc:
        raise CiPipelineError(str(exc)) from exc
    logger.info("azure_devops_signed_in", organization=repository.organization)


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


def remote_pipeline(remote: str, project_dir: Path, commit: str) -> RemotePipeline | None:
    """The pipeline a Push that landed *commit* on *remote* needs, or ``None`` where none
    applies.

    One applies when the remote fetches from and pushes to one repository in Azure Repos,
    since the pipeline belongs where the branch arrives, and *commit*, the working branch's
    as the Push published it, holds the ``azure-pipelines.yml`` Haute wrote: the file its
    pull request brings. The branch itself is not read: once the push has landed the clone's
    may be another commit. Reads only local state.
    """
    from haute._scaffold import CI_PUBLISH_BRANCH, is_haute_ci_file

    url = _git.remote_url(remote, cwd=project_dir)
    repository = None if url is None else azure_repository(url)
    if repository is None:
        return None
    pushes = _git.remote_push_urls(remote, cwd=project_dir)
    if not all(repository.same_as(azure_repository(push)) for push in pushes):
        return None
    published = _git.commit_file(commit, PIPELINE_FILE, project_dir)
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


def _set_aside(pipelines: list[_Pipeline], policies: list[_Policy]) -> tuple[Part, str] | None:
    """Why pull requests are not checked although someone has set up what checks them, as
    the part that stands in the way and what it is; ``None`` when they are checked, or
    when nothing stands in the way of a policy being made.

    Pull requests are checked when a pipeline that starts runs has a policy that is
    enabled and queues it without being asked. A policy that is disabled or queues only by
    hand, and a pipeline that is paused or disabled, are each someone's decision: nothing
    is made beside them.
    """
    by_id = {pipeline.id: pipeline for pipeline in pipelines}
    theirs = [policy for policy in policies if policy.pipeline in by_id]
    if any(
        policy.enabled and not policy.by_hand and by_id[policy.pipeline].runs for policy in theirs
    ):
        return None
    if theirs:
        policy = theirs[0]
        pipeline = by_id[policy.pipeline]
        if not policy.enabled:
            return "policy", f"the policy that runs {pipeline.name} on them is disabled."
        if policy.by_hand:
            return "policy", f"the policy that runs {pipeline.name} on them queues it only by hand."
        return "pipeline", f"the pipeline {pipeline.name} is {pipeline.status}."
    if not any(pipeline.runs for pipeline in pipelines):
        return "pipeline", f"the pipeline {pipelines[0].name} is {pipelines[0].status}."
    return None


def _ensured(found: RemotePipeline) -> GitCiPipeline:
    """Make what the repository lacks of the pipeline and its policy; what was found and
    done, never a raise of :class:`CiPipelineError`."""
    label, branch = found.repository.label, found.branch
    unchecked = f"Pull requests into {branch} are not checked on {label}:"
    created: list[Part] = []

    def read(session: _Session) -> tuple[_Session, str, list[_Pipeline]]:
        repository_id = _repository_id(session)
        return session, repository_id, _pipelines(session, repository_id, found.path)

    try:
        # Whatever is made is made under the one sign-in that read what is there.
        session, repository_id, pipelines = as_the_analyst(
            found.repository, found.project_dir, read
        )
    except CiPipelineError as exc:
        return _report(found, "unknown", problem=str(exc))
    if not pipelines:
        try:
            pipelines = [_create_pipeline(session, repository_id, found.path)]
        except CiPipelineError as exc:
            return _report(
                found,
                "missing",
                missing=["pipeline", "policy"],
                problem=f"No pipeline runs {found.path} on {label}, and one could not be "
                f"made: {exc}",
            )
        created.append("pipeline")
    try:
        policies = _policies(session, repository_id, branch)
    except CiPipelineError as exc:
        return _report(found, "unknown", created=created, problem=str(exc))
    in_the_way = _set_aside(pipelines, policies)
    if in_the_way is not None:
        part, reason = in_the_way
        return _report(
            found, "missing", missing=[part], created=created, problem=f"{unchecked} {reason}"
        )
    held = {policy.pipeline for policy in policies}
    if not any(pipeline.id in held for pipeline in pipelines):
        # No policy runs any of the file's pipelines: the first made that starts runs.
        pipeline = next(pipeline for pipeline in pipelines if pipeline.runs)
        try:
            _create_policy(session, repository_id, branch, pipeline)
        except CiPipelineError as exc:
            return _report(
                found,
                "missing",
                missing=["policy"],
                created=created,
                problem=f"{unchecked} the policy that runs {pipeline.name} on them could "
                f"not be made: {exc}",
            )
        created.append("policy")
    return _report(found, "ready", created=created)


def pipeline_after_push(remote: str, project_dir: Path, commit: str) -> GitCiPipeline | None:
    """The pipeline and its pull request policy on *remote*'s repository once a Push has
    landed *commit*, its working branch's, there: what the repository lacked is made, and
    the outcome is the report. ``None`` for a remote none applies to
    (:func:`remote_pipeline`), and no sign-in is then looked for.

    Whoever pushes may lack the permission either takes, most often the one to edit a
    branch's policies; that, no sign-in and an Azure DevOps that cannot be reached are each
    the report's ``problem``, never a failed push.
    """
    found = remote_pipeline(remote, project_dir, commit)
    if found is None:
        return None
    with _EDITOR_STEP:
        return _ensured(found)
