"""V2 schema-mapping codec for API Input nodes.

The on-disk config under ``rating/config/<...>.json`` carries ``tables[]``;
nested-array data surfaces as child tables, not flat indexed columns.

This module is the on-the-wire contract:

- :func:`parse_table_path`, :func:`parse_column_path` — navigate the
  JSONPath conventions used in ``tables[].path`` and column ``path``.
- :func:`validate_v2_schema` — raise :class:`ApiInputSchemaError` on
  any invariant violation, including unknown column types and sanitised
  label collisions.

What lives in v2:

- ``tables[]`` — array of table specs. Each table has:
  - ``path``: JSONPath identifying the ARRAY iteration depth. Root is
    ``"$[:]"``; nested arrays follow ``"$[:].<key>[:]"``, and an array
    nested inside a 1-1 object reaches it through object hops:
    ``"$[:].proposer.claims[:]"``. ``[:]`` is the only accepted array
    selector. The relational depth is the
    number of ``[:]`` hops — 1-1 object nesting is transparent (see below).
  - ``label``: required, unique within the apiInput, defaults to ``path``
    on inference. Becomes the frame name when the table emits in a
    multi-frame apiInput. Sanitised to a filesystem-safe form to derive
    the per-table parquet filename — labels whose sanitised forms
    collide are rejected by B2.
  - ``emit``: bool. ``true`` means this table contributes a data-frame
    at runtime.
  - ``display_path``: optional UI alias; not load-bearing for the
    runtime.
  - ``row_id_column``: optional ``str | None`` — name of a column within
    this table to use as the row ID in the trace UI.
  - ``columns``: list of ``{name, path, type, status, selected, levels,
    origin, key}`` entries. ``name`` is the in-frame column name (rename target);
    ``path`` is the source JSONPath; ``type`` is one of
    ``int|float|str|bool|date`` (B1: unknown types are rejected at
    validate-time, not silently downgraded); ``status`` is
    ``"Confirmed"`` or ``"Inferred"``; ``selected`` is bool; ``levels``
    is an optional categorical-values list; a ``date`` column may set
    ``format``, the strftime pattern its source values are written in
    (ISO ``%Y-%m-%d`` when absent); ``origin`` (``inferred|inherited|manual``)
    and ``key`` (bool) are the editor's provenance, which the run never reads.

Object-nesting transparency (2026-06-17 ruling): relational depth is the
ARRAY (``[:]``) nesting depth ONLY. Nesting inside a 1-1 object does not
change the relational structure — ``$[:].a.b.c`` and ``$[:].p.q`` are
siblings (columns of the same array level), addressed via a dotted leaf;
only an array of objects descends a level. Inference therefore folds 1-1
object scalars into their enclosing array level instead of minting a table
per object.

What v2 deliberately doesn't have (per the plan):

- Cross-table column inheritance across ARRAY levels. A table's columns
  belong to its own array depth — the user explicitly adds a column to a
  child table to surface a parent value there. The §10 backlog item
  revisits this if the absence proves painful.
"""

from __future__ import annotations

import keyword
import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal, get_args

from pydantic import ConfigDict, with_config
from typing_extensions import TypedDict

from haute._graph_utils import _sanitize_identifier_characters, is_frame_label
from haute._jsonpath import (
    COLUMN_PATH,
    TABLE_PATH,
    PathNoun,
    _Seg,
    make_output_path,
    parse_data_path,
)
from haute.errors import HauteError, NodeConfigError

_V2_TABLES_KEY = "tables"

ColumnType = Literal["int", "float", "str", "bool", "date"]
ColumnStatus = Literal["Confirmed", "Inferred"]
ColumnOrigin = Literal["inferred", "inherited", "manual"]

_ALLOWED_COLUMN_TYPES: frozenset[str] = frozenset({"int", "float", "str", "bool", "date"})
_COLUMN_ORIGINS: frozenset[str] = frozenset(get_args(ColumnOrigin))

# Filesystem-safe label form, shared with the `_json_shred` package's
# `_sanitise_label` alias
# (which imports this regex). Lives here because v2-schema validation
# (B2: sanitised-label collision detection) is the structural use of it
# — the parquet-file-write site in `_json_shred` is the downstream
# consumer.
_FILESYSTEM_SAFE_RE = re.compile(r"[^a-zA-Z0-9_-]")


