"""The form compared with the tables a database holds (specs/workbench): the schema pane's
Compare.

:func:`compare` takes a :class:`._catalogue.Catalogue` read from an environment's database
and a form, and answers each way the database differs from what the store derives from the
form, by the form's table and column names (:class:`Difference`); each table of the store's
and each column of the form's tables the database holds and the form does not
(:class:`Extra`); and the plan (:mod:`._migrate`) that brings the tables to the form from what
is there. A table or column of the form is the database's of the same name; a column the
database lacks is a rename of one the database holds and the form does not where the analyst
paired them (:class:`Rename`). A column of the store's own the database lacks is added where
the store lets it take a null. Each other way
a matched table or column differs (taking a null, its key, its reference, its collation, the
store's own columns) is a note the plan's SQL heads with, which no statement of it changes.

Nothing here connects to a database: the catalogue holds names, kinds and counts alone.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, cast

from sqlalchemy import Column, Dialect, Engine, Table, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from haute._quote_store._catalogue import (
    Catalogue,
    CatalogueColumn,
    CatalogueTable,
    StoreIdentity,
    column_problems,
    read_catalogue,
    table_problems,
)
from haute._quote_store._environment import StoreLocation
from haute._quote_store._migrate import (
    UNCOUNTED,
    Key,
    Plan,
    Step,
    held,
    never_converts,
    plan,
    retype_superseded,
)
from haute._quote_store._providers import Provider
from haute._quote_store._schema import (
    ACTIVITY_TABLE,
    StoreSchema,
    is_store_column,
    store_schema,
    structure,
)
from haute._quote_store._store import (
    QuoteStoreEnvironmentError,
    QuoteStoreUnreachableError,
    make_engine,
    reaching,
    read_store,
)
from haute._workbench_form import QUOTE_DETAILS_NAME, QUOTE_OPTION, FormSpec

#: Each catalogue kind a form's column type is held as.
FORM_TYPES: Mapping[str, str] = {
    "integer": "int",
    "float": "float",
    "string": "str",
    "boolean": "bool",
    "date": "date",
}
#: What a database not reached may be, which an analyst reading one should know: a
#: database that pauses when idle, as Azure SQL Database's serverless tier does.
_WAKING = (
    "A database that pauses when idle refuses the first connection while it wakes: try again "
    "in a minute."
)
#: The id a table or column the form does not have is planned under.
_THE_DATABASE_S = "database:"


#: What a difference is: missing, renamed from another name, of another kind, a table of
#: other rows, taking a null otherwise, keyed or referring otherwise, under another collation,
#: or one of the store's own columns missing or otherwise.
DifferenceKind = Literal[
    "missing", "renamed", "type", "rows", "null", "key", "refers", "collation", "store"
]


@dataclass(frozen=True, slots=True)
class Difference:
    """A way the database differs from the form: the form's table and column it concerns by
    name (no table for Haute's own ``haute_activity``), its kind (``missing``, ``renamed``,
    ``type``, ``rows``, ``null``, ``key``, ``refers``, ``collation`` or ``store``) and what it
    is, in words."""

    table: str | None
    column: str | None
    kind: DifferenceKind
    message: str


@dataclass(frozen=True, slots=True)
class Extra:
    """A table of the store's, or a column of one of the form's tables, that the database holds
    and the form does not: its table's and its name in the database, the form's table's name
    when the table is the form's, and the quotes holding values in it, None when not counted."""

    table: str
    column: str | None
    form_table: str | None
    quotes: int | None


@dataclass(frozen=True, slots=True)
class Rename:
    """A column of the form's table *table*, *column*, both by name, that the database holds
    as *was*, the analyst's pairing of the two."""

    table: str
    column: str
    was: str


@dataclass(frozen=True, slots=True)
class Comparison:
    """What :func:`compare` found: the differences, the extras, the renames the analyst paired
    that it took, and the plan that brings the tables to the form."""

    differences: tuple[Difference, ...]
    extras: tuple[Extra, ...]
    renames: tuple[Rename, ...]
    plan: Plan

    @property
    def matches(self) -> bool:
        """Whether the database holds the form's tables as the store needs them."""
        return not self.differences


