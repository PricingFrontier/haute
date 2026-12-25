"""The quote store's schema changes (specs/workbench): a plan from one structure of the store's
tables to a form's, by name, and the SQL Haute writes from it for the people who own a
database, from an earlier form or from none, which keeps what the form removed, notes what it
cannot make, and is one transaction."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from haute._quote_store import _migrate, offline_plan, open_book, render_sql, store_url
from haute._quote_store._providers import PROVIDERS
from haute._quote_store._review import review_plan
from haute._quote_store._rows import KEPT_KEY
from haute._quote_store._schema import structure
from haute._workbench_form import FormSpec, with_own_tables

PROJECT = "motor"
TEST = "test"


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


def column(name: str, type_: str = "str", **rest: Any) -> dict[str, Any]:
    return {"name": name, "type": type_, **rest}


def table(name: str, *columns: dict[str, Any], rows: str = "one") -> dict[str, Any]:
    """A schema table of inputs."""
    return {"name": name, "rows": rows, "inputs": list(columns)}


POLICY = table("policy", column("region"), column("value", "float"))


@pytest.fixture
def url(tmp_path: Path) -> str:
    return store_url(tmp_path / "store.sqlite")


def sql(url: str, query: str) -> list[tuple[Any, ...]]:
    with sqlite3.connect(url.removeprefix("sqlite:///")) as raw:
        return raw.execute(query).fetchall()


def run(url: str, *statements: str) -> None:
    with sqlite3.connect(url.removeprefix("sqlite:///")) as raw:
        raw.execute("PRAGMA foreign_keys=OFF")
        for statement in statements:
            raw.execute(statement)


def script_run(url: str, script: str) -> None:
    """*script* run on the file as its owners run it, one statement after another."""
    raw = sqlite3.connect(url.removeprefix("sqlite:///"))
    try:
        raw.executescript(script)
    finally:
        raw.close()


def columns(url: str, name: str) -> list[str]:
    return [row[1] for row in sql(url, f'PRAGMA table_info("{name}")')]


def quote(url: str, reference: str = "A-1", **policy: Any) -> None:
    """A quote's quote_details row and, given *policy*, its policy row, written as a report sees
    them."""
    run(
        url,
        "INSERT INTO quote_details (quote_reference, quote_option, stage, assignee, archived, "
        "created_date, created_by, modified_date, modified_by, quote_version, saved_at, saved_by) "
        f"VALUES ('{reference}', 1, 'draft', 'ana', 0, '2026-10-30', 'ana', '2026-10-30', 'ana', "
        "1, '2026-10-30 09:00:00', 'ana')",
    )
    if policy:
        names = ", ".join(policy)
        values = ", ".join(repr(value) for value in policy.values())
        run(
            url,
            f"INSERT INTO policy (quote_reference, quote_option, {names}) "
            f"VALUES ('{reference}', 1, {values})",
        )


def script(base: FormSpec | None, release: FormSpec, dialect: str = "sqlite") -> str:
    return render_sql(offline_plan(base, release), release, dialect)


# ── The plan ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("renamed", ["table", "column"])
def test_requested_counts_cover_table_and_column_renames(renamed: str) -> None:
    after = structure(form(POLICY))
    before = json.loads(json.dumps(after))
    policy = next(table for table in before["tables"] if table["name"] == "policy")
    if renamed == "table":
        policy["name"] = "previous_policy"
    else:
        region = next(column for column in policy["columns"] if column["name"] == "region")
        region["name"] = "previous_region"

    counts = dict.fromkeys(_migrate.wanted_counts(after, before), 7)
    made = _migrate.plan(after, before, counts)

    assert len(made.steps) == 1
    assert made.steps[0].kind == f"rename {renamed}"
    assert made.steps[0].quotes == 7
    assert counts == {("policy", None if renamed == "table" else "region"): 7}


@pytest.mark.parametrize("reuse_name", [False, True])
def test_a_renamed_index_uses_its_original_count_key(reuse_name: bool) -> None:
    before = structure(form(table("sites", column("site", "int", index="numbered"), rows="many")))
    after = structure(
        form(
            table(
                "sites",
                column("location_name", "int", index="numbered"),
                *([column("site", "int")] if reuse_name else []),
                rows="many",
            )
        )
    )

    counts = dict.fromkeys(_migrate.wanted_counts(after, before), 7)
    made = _migrate.plan(after, before, counts)

    assert counts == {("sites", "site"): 7}
    renamed = next(step for step in made.steps if step.kind == "rename column")
    assert (renamed.was, renamed.column, renamed.quotes) == ("site", "location_name", 7)
    assert [step.column for step in made.steps if step.kind == "add column"] == (
        ["site"] if reuse_name else []
    )


def test_a_plan_names_each_step_by_name_a_rename_one_kept_and_one_made() -> None:
    before = structure(form(POLICY, table("extras", column("notes"))))
    # region renamed area and seats added in policy, extras renamed additions, drivers new.
    after = structure(
        form(
            table("policy", column("area"), column("value", "float"), column("seats", "int")),
            table("additions", column("notes")),
            table("drivers", column("age", "int")),
        )
    )

    made = _migrate.plan(after, before, dict.fromkeys(_migrate.wanted_counts(after, before), 0))

    # A table or column is its name (READ-23): renamed, it is one the SQL keeps, values and
    # all, and one it makes.
    assert [(step.kind, step.table, step.column, step.was) for step in made.steps] == [
        ("add column", "policy", "area", None),
        ("add column", "policy", "seats", None),
        ("keep column", "policy", "region", None),
        ("create table", "additions", None, None),
        ("create table", "drivers", None, None),
        ("keep table", "extras", None, None),
    ]
    assert [(step.table_key, step.column_key) for step in made.steps] == [
        ("policy", "area"),
        ("policy", "seats"),
        ("policy", "region"),
        ("additions", None),
        ("drivers", None),
        ("extras", None),
    ]
    assert made.refusals == ()
    # The form's tables once it is carried out: nothing of what the form removed.
    assert made.recorded == after


# ── The SQL for a store ─────────────────────────────────────────────────


def test_the_sql_from_none_makes_every_table_and_the_activity(url: str) -> None:
    release = form(
        POLICY,
        table("vehicles", column("vehicle", "int", index="numbered"), column("reg"), rows="many"),
    )

    written = script(None, release)

    made = {"quote_details", "transaction_details", "policy", "vehicles", "haute_activity"}
    for name in made:
        assert f"CREATE TABLE {name}" in written
    # Run, its tables fit the release's form: keys and references are as the app's check reads.
    script_run(url, written)
    held = sql(url, "SELECT name FROM sqlite_master WHERE type = 'table'")
    assert {row[0] for row in held} == made
    open_book(url, release, environment=TEST, haute_version="1").close()


def test_the_sql_for_a_renamed_column_adds_it_and_keeps_the_old_with_its_values(url: str) -> None:
    base = form(table("policy", column("left"), column("right")))
    script_run(url, script(None, base))
    quote(url, left="L", right="R")
    # right renamed starboard, and a column added.
    release = form(table("policy", column("left"), column("starboard"), column("seats", "int")))

    written = script(base, release)

    # Nothing renamed, nothing dropped: the old column stays, its DROP commented out.
    assert "haute_tmp_" not in written
    assert [
        line for line in written.splitlines() if "DROP" in line and not line.startswith("--")
    ] == []
    assert '-- ALTER TABLE policy DROP COLUMN "right";' in written
    script_run(url, written)
    assert columns(url, "policy")[2:] == ["left", "right", "starboard", "seats"]
    assert sql(url, 'SELECT "left", "right", starboard, seats FROM policy') == [
        ("L", "R", None, None)
    ]
    open_book(url, release, environment=TEST, haute_version="1").close()


def test_a_retype_is_the_engines_alter_in_place_with_its_note() -> None:
    retyped = form(table("policy", column("region"), column("value", "int")))

    postgresql = script(form(POLICY), retyped, "postgresql")
    assert "-- policy.value changes from DOUBLE PRECISION to BIGINT" in postgresql
    converted = "ALTER TABLE policy ALTER COLUMN value TYPE BIGINT USING CAST(value AS BIGINT)"
    back = "WHERE CAST(CAST(value AS BIGINT) AS DOUBLE PRECISION) <> value"
    # The table is held from the check to the change, so no value is saved between them.
    held = "LOCK TABLE policy IN ACCESS EXCLUSIVE MODE"
    assert 0 < postgresql.index(held) < postgresql.index(back) < postgresql.index(converted)

    sqlserver = script(form(POLICY), retyped, "mssql")
    assert "-- policy.value changes from FLOAT(53) to BIGINT" in sqlserver
    assert "ALTER TABLE policy ALTER COLUMN value BIGINT NULL" in sqlserver
    back = "policy WITH (TABLOCKX) WHERE CAST(CAST(value AS BIGINT) AS FLOAT(53)) <> value"
    assert 0 < sqlserver.index(back) < sqlserver.index("ALTER COLUMN")

    # SQLite cannot change a column's type: the note says what to do, and no statement tries.
    sqlite = script(form(POLICY), retyped)
    assert "which SQLite cannot do\n-- in place" in sqlite
    assert "ALTER COLUMN" not in sqlite


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql", "mssql"])
@pytest.mark.parametrize(
    ("was", "to"),
    [each for kind in ("int", "float", "bool") for each in ((kind, "date"), ("date", kind))],
)
def test_a_type_change_no_database_makes_is_a_note_and_a_change_made_by_hand(
    was: str, to: str, dialect: str
) -> None:
    before = form(table("policy", column("region"), column("value", was)))
    after = form(table("policy", column("region"), column("value", to), column("extra")))
    planned = _migrate.plan(structure(after), structure(before))

    written = render_sql(planned, after, dialect, additions_only=True)

    assert "which no database converts: change the type back" in written.replace("\n-- ", " ")
    # The rest of the script runs: the column added beside it is, and nothing tries the change.
    assert "ALTER COLUMN" not in written and "extra" in written
    provider = PROVIDERS["sqlserver" if dialect == "mssql" else dialect]
    changes = review_plan(planned, after, provider, additions_only=True)
    [change] = [each for each in changes if each.kind == "retype column"]
    assert change.disposition == "manual" and "give the field a new name" in change.description


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql", "mssql"])
def test_additions_only_sql_keeps_old_columns_and_keys_and_converts_types(dialect: str) -> None:
    base = form(
        table("policy", column("region"), column("value", "float"), column("legacy")),
        table("sites", column("site", "int", index="numbered"), rows="many"),
    )
    proposed = form(
        table("policy", column("area"), column("value", "int"), column("extra")),
        table("sites", column("location", "int", index="numbered"), rows="many"),
    )
    # Explicitly paired ordinary rename, alongside the index's role-based pairing.
    before = structure(base)
    policy = next(table for table in before["tables"] if table["name"] == "policy")
    next(column for column in policy["columns"] if column["name"] == "region")["key"] = "area"
    planned = _migrate.plan(structure(proposed), before)

    written = render_sql(planned, proposed, dialect, additions_only=True)

    assert "RENAME" not in written and "sp_rename" not in written
    assert "DROP " not in written
    assert "UPDATE " not in written and "INSERT " not in written
    assert "policy" in written and "area" in written and "extra" in written
    assert "sites" in written and "location" in written
    assert "manually" in written
    # value, kept under its name, is converted in place where the engine can; SQLite cannot.
    converted = {
        "sqlite": "which SQLite cannot do\n-- in place",
        "postgresql": "ALTER COLUMN value TYPE BIGINT USING CAST(value AS BIGINT)",
        "mssql": "ALTER TABLE policy ALTER COLUMN value BIGINT NULL",
    }
    assert converted[dialect] in written
    assert ("ALTER COLUMN" in written) is (dialect != "sqlite")
    provider = PROVIDERS["sqlserver" if dialect == "mssql" else dialect]
    review = review_plan(planned, proposed, provider, additions_only=True)
    manual = {change.column for change in review if change.disposition == "manual"}
    assert manual == {"area", "location"} | ({"value"} if dialect == "sqlite" else set())
    if dialect == "sqlite":
        with sqlite3.connect(":memory:") as raw:
            raw.executescript(script(None, base))
            raw.execute("INSERT INTO policy VALUES ('Q1', 1, 'CA', 12.5, 'keep')")
            raw.execute("INSERT INTO sites VALUES ('Q1', 1, 7)")
            raw.commit()
            raw.executescript(written)
            assert raw.execute(
                "SELECT region, area, value, legacy, extra FROM policy"
            ).fetchone() == ("CA", None, 12.5, "keep", None)
            assert raw.execute("SELECT site, location FROM sites").fetchone() == (7, None)
            columns = {row[1]: row for row in raw.execute("PRAGMA table_info(sites)")}
            assert columns["site"][5] == 3 and columns["location"][5] == 0


@pytest.mark.parametrize("provider_name", ["postgresql", "sqlserver"])
def test_additions_only_sql_omits_invalid_names_but_keeps_valid_additions(
    provider_name: str,
) -> None:
    provider = PROVIDERS[provider_name]
    long_name = "field_" + "x" * 128
    base = form(POLICY)
    proposed = form(
        table("policy", *POLICY["inputs"], column(long_name), column("valid_addition")),
        table(long_name, column("value")),
        table("invalid_table", column(long_name)),
        table("valid_table", column("value")),
    )
    planned = _migrate.plan(structure(proposed), structure(base), provider=provider)

    written = render_sql(planned, proposed, provider.dialect, additions_only=True)

    executable = "\n".join(line for line in written.splitlines() if not line.startswith("--"))
    assert long_name not in executable
    assert "invalid_table" not in executable
    addition = "ADD COLUMN" if provider_name == "postgresql" else "ADD"
    assert f"ALTER TABLE policy {addition} valid_addition" in executable
    assert "CREATE TABLE valid_table" in executable
    assert any(long_name in line for line in written.splitlines() if line.startswith("--"))
    review = review_plan(planned, proposed, provider, additions_only=True)
    assert {(change.table, change.column) for change in review if change.disposition == "sql"} == {
        ("policy", "valid_addition"),
        ("valid_table", None),
    }


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql", "mssql"])
def test_additions_only_sql_adds_a_renamed_and_retyped_column_at_its_new_type(
    dialect: str,
) -> None:
    base = form(table("policy", column("region"), column("value", "float")))
    proposed = form(table("policy", column("region"), column("amount", "int")))
    before = structure(base)
    policy = next(table for table in before["tables"] if table["name"] == "policy")
    next(column for column in policy["columns"] if column["name"] == "value")["key"] = "amount"
    planned = _migrate.plan(structure(proposed), before)
    assert {"rename column", "retype column"} <= {step.kind for step in planned.steps}

    written = render_sql(planned, proposed, dialect, additions_only=True)

    # The new name is added at its new type; the old column is neither converted nor noted.
    assert "amount BIGINT" in written
    assert "ALTER COLUMN" not in written and "changes from" not in written
    provider = PROVIDERS["sqlserver" if dialect == "mssql" else dialect]
    review = review_plan(planned, proposed, provider, additions_only=True)
    assert [change.kind for change in review if change.column == "amount"] == ["rename column"]


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql", "mssql"])
def test_additions_only_sql_leaves_case_only_names_manual(dialect: str) -> None:
    base = form(table("policy", column("region")))
    proposed = form(table("policy", column("Region")))
    before = structure(base)
    policy = next(table for table in before["tables"] if table["name"] == "policy")
    next(column for column in policy["columns"] if column["name"] == "region")["key"] = "Region"
    planned = _migrate.plan(structure(proposed), before)

    written = render_sql(planned, proposed, dialect, additions_only=True)

    assert "Not added: policy.Region already exists" in written
    assert "ALTER TABLE" not in written and "sp_rename" not in written
    assert "CREATE TABLE" not in written


def test_additions_only_sql_creates_a_renamed_table_once_and_keeps_the_old(url: str) -> None:
    base = form(table("policy", column("region")))
    proposed = form(table("cover", column("region"), column("added")))
    before = structure(base)
    next(table for table in before["tables"] if table["name"] == "policy")["key"] = "cover"
    planned = _migrate.plan(structure(proposed), before)
    script_run(url, script(None, base))
    quote(url, region="CA")

    written = render_sql(planned, proposed, "sqlite", additions_only=True)
    script_run(url, written)

    assert sql(url, "SELECT region FROM policy") == [("CA",)]
    assert sql(url, "SELECT region, added FROM cover") == []
    assert written.count("CREATE TABLE cover") == 1
    assert "ALTER TABLE" not in written and "RENAME" not in written


@pytest.mark.parametrize("index_name", ["site", "location_name"])
def test_an_index_retyped_is_a_note_and_a_change_of_its_kind_no_step(index_name: str) -> None:
    numbered = form(
        table(
            "sites", column("site", "int", index="numbered"), column("value", "float"), rows="many"
        )
    )
    # Retyped, the index changes the key its rows are held by: a note, never an ALTER.
    retyped = form(
        table(
            "sites",
            column(index_name, "str", index="numbered"),
            column("value", "float"),
            rows="many",
        )
    )
    for dialect in ("postgresql", "mssql", "sqlite"):
        written = script(numbered, retyped, dialect)
        assert (
            f"-- sites has its index {index_name} change from an Integer to Text,\n"
            "-- which changes the key its rows are held by" in written
        )
        assert "ALTER COLUMN" not in written
        if index_name != "site":
            assert "location_name" in written and "haute_tmp_" in written
    # Typed instead of numbered: the key column and its SQL type stay, so nothing to write.
    typed = form(
        table("sites", column("site", "int", index="typed"), column("value", "float"), rows="many")
    )
    assert offline_plan(numbered, typed).steps == ()


def test_a_removed_table_or_column_is_a_drop_left_commented_out() -> None:
    base = form(POLICY, table("extras", column("notes")))

    written = script(base, form(table("policy", column("region"))), "postgresql")

    assert "-- The form does not have extras; drop it once nothing reads it:" in written
    assert "-- DROP TABLE extras;" in written
    assert "-- ALTER TABLE policy DROP COLUMN value;" in written
    assert [
        line for line in written.splitlines() if "DROP" in line and not line.startswith("--")
    ] == []


def test_a_refusal_naming_a_name_of_many_lines_stays_a_comment() -> None:
    hostile = "a\nDELETE FROM policy;\n--"
    base = form(table("policy", column(hostile)))
    # Renamed in its case alone: a new column taking the removed one's name, refused.
    release = form(table("policy", column(hostile.upper())))

    written = script(base, release, "postgresql")

    assert "-- Not written: the new column policy.A" in written
    assert "-- DELETE FROM POLICY;" in written
    assert "DELETE FROM POLICY;" not in [line.strip() for line in written.splitlines()]


def test_what_the_sql_cannot_make_is_a_note() -> None:
    base = form(
        POLICY,
        table("vehicles", column("vehicle", "int", index="numbered"), column("reg"), rows="many"),
    )

    # A table whose rows change is noted, never made again; a new column taking the name of
    # one the form removes, whatever its case, is not written, its refusal noted.
    release = form(
        table("policy", column("region"), column("Value", "float")),
        table("vehicles", column("reg"), rows="one"),
    )
    written = script(base, release, "postgresql")

    assert written.startswith(
        "-- Not written: the new column policy.Value takes the name of a column the form removes"
    )
    assert (
        "-- vehicles changes from a table of many rows per quote to a table of one row per "
        "quote,\n" in written
    )
    assert "CREATE TABLE vehicles" not in written


def test_the_sql_is_one_transaction_with_every_value_written_in(url: str) -> None:
    script_run(url, script(None, form(POLICY)))
    quote(url, region="north", value=1.5)
    renamed = form(table("policy", column("area"), column("value", "float")))
    written = script(form(POLICY), renamed)

    assert "-- Run with sqlite3 -bail" in written.split("BEGIN;")[0]
    assert "BEGIN;" in written and written.rstrip().endswith("COMMIT;")
    assert "?" not in written and "%(" not in written

    # A statement failing before the COMMIT leaves every step undone.
    failing = written.replace("COMMIT;", "SELECT * FROM haute_no_such_table;\nCOMMIT;")
    with pytest.raises(sqlite3.OperationalError, match="haute_no_such_table"):
        script_run(url, failing)
    assert columns(url, "policy") == ["quote_reference", "quote_option", "region", "value"]

    # Run whole, the tables fit the release: the app opens them, the quote's values kept, the
    # renamed column's under its old name.
    script_run(url, written)
    assert sql(url, "SELECT region, area FROM policy") == [("north", None)]
    with open_book(url, renamed, environment=TEST, haute_version="1") as book:
        row = book.read("A-1", 1).values["policy"][0]
        assert row["value"] == "1.5"
        assert json.loads(row[KEPT_KEY]) == {"region": "north"}


def test_a_form_the_tables_already_fit_says_only_what_two_forms_cannot_show() -> None:
    # Both forms hold quote_details as this Haute makes it, so neither shows a column a new
    # version added: a database made from an older one is compared for it.
    assert (
        script(form(POLICY), form(POLICY))
        == f"-- Not changed here: {_migrate.HAUTE_COLUMNS_NOTE}.\n"
    )
    assert _migrate.HAUTE_COLUMNS_NOTE not in script(None, form(POLICY))


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql", "mssql"])
def test_the_same_plan_writes_the_same_sql(dialect: str) -> None:
    # quote_details holds two indexes and haute_activity one: each rendering makes them
    # afresh, so a set's order would give either order of quote_details' two.
    release = form(POLICY)
    written = {render_sql(offline_plan(None, release), release, dialect) for _ in range(20)}

    assert len(written) == 1
    # Each table's indexes in their names' order.
    details = [
        line.split(" ON ")[0]
        for line in next(iter(written)).splitlines()
        if line.startswith("CREATE INDEX") and " quote_details " in line
    ]
    assert len(details) == 2 and details == sorted(details)


# -- The quote's reference has one name in every table, whatever else the plan does to it --

INDEX = {"name": "row_number", "type": "int", "index": "numbered"}
COVER = table("cover", column("peril"))
VEHICLES = table("vehicles", INDEX, column("reg", "int"), rows="many")
#: Every table a database made from ``_before()`` holds the reference in, by its name there.
HOLDING = (
    "quote_details",
    "transaction_details",
    "policy",
    "cover",
    "vehicles",
    "haute_activity",
)


def _before(*more: dict[str, Any]) -> dict[str, Any]:
    return structure(form(POLICY, COVER, VEHICLES, *more))


def _renamed(*tables: dict[str, Any]) -> dict[str, Any]:
    """The structure of a form of *tables* whose quote's reference is ``policy_number``."""
    from tests.test_quote_store_compare import renamed_reference

    return structure(renamed_reference(form(*tables), "policy_number"))


