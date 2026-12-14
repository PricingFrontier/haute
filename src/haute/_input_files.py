"""How Haute reads the bytes of an input's file, and what it says of one it cannot read.

The rules every reader of an input's own file holds to (the JSON shredder behind a Quote
Input, Load File, the CSV readers of a Data Input, a deployment's served request), so one
file reads alike whichever node reads it (specs/io-layer, "Reading an input's bytes"):

- A leading UTF-8 byte-order mark is read through, never taken for content: feeds and
  Windows tools write one, and they are not the analyst's to control.
- A JSON object that repeats a key keeps its last value, as Python and JavaScript read
  it. Nothing is refused for it. (A Data Input's JSON is read by Polars, by its own
  rules.)
- A request's JSON is read strictly, as RFC 8259 writes it (:func:`parse_json`), and a
  fault is placed and worded as Python's JSON reader places and words it.
- A file whose bytes cannot be read is an :class:`~haute.errors.InputFileError` naming
  the file from the project root and the line and column of the fault.
"""

from __future__ import annotations

import gzip
import io
import json
import re
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO, NamedTuple, cast

import msgspec

from haute.errors import InputFileError

UTF8_BOM = b"\xef\xbb\xbf"

# The bytes read at a time when a fault's line and column are counted.
_POSITION_CHUNK_BYTES = 1024 * 1024


def bom_length(head: bytes) -> int:
    """The length of the UTF-8 byte-order mark *head* starts with: 3, or 0 without one."""
    return len(UTF8_BOM) if head.startswith(UTF8_BOM) else 0


def without_bom(raw: bytes) -> bytes:
    """*raw* without the UTF-8 byte-order mark it may start with."""
    return raw[bom_length(raw) :]


# ---------------------------------------------------------------------------
# The bytes a reader takes
# ---------------------------------------------------------------------------

# The starts of the compressed streams Polars' CSV and JSON Lines readers decompress, as
# Polars recognises them: gzip, zlib (each of its three usual headers) and zstd.
_GZIP = b"\x1f\x8b"
_ZLIB = (b"\x78\x01", b"\x78\x9c", b"\x78\xda")
_ZSTD = b"\x28\xb5\x2f\xfd"


class _InflatingReader(io.RawIOBase):
    """A zlib stream's bytes, inflated a bounded piece at a time, so a small stream that
    inflates to a great deal is never held whole. A stream that ends before its end
    marker raises ``EOFError``, as gzip's reader does."""

    def __init__(self, raw: BinaryIO) -> None:
        self._raw = raw
        self._inflate = zlib.decompressobj()
        self._pending = b""

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        while not self._pending:
            source = self._inflate.unconsumed_tail or self._raw.read(_POSITION_CHUNK_BYTES)
            if not source:
                self._pending = self._inflate.flush()
                if not self._inflate.eof:
                    raise EOFError("zlib stream ended before its end marker")
                if not self._pending:
                    return 0
                break
            self._pending = self._inflate.decompress(source, _POSITION_CHUNK_BYTES)
        taken = min(len(buffer), len(self._pending))
        buffer[:taken] = self._pending[:taken]
        self._pending = self._pending[taken:]
        return taken


class _Decompressed(io.RawIOBase):
    """A decompressor's bytes, its own failures refused in words where it reads them.

    Only the decompressor's read is guarded, so a reader's own refusal raised while it
    reads the bytes passes as it is. pyarrow says a truncated zstd stream with a bare
    ``OSError``, which is its decompressor's word here, nothing else's.
    """

    def __init__(
        self,
        inflated: Any,
        *,
        path: str | Path,
        kind: str,
        failures: tuple[type[BaseException], ...],
    ) -> None:
        self._inflated = inflated
        self._path = path
        self._kind = kind
        self._failures = failures

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        try:
            data = self._inflated.read(len(buffer))
        except self._failures as exc:
            name = display_name(self._path)
            raise InputFileError(
                f"{name} is a {self._kind} file that cannot be decompressed: it may be "
                "truncated or damaged.",
                file=name,
            ) from exc
        buffer[: len(data)] = data
        return len(data)


