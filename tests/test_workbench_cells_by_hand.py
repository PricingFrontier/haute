"""One rule says whether a cell of a quote says anything: ``haute._workbench_tables.cell_said``.

An MTA is priced against its policy, so what counts as nothing on one side counts as nothing on the
other (specs/workbench, *An MTA is its policy and what is typed on it*). While the store, the sheets
and the comparison of versions each had a rule of their own, an empty text that a pipeline had left
in an output, an input since, was something on the policy and nothing on the MTA's sheets, and the
MTA charged for it. This scan finds, in the workbench's and the quote store's code, a rule of that
kind written out again: a value compared with the empty text, or the truth taken of a text without
the spaces around it. Each place that asks it of something else than a quote's value is named below,
by the function and the words it asks it in, so one that asks it of a cell is found in a file that
rightly asks it of its settings. The list may only shrink.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator

import pytest

from tests._source_files import REPO_ROOT, source_files

pytestmark = pytest.mark.meta

_SOURCE = REPO_ROOT / "src" / "haute"
_TRIMS = frozenset({"strip", "trim_typed"})

#: By file of ``src/haute``: ``function: words`` -> what each place asks it of.
_NAMED: dict[str, dict[str, str]] = {
    "_workbench_tables.py": {"cell_said: trim_typed(value)": "a cell of a quote: the rule itself"},
    "_workbench_input.py": {"_identity: reference.strip()": "the quote's reference in a request"},
    "_workbench_visibility.py": {
        "_held: details.get('stage') in ('draft', '', None)": (
            "a new quote's stage, which its form leaves out"
        ),
        "_of_type: text != ''": "the value a condition of the form compares to",
    },
    "_quote_store/_book.py": {
        "QuoteBook.amend: reason == ''": "the reason given for an amendment",
    },
    "_quote_store/_policy_list.py": {"entry_title: value.strip()": "what a list calls a quote"},
    "_workbench_form.py": {
        "_check_column_texts: texts.label.strip()": "a column's label",
        "_check_column_texts: texts.empty_text.strip()": "a column's text when empty",
        "SchemaTable._check_cancellation_default: column.cancellation_default not in ('', False)": (
            "a column's default"
        ),
        "_check_index: column.default_value not in ('', False)": "a column's default",
        "_check_details_rules: column.default_value not in ('', False)": "a column's default",
        "_component_named: said.strip()": "a component's title",
    },
    "_workbench_export.py": {
        "_file_name_problems: file_name.strip()": "the Export's file name",
        "_sheet_problems: sheet.strip() == ''": "the Export's sheet name",
        "_block_empty_text_problems: texts.empty_text.strip()": "the Export's text when empty",
        "cells_problems: cell.empty_text.strip()": "the Export's text when empty",
        "cells_problems: cell.label_cell.strip() == ''": "where the Export puts a label",
        "export_file_name: named.strip() == ''": "the name the file is given",
        "_write_true_false: written.strip() == ''": "the Export's True/False text",
        "_write: empty_text.strip()": "the Export's text when empty",
        "cells_workbook: cell.label_cell.strip() == ''": "where the Export puts a label",
        "cells_workbook: cell.label.strip()": "a label of the Export",
        "cells_workbook: own.strip()": "a column's label",
        "_target: widget.label.strip()": "the Export's label",
    },
    "_workbench_import.py": {
        "hosted_source: environ.get(f'{stem}_TOKEN', '').strip()": "a variable of the environment",
        "_variable: value.strip()": "a variable of the environment",
        "run_import: widget.label.strip()": "the Import's label",
        "run_import: read.connection.strip()": "the Import's connection",
    },
    "_workbench_app_test.py": {"_quote_run: export.label.strip()": "an Export's label"},
    "_workbench_config.py": {"_app_settings: edit_role.strip()": "a setting of haute.toml"},
    "_workbench_params.py": {
        "_frame: str(exc).strip()": "an error's message",
        "param_file_from_bytes: pl.col(column) != ''": "a value of a params file",
    },
    "_quote_store/_environment.py": {
        "_read_sign_in: value.strip()": "a variable of the environment",
    },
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
    """Each place in *node* that asks whether a text is there: its function and the words."""
    for child in ast.iter_child_nodes(node):
        named = isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        within = (*scope, child.name) if named else scope  # type: ignore[attr-defined]
        compared = [child.left, *child.comparators] if isinstance(child, ast.Compare) else []
        asked = [child] if any(map(_is_blank, compared)) else []
        for each in [*asked, *filter(_trims, _truths(child))]:
            yield f"{'.'.join(within) or '<module>'}: {ast.unparse(each)}"
        yield from _asks(child, within)


def _places(source: str) -> set[str]:
    return {*_asks(ast.parse(source))}


def _repository() -> dict[str, str]:
    """The source of each file of the workbench and the quote store, by its name in _NAMED."""
    return {
        file.relative_to(_SOURCE).as_posix(): file.read_text(encoding="utf-8")
        for file in source_files(_SOURCE)
        if file.parent.name == "_quote_store" or "workbench" in file.name
    }


def _unnamed(path: str, source: str) -> list[str]:
    return sorted(_places(source) - {*_NAMED.get(path, {})})


def test_only_the_rule_says_whether_a_cell_says_anything() -> None:
    unnamed = {path: _unnamed(path, source) for path, source in _repository().items()}
    found = {path: places for path, places in unnamed.items() if places}
    assert not found, (
        "Whether a cell of a quote says anything is haute._workbench_tables.cell_said's to say, or "
        "holds_typed's where a box left unticked says nothing: a second rule lets an MTA charge "
        "for what one takes for nothing and the other does not. A place that asks it of something "
        f"else goes on _NAMED with what that is: {found}"
    )


def test_every_place_named_still_asks_it() -> None:
    sources = _repository()
    stale = {path: sorted({*named} - _places(sources[path])) for path, named in _NAMED.items()}
    assert not any(stale.values()), f"named, though they ask it no more: {stale}"


@pytest.mark.parametrize(
    ("path", "now", "then"),
    [
        ("_workbench_import.py", "if not cell_said(value):", 'if value is None or value == "":'),
        (
            "_workbench_import.py",
            "if not any(cell_said(value) for value in row):",
            'if all(value is None or str(value).strip() == "" for value in row):',
        ),
        (
            "_workbench_export.py",
            "and not cell_said(value):",
            'and (value is None or value.strip() == ""):',
        ),
        (
            "_workbench_export.py",
            "def _date_text(",
            'def _is_empty(value):\n    return value.strip() == ""\n\n\ndef _date_text(',
        ),
        (
            "_workbench_checks.py",
            "        return cell_said(value)",
            "        return bool(value.strip())",
        ),
        (
            "_quote_store/_amend.py",
            "return trim_typed(cell) if isinstance(cell, str) else True",
            "return trim_typed(cell) or None if isinstance(cell, str) else True",
        ),
    ],
)
def test_the_scan_finds_the_rule_put_back_in_a_file_that_asks_it_of_other_things(
    path: str, now: str, then: str
) -> None:
    source = _repository()[path]
    assert source.count(now) == 1
    assert _unnamed(path, source) == []

    assert len(_unnamed(path, source.replace(now, then))) == 1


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
    [place] = _places(source)
    assert place.startswith("held: ")


def test_the_scan_leaves_the_rule_in_use_and_a_trim_alone() -> None:
    source = (
        "def held(row, name):\n"
        "    return trim_typed(row[name]) if cell_said(row[name]) else None\n"
        "def named(value):\n"
        '    return value.strip() == "gear"\n'
    )
    assert _places(source) == set()
