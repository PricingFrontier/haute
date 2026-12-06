"""Node-output snapshot store contracts within one process (CACHE-S01)."""

from __future__ import annotations

import contextlib
import errno
import json
import os
import shutil
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import polars as pl
import pyarrow.parquet as pq
import pytest
from polars.testing import assert_frame_equal

import haute._source_cache as source_cache_module
from haute._chunked_writes import write_parts
from haute._execution_context import ExecutionProfile
from haute._hashing import content_hash
from haute._node_config_models import NODE_CONFIG_MODELS, branch_values
from haute._node_snapshots import (
    BOUNDED_SEMANTICS_CLASS,
    DeferredBudgetCheck,
    NodeSnapshotColumns,
    NodeSnapshotOwner,
    NodeSnapshotPublication,
    NodeSnapshotSlot,
    NodeSnapshotStore,
    automatic_capture_budget,
    snapshot_read_classes,
    snapshot_write_class,
)
from haute._pipeline_settings import (
    AUTOMATIC_CACHE_SIZE_CEILING_BYTES,
    SETTINGS_PATH,
    PipelineSettingsError,
    update_pipeline_settings,
)
from haute._project_context import context_thread
from haute._source_cache import (
    SourceCacheBuildContext,
    SourceCacheGenerationMissingError,
    SourceCacheIdentity,
    SourceCacheStore,
    classify_identity_marker,
    generation_bytes,
)
from haute._types import NodeType


@dataclass
class _LazyBuilder:
    frame: pl.LazyFrame

    def build(self, context: SourceCacheBuildContext) -> pl.LazyFrame:
        context.checkpoint()
        return self.frame


def _budget(root: Path, budget_bytes: int) -> None:
    """Set the automatic captures' budget, in exact bytes, in *root*'s pipeline settings."""
    update_pipeline_settings(root, {"cache_size_gb": budget_bytes / 1024**3})


def _input_identity(name: str = "input1", provider: str = "file") -> SourceCacheIdentity:
    return SourceCacheIdentity(provider=provider, descriptor={"path": f"{name}.parquet"})


def _build_input_snapshot(
    store: NodeSnapshotStore | source_cache_module.SourceCacheStore,
    identity: SourceCacheIdentity,
    frame: pl.DataFrame | None = None,
    *,
    refresh: bool = False,
) -> None:
    df = frame if frame is not None else pl.DataFrame({"x": [1, 2, 3]})
    context = SourceCacheBuildContext(
        profile=ExecutionProfile.LAZY_SINK,
        build_class="bounded",
    )
    store.build(identity, _LazyBuilder(df.lazy()), context=context, refresh=refresh)


def _slot(tmp_path: Path, node_id: str = "join") -> NodeSnapshotSlot:
    return NodeSnapshotSlot(
        pipeline_source_file=str(tmp_path / "main.py"),
        node_id=node_id,
        source="live",
        semantics_class=BOUNDED_SEMANTICS_CLASS,
    )


def _owner(identity: SourceCacheIdentity) -> NodeSnapshotOwner:
    """The pipeline node *identity*'s slot names, labelled by its id."""
    slot, _ = NodeSnapshotSlot.from_identity(identity)
    return NodeSnapshotOwner(
        occurrence=None, occurrence_label=None, node_id=slot.node_id, label=slot.node_id
    )


def _columns(*names: str) -> NodeSnapshotColumns:
    return NodeSnapshotColumns.of(names) if names else NodeSnapshotColumns.all()


def _publish(
    store: NodeSnapshotStore,
    identity: SourceCacheIdentity,
    frame: pl.DataFrame,
    *,
    columns: NodeSnapshotColumns | None = None,
    dependencies: Mapping[str, str] | None = None,
    explicit: bool = False,
    refresh: bool = False,
    budget_check: DeferredBudgetCheck | None = None,
) -> NodeSnapshotPublication:
    artifact = store.stage_node_output(identity)
    frame.write_parquet(artifact.part_path(0))
    return store.publish_node_output(
        identity,
        artifact,
        columns=columns if columns is not None else NodeSnapshotColumns.all(),
        dependencies=dependencies or {},
        explicit=explicit,
        profile=ExecutionProfile.NODE_SNAPSHOT,
        refresh=refresh,
        owner=_owner(identity),
        budget_check=budget_check,
    )


def _published_id(store: NodeSnapshotStore, identity: SourceCacheIdentity, frame) -> str:
    with _publish(store, identity, frame) as publication:
        assert publication.outcome == "published"
        assert publication.generation is not None
        return publication.generation.generation_id


def _current_dir(store: NodeSnapshotStore, identity: SourceCacheIdentity) -> Path:
    latest = store.latest_generation(identity)
    assert latest is not None
    return latest.generation.directory


def _last_used_at(store: NodeSnapshotStore, identity: SourceCacheIdentity, when: float) -> None:
    """Set when a generation was last leased, which orders the budget's evictions."""
    os.utime(_current_dir(store, identity) / "meta.json", (when, when))


def test_write_and_read_class_mappings() -> None:
    for profile in (
        ExecutionProfile.TRAINING_PREP,
        ExecutionProfile.OPTIMISER_SETUP,
        ExecutionProfile.EXPLORE_ANALYSIS,
        ExecutionProfile.LAZY_SINK,
        ExecutionProfile.NODE_SNAPSHOT,
    ):
        assert snapshot_write_class(profile) == "bounded"
        assert snapshot_read_classes(profile) == frozenset({"bounded"})
    for profile in (ExecutionProfile.DEPLOY_LIVE, ExecutionProfile.DEPLOY_BATCH):
        assert snapshot_write_class(profile) is None
        assert snapshot_read_classes(profile) == frozenset()
    # An admitted preview writes the bounded class; every preview may read it.
    assert snapshot_write_class(ExecutionProfile.PREVIEW_EAGER, preview_admitted=True) == "bounded"
    assert snapshot_write_class(ExecutionProfile.PREVIEW_EAGER) is None
    assert snapshot_read_classes(ExecutionProfile.PREVIEW_EAGER) == frozenset({"bounded"})


def test_low_disk_refuses_node_staging_before_creating_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = NodeSnapshotStore(tmp_path)
    identity = _slot(tmp_path).identity("low-disk")
    actual_usage = shutil.disk_usage(tmp_path)
    monkeypatch.setattr(
        "haute._file_ops.shutil.disk_usage",
        lambda _directory: actual_usage._replace(free=65_535),
    )

    with pytest.raises(OSError) as exc_info:
        store.stage_node_output(identity)

    assert exc_info.value.errno == errno.ENOSPC
    assert not any(store.identity_path(identity).glob(".staging-*"))


def test_publishing_a_signature_replaces_the_slots_previous_one(tmp_path: Path) -> None:
    """A node holds one dataset: a re-cache replaces, it does not accumulate.

    The earlier signature's data is gone, so an edit and a revert recompute
    rather than finding the old snapshot still on disk. That is the trade this
    policy makes deliberately: disk is not spent keeping every version a node
    has ever had.
    """
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    first = slot.identity("s1")
    second = slot.identity("s2")

    assert store.slot_status(slot, "s1").state == "missing"
    _published_id(store, first, pl.DataFrame({"a": [1]}))
    assert store.slot_status(slot, "s2").state == "stale"
    _published_id(store, second, pl.DataFrame({"a": [2]}))

    assert store.slot_status(slot, "s2").state == "current"
    assert store.slot_status(slot, "s1").state == "stale"
    assert store.slot_status(slot, "s3").state == "stale"

    # Not merely unselectable: the bytes are gone from the store.
    assert _slot_generation_bytes(store, tmp_path) == _identity_bytes(store, second)

    store.clear_slot(slot)
    assert store.slot_status(slot, "s1").state == "missing"
    assert store.slot_status(slot, "s2").state == "missing"


