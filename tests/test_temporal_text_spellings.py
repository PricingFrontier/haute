"""The same date-time text is the same value, or a refusal, on every supported Python.

``haute._temporal_text`` hands a date-time or a time to Python's ``fromisoformat``, and
what that reads changes between Pythons: 3.14 stopped reading a fraction after a clock's
or an offset's hours or minutes, and started reading ``24:00``. Haute refuses those
spellings itself, ahead of Python (``_refuse_what_pythons_read_apart``), so a project
reads its data alike whichever Python it runs.

This holds it to that, three ways. Every spelling built here, some eleven thousand, goes
through ``temporal_physical``, ``read_datetime`` and ``read_time``, and the ones that read
must be exactly those recorded in ``tests/temporal_text_spellings.json`` with the values
recorded there. CI runs the suite on each supported Python, so a spelling one of them
reads apart fails on that one. The file was written from Python 3.11 and matched on 3.12,
3.13 and 3.14; a change to it is a reviewed edit, made by writing ``read_spellings()``
back to it as JSON (``indent=1``, ``sort_keys=True``). Each reader of text Haute did not
write (a rating breakpoint, a pivot member, a kept column, a split boundary) is shown to
refuse what the Pythons read apart. And no module but ``_temporal_text`` may hand a
date-time or a time to Python's reader, but for the ones listed here that read what Haute
or a service wrote.
"""

from __future__ import annotations

import ast
import itertools
import json
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import polars as pl
import pytest

import haute
from haute._explore_pivots import _is_valid_temporal_member
from haute._quote_store._rows import _typed_kept
from haute._rating import parse_breakpoint_boundary
from haute._temporal_text import (
    TemporalTextError,
    read_datetime,
    read_time,
    temporal_physical,
)
from haute._validation_error import ConfigSettingError
from haute.modelling._train_config import _day_beside
from tests._source_files import source_files

RECORDED = Path(__file__).with_name("temporal_text_spellings.json")

# Clocks that stop at the hours, the minutes and the seconds, extended and basic, and
# ones no Python reads.
_CLOCKS = (
    "09",
    "0930",
    "09:30",
    "093000",
    "09:30:00",
    "09:3",
    "9:30",
    "0930:00",
    "24:00",
    "09:60",
)
_FRACTIONS = ("", ".5", ",5", ".0000001", ".", ".123456789", ".1234567890")
_OFFSETS = ("", "Z", "z", "+01:00", "-0130", "+01", "+01:00:00.5", "+01:00.5")
_TIME_PREFIXES = ("", "T", "t")
_DATES = ("2024-03-01", "20240301", "2024-W09-5")
_SEPARATORS = ("T", " ", "_")
_COLUMNS: dict[str, pl.DataType] = {
    "time": pl.Time(),
    "naive": pl.Datetime("ns"),
    "aware": pl.Datetime("ns", "UTC"),
}


def _spellings() -> dict[str, list[str]]:
    clocks = [
        clock + fraction + offset
        for clock, fraction, offset in itertools.product(_CLOCKS, _FRACTIONS, _OFFSETS)
    ]
    times = [prefix + clock for prefix, clock in itertools.product(_TIME_PREFIXES, clocks)]
    moments = [
        date + separator + clock
        for date, separator, clock in itertools.product(_DATES, _SEPARATORS, clocks)
    ]
    return {"time": times, "naive": moments, "aware": moments}


def read_spellings() -> dict[str, dict[str, int | str]]:
    """Each column's spellings that read, with the physical value each is, and each
    spelling ``read_datetime`` and ``read_time`` read, with its ISO text; the rest must be
    refused as text that is no such value, never fail another way."""
    spellings = _spellings()
    read: dict[str, dict[str, int | str]] = {}
    for column, texts in spellings.items():
        read[column] = {}
        for text in texts:
            try:
                read[column][text] = temporal_physical(text, _COLUMNS[column])
            except TemporalTextError:
                continue
    read["read_datetime"] = {}
    for text in spellings["naive"]:
        try:
            read["read_datetime"][text] = read_datetime(text).isoformat()
        except TemporalTextError:
            continue
    read["read_time"] = {}
    for text in spellings["time"]:
        try:
            read["read_time"][text] = read_time(text).isoformat()
        except TemporalTextError:
            continue
    return read


def test_every_spelling_reads_as_recorded_whichever_python_runs() -> None:
    recorded = json.loads(RECORDED.read_text(encoding="utf-8"))
    read = read_spellings()

    assert set(read) == set(recorded)
    for column, values in read.items():
        apart = sorted(
            text
            for text in values.keys() | recorded[column].keys()
            if values.get(text) != recorded[column].get(text)
        )
        assert not apart, (
            f"{column}: {len(apart)} spellings read apart from the record, the first "
            f"{[(text, values.get(text), recorded[column].get(text)) for text in apart[:5]]}"
        )