def _live_column(
    column: CatalogueColumn,
    column_key: str,
    *,
    holds_less: bool = False,
    reference: bool = False,
) -> dict[str, Any]:
    """*column* as a plan's structure holds it, under *column_key*: its type the form's that
    its kind is held as, else its kind, or, where it *holds_less* than the store's type of its
    kind, the database's name for it, so a plan retypes it; the type the database names it
    by; and whether it takes a null, which a change of its type keeps."""
    return {
        "key": column_key,
        "name": column.name,
        "type": column.type if holds_less else FORM_TYPES.get(column.kind, column.kind),
        "index": False,
        # Whether it is the column the table holds the quote's reference under.
        "reference": reference,
        "sql_type": column.type,
        "nullable": column.nullable,
    }


def _as_named(
    found: CatalogueTable, local: str | None, reference: str, database: str | None
) -> CatalogueTable:
    """*found* as the form names the quote's reference, *reference*: its own column for
    it, *local*, under that name in its columns, its primary key, its unique sets and the
    columns its foreign keys constrain; and ``quote_details``' column for it, *database*,
    under that name where a foreign key refers to it. So a table that differs from the
    store's only in the reference's name compares as holding every key and reference the
    store's does, and one that refers elsewhere is still found to. None of *local* or
    *database* leaves that side as it is."""

    def own(name: str) -> str:
        return reference if local is not None and name == local else name

    def referred(to: str, sql_schema: str | None, name: str) -> str:
        details = to == QUOTE_DETAILS_NAME and sql_schema is None
        return reference if details and database is not None and name == database else name

    return replace(
        found,
        columns=tuple(replace(column, name=own(column.name)) for column in found.columns),
        primary_key=tuple(own(name) for name in found.primary_key),
        unique=tuple(tuple(own(name) for name in each) for each in found.unique),
        references=tuple(
            replace(
                each,
                columns=tuple(own(name) for name in each.columns),
                referred=tuple(
                    referred(each.table, each.sql_schema, name) for name in each.referred
                ),
            )
            for each in found.references
        ),
    )


class _Matcher:
    """The comparison's working state: the differences, extras and notes as they are found,
    the database's tables as a plan's structure and the quotes counted in each."""

    def __init__(self, catalogue: Catalogue, schema: StoreSchema, dialect: Dialect) -> None:
        self.catalogue = catalogue
        self.schema = schema
        self.dialect = dialect
        #: The database's own names for the quote's reference, table by table.
        self.identity: StoreIdentity = catalogue.identity()
        self.differences: list[Difference] = []
        self.extras: list[Extra] = []
        self.notes: list[str] = []
        #: The store's own columns the plan adds.
        self.own: list[Step] = []
        self.tables: list[dict[str, Any]] = []
        self.counts: dict[Key, int] | None = {}

    def count(self, key: Key, quotes: int | None) -> None:
        if self.counts is None:
            return
        if quotes is None:
            # A catalogue read without its counts plans with none.
            self.counts = None
            return
        self.counts[key] = quotes

    def differ(
        self, table: str | None, column: str | None, kind: DifferenceKind, message: str
    ) -> None:
        self.differences.append(Difference(table, column, kind, message))

    def note(self, table: str | None, column: str | None, kind: str, message: str) -> None:
        """A difference no statement of the plan changes, of a kind
        :func:`._catalogue.column_problems` or :func:`._catalogue.table_problems` names:
        marked and noted in its SQL."""
        self.differ(table, column, cast(DifferenceKind, kind), message)
        self.notes.append(message)

    def column_checks(
        self,
        table_key: str | None,
        column_key: str | None,
        expected: Column[Any],
        found: CatalogueColumn,
        where: str,
        *,
        quotes: int | None = None,
    ) -> None:
        """The ways *found* differs from *expected* beyond its type, which a plan's retype
        changes: each a note. A form's column is never one the database numbers."""
        counted = found.quotes if quotes is None else quotes
        for kind, said in column_problems(expected, found, self.dialect):
            if kind == "numbered":
                raise ValueError(f"{where} is a form's column the store has numbered.")
            if kind != "type":
                self.note(table_key, column_key, kind, f"{where}{held(counted)} {said}")

    def own_columns(
        self, table_key: str | None, expected: Table, found: CatalogueTable, skip: set[str]
    ) -> None:
        """The columns of *expected* the store keeps that the form does not (its own, the
        identity of ``haute_activity``), each missing, of another kind or nullable otherwise
        marked on its field (on the table for activity, which has no schema field): one missing
        that takes a null added by the plan, and anything else a note."""
        for column in expected.columns:
            if column.name in skip:
                continue
            held = found.column(column.name)
            where = f"{expected.name}.{column.name}"
            column_key = column.name if table_key is not None else None
            if held is None:
                missing = f"{where}, the store's own column, is missing"
                if column.nullable:
                    self.differ(table_key, column_key, "store", missing)
                    self.own.append(
                        Step("add column", expected.name, expected.name, column.name, column.name)
                    )
                else:
                    self.note(table_key, column_key, "store", missing)
                continue
            for _, said in column_problems(column, held, self.dialect):
                self.note(
                    table_key, column_key, "store", f"{where}, the store's own column, {said}"
                )

    def not_null_extras(
        self, table_key: str | None, found: CatalogueTable, known: set[str]
    ) -> None:
        for column in found.columns:
            if column.name not in known and not column.nullable:
                self.note(
                    table_key,
                    None,
                    "null",
                    f"{found.name}.{column.name} is no column of the form's and takes no null, "
                    "so no row of it could be saved",
                )