def _identity_bytes(store: NodeSnapshotStore, identity: SourceCacheIdentity) -> int:
    generations = store.inputs_root / identity.digest / "generations"
    return sum(generation_bytes(child) for child in generations.iterdir() if child.is_dir())


def _slot_generation_bytes(store: NodeSnapshotStore, tmp_path: Path) -> int:
    """Every node-output byte the store holds, whichever signature wrote it."""
    total = 0
    for identity_dir in store.inputs_root.iterdir():
        generations = identity_dir / "generations"
        if not generations.is_dir():
            continue
        for child in generations.iterdir():
            if child.is_dir():
                total += generation_bytes(child)
    return total


def test_a_signature_a_reader_still_holds_survives_until_it_releases(
    tmp_path: Path,
) -> None:
    """A scan in flight must not have its files deleted underneath it."""
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    first = slot.identity("s1")
    _published_id(store, first, pl.DataFrame({"a": [1]}))

    with store.lease(first) as leased:
        assert leased is not None
        _published_id(store, slot.identity("s2"), pl.DataFrame({"a": [2]}))
        # Still readable: the reader holds it, so publication left it alone.
        assert _identity_bytes(store, first) > 0

    # Released, and with no pointer naming it, it retires on release.
    assert _identity_bytes(store, first) == 0


