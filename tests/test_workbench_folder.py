"""The workbench's form folder (specs/workbench): the form as the files of the pipeline
folder's ``workbench/``, each written by name with only what is set, read whole under the
form folder's lock with the revision of the bytes the read took, and refused, naming the file
and the place, when the folder cannot be read as a form.

The save route's staged writes, rollback and link refusals are the routes module's to test
(``tests/test_workbench_routes.py``); this module tests what the folder module renders, reads
and refuses."""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from haute import _workbench_folder
from haute._project_context import context_thread
from haute._workbench_config import WorkbenchConfig, read_workbench_config
from haute._workbench_folder import (
    FormFolderNameError,
    folder_files,
    folder_revision,
    form_folder_lock,
    read_folder,
    read_form_document,
    render_folder_file,
    sheet_name,
    unresolved_references,
)
from haute._workbench_folder_files import COMPONENT, SheetFile
from haute._workbench_form import (
    DEFAULT_REFERENCE,
    FormSpec,
    SchemaColumn,
    SchemaTable,
    WorkbenchFormError,
    blank_form,
    details_columns,
    identity_clashes,
    identity_columns,
    identity_names,
    managed_details,
    render_form,
    with_own_tables,
)
from haute._workbench_params import params_files
from haute._workbench_tables import sample_quote
from tests._source_files import source_files
from tests._workbench_helpers import FORM as FOLDER
from tests._workbench_helpers import enable, form_files, form_folder, write_files, write_form

#: The golden folder: the test project's form as the folder module writes it.
GOLDEN = Path(__file__).parent / "fixtures" / "workbench_folder"


def params_of(project: Path) -> dict[str, bytes]:
    """The params files a form's revision signs, as the project holds them."""
    return {name: path.read_bytes() for name, path in params_files(project).items()}


def column(name: str, type_: str = "str", **rest: Any) -> dict[str, Any]:
    return {"name": name, "type": type_, **rest}


def place(x: int, y: int, w: int, h: int) -> dict[str, int]:
    return {"x": x, "y": y, "w": w, "h": h}


def lines(*text: str) -> str:
    """A file's text, a line each, ending in a newline."""
    return "\n".join(text) + "\n"


# The test project: Haute's quote_details given a label, a rule and, on a column the app sets,
# a number format; a one-row input table, a many-row one with an index column, another named
# in capitals whose column gives it a row per value, and a one-row output table; two sheets,
# the second shown while a one-row condition holds, holding Collections, Tables, a Chart, a
# Heading, an Import and an Export, every kind of condition and column looks; the sheets'
# colour set; and a sample, an empty row first in each many-row table. Tables and columns are
# known by their names (READ-23); a sheet, a section and a component hold no id, as their
# files hold none, each component known by its name, the builder's, one in capitals.
QUOTE_DETAILS = {
    "name": "quote_details",
    "rows": "one",
    "inputs": [
        {"name": "quote_option", "type": "int", "number_format": "number", "decimal_places": 0},
        {"name": "insured", "type": "str", "label": "Insured name", "required": True},
    ],
}
POLICY = {
    "name": "policy",
    "rows": "one",
    "inputs": [
        column("state", options=["CA", "NY"], required=True, label="State", default_value="CA"),
        column(
            "exposure",
            "float",
            min=0.0,
            group="Cover",
            help="Sum insured",
            placeholder="e.g. 250,000",
            number_format="currency_gbp",
            decimal_places=0,
        ),
        column("renewal", "bool"),
    ],
}
LAYERS = {
    "name": "layers",
    "rows": "many",
    "inputs": [
        column("layer", "int", index="numbered"),
        column("limit", "float"),
        column("layer_name"),
    ],
}
PERILS = {
    "name": "BR_Perils",
    "rows": "many",
    "inputs": [
        column(
            "peril",
            options=["Fire", "Flood"],
            index="values",
            options_source={"file": "perils.csv", "column": "peril"},
        ),
        column("rate", "float"),
    ],
}
PRICING = {
    "name": "pricing",
    "rows": "one",
    "outputs": [
        column("premium", "float", label="Premium", number_format="currency_gbp", decimal_places=2)
    ],
}

STATE = {"table": "policy", "column": "state"}
EXPOSURE = {"table": "policy", "column": "exposure"}
PREMIUM = {"table": "pricing", "column": "premium"}
LAYER = {"table": "layers", "column": "layer"}
LIMIT = {"table": "layers", "column": "limit"}
LAYER_NAME = {"table": "layers", "column": "layer_name"}
PERIL = {"table": "BR_Perils", "column": "peril"}
RATE = {"table": "BR_Perils", "column": "rate"}

#: The test project's components by the ids the form gives them as it is read: its sheet's
#: name, its section's title and its name.
POLICY_BOXES = "br_coverages/Cover/policy"
LAYERS_GRID = "br_coverages/Cover/layers"
LIMITS_CHART = "br_coverages/Cover/limits"
PERILS_GRID = "br_coverages/Perils/Perils"
IMPORTER = "br_coverages/Perils/import_perils"
EXPORTER = "br_coverages/Perils/export"

COVER = {
    "title": "Cover",
    "height": 400,
    "widgets": [
        {
            "name": "policy",
            "type": "collection",
            **place(16, 16, 720, 120),
            "title": "Policy",
            "fields": [STATE, EXPOSURE, PREMIUM],
            "columns": 2,
            "labels": "beside",
            "spacers": [1],
            # The state's label coloured and bold while a layer has a limit: a count.
            "column_looks": [
                {
                    **STATE,
                    "header_color": "#2563EB",
                    "bold": True,
                    "show_when": {
                        "match": "all",
                        "conditions": [
                            {
                                "table": "layers",
                                "where": [{"column": "limit", "op": "filled"}],
                                "op": "at_least",
                                "count": 1,
                            }
                        ],
                    },
                }
            ],
        },
        {
            "name": "layers",
            "type": "tableInput",
            **place(16, 152, 720, 200),
            "title": "Layers",
            "fields": [LAYER, LIMIT, LAYER_NAME],
            "rows": 5,
            # Shown while any layer's limit is above 0: a condition on rows.
            "show_when": {
                "match": "any",
                "conditions": [
                    {
                        "table": "layers",
                        "rows": "any",
                        "where": [{"column": "limit", "op": "above", "values": ["0"]}],
                    }
                ],
            },
            "column_looks": [{**LIMIT, "width": 120}],
        },
        {
            "name": "limits",
            "type": "chart",
            **place(760, 16, 480, 280),
            "title": "Limits",
            "fields": [LIMIT],
            "category": LAYER_NAME,
            "chart_type": "line",
        },
    ],
}
PERILS_SECTION = {
    "title": "Perils",
    "height": 240,
    # Shown while at least one of a group holds: a one-row condition, or a total.
    "show_when": {
        "match": 1,
        "conditions": [
            {
                "match": "any",
                "conditions": [
                    {**STATE, "op": "one_of", "values": ["CA", "NY"]},
                    {
                        "table": "BR_Perils",
                        "total": "sum",
                        "column": "rate",
                        "where": [],
                        "op": "below",
                        "value": "10",
                    },
                ],
            }
        ],
    },
    "widgets": [
        {
            "name": "equipment",
            "type": "heading",
            **place(16, 8, 480, 40),
            # Typed outside ASCII.
            "text": "Équipement",
            "description": "By peril",
            "size": "large",
        },
        {
            # Named in capitals: its file is named by its name in lower case.
            "name": "Perils",
            "type": "tableInput",
            **place(16, 56, 720, 160),
            "title": "Perils",
            "fields": [PERIL, RATE],
        },
        {
            "name": "import_perils",
            "type": "import",
            **place(760, 56, 160, 32),
            "label": "Import perils",
            "source": {
                "format": "sql",
                "connection": "rating_db",
                "query": "select * from perils where state = :state",
                "parameters": [{"name": "state", **STATE}],
            },
            "table": "BR_Perils",
            "mode": "update",
            "column_names": [{"column": "rate", "name": "Rate %"}],
        },
        {
            "name": "export",
            "type": "export",
            **place(760, 104, 160, 32),
            "label": "Export",
            "target": {
                "format": "excel",
                "file_name": "{quote_reference}",
                "headers": "labels",
                "values": "formatted",
            },
            "tables": ["layers", "pricing"],
        },
    ],
}
FORM: dict[str, Any] = {
    "version": 1,
    "name": "Contractors' equipment",
    "theme": {"sheet_color": "#1E293B"},
    "cover_ends": "start_of_day",
    "amend_days": 14,
    "schema": {"tables": [QUOTE_DETAILS, POLICY, LAYERS, PERILS, PRICING]},
    "pages": [
        {"title": "BR Coverages", "width": 1280, "sections": [COVER, PERILS_SECTION]},
        {
            "title": "Quote & Summary!",
            "width": 960,
            "show_when": {
                "match": "all",
                "conditions": [{**STATE, "op": "equals", "values": ["NY"]}],
            },
            "sections": [
                {
                    "title": "Summary",
                    "height": 160,
                    "widgets": [
                        {
                            "name": "summary",
                            "type": "collection",
                            **place(16, 16, 400, 96),
                            "fields": [PREMIUM],
                        }
                    ],
                }
            ],
        },
    ],
    "sample": {
        "policy": [{"state": "NY", "exposure": "250,000", "renewal": True}],
        # Each typed in another order than the table's columns.
        "layers": [{}, {"layer_name": "Primary", "limit": "1000000"}],
        "BR_Perils": [{}, {"rate": "2.5"}],
    },
}

#: Every file of the test project's folder.
FORM_FILES = [
    "components/equipment.json",
    "components/export.json",
    "components/import_perils.json",
    "components/layers.json",
    "components/limits.json",
    "components/perils.json",
    "components/policy.json",
    "components/summary.json",
    "form.json",
    "sample/br_perils.json",
    "sample/layers.json",
    "sample/policy.json",
    "schema/br_perils.json",
    "schema/layers.json",
    "schema/policy.json",
    "schema/pricing.json",
    "schema/quote_details.json",
    "schema/transaction_details.json",
    "sheets/br_coverages.json",
    "sheets/quote_summary.json",
]


# A form whose every setting is at its default: a table and a column given only what says
# what they are, and a component of each kind given nothing else but the settings that have
# no default. Its sheet, section and components hold the ids the editor gives them, and each
# component the name the editor gives one added: its kind and the first free number.
MINIMAL: dict[str, Any] = {
    "name": "m",
    "schema": {
        "tables": [
            {"name": "a", "inputs": [{"name": "x"}]},
            {"name": "b", "outputs": [{"name": "y"}]},
        ]
    },
    "pages": [
        {
            "id": "sheet_m001",
            "title": "Sheet 1",
            "width": 1280,
            "sections": [
                {
                    "id": "section_m001",
                    "title": "Section 1",
                    "height": 560,
                    "widgets": [
                        {
                            "id": "table_m001",
                            "name": "table_1",
                            "type": "tableInput",
                            **place(0, 0, 100, 100),
                        },
                        {
                            "id": "collection_m001",
                            "name": "collection_1",
                            "type": "collection",
                            **place(100, 0, 100, 100),
                        },
                        {
                            "id": "chart_m001",
                            "name": "chart_1",
                            "type": "chart",
                            **place(200, 0, 100, 100),
                        },
                        {
                            "id": "heading_m001",
                            "name": "heading_1",
                            "type": "heading",
                            **place(300, 0, 100, 100),
                        },
                        {
                            "id": "import_m001",
                            "name": "import_1",
                            "type": "import",
                            **place(0, 100, 100, 40),
                            "label": "",
                            "source": {"format": "csv", "delimiter": "auto"},
                            "table": None,
                            "mode": "replace",
                            "column_names": [],
                        },
                        {
                            "id": "export_m001",
                            "name": "export_1",
                            "type": "export",
                            **place(100, 100, 100, 40),
                            "label": "",
                            "target": {
                                "format": "excel",
                                "file_name": "",
                                "headers": "names",
                                "values": "raw",
                            },
                            "tables": [],
                        },
                    ],
                }
            ],
        }
    ],
}

#: The minimal form's files, as the folder format says to write them: no id anywhere, each
#: component placed by its name in its sheet's file and its settings in a file of its own.
MINIMAL_FILES = {
    "form.json": lines(
        "{",
        '  "version": 3,',
        '  "name": "m",',
        '  "schema": [',
        '    "quote_details",',
        '    "transaction_details",',
        '    "a",',
        '    "b"',
        "  ],",
        '  "sheets": [',
        '    "sheet_1"',
        "  ]",
        "}",
    ),
    "schema/quote_details.json": lines("{", '  "columns": []', "}"),
    "schema/transaction_details.json": "{}\n",
    "schema/a.json": lines(
        "{",
        '  "rows": "one",',
        '  "inputs": [',
        '    {"name": "x", "type": "str"}',
        "  ]",
        "}",
    ),
    "schema/b.json": lines(
        "{",
        '  "rows": "one",',
        '  "outputs": [',
        '    {"name": "y", "type": "str"}',
        "  ]",
        "}",
    ),
    "sheets/sheet_1.json": lines(
        "{",
        '  "title": "Sheet 1",',
        '  "width": 1280,',
        '  "sections": [',
        "    {",
        '      "title": "Section 1",',
        '      "height": 560,',
        '      "components": [',
        '        {"component": "table_1", "x": 0, "y": 0, "w": 100, "h": 100},',
        '        {"component": "collection_1", "x": 100, "y": 0, "w": 100, "h": 100},',
        '        {"component": "chart_1", "x": 200, "y": 0, "w": 100, "h": 100},',
        '        {"component": "heading_1", "x": 300, "y": 0, "w": 100, "h": 100},',
        '        {"component": "import_1", "x": 0, "y": 100, "w": 100, "h": 40},',
        '        {"component": "export_1", "x": 100, "y": 100, "w": 100, "h": 40}',
        "      ]",
        "    }",
        "  ]",
        "}",
    ),
    "components/table_1.json": lines("{", '  "type": "table"', "}"),
    "components/collection_1.json": lines("{", '  "type": "collection"', "}"),
    "components/chart_1.json": lines("{", '  "type": "chart"', "}"),
    "components/heading_1.json": lines("{", '  "type": "heading"', "}"),
    "components/import_1.json": lines(
        "{",
        '  "type": "import",',
        '  "label": "",',
        '  "source": {',
        '    "format": "csv",',
        '    "delimiter": "auto"',
        "  },",
        '  "table": null,',
        '  "mode": "replace",',
        '  "column_names": []',
        "}",
    ),
    "components/export_1.json": lines(
        "{",
        '  "type": "export",',
        '  "label": "",',
        '  "target": {',
        '    "file_name": "",',
        '    "headers": "names",',
        '    "values": "raw",',
        '    "format": "excel"',
        "  },",
        '  "tables": []',
        "}",
    ),
}


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    """A project whose workbench is enabled, its pipeline in ``rating/``, so its form folder
    is ``rating/workbench``, which nothing has written yet."""
    return folder_project(tmp_path / "p")


def folder_project(root: Path) -> Path:
    """Enable a project with the params source the golden form's values index reads."""
    enable(root)
    # The perils' index of values reads its values from its params file.
    params = root / "rating" / "files" / "params"
    params.mkdir(parents=True, exist_ok=True)
    (params / "perils.csv").write_bytes(b"peril\nFire\nFlood\n")
    return root


def config(project: Path) -> WorkbenchConfig:
    return read_workbench_config(project)


