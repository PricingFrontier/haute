"""All a quote holds in the store's database, whatever form reads it (specs/workbench).

An app reads a quote by its own form. A release since the quote was saved can have taken a column
off the form, numbered an index or put its values in another order, and the sheets then show the
quote so; what it was saved with is in its rows all the same. Whoever has to have all of it reads
those: the history (:func:`all_held`), before a write that leaves none of it; and the impact report,
which gives staging's app a quote of production's (:class:`HeldQuote`) for it to open as
production's store would once it has staging's form (:func:`opened_by`). Bringing a database to a
form is the exported script's to do, so what becomes of each column there is what that script's own
plan (:mod:`._compare`) says, and a quote it leaves something to be done by hand for is not opened.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from sqlalchemy import Column, Connection, MetaData, Table, inspect, select
from sqlalchemy.types import NullType, TypeEngine

from haute._json_safe import carried_whole, to_json_safe
from haute._quote_store._catalogue import (
    Catalogue,
    CatalogueColumn,
    CatalogueTable,
    read_catalogue,
)
from haute._quote_store._compare import FORM_TYPES, additions_plan, compare
from haute._quote_store._migrate import converted
from haute._quote_store._providers import PROVIDERS, VIEW_DEFINITION, hiding, lacking
from haute._quote_store._review import TYPES, ReviewChange, review_plan
from haute._quote_store._rows import Rows, Values, in_sheet_order, opened, version_inputs
from haute._quote_store._schema import (
    ACTIVITY_TABLE,
    KEPT_TYPES,
    StoreSchema,
    fits_an_index,
    is_store_column,
)
from haute._quote_store._store import QuoteNotOpenedError, QuoteStoreError
from haute._workbench_form import QUOTE_DETAILS_NAME, FormSpec, SchemaTable

# ── What the database holds ─────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class DroppedTable:
    """A table of the database that keeps quotes and is none of the form's, as one a release has
    dropped since is, with what it calls a quote's reference and option."""

    found: CatalogueTable
    identity: tuple[str, str]


def dropped_tables(connection: Connection, schema: StoreSchema) -> list[DroppedTable]:
    """The tables of the database that keep quotes and are none of *schema*'s: refused where the
    app's sign-in may not read one, or may not be shown each there is, as the write they are read
    before would leave what the quote holds there kept nowhere."""
    sql_schema = schema.metadata.schema
    if (hidden_in := hiding(connection, sql_schema)) is not None:
        raise _not_kept(_unseen(hidden_in))
    ours = {ACTIVITY_TABLE, *(stored.table.name for stored in schema.tables)}
    others = [
        name for name in inspect(connection).get_table_names(schema=sql_schema) if name not in ours
    ]
    if not others:
        return []
    catalogue = read_catalogue(connection, sql_schema, [QUOTE_DETAILS_NAME, *others])
    identity = catalogue.identity()
    keeping = [
        DroppedTable(found, names)
        for found in catalogue.tables
        if found.name in others and (names := identity.of(found)) is not None
    ]
    unread = _unread(connection, sql_schema, [table.found.name for table in keeping])
    if unread:
        raise _not_kept(_unreadable(", ".join(unread)))
    return keeping


def _unread(connection: Connection, sql_schema: str | None, names: Iterable[str]) -> list[str]:
    """Those of the tables *names* that the app's sign-in may not read."""
    return [
        name for name, _ in lacking(connection, sql_schema, [(each, "SELECT") for each in names])
    ]


def _unreadable(tables: str) -> str:
    """Why nothing can be said of *tables*, which the app's sign-in may not read."""
    return (
        f"the app's sign-in may not read {tables}, which its form does not have. Ask the "
        "database's owners to grant it SELECT there."
    )


def _unseen(sql_schema: str) -> str:
    """Why nothing can be said of a table that the app's sign-in may not be shown."""
    return (
        f"the app's sign-in may not see every table of the schema {sql_schema}. Ask the "
        f"database's owners to grant it {VIEW_DEFINITION} there."
    )


def _not_kept(why: str) -> QuoteStoreError:
    """The refusal of a write whose row of the history would leave out something the quote holds."""
    return QuoteStoreError(f"Not done, as the history could not keep all the quote holds: {why}")


