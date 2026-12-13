"""Tests for haute._io — read_source, _select_columns and load_external_object."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import polars as pl
import pytest

from haute._api_input_schema import is_json_api_input_path
from haute._io import (
    UnsupportedSourceFormatError,
    _load_cached,
    _select_columns,
    load_external_object,
    read_source,
)
from haute.errors import InputFileError

# ---------------------------------------------------------------------------
# read_source
# ---------------------------------------------------------------------------


class TestReadSourceParquet:
    def test_reads_parquet_file(self, tmp_path: Path) -> None:
        path = tmp_path / "data.parquet"
        pl.DataFrame({"a": [1, 2, 3]}).write_parquet(str(path))
        lf = read_source(str(path))
        assert isinstance(lf, pl.LazyFrame)
        result = lf.collect()
        assert result["a"].to_list() == [1, 2, 3]


class TestReadSourceCSV:
    def test_reads_csv_file(self, tmp_path: Path) -> None:
        path = tmp_path / "data.csv"
        pl.DataFrame({"col": [4, 5]}).write_csv(str(path))
        result = read_source(str(path)).collect()
        assert result["col"].to_list() == [4, 5]


class TestReadSourceJSON:
    def test_reads_json_file(self, tmp_path: Path) -> None:
        path = tmp_path / "data.json"
        pl.DataFrame({"name": ["alice", "bob"]}).write_json(str(path))
        result = read_source(str(path)).collect()
        assert result["name"].to_list() == ["alice", "bob"]

    @pytest.mark.parametrize(
        "raw",
        [
            b'[{"quote_id": "q1",\n  "fixture_value": 10',
            b'[{"a": 1},]',
            b'[{"a": 1}] {"b": 2}',
            b"",
            b"\xef\xbb\xbf  \n",
            b'[{"a": "\xff"}]',
        ],
        ids=["cut-short", "trailing-comma", "trailing-content", "empty", "only-a-mark", "not-utf8"],
    )
    def test_bytes_that_are_not_json_are_refused_alike_by_every_reader(
        self, tmp_path: Path, raw: bytes
    ) -> None:
        """Polars' own words ("Syntax at character 39", "Eof at character 0") name no file:
        a read of the file as a table, by read_source or a Data Input, says what the
        request shredder says of it."""
        from haute._json_shred._records import _iter_records
        from haute._polars_io_registry import read_polars_input

        path = tmp_path / "quote.json"
        path.write_bytes(raw)
        with pytest.raises(InputFileError) as as_a_request:
            list(_iter_records(path))

        with pytest.raises(InputFileError) as by_read_source:
            read_source(str(path))
        with pytest.raises(InputFileError) as by_a_data_input:
            read_polars_input({"format": "json", "path": str(path)}).collect()

        said = str(as_a_request.value)
        assert said.startswith("quote.json ") or "/quote.json " in said
        assert str(by_read_source.value) == said
        assert str(by_a_data_input.value) == said

    @pytest.mark.parametrize("record_bound", [None, "8"], ids=["json", "a-record-past-the-bound"])
    def test_json_polars_cannot_read_as_a_table_keeps_polars_words(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record_bound: str | None
    ) -> None:
        """A record past the structured-input bound is no fault of the bytes either."""
        if record_bound is not None:
            monkeypatch.setenv("HAUTE_STRUCTURED_INPUT_MAX_RECORD_BYTES", record_bound)
        path = tmp_path / "odd.json"
        path.write_text('{"a": [1, {"b": 2}]}', encoding="utf-8")

        with pytest.raises(pl.exceptions.ComputeError, match="error deserializing"):
            read_source(str(path))

    @pytest.mark.meta
    def test_polars_reads_a_json_table_only_through_read_json_table(self) -> None:
        """A read that called Polars' JSON reader itself would refuse in Polars' words."""
        import ast

        from tests._source_files import REPO_ROOT, source_files

        callers = []
        for path in source_files(REPO_ROOT / "src" / "haute"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for function in ast.walk(tree):
                if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                    continue
                callers.extend(
                    f"{path.relative_to(REPO_ROOT).as_posix()}::{function.name}"
                    for call in ast.walk(function)
                    if isinstance(call, ast.Call) and ast.unparse(call.func) == "pl.read_json"
                )
        assert callers == ["src/haute/_io.py::read_json_table"]


class TestReadSourceJSONL:
    def test_reads_ndjson_file(self, tmp_path: Path) -> None:
        path = tmp_path / "data.jsonl"
        pl.DataFrame({"v": [10, 20]}).write_ndjson(str(path))
        result = read_source(str(path)).collect()
        assert result["v"].to_list() == [10, 20]

    def test_reads_ndjson_alias(self, tmp_path: Path) -> None:
        path = tmp_path / "data.ndjson"
        pl.DataFrame({"v": [10, 20]}).write_ndjson(str(path))
        result = read_source(str(path)).collect()
        assert result["v"].to_list() == [10, 20]

    @pytest.mark.parametrize("path", ["data.ndjson", "DATA.NDJSON"])
    def test_ndjson_alias_uses_json_api_input_codec(self, path: str) -> None:
        assert is_json_api_input_path(path) is True


class TestSelectColumns:
    """The source projection a Data Input's builder applies to its opened scan."""

    def test_parquet_projection_pushes_into_scan_plan(self, tmp_path: Path) -> None:
        path = tmp_path / "wide.parquet"
        pl.DataFrame({"a": [1], "b": [2], "c": [3]}).write_parquet(path)

        lf = _select_columns(pl.scan_parquet(path), ("a", "c"))

        assert lf.collect_schema().names() == ["a", "c"]
        assert "PROJECT 2/3 COLUMNS" in lf.explain()

    def test_empty_projection_retains_one_carrier_and_row_cardinality(
        self,
        tmp_path: Path,
    ) -> None:
        path = tmp_path / "wide.parquet"
        pl.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]}).write_parquet(path)

        lf = _select_columns(pl.scan_parquet(path), ())

        assert lf.collect_schema().names() == ["a"]
        assert "PROJECT 1/2 COLUMNS" in lf.explain()
        assert lf.select(pl.len().alias("row_count")).collect().item() == 3


