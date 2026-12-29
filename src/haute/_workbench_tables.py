"""The workbench's tables as the pipeline holds them (specs/workbench).

Each schema table's inputs are a table of the Workbench Input's, its input side, and its
outputs a table of the Workbench Output's, its output side, given to each node's ``tables``
config from the form wherever the pipeline runs (``haute._workbench_nodes``): a side is its
table's name, its side and its port (``<name>_input`` or ``<name>_output``), whether a quote
holds one row of it or many, and its typed columns, with the index that keys a many-row
side's rows and puts each output row on its input row. The form's rules and labels stay in
the form. In a quote, and in a priced
quote, a one-row table is an object under its table's name and a many-row table a list of
objects, ``{"policy_details": {...}, "equipment": [{...}, ...]}``: a request holds the
inputs and a response the outputs. A block with no column of its own is not a port: there
is nothing to read into or to fill. Of Haute's ``transaction_details``, the pipeline reads the
columns saying what an entry is; what is typed of its charges a request holds and no node reads
(:func:`pipeline_tables`). Every table but ``quote_details`` leads with the quote's
identity, its ``reference`` and ``option``: a request gives them in ``quote_details`` alone
(:func:`request_columns`), and the frames and the response carry them on every row.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any, Literal

import polars as pl
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from haute._graph_utils import is_frame_label
from haute._json_safe import carried_whole, to_json_safe
from haute._output_assembler import prune_document
from haute._typed_numbers import read_typed_number, read_typed_whole, trim_typed
from haute._workbench_charge import rounded_amount
from haute._workbench_form import (
    PREVIOUS_KEY,
    QUOTE_DETAILS_NAME,
    QUOTE_OPTION,
    REFUSED_KEY,
    STORE_NAME_LENGTH,
    TRANSACTION_TYPE,
    ColumnType,
    IndexKind,
    cancels,
    entry_details,
    entry_type,
    identity_columns,
    index_text_limit,
    kept_whole,
    led_by,
    rating_date,
    request_inputs,
    table_reference,
    typed_on,
)
from haute._workbench_transaction import (
    CHARGE_NAMES,
    FEE,
    HAUTE_NAMES,
    MONEY,
    TRANSACTION_NAME,
)
from haute.errors import HauteError

if TYPE_CHECKING:
    from haute._workbench_form import FormSpec, PreviousVersion, SchemaColumn, SchemaTable
    from haute._workbench_transaction import TransactionType

#: Each column type's dtype in a frame. ``tests/test_workbench_tables.py`` holds it equal to
#: the Quote Input's, so a step reads either input's columns alike.
COLUMN_DTYPES: dict[ColumnType, pl.DataType] = {
    "int": pl.Int64(),
    "float": pl.Float64(),
    "str": pl.String(),
    "bool": pl.Boolean(),
    "date": pl.Date(),
}

_NAME_RULE = "letters, digits and underscores, not starting with a digit and not a Python keyword"

#: What starts a name the quote store keeps for its own tables and columns.
_STORE_PREFIX = "haute_"
#: What starts a table name SQLite keeps for its own tables.
_SQLITE_PREFIX = "sqlite_"
#: Haute's own columns whose names start as the store's do, by table and column name.
_HAUTE_COLUMNS = frozenset({(QUOTE_DETAILS_NAME, "haute_version")})


def store_name_problems(table: str, columns: Sequence[str]) -> list[str]:
    """What keeps *table*'s names from being the quote store's (specs/workbench), each said as
    ``table 'x' ...``: a name longer than ``STORE_NAME_LENGTH``, a name starting ``haute_``
    (Haute's own ``quote_details.haute_version`` aside), a table starting ``sqlite_`` and two
    columns whose names differ only in case, which no database holds both of."""
    problems: list[str] = []
    if len(table) > STORE_NAME_LENGTH:
        problems.append(
            f"table {table!r} has a name of {len(table)} characters: a name is at most "
            f"{STORE_NAME_LENGTH}, the longest every database keeps whole"
        )
    if table.startswith(_STORE_PREFIX):
        problems.append(
            f"table {table!r} starts {_STORE_PREFIX}, which the quote store keeps for its own names"
        )
    if table.startswith(_SQLITE_PREFIX):
        problems.append(
            f"table {table!r} starts {_SQLITE_PREFIX}, which SQLite keeps for its own tables"
        )
    folded: dict[str, str] = {}
    for name in columns:
        earlier = folded.setdefault(name.casefold(), name)
        if earlier != name:
            problems.append(
                f"table {table!r} has columns {earlier!r} and {name!r}, which differ only in "
                "case, so a database cannot hold both"
            )
        if len(name) > STORE_NAME_LENGTH:
            problems.append(
                f"table {table!r} has a column {name!r} of {len(name)} characters: a name is at "
                f"most {STORE_NAME_LENGTH}, the longest every database keeps whole"
            )
        if name.startswith(_STORE_PREFIX) and (table, name) not in _HAUTE_COLUMNS:
            problems.append(
                f"table {table!r} has a column {name!r}, and a name starting {_STORE_PREFIX} is "
                "the quote store's own"
            )
    return problems


class WorkbenchTablesError(HauteError):
    """A workbench node's tables cannot be the pipeline's: the form's, or a bundle's.

    A public contract error: the message says what to fix, and a route answers it as 422.
    """

    error_code = "workbench_tables_invalid"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class WorkbenchColumn(_Strict):
    """A column of a table: its name in the frame and its type."""

    name: str
    type: ColumnType
    #: The decimal places an amount of ``transaction_details`` is rounded to as it enters the
    #: table; None for every other column, whose values are as they are given.
    decimal_places: int | None = None

    @property
    def dtype(self) -> pl.DataType:
        return COLUMN_DTYPES[self.type]


#: An index's value as JSON holds it: an Integer's number or a Text's text.
KeyValue = str | int

#: Which block of its table a node's table is: the inputs a Workbench Input reads, or the
#: outputs a Workbench Output fills.
Side = Literal["input", "output"]


class WorkbenchTable(_Strict):
    """A side of a schema table: its inputs or its outputs, a port of the node, one row per
    quote or many, its columns, and, for a many-row table, its index, which keys its rows."""

    #: The schema table's name, under which a quote holds it.
    name: str
    side: Side
    #: The port it is read into or filled through, ``<name>_<side>``.
    port: str
    rows: Literal["one", "many"]
    columns: list[WorkbenchColumn] = Field(default_factory=list)
    #: On every side of a many-row table, its index's name: the column after the quote's
    #: identity, an Integer or Text, that keys its rows. None for one row.
    key: str | None = None
    #: On the input side of a many-row table, the value the null quote's row holds in its
    #: index (:func:`null_index`).
    null_key: KeyValue | None = None
    #: On the output side a Workbench Output fills of a many-row table of outputs alone, how
    #: its index gets its values: ``numbered``, the Workbench Output numbering the rows 1, 2,
    #: 3 in the order pricing gives them whatever the frame holds under its name; ``typed``,
    #: the pipeline's, each row its own; ``values``, the pipeline's, each one of
    #: :attr:`index_values`. None on every other side, whose rows the quote's input rows key.
    index_kind: IndexKind | None = None
    #: With ``index_kind`` ``values``, the index's values in their order, typed as it.
    index_values: list[KeyValue] = Field(default_factory=list)
    #: The name of the quote's reference it holds: ``quote_details``' own, and the head of
    #: every other table the form leads with the quote's identity; None for a table that
    #: leads with none. Said outright, from the form's own reading as the tables are made
    #: (:func:`input_tables`, :func:`output_tables`): these columns hold a name and a type
    #: alone, so a table's own Text column before a column of its own named
    #: ``quote_option`` could not be told from the identity by its place. Always given.
    reference: str | None

    @model_validator(mode="after")
    def _holds_its_port_and_key(self) -> WorkbenchTable:
        port = f"{self.name}_{self.side}"
        if self.port != port:
            raise ValueError(f"{self.name}'s {self.side} side is the port {port}")
        if self.one_row:
            if self.key is not None or self.null_key is not None or self.index_kind is not None:
                raise ValueError(f"{self.port} has one row, so it has no index")
        elif not any(
            column.name == self.key and column.type in ("int", "str") for column in self.columns
        ):
            raise ValueError(
                f"{self.port} has many rows, so its key names its index, an Integer or Text "
                "column it holds"
            )
        if self.null_key is not None and self.side != "input":
            raise ValueError(f"{self.port} holds a null key, which only a quote's inputs do")
        if self.index_kind is not None and self.side != "output":
            raise ValueError(
                f"{self.port} says how its index gets its values, which only the output side "
                "of a table of outputs alone does"
            )
        if (self.index_kind == "values") != bool(self.index_values):
            raise ValueError(
                f"{self.port} holds its index's values exactly when its index gives a row for "
                "each value"
            )
        if self.reference is not None:
            head = tuple((column.name, column.type) for column in self.columns[:2])
            if head != identity_columns(self.reference):
                raise ValueError(
                    f"{self.port} holds the quote's reference as {self.reference}, so it "
                    f"starts with {self.reference}, a Text, and {QUOTE_OPTION}, an Integer"
                )
        return self

    @property
    def one_row(self) -> bool:
        return self.rows == "one"

    @property
    def has_port(self) -> bool:
        """Whether a node has a port for it: it holds a column (``isPort`` in the view)."""
        return bool(self.columns)

    @property
    def frame_schema(self) -> pl.Schema:
        """The frame's schema: each column with its declared dtype."""
        return pl.Schema({column.name: column.dtype for column in self.columns})

    @property
    def quote_dtype(self) -> pl.DataType:
        """How a quote holds the table: an object of its columns, or a list of them."""
        struct = pl.Struct(dict(self.frame_schema))
        return struct if self.one_row else pl.List(struct)


_TABLES = TypeAdapter(list[WorkbenchTable])


def parse_workbench_tables(value: object, *, owner: str) -> tuple[WorkbenchTable, ...]:
    """*value*, a workbench node's ``tables`` config, as the tables it holds.

    *owner* names the node in a refusal. Haute gives the tables (``haute._workbench_nodes``),
    so a shape it does not give, a node built without them included, is refused naming the
    spot, and the names are checked as :func:`check_tables` checks them.
    """
    try:
        tables = tuple(_TABLES.validate_python(value, strict=True))
    except ValidationError as exc:
        # The first error is enough to find the problem; the rest usually follow it.
        first = exc.errors()[0]
        where = "tables" + "".join(
            f"[{part}]" if isinstance(part, int) else f".{part}" for part in first["loc"]
        )
        raise WorkbenchTablesError(
            f"The {owner}'s tables are not as the workbench gives them ({where}: {first['msg']})."
        ) from exc
    check_tables(tables, owner=owner)
    return tables


def check_tables(tables: Sequence[WorkbenchTable], *, owner: str) -> None:
    """Refuse a port that cannot be one, a frame column's name that cannot be one, or either
    used twice.

    Two ports whose names differ only in case are refused too: the editor binds a port by
    its name compared without case, as it binds a Quote Input's frames. So is a name the quote
    store cannot keep as it is (:func:`store_name_problems`), each schema table being its own
    table there.
    """
    by_folded_port: dict[str, WorkbenchTable] = {}
    seen: set[str] = set()
    for table in tables:
        if not table.name.isidentifier():
            raise WorkbenchTablesError(
                f"The {owner}'s table {table.name!r} cannot be named so: a table's name is "
                "letters, digits and underscores, not starting with a digit."
            )
        if not is_frame_label(table.port):
            raise WorkbenchTablesError(
                f"The {owner}'s table {table.name!r} cannot be the port {table.port!r}: a "
                f"port's name is {_NAME_RULE}."
            )
        if table.name in seen:
            raise WorkbenchTablesError(f"The {owner}'s tables name {table.name!r} twice.")
        earlier = by_folded_port.get(table.port.casefold())
        if earlier is not None:
            raise WorkbenchTablesError(
                f"The {owner}'s ports {earlier.port!r} and {table.port!r} differ only in case, "
                "so they cannot both be ports."
            )
        by_folded_port[table.port.casefold()] = table
        seen.add(table.name)
        names: set[str] = set()
        for column in table.columns:
            if not is_frame_label(column.name):
                raise WorkbenchTablesError(
                    f"The {owner}'s table {table.name!r} has a column {column.name!r}, which "
                    f"cannot name a frame's column: a column's name is {_NAME_RULE}."
                )
            if column.name in names:
                raise WorkbenchTablesError(
                    f"The {owner}'s table {table.name!r} names a column {column.name!r} twice."
                )
            names.add(column.name)
        problems = store_name_problems(table.name, [column.name for column in table.columns])
        if problems:
            raise WorkbenchTablesError(f"The {owner}'s {problems[0]}.")


def port_tables(tables: Iterable[WorkbenchTable]) -> tuple[WorkbenchTable, ...]:
    """The tables that are ports (:attr:`WorkbenchTable.has_port`)."""
    return tuple(table for table in tables if table.has_port)


def carries_identity(table: WorkbenchTable) -> bool:
    """Whether *table* leads with the quote's identity, its reference and option, which the
    quote's ``quote_details`` gives it: every table the form gives it but that one. The table
    says so (:attr:`WorkbenchTable.reference`); nothing reads it by place."""
    return table.reference is not None and table.name != QUOTE_DETAILS_NAME


def identity_of(tables: Iterable[WorkbenchTable]) -> tuple[str, str] | None:
    """The names of the quote's identity, its reference and its option, as *tables* hold
    them: ``quote_details``' when they hold one naming its reference, else those of a table
    that leads with them. None when no table holds the quote's identity."""
    held = list(tables)
    named = next(
        (
            table.reference
            for table in held
            if table.name == QUOTE_DETAILS_NAME and table.reference is not None
        ),
        None,
    ) or next((table.reference for table in held if table.reference is not None), None)
    return None if named is None else (named, QUOTE_OPTION)


def request_columns(table: WorkbenchTable) -> list[WorkbenchColumn]:
    """The columns a request gives *table*: its own, the identity left to ``quote_details``."""
    return table.columns[2:] if carries_identity(table) else table.columns


def request_schema(tables: Iterable[WorkbenchTable]) -> pl.Schema:
    """The schema of one request holding *tables*: each under its name, of the columns a
    request gives it (:func:`request_columns`), as a quote holds it."""
    schema: dict[str, pl.DataType] = {}
    for table in tables:
        struct = pl.Struct({column.name: column.dtype for column in request_columns(table)})
        schema[table.name] = struct if table.one_row else pl.List(struct)
    return pl.Schema(schema)


def quote_schema(tables: Iterable[WorkbenchTable]) -> pl.Schema:
    """The schema of one quote holding *tables* with every column, each under its name, as
    a quote holds it: a response's, whose tables carry the quote's identity themselves. A
    request's is :func:`request_schema`."""
    return pl.Schema({table.name: table.quote_dtype for table in tables})


@dataclass(frozen=True, slots=True)
class WorkbenchTables:
    """What ``GET /api/workbench/tables`` serves, as the form defines it now."""

    tables: tuple[WorkbenchTable, ...]
    #: As a request holds it, or why it cannot be priced, alone under ``REFUSED_KEY``.
    sample: dict[str, Any]
    response_tables: tuple[WorkbenchTable, ...]


def workbench_tables(spec: FormSpec) -> WorkbenchTables:
    # Imported here: an MTA is read with the tables of this module.
    from haute._workbench_versions import UnplacedRowsError, sample_request

    try:
        sample = sample_request(spec)
    except UnplacedRowsError as exc:
        # The tables are as they are: a run of the pipeline is refused, as it reads the sample.
        sample = {REFUSED_KEY: f"The workbench's sample cannot be priced: {exc.problem}."}
    # What is typed of its charges is Haute's to read, as the version it changes is.
    sample.pop(PREVIOUS_KEY, None)
    said = {n: v for n, v in sample.pop(TRANSACTION_NAME, {}).items() if n not in CHARGE_NAMES}
    if said:
        sample[TRANSACTION_NAME] = said
    return WorkbenchTables(pipeline_tables(spec), sample, output_tables(spec))


def pipeline_tables(spec: FormSpec) -> tuple[WorkbenchTable, ...]:
    """The Workbench Input's tables: :func:`input_tables`, with ``transaction_details`` holding
    none of what is typed of a charge, which Haute reads and no pipeline does."""
    return tuple(
        table
        if table.name != TRANSACTION_NAME
        else table.model_copy(
            update={
                "columns": [column for column in table.columns if column.name not in CHARGE_NAMES]
            }
        )
        for table in input_tables(spec)
    )


def input_tables(spec: FormSpec) -> tuple[WorkbenchTable, ...]:
    """The tables a request holds: each input table's input side, the quote's identity and
    its inputs, in schema order, checked. The pipeline reads them as :func:`pipeline_tables`."""
    tables = tuple(_input_side(table) for table in spec.data_schema.tables if table.has_inputs)
    check_tables(tables, owner="Workbench Input")
    return tables


def output_tables(spec: FormSpec) -> tuple[WorkbenchTable, ...]:
    """The Workbench Output's tables: each output table's output side, the quote's identity,
    the index of a many-row input table, then its outputs, in schema order, checked."""
    tables = tuple(_output_side(table) for table in spec.data_schema.tables if table.has_outputs)
    check_tables(tables, owner="Workbench Output")
    return tables


def _column(table: SchemaTable, column: SchemaColumn) -> WorkbenchColumn:
    return WorkbenchColumn(
        name=column.name, type=column.type, decimal_places=_amount_places(table, column)
    )


def _amount_places(table: SchemaTable, column: SchemaColumn) -> int | None:
    """The decimal places *column* of *table* is rounded to as it enters it: those of an amount
    of ``transaction_details``, None for any other column."""
    amount = table.name == TRANSACTION_NAME and column.name in MONEY
    return column.decimal_places if amount else None


def _input_side(table: SchemaTable) -> WorkbenchTable:
    index = table.index
    return WorkbenchTable(
        name=table.name,
        side="input",
        port=f"{table.name}_input",
        rows=table.rows,
        columns=[_column(table, column) for column in request_inputs(table)],
        key=None if index is None else index.name,
        null_key=None if index is None else null_index(index),
        # What its inputs lead with, read where the columns hold all their settings.
        reference=(
            table_reference(table) if table.name == QUOTE_DETAILS_NAME else led_by(table.inputs)
        ),
    )


def _output_side(table: SchemaTable) -> WorkbenchTable:
    index = table.index
    reference = table_reference(table)
    identity = (
        []
        if reference is None
        else [WorkbenchColumn(name=name, type=kind) for name, kind in identity_columns(reference)]
    )
    # A table of outputs alone holds its index among its outputs, filled as its kind says;
    # an input table's index stays with its inputs and is carried here, the key each output
    # row is put back on its input row by.
    alone = index is not None and table.outputs_alone
    carried = [] if index is None or alone else [_column(table, index)]
    return WorkbenchTable(
        name=table.name,
        side="output",
        port=f"{table.name}_output",
        rows=table.rows,
        columns=[
            *identity,
            *carried,
            *(_column(table, column) for column in (*table.own_outputs, *table.priced_inputs())),
        ],
        key=None if index is None else index.name,
        index_kind=index.index if alone and index is not None else None,
        index_values=index_values(index) if alone and index is not None else [],
        reference=reference,
    )


def allowed_values(column: SchemaColumn) -> list[KeyValue]:
    """*column*'s allowed values typed as the column, in their order, as a value of it is
    compared with them: ``01`` and ``1`` one Integer, ``1000.00`` the Decimal 1000."""
    return [_typed(column.type, value) for value in column.options]


def sheet_cell(column: SchemaColumn, value: Any, *, whole: bool = False) -> str | bool | None:
    """*value*, a stored or requested value of *column*, as the cell the sheets hold it in:
    one of the column's allowed values as that value is written (:func:`allowed_values`, so
    a Decimal 1000.0 the ``1000.00`` its choices offer), else an Integer its digits, a
    Decimal the shortest text that reads back as it (``1000`` for 1000.0), a Date its ISO
    text, a tick for true and anything else its text; None, no cell, for null, and for false
    but with *whole*, as a change's sheets say which boxes are unticked (:func:`cell_said`).
    The one rule a saved quote and a test quote are put back on the sheets by."""
    if value is None or (value is False and not whole):
        return None
    if isinstance(value, bool):
        return value
    for written, typed in zip(column.options, allowed_values(column), strict=True):
        if typed == value and not isinstance(typed, bool):
            return written
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value).removesuffix(".0")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def index_values(column: SchemaColumn) -> list[KeyValue]:
    """An index of values' allowed values typed as the index, in their order; none for any
    other column."""
    if column.index != "values":
        return []
    return allowed_values(column)


