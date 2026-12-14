"""The single-pass v2 shred walk: table specs, per-record row emission,
root-conservation accounting, and parallel chunk execution primitives."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple, NoReturn, cast

import msgspec
import polars as pl

from haute._api_input_schema import (
    _RESERVED_LEAF as _SCALAR_VALUE_LEAF,
)
from haute._api_input_schema import (
    ApiInputSchemaError,
    ColumnType,
    PathSeg,
    array_depth,
    make_table_path,
    parse_column_path_full,
    parse_table_path,
    validate_v2_schema,
)
from haute._json_shred._records import (
    ShredSkipStats,
    _iter_records,
    _ShredExecutionProgress,
    record_format,
)
from haute._logging import get_logger

logger = get_logger(component="json_shred")


# A JSON *scalar* array (e.g. ``coverages: ["TPFT", "comprehensive"]``)
# becomes its own child table with a single ``value`` column — exactly how
# an array of objects becomes a child table. The column's ``path`` carries a
# reserved ``$value`` leaf meaning "the element itself".
#
# A literal JSON key *can* be spelled ``$value`` (JSON keys are arbitrary
# strings), and such a key WOULD collide with this sentinel: the shred would
# read ``$value`` as "the element itself" instead of that field, silently
# dropping the real value. The collision is made impossible to express
# silently by failing LOUD at inference time — :func:`infer_v2_schema_from_data`
# rejects a source key equal to ``$value`` (and, for the same reason, any key
# containing ``.``, which the path grammar reserves as the object-nesting
# separator). A hand-edited config that mixes a ``$value`` leaf with real-key
# columns on one table is likewise rejected at shred time
# (:func:`shred_to_buffers`). The sentinel string is single-sourced in
# ``_api_input_schema`` (imported above as ``_SCALAR_VALUE_LEAF``) because the
# INPUT path parser must know to accept this one non-identifier leaf; this is
# the downstream consumer.
_SCALAR_VALUE_COLUMN = "value"


def _scalar_to_str(value: Any) -> str:
    """Render a JSON scalar as a string (JSON-style booleans)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _coerce_scalar(value: Any, type_token: str) -> Any:
    """Coerce a genuine JSON scalar to its inferred column type.

    Inference can widen mixed scalar observations (for example ``int`` +
    ``str`` → ``str`` or ``int`` + ``float`` → ``float``). Emission applies
    that same rule to object-table columns and scalar-array ``$value`` columns
    so a schema accepted by inference builds consistently. Shape values
    (dicts/lists) are not converted here; their callers reject or skip them
    under the table-shape contract.
    """
    if value is None:
        return None
    if type_token == "str":
        return value if isinstance(value, str) else _scalar_to_str(value)
    if type_token == "float":
        if isinstance(value, bool):
            # Leave bools alone; `_rows_to_frame` rejects a bool in a numeric
            # column rather than letting Polars silently coerce it to 0.0/1.0.
            return value
        if isinstance(value, int):
            try:
                return float(value)
            except OverflowError:
                # Past a float's range: the strict frame build refuses it in the
                # column's words.
                return value
    return value


def table_is_emitting(table: Any) -> bool:
    """THE single definition of "this table contributes a data frame".

    ``emitting = emit AND at least one selected column``. Table identities,
    builds and loads all route through this predicate, so they can never
    disagree about which tables exist.

    Tolerates non-dict tables/columns (returns ``False``) because it runs
    against arbitrary on-disk configs.
    """
    if not isinstance(table, dict):
        return False
    if not table.get("emit"):
        return False
    columns = table.get("columns") or []
    if not isinstance(columns, list):
        return False
    return any(isinstance(col, dict) and col.get("selected") for col in columns)


# ---------------------------------------------------------------------------
# Shred core
# ---------------------------------------------------------------------------


_LeafSpec = tuple[str, str, str]  # (column_name, leaf_path_dotted, type_token)


# As _LeafSpec, plus the array-iteration depth at which the column's value
# lives (W1): equal to the table's depth for a normal column, shallower for
# an ancestor column whose value distributes over descendant rows.
_WalkSpec = tuple[str, str, str, int]


# One emitted row: the table's column values in declared column order.
_Row = tuple[Any, ...]

# Reads one table row from the element at the table's position and the
# enclosing ancestor elements (see :func:`_compile_row_reader`).
_RowReader = Callable[[Any, tuple[Any, ...]], _Row]


