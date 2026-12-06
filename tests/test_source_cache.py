"""Provider-neutral input snapshot cache contracts."""

from __future__ import annotations

import contextlib
import contextvars
import errno
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl
import pyarrow as pa
import pytest
from polars.testing import assert_frame_equal

import haute._source_cache as source_cache_module
from haute._execution_context import ExecutionProfile
from haute._hashing import content_hash
from haute._polars_utils import STREAMING_CHUNK_SIZE_ENV, set_streaming_chunk_size
from haute._source_cache import (
    SourceCacheBuildContext,
    SourceCacheCorruptError,
    SourceCacheGenerationMissingError,
    SourceCacheIdentity,
    SourceCacheStore,
    _validate_generation_files,
)


@dataclass
class _LazyBuilder:
    frame: pl.LazyFrame
    calls: int = 0

    def build(self, context: SourceCacheBuildContext) -> pl.LazyFrame:
        context.checkpoint()
        self.calls += 1
        return self.frame


def _identity(**descriptor: object) -> SourceCacheIdentity:
    return SourceCacheIdentity(provider="file", descriptor=descriptor)


def _context() -> SourceCacheBuildContext:
    return SourceCacheBuildContext(
        profile=ExecutionProfile.LAZY_SINK,
        build_class="bounded",
    )


@dataclass
class _BatchBuilder:
    tables: list[pa.Table]
    calls: int = 0

    def build(self, context: SourceCacheBuildContext) -> list[pa.Table]:
        context.checkpoint()
        self.calls += 1
        return self.tables


@contextlib.contextmanager
def _hash_spy(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Path]]:
    recorded: list[Path] = []
    real_content_hash = source_cache_module.content_hash

    def recording_content_hash(path: Path) -> str:
        recorded.append(path)
        return real_content_hash(path)

    monkeypatch.setattr(source_cache_module, "content_hash", recording_content_hash)
    try:
        yield recorded
    finally:
        monkeypatch.setattr(source_cache_module, "content_hash", real_content_hash)


def test_identity_is_versioned_canonical_and_order_independent() -> None:
    left = SourceCacheIdentity(
        provider="database",
        descriptor={
            "query": "SELECT * FROM policies",
            "connection": "DATABASE_URL",
            "arguments": {"batch_size": 1000, "schema": {"id": "int64"}},
        },
    )
    right = SourceCacheIdentity(
        provider="database",
        descriptor={
            "arguments": {"schema": {"id": "int64"}, "batch_size": 1000},
            "connection": "DATABASE_URL",
            "query": "SELECT * FROM policies",
        },
    )

    assert left.digest == right.digest
    payload = json.loads(left.canonical_bytes)
    assert payload["schema_version"] == 1
    assert payload["provider"] == "database"


@pytest.mark.parametrize(
    "descriptor",
    [
        {"token": "secret"},
        {"nested": {"password": "secret"}},
        {"uri": "postgresql://alice:secret@db.example/pricing"},
        {"uri": "postgresql://db.example/pricing?access_token=secret"},
    ],
)
def test_identity_refuses_secret_bearing_material(descriptor: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="secret|credential"):
        SourceCacheIdentity(provider="database", descriptor=descriptor)


def test_build_publishes_immutable_generation_and_lease_reads_it(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    expected = pl.DataFrame({"id": [1, 2], "value": ["a", "b"]})

    generation = store.build(
        identity,
        _LazyBuilder(expected.lazy()),
        context=_context(),
        source_signature="sha256:source-v1",
    )

    assert generation.data_paths[0].exists()
    assert generation.metadata_path.exists()
    assert generation.directory.name == generation.generation_id
    assert generation.directory.parent.name == "generations"
    metadata = json.loads(generation.metadata_path.read_text(encoding="utf-8"))
    assert metadata["identity_digest"] == identity.digest
    assert metadata["identity"] == identity.payload
    assert metadata["source_signature"] == "sha256:source-v1"
    assert metadata["parts"][0]["digest"]
    assert metadata["size_bytes"] == sum(p.stat().st_size for p in generation.data_paths)

    with store.lease(identity) as leased:
        assert leased.generation_id == generation.generation_id
        assert_frame_equal(leased.lazy_frame.collect(), expected)


def test_a_lazyframe_input_snapshot_build_publishes_without_rehashing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A LazyFrame input snapshot build carries write-time digests and avoids rehashing parts."""
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/lazy.parquet", format="parquet")
    frame = pl.DataFrame({"id": [1, 2, 3], "value": ["a", "b", "c"]})
    builder = _LazyBuilder(frame.lazy())

    with _hash_spy(monkeypatch) as recorded:
        generation = store.build(
            identity,
            builder,
            context=_context(),
        )

    assert recorded == []
    assert generation.metadata.parts
    for part in generation.metadata.parts:
        part_path = generation.directory / part.name
        assert part.digest == content_hash(part_path)


def test_an_arrow_batch_build_still_hashes_its_part(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Arrow-batch builders write via PyArrow without incremental hashing, so publication
    computes digests via a read pass.
    """
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/batches.parquet", format="parquet")
    table = pa.table({"id": [1, 2, 3], "value": ["x", "y", "z"]})
    builder = _BatchBuilder([table])

    with _hash_spy(monkeypatch) as recorded:
        generation = store.build(
            identity,
            builder,
            context=_context(),
        )

    assert len(recorded) == len(generation.metadata.parts)
    assert [p.name for p in recorded] == [part.name for part in generation.metadata.parts]
    assert all(store.inputs_root in p.parents for p in recorded)
    for part in generation.metadata.parts:
        part_path = generation.directory / part.name
        assert part.digest == content_hash(part_path)


def test_generation_validation_is_independent_of_canonical_metadata_key_order(
    tmp_path: Path,
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/nonalphabetical.parquet", format="parquet")
    expected = pl.DataFrame({"z_value": [1], "a_value": [2]})

    generation = store.build(
        identity,
        _LazyBuilder(expected.lazy()),
        context=_context(),
    )

    metadata = json.loads(generation.metadata_path.read_text(encoding="utf-8"))
    assert list(metadata["columns"]) == ["a_value", "z_value"]
    with store.lease(identity) as leased:
        assert leased.lazy_frame.collect().columns == ["z_value", "a_value"]


def test_admitted_context_covers_snapshot_read_write_and_publication_checkpoints(
    tmp_path: Path,
) -> None:
    events: list[tuple[str, str]] = []

    class FakeExecutionContext:
        def checkpoint(self, *, label: str) -> None:
            events.append(("checkpoint", label))

        @contextlib.contextmanager
        def stage(self, name: str) -> Iterator[None]:
            events.append(("stage_enter", name))
            try:
                yield
            finally:
                events.append(("stage_exit", name))

    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.xlsx", format="excel")
    context = SourceCacheBuildContext(
        profile=ExecutionProfile.PREVIEW_EAGER,
        build_class="admitted_eager",
        execution_context=FakeExecutionContext(),  # type: ignore[arg-type]
    )

    store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=context,
    )

    assert ("stage_enter", "input_snapshot_read") in events
    assert ("stage_exit", "input_snapshot_read") in events
    assert ("stage_enter", "input_snapshot_write") in events
    assert ("stage_exit", "input_snapshot_write") in events
    assert events.count(("checkpoint", "input_snapshot_build")) >= 5
    assert events.index(("stage_exit", "input_snapshot_write")) < len(events) - 1


def test_status_reports_fresh_stale_and_unknown(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.csv", format="csv")
    store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
        source_signature="sha256:v1",
    )

    assert store.status(identity, source_signature="sha256:v1").freshness == "fresh"
    assert store.status(identity, source_signature="sha256:v2").freshness == "stale"
    assert store.status(identity).freshness == "unknown"


def test_corrupt_current_generation_fails_without_fallback(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    generation = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )
    corrupt_path = tmp_path / generation.data_paths[0].relative_to(tmp_path)
    corrupt_path.write_bytes(b"not parquet")

    with pytest.raises(SourceCacheCorruptError):
        store.open_generation(identity)
    assert store.status(identity).state == "corrupt"


def test_a_generation_whose_directory_is_gone_is_missing_and_built_again(tmp_path: Path) -> None:
    """Evicted by another process or deleted by hand, a generation is absent, not corrupt."""
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/vanished.parquet", format="parquet")
    builder = _LazyBuilder(pl.DataFrame({"id": [1, 2]}).lazy())
    vanished = store.build(identity, builder, context=_context())
    shutil.rmtree(tmp_path / vanished.directory.relative_to(tmp_path))

    assert store.status(identity).state == "missing"
    with pytest.raises(FileNotFoundError), store.lease(identity):
        pass
    assert store.leased_generation_ids(identity) == frozenset()

    rebuilt = store.build(identity, builder, context=_context())

    assert builder.calls == 2
    assert rebuilt.generation_id != vanished.generation_id
    with store.lease(identity) as leased:
        assert leased.lazy_frame.collect()["id"].to_list() == [1, 2]


def test_open_generation_does_not_rehash_published_artifact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )

    monkeypatch.setattr(
        "haute._source_cache.content_hash",
        lambda _path: pytest.fail("ordinary generation open rehashed the full artifact"),
    )

    with store.lease(identity) as generation:
        assert generation.lazy_frame.collect()["id"].to_list() == [1]


