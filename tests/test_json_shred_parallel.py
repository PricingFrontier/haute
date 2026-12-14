"""Parallel shred: byte-range splitting and serial-equivalence.

The parallel path exists only to go faster, so its contract is that it is
INDISTINGUISHABLE from the serial path — same rows, same order, same skip
accounting, same manifest, same failures. These tests force it on with tiny
thresholds (real files large enough to trigger it naturally would be far too
slow to keep in the suite) and compare the two paths directly.

The thresholds are read in the PARENT only — ranges are computed there and
passed to workers as arguments — so monkeypatching them reaches the whole
mechanism.
"""

from __future__ import annotations

import contextvars
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import msgspec
import polars as pl
import pytest

from haute._api_input_schema import ApiInputSchemaError
from haute._input_files import parse_json
from haute._json_shred import _inference, _records, _shred, _writer
from haute._json_shred._inference import (
    _assemble_inference_schema,
    _InferenceState,
    infer_v2_schema_from_data,
)
from haute._json_shred._records import (
    ShredSkipStats,
    _ChunkFailure,
    _iter_range_records,
    _jsonl_byte_ranges,
    _parallel_worker_count,
    _raise_worker_failure,
    _should_shred_in_parallel,
)
from haute._json_shred._shred import _assert_root_conservation, _EmittingTableSpec
from haute._json_shred._writer import (
    _ChunkResult,
    _merge_chunk_skip_stats,
    _raise_chunk_error,
    _shred_chunk,
)
from haute.errors import InputFileError
from tests._project import use_project

# The source passed with a worker failure that is not a JSON fault: it is never read.
_UNREAD_SOURCE = Path("source.jsonl")


def _write_jsonl(path: Path, records: list[Any]) -> Path:
    path.write_text(
        "\n".join(json.dumps(r) for r in records) + "\n",
        encoding="utf-8",
    )
    return path


def _force_parallel(monkeypatch: pytest.MonkeyPatch, chunk_bytes: int = 200) -> None:
    monkeypatch.setattr(_records, "_PARALLEL_MIN_BYTES", 1)
    monkeypatch.setattr(_records, "_PARALLEL_CHUNK_BYTES", chunk_bytes)


def _sample_records(n: int) -> list[dict[str, Any]]:
    """Nested, ragged records: root scalars, a nullable 1-1 object, a child
    array of varying length, and a scalar array — so the comparison covers
    ancestor distribution and child tables, not just flat columns."""
    out: list[dict[str, Any]] = []
    for i in range(n):
        out.append(
            {
                "id": i,
                "premium": i * 1.5,
                "addr": None if i % 3 == 0 else {"city": f"city{i}", "postcode": f"P{i}"},
                "claims": [{"amt": i * 10 + j} for j in range(i % 4)],
                "tags": [f"t{i}", "shared"],
            }
        )
    return out


def _large_inference_records() -> list[dict[str, Any]]:
    """Enough JSONL rows to cross the real shared-prefix boundary."""
    prefix = [
        {
            "id": i,
            "amount": i,
            "profile": {"name": f"driver-{i}"},
            "tags": ["base"],
        }
        for i in range(10_000)
    ]
    prefix[99]["prefix_only"] = True
    prefix[777]["profile"] = {"name": "typed", "active": False}
    tail = [
        {
            "id": 10_000 + i,
            "amount": 10_000.5 + i,
            "profile": {"name": f"late-{i}", "late_nested": {"code": i}},
            "tags": ["base", "late"],
            "events": [{"score": i}],
        }
        for i in range(201)
    ]
    return [*prefix, *tail]


def _full_walk_schema(records: list[dict[str, Any]]) -> dict[str, Any]:
    state = _InferenceState()
    for record in records:
        state.walk(record)
    return _assemble_inference_schema(state)


# ---------------------------------------------------------------------------
# Byte-range splitting
# ---------------------------------------------------------------------------


def test_byte_ranges_tile_the_file_exactly(tmp_path: Path) -> None:
    """Ranges must be contiguous, gapless and cover every byte — anything else
    silently loses or duplicates records."""
    p = _write_jsonl(tmp_path / "d.jsonl", _sample_records(200))
    size = p.stat().st_size
    ranges = _jsonl_byte_ranges(p, 256)

    assert len(ranges) > 1, "test data must actually split"
    assert ranges[0][0] == 0
    assert ranges[-1][1] == size
    for (_, prev_end), (next_start, _) in zip(ranges, ranges[1:]):
        assert prev_end == next_start
    assert all(start < end for start, end in ranges)


def test_byte_ranges_never_split_a_record(tmp_path: Path) -> None:
    """Every boundary must land immediately after a newline, so each range
    holds only whole lines."""
    p = _write_jsonl(tmp_path / "d.jsonl", _sample_records(200))
    raw = p.read_bytes()
    for start, _end in _jsonl_byte_ranges(p, 256)[1:]:
        assert raw[start - 1 : start] == b"\n"


def test_byte_ranges_read_back_every_record_in_order(tmp_path: Path) -> None:
    p = _write_jsonl(tmp_path / "d.jsonl", _sample_records(200))
    raw = p.read_bytes()
    seen = [
        json.loads(line)
        for start, end in _jsonl_byte_ranges(p, 256)
        for line in raw[start:end].splitlines()
        if line.strip()
    ]
    assert seen == _sample_records(200)


def test_byte_ranges_of_small_or_empty_file(tmp_path: Path) -> None:
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    assert _jsonl_byte_ranges(empty, 256) == []

    small = _write_jsonl(tmp_path / "small.jsonl", _sample_records(2))
    assert _jsonl_byte_ranges(small, 1 << 20) == [(0, small.stat().st_size)]


def test_byte_ranges_pin_chunk_progression_and_exact_size_boundary(tmp_path: Path) -> None:
    p = tmp_path / "uniform.jsonl"
    p.write_bytes(b"".join(msgspec.json.encode({"n": i}) + b"\n" for i in range(8)))
    assert p.stat().st_size == 64
    assert _jsonl_byte_ranges(p, 17) == [(0, 24), (24, 48), (48, 64)]
    assert _jsonl_byte_ranges(p, p.stat().st_size) == [(0, p.stat().st_size)]


@pytest.mark.parametrize("chunk_bytes", [0, -1])
def test_byte_ranges_reject_non_positive_chunk_sizes(tmp_path: Path, chunk_bytes: int) -> None:
    p = _write_jsonl(tmp_path / "data.jsonl", [{"n": 1}])
    with pytest.raises(ValueError, match="chunk_bytes must be positive"):
        _jsonl_byte_ranges(p, chunk_bytes)


def test_range_reader_stops_at_exact_and_partial_end_boundaries(tmp_path: Path) -> None:
    p = tmp_path / "range.jsonl"
    p.write_bytes(b"".join(msgspec.json.encode({"n": i}) + b"\n" for i in range(4)))
    assert list(_iter_range_records(p, 0, 16)) == [{"n": 0}, {"n": 1}]
    assert list(_iter_range_records(p, 0, 9)) == [{"n": 0}, {"n": 1}]


