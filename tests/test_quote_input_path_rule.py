"""A Quote Input reads a JSON or XML file, and nothing else (specs/io-layer, specs/deploy).

Its ``path`` is a ``.json``, ``.jsonl``, ``.ndjson`` or ``.xml`` file, or empty while none
is chosen. Any other path is refused by name at the one validation boundary
(``validate_node_config``), so a save, a run, a deploy and a load meet the same refusal,
and the editor's Recover settings clears the path alone, keeping the node's tables.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from haute._builders import _build_node_fn
from haute._config_validation import validate_node_config
from haute._node_config_recovery import reconcile_config
from haute._pipeline_recovery import load_pipeline_editor_document
from haute._project_context import current_project
from haute._types import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
from haute.codegen import graph_to_code_multi
from haute.deploy._config import DeployConfig, resolve_config
from haute.errors import NodeConfigError, RequestRefusedError
from haute.routes._save_pipeline import SavePipelineService
from tests._project import use_project
from tests.conftest import make_output_config

TABLES: list[dict[str, Any]] = [
    {
        "path": "$[:]",
        "label": "quote",
        "emit": True,
        "columns": [
            {
                "name": "quote_id",
                "path": "$[:].quote_id",
                "type": "int",
                "status": "Confirmed",
                "selected": True,
            }
        ],
    }
]

#: Paths a Quote Input refuses: a flat file, and one with no suffix at all.
REFUSED = ["data/quotes.csv", "data/quotes.parquet", "data/quotes", "quotes.json.gz"]


def _quote_input(path: str) -> GraphNode:
    return GraphNode(
        id="quote_input",
        data=NodeData(
            label="quote_input",
            nodeType=NodeType.API_INPUT,
            config={"path": path, "tables": TABLES},
        ),
    )


def _refusal(path: str) -> str:
    return (
        r"A Quote Input reads a JSON or XML file \(\.json, \.jsonl, \.ndjson or \.xml\), and "
        + repr(path).replace(".", r"\.")
        + r" is not one\. Choose a JSON or XML file in the node's PREVIEW DATA\."
    )


@pytest.mark.parametrize("path", REFUSED)
def test_the_validation_boundary_refuses_any_other_file_by_name(path: str) -> None:
    with pytest.raises(NodeConfigError, match=_refusal(path)) as raised:
        validate_node_config(NodeType.API_INPUT, {"path": path, "tables": TABLES})

    assert raised.value.setting == "path"


@pytest.mark.parametrize(
    "path", ["", "quotes.json", "quotes.jsonl", "quotes.ndjson", "quotes.xml", "QUOTES.XML"]
)
def test_a_structured_file_or_none_chosen_yet_is_accepted(path: str) -> None:
    config = {"path": path, "tables": TABLES}

    assert validate_node_config(NodeType.API_INPUT, config) == config


def test_a_quote_input_with_no_path_setting_is_accepted() -> None:
    assert validate_node_config(NodeType.API_INPUT, {}) == {}


@pytest.mark.parametrize("path", ["data/quotes.csv", "data/quotes.parquet"])
def test_a_save_refuses_it(tmp_path: Path, path: str) -> None:
    graph = PipelineGraph(nodes=[_quote_input(path)], edges=[])

    with pytest.raises(RequestRefusedError, match=_refusal(path)) as raised:
        SavePipelineService(tmp_path).validate_graph(graph, source_file="main.py")

    assert "'quote_input'" in raised.value.detail


@pytest.mark.parametrize("path", ["data/quotes.csv", "data/quotes.parquet"])
def test_a_run_refuses_it_before_anything_is_read(path: str) -> None:
    # No file exists at the path: the refusal is the setting's, not a read's.
    with pytest.raises(NodeConfigError, match=_refusal(path)):
        _build_node_fn(_quote_input(path))


@pytest.fixture
def project(tmp_path: Path) -> Iterator[Path]:
    """A project whose pipeline prices from a Quote Input reading ``rating/quotes.json``."""
    root = tmp_path
    (root / "rating").mkdir(parents=True)
    (root / "haute.toml").write_text(
        '[project]\nname = "p"\npipeline = "rating/main.py"\n', encoding="utf-8"
    )
    (root / "rating" / "quotes.json").write_text('[{"quote_id": 1}]', encoding="utf-8")
    graph = PipelineGraph(
        nodes=[
            _quote_input("quotes.json"),
            GraphNode(
                id="quote_response",
                data=NodeData(
                    label="quote_response",
                    nodeType=NodeType.OUTPUT,
                    config=make_output_config(["quote_id"], source_port="quote"),
                ),
            ),
        ],
        edges=[
            GraphEdge(id="e", source="quote_input", target="quote_response", sourceHandle="quote")
        ],
    )
    files = {
        **graph_to_code_multi(graph, pipeline_name="main"),
        **SavePipelineService._collect_node_configs_recursive(graph),
    }
    for relative, content in files.items():
        target = root / "rating" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    original = current_project().root
    use_project(root)
    try:
        yield root
    finally:
        use_project(original)


def _point_sidecar_at(project: Path, path: str) -> Path:
    """Rewrite the Quote Input's settings file to read *path*, as a hand edit would."""
    sidecar = project / "rating" / "config" / "quote_input" / "quote_input.json"
    settings = json.loads(sidecar.read_text(encoding="utf-8"))
    settings["path"] = path
    sidecar.write_text(json.dumps(settings), encoding="utf-8")
    return sidecar