def test_generation_digest_is_verified_once_per_stable_process_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from haute import _source_cache

    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    generation = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )
    store._verified_generations.clear()
    real_content_hash = _source_cache.content_hash
    hashed: list[Path] = []

    def record_hash(path: Path) -> str:
        hashed.append(path)
        return real_content_hash(path)

    monkeypatch.setattr(_source_cache, "content_hash", record_hash)

    with store.lease(identity):
        pass
    with store.lease(identity):
        pass

    assert hashed == list(generation.data_paths)


def _count_footer_reads(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    import pyarrow.parquet as pq

    reads: list[Path] = []
    read_metadata, read_schema = pq.read_metadata, pq.read_schema

    def counted_metadata(path: Path, *args: object, **kwargs: object) -> object:
        reads.append(Path(path))
        return read_metadata(path, *args, **kwargs)

    def counted_schema(path: Path, *args: object, **kwargs: object) -> object:
        reads.append(Path(path))
        return read_schema(path, *args, **kwargs)

    monkeypatch.setattr(pq, "read_metadata", counted_metadata)
    monkeypatch.setattr(pq, "read_schema", counted_schema)
    return reads


def test_a_second_lease_of_a_described_generation_reads_no_part_footer_or_schema(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lease validates each part's footer and schema once per process (CACHE-S17)."""
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    generation = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1, 2]}).lazy()),
        context=_context(),
    )
    # The build described its own parts; this process forgets that.
    store._described_generations.clear()
    reads = _count_footer_reads(monkeypatch)

    for _ in range(3):
        with store.lease(identity) as leased:
            assert leased.lazy_frame.collect()["id"].to_list() == [1, 2]

    # The first lease reads each part's footer and schema once.
    assert sorted(reads) == sorted([*generation.data_paths, *generation.data_paths])


def test_a_build_reads_its_parts_outside_the_store_wide_lease_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every lease and release waits on the lease lock, so a build validates before it (IO-R06)."""
    import pyarrow.parquet as pq

    store = SourceCacheStore(tmp_path)
    other = _identity(path="data/other.parquet", format="parquet")
    store.build(other, _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()), context=_context())
    identity = _identity(path="data/input.parquet", format="parquet")
    builder_threads: set[int] = set()
    lock_held_during_read: list[bool] = []
    reading, release = threading.Event(), threading.Event()
    read_schema = pq.read_schema

    def slow_read_schema(path: Path, *args: object, **kwargs: object) -> object:
        if threading.get_ident() in builder_threads:
            lock_held_during_read.append(store._lease_lock.owned_by_current_thread())
            reading.set()
            assert release.wait(10)
        return read_schema(path, *args, **kwargs)

    def build() -> Any:
        builder_threads.add(threading.get_ident())
        return store.build(
            identity,
            _LazyBuilder(pl.DataFrame({"id": [1, 2]}).lazy()),
            context=_context(),
        )

    def lease_other() -> list[int]:
        with store.lease(other) as leased:
            return leased.lazy_frame.collect()["id"].to_list()

    monkeypatch.setattr(pq, "read_schema", slow_read_schema)
    with ThreadPoolExecutor(max_workers=2) as pool:
        built = pool.submit(build)
        try:
            assert reading.wait(10)
            # Another identity's lease, and its release, need the same lock.
            assert pool.submit(lease_other).result(timeout=5) == [1]
        finally:
            release.set()
        generation = built.result(timeout=10)

    assert lock_held_during_read and not any(lock_held_during_read)
    # The published generation is the one the build validated: leasing it reads no part.
    reads = _count_footer_reads(monkeypatch)
    with store.lease(identity) as leased:
        assert leased.generation_id == generation.generation_id
        assert leased.lazy_frame.collect()["id"].to_list() == [1, 2]
    assert reads == []
    assert generation.directory == store.identity_path(identity) / "generations" / (
        generation.generation_id
    )
    assert all(path.parent == generation.directory for path in generation.data_paths)


def test_a_build_cancelled_while_it_waits_for_the_lease_lock_publishes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validation moved before the lock; the cancellation check after it did not."""
    from haute._source_cache import SourceCacheBuildError

    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    first = store.build(
        identity, _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()), context=_context()
    )
    cancelled = threading.Event()
    waiting = threading.Event()
    retiring = store._retiring

    @contextlib.contextmanager
    def announced_retiring() -> Iterator[list[Path]]:
        if threading.current_thread() is not threading.main_thread():
            waiting.set()
        with retiring() as retired:
            yield retired

    def refresh() -> Any:
        return store.build(
            identity,
            _LazyBuilder(pl.DataFrame({"id": [2]}).lazy()),
            context=SourceCacheBuildContext(
                profile=ExecutionProfile.LAZY_SINK,
                build_class="bounded",
                cancellation=cancelled,
            ),
            refresh=True,
        )

    monkeypatch.setattr(store, "_retiring", announced_retiring)
    store._lease_lock.acquire()
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            built = pool.submit(refresh)
            assert waiting.wait(10)
            # Cancelled while it waits for the lock another lease holds.
            cancelled.set()
            store._lease_lock.release()
            with pytest.raises(SourceCacheBuildError, match="cancelled"):
                built.result(timeout=10)
    finally:
        if store._lease_lock.owned_by_current_thread():
            store._lease_lock.release()

    assert store.open_generation(identity).generation_id == first.generation_id
    assert [path.name for path in (store.identity_path(identity) / "generations").iterdir()] == [
        first.generation_id
    ]


def test_a_retirement_failure_after_publication_keeps_the_published_generation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The failure surfaces, but what was published stays current and validated."""
    store = SourceCacheStore(tmp_path, retire_grace_seconds=0)
    identity = _identity(path="data/input.parquet", format="parquet")
    store.build(identity, _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()), context=_context())

    def failing_retirement(_identity: SourceCacheIdentity) -> None:
        raise OSError("retirement failed")

    monkeypatch.setattr(store, "retire_unleased", failing_retirement)
    with pytest.raises(OSError, match="retirement failed"):
        store.build(
            identity,
            _LazyBuilder(pl.DataFrame({"id": [2]}).lazy()),
            context=_context(),
            refresh=True,
        )
    monkeypatch.undo()

    reads = _count_footer_reads(monkeypatch)
    with store.lease(identity) as leased:
        assert leased.lazy_frame.collect()["id"].to_list() == [2]
    assert reads == []


def test_a_generation_whose_part_changed_is_validated_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    generation = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1, 2]}).lazy()),
        context=_context(),
    )
    with store.lease(identity):
        pass
    reads = _count_footer_reads(monkeypatch)
    part = generation.data_paths[0]
    stat = part.stat()
    os.utime(part, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    with store.lease(identity):
        pass

    assert part in reads


def test_a_generation_whose_footer_check_failed_fails_every_later_lease(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only a generation that passed its footer checks is remembered as described."""
    import pyarrow.parquet as pq

    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1, 2]}).lazy()),
        context=_context(),
    )
    store._described_generations.clear()
    read_metadata = pq.read_metadata
    footers_fail = True

    def failing_metadata(path: Path, *args: object, **kwargs: object) -> object:
        if footers_fail:
            raise OSError("unreadable footer")
        return read_metadata(path, *args, **kwargs)

    monkeypatch.setattr(pq, "read_metadata", failing_metadata)
    for _ in range(2):
        with pytest.raises(OSError, match="unreadable footer"):
            with store.lease(identity):
                pass
    footers_fail = False
    with store.lease(identity) as leased:
        assert leased.lazy_frame.collect()["id"].to_list() == [1, 2]


