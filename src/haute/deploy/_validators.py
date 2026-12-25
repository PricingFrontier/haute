"""Pre-deploy validation - catch errors before they reach production."""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from numbers import Real
from pathlib import Path
from typing import Any, NamedTuple

import polars as pl

from haute._io import read_user_text
from haute._logging import get_logger
from haute._output_assembler import pruned_document
from haute._temporal_text import exact_rows
from haute._types import GLOBAL_CONSTANTS_FILE, PipelineGraph
from haute._workbench_config import read_workbench_config
from haute._workbench_folder import unresolved_references
from haute._workbench_form import (
    CHARGE_KEY,
    PREVIOUS_KEY,
    identity_clashes,
)
from haute._workbench_tables import key_collisions
from haute.deploy._config import (
    ResolvedDeploy,
    in_resolved_project,
    output_fields_are_valid,
    test_quote_files,
)
from haute.deploy._node_roles import DEPLOY_ARTIFACTS, is_workbench_input
from haute.deploy._response_json import served_temporal
from haute.deploy._scorer import QuoteRequest, reads_one_quote_per_request, score_graph

logger = get_logger(component="deploy.validators")

TestQuoteResult = dict[str, str | int | float]


@dataclass(frozen=True)
class _TestQuoteCase:
    input: dict[str, Any]
    expected: dict[str, Any] | None
    tolerance_pct: float


_GOLDEN_QUOTE_KEYS = frozenset({"input", "expected", "tolerance_pct"})


def _strip_metadata_fields(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if not k.startswith("_")}


def _parse_tolerance_pct(value: Any, *, row_index: int) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"test quote row {row_index}: tolerance_pct must be a non-negative number")
    tolerance = float(value)
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError(
            f"test quote row {row_index}: tolerance_pct must be a non-negative finite number"
        )
    # tolerance_pct is consumed as a raw FRACTION (0.01 == 1%), so a value
    # above 1 means >100% tolerance — almost always an operator who wrote
    # ``tolerance_pct: 5`` meaning 5%.  A 500% tolerance would silently pass
    # a wildly wrong quote, so reject it loudly rather than accept the footgun.
    if tolerance > 1:
        raise ValueError(
            f"test quote row {row_index}: tolerance_pct is a fraction (0.01 == 1%), "
            f"so it must not exceed 1; got {tolerance!r}. Did you mean "
            f"{tolerance / 100!r} (i.e. {tolerance!r}%)?"
        )
    return tolerance


def _parse_test_quote_case(row: Any, *, row_index: int) -> _TestQuoteCase:
    if not isinstance(row, dict):
        raise ValueError(f"test quote row {row_index}: expected a JSON object")

    unknown_keys = sorted(
        key for key in row if not key.startswith("_") and key not in _GOLDEN_QUOTE_KEYS
    )
    if unknown_keys:
        raise ValueError(
            f"test quote row {row_index}: unknown golden test quote key(s) "
            f"{unknown_keys}. Use '_' prefixes for metadata fields."
        )

    raw_input = row.get("input")
    if not isinstance(raw_input, dict):
        raise ValueError(f"test quote row {row_index}: input must be a JSON object")

    has_expected_key = "expected" in row
    raw_expected = row.get("expected")
    expected: dict[str, Any] | None
    if not has_expected_key and "tolerance_pct" in row:
        raise ValueError(f"test quote row {row_index}: expected must be a JSON object")
    if not has_expected_key:
        expected = None
    elif isinstance(raw_expected, dict):
        expected = dict(raw_expected)
    else:
        raise ValueError(f"test quote row {row_index}: expected must be a JSON object")

    tolerance_pct = _parse_tolerance_pct(
        row.get("tolerance_pct", 0.0),
        row_index=row_index,
    )
    return _TestQuoteCase(
        input=_strip_metadata_fields(raw_input),
        expected=expected,
        tolerance_pct=tolerance_pct,
    )