def null_index(column: SchemaColumn) -> KeyValue:
    """The value the null quote's row holds in a table's index *column*: an index of values'
    first value, else the first row's number, as text for a Text index."""
    values = index_values(column)
    return values[0] if values else numbered_value(column, 1)


def numbered_value(column: SchemaColumn, number: int) -> KeyValue:
    """A numbered index's value for row *number*: the number, or its digits for Text."""
    return number if column.type == "int" else str(number)


def index_order(column: SchemaColumn, values: Sequence[Any]) -> list[int]:
    """The places in *values*, the index values of a quote's stored rows in the order they
    were read, in the order the rows open in: a numbered index's by number (a Text one's
    digits read as a number), a typed one's by value, and an index of values' by each value's
    place among its values; a value that is none of those after the rest, in the order read."""
    places: dict[Any, int] = {}
    for place, value in enumerate(index_values(column)):
        places.setdefault(value, place)

    def rank(place: int) -> tuple[int, Any, int]:
        value = values[place]
        if column.index == "numbered":
            number = index_number(value)
            return (0, number, place) if number is not None else (1, 0, place)
        if column.index == "values":
            return (0, places[value], place) if value in places else (1, 0, place)
        # A typed index's values are all of its type as the store holds them; another kind
        # of value, as a hand edit could leave, goes after them rather than being compared.
        if column.type == "int" and isinstance(value, int) and not isinstance(value, bool):
            return (0, value, place)
        if column.type == "str" and isinstance(value, str):
            return (0, value, place)
        return (1, 0, place)

    return sorted(range(len(values)), key=rank)


