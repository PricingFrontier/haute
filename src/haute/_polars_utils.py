"""Polars streaming helpers shared across execution paths."""

from __future__ import annotations

import contextvars
import gc
import math
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Collection, Generator, Iterator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import IO, Any, Literal, TypeVar, cast

import polars as pl
from polars.io.plugins import register_io_source

from haute._execution_context import (
    ExecutionContext,
    ExecutionProfile,
    current_execution_context,
)
from haute._file_ops import atomic_path, ensure_disk_headroom
from haute._hashing import HashingWriter
from haute._logging import get_logger
from haute._pipeline_settings import (
    DEFAULT_STREAMING_CHUNK_SIZE as DEFAULT_STREAMING_CHUNK_SIZE,
)
from haute._pipeline_settings import (
    MAX_STREAMING_CHUNK_SIZE as MAX_STREAMING_CHUNK_SIZE,
)
from haute._polars_dtypes import refuse_wide_integers

logger = get_logger(component="polars_utils")

#: The engines a Haute collect names; Polars' ``auto`` is never left to choose.
CollectEngine = Literal["streaming", "in-memory"]

#: True in the context a Python scan's source runs in (``_register_python_scan``).
_INSIDE_PYTHON_SCAN: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "haute_inside_python_scan", default=False
)

#: The first wait on a background query. Each later wait doubles, up to the caller's
#: ``poll_seconds``, so a query that takes a tenth of a millisecond is not held for ten.
_FIRST_POLL_SECONDS = 0.0002

BOUNDED_MEMORY_EXEMPT_PROFILES = frozenset(
    {
        ExecutionProfile.PREVIEW_EAGER,
        ExecutionProfile.DEPLOY_LIVE,
    }
)


def normalise_execution_profile(
    profile: ExecutionProfile | str | None,
) -> ExecutionProfile | None:
    """Return the canonical profile enum used by every Polars I/O gate."""
    if profile is None or isinstance(profile, ExecutionProfile):
        return profile
    return ExecutionProfile(profile)


def is_bounded_execution_profile(profile: ExecutionProfile | str | None) -> bool:
    """Whether *profile* requires the bounded-memory I/O policy."""
    normalised = normalise_execution_profile(profile)
    return normalised is not None and normalised not in BOUNDED_MEMORY_EXEMPT_PROFILES


def projected_or_carrier_columns(
    schema_columns: Sequence[str],
    demanded: Collection[str],
) -> list[str]:
    """Return schema-ordered demanded columns, keeping one carrier when empty.

    Polars collapses a zero-column select to zero rows. An exact empty logical
    demand means "rows only", so the first schema column is retained to
    preserve the frame's height.
    """
    selected = [column for column in schema_columns if column in demanded]
    if selected or demanded or not schema_columns:
        return selected
    return [schema_columns[0]]


def streaming_collect(
    lf: pl.LazyFrame,
    *,
    execution_context: ExecutionContext | None = None,
    optimizations: pl.QueryOptFlags | None = None,
) -> pl.DataFrame:
    """Collect once through streaming, with polling when a context is active.

    *optimizations* replaces Polars' default optimisation flags for this one query.
    """
    return execution_collect(
        lf,
        execution_context=execution_context,
        engine="streaming",
        optimizations=optimizations,
    )


def _cancellable_collect(
    lf: pl.LazyFrame,
    *,
    execution_context: ExecutionContext,
    engine: CollectEngine,
    poll_seconds: float = 0.01,
    optimizations: pl.QueryOptFlags | None = None,
    sink: bool = False,
) -> pl.DataFrame:
    """Collect in the background while propagating request cancellation.

    Polars runs a background sink on a thread of its pool and holds that thread until
    the sink ends. A *sink* started inside a Python scan is therefore collected on the
    scan's own thread: in the background, the sink of each scan in a chain held a pool
    thread while it waited for the scan below it, and a chain deeper than the pool
    waited for ever. Such a sink is cancelled at the checkpoints around it, and the
    query that reads the scan is still polled.
    """

    if (
        isinstance(poll_seconds, bool)
        or not isinstance(poll_seconds, (int, float))
        or not math.isfinite(poll_seconds)
        or poll_seconds <= 0
    ):
        raise ValueError("poll_seconds must be a positive finite number")

    checkpoint_label = (
        "streaming_collect_before_native"
        if engine == "streaming"
        else "in_memory_collect_before_native"
    )
    poll_label = "streaming_collect_poll" if engine == "streaming" else "in_memory_collect_poll"
    execution_context.checkpoint(label=checkpoint_label)
    execution_context.record_collect()
    # Polars' own defaults stand unless a caller replaces them for this query.
    if sink and _INSIDE_PYTHON_SCAN.get():
        return (
            lf.collect(engine=engine)
            if optimizations is None
            else lf.collect(engine=engine, optimizations=optimizations)
        )
    query = (
        lf.collect(engine=engine, background=True)
        if optimizations is None
        else lf.collect(engine=engine, background=True, optimizations=optimizations)
    )
    wait_seconds = min(_FIRST_POLL_SECONDS, poll_seconds)
    while True:
        result = query.fetch()
        if result is not None:
            return result
        try:
            execution_context.checkpoint(label=poll_label)
        except BaseException:
            try:
                query.cancel()
            except Exception as cancel_exc:
                logger.warning(
                    "native_query_cancel_failed",
                    error=str(cancel_exc),
                    exc_info=True,
                )
            _hold_until_ended(query)
            raise
        time.sleep(wait_seconds)
        wait_seconds = min(wait_seconds * 2, poll_seconds)


