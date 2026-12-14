"""Mutation witnesses for bounded structured-input byte state machines."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace
from typing import Any

import msgspec
import pytest

from haute._api_input_schema import ApiInputSchemaError
from haute._json_shred import _records, _shred
from haute.errors import InputFileError


class _RecordingBinarySource:
    """Binary source that exposes the caller's bounded-read contract."""

    def __init__(self, payload: bytes) -> None:
        self._source = io.BytesIO(payload)
        self.read_sizes: list[int] = []
        self.readline_sizes: list[int] = []

    def __enter__(self) -> _RecordingBinarySource:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self, size: int = -1) -> bytes:
        self.read_sizes.append(size)
        return self._source.read(size)

    def readline(self, size: int = -1) -> bytes:
        self.readline_sizes.append(size)
        return self._source.readline(size)

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        return self._source.seek(offset, whence)

    def tell(self) -> int:
        return self._source.tell()


@pytest.mark.parametrize("token", [b"<!DOCTYPE", b"<!ENTITY", b"<!doctype", b"<!entity"])
def test_xml_declaration_scanner_rejects_every_split_point(token: bytes) -> None:
    for split in range(1, len(token)):
        carry = _records._scan_xml_declaration_chunk(b"", b"<root>" + token[:split])
        with pytest.raises(ApiInputSchemaError, match="DTD and entity"):
            _records._scan_xml_declaration_chunk(carry, token[split:] + b"</root>")


def test_xml_declaration_scanner_tracks_exact_overlap_and_utf_nuls() -> None:
    safe = b"abcdefghijklmnopq"
    assert _records._scan_xml_declaration_chunk(b"", safe) == safe[-8:].upper()
    with pytest.raises(ApiInputSchemaError, match="DTD and entity"):
        _records._scan_xml_declaration_chunk(b"", b"<\x00!\x00D\x00O\x00C\x00T\x00Y\x00P\x00E")


@pytest.mark.parametrize(
    "token", [b"<\x00!\x00D\x00O\x00C\x00T\x00Y\x00P\x00E", b"<\x00!\x00E\x00N\x00T\x00I\x00T\x00Y"]
)
def test_xml_declaration_scanner_rejects_utf_nul_tokens_at_every_split(token: bytes) -> None:
    for split in range(1, len(token)):
        carry = _records._scan_xml_declaration_chunk(b"", token[:split])
        with pytest.raises(ApiInputSchemaError, match="DTD and entity"):
            _records._scan_xml_declaration_chunk(carry, token[split:])


def test_xml_child_tracker_enforces_exact_encoded_boundary_and_resets() -> None:
    tracker = _records._XmlDirectChildByteTracker(limit=39)
    parser = SimpleNamespace(CurrentByteIndex=10)
    tracker._parser = parser

    tracker._start_element("root", {})
    assert tracker._depth == 1
    assert tracker._record_start is None

    parser.CurrentByteIndex = 20
    tracker._start_element("item", {})
    assert tracker._depth == 2
    assert tracker._record_start == 20
    assert tracker._closing_tag_allowance == 28

    parser.CurrentByteIndex = 31
    tracker._check_open_record()  # 11 observed bytes + 28 reserved bytes == the limit.
    tracker._end_element("item")
    assert tracker._depth == 1
    assert tracker._record_start is None
    assert tracker._closing_tag_allowance == 0

    parser.CurrentByteIndex = 40
    tracker._end_element("root")
    assert tracker._depth == 0


def test_xml_child_tracker_rejects_one_byte_over_the_exact_boundary() -> None:
    tracker = _records._XmlDirectChildByteTracker(limit=38)
    parser = SimpleNamespace(CurrentByteIndex=10)
    tracker._parser = parser
    tracker._start_element("root", {})
    parser.CurrentByteIndex = 20
    tracker._start_element("item", {})
    parser.CurrentByteIndex = 31
    with pytest.raises(ApiInputSchemaError, match="XML record exceeds"):
        tracker._check_open_record()


