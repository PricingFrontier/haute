"""The schema pane's Compare (specs/workbench): a database's own catalogue read with the quotes
holding values in each table and column, the form compared with it by the form's names, renames
from the analyst's pairing alone, what the database holds beyond the form listed, what no
statement changes noted, and the SQL written from the tables as they are, which, run on that
database, leaves the app's check finding nothing, on every engine the store runs on.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event, text
from sqlalchemy.dialects import mssql
from sqlalchemy.exc import DBAPIError

import haute._quote_store._catalogue as catalogue_module
from haute._quote_store import (
    QuoteStoreEnvironmentError,
    QuoteStoreMismatchError,
    StoreLocation,
    open_book,
    render_sql,
)
from haute._quote_store._catalogue import (
    Catalogue,
    CatalogueReference,
    CatalogueTable,
    counting_statement,
    read_catalogue,
)
from haute._quote_store._compare import (
    Comparison,
    Rename,
    additions_plan,
    answered_by,
    compare,
    read_store_catalogue,
)
from haute._quote_store._migrate import PROVIDER_DIALECTS, _conversion, converted
from haute._quote_store._providers import PROVIDERS
from haute._quote_store._review import review_plan
from haute._quote_store._schema import column_type, is_store_column, store_schema
from haute._quote_store._store import make_engine
from haute._workbench_form import FormSpec, with_own_tables
from tests._store_servers import Target, backends, configured, database

pytestmark = pytest.mark.every_case_on_store_servers

ENVIRONMENT = "dev"
#: The quote's identity in a form that renames nothing.
IDENTITY = ("quote_reference", "quote_option")


def form(*tables: dict[str, Any]) -> FormSpec:
    return with_own_tables(
        FormSpec.model_validate(
            {
                "name": "motor",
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


RELEASED = form(table("policy", column("region"), column("drivers"), column("value", "float")))


@pytest.fixture(params=backends())
def target(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Target]:
    with database(request.param, tmp_path) as made:
        yield made


@pytest.fixture(
    params=[pytest.param(name, marks=pytest.mark.store_servers) for name in configured()]
)
def server(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Target]:
    """A database of the test's own on each server the run has."""
    with database(request.param, tmp_path) as made:
        yield made


def made_from_sql(target: Target, release: FormSpec) -> None:
    """The store's tables made from the SQL Haute writes from none, as their owners make them."""
    target.script(target.sql(release))


def quote(target: Target, release: FormSpec, reference: str, **policy: str) -> None:
    with open_book(
        target.url, release, environment=ENVIRONMENT, haute_version="1", sign_in=target.sign_in
    ) as book:
        book.create(
            operation=f"operation-{reference}",
            actor="ana",
            values={"policy": [dict(policy)]},
            at=book.now(),
            reference=reference,
        )


def catalogue(target: Target) -> Catalogue:
    engine = make_engine(target.url, sign_in=target.sign_in)
    try:
        with engine.connect() as connection:
            return read_catalogue(connection, count=True)
    finally:
        engine.dispose()


def compared(target: Target, release: FormSpec, **given: Any) -> Comparison:
    return compare(release, catalogue(target), provider=PROVIDERS[target.backend], **given)


def sql(target: Target, release: FormSpec, comparison: Comparison) -> str:
    return render_sql(comparison.plan, release, PROVIDER_DIALECTS[target.backend])


def exported(target: Target, release: FormSpec, **given: Any) -> str:
    """The Workbench's Export SQL for *release* on *target*'s tables, as the schema pane's
    route writes it: the additions and the type changes alone."""
    read = catalogue(target)
    comparison = compare(release, read, provider=PROVIDERS[target.backend], **given)
    return render_sql(
        additions_plan(release, read, comparison),
        release,
        PROVIDER_DIALECTS[target.backend],
        additions_only=True,
    )


def kinds(comparison: Comparison) -> set[tuple[str | None, str | None, str]]:
    return {(each.table, each.column, each.kind) for each in comparison.differences}


def opens(target: Target, release: FormSpec) -> None:
    """The app's check finds nothing: the book opens, a quote's use refused naming what does
    not fit otherwise (:class:`QuoteStoreMismatchError`)."""
    with open_book(
        target.url, release, environment=ENVIRONMENT, haute_version="1", sign_in=target.sign_in
    ) as book:
        refused = book.mismatch("quote")
    if refused is not None:
        raise refused


def test_a_database_made_from_the_form_s_sql_matches_it(target: Target) -> None:
    made_from_sql(target, RELEASED)

    comparison = compared(target, RELEASED)

    assert comparison.matches
    assert comparison.extras == ()
    assert "nothing to change" in sql(target, RELEASED, comparison)


def test_review_distinguishes_generated_type_changes_from_manual_key_migrations(
    target: Target,
) -> None:
    from haute._quote_store._review import review_plan

    made_from_sql(target, RELEASED)
    retyped = form(table("policy", column("region"), column("drivers"), column("value", "int")))
    comparison = compared(target, retyped)
    review = review_plan(comparison.plan, retyped, PROVIDERS[target.backend])
    change = next(each for each in review if each.kind == "retype column")
    assert change.table == "policy" and change.column == "value"
    assert "Integer" in change.description
    if target.backend == "sqlite":
        assert change.disposition == "manual"
        assert "rebuild the column and copy its values manually" in change.description
        assert "ALTER TABLE" not in sql(target, retyped, comparison)
    else:
        assert change.disposition == "sql"
        assert "or that the new type would change, stops the script" in change.description
        assert "ALTER TABLE" in sql(target, retyped, comparison)

    many = form(
        table(
            "policy",
            column("region"),
            column("drivers"),
            column("value", "float"),
            {**column("row_number", "int"), "index": "numbered"},
            rows="many",
        )
    )
    reshaped = compared(target, many)
    changes = review_plan(reshaped.plan, many, PROVIDERS[target.backend])
    assert len(changes) == 1
    assert changes[0].kind == "reshape table" and changes[0].disposition == "manual"
    assert "migrate its rows" in changes[0].description
    assert "ALTER TABLE" not in sql(target, many, reshaped)


def test_review_includes_every_table_for_an_empty_database() -> None:
    from haute._quote_store._review import review_plan

    comparison = compare(RELEASED, Catalogue(tables=()), provider=PROVIDERS["sqlite"])
    changes = review_plan(comparison.plan, RELEASED, PROVIDERS["sqlite"])
    assert {each.table for each in changes} == {
        "quote_details",
        "transaction_details",
        "policy",
        "haute_activity",
    }
    assert all(each.kind == "create table" and each.disposition == "sql" for each in changes)


def _read_counting(target: Target) -> tuple[Catalogue, int]:
    """*target*'s catalogue, its quotes counted, and the statements reading it sent."""
    engine = make_engine(target.url, sign_in=target.sign_in)
    sent: list[str] = []
    try:
        with engine.connect() as connection:
            event.listen(
                connection, "before_cursor_execute", lambda *executing: sent.append(executing[2])
            )
            return read_catalogue(connection, count=True), len(sent)
    finally:
        engine.dispose()


def _statements_reading(target: Target) -> int:
    return _read_counting(target)[1]


def test_a_servers_tables_are_read_in_as_many_statements_however_many_it_holds(
    server: Target,
) -> None:
    # Each statement is a round trip to the server, and the Compare waits on every one: read
    # table by table, a store of fifteen tables took seconds on a database across a network.
    made_from_sql(server, RELEASED)
    few = _statements_reading(server)

    # Each holds the quote's identity, so its quotes are counted too.
    server.run(
        *(
            f"CREATE TABLE extra_{index} (quote_reference VARCHAR(80), quote_option BIGINT, v INT)"
            for index in range(5)
        )
    )

    assert _statements_reading(server) == few


def test_quotes_counted_a_few_tables_to_a_statement_are_those_counted_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A statement reads at most COUNTED_AT_ONCE values, under the engines' limit on a select's
    # columns: a form wider than that is counted in as many statements as it needs.
    target = Target("sqlite", f"sqlite:///{(tmp_path / 'store.sqlite').as_posix()}")
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "A-1", region="north", drivers="2")
    quote(target, RELEASED, "A-2", region="south")
    at_once, statements = _read_counting(target)

    monkeypatch.setattr(catalogue_module, "COUNTED_AT_ONCE", 2)
    batched, more = _read_counting(target)

    assert batched == at_once
    assert more > statements
    policy = at_once.table("policy")
    assert policy is not None and policy.quotes == 2


def test_a_store_of_more_tables_than_a_join_takes_is_counted(tmp_path: Path) -> None:
    # Each table counted is one of its statement's join, and SQLite joins at most 64 tables.
    target = Target("sqlite", f"sqlite:///{(tmp_path / 'store.sqlite').as_posix()}")
    # The database says what it names the quote's reference by its quote_details' key, and a
    # table with no foreign key on the identity holds it under that name.
    target.script(
        "CREATE TABLE quote_details (quote_reference TEXT, quote_option INTEGER, "
        "PRIMARY KEY (quote_reference, quote_option));"
        + "".join(
            f"CREATE TABLE t{index} (quote_reference TEXT, quote_option INTEGER, v INTEGER);"
            for index in range(70)
        )
        + "INSERT INTO t69 VALUES ('A-1', 1, NULL), ('A-1', 2, 5), ('A-2', 1, 7);"
    )

    counted = {table.name: table for table in catalogue(target).tables}

    assert len(counted) == 71
    assert counted["t0"].quotes == 0
    last = counted["t69"]
    assert last.quotes == 3
    assert {column.name: column.quotes for column in last.columns}["v"] == 2