def spec_of(form: dict[str, Any]) -> FormSpec:
    """*form* as the editor holds it: checked, Haute's quote_details and the quote's identity
    in it, each sheet, section and component given its id."""
    return with_own_tables(FormSpec.model_validate(form))


def files_of(form: dict[str, Any] | FormSpec, project: Path) -> dict[str, bytes]:
    return form_files(form, form_folder(project))


def on_disk(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in source_files(folder, suffix=None)
    }


def put(folder: Path, files: dict[str, bytes]) -> None:
    """*folder* holding exactly *files*, as a save leaves it."""
    shutil.rmtree(folder, ignore_errors=True)
    write_files(folder, files)


def changes(before: dict[str, bytes], after: dict[str, bytes]) -> tuple[list[str], list[str]]:
    """The files a save from *before* to *after* writes, and those it deletes."""
    written = sorted(path for path, data in after.items() if before.get(path) != data)
    deleted = sorted(path for path in before if path not in after)
    return written, deleted


def text(files: dict[str, bytes], path: str) -> str:
    return files[path].decode("utf-8")


def replace_in(path: Path, old: str, new: str) -> None:
    """A hand edit of *path*: *old*, which it holds once, made *new*."""
    content = path.read_bytes().decode("utf-8")
    assert content.count(old) == 1, f"{path.name} holds {old!r} {content.count(old)} times"
    path.write_bytes(content.replace(old, new).encode("utf-8"))


def grow(path: Path) -> None:
    """A writer that takes no lock adds a byte to *path*, a space after its JSON."""
    path.write_bytes(path.read_bytes() + b" ")


def refusal(project: Path) -> WorkbenchFormError:
    with pytest.raises(WorkbenchFormError) as caught:
        read_form_document(config(project))
    return caught.value


def table_of(form: dict[str, Any], table: str) -> dict[str, Any]:
    return next(item for item in form["schema"]["tables"] if item["name"] == table)


def column_of(form: dict[str, Any], table: str, name: str) -> dict[str, Any]:
    held = table_of(form, table)
    return next(
        item for item in [*held.get("inputs", []), *held.get("outputs", [])] if item["name"] == name
    )


def widget_of(form: dict[str, Any], widget_id: str) -> dict[str, Any]:
    """*form*'s component of *widget_id*: the id the form gives it as it is read, its sheet's
    name, its section's title and its name."""
    return next(
        widget
        for page in form["pages"]
        for section in page["sections"]
        for widget in section["widgets"]
        if f"{sheet_name(page['title'])}/{section['title']}/{widget['name']}" == widget_id
    )


def component(spec: FormSpec, component_id: str) -> Any:
    return next(
        widget
        for page in spec.pages
        for section in page.sections
        for widget in section.widgets
        if widget.id == component_id
    )


def ref(thing: Any) -> tuple[str, str]:
    return thing.table, thing.column


def _held(value: Any) -> Iterator[dict[str, Any]]:
    """Every object *value* holds, itself included."""
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _held(item)
    elif isinstance(value, list):
        for item in value:
            yield from _held(item)


def renamed(form: dict[str, Any], table: str, name: str, column: str = "") -> dict[str, Any]:
    """*form* with a table, or a column of it, renamed as the editor renames it (READ-23): the
    name changes, and so does every use of the old one in the sheets and the sample's keys."""
    form = copy.deepcopy(form)
    if column:
        column_of(form, table, column)["name"] = name
    else:
        table_of(form, table)["name"] = name
    for held in _held(form["pages"]):
        if not column:
            if held.get("table") == table:
                held["table"] = name
            # An Export names its tables in a list.
            if isinstance(held.get("tables"), list):
                held["tables"] = [name if item == table else item for item in held["tables"]]
            continue
        if held.get("table") != table:
            continue
        if held.get("column") == column:
            held["column"] = name
        # A list's tests and an Import's column names name a column of their table bare, as
        # a test against another field of the list does.
        for bare in [*held.get("where", []), *held.get("column_names", [])]:
            if bare.get("column") == column:
                bare["column"] = name
            if bare.get("field") == column:
                bare["field"] = name
    rows = form.get("sample", {})
    if table not in rows:
        return form
    if not column:
        rows[name] = rows.pop(table)
    else:
        rows[table] = [
            {name if key == column else key: value for key, value in row.items()}
            for row in rows.get(table, [])
        ]
    return form


def set_at(data: Any, path: tuple[Any, ...], value: Any) -> None:
    for key in path[:-1]:
        data = data[key]
    data[path[-1]] = value


# -- Writing -----------------------------------------------------------------------------


def test_a_form_round_trips_through_its_folder_with_the_folder_s_revision(project: Path) -> None:
    files = write_form(project, FORM)

    document = read_form_document(config(project))

    assert document.spec.model_dump(mode="json") == spec_of(FORM).model_dump(mode="json")
    assert document.spec == spec_of(FORM)
    assert document.revision == folder_revision(files, params_of(project))
    assert document.repairs == ()
    # Saved again as it was read, it is the same files.
    assert form_files(document.spec, form_folder(project)) == files


def test_a_text_box_round_trips_its_one_column_through_its_file(project: Path) -> None:
    form = copy.deepcopy(FORM)
    policy = next(held for held in form["schema"]["tables"] if held["name"] == "policy")
    policy["inputs"].append(column("notes"))
    form["pages"][0]["sections"][0]["widgets"].append(
        {
            "name": "notes_box",
            "type": "textBox",
            **place(0, 0, 160, 72),
            "fields": [{"table": "policy", "column": "notes"}],
            "show_when": {"match": "all", "conditions": []},
        }
    )

    files = write_form(project, form)

    assert json.loads(files["components/notes_box.json"]) == {
        "type": "textBox",
        "fields": ["policy.notes"],
    }
    document = read_form_document(config(project))
    assert document.spec == spec_of(form)
    assert form_files(document.spec, form_folder(project)) == files


def test_the_blank_form_round_trips_through_its_folder(project: Path) -> None:
    spec = blank_form("motor")

    files = write_form(project, spec)

    # One sheet holding one empty section and Haute's own tables alone: no component and no
    # sample.
    assert sorted(files) == [
        "form.json",
        "schema/quote_details.json",
        "schema/transaction_details.json",
        "sheets/sheet_1.json",
    ]
    read = read_form_document(config(project)).spec
    # The files hold no id: read, the sheet takes its file's name and the section its title
    # on it (READ-24), the ids the editor gave them gone; the rest is the blank form.
    assert render_form(read) == render_form(spec)
    assert (read.pages[0].id, read.pages[0].sections[0].id) == ("sheet_1", "sheet_1/Section 1")


def test_the_folder_holds_an_index_and_a_file_per_table_sheet_component_and_sample_with_rows(
    project: Path,
) -> None:
    files = files_of(FORM, project)

    # quote_details' sample holds no rows and an output table has no sample, so neither has a
    # file; a table's files are its name in lower case, a sheet's its title made a name and a
    # component's its name in lower case (Perils' is perils.json).
    assert sorted(files) == FORM_FILES
    index = json.loads(files["form.json"])
    # The index keeps the tables' names as spelt, Haute's own first, and the sheets in their
    # tabs' order.
    assert index == {
        "version": 3,
        "name": "Contractors' equipment",
        "theme": {"sheet_color": "#1E293B"},
        "cover_ends": "start_of_day",
        "amend_days": 14,
        "schema": [
            "quote_details",
            "transaction_details",
            "policy",
            "layers",
            "BR_Perils",
            "pricing",
        ],
        "sheets": ["br_coverages", "quote_summary"],
    }
    assert list(index) == [
        "version",
        "name",
        "theme",
        "cover_ends",
        "amend_days",
        "schema",
        "sheets",
    ]
    # A table whose sample holds no rows at all has no file.
    emptied = copy.deepcopy(FORM)
    emptied["sample"]["layers"] = []
    assert sorted(files_of(emptied, project)) == [
        path for path in FORM_FILES if path != "sample/layers.json"
    ]


def test_a_file_holds_the_keys_that_say_what_a_thing_is_and_what_is_set_and_nothing_else(
    project: Path,
) -> None:
    files = files_of(MINIMAL, project)

    # Every setting at its default is left out; the keys that say what a thing is are written
    # at their defaults too (one row, a column of text, a sheet's width, a
    # section's height, a component's type and every placement number down to 0), and so is a
    # setting with no default (an Import's label, source, table and column names, an Export's
    # label, target and tables), empty or null as it is.
    assert {path: data.decode("utf-8") for path, data in files.items()} == MINIMAL_FILES


def test_the_keys_that_say_what_a_thing_is_are_written_at_their_default_value_too(
    project: Path,
) -> None:
    files = files_of(FORM, project)

    # FormSpec's own defaults, which a file written by hand could leave out but may not.
    assert SchemaTable.model_fields["rows"].default == "one"
    assert SchemaColumn.model_fields["type"].default == "str"
    policy = json.loads(files["schema/policy.json"])
    assert (policy["rows"], policy["inputs"][0]["type"]) == ("one", "str")
    # The index's version is the folder format's, not the form document's.
    assert FormSpec.model_fields["version"].default == 1
    assert json.loads(files["form.json"])["version"] == 3


#: A schema of each kind of table, as the editor holds it: inputs alone, outputs alone with
#: its index renamed band first among them, typed, the pricing giving it (as a table whose
#: last typed input moved to its outputs is left), both blocks keyed by an index renamed
#: item_number, and a table of neither.
BLOCKS = {
    "name": "b",
    "schema": {
        "tables": [
            {"name": "drivers", "inputs": [column("age", "int")]},
            {
                "name": "bands",
                "rows": "many",
                "outputs": [
                    column("band", index="typed"),
                    column("rate", "float", label="Rate"),
                ],
            },
            {
                "name": "equipment",
                "rows": "many",
                "inputs": [
                    column("item_number", "int", index="numbered"),
                    column("value", "float"),
                ],
                "outputs": [column("premium", "float", required=True)],
            },
            {"name": "empty"},
        ]
    },
    "pages": MINIMAL["pages"],
}


def test_a_table_of_each_kind_round_trips_its_blocks_through_its_file(project: Path) -> None:
    files = write_form(project, BLOCKS)

    # Each file holds its rows and the blocks it has, the identity in neither, an empty
    # block left out.
    assert text(files, "schema/drivers.json") == lines(
        "{", '  "rows": "one",', '  "inputs": [', '    {"name": "age", "type": "int"}', "  ]", "}"
    )
    assert text(files, "schema/bands.json") == lines(
        "{",
        '  "rows": "many",',
        '  "outputs": [',
        '    {"name": "band", "type": "str", "index": "typed"},',
        '    {"name": "rate", "type": "float", "label": "Rate"}',
        "  ]",
        "}",
    )
    assert text(files, "schema/equipment.json") == lines(
        "{",
        '  "rows": "many",',
        '  "inputs": [',
        '    {"name": "item_number", "type": "int", "index": "numbered"},',
        '    {"name": "value", "type": "float"}',
        "  ],",
        '  "outputs": [',
        '    {"name": "premium", "type": "float", "required": true}',
        "  ]",
        "}",
    )
    assert text(files, "schema/empty.json") == lines("{", '  "rows": "one"', "}")

    # Read, each is as the editor held it, the identity at its first block's head: a file of
    # neither block is a table of inputs holding the identity alone.
    spec = read_form_document(config(project)).spec
    assert spec.data_schema == spec_of(BLOCKS).data_schema
    held = {table.name: table for table in spec.data_schema.tables}
    assert [c.name for c in held["bands"].outputs] == [
        "quote_reference",
        "quote_option",
        "band",
        "rate",
    ]
    assert [c.name for c in held["equipment"].inputs[:2]] == ["quote_reference", "quote_option"]
    assert [c.name for c in held["equipment"].outputs] == ["premium"]
    assert [c.name for c in held["empty"].inputs] == ["quote_reference", "quote_option"]
    assert held["empty"].outputs == []
    # Saved again unchanged, it writes the same files.
    assert form_files(spec, form_folder(project)) == files


def test_a_column_moved_between_blocks_rewrites_its_tables_file_alone(project: Path) -> None:
    before = write_form(project, BLOCKS)
    # Its last output moved to its inputs: the outputs block, now empty, is left out.
    moved = copy.deepcopy(BLOCKS)
    equipment = table_of(moved, "equipment")
    equipment["inputs"].append(equipment["outputs"].pop())

    after = files_of(moved, project)

    assert changes(before, after) == (["schema/equipment.json"], [])
    written = json.loads(after["schema/equipment.json"])
    assert [c["name"] for c in written["inputs"]] == ["item_number", "value", "premium"]
    assert "outputs" not in written


def test_each_file_is_utf8_json_with_lf_line_ends_two_space_indents_and_one_item_a_line(
    project: Path,
) -> None:
    files = files_of(FORM, project)

    for path, data in files.items():
        assert data.endswith(b"\n"), path
        assert not data.endswith(b"\n\n"), path
        assert b"\r" not in data, path
        content = data.decode("utf-8")
        json.loads(content)
        for line in content.splitlines():
            assert (len(line) - len(line.lstrip(" "))) % 2 == 0, (path, line)
    # Text as typed, outside ASCII too.
    heading = text(files, "components/equipment.json")
    assert '"text": "Équipement"'.encode() in files["components/equipment.json"]
    assert "\\u00c9" not in heading
    # A schema file's column on one line (READ-10), lists of text in it too.
    assert (
        '\n    {"name": "state", "type": "str", "label": "State", "required": true, '
        '"options": ["CA", "NY"], "default_value": "CA"},\n'
    ) in text(files, "schema/policy.json")
    # A show-when condition on one line wherever its rule sits, a group of them too, the lists
    # in it with it: a section's in its sheet's file, a component's and a field's in the
    # component's.
    sheet = text(files, "sheets/br_coverages.json")
    assert (
        '\n          {"match": "any", "conditions": [{"column": "policy.state", "op": "one_of", '
        '"values": ["CA", "NY"]}, {"table": "BR_Perils", "total": "sum", '
    ) in sheet
    assert (
        '\n      {"table": "layers", "rows": "any", "where": [{"column": "limit", "op": "above", '
        '"values": ["0"]}]}\n'
    ) in text(files, "components/layers.json")
    policy = text(files, "components/policy.json")
    assert (
        '\n          {"table": "layers", "where": [{"column": "limit", "op": "filled"}], '
        '"op": "at_least", "count": 1}\n'
    ) in policy
    # Every field a line of its own, a gap a null in its place and a field with a look of its
    # own an object there (READ-31).
    assert '"fields": [\n    {\n      "field": "policy.state",\n' in policy
    assert '\n    null,\n    "policy.exposure",\n    "pricing.premium"\n  ],' in policy
    # A component placed on one line, by its name, in its section's order.
    assert (
        '      "components": [\n'
        '        {"component": "policy", "x": 16, "y": 16, "w": 720, "h": 120},\n'
        '        {"component": "layers", "x": 16, "y": 152, "w": 720, "h": 200},\n'
        '        {"component": "limits", "x": 760, "y": 16, "w": 480, "h": 280}\n'
        "      ]\n"
    ) in sheet


