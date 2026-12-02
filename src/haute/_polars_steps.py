"""Low-code Polars steps: schema validation, rendering and input renaming.

A Transform node authored in step mode persists an ordered ``steps`` list in
its ``config/polars/<name>.json`` sidecar. This module is the single renderer
that turns that list into the Polars function body: the node data model
materialises ``config["code"]`` from it, the executor builder, codegen and the
parser validate input references through it, and the render endpoint shows
its output in the editor. Every consumer therefore executes exactly the same
program.

Rendering is a pure function of ``(steps, input_names)``. Each structured step
renders one statement, which :mod:`haute._polars_steps_layout` breaks over
several lines when it is longer than 88 columns, in a layout ``ruff format``
keeps; free-code steps keep their authored lines. The renderer records each
step's inclusive line range. Output is a
fixpoint of the polars user-code extractor (no node-level ``return``, and the
leading ``df = <input>`` line is authored code).

Validation fails loudly: any malformed, unknown or incomplete field raises
:class:`PolarsStepError` carrying the offending step index.
"""

from __future__ import annotations

import ast
import datetime as _dt
import keyword
import math
import re
from collections import Counter
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
from types import MappingProxyType
from typing import Any, cast

import polars as pl

from haute._lru_cache import LRUCache
from haute._node_specs import STEPPED_NODE_TYPES, SteppedSurface, StepStart
from haute._polars_dtypes import (
    COLUMN_KINDS,
    NUMBER_KINDS,
    ColumnKind,
    base_type_kind,
    column_kind,
    parse_rendered_dtype,
)
from haute._polars_steps_layout import layout_statement
from haute._source_layout import (
    float_literal,
    lines_inside_literals,
    number_spelling,
    python_lines,
)
from haute._types import GLOBAL_CONSTANTS_NAME, GlobalConstant, NodeType
from haute._user_exec import _exec_user_code
from haute.errors import SchemaMismatchError

__all__ = [
    "STEPS_FROM_CODE",
    "STEP_STARTS",
    "is_stepped_config",
    "step_input_names",
    "stepped_surface_allows_input_references",
    "stepped_surface_for",
    "AGGREGATIONS",
    "DEFAULT_JOIN_ORDER",
    "JOIN_MAINTAIN_ORDER",
    "JOIN_VALIDATE",
    "JOIN_VALIDATED_HOW",
    "WINDOW_AGGREGATIONS",
    "WINDOW_ONLY_AGGREGATIONS",
    "BINARY_OPERATORS",
    "CAST_DTYPES",
    "COMMENT_FIELD",
    "CAST_FAMILIES",
    "CAST_REFUSALS",
    "DATE_PARSE_TARGETS",
    "NUMBER_TYPES",
    "FILL_STRATEGIES",
    "FUNCTIONS",
    "JOIN_HOW",
    "LITERAL_TYPES",
    "MAX_EXPR_DEPTH",
    "PIVOT_AGGREGATIONS",
    "OPERATORS",
    "STEPPED_TRANSFORM_INPUT_MAPPING_MESSAGE",
    "STEP_KINDS",
    "PolarsStepError",
    "RenderedSteps",
    "ResolvedFreeCode",
    "resolve_free_code_columns",
    "referenced_step_inputs",
    "rename_step_inputs",
    "step_input_references",
    "render_node_steps",
    "render_polars_steps",
    "cast_family",
    "step_fields",
    "step_refusal",
    "validate_polars_steps",
]


#: Why a stepped original transform refuses ``input_mapping``: its steps name
#: their inputs by edge name, so a rename rewrites the steps instead.
STEPPED_TRANSFORM_INPUT_MAPPING_MESSAGE = (
    "A stepped transform addresses its inputs by their edge names and cannot carry input_mapping."
)

#: The two step-list start modes (:data:`haute._node_specs.StepStart`).
STEP_STARTS: tuple[StepStart, ...] = ("input", "frame")


#: The stepped node types whose code is the only copy of their steps: every one (READ-22,
#: READ-43, READ-44). The load rebuilds them from the function body, and an unfinished
#: list waits in the pipeline's ``.haute.json``.
STEPS_FROM_CODE: frozenset[NodeType] = frozenset(STEPPED_NODE_TYPES)


def stepped_surface_for(node_type: NodeType) -> SteppedSurface:
    """The stepped surface of *node_type*; a type outside the table is an error."""
    try:
        return STEPPED_NODE_TYPES[node_type]
    except KeyError:
        raise ValueError(f"Node type {node_type.value!r} does not author steps.") from None


def step_input_names(node_type: NodeType, edge_names: Sequence[str]) -> list[str]:
    """The input names a stepped *node_type*'s steps may reference.

    *edge_names* are the node's incoming edge (or logical) names; they are
    returned as given for an ``edges`` surface and dropped for a ``none``
    surface, whose code runs with only ``df`` in scope.
    """
    surface = stepped_surface_for(node_type)
    return list(edge_names) if surface.inputs == "edges" else []


def render_node_steps(node_type: NodeType, steps: object) -> RenderedSteps:
    """Render a stepped *node_type*'s *steps* as its saved config materialises them.

    A surface whose code sees only ``df`` has no eligible input names, so a
    join or concat is refused; an ``edges`` surface's names are only known to
    the graph, so its references are rendered as written and checked at build
    time against the connected edges.
    """
    surface = stepped_surface_for(node_type)
    input_names: list[str] | None = [] if surface.inputs == "none" else None
    return render_polars_steps(steps, input_names, start=surface.start)


def is_stepped_config(node_type: NodeType, config: Mapping[str, object]) -> bool:
    """Whether *config* is authored as steps on a node type that supports them."""
    return node_type in STEPPED_NODE_TYPES and isinstance(config.get("steps"), list)


def stepped_surface_allows_input_references(node_type: NodeType) -> bool:
    """Whether a stepped *node_type*'s steps may name its incoming edges.

    Only such a surface needs its step references rewritten when an input is
    renamed (a submodel boundary, an Edge Join insertion, a node rename).
    """
    surface = STEPPED_NODE_TYPES.get(node_type)
    return surface is not None and surface.inputs == "edges"


class PolarsStepError(ValueError):
    """A step list that cannot be rendered.

    ``step_index`` is the zero-based index of the offending step, or ``None``
    for a list-level problem. ``str(error)`` prefixes the message with the
    one-based step number so it reads naturally in the editor and in run-time
    errors.
    """

    def __init__(self, message: str, *, step_index: int | None = None) -> None:
        self.message = message
        self.step_index = step_index
        super().__init__(f"Step {step_index + 1}: {message}" if step_index is not None else message)


@dataclass(frozen=True)
class ConstantReference:
    """One Constant operand: its step, the constant, and what its slot takes.

    ``types`` are the constant types the slot accepts; ``non_negative`` says
    every value the constant holds must be at least zero. The renderer does not
    see the pipeline's constants, so whoever does checks the reference.
    """

    step_index: int
    name: str
    types: tuple[str, ...]
    non_negative: bool = False


@dataclass(frozen=True)
class RenderedSteps:
    """The rendered function body and the 1-based inclusive line range per step.

    A structured step's range covers its statement: the lines of its ``comment``
    sit just above the range, so a failing step is reported at its statement.
    """

    code: str
    step_lines: tuple[tuple[int, int], ...]
    constant_references: tuple[ConstantReference, ...] = ()


# ---------------------------------------------------------------------------
# Closed vocabularies
# ---------------------------------------------------------------------------

STEP_KINDS: tuple[str, ...] = (
    "source",
    "filter",
    "with_column",
    "select",
    "drop",
    "rename",
    "cast",
    "sort",
    "unique",
    "group_by",
    "join",
    "concat",
    "fill_null",
    "limit",
    "variable",
    "pivot",
    "unpivot",
    "free_code",
)

_COMPARISON_OPERATORS: dict[str, str] = {
    "eq": "==",
    "ne": "!=",
    "gt": ">",
    "ge": ">=",
    "lt": "<",
    "le": "<=",
}
_NO_VALUE_OPERATORS: dict[str, str] = {"is_null": "is_null", "is_not_null": "is_not_null"}
_MEMBERSHIP_OPERATORS: frozenset[str] = frozenset({"is_in", "not_in"})
_STRING_OPERATORS: dict[str, str] = {
    "contains": "contains",
    "starts_with": "starts_with",
    "ends_with": "ends_with",
    "matches": "matches",
}
OPERATORS: tuple[str, ...] = (
    *_COMPARISON_OPERATORS,
    *_NO_VALUE_OPERATORS,
    *sorted(_MEMBERSHIP_OPERATORS),
    *_STRING_OPERATORS,
)

