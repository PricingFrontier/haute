"""Direct tests for shared runtime-path validation."""

from __future__ import annotations

import os
import unicodedata
from pathlib import Path

import pytest

from haute._failure_answers import classify_failure
from haute._path_resolution import (
    MalformedRuntimePathError,
    RuntimePathError,
    RuntimePathOutsideProjectError,
)
from haute._types import GraphNode, NodeData, NodeType, PipelineGraph, SubmodelDefinition
from haute.errors import RequestRefusedError
from haute.routes import modelling as modelling_routes
from haute.routes import optimiser as optimiser_routes
from haute.routes._save_pipeline import SavePipelineService, _remove_saved_away
from haute.routes.pipeline import _prepare_runtime_graph, _validate_runtime_input_paths
from haute.schemas import (
    DispersionEstimateRequest,
    OptimiserEstimateRequest,
    OptimiserFrontierAutoRangeRequest,
    OptimiserSolveRequest,
    SavePipelineRequest,
    TrainEstimateRequest,
    TrainRequest,
)
from tests._project import use_project
from tests.conftest import current_source_revision


def _write_configs(svc: SavePipelineService, graph: PipelineGraph) -> None:
    """Write *graph*'s config files as a save does."""
    svc._write_config_files(svc._config_files(graph), [])


def _remove_stale(svc: SavePipelineService) -> list[Path]:
    """Remove the stale config files a save names, as it does once it has committed."""
    return _remove_saved_away(svc._root, svc._stale_config_files(), [])[0]


@pytest.fixture(autouse=True)
def _project_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_project(tmp_path)


@pytest.mark.parametrize(
    "node_type",
    [NodeType.DATA_INPUT, NodeType.API_INPUT, NodeType.EXTERNAL_FILE],
)
def test_validate_runtime_input_paths_rejects_project_escape_for_file_backed_nodes(
    node_type: NodeType,
) -> None:
    config: dict[str, object] = {"path": "../escape.json"}
    if node_type == NodeType.DATA_INPUT:
        config.update(
            {
                "input_type": "file",
                "format": "parquet",
                "mode": "scan",
                "arguments": {},
            }
        )
    graph = PipelineGraph(
        nodes=[
            GraphNode(
                id="n1",
                data=NodeData(
                    label="n1",
                    nodeType=node_type,
                    config=config,
                ),
            )
        ],
        edges=[],
    )

    with pytest.raises(RequestRefusedError) as exc_info:
        _validate_runtime_input_paths(graph)

    assert exc_info.value.status_code == 403
    assert "outside the project root" in exc_info.value.detail


def test_validate_runtime_input_paths_maps_embedded_null_byte_to_400() -> None:
    graph = PipelineGraph(
        nodes=[
            GraphNode(
                id="n1",
                data=NodeData(
                    label="n1",
                    nodeType=NodeType.API_INPUT,
                    config={"path": "bad\x00name.json"},
                ),
            )
        ],
        edges=[],
    )

    with pytest.raises(RequestRefusedError) as exc_info:
        _validate_runtime_input_paths(graph)

    assert exc_info.value.status_code == 400
    assert "null byte" in exc_info.value.detail


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (MalformedRuntimePathError("wording is deliberately irrelevant"), 400),
        (RuntimePathOutsideProjectError("different wording"), 403),
    ],
)
def test_runtime_path_http_status_uses_exception_type(
    error: RuntimePathError,
    expected_status: int,
) -> None:
    mapped = classify_failure(error)

    assert mapped is not None
    assert mapped.status == expected_status
    assert mapped.detail == str(error)


def test_a_runtime_path_error_of_no_known_kind_is_a_refused_request() -> None:
    mapped = classify_failure(RuntimePathError("unclassified"))

    assert mapped is not None
    assert (mapped.status, mapped.detail) == (400, "unclassified")


