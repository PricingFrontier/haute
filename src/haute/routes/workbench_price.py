"""Preview's pricing of the sample (specs/workbench): ``POST /api/workbench/price``.

The form the Workbench view holds, saved or not, is priced and charged on the pipeline open in
the editor as the underwriter app prices and charges a quote (``haute._workbench_change``), so
an analyst sees while building what an underwriter will be shown. Each pricing previews the
Workbench Output as the canvas does, on the shared snapshots, and its tables are answered as a
deployed pipeline answers them: whole, their rows held to the rows priced.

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

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool

from haute._execution_admission import IsolatedExecutionBudget, create_isolated_execution_context
from haute._execution_context import ExecutionCancellationToken, ExecutionContext
from haute._flatten import flatten_executable_graph
from haute._json_safe import to_json_safe
from haute._node_specs import REQUEST_INPUT_NODE_TYPES
from haute._source_cache import new_staging_token
from haute._types import NodeType, PipelineGraph
from haute._workbench_change import (
    EarlierVersionError,
    Entry,
    OtherRates,
    Price,
    Priced,
    compare_rates,
    entry_of,
    failure_text,
    price_entry,
    work_out,
)
from haute._workbench_form import FormSpec, with_own_tables
from haute._workbench_input import read_quote, with_stand_in
from haute._workbench_nodes import with_tables
from haute._workbench_output import WorkbenchOutputError, fitted_rows
from haute._workbench_tables import (
    WorkbenchTables,
    input_tables,
    port_tables,
    previewed_quote,
    priced_tables,
    workbench_tables,
)
from haute.errors import (
    ConfigError,
    ContractMismatchError,
    HauteError,
    ParseError,
    SchemaMismatchError,
    UnprocessableError,
)
from haute.executor import execute_graph
from haute.routes._contract_errors import PUBLIC_CONTRACT_ERROR_TYPES
from haute.routes._synchronous_analysis import await_until_disconnected
from haute.routes._timeouts import BlockingWorkTimeoutError
from haute.routes.pipeline import (
    _discard_preview_staging,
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

#: How a sample that changes a version an earlier Haute kept is made again, by what it is: the
#: buttons to press, closing it and then making it.
_MADE_AGAIN = {
    "mta": (
        "The sample is an MTA of a quote an earlier Haute kept: press Close MTA, then MTA again."
    ),
    "cancellation": (
        "The sample is a cancellation of a quote an earlier Haute kept: press Close cancellation, "
        "then Cancel policy again."
    ),
}


class SamplePricingError(HauteError):
    """A pricing of the sample that failed: what the Workbench Output's preview says."""


@dataclass(frozen=True, slots=True)
class _Pipeline:
    """The pipeline open in the editor, flattened, its workbench nodes given the form's tables,
    as each pricing of one sample runs it."""

    graph: PipelineGraph
    tables: WorkbenchTables
    output: str
    source: str

    def pricing(self, context: ExecutionContext, staging_token: str | None) -> Price:
        """Prices one request as the Workbench Input's sample."""

        def price(request: Mapping[str, Any]) -> dict[str, Any]:
            given = with_tables(self.graph, replace(self.tables, sample=dict(request)))
            ports = port_tables(self.tables.response_tables)
            results = execute_graph(
                given,
                target_node_id=self.output,
                # One more than is answered, so a longer table is refused and never cut short.
                row_limit=_ROW_LIMIT + 1,
                max_preview_rows=_ROW_LIMIT,
                source=self.source,
                target_preview_only=True,
                port_labels=[table.port for table in ports],
                execution_context=context,
                shared_snapshots=True,
                staging_token=staging_token,
                diagnose=False,
            )
            context.metrics_payload(status="completed")
            answered = results[self.output]
            if answered.status != "ok":
                raise SamplePricingError(
                    answered.error or "The Workbench Output's tables could not be previewed."
                )
            quote = read_quote(self.tables.tables, with_stand_in(self.tables.tables, request))
            document: dict[str, Any] = {}
            for table in ports:
                answer = answered.port_previews[table.port]
                if answer.preview_truncated:
                    raise SamplePricingError(
                        f"{table.port} answers more rows than Preview prices whole "
                        f"({len(answer.preview)} shown): a quote's answer must fit."
                    )
                rows = answer.preview
                if table.key is not None:
                    rows = fitted_rows(table, rows, quote)
                document[table.name] = rows[0] if table.one_row else rows
            return document

        return price