def test_the_record_holds_spellings_of_every_kind_that_reads() -> None:
    recorded = json.loads(RECORDED.read_text(encoding="utf-8"))

    assert recorded["time"]["09:30:00.5"] == (9 * 60 + 30) * 60 * 10**9 + 5 * 10**8
    assert recorded["time"]["T0930"] == (9 * 60 + 30) * 60 * 10**9
    assert recorded["naive"]["2024-03-01 09:30:00.123456789"] % 10**9 == 123_456_789
    assert "2024-03-01T09:30:00+01:00" in recorded["aware"]
    assert "2024-W09-5_093000,5Z" in recorded["aware"]
    assert recorded["read_datetime"]["2024-03-01T09:30:00.5+01:00"] == (
        "2024-03-01T09:30:00.500000+01:00"
    )
    assert recorded["read_time"]["T0930"] == "09:30:00"
    for column in recorded.values():
        # What the Pythons read apart is in no column's record.
        assert not [text for text in column if "24:00" in text or "+01:00.5" in text]
        assert not [text for text in column if text.endswith(("09.5", "0930.5", "09:30.5"))]


# Read one way by Python before 3.14 and another, or not at all, by Python from 3.14.
_READ_APART = (
    "2024-03-01T24:00:00",
    "2024-03-01T24:00:00.000",
    "2024-03-01T09:30.5",
    "2024-03-01T09:30:00+01:00.5",
)


@pytest.mark.parametrize("text", ["2024-03-01 24:00", "2024-03-01T24:00:00", *_READ_APART])
def test_a_rating_breakpoint_the_pythons_read_apart_is_refused(text: str) -> None:
    with pytest.raises(ConfigSettingError):
        parse_breakpoint_boundary(text)

    assert parse_breakpoint_boundary("2024-03-01 23:59:59.5") == datetime(
        2024, 3, 1, 23, 59, 59, 500000
    )


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("time", "24:00:00"),
        ("time", "24:00:00.000+01:00"),
        ("datetime", "2024-03-01T24:00:00"),
        ("datetime", "2024-03-01T24:00:00.000Z"),
    ],
)
def test_a_pivot_member_the_pythons_read_apart_is_no_member(kind: str, text: str) -> None:
    assert not _is_valid_temporal_member(kind, text)

    assert _is_valid_temporal_member("time", "23:59:59.123456789")
    assert _is_valid_temporal_member("datetime", "2024-03-01T23:59:59.123456789+01:00")


@pytest.mark.parametrize("text", _READ_APART)
def test_a_kept_column_holds_no_date_time_the_pythons_read_apart(text: str) -> None:
    with pytest.raises(ValueError, match="is not a date-time"):
        _typed_kept(text, "datetime")

    assert _typed_kept("2024-03-01T09:30:00.5+01:00", "datetime") == datetime(
        2024, 3, 1, 9, 30, 0, 500000, tzinfo=timezone(timedelta(hours=1))
    )


@pytest.mark.parametrize("text", _READ_APART)
def test_a_split_boundary_the_pythons_read_apart_is_kept_for_its_own_rule_to_refuse(
    text: str,
) -> None:
    assert _day_beside(text, 1) == text

    assert (
        _day_beside("2024-03-01T09:30:00Z", 1)
        == datetime(2024, 3, 2, 9, 30, tzinfo=UTC).isoformat()
    )


@pytest.mark.parametrize(
    ("read", "text"),
    [
        (read_datetime, "2024-03-01T24:00"),
        (read_datetime, "2024-03-01 0930,5"),
        (read_datetime, "2024-03-01T09:30:00-01.5"),
        (read_datetime, "not a date-time"),
        (read_datetime, ""),
        (read_time, "24:00"),
        (read_time, "T09.5"),
        (read_time, "09:30:00+01:00,5"),
        (read_time, ""),
    ],
)
def test_the_shared_readers_refuse_in_words(read: object, text: str) -> None:
    with pytest.raises(TemporalTextError) as refused:
        read(text)  # type: ignore[operator]

    assert refused.value.reason == "malformed"


# Each reads text Haute or a service wrote, never an analyst's, a file's or a request's,
# and every Python reads what they write alike: ``isoformat()`` output, with its seconds.
_READS_WHAT_WAS_WRITTEN_FOR_IT = {
    "_temporal_text.py": 4,  # behind _refuse_what_pythons_read_apart, each of them
    "schemas.py": 2,  # created_at and generated_at of the server's own responses
    "_quote_store/_policy_list.py": 1,  # the saved time of a list page's own cursor
    "modelling/_candidate_run.py": 1,  # trained_at, as the training run wrote it
    "_ci_lock_run.py": 1,  # GitHub's created_at of a workflow run
    "_uc_transport.py": 1,  # a claim's heartbeat, as Haute stamped it
}


def _python_reader_calls() -> Counter[str]:
    """How many calls each module under ``src/haute`` makes to ``datetime.fromisoformat``
    or ``time.fromisoformat``, by its path from the package."""
    package = Path(haute.__file__).parent
    calls: Counter[str] = Counter()
    for path in source_files(package):
        source = path.read_text(encoding="utf-8")
        if "fromisoformat" not in source:
            continue
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr != "fromisoformat":
                continue
            owner = node.func.value
            name = owner.id if isinstance(owner, ast.Name) else getattr(owner, "attr", "")
            if name in ("datetime", "time"):
                calls[path.relative_to(package).as_posix()] += 1
    return calls


@pytest.mark.meta
def test_only_the_shared_readers_hand_text_haute_did_not_write_to_pythons_reader() -> None:
    assert dict(_python_reader_calls()) == _READS_WHAT_WAS_WRITTEN_FOR_IT, (
        "A date-time or a time Haute did not write is read with haute._temporal_text's "
        "read_datetime or read_time, never Python's fromisoformat, which reads some "
        "spellings differently from one Python to the next."
    )
