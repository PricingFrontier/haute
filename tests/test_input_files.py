"""How Haute reads the bytes of an input's file (``haute._input_files``)."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import pytest

from haute import _input_files
from haute._input_files import (
    NOT_UTF8,
    UTF8_BOM,
    file_position,
    load_json_file,
    parse_json,
    text_encoding_refusal,
)
from haute.errors import InputFileError

# --------------------------------------------------------------------------- parse_json

# Python's reader words a fault, and Python 3.13 began naming a trailing comma itself, at
# the comma, where earlier versions expect a value after it.
_TRAILING_COMMA_IN_ARRAY = (
    ("Illegal trailing comma before end of array", 2)
    if sys.version_info >= (3, 13)
    else ("Expecting value", 3)
)


def test_parse_json_reads_integers_exactly_and_a_repeated_key_by_its_last_value() -> None:
    assert parse_json(b'{"n": 18446744073709551617, "n": 2, "s": "\\ud83d\\ude00"}') == {
        "n": 2,
        "s": "\U0001f600",
    }
    assert parse_json(b"[18446744073709551617, -9223372036854775809]") == [
        18446744073709551617,
        -9223372036854775809,
    ]


@pytest.mark.parametrize(
    ("raw", "words", "offset"),
    [
        # Python's reader places a syntax fault, in its words.
        (b'{"x" 1}', "Expecting ':' delimiter", 5),
        (b'{"id":1', "Expecting ',' delimiter", 7),
        (b'{"id":1} trailing', "Extra data", 9),
        # Python 3.13 names a trailing comma itself, at the comma.
        (b"[1,]", *_TRAILING_COMMA_IN_ARRAY),
        # What Python's reader takes and msgspec refuses is placed at its own token.
        (b'{"id":NaN}', "Expecting value", 6),
        (b"[-Infinity]", "Expecting value", 1),
        (b"[1, 1e400]", "Number out of range", 4),
        pytest.param(
            b"[" + b"1" * 5000 + b"]", "Number out of range", 1, id="integer-of-5000-digits"
        ),
        (b'{"id":"\\ud800"}', "Unpaired surrogate in \\uXXXX escape", 7),
        (b'["\\udc00"]', "Unpaired surrogate in \\uXXXX escape", 2),
        (b'["\\ud800\\n\\udc00"]', "Unpaired surrogate in \\uXXXX escape", 2),
        (b'"\\ud800"', "Unpaired surrogate in \\uXXXX escape", 1),
        # A fault inside the string, before the surrogate's escape, comes first.
        (b'{"s":"\\q\\ud800"}', "Invalid \\escape", 6),
        (b'{"s":"a\x01\\ud800"}', "Invalid control character at", 7),
        (b'[1 "\\ud800"]', "Expecting ',' delimiter", 3),
        (b'1 "\\ud800"', "Extra data", 2),
        # The earliest fault comes first, whichever reader would find it.
        (b'{"n":NaN,"x":}', "Expecting value", 5),
        (b'{"x" 1, "n": NaN}', "Expecting ':' delimiter", 5),
        (b"[1 NaN]", "Expecting ',' delimiter", 3),
        (b"1 NaN", "Extra data", 2),
        # Text inside a string is no token: an escaped backslash, then "ud800".
        (b'{"s":"NaN 1e400 \\\\ud800","x":}', "Expecting value", 29),
        # Offsets count bytes: two characters of two bytes each precede the NaN.
        ('{"é":"ü","n":NaN}'.encode(), "Expecting value", 15),
        # A byte that is not UTF-8 is the fault, before an earlier syntax fault.
        (b'{"a" 1, "b": "\xff"}', NOT_UTF8, 14),
        pytest.param(
            b"  " + b"[" * 100_000 + b"]" * 100_000,
            "Arrays and objects nested too deeply",
            2,
            id="nested-100000-deep",
        ),
    ],
)
def test_parse_json_places_a_refusal_where_it_is_in_bytes(
    raw: bytes, words: str, offset: int
) -> None:
    with pytest.raises(json.JSONDecodeError) as refused:
        parse_json(raw)

    assert (refused.value.msg, refused.value.pos, refused.value.doc) == (words, offset, "")


def test_parse_json_reads_no_further_than_the_token_it_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Python's reader is given only the text before the token msgspec refused, so a long
    tail after it is never built into objects."""
    read: list[int] = []
    loads = json.loads

    def measured(text: str, *args: Any, **kwargs: Any) -> Any:
        read.append(len(text))
        return loads(text, *args, **kwargs)

    monkeypatch.setattr(_input_files.json, "loads", measured)
    raw = b'{"bad":NaN,"padding":[' + b"{}," * 200_000 + b"{}]}"

    with pytest.raises(json.JSONDecodeError) as refused:
        parse_json(raw)

    assert (refused.value.msg, refused.value.pos) == ("Expecting value", 7)
    assert read == [7]


