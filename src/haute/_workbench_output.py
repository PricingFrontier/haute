"""The Workbench Output: the response's tables, filled from the frames connected to them.

A Workbench Output's ``tables`` are the response's tables the project's form defines,
given to it wherever it runs (``haute._workbench_nodes``, specs/workbench), as
:mod:`haute._workbench_tables` holds them. Each
table with a column is a port: the frame connected to it fills it, each column from the
frame's column of exactly its name, given its declared type, an amount of
``transaction_details`` rounded to that table's decimal places. A column the frame lacks or
holds with a type that does not fit, and a table nothing is connected to, fill with nulls,
so the pipeline runs while it is being built. A one-row table holds the quote's one row and
a many-row table any number. The node's result is its tables, by port; where the pipeline
answers a request they become the response for one quote, each table under its schema
table's name, as a quote holds its own tables, an input table's rows held to the quote's
rows of it by their key (:func:`workbench_response`). A table leading with the quote's
reference and option holds them blank in the node's own tables, whatever the frame holds,
and takes the quote's in the response: a pipeline never carries them through.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import polars as pl

from haute._output_assembler import render_output_document
from haute._polars_dtypes import NUMBER_KINDS, TEXT_KINDS, ColumnKind, column_kind
from haute._polars_utils import execution_collect, limited_python_scan
from haute._workbench_charge import rounded_amount
from haute._workbench_form import QUOTE_DETAILS_NAME, QUOTE_OPTION
from haute._workbench_tables import (
    WorkbenchColumn,
    WorkbenchTable,
    carries_identity,
    finite_document,
    holds_output,
    identity_of,
    output_misfit,
    parse_workbench_tables,
    port_tables,
    quote_schema,
    request_columns,
)
from haute.errors import ExecutionError


class WorkbenchOutputError(ExecutionError):
    """A Workbench Output that cannot fill its tables from the frames connected to it."""


class WorkbenchOutputTables(dict[str, pl.LazyFrame]):
    """A Workbench Output's result: its tables' frames by port, and the tables they fill.

    A ``dict`` of frames, as a multi-frame source's result is, so a preview shows each table
    and a walk keeps them as a bundle; ``tables`` lets :func:`workbench_response` build the
    response from them wherever the pipeline answers a request.
    """

    def __init__(self, frames: Mapping[str, pl.LazyFrame], tables: tuple[WorkbenchTable, ...]):
        super().__init__(frames)
        self.tables = tables


def workbench_output_tables(config: Mapping[str, Any]) -> tuple[WorkbenchTable, ...]:
    """The tables a Workbench Output fills, read from its *config*: those with a column."""
    tables = parse_workbench_tables(config.get("tables"), owner="Workbench Output")
    if not tables:
        raise WorkbenchOutputError(
            "This Workbench Output has no tables: add output tables to the workbench's "
            "schema and save it."
        )
    ports = port_tables(tables)
    if not ports:
        raise WorkbenchOutputError(
            "This Workbench Output's tables have no columns yet: add their columns in the "
            "workbench's schema and save it."
        )
    return ports


#: The column kinds that fill a column of each declared type.
_DECLARED_COLUMN_KINDS: Mapping[str, frozenset[ColumnKind]] = {
    "int": frozenset({"integer"}),
    "float": NUMBER_KINDS,
    "str": TEXT_KINDS,
    "bool": frozenset({"boolean"}),
    "date": frozenset({"date"}),
}


def column_fits(declared: str, dtype: pl.DataType) -> bool:
    """Whether a frame's column of *dtype* can fill a column declared *declared*."""
    kind = column_kind(dtype)
    return kind == "null" or kind in _DECLARED_COLUMN_KINDS[declared]


def fill_workbench_tables(
    frames: Mapping[str, pl.LazyFrame], tables: tuple[WorkbenchTable, ...]
) -> WorkbenchOutputTables:
    """Each table filled from the frame its port has in *frames*, by port.

    Nothing is collected: a connected one-row table checks it has one row when it is read.
    """
    filled: dict[str, pl.LazyFrame] = {}
    for table in tables:
        frame = frames.get(table.port)
        if frame is None:
            filled[table.port] = _unconnected(table)
            continue
        selection = _filled(table, frame)
        filled[table.port] = _exactly_one_row(table, selection) if table.one_row else selection
    return WorkbenchOutputTables(filled, tables)


def _unconnected(table: WorkbenchTable) -> pl.LazyFrame:
    """*table* with nothing connected: one row of nulls when it is one-row, else no rows."""
    rows = [None] if table.one_row else []
    return pl.LazyFrame(
        {column.name: rows for column in table.columns},
        schema={column.name: column.dtype for column in table.columns},
    )