def all_held(
    connection: Connection,
    schema: StoreSchema,
    quote: tuple[str, int],
    dropped: Iterable[DroppedTable],
) -> dict[str, list[dict[str, Any]]]:
    """All the *quote*, by its reference and option, holds, by table, each value as JSON holds it,
    a day or a time its ISO text: its rows of the form's tables, with every other column the
    database holds beside, an output the form has dropped since being one, which the next save
    clears; and its rows of the tables *dropped* from the form, which a release whose form still has
    them writes over."""
    held: dict[str, Rows] = {}
    for stored in schema.tables:
        name = stored.table.name
        rows = _rows_of(connection, schema, name, schema.held[name], schema.identity, quote)
        held[name] = in_sheet_order(stored.form, rows)
    for table in dropped:
        found = table.found
        rows = _rows_of(connection, schema, found.name, found.columns, table.identity, quote)
        if rows:
            held[found.name] = rows
    return _as_json(held)


def _as_json(held: Mapping[str, Rows]) -> dict[str, list[dict[str, Any]]]:
    return {name: [to_json_safe(row) for row in rows] for name, rows in held.items()}


def _rows_of(
    connection: Connection,
    schema: StoreSchema,
    name: str,
    columns: Iterable[CatalogueColumn],
    identity: tuple[str, str],
    quote: tuple[str, int],
) -> Rows:
    """Each row the database's table *name* holds of *quote*, by the two columns *identity* names,
    with all of its *columns*, one of a kind the store writes read as it reads one. In one
    statement: a write between two could take off a row that the first had read."""
    types: dict[str, TypeEngine[Any]] = dict(
        zip(identity, (schema.details.table.c[each].type for each in schema.identity), strict=True)
    )
    table = Table(
        name,
        MetaData(schema=schema.metadata.schema),
        *(Column(each.name, types.get(each.name) or _type_of(each)) for each in columns),
    )
    mine = (table.c[column] == part for column, part in zip(identity, quote, strict=True))
    return [dict(row) for row in connection.execute(select(table).where(*mine)).mappings()]


def _type_of(column: CatalogueColumn) -> TypeEngine[Any]:
    """The type the store reads *column* as: none, for one of a kind it never writes."""
    kept = KEPT_TYPES.get(column.kind)
    return NullType() if kept is None else kept()


# ── Given to another app ────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class HeldTables:
    """The tables a store's database can hold a quote's rows in, as another app's form asks."""

    #: As the database has them: its own form's, and those asked for that it holds.
    catalogue: Catalogue
    #: Each asked for whose rows cannot be given, with why.
    unread: Mapping[str, str]


def held_tables(connection: Connection, schema: StoreSchema, asked: Collection[str]) -> HeldTables:
    """The tables of the database that a form with *schema*'s tables and those *asked* for opens a
    quote from. One asked for that the database holds none of is none of them, and one it has under
    the name in another case is, by its own. Where the app's sign-in may not read one, or may not be
    shown whether there is one, or the one there holds a quote's reference in no column that can be
    told, it is unread, which says so."""
    sql_schema = schema.metadata.schema
    ours = {stored.table.name for stored in schema.tables}
    wanted = {name.casefold(): name for name in asked if name not in ours}
    found = {
        name: wanted[name.casefold()]
        for name in (inspect(connection).get_table_names(schema=sql_schema) if wanted else ())
        if name not in ours and name.casefold() in wanted
    }
    unread: dict[str, str] = {}
    absent = {*wanted.values()} - {*found.values()}
    if absent and (hidden_in := hiding(connection, sql_schema)) is not None:
        unread = dict.fromkeys(sorted(absent), _unseen(hidden_in))
    for name in _unread(connection, sql_schema, found):
        unread[found.pop(name)] = _unreadable(name)
    catalogue = read_catalogue(connection, sql_schema, [*ours, *found])
    identity = catalogue.identity()
    for table in catalogue.tables:
        if table.name in found and identity.of(table) is None:
            unread[found.pop(table.name)] = (
                f"which column of the table {table.name} there holds a quote's reference cannot be "
                "told."
            )
    given = (table for table in catalogue.tables if table.name in ours or table.name in found)
    return HeldTables(Catalogue(tuple(given)), unread)