def _reading_engine(location: StoreLocation) -> Engine:
    """An engine that reads the database at *location* and writes nothing: a SQLite file
    opened read only, never made where it is missing nor its journal changed, as the store's
    own engine would; a server's signed in as the location says."""
    url = make_url(location.url)
    if url.get_backend_name() != "sqlite":
        return make_engine(location.url, sign_in=location.sign_in)
    reading = Path(str(url.database)).resolve().as_uri() + "?mode=ro"
    return create_engine("sqlite://", creator=lambda: sqlite3.connect(reading, uri=True))


def read_store_catalogue(location: StoreLocation) -> Catalogue:
    """The store's tables the database at *location* holds, with the quotes counted in each,
    read under its sign-in and nothing written, run again where the database asks
    (:func:`._store.read_store`). A server not reached is said naming what places it
    (:func:`._store.reaching`), and any other refusal of the database's, a file that is no
    database or tables its sign-in may not read, naming the same, never what the driver
    said, a database not reached saying it may be waking from a pause (_WAKING)."""
    engine = _reading_engine(location)
    try:
        with reaching(location.url, location.environment, location.named_by):
            return read_store(
                engine,
                lambda connection: read_catalogue(connection, location.sql_schema, count=True),
            )
    except QuoteStoreUnreachableError as exc:
        raise QuoteStoreUnreachableError(f"{exc} {_WAKING}") from None
    except DBAPIError:
        raise QuoteStoreEnvironmentError(
            f"The {location.environment} database's tables could not be read: check "
            f"{location.named_by}, and that the database lets its sign-in read them."
        ) from None
    finally:
        engine.dispose()


def _dialect(name: str) -> Dialect:
    """The SQLAlchemy dialect *name*, with no driver loaded: what a type's collation is read
    from."""
    dialect: Dialect = make_url(f"{name}://").get_dialect()()
    return dialect