def _hold_until_ended(query: Any) -> None:
    """Keep a cancelled background query's handle alive until the query has ended.

    Polars aborts the process when a background query ends after its handle was
    dropped (2.0.0: the query's thread unwraps a failed send), and a cancel does not
    interrupt a Python step the query is waiting on, so the query can outlive the call
    that cancelled it. The caller does not wait: the checkpoint failure that cancelled
    the query propagates at once, and how the query then ended is not reported.
    """

    def wait() -> None:
        with suppress(Exception):
            query.fetch_blocking()

    threading.Thread(target=wait, name="haute-cancelled-query", daemon=True).start()


def cancellable_streaming_collect(
    lf: pl.LazyFrame,
    *,
    execution_context: ExecutionContext,
    poll_seconds: float = 0.01,
) -> pl.DataFrame:
    """Collect through Polars streaming while propagating native cancellation."""
    return _cancellable_collect(
        lf,
        execution_context=execution_context,
        engine="streaming",
        poll_seconds=poll_seconds,
    )


def execution_collect(
    lf: pl.LazyFrame,
    *,
    engine: CollectEngine,
    execution_context: ExecutionContext | None = None,
    poll_seconds: float = 0.01,
    optimizations: pl.QueryOptFlags | None = None,
    sink: bool = False,
) -> pl.DataFrame:
    """Collect on *engine* with native cancellation whenever an execution context is active.

    The engine is the caller's to name: Polars' ``auto`` resolves differently by version
    and by ``POLARS_ENGINE_AFFINITY`` (specs/io-layer). *sink* says *lf* is a lazy sink
    plan, and :func:`execution_sink` alone says so: a sink inside a Python scan runs on
    the scan's thread, not in the background (:func:`_cancellable_collect`).
    """
    if engine not in {"streaming", "in-memory"}:
        raise ValueError("engine must be 'streaming' or 'in-memory'")
    context = execution_context or current_execution_context()
    if context is None:
        if optimizations is None:
            return lf.collect(engine=engine)
        return lf.collect(engine=engine, optimizations=optimizations)
    return _cancellable_collect(
        lf,
        execution_context=context,
        engine=engine,
        poll_seconds=poll_seconds,
        optimizations=optimizations,
        sink=sink,
    )


def bounded_collect_batches(
    lf: pl.LazyFrame,
    *,
    chunk_size: int,
    maintain_order: bool = False,
    execution_context: ExecutionContext | None = None,
    stage_name: str = "collect_batches",
    node_id: str | None = None,
) -> Generator[pl.DataFrame, None, None]:
    """Yield batches of at most ``chunk_size`` rows, never more than one ahead.

    Polars applies no backpressure to ``sink_batches``, ``collect_batches``,
    or a Python source: a consumer slower than the engine let it materialise
    the whole frame (8 GiB for a 10M-row, 60-column frame). Each batch is
    therefore its own query, issued only when the consumer asks for it:

    - sliced — ``lf`` can be sliced at its input (``haute._chunked_writes.
      sliceable``): each batch is ``lf.slice(offset, chunk_size)``. A failure
      in batch k raises after batches 0..k-1; closing early reads no more.
    - in-memory — ``lf`` cannot be sliced, and its run keeps its frames in
      memory (``ExecutionContext.in_memory``: a request of one quote, or a
      preview under the pipeline setting): ``lf`` is collected once and
      sliced, with no row budget. A failure raises before any batch.
    - staged — otherwise ``lf`` is written once, by the chunked writer, into
      a private temporary directory, and its parts are sliced. A failure
      raises before any batch; the directory is removed on exhaustion, close,
      or failure.

    Batches follow the frame's order in every strategy (``maintain_order`` is
    always honoured). An engine failure always raises; it is never read as
    the end of the stream.
    """
    from haute._chunked_writes import (
        _budgeted_rows,
        part_paths,
        scan_parts,
        sliceable,
        write_parts,
    )

    del maintain_order  # every strategy keeps the frame's order
    if not isinstance(chunk_size, int) or isinstance(chunk_size, bool) or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer")
    metrics_context = execution_context or current_execution_context()
    staging: Path | None = None
    try:
        if metrics_context is not None:
            metrics_context.checkpoint(label="before_collect_batches", node_id=node_id)
        source: pl.LazyFrame
        if sliceable(lf):
            source = lf
        elif metrics_context is not None and metrics_context.in_memory:
            # Staging bounds memory this run does not need bounded, and costs a small
            # frame a sink, a temporary directory and three queries.
            with metrics_context.stage(stage_name, node_id=node_id):
                held = execution_collect(lf, execution_context=metrics_context, engine="streaming")
            for offset in range(0, held.height, chunk_size):
                metrics_context.checkpoint(label="after_collect_batch", node_id=node_id)
                yield held.slice(offset, chunk_size)
            return
        else:
            staging = Path(tempfile.mkdtemp(prefix="haute-batches-"))
            write_parts(
                staging,
                lf,
                chunk_rows=chunk_size,
                fast_checkpoint=True,
                execution_context=metrics_context,
                node_id=node_id,
                # Read back here by Polars alone, which reads a 128-bit integer.
                internal=True,
            )
            source = scan_parts(part_paths(staging))
        chunk_size, _, _ = _budgeted_rows(
            chunk_size,
            (source,),
            execution_context=metrics_context,
        )
        total = int(
            execution_collect(
                source.select(pl.len()), execution_context=metrics_context, engine="streaming"
            ).item()
        )
        for offset in range(0, total, chunk_size):
            if metrics_context is not None:
                with metrics_context.stage(stage_name, node_id=node_id):
                    batch = execution_collect(
                        source.slice(offset, chunk_size),
                        execution_context=metrics_context,
                        engine="streaming",
                    )
            else:
                batch = execution_collect(source.slice(offset, chunk_size), engine="streaming")
            if metrics_context is not None:
                metrics_context.checkpoint(label="after_collect_batch", node_id=node_id)
            yield batch
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)


