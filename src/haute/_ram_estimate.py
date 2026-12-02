"""RAM estimation for training — metadata-based approach.

Before materialising a full pipeline for model training, estimate the
memory footprint from parquet metadata alone:

1. Walk the graph backwards from the training node (respecting the
   active source and live-switch pruning) to find ancestor sources.
2. Read parquet row-group metadata — row count and column count — from
   those sources.  This is instant (reads only the file footer).
3. Estimate ``bytes_per_row`` from column count × dtype width, then
   apply the model family's measured training memory profile (a fixed
   part plus a factor on that width).
4. If the estimate exceeds available RAM, calculate a safe row limit.

This replaces the previous probe-based approach which ran a 1 000-row
sample through the pipeline. The probe was fragile: inner joins with no
key overlap in small samples produced zero rows, breaking the estimate.
When source metadata, projected width, or row-cardinality evidence is not
provable, the estimator returns an explicit unavailable result rather than
manufacturing a number.

Host-side observation (what the machine has: available RAM/VRAM, cgroup
headroom) lives in :mod:`haute._host_memory`; this module estimates what
the workload needs and compares the two.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import polars as pl

from haute._api_input_schema import ApiInputSchemaError, is_json_api_input_path
from haute._cardinality import join_cardinality_upper_bound, normalise_join_validation
from haute._column_lineage import RowCardinalityAnalysis, analyze_polars_cardinality
from haute._edge_join import (
    build_edge_join_kwargs,
    edge_join_key_columns_by_role,
    resolve_edge_join_role_indices,
)
from haute._frame_bytes import VIEW_BYTES, series_bytes, series_bytes_per_row
from haute._graph_utils import (
    build_parents_of,
    code_input_bindings,
    edge_input_name,
)
from haute._host_memory import available_ram_bytes, require_positive_available_ram
from haute._logging import get_logger
from haute._node_specs import REQUEST_INPUT_NODE_TYPES, node_spec, node_type_table
from haute._polars_operations import materialisation_factor_basis_points
from haute._polars_selectors import preamble_selector_aliases
from haute._polars_utils import read_parquet_metadata, streaming_collect
from haute._types import GraphEdge, GraphNode, NodeType, PipelineGraph
from haute.errors import ConfigError
from haute.projection import ProjectionEdgeKey

if TYPE_CHECKING:
    from haute.modelling._descriptors import TrainingMemoryProfile

logger = get_logger(component="ram_estimate")


#: Request-local source frames, by node: the frame a source node was given, or for a
#: multi-frame source (a Workbench Input reading its quote) a frame per port, keyed by it.
@dataclass(frozen=True, slots=True)
class RuntimeSourceFiles:
    """The Parquet files a source reads in this run in place of its configured source.

    A deployed bundle serves a Data Input from the snapshot parts it ships, not from the
    project's source cache, so the estimate sizes the source from these files.
    """

    paths: tuple[Path, ...]


RuntimeSourceFrames = Mapping[str, pl.DataFrame | Mapping[str, pl.DataFrame] | RuntimeSourceFiles]

__all__ = [
    "CROSS_JOIN_UNMEASURED_DETAIL",
    "RuntimeSourceFiles",
    "MaterialisationEstimate",
    "MaterialisationEstimateBasis",
    "MaterialisationEstimateState",
    "estimate_gpu_vram_bytes",
    "estimate_materialisation_boundaries",
    "estimate_safe_training_rows",
    "decoded_frame_row_width_bytes",
    "RamEstimate",
    "TrainingEstimateUnavailableReason",
]


def decoded_frame_row_width_bytes(frame: pl.DataFrame) -> float:
    """Estimate one decoded row from a bounded materialised sample."""
    if not isinstance(frame, pl.DataFrame):
        raise TypeError("frame must be a Polars DataFrame")
    if frame.height == 0:
        return float(8 * frame.width)
    return sum(max(8, series_bytes_per_row(column)) for column in frame.get_columns())


class MaterialisationEstimateState(StrEnum):
    """Availability state for a conservative full-boundary estimate."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class MaterialisationEstimateBasis(StrEnum):
    """Evidence used for a materialisation estimate's width."""

    PROVIDED = "provided"
    PROJECTED_COLUMNS = "projected_columns"
    COMPLETE_WIDTH_FALLBACK = "complete_width_fallback"


@dataclass(frozen=True, slots=True)
class MaterialisationEstimate:
    """Conservative peak estimate used to admit a full materialisation.

    Unknown is represented only by ``state=unavailable`` and ``None``.  Zero
    therefore remains an honest estimate for a known-empty input.
    """

    state: MaterialisationEstimateState
    estimated_peak_bytes: int | None
    assumptions: tuple[str, ...] = ()
    unavailable_reason: str | None = None
    basis: MaterialisationEstimateBasis = MaterialisationEstimateBasis.PROVIDED
    depends_on_many_to_many_join: bool = False
    """Whether the only bound on this boundary's rows is a join's row product."""

    def __post_init__(self) -> None:
        if not isinstance(self.basis, MaterialisationEstimateBasis):
            raise TypeError("materialisation estimate basis must be a MaterialisationEstimateBasis")
        if self.state is MaterialisationEstimateState.AVAILABLE:
            if (
                not isinstance(self.estimated_peak_bytes, int)
                or isinstance(self.estimated_peak_bytes, bool)
                or self.estimated_peak_bytes < 0
            ):
                raise ValueError(
                    "an available materialisation estimate requires a non-negative integer"
                )
            if self.unavailable_reason is not None:
                raise ValueError("an available materialisation estimate has no unavailable reason")
        elif self.estimated_peak_bytes is not None:
            raise ValueError("an unavailable materialisation estimate must use None")

    @classmethod
    def available(
        cls,
        estimated_peak_bytes: int,
        *,
        assumptions: Iterable[str] = (),
        basis: MaterialisationEstimateBasis = MaterialisationEstimateBasis.PROVIDED,
        depends_on_many_to_many_join: bool = False,
    ) -> MaterialisationEstimate:
        return cls(
            state=MaterialisationEstimateState.AVAILABLE,
            estimated_peak_bytes=estimated_peak_bytes,
            assumptions=tuple(str(item) for item in assumptions),
            basis=basis,
            depends_on_many_to_many_join=depends_on_many_to_many_join,
        )

    @classmethod
    def unavailable(cls, reason: str) -> MaterialisationEstimate:
        if not reason:
            raise ValueError("an unavailable materialisation estimate requires a reason")
        return cls(
            state=MaterialisationEstimateState.UNAVAILABLE,
            estimated_peak_bytes=None,
            unavailable_reason=reason,
        )


# ---------------------------------------------------------------------------
# GPU VRAM estimation
# ---------------------------------------------------------------------------


# CatBoost GPU stores per row:
#   float32 feature data  (4 bytes/feature)
#   + binarised features  (1 byte/feature)
#   + label/gradient/hessian (12 bytes)
# Plus histogram buffers that depend on border_count and tree depth,
# and ~500 MB CUDA runtime overhead.
# The 2× safety multiplier accounts for CUDA fragmentation,
# CatBoost-internal temporary buffers, and memory that grows during
# tree construction.  Empirically validated: 10M rows × 100 features
# OOM'd an 8 GB GPU at iteration 231/1000, confirming that the raw
# data footprint (~5 GB) roughly doubles during training.
_VRAM_SAFETY_MULTIPLIER = 2.0


def estimate_gpu_vram_bytes(
    n_rows: int,
    n_features: int,
    *,
    border_count: int = 128,
    depth: int = 6,
) -> int:
    """Estimate CatBoost GPU VRAM needed for *n_rows* × *n_features*."""
    feature_bytes = n_rows * n_features * 5  # float32 + binarised
    per_row_bytes = n_rows * 12  # label + gradient + hessian
    n_leaves = 2 ** min(depth, 10)
    histogram_bytes = n_features * border_count * n_leaves * 8

    raw = feature_bytes + per_row_bytes + histogram_bytes
    return int(raw * _VRAM_SAFETY_MULTIPLIER)


# CUDA context, allocator pools and XGBoost's device workspace, measured at
# 88-132 MiB for 200,000 training + 50,000 validation rows x 21 features on
# an RTX 4070 (MOD-F06 probes); rounded up.
_XGBOOST_GPU_BASE_BYTES = 256 * 1024**2


def estimate_xgboost_gpu_vram_bytes(n_rows: int, n_features: int) -> int:
    """Estimate XGBoost ``hist`` GPU VRAM for *n_rows* x *n_features*.

    The device holds the float32 input while sketching plus its compressed
    ELLPACK bins (about five bytes a value), and per-row labels, weights,
    margins and gradient pairs (about twenty bytes a row).
    """
    raw = n_rows * n_features * 5 + n_rows * 20
    return int(raw * _VRAM_SAFETY_MULTIPLIER) + _XGBOOST_GPU_BASE_BYTES


# ---------------------------------------------------------------------------
# Source metadata — source-aware
# ---------------------------------------------------------------------------


class _DetailedSourceMetadata(NamedTuple):
    row_count: int
    column_count: int
    columns: Mapping[str, str]
    column_width_keys: Mapping[str, str]
    column_uncompressed_size_bytes: Mapping[str, int]
    uncompressed_size_bytes: int
    column_expanded_width_bytes: Mapping[str, float] | None = None


class _AncestorSourceMetadata(NamedTuple):
    row_count: int | None
    column_count: int
    sources: tuple[_DetailedSourceMetadata, ...]


class _ResolvedTargetColumns(NamedTuple):
    columns: tuple[str, ...]
    width_columns: Mapping[str, str]


_NO_OPERANDS: Mapping[str, int] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class _ResolvedRowCardinality:
    """One graph node's finite output/peak row proof, or a blocking reason."""

    output_rows: int | None
    peak_rows: int | None
    evidence: tuple[str, ...] = ()
    unavailable_reason: str | None = None
    blocking_node_id: str | None = None
    operand_peak_rows: int | None = None
    """Largest frame one operation of this node's own program consumes."""

    has_cross_join: bool = False
    """Whether this node's own program contains an unmeasured cross join."""

    many_to_many_join_node_ids: tuple[str, ...] = ()
    """The joins without a bounding contract this node or anything upstream has.

    Unlike the cross-join flag this one is inherited: a group-by downstream of
    an undeclared join materialises that join's row product, so the planner has
    to know the product is the only bound there too, and the training estimate
    names these joins instead of presenting the product as a row count.
    """

    operand_reference_counts: Mapping[str, int] = field(default_factory=lambda: _NO_OPERANDS)
    """How many logical join operands each of this node's input names supplies."""

    @property
    def available(self) -> bool:
        return self.output_rows is not None and self.peak_rows is not None

    @property
    def depends_on_many_to_many_join(self) -> bool:
        """Whether the bound rests on any join without a bounding contract."""
        return bool(self.many_to_many_join_node_ids)

    @classmethod
    def proven(
        cls,
        output_rows: int,
        peak_rows: int,
        evidence: Iterable[str],
        *,
        operand_peak_rows: int | None = None,
        has_cross_join: bool = False,
        many_to_many_join_node_ids: tuple[str, ...] = (),
        operand_reference_counts: Mapping[str, int] = _NO_OPERANDS,
    ) -> _ResolvedRowCardinality:
        if (
            not isinstance(output_rows, int)
            or isinstance(output_rows, bool)
            or output_rows < 0
            or not isinstance(peak_rows, int)
            or isinstance(peak_rows, bool)
            or peak_rows < output_rows
        ):
            raise ValueError("row-cardinality proof requires finite non-negative bounds")
        return cls(
            output_rows=output_rows,
            peak_rows=peak_rows,
            evidence=_bounded_cardinality_evidence(evidence),
            # Without a node-local program the node materialises whatever it
            # emits, so its own peak is the operand it consumes.
            operand_peak_rows=peak_rows if operand_peak_rows is None else operand_peak_rows,
            has_cross_join=has_cross_join,
            many_to_many_join_node_ids=many_to_many_join_node_ids,
            operand_reference_counts=operand_reference_counts,
        )

    @classmethod
    def unavailable(
        cls,
        node_id: str,
        reason: str,
    ) -> _ResolvedRowCardinality:
        return cls(
            output_rows=None,
            peak_rows=None,
            unavailable_reason=reason,
            blocking_node_id=node_id,
        )


_MAX_CARDINALITY_EVIDENCE_ITEMS = 64


def _bounded_cardinality_evidence(items: Iterable[str]) -> tuple[str, ...]:
    """Deduplicate and cap planner evidence without hiding truncation."""

    unique = tuple(dict.fromkeys(str(item) for item in items if str(item)))
    if len(unique) <= _MAX_CARDINALITY_EVIDENCE_ITEMS:
        return unique
    retained = unique[: _MAX_CARDINALITY_EVIDENCE_ITEMS - 1]
    return retained + (f"cardinality_evidence_truncated={len(unique) - len(retained)}",)


