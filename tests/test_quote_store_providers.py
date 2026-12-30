"""The quote store on SQL Server and PostgreSQL (specs/workbench): where a server environment's
database is and how the app signs in to it, read from the host's variables with nothing of
either shown; each connection signed in as the release declares, an Entra ID token asked for
as it is made; the store's types pinned on each engine; names past an engine's limit refused
in the plan; the image's drivers; and, on each server the environment names
(tests/_store_servers.py), tables in a SQL
schema of their own made and changed by the SQL Haute writes, the app's check of collations
and privileges, and a release started apart from its project signing in as it declares."""

from __future__ import annotations

import json
import re
import socket
import struct
import threading
import time
import uuid
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.dialects import mssql, postgresql
from sqlalchemy.dialects.mssql.mssqlpython import MSDialect_mssqlpython
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.schema import CreateTable

import haute._quote_store._providers as providers_module
from haute._credential_security import validate_credential_free_uri
from haute._failure_answers import classify_failure
from haute._project_context import current_project
from haute._quote_store import (
    HOST_VARIABLES,
    QuoteStoreEnvironmentError,
    QuoteStoreError,
    QuoteStoreUnreachableError,
    SignIn,
    Source,
    open_book,
    resolve_store,
)
from haute._quote_store._migrate import offline_plan, plan
from haute._quote_store._providers import (
    PROVIDERS,
    SQL_ATTR_LOGIN_TIMEOUT,
    SQL_COPT_SS_ACCESS_TOKEN,
    _privileges,
    connect_hook,
    deadline_hook,
    hiding,
    make_server_engine,
    missing_privileges,
    server_url,
)
from haute._quote_store._rows import KEPT_KEY
from haute._quote_store._schema import store_schema, structure
from haute._quote_store._store import make_engine, reaching, unreached
from haute._workbench_app import create_app, hosted_store, read_release, store_dependencies
from haute._workbench_app_store import StoreGate
from haute._workbench_config import StoreEnvironment
from haute._workbench_form import FormSpec, with_own_tables
from tests._project import use_project
from tests._store_servers import Target, backends, configured, database
from tests._workbench_helpers import entry_rows
from tests.test_quote_book import ANA, HAUTE, RELEASE, Clock, bind, make, save, undo
from tests.test_quote_book_amend import (
    DOCUMENT,
    FORM,
    VALUES,
    _answer,
    _dearer,
    amend,
    final,
    sheets,
)
from tests.test_quote_book_changes import MIDYEAR, action, change
from tests.test_workbench_app_quotes import Page, _write_release

pytestmark = pytest.mark.every_case_on_store_servers

PROJECT = "motor"
TEST = "test"
#: A sign-in by password, its two variables named.
PASSWORD = {"username_env": "STORE_USER", "password_env": "STORE_PASSWORD"}


def form(*tables: dict[str, Any]) -> FormSpec:
    return with_own_tables(
        FormSpec.model_validate(
            {
                "name": PROJECT,
                "schema": {"tables": list(tables)},
                "pages": [
                    {
                        "id": "p",
                        "title": "Sheet 1",
                        "width": 1280,
                        "sections": [{"id": "s", "title": "s", "height": 120, "widgets": []}],
                    }
                ],
            }
        )
    )


def column(name: str, type_: str = "str") -> dict[str, Any]:
    return {"name": name, "type": type_}


def table(name: str, *columns: dict[str, Any], rows: str = "one") -> dict[str, Any]:
    """A schema table of inputs."""
    return {"name": name, "rows": rows, "inputs": list(columns)}


POLICY = table(
    "policy",
    column("region"),
    column("value", "float"),
    column("start", "date"),
    column("telematics", "bool"),
    column("drivers", "int"),
)


