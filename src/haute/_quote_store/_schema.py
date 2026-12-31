"""The quote store's tables, derived from the form (specs/workbench).

Each table of the form's schema is a SQL table of the same name: ``quote_details``, every
input table and every output table, its columns the schema's under their names and in their
types. Every column of the project's own is nullable, so a draft saves with any of them
empty. Each row holds the quote's identity, its reference under the name the form gives it
(``quote_reference`` until renamed) and ``quote_option``, and a
row of a many-row table its index too, the form's column numbering its rows, under the
project's name for it. The identity, with the index in a many-row table, is each table's
primary key, and each table's
identity refers to its quote's ``quote_details`` row. Beside the form's tables the store
keeps ``haute_activity``, a row for each thing done to a quote; a database records nothing of
its tables' shape. ``quote_details`` holds the store's own columns besides the form's
(:data:`STORE_COLUMNS`), which no request holds.
"""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, get_args

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Dialect,
    Double,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import mssql
from sqlalchemy.types import TypeDecorator, TypeEngine

from haute._quote_store._catalogue import CatalogueColumn
from haute._typed_numbers import read_typed_whole
from haute._workbench_form import (
    INDEX_TEXT_LENGTH,
    INDEX_TEXT_UTF16_LENGTH,
    QUOTE_DETAILS_NAME,
    QUOTE_OPTION,
    ColumnType,
    FormSpec,
    ReferenceFormat,
    SchemaTable,
    identity_names,
    table_reference,
    utf16_units,
)

#: Haute's own table: what was done to each quote.
ACTIVITY_TABLE = "haute_activity"

#: How a quote that is never bound ends: the insurer will not offer the risk, or the insured did
#: not take what was offered.
Outcome = Literal["declined", "not_taken_up"]
#: A quote's stage: draft, final, bound or closed, at its outcome; or, an MTA's or a
#: cancellation's, quote or actioned.
Stage = Literal["draft", "final", "bound", "quote", "actioned", "declined", "not_taken_up"]
#: The stages of the versions of a policy: neither takes a save, and a bound one an amendment
#: alone.
LOCKED_STAGES: tuple[Stage, ...] = ("bound", "actioned")
#: The stages of a quote that will not be bound, which holds what it held.
CLOSED_STAGES: tuple[Outcome, ...] = get_args(Outcome)

#: The longest reference a quote keys, its option's place, a principal, a release, a stage,
#: a relation and an operation key.
REFERENCE_LENGTH = 40
PRINCIPAL_LENGTH = 320
RELEASE_LENGTH = 200
STAGE_LENGTH = 20
RELATION_LENGTH = 20
ACTION_LENGTH = 20
OPERATION_LENGTH = 64
#: A quote's name is at most this long, wherever it is saved.
NAME_LENGTH = 200
#: The collation SQL Server compares the identity and Haute's other exact texts under: by
#: code point, so ``ABC-1`` and ``abc-1`` are two quotes whatever the database's default.
EXACT_COLLATION = "Latin1_General_100_BIN2"


class UtcDateTime(TypeDecorator[datetime]):
    """A moment in UTC, held without its zone and read back with it, on every engine: to the
    microsecond on SQL Server, as ``DATETIME2(6)``."""

    impl = DateTime
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "mssql":
            return dialect.type_descriptor(mssql.DATETIME2(precision=6))
        return dialect.type_descriptor(DateTime())

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("The quote store holds moments with their time zone.")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: Any, dialect: Dialect) -> datetime | None:
        return None if value is None else value.replace(tzinfo=UTC)


def _text() -> TypeEngine[Any]:
    """Text of any length: ``NVARCHAR(max)`` on SQL Server, whose ``TEXT`` is gone."""
    return Text().with_variant(mssql.NVARCHAR(None), "mssql")


def _exact(length: int) -> TypeEngine[Any]:
    """Text of at most *length* characters that the store compares exactly: on SQL Server
    ``NVARCHAR`` of twice as many UTF-16 units, so any *length* characters fit, under
    :data:`EXACT_COLLATION`."""
    return String(length).with_variant(
        mssql.NVARCHAR(2 * length, collation=EXACT_COLLATION), "mssql"
    )


def _double() -> TypeEngine[Any]:
    return Double().with_variant(mssql.FLOAT(53), "mssql")


def _date() -> TypeEngine[Any]:
    """A day: ``DATE`` on SQL Server too, which a dialect not yet connected renders as
    ``DATETIME``."""
    return Date().with_variant(mssql.DATE(), "mssql")


#: Each column type's SQL type in the store, pinned on each engine so the SQL a plan prints
#: is the SQL the connected engine runs.
_TYPES: dict[ColumnType, Callable[[], TypeEngine[Any]]] = {
    "int": BigInteger,
    "float": _double,
    "str": _text,
    "bool": Boolean,
    "date": _date,
}