class EndpointCases(NamedTuple):
    """The cases of a test-quote file an endpoint prices, and how many it does not: the MTAs
    and the cancellations a workbench keeps beside its new quotes, which the underwriter app
    prices from the version of the policy each changes."""

    cases: list[_TestQuoteCase]
    left_out: int


def _file_cases(path: Path) -> list[_TestQuoteCase]:
    """The cases of the test-quote JSON file at *path*, one a row, as they are written."""
    raw = json.loads(read_user_text(path))
    if not isinstance(raw, list):
        raise ValueError("Expected a JSON array of quote objects")
    return [_parse_test_quote_case(row, row_index=i) for i, row in enumerate(raw)]


def endpoint_cases(path: Path, *, workbench: bool) -> EndpointCases:
    """The test-quote JSON file at *path* as an endpoint is sent it, one case a row: what every
    command that prices test quotes on an endpoint, or as one would, reads them through.

    With *workbench*, the endpoint's request input is a Workbench Input: an MTA or a cancellation
    is left out, and a new quote is compared without what its expected answer says it charges,
    which an endpoint does not work out. Any other input's quotes are as they are written,
    whatever their fields are named."""
    cases = _file_cases(path)
    if not workbench:
        return EndpointCases(cases, 0)
    sent = [_as_endpoint_takes(case) for case in cases if PREVIOUS_KEY not in case.input]
    return EndpointCases(sent, len(cases) - len(sent))


def _as_endpoint_takes(case: _TestQuoteCase) -> _TestQuoteCase:
    if case.expected is None:
        return case
    expected = {name: part for name, part in case.expected.items() if name != CHARGE_KEY}
    return replace(case, expected=expected)


def asks_a_workbench(pipeline_file: Path) -> bool:
    """Whether the request input of the pipeline in *pipeline_file* is a Workbench Input, for a
    command that prices on an endpoint already deployed, with no deployment resolved; False
    where there is no file."""
    from haute.parser import parse_pipeline_file

    if not pipeline_file.is_file():
        return False
    graph = parse_pipeline_file(pipeline_file, flatten=True)
    return any(is_workbench_input(node.data.nodeType) for node in graph.nodes)


def left_out_text(count: int) -> str:
    """How many test quotes an endpoint was not sent, as a command says it."""
    named = (
        "1 test quote is an MTA or a cancellation"
        if count == 1
        else f"{count} test quotes are MTAs or cancellations"
    )
    return f"{named}, which the endpoint does not price: left out"


def load_test_quote_file(path: Path) -> list[dict]:
    """Load a test quote JSON file, strip metadata fields (``_`` prefixed).

    Rows use ``{"input": {...}, "expected": {...}?}``; a request is the
    unwrapped input payload.

    Returns a list of cleaned quote dicts ready for scoring.

    Raises:
        ValueError: If the file is not a JSON array.
    """
    return [case.input for case in _file_cases(path)]


def test_quote_requests(directory: Path, *, workbench: bool) -> tuple[list[dict[str, Any]], int]:
    """The request of every test quote in *directory* an endpoint prices, file by file, as smoke
    sends them, and how many it does not (:func:`endpoint_cases`).

    Raises ``ValueError`` when a file cannot be read as test quotes.
    """
    read = [endpoint_cases(path, workbench=workbench) for path in test_quote_files(directory)]
    return [case.input for file in read for case in file.cases], sum(file.left_out for file in read)


def _is_numeric(value: Any) -> bool:
    return isinstance(value, (Decimal, Real)) and not isinstance(value, bool)


def _to_decimal(value: Any) -> Decimal | None:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return Decimal(str(value))
    if isinstance(value, Real):
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None
    return None


class _NumericComparison(NamedTuple):
    """Result of comparing two numeric values within a tolerance.

    ``diff``/``allowed`` are ``None`` when either side could not be converted
    to a finite :class:`~decimal.Decimal` (non-finite float, etc.), in which
    case ``matched`` is ``False``.
    """

    actual_decimal: Decimal | None
    expected_decimal: Decimal | None
    diff: Decimal | None
    allowed: Decimal | None
    matched: bool