@dataclass(frozen=True)  # pragma: no mutate - declaration metadata, not runtime logic
class _EmittingTableSpec:
    """One validated emitting table, parsed once for every shred consumer.

    ``columns`` carries the full walk-time form (including source array depth)
    needed for ancestor broadcasts. Cache writes and in-memory runtime loads
    derive their leaf-only frame schema from the same objects, so the two paths
    cannot disagree about selected columns, names, types, or paths.
    """

    label: str
    segments: tuple[PathSeg, ...]
    columns: tuple[_WalkSpec, ...]
    #: ``(column name, strftime pattern)`` for each date column that sets a format.
    date_formats: tuple[tuple[str, str], ...] = ()

    @property
    def leaf_specs(self) -> list[_LeafSpec]:
        return [(name, leaf, type_token) for name, leaf, type_token, _depth in self.columns]


def _leaf_parts(leaf: str) -> tuple[str, ...]:
    """Split a dotted leaf into its hops once, for reuse across every row.

    The leaf path is a constant of the column spec, but the shred resolves it
    per row per column (millions of calls on a large file). Splitting there
    re-derived the same tuple every time; callers on the hot path precompute
    it with this and hand it to :func:`_resolve_leaf`.
    """
    return tuple(leaf.split("."))


def _resolve_leaf(
    value: Any,
    leaf: str,
    parts: tuple[str, ...] | None = None,  # pragma: no mutate - type declaration
) -> Any:
    """Resolve a dotted leaf path within a single dict.

    *parts* is ``leaf`` pre-split by :func:`_leaf_parts`. It is purely a hot-path
    optimisation — omitted, the split happens here and behaviour is identical.

    For ``leaf = "policy_id"`` returns ``value["policy_id"]`` (or None).
    For ``leaf = "profile.age"`` walks one level deeper.

    A dotted leaf addresses 1-1 OBJECT nesting only (that is the only shape
    inference ever produces a dotted leaf for — an array becomes a child
    table, never a dotted hop). A NON-EMPTY list encountered mid-walk does
    not match that shape: collapsing it to one element would violate
    conservation, so the array field must be modelled as its own child table.

    An EMPTY list mid-walk discards nothing — there is no element to drop —
    so it is not a conservation violation. It resolves to None (the value is
    simply absent at this key), so data that legitimately mixes an object
    with an occasional empty-array/missing value at that key does not
    hard-fail the whole build.

    The reserved ``$value`` leaf means "the scalar element itself" (scalar
    array child tables): ``value`` is then the element, returned as-is. A
    dict/list under that leaf is a shape mismatch and resolves to None — the
    caller guards against emitting those rows.
    """
    if leaf == _SCALAR_VALUE_LEAF:
        return value if not isinstance(value, (dict, list)) else None
    if not isinstance(value, dict):
        return None
    if parts is None:
        parts = _leaf_parts(leaf)
    if len(parts) == 1:
        return value.get(parts[0])
    cur: Any = value
    for part in parts:
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list):
            if not cur:
                # An empty list discards nothing — not a conservation
                # violation. Resolve to None (value absent at this key)
                # rather than hard-failing the build (W1).
                return None
            raise ApiInputSchemaError(
                f"dotted column leaf {leaf!r} crosses an array at segment "
                f"{part!r}, but a dotted leaf addresses 1-1 object nesting only "
                "(silently taking the first element would drop the rest); model "
                "this array as its own child table instead",
                column=leaf,
            )
        else:
            return None
    return cur


class _LeafCrossesArrayError(Exception):
    """A row reader met a non-empty list partway along a dotted leaf."""


@dataclass  # pragma: no mutate - declaration metadata, not runtime logic
class _PrefixNode:
    """The columns found under one object key of a row reader's source."""

    leaf_columns: list[int] = field(default_factory=list)
    children: dict[str, _PrefixNode] = field(default_factory=dict)


def _object_reader(node: _PrefixNode) -> Callable[[dict[str, Any], list[Any]], None]:
    """Read every column below *node* from one dict into its row slot.

    Each key is fetched once however many columns share it. A value that is
    not a dict leaves the columns below it ``None``, as does an empty list; a
    non-empty list raises :class:`_LeafCrossesArrayError` for the caller to report.
    """
    leaves = tuple(
        (key, column) for key, child in node.children.items() for column in child.leaf_columns
    )
    nested = tuple(
        (key, _object_reader(child)) for key, child in node.children.items() if child.children
    )

    def read(obj: dict[str, Any], row: list[Any]) -> None:
        get = obj.get
        for key, column in leaves:
            row[column] = get(key)
        for key, read_child in nested:
            value = get(key)
            if isinstance(value, dict):
                read_child(value, row)
            elif isinstance(value, list) and value:
                raise _LeafCrossesArrayError

    return read


