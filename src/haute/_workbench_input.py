"""The Workbench Input: a quote's tables, read as dataframes (specs/workbench).

Its ``tables`` are the workbench's input tables and its ``sample`` the sample quote typed
while building, given from the form wherever it runs (``haute._workbench_nodes``), the sample
as a request holds one: each table under its name, an object for a one-row table and a list
of objects for a many-row one. It reads no data file and walks no JSON
path: the quote's shape is the tables'. :func:`read_quote` gives one frame per port, each
column typed as declared, and refuses a part of the quote that is not of its table's shape
or a value that is not of its column's type, naming it. Without a request, in editor runs
and previews and in generated code, :func:`workbench_table_frames` reads the sample as a
request is read, so a sample prices as the quote it stands for would when deployed; while
there is no sample, every table is one row of nulls. A deployed pipeline reads the request
through :func:`workbench_request_frames`, from the records as they were sent.

A quote is priced for the full term whatever it changes: what is typed of its charges and the
version of the policy it changes (``transaction_details`` and ``haute_previous``) are read by
``haute._workbench_change``, which sends neither, so a request holding either is a caller's own
and is refused, as is an MTA or a cancellation from anyone but Haute (:func:`_refuse_change`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import polars as pl

from haute._json_values import JsonValueError, json_value
from haute._polars_utils import execution_collect
from haute._workbench_form import (
    PREVIOUS_KEY,
    QUOTE_DETAILS_NAME,
    QUOTE_OPTION,
    REFUSED_KEY,
    TRANSACTION_TYPE,
    TRANSACTION_TYPES,
    entry_details,
    entry_type,
    rating_date,
)
from haute._workbench_tables import (
    WorkbenchColumn,
    WorkbenchTable,
    WorkbenchTablesError,
    carries_identity,
    parse_workbench_tables,
    port_tables,
    request_columns,
    request_key_problem,
)
from haute._workbench_transaction import CHARGE_NAMES, TRANSACTION_NAME

#: The identity a quote that is not one of the app's is priced under: the sample in the
#: editor, Preview and generated code, the quote of nulls deploy's dry run reads, and the
#: one quote of an app without a quote store. A quote's identity is never blank.
STAND_IN_REFERENCE = 12345
STAND_IN_OPTION = 1


class WorkbenchInputError(WorkbenchTablesError):
    """A Workbench Input that cannot give its frames: no port, or a quote that does not fit.

    A public contract error of its own code: a preview's worker reports it by its class.
    """

    error_code = "workbench_input_invalid"


def workbench_input_tables(config: Mapping[str, Any]) -> tuple[WorkbenchTable, ...]:
    """A Workbench Input's ports, read from its *config*: its tables with columns, in order.

    Read from the tables alone, never the sample, so a sample that does not fit stops
    nothing that only needs the ports.
    """
    tables = parse_workbench_tables(config.get("tables"), owner="Workbench Input")
    if not tables:
        raise WorkbenchInputError(
            "This Workbench Input has no tables: add input tables to the workbench's schema "
            "and save it."
        )
    ports = port_tables(tables)
    if not ports:
        raise WorkbenchInputError(
            "This Workbench Input's tables have no columns yet: add their columns in the "
            "workbench's schema and save it."
        )
    return ports


def workbench_table_labels(config: Mapping[str, Any]) -> tuple[str, ...]:
    """A Workbench Input's ports' labels, ``<table>_input``, in schema order."""
    return tuple(table.port for table in workbench_input_tables(config))


def read_quote(
    tables: Sequence[WorkbenchTable], quote: object, *, what: str = "the quote"
) -> dict[str, pl.DataFrame]:
    """Each of *tables* as the frame *quote* gives it under the table's name, typed as
    declared, by its port.

    A one-row table is its one row, of nulls when the quote does not hold it; a many-row
    table is the rows the quote holds, none when it does not. A part that is not of its
    table's shape, a value that is not of its column's type, or a keyed table's rows
    missing their key or holding one twice (:func:`request_key_problem`), raises
    :class:`WorkbenchInputError` naming it, with *what* naming the quote itself; a key the
    tables do not name is not read, and a column a row does not hold is null.

    With ``quote_details`` among the tables, the quote names its reference and option there
    and nowhere else, and every row of every table leading with them takes them
    (:func:`haute._workbench_tables.carries_identity`). ``transaction_details`` says what change it
    is, ``quote`` when it says nothing, and the day whose rates price it is worked out where it does
    not say it (:func:`_rated`). A many-row table's rows are in the order the quote gives them.
    """
    if not isinstance(quote, dict):
        raise WorkbenchInputError(f"{what} is {_kind(quote)}, not an object")
    identity = _identity(tables, quote, what)
    frames: dict[str, pl.DataFrame] = {}
    for table in tables:
        rows = _rows(table, quote.get(table.name))
        if carries_identity(table):
            if identity is None:
                raise WorkbenchInputError(
                    f"{table.name} leads with the quote's {table.reference} and "
                    f"{QUOTE_OPTION}, which a quote gives in {QUOTE_DETAILS_NAME}, and the "
                    f"tables hold no {QUOTE_DETAILS_NAME}"
                )
            rows = [_identified(table, row, index, identity) for index, row in enumerate(rows)]
        if table.name == TRANSACTION_NAME:
            details = quote.get(QUOTE_DETAILS_NAME)
            rows = [_rated(_saying_its_type(table, row), details) for row in rows]
        frame = _frame(table, rows)
        check_request_keys(table, frame)
        frames[table.port] = frame
    return frames


def read_values(table: WorkbenchTable, part: object) -> dict[str, Any]:
    """*part*, what a quote holds of the one-row *table*, each value as its column's type holds
    it, by the column's name: refused as :func:`read_quote` refuses one that does not fit."""
    [row] = _rows(table, part)
    schema = table.frame_schema
    return {
        column.name: _value(
            column, schema[column.name], row.get(column.name), _spot(table, column, 0)
        )
        for column in table.columns
    }


