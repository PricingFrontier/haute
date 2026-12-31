"""A quote's values as the store's rows, and its rows as the sheets' values (specs/workbench).

A save's input rows come from one path: the cells, with the app's details set over them,
built into the request a pricing builds (:func:`haute._workbench_versions.entry_rows`:
without what the quote leaves out, preset rows placed, numbers typed), each value then read by
the rule a request is read by (:func:`haute._json_values.json_value`), with the quote's identity
on every row and a many-row table's rows keyed by its index, a numbered one holding each row's
number on the sheet. A value its column's type does not hold, or a typed index blank,
repeated or too long, refuses the save, naming every such cell. Output rows are the
pricing's typed document's, a value that is not finite kept as null. Read back, each value is
the cell text it reads as, a many-row table's rows in its index's order, and the output
tables are rendered as the pricing route renders them.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterator, Mapping, Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, Connection, Table, select, type_coerce

from haute._json_values import JsonValueError, json_value
from haute._output_assembler import prune_document
from haute._quote_store._schema import IntegerReference, StoreSchema
from haute._quote_store._store import MisfitCell, QuoteStoreError, QuoteValuesError
from haute._temporal_text import read_datetime
from haute._workbench_charge import Charges
from haute._workbench_form import (
    QUOTE_DETAILS_NAME,
    QUOTE_OPTION,
    TRANSACTION_TYPE,
    Cell,
    FormSpec,
    SchemaColumn,
    SchemaTable,
    cancels,
    changes_policy,
    entry_type,
    identity_names,
    kept_whole,
)
from haute._workbench_tables import (
    RowGapsError,
    WorkbenchTable,
    cell_said,
    check_row_gaps,
    holds_output,
    index_order,
    index_values,
    input_tables,
    line_numbers,
    numbered_places,
    numbered_value,
    output_tables,
    pipeline_tables,
    preset_rows,
    priced_tables,
    request_columns,
    rows_numbered,
    sheet_cell,
    starting_value,
    typed_index_problems,
)
from haute._workbench_transaction import (
    FEE_CHARGED,
    PREMIUM_CHARGED,
    TOTAL_CHARGED,
    TRANSACTION_NAME,
    unread_on,
)
from haute._workbench_versions import EntryRows, entry_rows
from haute._workbench_visibility import visibility

#: The values typed into the sheets: by table name, rows keyed by column name, as typed.
Values = dict[str, list[dict[str, Cell]]]
#: A table's rows as the store holds them, by column name.
Rows = list[dict[str, Any]]
#: Each output table's rows by name, as the pricing route answers them.
PricedTables = dict[str, list[Any]]

#: The field of a row holding its values in store columns the form no longer holds, as JSON
#: text by column name (READ-05). No sheet shows it and no pricing reads it: it moves with its
#: row through inserts and deletes, and a save writes it back. ``$`` starts no column's id or
#: name, so it is never a cell.
KEPT_KEY = "$kept"
#: The field of a many-row table's row naming the stored row it is, by :func:`row_key`, on the
#: sheets of a quote opened to amend, and like the kept field in every other way.
ROW_KEY = "$row"
#: Each input table's kept columns, by table name, each by its name and kind.
KeptColumns = Mapping[str, Sequence[tuple[str, str]]]


def row_key(value: Any) -> str:
    """A many-row table's stored index *value* as the text that names its row."""
    return value.isoformat() if isinstance(value, date) else str(value)


def _too_sparse(why: RowGapsError) -> QuoteStoreError:
    """Why a numbered table's rows are neither read nor written, being as far apart as *why* says,
    and what to do."""
    return QuoteStoreError(
        f"{why} Remove empty rows, use a Typed index, or migrate the stored keys to consecutive "
        "row numbers."
    )


def _carries_kept(row: Mapping[str, Any]) -> bool:
    """Whether *row* carries a kept field: a row whose cells are all empty still holds the
    values in it, so a save keeps the row (only deleting it deletes them)."""
    return row.get(KEPT_KEY) is not None