def _compile_row_reader(columns: Sequence[_WalkSpec], own_depth: int) -> _RowReader:
    """Build the function that reads one row of a table with *columns*.

    Resolving each column with :func:`_resolve_leaf` repeats the same dict
    lookups for every column under a shared object, and a large build spends
    most of its time there. The reader groups the columns by source (the
    element at *own_depth*, or an ancestor element) and by shared object
    prefix, so every object on the columns' paths is fetched once per row.
    Its values, and the string and ``$value`` coercions applied to them, are
    exactly per-column resolution's. A non-empty list crossed by a dotted
    leaf resolves the row again column by column, so the error names the
    first such column in declared order.
    """
    width = len(columns)
    sources: list[tuple[bool, int, tuple[int, ...], Callable[..., None] | None]] = []
    for depth in dict.fromkeys(source_depth for *_spec, source_depth in columns):
        root = _PrefixNode()
        scalar_columns: list[int] = []
        for column, (_name, leaf, _type, source_depth) in enumerate(columns):
            if source_depth != depth:
                continue
            if leaf == _SCALAR_VALUE_LEAF:
                scalar_columns.append(column)
                continue
            node = root
            for part in _leaf_parts(leaf):
                node = node.children.setdefault(part, _PrefixNode())
            node.leaf_columns.append(column)
        sources.append(
            (
                depth == own_depth,
                depth,
                tuple(scalar_columns),
                _object_reader(root) if root.children else None,
            )
        )
    string_columns = tuple(
        column
        for column, (_name, leaf, type_token, _depth) in enumerate(columns)
        if type_token == "str" and leaf != _SCALAR_VALUE_LEAF
    )
    scalar_coercions = tuple(
        (column, type_token)
        for column, (_name, leaf, type_token, _depth) in enumerate(columns)
        if leaf == _SCALAR_VALUE_LEAF
    )
    per_column = tuple((leaf, _leaf_parts(leaf), depth) for _name, leaf, _type, depth in columns)

    def raise_first_crossing(value: Any, ancestors: tuple[Any, ...]) -> NoReturn:
        for leaf, parts, depth in per_column:
            _resolve_leaf(value if depth == own_depth else ancestors[depth], leaf, parts)
        raise RuntimeError(
            "json shred row reader met an array that per-column resolution does not cross"
        )

    def read_row(value: Any, ancestors: tuple[Any, ...]) -> _Row:
        row: list[Any] = [None] * width
        try:
            for is_own, depth, scalar_columns, read_object in sources:
                source = value if is_own else ancestors[depth]
                for column in scalar_columns:
                    row[column] = None if isinstance(source, (dict, list)) else source
                if read_object is not None and isinstance(source, dict):
                    read_object(source, row)
        except _LeafCrossesArrayError:
            raise_first_crossing(value, ancestors)
        for column in string_columns:
            cell = row[column]
            # Exact ``str`` first: it is by far the most common declared-string value.
            if (
                cell is not None
                and cell.__class__ is not str
                and not isinstance(cell, (str, dict, list))
            ):
                row[column] = _scalar_to_str(cell)
        for column, type_token in scalar_coercions:
            row[column] = _coerce_scalar(row[column], type_token)
        return tuple(row)

    return read_row


def _reject_reserved_leaf_collision(label: str, own_depth: int, col_specs: list[_WalkSpec]) -> None:
    """Fail loud if a table mixes the reserved ``$value`` leaf with a real sibling.

    The ``$value`` sentinel means "the scalar element itself"; a scalar-array
    child table carries it as the ONE column sourced at the table's own array
    depth (``own_depth``). It MAY additionally carry ancestor columns sourced at
    a SHALLOWER depth — those distribute a parent value over the scalar rows (a
    legitimate W1 pattern), so they don't collide.

    What IS malformed is a ``$value`` leaf coexisting with ANOTHER own-depth
    column — a real sibling field on what is actually an object table. The whole
    table is then treated as scalar (``is_scalar_table`` keys off the presence
    of any ``$value`` leaf), so every object row is silently dropped as a shape
    mismatch and the sibling fields never read. Inference can no longer produce
    this shape (it rejects a literal ``$value`` source key), but a hand-edited
    config could; reject it at shred time rather than emit a table whose rows all
    vanish.
    """
    own_depth_cols = [(n, leaf) for n, leaf, _t, d in col_specs if d == own_depth]
    if any(leaf == _SCALAR_VALUE_LEAF for _n, leaf in own_depth_cols) and len(own_depth_cols) > 1:
        names = [n for n, _leaf in own_depth_cols]
        raise ApiInputSchemaError(
            f"table {label!r} mixes the reserved '{_SCALAR_VALUE_LEAF}' "
            "scalar-array leaf with a real sibling column at the same depth; a "
            f"'$value' column must be the table's only own-depth column "
            f"(own-depth columns: {names})",
            table=label,
        )