def test_tables_are_batched_within_each_limit_a_statement_takes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(catalogue_module, "COUNTED_AT_ONCE", 10)
    monkeypatch.setattr(catalogue_module, "TABLES_AT_ONCE", 3)
    widths = [2, 2, 2, 2, 6, 4, 15, 1, 1, 1, 1, 1]
    tables = [
        (f"t{index}", [*IDENTITY, *(f"c{at}" for at in range(width))], IDENTITY[0])
        for index, width in enumerate(widths)
    ]

    batches = catalogue_module._batches(tables)

    assert [table for batch in batches for table in batch] == tables
    for batch in batches:
        assert len(batch) <= 3
        values = sum(1 + len(columns) - len(IDENTITY) for _, columns, _ in batch)
        # A table wider than a statement's values is counted alone.
        assert values <= 10 or len(batch) == 1


def test_a_wide_forms_quotes_are_counted_binding_no_value() -> None:
    # SQL Server binds at most 2,100 values to a statement, and one statement counts many
    # tables' columns: the numbers it counts with are written into its SQL.
    tables = [
        (f"t{index}", [*IDENTITY, *(f"c{at}" for at in range(30))], IDENTITY[0])
        for index in range(40)
    ]

    compiled = counting_statement(tables, "pricing").compile(dialect=mssql.dialect())

    assert compiled.params == {}


def test_the_quotes_holding_values_are_counted_by_table_and_column(target: Target) -> None:
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "A-1", region="north", drivers="2")
    quote(target, RELEASED, "A-2", region="south")

    policy = catalogue(target).table("policy")

    assert policy is not None
    assert policy.quotes == 2
    counted = {each.name: each.quotes for each in policy.columns}
    assert (counted["region"], counted["drivers"], counted["value"]) == (2, 1, 0)
    assert counted["quote_reference"] == 2


def test_the_sql_from_the_tables_as_they_are_brings_them_to_the_form_keeping_values(
    target: Target,
) -> None:
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "A-1", region="north", drivers="2", value="1.5")
    # The form renames region area, makes drivers an Integer, adds seats and drops value; the
    # database also holds a table the form never had. Unpaired, the renamed column is one the
    # database lacks beside one it keeps with its values (READ-23).
    changed = form(
        table("policy", column("area"), column("drivers", "int"), column("seats", "int"))
    )
    target.run(
        "CREATE TABLE old_policy (quote_reference VARCHAR(40), quote_option INTEGER, x INTEGER)"
    )

    comparison = compared(target, changed)

    assert {
        ("policy", "area", "missing"),
        ("policy", "drivers", "type"),
        ("policy", "seats", "missing"),
    } <= kinds(comparison)
    assert not any(each.kind == "renamed" for each in comparison.differences)
    typed = next(each for each in comparison.differences if each.kind == "type")
    assert "1 quote holds values in it" in typed.message
    extras = {(each.table, each.column, each.quotes) for each in comparison.extras}
    assert ("policy", "region", 1) in extras
    assert ("policy", "value", 1) in extras
    assert ("old_policy", None, 0) in extras
    written = sql(target, changed, comparison)
    assert "The form does not have policy.region (1 quote holds values in it)" in written
    assert "The form does not have policy.value (1 quote holds values in it)" in written
    if target.backend == "sqlite":
        # SQLite changes no column's type: its note says how, and the check still finds it.
        return
    target.script(written)
    opens(target, changed)
    assert target.read("SELECT region, area, drivers FROM policy") == [("north", None, 2)]


#: A Decimal column made single precision by hand, on each engine.
_MADE_SINGLE = {
    "sqlite": (
        "ALTER TABLE policy DROP COLUMN value",
        "ALTER TABLE policy ADD COLUMN value REAL",
    ),
    "postgresql": ("ALTER TABLE policy ALTER COLUMN value TYPE REAL",),
    "sqlserver": ("ALTER TABLE policy ALTER COLUMN value REAL NULL",),
}


def test_a_single_precision_decimal_is_named_and_the_sql_widens_it(target: Target) -> None:
    made_from_sql(target, RELEASED)
    target.run(*_MADE_SINGLE[target.backend])

    comparison = compared(target, RELEASED)

    if target.backend == "sqlite":
        # SQLite keeps every REAL as a double: nothing is lost, and nothing differs.
        assert comparison.matches
    else:
        assert ("policy", "value", "type") in kinds(comparison)
        with pytest.raises(QuoteStoreMismatchError, match="policy.value is REAL, which keeps"):
            opens(target, RELEASED)
        target.script(sql(target, RELEASED, comparison))
    opens(target, RELEASED)
    quote(target, RELEASED, "A-1", value="16777217")
    assert target.read("SELECT value FROM policy") == [(16777217.0,)]


#: A Decimal column its owners made an Integer that takes no null, on each server.
_MADE_WHOLE_REQUIRED = {
    "postgresql": (
        "ALTER TABLE policy ALTER COLUMN value TYPE BIGINT",
        "ALTER TABLE policy ALTER COLUMN value SET NOT NULL",
    ),
    "sqlserver": ("ALTER TABLE policy ALTER COLUMN value BIGINT NOT NULL",),
}


def test_a_retyped_column_that_takes_no_null_keeps_taking_none(server: Target) -> None:
    """WB-64: the SQL changes the column's type and nothing else, as its note says."""
    made_from_sql(server, RELEASED)
    server.run(*_MADE_WHOLE_REQUIRED[server.backend])
    comparison = compared(server, RELEASED)
    written = sql(server, RELEASED, comparison)
    assert "Not changed here: policy.value takes no null" in written

    server.script(written)

    held = catalogue(server).table("policy")
    assert held is not None
    value = held.column("value")
    assert value is not None and value.kind == "float" and value.nullable is False


def test_the_export_converts_a_column_of_another_type_keeping_its_values(target: Target) -> None:
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "A-1", drivers="2")
    retyped = form(
        table("policy", column("region"), column("drivers", "int"), column("value", "float"))
    )

    written = exported(target, retyped)

    if target.backend == "sqlite":
        # SQLite cannot change a column's type in place: a note says how, and nothing tries.
        assert "which SQLite cannot do\n-- in place" in written
        assert "ALTER COLUMN" not in written
        return
    assert "ALTER COLUMN drivers" in written
    target.script(written)
    opens(target, retyped)
    assert target.read("SELECT drivers FROM policy") == [(2,)]


def test_the_export_converts_a_number_column_to_text_the_app_opens(server: Target) -> None:
    """To Text, the column takes the text type and comparison Haute keeps (SQL Server's
    collation among them), so the app's check finds nothing after it."""
    made_from_sql(server, RELEASED)
    quote(server, RELEASED, "A-1", value="12.5")
    retyped = form(table("policy", column("region"), column("drivers"), column("value")))

    written = exported(server, retyped)

    assert "ALTER COLUMN value" in written
    server.script(written)
    opens(server, retyped)
    assert server.read("SELECT value FROM policy") == [("12.5",)]


def test_a_value_the_export_cannot_convert_stops_it_changing_nothing(server: Target) -> None:
    made_from_sql(server, RELEASED)
    quote(server, RELEASED, "A-1", drivers="n/a")
    retyped = form(
        table("cover", column("excess", "float")),
        table(
            "policy",
            column("region"),
            column("seats", "int"),
            column("drivers", "int"),
            column("value", "float"),
        ),
    )
    written = exported(server, retyped)
    # A table and a column are made before the conversion that fails, and undone with it.
    converted = written.index("ALTER COLUMN drivers")
    assert written.index("CREATE TABLE cover") < converted
    assert written.index("ALTER TABLE policy ADD") < converted

    with pytest.raises(Exception, match=r"(?i)invalid input syntax|error converting"):
        server.script(written)

    held = catalogue(server)
    assert held.table("cover") is None
    policy = held.table("policy")
    assert policy is not None
    assert policy.column("seats") is None
    drivers = policy.column("drivers")
    assert drivers is not None and drivers.kind == "string"
    assert server.read("SELECT drivers FROM policy") == [("n/a",)]


#: A value that stops the script, nothing changed.
STOPS = "stops"
#: What a change of a field's type makes of each value its column holds, a day as its ISO text
#: and True/false as 1 or 0. The engines agree but where a mapping says what each does.
RETYPED: dict[tuple[str, str], dict[Any, Any]] = {
    ("int", "str"): {0: "0", -7: "-7", 1000000: "1000000", 2**53 + 1: "9007199254740993"},
    ("int", "float"): {0: 0.0, 1000000: 1000000.0, 2**53 + 1: STOPS, 2**63 - 1: STOPS},
    ("int", "bool"): {0: 0, 1: 1, 2: STOPS, -1: STOPS},
    ("float", "str"): {
        0.5: "0.5",
        2.0: "2",
        123456.0: "123456",
        # SQL Server writes a number to six digits, a round million as 1e+006.
        1000000.0: {"sqlserver": STOPS, "postgresql": "1000000"},
        1234567.89: {"sqlserver": STOPS, "postgresql": "1234567.89"},
        0.00001: STOPS,
        1e15: STOPS,
    },
    ("float", "int"): {0.0: 0, 1000000.0: 1000000, 0.5: STOPS, 800000.5: STOPS, 1e300: STOPS},
    ("float", "bool"): {0.0: 0, 1.0: 1, 0.5: STOPS, 2.0: STOPS},
    ("str", "int"): {
        "0": 0,
        "-7": -7,
        "12345678901234567": 12345678901234567,
        **dict.fromkeys(("", "-", "+5", "007", "12.5", "n/a"), STOPS),
    },
    ("str", "float"): {
        "0": 0.0,
        "-12.50": -12.5,
        "1234567.89": 1234567.89,
        **dict.fromkeys(("", "-", "007", "1e5", "1,000", "12345678901234567", "NaN"), STOPS),
    },
    ("str", "bool"): {
        "true": 1,
        "False": 0,
        "1": 1,
        "0": 0,
        "yes": {"sqlserver": STOPS, "postgresql": 1},
        **dict.fromkeys(("", "-", "12"), STOPS),
    },
    ("str", "date"): {
        "2026-02-08": "2026-02-08",
        **dict.fromkeys(("", "08/02/2026", "8 Feb 2026", "20260208", "today", "infinity"), STOPS),
    },
    ("bool", "str"): {
        True: {"sqlserver": "1", "postgresql": "true"},
        False: {"sqlserver": "0", "postgresql": "false"},
    },
    ("bool", "int"): {True: 1, False: 0},
    ("bool", "float"): {True: 1.0, False: 0.0},
    ("date", "str"): {date(2026, 2, 8): "2026-02-08"},
}
#: A server set to read and write days another way than the one the test's login is given.
DAYS_FIRST = {"sqlserver": "SET LANGUAGE British;", "postgresql": "SET datestyle = 'SQL, DMY';"}