def test_widening_serves_narrow_readers_and_stales_descendants(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    upstream = _slot(tmp_path, "join").identity("s1")
    downstream_slot = _slot(tmp_path, "banding")
    downstream = downstream_slot.identity("s1")
    frame = pl.DataFrame({"a": [1], "b": [2], "c": [3]})

    with _publish(store, upstream, frame.select("a", "b"), columns=_columns("a", "b")) as narrow:
        narrow_id = narrow.generation.generation_id
        assert narrow.generation.columns.covers(_columns("a"))
        assert not narrow.generation.columns.covers(_columns("c"))
    with _publish(
        store, downstream, pl.DataFrame({"x": [1]}), dependencies={upstream.digest: narrow_id}
    ):
        pass
    assert store.slot_status(downstream_slot, "s1").state == "current"

    with _publish(store, upstream, frame.select("c"), columns=_columns("c")) as not_covering:
        # A writer whose columns do not contain the latest generation's keeps its own data.
        assert not_covering.outcome == "superseded"
        assert not_covering.lazy_frame.collect().columns == ["c"]
    with _publish(store, upstream, frame, columns=_columns("a", "b", "c")) as widened:
        assert widened.outcome == "published"
        assert widened.generation.columns == _columns("a", "b", "c")

    assert store.slot_status(downstream_slot, "s1").state == "stale"


def test_automatic_capture_never_replaces_a_fresh_equal_width_generation(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    identity = slot.identity("s1")
    first_id = _published_id(store, identity, pl.DataFrame({"a": [1]}))

    with _publish(store, identity, pl.DataFrame({"a": [9]})) as second:
        assert second.outcome == "superseded"
        assert second.artifact is not None
        artifact_dir = second.artifact.directory
        assert second.lazy_frame.collect()["a"].to_list() == [9]
    assert not artifact_dir.exists()
    assert store.slot_status(slot, "s1").generation.generation_id == first_id

    with _publish(
        store, identity, pl.DataFrame({"a": [7]}), explicit=True, refresh=True
    ) as refreshed:
        assert refreshed.outcome == "published"
        assert refreshed.generation.generation_id != first_id
    with store.lease(identity) as leased:
        assert leased.lazy_frame.collect()["a"].to_list() == [7]


def test_a_stale_generation_is_replaced_without_widening(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    upstream = _slot(tmp_path, "a").identity("s1")
    downstream_slot = _slot(tmp_path, "b")
    downstream = downstream_slot.identity("s1")
    a1 = _published_id(store, upstream, pl.DataFrame({"x": [1]}))
    with _publish(store, downstream, pl.DataFrame({"y": [1]}), dependencies={upstream.digest: a1}):
        pass
    with _publish(
        store, upstream, pl.DataFrame({"x": [2]}), explicit=True, refresh=True
    ) as refreshed:
        a2 = refreshed.generation.generation_id
    assert store.slot_status(downstream_slot, "s1").state == "stale"

    with _publish(
        store, downstream, pl.DataFrame({"y": [2]}), dependencies={upstream.digest: a2}
    ) as rebuilt:
        assert rebuilt.outcome == "published"
    assert store.slot_status(downstream_slot, "s1").state == "current"


def test_a_writer_bound_to_a_replaced_dependency_does_not_publish(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    upstream = _slot(tmp_path, "a").identity("s1")
    downstream_slot = _slot(tmp_path, "b")
    downstream = downstream_slot.identity("s1")
    a1 = _published_id(store, upstream, pl.DataFrame({"x": [1]}))
    with _publish(
        store, upstream, pl.DataFrame({"x": [2]}), explicit=True, refresh=True
    ) as refreshed:
        a2 = refreshed.generation.generation_id
    with _publish(
        store, downstream, pl.DataFrame({"y": [2]}), dependencies={upstream.digest: a2}
    ) as other_writer:
        assert other_writer.outcome == "published"

    with _publish(
        store, downstream, pl.DataFrame({"y": [1]}), dependencies={upstream.digest: a1}
    ) as bound_to_a1:
        assert bound_to_a1.outcome == "superseded"
        assert bound_to_a1.lazy_frame.collect()["y"].to_list() == [1]
    latest = store.slot_status(downstream_slot, "s1").generation
    assert latest is not None
    assert latest.dependencies == {upstream.digest: a2}


def test_a_cleared_dependency_leaves_its_descendant_current(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    upstream_slot = _slot(tmp_path, "a")
    upstream = upstream_slot.identity("s1")
    downstream_slot = _slot(tmp_path, "b")
    a1 = _published_id(store, upstream, pl.DataFrame({"x": [1]}))
    with _publish(
        store,
        downstream_slot.identity("s1"),
        pl.DataFrame({"y": [1]}),
        dependencies={upstream.digest: a1},
    ):
        pass

    store.clear_slot(upstream_slot)

    assert store.slot_status(downstream_slot, "s1").state == "current"


def _windows_holding_staging(monkeypatch: pytest.MonkeyPatch, *, refusals: int) -> list[Path]:
    """Windows refusing to rename each staging folder *refusals* times, as it does while a
    scanner or an indexer holds one of its new files open; the waits are made instant.
    Returns the folders refused, one entry per refusal."""
    from haute import _file_ops

    monkeypatch.setattr(_file_ops, "_IS_WINDOWS", True)
    monkeypatch.setattr(
        _file_ops,
        "_WINDOWS_DIRECTORY_RENAME_RETRY_DELAYS_SECONDS",
        (0.0,) * len(_file_ops._WINDOWS_DIRECTORY_RENAME_RETRY_DELAYS_SECONDS),
    )
    refused: list[Path] = []

    def refusing(real: Any) -> Any:
        def move(source: Any, target: Any, *args: Any, **kwargs: Any) -> None:
            folder = Path(source)
            if folder.name.startswith(".staging-") and refused.count(folder) < refusals:
                refused.append(folder)
                error = PermissionError(errno.EACCES, "Access is denied", str(folder))
                error.winerror = 5  # type: ignore[attr-defined]
                raise error
            real(source, target, *args, **kwargs)

        return move

    # Both of the operating system's renames, so a publication that renames its folder
    # without waiting, by either, is refused like this too.
    monkeypatch.setattr(os, "rename", refusing(os.rename))
    monkeypatch.setattr(os, "replace", refusing(os.replace))
    return refused


def test_a_snapshot_whose_new_files_a_scanner_holds_for_a_moment_is_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both publications wait the scanner out (``rename_directory``), not one rename."""
    store = NodeSnapshotStore(tmp_path)
    source = _input_identity()
    capture = _slot(tmp_path).identity("s1")
    refused = _windows_holding_staging(monkeypatch, refusals=3)

    _build_input_snapshot(store, source, pl.DataFrame({"x": [7]}))
    _published_id(store, capture, pl.DataFrame({"a": [1]}))

    assert len(refused) == 6 and len(set(refused)) == 2
    with store.lease(source) as generation:
        assert pl.read_parquet(generation.data_paths[0])["x"].to_list() == [7]
    assert store.slot_status(_slot(tmp_path), "s1").state == "current"
    assert not list(store.inputs_root.glob("*/.staging-*"))


def test_a_scanner_holding_past_the_wait_fails_the_build_saying_so_and_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute._failure_answers import classify_failure
    from haute._file_ops import FolderInUseError

    store = NodeSnapshotStore(tmp_path)
    source = _input_identity()
    _build_input_snapshot(store, source, pl.DataFrame({"x": [1]}))
    refused = _windows_holding_staging(monkeypatch, refusals=9)

    with pytest.raises(FolderInUseError) as raised:
        _build_input_snapshot(store, source, pl.DataFrame({"x": [2]}), refresh=True)

    assert len(refused) == 9
    answer = classify_failure(raised.value)
    assert answer is not None
    assert (answer.status, answer.code) == (409, "folder_in_use")
    assert answer.message == (
        "Another program, such as an antivirus scanner or an indexer, has files Haute has "
        "just written open. Try again in a moment."
    )
    with store.lease(source) as generation:
        assert pl.read_parquet(generation.data_paths[0])["x"].to_list() == [1]
    assert not list(store.inputs_root.glob("*/.staging-*"))

    # Once the files are let go, the same build succeeds.
    monkeypatch.undo()
    _build_input_snapshot(store, source, pl.DataFrame({"x": [2]}), refresh=True)
    with store.lease(source) as generation:
        assert pl.read_parquet(generation.data_paths[0])["x"].to_list() == [2]


@pytest.mark.parametrize("stop", ["cancelled", "deadline"])
def test_a_build_stopped_while_its_rename_waits_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    from haute import _file_ops

    store = NodeSnapshotStore(tmp_path)
    source = _input_identity()
    _build_input_snapshot(store, source, pl.DataFrame({"x": [1]}))
    refused = _windows_holding_staging(monkeypatch, refusals=2)
    cancelled = threading.Event()
    context = SourceCacheBuildContext(
        profile=ExecutionProfile.LAZY_SINK, build_class="bounded", cancellation=cancelled
    )
    real_rename = _file_ops.rename_directory

    def stopped_while_waiting(staged: Path, target: Path) -> None:
        if stop == "cancelled":
            cancelled.set()
        else:
            context.deadline = time.monotonic() - 1
        real_rename(staged, target)

    monkeypatch.setattr(source_cache_module, "rename_directory", stopped_while_waiting)

    with pytest.raises(source_cache_module.SourceCacheBuildError, match=stop[:6]):
        store.build(
            source,
            _LazyBuilder(pl.DataFrame({"x": [2]}).lazy()),
            context=context,
            refresh=True,
        )

    assert len(refused) == 2
    with store.lease(source) as generation:
        assert pl.read_parquet(generation.data_paths[0])["x"].to_list() == [1]
    generations = store.inputs_root / source.digest / "generations"
    assert [path.name for path in generations.iterdir()] == [generation.generation_id]
    assert not list(store.inputs_root.glob("*/.staging-*"))


def test_retired_directories_are_swept_once_per_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sweep globs the whole store, so it runs once, not per construction.

    A preview builds several stores for one root and nothing between them can
    retire anything, so repeating the walk is pure cost that grows with the
    store.
    """
    from haute import _node_snapshots as module

    sweeps: list[Path] = []
    real_cleanup = module.NodeSnapshotStore._cleanup_retired

    def counting_cleanup(self: module.NodeSnapshotStore) -> None:
        sweeps.append(self.inputs_root)
        real_cleanup(self)

    monkeypatch.setattr(module.NodeSnapshotStore, "_cleanup_retired", counting_cleanup)
    SourceCacheStore._coordination_by_root.clear()

    first = module.NodeSnapshotStore(tmp_path)
    module.NodeSnapshotStore(tmp_path)
    module.NodeSnapshotStore(tmp_path)

    assert len(sweeps) == 1
    assert sweeps[0] == first.inputs_root


def test_automatic_captures_beyond_the_budget_evict_the_least_recently_leased_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = NodeSnapshotStore(tmp_path)
    frame = pl.DataFrame({"a": [1]})
    older, newer, latest = (_slot(tmp_path, name).identity("s1") for name in ("o", "n", "l"))
    _published_id(store, older, frame)
    _published_id(store, newer, frame)
    now = time.time()
    _last_used_at(store, older, now - 600)
    _last_used_at(store, newer, now - 300)
    older_dir = _current_dir(store, older)
    _budget(tmp_path, 2 * generation_bytes(older_dir))

    _published_id(store, latest, frame)

    assert store.slot_status(_slot(tmp_path, "o"), "s1").state == "missing"
    assert store.slot_status(_slot(tmp_path, "n"), "s1").state == "current"
    assert store.slot_status(_slot(tmp_path, "l"), "s1").state == "current"
    assert not older_dir.exists()


def test_the_budget_never_evicts_a_pinned_leased_or_input_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _budget(tmp_path, 1)
    store = NodeSnapshotStore(tmp_path)
    frame = pl.DataFrame({"a": [1]})
    pinned, leased, first, second = (
        _slot(tmp_path, name).identity("s1") for name in ("pinned", "leased", "first", "second")
    )
    _build_input_snapshot(store, _input_identity())
    with _publish(store, pinned, frame, explicit=True):
        pass
    _published_id(store, leased, frame)

    with store.lease(leased):
        # Everything the budget counts is leased: the reader's, and the
        # publisher's own lease on what it just published.
        _published_id(store, first, frame)
        assert store.latest_generation(leased) is not None
        assert store.latest_generation(first) is not None
    _published_id(store, second, frame)

    assert store.latest_generation(leased) is None
    assert store.latest_generation(first) is None
    assert store.latest_generation(second) is not None
    assert store.slot_status(_slot(tmp_path, "pinned"), "s1").state == "current"
    with store.lease(_input_identity()) as generation:
        assert generation.lazy_frame.collect()["x"].to_list() == [1, 2, 3]


def test_an_explicit_build_triggers_no_eviction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = NodeSnapshotStore(tmp_path)
    automatic = _slot(tmp_path, "automatic").identity("s1")
    _published_id(store, automatic, pl.DataFrame({"a": [1]}))
    _budget(tmp_path, 1)

    with _publish(
        store, _slot(tmp_path, "explicit").identity("s1"), pl.DataFrame({"a": [2]}), explicit=True
    ):
        pass

    assert store.latest_generation(automatic) is not None


def test_a_deferred_eviction_stays_indexed_and_a_later_budget_check_retires_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    identity = slot.identity("s1")
    _published_id(store, identity, pl.DataFrame({"a": [1]}))
    generation_dir = _current_dir(store, identity)
    size = generation_bytes(generation_dir)
    _budget(tmp_path, 1)

    # A Windows handle still open inside the generation blocks the rename.
    with monkeypatch.context() as blocked:
        blocked.setattr(store, "_retire_generation_locked", lambda *_args: None)
        assert store.enforce_automatic_budget() == 0
    assert store.slot_status(slot, "s1").state == "missing"
    assert generation_dir.is_dir()
    assert (store.inputs_root / ".node-slots" / f"{slot.digest}.json").exists()

    assert store.enforce_automatic_budget() == size

    assert not generation_dir.exists()
    assert not (store.inputs_root / ".node-slots" / f"{slot.digest}.json").exists()


@pytest.mark.parametrize("recapture", ["s1", "s2"])
@pytest.mark.parametrize("clear", ["slot", "identity"])
def test_a_deferred_clear_stays_indexed_and_the_slots_next_capture_retires_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clear: str, recapture: str
) -> None:
    """Clear keeps an identity indexed while a generation of it remains, as publication does.

    Unindexed, the generation would be found only by the budget pass; indexed and
    unpointed, the slot's next publication or Clear retires it, whether that capture
    has the cleared signature again or a new one. Clear still drops the pin, so that
    next capture is not pinned by an explicit build the user cleared.
    """
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    identity = slot.identity("s1")
    with _publish(store, identity, pl.DataFrame({"a": [1]}), explicit=True):
        pass
    generation_dir = _current_dir(store, identity)
    index_path = store.inputs_root / ".node-slots" / f"{slot.digest}.json"

    # A Windows handle still open inside the generation blocks the rename.
    with monkeypatch.context() as blocked:
        blocked.setattr(store, "_retire_generation_locked", lambda *_args: None)
        if clear == "slot":
            store.clear_slot(slot)
        else:
            store.clear(identity)

    assert store.slot_status(slot, "s1").state == "missing"
    assert generation_dir.is_dir()
    index = json.loads(index_path.read_text(encoding="utf-8"))
    assert list(index["identities"]) == [identity.digest]
    assert index["pinned_identity"] is None

    replacement = slot.identity(recapture)
    with _publish(store, replacement, pl.DataFrame({"a": [2]})) as publication:
        assert publication.generation is not None
        assert publication.generation.retention == "automatic"

    assert not generation_dir.exists()
    index = json.loads(index_path.read_text(encoding="utf-8"))
    assert list(index["identities"]) == [replacement.digest]


def _equal_captures(
    store: NodeSnapshotStore, tmp_path: Path, names: str
) -> tuple[list[SourceCacheIdentity], int]:
    """Publish one equal-sized automatic capture per name, oldest first by last use."""
    identities = [_slot(tmp_path, name).identity("s1") for name in names]
    now = time.time()
    for age, identity in enumerate(identities):
        _published_id(store, identity, pl.DataFrame({"a": [1]}))
        _last_used_at(store, identity, now - 600 + age)
    return identities, generation_bytes(_current_dir(store, identities[0]))


def test_two_budget_checks_at_once_evict_only_the_excess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = NodeSnapshotStore(tmp_path)
    identities, size = _equal_captures(store, tmp_path, "abcd")
    _budget(tmp_path, 3 * size)
    scan = store._scan_usage
    first_scanned, second_scanned, release = (threading.Event() for _ in range(3))
    scans = 0

    def paused_scan() -> tuple[int, list[Any]]:
        nonlocal scans
        scans += 1
        result = scan()
        if scans == 1:
            first_scanned.set()
            assert release.wait(timeout=10)
        else:
            second_scanned.set()
        return result

    monkeypatch.setattr(store, "_scan_usage", paused_scan)
    evicted: list[int] = []
    first = context_thread(lambda: evicted.append(store.enforce_automatic_budget()))
    second = context_thread(lambda: evicted.append(store.enforce_automatic_budget()))
    first.start()
    assert first_scanned.wait(timeout=10)
    second.start()
    # The second pass must not scan while the first holds what it scanned.
    assert not second_scanned.wait(timeout=0.5)
    release.set()
    first.join(timeout=10)
    second.join(timeout=10)

    assert sorted(evicted) == [0, size]
    assert [store.latest_generation(identity) is not None for identity in identities] == [
        False,
        True,
        True,
        True,
    ]


@pytest.mark.parametrize("change", ["clear", "pin"])
@pytest.mark.parametrize("which", range(4))
def test_a_capture_that_left_after_the_scan_is_accounted_before_anything_is_evicted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str, which: int
) -> None:
    """Whichever capture a Clear or a pin takes out of the total, the excess is already met."""
    store = NodeSnapshotStore(tmp_path)
    identities, size = _equal_captures(store, tmp_path, "abcd")
    _budget(tmp_path, 3 * size)
    scan = store._scan_usage

    def scan_then_change() -> tuple[int, list[Any]]:
        result = scan()
        if change == "clear":
            store.clear(identities[which])
        else:
            store.pin(identities[which])
        return result

    monkeypatch.setattr(store, "_scan_usage", scan_then_change)

    assert store.enforce_automatic_budget() == 0
    kept = [store.latest_generation(identity) is not None for identity in identities]
    assert kept == [change == "pin" or index != which for index in range(4)]


def test_a_capture_leased_after_the_scan_is_passed_over_for_the_next_oldest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = NodeSnapshotStore(tmp_path)
    identities, size = _equal_captures(store, tmp_path, "abcd")
    _budget(tmp_path, 3 * size)
    scan = store._scan_usage

    with contextlib.ExitStack() as held:

        def scan_then_lease() -> tuple[int, list[Any]]:
            result = scan()
            held.enter_context(store.lease(identities[0]))
            return result

        monkeypatch.setattr(store, "_scan_usage", scan_then_lease)
        assert store.enforce_automatic_budget() == size

    kept = [store.latest_generation(identity) is not None for identity in identities]
    assert kept == [True, False, True, True]


def test_a_generation_the_budget_cannot_classify_is_counted_and_never_evicted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    identity = slot.identity("s1")
    _published_id(store, identity, pl.DataFrame({"a": [1]}))
    size = generation_bytes(_current_dir(store, identity))
    slot_index = tmp_path / ".haute_cache" / "inputs" / ".node-slots" / f"{slot.digest}.json"
    assert slot_index.exists()
    slot_index.write_text("{", encoding="utf-8")
    _budget(tmp_path, 1)

    assert store.enforce_automatic_budget() == 0
    usage = store.usage()

    assert (usage.total_bytes, usage.automatic_bytes) == (size, 0)
    assert (store.inputs_root / identity.digest / "current.json").exists()


def test_usage_totals_the_store_and_counts_only_automatic_captures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _budget(tmp_path, 10**12)
    store = NodeSnapshotStore(tmp_path)
    _build_input_snapshot(store, _input_identity())
    with _publish(
        store, _slot(tmp_path, "pinned").identity("s1"), pl.DataFrame({"a": [1]}), explicit=True
    ):
        pass
    automatic = _slot(tmp_path, "automatic").identity("s1")
    _published_id(store, automatic, pl.DataFrame({"a": [1, 2]}))

    usage = store.usage()

    on_disk = sum(path.stat().st_size for path in store.inputs_root.rglob("part-*.parquet"))
    assert usage.total_bytes == on_disk
    assert usage.automatic_bytes == generation_bytes(_current_dir(store, automatic))
    assert usage.automatic_budget_bytes == 10**12


def test_the_default_budget_is_the_smaller_of_20_gib_and_a_tenth_of_free_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gib = 1024**3
    store = NodeSnapshotStore(tmp_path)
    for free, expected in ((100 * gib, 10 * gib), (1024 * gib, 20 * gib)):
        monkeypatch.setattr(
            shutil, "disk_usage", lambda _path, free=free: SimpleNamespace(free=free)
        )
        assert automatic_capture_budget(store) == expected
    assert AUTOMATIC_CACHE_SIZE_CEILING_BYTES == 20 * gib

    _budget(tmp_path, 12345)
    assert automatic_capture_budget(store) == 12345
    (tmp_path / SETTINGS_PATH).write_text('{"cache_size_gb": 0}', encoding="utf-8")
    with pytest.raises(PipelineSettingsError, match="cache_size_gb"):
        automatic_capture_budget(store)


def test_a_store_fault_while_enforcing_the_budget_never_fails_the_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = NodeSnapshotStore(tmp_path)

    def fail() -> int:
        raise OSError("the disk went away")

    monkeypatch.setattr(store, "enforce_automatic_budget", fail)
    identity = _slot(tmp_path).identity("s1")

    _published_id(store, identity, pl.DataFrame({"a": [1]}))

    assert store.latest_generation(identity) is not None


def test_a_misconfigured_budget_fails_the_capture_and_releases_its_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = NodeSnapshotStore(tmp_path)
    (tmp_path / SETTINGS_PATH).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / SETTINGS_PATH).write_text('{"cache_size_gb": "lots"}', encoding="utf-8")
    identity = _slot(tmp_path).identity("s1")

    with pytest.raises(PipelineSettingsError, match="cache_size_gb"):
        _publish(store, identity, pl.DataFrame({"a": [1]}))

    assert not store._leases


def _counting_walks(store: NodeSnapshotStore, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """One entry per walk of *store* (``_scan_usage``)."""
    walks: list[int] = []
    scan = store._scan_usage

    def counting() -> tuple[int, list[Any]]:
        walks.append(1)
        return scan()

    monkeypatch.setattr(store, "_scan_usage", counting)
    return walks


@pytest.mark.parametrize("fails", [False, True], ids=["completes", "fails"])
def test_a_deferred_budget_check_walks_once_as_its_block_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    store = NodeSnapshotStore(tmp_path)
    frame = pl.DataFrame({"a": [1]})
    old = _slot(tmp_path, "old").identity("s1")
    _published_id(store, old, frame)
    _last_used_at(store, old, time.time() - 600)
    _budget(tmp_path, 2 * generation_bytes(_current_dir(store, old)))
    walks = _counting_walks(store, monkeypatch)

    with contextlib.ExitStack() as held:
        with contextlib.suppress(RuntimeError), store.deferred_budget_check() as check:
            for name in ("n1", "n2"):
                identity = _slot(tmp_path, name).identity("s1")
                held.enter_context(_publish(store, identity, frame, budget_check=check))
            assert walks == []
            if fails:
                raise RuntimeError("the walk failed after its captures")

        assert walks == [1]
        assert store.latest_generation(old) is None
        with pytest.raises(ValueError, match="after its block ended"):
            _publish(store, _slot(tmp_path, "n3").identity("s1"), frame, budget_check=check)


def test_a_deferred_budget_check_is_refused_for_another_store_or_an_explicit_build(
    tmp_path: Path,
) -> None:
    store = NodeSnapshotStore(tmp_path / "one")
    other = NodeSnapshotStore(tmp_path / "two")
    frame = pl.DataFrame({"a": [1]})
    identity = _slot(tmp_path).identity("s1")

    with store.deferred_budget_check() as check:
        with pytest.raises(ValueError, match="another root"):
            _publish(other, identity, frame, budget_check=check)
        with pytest.raises(ValueError, match="explicit build"):
            _publish(store, identity, frame, explicit=True, budget_check=check)

    assert store.latest_generation(identity) is None
    assert other.latest_generation(identity) is None


def test_a_misconfigured_budget_fails_a_deferred_check_and_notes_a_walk_already_failing(
    tmp_path: Path,
) -> None:
    store = NodeSnapshotStore(tmp_path)
    (tmp_path / SETTINGS_PATH).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / SETTINGS_PATH).write_text('{"cache_size_gb": "lots"}', encoding="utf-8")
    frame = pl.DataFrame({"a": [1]})

    with pytest.raises(PipelineSettingsError, match="cache_size_gb"):
        with store.deferred_budget_check() as check:
            with _publish(store, _slot(tmp_path, "a").identity("s1"), frame, budget_check=check):
                pass

    with pytest.raises(RuntimeError, match="the walk's own error") as raised:
        with store.deferred_budget_check() as check:
            with _publish(store, _slot(tmp_path, "b").identity("s1"), frame, budget_check=check):
                raise RuntimeError("the walk's own error")
    assert any("cache_size_gb" in note for note in raised.value.__notes__)
    assert not store._leases


def test_publishing_within_the_budget_keeps_other_nodes(
    tmp_path: Path,
) -> None:
    store = NodeSnapshotStore(tmp_path)
    old_slot = _slot(tmp_path, "old")
    recent_slot = _slot(tmp_path, "recent")
    _published_id(store, recent_slot.identity("s1"), pl.DataFrame({"a": [2]}))
    _published_id(store, old_slot.identity("s1"), pl.DataFrame({"a": [1]}))
    new_id = _published_id(store, _slot(tmp_path, "new").identity("s1"), pl.DataFrame({"a": [3]}))

    assert new_id
    assert store.slot_status(old_slot, "s1").state == "current"
    assert store.slot_status(recent_slot, "s1").state == "current"


def test_publishing_preserves_leased_and_pinned_generations(
    tmp_path: Path,
) -> None:
    store = NodeSnapshotStore(tmp_path)
    pinned_slot = _slot(tmp_path, "pinned")
    leased_slot = _slot(tmp_path, "leased")
    with _publish(store, pinned_slot.identity("s1"), pl.DataFrame({"a": [1]}), explicit=True):
        pass
    _published_id(store, leased_slot.identity("s1"), pl.DataFrame({"a": [2]}))

    with store.lease(leased_slot.identity("s1")):
        published_identity = _slot(tmp_path, "new").identity("s1")
        expected = pl.DataFrame({"a": [3, 4, 5]})
        with _publish(store, published_identity, expected) as publication:
            assert_frame_equal(publication.lazy_frame.collect(), expected)

    assert store.slot_status(pinned_slot, "s1").state == "current"
    assert store.slot_status(leased_slot, "s1").state == "current"


def test_a_pin_passes_to_the_slots_newest_signature(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    with _publish(store, slot.identity("s1"), pl.DataFrame({"a": [1]}), explicit=True) as first:
        assert first.generation.retention == "pinned"
    with _publish(store, slot.identity("s2"), pl.DataFrame({"a": [2]})) as second:
        assert second.generation.retention == "pinned"

    assert store.slot_status(slot, "s2").generation.retention == "pinned"
    # The pin follows the slot's one dataset; the signature it left has none.
    assert store.slot_status(slot, "s1").generation is None


def test_pin_marks_an_existing_current_generation(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    _published_id(store, slot.identity("s1"), pl.DataFrame({"a": [1]}))
    assert store.slot_status(slot, "s1").generation.retention == "automatic"

    store.pin(slot.identity("s1"))

    assert store.slot_status(slot, "s1").generation.retention == "pinned"
    with pytest.raises(SourceCacheGenerationMissingError):
        store.pin(slot.identity("never-built"))


def test_a_second_lease_of_a_verified_generation_does_not_rehash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = NodeSnapshotStore(tmp_path)
    identity = _slot(tmp_path).identity("s1")
    _published_id(store, identity, pl.DataFrame({"a": [1, 2]}))
    hashes: list[Path] = []
    real_hash = source_cache_module.content_hash

    def counting_hash(path: Path) -> str:
        hashes.append(path)
        return real_hash(path)

    monkeypatch.setattr(source_cache_module, "content_hash", counting_hash)
    before = set(tmp_path.rglob("*"))

    for _ in range(2):
        with store.lease(identity) as leased:
            assert leased.lazy_frame.collect()["a"].to_list() == [1, 2]

    assert hashes == []
    created = {path for path in set(tmp_path.rglob("*")) - before if path.is_file()}
    assert all(".haute_cache" in path.parts and "inputs" in path.parts for path in created)


def test_lease_generation_names_a_non_current_generation_until_it_retires(
    tmp_path: Path,
) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    identity = slot.identity("s1")
    first_id = _published_id(store, identity, pl.DataFrame({"a": [1]}))

    with store.lease_generation(identity, first_id) as held:
        with _publish(store, identity, pl.DataFrame({"a": [2]}), explicit=True, refresh=True):
            pass
        with store.lease_generation(identity, first_id) as named:
            assert named.generation_id == first_id
            assert named.lazy_frame.collect()["a"].to_list() == [1]
        store.clear_slot(slot)
        assert held.directory.exists()
        assert held.lazy_frame.collect()["a"].to_list() == [1]

    assert not held.directory.exists()
    with pytest.raises(SourceCacheGenerationMissingError):
        with store.lease_generation(identity, first_id):
            pass
    with pytest.raises(SourceCacheGenerationMissingError):
        with store.lease_generation(identity, "00000000-0000-4000-8000-000000000000"):
            pass


def test_a_lease_marker_names_this_process_and_is_removed_on_release(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    identity = _slot(tmp_path).identity("s1")
    _published_id(store, identity, pl.DataFrame({"a": [1]}))

    with store.lease(identity) as leased:
        markers = list(leased.directory.glob(".lease-*"))
        assert [marker.name for marker in markers] == [f".lease-{store._own_token()}"]

    assert list(leased.directory.glob(".lease-*")) == []


def test_published_metadata_records_columns_and_dependencies(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    upstream = _slot(tmp_path, "a").identity("s1")
    a1 = _published_id(store, upstream, pl.DataFrame({"x": [1]}))
    identity = _slot(tmp_path, "b").identity("s1")

    with _publish(
        store,
        identity,
        pl.DataFrame({"y": [1], "z": [2]}),
        columns=_columns("y"),
        dependencies={upstream.digest: a1},
    ) as publication:
        metadata = json.loads(publication.generation.generation.metadata_path.read_text())

    assert metadata["node_output"]["column_set"] == ["y"]
    assert metadata["node_output"]["dependencies"] == {upstream.digest: a1}
    assert metadata["node_output"]["metadata_version"] == 2


def test_publication_rejects_undeclared_columns(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    identity = _slot(tmp_path).identity("s1")

    with pytest.raises(ValueError, match="lacks declared columns"):
        _publish(store, identity, pl.DataFrame({"a": [1]}), columns=_columns("a", "missing"))


def _set_last_used(store: NodeSnapshotStore, identity: SourceCacheIdentity, value: float) -> None:
    latest = store.latest_generation(identity)
    assert latest is not None
    os.utime(latest.generation.metadata_path, (value, value))


def test_a_stale_generation_is_never_narrowed(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    upstream = _slot(tmp_path, "a").identity("s1")
    downstream_slot = _slot(tmp_path, "b")
    downstream = downstream_slot.identity("s1")
    wide = pl.DataFrame({"a": [1], "b": [2]})
    a1 = _published_id(store, upstream, pl.DataFrame({"x": [1]}))
    with _publish(
        store, downstream, wide, columns=_columns("a", "b"), dependencies={upstream.digest: a1}
    ):
        pass
    with _publish(
        store, upstream, pl.DataFrame({"x": [2]}), explicit=True, refresh=True
    ) as refreshed:
        a2 = refreshed.generation.generation_id
    assert store.slot_status(downstream_slot, "s1").state == "stale"

    with _publish(
        store,
        downstream,
        wide.select("a"),
        columns=_columns("a"),
        dependencies={upstream.digest: a2},
    ) as narrower:
        assert narrower.outcome == "superseded"
    stale = store.slot_status(downstream_slot, "s1")
    assert stale.state == "stale"
    assert stale.generation.columns == _columns("a", "b")

    with _publish(
        store, downstream, wide, columns=_columns("a", "b"), dependencies={upstream.digest: a2}
    ) as rebuilt:
        assert rebuilt.outcome == "published"
        assert rebuilt.generation.columns == _columns("a", "b")


def _corrupt_latest(store: NodeSnapshotStore, identity: SourceCacheIdentity) -> str:
    latest = store.latest_generation(identity)
    assert latest is not None
    latest.generation.data_paths[0].write_bytes(b"not parquet")
    store._verified_generations.clear()
    return latest.generation_id


def test_an_automatic_capture_surfaces_a_corrupt_generation(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    identity = slot.identity("s1")
    _published_id(store, identity, pl.DataFrame({"a": [1]}))
    corrupt_id = _corrupt_latest(store, identity)
    artifact = store.stage_node_output(identity)
    pl.DataFrame({"a": [2]}).write_parquet(artifact.part_path(0))

    with pytest.raises(source_cache_module.SourceCacheCorruptError):
        store.publish_node_output(
            identity,
            artifact,
            columns=NodeSnapshotColumns.all(),
            dependencies={},
            explicit=False,
            profile=ExecutionProfile.TRAINING_PREP,
            owner=_owner(identity),
        )
    artifact.close()

    assert store._current_generation_id(identity.digest) == corrupt_id
    assert store.slot_status(slot, "s1").state == "corrupt"


def test_an_explicit_build_replaces_a_corrupt_generation(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    identity = slot.identity("s1")
    _published_id(store, identity, pl.DataFrame({"a": [1]}))
    corrupt_id = _corrupt_latest(store, identity)

    with _publish(store, identity, pl.DataFrame({"a": [2]}), explicit=True) as rebuilt:
        assert rebuilt.outcome == "published"
        assert rebuilt.generation.generation_id != corrupt_id

    assert store.slot_status(slot, "s1").state == "current"


def test_a_generation_whose_directory_is_gone_is_missing_and_a_capture_replaces_it(
    tmp_path: Path,
) -> None:
    """Evicted by another process or deleted by hand, a node's data is gone, not damaged."""
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    identity = slot.identity("s1")
    _published_id(store, identity, pl.DataFrame({"a": [1]}))
    shutil.rmtree(tmp_path / _current_dir(store, identity).relative_to(tmp_path))

    assert store.slot_status(slot, "s1").state == "missing"
    with pytest.raises(FileNotFoundError), store.lease(identity):
        pass

    # An automatic capture, which a corrupt generation would refuse, computes it again.
    replacement = _published_id(store, identity, pl.DataFrame({"a": [2]}))

    status = store.slot_status(slot, "s1")
    assert status.state == "current"
    assert status.generation is not None and status.generation.generation_id == replacement
    with store.lease(identity) as generation:
        assert generation.lazy_frame.collect()["a"].to_list() == [2]


def test_only_an_explicit_build_may_refresh(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    identity = _slot(tmp_path).identity("s1")
    artifact = store.stage_node_output(identity)

    with pytest.raises(ValueError, match="explicit build"):
        store.publish_node_output(
            identity,
            artifact,
            columns=NodeSnapshotColumns.all(),
            dependencies={},
            explicit=False,
            profile=ExecutionProfile.TRAINING_PREP,
            refresh=True,
            owner=_owner(identity),
        )
    artifact.close()


@pytest.mark.parametrize("failure", ["describe", "slot_index", "superseded_retirement"])
def test_a_failed_publication_handoff_releases_the_publisher_lease(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    store = NodeSnapshotStore(tmp_path)
    identity = _slot(tmp_path).identity("s1")
    if failure == "superseded_retirement":
        _published_id(store, identity, pl.DataFrame({"a": [0]}))

    def fail(*_args: object, **_kwargs: object) -> object:
        raise OSError("transient storage failure")

    target = {
        "describe": "describe_generation",
        "slot_index": "_write_slot_index_locked",
        "superseded_retirement": "_retire_generation_locked",
    }[failure]
    monkeypatch.setattr(store, target, fail)

    with pytest.raises(OSError, match="transient"):
        _publish(store, identity, pl.DataFrame({"a": [1]}), explicit=True, refresh=True)

    monkeypatch.undo()
    generation_id = store._current_generation_id(identity.digest)
    if failure == "slot_index":
        assert generation_id is None
        return
    assert generation_id is not None
    assert store._in_process_lease_count(identity.digest, generation_id) == 0
    generation_dir = store._generation_dir(identity.digest, generation_id)
    assert list(generation_dir.glob(".lease-*")) == []


def test_a_lease_validates_only_after_its_marker_protects_the_generation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = NodeSnapshotStore(tmp_path)
    identity = _slot(tmp_path).identity("s1")
    generation_id = _published_id(store, identity, pl.DataFrame({"a": [1]}))
    generation_dir = store._generation_dir(identity.digest, generation_id)
    real_validate = store._metadata_from_path
    seen_markers: list[list[str]] = []

    def validating(*args: object, **kwargs: object):
        seen_markers.append(sorted(path.name for path in generation_dir.glob(".lease-*")))
        return real_validate(*args, **kwargs)

    monkeypatch.setattr(store, "_metadata_from_path", validating)

    with store.lease_generation(identity, generation_id):
        pass
    with store.lease(identity):
        pass

    assert seen_markers == [[f".lease-{store._own_token()}"]] * 2


def test_lease_generation_rejects_a_malformed_generation_id(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    identity = _slot(tmp_path).identity("s1")

    with pytest.raises(ValueError, match="generation id"):
        with store.lease_generation(identity, "../../escape"):
            pass


@pytest.mark.parametrize("writer_mode", ["chunked_write", "write_table"])
def test_publication_reads_no_part_in_full_after_writing_it(
    tmp_path: Path,
    writer_mode: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    identity = slot.identity(f"s1_{writer_mode}")

    artifact = store.stage_node_output(identity)
    frame = pl.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})

    if writer_mode == "chunked_write":
        written = write_parts(artifact.directory, frame.lazy())
        expected_digests = written.digests
        artifact.record_digests(expected_digests)
    else:
        part_file = artifact.part_path(0)
        pq.write_table(frame.to_arrow(), part_file)
        digest = content_hash(part_file)
        expected_digests = {part_file.name: digest}
        artifact.record_digests(expected_digests)

    recorded_paths: list[Path] = []
    real_content_hash = source_cache_module.content_hash

    def recording_content_hash(path: Path) -> str:
        recorded_paths.append(path)
        return real_content_hash(path)

    monkeypatch.setattr("haute._source_cache.content_hash", recording_content_hash)

    with store.publish_node_output(
        identity,
        artifact,
        columns=NodeSnapshotColumns.all(),
        dependencies={},
        explicit=False,
        profile=ExecutionProfile.NODE_SNAPSHOT,
        owner=_owner(identity),
    ) as pub:
        assert pub.outcome == "published"
        assert pub.generation is not None
        assert recorded_paths == []
        assert len(pub.generation.generation.metadata.parts) == len(expected_digests)
        for part in pub.generation.generation.metadata.parts:
            assert part.digest == expected_digests[part.name]


def test_marker_input_providers_match_data_input_types_and_exclude_node_output(
    tmp_path: Path,
) -> None:
    from haute._json_shred._snapshots import API_INPUT_PROVIDER

    # Every Data Input type, plus the tables of a structured API Input.
    expected_data_inputs = branch_values(NODE_CONFIG_MODELS[NodeType.DATA_INPUT]) | {
        API_INPUT_PROVIDER
    }
    assert source_cache_module.NODE_OUTPUT_PROVIDER not in expected_data_inputs
    assert source_cache_module.KNOWN_INPUT_PROVIDERS == expected_data_inputs

    for provider in expected_data_inputs:
        provider_dir = tmp_path / f"input_{provider}"
        provider_dir.mkdir()
        (provider_dir / "provider").write_text(f"{provider}\n", encoding="utf-8")
        assert classify_identity_marker(provider_dir) == "input"

    node_out_dir = tmp_path / "node_out"
    node_out_dir.mkdir()
    (node_out_dir / "provider").write_text(
        f"{source_cache_module.NODE_OUTPUT_PROVIDER}\n", encoding="utf-8"
    )
    assert classify_identity_marker(node_out_dir) == "node_output"
    assert classify_identity_marker(node_out_dir) != "input"


def test_a_holder_that_dies_leaves_nothing_clear_slot_cannot_remove(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A superseded signature a reader held stays reachable after that reader dies.

    Publication leaves such a signature indexed and unpointed rather than
    dropping it: if it were dropped, a holder that died without releasing would
    strand its generation where `clear_slot` (which walks the index) and the
    retired sweep (which knows only `.retired-*`) can never see it — and the
    node would show two datasets with a Clear that cannot remove one.
    """
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    first = slot.identity("s1")
    first_id = _published_id(store, first, pl.DataFrame({"a": [1, 2, 3]}))

    # A reader in another process holds s1: its marker is present and, while the
    # publish runs, its process token reads as alive.
    token = "deadbeefdead"
    generation_dir = store.inputs_root / first.digest / "generations" / first_id
    (generation_dir / f".lease-{token}").touch()
    alive = store._token_alive
    monkeypatch.setattr(
        store, "_token_alive", lambda candidate: True if candidate == token else alive(candidate)
    )

    _published_id(store, slot.identity("s2"), pl.DataFrame({"a": [4, 5, 6]}))
    assert _identity_bytes(store, first) > 0, "a held generation survives the publish, by design"

    monkeypatch.setattr(store, "_token_alive", alive)  # the holder dies without releasing

    store.clear_slot(slot)
    assert _identity_bytes(store, first) == 0
    assert all(owner.generations <= 1 for owner in store.inventory().owners)


@pytest.mark.parametrize("failure_write", [1, 2])
@pytest.mark.parametrize("previous", [False, True])
def test_publication_index_failure_remains_discoverable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure_write: int, previous: bool
) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    first, second = slot.identity("first"), slot.identity("second")
    if previous:
        with _publish(store, first, pl.DataFrame({"a": [1]}), explicit=True):
            pass
    write_index = store._write_slot_index_locked
    calls = 0

    def fail_index(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == failure_write:
            raise OSError("index unavailable")
        return write_index(*args, **kwargs)

    with monkeypatch.context() as patcher:
        patcher.setattr(store, "_write_slot_index_locked", fail_index)
        with pytest.raises(OSError, match="index unavailable"):
            _publish(store, second, pl.DataFrame({"a": [2]}), explicit=True)

    if failure_write == 1:
        assert store._current_generation_id(second.digest) is None
        if previous:
            with store.lease(first) as generation:
                assert generation.lazy_frame.collect()["a"].to_list() == [1]
            assert store.latest_generation(first).retention == "pinned"
    else:
        with store.lease(second) as generation:
            assert generation.lazy_frame.collect()["a"].to_list() == [2]
        assert store.latest_generation(second).retention == "pinned"
    store.clear_slot(slot)
    assert _slot_generation_bytes(store, tmp_path) == 0


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("same_signature", [False, True])
def test_failed_pointer_preserves_previous_data_and_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, explicit: bool, same_signature: bool
) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    first = slot.identity("first")
    second = first if same_signature else slot.identity("second")
    with _publish(store, first, pl.DataFrame({"a": [1]}), explicit=explicit):
        pass
    old_index = store._read_slot_index(slot)

    def fail_pointer(*args, **kwargs):
        raise OSError("pointer unavailable")

    with monkeypatch.context() as patcher:
        patcher.setattr(store, "_write_pointer_locked", fail_pointer)
        with pytest.raises(OSError, match="pointer unavailable"):
            _publish(store, second, pl.DataFrame({"a": [2]}), explicit=True, refresh=True)
    with store.lease(first) as generation:
        assert generation.lazy_frame.collect()["a"].to_list() == [1]
    assert store._read_slot_index(slot)["pinned_identity"] == old_index["pinned_identity"]
    assert store.latest_generation(first).retention == ("pinned" if explicit else "automatic")
    store.clear_slot(slot)
    assert _slot_generation_bytes(store, tmp_path) == 0


@pytest.mark.parametrize("pinned", [False, True])
def test_replacement_preserves_an_old_lease_until_release(tmp_path: Path, pinned: bool) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    first, second = slot.identity("first"), slot.identity("second")
    frame = pl.DataFrame({"a": [1, 2, 3]})
    with _publish(store, first, frame, explicit=pinned):
        pass
    with store.lease(first) as leased:
        with _publish(store, second, frame, explicit=pinned) as publication:
            assert publication.outcome == "published"
        assert_frame_equal(leased.lazy_frame.collect(), frame)
    assert _identity_bytes(store, first) == 0
    assert store.latest_generation(second).retention == ("pinned" if pinned else "automatic")


def test_replacement_keeps_unrelated_datasets(tmp_path: Path) -> None:
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    first = slot.identity("first")
    old = pl.DataFrame({"a": [1]})
    with _publish(store, first, old):
        pass
    unrelated = _slot(tmp_path, "unrelated").identity("first")
    with _publish(store, unrelated, pl.DataFrame({"b": [2]})):
        pass
    second = slot.identity("second")
    replacement = pl.DataFrame({"a": range(100_000)})
    with _publish(store, second, replacement):
        pass
    assert store.latest_generation(first) is None
    with store.lease(second) as generation:
        assert_frame_equal(generation.lazy_frame.collect(), replacement)
    with store.lease(unrelated) as generation:
        assert_frame_equal(generation.lazy_frame.collect(), pl.DataFrame({"b": [2]}))


def _crash_before_publication_pointer(project_root: str) -> None:
    root = Path(project_root)
    store = NodeSnapshotStore(root)

    def terminate(*_args, **_kwargs):
        os._exit(29)

    store._write_pointer_locked = terminate
    _publish(store, _slot(root).identity("interrupted"), pl.DataFrame({"a": [2]}), explicit=True)


def test_interrupted_publication_remains_indexed_and_clearable(tmp_path):
    import multiprocessing

    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    first = slot.identity("first")
    with _publish(store, first, pl.DataFrame({"a": [1]}), explicit=True):
        pass
    process = multiprocessing.get_context("spawn").Process(
        target=_crash_before_publication_pointer,
        args=(str(tmp_path),),
    )
    process.start()
    process.join(30)
    if process.is_alive():
        process.kill()
        process.join(10)
        pytest.fail("publication process did not reach the interruption point")
    assert process.exitcode == 29
    interrupted = slot.identity("interrupted")
    assert interrupted.digest in store._read_slot_index(slot)["identities"]
    assert _identity_bytes(store, interrupted) > 0
    with store.lease(first) as generation:
        assert generation.lazy_frame.collect()["a"].to_list() == [1]
    assert store.latest_generation(first).retention == "pinned"
    store.clear_slot(slot)
    assert _slot_generation_bytes(store, tmp_path) == 0


def test_pointer_and_retention_rollback_failure_preserve_existing_generation(tmp_path, monkeypatch):
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    first = slot.identity("first")
    with _publish(store, first, pl.DataFrame({"a": [1]}), explicit=True):
        pass
    real_write = store._write_slot_index_locked
    calls = 0

    def write_index(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("rollback failed")
        return real_write(*args)

    def fail_pointer(*_args):
        raise OSError("pointer failed")

    with monkeypatch.context() as patcher:
        patcher.setattr(store, "_write_slot_index_locked", write_index)
        patcher.setattr(store, "_write_pointer_locked", fail_pointer)
        with pytest.raises(OSError, match="pointer failed") as error:
            _publish(store, slot.identity("second"), pl.DataFrame({"a": [2]}), explicit=True)
    assert any("rollback failed" in note for note in error.value.__notes__)
    with store.lease(first) as generation:
        assert generation.lazy_frame.collect()["a"].to_list() == [1]
    assert store.latest_generation(first).retention == "pinned"
    store.clear_slot(slot)
    assert _slot_generation_bytes(store, tmp_path) == 0


def test_the_publication_lock_sweep_leaves_entries_it_cannot_judge(tmp_path: Path) -> None:
    locks = tmp_path / ".haute_cache" / "inputs" / ".locks"
    locks.mkdir(parents=True)
    misnamed = locks / "publication-not-a-digest.lock"
    misnamed.write_bytes(b"\0")
    target = tmp_path / "elsewhere.lock"
    target.write_bytes(b"\0")
    linked = locks / f"publication-{'d' * 64}.lock"
    try:
        linked.symlink_to(target)
    except OSError:  # Windows withholds the symlink privilege by default (WinError 1314)
        pytest.skip("a file symlink needs a privilege this platform withholds")

    NodeSnapshotStore(tmp_path)

    assert misnamed.exists() and linked.is_symlink() and target.exists()


def test_a_lease_marker_that_names_no_token_holds_nothing(tmp_path: Path) -> None:
    """Clear retires a generation whose only marker cannot name a process."""
    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    identity = slot.identity("s1")
    generation_id = _published_id(store, identity, pl.DataFrame({"a": [1]}))
    generation_dir = store.inputs_root / identity.digest / "generations" / generation_id
    (generation_dir / ".lease-not-a-token").touch()

    store.clear_slot(slot)

    assert _identity_bytes(store, identity) == 0


def test_clear_reads_a_token_the_sweep_removes_mid_probe_as_dead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sweep that removes a dead token while retirement probes it fails nothing (CACHE-S17)."""
    from haute._file_lock import _LockFileReplacedError

    store = NodeSnapshotStore(tmp_path)
    slot = _slot(tmp_path)
    identity = slot.identity("s1")
    generation_id = _published_id(store, identity, pl.DataFrame({"a": [1]}))
    token = "deadbeefdead"
    generation_dir = store.inputs_root / identity.digest / "generations" / generation_id
    (generation_dir / f".lease-{token}").touch()
    token_file = tmp_path / ".haute_cache" / "inputs" / ".processes" / f"{token}.lock"
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_bytes(b"\0")
    probed: list[Path] = []

    def swept_while_opening(path: Path) -> object:
        probed.append(path)
        raise _LockFileReplacedError("swept while the probe opened it")

    monkeypatch.setattr(source_cache_module, "_open_lock_file", swept_while_opening)

    store.clear_slot(slot)

    assert probed == [token_file]
    assert _identity_bytes(store, identity) == 0