def sanitise_label_for_filesystem(label: str) -> str:
    """Map a v2 table label to a filesystem-safe parquet-filename stem.

    Replaces any non-(letter, digit, underscore, hyphen) with an
    underscore. Empty label falls back to ``"_unnamed"`` — though
    ``validate_v2_schema`` rejects empty labels earlier.

    Two labels with the same sanitised form would collide at the
    parquet-write step; B2 in :func:`validate_v2_schema` catches this
    pre-write so the second parquet doesn't silently clobber the first.
    """
    if not label:
        return "_unnamed"
    return _FILESYSTEM_SAFE_RE.sub("_", label)


def derive_identifier_label(raw: str) -> str:
    """Mint an ASCII Python identifier from an inferred source label.

    The character mapping is shared with ``_sanitize_func_name``. Inference
    uses frame-label repairs instead of function-name repairs: empty values
    become ``table``, digit-leading values receive a leading underscore, and
    hard keywords receive a trailing underscore. Soft keywords remain valid.
    """
    name = _sanitize_identifier_characters(raw)
    if not name:
        return "table"
    if name[0].isdigit():
        name = f"_{name}"
    if keyword.iskeyword(name):
        name = f"{name}_"
    return name


class ApiInputSchemaError(HauteError):
    """Raised when a v2 apiInput schema violates an invariant or guardrail.

    Replaces the previous bare ``ValueError`` raised by
    :func:`validate_v2_schema` / :func:`parse_table_path` /
    :func:`parse_column_path`. Catching this in the JSON cache route
    lets us distinguish v2-schema problems from arbitrary other
    failures and return an HTTP 422 with a structured error body
    (``{"detail": ..., "type": "ApiInputSchemaError"}``) — the frontend
    branches on the discriminator rather than string-matching the
    detail.
    """

    error_code = "api_input_schema_invalid"


@with_config(ConfigDict(extra="forbid", strict=True, use_attribute_docstrings=True))
class ColumnV2(TypedDict, total=False):
    """One column entry inside ``tables[].columns[]``."""

    name: str
    """The column's name in the table."""
    path: str
    """The JSONPath its values are read from, under the table's path."""
    type: ColumnType
    """The column's type: `int`, `float`, `str`, `bool` or `date`."""
    status: ColumnStatus
    """Whether the type was `Confirmed` by hand or `Inferred` from the sample."""
    selected: bool
    """Whether the column is part of the table the node reads."""
    levels: list[str | None] | None
    """The values a categorical column takes, or `null` when it has none listed."""
    format: str
    """A date column's strftime pattern for its source values; ISO `%Y-%m-%d` when absent."""
    origin: ColumnOrigin
    """Where the column came from: `inferred`, `inherited` from a parent table's key, or `manual`;
    the run never reads it."""
    key: bool
    """Whether the column serves as a key of its table; the run never reads it."""


@with_config(ConfigDict(extra="forbid", strict=True, use_attribute_docstrings=True))
class TableV2(TypedDict, total=False):
    """One table entry inside ``tables[]``."""

    path: str
    """The JSONPath of the table's rows in the request document, such as `$[:]`."""
    label: str
    """The table's name, which a connection's `source_port` names it by."""
    display_path: str | None
    """The path the editor shows for the table, or `null` to show `path`."""
    emit: bool
    """Whether the table is one of the node's outputs."""
    row_id_column: str | None
    """The column identifying each row, or `null` for none."""
    columns: list[ColumnV2]
    """The table's columns."""


#: A column's settings at the value inference gives them, which its sidecar leaves out
#: (READ-42). Loading the sidecar gives them back: the shred takes a column without
#: ``selected`` as not selected.
COLUMN_SIDECAR_DEFAULTS: Mapping[str, Any] = {
    "status": "Inferred",
    "selected": True,
    "levels": None,
    "origin": "inferred",
    "key": False,
}

#: A column's keys in the order its sidecar writes them; any other follows as given.
_COLUMN_KEYS = ("name", "path", "type", "status", "selected", "levels", "format", "origin", "key")