def test_a_described_generation_whose_metadata_changed_is_read_and_refused(
    tmp_path: Path,
) -> None:
    """The described memo trusts a generation only for the row counts it agreed with."""
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    generation = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1, 2]}).lazy()),
        context=_context(),
    )
    with store.lease(identity):
        pass
    metadata_path = tmp_path / generation.metadata_path.relative_to(tmp_path)
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["parts"][0]["row_count"] += 1
    metadata["row_count"] += 1
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

    with pytest.raises(source_cache_module.SourceCacheCorruptError):
        with store.lease(identity):
            pass


def test_a_fresh_token_file_another_process_holds_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SourceCacheStore(tmp_path)
    closed: list[bool] = []
    real_open = source_cache_module._open_lock_file

    def tracked_open(path: Path) -> Any:
        handle = real_open(path)
        real_close = handle.close

        def close() -> None:
            closed.append(True)
            real_close()

        handle.close = close
        return handle

    monkeypatch.setattr(source_cache_module, "_open_lock_file", tracked_open)
    monkeypatch.setattr(source_cache_module, "_acquire_file_lock", lambda *_a, **_k: False)

    with pytest.raises(RuntimeError, match="already locked"):
        store._own_token()

    assert closed == [True]
    assert store._coordination.token is None


def test_transient_generation_access_error_is_not_reported_as_corruption(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    generation = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )
    original_read_text = Path.read_text

    def fail_metadata_read(path: Path, *args: object, **kwargs: object) -> str:
        if path == generation.metadata_path:
            raise PermissionError("temporarily locked")
        return original_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", fail_metadata_read)

    with pytest.raises(PermissionError, match="temporarily locked"):
        store.open_generation(identity)


@pytest.mark.parametrize("generation_id", ["../../outside", "not-a-generation-id"])
def test_current_pointer_rejects_malformed_generation_ids(
    tmp_path: Path,
    generation_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    pointer = tmp_path / store.identity_path(identity).relative_to(tmp_path) / "current.json"
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(
        json.dumps(
            {
                "identity_digest": identity.digest,
                "generation_id": generation_id,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        store,
        "_metadata_from_path",
        lambda *_args, **_kwargs: pytest.fail(
            "malformed generation id reached filesystem path construction"
        ),
    )

    with pytest.raises(SourceCacheCorruptError):
        store.open_generation(identity)


def test_failed_refresh_preserves_previous_current_generation(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    first = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )

    class _FailingBuilder:
        def build(self, context: SourceCacheBuildContext) -> pl.LazyFrame:
            context.checkpoint()
            raise RuntimeError("connector failed")

    with pytest.raises(RuntimeError, match="connector failed"):
        store.build(identity, _FailingBuilder(), context=_context(), refresh=True)

    current = store.open_generation(identity)
    assert current.generation_id == first.generation_id
    assert current.lazy_frame.collect()["id"].to_list() == [1]
    assert not any(store.identity_path(identity).glob(".staging-*"))


def test_low_disk_refresh_refuses_before_builder_and_preserves_current_generation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    first = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )

    class _MustNotBuild:
        calls = 0

        def build(self, context: SourceCacheBuildContext) -> pl.LazyFrame:
            self.calls += 1
            return pl.DataFrame({"id": [2]}).lazy()

    builder = _MustNotBuild()
    actual_usage = shutil.disk_usage(tmp_path)
    monkeypatch.setattr(
        "haute._file_ops.shutil.disk_usage",
        lambda _directory: actual_usage._replace(free=65_535),
    )

    with pytest.raises(OSError) as exc_info:
        store.build(identity, builder, context=_context(), refresh=True)

    assert exc_info.value.errno == errno.ENOSPC
    assert builder.calls == 0
    current = store.open_generation(identity)
    assert current.generation_id == first.generation_id
    assert current.lazy_frame.collect()["id"].to_list() == [1]
    assert not any(store.identity_path(identity).glob(".staging-*"))


def test_low_disk_second_arrow_batch_removes_staging_and_preserves_current_generation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/batches.parquet", format="parquet")
    first = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )
    yielded = 0

    def batches() -> Iterator[pa.Table]:
        nonlocal yielded
        for value in (2, 3):
            yielded += 1
            yield pa.table({"id": [value]})

    class _IteratorBuilder:
        def build(self, context: SourceCacheBuildContext) -> Iterator[pa.Table]:
            return batches()

    actual_usage = shutil.disk_usage(tmp_path)
    checks = 0

    def disk_usage(_directory: Path):
        nonlocal checks
        checks += 1
        free = actual_usage.free if checks < 3 else 65_535
        return actual_usage._replace(free=free)

    monkeypatch.setattr("haute._file_ops.shutil.disk_usage", disk_usage)

    with pytest.raises(OSError) as exc_info:
        store.build(identity, _IteratorBuilder(), context=_context(), refresh=True)

    assert exc_info.value.errno == errno.ENOSPC
    assert checks == 3
    assert yielded == 2
    assert store.open_generation(identity).generation_id == first.generation_id
    assert not any(store.identity_path(identity).glob(".staging-*"))


def test_failed_staged_generation_validation_preserves_previous_pointer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    first = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )
    original_metadata_from_path = store._metadata_from_path

    def reject_new_generation(
        candidate_identity: SourceCacheIdentity,
        generation_id: str,
        **kwargs: Any,
    ):
        if generation_id != first.generation_id:
            raise SourceCacheCorruptError("staged generation did not validate")
        return original_metadata_from_path(candidate_identity, generation_id, **kwargs)

    monkeypatch.setattr(store, "_metadata_from_path", reject_new_generation)
    with pytest.raises(SourceCacheCorruptError, match="did not validate"):
        store.build(
            identity,
            _LazyBuilder(pl.DataFrame({"id": [2]}).lazy()),
            context=_context(),
            refresh=True,
        )
    monkeypatch.setattr(store, "_metadata_from_path", original_metadata_from_path)

    current = store.open_generation(identity)
    assert current.generation_id == first.generation_id
    assert current.lazy_frame.collect()["id"].to_list() == [1]
    identity_dir = store.identity_path(identity)
    assert [path.name for path in (identity_dir / "generations").iterdir()] == [first.generation_id]
    assert not list(identity_dir.glob(".staging-*"))


def test_same_identity_build_is_single_flight(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    entered = threading.Event()
    release = threading.Event()

    class _BlockingBuilder:
        calls = 0

        def build(self, context: SourceCacheBuildContext) -> pl.LazyFrame:
            self.calls += 1
            entered.set()
            assert release.wait(timeout=5)
            return pl.DataFrame({"id": [1]}).lazy()

    builder = _BlockingBuilder()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(
            contextvars.copy_context().run, store.build, identity, builder, context=_context()
        )
        assert entered.wait(timeout=5)
        second = pool.submit(
            contextvars.copy_context().run, store.build, identity, builder, context=_context()
        )
        release.set()
        first_generation = first.result(timeout=5)
        second_generation = second.result(timeout=5)

    assert builder.calls == 1
    assert second_generation.generation_id == first_generation.generation_id


def test_different_identities_build_concurrently(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    barrier = threading.Barrier(2)

    class _BarrierBuilder:
        def __init__(self, value: int) -> None:
            self.value = value

        def build(self, context: SourceCacheBuildContext) -> pl.LazyFrame:
            barrier.wait(timeout=5)
            return pl.DataFrame({"id": [self.value]}).lazy()

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(
            contextvars.copy_context().run,
            store.build,
            _identity(path="a.parquet"),
            _BarrierBuilder(1),
            context=_context(),
        )
        b = pool.submit(
            contextvars.copy_context().run,
            store.build,
            _identity(path="b.parquet"),
            _BarrierBuilder(2),
            context=_context(),
        )
        assert a.result(timeout=5).generation_id != b.result(timeout=5).generation_id


def test_clear_retires_leased_generation_until_release(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    generation = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1, 2]}).lazy()),
        context=_context(),
    )

    with store.lease(identity) as leased:
        store.clear(identity)
        assert store.status(identity).state == "missing"
        assert generation.data_paths[0].exists()
        assert leased.lazy_frame.collect()["id"].to_list() == [1, 2]

    assert not generation.directory.exists()