def _emitting_table_specs(v2_config: dict[str, Any]) -> tuple[_EmittingTableSpec, ...]:
    """Validate *v2_config* and parse every emitting table exactly one way."""
    validate_v2_schema(v2_config)

    table_specs: list[_EmittingTableSpec] = []
    for table in v2_config["tables"]:
        if not table_is_emitting(table):
            continue
        segments = parse_table_path(table["path"])
        columns: list[_WalkSpec] = []
        date_formats: list[tuple[str, str]] = []
        for col in table.get("columns", []) or []:
            if not col.get("selected"):
                continue
            locating, leaf = parse_column_path_full(col["path"])
            columns.append(
                (
                    col["name"],
                    leaf,
                    col["type"],
                    array_depth(locating),
                ),
            )
            if "format" in col:
                date_formats.append((col["name"], col["format"]))
        _reject_reserved_leaf_collision(table["label"], array_depth(segments), columns)
        table_specs.append(
            _EmittingTableSpec(
                label=table["label"],
                segments=segments,
                columns=tuple(columns),
                date_formats=tuple(date_formats),
            ),
        )
    return tuple(table_specs)


def _holds_nothing(value: Any) -> bool:
    """Whether *value* is absent where an object or an array is expected.

    A null holds nothing, and so does an empty string, which is what XML makes of
    an empty element (``<drivers/>``): neither is a value a table can lose.
    """
    return value is None or (isinstance(value, str) and not value)


class _RowSkip(NamedTuple):
    """One row a table lost: the record it was in, the place, and what the table reads there."""

    label: str
    record: int
    path: str
    expected: str  # "an object", "a scalar" or "an array"


