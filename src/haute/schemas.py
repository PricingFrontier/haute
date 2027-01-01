"""Pydantic models for API request/response validation.

The canonical graph types (``GraphEdge``, ``NodeData``, ``GraphNode``,
``PipelineGraph``) are defined in ``haute._types`` and re-exported here
with API-friendly aliases so that FastAPI endpoint signatures stay clean.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, Literal, Self, cast

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ModelWrapValidatorHandler,
    PrivateAttr,
    RootModel,
    Strict,
    StrictBool,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)

from haute._execution_schemas import (
    DiagnosticCollectionState,  # noqa: F401
    ExecutionAdmissionPayload,  # noqa: F401
    ExecutionColumnWidthsCollectionPayload,  # noqa: F401
    ExecutionColumnWidthsPayload,  # noqa: F401
    ExecutionMemoryLimitErrorPayload,
    ExecutionMemoryPressureEventPayload,  # noqa: F401
    ExecutionMetricsPayload,
    ExecutionStageMetricsPayload,  # noqa: F401
    ExecutionStrategyBoundaryCollectionPayload,  # noqa: F401
    ExecutionStrategyBoundaryPayload,  # noqa: F401
    ExecutionStrategyDiagnosticPayload,  # noqa: F401
    ExecutionStrategyProvenanceCollectionPayload,  # noqa: F401
    ExecutionStrategyProvenancePayload,  # noqa: F401
    ExecutionStrategyReasonCollectionPayload,  # noqa: F401
    ExecutionStrategyReasonPayload,  # noqa: F401
    ExecutionStreamabilityEvidencePayload,  # noqa: F401
    NodeExecutionStatus,
    _validate_diagnostic_collection,
)
from haute._graph_utils import is_frame_label
from haute._node_address_schemas import (
    FrameTargetPayload,
    NodeAddressEntry,
    NodeTargetRequest,
    OccurrencePortProvenance,
    RuntimeNodeKey,
)
from haute._node_specs import REQUEST_INPUT_NODE_TYPES, STRUCTURAL_NODE_TYPES, node_spec
from haute._pipeline_settings import (
    MAX_SIZE_GB,
    MAX_STREAMING_CHUNK_SIZE,
    MAX_TIME_LIMIT_MINUTES,
)
from haute._types import GlobalConstant as GlobalConstant
from haute._types import GraphEdge as GraphEdge
from haute._types import GraphNode as GraphNode
from haute._types import NodeData as GraphNodeData  # noqa: F401
from haute._types import NodeEditorState, NodeType
from haute._types import PipelineGraph as Graph
from haute._workbench_change import ChargedAmounts, EntryCharge
from haute._workbench_form import (
    Cell,
    FormSpec,
    HeldSample,
    MadeVersion,
    PreviousVersion,
    TermEntry,
)
from haute._workbench_tables import WorkbenchTable


def _reject_bool(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("must be a number, not true or false")
    return value


# Each Field before its validator, so the bounds reach the JSON schema as
# minimum/maximum; the bool check still runs first. The bounds are the
# pipeline settings file's own (``haute._pipeline_settings``), and so is the
# strictness: a numeric string, or a fraction for chunk rows, is refused rather
# than converted.
StreamingChunkSize = Annotated[
    int,
    Field(ge=1, le=MAX_STREAMING_CHUNK_SIZE, strict=True),
    BeforeValidator(_reject_bool),
]
PositiveGigabytes = Annotated[
    float,
    Field(gt=0, le=MAX_SIZE_GB, allow_inf_nan=False, strict=True),
    BeforeValidator(_reject_bool),
]
Gigabytes = Annotated[
    float,
    Field(ge=0, le=MAX_SIZE_GB, allow_inf_nan=False, strict=True),
    BeforeValidator(_reject_bool),
]
TimeLimitMinutes = Annotated[
    float,
    Field(gt=0, le=MAX_TIME_LIMIT_MINUTES, allow_inf_nan=False, strict=True),
    BeforeValidator(_reject_bool),
]

RevisionToken = Annotated[str, Field(min_length=1, max_length=512, pattern=r"^\S+$")]

# Every free string a request carries is bounded, so an over-long one is refused (422)
# before a route acts on it, never failing as a 500 deep in a write.
#: An id, a name or a token: a node, a source, a column, a job, a branch, a revision.
BoundedName = Annotated[str, Field(max_length=512)]
#: A name or identity a response hands the browser to show or act on: never blank.
NonBlankStr = Annotated[str, Field(pattern=r"\S")]
#: A path, relative to the project, or a URL.
BoundedPath = Annotated[str, Field(max_length=4096)]
#: Code or text a person writes: a preamble, a utility file, a description, a message.
BoundedText = Annotated[str, Field(max_length=16 * 1024 * 1024)]
#: How many items a list or a mapping in a request may hold.
MAX_REQUEST_ITEMS = 10_000
#: One entry of a node's config a request carries, a step or an output mapping's row: its
#: fields are bounded, and their values, of no fixed shape, are checked where they are read.
RequestEntry = Annotated[dict[BoundedName, Any], Field(max_length=MAX_REQUEST_ITEMS)]
#: A utility module's name: its file, ``<name>.py``, and the write's staging sibling must
#: both fit a file name.
UTILITY_MODULE_NAME_MAX = 200

JobStatus = Literal[
    "running",
    "completed",
    "error",
    "cancelled",
    "superseded",
    "timed_out",
    "memory_limited",
    "contract_error",
]

PipelineLoadStatus = Literal["ready", "degraded", "source_only"]
PipelineElementAvailability = Literal["ready", "unavailable", "blocked"]
PipelineDiagnosticSeverity = Literal["warning", "error"]
PipelineDiagnosticScope = Literal["pipeline", "node", "edge", "submodel"]


class DocumentRequest(BaseModel):
    """A request that carries the editor's document in ``graph``: every request model that
    carries it derives from this one (CGEN-13, codegen high-level "Which parts a request
    reads").

    Before any node is built, each node's parts are read as the request sends them
    (``haute._edited_parts.graph_as_read``): a part sent with its saved form, which its
    editor did not edit, is built from that form, and any other part is read from the
    request. ``edited_steps`` and ``edited_settings`` are the nodes whose steps, and whose
    settings, were read from the request. A graph built on the server carries no saved
    form, so every part of it is read.
    """

    _edited_steps: frozenset[tuple[str | None, str]] = PrivateAttr(default=frozenset())
    _edited_settings: frozenset[tuple[str | None, str]] = PrivateAttr(default=frozenset())

    @model_validator(mode="wrap")
    @classmethod
    def _read_only_edited_parts(
        cls, data: Any, handler: ModelWrapValidatorHandler[DocumentRequest]
    ) -> DocumentRequest:
        from haute._edited_parts import graph_as_read, holds_steps, scoped_nodes

        graph = data.get("graph") if isinstance(data, Mapping) else None
        if isinstance(graph, Graph):
            request = handler(data)
            nodes = scoped_nodes(graph)
            request._edited_steps = frozenset(
                ref
                for ref, node in nodes.items()
                if holds_steps(node.data.nodeType, node.data.config)
            )
            request._edited_settings = frozenset(nodes)
            return request
        if not isinstance(graph, Mapping):
            return handler(data)
        as_read = graph_as_read(graph)
        request = handler({**data, "graph": as_read.graph})
        request._edited_steps = as_read.edited_steps
        request._edited_settings = as_read.edited_settings
        return request

    @property
    def edited_steps(self) -> frozenset[tuple[str | None, str]]:
        """The nodes holding a step list whose steps were read from the request."""
        return self._edited_steps

    @property
    def edited_settings(self) -> frozenset[tuple[str | None, str]]:
        """The nodes whose settings were read from the request."""
        return self._edited_settings


def _normalise_frontier_range_pair(value: Any, *, field: str) -> tuple[float, float]:
    """Validate one ``(min, max)`` frontier-range value.

    The config-side check behind ``swept_frontier_ranges``. Accepts either a
    dict ``{"min": ..., "max": ...}`` or a 2-element list/tuple.
    """
    if isinstance(value, dict):
        raw_min = value.get("min")
        raw_max = value.get("max")
    elif isinstance(value, list | tuple) and len(value) == 2:
        raw_min, raw_max = value
    else:
        raise ValueError(f"{field} must contain min and max values.")

    if raw_min is None or raw_max is None:
        raise ValueError(f"{field} must contain min and max values.")

    min_value = float(raw_min)
    max_value = float(raw_max)
    if not math.isfinite(min_value) or not math.isfinite(max_value):
        raise ValueError(f"{field} must contain finite min and max values.")
    if min_value > max_value:
        raise ValueError(f"{field} min must be less than or equal to max.")
    return min_value, max_value


class ColumnInfo(BaseModel):
    name: str
    dtype: str


class RequestColumnInfo(BaseModel):
    """A column as a request names it: a name and a dtype, each bounded."""

    name: BoundedName
    dtype: BoundedName


class SessionStatusResponse(BaseModel):
    ok: bool = True


class SaveCapture(BaseModel):
    """A write's capture on the clone's save ledger, answered the same way by every route
    that writes project files: the pipeline's save, the form's save, a project file written
    or deleted, and ``POST /api/git/capture``.

    ``warnings`` are non-fatal, since the write has landed: a capture that failed among
    them, and anything else left to see to (a transform with no code); an empty list means
    no issues. ``git_sha`` is the ledger commit the write produced when the clone has a
    working branch, else null. ``identity_required`` is true only when the capture was
    skipped because git has no commit identity (a restored hosted container), for the
    editor to ask for one. ``uncaptured`` names the files, relative to the project in POSIX
    form, that a skipped or failed capture left off the ledger: the editor keeps them and
    ``POST /api/git/capture`` takes them later.
    """

    warnings: list[str] = Field(default_factory=list)
    git_sha: str | None = None
    identity_required: bool = False
    uncaptured: list[str] = Field(default_factory=list)

    def save_capture(self) -> SaveCapture:
        """These capture fields alone, apart from the rest of a write's answer."""

        return SaveCapture(
            warnings=list(self.warnings),
            git_sha=self.git_sha,
            identity_required=self.identity_required,
            uncaptured=list(self.uncaptured),
        )


class WorkbenchStatusResponse(BaseModel):
    """Whether the project's workbench is enabled (``[workbench]`` in ``haute.toml``)."""

    enabled: bool
    # The form folder's path from the project root (``rating/workbench`` in a new project);
    # null while the workbench is not enabled.
    form: str | None = None
    # The quote store's environments haute.toml declares, by name, in its order.
    environments: list[str] = []


class WorkbenchTablesResponse(BaseModel):
    """The workbench's tables, as the pipeline holds them, as its form defines them now.

    ``tables`` are the Workbench Input's; ``sample`` is the sample quote typed while building,
    as the pipeline is sent it: ``{}`` for none, and why alone, under ``haute_refused``, for one
    that cannot be priced; ``response_tables`` are the tables a priced quote fills in, in the same
    shape, which a Workbench Output fills: ``[]`` for none.
    """

    tables: list[WorkbenchTable]
    sample: dict[str, Any] = Field(default_factory=dict)
    response_tables: list[WorkbenchTable] = Field(default_factory=list)


class WorkbenchExportRequest(BaseModel):
    """An Export of a form the Workbench view holds, saved or not, run on what Preview's last
    pricing gave: the Export by its id (``component``), what was priced
    (``WorkbenchPriceResponse.priced``), the priced rows of each table, by its name
    (``tables``), and what the sample charges (``charge``)."""

    form: FormSpec
    component: BoundedName
    priced: dict[BoundedName, Any] = Field(max_length=MAX_REQUEST_ITEMS)
    tables: dict[
        BoundedName, Annotated[list[RequestEntry], Field(max_length=MAX_REQUEST_ITEMS)]
    ] = Field(max_length=MAX_REQUEST_ITEMS)
    charge: ChargedAmounts


#: The most of a file an Import is sent, as base64 text: 10 MiB of the file's bytes.
MAX_IMPORT_FILE_TEXT = 14 * 1024 * 1024


class WorkbenchImportResponse(BaseModel):
    """What an Import gives its table: the table, how its rows land (``replace``, ``append`` or
    ``update``), and its rows, each the cells the sheets hold by column name."""

    table: str
    mode: Literal["replace", "append", "update"]
    rows: list[dict[str, Cell]]


class WorkbenchStoreSqlRequest(BaseModel):
    """A form the Workbench view holds, saved or not, and where the SQL that brings an
    environment's tables to it starts: the form as the project's default branch holds it, or
    none, for a database that holds no store yet."""

    form: FormSpec
    start: Literal["branch", "none"]


class WorkbenchStoreSqlEnvironment(BaseModel):
    """One environment the project declares, its engine and the SQL for it."""

    name: str
    provider: str
    sql: str


class WorkbenchStoreSqlResponse(BaseModel):
    """The SQL for each environment the project declares, and the default branch whose form
    it starts from: null when it starts from none."""

    branch: str | None
    environments: list[WorkbenchStoreSqlEnvironment]


class WorkbenchCatalogueCapacity(BaseModel):
    """What a column's type holds beyond its kind on its engine: an integer's or a Decimal's
    bits, the most a text holds in its engine's units (None for any length), and whether a
    text holds every character and keeps its value unpadded and a moment is held without a
    time zone, each false where the type holds less."""

    bits: int | None
    length: int | None
    every_character: bool
    unpadded: bool
    zoneless: bool


class WorkbenchCatalogueColumn(BaseModel):
    """A column as an environment's database holds it: its name, its kind (``boolean``,
    ``integer``, ``float``, ``datetime``, ``date``, ``string`` or another type's), its type as
    the database names it, whether it takes a null, what its type holds beyond its kind,
    whether the database numbers it as each row is inserted, its collation where it has one,
    and the quotes holding a value in it, None when the table lacks a quote identity column."""

    name: BoundedName
    kind: BoundedName
    type: BoundedName
    nullable: bool
    capacity: WorkbenchCatalogueCapacity
    numbered: bool
    collation: BoundedName | None
    quotes: int | None


class WorkbenchCatalogueReference(BaseModel):
    """A foreign key as an environment's database holds it: the columns it constrains, the
    table it refers to and that table's columns, each paired in order with one constrained,
    and the referred table's SQL schema, None for the store's own."""

    columns: list[BoundedName] = Field(max_length=MAX_REQUEST_ITEMS)
    table: BoundedName
    referred: list[BoundedName] = Field(max_length=MAX_REQUEST_ITEMS)
    sql_schema: BoundedName | None


class WorkbenchCatalogueTable(BaseModel):
    """A table of the store's as an environment's database holds it: its columns, its primary
    key's columns, each set of its columns a unique constraint or a unique index holds, its
    foreign keys, and the quotes holding a row in it, None when the table lacks a quote
    identity column."""

    name: BoundedName
    columns: list[WorkbenchCatalogueColumn] = Field(max_length=MAX_REQUEST_ITEMS)
    primary_key: list[BoundedName] = Field(max_length=MAX_REQUEST_ITEMS)
    unique: list[Annotated[list[BoundedName], Field(max_length=MAX_REQUEST_ITEMS)]] = Field(
        max_length=MAX_REQUEST_ITEMS
    )
    references: list[WorkbenchCatalogueReference] = Field(max_length=MAX_REQUEST_ITEMS)
    quotes: int | None


class WorkbenchStoreCatalogueRequest(BaseModel):
    """The environment whose database's tables to read, one ``haute.toml`` declares, and
    whether to read them afresh (``refresh``) or reuse its saved snapshot."""

    environment: BoundedName
    refresh: bool


class WorkbenchStoreCatalogueResponse(BaseModel):
    """The tables an environment's database holds, read through its connection: each table
    holding the quote's identity, ``haute_activity`` among them. Names, kinds and counts
    alone, never a value, a location or a sign-in."""

    environment: str
    tables: list[WorkbenchCatalogueTable]
    checked_at: int = Field(gt=0)
    target: str = Field(pattern=r"^[0-9a-f]{64}$")


class WorkbenchStoreRename(BaseModel):
    """A column of the form's table ``table``, ``column``, both by name, that the database
    holds as ``was``: the analyst's pairing of the two as a rename."""

    table: BoundedName
    column: BoundedName
    was: BoundedName


class WorkbenchStoreCompareRequest(BaseModel):
    """A form the Workbench view holds, saved or not, compared with the tables an
    environment's database holds, as ``POST /api/workbench/store-catalogue`` read them, with
    the columns the analyst paired as renames."""

    form: FormSpec
    environment: BoundedName
    tables: list[WorkbenchCatalogueTable] = Field(max_length=MAX_REQUEST_ITEMS)
    target: str = Field(max_length=64, pattern=r"^[0-9a-f]{64}$")
    renames: list[WorkbenchStoreRename] = Field(default_factory=list, max_length=MAX_REQUEST_ITEMS)


class WorkbenchStoreDifference(BaseModel):
    """A way the database differs from the form: the form's table and column by name (no table
    for Haute's own haute_activity), its kind and what it is."""

    table: str | None
    column: str | None
    kind: Literal[
        "missing", "renamed", "type", "rows", "null", "key", "refers", "collation", "store"
    ]
    message: str


class WorkbenchStoreExtra(BaseModel):
    """A table of the store's, or a column of one of the form's tables, that the database
    holds and the form does not: its table's and its name there, the form's table's name when
    the table is the form's, and the quotes holding values in it, None when the table lacks a
    quote identity column."""

    table: str
    column: str | None
    form_table: str | None
    quotes: int | None = None
    retention: str


class WorkbenchStoreChange(BaseModel):
    """An addition, a type change, a many-row table's key moved to its index or the quote's
    reference renamed, from the exported SQL plan; compatibility details are separate."""

    kind: Literal[
        "create table",
        "add column",
        "retype column",
        "rename key",
        "rekey table",
        "rename reference",
    ]
    table: str
    column: str | None
    disposition: Literal["sql", "manual"]
    description: str


class WorkbenchStoreCompareResponse(BaseModel):
    """The form compared with an environment's tables: each difference, each extra, the
    pairings taken, whether the database matches the form, and the SQL that brings its tables
    to the form, from what they hold."""

    differences: list[WorkbenchStoreDifference]
    extras: list[WorkbenchStoreExtra]
    renames: list[WorkbenchStoreRename]
    #: Each of the database's tables that holds the quote's reference, by its name, with
    #: the column it holds it under: the database's own names, read from its keys and
    #: foreign keys, which differ from the form's until a rename's SQL has run.
    references: dict[str, str]
    matches: bool
    sql: str
    changes: list[WorkbenchStoreChange]
    manual: list[str]
    blocked: list[str]


class WorkbenchFormFile(BaseModel):
    """The workbench's form as its folder holds it, with the folder's revision.

    ``revision`` is the hash of every file in the folder, its path and its bytes, which a
    save quotes as its ``base_revision``.
    """

    form: FormSpec
    revision: str


class WorkbenchFormResponse(WorkbenchFormFile):
    """The workbench's form as its folder holds it now, with the folder's revision."""

    #: What reading the folder grew to open it: each section or sheet too small for a
    #: component in it, said. The form holds them; the files, until it is saved.
    repairs: list[str] = []


class WorkbenchFormSaveRequest(BaseModel):
    """The whole form to write, with the revision of the folder it was read from.

    ``base_revision`` must still be the folder's revision, or the save is refused as stale
    and nothing is written.
    """

    form: FormSpec
    base_revision: BoundedName
    # The working branch the saving tab shows, as the pipeline save names it.
    working_branch: BoundedName | None = None


class WorkbenchFormSaveResponse(WorkbenchFormFile, SaveCapture):
    """The form as written, with its new revision and the save's version capture."""


class WorkbenchPriceRequest(DocumentRequest):
    """The sample of a form the Workbench view holds, saved or not, priced and charged on the
    pipeline open in the editor: its document (``graph``) and the data source it is on."""

    model_config = ConfigDict(extra="forbid")

    graph: Graph
    form: FormSpec
    source: BoundedName = "live"


class WorkbenchParamFileResponse(BaseModel):
    """A params file's header, and the distinct values of the column asked for: the allowed
    values a schema column copies in, ``[]`` while no column was asked for."""

    columns: list[str]
    values: list[str] = Field(default_factory=list)


#: Values typed into the sheets: by table name, rows keyed by column name, as typed.
WorkbenchValues = dict[str, list[dict[str, Cell]]]
#: Priced output tables: each table's rows by its name, as Preview's pricing gives them.
WorkbenchPricedTables = dict[str, list[dict[str, Any]]]
#: What the index holds of each row an entry holds, by the name of each many-row table with both
#: inputs and outputs: the rows what is priced is checked on, one the pipeline gave nothing and one
#: its sheets show nothing of among them, which the two above leave out.
WorkbenchRowsHeld = dict[str, list[Any]]
#: The two as a request carries them: every table, row, cell and text bounded.
_RequestCell = Annotated[BoundedText, Strict()] | StrictBool
RequestWorkbenchValues = dict[
    BoundedName,
    Annotated[
        list[Annotated[dict[BoundedName, _RequestCell], Field(max_length=MAX_REQUEST_ITEMS)]],
        Field(max_length=MAX_REQUEST_ITEMS),
    ],
]
RequestWorkbenchPricedTables = dict[
    BoundedName,
    Annotated[
        list[Annotated[dict[BoundedName, Any], Field(max_length=MAX_REQUEST_ITEMS)]],
        Field(max_length=MAX_REQUEST_ITEMS),
    ],
]


class WorkbenchPriceResponse(BaseModel):
    """What pricing a form's sample gave: the sample as the server typed what its sheets send,
    whose rows are theirs (``sample``), what was priced (``priced``), which is all the sample
    holds, on an MTA or a cancellation what its sheets do not show of the policy and the version
    it changes among it, that in the cells a change of it opens with (``cells``), each output
    table's rows by its name (``tables``), none for a cancellation, which no pipeline prices, the
    rows it holds of each table with both inputs and outputs (``rows_held``), and what it charges
    (``charge``). Where the pipeline could not price it they are empty and ``error`` says why."""

    sample: dict[str, Any] = Field(default_factory=dict)
    priced: dict[str, Any] = Field(default_factory=dict)
    cells: WorkbenchValues = Field(default_factory=dict)
    tables: WorkbenchPricedTables = Field(default_factory=dict)
    rows_held: WorkbenchRowsHeld = Field(default_factory=dict)
    charge: EntryCharge | None = None
    error: str | None = None


class WorkbenchHeldPreviousVersion(PreviousVersion):
    """The version a sample changes as a request carries it, its tables bounded."""

    inputs: RequestEntry
    charges: list[TermEntry] = Field(max_length=MAX_REQUEST_ITEMS)


class WorkbenchHeldSample(HeldSample):
    """The sample the view holds as a request carries it, every table, row and cell bounded."""

    values: RequestWorkbenchValues = Field(max_length=MAX_REQUEST_ITEMS)
    previous: WorkbenchHeldPreviousVersion | None


class EditorSampleRequest(BaseModel):
    """A pipeline editor's read of the pipeline's data, which carries the sample the workbench
    view holds (specs/workbench, Live sample)."""

    #: The sample the view holds, saved or not, with the version it changes: the Workbench
    #: Input takes it in place of the saved sample, over the saved form. None reads the form
    #: folder's. In the cache identity through the node's config.
    workbench_sample: WorkbenchHeldSample | None = None


class WorkbenchTestQuoteSummary(BaseModel):
    """A file of the test-quote folder: its name, its file's name, its revision (a digest of
    its bytes) and, for one the panel cannot open, why."""

    name: str
    file: str
    revision: str
    problem: str | None = None


class WorkbenchTestQuotesResponse(BaseModel):
    """The test-quote folder's files by name, and the branch they were read on."""

    branch: str
    quotes: list[WorkbenchTestQuoteSummary]


class WorkbenchTestQuoteTarget(BaseModel):
    """A test quote's file, with the revision a decision about it was made on."""

    file: BoundedName
    revision: BoundedName


class WorkbenchTestQuoteSaveRequest(BaseModel):
    """Save the sample as saved: under a new ``name``, or over the test quote ``replace``
    names; with the branch and the form folder's revision the panel saved."""

    name: BoundedName | None = None
    replace: WorkbenchTestQuoteTarget | None = None
    branch: BoundedName
    form_revision: BoundedName


class WorkbenchTestQuoteWriteResponse(SaveCapture):
    """A test quote written or deleted: the file as it now stands (None once deleted), and
    the write's capture on the save ledger."""

    quote: WorkbenchTestQuoteSummary | None = None


class WorkbenchTestQuoteOpenRequest(BaseModel):
    """The form the view holds, which a test quote is opened onto."""

    form: FormSpec


class WorkbenchTestQuoteOpenResponse(BaseModel):
    """A test quote as the sheets hold one, the version it changes with it, and each value it
    could not place."""

    sample: HeldSample
    not_opened: list[str]


class WorkbenchTestQuoteMove(BaseModel):
    """A field of a test quote that moved: its table, its row (key values or position; null
    in a one-row table), its column (null for a row only one side holds, ``before`` and
    ``after`` then saying which), the expected value and the new."""

    table: str
    row: str | None
    column: str | None
    before: Any
    after: Any


class WorkbenchTestQuoteRunResponse(BaseModel):
    """A test quote priced and compared: its outcome (``unchanged``, ``moved``,
    ``no_longer_compares`` or ``failed``), its moves, the tables and columns its expected
    answer holds that the form no longer has, why, the file's revision it read, the basis it
    priced on and the branch."""

    name: str
    file: str
    outcome: Literal["unchanged", "moved", "no_longer_compares", "failed"]
    moves: list[WorkbenchTestQuoteMove] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    why: str | None = None
    revision: str
    basis: str | None
    branch: str


class WorkbenchTestQuotesAcceptRequest(BaseModel):
    """Accept the new answers of these test quotes, each at the revision its run read, on
    the basis the run priced on and the branch it was made on."""

    branch: BoundedName
    basis: BoundedName
    quotes: list[WorkbenchTestQuoteTarget] = Field(min_length=1, max_length=MAX_REQUEST_ITEMS)


class WorkbenchTestQuoteRefusal(BaseModel):
    """A test quote not accepted, and why."""

    file: str
    why: str


class WorkbenchTestQuotesAcceptResponse(SaveCapture):
    """The test quotes accepted, as they now stand, those not, with why, and the capture."""

    accepted: list[WorkbenchTestQuoteSummary]
    refused: list[WorkbenchTestQuoteRefusal]


class WorkbenchAppQuoteStore(BaseModel):
    """The app's quote store as its gate last checked it: open, or closed with the
    refusal's error code, message and differences, each null or empty while open."""

    open: bool
    error_code: str | None
    message: str | None
    differences: list[str]


class WorkbenchAppReleaseResponse(BaseModel):
    """The underwriter app's release, and who the host signed in."""

    id: str
    form_revision: str
    pipeline_name: str
    haute_version: str
    created_at: str
    host: str | None = None
    principal: str
    #: The app's quotes: open while its store's tables fit the release's form; closed, with
    #: why, while they do not, while the store cannot be reached and without one, when the
    #: app opens, prices and saves no quote.
    quotes: WorkbenchAppQuoteStore
    #: The role that may change quotes, when the release names one.
    edit_role: str | None = None
    #: Whoever is signed in may change quotes; one who may not reads them.
    can_edit: bool = True
    #: The environment whose quote store the app keeps quotes in (dev, test, prod), when one
    #: is named.
    environment: str | None = None


class WorkbenchAppFormResponse(BaseModel):
    """The release's form, without its sample, with the revision a price quotes."""

    form: FormSpec
    revision: str


class WorkbenchImportRequest(BaseModel):
    """An Import of a form the Workbench view holds, saved or not, run in Preview on its
    sample, which the Import's parameters read: the Import by its id (``component``), and, for a
    file, the file the underwriter picked, as base64 (``file``)."""

    form: FormSpec
    component: BoundedName
    file: str | None = Field(default=None, max_length=MAX_IMPORT_FILE_TEXT)


class WorkbenchAppMadeVersion(MadeVersion):
    """A version of a policy's term as a request carries it, its tables bounded."""

    inputs: RequestEntry


class WorkbenchAppPreviousVersion(BaseModel):
    """The version of the policy an MTA or a cancellation changes, as a request holds it under
    ``haute_previous`` (:class:`haute._workbench_form.ChangedVersion`): its inputs, each table's
    under its name, and what each entry of its term charged, with every version of the term for an
    MTA dated before one of them. ``haute app test`` gives a test quote's, and no page any."""

    inputs: RequestEntry
    charges: list[TermEntry] = Field(max_length=MAX_REQUEST_ITEMS)
    versions: list[WorkbenchAppMadeVersion] = Field(
        default_factory=list, max_length=MAX_REQUEST_ITEMS
    )


#: A value a database holds, as JSON holds it: a day or a time its ISO text, and a whole number too
#: large for a browser its digits.
_HeldValue = _RequestCell | StrictInt | StrictFloat | None
#: All the rows a database holds of a quote, by table, each by its columns' names.
RequestHeldRows = dict[
    BoundedName,
    Annotated[
        list[Annotated[dict[BoundedName, _HeldValue], Field(max_length=MAX_REQUEST_ITEMS)]],
        Field(max_length=MAX_REQUEST_ITEMS),
    ],
]


class WorkbenchAppHeldVersion(MadeVersion):
    """A version of a policy's term as its database holds it, its inputs all its rows."""

    inputs: RequestHeldRows


class WorkbenchAppHeldPrevious(BaseModel):
    """The version of the policy that a held MTA or cancellation changes, as
    :class:`WorkbenchAppPreviousVersion` is one, but each version's inputs all its rows."""

    inputs: RequestHeldRows
    charges: list[TermEntry] = Field(max_length=MAX_REQUEST_ITEMS)
    versions: list[WorkbenchAppHeldVersion] = Field(
        default_factory=list, max_length=MAX_REQUEST_ITEMS
    )


class WorkbenchAppHeldQuote(BaseModel):
    """All an app's database holds of a quote, whatever its own form shows of that, for another
    app to open by its own (:meth:`haute._quote_store.QuoteBook.opens`): the engine it is on
    (``provider``), its tables as it has them, why the rows of each asked for cannot be given
    (``unread``), its rows in the others, and the version of the policy an MTA or a cancellation
    changes. The impact report alone reads it, and no browser."""

    provider: Literal["sqlite", "sqlserver", "postgresql"]
    tables: list[WorkbenchCatalogueTable] = Field(max_length=MAX_REQUEST_ITEMS)
    unread: dict[BoundedName, BoundedText] = Field(max_length=MAX_REQUEST_ITEMS)
    rows: RequestHeldRows = Field(max_length=MAX_REQUEST_ITEMS)
    previous: WorkbenchAppHeldPrevious | None = None


class WorkbenchAppQuoteEntry(BaseModel):
    """A quote the app keeps, by its reference and option."""

    reference: str = Field(min_length=1, max_length=400)
    option: int = Field(ge=1)


class WorkbenchAppImportRequest(BaseModel):
    """An Import run in the app on the quote typed, which its parameters read: the Import by its
    id (``component``) on the form revision and the release the page was drawn from, the quote's
    values, an MTA's with the quote it is (``entry``), as a price's are, and the file picked, as
    :class:`WorkbenchImportRequest` holds one."""

    form_revision: BoundedName
    release: BoundedName
    component: BoundedName
    values: RequestWorkbenchValues = Field(max_length=MAX_REQUEST_ITEMS)
    entry: WorkbenchAppQuoteEntry | None = None
    file: str | None = Field(default=None, max_length=MAX_IMPORT_FILE_TEXT)


class WorkbenchAppPriceRequest(BaseModel):
    """A quote typed into the app's sheets, with the form revision and the release the page
    was drawn from. An MTA's or a cancellation's names the quote it is (``entry``), whose store
    holds the version it changes; a test quote's, which the app does not keep, gives that version
    (``previous``)."""

    form_revision: BoundedName
    release: BoundedName
    values: RequestWorkbenchValues = Field(max_length=MAX_REQUEST_ITEMS)
    entry: WorkbenchAppQuoteEntry | None = None
    previous: WorkbenchAppPreviousVersion | None = None

    @model_validator(mode="after")
    def _names_one_version(self) -> Self:
        if self.entry is not None and self.previous is not None:
            raise ValueError("a price names the quote it is of or gives the version it changes")
        return self


class WorkbenchAppHeldPriceRequest(BaseModel):
    """A quote as an app's database holds it, this one's or another's, to be priced as this app
    opens it: the impact report has production's app and staging's price one, and compares them."""

    form_revision: BoundedName
    release: BoundedName
    held: WorkbenchAppHeldQuote


class WorkbenchAppPriceResponse(BaseModel):
    """The quote priced: each output table's rows by name, none for a cancellation, which nothing
    prices, the request its sheets send, whose rows are theirs, the rows it holds of each table
    with both inputs and outputs, and what the quote charges."""

    tables: WorkbenchPricedTables
    request: dict[str, Any]
    rows_held: WorkbenchRowsHeld
    charge: EntryCharge


WorkbenchAppQuoteStage = Literal[
    "draft", "final", "bound", "quote", "actioned", "declined", "not_taken_up"
]
WorkbenchAppQuoteRelation = Literal["duplicate", "renewal", "alternative", "mta", "cancellation"]
WorkbenchAppTransactionType = Literal["quote", "mta", "cancellation"]
WorkbenchAppPolicyStatus = Literal[
    "draft", "final", "bound", "cancelled", "declined", "not_taken_up"
]


class WorkbenchAppQuote(BaseModel):
    """An app quote as its policy's page and its own bar show it: its ``quote_details`` row
    and what kind of entry it is, with who marked it final, bound or actioned it, closed it or
    archived it and when. Times are ISO 8601, in UTC."""

    reference: str
    #: Which of the quotes offered under its reference it is, from 1.
    option: int
    #: The quote as the app shows it: its reference and option, ``Q-000123/2``.
    label: str
    #: The ``quote_details`` row, by column name, with the ``transaction_type``,
    #: ``effective_date`` and ``cancelled_from_inception`` its ``transaction_details`` says:
    #: dates as ISO text, blanks left out.
    details: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    stage: WorkbenchAppQuoteStage
    #: Saved-state refusals keyed by command. The write validates current state again.
    blocked_actions: dict[str, str] = Field(default_factory=dict)
    assignee: str
    archived: bool = False
    #: The version a change names: every write that changes the quote moves it on.
    version: int
    #: Its version when what it holds last changed, which an MTA or a cancellation made of it
    #: names.
    content_version: int
    saved_at: str
    saved_by: str
    #: Whether the output tables hold a pricing, and the release that priced it.
    priced: bool = False
    priced_release: str | None = None
    #: Which of its reference's terms it is of, from 1.
    term: int
    #: The option of its term that is bound, itself among them; null while none is.
    bound_option: int | None = None
    #: The option its term stands at, bound or the newest actioned, itself among them; null
    #: while none is bound.
    current_option: int | None = None
    #: The option of another in use under its reference, which took it once this one was archived
    #: with all that was in use with it; null while none is.
    taken_by: int | None = None
    #: The quote its term was renewed from, whichever option of the term it is and whatever change
    #: of it; null where no Renew made the term.
    renewed_from_reference: str | None = None
    renewed_from_option: int | None = None
    #: The first day the term before its own does not cover, the earliest its own begins; null in
    #: the first term, and while that one has none bound.
    earliest_inception: str | None = None
    #: The option bound in the term after its own; null while none is.
    next_bound: int | None = None
    #: What was done since an MTA or a cancellation at quote was made that it would undo, said
    #: as a clause; null while it can still be priced, saved and actioned, and for any other.
    out_of_date: str | None = None
    final_by: str | None = None
    final_at: str | None = None
    #: Who bound or actioned it, and when.
    locked_by: str | None = None
    locked_at: str | None = None
    #: Who marked it declined or not taken up, when and why.
    closed_by: str | None = None
    closed_at: str | None = None
    closed_reason: str | None = None
    archived_by: str | None = None
    archived_at: str | None = None
    note: str = ""
    note_by: str | None = None
    note_at: str | None = None
    source_reference: str | None = None
    source_option: int | None = None
    #: The source as the app shows it, ``Q-000123/1``.
    source_label: str | None = None
    relation: WorkbenchAppQuoteRelation | None = None


class WorkbenchAppQuotesResponse(BaseModel):
    """A page of a list of quotes, and the cursor of the next."""

    quotes: list[WorkbenchAppQuote]
    next_cursor: str | None = None


class WorkbenchAppPolicyEntry(BaseModel):
    """An entry in progress under a reference, as the Quotes page names it."""

    option: int
    #: Which of its reference's terms it is of, from 1.
    term: int
    kind: WorkbenchAppTransactionType
    stage: WorkbenchAppQuoteStage
    assignee: str


class WorkbenchAppPolicyRow(BaseModel):
    """A reference as the Quotes page lists it: what its leading entry holds, where it stands,
    what is in progress under it, and when any entry of it was last saved, and by whom."""

    reference: str
    title: str
    insured: str | None = None
    broker: str | None = None
    inception_date: str | None = None
    #: The term it stands in, its leading entry's.
    term: int
    status: WorkbenchAppPolicyStatus
    #: Its cancellation is from inception: the term was never in force.
    cancelled_from_inception: bool = False
    #: The day its next term, bound and not cancelled from inception, begins; null while there
    #: is none.
    renews_on: str | None = None
    #: Every entry of it is archived.
    archived: bool = False
    in_progress: list[WorkbenchAppPolicyEntry]
    saved_at: str
    saved_by: str
    #: Moves with every change of anything under it: what archiving it whole names, so that it
    #: archives what is listed.
    version: int


class WorkbenchAppPoliciesResponse(BaseModel):
    """A page of the list of references, the cursor of the next, and how many are at each status,
    ``archived`` whole, and ``mine``, with an entry in progress the signed-in underwriter has."""

    policies: list[WorkbenchAppPolicyRow]
    next_cursor: str | None = None
    counts: dict[str, int]


class WorkbenchAppPolicyStep(BaseModel):
    """An entry of a policy from one step of its life to the next."""

    stage: WorkbenchAppQuoteStage
    #: What was done to it; null where its history does not say.
    action: (
        Literal[
            "created",
            "saved",
            "finalised",
            "reopened",
            "bound",
            "actioned",
            "undone",
            "amended",
            "declined",
            "not_taken_up",
        ]
        | None
    )
    #: When, and by whom: its last save's, while it took them.
    at: str
    by: str
    reason: str | None = None
    #: The policy's premium with it, without fees: for the full term, which a cancellation has
    #: none of, and what is charged of the whole term so far. Null where it is not known.
    full_term_premium: float | None = None
    premium_charged: float | None = None
    #: What the premium charged differs by: an MTA's and a cancellation's from the version it
    #: changes, so its own charge, and an option's from the step before.
    charged_difference: float | None = None


class WorkbenchAppPolicyQuote(WorkbenchAppQuote):
    """An entry of a policy, as the policy's page shows it."""

    #: Server time left to amend a bound option. Only present while amendment is available.
    amend_remaining_ms: int | None = None
    kind: WorkbenchAppTransactionType
    #: Every step of its life, in order, the last as it stands.
    steps: list[WorkbenchAppPolicyStep]
    #: How many of the form's checks it fails, null for one not saved as failing any.
    failing: int | None


class WorkbenchAppPolicyRenewal(BaseModel):
    """A reference a policy was renewed to, in use as that renewal, and which of the policy's
    entries was, by its option."""

    reference: str
    source_option: int


class WorkbenchAppPolicyResponse(WorkbenchAppPolicyRow):
    """Everything under one reference: its entries in the order they were made, the option that
    leads it, and the references it was renewed to."""

    entries: list[WorkbenchAppPolicyQuote]
    leads: int
    renewed_to: list[WorkbenchAppPolicyRenewal]


class WorkbenchAppQuoteResponse(BaseModel):
    """A quote with what it holds: its values as on the release's sheets, its output tables
    as the pricing rendered them (null while unpriced), the request its values price as, the rows
    it holds of each table with both inputs and outputs, each row whose value the sheets no longer
    allow, ``dropped``, and each they show nothing of, ``unshown``, both ``table row N (value)``.
    ``charge`` is what its last save worked out that it charges, null when that was nothing.
    ``moved`` says a save's prices or charges, made again on the server, are not the ones the page
    showed."""

    quote: WorkbenchAppQuote
    values: WorkbenchValues
    tables: WorkbenchPricedTables | None = None
    request: dict[str, Any]
    rows_held: WorkbenchRowsHeld
    dropped: list[str] = Field(default_factory=list)
    unshown: list[str] = Field(default_factory=list)
    charge: EntryCharge | None = None
    moved: bool = False


class WorkbenchAppQuoteSource(BaseModel):
    """The quote a new quote is made from, and how."""

    reference: str = Field(min_length=1, max_length=400)
    option: int = Field(ge=1)
    relation: WorkbenchAppQuoteRelation
    #: The ``content_version`` of the source the window of an MTA or a cancellation was filled
    #: from; none for any other.
    content_version: int | None = Field(default=None, ge=0)
    #: Asked of a renewal: under its source's reference, in the term after its source's.
    continues: bool = False

    @model_validator(mode="after")
    def _continues_a_policy_it_renews(self) -> Self:
        if self.continues and self.relation != "renewal":
            raise ValueError("nothing but a renewal continues its source's reference")
        return self

    @model_validator(mode="after")
    def _names_the_contents_it_changes(self) -> Self:
        if (self.relation in ("mta", "cancellation")) != (self.content_version is not None):
            raise ValueError(
                "an MTA and a cancellation name the content_version of the quote they change, "
                "and nothing else does"
            )
        return self


class WorkbenchAppQuoteCreateRequest(BaseModel):
    """A new quote, made unpriced from the values on the sheets and priced as it opens.
    ``operation`` makes a repeated creation make one quote; ``reference`` is the reference the
    underwriter keyed, which every creation names but an alternative's, an MTA's, a
    cancellation's and that of a renewal that continues, which take their source's."""

    operation: str = Field(min_length=8, max_length=64)
    form_revision: BoundedName
    release: BoundedName
    values: RequestWorkbenchValues = Field(max_length=MAX_REQUEST_ITEMS)
    source: WorkbenchAppQuoteSource | None = None
    reference: str | None = Field(default=None, max_length=400)


class WorkbenchAppQuoteSaveRequest(BaseModel):
    """The quote on the sheets, saved over ``version`` of it. ``operation`` makes a repeated
    save write once; ``shown`` is the prices the page showed for these values, priced again
    on the server and kept, or null to save the quote unpriced; ``shown_charge`` is what it showed
    the quote charging, null when it showed nothing."""

    operation: str = Field(min_length=8, max_length=64)
    form_revision: BoundedName
    release: BoundedName
    version: int = Field(ge=1)
    values: RequestWorkbenchValues = Field(max_length=MAX_REQUEST_ITEMS)
    shown: RequestWorkbenchPricedTables | None = Field(default=None, max_length=MAX_REQUEST_ITEMS)
    shown_charge: ChargedAmounts | None = None


class WorkbenchAppQuoteChange(BaseModel):
    """A change to a quote, made on ``version`` of it."""

    version: int = Field(ge=1)


class WorkbenchAppQuoteAssign(WorkbenchAppQuoteChange):
    """Who the quote is with now."""

    assignee: str = Field(min_length=1, max_length=320)


class WorkbenchAppQuoteReopen(WorkbenchAppQuoteChange):
    """Why a final or a closed quote is taken back to draft."""

    reason: str = Field(min_length=1, max_length=1000)


class WorkbenchAppQuoteOutcome(WorkbenchAppQuoteChange):
    """An optional reason for declining a quote or marking it not taken up."""

    reason: str = Field(default="", max_length=1000)


class WorkbenchAppQuoteBind(WorkbenchAppQuoteChange):
    """A final quote bound, or an MTA or a cancellation actioned. ``operation`` makes a repeated
    one write once."""

    operation: str = Field(min_length=8, max_length=64)


class WorkbenchAppQuoteUndo(WorkbenchAppQuoteBind):
    """Why a bound quote is taken back to final, or an actioned change to quote."""

    reason: str = Field(min_length=1, max_length=1000)


class WorkbenchAppQuoteAmending(WorkbenchAppQuoteResponse):
    """A quote opened to amend: each row of its many-row tables names the stored row it is, and
    ``leaves`` is the label of each MTA and cancellation at quote that amending it leaves out of
    date."""

    leaves: list[str] = Field(default_factory=list)


#: How an amendment is made: the quote given its new price, or keeping the one it has.
WorkbenchAppAmendmentWay = Literal["change", "keep"]


class WorkbenchAppAmendmentAnswer(BaseModel):
    """What was answered to what an amendment was asked about: the ``confirm`` of that check, as
    ``asked``, the ``way`` chosen of its ways, and why."""

    asked: BoundedName
    way: WorkbenchAppAmendmentWay
    reason: str = Field(min_length=1, max_length=1000)


class WorkbenchAppQuoteAmendRequest(BaseModel):
    """An amendment of ``version`` of a quote: ``values`` as they stand on the sheets it was
    opened to amend on. ``operation`` makes a repeated one write once. ``answer`` answers what
    one sent before was asked about."""

    operation: str = Field(min_length=8, max_length=64)
    form_revision: BoundedName
    release: BoundedName
    version: int = Field(ge=1)
    values: RequestWorkbenchValues = Field(max_length=MAX_REQUEST_ITEMS)
    answer: WorkbenchAppAmendmentAnswer | None = None


class WorkbenchAppQuoteChanged(BaseModel):
    """What an amendment changed: a cell, by its ``column`` and its values ``before`` and
    ``after``; or a row, all it held when it was ``removed`` or when it was ``added``. ``row`` is
    its index as it was before, null in a one-row table."""

    table: str
    row: str | None = None
    column: str | None = None
    before: str | bool | None = None
    after: str | bool | None = None
    added: dict[str, str | bool] | None = None
    removed: dict[str, str | bool] | None = None


class WorkbenchAppAmendmentCheck(BaseModel):
    """What an amendment is asked about before it is made: the premium and the fee it moves
    (``charges``), what ``fails`` with it in the words of the checks, and the ``problem`` that left
    it without a price; the ``ways`` it can be made; and ``confirm``, sent back with the answer."""

    charges: list[WorkbenchAppQuoteChanged]
    fails: list[str]
    problem: str | None = None
    ways: list[WorkbenchAppAmendmentWay]
    confirm: str


class WorkbenchAppQuoteAmendResponse(BaseModel):
    """The quote as an amendment left it, or the ``check`` it is asked about first, with nothing
    written."""

    opened: WorkbenchAppQuoteResponse | None = None
    check: WorkbenchAppAmendmentCheck | None = None


class WorkbenchAppQuoteExport(WorkbenchAppQuoteChange):
    """A quote exported, at ``version`` of it, by its Export to an Excel workbook of cells, by
    the Export's id (``component``)."""

    component: BoundedName


class WorkbenchAppQuoteNote(BaseModel):
    """The quote's handover note; blank clears it. A note moves no version, so it names none."""

    note: str = Field(max_length=4000)


class WorkbenchAppEntryVersion(BaseModel):
    """An entry under a reference, by its option, at a version of it."""

    option: int = Field(ge=1)
    version: int = Field(ge=1)


class WorkbenchAppPolicyArchive(BaseModel):
    """Everything under a reference archived, as the list had it at ``version``."""

    version: int = Field(ge=1)


class WorkbenchAppPolicyEntries(BaseModel):
    """Entries of one reference: those archiving it whole archived, as they then are, which its
    Undo sends back to be restored."""

    entries: list[WorkbenchAppEntryVersion] = Field(min_length=1, max_length=MAX_REQUEST_ITEMS)


class WorkbenchAppQuoteChangeResponse(BaseModel):
    """The quote as the change left it."""

    quote: WorkbenchAppQuote


class WorkbenchAppSavedCharge(BaseModel):
    """What a save worked out that the quote charges in all, null where that is not known, with
    what was typed over its premium and why."""

    total: float | None = None
    premium_override: float | None = None
    reason: str | None = None


class WorkbenchAppQuoteActivityEntry(BaseModel):
    """One thing done to a quote: what, by whom and when, the version it left the quote at (the
    version exported for an export, none for a note), and what it carried."""

    action: Literal[
        "created",
        "saved",
        "assigned",
        "archived",
        "restored",
        "finalised",
        "reopened",
        "bound",
        "actioned",
        "undone",
        "amended",
        "declined",
        "not_taken_up",
        "noted",
        "exported",
    ]
    actor: str
    at: str
    version: int | None = None
    assignee: str | None = None
    note: str | None = None
    reason: str | None = None
    priced_release: str | None = None
    #: What a save, or an amendment that gave the quote a new price, worked out that it charges;
    #: null when that was nothing.
    charge: WorkbenchAppSavedCharge | None = None
    #: An amendment's: what it changed, the premium and the fee it kept though they came to
    #: something else, what failed with it and why it had no price.
    changes: list[WorkbenchAppQuoteChanged] = Field(default_factory=list)
    kept: list[WorkbenchAppQuoteChanged] = Field(default_factory=list)
    fails: list[str] = Field(default_factory=list)
    problem: str | None = None


class WorkbenchAppRelatedQuote(BaseModel):
    """A quote this one was made from, or one made from it, and how."""

    reference: str
    option: int
    #: The quote as the app shows it, ``Q-000123/2``.
    label: str
    relation: WorkbenchAppQuoteRelation


class WorkbenchAppQuoteActivityResponse(BaseModel):
    """What was done to a quote in order, the quote it was made from and those made from
    it."""

    entries: list[WorkbenchAppQuoteActivityEntry]
    source: WorkbenchAppRelatedQuote | None = None
    derived: list[WorkbenchAppRelatedQuote] = Field(default_factory=list)


class WorkbenchAppPeopleResponse(BaseModel):
    """Everyone a quote is with, or was made, saved or changed by: those a quote can be
    assigned to without typing a name."""

    people: list[str]


class WorkbenchAppEditing(BaseModel):
    """The page taking, renewing or letting go of a quote to edit: its session, a key of its
    own for each opening of the quote, so one tab's leaving lets go of no other's hold."""

    session: str = Field(min_length=8, max_length=64)


class WorkbenchAppEditingResponse(BaseModel):
    """Who holds the quote to edit after the request: the one asking once taken or renewed,
    none once let go; a lease lapses *lease_seconds* after it was taken unless renewed."""

    editor: str | None
    lease_seconds: float


# ---------------------------------------------------------------------------
# Assistant HTTP request/response models
# ---------------------------------------------------------------------------


class AssistantStatusResponse(BaseModel):
    configured: bool
    reason: str | None
    provider: str | None
    model: str | None
    endpoint_host: str | None
    trust: Literal["local", "organization", "external"] | None
    max_sensitivity: Literal["public", "internal", "restricted"] | None
    mutations_enabled: bool
    mutations_reason: str | None

    @model_validator(mode="after")
    def _configured_status_has_egress_identity(self) -> AssistantStatusResponse:
        if self.configured and (
            self.reason is not None
            or self.provider is None
            or self.model is None
            or self.endpoint_host is None
            or self.trust is None
            or self.max_sensitivity is None
        ):
            raise ValueError(
                "configured assistant status requires provider, model, endpoint host, "
                "trust, maximum sensitivity, and no readiness reason"
            )
        return self


class AssistantSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The project-relative source file of the pipeline document the canvas
    # shows. The session is bound to it; the server never picks a pipeline.
    source_file: BoundedPath = Field(min_length=1)
    # A previously issued session id the client wants to resume. Resume is an
    # offer: unknown/pruned ids or a different pipeline yield a fresh session.
    session_id: BoundedName | None = None


AssistantTurnOutcomeKind = Literal[
    "applied", "answered", "needs_input", "blocked", "committed_unverified", "incomplete"
]
_OUTCOME_KINDS_WITH_DETAIL = frozenset(
    {"needs_input", "blocked", "committed_unverified", "incomplete"}
)


class AssistantTurnOutcome(BaseModel):
    """How a completed assistant turn ended, and what it saved.

    ``detail`` is the model's question (``needs_input``), the sanitized blocker
    (``blocked``), the verification error of a save that committed
    (``committed_unverified``) or the controller's reason the model stopped
    with a dry-run unfinished (``incomplete``); ``applied`` and ``answered``
    carry none. ``changes`` are the ids of the change records the turn saved,
    in order, whatever the kind says about finishing the request: ``applied``
    saved at least one and ``answered`` none, while any other kind may follow
    saved changes.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: AssistantTurnOutcomeKind
    detail: str | None
    changes: list[str]

    @model_validator(mode="after")
    def _detail_matches_kind(self) -> AssistantTurnOutcome:
        if self.kind in _OUTCOME_KINDS_WITH_DETAIL:
            if self.detail is None or not self.detail.strip():
                raise ValueError(f"a {self.kind} outcome requires a non-empty detail")
        elif self.detail is not None:
            raise ValueError(f"a {self.kind} outcome carries no detail")
        if self.kind == "applied" and not self.changes:
            raise ValueError("an applied outcome names the changes it saved")
        if self.kind == "answered" and self.changes:
            raise ValueError("an answered outcome saved no change")
        return self


#: The longest plan summary or assumption a dry-run accepts, in characters: room
#: for one or two sentences. The receipt is presentation, never authority.
ASSISTANT_RECEIPT_TEXT_LIMIT = 400
ASSISTANT_MESSAGE_CHAR_LIMIT = 256 * 1024
#: The most assumptions one dry-run records.
ASSISTANT_MAX_ASSUMPTIONS = 5


class AssistantChangeEdge(BaseModel):
    """One edge a saved plan added or removed, by its endpoint node ids."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str
    target: str


class AssistantChangeNode(BaseModel):
    """One node chip on a change card: which node, its palette type and what happened.

    ``fields`` names the configuration fields the plan changed in plain words,
    never their values; ``steps`` lists a stepped node's step kinds after the
    change (``None`` for a node without a step list) and ``steps_changed`` how
    many steps the plan inserted, replaced, removed or rewired.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    type: str
    change: Literal["added", "changed", "removed", "renamed"]
    renamed_from: str | None = None
    fields: list[str] = []
    steps: list[str] | None = None
    steps_changed: int = Field(default=0, ge=0)


class AssistantGraphChanges(BaseModel):
    """A plan's node chips and edges, each list bounded; ``truncated`` when cut.

    An empty list and a false flag are the defaults, which the compact tool
    results the model reads leave out.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    nodes: list[AssistantChangeNode]
    edges_added: list[AssistantChangeEdge] = []
    edges_removed: list[AssistantChangeEdge] = []
    preamble_changed: bool = False
    truncated: bool = False


#: The most data-check findings one change card lists.
ASSISTANT_MAX_DATA_FINDINGS = 20


class AssistantDataFinding(BaseModel):
    """One data-check finding on a change card, worded from its counts and names.

    ``text`` says what was measured in plain words ("All 1,204 rows fell into
    the default band of age_band."): counts, shares, node, column and port
    names, never a row value, a configuration value or an error's own text.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    severity: Literal["advisory", "informational"]
    node: str = Field(min_length=1)
    text: str = Field(min_length=1)


class AssistantChangeDataCheck(BaseModel):
    """The data check of the dry-run whose plan a change saved, as its card shows it.

    ``visibility`` compares the check's binding with the graph the apply
    saved: ``current``; ``earlier_inputs`` when an input or a cached model it
    read has changed since; ``other_scenario`` when the graph runs another
    scenario, which keeps no findings, only the ``scenario`` they described.
    A check bound to another graph is not carried at all. ``not_checked`` is
    one line saying why the check, or some of the changed nodes, did not run.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    visibility: Literal["current", "earlier_inputs", "other_scenario"]
    outcome: Literal["checked", "not_run"]
    scenario: str = Field(min_length=1)
    findings: list[AssistantDataFinding] = Field(max_length=ASSISTANT_MAX_DATA_FINDINGS)
    findings_omitted: int = Field(ge=0)
    not_checked: str | None


class AssistantChangeRecord(SaveCapture):
    """The value-free change card of one saved plan, with its save's version capture.

    ``id`` is the hash of the plan it saved; a plan applies once, so it names
    this change. ``summary`` and ``assumptions`` are the model's own words from
    the plan's dry-run; everything else is built from what was saved, the
    capture fields (`SaveCapture`) as the save answered them, which the editor
    reports as it reports any save's.
    ``data_check`` is the plan's data check, or ``None`` when no check was
    attempted or its findings describe another graph.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    # Bounded where the model writes it (the dry-run receipt), not here: a
    # persisted record redacts it, which can lengthen it.
    summary: str = Field(min_length=1)
    assumptions: list[str] = Field(default=[], max_length=ASSISTANT_MAX_ASSUMPTIONS)
    changes: AssistantGraphChanges
    git_sha: str | None
    parent_sha: str | None
    # The editor document revision the save produced: Undo is allowed only while
    # the pipeline is still at it.
    revision: str = Field(min_length=1)
    # A record saved before data checks existed has none.
    data_check: AssistantChangeDataCheck | None = None


#: The most items one build plan holds.
ASSISTANT_MAX_BUILD_PLAN_ITEMS = 12
#: The longest build-plan item title, in characters.
ASSISTANT_BUILD_PLAN_TITLE_LIMIT = 80
#: A build-plan item id: lower-case letters, digits and underscores, starting with a letter.
ASSISTANT_BUILD_PLAN_ID_PATTERN = r"^[a-z][a-z0-9_]{0,31}$"


class AssistantBuildPlanChange(BaseModel):
    """One saved change recorded against a build-plan item, by its change card's id."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    # The analyst undid the change; it stays listed, as its card stays in the chat.
    undone: bool


class AssistantBuildPlanItem(BaseModel):
    """One stage of a build plan: the changes saved against it and whether it is complete.

    The changes are Haute's record of the applies the model attributed to the
    item; completion is the model's claim, which Haute accepts only while the
    item has a change that is not undone.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=ASSISTANT_BUILD_PLAN_ID_PATTERN)
    # Bounded where the model writes it (the tool schema), not here: a persisted
    # plan redacts it, which can lengthen it.
    title: str = Field(min_length=1)
    complete: bool
    changes: list[AssistantBuildPlanChange]

    @model_validator(mode="after")
    def _complete_has_a_live_change(self) -> AssistantBuildPlanItem:
        if self.complete and all(change.undone for change in self.changes):
            raise ValueError(
                f"build plan item {self.id!r} is complete without a saved change that is not undone"
            )
        return self


class AssistantBuildPlan(BaseModel):
    """The stages a multi-stage request is built in, in order, as the chat's checklist."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[AssistantBuildPlanItem] = Field(
        min_length=1, max_length=ASSISTANT_MAX_BUILD_PLAN_ITEMS
    )

    @model_validator(mode="after")
    def _unique_item_ids(self) -> AssistantBuildPlan:
        ids = [item.id for item in self.items]
        if len(set(ids)) != len(ids):
            raise ValueError("build plan item ids must be unique")
        return self


