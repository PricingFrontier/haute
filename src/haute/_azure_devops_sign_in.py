"""The analyst's own sign-ins to Azure DevOps, made in the browser
(specs/git-integration, Signing in to Azure DevOps' pipelines).

The sign-in Git holds for Azure Repos is for code alone: it may neither make a pipeline nor
start or read a run. :func:`sign_in` opens Microsoft's sign-in page and holds the account the
analyst chooses there, one for each organization, in this process's memory and nowhere else;
:func:`held` is the sign-in a Push then uses, renewed as it ages and never asked for.

The page is opened by azure-identity as the Azure CLI's own application, which is allowed
wherever ``az login`` is. Nothing here knows of a repository or of the panel:
``haute._ci_pipeline`` says which tenant an organization belongs to, what a sign-in must reach
before it is held, and when the panel offers one. Every failure is :class:`SignInError`, in
Microsoft's own words where it gave any.
"""

from __future__ import annotations

import http.client
import socket
import ssl
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from haute._logging import get_logger
from haute.errors import HauteError

if TYPE_CHECKING:
    from azure.core.exceptions import AzureError
    from azure.core.pipeline.transport import RequestsTransport
    from azure.identity import InteractiveBrowserCredential

__all__ = ["AZURE_DEVOPS", "HeldSignIn", "SignInError", "clear", "held", "sign_in"]

logger = get_logger(component="azure_devops.sign_in")

#: Azure DevOps' own application in Microsoft Entra, which a token for its REST API is of.
AZURE_DEVOPS = "499b84ac-1321-427f-aa17-267ca6975798"
_SCOPE = f"{AZURE_DEVOPS}/.default"
#: How long the page is waited for: an analyst completing a multi-factor sign-in.
SIGN_IN_TIMEOUT_SECONDS = 300
#: How long one request to Microsoft may take, and how often one that failed is made again:
#: left to itself the library waits five minutes for each of four connections.
_REQUEST_TIMEOUT_SECONDS = 20
_TRIED_AGAIN = 1
#: How often a wait that another press took over from is told to end, until it has.
_TOLD_AGAIN_SECONDS = 0.2


class SignInError(HauteError):
    """A sign-in that was not made, or could not be renewed, in words."""


@dataclass(frozen=True, eq=False)
class HeldSignIn:
    """The account the analyst signed in to *organization* as, held until Haute stops."""

    organization: str
    _credential: InteractiveBrowserCredential = field(repr=False)

    def token(self) -> str | None:
        """Its token, renewed when it has aged. ``None`` once Microsoft wants the analyst to
        sign in again, and the sign-in is then held no longer; a renewal that failed for any
        other reason keeps it and is :class:`SignInError`."""
        from azure.core.exceptions import AzureError
        from azure.identity import AuthenticationRequiredError

        try:
            return self._credential.get_token(_SCOPE).token
        except AuthenticationRequiredError as exc:
            logger.info(
                "azure_devops_sign_in_ended", organization=self.organization, reason=_words(exc)
            )
            self.drop()
            return None
        except AzureError as exc:
            raise SignInError(
                f"The sign-in to Azure DevOps could not be renewed: {_words(exc)}"
            ) from exc

    def drop(self) -> None:
        """Hold it no longer, unless a later sign-in has its place."""
        with _lock:
            if _held.get(_key(self.organization)) is self:
                del _held[_key(self.organization)]


class _Wait:
    """One press of Sign in, whose page answers to *port* on this computer."""

    def __init__(self) -> None:
        self.port = _free_port()
        self.over = threading.Event()

    def end(self) -> None:
        """Answer in the page's place, with an error, until the wait is over: the library
        that waits takes no other word to stop. It may not listen yet, so one answer is not
        enough."""
        while True:
            # Straight to the port, by its number: never through a proxy, and Windows takes
            # two seconds to find that nothing listens on the other address of `localhost`.
            answer = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1)
            try:
                answer.request("GET", "/?error=replaced")
                answer.getresponse()
            except (OSError, http.client.HTTPException):
                pass
            finally:
                answer.close()
            if self.over.wait(_TOLD_AGAIN_SECONDS):
                return


#: Taken to read or change the two below, never while anyone is waited for.
_lock = threading.Lock()
_held: dict[str, HeldSignIn] = {}
_waiting: _Wait | None = None


def _key(organization: str) -> str:
    return organization.casefold()