def _at_default(value: Any, default: Any) -> bool:
    """Whether *value* is *default* itself: ``0`` is not ``False``, nor ``1`` ``True``."""
    return type(value) is type(default) and value == default


def _column_for_sidecar(column: Any) -> Any:
    if not isinstance(column, dict):
        return column
    if "selected" not in column:
        # A config the shred reads takes a column without ``selected`` as not selected,
        # and a sidecar takes it as selected: written, it says what it meant.
        column = {**column, "selected": False}
    ordered = {key: column[key] for key in _COLUMN_KEYS if key in column}
    ordered.update((key, value) for key, value in column.items() if key not in ordered)
    return {
        key: value
        for key, value in ordered.items()
        if not (key in COLUMN_SIDECAR_DEFAULTS and _at_default(value, COLUMN_SIDECAR_DEFAULTS[key]))
    }


def _column_from_sidecar(column: Any) -> Any:
    if not isinstance(column, dict):
        return column
    return {**column, **{k: v for k, v in COLUMN_SIDECAR_DEFAULTS.items() if k not in column}}


def _with_columns(config: dict[str, Any], change: Any) -> dict[str, Any]:
    """*config* with *change* applied to each column of each table; anything else as given,
    for validation to refuse."""
    tables = config.get(_V2_TABLES_KEY)
    if not isinstance(tables, list):
        return config
    changed = [
        {**table, "columns": [change(column) for column in table["columns"]]}
        if isinstance(table, dict) and isinstance(table.get("columns"), list)
        else table
        for table in tables
    ]
    return {**config, _V2_TABLES_KEY: changed}


def columns_for_sidecar(config: dict[str, Any]) -> dict[str, Any]:
    """An API Input config as its sidecar writes it: each column's keys in order, a setting
    at the value inference gives it left out (READ-42)."""
    return _with_columns(config, _column_for_sidecar)


def columns_from_sidecar(config: dict[str, Any]) -> dict[str, Any]:
    """An API Input sidecar's config with each column's left-out settings given back."""
    return _with_columns(config, _column_from_sidecar)


_STRUCTURED_API_INPUT_SUFFIXES = (".json", ".jsonl", ".ndjson", ".xml")


def is_json_api_input_path(path: str) -> bool:
    """Return whether *path* is a file a Quote Input reads: JSON or XML.

    The one definition of a Quote Input's file: JSON, newline-delimited JSON
    (``.jsonl``/``.ndjson``) and XML, which the structured codec shreds through the
    node's tables (a valid per-port parquet cache when available, the source directly
    otherwise). A Quote Input reads no other file: :func:`check_quote_input_path`
    refuses any other path where its settings are validated.
    """
    return path.lower().endswith(_STRUCTURED_API_INPUT_SUFFIXES)


def quote_input_reads_tables(config: Mapping[str, Any]) -> bool:
    """Whether a Quote Input has its file chosen, and so reads its quotes into tables."""
    return is_json_api_input_path(str(config.get("path") or ""))


def check_quote_input_path(config: Mapping[str, Any]) -> None:
    """Refuse a Quote Input whose ``path`` is not a JSON or XML file.

    A request is JSON or XML, so the sample a Quote Input is built on is too. An empty
    path is none chosen yet and is left for completeness; a path that is not text is the
    shape's to refuse.

    Raises:
        NodeConfigError: naming the path, at the setting ``path``.
    """
    path = config.get("path")
    if not isinstance(path, str) or not path.strip() or is_json_api_input_path(path):
        return
    raise NodeConfigError(
        "A Quote Input reads a JSON or XML file (.json, .jsonl, .ndjson or .xml), and "
        f"{path!r} is not one. Choose a JSON or XML file in the node's PREVIEW DATA.",
        setting="path",
    )


# ---------------------------------------------------------------------------
# Path parsing
# ---------------------------------------------------------------------------


# A parsed path segment: the bare key plus whether it is an array iterator.
# Object (1-1) hops carry ``is_array=False`` and do NOT advance the relational
# depth; only array-of-objects hops (``is_array=True``) descend a level. This is
# the schema-inference ruling (2026-06-17): nesting inside 1-1 objects is
# relationally transparent — addressing within different objects doesn't change
# the relational structure — so ``$[:].a.b.c`` and ``$[:].p.q`` are siblings;
# only a ``[:]`` array of objects ends strictly lower.
PathSeg = tuple[str, bool]