def _validate_scan_declarations(
    input_lf: pl.LazyFrame,
    *,
    schema: pl.Schema,
    generated_columns: Collection[str],
    required_input_columns: Collection[str] | None,
    input_schema: pl.Schema | None,
) -> tuple[frozenset[str], list[str], frozenset[str]]:
    """Check a Python scan's declared columns against its input and output schemas.

    Returns the generated columns, the input's column names, and the input
    columns the transform reads (every input column when undeclared).
    """
    generated = frozenset(generated_columns)
    if input_schema is None:
        input_schema = input_lf.collect_schema()
    mismatched_carried = sorted(
        name
        for name, dtype in schema.items()
        if name not in generated and input_schema.get(name) != dtype
    )
    if mismatched_carried:
        raise ValueError(
            f"non-generated scan columns must be input columns of the same dtype: "
            f"{mismatched_carried}"
        )
    unknown_generated = generated - set(schema.names())
    if unknown_generated:
        raise ValueError(
            f"generated columns are absent from the scan schema: {sorted(unknown_generated)}"
        )
    input_names = input_schema.names()
    required = frozenset(input_names if required_input_columns is None else required_input_columns)
    unknown_required = required - set(input_names)
    if unknown_required:
        raise ValueError(
            f"required input columns are absent from the input: {sorted(unknown_required)}"
        )
    return generated, input_names, required


def row_local_python_scan(
    input_lf: pl.LazyFrame,
    transform: Callable[[pl.DataFrame], pl.DataFrame],
    *,
    schema: pl.Schema,
    generated_columns: Collection[str],
    required_input_columns: Collection[str] | None,
    input_predicates_allowed: bool,
    elide_transform_when_unused: bool,
    input_schema: pl.Schema | None = None,
    execution_context: ExecutionContext | None = None,
    node_id: str | None = None,
) -> pl.LazyFrame:
    """Expose a row-local Python transform to Polars as a scan source.

    Polars treats a Python UDF (``map_batches``) as opaque: no slice passes
    below it, so a ``.head(n)`` downstream still computes the transform over
    every input row. A registered IO source is a scan instead, and the
    optimiser hands it the row limit, projection, and predicate it could push
    down — and only where doing so leaves the query result unchanged (a
    downstream filter, aggregation, window, or join lookup side withholds the
    limit). Polars' scan contract reads ``n_rows`` source rows, then applies
    the predicate, then the projection.

    ``transform`` must be row-local: every output row derives only from the
    input row at the same position, and the output keeps the input's height
    and order. That makes the first ``n_rows`` input rows exactly the source of
    the first ``n_rows`` output rows, so the limit always caps ``input_lf``.
    ``schema`` is the transform's exact output schema and ``generated_columns``
    the columns the transform adds or replaces; every other output column is an
    input column carried through unchanged.

    ``required_input_columns`` are the input columns the transform reads
    (``None``: every input column). A pushed projection narrows the input to
    the requested carried columns plus these. ``input_predicates_allowed``
    lets a pushed predicate that references no generated column filter the
    input before the transform; otherwise every read row is transformed and the
    predicate filters the transformed rows — required when the transform
    validates rows that a downstream filter must not hide.
    ``elide_transform_when_unused`` skips the transform for a read that needs no
    generated column (a count, or a projection of carried columns only); refuse
    it when the transform validates rows. ``input_schema`` lets a caller that
    already threads the input schema avoid re-planning ``input_lf``.
    """
    context = execution_context or current_execution_context()
    caller_context = contextvars.copy_context()
    generated, input_names, required = _validate_scan_declarations(
        input_lf,
        schema=schema,
        generated_columns=generated_columns,
        required_input_columns=required_input_columns,
        input_schema=input_schema,
    )

    def frames(
        with_columns: list[str] | None,
        predicate: pl.Expr | None,
        n_rows: int | None,
        batch_size: int | None,
    ) -> Iterator[pl.DataFrame]:
        source_lf = input_lf if n_rows is None else input_lf.head(n_rows)
        output_predicate = predicate
        if (
            predicate is not None
            and input_predicates_allowed
            and generated.isdisjoint(predicate.meta.root_names())
        ):
            source_lf = source_lf.filter(predicate)
            output_predicate = None
        output_roots = (
            set() if output_predicate is None else set(output_predicate.meta.root_names())
        )
        transform_needed = (
            not elide_transform_when_unused
            or with_columns is None
            or not generated.isdisjoint(with_columns)
            or not generated.isdisjoint(output_roots)
        )
        if with_columns is not None:
            keep = (set(with_columns) | output_roots) - generated
            if transform_needed:
                keep |= required
            source_lf = source_lf.select(projected_or_carrier_columns(input_names, keep))
        for batch in bounded_collect_batches(
            source_lf,
            chunk_size=batch_size or DEFAULT_STREAMING_CHUNK_SIZE,
            maintain_order=True,
            execution_context=context,
            stage_name="row_local_python_scan",
            node_id=node_id,
        ):
            frame = transform(batch) if transform_needed else batch
            if output_predicate is not None:
                frame = frame.filter(output_predicate)
            yield frame

    return _register_python_scan(frames, schema=schema, caller_context=caller_context)