def held_rows(
    connection: Connection, schema: StoreSchema, tables: Catalogue, quote: tuple[str, int]
) -> dict[str, list[dict[str, Any]]]:
    """What the *quote*, by its reference and option, holds in each of the database's *tables*, as
    JSON holds it, of the columns a form can have: none the store keeps of a quote for itself, as
    who saved it, and none of a kind no store writes, as one the database's owners gave a table for
    their own use may be."""
    held: dict[str, Rows] = {}
    identity = tables.identity()
    for table in tables.tables:
        columns = [
            column
            for column in table.columns
            if column.kind in KEPT_TYPES and not is_store_column(table.name, column.name)
        ]
        names = identity.of(table) or schema.identity
        held[table.name] = _rows_of(connection, schema, table.name, columns, names, quote)
    return _as_json(held)


@dataclass(frozen=True, slots=True)
class HeldQuote:
    """All a store's database holds of a quote, whatever its own app's form shows of that, for
    another app to open by its own (:func:`opened_by`)."""

    #: The engine the database is on, by its provider's name.
    provider: str
    tables: HeldTables
    #: Its rows by table (:func:`held_rows`).
    rows: Mapping[str, Rows]
    #: The version of the policy an MTA or a cancellation changes, as ``QuoteBook.previous`` gives
    #: it but for each version's inputs, which are its rows; None for a quote that changes none.
    previous: Mapping[str, Any] | None


# ── Opened by another form ──────────────────────────────────────────────────


def opened_by(form: FormSpec, held: HeldQuote) -> tuple[Values, dict[str, Any] | None]:
    """What the sheets of *form* hold of a quote another app's store *held*, and the version of the
    policy it changes as a request holds it (``PREVIOUS_KEY``), None for one that changes none: as
    that store would open them once the SQL exported to bring its database to this form had run.
    :class:`QuoteNotOpenedError` where that SQL leaves what the quote will hold to be done by hand,
    would stop at a value of it, or renames the quote's reference, which hangs on tables that *held*
    does not give."""
    script = _Script(form, held)

    def version(given: Mapping[str, Any]) -> dict[str, Any]:
        return {**given, "inputs": version_inputs(form, script.leaves(given["inputs"]))}

    values, _ = opened(form, script.leaves(held.rows))
    if held.previous is None:
        return values, None
    versions = [version(each) for each in held.previous.get("versions", ())]
    return values, {**version(held.previous), "versions": versions}


#: The steps of the script that put right each way a database differs from a form in what its rows
#: hold. Any other way, as a column that takes no null, says nothing of that.
_PUTS_RIGHT: Mapping[str, frozenset[str]] = {
    "missing": frozenset({"create table", "add column"}),
    "renamed": frozenset({"rename key"}),
    "type": frozenset({"retype column", "rekey table"}),
    "rows": frozenset(),
}


def _as_held(kind: str, value: Any) -> Any:
    """*value*, which JSON holds, as a database holds it in a column of *kind*, a day its ISO text:
    :class:`ValueError` for what no such column holds."""
    match kind, value:
        case "boolean", bool():
            return value
        case "integer" | "float", bool():
            pass
        case "integer", int():
            return value
        case "integer", str() if (number := carried_whole(value)) is not None:
            return number
        case "float", int() | float():
            return float(value)
        case "string", str():
            return value
        case "date", str():
            return date.fromisoformat(value).isoformat()
    raise ValueError(f"No column of the kind {kind} holds it.")