@pytest.mark.parametrize(
    "route_name",
    ["train", "dispersion", "estimate"],
)
def test_modelling_execution_routes_reject_external_graph_source(
    route_name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = PipelineGraph(source_file=str(tmp_path.parent / "external" / "pipeline.py"))
    model = {"occurrence": None, "node_id": "model"}

    if route_name == "train":
        monkeypatch.setattr(modelling_routes._train_service, "start", lambda _body: object())
        route = modelling_routes.train_model
        body = TrainRequest(graph=graph, target=model)
    elif route_name == "dispersion":
        monkeypatch.setattr(
            modelling_routes._train_service,
            "start_dispersion_estimate",
            lambda _body: object(),
        )
        route = modelling_routes.estimate_dispersion
        body = DispersionEstimateRequest(
            graph=graph,
            target=model,
            param="theta",
        )
    else:
        route = modelling_routes.estimate_training
        body = TrainEstimateRequest(graph=graph, target=model)

    with pytest.raises(RequestRefusedError) as exc_info:
        route(body)

    assert exc_info.value.status_code == 403
    assert "outside the project root" in exc_info.value.detail


@pytest.mark.parametrize(
    "route_name",
    ["solve", "estimate", "auto-range-start"],
)
def test_optimiser_execution_routes_reject_external_graph_source(
    route_name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = PipelineGraph(source_file=str(tmp_path.parent / "external" / "pipeline.py"))
    optimiser = {"occurrence": None, "node_id": "optimiser"}

    if route_name == "solve":
        monkeypatch.setattr(optimiser_routes._solve_service, "start", lambda _body: object())
        route = optimiser_routes.solve
        body = OptimiserSolveRequest(graph=graph, target=optimiser)
    elif route_name == "estimate":
        route = optimiser_routes.estimate_solve
        body = OptimiserEstimateRequest(graph=graph, target=optimiser)
    else:
        monkeypatch.setattr(
            optimiser_routes._solve_service,
            "start_frontier_auto_range",
            lambda _body: object(),
        )
        route = optimiser_routes.start_frontier_auto_range
        body = OptimiserFrontierAutoRangeRequest(graph=graph, target=optimiser)

    with pytest.raises(RequestRefusedError) as exc_info:
        route(body)

    assert exc_info.value.status_code == 403
    assert "outside the project root" in exc_info.value.detail


def test_prepare_runtime_graph_validates_paths_inside_submodels() -> None:
    child = GraphNode(
        id="nested-input",
        data=NodeData(
            label="nested-input",
            nodeType=NodeType.EXTERNAL_FILE,
            config={"path": "../escape.parquet"},
        ),
    )
    graph = PipelineGraph(
        source_file="main.py",
        nodes=[
            GraphNode(
                id="nested-instance",
                data=NodeData(
                    label="nested",
                    nodeType=NodeType.SUBMODEL,
                    config={"definition_id": "nested", "alias": "nested"},
                ),
            )
        ],
        submodels={
            "nested": SubmodelDefinition(
                definition_id="nested",
                file="modules/nested.py",
                graph=PipelineGraph(nodes=[child], edges=[]),
                input_ports=[],
                output_ports=[],
            )
        },
    )

    with pytest.raises(RequestRefusedError) as exc_info:
        _prepare_runtime_graph(graph)

    assert exc_info.value.status_code == 403
    assert "outside the project root" in exc_info.value.detail


@pytest.mark.parametrize(
    "path_field",
    ["artifact_path", "feature_contract_path"],
)
def test_validate_runtime_input_paths_rejects_model_score_escape(
    path_field: str,
) -> None:
    """modelScore artifact/contract paths must be confined like every input.

    The executor deliberately does not enforce the project root for these
    fields, relying on this route guard to gate route-driven flows. A path that
    escapes the project root must be rejected here, exactly like a dataInput
    ``path``.
    """
    graph = PipelineGraph(
        nodes=[
            GraphNode(
                id="score",
                data=NodeData(
                    label="score",
                    nodeType=NodeType.MODEL_SCORE,
                    config={path_field: "../escape.json"},
                ),
            )
        ],
        edges=[],
    )

    with pytest.raises(RequestRefusedError) as exc_info:
        _validate_runtime_input_paths(graph)

    assert exc_info.value.status_code == 403
    assert "outside the project root" in exc_info.value.detail


# ---------------------------------------------------------------------------
# Case-only config-sidecar collisions.
#
# Node labels differing only in case ("Foo" / "foo") sanitize to distinct
# Python identifiers, but their config sidecars (config/<type>/Foo.json vs
# config/<type>/foo.json) are the SAME file on the case-insensitive
# filesystems macOS and Windows default to — the second write would silently
# overwrite the first. The save-time guard therefore rejects the collision on
# every platform. These tests live in this file because it runs on the
# macOS/Windows platform-smoke CI leg, i.e. on real case-insensitive
# filesystems.
# ---------------------------------------------------------------------------


def _config_node(node_id: str, label: str) -> GraphNode:
    return GraphNode(
        id=node_id,
        data=NodeData(
            label=label,
            nodeType=NodeType.DATA_INPUT,
            config={
                "input_type": "file",
                "format": "csv",
                "mode": "scan",
                "path": f"{node_id}.csv",
                "arguments": {},
            },
        ),
    )


def test_case_only_label_collision_rejected_before_any_config_write(
    tmp_path: Path,
) -> None:
    """Two same-type nodes whose labels differ only in case must not save."""
    svc = SavePipelineService(tmp_path)
    graph = PipelineGraph(
        nodes=[_config_node("a", "Foo"), _config_node("b", "foo")],
        edges=[],
    )

    with pytest.raises(RequestRefusedError) as exc_info:
        _write_configs(svc, graph)

    assert exc_info.value.status_code == 400
    assert "Duplicate config sidecar path" in exc_info.value.detail
    assert "config/data_input/Foo.json" in exc_info.value.detail
    assert "config/data_input/foo.json" in exc_info.value.detail
    # Rejected before any write: neither casing reached the disk.
    assert not (tmp_path / "config").exists()


def test_case_only_collision_between_parent_and_submodel_rejected(
    tmp_path: Path,
) -> None:
    """A submodel child colliding case-only with a parent node must not save."""
    svc = SavePipelineService(tmp_path)
    graph = PipelineGraph(nodes=[_config_node("parent", "Shared")], edges=[])
    child = _config_node("child", "shared")
    graph.submodels = {
        "pricing": SubmodelDefinition(
            definition_id="pricing",
            file="modules/pricing.py",
            graph=PipelineGraph(nodes=[child], edges=[]),
            input_ports=[],
            output_ports=[],
        )
    }

    with pytest.raises(RequestRefusedError) as exc_info:
        _write_configs(svc, graph)

    assert exc_info.value.status_code == 400
    assert "Duplicate config sidecar path" in exc_info.value.detail
    assert not (tmp_path / "config").exists()


def test_distinct_labels_still_write_one_sidecar_each(tmp_path: Path) -> None:
    """The casefold guard must not over-trigger on genuinely distinct names."""
    svc = SavePipelineService(tmp_path)
    graph = PipelineGraph(
        nodes=[_config_node("a", "Foo"), _config_node("b", "Bar")],
        edges=[],
    )

    _write_configs(svc, graph)

    assert (tmp_path / "config" / "data_input" / "Foo.json").is_file()
    assert (tmp_path / "config" / "data_input" / "Bar.json").is_file()


# ---------------------------------------------------------------------------
# Case-only collisions across saves (rename) and in codegen output paths.
#
# The guards above reject two nodes colliding within ONE graph. A case-only
# RENAME collides across saves instead: prev's ``Foo.json`` and the new
# ``FOO.json`` are the same on-disk file on macOS/Windows, so stale cleanup
# unlinking the prev casing would delete the sidecar the save just wrote.
# Generated ``modules/<name>.py`` files have the same overwrite hazard as
# sidecars. Like the guards above, these tests live here because this file
# runs on the macOS/Windows platform-smoke CI leg.
# ---------------------------------------------------------------------------


def test_case_only_rename_survives_stale_cleanup(tmp_path: Path) -> None:
    """A case-only node rename must not delete the freshly written sidecar.

    Renaming ``Foo`` → ``FOO`` makes the save write ``FOO.json``, which on
    the case-insensitive filesystems macOS and Windows default to is the
    SAME file as prev's ``Foo.json`` — overwritten in place. Treating the
    prev casing as stale would unlink the survivor, destroying the node's
    config at the moment it was saved.
    """
    svc = SavePipelineService(tmp_path)
    sidecar_dir = tmp_path / "config" / "data_input"
    sidecar_dir.mkdir(parents=True)
    (sidecar_dir / "Foo.json").write_text('{"path": "old.csv"}', encoding="utf-8")
    svc._prev_config_files = {"config/data_input/Foo.json": '{"path": "old.csv"}'}
    graph = PipelineGraph(nodes=[_config_node("a", "FOO")], edges=[])

    _write_configs(svc, graph)
    removed = _remove_stale(svc)

    assert removed == []
    survivor = sidecar_dir / "FOO.json"
    assert survivor.is_file()
    assert "a.csv" in survivor.read_text(encoding="utf-8")


def test_genuine_rename_still_removes_stale_sidecar(tmp_path: Path) -> None:
    """The casefold exclusion must not stop real stale cleanup."""
    svc = SavePipelineService(tmp_path)
    sidecar_dir = tmp_path / "config" / "data_input"
    sidecar_dir.mkdir(parents=True)
    (sidecar_dir / "Foo.json").write_text('{"path": "old.csv"}', encoding="utf-8")
    svc._prev_config_files = {"config/data_input/Foo.json": '{"path": "old.csv"}'}
    graph = PipelineGraph(nodes=[_config_node("a", "Bar")], edges=[])

    _write_configs(svc, graph)
    removed = _remove_stale(svc)

    assert [path.name for path in removed] == ["Foo.json"]
    assert not (sidecar_dir / "Foo.json").exists()
    assert (sidecar_dir / "Bar.json").is_file()


def test_codegen_case_only_module_collision_rejected_before_any_write(
    tmp_path: Path,
) -> None:
    """Generated module paths differing only in case must not save."""
    svc = SavePipelineService(tmp_path)
    files = {"modules/Pricing.py": "# a", "modules/pricing.py": "# b"}

    with pytest.raises(RequestRefusedError) as exc_info:
        svc._write_code(svc._resolve_generated_code_files(files, "main.py"), [])

    assert exc_info.value.status_code == 400
    assert "duplicate output path" in exc_info.value.detail
    assert "modules/Pricing.py" in exc_info.value.detail
    assert "modules/pricing.py" in exc_info.value.detail
    # Rejected before any write: neither casing reached the disk.
    assert not (tmp_path / "modules").exists()


def test_codegen_distinct_module_paths_still_write(tmp_path: Path) -> None:
    """The casefold guard must not over-trigger on genuinely distinct modules."""
    svc = SavePipelineService(tmp_path)
    files = {"modules/pricing.py": "# a", "modules/claims.py": "# b"}

    svc._write_code(svc._resolve_generated_code_files(files, "main.py"), [])

    assert (tmp_path / "modules" / "pricing.py").is_file()
    assert (tmp_path / "modules" / "claims.py").is_file()


# ---------------------------------------------------------------------------
# Windows-reserved device names in save-time filenames.
#
# A node label like ``CON`` sanitizes to a valid Python identifier, but its
# sidecar ``config/<type>/CON.json`` (and a submodel's ``modules/NUL.py``)
# names a DOS device, not a file, on Windows — case-insensitively and with
# ANY extension. The save-time guards therefore reject reserved stems (CON,
# PRN, AUX, NUL, COM1-COM9, LPT1-LPT9) on every platform, mirroring the
# casefold collision guards above. Like those guards, these tests live in
# this file because it runs on the macOS/Windows platform-smoke CI legs.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("label", ["CON", "con", "Com1", "LPT9"])
def test_reserved_device_label_rejected_before_any_config_write(
    tmp_path: Path,
    label: str,
) -> None:
    """A config-bearing node whose sidecar stem is a reserved device must not save."""
    svc = SavePipelineService(tmp_path)
    graph = PipelineGraph(nodes=[_config_node("a", label)], edges=[])

    with pytest.raises(RequestRefusedError) as exc_info:
        _write_configs(svc, graph)

    assert exc_info.value.status_code == 400
    assert "reserved device name on Windows" in exc_info.value.detail
    assert f"config/data_input/{label}.json" in exc_info.value.detail
    # Rejected before any write: nothing reached the disk.
    assert not (tmp_path / "config").exists()


def test_reserved_device_label_in_submodel_graph_rejected(tmp_path: Path) -> None:
    """A reserved-stem sidecar inside an embedded submodel graph must not save."""
    svc = SavePipelineService(tmp_path)
    graph = PipelineGraph(nodes=[_config_node("parent", "Safe")], edges=[])
    child = _config_node("child", "NUL")
    graph.submodels = {
        "pricing": SubmodelDefinition(
            definition_id="pricing",
            file="modules/pricing.py",
            graph=PipelineGraph(nodes=[child], edges=[]),
            input_ports=[],
            output_ports=[],
        )
    }

    with pytest.raises(RequestRefusedError) as exc_info:
        _write_configs(svc, graph)

    assert exc_info.value.status_code == 400
    assert "reserved device name on Windows" in exc_info.value.detail
    assert not (tmp_path / "config").exists()


@pytest.mark.parametrize("label", ["CONTRACT", "CONS", "COM", "COM10"])
def test_near_reserved_labels_still_save(tmp_path: Path, label: str) -> None:
    """The reserved-name guard must not over-trigger on near-miss names."""
    svc = SavePipelineService(tmp_path)
    graph = PipelineGraph(nodes=[_config_node("a", label)], edges=[])

    _write_configs(svc, graph)

    assert (tmp_path / "config" / "data_input" / f"{label}.json").is_file()


def test_codegen_reserved_module_filename_rejected_before_any_write(
    tmp_path: Path,
) -> None:
    """A submodel named ``NUL`` mints ``modules/NUL.py`` — rejected at codegen."""
    svc = SavePipelineService(tmp_path)
    files = {"main.py": "# main", "modules/NUL.py": "# device, not a file"}

    with pytest.raises(RequestRefusedError) as exc_info:
        svc._write_code(svc._resolve_generated_code_files(files, "main.py"), [])

    assert exc_info.value.status_code == 400
    assert "reserved device name on Windows" in exc_info.value.detail
    assert "'NUL.py'" in exc_info.value.detail
    # Rejected before any write: neither file reached the disk.
    assert not (tmp_path / "modules").exists()
    assert not (tmp_path / "main.py").exists()


def test_codegen_reserved_main_filename_rejected(tmp_path: Path) -> None:
    """The main pipeline file gets the same reserved-stem treatment."""
    svc = SavePipelineService(tmp_path)
    files = {"CON.py": "# console, not a file"}

    with pytest.raises(RequestRefusedError) as exc_info:
        svc._write_code(svc._resolve_generated_code_files(files, "CON.py"), [])

    assert exc_info.value.status_code == 400
    assert "reserved device name on Windows" in exc_info.value.detail
    assert not (tmp_path / "CON.py").exists()


def test_validate_runtime_input_paths_checks_optimiser_apply_file_mode_only() -> None:
    file_graph = PipelineGraph(
        nodes=[
            GraphNode(
                id="apply",
                data=NodeData(
                    label="apply",
                    nodeType=NodeType.OPTIMISER_APPLY,
                    config={"source_type": "file", "artifact_path": "../escape.json"},
                ),
            )
        ],
        edges=[],
    )
    job_graph = PipelineGraph(
        nodes=[
            GraphNode(
                id="apply",
                data=NodeData(
                    label="apply",
                    nodeType=NodeType.OPTIMISER_APPLY,
                    config={"source_type": "job", "artifact_path": "../escape.json"},
                ),
            )
        ],
        edges=[],
    )

    with pytest.raises(RequestRefusedError) as exc_info:
        _validate_runtime_input_paths(file_graph)
    assert exc_info.value.status_code == 403

    _validate_runtime_input_paths(job_graph)


# ---------------------------------------------------------------------------
# End-to-end write+cleanup ordering on a REAL filesystem.
#
# The guard tests above exercise set logic that is right on every OS; these
# two prove the physical outcome — which bytes the surviving inode holds and
# whether the explicit module-delete path can destroy a freshly written
# module — on the case-insensitive filesystems the macOS/Windows
# platform-smoke CI legs provide. On case-sensitive Linux the same tests pin
# the accepted residue trade-off instead.
# ---------------------------------------------------------------------------


def test_case_only_rename_single_surviving_inode_holds_new_bytes(
    tmp_path: Path,
) -> None:
    """After Foo→FOO, the one physical file must hold the NEW config bytes.

    `test_case_only_rename_survives_stale_cleanup` asserts the guard's set
    logic; this asserts the disk: on a case-insensitive filesystem both
    spellings must reach ONE directory entry whose content is the fresh
    save, proving write-then-cleanup ordering end to end. On a
    case-sensitive filesystem the excluded prev casing stays behind with
    its OLD bytes — the documented Linux residue trade-off.
    """
    svc = SavePipelineService(tmp_path)
    sidecar_dir = tmp_path / "config" / "data_input"
    sidecar_dir.mkdir(parents=True)
    old = sidecar_dir / "Foo.json"
    old.write_text('{"path": "old.csv"}', encoding="utf-8")
    svc._prev_config_files = {"config/data_input/Foo.json": '{"path": "old.csv"}'}
    graph = PipelineGraph(nodes=[_config_node("a", "FOO")], edges=[])

    _write_configs(svc, graph)
    removed = _remove_stale(svc)

    assert removed == []
    new = sidecar_dir / "FOO.json"
    assert new.is_file()
    assert "a.csv" in new.read_text(encoding="utf-8")
    if old.exists() and os.path.samefile(old, new):
        # Case-insensitive filesystem: one inode, one directory entry (the
        # filesystem is case-PRESERVING, so the entry keeps whichever
        # spelling created it — here prev's ``Foo.json``), and the prev
        # spelling reads the NEW bytes.
        entries = [p.name for p in sidecar_dir.iterdir()]
        assert len(entries) == 1
        assert entries[0].casefold() == "foo.json"
        assert "a.csv" in old.read_text(encoding="utf-8")
    else:
        # Case-sensitive filesystem: prev casing left behind, old bytes.
        assert old.read_text(encoding="utf-8") == '{"path": "old.csv"}'


def _submodel_save_request(
    graph: PipelineGraph,
    *,
    project_root: Path | None = None,
    base_revision: str | None = None,
) -> SavePipelineRequest:
    if base_revision is None and project_root is not None:
        base_revision = current_source_revision(project_root / "main.py", project_root)
    return SavePipelineRequest(
        name="main",
        description="",
        graph=graph,
        source_file="main.py",
        base_revision=base_revision,
    )


def _module_graph(definition_id: str, module_file: str) -> PipelineGraph:
    return PipelineGraph.model_validate(
        {
            "nodes": [_config_node("a", "Src")],
            "edges": [],
            "submodels": {
                definition_id: {
                    "definitionId": definition_id,
                    "file": module_file,
                    "inputPorts": [],
                    "outputPorts": [],
                    "graph": {
                        "nodes": [],
                        "edges": [],
                        "source_file": module_file,
                    },
                }
            },
        }
    )


def _run_submodel_save(
    tmp_path: Path,
    *,
    persisted_graph: PipelineGraph,
    submitted_graph: PipelineGraph,
) -> None:
    """Drive a full save from a controlled persisted graph baseline."""
    from unittest.mock import patch

    svc = SavePipelineService(tmp_path)
    parent = tmp_path / "main.py"
    submitted_graph = submitted_graph.model_copy(update={"source_revision": "revision-after-save"})
    module_file = next(iter(submitted_graph.submodels.values())).file
    files = {
        "main.py": 'import haute\n\n# newly generated parent\npipeline = haute.Pipeline("main")\n',
        module_file: "# new module\n",
    }
    from haute.routes import _helpers

    original_parse = _helpers.parse_pipeline_to_graph

    def parse_parent(path: Path, **kwargs):
        if path.resolve() != parent.resolve():
            return original_parse(path, **kwargs)
        if "# newly generated parent" in path.read_text(encoding="utf-8"):
            return submitted_graph
        return persisted_graph

    with (
        patch("haute.codegen.graph_to_code_multi", return_value=files),
        patch(
            "haute.routes._helpers.parse_pipeline_to_graph",
            side_effect=parse_parent,
        ),
        patch("haute.discovery.discover_pipelines", return_value=[parent]),
    ):
        svc.save(_submodel_save_request(submitted_graph, project_root=tmp_path))


def test_case_only_module_rename_preserves_newly_written_module(tmp_path: Path) -> None:
    """A case-only submodel rename must not delete the freshly written module.

    The persisted and submitted case variants resolve to one canonical path.
    On the case-insensitive filesystems macOS and Windows default to, they are
    the same on-disk file and the newly written module must remain intact.
    """
    (tmp_path / "main.py").write_text(
        'import haute\npipeline = haute.Pipeline("main")\n', encoding="utf-8"
    )
    modules_dir = tmp_path / "modules"
    modules_dir.mkdir()
    old = modules_dir / "foo.py"
    old.write_text("# old module\n", encoding="utf-8")

    _run_submodel_save(
        tmp_path,
        persisted_graph=_module_graph("shared-definition", "modules/foo.py"),
        submitted_graph=_module_graph("shared-definition", "modules/Foo.py"),
    )

    new = modules_dir / "Foo.py"
    assert new.is_file()
    assert new.read_text(encoding="utf-8") == "# new module\n"
    if old.exists() and not os.path.samefile(old, new):
        # Case-sensitive filesystem: the skip leaves the old casing behind
        # as residue with its old bytes — same trade-off as the stale diff.
        assert old.read_text(encoding="utf-8") == "# old module\n"


def test_precondition_digest_is_found_by_file_identity_not_path_spelling(tmp_path: Path) -> None:
    """The drift guard resolves a recorded digest by device and inode.

    A case-insensitive filesystem hands the guard a spelling the precondition
    never recorded, and macOS ``Path.resolve`` keeps that spelling rather than
    the on-disk name. Recorded paths that have since vanished are stepped over,
    and a file nothing recorded reads as absent when the precondition ran.
    """
    from haute.routes._save_pipeline import _recorded_digest_for_same_file

    recorded = tmp_path / "module.py"
    recorded.write_text("# recorded\n", encoding="utf-8")
    vanished = tmp_path / "gone.py"
    identities: dict[str, str | None] = {
        str(vanished): "digest-of-a-file-since-removed",
        str(recorded): "recorded-digest",
    }

    assert _recorded_digest_for_same_file(recorded, identities) == "recorded-digest"

    unrecorded = tmp_path / "other.py"
    unrecorded.write_text("# other\n", encoding="utf-8")
    assert _recorded_digest_for_same_file(unrecorded, identities) is None
    assert _recorded_digest_for_same_file(vanished, identities) is None


def test_derived_module_removal_deletes_owned_file(tmp_path: Path) -> None:
    """A removed persisted definition deletes its uniquely owned module."""
    (tmp_path / "main.py").write_text(
        'import haute\npipeline = haute.Pipeline("main")\n', encoding="utf-8"
    )
    modules_dir = tmp_path / "modules"
    modules_dir.mkdir()
    gone = modules_dir / "gone.py"
    gone.write_text("# retired module\n", encoding="utf-8")
    gone.with_suffix(".haute.json").write_text(
        '{"managed_parent":"main.py"}\n',
        encoding="utf-8",
    )

    _run_submodel_save(
        tmp_path,
        persisted_graph=_module_graph("gone-definition", "modules/gone.py"),
        submitted_graph=_module_graph("foo-definition", "modules/Foo.py"),
    )

    assert not gone.exists()
    assert not gone.with_suffix(".haute.json").exists()
    assert (modules_dir / "Foo.py").is_file()


# ---------------------------------------------------------------------------
# NFC/NFD: no normalization, pinned.
#
# Non-sanitized user paths (dataInput/apiInput/externalFile ``path`` config)
# are handed to the filesystem exactly as spelled — haute applies NO Unicode
# normalization (ruled 2026-07-09; the case-ambiguity audit in
# haute._path_case_audit is the advisory companion). On the normalizing
# filesystem the macOS leg provides (APFS), an NFD spelling reaching an
# NFC-named file is the FILESYSTEM's doing; on Linux the same spelling
# misses and haute must not rescue it. This test pins that contract on both
# legs.
# ---------------------------------------------------------------------------


def test_nfc_nfd_input_path_spelling_is_never_normalized(tmp_path: Path) -> None:
    from haute._path_resolution import resolve_node_input_path

    nfc = "café.csv"  # é precomposed (U+00E9)
    nfd = unicodedata.normalize("NFD", nfc)  # e + combining acute (U+0301)
    assert nfc != nfd
    (tmp_path / nfc).write_text("nfc-bytes", encoding="utf-8")

    resolved = resolve_node_input_path(nfd, pipeline_dir=tmp_path, project_root=tmp_path)

    # The pin: haute preserves the given spelling byte-for-byte — the
    # resolved path is still NFD, never rewritten to the on-disk NFC form.
    assert resolved.name == nfd
    assert resolved.name != nfc
    if (tmp_path / nfd).exists():
        # Normalization-insensitive filesystem (APFS on the macOS leg):
        # both spellings reach the one file — the filesystem's equivalence,
        # not a haute rewrite.
        assert (tmp_path / nfd).read_text(encoding="utf-8") == "nfc-bytes"
    else:
        # Normalization-sensitive filesystem (ext4/NTFS): the NFD spelling
        # misses, and haute must NOT quietly resolve it to the NFC file.
        assert not resolved.exists()


# ---------------------------------------------------------------------------
# A path another checkout of the project reads otherwise
# ---------------------------------------------------------------------------


def _input_reading(path: str) -> PipelineGraph:
    node = _config_node("quotes", "quotes")
    return PipelineGraph(nodes=[node.with_config({**node.data.config, "path": path})], edges=[])


def _carried_project(tmp_path: Path) -> Path:
    data = tmp_path / "data" / "synthetic.csv"
    data.parent.mkdir(parents=True)
    data.write_text("x\n1\n", encoding="utf-8")
    return data


def test_validate_runtime_input_paths_names_the_node_whose_path_it_refuses() -> None:
    """Every node's request checks the whole graph's paths: the refusal says whose it is."""
    with pytest.raises(RequestRefusedError) as refused:
        _validate_runtime_input_paths(_input_reading("../escape.csv"))

    assert refused.value.status_code == 403
    assert "Node 'quotes': Path '../escape.csv' resolves outside" in refused.value.detail


def test_a_save_writes_nothing_with_an_absolute_path_in_a_submodel(tmp_path: Path) -> None:
    """The save refuses before it writes, naming the node inside the submodel too."""
    data = _carried_project(tmp_path)
    graph = _module_graph("inputs", "modules/inputs.py")
    inner = _config_node("rates", "rates")
    inner = inner.with_config({**inner.data.config, "path": str(data)})
    graph.submodels["inputs"].graph.nodes.append(inner)

    with pytest.raises(RequestRefusedError) as refused:
        SavePipelineService(tmp_path).save(_submodel_save_request(graph, project_root=tmp_path))

    assert refused.value.status_code == 400
    assert f"Data Input node 'rates' (path): Path {str(data)!r} is absolute" in (
        refused.value.detail
    )
    assert "Write it from the project root: data/synthetic.csv." in refused.value.detail
    assert "Nothing was saved." in refused.value.detail
    assert not (tmp_path / "main.py").exists()
    assert not (tmp_path / "config").exists()


@pytest.mark.parametrize(
    "written", [r"C:\Users\analyst\pricing\outputs\priced.parquet", "C:priced.parquet"]
)
def test_a_data_output_path_with_a_drive_letter_is_never_written_inside_the_project(
    tmp_path: Path, written: str
) -> None:
    """Joined to the project root on Linux and macOS, ``C:\\...`` would be a folder named
    ``C:`` inside it; on Windows it is outside the project. A bare ``C:priced.parquet``
    keeps its drive though the writer puts a bare name in ``outputs/``. Each is refused
    everywhere."""
    from haute.executor import resolve_data_output_path

    config = {"output_type": "file", "format": "parquet", "path": written}
    before = sorted(tmp_path.rglob("*"))

    with pytest.raises(RuntimePathOutsideProjectError):
        resolve_data_output_path(PipelineGraph(), config, project_root=tmp_path)

    # Nothing named ``C:`` or ``files`` appeared in the project (on Windows ``C:`` joined
    # to a folder names a drive, so the project's listing is the one test of every system).
    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.parametrize(
    ("path", "remedy"),
    [
        ("<absolute>", "root: files/outputs/priced_table."),
        ("Files/outputs/new_table", "Write files/outputs/new_table."),
        ("Priced_table", "Write files/outputs/priced_table."),
        ("priced_table", None),
        ("exports/new_table", None),
    ],
    ids=["absolute", "folder-case", "bare-name-case", "as-on-disk", "new-folder"],
)
def test_a_save_holds_the_folder_a_lakehouse_output_writes_to_one_spelling(
    tmp_path: Path, path: str, remedy: str | None
) -> None:
    """A Lakehouse output's table is a folder its writer resolves as it resolves a file,
    from the project root (2026-12-12), so a save holds it to the same rule: no extension is
    added, and the rest is the file's."""
    (tmp_path / "files" / "outputs" / "priced_table").mkdir(parents=True)
    if path == "<absolute>":
        path = str(tmp_path / "files" / "outputs" / "priced_table")
    sink = GraphNode(
        id="priced",
        data=NodeData(
            label="priced",
            nodeType=NodeType.DATA_OUTPUT,
            config={"output_type": "lakehouse", "format": "delta", "path": path},
        ),
    )
    svc = SavePipelineService(tmp_path)

    if remedy is None:
        svc._validate_portable_paths(PipelineGraph(nodes=[sink]), tmp_path / "main.py")
        return
    with pytest.raises(RequestRefusedError) as refusal:
        svc._validate_portable_paths(PipelineGraph(nodes=[sink]), tmp_path / "main.py")
    assert f"Data Output node 'priced' (path): Path {path!r}" in refusal.value.detail
    assert remedy in refusal.value.detail


@pytest.mark.parametrize(
    ("config", "remedy"),
    [
        ({"format": "parquet", "path": "<absolute>"}, "root: files/outputs/priced.parquet."),
        ({"format": "csv", "path": "data/Quotes"}, "Write data/quotes.csv."),
        ({"format": "parquet", "path": "Priced"}, "Write files/outputs/priced.parquet."),
        (
            {"format": "parquet", "path": "Files/outputs/new.parquet"},
            "Write files/outputs/new.parquet.",
        ),
        ({"format": "csv", "path": "C:priced.csv"}, "was written on Windows"),
        ({"format": "csv", "path": "NUL.csv"}, "reserved device name 'NUL.csv'"),
        ({"format": "parquet", "path": "files/outputs/priced.parquet"}, None),
        ({"format": "parquet", "path": "exports/new.parquet"}, None),
        ({"format": "database", "uri": "sqlite:///out.db"}, None),
    ],
    ids=[
        "absolute",
        "extension-added",
        "bare-name",
        "folder-case",
        "drive-relative",
        "device-name",
        "as-on-disk",
        "new-folder",
        "database",
    ],
)
def test_a_save_holds_the_file_a_data_output_writes_to_one_spelling(
    tmp_path: Path, config: dict[str, object], remedy: str | None
) -> None:
    """A file Data Output is checked on the file its writer writes: a bare name in
    ``files/outputs/`` and the format's extension added. A folder or file on disk in another
    letter case is refused, since Windows and macOS write into it and Linux makes another;
    a folder not there yet is the writer's to make. A database destination names no file."""
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "quotes.csv").write_text("x\n1\n", encoding="utf-8")
    (tmp_path / "files" / "outputs").mkdir(parents=True)
    (tmp_path / "files" / "outputs" / "priced.parquet").write_bytes(b"")
    if config.get("path") == "<absolute>":
        config = {**config, "path": str(tmp_path / "files" / "outputs" / "priced.parquet")}
    sink = GraphNode(
        id="priced",
        data=NodeData(
            label="priced",
            nodeType=NodeType.DATA_OUTPUT,
            config={"output_type": "file", **config},
        ),
    )
    svc = SavePipelineService(tmp_path)

    if remedy is None:
        svc._validate_portable_paths(PipelineGraph(nodes=[sink]), tmp_path / "main.py")
        return
    with pytest.raises(RequestRefusedError) as refusal:
        svc._validate_portable_paths(PipelineGraph(nodes=[sink]), tmp_path / "main.py")
    assert f"Data Output node 'priced' (path): Path {config['path']!r}" in refusal.value.detail
    assert remedy in refusal.value.detail