class AssistantTranscriptEntry(BaseModel):
    """One rehydratable transcript item from a resumed session's history.

    An ``outcome`` entry closes a completed turn with its stored outcome, a
    ``change`` entry carries an apply's change record and an ``undo`` entry the
    record of a change the analyst undid; only those kinds carry those fields.
    """

    kind: Literal["user", "assistant", "tool", "outcome", "change", "undo"]
    text: str = ""
    name: str = ""
    # A tool entry's plain-words activity title.
    title: str = ""
    summary: str = ""
    is_error: bool = False
    outcome: AssistantTurnOutcome | None = None
    change: AssistantChangeRecord | None = None

    @model_validator(mode="after")
    def _payload_only_on_its_entries(self) -> AssistantTranscriptEntry:
        if (self.kind == "outcome") != (self.outcome is not None):
            raise ValueError("exactly the outcome entry carries an outcome")
        if (self.kind in {"change", "undo"}) != (self.change is not None):
            raise ValueError("exactly the change and undo entries carry a change record")
        return self


class AssistantSessionResponse(BaseModel):
    session_id: str
    # The canonical project-relative source file the session is bound to.
    source_file: str
    # Non-empty only when the requested session was resumed: the stored turns
    # mapped to transcript entries for the panel to rehydrate.
    history: list[AssistantTranscriptEntry] = []
    # The session's build plan for the checklist; None until the model sets one.
    build_plan: AssistantBuildPlan | None


class AssistantSessionSummary(BaseModel):
    """One conversation as the chat list renders it, without its transcript."""

    session_id: str
    # The opening user message, whitespace-collapsed and length-bounded. Empty
    # only for a session whose first turn carried no user text.
    title: str = ""
    created_at: float
    last_used: float
    message_count: int


class AssistantSessionListResponse(BaseModel):
    # The canonical project-relative source file the listed sessions are bound to.
    source_file: str
    sessions: list[AssistantSessionSummary] = []


class AssistantMessageContext(BaseModel):
    """What the canvas adds to one message: its selection and an opt-in preview error."""

    model_config = ConfigDict(extra="forbid")

    # Top-level node ids of the saved pipeline, in selection order.
    selected_node_ids: list[BoundedName] = Field(max_length=20)
    # The node whose schema-resolution error the turn context reports.
    preview_error_node_id: BoundedName | None = None

    @model_validator(mode="after")
    def _unique_selection(self) -> AssistantMessageContext:
        if len(set(self.selected_node_ids)) != len(self.selected_node_ids):
            raise ValueError("selected_node_ids must not repeat a node")
        return self


class AssistantUndoRequest(BaseModel):
    """Undo one change card: save the version before that change."""

    model_config = ConfigDict(extra="forbid")

    session_id: BoundedName
    # The change card's id, the hash of the plan that saved it.
    change_id: BoundedName = Field(min_length=1)
    # The canvas document's source file; one other than the session's is refused.
    source_file: BoundedPath = Field(min_length=1)


class AssistantUndoResponse(SaveCapture):
    """The change an undo undid, with the undo's save capture (``git_sha`` its commit, or
    None when it was not captured in Git)."""

    change_id: str
    # The session's build plan after the undo marked the change undone; None without one.
    build_plan: AssistantBuildPlan | None


class AssistantMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: BoundedName
    # Sent to the provider in every round and persisted on every append.
    message: Annotated[str, Field(max_length=ASSISTANT_MESSAGE_CHAR_LIMIT, pattern=r"\S")]
    # The canvas document's source file; one other than the session's is refused.
    source_file: BoundedPath = Field(min_length=1)
    context: AssistantMessageContext | None = None