def _kept_json(row: Mapping[str, Any], columns: Sequence[tuple[str, str]]) -> str | None:
    """*row*'s values in its kept *columns* as the field's JSON text, None when it holds none."""
    held: dict[str, Any] = {}
    for name, _kind in columns:
        value = row.get(name)
        if isinstance(value, datetime | date):
            value = value.isoformat()
        elif isinstance(value, float) and not math.isfinite(value):
            value = None
        if value is not None:
            held[name] = value
    return json.dumps(held, sort_keys=True, separators=(",", ":")) if held else None


def _typed_kept(value: Any, kind: str) -> Any:
    """*value* as a kept column of *kind* holds it; :class:`ValueError` when it does not fit."""
    if value is None:
        return None
    if kind == "integer" and isinstance(value, int) and not isinstance(value, bool):
        return value
    if kind == "float" and isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    if kind == "string" and isinstance(value, str):
        return value
    if kind == "boolean" and isinstance(value, bool):
        return value
    if kind == "date" and isinstance(value, str):
        return date.fromisoformat(value)
    if kind == "datetime" and isinstance(value, str):
        return read_datetime(value)
    raise ValueError(value)


def _kept_values(
    text: Any, table: SchemaTable, columns: Sequence[tuple[str, str]], row: int | None
) -> dict[str, Any]:
    """The values the kept field *text* of *table*'s *row* holds, typed as the store holds
    them: refused (:class:`QuoteValuesError`), naming them, for a column the form holds, one
    the store does not hold, or a value its column's kind does not hold."""
    try:
        held = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        held = None
    if not isinstance(held, dict):
        raise QuoteValuesError(
            f"A row of {table.name} carries a {KEPT_KEY} field that is not an object of values, "
            "so the quote was not saved.",
            cells=[MisfitCell(table=table.name, row=row, column=KEPT_KEY)],
        )
    kinds = dict(columns)
    form_columns = {column.name for column in table.columns}
    named = sorted(name for name in held if name in form_columns or name not in kinds)
    if named:
        raise QuoteValuesError(
            f"A row of {table.name} carries values for "
            + ", ".join(named)
            + ", which are no columns the store keeps outside the form, so the quote was not "
            "saved.",
            cells=[MisfitCell(table=table.name, row=row, column=name) for name in named],
        )
    typed: dict[str, Any] = {}
    misfits: list[str] = []
    for name, value in held.items():
        try:
            typed[name] = _typed_kept(value, kinds[name])
        except ValueError:
            misfits.append(name)
    if misfits:
        raise QuoteValuesError(
            f"A row of {table.name} carries values not of their store columns' kinds: "
            + ", ".join(sorted(misfits))
            + "; the quote was not saved.",
            cells=[MisfitCell(table=table.name, row=row, column=name) for name in sorted(misfits)],
        )
    return typed


def _label(column: SchemaColumn) -> str:
    return column.label or column.name