def rating_date_problem(given: object, day: str | None) -> str:
    """Why *given* is not the day whose rates price a quote, which Haute works out as *day*."""
    works_out = "nothing, as it has no inception_date" if day is None else day
    return (
        f"{TRANSACTION_NAME}.rating_date is {given}, and Haute works out {works_out}: leave it out"
    )


def _rated(row: Mapping[str, Any], details: object) -> Mapping[str, Any]:
    """*row*, a quote's ``transaction_details`` beside its *details*, what it holds as
    ``quote_details``, with the day whose rates price it, worked out when it does not say it
    (:func:`haute._workbench_form.rating_date`); refused when it says another."""
    given = row.get("rating_date")
    day = rating_date(entry_details({QUOTE_DETAILS_NAME: details, TRANSACTION_NAME: row}))
    if given is not None and given != day:
        raise WorkbenchInputError(rating_date_problem(given, day))
    return {**row, "rating_date": day}


def check_request_keys(table: WorkbenchTable, frame: pl.DataFrame | pl.LazyFrame) -> None:
    """Refuse a keyed input side's rows of *frame* when one holds no key or two hold one,
    as :func:`request_key_problem` says: what a request read, or a frame ``Pipeline.score``
    is given, never prices a row whose outputs could not be put back on it."""
    if table.key is None:
        return
    # A frame already in memory, as every table a quote was just read into is, holds its
    # keys: a query for them costs each keyed table of each read a round trip.
    keys = (
        frame.get_column(table.key)
        if isinstance(frame, pl.DataFrame)
        else execution_collect(frame.select(table.key), engine="streaming").to_series()
    )
    problem = request_key_problem(table, keys.to_list())
    if problem is not None:
        raise WorkbenchInputError(problem)