# ---------------------------------------------------------------------------
# Assistant stream contract
# ---------------------------------------------------------------------------


class AssistantUsage(BaseModel):
    input_tokens: int
    output_tokens: int


class AssistantTextDeltaEvent(BaseModel):
    type: Literal["text_delta"] = "text_delta"
    text: str


class AssistantThinkingEvent(BaseModel):
    """The model is thinking: a status for the panel, carrying none of the thinking."""

    type: Literal["thinking"] = "thinking"


class AssistantToolStartedEvent(BaseModel):
    type: Literal["tool_started"] = "tool_started"
    id: str
    name: str
    # The activity row's plain-words title, written beside the tool.
    title: str
    # Compact rendering of the call's arguments for the chat activity row.
    summary: str = ""


class AssistantToolProgressEvent(BaseModel):
    """A running tool moved to a new stage: its activity row's title until it finishes."""

    type: Literal["tool_progress"] = "tool_progress"
    id: str
    title: str


class AssistantToolFinishedEvent(BaseModel):
    type: Literal["tool_finished"] = "tool_finished"
    id: str
    name: str
    title: str
    is_error: bool
    # Compact rendering of the result (or the error message) for the row.
    summary: str = ""


class AssistantChangeAppliedEvent(BaseModel):
    """A plan was saved: the change card built from what was saved."""

    type: Literal["change_applied"] = "change_applied"
    change: AssistantChangeRecord


class AssistantBuildPlanUpdatedEvent(BaseModel):
    """A tool call changed the session's build plan: the whole plan as it now stands."""

    type: Literal["build_plan_updated"] = "build_plan_updated"
    build_plan: AssistantBuildPlan


class AssistantCompletedEvent(BaseModel):
    type: Literal["completed"] = "completed"
    usage: AssistantUsage
    outcome: AssistantTurnOutcome


class AssistantFailedEvent(BaseModel):
    type: Literal["failed"] = "failed"
    message: str


class AssistantCancelledEvent(BaseModel):
    type: Literal["cancelled"] = "cancelled"


AssistantStreamEvent = Annotated[
    AssistantTextDeltaEvent
    | AssistantThinkingEvent
    | AssistantToolStartedEvent
    | AssistantToolProgressEvent
    | AssistantToolFinishedEvent
    | AssistantChangeAppliedEvent
    | AssistantBuildPlanUpdatedEvent
    | AssistantCompletedEvent
    | AssistantFailedEvent
    | AssistantCancelledEvent,
    Field(discriminator="type"),
]


class AssistantStreamEventPayload(RootModel[AssistantStreamEvent]):
    """One ``data:`` frame of the assistant's message stream, as the browser reads it."""


# ---------------------------------------------------------------------------
# Pipeline editor recovery document
# ---------------------------------------------------------------------------


class RecoverySourceSpan(BaseModel):
    """One bounded, one-based source range attributable during recovery."""

    model_config = ConfigDict(extra="forbid")

    start_line: int = Field(ge=1)
    start_column: int = Field(ge=0)
    end_line: int = Field(ge=1)
    end_column: int = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> RecoverySourceSpan:
        if (self.end_line, self.end_column) < (self.start_line, self.start_column):
            raise ValueError("Recovery source span must end at or after its start.")
        return self


class PipelineRecoveryDiagnostic(BaseModel):
    """Safe, stable diagnostic carried by an editor recovery document."""

    model_config = ConfigDict(extra="forbid")

    diagnostic_id: str = Field(min_length=1, pattern=r"^[a-z0-9][a-z0-9._:-]*$")
    code: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9_]*$")
    severity: PipelineDiagnosticSeverity = "error"
    scope: PipelineDiagnosticScope
    message: str = Field(min_length=1, max_length=1024)
    element_id: str | None = None
    source_file: str | None = None
    source_span: RecoverySourceSpan | None = None
    remediation: str | None = Field(default=None, max_length=1024)
    incident_id: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9][a-z0-9-]*$",
    )


class PipelineNodeCompleteness(BaseModel):
    """A required value missing from an otherwise loadable node's config.

    Completeness is not a load failure: entries never mark a node
    unavailable, never degrade the document, and never appear in
    ``diagnostics``.
    """

    model_config = ConfigDict(extra="forbid")

    element_id: str = Field(min_length=1)
    path: str = Field(min_length=1)
    code: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9_]*$")
    message: str = Field(min_length=1, max_length=1024)


class PipelineDocumentCapabilities(BaseModel):
    """Server-derived admission fence for one loaded editor document."""

    model_config = ConfigDict(extra="forbid")

    can_mutate: bool
    can_save: bool
    can_execute: bool
    can_preview: bool
    can_manage_submodels: bool
    can_repair: bool = False
    reserved_api_input_frame_labels: list[str]

    @field_validator("reserved_api_input_frame_labels")
    @classmethod
    def _sorted_unique_reserved_labels(cls, value: list[str]) -> list[str]:
        if value != sorted(set(value)):
            raise ValueError("reserved_api_input_frame_labels must be sorted and unique.")
        return value


class RecoveryPipelineNode(BaseModel):
    """Editor node shape intentionally incompatible with canonical GraphNode."""

    model_config = ConfigDict(extra="forbid")

    recovery_id: str = Field(min_length=1)
    authored_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    decorator_name: str = Field(min_length=1)
    node_type: str | None
    description: str = ""
    availability: PipelineElementAvailability
    display_position: dict[str, float]
    config: dict[str, Any] | None = None
    # Beside the config, never in it (``NodeData.editor``).
    editor: NodeEditorState = Field(default_factory=NodeEditorState)
    config_reference: str | None = None
    function_name: Annotated[str, Field(min_length=1)]
    default_input_name: Annotated[str, Field(min_length=1)] | None
    source_handle_input_names: dict[
        Annotated[str, Field(min_length=1)],
        Annotated[str, Field(min_length=1)],
    ]
    source_file: str | None = None
    source_span: RecoverySourceSpan | None = None
    diagnostic_ids: list[str] = Field(default_factory=list)
    blocking_path: list[str] = Field(default_factory=list)
    # Server-derived: this loadable node's settings/code may be saved in
    # isolation while the whole document remains fenced.
    scoped_editable: bool = False

    @field_validator("display_position")
    @classmethod
    def _finite_position(cls, value: dict[str, float]) -> dict[str, float]:
        if set(value) != {"x", "y"}:
            raise ValueError("Recovery display_position must contain exactly x and y.")
        position = {"x": float(value["x"]), "y": float(value["y"])}
        if not all(math.isfinite(coordinate) for coordinate in position.values()):
            raise ValueError("Recovery display_position coordinates must be finite.")
        return position

    @model_validator(mode="after")
    def _give_saved_forms(self) -> RecoveryPipelineNode:
        # The saved form of each part of the node, as the document holds it, for a request
        # to send back for a part its editor does not edit (CGEN-13).
        if self.config is None:
            return self
        from haute._edited_parts import exact_json, holds_steps, settings_text

        stepped = holds_steps(self.node_type, self.config)
        # A node saved with unfinished steps holds the raising placeholder in its file and the
        # list in its ``.haute.json``: the list is its program, not the code it renders to.
        recorded = stepped and self.editor.steps_recorded
        self.editor = self.editor.model_copy(
            update={
                "saved_code": str(self.config.get("code") or "")
                if stepped and not recorded
                else None,
                "saved_steps": exact_json(self.config["steps"]) if recorded else None,
                "saved_settings": settings_text(self.config),
            }
        )
        return self


class RecoveryPipelineEdge(BaseModel):
    """Editor edge shape intentionally incompatible with canonical GraphEdge."""

    model_config = ConfigDict(extra="forbid")

    recovery_id: str = Field(min_length=1)
    source_recovery_id: str = Field(min_length=1)
    target_recovery_id: str = Field(min_length=1)
    source_authored_id: str = Field(min_length=1)
    target_authored_id: str = Field(min_length=1)
    source_handle: str | None = None
    target_handle: str | None = None
    input_name: str | None
    availability: PipelineElementAvailability
    source_span: RecoverySourceSpan | None = None
    diagnostic_ids: list[str] = Field(default_factory=list)
    blocking_path: list[str] = Field(default_factory=list)


class RecoveryUnresolvedConnection(BaseModel):
    """Authored connection retained as a diagnostic structure."""

    model_config = ConfigDict(extra="forbid")

    recovery_id: str = Field(min_length=1)
    source_recovery_id: str | None = None
    target_recovery_id: str | None = None
    source_authored_id: str = Field(min_length=1)
    target_authored_id: str = Field(min_length=1)
    source_handle: str | None = None
    target_handle: str | None = None
    source_span: RecoverySourceSpan | None = None
    diagnostic_ids: list[str] = Field(min_length=1)


class RecoveryGraphSnapshot(BaseModel):
    """Renderable recovery graph used at the root and in submodel definitions."""

    model_config = ConfigDict(extra="forbid")

    nodes: list[RecoveryPipelineNode] = Field(default_factory=list)
    edges: list[RecoveryPipelineEdge] = Field(default_factory=list)
    unresolved_connections: list[RecoveryUnresolvedConnection] = Field(default_factory=list)
    submodels: dict[str, RecoverySubmodelDefinition] | None = None


class RecoverySubmodelDefinition(BaseModel):
    """One editor-only recovered submodel definition."""

    model_config = ConfigDict(extra="forbid")

    definition_id: str = Field(min_length=1)
    file: str = Field(min_length=1)
    availability: PipelineElementAvailability
    diagnostic_ids: list[str] = Field(default_factory=list)
    graph: RecoveryGraphSnapshot
    input_ports: list[dict[str, Any]] = Field(default_factory=list)
    output_ports: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_port_names(self) -> RecoverySubmodelDefinition:
        for port in (*self.input_ports, *self.output_ports):
            name = port.get("name") if isinstance(port, Mapping) else getattr(port, "name", None)
            if not isinstance(name, str) or not name or name != name.strip():
                raise ValueError("Recovery submodel ports require a non-empty unpadded name.")
        return self


class PipelineNameViolationParty(BaseModel):
    """A node taking part in a name violation; ``submodel`` is its definition, if any."""

    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(min_length=1)
    label: str
    submodel: str | None = None


class PipelineNameViolationFrameBinding(BaseModel):
    """A request input's frame, which names the input its consumers receive."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["frame"]
    # The request input, its frame's source handle, and the definition it sits in, if any.
    node_id: str = Field(min_length=1)
    handle: str = Field(min_length=1)
    submodel: str | None


class PipelineNameViolationPortBinding(BaseModel):
    """A submodel's public input port, which names the input its targets receive."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["submodel_input"]
    # The definition the port belongs to, and the port's name.
    submodel: str = Field(min_length=1)
    port: str = Field(min_length=1)


PipelineNameViolationBinding = Annotated[
    PipelineNameViolationFrameBinding | PipelineNameViolationPortBinding,
    Field(discriminator="kind"),
]


class PipelineNameViolation(BaseModel):
    """One name violation (codegen's naming rule, or support code's), with its message.

    A support-code violation that involves no node (two helpers binding one
    name, a statement the inventory cannot read) has no parties, and an
    unreadable statement has no name. A ``reserved_input`` or ``support_input``
    violation whose input a frame or a public input port names carries that
    ``binding``, so the editor that set it can show the violation; any other
    violation's is ``None``.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal[
        "duplicate",
        "reserved",
        "builtin",
        "reserved_input",
        "support_collision",
        "support_input",
        "support_conflict",
        "support_reserved",
        "support_unsupported",
        "output_destination",
    ]
    name: str
    message: str = Field(min_length=1)
    parties: list[PipelineNameViolationParty]
    binding: PipelineNameViolationBinding | None


class PipelineEditorDocument(BaseModel):
    """Versioned editor load result; never a canonical executable graph."""

    model_config = ConfigDict(extra="forbid")

    document_kind: Literal["haute.pipeline_editor_document"] = "haute.pipeline_editor_document"
    schema_version: Literal[1] = 1
    load_status: PipelineLoadStatus
    pipeline_name: str | None = None
    pipeline_description: str | None = None
    preamble: str | None = None
    preserved_blocks: list[str] = Field(default_factory=list)
    global_constants: list[GlobalConstant] = Field(default_factory=list)
    global_constants_error: str | None = None
    source_file: str = ""
    source_revision: RevisionToken | None = None
    source_text: str = ""
    sources: list[str] = Field(default_factory=lambda: ["live"])
    active_source: str | None = "live"
    source_selection_trusted: bool = True
    has_authored_content: bool
    nodes: list[RecoveryPipelineNode] = Field(default_factory=list)
    edges: list[RecoveryPipelineEdge] = Field(default_factory=list)
    unresolved_connections: list[RecoveryUnresolvedConnection] = Field(default_factory=list)
    submodels: dict[str, RecoverySubmodelDefinition] | None = None
    diagnostics: list[PipelineRecoveryDiagnostic] = Field(default_factory=list)
    diagnostics_omitted: int = Field(default=0, ge=0)
    completeness: list[PipelineNodeCompleteness] = Field(default_factory=list)
    completeness_omitted: int = Field(default=0, ge=0)
    # The file's executable-name violations. While any remain the document is
    # editable but cannot be saved, executed or previewed.
    name_violations: list[PipelineNameViolation] = Field(default_factory=list)
    capabilities: PipelineDocumentCapabilities


class EditorIdentityRequestNode(BaseModel):
    """One bounded, side-effect-free editor identity resolution request."""

    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(min_length=1, max_length=512)
    label: str = Field(min_length=1, max_length=2048)
    node_type: NodeType
    alias: Annotated[str, Field(min_length=1, max_length=512)] | None = Field(default=None)
    instance_of: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    # The submodel definition the node belongs to in the naming context, or
    # ``None`` for the pipeline itself. Ids are unique only within one graph.
    submodel: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    source_handles: list[Annotated[str, Field(min_length=1, max_length=512)]] = Field(
        default_factory=list,
        max_length=1024,
    )

    @field_validator("source_handles")
    @classmethod
    def _unique_source_handles(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("source_handles must be unique.")
        return value

    @model_validator(mode="after")
    def _identity_inputs_match_node_type(self) -> EditorIdentityRequestNode:
        role = node_spec(self.node_type).structural_role
        if self.instance_of is not None and role != "occurrence":
            raise ValueError("instance_of is only valid for a submodel identity.")
        if role == "occurrence":
            for handle in self.source_handles:
                port_name = handle[len("out__") :] if handle.startswith("out__") else ""
                if not port_name or not port_name.isascii() or not port_name.isidentifier():
                    raise ValueError("submodel source handles must use out__<name>.")
        if role == "port":
            for handle in self.source_handles:
                if not handle or not handle.isascii() or not handle.isidentifier():
                    raise ValueError("submodelPort source handles must be ASCII identifiers.")
        if self.node_type in REQUEST_INPUT_NODE_TYPES and any(
            not is_frame_label(handle) for handle in self.source_handles
        ):
            raise ValueError(
                f"{self.node_type.value} source handles must be non-keyword ASCII identifiers."
            )
        if (
            self.node_type not in REQUEST_INPUT_NODE_TYPES | STRUCTURAL_NODE_TYPES
            and self.source_handles
        ):
            raise ValueError("source_handles are not valid for this node type.")
        return self


class EditorIdentitiesRequest(DocumentRequest):
    model_config = ConfigDict(extra="forbid")

    nodes: list[EditorIdentityRequestNode] = Field(min_length=0, max_length=10_000)
    # The editor document's naming context, in the representation save
    # receives. The request's nodes are applied to it by id (added when
    # absent), each is checked against the naming rule, and the response
    # carries the document's remaining name violations.
    graph: Graph | None = None
    # Give each request node, in order, the first free name instead of
    # reporting a collision. Requires ``graph``.
    allocate: bool = False

    @model_validator(mode="after")
    def _allocation_needs_context(self) -> EditorIdentitiesRequest:
        if self.allocate and self.graph is None:
            raise ValueError("allocate requires the document's naming context (graph).")
        return self

    @field_validator("nodes")
    @classmethod
    def _unique_node_ids(
        cls, value: list[EditorIdentityRequestNode]
    ) -> list[EditorIdentityRequestNode]:
        if len({node.node_id for node in value}) != len(value):
            raise ValueError("node_id values must be unique.")
        return value


class EditorIdentityResponseNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: Annotated[str, Field(min_length=1)]
    # The node's resolved name: its own, or the one allocation gave it.
    label: Annotated[str, Field(min_length=1)]
    alias: Annotated[str, Field(min_length=1)] | None
    # Why the naming rule refuses the node's name (never with ``allocate``).
    collision: str | None
    function_name: Annotated[str, Field(min_length=1)]
    config_reference: Annotated[str, Field(min_length=1)] | None
    default_input_name: Annotated[str, Field(min_length=1)] | None
    source_handle_input_names: dict[
        Annotated[str, Field(min_length=1)],
        Annotated[str, Field(min_length=1)],
    ]


class EditorIdentitiesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identities: list[EditorIdentityResponseNode]
    violations: list[PipelineNameViolation] | None = None

    @field_validator("identities")
    @classmethod
    def _unique_identity_node_ids(
        cls, value: list[EditorIdentityResponseNode]
    ) -> list[EditorIdentityResponseNode]:
        if len({identity.node_id for identity in value}) != len(value):
            raise ValueError("identity node_id values must be unique.")
        return value


RecoveryGraphSnapshot.model_rebuild()


# ---------------------------------------------------------------------------
# /api/pipeline/repair/remove/*
# ---------------------------------------------------------------------------


class PipelineRepairRemoveRequest(BaseModel):
    """One confirmed remove-node repair, applied against the revision it names."""

    model_config = ConfigDict(extra="forbid")

    source_file: BoundedPath = Field(min_length=1)
    source_revision: RevisionToken
    target_source_file: BoundedPath = Field(min_length=1)
    target_recovery_id: BoundedName = Field(min_length=1)
    delete_config: StrictBool = False


class PipelineRepairRecoverRequest(BaseModel):
    """Server-owned reset or settings recovery, without replacement bytes."""

    model_config = ConfigDict(extra="forbid")

    source_file: BoundedPath = Field(min_length=1)
    source_revision: RevisionToken
    target_source_file: BoundedPath = Field(min_length=1)
    target_recovery_id: BoundedName = Field(min_length=1)
    action: Literal["reset", "recover"]


class PipelineRepairTarget(BaseModel):
    """One unavailable node, by its recovery identity in the file that authors it."""

    model_config = ConfigDict(extra="forbid")

    target_source_file: BoundedPath = Field(min_length=1)
    target_recovery_id: BoundedName = Field(min_length=1)


class PipelineRepairOptionsRequest(BaseModel):
    """Which settings repairs the unavailable nodes one inspector shows admit, asked of one
    document revision before any is offered."""

    model_config = ConfigDict(extra="forbid")

    source_file: BoundedPath = Field(min_length=1)
    source_revision: RevisionToken
    targets: list[PipelineRepairTarget] = Field(min_length=1, max_length=256)


class PipelineRepairOption(BaseModel):
    """Whether one repair's plan builds for the node, and the refusal when it does not."""

    model_config = ConfigDict(extra="forbid")

    available: bool
    #: The refusal's stable code and message, when the repair is not available.
    code: str | None = Field(default=None, max_length=128)
    reason: str | None = Field(default=None, max_length=4096)


class PipelineRepairNodeOptions(BaseModel):
    """Recover and Reset for one unavailable node, each dry-run against the named revision."""

    model_config = ConfigDict(extra="forbid")

    target_source_file: BoundedPath = Field(min_length=1)
    target_recovery_id: BoundedName = Field(min_length=1)
    recover: PipelineRepairOption
    reset: PipelineRepairOption


class PipelineRepairOptionsResponse(BaseModel):
    """The repairs each asked node admits, in the order the request named them."""

    model_config = ConfigDict(extra="forbid")

    source_revision: RevisionToken
    nodes: list[PipelineRepairNodeOptions] = Field(max_length=256)


class PipelineRepairRemoveConnectionRequest(BaseModel):
    """One confirmed removal of a broken ``connect()`` statement, by its recovery identity."""

    model_config = ConfigDict(extra="forbid")

    source_file: BoundedPath = Field(min_length=1)
    source_revision: RevisionToken
    target_source_file: BoundedPath = Field(min_length=1)
    target_connection_id: BoundedName = Field(min_length=1)


class PipelineNodeSaveRequest(BaseModel):
    """Node-scoped settings/code save for one `scoped_editable` node."""

    model_config = ConfigDict(extra="forbid")

    source_file: BoundedPath = Field(min_length=1)
    source_revision: RevisionToken
    target_source_file: BoundedPath = Field(min_length=1)
    target_recovery_id: BoundedName = Field(min_length=1)
    config: dict[BoundedName, Any] = Field(max_length=MAX_REQUEST_ITEMS)
    saved_code: BoundedText | None = Field(
        default=None,
        description=(
            "The code saved for the node's steps, sent when they were not edited since the "
            "document was saved: the node is written from it and its steps are not read. "
            "Without it the node's steps are rendered into its code (CGEN-11)."
        ),
    )
    saved_steps: BoundedText | None = Field(
        default=None,
        description=(
            "The node's step list as saved, as the document gave it (JSON text), for a node "
            "saved with unfinished steps whose steps were not edited: the node is written "
            "from it in place of the steps in ``config`` (CGEN-13)."
        ),
    )
    saved_settings: BoundedText | None = Field(
        default=None,
        description=(
            "The node's settings as saved, as the document gave them (JSON text), sent when "
            "they were not edited: the node is written from them and the settings in "
            "``config`` are not read (CGEN-13)."
        ),
    )
    settings_edited_from: BoundedText | None = Field(
        default=None,
        description=(
            "The node's settings as saved (JSON text), sent in place of ``saved_settings`` "
            "when they were edited: the settings in ``config`` are written, each number the "
            "edit left as it was spelt as this form spells it (CGEN-09)."
        ),
    )


class PipelineRepairChange(BaseModel):
    """Bounded display patch for one server-owned artifact edit."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1)
    operation: Literal["update", "delete"]
    description: str = Field(min_length=1, max_length=1024)
    diff: str = Field(max_length=131_072)
    diff_truncated: bool


class PipelineRepairFieldChange(BaseModel):
    """One engine decision about a recovered field, for optional display."""

    model_config = ConfigDict(extra="forbid")

    path: str = ""
    outcome: Literal["retained", "defaulted", "needs_input", "needs_review", "removed", "blocked"]
    reason: str = Field(min_length=1, max_length=1024)


class PipelineRepairPlanResponse(BaseModel):
    """A server-computed repair plan; the apply routes build it under the save lock."""

    model_config = ConfigDict(extra="forbid")

    repair_kind: Literal[
        "remove_unavailable_node", "reset_node", "recover_node", "remove_connection"
    ] = "remove_unavailable_node"
    source_file: str = Field(min_length=1)
    source_revision: RevisionToken
    target_source_file: str = Field(min_length=1)
    target_recovery_id: str = Field(min_length=1)
    target_authored_id: str = Field(min_length=1)
    delete_config: bool
    changes: list[PipelineRepairChange] = Field(min_length=1)
    field_changes: list[PipelineRepairFieldChange] = Field(default_factory=list)
    completeness: list[PipelineNodeCompleteness] = Field(default_factory=list)
    previous_config: dict[str, Any] | None = None


class PipelineRepairApplyResponse(BaseModel):
    """Committed repair plus the newly authoritative editor document."""

    model_config = ConfigDict(extra="forbid")

    repair_kind: Literal[
        "remove_unavailable_node", "reset_node", "recover_node", "remove_connection"
    ] = "remove_unavailable_node"
    applied_artifacts: list[str] = Field(min_length=1)
    changes: list[PipelineRepairChange] = Field(min_length=1)
    document: PipelineEditorDocument
    field_changes: list[PipelineRepairFieldChange] = Field(default_factory=list)
    completeness: list[PipelineNodeCompleteness] = Field(default_factory=list)
    previous_config: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# /api/pipeline/save
# ---------------------------------------------------------------------------


class SavedNodeParts(BaseModel):
    """The saved form of each part of a node a save read from its request, as the file it
    wrote holds it, by the graph that holds the node: the pipeline's own (``submodel``
    null) or a submodel definition's, by its id. ``code`` is the code a node whose steps it
    read loads with (its steps' rendering, as a reload builds it, and empty when they do not
    render); ``steps``, in its place for a node it wrote with the raising placeholder, the
    step list its ``.haute.json`` records, as JSON text; ``settings`` the settings it wrote
    for a node whose settings it read, as JSON text (CGEN-13)."""

    model_config = ConfigDict(extra="forbid")

    submodel: str | None = Field(default=None, max_length=512)
    node_id: str = Field(min_length=1, max_length=512)
    code: str | None = None
    steps: str | None = None
    settings: str | None = None


class SavePipelineRequest(DocumentRequest):
    name: BoundedName = "main"
    description: BoundedText = ""
    graph: Graph = Field(default_factory=Graph)
    preamble: BoundedText | None = None
    preserved_blocks: list[BoundedText] = Field(default_factory=list, max_length=MAX_REQUEST_ITEMS)
    source_file: BoundedPath = ""
    sources: list[BoundedName] = Field(
        default_factory=lambda: ["live"], max_length=MAX_REQUEST_ITEMS
    )
    active_source: BoundedName = "live"
    base_revision: RevisionToken | None = Field(
        description=(
            "The source_revision the client loaded; null only when creating a file "
            "that does not exist yet."
        ),
    )
    connection_id: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "The saving tab's live-sync connection, as its socket was told: the save's "
            "broadcast of the saved document leaves that socket out."
        ),
    )
    operation: str | None = Field(
        default=None,
        min_length=8,
        max_length=64,
        description=(
            "Makes a repeated save write once: a save repeated with the operation of one "
            "that committed is answered with that save's response."
        ),
    )
    working_branch: BoundedName | None = Field(
        default=None,
        description=(
            "The working branch the saving tab shows. A save naming one is refused before "
            "anything is written when the project records another, or is checked out on "
            "neither it nor its ledger; a save from no tab (the assistant's) names none."
        ),
    )

    @model_validator(mode="after")
    def _active_source_is_a_source(self) -> SavePipelineRequest:
        # Refused before anything is staged, rather than by the sidecar model mid-save.
        if self.active_source not in self.sources:
            raise ValueError(
                f"active_source {self.active_source!r} is not one of the pipeline's "
                f"sources {self.sources!r}."
            )
        return self


class SavePipelineResponse(SaveCapture):
    """The saved pipeline, with the save's version capture."""

    status: str = "saved"
    file: str
    pipeline_name: str
    source_revision: RevisionToken
    # The saved document's fingerprint, as live sync names it, for the saver to keep.
    document_fingerprint: str
    # The saved form of each part the save read from its request, for the saver's saved
    # baseline (CGEN-13).
    saved_parts: list[SavedNodeParts] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Shared result models
# ---------------------------------------------------------------------------


class SchemaWarning(BaseModel):
    column: str | None = None
    status: str
    input: str | None = None
    detail: str | None = None

    @model_validator(mode="after")
    def _validate_warning(self) -> SchemaWarning:
        if self.status == "unavailable":
            if self.column is not None or not self.input or not self.detail:
                raise ValueError(
                    "An unavailable schema needs an input and error detail, with no column."
                )
        elif self.column is None:
            raise ValueError("A column is required unless the schema is unavailable.")
        return self


class NodeResult(BaseModel):
    status: NodeExecutionStatus
    row_count: int = 0
    column_count: int = 0
    columns: list[ColumnInfo] = Field(default_factory=list)
    available_columns: list[ColumnInfo] = Field(default_factory=list)
    # Per-frame column schema for multi-frame producers (currently a
    # multi-table apiInput, future submodels / external callouts). Keyed
    # by the emit-table label (the ``sourceHandle`` / frame name a
    # downstream edge binds to). Empty for single-frame nodes, where
    # ``columns`` already carries the full schema. Additive to
    # ``columns`` — never replaces it.
    frame_columns: dict[str, list[ColumnInfo]] = Field(default_factory=dict)
    preview: list[dict[str, Any]] = Field(default_factory=list)
    preview_columns: list[str] = Field(default_factory=list)
    preview_row_count: int = 0
    preview_row_limit: int | None = None
    preview_truncated: bool = False
    error: str | None = None
    error_line: int | None = None
    timing_ms: float = 0
    memory_bytes: int = 0
    schema_warnings: list[SchemaWarning] = Field(default_factory=list)
    # What the node's result rests on that its rows do not show: a Model Score
    # whose input had no exposure priced it as a full policy term.
    notes: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# /api/pipeline/preview
# ---------------------------------------------------------------------------


class PolarsStepsRenderRequest(BaseModel):
    """Render a low-code Transform step list to Polars code."""

    model_config = ConfigDict(extra="forbid")

    steps: list[RequestEntry] = Field(max_length=MAX_REQUEST_ITEMS)
    input_names: list[BoundedName] = Field(default_factory=list, max_length=MAX_REQUEST_ITEMS)
    #: Where ``df`` comes from: ``input`` for a Transform (the first step
    #: chooses an input), ``frame`` for a surface whose ``df`` is already bound.
    start: Literal["input", "frame"]
    #: The pipeline's constants; given, each Constant operand is checked against them.
    global_constants: list[GlobalConstant] | None = Field(
        default=None, max_length=MAX_REQUEST_ITEMS
    )


class PolarsStepsRenderResponse(BaseModel):
    """Either the rendered code with per-step line ranges or the failing step.

    A step validation failure is data (``ok`` false with ``step_index`` and
    ``message``), never a transport error, so a half-built step list renders
    as an editor message rather than a failed request.
    """

    ok: bool
    code: str = ""
    step_lines: list[list[int]] = Field(default_factory=list)
    step_index: int | None = None
    message: str = ""


class PolarsFreeCodeColumnsRequest(BaseModel):
    """Resolve the columns after each free-code step of a node's step list."""

    model_config = ConfigDict(extra="forbid")

    #: The node the steps belong to: one resolution runs per node, a newer
    #: request stopping an older one.
    node_id: BoundedName = Field(min_length=1)
    steps: list[RequestEntry] = Field(max_length=MAX_REQUEST_ITEMS)
    input_names: list[BoundedName] = Field(max_length=MAX_REQUEST_ITEMS)
    start: Literal["input", "frame"]
    #: The columns the editor knows for each input, as a preview reported them.
    input_columns: dict[
        BoundedName, Annotated[list[RequestColumnInfo], Field(max_length=MAX_REQUEST_ITEMS)]
    ] = Field(max_length=MAX_REQUEST_ITEMS)
    #: The columns the editor knows for a frame-mode surface's ``df``.
    frame_columns: list[RequestColumnInfo] = Field(max_length=MAX_REQUEST_ITEMS)
    #: The pipeline's global constants and the source the code reads them for.
    global_constants: list[GlobalConstant] = Field(
        default_factory=list, max_length=MAX_REQUEST_ITEMS
    )
    global_constants_error: BoundedText | None = None
    source: BoundedName = "live"

    @model_validator(mode="after")
    def _frame_columns_need_a_frame(self) -> PolarsFreeCodeColumnsRequest:
        if self.start == "input" and self.frame_columns:
            raise ValueError("frame_columns describe a frame-mode surface's df; send none here.")
        stray = sorted(set(self.input_columns) - set(self.input_names))
        if stray:
            raise ValueError(f"input_columns name inputs outside input_names: {stray!r}.")
        return self