@contextmanager
def open_input_bytes(path: str | Path) -> Iterator[BinaryIO]:
    """The bytes of the file *path* as Polars' text readers take them: decompressed when
    the file starts as a gzip, zlib or zstd stream, which Polars decompresses whatever the
    file's name, else as they are. A stream that cannot be decompressed (truncated or
    damaged) is refused in words. The text checks of a CSV or a JSON Lines file read the
    file so; a parser that reads the raw bytes places its faults in them instead."""
    with Path(path).open("rb") as raw:
        head = raw.read(len(_ZSTD))
        raw.seek(0)
        if head.startswith(_GZIP):
            with gzip.GzipFile(fileobj=raw) as inflated:
                yield _guarded(inflated, path, "gzip", (EOFError, zlib.error, gzip.BadGzipFile))
        elif head[:2] in _ZLIB:
            yield _guarded(_InflatingReader(raw), path, "zlib", (EOFError, zlib.error))
        elif head.startswith(_ZSTD):
            import pyarrow as pa

            with pa.input_stream(raw, compression="zstd") as inflated:
                yield _guarded(inflated, path, "zstd", (OSError, pa.ArrowException))
        else:
            yield raw


def _guarded(
    inflated: Any, path: str | Path, kind: str, failures: tuple[type[BaseException], ...]
) -> BinaryIO:
    return cast(
        BinaryIO,
        io.BufferedReader(_Decompressed(inflated, path=path, kind=kind, failures=failures)),
    )


# ---------------------------------------------------------------------------
# Where a fault is
# ---------------------------------------------------------------------------


# The bytes that continue a UTF-8 character: every other byte begins one.
_CONTINUATION_BYTES = bytes(range(0x80, 0xC0))


def _characters(text: bytes) -> int:
    """The characters UTF-8 *text* spells, a byte that is not UTF-8 counted as one."""
    return len(text.translate(None, _CONTINUATION_BYTES))


def file_position(path: str | Path, offset: int) -> tuple[int, int]:
    """The line and column of byte *offset* in the file *path*, both from one, the column
    in characters, so they point an editor at the byte; a leading byte-order mark is no
    column. *offset* counts in the file's raw bytes, as a parser that read them gives it.
    The file is read once, a bounded chunk at a time, so a fault far into a large file, or
    on a long line, is placed without holding either."""
    lines = 0
    column = 0
    read = 0
    with Path(path).open("rb") as source:
        while read < offset:
            chunk = source.read(min(_POSITION_CHUNK_BYTES, offset - read))
            if not chunk:
                break
            if read == 0:
                # The mark spells one character, which no editor shows.
                column -= int(chunk.startswith(UTF8_BOM))
            newline = chunk.rfind(b"\n")
            if newline < 0:
                column += _characters(chunk)
            else:
                lines += chunk.count(b"\n")
                column = _characters(chunk[newline + 1 :])
            read += len(chunk)
    return lines + 1, column + 1


def display_name(path: str | Path) -> str:
    """The file as a message names it (``haute._failure_answers.display_file``)."""
    from haute._failure_answers import display_file

    return display_file(str(path))


# ---------------------------------------------------------------------------
# A file that cannot be read
# ---------------------------------------------------------------------------


def not_utf8_error(path: str | Path, offset: int, byte: int) -> InputFileError:
    """The file *path*, whose byte *byte* at raw byte *offset* is not UTF-8, refused."""
    name = display_name(path)
    line, column = file_position(path, offset)
    return InputFileError(
        f"{name} is not valid UTF-8: byte 0x{byte:02X} at line {line}, column {column}. "
        "Save it as UTF-8.",
        file=name,
        line=line,
        column=column,
    )


def json_syntax_error(path: str | Path, offset: int, words: str) -> InputFileError:
    """The file *path*, whose JSON text is not JSON at byte *offset*, refused in *words*."""
    name = display_name(path)
    line, column = file_position(path, offset)
    return InputFileError(
        f"{name} is not valid JSON: {words} at line {line}, column {column}.",
        file=name,
        line=line,
        column=column,
    )


#: What a request file holding no quotes holds instead of nothing.
NO_QUOTES = "A JSON file that holds no quotes is []."