def shred_to_buffers(
    records: Iterable[dict[str, Any]],
    v2_config: dict[str, Any],
    *,  # pragma: no mutate
    stats: ShredSkipStats | None = None,  # pragma: no mutate
    _table_specs: tuple[_EmittingTableSpec, ...] | None = None,  # pragma: no mutate
    _row_sink: Callable[[str, _Row], None] | None = None,  # pragma: no mutate
    _emitted_counts: dict[str, int] | None = None,  # pragma: no mutate
    _on_row_skip: Callable[[_RowSkip], None] | None = None,  # pragma: no mutate
) -> dict[str, list[dict[str, Any]]]:
    """Shred *records* according to *v2_config*, returning per-frame row buffers.

    Output is a dict keyed by ``table.label`` (the frame name); each value
    is a list of rows. Each row is a dict mapping ``column.name`` to the
    extracted value (or ``None`` when the path doesn't resolve). A
    ``_row_sink`` instead receives every row as it is read, as a tuple of
    values in declared column order, and nothing is buffered.

    Validates the schema before walking, so a malformed config raises
    upfront rather than silently producing empty buffers.

    Only *emitting* tables (per :func:`table_is_emitting` — emit AND ≥1
    selected column) get a buffer, matching exactly the set of parquets
    the build writes and validity demands. *stats*, when provided, counts
    every array element dropped at an emitting table's depth because its
    shape mismatched that table (W2 item 2.7); cache builds and direct runtime
    materialisation both pass one through :func:`_shred_data_file`.

    A value that is not a list where the schema declares an array is counted
    against every table at or below that array, since all their rows from it are
    lost; a missing key, a null or an empty string is no array. Likewise an array
    element that is not an object, or a value that is not an object where the
    schema steps into one on the way to an array, holds none of the arrays below
    it, so it is counted against every table below — whether or not a table emits
    where it sits — unless it is a null or an empty string, which holds nothing
    (:func:`_holds_nothing`).
    *_on_row_skip* receives every counted row with its record and place; a strict
    caller raises from it. Records read from an XML file
    reach the walk through :func:`file_records`, which makes each single element
    at a declared array a one-element list first.
    """
    progress = _ShredExecutionProgress.current()
    progress.checkpoint("json_shred_before_rows")
    table_specs = _emitting_table_specs(v2_config) if _table_specs is None else _table_specs

    # Each table's POSITION is its full ``(key, is_array)`` segment tuple: the
    # array hops set its relational depth, the object hops only LOCATE it. A
    # column spec is (name, leaf, type_token, source_depth); source_depth is the
    # ARRAY depth at which the column's value lives — the table's own array
    # depth for a normal column, or a SHALLOWER array depth for an ancestor
    # column (W1), filled into every descendant row at emission (walk-time
    # distribution, never a post-shred join). validate_v2_schema (above) has
    # guaranteed source_depth is the table's depth or a proper-ancestor prefix.
    emit_tables = [(spec.label, spec.segments, list(spec.columns)) for spec in table_specs]

    # Group tables by their full-segment position — the place the walk emits.
    #
    # Everything constant for a (position, table) pair is derived ONCE here
    # rather than per emitted row: the table's row reader and whether it is a
    # scalar child table. On a large file the walk runs these millions of
    # times, and they depend only on the spec and the position's array depth
    # (fixed, since the position is the key) — never on the record being walked.
    tables_by_pos: dict[tuple[PathSeg, ...], list[tuple[str, bool, _RowReader]]] = {}
    for label, segments, col_specs in emit_tables:
        pos_depth = array_depth(segments)
        is_scalar_table = any(
            leaf == _SCALAR_VALUE_LEAF and source_depth == pos_depth
            for _name, leaf, _type, source_depth in col_specs
        )
        tables_by_pos.setdefault(segments, []).append(
            (label, is_scalar_table, _compile_row_reader(col_specs, pos_depth))
        )

    # Descents: at each position, the (object-prefix, array-key) hops to reach a
    # child array, with the resulting child position. Object hops between arrays
    # locate the array without advancing depth; the parent array element is the
    # ancestor for the child level. Intermediate non-table positions still get
    # their descents registered so a deeper table is reachable.
    _Descent = tuple[tuple[str, ...], str, tuple[PathSeg, ...]]  # noqa: N806 (a type alias, conventionally PascalCase)
    descents_by_pos: dict[tuple[PathSeg, ...], set[_Descent]] = {}
    for _label, segments, _cols in emit_tables:
        parent_pos: tuple[PathSeg, ...] = ()
        obj_prefix: list[str] = []
        for j, (key, is_array) in enumerate(segments):
            if is_array:
                child_pos = tuple(segments[: j + 1])
                descents_by_pos.setdefault(parent_pos, set()).add(
                    (tuple(obj_prefix), key, child_pos)
                )
                parent_pos = child_pos
                obj_prefix = []
            else:
                obj_prefix.append(key)

    # The emitting tables at or below each array position: a value that is not a
    # list there loses every row they would have taken from it.
    labels_at_or_below = {
        child_pos: tuple(
            label
            for label, segments, _cols in emit_tables
            if segments[: len(child_pos)] == child_pos
        )
        for descents in descents_by_pos.values()
        for _obj_prefix, _array_key, child_pos in descents
    }
    # The emitting tables strictly below each position an element sits at: an
    # element that is not an object holds none of the arrays they read.
    labels_below = {
        pos: tuple(
            label
            for label, segments, _cols in emit_tables
            if len(segments) > len(pos) and segments[: len(pos)] == pos
        )
        for pos in descents_by_pos
    }

    # The public path retains its historic per-table buffers.  Direct runtime
    # loading supplies a sink, so the walk instead hands each row to its bounded
    # spill bundle immediately and does not accumulate file-sized Python lists.
    buffers: dict[str, list[dict[str, Any]]] = {label: [] for label, _, _ in emit_tables}
    column_names = {label: [name for name, *_spec in cols] for label, _, cols in emit_tables}

    def _deliver_row(label: str, row: _Row) -> None:
        if _emitted_counts is not None:
            _emitted_counts[label] = _emitted_counts.get(label, 0) + 1
        if _row_sink is None:
            buffers[label].append(dict(zip(column_names[label], row, strict=True)))
        else:
            _row_sink(label, row)
        progress.advance("json_shred_rows")

    record_index = 0

    def _count_row_skip(label: str, place: Sequence[PathSeg], expected: str) -> None:
        if stats is not None:
            stats.count_row_skip(label)
        if _on_row_skip is not None:
            _on_row_skip(_RowSkip(label, record_index, make_table_path(place), expected))

    def _count_skips_below(pos: tuple[PathSeg, ...]) -> None:
        for label in labels_below.get(pos, ()):
            _count_row_skip(label, pos, "an object")

    def _emit_at(pos: tuple[PathSeg, ...], record: Any, ancestors: tuple[Any, ...]) -> None:
        # Process one element located at ``pos`` (a root or array element):
        # emit rows for the tables at ``pos`` and descend into child arrays.
        # ``ancestors[d]`` is the array element at array-depth ``d`` enclosing
        # this one, so ``len(ancestors) == array_depth(pos)``; a row reader
        # pulls an ancestor (W1) column's value from the right enclosing element.
        is_dict = isinstance(record, dict)
        is_scalar = not isinstance(record, (dict, list))

        # A scalar child table (single ``$value`` column) takes only scalar
        # elements; an object table takes only dict records. Skip the mismatched
        # shape — but COUNT it (W2 item 2.7): a mixed array loses that element's
        # row for this table, and the loss must be surfaced, never silent.
        for label, is_scalar_table, read_row in tables_by_pos.get(pos, []):
            shape_matches = is_scalar if is_scalar_table else is_dict
            if not shape_matches:
                _count_row_skip(label, pos, "a scalar" if is_scalar_table else "an object")
                continue
            _deliver_row(label, read_row(record, ancestors))

        if not is_dict:
            _count_skips_below(pos)
            return

        # Descend to each child array, navigating any 1-1 object hops that
        # locate it. The object hops don't advance depth; this dict is the
        # ancestor element for the child array's level. A missing, null or empty
        # hop holds no array; any other value that is not an object loses the
        # rows of every table at or below that array.
        child_ancestors = ancestors + (record,)
        for obj_prefix, array_key, child_pos in descents_by_pos.get(pos, ()):
            container: Any = record
            for hops, okey in enumerate(obj_prefix, start=1):
                container = container.get(okey)
                if not isinstance(container, dict):
                    break
            else:
                _walk_array(container.get(array_key), child_pos, child_ancestors)
                continue
            if not _holds_nothing(container):
                place = (*pos, *((key, False) for key in obj_prefix[:hops]))
                for label in labels_at_or_below[child_pos]:
                    _count_row_skip(label, place, "an object")

    def _walk_array(arr: Any, pos: tuple[PathSeg, ...], ancestors: tuple[Any, ...]) -> None:
        # Iterate the array at ``pos``, emitting a row per element. A missing
        # key, a null or an empty string yields nothing; any other value that is
        # not a list is a counted shape mismatch.
        if not isinstance(arr, list):
            if not _holds_nothing(arr):
                for label in labels_at_or_below[pos]:
                    _count_row_skip(label, pos, "an array")
            return
        for item in arr:
            if _holds_nothing(item):
                # A null or empty *element* is a real value for a scalar child
                # table (its $value resolves to it; ancestor columns still
                # distribute), and nothing for an object table or the tables below.
                for label, is_scalar_table, read_row in tables_by_pos.get(pos, []):
                    if is_scalar_table:
                        _deliver_row(label, read_row(item, ancestors))
                continue
            _emit_at(pos, item, ancestors)

    for record in records:
        _emit_at((), record, ())
        record_index += 1
        progress.advance("json_shred_rows")

    progress.checkpoint("json_shred_after_rows")
    return buffers


