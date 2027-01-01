"""The engines the quote store runs on (specs/workbench).

``sqlite`` is a file the store's process reads. ``sqlserver`` is SQL Server 2019 and
later, Azure SQL Database and Azure SQL Managed Instance, through Microsoft's mssql-python,
whose wheels carry ODBC Driver 18, so nothing is installed apart from the package;
``postgresql`` is PostgreSQL and its hosted forms (Azure
Database for PostgreSQL, Amazon RDS and Aurora, Cloud SQL, Databricks Lakebase), through
psycopg. Each enforces keys, runs a transaction across tables and runs DDL inside one, so a
migrate that fails part way changes nothing.

A :class:`Provider` is what the store needs of one family past SQLAlchemy Core: the URL it
makes from the server and database a host names (:func:`server_url`), how an app signs in to
it (:class:`SignIn`, through :func:`make_server_engine`'s connect hook), the longest name it
keeps whole (:func:`name_problems`), and the privileges a started app checks it holds
(:func:`missing_privileges`). The store's types on each engine are pinned where its tables are
derived (:mod:`._schema`), so the SQL a plan prints is the SQL the connected engine runs. A
sign-in's secret or token is handed to each connection as it is made: it is never in a URL,
and no error or log names it.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy import Connection, Engine, create_engine, event, inspect, text
from sqlalchemy.engine import URL, ExceptionContext, make_url

from haute._sign_in_waits import SignInStoppedError, wait_for_sign_in

if TYPE_CHECKING:
    from haute._quote_store._schema import StoreSchema

#: The connection attribute an Entra ID access token is handed to SQL Server's driver in.
SQL_COPT_SS_ACCESS_TOKEN = 1256
#: The connection attribute that bounds how long SQL Server's driver waits to sign in.
SQL_ATTR_LOGIN_TIMEOUT = 103
#: How long a connection to a server database may take to be made and signed in, in seconds.
CONNECT_TIMEOUT_SECONDS = 10
#: How long one statement may run, in seconds, before it is cancelled: a quote's reads and
#: writes take a fraction of it, so one that does not end is a database not answering.
STATEMENT_TIMEOUT_SECONDS = 30
#: How long a request waits for one of the engine's connections, in seconds, while every
#: one is taken.
POOL_TIMEOUT_SECONDS = 10
#: How many rows one INSERT holds at most on SQL Server. Each row's quote is looked up as it is
#: written: for a few hundred rows in one statement the server reads all of quote_details
#: instead, and waits for every quote being saved beside this one.
INSERT_ROWS = 100
#: The sign-ins that go through Microsoft Entra ID: a hosted app's managed identity, a
#: service principal, and the analyst's own sign-in, ``entra``, made in the browser.
ENTRA_SIGN_INS = frozenset({"managed-identity", "service-principal", "entra"})
#: The package an Entra ID sign-in needs besides the driver.
ENTRA_PACKAGE = "azure-identity"
#: What a sign-in without it on the store's SQL schema, on SQL Server, is asked to be given
#: (:func:`hiding`): it shows every table there and reads none.
VIEW_DEFINITION = "VIEW DEFINITION"
#: The privileges on a SQL schema either of which shows a sign-in every table in it.
_SHOWING = (VIEW_DEFINITION, "SELECT")
#: The most privileges one statement asks of the server: each binds its table's name and the
#: privilege, and SQL Server binds at most 2,100 values to a statement.
_ASKED_AT_ONCE = 500


class TokenCredential(Protocol):
    """What signs in through Entra ID: one of azure-identity's credentials, or a test's."""

    def get_token(self, *scopes: str) -> Any: ...


@dataclass(frozen=True, slots=True)
class _InTheBrowser:
    """The analyst's browser sign-in, waited for until the server is told to stop: it is then
    a sign-in refused, in azure-identity's own error."""

    credential: TokenCredential

    def get_token(self, *scopes: str) -> Any:
        from azure.core.exceptions import ClientAuthenticationError

        try:
            return wait_for_sign_in(lambda: self.credential.get_token(*scopes))
        except SignInStoppedError as exc:
            raise ClientAuthenticationError(str(exc)) from exc