def empty_json_error(path: str | Path, *, instead: str = "") -> InputFileError:
    """The JSON file *path*, which holds nothing, refused, saying what to write *instead*
    when the reader has a value for nothing (a request file's :data:`NO_QUOTES`)."""
    name = display_name(path)
    return InputFileError(f"{name} is empty, so it is not JSON. {instead}".rstrip(), file=name)


# ---------------------------------------------------------------------------
# A JSON value read from bytes
# ---------------------------------------------------------------------------

#: The words of a fault that is a byte that is not UTF-8: its refusal names the byte.
NOT_UTF8 = "not valid UTF-8"

_TOO_DEEP = "Arrays and objects nested too deeply"
_NOT_A_VALUE = "Expecting value"
_OUT_OF_RANGE = "Number out of range"
_UNPAIRED_SURROGATE = "Unpaired surrogate in \\uXXXX escape"
_EXTRA_DATA = "Extra data"
# What Python's reader says where text cut before a value, or before a key, runs out.
_EXPECTING_THE_TOKEN = (_NOT_A_VALUE, "Expecting property name enclosed in double quotes")

#: What msgspec refuses JSON with: malformed JSON (a number out of range is its
#: ValidationError, a DecodeError), bytes inside a string that are not UTF-8, and nesting
#: past the interpreter's recursion limit. Every direct msgspec decode catches all three.
MSGSPEC_DECODE_FAULTS = (msgspec.DecodeError, UnicodeDecodeError, RecursionError)

# The tokens Python's JSON reader takes and msgspec refuses are among these: a string
# (whose escapes may hold half of a surrogate pair), a constant JSON does not have, and a
# number (which may be out of msgspec's range). A string not closed before the scan's end
# runs to it, possessively, so no quote inside it starts another: the scan stays linear.
_TOKEN = re.compile(
    r'"(?:[^"\\]++|\\.)*+"?'
    r"|(NaN|-?Infinity)"
    r"|(-?(?:0|[1-9][0-9]*+)(?:\.[0-9]++)?(?:[eE][+-]?[0-9]++)?)",
    re.DOTALL,
)
_ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|.)", re.DOTALL)
_HIGH_SURROGATES = range(0xD800, 0xDC00)
_LOW_SURROGATES = range(0xDC00, 0xE000)


def parse_json(raw: bytes | bytearray | memoryview) -> Any:
    """The JSON value the bytes *raw* spell, read strictly (RFC 8259) by msgspec.

    A repeated key keeps its last value, and an integer is read exactly, whatever its
    size. msgspec alone decides what is accepted. A refusal is raised as
    ``json.JSONDecodeError(words, "", offset)``, *offset* counted in *raw*'s bytes, where
    :func:`json_fault` places it.
    """
    try:
        return msgspec.json.decode(raw)
    except MSGSPEC_DECODE_FAULTS as exc:
        offset, words = json_fault(raw, exc)
        raise json.JSONDecodeError(words, "", offset) from exc


def json_fault(raw: bytes | bytearray | memoryview, exc: BaseException) -> tuple[int, str]:
    """Where in *raw* msgspec's refusal *exc* is, in bytes, and its words.

    msgspec's own place is missing for a value cut short or a number out of range, and
    lands past the fault for trailing content, a trailing comma or a half-typed literal,
    so the fault is placed again, the earliest first: the first byte that is not UTF-8
    (:data:`NOT_UTF8`); else the earlier of where Python's JSON reader faults, in its
    words, as Load File words them, and the first token Python's reader takes and msgspec
    does not (a constant JSON does not have, a number out of range, half of a surrogate
    pair). Python's reader reads only the text before that token (a string's up to the
    escape, closed there), so it builds no more than msgspec built before refusing.
    Nesting past the interpreter's recursion limit is placed at the value's first byte.
    Only a refusal is placed: nothing here accepts what msgspec refused.
    """
    try:
        text = str(raw, "utf-8")
    except UnicodeDecodeError as bad:
        return bad.start, NOT_UTF8
    first = _bytes_before(text, len(text) - len(text.lstrip(" \t\r\n")))
    if isinstance(exc, RecursionError):
        return first, _TOO_DEEP
    token = _first_token_msgspec_refuses(text)
    in_string = token is not None and token.at > token.start
    if token is None:
        end, read = len(text), text
    elif in_string:
        # The string's text before the escape is read too, the string closed there, so a
        # fault inside it before the escape (an escape or a character JSON does not have)
        # comes first.
        end, read = token.at, text[: token.at] + '"'
    else:
        end, read = token.start, text[: token.start]
    try:
        json.loads(read)
    except json.JSONDecodeError as fault:
        # Read up to the token, Python's reader runs out where it expects a value or a key,
        # or meets the quote that closed the string: that is the token's fault. Anything
        # else it finds is its own, and earlier.
        if (
            token is None
            or fault.pos < end
            or (not in_string and fault.msg not in _EXPECTING_THE_TOKEN)
        ):
            return _bytes_before(text, fault.pos), fault.msg
    except RecursionError:
        if token is None:
            return first, _TOO_DEEP
    except ValueError:
        pass  # an integer past Python's digit limit: msgspec refuses it too, as a token
    else:
        if token is not None and not in_string:
            # A whole value precedes the token: the token is content after it.
            return _bytes_before(text, token.start), _EXTRA_DATA
    if token is None:
        return first, str(exc)
    return _bytes_before(text, token.at), token.words