def index_number(value: Any) -> int | None:
    """A numbered index's stored *value* as the number of a row: an Integer's, or a Text one's
    written as Haute writes one, digits with no sign or leading zero, so ``"01"`` beside ``"1"``
    is no number and never takes its place. A sheet's rows are numbered from 1, so what is below
    that is none either."""
    number = value if isinstance(value, int) and not isinstance(value, bool) else 0
    if isinstance(value, str) and value.isascii() and value.isdigit() and value == str(int(value)):
        number = int(value)
    return number if number > 0 else None


#: How many empty rows a numbered table's rows may leave between them on its sheet: numbers further
#: apart are a project's own keys, as a Typed index made Numbered holds, and no rows of a sheet.
MAX_NUMBERED_GAPS = 10_000


class RowGapsError(ValueError):
    """Rows of a numbered table with more than :data:`MAX_NUMBERED_GAPS` empty rows between them, in
    words. What to do about it is for whoever lays them out to add."""


def check_row_gaps(table: SchemaTable, index: SchemaColumn, numbers: Collection[int]) -> None:
    """:class:`RowGapsError` where rows with these *numbers*, by the *index* of a numbered *table*,
    leave more empty rows between them than a sheet takes, however many they are themselves."""
    gaps = max(numbers, default=0) - len(numbers)
    if gaps > MAX_NUMBERED_GAPS:
        raise RowGapsError(
            f"{table.name}.{index.name} would create {gaps:,} empty rows in its numbered grid "
            f"(limit {MAX_NUMBERED_GAPS:,})."
        )


