"""The underwriter app's quotes (specs/workbench): its routes to list, open, save and change
the quotes it keeps in its quote store, mounted by ``haute._workbench_app.create_app``, each
taking the open book from the store's gate (``haute._workbench_app_store``) as it starts and
answering 503 with the refusal while the quotes are closed.

A quote is named by its reference and option, ``/api/app/quotes/{reference}/{option}``, the
reference URL-encoded. Its details are the row of the sheets' ``quote_details`` table: the
app sets the reference, the stage, who the quote is with and the rest of
``managed_details`` over whatever a page sends, before the quote is priced. A creation
and a save are first looked up by their operation key, so one repeated after its answer was
lost is answered with what it wrote; then they name the sheets' revision and the release the
page was drawn for. A creation makes the quote unpriced; a save either saves it unpriced or
prices it again here, keeping this pricing and saying whether it moved from what the page
showed. Every other change names the version of the quote it was made on. The store's
refusals answer as the app's: a quote it does not keep 404; a quote moved on 409 with the
quote as it is now; a quote that does not take the change, one not ready to be marked final,
a repeated save superseded and a reference held 409; values not of their columns' types, and
anything else it refuses, 422. What the database itself does is said by
``haute._failure_answers``: a store the app cannot reach, or that refuses its sign-in, 503,
without what the driver said of where it is, closing the quotes; a connection lost part-way
through a write 503, to be sent again; a SQLite file another program holds or that is
read-only 409, the quotes left open; and a statement the database refuses for its own
reason 422 with an incident under which its message is logged, after the gate checks the
tables again at once, 503 when they no longer fit.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any, TypeVar

from fastapi import APIRouter, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from starlette.concurrency import run_in_threadpool

from haute._failure_answers import answer_failure
from haute._json_safe import to_json_safe
from haute._logging import get_logger
from haute._quote_store import (
    AmendmentAnswer,
    AppQuote,
    EntryStep,
    OpenQuote,
    PolicyFilter,
    PolicyRow,
    PolicySort,
    PricedOutputs,
    QuoteBook,
    QuoteLockedError,
    QuoteNotFoundError,
    QuoteNotReadyError,
    QuoteStoreChangedError,
    QuoteStoreError,
    QuoteValuesError,
    ReferenceTakenError,
    RelatedQuote,
    Source,
    StaleQuoteError,
    StoreUse,
    WriteSupersededError,
    identity_label,
    input_rows,
    stored_inputs,
)
from haute._quote_store._book import MAX_PAGE_SIZE, PAGE_SIZE, Action
from haute._quote_store._held import HeldQuote, HeldTables
from haute._quote_store._store import run_again
from haute._workbench_app import Pricing
from haute._workbench_app_editing import EDIT_LEASE_SECONDS, EditHeldError, EditLeases
from haute._workbench_app_store import QuoteStoreClosedError, StoreGate
from haute._workbench_catalogue import api_tables, catalogue_of
from haute._workbench_change import ChargedAmounts, EntryCharge, charged_amounts
from haute._workbench_export import (
    XLSX_MEDIA_TYPE,
    ExportRefusedError,
    attachment,
    quote_export,
)
from haute._workbench_form import (
    FormSpec,
    details_home,
    identity_names,
    locked_inputs,
    managed_details,
)
from haute._workbench_tables import (
    carries_identity,
    output_tables,
    quote_request,
    rows_held,
    sheet_cell,
)
from haute.deploy._request_limits import (
    RequestBodyHeaderError,
    RequestBodyLimitError,
    RequestBodyParseError,
    deploy_quote_request_body_limit_bytes,
    read_limited_json_body,
)
from haute.deploy._validators import response_changes
from haute.errors import (
    ConflictError,
    ForbiddenError,
    InvalidRequestError,
    RequestRefusedError,
    UnprocessableError,
)
from haute.schemas import (
    MAX_REQUEST_ITEMS,
    BoundedName,
    WorkbenchAppAmendmentCheck,
    WorkbenchAppEditing,
    WorkbenchAppEditingResponse,
    WorkbenchAppEntryVersion,
    WorkbenchAppHeldPriceRequest,
    WorkbenchAppHeldQuote,
    WorkbenchAppPeopleResponse,
    WorkbenchAppPoliciesResponse,
    WorkbenchAppPolicyArchive,
    WorkbenchAppPolicyEntries,
    WorkbenchAppPolicyEntry,
    WorkbenchAppPolicyQuote,
    WorkbenchAppPolicyRenewal,
    WorkbenchAppPolicyResponse,
    WorkbenchAppPolicyRow,
    WorkbenchAppPolicyStep,
    WorkbenchAppPriceResponse,
    WorkbenchAppQuote,
    WorkbenchAppQuoteActivityEntry,
    WorkbenchAppQuoteActivityResponse,
    WorkbenchAppQuoteAmending,
    WorkbenchAppQuoteAmendRequest,
    WorkbenchAppQuoteAmendResponse,
    WorkbenchAppQuoteAssign,
    WorkbenchAppQuoteBind,
    WorkbenchAppQuoteChange,
    WorkbenchAppQuoteChanged,
    WorkbenchAppQuoteChangeResponse,
    WorkbenchAppQuoteCreateRequest,
    WorkbenchAppQuoteExport,
    WorkbenchAppQuoteNote,
    WorkbenchAppQuoteOutcome,
    WorkbenchAppQuoteReopen,
    WorkbenchAppQuoteResponse,
    WorkbenchAppQuoteSaveRequest,
    WorkbenchAppQuotesResponse,
    WorkbenchAppQuoteStage,
    WorkbenchAppQuoteUndo,
    WorkbenchAppRelatedQuote,
    WorkbenchAppSavedCharge,
    WorkbenchPricedTables,
    WorkbenchValues,
)

T = TypeVar("T")
M = TypeVar("M", bound=BaseModel)

#: A kept price and the one the page showed are matched within one part in a billion, so
#: a pricing that differs only in a float's last bits has not moved.
PRICE_TOLERANCE = 1e-9

#: Prices a quote's values through the release's pipeline, with the version of the policy it
#: changes as a request holds it (None for a new quote), or raises an HTTP error saying why not.
Pricer = Callable[[WorkbenchValues, Mapping[str, Any] | None], Awaitable[Pricing]]


def price_answer(pricing: Pricing) -> WorkbenchAppPriceResponse:
    """A pricing as the app's price routes answer it."""
    return WorkbenchAppPriceResponse(
        tables=pricing.tables,
        request=pricing.request,
        rows_held=pricing.rows_held,
        charge=pricing.charge,
    )