@dataclass(slots=True)
class _EstimateGraphIndex:
    """Per-estimate graph indexes and memoized metadata/schema results."""

    graph: PipelineGraph
    source: str
    node_map: Mapping[str, GraphNode]
    pruned_edges: tuple[GraphEdge, ...]
    parents: Mapping[str, Sequence[str]]
    metadata_by_node: dict[str, _DetailedSourceMetadata | None]
    columns_by_target: dict[tuple[str, str | None], _ResolvedTargetColumns | None]
    resolving_targets: set[tuple[str, str | None]]
    port_metadata: dict[tuple[str, str], _DetailedSourceMetadata | None]
    cardinality_by_target: dict[tuple[str, str | None], _ResolvedRowCardinality]
    resolving_cardinality: set[tuple[str, str | None]]
    # A Workbench Input's sample as read, by node: every port's frame from one read.
    workbench_frames: dict[str, dict[str, pl.LazyFrame]] = field(default_factory=dict)

    @classmethod
    def build(
        cls,
        graph: PipelineGraph,
        source: str,
        *,
        runtime_source_frames_by_node: RuntimeSourceFrames | None = None,
    ) -> _EstimateGraphIndex:
        """Build an index, optionally overriding source metadata for this request."""
        from haute._execute_lazy import _prune_live_switch_edges
        from haute.execution import canonical_dataframe_execution_graph

        # Measure the files execution opens, not the ones the raw config
        # spells. The executor resolves every local runtime input path through
        # this one resolver before it runs anything, so an estimator that
        # anchored the same relative locator differently would report a row
        # count for a stale copy — or none at all for a file that is simply
        # somewhere else — while the run itself succeeds.
        graph = canonical_dataframe_execution_graph(graph)
        node_map = {node.id: node for node in graph.nodes}
        pruned_edges = tuple(
            _prune_live_switch_edges(
                graph.edges,
                node_map,
                source,
                submodels=graph.submodels,
            )
        )
        runtime_metadata_by_node: dict[str, _DetailedSourceMetadata | None] = {}
        runtime_port_metadata: dict[tuple[str, str], _DetailedSourceMetadata | None] = {}
        if runtime_source_frames_by_node is not None:
            for node_id, frame in runtime_source_frames_by_node.items():
                if isinstance(frame, RuntimeSourceFiles):
                    runtime_metadata_by_node[node_id] = _source_scoped_metadata(
                        _detailed_parquet_metadata(frame.paths), node_id
                    )
                    continue
                if isinstance(frame, Mapping):
                    # A multi-frame source read for this request, a Workbench Input's
                    # quote: each port its own frame and no whole-node summary, so a
                    # consumer is sized from the table that feeds it.
                    for port, port_frame in frame.items():
                        if not isinstance(port_frame, pl.DataFrame):
                            raise TypeError(
                                "runtime_source_frames_by_node port values must be polars "
                                f"DataFrames (node_id={node_id!r}, port={port!r})"
                            )
                        runtime_port_metadata[(node_id, port)] = _detailed_dataframe_metadata(
                            port_frame, node_id
                        )
                    runtime_metadata_by_node[node_id] = None
                    continue
                if not isinstance(frame, pl.DataFrame):
                    raise TypeError(
                        "runtime_source_frames_by_node values must be polars DataFrames "
                        f"(node_id={node_id!r})"
                    )
                runtime_metadata_by_node[node_id] = _detailed_dataframe_metadata(
                    frame,
                    node_id,
                )
        return cls(
            graph=graph,
            source=source,
            node_map=node_map,
            pruned_edges=pruned_edges,
            parents=build_parents_of(list(pruned_edges), set(node_map)),
            metadata_by_node=runtime_metadata_by_node,
            columns_by_target={},
            resolving_targets=set(),
            port_metadata=runtime_port_metadata,
            cardinality_by_target={},
            resolving_cardinality=set(),
        )

    def source_metadata(self, node: GraphNode) -> _DetailedSourceMetadata | None:
        if node.id not in self.metadata_by_node:
            self.metadata_by_node[node.id] = _detailed_source_metadata_for_node(node)
        return self.metadata_by_node[node.id]

    def api_input_port_metadata(
        self,
        node: GraphNode,
        port: str,
    ) -> _DetailedSourceMetadata | None:
        """Metadata for one emitted table of a JSON API-input cache or a Workbench Input."""

        key = (node.id, port)
        if key not in self.port_metadata:
            self.port_metadata[key] = (
                _workbench_input_port_metadata(node, port, self.workbench_frames)
                if node_spec(node.data.nodeType).workbench
                else _json_api_input_port_metadata(node, port)
            )
        return self.port_metadata[key]

    def loaded_source_metadata(self) -> tuple[_DetailedSourceMetadata, ...]:
        """Every source's metadata this index has read so far."""
        return tuple(
            meta
            for meta in (*self.metadata_by_node.values(), *self.port_metadata.values())
            if meta is not None
        )

    def parent_ports(self, child_id: str) -> tuple[tuple[str, str | None], ...]:
        """Return each (parent id, source handle) feeding one node."""

        return tuple(
            (edge.source, edge.sourceHandle)
            for edge in self.pruned_edges
            if edge.target == child_id and edge.source in self.node_map
        )

    def parent_port(self, child_id: str, parent_id: str) -> str | None:
        """Return the handle on one parent edge, or None for a handle-less edge."""

        matches = [
            edge.sourceHandle
            for edge in self.pruned_edges
            if edge.target == child_id and edge.source == parent_id
        ]
        if len(matches) != 1:
            raise RuntimeError(
                f"expected exactly one edge from {parent_id!r} to {child_id!r}; "
                f"found {len(matches)}"
            )
        return matches[0]

    def resolve_columns(
        self,
        target_node_id: str,
        port: str | None = None,
    ) -> _ResolvedTargetColumns | None:
        # The memo key carries the arrival port: two consumers of different
        # tables of the same multi-frame source resolve different columns.
        key = (target_node_id, port)
        if key in self.columns_by_target:
            return self.columns_by_target[key]
        if key in self.resolving_targets:
            raise RuntimeError("cycle encountered while resolving RAM-estimate columns")
        self.resolving_targets.add(key)
        try:
            resolved = _resolve_target_columns_from_index(self, target_node_id, port)
            self.columns_by_target[key] = resolved
            return resolved
        finally:
            self.resolving_targets.remove(key)

    def resolve_cardinality(
        self,
        target_node_id: str,
        port: str | None = None,
    ) -> _ResolvedRowCardinality:
        """Return a memoised finite row bound for one node/arrival port."""

        key = (target_node_id, port)
        if key in self.cardinality_by_target:
            return self.cardinality_by_target[key]
        if key in self.resolving_cardinality:
            raise RuntimeError("cycle encountered while resolving RAM-estimate cardinality")
        self.resolving_cardinality.add(key)
        try:
            resolved = _resolve_row_cardinality_from_index(self, target_node_id, port)
            self.cardinality_by_target[key] = resolved
            return resolved
        finally:
            self.resolving_cardinality.remove(key)


def _parquet_files(path: str | Sequence[Path]) -> list[Path]:
    """The files a Parquet source reads: a list of parts, or the files a path names.

    A path names one file, every file under a folder or every file a pattern matches
    (:func:`haute._json_shred._source_proof.source_files`, the rule a source's
    freshness signature lists them by).
    """
    from haute._json_shred._source_proof import source_files

    if not isinstance(path, str):
        return [Path(part) for part in path]
    return list(source_files(Path(path)))


def _detailed_parquet_metadata(path: str | Sequence[Path]) -> _DetailedSourceMetadata:
    """Return footer-only parquet metadata used by the RAM estimator.

    A multi-part source (a snapshot generation's part files) counts every
    part's rows and bytes; its columns and per-row widths come from the first
    part, which every part shares.
    """
    files = _parquet_files(path)
    if not files:
        raise FileNotFoundError(f"no parquet files match {path}")
    metas = [read_parquet_metadata(file) for file in files]
    first = metas[0]
    columns = dict(first.get("columns", {}))
    column_uncompressed: dict[str, int] = {}
    for meta in metas:
        for name, size in dict(meta.get("column_uncompressed_size_bytes", {})).items():
            column_uncompressed[str(name)] = column_uncompressed.get(str(name), 0) + int(size)
    return _DetailedSourceMetadata(
        row_count=sum(int(meta["row_count"]) for meta in metas),
        column_count=int(first["column_count"]),
        columns=columns,
        column_width_keys={str(column): str(column) for column in columns},
        column_uncompressed_size_bytes=column_uncompressed,
        uncompressed_size_bytes=sum(int(meta.get("uncompressed_size_bytes", 0)) for meta in metas),
        column_expanded_width_bytes=_probe_expanded_variable_widths(
            str(files[0]),
            columns,
            row_count=int(first["row_count"]),
        ),
    )


def _detailed_dataframe_metadata(
    frame: pl.DataFrame,
    node_id: str,
) -> _DetailedSourceMetadata:
    """Return conservative source metadata for an injected runtime frame."""

    row_count = frame.height
    columns = {str(name): str(dtype) for name, dtype in frame.schema.items()}
    column_sizes = {column: series_bytes(frame.get_column(column)) for column in columns}
    return _source_scoped_metadata(
        _DetailedSourceMetadata(
            row_count=row_count,
            column_count=frame.width,
            columns=columns,
            column_width_keys={column: column for column in columns},
            column_uncompressed_size_bytes=column_sizes,
            uncompressed_size_bytes=sum(column_sizes.values()),
            column_expanded_width_bytes=MappingProxyType(
                {column: size / row_count for column, size in column_sizes.items()}
                if row_count > 0
                else {}
            ),
        ),
        node_id,
    )


def _probe_expanded_variable_widths(
    path: str,
    columns: Mapping[str, str],
    *,
    row_count: int,
    max_rows: int = 4096,
) -> Mapping[str, float]:
    """Return bounded in-memory widths for dictionary/variable columns.

    Parquet's uncompressed page size can still describe dictionary codes
    rather than the expanded Arrow/Polars string buffers.  A bounded head probe
    measures the representation the materialisation will actually allocate.
    """
    if row_count <= 0:
        return MappingProxyType({})
    variable_columns = [
        column
        for column, arrow_type in columns.items()
        if _is_variable_width_arrow_type(arrow_type)
    ]
    if not variable_columns:
        return MappingProxyType({})
    probe = streaming_collect(
        pl.scan_parquet(path).select(variable_columns).head(min(row_count, max_rows))
    )
    if probe.height == 0:
        return MappingProxyType({})
    return MappingProxyType(
        {column: series_bytes_per_row(probe.get_column(column)) for column in variable_columns}
    )


def _source_scoped_metadata(
    meta: _DetailedSourceMetadata,
    node_id: str,
) -> _DetailedSourceMetadata:
    return meta._replace(
        column_width_keys={column: f"{node_id}\0{column}" for column in meta.columns},
    )


def _data_input_parquet_artifact(
    config: Mapping[str, Any],
) -> tuple[int | None, tuple[Path, ...]]:
    """Return the Parquet artifact used by a Data Input, with a free row count.

    Snapshot generations carry their row count in verified metadata; a direct
    Parquet source returns ``None`` so callers touch the footer only when they
    actually need the count — each caller reads source metadata at most once.
    """
    from haute._input_providers import source_cache_identity
    from haute._polars_io_registry import (
        anchor_config_source_path,
        data_input_is_direct,
        validate_data_input_config,
    )
    from haute._project_context import current_project
    from haute._source_cache import SourceCacheStore

    base_dir = current_project().pipeline_dir
    validated = validate_data_input_config(config)
    if data_input_is_direct(validated):
        anchored = anchor_config_source_path(validated, base_dir)
        return None, tuple(_parquet_files(str(anchored["path"])))

    identity = source_cache_identity(
        validated,
        base_dir=base_dir,
    )
    generation = SourceCacheStore(current_project().root).open_generation(identity)
    return generation.metadata.row_count, generation.data_paths


def _workbench_input_port_metadata(
    node: GraphNode, port: str, read: dict[str, dict[str, pl.LazyFrame]]
) -> _DetailedSourceMetadata | None:
    """Return the metadata of one table of a Workbench Input: its sample's rows.

    A Workbench Input reads no file, so its table is sized from the frame it
    yields: its sample's rows, or a single row of nulls. Tables that fail leave
    the size unknown; a sample that does not fit them raises, so a preview says
    what to correct rather than that a size is unknown. The sample is read whole
    whichever port is asked for, so *read* keeps a node's frames from its first
    port for the rest.
    """
    from haute._workbench_input import workbench_table_frames, workbench_table_labels
    from haute._workbench_tables import WorkbenchTablesError

    config = dict(node.data.config)
    try:
        labels = workbench_table_labels(config)
    except WorkbenchTablesError as exc:
        logger.warning(
            "workbench_input_port_metadata_failed", node_id=node.id, port=port, error=str(exc)
        )
        return None
    if port not in labels:
        return None
    if node.id not in read:
        read[node.id] = workbench_table_frames(config)
    return _detailed_dataframe_metadata(streaming_collect(read[node.id][port]), node.id)