def _identity(
    tables: Sequence[WorkbenchTable], quote: Mapping[str, Any], what: str
) -> dict[str, Any] | None:
    """The quote's reference and option by name, read from its ``quote_details``; None when
    the tables hold no ``quote_details`` with them. Refused, naming the spot, when either is
    missing or does not fit: a quote's identity is never blank. A quote holding no
    ``quote_details`` at all, as a test quote written before the pipeline read a workbench's
    does, is told what to add."""
    column = _reference(tables)
    if column is None:
        return None
    named = column.name
    numeric = column.type == "int"
    part = quote.get(QUOTE_DETAILS_NAME)
    if part is None:
        example = "12345" if numeric else '"Q-1"'
        raise WorkbenchInputError(
            f"{what} holds no {QUOTE_DETAILS_NAME}: a quote names its {named} and {QUOTE_OPTION} "
            f'there, as "{QUOTE_DETAILS_NAME}": {{"{named}": {example}, "{QUOTE_OPTION}": 1}}, '
            "beside the workbench's other tables by name"
        )
    held = part if isinstance(part, dict) else {}
    reference = held.get(named)
    option = held.get(QUOTE_OPTION)
    valid = (
        type(reference) is int and 0 <= reference < 2**63
        if numeric
        else isinstance(reference, str) and bool(reference.strip())
    )
    if not valid:
        raise WorkbenchInputError(
            f"{QUOTE_DETAILS_NAME}.{named} is {_shown(reference)}: {what} names the quote's "
            f"reference, {'a non-negative integer' if numeric else 'a text'}"
        )
    if isinstance(option, bool) or not isinstance(option, int) or option < 1:
        raise WorkbenchInputError(
            f"{QUOTE_DETAILS_NAME}.{QUOTE_OPTION} is {_shown(option)}: {what} names the quote's "
            "option, a whole number from 1"
        )
    return {named: reference, QUOTE_OPTION: option}


def _reference(tables: Sequence[WorkbenchTable]) -> WorkbenchColumn | None:
    """The reference column declared by quote_details, including its storage type."""
    details = next((table for table in tables if table.name == QUOTE_DETAILS_NAME), None)
    return None if details is None or details.reference is None else details.columns[0]


def _identified(
    table: WorkbenchTable, row: Mapping[str, Any], index: int, identity: Mapping[str, Any]
) -> Mapping[str, Any]:
    """*row* holding the quote's *identity*; refused when it gives either itself, as a
    request gives them in ``quote_details`` alone."""
    for name in identity:
        if name in row:
            spot = f"{table.name}{'' if table.one_row else f'[{index}]'}.{name}"
            raise WorkbenchInputError(
                f"{spot} is given, and a quote gives its {name} in {QUOTE_DETAILS_NAME} alone"
            )
    return {**row, **identity}


def _saying_its_type(table: WorkbenchTable, row: Mapping[str, Any]) -> Mapping[str, Any]:
    """*row*, a quote's ``transaction_details``, saying what change the quote is, ``quote`` when it
    does not; refused when it says anything but one of the three."""
    given = row.get(TRANSACTION_TYPE)
    kind = entry_type(given)
    if kind is None:
        *others, last = TRANSACTION_TYPES
        raise WorkbenchInputError(
            f"{table.name}.{TRANSACTION_TYPE} is {_shown(given)}: it is {', '.join(others)} "
            f"or {last}"
        )
    return {**row, TRANSACTION_TYPE: kind}


def _rows(table: WorkbenchTable, part: object) -> list[Mapping[str, Any]]:
    if part is None:
        return [{}] if table.one_row else []
    if table.one_row:
        if not isinstance(part, dict):
            raise WorkbenchInputError(f"{table.name} is {_kind(part)}, not an object")
        return [part]
    if not isinstance(part, list):
        raise WorkbenchInputError(f"{table.name} is {_kind(part)}, not a list")
    for index, row in enumerate(part):
        if not isinstance(row, dict):
            raise WorkbenchInputError(f"{table.name}[{index}] is {_kind(row)}, not a row")
    return part


def _frame(table: WorkbenchTable, rows: Sequence[Mapping[str, Any]]) -> pl.DataFrame:
    schema = table.frame_schema
    columns = {
        column.name: [
            _value(column, schema[column.name], row.get(column.name), _spot(table, column, index))
            for index, row in enumerate(rows)
        ]
        for column in table.columns
    }
    return pl.DataFrame(columns, schema=schema)