def input_rows(
    form: FormSpec,
    values: Values,
    identity: tuple[str, int],
    kept: KeptColumns | None = None,
    policy: Mapping[str, Any] | None = None,
    *,
    cancelled: Mapping[str, Rows] | None = None,
    prepared: EntryRows | None = None,
) -> dict[str, Rows]:
    """Each input table's rows for *values*, by table name, as the store writes them: a one-row
    table its one row, nulls where nothing is typed; a many-row table its typed rows, each
    under its index's value, a numbered one's its number on the sheet; and an MTA's those of its
    *policy*, the inputs of the version it changes (:func:`version_inputs`), with what is typed on
    them (:func:`haute._workbench_versions.entry_rows`). Refused
    (:class:`QuoteValuesError`), naming each cell, when a typed index is blank on a row holding
    anything, repeated or too long (:func:`typed_index_problems`), or any value is not of its
    column's type. With *kept*, the store's columns outside the form, each row also writes back
    the values its kept field carries (READ-05)."""
    problems = typed_index_problems(form, values, kept=None if kept is None else KEPT_KEY)
    if problems:
        index_labels = {
            (table.name, column.name): _label(column)
            for table in form.data_schema.tables
            for column in table.columns
        }
        raise QuoteValuesError(
            "The rows' keys are not their own, so the quote was not saved: "
            + "; ".join(problem.message for problem in problems)
            + ".",
            cells=[
                MisfitCell(
                    table=problem.table,
                    row=row,
                    column=index_labels.get((problem.table, problem.column), problem.column),
                )
                for problem in problems
                for row in problem.rows
            ],
        )
    carried = None if kept is None else _carries_kept
    # A row kept only for a retired column must be stored but never sent to pricing.
    if prepared is not None and (
        cancelled is not None
        or not kept
        or not any(_carries_kept(row) for name in kept for row in values.get(name, []))
    ):
        entry = prepared
    else:
        previous = None if policy is None else {"inputs": policy}
        entry = entry_rows(form, values, previous, carried=carried)
    request, numbers = entry.request, entry.numbers
    by_name = {table.name: table for table in input_tables(form)}
    cancelled_inputs = None if cancelled is None else sheet_numbered(form, cancelled)
    reference, option = identity
    misfits: list[MisfitCell] = []
    rows: dict[str, Rows] = {}
    for table in form.data_schema.tables:
        if not table.has_inputs:
            continue
        workbench = by_name[table.name]
        if cancelled_inputs is not None and table.name not in (
            QUOTE_DETAILS_NAME,
            TRANSACTION_NAME,
        ):
            # A cancellation copies typed inputs, including preset rows absent from today's
            # sheets. Outputs belong to the source price and must never follow them.
            names = [column.name for column in request_columns(workbench)]
            if kept is not None:
                names.extend(name for name, _ in kept.get(table.name, ()))
            rows[table.name] = [
                {
                    **{name: row[name] for name in names},
                    form.reference: reference,
                    QUOTE_OPTION: option,
                }
                for row in cancelled_inputs[table.name]
            ]
            continue
        labels = {column.name: _label(column) for column in table.columns}
        part = request.get(table.name)
        many = table.rows == "many"
        records: list[Mapping[str, Any]]
        if many:
            records = part if isinstance(part, list) else []
        else:
            records = [part if isinstance(part, dict) else {}]
        sheet = numbers.get(table.name, [])
        if table.index is not None and table.index.index == "numbered":
            try:
                check_row_gaps(table, table.index, sheet)
            except RowGapsError as exc:
                raise _too_sparse(exc) from None
        written: Rows = []
        for place, record in enumerate(records):
            row: dict[str, Any] = {}
            for column in request_columns(workbench):
                try:
                    row[column.name] = json_value(record.get(column.name), column.dtype)
                except JsonValueError:
                    misfits.append(
                        MisfitCell(
                            table=table.name,
                            row=sheet[place] if many else None,
                            column=labels.get(column.name, column.name),
                        )
                    )
            row[form.reference] = reference
            row[QUOTE_OPTION] = option
            numbered = table.index
            if numbered is not None and numbered.index == "numbered":
                # A numbered index is the row's number on the sheet, and keys it in the store:
                # set here too, since a row carried for its kept values gives the request none.
                row[numbered.name] = numbered_value(numbered, sheet[place])
            if kept is not None and table.name != QUOTE_DETAILS_NAME:
                # In the order the request's rows stand, an index of values' order included,
                # so each row's kept field is its own.
                typed = preset_rows(table, values.get(table.name) or [], cancels(values))
                index = sheet[place] - 1 if many else 0
                source = typed[index] if 0 <= index < len(typed) else {}
                # Every row names each kept column, a value or null: one insert writes them.
                row.update(dict.fromkeys(name for name, _ in kept.get(table.name, ())))
                text = source.get(KEPT_KEY)
                if text is not None:
                    row.update(
                        _kept_values(
                            text, table, kept.get(table.name, ()), sheet[place] if many else None
                        )
                    )
            written.append(row)
        rows[table.name] = written
    if misfits:
        named = "; ".join(str(cell) for cell in misfits)
        raise QuoteValuesError(
            f"These values are not of their columns' types, so the quote was not saved: {named}.",
            cells=misfits,
        )
    return rows


