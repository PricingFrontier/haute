"""File I/O utilities: data source reading and external object loading."""

from __future__ import annotations

import functools
import io
import re as _re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import polars as pl

from haute._hashing import content_hash
from haute._input_files import load_json_file, refuse_text_in_another_encoding
from haute._logging import get_logger
from haute._map_columns import map_column_names
from haute._polars_utils import projected_or_carrier_columns
from haute._validation_error import HauteValidationError
from haute.errors import ParseError, SchemaMismatchError

logger = get_logger(component="io")


class SourceFormat(StrEnum):
    """Supported flat-file source formats."""

    CSV = "csv"
    JSON = "json"
    NDJSON = "jsonl"
    PARQUET = "parquet"


_SUPPORTED_SOURCE_SUFFIXES = (".csv", ".json", ".jsonl", ".ndjson", ".parquet")
_COMPRESSION_SUFFIXES = frozenset({".bz2", ".gz", ".xz", ".zst"})


class UnsupportedSourceFormatError(HauteValidationError):
    """A safe unsupported-source diagnostic containing no filesystem path."""

    supported_suffixes = _SUPPORTED_SOURCE_SUFFIXES

    def __init__(self, suffix: str) -> None:
        self.suffix = suffix
        observed = suffix or "(no extension)"
        super().__init__(
            f"Unsupported file type: {observed}. Supported file types: "
            + ", ".join(self.supported_suffixes)
        )


def _observed_source_suffix(path: str) -> str:
    suffixes = [suffix.lower() for suffix in Path(path).suffixes]
    if len(suffixes) >= 2 and suffixes[-1] in _COMPRESSION_SUFFIXES:
        return "".join(suffixes[-2:])
    return suffixes[-1] if suffixes else ""


def _validate_source_path(path: str | Path) -> str:
    path_string = str(path)
    if _re.match(r"[a-zA-Z][a-zA-Z0-9+\-.]*://", path_string):
        raise ValueError(f"Path '{path_string}' looks like a URL and is not allowed")
    if ".." in Path(path_string).parts:
        raise ValueError(f"Path '{path_string}' contains '..' and is not allowed")
    return path_string


def _source_format(path: str) -> SourceFormat:
    lower = path.lower()
    if lower.endswith(".csv"):
        return SourceFormat.CSV
    if lower.endswith(".json"):
        return SourceFormat.JSON
    if lower.endswith((".jsonl", ".ndjson")):
        return SourceFormat.NDJSON
    if lower.endswith(".parquet"):
        return SourceFormat.PARQUET

    suffix = _observed_source_suffix(path)
    logger.error("unsupported_file_type", path=path, suffix=suffix)
    raise UnsupportedSourceFormatError(suffix)


def _select_columns(
    lf: pl.LazyFrame,
    columns: tuple[str, ...] | None,
) -> pl.LazyFrame:
    schema_columns = lf.collect_schema().names()
    if columns is None:
        return lf
    requested = set(columns)
    missing = requested - set(schema_columns)
    if missing:
        raise SchemaMismatchError(
            "Source projection references columns missing from the source schema.",
            missing=sorted(missing),
            available=schema_columns,
        )
    return lf.select(projected_or_carrier_columns(schema_columns, requested))


_UTF8_BOM = b"\xef\xbb\xbf"


@dataclass(frozen=True, slots=True)
class Utf8DecodeFailure:
    """The first byte of a file that is not UTF-8, and where it is.

    The line and column count from one, the column in characters, so they point
    an editor at the byte.
    """

    byte: int
    line: int
    column: int

    def __str__(self) -> str:
        return f"byte 0x{self.byte:02X} at line {self.line}, column {self.column}"


def utf8_decode_failure(raw: bytes, exc: UnicodeDecodeError) -> Utf8DecodeFailure:
    """Locate the byte *exc* says *raw* cannot be decoded at."""
    line_start = raw.rfind(b"\n", 0, exc.start) + 1
    return Utf8DecodeFailure(
        byte=raw[exc.start],
        line=raw.count(b"\n", 0, exc.start) + 1,
        column=len(raw[line_start : exc.start].decode("utf-8")) + 1,
    )


def decode_user_source(raw: bytes, *, source_file: str | Path) -> str:
    """Decode a pipeline or submodel source's bytes as Python reads the file.

    The bytes are strict UTF-8 and a leading byte order mark is dropped, since
    ``ast.parse`` would read U+FEFF as a syntax error; newlines are translated
    as ``Path.read_text`` translates them. A byte that is not UTF-8 is a
    ``ParseError`` naming *source_file* and the byte, as Python itself refuses
    such a file: text decoded with replacement characters would be written over
    the author's bytes by the next save.
    """
    body = raw[len(_UTF8_BOM) :] if raw.startswith(_UTF8_BOM) else raw
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        failure = utf8_decode_failure(body, exc)
        raise ParseError(
            f"{source_file} is not valid UTF-8: {failure}. Save the file as UTF-8.",
            source_file=str(source_file),
            line=failure.line,
            column=failure.column,
        ) from exc
    return text.replace("\r\n", "\n").replace("\r", "\n")


def read_user_source(path: str | Path) -> tuple[bytes, str]:
    """Read a pipeline or submodel source once: its exact bytes and its text.

    Consumers that both present the text and authenticate the exact bytes (the
    recovery revision) derive both from this one read, so a concurrent external
    edit can never pair one read's content with another read's identity. The
    text is :func:`decode_user_source`'s.
    """
    raw = Path(path).read_bytes()
    return raw, decode_user_source(raw, source_file=path)