def _json_api_input_port_metadata(node: GraphNode, port: str) -> _DetailedSourceMetadata | None:
    """Return the published snapshot metadata of one emitted table of a JSON API input.

    Each emitting table of a structured API input is its own input snapshot,
    so the node as a whole has no single (row_count, column_count) summary —
    but each table does, and an edge names the exact table it carries.
    Resolving per port is what lets a downstream boundary be estimated at all.

    Automatic preparation publishes the tables before strategy planning, so
    this reads the generation the execution will read; a table with no
    generation leaves the estimate unavailable.
    """
    from haute._builders import _config_with_resolved_data_path
    from haute._json_shred._snapshots import api_input_snapshot_source
    from haute._project_context import current_project
    from haute._source_cache import SourceCacheStore

    config = _config_with_resolved_data_path(node.data.config)
    raw_path = config.get("path", "")
    if not isinstance(raw_path, str) or not raw_path:
        return None
    try:
        source = api_input_snapshot_source(config, raw_path)
        try:
            identity = source.table(port).identity
        except KeyError:
            return None
        generation = SourceCacheStore(current_project().root).open_generation(identity)
        return _source_scoped_metadata(
            _detailed_parquet_metadata(generation.data_paths),
            node.id,
        )
    except FileNotFoundError:
        return None
    except (
        ApiInputSchemaError,
        OSError,
        TypeError,
        ValueError,
        pl.exceptions.PolarsError,
    ) as exc:
        logger.warning(
            "api_input_port_metadata_failed",
            node_id=node.id,
            port=port,
            error=str(exc),
        )
    return None


def _request_input_source_metadata(node: GraphNode) -> _DetailedSourceMetadata | None:
    path = node.data.config.get("path", "")
    if not path:
        return None
    if isinstance(path, str) and is_json_api_input_path(path):
        # v2 per-frame caches are one parquet per emit-true table,
        # so there's no single (row_count, column_count) summary
        # to return. Conservative None lets the caller fall back
        # to its "unknown source size" branch.
        return None
    if Path(path).exists():
        return _source_scoped_metadata(_detailed_parquet_metadata(path), node.id)
    return None


def _data_input_source_metadata(node: GraphNode) -> _DetailedSourceMetadata | None:
    _, snapshot_paths = _data_input_parquet_artifact(node.data.config)
    return _source_scoped_metadata(
        _detailed_parquet_metadata(snapshot_paths),
        node.id,
    )


def _constant_source_metadata(node: GraphNode) -> _DetailedSourceMetadata:
    """A Constant's one row, sized from the frame it yields: it reads no file."""
    from haute._node_apply import constant_frame

    frame = constant_frame(node.data.config.get("values") or [])
    return _detailed_dataframe_metadata(streaming_collect(frame), node.id)


#: How the estimate reads each source's size from its stored metadata; ``None``
#: for a node type it does not size from metadata.
_SOURCE_METADATA_READERS: Mapping[
    NodeType, Callable[[GraphNode], _DetailedSourceMetadata | None] | None
] = node_type_table(
    "RAM estimate source metadata",
    {
        NodeType.API_INPUT: _request_input_source_metadata,
        NodeType.WORKBENCH_INPUT: _request_input_source_metadata,
        NodeType.DATA_INPUT: _data_input_source_metadata,
        NodeType.CONSTANT: _constant_source_metadata,
        NodeType.DATA_OUTPUT: None,
        NodeType.POLARS: None,
        NodeType.EDGE_JOIN: None,
        NodeType.MODEL_SCORE: None,
        NodeType.BANDING: None,
        NodeType.RATING_STEP: None,
        NodeType.OUTPUT: None,
        NodeType.WORKBENCH_OUTPUT: None,
        NodeType.EXPLORE: None,
        NodeType.EXTERNAL_FILE: None,
        NodeType.LIVE_SWITCH: None,
        NodeType.MODELLING: None,
        NodeType.OPTIMISER: None,
        NodeType.SCENARIO_EXPANDER: None,
        NodeType.OPTIMISER_APPLY: None,
        NodeType.SUBMODEL: None,
        NodeType.SUBMODEL_PORT: None,
    },
)

#: Sources whose size the estimate reads from their metadata.
_SIZED_SOURCE_TYPES: frozenset[NodeType] = frozenset(
    node_type for node_type, reader in _SOURCE_METADATA_READERS.items() if reader is not None
)


def _detailed_source_metadata_for_node(node: GraphNode) -> _DetailedSourceMetadata | None:
    """Return detailed parquet source metadata for a source node, or None."""
    reader = _SOURCE_METADATA_READERS[node.data.nodeType]
    if reader is None:
        return None
    try:
        return reader(node)
    except (OSError, TypeError, ValueError) as exc:
        logger.warning("source_metadata_failed", node_id=node.id, error=str(exc))
        return None


def _detailed_ancestor_source_metadata(
    graph: PipelineGraph,
    target_node_id: str,
    source: str = "live",
    *,
    _index: _EstimateGraphIndex | None = None,
) -> _AncestorSourceMetadata:
    from haute._topo import ancestors

    index = _index or _EstimateGraphIndex.build(graph, source)
    ancestor_ids = ancestors(
        target_node_id,
        list(index.pruned_edges),
        set(index.node_map),
    )

    max_rows: int | None = None
    max_cols: int = 0
    sources: list[_DetailedSourceMetadata] = []

    reachable = set(ancestor_ids) | {target_node_id}
    for nid in sorted(ancestor_ids):
        node = index.node_map.get(nid)
        if node is None:
            continue
        if node.data.nodeType not in _SIZED_SOURCE_TYPES:
            continue
        node_metadata = [index.source_metadata(node)]
        if node_metadata[0] is None and node.data.nodeType in REQUEST_INPUT_NODE_TYPES:
            # A multi-frame JSON API input has no whole-node summary. Size it
            # from exactly the tables that feed this target, not from every
            # table it could emit.
            node_metadata = [
                index.api_input_port_metadata(node, port)
                for port in _feeding_ports(index, nid, reachable)
            ]
        for meta in node_metadata:
            if meta is None:
                continue
            sources.append(meta)
            if max_rows is None or meta.row_count > max_rows:
                max_rows = meta.row_count
            max_cols = max(max_cols, meta.column_count)

    return _AncestorSourceMetadata(max_rows, max_cols, tuple(sources))


def _feeding_ports(
    index: _EstimateGraphIndex,
    source_node_id: str,
    reachable: set[str],
) -> tuple[str, ...]:
    """Return the distinct source handles this node contributes to `reachable`."""

    ports = {
        edge.sourceHandle
        for edge in index.pruned_edges
        if edge.source == source_node_id and edge.target in reachable and edge.sourceHandle
    }
    return tuple(sorted(ports))


def _inherited_many_to_many(
    parents: Iterable[_ResolvedRowCardinality], *own: str
) -> tuple[str, ...]:
    """The unbounded joins already-proven inputs depend on, then *own*, each once."""

    joins = (*(join for parent in parents for join in parent.many_to_many_join_node_ids), *own)
    return tuple(dict.fromkeys(joins))


def _cardinality_from_analysis(
    node_id: str,
    analysis: RowCardinalityAnalysis,
    input_results: Iterable[_ResolvedRowCardinality],
    *,
    prior_evidence: Iterable[str] = (),
) -> _ResolvedRowCardinality:
    """Combine one local AST proof with already-proven parent bounds."""

    if not analysis.supported:
        return _ResolvedRowCardinality.unavailable(node_id, analysis.reason)
    assert analysis.output_upper_bound is not None
    assert analysis.peak_upper_bound is not None
    parents = tuple(input_results)
    parent_peak = max((result.peak_rows or 0 for result in parents), default=0)
    return _ResolvedRowCardinality.proven(
        analysis.output_upper_bound,
        max(parent_peak, analysis.peak_upper_bound),
        (
            *(item for result in parents for item in result.evidence),
            *prior_evidence,
            *(f"node={node_id}:{item}" for item in analysis.evidence),
        ),
        # Both are facts about this node's own program: an ancestor's join does
        # not make this node's boundary a cross join, and its operands are
        # already folded into this node's input bounds.
        operand_peak_rows=analysis.operand_peak_rows,
        has_cross_join=analysis.has_cross_join,
        # This one *is* inherited: the row product an upstream join can emit is
        # exactly what this node materialises.
        many_to_many_join_node_ids=_inherited_many_to_many(
            parents, *((node_id,) if analysis.depends_on_many_to_many_join else ())
        ),
        operand_reference_counts=analysis.operand_reference_counts,
    )


def _cardinality_name_bindings(
    index: _EstimateGraphIndex,
    node: GraphNode,
    edges: Sequence[GraphEdge],
    *,
    alias_first_as_df: bool = False,
) -> Mapping[str, str] | None:
    """Map every name the node's code can see to the edge id it binds.

    The runtime naming rules are :func:`code_input_bindings`', so the
    cardinality inputs and the estimator's operand accounting cannot disagree
    about which edge an alias refers to. A mapping the runtime would reject
    raises here rather than yielding a plausible-looking estimate for a graph
    that cannot run; one not even shaped like a mapping leaves nothing to
    analyse, so the estimate is unavailable rather than an error.
    """
    return code_input_bindings(
        node,
        edges,
        node_map=index.node_map,
        submodels=index.graph.submodels,
        alias_first_as_df=alias_first_as_df,
    )


def _named_cardinality_inputs(
    index: _EstimateGraphIndex,
    node: GraphNode,
    edge_results: Sequence[tuple[GraphEdge, _ResolvedRowCardinality]],
    *,
    alias_first_as_df: bool = False,
) -> Mapping[str, _ResolvedRowCardinality] | None:
    """Mirror runtime edge/input_mapping names for AST cardinality analysis."""

    bindings = _cardinality_name_bindings(
        index,
        node,
        [edge for edge, _result in edge_results],
        alias_first_as_df=alias_first_as_df,
    )
    if bindings is None:
        return None
    result_by_edge = {edge.id: result for edge, result in edge_results}
    by_name: dict[str, tuple[str, _ResolvedRowCardinality]] = {
        name: (edge_id, result_by_edge[edge_id])
        for name, edge_id in bindings.items()
        if edge_id in result_by_edge
    }

    return MappingProxyType({name: result for name, (_edge_id, result) in by_name.items()})


def _passthrough_cardinality(
    node_id: str,
    parents: Sequence[_ResolvedRowCardinality],
    selected_index: int = 0,
    *,
    evidence: str = "row_cardinality_preserved",
) -> _ResolvedRowCardinality:
    if not parents or selected_index < 0 or selected_index >= len(parents):
        return _ResolvedRowCardinality.unavailable(node_id, "input_cardinality_unavailable")
    selected = parents[selected_index]
    assert selected.output_rows is not None and selected.peak_rows is not None
    return _ResolvedRowCardinality.proven(
        selected.output_rows,
        max(result.peak_rows or 0 for result in parents),
        (
            *(item for result in parents for item in result.evidence),
            f"node={node_id}:{evidence}",
            f"node={node_id}:cardinality_output_upper_bound={selected.output_rows}",
        ),
        many_to_many_join_node_ids=_inherited_many_to_many(parents),
    )


def _edge_index_for_input_name(
    edge_results: Sequence[tuple[GraphEdge, _ResolvedRowCardinality]],
    index: _EstimateGraphIndex,
    input_name: object,
) -> int | None:
    """Return the position of the one edge whose executable name is *input_name*.

    Estimation never raises for a stale or ambiguous selector; ``None`` lets
    the caller report the cardinality as unavailable instead. A malformed edge
    (an apiInput edge with no frame label) has no derivable name, so it simply
    matches nothing here — the node builder is the fail-loud point for it.
    """
    if not isinstance(input_name, str) or not input_name:
        return None
    matching = [
        edge_index
        for edge_index, (edge, _result) in enumerate(edge_results)
        if _safe_edge_input_name(edge, index) == input_name
    ]
    return matching[0] if len(matching) == 1 else None


def _safe_edge_input_name(edge: GraphEdge, index: _EstimateGraphIndex) -> str | None:
    """Return the edge's executable input name, or ``None`` when undecidable."""

    try:
        return edge_input_name(
            edge,
            index.node_map[edge.source],
            submodels=index.graph.submodels,
        )
    except (KeyError, ValueError):
        return None


def _code_cardinality(
    index: _EstimateGraphIndex,
    node: GraphNode,
    edge_results: tuple[tuple[GraphEdge, _ResolvedRowCardinality], ...],
    parents: tuple[_ResolvedRowCardinality, ...],
    *,
    selector_aliases: frozenset[str],
    alias_first_as_df: bool = False,
) -> _ResolvedRowCardinality:
    """Bound a code node's output rows from its code and its named inputs' bounds."""
    bindings = _named_cardinality_inputs(
        index, node, edge_results, alias_first_as_df=alias_first_as_df
    )
    if not bindings:
        return _ResolvedRowCardinality.unavailable(node.id, "invalid_input_name_binding")
    code = node.data.config.get("code")
    if not isinstance(code, str) or not code.strip():
        return _ResolvedRowCardinality.unavailable(node.id, "empty_code")
    analysis = analyze_polars_cardinality(
        code,
        {name: cast(int, result.output_rows) for name, result in bindings.items()},
        selector_aliases=selector_aliases,
    )
    return _cardinality_from_analysis(node.id, analysis, parents)