def _app_set_cells(form: FormSpec) -> frozenset[tuple[str, str]]:
    """The cells of a new quote no underwriter types in *form*, by table and column name: the
    details the app sets, the quote's name, which a save keeps as the quote was made
    (:meth:`QuoteBook.managed`), and those saying what a change is or what one charges, empty on
    a new quote (:func:`haute._workbench_form.locked_inputs`)."""
    managed = (*managed_details(form.reference), "quote_name")
    return locked_inputs(form.data_schema, "quote") | {
        (details_home(column_name), column_name) for column_name in managed
    }


@dataclass(frozen=True)
class QuoteApp:
    """What the quote routes work with: the release running, its sheets, the gate of its
    quote store, the release's pricing and who is editing which quote."""

    release_id: str
    form_revision: str
    form: FormSpec
    gate: StoreGate
    price: Pricer
    editing: EditLeases = field(default_factory=EditLeases)


def _iso(moment: Any) -> str | None:
    return None if moment is None else moment.isoformat()


def held_model(held: HeldQuote) -> WorkbenchAppHeldQuote:
    """A quote as a store's database holds it, as the route gives it to another app."""
    return WorkbenchAppHeldQuote.model_validate(
        {
            "provider": held.provider,
            "tables": api_tables(held.tables.catalogue),
            "unread": held.tables.unread,
            "rows": held.rows,
            "previous": held.previous,
        }
    )


def held_quote(given: WorkbenchAppHeldQuote) -> HeldQuote:
    """The quote :func:`held_model` *given* to this app was made from."""
    previous = given.previous
    return HeldQuote(
        given.provider,
        HeldTables(catalogue_of(given.tables), given.unread),
        given.rows,
        None if previous is None else previous.model_dump(mode="json"),
    )


def quote_model(quote: AppQuote) -> WorkbenchAppQuote:
    """An app quote as the routes answer it."""
    source = quote.source
    renewed_from, renewed_option = quote.renewed_from or (None, None)
    return WorkbenchAppQuote(
        reference=quote.reference,
        option=quote.option,
        label=quote.label,
        details=quote.details,
        stage=quote.stage,
        assignee=quote.assignee,
        archived=quote.archived,
        version=quote.version,
        content_version=quote.content_version,
        saved_at=quote.saved_at.isoformat(),
        saved_by=quote.saved_by,
        priced=quote.priced,
        priced_release=quote.priced_release,
        term=quote.term,
        bound_option=quote.bound_option,
        current_option=quote.current_option,
        taken_by=quote.taken_by,
        renewed_from_reference=renewed_from,
        renewed_from_option=renewed_option,
        earliest_inception=quote.earliest_inception,
        next_bound=quote.next_bound,
        out_of_date=quote.out_of_date,
        final_by=quote.final_by,
        final_at=_iso(quote.final_at),
        locked_by=quote.locked_by,
        locked_at=_iso(quote.locked_at),
        closed_by=quote.closed_by,
        closed_at=_iso(quote.closed_at),
        closed_reason=quote.closed_reason,
        archived_by=quote.archived_by,
        archived_at=_iso(quote.archived_at),
        note=quote.note,
        note_by=quote.note_by,
        note_at=_iso(quote.note_at),
        source_reference=None if source is None else source.reference,
        source_option=None if source is None else source.option,
        source_label=None if source is None else identity_label(source.reference, source.option),
        relation=None if source is None else source.relation,
    )


def _step_model(step: EntryStep) -> WorkbenchAppPolicyStep:
    """A step of an entry as its policy's page's route answers it."""
    return WorkbenchAppPolicyStep(
        stage=step.stage,
        action=step.action,
        at=step.at.isoformat(),
        by=step.by,
        reason=step.reason,
        full_term_premium=step.premium.full_term,
        premium_charged=step.premium.charged,
        charged_difference=step.differs,
    )