def sheet_places(form: FormSpec, values: Values) -> dict[str, list[int]]:
    """The number on the sheet, from 1, of each of the rows :func:`input_rows` makes of
    *values* with their kept fields, by many-row table."""
    numbers = entry_rows(form, values, None, carried=_carries_kept).numbers
    return {
        table.name: numbers.get(table.name, [])
        for table in form.data_schema.tables
        if table.has_inputs and table.rows == "many"
    }


def _finite(value: Any) -> Any:
    """*value*, a float that is not finite as null."""
    return None if isinstance(value, float) and not math.isfinite(value) else value


def output_rows(
    form: FormSpec, document: Mapping[str, Any] | None, identity: tuple[str, int]
) -> dict[str, Rows]:
    """Each output table's rows from the pricing's typed *document*, by table name: none when
    the quote is saved unpriced; a value that is not finite as null; the quote's identity on
    every row of a table leading with it; a many-row table's numbered index numbered in the
    pricing's order, any other holding the answer's values."""
    by_name = {table.name: table for table in output_tables(form)}
    reference, option = identity
    rows: dict[str, Rows] = {}
    for table in form.data_schema.tables:
        if not table.has_outputs or table.has_inputs:
            continue
        workbench: WorkbenchTable = by_name[table.name]
        part = None if document is None else document.get(table.name)
        records = part if isinstance(part, list) else ([part] if isinstance(part, dict) else [])
        written: Rows = []
        for place, record in enumerate(records, 1):
            row = {column.name: _finite(record.get(column.name)) for column in workbench.columns}
            # The quote's identity on every row, under the form's name for the reference,
            # whatever the pricing answered there.
            row[form.reference] = reference
            row[QUOTE_OPTION] = option
            index = table.index
            if index is not None and index.index == "numbered":
                # The Workbench Output numbered it so; the store keys the row by it.
                row[index.name] = numbered_value(index, place)
            written.append(row)
        rows[table.name] = written
    return rows


def with_outputs(
    form: FormSpec, rows: Mapping[str, Rows], document: Mapping[str, Any] | None
) -> dict[str, Rows]:
    """*rows*, each input table's rows of its inputs, given its outputs from the pricing's
    typed *document*: a one-row table's one row the document's row of it; a many-row
    table's each row those of the document's row holding its key value, matched as typed;
    every output null while the quote is unpriced (no *document*) or the document gives that
    row none; a value that is not finite null. A document row whose key no input row holds,
    or one key on two rows, is refused with nothing written: a pricing that passed
    ``output_misfit`` never gives one."""
    sides = {table.name: table for table in output_tables(form)}
    unread = _unread(rows)
    given: dict[str, Rows] = dict(rows)
    for table in form.data_schema.tables:
        if not (table.has_inputs and table.has_outputs):
            continue
        side = sides[table.name]
        # A response row's identity is the store's from the request, not the pricing's.
        aside = identity_names(form.reference)
        filled = [column.name for column in side.columns if column.name not in aside]
        filled = [name for name in filled if name != side.key]
        if table.name == TRANSACTION_NAME:
            filled = [name for name in filled if name not in unread]
        part = None if document is None else document.get(table.name)
        held = [dict(row) for row in given.get(table.name, [])]
        if side.key is None:
            answered = part if isinstance(part, Mapping) else {}
            for row in held:
                row.update({name: _finite(answered.get(name)) for name in filled})
            given[table.name] = held
            continue
        records = part if isinstance(part, list) else []
        by_key: dict[Any, Mapping[str, Any]] = {}
        typed = {row.get(side.key) for row in held}
        for record in records:
            value = record.get(side.key)
            if value in by_key or value not in typed:
                raise QuoteValuesError(
                    f"The pricing gives {table.name} a row of {side.key} {value!r}, which is "
                    "on no row of the quote or on two, so the quote was not saved.",
                    cells=[],
                )
            by_key[value] = record
        for row in held:
            record = by_key.get(row.get(side.key), {})
            row.update({name: _finite(record.get(name)) for name in filled})
        given[table.name] = held
    return given