def _bytes_before(text: str, position: int) -> int:
    """The byte offset of character *position* of *text*, in UTF-8."""
    return len(text[:position].encode("utf-8"))


class _RefusedToken(NamedTuple):
    """A token Python's JSON reader takes and msgspec refuses: where it starts, where in it
    the fault is (a string's at its escape), and the fault's words."""

    start: int
    at: int
    words: str


def _first_token_msgspec_refuses(text: str) -> _RefusedToken | None:
    """The first token of *text* that Python's JSON reader takes and msgspec refuses, or
    ``None``. Past a syntax fault the tokens may be misread; Python's reader finds that
    fault first."""
    for token in _TOKEN.finditer(text):
        if token.group(1) is not None:
            return _RefusedToken(token.start(), token.start(), _NOT_A_VALUE)
        number = token.group(2)
        if number is not None:
            try:
                msgspec.json.decode(number)
            except msgspec.DecodeError:
                return _RefusedToken(token.start(), token.start(), _OUT_OF_RANGE)
            continue
        unpaired = _unpaired_surrogate(token.group())
        if unpaired is not None:
            return _RefusedToken(token.start(), token.start() + unpaired, _UNPAIRED_SURROGATE)
    return None


def _unpaired_surrogate(string: str) -> int | None:
    """Where in the JSON string token *string* a ``\\u`` escape holds half of a UTF-16
    surrogate pair whose other half is not the escape beside it, or ``None``."""
    high: tuple[int, int] | None = None  # (start, end) of a high half awaiting its low half
    for escape in _ESCAPE.finditer(string):
        unit = -1 if escape.group(1) is None else int(escape.group(1), 16)
        if high is not None:
            if escape.start() == high[1] and unit in _LOW_SURROGATES:
                high = None
                continue
            return high[0]
        if unit in _HIGH_SURROGATES:
            high = (escape.start(), escape.end())
        elif unit in _LOW_SURROGATES:
            return escape.start()
    return None if high is None else high[0]


def file_json_error(path: str | Path, offset: int, words: str) -> InputFileError:
    """A fault found at byte *offset* of *path*, as the file's refusal: bytes that are not
    UTF-8 named by their byte, anything else as JSON that is not JSON."""
    if words == NOT_UTF8:
        with Path(path).open("rb") as source:
            # The shredder reads a request file's bytes as they are: offsets count in them.
            source.seek(offset)
            byte = source.read(1)
        return not_utf8_error(path, offset, byte[0] if byte else 0)
    return json_syntax_error(path, offset, words)


# ---------------------------------------------------------------------------
# A text file saved in another encoding than UTF-8
# ---------------------------------------------------------------------------

# The bytes a text file's encoding is judged by: its byte-order mark and its first line.
_ENCODING_PROBE_BYTES = 4096

