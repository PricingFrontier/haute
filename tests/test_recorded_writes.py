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
from typing import Any

import pytest

from haute.schemas import SaveCapture
from tests._project import project_app

_CLIENT = Path(__file__).parents[1] / "frontend" / "src" / "api" / "client.ts"
_READS = {"GET", "HEAD", "OPTIONS"}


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


def _recorded_writes() -> set[str]:
    """The path of each write the server records with git: every one of the git panel's, and
    each that answers what it recorded."""
    found = set()
    for route in _routes(project_app().routes):
        model = route.response_model
        records = isinstance(model, type) and issubclass(model, SaveCapture)
        if not set(route.methods) <= _READS and (route.path.startswith("/api/git/") or records):
            found.add(route.path)
    return found


@pytest.mark.meta
def test_the_browser_waits_for_every_write_that_is_recorded_with_git() -> None:
    writes = _recorded_writes()

    assert {
        "/api/git/commit",
        "/api/pipeline/save",
        "/api/utility/{module}",
        "/api/project-files/content",
        "/api/workbench/form",
        "/api/assistant/changes/undo",
    } <= writes
    waited_for = _waited_for()
    assert sorted(path for path in writes if not waited_for.match(path)) == []
    for other in ("/api/pipeline/preview", "/api/app/quotes", "/api/github", "/api/cache/clear"):
        assert waited_for.match(other) is None, other
