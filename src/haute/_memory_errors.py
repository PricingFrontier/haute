"""Finding the out-of-memory failure behind a translated exception."""

from __future__ import annotations

import errno
import re
import sys

# Windows' refusals of an allocation: ERROR_NOT_ENOUGH_MEMORY, ERROR_OUTOFMEMORY and
# ERROR_COMMITMENT_LIMIT (the paging file too small for the commit).
_WINDOWS_OUT_OF_MEMORY = frozenset({8, 14, 1455})
# The base error types of the native libraries whose errors say in words that memory was
# refused, by the module that defines each and its name there.
_NATIVE_ERROR_TYPES = (("polars.exceptions", "PolarsError"), ("pyarrow.lib", "ArrowException"))
# The operating system's error as Rust, which Polars is written in, prints it: "Cannot allocate
# memory (os error 12)". Its number says what it is in any language the system speaks.
_OS_ERROR = re.compile(r"\(os error (\d+)\)")
_NUMBERS_OUT_OF_MEMORY = frozenset(map(str, (errno.ENOMEM, *_WINDOWS_OUT_OF_MEMORY)))
# A refusal with no such number, in the libraries' own words: a decompressor's among them.
_OUT_OF_MEMORY = re.compile(
    r"cannot allocate memory|not enough memory|out of memory|memory allocation failed",
    re.IGNORECASE,
)
# What a library quotes in its message, a value or a name of the user's, to its closing mark or
# the end: no apostrophe opens or closes one.
_QUOTED = re.compile(
    r""""(?:[^"\\]|\\.)*(?:"|$)|`[^`]*(?:`|$)|(?<![^\W\d_])'.*?(?:'(?![^\W\d_])|$)"""
)


def memory_error_in(exc: BaseException) -> MemoryError | None:
    """Return the ``MemoryError`` behind *exc*, however many translations wrap it.

    A native cap's refusal surfaces as ``MemoryError`` wherever the allocation
    happened, and the layers above often re-raise it as their own error type.
    An allocation the operating system refuses arrives instead as an ``OSError``
    (``ENOMEM``, or Windows' commit limit), which Polars raises with the number in its
    text alone, or as a native library's error that says so: for one of those a
    ``MemoryError`` standing for it is returned, caused by it. A value or a name of the
    user's that a library quotes says nothing, whatever it holds.
    Code that records failures as diagnostics or as generic errors checks this
    first, so running out of memory is never mistaken for anything else.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, MemoryError):
            return current
        if _refused_allocation(current):
            standing = MemoryError(str(current))
            standing.__cause__ = current
            return standing
        seen.add(id(current))
        # ``raise ... from None`` says the failure is not the one it was raised during.
        current = current.__cause__ or (
            None if current.__suppress_context__ else current.__context__
        )
    return None


def _refused_allocation(exc: BaseException) -> bool:
    if isinstance(exc, OSError):
        if exc.errno is not None:
            refused = getattr(exc, "winerror", None) in _WINDOWS_OUT_OF_MEMORY
            return refused or exc.errno == errno.ENOMEM
        return bool(_numbered(str(exc)))
    # Only a native library's errors say it in words: a Haute error or a user's own exception
    # that mentions memory is not an allocation refused.
    if not isinstance(exc, _native_error_types()):
        return False
    # Its own words are the first line: what follows says where in the query it happened.
    said = _QUOTED.sub("", str(exc).partition("\n")[0])
    numbered = _numbered(said)
    return bool(_OUT_OF_MEMORY.search(said)) if numbered is None else numbered


def _numbered(said: str) -> bool | None:
    """Whether the operating system's error *said* names by its number refuses an allocation;
    None when it names none. The first is the error's, whatever a path after it holds."""
    found = _OS_ERROR.search(said)
    return None if found is None else found[1] in _NUMBERS_OUT_OF_MEMORY


def _native_error_types() -> tuple[type[BaseException], ...]:
    """The native libraries' error types, of those loaded: an error of a library not loaded
    cannot have been raised, so the check imports nothing."""
    found = (getattr(sys.modules.get(module), name, None) for module, name in _NATIVE_ERROR_TYPES)
    return tuple(kind for kind in found if isinstance(kind, type))