class FreeCodeColumns(BaseModel):
    """The columns of ``df`` after one free-code step, or why they are unknown."""

    step_index: int
    columns: list[ColumnInfo] | None
    message: str


class PolarsFreeCodeColumnsResponse(BaseModel):
    """One entry per free-code step, in step order."""

    free_code_columns: list[FreeCodeColumns]


PREVIEW_REQUEST_ID_PATTERN = r"^[A-Za-z0-9-]{1,64}$"


class PreviewNodeRequest(EditorSampleRequest, DocumentRequest):
    # A field the request does not define (a node id or port beside the target) is refused,
    # never silently dropped.
    model_config = ConfigDict(extra="forbid")

    graph: Graph
    # The frame previewed, by address (specs/server-api/low-level.md, "Node addresses"). A
    # node target's ``port_label`` picks one frame of a multi-frame node and is part of
    # the preview cache identity.
    target: FrameTargetPayload
    row_limit: int = Field(default=100, ge=1, le=10000)
    source: BoundedName = "live"
    requested_preview_columns: list[BoundedName] | None = Field(
        default=None, min_length=1, max_length=MAX_REQUEST_ITEMS
    )
    # Chosen by the client so it can poll this request's step progress. Not part
    # of any cache or supersession identity.
    request_id: BoundedName | None = Field(default=None, pattern=PREVIEW_REQUEST_ID_PATTERN)


class PreviewProgressResponse(BaseModel):
    """A preview's step progress (``GET /api/pipeline/preview/progress/{id}``).

    ``preparing`` until its execution plan is known; then ``running`` with the
    planned heavy steps completed of the total, and the step now running.
    ``idle`` when no preview is in flight under the id: one never opened, or one
    that has settled.
    """

    request_id: str
    phase: Literal["preparing", "running", "idle"]
    done: int | None = None
    total: int | None = None
    label: str | None = None


class RecoveryPreviewRequest(BaseModel):
    """Server-planned preview request for an editor recovery document."""

    model_config = ConfigDict(extra="forbid")

    source_file: BoundedPath = Field(min_length=1)
    source_revision: RevisionToken
    target_recovery_id: BoundedName = Field(min_length=1)
    row_limit: int = Field(default=100, ge=1, le=10000)
    source: BoundedName = "live"
    requested_preview_columns: list[BoundedName] | None = Field(
        default=None, min_length=1, max_length=MAX_REQUEST_ITEMS
    )
    port_label: BoundedName | None = None
    request_id: BoundedName | None = Field(default=None, pattern=PREVIEW_REQUEST_ID_PATTERN)


class NodeTimingInfo(BaseModel):
    node_id: RuntimeNodeKey
    label: str
    timing_ms: float


class NodeMemoryInfo(BaseModel):
    node_id: RuntimeNodeKey
    label: str
    memory_bytes: int


class PreviewSeedPlanEntry(BaseModel):
    """One snapshot generation a preview's collected rows were computed from.

    ``seeded``: read instead of computing the node. ``captured``: computed by
    this preview, published, and read by everything below it. ``columns`` is
    the generation's column set, ``None`` for all columns; ``port_label`` is
    always ``None``, since only node outputs are seeded or captured.
    """

    node_id: str
    port_label: None = None
    node_label: str
    identity_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    generation_id: str = Field(min_length=1)
    columns: list[str] | None
    created_at: str
    kind: Literal["seeded", "captured"]

    @field_validator("created_at")
    @classmethod
    def _created_at_must_be_utc(cls, value: str) -> str:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        utc_offset = parsed.utcoffset()
        if utc_offset is None or utc_offset.total_seconds() != 0:
            raise ValueError("created_at must include a UTC offset")
        return value


class PreviewNodeResponse(NodeResult):
    """Full preview response — extends ``NodeResult`` with graph-wide metadata.

    Inherits all per-node fields (status, row_count, columns, preview, etc.)
    and adds ``timings``, ``memory``, and ``node_statuses`` for the full graph
    context. It names nodes by runtime key, each addressed in ``node_addresses``
    (specs/server-api/low-level.md, "Node addresses"); it belongs to its request's
    target, so it does not name that again.
    """

    timings: list[NodeTimingInfo] = Field(default_factory=list)
    memory: list[NodeMemoryInfo] = Field(default_factory=list)
    node_statuses: dict[RuntimeNodeKey, NodeExecutionStatus] = Field(default_factory=dict)
    node_columns: dict[RuntimeNodeKey, list[ColumnInfo]] = Field(default_factory=dict)
    node_available_columns: dict[RuntimeNodeKey, list[ColumnInfo]] = Field(default_factory=dict)
    # Per-frame column schemas for multi-frame producers, keyed
    # node key → port_label → columns. Only nodes that emit 2+ frames
    # (a multi-table apiInput, a collapsed occurrence's output ports
    # keyed by their ``out__<port>`` handles) appear here; single-frame
    # nodes are absent and the consumer falls back to ``node_columns``.
    node_frame_columns: dict[RuntimeNodeKey, dict[str, list[ColumnInfo]]] = Field(
        default_factory=dict
    )
    node_schema_warnings: dict[RuntimeNodeKey, list[SchemaWarning]] = Field(default_factory=dict)
    # The address and label of every key above.
    node_addresses: dict[str, NodeAddressEntry]
    # Every declared port of every occurrence in the executed graph, with the endpoint it
    # resolves to (frame provenance): an Input card's columns are read through it.
    occurrence_ports: list[OccurrencePortProvenance]
    execution_metrics: ExecutionMetricsPayload | None = None
    # Every snapshot generation the collected rows were computed from, in
    # topological order; empty when the preview read no snapshot.
    seed_plan: list[PreviewSeedPlanEntry] = Field(default_factory=list)


class PreviewInputsRequest(EditorSampleRequest, DocumentRequest):
    """Which inputs a preview would read, so the browser prepares only those."""

    model_config = ConfigDict(extra="forbid")

    graph: Graph
    target: FrameTargetPayload
    source: BoundedName = "live"
    requested_preview_columns: list[BoundedName] | None = Field(
        default=None, min_length=1, max_length=MAX_REQUEST_ITEMS
    )


class PreviewInputsResponse(BaseModel):
    """Snapshot-backed Data Inputs and structured API Inputs, in execution order, each
    addressed in ``node_addresses``."""

    input_node_ids: list[RuntimeNodeKey]
    node_addresses: dict[str, NodeAddressEntry]


# ---------------------------------------------------------------------------
# /api/pipeline/trace
# ---------------------------------------------------------------------------


class TraceSeedPlanEntry(BaseModel):
    """One generation the preview a trace explains was computed from."""

    node_id: BoundedName
    port_label: None = None
    identity_digest: str = Field(max_length=64, pattern=r"^[0-9a-f]{64}$")
    generation_id: BoundedName = Field(min_length=1)


class TraceRequest(EditorSampleRequest, DocumentRequest):
    # A field the request does not define (a node id or port beside the target) is refused,
    # never silently dropped.
    model_config = ConfigDict(extra="forbid")

    graph: Graph
    # The frame the traced row is from, by address (specs/server-api/low-level.md, "Node
    # addresses"): the target of the preview the row was shown in. A node target's
    # ``port_label`` is one frame of a multi-frame node, or a Workbench Output's table (the
    # cell is traced from the node connected to it).
    target: FrameTargetPayload
    row_index: int = Field(default=0, ge=0)
    column: BoundedName | None = None
    row_limit: int = Field(default=100, ge=1, le=10000)
    source: BoundedName = "live"
    row_values: dict[BoundedName, Any] | None = Field(default=None, max_length=MAX_REQUEST_ITEMS)
    # The ``seed_plan`` of the preview this trace explains: the trace reads
    # exactly those generations and nothing else, even if snapshots now exist.
    seed_plan: list[TraceSeedPlanEntry] = Field(max_length=MAX_REQUEST_ITEMS)


class SchemaDiffResponse(BaseModel):
    columns_added: list[str] = Field(default_factory=list)
    columns_removed: list[str] = Field(default_factory=list)
    columns_modified: list[str] = Field(default_factory=list)
    columns_passed: list[str] = Field(default_factory=list)


class TraceColumnSourceResponse(BaseModel):
    node_id: RuntimeNodeKey
    column: str
    # The value a node's rule generated before its code rewrote the column.
    before_code: bool


class TraceColumnReadResponse(BaseModel):
    column: str
    # The nodes that computed the value read: none when the walk found none,
    # several when it may have come from any of them.
    sources: list[TraceColumnSourceResponse]


class TraceColumnDerivationResponse(BaseModel):
    column: str
    # The step's formula for the column, evaluated on the traced row; null for
    # a column a rule computed or a source loaded.
    expression_text: str | None
    substituted_text: str | None
    result_value: Any
    not_computable_reason: str | None
    result_source: str | None
    # null when which inputs the column read could not be told apart.
    reads: list[TraceColumnReadResponse] | None
    # Set when evaluating the formula failed; the value is still the row's.
    error: str | None
    error_type: str | None


class TraceStepResponse(BaseModel):
    node_id: RuntimeNodeKey
    node_name: str
    node_type: str
    schema_diff: SchemaDiffResponse
    input_values: dict[str, Any] = Field(default_factory=dict)
    output_values: dict[str, Any] = Field(default_factory=dict)
    topological_rank: int = Field(ge=0)
    column_relevant: bool = True
    # In a column trace, the columns this step computes that the traced value
    # depends on; empty for a step that only carries them.
    contributed_columns: list[str]
    # How the step computed each contributed column, and what it read.
    derivations: list[TraceColumnDerivationResponse]
    expression: dict[str, Any] | None = None
    calculation: dict[str, Any] | None = None
    node_detail: dict[str, Any] | None = None
    row_lineage_type: str | None = None
    # Set when this step's row comes from a shared snapshot generation the
    # trace was seeded with, rather than from computing the node.
    snapshot_generation_id: str | None = None
    # Set when this step's row is one of several candidates identical in every
    # column: how many there are. No physical row was chosen.
    identical_row_count: int | None = Field(default=None, ge=2)


class TraceOmissionResponse(BaseModel):
    node_id: RuntimeNodeKey
    node_name: str
    node_type: str
    topological_rank: int = Field(ge=0)
    reason: str = Field(min_length=1)
    diagnostic_index: int = Field(ge=0)


class TraceCorrelationDiagnosticResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    code: str
    severity: str
    reason: str
    message: str
    node_id: RuntimeNodeKey | None = None
    child_node_id: RuntimeNodeKey | None = None
    match_strategy: str | None = None
    match_columns: list[str] = Field(default_factory=list)
    ignored_columns: list[str] = Field(default_factory=list)
    matched_row_count: int | None = None
    matched_row_indices: list[int] = Field(default_factory=list)
    # For a node not traced above a snapshot: the seeded node it lies above.
    seed_node_ids: list[RuntimeNodeKey] = Field(default_factory=list)


class TraceWaterfallEntryResponse(BaseModel):
    label: str
    operation: Literal["base", "multiply", "add"]
    value: float
    delta: float
    cumulative: float
    default_used: bool


class TraceWaterfallErrorResponse(BaseModel):
    error: str
    error_type: str


class TraceResultResponse(BaseModel):
    """A traced row. It names nodes by runtime key, each addressed in ``node_addresses``
    (specs/server-api/low-level.md, "Node addresses")."""

    target_node_id: RuntimeNodeKey
    row_index: int
    column: str | None = None
    output_value: Any = None
    steps: list[TraceStepResponse] = Field(default_factory=list)
    omissions: list[TraceOmissionResponse]
    row_id_column: str | None = None
    row_id_value: Any = None
    total_nodes_in_pipeline: int = 0
    nodes_in_trace: int = 0
    execution_ms: float = 0.0
    waterfall: list[TraceWaterfallEntryResponse] | TraceWaterfallErrorResponse | None = None
    correlation_diagnostics: list[TraceCorrelationDiagnosticResponse]
    generated_at: str
    pipeline_source: str | None = None
    execution_origin: Literal["fresh_execution", "trace_cache"]
    node_addresses: dict[str, NodeAddressEntry]

    @field_validator("generated_at")
    @classmethod
    def _generated_at_must_be_utc(cls, value: str) -> str:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("generated_at must be an ISO-8601 timestamp") from exc
        utc_offset = parsed.utcoffset()
        if utc_offset is None or utc_offset.total_seconds() != 0:
            raise ValueError("generated_at must include a UTC offset")
        return value

    @model_validator(mode="after")
    def _omissions_must_link_to_their_diagnostic(self) -> TraceResultResponse:
        for omission in self.omissions:
            if omission.diagnostic_index >= len(self.correlation_diagnostics):
                raise ValueError(
                    f"omission for {omission.node_id!r} references missing "
                    f"diagnostic {omission.diagnostic_index}"
                )
            diagnostic = self.correlation_diagnostics[omission.diagnostic_index]
            if diagnostic.node_id != omission.node_id:
                raise ValueError(
                    f"omission for {omission.node_id!r} references a diagnostic "
                    f"for {diagnostic.node_id!r}"
                )
        return self


class TraceResponse(BaseModel):
    status: str
    trace: TraceResultResponse


# ---------------------------------------------------------------------------
# /api/pipeline-settings
# ---------------------------------------------------------------------------


class PipelineSettingsValues(BaseModel):
    """The project's pipeline settings: each key's value, ``null`` where it is automatic.

    The PATCH body: only the keys present change, and ``null`` restores
    automatic. The file ``.haute/pipeline-settings.json`` holds the same keys.
    """

    model_config = ConfigDict(extra="forbid")

    chunk_rows: StreamingChunkSize | None = None
    caching: StrictBool | None = None
    cache_size_gb: PositiveGigabytes | None = None
    preview_memory_gb: PositiveGigabytes | None = None
    kept_free_gb: Gigabytes | None = None
    in_memory: StrictBool | None = None
    pipeline_time_limit_minutes: TimeLimitMinutes | None = None
    modelling_time_limit_minutes: TimeLimitMinutes | None = None
    optimisation_time_limit_minutes: TimeLimitMinutes | None = None


class PipelineSettingsAutomatic(BaseModel):
    """Each pipeline setting's automatic figure now; ``null`` time limit is no limit."""

    chunk_rows: int
    caching: bool
    cache_size_gb: float
    preview_memory_gb: float
    kept_free_gb: float
    in_memory: bool
    pipeline_time_limit_minutes: float
    modelling_time_limit_minutes: float
    optimisation_time_limit_minutes: float | None


class PipelineSettingsResponse(BaseModel):
    settings: PipelineSettingsValues
    automatic: PipelineSettingsAutomatic
    path: str
    """The settings file, relative to the project root."""


# ---------------------------------------------------------------------------
# /api/pipeline/write-output
# ---------------------------------------------------------------------------


class OutputDestinationRequest(NodeTargetRequest, DocumentRequest):
    graph: Graph


class OutputDestinationResponse(BaseModel):
    path: str
    format: str
    suffix_mismatch: bool


class WriteOutputRequest(NodeTargetRequest, DocumentRequest):
    graph: Graph
    source: BoundedName = "live"
    overwrite: StrictBool = False


class WriteOutputResponse(BaseModel):
    status: str
    message: str = ""
    row_count: int = 0
    path: str = ""
    format: str = "parquet"
    execution_metrics: ExecutionMetricsPayload | None = None


class OutputAssembleDryRunRequest(EditorSampleRequest, NodeTargetRequest, DocumentRequest):
    graph: Graph
    #: The in-progress (volatile, unsaved) output_mapping to preview.
    output_mapping: list[RequestEntry] = Field(default_factory=list, max_length=MAX_REQUEST_ITEMS)
    #: Cap upstream source rows so the preview stays cheap.
    row_limit: int = Field(default=100, ge=1, le=10000)
    source: BoundedName = "live"


class OutputAssembleDryRunResponse(BaseModel):
    #: ``error`` carries why the document could not be assembled.
    status: Literal["ok", "error"]
    #: The assembled response document (already pruned by the render path).
    document: list[Any] = Field(default_factory=list)
    row_count: int = 0
    error: str | None = None


# ---------------------------------------------------------------------------
# /api/input-cache
# ---------------------------------------------------------------------------


class _StrictInputCacheModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InputCacheSourceRequest(_StrictInputCacheModel):
    """One input node's source: a Data Input's config, or a structured API Input's.

    A structured API Input (JSON, JSONL, NDJSON, XML with a v2 ``tables``
    schema) is one snapshot per emitting table; its requests act on every
    table of the node together. ``node_type`` says how the source is read, so a
    Workbench Input's tables, read as a Quote Input's, are sent as ``apiInput``.
    """

    schema_version: Literal[1] = 1
    node_type: Literal["dataInput", "apiInput"] = "dataInput"
    config: dict[BoundedName, Any] = Field(max_length=MAX_REQUEST_ITEMS)


class InputCacheBuildRequest(InputCacheSourceRequest):
    """Start or join a snapshot build; the server chooses how it is built."""

    refresh: bool = False


class InputCacheBuildResponse(_StrictInputCacheModel):
    schema_version: Literal[1] = 1
    job_id: str
    identity_digest: str
    # ``blocked``: *job_id* is a build this request may not join (a build being
    # cancelled, or an ordinary build for a forced request); wait for it to end
    # without owning it, then ask again.
    status: Literal["running", "blocked"]
    joined: bool
    # Whether the build *job_id* names re-reads the source (``refresh``).
    forced: bool
    # How the server builds it: ``bounded`` streams in a lazy sink,
    # ``admitted_eager`` reads eagerly inside a hard-capped worker.
    build_class: Literal["bounded", "admitted_eager"]


class InputCacheProgress(_StrictInputCacheModel):
    phase: Literal["queued", "building", "publishing", "completed", "failed", "cancelled"]
    rows: int = Field(default=0, ge=0)
    batches: int = Field(default=0, ge=0)
    bytes: int = Field(default=0, ge=0)
    elapsed_seconds: float = Field(default=0.0, ge=0)


class InputCacheGenerationPayload(_StrictInputCacheModel):
    generation_id: str
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)
    columns: dict[str, str]
    size_bytes: int = Field(ge=0)
    created_at: float
    build_class: Literal["bounded", "admitted_eager", "unsupported"]


class InputCacheTableStatus(_StrictInputCacheModel):
    """One emitting table of a structured API Input and its own snapshot."""

    label: str
    identity_digest: str
    state: Literal["missing", "building", "ready", "corrupt", "failed"]
    freshness: Literal["fresh", "stale", "unknown"]
    generation: InputCacheGenerationPayload | None = None


class InputCacheSnapshotStatusResponse(_StrictInputCacheModel):
    """A Data Input's snapshot, or a structured API Input's tables together.

    For an API Input, ``identity_digest`` names the node's set of tables,
    ``state`` and ``freshness`` summarise them (ready only when every table
    is), ``generation`` is ``None``, and ``tables`` lists each one; a Data
    Input has no ``tables``.
    """

    schema_version: Literal[1] = 1
    identity_digest: str
    state: Literal["missing", "building", "ready", "corrupt", "failed"]
    freshness: Literal["fresh", "stale", "unknown"]
    generation: InputCacheGenerationPayload | None = None
    tables: list[InputCacheTableStatus] | None = None


class InputCacheJobStatusResponse(_StrictInputCacheModel):
    schema_version: Literal[1] = 1
    job_id: str
    identity_digest: str
    status: JobStatus
    terminal_reason: str | None = None
    message: str = ""
    refresh: bool
    build_class: Literal["bounded", "admitted_eager", "unsupported"]
    progress: InputCacheProgress
    snapshot: InputCacheSnapshotStatusResponse | None = None
    error_code: str | None = None


class InputCacheCancelResponse(_StrictInputCacheModel):
    schema_version: Literal[1] = 1
    job_id: str
    cancellation_requested: bool
    status: JobStatus


# ---------------------------------------------------------------------------
# /api/explore
# ---------------------------------------------------------------------------


ExploreColumnKind = Literal["Numeric", "Text", "Temporal", "Boolean", "Nested", "Other"]


class ExploreHistogramBin(BaseModel):
    # Integer columns report exact integer boundaries; a float would round
    # large identifiers together.
    start: int | float
    end: int | float
    count: int


class ExploreHistogram(BaseModel):
    """Equal-width bins over a numeric column's finite values.

    ``ok``: ``bins`` holds up to ``HISTOGRAM_BIN_COUNT`` equal-width bins
    spanning the finite minimum to maximum, each ``[start, end)`` except the
    last, which includes its end. Integer columns have integer boundaries and,
    when their range is narrower than the bin count, one bin per value.
    ``constant``: every finite value is equal, so there is one bin with
    ``start == end``. ``empty``: no finite values. ``skipped``: the column is
    past the profile's histogram column limit (``column_limit``; nothing was
    computed) or an integer column with values beyond 2**53 - 1
    (``integer_precision``), whose boundaries a browser would round together.
    Null, NaN and infinite values never enter a bin; ``non_finite_count``
    counts the NaN and infinite ones.
    """

    status: Literal["ok", "constant", "empty", "skipped"]
    bins: list[ExploreHistogramBin]
    finite_count: int | None
    non_finite_count: int | None
    skipped_reason: Literal["column_limit", "integer_precision"] | None = None


class ExploreColumnStat(BaseModel):
    """Per-column stats captured at Explore cache-materialisation time.

    Missingness is reported as a three-way split rather than a valid/invalid
    dichotomy: ``null_count`` (absent values), ``nan_count`` (float NaN — an
    invalid-numeric value that a stream unable to distinguish string from int
    materialises for non-numeric input), and everything else is valid. Polars
    ``null_count`` ignores NaN, so an all-NaN float column would otherwise look
    fully populated. ``nan_count`` is None for non-float dtypes (not
    applicable), mirroring ``zero_count``/``negative_count`` on non-numeric
    columns.

    ``distinct_count`` counts distinct non-null values (the null bucket is
    excluded) and may be None when the dtype is not hashable (Object columns),
    in which case the UI renders an em-dash.
    """

    name: str
    dtype: str
    kind: ExploreColumnKind
    null_count: int
    nan_count: int | None = None
    distinct_count: int | None
    min_value: str | None = None
    p25_value: str | None = None
    median_value: str | None = None
    mean_value: str | None = None
    p75_value: str | None = None
    max_value: str | None = None
    std_value: str | None = None
    zero_count: int | None = None
    negative_count: int | None = None
    unique_ratio: float | None = None
    is_high_cardinality: bool = False
    is_identifier_candidate: bool = False
    text_min_length: int | None = None
    text_mean_length: float | None = None
    text_max_length: int | None = None
    temporal_span: str | None = None
    # None for non-numeric columns.
    histogram: ExploreHistogram | None = None


class ExploreDistinctValueCount(BaseModel):
    value: str | None
    count: int


class ExploreCategoricalColumnProfile(BaseModel):
    field: str
    distinct_count: int | None
    expandable: bool = False
    values_truncated: bool = False
    values: list[ExploreDistinctValueCount] = Field(default_factory=list)


class ExploreDataQualityIssue(BaseModel):
    severity: Literal["warning", "danger"]
    label: str
    detail: str


class ExploreDataQualitySummary(BaseModel):
    issue_count: int = 0
    issues: list[ExploreDataQualityIssue] = Field(default_factory=list)
    duplicate_row_count: int | None = None
    duplicate_ratio: float | None = None


class ExploreOverviewSummary(BaseModel):
    data_quality: ExploreDataQualitySummary = Field(default_factory=ExploreDataQualitySummary)
    categorical_summary: list[ExploreCategoricalColumnProfile] = Field(default_factory=list)


NodeDataPointKind = Literal["data_input", "api_input_table", "node_output"]
NodeDataPointState = Literal["current", "stale", "partial", "missing", "building", "corrupt"]
NodeDataColumns = list[str] | Literal["all"]


class NodeDataRequest(EditorSampleRequest, NodeTargetRequest, DocumentRequest):
    """Name a consumer node by address; the service resolves the data point it reads."""

    graph: Graph
    source: BoundedName = "live"


class NodeDataRunRequest(NodeDataRequest):
    refresh: bool = False


class NodeDataPointRef(BaseModel):
    producer_node_id: RuntimeNodeKey
    port_label: str | None = None


class NodeDataGeneration(BaseModel):
    """The node-output generation a slot currently holds for the consumer's signature."""

    generation_id: str
    columns: NodeDataColumns
    row_count: int
    column_count: int
    size_bytes: int
    retention: Literal["pinned", "automatic"]
    fresh: bool
    created_at: float


class NodeDataJob(BaseModel):
    job_id: str
    progress: float = 0.0
    message: str = ""


class NodeDataPointResponse(BaseModel):
    """A consumer's data point. It names its consumer and producer by runtime key, each
    addressed in ``node_addresses`` (specs/server-api/low-level.md, "Node addresses"), so
    every answer carrying a point addresses them."""

    consumer_node_id: RuntimeNodeKey
    point: NodeDataPointRef
    slot_key: str
    kind: NodeDataPointKind
    state: NodeDataPointState
    demand: NodeDataColumns
    data_version: str | None = None
    row_count: int | None = None
    size_bytes: int | None = None
    retention: Literal["pinned", "automatic"] | None = None
    generation: NodeDataGeneration | None = None
    job: NodeDataJob | None = None
    reads_directly: bool = False
    build_endpoint: str | None = None
    clear_endpoint: str | None = None
    node_addresses: dict[str, NodeAddressEntry]


class NodeDataRunResponse(BaseModel):
    status: Literal["started", "joined", "completed", "delegated"]
    job_id: str | None = None
    cached: bool = False
    message: str = ""
    point: NodeDataPointResponse


class NodeDataProfile(BaseModel):
    """Per-column statistics and overview summary of one data version of a point."""

    row_count: int
    column_count: int
    columns: list[ExploreColumnStat] = Field(default_factory=list)
    overview_summary: ExploreOverviewSummary = Field(default_factory=ExploreOverviewSummary)
    data_version: str
    generated_at: float


class NodeDataProfileResponse(BaseModel):
    status: Literal["completed", "started", "joined", "cache_required"]
    job_id: str | None = None
    message: str = ""
    result: NodeDataProfile | None = None
    point: NodeDataPointResponse


class NodeDataStatusResponse(BaseModel):
    status: JobStatus
    progress: float = 0.0
    message: str = ""
    terminal_reason: str | None = None
    error: str | None = None
    error_code: str | None = None
    error_detail: ExecutionMemoryLimitErrorPayload | dict[str, Any] | str | None = None
    execution_metrics: ExecutionMetricsPayload | None = None
    generation_id: str | None = None
    outcome: Literal["published", "superseded"] | None = None
    profile: NodeDataProfile | None = None


class NodeDataClearResponse(BaseModel):
    status: Literal["cleared", "delegated"]
    point: NodeDataPointResponse


# ---------------------------------------------------------------------------
# /api/cache
# ---------------------------------------------------------------------------


class CacheNodesRequest(EditorSampleRequest, DocumentRequest):
    """The graph whose nodes to report on, and the source they are read for."""

    model_config = ConfigDict(extra="forbid")

    graph: Graph
    source: BoundedName = "live"


class CacheNodeEntry(BaseModel):
    """One node of the graph: what it reads now, and what it holds on disk.

    ``state`` and ``row_count`` describe the generation the node would read
    for its own column demand; ``generations`` and ``size_bytes`` are what the
    store holds for that node and source across every signature, which is what
    the node actually holds on disk.
    """

    model_config = ConfigDict(extra="forbid")

    node_id: RuntimeNodeKey
    kind: NodeDataPointKind | None = None
    state: NodeDataPointState | None = None
    reads_directly: bool = False
    # The node this one reads from, when that is another node. Its cache is
    # reported on *its* row, so this node's size stays empty rather than
    # repeating a figure that would then sum to more than the store holds.
    reads_from: RuntimeNodeKey | None = None
    # Other nodes resolving to the same input snapshot — two Data Inputs with
    # one configuration, or one submodel instantiated twice. Every sharer names
    # the others, and exactly one of them carries the bytes: the one with a
    # size. One identity, one set of bytes, whichever row you read first.
    shares_snapshot_with: list[RuntimeNodeKey] = Field(default_factory=list)
    row_count: int | None = None
    generations: int = Field(default=0, ge=0)
    size_bytes: int = Field(default=0, ge=0)
    newest_created_at: float | None = None
    #: How long the newest generation took to cache; absent when the store
    #: holds a generation published before that was recorded.
    build_seconds: float | None = None
    #: The store identities this row is responsible for, and therefore what
    #: clearing this row clears. Empty when the row carries nothing.
    identity_digests: list[NonBlankStr] = Field(default_factory=list)
    retention: Literal["pinned", "automatic"] | None = None
    # Why this node has no point at all — unwired Banding, say. Never an
    # internal error: an unreportable node is a row, not a failed request.
    unavailable_reason: str | None = None


class CacheSnapshotOwner(BaseModel):
    """The node a cached snapshot was written for, as it recorded it then: its address, its
    authored label and its occurrence's label. Never resolved against today's graph."""

    model_config = ConfigDict(extra="forbid")

    occurrence: str | None
    occurrence_label: str | None
    node_id: str
    label: str


class CacheOwnerEntry(BaseModel):
    """Cached data not attributed to any node of the graph as it stands.

    A node that was deleted or renamed, a node's data for another source or
    another pipeline, or an input snapshot whose Data Input no longer reads it.
    Each still occupies the budget, so each is named: a node's data by the
    owner it recorded (``owner``) and its pipeline, an input snapshot by its
    path or table.
    """

    model_config = ConfigDict(extra="forbid")

    bucket: Literal["node_output", "input"]
    #: The owner's recorded label; the source's path or table for an input snapshot,
    #: and the slot's key for node data published before owners were recorded.
    label: NonBlankStr
    #: The pipeline file the node belonged to, relative to the project when it is in it.
    pipeline: str | None
    owner: CacheSnapshotOwner | None
    source: str | None = None
    generations: int = Field(ge=0)
    row_count: int | None = None
    size_bytes: int = Field(ge=0)
    newest_created_at: float | None = None
    build_seconds: float | None = None
    identity_digests: list[NonBlankStr] = Field(default_factory=list)


class CacheClearRequest(BaseModel):
    """The identities to clear, as a report's row reported them."""

    model_config = ConfigDict(extra="forbid")

    digests: list[BoundedName] = Field(min_length=1, max_length=MAX_REQUEST_ITEMS)


class CacheClearResponse(BaseModel):
    """What the clear actually removed, which is never assumed from the request.

    A digest the store does not hold is reported as not cleared rather than
    failing the request: a row acted on from a report a moment out of date is
    an ordinary race, not an error.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    cleared: list[NonBlankStr]
    freed_bytes: int = Field(ge=0)


class CacheUsageResponse(BaseModel):
    """The snapshot store's size, and its automatic captures against their budget.

    Only node-output captures no pin protects count toward the budget; input
    snapshots and explicit builds are kept until the user clears them.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    total_bytes: int = Field(ge=0)
    automatic_bytes: int = Field(ge=0)
    automatic_budget_bytes: int = Field(ge=0)


