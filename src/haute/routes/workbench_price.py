"""Preview's pricing of the sample (specs/workbench): ``POST /api/workbench/price``.

The form the Workbench view holds, saved or not, is priced and charged on the pipeline open in
the editor as the underwriter app prices and charges a quote (``haute._workbench_change``), so
an analyst sees while building what an underwriter will be shown. Each pricing runs the pipeline
once to its Workbench Output as the app runs its release's, one quote in memory, no step of it
kept as a snapshot, and answers the document the app would, to the last digit. A canvas preview
runs otherwise, for a person looking at one step: only a pricing that fails runs that way too, to
say which step failed.

An MTA is priced on its own rates first and compared on the other rates after, in what is left
of the pipeline's one time limit, so whatever stops the comparison is said beside it and the
price stands. Nothing is saved.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from functools import partial
from typing import Any, TypeVar

import polars as pl
from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool

from haute._execute_lazy import node_failure_message
from haute._execution_admission import IsolatedExecutionBudget, create_isolated_execution_context
from haute._execution_context import (
    ExecutionCancellationToken,
    ExecutionCancelledError,
    ExecutionContext,
)
from haute._failure_answers import answer_failure
from haute._flatten import flatten_executable_graph
from haute._json_safe import to_json_safe
from haute._memory_errors import memory_error_in
from haute._node_addresses import node_display_name
from haute._node_specs import REQUEST_INPUT_NODE_TYPES, node_spec
from haute._polars_utils import streaming_collect
from haute._project_context import graph_pipeline_dir
from haute._types import NodeType, PipelineGraph
from haute._workbench_change import (
    TOO_LONG,
    Entry,
    OtherRates,
    Price,
    Priced,
    Pricer,
    compare_rates,
    entry_of,
    failure_text,
    on_rates,
    price_entry,
    work_out,
)
from haute._workbench_form import FormSpec, with_own_tables
from haute._workbench_input import read_quote, with_stand_in
from haute._workbench_nodes import with_tables
from haute._workbench_output import (
    WorkbenchOutputError,
    WorkbenchOutputTables,
    as_response,
    priced_document,
)
from haute._workbench_tables import (
    RowGapsError,
    WorkbenchTables,
    input_tables,
    priced_tables,
    row_numbers,
    sample_quote,
    workbench_tables,
)
from haute._workbench_transaction import RatesBasis
from haute._workbench_versions import opening_cells, sample_request
from haute.errors import (
    ConfigError,
    ContractMismatchError,
    HauteError,
    ParseError,
    SchemaMismatchError,
    UnprocessableError,
)
from haute.execution import execute_lazy_graph
from haute.executor import _build_node_fn, _compile_preamble, execute_graph
from haute.routes._contract_errors import PUBLIC_CONTRACT_ERROR_TYPES
from haute.routes._synchronous_analysis import await_until_disconnected
from haute.routes._timeouts import BlockingWorkTimeoutError
from haute.routes.pipeline import (
    _ensure_source_file,
    _interactive_affinity_key,
    _interactive_failures,
    _InteractiveRun,
    _pipeline_time_limit,
    _preview_supersession,
    _preview_work_slots,
    _run_interactive,
    _supersession_key,
    _validate_runtime_input_paths,
)
from haute.schemas import WorkbenchPriceRequest, WorkbenchPriceResponse

router = APIRouter(prefix="/api/workbench", tags=["workbench"])

_OPERATION = "workbench_price"
#: The most rows a table of the Workbench Output answers: a quote's many-row tables fit.
_ROW_LIMIT = 10_000


class SamplePricingError(HauteError):
    """A pricing of the sample that failed, saying which step of the pipeline did."""


#: What a pricing raises that says itself what is wrong, or that is no step's fault.
_SAID: tuple[type[Exception], ...] = (
    SamplePricingError,
    WorkbenchOutputError,
    ExecutionCancelledError,
    MemoryError,
    *PUBLIC_CONTRACT_ERROR_TYPES,
)


@dataclass(frozen=True, slots=True)
class _Pipeline:
    """The pipeline open in the editor, flattened, its workbench nodes given the form's tables,
    as each pricing of one sample runs it."""

    graph: PipelineGraph
    tables: WorkbenchTables
    output: str
    source: str

    def pricing(self, context: ExecutionContext) -> Price:
        """Prices one request as the Workbench Input's sample."""

        def price(request: Mapping[str, Any]) -> dict[str, Any]:
            given = with_tables(self.graph, replace(self.tables, sample=dict(request)))
            try:
                document = self._answer(given, request, context)
            except _SAID:
                raise
            except Exception as exc:
                # Memory refused the run is no step's fault, however it is said, and nothing to run
                # again for.
                if memory_error_in(exc) is not None:
                    raise
                raise SamplePricingError(self._why(given, context, exc)) from exc
            context.metrics_payload(status="completed")
            return document

        return price

    def _answer(
        self, given: PipelineGraph, request: Mapping[str, Any], context: ExecutionContext
    ) -> dict[str, Any]:
        """What *given*, the pipeline with *request* as its sample, answers: one run to the
        Workbench Output, as the underwriter app's scorer makes of its release."""
        quote = read_quote(self.tables.tables, with_stand_in(self.tables.tables, request))
        names = _compile_preamble(given.preamble or "", pipeline_dir=graph_pipeline_dir(given))
        frames, *_ = execute_lazy_graph(
            given,
            _build_node_fn,
            target_node_id=self.output,
            preamble_ns=names or None,
            source=self.source,
            # One quote is scored in memory, as the app scores it, whichever source is chosen.
            source_by_node={
                node.id: "live"
                for node in given.nodes
                if node_spec(node.data.nodeType).batch_scored
            },
            execution_context=context,
        )
        filled = frames[self.output]
        # The node priced to is a Workbench Output, whose result is its tables.
        assert isinstance(filled, WorkbenchOutputTables)
        with context.stage("workbench_price_collect", node_id=self.output):
            answered = _read_whole(filled, context)
            response = streaming_collect(as_response(answered, quote), execution_context=context)
            return priced_document(response)

    def _why(self, given: PipelineGraph, context: ExecutionContext, exc: Exception) -> str:
        """Why *given* has no price: what *exc* says, with the step it came from. A plan that fails
        only when it is read, as on a value that will not convert, says nothing of that, so the
        pipeline is run again a step at a time, as its preview runs it, and the first step to fail
        of the same is named. One that fails of something else there is not: a preview works out
        every column of each step, and a price only those it needs."""
        said = node_failure_message(exc)
        try:
            results = execute_graph(
                given,
                target_node_id=self.output,
                row_limit=_ROW_LIMIT,
                source=self.source,
                execution_context=context,
            )
        except ExecutionCancelledError:
            raise
        except Exception as again:
            if memory_error_in(again) is not None:
                raise
            # Nothing ran, so there is no step to name, as when a model is not where it was.
            return said
        for node_id, result in results.items():
            if result.error is not None and said in result.error:
                return f"{node_display_name(given, node_id)}: {result.error}"
        return said


