"""The fixture pipeline path, Quote Input settings and request shared by the deploy suites.

Several modules that test the deploy package's internals score the fixture pipeline or a
graph of their own through a Quote Input, so each imports these from one place. A request
goes to a Quote Input as its quotes' records (``QuoteRequest``), read into the input's
tables, as the service, its batch worker and the dry run hand it over (specs/deploy).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import polars as pl

from haute.deploy._scorer import QuoteRequest, request_records
from tests._deploy_helpers import FIXTURE_DIR

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

PIPELINE_FILE = FIXTURE_DIR / "pipeline.py"

#: The sample file a test's Quote Input names. Scoring never reads it: the request stands
#: in its place.
QUOTE_SAMPLE_PATH = "quotes.json"

#: A frame column's type as a Quote Input's table declares it.
_TABLE_TYPES: Mapping[type[pl.DataType], str] = {
    pl.Int64: "int",
    pl.Float64: "float",
    pl.String: "str",
    pl.Boolean: "bool",
    pl.Date: "date",
}


def quote_input_config(
    columns: Mapping[str, str] | pl.DataFrame,
    *,
    label: str = "quotes",
    **overrides: object,
) -> dict[str, object]:
    """A Quote Input's settings with its file chosen and one root table, *label*, reading
    *columns*: each column's name and table type, or a frame whose columns they are."""
    if isinstance(columns, pl.DataFrame):
        columns = {name: _TABLE_TYPES[dtype.base_type()] for name, dtype in columns.schema.items()}
    config: dict[str, object] = {
        "path": QUOTE_SAMPLE_PATH,
        "tables": [
            {
                "path": "$[:]",
                "label": label,
                "emit": True,
                "columns": [
                    {"name": name, "path": f"$[:].{name}", "type": kind, "selected": True}
                    for name, kind in columns.items()
                ],
            }
        ],
    }
    config.update(overrides)
    return config


def _single_frame_api_input_config(
    column_name: str,
    column_type: str = "str",
    *,
    label: str = "quotes",
    **overrides: object,
) -> dict[str, object]:
    """Minimal converged apiInput config with one labelled emitted frame of one column."""
    return quote_input_config({column_name: column_type}, label=label, **overrides)


def quote_request(quotes: pl.DataFrame | Iterable[Mapping[str, Any]]) -> QuoteRequest:
    """*quotes* as a request holds them: one record a quote, a frame's rows with each date
    and time as its exact text."""
    if isinstance(quotes, pl.DataFrame):
        return QuoteRequest(request_records(quotes))
    return QuoteRequest(tuple(quotes))