class CacheNodesResponse(BaseModel):
    """Every node of the graph, and everything else the store holds. Its rows name the
    graph's nodes by runtime key, each addressed in ``node_addresses``; what the graph no
    longer holds is described by what it recorded (``other``)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    source: str
    nodes: list[CacheNodeEntry]
    other: list[CacheOwnerEntry]
    unattributed_generations: int = Field(ge=0)
    unattributed_bytes: int = Field(ge=0)
    # Identities whose provider marker does not classify. Admission charges
    # each to BOTH budgets, so this is what explains a usage report that
    # exceeds the sum of the entries above.
    unmarked_identities: int = Field(ge=0)
    node_addresses: dict[str, NodeAddressEntry]


ExplorePivotMemberKind = Literal[
    "null",
    "string",
    "boolean",
    "integer",
    "float",
    "nan",
    "date",
    "datetime",
    "time",
    "decimal",
]
ExplorePivotAggregation = Literal[
    "sum", "count", "average", "min", "max", "median", "distinct_count", "formula"
]


class ExplorePivotFailure(BaseModel):
    reason_code: str
    message: str
    remediation: str
    dimensions: dict[str, str | int] = Field(default_factory=dict)


class ExplorePivotMemberKey(BaseModel):
    kind: ExplorePivotMemberKind
    value: str | float | int | bool | None


class ExplorePivotMemberOption(BaseModel):
    key: ExplorePivotMemberKey
    label: str
    count: int = Field(ge=0)


class ExplorePivotValueIdentity(BaseModel):
    id: str
    field: str
    aggregation: ExplorePivotAggregation


class ExplorePivotPath(BaseModel):
    members: list[ExplorePivotMemberKey] = Field(default_factory=list)
    is_grand_total: bool = False


class ExplorePivotCell(BaseModel):
    row_index: int = Field(ge=0)
    column_index: int = Field(ge=0)
    value_id: str
    value: str | float | int | bool | None = None


class ExplorePivotResult(BaseModel):
    """A pivot's matrix. It is keyed by the data point it read, which several Explore nodes
    can share, so it names no node; the browser keeps it by the request's result key."""

    version: Literal[1] = 1
    pivot_id: str
    source: str = "live"
    data_version: str
    calculation_key: str
    row_fields: list[str] = Field(default_factory=list)
    column_fields: list[str] = Field(default_factory=list)
    values: list[ExplorePivotValueIdentity] = Field(default_factory=list)
    row_paths: list[ExplorePivotPath] = Field(default_factory=list)
    column_paths: list[ExplorePivotPath] = Field(default_factory=list)
    cells: list[ExplorePivotCell] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    generated_at: float = 0.0
    execution_metrics: ExecutionMetricsPayload | None = None


class ExplorePivotRunRequest(EditorSampleRequest, NodeTargetRequest, DocumentRequest):
    graph: Graph
    pivot: dict[BoundedName, Any] = Field(max_length=MAX_REQUEST_ITEMS)
    source: BoundedName = "live"


class ExplorePivotRunResponse(BaseModel):
    status: Literal["started", "completed", "cache_required"]
    job_id: str | None = None
    cached: bool = False
    message: str = ""
    result: ExplorePivotResult | None = None
    failure: ExplorePivotFailure | None = None


class ExplorePivotStatusResponse(BaseModel):
    status: JobStatus
    progress: float = 0.0
    message: str = ""
    result: ExplorePivotResult | None = None
    failure: ExplorePivotFailure | None = None
    terminal_reason: str | None = None
    execution_metrics: ExecutionMetricsPayload | None = None


# ---------------------------------------------------------------------------
# /api/banding
# ---------------------------------------------------------------------------


class BandingStatsRequest(EditorSampleRequest, NodeTargetRequest, DocumentRequest):
    """Statistics for one banding factor over the whole dataset its node reads.

    The factor is the one in the editor rather than the one in the saved graph,
    so counts follow what the user is editing; the node only says which data
    point to read.
    """

    graph: Graph
    factor: dict[BoundedName, Any] = Field(max_length=MAX_REQUEST_ITEMS)
    source: BoundedName = "live"
    histogram_bins: int = Field(default=40, ge=1, le=200)
    value_limit: int = Field(default=500, ge=1, le=10_000)


class BandingHistogramBin(BaseModel):
    """One `[lower, upper)` interval of a numeric distribution, the last closed."""

    lower: float
    upper: float
    count: int = Field(ge=0)


class BandingValueCount(BaseModel):
    """One categorical value, as the text execution matches it by."""

    value: str
    count: int = Field(ge=0)


class BandingStatsResponse(BaseModel):
    """Whole-dataset statistics for one factor, or why there are none."""

    status: Literal["ok", "cache_required"]
    point: NodeDataPointResponse
    data_version: str | None = None
    total_rows: int = 0
    null_count: int = 0
    # Numeric modes only: values no bin can hold, and the extent of those it can.
    non_finite_count: int | None = None
    minimum: float | None = None
    maximum: float | None = None
    bins: list[BandingHistogramBin] = Field(default_factory=list)
    # Categorical mode only.
    values: list[BandingValueCount] = Field(default_factory=list)
    distinct_count: int | None = None
    other_count: int | None = None
    # Both modes, when the factor has rules: counts aligned to the user's rules.
    rule_counts: list[int] = Field(default_factory=list)
    unmatched_count: int | None = None


# ---------------------------------------------------------------------------
# /api/rating
# ---------------------------------------------------------------------------


class RatingLevelsRequest(EditorSampleRequest, NodeTargetRequest, DocumentRequest):
    """The levels of raw rating factor columns over the whole dataset.

    The node says which data point to read; the columns are the ones the editor
    needs levels for, which is the factors its tables actually rate on rather
    than every column that could be one.
    """

    graph: Graph
    # Each column is one pass over the data, so the request is bounded; the
    # editor asks for the factors in use, which is far fewer than this.
    columns: list[BoundedName] = Field(min_length=1, max_length=100)
    source: BoundedName = "live"
    value_limit: int = Field(default=1000, ge=1, le=10_000)


class RatingLevelValue(BaseModel):
    """One level, keyed the way the rating lookup keys it."""

    value: str
    count: int = Field(ge=0)


class RatingLevelColumn(BaseModel):
    """What one column offers as rating levels.

    `distinct_count` counts the levels that could be chosen — neither missing
    nor blank — so it is the number `values` would hold without the cap.
    """

    column: str
    values: list[RatingLevelValue] = Field(default_factory=list)
    distinct_count: int = 0
    null_count: int = 0


class RatingLevelsResponse(BaseModel):
    """Whole-dataset levels for the columns asked about, or why there are none."""

    status: Literal["ok", "cache_required"]
    point: NodeDataPointResponse
    data_version: str | None = None
    total_rows: int = 0
    columns: list[RatingLevelColumn] = Field(default_factory=list)


EXPLORE_RELATIONSHIP_FEATURE_LIMIT = 50
EXPLORE_KEY_COLUMN_LIMIT = 8


class ExploreRelationshipsRequest(NodeDataRequest):
    """Target relationships and a key check over the data point an Explore node reads. The
    node is ``target``; the column the features are related to is ``target_column``."""

    target_column: BoundedName | None = None
    weight: BoundedName | None = None
    features: list[BoundedName] = Field(
        default_factory=list, max_length=EXPLORE_RELATIONSHIP_FEATURE_LIMIT
    )
    key_columns: list[BoundedName] = Field(
        default_factory=list, max_length=EXPLORE_KEY_COLUMN_LIMIT
    )
    level_limit: int = Field(default=12, ge=2, le=50)


class ExploreRelationshipLevel(BaseModel):
    label: str
    kind: Literal["value", "bin", "missing", "other"]
    rows: int
    weight: float
    target_mean: float | None


class ExploreRelationship(BaseModel):
    feature: str
    kind: Literal["numeric", "categorical"]
    strength: float
    levels: list[ExploreRelationshipLevel]
    levels_truncated: bool


class ExploreKeyCheck(BaseModel):
    columns: list[str]
    rows: int
    distinct_keys: int
    duplicate_rows: int
    null_key_rows: int
    unique: bool


class ExploreRelationshipsResponse(BaseModel):
    status: Literal["ok", "cache_required"]
    point: NodeDataPointResponse
    data_version: str | None = None
    total_rows: int = 0
    target: str | None = None
    weight: str | None = None
    used_rows: int = 0
    relationships: list[ExploreRelationship] = Field(default_factory=list)
    key_check: ExploreKeyCheck | None = None


class ExplorePivotMembersRequest(EditorSampleRequest, NodeTargetRequest, DocumentRequest):
    graph: Graph
    field: BoundedName
    source: BoundedName = "live"
    search: BoundedName | None = None


class ExplorePivotMembersResponse(BaseModel):
    status: Literal["ok", "cache_required", "error"]
    field: str | None = None
    members: list[ExplorePivotMemberOption] = Field(default_factory=list)
    failure: ExplorePivotFailure | None = None


# ---------------------------------------------------------------------------
# /api/files
# ---------------------------------------------------------------------------


class FileItem(BaseModel):
    name: str
    path: str
    type: Literal["file", "directory"]
    size: int | None = None


class BrowseFilesResponse(BaseModel):
    dir: str
    items: list[FileItem]


# ---------------------------------------------------------------------------
# /api/project-files
# ---------------------------------------------------------------------------

#: The Files panels' two places: the pipeline folder's versioned ``files/``, and the
#: project root's local ``files/`` (its ``data/`` and ``outputs/``).
ProjectFilePlace = Literal["pipeline", "local"]


class ProjectFileEntry(BaseModel):
    """A file or folder in a Files panel listing; ``path`` is relative to its place.

    ``modified`` is in seconds since the epoch, and absent for a known folder that does not
    exist yet. ``revision`` (size and nanosecond mtime) is what a replace or delete names.
    ``status`` marks a pipeline-place file version history does not hold as it is: ``new``
    (no committed version), ``changed`` (edited since it was committed) or ``ignored``.
    """

    name: str
    path: str
    kind: Literal["file", "folder"]
    size: int | None = None
    modified: float | None = None
    revision: str | None = None
    status: Literal["new", "changed", "ignored"] | None = None


class ProjectFolderResponse(BaseModel):
    """One folder of a place; ``root`` is the place's folder relative to the project."""

    place: ProjectFilePlace
    path: str
    root: str
    writable: bool
    entries: list[ProjectFileEntry]


class ProjectFileWriteResponse(SaveCapture):
    """A written file, with the save-ledger capture of a pipeline-place write."""

    path: str
    size: int
    revision: str
    replaced: bool
    status: Literal["new", "changed", "ignored"] | None = None


class ProjectFileDeleteResponse(SaveCapture):
    """A deleted file, with the save-ledger capture of a pipeline-place delete."""

    path: str


# ---------------------------------------------------------------------------
# /api/schema
# ---------------------------------------------------------------------------


class SchemaResponse(BaseModel):
    path: str
    columns: list[ColumnInfo]
    row_count: int | None = None
    row_count_estimated: bool = False
    column_count: int
    preview: list[dict[str, Any]] = Field(default_factory=list)


class ModelFileInspectionResponse(BaseModel):
    """What a project model file scores as (``GET /api/model-file``)."""

    model_path: str
    flavor: str
    label: str
    task: Literal["regression", "classification"] | None
    features: list[str]
    categorical_features: list[str]
    offset_column: str | None
    offset_link: Literal["log", "identity"] | None
    contract_path: str | None


class ReadJsonRequest(BaseModel):
    path: BoundedPath


class ReadJsonResponse(RootModel[dict[str, Any]]):
    """Raw JSON object payload read from disk."""


# ---------------------------------------------------------------------------
# /api/pipelines (list)
# ---------------------------------------------------------------------------


class PipelineSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    file: str
    node_count: int = 0
    load_status: PipelineLoadStatus
    diagnostic_count: int = Field(default=0, ge=0)


# ---------------------------------------------------------------------------
# /api/databricks/*
# ---------------------------------------------------------------------------


class WarehouseItem(BaseModel):
    id: str
    name: str
    http_path: str
    state: str
    size: str = ""
    serverless: bool = False


class WarehouseListResponse(BaseModel):
    warehouses: list[WarehouseItem]


class CatalogItem(BaseModel):
    name: str
    comment: str = ""


class CatalogListResponse(BaseModel):
    catalogs: list[CatalogItem]


class SchemaItem(BaseModel):
    name: str
    comment: str = ""


class SchemaListResponse(BaseModel):
    schemas: list[SchemaItem]


class TableItem(BaseModel):
    name: str
    full_name: str
    table_type: str = ""
    comment: str = ""


class TableListResponse(BaseModel):
    tables: list[TableItem]


# ---------------------------------------------------------------------------
# /api/json-cache/infer
# ---------------------------------------------------------------------------


class JsonCacheInferRequest(BaseModel):
    """Request body for ``POST /api/json-cache/infer`` — sniff a v2 schema
    mapping from a JSON/JSONL file. Used by the ApiInputEditor's *Infer
    Tables* button so the user gets a sensible starting structure without
    hand-typing column paths.

    ``sample_size`` is ``None`` by default — types are inferred across the
    whole file so a value that appears late (e.g. a float in an otherwise
    integer column) widens the inferred type instead of being missed and
    then crashing the strict build. Pass an int to cap the scan on very
    large files (the build still reads every record, so a past-sample
    mismatch fails loud with a clear error rather than silently).
    """

    path: BoundedPath
    sample_size: int | None = None


class JsonCacheInferResponse(BaseModel):
    """v2-shaped inference output: a list of table specs to merge into
    the apiInput's config. Caller stitches in the apiInput's existing
    ``path`` and ``contract`` metadata.
    """

    tables: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# /api/utility
# ---------------------------------------------------------------------------


class UtilityFileItem(BaseModel):
    name: str
    module: str  # e.g. "features" (stem, no .py)


class UtilityListResponse(BaseModel):
    files: list[UtilityFileItem]


class UtilityReadResponse(BaseModel):
    name: str
    module: str
    content: str
    # The revision an update or delete of this file must send (``file_revision``).
    revision: str


class UtilityWriteRequest(BaseModel):
    content: BoundedText
    # The revision the edit was made against: a file changed since is refused (412).
    revision: BoundedName


class UtilityCreateRequest(BaseModel):
    # Pattern validation lives in ``_validate_module_name`` so bad names
    # surface as a 400 with a flat string ``detail`` rather than the
    # structured-list body that Pydantic ``Field(pattern=)`` would produce
    # via FastAPI's 422 handler; only the length is the model's.
    name: str = Field(max_length=UTILITY_MODULE_NAME_MAX)  # filename without .py
    content: BoundedText = ""


class UtilityWriteResponse(SaveCapture):
    """A written utility file, with its new revision and its save-ledger capture."""

    status: str = "ok"
    name: str = ""
    module: str = ""
    import_line: str = ""  # e.g. "from utility.features import *"
    # The file as the save left it, a project hook's rewrite included, and its revision.
    content: str
    revision: str


class UtilityDeleteResponse(SaveCapture):
    """A deleted utility file, with the save-ledger capture of its removal."""

    status: str = "ok"
    module: str


# ---------------------------------------------------------------------------
# /api/submodel/*
# ---------------------------------------------------------------------------


class CreateSubmodelRequest(DocumentRequest):
    name: BoundedName
    node_ids: list[BoundedName] = Field(max_length=MAX_REQUEST_ITEMS)
    graph: Graph
    preamble: BoundedText = ""
    preserved_blocks: list[BoundedText] = Field(default_factory=list, max_length=MAX_REQUEST_ITEMS)
    source_file: BoundedPath = ""
    base_revision: RevisionToken
    pipeline_name: BoundedName = "main"
    pipeline_description: BoundedText | None = None


class MovedNode(BaseModel):
    """A node a graph change moved: its scope and id in the request and in the answer.

    A scope is a submodel definition's id, ``None`` for the pipeline's own nodes. The editor
    finds a moved node's saved baseline through it (codegen high-level, "Which parts a
    request reads")."""

    model_config = ConfigDict(extra="forbid")

    from_submodel: str | None
    from_node_id: str
    to_submodel: str | None
    to_node_id: str


class CreateSubmodelResponse(BaseModel):
    status: str = "ok"
    submodel_file: str = ""
    parent_file: str = ""
    source_revision: RevisionToken
    graph: Graph = Field(default_factory=Graph)
    #: Each selected node, moved into the new definition.
    moved: list[MovedNode]


class CreateNodeInstanceRequest(DocumentRequest):
    node_id: BoundedName = Field(min_length=1)
    graph: Graph
    preamble: BoundedText = ""
    preserved_blocks: list[BoundedText] = Field(default_factory=list, max_length=MAX_REQUEST_ITEMS)
    source_file: BoundedPath = ""
    base_revision: RevisionToken
    pipeline_name: BoundedName = "main"
    pipeline_description: BoundedText | None = None


class CreateNodeInstanceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = "ok"
    graph: Graph
    owner_name: str
    instance_name: str
    definition_id: str
    source_revision: RevisionToken
    #: The node, moved into the new definition.
    moved: list[MovedNode]


class DissolveSubmodelRequest(DocumentRequest):
    """Request to dissolve a submodel occurrence back into parent nodes."""

    # instance_id is the occurrence's node id, which is its name.
    instance_id: BoundedName = Field(
        description="The occurrence's node id, which is its name.",
    )

    @field_validator("instance_id")
    @classmethod
    def _validate_target_identity(cls, value: str) -> str:
        if not value or value != value.strip():
            raise ValueError("Dissolve target identity must be non-empty and unpadded.")
        return value

    graph: Graph
    preamble: BoundedText = ""
    preserved_blocks: list[BoundedText] = Field(default_factory=list, max_length=MAX_REQUEST_ITEMS)
    source_file: BoundedPath = ""
    base_revision: RevisionToken
    pipeline_name: BoundedName = "main"
    pipeline_description: BoundedText | None = None


class DissolveSubmodelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = "ok"
    graph: Graph = Field(default_factory=Graph)
    source_revision: RevisionToken
    instance_id: str
    definition_id: str
    #: Each of the definition's nodes, moved to the pipeline under its runtime id.
    moved: list[MovedNode]


class SubmodelGraphResponse(BaseModel):
    status: str = "ok"
    submodel_name: str
    definition_id: str
    submodel_file: str
    graph: Graph = Field(default_factory=Graph)


# ---------------------------------------------------------------------------
# /api/modelling/*
# ---------------------------------------------------------------------------


class TrainRequest(NodeTargetRequest, DocumentRequest):
    graph: Graph
    source: BoundedName = "live"


TrainingFeatureSelectionMode = Literal["explicit", "glm_terms"]
TrainingFeatureExclusionReason = Literal[
    "target",
    "weight",
    "offset",
    "fold",
    "identifier",
    "evaluation",
    "not_selected",
    "not_in_formula",
]


class TrainingFeatureNameCollectionPayload(BaseModel):
    state: Literal["available", "truncated"]
    total_count: int = Field(ge=0)
    items: list[str] = Field(max_length=128)

    @model_validator(mode="after")
    def _validate_collection(self) -> TrainingFeatureNameCollectionPayload:
        _validate_diagnostic_collection(
            state=self.state,
            total_count=self.total_count,
            items=self.items,
            cap=128,
        )
        if len(self.items) != len(set(self.items)):
            raise ValueError("training feature names must be unique")
        return self


class TrainingFeatureColumnReasonPayload(BaseModel):
    column: str
    reason: TrainingFeatureExclusionReason


class TrainingFeatureColumnReasonCollectionPayload(BaseModel):
    state: Literal["available", "truncated"]
    total_count: int = Field(ge=0)
    items: list[TrainingFeatureColumnReasonPayload] = Field(max_length=128)

    @model_validator(mode="after")
    def _validate_collection(self) -> TrainingFeatureColumnReasonCollectionPayload:
        _validate_diagnostic_collection(
            state=self.state,
            total_count=self.total_count,
            items=self.items,
            cap=128,
        )
        columns = [item.column for item in self.items]
        if len(columns) != len(set(columns)):
            raise ValueError("training feature column reasons must be unique")
        return self


class TrainingFeatureSelectionDiagnosticPayload(BaseModel):
    schema_version: Literal[1] = 1
    mode: TrainingFeatureSelectionMode
    feature_count: int = Field(ge=0)
    detail_state: Literal["available", "truncated"]
    features: TrainingFeatureNameCollectionPayload
    retained_metadata: TrainingFeatureColumnReasonCollectionPayload
    excluded_columns: TrainingFeatureColumnReasonCollectionPayload

    @model_validator(mode="after")
    def _validate_selection(self) -> TrainingFeatureSelectionDiagnosticPayload:
        if self.feature_count != self.features.total_count:
            raise ValueError("feature_count must equal features.total_count")
        expected = (
            "truncated"
            if "truncated"
            in {
                self.features.state,
                self.retained_metadata.state,
                self.excluded_columns.state,
            }
            else "available"
        )
        if self.detail_state != expected:
            raise ValueError("detail_state must equal the worst child collection state")
        return self


def _strict_finite_metric_mapping(value: Any, *, field: str) -> dict[str, float]:
    if not isinstance(value, dict) or not value:
        raise ValueError(f"{field} must be a non-empty object")
    metrics: dict[str, float] = {}
    for name, raw_value in value.items():
        if not isinstance(name, str) or not name:
            raise ValueError(f"{field} names must be non-empty strings")
        if (
            isinstance(raw_value, bool)
            or not isinstance(raw_value, int | float)
            or not math.isfinite(float(raw_value))
        ):
            raise ValueError(f"{field}.{name} must be a finite number")
        metrics[name] = float(raw_value)
    return metrics


class _StrictPublicTrainingPayload(BaseModel):
    """Base class for persisted public training/evaluation artifacts."""

    model_config = ConfigDict(extra="forbid")


def _finite_number(value: Any, *, field: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(float(value))
    ):
        raise ValueError(f"{field} must be a finite number")
    return float(value)


def _finite_json_object(value: Any, *, field: str) -> dict[str, Any]:
    def validate(item: Any, path: str) -> None:
        if item is None or isinstance(item, bool | str | int):
            return
        if isinstance(item, float):
            if not math.isfinite(item):
                raise ValueError(f"{path} must be finite JSON")
            return
        if isinstance(item, list):
            for index, child in enumerate(item):
                validate(child, f"{path}[{index}]")
            return
        if isinstance(item, dict):
            for key, child in item.items():
                if not isinstance(key, str):
                    raise ValueError(f"{path} keys must be strings")
                validate(child, f"{path}.{key}")
            return
        raise ValueError(f"{path} must contain only JSON values")

    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    validate(value, field)
    return value


class EvaluationFitPayload(_StrictPublicTrainingPayload):
    schema_version: Literal[1]
    fit_index: int = Field(strict=True, ge=0, le=9)
    train_rows: int = Field(strict=True, ge=1)
    validation_rows: int = Field(strict=True, ge=1)
    metrics: dict[str, float]
    best_iteration: int | None = Field(default=None, strict=True, ge=0)

    @field_validator("metrics", mode="before")
    @classmethod
    def _validate_metrics(cls, value: Any) -> dict[str, float]:
        return _strict_finite_metric_mapping(value, field="evaluation fit metrics")


class EvaluationMetricSummaryPayload(_StrictPublicTrainingPayload):
    mean: float
    stddev: float = Field(ge=0)
    min: float
    max: float
    fit_count: int = Field(strict=True, ge=1)
    validation_rows: int = Field(strict=True, ge=1)

    @field_validator("mean", "stddev", "min", "max", mode="before")
    @classmethod
    def _validate_finite(cls, value: Any) -> float:
        return _finite_number(value, field="evaluation summary value")


class EvaluationSummaryPayload(_StrictPublicTrainingPayload):
    development_rows: int = Field(strict=True, ge=1)
    test_rows: int = Field(strict=True, ge=0)
    validation_fit_count: int = Field(strict=True, ge=0, le=10)
    development_group_count: int | None = Field(default=None, strict=True, ge=1)
    test_group_count: int | None = Field(default=None, strict=True, ge=0)
    development_date_count: int | None = Field(default=None, strict=True, ge=1)
    test_date_count: int | None = Field(default=None, strict=True, ge=0)


class EvaluationReportPayload(_StrictPublicTrainingPayload):
    """The evaluation run as published; its invariants are checked where the
    plan, results and report artifacts are produced and reloaded
    (``haute.modelling._evaluation``), not here."""

    schema_version: Literal[1]
    strategy: Literal["random", "group", "temporal"]
    validation_method: Literal["none", "single", "cross_validation"]
    validation_fit_count: int = Field(strict=True, ge=0, le=10)
    fit_count: int = Field(strict=True, ge=1, le=201)
    refit_on_development: bool = Field(default=True, strict=True)
    development_rows: int = Field(strict=True, ge=1)
    final_test_rows: int = Field(strict=True, ge=0)
    selection_fits: list[EvaluationFitPayload] = Field(max_length=10)
    selection_metrics: dict[str, EvaluationMetricSummaryPayload]
    plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    results_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    plan_path: str = Field(min_length=1)
    results_path: str = Field(min_length=1)
    report_path: str = Field(min_length=1)
    summary: EvaluationSummaryPayload


class TuningTrialPayload(_StrictPublicTrainingPayload):
    schema_version: Literal[1]
    trial_index: int = Field(strict=True, ge=0, le=199)
    label: Literal["baseline", "sampled"]
    sampled_params: dict[str, Any]
    resolved_params: dict[str, Any]
    fits: list[EvaluationFitPayload] = Field(min_length=1, max_length=10)
    aggregate_metrics: dict[str, float]
    objective: float
    elapsed_seconds: float = Field(ge=0)

    @field_validator("aggregate_metrics", mode="before")
    @classmethod
    def _validate_aggregate_metrics(cls, value: Any) -> dict[str, float]:
        return _strict_finite_metric_mapping(value, field="trial aggregate metrics")

    @field_validator("sampled_params", "resolved_params", mode="before")
    @classmethod
    def _validate_params(cls, value: Any, info: Any) -> dict[str, Any]:
        return _finite_json_object(value, field=info.field_name)

    @field_validator("objective", "elapsed_seconds", mode="before")
    @classmethod
    def _validate_finite(cls, value: Any, info: Any) -> float:
        return _finite_number(value, field=info.field_name)


class TuningReportPayload(_StrictPublicTrainingPayload):
    """The tuning study as published; its invariants are checked where the
    plan, trials and report artifacts are produced and reloaded
    (``haute.modelling._tuning``), not here."""

    schema_version: Literal[1]
    plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    trials_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    evaluation_plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    metric: str = Field(min_length=1)
    direction: Literal["maximize", "minimize"]
    baseline_objective: float
    winner_trial_index: int = Field(strict=True, ge=0, le=199)
    winner_objective: float
    improvement: float = Field(ge=0)
    best_sampled_params: dict[str, Any]
    final_params: dict[str, Any]
    #: Absent for a fixed-budget family (EBM), whose refit reuses the winning budget.
    final_tree_count: int | None = Field(default=None, strict=True, ge=1)
    trial_count: int = Field(strict=True, ge=5, le=50)
    trial_fit_count: int = Field(strict=True, ge=5, le=200)
    total_fit_count: int = Field(strict=True, ge=6, le=201)
    trials: list[TuningTrialPayload] = Field(min_length=5, max_length=50)
    plan_path: str = Field(min_length=1)
    trials_path: str = Field(min_length=1)
    report_path: str = Field(min_length=1)

    @field_validator("baseline_objective", "winner_objective", "improvement", mode="before")
    @classmethod
    def _validate_finite(cls, value: Any, info: Any) -> float:
        return _finite_number(value, field=info.field_name)

    @field_validator("best_sampled_params", "final_params", mode="before")
    @classmethod
    def _validate_params(cls, value: Any, info: Any) -> dict[str, Any]:
        return _finite_json_object(value, field=info.field_name)


class GpuFamilyStatus(BaseModel):
    """Whether one family can train on a GPU in this server process."""

    model_config = ConfigDict(extra="forbid")

    available: bool
    detail: str
    device: str | None = None


class ModellingGpuStatusResponse(BaseModel):
    """GPU training capability per GPU-capable family (XGBoost CUDA)."""

    model_config = ConfigDict(extra="forbid")

    xgboost: GpuFamilyStatus


class FitEvidencePayload(BaseModel):
    """The final fit's thread allotment, round ceiling, fitted rounds, and stop reason."""

    model_config = ConfigDict(extra="forbid")

    threads: int = Field(strict=True, ge=1)
    rounds_configured: int | None = Field(default=None, strict=True, ge=1)
    rounds_fitted: int | None = Field(default=None, strict=True, ge=0)
    stopping_reason: Literal["none", "validation", "native_exhaustion"] | None = None
    #: EBM's native best_iteration_: term updates per boosting stage, never rounds.
    term_update_steps: list[Annotated[int, Field(ge=0)]] | None = None
    #: The device a GPU fit actually trained on (``cuda:0``).
    device: str | None = Field(default=None, min_length=1)
    #: A GLM's fit mode, or XGBoost's when it trains through external memory.
    mode: Literal["in_memory", "out_of_core"] | None = None
    #: The GLM solver's caps: its iteration budget, convergence tolerance and
    #: step-halving candidates per iteration.
    max_iter: int | None = Field(default=None, strict=True, ge=1)
    tol: float | None = Field(default=None, gt=0)
    max_half_steps: int | None = Field(default=None, strict=True, ge=0)
    #: Out of core only: passes over the rows, rows per encoded block, and the
    #: memory plan's limit (null without a budget).
    passes: int | None = Field(default=None, strict=True, ge=1)
    encode_rows: int | None = Field(default=None, strict=True, ge=1)
    max_bytes: int | None = Field(default=None, strict=True, ge=1)

    @model_validator(mode="after")
    def _validate_fit_mode(self) -> FitEvidencePayload:
        caps = (self.max_iter, self.tol, self.max_half_steps)
        passes = (self.passes, self.encode_rows, self.max_bytes)
        if self.mode is None:
            if any(value is not None for value in (*caps, *passes)):
                raise ValueError("solver caps and passes belong to a fit that states its mode")
            return self
        out_of_core = self.mode == "out_of_core"
        if all(value is None for value in caps):
            # XGBoost's external memory states its mode alone: it has no solver caps,
            # passes over the rows or memory plan.
            if not out_of_core or any(value is not None for value in passes):
                raise ValueError("a fit that states only its mode is an external-memory fit")
            return self
        if any(value is None for value in caps):
            raise ValueError("a fit that states its mode states its solver caps")
        if any(out_of_core != (value is not None) for value in (self.passes, self.encode_rows)):
            raise ValueError("an out-of-core fit, and only one, states its passes and encode rows")
        if self.max_bytes is not None and not out_of_core:
            raise ValueError("only an out-of-core fit states a memory-plan limit")
        return self