@pytest.mark.parametrize("record_limit", [64, 65, 65_536])
def test_range_reader_rejects_records_over_the_configured_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record_limit: int
) -> None:
    source = tmp_path / "oversized.jsonl"
    source.write_bytes(b'{"value":"' + b"x" * (record_limit - 12) + b'"}\n')
    assert source.stat().st_size == record_limit + 1
    monkeypatch.setenv("HAUTE_STRUCTURED_INPUT_MAX_RECORD_BYTES", str(record_limit))

    with pytest.raises(
        ApiInputSchemaError,
        match=f"JSONL record exceeds HAUTE_STRUCTURED_INPUT_MAX_RECORD_BYTES={record_limit}",
    ):
        list(_iter_range_records(source, 0, source.stat().st_size))


@pytest.mark.parametrize("record_limit", [64, 65])
def test_byte_range_boundary_rejects_oversized_partial_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record_limit: int
) -> None:
    source = tmp_path / "oversized.jsonl"
    source.write_bytes(b'{"value":"' + b"x" * 96 + b'"}\n')
    monkeypatch.setenv("HAUTE_STRUCTURED_INPUT_MAX_RECORD_BYTES", str(record_limit))

    with pytest.raises(
        ApiInputSchemaError,
        match=f"JSONL record exceeds HAUTE_STRUCTURED_INPUT_MAX_RECORD_BYTES={record_limit}",
    ):
        _jsonl_byte_ranges(source, 1)


@pytest.mark.parametrize("record_limit", [64, 65_536, 65_537])
def test_exact_limit_records_reconstruct_serial_iteration_across_ranges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record_limit: int
) -> None:
    source = tmp_path / "exact-limit.jsonl"
    record = b'{"value":"' + b"x" * (record_limit - 13) + b'"}\n'
    assert len(record) == record_limit
    source.write_bytes(record * 4)
    monkeypatch.setenv("HAUTE_STRUCTURED_INPUT_MAX_RECORD_BYTES", str(record_limit))

    serial = list(_records._iter_records(source))
    ranges = _jsonl_byte_ranges(source, record_limit + 1)
    parallel = [row for start, end in ranges for row in _iter_range_records(source, start, end)]

    assert len(ranges) > 1
    assert parallel == serial


def test_range_reader_does_not_request_a_line_for_an_empty_range(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Source:
        def __init__(self) -> None:
            self.readline_sizes: list[int] = []

        def __enter__(self) -> Source:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def seek(self, _offset: int) -> None:
            return None

        def readline(self, size: int) -> bytes:
            self.readline_sizes.append(size)
            return b'{"unexpected":true}\n'

    source = Source()
    path = SimpleNamespace(open=lambda _mode, **_kwargs: source)
    monkeypatch.setattr(_records, "_structured_input_record_limit", lambda: 64)

    assert list(_iter_range_records(path, 7, 7)) == []
    assert source.readline_sizes == []


@pytest.mark.parametrize(
    ("cpu_count", "chunk_count", "expected"),
    [(None, 20, 1), (1, 20, 1), (2, 20, 1), (8, 20, 7), (64, 3, 3), (64, 20, 8)],
)
def test_parallel_worker_count_respects_cpu_work_and_memory_caps(
    monkeypatch: pytest.MonkeyPatch,
    cpu_count: int | None,
    chunk_count: int,
    expected: int,
) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: cpu_count)
    assert _parallel_worker_count(chunk_count) == expected


def test_parallel_eligibility_pins_suffix_size_boundary_and_stat_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_records, "_PARALLEL_MIN_BYTES", 3)
    exact = tmp_path / "exact.JSONL"
    exact.write_bytes(b"123")
    below = tmp_path / "below.ndjson"
    below.write_bytes(b"12")
    wrong_suffix = tmp_path / "data.json"
    wrong_suffix.write_bytes(b"1234")

    assert _should_shred_in_parallel(exact) is True
    assert _should_shred_in_parallel(below) is False
    assert _should_shred_in_parallel(wrong_suffix) is False
    assert _should_shred_in_parallel(tmp_path / "missing.jsonl") is False


@pytest.mark.parametrize(
    ("backend", "expected"),
    [
        ("cgroup", True),
        ("windows_job", True),
        ("rlimit", False),
        (None, False),
    ],
)
def test_managed_parallel_shred_requires_descendant_wide_native_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    backend: str | None,
    expected: bool,
) -> None:

    source = tmp_path / "data.jsonl"
    source.write_bytes(b"{}\n")
    monkeypatch.setattr(_records, "_PARALLEL_MIN_BYTES", 1)
    monkeypatch.setattr(_records, "current_execution_context", lambda: object())
    monkeypatch.setattr(_records, "current_native_memory_backend", lambda: backend)

    assert _records._should_shred_in_parallel(source) is expected


def test_root_conservation_counts_emitted_and_skipped_rows() -> None:
    child = _EmittingTableSpec("child", (("items", True),), ())
    root = _EmittingTableSpec("root", (), ())
    stats = ShredSkipStats(skipped_rows_by_table={"root": 3})
    buffers = {"root": [{}, {}, {}]}

    _assert_root_conservation((child, root), buffers, stats, 6)
    with pytest.raises(RuntimeError, match=r"3 emitted \+ 3 skipped != 7 records"):
        _assert_root_conservation((child, root), buffers, stats, 7)
    with pytest.raises(RuntimeError, match=r"3 emitted \+ 3 skipped != 5 records"):
        _assert_root_conservation((child, root), buffers, stats, 5)


def test_chunk_skip_stats_are_summed_across_workers_and_labels() -> None:
    def result(records: int, rows: dict[str, int]) -> _ChunkResult:
        return _ChunkResult(0, 0, records, rows, {}, {})

    combined = _merge_chunk_skip_stats(
        [result(2, {"root": 3, "child": 5}), result(4, {"root": 3, "other": 7})]
    )

    assert combined.skipped_records == 6
    assert combined.skipped_rows_by_table == {"root": 6, "child": 5, "other": 7}


# ---------------------------------------------------------------------------
# Parallel inference — complete-schema equivalence
# ---------------------------------------------------------------------------


def test_complete_inference_reuses_unchanged_source_with_independent_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute._json_shred import _source_proof

    src = _write_jsonl(tmp_path / "reuse.jsonl", [{"id": 1}])
    revision = _source_proof._StrongFileRevision((1, 2), 10, 20, 30)
    monkeypatch.setattr(_source_proof, "_strong_file_revision", lambda _path: revision)
    infer_records = _inference._infer_records
    scans = 0

    def count_scan(*args: Any, **kwargs: Any) -> _InferenceState:
        nonlocal scans
        scans += 1
        return infer_records(*args, **kwargs)

    monkeypatch.setattr(_inference, "_infer_records", count_scan)
    first = infer_v2_schema_from_data(src)
    first["tables"][0]["columns"][0]["selected"] = False
    second = infer_v2_schema_from_data(src)

    assert scans == 1
    assert second["tables"][0]["columns"][0]["selected"] is True