def written_as(value: Any, backend: str) -> str:
    """*value* as a statement on *backend* writes it."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return str(int(value)) if backend == "sqlserver" else str(value).lower()
    return repr(value) if isinstance(value, int | float) else f"'{value}'"


def holding(server: Target, values: list[Any]) -> list[tuple[Any]]:
    """``policy.value`` made to hold each of *values* in a quote's row, as it then reads."""
    for number, value in enumerate(values):
        held = written_as(value, server.backend)
        server.run(f"UPDATE policy SET value = {held} WHERE quote_reference = 'A-{number}'")
    return server.read("SELECT value FROM policy ORDER BY quote_reference")


@pytest.mark.parametrize(
    ("was", "to", "settings"),
    [
        *((*pair, {}) for pair in RETYPED),
        *((*pair, DAYS_FIRST) for pair in RETYPED if "date" in pair),
    ],
)
def test_a_type_change_keeps_every_value_or_stops_with_nothing_changed(
    server: Target, was: str, to: str, settings: dict[str, str]
) -> None:
    """An engine converts a value with no error whatever it makes of it: SQL Server cuts 12.5
    to 12, takes a blank for 0 and 08/02/2026 for 2 August, and PostgreSQL rounds 12.5."""
    before = form(table("policy", column("region"), column("value", was)))
    after = form(table("policy", column("region"), column("value", to)))
    answers = {
        value: answer[server.backend] if isinstance(answer, dict) else answer
        for value, answer in RETYPED[was, to].items()
    }
    kept = {value: answer for value, answer in answers.items() if answer is not STOPS}
    made_from_sql(server, before)
    for number in range(len(kept) + 1):
        quote(server, before, f"A-{number}")
    script = settings.get(server.backend, "") + exported(server, after)

    # Each value that would become another, among those that would not and an empty one.
    for value in answers.keys() - kept.keys():
        held = holding(server, [value, *kept])
        with pytest.raises(Exception, match=r"(?i)policy\.value holds|invalid input|error|range"):
            server.script(script)
        assert server.read("SELECT value FROM policy ORDER BY quote_reference") == held
        opens(server, before)

    holding(server, [None, *kept])
    server.script(script)

    converted = server.read("SELECT value FROM policy ORDER BY quote_reference")
    assert converted == [(None,), *((answer,) for answer in kept.values())]
    opens(server, after)


@pytest.mark.parametrize("backend", ["sqlserver", "postgresql"])
@pytest.mark.parametrize(("was", "to"), RETYPED)
def test_a_quote_given_to_another_app_holds_what_the_script_makes_of_each_value(
    was: str, to: str, backend: str
) -> None:
    for value, answer in RETYPED[was, to].items():
        becomes = answer[backend] if isinstance(answer, dict) else answer
        held = value.isoformat() if isinstance(value, date) else value
        if becomes is STOPS:
            with pytest.raises(ValueError, match=f"^The script converts no such {was} to {to}.$"):
                converted(held, was, to, PROVIDER_DIALECTS[backend])
        else:
            assert converted(held, was, to, PROVIDER_DIALECTS[backend]) == becomes, value


#: Values each engine is asked of beside those: what one reads and the other does not, and what
#: either could take for another value than it is.
ASKED: dict[str, tuple[Any, ...]] = {
    "str": (
        *(
            "+5",
            "007",
            "07",
            "-07",
            "-0",
            " 7",
            "7 ",
            "7\t",
            "7.",
            "7.0",
            ".5",
            "-.5",
            "00.5",
            "0.10",
        ),
        *("1E5", "1 000", "--1", "1-2", "1.2.3", ".", "-.", " ", "Infinity", "\uff17"),
        *("123456789012345", "0.12345678901234", "0.123456789012345"),
        *(str(2**63 - 1), str(2**63), str(-(2**63)), str(-(2**63) - 1)),
        *("TRUE", "t", "tr", "truee", "y", "ye", "YES", "yess", "on", "onn", "o", "of", "OFF", "f"),
        *("fals", "n", "no", "nope", "01", "10", "2", " true", "true ", " true ", "false ", "1 "),
        *("2026-2-8", "2026-02-30", " 2026-02-08", "2026-02-08 ", "2026-02-08 00:00", "0001-01-01"),
        *("2026-02-08T00:00:00", "2026-W06-7", "9999-12-31", "10000-01-01", "0000-01-01", "1-1-1"),
    ),
    "float": (
        *(-0.0, -0.5, 100000.0, 123456.7, 999999.0, 999999.5, 0.1, 0.0001, 0.00012, 0.000123456),
        *(0.0001234567, 1e14, 123456789012345.0, 999999999999999.0, 1e16, 9.2e18, 9.3e18),
        *(9223372036854774784.0, -9223372036854775808.0, 12.34, 1250.55, 0.1 + 0.2, 1 / 3),
    ),
    "int": (7, 2**53, 2**53 + 2, 2**62, 2**63 - 1, -(2**63), 10**15, 10**16, 10**18),
    "bool": (True, False),
    "date": ("2026-02-08", "0001-01-01", "9999-12-31"),
}


def test_the_server_makes_the_same_of_each_value_by_the_scripts_own_statement(
    server: Target,
) -> None:
    """Asked of the engine itself, a value at a time, with what the script converts a column by and
    looks for what that would change by."""
    engine = make_engine(server.url, sign_in=server.sign_in)
    national = "N" if server.backend == "sqlserver" else ""

    def made(value: Any, was: str, to: str) -> Any:
        old = str(column_type(was).compile(dialect=engine.dialect))
        how = _conversion(engine.dialect, '"x"', was, old, to, column_type(to))
        said = written_as(value, server.backend) if was == "bool" else f"{national}'{value}'"
        held = f'(SELECT CAST({said} AS {old}) AS "x") AS held'
        asked = f"SELECT {how.value} FROM {held}"
        if how.altered:
            asked += f" WHERE NOT ({how.altered})"
        try:
            with engine.connect() as connection:
                rows = connection.execute(text(asked.replace(":", r"\:"))).fetchall()
        except DBAPIError:
            return STOPS
        if not rows:
            return STOPS
        [[value]] = rows
        return value.isoformat() if isinstance(value, date) else value

    def expected(value: Any, was: str, to: str) -> Any:
        try:
            return converted(value, was, to, PROVIDER_DIALECTS[server.backend])
        except ValueError:
            return STOPS

    try:
        otherwise = [
            (was, to, value, answer, found)
            for was, to in RETYPED
            for value in ASKED[was]
            if (answer := made(value, was, to)) != (found := expected(value, was, to))
            or type(answer) is not type(found)
        ]
    finally:
        engine.dispose()
    assert otherwise == []


@pytest.mark.parametrize(
    ("made", "to", "held", "becomes"),
    [
        ("DECIMAL(18, 4)", "float", "12.34", 12.34),
        ("DECIMAL(18, 4)", "int", "12.34", STOPS),
        ("DECIMAL(28, 10)", "float", "1234567890.0123456789", STOPS),
        ("DATETIME2|TIMESTAMP", "date", "'2026-02-08 00:00'", "2026-02-08"),
        ("DATETIME2|TIMESTAMP", "date", "'2026-02-08 10:30'", STOPS),
    ],
)
def test_a_column_its_owner_made_of_another_type_is_converted_as_exactly(
    server: Target, made: str, to: str, held: str, becomes: Any
) -> None:
    made_from_sql(server, RELEASED)
    quote(server, RELEASED, "A-1")
    sql_type = made.split("|")[0 if server.backend == "sqlserver" else -1]
    server.run("ALTER TABLE policy DROP COLUMN value")
    server.run(f"ALTER TABLE policy ADD value {sql_type}")
    server.run(f"UPDATE policy SET value = {held}")
    before = server.read("SELECT value FROM policy")
    after = form(table("policy", column("region"), column("drivers"), column("value", to)))
    script = exported(server, after)

    if becomes is STOPS:
        with pytest.raises(Exception, match=r"policy\.value holds a"):
            server.script(script)
        assert server.read("SELECT value FROM policy") == before
        return
    server.script(script)
    assert server.read("SELECT value FROM policy") == [(becomes,)]
    opens(server, after)


def test_the_export_converts_no_identity_column(server: Target) -> None:
    """The identity keeps the store's type, whatever the database holds it as: the SQL says
    it takes no change, and changes nothing of it."""
    made_from_sql(server, RELEASED)
    if server.backend == "postgresql":
        server.run("ALTER TABLE policy ALTER COLUMN quote_option TYPE INTEGER")
    else:
        # SQL Server changes no column of a key or a reference: those go first.
        (refers,) = server.read(
            "SELECT name FROM sys.foreign_keys WHERE parent_object_id = OBJECT_ID('policy')"
        )
        (keyed,) = server.read(
            "SELECT name FROM sys.key_constraints WHERE type = 'PK' "
            "AND parent_object_id = OBJECT_ID('policy')"
        )
        server.run(
            f"ALTER TABLE policy DROP CONSTRAINT {refers[0]}",
            f"ALTER TABLE policy DROP CONSTRAINT {keyed[0]}",
            "ALTER TABLE policy ALTER COLUMN quote_option INT NOT NULL",
        )
    comparison = compared(server, RELEASED)
    assert ("policy", "quote_option", "type") in kinds(comparison)
    assert "policy.quote_option takes no change of its type" in comparison.plan.refusals

    written = exported(server, RELEASED)

    assert "ALTER COLUMN quote_option" not in written