# --------------------------------------------------------------------------- positions


def test_a_byte_is_placed_by_its_line_and_its_column_in_characters(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    path.write_bytes('{"a": 1,\n "é": x}'.encode())

    # The `x` is byte 16: the é is two bytes and one character.
    assert file_position(path, 16) == (2, 7)


def test_a_leading_byte_order_mark_is_no_column(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    path.write_bytes(UTF8_BOM + b'{"a": x}')

    assert file_position(path, len(UTF8_BOM) + 6) == (1, 7)


def test_a_fault_far_into_a_large_file_is_placed_across_its_chunks(tmp_path: Path) -> None:
    path = tmp_path / "data.jsonl"
    line = b'{"id": 1, "pad": "' + b"x" * 1000 + b'"}\n'
    path.write_bytes(line * 3000 + b'{"id": ')

    assert file_position(path, len(line) * 3000 + 7) == (3001, 8)


# --------------------------------------------------------------------------- encodings


@pytest.mark.parametrize(
    ("encoding", "found"),
    [
        ("utf-16", "UTF-16 (little-endian)"),
        ("utf-16-le", "UTF-16 (little-endian)"),
        ("utf-16-be", "UTF-16 (big-endian)"),
        ("utf-32", "UTF-32 (little-endian)"),
        ("utf-32-be", "UTF-32 (big-endian)"),
    ],
)
def test_a_file_in_another_encoding_is_refused_naming_it(
    tmp_path: Path, encoding: str, found: str
) -> None:
    """IOL-04: with its byte-order mark or without one, by the null bytes of its header."""
    path = tmp_path / "quotes.csv"
    path.write_bytes("row_id,value\n1,a\n".encode(encoding))

    refused = text_encoding_refusal(path)

    assert refused is not None
    assert refused.message == f"quotes.csv is saved as {found}, not UTF-8. Save it as UTF-8."
    assert refused.file == "quotes.csv"


@pytest.mark.parametrize("mark", [b"", UTF8_BOM], ids=["plain", "byte-order-mark"])
def test_utf8_text_is_not_refused(tmp_path: Path, mark: bytes) -> None:
    path = tmp_path / "quotes.csv"
    path.write_bytes(mark + "row_id,région\n1,a\n".encode())

    assert text_encoding_refusal(path) is None


def test_null_bytes_in_the_header_of_no_known_encoding_are_still_refused(tmp_path: Path) -> None:
    path = tmp_path / "quotes.csv"
    path.write_bytes(b"row_id,va\x00\x00lue\n1,a\n")

    refused = text_encoding_refusal(path)

    assert refused is not None
    assert refused.message == (
        "quotes.csv is not UTF-8 text: its first line holds null bytes. Save it as UTF-8."
    )


# --------------------------------------------------------------------------- Load File's JSON


def test_a_json_file_that_is_not_utf8_is_refused_naming_its_byte(tmp_path: Path) -> None:
    """IOL-05: the byte is never replaced, so no value changes without a word."""
    path = tmp_path / "lookup.json"
    path.write_bytes('{"name": "Crème"}'.encode("latin-1"))

    with pytest.raises(InputFileError) as refused:
        load_json_file(path)

    assert refused.value.message == (
        "lookup.json is not valid UTF-8: byte 0xE8 at line 1, column 13. Save it as UTF-8."
    )
    assert (refused.value.line, refused.value.column) == (1, 13)


def test_a_json_file_reads_as_written_through_its_byte_order_mark(tmp_path: Path) -> None:
    path = tmp_path / "lookup.json"
    path.write_bytes(UTF8_BOM + '{"name": "x", "name": "Crème", "rate": NaN}'.encode())

    loaded = load_json_file(path)

    # Python's JSON reader, as before: a repeated key's last value, NaN loaded.
    assert loaded["name"] == "Crème"
    assert math.isnan(loaded["rate"])


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("", "lookup.json is empty, so it is not JSON."),
        (
            '{"a": 1,\n "b": }',
            "lookup.json is not valid JSON: Expecting value at line 2, column 7.",
        ),
    ],
    ids=["empty", "not-json"],
)
def test_a_json_file_that_is_not_json_is_refused_with_its_place(
    tmp_path: Path, content: str, message: str
) -> None:
    path = tmp_path / "lookup.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(InputFileError) as refused:
        load_json_file(path)

    assert refused.value.message == message