def _numeric_comparison(actual: Any, expected: Any, tolerance_pct: float) -> _NumericComparison:
    """Compare two numeric values within ``tolerance_pct`` (a raw fraction).

    Single source of truth for the ``diff``/``allowed``/``matched`` arithmetic
    shared by :func:`_expected_value_matches` and
    :func:`_format_expected_mismatch`.
    """
    actual_decimal = _to_decimal(actual)
    expected_decimal = _to_decimal(expected)
    if actual_decimal is None or expected_decimal is None:
        return _NumericComparison(actual_decimal, expected_decimal, None, None, False)
    diff = abs(actual_decimal - expected_decimal)
    allowed = abs(expected_decimal) * Decimal(str(tolerance_pct))
    return _NumericComparison(actual_decimal, expected_decimal, diff, allowed, diff <= allowed)


def _expected_value_matches(actual: Any, expected: Any, tolerance_pct: float) -> bool:
    """Whether one leaf matches: a number within the tolerance, a boolean a boolean.

    The walks above it pass each leaf as the response serves it (``served_temporal``),
    so a date is compared by the text a test quote and an accepted response hold.
    """
    if _is_numeric(actual) and _is_numeric(expected):
        return _numeric_comparison(actual, expected, tolerance_pct).matched
    if isinstance(actual, bool) or isinstance(expected, bool):
        return isinstance(actual, bool) and isinstance(expected, bool) and actual is expected
    return bool(actual == expected)


class _Mismatch(NamedTuple):
    """Where an output value first differs from what was expected, and the two leaves."""

    #: Into the value: ``.premium`` in an object, ``[1]`` in a list, chained; empty at the top.
    path: str
    actual: Any
    expected: Any


#: What a missing key shows as in a mismatch.
_MISSING = "<missing>"


def _first_mismatch(actual: Any, expected: Any, tolerance_pct: float) -> _Mismatch | None:
    """Where *actual* first differs from *expected*, or None when it matches throughout.

    A Workbench Output's response nests its tables, so the comparison walks into them: an
    object matches when it holds every expected key with a matching value (what it holds
    besides is not checked, as a row's other columns are not), a list when it is as long
    and each item matches, and a leaf by :func:`_expected_value_matches`, so a number deep
    in a table is held to the tolerance and a boolean to a boolean.
    """
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return _Mismatch("", actual, expected)
        for key, value in expected.items():
            if key not in actual:
                return _Mismatch(f".{key}", _MISSING, value)
            found = _first_mismatch(actual[key], value, tolerance_pct)
            if found is not None:
                return _Mismatch(f".{key}{found.path}", found.actual, found.expected)
        return None
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return _Mismatch("", actual, expected)
        for index, (item, wanted) in enumerate(zip(actual, expected, strict=True)):
            found = _first_mismatch(item, wanted, tolerance_pct)
            if found is not None:
                return _Mismatch(f"[{index}]{found.path}", found.actual, found.expected)
        return None
    actual, expected = served_temporal(actual), served_temporal(expected)
    if _expected_value_matches(actual, expected, tolerance_pct):
        return None
    return _Mismatch("", actual, expected)


class ResponseChange(NamedTuple):
    """One place a priced response differs from the response it was accepted with."""

    #: Into the response: ``pricing.premium``, ``items[1].value``, ``items[3]``.
    path: str
    #: ``changed`` where both hold a value, ``added`` where the priced response alone does,
    #: ``removed`` where the accepted one alone does.
    kind: str
    accepted: Any
    priced: Any


def response_changes(priced: Any, accepted: Any, tolerance_pct: float) -> list[ResponseChange]:
    """Every place *priced* differs from *accepted*, in the accepted response's order.

    Both are first rendered as a deployed pipeline renders a response
    (:func:`pruned_document`), so a null and an absent value are alike, and an empty table
    and none; a request, which holds neither, is unchanged by it. The walk is
    :func:`_first_mismatch`'s, into objects and lists, a leaf compared by
    :func:`_expected_value_matches` within *tolerance_pct*; but both sides are whole
    responses, so a key or a list item on one side only is a difference too.
    """
    changes: list[ResponseChange] = []
    _walk_changes(pruned_document(priced), pruned_document(accepted), tolerance_pct, "", changes)
    return changes