def test_the_export_converts_no_column_the_analyst_pairs(target: Target) -> None:
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "A-1", drivers="2")
    paired = form(
        table("policy", column("region"), column("seats", "int"), column("value", "float"))
    )
    pairing = Rename("policy", "seats", "drivers")
    comparison = compared(target, paired, renames=[pairing])
    assert {("policy", "seats", "renamed"), ("policy", "seats", "type")} <= kinds(comparison)

    written = exported(target, paired, renames=[pairing])

    # seats is added afresh at its type, drivers left as it is with its values.
    assert "ALTER COLUMN" not in written and "changes from" not in written
    target.script(written)
    assert target.read("SELECT drivers, seats FROM policy") == [("2", None)]


def test_a_column_the_analyst_pairs_is_renamed_keeping_its_values(target: Target) -> None:
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "A-1", region="north")
    paired = form(table("policy", column("zone"), column("drivers"), column("value", "float")))

    unpaired = compared(target, paired)
    assert ("policy", "zone", "missing") in kinds(unpaired)
    assert ("policy", "region", "policy", 1) in {
        (each.table, each.column, each.form_table, each.quotes) for each in unpaired.extras
    }

    comparison = compared(target, paired, renames=[Rename("policy", "zone", "region")])
    assert comparison.renames == (Rename("policy", "zone", "region"),)
    assert ("policy", "zone", "renamed") in kinds(comparison)
    target.script(sql(target, paired, comparison))
    opens(target, paired)
    assert target.read("SELECT zone FROM policy") == [("north",)]


def _vehicles(index: str) -> dict[str, Any]:
    """A many-row input table keyed by its index, named *index*."""
    return table(
        "vehicles", {"name": index, "type": "int", "index": "numbered"}, column("reg"), rows="many"
    )


def test_a_renamed_index_is_paired_with_the_databases_key_column_unasked(target: Target) -> None:
    before = form(_vehicles("row_number"))
    made_from_sql(target, before)
    quote(target, before, "A-1")
    target.run(
        "INSERT INTO vehicles (quote_reference, quote_option, row_number, reg) "
        "VALUES ('A-1', 1, 1, 'AB12'), ('A-1', 1, 2, 'CD34')"
    )
    renamed = form(_vehicles("vehicle_no"))

    comparison = compared(target, renamed)

    # Paired by what it is, marked renamed, and the key compared under the form's names: no
    # key difference, no column missing, and no extra. The analyst paired nothing.
    assert kinds(comparison) == {("vehicles", "vehicle_no", "renamed")}
    assert comparison.extras == ()
    assert comparison.renames == ()
    assert [step.kind for step in comparison.plan.steps] == ["rename column"]
    target.script(sql(target, renamed, comparison))
    opens(target, renamed)
    assert target.read("SELECT vehicle_no, reg FROM vehicles ORDER BY vehicle_no") == [
        (1, "AB12"),
        (2, "CD34"),
    ]


def test_the_export_renames_the_key_column_for_a_renamed_index(target: Target) -> None:
    before = form(_vehicles("row_number"))
    made_from_sql(target, before)
    quote(target, before, "A-1")
    target.run(
        "INSERT INTO vehicles (quote_reference, quote_option, row_number, reg) "
        "VALUES ('A-1', 1, 1, 'AB12'), ('A-1', 1, 2, 'CD34')"
    )
    renamed = form(_vehicles("vehicle_no"))

    written = exported(target, renamed)

    # The key column renamed in place, keeping its values and its place in the key: no column
    # added beside it.
    assert "ADD" not in written
    target.script(written)
    held = catalogue(target).table("vehicles")
    assert held is not None and held.primary_key == (*IDENTITY, "vehicle_no")
    assert compared(target, renamed).matches
    opens(target, renamed)
    assert target.read("SELECT vehicle_no, reg FROM vehicles ORDER BY vehicle_no") == [
        (1, "AB12"),
        (2, "CD34"),
    ]


_SITES = table(
    "sites",
    {"name": "site", "type": "int", "index": "numbered"},
    column("cover", "float"),
    rows="many",
)
_PERILS = table(
    "perils",
    {
        "name": "peril",
        "type": "str",
        "index": "values",
        "options": ["fire", "flood"],
        "options_source": {"file": "perils.csv", "column": "peril"},
    },
    column("excess", "float"),
    rows="many",
)
#: A quote's policy with two many-row tables, one numbered, one with a row per peril.
KEYED = form(table("policy", column("region")), _SITES, _PERILS)


def _kept_by_row_number(
    target: Target, rows: dict[str, list[str]], release: FormSpec = KEYED
) -> None:
    """*release*'s tables made (:data:`KEYED`'s, or its like), a quote A-1 saved, and each
    many-row table named in *rows* made again as a store keyed by its row number made it
    before 2026-11-05: keyed by ``quote_row``, its index a column taking a null (an index of
    values one of ordinary Text), holding *rows*, each the values of its form's columns then
    its quote_row."""
    made_from_sql(target, release)
    quote(target, release, "A-1", region="north")
    held = catalogue(target)
    policy = held.table("policy")
    assert policy is not None
    text = policy.column("region")
    assert text is not None
    for name, values in rows.items():
        made = held.table(name)
        assert made is not None
        typed = {column.name: column.type for column in made.columns}
        index, other = (column for column in made.columns if column.name not in IDENTITY)
        index_type = text.type if index.kind == "string" else index.type
        target.run(f"DROP TABLE {name}")
        target.run(
            f"CREATE TABLE {name} (quote_reference {typed['quote_reference']} NOT NULL, "
            f"quote_option {typed['quote_option']} NOT NULL, {index.name} {index_type} NULL, "
            f"{other.name} {other.type} NULL, quote_row {typed['quote_option']} NOT NULL, "
            "PRIMARY KEY (quote_reference, quote_option, quote_row), "
            "FOREIGN KEY (quote_reference, quote_option) "
            "REFERENCES quote_details (quote_reference, quote_option))",
            *(f"INSERT INTO {name} VALUES ('A-1', 1, {each})" for each in values),
        )


def test_the_export_keys_a_table_kept_by_its_row_number_by_its_index(target: Target) -> None:
    _kept_by_row_number(
        target,
        {
            "sites": ["NULL, 7.5, 1", "NULL, 8.5, 2"],
            "perils": ["'fire', 1.5, 1", "'flood', 2.5, 2"],
        },
    )
    read = catalogue(target)
    comparison = compare(KEYED, read, provider=PROVIDERS[target.backend])
    assert {("sites", "site", "renamed"), ("perils", "peril", "renamed")} <= kinds(comparison)
    # The index renames the comparison's plan refuses, the old key's column holding the
    # index's name, and what it notes of that key, are what the export answers.
    answered = answered_by(comparison, additions_plan(KEYED, read, comparison))
    assert len(comparison.plan.refusals) == 2
    assert set(comparison.plan.refusals) <= answered
    assert set(comparison.plan.notes) <= answered

    written = exported(target, KEYED)

    if target.backend == "sqlite":
        # SQLite cannot change a table's key in place: a note for each, and nothing tries.
        assert written.count("SQLite cannot change a\n-- table's key in place") == 2
        assert "DROP CONSTRAINT" not in written and "ALTER COLUMN" not in written
        return
    # The numbered index takes the old key's row numbers; one of values keeps its own.
    assert "UPDATE sites SET site = quote_row WHERE site IS NULL" in written
    assert "UPDATE perils" not in written
    target.script(written)
    held = catalogue(target)
    for name, index in (("sites", "site"), ("perils", "peril")):
        made = held.table(name)
        assert made is not None and made.primary_key == (*IDENTITY, index)
        old = made.column("quote_row")
        assert old is not None and old.nullable
    assert target.read("SELECT site, cover, quote_row FROM sites ORDER BY site") == [
        (1, 7.5, 1),
        (2, 8.5, 2),
    ]
    assert target.read("SELECT peril, excess FROM perils ORDER BY peril") == [
        ("fire", 1.5),
        ("flood", 2.5),
    ]
    assert compared(target, KEYED).matches
    opens(target, KEYED)
    # A quote saved now writes its rows with no quote_row, which takes the null.
    with open_book(
        target.url, KEYED, environment=ENVIRONMENT, haute_version="1", sign_in=target.sign_in
    ) as book:
        book.create(
            operation="operation-B-1",
            actor="ana",
            values={
                "policy": [{"region": "south"}],
                "sites": [{"cover": "3"}],
                "perils": [{"peril": "flood", "excess": "4"}],
            },
            at=book.now(),
            reference="B-1",
        )
    assert target.read(
        "SELECT site, cover, quote_row FROM sites WHERE quote_reference = 'B-1'"
    ) == [(1, 3.0, None)]
    assert ("flood", 4.0) in target.read(
        "SELECT peril, excess FROM perils WHERE quote_reference = 'B-1'"
    )


