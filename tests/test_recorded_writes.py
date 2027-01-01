"""The editor never gives up on a write that records the project with git
(specs/frontend-shared, "A write that records the project with git").

On a slow computer Commit took 33 seconds: the browser's 30-second default reported a failure
for a milestone that landed. The browser's request code now knows these writes by their path
(``RECORDED_WITH_GIT``), and this holds that list to the server's own routes.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from types import CodeType, FunctionType
from typing import Any

import pytest

from haute.routes.pipeline import _apply_repair
from haute.schemas import SaveCapture
from tests._project import project_app

_CLIENT = Path(__file__).parents[1] / "frontend" / "src" / "api" / "client.ts"
_READS = {"GET", "HEAD", "OPTIONS"}

#: What takes a turn with every save: the lock, and the call that holds it for a write.
_TURNS = {"save_lock", "project_write"}

#: The posts that take that turn to read and write nothing in it. The submodel ones answer a
#: graph for the canvas to hold, so one the browser gave up on changed nothing; the assistant's
#: message is a stream, which has no deadline.
_WRITE_NOTHING = {
    "/api/assistant/message",
    "/api/submodel/create",
    "/api/submodel/dissolve",
    "/api/submodel/instance",
}


def _waited_for() -> re.Pattern[str]:
    """``RECORDED_WITH_GIT``, as ``client.ts`` writes it."""
    written = re.search(
        r"^const RECORDED_WITH_GIT =\s*/(.+)/$", _CLIENT.read_text(encoding="utf-8"), re.MULTILINE
    )
    assert written is not None, "client.ts names no RECORDED_WITH_GIT"
    return re.compile(written[1].replace(r"\/", "/"))


def _routes(routes: list[Any]) -> Iterator[Any]:
    for route in routes:
        if hasattr(route, "response_model"):
            yield route
        included = getattr(route, "original_router", None)
        if included is not None:
            yield from _routes(included.routes)


def _names(code: CodeType) -> Iterator[str]:
    """Every name *code* uses, the functions written inside it included."""
    yield from code.co_names
    for constant in code.co_consts:
        if isinstance(constant, CodeType):
            yield from _names(constant)


def _takes_a_turn(function: FunctionType, seen: set[FunctionType]) -> bool:
    """Whether *function*, or one of Haute's that it uses, waits behind a save."""
    seen.add(function)
    names = set(_names(function.__code__))
    if names & _TURNS:
        return True
    used = (function.__globals__.get(name) for name in names)
    return any(
        _takes_a_turn(other, seen)
        for other in used
        if isinstance(other, FunctionType)
        and other.__module__.partition(".")[0] == "haute"
        and other not in seen
    )


def _recorded_writes() -> set[str]:
    """The path of each write the server records with git, or that waits its turn behind one:
    every one of the git panel's, each that answers what it recorded, and each whose route
    takes the saves' lock, but for those that write nothing."""
    found = set()
    for route in _routes(project_app().routes):
        model = route.response_model
        records = isinstance(model, type) and issubclass(model, SaveCapture)
        if not set(route.methods) <= _READS and (
            route.path.startswith("/api/git/") or records or _takes_a_turn(route.endpoint, set())
        ):
            found.add(route.path)
    assert found >= _WRITE_NOTHING
    return found - _WRITE_NOTHING


@pytest.mark.meta
def test_the_browser_waits_for_every_write_that_is_recorded_with_git() -> None:
    writes = _recorded_writes()

    assert {
        "/api/git/commit",
        "/api/pipeline/save",
        "/api/pipeline/node/save",
        "/api/pipeline/repair/remove/apply",
        "/api/pipeline/repair/recover/apply",
        "/api/pipeline/repair/connection/remove/apply",
        "/api/utility/{module}",
        "/api/project-files/content",
        "/api/workbench/form",
        "/api/assistant/changes/undo",
    } <= writes
    waited_for = _waited_for()
    assert sorted(path for path in writes if not waited_for.match(path)) == []
    for other in ("/api/pipeline/preview", "/api/app/quotes", "/api/github", "/api/cache/clear"):
        assert waited_for.match(other) is None, other


def test_a_route_that_waits_through_another_modules_helper_is_found() -> None:
    async def by_a_helper_from_elsewhere() -> object:
        return await _apply_repair(None, None, None, io_event="", noun="")  # type: ignore[arg-type]

    async def waits_for_nothing() -> object:
        return _waited_for()

    assert _takes_a_turn(by_a_helper_from_elsewhere, set())
    assert not _takes_a_turn(waits_for_nothing, set())
