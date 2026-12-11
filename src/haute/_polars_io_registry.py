"""Format registry for the dataInput / dataOutput node types.

One frozen dataclass + one tuple: everything else derives. A fully-configured
``dataInput`` node is equivalent to exactly one invocation of a polars input
callable (``read_*``/``scan_*``/``from_*``); ``dataOutput`` covers the
``write_*``/``sink_*`` surface for single tables. The argument surface is not
hand-typed — it derives from the committed interface schema intersected with
the installed polars (:mod:`haute._polars_io_schema`), so any polars inside
the specifier gets an argument surface that version actually accepts, and a
signature change is caught by the drift contract test rather than by users.

Design rules carried over from the io-nodes review (IO12):

- **Chunkability is opt-in** — nothing here registers with the chunking
  machinery; new formats are not chunkable by omission.
- **Bounded memory is enforced before parse** — eager-only formats are
  refused in bounded profiles up front, mirroring the plain-JSON rule in
  ``read_source``.
- **Security posture is format-independent** — every path-kind source/target
  goes through the same URL/`..` guard as the existing nodes; remote object
  stores stay a separate policy decision (their argument surface —
  ``storage_options``, ``credential_provider``, … — is excluded from configs).
- **This pass adds no runtime dependencies** — formats whose polars callable
  needs an engine package (Excel, ODS, database, Delta, Iceberg) are fully
  configurable, marked with their requirements, and fail loudly with an
  actionable message when the engine is absent.

Struct capability: nothing in this module inspects or restricts column
dtypes. Struct/List-valued columns flow through untouched; schema-declaration
arguments decode via the struct-capable codec in ``_polars_dtypes``.
"""

from __future__ import annotations

import codecs
import importlib.util
import io
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, cast

if TYPE_CHECKING:
    import pyarrow as pa

    from haute._chunked_writes import WriteRecipe
    from haute._execution_context import ExecutionContext

import polars as pl

from haute._execution_context import ExecutionProfile
from haute._logging import get_logger
from haute._map_columns import (
    iter_parquet_map_entries,
    map_column_names,
    parquet_map_column_names,
)
from haute._polars_dtypes import parse_schema_mapping, refuse_wide_integers
from haute._polars_io_schema import (
    installed_provides_callable,
    retired_argument_names,
    supported_argument_names,
)
from haute._polars_utils import is_bounded_execution_profile
from haute.errors import BoundedMemoryUnsupportedError

SourceKind = Literal["path", "database", "inline"]
InputMode = Literal["read", "scan"]
OutputMode = Literal["write", "sink"]
IoGroup = Literal["file", "database", "lakehouse", "inline"]
_IO_UNIVERSAL_KEYS = {
    "input_mapping",
    "selected_columns",
    "column_renames",
    "contract",
}

logger = get_logger(component="polars_io")


def format_group(fmt: IoFormat) -> IoGroup:
    """Return the editor group that owns a registered format."""
    if fmt.name in {"delta", "iceberg"}:
        return "lakehouse"
    if fmt.source_kind == "database":
        return "database"
    if fmt.source_kind == "inline":
        return "inline"
    return "file"


@dataclass(frozen=True, slots=True)
class IoFormat:
    """One format's capabilities across the read/scan/write/sink surface."""

    name: str
    label: str
    source_kind: SourceKind
    # polars callable names; None = that operation does not exist for the format.
    reader: str | None = None  # eager module function (polars.<reader>)
    scanner: str | None = None  # lazy module function (polars.<scanner>)
    writer: str | None = None  # DataFrame method
    sinker: str | None = None  # LazyFrame method
    # Advisory extensions for pickers/editors. Dispatch is always the explicit
    # ``format`` config key — never extension sniffing.
    extensions: tuple[str, ...] = ()
    # False → reading this format requires eager parsing, which bounded
    # profiles refuse BEFORE the parse begins.
    bounded_read: bool = False
    # True → bounded reads additionally require a full declared ``schema``
    # argument (the generic form of the CSV declared-dtypes rule).
    needs_schema_when_bounded: bool = False
    # True -> the source is a table folder, not a file, so pickers select a folder.
    source_is_folder: bool = False
    # True -> Polars marks every callable of the format unstable (``@unstable()``).
    unstable: bool = False
    # Engine packages (import names): reading/writing needs at least one
    # importable. Empty = polars-native, always available.
    read_engines: tuple[str, ...] = ()
    write_engines: tuple[str, ...] = ()
    # Argument names owned by the node's source/target fields rather than the
    # ``arguments`` dict (the first positional(s) of the polars callables).
    source_owned_args: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        for extension in self.extensions:
            if (
                len(extension) < 2
                or not extension.startswith(".")
                or extension != extension.casefold()
                or "/" in extension
                or "\\" in extension
            ):
                raise ValueError(
                    f"{self.name} extension {extension!r} must be a lower-case leading-dot suffix"
                )


FORMATS: tuple[IoFormat, ...] = (
    IoFormat(
        name="csv",
        label="CSV",
        source_kind="path",
        reader="read_csv",
        scanner="scan_csv",
        writer="write_csv",
        sinker="sink_csv",
        extensions=(".csv",),
        bounded_read=True,
        needs_schema_when_bounded=True,
        source_owned_args=frozenset({"source", "file", "path"}),
    ),
    IoFormat(
        name="json",
        label="JSON",
        source_kind="path",
        reader="read_json",
        writer="write_json",
        extensions=(".json",),
        bounded_read=False,
        source_owned_args=frozenset({"source", "file"}),
    ),
    IoFormat(
        name="ndjson",
        label="NDJSON",
        source_kind="path",
        reader="read_ndjson",
        scanner="scan_ndjson",
        writer="write_ndjson",
        sinker="sink_ndjson",
        extensions=(".jsonl", ".ndjson"),
        bounded_read=True,
        source_owned_args=frozenset({"source", "file", "path"}),
    ),
    IoFormat(
        name="parquet",
        label="Parquet",
        source_kind="path",
        reader="read_parquet",
        scanner="scan_parquet",
        writer="write_parquet",
        sinker="sink_parquet",
        extensions=(".parquet",),
        bounded_read=True,
        source_owned_args=frozenset({"source", "file", "path"}),
    ),
    IoFormat(
        name="ipc",
        label="Arrow IPC / Feather",
        source_kind="path",
        reader="read_ipc",
        scanner="scan_ipc",
        writer="write_ipc",
        sinker="sink_ipc",
        extensions=(".arrow", ".feather", ".ipc"),
        bounded_read=True,
        source_owned_args=frozenset({"source", "file", "path"}),
    ),
    IoFormat(
        name="ipc_stream",
        label="Arrow IPC stream",
        source_kind="path",
        reader="read_ipc_stream",
        writer="write_ipc_stream",
        extensions=(".arrows",),
        bounded_read=False,
        source_owned_args=frozenset({"source", "file"}),
    ),
    IoFormat(
        name="avro",
        label="Avro",
        source_kind="path",
        reader="read_avro",
        writer="write_avro",
        extensions=(".avro",),
        bounded_read=False,
        # Polars 2 marks read_avro and write_avro unstable.
        unstable=True,
        source_owned_args=frozenset({"source", "file"}),
    ),
    IoFormat(
        name="excel",
        label="Excel",
        source_kind="path",
        reader="read_excel",
        writer="write_excel",
        extensions=(".xlsx", ".xlsm", ".xlsb", ".xls"),
        bounded_read=False,
        read_engines=("fastexcel", "openpyxl", "xlsx2csv"),
        write_engines=("xlsxwriter",),
        source_owned_args=frozenset({"source", "workbook"}),
    ),
    IoFormat(
        name="ods",
        label="OpenDocument spreadsheet",
        source_kind="path",
        reader="read_ods",
        extensions=(".ods",),
        bounded_read=False,
        read_engines=("fastexcel",),
        source_owned_args=frozenset({"source"}),
    ),
    IoFormat(
        name="lines",
        label="Text lines",
        source_kind="path",
        reader="read_lines",
        scanner="scan_lines",
        extensions=(".txt", ".log"),
        bounded_read=True,
        unstable=True,
        source_owned_args=frozenset({"source"}),
    ),
    IoFormat(
        name="database",
        label="Database (URI)",
        source_kind="database",
        reader="read_database_uri",
        writer="write_database",
        bounded_read=False,
        read_engines=("connectorx", "adbc_driver_manager"),
        write_engines=("sqlalchemy", "adbc_driver_manager"),
        source_owned_args=frozenset({"query", "uri", "connection", "table_name"}),
    ),
    IoFormat(
        name="delta",
        label="Delta Lake",
        source_kind="path",
        reader="read_delta",
        scanner="scan_delta",
        writer="write_delta",
        sinker="sink_delta",
        bounded_read=True,
        source_is_folder=True,
        read_engines=("deltalake",),
        write_engines=("deltalake",),
        source_owned_args=frozenset({"source", "target"}),
    ),
    IoFormat(
        name="iceberg",
        label="Iceberg",
        source_kind="path",
        scanner="scan_iceberg",
        # Read and not written. Polars' Iceberg writers take a table's name in a pyiceberg
        # catalog (the streaming one a mode as well), and a Data Output hands its writer a
        # folder inside the project: no write of one was ever shown to work, so the format
        # is not offered to a Data Output until one is.
        bounded_read=True,
        unstable=True,
        read_engines=("pyiceberg",),
        source_owned_args=frozenset({"source"}),
    ),
    IoFormat(
        name="records",
        label="Inline records",
        source_kind="inline",
        reader="from_dicts",
        # The records live in the node config itself, so "eager" here does not
        # pull unbounded data from disk — bounded profiles may build them.
        bounded_read=True,
        source_owned_args=frozenset({"data"}),
    ),
)