def _walk_changes(
    priced: Any, accepted: Any, tolerance_pct: float, path: str, changes: list[ResponseChange]
) -> None:
    if isinstance(accepted, dict) and isinstance(priced, dict):
        for key, value in accepted.items():
            place = f"{path}.{key}" if path else str(key)
            if key in priced:
                _walk_changes(priced[key], value, tolerance_pct, place, changes)
            else:
                changes.append(ResponseChange(place, "removed", value, None))
        changes.extend(
            ResponseChange(f"{path}.{key}" if path else str(key), "added", None, value)
            for key, value in priced.items()
            if key not in accepted
        )
        return
    if isinstance(accepted, list) and isinstance(priced, list):
        for index, (item, wanted) in enumerate(zip(priced, accepted, strict=False)):
            _walk_changes(item, wanted, tolerance_pct, f"{path}[{index}]", changes)
        changes.extend(
            ResponseChange(f"{path}[{index}]", "removed", wanted, None)
            for index, wanted in enumerate(accepted[len(priced) :], start=len(priced))
        )
        changes.extend(
            ResponseChange(f"{path}[{index}]", "added", None, item)
            for index, item in enumerate(priced[len(accepted) :], start=len(accepted))
        )
        return
    priced, accepted = served_temporal(priced), served_temporal(accepted)
    if not _expected_value_matches(priced, accepted, tolerance_pct):
        changes.append(ResponseChange(path, "changed", accepted, priced))


def _format_expected_mismatch(
    *,
    row_index: int,
    column: str,
    actual: Any,
    expected: Any,
    tolerance_pct: float,
) -> str:
    if _is_numeric(actual) and _is_numeric(expected):
        comparison = _numeric_comparison(actual, expected, tolerance_pct)
        if comparison.diff is None or comparison.allowed is None:
            diff: Any = "non-finite"
            allowed: Any = "unavailable"
        else:
            diff = comparison.diff
            allowed = comparison.allowed
        return (
            f"row {row_index} column {column!r} outside tolerance: "
            f"expected={expected!r} actual={actual!r} diff={diff!r} "
            f"allowed={allowed!r} tolerance_pct={tolerance_pct!r}"
        )
    return f"row {row_index} column {column!r} mismatch: expected={expected!r} actual={actual!r}"


def _case_errors(
    *,
    row_index: int,
    case: _TestQuoteCase,
    row: dict[str, Any],
    columns: list[str],
    missing_columns: set[str],
) -> list[str]:
    """What *row*, the output for *case* (row *row_index* of its file), gets wrong."""
    assert case.expected is not None
    errors: list[str] = []
    for column, expected_value in case.expected.items():
        if column not in columns:
            if column not in missing_columns:
                errors.append(
                    f"missing expected output column {column!r}; available columns {columns!r}"
                )
                missing_columns.add(column)
            continue
        mismatch = _first_mismatch(row[column], expected_value, case.tolerance_pct)
        if mismatch is None:
            continue
        errors.append(
            _format_expected_mismatch(
                row_index=row_index,
                column=column + mismatch.path,
                actual=mismatch.actual,
                expected=mismatch.expected,
                tolerance_pct=case.tolerance_pct,
            )
        )
    return errors


def _validate_expected_outputs(
    *,
    cases: list[_TestQuoteCase],
    output: pl.DataFrame,
) -> None:
    """Check *output*, one request's rows for every case, row by row against the cases."""
    expected_cases = [(i, case) for i, case in enumerate(cases) if case.expected is not None]
    if not expected_cases:
        return

    if output.height != len(cases):
        raise ValueError(
            "expected-output validation row count mismatch: "
            f"{len(cases)} expected row(s), {output.height} output row(s)."
        )

    output_rows = exact_rows(output)
    errors: list[str] = []
    missing_columns: set[str] = set()
    for row_index, case in expected_cases:
        errors.extend(_response_errors(row_index, case, [output_rows[row_index]], missing_columns))

    if errors:
        raise ValueError("expected-output validation failed: " + "; ".join(errors))