BINARY_OPERATORS: tuple[str, ...] = ("+", "-", "*", "/", "//", "%", "**")
JOIN_HOW: tuple[str, ...] = ("inner", "left", "right", "full", "semi", "anti", "cross")
FILL_STRATEGIES: tuple[str, ...] = ("forward", "backward", "min", "max", "mean", "zero", "one")
AGGREGATIONS: tuple[str, ...] = (
    "sum",
    "mean",
    "min",
    "max",
    "median",
    "quantile",
    "std",
    "var",
    "count",
    "n_unique",
    "first",
    "last",
    "len",
)
#: Window-only aggregates: positional and cumulative values within a partition.
WINDOW_ONLY_AGGREGATIONS: tuple[str, ...] = (
    "row_number",
    "cum_sum",
    "shift",
    "rank",
    "dense_rank",
    "forward_fill",
    "backward_fill",
)
WINDOW_AGGREGATIONS: tuple[str, ...] = (*AGGREGATIONS, *WINDOW_ONLY_AGGREGATIONS)
#: Aggregates a pivot cell may take; ``count`` is non-null values, ``len`` is rows.
PIVOT_AGGREGATIONS: tuple[str, ...] = (
    "sum",
    "mean",
    "min",
    "max",
    "median",
    "first",
    "last",
    "count",
    "len",
)
JOIN_VALIDATE: tuple[str, ...] = ("1:1", "m:1", "1:m", "m:m")
#: Join kinds Polars can validate; semi, anti, right and cross joins refuse ``validate``.
JOIN_VALIDATED_HOW: tuple[str, ...] = ("inner", "left", "full")
JOIN_MAINTAIN_ORDER: tuple[str, ...] = ("none", "left", "right", "left_right", "right_left")
#: The row order the editor gives a new join of each kind: both inputs' order
#: where the join returns rows of both (``left`` alone would leave the order of
#: one row's matches open), the right input's first for a right join, and the
#: left input's for a semi or anti join, which returns left rows only. On Polars
#: 2's streaming engine an ordered join costs memory only where something reads
#: the order.
DEFAULT_JOIN_ORDER: dict[str, str] = {
    "inner": "left_right",
    "left": "left_right",
    "full": "left_right",
    "cross": "left_right",
    "right": "right_left",
    "semi": "left",
    "anti": "left",
}
CAST_DTYPES: tuple[str, ...] = (
    "Int8",
    "Int16",
    "Int32",
    "Int64",
    "UInt8",
    "UInt16",
    "UInt32",
    "UInt64",
    "Float32",
    "Float64",
    "String",
    "Boolean",
    "Date",
    "Datetime",
    "Categorical",
)
#: The cast targets a text column reaches by parsing with a format: Polars 2 casts
#: text to neither, so a Change types entry for them records the text's format.
DATE_PARSE_TARGETS: dict[str, str] = {"Date": "to_date", "Datetime": "to_datetime"}
#: The source column types the cast table tells apart (``cast_family``): every column
#: kind but those no cast takes.
CAST_FAMILIES: tuple[ColumnKind, ...] = tuple(
    kind for kind in COLUMN_KINDS if kind not in {"nested", "object", "extension"}
)
_NUMBER_TARGETS: frozenset[str] = frozenset(
    target for target in CAST_DTYPES if base_type_kind(target) in NUMBER_KINDS
)
#: The Change types targets Polars 2 refuses for each source column type, even with
#: ``strict=False``: what the editor withholds and what a failed run is checked
#: against (``step_refusal``). ``tests/test_polars_steps_execution.py`` holds it equal to the
#: installed Polars, and the catalogue test to the editor's copy.
CAST_REFUSALS: dict[str, frozenset[str]] = {
    "integer": frozenset({"Categorical"}),
    "float": frozenset({"Categorical"}),
    "decimal": frozenset({"Date", "Datetime", "Categorical"}),
    "boolean": frozenset({"Categorical"}),
    "text": frozenset({"Boolean", "Date", "Datetime"}),
    "category": _NUMBER_TARGETS | {"Boolean", "Date", "Datetime"},
    "date": frozenset({"Boolean", "Categorical"}),
    "datetime": frozenset({"Boolean", "Categorical"}),
    "duration": frozenset({"String", "Boolean", "Date", "Datetime", "Categorical"}),
    "time": frozenset({"Boolean", "Date", "Datetime", "Categorical"}),
    "binary": _NUMBER_TARGETS | {"Boolean", "Date", "Datetime", "Categorical"},
    "null": frozenset(),
}
#: The kinds of number a membership list holds, recorded from its column's type.
NUMBER_TYPES: tuple[str, ...] = ("integer", "float", "decimal")
LITERAL_TYPES: tuple[str, ...] = ("number", "text", "boolean", "date", "null")
#: What an operand may be: a column, a literal, a nested expression, a step
#: variable or a pipeline global constant.
OPERAND_KINDS: tuple[str, ...] = ("column", "literal", "expr", "variable", "constant")
#: The types a global constant may have; a slot takes some of them.
CONSTANT_TYPES: tuple[str, ...] = ("integer", "float", "text", "boolean", "date")
#: The constant types each typed function argument takes (``dtype`` takes none).
_ARGUMENT_CONSTANT_TYPES: dict[str, tuple[str, ...]] = {
    "integer": ("integer",),
    "int": ("integer",),
    "number": ("integer", "float"),
    "text": ("text",),
    "format": ("text",),
    "dtype": (),
    "number_operand": ("integer", "float"),
    "scalar_operand": ("integer", "float", "text", "boolean"),
}
#: Arguments that take any operand (a column, a variable, a constant or a
#: nested expression) besides a plain value of these literal types.
_OPERAND_ARGUMENT_LITERALS: dict[str, tuple[str, ...]] = {
    "number_operand": ("number",),
    "scalar_operand": ("number", "text", "boolean"),
}
#: How deep expressions may nest as operands; a with_column expression is depth 1.
#: A chain of one operator counts as one level (see :data:`_CHAIN_OPERATORS`), so a
#: sum of any number of terms fits.
MAX_EXPR_DEPTH = 12
#: Operators whose left-nested chain Python writes without brackets (``a + b + c``):
#: a formula whose left operand is a formula with the same one of these operators
#: continues its chain at the same depth. ``**`` groups to the right, so its
#: left-nested chain is bracketed and counts a level each time.
_CHAIN_OPERATORS: frozenset[str] = frozenset({"+", "-", "*", "/", "//", "%"})
_PRECEDENCE: dict[str, int] = {"+": 1, "-": 1, "*": 2, "/": 2, "//": 2, "%": 2, "**": 3}

#: ``fn -> (argument types, render template)``. ``{r}`` is the receiver
#: rendered in expression position; ``{0}``/``{1}`` are the arguments in value
#: position (a bare literal or constant, or an operand argument's column,
#: variable or expression).
FUNCTIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "abs": ((), "{r}.abs()"),
    "floor": ((), "{r}.floor()"),
    "ceil": ((), "{r}.ceil()"),
    "sqrt": ((), "{r}.sqrt()"),
    "log": ((), "{r}.log()"),
    "exp": ((), "{r}.exp()"),
    "round": (("integer",), "{r}.round({0})"),
    "clip": (("number_operand", "number_operand"), "{r}.clip({0}, {1})"),
    # Null where the divisor is zero or missing; `/` keeps Polars' inf and NaN.
    "divide": (("number_operand",), "pl.when({0} != 0).then({r} / {0})"),
    "fill_null": (("scalar_operand",), "{r}.fill_null({0})"),
    "cast": (("dtype",), "{r}.cast(pl.{0})"),
    "upper": ((), "{r}.str.to_uppercase()"),
    "lower": ((), "{r}.str.to_lowercase()"),
    "strip": ((), "{r}.str.strip_chars()"),
    "length": ((), "{r}.str.len_chars()"),
    "year": ((), "{r}.dt.year()"),
    "month": ((), "{r}.dt.month()"),
    "day": ((), "{r}.dt.day()"),
    "weekday": ((), "{r}.dt.weekday()"),
    "offset_by": (("text",), "{r}.dt.offset_by({0})"),
    "total_days": ((), "{r}.dt.total_days()"),
    "replace": (("text", "text"), "{r}.str.replace({0}, {1}, literal=True)"),
    "replace_all": (("text", "text"), "{r}.str.replace_all({0}, {1}, literal=True)"),
    "replace_regex": (("text", "text"), "{r}.str.replace_all({0}, {1})"),
    "slice": (("int", "integer"), "{r}.str.slice({0}, {1})"),
    "split_part": (("text", "integer"), "{r}.str.split({0}).list.get({1}, null_on_oob=True)"),
    "extract": (("text", "integer"), "{r}.str.extract({0}, {1})"),
    "try_cast": (("dtype",), "{r}.cast(pl.{0}, strict=False)"),
    "to_date": (("format",), "{r}.str.to_date({0})"),
    "to_datetime": (("format",), "{r}.str.to_datetime({0})"),
    "try_to_date": (("format",), "{r}.str.to_date({0}, strict=False)"),
    "try_to_datetime": (("format",), "{r}.str.to_datetime({0}, strict=False)"),
}

_STEP_KEYS: dict[str, frozenset[str]] = {
    "source": frozenset({"input"}),
    "filter": frozenset({"match", "conditions"}),
    "with_column": frozenset({"name", "expr"}),
    "select": frozenset({"columns", "dtypes"}),
    "drop": frozenset({"columns", "dtypes"}),
    "rename": frozenset({"renames"}),
    "cast": frozenset({"casts", "strict"}),
    "sort": frozenset({"keys", "nulls_last"}),
    "unique": frozenset({"columns", "keep"}),
    "group_by": frozenset({"keys", "aggregations"}),
    "join": frozenset(
        {"input", "how", "left_on", "right_on", "suffix", "validate", "maintain_order"}
    ),
    "concat": frozenset({"inputs", "how"}),
    "fill_null": frozenset({"columns", "fill"}),
    "limit": frozenset({"n"}),
    "variable": frozenset({"name", "value"}),
    "pivot": frozenset({"index", "on", "columns", "values", "agg"}),
    "unpivot": frozenset({"on", "index", "variable_name", "value_name"}),
    "free_code": frozenset({"code"}),
}

#: Keys a step may omit; every other key in ``_STEP_KEYS`` is required.
_OPTIONAL_STEP_KEYS: dict[str, frozenset[str]] = {
    "join": frozenset({"validate"}),
    "select": frozenset({"dtypes"}),
    "drop": frozenset({"dtypes"}),
}

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CONSTANT_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_RESERVED_NAMES = frozenset({"df", "pl", GLOBAL_CONSTANTS_NAME})
#: The optional field any structured step may carry: the comment and blank lines
#: above its statement, each line ending in a newline. ``free_code`` keeps its
#: comments in its code.
COMMENT_FIELD = "comment"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def validate_polars_steps(steps: object) -> list[dict[str, Any]]:
    """Validate the step schema without input-name checks and return the list.

    Field validation does not depend on the start mode, which only governs
    where a ``source`` step may appear at render time.
    """
    return _Renderer(steps, None, "input").steps


def render_polars_steps(
    steps: object,
    input_names: Sequence[str] | None = None,
    *,
    start: StepStart,
) -> RenderedSteps:
    """Render ``steps`` into the Polars function body.

    With ``input_names`` given, every input reference must be one of them;
    without it references are rendered as written. ``start`` says where ``df``
    comes from: ``input`` requires a leading ``source`` step (and refuses an
    empty list); ``frame`` refuses a ``source`` step anywhere and renders an
    empty list to empty code.
    """
    if start not in STEP_STARTS:
        raise ValueError(f"Unknown step start {start!r}; expected one of {STEP_STARTS!r}.")
    key = _render_key(steps, input_names, start)
    if key is None:
        return _Renderer(steps, input_names, start).render()
    kept = _RENDERED.get(key)
    if kept is None:
        # A refusal raises here and is never kept: it names its step each time.
        kept = _Renderer(steps, input_names, start).render()
        _RENDERED.put(key, kept)
    return kept


#: Renderings by their arguments' exact structure. A pipeline's step lists are rendered
#: by several readers on every preview and every quote, and a rendering depends on
#: nothing but its arguments: the renderer does not see the pipeline's constants.
_RENDERED: LRUCache[Hashable, RenderedSteps] = LRUCache(max_size=512)


class _NotExactlyJsonError(Exception):
    """A value whose equality could hide a difference the renderer would see."""


def _exact(value: object) -> Hashable:
    """*value*'s structure as a key that values which only compare equal do not share.

    ``1``, ``1.0`` and ``True`` are one key to a mapping and three renderings, as are
    ``0.0`` and ``-0.0``, so a scalar carries its type and a float its ``repr``; a
    mapping keeps its order and a list is told from a tuple. A value that is not
    exactly a JSON type has no key.
    """
    kind = type(value)
    if kind is str or kind is int or kind is bool or value is None:
        return (kind, value)
    if kind is float:
        return (kind, repr(value))
    if kind is list:
        return (kind, tuple(_exact(item) for item in cast("list[object]", value)))
    if kind is dict:
        fields: list[tuple[str, Hashable]] = []
        for name, item in cast("dict[object, object]", value).items():
            if type(name) is not str:
                raise _NotExactlyJsonError
            fields.append((name, _exact(item)))
        return (kind, tuple(fields))
    raise _NotExactlyJsonError