def single_element_lists(v2_config: dict[str, Any]) -> Callable[[Any], Any]:
    """A function making each single element at one of *v2_config*'s arrays a list.

    XML has no array syntax: it repeats an element to make a list, so a record read
    from XML holds one object or scalar where its schema declares an array and the
    element occurs once. The function changes a record in place and returns it; a
    missing or null value is left alone, and so is everything off the emitting
    tables' array paths.
    """
    paths: dict[PathSeg, Any] = {}
    for spec in _emitting_table_specs(v2_config):
        node = paths
        for segment in spec.segments:
            node = node.setdefault(segment, {})

    def wrap(value: Any, node: dict[PathSeg, Any]) -> None:
        if not isinstance(value, dict):
            return
        for (key, is_array), child in node.items():
            held = value.get(key)
            if held is None:
                continue
            if not is_array:
                wrap(held, child)
                continue
            if not isinstance(held, list):
                held = value[key] = [held]
            for element in held:
                wrap(element, child)

    def single_elements_as_lists(record: Any) -> Any:
        wrap(record, paths)
        return record

    return single_elements_as_lists


def file_records(
    data_path: Path,
    v2_config: dict[str, Any],
    *,  # pragma: no mutate
    stats: ShredSkipStats | None = None,  # pragma: no mutate
) -> Iterator[dict[str, Any]]:
    """A structured file's records as the shred walks them.

    An XML file's single elements at the schema's arrays are one-element lists
    (:func:`single_element_lists`); a JSON or JSONL file says which values are lists.
    """
    records = _iter_records(data_path, stats=stats)
    if record_format(data_path) != "xml":
        return records
    as_lists = single_element_lists(v2_config)
    return (as_lists(record) for record in records)


