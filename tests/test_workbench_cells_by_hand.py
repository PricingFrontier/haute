"""One rule says whether a cell of a quote says anything: ``haute._workbench_tables.cell_said``.

An MTA is priced against its policy, so what counts as nothing on one side counts as nothing on the
other (specs/workbench, *An MTA is its policy and what is typed on it*). While the store, the sheets
and the comparison of versions each had a rule of their own, an empty text that a pipeline had left
in an output, an input since, was something on the policy and nothing on the MTA's sheets, and the
MTA charged for it. This scan finds, in the workbench's and the quote store's code, a rule of that
kind written out again: a value compared with the empty text, or the truth taken of a text without
the spaces around it. One that asks it of something else than a quote's value is named below with
what that is; the lists may only shrink.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator

import pytest

from tests._source_files import REPO_ROOT, source_files

pytestmark = pytest.mark.meta

_THE_RULE = "src/haute/_workbench_tables.py::cell_said"
_TRIMS = frozenset({"strip", "trim_typed"})

#: The files whose texts are the form's, the project's or a file's own, and what they are. What they
#: do with a quote's values goes by the rule.
_OWN_TEXTS: dict[str, str] = {
    "src/haute/_workbench_form.py": "a column's label and default, a component's title",
    "src/haute/_workbench_export.py": "an Export's settings: its file's name, its labels and texts",
    "src/haute/_workbench_import.py": "an Import's settings, and a variable of the environment",
    "src/haute/_workbench_config.py": "haute.toml",
    "src/haute/_workbench_params.py": "a params file's values, and an error's message",
    "src/haute/_workbench_app_test.py": "an Export's label",
    "src/haute/_quote_store/_environment.py": "a variable of the environment",
}

#: ``path::scope`` -> what a place of any other file asks it of.
_NO_CELL: dict[str, str] = {
    "src/haute/_quote_store/_book.py::QuoteBook.amend": "the reason given for an amendment",
    "src/haute/_quote_store/_policy_list.py::entry_title": "what a list calls a quote",
    "src/haute/_workbench_input.py::_identity": "the quote's reference in a request",
    "src/haute/_workbench_visibility.py::_held": "a new quote's stage, which its form leaves out",
    "src/haute/_workbench_visibility.py::_of_type": "the value a condition of the form compares to",
}


def _is_blank(node: ast.expr) -> bool:
    if isinstance(node, ast.Tuple | ast.List | ast.Set):
        return any(_is_blank(each) for each in node.elts)
    return isinstance(node, ast.Constant) and node.value == ""


def _trims(node: ast.expr) -> bool:
    called = node.func if isinstance(node, ast.Call) else None
    named = called.attr if isinstance(called, ast.Attribute) else getattr(called, "id", None)
    return named in _TRIMS


def _truths(node: ast.AST) -> list[ast.expr]:
    """The expressions *node* takes the truth of."""
    match node:
        case ast.If(test=test) | ast.While(test=test) | ast.IfExp(test=test):
            return [test]
        case ast.BoolOp(values=values) | ast.comprehension(ifs=values):
            return values
        case ast.UnaryOp(op=ast.Not(), operand=operand):
            return [operand]
        case ast.Call(func=ast.Name(id="bool"), args=args):
            return args
        case _:
            return []


def _asks(node: ast.AST, scope: tuple[str, ...] = ()) -> Iterator[str]:
    """The scope of each place in *node* that asks whether a text is there in its own words."""
    for child in ast.iter_child_nodes(node):
        named = isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        within = (*scope, child.name) if named else scope  # type: ignore[attr-defined]
        compared = [child.left, *child.comparators] if isinstance(child, ast.Compare) else []
        if any(map(_is_blank, compared)) or any(map(_trims, _truths(child))):
            yield ".".join(within) or "<module>"
        yield from _asks(child, within)


def _repository_asks() -> set[str]:
    """Each place that asks it, a file of :data:`_OWN_TEXTS` by its name alone."""
    source = REPO_ROOT / "src" / "haute"
    return {
        path if path in _OWN_TEXTS else f"{path}::{scope}"
        for file in source_files(source)
        if file.parent.name == "_quote_store" or "workbench" in file.name
        for path in [file.relative_to(REPO_ROOT).as_posix()]
        for scope in _asks(ast.parse(file.read_text(encoding="utf-8")))
    }


def test_only_the_rule_says_whether_a_cell_says_anything() -> None:
    unexplained = sorted(_repository_asks() - {_THE_RULE, *_OWN_TEXTS, *_NO_CELL})
    assert not unexplained, (
        "Whether a cell of a quote says anything is haute._workbench_tables.cell_said's to say, or "
        "holds_typed's where a box left unticked says nothing: a second rule lets an MTA charge "
        "for what one takes for nothing and the other does not. A place that asks it of something "
        f"else goes on _NO_CELL with what that is: {unexplained}"
    )


def test_every_place_named_still_asks_it() -> None:
    stale = sorted({_THE_RULE, *_OWN_TEXTS, *_NO_CELL} - _repository_asks())
    assert not stale, f"named, though they ask it no more: {stale}"


@pytest.mark.parametrize(
    "source",
    [
        'def held(value):\n    return value is None or value == ""',
        'def held(value):\n    return value not in (None, "", False)',
        "def held(value):\n    return not value.strip()",
        "def held(value):\n    return isinstance(value, str) and trim_typed(value)",
        "def held(rows):\n    return [row for row in rows if row.strip()]",
        "def held(value):\n    return bool(tables.trim_typed(value))",
        "def held(value):\n    return 1 if value.strip() else 0",
    ],
)
def test_the_scan_finds_a_rule_written_out_again(source: str) -> None:
    assert {*_asks(ast.parse(source))} == {"held"}


def test_the_scan_leaves_the_rule_in_use_and_a_trim_alone() -> None:
    source = (
        "def held(row, name):\n"
        "    return trim_typed(row[name]) if cell_said(row[name]) else None\n"
        "def named(value):\n"
        '    return value.strip() == "gear"\n'
    )
    assert [*_asks(ast.parse(source))] == []