FORMATS_BY_NAME: dict[str, IoFormat] = {fmt.name: fmt for fmt in FORMATS}

# Argument-name classes excluded from node configs: remote-IO arguments ride
# the retained local-path posture; execution-owned sink arguments belong to
# haute's execution discipline, not per-node config.
REMOTE_IO_ARGUMENTS: frozenset[str] = frozenset({"storage_options", "credential_provider"})
_OBJECT_VALUED_ARGUMENTS: frozenset[str] = frozenset(
    {
        "with_column_names",
        "delta_merge_options",
        "pyarrow_options",
        "sinked_paths_callback",
        # A pyiceberg catalog object, which locates the table: JSON cannot build one.
        "catalog",
    }
)
_SINK_EXECUTION_OWNED: frozenset[str] = frozenset({"lazy", "engine", "optimizations"})

_DTYPE_MAPPING_ARGUMENTS: frozenset[str] = frozenset({"schema", "schema_overrides", "hive_schema"})

#: Arguments a format's reader takes from Haute rather than from Polars: removed before
#: the call and applied after it (``_invoke_polars_input``). No spreadsheet engine Polars
#: uses names a header-less sheet's columns, so Haute names them by position.
HAUTE_READ_ARGUMENTS: Mapping[str, frozenset[str]] = {
    "excel": frozenset({"new_columns"}),
    "ods": frozenset({"new_columns"}),
}
#: The formats whose reader reads a header row (``has_header``).
_HEADED_FORMATS: frozenset[str] = frozenset({"csv", "excel", "ods"})
#: The CSV arguments that decide where a file's first line is and how it splits, so the
#: header check reads the line the scan will.
_CSV_DIALECT_ARGUMENTS: frozenset[str] = frozenset(
    {
        "separator",
        "quote_char",
        "comment_prefix",
        "skip_rows",
        "skip_lines",
        "eol_char",
        "encoding",
        "decimal_comma",
        "glob",
    }
)
_UNNAMED_COLUMNS_REASON = (
    "Polars 2 calls unnamed columns column_0, column_1, ... where Polars 1 began at "
    "column_1, so a pipeline must not rely on those names."
)


def _declares_full_schema(arguments: Mapping[str, Any]) -> bool:
    """Whether validated arguments declare the whole schema, so no type inference runs.

    Only a non-null ``schema`` does: Polars reads ``schema=None`` as no declared
    schema, and ``schema_overrides`` still leaves the other columns to inference.
    """
    return arguments.get("schema") is not None


class PolarsIoConfigError(ValueError):
    """A dataInput/dataOutput config does not describe a valid invocation."""


class IoCompletenessGap(NamedTuple):
    """A required value that is absent or empty — completeness, not structure."""

    path: str
    code: str
    message: str


def _locator_gap(
    config: Mapping[str, Any], field: str, *, subject: str
) -> IoCompletenessGap | None:
    """Absent or empty is a completeness gap; a non-string value is structural."""
    value = config.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        return IoCompletenessGap(field, "required", f"{subject} requires a non-empty {field!r}.")
    if not isinstance(value, str):
        raise PolarsIoConfigError(f"{subject} requires a non-empty {field!r}.")
    return None


def _validate_raw_uri(uri: str) -> None:
    from haute._credential_security import (
        CredentialMaterialError,
        validate_credential_free_uri,
    )

    try:
        validate_credential_free_uri(uri)
    except CredentialMaterialError as exc:
        raise PolarsIoConfigError("Raw database 'uri' must not contain credentials.") from exc


def _database_locator_gap(config: Mapping[str, Any], *, subject: str) -> IoCompletenessGap | None:
    """Both locators set (or a non-string) is structural; neither is a gap."""
    connection = config.get("connection")
    uri = config.get("uri")
    message = f"{subject} requires exactly one non-empty 'connection' or 'uri'."
    for value in (connection, uri):
        if value is not None and not isinstance(value, str):
            raise PolarsIoConfigError(message)
    has_connection = isinstance(connection, str) and bool(connection.strip())
    has_uri = isinstance(uri, str) and bool(uri.strip())
    if has_connection and has_uri:
        raise PolarsIoConfigError(message)
    if not has_connection and not has_uri:
        return IoCompletenessGap("connection", "required", message)
    if has_uri:
        _validate_raw_uri(cast(str, uri))
    return None


def _reject_inactive_fields(
    config: Mapping[str, Any], *, allowed: set[str], discriminant: str, value: str
) -> None:
    for field in config:
        if field not in allowed:
            raise PolarsIoConfigError(f"Field {field!r} is not valid for {discriminant} {value!r}.")


def data_input_is_direct(config: Mapping[str, Any]) -> bool:
    """THE derivation of a Data Input's execution mode — never stored in config.

    A file-backed Parquet scan already has the lazy, schema-bearing execution
    shape a snapshot would duplicate, so it is read directly from its
    configured source. Every other canonical input executes from a published
    snapshot generation. An absent or blank ``mode`` means the format's
    default — the same unset rule as :func:`resolve_input_mode` — which for
    Parquet is ``scan``.
    """
    return (
        config.get("input_type") == "file"
        and config.get("format") == "parquet"
        and config.get("mode") in (None, "", "scan")
    )


def validate_data_input_config(
    config: Mapping[str, Any], *, require_complete: bool = True
) -> dict[str, Any]:
    """Strictly validate one persisted canonical ``dataInput`` config.

    Structural, branch, mode, and argument rules always raise. Presence of
    required locator values is a separate completeness concern: with
    ``require_complete=False`` absent or empty locators are tolerated and
    reported by :func:`data_input_completeness` instead; the default keeps
    strict presence behaviour for execution-facing callers.

    The removed ``cacheMode`` field has no compatibility path: direct-versus-
    snapshot execution is derived by :func:`data_input_is_direct`, so a config
    still carrying the field is rejected as an inactive field.
    """
    result, gaps = _validated_data_input(config)
    if require_complete and gaps:
        raise PolarsIoConfigError(gaps[0].message)
    return result


def data_input_completeness(config: Mapping[str, Any]) -> list[IoCompletenessGap]:
    """Completeness gaps for a structurally valid Data Input config."""
    return _validated_data_input(config)[1]