def _assert_root_conservation(
    table_specs: tuple[_EmittingTableSpec, ...],
    buffers: Mapping[str, Sequence[object]],
    skip_stats: ShredSkipStats,
    record_count: int,
    *,  # pragma: no mutate
    location: str = "",
    emitted_counts: Mapping[str, int] | None = None,  # pragma: no mutate
) -> None:
    """Assert that every root input record was emitted or explicitly skipped."""
    for table_spec in table_specs:
        if table_spec.segments:
            continue
        emitted = (
            emitted_counts.get(table_spec.label, 0)
            if emitted_counts is not None
            else len(buffers.get(table_spec.label, ()))
        )
        skipped = skip_stats.skipped_rows_by_table.get(table_spec.label, 0)
        if emitted + skipped != record_count:
            raise RuntimeError(
                "json shred conservation violation for root table "
                f"{table_spec.label!r}{location}: {emitted} emitted + {skipped} skipped "
                f"!= {record_count} records read — a row was lost or "
                "duplicated without accounting",
            )


def shred_request(
    records: Sequence[Mapping[str, Any]], v2_config: dict[str, Any]
) -> dict[str, pl.DataFrame]:
    """A served request's quotes, shredded in memory into a frame per emitting table.

    The same walk and typed frames as a build, keyed by table label in schema order.
    Strict where a build counts a skip: a quote that is not an object, or a value whose
    shape does not fit the place a table reads (an array element, an array, or an
    object on the way to one, whether or not a table emits there), refuses the request
    naming the quote, the place and the table, since an answer must not silently lose
    a quote's rows (specs/deploy).
    """
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            raise ApiInputSchemaError(
                f"The request does not fit this Quote Input's tables: quote {index} is not "
                "an object.",
                quote=index,
            )
    table_specs = _emitting_table_specs(v2_config)
    rows: dict[str, list[_Row]] = {spec.label: [] for spec in table_specs}

    def refuse(skip: _RowSkip) -> NoReturn:
        raise ApiInputSchemaError(
            f"The request does not fit this Quote Input's tables: quote {skip.record} holds "
            f"a value that is not {skip.expected} at {skip.path}, where table {skip.label!r} "
            f"reads {skip.expected}.",
            quote=skip.record,
            path=skip.path,
            table=skip.label,
        )

    shred_to_buffers(
        (dict(record) for record in records),
        v2_config,
        _table_specs=table_specs,
        _row_sink=lambda label, row: rows[label].append(row),
        _on_row_skip=refuse,
    )
    return {
        spec.label: _rows_to_frame(rows[spec.label], spec.leaf_specs, dict(spec.date_formats))
        for spec in table_specs
    }


# Values are Polars DataType *classes*, not instances. Polars's Schema /
# DataFrame constructors accept either; we keep the classes here so the
# table is constant-folded and cheap to look up.
_POLARS_TYPE_MAP: dict[ColumnType, type[pl.DataType]] = {
    "int": pl.Int64,
    "float": pl.Float64,
    "str": pl.String,
    "bool": pl.Boolean,
    "date": pl.Date,
}
_ISO_DATE_FORMAT = "%Y-%m-%d"


def _declared_frame_schema(table_spec: _EmittingTableSpec) -> pl.Schema:
    """Return the exact selected-column schema a cache frame must expose."""
    return pl.Schema(
        {
            name: _POLARS_TYPE_MAP[cast(ColumnType, type_token)]
            for name, _leaf, type_token, _depth in table_spec.columns
        },
    )


def _dates(strings: pl.Series, date_format: str) -> pl.Series:
    """A declared date column's strings read in *date_format*, refusing any that is not."""
    written = (
        "an ISO-8601 date" if date_format == _ISO_DATE_FORMAT else f"a date written {date_format}"
    )
    # A pattern that reads no date leaves every value unparsed, refused below.
    dates = strings.str.to_date(date_format, strict=False)
    unparsed = strings.filter(dates.is_null() & strings.is_not_null())
    if unparsed.len():
        raise ApiInputSchemaError(
            f"column {strings.name!r} is declared 'date' but holds {unparsed[0]!r}, which is "
            f"not {written}; set the column's date format to the one the source uses (such "
            "as %d/%m/%Y) or change the column's type",
            column=strings.name,
            declared_type="date",
            format=date_format,
            value=unparsed[0],
        )
    return dates