def test_the_identity_columns_and_quote_details_structure_are_never_written(
    project: Path,
) -> None:
    files = write_form(project, FORM)

    for path in (
        "schema/policy.json",
        "schema/layers.json",
        "schema/br_perils.json",
        "schema/pricing.json",
    ):
        table = json.loads(files[path])
        written = [*table.get("inputs", []), *table.get("outputs", [])]
        assert written, path
        assert not {item["name"] for item in written} & identity_names(DEFAULT_REFERENCE), path
    # quote_details' file holds only what the project gives its columns, by name, in Haute's
    # order: never its rows, blocks, or a column's type.
    assert json.loads(files["schema/quote_details.json"]) == {
        "columns": [
            {"name": "quote_option", "number_format": "number", "decimal_places": 0},
            {"name": "insured", "label": "Insured name", "required": True},
        ]
    }
    # Read, the form holds them all, as Haute gives them: at the head of a table's first
    # block, its outputs for a table of outputs alone.
    spec = read_form_document(config(project)).spec
    details, policy = spec.data_schema.tables[:2]
    pricing = spec.data_schema.tables[-1]
    identity = list(identity_columns(DEFAULT_REFERENCE))
    assert [(item.name, item.type) for item in details.inputs] == list(details_columns())
    assert [(item.name, item.type) for item in policy.inputs[:2]] == identity
    assert pricing.inputs == []
    assert [(item.name, item.type) for item in pricing.outputs[:2]] == identity


@pytest.mark.parametrize("rule", [{"type": "int", "digits": 8}, {"alphanumeric": True}])
def test_reference_format_round_trips_once_for_all_tables(
    project: Path, rule: dict[str, Any]
) -> None:
    form = copy.deepcopy(FORM)
    form["schema"]["reference_format"] = rule
    files = write_form(project, form)
    assert json.loads(files["schema/quote_details.json"])["reference_format"] == rule
    spec = read_form_document(config(project)).spec
    assert spec.data_schema.reference_format.model_dump(exclude_defaults=True) == rule
    assert {table.columns[0].type for table in spec.data_schema.tables} == {rule.get("type", "str")}


def test_a_managed_quote_details_column_keeps_its_number_format(project: Path) -> None:
    # quote_option is the underwriter app's to set, and takes no rule; how it shows is the
    # project's.
    assert "quote_option" in managed_details(DEFAULT_REFERENCE)
    write_form(project, FORM)

    spec = read_form_document(config(project)).spec

    option = next(
        item for item in spec.data_schema.tables[0].columns if item.name == "quote_option"
    )
    assert (option.number_format, option.decimal_places) == ("number", 0)


def test_an_output_column_s_file_holds_no_rule_but_required(project: Path) -> None:
    files = files_of(FORM, project)

    rules = {"min", "max", "options", "options_source"}
    for written in json.loads(files["schema/pricing.json"])["outputs"]:
        assert not set(written) & (rules | {"default_value", "index"})
    # A form whose output column holds a rule is one the folder cannot hold: refused naming
    # the column and the rule, rather than the rule dropped.
    ruled = copy.deepcopy(FORM)
    column_of(ruled, "pricing", "premium").update(required=True, min=0.0)
    with pytest.raises(FormFolderNameError) as caught:
        files_of(ruled, project)
    assert len(caught.value.problems) == 1
    assert "pricing.premium" in caught.value.problems[0]
    assert "min" in caught.value.problems[0]
    # Required is what marking a quote final checks, in an output column as in an input: it
    # is written and read back.
    required = copy.deepcopy(FORM)
    column_of(required, "pricing", "premium").update(required=True)
    write_form(project, required)
    spec = read_form_document(config(project)).spec
    pricing = next(table for table in spec.data_schema.tables if table.name == "pricing")
    assert next(column for column in pricing.columns if column.name == "premium").required


def test_a_validation_and_its_message_are_written_to_its_output_columns_file_and_read_back(
    project: Path,
) -> None:
    checked = copy.deepcopy(FORM)
    table_of(checked, "pricing")["outputs"].append(
        column(
            "premium_ok",
            "bool",
            validation=True,
            validation_message="The premium is below the minimum",
        )
    )

    written = json.loads(files_of(checked, project)["schema/pricing.json"])
    assert written["outputs"][-1] == {
        "name": "premium_ok",
        "type": "bool",
        "validation": True,
        "validation_message": "The premium is below the minimum",
    }
    write_form(project, checked)
    spec = read_form_document(config(project)).spec
    pricing = next(table for table in spec.data_schema.tables if table.name == "pricing")
    held = next(column for column in pricing.columns if column.name == "premium_ok")
    assert (held.validation, held.validation_message) == (
        True,
        "The premium is below the minimum",
    )


def test_files_name_tables_and_columns_by_name(project: Path) -> None:
    files = files_of(FORM, project)

    sheet = json.loads(files["sheets/br_coverages.json"])
    collection, table, chart, importer, exporter = (
        json.loads(files[f"components/{name}.json"])
        for name in ("policy", "layers", "limits", "import_perils", "export")
    )
    # A column as table.column in a field, a field with a look of its own, a Chart's
    # category, a one-row condition and a query parameter.
    assert collection["fields"][0]["field"] == "policy.state"
    assert collection["fields"][1:] == [None, "policy.exposure", "pricing.premium"]
    assert chart["category"] == "layers.layer_name"
    assert table["fields"] == [
        "layers.layer",
        {"field": "layers.limit", "width": 120},
        "layers.layer_name",
    ]
    assert sheet["sections"][1]["show_when"]["conditions"][0]["conditions"][0] == {
        "column": "policy.state",
        "op": "one_of",
        "values": ["CA", "NY"],
    }
    assert importer["source"]["parameters"] == [{"name": "state", "column": "policy.state"}]
    # Its bare name where its table is said: a rows condition's, a count's and a total's
    # tests and a total's column, and an Import's column names.
    assert table["show_when"]["conditions"][0] == {
        "table": "layers",
        "rows": "any",
        "where": [{"column": "limit", "op": "above", "values": ["0"]}],
    }
    assert collection["fields"][0]["show_when"]["conditions"][0] == {
        "table": "layers",
        "where": [{"column": "limit", "op": "filled"}],
        "op": "at_least",
        "count": 1,
    }
    assert sheet["sections"][1]["show_when"]["conditions"][0]["conditions"][1] == {
        "table": "BR_Perils",
        "total": "sum",
        "column": "rate",
        "where": [],
        "op": "below",
        "value": "10",
    }
    assert (importer["table"], importer["column_names"]) == (
        "BR_Perils",
        [{"column": "rate", "name": "Rate %"}],
    )
    # An Export names its tables by name.
    assert exporter["tables"] == ["layers", "pricing"]
    # No id is written anywhere: neither a table's nor a column's (READ-23), nor a sheet's, a
    # section's or a component's (READ-24).
    for path, data in files.items():
        assert b'"id"' not in data, path


def test_a_sheet_places_its_components_by_name_and_a_component_s_file_holds_neither(
    project: Path,
) -> None:
    files = files_of(FORM, project)

    # Each section's components by their names, as spelt, where each sits, in the order they
    # are drawn; nothing else of theirs is in the sheet's file.
    sheet = json.loads(files["sheets/br_coverages.json"])
    assert [
        [placed["component"] for placed in section["components"]] for section in sheet["sections"]
    ] == [["policy", "layers", "limits"], ["equipment", "Perils", "import_perils", "export"]]
    for section in sheet["sections"]:
        for placed in section["components"]:
            assert list(placed) == ["component", "x", "y", "w", "h"], placed
    assert sheet["sections"][1]["components"][1] == {
        "component": "Perils",
        **place(16, 56, 720, 160),
    }
    # A component's file holds its kind and its settings, first its kind: neither its name,
    # which is its file's, nor its place, which is its sheet's.
    for path in (path for path in files if path.startswith("components/")):
        written = json.loads(files[path])
        assert next(iter(written)) == "type", path
        assert not set(written) & {"name", "number", "x", "y", "w", "h"}, path
    assert json.loads(files["components/perils.json"]) == {
        "type": "table",
        "title": "Perils",
        "fields": ["BR_Perils.peril", "BR_Perils.rate"],
    }


# -- The revision ------------------------------------------------------------------------


def test_the_same_files_read_as_the_same_revision(project: Path) -> None:
    files = write_form(project, FORM)
    revision = read_form_document(config(project)).revision

    write_files(form_folder(project), files)

    # A save that writes the same files has the same revision, which is the files' own.
    assert (
        read_form_document(config(project)).revision
        == revision
        == folder_revision(files, params_of(project))
    )
    assert read_folder(config(project)).revision == revision
    assert read_folder(config(project)).files == files


def _hand_edit(folder: Path) -> None:
    replace_in(
        folder / "schema/layers.json",
        '{"name": "limit", "type": "float"}',
        '{"name": "limit", "type": "float", "label": "Limit"}',
    )


def _whitespace(folder: Path) -> None:
    replace_in(folder / "form.json", '"version": 3,', '"version":  3,')


def _added_file(folder: Path) -> None:
    write_files(folder, {"sample/quote_details.json": b'[\n  {\n    "insured": "Acme"\n  }\n]\n'})


def _deleted_file(folder: Path) -> None:
    (folder / "sample" / "policy.json").unlink()


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(_hand_edit, id="a hand edit"),
        pytest.param(_whitespace, id="a whitespace change"),
        pytest.param(_added_file, id="an added file"),
        pytest.param(_deleted_file, id="a deleted file"),
    ],
)
def test_a_changed_added_or_deleted_file_reads_as_another_revision(
    project: Path, change: Callable[[Path], None]
) -> None:
    files = write_form(project, FORM)
    folder = form_folder(project)

    change(folder)

    document = read_form_document(config(project))
    assert document.revision != folder_revision(files, params_of(project))
    # The revision is the hash of every file's path and bytes as the read took them.
    assert document.revision == folder_revision(on_disk(folder), params_of(project))


def test_a_whitespace_change_reads_as_the_same_form_at_another_revision(project: Path) -> None:
    files = write_form(project, FORM)

    _whitespace(form_folder(project))

    document = read_form_document(config(project))
    assert document.spec == spec_of(FORM)
    assert document.revision != folder_revision(files, params_of(project))


def test_a_file_the_index_does_not_name_counts_in_the_revision(project: Path) -> None:
    files = write_form(project, FORM)
    folder = form_folder(project)

    write_files(folder, {"notes.md": b"Rates from the 2026 filing.\n"})

    assert read_folder(config(project)).revision == folder_revision(
        on_disk(folder), params_of(project)
    )
    assert read_folder(config(project)).revision != folder_revision(files, params_of(project))


def test_the_revision_hashes_each_file_s_path_and_bytes_in_any_order() -> None:
    files = {"form.json": b"{}\n", "schema/a.json": b"[]\n"}

    assert folder_revision(files, {}) == folder_revision(dict(reversed(list(files.items()))), {})
    assert folder_revision(files, {}) != folder_revision(
        {"form.json": b"{}\n", "schema/b.json": b"[]\n"}, {}
    )
    assert folder_revision(files, {}) != folder_revision(
        {"form.json": b"{} \n", "schema/a.json": b"[]\n"}, {}
    )
    assert folder_revision(files, {}) != folder_revision({"form.json": b"{}\n"}, {})


# -- What a save writes ------------------------------------------------------------------


def test_a_label_a_component_s_title_and_a_move_each_write_the_one_file_that_holds_it(
    project: Path,
) -> None:
    before = files_of(FORM, project)
    sheet = "sheets/br_coverages.json"

    relabelled = copy.deepcopy(FORM)
    column_of(relabelled, "layers", "limit")["label"] = "Limit"
    retitled = copy.deepcopy(FORM)
    widget_of(retitled, LIMITS_CHART)["title"] = "Limits by layer"
    moved = copy.deepcopy(FORM)
    widget_of(moved, LIMITS_CHART).update(x=744, y=24)
    widget_of(moved, POLICY_BOXES).update(h=128)

    # A column's label is its table's file's; what a component shows and how it looks, its
    # own file's; where it sits and how big it is, its sheet's.
    assert changes(before, files_of(relabelled, project)) == (["schema/layers.json"], [])
    after = files_of(retitled, project)
    assert changes(before, after) == (["components/limits.json"], [])
    assert text(after, "components/limits.json") == text(before, "components/limits.json").replace(
        '"title": "Limits"', '"title": "Limits by layer"'
    )
    after = files_of(moved, project)
    assert changes(before, after) == ([sheet], [])
    assert text(after, sheet) == (
        text(before, sheet)
        .replace(
            '{"component": "limits", "x": 760, "y": 16,',
            '{"component": "limits", "x": 744, "y": 24,',
        )
        .replace(
            '{"component": "policy", "x": 16, "y": 16, "w": 720, "h": 120}',
            '{"component": "policy", "x": 16, "y": 16, "w": 720, "h": 128}',
        )
    )


def test_a_component_moved_to_another_section_keeps_its_name_and_its_file(
    project: Path,
) -> None:
    before = files_of(FORM, project)
    moved = copy.deepcopy(FORM)
    cover, perils = moved["pages"][0]["sections"]
    importer = widget_of(moved, IMPORTER)
    perils["widgets"].remove(importer)
    cover["widgets"].append({**importer, **place(760, 320, 160, 32)})

    after = files_of(moved, project)

    # Its placement leaves the one section for the other; its file is as it was.
    assert changes(before, after) == (["sheets/br_coverages.json"], [])
    assert after["components/import_perils.json"] == before["components/import_perils.json"]
    sections = json.loads(after["sheets/br_coverages.json"])["sections"]
    assert sections[0]["components"][-1] == {
        "component": "import_perils",
        **place(760, 320, 160, 32),
    }
    assert "import_perils" not in [placed["component"] for placed in sections[1]["components"]]
    put(form_folder(project), after)
    spec = read_form_document(config(project)).spec
    assert spec == spec_of(moved)
    moved_in = component(spec, "br_coverages/Cover/import_perils")
    assert (moved_in.name, moved_in.label) == ("import_perils", "Import perils")


def test_a_component_renamed_moves_its_file_and_changes_its_placement_and_nothing_else(
    project: Path,
) -> None:
    before = files_of(FORM, project)
    renamed_chart = copy.deepcopy(FORM)
    widget_of(renamed_chart, LIMITS_CHART)["name"] = "limits_by_layer"
    sheet = "sheets/br_coverages.json"

    after = files_of(renamed_chart, project)

    assert changes(before, after) == (
        ["components/limits_by_layer.json", sheet],
        ["components/limits.json"],
    )
    # The file moves whole: it holds no name, which is its file's.
    assert after["components/limits_by_layer.json"] == before["components/limits.json"]
    assert text(after, sheet) == text(before, sheet).replace(
        '{"component": "limits",', '{"component": "limits_by_layer",'
    )
    put(form_folder(project), after)
    spec = read_form_document(config(project)).spec
    assert spec == spec_of(renamed_chart)
    assert component(spec, "br_coverages/Cover/limits_by_layer").title == "Limits"


def test_a_case_only_component_rename_changes_its_placement_and_no_file_s_name(
    project: Path,
) -> None:
    before = files_of(FORM, project)
    capitals = copy.deepcopy(FORM)
    widget_of(capitals, LAYERS_GRID)["name"] = "Layers"
    sheet = "sheets/br_coverages.json"

    after = files_of(capitals, project)

    # Its file is its name in lower case, which the rename leaves as it was.
    assert sorted(after) == sorted(before)
    assert changes(before, after) == ([sheet], [])
    assert text(after, sheet) == text(before, sheet).replace(
        '{"component": "layers",', '{"component": "Layers",'
    )
    put(form_folder(project), after)
    spec = read_form_document(config(project)).spec
    assert spec == spec_of(capitals)
    assert component(spec, "br_coverages/Cover/Layers").name == "Layers"