def _reshaped() -> tuple[dict[str, Any], dict[str, Any]]:
    return _before(), _renamed(
        POLICY, table("cover", INDEX, column("peril"), rows="many"), VEHICLES
    )


def _details_reshaped() -> tuple[dict[str, Any], dict[str, Any]]:
    recorded = _before()
    for held in recorded["tables"]:
        if held["key"] == "quote_details":
            held["rows"] = "many"
    return recorded, _renamed(POLICY, COVER, VEHICLES)


def _renamed_onto_a_removed_table() -> tuple[dict[str, Any], dict[str, Any]]:
    wanted = _renamed(POLICY, table("extras", column("peril")), VEHICLES)
    for held in wanted["tables"]:
        if held["name"] == "extras":
            # Paired with cover, as the analyst pairs a table's rename.
            held["key"] = "cover"
    return _before(table("extras", column("note"))), wanted


def _index_renamed_onto_a_column() -> tuple[dict[str, Any], dict[str, Any]]:
    swapped = table("vehicles", {**INDEX, "name": "reg"}, column("row_number", "int"), rows="many")
    return _before(), _renamed(POLICY, COVER, swapped)


@pytest.mark.parametrize(
    ("made", "kept", "refused"),
    [
        (_reshaped, (), None),
        (_details_reshaped, (), "quote_details takes no change of its rows"),
        (_renamed_onto_a_removed_table, ("extras",), "the table cover, renamed extras, takes"),
        (_index_renamed_onto_a_column, (), "the index of vehicles, row_number, renamed reg"),
    ],
    ids=[
        "a-reshape",
        "quote-details-rows-refused",
        "a-rename-onto-a-removed-tables-name",
        "an-index-renamed-onto-a-column",
    ],
)
def test_a_table_whose_columns_the_plan_does_not_plan_still_has_the_reference_renamed(
    made: Any, kept: tuple[str, ...], refused: str | None
) -> None:
    """A reshape is only a note, and a table refused whole changes nothing else: the
    reference is still renamed in place there, in the table under its name in the database,
    or the tables would not refer to their quote by one name."""
    recorded, wanted = made()
    # Counted as Compare counts: every table and column a plan says the quotes of.
    counts = {key: 1 for key in _migrate.wanted_counts(wanted, recorded)}

    for planned in (_migrate.plan(wanted, recorded), _migrate.plan(wanted, recorded, counts)):
        assert planned.reference_refusals == ()
        assert {
            step.table: step.was for step in planned.steps if step.kind == "rename reference"
        } == {name: "quote_reference" for name in (*HOLDING, *kept)}
        if refused is not None:
            assert any(refused in refusal for refusal in planned.refusals), planned.refusals


