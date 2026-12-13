"""A JSON value is read only as its Workbench column's type holds it exactly (specs/workbench).

``json_value`` types a value for the Workbench Input's reader, the quote store's rows and
an Export: nothing is coerced or truncated, a value its type does not hold is refused, and
a dtype no Workbench column has is a programming error.
"""

from __future__ import annotations

from datetime import date, datetime

import polars as pl
import pytest

from haute._json_values import JsonValueError, json_value
from haute._workbench_tables import COLUMN_DTYPES

INT64_MAX = 2**63 - 1
EXACT = 2**53


def _held(dtype: pl.DataType, value: object) -> object:
    """*value* as a one-row column of *dtype* holds it once ``json_value`` has read it."""
    return pl.Series([json_value(value, dtype)], dtype=dtype)[0]


@pytest.mark.parametrize(
    ("dtype", "value", "expected"),
    [
        (pl.Int64(), 30, 30),
        (pl.Int64(), INT64_MAX, INT64_MAX),
        (pl.Int64(), -(2**63), -(2**63)),
        (pl.Float64(), 30, 30.0),
        (pl.Float64(), 30.0, 30.0),
        (pl.Float64(), 30.9, 30.9),
        (pl.Float64(), EXACT, float(EXACT)),
        (pl.String(), "30", "30"),
        (pl.Boolean(), True, True),
        (pl.Date(), "2024-05-01", date(2024, 5, 1)),
        (pl.Date(), date(2024, 5, 1), date(2024, 5, 1)),
        # A pandas Timestamp for a date column: midnight, without a zone.
        (pl.Date(), datetime(2024, 5, 1), date(2024, 5, 1)),
    ],
)
def test_a_value_its_type_holds_exactly_is_read(
    dtype: pl.DataType, value: object, expected: object
) -> None:
    assert _held(dtype, value) == expected


@pytest.mark.parametrize(
    ("dtype", "value"),
    [
        (pl.Int64(), 30.0),
        (pl.Int64(), 30.9),
        (pl.Int64(), "30"),
        (pl.Int64(), True),
        (pl.Int64(), INT64_MAX + 1),
        (pl.Int64(), -(2**63) - 1),
        (pl.Float64(), "30"),
        (pl.Float64(), True),
        (pl.Float64(), EXACT + 1),
        (pl.Float64(), 10**400),
        (pl.Float64(), float("nan")),
        (pl.Float64(), float("inf")),
        (pl.String(), 30),
        (pl.String(), True),
        (pl.Boolean(), 1),
        (pl.Boolean(), "true"),
        (pl.Date(), "2024-5-1"),
        (pl.Date(), "2024-02-30"),
        (pl.Date(), 20240501),
        (pl.Date(), datetime(2024, 5, 1, 10, 30)),
    ],
)
def test_a_value_its_type_does_not_hold_is_refused(dtype: pl.DataType, value: object) -> None:
    with pytest.raises(JsonValueError):
        json_value(value, dtype)


@pytest.mark.parametrize("dtype", list(COLUMN_DTYPES.values()), ids=str)
def test_a_null_is_a_null_of_every_workbench_column_type(dtype: pl.DataType) -> None:
    assert json_value(None, dtype) is None


@pytest.mark.parametrize(
    "dtype",
    [
        pl.Int32(),
        pl.UInt8(),
        pl.Float32(),
        pl.Categorical(),
        pl.Enum(["a", "b"]),
        pl.Datetime("us"),
        pl.Null(),
    ],
    ids=str,
)
@pytest.mark.parametrize("value", [None, "a", 1], ids=["null", "text", "integer"])
def test_a_dtype_no_workbench_column_has_is_a_programming_error(
    dtype: pl.DataType, value: object
) -> None:
    # Never a JsonValueError, which every caller reports as the user's value not fitting.
    with pytest.raises(TypeError, match="Workbench column's type"):
        json_value(value, dtype)