def _rows_to_frame(
    rows: Sequence[_Row],
    col_specs: list[_LeafSpec],
    date_formats: Mapping[str, str] | None = None,  # pragma: no mutate
) -> pl.DataFrame:
    """Turn buffered rows into a typed Polars DataFrame.

    Each row holds its values in declared column order. Empty buffers produce
    an empty DataFrame with the right schema so downstream readers see a
    consistent shape. Missing column values are ``None``. A date column is read
    in its *date_formats* pattern, ISO ``%Y-%m-%d`` when it sets none.
    """
    # Build each column as a strictly-typed Series so a value that doesn't
    # match the declared type fails LOUD and SPECIFIC — naming the offending
    # column — rather than as an opaque 500. ``col_type`` is `str` at the
    # call site (from `_LeafSpec`); validate_v2_schema (B1) has already
    # guaranteed it's one of the five tokens, so the map lookup can't miss.
    progress = _ShredExecutionProgress.current()
    progress.checkpoint("json_shred_frame_before")
    # Transposed lazily: each column is gathered only when its turn comes, so the
    # work between two checkpoints stays one column of the buffer.
    columns = zip(*rows, strict=True) if rows else iter([() for _spec in col_specs])
    series_list: list[pl.Series] = []
    for (col_name, _leaf, col_type), values in zip(col_specs, columns, strict=True):
        dtype = _POLARS_TYPE_MAP[cast(ColumnType, col_type)]
        value_types = set(map(type, values))
        # Polars strict-builds a bool into an int/float column SILENTLY
        # (True → 1/1.0), which would hide a genuine type mismatch — reject it
        # loudly instead. (bool is a subclass of int, so the strict build won't
        # raise on its own here.)
        if col_type in ("int", "float") and bool in value_types:
            raise ApiInputSchemaError(
                f"column {col_name!r} is declared {col_type!r} but contains "
                "boolean values (Polars would silently coerce them to 0/1); "
                "change the column's type or fix the source data",
                column=col_name,
                declared_type=col_type,
            )
        # Same guard family for dates (W2 item 2.8): Polars strict-builds a
        # raw JSON int/bool into a Date column SILENTLY as a days-since-epoch
        # offset (2024 → 1975-07-18, True → 1970-01-02) — a garbage date from
        # a successful "strict" build. Reject loudly instead. ISO-8601 strings
        # parse correctly and floats already fail loud in the strict build.
        if col_type == "date" and any(issubclass(kind, int) for kind in value_types):
            raise ApiInputSchemaError(
                f"column {col_name!r} is declared 'date' but contains raw JSON "
                "numbers/booleans (Polars would silently reinterpret them as "
                "days since 1970-01-01, e.g. 2024 becomes 1975-07-18); use "
                'ISO-8601 date strings (e.g. "2024-01-15") or change the '
                "column's type",
                column=col_name,
                declared_type=col_type,
            )
        try:
            # A date column holds strings, built as such and parsed year first:
            # Polars' own Date build guesses the format, reading 01/02/2024 as
            # 1 February without a word.
            build_dtype = pl.String if col_type == "date" else dtype
            series = pl.Series(col_name, list(values), dtype=build_dtype, strict=True)
        except (pl.exceptions.PolarsError, TypeError, OverflowError, ValueError) as exc:
            raise ApiInputSchemaError(
                f"column {col_name!r} has values that don't match its declared "
                f"type {col_type!r}; re-infer the schema or change the column's "
                "type to match the data",
                column=col_name,
                declared_type=col_type,
            ) from exc
        if col_type == "date":
            series = _dates(series, (date_formats or {}).get(col_name, _ISO_DATE_FORMAT))
        series_list.append(series)
        progress.checkpoint("json_shred_frame_column")
    frame = pl.DataFrame(series_list)
    progress.checkpoint("json_shred_frame_after")
    return frame


def _per_frame_metadata(label: str, col_specs: list[_LeafSpec]) -> dict[bytes, bytes]:
    """Build the parquet-footer key-value metadata describing this frame.

    Each parquet carries its own schema (column name + JSON path + type)
    so the file is self-describing — DUAL_CACHE.md §3.
    """
    payload = {
        "port_label": label,
        "columns": [
            {"name": col_name, "leaf": leaf, "type": col_type}
            for col_name, leaf, col_type in col_specs
        ],
    }
    return {b"haute_per_frame_schema": msgspec.json.encode(payload)}