def test_sampled_inference_never_reuses_or_populates_complete_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute._json_shred import _source_proof

    src = _write_jsonl(tmp_path / "sample-reuse.jsonl", [{"id": 1}, {"id": 2, "late": True}])
    revision = _source_proof._StrongFileRevision((1, 2), 10, 20, 30)
    monkeypatch.setattr(_source_proof, "_strong_file_revision", lambda _path: revision)
    infer_records = _inference._infer_records
    scans = 0

    def count_scan(*args: Any, **kwargs: Any) -> _InferenceState:
        nonlocal scans
        scans += 1
        return infer_records(*args, **kwargs)

    monkeypatch.setattr(_inference, "_infer_records", count_scan)
    sampled = infer_v2_schema_from_data(src, sample_size=1)
    complete = infer_v2_schema_from_data(src)

    assert infer_v2_schema_from_data(src, sample_size=1) == sampled
    assert infer_v2_schema_from_data(src) == complete
    assert len(sampled["tables"][0]["columns"]) == 1
    assert len(complete["tables"][0]["columns"]) == 2
    assert scans == 3


def test_complete_inference_detects_same_size_same_mtime_rewrite(tmp_path: Path) -> None:
    from haute._json_shred import _source_proof

    src = _write_jsonl(tmp_path / "rewritten.jsonl", [{"old": 1}])
    if _source_proof._strong_file_revision(src) is None:
        pytest.skip("filesystem does not provide a strong file revision")
    initial_stat = src.stat()
    first = infer_v2_schema_from_data(src)
    assert len(_inference._INFERENCE_CACHE) == 1

    _write_jsonl(src, [{"new": 2}])
    os.utime(src, ns=(initial_stat.st_atime_ns, initial_stat.st_mtime_ns))
    assert src.stat().st_size == initial_stat.st_size
    assert src.stat().st_mtime_ns == initial_stat.st_mtime_ns
    second = infer_v2_schema_from_data(src)

    assert first["tables"][0]["columns"][0]["name"] == "old"
    assert second["tables"][0]["columns"][0]["name"] == "new"


def test_parallel_inference_matches_serial_with_late_schema_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every range contributes to one deterministic, complete schema.

    The fields and widening below first occur well beyond an early head sample;
    equality of the entire payload also pins first-observation column ordering.
    """
    records: list[dict[str, Any]] = [
        {
            "id": i,
            "premium": i,
            "profile": {"name": f"driver-{i}"},
            "tags": ["base"],
        }
        for i in range(300)
    ]
    records[25]["first_null_only"] = None
    records[125]["late_flag"] = True
    records[190]["premium"] = 190.5
    records[250]["policy"] = {"events": [{"code": "renewal"}]}
    records[275]["second_null_only"] = None
    src = _write_jsonl(tmp_path / "late.jsonl", [*records, 42])
    serial = infer_v2_schema_from_data(src)
    _inference._INFERENCE_CACHE.clear()

    _force_parallel(monkeypatch, chunk_bytes=400)

    def reject_serial_dispatch(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("large JSONL inference unexpectedly used the serial iterator")

    monkeypatch.setattr(_records, "_iter_records_for_inference", reject_serial_dispatch)

    assert infer_v2_schema_from_data(src) == serial


def test_parallel_inference_matches_full_walk_after_the_shared_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real spawned workers retain all post-prefix schema evidence."""
    records = _large_inference_records()
    src = _write_jsonl(tmp_path / "large-late.jsonl", records)
    expected = _full_walk_schema(records)
    _force_parallel(monkeypatch, chunk_bytes=30_000)

    assert infer_v2_schema_from_data(src) == expected


def test_parallel_inference_walks_the_shared_prefix_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each range receives the same seed instead of rewalking its prefix."""
    records = [{"id": i, "kind": "stable"} for i in range(10_250)]
    src = _write_jsonl(tmp_path / "shared-prefix.jsonl", records)
    _force_parallel(monkeypatch, chunk_bytes=20_000)
    expected = _full_walk_schema(records)
    original_walk = _InferenceState.walk
    top_level_walks = 0

    def counting_walk(
        self: _InferenceState,
        value: Any,
        level: tuple[object, ...] = (),
        obj_prefix: tuple[str, ...] = (),
    ) -> None:
        nonlocal top_level_walks
        if level == () and obj_prefix == () and isinstance(value, dict):
            top_level_walks += 1
        original_walk(self, value, level, obj_prefix)

    class InlinePool:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def map(self, function: Any, tasks: Any) -> list[Any]:
            return [function(task) for task in tasks]

        def shutdown(self, **_kwargs: Any) -> None:
            pass

    monkeypatch.setattr(_InferenceState, "walk", counting_walk)
    monkeypatch.setattr("concurrent.futures.ProcessPoolExecutor", InlinePool)

    assert infer_v2_schema_from_data(src) == expected
    assert top_level_walks == 10_000


def _inline_inference_pool(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """Run inference tasks in this process, recording the byte range each receives."""
    dispatched: list[tuple[int, int]] = []

    class InlinePool:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def map(self, function: Any, tasks: Any) -> list[Any]:
            tasks = list(tasks)
            dispatched.extend((start, end) for _path, start, end, _index, _seed in tasks)
            return [function(task) for task in tasks]

        def shutdown(self, **_kwargs: Any) -> None:
            pass

    monkeypatch.setattr("concurrent.futures.ProcessPoolExecutor", InlinePool)
    return dispatched


def test_parallel_inference_ranges_start_where_the_shared_prefix_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No worker reads a line the prefix pass already walked (IO-R07)."""
    records: list[dict[str, Any]] = [{"id": i, "kind": "stable"} for i in range(10_250)]
    records[10_100]["late"] = 1.5
    lines = [(json.dumps(record) + "\n").encode() for record in records]
    # A blank and a non-object line inside the prefix are read past, not counted.
    lines[5:5] = [b"\n", b"42\n"]
    src = tmp_path / "prefix-offset.jsonl"
    src.write_bytes(b"".join(lines))
    _force_parallel(monkeypatch, chunk_bytes=20_000)
    dispatched = _inline_inference_pool(monkeypatch)

    assert infer_v2_schema_from_data(src) == _full_walk_schema(records)

    prefix_end = sum(len(line) for line in lines[:10_002])
    assert dispatched[0][0] == prefix_end
    assert dispatched[-1][1] == src.stat().st_size
    assert all(left[1] == right[0] for left, right in zip(dispatched, dispatched[1:]))


def test_parallel_inference_of_a_file_within_its_prefix_starts_no_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A multi-range file shorter than the prefix is inferred by the prefix alone (IO-R07)."""
    records = _sample_records(50)
    src = _write_jsonl(tmp_path / "short.jsonl", records)
    _force_parallel(monkeypatch, chunk_bytes=200)
    assert len(_records._jsonl_byte_ranges(src, 200)) > 1

    def reject_serial_dispatch(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("a multi-range JSONL file was inferred serially")

    def reject_pool(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("a file within the prefix started a worker pool")

    monkeypatch.setattr(_records, "_iter_records_for_inference", reject_serial_dispatch)
    monkeypatch.setattr("concurrent.futures.ProcessPoolExecutor", reject_pool)

    assert infer_v2_schema_from_data(src) == _full_walk_schema(records)


def test_fused_lines_skip_blanks_without_discarding_later_evidence() -> None:
    state = _inference._infer_jsonl_lines(
        [(0, b'{"id":1}\n'), (9, b" \t\r\n"), (13, b"null\n"), (18, b'{"late":"present"}\n')]
    )

    assert _assemble_inference_schema(state) == _full_walk_schema([{"id": 1}, {"late": "present"}])


def test_fused_range_skips_the_ordinary_parser_for_shared_prefix_shapes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Known JSONL rows are admitted by the seed before the fallback parser."""
    records = [{"id": i, "kind": "stable"} for i in range(10_000)]
    src = _write_jsonl(tmp_path / "fused-known.jsonl", records)
    prefix, seed, _prefix_end = _inference._learn_jsonl_prefix(src, src.stat().st_size)
    expected = _full_walk_schema(records)
    original_value = _records.parse_json
    parsed = 0

    def counting_value(raw: bytes) -> Any:
        nonlocal parsed
        parsed += 1
        return original_value(raw)

    monkeypatch.setattr(_records, "parse_json", counting_value)
    delta = _inference._infer_jsonl_range(src, 0, src.stat().st_size, seed=seed)
    prefix.merge(delta)

    assert parsed == 0
    assert _assemble_inference_schema(prefix) == expected