# --------------------------------------------------------------------------- one rule, every reader


class _Request:
    """A served request: its headers and its body, in one chunk."""

    def __init__(self, body: bytes) -> None:
        self.headers: dict[str, str] = {}
        self._body = body

    async def stream(self):  # type: ignore[no-untyped-def]
        yield self._body


def test_haute_reads_a_repeated_key_by_one_rule_and_a_data_input_by_polars(
    tmp_path: Path,
) -> None:
    """IOL-02: the Quote Input's shredder, its served request, the dry run's test quotes and
    Load File keep a repeated key's last value, as Python and JavaScript read it,
    and none refuses it; a Data Input reads by Polars' rules, which the specification
    states (the first value of a top-level key repeated with one type)."""
    import asyncio

    from haute._json_shred._records import _iter_records
    from haute._polars_io_registry import read_polars_input
    from haute.deploy._request_limits import read_limited_json_body
    from haute.deploy._validators import load_test_quote_file

    record = b'{"quote_id": "q1", "region": "north", "region": "south"}'
    as_json = tmp_path / "quotes.json"
    as_json.write_bytes(b"[" + record + b"]")
    as_jsonl = tmp_path / "quotes.jsonl"
    as_jsonl.write_bytes(record + b"\n")
    test_quotes = tmp_path / "test_quotes.json"
    test_quotes.write_bytes(b'[{"input": ' + record + b"}]")

    haute = {
        "Quote Input, JSON": [row["region"] for row in _iter_records(as_json)],
        "Quote Input, JSON Lines": [row["region"] for row in _iter_records(as_jsonl)],
        "served request": [
            row["region"]
            for row in asyncio.run(
                read_limited_json_body(
                    _Request(b"[" + record + b"]"), operation="deploy_quote", limit_bytes=1 << 20
                )
            )
        ],
        "test quotes": [row["region"] for row in load_test_quote_file(test_quotes)],
        "Load File": [row["region"] for row in load_json_file(as_json)],
    }
    polars = {
        "Data Input, JSON": read_polars_input(
            {"format": "json", "mode": "read", "path": str(as_json)}
        )
        .collect()["region"]
        .to_list(),
        "Data Input, JSON Lines": read_polars_input(
            {"format": "ndjson", "mode": "scan", "path": str(as_jsonl)}
        )
        .collect()["region"]
        .to_list(),
    }

    assert haute == dict.fromkeys(haute, ["south"])
    assert polars == dict.fromkeys(polars, ["north"])


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("quotes.json", b'[{"id": 1}, {"id": 2}]'),
        ("quotes.json", b'{"id": 1}'),
        ("quotes.jsonl", b'{"id": 1}\n{"id": 2}\n'),
        ("quotes.xml", b"<quotes><quote><id>1</id></quote><quote><id>2</id></quote></quotes>"),
    ],
    ids=["json-array", "json-object", "jsonl", "xml"],
)
def test_a_request_file_with_a_byte_order_mark_reads_as_one_without(
    tmp_path: Path, name: str, body: bytes
) -> None:
    """IOL-02: feeds and Windows tools write the mark; it is not the analyst's to remove."""
    from haute._json_shred._records import _iter_records

    plain = tmp_path / "plain" / name
    marked = tmp_path / "marked" / name
    plain.parent.mkdir()
    marked.parent.mkdir()
    plain.write_bytes(body)
    marked.write_bytes(UTF8_BOM + body)

    assert list(_iter_records(marked)) == list(_iter_records(plain))