class TestReadSourceCaseInsensitive:
    """Extension matching must be case-insensitive (consistent with codegen)."""

    def test_uppercase_csv(self, tmp_path: Path) -> None:
        path = tmp_path / "DATA.CSV"
        pl.DataFrame({"a": [1]}).write_csv(str(path))
        lf = read_source(str(path))
        assert isinstance(lf, pl.LazyFrame)
        assert lf.collect()["a"].to_list() == [1]

    def test_uppercase_json(self, tmp_path: Path) -> None:
        path = tmp_path / "DATA.JSON"
        pl.DataFrame({"a": [1]}).write_json(str(path))
        lf = read_source(str(path))
        assert isinstance(lf, pl.LazyFrame)
        assert lf.collect()["a"].to_list() == [1]

    def test_uppercase_jsonl(self, tmp_path: Path) -> None:
        path = tmp_path / "DATA.JSONL"
        pl.DataFrame({"a": [1]}).write_ndjson(str(path))
        lf = read_source(str(path))
        assert isinstance(lf, pl.LazyFrame)
        assert lf.collect()["a"].to_list() == [1]

    def test_uppercase_parquet(self, tmp_path: Path) -> None:
        path = tmp_path / "DATA.PARQUET"
        pl.DataFrame({"a": [1]}).write_parquet(str(path))
        lf = read_source(str(path))
        assert isinstance(lf, pl.LazyFrame)
        assert lf.collect()["a"].to_list() == [1]

    def test_mixed_case_json(self, tmp_path: Path) -> None:
        path = tmp_path / "data.Json"
        pl.DataFrame({"a": [1]}).write_json(str(path))
        lf = read_source(str(path))
        assert isinstance(lf, pl.LazyFrame)
        assert lf.collect()["a"].to_list() == [1]


class TestReadSourceErrors:
    def test_unsupported_extension_raises(self) -> None:
        with pytest.raises(ValueError, match="Unsupported file type: .xlsx"):
            read_source("/some/path/file.xlsx")

    def test_no_extension_raises(self) -> None:
        with pytest.raises(ValueError, match="Unsupported file type"):
            read_source("/some/path/noext")

    def test_unknown_extension_raises(self) -> None:
        with pytest.raises(ValueError, match="Unsupported file type: .txt"):
            read_source("data.txt")

    def test_compound_unsupported_extension_reports_the_compound_suffix(self) -> None:
        with pytest.raises(UnsupportedSourceFormatError) as exc:
            read_source("quotes.csv.gz")
        assert exc.value.suffix == ".csv.gz"
        assert ".csv.gz" in str(exc.value)


# ---------------------------------------------------------------------------
# load_external_object
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clear_cache():
    """Ensure the object cache is empty before and after each test."""
    _load_cached.cache_clear()
    yield
    _load_cached.cache_clear()


def _object_cache_size() -> int:
    return _load_cached.cache_info().currsize