def _unread(rows: Mapping[str, Rows]) -> frozenset[str]:
    """The columns of ``transaction_details`` the pipeline fills on some entries and not on the
    one *rows* are (:func:`haute._workbench_transaction.unread_on`)."""
    transaction = next(iter(rows.get(TRANSACTION_NAME) or ()), {})
    return unread_on(entry_type(transaction.get(TRANSACTION_TYPE)) or "quote")


def with_charges(rows: Mapping[str, Rows], charges: Charges | None) -> dict[str, Rows]:
    """*rows*, the quote's, its ``transaction_details`` row given what Haute works out: the premium
    and the fee it charges and their total, each null where it cannot be, and all of them for a
    quote without *charges*, as one unpriced."""
    worked = {
        PREMIUM_CHARGED: None if charges is None else charges.premium.charged,
        FEE_CHARGED: None if charges is None else charges.fee.charged,
        TOTAL_CHARGED: None if charges is None else charges.total,
    }
    return {**rows, TRANSACTION_NAME: [{**row, **worked} for row in rows[TRANSACTION_NAME]]}


def rendered_outputs(form: FormSpec, rows: Mapping[str, Rows]) -> PricedTables:
    """The outputs held in *rows* (by table name) rendered as the pricing rendered them:
    each output table's rows by name, pruned and JSON-safe. An input table gives its output
    side's columns of each stored row holding an output value, a one-row table its one
    row's; a table of outputs alone its rows, the index among them. An
    amount typed on the entry, where the pipeline fills it on others, is no output of it."""
    sides = {table.name: table for table in output_tables(form)}
    unread = _unread(rows)
    document: dict[str, Any] = {}
    for table in form.data_schema.tables:
        if not table.has_outputs:
            continue
        held = rows.get(table.name, [])
        if table.has_inputs:
            side = sides[table.name]
            names = [column.name for column in side.columns]
            if table.name == TRANSACTION_NAME:
                names = [name for name in names if name not in unread]
            outputs = [column.name for column in table.own_outputs]
            if table.rows == "many":
                held = [row for row in held if any(holds_output(row.get(n)) for n in outputs)]
            records = [{name: row.get(name) for name in names} for row in held]
        else:
            records = [dict(row) for row in held]
        if table.rows == "many":
            document[table.name] = records
        elif records:
            document[table.name] = records[0]
    return priced_tables(prune_document(document))


def version_inputs(form: FormSpec, rows: Mapping[str, Rows]) -> dict[str, Any]:
    """The inputs of the version of a policy *rows* hold, by table name, as a request holds the
    version a change is made from (``PREVIOUS_KEY``): each table's, of the columns a request gives
    it but what is typed of a charge, so none of the quote's identity and none the app changes
    over an entry's life. Every row is there as it was stored, one the form no longer allows
    among them, with no default filled in and nothing hidden left out; a date is its ISO text and
    a whole number itself, however large. But a numbered table's are under their numbers on the
    sheet (:func:`sheet_numbered`), as the change's own are: under the key one was stored by before
    its index was numbered, the pipeline would price the policy as another than the change of it."""
    rows = sheet_numbered(form, rows)
    inputs: dict[str, Any] = {}
    for table in pipeline_tables(form):
        names = [column.name for column in request_columns(table)]
        held = [{name: _sent(row.get(name)) for name in names} for row in rows.get(table.name, [])]
        inputs[table.name] = (held[0] if held else {}) if table.one_row else held
    return inputs