def frame_columns(table: WorkbenchTable) -> list[WorkbenchColumn]:
    """The columns of *table* its frame fills, each where the frame holds it with a type that
    fits: every one but the quote's identity, which the quote gives
    (:func:`with_quote_identity`), and a numbered index of outputs alone, which the Workbench
    Output numbers."""
    return [column for column in request_columns(table) if column.name != _numbered(table)]


def _numbered(table: WorkbenchTable) -> str | None:
    """The name of *table*'s numbered index of outputs alone, None for none."""
    return table.key if table.index_kind == "numbered" else None


def _filled(table: WorkbenchTable, frame: pl.LazyFrame) -> pl.LazyFrame:
    """*table*'s columns from *frame*, each from its column of the same name, cast to its
    declared type; nulls where the frame lacks it or holds it with a type that does not fit,
    and in the quote's identity (:func:`frame_columns`); a numbered index of outputs alone
    numbered 1, 2, 3 in the frame's order, whatever the frame holds under its name, as text
    for a Text index."""
    schema = frame.collect_schema()
    fillable = {column.name for column in frame_columns(table)}
    numbered = _numbered(table)
    columns: list[pl.Expr] = []
    for column in table.columns:
        if column.name == numbered:
            columns.append(
                pl.int_range(1, pl.len() + 1, dtype=pl.Int64).cast(column.dtype).alias(column.name)
            )
        elif (
            column.name in fillable
            and column.name in schema
            and column_fits(column.type, schema[column.name])
        ):
            columns.append(pl.col(column.name).cast(column.dtype))
        else:
            columns.append(pl.lit(None, dtype=column.dtype).alias(column.name))
    # Added beside the frame's own columns, so a literal takes the frame's length (a select
    # of literals alone would be one row); then cut to the table's columns, in order.
    return frame.with_columns(columns).select([column.name for column in table.columns])


def _exactly_one_row(table: WorkbenchTable, selection: pl.LazyFrame) -> pl.LazyFrame:
    """*selection*, failing when it is read with other than exactly one row, its amounts rounded
    (:attr:`WorkbenchColumn.decimal_places`). They are rounded by the one rule every amount is,
    not by Polars' ``round``, which goes by the binary float: 1.005 to two places is 1.01."""
    amounts = [
        (column.name, column.decimal_places)
        for column in table.columns
        if column.decimal_places is not None
    ]

    def produce(_row_limit: int | None) -> pl.DataFrame:
        rows = execution_collect(selection, engine="streaming")
        if rows.height != 1:
            held = "no rows" if rows.height == 0 else f"{rows.height} rows"
            raise WorkbenchOutputError(
                f"The Workbench Output's {table.name!r} table has one row per quote, but the "
                f"frame connected to it has {held}. A Workbench Output answers one quote per "
                "request."
            )
        return rows.with_columns(
            pl.lit(rounded_amount(value, places), dtype=pl.Float64).alias(name)
            for name, places in amounts
            if (value := rows.item(0, name)) is not None
        )

    return limited_python_scan(produce, schema=selection.collect_schema())


def quote_identity(frames: object, names: Sequence[str]) -> pl.LazyFrame | None:
    """The quote's reference and option, under *names*, as the run's ``quote_details``
    frame holds them, in a Workbench Input's frames by port (a request's, a source's or
    those given to score); None when *frames* hold no such frame."""
    if not isinstance(frames, Mapping):
        return None
    details = frames.get(f"{QUOTE_DETAILS_NAME}_input")
    if not isinstance(details, (pl.DataFrame, pl.LazyFrame)):
        return None
    frame = details.lazy()
    if not set(names) <= set(frame.collect_schema().names()):
        return None
    return frame.select(list(names))


def with_quote_identity(filled: WorkbenchOutputTables, quote: object) -> WorkbenchOutputTables:
    """*filled* with every row of each table that leads with the quote's identity holding the
    quote's reference and option, read from the run's ``quote_details`` in *quote*, the
    Workbench Input's frames by port (:func:`quote_identity`), whatever the frame connected
    to the table held there; blank (null) without it. The one rule wherever the tables are
    read: a run's response (:func:`workbench_response`) and the graph walker's Workbench
    Output, previewed, run or scored. Nothing is collected: the quote is held to its one row
    as a table is read."""
    # The names are the tables' own (``WorkbenchTable.reference``), as the form gives them.
    names = identity_of(filled.tables)
    identity = None if names is None else quote_identity(quote, names)
    if names is None or identity is None:
        return filled
    one = _one_row_identity(identity)
    frames: dict[str, pl.LazyFrame] = {}
    for table in filled.tables:
        frame = filled[table.port]
        if carries_identity(table):
            frame = (
                frame.drop(list(names))
                .join(one, how="cross", maintain_order="left")
                .select(pl.col(column.name).cast(column.dtype) for column in table.columns)
            )
        frames[table.port] = frame
    return WorkbenchOutputTables(frames, filled.tables)


