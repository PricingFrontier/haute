"""Workbench test projects (specs/workbench): a pipeline file whose folder holds the form
folder, the ``[workbench]`` table, and a form written as its folder's files, as the editor
writes them."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from haute._config_validation import FORM_GIVEN_KEYS
from haute._types import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
from haute._workbench_change import ChargeLine, EntryCharge
from haute._workbench_folder import folder_files
from haute._workbench_form import (
    QUOTE_DETAILS_NAME,
    FormSpec,
    details_home,
    with_own_tables,
)
from haute._workbench_tables import WorkbenchTables, output_tables, parse_workbench_tables
from haute._workbench_transaction import TRANSACTION_NAME

#: Where a test project's pipeline is, and so its form folder.
PIPELINE = "rating/main.py"
FORM = "rating/workbench"
PIPELINE_SOURCE = 'import haute\n\npipeline = haute.Pipeline("x")\n'


def database_docs(page: str) -> str:
    """The docs' *page* on the quotes' database, by its file's name, as written."""
    folder = Path(__file__).parents[1] / "docs/workbench-deployment/database"
    return (folder / f"{page}.md").read_text(encoding="utf-8")


def reading_quotes() -> str:
    """The docs' page on reading the quotes a database holds, as written."""
    return database_docs("reading-quotes")


def documented_sql(
    heading: str, backend: str = "sqlserver", page: str = "reading-quotes"
) -> list[str]:
    """Each statement under *heading* of the docs' *page* on the quotes' database, as printed, with
    *backend*'s own way to read JSON, and to begin a query that follows its own rows, put where the
    page says they go."""
    under = rf"^## {re.escape(heading)}\n(.*?)^## "
    [section] = re.findall(under, database_docs(page), re.M | re.S)
    queries = re.findall(r"^ *```sql\n(.*?);\n *```", section, re.M | re.S)
    named = {"postgresql": "PostgreSQL", "sqlite": "SQLite"}.get(backend)
    if named is not None:
        for read in re.findall(rf"^\| \*\*{named}\*\* \| `(.*)` \|$", section, re.M):
            queries = [re.sub(r"CAST\(JSON_VALUE\(.*\) AS FLOAT\)", read, each) for each in queries]
        for begins in re.findall(rf"On {named}, write `(.*)` in place of `WITH`", section):
            queries = [re.sub(r"^WITH\b", begins, each) for each in queries]
    return queries


def write_pipeline(project: Path) -> None:
    """The project's pipeline file, whose folder holds the form folder."""
    path = project / PIPELINE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(PIPELINE_SOURCE, encoding="utf-8")


def enable(project: Path, table: str = "[workbench]\nenabled = true\n") -> None:
    """A ``haute.toml`` naming the project's pipeline, with *table*, and the pipeline file."""
    write_pipeline(project)
    (project / "haute.toml").write_text(
        f'[project]\nname = "x"\npipeline = "{PIPELINE}"\n\n{table}', encoding="utf-8"
    )


def form_folder(project: Path) -> Path:
    return project / FORM


def form_files(spec: FormSpec | dict[str, Any], folder: Path) -> dict[str, bytes]:
    """The files of *spec*'s folder at *folder*, as a save writes them."""
    form = spec if isinstance(spec, FormSpec) else FormSpec.model_validate(spec)
    return folder_files(with_own_tables(form), folder)


def write_files(folder: Path, files: dict[str, bytes]) -> None:
    for relative, data in files.items():
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def write_form(project: Path, spec: FormSpec | dict[str, Any]) -> dict[str, bytes]:
    """*spec* written as the project's form folder; its files, as written."""
    folder = form_folder(project)
    files = form_files(spec, folder)
    write_files(folder, files)
    return files


def without_form_tables(graph: PipelineGraph) -> PipelineGraph:
    """*graph* as the editor holds it and save writes it: its workbench nodes, its submodels'
    too, holding none of what they are given from the form where the pipeline runs
    (``FORM_GIVEN_KEYS``)."""
    nodes = [
        node.model_copy(
            update={
                "data": node.data.model_copy(
                    update={
                        "config": {
                            key: value
                            for key, value in node.data.config.items()
                            if key not in FORM_GIVEN_KEYS.get(node.data.nodeType, frozenset())
                        }
                    }
                )
            }
        )
        for node in graph.nodes
    ]
    submodels = graph.submodels and {
        name: definition.model_copy(update={"graph": without_form_tables(definition.graph)})
        for name, definition in graph.submodels.items()
    }
    return graph.model_copy(update={"nodes": nodes, "submodels": submodels})