def _validate_expected_outputs_per_case(
    *,
    cases: list[_TestQuoteCase],
    outputs: list[pl.DataFrame],
) -> None:
    """Check each case against its own request's output, numbered as in its file.

    A request answers one quote with one row, so a case's output holding other than one
    row is wrong on its own, never made up for by another case's.
    """
    errors: list[str] = []
    missing_columns: set[str] = set()
    for row_index, (case, output) in enumerate(zip(cases, outputs, strict=True)):
        errors.extend(_response_errors(row_index, case, exact_rows(output), missing_columns))
    if errors:
        raise ValueError("expected-output validation failed: " + "; ".join(errors))


def _response_errors(
    row_index: int,
    case: _TestQuoteCase,
    rows: list[Any],
    missing_columns: set[str],
) -> list[str]:
    """What *rows*, the answer to *case*'s own request (row *row_index* of its file), gets
    wrong against its expected output; nothing when the case expects none."""
    if case.expected is None:
        return []
    where = f"row {row_index}"
    if len(rows) != 1:
        return [f"{where}: expected one output row, {len(rows)} output row(s)."]
    [row] = rows
    if not isinstance(row, dict):
        return [f"{where}: the response is {row!r}, not an object of output columns."]
    return _case_errors(
        row_index=row_index,
        case=case,
        row=row,
        columns=list(row),
        missing_columns=missing_columns,
    )


class LiveTestQuotes(NamedTuple):
    """One test-quote file priced against a live endpoint."""

    priced: int
    checked: int
    errors: list[str]
    #: The MTAs and cancellations among them, which it was not sent (:func:`endpoint_cases`).
    left_out: int


def price_test_quotes_live(
    path: Path, price: Callable[[dict[str, Any]], list[Any]], *, workbench: bool
) -> LiveTestQuotes:
    """Price each case of the test-quote file at *path* as a request of its own, as
    :func:`endpoint_cases` reads them for an endpoint of a *workbench*'s quotes or of any other.

    *price* sends one quote to the endpoint and returns the rows it answers. Each case's
    expected output is compared with its own answer as deploy compares it, walked into a
    Workbench Output's tables. A request that fails is reported by its row and the rest are
    still priced. Raises ``ValueError`` when the file cannot be read as test quotes.
    """
    cases, left_out = endpoint_cases(path, workbench=workbench)
    priced = checked = 0
    errors: list[str] = []
    missing_columns: set[str] = set()
    for row_index, case in enumerate(cases):
        try:
            rows = price(case.input)
        except Exception as exc:  # reported by its row; the other cases still run
            errors.append(f"row {row_index}: {exc}")
            continue
        priced += 1
        if case.expected is not None:
            checked += 1
        errors.extend(_response_errors(row_index, case, rows, missing_columns))
    return LiveTestQuotes(priced, checked, errors, left_out)


def _workbench_form_errors(resolved: ResolvedDeploy) -> list[str]:
    """Whether the form the workbench nodes took their tables from fits the pipeline.

    Resolution read the form strictly, gave each Workbench Input and Workbench Output its
    tables from it (``resolved.workbench_form``) and refused a connection to a table it does
    not have; a table a column of the project's own keeps from the quote's reference and
    option, allowed values keying a table that read as one value, and a sheet naming a
    table or column the schema does not hold, are refused here.
    """
    document = resolved.workbench_form
    if document is None:
        return []
    form = read_workbench_config(resolved.project_root).form
    errors = [f"{form}: {clash}." for clash in identity_clashes(document.spec)]
    errors += [
        f"{form}: {collision}."
        for table in document.spec.data_schema.tables
        for collision in key_collisions(table)
    ]
    return errors + [f"{form}/{found}." for found in unresolved_references(document.spec)]