def test_an_index_value_missing_stops_the_export_changing_nothing(server: Target) -> None:
    _kept_by_row_number(server, {"perils": ["NULL, 1.5, 1"]})
    written = exported(server, KEYED)
    assert "DROP CONSTRAINT" in written

    with pytest.raises(Exception, match=r"(?i)null"):
        server.script(written)

    made = catalogue(server).table("perils")
    assert made is not None and made.primary_key == (*IDENTITY, "quote_row")
    assert server.read("SELECT peril, excess, quote_row FROM perils") == [(None, 1.5, 1)]


def test_an_index_value_too_long_for_the_index_stops_the_export_changing_nothing(
    server: Target,
) -> None:
    # Longer than either server's index holds (VARCHAR(255), NVARCHAR(366)): PostgreSQL's cast
    # to VARCHAR(255) would cut it short and key the table by what was left.
    long = "x" * 400
    _kept_by_row_number(server, {"perils": [f"'{long}', 1.5, 1"]})
    written = exported(server, KEYED)
    assert "DROP CONSTRAINT" in written

    with pytest.raises(Exception, match=r"(?i)too long|truncated"):
        server.script(written)

    made = catalogue(server).table("perils")
    assert made is not None and made.primary_key == (*IDENTITY, "quote_row")
    assert server.read("SELECT peril, quote_row FROM perils") == [(long, 1)]


def test_an_index_value_another_as_the_indexs_type_stops_the_export_changing_nothing(
    server: Target,
) -> None:
    """A key a type change would alter is another row's, or no longer the one typed."""
    lanes = table(
        "lanes",
        {"name": "lane", "type": "int", "index": "typed"},
        column("cover", "float"),
        rows="many",
    )
    release = form(table("policy", column("region")), lanes)
    _kept_by_row_number(server, {"lanes": ["7, 1.5, 1"]}, release)
    server.run("ALTER TABLE lanes DROP COLUMN lane")
    server.run("ALTER TABLE lanes ADD lane VARCHAR(10)")
    server.run("UPDATE lanes SET lane = '007'")
    written = exported(server, release)
    assert "DROP CONSTRAINT" in written

    with pytest.raises(Exception, match=r"lanes\.lane holds a text that is not a whole number"):
        server.script(written)

    made = catalogue(server).table("lanes")
    assert made is not None and made.primary_key == (*IDENTITY, "quote_row")
    server.run("UPDATE lanes SET lane = '7'")
    server.script(written)
    assert server.read("SELECT lane, cover FROM lanes") == [(7, 1.5)]
    opens(server, release)


def _vehicles_of(index: str, other: str) -> dict[str, Any]:
    """A many-row input table keyed by its index *index*, with an Integer *other*."""
    return table(
        "vehicles",
        {"name": index, "type": "int", "index": "numbered"},
        column(other, "int"),
        rows="many",
    )


@pytest.mark.parametrize("index_name", ["row_number", "vehicle_name"])
def test_live_comparison_renders_an_index_type_change_with_its_previous_column(
    target: Target, index_name: str
) -> None:
    made_from_sql(target, form(_vehicles("row_number")))
    changed = form(
        table(
            "vehicles",
            {"name": index_name, "type": "str", "index": "typed"},
            column("reg"),
            rows="many",
        )
    )
    comparison = compared(target, changed)

    written = sql(target, changed, comparison)

    assert f"vehicles has its index {index_name} change from an Integer to Text" in written
    assert "make the table again as the form has it" in written
    assert "ALTER COLUMN" not in written


def test_an_index_paired_first_frees_its_old_name_for_a_new_column(target: Target) -> None:
    before = form(_vehicles_of("row_number", "seats"))
    made_from_sql(target, before)
    reused = form(
        table(
            "vehicles",
            {"name": "vehicle_no", "type": "int", "index": "numbered"},
            column("seats", "int"),
            column("row_number"),
            rows="many",
        )
    )

    comparison = compared(target, reused)

    # The database's key column is the index, whatever the form now names it: no column of
    # the form takes it by name.
    assert kinds(comparison) == {
        ("vehicles", "vehicle_no", "renamed"),
        ("vehicles", "row_number", "missing"),
    }
    assert comparison.plan.refusals == ()
    target.script(sql(target, reused, comparison))
    opens(target, reused)


def test_the_export_frees_a_renamed_keys_name_for_a_new_column(target: Target) -> None:
    before = form(_vehicles_of("row_number", "seats"))
    made_from_sql(target, before)
    reused = form(
        table(
            "vehicles",
            {"name": "vehicle_no", "type": "int", "index": "numbered"},
            column("seats", "int"),
            column("row_number"),
            rows="many",
        )
    )

    written = exported(target, reused)

    # The key column is renamed for the index, then row_number added under the name it freed.
    assert "already exists" not in written
    assert written.lower().index("rename") < written.index("ALTER TABLE vehicles ADD")
    target.script(written)
    opens(target, reused)


def test_an_index_renamed_onto_another_columns_name_is_refused(target: Target) -> None:
    before = form(_vehicles_of("row_number", "item_number"))
    made_from_sql(target, before)
    swapped = form(_vehicles_of("item_number", "row_number"))

    comparison = compared(target, swapped)

    # Paired by what it is, the index's rename onto a name the database's other column holds
    # is refused, and so is a column added under the name the index keeps: the SQL changes
    # nothing but keep the database's column the form no longer names, and runs.
    assert ("vehicles", "item_number", "renamed") in kinds(comparison)
    assert [step.kind for step in comparison.plan.steps] == ["keep column"]
    assert len(comparison.plan.refusals) == 2
    target.script(sql(target, swapped, comparison))
    assert target.read("SELECT row_number, item_number FROM vehicles") == []


def test_a_numbered_index_whose_column_holds_values_moves_no_key(target: Target) -> None:
    before = form(_vehicles_of("row_number", "item_number"))
    made_from_sql(target, before)
    quote(target, before, "A-1")
    target.run(
        "INSERT INTO vehicles (quote_reference, quote_option, row_number, item_number) "
        "VALUES ('A-1', 1, 1, 42), ('A-1', 1, 2, 7)"
    )
    swapped = form(_vehicles_of("item_number", "row_number"))
    read = catalogue(target)
    comparison = compare(swapped, read, provider=PROVIDERS[target.backend])

    additions = additions_plan(swapped, read, comparison)

    # 42 and 7 are no rows' numbers: the swap stays refused, and the export keys nothing.
    assert not any(step.kind in ("rekey table", "rename key") for step in additions.steps)
    assert comparison.plan.refusals
    assert not answered_by(comparison, additions)


@pytest.mark.parametrize("held_as", ["date", "moment"])
def test_a_day_is_made_no_index_of_whole_numbers(target: Target, held_as: str) -> None:
    def held(index: str, *others: dict[str, Any]) -> FormSpec:
        keyed = {**column(index, "int"), "index": "typed"}
        return form(table("vehicles", keyed, *others, rows="many"))

    made_from_sql(target, held("row_number", column("bought", "date")))
    if held_as == "moment":
        # As the database's owners can have it.
        moment = "DATETIME2" if target.backend == "sqlserver" else "TIMESTAMP"
        target.run(
            "ALTER TABLE vehicles DROP COLUMN bought", f"ALTER TABLE vehicles ADD bought {moment}"
        )
    quote(target, held("row_number"), "A-1")
    release = held("bought", column("row_number", "int"))

    # No engine converts it, so a script that did would stop whatever the table held: the index's
    # rename stays refused, saying what to do, and the script runs.
    assert compared(target, release).plan.refusals
    script = exported(target, release)
    assert "bought" not in script
    target.script(script)


def test_a_tables_rows_are_read_from_its_key(target: Target) -> None:
    # Keyed by the identity alone, the database's table is one row a quote; by one more
    # column, many, whatever that column is named.
    made_from_sql(target, form(table("vehicles", column("reg"))))
    assert ("vehicles", None, "rows") in kinds(compared(target, form(_vehicles("row_number"))))


def test_a_pairing_the_database_no_longer_allows_is_not_taken(target: Target) -> None:
    made_from_sql(target, RELEASED)
    paired = form(table("policy", column("zone"), column("drivers")))

    comparison = compared(target, paired, renames=[Rename("policy", "zone", "no_such")])

    assert comparison.renames == ()
    assert ("policy", "zone", "missing") in kinds(comparison)


def test_a_database_holding_no_store_takes_every_table_and_the_activity(target: Target) -> None:
    comparison = compared(target, RELEASED)

    assert (None, None, "missing") in kinds(comparison)
    assert ("policy", None, "missing") in kinds(comparison)
    target.script(sql(target, RELEASED, comparison))
    opens(target, RELEASED)


def test_what_no_statement_changes_is_marked_and_noted(tmp_path: Path) -> None:
    target = Target("sqlite", f"sqlite:///{(tmp_path / 'store.sqlite').as_posix()}")
    made_from_sql(target, RELEASED)
    target.run(
        "ALTER TABLE policy ADD COLUMN \"audit\" TEXT NOT NULL DEFAULT 'x'",
    )

    comparison = compared(target, RELEASED)

    assert not comparison.matches
    assert ("policy", None, "null") in kinds(comparison)
    written = sql(target, RELEASED, comparison)
    assert (
        "-- Not changed here: policy.audit is no column of the form's and takes no null" in written
    )


@pytest.mark.parametrize(
    "column, replacement", [("note_at", "TEXT NOT NULL DEFAULT ''"), ("quote_version", None)]
)
def test_internal_column_repairs_identify_the_field_and_keep_manual_sql_notes(
    tmp_path: Path, column: str, replacement: str | None
) -> None:
    """One that is otherwise than the store's, or missing and never null, which no ALTER adds
    to a table holding quotes."""
    target = Target("sqlite", f"sqlite:///{(tmp_path / 'store.sqlite').as_posix()}")
    made_from_sql(target, RELEASED)
    assert compared(target, RELEASED).matches
    target.run(f"ALTER TABLE quote_details DROP COLUMN {column}")
    if replacement is not None:
        target.run(f"ALTER TABLE quote_details ADD COLUMN {column} {replacement}")

    comparison = compared(target, RELEASED)

    assert not comparison.matches
    assert len(comparison.differences) == (1 if replacement is None else 2)
    assert kinds(comparison) == {("quote_details", column, "store")}
    assert not comparison.plan.steps
    written = sql(target, RELEASED, comparison)
    for difference in comparison.differences:
        assert difference.message in comparison.plan.notes
        assert f"-- Not changed here: {difference.message}" in written


