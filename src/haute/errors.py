"""Typed error hierarchy for Haute.

The core error family defined in this module roots at :class:`HauteError`:
``ConfigError``, ``ParseError``, ``ExecutionError``, ``DeployError`` and the
other classes below all derive from it, so a single ``except HauteError``
catches any of them. Each subclass also accepts arbitrary ``**context`` kwargs
that are rendered into ``str(err)`` so structured information (paths, node IDs,
missing features) reaches log lines and tracebacks without callers having to
format it manually.

Not every Haute exception lives here. A number of domain-specific exceptions
are defined next to the code that raises them and deliberately derive from a
stdlib base instead of ``HauteError`` — for example resource-exhaustion errors
extend ``MemoryError``, deadline errors extend ``TimeoutError``, validation
errors extend ``ValueError`` (via :class:`HauteValidationError`, defined in
``_validation_error.py`` and re-exported here for convenience), and
missing-artifact errors extend ``FileNotFoundError`` so that existing
``except MemoryError`` / ``except TimeoutError`` / ``except ValueError`` /
``except FileNotFoundError`` handlers keep catching them. A single
``except HauteError`` therefore does not
catch the entire Haute error surface; catch the relevant stdlib base (or the
specific exception class) when you need those. The classes defined in this
module are the ones the ``HauteError`` promise applies to.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, ClassVar, TypeGuard

from haute._validation_error import ConfigSettingError as ConfigSettingError
from haute._validation_error import HauteValidationError as HauteValidationError
from haute._validation_error import restore_exception

#: Context fields that hold a node by the key the flat graph runs it under.
NODE_KEY_CONTEXT_FIELDS = frozenset(
    {"node_id", "source_node_id", "target_node_id", "parent_id", "left_parent", "right_parent"}
)


class HauteError(Exception):
    """Root of the Haute exception hierarchy."""

    error_code: ClassVar[str | None] = None
    public_fields: ClassVar[tuple[str, ...]] = ()

    def __init__(self, message: str = "", **context: Any) -> None:
        self.message = message
        self.context: dict[str, Any] = dict(context)
        #: The nodes the context holds by key, by display name, for the rendered text only.
        self.node_names: dict[str, str] = {}
        _name_nodes_in_execution(self)
        super().__init__(self._render())

    def _name_nodes(self, name_of: Callable[[str], str]) -> None:
        """Name each node the context holds by key (:data:`NODE_KEY_CONTEXT_FIELDS`) by
        ``name_of(key)`` in the rendered text, so it never shows a runtime key
        (specs/server-api/low-level.md, "Node addresses"). ``context`` keeps the keys."""
        self.node_names = {
            field: name_of(value)
            for field, value in self.context.items()
            if field in NODE_KEY_CONTEXT_FIELDS and isinstance(value, str)
        }
        self.args = (self._render(),)

    def _render(self) -> str:
        if not self.context:
            return self.message
        rendered_ctx = (
            "(" + ", ".join(self._render_item(k, v) for k, v in self.context.items()) + ")"
        )
        if not self.message:
            return rendered_ctx
        return f"{self.message} {rendered_ctx}"

    def _render_item(self, field: str, value: Any) -> str:
        name = self.node_names.get(field)
        if name is None:
            return f"{field}={value}"
        return f"{field.removesuffix('_id')}={name}"

    def __str__(self) -> str:
        return self._render()

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self._render()!r})"

    def __reduce__(self) -> tuple[Any, ...]:
        return (restore_exception, (type(self), self.args, dict(self.__dict__)))

    def to_payload(self) -> dict[str, Any]:
        """Return the stable public payload for a typed contract error.

        Ordinary Haute errors deliberately have no public code or fields.  The
        small set of versioned contract errors below opts in explicitly so a
        route or background-job adapter never has to scrape ``str(exc)``.
        """
        if self.error_code is None:
            return {"message": str(self)}
        payload: dict[str, Any] = {
            "error_code": self.error_code,
            "message": self.message,
        }
        for field_name in self.public_fields:
            payload[field_name] = getattr(self, field_name)
        return payload


def _name_nodes_in_execution(error: HauteError) -> None:
    """Name *error*'s nodes through the walk or execution raising it, when one is running:
    its text is rendered again later (``__str__``, a worker's pickle), after it."""
    if not any(field in NODE_KEY_CONTEXT_FIELDS for field in error.context):
        return
    from haute._execution_context import current_node_namer

    name_of = current_node_namer()
    if name_of is not None:
        error._name_nodes(name_of)


_FAILING_NODE_ATTRIBUTE = "haute_failing_node"
_FAILING_NODE_NAME_ATTRIBUTE = "haute_failing_node_name"


def mark_failing_node(exc: BaseException, node_id: str) -> None:
    """Record that *exc* was raised while the graph walk built or ran *node_id*, and the
    name the walk gives that node, so whoever answers the failure later can name it.

    The innermost record wins: a failure already marked keeps its node. A
    failure a lazy frame raises only when a later caller reads its schema is
    never marked, because no node was running when it was raised.
    """

    if failing_node(exc) is None:
        setattr(exc, _FAILING_NODE_ATTRIBUTE, node_id)
        from haute._execution_context import current_node_namer

        name_of = current_node_namer()
        setattr(exc, _FAILING_NODE_NAME_ATTRIBUTE, node_id if name_of is None else name_of(node_id))


def failing_node(exc: BaseException) -> str | None:
    """The node the graph walk was building or running when *exc* was raised."""

    node_id = getattr(exc, _FAILING_NODE_ATTRIBUTE, None)
    return node_id if isinstance(node_id, str) else None


def failing_node_name(exc: BaseException) -> str | None:
    """The name of :func:`failing_node`'s node, as the walk named it when it marked *exc*."""

    name = getattr(exc, _FAILING_NODE_NAME_ATTRIBUTE, None)
    return name if isinstance(name, str) else failing_node(exc)


def is_public_contract_error(exc: BaseException) -> TypeGuard[HauteError]:
    """Return whether *exc* opts into the versioned public error contract.

    A stable ``error_code`` is the explicit opt-in.  Keeping the predicate in
    the core error module lets execution code fail these errors loudly without
    importing the HTTP adapter (and its FastAPI dependency).
    """

    return isinstance(exc, HauteError) and exc.error_code is not None


class RequestRefusedError(HauteError):
    """A service's refusal of a request, said as its caller is to hear it.

    Services raise this, never an HTTP exception: the application handler answers it
    with ``status_code`` and ``detail`` (a message, or a structured detail the client
    reads), a background job records the same two on its failed state, and the
    assistant shows the message. A subclass names the reason and so the status, as
    ``PipelineRepairError`` and ``SubmodelValidationError`` carry theirs; the base
    takes the status of a refusal another failure decided.
    """

    status: ClassVar[int] = 400

    def __init__(
        self,
        detail: str | Mapping[str, Any],
        *,
        status_code: int | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self.detail = detail
        self.status_code = self.status if status_code is None else status_code
        #: Response headers the refusal is answered with, such as ``Retry-After``.
        self.headers = dict(headers or {})
        message = detail if isinstance(detail, str) else detail.get("message")
        super().__init__(message if isinstance(message, str) else str(detail))


class InvalidRequestError(RequestRefusedError):
    """The request cannot be acted on as it is asked (400)."""

    status = 400


class ForbiddenError(RequestRefusedError):
    """The request asks for what it may not have, such as a path outside the project (403)."""

    status = 403


class NotFoundError(RequestRefusedError):
    """What the request names does not exist (404)."""

    status = 404


class ConflictError(RequestRefusedError):
    """The request conflicts with the current state of what it acts on (409)."""

    status = 409


class GoneError(RequestRefusedError):
    """What the request names existed, and has expired (410)."""

    status = 410


class UnprocessableError(RequestRefusedError):
    """The request is well formed, but what it acts on cannot answer it (422)."""

    status = 422


class ServiceFailedError(RequestRefusedError):
    """The service failed, in words it can safely say (500)."""

    status = 500


class InsufficientMemoryError(RequestRefusedError):
    """There is not enough memory to do what the request asks now (507)."""

    status = 507


class PathOutsideProjectError(HauteError):
    """A path leaves the directory it must stay inside.

    Raised by :func:`haute._sandbox.contained_path`; the API answers 403.
    """


class InvalidPathError(HauteError):
    """A path string that cannot name a file (it holds a NUL byte); the API answers 400."""


class ConfigError(HauteError):
    """Configuration loading or validation failure."""


class NodeConfigError(ConfigError, HauteValidationError):
    """A node setting the builder cannot run with: missing, malformed or out of range.

    The user can fix it on the node, so it opts into the public contract: the
    message names the setting and what is wrong with it, and reaches the client
    as HTTP 422 (background ``contract_error``) instead of an internal error.
    It is also a :class:`HauteValidationError`, and so a ``ValueError``: the
    chunk planner and the RAM estimator, which only ask whether they can plan
    the node, keep treating it as "cannot plan" without knowing this type.
    """

    error_code = "node_config_invalid"
    public_fields = ("setting",)

    def __init__(self, message: str, *, setting: str) -> None:
        self.setting = setting
        super().__init__(message, setting=setting)


class ModelResolutionError(ConfigError):
    """An MLflow reference that does not resolve to one model, or a copy that is not it.

    The message names the reference and the candidates the run holds; ``context``
    carries ``reference`` and ``candidates`` for a caller that reads them, and is
    not rendered a second time.
    """

    def _render(self) -> str:
        return self.message


class MlflowConfigError(ConfigError):
    """Invalid or incomplete MLflow tracking-destination configuration.

    Raised for an explicitly selected mode with a missing prerequisite, an
    unsupported tracking-URI form, or a malformed ``[mlflow]`` table. It is
    never downgraded to a silent fallback mode; only the MLflow
    status/settings endpoints catch it, to report the reason.
    """

    error_code = "mlflow_config_invalid"


class ParseError(HauteError):
    """Pipeline source parsing failure."""


class GraphStructureError(HauteError):
    """A graph whose edges cannot be run as they are: they close a loop, or name a node the
    graph does not hold. Its message names the nodes and what to change, so every edge
    answers it as a refusal of the graph it was sent (``graph_refused``), never an incident."""


class ExecutionError(HauteError):
    """Runtime execution failure."""


class DataOutputRowsError(ExecutionError):
    """A Data Output's rows failed to compute: the pipeline's own data met an operation it
    could not take (a strict cast meeting a bad value), found only when the write collected
    the plan. The message names the Data Output and gives the Polars error as a preview
    records a node's, without the plan Polars appends."""


class ModelNotInDiskCacheError(ExecutionError):
    """A model load restricted to the local disk model cache found no cached model.

    Raised where an unrestricted load would resolve the model through a
    tracking server or registry and download it (the assistant's data check
    never does either).
    """


class PreambleError(ExecutionError):
    """Raised when the pipeline preamble fails to compile or execute."""

    error_code = "preamble_failed"
    public_fields = ("source_line",)

    def __init__(self, message: str, source_line: int | None = None) -> None:
        self.source_line = source_line
        super().__init__(message)


class GlobalConstantError(ExecutionError):
    """A read of ``global_constants`` that cannot resolve to a value.

    It has no public ``error_code`` on purpose: it is an ordinary node-local
    failure, so a preview shows it on the node that read the constant and keeps
    previewing the rest, and every other run stops with it.
    """

    def __init__(
        self,
        message: str,
        *,
        constant: str | None = None,
        source: str | None = None,
        node: str | None = None,
    ) -> None:
        self.constant = constant
        self.source = source
        self.node = node
        super().__init__(message)


class ContractResolutionError(ExecutionError):
    """Raised when profiled production execution cannot resolve a node contract."""

    error_code = "contract_resolution_failed"
    public_fields = ("node_id", "node_type", "failure_kind")

    def __init__(
        self,
        message: str,
        *,
        node_id: str,
        node_type: str,
        failure_kind: str,
    ) -> None:
        self.node_id = node_id
        self.node_type = node_type
        self.failure_kind = failure_kind
        super().__init__(
            message,
            node_id=node_id,
            node_type=node_type,
            failure_kind=failure_kind,
        )


class BoundedMemoryUnsupportedError(ExecutionError):
    """Raised when a bounded-memory execution path cannot stay bounded."""


class GroupByExecutionUnsupportedError(BoundedMemoryUnsupportedError):
    """Raised before a group-by that cannot honour its admission contract."""

    error_code = "group_by_execution_unsupported"
    public_fields = (
        "node_id",
        "operator",
        "profile",
        "reason_code",
        "remediation",
        "estimated_peak_bytes",
        "headroom_bytes",
    )

    def __init__(
        self,
        message: str,
        *,
        node_id: str,
        operator: str,
        profile: str,
        reason_code: str,
        remediation: str,
        estimated_peak_bytes: int | None,
        headroom_bytes: int | None,
    ) -> None:
        self.node_id = node_id
        self.operator = operator
        self.profile = profile
        self.reason_code = reason_code
        self.remediation = remediation[:512]
        self.estimated_peak_bytes = estimated_peak_bytes
        self.headroom_bytes = headroom_bytes
        super().__init__(
            message,
            node_id=node_id,
            operator=operator,
            profile=profile,
            reason_code=reason_code,
            remediation=self.remediation,
            estimated_peak_bytes=estimated_peak_bytes,
            headroom_bytes=headroom_bytes,
        )


class DeployError(HauteError):
    """Deploy validation or bundling failure."""


class QuoteInputError(HauteError):
    """A served request, framed for a Data Input deployed as the request input, that a
    deployment refuses: a quote that leaves out a column, holds a value its column does
    not, or is not an object. A public contract error: HTTP 422.
    """

    error_code = "quote_input_invalid"
    public_fields = ("column", "quote")

    def __init__(self, message: str, *, column: str | None, quote: int) -> None:
        self.column = column
        self.quote = quote
        super().__init__(message, column=column, quote=quote)


class NonFiniteOutputError(DeployError):
    """A deployed pipeline's answer holds a NaN or an infinity, which JSON cannot carry.

    ``column`` is the output column, a path into it when the value is nested
    (``pricing.premium``, ``items[1].value``); ``quote`` the quote's index in the request,
    from zero. A public contract error: the quote is answered with it, never a 500.
    """

    error_code = "output_not_finite"
    public_fields = ("column", "quote", "value")

    def __init__(self, *, column: str, quote: int, value: str) -> None:
        self.column = column
        self.quote = quote
        self.value = value
        super().__init__(
            f"Output {column!r} is {value} for the quote at index {quote}, and a response "
            "can carry only finite numbers: the pipeline divided by zero or overflowed "
            "for this quote's inputs.",
            column=column,
            quote=quote,
        )


class QuoteAnswerRowsError(DeployError):
    """A quote of a batch answered quote by quote gave no row or several.

    A batch is answered with one row per quote, so answer *i* is quote *i*'s.
    ``position`` counts the quote from one; sent alone, it is answered with every row it
    gives (specs/deploy).
    """

    error_code = "quote_answer_rows"
    public_fields = ("quotes", "position", "rows")

    def __init__(self, message: str, *, quotes: int, position: int, rows: int) -> None:
        self.quotes = quotes
        self.position = position
        self.rows = rows
        super().__init__(message)


class RequestRowCountError(ExecutionError):
    """A deployment proved to answer each quote with one row answered with another count."""

    def __init__(self, message: str, *, quotes: int, rows: int) -> None:
        self.quotes = quotes
        self.rows = rows
        super().__init__(message, quotes=quotes, rows=rows)


class FeatureMismatchError(HauteError):
    """Feature or categorical train-vs-score contract mismatch."""


class SchemaMismatchError(HauteError):
    """Raised when a source or node schema boundary is incompatible."""


class RatingFactorMissingError(SchemaMismatchError):
    """Raised when a configured rating factor is absent from the input schema."""

    error_code = "rating_factor_missing"
    public_fields = ("table", "factor")

    def __init__(self, message: str, *, table: str, factor: str) -> None:
        self.table = table
        self.factor = factor
        super().__init__(message, table=table, factor=factor)


class RatingFactorDtypeContractError(SchemaMismatchError):
    """Raised when a saved ratebook dtype contract cannot be applied safely."""

    error_code = "rating_factor_dtype_contract"
    public_fields = ("table", "factor", "saved_dtype", "input_dtype")

    def __init__(
        self,
        message: str,
        *,
        table: str,
        factor: str,
        saved_dtype: dict[str, Any] | None,
        input_dtype: dict[str, Any] | None,
    ) -> None:
        self.table = table
        self.factor = factor
        self.saved_dtype = saved_dtype
        self.input_dtype = input_dtype
        super().__init__(
            message,
            table=table,
            factor=factor,
            saved_dtype=saved_dtype,
            input_dtype=input_dtype,
        )


class RatingExtremaUndefinedError(ExecutionError):
    """Raised when a min/max rating combination has no defined value."""

    error_code = "rating_extrema_undefined"
    public_fields = ("output_column", "operation")

    def __init__(self, message: str, *, output_column: str, operation: str) -> None:
        self.output_column = output_column
        self.operation = operation
        super().__init__(message, output_column=output_column, operation=operation)


class LiveSwitchScenarioError(ExecutionError):
    """Raised when a configured live switch has no mapping for a scenario."""

    error_code = "live_switch_scenario_missing"
    public_fields = ("switch", "scenario", "available_mappings")

    def __init__(
        self,
        message: str,
        *,
        switch: str,
        scenario: str,
        available_mappings: Sequence[str],
    ) -> None:
        self.switch = switch
        self.scenario = scenario
        self.available_mappings = tuple(sorted(str(item) for item in available_mappings))
        super().__init__(
            message,
            switch=switch,
            scenario=scenario,
            available_mappings=self.available_mappings,
        )


class BatchSourceAmbiguousError(ConfigError):
    """A batch run under ``live`` whose Source Switches map more than one non-live source.

    A Data Output write and the optimiser never run on ``live``; under it they take the
    one non-live source the switches map. With several there is no such source, so the
    run is refused by name until the analyst chooses one in the toolbar.
    """

    error_code = "batch_source_ambiguous"
    public_fields = ("sources",)

    def __init__(self, *, sources: Sequence[str]) -> None:
        self.sources = tuple(sorted(sources))
        named = ", ".join(repr(source) for source in self.sources)
        super().__init__(
            f"This run needs a batch source, and the Source Switches map {named}. "
            "Choose one of them as the source in the toolbar and run again."
        )


class TraceCorrelationUnsupportedError(ExecutionError):
    """Raised when trace row relocation cannot compare its identity columns."""

    error_code = "trace_correlation_unsupported"
    public_fields = ("node_id", "key_columns", "dtypes", "reason_code")

    def __init__(
        self,
        message: str,
        *,
        node_id: str,
        key_columns: Sequence[str],
        dtypes: Sequence[str],
        reason_code: str,
    ) -> None:
        if len(key_columns) != len(dtypes):
            raise ValueError("key_columns and dtypes must be positionally aligned")
        self.node_id = node_id
        self.key_columns = tuple(str(item) for item in key_columns[:16])
        self.dtypes = tuple(str(item) for item in dtypes[:16])
        self.reason_code = reason_code
        super().__init__(
            message,
            node_id=node_id,
            key_columns=self.key_columns,
            dtypes=self.dtypes,
            reason_code=reason_code,
        )


class TraceRequestError(ExecutionError, HauteValidationError):
    """A trace its graph or its data cannot answer as asked.

    Each kind names itself with a stable ``error_code``, which a worker's error payload
    carries out of the process, so the trace route answers by type and never by the
    message's wording. It is also a ``ValueError``, as every refused trace has been.
    """


class TraceRowMismatchError(TraceRequestError):
    """No row of the target's data matches the clicked preview row any more."""

    error_code = "trace_row_mismatch"


class TraceRowAmbiguousError(TraceRequestError):
    """Several rows of the target's data match the clicked preview row."""

    error_code = "trace_row_ambiguous"


class TraceRowOutOfRangeError(TraceRequestError):
    """The clicked row index lies beyond the target's rows."""

    error_code = "trace_row_out_of_range"


class TraceTargetUnsupportedError(TraceRequestError):
    """The target is not a frame a row can be traced in: it emits several frames, or it is
    a Workbench Output whose table the trace cannot take."""

    error_code = "trace_target_unsupported"


class TraceTargetNotFoundError(TraceRequestError):
    """The trace names a target the graph does not hold."""

    error_code = "trace_target_not_found"


class NodeFailedError(ExecutionError):
    """A node's own code failed while a run walked it: a syntax error, a missing column.

    The user fixes it on the node, so it is a public contract error naming the node, as a
    preview shows the same failure on its node. A trace, a Data Output's Write, training
    and the optimiser each answer one through :mod:`haute._failure_answers`.
    """

    error_code = "node_failed"
    public_fields = ("node_id", "node")

    def __init__(
        self, message: str, *, node_id: str, node: dict[str, str | None] | None = None
    ) -> None:
        self.node_id = node_id
        #: The node by key, address and label (`haute._node_addresses.node_reference`).
        self.node = node
        super().__init__(message, node_id=node_id)


class InputFileError(ExecutionError):
    """An input's file whose bytes cannot be read as its format.

    The reader that found the fault raises it, naming the file as a message names one
    (from the project root, else by its own name) and, when it has one, the line and
    column of the fault. Examples are a JSON file that is not JSON or holds nothing, a
    CSV file saved in another encoding than UTF-8, and bytes that are not UTF-8. The
    message is about the analyst's own file, so it holds no locator outside the project
    and no secret, and every edge says it as written. A public contract error: HTTP 422.
    """

    error_code = "input_file_unreadable"
    public_fields = ("file", "line", "column")

    def __init__(
        self, message: str, *, file: str, line: int | None = None, column: int | None = None
    ) -> None:
        self.file = file
        self.line = line
        self.column = column
        super().__init__(message)


INPUT_PREPARATION_REASON_CODES: tuple[str, ...] = (
    "cap_unavailable",
    "build_failed",
    "source_invalid",
    "memory_limited",
    "cancelled",
    "timed_out",
    "path_too_long",
)


class InputPreparationError(ExecutionError):
    """Raised when automatic snapshot preparation cannot publish a generation.

    Carries digests and codes only: never a configured locator or a secret.
    """

    error_code = "input_preparation_failed"
    public_fields = (
        "node_id",
        "identity_digest",
        "build_class",
        "reason_code",
        "remediation",
    )

    def __init__(
        self,
        message: str,
        *,
        node_id: str,
        identity_digest: str,
        build_class: str,
        reason_code: str,
        remediation: str,
    ) -> None:
        if reason_code not in INPUT_PREPARATION_REASON_CODES:
            raise ValueError(f"unknown input preparation reason code: {reason_code!r}")
        self.node_id = node_id
        self.identity_digest = identity_digest
        self.build_class = build_class
        self.reason_code = reason_code
        self.remediation = remediation
        super().__init__(
            message,
            node_id=node_id,
            identity_digest=identity_digest,
            build_class=build_class,
            reason_code=reason_code,
        )


class SnapshotPlanInputsChangedError(ExecutionError):
    """Raised when a run's inputs changed after its seed plan was resolved.

    A seed plan names snapshot identities whose signatures sign the inputs as
    they were when the plan was resolved. Reading seeds computed from those
    inputs beside branches recomputed from newer ones would join two versions
    of the data, so the run stops and asks to be run again.
    """

    error_code = "snapshot_plan_inputs_changed"
    public_fields = ("target_node_id",)

    def __init__(self, *, target_node_id: str) -> None:
        self.target_node_id = target_node_id
        super().__init__(
            "This run's input data changed while it was starting; run it again.",
            target_node_id=target_node_id,
        )


class SnapshotCorruptError(ExecutionError):
    """Raised when a node's cached data is unreadable and names the node.

    A corrupt generation is reported, never silently repaired: an automatic
    capture surfaces it so the user decides. Without the node, every preview
    and run through that lineage failed with the store's own text and nothing
    said which node's cache to clear or rebuild, so the message named a problem
    the user could not act on.
    """

    error_code = "snapshot_corrupt"
    public_fields = ("node_id", "node_label")

    def __init__(self, *, node_id: str, node_label: str | None = None) -> None:
        self.node_id = node_id
        self.node_label = node_label
        super().__init__(
            f"The cached data for '{node_label or node_id}' is unreadable. "
            "Refresh that node to rebuild it, or clear it to run without a cache.",
            node_id=node_id,
            node_label=node_label,
        )
        if node_label is not None:
            # Raised where no walk names nodes (a plan's lease, a worker adopting it), its
            # text names the node by the label it carries, never by its key.
            self._name_nodes(lambda _key: node_label)


class SeedPlanExpiredError(ExecutionError):
    """Raised when a trace's seed plan names data that is no longer there.

    A trace reads exactly the snapshot generations its preview read. When one
    has been retired, or its point no longer has the identity the trace's graph
    produces there, the preview it explains is out of date and must be run
    again before its rows can be traced.
    """

    error_code = "preview_seed_plan_expired"
    public_fields = ("node_id",)

    def __init__(self, *, node_id: str) -> None:
        self.node_id = node_id
        super().__init__(
            "The cached data this preview was computed from has changed; "
            "refresh the preview and trace the row again.",
            node_id=node_id,
        )


class ContractMismatchError(HauteError):
    """Raised when a declared column contract does not match observed columns.

    Surfaces in three places:

    * **Parser** — an explicit ``contract=...`` kwarg in a pipeline source
      file disagrees with the contract the builder derives from the
      configured factors/tables/etc.
    * **Executor (input side)** — an upstream frame is missing columns
      that the current node's contract says it will read.  Without this
      check, Polars raises a cryptic ``ColumnNotFound`` deep in a lazy
      plan; with it, Haute names the exact missing column up-front.
    * **Executor (output side)** — a node's observed output is missing
      columns its contract promised to produce.

    The error always names the offending node id and the columns at
    fault, so a user can fix a typo'd contract in one edit.
    """


class ContractColumnsMissingError(ContractMismatchError):
    """A node's frame lacks columns its contract names, at a node boundary.

    ``context["missing"]`` keeps every missing column, and ``context["node_id"]`` the
    node's key, for callers. The rendered text, which a preview shows as it is, is the
    message alone: it names the node by its display name and at most five of the columns,
    so a long list never swamps it and no runtime key shows.
    """

    def _render(self) -> str:
        return self.message