def _spot(table: WorkbenchTable, column: WorkbenchColumn, index: int) -> str:
    """Where a value sits in a quote: ``policy.limit``, or ``items[2].value`` in a list."""
    row = "" if table.one_row else f"[{index}]"
    return f"{table.name}{row}.{column.name}"


def _value(column: WorkbenchColumn, dtype: pl.DataType, value: object, spot: str) -> Any:
    """*value* as the column's type holds it, or a refusal naming *spot* and the type.

    The check is :func:`json_value`'s: an integer within
    the column's range, a float the column holds exactly, a string, a boolean, an ISO date.
    """
    try:
        return json_value(value, dtype)
    except JsonValueError:
        raise WorkbenchInputError(f"{spot} is {_shown(value)}, not {column.type!r}") from None


def _kind(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, dict):
        return "an object"
    if isinstance(value, list):
        return "a list"
    return "a value"


def _shown(value: object) -> str:
    """*value* as a refusal shows it: its repr, cut short."""
    text = repr(value)
    return text if len(text) <= 40 else text[:39] + "…"


def null_quote(tables: Sequence[WorkbenchTable]) -> dict[str, Any]:
    """One quote holding *tables* with nothing filled in: one row of nulls each, of the
    columns a request gives it, but a keyed table's key, its ``null_key``, and the stand-in
    identity in ``quote_details``.

    What the previews run on while the workbench has supplied no sample, and what deploy's
    dry run reads, so it checks the pipeline on those rows. It is a new quote.
    """
    quote: dict[str, Any] = {}
    for table in tables:
        row: dict[str, Any] = {column.name: None for column in request_columns(table)}
        if table.key is not None:
            # A many-row table's key says which row is which, so its one row holds one.
            row[table.key] = table.null_key
        quote[table.name] = row if table.one_row else [row]
    return with_stand_in(tables, quote)


def with_stand_in(tables: Sequence[WorkbenchTable], quote: Mapping[str, Any]) -> dict[str, Any]:
    """*quote* with the stand-in identity (:data:`STAND_IN_REFERENCE`, :data:`STAND_IN_OPTION`)
    in its ``quote_details`` when the tables hold one with the identity, over whatever it
    held: a quote that is not one of the app's is priced under it."""
    column = _reference(tables)
    if column is None:
        return dict(quote)
    held = quote.get(QUOTE_DETAILS_NAME)
    row = dict(held) if isinstance(held, dict) else {}
    named = column.name
    stand_in = STAND_IN_REFERENCE if column.type == "int" else str(STAND_IN_REFERENCE)
    row.update({named: stand_in, QUOTE_OPTION: STAND_IN_OPTION})
    return {**quote, QUOTE_DETAILS_NAME: row}


def workbench_table_frames(
    config: Mapping[str, Any],
    *,
    port_columns: Mapping[str, frozenset[str] | set[str] | None] | None = None,
) -> dict[str, pl.LazyFrame]:
    """A Workbench Input's frames without a request: its sample's rows, typed as declared.

    The sample, the quote the workbench's form gives, is read as a request is, so
    the sample prices as the quote it stands for would when deployed: a many-row table it
    does not hold has no rows, and a one-row table its one row of nulls. While there is no
    sample (none, or nothing typed in it), every table is one row of nulls, the
    :func:`null_quote`, so the pipeline previews before the workbench supplies values. The
    sample is read whole, every port and every column whatever *port_columns* asks for, and
    only then cut to it, so every reader finds the same misfit. The sample is priced under
    the stand-in identity (:func:`with_stand_in`). One that is an MTA or a cancellation is
    priced for the full term on its own details, as every quote is; one that cannot be made of the
    version it changes comes as why it cannot (``REFUSED_KEY``), and is refused saying so.
    """
    tables = workbench_input_tables(config)
    sample = config.get("sample")
    if sample is None or sample == {}:
        quote: object = null_quote(tables)
    elif isinstance(sample, dict):
        if REFUSED_KEY in sample:
            raise WorkbenchInputError(sample[REFUSED_KEY])
        quote = with_stand_in(tables, sample)
    else:
        quote = sample
    try:
        read = read_quote(tables, quote, what="the sample")
    except WorkbenchInputError as exc:
        raise WorkbenchInputError(
            f"The workbench's sample does not fit this Workbench Input's tables: {exc}. "
            "Correct it in the workbench and save it."
        ) from exc
    return {
        table.port: read[table.port].select(columns).lazy()
        for table, columns in _demanded(tables, port_columns)
    }