def read_user_text(path: str | Path) -> str:
    """Read a user-supplied text file other than a pipeline source, tolerating non-UTF-8 bytes.

    Invalid bytes are replaced instead of raising ``UnicodeDecodeError``, and a
    leading byte order mark is dropped. Pipeline and submodel sources are read
    strictly by :func:`read_user_source` instead.
    """
    raw = Path(path).read_bytes()
    with io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8-sig", errors="replace") as reader:
        return reader.read()


_OBJECT_CACHE_MAX_SIZE = 32


#: The strictness Haute's CSV reads pass explicitly: an empty file and a row with more
#: fields than the header fail loudly. Polars 2 leaves both arguments unset by default and
#: resolves them from the other arguments, so they are never left to it.
CSV_STRICTNESS: dict[str, Any] = {"raise_if_empty": True, "truncate_ragged_lines": False}


def read_json_table(source: str | Path, **arguments: Any) -> pl.DataFrame:
    """Polars' read of the JSON file *source*: the one way Haute reads a ``.json`` table.

    Polars refuses a file it cannot read in words that name no file or place ("Syntax at
    character 39", "Eof at character 0"). A file whose bytes are not JSON is then refused
    as a request file is (:func:`haute._json_shred._records.json_file_refusal`), so a Data
    Input, deploy's read of a request file's schema and a run say one thing of one file;
    JSON Polars cannot read as a table keeps Polars' words.
    """
    try:
        return pl.read_json(source, **arguments)
    except pl.exceptions.ComputeError:
        from haute._json_shred._records import json_file_refusal

        refusal = json_file_refusal(Path(source))
        if refusal is not None:
            raise refusal from None
        raise


def read_source(path: str | Path) -> pl.LazyFrame:
    """Read a data file into a LazyFrame, dispatching on its extension.

    * ``.csv`` maps to ``pl.scan_csv`` with :data:`CSV_STRICTNESS`, once a file in
      another encoding than UTF-8 is refused.
    * ``.jsonl`` and ``.ndjson`` map to ``pl.scan_ndjson``.
    * ``.parquet`` maps to ``pl.scan_parquet``; a file with a map column is refused.
    * ``.json`` maps to :func:`read_json_table`, an eager read made lazy.

    Plain JSON has no Polars scan, so a ``.json`` file is read whole, eagerly. Prefer
    NDJSON or Parquet for large files, where projection and row-limit pushdown matter.

    Raises:
        ValueError: If the path is a URL or contains ``..``, or its extension is not
            supported (``UnsupportedSourceFormatError``).
    """
    path_string = _validate_source_path(path)
    fmt = _source_format(path_string)

    if fmt == SourceFormat.JSON:
        return read_json_table(path_string).lazy()
    if fmt == SourceFormat.CSV:
        refuse_text_in_another_encoding(path_string)
        lf = pl.scan_csv(path_string, **CSV_STRICTNESS)
    elif fmt == SourceFormat.NDJSON:
        lf = pl.scan_ndjson(path_string)
    else:
        lf = pl.scan_parquet(path_string)
    # Resolved at the read, so a file Polars cannot read as a table (an empty CSV or JSON
    # Lines file) fails here rather than at the caller's first use of the frame.
    schema = lf.collect_schema()
    if fmt == SourceFormat.PARQUET and (maps := map_column_names(schema)):
        raise SchemaMismatchError(
            f"The Parquet file has map column(s) {maps}, which Polars reads "
            'keeping only the last value of a repeated key. A Data Input in mode "read" '
            "reads such a file with every entry; anywhere else, write the file with each map "
            "a list of key-value structs.",
            path=path_string,
        )
    return lf


#: The file types Load File loads; a model file is scored through Model Scoring.
EXTERNAL_FILE_TYPES: tuple[str, ...] = ("pickle", "json", "joblib")


@functools.lru_cache(maxsize=_OBJECT_CACHE_MAX_SIZE)
def _load_cached(
    path: str,
    digest: str,  # part of cache key, not used in body.
    file_type: str,
) -> object:
    """Memoised loader keyed on ``(path, digest, file_type)``."""
    return _load_external_object_uncached(path, file_type)


def load_external_object(path: str, file_type: str) -> object:
    """Load an external file (JSON, pickle, joblib) and return the object.

    Results are cached by ``(path, content_hash, file_type)`` so repeated calls
    skip disk parse/deserialisation cost. Pickle files are deserialized with a
    restricted unpickler.
    """
    from haute._sandbox import validate_project_path

    resolved = validate_project_path(path)
    digest = content_hash(resolved)
    return _load_cached(str(resolved), digest, file_type)


def _load_external_object_uncached(path: str, file_type: str) -> object:
    """Deserialize an external file from disk without caching."""
    if file_type == "json":
        return load_json_file(path)
    if file_type == "joblib":
        from haute._sandbox import safe_joblib_load

        return safe_joblib_load(path)
    if file_type == "pickle":
        from haute._sandbox import safe_unpickle

        return safe_unpickle(path)
    raise ValueError(unsupported_external_file_type(file_type))


def unsupported_external_file_type(file_type: object) -> str:
    """The message for a Load File naming a file type it cannot load."""
    return (
        f"Unsupported file_type: {file_type!r}. Load File loads "
        f"{', '.join(repr(supported) for supported in EXTERNAL_FILE_TYPES)} files."
    )