@pytest.mark.parametrize("name", ["quotes.csv", "quotes.parquet"])
def test_a_deploy_refuses_it(project: Path, name: str) -> None:
    frame = pl.DataFrame({"quote_id": [1]})
    target = project / "rating" / name
    frame.write_csv(target) if name.endswith(".csv") else frame.write_parquet(target)
    _point_sidecar_at(project, name)

    with pytest.raises(NodeConfigError, match=_refusal(name)):
        resolve_config(
            DeployConfig(
                pipeline_file=project / "rating" / "main.py", project_dir=project, model_name="m"
            )
        )


def test_the_project_with_a_structured_file_deploys(project: Path) -> None:
    with resolve_config(
        DeployConfig(
            pipeline_file=project / "rating" / "main.py", project_dir=project, model_name="m"
        )
    ) as resolved:
        assert resolved.input_node_ids == ["quote_input"]


def test_a_deploy_refuses_an_xml_sample_saying_it_cannot_be_deployed_yet(project: Path) -> None:
    """An XML sample is read while a pipeline is built, and a deployment cannot read its
    shape yet: the deploy says so in its own words, never as the list of file types
    another reader takes."""
    (project / "rating" / "quotes.xml").write_text(
        "<quotes><quote><quote_id>1</quote_id></quote></quotes>", encoding="utf-8"
    )
    _point_sidecar_at(project, "quotes.xml")

    with pytest.raises(ValueError) as refused:
        resolve_config(
            DeployConfig(
                pipeline_file=project / "rating" / "main.py", project_dir=project, model_name="m"
            )
        )

    assert str(refused.value) == (
        "A Quote Input that reads an XML sample cannot be deployed yet: 'quotes.xml'. To "
        "deploy this pipeline, choose a JSON sample (.json, .jsonl or .ndjson) in the node's "
        "PREVIEW DATA."
    )


def test_the_editor_opens_a_pipeline_holding_one_and_recover_settings_repairs_it(
    project: Path,
) -> None:
    """The file still opens: the Quote Input alone is unavailable, the refusal its
    diagnostic, the rest of the canvas loaded. Recover settings clears the path and keeps
    the tables, so the node is ready again and another file is chosen in PREVIEW DATA."""
    from haute._pipeline_repair import apply_recover_unavailable_node_plan
    from haute.schemas import PipelineRepairRecoverRequest

    sidecar = _point_sidecar_at(project, "quotes.csv")
    pipeline = project / "rating" / "main.py"

    document = load_pipeline_editor_document(pipeline, project_root=project)

    assert document.load_status == "degraded"
    target = next(node for node in document.nodes if node.authored_id == "quote_input")
    assert target.availability == "unavailable"
    diagnostics = {diagnostic.diagnostic_id: diagnostic for diagnostic in document.diagnostics}
    messages = " ".join(diagnostics[name].message for name in target.diagnostic_ids)
    assert "A Quote Input reads a JSON or XML file" in messages
    assert "'quotes.csv'" in messages

    result = apply_recover_unavailable_node_plan(
        project_root=project,
        request=PipelineRepairRecoverRequest(
            source_file=document.source_file,
            source_revision=document.source_revision,
            target_source_file=target.source_file,
            target_recovery_id=target.recovery_id,
            action="recover",
        ),
    )

    assert result.document.load_status == "ready"
    recovered = next(node for node in result.document.nodes if node.authored_id == "quote_input")
    assert recovered.availability == "ready"
    written = json.loads(sidecar.read_text(encoding="utf-8"))
    assert written["path"] == ""
    assert [table["label"] for table in written["tables"]] == ["quote"]
    assert [column["name"] for column in written["tables"][0]["columns"]] == ["quote_id"]


def test_recover_settings_clears_the_path_and_keeps_the_tables() -> None:
    """The recovery engine isolates the refused setting: the path goes back to none chosen
    and the tables the analyst declared are kept as they were."""
    result = reconcile_config(NodeType.API_INPUT, {"path": "quotes.csv", "tables": TABLES})

    assert result.config == {"path": "", "tables": TABLES}
    outcomes = {change.path: change.outcome for change in result.changes}
    assert outcomes.pop("/path") == "defaulted"
    assert set(outcomes.values()) == {"retained"}