def additions_plan(form: FormSpec, catalogue: Catalogue, comparison: Comparison) -> Plan:
    """Missing schema names, independent of migration pairings or other compatibility
    repairs; each type change the full *comparison*'s plan makes to a column the database
    holds under the form's name; and each many-row table's key moved to its index
    (:func:`_key_step`). A column the analyst paired is added afresh at its type, so its
    change is none of these (:func:`retype_superseded`); an index's or a reshaped table's is
    a note there, never a type change. The store's own columns the comparison adds are added
    here as it adds them. The structure before is every table and column of the
    catalogue by name, those the comparison matched with its keys, types and nullability,
    which a type change and a key's are written from.

    The quote's reference's rename is written here too, where the comparison plans one: a
    key column cannot be added beside the one it replaces. This export renames no other
    column, whatever the analyst paired, so a column holding the reference's new name is
    not renamed away by it and refuses the rename, in every table."""
    compared = comparison.plan
    wanted = structure(form)
    reference = form.reference
    identity = catalogue.identity()
    pending = [step for step in compared.steps if step.kind == "rename reference"]
    refusals = list(compared.reference_refusals)
    for step in pending:
        store_table = catalogue.table(step.table)
        occupant = next(
            (
                column.name
                for column in (() if store_table is None else store_table.columns)
                if column.name != step.was and column.name.casefold() == reference.casefold()
            ),
            None,
        )
        if occupant is not None:
            refusals.append(
                f"the quote's reference, {step.was}, renamed {reference}, takes the name of "
                f"{step.table}'s column {occupant}, which this export keeps: rename that "
                "column to a name of its own first, or drop it; the reference is renamed "
                "in no table until then"
            )
    moved = {} if refusals else {step.table: step for step in pending}
    numbered = {
        each.name
        for each in form.data_schema.tables
        if each.index is not None and each.index.index == "numbered"
    }
    retypes = [
        step
        for step in compared.steps
        if step.kind == "retype column" and not retype_superseded(step, compared.steps)
    ]
    steps: list[Step] = list(moved.values())
    for table in wanted["tables"]:
        found = catalogue.table(table["name"])
        if found is None:
            steps.append(Step("create table", table["name"], table["key"]))
            continue
        present = {column.name.casefold() for column in found.columns}
        if identity.tables.get(found.name) is not None:
            # The table holds the reference, under whatever name: it is renamed, or its
            # rename refused, never added beside itself, and its old name is free once
            # renamed.
            present.add(reference.casefold())
        if found.name in moved and str(moved[found.name].was).casefold() != reference.casefold():
            # Renamed in place, its old name is free for a column of the table's own.
            present.discard(str(moved[found.name].was).casefold())
        key = _key_step(
            table,
            found,
            comparison,
            numbered=table["key"] in numbered,
            identity=_held_identity(found, identity, reference),
        )
        if key is not None:
            steps.append(key)
            present.add(str(key.column).casefold())
            if key.kind == "rename key":
                # Renamed for the index, the key column's name is free for a column of it.
                present.discard(str(key.was).casefold())
        steps.extend(
            Step("add column", table["name"], table["key"], column["name"], column["key"])
            for column in table["columns"]
            if column["name"].casefold() not in present
        )
        steps.extend(step for step in retypes if step.table_key == table["key"])
    steps.extend(
        step
        for step in compared.steps
        if step.kind == "add column" and is_store_column(step.table, step.column)
    )
    live = {table["name"]: table for table in (compared.before or {}).get("tables", [])}
    before: list[dict[str, Any]] = []
    for found in catalogue.tables:
        matched = live.get(found.name, {})
        columns = {column["name"]: column for column in matched.get("columns", [])}
        before.append(
            {
                "key": matched.get("key", f"{_THE_DATABASE_S}{found.name}"),
                "name": found.name,
                "columns": [
                    columns.get(
                        column.name, {"key": f"{_THE_DATABASE_S}{column.name}", "name": column.name}
                    )
                    for column in found.columns
                ],
            }
        )
    return Plan(
        steps=tuple(steps),
        refusals=tuple(refusals),
        recorded=wanted,
        before={"tables": before},
        activity=not any(table.name.casefold() == ACTIVITY_TABLE for table in catalogue.tables),
        reference_refusals=tuple(refusals),
    )


def answered_by(comparison: Comparison, additions: Plan) -> frozenset[str]:
    """The refusals and notes of *comparison*'s plan that the export of *additions* answers:
    where it moves a table's key to its index (``rekey table``), each refusal of that index's
    rename (:attr:`Plan.index_refusals`) and each difference noted of the key column the
    index was paired with, which stops being the key."""
    rekeyed = {
        (step.table_key, step.column_key) for step in additions.steps if step.kind == "rekey table"
    }
    tables = {table for table, _ in rekeyed}
    return frozenset(
        {
            *(text for table, text in comparison.plan.index_refusals if table in tables),
            *(
                each.message
                for each in comparison.differences
                if (each.table, each.column) in rekeyed
            ),
        }
    )


def _held_identity(found: CatalogueTable, identity: StoreIdentity, reference: str) -> set[str]:
    """The identity's two names as the database's table *found* holds them: its own column
    for the reference where the database names one, else the form's, *reference*, as any
    column is matched by name; and ``quote_option``."""
    return {identity.tables.get(found.name, reference), QUOTE_OPTION}