def _global_constant_errors(graph: PipelineGraph) -> list[str]:
    """Why the deployed *graph*'s constant reads cannot resolve: it scores under ``live``."""
    from haute._global_constants import graph_constant_reads

    reads = graph_constant_reads(graph.nodes, {node.id: node for node in graph.nodes})
    if not reads:
        return []
    if graph.global_constants_error:
        return [
            f"The deployed pipeline reads global constants, but {GLOBAL_CONSTANTS_FILE} "
            f"could not be loaded: {graph.global_constants_error}"
        ]
    by_name = {constant.name: constant for constant in graph.global_constants}
    names = sorted(reads) if isinstance(reads, frozenset) else list(by_name)
    errors: list[str] = []
    for name in names:
        constant = by_name.get(name)
        if constant is None:
            errors.append(
                f"Global constant {name!r} is read by the deployed pipeline but is not "
                "defined. Define it in the Constants pane."
            )
        elif constant.by_source is not None and "live" not in constant.by_source:
            errors.append(
                f"Global constant {name!r} has no live value, and deployed scoring runs "
                "under live. Set its live value in the Constants pane."
            )
    return errors


@in_resolved_project
def validate_deploy(resolved: ResolvedDeploy, *, test_quotes: bool = True) -> list[TestQuoteResult]:
    """Run all pre-deploy validations.

    Structural errors and test-quote failures are collected first, then
    aggregated into a single :class:`DeployError` so the operator sees the
    full picture in one report rather than a trickle of "fix this, rerun,
    fix that, rerun" cycles. On success, return the exact per-file scoring
    results so presentation callers do not execute the gate a second time.
    With *test_quotes* False the structural and form checks run alone, neither
    the folder's gate nor the scoring: a workbench project's build checks its
    test quotes itself.
    """
    from haute.errors import DeployError

    errors: list[str] = []

    # 1. Output node exists in pruned graph
    output_ids = {n.id for n in resolved.pruned_graph.nodes}
    if resolved.output_node_id not in output_ids:
        errors.append(f"Output node '{resolved.output_node_id}' not in pruned graph.")

    # 2. Input nodes exist in pruned graph
    for nid in resolved.input_node_ids:
        if nid not in output_ids:
            errors.append(f"Input node '{nid}' not in pruned graph.")

    # 3. Input nodes are sources (no incoming edges)
    targets_with_incoming = {e.target for e in resolved.pruned_graph.edges}
    for nid in resolved.input_node_ids:
        if nid in targets_with_incoming:
            errors.append(f"Input node '{nid}' has incoming edges - it should be a source node.")

    # 4. All artifacts exist on disk
    for name, path in resolved.artifacts.items():
        if not path.is_file():
            errors.append(f"Artifact '{name}' not found: {path}")

    # 5. Direct Parquet inputs must resolve to a readable contained source;
    # every other canonical Data Input must resolve to a ready snapshot.
    # Provider exceptions are deliberately redacted.
    for node in resolved.pruned_graph.nodes:
        if DEPLOY_ARTIFACTS[node.data.nodeType] != "dataset":
            continue
        try:
            from haute._polars_io_registry import validate_data_input_config
            from haute._project_context import current_project
            from haute.deploy._bundler import (
                _resolve_direct_parquet_source,
                shipped_snapshot_config,
            )

            snapshot_config = shipped_snapshot_config(
                node.id,
                validate_data_input_config(node.data.config),
                resolved.pipeline_file.parent,
                resolved.project_root,
            )
            if snapshot_config is None:
                _resolve_direct_parquet_source(
                    node.id,
                    node.data.config,
                    resolved.pipeline_file.parent,
                    resolved.project_root,
                )
                continue

            from haute._input_providers import source_cache_identity
            from haute._source_cache import SourceCacheStore

            identity = source_cache_identity(
                snapshot_config, base_dir=resolved.pipeline_file.parent
            )
            SourceCacheStore(current_project().root).open_generation(identity)
        except Exception as exc:
            logger.exception(
                "deploy_data_input_validation_failed",
                node_id=node.id,
                error_type=type(exc).__name__,
            )
            errors.append(
                f"Data Input node '{node.id}' requires a readable direct Parquet source "
                "or a ready, valid matching snapshot before packaging."
            )

    # 6. Input schema is non-empty
    if not resolved.input_schema:
        errors.append("Input schema is empty - could not infer columns from input data.")

    # 7. Output schema is non-empty
    if not resolved.output_schema:
        errors.append("Output schema is empty - dry-run produced no output columns.")

    # 8. Every global constant the deployed graph reads has a live value.
    errors.extend(_global_constant_errors(resolved.pruned_graph))

    # 9. A workbench project's Workbench nodes hold the tables its form defines.
    errors.extend(_workbench_form_errors(resolved))

    output_fields = resolved.config.output_fields
    if output_fields is not None and (
        not output_fields_are_valid(output_fields, resolved.output_schema)
        or list(resolved.output_schema) != output_fields
    ):
        errors.append(
            "Configured output_fields must be a non-empty, duplicate-free list and "
            "resolved output_schema must contain exactly those fields in configured order."
        )

    # 8. Test-quote scoring — any failure here is a fatal deploy error.
    #    We collect them alongside structural errors so the aggregated
    #    report surfaces everything at once.  Two failure modes:
    #      * The quote is missing required input columns → shape-level
    #        fail before any scoring happens.
    #      * The scorer raised an exception → surfaced via the result dict.
    test_quote_errors: list[str] = []
    quote_results: list[TestQuoteResult] = []
    tq_dir = resolved.config.test_quotes_dir if test_quotes else None
    if tq_dir is not None and not tq_dir.exists():
        errors.append(f"Configured test_quotes.dir does not exist: {tq_dir}")
    elif tq_dir is not None and not tq_dir.is_dir():
        errors.append(f"Configured test_quotes.dir is not a directory: {tq_dir}")
    elif tq_dir is not None and not test_quote_files(tq_dir):
        errors.append(f"Configured test_quotes.dir holds no *.json test quotes: {tq_dir}")
    elif tq_dir is not None:
        # Each file's cases are priced as the service prices a request: its quotes
        # handed to the request input as their records, which reads them.
        sent = 0
        for jf in test_quote_files(tq_dir):
            started = time.perf_counter()
            try:
                read = endpoint_cases(jf, workbench=_reads_one_quote_per_request(resolved))
            except Exception as exc:
                test_quote_errors.append(f"test quote {jf.name!r} failed: could not parse ({exc})")
                continue
            sent += len(read.cases)
            result = _score_test_quote_cases(resolved, jf.name, read, started=started)
            quote_results.append(result)
            if result["status"] == "error":
                test_quote_errors.append(f"test quote {jf.name!r} failed: {result['error']}")
        if not sent and quotes_left_out(quote_results):
            errors.append(
                f"Configured test_quotes.dir holds only MTAs and cancellations: {tq_dir}. The "
                "endpoint prices neither, so save a new quote from the workbench's Preview too."
            )

    if errors or test_quote_errors:
        logger.warning(
            "validation_failed",
            structural_errors=len(errors),
            test_quote_errors=len(test_quote_errors),
        )
        combined = errors + test_quote_errors
        raise DeployError(
            "Deploy validation failed:\n  - " + "\n  - ".join(combined),
            structural_errors=errors,
            test_quote_errors=test_quote_errors,
        )

    # Control only reaches here when both ``errors`` and ``test_quote_errors``
    # are empty (the branch above raises otherwise), so validation passed.
    logger.info("validation_passed")
    return quote_results