def test_leases_are_shared_across_store_instances_for_the_same_root(tmp_path: Path) -> None:
    reader_store = SourceCacheStore(tmp_path)
    publisher_store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/input.parquet", format="parquet")
    generation = publisher_store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1, 2]}).lazy()),
        context=_context(),
    )

    with reader_store.lease(identity) as leased:
        publisher_store.clear(identity)
        assert publisher_store.status(identity).state == "missing"
        assert generation.data_paths[0].exists()
        assert leased.lazy_frame.collect()["id"].to_list() == [1, 2]

    assert not generation.directory.exists()


def test_input_cache_keeps_datasets_without_byte_or_entry_budgets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HAUTE_INPUT_CACHE_MAX_BYTES", "1")
    monkeypatch.setenv("HAUTE_INPUT_CACHE_MAX_GENERATIONS", "1")
    store = SourceCacheStore(tmp_path)
    identities = [_identity(path=f"input-{i}.csv") for i in range(2)]
    for i, identity in enumerate(identities):
        store.build(identity, _LazyBuilder(pl.DataFrame({"id": [i]}).lazy()), context=_context())
    for i, identity in enumerate(identities):
        with store.lease(identity) as leased:
            assert leased.lazy_frame.collect()["id"].to_list() == [i]
    store.clear(identities[0])
    assert store.status(identities[0]).state == "missing"
    assert store.status(identities[1]).state == "ready"


def test_refresh_reclaims_an_unleased_superseded_generation(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path, retire_grace_seconds=0)
    identity = _identity(path="refreshable.parquet")
    first = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )

    second = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [2]}).lazy()),
        context=_context(),
        refresh=True,
    )

    assert second.generation_id != first.generation_id
    assert not first.directory.exists()
    assert store.open_generation(identity).lazy_frame.collect()["id"].to_list() == [2]


def test_new_identity_publishes_while_an_existing_snapshot_is_leased(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    pinned = _identity(path="pinned.parquet")
    replacement = _identity(path="replacement.parquet")
    store.build(
        pinned,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )

    with store.lease(pinned):
        store.build(
            replacement,
            _LazyBuilder(pl.DataFrame({"id": [2]}).lazy()),
            context=_context(),
        )
        assert store.status(pinned).state == "ready"
    assert store.status(pinned).state == "ready"
    assert store.status(replacement).state == "ready"


def test_store_startup_preserves_unproven_cross_process_staging_and_generations(
    tmp_path: Path,
) -> None:
    identity_root = tmp_path / ".haute_cache" / "inputs" / "abandoned"
    staging = identity_root / ".staging-dead"
    generation = identity_root / "generations" / "unpublished"
    staging.mkdir(parents=True)
    generation.mkdir(parents=True)
    (staging / "partial.parquet").write_bytes(b"partial")
    (generation / "data.parquet").write_bytes(b"unpublished")

    subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from haute._source_cache import SourceCacheStore; "
                f"SourceCacheStore({str(tmp_path)!r})"
            ),
        ],
        check=True,
    )

    assert staging.exists()
    assert generation.exists()


def test_store_startup_reclaims_only_stale_staging(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inputs = tmp_path / ".haute_cache" / "inputs" / "identity"
    stale = inputs / ".staging-stale"
    recent = inputs / ".staging-recent"
    generation = inputs / "generations" / str(uuid.uuid4())
    stale.mkdir(parents=True)
    recent.mkdir(parents=True)
    generation.mkdir(parents=True)
    stale_file = stale / "data.parquet"
    recent_file = recent / "data.parquet"
    stale_file.write_bytes(b"stale")
    recent_file.write_bytes(b"recent")
    (generation / "data.parquet").write_bytes(b"published")
    old = time.time() - 120
    os.utime(stale_file, (old, old))
    os.utime(stale, (old, old))
    monkeypatch.setenv("HAUTE_INPUT_CACHE_STAGING_MAX_AGE_SECONDS", "60")

    SourceCacheStore(tmp_path)

    assert not stale.exists()
    assert recent.exists()
    assert generation.exists()


def test_store_startup_preserves_staging_when_reclamation_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    staging = tmp_path / ".haute_cache" / "inputs" / "identity" / ".staging-temporarily-locked"
    staging.mkdir(parents=True)
    partial = staging / "data.parquet"
    partial.write_bytes(b"partial")
    old = time.time() - 120
    os.utime(partial, (old, old))
    os.utime(staging, (old, old))
    monkeypatch.setenv("HAUTE_INPUT_CACHE_STAGING_MAX_AGE_SECONDS", "60")

    def fail_reclamation(_path: Path) -> None:
        raise PermissionError("temporarily locked")

    monkeypatch.setattr("haute._source_cache.shutil.rmtree", fail_reclamation)

    SourceCacheStore(tmp_path)

    assert staging.exists()


def test_a_process_reclaims_staging_at_most_once_per_interval(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reclaiming staging globs every identity, so a process does it once per interval."""
    clock = [1000.0]
    monkeypatch.setattr(source_cache_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setenv("HAUTE_INPUT_CACHE_STAGING_MAX_AGE_SECONDS", "600")
    SourceCacheStore(tmp_path)
    staging = tmp_path / ".haute_cache" / "inputs" / "identity" / ".staging-abandoned"
    staging.mkdir(parents=True)
    old = time.time() - 3600
    os.utime(staging, (old, old))

    clock[0] += source_cache_module._STAGING_SWEEP_INTERVAL_SECONDS - 1
    SourceCacheStore(tmp_path)
    assert staging.exists()

    clock[0] += 1
    SourceCacheStore(tmp_path)
    assert not staging.exists()


def test_a_token_whose_file_was_swept_before_it_locked_is_replaced(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SourceCacheStore(tmp_path)
    real_check = source_cache_module._path_names_handle
    checked: list[Path] = []

    def swept_once(path: Path, handle: Any) -> bool:
        checked.append(path)
        return len(checked) > 1 and real_check(path, handle)

    monkeypatch.setattr(source_cache_module, "_path_names_handle", swept_once)

    token = store._own_token()

    assert len(checked) == 2 and checked[0].stem != token
    assert checked[1] == store._processes_dir / f"{token}.lock"
    assert store._token_alive(token)


def _dead_token_file(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{'f' * source_cache_module._TOKEN_LENGTH}.lock"
    path.write_bytes(b"\0")
    old = time.time() - 3600
    os.utime(path, (old, old))
    return path


def test_the_token_sweep_removes_a_dead_token_while_holding_its_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An owner that locks the file meanwhile gets the lock only after it is gone."""
    from haute._file_lock import FileLock

    dead = _dead_token_file(tmp_path / ".haute_cache" / "inputs" / ".processes")
    real_unlink = Path.unlink
    held_while_removed: list[bool] = []

    def observed_unlink(path: Path, missing_ok: bool = False) -> None:
        if path == dead and os.name != "nt":
            held_while_removed.append(FileLock(path).acquire(blocking=False) is False)
        real_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", observed_unlink)

    SourceCacheStore(tmp_path)

    assert not dead.exists()
    assert held_while_removed == ([] if os.name == "nt" else [True])


def test_the_token_sweep_never_removes_through_a_linked_directory(tmp_path: Path) -> None:
    outside = _dead_token_file(tmp_path / "outside")
    inputs = tmp_path / "project" / ".haute_cache" / "inputs"
    inputs.mkdir(parents=True)
    if os.name == "nt":
        # A junction: a folder symlink needs a privilege Windows withholds by default.
        import _winapi

        _winapi.CreateJunction(str(outside.parent), str(inputs / ".processes"))
    else:
        (inputs / ".processes").symlink_to(outside.parent, target_is_directory=True)

    SourceCacheStore(tmp_path / "project")

    assert outside.exists()


def test_the_token_sweep_leaves_entries_that_are_not_live_tokens_it_can_judge(
    tmp_path: Path,
) -> None:
    processes = tmp_path / ".haute_cache" / "inputs" / ".processes"
    processes.mkdir(parents=True)
    not_a_token = processes / "not-a-token.lock"
    not_a_token.write_bytes(b"\0")
    target = tmp_path / "elsewhere.lock"
    target.write_bytes(b"\0")
    linked = processes / f"{'a' * source_cache_module._TOKEN_LENGTH}.lock"
    try:
        linked.symlink_to(target)
    except OSError:  # Windows withholds the symlink privilege by default (WinError 1314)
        pytest.skip("a file symlink needs a privilege this platform withholds")
    old = time.time() - 3600
    for path in (not_a_token, target):
        os.utime(path, (old, old))
    os.utime(linked, (old, old), follow_symlinks=False)

    SourceCacheStore(tmp_path)

    assert not_a_token.exists() and linked.is_symlink() and target.exists()


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf"])
def test_store_rejects_non_positive_or_non_finite_staging_age(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv("HAUTE_INPUT_CACHE_STAGING_MAX_AGE_SECONDS", value)

    with pytest.raises(RuntimeError, match="finite number greater than 0"):
        SourceCacheStore(tmp_path)


def test_a_parent_chosen_pair_names_the_staging_directory_and_the_generation(
    tmp_path: Path,
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="pair.parquet")
    generation_id = str(uuid.uuid4())
    context = SourceCacheBuildContext(
        profile=ExecutionProfile.LAZY_SINK,
        build_class="bounded",
        generation_id=generation_id,
        staging_token="0123abcd",
    )
    observed: list[str] = []

    @dataclass
    class _StagingObserver:
        build_class: str = "bounded"

        def build(self, ctx: SourceCacheBuildContext) -> pl.LazyFrame:
            observed.extend(path.name for path in store.identity_path(identity).glob(".staging-*"))
            return pl.DataFrame({"id": [1]}).lazy()

    generation = store.build(identity, _StagingObserver(), context=context)

    # Eight hex characters, not a full UUID: the staging path stays inside
    # Windows' traditional limit beneath long temporary roots.
    assert observed == [".staging-0123abcd"]
    assert generation.generation_id == generation_id
    assert generation.directory.name == generation_id
    assert not list(store.identity_path(identity).glob(".staging-*"))


@pytest.mark.parametrize("past_the_limit", [True, False])
def test_a_generation_windows_could_not_open_is_refused_before_it_is_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, past_the_limit: bool
) -> None:
    """A generation is built in a staging folder 32 characters shorter than its own and
    renamed into place, so one past Windows' path limit (long paths off) published files no
    read could open, and each read took it for missing or corrupt. It is refused as too long
    before its build reads anything; one at the limit builds."""
    from haute import _file_ops

    store = SourceCacheStore(tmp_path)
    identity = _identity(path="deep.parquet")
    generation_id = str(uuid.uuid4())
    metadata = store.identity_path(identity) / "generations" / generation_id / "meta.json"
    # The longest path the generation's folder holds: its metadata, as a redescription
    # rewrites it under a longer staged name.
    longest = max(len(os.path.abspath(path)) for path in _file_ops.atomic_write_names(metadata))
    monkeypatch.setattr(_file_ops, "_IS_WINDOWS", True)
    monkeypatch.setattr(_file_ops, "windows_long_paths_enabled", lambda: False)
    monkeypatch.setattr(
        _file_ops, "WINDOWS_MAX_PATH_CHARS", longest - 1 if past_the_limit else longest
    )
    builder = _LazyBuilder(pl.DataFrame({"id": [1]}).lazy())
    context = SourceCacheBuildContext(
        profile=ExecutionProfile.LAZY_SINK,
        build_class="bounded",
        generation_id=generation_id,
        staging_token="0123abcd",
    )

    if not past_the_limit:
        assert store.build(identity, builder, context=context).generation_id == generation_id
        return
    with pytest.raises(_file_ops.PathTooLongError) as refused:
        store.build(identity, builder, context=context)

    assert len(refused.value.filename) == longest
    assert Path(refused.value.filename).parent == metadata.parent
    assert builder.calls == 0
    assert store.status(identity).state == "missing"


@pytest.mark.parametrize(
    ("generation_id", "staging_token"),
    [("00000000-0000-4000-8000-000000000001", None), (None, "0123abcd")],
)
def test_a_build_context_carrying_only_one_of_the_pair_is_rejected(
    generation_id: str | None,
    staging_token: str | None,
) -> None:
    with pytest.raises(ValueError, match="set together or not at all"):
        SourceCacheBuildContext(
            profile=ExecutionProfile.LAZY_SINK,
            build_class="bounded",
            generation_id=generation_id,
            staging_token=staging_token,
        )


def test_reconcile_reports_published_for_the_current_generation(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="published.parquet")
    generation = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )

    assert store.reconcile_unpublished(identity, generation.generation_id, "0123abcd") == (
        "published"
    )
    assert store.open_generation(identity).generation_id == generation.generation_id


def test_reconcile_removes_only_the_named_generation_and_staging(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="orphan.parquet")
    current = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )
    identity_dir = store.identity_path(identity)
    orphan_id = str(uuid.uuid4())
    orphan = identity_dir / "generations" / orphan_id
    orphan.mkdir(parents=True)
    mine = identity_dir / ".staging-0123abcd"
    mine.mkdir()
    theirs = identity_dir / ".staging-89abcdef"
    theirs.mkdir()

    assert store.reconcile_unpublished(identity, orphan_id, "0123abcd") == "discarded_generation"

    assert not orphan.exists()
    assert not mine.exists()
    assert theirs.exists()
    assert store.open_generation(identity).generation_id == current.generation_id