def stored_inputs(form: FormSpec, rows: Mapping[str, Rows]) -> dict[str, Any]:
    """All that a quote whose rows are *rows*, by table name, holds in its tables' inputs, typed as
    a request holds a quote, whatever its sheets show: the details the store keeps alone and what
    it charges among them. A numbered table's rows
    are those holding anything of the form's (:func:`_of_the_form`). An Export of the quote writes
    it, and no pricing reads it."""
    inputs: dict[str, Any] = {}
    for table in form.data_schema.tables:
        if not table.has_inputs:
            continue
        names = [column.name for column in table.own_inputs]
        stored, index = rows.get(table.name, []), table.index
        if index is not None and index.index == "numbered":
            stored = [row for row in stored if _of_the_form(table, row)]
        held = [{name: _sent(row.get(name)) for name in names} for row in stored]
        inputs[table.name] = (held[0] if held else {}) if index is None else held
    return inputs


def _of_the_form(table: SchemaTable, row: Mapping[str, Any]) -> bool:
    """Whether a numbered *table*'s stored *row* holds anything in the form's columns but its
    number, typed or priced: one priced is charged for though a release since took what was typed
    on it off the form, while one that never was can hold values in the store's other columns
    alone."""
    typed = [column.name for column in table.own_inputs if column.index is None]
    priced = [column.name for column in table.own_outputs]
    return any(cell_said(row.get(name)) for name in typed) or any(
        holds_output(row.get(name)) for name in priced
    )


def _sent(value: Any) -> Any:
    """A stored *value* of an input as a request's JSON holds it: null for text that says nothing
    (:func:`haute._workbench_tables.cell_said`), as the sheets send it."""
    if not cell_said(value):
        return None
    return value.isoformat() if isinstance(value, date) else value


def _row_cells(
    table: SchemaTable,
    row: Mapping[str, Any],
    kept: Sequence[tuple[str, str]] = (),
    *,
    whole: bool = False,
) -> dict[str, Cell]:
    """*row*'s cells, its *kept* values in its kept field; with *whole*, as a change's say, an
    unticked box is a cell of its own, told from one holding nothing. An amount the
    pipeline filled is no cell, though an input holds it: it is read among its outputs."""
    details = table.name == QUOTE_DETAILS_NAME
    # The identity a table of the form's leads with is no cell of its sheet.
    identity = {column.name for column in table.inputs[: len(table.inputs) - len(table.own_inputs)]}
    kind = entry_type(row.get(TRANSACTION_TYPE)) or "quote"
    priced = {column.name for column in table.priced_inputs(kind)}
    cells: dict[str, Cell] = {}
    for column in table.inputs:
        if column.index == "numbered" or (not details and column.name in identity):
            continue
        if column.name in priced:
            continue
        value = row.get(column.name)
        cell = sheet_cell(column, value, whole=whole)
        if cell is not None:
            cells[column.name] = cell
    carried = _kept_json(row, kept)
    if carried is not None:
        cells[KEPT_KEY] = carried
    return cells


def cells(
    form: FormSpec,
    rows: Mapping[str, Rows],
    kept: KeptColumns | None = None,
    *,
    whole: bool = False,
    keyed: bool = False,
) -> tuple[Values, list[str]]:
    """The values *rows* (by table name) read back as on the sheets, a many-row table's in their
    places (:func:`sheet_rows`), and each row that no longer fits them, named as ``table row N
    (value)``. With *kept*, each row carries its values in the store's columns outside the form
    in its kept field (:data:`KEPT_KEY`), and with *keyed*, a many-row table's says which stored
    row it is (:data:`ROW_KEY`). A change's say which boxes are unticked, and with *whole* so do
    any other's, to make one of."""
    kept = kept or {}
    whole = whole or changes_policy(rows)
    values: Values = {}
    dropped: list[str] = []
    for table in form.data_schema.tables:
        if not table.has_inputs:
            continue
        held = rows.get(table.name, [])
        if table.rows == "one":
            row = _row_cells(table, held[0], kept.get(table.name, ()), whole=whole) if held else {}
            if row:
                values[table.name] = [row]
            continue
        placed, left = sheet_rows(table, held)
        dropped.extend(left)
        columns = kept.get(table.name, ())
        listed: list[dict[str, Cell]] = []
        for stored in placed:
            listed.append({})
            if stored is not None:
                listed[-1] = _row_cells(table, stored, columns, whole=whole)
                if keyed and table.index is not None:
                    listed[-1][ROW_KEY] = row_key(stored[table.index.name])
        if listed:
            values[table.name] = listed
    return values, dropped