def line_numbers(index: SchemaColumn, values: Sequence[Any]) -> list[int]:
    """The number on its sheet of each of a quote's rows in a table numbered by its *index*,
    *values* being what each has there: that, or, for one that has no row's number
    (:func:`index_number`) or has another row's, as one saved before the index was numbered can
    (``"01"`` or ``"Leeds"``), the next after every row that has one."""
    numbers = [0] * len(values)
    taken: set[int] = set()
    after: list[int] = []
    for place in index_order(index, values):
        number = index_number(values[place])
        if number is None or number in taken:
            after.append(place)
        else:
            taken.add(number)
            numbers[place] = number
    for number, place in enumerate(after, max(taken, default=0) + 1):
        numbers[place] = number
    return numbers


def rows_numbered(index: SchemaColumn, rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """*rows*, all a quote holds in a table numbered by its *index*, each under the number of its
    line on the sheet (:func:`line_numbers`), whatever it was held under before the index was
    numbered, and in the order of those. The sheet itself is not laid out, so rows further apart
    than one takes are numbered as any others."""
    numbers = line_numbers(index, [row.get(index.name) for row in rows])
    return [
        {**rows[place], index.name: numbered_value(index, number)}
        for number, place in sorted((number, place) for place, number in enumerate(numbers))
    ]


def numbered_places(
    table: SchemaTable, index: SchemaColumn, values: Sequence[Any]
) -> list[int | None]:
    """A quote's rows as the sheet of a *table* numbered by its *index* holds them, *values* being
    what each has there: for each row of the sheet the place in *values* of the one on it
    (:func:`line_numbers`), None for one left empty. :class:`RowGapsError` where they are further
    apart than a sheet takes."""
    numbers = line_numbers(index, values)
    check_row_gaps(table, index, numbers)
    places: list[int | None] = [None] * max(numbers, default=0)
    for place, number in enumerate(numbers):
        places[number - 1] = place
    return places


def rows_held(form: FormSpec, held: Mapping[str, Any]) -> dict[str, list[Any]]:
    """What the index holds, as JSON, of each row in *held*, all an entry holds by table name, of a
    many-row table with inputs and outputs: the rows what is priced is checked on. Neither its
    sheets nor its priced tables say which they are. The sheets can show nothing of a row of the
    policy an MTA changes, and show one for a value allowed since that was sold, which the MTA
    does not hold until something is typed in it; the tables leave out one the pipeline gave
    nothing."""
    keys: dict[str, list[Any]] = {}
    for table in form.data_schema.tables:
        index, rows = table.index, held.get(table.name)
        if rows and index is not None and table.has_inputs and table.has_outputs:
            keys[table.name] = [to_json_safe(row.get(index.name)) for row in rows]
    return keys


def key_collisions(table: SchemaTable) -> list[str]:
    """*table*'s index of values' allowed values that read as one value in its type, each
    group said with what to correct: a value giving a row cannot key it while another reads
    the same (``keyCollisions`` in the view)."""
    column = table.index
    if column is None or column.index != "values" or column.type != "int":
        return []
    groups: dict[Any, list[str]] = {}
    for value in column.options:
        groups.setdefault(_typed(column.type, value), []).append(value)
    return [
        f"{table.name}.{column.name}'s allowed values {_listed(values)} are one Integer, so "
        "they cannot key its rows: correct the params file"
        for values in groups.values()
        if len(values) > 1
    ]


def _missing_index(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not trim_typed(value))


def request_key_problem(table: WorkbenchTable, keys: Sequence[Any]) -> str | None:
    """Why the request's rows of a many-row side cannot be priced, given each row's
    index value in order: a row holding none, two holding one, or a Text index's value
    longer than the store keys a row by; None when each holds its own."""
    if table.key is None:
        return None
    missing = [place for place, value in enumerate(keys, 1) if _missing_index(value)]
    if missing:
        rows = "row" if len(missing) == 1 else "rows"
        verb = "holds" if len(missing) == 1 else "hold"
        return f"{table.name}'s {rows} {_listed(missing)} {verb} no {table.key}"
    places: dict[Any, list[int]] = {}
    for place, value in enumerate(keys, 1):
        places.setdefault(value, []).append(place)
    for value, held in places.items():
        if len(held) > 1:
            return (
                f"{table.name}'s rows {_listed(held)} hold {table.key} {key_text(value)}; each "
                f"row's {table.key} is its own"
            )
    for place, value in enumerate(keys, 1):
        if isinstance(value, str) and (limit := index_text_limit(value)):
            return f"{table.name}'s row {place} holds a {table.key} longer than {limit}"
    return None


#: The most key values a misfit names in one list before saying how many more there are.
_MISFIT_LISTED = 10


def output_misfit(
    table: WorkbenchTable, answer: Sequence[Any], request: Sequence[Any]
) -> str | None:
    """Why a many-row output side's answer does not fit its rows, given the index value of
    each answer row and, for a table with inputs, of each of the request's rows, in order;
    None when every answer row holds one, none comes twice and each is a row's of the
    request, or for a table of outputs alone one of its index's values, or a typed Text
    index's no longer than a key is held. A numbered index of outputs alone always fits, as
    the Workbench Output numbers it."""
    if table.key is None or table.index_kind == "numbered":
        return None
    parts: list[str] = []
    given = [value for value in answer if not _missing_index(value)]
    missing = len(answer) - len(given)
    if missing:
        parts.append(
            f"{missing} row has no {table.key}"
            if missing == 1
            else f"{missing} rows have no {table.key}"
        )
    seen: set[Any] = set()
    twice: list[Any] = []
    for value in given:
        if value in seen and value not in twice:
            twice.append(value)
        seen.add(value)
    if twice:
        parts.append(
            f"{table.key} {_values(twice)} {'is' if len(twice) == 1 else 'are'} given twice"
        )
    if table.index_kind is None:
        held = {value for value in request if not _missing_index(value)}
        stray = list(dict.fromkeys(value for value in given if value not in held))
        if stray:
            parts.append(
                f"{table.key} {_values(stray)} {'is' if len(stray) == 1 else 'are'} on no row "
                "priced"
            )
    elif table.index_kind == "values":
        allowed = set(table.index_values)
        stray = list(dict.fromkeys(value for value in given if value not in allowed))
        if stray:
            parts.append(
                f"{table.key} {_values(stray)} {'is' if len(stray) == 1 else 'are'} none of its "
                "values"
            )
    else:
        limits: dict[str, list[str]] = {}
        for value in dict.fromkeys(given):
            if isinstance(value, str) and (limit := index_text_limit(value)):
                limits.setdefault(limit, []).append(value)
        for limit, long in limits.items():
            parts.append(
                f"{table.key} {_values([value[:40] for value in long])} "
                f"{'is' if len(long) == 1 else 'are'} longer than {limit}"
            )
    if not parts:
        return None
    return f"{table.port} does not fit {table.name}'s rows: {'; '.join(parts)}."


def holds_output(value: Any) -> bool:
    """Whether an answer's *value* is one the store keeps: neither null nor a number that is
    not finite (``holdsOutput`` in the view)."""
    return value is not None and not (isinstance(value, float) and not math.isfinite(value))


def key_text(value: Any) -> str:
    """A key's value as a message says it: a number as its shortest text, a whole one
    without a point, text in double quotes and a date as its ISO text."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _values(values: Sequence[Any]) -> str:
    shown = [key_text(value) for value in values[:_MISFIT_LISTED]]
    more = len(values) - len(shown)
    return ", ".join(shown) + (f" and {more} more" if more else "")


def _listed(items: Sequence[Any]) -> str:
    texts = [str(item) for item in items]
    return texts[0] if len(texts) == 1 else f"{', '.join(texts[:-1])} and {texts[-1]}"


def sample_quote(
    spec: FormSpec, *, untyped: Collection[tuple[str, str]] = frozenset()
) -> dict[str, Any]:
    """The sample quote typed while building, as a request holds it, for the Workbench Input.

    An input table with values is an object under its name when it has one row per quote, and
    a list of objects when it has many; rows with nothing typed are left out, and so is a table
    with none. A table whose index gives a row for each value has those rows
    (:func:`preset_rows`), each filled by its value; but those values are not typing, nor is a
    numbered index's, so a quote holding nothing else
    is empty, as a blank one is, and so are the defaults a new quote starts with, which are
    not typing either. A value in a column the quote leaves out (:func:`visibility`) is no part
    of it, as if it had never been typed, save in Haute's own tables, which every request holds
    whole whatever the sheets hide, but for the columns no request holds
    (:func:`haute._workbench_form.request_inputs`). Values
    take their column's type: a number typed with a currency sign or separators becomes a
    number, and an unticked box in a filled row is false. A value that isn't of its column's
    type stays as typed, for the Workbench Input to report. A cell of *untyped*, by table and
    column name, is no typing either: the underwriter app's own details, which decide what the
    sheets show as any value does, but are not the underwriter's.
    """
    # Imported here: the visibility rules read cells as this module types them.
    from haute._workbench_visibility import visibility

    left_out = visibility(spec, spec.sample).left_out
    sample, _, typed = _quoted(spec, left_out, untyped)
    return sample if typed else {}


def version_in_request(spec: FormSpec, previous: PreviousVersion) -> dict[str, Any]:
    """*previous* as a request holds it. A whole number past 2^53, which the browser that wrote
    it holds as text, is read back as that number (:func:`haute._json_safe.carried_whole`), as
    the same digits typed as text into a column made a number since are; anything else that does
    not fit its column is left for the Workbench Input to refuse."""
    whole = {
        table.name: {column.name for column in table.inputs if column.type in ("int", "float")}
        for table in spec.data_schema.tables
    }

    def read(table: str, row: Any) -> Any:
        if not isinstance(row, dict):
            return row
        names = whole.get(table, ())
        return {
            name: number
            if name in names and (number := carried_whole(value)) is not None
            else value
            for name, value in row.items()
        }

    return {
        **previous.model_dump(mode="json", by_alias=True),
        "inputs": _by_row(previous.inputs, read),
    }


def version_as_held(spec: FormSpec, previous: Mapping[str, Any]) -> dict[str, Any]:
    """*previous*, the version of a policy another app keeps, as a request of *spec* holds it:
    each value of its inputs in a column that is another type in this form read as a cell
    holding it is (:func:`sheet_cell`, :func:`_typed`), so the text ``3`` in one made a number
    since is 3. What does not read as its column's type is left for the Workbench Input to
    refuse."""
    columns = {
        table.name: {column.name: column for column in table.inputs}
        for table in spec.data_schema.tables
    }

    def read(table: str, row: Any) -> Any:
        if not isinstance(row, dict):
            return row
        held = columns.get(table, {})
        return {
            name: _as_column(held[name], value) if name in held else value
            for name, value in row.items()
        }

    return {
        **previous,
        "inputs": _by_row(previous["inputs"], read),
        "versions": [
            {**version, "inputs": _by_row(version["inputs"], read)}
            for version in previous.get("versions", [])
        ],
    }


def _by_row(inputs: Mapping[str, Any], read: Callable[[str, Any], Any]) -> dict[str, Any]:
    """*inputs*, tables by name as a request holds them, each row as *read* reads it."""
    return {
        name: [read(name, row) for row in part] if isinstance(part, list) else read(name, part)
        for name, part in inputs.items()
    }


def _as_column(column: SchemaColumn, value: Any) -> Any:
    """*value* as *column* holds it when a cell of another type held it; one that fits the
    column already, exactly as it is."""
    if value is None or isinstance(value, bool):
        return value
    if column.type == "str":
        return value if isinstance(value, str) else sheet_cell(column, value)
    if isinstance(value, float) and column.type == "int" and value.is_integer():
        return int(value)
    return _typed(column.type, value) if isinstance(value, str) else value


def _quoted(
    spec: FormSpec,
    left_out: Collection[tuple[str, str]],
    untyped: Collection[tuple[str, str]],
    carried: Callable[[Mapping[str, Any]], bool] | None = None,
) -> tuple[dict[str, Any], dict[str, list[int]], bool]:
    """:func:`sample_quote`'s quote whatever is typed, each many-row table's rows' numbers on
    the sheet, by its name, and whether anything is typed. A row nothing is typed in is left
    out, unless *carried* says it holds something the sheets do not show."""
    held = cancels(spec.sample)
    kind = entry_type(entry_details(spec.sample).get(TRANSACTION_TYPE))
    sample: dict[str, Any] = {}
    numbers: dict[str, list[int]] = {}
    typed = False
    for table in spec.data_schema.tables:
        if not table.has_inputs:
            continue
        # Numbered as the rows stand, from 1, so deleting a row renumbers those after it.
        rows = list(enumerate(preset_rows(table, spec.sample.get(table.name, []), held), 1))
        if table.rows == "one":
            rows = rows[:1]
        # Haute's own are whole but for what is typed on other entries alone, which is empty on
        # this one: a box among them is not one left unticked. The index says which row is which,
        # so it is sent whatever the sheets hide.
        columns = [
            column
            for column in request_inputs(table)
            if (
                kind is None or (on := typed_on(table, column.name)) is None or kind in on
                if kept_whole(table.name, column.name)
                else (table.name, column.name) not in left_out or column.index is not None
            )
        ]
        typed = typed or any(
            _filled(row.get(column.name)) and not _starting(table, column, row.get(column.name))
            for _, row in rows
            for column in columns
            if _is_typing(column) and (table.name, column.name) not in untyped
        )
        numbered = [
            (number, record)
            for number, row in rows
            if (record := _record(table, columns, row, number, held=held))
            or (carried is not None and carried(row))
        ]
        if table.name == TRANSACTION_NAME:
            # Whose rates price it is said of a quote with nothing typed there too.
            rated = _rated(numbered[0][1] if numbered else {}, sample)
            numbered = [(1, rated)] if rated else []
        if numbered:
            records = [record for _, record in numbered]
            sample[table.name] = records if table.rows == "many" else records[0]
            if table.rows == "many":
                numbers[table.name] = [number for number, _ in numbered]
    return sample, numbers, typed


def _rated(transaction: Mapping[str, Any], quote: Mapping[str, Any]) -> dict[str, Any]:
    """*transaction*, a quote's ``transaction_details`` read from its sheets as *quote*, the tables
    read before it, was, with the day whose rates price it as Haute works it out
    (:func:`haute._workbench_form.rating_date`), whatever the sheets hold for it."""
    rated = {name: value for name, value in transaction.items() if name != "rating_date"}
    day = rating_date(entry_details({**quote, TRANSACTION_NAME: rated}))
    return rated if day is None else {**rated, "rating_date": day}


def quote_request_rows(
    spec: FormSpec,
    values: Mapping[str, Any],
    *,
    carried: Callable[[Mapping[str, Any]], bool] | None = None,
) -> tuple[dict[str, Any], dict[str, list[int]]]:
    """The request :func:`quote_request` builds from *values*, whatever is typed, and each
    many-row table's rows' numbers on the sheet, by its name, in the request's order: the
    quote store keeps a row under its sheet number, so a grid opens as it was saved. A row
    *carried* says holds values the sheets do not show is a row too, its cells empty."""
    # Imported here: the visibility rules read cells as this module types them.
    from haute._workbench_visibility import visibility

    priced = spec.model_copy(update={"sample": dict(values)})
    request, numbers, _ = _quoted(
        priced, visibility(priced, priced.sample).left_out, frozenset(), carried
    )
    return request, numbers


def quote_request(
    spec: FormSpec,
    values: Mapping[str, Any],
    *,
    untyped: Collection[tuple[str, str]] = frozenset(),
) -> dict[str, Any]:
    """The request a pricing builds from *values* typed into *spec*'s sheets: each input
    table's filled rows by name, read as :func:`sample_quote` reads the sample, and empty when
    nothing but the cells of *untyped* is typed."""
    return sample_quote(spec.model_copy(update={"sample": dict(values)}), untyped=untyped)


def sheet_values(spec: FormSpec, request: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The cells of *request*'s input tables on the sheets of a change of it, by table name."""
    values: dict[str, list[dict[str, Any]]] = {}
    for table in spec.data_schema.tables:
        part = request.get(table.name) if table.has_inputs else None
        rows = part if isinstance(part, list) else [] if part is None else [part]
        columns = [column for column in table.inputs if column.index != "numbered"]
        values[table.name] = [
            {
                column.name: cell
                for column in columns
                if (cell := sheet_cell(column, row.get(column.name), whole=True)) is not None
            }
            for row in rows
        ]
    return values


def _finite(value: Any) -> Any:
    """*value* with every float that is not finite as null."""
    if isinstance(value, dict):
        return {key: _finite(each) for key, each in value.items()}
    if isinstance(value, list):
        return [_finite(each) for each in value]
    return None if isinstance(value, float) and not math.isfinite(value) else value


def finite_document(document: Any) -> Any:
    """A priced quote's response *document* with every float that is not finite as null,
    then pruned as a response is: what the quote store keeps, and what a pricing answers."""
    return prune_document(_finite(document))


def priced_tables(document: Mapping[str, Any]) -> dict[str, list[Any]]:
    """A pruned response *document* as a pricing answers its tables: each output table's rows
    by name, a one-row table's one row in a list, JSON-safe."""
    answered = to_json_safe(document)
    return {name: rows if isinstance(rows, list) else [rows] for name, rows in answered.items()}


def _is_typing(column: SchemaColumn) -> bool:
    """Whether a value in *column* is the underwriter's typing: in any column but a numbered
    index and an index of values, whose values the sheets give."""
    return column.index in (None, "typed")


def _values_index(table: SchemaTable) -> SchemaColumn | None:
    """*table*'s index of values, giving an input table a row for each value; None for none."""
    index = table.index
    if index is None or index.index != "values" or not table.has_inputs:
        return None
    return index


def preset_rows(
    table: SchemaTable, rows: Sequence[Mapping[str, str | bool]], cancelled: bool = False
) -> list[Mapping[str, str | bool]]:
    """*rows* as *table* holds them: with an index giving it a row for each value, those
    rows in the values' order, each value's row the first holding it in the index's type,
    the rows holding
    nothing there filling the rows left in order, each holding its value, and any other row
    left out; else *rows* as they are. A quote *cancelled* holds what the version it cancels does,
    so a value allowed since, which none of *rows* holds, gives it no row.

    The view reads a table's rows by the same rule (``presetRows`` in
    ``frontend/src/utils/sheetValues.ts``), so a grid's rows are the rows priced; the cases
    in ``frontend/src/utils/__tests__/fixtures/presetRows.json`` hold both to it.
    """
    column = _values_index(table)
    if column is None:
        return list(rows)
    places: dict[Any, int] = {}
    for place, value in enumerate(column.options):
        places.setdefault(_typed(column.type, value), place)
    placed: list[Mapping[str, str | bool] | None] = [None] * len(column.options)
    loose: list[Mapping[str, str | bool]] = []
    for row in rows:
        raw = row.get(column.name)
        if not _filled(raw):
            loose.append(row)
            continue
        at = places.get(_typed(column.type, trim_typed(raw))) if isinstance(raw, str) else None
        if at is not None and placed[at] is None:
            placed[at] = row
    free = iter(loose)
    return [
        {**(row if row is not None else next(free, {})), column.name: value}
        for row, value in zip(placed, column.options, strict=True)
        if row is not None or not cancelled
    ]


def unplaced_problem(
    spec: FormSpec, inputs: Mapping[str, Any], kind: TransactionType
) -> str | None:
    """Why a change, *kind*, typed on *spec*'s sheets cannot be priced from a version holding
    *inputs*: a row no sheet has a place for (:func:`unplaced_rows`), so the change is without it
    and would read as taking it off the policy. None when every row has its place."""
    unplaced = unplaced_rows(spec, inputs, kind)
    if not unplaced:
        return None
    return (
        f"the version it changes holds {', '.join(unplaced)}, which the form no longer allows, "
        "so the change would take that off the policy"
    )


def unplaced_rows(spec: FormSpec, inputs: Mapping[str, Any], kind: TransactionType) -> list[str]:
    """The rows of a version holding *inputs* that *spec*'s sheets have no place for, so a change
    of it, *kind*, would be without them: each whose index of values holds one the form no longer
    allows, named ``table row N (value)``; and, of an MTA, each the form leaves nothing of
    (:func:`emptied_rows`), as the pipeline would price the policy without it. A cancellation is
    charged by what was paid, and such a row says nothing on it. What is no row, or holds no index,
    is left for the Workbench Input to refuse."""
    unplaced = emptied_rows(spec, inputs) if kind == "mta" else []
    for table in spec.data_schema.tables:
        rows, index = inputs.get(table.name), table.index
        if index is None or index.index != "values" or not isinstance(rows, list):
            continue
        allowed = set(index_values(index))
        for number, row in enumerate(rows, 1):
            value = row.get(index.name) if isinstance(row, Mapping) else None
            if isinstance(value, str | int) and value not in allowed:
                unplaced.append(f"{table.name} row {number} ({value})")
    return unplaced


def emptied_rows(spec: FormSpec, inputs: Mapping[str, Any]) -> list[str]:
    """The rows of a version holding *inputs* that *spec* leaves nothing of, named ``table row N``:
    each of a numbered table that its sheets have a blank line for (:func:`line_blank`). A version
    is saved with none, so all that was typed in one was in its index, before that was numbered, or
    in columns made outputs since. One that still holds what was typed in a column taken off the
    form (:func:`holds_dropped`) is none of them: it is kept for that, and is priced no more."""
    emptied: list[str] = []
    for table in spec.data_schema.tables:
        rows, index = inputs.get(table.name), table.index
        if index is None or index.index != "numbered" or not isinstance(rows, list):
            continue
        held = [row if isinstance(row, Mapping) else {} for row in rows]
        numbers = line_numbers(index, [row.get(index.name) for row in held])
        emptied.extend(
            f"{table.name} row {number}"
            for number, row in zip(numbers, held, strict=True)
            if row and line_blank(table, row) and not holds_dropped(table, row)
        )
    return emptied


def line_blank(table: SchemaTable, row: Mapping[str, Any]) -> bool:
    """Whether *row*, one of a *table*'s, is a blank line of its sheet: one of a numbered table that
    holds nothing an underwriter types in it."""
    index = table.index
    if index is None or index.index != "numbered":
        return False
    return all(row.get(column.name) is None for column in table.typed_inputs)


def holds_dropped(table: SchemaTable, row: Mapping[str, Any]) -> bool:
    """Whether *row* holds a value under a name that *table* has no column of."""
    names = {column.name for column in table.columns}
    return any(value is not None for name, value in row.items() if name not in names)


@dataclass(frozen=True, slots=True)
class IndexProblem:
    """A typed index's problem on a quote's rows: its table, the column, the rows as the
    sheet numbers them, and what is wrong, said whole."""

    table: str
    column: str
    rows: tuple[int, ...]
    message: str


def typed_index_problems(
    spec: FormSpec, values: Mapping[str, Any], *, kept: str | None = None
) -> list[IndexProblem]:
    """Each typed index of an input table whose rows, as the sheets number them, include one
    holding anything the request reads but the index blank, two holding one value (compared
    as typed), or, a Text one, a value beyond ``index_text_limit``: the store keys a
    quote's rows by the index, so a quote holding one is neither priced nor saved
    (``typedIndexProblems`` in the view). A row holding nothing but its *kept* field, values
    in columns the form no longer holds, holds something."""
    # Imported here: the visibility rules read cells as this module types them.
    from haute._workbench_visibility import visibility

    priced = spec.model_copy(update={"sample": dict(values)})
    left_out = visibility(priced, priced.sample).left_out
    problems: list[IndexProblem] = []
    for table in spec.data_schema.tables:
        index = table.index
        if index is None or index.index != "typed" or not table.has_inputs:
            continue
        read = [
            column
            for column in table.inputs
            if column is not index and (table.name, column.name) not in left_out
        ]
        rows = values.get(table.name) or []
        blank: list[int] = []
        long: list[tuple[int, str]] = []
        places: dict[Any, list[int]] = {}
        for number, row in enumerate(rows, 1):
            raw = row.get(index.name)
            if not _filled(raw):
                if any(_filled(row.get(column.name)) for column in read) or (
                    kept is not None and row.get(kept) is not None
                ):
                    blank.append(number)
                continue
            value = _typed(index.type, trim_typed(raw)) if isinstance(raw, str) else raw
            if isinstance(value, str) and (limit := index_text_limit(value)):
                long.append((number, limit))
            places.setdefault(value, []).append(number)
        label = index.name
        for number in blank:
            problems.append(
                IndexProblem(
                    table.name,
                    index.name,
                    (number,),
                    f"{table.name}'s row {number} holds no {label}",
                )
            )
        for value, held in places.items():
            if len(held) > 1:
                problems.append(
                    IndexProblem(
                        table.name,
                        index.name,
                        tuple(held),
                        f"{table.name}'s rows {_listed(held)} hold {label} {key_text(value)}; "
                        f"each row's {label} is its own",
                    )
                )
        for number, limit in long:
            problems.append(
                IndexProblem(
                    table.name,
                    index.name,
                    (number,),
                    f"{table.name}'s row {number} holds a {label} longer than {limit}",
                )
            )
    return problems


def _record(
    table: SchemaTable,
    columns: Sequence[SchemaColumn],
    row: Mapping[str, str | bool],
    number: int,
    *,
    held: bool = False,
) -> dict[str, Any]:
    """Row *number*'s values in *columns* of *table* by column name, or nothing when nothing was
    typed in them: a numbered index holds the row's number, a typed one left blank nothing, and
    an amount of ``transaction_details`` is rounded to the table's decimal places. In a
    row *held* as a cancellation's is, its cells say which boxes are unticked and one left out
    holds nothing, but a project's own of ``transaction_details``, typed on it as on any entry;
    and an amount is as typed: what it gives back may have been charged to more places than the
    table has now (:func:`haute._workbench_charge.refund_places`)."""
    own = table.name == TRANSACTION_NAME
    typing = [row.get(column.name) for column in columns if column.index != "numbered"]
    if not any(_filled(raw) or (held and raw is False) for raw in typing):
        return {}
    record: dict[str, Any] = {}
    for column in columns:
        raw = row.get(column.name)
        if column.index == "numbered":
            record[column.name] = numbered_value(column, number)
        elif isinstance(raw, str) and trim_typed(raw):
            # Typed text, even in a box: a column whose type changed keeps what was typed.
            value = _typed(column.type, trim_typed(raw))
            places = None if held else _amount_places(table, column)
            if places is not None and isinstance(value, float):
                value = rounded_amount(value, places)
            record[column.name] = value
        elif raw is True:
            # A ticked box, even in a column that is no longer True/false.
            record[column.name] = True
        elif column.type == "bool" and (
            raw is False or not held or (own and column.name not in HAUTE_NAMES)
        ):
            record[column.name] = False
    return record


def starting_value(
    table: SchemaTable, column: SchemaColumn, kind: TransactionType = "quote"
) -> str | bool | None:
    """What a new entry of *kind* starts *column* with: its default, in a one-row input table,
    as if typed, a cancellation's own for the fee. None for none, for any other
    table's column, which takes none, and for one typed on other entries alone
    (:func:`haute._workbench_form.typed_on`), as the fee is on a new quote (``startingValue`` in
    the view)."""
    entries = typed_on(table, column.name)
    fee = table.name == TRANSACTION_NAME and column.name == FEE
    start = column.cancellation_default if fee and kind == "cancellation" else column.default_value
    if (
        not table.is_output(column.name)
        and (entries is None or kind in entries)
        and table.rows == "one"
        and not column.index
        and _filled(start)
    ):
        return start
    return None


def _starting(table: SchemaTable, column: SchemaColumn, raw: str | bool | None) -> bool:
    """Whether *raw* is the default a new quote starts *column* with, which is not typing."""
    start = starting_value(table, column)
    return start is not None and raw == start


def holds_typed(value: Any) -> bool:
    """Whether *value*, as a request or the store holds it, is anything typed: a box left unticked
    is nothing typed."""
    return not (value is None or value is False or value == "")


def _filled(raw: str | bool | None) -> bool:
    return raw is True or (isinstance(raw, str) and trim_typed(raw) != "")


def cell_said(raw: str | bool | None) -> bool:
    """Whether *raw* is a cell that says something: anything typed (:func:`_filled`), or a box that
    is unticked, as the sheets of a change of a policy say of each the policy holds unticked."""
    return raw is False or _filled(raw)


def typed_cell(column: SchemaColumn, raw: str | bool | None) -> Any:
    """What *raw*, a cell of *column* on the sheets of a quote, says: its text as the column's type
    holds it, true for a tick, whatever type the column has been given since, and with nothing
    typed in it null, or false for a box, which is then unticked."""
    if isinstance(raw, str) and (text := trim_typed(raw)):
        return _typed(column.type, text)
    if raw is True:
        return True
    return False if column.type == "bool" else None


def _typed(column_type: str, text: str) -> Any:
    """Typed text as its column's type holds it, read by the one grammar for a typed number
    (``haute._typed_numbers``, the view's ``readTypedNumber``); text that isn't of that type,
    as typed. An Integer column's digits are read exactly however large, not through a float."""
    if column_type not in ("int", "float"):
        return text
    if column_type == "int" and (whole := read_typed_whole(text)) is not None:
        return whole
    number = read_typed_number(text)
    return text if number is None else number