def policy_model(row: PolicyRow) -> WorkbenchAppPolicyRow:
    """A reference as the Quotes page's route answers it."""
    return WorkbenchAppPolicyRow(
        reference=row.reference,
        title=row.title,
        insured=row.insured,
        broker=row.broker,
        inception_date=_iso(row.inception_date),
        term=row.term,
        status=row.status,
        cancelled_from_inception=row.cancelled_from_inception,
        renews_on=_iso(row.renews_on),
        archived=row.archived,
        in_progress=[
            WorkbenchAppPolicyEntry(
                option=entry.option,
                term=entry.term,
                kind=entry.kind,
                stage=entry.stage,
                assignee=entry.assignee,
            )
            for entry in row.in_progress
        ],
        saved_at=row.saved_at.isoformat(),
        saved_by=row.saved_by,
        version=row.version,
    )


logger = get_logger(component="workbench.app.quotes")


def _refusal(status: int, exc: QuoteStoreError, **extra: Any) -> RequestRefusedError:
    return RequestRefusedError(
        {"message": exc.message or str(exc), "error_code": exc.error_code, **extra},
        status_code=status,
    )


async def _book(app: QuoteApp, use: StoreUse = "quote") -> QuoteBook:
    """The open book for *use*, from the gate on a worker thread, as it may check the store;
    a store that cannot be used for it answered 503 with the gate's refusal."""
    try:
        return await run_in_threadpool(app.gate.book, use)
    except QuoteStoreClosedError as refusal:
        raise RequestRefusedError(refusal.detail, status_code=503) from None


async def _call(
    app: QuoteApp,
    work: Callable[[QuoteBook], T],
    identity: tuple[str, int] | None = None,
    use: StoreUse = "quote",
) -> T:
    """*work* on the book open for *use* (:func:`_answered`): the Quotes page's list, or one
    quote. A store whose tables changed under the running app is checked again at once and,
    while the tables *use* needs fit, *work* done once more on the store as it opens now, as
    nothing was written; answered 503 when they no longer fit, or changed again meanwhile."""
    book = await _book(app, use)
    try:
        return await _answered(app, work, book, identity, use)
    except QuoteStoreChangedError:
        refusal = await run_in_threadpool(app.gate.recheck, book, use)
        if refusal is not None:
            raise RequestRefusedError(refusal.detail, status_code=503) from None
    try:
        return await _answered(app, work, await _book(app, use), identity, use)
    except QuoteStoreChangedError as exc:
        raise _refusal(503, exc) from None


async def _answered(
    app: QuoteApp,
    work: Callable[[QuoteBook], T],
    book: QuoteBook,
    identity: tuple[str, int] | None,
    use: StoreUse,
) -> T:
    """*work* on *book*, on a worker thread, the store's refusals answered as the app's; a
    quote moved on with the quote *identity* names as it is now; a
    :class:`QuoteStoreChangedError` raised on, for :func:`_call` to check the store again. Two
    writes at once can each wait for what the other holds, and the database ends one: *work* is
    a write that is one transaction, or reads, so it is run again (:func:`run_again`)."""
    try:
        return await run_in_threadpool(run_again, lambda: work(book))
    except QuoteStoreChangedError:
        raise
    except QuoteNotFoundError as exc:
        raise _refusal(404, exc) from None
    except StaleQuoteError as exc:
        current = None
        if identity is not None:
            now = await _book(app)
            current = quote_model(await run_in_threadpool(now.get, *identity)).model_dump()
        raise _refusal(409, exc, quote=current) from None
    except QuoteNotReadyError as exc:
        raise _refusal(409, exc, failing=exc.failing) from None
    except WriteSupersededError as exc:
        raise _refusal(
            409,
            exc,
            landed_at=exc.landed_at.isoformat(),
            changed_by=exc.changed_by,
            changed_at=exc.changed_at.isoformat(),
        ) from None
    except QuoteLockedError as exc:
        raise _refusal(409, exc) from None
    except ReferenceTakenError as exc:
        raise _refusal(
            409, exc, reference=exc.reference, option=exc.option, label=exc.label
        ) from None
    except QuoteValuesError as exc:
        cells = [{"table": c.table, "row": c.row, "column": c.column} for c in exc.cells]
        raise _refusal(422, exc, cells=cells) from None
    except QuoteStoreError as exc:
        raise _refusal(422, exc) from None
    except Exception as exc:
        # The store's database said in words (haute._failure_answers): a store it cannot
        # reach, a connection lost part-way, a file another program holds or that is
        # read-only, a statement it refused for its own reason; anything else an incident.
        answer = answer_failure(exc, operation="workbench_app_quote")
        if answer.code == "quote_store_unreachable":
            # The quotes close until a check reaches the store again. On a worker thread:
            # the gate's lock may be held by a check still waiting.
            await run_in_threadpool(app.gate.unreachable)
        elif answer.code == "quote_store_refused":
            # A statement refused: the tables may have changed under the running app. The
            # book it was refused on is named, so a check another request made since stands.
            refusal = await run_in_threadpool(app.gate.recheck, book, use)
            if refusal is not None:
                raise RequestRefusedError(refusal.detail, status_code=503) from None
        raise answer.refusal() from None


def _being_edited(reference: str, option: int, editor: str) -> RequestRefusedError:
    return RequestRefusedError(
        {
            "message": f"{editor} is editing {identity_label(reference, option)}.",
            "error_code": "quote_being_edited",
            "editor": editor,
        },
        status_code=409,
    )