@cache
def _analyst_credential() -> TokenCredential:
    """The analyst's own Entra ID sign-in, made in the browser as a token is first asked
    for, and kept for the process, so the editor and ``haute app serve`` ask once."""
    from azure.identity import InteractiveBrowserCredential

    return _InTheBrowser(InteractiveBrowserCredential())


@dataclass(frozen=True, slots=True)
class SignIn:
    """How a process signs in to a server database, as its environment or connection says and
    the variables it names hold what it needs: ``managed-identity`` (a hosted app's; a
    user-assigned identity's *client_id*, or none for the system-assigned one),
    ``service-principal`` (*tenant_id*, *client_id* and its *secret*), ``password``
    (*username* and its *secret*) or ``entra`` (the analyst's own, in the browser). *username*
    is also the role an Entra ID sign-in takes on PostgreSQL. The secret is never shown."""

    auth: str
    username: str | None = None
    client_id: str | None = None
    tenant_id: str | None = None
    secret: str | None = field(default=None, repr=False)

    @property
    def entra(self) -> bool:
        return self.auth in ENTRA_SIGN_INS

    def credential(self) -> TokenCredential:
        """The Entra ID credential this sign-in takes tokens from."""
        from azure.identity import ClientSecretCredential, ManagedIdentityCredential

        if self.auth == "entra":
            return _analyst_credential()
        if self.auth == "service-principal":
            return ClientSecretCredential(
                str(self.tenant_id), str(self.client_id), str(self.secret)
            )
        return ManagedIdentityCredential(client_id=self.client_id)


@dataclass(frozen=True, slots=True)
class Provider:
    """One family of engines the store runs on."""

    name: str
    #: The SQLAlchemy dialect its SQL is written in, a plan's printed SQL with it.
    dialect: str
    #: The SQLAlchemy driver its URL names.
    driver: str
    #: The longest table or column name it keeps whole, None for none Haute reaches.
    name_limit: int | None
    #: Whether that limit counts UTF-8 bytes rather than characters.
    limit_in_bytes: bool
    #: What an Entra ID token is asked for, None where no sign-in takes one.
    token_scope: str | None
    #: The distributions its driver needs in a release's image, pinned as installed here.
    packages: tuple[str, ...]


PROVIDERS: Mapping[str, Provider] = {
    "sqlite": Provider("sqlite", "sqlite", "pysqlite", None, False, None, ()),
    "sqlserver": Provider(
        "sqlserver",
        "mssql",
        "mssqlpython",
        128,
        False,
        "https://database.windows.net/.default",
        ("mssql-python",),
    ),
    "postgresql": Provider(
        "postgresql",
        "postgresql",
        "psycopg",
        63,
        True,
        "https://ossrdbms-aad.database.windows.net/.default",
        ("psycopg", "psycopg-binary"),
    ),
}
#: Each provider by the SQLAlchemy dialect its URLs name.
_BY_DIALECT: Mapping[str, Provider] = {each.dialect: each for each in PROVIDERS.values()}


def provider_of(url: str) -> Provider:
    """The provider whose engine *url* names: :class:`ValueError` for a dialect the store does
    not run on or a driver its provider does not connect through."""
    parsed = make_url(url)
    provider = _BY_DIALECT.get(parsed.get_backend_name())
    if provider is None:
        raise ValueError(
            f"The quote store does not run on {parsed.get_backend_name()}: its providers are "
            + ", ".join(PROVIDERS)
            + "."
        )
    if provider.name != "sqlite" and parsed.get_driver_name() != provider.driver:
        raise ValueError(
            f"A {provider.name} store connects through {provider.driver}: the URL names "
            f"{provider.dialect}+{provider.driver}, not {parsed.drivername}."
        )
    return provider