def test_reconcile_discards_a_lone_staging_directory_and_otherwise_reports_absent(
    tmp_path: Path,
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="staging-only.parquet")
    identity_dir = store.identity_path(identity)
    identity_dir.mkdir(parents=True, exist_ok=True)
    staging = identity_dir / ".staging-0123abcd"
    staging.mkdir()
    generation_id = str(uuid.uuid4())

    assert store.reconcile_unpublished(identity, generation_id, "0123abcd") == "discarded_staging"
    assert not staging.exists()
    assert store.reconcile_unpublished(identity, generation_id, "0123abcd") == "absent"


# ---------------------------------------------------------------------------
# Polars dtype spellings are a persisted format
# ---------------------------------------------------------------------------

# ``str(dtype)`` is what a source-cache generation stores in its metadata
# (compared verbatim on read; a mismatch reports the generation as corrupt)
# and what ``haute._polars_dtypes.dtype_to_spec`` falls back to for scalar
# dtypes (read back through ``getattr(pl, key)``). Polars documents neither
# repr as stable. Generated on polars 1.39.3; unchanged on 1.44.2. If an entry moves, every
# existing source-cache generation reports as corrupt on the new polars and a
# node config carrying the old spelling may fail to parse: that is a
# migration decision to take, not a table to regenerate. The zoned Datetime
# is the entry most likely to move.
_POLARS_DTYPE_SPELLINGS: tuple[tuple[pl.DataType | type[pl.DataType], str], ...] = (
    (pl.Int8, "Int8"),
    (pl.Int16, "Int16"),
    (pl.Int32, "Int32"),
    (pl.Int64, "Int64"),
    (pl.UInt8, "UInt8"),
    (pl.UInt16, "UInt16"),
    (pl.UInt32, "UInt32"),
    (pl.UInt64, "UInt64"),
    (pl.Float32, "Float32"),
    (pl.Float64, "Float64"),
    (pl.Boolean, "Boolean"),
    (pl.String, "String"),
    (pl.Date, "Date"),
    (pl.Time, "Time"),
    (pl.Datetime("us"), "Datetime(time_unit='us', time_zone=None)"),
    (pl.Datetime("ms", "Europe/London"), "Datetime(time_unit='ms', time_zone='Europe/London')"),
    (pl.Duration("us"), "Duration(time_unit='us')"),
    (pl.Decimal(10, 2), "Decimal(precision=10, scale=2)"),
    (pl.List(pl.Int64), "List(Int64)"),
    (pl.Struct({"a": pl.Int64, "b": pl.String}), "Struct({'a': Int64, 'b': String})"),
    (pl.Categorical, "Categorical"),
    (pl.Enum(["x", "y"]), "Enum(categories=['x', 'y'])"),
)


def test_polars_dtype_spellings_match_the_persisted_golden_table() -> None:
    moved = [
        f"{expected!r} -> {str(dtype)!r}"
        for dtype, expected in _POLARS_DTYPE_SPELLINGS
        if str(dtype) != expected
    ]
    assert not moved, (
        f"polars {pl.__version__} changed str() of a dtype: {moved}. Every existing "
        "source-cache generation will now report as corrupt and a node config carrying "
        "the old spelling may fail to parse. Decide the migration deliberately; do not "
        "regenerate this table."
    )


# ---------------------------------------------------------------------------
# Superseded generations are retired only after a reader grace period
# ---------------------------------------------------------------------------