class _Script:
    """What the SQL exported to bring the database of a quote's store to *form* makes of the rows
    *held* there: its own plan says what each step of it does, and this does that to a row."""

    def __init__(self, form: FormSpec, held: HeldQuote) -> None:
        provider = PROVIDERS[held.provider]
        self._form = form
        self._dialect = provider.dialect
        self._unread = held.tables.unread
        self._catalogue = held.tables.catalogue
        named = self._catalogue.identity().reference
        if named is not None and named != form.reference:
            # All else it does to a table goes by that table alone. This, one that neither form has
            # stops too, in every table, by holding a column of the new name.
            raise QuoteNotOpenedError(
                f"The release renames the quote's reference from {named} to {form.reference}. Its "
                "exported SQL does that in every table of the database, or in none where one has "
                f"another column {form.reference}, so what the quote will hold is not known."
            )
        comparison = compare(form, self._catalogue, provider=provider)
        script = additions_plan(form, self._catalogue, comparison)
        #: Each change it makes, by the form's names for what that makes.
        self._steps: dict[tuple[str, str | None], ReviewChange] = {
            (change.table, change.column): change
            for change in review_plan(script, form, provider, additions_only=True)
            if change.disposition == "sql"
        }
        #: Each table it keys by another of its columns, by the two: the old one stays, a column
        #: like any other, and each is compared as that.
        self._rekeyed = {
            change.table: {str(change.was): str(change.column)}
            for change in self._steps.values()
            if change.kind == "rekey table"
        }
        if self._rekeyed:
            tables = (self._keyed(table) for table in self._catalogue.tables)
            comparison = compare(form, Catalogue(tuple(tables)), provider=provider)
        #: What it leaves to be done by hand of each of the form's tables, the first of it said.
        self._left: dict[str, str] = {}
        for each in comparison.differences:
            if each.table is None or each.kind not in _PUTS_RIGHT:
                continue
            step = self._steps.get((each.table, each.column))
            if step is None or step.kind not in _PUTS_RIGHT[each.kind]:
                said = each.message if each.column is None else f"{each.column}: {each.message}"
                self._left.setdefault(each.table, said)

    def _keyed(self, table: CatalogueTable) -> CatalogueTable:
        """*table*, of the database, by the key the script gives it."""
        by = self._rekeyed.get(table.name, {})
        return replace(table, primary_key=tuple(by.get(name, name) for name in table.primary_key))

    def leaves(self, tables: Mapping[str, Rows]) -> dict[str, Rows]:
        """The rows it leaves in the form's tables of all a quote or a version of its policy holds,
        *tables* by name."""
        return {
            table.name: self._rows(table, tables.get(table.name, []))
            for table in self._form.data_schema.tables
        }

    def _rows(self, table: SchemaTable, held: Rows) -> Rows:
        if table.name in self._unread:
            raise QuoteNotOpenedError(
                f"What the quote holds in {table.name} is not known: {self._unread[table.name]}"
            )
        found = self._catalogue.table(table.name)
        if table.name in self._left and (held or found is None):
            raise QuoteNotOpenedError(
                f"The release changes {table.name} in a way its exported SQL leaves to be done by "
                f"hand ({self._left[table.name]}), so what the quote will hold there is not known."
            )
        if found is None:
            return []
        rows = in_sheet_order(table, [self._row(table, found, row) for row in held])
        for index in self._rekeyed.get(table.name, {}).values():
            keys = [row[index] for row in rows]
            if None in keys or len({*keys}) < len(keys):
                raise self._stops(table, index, "a value missing or held twice")
            texts = (key for key in keys if isinstance(key, str))
            if not all(fits_an_index(key, self._dialect) for key in texts):
                raise self._stops(table, index, "a value longer than an index takes")
        return rows

    def _row(
        self, table: SchemaTable, found: CatalogueTable, held: Mapping[str, Any]
    ) -> dict[str, Any]:
        """*held*, a row of the database's table *found*, as the script leaves it in *table*'s
        columns: under the names this form has, each value as its column's type."""
        row: dict[str, Any] = {}
        for column in table.columns:
            step = self._steps.get((table.name, column.name))
            if step is not None and step.kind == "add column":
                row[column.name] = None
                continue
            name = column.name
            if step is not None and step.kind == "rename key":
                name = str(step.was)
            source = found.column(name)
            assert source is not None
            row[column.name] = self._value(table, column.name, column.type, source, held)
        return row

    def _value(
        self,
        table: SchemaTable,
        name: str,
        to: str,
        source: CatalogueColumn,
        held: Mapping[str, Any],
    ) -> Any:
        """What the script leaves in *table*'s column *name*, of the type *to*, of what the row
        *held* has in the database's column *source*."""
        type_ = FORM_TYPES.get(source.kind)
        if type_ is None:
            if source.name in held and held[source.name] is None:
                return None
            raise QuoteNotOpenedError(
                f"The database holds {table.name}.{name} as {source.type}, a type no form has, so "
                "what the quote will hold there is not known."
            )
        value = held.get(source.name)
        if value is None:
            return None
        try:
            value = _as_held(source.kind, value)
        except ValueError:
            raise QuoteNotOpenedError(
                f"The value given for {table.name}.{name} is none that {source.type} holds."
            ) from None
        try:
            return converted(value, type_, to, self._dialect)
        except ValueError:
            what = f"a value that does not convert to {TYPES[to]}"
            raise self._stops(table, name, what) from None

    def _stops(self, table: SchemaTable, column: str, what: str) -> QuoteNotOpenedError:
        return QuoteNotOpenedError(
            f"{table.name}.{column} holds {what}, at which the release's exported SQL stops."
        )