#: What a pipeline answers of Haute's ``transaction_details`` where what a quote charges is not
#: what a test is about: no quote is marked final without it.
AMOUNTS: dict[str, float] = {"full_term_premium": 500.0, "fee": 0.0}


def with_amounts(
    graph: PipelineGraph, source: str, frame: str, *others: str, code: str | None = None
) -> PipelineGraph:
    """*graph* with a node filling :data:`AMOUNTS`, read from the one row of *frame* of its
    Workbench Input *source*, and its Workbench Output holding their table; or filling what
    *code* selects, from that frame and *others*."""
    table = next(
        table for table in output_tables(tables_form([])) if table.name == TRANSACTION_NAME
    )
    [output] = [n for n in graph.nodes if n.data.nodeType is NodeType.WORKBENCH_OUTPUT]
    config = output.data.config
    if not any(held["name"] == TRANSACTION_NAME for held in config["tables"]):
        config["tables"] = [table.model_dump(mode="json"), *config["tables"]]
    filled = ", ".join(f"{name}=pl.lit({json.dumps(value)})" for name, value in AMOUNTS.items())
    node = GraphNode(
        id="amounts",
        data=NodeData(
            label="amounts",
            nodeType=NodeType.POLARS,
            config={"code": code or f"df = {frame}.select({filled})"},
        ),
    )
    edges = [
        *(
            GraphEdge(id=f"amounts_in_{port}", source=source, target="amounts", sourceHandle=port)
            for port in (frame, *others)
        ),
        GraphEdge(id="amounts_out", source="amounts", target=output.id, targetHandle=table.port),
    ]
    nodes = [each for each in graph.nodes if each is not output]
    return graph.model_copy(
        update={"nodes": [*nodes, node, output], "edges": [*graph.edges, *edges]}
    )


def entry_rows(details: Mapping[str, Any], **charged: Any) -> dict[str, list[dict[str, Any]]]:
    """The rows of Haute's two tables, as sheets hold them, of an entry holding *details*, each
    in the table that holds it (:func:`haute._workbench_form.details_home`), and *charged* typed
    of its charges; a table left with nothing has none."""
    rows: dict[str, dict[str, Any]] = {QUOTE_DETAILS_NAME: {}, TRANSACTION_NAME: {}}
    for name, value in details.items():
        rows[details_home(name)][name] = value
    rows[TRANSACTION_NAME].update(charged)
    return {name: [row] for name, row in rows.items() if row}


def entry_parts(details: Mapping[str, Any], **charged: Any) -> dict[str, dict[str, Any]]:
    """The same as a request holds them, each table's one row an object."""
    return {name: row for name, [row] in entry_rows(details, **charged).items()}


def charge_of(premium: float | None, fee: float | None = 0.0) -> EntryCharge:
    """What a pricing answers of a new quote charged *premium* and *fee*."""

    def line(amount: float | None) -> ChargeLine:
        return ChargeLine(before=None, after=amount, worked_out=amount, why=None, charged=amount)

    return EntryCharge(
        kind="quote",
        rates_basis=None,
        rating_date=None,
        days=None,
        days_left=None,
        premium=line(premium),
        premium_override=None,
        reason=None,
        fee=line(fee),
        total=None if premium is None or fee is None else premium + fee,
        term=[],
        other=None,
        changed=[],
        notices=[],
    )


def held_tables(graph: PipelineGraph) -> WorkbenchTables:
    """The tables, sample and response tables *graph*'s workbench nodes hold, as a run gives
    them from a form defining them: for a graph a test builds holding them, written as save
    writes it (:func:`without_form_tables`) and read back."""
    inputs = next(
        (n.data.config for n in graph.nodes if n.data.nodeType is NodeType.WORKBENCH_INPUT), {}
    )
    outputs = next(
        (n.data.config for n in graph.nodes if n.data.nodeType is NodeType.WORKBENCH_OUTPUT), {}
    )
    return WorkbenchTables(
        parse_workbench_tables(inputs.get("tables", []), owner="Workbench Input"),
        inputs.get("sample", {}),
        parse_workbench_tables(outputs.get("tables", []), owner="Workbench Output"),
    )


#: A column as :func:`form_table` takes it: its name and type, or the column itself.
FormColumn = tuple[str, str] | dict[str, Any]

#: The index Haute gives a many-row input table until it is renamed (specs/workbench).
ROW_NUMBER = "row_number"