def test_a_superseded_generation_survives_its_retirement_grace(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path, retire_grace_seconds=1800)
    identity = _identity(path="graced.parquet")
    first = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )

    second = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [2]}).lazy()),
        context=_context(),
        refresh=True,
    )

    assert second.generation_id != first.generation_id
    # A reader in another process may still be scanning it: leases are
    # process-local, so only the grace protects that scan.
    assert first.directory.is_dir()
    assert pl.scan_parquet(first.data_paths).collect()["id"].to_list() == [1]


def test_a_zero_grace_retires_a_superseded_generation_immediately(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path, retire_grace_seconds=0)
    identity = _identity(path="ungraced.parquet")
    first = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )

    store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [2]}).lazy()),
        context=_context(),
        refresh=True,
    )

    assert not first.directory.exists()


def test_clear_reclaims_a_graced_generation(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path, retire_grace_seconds=1800)
    identity = _identity(path="cleared.parquet")
    first = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )
    store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [2]}).lazy()),
        context=_context(),
        refresh=True,
    )
    assert first.directory.is_dir()

    store.clear(identity)

    assert not any((store.identity_path(identity) / "generations").glob("*"))


@contextlib.contextmanager
def _held_open(monkeypatch: pytest.MonkeyPatch, part: Path) -> Iterator[None]:
    """Hold *part* open as a reader on Windows does.

    Windows refuses to delete a file another handle has open, and to rename a
    directory that holds one. POSIX allows both, so both refusals are simulated.
    """
    held = part.resolve()
    real_rename, real_unlink = os.rename, os.unlink

    def in_use(path: object) -> PermissionError:
        return PermissionError(errno.EACCES, "the file is open in another process", str(path))

    def rename(source: str | Path, target: str | Path) -> None:
        if held.is_relative_to(Path(source).resolve()):
            raise in_use(source)
        real_rename(source, target)

    def unlink(path: str | Path, *, dir_fd: int | None = None) -> None:
        if dir_fd is None:
            refused = Path(path).resolve() == held
        else:
            # shutil.rmtree deletes through a descriptor of the parent directory.
            refused = Path(path).name == held.name and os.path.samestat(
                os.fstat(dir_fd), held.parent.stat()
            )
        if refused:
            raise in_use(path)
        real_unlink(path, dir_fd=dir_fd)

    with monkeypatch.context() as patched:
        patched.setattr(os, "rename", rename)
        patched.setattr(os, "unlink", unlink)
        yield


@pytest.mark.parametrize("retirement", ["refresh", "clear"])
def test_a_part_a_reader_holds_open_defers_retirement_to_the_next_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, retirement: str
) -> None:
    """A retirement never leaves a half-deleted generation, whatever a reader holds open.

    The generation is renamed out of selection under the lease lock and deleted
    after it. A reader's open part refuses the rename, so the generation stays
    whole and unpointed, and the next retirement completes it.
    """
    store = SourceCacheStore(tmp_path, retire_grace_seconds=0)
    identity = _identity(path="held.parquet")
    first = store.build(
        identity, _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()), context=_context()
    )
    files = sorted(path.name for path in first.directory.iterdir())

    def retire() -> None:
        if retirement == "refresh":
            store.build(
                identity,
                _LazyBuilder(pl.DataFrame({"id": [2]}).lazy()),
                context=_context(),
                refresh=True,
            )
        else:
            store.clear(identity)

    with _held_open(monkeypatch, first.data_paths[0]):
        retire()
        assert sorted(path.name for path in first.directory.iterdir()) == files

    retire()

    assert not first.directory.exists()
    assert not list(store.identity_path(identity).glob(".retired-*"))
    assert store.status(identity).state == ("ready" if retirement == "refresh" else "missing")


def test_a_retired_directory_whose_delete_failed_is_swept_when_a_process_opens_the_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rename took the generation out of selection; its files go at the next start."""
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="swept.parquet")
    store.build(identity, _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()), context=_context())
    identity_dir = tmp_path / store.identity_path(identity).relative_to(tmp_path)
    warnings: list[str] = []
    monkeypatch.setattr(
        source_cache_module.logger, "warning", lambda event, **_fields: warnings.append(event)
    )
    with monkeypatch.context() as undeletable:
        undeletable.setattr(
            "haute._source_cache.shutil.rmtree", lambda path, ignore_errors=False: None
        )
        store.clear(identity)
    [leftover] = identity_dir.glob(".retired-*")
    assert warnings == ["source_cache_retired_delete_failed"]
    assert store.status(identity).state == "missing"
    # Named like one, but not a retired directory: not the sweep's to remove.
    stray = identity_dir / ".retired-notes.txt"
    stray.write_text("kept", encoding="utf-8")
    SourceCacheStore._coordination_by_root.clear()  # a new process

    SourceCacheStore(tmp_path)

    assert not leftover.exists()
    assert stray.read_text(encoding="utf-8") == "kept"


def test_a_generation_removed_while_it_is_retired_counts_as_retired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another actor deleting a generation between its listing and its rename is no error."""
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="raced.parquet")
    generation = store.build(
        identity, _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()), context=_context()
    )
    holders = store._has_live_holders_locked

    def removed_meanwhile(generation_dir: Path) -> bool:
        held = holders(generation_dir)
        shutil.rmtree(generation_dir)
        return held

    monkeypatch.setattr(store, "_has_live_holders_locked", removed_meanwhile)

    store.clear(identity)

    assert not generation.directory.exists()
    assert not list(store.identity_path(identity).glob(".retired-*"))
    assert store.status(identity).state == "missing"


def test_reconcile_keeps_a_generation_this_process_leases(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="leased-reconcile.parquet")
    generation = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )

    with store.lease(identity) as leased:
        # The pointer has moved on, but this process still reads the generation.
        store._pointer_path(identity).unlink()
        outcome = store.reconcile_unpublished(identity, leased.generation_id, "0123abcd")
        assert outcome == "absent"
        assert generation.data_paths[0].exists()


def test_reconcile_reports_a_removal_that_left_its_directory_behind(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="unremovable.parquet")
    identity_dir = store.identity_path(identity)
    generation_id = str(uuid.uuid4())
    (identity_dir / "generations" / generation_id).mkdir(parents=True)

    monkeypatch.setattr(
        "haute._source_cache.shutil.rmtree",
        lambda path, ignore_errors=False: None,
    )

    assert store.reconcile_unpublished(identity, generation_id, "0123abcd") == "unremovable"


# ---------------------------------------------------------------------------
# Generation hardening (ported from the deleted Explore persistent store) and
# named-generation leases.
# ---------------------------------------------------------------------------


def _published(tmp_path: Path) -> tuple[SourceCacheStore, SourceCacheIdentity, Path]:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/hardening.parquet", format="parquet")
    generation = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1, 2]}).lazy()),
        context=_context(),
    )
    return store, identity, generation.directory


@pytest.mark.parametrize("link_kind", ["hard_link", "symbolic_link"])
def test_linked_generation_artifact_is_corrupt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    link_kind: str,
) -> None:
    import stat

    store, identity, generation_dir = _published(tmp_path)
    data_path = generation_dir / "part-00000.parquet"
    original_lstat = Path.lstat

    def linked_lstat(path: Path):
        result = original_lstat(path)
        if path != data_path:
            return result
        values = list(result)
        if link_kind == "hard_link":
            values[stat.ST_NLINK] = 2
        else:
            values[stat.ST_MODE] = stat.S_IFLNK | 0o777
        return os.stat_result(values)

    monkeypatch.setattr(Path, "lstat", linked_lstat)
    store._verified_generations.clear()

    with pytest.raises(SourceCacheCorruptError):
        store.open_generation(identity)
    assert store.status(identity).state == "corrupt"


def test_partial_generation_without_data_is_corrupt(tmp_path: Path) -> None:
    store, identity, generation_dir = _published(tmp_path)
    (generation_dir / "part-00000.parquet").unlink()

    with pytest.raises(SourceCacheCorruptError):
        store.open_generation(identity)


def test_generation_validation_rejects_windows_reparse_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import stat
    from types import SimpleNamespace

    generation = tmp_path / "generation"
    generation.mkdir()
    metadata = generation / "meta.json"
    data = generation / "data.parquet"
    metadata.write_text("{}", encoding="utf-8")
    data.write_bytes(b"parquet")
    original_lstat = Path.lstat

    def reparse_lstat(path: Path):
        if path == generation:
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_nlink=1, st_file_attributes=0x400)
        return original_lstat(path)

    monkeypatch.setattr(Path, "lstat", reparse_lstat)

    with pytest.raises(ValueError, match="plain directory"):
        _validate_generation_files(generation, metadata, data)