def _validated_data_input(
    config: Mapping[str, Any],
) -> tuple[dict[str, Any], list[IoCompletenessGap]]:
    result = dict(config)
    gaps: list[IoCompletenessGap] = []
    input_type = result.get("input_type")
    if not isinstance(input_type, str) or input_type not in {
        "file",
        "database",
        "lakehouse",
        "databricks",
        "inline",
    }:
        raise PolarsIoConfigError(f"Unknown input_type {input_type!r}.")

    common = {
        "input_type",
        "format",
        "arguments",
        "code",
        "steps",
    } | _IO_UNIVERSAL_KEYS
    polars_common = common | {"mode"}
    if input_type == "databricks":
        _reject_inactive_fields(
            result,
            allowed={
                "input_type",
                "http_path",
                "table",
                "query",
                "arguments",
                "code",
                "steps",
            }
            | _IO_UNIVERSAL_KEYS,
            discriminant="input_type",
            value=input_type,
        )
        for field in ("http_path", "table"):
            gap = _locator_gap(result, field, subject="Databricks input")
            if gap is not None:
                gaps.append(gap)
        query = result.get("query")
        if query is not None and (not isinstance(query, str) or not query.strip()):
            raise PolarsIoConfigError(
                "Databricks input 'query' must be a non-empty string when set."
            )
        arguments = result.get("arguments", {})
        if not isinstance(arguments, Mapping):
            raise PolarsIoConfigError("Databricks input 'arguments' must be an object.")
        unknown = set(arguments) - {"batch_size"}
        if unknown:
            raise PolarsIoConfigError(
                f"Databricks input does not support arguments {sorted(unknown)}."
            )
        if "batch_size" in arguments and (
            isinstance(arguments["batch_size"], bool)
            or not isinstance(arguments["batch_size"], int)
            or arguments["batch_size"] <= 0
        ):
            raise PolarsIoConfigError("Databricks input 'batch_size' must be a positive integer.")
        return result, gaps

    fmt = format_for_config(result)
    group = format_group(fmt)
    if input_type != group:
        raise PolarsIoConfigError(
            f"Format {fmt.name!r} belongs to group {group!r}, not input_type {input_type!r}."
        )
    mode = resolve_input_mode(fmt, result) if input_type != "database" else None
    if input_type == "file":
        _reject_inactive_fields(
            result, allowed=polars_common | {"path"}, discriminant="input_type", value=input_type
        )
        gap = _locator_gap(result, "path", subject=f"Format {fmt.name!r}")
        if gap is not None:
            gaps.append(gap)
    elif input_type == "lakehouse":
        _reject_inactive_fields(
            result, allowed=polars_common | {"path"}, discriminant="input_type", value=input_type
        )
        gap = _locator_gap(result, "path", subject=f"Format {fmt.name!r}")
        if gap is not None:
            gaps.append(gap)
    elif input_type == "database":
        _reject_inactive_fields(
            result,
            allowed=common | {"connection", "uri", "query"},
            discriminant="input_type",
            value=input_type,
        )
        locator = _database_locator_gap(result, subject="Database input")
        if locator is not None:
            gaps.append(locator)
        gap = _locator_gap(result, "query", subject="Database input")
        if gap is not None:
            gaps.append(gap)
        arguments = result.get("arguments", {})
        if not isinstance(arguments, Mapping):
            raise PolarsIoConfigError("Database input 'arguments' must be an object.")
        unknown = set(arguments) - {"batch_size"}
        if unknown:
            raise PolarsIoConfigError(
                f"Database input does not support arguments {sorted(unknown)}."
            )
        if "batch_size" in arguments and (
            isinstance(arguments["batch_size"], bool)
            or not isinstance(arguments["batch_size"], int)
            or arguments["batch_size"] <= 0
        ):
            raise PolarsIoConfigError("Database input 'batch_size' must be a positive integer.")
    else:
        _reject_inactive_fields(
            result,
            allowed=polars_common | {"records"},
            discriminant="input_type",
            value=input_type,
        )
        records = result.get("records")
        if records is None:
            gaps.append(
                IoCompletenessGap(
                    "records", "required", "Inline input requires 'records' as a list."
                )
            )
        elif not isinstance(records, list):
            raise PolarsIoConfigError("Inline input requires 'records' as a list.")
        elif not all(isinstance(record, Mapping) for record in records):
            raise PolarsIoConfigError("Inline input 'records' must contain objects.")

    if input_type != "database":
        assert mode is not None
        # A configured read is built through the scanner when the scanner accepts every
        # argument, so its arguments are judged by the callable that build calls; arguments
        # that are not an object are left to the mode's own check, which refuses them.
        arguments = result.get("arguments") or {}
        planned = mode == "read" and isinstance(arguments, Mapping)
        built = snapshot_input_plan(fmt, result)[0] if planned else mode
        owner, callable_name = input_callable_key(fmt, built)
        validate_arguments(fmt, owner, callable_name, arguments)
    return result, gaps


def validate_data_output_config(
    config: Mapping[str, Any], *, require_complete: bool = True
) -> dict[str, Any]:
    """Strictly validate one persisted canonical ``dataOutput`` config.

    Structural, branch, mode, and argument rules always raise. Destination
    locator presence is completeness: ``require_complete=False`` tolerates
    absent or empty locators, reported by :func:`data_output_completeness`.
    """
    result, gaps = _validated_data_output(config)
    if require_complete and gaps:
        raise PolarsIoConfigError(gaps[0].message)
    return result


def data_output_completeness(config: Mapping[str, Any]) -> list[IoCompletenessGap]:
    """Completeness gaps for a structurally valid Data Output config."""
    return _validated_data_output(config)[1]


def _validated_data_output(
    config: Mapping[str, Any],
) -> tuple[dict[str, Any], list[IoCompletenessGap]]:
    result = dict(config)
    gaps: list[IoCompletenessGap] = []
    output_type = result.get("output_type")
    if not isinstance(output_type, str) or output_type not in {
        "file",
        "database",
        "lakehouse",
        "databricks",
    }:
        raise PolarsIoConfigError(f"Unknown output_type {output_type!r}.")
    if output_type == "databricks":
        from haute._databricks_output import DATABRICKS_WRITE_MODES

        _reject_inactive_fields(
            result,
            allowed={"output_type", "http_path", "table", "write_mode", "arguments"}
            | _IO_UNIVERSAL_KEYS,
            discriminant="output_type",
            value=output_type,
        )
        for field in ("http_path", "table"):
            gap = _locator_gap(result, field, subject="Databricks output")
            if gap is not None:
                gaps.append(gap)
        write_mode = result.get("write_mode")
        if write_mode is not None and write_mode not in DATABRICKS_WRITE_MODES:
            raise PolarsIoConfigError(
                f"Databricks output 'write_mode' must be one of {list(DATABRICKS_WRITE_MODES)}."
            )
        arguments = result.get("arguments", {})
        if not isinstance(arguments, Mapping) or arguments:
            raise PolarsIoConfigError("Databricks output takes no arguments.")
        return result, gaps
    fmt = format_for_config(result)
    group = format_group(fmt)
    if output_type != group:
        raise PolarsIoConfigError(
            f"Format {fmt.name!r} belongs to group {group!r}, not output_type {output_type!r}."
        )
    if fmt.writer is None and fmt.sinker is None:
        raise PolarsIoConfigError(f"Format {fmt.name!r} has no output capability.")
    common = {"output_type", "format", "mode", "arguments"} | _IO_UNIVERSAL_KEYS
    if output_type == "database":
        _reject_inactive_fields(
            result,
            allowed=common | {"connection", "uri", "table"},
            discriminant="output_type",
            value=output_type,
        )
        locator = _database_locator_gap(result, subject="Database output")
        if locator is not None:
            gaps.append(locator)
        gap = _locator_gap(result, "table", subject="Database output")
        if gap is not None:
            gaps.append(gap)
    else:
        _reject_inactive_fields(
            result, allowed=common | {"path"}, discriminant="output_type", value=output_type
        )
        gap = _locator_gap(result, "path", subject=f"Format {fmt.name!r} output")
        if gap is not None:
            gaps.append(gap)
    mode = resolve_output_mode(fmt, result)
    owner, callable_name = output_callable_key(fmt, mode)
    validate_arguments(fmt, owner, callable_name, result.get("arguments") or {})
    return result, gaps


def format_for_config(config: Mapping[str, Any]) -> IoFormat:
    """Resolve the ``format`` key of a node config to a registry entry."""
    name = config.get("format")
    if not isinstance(name, str) or not name:
        raise PolarsIoConfigError(
            "Config requires a non-empty 'format'. Supported formats: "
            + ", ".join(sorted(FORMATS_BY_NAME))
        )
    fmt = FORMATS_BY_NAME.get(name)
    if fmt is None:
        raise PolarsIoConfigError(
            f"Unsupported format: {name!r}. Supported formats: "
            + ", ".join(sorted(FORMATS_BY_NAME))
        )
    return fmt