@contextmanager
def _writing(app: QuoteApp, reference: str, option: int, actor: str) -> Iterator[None]:
    """The quote held for *actor* while their write is made (:meth:`EditLeases.writing`):
    refused (409) while anyone else is editing or changing it, and no one else takes it
    before the write ends. Only its editor changes a quote, and anyone may while no one is
    editing it."""
    try:
        with app.editing.writing((reference, option), actor):
            yield
    except EditHeldError as held:
        raise _being_edited(reference, option, held.editor) from None


def _editor(http: Request) -> str:
    """The principal changing a quote; refused (403) when they may only read quotes."""
    if not http.state.can_edit:
        raise ForbiddenError(
            {
                "message": "You can read quotes in this app; changing them needs its edit role.",
                "error_code": "quote_read_only",
            }
        )
    principal: str = http.state.principal
    return principal


async def app_body(
    http: Request,
    model: type[M],
    *,
    operation: str = "workbench_app_quote",
    limit_bytes: int | None = None,
) -> M:
    """The request's body as *model*, read within *limit_bytes*, else the deployed quote
    route's limit, before it is parsed: 413 past it, 400 for a malformed length, 422 for a
    body that is not JSON or not *model*."""
    try:
        raw = await read_limited_json_body(
            http,
            operation=operation,
            limit_bytes=deploy_quote_request_body_limit_bytes()
            if limit_bytes is None
            else limit_bytes,
        )
    except RequestBodyLimitError as exc:
        raise RequestRefusedError(exc.to_payload(), status_code=413) from None
    except RequestBodyHeaderError as exc:
        raise InvalidRequestError(exc.to_payload()) from None
    except RequestBodyParseError as exc:
        raise UnprocessableError(exc.to_payload()) from None
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from None


def _drawn_for(
    app: QuoteApp,
    body: WorkbenchAppQuoteCreateRequest
    | WorkbenchAppQuoteSaveRequest
    | WorkbenchAppQuoteAmendRequest
    | WorkbenchAppHeldPriceRequest,
    to: str = "save",
) -> None:
    """Refuse (409) what is asked *to* be done from a page drawn for another release or other
    sheets."""
    if body.form_revision != app.form_revision or body.release != app.release_id:
        raise ConflictError(
            f"This page was drawn for another release of the app: reload it to {to} on this one."
        )


def _moved(
    form: FormSpec, kept: WorkbenchPricedTables | None, shown: WorkbenchPricedTables | None
) -> bool:
    """Whether the prices *kept*, a save's, moved from those the page *shown*. The quote's
    reference and option are no price: a page priced under another quote's has not moved."""
    if shown is None or kept is None:
        return False
    carrying = {table.name for table in output_tables(form) if carries_identity(table)}
    names = identity_names(form.reference)
    return bool(
        response_changes(
            _without_identity(kept, carrying, names),
            _without_identity(shown, carrying, names),
            PRICE_TOLERANCE,
        )
    )


def _charge_moved(kept: EntryCharge | None, shown: ChargedAmounts | None) -> bool:
    """Whether what a save charges, *kept*, moved at all from what the page *shown*: money
    already rounded, so the least it can differ by is a difference to say."""
    return shown is not None and kept is not None and charged_amounts(kept) != shown


def _without_identity(tables: Any, carrying: set[str], names: frozenset[str]) -> Any:
    """*tables* by name, the rows of those in *carrying* without the quote's identity,
    the columns *names*."""
    if not isinstance(tables, dict):
        return tables

    def bare(row: Any) -> Any:
        if not isinstance(row, dict):
            return row
        return {column: value for column, value in row.items() if column not in names}

    return {
        name: ([bare(row) for row in rows] if isinstance(rows, list) else bare(rows))
        if name in carrying
        else rows
        for name, rows in tables.items()
    }


async def change_priced(
    app: QuoteApp, reference: str, option: int, values: WorkbenchValues, actor: str
) -> tuple[WorkbenchValues, Mapping[str, Any]]:
    """What prices the MTA or the cancellation *reference*/*option* with *values* on its sheets:
    the values as a save of it by *actor* would keep them, and the version of the policy it
    changes; refused as :meth:`QuoteBook.previous` refuses one."""

    def read(book: QuoteBook) -> tuple[WorkbenchValues, Mapping[str, Any]]:
        quote = book.get(reference, option)
        written = book.written(quote, values, at=book.now(), actor=actor)
        return written, book.previous(reference, option, written)

    return await _call(app, read, (reference, option))


async def _amendment_priced(app: QuoteApp, values: WorkbenchValues) -> PricedOutputs | str:
    """The details of a quote being amended priced on the release running, or why they have no
    price. An app too busy to price says nothing of them: it refuses the amendment (503)."""
    try:
        priced = (await app.price(values, None)).priced
    except RequestRefusedError as refused:
        if refused.status_code == 503:
            raise
        return str(refused)
    return PricedOutputs(app.release_id, priced)


def _saved_charge(charge: EntryCharge) -> WorkbenchAppSavedCharge:
    """What a save worked out that the quote charges, as the history says it."""
    return WorkbenchAppSavedCharge(
        total=charge.total,
        premium_override=charge.premium_override,
        reason=charge.reason,
    )


