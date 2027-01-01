"""Waiting for a person to sign in, which ends when the server is told to stop
(specs/server-api, Stopping during a sign-in).

A stopping server lets its open requests finish, and one that waits for somebody at a sign-in
page may not finish for five minutes. uvicorn runs the lifespan's shutdown only after them, so
:func:`ends_with_the_server` hears the signal itself. A library's wait is made through
:func:`wait_for_sign_in`; a process's is ended by whoever runs it, which asks
:func:`server_stopping`.
"""

from __future__ import annotations

import signal
import sys
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future, wait
from contextlib import contextmanager
from contextvars import copy_context
from types import FrameType
from typing import Any, TypeVar

from haute.errors import HauteError

__all__ = ["SignInStoppedError", "ends_with_the_server", "server_stopping", "wait_for_sign_in"]

_T = TypeVar("_T")

#: How often a wait looks whether the server is stopping.
LOOKED_EVERY_SECONDS = 0.2

#: What uvicorn stops at.
_STOPS = (
    (signal.SIGINT, signal.SIGTERM, signal.SIGBREAK)
    if sys.platform == "win32"
    else (signal.SIGINT, signal.SIGTERM)
)

# A plain flag and no Event: a signal's handler can interrupt any code, one holding an Event's
# own lock included.
_stopping = False


class SignInStoppedError(HauteError):
    """A sign-in no longer waited for, since the server is stopping."""

    def __init__(self) -> None:
        super().__init__("Haute is stopping, so it no longer waits for the sign-in.")


def server_stopping() -> bool:
    """Whether the server has been told to stop."""
    return _stopping


@contextmanager
def ends_with_the_server() -> Iterator[None]:
    """Held by a server's lifespan: the signal that stops it ends each sign-in waited for, and
    then reaches the handler that was there, uvicorn's. Off the main thread, where Python lets
    no handler be set, it does nothing."""
    global _stopping
    _stopping = False
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    before = {number: signal.getsignal(number) for number in _STOPS}

    def stop(number: int, frame: FrameType | None) -> None:
        global _stopping
        _stopping = True
        heard: Any = before[signal.Signals(number)]
        if callable(heard):
            heard(number, frame)

    # A signal nothing in Python handles (the system's default, or ignored) is left as it is.
    handled = [number for number, handler in before.items() if callable(handler)]
    for number in handled:
        signal.signal(number, stop)
    try:
        yield
    finally:
        for number in handled:
            signal.signal(number, before[number])


def wait_for_sign_in(ask: Callable[[], _T]) -> _T:
    """What *ask* returns or raises: a library's call that waits for somebody at a sign-in page
    and that nothing can interrupt. Once the server is stopping it is waited for no longer,
    :class:`SignInStoppedError`, and its thread ends with the process."""
    answer: Future[_T] = Future()
    context = copy_context()

    def run() -> None:
        try:
            answer.set_result(context.run(ask))
        except BaseException as exc:
            answer.set_exception(exc)

    threading.Thread(target=run, name="haute-sign-in", daemon=True).start()
    while not wait([answer], timeout=LOOKED_EVERY_SECONDS).done:
        if server_stopping():
            raise SignInStoppedError
    return answer.result()
