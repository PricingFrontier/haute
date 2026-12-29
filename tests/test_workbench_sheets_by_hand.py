"""No server code reads an entry off its sheets but the rule that says what it holds.

``haute._workbench_versions`` is the one rule for what an entry of the quotes holds: a quote what
its sheets send, and an MTA or a cancellation its policy, with what is typed on it (specs/workbench,
*What an entry holds is not what its sheets send*). An MTA's sheets show part of that, so code that
read them for the whole left the rest out: an Export lost a row, and an Import asked for a value the
policy held. This scan finds, in ``src/haute`` outside that module and the one that defines them, a
use of a function that reads a request off a quote's sheets, called or passed on. A place that reads
them for what is theirs, such as whether anything is typed, is on :data:`_READ_FROM_THE_SHEETS` with
its reason; the list may only shrink.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator

import pytest

from tests._source_files import REPO_ROOT, source_files

pytestmark = pytest.mark.meta

#: What reads a request off a quote's sheets; what reads an MTA's off them and its policy, which it
#: takes as it comes: the one the MTA is priced against, each row on its line of the sheet and none
#: without a place there; and what puts a request that is kept on the sheets, which show less of it.
_READERS = frozenset(
    {"quote_request", "quote_request_rows", "sample_quote", "mta_rows", "opened_values"}
)
_DEFINED_IN = "src/haute/_workbench_tables.py"
_THE_RULE = "src/haute/_workbench_versions.py"

_ITS_DETAILS = "the entry's own details, all of them typed on its sheets or set by the app"
_FOR_THE_GRIDS = (
    "what the sheets sent, answered for the page to line the outputs up with their rows"
)

#: ``path::scope`` -> why the place reads the sheets. The scope is the enclosing functions and
#: classes.
_READ_FROM_THE_SHEETS: dict[str, str] = {
    "src/haute/_quote_store/_book.py::QuoteBook._request": _ITS_DETAILS,
    "src/haute/_quote_store/_book.py::QuoteBook.previous": _ITS_DETAILS,
    "src/haute/_quote_store/_rows.py::input_rows": (
        "the rows of a quote; and of an MTA, those of the policy its request holds, or of the one "
        "it is made of, which QuoteBook._refuse_unplaced has looked at"
    ),
    "src/haute/_quote_store/_rows.py::sheet_places": "an amendment's, which is of quotes alone",
    "src/haute/_workbench_app.py::create_app.typed_request": (
        "whether anything is typed; and " + _FOR_THE_GRIDS
    ),
    "src/haute/_workbench_app_quotes.py::quote_router.answer": _FOR_THE_GRIDS,
    "src/haute/_workbench_app_quotes.py::quote_router.save_quote": "whether anything is typed",
    "src/haute/_workbench_app_test.py::run_app_test": (
        "the app takes a test quote as its page sends one, with the version an MTA changes as "
        "it is kept; what the sheets cannot take fails the run"
    ),
    "src/haute/_workbench_export.py::_sample_passes": (
        "a sample with nothing typed, which is not priced and changes no policy"
    ),
    "src/haute/routes/workbench.py::open_test_quote.read": (
        "a test quote opened in Preview, which says what the sheets cannot take"
    ),
    "src/haute/routes/workbench_price.py::price_sample.answered": _FOR_THE_GRIDS,
}


def _reads(node: ast.AST, scope: tuple[str, ...] = ()) -> Iterator[str]:
    """The scope of each use in *node* of one of :data:`_READERS`, and of an import that renames
    one, under which the scan would miss it."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            yield from _reads(child, (*scope, child.name))
            continue
        named = (
            child.id
            if isinstance(child, ast.Name)
            else child.attr
            if isinstance(child, ast.Attribute)
            else child.name
            if isinstance(child, ast.alias) and child.asname is not None
            else None
        )
        if named in _READERS:
            yield ".".join(scope) or "<module>"
        yield from _reads(child, scope)


def _repository_reads() -> set[str]:
    return {
        f"{path}::{scope}"
        for file in source_files(REPO_ROOT / "src" / "haute")
        if (path := file.relative_to(REPO_ROOT).as_posix()) not in (_DEFINED_IN, _THE_RULE)
        for scope in _reads(ast.parse(file.read_text(encoding="utf-8")))
    }


def test_only_the_rule_reads_an_entry_off_its_sheets() -> None:
    unexplained = sorted(_repository_reads() - set(_READ_FROM_THE_SHEETS))
    assert not unexplained, (
        "An MTA holds more than its sheets send, and is priced against its policy: what an entry "
        "holds is "
        "haute._workbench_versions.entry_request's, or sample_request's in Preview. A place that "
        "reads the sheets for what is theirs goes on _READ_FROM_THE_SHEETS with its reason: "
        f"{unexplained}"
    )


def test_every_listed_place_still_reads_the_sheets() -> None:
    stale = sorted(set(_READ_FROM_THE_SHEETS) - _repository_reads())
    assert not stale, f"_READ_FROM_THE_SHEETS entries that no longer read the sheets: {stale}"


@pytest.mark.parametrize(
    ("source", "scope"),
    [
        ("def price(form, values):\n    return quote_request(form, values)", "price"),
        ("async def price(form):\n    return await run(sample_quote, form)", "price"),
        (
            "class Book:\n    def rows(self):\n        return tables.quote_request_rows(form, {})",
            "Book.rows",
        ),
        ("def route(app):\n    call(lambda book: quote_request(app.form, {}))", "route"),
        ("from haute._workbench_tables import quote_request as read", "<module>"),
    ],
)
def test_the_scan_finds_a_read_of_the_sheets(source: str, scope: str) -> None:
    assert list(_reads(ast.parse(source))) == [scope]


def test_the_scan_leaves_the_rule_and_an_import_alone() -> None:
    source = (
        "from haute._workbench_tables import quote_request\n"
        "from haute._workbench_versions import entry_request\n"
        "def price(form, values, previous):\n"
        "    return entry_request(form, values, previous)\n"
    )
    assert list(_reads(ast.parse(source))) == []