def test_the_components_of_a_section_are_kept_in_the_order_they_are_drawn(
    project: Path,
) -> None:
    before = files_of(FORM, project)
    reordered = copy.deepcopy(FORM)
    cover = reordered["pages"][0]["sections"][0]
    cover["widgets"] = cover["widgets"][::-1]

    after = files_of(reordered, project)

    # The order is the sheet's: drawn first, placed first; the components' files are as they
    # were.
    assert changes(before, after) == (["sheets/br_coverages.json"], [])
    placed = json.loads(after["sheets/br_coverages.json"])["sections"][0]["components"]
    assert [entry["component"] for entry in placed] == ["limits", "layers", "policy"]
    put(form_folder(project), after)
    spec = read_form_document(config(project)).spec
    assert [widget.name for widget in spec.pages[0].sections[0].widgets] == [
        "limits",
        "layers",
        "policy",
    ]
    assert spec == spec_of(reordered)


def test_a_section_that_collapses_writes_how_it_starts_and_its_description(
    project: Path,
) -> None:
    before = files_of(FORM, project)
    folding = copy.deepcopy(FORM)
    cover = folding["pages"][0]["sections"][0]
    cover["collapse"] = "closed"
    cover["description"] = "IM 7062 and IM 7080"

    after = files_of(folding, project)

    # Only the sheet changes, its section holding both after its Show when; a section that
    # never collapses, the default, writes neither.
    assert changes(before, after) == (["sheets/br_coverages.json"], [])
    sections = json.loads(after["sheets/br_coverages.json"])["sections"]
    assert list(sections[0]) == ["title", "height", "collapse", "description", "components"]
    assert (sections[0]["collapse"], sections[0]["description"]) == (
        "closed",
        "IM 7062 and IM 7080",
    )
    assert "collapse" not in sections[1] and "description" not in sections[1]
    put(form_folder(project), after)
    spec = read_form_document(config(project)).spec
    assert (spec.pages[0].sections[0].collapse, spec.pages[0].sections[0].description) == (
        "closed",
        "IM 7062 and IM 7080",
    )
    assert spec == spec_of(folding)


def test_a_sheet_deleted_deletes_its_file_and_its_components_files(project: Path) -> None:
    before = files_of(FORM, project)
    deleted = copy.deepcopy(FORM)
    deleted["pages"].pop(1)

    after = files_of(deleted, project)

    assert changes(before, after) == (
        ["form.json"],
        ["components/summary.json", "sheets/quote_summary.json"],
    )
    assert json.loads(after["form.json"])["sheets"] == ["br_coverages"]
    put(form_folder(project), after)
    assert read_form_document(config(project)).spec == spec_of(deleted)


def test_a_column_renamed_changes_its_name_every_reference_and_its_sample_key(
    project: Path,
) -> None:
    before = files_of(FORM, project)
    region = renamed(FORM, "policy", "region", "state")

    after = files_of(region, project)

    # The Collection shows it, the Import passes it to its query, a section's and a sheet's
    # Show when test it.
    referring = [
        "components/import_perils.json",
        "components/policy.json",
        "sheets/br_coverages.json",
        "sheets/quote_summary.json",
    ]
    assert changes(before, after) == (
        sorted([*referring, "sample/policy.json", "schema/policy.json"]),
        [],
    )
    # A column is known by its name alone (READ-23): its line is as it was under the new
    # name, and every reference and sample key takes the new name with it.
    assert text(after, "schema/policy.json") == text(before, "schema/policy.json").replace(
        '{"name": "state",', '{"name": "region",'
    )
    for path in referring:
        assert text(after, path) == text(before, path).replace('"policy.state"', '"policy.region"')
    assert text(after, "sample/policy.json") == text(before, "sample/policy.json").replace(
        '"state":', '"region":'
    )
    # Read back, every reference names the column by its new name.
    put(form_folder(project), after)
    spec = read_form_document(config(project)).spec
    assert spec == spec_of(region)
    assert ref(component(spec, POLICY_BOXES).fields[0]) == ("policy", "region")
    assert unresolved_references(spec) == []


def test_a_table_renamed_moves_its_schema_and_sample_files(project: Path) -> None:
    before = files_of(FORM, project)
    cover_layers = renamed(FORM, "layers", "cover_layers")

    after = files_of(cover_layers, project)

    # The Table and the Chart show it, the Collection's look counts its rows and the Export
    # exports it; no sheet names it.
    referring = [
        "components/export.json",
        "components/layers.json",
        "components/limits.json",
        "components/policy.json",
    ]
    assert changes(before, after) == (
        [*referring, "form.json", "sample/cover_layers.json", "schema/cover_layers.json"],
        ["sample/layers.json", "schema/layers.json"],
    )
    # The files move whole: a table's file holds no name, which is the index's, and no id.
    assert after["schema/cover_layers.json"] == before["schema/layers.json"]
    assert after["sample/cover_layers.json"] == before["sample/layers.json"]
    assert json.loads(after["form.json"])["schema"] == [
        "quote_details",
        "transaction_details",
        "policy",
        "cover_layers",
        "BR_Perils",
        "pricing",
    ]
    # A component named as the table is still the component of its name: only its references
    # change.
    for path in referring:
        assert text(after, path) == (
            text(before, path)
            .replace('"layers.', '"cover_layers.')
            .replace('"layers"', '"cover_layers"')
        ), path
    assert after["sheets/br_coverages.json"] == before["sheets/br_coverages.json"]
    put(form_folder(project), after)
    assert read_form_document(config(project)).spec == spec_of(cover_layers)


def test_a_case_only_table_rename_changes_the_index_entry_and_no_file_s_name(
    project: Path,
) -> None:
    before = files_of(FORM, project)
    capitals = renamed(FORM, "layers", "Layers")

    after = files_of(capitals, project)

    assert sorted(after) == sorted(before)
    assert changes(before, after) == (
        [
            "components/export.json",
            "components/layers.json",
            "components/limits.json",
            "components/policy.json",
            "form.json",
        ],
        [],
    )
    assert json.loads(after["form.json"])["schema"][3] == "Layers"
    put(form_folder(project), after)
    spec = read_form_document(config(project)).spec
    assert spec == spec_of(capitals)
    assert spec.data_schema.tables[3].name == "Layers"


def test_a_sheet_retitled_moves_its_file_and_its_index_entry_and_takes_its_new_name(
    project: Path,
) -> None:
    before = files_of(FORM, project)
    retitled = copy.deepcopy(FORM)
    retitled["pages"][0]["title"] = "Coverages"

    after = files_of(retitled, project)

    # Its components' files name no sheet, and stay as they were.
    assert changes(before, after) == (
        ["form.json", "sheets/coverages.json"],
        ["sheets/br_coverages.json"],
    )
    assert json.loads(after["form.json"])["sheets"] == ["coverages", "quote_summary"]
    assert text(after, "sheets/coverages.json") == text(before, "sheets/br_coverages.json").replace(
        '"title": "BR Coverages"', '"title": "Coverages"'
    )
    put(form_folder(project), after)
    spec = read_form_document(config(project)).spec
    # A sheet is known by its file's name (READ-24), and its parts by it: read, they take the
    # new one.
    assert spec == spec_of(retitled)
    assert (spec.pages[0].id, spec.pages[0].title) == ("coverages", "Coverages")
    assert spec.pages[0].sections[0].widgets[0].id == "coverages/Cover/policy"


def test_a_table_deleted_deletes_its_two_files(project: Path) -> None:
    before = files_of(FORM, project)
    # As the editor removes a table: what shows it, the conditions on it and what an Import
    # uses of it go with it, and so do its sample rows.
    deleted = copy.deepcopy(FORM)
    deleted["schema"]["tables"].remove(PERILS)
    widget_of(deleted, PERILS_GRID)["fields"] = []
    widget_of(deleted, IMPORTER).update(table=None, column_names=[])
    group = deleted["pages"][0]["sections"][1]["show_when"]["conditions"][0]
    group["conditions"] = group["conditions"][:1]
    del deleted["sample"]["BR_Perils"]

    after = files_of(deleted, project)

    assert changes(before, after) == (
        [
            "components/import_perils.json",
            "components/perils.json",
            "form.json",
            "sheets/br_coverages.json",
        ],
        ["sample/br_perils.json", "schema/br_perils.json"],
    )
    put(form_folder(project), after)
    assert read_form_document(config(project)).spec == spec_of(deleted)


def test_a_column_deleted_and_made_again_under_its_name_is_the_column_that_name_names(
    project: Path,
) -> None:
    write_form(project, FORM)
    # As the editor removes a column: what shows it and its sample values go with it. Made
    # again under the same name, a whole number now, it is the column its name names: a table
    # and a column are known by their names (READ-23).
    remade = copy.deepcopy(FORM)
    layers = table_of(remade, "layers")
    layers["inputs"] = [item for item in layers["inputs"] if item["name"] != "layer_name"]
    layers["inputs"].append(column("layer_name", "int"))
    widget_of(remade, LAYERS_GRID)["fields"] = [LAYER, LIMIT]
    widget_of(remade, LIMITS_CHART)["category"] = None
    del remade["sample"]["layers"][1]["layer_name"]

    after = files_of(remade, project)

    written = json.loads(after["schema/layers.json"])["inputs"]
    assert [(item["name"], item["type"]) for item in written] == [
        ("layer", "int"),
        ("limit", "float"),
        ("layer_name", "int"),
    ]
    put(form_folder(project), after)
    # The name written by hand again, as a Chart's category, is the column of that name.
    replace_in(
        form_folder(project) / "components/limits.json",
        '"chart_type": "line"\n',
        '"category": "layers.layer_name",\n  "chart_type": "line"\n',
    )
    spec = read_form_document(config(project)).spec
    assert ref(component(spec, LIMITS_CHART).category) == ("layers", "layer_name")
    assert spec.data_schema.tables[3].columns[-1].type == "int"
    assert unresolved_references(spec) == []


def test_a_default_written_by_hand_reads_as_that_setting_and_is_left_out_at_the_next_save(
    project: Path,
) -> None:
    files = write_form(project, FORM)
    folder = form_folder(project)

    replace_in(
        folder / "schema/layers.json",
        '{"name": "limit", "type": "float"}',
        '{"name": "limit", "type": "float", "required": false, "use_grouping": true}',
    )
    replace_in(
        folder / "components/limits.json",
        '"chart_type": "line"\n',
        '"chart_type": "line",\n  "stacked": false\n',
    )
    replace_in(
        folder / "sheets/quote_summary.json",
        '"show_when": {\n    "conditions"',
        '"show_when": {\n    "match": "all",\n    "conditions"',
    )
    replace_in(
        folder / "form.json",
        '"sheet_color": "#1E293B"\n',
        '"sheet_color": "#1E293B",\n    "font_color": null\n',
    )

    spec = read_form_document(config(project)).spec

    assert spec == spec_of(FORM)
    assert form_files(spec, folder) == files


# -- The sample --------------------------------------------------------------------------


def test_a_sample_keeps_its_rows_places_so_an_index_and_a_preset_give_them_as_before(
    project: Path,
) -> None:
    files = write_form(project, FORM)

    # The empty row first is kept, and a row's values are written in the table's column
    # order, by name, whatever order they were typed in; a tick as a tick.
    assert text(files, "sample/layers.json") == lines(
        "[",
        "  {},",
        "  {",
        '    "limit": "1000000",',
        '    "layer_name": "Primary"',
        "  }",
        "]",
    )
    assert text(files, "sample/br_perils.json") == lines(
        "[", "  {},", "  {", '    "rate": "2.5"', "  }", "]"
    )
    assert json.loads(files["sample/policy.json"]) == [
        {"state": "NY", "exposure": "250,000", "renewal": True}
    ]
    spec = read_form_document(config(project)).spec
    assert spec.sample == spec_of(FORM).sample
    # The value after the empty row keeps its row's number in the numbered table, and its
    # row's value in the table whose index gives a row for each value.
    priced = {
        "layers": [{"layer": 2, "limit": 1000000.0, "layer_name": "Primary"}],
        "BR_Perils": [{"peril": "Fire"}, {"peril": "Flood", "rate": 2.5}],
    }
    for quote in (sample_quote(spec_of(FORM)), sample_quote(spec)):
        assert {name: quote[name] for name in priced} == priced
    # Without the empty row, they would be the first row's.
    dropped = copy.deepcopy(FORM)
    for table in ("layers", "BR_Perils"):
        dropped["sample"][table] = dropped["sample"][table][1:]
    quote = sample_quote(spec_of(dropped))
    assert quote["layers"] == [{"layer": 1, "limit": 1000000.0, "layer_name": "Primary"}]
    assert quote["BR_Perils"] == [{"peril": "Fire", "rate": 2.5}, {"peril": "Flood"}]


def test_a_sample_value_under_an_unknown_column_is_kept_through_a_save_and_priced_nowhere(
    project: Path,
) -> None:
    write_form(project, FORM)
    folder = form_folder(project)
    replace_in(
        folder / "sample/policy.json",
        '"renewal": true\n',
        '"renewal": true,\n    "colour": "red"\n',
    )
    edited = (folder / "sample/policy.json").read_bytes()

    spec = read_form_document(config(project)).spec

    # Kept as written, under a name no column of the table has.
    assert spec.sample["policy"] == [
        {"state": "NY", "exposure": "250,000", "renewal": True, "colour": "red"}
    ]
    assert sample_quote(spec) == sample_quote(spec_of(FORM))
    assert "colour" not in sample_quote(spec)["policy"]
    # It stops neither a build nor a deploy: nothing names it as a reference.
    assert unresolved_references(spec) == []
    # An unrelated save, a label changed, writes it back as it was.
    relabelled = spec.model_copy(deep=True)
    relabelled.data_schema.tables[3].columns[3].label = "Limit"
    assert relabelled.data_schema.tables[3].columns[3].name == "limit"
    after = form_files(relabelled, folder)
    assert after["sample/policy.json"] == edited
    assert changes(on_disk(folder), after) == (["schema/layers.json"], [])


def _colour_kept(project: Path) -> FormSpec:
    """The test project's form read with a value kept under ``colour``, a name the policy
    table does not hold, as a merge can leave a sample."""
    write_form(project, FORM)
    replace_in(
        form_folder(project) / "sample/policy.json",
        '"renewal": true\n',
        '"renewal": true,\n    "colour": "red"\n',
    )
    return read_form_document(config(project)).spec


def test_a_column_made_under_a_kept_sample_name_takes_its_value(project: Path) -> None:
    spec = _colour_kept(project)
    added = spec.model_copy(deep=True)
    policy = next(table for table in added.data_schema.tables if table.name == "policy")
    policy.inputs.append(SchemaColumn(name="colour", type="str"))

    # A sample row holds its values by column name (READ-23): the value is the column's as
    # the column takes the name, as a reference written to a name a column takes later is.
    assert sample_quote(added)["policy"]["colour"] == "red"
    put(form_folder(project), form_files(added, form_folder(project)))
    assert read_form_document(config(project)).spec.sample["policy"] == [
        {"state": "NY", "exposure": "250,000", "renewal": True, "colour": "red"}
    ]


# -- References --------------------------------------------------------------------------


@dataclass(frozen=True)
class Reference:
    """A kind of reference in the test project's files: the file it is written in, a sheet's
    or a component's, what a hand edit writes where to name a column its known table does not
    hold or a table the schema does not hold, what the form read holds for it, and where it
    is."""

    file: str
    #: By case, each spot of the file a hand edit writes, and the name it writes there.
    edits: dict[str, dict[tuple[Any, ...], str]]
    held: Callable[[FormSpec], Any]
    #: By case, what the form read holds.
    expected: dict[str, Any]
    #: What names its place in a sheet's file: the title of the section it is in; None for
    #: the sheet's own Show when and for a component, which their files name.
    place: str | None