def test_an_empty_json_lines_file_holds_no_quotes(tmp_path: Path) -> None:
    """IOL-02: JSON Lines has no ``[]``; an empty ``.json`` file is refused instead."""
    from haute._json_shred._records import _iter_records

    (tmp_path / "quotes.jsonl").write_bytes(b"")
    (tmp_path / "quotes.json").write_bytes(b"")

    assert list(_iter_records(tmp_path / "quotes.jsonl")) == []
    with pytest.raises(InputFileError, match=r"^quotes\.json is empty, so it is not JSON\. "):
        list(_iter_records(tmp_path / "quotes.json"))


def test_a_fault_is_placed_without_holding_what_comes_before_it(tmp_path: Path) -> None:
    """A fault 12 MiB into a file, on a line as long, is placed holding a bounded chunk,
    never what comes before it."""
    import tracemalloc

    body = b'{"id": 1}\n' + b"x" * (12 * 1024 * 1024)
    path = tmp_path / "quotes.jsonl"
    path.write_bytes(body)

    tracemalloc.start()
    try:
        position = file_position(path, len(body))
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    assert position == (2, 12 * 1024 * 1024 + 1)
    assert peak < 6 * 1024 * 1024


def test_a_raw_file_that_starts_like_a_compressed_stream_is_placed_in_its_own_bytes(
    tmp_path: Path,
) -> None:
    """Load File and the shredder read a file's raw bytes, so their faults are placed in
    them, never in a decompression of a file that only starts like a gzip stream."""
    from haute._json_shred._records import _iter_records

    path = tmp_path / "bad.json"
    path.write_bytes(b"\x1f\x8b")

    with pytest.raises(InputFileError) as loaded:
        load_json_file(path)
    with pytest.raises(InputFileError) as shredded:
        list(_iter_records(path))

    assert (
        loaded.value.message
        == shredded.value.message
        == ("bad.json is not valid UTF-8: byte 0x8B at line 1, column 2. Save it as UTF-8.")
    )


def _compressed(kind: str, data: bytes) -> bytes:
    import gzip
    import zlib

    import pyarrow as pa

    if kind == "gzip":
        return gzip.compress(data, mtime=0)
    if kind == "zlib":
        return zlib.compress(data)
    sink = pa.BufferOutputStream()
    with pa.CompressedOutputStream(sink, "zstd") as stream:
        stream.write(data)
    return sink.getvalue().to_pybytes()


@pytest.mark.parametrize("kind", ["gzip", "zlib", "zstd"])
def test_a_compressed_csv_that_cannot_be_decompressed_is_refused_in_words(
    tmp_path: Path, kind: str
) -> None:
    """A small file truncated by its last byte, which the encoding check's read of its
    first bytes reaches: each decompressor's own failure is said for the file."""
    path = tmp_path / "quotes.csv"
    path.write_bytes(_compressed(kind, b"row_id,value\n1,a\n2,b\n")[:-1])

    with pytest.raises(InputFileError) as probed:
        text_encoding_refusal(path)

    assert probed.value.message == (
        f"quotes.csv is a {kind} file that cannot be decompressed: it may be truncated or damaged."
    )