class Credential:
    """A stand-in for azure-identity's credentials: a new token each time one is asked for."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, ...]] = []

    def get_token(self, *scopes: str) -> Any:
        self.asked.append(scopes)
        return SimpleNamespace(token=f"token-{len(self.asked)}")


def _packed(token: str) -> bytes:
    raw = token.encode("utf-16-le")
    return struct.pack(f"<I{len(raw)}s", len(raw), raw)


# ── Where a server's database is, and how the app signs in ───────────────


def test_a_server_location_is_made_from_its_parts_holding_no_sign_in() -> None:
    declared = (StoreEnvironment("prod", "sqlserver", "password", PASSWORD),)
    environ = {
        "HAUTE_STORE_SERVER": "tcp:hidden-sql.database.windows.net,1433",
        "HAUTE_STORE_DATABASE": "hidden-quotes",
        "HAUTE_STORE_SCHEMA": "hidden_pricing",
        "STORE_USER": "quotes_app",
        "STORE_PASSWORD": "hidden;secret}",
    }

    store = resolve_store(declared, "prod", environ)

    # The server as SQL Server's own clients take it, encryption, and no sign-in, as the
    # connection string mssql-python is handed.
    parsed = make_url(store.url)
    assert parsed.drivername == "mssql+mssqlpython"
    assert MSDialect_mssqlpython().create_connect_args(parsed) == (
        ("Server=hidden-sql.database.windows.net,1433;Database=hidden-quotes;Encrypt=yes",),
        {},
    )
    assert validate_credential_free_uri(store.url) == store.url
    assert store.sql_schema == "hidden_pricing"
    assert store.sign_in == SignIn("password", username="quotes_app", secret="hidden;secret}")
    # Nothing of where it is or how it signs in is shown.
    assert "hidden" not in repr(store)

    pg = resolve_store(
        (StoreEnvironment("prod", "postgresql", "password", PASSWORD),),
        "prod",
        {**environ, "HAUTE_STORE_SERVER": "hidden-pg.example.com:6432"},
    )
    parsed = make_url(pg.url)
    assert (parsed.drivername, parsed.host, parsed.port, parsed.database) == (
        "postgresql+psycopg",
        "hidden-pg.example.com",
        6432,
        "hidden-quotes",
    )


@pytest.mark.parametrize(
    ("server", "says"),
    [
        ("tcp:pricing.database.windows.net,1433", "Server=pricing.database.windows.net,1433"),
        ("TCP: pricing.database.windows.net , 1433", "Server=pricing.database.windows.net,1433"),
        ("pricing.database.windows.net", "Server=pricing.database.windows.net"),
        ("localhost,14330", "Server=localhost,14330"),
    ],
)
def test_a_sqlserver_server_is_taken_as_its_own_clients_write_it(server: str, says: str) -> None:
    url = make_url(server_url(PROVIDERS["sqlserver"], server, "quotes"))

    (connection_string,), _ = MSDialect_mssqlpython().create_connect_args(url)

    assert connection_string == f"{says};Database=quotes;Encrypt=yes"


def test_an_entra_sign_in_reads_only_what_its_identity_needs() -> None:
    system = resolve_store(
        (StoreEnvironment("prod", "sqlserver", "managed-identity"),),
        "prod",
        {"HAUTE_STORE_SERVER": "s", "HAUTE_STORE_DATABASE": "d"},
    )
    assert system.sign_in == SignIn("managed-identity")
    principal = StoreEnvironment(
        "prod",
        "sqlserver",
        "service-principal",
        {"tenant_id_env": "T", "client_id_env": "C", "client_secret_env": "S"},
    )
    signed = resolve_store(
        (principal,),
        "prod",
        {"HAUTE_STORE_URL": "mssql+mssqlpython://s/d", "T": "t", "C": "c", "S": "s3"},
    )
    assert signed.sign_in == SignIn("service-principal", client_id="c", tenant_id="t", secret="s3")


@pytest.mark.parametrize(
    ("provider", "environ", "says"),
    [
        ("sqlserver", {"HAUTE_STORE_SERVER": "hidden-a"}, "set HAUTE_STORE_SERVER and"),
        (
            "sqlserver",
            {"HAUTE_STORE_URL": "mssql+mssqlpython://hidden-u:hidden-p@hidden-a/hidden-b"},
            "holds a sign-in",
        ),
        (
            "sqlserver",
            {"HAUTE_STORE_URL": "mssql+mssqlpython://hidden-a/hidden-b?Password=hidden-p"},
            "holds a sign-in",
        ),
        (
            "sqlserver",
            {"HAUTE_STORE_URL": "mssql+mssqlpython://hidden-a/hidden-b?UID=hidden"},
            "holds a sign-in (UID)",
        ),
        (
            "sqlserver",
            {"HAUTE_STORE_URL": "mssql+mssqlpython://hidden-a/b?Authentication=hidden"},
            "holds a sign-in",
        ),
        (
            "sqlserver",
            {
                "HAUTE_STORE_URL": "mssql+mssqlpython:///?odbc_connect=Server%3Dhidden-a%3BUID%3Dhidden"
            },
            "holds a sign-in (UID)",
        ),
        (
            "sqlserver",
            {"HAUTE_STORE_URL": "mssql+pyodbc://hidden-a/hidden-b"},
            "through mssqlpython",
        ),
        ("sqlserver", {"HAUTE_STORE_URL": "postgresql+psycopg://hidden-a/b"}, "not a sqlserver"),
        ("postgresql", {"HAUTE_STORE_URL": "oracle://hidden-a/hidden-b"}, "does not run on"),
    ],
    ids=[
        "no database",
        "user in the URL",
        "password asked of the URL",
        "user attribute",
        "authentication attribute",
        "ODBC user",
        "driver",
        "provider",
        "engine",
    ],
)
def test_a_server_location_unfit_or_holding_a_sign_in_is_refused_naming_neither(
    provider: str, environ: dict[str, str], says: str
) -> None:
    declared = (StoreEnvironment("prod", provider, "managed-identity", {"username_env": "R"}),)

    with pytest.raises(QuoteStoreEnvironmentError) as refused:
        resolve_store(declared, "prod", {**environ, "R": "role"})

    assert says in str(refused.value)
    assert "hidden" not in str(refused.value)


def test_a_sign_in_whose_variable_holds_nothing_is_refused_naming_the_variable() -> None:
    declared = (StoreEnvironment("prod", "postgresql", "password", PASSWORD),)
    environ = {"HAUTE_STORE_SERVER": "s", "HAUTE_STORE_DATABASE": "d", "STORE_USER": "app"}

    with pytest.raises(QuoteStoreEnvironmentError, match="its password from STORE_PASSWORD"):
        resolve_store(declared, "prod", environ)
    with pytest.raises(QuoteStoreEnvironmentError, match="STORE_PASSWORD"):
        resolve_store(declared, "prod", {**environ, "STORE_PASSWORD": "  "})


def test_a_url_that_does_not_parse_is_refused_without_repeating_it() -> None:
    declared = (StoreEnvironment("prod", "sqlserver", "managed-identity"),)

    with pytest.raises(QuoteStoreEnvironmentError, match="is not a connection URL") as refused:
        resolve_store(declared, "prod", {"HAUTE_STORE_URL": "hidden-server hidden-database"})
    assert "hidden" not in str(refused.value)


def test_a_connection_the_server_refuses_is_said_without_the_drivers_words() -> None:
    # psycopg's and mssql-python's own text names the server, its port and who signs in.
    said = 'connection to server at "hidden-host", port 5432 failed: for user "hidden-user"'
    url = "postgresql+psycopg://hidden-host/quotes"

    with pytest.raises(QuoteStoreEnvironmentError) as refused, reaching(url, "prod"):
        raise OperationalError(None, None, Exception(said))

    # Named by what places the database and signs in to it: the host's variables, unless a
    # connection names it.
    assert str(refused.value) == (
        "The prod quote store's database could not be reached, or it refused the sign-in: "
        f"check {HOST_VARIABLES}."
    )
    assert "hidden" not in str(refused.value)
    assert refused.value.__suppress_context__ and refused.value.__cause__ is None
    with (
        pytest.raises(QuoteStoreEnvironmentError) as connected,
        reaching(url, "dev", "connections.toml [dev]"),
    ):
        raise OperationalError(None, None, Exception(said))
    assert str(connected.value).endswith("refused the sign-in: check connections.toml [dev].")
    # A statement's failure, and anything on a SQLite file, is the store's own to say.
    statement = OperationalError("SELECT 1", {}, Exception("deadlock"))
    with pytest.raises(OperationalError), reaching(url, "prod"):
        raise statement
    with pytest.raises(OperationalError), reaching("sqlite:///store.sqlite", "dev"):
        raise OperationalError(None, None, Exception("unable to open database file"))


# ── Each connection signed in as it is made ──────────────────────────────


def test_a_sqlserver_connection_takes_a_fresh_entra_token_and_no_integrated_sign_in() -> None:
    credential = Credential()
    hook = connect_hook(PROVIDERS["sqlserver"], SignIn("managed-identity"), credential)
    first: list[Any] = ["Server=s;Database=d;Encrypt=yes;Authentication=ActiveDirectoryIntegrated"]
    params: dict[str, Any] = {}

    hook(None, None, first, params)

    assert first == ["Server=s;Database=d;Encrypt=yes"]
    assert params == {"attrs_before": {SQL_COPT_SS_ACCESS_TOKEN: _packed("token-1")}}
    assert credential.asked == [("https://database.windows.net/.default",)]
    # The next connection asks again, so a token past its life is never handed on.
    again: dict[str, Any] = {}
    hook(None, None, ["Server=s"], again)
    assert again["attrs_before"][SQL_COPT_SS_ACCESS_TOKEN] == _packed("token-2")


def test_a_password_sign_in_is_handed_to_each_connection_never_put_in_the_url() -> None:
    hook = connect_hook(PROVIDERS["sqlserver"], SignIn("password", username="app", secret="p;w}d"))
    odbc: list[Any] = ["Server=s;Trusted_Connection=Yes;UID=other"]
    hook(None, None, odbc, {})
    assert odbc == ["Server=s;UID=app;PWD={p;w}}d}"]

    credential = Credential()
    pg = connect_hook(
        PROVIDERS["postgresql"], SignIn("managed-identity", username="role"), credential
    )
    params: dict[str, Any] = {}
    pg(None, None, [], params)
    assert params == {"user": "role", "password": "token-1"}
    assert credential.asked == [("https://ossrdbms-aad.database.windows.net/.default",)]


def test_a_server_engine_signs_in_through_its_hook_and_checks_a_connection_before_use() -> None:
    sign_in = SignIn("password", username="app", secret="hidden")
    engine = make_server_engine("postgresql+psycopg://localhost:1/quotes", sign_in)
    try:
        assert engine.pool._pre_ping
        # Its deadlines, then its sign-in.
        assert len(engine.dialect.dispatch.do_connect) == 2
        assert "hidden" not in repr(engine)
    finally:
        engine.dispose()


def test_each_connection_is_given_its_deadlines_beside_its_sign_in() -> None:
    pg: dict[str, Any] = {"options": "-c search_path=quotes"}
    deadline_hook(PROVIDERS["postgresql"])(None, None, [], pg)
    assert pg == {
        "options": "-c search_path=quotes -c statement_timeout=30000",
        "connect_timeout": 10,
        "tcp_user_timeout": 10000,
    }
    sqlserver: dict[str, Any] = {}
    deadline_hook(PROVIDERS["sqlserver"])(None, None, ["Server=s"], sqlserver)
    connect_hook(PROVIDERS["sqlserver"], SignIn("managed-identity"), Credential())(
        None, None, ["Server=s"], sqlserver
    )
    assert sqlserver == {
        "attrs_before": {SQL_ATTR_LOGIN_TIMEOUT: 10, SQL_COPT_SS_ACCESS_TOKEN: _packed("token-1")}
    }


@pytest.fixture
def silent() -> Iterator[int]:
    """A port that takes connections and never answers, as a database that stopped answering
    does."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(64)
    held: list[socket.socket] = []

    def accept() -> None:
        while True:
            try:
                held.append(listener.accept()[0])
            except OSError:
                return

    threading.Thread(target=accept, daemon=True).start()
    try:
        yield listener.getsockname()[1]
    finally:
        listener.close()
        for each in held:
            each.close()