def column_type(kind: ColumnType | str) -> TypeEngine[Any]:
    """The store's SQL type for a column of the form's type *kind*."""
    return _TYPES[kind]()  # type: ignore[index]


#: quote_details' columns the app sets whose greatest length is known: the stage, who it is with
#: and who made and changed it.
_BOUNDED_DETAILS: dict[str, Callable[[], TypeEngine[Any]]] = {
    "stage": lambda: _exact(STAGE_LENGTH),
    "assignee": lambda: _exact(PRINCIPAL_LENGTH),
    "created_by": lambda: _exact(PRINCIPAL_LENGTH),
    "modified_by": lambda: _exact(PRINCIPAL_LENGTH),
}


#: quote_details' columns the app sets on every write, never null.
_SET_DETAILS = frozenset(
    {"stage", "assignee", "archived", "created_date", "created_by", "modified_date", "modified_by"}
)


class IntegerReference(TypeDecorator[str]):
    """Bind canonical app addresses as BIGINT. Read addresses without losing digits in JS."""

    impl = BigInteger
    cache_ok = True
    # Addresses also name older quotes, so only enforce the storage type here.
    _format = ReferenceFormat(type="int")

    def process_bind_param(self, value: str | None, dialect: Dialect) -> int | None:
        if value is None:
            return None
        from haute._quote_store._store import InvalidReferenceError

        text = str(value)
        if self._format.problem(text):
            raise InvalidReferenceError("Invalid Integer quote reference.")
        whole = read_typed_whole(text)
        assert whole is not None  # The format check allows only decimal digits.
        return whole

    def process_result_value(self, value: Any, dialect: Dialect) -> str | None:
        return None if value is None else str(value)


def _reference(kind: ColumnType = "str") -> TypeEngine[Any]:
    return IntegerReference() if kind == "int" else _exact(REFERENCE_LENGTH)


def _index_text() -> TypeEngine[Any]:
    """An exact Text index within both the character and complete SQL Server key budgets."""
    return String(INDEX_TEXT_LENGTH).with_variant(
        mssql.NVARCHAR(INDEX_TEXT_UTF16_LENGTH, collation=EXACT_COLLATION), "mssql"
    )


def fits_an_index(value: str, dialect: str) -> bool:
    """Whether the column of a Text index (:func:`_index_text`) takes *value* on the engine of the
    SQL *dialect*, whatever another's takes: what the app takes is within all of them
    (:func:`haute._workbench_form.index_text_limit`)."""
    if dialect == "mssql":
        return utf16_units(value) <= INDEX_TEXT_UTF16_LENGTH
    return len(value) <= INDEX_TEXT_LENGTH


#: The store's own columns of quote_details, in order: each one's name, type and whether it
#: may be null, as one added since the store's first release is, for the rows before it. None
#: of them is the form's, and no request holds them.
STORE_COLUMNS: tuple[tuple[str, Callable[[], TypeEngine[Any]], bool], ...] = (
    ("quote_version", BigInteger, False),
    ("saved_at", UtcDateTime, False),
    ("saved_by", lambda: _exact(PRINCIPAL_LENGTH), False),
    ("priced_release", lambda: _exact(RELEASE_LENGTH), True),
    ("source_reference", _reference, True),
    ("source_option", BigInteger, True),
    ("source_relation", lambda: _exact(RELATION_LENGTH), True),
    # The quote's version when what it holds last changed, and its source's as it was made.
    ("content_version", BigInteger, True),
    ("source_version", BigInteger, True),
    # Which of its reference's terms the quote is of, from 1.
    ("term", BigInteger, True),
    ("handover_note", _text, True),
    ("note_by", lambda: _exact(PRINCIPAL_LENGTH), True),
    ("note_at", UtcDateTime, True),
    # An MTA's or a cancellation's effective_date and cancelled_from_inception as its
    # transaction_details holds them, null on any other entry: written with them by every write
    # that does, so that what lists quotes reads quote_details alone.
    ("change_date", _date, True),
    ("change_from_inception", Boolean, True),
)
STORE_COLUMN_NAMES: frozenset[str] = frozenset(name for name, _, _ in STORE_COLUMNS)


def is_store_column(table: str, column: str | None) -> bool:
    """Whether *column* of *table*, by their names, is one the store keeps beside the form's:
    any of ``haute_activity``'s, or one of :data:`STORE_COLUMNS`."""
    return column is not None and (
        table == ACTIVITY_TABLE or (table == QUOTE_DETAILS_NAME and column in STORE_COLUMN_NAMES)
    )


