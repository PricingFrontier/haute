"""Microsoft's sign-in and Azure DevOps as a company's computer reaches them: through a proxy
that reads the traffic, under certificates signed by an authority of the company's own
(specs/git-integration, Signing in to Azure DevOps' pipelines).

``haute._azure_devops_sign_in`` asks Microsoft through azure-identity and
``haute._ci_pipeline`` asks Azure DevOps through urllib. Both run for real against this, with
every byte of TLS between them and it, at the two services' own addresses: only the proxy the
computer is told to use, the authority it is told to trust and the browser it opens are the
test's. Nothing here reaches the network. The answers are in the shapes the real services
gave (captured 31 December 2026).
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import ssl
import threading
import time
import urllib.request
import webbrowser
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from html import escape, unescape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

import pytest

SIGN_IN_HOST = "login.microsoftonline.com"
DEVOPS_HOST = "dev.azure.com"
#: The Entra ID tenant the organization ``acme`` belongs to.
TENANT = "6f0a1c52-7d0e-4f0b-8a55-0c1d2e3f4a5b"
ANALYST = "analyst@acme.example"
#: What a token must be asked for to be one Azure DevOps takes: its own application's id.
FOR_AZURE_DEVOPS = "499b84ac-1321-427f-aa17-267ca6975798/.default"
#: Where the project's remote reads as being.
URL = "https://acme@dev.azure.com/acme/Pricing%20Models/_git/motor"
REPOSITORY_ID = "af92899a-31e9-475a-a518-ac30423379e2"
_API = "/acme/Pricing%20Models/_apis/"

#: A status, the headers and the body.
_Reply = tuple[int, list[tuple[str, str]], bytes]


def _json(answer: Any, status: int = 200) -> _Reply:
    return status, [("Content-Type", "application/json")], json.dumps(answer).encode()


def _encoded(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


class Microsoft:
    """Microsoft's sign-in: the page, and the tokens given for what was chosen on it.

    Every page asked for is in *pages* as its address asked for it. *account* is who the
    analyst chooses there, *refuses* an error and its description answered in place of one,
    *lasts* how many seconds a token does, and *renews* whether a sign-in may be renewed."""

    def __init__(self) -> None:
        self.account = ANALYST
        self.refuses: tuple[str, str] | None = None
        self.lasts = 3600
        self.renews = True
        self.pages: list[dict[str, str]] = []
        self.issued: list[str] = []
        self._codes: dict[str, dict[str, str]] = {}
        self._renewals: dict[str, dict[str, str]] = {}

    def answer(self, method: str, path: str, headers: Mapping[str, str], body: bytes) -> _Reply:
        url = urlsplit(path)
        asked = {name: values[0] for name, values in parse_qs(url.query).items()}
        if url.path == "/common/discovery/instance":
            names = {"preferred_network": SIGN_IN_HOST, "preferred_cache": SIGN_IN_HOST}
            return _json({"metadata": [{**names, "aliases": [SIGN_IN_HOST]}]})
        tenant, _, resource = url.path.removeprefix("/").partition("/")
        at = f"https://{SIGN_IN_HOST}/{tenant}"
        if resource == "v2.0/.well-known/openid-configuration":
            return _json(
                {
                    "authorization_endpoint": f"{at}/oauth2/v2.0/authorize",
                    "token_endpoint": f"{at}/oauth2/v2.0/token",
                    "device_authorization_endpoint": f"{at}/oauth2/v2.0/devicecode",
                    "issuer": f"https://{SIGN_IN_HOST}/{TENANT}/v2.0",
                }
            )
        if resource == "oauth2/v2.0/authorize":
            return self._page({**asked, "tenant": tenant})
        assert (method, resource) == ("POST", "oauth2/v2.0/token"), f"{method} {path}"
        return self._token({name: values[0] for name, values in parse_qs(body.decode()).items()})

    def _page(self, asked: dict[str, str]) -> _Reply:
        """What the page answers Haute with once the analyst has finished on it, sent the way
        its address asked: a form the browser posts, or a redirect."""
        self.pages.append(asked)
        if self.refuses is not None:
            error, said = self.refuses
            answered = {"error": error, "error_description": said}
        else:
            code = f"code-{len(self.pages)}"
            self._codes[code] = {**asked, "account": self.account}
            answered = {"code": code}
        answered["state"] = asked["state"]
        if asked.get("response_mode") != "form_post":
            return 302, [("Location", f"{asked['redirect_uri']}?{urlencode(answered)}")], b""
        fields = "".join(
            f'<input type="hidden" name="{name}" value="{escape(value)}"/>'
            for name, value in answered.items()
        )
        page = (
            '<html><body onload="document.forms[0].submit()">'
            f'<form method="post" action="{escape(asked["redirect_uri"])}">{fields}</form>'
            "</body></html>"
        )
        return 200, [("Content-Type", "text/html")], page.encode()

    def _token(self, sent: dict[str, str]) -> _Reply:
        assert FOR_AZURE_DEVOPS in sent["scope"].split(), sent["scope"]
        if sent["grant_type"] == "authorization_code":
            chosen = self._codes.pop(sent["code"])
            proof = hashlib.sha256(sent["code_verifier"].encode()).digest()
            assert chosen["code_challenge"] == _encoded(proof)
            assert chosen["redirect_uri"] == sent["redirect_uri"]
        else:
            assert sent["grant_type"] == "refresh_token", sent
            if not self.renews:
                said = (
                    "AADSTS70043: The refresh token has expired or is invalid due to sign-in "
                    "frequency checks by conditional access."
                )
                return _json({"error": "invalid_grant", "error_description": said}, 400)
            chosen = self._renewals[sent["refresh_token"]]
        token = f"eyJ0eXAi.{_encoded(chosen['account'].encode())}-{len(self.issued)}.sig"
        self.issued.append(token)
        renewal = f"renewal-{len(self.issued)}"
        self._renewals[renewal] = chosen
        now = int(time.time())
        claims = {
            "aud": sent["client_id"],
            "iss": f"https://{SIGN_IN_HOST}/{TENANT}/v2.0",
            "iat": now,
            "exp": now + 3600,
            "nonce": chosen["nonce"],
            "tid": TENANT,
            "oid": "7f3d",
            "sub": "s-7f3d",
            "preferred_username": chosen["account"],
        }
        return _json(
            {
                "token_type": "Bearer",
                "scope": sent["scope"],
                "expires_in": self.lasts,
                "access_token": token,
                "refresh_token": renewal,
                "id_token": f"{_encoded(b'{}')}.{_encoded(json.dumps(claims).encode())}.sig",
                "client_info": _encoded(json.dumps({"uid": "7f3d", "utid": TENANT}).encode()),
            }
        )


class AzureDevOps:
    """``acme``'s Azure DevOps: the repository ``motor``, its pipelines and policies, and the
    runs *started* of them, for its *members*' sign-ins alone: those :class:`Microsoft` gives,
    and *others*, by the header they are sent as. A request without one is refused naming
    *tenants*, and is not among the *requests*, each with the account it was made as. What is
    *forbidden* no member may ask, and says why."""

    def __init__(self) -> None:
        self.members = {ANALYST}
        self.others: dict[str, str] = {}
        self.tenants = [TENANT]
        self.forbidden: dict[str, str] = {}
        self.pipelines: list[dict[str, Any]] = []
        self.policies: list[dict[str, Any]] = []
        self.started: list[dict[str, Any]] = []
        self.requests: list[tuple[str, str | None]] = []

    def answer(self, method: str, path: str, headers: Mapping[str, str], body: bytes) -> _Reply:
        url = urlsplit(path)
        assert url.path.startswith(_API), path
        asked = f"{method} {unquote(url.path.removeprefix(_API))}"
        sent_as = headers.get("Authorization")
        account = self.others.get(sent_as or "") or _account(sent_as)
        if account not in self.members:
            return 401, [("X-VSS-ResourceTenant", tenant) for tenant in self.tenants], b""
        self.requests.append((asked, account))
        if asked in self.forbidden:
            return _json({"message": self.forbidden[asked]}, 403)
        if asked == "GET git/repositories/motor":
            return _json({"id": REPOSITORY_ID, "name": "motor"})
        if asked == "GET build/definitions":
            return _json({"value": self.pipelines})
        if asked == "GET git/policy/configurations":
            return _json({"value": self.policies})
        if asked == "GET build/builds":
            return _json({"value": []})
        sent = json.loads(body)
        if asked == "POST build/builds":
            self.started.append(sent)
            return _json({"id": 100 + len(self.started), "status": "notStarted"})
        if asked == "POST pipelines":
            self.pipelines.append(
                {
                    "id": 7,
                    "name": sent["name"],
                    "queueStatus": "enabled",
                    "process": {"yamlFilename": sent["configuration"]["path"], "type": 2},
                }
            )
            return _json({"id": 7, "name": sent["name"]})
        if asked == "POST policy/configurations":
            self.policies.append({"id": 3, "isDeleted": False, **sent})
            return _json({"id": 3, **sent})
        raise AssertionError(f"unexpected request: {asked}")

    @property
    def made(self) -> list[tuple[str, str | None]]:
        """What was made, and as whom."""
        return [(asked, who) for asked, who in self.requests if asked.startswith("POST")]


def _account(authorization: str | None) -> str | None:
    """Whose sign-in *authorization* carries, of those :class:`Microsoft` gives."""
    token = re.fullmatch(r"Bearer eyJ0eXAi\.([\w-]+)-\d+\.sig", authorization or "")
    if token is None:
        return None
    return base64.urlsafe_b64decode(token[1] + "=" * (-len(token[1]) % 4)).decode()


class Browser:
    """The analyst's browser: the address of every page Haute opened in it, and whether the
    analyst *finishes* on one."""

    def __init__(self, company: Company) -> None:
        self.opened: list[str] = []
        self.finishes = True
        self._company = company

    def open(self, url: str, *args: object, **kwargs: object) -> bool:
        self.opened.append(url)
        if self.finishes:
            threading.Thread(target=self.finish, args=(url,), daemon=True).start()
        return True

    def finish(self, url: str) -> None:
        """Choose the account on the page at *url*, as its own script then answers Haute."""
        trusted = ssl.create_default_context(cafile=str(self._company.authority))
        proxy = urllib.request.ProxyHandler({"https": self._company.proxy})
        reach = urllib.request.build_opener(proxy, urllib.request.HTTPSHandler(context=trusted))
        with reach.open(url, timeout=10) as page:
            shown = page.read().decode()
        form = re.search(r'<form method="post" action="([^"]+)">', shown)
        if form is None:  # The redirect was followed: Haute has its answer.
            return
        fields = {
            name: unescape(value)
            for name, value in re.findall(r'name="([^"]+)" value="([^"]*)"', shown)
        }
        sent = urlencode(fields).encode()
        urllib.request.build_opener().open(unescape(form[1]), data=sent, timeout=10).close()


class Company:
    """The company's proxy, which reads what goes through it: it answers as each of the two
    services at its own address, with a certificate its own *authority* signed."""

    def __init__(self, folder: Path) -> None:
        folder.mkdir()
        self.authority = folder / "authority.pem"
        self.microsoft = Microsoft()
        self.devops = AzureDevOps()
        self.browser = Browser(self)
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _through(self))
        self._server.daemon_threads = True
        self.certificate = _issue(folder, self.authority)
        self._serving = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def proxy(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self) -> Company:
        self._serving.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def answer(
        self, host: str, method: str, path: str, headers: Mapping[str, str], body: bytes
    ) -> _Reply:
        service = {SIGN_IN_HOST: self.microsoft, DEVOPS_HOST: self.devops}[host]
        return service.answer(method, path, headers, body)


def _through(company: Company) -> type[BaseHTTPRequestHandler]:
    """The proxy's side of one connection: a tunnel asked for, then the requests inside it."""

    class Tunnel(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        host = ""

        def do_CONNECT(self) -> None:
            self.host = self.path.rpartition(":")[0]
            self.send_response(200)
            self.end_headers()
            try:
                inside = company.certificate.wrap_socket(self.connection, server_side=True)
            except OSError:  # The certificate was not trusted.
                self.close_connection = True
                return
            self.connection = inside
            self.rfile, self.wfile = inside.makefile("rb"), inside.makefile("wb")
            self.close_connection = False

        def _inside(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            status, headers, answer = company.answer(
                self.host, self.command, self.path, self.headers, body
            )
            self.send_response(status)
            for name, value in headers:
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def do_GET(self) -> None:
            self._inside()

        def do_POST(self) -> None:
            self._inside()

        def finish(self) -> None:
            super().finish()
            self.connection.close()

        def log_message(self, format: str, *args: object) -> None:
            pass

    return Tunnel


def _issue(folder: Path, authority: Path) -> ssl.SSLContext:
    """A certificate for the two services signed by an authority made here, which is written
    to *authority*. Both hold to what Python 3.13 and later ask of a certificate."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = datetime.now(UTC)

    def signed(name: str, key: Any, by: x509.Name, signer: Any, *held: Any) -> x509.Certificate:
        made = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .issuer_name(by)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=1))
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
        )
        for extension, critical in held:
            made = made.add_extension(extension, critical)
        return made.sign(signer, hashes.SHA256())

    signs = {"key_cert_sign": True, "crl_sign": True}
    does_not = dict.fromkeys(
        (
            "digital_signature",
            "content_commitment",
            "key_encipherment",
            "data_encipherment",
            "key_agreement",
            "encipher_only",
            "decipher_only",
        ),
        False,
    )
    root_key, key = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    called = "The company's own authority"
    by = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, called)])
    root = signed(
        called,
        root_key,
        by,
        root_key,
        (x509.BasicConstraints(ca=True, path_length=None), True),
        (x509.KeyUsage(**signs, **does_not), True),
    )
    names = [x509.DNSName(host) for host in (SIGN_IN_HOST, DEVOPS_HOST)]
    certificate = signed(
        SIGN_IN_HOST,
        key,
        by,
        root_key,
        (x509.BasicConstraints(ca=False, path_length=None), True),
        (x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()), False),
        (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False),
        (x509.SubjectAlternativeName(names), False),
    )
    pem = serialization.Encoding.PEM
    authority.write_bytes(root.public_bytes(pem))
    shown = folder / "proxy.pem"
    shown.write_bytes(
        key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        + certificate.public_bytes(pem)
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(shown)
    return context


@pytest.fixture
def company(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Company]:
    """This computer behind the company's proxy, trusting the company's authority as Windows
    or a Linux image does one it was given, with the analyst at its browser."""
    with Company(tmp_path / "company") as stand_in:
        for name in ("NO_PROXY", "no_proxy", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("HTTPS_PROXY", stand_in.proxy)
        monkeypatch.setenv("SSL_CERT_FILE", str(stand_in.authority))
        monkeypatch.setattr(webbrowser, "open", stand_in.browser.open)
        yield stand_in