#: The Table of layers' condition on its rows, the count in the look of the Collection's first
#: field, each in its component's file, and the total in the Perils section's group, in the
#: sheet's.
ROWS_AT = ("show_when", "conditions", 0)
COUNT_AT = ("fields", 0, "show_when", "conditions", 0)
TOTAL_AT = ("sections", 1, "show_when", "conditions", 0, "conditions", 1)


def _rows(condition: Any) -> tuple[str, list[str]]:
    return condition.table, [test.column for test in condition.where]


def _import(spec: FormSpec) -> tuple[str | None, list[str]]:
    button = component(spec, IMPORTER)
    return button.table, [named.column for named in button.column_names]


def _export(spec: FormSpec) -> list[str]:
    return component(spec, EXPORTER).tables


REFERENCES: dict[str, Reference] = {
    # The Collection's second field: its first has a look of its own, then comes its gap.
    "a field": Reference(
        "components/policy.json",
        {
            "unknown column": {("fields", 2): "policy.exposur"},
            "unknown table": {("fields", 2): "polcy.exposure"},
        },
        lambda spec: ref(component(spec, POLICY_BOXES).fields[1]),
        {
            "known": ("policy", "exposure"),
            "unknown column": ("policy", "exposur"),
            "unknown table": ("polcy", "exposure"),
        },
        None,
    ),
    "a Chart's category": Reference(
        "components/limits.json",
        {
            "unknown column": {("category",): "layers.layer_nam"},
            "unknown table": {("category",): "layerz.layer_name"},
        },
        lambda spec: ref(component(spec, LIMITS_CHART).category),
        {
            "known": ("layers", "layer_name"),
            "unknown column": ("layers", "layer_nam"),
            "unknown table": ("layerz", "layer_name"),
        },
        None,
    ),
    "a one-row condition": Reference(
        "sheets/quote_summary.json",
        {
            "unknown column": {("show_when", "conditions", 0, "column"): "policy.stat"},
            "unknown table": {("show_when", "conditions", 0, "column"): "polcy.state"},
        },
        lambda spec: ref(spec.pages[1].show_when.conditions[0]),
        {
            "known": ("policy", "state"),
            "unknown column": ("policy", "stat"),
            "unknown table": ("polcy", "state"),
        },
        None,
    ),
    # A look is for a column its component shows: the field and its look are one entry.
    "a column look": Reference(
        "components/layers.json",
        {
            "unknown column": {("fields", 1, "field"): "layers.limt"},
            "unknown table": {("fields", 1, "field"): "layerz.limit"},
        },
        lambda spec: ref(component(spec, LAYERS_GRID).column_looks[0]),
        {
            "known": ("layers", "limit"),
            "unknown column": ("layers", "limt"),
            "unknown table": ("layerz", "limit"),
        },
        None,
    ),
    "a query parameter": Reference(
        "components/import_perils.json",
        {
            "unknown column": {("source", "parameters", 0, "column"): "policy.stat"},
            "unknown table": {("source", "parameters", 0, "column"): "polcy.state"},
        },
        lambda spec: ref(component(spec, IMPORTER).source.parameters[0]),
        {
            "known": ("policy", "state"),
            "unknown column": ("policy", "stat"),
            "unknown table": ("polcy", "state"),
        },
        None,
    ),
    "a rows condition": Reference(
        "components/layers.json",
        {
            "unknown column": {(*ROWS_AT, "where", 0, "column"): "limt"},
            "unknown table": {(*ROWS_AT, "table"): "layerz"},
        },
        lambda spec: _rows(component(spec, LAYERS_GRID).show_when.conditions[0]),
        {
            "known": ("layers", ["limit"]),
            "unknown column": ("layers", ["limt"]),
            "unknown table": ("layerz", ["limit"]),
        },
        None,
    ),
    "a count": Reference(
        "components/policy.json",
        {
            "unknown column": {(*COUNT_AT, "where", 0, "column"): "limt"},
            "unknown table": {(*COUNT_AT, "table"): "layerz"},
        },
        lambda spec: _rows(component(spec, POLICY_BOXES).column_looks[0].show_when.conditions[0]),
        {
            "known": ("layers", ["limit"]),
            "unknown column": ("layers", ["limt"]),
            "unknown table": ("layerz", ["limit"]),
        },
        None,
    ),
    "a total": Reference(
        "sheets/br_coverages.json",
        {
            "unknown column": {(*TOTAL_AT, "column"): "rait"},
            "unknown table": {(*TOTAL_AT, "table"): "BR_Perilz"},
        },
        lambda spec: ref(spec.pages[0].sections[1].show_when.conditions[0].conditions[1]),
        {
            "known": ("BR_Perils", "rate"),
            "unknown column": ("BR_Perils", "rait"),
            "unknown table": ("BR_Perilz", "rate"),
        },
        "Perils",
    ),
    "an Import's table and column names": Reference(
        "components/import_perils.json",
        {
            "unknown column": {("column_names", 0, "column"): "rait"},
            "unknown table": {("table",): "BR_Perilz"},
        },
        _import,
        {
            "known": ("BR_Perils", ["rate"]),
            "unknown column": ("BR_Perils", ["rait"]),
            "unknown table": ("BR_Perilz", ["rate"]),
        },
        None,
    ),
    # An Export names tables only.
    "an Export's tables": Reference(
        "components/export.json",
        {"unknown table": {("tables", 0): "layerz"}},
        _export,
        {"known": ["layers", "pricing"], "unknown table": ["layerz", "pricing"]},
        None,
    ),
}


def _word(name: str) -> re.Pattern[str]:
    """*name* as said in a message, neither end running on into a longer word."""
    return re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")


@pytest.mark.parametrize(
    ("kind", "case"),
    [
        pytest.param(kind, case, id=f"{kind}, {case}")
        for kind, reference in REFERENCES.items()
        for case in reference.expected
    ],
)
def test_each_reference_is_written_and_read_by_name_an_unknown_one_kept_as_written(
    project: Path, kind: str, case: str
) -> None:
    reference = REFERENCES[kind]
    files = write_form(project, FORM)
    held = json.loads(files[reference.file])
    written = reference.edits.get(case, {})
    for spot, name in written.items():
        set_at(held, spot, name)
    edited = render_folder_file(
        SheetFile.model_validate(held)
        if reference.file.startswith("sheets/")
        else COMPONENT.validate_python(held)
    )
    if case == "known":
        assert edited == files[reference.file]
    write_files(form_folder(project), {reference.file: edited})

    spec = read_form_document(config(project)).spec

    # Read as the names it spells (READ-23), one the schema does not hold kept as written.
    assert reference.held(spec) == reference.expected[case]
    # Written back as it was: the name as the file spelt it.
    assert form_files(spec, form_folder(project))[reference.file] == edited
    # And named, with its file and its place, for a build or a deploy to refuse; nothing
    # else is. A component's file names it whatever sheet and section it sits in.
    unknown = set(written.values())
    found = unresolved_references(spec)
    assert bool(found) == bool(unknown) == (case != "known")
    starts = reference.file if reference.file.startswith("sheets/") else f"{reference.file} names "
    for name in unknown:
        assert any(
            entry.startswith(starts)
            and (reference.place is None or reference.place in entry)
            and _word(name).search(entry)
            for entry in found
        ), (name, found)
    for entry in found:
        assert any(_word(name).search(entry) for name in unknown), entry


def _cells_form() -> dict[str, Any]:
    """FORM with its Export writing an Excel workbook of cells: the insured's name, labelled
    beside it, and the state on a Slip sheet, the state again on a Summary, its address and
    its label's as typed; and the layers as a block on a Layers sheet, headed by names, its
    columns in an order of their own."""
    form = copy.deepcopy(FORM)
    exporter = widget_of(form, EXPORTER)
    exporter["tables"] = []
    exporter["target"] = {
        "format": "excel_cells",
        "file_name": "{insured}",
        "cells": [
            {
                "table": "quote_details",
                "column": "insured",
                "sheet": "Slip",
                "cell": "B3",
                "label_cell": "A3",
            },
            {"table": "policy", "column": "state", "sheet": "Slip", "cell": "B4", "label_cell": ""},
            {
                "table": "policy",
                "column": "state",
                "sheet": "Summary",
                "cell": "a1",
                "label_cell": "b 1",
            },
        ],
        "blocks": [
            {
                "table": "layers",
                "columns": ["limit", "layer"],
                "sheet": "Layers",
                "cell": "b2",
                "header": "names",
            }
        ],
    }
    return form


def test_an_export_of_cells_writes_each_cell_s_column_by_name_and_reads_it_back(
    project: Path,
) -> None:
    files = write_form(project, _cells_form())

    # Each cell's column as `table.column`, then its sheet, its address and its label's
    # address as typed, blank for none.
    assert json.loads(files["components/export.json"])["target"] == {
        "format": "excel_cells",
        "file_name": "{insured}",
        "cells": [
            {"field": "quote_details.insured", "sheet": "Slip", "cell": "B3", "label_cell": "A3"},
            {"field": "policy.state", "sheet": "Slip", "cell": "B4", "label_cell": ""},
            {"field": "policy.state", "sheet": "Summary", "cell": "a1", "label_cell": "b 1"},
        ],
        # Each block as the form holds it, its address as typed.
        "blocks": [
            {
                "table": "layers",
                "columns": ["limit", "layer"],
                "sheet": "Layers",
                "cell": "b2",
                "header": "names",
            }
        ],
    }
    document = read_form_document(config(project))
    assert document.spec == spec_of(_cells_form())
    assert form_files(document.spec, form_folder(project)) == files


def test_an_export_of_cells_keeps_true_false_text_and_leaves_it_out_while_it_has_none(
    project: Path,
) -> None:
    form = _cells_form()
    target = widget_of(form, EXPORTER)["target"]
    target["cells"][1]["true_false"] = {"true": "X", "false": ""}
    target["blocks"][0]["true_false"] = {"true": "Yes", "false": "No"}
    files = write_form(project, form)

    written = json.loads(files["components/export.json"])["target"]
    assert [cell.get("true_false") for cell in written["cells"]] == [
        None,
        {"true": "X", "false": ""},
        None,
    ]
    # Left out of the file while a cell or a block has none.
    assert ["true_false" in cell for cell in written["cells"]] == [False, True, False]
    assert written["blocks"][0]["true_false"] == {"true": "Yes", "false": "No"}
    document = read_form_document(config(project))
    assert document.spec == spec_of(form)
    assert form_files(document.spec, form_folder(project)) == files


def test_an_export_of_cells_keeps_a_cell_s_own_label_and_leaves_it_out_while_blank(
    project: Path,
) -> None:
    form = _cells_form()
    widget_of(form, EXPORTER)["target"]["cells"][0]["label"] = "Name of assured"
    files = write_form(project, form)

    written = json.loads(files["components/export.json"])["target"]["cells"]
    assert [cell.get("label") for cell in written] == ["Name of assured", None, None]
    assert ["label" in cell for cell in written] == [True, False, False]
    document = read_form_document(config(project))
    assert document.spec == spec_of(form)
    assert form_files(document.spec, form_folder(project)) == files


def test_an_export_of_cells_keeps_its_empty_texts_and_a_block_column_s_texts_and_leaves_them_out(
    project: Path,
) -> None:
    form = _cells_form()
    target = widget_of(form, EXPORTER)["target"]
    files = write_form(project, form)

    # Left out of the file while a cell has no empty text and a block no column's texts.
    written = json.loads(files["components/export.json"])["target"]
    assert ["empty_text" in cell for cell in written["cells"]] == [False, False, False]
    assert "column_texts" not in written["blocks"][0]

    target["cells"][1]["empty_text"] = "Not Covered"
    # Spaces alone are kept as typed, though the export reads them as blank.
    target["cells"][2]["empty_text"] = " "
    target["blocks"][0]["column_texts"] = [
        {"column": "layer", "label": "Layer number"},
        {"column": "limit", "label": "Layer limit", "empty_text": "Not Covered"},
    ]
    files = write_form(project, form)

    written = json.loads(files["components/export.json"])["target"]
    assert [cell.get("empty_text") for cell in written["cells"]] == [None, "Not Covered", " "]
    # Each entry as the form holds it, a blank text of its two left out.
    assert written["blocks"][0]["column_texts"] == [
        {"column": "layer", "label": "Layer number"},
        {"column": "limit", "label": "Layer limit", "empty_text": "Not Covered"},
    ]
    document = read_form_document(config(project))
    assert document.spec == spec_of(form)
    assert form_files(document.spec, form_folder(project)) == files


@pytest.mark.parametrize(
    ("texts", "refusal"),
    [
        (
            [{"column": "premium", "label": "Premium"}],
            "has texts for layers.premium, which its table does not write",
        ),
        (
            [{"column": "limit", "label": "Limit"}, {"column": "limit", "empty_text": "None"}],
            "has texts for layers.limit twice",
        ),
        (
            [{"column": "limit", "label": " ", "empty_text": ""}],
            "texts for layers.limit are both blank",
        ),
    ],
)
def test_a_block_s_texts_for_a_column_it_does_not_write_twice_or_both_blank_are_refused(
    texts: list[dict[str, str]], refusal: str
) -> None:
    form = _cells_form()
    widget_of(form, EXPORTER)["target"]["blocks"][0]["column_texts"] = texts

    with pytest.raises(ValueError, match=refusal):
        spec_of(form)


def test_a_block_writing_a_column_twice_takes_its_one_entry_of_texts() -> None:
    # As the view leaves a block once a column is renamed onto a name it still holds: the
    # column twice, which is the export's problem to name, and its texts once.
    form = _cells_form()
    block = widget_of(form, EXPORTER)["target"]["blocks"][0]
    block["columns"] = ["limit", "limit"]
    block["column_texts"] = [{"column": "limit", "label": "Layer limit"}]

    held = component(spec_of(form), EXPORTER).target.blocks[0]

    assert held.columns == ["limit", "limit"]
    assert [(texts.column, texts.label) for texts in held.column_texts] == [
        ("limit", "Layer limit")
    ]


def test_an_export_of_cells_keeps_raw_values_and_leaves_formatted_out(project: Path) -> None:
    form = _cells_form()
    # Formatted, as every Export of cells written before Values was: no key in its file.
    files = write_form(project, form)
    assert "values" not in json.loads(files["components/export.json"])["target"]
    assert (
        read_form_document(config(project)).spec.pages[0].sections[0].widgets
        == spec_of(form).pages[0].sections[0].widgets
    )

    widget_of(form, EXPORTER)["target"]["values"] = "raw"
    files = write_form(project, form)

    assert json.loads(files["components/export.json"])["target"]["values"] == "raw"
    document = read_form_document(config(project))
    assert document.spec == spec_of(form)
    assert form_files(document.spec, form_folder(project)) == files


def test_an_export_of_cells_keeps_its_dates_and_leaves_year_first_out(project: Path) -> None:
    form = _cells_form()
    # Year first, as every Export of cells written before Dates was: no key in its file.
    files = write_form(project, form)
    held = json.loads(files["components/export.json"])["target"]
    assert "dates" not in held and "dates_as_text" not in held

    widget_of(form, EXPORTER)["target"].update(dates="mm/dd/yyyy", dates_as_text=True)
    files = write_form(project, form)

    held = json.loads(files["components/export.json"])["target"]
    assert (held["dates"], held["dates_as_text"]) == ("mm/dd/yyyy", True)
    document = read_form_document(config(project))
    assert document.spec == spec_of(form)
    assert form_files(document.spec, form_folder(project)) == files


