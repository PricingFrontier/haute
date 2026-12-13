"""JSON values checked against a Workbench column's type (specs/workbench).

A Workbench column's dtype is one of ``COLUMN_DTYPES``: Int64, Float64, String, Boolean or
Date. A value is accepted only when that type holds it exactly: an integer within Int64's
range, never a boolean, a numeric string or a number with a fraction, which is never
truncated; a finite float, an integer only when Float64 holds its exact value; a string; a
boolean; an ISO date. A null is a null of each of them. Nothing is coerced. Any other dtype
is a programming error, refused whatever the value.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Any, assert_never

import polars as pl

from haute._polars_dtypes import integer_range
from haute._workbench_form import ColumnType
from haute._workbench_tables import COLUMN_DTYPES

_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

#: Each Workbench column type by its dtype in a frame.
_COLUMN_TYPES: dict[pl.DataType, ColumnType] = {
    dtype: column_type for column_type, dtype in COLUMN_DTYPES.items()
}


class JsonValueError(ValueError):
    """A value its declared type does not hold."""


def json_value(value: object, dtype: pl.DataType) -> Any:
    """*value* as a column of *dtype* holds it, or :class:`JsonValueError`.

    *dtype* is a Workbench column's, one of ``COLUMN_DTYPES``. Any other raises
    :class:`TypeError` whatever *value* is: no caller passes one, and a
    :class:`JsonValueError` would be reported as the user's value not fitting. A ``date``
    is taken as itself, and a ``datetime`` for a date column as its day when it is midnight
    without a zone, as a pandas ``Timestamp`` gives a date.
    """
    column_type = _COLUMN_TYPES.get(dtype)
    if column_type is None:
        raise TypeError(
            f"json_value reads a Workbench column's type ({', '.join(map(str, _COLUMN_TYPES))}), "
            f"not {dtype}"
        )
    if value is None:
        return None
    if column_type == "int":
        low, high = integer_range(dtype)
        if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high:
            return value
    elif column_type == "float":
        number = _exact_float(value)
        if number is not None:
            return number
    elif column_type == "str":
        if isinstance(value, str):
            return value
    elif column_type == "bool":
        if isinstance(value, bool):
            return value
    elif column_type == "date":
        day = _date(value)
        if day is not None:
            return day
    else:
        assert_never(column_type)
    raise JsonValueError(f"not {dtype}")


def _exact_float(value: object) -> float | None:
    """*value* as a finite Float64, an integer only when Float64 holds it exactly."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    # A Python int and float compare exactly: 2**53 + 1 is not its float.
    if not math.isfinite(number) or (isinstance(value, int) and number != value):
        return None
    return number


def _date(value: object) -> date | None:
    if isinstance(value, datetime):
        # A pandas Timestamp for a date column: midnight, without a zone.
        midnight = value.tzinfo is None and value.time() == datetime.min.time()
        return value.date() if midnight else None
    if isinstance(value, date):
        return value
    if isinstance(value, str) and _ISO_DATE.fullmatch(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None