def test_xml_child_tracker_keeps_direct_child_boundary_through_nested_elements() -> None:
    # The arithmetic-sensitive name has a length that distinguishes common
    # +/|/^/* allowance mutations while remaining a valid XML name.
    name = "a-b.c_d:eF"
    allowance = 4 * (len(name) + 3)
    tracker = _records._XmlDirectChildByteTracker(limit=allowance + 14)
    parser = SimpleNamespace(CurrentByteIndex=100)
    tracker._parser = parser

    tracker._start_element("root", {})
    parser.CurrentByteIndex = 120
    tracker._start_element(name, {})
    record_start = tracker._record_start
    parser.CurrentByteIndex = 126
    tracker._start_element("nested", {})
    assert tracker._depth == 3
    assert tracker._record_start == record_start == 120
    assert tracker._closing_tag_allowance == allowance

    parser.CurrentByteIndex = 134
    tracker._end_element("nested")
    assert tracker._depth == 2
    assert tracker._record_start == 120
    tracker._check_open_record()  # 14 observed + the reserved close tag is exact.
    tracker._end_element(name)
    assert tracker._record_start is None

    too_large = _records._XmlDirectChildByteTracker(limit=allowance + 13)
    too_large._parser = SimpleNamespace(CurrentByteIndex=100)
    too_large._start_element("root", {})
    too_large._parser.CurrentByteIndex = 120
    too_large._start_element(name, {})
    too_large._parser.CurrentByteIndex = 134
    with pytest.raises(ApiInputSchemaError, match="XML record exceeds"):
        too_large._check_open_record()


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        (b"<root><row><a>1</a></row><row><a>2</a></row></root>", True),
        (b"<root><row><a>1</a></row></root>", True),
        (b"<root id='x'><row><a>1</a></row></root>", False),
        (b"<root><row><a>1</a></row><other><a>2</a></other></root>", False),
        (b"<root><row>scalar</row><row>other</row></root>", False),
        (b"<root/>", False),
    ],
)
def test_xml_shape_classifier_distinguishes_every_record_condition(
    tmp_path, document: bytes, expected: bool
) -> None:
    path = tmp_path / "records.xml"
    path.write_bytes(document)
    shape = _records._inspect_xml_record_shape(path, len(document) + 128)
    assert shape.repeated_object_children is expected


def test_xml_shape_classifier_reads_one_byte_past_the_odd_record_limit() -> None:
    source = _RecordingBinarySource(b"<r/>")
    path = SimpleNamespace(open=lambda _mode: source)

    assert not _records._inspect_xml_record_shape(path, 7).repeated_object_children
    assert source.read_sizes == [8, 8]


@pytest.mark.parametrize(
    "document",
    [
        b"<root>text<row><a>1</a></row></root>",
        b"<root><row><a>1</a></row>tail</root>",
    ],
)
def test_xml_shape_classifier_rejects_root_mixed_text(tmp_path, document: bytes) -> None:
    path = tmp_path / "mixed.xml"
    path.write_bytes(document)
    with pytest.raises(ApiInputSchemaError, match="mixed text"):
        _records._inspect_xml_record_shape(path, len(document) + 128)


@pytest.mark.parametrize("document", [b"<root>", b"<root><row></root>"])
def test_xml_shape_classifier_wraps_malformed_xml(tmp_path, document: bytes) -> None:
    path = tmp_path / "malformed.xml"
    path.write_bytes(document)
    with pytest.raises(ApiInputSchemaError, match="Invalid XML"):
        _records._inspect_xml_record_shape(path, 128)


def test_repeated_xml_iterator_yields_each_object_and_rejects_scalar(tmp_path) -> None:
    valid = tmp_path / "valid.xml"
    valid.write_bytes(b"<root><row><a>1</a></row><row><a>2</a></row></root>")
    assert list(_records._iter_repeated_xml_records(valid, 1_024)) == [
        {"a": "1"},
        {"a": "2"},
    ]

    scalar = tmp_path / "scalar.xml"
    scalar.write_bytes(b"<root><row>value</row></root>")
    with pytest.raises(RuntimeError, match="shape changed"):
        list(_records._iter_repeated_xml_records(scalar, 1_024))


def test_repeated_xml_iterator_reads_one_byte_past_the_odd_record_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class NoopByteTracker:
        def __init__(self, _limit: int) -> None:
            pass

        def feed(self, _chunk: bytes) -> None:
            pass

        def close(self) -> None:
            pass

    source = _RecordingBinarySource(b"<r><x><a>1</a></x></r>")
    path = SimpleNamespace(open=lambda _mode: source)
    monkeypatch.setattr(_records, "_XmlDirectChildByteTracker", NoopByteTracker)
    monkeypatch.setattr(_records, "_validate_xml_record_value_size", lambda *_args: None)

    assert list(_records._iter_repeated_xml_records(path, 7)) == [{"a": "1"}]
    assert source.read_sizes and set(source.read_sizes) == {8}