_EdgeRows = tuple[tuple[GraphEdge, _ResolvedRowCardinality], ...]

#: Proves one node's rows from the node, the port it is reached through, and the
#: preamble's selector aliases.
_RowCardinalityHandler = Callable[
    [_EstimateGraphIndex, GraphNode, str | None, frozenset[str]], _ResolvedRowCardinality
]

#: Proves one node's rows from its incoming edges' proven rows (and the parents'
#: results in edge order).
_ParentRowsHandler = Callable[
    [
        _EstimateGraphIndex,
        GraphNode,
        _EdgeRows,
        tuple[_ResolvedRowCardinality, ...],
        frozenset[str],
    ],
    _ResolvedRowCardinality,
]


def _from_parents(handler: _ParentRowsHandler) -> _RowCardinalityHandler:
    """A handler that first proves every incoming edge, returning the first unproven one."""

    def resolve(
        index: _EstimateGraphIndex,
        node: GraphNode,
        port: str | None,
        selector_aliases: frozenset[str],
    ) -> _ResolvedRowCardinality:
        incoming_edges = tuple(
            edge
            for edge in index.pruned_edges
            if edge.target == node.id and edge.source in index.node_map
        )
        edge_results = tuple(
            (edge, index.resolve_cardinality(edge.source, edge.sourceHandle))
            for edge in incoming_edges
        )
        for _edge, result in edge_results:
            if not result.available:
                return result
        parents = tuple(result for _edge, result in edge_results)
        return handler(index, node, edge_results, parents, selector_aliases)

    return resolve


def _source_row_count(
    node_id: str, metadata: _DetailedSourceMetadata | None
) -> _ResolvedRowCardinality:
    if metadata is None:
        return _ResolvedRowCardinality.unavailable(node_id, "source_row_count_unavailable")
    return _ResolvedRowCardinality.proven(
        metadata.row_count,
        metadata.row_count,
        (f"source={node_id}:row_count={metadata.row_count}",),
    )


def _request_input_rows(
    index: _EstimateGraphIndex,
    node: GraphNode,
    port: str | None,
    selector_aliases: frozenset[str],
) -> _ResolvedRowCardinality:
    metadata = index.source_metadata(node)
    if metadata is None and port is not None:
        metadata = index.api_input_port_metadata(node, port)
    return _source_row_count(node.id, metadata)


def _data_input_rows(
    index: _EstimateGraphIndex,
    node: GraphNode,
    port: str | None,
    selector_aliases: frozenset[str],
) -> _ResolvedRowCardinality:
    metadata = index.source_metadata(node)
    base = _source_row_count(node.id, metadata)
    if metadata is None:
        return base
    code = node.data.config.get("code")
    if isinstance(code, str) and code.strip():
        analysis = analyze_polars_cardinality(
            code, {"df": metadata.row_count}, selector_aliases=selector_aliases
        )
        return _cardinality_from_analysis(node.id, analysis, (base,))
    return base


def _constant_rows(
    index: _EstimateGraphIndex,
    node: GraphNode,
    port: str | None,
    selector_aliases: frozenset[str],
) -> _ResolvedRowCardinality:
    return _ResolvedRowCardinality.proven(
        1,
        1,
        (f"source={node.id}:constant_row_count=1",),
    )


def _edge_join_rows(
    index: _EstimateGraphIndex,
    node: GraphNode,
    edge_results: _EdgeRows,
    parents: tuple[_ResolvedRowCardinality, ...],
    selector_aliases: frozenset[str],
) -> _ResolvedRowCardinality:
    if len(edge_results) != 2:
        return _ResolvedRowCardinality.unavailable(node.id, "invalid_join_arity")
    target_handles = [edge.targetHandle for edge, _result in edge_results]
    try:
        left_index, right_index = resolve_edge_join_role_indices(target_handles)
        kwargs = build_edge_join_kwargs(node.data.config)
        left = parents[left_index]
        right = parents[right_index]
        assert left.output_rows is not None and right.output_rows is not None
        validate = cast(str | None, kwargs.get("validate"))
        bound = join_cardinality_upper_bound(
            left.output_rows,
            right.output_rows,
            how=str(kwargs["how"]),
            validate=validate,
        )
        # An Edge Join without a bounding contract carries the row product
        # exactly as an undeclared Polars join does.
        many_to_many = normalise_join_validation(validate) == "m:m"
    except (ConfigError, TypeError, ValueError):
        return _ResolvedRowCardinality.unavailable(node.id, "invalid_join_config")
    return _ResolvedRowCardinality.proven(
        bound.max_rows,
        max(*(result.peak_rows or 0 for result in parents), bound.max_rows),
        (
            *(item for result in parents for item in result.evidence),
            *(f"node={node.id}:{item}" for item in bound.evidence),
        ),
        many_to_many_join_node_ids=_inherited_many_to_many(
            parents, *((node.id,) if many_to_many else ())
        ),
    )


def _transform_rows(
    index: _EstimateGraphIndex,
    node: GraphNode,
    edge_results: _EdgeRows,
    parents: tuple[_ResolvedRowCardinality, ...],
    selector_aliases: frozenset[str],
) -> _ResolvedRowCardinality:
    return _code_cardinality(index, node, edge_results, parents, selector_aliases=selector_aliases)


def _expander_rows(
    index: _EstimateGraphIndex,
    node: GraphNode,
    edge_results: _EdgeRows,
    parents: tuple[_ResolvedRowCardinality, ...],
    selector_aliases: frozenset[str],
) -> _ResolvedRowCardinality:
    if len(parents) != 1:
        return _ResolvedRowCardinality.unavailable(
            node.id,
            "invalid_input_cardinality",
        )
    from haute._node_apply import scenario_step_count

    try:
        steps = scenario_step_count(node.data.config)
    except (TypeError, ValueError, OverflowError):
        return _ResolvedRowCardinality.unavailable(node.id, "invalid_scenario_steps")
    parent = parents[0]
    assert parent.output_rows is not None and parent.peak_rows is not None
    expanded_rows = parent.output_rows * steps
    expanded = _ResolvedRowCardinality.proven(
        expanded_rows,
        max(parent.peak_rows, expanded_rows),
        (
            *parent.evidence,
            f"node={node.id}:scenario_steps={steps}",
            f"node={node.id}:cardinality_output_upper_bound={expanded_rows}",
        ),
        many_to_many_join_node_ids=parent.many_to_many_join_node_ids,
    )
    code = node.data.config.get("code")
    if isinstance(code, str) and code.strip():
        analysis = analyze_polars_cardinality(
            code, {"df": expanded_rows}, selector_aliases=selector_aliases
        )
        return _cardinality_from_analysis(node.id, analysis, (expanded,))
    return expanded


def _single_input_code_rows(
    index: _EstimateGraphIndex,
    node: GraphNode,
    edge_results: _EdgeRows,
    parents: tuple[_ResolvedRowCardinality, ...],
    selector_aliases: frozenset[str],
) -> _ResolvedRowCardinality:
    if len(parents) != 1:
        return _ResolvedRowCardinality.unavailable(
            node.id,
            "invalid_input_cardinality",
        )
    code = node.data.config.get("code")
    if isinstance(code, str) and code.strip():
        assert parents[0].output_rows is not None
        analysis = analyze_polars_cardinality(
            code, {"df": parents[0].output_rows}, selector_aliases=selector_aliases
        )
        return _cardinality_from_analysis(node.id, analysis, parents)
    return _passthrough_cardinality(node.id, parents)


def _code_bounded_rows(no_input_reason: str) -> _ParentRowsHandler:
    """Rows of a node whose optional code bounds them, *no_input_reason* when it has no input."""

    def resolve(
        index: _EstimateGraphIndex,
        node: GraphNode,
        edge_results: _EdgeRows,
        parents: tuple[_ResolvedRowCardinality, ...],
        selector_aliases: frozenset[str],
    ) -> _ResolvedRowCardinality:
        if not parents:
            return _ResolvedRowCardinality.unavailable(node.id, no_input_reason)
        code = node.data.config.get("code")
        if isinstance(code, str) and code.strip():
            return _code_cardinality(
                index,
                node,
                edge_results,
                parents,
                selector_aliases=selector_aliases,
                alias_first_as_df=True,
            )
        return _passthrough_cardinality(node.id, parents)

    return resolve


def _optimiser_rows(
    index: _EstimateGraphIndex,
    node: GraphNode,
    edge_results: _EdgeRows,
    parents: tuple[_ResolvedRowCardinality, ...],
    selector_aliases: frozenset[str],
) -> _ResolvedRowCardinality:
    if not parents:
        return _ResolvedRowCardinality.unavailable(
            node.id,
            "input_cardinality_unavailable",
        )
    selected_index = 0
    data_input = node.data.config.get("data_input")
    if data_input not in (None, ""):
        matched = _edge_index_for_input_name(edge_results, index, data_input)
        if matched is None:
            return _ResolvedRowCardinality.unavailable(
                node.id,
                "invalid_optimiser_input",
            )
        selected_index = matched
    elif len(edge_results) > 1:
        return _ResolvedRowCardinality.unavailable(
            node.id,
            "invalid_optimiser_input",
        )
    return _passthrough_cardinality(node.id, parents, selected_index)


def _optimiser_apply_rows(
    index: _EstimateGraphIndex,
    node: GraphNode,
    edge_results: _EdgeRows,
    parents: tuple[_ResolvedRowCardinality, ...],
    selector_aliases: frozenset[str],
) -> _ResolvedRowCardinality:
    if not parents:
        return _ResolvedRowCardinality.unavailable(
            node.id,
            "input_cardinality_unavailable",
        )
    if node.data.config.get("optimiser_mode") == "ratebook":
        matched = _edge_index_for_input_name(
            edge_results,
            index,
            node.data.config.get("ratebook_input"),
        )
        if matched is None:
            return _ResolvedRowCardinality.unavailable(
                node.id,
                "invalid_optimiser_apply_input",
            )
        return _passthrough_cardinality(node.id, parents, matched)
    output_rows = max(cast(int, result.output_rows) for result in parents)
    return _ResolvedRowCardinality.proven(
        output_rows,
        max(cast(int, result.peak_rows) for result in parents),
        (
            *(item for result in parents for item in result.evidence),
            f"node={node.id}:one_connected_input_selected",
            f"node={node.id}:cardinality_output_upper_bound={output_rows}",
        ),
        many_to_many_join_node_ids=_inherited_many_to_many(parents),
    )


def _single_input_passthrough_rows(
    index: _EstimateGraphIndex,
    node: GraphNode,
    edge_results: _EdgeRows,
    parents: tuple[_ResolvedRowCardinality, ...],
    selector_aliases: frozenset[str],
) -> _ResolvedRowCardinality:
    if len(parents) != 1:
        return _ResolvedRowCardinality.unavailable(
            node.id,
            "invalid_input_cardinality",
        )
    return _passthrough_cardinality(node.id, parents)


def _unsupported_rows(
    index: _EstimateGraphIndex,
    node: GraphNode,
    edge_results: _EdgeRows,
    parents: tuple[_ResolvedRowCardinality, ...],
    selector_aliases: frozenset[str],
) -> _ResolvedRowCardinality:
    return _ResolvedRowCardinality.unavailable(
        node.id,
        "row_semantics_unsupported",
    )


_SINGLE_INPUT_PASSTHROUGH_ROWS = _from_parents(_single_input_passthrough_rows)
_SINGLE_INPUT_CODE_ROWS = _from_parents(_single_input_code_rows)
_UNSUPPORTED_ROWS = _from_parents(_unsupported_rows)

