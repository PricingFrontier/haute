"""All a quote holds in the store's database, whatever form reads it (specs/workbench).

An app reads a quote by its own form. A release since the quote was saved can have taken a column
off the form, numbered an index or put its values in another order, and the sheets then show the
quote so; what it was saved with is in its rows all the same. Whoever has to have all of it reads
those (:func:`all_held`): the history, before a write that leaves none of it; and the impact
report, which gives staging's app a quote of production's (``QuoteBook.held``) for it to open as
production's store would once it has staging's form (:func:`opened_by`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import (
    Column,
    Connection,
    MetaData,
    Select,
    Table,
    inspect,
    literal_column,
    select,
)

from haute._json_safe import to_json_safe
from haute._quote_store._catalogue import CatalogueTable, read_catalogue
from haute._quote_store._providers import VIEW_DEFINITION, hiding, lacking
from haute._quote_store._rows import Rows, Values, in_sheet_order, opened, version_inputs
from haute._quote_store._schema import ACTIVITY_TABLE, KEPT_TYPES, StoreSchema, is_store_column
from haute._quote_store._store import QuoteStoreError
from haute._workbench_form import QUOTE_DETAILS_NAME, FormSpec, SchemaColumn
from haute._workbench_tables import sheet_cell, typed_cell

# ── What the database holds ─────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class DroppedTable:
    """A table of the database that keeps quotes and is none of the form's, as one a release has
    dropped since is."""

    found: CatalogueTable
    #: What it calls a quote's reference and option.
    identity: tuple[str, str]

    @property
    def key(self) -> str | None:
        """What a row of it is known by within its quote; None where a quote has one."""
        return next((name for name in self.found.primary_key if name not in self.identity), None)


def dropped_tables(
    connection: Connection, schema: StoreSchema, *, every: bool = True
) -> list[DroppedTable]:
    """The tables of the database that keep quotes and are none of *schema*'s. With *every*,
    refused where the app's sign-in may not read one, or may not be shown each there is; without,
    those it may read."""
    sql_schema = schema.metadata.schema
    if every and (hidden_in := hiding(connection, sql_schema)) is not None:
        raise _not_kept(f"see every table of the schema {hidden_in}", VIEW_DEFINITION)
    ours = {ACTIVITY_TABLE, *(stored.table.name for stored in schema.tables)}
    present = inspect(connection).get_table_names(schema=sql_schema)
    others = [name for name in present if name not in ours]
    if not others:
        return []
    catalogue = read_catalogue(connection, sql_schema, [QUOTE_DETAILS_NAME, *others])
    identity = catalogue.identity()
    keeping = [
        DroppedTable(found, names)
        for found in catalogue.tables
        if found.name in others and (names := identity.of(found)) is not None
    ]
    asked = [(table.found.name, "SELECT") for table in keeping]
    unread = [name for name, _ in lacking(connection, sql_schema, asked)]
    if unread and every:
        raise _not_kept(f"read {', '.join(unread)}, which the form no longer has", "SELECT")
    return [table for table in keeping if table.found.name not in unread]


def _not_kept(what: str, grant: str) -> QuoteStoreError:
    """The refusal of a write whose row of the history would leave out something the quote holds:
    *what* the app's sign-in may not do, and what to *grant* it for that."""
    return QuoteStoreError(
        "Not done, as the history could not keep all the quote holds: the app's sign-in may not "
        f"{what}. Ask the database's owners to grant it {grant} there."
    )


def all_held(
    connection: Connection,
    schema: StoreSchema,
    quote: tuple[str, int],
    known: Mapping[str, Sequence[Mapping[str, Any]]],
    dropped: Iterable[DroppedTable],
) -> dict[str, list[dict[str, Any]]]:
    """All the *quote*, by its reference and option, holds, by table, each value as JSON holds it,
    a day or a time its ISO text: its rows of the form's tables, *known* as the store reads them,
    with every other column the database holds beside, an output the form has dropped since being
    one, which the next save clears; and its rows of the tables *dropped* from the form, which a
    release whose form still has them writes over."""
    held: dict[str, list[dict[str, Any]]] = {}
    for stored in schema.tables:
        name, key = stored.form.name, [] if stored.index is None else [stored.index]
        every = {
            tuple(row[part] for part in key): row
            for row in _whole_rows(connection, stored.table, schema.identity, quote, key)
        }
        held[name] = [{**every[tuple(row[part] for part in key)], **row} for row in known[name]]
    for table in dropped:
        found, identity = table.found, table.identity
        named = dict.fromkeys((*identity, *found.primary_key))
        columns: list[Column[Any]] = [Column(name) for name in named]
        whole = Table(found.name, MetaData(schema=schema.metadata.schema), *columns)
        rows = _whole_rows(connection, whole, identity, quote, found.primary_key)
        if rows:
            held[found.name] = rows
    return {name: [to_json_safe(row) for row in rows] for name, rows in held.items()}