def form_table(
    name: str,
    *inputs: FormColumn,
    outputs: Sequence[FormColumn] = (),
    many: bool = False,
    index: str | None = ROW_NUMBER,
) -> dict[str, Any]:
    """A schema table of a form, known by its *name*: its *inputs*, which an underwriter
    types, and its *outputs*, which pricing fills, each column by its name and type or as
    the column itself. A many-row table leads with its index, *index*, an Integer numbering
    its rows, as the editor gives it one: its outputs while it has outputs and no inputs,
    else its inputs. None gives none, for columns holding their own."""
    columns = [_form_column(column) for column in inputs]
    produced = [_form_column(column) for column in outputs]
    if many and index is not None:
        numbered = {"name": index, "type": "int", "index": "numbered"}
        if produced and not columns:
            produced = [numbered, *produced]
        else:
            columns = [numbered, *columns]
    return {
        "name": name,
        "rows": "many" if many else "one",
        "inputs": columns,
        "outputs": produced,
    }


def _form_column(column: FormColumn) -> dict[str, Any]:
    if isinstance(column, dict):
        return dict(column)
    name, kind = column
    return {"name": name, "type": kind}


def tables_form(
    tables: list[dict[str, Any]],
    sample: dict[str, Any] | None = None,
    *,
    name: str = "x",
    previous: dict[str, Any] | None = None,
) -> FormSpec:
    """A form of one blank sheet whose schema holds *tables* (:func:`form_table`), with
    *sample* by table and column name, each value as typed, the version it changes,
    *previous*, when it is an MTA or a cancellation, and Haute's ``quote_details``."""
    return with_own_tables(
        FormSpec.model_validate(
            {
                "version": 1,
                "name": name,
                "schema": {"tables": tables},
                "pages": [
                    {
                        "id": "p",
                        "title": "Sheet 1",
                        "width": 1280,
                        "sections": [{"id": "s", "title": "s", "height": 120, "widgets": []}],
                    }
                ],
                "sample": sample or {},
                "previous": previous,
            }
        )
    )


def on_sheets(
    form: FormSpec, *shown: tuple[str, Sequence[str], Mapping[str, Any] | None]
) -> FormSpec:
    """*form*, whose sheet is blank, with a component on it for each of *shown*: the table it is
    of, the columns of that it shows and the condition it shows on, None for always, or its whole
    ``show_when``."""
    spec = form.model_dump(mode="json", by_alias=True)
    many = {table["name"] for table in spec["schema"]["tables"] if table["rows"] == "many"}
    [section] = spec["pages"][0]["sections"]
    section["height"] = 120 * len(shown)
    section["widgets"] = [
        {
            "id": f"w_{at}",
            "name": f"w_{at}",
            "type": "tableInput" if table in many else "collection",
            **{"x": 0, "y": at * 120, "w": 400, "h": 100},
            "fields": [{"table": table, "column": name} for name in columns],
            "show_when": (
                condition
                if condition is not None and "match" in condition
                else {"match": "all", "conditions": [] if condition is None else [condition]}
            ),
        }
        for at, (table, columns, condition) in enumerate(shown)
    ]
    return FormSpec.model_validate(spec)


def with_details(form: FormSpec, *columns: Mapping[str, Any]) -> FormSpec:
    """*form* with *columns* the project adds to ``transaction_details``' inputs."""
    spec = form.model_dump(mode="json", by_alias=True)
    [own] = [t for t in spec["schema"]["tables"] if t["name"] == "transaction_details"]
    own["inputs"].extend(columns)
    return FormSpec.model_validate(spec)


def workbench_project(
    project: Path,
    tables: list[dict[str, Any]],
    sample: dict[str, Any] | None = None,
    *,
    pipeline: str = "main.py",
    previous: dict[str, Any] | None = None,
) -> FormSpec:
    """*project* made a workbench project: a ``haute.toml`` naming *pipeline*, its workbench
    enabled, a repository, the pipeline file when it has none yet, and the form folder beside
    it holding :func:`tables_form` of *tables*, *sample* and *previous*, which it answers."""
    (project / ".git").mkdir(exist_ok=True)
    (project / "haute.toml").write_text(
        f'[project]\nname = "x"\npipeline = "{pipeline}"\n\n[workbench]\nenabled = true\n',
        encoding="utf-8",
    )
    pipeline_file = project / pipeline
    if not pipeline_file.exists():
        pipeline_file.parent.mkdir(parents=True, exist_ok=True)
        pipeline_file.write_text(PIPELINE_SOURCE, encoding="utf-8")
    spec = tables_form(tables, sample, previous=previous)
    folder = pipeline_file.parent / "workbench"
    if folder.exists():
        import shutil

        shutil.rmtree(folder)
    write_files(folder, folder_files(spec, folder))
    return spec