def _read_whole(filled: WorkbenchOutputTables, context: ExecutionContext) -> WorkbenchOutputTables:
    """*filled* read, one table longer than a quote's could be refused, and read no further than it
    takes to tell: a join gone wrong while the pipeline is being built can answer millions of rows,
    which no page would show."""
    read: dict[str, pl.LazyFrame] = {}
    for table in filled.tables:
        plan = filled[table.port].head(_ROW_LIMIT + 1)
        rows = streaming_collect(plan, execution_context=context)
        if rows.height > _ROW_LIMIT:
            raise SamplePricingError(
                f"{table.port} answers more than the {_ROW_LIMIT:,} rows Preview shows: a quote's "
                "answer must fit."
            )
        read[table.port] = rows.lazy()
    return WorkbenchOutputTables(read, filled.tables)


# ── In the worker ─────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class _Answer:
    """The sample priced, or why it could not be, as its node says it."""

    priced: Priced | None = None
    failed: str | None = None


def _price(pipeline: _Pipeline, entry: Entry, context: ExecutionContext) -> _Answer:
    try:
        return _Answer(price_entry(entry, Pricer(pipeline.pricing(context), failure_text)))
    except PUBLIC_CONTRACT_ERROR_TYPES:
        raise
    except (
        SamplePricingError,
        WorkbenchOutputError,
        ContractMismatchError,
        SchemaMismatchError,
        ParseError,
        ConfigError,
    ) as exc:
        if memory_error_in(exc) is not None:
            raise
        return _Answer(failed=failure_text(exc))