@pytest.mark.parametrize("case", ["artifact_nonregular", "generation_escape", "artifact_escape"])
def test_generation_validation_rejects_escaped_or_nonregular_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    import stat
    from types import SimpleNamespace

    generation = tmp_path / "generation"
    generation.mkdir()
    metadata = generation / "meta.json"
    data = generation / "data.parquet"
    metadata.write_text("{}", encoding="utf-8")
    data.write_bytes(b"parquet")
    original_lstat = Path.lstat
    original_resolve = Path.resolve

    if case == "artifact_nonregular":

        def nonregular_lstat(path: Path):
            if path == data:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_nlink=1, st_file_attributes=0)
            return original_lstat(path)

        monkeypatch.setattr(Path, "lstat", nonregular_lstat)
    else:
        outside = tmp_path / "outside"
        outside.mkdir()
        escaped = outside / "artifact"
        escaped.write_bytes(b"outside")
        escaped_generation = outside / "generation"
        escaped_generation.mkdir()

        def escaped_resolve(path: Path, *, strict: bool = False) -> Path:
            if case == "generation_escape" and path == generation:
                return escaped_generation
            if case == "artifact_escape" and path == data:
                return escaped
            return original_resolve(path, strict=strict)

        monkeypatch.setattr(Path, "resolve", escaped_resolve)

    with pytest.raises(ValueError, match="non-regular|escapes"):
        _validate_generation_files(generation, metadata, data)


def test_lease_generation_reads_a_named_non_current_generation(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path, retire_grace_seconds=0)
    identity = _identity(path="data/named.parquet", format="parquet")
    first = store.build(
        identity, _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()), context=_context()
    )

    with store.lease_generation(identity, first.generation_id) as leased:
        store.build(
            identity,
            _LazyBuilder(pl.DataFrame({"id": [2]}).lazy()),
            context=_context(),
            refresh=True,
        )
        assert leased.generation_id == first.generation_id
        assert store.open_generation(identity).generation_id != first.generation_id
        assert leased.lazy_frame.collect()["id"].to_list() == [1]

    assert not first.directory.exists()
    with pytest.raises(SourceCacheGenerationMissingError):
        with store.lease_generation(identity, first.generation_id):
            pass


def test_lease_generation_rejects_an_unknown_generation(tmp_path: Path) -> None:
    store, identity, _generation_dir = _published(tmp_path)

    with pytest.raises(SourceCacheGenerationMissingError):
        with store.lease_generation(identity, str(uuid.uuid4())):
            pass


def test_multi_part_generation_publishes_verifies_and_scans_parts_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(STREAMING_CHUNK_SIZE_ENV, raising=False)
    store = SourceCacheStore(tmp_path)
    source_parquet = tmp_path / "source.parquet"
    expected = pl.DataFrame({"id": list(range(10)), "val": [f"v{i}" for i in range(10)]})
    expected.write_parquet(source_parquet)

    identity = _identity(path="source.parquet", format="parquet")
    builder = _LazyBuilder(pl.scan_parquet(source_parquet))

    set_streaming_chunk_size(3)
    generation = store.build(
        identity,
        builder,
        context=_context(),
    )

    assert len(generation.data_paths) == 4
    expected_part_names = [f"part-{i:05d}.parquet" for i in range(4)]
    assert [p.name for p in generation.data_paths] == expected_part_names
    assert generation.metadata.row_count == 10
    assert generation.metadata.size_bytes == sum(p.stat().st_size for p in generation.data_paths)
    meta = json.loads(generation.metadata_path.read_text(encoding="utf-8"))
    assert meta["parts"] == [part.to_dict() for part in generation.metadata.parts]
    assert_frame_equal(generation.lazy_frame.collect(), expected)


def test_a_sliced_build_reports_each_part_as_it_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An Import counts a Parquet source's rows slice by slice, not only at the end."""
    monkeypatch.delenv(STREAMING_CHUNK_SIZE_ENV, raising=False)
    store = SourceCacheStore(tmp_path)
    source_parquet = tmp_path / "source.parquet"
    pl.DataFrame({"id": list(range(10))}).write_parquet(source_parquet)
    identity = _identity(path="source.parquet", format="parquet")
    staging = store.identity_path(identity) / ".staging-0123abcd"
    reported: list[tuple[int, int]] = []

    def progress(rows: int) -> None:
        reported.append((rows, len(list(staging.glob("part-*.parquet")))))

    set_streaming_chunk_size(3)
    store.build(
        identity,
        _LazyBuilder(pl.scan_parquet(source_parquet)),
        context=SourceCacheBuildContext(
            profile=ExecutionProfile.LAZY_SINK,
            build_class="bounded",
            progress=progress,
            generation_id=str(uuid.uuid4()),
            staging_token="0123abcd",
        ),
    )

    # Each part's rows, reported once that part is on disk and before the next.
    assert reported == [(3, 1), (3, 2), (3, 3), (1, 4)]