# ── In the worker ─────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class _Answer:
    """The sample priced, or why it could not be, as its node says it."""

    priced: Priced | None = None
    failed: str | None = None


def _price(
    pipeline: _Pipeline, entry: Entry, context: ExecutionContext, staging_token: str | None
) -> _Answer:
    try:
        return _Answer(price_entry(entry, pipeline.pricing(context, staging_token), failure_text))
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
        return _Answer(failed=failure_text(exc))


def _compare(
    pipeline: _Pipeline, entry: Entry, context: ExecutionContext, staging_token: str | None
) -> OtherRates | None:
    return compare_rates(entry, pipeline.pricing(context, staging_token), failure_text)


_T = TypeVar("_T")
_Work = Callable[[_Pipeline, Entry, ExecutionContext, str | None], _T]


def _in_worker(
    work: _Work[_T],
    pipeline: _Pipeline,
    entry: Entry,
    budget: IsolatedExecutionBudget,
    staging_token: str,
) -> _T:
    context = create_isolated_execution_context(budget)
    try:
        return work(pipeline, entry, context, staging_token)
    finally:
        context.release_admission(preserve_primary_error=True)


# ── The route ─────────────────────────────────────────────────────────────


def _entry(form: FormSpec, sample: Mapping[str, Any]) -> Entry:
    """*sample*, the request *form*'s sample makes, as the entry it is."""
    if not sample:
        raise UnprocessableError("Type the quote first")
    try:
        return entry_of(form, with_stand_in(input_tables(form), sample))
    except EarlierVersionError as exc:
        raise UnprocessableError(_MADE_AGAIN[exc.kind]) from None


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
    # What a killed or superseded worker staged is removed once it settles.
    staging_token = new_staging_token()
    return await _run_interactive(
        run,
        worker=_in_worker,
        worker_args=lambda budget: (work, pipeline, entry, budget, staging_token),
        in_thread=lambda context: work(pipeline, entry, context, None),
        affinity_key=affinity_key,
        timeout=timeout,
        after_worker=partial(_discard_preview_staging, staging_token),
    )


async def _compared(
    token: ExecutionCancellationToken,
    pipeline: _Pipeline,
    entry: Entry,
    affinity_key: tuple[str, ...],
    until: float,
) -> OtherRates | None:
    """What *entry* would charge on the rates it is not at, priced by *until*, a time of the
    event loop's clock, or why that is not known; None where there are no others."""
    rates = entry.compared
    if rates is None:
        return None
    run = _InteractiveRun(_OPERATION, token)
    try:
        with _interactive_failures(run, timed_out="it took too long"):
            left = until - asyncio.get_running_loop().time()
            if left <= 0:
                raise TimeoutError
            return await _run(run, _compare, pipeline, entry, affinity_key, left)
    except Exception as exc:
        return OtherRates(rates_basis=rates, total=None, why=failure_text(exc))


@router.post("/price", response_model=WorkbenchPriceResponse)
async def price_sample(
    body: WorkbenchPriceRequest, http_request: Request
) -> WorkbenchPriceResponse:
    """The form's sample priced and charged on the pipeline open in the editor: a cancellation
    charged with no pipeline run, whatever state the one open is in."""
    form = with_own_tables(body.form)
    sample = await run_in_threadpool(previewed_quote, form)
    entry = await run_in_threadpool(_entry, form, sample)

    async def answered(priced: Priced, other: OtherRates | None) -> WorkbenchPriceResponse:
        worked = await run_in_threadpool(work_out, entry, priced, other)
        return WorkbenchPriceResponse(
            sample=to_json_safe(sample),
            tables=priced_tables(priced.document),
            charge=worked.answer,
        )

    if entry.kind == "cancellation":
        return await answered(Priced({}), None)
    limit = _pipeline_time_limit()
    until = asyncio.get_running_loop().time() + limit
    run = _InteractiveRun(_OPERATION)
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
            return answer, await _compared(run.token, pipeline, entry, affinity_key, until)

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