@pytest.mark.parametrize("sample_size", [1, 2])
def test_explicitly_sampled_inference_stays_serial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample_size: int
) -> None:
    """Parallel dispatch must never turn an explicit bound into a full scan."""
    src = _write_jsonl(tmp_path / "sampled.jsonl", _sample_records(50))
    _force_parallel(monkeypatch, chunk_bytes=100)

    def reject_range_scan(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("bounded inference unexpectedly partitioned the whole file")

    monkeypatch.setattr(_records, "_jsonl_byte_ranges", reject_range_scan)

    schema = infer_v2_schema_from_data(src, sample_size=sample_size)

    assert schema["tables"]


@pytest.mark.parametrize("sample_size", [0, -1])
def test_non_positive_sample_size_keeps_unbounded_parallel_inference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample_size: int
) -> None:
    src = _write_jsonl(tmp_path / "unbounded.jsonl", [{"id": 1}, {"id": 2}])
    state = _inference._InferenceState()
    state.walk({"id": 1})
    monkeypatch.setattr(_records, "_should_shred_in_parallel", lambda _path: True)
    monkeypatch.setattr(_records, "_jsonl_byte_ranges", lambda *_args: [(0, 1), (1, 2)])
    scans: list[Path] = []

    def scan(path: Path, _ranges: list[tuple[int, int]]) -> _InferenceState:
        scans.append(path)
        return state

    monkeypatch.setattr(_inference, "_infer_jsonl_in_parallel", scan)

    def reject_serial_dispatch(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("non-positive sample size unexpectedly bounded inference")

    monkeypatch.setattr(_records, "_iter_records_for_inference", reject_serial_dispatch)

    assert infer_v2_schema_from_data(src, sample_size=sample_size)["tables"]
    assert infer_v2_schema_from_data(src, sample_size=sample_size)["tables"]
    assert scans == [src]
    # The scan entry point independently interprets non-positive bounds.
    assert _inference._infer_v2_schema_uncached(src, sample_size=sample_size)["tables"]
    assert scans == [src, src]


def test_single_range_inference_stays_serial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _write_jsonl(tmp_path / "single-range.jsonl", [{"id": 1}])
    monkeypatch.setattr(_records, "_should_shred_in_parallel", lambda _path: True)
    monkeypatch.setattr(
        _records,
        "_jsonl_byte_ranges",
        lambda path, _chunk_bytes: [(0, path.stat().st_size)],
    )

    def reject_parallel_dispatch(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("one byte range unexpectedly started a process pool")

    monkeypatch.setattr(_inference, "_infer_jsonl_in_parallel", reject_parallel_dispatch)

    assert infer_v2_schema_from_data(src)["tables"]


def _scalar_table_type(payload: dict[str, Any], label: str) -> str:
    table = next(t for t in payload["tables"] if t["label"] == label)
    (column,) = table["columns"]
    return column["type"]


def test_merge_widens_scalar_array_types_across_chunk_states() -> None:
    """Deterministic pin of the merge's scalar-widening branch: an int array in
    one chunk and a float array in another must widen to float exactly as one
    serial walk would, and empty-array evidence (type-unknown ``None``) must
    neither poison a later concrete type nor be forgotten by a merge."""
    first = _InferenceState()
    first.walk({"tags": [1]})
    second = _InferenceState()
    second.walk({"tags": [2.5]})
    merged = _InferenceState()
    merged.merge(first)
    merged.merge(second)

    serial = _InferenceState()
    serial.walk({"tags": [1]})
    serial.walk({"tags": [2.5]})
    merged_payload = _assemble_inference_schema(merged)
    assert merged_payload == _assemble_inference_schema(serial)
    assert _scalar_table_type(merged_payload, "tags") == "float"

    empty_only = _InferenceState()
    empty_only.walk({"tags": []})
    concrete = _InferenceState()
    concrete.walk({"tags": [7]})
    empty_then_concrete = _InferenceState()
    empty_then_concrete.merge(empty_only)
    empty_then_concrete.merge(concrete)
    assert _scalar_table_type(_assemble_inference_schema(empty_then_concrete), "tags") == "int"

    concrete_then_empty = _InferenceState()
    concrete_then_empty.merge(concrete)
    concrete_then_empty.merge(empty_only)
    assert _scalar_table_type(_assemble_inference_schema(concrete_then_empty), "tags") == "int"


def test_parallel_inference_refuses_a_fault_in_the_shared_prefix_as_the_serial_reader_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fault the parent meets learning the prefix, before any range starts, is the file's
    refusal at its line and column, as the serial reader refuses it."""
    lines = [*(json.dumps({"id": i}) for i in range(5)), '{"id": 5,', '{"id": 6}']
    src = tmp_path / "prefix-fault.jsonl"
    src.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(InputFileError) as expected:
        list(_records._iter_records(src))
    _force_parallel(monkeypatch, chunk_bytes=20)

    def reject_serial_dispatch(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("large JSONL inference unexpectedly used the serial iterator")

    monkeypatch.setattr(_records, "_iter_records_for_inference", reject_serial_dispatch)
    with pytest.raises(InputFileError) as actual:
        infer_v2_schema_from_data(src)

    assert actual.value.message == expected.value.message
    assert (actual.value.line, actual.value.column) == (6, 10)


@pytest.mark.parametrize("tail", ["invalid-key", "malformed-json"])
def test_parallel_inference_preserves_post_prefix_error_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tail: str
) -> None:
    """Worker-side tails preserve the unfiltered walk/parser failure exactly."""
    prefix = [{"id": i} for i in range(10_000)]
    src = tmp_path / f"{tail}.jsonl"
    if tail == "invalid-key":
        records = [*prefix, {"not.addressable": "late"}]
        src = _write_jsonl(src, records)
        oracle = _InferenceState()
        with pytest.raises(ApiInputSchemaError) as expected:
            for record in records:
                oracle.walk(record)
    else:
        src.write_text(
            "\n".join([*(json.dumps(record) for record in prefix), "{bad"]) + "\n",
            encoding="utf-8",
        )
        # The serial reader's refusal of the same file.
        with pytest.raises(InputFileError) as expected:
            list(_records._iter_records(src))

    _force_parallel(monkeypatch, chunk_bytes=30_000)

    def reject_serial_dispatch(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("large JSONL inference unexpectedly used the serial iterator")

    monkeypatch.setattr(_records, "_iter_records_for_inference", reject_serial_dispatch)
    if tail == "invalid-key":
        with pytest.raises(ApiInputSchemaError) as actual:
            infer_v2_schema_from_data(src)
        assert actual.value.message == expected.value.message
        assert actual.value.context == expected.value.context
        assert str(actual.value) == str(expected.value)
    else:
        with pytest.raises(InputFileError) as actual:
            infer_v2_schema_from_data(src)
        # The `b` of `{bad`, on the line after the 10,000 records.
        assert actual.value.message == (
            "malformed-json.jsonl is not valid JSON: Expecting property name enclosed in double "
            "quotes at line 10001, column 2."
        )
        assert (actual.value.file, actual.value.line, actual.value.column) == (
            "malformed-json.jsonl",
            10001,
            2,
        )
        assert actual.value.message == expected.value.message
        assert (actual.value.file, actual.value.line, actual.value.column) == (
            expected.value.file,
            expected.value.line,
            expected.value.column,
        )
        assert str(actual.value) == str(expected.value)


@pytest.mark.parametrize("change", ["append", "truncate"])
def test_parallel_inference_rejects_a_source_changed_during_the_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Ranges from different source generations must never be merged. Growth
    and truncation are separate cases: the identity comparison must reject any
    difference, not merely a source that got bigger."""
    src = _write_jsonl(tmp_path / "changing.jsonl", _sample_records(100))
    _force_parallel(monkeypatch, chunk_bytes=100)

    def mutate_source(
        data_path: Path, _ranges: list[tuple[int, int]]
    ) -> _inference._InferenceState:
        if change == "append":
            with data_path.open("ab") as output:
                output.write(b'{"late": true}\n')
        else:
            data_path.write_bytes(data_path.read_bytes()[:-32])
        return _inference._InferenceState()

    monkeypatch.setattr(_inference, "_infer_jsonl_in_parallel", mutate_source)

    with pytest.raises(ApiInputSchemaError) as excinfo:
        # Exercise the scan's own identity check independently of cache proof.
        _inference._infer_v2_schema_uncached(src, sample_size=None)

    assert "changed while its schema was inferred" in excinfo.value.message
    assert excinfo.value.context == {"path": str(src)}


def test_parallel_inference_runs_off_the_main_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The HTTP route starts inference inside Starlette's worker thread."""
    from concurrent.futures import ThreadPoolExecutor

    src = _write_jsonl(tmp_path / "threaded.jsonl", _large_inference_records())
    _force_parallel(monkeypatch, chunk_bytes=30_000)

    with ThreadPoolExecutor(max_workers=1) as thread_pool:
        schema = thread_pool.submit(
            contextvars.copy_context().run, infer_v2_schema_from_data, src
        ).result()

    assert schema["tables"]


# ---------------------------------------------------------------------------
# Serial equivalence — the whole contract
# ---------------------------------------------------------------------------


def _shred_build(
    path: Path, schema: dict[str, Any], cache: Path
) -> tuple[ShredSkipStats, dict[str, pl.DataFrame]]:
    """Shred *path* under *schema* into bounded parquets in *cache*.

    Exercises the writer functions directly (the same ones a snapshot build
    calls internally) so both the skip accounting and the resulting frames
    are directly comparable between the serial and parallel paths — the
    published-generation store has no skip-accounting surface to assert on.
    """
    config = {"path": str(path), "contract": "opaque", **schema}
    table_specs = _shred._emitting_table_specs(config)
    cache.mkdir(parents=True, exist_ok=True)
    ranges = (
        _records._jsonl_byte_ranges(path, _records._PARALLEL_CHUNK_BYTES)
        if _records._should_shred_in_parallel(path)
        else []
    )
    if len(ranges) > 1:
        shredded = _writer._write_tables_in_parallel(path, config, table_specs, cache, ranges)
    else:
        shredded = _writer._write_tables_streaming(path, config, table_specs, cache)
    frames = {
        spec.label: pl.scan_parquet(list(shredded.files[spec.label])).collect()
        for spec in table_specs
    }
    return shredded.skip_stats, frames


def _build(path: Path, cache: Path) -> tuple[ShredSkipStats, dict[str, pl.DataFrame]]:
    schema = infer_v2_schema_from_data(path)
    for table in schema["tables"]:
        table["emit"] = True
    return _shred_build(path, schema, cache)


def test_parallel_build_matches_serial_build_exactly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same rows, same ORDER, same manifest. Row order matters: parts are
    read in chunk order, and a pool that returned out of order would
    scramble it while keeping every count identical. Two claims arrays carry a
    shape-mismatched element so per-TABLE row skips (not just record skips)
    must survive the cross-chunk merge; both intruders sit in different chunks
    at the 200-byte chunk size."""
    records = _sample_records(300)
    records[13]["claims"] = [{"amt": 130}, "stray", {"amt": 131}]
    records[257]["claims"] = [{"amt": 2570}, 7]
    serial_src = _write_jsonl(tmp_path / "serial.jsonl", records)
    serial_skip, serial_frames = _build(serial_src, tmp_path / "serial_cache")
    assert serial_skip.skipped_rows_by_table == {"claims": 2}, (
        "fixture regressed: the equivalence contract must cover row-skip accounting"
    )

    _force_parallel(monkeypatch)

    def reject_serial_shred(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("large JSONL build unexpectedly used the serial shred")

    # Serial and parallel emit identical artifacts BY DESIGN, so only this
    # witness distinguishes a dispatch regression from a working parallel path.
    monkeypatch.setattr(_writer, "_write_tables_streaming", reject_serial_shred)
    parallel_src = _write_jsonl(tmp_path / "parallel.jsonl", records)
    parallel_skip, parallel_frames = _build(parallel_src, tmp_path / "parallel_cache")

    assert set(parallel_frames) == set(serial_frames)
    for label, serial_frame in serial_frames.items():
        assert parallel_frames[label].equals(serial_frame), f"{label} differs"

    assert parallel_skip.skipped_records == serial_skip.skipped_records
    assert parallel_skip.skipped_rows_by_table == serial_skip.skipped_rows_by_table
    for label, parallel_frame in parallel_frames.items():
        serial_frame = serial_frames[label]
        assert parallel_frame.height == serial_frame.height
        assert parallel_frame.columns == serial_frame.columns
        assert parallel_frame.schema == serial_frame.schema


def test_parallel_build_counts_skipped_records_like_serial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Non-object lines are skipped records; the count must survive being
    summed across chunks rather than lost with the worker that saw them."""
    lines = []
    for i in range(120):
        lines.append(json.dumps({"id": i, "addr": None, "claims": [], "tags": []}))
        lines.append("42")  # a valid JSON scalar — a skipped record, not an error
    src = tmp_path / "mixed.jsonl"
    src.write_text("\n".join(lines) + "\n", encoding="utf-8")

    serial_skip, serial_frames = _build(src, tmp_path / "serial_cache")
    assert serial_skip.skipped_records == 120

    _force_parallel(monkeypatch)
    parallel_skip, parallel_frames = _build(src, tmp_path / "parallel_cache")

    assert parallel_skip.skipped_records == serial_skip.skipped_records
    assert parallel_skip.skipped_rows_by_table == serial_skip.skipped_rows_by_table
    for label, serial_frame in serial_frames.items():
        assert parallel_frames[label].equals(serial_frame)


def test_parallel_build_handles_blank_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Blank lines are formatting: never records, never skips — including when
    a chunk boundary lands on one."""
    body = "\n\n".join(
        json.dumps({"id": i, "addr": None, "claims": [], "tags": []}) for i in range(150)
    )
    src = tmp_path / "blanks.jsonl"
    src.write_text(body + "\n", encoding="utf-8")

    serial_skip, serial_frames = _build(src, tmp_path / "serial_cache")

    _force_parallel(monkeypatch)
    parallel_skip, parallel_frames = _build(src, tmp_path / "parallel_cache")

    assert parallel_skip.skipped_records == 0
    assert parallel_skip.skipped_records == serial_skip.skipped_records
    assert parallel_skip.skipped_rows_by_table == serial_skip.skipped_rows_by_table
    for label, serial_frame in serial_frames.items():
        assert parallel_frames[label].equals(serial_frame)


def test_parallel_build_handles_a_missing_trailing_newline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The final record of an unterminated file ends at EOF, not at a newline.
    Pure serial/parallel equality cannot catch BOTH paths dropping it, so the
    root row count is asserted absolutely as well."""
    records = _sample_records(120)
    body = "\n".join(json.dumps(r) for r in records)  # deliberately no final \n
    serial_src = tmp_path / "serial.jsonl"
    serial_src.write_text(body, encoding="utf-8")
    serial_skip, serial_frames = _build(serial_src, tmp_path / "serial_cache")

    _force_parallel(monkeypatch)
    parallel_src = tmp_path / "parallel.jsonl"
    parallel_src.write_text(body, encoding="utf-8")
    parallel_skip, parallel_frames = _build(parallel_src, tmp_path / "parallel_cache")

    assert parallel_skip.skipped_records == serial_skip.skipped_records
    assert parallel_skip.skipped_rows_by_table == serial_skip.skipped_rows_by_table
    for label, serial_frame in serial_frames.items():
        assert parallel_frames[label].equals(serial_frame), f"{label} differs"
    assert parallel_frames["quote_info"].height == 120


def test_single_range_build_stays_serial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One byte range means no split is possible; starting a process pool for
    it would pay spawn startup for nothing. Mirror of the inference witness."""
    src = _write_jsonl(tmp_path / "single-range.jsonl", _sample_records(3))
    schema = infer_v2_schema_from_data(src)
    for table in schema["tables"]:
        table["emit"] = True

    monkeypatch.setattr(_records, "_should_shred_in_parallel", lambda _path: True)
    monkeypatch.setattr(
        _records,
        "_jsonl_byte_ranges",
        lambda path, _chunk_bytes: [(0, path.stat().st_size)],
    )

    def reject_parallel_dispatch(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("one byte range unexpectedly started a process pool")

    monkeypatch.setattr(_writer, "_write_tables_in_parallel", reject_parallel_dispatch)

    _skip, frames = _shred_build(src, schema, tmp_path / "cache")

    root_label = next(t["label"] for t in schema["tables"] if t["path"] == "$[:]")
    assert frames[root_label].height == 3


def test_parallel_worker_type_mismatch_raises_with_the_column_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A declared-vs-actual mismatch is raised inside a worker. It must reach
    the caller as the same typed, column-naming error the serial path gives —
    the exception is rebuilt in the parent, not pickled."""
    records = [{"premium": 1.5} for _ in range(200)]
    records[190] = {"premium": "not-a-number"}
    src = _write_jsonl(tmp_path / "bad.jsonl", records)
    schema = {
        "tables": [
            {
                "path": "$[:]",
                "label": "root",
                "emit": True,
                "row_id_column": None,
                "columns": [
                    {
                        "name": "premium",
                        "path": "$[:].premium",
                        "type": "float",
                        "status": "Confirmed",
                        "selected": True,
                        "levels": None,
                    }
                ],
            }
        ]
    }

    with pytest.raises(ApiInputSchemaError) as serial_exc:
        _shred_build(src, schema, tmp_path / "serial_cache")

    _force_parallel(monkeypatch)
    with pytest.raises(ApiInputSchemaError) as parallel_exc:
        _shred_build(src, schema, tmp_path / "parallel_cache")

    assert parallel_exc.value.message == serial_exc.value.message
    assert parallel_exc.value.context == serial_exc.value.context
    assert str(parallel_exc.value) == str(serial_exc.value)


def test_parallel_json_decode_error_matches_serial_exactly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JSON error reconstruction preserves parser evidence and public detail."""
    src = tmp_path / "bad-json.jsonl"
    src.write_text(
        "\n".join([*(json.dumps({"id": i}) for i in range(200)), "{bad"]) + "\n",
        encoding="utf-8",
    )
    schema = {
        "tables": [
            {
                "path": "$[:]",
                "label": "root",
                "emit": True,
                "row_id_column": None,
                "columns": [
                    {
                        "name": "id",
                        "path": "$[:].id",
                        "type": "int",
                        "status": "Confirmed",
                        "selected": True,
                        "levels": None,
                    }
                ],
            }
        ]
    }

    with pytest.raises(InputFileError) as serial_exc:
        _shred_build(src, schema, tmp_path / "serial_cache")

    _force_parallel(monkeypatch)
    with pytest.raises(InputFileError) as parallel_exc:
        _shred_build(src, schema, tmp_path / "parallel_cache")

    # The `b` of `{bad`, on the line after the 200 records.
    assert serial_exc.value.message == (
        "bad-json.jsonl is not valid JSON: Expecting property name enclosed in double quotes "
        "at line 201, column 2."
    )
    assert (serial_exc.value.file, serial_exc.value.line, serial_exc.value.column) == (
        "bad-json.jsonl",
        201,
        2,
    )
    assert parallel_exc.value.message == serial_exc.value.message
    assert (parallel_exc.value.file, parallel_exc.value.line, parallel_exc.value.column) == (
        serial_exc.value.file,
        serial_exc.value.line,
        serial_exc.value.column,
    )
    assert str(parallel_exc.value) == str(serial_exc.value)


def test_worker_json_error_reconstruction_preserves_zero_position(tmp_path: Path) -> None:
    """A worker's JSON fault is the refusal of the file it read, at the byte it names:
    byte 0 is line 1, column 1, and byte 17, the `x`, is line 2, column 8."""
    source = tmp_path / "worker.jsonl"
    source.write_bytes(b'{"id": 1}\n{"id": x}\n')

    def reconstructed(pos: int) -> InputFileError:
        failure = _ChunkFailure(
            type_name="JSONDecodeError",
            module="json.decoder",
            message="bad json",
            doc="",
            pos=pos,
        )
        with pytest.raises(InputFileError) as excinfo:
            _raise_worker_failure(failure, source)
        return excinfo.value

    at_start = reconstructed(0)
    assert at_start.message == "worker.jsonl is not valid JSON: bad json at line 1, column 1."
    assert (at_start.file, at_start.line, at_start.column) == ("worker.jsonl", 1, 1)
    later = reconstructed(17)
    assert later.message == "worker.jsonl is not valid JSON: bad json at line 2, column 8."
    assert (later.file, later.line, later.column) == ("worker.jsonl", 2, 8)


@pytest.mark.parametrize(
    "failure",
    [
        _ChunkFailure("A", "custom", "not an API schema error"),
        _ChunkFailure("Z", "custom", "not a JSON error", doc="x", pos=0),
        _ChunkFailure("OSError", "aardvark", "not a builtin OS error"),
        _ChunkFailure("OSError", "zoology", "not a builtin OS error"),
        _ChunkFailure("ValueError", "aardvark", "not a builtin value error"),
        _ChunkFailure("ValueError", "zoology", "not a builtin value error"),
        _ChunkFailure("UnknownError", "builtins", "unknown builtin"),
    ],
)
def test_worker_failure_dispatch_requires_exact_known_type_and_module(
    failure: _ChunkFailure,
) -> None:
    with pytest.raises(RuntimeError, match="parallel json shred worker failed"):
        _raise_worker_failure(failure, _UNREAD_SOURCE)


def test_worker_failure_dispatch_uses_module_value_equality() -> None:
    non_interned_builtins = "".join(["built", "ins"])
    with pytest.raises(PermissionError, match="denied"):
        _raise_worker_failure(
            _ChunkFailure("PermissionError", non_interned_builtins, "denied"), _UNREAD_SOURCE
        )
    with pytest.raises(ValueError, match="invalid"):
        _raise_worker_failure(
            _ChunkFailure("ValueError", non_interned_builtins, "invalid"), _UNREAD_SOURCE
        )


def test_worker_os_error_reconstruction_preserves_optional_arguments() -> None:
    with pytest.raises(OSError) as message_only:
        _raise_worker_failure(_ChunkFailure("OSError", "builtins", "plain"), _UNREAD_SOURCE)
    assert message_only.value.args == ("plain",)

    with pytest.raises(PermissionError) as with_source:
        _raise_worker_failure(
            _ChunkFailure(
                "PermissionError",
                "builtins",
                "denied",
                errno=13,
                strerror="denied",
                filename="source.jsonl",
                winerror=5,
            ),
            _UNREAD_SOURCE,
        )
    assert with_source.value.errno == 13
    assert with_source.value.filename == "source.jsonl"

    with pytest.raises(OSError) as with_destination:
        _raise_worker_failure(
            _ChunkFailure(
                "OSError",
                "builtins",
                "rename failed",
                errno=5,
                strerror="rename failed",
                filename="source",
                filename2="destination",
            ),
            _UNREAD_SOURCE,
        )
    assert with_destination.value.filename == "source"
    assert with_destination.value.filename2 == "destination"

    with pytest.raises(OSError) as without_source:
        _raise_worker_failure(
            _ChunkFailure(
                "OSError",
                "builtins",
                "no source",
                errno=5,
                strerror="no source",
                winerror=123,
                filename2="ignored",
            ),
            _UNREAD_SOURCE,
        )
    assert without_source.value.filename is None
    assert without_source.value.filename2 is None


def test_parallel_missing_source_remains_file_not_found(tmp_path: Path) -> None:
    """Expected filesystem failures must not be collapsed into RuntimeError."""
    schema = {
        "tables": [
            {
                "path": "$[:]",
                "label": "root",
                "emit": True,
                "row_id_column": None,
                "columns": [
                    {
                        "name": "id",
                        "path": "$[:].id",
                        "type": "int",
                        "status": "Confirmed",
                        "selected": True,
                        "levels": None,
                    }
                ],
            }
        ]
    }
    missing = tmp_path / "missing.jsonl"
    with pytest.raises(FileNotFoundError) as serial_exc:
        missing.open("rb")

    result = _shred_chunk((str(missing), 0, 1, 0, schema, str(tmp_path)))

    with pytest.raises(FileNotFoundError) as parallel_exc:
        _raise_chunk_error(result, missing)

    assert str(parallel_exc.value) == str(serial_exc.value)


def test_chunk_error_without_recorded_failure_fails_loudly() -> None:
    """The parent must reject an internally inconsistent successful envelope."""
    result = _ChunkResult(
        index=0,
        record_count=0,
        skipped_records=0,
        skipped_rows_by_table={},
        row_counts={},
        part_paths={},
    )

    with pytest.raises(RuntimeError, match="chunk has no recorded failure"):
        _raise_chunk_error(result, _UNREAD_SOURCE)


def test_worker_does_not_disguise_process_control_signals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker envelope is for data failures, not ``BaseException`` control flow."""

    class WorkerStop(BaseException):
        pass

    src = _write_jsonl(tmp_path / "data.jsonl", [{"id": 1}])
    schema = infer_v2_schema_from_data(src)
    for table in schema["tables"]:
        table["emit"] = True

    def interrupt_read(*_args: object, **_kwargs: object) -> Any:
        raise WorkerStop

    monkeypatch.setattr(_records, "_iter_range_records", interrupt_read)

    with pytest.raises(WorkerStop):
        _shred_chunk((str(src), 0, src.stat().st_size, 0, schema, str(tmp_path)))


def test_shred_chunk_writes_a_bounded_part_and_preserves_root_conservation(tmp_path: Path) -> None:
    src = _write_jsonl(tmp_path / "data.jsonl", [{"id": 1}, {"id": 2}])
    schema = {
        "tables": [
            {
                "path": "$[:]",
                "label": "root",
                "emit": True,
                "row_id_column": None,
                "columns": [
                    {
                        "name": "id",
                        "path": "$[:].id",
                        "type": "int",
                        "status": "Confirmed",
                        "selected": True,
                        "levels": None,
                    }
                ],
            }
        ]
    }

    result = _shred_chunk((str(src), 0, src.stat().st_size, 7, schema, str(tmp_path)))

    assert result.failure is None
    assert result.index == 7
    assert result.record_count == 2
    assert result.row_counts == {"root": 2}
    assert Path(result.part_paths["root"]).is_file()


def test_shred_chunk_reports_constructor_and_cleanup_failures_without_a_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A constructor failure has no writer to close; later failures retain cleanup evidence."""
    schema = {"tables": []}
    captured: list[BaseException] = []

    def fail_constructor(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("writer construction failed")

    monkeypatch.setattr(_writer, "_BoundedParquetRowGroupWriter", fail_constructor)
    failed = _shred_chunk(("missing", 0, 1, 0, schema, str(tmp_path)))
    assert failed.failure is not None
    assert failed.failure.message == "writer construction failed"

    class ClosingWriter:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            self.row_counts: dict[str, int] = {}
            self.paths: dict[str, Path] = {}

        def emit(self, *_args: object) -> None:
            raise AssertionError("records are forced to fail before emission")

        def close(self) -> None:
            raise OSError("close failed")

    def capture_failure(exc: BaseException) -> _ChunkFailure:
        captured.append(exc)
        return _ChunkFailure("RuntimeError", "builtins", str(exc))

    monkeypatch.setattr(_writer, "_BoundedParquetRowGroupWriter", ClosingWriter)
    monkeypatch.setattr(
        _records,
        "_iter_range_records",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("primary failed")),
    )
    monkeypatch.setattr(_records, "_failure_from_exception", capture_failure)
    failed = _shred_chunk(("data", 0, 1, 0, schema, str(tmp_path)))

    assert failed.failure is not None
    assert failed.failure.message == "primary failed"
    assert captured[0].__notes__ == ["bounded chunk writer cleanup failed: close failed"]


def _install_static_parallel_results(
    monkeypatch: pytest.MonkeyPatch,
    results: list[_ChunkResult],
) -> None:
    class StaticPool:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def map(self, _function: object, tasks: object):
            assert len(list(tasks)) == len(results)
            return iter(results)

        def shutdown(self, *, wait: bool, cancel_futures: bool) -> None:
            assert wait and cancel_futures

    monkeypatch.setattr("concurrent.futures.ProcessPoolExecutor", StaticPool)


def test_parallel_assembly_rejects_a_missing_part(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = {
        "tables": [
            {
                "path": "$[:]",
                "label": "root",
                "emit": True,
                "row_id_column": None,
                "columns": [
                    {
                        "name": "id",
                        "path": "$[:].id",
                        "type": "int",
                        "status": "Confirmed",
                        "selected": True,
                        "levels": None,
                    }
                ],
            }
        ]
    }
    specs = _shred._emitting_table_specs(config)
    result = _ChunkResult(
        index=3,
        record_count=1,
        skipped_records=0,
        skipped_rows_by_table={},
        row_counts={"root": 1},
        part_paths={},
    )
    _install_static_parallel_results(monkeypatch, [result])
    staging = tmp_path / "staging"
    staging.mkdir()

    with pytest.raises(RuntimeError, match="chunk 3 wrote no part for table 'root'"):
        _writer._write_tables_in_parallel(
            tmp_path / "source.jsonl", config, specs, staging, [(0, 1)]
        )


def test_parallel_assembly_rejects_worker_row_count_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = {
        "tables": [
            {
                "path": "$[:]",
                "label": "root",
                "emit": True,
                "row_id_column": None,
                "columns": [
                    {
                        "name": "id",
                        "path": "$[:].id",
                        "type": "int",
                        "status": "Confirmed",
                        "selected": True,
                        "levels": None,
                    }
                ],
            }
        ]
    }
    specs = _shred._emitting_table_specs(config)
    part = tmp_path / "root.part.parquet"
    pl.DataFrame({"id": [1]}).write_parquet(part)
    result = _ChunkResult(
        index=0,
        record_count=1,
        skipped_records=0,
        skipped_rows_by_table={},
        row_counts={"root": 2},
        part_paths={"root": str(part)},
    )
    _install_static_parallel_results(monkeypatch, [result])
    staging = tmp_path / "staging"
    staging.mkdir()

    with pytest.raises(
        RuntimeError,
        match="row-count mismatch for table 'root' in chunk 0: part holds 1 != worker-reported 2",
    ):
        _writer._write_tables_in_parallel(
            tmp_path / "source.jsonl", config, specs, staging, [(0, 1)]
        )


def test_failed_parallel_build_leaves_no_staging_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Arrow parts are written into the staging directory; a failure must clear
    them along with it rather than leaking parts next to a live cache."""
    records = [{"premium": 1.5} for _ in range(200)]
    records[150] = {"premium": "not-a-number"}
    src = _write_jsonl(tmp_path / "bad.jsonl", records)
    schema = {
        "tables": [
            {
                "path": "$[:]",
                "label": "root",
                "emit": True,
                "row_id_column": None,
                "columns": [
                    {
                        "name": "premium",
                        "path": "$[:].premium",
                        "type": "float",
                        "status": "Confirmed",
                        "selected": True,
                        "levels": None,
                    }
                ],
            }
        ]
    }
    from tests.conftest import build_test_api_input_snapshots

    use_project(tmp_path)
    config = {"path": str(src), "contract": "opaque", **schema}

    _force_parallel(monkeypatch)
    with pytest.raises(ApiInputSchemaError):
        build_test_api_input_snapshots(src, config)

    assert list(tmp_path.glob("**/.staging-*")) == []
    assert list(tmp_path.glob("**/*.arrow")) == []


def test_parallel_build_runs_off_the_main_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The build route reaches this through ``run_in_threadpool``, so the pool
    is started from a worker thread, not the main one. Pinned because a start
    method that only worked on the main thread would pass every other test here
    and fail in the server."""
    from concurrent.futures import ThreadPoolExecutor

    src = _write_jsonl(tmp_path / "d.jsonl", _sample_records(300))
    schema = infer_v2_schema_from_data(src)
    for table in schema["tables"]:
        table["emit"] = True

    _force_parallel(monkeypatch)
    with ThreadPoolExecutor(max_workers=1) as pool:
        _skip, frames = pool.submit(
            contextvars.copy_context().run, _shred_build, src, schema, tmp_path / "cache"
        ).result()

    root_label = next(t["label"] for t in schema["tables"] if t["path"] == "$[:]")
    assert frames[root_label].height == 300


def test_failure_transport_preserves_schema_and_decode_evidence() -> None:
    """Both typed worker failures round-trip their stable evidence fields."""
    schema_error = ApiInputSchemaError("bad path", table="root")
    schema_failure = _records._failure_from_exception(schema_error)
    assert schema_failure.type_name == "ApiInputSchemaError"
    assert schema_failure.message == "bad path"
    assert schema_failure.context == {"table": "root"}

    try:
        parse_json(b"{bad")
    except json.JSONDecodeError as exc:
        decode_failure = _records._failure_from_exception(exc)
    assert decode_failure.type_name == "JSONDecodeError"
    assert decode_failure.message


def test_infer_chunk_runs_one_range_in_process(tmp_path: Path) -> None:
    source = tmp_path / "rows.jsonl"
    source.write_text('{"id": 1}\n{"id": 2}\n', encoding="utf-8")
    size = source.stat().st_size

    result = _inference._infer_chunk((str(source), 0, size, 3, None))

    assert result.index == 3
    assert result.failure is None
    assert result.state is not None


def test_infer_chunk_captures_a_worker_failure_envelope(tmp_path: Path) -> None:
    source = tmp_path / "rows.jsonl"
    source.write_text("{broken\n", encoding="utf-8")

    result = _inference._infer_chunk((str(source), 0, source.stat().st_size, 0, None))

    assert result.state is None
    assert result.failure is not None and result.failure.type_name == "JSONDecodeError"


def test_iter_range_records_skips_blanks_and_counts_non_objects(tmp_path: Path) -> None:
    source = tmp_path / "rows.jsonl"
    source.write_text('{"id": 1}\n\n[1, 2]\n{"id": 2}\n', encoding="utf-8")
    size = source.stat().st_size
    stats = _records.ShredSkipStats()

    rows = list(_records._iter_range_records(source, 0, size, stats))

    assert rows == [{"id": 1}, {"id": 2}]
    assert stats.skipped_records == 1

    # A range boundary stops iteration exactly at its byte budget, and a
    # stats-free caller simply drops non-object lines.
    first_line_end = len('{"id": 1}\n')
    assert list(_records._iter_range_records(source, 0, first_line_end)) == [{"id": 1}]
    assert list(_records._iter_range_records(source, 0, size)) == [{"id": 1}, {"id": 2}]

    # Native line inference must ignore the same blank/non-object records.
    # An end beyond EOF still stops at the file and preserves serial evidence.
    inferred = _inference._infer_jsonl_range(source, 0, size + 1)
    assert _assemble_inference_schema(inferred) == infer_v2_schema_from_data(source, sample_size=2)