def _named(kind: str, table_name: str) -> str:
    """A constraint's or index's name made from its table's name when Haute creates the
    table. Nothing looks one up by its name afterwards, so a store whose names were made
    otherwise, from the ids an earlier Haute gave its tables, opens and saves as it did."""
    return f"haute_{kind}_{hashlib.sha1(table_name.encode('utf-8')).hexdigest()[:12]}"


@dataclass(frozen=True, slots=True)
class StoredTable:
    """A table of the form's schema as the store holds it."""

    form: SchemaTable
    table: Table

    @property
    def many(self) -> bool:
        return self.form.rows == "many"

    @property
    def index(self) -> str | None:
        """The name of a many-row table's index, the column after the identity in its
        primary key; None for a one-row table."""
        index = self.form.index
        return None if index is None else index.name


@dataclass(frozen=True, slots=True)
class StoreSchema:
    """The store's tables for one form: the form's tables in the schema's order, each known
    by its name, and Haute's activity."""

    metadata: MetaData
    tables: tuple[StoredTable, ...]
    activity: Table
    #: The name the form gives the quote's reference, the first column of every table's
    #: primary key and of ``haute_activity``'s reference to its quote.
    reference: str
    #: Each input table's columns the store holds that the form does not, by table name, each
    #: by its name and kind: what a quote's rows carry back to the save (READ-05).
    kept: Mapping[str, tuple[tuple[str, str], ...]] = field(default_factory=dict)
    #: The columns each of the store's tables held as it opened, by table name, for every one
    #: the database had: what a quote's read and save check its tables still hold.
    held: Mapping[str, tuple[CatalogueColumn, ...]] = field(default_factory=dict)

    @property
    def details(self) -> StoredTable:
        return self.by_name(QUOTE_DETAILS_NAME)

    @property
    def identity(self) -> tuple[str, str]:
        """The identity's two column names, the reference's then the option's."""
        return (self.reference, QUOTE_OPTION)

    def by_name(self, name: str) -> StoredTable:
        for stored in self.tables:
            if stored.form.name == name:
                return stored
        raise KeyError(name)


def structure(form: FormSpec) -> dict[str, Any]:
    """What of *form* decides the store's tables: each table's name and rows, and each
    column's name, type and whether it is the index, whatever its block, as the SQL Haute
    writes plans from it,
    each table and column under the ``key`` it is planned by, its name in the form (READ-23).
    Labels, rules and the sheets decide nothing there. ``reference`` is the name the form
    gives the quote's reference, which every table and ``haute_activity`` hold it under."""
    return {
        "reference": form.reference,
        "tables": [
            {
                "key": table.name,
                "name": table.name,
                "rows": table.rows,
                "columns": [
                    {
                        "key": column.name,
                        "name": column.name,
                        "type": column.type,
                        # Whether it is the index, not how it gets its values: the key
                        # column and its SQL type are the same whichever way it does.
                        "index": column.index is not None,
                        # Whether it is the quote's reference, which a plan pairs with a
                        # database's whatever either names it.
                        "reference": at == 0 and column.name == table_reference(table),
                    }
                    for at, column in enumerate(table.columns)
                ],
            }
            for table in form.data_schema.tables
        ],
    }


def store_schema(form: FormSpec, *, sql_schema: str | None = None) -> StoreSchema:
    """The store's tables for *form*: its tables, then ``haute_activity``, each in the SQL
    schema *sql_schema*, or the connection's default when it names none."""
    metadata = MetaData(schema=sql_schema)
    reference = form.reference
    tables = tuple(_stored(metadata, table, reference) for table in form.data_schema.tables)
    return StoreSchema(
        metadata=metadata,
        tables=tables,
        activity=_activity_table(metadata, reference, form.data_schema.reference_format.type),
        reference=reference,
    )


#: The SQL type each kind a kept column can be of is written as (``_catalogue.kind_of``): the
#: kinds of the types Haute gives a form's columns.
KEPT_TYPES: dict[str, Callable[[], TypeEngine[Any]]] = {
    "boolean": Boolean,
    "integer": BigInteger,
    "float": _double,
    "date": _date,
    "datetime": UtcDateTime,
    "string": _text,
}


def with_kept_columns(
    schema: StoreSchema, held: Mapping[str, tuple[CatalogueColumn, ...]]
) -> StoreSchema:
    """*schema* on a database whose tables hold the columns *held*, by table name, which each read
    and save of a quote checks they still do: with each input table's store-only columns among
    them read and written with its rows (READ-05).

    A column leaves the form but the SQL Haute writes keeps it, so a saved quote's values stay
    in it. A save deletes a quote's rows and writes them again, so its rows carry those values
    back, a former output's of an input table among them. ``quote_details`` is updated in
    place, and a table of outputs alone is written afresh by each pricing, so neither carries
    any; nor does a column of a kind Haute never writes.
    """
    kept: dict[str, tuple[tuple[str, str], ...]] = {}
    for stored in schema.tables:
        if not carries_kept(stored):
            continue
        carried = tuple(
            (column.name, column.kind)
            for column in held.get(stored.table.name, ())
            if column.kind in KEPT_TYPES and column.name not in stored.table.columns
        )
        for name, kind in carried:
            stored.table.append_column(Column(name, KEPT_TYPES[kind](), nullable=True))
        if carried:
            kept[stored.form.name] = carried
    return dataclasses.replace(schema, kept=kept, held=held)