#: How the estimate proves each node type's output and peak rows. A source is
#: proven from its own metadata; every other type first proves its incoming
#: edges, so an unproven parent blocks it before its own rule runs.
_ROW_CARDINALITY: Mapping[NodeType, _RowCardinalityHandler] = node_type_table(
    "RAM estimate row cardinality",
    {
        NodeType.API_INPUT: _request_input_rows,
        NodeType.WORKBENCH_INPUT: _request_input_rows,
        NodeType.DATA_INPUT: _data_input_rows,
        NodeType.CONSTANT: _constant_rows,
        NodeType.EDGE_JOIN: _from_parents(_edge_join_rows),
        NodeType.POLARS: _from_parents(_transform_rows),
        NodeType.SCENARIO_EXPANDER: _from_parents(_expander_rows),
        NodeType.RATING_STEP: _SINGLE_INPUT_CODE_ROWS,
        NodeType.EXPLORE: _SINGLE_INPUT_CODE_ROWS,
        NodeType.MODEL_SCORE: _from_parents(_code_bounded_rows("input_cardinality_unavailable")),
        NodeType.EXTERNAL_FILE: _from_parents(
            _code_bounded_rows("external_object_row_cardinality_unknown")
        ),
        NodeType.OPTIMISER: _from_parents(_optimiser_rows),
        NodeType.OPTIMISER_APPLY: _from_parents(_optimiser_apply_rows),
        NodeType.BANDING: _SINGLE_INPUT_PASSTHROUGH_ROWS,
        NodeType.DATA_OUTPUT: _SINGLE_INPUT_PASSTHROUGH_ROWS,
        NodeType.LIVE_SWITCH: _SINGLE_INPUT_PASSTHROUGH_ROWS,
        NodeType.MODELLING: _SINGLE_INPUT_PASSTHROUGH_ROWS,
        NodeType.SUBMODEL: _SINGLE_INPUT_PASSTHROUGH_ROWS,
        NodeType.SUBMODEL_PORT: _SINGLE_INPUT_PASSTHROUGH_ROWS,
        NodeType.OUTPUT: _UNSUPPORTED_ROWS,
        NodeType.WORKBENCH_OUTPUT: _UNSUPPORTED_ROWS,
    },
)


def _resolve_row_cardinality_from_index(
    index: _EstimateGraphIndex,
    target_node_id: str,
    port: str | None,
) -> _ResolvedRowCardinality:
    """Prove one graph node's output and peak row bounds without executing it."""
    selector_aliases = preamble_selector_aliases(index.graph.preamble or "")

    node = index.node_map.get(target_node_id)
    if node is None:
        return _ResolvedRowCardinality.unavailable(target_node_id, "node_missing")
    return _ROW_CARDINALITY[node.data.nodeType](index, node, port, selector_aliases)


# ---------------------------------------------------------------------------
# Estimation
# ---------------------------------------------------------------------------
#
# Two estimates share the row width. A training job runs in its own worker on the
# sunk training parquet, so its peak is the family's measured profile: a fixed part
# (the engine, its pools and the job's bookkeeping) plus a factor on the width
# (TrainingMemoryProfile, specs/modelling/low-level.md). A materialisation boundary
# is rows x width x 3.0 times the boundary operator's certified factor
# (specs/execution-engine/low-level.md).

_RAM_SAFETY_FACTOR = 0.7
_MIN_SAFE_ROWS = 500

# The materialisation model's overhead on the rows' width, which every boundary
# operator's certified factor multiplies (EXEC-P07).
_OVERHEAD_MULTIPLIER = 3.0

_BYTES_PER_COL = 8  # Float64 in Polars


def _width_ratio(n_cols: int, base_bytes_per_row: float | None) -> tuple[int, int]:
    """The row width as an exact ratio: *base_bytes_per_row*, else 8 bytes a column."""
    if not isinstance(n_cols, int) or isinstance(n_cols, bool) or n_cols < 0:
        raise ValueError("n_cols must be a non-negative integer")
    if base_bytes_per_row is None:
        return n_cols * _BYTES_PER_COL, 1
    if (
        not isinstance(base_bytes_per_row, (int, float))
        or isinstance(base_bytes_per_row, bool)
        or not math.isfinite(base_bytes_per_row)
        or base_bytes_per_row < 0
    ):
        raise ValueError("base_bytes_per_row must be a finite non-negative number")
    return float(base_bytes_per_row).as_integer_ratio()


def _require_row_count(n_rows: int) -> None:
    if not isinstance(n_rows, int) or isinstance(n_rows, bool) or n_rows < 0:
        raise ValueError("n_rows must be a non-negative integer")


def _training_peak_bytes(
    n_rows: int,
    base_bytes_per_row: float,
    profile: TrainingMemoryProfile,
) -> tuple[int, Fraction]:
    """A training job's peak bytes over *n_rows*, and the part each row adds."""
    _require_row_count(n_rows)
    width_numerator, width_denominator = _width_ratio(0, base_bytes_per_row)
    per_row = Fraction(width_numerator * profile.width_factor_basis_points, width_denominator * 100)
    # Rounded up: admission is a safety boundary, and the exact ratio keeps a
    # repeated join product from overflowing a float before the bound is formed.
    return profile.fixed_bytes + math.ceil(n_rows * per_row), per_row


def _estimate_peak_bytes(
    n_rows: int,
    n_cols: int,
    *,
    base_bytes_per_row: float | None = None,
) -> int:
    """A materialisation boundary's peak before its operator factor: rows x width x 3.0."""
    _require_row_count(n_rows)
    width_numerator, width_denominator = _width_ratio(n_cols, base_bytes_per_row)
    overhead_numerator, overhead_denominator = _OVERHEAD_MULTIPLIER.as_integer_ratio()
    # Width probes can produce fractional per-row averages. Admission is a
    # safety boundary, so truncating even one fractional byte is the wrong
    # direction—and the absolute error can grow at extreme join cardinality.
    # Integer rational arithmetic also prevents a repeated join product from
    # overflowing IEEE-754 before Python can form the estimate.
    numerator = n_rows * width_numerator * overhead_numerator
    denominator = width_denominator * overhead_denominator
    return (numerator + denominator - 1) // denominator


class TrainingEstimateUnavailableReason(StrEnum):
    """Why a training estimate cannot size its input (a closed set)."""

    ROW_COUNT_UNPROVABLE = "row_count_unprovable"
    """The target's row cardinality cannot be proven; a blocking node is named."""
    SCHEMA_UNRESOLVABLE = "schema_unresolvable"
    """The row total is known but the target's schema cannot be resolved."""


@dataclass(frozen=True, slots=True)
class RamEstimate:
    """Result of the RAM estimation: sized, or unavailable with one reason.

    An unavailable estimate has ``None`` memory figures rather than zeros, so
    no consumer can read it as an input that fits in no memory at all.
    """

    safe_row_limit: int | None
    """Row limit that fits in RAM, or ``None`` if no limit is needed."""
    total_rows: int | None
    """Proven target row upper bound, or ``None`` when it cannot be proven."""
    estimated_bytes: int | None
    """Estimated peak bytes across all training phases, or ``None`` if unavailable."""
    available_bytes: int
    """Available system RAM in bytes (estimation fails if this is unknown)."""
    bytes_per_row: float | None
    """What each row adds to the peak, or ``None`` if unavailable."""
    was_downsampled: bool
    """Whether a row limit was applied."""
    warning: str | None
    """Human-readable warning message if downsampled, else ``None``."""
    probe_columns: int = 0
    """Number of columns (from source metadata)."""
    unavailable_reason: TrainingEstimateUnavailableReason | None = None
    """Why the estimate has no memory figure, or ``None`` when it has one."""
    blocking_node_id: str | None = None
    """The first node whose rows could not be bounded (``row_count_unprovable`` only)."""
    unbounded_join_node_ids: tuple[str, ...] = ()
    """The joins without a key contract ``total_rows`` depends on, which make it a worst case."""
    fixed_bytes: int | None = None
    """The part of the peak that does not grow with the rows, or ``None`` if unavailable:
    ``estimated_bytes`` is ``fixed_bytes`` plus ``bytes_per_row`` for each row."""
    row_width_bytes: float | None = None
    """The in-memory width each row was sized at, which the family's factor multiplies
    into ``bytes_per_row``; ``None`` if unavailable."""

    def __post_init__(self) -> None:
        reason = self.unavailable_reason
        if self.unbounded_join_node_ids and (self.was_downsampled or self.warning is not None):
            raise ValueError("a worst-case row bound has no downsampling verdict or warning")
        if reason is None:
            if None in (
                self.total_rows,
                self.estimated_bytes,
                self.bytes_per_row,
                self.fixed_bytes,
                self.row_width_bytes,
            ):
                raise ValueError(
                    "an available RAM estimate requires a row total and memory figures"
                )
            if self.blocking_node_id is not None:
                raise ValueError("an available RAM estimate names no blocking node")
            return
        if not isinstance(reason, TrainingEstimateUnavailableReason):
            raise TypeError("unavailable_reason must be a TrainingEstimateUnavailableReason")
        if (
            self.estimated_bytes is not None
            or self.bytes_per_row is not None
            or self.fixed_bytes is not None
            or self.row_width_bytes is not None
            or self.safe_row_limit is not None
            or self.was_downsampled
            or self.warning is not None
            or self.probe_columns != 0
        ):
            raise ValueError(
                "an unavailable RAM estimate has no memory figures, row limit, warning "
                "or probed columns"
            )
        if reason is TrainingEstimateUnavailableReason.ROW_COUNT_UNPROVABLE:
            if self.total_rows is not None or not self.blocking_node_id:
                raise ValueError(
                    "a row_count_unprovable estimate names its blocking node and has no row total"
                )
        elif self.total_rows is None or self.blocking_node_id is not None:
            raise ValueError(
                "a schema_unresolvable estimate keeps its row total and names no blocking node"
            )

    @classmethod
    def row_count_unprovable(cls, blocking_node_id: str, available_bytes: int) -> RamEstimate:
        return cls(
            safe_row_limit=None,
            total_rows=None,
            estimated_bytes=None,
            available_bytes=available_bytes,
            bytes_per_row=None,
            was_downsampled=False,
            warning=None,
            unavailable_reason=TrainingEstimateUnavailableReason.ROW_COUNT_UNPROVABLE,
            blocking_node_id=blocking_node_id,
        )

    @classmethod
    def schema_unresolvable(cls, total_rows: int, available_bytes: int) -> RamEstimate:
        return cls(
            safe_row_limit=None,
            total_rows=total_rows,
            estimated_bytes=None,
            available_bytes=available_bytes,
            bytes_per_row=None,
            was_downsampled=False,
            warning=None,
            unavailable_reason=TrainingEstimateUnavailableReason.SCHEMA_UNRESOLVABLE,
        )


def _resolve_target_columns(
    graph: PipelineGraph,
    target_node_id: str,
    source: str,
    *,
    _index: _EstimateGraphIndex | None = None,
) -> _ResolvedTargetColumns | None:
    """Resolve the detailed target schema through one per-estimate index."""
    index = _index or _EstimateGraphIndex.build(graph, source)
    return index.resolve_columns(target_node_id)


def _edge_join_input_roles(
    node: GraphNode,
    index: _EstimateGraphIndex,
) -> tuple[GraphEdge, GraphEdge] | None:
    incoming = [edge for edge in index.pruned_edges if edge.target == node.id]
    if len(incoming) != 2:
        return None
    try:
        base_index, join_index = resolve_edge_join_role_indices(
            [edge.targetHandle for edge in incoming]
        )
    except ConfigError:
        return None
    return incoming[base_index], incoming[join_index]