def held(organization: str) -> HeldSignIn | None:
    """The sign-in to *organization* made since Haute started, if one is held."""
    with _lock:
        return _held.get(_key(organization))


def clear() -> None:
    """Forget every sign-in (the test suite's reset)."""
    with _lock:
        _held.clear()


def sign_in(organization: str, tenant: str | None, accept: Callable[[str], None]) -> None:
    """Have the analyst sign in to *organization* in the browser, and hold the sign-in once
    *accept* has taken its token.

    Opens Microsoft's page for *tenant*, or with none for whichever is the account's own, and
    waits ``SIGN_IN_TIMEOUT_SECONDS`` for the analyst to finish there. A page closed by
    mistake is never heard of, so a later call takes over from one still waiting, which ends
    at once. What *accept* raises propagates, and every other failure is
    :class:`SignInError`; either way nothing is held that was not before.
    """
    global _waiting
    wait = _Wait()
    with _lock:
        earlier, _waiting = _waiting, wait
    if earlier is not None:
        threading.Thread(target=earlier.end, daemon=True).start()
    try:
        credential = _credential(tenant, wait.port)
        token = _chosen_account(credential, wait)
        accept(token)
        with _lock:
            _still(wait)
            _held[_key(organization)] = HeldSignIn(organization, credential)
    finally:
        with _lock:
            if _waiting is wait:
                _waiting = None
        wait.over.set()


def _chosen_account(credential: InteractiveBrowserCredential, wait: _Wait) -> str:
    """The token of the account the analyst chose on the page *credential* opens."""
    from azure.core.exceptions import AzureError

    # Pressed again before this press got as far as its page: only the later page is opened.
    _still(wait)
    try:
        credential.authenticate(scopes=[_SCOPE])
        return credential.get_token(_SCOPE).token
    except AzureError as exc:
        _still(wait)
        raise SignInError(f"Signing in to Azure DevOps did not finish: {_words(exc)}") from exc


def _still(wait: _Wait) -> None:
    """Refuse *wait* once a later press has taken over from it."""
    if _waiting is not wait:
        raise SignInError("Sign in was pressed again, so this sign-in was left.")


def _words(exc: AzureError) -> str:
    """What the library or Microsoft said, on one line, with any credential it names redacted."""
    from haute._credential_security import redact_sensitive_text

    return " ".join(redact_sensitive_text(str(exc.message)).split())


# ── The library, as this computer reaches Microsoft ─────────────────


def _free_port() -> int:
    """A port of this computer's that nothing listens on. The library would take the first it
    can from 8400, with address reuse on, and on Windows two waits can then share one."""
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        port: int = found.getsockname()[1]
    return port


def _credential(tenant: str | None, port: int) -> InteractiveBrowserCredential:
    """The library's browser sign-in, answered on *port*. Nothing but ``authenticate`` opens
    its page: a token that cannot be renewed silently is an error, never a window."""
    from azure.identity import InteractiveBrowserCredential

    named: dict[str, Any] = {} if tenant is None else {"tenant_id": tenant}
    return InteractiveBrowserCredential(
        redirect_uri=f"http://localhost:{port}",
        timeout=SIGN_IN_TIMEOUT_SECONDS,
        disable_automatic_authentication=True,
        transport=_transport(),
        retry_total=_TRIED_AGAIN,
        **named,
    )


def _transport() -> RequestsTransport:
    """The library's own way to Microsoft, trusting the certificates this computer trusts too.

    ``requests`` trusts the list of certificates it is shipped with and not the computer's, so
    behind a company that inspects its traffic under a certificate of its own the library fails
    where every other request of Haute's (urllib) passes. The proxy is the computer's either
    way."""
    import requests
    from azure.core.pipeline.transport import RequestsTransport
    from requests.adapters import HTTPAdapter

    trusted = ssl.create_default_context()

    class ComputersCertificates(HTTPAdapter):
        def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
            super().init_poolmanager(*args, ssl_context=trusted, **kwargs)

        def proxy_manager_for(self, proxy: str, **kwargs: Any) -> Any:
            return super().proxy_manager_for(proxy, ssl_context=trusted, **kwargs)

    session = requests.Session()
    session.mount("https://", ComputersCertificates())
    return RequestsTransport(
        session=session,
        connection_timeout=_REQUEST_TIMEOUT_SECONDS,
        read_timeout=_REQUEST_TIMEOUT_SECONDS,
    )
