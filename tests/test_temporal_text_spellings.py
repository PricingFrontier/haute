"""The same date-time text is the same value, or a refusal, on every supported Python.

``haute._temporal_text`` hands a date-time or a time to Python's ``fromisoformat``, and
what that reads changes between Pythons: 3.14 stopped reading a fraction after a clock's
or an offset's hours or minutes, and started reading ``24:00``. Haute refuses those
spellings itself, ahead of Python (``_refuse_what_pythons_read_apart``), so a project
reads its data alike whichever Python it runs.

This holds it to that. Every spelling built here, some eleven thousand, goes through
``temporal_physical``, and the ones that read must be exactly those recorded in
``tests/temporal_text_spellings.json`` with the values recorded there. CI runs the suite
on each supported Python, so a spelling one of them reads apart fails on that one. The
file was written from Python 3.11 and matched on 3.12, 3.13 and 3.14; a change to it is a
reviewed edit, made by writing ``read_spellings()`` back to it as JSON (``indent=1``,
``sort_keys=True``).
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import polars as pl

from haute._temporal_text import TemporalTextError, temporal_physical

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


def read_spellings() -> dict[str, dict[str, int]]:
    """Each column's spellings that read, with the physical value each is; the rest must be
    refused as text that is no value of the column, never fail another way."""
    read: dict[str, dict[str, int]] = {}
    for column, texts in _spellings().items():
        read[column] = {}
        for text in texts:
            try:
                read[column][text] = temporal_physical(text, _COLUMNS[column])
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
    for column in recorded.values():
        # What the Pythons read apart is in no column's record.
        assert not [text for text in column if "24:00" in text or "+01:00.5" in text]
        assert not [text for text in column if text.endswith(("09.5", "0930.5", "09:30.5"))]