class TrainShapBeeswarmFeature(BaseModel):
    """One feature's beeswarm row: each plotted row's SHAP value, feature value and rank."""

    model_config = ConfigDict(extra="forbid")

    feature: str
    kind: Literal["numeric", "categorical"]
    #: Link-scale SHAP values, one per plotted row.
    shap_values: list[float]
    #: Each row's feature value: a number for a numeric feature, the level for a
    #: categorical one, null when missing.
    values: list[float | str | None]
    #: Each value's rank among the plotted rows, 0 (lowest) to 1 (highest); null for a
    #: categorical feature, a missing value, or a feature with one distinct value.
    value_ranks: list[Annotated[float, Field(ge=0, le=1)] | None]

    @model_validator(mode="after")
    def _validate_rows(self) -> TrainShapBeeswarmFeature:
        if not len(self.shap_values) == len(self.values) == len(self.value_ranks):
            raise ValueError("shap_values, values and value_ranks need one item per plotted row")
        if self.kind == "categorical":
            if any(value is not None and not isinstance(value, str) for value in self.values):
                raise ValueError("a categorical feature's values must be levels (text) or null")
            if any(rank is not None for rank in self.value_ranks):
                raise ValueError("a categorical feature's value ranks must be null")
        elif any(isinstance(value, str) for value in self.values):
            raise ValueError("a numeric feature's values must be numbers or null")
        return self


class TrainShapCurvePoint(BaseModel):
    """One group of a SHAP curve: a numeric band or value, a level, or the missing rows."""

    model_config = ConfigDict(extra="forbid")

    # The training worker sends its response without null fields
    # (``exclude_none``), so a null must be what an absent field means.
    #: A numeric band's mean feature value or a categorical level; null for the
    #: rows whose value is missing.
    value: float | str | None = None
    #: A numeric band's lowest and highest feature value; null for a level and
    #: for the missing rows.
    low: float | None = None
    high: float | None = None
    rows: int = Field(strict=True, ge=1)
    mean_shap: float
    p10_shap: float
    p90_shap: float

    @model_validator(mode="after")
    def _validate_percentiles(self) -> TrainShapCurvePoint:
        if self.p10_shap > self.p90_shap:
            raise ValueError("p10_shap must not exceed p90_shap")
        return self


class TrainShapCurveFeature(BaseModel):
    """One feature's SHAP curve: SHAP statistics per value band or level."""

    model_config = ConfigDict(extra="forbid")

    feature: str
    kind: Literal["numeric", "categorical"]
    points: list[TrainShapCurvePoint] = Field(min_length=1)
    #: Levels past the most frequent ones, not in ``points`` (0 for a numeric feature).
    levels_omitted: int = Field(strict=True, ge=0)

    @model_validator(mode="after")
    def _validate_points(self) -> TrainShapCurveFeature:
        missing = [index for index, point in enumerate(self.points) if point.value is None]
        if len(missing) > 1:
            raise ValueError("a SHAP curve has at most one missing-value point")
        if self.kind == "categorical":
            for point in self.points:
                if point.value is not None and not isinstance(point.value, str):
                    raise ValueError("a categorical curve's points must be levels (text) or null")
                if point.low is not None or point.high is not None:
                    raise ValueError("a categorical curve's points have no low or high")
            return self
        if self.levels_omitted:
            raise ValueError("a numeric curve omits no levels")
        if missing and missing[0] != len(self.points) - 1:
            raise ValueError("a numeric curve's missing-value point comes last")
        for point in self.points:
            if point.value is None:
                if point.low is not None or point.high is not None:
                    raise ValueError("the missing-value point has no low or high")
                continue
            if isinstance(point.value, str) or point.low is None or point.high is None:
                raise ValueError("a numeric curve's bands need a numeric value, low and high")
            if not point.low <= point.value <= point.high:
                raise ValueError("a numeric band's value must lie between its low and high")
        return self


class TrainResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["started", "completed", "error"]
    job_id: str | None = None
    diagnostic_metrics: dict[str, float] = Field(default_factory=dict)
    final_test_metrics: dict[str, float] = Field(default_factory=dict)
    feature_importance: list[dict[str, Any]] = Field(default_factory=list)
    model_path: str = ""
    development_rows: int = Field(default=0, strict=True, ge=0)
    final_test_rows: int = Field(default=0, strict=True, ge=0)
    diagnostics_set: Literal["development", "validation", "final_test"] = "development"
    features: list[str] = Field(default_factory=list)
    cat_features: list[str] = Field(default_factory=list)
    error: str | None = None
    best_iteration: int | None = None
    final_tree_count: int | None = Field(default=None, strict=True, ge=1)
    fit_evidence: FitEvidencePayload | None = None
    loss_history: list[dict[str, float]] = Field(default_factory=list)
    loss_history_truncated: bool = False
    validation_loss_history: list[dict[str, float]] = Field(default_factory=list)
    validation_loss_history_truncated: bool = False
    double_lift: list[dict[str, Any]] = Field(default_factory=list)
    shap_summary: list[dict[str, Any]] = Field(default_factory=list)
    shap_beeswarm: list[TrainShapBeeswarmFeature] = Field(default_factory=list)
    shap_curves: list[TrainShapCurveFeature] = Field(default_factory=list)
    #: The link scale SHAP values add up on; null when the result has no SHAP views.
    shap_link: Literal["identity", "log", "logit"] | None = None
    feature_importance_loss: list[dict[str, Any]] = Field(default_factory=list)
    ave_per_feature: list[dict[str, Any]] = Field(default_factory=list)
    residuals_histogram: list[dict[str, Any]] = Field(default_factory=list)
    residuals_stats: dict[str, float] = Field(default_factory=dict)
    actual_vs_predicted: list[dict[str, float]] = Field(default_factory=list)
    lorenz_curve: list[dict[str, float]] = Field(default_factory=list)
    lorenz_curve_perfect: list[dict[str, float]] = Field(default_factory=list)
    pdp_data: list[dict[str, Any]] = Field(default_factory=list)
    glm_coefficients: list[dict[str, Any]] = Field(default_factory=list)
    glm_relativities: list[dict[str, Any]] = Field(default_factory=list)
    glm_fit_statistics: dict[str, float] = Field(default_factory=dict)
    glm_inference: dict[str, Any] | None = None
    glm_smooth_terms: list[dict[str, Any]] = Field(default_factory=list)
    glm_regularization: dict[str, Any] | None = None
    ebm_terms: list[dict[str, Any]] = Field(default_factory=list)
    tboost_tables: dict[str, Any] | None = None
    diagnostics_errors: list[dict[str, str]] = Field(default_factory=list)
    warning: str | None = None
    total_source_rows: int | None = None
    feature_selection: TrainingFeatureSelectionDiagnosticPayload | None = None
    evaluation: EvaluationReportPayload | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    tuning: TuningReportPayload | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @field_validator("diagnostic_metrics", "final_test_metrics", mode="before")
    @classmethod
    def _validate_public_metrics(cls, value: Any, info: Any) -> dict[str, float]:
        # Non-completed responses serialise their empty defaults, so a dumped
        # response must re-validate; completed-status non-emptiness lives in
        # the model validator below.
        if value == {}:
            return {}
        return _strict_finite_metric_mapping(value, field=info.field_name)

    @model_validator(mode="after")
    def _validate_shap_link(self) -> TrainResponse:
        if bool(self.shap_curves) != (self.shap_link is not None):
            raise ValueError("shap_link names the scale exactly when shap_curves exist")
        return self


class MlflowExportReceipt(BaseModel):
    """A completed log of a training job to MLflow."""

    operation_id: str
    destination: Literal["", "databricks", "server", "local"]
    backend: str
    experiment_name: str
    run_id: str
    run_url: str | None = None
    tracking_uri: str = ""
    logged_at: str

    @field_validator("tracking_uri", "run_url")
    @classmethod
    def redact_tracking_credentials(cls, value: str | None) -> str | None:
        from haute.modelling._mlflow_settings import redact_uri

        return redact_uri(value) if value is not None else None


class ModelFileExportReceipt(BaseModel):
    """A completed save of a training job's model to a project file."""

    path: str
    feature_contract_path: str
    saved_at: str


class TrainExportReceipts(BaseModel):
    """Where a completed training result has been exported, oldest first."""

    mlflow: list[MlflowExportReceipt] = Field(default_factory=list)
    model_files: list[ModelFileExportReceipt] = Field(default_factory=list)


class TrainStatusResponse(BaseModel):
    status: JobStatus
    progress: float = 0.0
    message: str = ""
    iteration: int = 0
    total_iterations: int = 0
    train_loss: dict[str, float] = Field(default_factory=dict)
    train_loss_history: list[dict[str, float]] = Field(default_factory=list)
    train_loss_history_truncated: bool = False
    elapsed_seconds: float = 0.0
    result: TrainResponse | None = None
    warning: str | None = None
    terminal_reason: str | None = None
    execution_metrics: ExecutionMetricsPayload | None = None
    feature_selection: TrainingFeatureSelectionDiagnosticPayload | None = None
    error_code: str | None = None
    http_status_code: int | None = None
    error_detail: Any | None = None
    # The isolated worker's formatted traceback when it raised: the "job's error
    # details" a curated failure message points to. Diagnostic text, not a contract.
    worker_remote_traceback: str | None = None
    phase: (
        Literal[
            "planning",
            "trial_fit",
            "trial_complete",
            "final_fit",
            "publication",
            "completed",
        ]
        | None
    ) = None
    trial_index: int | None = Field(default=None, strict=True, ge=1)
    trial_count: int | None = Field(default=None, strict=True, ge=5, le=50)
    fold_index: int | None = Field(default=None, strict=True, ge=1)
    fold_count: int | None = Field(default=None, strict=True, ge=1, le=10)
    completed_fits: int | None = Field(default=None, strict=True, ge=0)
    total_fits: int | None = Field(default=None, strict=True, ge=1, le=201)
    best_objective: float | None = None
    export_receipts: TrainExportReceipts = Field(default_factory=TrainExportReceipts)

    @field_validator("best_objective", mode="before")
    @classmethod
    def _validate_best_objective(cls, value: Any) -> float | None:
        return None if value is None else _finite_number(value, field="best_objective")

    @model_validator(mode="after")
    def _validate_tuning_progress(self) -> TrainStatusResponse:
        values = (
            self.phase,
            self.trial_index,
            self.trial_count,
            self.fold_index,
            self.fold_count,
            self.completed_fits,
            self.total_fits,
            self.best_objective,
        )
        if self.phase is None:
            if any(value is not None for value in values[1:]):
                raise ValueError("tuning progress fields require phase")
            return self
        if any(
            value is None
            for value in (
                self.trial_count,
                self.fold_count,
                self.completed_fits,
                self.total_fits,
            )
        ):
            raise ValueError("tuning progress count fields are required with phase")
        assert self.trial_count is not None
        assert self.fold_count is not None
        assert self.completed_fits is not None and self.total_fits is not None
        if self.phase == "trial_fit":
            if self.trial_index is None or self.fold_index is None:
                raise ValueError("trial_fit tuning progress requires trial and fold indices")
        elif self.phase == "trial_complete":
            if self.trial_index is None or self.fold_index is not None:
                raise ValueError("trial_complete progress requires only a trial index")
        elif self.trial_index is not None or self.fold_index is not None:
            raise ValueError(f"{self.phase} progress must not contain trial/fold indices")
        if (self.trial_index is not None and self.trial_index > self.trial_count) or (
            self.fold_index is not None and self.fold_index > self.fold_count
        ):
            raise ValueError("tuning progress index must be within its count")
        if self.completed_fits > self.total_fits:
            raise ValueError("tuning progress completed_fits must not exceed total_fits")
        if self.total_fits != self.trial_count * self.fold_count + 1:
            raise ValueError(
                "tuning progress total_fits must equal trial_count * fold_count + final fit"
            )
        return self


class TrainEstimateRequest(NodeTargetRequest, DocumentRequest):
    graph: Graph
    source: BoundedName = "live"


class EvaluationDateRangePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: str = Field(min_length=1)
    end: str = Field(min_length=1)


class EvaluationPreviewPayload(BaseModel):
    """Bounded, result-free summary of the exact preflight evaluation plan."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    strategy: Literal["random", "group", "temporal"]
    validation_method: Literal["none", "single", "cross_validation"]
    development_rows: int = Field(strict=True, ge=1)
    final_test_rows: int = Field(strict=True, ge=0)
    validation_fit_count: int = Field(strict=True, ge=0, le=10)
    min_selection_train_rows: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        exclude_if=lambda value: value is None,
    )
    max_selection_train_rows: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        exclude_if=lambda value: value is None,
    )
    min_selection_validation_rows: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        exclude_if=lambda value: value is None,
    )
    max_selection_validation_rows: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        exclude_if=lambda value: value is None,
    )
    development_group_count: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        exclude_if=lambda value: value is None,
    )
    final_test_group_count: int | None = Field(
        default=None,
        strict=True,
        ge=0,
        exclude_if=lambda value: value is None,
    )
    development_date_range: EvaluationDateRangePayload | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    final_test_date_range: EvaluationDateRangePayload | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def _validate_preview_shape(self) -> EvaluationPreviewPayload:
        min_train_rows = self.min_selection_train_rows
        max_train_rows = self.max_selection_train_rows
        min_validation_rows = self.min_selection_validation_rows
        max_validation_rows = self.max_selection_validation_rows
        selection_bounds = (
            min_train_rows,
            max_train_rows,
            min_validation_rows,
            max_validation_rows,
        )
        if self.validation_method == "none":
            if self.validation_fit_count != 0 or any(
                value is not None for value in selection_bounds
            ):
                raise ValueError("no-validation preview must not contain selection bounds")
        else:
            if self.validation_method == "single" and self.validation_fit_count != 1:
                raise ValueError("single-validation preview requires exactly one fit")
            if self.validation_method == "cross_validation" and not (
                2 <= self.validation_fit_count <= 10
            ):
                raise ValueError("cross-validation preview requires 2 to 10 fits")
            if any(value is None for value in selection_bounds):
                raise ValueError("validated preview requires all selection row bounds")
            if cast(int, min_train_rows) > cast(int, max_train_rows) or cast(
                int, min_validation_rows
            ) > cast(int, max_validation_rows):
                raise ValueError("evaluation preview minimums must not exceed maximums")

        if self.strategy == "group":
            if self.development_group_count is None or self.final_test_group_count is None:
                raise ValueError("group preview requires group counts")
            if bool(self.final_test_rows) != bool(self.final_test_group_count):
                raise ValueError("group final-test rows and group count must agree")
        elif self.development_group_count is not None or self.final_test_group_count is not None:
            raise ValueError("only group preview may contain group counts")

        if self.strategy == "temporal":
            if self.development_date_range is None:
                raise ValueError("temporal preview requires a development date range")
            if bool(self.final_test_rows) != bool(self.final_test_date_range):
                raise ValueError("temporal final-test rows and date range must agree")
        elif self.development_date_range is not None or self.final_test_date_range is not None:
            raise ValueError("only temporal preview may contain date ranges")
        return self


class TrainEstimateUnavailable(BaseModel):
    """Why a training estimate cannot size its input: one reason from a closed set."""

    model_config = ConfigDict(extra="forbid")

    reason: Literal["row_count_unprovable", "schema_unresolvable"]
    blocking_node_id: RuntimeNodeKey | None

    @model_validator(mode="after")
    def _blocking_node_matches_reason(self) -> TrainEstimateUnavailable:
        if self.reason == "row_count_unprovable":
            if not self.blocking_node_id:
                raise ValueError("row_count_unprovable names the blocking node")
        elif self.blocking_node_id is not None:
            raise ValueError("schema_unresolvable names no blocking node")
        return self


class TrainEstimateResponse(BaseModel):
    """A training estimate. It names nodes by runtime key (the node that blocks the row count,
    joins without a key contract), each addressed in ``node_addresses``."""

    total_rows: int | None
    safe_row_limit: int | None = None
    estimated_mb: float | None
    training_mb: float | None
    available_mb: float
    bytes_per_row: float | None
    """What each training row adds to the peak."""
    fixed_mb: float | None
    """The part of the peak no row count changes: ``training_mb`` is this plus
    ``bytes_per_row`` for each row."""
    was_downsampled: bool = False
    warning: str | None = None
    # GPU VRAM estimation
    gpu_vram_estimated_mb: float | None = None
    gpu_vram_rows: int | None = None
    """The rows ``gpu_vram_estimated_mb`` is sized at: those training will use."""
    gpu_vram_available_mb: float | None = None
    gpu_warning: str | None = None
    unavailable: TrainEstimateUnavailable | None
    """Set, with the memory figures null, when the estimate cannot size its input."""
    unbounded_join_node_ids: list[RuntimeNodeKey]
    """Joins without a key contract that make ``total_rows`` a worst case, in graph order."""
    fit_mode: Literal["in_memory", "out_of_core"] = "in_memory"
    """``out_of_core`` when a GLM will train on every row in chunks instead of downsampling."""
    evaluation_preview: EvaluationPreviewPayload | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def _figures_match_availability(self) -> TrainEstimateResponse:
        figures = (self.estimated_mb, self.training_mb, self.bytes_per_row, self.fixed_mb)
        if self.unbounded_join_node_ids and (self.was_downsampled or self.warning is not None):
            raise ValueError("a worst-case row bound has no downsampling verdict or warning")
        if self.fit_mode == "out_of_core" and (
            self.unavailable is not None or self.was_downsampled or self.warning is not None
        ):
            raise ValueError(
                "an out-of-core fit plan rests on an available estimate and downsamples nothing"
            )
        if (self.gpu_vram_rows is None) != (self.gpu_vram_estimated_mb is None):
            raise ValueError("a GPU VRAM figure states the rows it is sized at")
        if self.unavailable is None:
            if self.total_rows is None or any(value is None for value in figures):
                raise ValueError("an available estimate requires a row total and memory figures")
            return self
        if any(value is not None for value in figures):
            raise ValueError("an unavailable estimate has no memory figures")
        if self.was_downsampled or self.warning is not None:
            raise ValueError("an unavailable estimate has no downsampling verdict or warning")
        if (
            self.gpu_vram_estimated_mb is not None
            or self.gpu_vram_available_mb is not None
            or self.gpu_warning is not None
        ):
            raise ValueError("an unavailable estimate has no GPU VRAM check")
        if (self.total_rows is None) != (self.unavailable.reason == "row_count_unprovable"):
            raise ValueError("only a row_count_unprovable estimate lacks a row total")
        return self

    node_addresses: dict[str, NodeAddressEntry]


class DispersionEstimateRequest(NodeTargetRequest, DocumentRequest):
    """Estimate a GLM dispersion parameter (NB theta / Tweedie var_power).

    The estimate is an explicit user action in the config panel: the resolved
    value lands in the node config where the training-objective gate requires
    it, never as a hidden default.
    """

    graph: Graph
    source: BoundedName = "live"
    param: Literal["theta", "var_power"]


class DispersionEstimateResponse(BaseModel):
    status: Literal["started"]
    job_id: str


class DispersionEstimateStatusResponse(BaseModel):
    status: JobStatus
    progress: float = 0.0
    message: str = ""
    elapsed_seconds: float = 0.0
    param: str | None = None
    value: float | None = None
    llf: float | None = None
    n_fits: int | None = None
    error: str | None = None
    terminal_reason: str | None = None
    worker_remote_traceback: str | None = None


class ExportScriptRequest(NodeTargetRequest, DocumentRequest):
    graph: Graph
    data_path: BoundedPath = ""


class ExportScriptResponse(BaseModel):
    script: str
    filename: str


class LogExperimentRequest(BaseModel):
    job_id: BoundedName
    experiment_name: BoundedName | None = None
    destination: Literal["", "databricks", "server", "local"] = ""
    # One user action. A retry with the same ID returns the recorded outcome
    # instead of creating a second run.
    operation_id: str | None = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$"
    )


class ModelSaveDestinationRequest(BaseModel):
    output_path: BoundedPath = Field(min_length=1)
    algorithm: Literal["catboost", "glm", "xgboost", "lightgbm", "ebm", "tboost"]


class ModelSaveDestinationResponse(BaseModel):
    path: str
    suffix_mismatch: bool


class SaveModelRequest(BaseModel):
    job_id: BoundedName
    output_path: BoundedPath = Field(min_length=1)
    overwrite: bool = False


class SaveModelResponse(BaseModel):
    status: Literal["ok"]
    path: str
    feature_contract_path: str


class MlflowLogResponse(BaseModel):
    """Shared base for MLflow experiment-logging responses.

    Used by both training (``LogExperimentResponse``) and optimisation
    (``OptimiserMlflowLogResponse``) to avoid duplicating the identical
    seven fields.
    """

    status: Literal["ok", "error"]
    backend: str = ""
    experiment_name: str = ""
    run_id: str | None = None
    run_url: str | None = None
    tracking_uri: str = ""
    error: str | None = None

    @field_validator("tracking_uri", "run_url")
    @classmethod
    def redact_tracking_credentials(cls, value: str | None) -> str | None:
        from haute.modelling._mlflow_settings import redact_uri

        return redact_uri(value) if value is not None else None


class LogExperimentResponse(MlflowLogResponse):
    operation_id: str | None = None
    logged_at: str | None = None


class ModelCacheClearResponse(BaseModel):
    removed: int
    run_id: str | None = None


# ---------------------------------------------------------------------------
# /api/mlflow/* (discovery for Model Score node + connection surface)
# ---------------------------------------------------------------------------


MlflowDestinationKey = Literal["databricks", "server", "local"]
MlflowProbeCategory = Literal[
    "",
    "authentication",
    "permission",
    "missing_resource",
    "connectivity",
    "configuration",
    "unknown",
]


class MlflowDestinationEntry(BaseModel):
    key: MlflowDestinationKey
    configured: bool
    destination: str = ""
    config_source: Literal["", "toml", "env", "default"] = ""
    detail: str = ""
    probed: bool = False
    ok: bool = False
    category: MlflowProbeCategory = ""


class MlflowDestinationsResponse(BaseModel):
    mlflow_installed: bool
    mlflow_importable: bool
    destinations: list[MlflowDestinationEntry] = Field(default_factory=list)
    detail: str = ""


class MlflowSettingsResponse(BaseModel):
    section_present: bool
    tracking_uri: str = ""
    folder: str = ""
    resolved_folder: str = ""
    detail: str = ""


class MlflowSettingsUpdateRequest(BaseModel):
    tracking_uri: BoundedPath = ""
    folder: BoundedPath = ""


class MlflowTestConnectionRequest(BaseModel):
    destination: BoundedName = ""
    tracking_uri: BoundedPath | None = None
    folder: BoundedPath | None = None


class MlflowTestConnectionResponse(BaseModel):
    ok: bool
    category: MlflowProbeCategory = ""
    detail: str = ""


class MlflowExperimentSummary(BaseModel):
    experiment_id: str
    name: str


class MlflowRunSummary(BaseModel):
    run_id: str
    run_name: str
    status: str
    start_time: int | None = None
    metrics: dict[str, float] = Field(default_factory=dict)
    params: dict[str, str] = Field(default_factory=dict)
    artifacts: list[str] = Field(default_factory=list)


class MlflowVersionBrief(BaseModel):
    version: str
    status: str
    run_id: str


class MlflowModelSummary(BaseModel):
    name: str
    latest_versions: list[MlflowVersionBrief] = Field(default_factory=list)


class MlflowModelVersionSummary(BaseModel):
    version: str
    run_id: str
    status: str
    creation_timestamp: int | None = None
    description: str = ""
    params: dict[str, str] = Field(default_factory=dict)
    # Registered model aliases that currently target this version.
    aliases: list[str] = Field(default_factory=list)


class MlflowExperimentList(RootModel[list[MlflowExperimentSummary]]):
    """``GET /api/mlflow/experiments``."""


class MlflowRunList(RootModel[list[MlflowRunSummary]]):
    """``GET /api/mlflow/runs``."""


class MlflowModelList(RootModel[list[MlflowModelSummary]]):
    """``GET /api/mlflow/models``."""


class MlflowModelVersionList(RootModel[list[MlflowModelVersionSummary]]):
    """``GET /api/mlflow/model-versions``."""


# ---------------------------------------------------------------------------
# /api/optimiser/*
# ---------------------------------------------------------------------------


class OptimiserSolveRequest(NodeTargetRequest, DocumentRequest):
    graph: Graph
    source: BoundedName = "live"


class OptimiserSolveResponse(BaseModel):
    status: Literal["started", "error"]
    job_id: str | None = None
    error: str | None = None


class OptimiserEstimateRequest(NodeTargetRequest, DocumentRequest):
    """Body for the optimiser-cost estimate.

    Used by the frontend to preview the solver input volume before kicking
    off a solve.  ``total_rows`` comes from cheap ancestor parquet metadata,
    but the exact quote/scenario counts execute the pipeline up to the
    optimiser's data input (dataframe-execution cache assisted) plus one
    streaming aggregation scan — see ``POST /api/optimiser/estimate``.
    The solver itself is never invoked.
    """

    graph: Graph
    source: BoundedName = "live"


class OptimiserEstimateResponse(BaseModel):
    """Result shape for ``POST /api/optimiser/estimate``."""

    total_rows: int | None = None
    """Max row count across ancestor data sources, if readable."""
    quote_count: int | None = None
    """Distinct quotes in the optimiser input after scenario expansion."""
    scenarios_per_quote_min: int | None = None
    """Minimum scenario rows per quote in the optimiser input."""
    scenarios_per_quote_max: int | None = None
    """Maximum scenario rows per quote in the optimiser input."""
    scenarios_per_quote_mean: float | None = None
    """Mean scenario rows per quote in the optimiser input."""
    expanded_row_count: int | None = None
    """Total rows in the optimiser input after scenario expansion."""
    solve_memory_forecast_bytes: int
    """The solve's forecast memory growth: the grid build, solve, inline frontier and
    as-solved results, fitted to measured peaks (OPT-W02)."""
    solve_memory_cap_bytes: int
    """The memory growth a solve started now would be granted, which its solver
    session's native cap enforces; 0 when the machine has none to give."""


class OptimiserFrontierAutoRangeRequest(NodeTargetRequest, DocumentRequest):
    graph: Graph
    source: BoundedName = "live"


class OptimiserFrontierRange(BaseModel):
    min: float
    max: float


class OptimiserFrontierAutoRangeResponse(BaseModel):
    status: str = "ok"
    ranges: dict[str, OptimiserFrontierRange] = Field(default_factory=dict)
    method: str = "scenario_envelope"


class OptimiserFrontierAutoRangeStartResponse(BaseModel):
    status: Literal["started", "error"]
    job_id: str | None = None
    error: str | None = None


class OptimiserFrontierAutoRangeStatusResponse(BaseModel):
    status: JobStatus
    progress: float = 0.0
    message: str = ""
    elapsed_seconds: float = 0.0
    result: OptimiserFrontierAutoRangeResponse | None = None
    terminal_reason: str | None = None
    error_code: str | None = None
    http_status_code: int | None = None
    error_detail: ExecutionMemoryLimitErrorPayload | dict[str, Any] | str | None = None
    execution_metrics: ExecutionMetricsPayload | None = None


class OptimiserFrontierResponse(BaseModel):
    status: str
    points: list[OptimiserFrontierPoint] = Field(default_factory=list)
    """price-contour's frontier rows, typed (``OptimiserFrontierPoint``), in sweep order."""
    point_summaries: list[OptimiserFrontierPointSummary] = Field(default_factory=list)
    """The server's summary of each returned point, in point order."""
    n_points: int = 0
    points_returned: int = 0
    constraint_names: list[str] = Field(default_factory=list)
    """Every configured constraint, swept or not, in configured order."""
    swept_axes: list[str] = Field(default_factory=list)
    """The constraints the sweep varied (a subset of ``constraint_names``)."""
    points_limit: int | None = None
    points_truncated: bool = False

    @model_validator(mode="after")
    def _points_cover_the_constraints(self) -> OptimiserFrontierResponse:
        """Every point and summary names exactly ``constraint_names``."""
        names = self.constraint_names
        unknown_axes = [name for name in self.swept_axes if name not in names]
        if unknown_axes:
            raise ValueError(f"swept_axes {unknown_axes} are not in constraint_names {names}")
        if len({point.mode for point in self.points}) > 1:
            raise ValueError("Frontier points must all be of one mode")
        if len(self.point_summaries) != len(self.points):
            raise ValueError(
                f"A computed frontier needs one summary per point: {len(self.point_summaries)} "
                f"summaries for {len(self.points)} points"
            )
        for index, point in enumerate(self.points):
            _require_constraint_names(point.totals, names, field=f"points[{index}]")
        for index, summary in enumerate(self.point_summaries):
            _require_constraint_names(summary.constraints, names, field=f"point_summaries[{index}]")
        return self


def _require_constraint_names(keys: Mapping[str, Any], names: list[str], *, field: str) -> None:
    """Fail unless *keys* are exactly the constraint *names*."""
    if set(keys) != set(names):
        missing = [name for name in names if name not in keys]
        unexpected = [name for name in keys if name not in names]
        raise ValueError(
            f"{field} does not hold exactly the constraint names {names}: "
            f"missing {missing}, unexpected {unexpected}"
        )


def _require_same_constraint_names(maps: Mapping[str, Mapping[str, Any]]) -> None:
    """Fail unless every constraint-keyed map in *maps* holds the same names."""
    fields = list(maps)
    names = list(maps[fields[0]])
    for field in fields[1:]:
        _require_constraint_names(maps[field], names, field=f"{field} (vs {fields[0]})")


# A frontier row's values, typed: strict so a malformed library row can never
# be coerced or pass NaN/Infinity through to a client.
_STRICT_ROW = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class _OptimiserFrontierPointBase(BaseModel):
    """The columns every price-contour frontier row has, per-constraint ones as maps.

    ``thresholds`` (``threshold_<c>``, the user's units: a fraction for a pct
    constraint), ``bounds`` (``bound_<c>``, the absolute bound), ``totals``
    (``total_<c>``) and ``lambdas`` (``lambda_<c>``) each hold every configured
    constraint, swept or not.
    """

    model_config = _STRICT_ROW

    total_objective: float
    thresholds: dict[str, float]
    bounds: dict[str, float]
    totals: dict[str, float]
    lambdas: dict[str, float]
    iterations: int = Field(ge=0)
    converged: bool

    @model_validator(mode="after")
    def _maps_share_constraint_names(self) -> _OptimiserFrontierPointBase:
        _require_same_constraint_names(
            {
                "totals": self.totals,
                "thresholds": self.thresholds,
                "bounds": self.bounds,
                "lambdas": self.lambdas,
            }
        )
        return self


class OptimiserOnlineFrontierPoint(_OptimiserFrontierPointBase):
    """An online frontier row (``frontier_points_schema("online", ...)``)."""

    mode: Literal["online"]
    solver_path: Literal["bisection", "subgradient"]
    non_convergence_reason: (
        Literal["above_envelope", "bracket_exhausted", "iteration_budget_exhausted"] | None
    )
    sv_mean: float
    sv_std: float
    sv_min: float
    sv_p5: float
    sv_p25: float
    sv_median: float
    sv_p75: float
    sv_p95: float
    sv_max: float
    sv_pct_increase: float
    sv_pct_decrease: float


class OptimiserRatebookFrontierPoint(_OptimiserFrontierPointBase):
    """A ratebook frontier row (``frontier_points_schema("ratebook", ...)``).

    ``iterations`` is the point's coordinate-descent pass count.
    """

    mode: Literal["ratebook"]
    clamp_rate: float
    n_quotes_clamped_low: int = Field(ge=0)
    n_quotes_clamped_high: int = Field(ge=0)


OptimiserFrontierPoint = OptimiserOnlineFrontierPoint | OptimiserRatebookFrontierPoint