def _key_step(
    table: dict[str, Any],
    found: CatalogueTable,
    comparison: Comparison,
    *,
    numbered: bool,
    identity: set[str],
) -> Step | None:
    """The step moving *found*'s key to *table*'s index, which the comparison pairs with the
    database's key column after the identity whatever either is named: none while they are
    one column. Where the database also holds a column of the index's name, as a store keyed
    by its row number did (``quote_row``), the table is keyed by that column (``rekey
    table``); else, the key column of the index's type and comparison, it is renamed for the
    index (``rename key``). A key column of another type with no column of the index's name
    stays as it was, the index added beside it with its note. A column of the index's name
    but for its case is left alone, as an addition would be, and so is one no engine turns into
    the index's type (:func:`never_converts`), and one of a *numbered* index holding values, or
    not counted: that store never wrote a numbered index, so its column is empty, and values
    held there, a swap of two columns' names, would be taken for the rows' numbers."""
    index = next((column for column in table["columns"] if column["index"]), None)
    keyed = [name for name in found.primary_key if name not in identity]
    if index is None or len(keyed) != 1 or keyed[0] == index["name"]:
        return None
    name, key = index["name"], keyed[0]
    held = next(
        (column for column in found.columns if column.name.casefold() == name.casefold()), None
    )
    step = Step(
        "rekey table" if held is not None else "rename key",
        table["name"],
        table["key"],
        name,
        index["key"],
        was=key,
        quotes=found.quotes if found.quotes is not None and found.quotes >= 0 else None,
    )
    if held is not None:
        kept = FORM_TYPES.get(held.kind, held.kind)
        if held.name != name or never_converts(kept, index["type"]):
            return None
        return step if held.quotes == 0 or not numbered else None
    differs = {
        each.kind
        for each in comparison.differences
        if each.table == table["key"] and each.column == index["key"]
    }
    return None if differs & {"type", "collation"} else step


def compare(
    form: FormSpec,
    catalogue: Catalogue,
    *,
    provider: Provider,
    renames: Sequence[Rename] = (),
) -> Comparison:
    """*form*, holding ``quote_details``, compared with the database *catalogue* was read from,
    on *provider*'s engine: its differences, its extras and the plan from what it holds to the
    form, a column the form has that the database lacks taken for a rename of one the database
    holds and the form does not where *renames* pairs them. A table is the database's of its
    name: one renamed in the form is one the database lacks beside one it keeps (READ-23)."""
    wanted = structure(form)
    schema = store_schema(form)
    matcher = _Matcher(catalogue, schema, _dialect(provider.dialect))
    claimed: set[str] = set()
    taken: list[Rename] = []
    for table in wanted["tables"]:
        found = catalogue.table(table["name"])
        if found is None:
            matcher.differ(table["key"], None, "missing", f"the database has no {table['name']}")
            continue
        claimed.add(found.name)
        taken.extend(_match_table(matcher, table, found, renames))
    for found in catalogue.tables:
        if (
            found.name in claimed
            or found.name == ACTIVITY_TABLE
            or matcher.identity.of(found) is None
        ):
            continue
        key = f"{_THE_DATABASE_S}{found.name}"
        matcher.extras.append(Extra(found.name, None, None, found.quotes))
        # Its columns with the one it holds the reference under marked: a table the form
        # no longer holds is renamed there with the rest (``_plan``).
        named = matcher.identity.tables[found.name]
        matcher.tables.append(
            {
                "key": key,
                "name": found.name,
                "rows": "one",
                "columns": [
                    _live_column(
                        column,
                        f"{_THE_DATABASE_S}{column.name}",
                        reference=column.name == named,
                    )
                    for column in found.columns
                ],
            }
        )
        matcher.count((key, None), found.quotes)
    reference_refused: list[str] = []
    form_tables = {table["name"] for table in wanted["tables"]}
    for name, candidates in matcher.identity.unclear.items():
        # Several foreign keys on the identity, none the table's key alone: not guessed.
        unclear = (
            f"{name} refers to {QUOTE_DETAILS_NAME} by more than one foreign key on "
            f"{QUOTE_OPTION} ({', '.join(candidates)}), so which of those columns holds the "
            "quote's reference cannot be told: drop the foreign key that is not the "
            "quote's own; the reference is renamed in no table until then"
        )
        matcher.differ(name if name in form_tables else None, None, "refers", unclear)
        reference_refused.append(unclear)
    activity = catalogue.table(ACTIVITY_TABLE)
    activity_reference: str | None = None
    if activity is None:
        matcher.differ(None, None, "missing", f"the database has no {ACTIVITY_TABLE}")
    else:
        # Haute's activity holds the reference too, paired as every table's is.
        activity_reference = matcher.identity.tables.get(ACTIVITY_TABLE)
        if activity_reference is not None and activity_reference != schema.reference:
            occupant = next(
                (
                    column.name
                    for column in activity.columns
                    if column.name != activity_reference
                    and column.name.casefold() == schema.reference.casefold()
                ),
                None,
            )
            if occupant is None:
                matcher.differ(
                    None,
                    None,
                    "renamed",
                    f"{ACTIVITY_TABLE} names the quote's reference {activity_reference}",
                )
                activity = _as_named(
                    activity, activity_reference, schema.reference, matcher.identity.reference
                )
            else:
                reference_refused.append(
                    f"the quote's reference, {activity_reference}, renamed "
                    f"{schema.reference}, takes the name of {ACTIVITY_TABLE}'s column {occupant}: "
                    "rename that column to a name of its own first, or drop it; the "
                    "reference is renamed in no table until then"
                )
        elif activity_reference is not None:
            # Its own name is the form's, but quote_details' may not be yet.
            activity = _as_named(activity, None, schema.reference, matcher.identity.reference)
        matcher.own_columns(None, schema.activity, activity, set())
        known = {column.name for column in schema.activity.columns}
        matcher.not_null_extras(None, activity, known)
        for kind, said in table_problems(schema.activity, activity):
            matcher.note(None, None, kind, f"{ACTIVITY_TABLE} {said}")
    made = plan(
        wanted,
        {"tables": matcher.tables, "reference": activity_reference},
        matcher.counts,
        provider=provider,
        reference_refusals=reference_refused,
    )
    made = replace(
        made,
        steps=(*made.steps, *matcher.own),
        activity=activity is None,
        notes=tuple(matcher.notes),
    )
    for step in made.steps:
        # A retyped index is marked with its column's type, as any column's is.
        if step.kind == "reshape table" and step.column_key is None:
            rows = next(
                table["rows"] for table in wanted["tables"] if table["key"] == step.table_key
            )
            matcher.differ(
                step.table_key,
                None,
                "rows",
                f"the database holds {'one row' if rows == 'many' else 'many rows'} per quote"
                + held(step.quotes, "rows"),
            )
    return Comparison(
        differences=tuple(matcher.differences),
        extras=tuple(matcher.extras),
        renames=tuple(taken),
        plan=made,
    )