@pytest.mark.parametrize(("provider", "address"), [("postgresql", "{}"), ("sqlserver", "tcp:{}")])
def test_a_database_that_never_answers_closes_the_quotes_within_the_deadline(
    silent: int, provider: str, address: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(providers_module, "CONNECT_TIMEOUT_SECONDS", 1)
    separator = ":" if provider == "postgresql" else ","
    url = server_url(PROVIDERS[provider], address.format(f"127.0.0.1{separator}{silent}"), "q")
    gate = StoreGate(
        partial(
            open_book,
            url,
            form(POLICY),
            environment=TEST,
            haute_version="1",
            sign_in=SignIn("password", username="app", secret="unused"),
        )
    )
    started = time.monotonic()

    with ThreadPoolExecutor(max_workers=20) as requests:
        states = list(requests.map(lambda _: gate.state(), range(20)))

    # Every request is answered within the deadline, one check serving them all.
    assert time.monotonic() - started < 5
    assert {(state.open, state.error_code) for state in states} == {
        (False, "quote_store_unreachable")
    }


@pytest.mark.parametrize(("provider", "address"), [("postgresql", "{}"), ("sqlserver", "tcp:{}")])
def test_a_connection_never_made_is_a_store_not_reached_and_no_connection_lost(
    silent: int, provider: str, address: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A quote read or saved while the database is away was sent nowhere: the quotes close, and
    each page asks again by itself."""
    monkeypatch.setattr(providers_module, "CONNECT_TIMEOUT_SECONDS", 1)
    separator = ":" if provider == "postgresql" else ","
    url = server_url(PROVIDERS[provider], address.format(f"127.0.0.1{separator}{silent}"), "q")
    engine = make_engine(url, sign_in=SignIn("password", username="app", secret="unused"))
    try:
        with pytest.raises(DBAPIError) as refused:
            engine.connect()
    finally:
        engine.dispose()

    assert unreached(refused.value)
    answer = classify_failure(refused.value)
    assert answer is not None and answer.code == "quote_store_unreachable"


# ── The store's types on each engine ──────────────────────────────────────


def test_the_store_types_are_pinned_on_sql_server_the_identity_exact_in_every_table() -> None:
    schema = store_schema(form(POLICY), sql_schema="pricing")

    def ddl(table: Any, dialect: Any) -> str:
        return str(CreateTable(table).compile(dialect=dialect))

    policy = ddl(schema.by_name("policy").table, mssql.dialect())
    assert "CREATE TABLE pricing.policy" in policy
    assert "quote_reference NVARCHAR(80) COLLATE Latin1_General_100_BIN2 NOT NULL" in policy
    for pinned in (
        "region NVARCHAR(max) NULL",
        "value FLOAT(53) NULL",
        "start DATE NULL",
        "telematics BIT NULL",
        "drivers BIGINT NULL",
    ):
        assert pinned in policy
    assert "REFERENCES pricing.quote_details (quote_reference, quote_option)" in policy
    details = ddl(schema.details.table, mssql.dialect())
    assert "saved_at DATETIME2(6) NOT NULL" in details
    assert "saved_by NVARCHAR(640) COLLATE Latin1_General_100_BIN2 NOT NULL" in details
    activity = ddl(schema.activity, mssql.dialect())
    assert "quote_reference NVARCHAR(80) COLLATE Latin1_General_100_BIN2 NOT NULL" in activity
    assert "activity_id INTEGER NOT NULL IDENTITY" in activity

    on_postgresql = ddl(schema.by_name("policy").table, postgresql.dialect())
    for pinned in (
        "quote_reference VARCHAR(40) NOT NULL",
        "region TEXT",
        "value DOUBLE PRECISION",
        "start DATE",
        "telematics BOOLEAN",
    ):
        assert pinned in on_postgresql
    assert "GENERATED BY DEFAULT AS IDENTITY" in ddl(schema.activity, postgresql.dialect())


# ── Names and drivers ──────────────────────────────────────────────────────


def test_a_name_too_long_for_postgresql_is_refused_in_the_plan() -> None:
    long = "a" * 64
    wanted = structure(form(table("policy", column("region"))))
    # Past the form's own 63-character rule, as a structure made elsewhere could be.
    wanted["tables"][-1]["columns"][0]["name"] = long

    refused = plan(wanted, None, provider=PROVIDERS["postgresql"])

    assert refused.refusals == (
        f"the name {long} is 64 bytes long, past the 63 postgresql keeps whole: shorten it",
    )
    assert plan(wanted, None, provider=PROVIDERS["sqlserver"]).refusals == ()


def test_a_release_image_takes_each_declared_providers_driver() -> None:
    assert store_dependencies(()) == ("sqlalchemy", "alembic")
    assert store_dependencies(
        (
            StoreEnvironment("prod", "sqlserver", "managed-identity"),
            StoreEnvironment("dev2", "sqlite"),
        )
    ) == ("sqlalchemy", "alembic", "mssql-python", "azure-identity")
    assert store_dependencies((StoreEnvironment("prod", "postgresql", "password", PASSWORD),)) == (
        "sqlalchemy",
        "alembic",
        "psycopg",
        "psycopg-binary",
    )


def test_a_started_app_names_each_privilege_its_sign_in_lacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    schema = store_schema(form(POLICY), sql_schema="pri]cing")
    asked: list[list[tuple[str, str]]] = []

    def execute(_statement: Any, params: dict[str, str]) -> Any:
        pairs = [(params[f"n{at}"], params[f"k{at}"]) for at in range(len(params) // 2)]
        asked.append(pairs)
        held = [pair != ("[pri]]cing].[policy]", "DELETE") for pair in pairs]
        return SimpleNamespace(one=lambda: tuple(1 if each else 0 for each in held))

    connection = SimpleNamespace(dialect=SimpleNamespace(name="mssql"), execute=execute)
    assert missing_privileges(connection, schema) == [("policy", "DELETE")]  # type: ignore[arg-type]
    # Every privilege asked in one statement, a round trip to the server.
    assert len(asked) == 1
    asked_at_once = asked[0]
    kinds = set(asked_at_once)
    assert ("[pri]]cing].[quote_details]", "UPDATE") in kinds
    # An amendment changes the rows of any other table where they are.
    assert ("[pri]]cing].[policy]", "UPDATE") in kinds
    assert ("[pri]]cing].[haute_activity]", "INSERT") in kinds
    # More than a statement may bind are asked a few to a statement, answering the same.
    monkeypatch.setattr(providers_module, "_ASKED_AT_ONCE", 2)
    asked.clear()
    assert missing_privileges(connection, schema) == [("policy", "DELETE")]  # type: ignore[arg-type]
    assert len(asked) > 1
    assert all(len(each) <= 2 for each in asked)
    assert [pair for each in asked for pair in each] == asked_at_once
    sqlite = SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))
    assert missing_privileges(sqlite, schema) == []  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("held", "hidden"), [((0, 0), "pri]cing"), ((1, 0), None), ((0, 1), None), ((1, 1), None)]
)
def test_sql_server_hides_tables_from_a_sign_in_that_may_neither_view_nor_read_the_schema(
    held: tuple[int, int], hidden: str | None
) -> None:
    asked: list[tuple[str, dict[str, str]]] = []

    def execute(statement: Any, params: dict[str, str]) -> Any:
        asked.append((str(statement), params))
        return SimpleNamespace(one=lambda: held)

    connection = SimpleNamespace(dialect=SimpleNamespace(name="mssql"), execute=execute)
    assert hiding(connection, "pri]cing") == hidden  # type: ignore[arg-type]
    [(statement, params)] = asked
    # The name is bound, and quoted by the server, which would else find no such schema.
    for kind in ("VIEW DEFINITION", "SELECT"):
        assert f"HAS_PERMS_BY_NAME(QUOTENAME(:name), 'SCHEMA', '{kind}')" in statement
    assert params == {"name": "pri]cing"}
    for shows_all in ("postgresql", "sqlite"):
        connection = SimpleNamespace(dialect=SimpleNamespace(name=shows_all))
        assert hiding(connection, "pri]cing") is None  # type: ignore[arg-type]


# ── On each server the environment names ─────────────────────────────────


@pytest.fixture(
    params=[pytest.param(name, marks=pytest.mark.store_servers) for name in configured()]
)
def server(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Target]:
    """A database of the test's own on each server the run has."""
    with database(request.param, tmp_path) as target:
        yield target


@pytest.fixture(
    params=[
        pytest.param(name, marks=pytest.mark.store_servers)
        for name in configured()
        if name == "sqlserver"
    ]
)
def sqlserver(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Target]:
    """A database of the test's own on SQL Server, whose default collation ignores case."""
    with database(request.param, tmp_path) as target:
        yield target


def _schema_named(target: Target, name: str) -> None:
    target.run(f"CREATE SCHEMA {name}")


def test_tables_made_from_the_sql_take_each_later_form_keeping_every_value(
    server: Target,
) -> None:
    _schema_named(server, "pricing")
    where = {"sql_schema": "pricing", "sign_in": server.sign_in}
    base = form(
        table(
            "policy",
            column("region"),
            column("code"),
            column("drivers", "int"),
            column("telematics", "bool"),
        )
    )
    server.script(server.sql(base, sql_schema="pricing"))
    with open_book(server.url, base, environment=TEST, haute_version="1", **where) as book:
        book.create(
            operation="operation-0001",
            actor="ana",
            values={"policy": [{"region": "north", "code": "42", "drivers": "2"}]},
            at=book.now(),
            reference="A-1",
        )

    # region renamed area, which is one column added beside region kept (READ-23), a Text
    # column made an Integer and an Integer a Decimal in place, a column added and one
    # removed, which the SQL keeps.
    changed = form(
        table(
            "policy",
            column("area"),
            column("code", "int"),
            column("drivers", "float"),
            column("seats", "int"),
        )
    )
    written = server.sql(changed, base, sql_schema="pricing")
    assert "-- ALTER TABLE pricing.policy DROP COLUMN region;" in written
    assert "-- ALTER TABLE pricing.policy DROP COLUMN telematics;" in written
    server.script(written)

    # Every value kept, read with plain SQL under the names the tables hold.
    assert server.read(
        "SELECT quote_reference, region, area, code, drivers, seats, telematics FROM pricing.policy"
    ) == [("A-1", "north", None, 42, 2.0, None, 0)]
    types = dict(
        server.read(
            "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = "
            "'pricing' AND table_name = 'policy' AND column_name IN ('code', 'drivers')"
        )
    )
    assert types == (
        {"code": "bigint", "drivers": "double precision"}
        if server.backend == "postgresql"
        else {"code": "bigint", "drivers": "float"}
    )
    # The started app opens the tables as they are, in their schema, the removed column's
    # value carried with the quote.
    with open_book(server.url, changed, environment=TEST, haute_version="1", **where) as book:
        row = book.read("A-1", 1).values["policy"][0]
        assert row["code"] == "42"
        assert json.loads(row[KEPT_KEY])["region"] == "north"


@pytest.fixture(params=backends())
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Target]:
    """A database of the test's own on SQLite and on each server the run has."""
    with database(request.param, tmp_path) as target:
        yield target


def _index(name: str) -> dict[str, Any]:
    return {"name": name, "type": "int", "index": "numbered"}


@pytest.mark.parametrize(
    ("before", "after", "values"),
    [
        pytest.param(
            {"name": "vehicles", "rows": "many", "inputs": [_index("row_number"), column("reg")]},
            {"name": "vehicles", "rows": "many", "inputs": [_index("vehicle_no"), column("reg")]},
            ("reg", "'AB12'", "'CD34'"),
            id="an input table's index",
        ),
        pytest.param(
            {
                "name": "vehicles",
                "rows": "many",
                "outputs": [_index("row_number"), column("premium", "float")],
            },
            {
                "name": "vehicles",
                "rows": "many",
                "outputs": [_index("vehicle_no"), column("premium", "float")],
            },
            ("premium", "10.5", "20.5"),
            id="a table of outputs alone's index",
        ),
    ],
)
def test_a_renamed_index_renames_its_column_keeping_its_values_and_the_tables_key(
    store: Target, before: dict[str, Any], after: dict[str, Any], values: tuple[str, str, str]
) -> None:
    base, renamed = form(before), form(after)
    store.script(store.sql(base))
    other, first, second = values
    _a_quote_holding(
        store,
        base,
        f"(quote_reference, quote_option, row_number, {other}) "
        f"VALUES ('A-1', 1, 1, {first}), ('A-1', 1, 2, {second})",
    )

    # Paired by what it is: renamed, never a column added beside the one keying the table.
    assert [step.kind for step in offline_plan(base, renamed).steps] == ["rename column"]
    store.script(store.sql(renamed, base))

    # Its values kept under the new name, which keys the table: the app opens it as it is.
    assert store.read("SELECT vehicle_no FROM vehicles ORDER BY vehicle_no") == [(1,), (2,)]
    open_book(
        store.url, renamed, environment=TEST, haute_version="1", sign_in=store.sign_in
    ).close()


def _a_quote_holding(store: Target, base: FormSpec, vehicles: str) -> None:
    """Quote A-1 made through the app's own book, so its quote_details row is the app's on
    every engine, then *vehicles*, its rows, written with plain SQL."""
    with open_book(
        store.url, base, environment=TEST, haute_version="1", sign_in=store.sign_in
    ) as book:
        book.create(
            operation="operation-0001", actor="ana", values={}, at=book.now(), reference="A-1"
        )
    store.run(f"INSERT INTO vehicles {vehicles}")


def _quote_with_two_vehicles(store: Target, base: FormSpec, index: str, other: str) -> None:
    _a_quote_holding(
        store,
        base,
        f"(quote_reference, quote_option, {index}, {other}) "
        "VALUES ('A-1', 1, 1, 7), ('A-1', 1, 2, 8)",
    )


def test_an_index_renamed_its_old_name_given_a_new_column_is_a_rename_and_an_addition(
    store: Target,
) -> None:
    base = form(
        {
            "name": "vehicles",
            "rows": "many",
            "inputs": [_index("row_number"), column("seats", "int")],
        }
    )
    reused = form(
        {
            "name": "vehicles",
            "rows": "many",
            "inputs": [_index("vehicle_no"), column("seats", "int"), column("row_number")],
        }
    )
    store.script(store.sql(base))
    _quote_with_two_vehicles(store, base, "row_number", "seats")

    # The index paired first: its old name is free for the new column, added after the rename.
    plan = offline_plan(base, reused)
    assert (plan.refusals, [step.kind for step in plan.steps]) == (
        (),
        ["rename column", "add column"],
    )
    store.script(store.sql(reused, base))

    assert store.read("SELECT vehicle_no, seats, row_number FROM vehicles ORDER BY vehicle_no") == [
        (1, 7, None),
        (2, 8, None),
    ]
    open_book(store.url, reused, environment=TEST, haute_version="1", sign_in=store.sign_in).close()


def test_an_index_renamed_onto_another_columns_name_is_refused_changing_nothing(
    store: Target,
) -> None:
    base = form(
        {
            "name": "vehicles",
            "rows": "many",
            "inputs": [_index("row_number"), column("amount", "float")],
        }
    )
    # The two names swapped, a Decimal's among them, and a column added beside: whose values
    # each name should hold is not the SQL's to guess, and nothing of the table changes, so no
    # column is retyped either.
    swapped = form(
        {
            "name": "vehicles",
            "rows": "many",
            "inputs": [_index("amount"), column("row_number", "float"), column("seats", "int")],
        }
    )
    store.script(store.sql(base))
    _a_quote_holding(
        store,
        base,
        "(quote_reference, quote_option, row_number, amount) "
        "VALUES ('A-1', 1, 1, 7.25), ('A-1', 1, 2, 8.5)",
    )

    plan = offline_plan(base, swapped)
    assert plan.steps == ()
    assert plan.refusals == (
        "the index of vehicles, row_number, renamed amount, takes the name of its column "
        "amount: rename that column to a name of its own first, or drop it; nothing else of "
        "the table changes until then",
    )
    store.script(store.sql(swapped, base))
    assert store.read("SELECT row_number, amount FROM vehicles ORDER BY row_number") == [
        (1, 7.25),
        (2, 8.5),
    ]


def _columns_in_order(server: Target, owner: str, table_name: str) -> str:
    """A catalogue query of *table_name*'s columns in their order."""
    if server.backend == "postgresql":
        return (
            "SELECT column_name FROM information_schema.columns WHERE table_schema = "
            f"'{owner}' AND table_name = '{table_name}' ORDER BY ordinal_position"
        )
    return (
        "SELECT c.name FROM sys.columns c JOIN sys.tables t ON c.object_id = t.object_id "
        f"JOIN sys.schemas s ON t.schema_id = s.schema_id WHERE s.name = '{owner}' "
        f"AND t.name = '{table_name}' ORDER BY c.column_id"
    )


@contextmanager
def _script_run(server: Target, script: str) -> Iterator[tuple[Any, BaseException | None]]:
    """*script* run as a DBA runs it, on a connection of its own in autocommit, each
    statement's result read so a later one's error is raised; the connection, and the error
    if one was raised, given before the connection is closed, so what the script left open
    is seen as it left it."""
    engine = make_engine(server.url, sign_in=server.sign_in)
    raw = engine.raw_connection()
    try:
        raw.driver_connection.autocommit = True  # type: ignore[union-attr]
        cursor = raw.cursor()
        raised: BaseException | None = None
        try:
            cursor.execute(script)
            if server.backend == "sqlserver":
                # The driver raises a statement's error once its result is reached.
                while cursor.nextset():
                    pass
        except Exception as exc:  # the driver's own error is the evidence
            raised = exc
        yield raw, raised
    finally:
        raw.close()
        engine.dispose()


def _left_open(server: Target, raw: Any) -> bool:
    """Whether the script left on *raw* a transaction that a COMMIT could still commit,
    whatever of it ran: rolled back by nothing yet, only the connection's closing would undo
    it. A PostgreSQL transaction that failed can only roll back, so it is not one."""
    if server.backend == "postgresql":
        import psycopg

        status = raw.driver_connection.info.transaction_status
        return bool(status == psycopg.pq.TransactionStatus.INTRANS)
    cursor = raw.cursor()
    cursor.execute("SELECT @@TRANCOUNT")
    (open_transactions,) = cursor.fetchone()
    cursor.close()
    return bool(open_transactions)


def test_a_script_runs_on_the_server_whole_or_not_at_all(server: Target) -> None:
    _schema_named(server, "pricing")
    where = {"sql_schema": "pricing", "sign_in": server.sign_in}
    base = form(table("policy", column("region"), column("code")))
    server.script(server.sql(base, sql_schema="pricing"))
    with open_book(server.url, base, environment=TEST, haute_version="1", **where) as book:
        book.create(
            operation="operation-0001",
            actor="ana",
            values={"policy": [{"region": "north", "code": "x1"}]},
            at=book.now(),
            reference="A-1",
        )
    # code made an Integer, then area added.
    changed = form(table("policy", column("code", "int"), column("area")))
    script = server.sql(changed, base, sql_schema="pricing")
    names = _columns_in_order(server, "pricing", "policy")

    # A value that does not convert stops the retype: nothing is left changed and nothing left
    # open.
    with _script_run(server, script) as (raw, raised):
        assert raised is not None
        assert not _left_open(server, raw)
    assert [name for (name,) in server.read(names)] == [
        "quote_reference",
        "quote_option",
        "region",
        "code",
    ]

    # A column the SQL side added since takes the added column's name: the script fails part
    # way, after the retype, and leaves nothing changed and nothing open.
    server.run("UPDATE pricing.policy SET code = '7'", "ALTER TABLE pricing.policy ADD area BIGINT")
    with _script_run(server, script) as (raw, raised):
        assert raised is not None
        assert not _left_open(server, raw)
        assert [name for (name,) in server.read(names)] == [
            "quote_reference",
            "quote_option",
            "region",
            "code",
            "area",
        ]
    server.run("ALTER TABLE pricing.policy DROP COLUMN area")

    # Run whole, the tables fit the form: the app opens them, the value converted.
    with _script_run(server, script) as (raw, raised):
        assert raised is None and not _left_open(server, raw)
    with open_book(server.url, changed, environment=TEST, haute_version="1", **where) as book:
        assert book.read("A-1", 1).values["policy"][0]["code"] == "7"


def test_a_sign_in_the_server_refuses_closes_the_quotes_naming_no_server_or_user(
    server: Target,
) -> None:
    wrong = SignIn("password", username="haute_nobody", secret="Wrong-p4ss-only!")
    host = str(make_url(server.url).host)
    server.script(server.sql(form(POLICY)))

    def opened() -> Any:
        return open_book(
            server.url,
            form(POLICY),
            environment=TEST,
            haute_version="1",
            sign_in=wrong,
        )

    with pytest.raises(QuoteStoreUnreachableError) as starting:
        opened()
    said = str(starting.value)
    assert "could not be reached, or it refused the sign-in" in said
    assert host not in said and "haute_nobody" not in said
    # A started app keeps its quotes closed as unreachable, saying the same.
    state = StoreGate(opened).state()
    assert (state.open, state.error_code) == (False, "quote_store_unreachable")
    assert host not in str(state.message) and "haute_nobody" not in str(state.message)


def test_a_statement_past_its_deadline_is_cancelled_as_the_store_not_answering(
    server: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    server.script(server.sql(form(POLICY)))
    adding = (
        "ALTER TABLE policy ADD held INT NULL"
        if server.backend == "sqlserver"
        else "ALTER TABLE policy ADD COLUMN held INT NULL"
    )
    with (
        open_book(
            server.url, form(POLICY), environment=TEST, haute_version="1", sign_in=server.sign_in
        ) as book,
        make_engine(server.url, sign_in=server.sign_in).connect() as other,
    ):
        make(book, "A-1", values={"policy": [{"region": "north"}]})
        # Given to a connection as it is made: the read has one of its own, as on a busy machine
        # opening the store takes longer.
        monkeypatch.setattr(providers_module, "STATEMENT_TIMEOUT_SECONDS", 1)
        book._engine.dispose()
        # Another session holds the table's schema lock, as a migration left open does.
        holding = other.begin()
        other.execute(text(adding))
        started = time.monotonic()
        with pytest.raises(DBAPIError) as waited:
            book.read("A-1", 1)
        elapsed = time.monotonic() - started
        holding.rollback()

    assert elapsed < 5
    assert unreached(waited.value)
    answer = classify_failure(waited.value)
    assert answer is not None and answer.code == "quote_store_unreachable"


def _session(connection: Any) -> int:
    """The number the server knows *connection* by."""
    of_server = connection.dialect.name == "mssql"
    number = "SELECT @@SPID" if of_server else "SELECT pg_backend_pid()"
    return int(connection.execute(text(number)).scalar_one())


def _end(engine: Any, session: int) -> None:
    """*session* ended by the server, asked from another of *engine*'s connections."""
    of_server = engine.dialect.name == "mssql"
    stop = f"KILL {session}" if of_server else f"SELECT pg_terminate_backend({session})"
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as other:
        other.execute(text(stop))


@pytest.mark.parametrize(
    ("ended", "said"),
    [
        ("as a statement runs", "so nothing was saved. Send it again."),
        ("between two statements", "so nothing was saved. Send it again."),
        ("before the commit", "so this may have been saved. Check before you send it again."),
    ],
)
def test_a_session_the_server_ends_is_a_connection_lost(
    server: Target, ended: str, said: str
) -> None:
    """As a database that restarts, or fails over to another, ends each it holds."""
    server.script(server.sql(form(POLICY)))
    of_server = server.backend == "sqlserver"
    slow = text("WAITFOR DELAY '00:00:20'" if of_server else "SELECT pg_sleep(20)")
    engine = make_engine(server.url, sign_in=server.sign_in)

    def work(connection: Any) -> None:
        connection.execute(text("DELETE FROM policy"))
        if ended == "before the commit":
            _end(engine, session)
            connection.commit()
        elif ended == "between two statements":
            _end(engine, session)
            connection.execute(text("DELETE FROM policy"))
        else:
            stopping = threading.Timer(0.5, _end, [engine, session])
            stopping.start()
            try:
                connection.execute(slow)
            finally:
                stopping.join()

    try:
        with engine.connect() as connection:
            session = _session(connection)
            with pytest.raises(DBAPIError) as lost:
                work(connection)
    finally:
        engine.dispose()

    answer = classify_failure(lost.value)
    assert answer is not None and answer.code == "quote_store_connection_lost"
    assert answer.message.endswith(said)


def test_a_connection_the_server_ended_while_it_was_idle_is_replaced_unseen(
    server: Target,
) -> None:
    engine = make_engine(server.url, sign_in=server.sign_in)
    try:
        with engine.connect() as first, engine.connect():
            idle = _session(first)
        # Handed out in the order they came back, the second ends the first.
        _end(engine, idle)
        with engine.connect() as first, engine.connect() as second:
            for connection in (first, second):
                assert connection.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        engine.dispose()


def test_a_request_waiting_on_every_connection_taken_is_the_store_not_answering(
    server: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(providers_module, "POOL_TIMEOUT_SECONDS", 1)
    engine = make_engine(server.url, sign_in=server.sign_in)
    taken = [engine.connect() for _ in range(engine.pool.size() + engine.pool._max_overflow)]  # type: ignore[attr-defined]
    try:
        started = time.monotonic()
        with pytest.raises(PoolTimeoutError) as waited:
            engine.connect()
        assert time.monotonic() - started < 5
        assert unreached(waited.value)
    finally:
        for each in taken:
            each.close()
        engine.dispose()


@contextmanager
def signed_in_with(server: Target, privileges: Iterable[tuple[str, str]]) -> Iterator[SignIn]:
    """The sign-in of a login of the test's own, which outlives the test's database on SQL
    Server, holding *privileges*, each a table and what it may do to it, and no other."""
    reader = f"haute_reader_{uuid.uuid4().hex[:8]}"
    secret = "Reader-p4ss-only!"
    if server.backend == "sqlserver":
        server.run(f"CREATE LOGIN {reader} WITH PASSWORD = '{secret}', CHECK_POLICY = OFF")
        server.run(f"CREATE USER {reader} FOR LOGIN {reader}")
    else:
        server.run(f"CREATE ROLE {reader} LOGIN PASSWORD '{secret}'")
    try:
        server.run(*(f"GRANT {kind} ON {named} TO {reader}" for named, kind in privileges))
        yield SignIn("password", username=reader, secret=secret)
    finally:
        if server.backend == "sqlserver":
            server.run(f"DROP USER {reader}")
            # The driver may pool the refused app's connection: end it first,
            # outside a transaction, which KILL takes no part in.
            engine = make_engine(server.url, sign_in=server.sign_in)
            try:
                with engine.execution_options(isolation_level="AUTOCOMMIT").connect() as admin:
                    admin.exec_driver_sql(
                        "DECLARE @end nvarchar(max) = N''; "
                        "SELECT @end += N'KILL ' + CAST(session_id AS nvarchar(10)) + N'; ' "
                        f"FROM sys.dm_exec_sessions WHERE login_name = N'{reader}'; "
                        "EXEC sp_executesql @end;"
                    )
                    admin.exec_driver_sql(f"DROP LOGIN {reader}")
            finally:
                engine.dispose()
        else:
            server.run(f"DROP OWNED BY {reader}", f"DROP ROLE {reader}")


#: What shows a sign-in every table of the store's schema on SQL Server, which hides those it may
#: do nothing to; PostgreSQL shows them all.
SHOWN = ("SCHEMA::dbo", "VIEW DEFINITION")


def _asked(server: Target, form: FormSpec) -> list[tuple[str, str]]:
    """Just what the app asks of *server* to be granted for *form*'s store."""
    shown = [SHOWN] if server.backend == "sqlserver" else []
    return [*_privileges(store_schema(form)), *shown]


def test_a_sign_in_lacking_a_privilege_closes_the_quotes_naming_it(server: Target) -> None:
    server.script(server.sql(form(POLICY)))
    tables = {named for named, _ in _privileges(store_schema(form(POLICY)))}

    with signed_in_with(server, [(named, "SELECT") for named in tables]) as sign_in:

        def opened() -> Any:
            return open_book(
                server.url, form(POLICY), environment=TEST, haute_version="1", sign_in=sign_in
            )

        # The book opens, naming the privileges it lacks: the list, which SELECT reads,
        # fits; a quote, which writes, is refused.
        with opened() as book:
            assert book.mismatch("list") is None
            refused = book.mismatch("quote")
            assert refused is not None and "INSERT on policy" in refused.differences
            assert not any(each.startswith("SELECT on") for each in refused.differences)
        gate = StoreGate(opened)
        try:
            state = gate.state()
            assert (state.open, state.error_code) == (False, "quote_store_mismatch")
            assert "INSERT on policy" in state.differences
            unseen = "VIEW DEFINITION on the schema dbo" in state.differences
            assert unseen is (server.backend == "sqlserver")
        finally:
            gate.close()


def test_a_sign_in_holding_just_what_is_asked_makes_every_write_of_a_quote(server: Target) -> None:
    """What the app is asked to be given is what it uses: a write that came to need more would be
    refused by the database once an underwriter made it, the app having said it was ready."""
    server.make(FORM)

    with (
        signed_in_with(server, _asked(server, FORM)) as sign_in,
        open_book(
            server.url,
            FORM,
            environment=TEST,
            haute_version=HAUTE,
            clock=Clock(),
            sign_in=sign_in,
        ) as book,
    ):
        assert book.mismatch("quote") is None
        quote = final(book)
        quote = book.reopen("A-1", 1, version=quote.version, actor=ANA, reason="Lower limit")
        quote = book.assign("A-1", 1, version=quote.version, actor=ANA, assignee="jo@example.com")
        quote = book.archive("A-1", 1, version=quote.version, actor=ANA)
        quote = book.restore("A-1", 1, version=quote.version, actor=ANA)
        quote = save(book, quote, values=VALUES, document=DOCUMENT)
        quote = book.finalise("A-1", 1, version=quote.version, actor=ANA, release=RELEASE)
        quote = bind(book, undo(book, bind(book, quote)))

        # A cell changed, a row moved to another's key, one taken off and one added.
        changed = sheets(book, quote)
        changed["policy"][0]["address"] = "2 Low Rd"
        first, second, _ = changed["clauses"]
        changed["clauses"] = [
            {**first, "clause": "B"},
            {**second, "clause": "A"},
            {"clause": "D", "wording": "New"},
        ]
        quote = amend(book, quote, changed).quote
        # What moves the premium also prices the quote again, and keeps what it held before.
        dearer = _dearer(book, quote)
        why = _answer(amend(book, quote, **dearer), "change", "Worth more")
        quote = amend(book, quote, **dearer, answer=why).quote

        moved = {"effective_date": MIDYEAR, "rates_basis": "Inception", "insured": "Acme"}
        typed = {**VALUES, **entry_rows(moved)}
        mta = save(book, change(book, quote), values=typed, document=DOCUMENT)
        book.set_note("A-1", 2, actor=ANA, note="Call the broker")
        book.record_export("A-1", 2, version=mta.version, actor=ANA, release=RELEASE)
        action(book, undo(book, action(book, mta)))

        make(book, "B-1", values=VALUES)
        source = Source("B-1", 1, "alternative")
        beside = make(book, None, source=source, values=VALUES)
        book.record_outcome(
            "B-1", 2, outcome="declined", version=beside.version, actor=ANA, reason="Too large"
        )
        listed = book.policy("B-1").row.version
        put_by = book.archive_reference("B-1", version=listed, actor=ANA)
        book.restore_reference("B-1", versions=put_by, actor=ANA)

        amended = book.read("A-1", 1).values
        assert amended["policy"][0]["address"] == "2 Low Rd"
        assert [row["clause"] for row in amended["clauses"]] == ["A", "B", "D"]
        assert [row["value"] for row in amended["items"]] == ["10", "30"]
        assert book.get("A-1", 2).stage == "actioned"


@pytest.mark.parametrize("does", ["undo", "amend"])
def test_what_the_history_could_not_keep_whole_is_refused_until_it_can_be_read(
    server: Target, does: str
) -> None:
    """The app asks for nothing on a table its form no longer has as it opens, so an owner who
    grants what it asks may have granted nothing there, where a release that has the table still
    writes over what was sold. SQL Server shows the sign-in no such table, but where it may be
    shown them all, which can have been taken from it since the app opened. Another app is given
    the quote all the same, and told why its rows there are not, where that app's form has it."""
    server.make(FORM)
    schema = FORM.data_schema
    left = [table for table in schema.tables if table.name not in ("interests", "covers")]
    smaller = FORM.model_copy(update={"data_schema": schema.model_copy(update={"tables": left})})
    may = [*_privileges(store_schema(smaller)), ("covers", "SELECT")]
    with open_book(
        server.url, FORM, environment=TEST, haute_version=HAUTE, sign_in=server.sign_in
    ) as whole:
        bound = bind(whole, final(whole))
        held = {name for name, rows in whole.read("A-1", 1).values.items() if rows}
        assert {"interests", "covers"} <= held

    with (
        signed_in_with(server, may) as sign_in,
        open_book(
            server.url, smaller, environment=TEST, haute_version=HAUTE, sign_in=sign_in
        ) as book,
    ):

        def done() -> None:
            if does == "undo":
                undo(book, bound)
                return
            dearer = _dearer(book, bound)
            answer = _answer(amend(book, bound, **dearer), "change", "Worth more")
            amend(book, bound, **dearer, answer=answer)

        def given(*asked: str) -> tuple[set[str], dict[str, str]]:
            held = book.held("A-1", 1, asked)
            return {*asked} & held.rows.keys(), dict(held.tables.unread)

        kept = "SELECT changes FROM haute_activity WHERE action IN ('undone', 'amended')"
        beside = "interests", "covers", "lines_no_one_has"
        assert given() == (set(), {})
        if server.backend == "sqlserver":
            unseen = (
                "the app's sign-in may not see every table of the schema dbo. Ask the database's "
                "owners to grant it VIEW DEFINITION there."
            )
            assert given(*beside) == (
                {"covers"},
                {"interests": unseen, "lines_no_one_has": unseen},
            )
            with pytest.raises(QuoteStoreError, match=re.escape(unseen)):
                done()
            assert book.get("A-1", 1) == bound and server.read(kept) == []
            server.run(f"GRANT VIEW DEFINITION ON {SHOWN[0]} TO {sign_in.username}")
        unreadable = (
            "the app's sign-in may not read interests, which its form does not have. Ask the "
            "database's owners to grant it SELECT there."
        )
        assert given(*beside) == ({"covers"}, {"interests": unreadable})
        with pytest.raises(QuoteStoreError, match=re.escape(unreadable)):
            done()
        assert book.get("A-1", 1) == bound and server.read(kept) == []

        server.run(f"GRANT SELECT ON interests TO {sign_in.username}")
        assert given(*beside) == ({"interests", "covers"}, {})
        done()

    [(text_kept,)] = server.read(kept)
    assert {"interests", "covers"} <= json.loads(text_kept)["held"].keys()


def test_a_table_the_database_does_not_hold_is_named_and_no_privilege_is_asked_of_it(
    server: Target,
) -> None:
    # PostgreSQL refuses a privilege asked of a table it does not hold, and SQL Server
    # answers it as not held: the table is what is missing, and nothing else is said of it.
    server.script(server.sql(form(POLICY)))
    cover = table("cover", column("excess", "float"))

    with open_book(
        server.url,
        form(POLICY, cover),
        environment=TEST,
        haute_version="1",
        sign_in=server.sign_in,
    ) as book:
        assert book.mismatch("list") is None
        assert [misfit.text for misfit in book.unfit("quote")] == [
            f"the table cover {_absent(server)}"
        ]


def _absent(server: Target) -> str:
    """What the store says of a table it does not find: SQL Server shows a sign-in no table it
    holds no permission on, so one it does not see may yet be there."""
    if server.backend == "sqlserver":
        return "is missing, or the app's sign-in has no permission on it"
    return "is missing"


def test_a_table_the_sign_in_holds_nothing_on_is_not_called_missing(server: Target) -> None:
    """The SQL to add a missing table would find it there already."""
    server.script(server.sql(form(POLICY)))
    held = _privileges(store_schema(form(POLICY)))

    with (
        signed_in_with(server, [each for each in held if each[0] != "policy"]) as sign_in,
        open_book(
            server.url, form(POLICY), environment=TEST, haute_version="1", sign_in=sign_in
        ) as book,
    ):
        assert book.mismatch("list") is None
        said = [misfit.text for misfit in book.unfit("quote")]

    if server.backend == "sqlserver":
        assert said == [f"the table policy {_absent(server)}", "VIEW DEFINITION on the schema dbo"]
    else:
        assert said == [f"{right} on policy" for name, right in held if name == "policy"]


@pytest.mark.parametrize(
    "granted",
    [
        ["GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO {}"],
        ["ALTER ROLE db_datareader ADD MEMBER {}", "ALTER ROLE db_datawriter ADD MEMBER {}"],
    ],
    ids=["on the schema, as the docs have it", "by the roles that read and write"],
)
def test_a_sign_in_that_may_read_the_whole_schema_is_shown_every_table(
    sqlserver: Target, granted: list[str]
) -> None:
    server = sqlserver
    server.script(server.sql(form(POLICY)))

    with signed_in_with(server, []) as sign_in:
        server.run(*(grant.format(sign_in.username) for grant in granted))
        with open_book(
            server.url, form(POLICY), environment=TEST, haute_version="1", sign_in=sign_in
        ) as book:
            assert book.misfits == ()


def test_an_exact_text_under_another_collation_closes_the_quotes(sqlserver: Target) -> None:
    server = sqlserver
    server.script(server.sql(form(POLICY)))
    server.run(
        "ALTER TABLE quote_details ALTER COLUMN saved_by NVARCHAR(640) "
        "COLLATE SQL_Latin1_General_CP1_CI_AS NOT NULL"
    )

    with open_book(
        server.url,
        form(POLICY),
        environment=TEST,
        haute_version="1",
        sign_in=server.sign_in,
    ) as book:
        # quote_details is what the list reads, so the list is refused as a quote is.
        listed, quoted = book.mismatch("list"), book.mismatch("quote")
        assert listed is not None and quoted is not None
        for refused in (listed, quoted):
            said = [each for each in refused.differences if "saved_by" in each]
            assert said and "compares under SQL_Latin1" in said[0]


def test_a_release_started_apart_from_its_project_signs_in_as_it_declares(
    server: Target, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = current_project().root
    use_project(tmp_path)
    declared = StoreEnvironment(TEST, server.backend, "password", PASSWORD)
    release_dir = _write_release(tmp_path / "release", environments=(declared,))
    _, release_form, _ = read_release(release_dir)
    # Its tables made from the SQL Haute writes, as the people who own the database make them.
    server.script(server.sql(release_form))
    assert server.sign_in is not None
    for name, value in {
        "HAUTE_ENVIRONMENT": TEST,
        "HAUTE_STORE_URL": server.url,
        "STORE_USER": str(server.sign_in.username),
        "STORE_PASSWORD": str(server.sign_in.secret),
    }.items():
        monkeypatch.setenv(name, value)
    try:
        with TestClient(
            create_app(release_dir, store=partial(hosted_store, release_dir))
        ) as client:
            saved = Page(client).priced()
    finally:
        use_project(original)

    assert server.read("SELECT quote_reference, stage FROM quote_details") == [
        (saved["reference"], "draft")
    ]