def test_the_export_adds_the_columns_a_later_haute_keeps_for_itself(target: Target) -> None:
    """A database made before them, quotes in it, takes them from the SQL exported against it,
    and the app opens it. Every one that takes a null is added, so a later one needs no more."""
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "ABC-1", region="north")
    schema = store_schema(RELEASED)
    # The index of sources holds two of them, and cannot be left without its columns.
    indexed = {column.name for index in schema.details.table.indexes for column in index.columns}
    lost = [
        (table.name, column.name)
        for table in (schema.details.table, schema.activity)
        for column in table.columns
        if column.nullable
        and is_store_column(table.name, column.name)
        and column.name not in indexed
    ]
    own = ("term", "content_version", "source_version")
    assert {("quote_details", name) for name in own} <= set(lost)
    assert ("haute_activity", "reason") in lost
    target.run(*(f"ALTER TABLE {table} DROP COLUMN {column}" for table, column in lost))
    before = compared(target, RELEASED)
    assert {each.kind for each in before.differences} == {"store"}
    assert len(before.differences) == len(lost)
    assert not before.plan.notes

    read = catalogue(target)
    changes = review_plan(
        additions_plan(RELEASED, read, before),
        RELEASED,
        PROVIDERS[target.backend],
        additions_only=True,
    )
    assert [(each.table, each.column) for each in changes] == lost
    assert {(each.kind, each.disposition) for each in changes} == {("add column", "sql")}
    target.script(exported(target, RELEASED))

    after = compared(target, RELEASED)
    assert after.matches, [each.message for each in after.differences]
    opens(target, RELEASED)
    with open_book(
        target.url, RELEASED, environment=ENVIRONMENT, haute_version="1", sign_in=target.sign_in
    ) as book:
        assert book.read("ABC-1", 1).values["policy"] == [{"region": "north"}]


def test_a_database_whose_tables_cannot_be_read_is_said_naming_the_connection(
    tmp_path: Path,
) -> None:
    broken = tmp_path / "broken.sqlite"
    broken.write_bytes(b"this is no database " * 100)
    location = StoreLocation(
        ENVIRONMENT, f"sqlite:///{broken.as_posix()}", named_by="connections.toml [dev]"
    )

    with pytest.raises(QuoteStoreEnvironmentError) as refused:
        read_store_catalogue(location)

    assert str(refused.value) == (
        "The dev database's tables could not be read: check connections.toml [dev], and that "
        "the database lets its sign-in read them."
    )


def test_the_catalogue_holds_no_value_read(tmp_path: Path) -> None:
    target = Target("sqlite", f"sqlite:///{(tmp_path / 'store.sqlite').as_posix()}")
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "SECRET-REF", region="a-secret-region")

    assert "a-secret-region" not in repr(catalogue(target))
    assert "SECRET-REF" not in repr(catalogue(target))
    raw = sqlite3.connect(tmp_path / "store.sqlite")
    try:
        assert raw.execute("SELECT region FROM policy").fetchall() == [("a-secret-region",)]
    finally:
        raw.close()


def test_a_sqlite_database_is_read_without_changing_it_or_making_one(tmp_path: Path) -> None:
    target = Target("sqlite", f"sqlite:///{(tmp_path / 'store.sqlite').as_posix()}")
    made_from_sql(target, RELEASED)
    raw = sqlite3.connect(tmp_path / "store.sqlite")
    try:
        raw.execute("PRAGMA journal_mode=WAL").fetchone()
    finally:
        raw.close()

    read_store_catalogue(StoreLocation(ENVIRONMENT, target.url, named_by="connections.toml [dev]"))

    raw = sqlite3.connect(tmp_path / "store.sqlite")
    try:
        # The store's own engine would have put it back to a rollback journal.
        assert raw.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    finally:
        raw.close()
    missing = tmp_path / "missing.sqlite"
    with pytest.raises(QuoteStoreEnvironmentError, match="could not be read"):
        read_store_catalogue(
            StoreLocation(
                ENVIRONMENT, f"sqlite:///{missing.as_posix()}", named_by="connections.toml [dev]"
            )
        )
    assert not missing.exists()


def test_an_entra_sign_in_refused_is_a_database_not_reached_naming_no_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from azure.core.exceptions import ClientAuthenticationError

    from haute._quote_store import SignIn, _providers

    class Refused:
        def get_token(self, *scopes: str) -> Any:
            raise ClientAuthenticationError("AADSTS50126: hidden-user@hidden-tenant cancelled")

    monkeypatch.setattr(_providers, "_analyst_credential", lambda: Refused())
    location = StoreLocation(
        ENVIRONMENT,
        "postgresql+psycopg://hidden-host.invalid/quotes",
        sign_in=SignIn("entra", username="pricing"),
        named_by="connections.toml [dev]",
    )

    with pytest.raises(QuoteStoreEnvironmentError) as refused:
        read_store_catalogue(location)

    said = str(refused.value)
    assert said.startswith(
        "The dev quote store's database could not be reached, or it refused the sign-in: check "
        "connections.toml [dev]."
    )
    assert "hidden" not in said


def test_a_store_table_lacking_an_identity_column_is_compared_not_made_again(
    tmp_path: Path,
) -> None:
    from haute._quote_store._compare import Extra

    target = Target("sqlite", f"sqlite:///{(tmp_path / 'store.sqlite').as_posix()}")
    made_from_sql(target, RELEASED)
    target.run(
        "DROP TABLE policy",
        "CREATE TABLE policy (quote_reference VARCHAR(80), region TEXT, drivers TEXT, value TEXT, "
        "legacy TEXT)",
        "INSERT INTO policy VALUES ('A-1', 'north', '2', '1.5', 'kept')",
        "CREATE TABLE unrelated (quote_reference VARCHAR(80), x INTEGER)",
    )

    read = catalogue(target).table("policy")
    assert read is not None and read.quotes is None
    comparison = compared(target, RELEASED)

    assert ("policy", None, "missing") not in kinds(comparison)
    assert ("policy", "quote_option", "missing") in kinds(comparison)
    assert comparison.extras == (Extra("policy", "legacy", "policy", None),)
    typed = next(each for each in comparison.differences if each.kind == "type")
    assert "quotes holding values not counted: table lacks quote identity" in typed.message
    written = sql(target, RELEASED, comparison)
    assert "CREATE TABLE policy" not in written
    assert (
        "The form does not have policy.legacy (quotes holding values not counted: table lacks "
        "quote identity)" in written
    )


# ── The quote's reference under the project's own name ──────────────────────────


def renamed_reference(release: FormSpec, name: str) -> FormSpec:
    """*release* with the quote's reference renamed *name*, as the schema editor renames it:
    ``quote_details``' first column and the head of every table."""
    was = release.reference
    document = release.model_dump(mode="json", by_alias=True)
    for held in document["schema"]["tables"]:
        for block in ("inputs", "outputs"):
            for place, each in enumerate(held[block][:1]):
                if each["name"] == was:
                    held[block][place] = {**each, "name": name}
    return FormSpec.model_validate(document)


POLICY_NUMBER = renamed_reference(RELEASED, "policy_number")


def _foreign_keys(target: Target, name: str) -> set[frozenset[tuple[str, str]]]:
    held = catalogue(target).table(name)
    assert held is not None
    return {reference.pairs() for reference in held.references}


def _indexed(target: Target, name: str) -> list[list[str]]:
    """The columns of each index that is not unique on *name*, which the catalogue leaves out."""
    from sqlalchemy import inspect

    engine = make_engine(target.url, sign_in=target.sign_in)
    try:
        with engine.connect() as connection:
            return [
                [str(column) for column in index["column_names"]]
                for index in inspect(connection).get_indexes(name)
                if not index.get("unique")
            ]
    finally:
        engine.dispose()


def test_a_renamed_reference_is_the_only_difference_and_its_sql_keeps_every_quote(
    target: Target,
) -> None:
    before = form(
        table("policy", column("region"), column("drivers"), column("value", "float")),
        _vehicles("row_number"),
    )
    made_from_sql(target, before)
    quote(target, before, "A-1", region="north")
    target.run(
        "INSERT INTO vehicles (quote_reference, quote_option, row_number, reg) "
        "VALUES ('A-1', 1, 1, 'AB12')"
    )
    renamed = renamed_reference(before, "policy_number")
    # The app's check is exact: the release naming it otherwise finds the tables do not fit.
    with pytest.raises(QuoteStoreMismatchError):
        opens(target, renamed)

    comparison = compared(target, renamed)

    # Paired in every table and in the activity, unasked; the keys and both ends of each
    # foreign key compared under the form's name, so nothing else differs.
    assert kinds(comparison) == {
        ("quote_details", "policy_number", "renamed"),
        ("transaction_details", "policy_number", "renamed"),
        ("policy", "policy_number", "renamed"),
        ("vehicles", "policy_number", "renamed"),
        (None, None, "renamed"),
    }
    assert comparison.extras == ()
    assert comparison.renames == ()
    assert comparison.plan.refusals == ()
    assert sorted((step.kind, step.table, step.was) for step in comparison.plan.steps) == [
        ("rename reference", "haute_activity", "quote_reference"),
        ("rename reference", "policy", "quote_reference"),
        ("rename reference", "quote_details", "quote_reference"),
        ("rename reference", "transaction_details", "quote_reference"),
        ("rename reference", "vehicles", "quote_reference"),
    ]
    target.script(sql(target, renamed, comparison))

    opens(target, renamed)
    assert compared(target, renamed).matches
    assert target.read("SELECT policy_number, region FROM policy") == [("A-1", "north")]
    assert target.read("SELECT policy_number, row_number, reg FROM vehicles") == [
        ("A-1", 1, "AB12")
    ]
    assert target.read("SELECT policy_number, action FROM haute_activity") == [("A-1", "created")]
    read = catalogue(target)
    for name, key in (
        ("quote_details", ("policy_number", "quote_option")),
        ("policy", ("policy_number", "quote_option")),
        ("vehicles", ("policy_number", "quote_option", "row_number")),
    ):
        held = read.table(name)
        assert held is not None and held.primary_key == key
    identity = frozenset({("policy_number", "policy_number"), ("quote_option", "quote_option")})
    for name in ("policy", "vehicles", "haute_activity"):
        assert _foreign_keys(target, name) == {identity}
    assert _indexed(target, "haute_activity") == [["policy_number", "quote_option", "activity_id"]]