def _render_key(
    steps: object, input_names: Sequence[str] | None, start: StepStart
) -> Hashable | None:
    """What a rendering is kept under, or None for arguments rendered every time.

    The renderer reads its input names as a set, so their order is no part of the key.
    """
    if type(steps) is not list:
        return None
    names: frozenset[str] | None = None
    if input_names is not None:
        if type(input_names) not in (list, tuple):
            return None
        if any(type(name) is not str for name in input_names):
            return None
        names = frozenset(input_names)
    try:
        return (_exact(steps), names, start)
    except (_NotExactlyJsonError, RecursionError):
        return None


def step_fields() -> dict[str, dict[str, list[str]]]:
    """Each step kind's required and optional fields besides ``id`` and ``kind``.

    The validator's own tables, in :data:`STEP_KINDS` order, so a description of
    the step grammar cannot drift from what :func:`validate_polars_steps` accepts.
    """
    fields: dict[str, dict[str, list[str]]] = {}
    for kind in STEP_KINDS:
        optional = _OPTIONAL_STEP_KEYS.get(kind, frozenset())
        fields[kind] = {
            "required": sorted(_STEP_KEYS[kind] - optional),
            "optional": sorted(optional),
        }
    return fields


def referenced_step_inputs(steps: object) -> list[str]:
    """Return the distinct input names a valid step list references, in order."""
    seen: dict[str, None] = {}
    for step in validate_polars_steps(steps):
        for name in step_input_references(step):
            seen.setdefault(name, None)
    return list(seen)


def rename_step_inputs(steps: object, renames: Mapping[str, str]) -> list[dict[str, Any]]:
    """Return a copy of ``steps`` with input references mapped through ``renames``.

    Raises :class:`PolarsStepError` when two referenced inputs would end up
    with the same name.
    """
    validated = validate_polars_steps(steps)
    referenced = referenced_step_inputs(validated)
    renamed = {name: renames.get(name, name) for name in referenced}
    targets = list(renamed.values())
    if len(set(targets)) != len(targets):
        duplicates = sorted(name for name, count in Counter(targets).items() if count > 1)
        raise PolarsStepError(
            f"Renaming inputs would make {duplicates!r} refer to more than one input."
        )
    out: list[dict[str, Any]] = []
    for step in validated:
        copy = dict(step)
        input_field = _STEP_INPUT_FIELDS.get(step["kind"])
        if input_field is not None:
            name, many = input_field
            copy[name] = [renamed[item] for item in step[name]] if many else renamed[step[name]]
        out.append(copy)
    return out


#: A column list as the editor holds it: ``(name, str(dtype))`` pairs.
ColumnList = Sequence[tuple[str, str]]


@dataclass(frozen=True)
class ResolvedFreeCode:
    """The columns of ``df`` after one free-code step, or why they are unknown."""

    step_index: int
    columns: tuple[tuple[str, str], ...] | None
    message: str


def resolve_free_code_columns(
    steps: Sequence[Mapping[str, Any]],
    rendered: RenderedSteps,
    *,
    start: StepStart,
    input_names: Sequence[str],
    input_columns: Mapping[str, ColumnList],
    frame_columns: ColumnList,
    global_constants: Sequence[GlobalConstant] = (),
    global_constants_error: str | None = None,
    source: str = "live",
) -> list[ResolvedFreeCode]:
    """The schema of ``df`` after each ``free_code`` step of a rendered list.

    The rendered lines up to the end of the step run as node code over empty
    frames of the columns the editor knows (the eligible inputs by name, and
    ``df`` on a frame-mode surface) without the preamble, and only the
    resulting schema is read. The code reads the pipeline's global constants
    for *source*, as a run under that source would. An entry has no columns and a one-line reason
    when the code names an input whose columns are not known, a known column's
    type cannot be rebuilt, or the code or its schema fails.
    """
    frames: dict[str, pl.LazyFrame] = {}
    unknown: dict[str, str] = {}
    for name in input_names:
        columns = input_columns.get(name)
        if not columns:
            unknown[name] = f"The columns of input {name!r} are not known yet."
            continue
        try:
            frames[name] = _empty_frame(columns, f"input {name!r}")
        except SchemaMismatchError as exc:
            unknown[name] = exc.message
    frame: pl.LazyFrame | None = None
    frame_problem = ""
    if start == "frame" and not frame_columns:
        frame_problem = "The columns of this node's data are not known yet."
    elif start == "frame":
        try:
            frame = _empty_frame(frame_columns, "this node's data")
        except SchemaMismatchError as exc:
            frame_problem = exc.message

    from haute._global_constants import GlobalConstantsNamespace

    constants_ns = {
        GLOBAL_CONSTANTS_NAME: GlobalConstantsNamespace(
            global_constants, source=source, error=global_constants_error
        )
    }
    lines = rendered.code.split("\n")
    resolved: list[ResolvedFreeCode] = []
    for index, step in enumerate(steps):
        if step["kind"] != "free_code":
            continue
        program = "\n".join(lines[: rendered.step_lines[index][1]])
        read = {
            node.id
            for node in ast.walk(ast.parse(program))
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
        }
        problem = frame_problem or next(
            (unknown[name] for name in input_names if name in unknown and name in read), ""
        )
        if problem:
            resolved.append(ResolvedFreeCode(index, None, problem))
            continue
        names = list(frames)
        bound = tuple(frames.values())
        if frame is not None:
            names, bound = ["df", *names], (frame, *bound)
        try:
            result = _exec_user_code(
                program,
                names,
                bound,
                extra_ns=constants_ns,
                alias_first_input_as_df=frame is not None,
            )
            if not isinstance(result, pl.LazyFrame):
                resolved.append(
                    ResolvedFreeCode(index, None, "The code must leave df as a Polars frame.")
                )
                continue
            schema = result.collect_schema()
        except Exception as exc:  # the reason is the entry's message
            reason = f"{type(exc).__name__}: {exc}".strip().split("\n", 1)[0]
            resolved.append(ResolvedFreeCode(index, None, reason))
            continue
        columns = tuple((name, str(dtype)) for name, dtype in schema.items())
        resolved.append(ResolvedFreeCode(index, columns, ""))
    return resolved


def _finite_number(value: object) -> int | float:
    """A membership number, already checked finite by ``_literal``."""
    assert isinstance(value, int | float) and not isinstance(value, bool)
    return value


