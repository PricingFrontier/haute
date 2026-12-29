"""The SQL Haute writes for the people who own a quote store's database to change its tables
with (specs/workbench): a plan from one structure of the store's tables to a form's, by stable
id, and the SQL that carries it out.

A plan (:func:`plan`) is made from what the database holds, as an earlier form's structure
(:func:`offline_plan`) or as its own catalogue read into one (:mod:`._compare`), or from none,
for a database that holds no store yet. It keeps what the form removed, which its SQL drops
only in a comment, makes each change of a type or rows a step its SQL notes, and refuses
a table or column taking a removed one's name. Given the quotes holding values in each table
and column (from a database's catalogue), each note on one says how many. :func:`render_sql`
writes it for an engine, one transaction holding nothing of Haute's beyond the tables, for the
people who own the database to read, change and run. Nothing here connects to a database.

Every step runs in the store's SQL schema, the connection's default when it names none. A plan
for a server's engine refuses a name longer than that engine keeps whole. A column changes its
type in place, the engine converting its values.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import textwrap
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Literal

from alembic.ddl.impl import DefaultImpl
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Column, MetaData, Table
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeEngine

from haute._quote_store._providers import PROVIDERS, Provider, name_problems
from haute._quote_store._schema import (
    ACTIVITY_TABLE,
    StoreSchema,
    column_type,
    store_schema,
    structure,
)
from haute._workbench_form import QUOTE_DETAILS_NAME, QUOTE_OPTION, FormSpec

StepKind = Literal[
    "create table",
    "add column",
    "rename table",
    "rename column",
    "keep table",
    "keep column",
    "retype column",
    "reshape table",
    "rename key",
    "rekey table",
    "rename reference",
]
#: A table's or a column's count, keyed by the table's id and the column's, None for the table.
Key = tuple[str, str | None]
#: The SQL dialect each provider's script is written in.
PROVIDER_DIALECTS: Mapping[str, str] = {name: each.dialect for name, each in PROVIDERS.items()}
#: How a script's notes name a table's rows.
_ROWS: Mapping[str, str] = {"one": "one row per quote", "many": "many rows per quote"}
#: How each dialect's script opens and closes the one transaction that holds all of it.
#: SQL Server rolls back at an error that ends the batch (XACT_ABORT), and its TRY ... CATCH
#: at one a procedure raises and goes on from, as sp_rename does, raising it again;
#: PostgreSQL turns the COMMIT of a failed transaction into a rollback; and SQLite's shell
#: stops before the COMMIT with -bail.
_SCRIPT_TRANSACTIONS: Mapping[str, tuple[str, str]] = {
    "mssql": (
        "SET XACT_ABORT ON;\nBEGIN TRANSACTION;\nBEGIN TRY\n\n",
        "COMMIT TRANSACTION;\nEND TRY\nBEGIN CATCH\n"
        "    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;\n    THROW;\nEND CATCH;\n",
    ),
    "postgresql": ("BEGIN;\n\n", "COMMIT;\n"),
    "sqlite": (
        "-- Run with sqlite3 -bail, which stops at a failing statement before the COMMIT.\n"
        "BEGIN;\n\n",
        "COMMIT;\n",
    ),
}


@dataclass(frozen=True, slots=True)
class Step:
    """One change a plan makes, or one thing it keeps: its kind, the table and column it
    concerns by their names after it and by the keys they are planned by (the form's name, or
    ``database:`` and the database's for one the form does not have), the name each had
    before when renamed or when an index's type changes,
    and how many quotes hold values in what it concerns (None when not counted)."""

    kind: StepKind
    table: str
    table_key: str
    column: str | None = None
    column_key: str | None = None
    was: str | None = None
    quotes: int | None = None


@dataclass(frozen=True, slots=True)
class Plan:
    """A plan's steps and refusals, the structure the tables have once it is carried out, the
    structure it was made from (None for a database holding no store), whether it makes
    ``haute_activity``, which a database holding no store lacks, and the notes its SQL heads
    with: the ways the tables differ that no statement of it changes. Each refusal of a
    many-row table's index rename is also in ``index_refusals`` by the table's key, which an
    export moving that table's key to its index answers (``rekey table``). Each refusal of
    the quote's reference's rename is also in ``reference_refusals``: the reference has one
    name in every table, so while any stands the plan renames it in none and makes no
    table, which would refer to it under its new name. ``reference_note`` is what a script
    that renames the reference says beside the rename, beyond what every such script says."""

    steps: tuple[Step, ...]
    refusals: tuple[str, ...]
    recorded: dict[str, Any] = field(repr=False)
    before: dict[str, Any] | None = field(default=None, repr=False)
    activity: bool = False
    notes: tuple[str, ...] = ()
    index_refusals: tuple[tuple[str, str], ...] = ()
    reference_refusals: tuple[str, ...] = ()
    reference_note: str | None = None


def _named(key: str) -> str:
    """A temporary name for a rename's first phase, so a swap and a change of case work."""
    return f"haute_tmp_{hashlib.sha1(key.encode('utf-8')).hexdigest()[:12]}"


def _by_key(items: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {item["key"]: item for item in items}


def _count(counts: Mapping[Key, int] | None, key: Key) -> int | None:
    """The quotes holding values in what *key* names, None when nothing was counted. A count
    a counted plan needs and was not given is a fault, never taken for none."""
    if counts is None:
        return None
    if key not in counts:
        raise KeyError(f"The plan was given no count of {key}: counts follow wanted_counts.")
    return counts[key]


def wanted_counts(form: Mapping[str, Any], recorded: Mapping[str, Any]) -> set[Key]:
    """The tables and columns of *recorded* a plan to *form* says the quotes of: those the
    form removed or renamed, and those whose type or rows it changed."""
    new = _by_key(form["tables"])
    wanted: set[Key] = set()
    for table in recorded["tables"]:
        after = new.get(table["key"])
        if after is None:
            # A table removed is counted whole.
            wanted.add((table["key"], None))
            continue
        if table["rows"] != after["rows"] or table["name"] != after["name"]:
            wanted.add((table["key"], None))
        columns = _by_key(after["columns"])
        index = next((column for column in after["columns"] if column.get("index")), None)
        reference = next((column for column in after["columns"] if column.get("reference")), None)
        for column in table["columns"]:
            # The index and the quote's reference are each the form's by what they are.
            changed = (
                index
                if column.get("index") and index is not None
                else reference
                if column.get("reference") and reference is not None
                else columns.get(column["key"])
            )
            if (
                changed is None
                or changed["type"] != column["type"]
                or changed["name"] != column["name"]
            ):
                wanted.add((table["key"], column["key"]))
    return wanted


def plan(
    form: Mapping[str, Any],
    recorded: Mapping[str, Any] | None,
    counts: Mapping[Key, int] | None = None,
    *,
    provider: Provider | None = None,
    reference_refusals: Sequence[str] = (),
) -> Plan:
    """The plan bringing a database whose tables have the structure *recorded* (None for one
    holding no store) to the structure of *form*, by key, given the *counts* of quotes
    holding values in each table and column :func:`wanted_counts` names (None when nothing
    was counted), on *provider*'s engine, which refuses a name longer than it keeps whole.
    *reference_refusals* are what its maker already found refuses the quote's reference's
    rename (a table whose name for it cannot be told), beside those the plan finds itself.
    Reads nothing else."""
    made = _plan(form, recorded, counts, reference_refusals)
    names = [
        name
        for table in form["tables"]
        for name in (table["name"], *(column["name"] for column in table["columns"]))
    ]
    problems = [] if provider is None else name_problems(provider, names)
    return replace(made, refusals=(*problems, *made.refusals)) if problems else made


def _plan(
    form: Mapping[str, Any],
    recorded: Mapping[str, Any] | None,
    counts: Mapping[Key, int] | None,
    given_refusals: Sequence[str] = (),
) -> Plan:
    after = json.loads(json.dumps(form))
    if recorded is None:
        created = tuple(
            Step("create table", table["name"], table["key"]) for table in form["tables"]
        )
        return Plan(created, (), after, activity=True)
    steps: list[Step] = []
    refusals: list[str] = []
    index_refusals: list[tuple[str, str]] = []
    # What refuses the reference's rename: each is a refusal of the plan too.
    reference_refusals: list[str] = list(given_refusals)
    refusals.extend(given_refusals)
    # The name the form gives the quote's reference, which every table it holds leads with.
    reference: str | None = form.get("reference")
    old = _by_key(recorded["tables"])
    new = _by_key(form["tables"])
    recorded_after: list[dict[str, Any]] = []
    # The tables whose quote's reference their column planning reached (renamed, refused or
    # already so named), by key; every other table both structures hold is renamed after.
    reached: set[str] = set()
    # The names the removed tables still hold, since the SQL drops none: no table of the form
    # may take one, made or renamed.
    removed_names = {
        table["name"].casefold() for table in recorded["tables"] if table["key"] not in new
    }

    for table in form["tables"]:
        before = old.get(table["key"])
        if before is None:
            if table["name"].casefold() in removed_names:
                refusals.append(
                    f"the new table {table['name']} takes the name of a table the form removes, "
                    "which the SQL keeps: rename one, or drop the removed table first"
                )
                continue
            steps.append(Step("create table", table["name"], table["key"]))
            recorded_after.append(table)
            continue
        if before["rows"] != table["rows"]:
            # A table of other rows: a step the SQL notes, whatever it holds.
            quotes = _count(counts, (table["key"], None))
            if table["key"] == QUOTE_DETAILS_NAME:
                refusals.append("quote_details takes no change of its rows")
                recorded_after.append(before)
            else:
                steps.append(
                    Step(
                        "reshape table",
                        table["name"],
                        table["key"],
                        was=before["name"],
                        quotes=quotes,
                    )
                )
                recorded_after.append(table)
            continue
        if before["name"] != table["name"] and table["name"].casefold() in removed_names:
            refusals.append(
                f"the table {before['name']}, renamed {table['name']}, takes the name of a table "
                "the form removes, which the SQL keeps: rename one, or drop the removed table "
                "first"
            )
            recorded_after.append(before)
            continue
        if before["name"] != table["name"]:
            steps.append(
                Step(
                    "rename table",
                    table["name"],
                    table["key"],
                    was=before["name"],
                    quotes=_count(counts, (table["key"], None)),
                )
            )
        columns_after = _plan_columns(
            table, before, counts, steps, refusals, index_refusals, reference_refusals, reached
        )
        recorded_after.append({**table, "columns": columns_after})

    for table in recorded["tables"]:
        if table["key"] in new:
            continue
        quotes = _count(counts, (table["key"], None))
        steps.append(Step("keep table", table["name"], table["key"], quotes=quotes))
        # A table the form no longer holds is still the store's: it refers to its quote by
        # the reference, so it is renamed there too, and Compare goes on finding it.
        if reference is not None:
            _rename_reference_in(
                table["name"],
                table["key"],
                table["columns"],
                reference,
                steps,
                refusals,
                reference_refusals,
            )
    # The reference has one name in every table, whatever else the plan does to one: a table
    # whose columns it did not plan (a reshape, which only a note changes, or a table refused
    # whole) has it renamed in place as a kept table has, under the name the database holds
    # the table by when the columns are renamed.
    renamed_tables = {step.table_key for step in steps if step.kind == "rename table"}
    for table in form["tables"]:
        before = old.get(table["key"])
        if reference is None or before is None or table["key"] in reached:
            continue
        held = next((column for column in before["columns"] if column.get("reference")), None)
        if held is None or held["name"] == reference:
            # Nothing to rename, so nothing to count: ``wanted_counts`` asks for none.
            continue
        _rename_reference_in(
            table["name"] if table["key"] in renamed_tables else before["name"],
            table["key"],
            before["columns"],
            reference,
            steps,
            refusals,
            reference_refusals,
            quotes=_count(counts, (table["key"], held["key"])),
        )
    # Haute's activity holds the reference too, under the name the store it was read from
    # gives it: an earlier form's, or the database's own.
    activity = recorded.get("reference")
    if reference is not None and activity is not None and activity != reference:
        steps.append(
            Step(
                "rename reference",
                ACTIVITY_TABLE,
                ACTIVITY_TABLE,
                reference,
                "reference",
                was=activity,
            )
        )
    if reference_refusals:
        # One name in every table: refused in one, it is renamed in none.
        steps = [step for step in steps if step.kind != "rename reference"]
    return Plan(
        tuple(steps),
        tuple(refusals),
        {**after, "tables": recorded_after},
        before=dict(recorded),
        index_refusals=tuple(index_refusals),
        reference_refusals=tuple(reference_refusals),
    )


def _rename_reference_in(
    name: str,
    key: str,
    columns: Sequence[Mapping[str, Any]],
    reference: str,
    steps: list[Step],
    refusals: list[str],
    reference_refusals: list[str],
    *,
    quotes: int | None = None,
) -> None:
    """The quote's reference renamed *reference* in place in the table the database holds as
    *name*, of *columns*, whose other columns this plan does not change: a step when another
    name holds it, a refusal in *refusals* and *reference_refusals* when another of its
    columns holds the new name, nothing when it is already so named or holds no reference."""
    held = next((column for column in columns if column.get("reference")), None)
    if held is None or held["name"] == reference:
        return
    refused = _reference_taken(name, columns, held, reference)
    if refused is not None:
        refusals.append(refused)
        reference_refusals.append(refused)
        return
    steps.append(
        Step("rename reference", name, key, reference, held["key"], was=held["name"], quotes=quotes)
    )


def _reference_taken(
    table: str, columns: Sequence[Mapping[str, Any]], held: Mapping[str, Any], reference: str
) -> str | None:
    """Why the quote's reference, which *table* holds as *held*, cannot be renamed
    *reference* there, None when it can: another of its *columns* holds that name, whatever
    its case, and the SQL drops no column."""
    taken = next(
        (
            column
            for column in columns
            if column is not held and column["name"].casefold() == reference.casefold()
        ),
        None,
    )
    if taken is None:
        return None
    return (
        f"the quote's reference, {held['name']}, renamed {reference}, takes the name of "
        f"{table}'s column {taken['name']}, which the SQL keeps: rename that column to a name "
        "of its own first, or drop it; the reference is renamed in no table until then"
    )


def _plan_columns(
    table: dict[str, Any],
    before: dict[str, Any],
    counts: Mapping[Key, int] | None,
    steps: list[Step],
    refusals: list[str],
    index_refusals: list[tuple[str, str]],
    reference_refusals: list[str],
    reached: set[str],
) -> list[dict[str, Any]]:
    """The steps of one table both structures hold, column by column; the columns it holds
    after them. A refusal of the index's rename is also kept in *index_refusals* by the
    table's key, and one of the quote's reference's in *reference_refusals*. The table's key
    joins *reached* once its reference is planned here: a table it does not join (its
    index's rename refused) has the reference renamed by :func:`_plan`."""
    old = _by_key(before["columns"])
    new = _by_key(table["columns"])
    # A many-row table's index is paired by what it is, before any column is matched by its
    # name: renamed, it is the earlier index under its new name, a rename keeping its values
    # and the table's key, never a column added beside the one that keys the table, and the
    # earlier index's name is free for a column of the form's own. Its new name taken by
    # another of the earlier columns, as a swap of two names makes it, is refused with every
    # change of the table: whose values each name should hold is not the SQL's to guess, and
    # matching the rest by name would retype the columns the swap moved.
    index = next((column for column in table["columns"] if column.get("index")), None)
    earlier = next((column for column in before["columns"] if column.get("index")), None)
    if index is not None and earlier is not None and index["key"] != earlier["key"]:
        taken = old.get(index["key"])
        if taken is not None:
            refused = (
                f"the index of {table['name']}, {earlier['name']}, renamed {index['name']}, takes "
                f"the name of its column {taken['name']}: rename that column to a name of its "
                "own first, or drop it; nothing else of the table changes until then"
            )
            refusals.append(refused)
            index_refusals.append((table["key"], refused))
            return list(before["columns"])
        paired = {**earlier, "key": index["key"]}
        old = {key: column for key, column in old.items() if column is not earlier}
        old[index["key"]] = paired
        before = {
            **before,
            "columns": [paired if column is earlier else column for column in before["columns"]],
        }
    # The quote's reference is paired by what it is too: the earlier structure's reference,
    # under whatever name, is this one's, renamed in place with its values and the keys.
    reached.add(table["key"])
    named = next((column for column in table["columns"] if column.get("reference")), None)
    held = next((column for column in before["columns"] if column.get("reference")), None)
    if named is not None and held is not None and named["key"] != held["key"]:
        refused_reference = _reference_taken(table["name"], before["columns"], held, named["name"])
        if refused_reference is not None:
            refusals.append(refused_reference)
            reference_refusals.append(refused_reference)
            return list(before["columns"])
        paired_reference = {**held, "key": named["key"]}
        old = {key: column for key, column in old.items() if column is not held}
        old[named["key"]] = paired_reference
        before = {
            **before,
            "columns": [
                paired_reference if column is held else column for column in before["columns"]
            ],
        }
    # The names this table's removed columns still hold, since the SQL drops none: no column of
    # the form may take one, added or renamed.
    removed_names = {
        column["name"].casefold() for column in before["columns"] if column["key"] not in new
    }
    # The names columns keep when their rename is refused, which no column may be added
    # under either.
    staying = {
        old[column["key"]]["name"].casefold()
        for column in table["columns"]
        if column["key"] in old
        and old[column["key"]]["name"] != column["name"]
        and column["name"].casefold() in removed_names
    }
    after: list[dict[str, Any]] = []
    name = table["name"]
    for column in table["columns"]:
        was = old.get(column["key"])
        # Pairing by role changes a column's plan key, the index's and the reference's alike,
        # but counts still describe the earlier structure.
        key: Key = (
            table["key"],
            earlier["key"]
            if column is index and earlier is not None
            else held["key"]
            if column is named and held is not None
            else column["key"],
        )
        if was is None:
            if column["name"].casefold() in removed_names:
                refusals.append(
                    f"the new column {name}.{column['name']} takes the name of a column the form "
                    "removes, which the SQL keeps: rename one, or drop the removed column first"
                )
                continue
            if column["name"].casefold() in staying:
                refusals.append(
                    f"the new column {name}.{column['name']} takes the name of a column whose "
                    "rename is refused, which keeps it: resolve that rename first"
                )
                continue
            steps.append(Step("add column", name, table["key"], column["name"], column["key"]))
            after.append(column)
            continue
        if was["name"] != column["name"] and column["name"].casefold() in removed_names:
            refused = (
                f"the column {name}.{was['name']}, renamed {column['name']}, takes the name of a "
                "column the form removes, which the SQL keeps: rename one, or drop the removed "
                "column first"
            )
            if column.get("reference"):
                # Said as the reference's: one name in every table, refused in all.
                refused = _reference_taken(name, before["columns"], was, column["name"]) or refused
                reference_refusals.append(refused)
            refusals.append(refused)
            if column is index:
                index_refusals.append((table["key"], refused))
            after.append(was)
            continue
        if was["name"] != column["name"]:
            steps.append(
                Step(
                    "rename reference" if column.get("reference") else "rename column",
                    name,
                    table["key"],
                    column["name"],
                    column["key"],
                    was=was["name"],
                    quotes=_count(counts, key),
                )
            )
        if was["type"] != column["type"]:
            quotes = _count(counts, key)
            if table["key"] == QUOTE_DETAILS_NAME:
                refusals.append(f"quote_details.{column['name']} takes no change of its type")
            elif column.get("reference") or column["name"] == QUOTE_OPTION:
                # The identity keys the table's rows and refers to quote_details: its type is
                # the store's, never changed in place.
                refusals.append(f"{name}.{column['name']} takes no change of its type")
            elif column.get("index"):
                # The index keys the table's rows with the quote's identity: retyping it
                # changes that key, which the SQL notes rather than altering in place.
                steps.append(
                    Step(
                        "reshape table",
                        name,
                        table["key"],
                        column["name"],
                        column["key"],
                        was=was["name"],
                        quotes=quotes,
                    )
                )
            else:
                steps.append(
                    Step(
                        "retype column",
                        name,
                        table["key"],
                        column["name"],
                        column["key"],
                        quotes=quotes,
                    )
                )
        after.append(column)
    for column in before["columns"]:
        if column["key"] in new:
            continue
        quotes = _count(counts, (table["key"], column["key"]))
        steps.append(
            Step("keep column", name, table["key"], column["name"], column["key"], quotes=quotes)
        )
    return after


def addition_problem(plan: Plan, step: Step, provider: Provider) -> str | None:
    """An invalid or already occupied destination cannot be added to the unchanged database."""
    names = [step.table]
    if step.column is not None:
        names.append(step.column)
    else:
        wanted = next(table for table in plan.recorded["tables"] if table["key"] == step.table_key)
        names.extend(column["name"] for column in wanted["columns"])
    problems = name_problems(provider, names)
    if problems:
        return f"Not added: {step.table}: {'; '.join(problems)}."
    table = next(
        (
            table
            for table in (plan.before or {}).get("tables", [])
            if table["name"].casefold() == step.table.casefold()
        ),
        None,
    )
    if table is None:
        return None
    # A key column renamed for the index (``rename key``) or as the quote's reference
    # (``rename reference``) frees its name, the rename coming first.
    freed = {
        str(each.was).casefold()
        for each in plan.steps
        if each.kind in ("rename key", "rename reference") and each.table_key == step.table_key
    }
    if step.column is not None and (
        step.column.casefold() in freed
        or not any(
            column["name"].casefold() == step.column.casefold() for column in table["columns"]
        )
    ):
        return None
    name = step.table if step.column is None else f"{step.table}.{step.column}"
    return f"Not added: {name} already exists. Resolve the name change manually."


def _emit(
    operations: Operations,
    plan: Plan,
    schema: StoreSchema,
    provider: Provider,
    *,
    additions_only: bool = False,
) -> None:
    """The DDL of *plan* through *operations*, as offline SQL: every rename in two phases
    through temporary names (tables, then columns), then what is made, each in the store's
    SQL schema; the notes and the DROPs it keeps commented out written where their steps
    fall. In additions-only exports, renames become creations, a type change is still the
    engine's change in place (none for a column a rename adds afresh, :func:`retype_superseded`),
    a many-row table's key column is renamed for its index (``rename key``) or the table keyed
    by its index's column (``rekey table``, :func:`_rekey`), and all other alterations become
    manual-work notes."""
    steps = plan.steps
    owner = schema.metadata.schema
    renames = [
        step
        for step in steps
        if not additions_only and step.kind == "rename table" and step.was != step.table
    ]
    for step in renames:
        operations.rename_table(str(step.was), _named(step.table_key), schema=owner)
    for step in renames:
        operations.rename_table(_named(step.table_key), step.table, schema=owner)
    # The quote's reference is renamed in every export, of additions too: a key column
    # cannot be added beside the one it replaces. It goes with the other column renames,
    # through their temporary names, so a change of case alone works and its old name is
    # free for a column this script adds.
    references = [
        step for step in steps if step.kind == "rename reference" and step.was != step.column
    ]
    if references:
        _note(
            operations,
            f"The quote's reference, {references[0].was}, is renamed {references[0].column} in "
            "every table, keeping its values, the keys and each table's reference to its "
            "quote. Views, triggers, procedures and reports of your own that name the old "
            "column are yours to check: what a rename rewrites of them differs by engine, "
            "and SQL Server's rewrites none."
            + (f"\n{plan.reference_note}" if plan.reference_note else ""),
        )
    columns = [
        *references,
        *(
            step
            for step in steps
            if not additions_only and step.kind == "rename column" and step.was != step.column
        ),
    ]
    for step in columns:
        operations.alter_column(
            step.table,
            str(step.was),
            new_column_name=_named(f"{step.table_key}.{step.column_key}"),
            schema=owner,
        )
    for step in columns:
        operations.alter_column(
            step.table,
            _named(f"{step.table_key}.{step.column_key}"),
            new_column_name=step.column,
            schema=owner,
        )
    new_tables = {step.table_key for step in steps if step.kind == "rename table"}
    for step in steps:
        if additions_only:
            # Creating the destination table includes all its columns. Its old table stays.
            if step.table_key in new_tables and step.kind != "rename table":
                continue
            if step.kind in ("create table", "add column", "rename table", "rename column"):
                problem = addition_problem(plan, step, provider)
                if problem is not None:
                    _note(operations, problem)
                    continue
            if step.kind in ("rename table", "rename column"):
                source = step.was if step.column is None else f"{step.table}.{step.was}"
                _note(
                    operations,
                    f"Keep {source}{held(step.quotes)} unchanged. The new name starts empty.\n"
                    "Transfer values and remove the old name manually when ready.\n"
                    "Any existing keys and references are unchanged; "
                    "update them manually if needed.",
                )
                if step.kind == "rename table":
                    _make_table(operations, plan, step.table, schema.by_name(step.table_key).table)
                else:
                    operations.add_column(step.table, _column(schema, step), schema=owner)
                continue
        if step.kind == "create table":
            _make_table(operations, plan, step.table, schema.by_name(step.table_key).table)
        elif step.kind == "add column":
            operations.add_column(step.table, _column(schema, step), schema=owner)
        elif step.kind == "retype column":
            if additions_only and retype_superseded(step, steps):
                continue
            _retype_in_place(operations, plan, schema, step)
        elif step.kind == "reshape table":
            _reshape_note(operations, plan, step)
        elif step.kind == "rename key":
            # The key column keeps its values and its place in the primary key.
            operations.alter_column(
                step.table, str(step.was), new_column_name=step.column, schema=owner
            )
        elif step.kind == "rekey table":
            reason = held_back(plan, step.table, rekey=True)
            if reason is None:
                _rekey(operations, plan, schema, step, ordinal=steps.index(step))
            else:
                _note(operations, reason)
        elif step.kind in ("keep table", "keep column"):
            _removed_note(operations, step, owner, additions_only=additions_only)
    if plan.activity:
        # A database holding none of the store takes Haute's activity with the form's tables.
        _make_table(operations, plan, ACTIVITY_TABLE, schema.activity)


def held_back(plan: Plan, table: str, *, rekey: bool = False) -> str | None:
    """Why *plan* does not make the table *table*, or with *rekey* does not re-key it, None
    when it does. Every table it makes, Haute's activity among them, refers to quote_details
    by the quote's reference under the form's name, and a table's new key leads with it,
    which is not the database's name while the reference's rename is refused. The script
    and its review both ask this, so neither makes or re-keys a table the other holds back."""
    if not plan.reference_refusals:
        return None
    if rekey:
        return (
            f"Not re-keyed: {table}'s new key leads with the quote's reference under the "
            "form's name, whose rename is refused above; the table keeps its key. Resolve "
            "that, then export again."
        )
    return (
        f"Not made: {table} refers to the quote's reference, whose rename is refused above. "
        "Resolve that, then export again."
    )


def _make_table(operations: Operations, plan: Plan, name: str, table: Table) -> None:
    """*table* made, or a note of why not (:func:`held_back`): the one way the script makes
    a table, so none goes round the rule."""
    reason = held_back(plan, name)
    if reason is None:
        operations.impl.create_table(table)
    else:
        _note(operations, reason)


#: What a step's or note's ``quotes`` holds when a table was read for a counted comparison
#: but lacked a quote identity column, so its quotes could not be counted.
UNCOUNTED = -1


def _commented(text: str) -> str:
    """*text* as SQL comments, each of its lines one, so no name in it ends a comment."""
    return "\n".join(f"-- {line}" for line in text.splitlines())


def held(quotes: int | None, what: str = "values") -> str:
    """How many quotes hold *what* in a table or column, as a note or a mark puts it after
    the table's or column's name (:data:`UNCOUNTED` when the table lacks a quote identity
    column so its quotes could not be counted); nothing when none were counted or none hold
    any."""
    if quotes == UNCOUNTED:
        return f" (quotes holding {what} not counted: table lacks quote identity)"
    if not quotes:
        return ""
    holding = "1 quote holds" if quotes == 1 else f"{quotes} quotes hold"
    return f" ({holding} {what} in it)"


def _note(operations: Operations, text: str) -> None:
    """*text* as a comment in a script's SQL, where the step it concerns falls."""
    impl = operations.impl
    if not isinstance(impl, DefaultImpl):
        raise TypeError("A script's notes are written by an offline migration context alone.")
    impl.static_output(_commented(text))


def _structure_table(structure: Mapping[str, Any] | None, table_key: str) -> dict[str, Any]:
    """The table *structure* holds by the id *table_key*."""
    for table in (structure or {}).get("tables", []):
        if table["key"] == table_key:
            return dict(table)
    raise KeyError(table_key)


def _structure_column(structure: Mapping[str, Any] | None, step: Step) -> dict[str, Any]:
    """The column *structure* holds by *step*'s ids."""
    for column in _structure_table(structure, step.table_key)["columns"]:
        if column["key"] == step.column_key:
            return dict(column)
    raise KeyError((step.table_key, step.column_key))


def retype_superseded(step: Step, steps: Sequence[Step]) -> bool:
    """Whether *step*, a type change, writes nothing in an additions-only export: its column,
    renamed or in a renamed table, is added under its new name at its new type instead."""
    return any(
        other.table_key == step.table_key
        and (
            other.kind == "rename table"
            or (other.kind == "rename column" and other.column_key == step.column_key)
        )
        for other in steps
    )


#: The kinds of number a database holds, as a plan's structure names a column's type: the
#: form's two, and those an owner of the database may have made a column.
_NUMBERS = frozenset({"int", "float", "decimal", "numeric", "money", "smallmoney"})
#: And the kinds holding a day.
_DAYS = frozenset({"date", "datetime"})
#: What a type change no engine makes needs instead, as its note and its change say it.
NEVER_CONVERTS = (
    "which no database converts: change the type back, or give the field a new name, which "
    "adds a column beside this one"
)


def never_converts(held: str, to: str) -> bool:
    """Whether no engine turns a column of the type *held*, as a plan's structure names it,
    into the form's type *to*: a number or a True/false into a day, or a day into either."""
    counts = _NUMBERS | {"bool"}
    return (held in _DAYS and to in counts) or (held in counts and to in _DAYS)


@dataclass(frozen=True, slots=True)
class _Conversion:
    """How an engine converts a column in place: *value*, what it makes of each value, as
    PostgreSQL's USING takes it, and, where it would make another value of one with no error,
    the condition finding such a value, *altered*, and what that is, *what*."""

    value: str
    altered: str | None = None
    what: str = ""


def _conversion(
    dialect: Dialect, column: str, held: str, old: str, to: str, fresh: TypeEngine[Any]
) -> _Conversion:
    """How *column*, a quoted name, becomes the form's type *to*, the store's type *fresh*, from
    the type *held*, which the database names *old*.

    An engine converts a value with no error whatever it makes of it. SQL Server cuts 12.5 to
    12, takes a blank or a lone minus for 0 and any number for True, reads 08/02/2026 by the
    login's language and writes a number as text to six digits; PostgreSQL rounds 12.5 and
    reads and writes a day by its own setting. So a value is looked for that is another once
    converted and back, or, where an engine cannot say so, one written another way than the
    store's own. What the engine refuses stops the script by itself."""
    server = dialect.name == "mssql"
    # A cast names no collation, and none cuts a text to a length: a column that takes no more
    # refuses a longer one as it is written there.
    text = "NVARCHAR(max)" if server else "VARCHAR"
    named = fresh.compile(dialect=dialect)
    new = text if to == "str" else named
    # PostgreSQL turns no number but an INTEGER into True or false, nor either into any other.
    by_whole = not server and ((held == "bool") != (to == "bool")) and "str" not in (held, to)
    way = ["INTEGER", new] if by_whole else [new]

    def cast(value: str, *types: str) -> str:
        for sql_type in types:
            value = f"CAST({value} AS {sql_type})"
        return value

    value = cast(column, *way)
    another = f"{cast(value, *reversed(way[:-1]), old)} <> {column}"
    if held == to:
        return _Conversion(value)
    if held in _NUMBERS:
        if to == "str":
            another += f" OR {value} LIKE '%e%'"
        return _Conversion(value, another, f"a number that {named} would change")
    if held == "datetime" and to in ("date", "str"):
        return _Conversion(value, another, f"a date and time that {named} would change")
    if held == "date" and to == "str" and not server:
        return _Conversion(f"TO_CHAR({column}, 'YYYY-MM-DD')")
    if held != "str":
        return _Conversion(value)
    if to == "int":
        written = f"{cast(value, text)} <> {column}"
        return _Conversion(value, written, "a text that is not a whole number written like 1250")
    if to == "float":
        # A double keeps 15 digits of any number, and no engine writes one back as it was typed.
        digits = f"REPLACE(REPLACE({column}, '-', ''), '.', '')"
        plain = (
            f"{column} LIKE '%[^0-9.-]%' OR {column} NOT LIKE '%[0-9]%' "
            f"OR {column} LIKE '0[0-9]%' OR {column} LIKE '-0[0-9]%' OR LEN({digits}) > 15"
            if server
            else f"{column} !~ '^-?(0|[1-9][0-9]*)?([.][0-9]*)?$' OR LENGTH({digits}) > 15"
        )
        what = "a text that is not a number of 15 digits at most, written like 1250.5"
        return _Conversion(value, plain, what)
    if to == "date":
        written = (
            f"CONVERT(NVARCHAR(10), {value}, 23) <> {column}"
            if server
            else f"TO_CHAR({value}, 'YYYY-MM-DD') IS DISTINCT FROM {column}"
        )
        return _Conversion(value, written, "a text that is not a day written like 2026-02-08")
    if to == "bool" and server:
        written = f"LOWER({column}) NOT IN ('true', 'false', '1', '0')"
        return _Conversion(value, written, "a text other than true, false, 1 and 0")
    return _Conversion(value)


#: The text of a whole number, of another number and of a day that the script converts.
_WHOLE_TEXT = re.compile(r"0|-?[1-9][0-9]*")
_NUMBER_TEXT = re.compile(r"-?(0|[1-9][0-9]*)?([.][0-9]*)?")
_DAY_TEXT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
#: What each engine reads as true and as false, whatever its case.
_TRUTHS: Mapping[str, Mapping[str, bool]] = {
    "mssql": {"true": True, "1": True, "false": False, "0": False},
    "postgresql": {
        **dict.fromkeys(("t", "tr", "tru", "true", "y", "ye", "yes", "on", "1"), True),
        **dict.fromkeys(("f", "fa", "fal", "fals", "false", "n", "no", "of", "off", "0"), False),
    },
}


def converted(value: Any, held: str, to: str, dialect: str) -> Any:
    """What the statement :func:`_conversion` writes for *dialect*'s engine makes of *value*, which
    a column of the form's type *held* holds, for the type *to*: for a quote read as it will be once
    the script has run. A day is its ISO text. :class:`ValueError`, saying nothing of the value,
    where the script stops at it, and for a type no form has. Both servers' tests hold it to the
    statement itself."""
    if value is None or held == to:
        return value
    server = dialect == "mssql"
    # SQL Server compares two texts without the spaces at their ends.
    text = value.rstrip(" ") if held == "str" and server else value
    match held, to:
        case "bool", "int":
            return int(value)
        case "bool", "float":
            return float(value)
        case "bool", "str":
            return str(int(value)) if server else str(value).lower()
        case "int" | "float", "bool" if value in (0, 1):
            return bool(value)
        case "int", "float" if int(float(value)) == value:
            return float(value)
        case "int", "str":
            return str(value)
        case "float", "int" if value.is_integer() and _holds(value):
            return int(value)
        case "float", "str":
            # The fewest digits that read back the same, where the engine writes no exponent: SQL
            # Server writes six at most, and PostgreSQL a number of 1e15 or more with one.
            written = repr(value).removesuffix(".0")
            if "e" not in written and abs(value) < 1e15:
                if not server or written == f"{value:.6g}":
                    return written
        case "str", "int" if _WHOLE_TEXT.fullmatch(text) and _holds(int(text)):
            return int(text)
        case "str", "float" if _NUMBER_TEXT.fullmatch(value):
            if 1 <= sum(each.isdigit() for each in value) <= 15:
                return float(value)
        case "str", "bool":
            word = text.lower() if server else text.strip(" \t\n\r\v\f").lower()
            if word in _TRUTHS[dialect]:
                return _TRUTHS[dialect][word]
        case "str", "date" if _DAY_TEXT.fullmatch(text):
            return date.fromisoformat(text).isoformat()
        case "date", "str":
            return value
    raise ValueError(f"The script converts no such {held} to {to}.")


def _holds(number: int | float) -> bool:
    """Whether the store's type for a whole number holds *number*."""
    return -(2**63) <= number < 2**63


def _retype_in_place(
    operations: Operations,
    plan: Plan,
    schema: StoreSchema,
    step: Step,
) -> None:
    """A change of *step*'s column to the store's type for it, in place, the engine converting
    each value the column holds, after a note that a value which does not convert, or which
    the new type would change (:func:`_conversion`), stops the script; a note alone, saying
    what to do, for a change no engine makes (:func:`never_converts`) and on SQLite, which
    changes no column's type. The type before is the one the database names where it was read
    from one, else the store's for the earlier form's type; its nullability, which the change
    keeps, likewise."""
    dialect = operations.impl.dialect
    fresh = _column(schema, step)
    before = _structure_column(plan.before, step)
    was: TypeEngine[Any] | None = None if "sql_type" in before else column_type(str(before["type"]))
    old = str(before["sql_type"]) if was is None else str(was.compile(dialect=dialect))
    new = fresh.type.compile(dialect=dialect)
    where = f"{step.table}.{step.column}{held(step.quotes)} changes from {old} to {new}"
    to = str(_structure_column(plan.recorded, step)["type"])
    if never_converts(str(before["type"]), to):
        _note(operations, textwrap.fill(f"{where}, {NEVER_CONVERTS}.", 88))
        return
    if dialect.name == "sqlite":
        _note(
            operations,
            f"{where}, which SQLite cannot do\n"
            "in place: add a column of the new type, copy the values into it, drop the old column\n"
            "and rename the new one.",
        )
        return
    _note(
        operations,
        f"{where}, each value converted as it\n"
        "stands: one that does not convert, or that the new type would change, stops the script,\n"
        "changing nothing.",
    )
    column = str(step.column)
    conversion = _conversion(
        dialect,
        dialect.identifier_preparer.quote(column),
        str(before["type"]),
        old,
        to,
        fresh.type,
    )
    _stop_at_change(operations, schema, step.table, column, conversion)
    using: dict[str, Any] = {}
    if dialect.name == "postgresql":
        using["postgresql_using"] = conversion.value
    # SQL Server restates a column's nullability with its new type: the one it has, read from
    # the database, else every column Haute writes takes a null.
    operations.alter_column(
        step.table,
        column,
        type_=fresh.type,
        existing_type=was,
        existing_nullable=bool(before.get("nullable", True)),
        schema=schema.metadata.schema,
        **using,
    )


def _stop_at_change(
    operations: Operations, schema: StoreSchema, table: str, column: str, conversion: _Conversion
) -> None:
    """A statement that stops the script while *table*'s *column* holds a value *conversion*
    would make another of with no error, holding the table from then on, so none is saved
    between it and the change. On SQL Server it is run as a statement of its own, so it is read
    once the steps before it have been taken."""
    if conversion.altered is None:
        return
    dialect = operations.impl.dialect
    named = dialect.identifier_preparer.format_table(
        Table(table, MetaData(schema=schema.metadata.schema))
    )
    said = f"{table}.{column} holds {conversion.what}. Nothing has been changed."
    said = said.replace("'", "''")
    if dialect.name == "mssql":
        found = f"SELECT 1 FROM {named} WITH (TABLOCKX) WHERE {conversion.altered}"
        stop = f"IF EXISTS ({found}) THROW 50000, N'{said}', 1;".replace("'", "''")
        _raw(operations, f"EXEC sp_executesql N'{stop}'")
    else:
        found = f"SELECT 1 FROM {named} WHERE {conversion.altered}"
        _raw(
            operations,
            f"DO $haute$\nBEGIN\n    LOCK TABLE {named} IN ACCESS EXCLUSIVE MODE;\n"
            f"    IF EXISTS ({found}) THEN\n"
            f"        RAISE EXCEPTION '{said.replace('%', '%%')}';\n    END IF;\nEND\n$haute$",
        )


def _raw(operations: Operations, sql: str) -> None:
    """*sql*, a statement the script runs as written, where its step falls: never compiled, so
    no character of it is escaped for a driver's parameters."""
    impl = operations.impl
    if not isinstance(impl, DefaultImpl):
        raise TypeError("A script's statements are written by an offline migration context.")
    impl.static_output(sql.strip() + impl.command_terminator)


def _rekey(
    operations: Operations, plan: Plan, schema: StoreSchema, step: Step, *, ordinal: int
) -> None:
    """*step*'s table keyed by the form's index, *step*'s column, in place of the column it is
    keyed by, ``was``: the index's column filled, a numbered one from the old key's row
    numbers where empty, typed as the store types the index and made to take no null, the
    primary key dropped, whatever it is named, and made again as the store makes it, and the
    old key column kept, taking a null, its DROP commented out. A value missing or held twice
    stops the script, changing nothing. On SQLite, which cannot change a table's key, a note
    says what to do. *ordinal* names the script's variables on SQL Server, one batch."""
    dialect = operations.impl.dialect
    owner = schema.metadata.schema
    stored = schema.by_name(step.table_key)
    index = str(step.column)
    old = str(step.was)
    where = f"{step.table}{held(step.quotes, 'rows')}"
    if dialect.name == "sqlite":
        _note(
            operations,
            f"{where} is keyed by {old}, not its index {index}, and SQLite cannot change a\n"
            "table's key in place: make the table again keyed by the index and move its rows\n"
            "into it.",
        )
        return
    preparer = dialect.identifier_preparer
    table = preparer.format_table(Table(step.table, MetaData(schema=owner)))
    numbered = stored.form.index is not None and stored.form.index.index == "numbered"
    _note(
        operations,
        f"{where} is keyed by {old}, not its index {index}:\n"
        f"{index} becomes the key"
        + (f", taking {old}'s row number where it is empty" if numbered else "")
        + ".\nA value missing or held twice stops the script, changing nothing.\n"
        f"{old} stays, taking a null.",
    )
    if numbered:
        _raw(
            operations,
            f"UPDATE {table} SET {preparer.quote(index)} = {preparer.quote(old)} "
            f"WHERE {preparer.quote(index)} IS NULL",
        )
    literal = table.replace("'", "''")
    if dialect.name == "mssql":
        key, drop = f"@haute_key_{ordinal}", f"@haute_drop_{ordinal}"
        _raw(
            operations,
            f"DECLARE {key} sysname = (SELECT name FROM sys.key_constraints "
            f"WHERE type = 'PK' AND parent_object_id = OBJECT_ID(N'{literal}'))",
        )
        _raw(
            operations,
            f"DECLARE {drop} nvarchar(max) = N'ALTER TABLE {literal} DROP CONSTRAINT ' "
            f"+ QUOTENAME({key})",
        )
        _raw(operations, f"EXEC sp_executesql {drop}")
    else:
        _raw(
            operations,
            "DO $haute$\nDECLARE haute_key name;\nBEGIN\n"
            f"    SELECT conname INTO haute_key FROM pg_constraint\n"
            f"    WHERE conrelid = '{literal}'::regclass AND contype = 'p';\n"
            f"    EXECUTE 'ALTER TABLE ' || '{literal}'::regclass::text\n"
            "        || ' DROP CONSTRAINT ' || quote_ident(haute_key);\n"
            "END\n$haute$",
        )
    fresh = stored.table.c[index].type
    columns = _structure_table(plan.before, step.table_key)["columns"]
    beside = next(column for column in columns if column["name"] == index)
    conversion = _conversion(
        dialect,
        preparer.quote(index),
        str(beside["type"]),
        str(beside["sql_type"]),
        str(_structure_column(plan.recorded, step)["type"]),
        fresh,
    )
    _stop_at_change(operations, schema, step.table, index, conversion)
    using: dict[str, Any] = {}
    if dialect.name == "postgresql":
        using["postgresql_using"] = conversion.value
    operations.alter_column(step.table, index, type_=fresh, nullable=False, schema=owner, **using)
    key_constraint = stored.table.primary_key
    operations.create_primary_key(
        str(key_constraint.name),
        step.table,
        [column.name for column in key_constraint.columns],
        schema=owner,
    )
    before = _structure_column(plan.before, step)
    if dialect.name == "mssql":
        # SQL Server restates a column's type to change whether it takes a null.
        _raw(
            operations,
            f"ALTER TABLE {table} ALTER COLUMN {preparer.quote(old)} {before['sql_type']} NULL",
        )
    else:
        operations.alter_column(step.table, old, nullable=True, schema=owner)
    _note(
        operations,
        f"{old} is kept; drop it once nothing reads it:\n"
        f"ALTER TABLE {table} DROP COLUMN {preparer.quote(old)};",
    )


def _reshape_note(operations: Operations, plan: Plan, step: Step) -> None:
    """A script's note on a table whose rows the form changed, or whose index it retyped,
    which no statement changes: what the table was and is, and what it needs."""
    if step.column_key is not None:
        before = next(
            column
            for column in _structure_table(plan.before, step.table_key)["columns"]
            if column["name"] == step.was
        )
        after = _structure_column(plan.recorded, step)
        _note(
            operations,
            f"{step.table}{held(step.quotes, 'rows')} has its index {step.column} change from "
            f"{_INDEX_TYPES.get(str(before['type']), before['type'])} to "
            f"{_INDEX_TYPES.get(str(after['type']), after['type'])},\n"
            "which changes the key its rows are held by and which no statement here makes:\n"
            "make the table again as the form has it and move its rows into it.",
        )
        return
    was = _structure_table(plan.before, step.table_key)
    now = _structure_table(plan.recorded, step.table_key)
    _note(
        operations,
        f"{step.table}{held(step.quotes, 'rows')} changes from a table of "
        f"{_ROWS[was['rows']]} to a table of {_ROWS[now['rows']]},\n"
        "which no statement here makes: make the table again as the form has it and move its\n"
        "rows into it.",
    )


#: An index's types as a note names them.
_INDEX_TYPES = {"int": "an Integer", "str": "Text"}


def _removed_note(
    operations: Operations, step: Step, owner: str | None, *, additions_only: bool = False
) -> None:
    """A script's note on a table or column the form removed, with its DROP commented out: the
    app's check passes a column or table it no longer uses, so dropping it is the owners' call.
    The DROP names the table as the script leaves it: a removed column's by its new name."""
    if additions_only:
        name = step.table if step.column is None else f"{step.table}.{step.column}"
        _note(
            operations,
            f"Keep unused {name}{held(step.quotes)} unchanged. "
            "Any data transfer or removal is manual work for the database owner.",
        )
        return
    preparer = operations.impl.dialect.identifier_preparer
    table = preparer.format_table(Table(step.table, MetaData(schema=owner)))
    if step.kind == "keep table":
        _note(
            operations,
            f"The form does not have {step.table}{held(step.quotes, 'rows')}; drop it once "
            f"nothing reads it:\nDROP TABLE {table};",
        )
        return
    _note(
        operations,
        f"The form does not have {step.table}.{step.column}{held(step.quotes)}; drop it once "
        f"nothing reads it:\nALTER TABLE {table} DROP COLUMN {preparer.quote(str(step.column))};",
    )


def _column(schema: StoreSchema, step: Step) -> Column[Any]:
    """A fresh copy of the store's column *step* adds, nullable as every column a table gains."""
    activity = step.table_key == ACTIVITY_TABLE
    table = schema.activity if activity else schema.by_name(step.table_key).table
    found = table.c[str(step.column)]
    return Column(found.name, found.type, nullable=True)


#: What a script made from an earlier form cannot see, as a note heads it.
HAUTE_COLUMNS_NOTE = (
    "columns of Haute's own, which a new version of Haute can add to quote_details: the schema "
    "pane's Compare against the database finds those it is missing and writes them"
)


def offline_plan(
    base: FormSpec | None, form: FormSpec, *, provider: Provider | None = None
) -> Plan:
    """The plan from *base*'s tables, or from none, to *form*'s, with no database, on
    *provider*'s engine. It sees no catalogue, so a rename of the quote's reference reaches
    the tables *base* holds and Haute's activity, and its script says what it cannot see."""
    made = plan(structure(form), None if base is None else structure(base), provider=provider)
    if base is not None:
        # Both forms hold quote_details as this Haute makes it, so neither says what it added.
        made = replace(made, notes=(*made.notes, HAUTE_COLUMNS_NOTE))
    if not any(step.kind == "rename reference" for step in made.steps):
        return made
    return replace(
        made,
        reference_note=(
            "This script was written from the form as the default branch holds it, not from "
            "this database: a table the database keeps from before that form still names "
            "the reference as it did. The schema pane's Compare against the database finds "
            "it and writes its rename."
        ),
    )


# ── Writing a script ────────────────────────────────────────────────────


def render_sql(
    plan: Plan,
    form: FormSpec,
    dialect: str,
    *,
    sql_schema: str | None = None,
    additions_only: bool = False,
) -> str:
    """*plan*, to *form*'s tables, as the SQL the people who own a database read, change and
    run: Alembic's offline rendering for *dialect*, every value written in, each name in the
    SQL schema *sql_schema* when one is named, the whole of it one transaction, so a
    statement that fails leaves nothing changed. Each refusal and each of the plan's notes
    heads it, and each change of a type or rows and each table or column the form does
    not have is noted where it falls, the latter's DROP commented out. Nothing of Haute's is in
    it beyond the tables, and nothing reads it back. Workbench exports use *additions_only*:
    newly named columns/tables are added empty and an existing column of another type is
    converted in place (on SQLite, a note); transfer, keys, row structure and cleanup remain
    manual, with no rename or drop statements."""
    buffer = io.StringIO()
    for refusal in plan.refusals:
        buffer.write(_commented(f"Not written: {refusal}.") + "\n")
    for note in plan.notes:
        buffer.write(_commented(f"Not changed here: {note}.") + "\n")
    if not plan.steps and not plan.activity:
        if not plan.refusals and not plan.notes:
            buffer.write(
                "-- No missing tables or columns.\n"
                if additions_only
                else "-- The tables already fit the form: nothing to change.\n"
            )
        return buffer.getvalue()
    if plan.refusals or plan.notes:
        buffer.write("\n")
    options: dict[str, Any] = {"as_sql": True, "output_buffer": buffer, "literal_binds": True}
    if dialect == "mssql":
        # One batch: a GO between statements would end the transaction's hold on them.
        options["mssql_batch_separator"] = None
    context = MigrationContext.configure(dialect_name=dialect, opts=options)
    operations = Operations(context)
    schema = store_schema(form, sql_schema=sql_schema)
    begin, commit = _SCRIPT_TRANSACTIONS[dialect]
    buffer.write(begin)
    provider = next(each for each in PROVIDERS.values() if each.dialect == dialect)
    _emit(operations, plan, schema, provider, additions_only=additions_only)
    buffer.write(commit)
    return buffer.getvalue()