class OptimiserFactorTableRow(BaseModel):
    """One level of a solved ratebook factor table.

    The wire keys are the solver's (``__factor_group__``), which the saved
    artifact and every apply path read, so the row always serialises by alias.
    """

    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, serialize_by_alias=True
    )

    level: str = Field(alias="__factor_group__")
    """The canonical, apply-joinable level key."""
    optimal_scenario_value: float
    """The level's solved rate."""
    quote_count: int = Field(ge=0)
    """How many solve quotes fall in the level."""


class OptimiserDiagnosticError(BaseModel):
    """A result diagnostic that could not be produced, and why."""

    model_config = ConfigDict(extra="forbid")

    diagnostic: Literal["adjustments", "adjustment_weight", "frontier", "segment_weight"]
    error_type: str
    message: str


class OptimiserSolverSettings(BaseModel):
    """The solver settings a solve ran with, the solver defaults applied."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    max_iter: int
    tolerance: float
    # Ratebook only.
    max_cd_iterations: int | None = Field(default=None, exclude_if=lambda value: value is None)
    cd_tolerance: float | None = Field(default=None, exclude_if=lambda value: value is None)
    # Only when the solve swept a constraint.
    frontier_steps: int | None = Field(default=None, exclude_if=lambda value: value is None)
    frontier_ranges: dict[str, Any] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class OptimiserInputSummary(BaseModel):
    """What a solve ran on: the job's input provenance and its solver settings."""

    model_config = ConfigDict(extra="forbid")

    node: NodeAddressEntry
    """The optimiser node the solve ran, by address and authored label."""
    data_source: str
    """The batch scenario the pipeline executed against."""
    source_file: str | None
    """The pipeline file, when the graph came from one."""
    graph_fingerprint: str
    solver_settings: OptimiserSolverSettings


class OptimiserHistoryEntry(BaseModel):
    iteration: int
    total_objective: float
    max_lambda_change: float
    all_constraints_satisfied: bool | None = None
    lambdas: dict[str, float] = Field(default_factory=dict)
    total_constraints: dict[str, float] = Field(default_factory=dict)


class OptimiserRatebookCdTraceRecord(BaseModel):
    """One inner grouped solve of a ratebook coordinate descent (price-contour's
    ``PerFactorRecord``): the totals and λ after updating ``factor`` in pass
    ``cd_iteration``, on the search's working multiplier."""

    model_config = _STRICT_ROW

    cd_iteration: int = Field(ge=1)
    """The 1-based coordinate-descent pass."""
    factor: str
    factor_index: int = Field(ge=0)
    total_objective: float
    total_constraints: dict[str, float]
    lambdas: dict[str, float]

    @model_validator(mode="after")
    def _maps_share_constraint_names(self) -> OptimiserRatebookCdTraceRecord:
        _require_same_constraint_names(
            {"total_constraints": self.total_constraints, "lambdas": self.lambdas}
        )
        return self


class OptimiserRatebookCdTrace(BaseModel):
    """A ratebook solve's coordinate-descent trace, in (CD pass, factor) order.

    Holds the last ``HAUTE_OPTIMISER_CD_TRACE_LIMIT`` records; ``truncated``
    says earlier ones were dropped.
    """

    model_config = ConfigDict(extra="forbid")

    records: list[OptimiserRatebookCdTraceRecord] = Field(min_length=1)
    truncated: bool

    def constraint_names(self) -> list[str]:
        """The constraint names every record holds (the first record's)."""
        names = list(self.records[0].total_constraints)
        for index, record in enumerate(self.records[1:], start=1):
            _require_constraint_names(
                record.total_constraints, names, field=f"ratebook_cd_trace record {index}"
            )
        return names


class OptimiserBisectionProbe(BaseModel):
    """One fixed-λ apply a bisection ran, a one-constraint solve's or a 1-D frontier
    point's (price-contour's ``history`` or ``point_history``), in the order it ran."""

    model_config = _STRICT_ROW

    step: int = Field(ge=0)
    """0-based probe number within the solve or point."""
    phase: Literal["bracket", "bisect"]
    """``bracket``: the λ=0 probe or a doubling before the target is bracketed;
    ``bisect``: the midpoint of the established bracket."""
    bracket_lo: float | None
    bracket_hi: float | None
    """The bracket a ``bisect`` probe halved; ``None`` for a ``bracket`` probe."""
    lambdas: dict[str, float]
    total_objective: float
    total_constraints: dict[str, float]
    all_constraints_satisfied: bool
    """The probe met the target one-sidedly."""
    accepted: bool
    """The probe became the answer; the solve's or point's λ and totals are its last
    accepted probe's."""

    @model_validator(mode="after")
    def _one_constraint_and_its_bracket(self) -> OptimiserBisectionProbe:
        _require_same_constraint_names(
            {"lambdas": self.lambdas, "total_constraints": self.total_constraints}
        )
        if len(self.lambdas) != 1:
            raise ValueError("a bisection probe has exactly one constraint")
        bracketed = self.bracket_lo is not None and self.bracket_hi is not None
        if bracketed != (self.phase == "bisect") or (
            not bracketed and (self.bracket_lo is not None or self.bracket_hi is not None)
        ):
            raise ValueError("a bisect probe has its bracket and a bracket probe has none")
        return self


class OptimiserBisectionPointHistory(BaseModel):
    """A 1-D frontier point's bisection on λ, probe by probe."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["bisection"]
    probes: list[OptimiserBisectionProbe] = Field(min_length=1)


class OptimiserSubgradientPointHistory(BaseModel):
    """A multi-constraint frontier point's subgradient iterations, as a solve records them."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["subgradient"]
    history: list[OptimiserHistoryEntry] = Field(min_length=1)


class OptimiserRatebookPointHistory(BaseModel):
    """A ratebook frontier point's coordinate-descent trace, shaped as a solve's."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["ratebook"]
    cd_trace: OptimiserRatebookCdTrace


OptimiserFrontierPointHistory = Annotated[
    OptimiserBisectionPointHistory
    | OptimiserSubgradientPointHistory
    | OptimiserRatebookPointHistory,
    Field(discriminator="kind"),
]
"""How one frontier point was solved, step by step (OPT-PC04)."""


class OptimiserAdjustmentBar(BaseModel):
    """One step of the scenario grid in an adjustment report, chosen or not."""

    model_config = _STRICT_ROW

    optimal_step: int = Field(ge=0)
    scenario_value: float
    quotes: int = Field(ge=0)
    # Per computed weighting other than quote count, the Float64 sum at this step.
    weights: dict[str, float]


class OptimiserAdjustmentQuantiles(BaseModel):
    """Inverted-CDF (lower) quantiles of the chosen scenario values: always grid values."""

    model_config = _STRICT_ROW

    p5: float
    p25: float
    p50: float
    p75: float
    p95: float


class OptimiserAdjustmentWeighting(BaseModel):
    """The summary figures of the chosen scenario values under one weighting.

    ``key`` is ``"quotes"`` (each quote weighs 1) or the choice-frame column
    that weighs them (``optimal_objective``, ``optimal_<constraint>``),
    evaluated at the chosen scenario.
    """

    model_config = _STRICT_ROW

    key: str
    label: str
    total: float = Field(gt=0)
    mean: float
    quantiles: OptimiserAdjustmentQuantiles
    share_up: float = Field(ge=0, le=1)
    share_down: float = Field(ge=0, le=1)
    # ``None`` exactly when the grid has no 1.0 step: not a category, never 0.
    share_unadjusted: float | None = Field(ge=0, le=1)
    share_at_min: float = Field(ge=0, le=1)
    share_at_max: float = Field(ge=0, le=1)


class OptimiserAdjustmentReport(BaseModel):
    """The distribution of one target's chosen scenario values against the 1.0 base price.

    One bar per step of the solve's scenario grid (steps nobody chose included)
    and, per computed weighting (quote count first), the summary figures. A
    refused weighting (a negative value or a zero total) is named in
    ``diagnostics_errors`` and appears nowhere else.

    ``deployed_factor_differs`` is, for a ratebook target, how many quotes'
    deployed factor (the unsnapped product of the rates, collared to the
    scenario range) differs from the grid step the solver evaluated; ``None``
    for an online target, whose deployed scenario is the chosen step.
    """

    model_config = _STRICT_ROW

    n_quotes: int = Field(gt=0)
    has_unadjusted: bool
    bars: list[OptimiserAdjustmentBar] = Field(min_length=1)
    weightings: list[OptimiserAdjustmentWeighting] = Field(min_length=1)
    diagnostics_errors: list[OptimiserDiagnosticError]
    deployed_factor_differs: int | None = Field(ge=0)

    @model_validator(mode="after")
    def _bars_and_weightings_agree(self) -> OptimiserAdjustmentReport:
        steps = [bar.optimal_step for bar in self.bars]
        if steps != list(range(len(steps))):
            raise ValueError(f"adjustment bars must list steps 0..n-1 in order, got {steps}")
        values = [bar.scenario_value for bar in self.bars]
        if any(later <= earlier for earlier, later in itertools.pairwise(values)):
            raise ValueError(f"adjustment bar values must be strictly increasing, got {values}")
        if self.has_unadjusted != (1.0 in values):
            raise ValueError("has_unadjusted must say whether the grid has a 1.0 step")
        if sum(bar.quotes for bar in self.bars) != self.n_quotes:
            raise ValueError("adjustment bars must count every quote exactly once")
        keys = [weighting.key for weighting in self.weightings]
        if keys[0] != "quotes" or len(set(keys)) != len(keys):
            raise ValueError(f"weightings must start with 'quotes' and be unique, got {keys}")
        for bar in self.bars:
            if set(bar.weights) != set(keys[1:]):
                raise ValueError(
                    f"bar {bar.optimal_step} weights {sorted(bar.weights)} must be the computed "
                    f"weightings {keys[1:]}"
                )
        for weighting in self.weightings:
            if (weighting.share_unadjusted is None) == self.has_unadjusted:
                raise ValueError(
                    f"weighting {weighting.key!r}: share_unadjusted is null exactly when the "
                    "grid has no 1.0 step"
                )
        differs = self.deployed_factor_differs
        if differs is not None and differs > self.n_quotes:
            raise ValueError(
                f"deployed_factor_differs ({self.deployed_factor_differs}) cannot exceed "
                f"n_quotes ({self.n_quotes})"
            )
        return self


class OptimiserSegmentKey(BaseModel):
    """One key a result can be broken down by (OPT-V11), and whether it can be.

    ``source`` is an analysis column or a ratebook rating factor (named as the
    Rates tab names it); ``binning`` says whether its levels are quantile bins
    or distinct values. The cardinality gate decides ``available``;
    ``unavailable_reason`` says why not, and is ``None`` exactly when it is.
    """

    model_config = _STRICT_ROW

    key: str = Field(min_length=1)
    source: Literal["analysis", "factor"]
    binning: Literal["numeric", "categorical"]
    available: bool
    unavailable_reason: str | None

    @model_validator(mode="after")
    def _reason_exactly_when_unavailable(self) -> OptimiserSegmentKey:
        if (self.unavailable_reason is None) != self.available:
            raise ValueError(
                f"segment key {self.key!r}: unavailable_reason is set exactly when it is "
                "unavailable"
            )
        return self


class OptimiserSegmentFigures(BaseModel):
    """A level's chosen scenario values against the 1.0 base price, under one weighting."""

    model_config = _STRICT_ROW

    mean_scenario_value: float
    share_up: float = Field(ge=0, le=1)
    share_down: float = Field(ge=0, le=1)
    # At the scenario grid's first or last step.
    share_at_edge: float = Field(ge=0, le=1)


class OptimiserSegmentRow(BaseModel):
    """One level of a segment breakdown.

    ``weighted`` is ``None`` when the weighting was refused for the target, or
    when this level's weight totals 0 (a diagnostics entry names it); the quote
    count and the unweighted figures always remain.
    """

    model_config = _STRICT_ROW

    label: str
    kind: Literal["bin", "value", "other", "missing"]
    # A bin's bounds: ``[lower, upper)``, the last bin ``[lower, upper]``.
    lower: float | None
    upper: float | None
    # How many distinct values the Other level merges: every level beyond the top
    # 15, so one when there are exactly 16.
    merged_levels: int | None = Field(ge=1)
    quotes: int = Field(gt=0)
    weight_total: float | None = Field(ge=0)
    unweighted: OptimiserSegmentFigures
    weighted: OptimiserSegmentFigures | None
    # A ratebook target's count of quotes whose deployed factor differs from the
    # evaluated step; ``None`` online.
    deployed_factor_differs: int | None = Field(ge=0)

    @model_validator(mode="after")
    def _fields_of_its_kind(self) -> OptimiserSegmentRow:
        if (self.lower is not None and self.upper is not None) != (self.kind == "bin"):
            raise ValueError(f"segment level {self.label!r}: only a bin has bounds")
        if (self.merged_levels is not None) != (self.kind == "other"):
            raise ValueError(f"segment level {self.label!r}: only Other merges levels")
        if self.weight_total is None and self.weighted is not None:
            raise ValueError(f"segment level {self.label!r}: weighted figures need a weight")
        return self


class OptimiserSegmentsRequest(BaseModel):
    job_id: BoundedName
    # ``None`` is the as-solved result; an integer, that frontier point.
    point_index: int | None = Field(default=None, ge=0)
    key: BoundedName = Field(min_length=1)
    # ``"quotes"`` or a choice-frame value column at the chosen scenario.
    weight: BoundedName = "quotes"


class OptimiserSegmentsResponse(BaseModel):
    """The chosen scenario values of one target, per level of one key (OPT-V11)."""

    model_config = _STRICT_ROW

    key: str
    source: Literal["analysis", "factor"]
    binning: Literal["numeric", "categorical"]
    weight: str
    weight_label: str
    point_index: int | None = Field(ge=0)
    n_quotes: int = Field(gt=0)
    # Bins, or the distinct non-missing values before truncation to the top 15.
    n_levels: int = Field(ge=0)
    mean_scenario_value: float
    # ``None`` when the weighting was refused.
    weighted_mean_scenario_value: float | None
    rows: list[OptimiserSegmentRow] = Field(min_length=1)
    diagnostics_errors: list[OptimiserDiagnosticError]

    @model_validator(mode="after")
    def _levels_count_every_quote(self) -> OptimiserSegmentsResponse:
        if sum(row.quotes for row in self.rows) != self.n_quotes:
            raise ValueError("segment levels must count every quote exactly once")
        return self


class OptimiserSegmentIndexStatistic(BaseModel):
    """What ranks the segment keys, named for the browser's header."""

    model_config = _STRICT_ROW

    label: str
    description: str


class OptimiserSegmentIndexKey(OptimiserSegmentKey):
    """A segment key with its ranking statistic (``None`` when it is unavailable)."""

    spread: float | None = Field(ge=0)

    @model_validator(mode="after")
    def _spread_exactly_when_available(self) -> OptimiserSegmentIndexKey:
        if (self.spread is None) == self.available:
            raise ValueError(f"segment key {self.key!r}: spread is set exactly when available")
        return self


class OptimiserSegmentIndexResponse(BaseModel):
    """The keys of one target ranked by their adjustment spread (OPT-V11)."""

    model_config = _STRICT_ROW

    point_index: int | None = Field(ge=0)
    statistic: OptimiserSegmentIndexStatistic
    keys: list[OptimiserSegmentIndexKey]


class OptimiserEffectiveBound(BaseModel):
    """The absolute bound a result was solved at for one constraint.

    ``bound`` is price-contour's (``constraint_bounds`` or a frontier row's
    ``bound_<name>``); for a ``min_pct``/``max_pct`` constraint it is the
    fraction times the constraint's baseline total, never the fraction.
    """

    kind: Literal["min", "max"]
    bound: float


class OptimiserFrontierPointSummary(BaseModel):
    """Every result field of one frontier point that differs from its solve.

    ``None`` means the point has no such field: applying the summary to the
    solve's result removes it.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    total_objective: float
    constraints: dict[str, float]
    effective_bounds: dict[str, OptimiserEffectiveBound]
    lambdas: dict[str, float]
    converged: bool
    iterations: int | None
    cd_iterations: int | None
    clamp_rate: float | None
    history: list[OptimiserHistoryEntry] | None
    # Always ``None``: a point's own trace is loaded on request (frontier select with
    # ``include_history``), so applying the summary removes the solve's bisection.
    bisection_history: None
    ratebook_cd_trace: OptimiserRatebookCdTrace | None
    # Always ``None``: a point's report is loaded on request (frontier select
    # with ``include_adjustments``), so applying the summary removes the solve's.
    adjustments: None
    factor_tables: dict[str, list[OptimiserFactorTableRow]] | None
    warning: str | None
    frontier_error: str | None
    diagnostics_errors: list[OptimiserDiagnosticError]
    """Always empty: a point's figures come from its own frontier row."""

    @model_validator(mode="after")
    def _maps_share_constraint_names(self) -> OptimiserFrontierPointSummary:
        _require_same_constraint_names(
            {
                "constraints": self.constraints,
                "effective_bounds": self.effective_bounds,
                "lambdas": self.lambdas,
            }
        )
        return self


def _require_convergence_record_of_its_mode(
    mode: str,
    history: list[OptimiserHistoryEntry] | None,
    trace: OptimiserRatebookCdTrace | None,
    constraint_names: list[str],
) -> None:
    """Fail unless only an online result has history and only a ratebook result a
    CD trace, whose records hold exactly the result's constraint names."""
    if history is not None and mode != "online":
        raise ValueError(f"history is online-only; a {mode} result has none")
    if trace is None:
        return
    if mode != "ratebook":
        raise ValueError(f"ratebook_cd_trace is ratebook-only; a {mode} result has none")
    _require_constraint_names(
        dict.fromkeys(trace.constraint_names()), constraint_names, field="ratebook_cd_trace"
    )


class OptimiserCombinedFactorBounds(BaseModel):
    """The scenario range a ratebook solve scored: the deployed factor's collar.

    ``min``/``max`` are the solved grid's first and last scenario values
    (Float32 widened). Every apply clips the combined ratebook factor to them.
    """

    min: float
    max: float


class OptimiserScenarioGridStep(BaseModel):
    """One step of the solve's scenario grid: its index and the value the solver scored."""

    model_config = _STRICT_ROW

    optimal_step: int = Field(ge=0)
    scenario_value: float


class OptimiserSolveResult(BaseModel):
    mode: Literal["online", "ratebook"]
    total_objective: float
    baseline_objective: float
    constraints: dict[str, float] = Field(default_factory=dict)
    baseline_constraints: dict[str, float] = Field(default_factory=dict)
    # Every configured constraint's absolute bound this result was solved at.
    effective_bounds: dict[str, OptimiserEffectiveBound]
    lambdas: dict[str, float] = Field(default_factory=dict)
    converged: bool
    iterations: int | None = None
    n_quotes: int | None = None
    n_steps: int | None = None
    cd_iterations: int | None = None
    factor_tables: dict[str, list[OptimiserFactorTableRow]] = Field(default_factory=dict)
    # Online, more than one constraint or none: the subgradient solve's iterations.
    history: list[OptimiserHistoryEntry] | None = None
    # Online, one constraint: the solve's bisection on λ, probe by probe, as a bisection
    # frontier point's trace (price-contour 0.11.0). Never beside ``history``.
    bisection_history: list[OptimiserBisectionProbe] | None = Field(default=None, min_length=1)
    # Ratebook only: the live solve's coordinate-descent trace.
    ratebook_cd_trace: OptimiserRatebookCdTrace | None = None
    warning: str | None = None
    # The as-solved adjustment report (OPT-V10): online only until OPT-V09C; ``None``
    # for a selected frontier point, whose report is loaded on request.
    adjustments: OptimiserAdjustmentReport | None = None
    clamp_rate: float | None = None
    # Ratebook only; ``None`` for online solves.
    combined_factor_bounds: OptimiserCombinedFactorBounds | None = None
    frontier: OptimiserFrontierResponse | None = None
    frontier_error: str | None = None
    selected_frontier_point: int | None = None
    # What the solve ran on: the job's input provenance and solver settings.
    input_summary: OptimiserInputSummary
    # Diagnostics that could not be produced (the frontier's failure among them).
    diagnostics_errors: list[OptimiserDiagnosticError]
    # The solver input's complete grid, recorded at setup: the only source for
    # which adjustments were possible (OPT-V09A).
    scenario_grid: list[OptimiserScenarioGridStep] = Field(min_length=1)
    # What the result can be broken down by (OPT-V11): its analysis columns and,
    # for ratebook, its rating factors, each with the cardinality gate's verdict.
    segment_keys: list[OptimiserSegmentKey]

    @model_validator(mode="after")
    def _scenario_grid_is_complete_and_ordered(self) -> OptimiserSolveResult:
        steps = [step.optimal_step for step in self.scenario_grid]
        if steps != list(range(len(steps))):
            raise ValueError(f"scenario_grid must list steps 0..n-1 in order, got {steps}")
        values = [step.scenario_value for step in self.scenario_grid]
        if any(later <= earlier for earlier, later in itertools.pairwise(values)):
            raise ValueError(f"scenario_grid values must be strictly increasing, got {values}")
        if self.n_steps is not None and self.n_steps != len(steps):
            raise ValueError(f"n_steps is {self.n_steps} but scenario_grid has {len(steps)} steps")
        return self

    @model_validator(mode="after")
    def _maps_share_constraint_names(self) -> OptimiserSolveResult:
        _require_same_constraint_names(
            {
                "constraints": self.constraints,
                "baseline_constraints": self.baseline_constraints,
                "effective_bounds": self.effective_bounds,
                "lambdas": self.lambdas,
            }
        )
        _require_convergence_record_of_its_mode(
            self.mode, self.history, self.ratebook_cd_trace, list(self.constraints)
        )
        if self.bisection_history is not None:
            if self.mode != "online" or self.history is not None:
                raise ValueError(
                    "bisection_history is a one-constraint online solve's, never beside history"
                )
            _require_constraint_names(
                self.bisection_history[0].lambdas,
                list(self.constraints),
                field="bisection_history",
            )
        return self


class OptimiserStatusResponse(BaseModel):
    status: JobStatus
    progress: float = 0.0
    message: str = ""
    elapsed_seconds: float = 0.0
    result: OptimiserSolveResult | None = None
    frontier: OptimiserFrontierResponse | None = None
    terminal_reason: str | None = None
    execution_metrics: ExecutionMetricsPayload | None = None


APPLY_PREVIEW_ROW_LIMIT = 100
"""The most rows one Quotes page (``POST /apply``) returns."""

OptimiserQuoteEqualityValue = (
    Annotated[BoundedName, Strict()] | StrictInt | StrictFloat | StrictBool | None
)


class OptimiserQuoteFilters(BaseModel):
    """The Quotes explorer's filters (OPT-V12), combined with AND; each is optional."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    # An inclusive range of the chosen scenario value, compared in Float64.
    scenario_value_min: float | None = None
    scenario_value_max: float | None = None
    # Quotes at the first or last step of the recorded scenario grid.
    at_range_edge: bool = False
    # ``{analysis column: value}``; ``None`` matches a missing value.
    analysis_equals: dict[BoundedName, OptimiserQuoteEqualityValue] = Field(
        default_factory=dict, max_length=MAX_REQUEST_ITEMS
    )
    # Ratebook only: the deployed factor differs from the evaluated step.
    deployed_factor_differs: bool = False


class OptimiserApplyRequest(BaseModel):
    """One page of the target's chosen scenarios (the Quotes explorer, OPT-V12)."""

    model_config = ConfigDict(extra="forbid")

    job_id: BoundedName
    point_index: int | None = Field(default=None, ge=0)
    # ``None`` keeps the apply frame's quote order; ties always break by quote id.
    sort_by: BoundedName | None = Field(default=None, min_length=1)
    descending: bool = False
    quote_id_prefix: BoundedName | None = Field(default=None, min_length=1)
    filters: OptimiserQuoteFilters = Field(default_factory=OptimiserQuoteFilters)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=APPLY_PREVIEW_ROW_LIMIT, ge=1, le=APPLY_PREVIEW_ROW_LIMIT)


class OptimiserQuoteColumn(BaseModel):
    """One column of a Quotes page and its role (OPT-V12)."""

    model_config = _STRICT_ROW

    name: str
    role: Literal["id", "scenario", "objective", "constraint", "factor", "flag", "analysis"]
    # Whether ``sort_by`` accepts it.
    sortable: bool
    # Whether ``filters.analysis_equals`` accepts it.
    filterable: bool


class OptimiserApplyResponse(BaseModel):
    """One Quotes page: the target's totals, typed columns, rows and counts."""

    status: str
    total_objective: float
    constraints: dict[str, float]
    from_artifact: bool
    columns: list[OptimiserQuoteColumn]
    preview: list[dict[str, Any]]
    # The target's quotes, and those matching the search and filters.
    row_count: int = Field(ge=0)
    matched_row_count: int = Field(ge=0)
    offset: int = Field(ge=0)
    preview_row_count: int = Field(ge=0)
    preview_row_limit: int = Field(ge=1, le=APPLY_PREVIEW_ROW_LIMIT)
    error: str | None = None

    @model_validator(mode="after")
    def _page_agrees_with_its_counts(self) -> OptimiserApplyResponse:
        if self.matched_row_count > self.row_count:
            raise ValueError(
                f"matched_row_count {self.matched_row_count} exceeds row_count {self.row_count}"
            )
        if self.preview_row_count != len(self.preview):
            raise ValueError(
                f"preview_row_count {self.preview_row_count} but {len(self.preview)} rows"
            )
        if self.preview_row_count > self.preview_row_limit:
            raise ValueError(
                f"{self.preview_row_count} rows exceed the page limit {self.preview_row_limit}"
            )
        names = [column.name for column in self.columns]
        for row in self.preview:
            if list(row) != names:
                raise ValueError(f"a Quotes row has keys {list(row)}, expected {names}")
        return self


class OptimiserFrontierSelectRequest(BaseModel):
    job_id: BoundedName
    point_index: int | None = Field(..., ge=0)
    include_ratebook_tables: bool = False
    # Also answer the point's adjustment report (OPT-V10), materialising its choices.
    include_adjustments: bool = False
    # Also answer the point's convergence trace (OPT-PC04), read from the job; no solver work.
    include_history: bool = False


class OptimiserFrontierSelectResponse(BaseModel):
    status: str
    point_index: int | None = None
    total_objective: float
    constraints: dict[str, float]
    baseline_objective: float
    baseline_constraints: dict[str, float]
    # The selected point's (or, with no point, the solve's) absolute bounds.
    effective_bounds: dict[str, OptimiserEffectiveBound]
    lambdas: dict[str, float]
    converged: bool
    iterations: int | None = None
    cd_iterations: int | None = None
    factor_tables: dict[str, list[OptimiserFactorTableRow]] = Field(default_factory=dict)
    history: list[OptimiserHistoryEntry] | None = None
    ratebook_cd_trace: OptimiserRatebookCdTrace | None = None
    warning: str | None = None
    # Without a point, the as-solved report; with one, its report when
    # ``include_adjustments`` was requested, else ``None``.
    adjustments: OptimiserAdjustmentReport | None = None
    # A point's convergence trace when ``include_history`` was requested, else ``None``.
    point_history: OptimiserFrontierPointHistory | None = None
    clamp_rate: float | None = None
    # Ratebook only: the solve's collar, shared by every frontier point.
    combined_factor_bounds: OptimiserCombinedFactorBounds | None = None
    # The selected point's (always empty) or, with no point, the solve's.
    diagnostics_errors: list[OptimiserDiagnosticError]
    error: str | None = None

    @model_validator(mode="after")
    def _maps_share_constraint_names(self) -> OptimiserFrontierSelectResponse:
        _require_same_constraint_names(
            {
                "constraints": self.constraints,
                "baseline_constraints": self.baseline_constraints,
                "effective_bounds": self.effective_bounds,
                "lambdas": self.lambdas,
            }
        )
        if self.ratebook_cd_trace is not None:
            _require_constraint_names(
                dict.fromkeys(self.ratebook_cd_trace.constraint_names()),
                list(self.constraints),
                field="ratebook_cd_trace",
            )
        return self


class OptimiserSaveRequest(BaseModel):
    job_id: BoundedName
    # Relative to the project root; an absolute path must stay inside it.
    output_path: BoundedPath
    version: BoundedName = ""  # optional user-specified version label; auto-generated if empty
    # ``None`` publishes the job's own solve; a number publishes that frontier point.
    point_index: int | None = Field(default=None, ge=0)
    # An existing file is replaced only when this is true; otherwise the save is a 409.
    overwrite: bool = False
    # Whether the node configuration changed since the solve; recorded as ``stale_at_publish``.
    stale: bool = False


class OptimiserSaveResponse(BaseModel):
    status: str
    path: str | None = None
    # The written file relative to the project root, POSIX separators: an Optimiser
    # Apply node's ``artifact_path``.
    apply_path: str
    message: str = ""


class OptimiserMlflowLogRequest(BaseModel):
    job_id: BoundedName
    # ``None`` logs the job's own solve; a number logs that frontier point.
    point_index: int | None = Field(default=None, ge=0)
    experiment_name: BoundedName | None = None
    destination: Literal["", "databricks", "server", "local"] = ""
    # Whether the node configuration changed since the solve; recorded as ``stale_at_publish``.
    stale: bool = False


class OptimiserMlflowLogResponse(MlflowLogResponse):
    pass


# ---------------------------------------------------------------------------
# Working-branch selection (P2): the per-clone working-branch association and
# the readiness signal the startup flow + toolbar indicator consume.
# ---------------------------------------------------------------------------

GitWorkingBranchState = Literal[
    "git-unavailable",
    "no-repository",
    "blocked",
    "interrupted",
    "unset",
    "detached",
    "invalid",
    "divergent",
    "ready",
]


GitStorageState = Literal["unsupported", "unbound", "bound"]
GitSyncState = Literal["synced", "pending", "failed"]
GitSyncFailure = Literal["transport", "rejected", "config"]
GitBindState = Literal["idle", "running", "succeeded", "failed"]


class GitStorageClaim(BaseModel):
    """Who holds a uc:// location's lease.

    Steering, not stonewalling: the UI names the holder and offers the
    two ways forward (bind elsewhere, or fork the location).
    """

    app_name: str
    user: str | None = None
    refreshed_at: str | None = None
    message: str


class GitStorageBind(BaseModel):
    """Progress of a bind running in the background.

    A bind publishes the whole project, so the dialog closes as soon as
    the instant checks pass and the outcome arrives here instead.
    """

    state: GitBindState = "idle"
    outcome: Literal["adopted", "restart-required"] | None = None
    # Hand-authored failure prose; never raw library text.
    message: str | None = None
    # Set when the failure was a held uc:// location, so the dialog can
    # name the holder and offer to fork.
    claim: GitStorageClaim | None = None
    remote_url: str | None = None


class GitStorageSync(BaseModel):
    """Publication state of a hosted project's durable storage.

    Carries counts and a failure CLASS plus a hand-authored message — never
    raw git stderr, which embeds remote URLs and credential material.
    """

    state: GitSyncState = "synced"
    # Commits made locally but not yet published.
    pending: int = 0
    failure: GitSyncFailure | None = None
    message: str | None = None