def test_a_counted_reshape_that_keeps_the_reference_asks_no_count_of_it() -> None:
    """Counts follow ``wanted_counts``, which counts no reference that keeps its name."""
    recorded = _before()
    wanted = structure(form(POLICY, table("cover", INDEX, column("peril"), rows="many"), VEHICLES))
    counts = {key: 1 for key in _migrate.wanted_counts(wanted, recorded)}

    planned = _migrate.plan(wanted, recorded, counts)

    assert not any(step.kind == "rename reference" for step in planned.steps)
    assert [step.kind for step in planned.steps if step.table == "cover"] == ["reshape table"]


def test_a_column_under_the_new_name_in_a_reshaped_table_refuses_the_rename_everywhere() -> None:
    recorded = _before(table("cover_extra", column("peril")))
    for held in recorded["tables"]:
        if held["key"] == "cover":
            held["columns"].append({"key": "policy_number", "name": "policy_number", "type": "str"})
    wanted = _renamed(
        POLICY,
        table("cover", INDEX, column("peril"), rows="many"),
        VEHICLES,
        table("cover_extra", column("peril")),
    )

    planned = _migrate.plan(wanted, recorded)

    assert not any(step.kind == "rename reference" for step in planned.steps)
    [refusal] = planned.reference_refusals
    assert "cover's column policy_number" in refusal
    assert "renamed in no table" in refusal