def _odbc_value(value: str) -> str:
    """*value* as an ODBC connection string holds it, braced when it would otherwise end the
    attribute."""
    if any(mark in value for mark in ";{}=") or value != value.strip():
        return "{" + value.replace("}", "}}") + "}"
    return value


def _sqlserver_address(server: str) -> tuple[str, int | None]:
    """*server* as SQL Server's own clients take it, ``tcp:name,1433``, as its host and port,
    None where it names none: the protocol is left out, TCP being the only one a server on
    another machine is reached over."""
    address = server.strip()
    if address[:4].casefold() == "tcp:":
        address = address[4:].strip()
    host, comma, number = address.rpartition(",")
    if comma and number.strip().isdigit():
        return host.strip(), int(number)
    return address, None


def server_url(provider: Provider, server: str, database: str) -> str:
    """The URL of *provider*'s database *database* on *server*, as a host names them: the
    server as the engine's own clients take it (``tcp:name,1433`` on SQL Server, ``host:port``
    on PostgreSQL), with no sign-in in it, and on SQL Server encrypted."""
    if provider.name == "sqlserver":
        host, port = _sqlserver_address(server)
        url = URL.create(
            "mssql+mssqlpython",
            host=host,
            port=port,
            database=database,
            query={"Encrypt": "yes"},
        )
    else:
        host, port = server, None
        name, _, number = server.partition(":")
        if number.isdigit():
            host, port = name, int(number)
        url = URL.create("postgresql+psycopg", host=host, port=port, database=database)
    return url.render_as_string(hide_password=False)


def _without(odbc: str, *keys: str) -> str:
    """The ODBC connection string *odbc* without the attributes *keys*, whatever their case."""
    dropped = {key.casefold() for key in keys}
    kept = [
        part for part in odbc.split(";") if part.split("=", 1)[0].strip().casefold() not in dropped
    ]
    return ";".join(kept)


def _access_token(token: str) -> bytes:
    """*token* as SQL Server's ODBC driver takes one: its UTF-16-LE bytes after their length."""
    raw = token.encode("utf-16-le")
    return struct.pack(f"<I{len(raw)}s", len(raw), raw)


def connect_hook(
    provider: Provider, sign_in: SignIn, credential: TokenCredential | None = None
) -> Callable[[Any, Any, list[Any], dict[str, Any]], None]:
    """SQLAlchemy's ``do_connect`` hook signing each new connection to *provider*'s database
    in as *sign_in* says: an Entra ID token asked of *credential* (the sign-in's own unless
    given) as the connection is made, which the credential renews as it nears its end, or the
    password. On SQL Server the token goes in the driver's access-token attribute, and any
    other sign-in the connection string holds (an integrated one, a user, a password or an
    authentication method) is taken out."""
    if sign_in.entra and credential is None:
        credential = sign_in.credential()
    scope = str(provider.token_scope)

    def secret() -> str:
        if credential is not None:
            return str(credential.get_token(scope).token)
        return str(sign_in.secret)

    def connect(_dialect: Any, _record: Any, cargs: list[Any], cparams: dict[str, Any]) -> None:
        if provider.name == "sqlserver":
            odbc = _without(str(cargs[0]), "Trusted_Connection", "UID", "PWD", "Authentication")
            if sign_in.entra:
                cparams["attrs_before"] = {
                    **cparams.get("attrs_before", {}),
                    SQL_COPT_SS_ACCESS_TOKEN: _access_token(secret()),
                }
            else:
                odbc += f";UID={_odbc_value(str(sign_in.username))};PWD={_odbc_value(secret())}"
            cargs[0] = odbc
        else:
            cparams["user"] = sign_in.username
            cparams["password"] = secret()

    return connect