class GitBrokenPair(BaseModel):
    # A working pair a crash split, which POST /api/git/repair-pair makes whole:
    # "orphan-ledger" — the save ledger `ledger` lost its working branch `working`;
    # "half-archived" — the archived working branch `working` lost its ledger, which is
    # still the live `ledger`.
    kind: Literal["orphan-ledger", "half-archived"]
    ledger: str
    working: str


class GitLockNotice(BaseModel):
    # A git action in the editor changed the project's requirements.lock.txt (changed or
    # added), removed it, or left it unreadable (detail: why): a computer that installs with
    # pip from it is behind it. Kept until dismissed or the server stops (haute._lock_notice).
    state: Literal["changed", "removed", "unreadable"]
    detail: str | None = None


class GitWorkingBranchResponse(BaseModel):
    # The branch recorded against this clone in .haute/state.json, or None.
    working_branch: str | None = None
    # Durable-storage binding for hosted sessions; "unsupported" everywhere a
    # binding cannot be remembered (every local session), which hides the
    # storage surface rather than offering an action that cannot work.
    storage: GitStorageState = "unsupported"
    # The bound remote's URL, for display beside the sync state.
    storage_remote: str | None = None
    # Parent uc:// URL when the bound location is a fork — provenance
    # signposting, read once at bind/restore and cached off the Files API.
    storage_forked_from: str | None = None
    sync: GitStorageSync | None = None
    # Progress of a bind running in the background, so the dialog can close
    # immediately and still report what happened.
    storage_bind: GitStorageBind | None = None
    # Drives whether the startup modal fires (S27) and which variant (S14).
    state: GitWorkingBranchState = "unset"
    # Human-readable reasons when state is "invalid" (check_invariants output
    # or eligibility failure), "blocked" (the cause git refuses the repository for,
    # with what to do) or "interrupted" (the operation that stopped).
    errors: list[str] = Field(default_factory=list)
    # HEAD's attached branch; empty when the repository is absent or detached.
    current_branch: str = ""
    # Full HEAD commit when it can be resolved (especially detached state).
    head_sha: str | None = None
    # Short SHA of the ledger tip (or working tip pre-spawn) — feeds the
    # toolbar indicator. None when neither ref exists yet.
    last_save_sha: str | None = None
    # Branches the user may choose as a working branch (not protected, not a
    # ledger, not archived).
    eligible_branches: list[str] = Field(default_factory=list)
    # Git commit identity — when unset, the modal prompts for it (question 3).
    identity_set: bool = True
    user_name: str | None = None
    user_email: str | None = None
    # Pairs a crash left in two parts, reported at startup for Repair.
    broken_pairs: list[GitBrokenPair] = Field(default_factory=list)
    # A git action changed requirements.lock.txt since the server started and nobody has
    # dismissed it (a local session's alone; haute._lock_notice).
    lock_notice: GitLockNotice | None = None
    # The editor offers to have CI make the package lock: a local session on a computer with
    # no uv, in a project with CI and [ci] requirements_lock off (haute._ci_lock_offer).
    ci_lock_offer: bool = False


class GitBindStorageRequest(BaseModel):
    # HTTPS repository URL; credentials come from the app's secret, never here.
    remote_url: BoundedPath


class GitBindStorageResponse(BaseModel):
    # Always "pending": the instant checks passed and the network work —
    # claim, inspect, publish, record — now runs in the background. The
    # real outcome ("adopted" or "restart-required") arrives on the
    # readiness response's `storage_bind`, so the dialog never has to hold
    # the session open across a whole-project publish.
    outcome: Literal["pending"] = "pending"
    remote_url: str
    message: str


class GitForkStorageRequest(BaseModel):
    # Both uc:// locations; the target must be empty.
    source_url: BoundedPath
    target_url: BoundedPath


class GitForkStorageResponse(BaseModel):
    outcome: Literal["forked"] = "forked"
    target_url: str
    parent_url: str
    # Which published generation of the parent the fork copied.
    parent_generation: int
    message: str


class GitSettleUnrecorded(BaseModel):
    """What the analyst chose for the files an operation that replaces the project's files
    was refused over (``GitUnrecordedFilesError``, 409 ``unrecorded_files``): record them as
    one save on the working branch, or put them back as version history has them. The
    operation asked again with it settles exactly these files first, under the same lock."""

    choice: Literal["record", "put-back"]
    files: list[BoundedPath] = Field(min_length=1, max_length=10_000)
    # The refusal's token: what the files were when the analyst was asked.
    token: BoundedName


class GitUpstreamPullRequest(BaseModel):
    """A hosted fork's catch-up to its parent; *settle* as for every operation that replaces
    the project's files."""

    settle: GitSettleUnrecorded | None = None


class GitSetWorkingBranchRequest(BaseModel):
    branch: BoundedName
    # Create the branch off current HEAD before adopting it.
    create: bool = False
    # Open the branch this remote holds under *branch*: a teammate's branch.
    remote: BoundedName | None = None
    settle: GitSettleUnrecorded | None = None

    @model_validator(mode="after")
    def _create_or_open(self) -> Self:
        if self.create and self.remote is not None:
            raise ValueError("A branch is either created or opened from a remote, not both.")
        return self


class GitSetWorkingBranchResponse(BaseModel):
    working_branch: str
    state: GitWorkingBranchState
    last_save_sha: str | None = None


class GitSetIdentityRequest(BaseModel):
    user_name: BoundedName
    user_email: BoundedName
    # Write to the global git config rather than this repo's local config.
    set_global: bool = False


class GitSetIdentityResponse(BaseModel):
    user_name: str
    user_email: str
    scope: Literal["local", "global"]


class GitCaptureRequest(BaseModel):
    """Files earlier writes reported ``uncaptured``, relative to the project in POSIX form,
    to capture on the save ledger as they are on disk now."""

    paths: list[BoundedPath] = Field(min_length=1, max_length=MAX_REQUEST_ITEMS)
    # The working branch the tab asking shows, as the pipeline save names it.
    working_branch: BoundedName | None = None


# ---------------------------------------------------------------------------
# Restore a version: an earlier version's files written back as one new save on
# the current branch's ledger. The branch is not left and no other ref moves.
# ---------------------------------------------------------------------------


class GitRestoreVersionRequest(BaseModel):
    # A milestone or save in the current branch's history.
    sha: BoundedName


class GitRestoreVersionResponse(BaseModel):
    # The new save on the ledger that holds the restored files.
    sha: str
    short_sha: str
    # The full SHA of the version restored.
    restored_from: str
    # The working branch the restore was saved on, unchanged by it.
    working_branch: str


# ---------------------------------------------------------------------------
# Save & commit (P3): milestone merge of the ledger onto the working branch,
# and the working branch's milestone history.
# ---------------------------------------------------------------------------


class GitCommitRequest(BaseModel):
    # User-supplied milestone message (rides the merge commit, S18).
    message: BoundedText
    # Optional version label → annotated git tag on the milestone (S18).
    version_label: BoundedText | None = None
    # Escape hatch for the P7 fork-gate (U4/D4): when the working branch is behind
    # the remote, a milestone would fork it. False (default) makes the engine
    # refuse with GitMilestoneFork data so the UI can warn; True is the user's
    # deliberate "commit anyway (creates a fork)" override.
    allow_fork: bool = False


class GitCommitResponse(BaseModel):
    sha: str
    short_sha: str
    working_branch: str
    version_label: str | None = None
    # Haute's pre-commit hook found no uv on its PATH, so ruff didn't check the commit; the
    # editor says so. Only the hook that ran, Haute's, printing its note line sets it.
    checks_left_to_ci: bool = False


class GitMilestoneFork(BaseModel):
    # The pre-milestone fork warning (P7 U4/D4): the working branch is behind its
    # remote, so saving a milestone now would branch off the shared copy instead
    # of building on it. Delivered as the body of a 409 from POST /api/git/commit
    # so the UI can warn + offer "commit anyway (creates a fork)". Read from LOCAL
    # refs only (no fetch — the milestone stays instant and offline-safe).
    status: Literal["would_fork"] = "would_fork"
    remote: str
    working: GitRemoteLeg
    message: str


class GitMilestoneEntry(BaseModel):
    sha: str
    short_sha: str
    message: str
    timestamp: str
    version_label: str | None = None
    # The repo's initial commit (no parents) — the UI tags it "init".
    is_root: bool = False


class GitMilestonesResponse(BaseModel):
    working_branch: str | None = None
    entries: list[GitMilestoneEntry] = Field(default_factory=list)


class GitVersionLabel(BaseModel):
    # A version label taken: the name after ``version/``, the tag's date and the
    # subject of the milestone it names.
    label: str
    timestamp: str
    message: str


class GitVersionLabelsResponse(BaseModel):
    # Every label a new one must not reuse, the clone's own and those the last
    # fetch brought from a remote, one per name, newest first.
    labels: list[GitVersionLabel]


class GitGraphEntry(GitMilestoneEntry):
    # One commit on a branch's first-parent spine, for the graph rail: the
    # milestone fields plus the topology the rail draws edges from.
    # All parent SHAs — first is the previous spine commit, second (on a merge
    # milestone) the folded ledger tip. The rail's magnifier gate derives from
    # this: >= 2 parents ⇔ folded saves exist (the engine never commits an
    # empty fold).
    parents: list[str] = Field(default_factory=list)


class GitGraphBranch(BaseModel):
    # One working pair in the graph forest (its ledger implicit, as in the
    # branch manager). Archived pairs are included; the client filters.
    name: str
    is_archived: bool
    is_current: bool
    tip_sha: str
    # Fork attachment, derived from git ancestry (claim-based over FULL
    # first-parent spines): the newest spine commit already
    # owned by an earlier-processed branch, and that branch's name. Both null
    # for the root branch of each tree in the forest. Reported even when the
    # commit falls outside the windowed entries.
    fork_point_sha: str | None = None
    fork_of: str | None = None
    # The SAVE commit this branch was actually spawned from, when that differs
    # from the fork-point milestone: forking at a save crystallizes an
    # anchoring merge as the fork's oldest own commit, and its second parent
    # is the save — reported only when that save belongs to the PARENT pair's
    # history (folded into a later parent milestone, or still pending on the
    # parent's ledger). Null for ordinary milestone-level forks (whose
    # anchoring second parent is the fork's OWN ledger save) and for branches
    # with no fork point. UI: the spawn chip anchors to this save's row
    # whenever it is visible (its containing fold expanded).
    fork_source_sha: str | None = None
    # The parent-spine milestone whose fold CONTAINS fork_source — the
    # milestone that visually "takes credit" for the spawn while its saves are
    # collapsed. Null when fork_source is unset, or when the source save is
    # still pending on the parent's ledger (not yet folded into any parent
    # milestone). UI: the spawn chip anchors here when the source save's row
    # is not visible, falling back to fork_point_sha when this is null too.
    fork_credit_sha: str | None = None
    # True when the full spine is longer than the requested limit (entries are
    # windowed to the newest ``limit``; fork points are not).
    truncated: bool = False
    # Newest-first first-parent spine, windowed to the limit.
    entries: list[GitGraphEntry] = Field(default_factory=list)


class GitGraphResponse(BaseModel):
    working_branch: str | None = None
    # Deterministic branch processing order (the current working branch first,
    # then spine depth desc, then name) — doubles as the stable lane order so
    # clients never re-derive it.
    order: list[str] = Field(default_factory=list)
    branches: list[GitGraphBranch] = Field(default_factory=list)


class GitCommitRef(BaseModel):
    sha: str
    short_sha: str
    message: str
    version_label: str | None = None
    is_root: bool = False


class GitCommitContext(BaseModel):
    sha: str
    short_sha: str
    message: str
    timestamp: str
    is_root: bool = False
    is_milestone: bool = False
    version_label: str | None = None
    # The LATEST milestone at this commit (its working-chain anchor), and the
    # number of commits between that milestone's ledger fold-point and this commit.
    nearest_milestone: GitCommitRef
    distance: int = 0
    # Optional: commits between a caller-supplied base commit and this one
    # (``rev-list --count base..self``). Populated only when ``commit-context`` is
    # queried with ``?base=`` — the historic↔current delta for the compare UI.
    delta_from_base: int | None = None


class GitFileChange(BaseModel):
    # Rename-aware (`-M`) per-file change in a ledger save.
    # status: single git status letter — M/A/D/R/C/T. old_path is set for R/C.
    status: str
    path: str
    old_path: str | None = None


class GitLedgerSave(BaseModel):
    sha: str
    short_sha: str
    message: str
    timestamp: str
    files: list[GitFileChange] = Field(default_factory=list)


class GitLedgerSavesResponse(BaseModel):
    # The ledger saves folded into one milestone (its second-parent run), or the
    # pending saves on the ledger ahead of the working tip (next-milestone preview).
    saves: list[GitLedgerSave] = Field(default_factory=list)


class GitBranchItem(BaseModel):
    name: str
    is_current: bool
    is_archived: bool
    last_commit_time: str = ""


class GitBranchListResponse(BaseModel):
    current: str
    branches: list[GitBranchItem] = Field(default_factory=list)


class GitManagedBranch(BaseModel):
    # A working branch as the branch manager sees it (its ledger is implicit).
    name: str
    is_current: bool
    is_archived: bool
    has_unmerged_saves: bool
    # True only for the current branch when the working tree has tracked,
    # uncommitted changes — archive/delete would have to switch away and can't.
    has_uncommitted_changes: bool = False
    # The branch's and its ledger's tips as listed (the ledger's None before it
    # spawns), which a delete names back so it acts on the branch it described.
    tip: str
    ledger_tip: str | None = None
    # HEAD is on the branch or its ledger, whether or not the clone records it as its
    # working branch (a checkout in a terminal): an archive or delete leaves it as it
    # leaves the current branch.
    is_checked_out: bool = False


class GitDeletedBranch(BaseModel):
    # A trash entry: one deletion, restorable under its branch name or another.
    id: str
    branch: str
    deleted_at: str | None = None
    was_archived: bool = False


class GitRemoteBranch(BaseModel):
    """A branch a remote holds that the clone has none of the same name for (a
    teammate's), as the last fetch left it."""

    remote: str
    name: str
    tip: str
    # Its save ledger's tip on the remote, when the remote has one.
    ledger_tip: str | None = None
    # Who recorded its latest save (the ledger's tip, else the branch's) and when.
    recorded_by: str | None = None
    recorded_at: str | None = None


class GitKnownRemote(BaseModel):
    name: str
    # Its default as the project last knew it, for the editor's words only.
    default_branch: str | None = None


class GitUnreachableRemote(BaseModel):
    remote: str
    message: str


class GitRemoteRefreshResponse(BaseModel):
    remote_branches: list[GitRemoteBranch] = Field(default_factory=list)
    unreachable: list[GitUnreachableRemote] = Field(default_factory=list)


class GitRemoteAccess(BaseModel):
    # A remote's access (specs/git-integration): `ready` it answered and nothing asked for a
    # sign-in, `sign_in` the analyst must sign in to `host` (the URL's host without userinfo,
    # null when it names none), `unreachable` it could not be reached. `message` is the
    # server's words for the last two, and on `ready` its caution when the host refused
    # permission to push.
    remote: str
    host: str | None = None
    state: Literal["ready", "sign_in", "unreachable"]
    message: str | None = None


class GitSignInRequest(BaseModel):
    remote: BoundedName


class GitWorkingBranchesResponse(BaseModel):
    current: str | None = None
    branches: list[GitManagedBranch] = Field(default_factory=list)
    # The trash, newest deletion first.
    deleted: list[GitDeletedBranch] = Field(default_factory=list)
    # Teammates' branches from the remote-tracking refs, by remote then name.
    remote_branches: list[GitRemoteBranch] = Field(default_factory=list)
    # The configured remotes: Refresh and Create from latest are offered only where there is one.
    remotes: list[GitKnownRemote] = Field(default_factory=list)


class GitRestoreRequest(BaseModel):
    branch: BoundedName


class GitRestoreResponse(BaseModel):
    restored_as: str


class GitCreateWorkingBranchRequest(BaseModel):
    # New working-branch name.
    name: BoundedName
    # Fork point: a milestone sha, or the sha of a pending save or of a save
    # folded into a milestone (crystallized into an anchoring milestone). None →
    # the current branch's latest milestone (S38).
    at: BoundedName | None = None
    # Relocate the work after the fork point onto the new branch and switch to
    # it, rewinding the current branch (vs. spinning off a parallel line).
    move: bool = False
    # Open the new branch at once, leaving the current branch's refs as they
    # were. Not with ``move``, which already opens it.
    switch: bool = False
    # Start the branch where this remote's default branch is now, read afresh, and
    # open it: the next change after a pull request merged. Not with ``at`` or
    # ``move``: it forks no local branch.
    from_remote: BoundedName | None = None
    settle: GitSettleUnrecorded | None = None


class GitCreateWorkingBranchResponse(BaseModel):
    working_branch: str
    # Whether in-progress work was relocated onto the new branch.
    moved: bool
    # Whether HEAD now sits on the new branch (the client reloads when so).
    switched: bool
    last_save_sha: str | None = None


class GitPrefs(BaseModel):
    # Per-clone UI preferences (the "whole local environment" scope). Used for
    # both the GET response and the POST body.
    skip_switch_confirm: bool = False


class GitArchiveRequest(BaseModel):
    branch: BoundedName
    settle: GitSettleUnrecorded | None = None


class GitArchiveResponse(BaseModel):
    archived_as: str


class GitBranchSeen(BaseModel):
    """A branch as the delete's confirmation described it: its two tips, as the branch
    manager listed them, and whether it was the branch the project is on."""

    tip: BoundedName
    ledger_tip: BoundedName | None = None
    is_current: bool
    is_checked_out: bool


class GitDeleteBranchRequest(BaseModel):
    branch: BoundedName
    # Override the unmerged-ledger-saves refusal (S32: loss is real on delete).
    confirm: bool = False
    # What the confirmation showed; the delete is refused when the branch has moved since.
    seen: GitBranchSeen


class GitDeleteBranchResponse(BaseModel):
    status: str = "ok"
    branch: str
    # The trash entry the deletion became, for an undo to restore.
    trash_id: str


class GitUndeleteRequest(BaseModel):
    # The trash entry to restore.
    id: BoundedName
    # Restore under this name instead of the branch's own (when that is taken).
    as_name: BoundedName | None = None


class GitUndeleteResponse(BaseModel):
    status: str = "ok"
    branch: str


class GitRepairPairRequest(BaseModel):
    # The ledger of a broken pair, as readiness's `broken_pairs` names it.
    ledger: BoundedName


class GitRepairPairResponse(BaseModel):
    # The whole pair after the repair: its working branch and its save ledger.
    working: str
    ledger: str


class GitRemoteLeg(BaseModel):
    # Divergence of one local branch (the working branch or its ledger) vs its
    # remote-tracking ref. `status` carries the tri-state honesty (F2):
    # "untracked" = never pushed to this remote / not spawned locally yet (NOT
    # the same as in-sync); "unknown" = the count couldn't be read; otherwise the
    # measured state. ahead/behind are null unless measured.
    status: Literal["untracked", "unknown", "synced", "ahead", "behind", "diverged"]
    ahead: int | None = None
    behind: int | None = None


class GitRemote(BaseModel):
    # One existing remote, for the deliberate-push dropdown (S16) and the passive
    # behind-remote surface (P7). `working`/`ledger` carry the per-leg structured
    # state (F6):
    # ledger divergence — the two-machine save accident — is visible, not just the
    # working leg. Read from locally-known remote refs (a throttled pair fetch
    # freshens them first); null when no working branch is set.
    name: str
    url: str | None = None
    working: GitRemoteLeg | None = None
    ledger: GitRemoteLeg | None = None
    # The remote's default as the project last knew it, for the editor's words only.
    default_branch: str | None = None
    # Whether the panel offers Sign in to Azure DevOps' pipelines beside this remote: this
    # computer is known to hold no sign-in they take (specs/git-integration).
    pipeline_sign_in: bool


class GitRemotesResponse(BaseModel):
    remotes: list[GitRemote] = Field(default_factory=list)
    # The branch ahead/behind is computed for (the clone's working branch), or
    # null when none is set.
    working_branch: str | None = None


class GitPushRequest(BaseModel):
    remote: BoundedName


class GitCiSecrets(BaseModel):
    # The deploy's GitHub secrets on a pushed remote's repository (OWNER/REPO), as a
    # Push or Set from .env found them (specs/cli). `ready`: it has every one; `missing`:
    # it lacks `missing`; `unknown`: its secrets could not be read. `problem` says why
    # they could not be read or set.
    repository: str
    state: Literal["ready", "missing", "unknown"]
    missing: list[str] = Field(default_factory=list)
    newly_set: list[str] = Field(default_factory=list)
    problem: str | None = None


class GitCiSecretsRequest(BaseModel):
    remote: BoundedName


class GitCiPipeline(BaseModel):
    # The Azure DevOps pipeline that runs a pushed project's azure-pipelines.yml, and the
    # build validation policy that runs it on pull requests, on a pushed remote's repository
    # (ORGANIZATION/PROJECT/REPOSITORY), as a Push found or made them (specs/cli). `ready`:
    # it has both; `missing`: it lacks `missing`, which the Push could not make or left as
    # someone set it; `unknown`: they could not be read. `created` names what this Push
    # made, and `problem` says why either could not be read or made.
    repository: str
    state: Literal["ready", "missing", "unknown"]
    missing: list[Literal["pipeline", "policy"]] = Field(default_factory=list)
    created: list[Literal["pipeline", "policy"]] = Field(default_factory=list)
    problem: str | None = None


class GitPackageLock(BaseModel):
    # The package lock a CI run of the branch kept, which a Push in a project whose computers
    # bar uv brings in (specs/git-integration, The package lock CI made). `committed`:
    # recorded and committed on its own, so the push sends it; `saved`: recorded as a save,
    # which goes with the next Commit; `not-taken`: not brought in, or its run on Azure
    # DevOps not started, *reason* saying why and what to do, the push going ahead;
    # `pending`: nothing to bring in yet on Azure DevOps, where the Push starts CI's Package
    # lock run, *reason* saying what is awaited. *reason* is set with those two alone.
    state: Literal["committed", "saved", "not-taken", "pending"]
    reason: str | None

    @model_validator(mode="after")
    def _reason_only_where_it_is_said(self) -> GitPackageLock:
        if (self.state in ("not-taken", "pending")) != (self.reason is not None):
            raise ValueError("reason is set when, and only when, the lock is not taken or pending")
        return self


class GitCiLockRequest(BaseModel):
    # Have CI make it from a tab showing this working branch, refused as a save from it is
    # when another tab or a terminal has moved the project since (refuse_another_branch).
    working_branch: BoundedName


class GitCiLockResponse(BaseModel):
    # Have CI make it: each path recorded, written or removed, as one save, and the haute
    # requirement written to pyproject.toml when it was raised (haute._ci_lock_offer).
    files: list[str]
    haute_requirement: str | None


class GitPushResponse(BaseModel):
    remote: str
    working_branch: str
    # The working branch's commit this Push published: what a step after the push acts on,
    # whatever the clone's branch has become since.
    working_sha: str
    ledger_branch: str
    default_branch: str
    bootstrapped_default: bool = False
    # Explicit branch refs submitted (never --follow-tags additions).
    pushed_refs: list[str] = Field(default_factory=list)
    # Null for a remote the deploy's secrets do not apply to (not GitHub, say).
    ci_secrets: GitCiSecrets | None = None
    # Null for a remote no Azure DevOps pipeline applies to (not Azure Repos, say).
    ci_pipeline: GitCiPipeline | None = None
    # Null unless this Push brought in the package lock a CI run kept, or could not.
    package_lock: GitPackageLock | None = None


class GitBranchAwayRequest(BaseModel):
    remote: BoundedName
    settle: GitSettleUnrecorded | None = None


class GitBringInCheckRequest(BaseModel):
    remote: BoundedName


class GitIncomingCommit(BaseModel):
    """One of the default's first-parent commits a bring-in would bring in."""

    sha: str
    short_sha: str
    subject: str
    author: str
    timestamp: str


class GitConflictFile(BaseModel):
    """One path of a file conflict, at one side."""

    path: str
    state: Literal["changed", "added", "deleted"]
    # Its content when the blob is text and at most 256 KiB.
    text: str | None = None
    binary: bool = False
    too_large: bool = False


class GitConflictSide(BaseModel):
    """One side of a conflict: the analyst's branch ("yours") or the default's ("theirs")."""

    state: Literal["changed", "added", "deleted", "kept"]
    # A node conflict's code and settings text.
    code: str | None = None
    settings: str | None = None
    # A node conflict's inputs, in the order its code binds them.
    inputs: list[str] = Field(default_factory=list)
    # A module conflict's module code, or an interface conflict's interface.
    text: str | None = None
    too_large: bool = False
    # A file conflict's paths.
    files: list[GitConflictFile] = Field(default_factory=list)


class GitMergeConflict(BaseModel):
    id: str
    kind: Literal["node", "module", "interface", "submodel", "pipeline", "file"]
    # The module file a node, module, interface or submodel conflict is in; null for a file.
    module_file: str | None = None
    node: str | None = None
    label: str
    yours: GitConflictSide
    theirs: GitConflictSide


class GitMergeProblem(BaseModel):
    """A merged pipeline that does not load: its path and the loader's message."""

    path: str
    message: str


class GitBringInCheck(BaseModel):
    remote: str
    default_branch: str
    working_branch: str
    default_sha: str
    working_sha: str
    up_to_date: bool
    incoming: list[GitIncomingCommit] = Field(default_factory=list)
    # How many more incoming commits there are than `incoming` lists.
    incoming_more: int = 0
    conflicts: list[GitMergeConflict] = Field(default_factory=list)
    # The pipelines were merged node by node, so `whole_pipelines` may be sent.
    pipelines_merged: bool = False
    # The rules' merge left no conflict of any kind but does not load.
    unloadable: GitMergeProblem | None = None


class GitConflictChoice(BaseModel):
    id: BoundedPath
    take: Literal["yours", "theirs"]


class GitBringInRequest(BaseModel):
    remote: BoundedName
    # The branch, its tip and the default's commit the Check showed.
    working_branch: BoundedName
    default_branch: BoundedName
    default_sha: BoundedName
    working_sha: BoundedName
    choices: list[GitConflictChoice] = Field(default_factory=list, max_length=10_000)
    # Keep all the analyst's pipelines or take all of the default's.
    whole_pipelines: Literal["yours", "theirs"] | None = None
    settle: GitSettleUnrecorded | None = None


class GitBringInResponse(BaseModel):
    """The milestone a bring-in recorded."""

    sha: str
    short_sha: str
    working_branch: str
    default_branch: str
    # The version labels (without `version/`) the clone now holds too.
    labels_added: list[str] = Field(default_factory=list)


class GitBranchAwayResponse(BaseModel):
    # M3: the local (forked) pair was set aside under a dated name and the
    # canonical branch name repointed to the remote's tips — both lineages kept,
    # nothing rewritten (S35: the new name is surfaced, never silent).
    # `working_branch` is the unchanged canonical name now tracking the remote;
    # `set_aside_as` is the dated name preserving the local divergent work.
    working_branch: str
    set_aside_as: str


class GitFastForwardRequest(BaseModel):
    remote: BoundedName
    settle: GitSettleUnrecorded | None = None


class GitFastForwardResponse(BaseModel):
    # A conflict-free catch-up (P7 D1/D2): the working pair advanced to the
    # remote's tips by fast-forward only (never a merge). `fast_forwarded` lists
    # the refs that actually moved (working and/or the ledger), and `labels_added`
    # the version labels the remote has on them that the clone now holds too (none
    # moved and only labels added: a label published for a milestone already here).
    remote: str
    working_branch: str
    fast_forwarded: list[str]
    labels_added: list[str]


class GitUpstreamStatusResponse(BaseModel):
    # A fork's measured relationship to the parent it was forked from.
    # `working`/`ledger` carry the same per-leg honesty as every other
    # divergence surface; `can_fast_forward` is the single predicate the
    # catch-up affordance keys on, and `message` is hand-authored prose safe to
    # surface verbatim.
    parent_url: str
    # Which published generation of the parent the comparison was made against.
    parent_generation: int
    working: GitRemoteLeg
    ledger: GitRemoteLeg
    can_fast_forward: bool
    checked_at: str
    message: str


class GitPushRejection(BaseModel):
    # A non-fast-forward push rejection, carrying the per-leg divergence so the UI
    # can show the honest fork instead of a dead-end string (P7 M7/M6). Delivered
    # as the body of a 409 response. `status` is a fixed discriminator the client
    # keys on; `working`/`ledger` are the legs recomputed from a fetch taken at the
    # moment of rejection (`ledger` null when the ledger isn't spawned); `message`
    # is a hand-written, leg-naming explanation safe to surface verbatim.
    status: Literal["rejected_diverged"] = "rejected_diverged"
    remote: str
    working: GitRemoteLeg
    ledger: GitRemoteLeg | None = None
    message: str
    # X3: True when the remote dropped a commit this clone had published (a
    # rebase/force-push upstream), not an ordinary divergence — the UI says so
    # distinctly and points at a person-reconciles off-ramp.
    is_rewrite: bool = False


# ---------------------------------------------------------------------------
# Data In/Out format capabilities (dataInput / dataOutput node editors)
# ---------------------------------------------------------------------------


class _StrictIoCapabilitiesModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IoInputCapability(_StrictIoCapabilitiesModel):
    modes: list[Literal["scan", "read"]]
    arguments: dict[str, list[str]]
    engines_missing: list[str]
    cache_mode: Literal["direct", "snapshot"]
    direct_bounded: bool
    needs_schema_when_bounded: bool
    source_is_folder: bool
    snapshot_build: Literal["bounded", "admitted_eager", "unsupported"]
    cached_read: bool


class IoOutputCapability(_StrictIoCapabilitiesModel):
    modes: list[Literal["sink", "write"]]
    arguments: dict[str, list[str]]
    engines_missing: list[str]
    native_sink: bool
    eager_writer: bool
    publication: Literal["atomic_file", "transactional"]


class IoFormatCapability(_StrictIoCapabilitiesModel):
    name: str
    label: str
    group: Literal["file", "database", "lakehouse", "inline"]
    extensions: list[str]
    unstable: bool
    input: IoInputCapability | None = None
    output: IoOutputCapability | None = None


class IoFieldCapability(_StrictIoCapabilitiesModel):
    name: str
    label: str
    kind: Literal["path", "connection", "text", "query", "table", "records"]
    required: bool


class IoCapabilityGroup(_StrictIoCapabilitiesModel):
    name: Literal["file", "database", "lakehouse", "databricks", "inline"]
    label: str
    input_available: bool
    output_available: bool
    cache_modes: list[Literal["direct", "snapshot"]]
    input_fields: list[IoFieldCapability]
    output_fields: list[IoFieldCapability]
    formats: list[IoFormatCapability]


class IoCapabilitiesResponse(_StrictIoCapabilitiesModel):
    schema_version: Literal[1]
    groups: list[IoCapabilityGroup]


# These models name a model defined further down this file, so pydantic leaves
# them unbuilt until first use. That lazy build is not thread-safe: two request
# threads completing it at once can leave the class without a validator. Build
# them at import instead.
OptimiserFrontierResponse.model_rebuild()
GitMilestoneFork.model_rebuild()