def held_by_forms(
    connection: Connection,
    schema: StoreSchema,
    quote: tuple[str, int],
    known: Mapping[str, Sequence[Mapping[str, Any]]],
    dropped: Iterable[DroppedTable],
) -> dict[str, list[dict[str, Any]]]:
    """What :func:`all_held` answers, of the columns a form can have: none the store keeps of a
    quote for itself, as who saved it, and none of a kind no store writes, as one the database's
    owners gave a table for their own use may be."""
    dropped = list(dropped)
    columns = {**schema.held, **{table.found.name: table.found.columns for table in dropped}}
    held = {}
    for name, rows in all_held(connection, schema, quote, known, dropped).items():
        ours = [
            column.name
            for column in columns[name]
            if column.kind in KEPT_TYPES and not is_store_column(name, column.name)
        ]
        held[name] = [{column: row[column] for column in ours} for row in rows]
    return held


def _whole_rows(
    connection: Connection,
    table: Table,
    identity: tuple[str, str],
    quote: tuple[str, int],
    order: Iterable[str],
) -> list[dict[str, Any]]:
    """Every column of each row *table* holds of *quote*, by the two columns *identity* names, in
    the *order* of its columns named."""
    query: Select[Any] = (
        select(literal_column("*"))
        .select_from(table)
        .where(*(table.c[name] == part for name, part in zip(identity, quote, strict=True)))
        .order_by(*(table.c[name] for name in order))
    )
    return [dict(row) for row in connection.execute(query).mappings()]


# ── Opened by another form ──────────────────────────────────────────────────


def opened_by(
    form: FormSpec, held: Mapping[str, Any], dialect: str
) -> tuple[Values, dict[str, Any] | None]:
    """What the sheets of *form* hold of a quote another app's store *held* (``QuoteBook.held``),
    and the version of the policy it changes as a request holds it (``PREVIOUS_KEY``), None for one
    that changes none: as that store would open them once it had this form, its database one of
    *dialect*."""

    def rows(tables: Mapping[str, Rows]) -> dict[str, Rows]:
        return _rows_of(form, tables, held["reference"], held["keys"], dialect)

    def version(given: Mapping[str, Any]) -> dict[str, Any]:
        return {**given, "inputs": version_inputs(form, rows(given["inputs"]))}

    values, _ = opened(form, rows(held["rows"]))
    previous = held["previous"]
    if previous is None:
        return values, None
    return values, {**version(previous), "versions": [*map(version, previous["versions"])]}


def _rows_of(
    form: FormSpec,
    tables: Mapping[str, Rows],
    reference: str,
    keys: Mapping[str, str],
    dialect: str,
) -> dict[str, Rows]:
    """The rows of *form*'s tables of all a quote holds in a database, *tables* by name, whose
    quotes it calls by *reference* and a many-row table's rows by the column of *keys*, as the store
    of *form* reads them there once the script its change of schema comes with has run: under the
    names this form has for those two, which that renames, whatever other column was under them;
    each value as its column's type (:func:`_as_type`); and in the order of their sheet. Refused for
    a table that holds many rows of a quote where this form's holds one, or one where it holds many:
    no script changes that, so nothing says what the quote will hold in it."""
    ours: dict[str, Rows] = {}
    for table in form.data_schema.tables:
        given, key, index = tables.get(table.name, []), keys.get(table.name), table.index
        if given and (key is None) != (index is None):
            was, now = ("one row", "many") if key is None else ("many rows", "one")
            raise QuoteStoreError(
                f"The quote's store holds {was} of {table.name} per quote and this release {now}."
            )
        renamed = {reference: form.reference}
        if key is not None and index is not None:
            renamed[key] = index.name
        columns = {column.name: column for column in table.columns}
        rows = []
        for held in given:
            row = {
                name: value
                for name, value in held.items()
                if name not in renamed and name not in renamed.values()
            }
            row |= {name: held[was] for was, name in renamed.items() if was in held}
            for name in columns.keys() & row.keys():
                row[name] = _as_type(columns[name], row[name], dialect)
            rows.append(row)
        ours[table.name] = in_sheet_order(table, rows)
    return ours


#: What a database converts to true and to false in a column made True/false.
_TRUTHS = {1: True, "1": True, "true": True, 0: False, "0": False, "false": False}


def _as_type(column: SchemaColumn, value: Any, dialect: str) -> Any:
    """*value*, which a database of *dialect* holds, as it is once that column has the type of
    *column*. What does not convert, which stops the script that would, is left for the Workbench
    Input to refuse."""
    if value is None:
        return None
    if column.type == "bool":
        return _TRUTHS.get(value.lower() if isinstance(value, str) else value, value)
    if isinstance(value, bool):
        value = (
            str(value).lower() if dialect == "postgresql" and column.type == "str" else int(value)
        )
    if column.type == "str":
        return sheet_cell(column, value)
    if column.type == "date":
        return value
    if isinstance(value, str):
        return typed_cell(column, value)
    if column.type == "float":
        return float(value)
    return int(value) if isinstance(value, float) and value.is_integer() else value