def test_an_export_of_cells_keeps_a_column_the_schema_does_not_hold_and_names_it(
    project: Path,
) -> None:
    form = _cells_form()
    widget_of(form, EXPORTER)["target"]["cells"][1]["column"] = "stat"
    files = write_form(project, form)

    spec = read_form_document(config(project)).spec

    assert [(cell.table, cell.column) for cell in component(spec, EXPORTER).target.cells] == [
        ("quote_details", "insured"),
        ("policy", "stat"),
        ("policy", "state"),
    ]
    assert form_files(spec, form_folder(project)) == files
    found = unresolved_references(spec)
    assert len(found) == 1
    assert found[0].startswith("components/export.json names ")
    assert _word("stat").search(found[0])


@pytest.mark.parametrize(
    ("change", "named"),
    [
        (lambda block: block.update(columns=["limit", "layr"]), "layers.layr"),
        (lambda block: block.update(table="layer"), "layer"),
    ],
)
def test_an_export_of_cells_keeps_a_block_naming_what_the_schema_does_not_hold_and_names_it(
    project: Path, change: Any, named: str
) -> None:
    form = _cells_form()
    change(widget_of(form, EXPORTER)["target"]["blocks"][0])
    files = write_form(project, form)

    spec = read_form_document(config(project)).spec

    assert form_files(spec, form_folder(project)) == files
    found = unresolved_references(spec)
    assert found, named
    assert all(entry.startswith("components/export.json names ") for entry in found)
    assert any(_word(named).search(entry) for entry in found), found


def test_an_export_of_cells_exporting_tables_too_is_refused_as_the_form_is_read() -> None:
    form = _cells_form()
    widget_of(form, EXPORTER)["tables"] = ["layers"]

    with pytest.raises(ValidationError, match="writes cells, so it exports no tables"):
        FormSpec.model_validate(form)


def test_a_test_against_another_field_is_written_by_name_with_its_days_and_read_back(
    project: Path,
) -> None:
    form = json.loads(json.dumps(FORM))
    table_of(form, "policy")["inputs"] += [column("start", "date"), column("end", "date")]
    table_of(form, "layers")["inputs"].append(column("retention", "float"))
    later = {
        **{"table": "policy", "column": "end", "op": "above", "values": []},
        "field": {"table": "policy", "column": "start"},
        "days": 365,
    }
    insured = {
        **{"table": "policy", "column": "state", "op": "contains", "values": []},
        "field": {"table": "quote_details", "column": "insured"},
        "days": 0,
    }
    above = {"column": "limit", "op": "above", "values": [], "field": "retention", "days": 0}
    layers = {"table": "layers", "rows": "any", "where": [above]}
    form["pages"][0]["show_when"] = {"match": "any", "conditions": [later, insured, layers]}

    files = write_form(project, form)

    # The field by name, as a condition's column is, and its days, each only while it has one,
    # as every setting at its default is left out.
    written = json.loads(files["sheets/br_coverages.json"])["show_when"]["conditions"]
    assert written == [
        {"column": "policy.end", "op": "above", "field": "policy.start", "days": 365},
        {"column": "policy.state", "op": "contains", "field": "quote_details.insured"},
        {
            "table": "layers",
            "rows": "any",
            "where": [{"column": "limit", "op": "above", "field": "retention"}],
        },
    ]
    assert read_form_document(config(project)).spec == spec_of(form)

    # A field the schema does not hold is kept as written, and named for a build or a deploy.
    sheet = json.loads(files["sheets/br_coverages.json"])
    sheet["show_when"]["conditions"][0]["field"] = "policy.started"
    sheet["show_when"]["conditions"][2]["where"][0]["field"] = "retained"
    write_files(
        form_folder(project),
        {"sheets/br_coverages.json": render_folder_file(SheetFile.model_validate(sheet))},
    )
    spec = read_form_document(config(project)).spec
    assert spec.pages[0].show_when.conditions[0].field.column == "started"
    found = unresolved_references(spec)
    assert any(_word("policy.started").search(entry) for entry in found), found
    assert any(_word("retained").search(entry) for entry in found), found


def test_a_reference_never_binds_through_a_column_s_old_name(project: Path) -> None:
    write_form(project, FORM)
    folder = form_folder(project)

    # Renamed by hand in its schema file alone, the column is region; the sheets and the
    # sample still name state, which the schema no longer holds, each kept as written.
    replace_in(folder / "schema/policy.json", '{"name": "state",', '{"name": "region",')
    spec = read_form_document(config(project)).spec

    policy = spec.data_schema.tables[2]
    assert [item.name for item in policy.columns[2:]] == ["region", "exposure", "renewal"]
    assert ref(component(spec, POLICY_BOXES).fields[0]) == ("policy", "state")
    assert ref(component(spec, POLICY_BOXES).column_looks[0]) == ("policy", "state")
    assert ref(spec.pages[1].show_when.conditions[0]) == ("policy", "state")
    assert ref(component(spec, IMPORTER).source.parameters[0]) == ("policy", "state")
    assert spec.sample["policy"] == [{"state": "NY", "exposure": "250,000", "renewal": True}]
    assert "region" not in sample_quote(spec)["policy"]
    found = unresolved_references(spec)
    assert found and all(_word("policy.state").search(entry) for entry in found), found
    for file, place in [
        ("components/policy.json", None),
        ("sheets/br_coverages.json", "Perils"),
        ("components/import_perils.json", None),
        ("sheets/quote_summary.json", None),
    ]:
        assert any(
            entry.startswith(file) and (place is None or place in entry) for entry in found
        ), (file, place, found)
    # A column named state again, made anew, is the one they name at the next read.
    replace_in(
        folder / "schema/policy.json",
        '{"name": "renewal", "type": "bool"}\n',
        '{"name": "renewal", "type": "bool"},\n    {"name": "state", "type": "str"}\n',
    )
    spec = read_form_document(config(project)).spec
    assert unresolved_references(spec) == []
    assert sample_quote(spec)["policy"]["state"] == "NY"


# -- What a read refuses -----------------------------------------------------------------


def test_a_missing_folder_is_refused_pointing_to_version_history(project: Path) -> None:
    error = refusal(project)

    # Never taken for a blank form.
    assert error.message == (
        f"{FOLDER} does not exist: restore it from version history (a project starts its "
        "workbench with haute init --workbench)"
    )


def _edit(path: str, old: str, new: str) -> Callable[[Path], None]:
    return lambda folder: replace_in(folder / path, old, new)


def _write(path: str, data: bytes) -> Callable[[Path], None]:
    return lambda folder: write_files(folder, {path: data})


def _delete(path: str) -> Callable[[Path], None]:
    return lambda folder: (folder / path).unlink()


def _rename(path: str, to: str) -> Callable[[Path], None]:
    return lambda folder: (folder / path).rename(folder / to)


def _edit_json(path: str, change: Callable[[Any], None]) -> Callable[[Path], None]:
    def apply(folder: Path) -> None:
        data = json.loads((folder / path).read_bytes())
        change(data)
        write_files(folder, {path: json.dumps(data, indent=2).encode("utf-8")})

    return apply


def _both(*edits: Callable[[Path], None]) -> Callable[[Path], None]:
    def apply(folder: Path) -> None:
        for edit in edits:
            edit(folder)

    return apply


_NOT_PART = "is not part of the form: list it in form.json or remove it"
_NO_INPUT = "is the sample of no input table: rename it after its table or remove it"
_SHEET = "sheets/br_coverages.json"
#: The Table's and the Chart's placements in the Cover section, and the Export's, the last in
#: the Perils section, and the Collection's, the one in the Summary sheet's section.
_LAYERS_AT = '{"component": "layers", "x": 16, "y": 152, "w": 720, "h": 200}'
_CHART_AT = '{"component": "limits", "x": 760, "y": 16, "w": 480, "h": 280}'
_EXPORT_AT = '{"component": "export", "x": 760, "y": 104, "w": 160, "h": 32}'
_SUMMARY_AT = '{"component": "summary", "x": 16, "y": 16, "w": 400, "h": 96}'
_PLACED_AT = '{"component": "layers", "x": 0, "y": 0, "w": 10, "h": 10}'
_ONE_PLACE = "a component sits in one place"
_NO_SHEET = "is placed on no sheet: place it in a sheet's section or remove it"


def _placed_after(path: str, line: str, name: str = "layers") -> Callable[[Path], None]:
    """A hand edit or a merge placing *name* again after *line* of *path*."""
    return _edit(path, line, f"{line},\n        " + _PLACED_AT.replace('"layers"', f'"{name}"'))


_OUTPUT_RULES = [
    ("min", "0"),
    ("max", "1"),
    ("options", '["a"]'),
    ("options_source", '{"file": "rates.csv", "column": "premium"}'),
    ("default_value", '"1"'),
]

#: A table's file as version 2 of the folder wrote it: a role, and its columns in one list.
_VERSION_2_TABLE = (
    b'{\n  "role": "output",\n  "rows": "one",\n  "columns": [\n'
    b'    {"name": "premium", "type": "float"}\n  ]\n}\n'
)