def fanout_python_scan(
    input_lf: pl.LazyFrame,
    expand: Callable[[pl.DataFrame], pl.DataFrame],
    *,
    schema: pl.Schema,
    fanout: int,
    generated_columns: Collection[str],
    required_input_columns: Collection[str] | None,
    input_schema: pl.Schema | None = None,
    execution_context: ExecutionContext | None = None,
    node_id: str | None = None,
) -> pl.LazyFrame:
    """Expose a fixed fan-out Python expansion to Polars as a scan source.

    Polars pushes no slice below an ``explode``: a ``.head(n)`` above a
    row-expanding node still expands every input row and keeps the first ``n``
    of the result, so an interactive preview of a 10M-row frame expanded 11
    ways builds 110M rows to show 100. A registered IO source is a scan
    instead, and the optimiser hands it the row limit and projection it could
    push down — and only where doing so leaves the query result unchanged (a
    downstream filter, aggregation, window, or join lookup side withholds the
    limit).

    ``expand`` must turn a batch of input rows into exactly ``fanout`` output
    rows per input row, in input order, independently of every other row. The
    first ``ceil(n / fanout)`` input rows are then exactly the source of the
    first ``n`` output rows, so the limit always caps ``input_lf``.
    ``schema`` is the expansion's exact output schema and ``generated_columns``
    the columns it adds or replaces; every other output column is an input
    column carried through unchanged. ``required_input_columns`` are the input
    columns ``expand`` reads (``None``: every input column) — a pushed
    projection narrows the input to the requested carried columns plus these.
    """
    if isinstance(fanout, bool) or not isinstance(fanout, int) or fanout < 1:
        raise ValueError(f"fanout must be a positive integer, got {fanout!r}")
    context = execution_context or current_execution_context()
    caller_context = contextvars.copy_context()
    generated, input_names, required = _validate_scan_declarations(
        input_lf,
        schema=schema,
        generated_columns=generated_columns,
        required_input_columns=required_input_columns,
        input_schema=input_schema,
    )

    def frames(
        with_columns: list[str] | None,
        predicate: pl.Expr | None,
        n_rows: int | None,
        batch_size: int | None,
    ) -> Iterator[pl.DataFrame]:
        source_lf = input_lf if n_rows is None else input_lf.head((n_rows + fanout - 1) // fanout)
        if with_columns is not None:
            roots = set() if predicate is None else set(predicate.meta.root_names())
            keep = ((set(with_columns) | roots) - generated) | required
            source_lf = source_lf.select(projected_or_carrier_columns(input_names, keep))
        # Every input row becomes ``fanout`` output rows, so read the input in
        # proportionally smaller batches to keep an expanded batch bounded by
        # the chunk size the caller asked for.
        input_chunk = max(1, (batch_size or DEFAULT_STREAMING_CHUNK_SIZE) // fanout)
        remaining = n_rows
        for batch in bounded_collect_batches(
            source_lf,
            chunk_size=input_chunk,
            maintain_order=True,
            execution_context=context,
            stage_name="fanout_python_scan",
            node_id=node_id,
        ):
            frame = expand(batch)
            if remaining is not None:
                frame = frame.head(remaining)
                remaining -= frame.height
            if predicate is not None:
                frame = frame.filter(predicate)
            yield frame
            if remaining is not None and remaining <= 0:
                return

    return _register_python_scan(frames, schema=schema, caller_context=caller_context)


_ScanFrames = Callable[
    [list[str] | None, pl.Expr | None, int | None, int | None],
    Iterator[pl.DataFrame],
]


def _register_python_scan(
    frames: _ScanFrames,
    *,
    schema: pl.Schema,
    caller_context: contextvars.Context,
) -> pl.LazyFrame:
    """Register *frames* as a Polars IO source run in the caller's context.

    An exception the source raises reaches the caller as itself: Polars hands
    it to every collect, batch and sink seam unchanged. Each frame is cut to the
    columns Polars asks for here (:func:`_projected`), the one place a scan's
    projection is applied.
    """

    def io_source(
        with_columns: list[str] | None,
        predicate: pl.Expr | None,
        n_rows: int | None,
        batch_size: int | None,
    ) -> Iterator[pl.DataFrame]:
        # Polars may call the source on an engine thread; run it with the
        # caller's context variables (execution context, scenario, temp scope).
        run_context = caller_context.copy()
        # Marked in this call's copy alone: a sink the source starts must not run in
        # the background (``_cancellable_collect``).
        run_context.run(_INSIDE_PYTHON_SCAN.set, True)
        iterator = run_context.run(frames, with_columns, predicate, n_rows, batch_size)
        while True:
            try:
                frame = run_context.run(next, iterator)
            except StopIteration:
                return
            yield _projected(frame, with_columns)

    return register_io_source(io_source, schema=schema)


def _projected(frame: pl.DataFrame, with_columns: list[str] | None) -> pl.DataFrame:
    """*frame* cut to *with_columns*, the columns Polars asked a scan for, all of them for
    None. Asked for none, as a cross join or a count reading the scan's rows alone asks, it
    keeps its rows with no columns: a frame selected down to no columns has no rows either."""
    if with_columns is None:
        return frame
    if not with_columns:
        return pl.DataFrame(height=frame.height)
    return frame.select(with_columns)


def limited_python_scan(
    produce: Callable[[int | None], pl.DataFrame],
    *,
    schema: pl.Schema,
) -> pl.LazyFrame:
    """Expose a Python computation that can produce just its first rows.

    ``produce(n)`` must return a frame whose first ``n`` rows equal the first
    ``n`` rows of ``produce(None)``, reading only what those rows need; it may
    return fewer. Polars passes ``n`` only where a limit above the scan leaves
    the query result unchanged. Output columns are cast to ``schema``, so a
    computation that emits different columns or dtypes fails loudly.
    """
    caller_context = contextvars.copy_context()
    declared = [pl.col(name).cast(dtype, strict=True) for name, dtype in schema.items()]

    def frames(
        with_columns: list[str] | None,
        predicate: pl.Expr | None,
        n_rows: int | None,
        batch_size: int | None,
    ) -> Iterator[pl.DataFrame]:
        frame = produce(n_rows).select(declared)
        if n_rows is not None:
            frame = frame.head(n_rows)
        if predicate is not None:
            frame = frame.filter(predicate)
        yield frame

    return _register_python_scan(frames, schema=schema, caller_context=caller_context)


def key_prefix_python_scan(
    input_lf: pl.LazyFrame,
    apply: Callable[[pl.LazyFrame], pl.DataFrame],
    *,
    schema: pl.Schema,
    key_column: str,
    execution_context: ExecutionContext | None = None,
) -> pl.LazyFrame:
    """Expose a per-key Python computation to Polars as a scan source.

    ``apply`` turns the input rows of any set of keys into exactly one output
    row per non-null key, independently of every other key, ordered by the key
    cast to ``Utf8``. A pushed row limit ``n`` therefore reads only the key
    column to find the first ``n`` keys in that order and applies to the input
    rows of those keys alone; the key predicate reaches the input's own scans
    and row-local Python scans. Without a limit ``apply`` sees every input row.
    """
    context = execution_context or current_execution_context()
    key = pl.col(key_column).cast(pl.Utf8)

    def produce(n_rows: int | None) -> pl.DataFrame:
        if n_rows is None:
            return apply(input_lf)
        keys = streaming_collect(
            input_lf.select(key.alias(key_column))
            .drop_nulls()
            .unique()
            .sort(key_column)
            .head(n_rows),
            execution_context=context,
        )
        if keys.height == 0:
            return pl.DataFrame(schema=schema)
        return apply(input_lf.filter(key.is_in(keys[key_column].to_list())))

    return limited_python_scan(produce, schema=schema)


def _checkpoint_compression(fast_checkpoint: bool) -> Literal["lz4", "zstd"]:
    return "lz4" if fast_checkpoint else "zstd"


def execution_sink(
    lf: pl.LazyFrame,
    target: Any,
    *,
    fmt: Literal["parquet", "csv"],
    execution_context: ExecutionContext | None = None,
    **options: Any,
) -> None:
    """Sink *lf* to *target* through Polars streaming: where every lazy sink is built and run.

    Polars holds a thread of its pool for a sink collected in the background, so whether a
    sink may run there is decided in one place (:func:`_cancellable_collect`), and it is
    told a plan is a sink from this function alone. ``tests/test_collect_engines.py``
    holds every lazy sink in ``src/haute`` to it. *options* are the sink's own (its
    compression, its row group size).
    """
    if fmt == "csv":
        plan = lf.sink_csv(target, lazy=True, engine="streaming", **options)
    else:
        plan = lf.sink_parquet(target, lazy=True, engine="streaming", **options)
    if plan is None:
        raise RuntimeError("Polars did not return the requested lazy sink plan")
    execution_collect(plan, engine="streaming", execution_context=execution_context, sink=True)


def _streaming_sink_to_path(
    lf: pl.LazyFrame,
    target: Path | IO[bytes],
    *,
    fmt: str,
    compression: Literal["lz4", "zstd"],
    internal: bool = False,
) -> None:
    if fmt == "csv":
        execution_sink(lf, target, fmt="csv")
        return
    # A staging copy only Polars reads back (*internal*) may hold a 128-bit integer.
    if not internal:
        refuse_wide_integers(lf.collect_schema())
    execution_sink(lf, target, fmt="parquet", compression=compression)


_T = TypeVar("_T")


def _write_atomically_if_possible(path: Path, writer: Callable[[Path], _T]) -> _T:
    if path.parent.exists():
        with atomic_write(path) as tmp:
            return writer(tmp)
    return writer(path)


# Polars reads its streaming chunk size from process-wide configuration. The
# pipeline setting is the base; an active cap (``streaming_chunk_size_cap``)
# lowers what Polars sees without changing the setting, and the smallest
# active cap wins while caps from several threads overlap.
_streaming_chunk_lock = threading.Lock()
_streaming_chunk_setting: int | None = None
_streaming_chunk_caps: dict[object, int] = {}
# The variable ``pl.Config.set_streaming_chunk_size`` writes and a spawned
# worker inherits: Polars 2 calls its streaming chunk the ideal morsel size.
STREAMING_CHUNK_SIZE_ENV = "POLARS_IDEAL_MORSEL_SIZE"
# A worker spawned while a cap is active reads its setting from here rather
# than from ``STREAMING_CHUNK_SIZE_ENV``, which holds the parent's cap.
SPAWN_STREAMING_CHUNK_SIZE_ENV = "HAUTE_SPAWN_STREAMING_CHUNK_SIZE"


def _configured_streaming_chunk_size() -> int | None:
    raw = pl.Config.state(if_set=True).get(STREAMING_CHUNK_SIZE_ENV)
    try:
        value = int(raw) if raw else 0
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else None


def _apply_streaming_chunk_size_locked(setting: int | None) -> None:
    caps = list(_streaming_chunk_caps.values())
    if not caps:
        pl.Config.set_streaming_chunk_size(setting)
        return
    base = setting if setting is not None else DEFAULT_STREAMING_CHUNK_SIZE
    pl.Config.set_streaming_chunk_size(min(base, *caps))


def set_streaming_chunk_size(chunk_size: int) -> None:
    """Set the editor's streaming chunk size for this process.

    Polars keeps the value as process-wide configuration: it writes the
    :data:`STREAMING_CHUNK_SIZE_ENV` environment variable, which a worker
    spawned afterwards inherits. The value changes memory use and speed, never
    results. An active :func:`streaming_chunk_size_cap` keeps applying below it.
    """
    global _streaming_chunk_setting
    if (
        not isinstance(chunk_size, int)
        or isinstance(chunk_size, bool)
        or not 1 <= chunk_size <= MAX_STREAMING_CHUNK_SIZE
    ):
        raise ValueError(
            f"streaming_chunk_size must be an integer from 1 to {MAX_STREAMING_CHUNK_SIZE:,}"
        )
    with _streaming_chunk_lock:
        _streaming_chunk_setting = chunk_size
        _apply_streaming_chunk_size_locked(chunk_size)


def current_streaming_chunk_size() -> int:
    """The process streaming chunk size setting, else the default; never a cap."""
    with _streaming_chunk_lock:
        if _streaming_chunk_caps:
            setting = _streaming_chunk_setting
        else:
            setting = _configured_streaming_chunk_size()
    return setting if setting is not None else DEFAULT_STREAMING_CHUNK_SIZE


@contextmanager
def streaming_chunk_size_for_spawn() -> Iterator[dict[str, str]]:
    """Hold the chunk size steady while a child spawns; yield what it must inherit.

    While a cap is active the child inherits the parent's capped
    :data:`STREAMING_CHUNK_SIZE_ENV`, which this process keeps using, so the
    setting travels under :data:`SPAWN_STREAMING_CHUNK_SIZE_ENV` instead (the
    default when none was ever configured) and the child applies it with
    :func:`apply_spawned_streaming_chunk_size`. With no cap there is nothing to
    add. No cap starts or ends until the block exits.
    """
    with _streaming_chunk_lock:
        if not _streaming_chunk_caps:
            yield {}
            return
        setting = (
            _streaming_chunk_setting
            if _streaming_chunk_setting is not None
            else DEFAULT_STREAMING_CHUNK_SIZE
        )
        yield {SPAWN_STREAMING_CHUNK_SIZE_ENV: str(setting)}


def apply_spawned_streaming_chunk_size() -> None:
    """In a spawned worker, replace an inherited cap with the setting it capped."""
    import os

    raw = os.environ.pop(SPAWN_STREAMING_CHUNK_SIZE_ENV, None)
    if raw is not None:
        set_streaming_chunk_size(int(raw))


@contextmanager
def streaming_chunk_size_cap(rows: int) -> Iterator[None]:
    """Cap the streaming chunk Polars uses at *rows* while the block runs.

    A query that multiplies rows (a scenario expansion's ``explode``) turns
    each chunk of its source into ``fanout`` times as many rows in every
    thread; reading the source in chunks of ``setting // fanout`` keeps an
    expanded chunk within the pipeline setting. Only queries started inside
    the block see the cap. The configuration is process-wide, so a concurrent
    query in another thread may run with the smaller chunk too: that changes
    its speed and memory, never its result. A worker spawned meanwhile
    applies the setting, not the cap (``streaming_chunk_size_for_spawn``).
    """
    global _streaming_chunk_setting
    token = object()
    with _streaming_chunk_lock:
        if not _streaming_chunk_caps:
            _streaming_chunk_setting = _configured_streaming_chunk_size()
        _streaming_chunk_caps[token] = max(1, int(rows))
        _apply_streaming_chunk_size_locked(_streaming_chunk_setting)
    try:
        yield
    finally:
        with _streaming_chunk_lock:
            del _streaming_chunk_caps[token]
            _apply_streaming_chunk_size_locked(_streaming_chunk_setting)


def streaming_sink(
    lf: pl.LazyFrame,
    path: str | Path,
    *,
    fmt: str = "parquet",
    fast_checkpoint: bool = False,
    atomic: bool = True,
) -> None:
    """Sink a LazyFrame with Polars streaming and no eager fallback.

    ``atomic=False`` writes straight to ``path``, for a caller already writing
    to a staging file it will rename or discard itself: a second temporary
    would leave a hidden sibling in a directory that caller governs and does
    not sweep.
    """
    path = Path(path)
    compression = _checkpoint_compression(fast_checkpoint)

    def _do_sink(target: Path) -> None:
        _streaming_sink_to_path(lf, target, fmt=fmt, compression=compression)

    if atomic:
        _write_atomically_if_possible(path, _do_sink)
    else:
        _do_sink(path)


def _bounded_sink_execute(path: Path, writer: Callable[[], _T]) -> _T:
    directory = path.parent
    while not directory.exists():
        parent = directory.parent
        if parent == directory:
            break
        directory = parent
    ensure_disk_headroom(directory)
    metrics_context = current_execution_context()
    result = writer()
    if metrics_context is not None:
        metrics_context.record_bytes_written(path.stat().st_size)
    return result


def bounded_sink(
    lf: pl.LazyFrame,
    path: str | Path,
    *,
    fmt: str = "parquet",
    fast_checkpoint: bool = False,
    atomic: bool = True,
) -> None:
    """Sink a LazyFrame through the native streaming API at the process chunk size."""
    path = Path(path)
    _bounded_sink_execute(
        path,
        lambda: streaming_sink(lf, path, fmt=fmt, fast_checkpoint=fast_checkpoint, atomic=atomic),
    )


def _sink_parquet_hashing(
    lf: pl.LazyFrame,
    target: Path,
    *,
    compression: Literal["lz4", "zstd"],
    internal: bool,
) -> str:
    with HashingWriter(open(target, "wb")) as writer:
        _streaming_sink_to_path(
            lf,
            cast("IO[bytes]", writer),
            fmt="parquet",
            compression=compression,
            internal=internal,
        )
    return writer.hexdigest()


def hashed_streaming_sink(
    lf: pl.LazyFrame,
    path: str | Path,
    *,
    fast_checkpoint: bool = False,
    internal: bool = False,
) -> str:
    """Sink a LazyFrame with write-time hashing and Polars streaming.

    A 128-bit integer is refused, unless the file is *internal*: a staging copy
    only Polars reads back.
    """
    path = Path(path)
    compression = _checkpoint_compression(fast_checkpoint)
    return _write_atomically_if_possible(
        path,
        lambda target: _sink_parquet_hashing(
            lf, target, compression=compression, internal=internal
        ),
    )


def bounded_hashed_sink(
    lf: pl.LazyFrame,
    path: str | Path,
    *,
    fast_checkpoint: bool = False,
    internal: bool = False,
) -> str:
    """Sink a LazyFrame through the native streaming API, hashing during write."""
    path = Path(path)
    return _bounded_sink_execute(
        path,
        lambda: hashed_streaming_sink(lf, path, fast_checkpoint=fast_checkpoint, internal=internal),
    )


# ---------------------------------------------------------------------------
# Atomic write helper
# ---------------------------------------------------------------------------


@contextmanager
def atomic_write(dest: Path, *, ensure_parent: bool = True) -> Generator[Path, None, None]:
    """Context manager for atomic file writes via temp-then-rename.

    Yields a unique sibling staging path (see :func:`haute._file_ops.atomic_path`),
    so concurrent writers to one destination never share a stage and the
    destination ends as one complete file. On successful exit the staging file
    is renamed onto *dest*; on exception it is removed and the error re-raised.
    Callers that create a shared parent once before a write loop may pass
    ``ensure_parent=False`` to avoid repeating the directory operation.

    Usage::

        with atomic_write(cache_path) as tmp:
            df.write_parquet(tmp, compression="zstd")
        # cache_path now exists
    """
    if ensure_parent:
        dest.parent.mkdir(parents=True, exist_ok=True)
    with atomic_path(dest) as tmp:
        yield tmp


# ---------------------------------------------------------------------------
# Parquet metadata reader
# ---------------------------------------------------------------------------


def read_parquet_metadata(path: Path) -> dict[str, Any]:
    """Read lightweight schema info from a parquet file.

    The returned mapping includes row/column counts, Arrow type strings by
    column name, file size, total and per-column compressed/uncompressed byte
    totals, and mtime.

    """
    import pyarrow.parquet as pq

    stat = path.stat()
    # pyarrow cannot read the footer of a file holding a 128-bit integer, nor name it. A
    # file Polars cannot read as Parquet is pyarrow's to report, as it always has.
    try:
        schema = pl.read_parquet_schema(path)
    except pl.exceptions.PolarsError:
        schema = None
    if schema is not None:
        refuse_wide_integers(schema, path=str(path))
    meta = pq.read_metadata(str(path))
    arrow_schema = pq.read_schema(str(path))
    columns = {name: str(arrow_schema.field(name).type) for name in arrow_schema.names}
    uncompressed_size_bytes = 0
    compressed_size_bytes = 0
    column_uncompressed_size_bytes = dict.fromkeys(columns, 0)
    column_compressed_size_bytes = dict.fromkeys(columns, 0)
    for row_group_index in range(meta.num_row_groups):
        row_group = meta.row_group(row_group_index)
        for column_index in range(row_group.num_columns):
            column = row_group.column(column_index)
            column_uncompressed_size = int(column.total_uncompressed_size)
            column_compressed_size = int(column.total_compressed_size)
            uncompressed_size_bytes += column_uncompressed_size
            compressed_size_bytes += column_compressed_size
            column_name = str(column.path_in_schema)
            column_uncompressed_size_bytes[column_name] = (
                column_uncompressed_size_bytes.get(column_name, 0) + column_uncompressed_size
            )
            column_compressed_size_bytes[column_name] = (
                column_compressed_size_bytes.get(column_name, 0) + column_compressed_size
            )
    return {
        "row_count": meta.num_rows,
        "column_count": meta.num_columns,
        "columns": columns,
        "size_bytes": stat.st_size,
        "uncompressed_size_bytes": uncompressed_size_bytes,
        "compressed_size_bytes": compressed_size_bytes,
        "column_uncompressed_size_bytes": column_uncompressed_size_bytes,
        "column_compressed_size_bytes": column_compressed_size_bytes,
        "mtime": stat.st_mtime,
    }


#: Freed data below this size is left to the interpreter: its buffers go on
#: ``del``, and a full collection in a process holding Haute, Polars and the model
#: libraries costs about 150 ms each time, more than so little garbage returns.
EXPLICIT_RELEASE_MIN_BYTES = 64 * 1024 * 1024


def release_freed_memory(freed_bytes: float) -> None:
    """Collect cyclic garbage and trim the C heap after a step freed *freed_bytes* of data.

    Training releases large data explicitly between stages, so the next stage's
    allocation does not stack on what the last one dropped; below
    ``EXPLICIT_RELEASE_MIN_BYTES`` it does nothing.
    """
    if freed_bytes < EXPLICIT_RELEASE_MIN_BYTES:
        return
    gc.collect()
    _malloc_trim()


def _malloc_trim() -> None:
    """Return the C heap's freed pages to the operating system, on Linux.

    glibc keeps pages freed beneath a later allocation that still holds its heap's
    top (NumPy buffers, a model's, Python's own large objects) until ``malloc_trim``
    releases them. It does not reach Polars, which allocates through jemalloc on
    Linux. Elsewhere it does nothing: on Windows ``HeapCompact`` returned none of a
    freed Polars frame, NumPy buffers or Python objects (PL2-17), and macOS has no
    such call.
    """
    import sys

    if sys.platform != "linux":
        return
    try:
        import ctypes

        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        logger.debug("malloc_trim_unavailable", platform=sys.platform)
    # macOS / other: no native heap compaction API available