# ``[:]`` is the canonical — and ONLY — array selector (shared with the OUTPUT
# path grammar; STATE_OF_PLAY §2: "[:] over [*] because it is explicit array
# parsing"). One selector = one canonical form: equivalence and diffing are
# exact, and external tooling has a single shape to parse. There is NO ``[*]``
# alias — inference and the editor write ``[:]`` so paths have one spelling.
#
# The grammar ITSELF now lives in the shared lynchpin ``haute._jsonpath``
# (PATH_GRAMMAR.md) — INPUT routes through :func:`parse_data_path` so the
# acceptance surface (selectors accepted, §3 rejections, identifier charset,
# the canonical dotted-name selectors) is single-sourced and
# can no longer drift from OUTPUT. This module keeps only INPUT's *semantics*
# on top: the table-vs-column classification, relational depth, and the W1
# ancestor-prefix rule.
_ARRAY_SELECTOR = "[:]"

# INPUT-only reserved leaf — a JSON *scalar* array element addressed as itself.
# A scalar-array child table carries a single column whose path ends ``.$value``
# meaning "the element itself"; ``$value`` is deliberately NOT an identifier so
# no real JSON key can collide with it. The shared grammar is identifier-pure,
# so :func:`parse_data_path` is told about this one sentinel explicitly (it
# never reaches the OUTPUT mode). ``_json_shred`` imports this as the single
# source of truth.
_RESERVED_LEAF = "$value"


def _to_pathsegs(segments: tuple[_Seg, ...]) -> tuple[PathSeg, ...]:
    """Adapt the shared core's ``_Seg`` tuples to INPUT's ``(key, is_array)``."""
    return tuple((seg.name, seg.is_array) for seg in segments)


def _parse_dollar_path(path: str, *, noun: PathNoun, allow_root: bool = False) -> list[PathSeg]:
    """Parse a ``$``-rooted dotted path into ``(key, is_array)`` segments.

    Delegates the whole acceptance grammar to the shared lynchpin
    (:func:`haute._jsonpath.parse_data_path`, injecting
    :class:`ApiInputSchemaError`): the array-outer root ``$[:]``, ``.name``
    object hops, ``key[:]``
    array hops, the ``$value`` reserved leaf, and every §3 rejection (``[*]``,
    index/range/filter, ``..``, ``.:``, whitespace, non-identifier dot keys).
    With *allow_root* ``$[:]`` parses to ``[]`` (a table
    path's outermost level); without it a leaf is required (a column path).
    *noun* names the path in a rejection: a table path or a column path.
    """
    parsed = parse_data_path(
        path,
        ApiInputSchemaError,
        noun=noun,
        allow_root=allow_root,
        reserved_leaf=_RESERVED_LEAF,
    )
    return list(_to_pathsegs(parsed.segments))


def array_depth(segments: Sequence[PathSeg]) -> int:
    """Relational depth of a segment list — the number of array (``[:]``) hops."""
    return sum(1 for _key, is_array in segments if is_array)


def make_table_path(segments: Sequence[PathSeg]) -> str:
    """Render ``(key, is_array)`` segments back to a ``[:]``-canonical path string.

    The inverse of :func:`parse_table_path` / :func:`_parse_dollar_path`; emits
    ``[:]`` for array hops and bare keys for object hops. ``()`` -> ``"$[:]"``.

    A thin wrapper over the shared canonical writer
    (:func:`haute._jsonpath.make_output_path`) so the one canonical spelling is
    single-sourced; INPUT table paths and OUTPUT paths share it verbatim.
    """
    return make_output_path([_Seg(key, is_array) for key, is_array in segments])