def _reads_one_quote_per_request(resolved: ResolvedDeploy) -> bool:
    """Whether the request input reads one quote per request: a Workbench Input does."""
    return reads_one_quote_per_request(resolved.pruned_graph, resolved.input_node_ids)


@in_resolved_project
def score_test_quotes(
    resolved: ResolvedDeploy, test_quotes_dir: Path | None = None
) -> list[TestQuoteResult]:
    """Score every JSON file in the test_quotes directory.

    Each JSON file should contain a list of dicts (quote objects). A Quote Input's cases
    are scored as one request; a Workbench Input reads one quote per request, so its
    cases are scored one request each, each case's expected output compared with its own
    request's one row.

    Args:
        resolved: Fully resolved deployment config.
        test_quotes_dir: Directory containing ``.json`` files.
            Falls back to ``resolved.config.test_quotes_dir``.

    Returns:
        List of result dicts with keys: file, rows, status, time_ms, error, left_out.

    Raises:
        Nothing - errors are captured in the result dicts.
    """
    tq_dir = test_quotes_dir or resolved.config.test_quotes_dir
    if tq_dir is None or not tq_dir.is_dir():
        return []

    json_files = test_quote_files(tq_dir)
    if not json_files:
        return []

    return [score_test_quote_file(resolved, jf) for jf in json_files]