def test_repeated_xml_iterator_preserves_order_and_enforces_serialized_record_limit(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class NoopByteTracker:
        def __init__(self, _limit: int) -> None:
            pass

        def feed(self, _chunk: bytes) -> None:
            pass

        def close(self) -> None:
            pass

    # Isolate the separate logical-record serialization contract from the
    # conservative on-wire XML byte guard (covered above).
    monkeypatch.setattr(_records, "_XmlDirectChildByteTracker", NoopByteTracker)
    path = tmp_path / "records.xml"
    path.write_bytes(b"<root><row><a>1</a></row><row><a>22</a></row></root>")
    assert list(_records._iter_repeated_xml_records(path, len(b'{"a":"22"}'))) == [
        {"a": "1"},
        {"a": "22"},
    ]
    with pytest.raises(ApiInputSchemaError, match="XML record exceeds"):
        list(_records._iter_repeated_xml_records(path, len(b'{"a":"22"}') - 1))


@pytest.mark.parametrize("payload", [b"<root>", b"<!DOCTYPE root>"])
def test_repeated_xml_iterator_rejects_malformed_and_declarations(tmp_path, payload: bytes) -> None:
    path = tmp_path / "bad.xml"
    path.write_bytes(payload)
    with pytest.raises(ApiInputSchemaError, match="Invalid XML|DTD and entity"):
        list(_records._iter_repeated_xml_records(path, 128))


def test_bounded_xml_root_accepts_exact_limit_and_rejects_next_byte(tmp_path) -> None:
    document = b"<root><value>1</value></root>"
    path = tmp_path / "one.xml"
    path.write_bytes(document)
    assert _records._parse_bounded_xml_root(path, len(document)).tag == "root"
    with pytest.raises(ApiInputSchemaError, match="XML record exceeds"):
        _records._parse_bounded_xml_root(path, len(document) - 1)

    empty = tmp_path / "empty.xml"
    empty.write_bytes(b"")
    with pytest.raises(ApiInputSchemaError, match="Invalid XML.*no element found"):
        _records._parse_bounded_xml_root(empty, 1)


def test_bounded_xml_root_crosses_small_chunks_and_handles_whitespace_errors(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_records, "_STRUCTURED_INPUT_PARSE_CHUNK_BYTES", 3)
    document = b" \n<root><value>1</value></root>\t"
    path = tmp_path / "chunked.xml"
    path.write_bytes(document)
    assert _records._parse_bounded_xml_root(path, len(document)).tag == "root"
    with pytest.raises(ApiInputSchemaError, match="XML record exceeds"):
        _records._parse_bounded_xml_root(path, len(document) - 1)
    malformed = tmp_path / "malformed.xml"
    malformed.write_bytes(b"<root><x></root>")
    with pytest.raises(ApiInputSchemaError, match="Invalid XML"):
        _records._parse_bounded_xml_root(malformed, 128)


@pytest.mark.parametrize("chunk_bytes", [0, -1])
def test_jsonl_byte_ranges_require_a_strictly_positive_chunk(tmp_path, chunk_bytes: int) -> None:
    path = tmp_path / "records.jsonl"
    path.write_bytes(b"{}\n")
    with pytest.raises(ValueError, match="must be positive"):
        _records._jsonl_byte_ranges(path, chunk_bytes)


@pytest.mark.parametrize(
    ("payload", "chunk_bytes", "expected"),
    [
        (b"", 1, []),
        (b"abc", 3, [(0, 3)]),
        (b"abc", 4, [(0, 3)]),
        (b"a\nbb\nccc\n", 1, [(0, 2), (2, 5), (5, 9)]),
        (b"a\nbb\nccc\n", 2, [(0, 5), (5, 9)]),
        (b"a\nbb\nccc\n", 4, [(0, 5), (5, 9)]),
        (b"abcdefghij", 3, [(0, 10)]),
    ],
)
def test_jsonl_byte_ranges_tile_whole_records_exactly(
    tmp_path, payload: bytes, chunk_bytes: int, expected: list[tuple[int, int]]
) -> None:
    path = tmp_path / "records.jsonl"
    path.write_bytes(payload)
    ranges = _records._jsonl_byte_ranges(path, chunk_bytes)
    assert ranges == expected
    assert b"".join(payload[start:end] for start, end in ranges) == payload


@pytest.mark.parametrize(
    ("payload", "chunk_bytes", "expected"),
    [
        (b"a\n", 2, [(0, 2)]),  # size == chunk
        (b"a\nb", 2, [(0, 3)]),  # one byte past chunk, no final newline
        (b"a\nbb\nccc", 3, [(0, 5), (5, 8)]),
        (b"\n\nabc\n\n", 2, [(0, 6), (6, 7)]),
        (b"very-long-record-without-newline", 1, [(0, 32)]),
    ],
)
def test_jsonl_byte_ranges_respect_seek_boundaries_and_unterminated_lines(
    tmp_path, payload: bytes, chunk_bytes: int, expected: list[tuple[int, int]]
) -> None:
    path = tmp_path / "seek.jsonl"
    path.write_bytes(payload)
    ranges = _records._jsonl_byte_ranges(path, chunk_bytes)
    assert ranges == expected
    assert ranges[0][0] == 0
    assert ranges[-1][1] == len(payload)
    assert all(left[1] == right[0] for left, right in zip(ranges, ranges[1:]))


def test_record_iterator_enforces_exact_jsonl_limit_and_skip_accounting(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = b'{"a":1}'
    monkeypatch.setattr(_records, "_structured_input_record_limit", lambda: len(record))

    exact = tmp_path / "exact.ndjson"
    exact.write_bytes(record)
    stats = _records.ShredSkipStats()
    assert list(_records._iter_records(exact, stats=stats)) == [{"a": 1}]
    assert stats.skipped_records == 0

    too_large = tmp_path / "large.jsonl"
    too_large.write_bytes(record + b" ")
    with pytest.raises(ApiInputSchemaError, match="JSONL record exceeds"):
        list(_records._iter_records(too_large))


def test_record_iterator_jsonl_requests_one_byte_past_record_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _RecordingBinarySource(b'{"a":1}')
    path = SimpleNamespace(suffix=".jsonl", open=lambda _mode, **_kwargs: source)
    monkeypatch.setattr(_records, "_structured_input_record_limit", lambda: 7)
    assert list(_records._iter_records(path)) == [{"a": 1}]
    assert source.readline_sizes == [8, 8]


def test_record_iterator_dispatches_case_insensitive_xml_suffix(tmp_path) -> None:
    path = tmp_path / "records.XML"
    path.write_bytes(b"<root><row><a>1</a></row><row><a>2</a></row></root>")
    assert list(_records._iter_records(path)) == [{"a": "1"}, {"a": "2"}]


def test_record_iterator_counts_each_scalar_but_not_blank_jsonl_line(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_records, "_structured_input_record_limit", lambda: 128)
    path = tmp_path / "mixed.jsonl"
    path.write_bytes(b'\n1\n[]\n{"a":2}\n')
    stats = _records.ShredSkipStats()
    assert list(_records._iter_records(path, stats=stats)) == [{"a": 2}]
    assert stats.skipped_records == 2


def test_record_iterator_root_object_scalar_and_array_paths(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_records, "_structured_input_record_limit", lambda: 128)

    obj_path = tmp_path / "object.json"
    obj_path.write_bytes(b'{"a":1}')
    assert list(_records._iter_records(obj_path)) == [{"a": 1}]

    scalar_path = tmp_path / "scalar.json"
    scalar_path.write_bytes(b"1")
    scalar_stats = _records.ShredSkipStats()
    assert list(_records._iter_records(scalar_path, stats=scalar_stats)) == []
    assert scalar_stats.skipped_records == 1

    array_path = tmp_path / "array.json"
    array_path.write_bytes(b'[1,{"a":2},[],{"a":3}] \r\n')
    array_stats = _records.ShredSkipStats()
    assert list(_records._iter_records(array_path, stats=array_stats)) == [
        {"a": 2},
        {"a": 3},
    ]
    assert array_stats.skipped_records == 2


def test_record_iterator_root_document_reads_one_byte_past_the_odd_record_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _RecordingBinarySource(b"{}")
    path = SimpleNamespace(suffix=".json", open=lambda _mode: source)
    monkeypatch.setattr(_records, "_structured_input_record_limit", lambda: 7)

    assert list(_records._iter_records(path)) == [{}]
    # The byte-order-mark probe, the first byte, then one byte past the limit.
    assert source.read_sizes == [3, 1, 8, 8]


def test_trailing_json_error_reports_the_exact_absolute_byte_offset() -> None:
    source = io.BytesIO(b" \tx")

    with pytest.raises(json.JSONDecodeError) as raised:
        _records._validate_json_trailing_whitespace(source, 6)

    assert raised.value.pos == 8


def _elements(body: bytes, *, limit: int = 1 << 20) -> list[Any]:
    """The elements of the root array whose bytes after its ``[`` are *body*."""
    return list(_records._iter_root_array_values(io.BytesIO(body), 1, limit))


@pytest.mark.parametrize(
    "element",
    [b'"ab"', b"1234", b"[12]", b'{"a":1}', b'{"s":"[x"}', b"[1]  "],
    ids=["string", "scalar", "array", "object", "misleading-string", "trailing-space"],
)
def test_root_array_element_may_fill_the_limit_but_not_pass_it(element: bytes) -> None:
    # Whitespace before the delimiter counts towards the element, as it is held.
    body = element + b",0]"

    assert _elements(body, limit=len(element)) == [msgspec.json.decode(element), 0]
    with pytest.raises(ApiInputSchemaError, match="JSON array element exceeds"):
        _elements(body, limit=len(element) - 1)


@pytest.mark.parametrize("opening", [b'"', b"["])
def test_root_array_element_cut_by_the_end_of_the_file_is_refused_first_by_the_limit(
    opening: bytes,
) -> None:
    with pytest.raises(ApiInputSchemaError, match="JSON array element exceeds"):
        _elements(b"1" + opening + b"x", limit=2)
    with pytest.raises(json.JSONDecodeError, match="unexpected end of data") as raised:
        _elements(b"1" + opening + b"x", limit=3)
    assert raised.value.pos == 4


# Strings holding brackets, commas, escapes and multibyte UTF-8, nested values and
# whitespace: every chunk size below splits some token of it.
_SPLIT_DOCUMENT = (
    b' [ {"s":"a,]}\\"[\\\\","u":"\xc3\xa9\xe2\x82\xac\xf0\x9f\x98\x80",'
    b'"n":[{"k":[1,{"x":null}]},2]} ,\n "t\\u00e9" , 3.5e2, [ [] ,{}] , {"s":"]"},'
    b' {"e":"\\\\"}, true ]  \n'
)


@pytest.mark.parametrize("chunk_bytes", [*range(1, 18), 64])
def test_root_array_elements_split_across_chunks_decode_identically(
    tmp_path, monkeypatch: pytest.MonkeyPatch, chunk_bytes: int
) -> None:
    path = tmp_path / "split.json"
    path.write_bytes(_SPLIT_DOCUMENT)
    monkeypatch.setattr(_records, "_STRUCTURED_INPUT_PARSE_CHUNK_BYTES", chunk_bytes)
    elements = msgspec.json.decode(_SPLIT_DOCUMENT)
    stats = _records.ShredSkipStats()

    assert list(_records._iter_records(path, stats=stats)) == [
        element for element in elements if isinstance(element, dict)
    ]
    assert stats.skipped_records == sum(not isinstance(element, dict) for element in elements)


@pytest.mark.parametrize(
    "element",
    [b'{"s":"[x"}', b'{"s":"}"}', b'["]"]', b'{"s":"{"}', b'[{"a":"]["}]', b'{"q":"\\"}"}'],
)
def test_a_bracket_inside_a_string_never_moves_an_element_boundary(element: bytes) -> None:
    assert _elements(element + b"," + element + b"]") == [msgspec.json.decode(element)] * 2


def test_a_guess_that_runs_past_its_element_is_found_exactly() -> None:
    # Counting the brackets inside the strings makes one balanced match cover both
    # elements; msgspec refuses that guess, and the exact scan finds the two.
    assert _elements(b'{"a":"{"},{"b":"}"}]') == [{"a": "{"}, {"b": "}"}]


def test_a_malformed_element_with_balanced_brackets_raises_its_parse_error() -> None:
    with pytest.raises(json.JSONDecodeError):
        _elements(b"{a:1},2]")


def test_an_element_nested_deeper_than_one_match_follows_is_found_exactly() -> None:
    deep = b"[" * 12 + b'{"a":"]"}' + b"]" * 12

    assert _elements(deep + b"," + deep + b"]") == [msgspec.json.decode(deep)] * 2


def test_root_array_yields_its_first_record_after_reading_one_chunk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _RecordingBinarySource(b"[" + b",".join(b'{"i":%d}' % i for i in range(5000)) + b"]")
    path = SimpleNamespace(suffix=".json", open=lambda _mode: source)
    monkeypatch.setattr(_records, "_STRUCTURED_INPUT_PARSE_CHUNK_BYTES", 64)
    monkeypatch.setattr(_records, "_structured_input_record_limit", lambda: 128)

    records = _records._iter_records(path)

    assert next(records) == {"i": 0}
    # The byte-order-mark probe, the leading byte, then one chunk.
    assert source.read_sizes == [3, 1, 64]


def test_root_array_element_over_the_limit_is_refused_within_one_chunk_of_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _RecordingBinarySource(b'["' + b"x" * 10_000 + b'"]')
    path = SimpleNamespace(suffix=".json", open=lambda _mode: source)
    monkeypatch.setattr(_records, "_STRUCTURED_INPUT_PARSE_CHUNK_BYTES", 64)
    monkeypatch.setattr(_records, "_structured_input_record_limit", lambda: 100)

    with pytest.raises(ApiInputSchemaError, match="JSON array element exceeds"):
        list(_records._iter_records(path))
    # The byte-order-mark probe, the leading byte, then chunks until the held element
    # passes 100 bytes.
    assert source.read_sizes == [3, 1, 64, 64]


def _root_column_config(type_token: str) -> dict[str, object]:
    return {
        "path": "x.json",
        "tables": [
            {
                "path": "$[:]",
                "label": "root",
                "emit": True,
                "columns": [
                    {
                        "name": "value",
                        "path": "$[:].value",
                        "type": type_token,
                        "selected": True,
                    }
                ],
            }
        ],
    }


def test_normal_float_column_is_not_scalar_leaf_coerced_while_shredding() -> None:
    buffers = _shred.shred_to_buffers([{"value": 1}], _root_column_config("float"))

    assert buffers["root"] == [{"value": 1}]
    assert type(buffers["root"][0]["value"]) is int


def test_normal_string_column_token_uses_value_equality() -> None:
    noninterned = "".join(["s", "t", "r"])
    expected = "str"
    assert noninterned == expected and noninterned is not expected

    buffers = _shred.shred_to_buffers([{"value": 1}], _root_column_config(noninterned))

    assert buffers["root"] == [{"value": "1"}]


@pytest.mark.parametrize(
    ("payload", "words", "column"),
    [
        # The end of the file, the comma (the scanner places a trailing comma at it), the `x`.
        (b"[{}", "unexpected end of data", 4),
        (b"[{},]", "trailing comma in array", 4),
        (b"[{}]x", "unexpected trailing data", 5),
    ],
    ids=["incomplete", "trailing-comma", "trailing-data"],
)
def test_record_iterator_rejects_incomplete_or_trailing_array_syntax(
    tmp_path, monkeypatch: pytest.MonkeyPatch, payload: bytes, words: str, column: int
) -> None:
    monkeypatch.setattr(_records, "_structured_input_record_limit", lambda: 128)
    path = tmp_path / "invalid.json"
    path.write_bytes(payload)
    with pytest.raises(InputFileError) as raised:
        list(_records._iter_records(path))
    assert raised.value.message == (
        f"invalid.json is not valid JSON: {words} at line 1, column {column}."
    )
    assert (raised.value.file, raised.value.line, raised.value.column) == (
        "invalid.json",
        1,
        column,
    )


def test_an_element_whose_strings_hide_its_nesting_is_refused_in_words(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Brackets inside strings make a 2,001-deep element look two deep to the bracket
    guess, whose own decode then recurses past the interpreter's limit: the element is
    found exactly and refused as the file's fault, never as a RecursionError.

    Where that limit lies differs by version (Python 3.12 counts C recursion apart, with a
    higher limit, and 3.14 measures the stack), so msgspec recurses out on this element
    whatever the version, as it does at its real limit."""
    depth = 2_000
    element = b'{"root":' + b'{"a":"}","b":' * depth + b"0" + b',"c":"{"}' * depth + b"}"
    assert len(element) < _records._STRUCTURED_INPUT_PARSE_CHUNK_BYTES
    path = tmp_path / "deep.json"
    path.write_bytes(b"[" + element + b"]")
    decode = msgspec.json.decode

    def recursing(raw: Any, *args: Any, **kwargs: Any) -> Any:
        if bytes(raw).startswith(b'{"root":'):
            raise RecursionError("maximum recursion depth exceeded while deserializing an object")
        return decode(raw, *args, **kwargs)

    monkeypatch.setattr(msgspec.json, "decode", recursing)

    with pytest.raises(InputFileError) as raised:
        list(_records._iter_records(path))

    assert raised.value.message == (
        "deep.json is not valid JSON: Arrays and objects nested too deeply at line 1, column 2."
    )