# The byte-order marks of the encodings that are not UTF-8, longest first: UTF-32's
# little-endian mark begins with UTF-16's.
_OTHER_BOMS: tuple[tuple[bytes, str], ...] = (
    (b"\x00\x00\xfe\xff", "UTF-32 (big-endian)"),
    (b"\xff\xfe\x00\x00", "UTF-32 (little-endian)"),
    (b"\xfe\xff", "UTF-16 (big-endian)"),
    (b"\xff\xfe", "UTF-16 (little-endian)"),
)


def _encoding_without_mark(first_line: bytes) -> str:
    """The encoding a first line holding null bytes is in, by where they fall (UTF-16 and
    UTF-32 spell an ASCII character with one or three null bytes beside it), or ``""``
    when they fall otherwise."""
    head = first_line[:4]
    if len(head) == 4 and head[1:] == b"\x00\x00\x00":
        return "UTF-32 (little-endian)"
    if len(head) == 4 and head[:3] == b"\x00\x00\x00":
        return "UTF-32 (big-endian)"
    if first_line[1:2] == b"\x00":
        return "UTF-16 (little-endian)"
    if first_line[:1] == b"\x00":
        return "UTF-16 (big-endian)"
    return ""


def text_encoding_refusal(path: str | Path) -> InputFileError | None:
    """The refusal of a text file *path* saved in another encoding than UTF-8, else ``None``.

    A UTF-16 or UTF-32 byte-order mark, or a null byte in the first line, which no UTF-8
    text holds, is a file in another encoding: Windows PowerShell 5.1 writes UTF-16 when
    output is redirected to a file. Read as UTF-8 it gives columns named with null
    characters, so it is refused naming the encoding found. Only the file's first bytes
    are read. A UTF-8 byte-order mark is UTF-8, and is read through.
    """
    with open_input_bytes(path) as source:
        head = source.read(_ENCODING_PROBE_BYTES)
    found = next((name for mark, name in _OTHER_BOMS if head.startswith(mark)), None)
    if found is None:
        first_line = without_bom(head).split(b"\n", 1)[0]
        if b"\x00" not in first_line:
            return None
        found = _encoding_without_mark(first_line)
    name = display_name(path)
    saved = (
        f"is saved as {found}, not UTF-8"
        if found
        else "is not UTF-8 text: its first line holds null bytes"
    )
    return InputFileError(f"{name} {saved}. Save it as UTF-8.", file=name)


def refuse_text_in_another_encoding(path: str | Path) -> None:
    """Raise :func:`text_encoding_refusal` of *path* when it has one."""
    refusal = text_encoding_refusal(path)
    if refusal is not None:
        raise refusal


# ---------------------------------------------------------------------------
# A JSON file loaded whole
# ---------------------------------------------------------------------------


def load_json_file(path: str | Path) -> Any:
    """The JSON value of the file *path*, as Load File loads it.

    The bytes are read as UTF-8, strictly: a byte that is not UTF-8 is refused naming the
    file and the byte's place, never replaced, so a value (or a key a lookup then never
    matches) is never changed without a word. A leading byte-order mark is read through;
    a file holding nothing is refused as empty. Python's own JSON reader parses the
    text, as before, so ``NaN``, integers of any size and a repeated key's last value
    are read as they were.
    """
    raw = Path(path).read_bytes()
    start = bom_length(raw)
    try:
        text = raw[start:].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise not_utf8_error(path, start + exc.start, raw[start + exc.start]) from None
    if not text.strip():
        raise empty_json_error(path)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        offset = start + len(text[: exc.pos].encode("utf-8"))
        raise json_syntax_error(path, offset, exc.msg) from None


def refuse_json_lines_with_a_mark(path: str | Path) -> None:
    """Refuse a Data Input's JSON Lines file that starts with a byte-order mark, in words.

    Polars' JSON Lines reader cannot read through the mark, and a scan cannot skip it
    without copying the file, so the file is refused naming it and the mark, where Polars
    would say ``InternalError(TapeError) at character 0``. Haute's own readers read
    through the mark.
    """
    with open_input_bytes(path) as source:
        if bom_length(source.read(len(UTF8_BOM))) == 0:
            return
    name = display_name(path)
    raise InputFileError(
        f"{name} starts with a byte-order mark, which a Data Input cannot read a JSON Lines "
        "file through. Save it as UTF-8 without one.",
        file=name,
        line=1,
        column=1,
    )