@in_resolved_project
def score_test_quote_file(resolved: ResolvedDeploy, jf: Path) -> TestQuoteResult:
    """Score one test-quote file as :func:`score_test_quotes` scores each: its cases
    priced and each expected output compared, answering its result (``status`` ``ok`` or
    ``error`` with why); never raises for the file."""
    started = time.perf_counter()
    try:
        read = endpoint_cases(jf, workbench=_reads_one_quote_per_request(resolved))
    except Exception as exc:
        return _test_quote_result(jf.name, started, error=exc)
    return _score_test_quote_cases(resolved, jf.name, read, started=started)


def _test_quote_result(
    name: str,
    started: float,
    *,
    rows: int = 0,
    error: Exception | None = None,
    left_out: int = 0,
) -> TestQuoteResult:
    return {
        "file": name,
        "rows": rows,
        "status": "ok" if error is None else "error",
        "time_ms": round((time.perf_counter() - started) * 1000, 1),
        "error": "" if error is None else str(error),
        "left_out": left_out,
    }


def quotes_left_out(results: list[TestQuoteResult]) -> int:
    """How many test quotes of the files *results* are of an endpoint does not price."""
    return sum(count for each in results if isinstance(count := each["left_out"], int))


def _case_per_request(resolved: ResolvedDeploy) -> bool:
    """Whether the dry run sends each test quote as a request of its own.

    A Workbench Input reads one quote per request, and a deployment that answers a batch
    quote by quote scores each quote alone; either way each case is checked against its
    own answer. Otherwise the file's cases are one request, answered in request order.
    """
    return (
        _reads_one_quote_per_request(resolved)
        or resolved.request_rows.multi_quote != "in_request_order"
    )


def _price_requests(resolved: ResolvedDeploy, cases: list[_TestQuoteCase]) -> list[pl.DataFrame]:
    """The answer to each request the dry run sends for *cases*, in order: one per case,
    or one for them all (:func:`_case_per_request`)."""

    def score(inputs: list[dict[str, Any]]) -> pl.DataFrame:
        # The request as the service hands it over, so a quote is refused or priced as
        # served.
        return score_graph(
            graph=resolved.pruned_graph,
            input_df=QuoteRequest(tuple(inputs)),
            input_node_ids=resolved.input_node_ids,
            output_node_id=resolved.output_node_id,
            artifact_paths={name: str(path) for name, path in resolved.artifacts.items()},
            output_fields=resolved.config.output_fields,
            request_rows=resolved.request_rows,
        )

    if not cases:
        return []
    if _case_per_request(resolved):
        return [score([case.input]) for case in cases]
    return [score([case.input for case in cases])]


def _score_test_quote_cases(
    resolved: ResolvedDeploy, name: str, read: EndpointCases, *, started: float
) -> TestQuoteResult:
    """The result of the test-quote file *name*, *read* as an endpoint is sent it, priced and
    checked."""
    cases, left_out = read
    try:
        answers = _price_requests(resolved, cases)
        if _case_per_request(resolved):
            _validate_expected_outputs_per_case(cases=cases, outputs=answers)
        elif answers:
            (output,) = answers
            _validate_expected_outputs(cases=cases, output=output)
        rows = sum(answer.height for answer in answers)
    except Exception as exc:
        return _test_quote_result(name, started, error=exc, left_out=left_out)
    return _test_quote_result(name, started, rows=rows, left_out=left_out)