def carries_kept(stored: StoredTable) -> bool:
    """Whether *stored*'s rows carry the values of the store's columns the form does not hold
    (:func:`with_kept_columns`): an input table's but ``quote_details``', which is updated in
    place."""
    return stored.form.has_inputs and stored.form.name != QUOTE_DETAILS_NAME


def _stored(metadata: MetaData, table: SchemaTable, reference: str) -> StoredTable:
    details = table.name == QUOTE_DETAILS_NAME
    names = identity_names(reference)
    columns: list[Column[Any]] = []
    for column in table.columns:
        identity = column.name in names
        if column.name == reference:
            sql_type: TypeEngine[Any] = _reference(column.type)
        elif details and column.name in _BOUNDED_DETAILS:
            sql_type = _BOUNDED_DETAILS[column.name]()
        else:
            sql_type = (
                _index_text()
                if column.index is not None and column.type == "str"
                else _TYPES[column.type]()
            )
        # The index keys a many-row table's rows with the identity, so it is never null.
        required = identity or column.index is not None or (details and column.name in _SET_DETAILS)
        columns.append(Column(column.name, sql_type, nullable=not required))
    keys = [reference, QUOTE_OPTION]
    if details:
        columns.extend(
            Column(
                name,
                _reference(table.inputs[0].type) if name == "source_reference" else kind(),
                nullable=nullable,
            )
            for name, kind, nullable in STORE_COLUMNS
        )
    elif table.index is not None:
        keys.append(table.index.name)
    constraints: list[Any] = [PrimaryKeyConstraint(*keys, name=_named("pk", table.name))]
    if details:
        constraints.append(
            Index(_named("ix_source", table.name), "source_reference", "source_option")
        )
    else:
        constraints.append(
            ForeignKeyConstraint(
                [reference, QUOTE_OPTION],
                [f"{QUOTE_DETAILS_NAME}.{name}" for name in (reference, QUOTE_OPTION)],
                name=_named("fk", table.name),
            )
        )
    return StoredTable(form=table, table=Table(table.name, metadata, *columns, *constraints))


def _activity_table(metadata: MetaData, reference: str, kind: ColumnType) -> Table:
    """Who did what to a quote and when, a row each, never changed or removed: the quote's
    reference under *reference*, the name the form gives it, as every table holds it."""
    return Table(
        ACTIVITY_TABLE,
        metadata,
        # An identity column, which takes a value with no grant on a sequence of its own.
        Column("activity_id", Integer, Identity(), primary_key=True),
        Column("operation_key", _exact(OPERATION_LENGTH), nullable=False),
        Column(reference, _reference(kind), nullable=False),
        Column(QUOTE_OPTION, BigInteger, nullable=False),
        # The quote's version the write left; a note moves none.
        Column("quote_version", BigInteger, nullable=True),
        Column("occurred_at", UtcDateTime, nullable=False),
        Column("actor", _exact(PRINCIPAL_LENGTH), nullable=False),
        Column("action", _exact(ACTION_LENGTH), nullable=False),
        Column("assignee", _exact(PRINCIPAL_LENGTH), nullable=True),
        Column("note", _text(), nullable=True),
        Column("reason", _text(), nullable=True),
        Column("priced_release", _exact(RELEASE_LENGTH), nullable=True),
        # An amendment's: what it changed, the premium and the fee it kept, what then failed
        # and why it had no price. An Undo's, and an amendment's that gave the quote a new price:
        # every row the quote held, by table. JSON text.
        Column("changes", _text(), nullable=True),
        # A save's, a cancellation's as it was made and an amendment's that gave the quote a new
        # price: what the quote charges and what that was worked out from, as JSON text
        # (``haute._workbench_change.EntryCharge``).
        Column("charge", _text(), nullable=True),
        UniqueConstraint("operation_key", name="haute_uq_activity_operation"),
        ForeignKeyConstraint(
            [reference, QUOTE_OPTION],
            [f"{QUOTE_DETAILS_NAME}.{name}" for name in (reference, QUOTE_OPTION)],
            name="haute_fk_activity_quote",
        ),
        Index("haute_ix_activity_quote", reference, QUOTE_OPTION, "activity_id"),
    )