def test_the_export_renames_the_reference_and_adds_a_column_under_its_old_name(
    target: Target,
) -> None:
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "A-1", region="north")
    # The old name is free for a column of the project's own, added by the same script.
    gained = renamed_reference(
        form(
            table(
                "policy",
                column("region"),
                column("drivers"),
                column("value", "float"),
                column("quote_reference"),
            )
        ),
        "policy_number",
    )
    assert gained.reference == "policy_number"

    written = exported(target, gained)

    target.script(written)
    opens(target, gained)
    assert target.read("SELECT policy_number, region, quote_reference FROM policy") == [
        ("A-1", "north", None)
    ]


def test_a_change_of_case_alone_renames_the_reference(target: Target) -> None:
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "A-1", region="north")
    cased = renamed_reference(RELEASED, "Quote_Reference")

    target.script(exported(target, cased))

    held = catalogue(target).table("policy")
    assert held is not None and held.primary_key == ("Quote_Reference", "quote_option")
    opens(target, cased)


def test_a_table_the_form_no_longer_holds_is_renamed_and_still_found(target: Target) -> None:
    before = form(
        table("policy", column("region"), column("drivers"), column("value", "float")),
        table("cover", column("peril")),
    )
    made_from_sql(target, before)
    quote(target, before, "A-1", region="north")
    target.run("UPDATE cover SET peril = 'fire'")

    comparison = compared(target, POLICY_NUMBER)

    assert [(each.table, each.column, each.quotes) for each in comparison.extras] == [
        ("cover", None, 1)
    ]
    assert ("rename reference", "cover") in {
        (step.kind, step.table) for step in comparison.plan.steps
    }
    target.script(sql(target, POLICY_NUMBER, comparison))
    opens(target, POLICY_NUMBER)
    assert target.read("SELECT policy_number, peril FROM cover") == [("A-1", "fire")]
    after = compared(target, POLICY_NUMBER)
    assert after.matches
    assert [(each.table, each.column, each.quotes) for each in after.extras] == [("cover", None, 1)]


def test_a_table_left_under_the_old_name_is_found_by_its_foreign_key(target: Target) -> None:
    before = form(
        table("policy", column("region"), column("drivers"), column("value", "float")),
        table("cover", column("peril")),
    )
    made_from_sql(target, before)
    quote(target, before, "A-1", region="north")
    # A plan from a form that never held cover, as the default branch's may be, sees no
    # catalogue: it renames what that form holds and says what it cannot see.
    offline = target.sql(POLICY_NUMBER, RELEASED)
    assert "a table the database keeps from before that form" in offline
    target.script(offline)
    opens(target, POLICY_NUMBER)

    read = catalogue(target)

    assert read.identity().tables["cover"] == "quote_reference"
    comparison = compared(target, POLICY_NUMBER)
    assert [(each.table, each.quotes) for each in comparison.extras] == [("cover", 1)]
    assert [(step.kind, step.table, step.was) for step in comparison.plan.steps] == [
        ("keep table", "cover", None),
        ("rename reference", "cover", "quote_reference"),
    ]
    target.script(sql(target, POLICY_NUMBER, comparison))
    assert catalogue(target).identity().tables["cover"] == "policy_number"


def test_a_plan_from_an_earlier_form_renames_the_reference_with_no_catalogue(
    target: Target,
) -> None:
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "A-1", region="north")

    target.script(target.sql(POLICY_NUMBER, RELEASED))

    opens(target, POLICY_NUMBER)
    assert compared(target, POLICY_NUMBER).matches
    assert target.read("SELECT policy_number, region FROM policy") == [("A-1", "north")]


def test_a_later_statement_that_fails_leaves_the_reference_as_it_was(target: Target) -> None:
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "A-1", region="north")
    # The database holds a table the earlier form did not: the script that would make it
    # fails after the renames have run.
    target.run("CREATE TABLE cover (peril VARCHAR(20))")
    gained = renamed_reference(
        form(
            table("policy", column("region"), column("drivers"), column("value", "float")),
            table("cover", column("peril")),
        ),
        "policy_number",
    )
    script = target.sql(gained, RELEASED)
    assert script.index("policy_number") < script.index("CREATE TABLE")

    with pytest.raises(Exception):  # noqa: PT011 - each driver raises its own.
        target.script(script)

    opens(target, RELEASED)
    assert compared(target, RELEASED).differences == ()
    assert target.read("SELECT quote_reference, region FROM policy") == [("A-1", "north")]


def test_a_column_holding_the_references_new_name_refuses_the_rename_everywhere(
    target: Target,
) -> None:
    before = form(
        table("policy", column("policy_number"), column("region")),
        table("cover", column("peril")),
    )
    made_from_sql(target, before)
    quote(target, before, "A-1", region="north", policy_number="P-9")
    after = renamed_reference(
        form(table("policy", column("pol_no"), column("region")), table("cover", column("peril"))),
        "policy_number",
    )

    unpaired = compared(target, after)

    # One name in every table: refused in one, the reference is renamed in none.
    assert not any(step.kind == "rename reference" for step in unpaired.plan.steps)
    [refusal] = unpaired.plan.reference_refusals
    assert "policy's column policy_number" in refusal
    assert "renamed in no table" in refusal

    # Paired as that column's rename, the whole plan renames it away and runs.
    paired = compared(target, after, renames=[Rename("policy", "pol_no", "policy_number")])
    assert paired.plan.reference_refusals == ()
    # The export of additions keeps a paired column and adds its new name: it still refuses.
    read = catalogue(target)
    additions = additions_plan(after, read, paired)
    assert not any(step.kind == "rename reference" for step in additions.steps)
    assert len(additions.reference_refusals) == 1
    assert "which this export keeps" in additions.reference_refusals[0]

    target.script(sql(target, after, paired))
    opens(target, after)
    assert target.read("SELECT policy_number, pol_no, region FROM policy") == [
        ("A-1", "P-9", "north")
    ]


_COVER_MANY = table(
    "cover",
    {"name": "row_number", "type": "int", "index": "numbered"},
    column("peril"),
    rows="many",
)


def test_a_reshaped_table_has_the_reference_renamed_in_place_with_every_other(
    target: Target,
) -> None:
    before = form(table("policy", column("region")), table("cover", column("peril")))
    made_from_sql(target, before)
    quote(target, before, "A-1", region="north")
    # The quote holds a row of every one-row table: its cover's peril is set beside it.
    target.run("UPDATE cover SET peril = 'fire' WHERE quote_reference = 'A-1'")
    after = renamed_reference(form(table("policy", column("region")), _COVER_MANY), "policy_number")

    comparison = compared(target, after)

    assert comparison.plan.reference_refusals == ()
    assert sorted(
        step.table for step in comparison.plan.steps if step.kind == "rename reference"
    ) == ["cover", "haute_activity", "policy", "quote_details", "transaction_details"]
    written = sql(target, after, comparison)
    # The reshape is still the analyst's, a note; the reference is renamed under it.
    assert "changes from a table of one row per quote to a table of many rows" in written
    # The export of additions renames it there too: it copies the comparison's renames.
    additions = additions_plan(after, catalogue(target), comparison)
    assert ("rename reference", "cover", "quote_reference") in {
        (step.kind, step.table, step.was) for step in additions.steps
    }
    target.script(written)
    assert set(catalogue(target).identity().tables.values()) == {"policy_number"}
    assert target.read("SELECT policy_number, peril FROM cover") == [("A-1", "fire")]


def test_a_column_under_the_new_name_in_a_reshaped_table_refuses_the_rename(
    target: Target,
) -> None:
    before = form(
        table("policy", column("region")), table("cover", column("peril"), column("policy_number"))
    )
    made_from_sql(target, before)
    after = renamed_reference(form(table("policy", column("region")), _COVER_MANY), "policy_number")

    comparison = compared(target, after)

    assert not any(step.kind == "rename reference" for step in comparison.plan.steps)
    [refusal] = comparison.plan.reference_refusals
    assert "cover's column policy_number" in refusal