def _match_table(
    matcher: _Matcher,
    table: dict[str, Any],
    found: CatalogueTable,
    renames: Sequence[Rename],
) -> list[Rename]:
    """*table*, of the form's structure, matched with *found*: each of its columns with the
    database's of its name, or one the analyst paired; the database's table added to the
    plan's structure, each column the form does not have an extra; each difference found.
    Answers the pairings taken."""
    stored = matcher.schema.by_name(table["key"])
    expected = stored.table
    form_columns = {column["name"] for column in table["columns"]}
    claimed: set[str] = set()
    matched: dict[str, tuple[CatalogueColumn, str | None]] = {}
    # A many-row table's index is the database's key column after the identity, whatever
    # either is named: paired first, without the analyst, so renaming the index renames that
    # column and never adds one beside it, and no other column of either takes it by name.
    wanted_reference = matcher.schema.reference
    identity = _held_identity(found, matcher.identity, wanted_reference)
    # The quote's reference is the column the database holds it under, whatever either
    # names it: paired first, without the analyst, so renaming it renames that column in
    # place and no other column of either takes it by name.
    reference = next((column for column in table["columns"] if column.get("reference")), None)
    local = matcher.identity.tables.get(found.name)
    reference_column = None if local is None else found.column(local)
    if reference is not None and reference_column is not None:
        matched[reference["key"]] = (
            reference_column,
            None if local == reference["name"] else local,
        )
        claimed.add(reference_column.name)
    index = next((column for column in table["columns"] if column["index"]), None)
    keyed = [name for name in found.primary_key if name not in identity]
    key_column = found.column(keyed[0]) if index is not None and len(keyed) == 1 else None
    if index is not None and key_column is not None:
        renamed_from = None if key_column.name == index["name"] else key_column.name
        matched[index["key"]] = (key_column, renamed_from)
        claimed.add(key_column.name)
    for column in table["columns"]:
        found_column = found.column(column["name"])
        if (
            column["key"] not in matched
            and found_column is not None
            and found_column.name not in claimed
        ):
            matched[column["key"]] = (found_column, None)
            claimed.add(found_column.name)
    taken: list[Rename] = []
    paired = {each.column: each for each in renames if each.table == table["key"]}
    # A database column under a name the form holds is that column, never another's source:
    # but for the reference's name where the database holds the reference under another, so
    # the column that holds that name there is one the analyst can pair, and rename away.
    named_in_form = form_columns - (
        {reference["name"]}
        if reference is not None and reference_column is not None and local != reference["name"]
        else set()
    )
    for column in table["columns"]:
        pairing = paired.get(column["key"])
        if column["key"] in matched or pairing is None:
            continue
        held_as = pairing.was
        found_column = found.column(held_as)
        if (
            found_column is None
            or held_as in named_in_form
            or held_as in claimed
            or held_as in identity
        ):
            continue
        matched[column["key"]] = (found_column, held_as)
        claimed.add(held_as)
        taken.append(pairing)
    # The store's own columns are no extras.
    own = {column.name for column in expected.columns} - form_columns
    uncounted = not set(identity) <= {column.name for column in found.columns}
    live: list[dict[str, Any]] = []
    for column in table["columns"]:
        if column["key"] not in matched:
            matcher.differ(
                table["key"], column["key"], "missing", f"the database has no {column['name']}"
            )
            continue
        found_column, was = matched[column["key"]]
        quotes = UNCOUNTED if uncounted else found_column.quotes
        wanted_column = expected.c[column["name"]]
        # Of the form's type but holding less than the store's (a REAL for a Decimal): a type
        # the plan changes, as one of another kind is.
        holds_less = FORM_TYPES.get(found_column.kind) == column["type"] and any(
            kind == "type"
            for kind, _ in column_problems(wanted_column, found_column, matcher.dialect)
        )
        planned = _live_column(
            found_column,
            column["key"],
            holds_less=holds_less,
            reference=bool(column.get("reference")),
        )
        live.append(planned)
        matcher.count((table["key"], column["key"]), quotes)
        if was is not None:
            matcher.differ(table["key"], column["key"], "renamed", f"the database names it {was}")
        if planned["type"] != column["type"]:
            new = wanted_column.type.compile(dialect=matcher.dialect)
            matcher.differ(
                table["key"],
                column["key"],
                "type",
                f"the database holds it as {found_column.type}, not {new}" + held(quotes),
            )
        matcher.column_checks(
            table["key"],
            column["key"],
            wanted_column,
            found_column,
            f"{found.name}.{found_column.name}",
            quotes=quotes,
        )
    # A table keyed by the identity alone is one row per quote, by one more column many.
    many = len(keyed) > 0
    rows_differ = many != (table["rows"] == "many")
    for found_column in found.columns:
        if found_column.name in claimed or found_column.name in own:
            continue
        key = f"{_THE_DATABASE_S}{found_column.name}"
        matcher.extras.append(
            Extra(found.name, found_column.name, table["key"], found_column.quotes)
        )
        live.append(_live_column(found_column, key))
        matcher.count((table["key"], key), UNCOUNTED if uncounted else found_column.quotes)
    matcher.own_columns(table["key"], expected, found, form_columns)
    matcher.not_null_extras(table["key"], found, claimed | own)
    # The key compared under the form's names: a column paired as renamed keys as its new name.
    renamed = {
        known_as: column["name"]
        for column in table["columns"]
        if column["key"] in matched and (known_as := matched[column["key"]][1]) is not None
    }
    # The reference's name with them, on both ends of each foreign key: a store that
    # differs only in what it names the reference shows that rename and nothing else.
    as_named = _as_named(
        replace(found, primary_key=tuple(renamed.get(name, name) for name in found.primary_key)),
        local if reference_column is not None else None,
        wanted_reference,
        matcher.identity.reference,
    )
    for kind, said in table_problems(expected, as_named):
        if not rows_differ:
            matcher.note(table["key"], None, kind, f"{found.name} {said}")
    matcher.tables.append(
        {
            "key": table["key"],
            "name": found.name,
            "rows": "many" if many else "one",
            "columns": live,
        }
    )
    matcher.count((table["key"], None), UNCOUNTED if uncounted else found.quotes)
    return taken