@pytest.mark.parametrize("corrupt_mode", ["truncate", "flip_byte"])
def test_corrupting_a_later_part_is_corruption(
    tmp_path: Path, corrupt_mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(STREAMING_CHUNK_SIZE_ENV, raising=False)
    store = SourceCacheStore(tmp_path)
    source_parquet = tmp_path / "source.parquet"
    expected = pl.DataFrame({"id": list(range(10)), "val": [f"v{i}" for i in range(10)]})
    expected.write_parquet(source_parquet)

    identity = _identity(path="source.parquet", format="parquet")
    builder = _LazyBuilder(pl.scan_parquet(source_parquet))

    set_streaming_chunk_size(3)
    generation = store.build(
        identity,
        builder,
        context=_context(),
    )

    assert len(generation.data_paths) == 4
    rel_dir = generation.directory.relative_to(tmp_path)
    part_two = tmp_path / rel_dir / "part-00002.parquet"
    content = part_two.read_bytes()
    if corrupt_mode == "truncate":
        part_two.write_bytes(content[: len(content) // 2])
    else:
        corrupted = bytearray(content)
        corrupted[0] ^= 0xFF
        part_two.write_bytes(bytes(corrupted))

    fresh_store = SourceCacheStore(tmp_path)
    with pytest.raises(SourceCacheCorruptError):
        fresh_store.open_generation(identity)


def test_the_published_generation_probe_reads_metadata_and_never_a_part(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from haute import _source_cache

    store = SourceCacheStore(tmp_path)
    identity = _identity(path="data/probed.parquet", format="parquet")
    with pytest.raises(FileNotFoundError):
        store.published_generation_id(identity)

    generation = store.build(
        identity,
        _LazyBuilder(pl.DataFrame({"id": [1]}).lazy()),
        context=_context(),
    )
    store._verified_generations.clear()
    monkeypatch.setattr(
        _source_cache,
        "content_hash",
        lambda _path: pytest.fail("the published-generation probe hashed a part"),
    )
    root = tmp_path.resolve()
    for part in generation.data_paths:
        # A truncated part: verification would refuse it, the probe never opens it.
        (root / part.relative_to(root)).write_bytes(b"not parquet")

    assert store.published_generation_id(identity) == generation.generation_id

    pointer = root / store.identity_path(identity).relative_to(root) / "current.json"
    pointer.write_text("{not json", encoding="utf-8")
    with pytest.raises(source_cache_module.SourceCacheCorruptError):
        store.published_generation_id(identity)

    pointer.write_text(
        json.dumps({"generation_id": str(uuid.uuid4()), "identity_digest": identity.digest}),
        encoding="utf-8",
    )
    with pytest.raises(FileNotFoundError):
        store.published_generation_id(identity)


# ---------------------------------------------------------------------------
# A snapshot carried across Polars versions
# ---------------------------------------------------------------------------


def _recorded(generation_dir: Path) -> dict[str, object]:
    return json.loads((generation_dir / "meta.json").read_text(encoding="utf-8"))


def _as_described_by_polars_1(generation_dir: Path, **columns: str) -> None:
    """Rewrite a generation's metadata as a Haute that recorded no Polars version wrote it."""
    raw = _recorded(generation_dir)
    del raw["polars_version"]
    raw["columns"] = {**raw["columns"], **columns}
    (generation_dir / "meta.json").write_text(json.dumps(raw), encoding="utf-8")


def test_a_snapshot_records_the_polars_that_described_it(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    generation = store.build(
        _identity(path="a.csv"), _LazyBuilder(pl.LazyFrame({"id": [1]})), context=_context()
    )

    assert generation.metadata.polars_version == pl.__version__
    assert _recorded(generation.directory)["polars_version"] == pl.__version__


def test_another_polars_redescribes_a_snapshot_and_keeps_its_data(tmp_path: Path) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="a.csv")
    frame = pl.LazyFrame({"id": [1, 2], "region": ["north", "south"]})
    built = store.build(identity, _LazyBuilder(frame), context=_context())
    _as_described_by_polars_1(built.directory, region="Utf8")
    parts_before = _recorded(built.directory)["parts"]

    status = SourceCacheStore(tmp_path).status(identity)

    assert status.state == "ready"
    assert status.generation is not None
    assert status.generation.generation_id == built.generation_id
    recorded = _recorded(built.directory)
    assert recorded["polars_version"] == pl.__version__
    assert recorded["columns"] == {"id": "Int64", "region": "String"}
    assert recorded["parts"] == parts_before
    assert_frame_equal(status.generation.lazy_frame.collect(), frame.collect())


def test_an_unchanged_polars_reads_a_snapshot_as_it_was_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SourceCacheStore(tmp_path)
    identity = _identity(path="a.csv")
    built = store.build(identity, _LazyBuilder(pl.LazyFrame({"id": [1]})), context=_context())
    written = (built.directory / "meta.json").read_bytes()

    def unexpected(*_args: object) -> None:
        raise AssertionError("an unchanged Polars re-described or re-encoded the snapshot")

    monkeypatch.setattr(SourceCacheStore, "_redescribed", staticmethod(unexpected))
    monkeypatch.setattr(SourceCacheStore, "_reencoded", unexpected)

    for opener in (SourceCacheStore(tmp_path), store):
        assert opener.open_generation(identity).generation_id == built.generation_id
        with opener.lease(identity) as leased:
            assert leased.generation_id == built.generation_id
    assert (built.directory / "meta.json").read_bytes() == written


def _arrow_written_map_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[SourceCacheIdentity, _BatchBuilder, str]:
    """A Databricks snapshot as Haute wrote one before map columns became entries."""
    import haute._source_cache as module

    maps = pa.array(
        [[("a", 1), ("a", 2), ("b", 3)], [("c", 4)]], type=pa.map_(pa.string(), pa.int64())
    )
    builder = _BatchBuilder([pa.table({"id": [1, 2], "m": maps})])
    identity = SourceCacheIdentity(provider="databricks", descriptor={"table": "c.s.policies"})
    with monkeypatch.context() as patched:
        patched.setattr(module, "map_entries_table", lambda table: table)
        built = SourceCacheStore(tmp_path).build(identity, builder, context=_context())
    _as_described_by_polars_1(built.directory, m="List(Struct({'key': String, 'value': Int64}))")
    return identity, builder, built.generation_id


_ENTRIES = [
    [{"key": "a", "value": 1}, {"key": "a", "value": 2}, {"key": "b", "value": 3}],
    [{"key": "c", "value": 4}],
]


def test_another_polars_reencodes_a_snapshot_whose_parts_hold_a_map(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Polars 2 would read the part's map keeping a repeated key's last value."""
    identity, builder, old_id = _arrow_written_map_generation(tmp_path, monkeypatch)
    store = SourceCacheStore(tmp_path)

    generation = store.open_generation(identity)

    assert generation.generation_id != old_id
    assert generation.metadata.polars_version == pl.__version__
    frame = generation.lazy_frame.collect()
    assert frame.schema["m"] == pl.List(pl.Struct({"key": pl.String, "value": pl.Int64}))
    assert frame["m"].to_list() == _ENTRIES
    assert builder.calls == 1, "the provider was fetched again"
    # The copy is current; the old generation retires like any superseded one.
    assert store.published_generation_id(identity) == generation.generation_id


def test_a_lease_under_another_polars_leases_the_reencoded_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity, builder, old_id = _arrow_written_map_generation(tmp_path, monkeypatch)
    store = SourceCacheStore(tmp_path)

    with pytest.raises(SourceCacheGenerationMissingError):
        with store.lease_generation(identity, old_id):
            pass
    with store.lease(identity) as leased:
        assert leased.generation_id != old_id
        assert leased.lazy_frame.collect()["m"].to_list() == _ENTRIES
    assert builder.calls == 1


def test_a_reencoded_copy_never_replaces_a_generation_published_meanwhile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refresh another process publishes while the copy is made keeps its newer data."""
    import haute._source_cache as module

    identity, _builder, old_id = _arrow_written_map_generation(tmp_path, monkeypatch)
    fresh = pa.table(
        {"id": [9], "m": pa.array([[("z", 9)]], type=pa.map_(pa.string(), pa.int64()))}
    )
    copy = module._MapEntriesCopy.build
    refreshed: list[str] = []

    def refreshed_meanwhile(self: object, context: SourceCacheBuildContext) -> Iterator[pa.Table]:
        if not refreshed:
            # Another store on the same root publishes a refresh from the source.
            other = SourceCacheStore(tmp_path).build(
                identity, _BatchBuilder([fresh]), context=_context(), refresh=True
            )
            refreshed.append(other.generation_id)
        yield from copy(self, context)  # type: ignore[arg-type]

    monkeypatch.setattr(module._MapEntriesCopy, "build", refreshed_meanwhile)
    store = SourceCacheStore(tmp_path)

    generation = store.open_generation(identity)

    assert refreshed and generation.generation_id == refreshed[0] != old_id
    assert store.published_generation_id(identity) == refreshed[0]
    assert generation.lazy_frame.collect()["id"].to_list() == [9]


def test_a_build_replacing_a_generation_that_is_not_current_publishes_nothing(
    tmp_path: Path,
) -> None:
    import haute._source_cache as module

    store = SourceCacheStore(tmp_path)
    identity = _identity(path="a.csv")
    frame = pl.LazyFrame({"id": [1]})

    # With no generation current, and then with another one current.
    with pytest.raises(module._Superseded):
        store.build(
            identity, _LazyBuilder(frame), context=_context(), refresh=True, replacing="old"
        )
    assert store.status(identity).state == "missing"
    current = store.build(identity, _LazyBuilder(frame), context=_context())
    with pytest.raises(module._Superseded):
        store.build(
            identity, _LazyBuilder(frame), context=_context(), refresh=True, replacing="old"
        )
    assert store.published_generation_id(identity) == current.generation_id
    assert [path.name for path in (store.identity_path(identity) / "generations").iterdir()] == [
        current.generation_id
    ]


def test_a_snapshot_another_process_refreshed_before_its_copy_began_is_not_copied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import haute._source_cache as module

    identity, _builder, old_id = _arrow_written_map_generation(tmp_path, monkeypatch)
    fresh = pa.table(
        {"id": [9], "m": pa.array([[("z", 9)]], type=pa.map_(pa.string(), pa.int64()))}
    )
    reencoded = SourceCacheStore._reencoded
    copies: list[object] = []

    def refreshed_first(
        self: SourceCacheStore, identity: SourceCacheIdentity, generation_id: str
    ) -> object:
        # Another store on the same root publishes a refresh before this one leases.
        SourceCacheStore(tmp_path).build(
            identity, _BatchBuilder([fresh]), context=_context(), refresh=True
        )
        copies.append(reencoded(self, identity, generation_id))
        return copies[-1]

    monkeypatch.setattr(SourceCacheStore, "_reencoded", refreshed_first)
    monkeypatch.setattr(
        module._MapEntriesCopy, "build", lambda *_args: pytest.fail("the old generation was copied")
    )

    generation = SourceCacheStore(tmp_path).open_generation(identity)

    assert copies == [None]
    assert generation.generation_id != old_id
    assert generation.lazy_frame.collect()["id"].to_list() == [9]


def test_a_lease_holds_the_old_generation_until_its_copy_is_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity, _builder, old_id = _arrow_written_map_generation(tmp_path, monkeypatch)
    store = SourceCacheStore(tmp_path)
    reencoded = SourceCacheStore._reencoded
    held: list[bool] = []

    def watched(
        self: SourceCacheStore, identity: SourceCacheIdentity, generation_id: str
    ) -> object:
        held.append(generation_id in self.leased_generation_ids(identity))
        return reencoded(self, identity, generation_id)

    monkeypatch.setattr(SourceCacheStore, "_reencoded", watched)
    with store.lease(identity) as leased:
        assert leased.generation_id != old_id

    assert held == [True]