def is_databricks_output(config: Mapping[str, Any]) -> bool:
    """Whether a Data Output writes a Databricks table (it has no ``format``)."""
    return config.get("output_type") == "databricks"


def data_output_group(config: Mapping[str, Any]) -> str:
    """The editor group of a Data Output config, Databricks included."""
    if is_databricks_output(config):
        return "databricks"
    return format_group(format_for_config(config))


def input_callable_key(fmt: IoFormat, mode: InputMode) -> tuple[str, str]:
    name = fmt.scanner if mode == "scan" else fmt.reader
    if name is None:
        raise PolarsIoConfigError(
            f"Format {fmt.name!r} has no {'lazy scan' if mode == 'scan' else 'eager read'} "
            f"support in polars."
        )
    return ("polars", name)


def output_callable_key(fmt: IoFormat, mode: OutputMode) -> tuple[str, str]:
    if mode == "sink":
        if fmt.sinker is None:
            raise PolarsIoConfigError(f"Format {fmt.name!r} has no streaming sink in polars.")
        return ("LazyFrame", fmt.sinker)
    if fmt.writer is None:
        raise PolarsIoConfigError(f"Format {fmt.name!r} has no write support in polars.")
    return ("DataFrame", fmt.writer)


def resolve_input_mode(fmt: IoFormat, config: Mapping[str, Any]) -> InputMode:
    mode = config.get("mode")
    if mode in (None, ""):
        default: InputMode = "scan" if fmt.scanner is not None else "read"
        input_callable_key(fmt, default)  # a format with no read surface fails loudly
        return default
    if mode not in ("read", "scan"):
        raise PolarsIoConfigError(
            f"Input mode must be 'read' or 'scan', got {mode!r} (format {fmt.name!r})."
        )
    # Validate availability eagerly so a bad mode fails at config time.
    input_callable_key(fmt, mode)
    return cast(InputMode, mode)


def resolve_output_mode(fmt: IoFormat, config: Mapping[str, Any]) -> OutputMode:
    mode = config.get("mode")
    if mode in (None, ""):
        default: OutputMode = "sink" if fmt.sinker is not None else "write"
        output_callable_key(fmt, default)  # a read-only format fails loudly
        return default
    if mode not in ("write", "sink"):
        raise PolarsIoConfigError(
            f"Output mode must be 'write' or 'sink', got {mode!r} (format {fmt.name!r})."
        )
    output_callable_key(fmt, mode)
    return cast(OutputMode, mode)


def allowed_arguments(fmt: IoFormat, owner: str, callable_name: str) -> frozenset[str]:
    """Config-expressible argument names for one polars callable.

    Derived from the committed interface schema intersected with the installed
    polars' signature, minus the excluded classes: underscore-private
    plumbing, remote-IO arguments, object-valued arguments, execution-owned
    sink arguments, and the source/target arguments owned by the node's own
    fields.

    The intersection is what lets one committed schema serve the whole
    ``polars`` specifier. The exclusions below are subtractive, so an argument
    a newer polars introduces would otherwise be config-expressible without
    ever having been classified; and an argument a newer polars has dropped
    from the signature would otherwise stay on offer, resting on whatever
    deprecation shim happens to still accept it.
    """
    if not installed_provides_callable(owner, callable_name):
        # Keeps the curated config-error surface in front of the raw
        # AttributeError the schema layer raises. The capabilities catalogue
        # never reaches here — it stops offering the mode — so this is the
        # execution and validation path for a format configured before the
        # polars underneath it changed.
        raise PolarsIoConfigError(
            f"Format {fmt.name!r} needs polars.{callable_name}, which the installed "
            f"polars {pl.__version__} does not provide. This haute release cannot use "
            "that format on this polars."
        )
    names = set(supported_argument_names(owner, callable_name))
    names -= {n for n in names if n.startswith("_")}
    names -= REMOTE_IO_ARGUMENTS
    names -= _OBJECT_VALUED_ARGUMENTS
    names -= fmt.source_owned_args
    if callable_name.startswith("sink_"):
        names -= _SINK_EXECUTION_OWNED
    if callable_name == fmt.reader:
        names |= HAUTE_READ_ARGUMENTS.get(fmt.name, frozenset())
    return frozenset(names)