def _dedupe_columns(columns: Iterable[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    ordered: list[str] = []
    for column in columns:
        if column in seen:
            continue
        seen.add(column)
        ordered.append(column)
    return tuple(ordered)


def _resolved_from_columns(columns: Iterable[str]) -> _ResolvedTargetColumns:
    deduped = _dedupe_columns(columns)
    return _ResolvedTargetColumns(
        columns=deduped,
        width_columns={column: column for column in deduped},
    )


def _resolved_from_source_metadata(
    meta: _DetailedSourceMetadata,
) -> _ResolvedTargetColumns:
    columns = _dedupe_columns(meta.columns)
    return _ResolvedTargetColumns(
        columns=columns,
        width_columns={column: meta.column_width_keys.get(column, column) for column in columns},
    )


def _dedupe_resolved_columns(
    columns: Iterable[tuple[str, str]],
) -> _ResolvedTargetColumns:
    seen: set[str] = set()
    ordered: list[str] = []
    width_columns: dict[str, str] = {}
    for output_column, width_column in columns:
        if output_column in seen:
            continue
        seen.add(output_column)
        ordered.append(output_column)
        width_columns[output_column] = width_column
    return _ResolvedTargetColumns(tuple(ordered), width_columns)


def _filter_resolved_columns(
    resolved: _ResolvedTargetColumns,
    selected: Iterable[str],
) -> _ResolvedTargetColumns:
    deduped = _dedupe_columns(selected)
    return _ResolvedTargetColumns(
        deduped,
        {column: resolved.width_columns.get(column, column) for column in deduped},
    )


def _has_selected_columns(config: Mapping[str, object]) -> bool:
    selected = config.get("selected_columns")
    return isinstance(selected, list) and len(selected) > 0


def _selected_column_names(config: Mapping[str, object]) -> tuple[str, ...] | None:
    selected = config.get("selected_columns")
    if not isinstance(selected, list) or len(selected) == 0:
        return None
    if not all(isinstance(column, str) for column in selected):
        return None
    return tuple(selected)


def _resolve_edge_join_columns_from_index(
    node: GraphNode,
    index: _EstimateGraphIndex,
) -> _ResolvedTargetColumns | None:
    roles = _edge_join_input_roles(node, index)
    if roles is None:
        return None
    base_edge, join_edge = roles
    kwargs = build_edge_join_kwargs(node.data.config)
    how = kwargs["how"]
    if how not in {"inner", "left"}:
        return None

    base_resolved = index.resolve_columns(base_edge.source, base_edge.sourceHandle)
    join_resolved = index.resolve_columns(join_edge.source, join_edge.sourceHandle)
    if base_resolved is None or join_resolved is None:
        return None

    base_columns = base_resolved.columns
    join_columns = join_resolved.columns
    _, join_key_columns = edge_join_key_columns_by_role(node.data.config)
    coalesce = kwargs.get("coalesce")
    if coalesce is not False:
        coalesced_join_keys = join_key_columns
    else:
        coalesced_join_keys = frozenset()

    suffix = str(kwargs["suffix"])
    output_columns = [
        (column, base_resolved.width_columns.get(column, column)) for column in base_columns
    ]
    base_set = set(base_columns)
    for column in join_columns:
        if column in coalesced_join_keys:
            continue
        width_column = join_resolved.width_columns.get(column, column)
        if column in base_set:
            output_columns.append((f"{column}{suffix}", width_column))
            continue
        output_columns.append((column, width_column))

    return _dedupe_resolved_columns(output_columns)


def _resolve_target_columns_from_index(
    index: _EstimateGraphIndex,
    target_node_id: str,
    arrival_port: str | None = None,
) -> _ResolvedTargetColumns | None:
    """Resolve target columns through one memoized per-estimate graph index.

    `arrival_port` is the source handle the walk reached this node through. It
    matters only at a multi-frame source, where it names which emitted table's
    columns the consumer actually receives.
    """
    from collections import deque

    visited: set[tuple[str, str | None]] = set()
    queue = deque([(target_node_id, arrival_port)])
    while queue:
        nid, port = queue.popleft()
        if (nid, port) in visited:
            continue
        visited.add((nid, port))
        node = index.node_map.get(nid)
        if node is None:
            continue

        selected_columns = _selected_column_names(node.data.config)
        if _has_selected_columns(node.data.config) and selected_columns is None:
            return None

        if node_spec(node.data.nodeType).code == "transform" and _node_code(node):
            code_columns = _resolve_code_node_columns(index, node)
            if code_columns is not None:
                if selected_columns is not None:
                    return _filter_resolved_columns(code_columns, selected_columns)
                return code_columns

        if node_spec(node.data.nodeType).input_roles:
            edge_join_columns = _resolve_edge_join_columns_from_index(node, index)
            if edge_join_columns is not None:
                if selected_columns is not None:
                    return _filter_resolved_columns(edge_join_columns, selected_columns)
                return edge_join_columns

        if selected_columns is not None:
            parent_ports = index.parent_ports(nid)
            if len(parent_ports) == 1:
                parent_id, parent_port = parent_ports[0]
                parent_columns = index.resolve_columns(parent_id, parent_port)
                if parent_columns is not None:
                    return _filter_resolved_columns(parent_columns, selected_columns)
            return _resolved_from_columns(selected_columns)

        if node.data.nodeType in _SIZED_SOURCE_TYPES:
            meta = index.source_metadata(node)
            if meta is None and node.data.nodeType in REQUEST_INPUT_NODE_TYPES and port is not None:
                meta = index.api_input_port_metadata(node, port)
            if meta is not None:
                return _resolved_from_source_metadata(meta)

        queue.extend(sorted(index.parent_ports(nid)))

    return None


def _node_code(node: GraphNode) -> str:
    code = node.data.config.get("code")
    return code if isinstance(code, str) and code.strip() else ""


#: The width key of a column a node computes from nothing it reads: no source holds it,
#: so it is sized as one fixed-width value.
_COMPUTED_WIDTH_KEY = "\0computed\0{}"


def _resolve_code_node_columns(
    index: _EstimateGraphIndex, node: GraphNode
) -> _ResolvedTargetColumns | None:
    """A Polars node's output columns, from its own lineage over its inputs' columns.

    A column the node carries unchanged under an input column's name is sized as that
    column. A column the code computes (``recomputed_columns``), under a new name or an
    input column's, is sized as the widest input column it reads, found by asking the
    lineage what that column alone demands. A computed column can be wider than what it
    reads (a one-byte column cast to eight bytes), so none is charged less than one
    fixed-width value. When the lineage
    cannot follow the code, a node with several inputs is sized as all of them (a
    join or concatenation holds every input's columns), and None leaves a node with
    one input to its input's columns, as the walk to its source finds them.
    """
    from haute._contracts import Contract
    from haute.projection import _analyse_polars_node_lineage

    edges = tuple(
        edge
        for edge in index.pruned_edges
        if edge.target == node.id and edge.source in index.node_map
    )
    if not edges:
        return None
    inputs: dict[ProjectionEdgeKey, _ResolvedTargetColumns] = {}
    for edge in edges:
        resolved = index.resolve_columns(edge.source, edge.sourceHandle)
        if resolved is None:
            return None
        inputs[ProjectionEdgeKey.from_edge(edge)] = resolved
    widths = _source_column_base_widths(index.loaded_source_metadata())

    def widest(width_keys: Iterable[str], column: str) -> str:
        # The computed key is one fixed-width value: the floor for any output column.
        keys = [*width_keys, _COMPUTED_WIDTH_KEY.format(column)]
        return max(keys, key=lambda key: widths.get(key, float(_BYTES_PER_COL)))

    def lineage(demanded: set[str] | None, *, value_dependencies: bool = False) -> Any:
        return _analyse_polars_node_lineage(
            node,
            edges,
            index.node_map,
            {},
            demanded,
            Contract.opaque(),
            submodels=index.graph.submodels,
            selector_aliases=preamble_selector_aliases(index.graph.preamble or ""),
            known_port_columns={
                (edge.source, edge.sourceHandle): frozenset(
                    inputs[ProjectionEdgeKey.from_edge(edge)].columns
                )
                for edge in edges
            },
            value_dependencies=value_dependencies,
        )

    analysed = lineage(None)
    if analysed is None or not analysed[0].supported or analysed[0].exact_output_columns is None:
        if len(inputs) < 2:
            return None
        return _dedupe_resolved_columns(
            (column, resolved.width_columns.get(column, column))
            for resolved in inputs.values()
            for column in resolved.columns
        )
    result, bindings = analysed
    by_name = {binding.name: inputs[binding.key] for binding in bindings}
    pairs: list[tuple[str, str]] = []
    for column in sorted(result.exact_output_columns):
        kept = [
            resolved.width_columns.get(column, column)
            for resolved in by_name.values()
            if column in resolved.columns
        ]
        if kept and column not in result.recomputed_columns:
            pairs.append((column, widest(kept, column)))
            continue
        # A computed column is as wide as what its value is computed from (not what the
        # node's other expressions read), whatever its name: one
        # replaced under an input column's name (``pl.col("description").alias(
        # "risk_text")``) is sized as ``description``, never as the column it replaced.
        alone = lineage({column}, value_dependencies=True)
        read = (
            [
                by_name[name].width_columns.get(read_column, read_column)
                for name, read_columns in alone[0].demands_by_input.items()
                if name in by_name
                for read_column in read_columns
            ]
            if alone is not None and alone[0].supported
            else kept
        )
        pairs.append((column, widest(read, column)))
    return _dedupe_resolved_columns(pairs)


def _edge_join_key_columns_on_path(
    graph: PipelineGraph,
    target_node_id: str,
    source: str,
    *,
    _index: _EstimateGraphIndex | None = None,
) -> frozenset[str]:
    """Return materialized edgeJoin key output columns needed upstream."""
    from haute._topo import ancestors

    index = _index or _EstimateGraphIndex.build(graph, source)
    path_ids = ancestors(target_node_id, list(index.pruned_edges), set(index.node_map)) | {
        target_node_id
    }

    join_keys: set[str] = set()
    for nid in sorted(path_ids):
        node = index.node_map.get(nid)
        if node is None or not node_spec(node.data.nodeType).input_roles:
            continue
        base_keys, joined_keys = edge_join_key_columns_by_role(node.data.config)
        join_keys.update(base_keys)
        roles = _edge_join_input_roles(node, index)
        if roles is None:
            join_keys.update(joined_keys)
            continue

        _, join_edge = roles
        resolved = index.resolve_columns(nid)
        join_resolved = index.resolve_columns(join_edge.source, join_edge.sourceHandle)
        if resolved is None or join_resolved is None:
            join_keys.update(joined_keys)
            continue

        joined_key_width_columns = {
            join_resolved.width_columns.get(column, column) for column in joined_keys
        }
        for column in resolved.columns:
            if resolved.width_columns.get(column, column) in joined_key_width_columns:
                join_keys.add(column)
    return frozenset(join_keys)


def _training_memory_profile(config: Mapping[str, Any]) -> TrainingMemoryProfile:
    """The training memory profile of the family a Modelling node's config trains."""
    from haute.modelling._descriptors import algorithm_descriptor

    return algorithm_descriptor(str(config.get("algorithm", "catboost"))).training_memory


def _tree_model_training_columns(config: Mapping[str, Any]) -> frozenset[str] | None:
    """Columns a tree model trains on (selected features and roles); ``None`` for a GLM."""
    from haute.modelling._train_config import (
        is_glm_config,
        role_column_reasons,
        selected_feature_columns,
    )

    if is_glm_config(config):
        return None
    return frozenset(selected_feature_columns(config)) | frozenset(role_column_reasons(config))


#: Bytes per value of each fixed-width type, by its Arrow name (Parquet metadata) or its
#: Polars name (an injected frame). A type named here holds one fixed-size value per row;
#: any other (text, binary, a dictionary, every nested type) is variable width and is
#: measured from the source.
_FIXED_WIDTH_BYTES: Mapping[str, int] = MappingProxyType(
    {
        **dict.fromkeys(("bool", "boolean", "int8", "uint8", "null"), 1),
        **dict.fromkeys(("int16", "uint16", "halffloat", "float16"), 2),
        **dict.fromkeys(("int32", "uint32", "float", "float32", "date", "date32"), 4),
        **dict.fromkeys(
            (
                "int64",
                "uint64",
                "double",
                "float64",
                "date64",
                "timestamp",
                "datetime",
                "duration",
                "time",
                "time32",
                "time64",
            ),
            8,
        ),
        **dict.fromkeys(("int128", "uint128", "decimal", "decimal128"), 16),
        "decimal256": 32,
    }
)


def _fixed_width_bytes(type_name: str) -> int | None:
    """Bytes per value of a fixed-width type, or None for a variable-width one.

    The type's own name decides, before any parameters (``timestamp[us, UTC]``,
    ``Datetime(time_unit='us')``, ``decimal128(10, 2)``); a nested type's parameters
    name its children, which never make it fixed width.
    """
    head = type_name.strip().lower()
    for separator in ("[", "(", "<"):
        head = head.split(separator, 1)[0]
    return _FIXED_WIDTH_BYTES.get(head.strip())


def _is_variable_width_arrow_type(arrow_type: str) -> bool:
    return _fixed_width_bytes(arrow_type) is None


def _source_column_base_widths(
    sources: tuple[_DetailedSourceMetadata, ...],
) -> dict[str, float]:
    widths: dict[str, float] = {}
    for meta in sources:
        for column, arrow_type in meta.columns.items():
            fixed = _fixed_width_bytes(arrow_type)
            width = float(_BYTES_PER_COL if fixed is None else fixed)
            if meta.row_count > 0 and fixed is None:
                uncompressed_size = meta.column_uncompressed_size_bytes.get(column)
                if uncompressed_size is None and meta.column_count > 0:
                    uncompressed_size = int(meta.uncompressed_size_bytes / meta.column_count)
                if uncompressed_size is not None:
                    width = max(width, math.ceil(uncompressed_size / meta.row_count))
                expanded_widths = meta.column_expanded_width_bytes or {}
                expanded_width = expanded_widths.get(column)
                if expanded_width is not None:
                    width = max(width, math.ceil(expanded_width))
            width_key = meta.column_width_keys.get(column, column)
            widths[width_key] = max(widths.get(width_key, 0.0), width)
            widths[column] = max(widths.get(column, 0.0), width)
    return widths


def _estimate_base_bytes_per_row(
    n_columns: int,
    *,
    target_columns: tuple[str, ...] | None,
    target_width_columns: tuple[str, ...] | None,
    sources: tuple[_DetailedSourceMetadata, ...],
) -> float:
    if not target_columns:
        return float(n_columns * _BYTES_PER_COL)

    width_column_names = target_width_columns or target_columns
    if len(width_column_names) != len(target_columns):
        raise ValueError("target_width_columns must align with target_columns")

    widths = _source_column_base_widths(sources)
    return sum(widths.get(column, float(_BYTES_PER_COL)) for column in width_column_names)


def estimate_safe_training_rows(
    graph: PipelineGraph,
    target_node_id: str,
    build_node_fn: object | None = None,
    *,
    safety_factor: float = _RAM_SAFETY_FACTOR,
    preamble_ns: dict | None = None,
    source: str = "live",
) -> RamEstimate:
    """Estimate whether the full pipeline fits in RAM for training.

    1. Row count from the graph's proven target-cardinality upper bound.
    2. Column count resolved from the lazy plan at the training node
       (captures joins and transforms), minus excluded features.
    3. Peak memory from the node's model family's training memory profile.

    Returns a :class:`RamEstimate` with the decision and warning message.
    """
    # Refusing a zero budget here beats flooring the safe-row calculation to
    # _MIN_SAFE_ROWS against capacity known to be empty; the shared validator
    # keeps this consumer's None/negative/zero semantics and remedies aligned
    # with admission's.
    available = require_positive_available_ram(available_ram_bytes())

    # ── 1. Source metadata and target row-cardinality proof ───────────
    estimate_index = _EstimateGraphIndex.build(graph, source)
    source_metadata = _detailed_ancestor_source_metadata(
        graph,
        target_node_id,
        source,
        _index=estimate_index,
    )
    source_cols = source_metadata.column_count
    cardinality = estimate_index.resolve_cardinality(target_node_id)
    if not cardinality.available:
        logger.info(
            "target_cardinality_unavailable",
            target=target_node_id,
            source=source,
            blocking_node_id=cardinality.blocking_node_id,
            reason=cardinality.unavailable_reason,
        )
        assert cardinality.blocking_node_id is not None
        return RamEstimate.row_count_unprovable(cardinality.blocking_node_id, available)
    assert cardinality.output_rows is not None
    total_rows = cardinality.output_rows
    unbounded_joins = cardinality.many_to_many_join_node_ids

    # ── 2. Column count at the training node ─────────────────────────
    # Walk backwards through the graph from the target and resolve the
    # canonical detailed target schema from selected_columns or source metadata.
    target_columns = _resolve_target_columns(
        graph,
        target_node_id,
        source,
        _index=estimate_index,
    )

    if target_columns is None or not target_columns.columns:
        logger.info(
            "schema_unavailable",
            target=target_node_id,
            source=source,
        )
        return RamEstimate.schema_unresolvable(total_rows, available)

    # A tree model trains only its selected features and role columns; the
    # pipeline projects before sinking, so no other column enters the split
    # or pools. A GLM keeps every column.
    target_node = estimate_index.node_map.get(target_node_id)
    if target_node is None or target_node.data.nodeType != NodeType.MODELLING:
        raise ValueError(
            f"estimate_safe_training_rows sizes a Modelling node, not {target_node_id!r}"
        )
    profile = _training_memory_profile(target_node.data.config)
    trained = _tree_model_training_columns(target_node.data.config)
    excluded = (
        frozenset()
        if trained is None
        else frozenset(column for column in target_columns.columns if column not in trained)
    )
    join_keys_on_path = _edge_join_key_columns_on_path(
        graph,
        target_node_id,
        source,
        _index=estimate_index,
    )
    preserved_excluded_join_keys = excluded & join_keys_on_path
    peak_columns = _filter_resolved_columns(
        target_columns,
        (
            column
            for column in target_columns.columns
            if column not in excluded or column in preserved_excluded_join_keys
        ),
    )
    peak_column_names = peak_columns.columns
    peak_width_column_names = tuple(
        peak_columns.width_columns.get(column, column) for column in peak_column_names
    )
    n_columns = max(len(peak_column_names), 1)

    logger.info(
        "schema_resolved",
        source_cols=source_cols,
        target_cols=n_columns,
        excluded=len(excluded),
        preserved_join_keys=sorted(preserved_excluded_join_keys),
    )

    # ── 3. Peak estimate ────────────────────────────────────────────
    base_bytes_per_row = _estimate_base_bytes_per_row(
        n_columns,
        target_columns=peak_column_names,
        target_width_columns=peak_width_column_names,
        sources=source_metadata.sources,
    )
    peak_bytes, per_row = _training_peak_bytes(total_rows, base_bytes_per_row, profile)
    usable_ram = int(available * safety_factor)
    bytes_per_row = float(per_row)

    logger.info(
        "ram_estimate",
        total_rows=total_rows,
        n_columns=n_columns,
        bytes_per_row=round(bytes_per_row, 1),
        fixed_mb=round(profile.fixed_bytes / 1024**2, 1),
        peak_mb=round(peak_bytes / 1024**2, 1),
        available_mb=round(available / 1024**2, 1),
        usable_mb=round(usable_ram / 1024**2, 1),
    )

    # ── 5. Decision ──────────────────────────────────────────────────
    if peak_bytes <= usable_ram:
        return RamEstimate(
            safe_row_limit=None,
            total_rows=total_rows,
            estimated_bytes=peak_bytes,
            available_bytes=available,
            bytes_per_row=bytes_per_row,
            was_downsampled=False,
            warning=None,
            probe_columns=n_columns,
            unbounded_join_node_ids=unbounded_joins,
            fixed_bytes=profile.fixed_bytes,
            row_width_bytes=base_bytes_per_row,
        )

    # The rows that fit once the fixed part is paid. per_row is positive: every
    # column is charged at least a byte a row.
    row_budget = max(usable_ram - profile.fixed_bytes, 0)
    safe_rows = max(math.floor(row_budget / per_row), _MIN_SAFE_ROWS)

    # A bound resting on an undeclared join is its row product, a worst case:
    # only a proven count says the data will be downsampled.
    warning = (
        None
        if unbounded_joins
        else (
            f"Dataset downsampled to {safe_rows:,} of {total_rows:,} rows to fit in "
            f"available RAM ({available / 1024**3:.1f} GB). "
            f"Estimated peak training memory: {peak_bytes / 1024**3:.1f} GB."
        )
    )
    logger.info(
        "training_row_limit",
        safe_rows=safe_rows,
        total_rows=total_rows,
        unbounded_joins=list(unbounded_joins),
    )

    return RamEstimate(
        safe_row_limit=safe_rows,
        total_rows=total_rows,
        estimated_bytes=peak_bytes,
        available_bytes=available,
        bytes_per_row=bytes_per_row,
        was_downsampled=not unbounded_joins,
        warning=warning,
        probe_columns=n_columns,
        unbounded_join_node_ids=unbounded_joins,
        fixed_bytes=profile.fixed_bytes,
        row_width_bytes=base_bytes_per_row,
    )


def estimate_materialisation_boundaries(
    graph: PipelineGraph,
    target_node_ids: Iterable[str],
    *,
    source: str = "live",
    edge_demands: Mapping[ProjectionEdgeKey, frozenset[str] | None] | None = None,
    runtime_source_frames_by_node: RuntimeSourceFrames | None = None,
    boundary_operators: Mapping[str, Sequence[str]] | None = None,
) -> Iterator[tuple[str, MaterialisationEstimate]]:
    """Yield boundary estimates through one request-local metadata index.

    Results stay lazy so a caller that cannot proceed after an unavailable
    boundary does not probe unrelated later sources. Iterating more than one
    result still shares all graph, schema, and source-metadata memoisation.
    ``runtime_source_frames_by_node`` supplies request-local source metadata
    for injected DataFrames, without reading the replaced configured path: a
    frame per node, or a frame per port, keyed by it, for a multi-frame source.
    ``boundary_operators`` names the planner's boundary operator per node so the
    estimate carries that operator's measured memory factor; a node without one
    is estimated with no operator surcharge.
    """

    estimate_index = _EstimateGraphIndex.build(
        graph,
        source,
        runtime_source_frames_by_node=runtime_source_frames_by_node,
    )
    for target_node_id in target_node_ids:
        yield (
            target_node_id,
            _estimate_materialisation_boundary_from_index(
                graph,
                target_node_id,
                source=source,
                estimate_index=estimate_index,
                edge_demands=edge_demands,
                boundary_operators=(
                    ()
                    if boundary_operators is None
                    else tuple(boundary_operators.get(target_node_id, ()))
                ),
            ),
        )


CROSS_JOIN_UNMEASURED_DETAIL = "cross_join_unmeasured"
"""Estimator detail for a cross join of two sides that may each hold more than one row."""

_PORT_SIZED_BOUNDARY_OPERATORS = frozenset({"join", "join_asof"})
"""Boundaries whose own peak scales with their input ports, not their output.

Every other boundary materialises the frame it produces, so the output bound
sizes it. A join holds both ports and streams its output, and its output bound
carries the many-to-many row product — which still propagates to downstream
nodes' cardinality, and is charged to the downstream frame that materialises it.
"""


def _port_operand_counts(
    incoming_edges: Sequence[GraphEdge],
    estimate_index: _EstimateGraphIndex,
    node: GraphNode,
    operand_reference_counts: Mapping[str, int],
) -> dict[ProjectionEdgeKey, int] | None:
    """Map each incoming edge to how many join operands it supplies.

    The cardinality analysis counts operands under the names the *code* uses,
    which ``input_mapping`` can alias away from the edge's own name, and several
    aliases can name the same edge. Resolving every counted name back to an edge
    identity and summing there is what keeps ``logical.join(logical, ...)``
    charged twice. A counted name that resolves to no edge means the estimator
    and the analyser disagree about the node's inputs, so the caller must treat
    the estimate as unavailable rather than assume one reference.
    """
    bindings = _cardinality_name_bindings(estimate_index, node, incoming_edges)
    if bindings is None:
        return None
    edge_by_id = {edge.id: edge for edge in incoming_edges}
    # An edge the program never names is still passed to the node, so it is
    # resident once; only *extra* references have to be counted.
    counts: dict[ProjectionEdgeKey, int] = {
        ProjectionEdgeKey.from_edge(edge): 0 for edge in incoming_edges
    }
    for name, references in operand_reference_counts.items():
        edge_id = bindings.get(name)
        if edge_id is None or edge_id not in edge_by_id:
            return None
        key = ProjectionEdgeKey.from_edge(edge_by_id[edge_id])
        counts[key] = counts[key] + max(0, references)
    return {key: max(1, references) for key, references in counts.items()}


def _estimate_materialisation_boundary_from_index(
    graph: PipelineGraph,
    target_node_id: str,
    *,
    source: str,
    estimate_index: _EstimateGraphIndex,
    edge_demands: Mapping[ProjectionEdgeKey, frozenset[str] | None] | None,
    boundary_operators: Sequence[str] = (),
) -> MaterialisationEstimate:
    """Estimate one boundary using an already prepared request-local index.

    ``boundary_operators`` is every materialising operator of the target node in
    evaluation order. A node can chain several (``df.unique(...).reverse()``),
    and each one materialises the frame, so the estimate carries the *largest*
    measured factor among them rather than the first one's.
    """

    # max, not first: the node pays the worst of the operators it chains.
    factor_basis_points = max(
        (materialisation_factor_basis_points(operator) for operator in boundary_operators),
        default=100,
    )
    operator_assumptions: tuple[str, ...] = (
        (
            f"boundary_operator={boundary_operators[0]}",
            f"boundary_operators={','.join(boundary_operators)}",
        )
        if boundary_operators
        else ()
    ) + (f"materialisation_factor_basis_points={factor_basis_points}",)

    source_metadata = _detailed_ancestor_source_metadata(
        graph,
        target_node_id,
        source,
        _index=estimate_index,
    )
    cardinality = estimate_index.resolve_cardinality(target_node_id)
    if not cardinality.available:
        assert cardinality.unavailable_reason is not None
        if cardinality.unavailable_reason == "source_row_count_unavailable":
            return MaterialisationEstimate.unavailable("source_row_count_unavailable")
        blocking_node_id = cardinality.blocking_node_id or target_node_id
        return MaterialisationEstimate.unavailable(
            f"row_cardinality_unavailable:{blocking_node_id}:{cardinality.unavailable_reason}"
        )
    assert cardinality.output_rows is not None and cardinality.peak_rows is not None
    total_rows = cardinality.peak_rows
    cardinality_assumptions = cardinality.evidence + (
        f"cardinality_output_upper_bound={cardinality.output_rows}",
        f"cardinality_peak_upper_bound={cardinality.peak_rows}",
    )
    incoming_edges = tuple(
        edge
        for edge in estimate_index.pruned_edges
        if edge.target == target_node_id and edge.source in estimate_index.node_map
    )
    resolved_inputs = tuple(
        (
            edge,
            estimate_index.resolve_columns(edge.source, edge.sourceHandle),
        )
        for edge in incoming_edges
    )
    # Only the port-sized rule below charges an edge more than once; every other
    # boundary materialises one frame, whatever fed it.
    port_operand_counts: dict[ProjectionEdgeKey, int] = {}
    if cardinality.has_cross_join and any(
        operator in _PORT_SIZED_BOUNDARY_OPERATORS for operator in boundary_operators
    ):
        # EXEC-P07 measured inner/left/asof joins. A cross join's peak was never
        # probed, so it cannot inherit their admission; its output product still
        # propagates downstream unchanged.
        return MaterialisationEstimate.unavailable(CROSS_JOIN_UNMEASURED_DETAIL)
    if (
        boundary_operators
        and all(operator in _PORT_SIZED_BOUNDARY_OPERATORS for operator in boundary_operators)
        and incoming_edges
        and cardinality.operand_peak_rows is not None
    ):
        # A join's own peak holds its input ports plus a streaming output, and is
        # symmetric in which side builds (EXEC-P07 measured wide and narrow,
        # small-build and big-build). Sizing it from the *output* bound would
        # charge it the many-to-many row product, which is the downstream frame's
        # problem, not this operator's. The port widths are still summed below,
        # so the row bound is the largest operand, not their sum -- and the
        # node's own program supplies it, so a chained join is sized from the
        # previous join's result rather than from the original ports.
        # ...but only when a declared uniqueness contract bounds the output by an
        # operand. The certification lane measured an undeclared three-times
        # fan-out join at 1.57x the input-sized figure, so a many-to-many join's
        # row term is its product; the planner below refuses to admit that
        # number as a real estimate when it does not fit the headroom.
        port_rows = max(cardinality.operand_peak_rows, cardinality.output_rows)
        total_rows = port_rows
        # One edge can supply more than one resident operand: ``df.join(df, ...)``
        # holds the same frame as both ports, and a lookup joined twice in a
        # chain is held twice. Summing each edge's width once would undercount
        # exactly those shapes, so each port's columns are repeated per
        # reference. The row term stays the largest single operand.
        boundary_node = estimate_index.node_map.get(target_node_id)
        resolved_counts = (
            None
            if boundary_node is None
            else _port_operand_counts(
                incoming_edges,
                estimate_index,
                boundary_node,
                cardinality.operand_reference_counts,
            )
        )
        if resolved_counts is None:
            return MaterialisationEstimate.unavailable("join_operand_binding_unresolved")
        port_operand_counts = resolved_counts
        repeated = sum(port_operand_counts.values())
        if repeated != len(incoming_edges):
            cardinality_assumptions += (f"boundary_resident_operand_count={repeated}",)
        cardinality_assumptions += (
            f"boundary_input_rows_upper_bound={port_rows}",
            f"boundary_output_rows_upper_bound={cardinality.output_rows}",
        )
    if total_rows == 0:
        exact_zero_width_proof = (
            bool(incoming_edges)
            and edge_demands is not None
            and all(
                ProjectionEdgeKey.from_edge(edge) in edge_demands
                and edge_demands[ProjectionEdgeKey.from_edge(edge)] is not None
                and resolved is not None
                and bool(resolved.columns)
                and cast(
                    frozenset[str],
                    edge_demands[ProjectionEdgeKey.from_edge(edge)],
                ).issubset(resolved.columns)
                for edge, resolved in resolved_inputs
            )
        )
        return MaterialisationEstimate.available(
            0,
            assumptions=cardinality_assumptions + operator_assumptions,
            basis=(
                MaterialisationEstimateBasis.PROJECTED_COLUMNS
                if exact_zero_width_proof
                else MaterialisationEstimateBasis.COMPLETE_WIDTH_FALLBACK
            ),
            depends_on_many_to_many_join=cardinality.depends_on_many_to_many_join,
        )

    if not incoming_edges:
        resolved_columns = _resolve_target_columns(
            graph,
            target_node_id,
            source,
            _index=estimate_index,
        )
        if resolved_columns is None or not resolved_columns.columns:
            return MaterialisationEstimate.unavailable("target_schema_unavailable")
        column_names = resolved_columns.columns
        width_column_names = tuple(
            resolved_columns.width_columns.get(column, column) for column in column_names
        )
        n_columns = len(column_names)
        basis = MaterialisationEstimateBasis.COMPLETE_WIDTH_FALLBACK
        projection_assumptions: tuple[str, ...] = ()
    else:
        exact_demands = edge_demands is not None and all(
            ProjectionEdgeKey.from_edge(edge) in edge_demands
            and edge_demands[ProjectionEdgeKey.from_edge(edge)] is not None
            for edge in incoming_edges
        )
        fallback_reason: str | None = None
        if exact_demands:
            for edge, resolved in resolved_inputs:
                assert edge_demands is not None
                demand = edge_demands[ProjectionEdgeKey.from_edge(edge)]
                if resolved is None or not resolved.columns:
                    fallback_reason = "complete_schema_unavailable"
                    break
                assert demand is not None
                if not demand.issubset(resolved.columns):
                    fallback_reason = "demanded_column_unmapped"
                    break

        if exact_demands and fallback_reason is None:
            selected: list[tuple[str, str]] = []
            carriers = 0
            for edge, resolved in resolved_inputs:
                assert edge_demands is not None and resolved is not None
                demand = edge_demands[ProjectionEdgeKey.from_edge(edge)]
                assert demand is not None
                names = tuple(column for column in resolved.columns if column in demand)
                if not names:
                    names = (resolved.columns[0],)
                    carriers += 1
                for _reference in range(
                    port_operand_counts.get(ProjectionEdgeKey.from_edge(edge), 1)
                ):
                    selected.extend(
                        (name, resolved.width_columns.get(name, name)) for name in names
                    )
            column_names = tuple(name for name, _width in selected)
            width_column_names = tuple(width for _name, width in selected)
            n_columns = len(selected)
            basis = MaterialisationEstimateBasis.PROJECTED_COLUMNS
            projection_assumptions = (f"projected_column_count={n_columns}",) + (
                (f"cardinality_carrier_columns={carriers}",) if carriers else ()
            )
        else:
            if any(resolved is None or not resolved.columns for _edge, resolved in resolved_inputs):
                return MaterialisationEstimate.unavailable("target_schema_unavailable")
            complete: list[tuple[str, str]] = []
            for edge, resolved in resolved_inputs:
                assert resolved is not None
                for _reference in range(
                    port_operand_counts.get(ProjectionEdgeKey.from_edge(edge), 1)
                ):
                    complete.extend(
                        (name, resolved.width_columns.get(name, name)) for name in resolved.columns
                    )
            column_names = tuple(name for name, _width in complete)
            width_column_names = tuple(width for _name, width in complete)
            n_columns = len(complete)
            basis = MaterialisationEstimateBasis.COMPLETE_WIDTH_FALLBACK
            projection_assumptions = (
                (f"projection_fallback_reason={fallback_reason}",)
                if fallback_reason == "demanded_column_unmapped"
                else ()
            )

    base_bytes_per_row = _estimate_base_bytes_per_row(
        n_columns,
        target_columns=column_names,
        target_width_columns=width_column_names,
        sources=source_metadata.sources,
    )
    base_peak_bytes = _estimate_peak_bytes(
        total_rows,
        n_columns,
        base_bytes_per_row=base_bytes_per_row,
    )
    # The operator factor is measured peak memory beyond the rows x width x
    # overhead model (EXEC-P07), so it multiplies the finished estimate. Integer
    # arithmetic rounds up: admission is a safety boundary.
    peak_bytes = (base_peak_bytes * factor_basis_points + 99) // 100
    return MaterialisationEstimate.available(
        peak_bytes,
        assumptions=(
            *cardinality_assumptions,
            f"full-boundary overhead multiplier={_OVERHEAD_MULTIPLIER:g}",
        )
        + projection_assumptions
        + operator_assumptions,
        basis=basis,
        depends_on_many_to_many_join=cardinality.depends_on_many_to_many_join,
    )


@dataclass(frozen=True, slots=True)
class _SolveMemoryTerms:
    """One mode's fitted terms of the solver session's memory growth, in bytes."""

    fixed: int
    per_quote: float
    per_quote_id_byte: float
    """Per quote, per byte of its quote id."""
    per_quote_extra_constraint: float
    """Per quote, per constraint beyond the first."""
    per_row: float
    per_row_constraint: float
    """Per solver-input row, per constraint."""
    per_quote_factor: float
    """Per quote, per ratebook factor."""


# Fitted to the session's measured growth over ``build_and_solve`` ("Measured
# solve memory" in the optimiser low-level specification), then raised by the
# margin so every measured run is forecast at 1.07-1.25x of its peak.
_SOLVE_MEMORY_TERMS: Mapping[str, _SolveMemoryTerms] = MappingProxyType(
    {
        "online": _SolveMemoryTerms(
            fixed=112 * 1024 * 1024,
            per_quote=132.0,
            per_quote_id_byte=5.0,
            per_quote_extra_constraint=28.0,
            per_row=5.3,
            per_row_constraint=3.0,
            per_quote_factor=0.0,
        ),
        "ratebook": _SolveMemoryTerms(
            fixed=234 * 1024 * 1024,
            per_quote=326.0,
            per_quote_id_byte=7.4,
            per_quote_extra_constraint=50.0,
            per_row=7.1,
            per_row_constraint=0.0,
            per_quote_factor=26.5,
        ),
    }
)
_SOLVE_MEMORY_MARGIN = 1.15


def solver_input_row_width_bytes(*, constraint_count: int, quote_id_bytes: float) -> float:
    """One decoded solver-input row: the Int32 step, Float32 scenario value,
    objective and constraints, and the quote id as a string view."""
    return 4 + 4 + 4 * (1 + constraint_count) + VIEW_BYTES + quote_id_bytes


def forecast_solve_memory_bytes(
    *,
    mode: str,
    quote_count: int,
    row_count: int,
    constraint_count: int,
    factor_count: int,
    quote_id_bytes: float,
    chunk_rows: int,
) -> int:
    """The solver session's memory growth over one solve, from the input's shape.

    The growth is what the session's native cap bounds: its peak over the
    grid build, the solve, the inline frontier, the summary and the as-solved
    apply artifact, less what it held when the command started. The terms are
    fitted to measured runs; the grid build's two decoded reader chunks are
    priced separately because the chunk size is a pipeline setting.
    """
    terms = _SOLVE_MEMORY_TERMS.get(mode)
    if terms is None:
        raise ValueError(f"mode must be 'online' or 'ratebook', got {mode!r}")
    if min(quote_count, row_count, constraint_count, factor_count) < 0:
        raise ValueError("solve-memory forecast counts must not be negative")
    per_quote = (
        terms.per_quote
        + terms.per_quote_id_byte * quote_id_bytes
        + terms.per_quote_extra_constraint * max(0, constraint_count - 1)
        + terms.per_quote_factor * factor_count
    )
    per_row = terms.per_row + terms.per_row_constraint * constraint_count
    reader = (
        2
        * min(row_count, chunk_rows)
        * solver_input_row_width_bytes(
            constraint_count=constraint_count, quote_id_bytes=quote_id_bytes
        )
    )
    fitted = terms.fixed + quote_count * per_quote + row_count * per_row + reader
    return math.ceil(_SOLVE_MEMORY_MARGIN * fitted)


_CHOICE_QUERY_BASE_BYTES = 64 * 1024 * 1024
_CHOICE_SCAN_FACTOR = 4.0
_CHOICE_JOIN_FACTOR = 5.0


def estimate_choice_query_peak_bytes(
    *,
    row_count: int,
    choice_row_width_bytes: float,
    side_row_width_bytes: float | None,
    scans_every_quote: bool,
    joins_every_quote: bool,
    result_rows: int,
) -> int:
    """Peak of one OPT-V09B choice query over *row_count* chosen rows.

    Each term is one pass the query makes; the passes run one after another,
    so the peak is the largest of them. A streamed scan of every chosen row
    decodes whole row groups on every Polars thread at once; a side table's
    key fingerprint scans it the same way (*side_row_width_bytes*, the summed
    decoded width of the side tables the query leases -- the analysis table and,
    for a factor breakdown, the ratebook factor rows -- ``None`` without one); a
    whole-table join (*joins_every_quote*) holds its hash table and both sides'
    in-flight rows; the reducer keeps *result_rows*. The multipliers are
    calibrated against measured peaks ("Measured choice-query memory" in the
    optimiser low-level specification).
    """
    full_width = choice_row_width_bytes + (side_row_width_bytes or 0.0)
    passes = [
        _CHOICE_SCAN_FACTOR * row_count * choice_row_width_bytes if scans_every_quote else 0.0,
        0.0
        if side_row_width_bytes is None
        else _CHOICE_SCAN_FACTOR * row_count * side_row_width_bytes,
        _CHOICE_JOIN_FACTOR * row_count * full_width if joins_every_quote else 0.0,
    ]
    kept = 2 * result_rows * full_width
    return math.ceil(_CHOICE_QUERY_BASE_BYTES + max(passes) + kept)


def estimate_point_apply_peak_bytes(*, row_count: int, row_width_bytes: float) -> int:
    """Peak of materialising one frontier point's apply frame and writing its parquet.

    price-contour returns the whole per-quote frame, and writing the parquet
    holds encoded pages beside it: two frames of the as-solved apply frame's
    decoded width, which a point's frame shares exactly (measured growth at 1M
    quotes: about one frame).
    """
    return math.ceil(_CHOICE_QUERY_BASE_BYTES + 2 * row_count * row_width_bytes)