def _refuse_change(quote: Mapping[str, Any]) -> None:
    """Refuse what a caller of a deployed pipeline cannot ask: an MTA or a cancellation, which
    it would price as a new quote, the version one changes, and what is typed of a charge."""
    held = quote.get(TRANSACTION_NAME)
    transaction = held if isinstance(held, Mapping) else {}
    kind = transaction.get(TRANSACTION_TYPE)
    typed = next((name for name in transaction if name in CHARGE_NAMES), None)
    asked: str | None = None
    if entry_type(kind) in ("mta", "cancellation"):
        asked = f"{TRANSACTION_NAME}.{TRANSACTION_TYPE} is {kind!r}"
    elif PREVIOUS_KEY in quote:
        asked = f"{PREVIOUS_KEY} is given"
    elif typed is not None:
        asked = f"{TRANSACTION_NAME}.{typed} is given"
    if asked is not None:
        raise WorkbenchInputError(
            f"{asked}, and this endpoint prices new quotes; an MTA or a cancellation is priced "
            "by the underwriter app"
        )


def workbench_request_frames(
    config: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    *,
    of_change: bool = False,
) -> dict[str, pl.DataFrame]:
    """A deployed pipeline's frames: the one quote in *records*, read through the tables.

    *records* are the request's quotes as they were sent, one object each, untyped: the
    reader types each value as its column holds it and refuses a misfit naming the spot,
    where a frame built from them by inference would refuse it as Polars does. A request of
    several quotes is refused, as a Workbench Output answers one quote per request. *of_change*
    says that Haute itself prices it for an MTA (``haute._workbench_change``); anyone else's
    asking for one is refused (:func:`_refuse_change`).
    """
    tables = workbench_input_tables(config)
    if len(records) != 1:
        raise WorkbenchInputError(
            f"A Workbench Input reads one quote per request, and this request holds {len(records)}."
        )
    try:
        if not of_change and isinstance(records[0], Mapping):
            _refuse_change(records[0])
        return read_quote(tables, records[0], what="the request")
    except WorkbenchInputError as exc:
        raise WorkbenchInputError(
            f"The request does not fit this Workbench Input's tables: {exc}."
        ) from exc


def _demanded(
    tables: Sequence[WorkbenchTable],
    port_columns: Mapping[str, frozenset[str] | set[str] | None] | None,
) -> list[tuple[WorkbenchTable, list[str]]]:
    """The ports asked for, each with the columns it needs in schema order; all without a demand."""
    if port_columns is None:
        return [(table, [column.name for column in table.columns]) for table in tables]
    by_port = {table.port: table for table in tables}
    demanded: list[tuple[WorkbenchTable, list[str]]] = []
    for name, requested in port_columns.items():
        table = by_port.get(name)
        if table is None:
            raise ValueError(f"port_columns requests unknown port {name!r}")
        declared = [column.name for column in table.columns]
        if requested is None:
            demanded.append((table, declared))
            continue
        missing = set(requested) - set(declared)
        if missing:
            raise ValueError(
                f"port_columns[{name!r}] requests missing declared column(s): {sorted(missing)!r}"
            )
        # An empty demand is cardinality-only: one carrier column keeps the rows.
        kept = [column for column in declared if column in requested]
        demanded.append((table, kept or declared[:1]))
    return demanded