def parse_table_path(path: str) -> tuple[PathSeg, ...]:
    """Parse a v2 table ``path`` into its ``(key, is_array)`` segments.

    A table sits at an ARRAY boundary: the root array (``"$[:]"`` -> ``()``) or
    a ``[:]`` array of objects, optionally reached through 1-1 object hops.

    - ``"$[:]"`` -> ``()`` (root array).
    - ``"$[:].drivers[:]"`` -> ``(("drivers", True),)``.
    - ``"$[:].proposer.claims[:]"`` ->
      ``(("proposer", False), ("claims", True))`` — an array of objects nested
      inside the 1-1 ``proposer`` object. Its relational depth is 1 (one
      ``[:]``); ``proposer`` only locates it.

    Raises :class:`ApiInputSchemaError` on a malformed path, or one that does
    not end at an array (a table must be an array boundary, never a bare object
    key — that key's leaves are columns of the enclosing array level).
    """
    # A table path may sit at the bare root array (``$[:]`` -> ``()``).
    segments = _parse_dollar_path(path, noun=TABLE_PATH, allow_root=True)
    if segments and not segments[-1][1]:
        raise ApiInputSchemaError(
            "v2 table path must end at an array '[:]' — a bare object key is not a "
            "table (its leaves are columns of the enclosing array level)",
            path=path,
        )
    return tuple(segments)


def parse_column_path_full(column_path: str) -> tuple[tuple[PathSeg, ...], str]:
    """Split a v2 column path into its (locating segments, dotted leaf).

    The locating segments run up to and including the column's deepest array
    (``[:]``) hop — its relational level, possibly reached through 1-1 object
    hops; the trailing object hops form the dotted leaf resolved *within the
    node at that level* (no array crossing). The array-count of the locating
    segments is the column's relational depth.

    - ``"$[:].quote_id"``                  -> ``((), "quote_id")``
    - ``"$[:].quote_metadata.quote_id"``   -> ``((), "quote_metadata.quote_id")``
    - ``"$[:].drivers[:].driver_id"``      -> ``((("drivers", True),), "driver_id")``
    - ``"$[:].drivers[:].profile.age"``    -> ``((("drivers", True),), "profile.age")``
    - ``"$[:].proposer.claims[:].amount"`` ->
      ``((("proposer", False), ("claims", True)), "amount")``

    Raises :class:`ApiInputSchemaError` on a malformed path or one that names
    no leaf (the bare root iterator, or a path ending at ``[:]``).
    """
    # A column path must name a leaf — the bare root iterator (``$`` / ``$[:]``)
    # is rejected by the shared parser (``allow_root`` left False).
    segments = _parse_dollar_path(column_path, noun=COLUMN_PATH)
    # The leaf is the maximal trailing run of object (non-array) hops; the
    # locating segments are everything up to and including the deepest array.
    last_array = -1
    for i, (_key, is_array) in enumerate(segments):
        if is_array:
            last_array = i
    locating = tuple(segments[: last_array + 1])
    leaf_segs = segments[last_array + 1 :]
    if not leaf_segs:
        raise ApiInputSchemaError(
            "v2 column path names no leaf field (it ends at an array iterator)",
            column_path=column_path,
        )
    leaf = ".".join(key for key, _is_array in leaf_segs)
    return locating, leaf