def _one_row_identity(identity: pl.LazyFrame) -> pl.LazyFrame:
    """*identity*, the quote's reference and option, read as :func:`_one_identity_row`
    reads it when the scan is read."""
    return limited_python_scan(
        lambda _row_limit: _one_identity_row(identity), schema=identity.collect_schema()
    )


def _one_identity_row(identity: pl.LazyFrame) -> pl.DataFrame:
    """*identity* collected, failing when it holds other than one row: a quote's
    ``quote_details`` holds one."""
    held = execution_collect(identity, engine="streaming")
    if held.height != 1:
        raise WorkbenchOutputError(
            f"The quote's {QUOTE_DETAILS_NAME} has {held.height} rows; its reference and "
            "option are read from its one row."
        )
    return held


def workbench_response(
    filled: WorkbenchOutputTables, quote: Mapping[str, Any] | None = None
) -> pl.LazyFrame:
    """The response for one quote: each table under its name, as a quote holds its tables.

    A one-row table is an object of its columns and a many-row table a list of them, every
    row of a table leading with the quote's reference and option holding the quote's
    (:func:`with_quote_identity`, from *quote*, the Workbench Input's frames by port). An
    input table's rows are held to the quote's rows of it by their index
    (:func:`haute._workbench_tables.output_misfit`), a misfit refused, and a row holding no
    output value is left out, as the store cannot tell it from a row the pricing left out; a
    table of outputs alone's typed index or index of values is held to its own rules. The
    schema is the tables' without collecting; the tables are read when the response is.
    """
    filled = with_quote_identity(filled, quote)
    tables = filled.tables
    schema = quote_schema(tables)

    def produce(_row_limit: int | None) -> pl.DataFrame:
        document: dict[str, Any] = {}
        for table in tables:
            rows = execution_collect(filled[table.port], engine="streaming").to_dicts()
            if table.key is not None:
                rows = fitted_rows(table, rows, quote)
            # A one-row table has been read with exactly its one row.
            document[table.name] = rows[0] if table.one_row else rows
        return pl.DataFrame([document], schema=schema)

    return limited_python_scan(produce, schema=schema)


def fitted_rows(
    table: WorkbenchTable, rows: list[dict[str, Any]], quote: Mapping[str, Any] | None
) -> list[dict[str, Any]]:
    """*rows* of a many-row output side held to the quote's rows of its table, refused when
    they do not fit, each holding no output value left out; a table of outputs alone's held
    to its index's own rules, every row kept. Without the quote's frames, as a node preview
    has none, they are left as they are."""
    if quote is None:
        return rows
    assert table.key is not None
    if table.index_kind is not None:
        misfit = output_misfit(table, [row.get(table.key) for row in rows], [])
        if misfit is not None:
            raise WorkbenchOutputError(misfit)
        return rows
    frame = quote.get(f"{table.name}_input")
    request = (
        []
        if not isinstance(frame, pl.DataFrame | pl.LazyFrame)
        else execution_collect(frame.lazy().select(table.key), engine="streaming")
        .to_series()
        .to_list()
    )
    misfit = output_misfit(table, [row.get(table.key) for row in rows], request)
    if misfit is not None:
        raise WorkbenchOutputError(misfit)
    aside = {table.key, QUOTE_OPTION, table.reference} if carries_identity(table) else {table.key}
    outputs = [column.name for column in table.columns if column.name not in aside]
    return [row for row in rows if any(holds_output(row.get(name)) for name in outputs)]


def priced_document(response: pl.DataFrame) -> dict[str, Any]:
    """The document a pricing of one quote answers, its *response* collected: rendered as a
    deployed pipeline's answer is, a number that is not finite left empty as the quote store
    keeps it. Whatever prices a quote whole, the underwriter app, a test quote or Preview,
    answers through here, so all of them answer alike."""
    [document] = render_output_document(response)
    finite: dict[str, Any] = finite_document(document)
    return finite


def as_response(result: Any, quote: Mapping[str, Any] | None = None) -> Any:
    """A response node's result as the frame a request is answered with.

    A Workbench Output's tables become their response for the quote whose Workbench Input
    frames, by port, are *quote* (:func:`workbench_response`); a Quote Response's result is
    its response already.
    """
    if isinstance(result, WorkbenchOutputTables):
        return workbench_response(result, quote)
    return result