def _compare(pipeline: _Pipeline, other: Entry, context: ExecutionContext) -> OtherRates:
    # A sample is a change of the one version it holds, so no MTA is dated after it.
    return compare_rates(other, Pricer(pipeline.pricing(context), failure_text), later=())


_T = TypeVar("_T")
_Work = Callable[[_Pipeline, Entry, ExecutionContext], _T]


def _in_worker(
    work: _Work[_T], pipeline: _Pipeline, entry: Entry, budget: IsolatedExecutionBudget
) -> _T:
    context = create_isolated_execution_context(budget)
    try:
        return work(pipeline, entry, context)
    finally:
        context.release_admission(preserve_primary_error=True)


# ── The route ─────────────────────────────────────────────────────────────


def _request(form: FormSpec) -> dict[str, Any]:
    """What prices *form*'s sample, refused while nothing is typed in it."""
    request = sample_request(form)
    if not request:
        raise UnprocessableError("Type the quote first")
    return request


def _opening(form: FormSpec, request: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """What a change of *form*'s sample, priced as *request*, opens with, refused where its rows are
    further apart than a sheet takes, as the app neither opens nor saves one."""
    try:
        return opening_cells(form, request)
    except RowGapsError as exc:
        raise UnprocessableError(f"{exc} Remove empty rows or use a Typed index.") from None


def _entry(form: FormSpec, request: Mapping[str, Any]) -> Entry:
    """*form*'s sample, priced as *request*, as the entry it is."""
    return entry_of(form, with_stand_in(input_tables(form), request))


def _entry_on(form: FormSpec, rates: RatesBasis) -> Entry:
    """*form*'s sample, an MTA, as the entry it is with *rates* chosen on its sheets."""
    chosen = form.model_copy(update={"sample": on_rates(form.sample, rates)})
    return _entry(chosen, _request(chosen))


def _output_id(graph: PipelineGraph) -> str | None:
    """The node the answer is read from: *graph*'s Workbench Output, None for one without."""
    return next(
        (node.id for node in graph.nodes if node.data.nodeType == NodeType.WORKBENCH_OUTPUT), None
    )


def _reads_the_sheets(graph: PipelineGraph) -> bool:
    """Whether *graph* holds a Workbench Input, which alone is given the sheets' values."""
    return any(node.data.nodeType == NodeType.WORKBENCH_INPUT for node in graph.nodes)


def _pipeline(body: WorkbenchPriceRequest, form: FormSpec) -> _Pipeline:
    """The pipeline *body* holds, refused, saying what to do, where it gives the sheets nothing
    to price on."""
    graph = flatten_executable_graph(body.graph, form=form)
    output = _output_id(graph)
    if output is None:
        raise UnprocessableError(
            "The pipeline has no Workbench Output: add one from the palette and connect a frame "
            "to each of its tables."
        )
    # Without one every value typed would price alike, so nothing is priced.
    if not _reads_the_sheets(graph):
        raise UnprocessableError(
            "The pipeline reads its quotes from a Quote Input, which the sheets never fill: "
            "replace it with a Workbench Input."
            if any(node.data.nodeType in REQUEST_INPUT_NODE_TYPES for node in graph.nodes)
            else "The pipeline has no Workbench Input, so the sheets reach nothing: add one."
        )
    _ensure_source_file(graph)
    _validate_runtime_input_paths(graph)
    return _Pipeline(graph, workbench_tables(form), output, body.source)


async def _run(
    run: _InteractiveRun,
    work: _Work[_T],
    pipeline: _Pipeline,
    entry: Entry,
    affinity_key: tuple[str, ...],
    timeout: float,
) -> _T:
    return await _run_interactive(
        run,
        worker=_in_worker,
        worker_args=lambda budget: (work, pipeline, entry, budget),
        in_thread=partial(work, pipeline, entry),
        affinity_key=affinity_key,
        timeout=timeout,
    )


async def _compared(
    token: ExecutionCancellationToken,
    pipeline: _Pipeline,
    form: FormSpec,
    entry: Entry,
    affinity_key: tuple[str, ...],
    until: float,
) -> OtherRates | None:
    """What *entry*, *form*'s sample, would charge on the rates it is not at, priced by *until*, a
    time of the event loop's clock, or why that is not known, memory refused it among other
    reasons: its own price stands whatever stops this. None where there are no others."""
    rates = entry.compared
    if rates is None:
        return None
    run = _InteractiveRun(_OPERATION, token, one_quote=True)
    try:
        with _interactive_failures(run, timed_out=TOO_LONG):
            other = await run_in_threadpool(_entry_on, form, rates)
            left = until - asyncio.get_running_loop().time()
            if left <= 0:
                raise TimeoutError
            return await _run(run, _compare, pipeline, other, affinity_key, left)
    except Exception as exc:
        stopped = answer_failure(exc, operation=_OPERATION)
        return OtherRates(rates_basis=rates, total=None, why=stopped.message)


@router.post("/price", response_model=WorkbenchPriceResponse)
async def price_sample(
    body: WorkbenchPriceRequest, http_request: Request
) -> WorkbenchPriceResponse:
    """The form's sample priced and charged on the pipeline open in the editor: a cancellation
    charged with no pipeline run, whatever state the one open is in."""
    form = with_own_tables(body.form)
    request = await run_in_threadpool(_request, form)
    cells = await run_in_threadpool(_opening, form, request)
    entry = await run_in_threadpool(_entry, form, request)

    async def answered(priced: Priced, other: OtherRates | None) -> WorkbenchPriceResponse:
        worked = await run_in_threadpool(work_out, entry, priced, other)
        return WorkbenchPriceResponse(
            sample=to_json_safe(await run_in_threadpool(sample_quote, form)),
            priced=to_json_safe(request),
            cells=cells,
            tables=priced_tables(priced.document),
            row_numbers=row_numbers(form, request),
            charge=worked.answer,
        )

    if entry.kind == "cancellation":
        return await answered(Priced({}), None)
    limit = _pipeline_time_limit()
    until = asyncio.get_running_loop().time() + limit
    run = _InteractiveRun(_OPERATION, one_quote=True)
    with _interactive_failures(run, timed_out=f"Pricing the sample timed out ({limit:.0f}s limit)"):
        try:
            pipeline = await run_in_threadpool(_pipeline, body, form)
        except PUBLIC_CONTRACT_ERROR_TYPES:
            raise
        except (ContractMismatchError, SchemaMismatchError, ParseError, ConfigError) as exc:
            # A pipeline that cannot run yet, as while it is being built.
            return WorkbenchPriceResponse(error=failure_text(exc))
        key = await run_in_threadpool(
            _supersession_key, _OPERATION, pipeline.graph, pipeline.source
        )
        affinity_key = await run_in_threadpool(
            _interactive_affinity_key, pipeline.graph, pipeline.source
        )

        async def priced() -> tuple[_Answer, OtherRates | None]:
            answer = await _run(run, _price, pipeline, entry, affinity_key, limit)
            # Given back before the comparison asks for its own.
            run.release()
            if answer.priced is None:
                return answer, None
            compared = await _compared(run.token, pipeline, form, entry, affinity_key, until)
            return answer, compared

        answer, other = await await_until_disconnected(
            http_request,
            _preview_supersession.run_latest(
                key,
                priced,
                limiter=_preview_work_slots,
                cancel_active=run.token.cancel,
                superseded_message="Pricing superseded by a newer request",
            ),
            cancel=run.token.cancel,
            started=lambda: run.started,
            propagate=(BlockingWorkTimeoutError,),
            detail="The client closed the pricing before it finished.",
        )
        if answer.priced is None:
            return WorkbenchPriceResponse(error=answer.failed)
        return await answered(answer.priced, other)