def in_sheet_order(table: SchemaTable, held: Rows) -> Rows:
    """The rows a *table* of the store *held*, in the order of its index (:func:`index_order`),
    which is its sheet's: those whose value says nothing of it after the rest, by that value. In
    whatever order they are read it is one order, as each database sorts text by its own rules."""
    index = table.index
    if index is None:
        return held
    name = index.name

    def value(row: Mapping[str, Any]) -> tuple[bool, bool, Any]:
        key = row.get(name)
        return key is None, isinstance(key, str), 0 if key is None else key

    rows = sorted(held, key=value)
    return [rows[place] for place in index_order(index, [row.get(name) for row in rows])]


def sheet_rows(table: SchemaTable, held: Rows) -> tuple[list[dict[str, Any] | None], list[str]]:
    """The rows a many-row *table* of the store *held*, which are in the order of its sheet
    (:func:`in_sheet_order`), in their places on it, None for a gap, and each that has none, named:
    a numbered index's at their numbers (:func:`numbered_places`); and a row of an index of values
    whose value is no longer allowed left out."""
    index = table.index
    if index is None:
        raise ValueError(f"{table.name} has many rows and no index")
    keys = [row.get(index.name) for row in held]
    if index.index == "numbered":
        try:
            places = numbered_places(table, index, keys)
        except RowGapsError as exc:
            raise _too_sparse(exc) from None
        return [None if place is None else held[place] for place in places], []
    allowed = set(index_values(index)) if index.index == "values" else None
    listed: list[dict[str, Any] | None] = []
    dropped: list[str] = []
    for place, (row, value) in enumerate(zip(held, keys, strict=True), 1):
        if allowed is not None and value not in allowed:
            dropped.append(f"{table.name} row {place} ({value})")
        else:
            listed.append(row)
    return listed, dropped


def sheet_numbered(form: FormSpec, rows: Mapping[str, Rows]) -> dict[str, Rows]:
    """A quote's stored *rows*, by table name, with each of a numbered table under its number on the
    sheet (:func:`haute._workbench_tables.rows_numbered`): one saved before its index was numbered
    is stored under another key, which nothing on the sheets is known by."""
    numbered = dict(rows)
    for table in form.data_schema.tables:
        index = table.index
        if table.has_inputs and index is not None and index.index == "numbered":
            numbered[table.name] = rows_numbered(index, rows.get(table.name, []))
    return numbered


def with_hidden_defaults(form: FormSpec, values: Values, rows: Mapping[str, Rows]) -> Values:
    """*values*, which *rows* read back as (:func:`cells`), with each cell of a one-row input
    table that the quote leaves out for them, and that the store holds null, holding the default a
    new quote starts its column with: the store keeps nothing of a cell left out, so a sheet
    hidden when the quote was saved shows its defaults once it shows. A box held unticked is
    false, not null, and stays unticked, and Haute's own columns are stored whole, their cells
    read as saved. A default can show what holds it, as a box ticked by default showing the sheet it
    is on, which would show and price what the quote was not saved with: the defaults are filled
    together when together they change nothing that shows, else one at a time in the schema's
    order, each that would change it left out."""
    shown = visibility(form, values)
    starts = [
        (table.name, column.name, start)
        for table in form.data_schema.tables
        for column in table.columns
        if not kept_whole(table.name, column.name)
        and (start := starting_value(table, column)) is not None
        and (table.name, column.name) in shown.left_out
        and _stored(rows, table.name, column.name) is None
    ]
    if not starts:
        return values
    every = _with_cells(values, starts)
    if visibility(form, every) == shown:
        return every
    filled = values
    for fill in starts:
        tried = _with_cells(filled, [fill])
        if visibility(form, tried) == shown:
            filled = tried
    return filled