def parse_column_path(column_path: str, table_path: str) -> str:
    """Return the column's dotted leaf, after checking it sits under the table.

    A *normal* (descendant) column is sourced at its table's own array level —
    its locating segments equal the table's. An *ancestor column* (W1) is
    sourced at a proper-ancestor array level — its locating segments are a
    (segment-wise) prefix of the table's, and its leaf is distributed over the
    table's rows. Either way this returns the dotted leaf resolved within the
    source node.

    For a table at ``"$[:].drivers[:]"``: ``"$[:].drivers[:].driver_id"``
    returns ``"driver_id"``; the dotted descendant
    ``"$[:].drivers[:].profile.age"`` returns ``"profile.age"``; the ancestor
    column ``"$[:].policy_id"`` (sourced at root) returns ``"policy_id"``.

    Raises :class:`ApiInputSchemaError` unless the column's locating segments
    are a prefix of the table's. A column rooted deeper than the table, in a
    sibling branch, or reached through a different object chain is rejected.
    """
    locating, leaf = parse_column_path_full(column_path)
    table_segments = parse_table_path(table_path)
    if tuple(locating) != tuple(table_segments[: len(locating)]):
        raise ApiInputSchemaError(
            "v2 column path is neither under its table path nor under a proper ancestor of it",
            column_path=column_path,
            table_path=table_path,
        )
    return leaf


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate_v2_schema(config: dict[str, Any]) -> None:
    """Raise :class:`ApiInputSchemaError` if *config* violates v2 invariants.

    Invariants (§4d):
    - ``tables`` is a list of dicts.
    - Each table has a non-empty string ``label``; labels are unique
      WITHIN the ``tables`` list.
    - Each table has a parseable ``path`` (via :func:`parse_table_path`).
    - Each table's ``columns[].name`` values are unique within that
      table.
    - Each column's ``path`` parses cleanly via
      :func:`parse_column_path`.
    - When ``row_id_column`` is non-null on a table, it references a
      column ``name`` in the same table.
    - When ``levels`` is set on a column, it's a list (with at least one
      entry). Empty list is rejected — use ``null`` for "no domain".

    Additional invariants:
    - Each column's ``type`` value must be one of
      ``int|float|str|bool|date``. Today's silent downgrade to ``str``
      (in ``_json_shred/_shred.py``) loses information; loud-fail at validate
      time forces the user to correct typos before the cache build.
    - Two table labels whose filesystem-safe sanitisation
      produces the same parquet filename are rejected. Without this,
      ``build_per_port_cache`` silently overwrites: the second parquet
      clobbers the first.
    - Every error path raises :class:`ApiInputSchemaError`
      (subclass of :class:`HauteError`). The JSON cache route catches
      specifically and returns a structured 422.
    """
    if _V2_TABLES_KEY not in config:
        raise ApiInputSchemaError("config is not in v2 shape (no `tables` key)")

    tables = config[_V2_TABLES_KEY]
    if not isinstance(tables, list):
        raise ApiInputSchemaError("v2 `tables` must be a list")

    seen_labels: set[str] = set()
    # B2: map sanitised(label) -> first label that produced it, so we can
    # report a useful collision message rather than just "duplicate".
    sanitised_to_label: dict[str, str] = {}

    for ti, table in enumerate(tables):
        if not isinstance(table, dict):
            raise ApiInputSchemaError(f"v2 tables[{ti}] is not a dict")
        if "emit" in table and type(table["emit"]) is not bool:
            raise ApiInputSchemaError(f"v2 tables[{ti}].emit must be a bool")
        path = table.get("path")
        if not isinstance(path, str) or not path:
            raise ApiInputSchemaError(
                f"v2 tables[{ti}].path is missing or not a non-empty string",
            )
        parse_table_path(path)  # raises on malformed
        label = table.get("label")
        if not isinstance(label, str) or not label:
            raise ApiInputSchemaError(
                f"v2 tables[{ti}].label is missing or not a non-empty string "
                "(must be unique within the apiInput)",
            )
        if not is_frame_label(label):
            raise ApiInputSchemaError(
                f"v2 table label {label!r} must be an ASCII Python identifier "
                "and must not be a hard Python keyword",
                label=label,
            )
        if label in seen_labels:
            raise ApiInputSchemaError(
                f"v2 table label {label!r} appears more than once",
            )
        seen_labels.add(label)

        # B2 — sanitised-label collision check, compared CASEFOLDED:
        # ``Foo.parquet`` and ``foo.parquet`` are the SAME file on the
        # case-insensitive filesystems macOS and Windows default to, so
        # stems differing only in case would silently clobber one
        # parquet at the shred-write step. Sanitised stems are pure
        # ASCII (``[a-zA-Z0-9_-]``), so ``casefold()`` here is exactly
        # ASCII case folding — and matches the frontend twin's
        # ``toLowerCase()`` (``apiInputPorts.ts``). Rejecting on every
        # platform keeps a schema saved on Linux buildable on a
        # macOS/Windows checkout.
        sanitised = sanitise_label_for_filesystem(label)
        folded = sanitised.casefold()
        prior = sanitised_to_label.get(folded)
        if prior is not None:
            raise ApiInputSchemaError(
                "v2 table labels collide under filesystem-safe sanitisation "
                "(both produce the same parquet filename — filenames are "
                "compared case-insensitively, because case-insensitive "
                "filesystems treat names differing only in case as the same "
                "file) — pick labels that differ in their "
                "letters/digits/underscores/hyphens, not only in case",
                label_a=prior,
                label_b=label,
                sanitised=sanitised,
            )
        sanitised_to_label[folded] = label

        columns = table.get("columns", [])
        if not isinstance(columns, list):
            raise ApiInputSchemaError(
                f"v2 tables[{ti}].columns is not a list",
            )
        seen_col_names: set[str] = set()
        for ci, col in enumerate(columns):
            if not isinstance(col, dict):
                raise ApiInputSchemaError(
                    f"v2 tables[{ti}].columns[{ci}] is not a dict",
                )
            if "selected" in col and type(col["selected"]) is not bool:
                raise ApiInputSchemaError(
                    f"v2 tables[{ti}].columns[{ci}].selected must be a bool",
                )
            if "status" in col:
                status = col["status"]
                if not isinstance(status, str) or status not in {"Confirmed", "Inferred"}:
                    raise ApiInputSchemaError(
                        f"v2 tables[{ti}].columns[{ci}].status must be Confirmed or Inferred",
                    )
            if "origin" in col and (
                not isinstance(col["origin"], str) or col["origin"] not in _COLUMN_ORIGINS
            ):
                raise ApiInputSchemaError(
                    f"v2 tables[{ti}].columns[{ci}].origin must be inferred, inherited or manual",
                )
            if "key" in col and type(col["key"]) is not bool:
                raise ApiInputSchemaError(
                    f"v2 tables[{ti}].columns[{ci}].key must be a bool",
                )
            cname = col.get("name")
            if not isinstance(cname, str) or not cname:
                raise ApiInputSchemaError(
                    f"v2 tables[{ti}].columns[{ci}].name is missing or not a non-empty string",
                )
            if cname in seen_col_names:
                raise ApiInputSchemaError(
                    f"v2 tables[{ti}] (label={label!r}) has duplicate column name {cname!r}",
                )
            seen_col_names.add(cname)
            cpath = col.get("path")
            if not isinstance(cpath, str) or not cpath:
                raise ApiInputSchemaError(
                    f"v2 tables[{ti}].columns[{ci}].path is missing or not a non-empty string",
                )
            parse_column_path(cpath, path)  # raises if it doesn't sit under the table path

            # B1 — unknown column type loud-fails.
            ctype = col.get("type")
            if not isinstance(ctype, str) or ctype not in _ALLOWED_COLUMN_TYPES:
                raise ApiInputSchemaError(
                    "v2 column type must be one of int|float|str|bool|date",
                    table=label,
                    column=cname,
                    type=ctype,
                )
            if "format" in col:
                date_format = col["format"]
                if ctype != "date":
                    raise ApiInputSchemaError(
                        f"v2 tables[{ti}].columns[{ci}].format is set on a {ctype!r} "
                        "column; only a date column takes a format",
                        table=label,
                        column=cname,
                    )
                if not isinstance(date_format, str) or "%" not in date_format:
                    raise ApiInputSchemaError(
                        f"v2 tables[{ti}].columns[{ci}].format must be a strftime "
                        "pattern such as %d/%m/%Y",
                        table=label,
                        column=cname,
                        format=date_format,
                    )

            levels = col.get("levels")
            if levels is not None:
                if not isinstance(levels, list):
                    raise ApiInputSchemaError(
                        f"v2 tables[{ti}].columns[{ci}].levels must be a list "
                        f"or null (got {type(levels).__name__})",
                    )
                if len(levels) == 0:
                    raise ApiInputSchemaError(
                        f"v2 tables[{ti}].columns[{ci}].levels is empty; "
                        "use null to mean 'no declared domain'",
                    )

        row_id_column = table.get("row_id_column")
        if row_id_column is not None:
            if not isinstance(row_id_column, str) or not row_id_column:
                raise ApiInputSchemaError(
                    f"v2 tables[{ti}].row_id_column must be null or a non-empty string",
                )
            if row_id_column not in seen_col_names:
                raise ApiInputSchemaError(
                    f"v2 tables[{ti}].row_id_column={row_id_column!r} does not "
                    f"match any column.name in this table",
                    column_names=sorted(seen_col_names),
                )