def deadline_hook(
    provider: Provider,
) -> Callable[[Any, Any, list[Any], dict[str, Any]], None]:
    """SQLAlchemy's ``do_connect`` hook giving each new connection to *provider*'s database its
    deadlines (:data:`CONNECT_TIMEOUT_SECONDS`, :data:`STATEMENT_TIMEOUT_SECONDS`), so a
    database that stops answering is refused in seconds, not when the operating system gives
    up: on PostgreSQL libpq's connect timeout, the server's statement timeout and a TCP user
    timeout for data a host never acknowledges; on SQL Server the driver's sign-in timeout,
    its query timeout set on the connection once made (:func:`_statement_deadline`)."""

    def connect(_dialect: Any, _record: Any, _cargs: list[Any], cparams: dict[str, Any]) -> None:
        if provider.name == "sqlserver":
            cparams["attrs_before"] = {
                **cparams.get("attrs_before", {}),
                SQL_ATTR_LOGIN_TIMEOUT: CONNECT_TIMEOUT_SECONDS,
            }
            return
        cparams["connect_timeout"] = CONNECT_TIMEOUT_SECONDS
        cparams["tcp_user_timeout"] = CONNECT_TIMEOUT_SECONDS * 1000
        options = str(cparams.get("options") or "")
        cparams["options"] = (
            f"{options} -c statement_timeout={STATEMENT_TIMEOUT_SECONDS * 1000}".strip()
        )

    return connect


def _statement_deadline(dbapi_connection: Any, _record: Any) -> None:
    """SQL Server's query timeout on a connection just made: the driver's, client-side, so a
    server that never answers is bounded too."""
    dbapi_connection.timeout = STATEMENT_TIMEOUT_SECONDS


#: What SQL Server's driver says of a connection the server ended as a statement ran, which
#: SQLAlchemy does not know for one lost.
_ENDED_BY_THE_SERVER = "Connection may have been terminated by the server"


def _connection_lost(context: ExceptionContext) -> None:
    """Whether a driver's error is of a connection lost, put right where SQLAlchemy has it
    wrong for SQL Server: one never made was not lost, as nothing was sent on it, and one the
    server ended as a statement ran was. One found dead as it is checked before use is left as
    it is, since another is then made in its place."""
    if context.connection is None and not context.is_pre_ping:
        context.is_disconnect = False
    elif _ENDED_BY_THE_SERVER in str(context.original_exception):
        context.is_disconnect = True


def make_server_engine(
    url: str, sign_in: SignIn | None, *, credential: TokenCredential | None = None
) -> Engine:
    """An engine on the server database at *url*, each connection signed in as *sign_in* says,
    made, signed in and running each statement within its deadlines (:func:`deadline_hook`),
    and checked before it is handed out, since a hosted database closes idle ones; a request
    waits :data:`POOL_TIMEOUT_SECONDS` at most for a connection while every one is taken.
    Each statement reads what is committed as it runs, whatever the database's own default: a
    write that waited for a quote another held reads what that one wrote (``QuoteBook._hold``),
    never a snapshot from before it waited. A long schedule is sent :data:`INSERT_ROWS` at a
    time."""
    provider = provider_of(url)
    engine = create_engine(
        url,
        pool_pre_ping=True,
        pool_timeout=POOL_TIMEOUT_SECONDS,
        isolation_level="READ COMMITTED",
        insertmanyvalues_page_size=INSERT_ROWS,
    )
    event.listen(engine, "handle_error", _connection_lost)
    event.listen(engine, "do_connect", deadline_hook(provider))
    if provider.name == "sqlserver":
        event.listen(engine, "connect", _statement_deadline)
    if sign_in is not None:
        event.listen(engine, "do_connect", connect_hook(provider, sign_in, credential))
    return engine


def name_problems(provider: Provider, names: Iterable[str]) -> list[str]:
    """Each of *names* longer than *provider* keeps whole, which it would refuse or shorten."""
    if provider.name_limit is None:
        return []
    unit = "bytes" if provider.limit_in_bytes else "characters"
    problems: list[str] = []
    for name in dict.fromkeys(names):
        size = len(name.encode("utf-8")) if provider.limit_in_bytes else len(name)
        if size > provider.name_limit:
            problems.append(
                f"the name {name} is {size} {unit} long, past the {provider.name_limit} "
                f"{provider.name} keeps whole: shorten it"
            )
    return problems