def validate_arguments(
    fmt: IoFormat,
    owner: str,
    callable_name: str,
    arguments: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate + decode a config ``arguments`` mapping for one callable.

    Unknown names fail loudly with the polars callable named; dtype-mapping
    arguments are decoded through the struct-capable codec.
    """
    if not isinstance(arguments, Mapping):
        raise PolarsIoConfigError("Config 'arguments' must be an object.")
    allowed = allowed_arguments(fmt, owner, callable_name)
    unknown = sorted(set(arguments) - allowed)
    if unknown:
        # Name the version boundary when that is what withdrew the argument;
        # "unknown argument" alone sends the reader hunting for a typo. Say
        # "signature", not "polars": a withdrawn name may still be accepted by
        # a deprecation shim, and haute declines to build on one.
        retired = sorted(retired_argument_names(owner, callable_name).intersection(unknown))
        because = (
            f" Argument(s) {retired} are no longer in the installed polars "
            f"{pl.__version__} signature for {owner}.{callable_name}; check the polars "
            "changelog for a replacement."
            if retired
            else ""
        )
        raise PolarsIoConfigError(
            f"Unknown or unsupported argument(s) {unknown} for polars.{callable_name} "
            f"(format {fmt.name!r}). Config-expressible arguments: {sorted(allowed)}.{because}"
        )
    decoded: dict[str, Any] = {}
    for name, value in arguments.items():
        if name in _DTYPE_MAPPING_ARGUMENTS and isinstance(value, Mapping):
            decoded[name] = parse_schema_mapping(value, argument=name)
        else:
            decoded[name] = value
    if fmt.name in _HEADED_FORMATS and callable_name in {fmt.reader, fmt.scanner}:
        _check_column_naming(fmt, decoded)
    return decoded


def _check_column_naming(fmt: IoFormat, arguments: Mapping[str, Any]) -> None:
    """Refuse a header-less input that leaves Polars to name its columns."""
    names = arguments.get("new_columns")
    if names is not None and (
        not isinstance(names, list)
        or not names
        or not all(isinstance(name, str) and name for name in names)
        or len(set(names)) != len(names)
    ):
        raise PolarsIoConfigError("new_columns must list each column's name once, in order.")
    if arguments.get("has_header") is not False or names is not None:
        return
    if fmt.name == "csv" and _declares_full_schema(arguments):
        return
    how = "with new_columns, or a full schema" if fmt.name == "csv" else "with new_columns"
    raise PolarsIoConfigError(
        f"A {fmt.label} file without a header must name every column, in order, {how}: "
        f"{_UNNAMED_COLUMNS_REASON}"
    )


def _check_csv_header(source: Any, arguments: Mapping[str, Any]) -> None:
    """Refuse CSV names that do not fit the file's first line, before Polars reads it.

    Reads only that line, with the configuration's dialect: a ``new_columns`` list
    must name every field, and a headed file's ``schema`` must name exactly its
    header's columns, which Polars 2 matches by name where Polars 1 renamed by
    position.
    """
    names = arguments.get("new_columns")
    schema = arguments.get("schema")
    has_header = arguments.get("has_header", True) is not False
    if names is None and (schema is None or not has_header):
        return
    dialect = {name: value for name, value in arguments.items() if name in _CSV_DIALECT_ARGUMENTS}
    first_line = _csv_first_line_names(source, has_header=has_header, dialect=dialect)
    if names is not None:
        if len(names) != len(first_line):
            raise PolarsIoConfigError(
                f"The file has {len(first_line)} columns and new_columns names {len(names)}: "
                "name every column, in order."
            )
        return
    if schema is None:
        return
    declared = list(schema)
    if sorted(declared) == sorted(first_line):
        return
    unknown = [name for name in declared if name not in first_line]
    unnamed = [name for name in first_line if name not in declared]
    raise PolarsIoConfigError(
        f"The schema names {unknown or 'no column'} the header does not have, and leaves "
        f"out {unnamed or 'no column'} it does: Polars 2 matches a CSV schema to the header "
        "by name. To rename columns use new_columns; to set some columns' types use "
        "schema_overrides."
    )


def _refuse_text_haute_cannot_read(
    fmt: IoFormat, config: Mapping[str, Any], arguments: Mapping[str, Any]
) -> None:
    """Refuse, in words, a text file the read would take wrongly or refuse in Polars' words.

    A CSV file the read decodes as UTF-8 that is saved in another encoding: read as
    UTF-8, a UTF-16 file gives columns named with null characters and a row the file
    does not hold, without a word, where a Latin-1 file is refused as invalid UTF-8
    (:func:`haute._input_files.text_encoding_refusal`). A read that names its
    ``encoding`` decodes the file itself. A JSON Lines file that starts with a
    byte-order mark, which Polars cannot read through
    (:func:`haute._input_files.refuse_json_lines_with_a_mark`). Each file a folder or a
    pattern names is judged by its first bytes.
    """
    from haute._input_files import refuse_json_lines_with_a_mark, refuse_text_in_another_encoding
    from haute._input_providers import named_source_files

    if fmt.name == "csv" and str(arguments.get("encoding", "utf8")) in {"utf8", "utf8-lossy"}:
        refuse = refuse_text_in_another_encoding
    elif fmt.name == "ndjson":
        refuse = refuse_json_lines_with_a_mark
    else:
        return
    path = config.get("path")
    if not isinstance(path, str) or not path:
        return
    for file in named_source_files(config, Path(path)):
        refuse(file)


# The bytes a non-UTF-8 CSV file is decoded in at a time for its header check.
_CSV_DECODE_CHUNK_BYTES = 1024 * 1024


def _csv_first_line_names(
    source: Any, *, has_header: bool, dialect: Mapping[str, Any]
) -> list[str]:
    """The column names Polars reads from a CSV file's first line, in its dialect.

    Polars reads the header alone, parsing no data row, so the read's row options
    never apply to the check. The scanner decodes only UTF-8; for another encoding
    the eager reader decodes the whole file in Python before it parses, so the check
    decodes the whole file the same way (a ``-lossy`` codec replacing what it cannot
    decode), a chunk at a time into one UTF-8 buffer: where a header ends depends on
    every quote before it, which no prefix proves. The buffer is the text the read
    itself decodes and then holds beside the file's bytes and its frame.
    """
    encoding = str(dialect.get("encoding", "utf8"))
    if encoding in {"utf8", "utf8-lossy"}:
        return (
            pl.scan_csv(source, has_header=has_header, infer_schema=False, **dialect)
            .collect_schema()
            .names()
        )
    codec, errors = (
        (encoding.removesuffix("-lossy"), "replace")
        if encoding.endswith("-lossy")
        else (encoding, "strict")
    )
    # The decoded text is one buffer: nothing to glob.
    as_utf8 = {**{k: v for k, v in dialect.items() if k != "glob"}, "encoding": "utf8"}
    decoder = codecs.getincrementaldecoder(codec)(errors=errors)
    text = io.BytesIO()
    with Path(source).open("rb") as handle:
        while chunk := handle.read(_CSV_DECODE_CHUNK_BYTES):
            text.write(decoder.decode(chunk).encode("utf-8"))
    text.write(decoder.decode(b"", final=True).encode("utf-8"))
    text.seek(0)
    return (
        pl.scan_csv(text, has_header=has_header, infer_schema=False, **as_utf8)
        .collect_schema()
        .names()
    )


def missing_engines(engines: tuple[str, ...]) -> list[str]:
    """Return the engine list when none of *engines* is importable (else [])."""
    if not engines:
        return []
    for module in engines:
        if importlib.util.find_spec(module) is not None:
            return []
    return list(engines)


def _engine_unavailable(
    fmt: IoFormat, operation: str, engines: tuple[str, ...], exc: ImportError
) -> PolarsIoConfigError:
    """A format's engine that failed to import, said by the module's name alone: the
    import's own message can hold the install's absolute paths, so it is logged, never
    said (every edge says a ``PolarsIoConfigError``, ``haute._failure_answers``)."""
    logger.warning("io_engine_import_failed", format=fmt.name, operation=operation, error=str(exc))
    module = repr(exc.name) if exc.name else "a module it needs"
    return PolarsIoConfigError(
        f"Format {fmt.name!r} needs an engine package to {operation} that this haute install "
        f"cannot import ({module}): install one of {list(engines)}."
    )


def _require_engines(fmt: IoFormat, engines: tuple[str, ...], *, operation: str) -> None:
    absent = missing_engines(engines)
    if absent:
        raise PolarsIoConfigError(
            f"Format {fmt.name!r} needs an engine package to {operation}: install one of "
            f"{absent}. This haute install has none of them."
        )


def _is_bounded_profile(profile: ExecutionProfile | str | None) -> bool:
    return is_bounded_execution_profile(profile)


def _resolve_input_source(fmt: IoFormat, config: Mapping[str, Any]) -> tuple[Any, ...]:
    """Leading positional argument(s) for the input callable, from node fields."""
    from haute._io import _validate_source_path

    if fmt.source_kind == "path":
        path = config.get("path")
        if not isinstance(path, str) or not path.strip():
            raise PolarsIoConfigError(f"Format {fmt.name!r} requires a non-empty 'path'.")
        return (_validate_source_path(path),)
    if fmt.source_kind == "database":
        query = config.get("query")
        uri = config.get("uri")
        if not isinstance(query, str) or not query.strip():
            raise PolarsIoConfigError("Database input requires a non-empty 'query'.")
        if not isinstance(uri, str) or not uri.strip():
            raise PolarsIoConfigError("Database input requires a non-empty 'uri'.")
        return (query, uri)
    # inline records
    records = config.get("records")
    if not isinstance(records, list):
        raise PolarsIoConfigError("Inline-records input requires 'records' as a list of objects.")
    return (records,)


def read_polars_input(
    config: Mapping[str, Any],
    *,
    profile: ExecutionProfile | str | None = None,
) -> pl.LazyFrame:
    """Execute the polars input invocation a dataInput config describes.

    Returns a LazyFrame (eager reads are wrapped ``.lazy()``). Struct/array
    values flow through untouched — no dtype guards, by ruling.
    """
    fmt = format_for_config(config)
    mode = resolve_input_mode(fmt, config)
    owner, callable_name = input_callable_key(fmt, mode)
    arguments = validate_arguments(fmt, owner, callable_name, config.get("arguments") or {})

    if _is_bounded_profile(profile):
        if mode == "read" and not (fmt.source_kind == "inline"):
            if fmt.scanner is not None:
                raise BoundedMemoryUnsupportedError(
                    f"Format {fmt.name!r} was configured with eager mode 'read', which "
                    "bounded-memory execution profiles refuse. Use mode 'scan'.",
                    format=fmt.name,
                    profile=str(profile),
                )
            if not fmt.bounded_read:
                raise BoundedMemoryUnsupportedError(
                    f"Format {fmt.name!r} requires eager parsing and is not supported "
                    "for bounded-memory execution profiles. Cache it to parquet first.",
                    format=fmt.name,
                    profile=str(profile),
                )
        if fmt.needs_schema_when_bounded and not _declares_full_schema(arguments):
            raise BoundedMemoryUnsupportedError(
                f"Format {fmt.name!r} requires a full declared 'schema' argument for "
                "bounded-memory execution profiles (schema inference reads the data).",
                format=fmt.name,
                profile=str(profile),
            )

    return _invoke_polars_input(fmt, callable_name, config, arguments)


def _input_callable(callable_name: str) -> Callable[..., Any]:
    """The function that reads with Polars' *callable_name*: Haute's own read of a JSON
    file (:func:`haute._io.read_json_table`), whose refusal names the file and the fault."""
    if callable_name == "read_json":
        from haute._io import read_json_table

        return read_json_table
    return cast(Callable[..., Any], getattr(pl, callable_name))


def _invoke_polars_input(
    fmt: IoFormat,
    callable_name: str,
    config: Mapping[str, Any],
    arguments: Mapping[str, Any],
) -> pl.LazyFrame:
    """Invoke one validated polars input callable and normalise its result."""
    _require_engines(fmt, fmt.read_engines, operation="read")

    source_args = _resolve_input_source(fmt, config)
    haute_owned = (
        HAUTE_READ_ARGUMENTS.get(fmt.name, frozenset())
        if callable_name == fmt.reader
        else frozenset()
    )
    polars_arguments = {name: value for name, value in arguments.items() if name not in haute_owned}
    _refuse_text_haute_cannot_read(fmt, config, polars_arguments)
    if fmt.name == "csv":
        _check_csv_header(source_args[0], polars_arguments)
    fn = _input_callable(callable_name)
    try:
        result = fn(*source_args, **polars_arguments)
    except (ImportError, ModuleNotFoundError) as exc:
        raise _engine_unavailable(fmt, "read", fmt.read_engines, exc) from exc

    if isinstance(result, pl.DataFrame) and "new_columns" in haute_owned:
        names = arguments.get("new_columns")
        if names is not None:
            if result.width != len(names):
                raise PolarsIoConfigError(
                    f"The {fmt.label} sheet has {result.width} columns and new_columns names "
                    f"{len(names)}: name every column, in order."
                )
            result = result.rename(dict(zip(result.columns, names, strict=True)))
    if isinstance(result, pl.LazyFrame):
        return result
    if isinstance(result, pl.DataFrame):
        return result.lazy()
    raise PolarsIoConfigError(
        f"polars.{callable_name} returned {type(result).__name__}, not a table; "
        f"format {fmt.name!r} config does not describe a single-table input."
    )


# A scanner can accept an argument *name* the reader accepts while admitting
# fewer values for it: ``scan_csv`` decodes only UTF-8, ``read_csv`` any codec.
# Preferring the scanner on names alone planned a scan that then failed raw.
_SCANNER_VALUE_DOMAINS: Mapping[str, Mapping[str, frozenset[str]]] = {
    "csv": {"encoding": frozenset({"utf8", "utf8-lossy"})},
}


def scanner_rejected_arguments(fmt: IoFormat, config: Mapping[str, Any]) -> list[str]:
    """Configured argument names the format's scanner does not accept.

    An argument is rejected when the scanner's argument surface lacks its name
    or its value lies outside the scanner's value domain. This is the one
    check of whether a configuration only the eager reader supports; *fmt*
    must have a scanner.
    """
    owner, scanner_name = input_callable_key(fmt, "scan")
    allowed = allowed_arguments(fmt, owner, scanner_name)
    domains = _SCANNER_VALUE_DOMAINS.get(fmt.name, {})
    return sorted(
        name
        for name, value in (config.get("arguments") or {}).items()
        if name not in allowed or (name in domains and str(value) not in domains[name])
    )


def snapshot_input_plan(
    fmt: IoFormat,
    config: Mapping[str, Any],
) -> tuple[InputMode, Literal["bounded", "admitted_eager", "unsupported"], str | None]:
    """Effective mode, build class, and warning code for one snapshot build.

    A configured eager ``read`` is built through the scanner whenever the
    format has one and every configured argument is scanner-accepted by name
    and by value; only a genuinely reader-only argument keeps the eager read
    (and its
    ``admitted_eager`` class, which the hard-capped worker then contains).
    """
    base = _snapshot_build(fmt)
    if base == "unsupported":
        return resolve_input_mode(fmt, config), base, None
    mode = resolve_input_mode(fmt, config)
    if mode == "read" and fmt.scanner is not None:
        if not scanner_rejected_arguments(fmt, config):
            return "scan", "bounded", "eager_read_mode_scanned"
        return "read", "admitted_eager", None
    return mode, base, None


def read_polars_input_for_snapshot(
    config: Mapping[str, Any],
) -> tuple[pl.LazyFrame, str | None]:
    """Build-only read: inspect the source completely, never sample.

    Returns the frame and the plan's warning code. Unlike
    :func:`read_polars_input` this never applies the bounded-profile refusals:
    a snapshot build is contained by its own hard memory cap, and a format
    needing a declared schema in bounded profiles is inferred from the whole
    file (``infer_schema_length=None``) when the config declares none, so a
    late row cannot be mis-typed by sample-limited inference.
    """
    fmt = format_for_config(config)
    mode, _build_class, warning_code = snapshot_input_plan(fmt, config)
    owner, callable_name = input_callable_key(fmt, mode)
    arguments = dict(validate_arguments(fmt, owner, callable_name, config.get("arguments") or {}))
    if fmt.needs_schema_when_bounded and not _declares_full_schema(arguments):
        arguments["infer_schema_length"] = None
    return _invoke_polars_input(fmt, callable_name, config, arguments), warning_code


# The arguments that choose which files a Parquet source names: the only ones a read of
# the files' own schema passes on.
_PARQUET_FILE_SELECTION_ARGUMENTS = frozenset(
    {"glob", "hidden_file_prefix", "storage_options", "credential_provider"}
)


def parquet_source_map_columns(source: str, arguments: Mapping[str, Any]) -> list[str]:
    """The columns of the Parquet files *source* names that hold a map, by their own schema.

    Polars' Parquet reader keeps only the last value of a key a map repeats, and so
    does a ``schema`` argument naming the map a list of key-value structs, which would
    hide it. The files' schema is therefore read with only the arguments that choose
    the files. It comes from a footer, so no row is read.
    """
    selection = {
        name: value
        for name, value in arguments.items()
        if name in _PARQUET_FILE_SELECTION_ARGUMENTS
    }
    return map_column_names(pl.scan_parquet(source, **selection).collect_schema())


def refuse_direct_map_columns(config: Mapping[str, Any], *, label: str) -> None:
    """Refuse a direct Parquet scan (*config*, anchored) whose files hold a map column.

    A direct scan would change the data without a word, whatever schema the
    configuration declares; a snapshot build reads such a file through pyarrow
    instead (``haute._map_columns``). *label* is the path as configured.
    """
    fmt = format_for_config(config)
    maps = parquet_source_map_columns(
        _resolve_input_source(fmt, config)[0], config.get("arguments") or {}
    )
    if maps:
        raise PolarsIoConfigError(
            f"The Parquet file {label!r} has map column(s) {maps}, which a direct scan would "
            "read keeping only the last value of a repeated key. Give the Data Input mode "
            '"read" in the pipeline file: Haute then copies the file into a snapshot through '
            "pyarrow, which keeps every entry, each map a list of key-value structs."
        )


# A Parquet file with a map column is snapshotted through pyarrow, which applies
# these arguments itself.
_PARQUET_MAP_READ_ARGUMENTS = frozenset({"columns", "n_rows"})
# Arguments that change only how fast Polars reads one file, not what it returns.
_PARQUET_MAP_READ_NEUTRAL_ARGUMENTS = frozenset(
    {"cache", "glob", "low_memory", "memory_map", "parallel", "use_pyarrow", "use_statistics"}
)


def _parquet_map_read_columns(path: Path, requested: Any) -> list[str] | None:
    """The configured ``columns`` as the file's column names, in the order given."""
    if requested is None:
        return None
    if isinstance(requested, str) or not isinstance(requested, list | tuple):
        raise PolarsIoConfigError("columns must list column names or positions.")
    names = list(pl.read_parquet_schema(path))
    resolved: list[str] = []
    for item in requested:
        if isinstance(item, int) and not isinstance(item, bool):
            if not 0 <= item < len(names):
                raise PolarsIoConfigError(
                    f"columns position {item} is outside the file's {len(names)} columns."
                )
            resolved.append(names[item])
        elif isinstance(item, str):
            if item not in names:
                raise PolarsIoConfigError(f"columns names {item!r}, which the file does not have.")
            resolved.append(item)
        else:
            raise PolarsIoConfigError("columns must list column names or positions.")
    if len(set(resolved)) != len(resolved):
        raise PolarsIoConfigError("columns names a column more than once.")
    return resolved


def read_parquet_map_entries_for_snapshot(
    config: Mapping[str, Any],
) -> Iterator[pa.Table] | None:
    """A Parquet file input's rows through pyarrow when the file holds a map column.

    Returns ``None`` for any other input, which a snapshot build reads with
    :func:`read_polars_input_for_snapshot`. pyarrow keeps every entry of a map
    that repeats a key, where Polars' Parquet reader keeps the last, and reads
    one row group at a time (``haute._map_columns``). It applies ``columns`` and
    ``n_rows`` itself; any other argument that changes the rows is refused by
    name, since this read cannot apply it. A source of several files (a folder or
    a glob) holding a map is refused: pyarrow reads one file at a time, without
    the hive partitioning and file expansion Polars applies to such a source.
    """
    fmt = format_for_config(config)
    if fmt.name != "parquet":
        return None
    source = _resolve_input_source(fmt, config)[0]
    path = Path(source)
    if not path.is_file():
        maps = parquet_source_map_columns(source, config.get("arguments") or {})
        if maps:
            from haute._failure_answers import display_file

            raise PolarsIoConfigError(
                f"The Parquet source {display_file(config['path'])!r} names several files and "
                "has map "
                f"column(s) {maps}. Polars reads a map keeping only the last value of a "
                "repeated key, and Haute keeps every entry only when it reads one file "
                "through pyarrow: give each file its own Data Input, or write the files with "
                "each map a list of key-value structs."
            )
        return None
    if not parquet_map_column_names(path):
        return None
    mode, _build_class, _warning_code = snapshot_input_plan(fmt, config)
    owner, callable_name = input_callable_key(fmt, mode)
    arguments = validate_arguments(fmt, owner, callable_name, config.get("arguments") or {})
    refused = sorted(
        name
        for name, value in arguments.items()
        if name not in _PARQUET_MAP_READ_ARGUMENTS | _PARQUET_MAP_READ_NEUTRAL_ARGUMENTS
        and value is not None
        and value is not False
    )
    if refused:
        from haute._failure_answers import display_file

        raise PolarsIoConfigError(
            f"The Parquet file {display_file(config['path'])!r} has a map column, so Haute "
            "reads it through "
            "pyarrow to keep every entry, and that read applies only columns and n_rows: "
            f"remove {refused}, or do their work in a later node."
        )
    n_rows = arguments.get("n_rows")
    if n_rows is not None and (
        not isinstance(n_rows, int) or isinstance(n_rows, bool) or n_rows < 0
    ):
        raise PolarsIoConfigError("n_rows must be a whole number of rows, 0 or more.")
    return iter_parquet_map_entries(
        path,
        columns=_parquet_map_read_columns(path, arguments.get("columns")),
        n_rows=n_rows,
    )


# Rows a schema-only resolution reads to infer column types when an input has
# no snapshot yet. A snapshot build inspects the whole file; this tier never does.
INFERRED_SCHEMA_ROWS = 10_000


def scan_polars_input_for_schema(config: Mapping[str, Any]) -> tuple[pl.LazyFrame, int | None]:
    """Open a file input's scanner for schema resolution, with bounded type inference.

    The caller has established that the format has a scanner and that
    :func:`scanner_rejected_arguments` is empty. Returns the uncollected scan
    and the ``infer_schema_length`` it passed: the configured value capped at
    :data:`INFERRED_SCHEMA_ROWS` (the cap when unset or ``None``), or ``None``
    when no type inference runs because the scanner reads file metadata or
    the configuration declares a full ``schema`` or ``infer_schema: false``.
    """
    fmt = format_for_config(config)
    owner, scanner_name = input_callable_key(fmt, "scan")
    arguments = dict(validate_arguments(fmt, owner, scanner_name, config.get("arguments") or {}))
    inference_rows: int | None = None
    if (
        "infer_schema_length" in allowed_arguments(fmt, owner, scanner_name)
        and not _declares_full_schema(arguments)
        and arguments.get("infer_schema") is not False
    ):
        configured = arguments.get("infer_schema_length")
        inference_rows = (
            INFERRED_SCHEMA_ROWS
            if configured is None
            or (isinstance(configured, int) and configured > INFERRED_SCHEMA_ROWS)
            else configured
        )
        arguments["infer_schema_length"] = inference_rows
    return _invoke_polars_input(fmt, scanner_name, config, arguments), inference_rows


def _resolve_output_target(fmt: IoFormat, config: Mapping[str, Any]) -> dict[str, Any]:
    """Target fields for an output invocation (validated, not resolved to disk)."""
    if fmt.source_kind == "database":
        from haute._database_io import resolve_connection_uri

        table = config.get("table")
        if not isinstance(table, str) or not table.strip():
            raise PolarsIoConfigError("Database output requires a non-empty 'table'.")
        return {"table": table, "uri": resolve_connection_uri(config)}
    path = config.get("path")
    if not isinstance(path, str) or not path.strip():
        raise PolarsIoConfigError(f"Format {fmt.name!r} requires a non-empty output 'path'.")
    return {"path": path}


def _sliced_sink_taken(
    lf: pl.LazyFrame,
    *,
    callable_name: str,
    arguments: Mapping[str, Any],
    resolved_path: Any,
    recipe: WriteRecipe | None,
    execution_context: ExecutionContext | None,
    node_id: str | None,
) -> bool:
    """Write a Parquet sink a slice at a time, or say why it was not.

    The native sink's peak grows with the input; the chunked writer's does not.
    The seam is here rather than at the caller because this function validates
    the user's own ``arguments`` against ``sink_parquet`` and forwards them,
    and the chunked writer is pyarrow's, which takes different names and
    different values for the same ideas. Rather than translate them and risk
    quietly writing a different file than the user asked for, the bounded path
    is taken only when there are none to translate; anything else keeps today's
    write and records that as the reason. Which arguments are worth translating
    should be decided by seeing which ones are actually used.
    """
    from pathlib import Path

    from haute._chunked_writes import write_file

    def record(strategy: str, reason: str | None, slices: int | None) -> None:
        if execution_context is not None:
            execution_context.record_data_output_write(
                strategy=strategy, native_reason=reason, input_slices=slices
            )

    if callable_name != "sink_parquet":
        record("native", "output_format_not_sliceable", None)
        return False
    if arguments:
        # Name them. Which arguments are worth translating is a question about
        # which ones people actually set, and a bare reason gives whoever asks
        # it nothing to count.
        named = ",".join(sorted(str(name) for name in arguments))
        record("native", f"output_arguments_not_translatable:{named}", None)
        return False
    written = write_file(
        Path(resolved_path),
        lf,
        recipe=recipe,
        execution_context=execution_context,
        node_id=node_id,
        # The executor already writes to a staging generation it renames or
        # discards, so a second temporary would leave a sibling it never sweeps.
        atomic=False,
    )
    record(written.strategy, written.native_reason, written.input_slices)
    return True


# Formats whose files are written as, or read back through, Arrow: pyarrow cannot
# hold a 128-bit integer, so a Data Output refuses one in them by name.
_ARROW_WRITTEN_FORMATS = frozenset({"parquet", "delta"})


def write_polars_output(
    lf: pl.LazyFrame,
    config: Mapping[str, Any],
    *,
    resolved_path: Any = None,
    profile: ExecutionProfile | str = ExecutionProfile.LAZY_SINK,
    recipe: WriteRecipe | None = None,
    execution_context: ExecutionContext | None = None,
    node_id: str | None = None,
    base_dir: Any = None,
) -> int | None:
    """Execute the polars output invocation a dataOutput config describes.

    *resolved_path* is the filesystem target the caller resolved (sink-path
    discipline lives with the executor); database outputs ignore it, and take a
    relative SQLite address from *base_dir*, the pipeline file's folder, as a
    Data Input reads one. Returns
    a row count when the write path reports one (eager writes, database),
    else ``None`` (streaming sinks — the caller may re-scan).

    Eager write formats materialise through the profiled streaming-collect
    contract (typed bounded-memory error, never a silent broad collect).
    """
    from haute._polars_utils import streaming_collect

    if is_databricks_output(config):
        from haute._databricks_output import write_databricks_output

        return write_databricks_output(
            lf,
            config,
            recipe=recipe,
            execution_context=execution_context,
            node_id=node_id,
        )

    fmt = format_for_config(config)
    mode = resolve_output_mode(fmt, config)
    owner, callable_name = output_callable_key(fmt, mode)
    arguments = validate_arguments(fmt, owner, callable_name, config.get("arguments") or {})
    target = _resolve_output_target(fmt, config)

    _require_engines(fmt, fmt.write_engines, operation="write")
    if fmt.name in _ARROW_WRITTEN_FORMATS:
        refuse_wide_integers(
            lf.collect_schema(), **({"node": node_id} if node_id is not None else {})
        )

    try:
        if fmt.source_kind == "database":
            from haute._database_io import anchored_sqlite_uri

            df = streaming_collect(lf)
            rows = df.write_database(
                target["table"],
                connection=anchored_sqlite_uri(target["uri"], base_dir),
                **arguments,
            )
            return int(rows) if isinstance(rows, int) else df.height

        if resolved_path is None:
            raise PolarsIoConfigError(
                f"Format {fmt.name!r} output requires a resolved filesystem path."
            )
        if mode == "sink":
            if _sliced_sink_taken(
                lf,
                callable_name=callable_name,
                arguments=arguments,
                resolved_path=resolved_path,
                recipe=recipe,
                execution_context=execution_context,
                node_id=node_id,
            ):
                return None
            getattr(lf, callable_name)(resolved_path, **arguments)
            return None
        df = streaming_collect(lf)
        getattr(df, callable_name)(resolved_path, **arguments)
        return df.height
    except (ImportError, ModuleNotFoundError) as exc:
        raise _engine_unavailable(fmt, "write", fmt.write_engines, exc) from exc


def anchor_config_source_path(config: Mapping[str, Any], base_dir: Any = None) -> dict[str, Any]:
    """Return *config* with a relative path-kind source anchored to *base_dir*.

    A relative ``path`` resolves by the one anchoring rule the engine applies
    (:func:`haute._path_resolution.resolve_node_input_path`): the project root
    first, then the pipeline dir *base_dir*, and neither may leave the runtime
    project root (:class:`RuntimePathOutsideProjectError` when both do).
    Non-path source kinds pass through unchanged.
    """
    from pathlib import Path

    from haute._path_resolution import (
        _normalise_path_text,
        resolve_node_input_path,
    )
    from haute._project_context import current_project

    result = dict(config)
    raw = result.get("path")
    if base_dir is not None and isinstance(raw, str) and raw.strip():
        if not Path(_normalise_path_text(raw)).is_absolute():
            # A pipeline dir outside the current project is its own root.
            pipeline_dir = Path(base_dir).resolve()
            root = current_project().root
            result["path"] = str(
                resolve_node_input_path(
                    raw,
                    pipeline_dir=pipeline_dir,
                    # not contained_path: chooses the root; an outside pipeline is its own
                    project_root=root if pipeline_dir.is_relative_to(root) else pipeline_dir,
                )
            )
    return result


def default_output_extension(fmt: IoFormat) -> str | None:
    """Advisory extension for a path-kind output target (None for table targets)."""
    if format_group(fmt) == "lakehouse":
        return None  # a table's folder, not a single file
    return fmt.extensions[0] if fmt.extensions else None


def _snapshot_build(fmt: IoFormat) -> Literal["bounded", "admitted_eager", "unsupported"]:
    if fmt.source_kind == "inline":
        return "bounded"
    if fmt.source_kind == "database":
        return "bounded"
    return "bounded" if fmt.bounded_read else "admitted_eager"


def registry_capabilities() -> dict[str, Any]:
    """Canonical, ordered I/O editor capabilities derived from the registry."""
    groups: dict[str, dict[str, Any]] = {
        "file": {
            "name": "file",
            "label": "File",
            "input_available": True,
            "output_available": True,
            "cache_modes": ["direct", "snapshot"],
            "input_fields": [{"name": "path", "label": "Path", "kind": "path", "required": True}],
            "output_fields": [
                {"name": "path", "label": "Filename or path", "kind": "path", "required": True}
            ],
            "formats": [],
        },
        "database": {
            "name": "database",
            "label": "Database",
            "input_available": True,
            "output_available": True,
            "cache_modes": ["snapshot"],
            "input_fields": [
                {
                    "name": "connection",
                    "label": "Connection environment reference",
                    "kind": "connection",
                    "required": False,
                },
                {"name": "uri", "label": "Credential-free URI", "kind": "text", "required": False},
                {"name": "query", "label": "Query", "kind": "query", "required": True},
            ],
            "output_fields": [
                {
                    "name": "connection",
                    "label": "Connection environment reference",
                    "kind": "connection",
                    "required": False,
                },
                {"name": "uri", "label": "Credential-free URI", "kind": "text", "required": False},
                {"name": "table", "label": "Table", "kind": "text", "required": True},
            ],
            "formats": [],
        },
        "lakehouse": {
            "name": "lakehouse",
            "label": "Lakehouse",
            "input_available": True,
            "output_available": True,
            "cache_modes": ["snapshot"],
            "input_fields": [
                {"name": "path", "label": "Table locator", "kind": "path", "required": True}
            ],
            "output_fields": [
                {"name": "path", "label": "Table locator", "kind": "path", "required": True}
            ],
            "formats": [],
        },
        "databricks": {
            "name": "databricks",
            "label": "Databricks",
            "input_available": True,
            "output_available": True,
            "cache_modes": ["snapshot"],
            "input_fields": [
                {
                    "name": "http_path",
                    "label": "SQL warehouse HTTP path",
                    "kind": "text",
                    "required": True,
                },
                {"name": "table", "label": "Table", "kind": "table", "required": True},
                {"name": "query", "label": "SELECT clause", "kind": "query", "required": False},
            ],
            "output_fields": [
                {
                    "name": "http_path",
                    "label": "SQL warehouse HTTP path",
                    "kind": "text",
                    "required": True,
                },
                {"name": "table", "label": "Table", "kind": "table", "required": True},
                {"name": "write_mode", "label": "Write mode", "kind": "text", "required": False},
            ],
            "formats": [],
        },
        "inline": {
            "name": "inline",
            "label": "Inline",
            "input_available": True,
            "output_available": False,
            "cache_modes": ["snapshot"],
            "input_fields": [
                {"name": "records", "label": "Records", "kind": "records", "required": True}
            ],
            "output_fields": [],
            "formats": [],
        },
    }
    for fmt in FORMATS:
        input_modes = ["scan"] if fmt.scanner else (["read"] if fmt.reader else [])
        output_modes = [
            mode for mode, available in (("sink", fmt.sinker), ("write", fmt.writer)) if available
        ]
        if fmt.source_kind == "database":
            input_modes = []
            output_modes = ["write"] if fmt.writer is not None else []
        # An in-cap polars that has dropped or obscured one callable costs the
        # editor that one mode, not the whole catalogue. The condition is a CI
        # failure in its own right (the interface contract test asserts every
        # registry callable survives the installed polars), and configuring or
        # executing the format still fails loudly — this only keeps a broken
        # format from taking the other thirteen down with it.
        input_modes = [
            mode
            for mode in input_modes
            if installed_provides_callable(*input_callable_key(fmt, cast(InputMode, mode)))
        ]
        output_modes = [
            mode
            for mode in output_modes
            if installed_provides_callable(*output_callable_key(fmt, cast(OutputMode, mode)))
        ]
        input_arguments = {
            mode: sorted(allowed_arguments(fmt, *input_callable_key(fmt, cast(InputMode, mode))))
            for mode in input_modes
        }
        if fmt.source_kind == "database":
            input_arguments = {"snapshot": ["batch_size"]}
        output_arguments = {
            mode: sorted(allowed_arguments(fmt, *output_callable_key(fmt, cast(OutputMode, mode))))
            for mode in output_modes
        }
        input = {
            "modes": input_modes,
            "cache_mode": "direct" if fmt.name == "parquet" else "snapshot",
            "arguments": input_arguments,
            # Database Data Input is acquired by the bounded provider adapter
            # rather than Polars' eager read_database_uri callable. Its engine
            # requirements therefore belong to that adapter, not the Polars
            # format metadata.
            "engines_missing": (
                []
                if fmt.source_kind == "database"
                else (missing_engines(fmt.read_engines) if (fmt.reader or fmt.scanner) else [])
            ),
            "direct_bounded": fmt.bounded_read,
            "needs_schema_when_bounded": fmt.needs_schema_when_bounded,
            "source_is_folder": fmt.source_is_folder,
            "snapshot_build": _snapshot_build(fmt),
            "cached_read": _snapshot_build(fmt) != "unsupported",
        }
        output = None
        if output_modes:
            publication = "transactional" if format_group(fmt) == "lakehouse" else "atomic_file"
            if fmt.source_kind == "database":
                publication = "transactional"
            output = {
                "modes": output_modes,
                "arguments": output_arguments,
                "engines_missing": missing_engines(fmt.write_engines),
                "native_sink": fmt.sinker is not None,
                "eager_writer": fmt.writer is not None,
                "publication": publication,
            }
        groups[format_group(fmt)]["formats"].append(
            {
                "name": fmt.name,
                "label": fmt.label,
                "group": format_group(fmt),
                "extensions": list(fmt.extensions),
                "unstable": fmt.unstable,
                "input": input,
                "output": output,
            }
        )
    return {"schema_version": 1, "groups": list(groups.values())}
