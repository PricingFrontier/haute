"""A JSON value is read only as its declared type holds it exactly (specs/workbench).

``json_value`` types a value for the Workbench Input's reader, the quote store's rows and
an Export: nothing is coerced or truncated, and a value its type does not hold is refused.
"""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import polars as pl
import pytest

from haute._json_values import JsonValueError, json_value

INT64_MAX = 2**63 - 1
EXACT = 2**53


def _held(dtype: pl.DataType, value: object) -> object:
    """*value* as a one-row column of *dtype* holds it once ``json_value`` has read it."""
    read = json_value(value, dtype)
    # A date-time is read as its column's physical integer, cast to the column exactly.
    physical = pl.Int64() if dtype.base_type() is pl.Datetime else dtype
    return pl.Series([read], dtype=physical).cast(dtype)[0]


@pytest.mark.parametrize(
    ("dtype", "value", "expected"),
    [
        (pl.Int64(), 30, 30),
        (pl.Int64(), INT64_MAX, INT64_MAX),
        (pl.Int64(), -(2**63), -(2**63)),
        (pl.UInt8(), 255, 255),
        (pl.Float64(), 30, 30.0),
        (pl.Float64(), 30.0, 30.0),
        (pl.Float64(), 30.9, 30.9),
        (pl.Float64(), EXACT, float(EXACT)),
        (pl.Float32(), 2**24, float(2**24)),
        (pl.String(), "30", "30"),
        (pl.Categorical(), "north", "north"),
        (pl.Enum(["a", "b"]), "a", "a"),
        (pl.Boolean(), True, True),
        (pl.Date(), "2024-05-01", date(2024, 5, 1)),
        (pl.Date(), date(2024, 5, 1), date(2024, 5, 1)),
        # A pandas Timestamp for a date column: midnight, without a zone.
        (pl.Date(), datetime(2024, 5, 1), date(2024, 5, 1)),
        (pl.Datetime("us"), "2024-05-01T10:30:00", datetime(2024, 5, 1, 10, 30)),
        # A fraction after the minutes is a fraction of a second, as Python reads it.
        (pl.Datetime("us"), "2024-05-01T10:30.5", datetime(2024, 5, 1, 10, 30, 0, 500_000)),
        (pl.Null(), None, None),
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
        (pl.UInt8(), 256),
        (pl.UInt8(), -1),
        (pl.Float64(), "30"),
        (pl.Float64(), True),
        (pl.Float64(), EXACT + 1),
        (pl.Float64(), 10**400),
        (pl.Float32(), 2**24 + 1),
        (pl.Float32(), 1e39),
        (pl.String(), 30),
        (pl.String(), True),
        (pl.Enum(["a", "b"]), "c"),
        (pl.Boolean(), 1),
        (pl.Boolean(), "true"),
        (pl.Date(), "2024-5-1"),
        (pl.Date(), "2024-02-30"),
        (pl.Date(), 20240501),
        (pl.Date(), datetime(2024, 5, 1, 10, 30)),
        (pl.Datetime("us"), "yesterday"),
        (pl.Datetime("us"), "2024-05-01T10:30:00+01:00"),
        (pl.Datetime("us", "UTC"), "2024-05-01T10:30:00"),
        (pl.Datetime("us"), "2024-05-01T10:30.0000001"),
        (pl.Datetime("us"), "2024-05-01t10:30:00.000000100"),
        (pl.Null(), 1),
    ],
)
def test_a_value_its_type_does_not_hold_is_refused(dtype: pl.DataType, value: object) -> None:
    with pytest.raises(JsonValueError):
        json_value(value, dtype)


def test_a_null_is_a_null_of_any_type() -> None:
    for dtype in (pl.Int64(), pl.Float64(), pl.String(), pl.Boolean(), pl.Date()):
        assert json_value(None, dtype) is None


def test_a_zoned_date_time_keeps_its_instant() -> None:
    held = _held(pl.Datetime("us", "UTC"), "2024-05-01T10:30:00+01:00")
    assert held.isoformat() == "2024-05-01T09:30:00+00:00"
    # An offset's own fraction moves the instant, never the clock's fraction.
    held = _held(pl.Datetime("us", "UTC"), "2024-05-01T10:30:00+01:00:00.5")
    assert held.isoformat() == "2024-05-01T09:29:59.500000+00:00"


@pytest.mark.parametrize(
    "value",
    [
        "2024-05-01T10:30:00.000000100",
        # Any one character may separate the date from the clock, as Python reads it.
        "2024-05-01t10:30:00.000000100",
        # A pandas Timestamp carries its nanoseconds, and writes them.
        pd.Timestamp("2024-05-01T10:30:00.000000100"),
    ],
    ids=["text", "lowercase-separator", "pandas"],
)
def test_a_date_time_is_read_with_all_nine_digits(value: object) -> None:
    dtype = pl.Datetime("ns")
    column = pl.Series("x", [json_value(value, dtype)], dtype=pl.Int64).cast(dtype)

    expected = pl.datetime(2024, 5, 1, 10, 30, time_unit="ns") + pl.duration(nanoseconds=100)
    assert column.to_frame().select(pl.col("x") == expected).item()


def test_a_date_time_finer_than_its_column_is_refused_as_finer() -> None:
    with pytest.raises(JsonValueError) as refused:
        json_value("2024-05-01T10:30:00.000000100", pl.Datetime("us"))

    assert refused.value.finer