def _changed(form: FormSpec, change: Mapping[str, Any]) -> WorkbenchAppQuoteChanged:
    """A *change* an amendment made, as the history keeps it, with its values as the sheets
    write them: as a column of *form* does, and one the form no longer holds as text."""
    columns = {
        column.name: column
        for table in form.data_schema.tables
        if table.name == change["table"]
        for column in table.columns
    }

    def cell(name: str, value: Any) -> str | bool | None:
        if value is None or isinstance(value, bool):
            return value
        return sheet_cell(columns[name], value) if name in columns else str(value)

    def row(held: Mapping[str, Any] | None) -> dict[str, Any] | None:
        return None if held is None else {name: cell(name, held[name]) for name in held}

    column = change.get("column")
    return WorkbenchAppQuoteChanged(
        table=change["table"],
        row=change["row"],
        column=column,
        before=None if column is None else cell(column, change["before"]),
        after=None if column is None else cell(column, change["after"]),
        added=row(change.get("added")),
        removed=row(change.get("removed")),
    )


def _related(quote: RelatedQuote) -> WorkbenchAppRelatedQuote:
    return WorkbenchAppRelatedQuote(
        reference=quote.reference, option=quote.option, label=quote.label, relation=quote.relation
    )


def quote_router(app: QuoteApp) -> APIRouter:
    """The routes of the app's quotes, under ``/api/app``."""
    router = APIRouter(prefix="/api/app")

    def answer(
        opened: OpenQuote, saved: WorkbenchAppQuoteSaveRequest | None = None
    ) -> WorkbenchAppQuoteResponse:
        """*opened* as the routes answer it, with the request its values price as and, for one
        *saved*, whether its prices or its charges moved from those the page showed."""
        return WorkbenchAppQuoteResponse(
            quote=quote_model(opened.quote),
            values=opened.values,
            tables=opened.outputs,
            request=to_json_safe(quote_request(app.form, opened.values)),
            rows_held=rows_held(app.form, opened.rows),
            dropped=opened.dropped,
            unshown=opened.unshown,
            charge=opened.charge,
            moved=saved is not None
            and (
                _moved(app.form, opened.outputs, saved.shown)
                or _charge_moved(opened.charge, saved.shown_charge)
            ),
        )

    @router.get("/policies", response_model=WorkbenchAppPoliciesResponse)
    async def list_policies(
        http: Request,
        # The page's own filters: a reference at one not given is not listed, only counted.
        status: Annotated[list[PolicyFilter], Query(default_factory=list)],
        search: str = Query(default="", max_length=200),
        assignee: str | None = Query(default=None, max_length=320),
        sort: PolicySort = "saved",
        cursor: str | None = Query(default=None, max_length=2000),
        limit: int = Query(default=PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ) -> WorkbenchAppPoliciesResponse:
        actor: str = http.state.principal
        page = await _call(
            app,
            lambda book: book.policies(
                actor=actor,
                statuses=status,
                search=search,
                assignee=assignee,
                sort=sort,
                cursor=cursor,
                limit=limit,
            ),
            use="list",
        )
        return WorkbenchAppPoliciesResponse(
            policies=[policy_model(row) for row in page.policies],
            next_cursor=page.next_cursor,
            counts=page.counts,
        )

    @router.get("/policies/{reference}", response_model=WorkbenchAppPolicyResponse)
    async def open_policy(reference: str) -> WorkbenchAppPolicyResponse:
        policy = await _call(app, lambda book: book.policy(reference))
        return WorkbenchAppPolicyResponse(
            **policy_model(policy.row).model_dump(),
            entries=[
                WorkbenchAppPolicyQuote(
                    **quote_model(entry).model_dump(),
                    kind=entry.kind,
                    steps=[_step_model(step) for step in policy.steps[entry.option]],
                    failing=policy.failing.get(entry.option),
                )
                for entry in policy.entries
            ],
            leads=policy.leads,
            renewed_to=[
                WorkbenchAppPolicyRenewal(
                    reference=renewal.reference,
                    source_option=renewal.source_option,
                )
                for renewal in policy.renewed_to
            ],
        )

    async def change_policy(
        reference: str,
        actor: str,
        options: Iterable[int],
        work: Callable[[QuoteBook], dict[int, int]],
    ) -> WorkbenchAppPolicyEntries:
        """*work*, *actor*'s write of the entries *options* of *reference*, with each held as one
        written alone is (:func:`_writing`): refused, nothing written, while anyone else is
        editing one."""
        with ExitStack() as held:
            for option in sorted(options):
                held.enter_context(_writing(app, reference, option, actor))
            made = await _call(app, work)
        return WorkbenchAppPolicyEntries(
            entries=[
                WorkbenchAppEntryVersion(option=option, version=version)
                for option, version in made.items()
            ]
        )

    @router.post("/policies/{reference}/archive", response_model=WorkbenchAppPolicyEntries)
    async def archive_policy(reference: str, http: Request) -> WorkbenchAppPolicyEntries:
        """Every entry under the reference archived as it was listed, all of them or none."""
        actor = _editor(http)
        body = await app_body(http, WorkbenchAppPolicyArchive)
        return await change_policy(
            reference,
            actor,
            await _call(app, lambda book: book.open_entries(reference)),
            lambda book: book.archive_reference(reference, version=body.version, actor=actor),
        )

    @router.post("/policies/{reference}/restore", response_model=WorkbenchAppPolicyEntries)
    async def restore_policy(reference: str, http: Request) -> WorkbenchAppPolicyEntries:
        """The entries the request names restored as they were archived, all of them or none."""
        actor = _editor(http)
        body = await app_body(http, WorkbenchAppPolicyEntries)
        versions = {entry.option: entry.version for entry in body.entries}
        return await change_policy(
            reference,
            actor,
            versions,
            lambda book: book.restore_reference(reference, versions=versions, actor=actor),
        )

    @router.get("/quotes", response_model=WorkbenchAppQuotesResponse)
    async def list_quotes(
        stage: Annotated[list[WorkbenchAppQuoteStage] | None, Query()] = None,
        cursor: str | None = Query(default=None, max_length=2000),
        limit: int = Query(default=PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ) -> WorkbenchAppQuotesResponse:
        """The quotes not archived, newest saved first, for the impact report, which asks an
        app of any release: one from before the policy's page took a list and an order too."""
        page = await _call(
            app,
            lambda book: book.page(stages=stage or (), cursor=cursor, limit=limit),
        )
        return WorkbenchAppQuotesResponse(
            quotes=[quote_model(quote) for quote in page.quotes], next_cursor=page.next_cursor
        )

    @router.post("/quotes", response_model=WorkbenchAppQuoteResponse)
    async def create_quote(http: Request) -> WorkbenchAppQuoteResponse:
        actor = _editor(http)
        body = await app_body(http, WorkbenchAppQuoteCreateRequest)
        # A creation repeated with its key answers the quote it made, whichever release the
        # page was drawn for.
        replay = await _call(app, lambda book: book.replayed(body.operation, actor, "created"))
        if replay is not None:
            return answer(replay)
        _drawn_for(app, body)
        source = None
        if body.source is not None:
            source = Source(
                body.source.reference,
                body.source.option,
                body.source.relation,
                body.source.content_version,
                body.source.continues,
            )
        made = await _call(
            app,
            lambda book: book.create(
                operation=body.operation,
                actor=actor,
                values=body.values,
                at=book.now(),
                reference=body.reference,
                source=source,
            ),
        )
        return answer(made)

    @router.get("/quotes/{reference}/{option}", response_model=WorkbenchAppQuoteResponse)
    async def open_quote(reference: str, option: int) -> WorkbenchAppQuoteResponse:
        return answer(await _call(app, lambda book: book.read(reference, option)))

    @router.post("/quotes/{reference}/{option}/save", response_model=WorkbenchAppQuoteResponse)
    async def save_quote(reference: str, option: int, http: Request) -> WorkbenchAppQuoteResponse:
        actor = _editor(http)
        body = await app_body(http, WorkbenchAppQuoteSaveRequest)
        book = await _book(app)
        identity = (reference, option)
        # A save repeated with its key after its answer was lost is answered with what that key
        # wrote, nothing priced or written again, whichever release the page was drawn for.
        replay = await _call(
            app,
            lambda book: book.replayed(body.operation, actor, "saved", reference, option),
            identity,
        )
        if replay is not None:
            return answer(replay, body)
        _drawn_for(app, body)
        # Held for the actor from here to the write, so no one takes it in between.
        with _writing(app, reference, option, actor):
            current = await _call(app, lambda book: book.get(reference, option))
            # One instant stamps the save: the request priced and the rows written.
            at = book.now()
            values = await _call(
                app, lambda book: book.written(current, body.values, at=at, actor=actor)
            )
            # The details the app sets show on the sheets as any value does, but are no typing; a
            # change of a policy always holds what the version it changes does.
            if current.kind == "quote" and not quote_request(
                app.form, values, untyped=_app_set_cells(app.form)
            ):
                raise UnprocessableError("Type the quote first")
            priced = None
            # Nothing prices a cancellation: the store works out what it charges as it saves it.
            if body.shown is not None and current.kind != "cancellation":
                # A value not of its column's type refuses the save before it is priced,
                # naming each.
                await _call(app, lambda _book: input_rows(app.form, values, identity))
                previous = (
                    None
                    if current.kind == "quote"
                    else await _call(
                        app, lambda book: book.previous(reference, option, values), identity
                    )
                )
                pricing = await app.price(values, previous)
                priced = PricedOutputs(app.release_id, pricing.priced)
            saved = await _call(
                app,
                lambda book: book.save(
                    reference,
                    option,
                    operation=body.operation,
                    version=body.version,
                    actor=actor,
                    values=body.values,
                    priced=priced,
                    at=at,
                ),
                identity,
            )
            return answer(saved, body)

    @router.get("/quotes/{reference}/{option}/amend", response_model=WorkbenchAppQuoteAmending)
    async def open_to_amend(
        reference: str, option: int, http: Request
    ) -> WorkbenchAppQuoteAmending:
        _editor(http)
        amending = await _call(
            app, lambda book: book.amending(reference, option), (reference, option)
        )
        return WorkbenchAppQuoteAmending(**dict(answer(amending.opened)), leaves=amending.leaves)

    @router.post(
        "/quotes/{reference}/{option}/amend", response_model=WorkbenchAppQuoteAmendResponse
    )
    async def amend(reference: str, option: int, http: Request) -> WorkbenchAppQuoteAmendResponse:
        """A quote amended, or what it is asked about first with nothing written, to be sent again
        with that answered."""
        actor = _editor(http)
        body = await app_body(http, WorkbenchAppQuoteAmendRequest)
        identity = (reference, option)
        replay = await _call(
            app,
            lambda book: book.replayed(body.operation, actor, "amended", reference, option),
            identity,
        )
        if replay is not None:
            return WorkbenchAppQuoteAmendResponse(opened=answer(replay))
        _drawn_for(app, body)
        answered = body.answer
        with _writing(app, reference, option, actor):
            # One instant stamps the amendment: the requests priced and the rows written.
            at = (await _book(app)).now()
            asked = await _call(
                app,
                lambda book: book.amendment(
                    reference,
                    option,
                    version=body.version,
                    values=body.values,
                    actor=actor,
                    at=at,
                ),
                identity,
            )
            # One after the other, so an amendment takes one of the app's places to price.
            amended = await _amendment_priced(app, asked.amended)
            stored = await _amendment_priced(app, asked.stored)
            made = await _call(
                app,
                lambda book: book.amend(
                    reference,
                    option,
                    operation=body.operation,
                    version=body.version,
                    actor=actor,
                    values=body.values,
                    changes=asked.work.changes,
                    amended=amended,
                    stored=stored,
                    at=at,
                    answer=None
                    if answered is None
                    else AmendmentAnswer(answered.asked, answered.way, answered.reason),
                ),
                identity,
            )
        if isinstance(made, OpenQuote):
            return WorkbenchAppQuoteAmendResponse(opened=answer(made))
        return WorkbenchAppQuoteAmendResponse(
            check=WorkbenchAppAmendmentCheck(
                charges=[_changed(app.form, change) for change in made.charges],
                fails=made.fails,
                problem=made.problem,
                ways=list(made.ways),
                confirm=made.confirm,
            )
        )

    def change(
        path: str,
        model: type[WorkbenchAppQuoteChange],
        apply: Callable[[QuoteBook, str, int, Any, str], AppQuote],
        *,
        keyed: Action | None = None,
    ) -> None:
        async def route(
            reference: str, option: int, http: Request
        ) -> WorkbenchAppQuoteChangeResponse:
            actor = _editor(http)
            body = await app_body(http, model)
            if keyed is not None and isinstance(body, WorkbenchAppQuoteBind):
                # Repeated with its key after its answer was lost, it is answered with what that
                # key wrote, whoever holds the quote to edit by now.
                operation = body.operation
                replay = await _call(
                    app,
                    lambda book: book.replayed(operation, actor, keyed, reference, option),
                    (reference, option),
                )
                if replay is not None:
                    return WorkbenchAppQuoteChangeResponse(quote=quote_model(replay.quote))
            with _writing(app, reference, option, actor):
                quote = await _call(
                    app,
                    lambda book: apply(book, reference, option, body, actor),
                    (reference, option),
                )
            return WorkbenchAppQuoteChangeResponse(quote=quote_model(quote))

        router.add_api_route(
            f"/quotes/{{reference}}/{{option}}/{path}",
            route,
            methods=["POST"],
            response_model=WorkbenchAppQuoteChangeResponse,
            name=f"quote_{path}",
        )

    change(
        "assignee",
        WorkbenchAppQuoteAssign,
        lambda book, r, o, b, a: book.assign(r, o, version=b.version, actor=a, assignee=b.assignee),
    )
    change(
        "archive",
        WorkbenchAppQuoteChange,
        lambda book, r, o, b, a: book.archive(r, o, version=b.version, actor=a),
    )
    change(
        "restore",
        WorkbenchAppQuoteChange,
        lambda book, r, o, b, a: book.restore(r, o, version=b.version, actor=a),
    )
    change(
        "final",
        WorkbenchAppQuoteChange,
        lambda book, r, o, b, a: book.finalise(
            r, o, version=b.version, actor=a, release=app.release_id
        ),
    )
    change(
        "reopen",
        WorkbenchAppQuoteReopen,
        lambda book, r, o, b, a: book.reopen(r, o, version=b.version, actor=a, reason=b.reason),
    )
    change(
        "declined",
        WorkbenchAppQuoteOutcome,
        lambda book, r, o, b, a: book.record_outcome(
            r, o, outcome="declined", version=b.version, actor=a, reason=b.reason
        ),
    )
    change(
        "not_taken_up",
        WorkbenchAppQuoteOutcome,
        lambda book, r, o, b, a: book.record_outcome(
            r, o, outcome="not_taken_up", version=b.version, actor=a, reason=b.reason
        ),
    )
    change(
        "bind",
        WorkbenchAppQuoteBind,
        lambda book, r, o, b, a: book.bind(r, o, operation=b.operation, version=b.version, actor=a),
        keyed="bound",
    )
    change(
        "action",
        WorkbenchAppQuoteBind,
        lambda book, r, o, b, a: book.action(
            r, o, operation=b.operation, version=b.version, actor=a, release=app.release_id
        ),
        keyed="actioned",
    )
    change(
        "undo",
        WorkbenchAppQuoteUndo,
        lambda book, r, o, b, a: book.undo(
            r, o, operation=b.operation, version=b.version, actor=a, reason=b.reason
        ),
        keyed="undone",
    )

    @router.post(
        "/quotes/{reference}/{option}/export",
        response_class=Response,
        responses={200: {"content": {XLSX_MEDIA_TYPE: {}}, "description": "The workbook."}},
    )
    async def export(reference: str, option: int, http: Request) -> Response:
        """A quote's Export to an Excel workbook of cells, run on its values and prices as the
        store keeps them and recorded in its activity: the workbook, named by the Export's file
        name. Anyone signed in may export, as anyone may read the quote."""
        actor: str = http.state.principal
        body = await app_body(http, WorkbenchAppQuoteExport)
        identity = (reference, option)
        running = app.release_id
        opened = await _call(
            app, lambda book: book.read_to_export(reference, option, release=running), identity
        )
        # A cancellation, which nothing prices, names none.
        release = opened.quote.priced_release

        def workbook() -> tuple[str, bytes]:
            inputs = stored_inputs(app.form, opened.rows)
            return quote_export(app.form, body.component, inputs, opened.outputs or {}, release)

        try:
            file_name, data = await run_in_threadpool(workbook)
        except ExportRefusedError as exc:
            raise UnprocessableError(exc.message) from None
        await _call(
            app,
            lambda book: book.record_export(
                reference, option, version=body.version, actor=actor, release=running
            ),
            identity,
        )
        return Response(
            content=data,
            media_type=XLSX_MEDIA_TYPE,
            headers={"Content-Disposition": attachment(file_name)},
        )

    @router.post(
        "/quotes/{reference}/{option}/note", response_model=WorkbenchAppQuoteChangeResponse
    )
    async def note(reference: str, option: int, http: Request) -> WorkbenchAppQuoteChangeResponse:
        actor = _editor(http)
        body = await app_body(http, WorkbenchAppQuoteNote)
        with _writing(app, reference, option, actor):
            quote = await _call(
                app, lambda book: book.set_note(reference, option, actor=actor, note=body.note)
            )
        return WorkbenchAppQuoteChangeResponse(quote=quote_model(quote))

    @router.get(
        "/quotes/{reference}/{option}/activity", response_model=WorkbenchAppQuoteActivityResponse
    )
    async def activity(reference: str, option: int) -> WorkbenchAppQuoteActivityResponse:
        done = await _call(app, lambda book: book.activity(reference, option))
        return WorkbenchAppQuoteActivityResponse(
            entries=[
                WorkbenchAppQuoteActivityEntry(
                    action=entry.action,
                    actor=entry.actor,
                    at=entry.at.isoformat(),
                    version=entry.version,
                    assignee=entry.assignee,
                    note=entry.note,
                    reason=entry.reason,
                    priced_release=entry.priced_release,
                    charge=None if entry.charge is None else _saved_charge(entry.charge),
                    changes=[_changed(app.form, change) for change in entry.changes],
                    kept=[_changed(app.form, change) for change in entry.kept],
                    fails=entry.fails,
                    problem=entry.problem,
                )
                for entry in done.entries
            ],
            source=None if done.source is None else _related(done.source),
            derived=[_related(quote) for quote in done.derived],
        )

    @router.get("/quotes/{reference}/{option}/held", response_model=WorkbenchAppHeldQuote)
    async def held(
        reference: str,
        option: int,
        table: Annotated[
            list[BoundedName], Query(default_factory=list, max_length=MAX_REQUEST_ITEMS)
        ],
    ) -> WorkbenchAppHeldQuote:
        """All the store's database holds of the quote, for another app, whose store keeps none of
        it, to price it from (:meth:`QuoteBook.held`): in this form's tables and in each *table* the
        other's has beside. The impact report reads it, and no page."""
        given = await _call(
            app, lambda book: book.held(reference, option, table), (reference, option)
        )
        return held_model(given)

    @router.post("/held/price", response_model=WorkbenchAppPriceResponse)
    async def price_held(http: Request) -> WorkbenchAppPriceResponse:
        """A quote as an app's database holds it, priced as this app would open it from there
        (:meth:`QuoteBook.opens`), by nothing priced before: the impact report asks it of two apps
        and compares them."""
        body = await app_body(http, WorkbenchAppHeldPriceRequest, operation="workbench_app_price")
        _drawn_for(app, body, "price")
        given = held_quote(body.held)
        # Nothing is priced that could not be saved: a closed store prices no quote.
        values, previous = await _call(app, lambda book: book.opens(given))
        return price_answer(await app.price(values, previous))

    @router.post("/quotes/{reference}/{option}/edit", response_model=WorkbenchAppEditingResponse)
    async def take_editing(
        reference: str, option: int, http: Request
    ) -> WorkbenchAppEditingResponse:
        """The quote held to edit by the page (session) of whoever asks, taken or renewed;
        refused (409) naming who
        else is editing it, and 404 when the app keeps no such quote."""
        actor = _editor(http)
        body = await app_body(http, WorkbenchAppEditing)
        await _call(app, lambda book: book.get(reference, option), (reference, option))
        editor = app.editing.take((reference, option), actor, body.session)
        if editor is not None:
            raise _being_edited(reference, option, editor)
        return WorkbenchAppEditingResponse(editor=actor, lease_seconds=EDIT_LEASE_SECONDS)

    @router.post(
        "/quotes/{reference}/{option}/edit/release", response_model=WorkbenchAppEditingResponse
    )
    async def release_editing(
        reference: str, option: int, http: Request
    ) -> WorkbenchAppEditingResponse:
        """The quote let go by the page (session) of whoever asks, as it leaves the quote."""
        principal: str = http.state.principal
        body = await app_body(http, WorkbenchAppEditing)
        app.editing.release((reference, option), principal, body.session)
        return WorkbenchAppEditingResponse(editor=None, lease_seconds=EDIT_LEASE_SECONDS)

    @router.get("/people", response_model=WorkbenchAppPeopleResponse)
    async def people() -> WorkbenchAppPeopleResponse:
        return WorkbenchAppPeopleResponse(
            people=await _call(app, lambda book: book.people(), use="list")
        )

    return router