READ_REFUSALS = [
    pytest.param(_delete("form.json"), f"{FOLDER} ", ("form.json",), None, id="no form.json"),
    pytest.param(
        _delete("schema/layers.json"),
        f"{FOLDER}/form.json names schema/layers.json, but the folder does not hold "
        "schema/layers.json",
        (),
        None,
        id="a listed table's file missing",
    ),
    pytest.param(
        _delete("sheets/quote_summary.json"),
        f"{FOLDER}/form.json names sheets/quote_summary.json, but the folder does not hold "
        "sheets/quote_summary.json",
        (),
        None,
        id="a listed sheet's file missing",
    ),
    pytest.param(
        # The index's files are checked before any sheet is read: a sheet read first would
        # say only that it is not JSON.
        _both(
            _write(_SHEET, b'{\n  "title": "BR Coverages",\n'),
            _delete("sheets/quote_summary.json"),
        ),
        f"{FOLDER}/form.json names sheets/quote_summary.json, but the folder does not hold "
        "sheets/quote_summary.json",
        (),
        None,
        id="a listed sheet's file missing beside a sheet that is not JSON",
    ),
    pytest.param(
        # As version 1 kept beside each sheet's file.
        _write("sheets/br_coverages.layout.json", b"{}\n"),
        f"{FOLDER}/sheets/br_coverages.layout.json {_NOT_PART}",
        (),
        None,
        id="a layout file beside a sheet's",
    ),
    pytest.param(
        _write("components/old_chart.json", b'{\n  "type": "chart"\n}\n'),
        f"{FOLDER}/components/old_chart.json {_NO_SHEET}",
        (),
        None,
        id="a component file no sheet places",
    ),
    pytest.param(
        # Its placement removed by hand, its file left behind.
        _edit(_SHEET, f"{_LAYERS_AT},\n        {_CHART_AT}", _LAYERS_AT),
        f"{FOLDER}/components/limits.json {_NO_SHEET}",
        (),
        None,
        id="a component file whose placement is removed",
    ),
    pytest.param(
        _delete("components/limits.json"),
        f"{FOLDER}/{_SHEET} places limits, but the folder does not hold components/limits.json",
        (),
        None,
        id="a placed component without its file",
    ),
    pytest.param(
        # The component is named Perils; its file is named in lower case.
        _rename("components/perils.json", "components/Perils.json"),
        f"{FOLDER}/components/Perils.json must be named in lower case: rename it perils.json",
        (),
        None,
        id="a placed component's file named in capitals",
    ),
    pytest.param(
        _placed_after(_SHEET, _CHART_AT),
        f"layers is placed twice in {FOLDER}/{_SHEET}, section 'Cover': {_ONE_PLACE}",
        (),
        None,
        id="a component placed twice in one section",
    ),
    pytest.param(
        _placed_after(_SHEET, _EXPORT_AT),
        f"layers is placed in {FOLDER}/{_SHEET}, section 'Cover', and in {FOLDER}/{_SHEET}, "
        f"section 'Perils': {_ONE_PLACE}",
        (),
        None,
        id="a component placed in two sections of a sheet",
    ),
    pytest.param(
        # Two branches each adding a component under one name, their files alike.
        _placed_after("sheets/quote_summary.json", _SUMMARY_AT),
        f"layers is placed in {FOLDER}/{_SHEET}, section 'Cover', and in "
        f"{FOLDER}/sheets/quote_summary.json, section 'Summary': {_ONE_PLACE}",
        (),
        None,
        id="a component placed on two sheets",
    ),
    pytest.param(
        _placed_after("sheets/quote_summary.json", _SUMMARY_AT, "Layers"),
        f"layers is placed in {FOLDER}/{_SHEET}, section 'Cover', and Layers in "
        f"{FOLDER}/sheets/quote_summary.json, section 'Summary': names that differ only in "
        "case name one file, components/layers.json, so give each its own",
        (),
        None,
        id="two placed whose names differ only in case",
    ),
    pytest.param(
        _edit(_SHEET, '{"component": "layers",', '{"component": "the layers",'),
        f"{FOLDER}/{_SHEET}: sections.0.components.1.component: ",
        (),
        ValidationError,
        id="a placement's name not an identifier",
    ),
    *[
        pytest.param(
            # A component's file holds neither its name, its file's, nor its place, its
            # sheet's, nor version 1's number.
            _edit("components/layers.json", '"type": "table",\n', f'"type": "table",\n  {line},\n'),
            f"{FOLDER}/components/layers.json: {key}: ",
            ("Extra inputs are not permitted",),
            ValidationError,
            id=f"a component file holding {key}",
        )
        for key, line in [
            ("name", '"name": "layers"'),
            ("x", '"x": 16'),
            ("number", '"number": 2'),
        ]
    ],
    pytest.param(
        _write("notes.md", b"Rates from the 2026 filing.\n"),
        f"{FOLDER}/notes.md {_NOT_PART}",
        (),
        None,
        id="an unlisted file",
    ),
    pytest.param(
        _write("schema/claims.json", b'{\n  "rows": "one"\n}\n'),
        f"{FOLDER}/schema/claims.json {_NOT_PART}",
        (),
        None,
        id="an unlisted schema file",
    ),
    pytest.param(
        _edit("form.json", '"pricing"\n', '"pricing",\n    "layers"\n'),
        f"{FOLDER}/form.json ",
        ("layers", "twice"),
        None,
        id="a table listed twice",
    ),
    pytest.param(
        _edit("form.json", '"pricing"\n', '"pricing",\n    "Layers"\n'),
        f"{FOLDER}/form.json ",
        ("twice",),
        None,
        id="a table listed twice by case",
    ),
    pytest.param(
        _edit("form.json", '"quote_summary"\n', '"quote_summary",\n    "quote_summary"\n'),
        f"{FOLDER}/form.json ",
        ("quote_summary", "twice"),
        None,
        id="a sheet listed twice",
    ),
    pytest.param(
        _both(
            _edit("form.json", '"pricing"\n', '"pricing out"\n'),
            _rename("schema/pricing.json", "schema/pricing out.json"),
        ),
        f"{FOLDER}/form.json: schema.5: ",
        (),
        ValidationError,
        id="a table name not an identifier",
    ),
    pytest.param(
        _edit("schema/layers.json", '"name": "layer_name"', '"name": "layer name"'),
        f"{FOLDER}/schema/layers.json: ",
        ("inputs.2",),
        None,
        id="a column name not an identifier",
    ),
    pytest.param(
        _edit("schema/layers.json", '"name": "layer_name"', '"name": "layer.name"'),
        f"{FOLDER}/schema/layers.json: ",
        ("inputs.2",),
        None,
        id="a column name holding a dot",
    ),
    pytest.param(
        _rename("schema/br_perils.json", "schema/BR_Perils.json"),
        f"{FOLDER}/schema/BR_Perils.json ",
        ("lower case",),
        None,
        id="a schema file name not in lower case",
    ),
    pytest.param(
        _rename("sample/br_perils.json", "sample/BR_Perils.json"),
        f"{FOLDER}/sample/BR_Perils.json ",
        ("lower case",),
        None,
        id="a sample file name not in lower case",
    ),
    pytest.param(
        _rename("sheets/quote_summary.json", "sheets/Quote_Summary.json"),
        f"{FOLDER}/sheets/Quote_Summary.json ",
        ("lower case",),
        None,
        id="a sheet file name not in lower case",
    ),
    pytest.param(
        _write("schema/layers.json", b'{\n  "rows": "m\xffany"\n}\n'),
        f"{FOLDER}/schema/layers.json is not UTF-8",
        (),
        UnicodeDecodeError,
        id="a file not UTF-8",
    ),
    pytest.param(
        _write("schema/layers.json", b'{\n  "rows": "many",\n'),
        f"{FOLDER}/schema/layers.json is not JSON",
        (),
        json.JSONDecodeError,
        id="a file not JSON",
    ),
    pytest.param(
        _edit("schema/layers.json", '"rows": "many",\n', '"rows": "many",\n  "rows": "many",\n'),
        f"{FOLDER}/schema/layers.json ",
        ("rows", "twice"),
        None,
        id="a key given twice",
    ),
    pytest.param(
        _edit("form.json", '"version": 3,\n', '"version": 3,\n  "title": "Motor",\n'),
        f"{FOLDER}/form.json: title: ",
        (),
        ValidationError,
        id="an unknown key in the index",
    ),
    pytest.param(
        _edit(
            "schema/layers.json",
            '{"name": "limit", "type": "float"}',
            '{"name": "limit", "type": "float", "colour": "red"}',
        ),
        f"{FOLDER}/schema/layers.json: inputs.1.colour: ",
        (),
        ValidationError,
        id="an unknown key in a schema file",
    ),
    pytest.param(
        _edit(
            "schema/layers.json",
            '{"name": "limit", "type": "float"}',
            '{"name": "limit", "type": "float", "min": NaN}',
        ),
        f"{FOLDER}/schema/layers.json: inputs.1.min: ",
        ("finite number",),
        ValidationError,
        id="a range from a number that is none, which every value would keep to",
    ),
    pytest.param(
        _edit(
            "components/limits.json",
            '"chart_type": "line"\n',
            '"chart_type": "line",\n  "colour": "red"\n',
        ),
        f"{FOLDER}/components/limits.json: colour: ",
        (),
        ValidationError,
        id="an unknown key in a component file",
    ),
    pytest.param(
        _edit(_SHEET, '"height": 400,\n', '"height": 400,\n      "depth": 3,\n'),
        f"{FOLDER}/{_SHEET}: sections.0.depth: ",
        (),
        ValidationError,
        id="an unknown key in a sheet file",
    ),
    pytest.param(
        _edit(_SHEET, _CHART_AT, _CHART_AT.replace("}", ', "z": 1}')),
        f"{FOLDER}/{_SHEET}: sections.0.components.2.z: ",
        (),
        ValidationError,
        id="an unknown key in a placement",
    ),
    pytest.param(
        # A setting out of its range is the component's file's to name.
        _edit("components/layers.json", '"rows": 5\n', '"rows": 51\n'),
        f"{FOLDER}/components/layers.json: rows: ",
        (),
        ValidationError,
        id="a component's setting that does not fit",
    ),
    pytest.param(
        # One the form's own checks refuse is too.
        _edit("components/import_perils.json", '"table": "BR_Perils",', '"table": null,'),
        f"{FOLDER} is not a workbench form: components/import_perils.json: ",
        ("br_coverages/Perils/import_perils names columns but fills no table",),
        ValidationError,
        id="a component's settings the form refuses",
    ),
    pytest.param(
        # As a merge keeping two branches' columns can: the sheets would name one of them.
        _edit(
            "schema/layers.json",
            '"inputs": [\n',
            '"inputs": [\n    {"name": "limit", "type": "float"},\n',
        ),
        f"{FOLDER}/schema/layers.json: ",
        ("two columns are named limit",),
        ValidationError,
        id="two columns of one name",
    ),
    pytest.param(
        # A column is known by its name whatever its case (READ-23).
        _edit(
            "schema/layers.json",
            '"inputs": [\n',
            '"inputs": [\n    {"name": "Limit", "type": "float"},\n',
        ),
        f"{FOLDER}/schema/layers.json: ",
        ("two columns are named Limit and limit", "whatever its case"),
        ValidationError,
        id="two columns of one name by case",
    ),
    pytest.param(
        # A schema file holds no id (READ-23): one an earlier Haute wrote is refused.
        _edit("schema/layers.json", '"rows": "many",\n', '"id": "t_layers",\n  "rows": "many",\n'),
        f"{FOLDER}/schema/layers.json: id: ",
        (),
        ValidationError,
        id="a table's id",
    ),
    pytest.param(
        _edit("schema/layers.json", '{"name": "limit",', '{"id": "c_limit", "name": "limit",'),
        f"{FOLDER}/schema/layers.json: inputs.1.id: ",
        (),
        ValidationError,
        id="a column's id",
    ),
    pytest.param(
        _edit(
            "schema/quote_details.json", '{"name": "insured",', '{"name": "insured", "type": "int",'
        ),
        f"{FOLDER}/schema/quote_details.json: columns.1.type: ",
        (),
        ValidationError,
        id="quote_details given a column's type",
    ),
    pytest.param(
        _edit(
            "schema/quote_details.json",
            '{"name": "insured",',
            '{"name": "insured", "id": "qd_insured",',
        ),
        f"{FOLDER}/schema/quote_details.json: columns.1.id: ",
        (),
        ValidationError,
        id="quote_details given a column's id",
    ),
    pytest.param(
        _edit(
            "schema/quote_details.json",
            '"required": true}\n',
            '"required": true},\n    {"name": "stage", "required": true}\n',
        ),
        f"{FOLDER}/schema/quote_details.json: ",
        ("stage", "required"),
        ValidationError,
        id="quote_details given a rule on a column the app sets",
    ),
    pytest.param(
        _edit(
            "schema/quote_details.json",
            '"required": true}\n',
            '"required": true},\n    {"name": "colour", "label": "Colour"}\n',
        ),
        f"{FOLDER}/schema/quote_details.json: the file: ",
        (
            "colour is no column of quote_details: its columns are quote_reference, "
            "quote_option, quote_name",
        ),
        ValidationError,
        id="quote_details given a column Haute does not have",
    ),
    *[
        pytest.param(
            _edit(
                "schema/pricing.json",
                '"label": "Premium", ',
                f'"label": "Premium", "{key}": {value}, ',
            ),
            f"{FOLDER}/schema/pricing.json: ",
            ("premium", key),
            ValidationError,
            id=f"an output column holding {key}",
        )
        for key, value in _OUTPUT_RULES
    ],
    pytest.param(
        _write("sample/pricing.json", b'[\n  {\n    "premium": "1"\n  }\n]\n'),
        f"{FOLDER}/sample/pricing.json {_NO_INPUT}",
        (),
        None,
        id="a sample file for an output table",
    ),
    pytest.param(
        _write("sample/claims.json", b'[\n  {\n    "paid": "1"\n  }\n]\n'),
        f"{FOLDER}/sample/claims.json {_NO_INPUT}",
        (),
        None,
        id="a sample file for a table the schema does not hold",
    ),
    pytest.param(
        _write("sample/layers.json", b"[]\n"),
        f"{FOLDER}/sample/layers.json: ",
        (),
        ValidationError,
        id="an empty sample file",
    ),
    pytest.param(
        _edit("sample/layers.json", '"limit": "1000000"', '"limit": 1000000'),
        f"{FOLDER}/sample/layers.json: 1.limit",
        (),
        ValidationError,
        id="a sample cell that is a number",
    ),
    pytest.param(
        _edit("sample/layers.json", '"limit": "1000000"', '"limit": null'),
        f"{FOLDER}/sample/layers.json: 1.limit",
        (),
        ValidationError,
        id="a sample cell that is null",
    ),
    pytest.param(
        _edit("form.json", '"version": 3,', '"version": 1,'),
        f"{FOLDER}/form.json is version 1: this Haute reads version 3, which keeps each "
        "component in components/ and gives each table its inputs and outputs",
        (),
        None,
        id="version 1",
    ),
    pytest.param(
        # As an earlier Haute wrote it: a layout file beside its sheet's, no component file.
        _both(
            _edit("form.json", '"version": 3,', '"version": 1,'),
            _write("sheets/br_coverages.layout.json", b"{}\n"),
            _delete("components/limits.json"),
        ),
        f"{FOLDER}/form.json is version 1: this Haute reads version 3, which keeps each "
        "component in components/ and gives each table its inputs and outputs",
        (),
        None,
        id="version 1 with its layout files",
    ),
    pytest.param(
        # As the Haute before tables of inputs and outputs wrote it: each table a role and
        # its columns in one list.
        _both(
            _edit("form.json", '"version": 3,', '"version": 2,'),
            _write("schema/pricing.json", _VERSION_2_TABLE),
        ),
        f"{FOLDER}/form.json is version 2: this Haute reads version 3, which gives each table "
        "its inputs and outputs",
        (),
        None,
        id="version 2",
    ),
    pytest.param(
        _edit("form.json", '"version": 3,', '"version": 4,'),
        f"{FOLDER}/form.json is version 4: this Haute reads version 3, and a later Haute "
        "wrote this one",
        (),
        None,
        id="version 4",
    ),
    pytest.param(
        # A table's file as version 2 wrote it, in a folder claiming version 3.
        _write("schema/pricing.json", _VERSION_2_TABLE),
        f"{FOLDER}/schema/pricing.json: role: ",
        ("Extra inputs are not permitted",),
        ValidationError,
        id="a version 2 table file",
    ),
    pytest.param(
        _edit(_SHEET, '"x": 760, "y": 16,', '"x": 760.5, "y": 16,'),
        f"{FOLDER}/{_SHEET}: sections.0.components.2.x: ",
        (),
        ValidationError,
        id="a placement's number not whole",
    ),
    pytest.param(
        _edit(_SHEET, '"w": 480, "h": 280}', '"w": 0, "h": 280}'),
        f"{FOLDER}/{_SHEET}: sections.0.components.2.w: ",
        (),
        ValidationError,
        id="a placement's width under 1",
    ),
    pytest.param(
        _edit("form.json", '"quote_details",\n', '"cover",\n    "quote_details",\n'),
        f"{FOLDER}/form.json",
        ("quote_details",),
        None,
        id="an index not leading with quote_details",
    ),
]


@pytest.mark.parametrize(("change", "starts", "says", "cause"), READ_REFUSALS)
def test_a_folder_that_cannot_be_read_as_a_form_is_refused_naming_the_file_and_the_place(
    project: Path,
    change: Callable[[Path], None],
    starts: str,
    says: tuple[str, ...],
    cause: type[BaseException] | None,
) -> None:
    write_form(project, FORM)
    change(form_folder(project))

    error = refusal(project)

    assert error.message.startswith(starts), error.message
    for fragment in says:
        assert fragment in error.message, error.message
    if cause is not None:
        assert isinstance(error.__cause__, cause)


def test_a_column_written_under_an_identity_name_is_the_table_s_own_and_named_a_clash(
    project: Path,
) -> None:
    write_form(project, FORM)
    # Written by hand at the head of a table's file, under a name Haute keeps for the quote's
    # identity: read, it is the table's own column, which keeps the identity from leading the
    # table (READ-23), a clash the schema's problems name rather than a file refused.
    _edit(
        "schema/layers.json",
        '"inputs": [\n',
        '"inputs": [\n    {"name": "quote_reference", "type": "int"},\n',
    )(form_folder(project))
    edited = on_disk(form_folder(project))

    spec = read_form_document(config(project)).spec

    layers = next(table for table in spec.data_schema.tables if table.name == "layers")
    assert [(item.name, item.type) for item in layers.columns] == [
        ("quote_reference", "int"),
        ("layer", "int"),
        ("limit", "float"),
        ("layer_name", "str"),
    ]
    assert identity_clashes(spec) == [
        "layers.quote_reference has a name Haute keeps for the quote's identity in every "
        "table: rename it, and the table takes quote_reference and quote_option at the next "
        "save"
    ]
    # Written back as it was.
    assert form_files(spec, form_folder(project)) == edited


def test_two_index_entries_differing_only_in_case_name_the_table(project: Path) -> None:
    write_form(project, FORM)
    _edit("form.json", '"pricing"\n', '"pricing",\n    "Layers"\n')(form_folder(project))

    assert "layers" in refusal(project).message.casefold()


#: Each key that says what a thing is, by file and place in it, and the place the refusal
#: names (in a component's file without its kind, which is no place in it).
REQUIRED_KEYS = [
    ("form.json", ("version",), "version"),
    ("form.json", ("name",), "name"),
    ("form.json", ("schema",), "schema"),
    ("form.json", ("sheets",), "sheets"),
    ("schema/policy.json", ("rows",), "rows"),
    ("schema/policy.json", ("inputs", 0, "name"), "inputs.0.name"),
    ("schema/policy.json", ("inputs", 0, "type"), "inputs.0.type"),
    ("schema/pricing.json", ("outputs", 0, "name"), "outputs.0.name"),
    ("schema/pricing.json", ("outputs", 0, "type"), "outputs.0.type"),
    (_SHEET, ("title",), "title"),
    (_SHEET, ("width",), "width"),
    (_SHEET, ("sections",), "sections"),
    (_SHEET, ("sections", 0, "title"), "sections.0.title"),
    (_SHEET, ("sections", 0, "height"), "sections.0.height"),
    (_SHEET, ("sections", 0, "components"), "sections.0.components"),
    # A component is placed by its name.
    *[
        (_SHEET, ("sections", 0, "components", 0, key), f"sections.0.components.0.{key}")
        for key in ("component", "x", "y", "w", "h")
    ],
    # A component's file without its kind: no kind's model can read it.
    ("components/policy.json", ("type",), "the file"),
]


@pytest.mark.parametrize(
    ("path", "key", "place"),
    [pytest.param(*entry, id=f"{entry[0]}: {entry[2]}") for entry in REQUIRED_KEYS],
)
def test_a_file_without_a_key_that_says_what_a_thing_is_is_refused(
    project: Path, path: str, key: tuple[Any, ...], place: str
) -> None:
    write_form(project, FORM)

    def without(data: Any) -> None:
        for step in key[:-1]:
            data = data[step]
        del data[key[-1]]

    _edit_json(path, without)(form_folder(project))
    error = refusal(project)

    assert error.message.startswith(f"{FOLDER}/{path}: {place}: "), error.message
    assert isinstance(error.__cause__, ValidationError)
    if path.startswith("components/"):
        assert "'type'" in error.message, error.message
    else:
        assert error.message.endswith("Field required"), error.message