class TestLoadExternalObjectJSON:
    @pytest.mark.usefixtures("_widen_sandbox_root")
    def test_loads_json_file(self, tmp_path: Path) -> None:
        path = tmp_path / "model.json"
        data = {"weights": [1, 2, 3]}
        path.write_text(json.dumps(data))
        result = load_external_object(str(path), "json")
        assert result == data

    @pytest.mark.usefixtures("_widen_sandbox_root")
    def test_a_json_file_that_is_not_utf8_is_refused_naming_the_file(self, tmp_path: Path) -> None:
        """IOL-05: its bytes are never replaced, so no loaded value holds a character the
        file did not."""
        path = tmp_path / "lookup.json"
        path.write_bytes('{"name": "Crème"}'.encode("latin-1"))

        # The sandbox fixture widens the project root, so the file is named from it.
        with pytest.raises(
            InputFileError,
            match=r"lookup\.json is not valid UTF-8: byte 0xE8 at line 1, column 13\. Save it",
        ):
            load_external_object(str(path), "json")

    @pytest.mark.usefixtures("_widen_sandbox_root")
    def test_a_utf8_json_file_with_text_beyond_ascii_loads_as_written(self, tmp_path: Path) -> None:
        path = tmp_path / "lookup.json"
        path.write_text('{"name": "Crème", "région": "Île-de-France"}', encoding="utf-8")

        assert load_external_object(str(path), "json") == {
            "name": "Crème",
            "région": "Île-de-France",
        }

    @pytest.mark.usefixtures("_widen_sandbox_root")
    def test_json_caching(self, tmp_path: Path) -> None:
        path = tmp_path / "model.json"
        path.write_text('{"x": 1}')
        r1 = load_external_object(str(path), "json")
        r2 = load_external_object(str(path), "json")
        assert r1 == r2
        # Cache should contain exactly one entry
        assert _object_cache_size() == 1


class TestLoadExternalObjectPickle:
    @pytest.mark.usefixtures("_widen_sandbox_root")
    def test_delegates_to_safe_unpickle(self, tmp_path: Path) -> None:
        path = tmp_path / "model.pkl"
        path.write_bytes(b"fake")
        sentinel = object()
        with patch("haute._sandbox.safe_unpickle", return_value=sentinel) as mock_unpickle:
            result = load_external_object(str(path), "pickle")
        mock_unpickle.assert_called_once_with(str(path))
        assert result is sentinel


class TestLoadExternalObjectJoblib:
    @pytest.mark.usefixtures("_widen_sandbox_root")
    def test_delegates_to_safe_joblib_load(self, tmp_path: Path) -> None:
        path = tmp_path / "model.joblib"
        path.write_bytes(b"fake")
        sentinel = object()
        with patch("haute._sandbox.safe_joblib_load", return_value=sentinel) as mock_load:
            result = load_external_object(str(path), "joblib")
        mock_load.assert_called_once_with(str(path))
        assert result is sentinel


class TestLoadExternalObjectHasNoModelFileType:
    @pytest.mark.usefixtures("_widen_sandbox_root")
    def test_a_catboost_file_type_is_unsupported(self, tmp_path: Path) -> None:
        """Model files are scored through Model Scoring; Load File refuses them."""
        path = tmp_path / "model.cbm"
        path.write_bytes(b"model")
        with pytest.raises(ValueError, match="Unsupported file_type: 'catboost'"):
            load_external_object(str(path), "catboost")


class TestObjectCacheBehavior:
    @pytest.mark.usefixtures("_widen_sandbox_root")
    def test_cache_invalidated_on_mtime_change(self, tmp_path: Path) -> None:
        """Modifying the file changes the mtime, causing a cache miss."""
        import os
        import time

        path = tmp_path / "data.json"
        path.write_text('{"v": 1}')
        r1 = load_external_object(str(path), "json")
        assert r1 == {"v": 1}

        # Ensure mtime changes (filesystem granularity)
        time.sleep(0.05)
        path.write_text('{"v": 2}')
        os.utime(str(path), None)  # force mtime update
        r2 = load_external_object(str(path), "json")
        assert r2 == {"v": 2}

    @pytest.mark.usefixtures("_widen_sandbox_root")
    def test_missing_file_uses_mtime_zero(self, tmp_path: Path) -> None:
        """When the file doesn't exist, mtime defaults to 0.0."""
        path = tmp_path / "missing.json"
        with pytest.raises(FileNotFoundError):
            load_external_object(str(path), "json")


class TestLoadExternalObjectUnsupportedType:
    @pytest.mark.usefixtures("_widen_sandbox_root")
    def test_unsupported_file_type_raises(self, tmp_path: Path) -> None:
        """Unsupported file_type raises ValueError."""
        path = tmp_path / "model.xyz"
        path.write_bytes(b"data")
        with pytest.raises(ValueError, match="Unsupported file_type"):
            load_external_object(str(path), "xyz")


class TestReadSourcePathTraversal:
    def test_path_traversal_blocked(self) -> None:
        """Paths containing '..' are rejected."""
        with pytest.raises(ValueError, match="not allowed"):
            read_source("/some/../etc/passwd.csv")

    def test_dotdot_in_middle_blocked(self) -> None:
        with pytest.raises(ValueError, match="not allowed"):
            read_source("/data/../secrets/file.parquet")


# ---------------------------------------------------------------------------
# Data source adaptors
# ---------------------------------------------------------------------------


class TestObjectCacheKey:
    """Cache keys are the path, its content and the file type."""

    @pytest.mark.usefixtures("_widen_sandbox_root")
    def test_same_key_is_cache_hit(self, tmp_path: Path) -> None:
        path = tmp_path / "model.json"
        path.write_text('{"v": 42}')
        r1 = load_external_object(str(path), "json")
        r2 = load_external_object(str(path), "json")
        assert r1 is r2  # exact same object from cache
        assert _object_cache_size() == 1
