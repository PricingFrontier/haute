"""Finding the out-of-memory failure behind a translated exception."""

from __future__ import annotations

import errno
import re
import sys

# Windows' refusals of an allocation: ERROR_NOT_ENOUGH_MEMORY, ERROR_OUTOFMEMORY and
# ERROR_COMMITMENT_LIMIT (the paging file too small for the commit).
_WINDOWS_OUT_OF_MEMORY = frozenset({8, 14, 1455})
# How Polars says that memory was refused, read from the start of its message: past there, or
# in quotes, are the names and values of the user's data.
_REFUSED = re.compile(
    r"(?:File out of specification: )?(?:OOM: )?(?:"
    # The operating system's error as Rust, which Polars is written in, prints it: "Cannot
    # allocate memory (os error 12)". Its number says what it is in any language the system
    # speaks, whose words may hold an apostrophe.
    r"""(?:[^"'`:(\n]|(?<=\w)'(?=\w))*\(os error """
    rf"(?:{'|'.join(map(str, sorted({errno.ENOMEM, *_WINDOWS_OUT_OF_MEMORY})))})\)"
    # Rust's own words for one, of a buffer it could not make as large as it needed, and the
    # decompressor's.
    r"|out of memory(?=[:\n]|\Z)"
    r"|memory allocation failed because the memory allocator returned an error"
    r"|Allocation error : not enough memory"
    r")"
)


def memory_error_in(exc: BaseException) -> MemoryError | None:
    """Return the ``MemoryError`` behind *exc*, however many translations wrap it.

    A native cap's refusal surfaces as ``MemoryError`` wherever the allocation
    happened, and the layers above often re-raise it as their own error type.
    An allocation the operating system refuses arrives instead as an ``OSError``
    (``ENOMEM``, or Windows' commit limit), which Polars raises with no number but the
    one in its text, or as Polars' ``ComputeError`` that says so: for one of those a
    ``MemoryError`` standing for it is returned, caused by it. A value or a name of the
    user's in a library's message says nothing, whatever it holds.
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
    if isinstance(exc, OSError) and exc.errno is not None:
        refused = getattr(exc, "winerror", None) in _WINDOWS_OUT_OF_MEMORY
        return refused or exc.errno == errno.ENOMEM
    # Polars alone says it only in words, and in these types alone. Its other errors, a missing
    # file's among them, are of a name or a value; Arrow's refusal is a ``MemoryError``; and a
    # Haute error or a user's own exception that mentions memory is not an allocation refused.
    # Polars not loaded cannot have raised one, so the check imports nothing.
    polars = sys.modules.get("polars.exceptions")
    if type(exc) not in (OSError, getattr(polars, "ComputeError", OSError)):
        return False
    return _REFUSED.match(str(exc)) is not None