def test_a_section_or_sheet_too_small_for_a_component_is_grown_on_read_and_said(
    project: Path,
) -> None:
    write_form(project, FORM)
    folder = form_folder(project)
    # A merge or a hand edit leaves the Chart below its section's foot and past its sheet.
    replace_in(
        folder / _SHEET,
        _CHART_AT,
        '{"component": "limits", "x": 900, "y": 200, "w": 480, "h": 280}',
    )
    edited = on_disk(folder)

    document = read_form_document(config(project))

    sheet = document.spec.pages[0]
    assert (sheet.sections[0].height, sheet.width) == (480, 1380)
    assert len(document.repairs) == 2
    for said, grown in zip(document.repairs, ("Cover", "BR Coverages"), strict=True):
        assert grown in said and "Limits" in said, said
    assert "400" in document.repairs[0] and "480" in document.repairs[0]
    assert "1280" in document.repairs[1] and "1380" in document.repairs[1]
    # The files are left as they were until the form is saved.
    assert on_disk(folder) == edited


def _link_directory(target: Path, link: Path) -> None:
    """A directory link anyone can make: a junction on Windows, a symlink elsewhere."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def test_a_link_in_the_form_folder_to_a_folder_outside_the_project_is_refused(
    tmp_path: Path,
) -> None:
    project = tmp_path / "p"
    enable(project)
    write_form(project, FORM)
    outside = tmp_path / "o"
    shutil.move(form_folder(project) / "schema", outside)
    _link_directory(outside, form_folder(project) / "schema")

    error = refusal(project)

    assert error.message.startswith(f"{FOLDER}/schema "), error.message
    assert "link" in error.message or "junction" in error.message, error.message


# -- Names the folder cannot hold --------------------------------------------------------


def _renamed_in_place(table: str, name: str, column: str = "") -> Callable[[dict[str, Any]], None]:
    """A change renaming a table, or a column of it, as the editor does: every use of the old
    name and the sample's keys take the new one, so the name is all that is wrong."""
    return lambda form: form.update(renamed(form, table, name, column))


NAME_REFUSALS = [
    pytest.param(
        lambda form: form["schema"]["tables"].append(
            {
                "name": "Layers",
                "rows": "many",
                "inputs": [column("row_number", "int", index="numbered")],
            }
        ),
        ("layers", "Layers"),
        id="two tables of one name by case",
    ),
    pytest.param(
        lambda form: table_of(form, "layers")["inputs"].append(column("limit", "float")),
        ("layers", "limit"),
        id="two columns of one name",
    ),
    pytest.param(
        _renamed_in_place("layers", "cover layers"),
        ("cover layers",),
        id="a table name not an identifier",
    ),
    pytest.param(
        _renamed_in_place("layers", "2nd_name", "layer_name"),
        ("2nd_name",),
        id="a column name not an identifier",
    ),
    pytest.param(_renamed_in_place("policy", "con"), ("con",), id="con as a table"),
    pytest.param(_renamed_in_place("policy", "COM1"), ("COM1",), id="COM1 as a table"),
    pytest.param(
        lambda form: form["pages"][1].update(title="con"), ("con",), id="con as a sheet's name"
    ),
    pytest.param(
        lambda form: form["pages"][1].update(title="COM1"), ("COM1",), id="COM1 as a sheet's name"
    ),
    pytest.param(
        lambda form: form["pages"][1].update(title="!!!"),
        ("!!!",),
        id="a title of no letters or digits",
    ),
    pytest.param(
        # Retitled in the editor, which holds the id the sheet was read with.
        lambda form: form["pages"][1].update(id="quote_summary", title="br-coverages"),
        ("BR Coverages", "br-coverages"),
        id="two titles of one name",
    ),
    # A component's name names its file: in lower case, so one other component's whatever
    # its case, wherever each sits.
    pytest.param(
        lambda form: widget_of(form, PERILS_GRID).update(name="layers"),
        ("layers",),
        id="two components of one name",
    ),
    pytest.param(
        lambda form: widget_of(form, PERILS_GRID).update(name="Layers"),
        ("layers", "Layers"),
        id="two components of one name by case",
    ),
    pytest.param(
        lambda form: widget_of(form, LIMITS_CHART).update(name="limit lines"),
        ("limit lines",),
        id="a component name not an identifier",
    ),
    pytest.param(
        lambda form: widget_of(form, LIMITS_CHART).update(name="con"),
        ("con",),
        id="con as a component's name",
    ),
    pytest.param(
        lambda form: widget_of(form, LIMITS_CHART).update(name="COM1"),
        ("COM1",),
        id="COM1 as a component's name",
    ),
    # The sample holds input tables' rows alone: the editor drops a table's rows as it loses
    # its last input, so a form still holding them is refused, never saved without them.
    pytest.param(
        lambda form: form["sample"].update(pricing=[{}]),
        ("pricing",),
        id="sample rows of a table of outputs alone",
    ),
]


@pytest.mark.parametrize(("change", "named"), NAME_REFUSALS)
def test_a_name_the_folder_cannot_hold_is_refused_naming_it_and_nothing_is_written(
    tmp_path: Path, change: Callable[[dict[str, Any]], None], named: tuple[str, ...]
) -> None:
    form = copy.deepcopy(FORM)
    change(form)
    target = tmp_path / "w" / "rating" / "workbench"

    with pytest.raises(FormFolderNameError) as caught:
        folder_files(spec_of(form), target)

    error = caught.value
    assert isinstance(error, WorkbenchFormError)
    assert len(error.problems) == 1, error.problems
    for name in named:
        assert _word(name).search(error.problems[0]), error.problems
    assert error.problems[0] in error.message
    assert not (tmp_path / "w").exists()


def test_every_name_the_folder_cannot_hold_is_listed(tmp_path: Path) -> None:
    form = renamed(FORM, "policy", "con")
    table_of(form, "layers")["inputs"].append(column("limit", "float"))
    form["pages"][1]["title"] = "COM1"
    widget_of(form, LIMITS_CHART)["name"] = "lpt1"

    with pytest.raises(FormFolderNameError) as caught:
        folder_files(spec_of(form), tmp_path / "w")

    problems = caught.value.problems
    assert len(problems) == 4, problems
    for name in ("con", "limit", "COM1", "lpt1"):
        assert any(_word(name).search(problem) for problem in problems), (name, problems)
    for problem in problems:
        assert problem in caught.value.message


#: A component whose file's path is longer than any other of the blank form's.
_LONG_NAME = "Heading_Named_At_Some_Length"


@pytest.mark.parametrize(
    ("component", "longest"),
    [
        pytest.param(None, "schema/transaction_details.json", id="a schema file"),
        # Named in capitals, its file is its name in lower case, as long.
        pytest.param(_LONG_NAME, f"components/{_LONG_NAME.lower()}.json", id="a component's file"),
    ],
)
def test_a_file_whose_full_path_would_pass_240_characters_is_refused(
    tmp_path: Path, component: str | None, longest: str
) -> None:
    spec = blank_form("m")
    if component is not None:
        data = spec.model_dump(mode="json")
        data["pages"][0]["sections"][0]["widgets"].append(
            {"id": "heading", "name": component, "type": "heading", **place(0, 0, 160, 40)}
        )
        spec = FormSpec.model_validate(data)
    anchor = Path(tmp_path.anchor)
    overhead = len(str(anchor / "f" / longest)) - 1

    def folder(length: int) -> Path:
        """A folder, never made, in which *longest*'s full path is *length* characters."""
        return anchor / ("f" * (length - overhead))

    assert len(str(folder(240) / longest)) == 240
    files = folder_files(spec, folder(240))
    assert max(files, key=len) == longest
    assert sorted(files) == sorted(
        {
            "form.json",
            "schema/quote_details.json",
            "schema/transaction_details.json",
            "sheets/sheet_1.json",
            longest,
        }
    )
    with pytest.raises(FormFolderNameError) as caught:
        folder_files(spec, folder(241))
    assert len(caught.value.problems) == 1
    assert longest in caught.value.problems[0]
    assert "240" in caught.value.problems[0]


@pytest.mark.parametrize(
    ("title", "name"),
    [
        ("BR Coverages", "br_coverages"),
        ("Sheet 1", "sheet_1"),
        ("  Quote & Summary!  ", "quote_summary"),
        ("Motor--2026__rates", "motor_2026_rates"),
        ("Équipe 2", "quipe_2"),
        ("!!!", ""),
        ("a" * 70, "a" * 64),
        # At most 64 characters, and still none at either end.
        ("x" * 63 + " y", "x" * 63),
    ],
)
def test_a_sheet_s_name_is_its_title_in_lower_case_ascii_runs_of_anything_else_one_underscore(
    title: str, name: str
) -> None:
    assert sheet_name(title) == name


# -- The lock, and a writer that takes none -----------------------------------------------


#: A reader in another process: it says when it starts reading, then answers the revision
#: and the form it read.
READER = """
import json
import sys
from pathlib import Path

from haute._workbench_config import read_workbench_config
from haute._workbench_folder import read_form_document

config = read_workbench_config(Path(sys.argv[1]))
print("reading", flush=True)
document = read_form_document(config)
print(json.dumps({"revision": document.revision, "form": document.spec.model_dump(mode="json")}))
"""


def _first_line(process: subprocess.Popen[str], timeout: float) -> str:
    said: list[str] = []
    assert process.stdout is not None
    stdout = process.stdout
    listener = context_thread(lambda: said.append(stdout.readline()), daemon=True)
    listener.start()
    listener.join(timeout)
    return said[0] if said else ""


def test_a_reader_in_another_process_waits_on_a_save_and_reads_the_saved_form_whole(
    project: Path,
) -> None:
    folder = form_folder(project)
    before = write_form(project, FORM)
    region = renamed(FORM, "policy", "region", "state")
    after = files_of(region, project)
    # The rename writes six files; read between the first and the second, the form would
    # hold an Import naming a column the schema does not hold yet.
    order = changes(before, after)[0]
    assert order[0] == "components/import_perils.json" and len(order) == 6
    first_written = threading.Event()
    finish = threading.Event()

    def save() -> None:
        with form_folder_lock(project):
            write_files(folder, {order[0]: after[order[0]]})
            first_written.set()
            finish.wait(timeout=60)
            write_files(folder, {path: after[path] for path in order[1:]})

    writer = context_thread(save)
    writer.start()
    reader: subprocess.Popen[str] | None = None
    try:
        assert first_written.wait(timeout=30)
        reader = subprocess.Popen(
            [sys.executable, "-c", READER, str(project)],
            cwd=project,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        started = _first_line(reader, timeout=60)
        if started.strip() != "reading":
            reader.kill()
            _, err = reader.communicate(timeout=30)
            pytest.fail(f"the reader did not start reading: {started!r} {err}")
        time.sleep(0.5)
        # Paused between the save's first and second file, the reader waits on the lock.
        assert reader.poll() is None
        finish.set()
        out, err = reader.communicate(timeout=120)
    finally:
        finish.set()
        writer.join(timeout=60)
        if reader is not None and reader.poll() is None:
            reader.kill()
            reader.communicate(timeout=30)

    assert reader.returncode == 0, err
    answer = json.loads(out)
    assert answer["revision"] == folder_revision(after, params_of(project))
    assert answer["form"] == spec_of(region).model_dump(mode="json")


def test_the_form_folder_s_lock_is_the_project_s_own_however_its_path_is_spelt(
    tmp_path: Path,
) -> None:
    project = tmp_path / "p"
    project.mkdir()
    other = tmp_path / "q"
    other.mkdir()
    held = threading.Event()
    done = threading.Event()

    def hold() -> None:
        with form_folder_lock(project):
            held.set()
            done.wait(timeout=30)

    holder = context_thread(hold)
    holder.start()
    try:
        assert held.wait(timeout=30)
        spellings = [project, tmp_path / "p" / ".." / "p"]
        if os.name == "nt":
            spellings.append(Path(str(project).upper()))
        for spelling in spellings:
            lock = form_folder_lock(spelling)
            assert lock.acquire(timeout=0.2) is False, spelling
        # Another project's lock is its own.
        lock = form_folder_lock(other)
        assert lock.acquire(timeout=5) is True
        lock.release()
    finally:
        done.set()
        holder.join(timeout=30)


def test_a_read_that_a_lockless_writer_changes_reads_again_and_answers_one_side_whole(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = form_folder(project)
    before = write_form(project, FORM)
    region = renamed(FORM, "policy", "region", "state")
    after = files_of(region, project)
    order = changes(before, after)[0]
    listings: list[dict[str, Any]] = []
    listing = _workbench_folder._listing

    def listed(config: WorkbenchConfig) -> dict[str, Any]:
        if len(listings) == 1:
            # ... and finishes before the read lists the folder again, the read having taken
            # the first file new and the rest old.
            write_files(folder, {path: after[path] for path in order[1:]})
        found = listing(config)
        listings.append(found)
        if len(listings) == 1:
            # A writer that takes no lock, git outside Haute say, starts once the read has
            # listed the folder ...
            write_files(folder, {order[0]: after[order[0]]})
        return found

    monkeypatch.setattr(_workbench_folder, "_listing", listed)
    document = read_form_document(config(project))

    assert len(listings) == 4
    assert document.revision == folder_revision(after, params_of(project))
    assert document.spec == spec_of(region)


@pytest.mark.parametrize("tries_changed", [2, 3])
def test_a_folder_that_changes_on_each_of_three_tries_is_refused(
    project: Path, monkeypatch: pytest.MonkeyPatch, tries_changed: int
) -> None:
    write_form(project, FORM)
    sample = form_folder(project) / "sample" / "policy.json"
    listings: list[dict[str, Any]] = []
    listing = _workbench_folder._listing

    def listed(config: WorkbenchConfig) -> dict[str, Any]:
        found = listing(config)
        listings.append(found)
        # Each try starts with a listing, after which a writer that takes no lock grows a file.
        if len(listings) % 2 == 1 and len(listings) // 2 < tries_changed:
            grow(sample)
        return found

    monkeypatch.setattr(_workbench_folder, "_listing", listed)

    if tries_changed == 3:
        error = refusal(project)
        assert error.message == f"{FOLDER} changed while it was being read: try again"
        assert len(listings) == 6
    else:
        # Changed on two tries, the third reads it.
        document = read_form_document(config(project))
        assert document.revision == folder_revision(
            on_disk(form_folder(project)), params_of(project)
        )
        assert document.spec == spec_of(FORM)
        assert len(listings) == 6


# -- The golden folder -------------------------------------------------------------------


def golden_files() -> dict[str, bytes]:
    return on_disk(GOLDEN)


def test_the_golden_folder_is_the_test_project_s_form_byte_for_byte(project: Path) -> None:
    golden = golden_files()

    assert sorted(golden) == FORM_FILES
    for path, data in golden.items():
        assert b"\r" not in data, path
    assert files_of(FORM, project) == golden


def test_the_golden_folder_reads_as_the_test_project_s_form(project: Path) -> None:
    shutil.copytree(GOLDEN, project / FOLDER)

    document = read_form_document(config(project))

    assert document.spec.model_dump(mode="json") == spec_of(FORM).model_dump(mode="json")
    assert document.revision == folder_revision(golden_files(), params_of(project))
    assert document.repairs == ()


@pytest.mark.parametrize("match", ["all", "any"])
def test_a_show_when_giving_both_match_and_at_least_is_refused(match: str) -> None:
    """Either says how many conditions must hold; ``all`` written out is given too."""
    from pydantic import ValidationError

    from haute._workbench_folder_files import ShowWhenFile

    with pytest.raises(ValidationError, match="gives both match and at_least"):
        ShowWhenFile.model_validate({"match": match, "at_least": 1, "conditions": []})


def test_a_show_when_leaving_match_out_counts_its_at_least() -> None:
    from haute._workbench_folder_files import ShowWhenFile

    assert ShowWhenFile.model_validate({"at_least": 2, "conditions": []}).counted == 2
    assert ShowWhenFile.model_validate({"conditions": []}).counted == "all"