def _privileges(schema: StoreSchema) -> list[tuple[str, str]]:
    """Each table of *schema* with each privilege a started app needs on it: quote_details read,
    written and changed, every other table of the form's read, written, emptied and, by an
    amendment, changed, and the activity read and written."""
    needed: list[tuple[str, str]] = []
    for stored in schema.tables:
        kinds = (
            ("SELECT", "INSERT", "UPDATE")
            if stored is schema.details
            else ("SELECT", "INSERT", "UPDATE", "DELETE")
        )
        needed.extend((stored.table.name, kind) for kind in kinds)
    needed.extend((schema.activity.name, kind) for kind in ("SELECT", "INSERT"))
    return needed


def _quoted(name: str, open_: str, close: str) -> str:
    return open_ + name.replace(close, close + close) + close


def missing_privileges(
    connection: Connection, schema: StoreSchema, tables: Collection[str] | None = None
) -> list[tuple[str, str]]:
    """Each privilege the sign-in on *connection* lacks that a started app needs on *schema*'s
    tables (:func:`lacking`). With *tables*, the tables the database holds, only theirs are
    asked."""
    needed = [
        (table, kind) for table, kind in _privileges(schema) if tables is None or table in tables
    ]
    return lacking(connection, schema.metadata.schema, needed)


def lacking(
    connection: Connection, sql_schema: str | None, needed: Iterable[tuple[str, str]]
) -> list[tuple[str, str]]:
    """Which of *needed*, each a table of the SQL schema *sql_schema* and a privilege on it,
    ``("policy", "SELECT")``, the sign-in on *connection* lacks; none on SQLite, a file whose
    reader may do anything. The database is to hold each table: PostgreSQL refuses the question
    of one it does not, and SQL Server answers it as a privilege not held. They are asked
    together, a statement for as many as one may bind (``_ASKED_AT_ONCE``), each statement a
    round trip to the server."""
    dialect = connection.dialect.name
    if dialect not in ("mssql", "postgresql"):
        return []
    open_, close = ("[", "]") if dialect == "mssql" else ('"', '"')
    probe = (
        "HAS_PERMS_BY_NAME(:n{at}, 'OBJECT', :k{at})"
        if dialect == "mssql"
        else "has_table_privilege(:n{at}, :k{at})"
    )
    asked: list[tuple[str, str, str]] = []
    for table, kind in needed:
        name = _quoted(table, open_, close)
        if sql_schema:
            name = _quoted(sql_schema, open_, close) + "." + name
        asked.append((table, kind, name))
    missing: list[tuple[str, str]] = []
    for start in range(0, len(asked), _ASKED_AT_ONCE):
        batch = asked[start : start + _ASKED_AT_ONCE]
        statement = text("SELECT " + ", ".join(probe.format(at=at) for at in range(len(batch))))
        params = {
            key: value
            for at, (_, kind, name) in enumerate(batch)
            for key, value in ((f"n{at}", name), (f"k{at}", kind))
        }
        held = connection.execute(statement, params).one()
        missing.extend(
            (table, kind) for (table, kind, _), has in zip(batch, held, strict=True) if not has
        )
    return missing


def hiding(connection: Connection, sql_schema: str | None) -> str | None:
    """The SQL schema the store's tables are in, *sql_schema* or the connection's default, by its
    name, where the sign-in on *connection* may not be shown every table it holds; None where it
    is. SQL Server shows a sign-in no table it may do nothing to, unless it may view the
    definition of all the schema holds or read it all: a table the owners then deny it by name
    is one they hide. PostgreSQL and SQLite show every table."""
    if connection.dialect.name != "mssql":
        return None
    name = sql_schema or inspect(connection).default_schema_name
    asked = (f"HAS_PERMS_BY_NAME(QUOTENAME(:name), 'SCHEMA', '{kind}')" for kind in _SHOWING)
    shown = connection.execute(text(f"SELECT {', '.join(asked)}"), {"name": name}).one()
    return None if any(shown) else name