def opened(
    form: FormSpec,
    rows: Mapping[str, Rows],
    kept: KeptColumns | None = None,
    *,
    keyed: bool = False,
) -> tuple[Values, list[str]]:
    """The values a quote of *rows*, by table name, opens with on the sheets, and each row that no
    longer fits them: what those read back as (:func:`cells`, of the *kept* columns and *keyed* as
    it says), with the defaults of what they hide (:func:`with_hidden_defaults`)."""
    values, dropped = cells(form, rows, kept, keyed=keyed)
    return with_hidden_defaults(form, values, rows), dropped


def unshown_rows(form: FormSpec, rows: Mapping[str, Rows], values: Values) -> list[str]:
    """Each of a quote's stored *rows* that the sheets show nothing of, *values* being what they
    open with: the row of a numbered table that is a blank line there, which a save leaves out. The
    store is given no blank line, so all that was typed in it was its index, before that was
    numbered, or in columns made outputs since. Named ``table row N``, with what it was known by
    where that is not its number."""
    unshown: list[str] = []
    for table in form.data_schema.tables:
        index, held = table.index, rows.get(table.name, [])
        if not table.has_inputs or index is None or index.index != "numbered":
            continue
        keys = [row.get(index.name) for row in held]
        for key, number in zip(keys, line_numbers(index, keys), strict=True):
            if not values[table.name][number - 1].keys() - {ROW_KEY}:
                known = "" if key == numbered_value(index, number) else f" ({key})"
                unshown.append(f"{table.name} row {number}{known}")
    return unshown


def _stored(rows: Mapping[str, Rows], table: str, column: str) -> Any:
    """What the store holds in a one-row *table*'s *column*: None while it holds no row."""
    held = rows.get(table, [])
    return held[0].get(column) if held else None


def _with_cells(values: Values, fills: Sequence[tuple[str, str, Cell]]) -> Values:
    """*values* with each of *fills*, a one-row table's column and its value, set; *values*
    left as they are."""
    filled = dict(values)
    for table, column, value in fills:
        [row] = filled.get(table, [{}])
        filled[table] = [{**row, column: value}]
    return filled


def option_batches(options: Sequence[int]) -> Iterator[Sequence[int]]:
    """Bound both the SQL parameters and the number of schedules in memory at once."""
    size = 100
    for start in range(0, len(options), size):
        yield options[start : start + size]


def rows_by_option(
    connection: Connection,
    table: Table,
    identity: tuple[str, str],
    reference: str,
    options: Sequence[int],
) -> dict[int, Rows]:
    """Read one table for a batch, including options with no rows of this table."""
    ref, number = identity
    # Form rows feed pricing and exports, so read the stored number itself here.
    columns = [
        type_coerce(column, BigInteger).label(ref)
        if column.name == ref and isinstance(column.type, IntegerReference)
        else column
        for column in table.c
    ]
    query = select(*columns).where(table.c[ref] == reference, table.c[number].in_(options))
    parts: dict[int, Rows] = {option: [] for option in options}
    for record in connection.execute(query).mappings():
        parts[record[number]].append(dict(record))
    return parts


def read_options(
    connection: Connection, schema: StoreSchema, reference: str, options: Sequence[int]
) -> Iterator[tuple[int, dict[str, Rows]]]:
    """Read each form table once per bounded group, preserving sheet and option order.

    Limit both the IN parameters and the number of schedules held for validation at once.
    The caller checks the schema and the enclosing read's versions.
    """
    for group in option_batches(options):
        collected: dict[int, dict[str, Rows]] = {option: {} for option in group}
        for stored in schema.tables:
            parts = rows_by_option(connection, stored.table, schema.identity, reference, group)
            for option, rows in parts.items():
                collected[option][stored.form.name] = in_sheet_order(stored.form, rows)
        yield from collected.items()