def _decimal_text(number: int | float) -> str:
    """The exact decimal a number was written as: ``0.1`` stays ``0.1``, never exponent form."""
    text = format(Decimal(repr(number)), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


# ---------------------------------------------------------------------------
# A number's spelling (CGEN-09)
# ---------------------------------------------------------------------------


def is_whole_spelling(spelling: str) -> bool:
    """Whether *spelling* writes a whole number literal, an ``int`` to Python."""
    return not any(mark in spelling for mark in ".e")


def js_held(value: int | float) -> int | float:
    """*value* as a browser gives it back: one double, which JavaScript writes as its shortest
    digits, and Python then reads as JSON, a whole number below 10**21 as an integer of those
    digits padded with zeros (so 9007199254740993 comes back 9007199254740992, ``1.0`` and
    ``-0.0`` as ``1`` and ``0``), any other as a float."""
    held = float(value)
    if held.is_integer() and abs(held) < 1e21:
        return int(Decimal(repr(held)))
    return held


def without_number_text(value: Any) -> Any:
    """*value*, steps or a part of one, with no number literal carrying its ``text``: steps
    written on the server, whose numbers are held exactly, need no spelling, and a spelling
    copied beside a changed number would not spell it."""
    if isinstance(value, list):
        return [without_number_text(item) for item in value]
    if not isinstance(value, Mapping):
        return value
    held = {key: without_number_text(item) for key, item in value.items()}
    if held.get("kind") == "literal" and held.get("type") == "number":
        held.pop("text", None)
    return held


def number_rendering(value: int | float, number_type: str | None = None) -> str:
    """How the renderer writes *value* given no spelling: as a bare literal (*number_type*
    ``None``), as Python writes its ``int`` or ``float``; as a member of a list of
    *number_type* numbers, as that list writes its members."""
    if number_type is None:
        return float_literal(value) if isinstance(value, float) else repr(value)
    if number_type == "integer":
        return str(int(value))
    if number_type == "float":
        return float_literal(float(value))
    return _decimal_text(value)


def spelled_number(
    value: int | float, spelling: str | None, number_type: str | None = None
) -> dict[str, Any]:
    """The number literal of *value* written as *spelling*: with ``text`` exactly when the
    value as a browser gives it back (:func:`js_held`) would be written otherwise, so a
    step list that has been through a browser renders the numbers as they were written."""
    literal: dict[str, Any] = {"kind": "literal", "type": "number", "value": value}
    if spelling is not None and number_rendering(js_held(value), number_type) != spelling:
        literal["text"] = spelling
    return literal


def cast_family(dtype: pl.DataType) -> ColumnKind | None:
    """The cast table's name for a column type, its kind, or None for a type it does not
    cover (a list, a struct, an object)."""
    kind = column_kind(dtype)
    return kind if kind in CAST_FAMILIES else None


def _cast_remedy(column: str, dtype: pl.DataType, target: str, *, formula: str | None) -> str:
    """What to change when Polars 2 refuses to cast *column* of *dtype* to *target*."""
    family = cast_family(dtype)
    if family == "text" and target in DATE_PARSE_TARGETS:
        if formula is not None:
            parse = DATE_PARSE_TARGETS[target]
            prefix = "try_" if formula == "try_cast" else ""
            return (
                f"{column!r} is text, which Polars 2 does not cast to {target}: parse it with "
                f"{prefix}{parse}({column}, '%Y-%m-%d'), giving the format its dates are "
                "written in."
            )
        return (
            f"{column!r} is text, which Polars 2 does not cast to {target}: give the "
            "Change types entry the Format its dates are written in."
        )
    if family == "category":
        return (
            f"{column!r} is a category, which Polars 2 casts only to text: change it to "
            f"String first, then to {target}."
        )
    return f"Polars 2 does not cast {column!r} from {dtype} to {target}."


def _refused_cast(
    operand: object, target: object, schema: pl.Schema, *, formula: str | None
) -> str | None:
    """A remedy when a direct column operand cast to *target* is one Polars 2 refuses."""
    if not isinstance(operand, Mapping) or operand.get("kind") != "column":
        return None
    column = operand.get("name")
    if not isinstance(column, str) or column not in schema or not isinstance(target, str):
        return None
    family = cast_family(schema[column])
    if family is None or target not in CAST_REFUSALS[family]:
        return None
    return _cast_remedy(column, schema[column], target, formula=formula)


def _duration_spread(column: object, agg: object, schema: pl.Schema) -> str | None:
    """A remedy for std or var of a duration column, which Polars 2 refuses."""
    if agg not in ("std", "var") or not isinstance(column, str) or column not in schema:
        return None
    if not isinstance(schema[column], pl.Duration):
        return None
    return (
        f"{agg} takes numbers, and {column!r} is a duration, which Polars 2 refuses: "
        f"turn it into days first, as total_days({column})."
    )


def _expression_refusal(node: object, schema: pl.Schema) -> str | None:
    """The first refused cast or duration spread anywhere inside a step's JSON."""
    if isinstance(node, Mapping):
        if node.get("type") == "function" and node.get("fn") in ("cast", "try_cast"):
            args = node.get("args")
            if isinstance(args, list) and args and isinstance(args[0], Mapping):
                remedy = _refused_cast(
                    node.get("operand"), args[0].get("value"), schema, formula=str(node.get("fn"))
                )
                if remedy is not None:
                    return remedy
        if "agg" in node:
            column = node.get("column")
            of = node.get("of")
            if isinstance(of, Mapping) and of.get("kind") == "column":
                column = of.get("name")
            remedy = _duration_spread(column, node.get("agg"), schema)
            if remedy is not None:
                return remedy
        children: Sequence[object] = list(node.values())
    elif isinstance(node, list):
        children = node
    else:
        return None
    for child in children:
        remedy = _expression_refusal(child, schema)
        if remedy is not None:
            return remedy
    return None


def step_refusal(step: Mapping[str, Any], schema: pl.Schema) -> str | None:
    """What to change when *step*, over a frame of *schema*, does something Polars 2 refuses.

    Read from the column types alone: a cast Polars 2 does not make (text to a date
    without a format, a category to a number), and std or var of a duration. These
    pass schema resolution and fail only once rows arrive, so a failed run checks each
    step against the schema before it to name the step.
    """
    if step.get("kind") == "cast":
        for entry in step.get("casts") or ():
            if not isinstance(entry, Mapping):
                continue
            column, target = entry.get("column"), entry.get("dtype")
            if "format" in entry:
                if isinstance(column, str) and column in schema and schema[column] != pl.String:
                    return (
                        f"Change types parses {column!r} as text with a format, but "
                        f"{column!r} is {schema[column]}: remove the format to cast it."
                    )
                continue
            remedy = _refused_cast({"kind": "column", "name": column}, target, schema, formula=None)
            if remedy is not None:
                return remedy
        return None
    return _expression_refusal(step, schema)


def _empty_frame(columns: ColumnList, owner: str) -> pl.LazyFrame:
    """An empty lazy frame of *columns*, each type rebuilt from its rendering."""
    schema: dict[str, pl.DataType] = {}
    for name, rendered in columns:
        try:
            schema[name] = parse_rendered_dtype(rendered, column=name)
        except SchemaMismatchError:
            raise SchemaMismatchError(
                f"The type of column {name!r} in {owner} cannot be read: {rendered}."
            ) from None
    return pl.LazyFrame(schema=schema)


# ---------------------------------------------------------------------------
# Renderer
# ---------------------------------------------------------------------------


#: The field each step kind that reads inputs names them in, and whether it
#: holds a list of names: the one table input references and renames read.
_STEP_INPUT_FIELDS: Mapping[str, tuple[str, bool]] = MappingProxyType(
    {"source": ("input", False), "join": ("input", False), "concat": ("inputs", True)}
)


def step_input_references(step: Mapping[str, Any]) -> list[str]:
    """The input names one validated step reads (a source, join or concat)."""
    input_field = _STEP_INPUT_FIELDS.get(step["kind"])
    if input_field is None:
        return []
    name, many = input_field
    return list(step[name]) if many else [step[name]]


def _needs_parentheses(child_op: object, parent: tuple[str, str] | None) -> bool:
    """Whether a nested formula must be bracketed inside its parent formula.

    A left operand binds first anyway, so it needs brackets only when its
    operator is weaker than the parent's (``(a + b) * c``). A right operand is
    always bracketed: dropping them would re-associate the evaluation
    (``a - (b + c)``, ``a * (b // c)``) or, for floats, change rounding.
    ``**`` is bracketed on both sides. Outside a formula (a function receiver,
    a conditional branch, a value position) a nested formula is always
    bracketed.
    """
    if parent is None or not isinstance(child_op, str):
        return True
    parent_op, side = parent
    if child_op not in _PRECEDENCE or parent_op not in _PRECEDENCE:
        return True
    if "**" in (child_op, parent_op) or side == "right":
        return True
    return _PRECEDENCE[child_op] < _PRECEDENCE[parent_op]


def _without_line_end_whitespace(code: str) -> str:
    """*code* without the whitespace ending its lines outside string literals.

    ``ruff format`` removes it, so a rendering that kept it would not be the fixed
    point its function body promises. A line ending inside a multiline string (the
    line before one that begins inside it) keeps its whitespace, which is the
    string's own; indentation is never touched.
    """
    ends_inside = {number - 1 for number in lines_inside_literals(code)}
    return "\n".join(
        line if number in ends_inside else line.rstrip(" \t\f")
        for number, line in enumerate(python_lines(code), start=1)
    )


def _holds_comment(code: str) -> bool:
    """Whether code with no statement holds a comment, rather than only blank lines."""
    return any(line.lstrip().startswith("#") for line in python_lines(code))


class _ScopeBindings(ast.NodeVisitor):
    """The names a block of statements binds in the scope it runs in.

    A definition, class or lambda binds its own name but runs its body in a scope
    of its own, and a comprehension's loop variables are its own; only what binds
    in the enclosing scope is collected (an assignment, a ``for`` or ``with``
    target, an import, an ``except ... as`` name, a ``match`` capture, a walrus).
    """

    def __init__(self) -> None:
        self.names: set[str] = set()

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Store):
            self.names.add(node.id)

    def _definition(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self.names.add(node.name)
        for decorator in node.decorator_list:
            self.visit(decorator)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._definition(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._definition(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._definition(node)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        return None

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.names.add(alias.asname or alias.name.split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name != "*":
                self.names.add(alias.asname or alias.name)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node: ast.MatchAs) -> None:
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)

    def visit_MatchStar(self, node: ast.MatchStar) -> None:
        if node.name:
            self.names.add(node.name)

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        if node.rest:
            self.names.add(node.rest)
        self.generic_visit(node)

    def _comprehension(
        self, node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp
    ) -> None:
        # Loop variables stay in the comprehension; a walrus inside binds outside.
        for generator in node.generators:
            self.visit(generator.iter)
            for condition in generator.ifs:
                self.visit(condition)
        parts = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
        for part in parts:
            self.visit(part)

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self._comprehension(node)

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._comprehension(node)

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> None:
        self._comprehension(node)

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._comprehension(node)


def _code_bound_names(code: str) -> frozenset[str]:
    """The names valid Python *code* binds in the node function's scope."""
    bindings = _ScopeBindings()
    bindings.visit(ast.parse(code))
    return frozenset(bindings.names)


class _Renderer:
    def __init__(
        self,
        steps: object,
        input_names: Sequence[str] | None,
        start: StepStart,
    ) -> None:
        if not isinstance(steps, list):
            raise PolarsStepError("Steps must be a list.")
        self.input_names = None if input_names is None else frozenset(input_names)
        self.start = start
        self.variables: set[str] = set()
        # Names the free-code steps rendered so far bind, which a variable may not take.
        self.code_names: set[str] = set()
        self.constant_references: list[ConstantReference] = []
        self.index = 0
        self.depth = 0
        # Inside a grouped aggregation's row filter a nested aggregate would
        # mean the group's value, not the frame's, so nesting is refused there.
        self.plain_operands = 0
        self.steps: list[dict[str, Any]] = [self._validate_step(i, s) for i, s in enumerate(steps)]

    # -- validation ------------------------------------------------------

    def fail(self, message: str) -> PolarsStepError:
        return PolarsStepError(message, step_index=self.index)

    def _validate_step(self, index: int, step: object) -> dict[str, Any]:
        self.index = index
        if not isinstance(step, dict):
            raise self.fail("Each step must be an object.")
        kind = step.get("kind")
        if not isinstance(kind, str) or kind not in _STEP_KEYS:
            raise self.fail(f"Unknown step kind {kind!r}.")
        step_id = step.get("id")
        if not isinstance(step_id, str) or not step_id:
            raise self.fail("Each step needs a non-empty string id.")
        allowed = _STEP_KEYS[kind] | {"id", "kind"}
        if kind != "free_code":
            allowed |= {COMMENT_FIELD}
        unknown = sorted(set(step) - allowed)
        if unknown:
            raise self.fail(f"Unknown field(s) {unknown!r} for a {kind} step.")
        missing = sorted(_STEP_KEYS[kind] - _OPTIONAL_STEP_KEYS.get(kind, frozenset()) - set(step))
        if missing:
            raise self.fail(f"Missing field(s) {missing!r} for a {kind} step.")
        return dict(step)

    def render(self) -> RenderedSteps:
        if not self.steps:
            if self.start == "frame":
                # The surface already bound df; no steps is simply no code.
                return RenderedSteps(code="", step_lines=())
            raise PolarsStepError("Choose the input to start from.")
        ids = [s["id"] for s in self.steps]
        duplicates = sorted(step_id for step_id, count in Counter(ids).items() if count > 1)
        if duplicates:
            raise PolarsStepError(
                f"Step ids must be unique; {duplicates!r} repeat.",
                step_index=ids.index(duplicates[0]),
            )
        lines: list[str] = []
        step_lines: list[tuple[int, int]] = []
        for index, step in enumerate(self.steps):
            self.index = index
            kind = step["kind"]
            if self.start == "frame":
                if kind == "source":
                    raise self.fail("This node starts from df; remove the start step.")
            elif index == 0 and kind != "source":
                raise self.fail("The first step must choose the input to start from.")
            elif index > 0 and kind == "source":
                raise self.fail("Only the first step can choose the input to start from.")
            if COMMENT_FIELD in step:
                # Above the statement and outside its line range, so a failing
                # step is still reported at its statement.
                lines.extend(self._comment_lines(step[COMMENT_FIELD]))
            start = len(lines) + 1
            statement = getattr(self, f"_render_{kind}")(step)
            if kind != "free_code":
                # Authored code keeps its own layout; a long structured
                # statement breaks over several lines, as ``ruff format`` keeps it.
                statement = layout_statement(statement)
            else:
                self.code_names |= _code_bound_names(statement)
            lines.extend(statement.split("\n"))
            step_lines.append((start, len(lines)))
        code = "\n".join(lines)
        if any(step["kind"] == "free_code" for step in self.steps):
            # Also check the combined function scope: e.g. `global df` after
            # the source assignment, or imports valid only at module scope.
            # Frame surfaces already bind df before authored code, so validation
            # adds a synthetic binding solely to model that scope; rendered code
            # and step ranges do not include it.
            is_frame = self.start == "frame"
            wrapper_prefix = "def _steps():\n    df = None\n" if is_frame else "def _steps():\n"
            wrapper_line_offset = 2 if is_frame else 1
            body = "\n".join(f"    {line}" for line in lines)
            try:
                compile(
                    f"{wrapper_prefix}{body}\n",
                    "<polars-steps>",
                    "exec",
                    dont_inherit=True,
                )
            except SyntaxError as exc:
                line = (exc.lineno or (wrapper_line_offset + 1)) - wrapper_line_offset
                # A comment line belongs to no range: it is the next step's.
                self.index = next(
                    (i for i, (_, end) in enumerate(step_lines) if line <= end),
                    len(step_lines) - 1,
                )
                start = step_lines[self.index][0]
                at = max(line - start + 1, 1)
                raise self.fail(f"Invalid Python on line {at}: {exc.msg}.") from None
        return RenderedSteps(
            code=code,
            step_lines=tuple(step_lines),
            constant_references=tuple(self.constant_references),
        )

    def _render_free_code(self, step: Mapping[str, Any]) -> str:
        code = self._str(step["code"], "Code").replace("\r\n", "\n").replace("\r", "\n").rstrip()
        try:
            tree = ast.parse(code)
            # Comments alone are kept, as a comment at the end of a body is.
            if not tree.body and not _holds_comment(code):
                raise self.fail("Write at least one Python statement or comment.")
            # Compile without running anything. Module scope rejects return,
            # yield, await and stray loop control, while allowing local helpers.
            compile(tree, "<polars-step>", "exec", dont_inherit=True)
        except SyntaxError as exc:
            if exc.msg == "'return' outside function":
                raise self.fail("Assign the result to df instead of using return.") from None
            raise self.fail(f"Invalid Python on line {exc.lineno or 1}: {exc.msg}.") from None
        return _without_line_end_whitespace(code)

    def _comment_lines(self, value: object) -> list[str]:
        """A step's ``comment``: one or more comment or blank lines, each ending in a newline."""
        if not isinstance(value, str) or not value:
            raise self.fail("A comment must be non-empty text.")
        if not value.endswith("\n"):
            raise self.fail("Each line of a comment must end in a newline.")
        if "\r" in value or "\x00" in value:
            raise self.fail("A comment cannot hold a carriage return or a null character.")
        lines = value[:-1].split("\n")
        for number, line in enumerate(lines, start=1):
            if line != line.rstrip():
                raise self.fail(f"Comment line {number} ends in whitespace.")
            if line and not line.lstrip().startswith("#"):
                raise self.fail(f"Comment line {number} is neither a comment nor blank.")
        return lines

    # -- field helpers ---------------------------------------------------

    def _str(self, value: object, label: str) -> str:
        if not isinstance(value, str) or not value:
            raise self.fail(f"{label} must be a non-empty string.")
        return value

    def _bool(self, value: object, label: str) -> bool:
        if not isinstance(value, bool):
            raise self.fail(f"{label} must be true or false.")
        return value

    def _str_list(self, value: object, label: str, *, allow_empty: bool) -> list[str]:
        """A list of literal column names (no wildcard or regex patterns)."""
        if not isinstance(value, list) or any(not isinstance(v, str) or not v for v in value):
            raise self.fail(f"{label} must be a list of non-empty strings.")
        if not value and not allow_empty:
            raise self.fail(f"{label} must name at least one column.")
        if len(set(value)) != len(value):
            raise self.fail(f"{label} must not repeat a column.")
        for name in value:
            self._check_column_name(name, label)
        return list(value)

    def _check_column_name(self, name: str, label: str) -> None:
        # Polars reads ``*`` and ``^...$`` as selectors; the lineage model
        # refuses them in these positions, so the step refuses them first.
        if name == "*" or (name.startswith("^") and name.endswith("$")):
            raise self.fail(f"{label} must name a column, not the pattern {name!r}.")

    def _choice(self, value: object, choices: Sequence[str], label: str) -> str:
        if not isinstance(value, str) or value not in choices:
            raise self.fail(f"{label} must be one of {list(choices)!r}, got {value!r}.")
        return value

    def _object(self, value: object, label: str) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise self.fail(f"{label} must be an object.")
        return value

    def _keys(self, obj: Mapping[str, Any], allowed: Sequence[str], label: str) -> None:
        unknown = sorted(set(obj) - set(allowed))
        if unknown:
            raise self.fail(f"Unknown field(s) {unknown!r} in {label}.")

    def _input(self, value: object, label: str) -> str:
        name = self._str(value, label)
        if not _IDENTIFIER.match(name) or keyword.iskeyword(name):
            raise self.fail(f"{label} {name!r} is not a valid input name.")
        if self.input_names is not None and name not in self.input_names:
            known = ", ".join(sorted(self.input_names)) or "none"
            raise self.fail(f"Unknown input {name!r}; connected inputs: {known}.")
        return name

    def _column(self, value: object, label: str = "Column") -> str:
        name = self._str(value, label)
        self._check_column_name(name, label)
        return f"pl.col({name!r})"

    # -- literals and operands -------------------------------------------

    def _spelling(
        self, operand: Mapping[str, Any], label: str, number_type: str | None = None
    ) -> str:
        """How a number literal that carries its ``text`` is written: that text, which must be
        a number literal that spells the literal's value, a whole number for a list of whole
        numbers and a decimal one for a list of floats or decimals (CGEN-09)."""
        text, value = operand.get("text"), operand.get("value")
        spelling = number_spelling(text)
        if spelling is None:
            raise self.fail(f"{label}'s text {text!r} is not a number as Python writes one.")
        assert isinstance(value, int | float)
        if float(spelling) != float(value):
            raise self.fail(f"{label}'s text {spelling!r} does not spell its value {value!r}.")
        whole = is_whole_spelling(spelling)
        if number_type == "integer" and not whole:
            raise self.fail(f"{label}'s text {spelling!r} is not a whole number.")
        if number_type == "float" and whole:
            raise self.fail(f"{label}'s text {spelling!r} is a whole number, not a float.")
        if number_type == "decimal" and "e" in spelling:
            raise self.fail(f"{label}'s text {spelling!r} has an exponent, which no decimal has.")
        return spelling

    def _literal(
        self, operand: Mapping[str, Any], label: str, number_type: str | None = None
    ) -> tuple[str, str]:
        """Return ``(literal_type, bare_render)`` for a literal operand; a number's ``text``
        is checked against *number_type*, the kind of number the slot takes (``_spelling``)."""
        self._keys(operand, ("kind", "type", "value", "text"), label)
        literal_type = self._choice(operand.get("type"), LITERAL_TYPES, f"{label} type")
        value = operand.get("value")
        if "text" in operand and literal_type != "number":
            raise self.fail(f"{label} is no number, so it has no text.")
        if literal_type == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise self.fail(f"{label} must be a number.")
            if isinstance(value, float) and not math.isfinite(value):
                raise self.fail(f"{label} must be a finite number.")
            if "text" in operand:
                return literal_type, self._spelling(operand, label, number_type)
            return literal_type, float_literal(value) if isinstance(value, float) else repr(value)
        if literal_type == "text":
            if not isinstance(value, str):
                raise self.fail(f"{label} must be text.")
            return literal_type, repr(value)
        if literal_type == "boolean":
            if not isinstance(value, bool):
                raise self.fail(f"{label} must be true or false.")
            return literal_type, repr(value)
        if literal_type == "null":
            if "value" in operand and value is not None:
                raise self.fail(f"{label} of type null carries no value.")
            return literal_type, "None"
        if not isinstance(value, str) or not _ISO_DATE.match(value):
            raise self.fail(f"{label} must be a date written as YYYY-MM-DD.")
        try:
            _dt.date.fromisoformat(value)
        except ValueError:
            raise self.fail(f"{label} {value!r} is not a real date.") from None
        return literal_type, f"pl.lit({value!r}).str.to_date()"

    def _constant(
        self,
        operand: Mapping[str, Any],
        label: str,
        types: tuple[str, ...],
        *,
        non_negative: bool = False,
    ) -> str:
        """Record a Constant operand's reference and render its bare read."""
        self._keys(operand, ("kind", "name"), label)
        name = self._str(operand.get("name"), f"{label} constant")
        if not _CONSTANT_NAME.match(name) or keyword.iskeyword(name):
            raise self.fail(f"{label} constant {name!r} is not a valid constant name.")
        self.constant_references.append(
            ConstantReference(self.index, name, types, non_negative=non_negative)
        )
        return f"{GLOBAL_CONSTANTS_NAME}.{name}"

    def _operand(
        self,
        value: object,
        label: str,
        *,
        expr: bool,
        parent: tuple[str, str] | None = None,
        constant_types: tuple[str, ...] = CONSTANT_TYPES,
    ) -> str:
        """Render an operand in value position (bare) or expression position.

        ``parent`` names the enclosing formula operator and side (``"left"`` or
        ``"right"``) so a nested formula is parenthesised only where Python's
        left-to-right evaluation would otherwise change it. ``constant_types``
        are the constant types the slot takes.
        """
        operand = self._object(value, label)
        kind = operand.get("kind")
        if kind == "column":
            self._keys(operand, ("kind", "name"), label)
            return self._column(operand.get("name"), f"{label} column")
        if kind == "literal":
            literal_type, rendered = self._literal(operand, label)
            if literal_type == "date" or (not expr and literal_type != "null"):
                return rendered
            return f"pl.lit({rendered})"
        if kind == "expr":
            # A nested expression; only a binary needs parentheses, every
            # other type is a call chain or an atom.
            if self.plain_operands:
                raise self.fail(f"{label} must be a plain value, column or variable here.")
            self._keys(operand, ("kind", "expr"), label)
            inner = self._object(operand.get("expr"), f"{label} expression")
            # ``a + b + c``: a left operand continuing its parent's chain of one
            # operator stays at the parent's depth, so a long sum is one level.
            continues_chain = (
                parent is not None
                and parent[1] == "left"
                and parent[0] in _CHAIN_OPERATORS
                and inner.get("type") == "binary"
                and inner.get("op") == parent[0]
            )
            rendered_expr = self._expr(inner, f"{label} expression", chained=continues_chain)
            if inner.get("type") != "binary" or _needs_parentheses(inner.get("op"), parent):
                return f"({rendered_expr})" if inner.get("type") == "binary" else rendered_expr
            return rendered_expr
        if kind == "variable":
            self._keys(operand, ("kind", "name"), label)
            name = self._str(operand.get("name"), f"{label} variable")
            if name not in self.variables:
                raise self.fail(f"Variable {name!r} is not defined by an earlier step.")
            return f"pl.lit({name})" if expr else name
        if kind == "constant":
            read = self._constant(operand, label, constant_types)
            return f"pl.lit({read})" if expr else read
        raise self.fail(
            f"{label} must be a column, a value, a variable or a constant, got {kind!r}."
        )

    # -- conditions ------------------------------------------------------

    def _condition(self, value: object, label: str) -> str:
        condition = self._object(value, label)
        self._keys(condition, ("column", "operator", "value", "values", "number_type"), label)
        column = self._column(condition.get("column"), f"{label} column")
        operator = self._choice(condition.get("operator"), OPERATORS, f"{label} operator")
        has_value = "value" in condition
        has_values = "values" in condition
        if "number_type" in condition and operator not in _MEMBERSHIP_OPERATORS:
            raise self.fail(f"{label} operator {operator!r} takes no number type.")
        if operator in _COMPARISON_OPERATORS or operator in _STRING_OPERATORS:
            if not has_value or has_values:
                raise self.fail(f"{label} operator {operator!r} needs a single value.")
            raw_value = condition["value"]
            if (
                operator in _STRING_OPERATORS
                and isinstance(raw_value, dict)
                and raw_value.get("kind") == "literal"
                and raw_value.get("type") != "text"
            ):
                raise self.fail(f"{label} operator {operator!r} needs a text value.")
            operand = self._operand(
                raw_value,
                f"{label} value",
                expr=False,
                constant_types=CONSTANT_TYPES if operator in _COMPARISON_OPERATORS else ("text",),
            )
            if operator in _COMPARISON_OPERATORS:
                return f"{column} {_COMPARISON_OPERATORS[operator]} {operand}"
            if operator == "contains":
                return f"{column}.str.contains({operand}, literal=True)"
            if operator == "matches":
                return f"{column}.str.contains({operand})"
            return f"{column}.str.{_STRING_OPERATORS[operator]}({operand})"
        if operator in _NO_VALUE_OPERATORS:
            if has_value or has_values:
                raise self.fail(f"{label} operator {operator!r} takes no value.")
            return f"{column}.{_NO_VALUE_OPERATORS[operator]}()"
        if has_value or not has_values:
            raise self.fail(f"{label} operator {operator!r} needs a list of values.")
        members = self._members(
            condition["values"], f"{label} values", condition.get("number_type")
        )
        rendered = f"{column}.is_in({members})"
        return rendered if operator == "is_in" else f"~{rendered}"

    def _members(self, value: object, label: str, number_type: object) -> str:
        """A membership list, its values typed as the column they are compared with.

        Polars 2 compares a column only with values of its own kind: numbers are
        written as the condition's ``number_type`` says (whole numbers, floats, or
        decimals parsed from their exact text), and dates as one list of dates.
        """
        if not isinstance(value, list) or not value:
            raise self.fail(f"{label} must list at least one value.")
        rendered: list[str] = []
        types: set[str] = set()
        raw: list[object] = []
        operands: list[Mapping[str, Any]] = []
        for item in value:
            operand = self._object(item, label)
            if operand.get("kind") != "literal":
                raise self.fail(f"{label} must be plain values.")
            literal_type, text = self._literal(operand, label)
            if literal_type == "null":
                raise self.fail(f"{label} cannot include null.")
            types.add(literal_type)
            rendered.append(text)
            raw.append(operand["value"])
            operands.append(operand)
        if len(types) != 1:
            raise self.fail(f"{label} must all be the same type.")
        if types != {"number"}:
            if number_type is not None:
                raise self.fail(f"{label} are not numbers, so they take no number type.")
            if types == {"date"}:
                return f"pl.Series({[str(v) for v in raw]!r}).str.to_date().implode()"
            return f"[{', '.join(rendered)}]"
        kind = self._choice(number_type, NUMBER_TYPES, f"{label} number type")
        numbers = [_finite_number(v) for v in raw]
        if kind == "integer" and any(not float(n).is_integer() for n in numbers):
            raise self.fail(f"{label} must be whole numbers to match a whole-number column.")
        # Each as its text spells it, else as the list writes the number (CGEN-09).
        texts = [
            self._spelling(operand, label, kind)
            if "text" in operand
            else number_rendering(number, kind)
            for operand, number in zip(operands, numbers, strict=True)
        ]
        if kind in ("integer", "float"):
            return f"[{', '.join(texts)}]"
        scale = max(len(t.partition(".")[2]) for t in texts)
        return f"pl.Series({texts!r}).str.to_decimal(scale={scale}).implode()"

    def _conditions(self, step: Mapping[str, Any], label: str) -> str:
        match = self._choice(step.get("match"), ("all", "any"), f"{label} match")
        conditions = step.get("conditions")
        if not isinstance(conditions, list) or not conditions:
            raise self.fail("Add at least one condition.")
        rendered = [
            f"({self._condition(c, f'{label} condition {i + 1}')})"
            for i, c in enumerate(conditions)
        ]
        joiner = " & " if match == "all" else " | "
        return joiner.join(rendered)

    # -- aggregations and expressions ------------------------------------

    def _aggregate(
        self,
        receiver: Callable[[], str],
        agg: object,
        label: str,
        *,
        quantile: object = None,
        where: object = None,
    ) -> str:
        """Render *agg* of the value *receiver* renders, which a row count never reads."""
        name, call = self._aggregate_call(agg, label, quantile)
        if where is None:
            if name == "len":
                return "pl.len()"
            return f"{receiver()}{call}"
        where_group = self._object(where, f"{label} where")
        self._keys(where_group, ("match", "conditions"), f"{label} where")
        self.plain_operands += 1
        try:
            predicate = self._conditions(where_group, f"{label} where")
        finally:
            self.plain_operands -= 1
        if name == "len":
            return f"({predicate}).sum()"
        return f"{receiver()}.filter({predicate}){call}"

    def _aggregate_call(self, agg: object, label: str, quantile: object) -> tuple[str, str]:
        """Return the aggregate name and its rendered method call."""
        name = self._choice(agg, AGGREGATIONS, f"{label} aggregation")
        if name == "quantile":
            if isinstance(quantile, bool) or not isinstance(quantile, (int, float)):
                raise self.fail(f"{label} quantile needs a number between 0 and 1.")
            if not 0 <= quantile <= 1:
                raise self.fail(f"{label} quantile needs a number between 0 and 1.")
            return name, f".quantile({quantile!r}, interpolation='linear')"
        return name, f".{name}()"

    def _formula_text(self, expr: Mapping[str, Any], label: str) -> None:
        """Accept the editor's formula text annotation: display only, never rendered."""
        if "text" in expr and not isinstance(expr["text"], str):
            raise self.fail(f"{label} formula text must be a string.")

    def _expr(self, value: object, label: str, *, chained: bool = False) -> str:
        """Render one expression a level deeper, or at the same level when it *chained*."""
        level = 0 if chained else 1
        self.depth += level
        try:
            if self.depth > MAX_EXPR_DEPTH:
                raise self.fail(
                    f"Expressions nest more than {MAX_EXPR_DEPTH} levels deep; "
                    "compute part of the expression in an earlier step."
                )
            return self._expr_body(value, label)
        finally:
            self.depth -= level

    def _expr_body(self, value: object, label: str) -> str:
        expr = self._object(value, label)
        kind = expr.get("type")
        if kind == "operand":
            self._keys(expr, ("type", "operand", "text"), label)
            self._formula_text(expr, label)
            return self._operand(expr.get("operand"), f"{label} operand", expr=True)
        if kind == "binary":
            self._keys(expr, ("type", "left", "op", "right", "text"), label)
            self._formula_text(expr, label)
            op = self._choice(expr.get("op"), BINARY_OPERATORS, f"{label} operator")
            left = self._operand(
                expr.get("left"), f"{label} left operand", expr=True, parent=(op, "left")
            )
            right = self._operand(
                expr.get("right"), f"{label} right operand", expr=False, parent=(op, "right")
            )
            return f"{left} {op} {right}"
        if kind == "function":
            self._keys(expr, ("type", "fn", "operand", "args", "text"), label)
            self._formula_text(expr, label)
            fn = self._choice(expr.get("fn"), tuple(FUNCTIONS), f"{label} function")
            receiver = self._operand(expr.get("operand"), f"{label} operand", expr=True)
            arg_types, template = FUNCTIONS[fn]
            args = expr.get("args")
            if not isinstance(args, list) or len(args) != len(arg_types):
                raise self.fail(
                    f"Function {fn!r} takes {len(arg_types)} argument(s), got "
                    f"{len(args) if isinstance(args, list) else 'no list'}."
                )
            rendered_args = [
                self._function_arg(arg, expected, f"{label} {fn} argument {i + 1}")
                for i, (arg, expected) in enumerate(zip(args, arg_types, strict=True))
            ]
            return template.format(*rendered_args, r=receiver)
        if kind == "conditional":
            self._keys(expr, ("type", "branches", "otherwise"), label)
            branches = expr.get("branches")
            if not isinstance(branches, list) or not branches:
                raise self.fail(f"{label} needs at least one branch.")
            # A row takes the first branch whose conditions hold, as Polars'
            # chained when/then gives it; one branch keeps its plain labels.
            chain = "pl"
            for i, raw in enumerate(branches):
                where = label if len(branches) == 1 else f"{label} branch {i + 1}"
                branch = self._object(raw, where)
                self._keys(branch, ("match", "conditions", "then"), where)
                conditions = self._conditions(branch, where)
                then = self._operand(branch.get("then"), f"{where} then", expr=True)
                chain += f".when({conditions}).then({then})"
            otherwise = self._operand(expr.get("otherwise"), f"{label} otherwise", expr=True)
            return f"{chain}.otherwise({otherwise})"
        if kind == "window":
            return self._window(expr, label)
        if kind == "concat":
            self._keys(expr, ("type", "parts", "separator"), label)
            parts = expr.get("parts")
            if not isinstance(parts, list) or len(parts) < 2:
                raise self.fail(f"{label} concat needs at least two parts.")
            separator = expr.get("separator", "")
            if not isinstance(separator, str):
                raise self.fail(f"{label} separator must be text.")
            rendered_parts = [
                self._operand(part, f"{label} part {i + 1}", expr=True)
                for i, part in enumerate(parts)
            ]
            return f"pl.concat_str([{', '.join(rendered_parts)}], separator={separator!r})"
        if kind == "sum_horizontal":
            # Polars skips missing parts, so a row with every part missing sums to 0.
            return f"pl.sum_horizontal({self._variadic_parts(expr, label, 'sum across')})"
        if kind == "coalesce":
            # Each row takes its first part that is not null, in the order given.
            return f"pl.coalesce({self._variadic_parts(expr, label, 'coalesce')})"
        raise self.fail(f"Unknown expression type {kind!r}.")

    def _variadic_parts(self, expr: Mapping[str, Any], label: str, name: str) -> str:
        """The two or more parts of a call over values, rendered in expression position."""
        self._keys(expr, ("type", "parts", "text"), label)
        self._formula_text(expr, label)
        parts = expr.get("parts")
        if not isinstance(parts, list) or len(parts) < 2:
            raise self.fail(f"{label} {name} needs at least two parts.")
        return ", ".join(
            self._operand(part, f"{label} part {i + 1}", expr=True) for i, part in enumerate(parts)
        )

    def _window(self, expr: Mapping[str, Any], label: str) -> str:
        self._keys(
            expr,
            ("type", "agg", "of", "over", "order_by", "descending", "quantile", "where"),
            label,
        )
        over = self._str_list(expr.get("over"), f"{label} over", allow_empty=True)
        agg = self._choice(expr.get("agg"), WINDOW_AGGREGATIONS, f"{label} aggregation")
        descending = expr.get("descending", False)
        if not isinstance(descending, bool):
            raise self.fail(f"{label} descending must be true or false.")
        where = expr.get("where")
        if where is not None and agg not in AGGREGATIONS:
            # Filtering changes a partition's length, which a positional
            # aggregate must keep to give each row its value.
            raise self.fail(
                f"{label} row filter needs an aggregate of the whole group, such as sum or "
                f"mean; {agg!r} gives a value per row."
            )
        if agg in ("len", "row_number"):
            if "of" in expr:
                raise self.fail(f"{label} {agg!r} takes no value to aggregate; remove its 'of'.")
        elif "of" not in expr:
            raise self.fail(f"{label} needs a value to aggregate: a column or an expression.")
        if agg == "row_number":
            # The idiom analysts write; the cardinality classifier recognises
            # a range bounded by ``pl.len()`` as one value per row.
            base = "pl.int_range(1, pl.len() + 1)"
        elif agg in AGGREGATIONS:
            base = self._aggregate(
                partial(self._window_value, expr.get("of"), label),
                agg,
                label,
                quantile=expr.get("quantile"),
                where=where,
            )
        else:
            column = self._window_value(expr.get("of"), label)
            base = {
                "cum_sum": f"{column}.cum_sum()",
                "shift": f"{column}.shift(1)",
                "rank": f"{column}.rank(method='ordinal', descending={descending!r})",
                "dense_rank": f"{column}.rank(method='dense', descending={descending!r})",
                "forward_fill": f"{column}.fill_null(strategy='forward')",
                "backward_fill": f"{column}.fill_null(strategy='backward')",
            }[agg]
        order_by = expr.get("order_by")
        if order_by is None:
            if not over:
                return base
            return f"{base}.over({over!r})"
        if not isinstance(order_by, list) or not order_by:
            raise self.fail(f"{label} order must list at least one column.")
        if not over:
            raise self.fail(
                f"{label} needs partition columns to order within; sort the frame instead."
            )
        columns: list[str] = []
        flags: list[bool] = []
        for i, entry in enumerate(order_by):
            entry = self._object(entry, f"{label} order {i + 1}")
            self._keys(entry, ("column", "descending"), f"{label} order {i + 1}")
            order_column = self._str(entry.get("column"), f"{label} order {i + 1} column")
            self._check_column_name(order_column, f"{label} order {i + 1} column")
            columns.append(order_column)
            flags.append(
                self._bool(entry.get("descending", False), f"{label} order {i + 1} descending")
            )
        if len(set(flags)) > 1:
            raise self.fail(f"{label} order columns must all share one direction.")
        return f"{base}.over({over!r}, order_by={columns!r}, descending={flags[0]!r})"

    def _operand_argument(self, operand: Mapping[str, Any], expected: str, label: str) -> str:
        """An argument that takes any operand, rendered in value position."""
        literals = _OPERAND_ARGUMENT_LITERALS[expected]
        if operand.get("kind") == "literal":
            literal_type, rendered = self._literal(operand, label)
            if literal_type not in literals:
                plain = "a number" if literals == ("number",) else "a number, text or true/false"
                raise self.fail(
                    f"{label} must be {plain}, a column, a variable, a constant or an expression."
                )
            return rendered
        return self._operand(
            operand, label, expr=False, constant_types=_ARGUMENT_CONSTANT_TYPES[expected]
        )

    def _window_value(self, value: object, label: str) -> str:
        """A window's value: a column, or a nested expression (a formula in brackets)."""
        operand = self._object(value, f"{label} value")
        if operand.get("kind") not in ("column", "expr"):
            raise self.fail(f"{label} value must be a column or an expression.")
        return self._operand(operand, f"{label} value", expr=True)

    def _function_arg(self, value: object, expected: str, label: str) -> str:
        operand = self._object(value, label)
        if expected in _OPERAND_ARGUMENT_LITERALS:
            return self._operand_argument(operand, expected, label)
        if operand.get("kind") == "constant":
            types = _ARGUMENT_CONSTANT_TYPES[expected]
            if not types:
                raise self.fail(f"{label} must be one of {list(CAST_DTYPES)!r}, not a constant.")
            return self._constant(operand, label, types, non_negative=expected == "integer")
        if operand.get("kind") != "literal":
            raise self.fail(f"{label} must be a plain value or a constant.")
        whole = "integer" if expected in ("integer", "int") else None
        literal_type, rendered = self._literal(operand, label, whole)
        if expected == "integer":
            raw = operand.get("value")
            if literal_type != "number" or not isinstance(raw, int) or raw < 0:
                raise self.fail(f"{label} must be a whole number of zero or more.")
            return rendered
        if expected == "int":
            raw = operand.get("value")
            if literal_type != "number" or not isinstance(raw, int):
                raise self.fail(f"{label} must be a whole number.")
            return rendered
        if expected == "number":
            if literal_type != "number":
                raise self.fail(f"{label} must be a number.")
            return rendered
        if expected == "text":
            if literal_type != "text":
                raise self.fail(f"{label} must be text.")
            return rendered
        if expected == "format":
            if literal_type != "text":
                raise self.fail(f"{label} must be a date format such as '%Y-%m-%d'.")
            return self._date_format(operand.get("value"), label)
        if literal_type != "text" or operand.get("value") not in CAST_DTYPES:
            raise self.fail(f"{label} must be one of {list(CAST_DTYPES)!r}.")
        return str(operand["value"])

    # -- steps -----------------------------------------------------------

    def _render_source(self, step: Mapping[str, Any]) -> str:
        return f"df = {self._input(step['input'], 'Input')}"

    def _render_filter(self, step: Mapping[str, Any]) -> str:
        return f"df = df.filter({self._conditions(step, 'Filter')})"

    def _render_with_column(self, step: Mapping[str, Any]) -> str:
        name = self._str(step["name"], "Column name")
        return f"df = df.with_columns(({self._expr(step['expr'], 'Expression')}).alias({name!r}))"

    def _dtype_selectors(self, step: Mapping[str, Any], columns: list[str]) -> list[str]:
        """Render one ``pl.col(<dtype>)`` per chosen dtype, minus the named columns."""
        if "dtypes" not in step:
            return []
        raw = step["dtypes"]
        if not isinstance(raw, list) or not all(isinstance(d, str) for d in raw):
            raise self.fail("Column types must be a list of type names.")
        dtypes = [self._choice(d, CAST_DTYPES, "Column type") for d in raw]
        if len(set(dtypes)) != len(dtypes):
            raise self.fail("Column types must not repeat a type.")
        exclude = "".join(f"{c!r}, " for c in columns).rstrip(", ")
        suffix = f".exclude({exclude})" if columns else ""
        return [f"pl.col(pl.{dtype}){suffix}" for dtype in dtypes]

    def _render_select(self, step: Mapping[str, Any]) -> str:
        columns = self._str_list(step["columns"], "Columns", allow_empty=True)
        selectors = self._dtype_selectors(step, columns)
        if not columns and not selectors:
            raise self.fail("Name at least one column or column type to keep.")
        parts = [repr(c) for c in columns] + selectors
        return f"df = df.select({', '.join(parts)})"

    def _render_drop(self, step: Mapping[str, Any]) -> str:
        columns = self._str_list(step["columns"], "Columns", allow_empty=True)
        selectors = self._dtype_selectors(step, columns)
        if not columns and not selectors:
            raise self.fail("Name at least one column or column type to drop.")
        parts = [repr(c) for c in columns] + selectors
        return f"df = df.drop({', '.join(parts)})"

    def _render_rename(self, step: Mapping[str, Any]) -> str:
        renames = step["renames"]
        if not isinstance(renames, list) or not renames:
            raise self.fail("Add at least one rename.")
        pairs: list[str] = []
        seen: set[str] = set()
        for i, entry in enumerate(renames):
            entry = self._object(entry, f"Rename {i + 1}")
            self._keys(entry, ("from", "to"), f"Rename {i + 1}")
            source = self._str(entry.get("from"), f"Rename {i + 1} from")
            target = self._str(entry.get("to"), f"Rename {i + 1} to")
            if source in seen:
                raise self.fail(f"Column {source!r} is renamed more than once.")
            seen.add(source)
            pairs.append(f"{source!r}: {target!r}")
        return f"df = df.rename({{{', '.join(pairs)}}})"

    def _render_cast(self, step: Mapping[str, Any]) -> str:
        casts = step["casts"]
        if not isinstance(casts, list) or not casts:
            raise self.fail("Add at least one column to cast.")
        # Not strict: a value that does not convert becomes null instead of failing the run.
        lenient = ", strict=False" if not self._bool(step["strict"], "Strict") else ""
        rendered: list[str] = []
        for i, entry in enumerate(casts):
            entry = self._object(entry, f"Cast {i + 1}")
            self._keys(entry, ("column", "dtype", "format"), f"Cast {i + 1}")
            column = self._column(entry.get("column"), f"Cast {i + 1} column")
            dtype = self._choice(entry.get("dtype"), CAST_DTYPES, f"Cast {i + 1} type")
            if "format" not in entry:
                rendered.append(f"{column}.cast(pl.{dtype}{lenient})")
                continue
            if dtype not in DATE_PARSE_TARGETS:
                raise self.fail(
                    f"Cast {i + 1} has a format, which only a Date or Datetime cast parses with."
                )
            date_format = self._date_format(entry.get("format"), f"Cast {i + 1} format")
            rendered.append(f"{column}.str.{DATE_PARSE_TARGETS[dtype]}({date_format}{lenient})")
        return f"df = df.with_columns({', '.join(rendered)})"

    def _date_format(self, value: object, label: str) -> str:
        """A Polars date format, rendered: text with at least one ``%`` directive."""
        if not isinstance(value, str) or "%" not in value:
            raise self.fail(f"{label} must be a date format such as '%Y-%m-%d'.")
        return repr(value)

    def _render_sort(self, step: Mapping[str, Any]) -> str:
        keys = step["keys"]
        if not isinstance(keys, list) or not keys:
            raise self.fail("Add at least one sort column.")
        columns: list[str] = []
        descending: list[bool] = []
        for i, entry in enumerate(keys):
            entry = self._object(entry, f"Sort key {i + 1}")
            self._keys(entry, ("column", "descending"), f"Sort key {i + 1}")
            sort_column = self._str(entry.get("column"), f"Sort key {i + 1} column")
            self._check_column_name(sort_column, f"Sort key {i + 1} column")
            columns.append(sort_column)
            descending.append(self._bool(entry.get("descending"), f"Sort key {i + 1} descending"))
        nulls_last = self._bool(step["nulls_last"], "Nulls last")
        # Polars' defaults (ascending, nulls first) are left unsaid. A stable
        # sort keeps tied rows in the order they arrive, so the same input
        # always gives the same rows in the same order.
        options = ""
        if any(descending):
            options += f", descending={descending[0] if len(descending) == 1 else descending!r}"
        if nulls_last:
            options += ", nulls_last=True"
        options += ", maintain_order=True"
        return f"df = df.sort({', '.join(repr(c) for c in columns)}{options})"

    def _render_unique(self, step: Mapping[str, Any]) -> str:
        columns = self._str_list(step["columns"], "Columns", allow_empty=True)
        keep = self._choice(step["keep"], ("first", "last", "any", "none"), "Keep")
        subset = f"subset={columns!r}, " if columns else ""
        return f"df = df.unique({subset}keep={keep!r}, maintain_order=True)"

    def _render_group_by(self, step: Mapping[str, Any]) -> str:
        keys = self._str_list(step["keys"], "Group keys", allow_empty=True)
        aggregations = step["aggregations"]
        if not isinstance(aggregations, list) or not aggregations:
            raise self.fail("Add at least one aggregation.")
        rendered: list[str] = []
        names: set[str] = set()
        for i, entry in enumerate(aggregations):
            entry = self._object(entry, f"Aggregation {i + 1}")
            label = f"Aggregation {i + 1}"
            self._keys(
                entry, ("column", "agg", "name", "where", "quantile", "dtype", "suffix"), label
            )
            if "dtype" in entry:
                rendered.append(self._dtype_aggregate(entry, label))
                continue
            if "suffix" in entry:
                raise self.fail(f"{label} takes a suffix only when it aggregates a column type.")
            name = self._str(entry.get("name"), f"{label} name")
            if name in names:
                raise self.fail(f"Aggregation name {name!r} is used more than once.")
            names.add(name)
            aggregate = self._aggregate(
                partial(self._column, entry.get("column"), f"{label} column"),
                entry.get("agg"),
                label,
                quantile=entry.get("quantile"),
                where=entry.get("where"),
            )
            rendered.append(f"{aggregate}.alias({name!r})")
        return self._group_and_aggregate(keys, rendered)

    def _group_and_aggregate(
        self, keys: list[str], rendered: list[str], *, keys_as_list: bool = False
    ) -> str:
        """A group-by of *keys*; a pivot names them as one list, so its code reads back as it."""
        if not keys:
            # A whole-frame summary: one row of aggregates.
            return f"df = df.select({', '.join(rendered)})"
        by = ", ".join(repr(k) for k in keys)
        if keys_as_list:
            by = f"[{by}]"
        return f"df = df.group_by({by}, maintain_order=True).agg({', '.join(rendered)})"

    def _dtype_aggregate(self, entry: Mapping[str, Any], label: str) -> str:
        """Aggregate every column of one dtype, naming outputs by suffix."""
        for key in ("column", "name", "where"):
            if key in entry:
                raise self.fail(f"{label} aggregates a column type, so it takes no {key}.")
        dtype = self._choice(entry.get("dtype"), CAST_DTYPES, f"{label} column type")
        suffix = self._str(entry.get("suffix"), f"{label} suffix")
        agg = self._choice(entry.get("agg"), AGGREGATIONS, f"{label} aggregation")
        if agg == "len":
            raise self.fail(f"{label} counts rows, which needs no column type.")
        _, call = self._aggregate_call(agg, label, entry.get("quantile"))
        return f"pl.col(pl.{dtype}){call}.name.suffix({suffix!r})"

    def _render_pivot(self, step: Mapping[str, Any]) -> str:
        """A fixed-column pivot lowered to a group-by the lineage model proves.

        Each output column aggregates the ``values`` column over the rows
        whose ``on`` value equals the entry's value, so the result matches
        ``pivot(on_columns=...)`` cell for cell (an empty cell is 0 for
        ``sum``/``len``/``count`` and null otherwise, in both).
        """
        index = self._str_list(step["index"], "Pivot index", allow_empty=False)
        on = self._column(step["on"], "Pivot on column")
        values = self._column(step["values"], "Pivot values column")
        agg = self._choice(step["agg"], PIVOT_AGGREGATIONS, "Pivot aggregation")
        entries = step["columns"]
        if not isinstance(entries, list) or not entries:
            raise self.fail("Add at least one pivot column.")
        rendered: list[str] = []
        names: set[str] = set()
        seen_values: set[object] = set()
        types: set[str] = set()
        for i, raw in enumerate(entries):
            entry = self._object(raw, f"Pivot column {i + 1}")
            self._keys(entry, ("value", "name"), f"Pivot column {i + 1}")
            name = self._str(entry.get("name"), f"Pivot column {i + 1} name")
            if name in names or name in index:
                raise self.fail(f"Pivot column name {name!r} is used more than once.")
            names.add(name)
            operand = self._object(entry.get("value"), f"Pivot column {i + 1} value")
            if operand.get("kind") != "literal":
                raise self.fail(f"Pivot column {i + 1} value must be a plain value.")
            literal_type, text = self._literal(operand, f"Pivot column {i + 1} value")
            if literal_type == "null":
                raise self.fail(f"Pivot column {i + 1} value cannot be null.")
            types.add(literal_type)
            # Compare typed values, not spellings: Python already equates 1 and
            # 1.0 and the signed zeros while keeping large integers exact.
            key = (literal_type, operand.get("value"))
            if key in seen_values:
                raise self.fail(f"Pivot column {i + 1} repeats the value {text}.")
            seen_values.add(key)
            cell = f"{values}.filter({on} == {text})"
            call = {"count": ".count()", "len": ".len()"}.get(agg, f".{agg}()")
            rendered.append(f"{cell}{call}.alias({name!r})")
        if len(types) != 1:
            raise self.fail("Pivot column values must all be the same type.")
        return self._group_and_aggregate(index, rendered, keys_as_list=True)

    def _render_unpivot(self, step: Mapping[str, Any]) -> str:
        on = self._str_list(step["on"], "Unpivot columns", allow_empty=False)
        index = self._str_list(step["index"], "Unpivot index", allow_empty=True)
        variable = self._str(step["variable_name"], "Unpivot name column")
        value = self._str(step["value_name"], "Unpivot value column")
        overlap = sorted(set(on) & set(index))
        if overlap:
            raise self.fail(f"Columns {overlap!r} cannot be both unpivoted and kept as index.")
        if variable == value:
            raise self.fail("The name column and the value column need different names.")
        for name in (variable, value):
            if name in index:
                raise self.fail(f"Output column {name!r} is already an index column.")
        return (
            f"df = df.unpivot(on={on!r}, index={index!r}, "
            f"variable_name={variable!r}, value_name={value!r})"
        )

    def _render_join(self, step: Mapping[str, Any]) -> str:
        other = self._input(step["input"], "Join input")
        how = self._choice(step["how"], JOIN_HOW, "Join type")
        left_on = self._str_list(step["left_on"], "Left keys", allow_empty=True)
        right_on = self._str_list(step["right_on"], "Right keys", allow_empty=True)
        suffix = self._str(step["suffix"], "Suffix")
        extra = ""
        if "validate" in step:
            validate = self._choice(step["validate"], JOIN_VALIDATE, "Join validation")
            if how not in JOIN_VALIDATED_HOW:
                raise self.fail("Only inner, left and full joins can validate their keys.")
            extra += f", validate={validate!r}"
        order = self._choice(step["maintain_order"], JOIN_MAINTAIN_ORDER, "Join order")
        extra += f", maintain_order={order!r}"
        if how == "cross":
            if left_on or right_on:
                raise self.fail("A cross join takes no key columns.")
            return f"df = df.join({other}, how='cross', suffix={suffix!r}{extra})"
        if not left_on or len(left_on) != len(right_on):
            raise self.fail("Left and right key lists must be non-empty and the same length.")
        return (
            f"df = df.join({other}, left_on={left_on!r}, right_on={right_on!r}, "
            f"how={how!r}, suffix={suffix!r}{extra})"
        )

    def _render_concat(self, step: Mapping[str, Any]) -> str:
        inputs = step["inputs"]
        if not isinstance(inputs, list) or not inputs:
            raise self.fail("Choose at least one input to append.")
        names = [self._input(name, f"Concat input {i + 1}") for i, name in enumerate(inputs)]
        if len(set(names)) != len(names):
            raise self.fail("Each input can be appended once.")
        how = self._choice(step["how"], ("vertical", "diagonal"), "Concat type")
        return f"df = pl.concat([df, {', '.join(names)}], how={how!r})"

    def _render_fill_null(self, step: Mapping[str, Any]) -> str:
        columns = self._str_list(step["columns"], "Columns", allow_empty=True)
        names = ", ".join(repr(c) for c in columns)
        target = f"pl.col({names})" if columns else "pl.all()"
        fill = self._object(step["fill"], "Fill")
        kind = fill.get("kind")
        if kind == "value":
            self._keys(fill, ("kind", "value"), "Fill")
            value = self._operand(fill.get("value"), "Fill value", expr=False)
            return f"df = df.with_columns({target}.fill_null({value}))"
        if kind == "strategy":
            self._keys(fill, ("kind", "strategy"), "Fill")
            strategy = self._choice(fill.get("strategy"), FILL_STRATEGIES, "Fill strategy")
            return f"df = df.with_columns({target}.fill_null(strategy={strategy!r}))"
        raise self.fail(f"Fill must be a value or a strategy, got {kind!r}.")

    def _render_limit(self, step: Mapping[str, Any]) -> str:
        n = step["n"]
        if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
            raise self.fail("Row limit must be a whole number greater than zero.")
        return f"df = df.head({n})"

    def _render_variable(self, step: Mapping[str, Any]) -> str:
        name = self._str(step["name"], "Variable name")
        if not _IDENTIFIER.match(name) or keyword.iskeyword(name) or name in _RESERVED_NAMES:
            raise self.fail(f"Variable name {name!r} is not a valid name.")
        if name in self.variables:
            raise self.fail(f"Variable {name!r} is already defined.")
        if name in self.code_names:
            raise self.fail(
                f"Variable {name!r} is already assigned by a code step above it; "
                "give the variable another name."
            )
        if self.input_names is not None and name in self.input_names:
            raise self.fail(f"Variable name {name!r} is already an input name.")
        operand = self._object(step["value"], "Variable value")
        if operand.get("kind") != "literal":
            raise self.fail("A variable holds a plain value.")
        literal_type, rendered = self._literal(operand, "Variable value")
        if literal_type in ("date", "null"):
            raise self.fail("A variable holds a number, text or true/false.")
        self.variables.add(name)
        return f"{name} = {rendered}"