def test_a_refused_rename_makes_no_table_haute_s_activity_among_them(target: Target) -> None:
    before = form(table("policy", column("policy_number"), column("region")))
    made_from_sql(target, before)
    target.run("DROP TABLE haute_activity")
    after = renamed_reference(
        form(table("policy", column("pol_no"), column("region")), table("cover", column("peril"))),
        "policy_number",
    )

    comparison = compared(target, after)

    assert len(comparison.plan.reference_refusals) == 1
    assert comparison.plan.activity
    # Made now, each would refer to quote_details by a name it does not have yet.
    for written in (sql(target, after, comparison), exported(target, after)):
        assert "CREATE TABLE haute_activity" not in written
        assert "CREATE TABLE cover" not in written
        assert "Not made: haute_activity refers to the quote's reference" in written
    made = {
        (change.table, change.disposition)
        for change in review_plan(comparison.plan, after, PROVIDERS[target.backend])
        if change.kind == "create table"
    }
    assert made == {("cover", "manual"), ("haute_activity", "manual")}

    # The column paired as a rename, the same database takes both under the new name.
    paired = compared(target, after, renames=[Rename("policy", "pol_no", "policy_number")])
    assert paired.plan.reference_refusals == ()
    target.script(sql(target, after, paired))
    opens(target, after)


def test_a_refused_rename_re_keys_no_table_either(target: Target) -> None:
    """A table kept by its row number is re-keyed by its index under the reference's form
    name. While the rename is refused, the table still holds the database's name, so its new
    key is held back with the tables it does not make, in the script and in the review."""
    before = form(table("policy", column("region"), column("policy_number")), _SITES, _PERILS)
    _kept_by_row_number(target, {"sites": ["NULL, 7.5, 1"]}, release=before)
    after = renamed_reference(
        form(table("policy", column("region"), column("pol_no")), _SITES, _PERILS),
        "policy_number",
    )
    read = catalogue(target)
    comparison = compare(after, read, provider=PROVIDERS[target.backend])
    additions = additions_plan(after, read, comparison)

    [refusal] = comparison.plan.reference_refusals
    assert "policy's column policy_number" in refusal
    assert ("rekey table", "sites") in {(step.kind, step.table) for step in additions.steps}
    # Every engine that changes a key in place would be asked for one the table cannot hold.
    for engine in ("postgresql", "sqlserver"):
        written = render_sql(additions, after, PROVIDER_DIALECTS[engine], additions_only=True)
        assert "Not re-keyed: sites" in written, engine
        assert "DROP CONSTRAINT" not in written and "PRIMARY KEY" not in written, engine
        rekeys = [
            change
            for change in review_plan(additions, after, PROVIDERS[engine], additions_only=True)
            if change.kind == "rekey table"
        ]
        assert [(change.table, change.disposition) for change in rekeys] == [("sites", "manual")]
        assert rekeys[0].description.startswith("Not re-keyed: sites")
    # The export runs on the database itself, the table keyed as it was.
    target.script(exported(target, after))
    held = catalogue(target).table("sites")
    assert held is not None and held.primary_key == (*IDENTITY, "quote_row")


def test_a_database_holding_no_store_is_made_under_the_references_name(target: Target) -> None:
    comparison = compared(target, POLICY_NUMBER)

    assert not any(step.kind == "rename reference" for step in comparison.plan.steps)
    target.script(sql(target, POLICY_NUMBER, comparison))
    opens(target, POLICY_NUMBER)
    held = catalogue(target).table("policy")
    assert held is not None and held.primary_key == ("policy_number", "quote_option")


def test_a_database_whose_quote_details_is_keyed_otherwise_gets_no_rename(tmp_path: Path) -> None:
    target = Target("sqlite", f"sqlite:///{(tmp_path / 'store.sqlite').as_posix()}")
    # Made by hand, its quote_details keyed by the option alone: it names no reference.
    target.run(
        "CREATE TABLE quote_details (quote_reference VARCHAR(40) NOT NULL, "
        "quote_option BIGINT NOT NULL, PRIMARY KEY (quote_option))",
        "CREATE TABLE policy (quote_reference VARCHAR(40) NOT NULL, quote_option BIGINT NOT NULL, "
        "region TEXT, PRIMARY KEY (quote_reference, quote_option))",
        "INSERT INTO quote_details VALUES ('A-1', 1)",
        "INSERT INTO policy VALUES ('A-1', 1, 'north')",
    )

    read = catalogue(target)
    comparison = compared(target, POLICY_NUMBER)

    # Nothing is paired on its own and no name is assumed: the tables are compared under the
    # form's names, as any column is, how quote_details is keyed is said, and no table is
    # counted by quote.
    assert read.identity().reference is None
    policy = read.table("policy")
    assert policy is not None and policy.quotes is None
    assert not any(step.kind == "rename reference" for step in comparison.plan.steps)
    assert comparison.plan.reference_refusals == ()
    found = kinds(comparison)
    assert ("quote_details", "policy_number", "missing") in found
    assert ("policy", "policy_number", "missing") in found
    assert ("quote_details", None, "key") in found
    said = next(
        each.message
        for each in comparison.differences
        if (each.table, each.kind) == ("quote_details", "key")
    )
    assert "is keyed by quote_option, not policy_number, quote_option" in said


def _keyed(name: str, key: tuple[str, ...], *references: CatalogueReference) -> CatalogueTable:
    return CatalogueTable(name=name, columns=(), primary_key=key, references=references)


def _to_details(local: str, database: str = "quote_reference") -> CatalogueReference:
    return CatalogueReference(
        columns=(local, "quote_option"), table="quote_details", referred=(database, "quote_option")
    )


@pytest.mark.parametrize(
    "key",
    [(), ("quote_option",), ("quote_reference",), ("a", "b"), ("a", "b", "quote_option")],
)
def test_a_quote_details_keyed_otherwise_names_no_reference(key: tuple[str, ...]) -> None:
    read = Catalogue(
        tables=(
            _keyed("quote_details", key),
            _keyed("policy", ("quote_reference", "quote_option"), _to_details("quote_reference")),
        )
    )

    identity = read.identity()

    # No name is assumed and no candidate picked: nothing is paired on its own.
    assert identity.reference is None
    assert identity.tables == {}
    assert identity.unclear == {}


def test_a_table_holds_the_reference_under_the_column_its_foreign_key_pairs() -> None:
    details = _keyed("quote_details", ("policy_number", "quote_option"))
    elsewhere = CatalogueReference(
        columns=("other_reference", "quote_option"),
        table="quote_details",
        referred=("policy_number", "quote_option"),
        sql_schema="archive",
    )
    read = Catalogue(
        tables=(
            details,
            # Left under an older name: found by its foreign key, not by its name.
            _keyed(
                "cover",
                ("quote_reference", "quote_option"),
                _to_details("quote_reference", "policy_number"),
            ),
            # Two foreign keys on the identity: the one in its own primary key is it.
            _keyed(
                "linked",
                ("policy_number", "quote_option"),
                _to_details("previous", "policy_number"),
                _to_details("policy_number", "policy_number"),
            ),
            # Neither in its key, as in haute_activity: not told, and no first match taken.
            _keyed(
                "haute_activity",
                ("activity_id",),
                _to_details("previous", "policy_number"),
                _to_details("policy_number", "policy_number"),
            ),
            # A foreign key to another SQL schema's quote_details is not one on the identity.
            _keyed("copied", ("other_reference", "quote_option"), elsewhere),
        )
    )

    identity = read.identity()

    assert identity.reference == "policy_number"
    assert identity.tables == {
        "quote_details": "policy_number",
        "cover": "quote_reference",
        "linked": "policy_number",
    }
    assert identity.unclear == {"haute_activity": ("policy_number", "previous")}


def test_two_foreign_keys_on_the_identity_count_quotes_by_the_tables_key(tmp_path: Path) -> None:
    target = Target("sqlite", f"sqlite:///{(tmp_path / 'store.sqlite').as_posix()}")
    made_from_sql(target, RELEASED)
    quote(target, RELEASED, "A-1", region="north")
    quote(target, RELEASED, "A-2", region="south")
    target.run(
        "CREATE TABLE linked (quote_reference VARCHAR(40) NOT NULL, quote_option BIGINT NOT NULL, "
        "previous VARCHAR(40), PRIMARY KEY (quote_reference, quote_option), "
        "FOREIGN KEY (previous, quote_option) "
        "REFERENCES quote_details (quote_reference, quote_option), "
        "FOREIGN KEY (quote_reference, quote_option) "
        "REFERENCES quote_details (quote_reference, quote_option))",
        "INSERT INTO linked VALUES ('A-1', 1, 'A-1'), ('A-2', 1, 'A-1')",
    )

    read = catalogue(target)

    # Two quotes by its key, one by the other column: counted, and renamed, by its key.
    assert read.identity().tables["linked"] == "quote_reference"
    held = read.table("linked")
    assert held is not None and held.quotes == 2
    comparison = compared(target, POLICY_NUMBER)
    assert ("rename reference", "linked", "quote_reference") in {
        (step.kind, step.table, step.was) for step in comparison.plan.steps
    }


def test_an_activity_whose_reference_cannot_be_told_refuses_the_rename(tmp_path: Path) -> None:
    target = Target("sqlite", f"sqlite:///{(tmp_path / 'store.sqlite').as_posix()}")
    made_from_sql(target, RELEASED)
    read = catalogue(target)
    activity = read.table("haute_activity")
    assert activity is not None
    doubled = Catalogue(
        tables=tuple(
            replace_references(each, (*each.references, _to_details("actor")))
            if each.name == "haute_activity"
            else each
            for each in read.tables
        )
    )

    comparison = compare(POLICY_NUMBER, doubled, provider=PROVIDERS[target.backend])

    assert doubled.identity().unclear == {"haute_activity": ("actor", "quote_reference")}
    assert not any(step.kind == "rename reference" for step in comparison.plan.steps)
    [refusal] = comparison.plan.reference_refusals
    assert "haute_activity refers to quote_details by more than one foreign key" in refusal
    assert (None, None, "refers") in kinds(comparison)


def replace_references(
    held: CatalogueTable, references: tuple[CatalogueReference, ...]
) -> CatalogueTable:
    from dataclasses import replace

    return replace(held, references=references)
