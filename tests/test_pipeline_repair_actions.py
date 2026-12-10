"""Reset and settings recovery of unavailable nodes; legacy submodel forms are rejected."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from haute._pipeline_recovery import load_pipeline_editor_document
from tests._project import use_project


def _legacy_demo(root: Path) -> Path:
    (root / "haute.toml").write_text('[project]\nname = "demo"\n')
    child = root / "modules" / "Inputs.py"
    child.parent.mkdir()
    child.write_text(
        "import haute\nimport polars as pl\n\n"
        'submodel = haute.Submodel("Inputs", definition_id="Inputs", input_ports=[], '
        'output_ports=[{"portId": "output_1", "label": "live_switch", '
        '"source": {"node_id": "live_switch"}}], pipeline_dir="..")\n\n'
        "@submodel.polars\ndef live_switch():\n"
        '    df = pl.LazyFrame({"premium": [1]})\n    return df\n',
        encoding="utf-8",
    )
    parent = root / "main.py"
    parent.write_text(
        "import haute\nimport polars as pl\n\nfrom modules import Inputs\n\n"
        'pipeline = haute.Pipeline("demo")\n\n'
        '@pipeline.polars(contract="opaque")\n'
        "def Polars_3(Inputs__output_1: pl.LazyFrame) -> pl.LazyFrame:\n"
        "    df: pl.LazyFrame\n    df = live_switch\n    return df\n\n"
        'pipeline.submodel(Inputs.submodel, definition_id="Inputs", '
        'instance_id="old_instance", alias="Inputs", label="Inputs")\n'
        'pipeline.connect("Inputs", "Polars_3", source_port="output_1")\n',
        encoding="utf-8",
    )
    parent.with_suffix(".haute.json").write_text(
        '{"positions":{"old_instance":{"x":12,"y":34},'
        '"Polars_3":{"x":56,"y":78}},"sources":["live"],"active_source":"live"}\n'
    )
    return parent


def _broken_constant(root: Path, *, prefix: str = "") -> Path:
    """A constant whose config sidecar is malformed: reset rewrites main.py and custom.json.

    The declaration is spelled with ``pass``, so regenerating it as the
    canonical ``def source(): ...`` changes main.py too.
    """
    (root / "haute.toml").write_text('[project]\nname = "demo"\n')
    (root / "custom.json").write_text("{broken json")
    parent = root / "main.py"
    parent.write_text(
        prefix + "import haute\nimport polars as pl\n"
        'pipeline = haute.Pipeline("demo")\n'
        '@pipeline.constant(config="custom.json")\ndef source():\n    pass\n',
        encoding="utf-8",
        newline="\n",
    )
    return parent


def _canonical_demo(root: Path, *, legacy_port: bool = False) -> Path:
    """A current-form submodel whose consumer names its input after the old port id."""
    (root / "haute.toml").write_text('[project]\nname = "demo"\n')
    child = root / "modules" / "Inputs.py"
    child.parent.mkdir()
    port = (
        '{"portId": "output_1", "label": "live_switch", '
        if legacy_port
        else '{"name": "output_1", '
    )
    child.write_text(
        "import haute\nimport polars as pl\n\n"
        'submodel = haute.Submodel("Inputs", definition_id="Inputs", input_ports=[], '
        f'output_ports=[{port}"source": {{"node_id": "live_switch"}}}}], '
        'pipeline_dir="..")\n\n'
        "@submodel.polars\ndef live_switch():\n"
        '    df = pl.LazyFrame({"premium": [1]})\n    return df\n',
        encoding="utf-8",
    )
    parent = root / "main.py"
    parent.write_text(
        "import haute\nimport polars as pl\n\nfrom modules import Inputs\n\n"
        'pipeline = haute.Pipeline("demo")\n\n'
        '@pipeline.polars(contract="opaque")\n'
        "def Polars_3(Inputs__output_1: pl.LazyFrame) -> pl.LazyFrame:\n"
        "    df: pl.LazyFrame\n    df = live_switch\n    return df\n\n"
        'pipeline.submodel(Inputs.submodel, "Inputs")\n'
        'pipeline.connect("Inputs", "Polars_3", source_port="output_1")\n',
        encoding="utf-8",
    )
    return parent


def _request(root: Path, target_id: str, action: str):
    from haute.schemas import PipelineRepairRecoverRequest

    document = load_pipeline_editor_document(root / "main.py", project_root=root)
    target = next(node for node in document.nodes if node.authored_id == target_id)
    return PipelineRepairRecoverRequest(
        source_file=document.source_file,
        source_revision=document.source_revision,
        target_source_file=target.source_file,
        target_recovery_id=target.recovery_id,
        action=action,
    )


def _apply(root: Path, request):
    from haute._pipeline_repair import apply_recover_unavailable_node_plan

    return apply_recover_unavailable_node_plan(project_root=root, request=request)


def test_legacy_registration_retains_submodel_position_connection_and_revision(tmp_path):
    parent = _legacy_demo(tmp_path)
    original = parent.read_bytes()
    document = load_pipeline_editor_document(parent, project_root=tmp_path)
    nodes = {node.authored_id: node for node in document.nodes}
    assert set(nodes) == {"Inputs", "Polars_3"}
    assert nodes["Inputs"].node_type == "submodel"
    assert nodes["Inputs"].availability == "unavailable"
    assert nodes["Inputs"].display_position == {"x": 12, "y": 34}
    assert nodes["Polars_3"].availability == "blocked"
    assert [(edge.source_authored_id, edge.target_authored_id) for edge in document.edges] == [
        ("Inputs", "Polars_3")
    ]
    diagnostic = next(
        diagnostic for diagnostic in document.diagnostics if diagnostic.element_id == "Inputs"
    )
    assert diagnostic.code == "submodel_registration_invalid"
    assert diagnostic.message == (
        "pipeline.submodel() no longer accepts label=; an occurrence's name is the second argument."
    )
    assert diagnostic.remediation == (
        "Write pipeline.submodel(<module>.submodel, <name>) and let the definition declare its id."
    )
    child = tmp_path / "modules/Inputs.py"
    child.write_text(child.read_text() + "\n# concurrent edit\n")
    changed = load_pipeline_editor_document(parent, project_root=tmp_path)
    assert changed.source_revision != document.source_revision
    assert parent.read_bytes() == original


def test_a_registration_by_file_path_is_unavailable_and_names_the_import_form(tmp_path):
    """The removed form, ``pipeline.submodel("modules/x.py", ...)``, is refused and never
    migrated: its occurrence opens unavailable with its position and connection, the
    diagnostic carries the parser's reason and the import form that replaces it, and
    Recover offers no rewrite."""
    from haute._pipeline_repair import PipelineRepairError
    from haute.errors import ParseError
    from haute.parser import parse_pipeline_file

    _canonical_demo(tmp_path)  # Its definition, modules/Inputs.py, registered by path below.
    parent = tmp_path / "main.py"
    parent.write_text(
        'import haute\nimport polars as pl\n\npipeline = haute.Pipeline("demo")\n\n'
        "@pipeline.polars\ndef priced(output_1: pl.LazyFrame) -> pl.LazyFrame:\n"
        "    df = output_1\n    return df\n\n"
        'pipeline.submodel("modules/Inputs.py", "Inputs")\n'
        'pipeline.connect("Inputs", "priced", source_port="output_1")\n',
        encoding="utf-8",
    )
    parent.with_suffix(".haute.json").write_text(
        '{"positions":{"Inputs":{"x":12,"y":34}},"sources":["live"],"active_source":"live"}\n'
    )
    original = parent.read_bytes()
    with pytest.raises(ParseError, match="by its file path, which was removed") as strict:
        parse_pipeline_file(parent)

    document = load_pipeline_editor_document(parent, project_root=tmp_path)

    nodes = {node.authored_id: node for node in document.nodes}
    assert nodes["Inputs"].node_type == "submodel"
    assert nodes["Inputs"].availability == "unavailable"
    assert nodes["Inputs"].display_position == {"x": 12, "y": 34}
    assert nodes["priced"].availability == "blocked"
    assert [(edge.source_authored_id, edge.target_authored_id) for edge in document.edges] == [
        ("Inputs", "priced")
    ]
    diagnostic = next(
        diagnostic for diagnostic in document.diagnostics if diagnostic.element_id == "Inputs"
    )
    assert diagnostic.code == "submodel_registration_invalid"
    assert diagnostic.message.startswith(
        "pipeline.submodel() registers 'Inputs' by its file path, which was removed"
    )
    assert diagnostic.remediation == strict.value.context["remediation"]
    assert diagnostic.remediation == (
        "Write `from modules import Inputs`, then `pipeline.submodel(Inputs.submodel, 'Inputs')`."
    )

    with pytest.raises(PipelineRepairError) as refused:
        _apply(tmp_path, _request(tmp_path, "Inputs", "recover"))
    assert refused.value.code == "repair_action_unsupported"
    assert parent.read_bytes() == original


def test_a_legacy_child_port_reports_the_parsers_remediation(tmp_path):
    parent = _canonical_demo(tmp_path, legacy_port=True)
    document = load_pipeline_editor_document(parent, project_root=tmp_path)

    diagnostic = next(
        diagnostic
        for diagnostic in document.diagnostics
        if diagnostic.code == "submodel_definition_invalid"
    )
    assert "replace 'portId' and 'label' with 'name'" in diagnostic.message
    assert diagnostic.remediation == (
        "Declare each public port as "
        "{'name': ..., 'targets': [...]} or {'name': ..., 'source': {...}}."
    )


def test_reset_rebinds_a_consumer_of_a_submodel_port(tmp_path):
    from haute._pipeline_repair import build_recover_unavailable_node_plan

    parent = _canonical_demo(tmp_path)
    child_before = (tmp_path / "modules/Inputs.py").read_bytes()
    document = load_pipeline_editor_document(parent, project_root=tmp_path)
    nodes = {node.authored_id: node for node in document.nodes}
    assert nodes["Inputs"].availability == "ready"
    assert nodes["Polars_3"].availability == "unavailable"

    reset = _request(tmp_path, "Polars_3", "reset")
    plan = build_recover_unavailable_node_plan(project_root=tmp_path, request=reset)
    assert plan.response.repair_kind == "reset_node"
    result = _apply(tmp_path, reset)

    assert result.document.load_status == "ready"
    source = parent.read_text()
    assert "def Polars_3(output_1: pl.LazyFrame)" in source
    assert "df = live_switch" not in source
    assert 'pipeline.connect("Inputs", "Polars_3", source_port="output_1")' in source
    assert "raise " in source  # the incomplete Polars template, never a silent passthrough
    assert (tmp_path / "modules/Inputs.py").read_bytes() == child_before


@pytest.mark.parametrize("extra_output", [False, True])
def test_reset_derives_uncached_instance_input_from_its_definition(tmp_path, extra_output):
    from haute._pipeline_repair_actions import _reset_node

    _canonical_demo(tmp_path)
    parent = tmp_path / "main.py"
    source = parent.read_text(encoding="utf-8").replace(
        'pipeline.connect("Inputs", "Polars_3", source_port="output_1")',
        'pipeline.submodel(Inputs.submodel, "copy", instance_of="Inputs")\n'
        'pipeline.connect("copy", "Polars_3", source_port="output_1")',
    )
    parent.write_text(source, encoding="utf-8", newline="\n")
    if extra_output:
        child = tmp_path / "modules/Inputs.py"
        child.write_text(
            child.read_text(encoding="utf-8").replace(
                "output_ports=[",
                'output_ports=[{"name": "audit", "source": {"node_id": "live_switch"}}, ',
            ),
            encoding="utf-8",
            newline="\n",
        )
    document = load_pipeline_editor_document(parent, project_root=tmp_path)
    nodes = {node.authored_id: node for node in document.nodes}
    # Recovery documents may have no cached edge/node input names. The reset
    # must derive them from the occurrence and every declared output instead.
    nodes["copy"].source_handle_input_names = {}
    for edge in document.edges:
        edge.input_name = None
    edits = _reset_node(tmp_path, parent, parent, nodes["Polars_3"], document)
    assert edits[0].after is not None
    input_name = "copy_output_1" if extra_output else "copy"
    assert f"def Polars_3({input_name}: pl.LazyFrame)" in edits[0].after.decode("utf-8")
    assert parent.read_text(encoding="utf-8") == source

    document.submodels = {}
    with pytest.raises(ValueError, match="definition.*repair"):
        _reset_node(tmp_path, parent, parent, nodes["Polars_3"], document)


def test_a_legacy_submodel_registration_has_no_migration_action(tmp_path, client, monkeypatch):
    from pydantic import ValidationError

    from haute.schemas import PipelineRepairRecoverRequest

    _legacy_demo(tmp_path)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    document = load_pipeline_editor_document(tmp_path / "main.py", project_root=tmp_path)
    target = next(node for node in document.nodes if node.authored_id == "Inputs")
    request = {
        "source_file": document.source_file,
        "source_revision": document.source_revision,
        "target_source_file": target.source_file,
        "target_recovery_id": target.recovery_id,
        "action": "update",
    }

    with pytest.raises(ValidationError, match="action"):
        PipelineRepairRecoverRequest(**request)
    use_project(tmp_path)
    response = client.post("/api/pipeline/repair/recover/apply", json=request)

    assert response.status_code == 422
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_reset_broken_config_uses_palette_defaults_and_retains_reference(tmp_path):

    (tmp_path / "haute.toml").write_text('[project]\nname = "demo"\n')
    config = tmp_path / "custom.json"
    config.write_text("{broken json")
    parent = tmp_path / "main.py"
    parent.write_text(
        'import haute\nimport polars as pl\npipeline = haute.Pipeline("demo")\n'
        '@pipeline.constant(config="custom.json")\ndef source():\n    pass\n'
    )
    request = _request(tmp_path, "source", "reset")
    result = _apply(tmp_path, request)
    assert result.document.load_status == "ready"
    # The node is regenerated as a declaration on its authored reference; the
    # module gains no config-base binding or other infrastructure.
    assert parent.read_text() == (
        'import haute\nimport polars as pl\npipeline = haute.Pipeline("demo")\n'
        '@pipeline.constant(config="custom.json")\ndef source(): ...\n'
    )
    # The palette's default constant, written as a map from name to value (READ-28).
    assert config.read_text() == '{\n  "values": {\n    "constant_1": 1.0\n  }\n}\n'


def test_reset_rolls_back_all_artifacts_when_verification_fails(tmp_path, monkeypatch):
    from haute import _pipeline_repair as repair

    _broken_constant(tmp_path)
    request = _request(tmp_path, "source", "reset")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    real_load = repair.load_pipeline_editor_document

    def fail_after_write(path, *, project_root):
        if (
            Path(path).resolve() == (tmp_path / "main.py").resolve()
            and (tmp_path / "custom.json").read_text() != "{broken json"
        ):
            raise RuntimeError("verification failure")
        return real_load(path, project_root=project_root)

    monkeypatch.setattr(repair, "load_pipeline_editor_document", fail_after_write)
    with pytest.raises(RuntimeError, match="verification failure"):
        _apply(tmp_path, request)
    assert {p: p.read_bytes() for p in before} == before


def test_recovery_actions_round_trip_through_api(tmp_path, client, monkeypatch):
    _broken_constant(tmp_path)
    use_project(tmp_path)
    request = _request(tmp_path, "source", "reset").model_dump()
    result = client.post("/api/pipeline/repair/recover/apply", json=request)
    assert result.status_code == 200, result.text
    assert result.json()["repair_kind"] == "reset_node"
    assert result.json()["changes"]
    assert result.json()["document"]["load_status"] == "ready"
    rejected = client.post(
        "/api/pipeline/repair/recover/apply",
        json={
            **request,
            "replacement_source": "arbitrary replacement",
        },
    )
    assert rejected.status_code == 422


def _camel_case_input(root: Path) -> None:
    """A data input whose sidecar names its discriminator in camelCase: Recover drops the
    key and cannot rebuild, Reset starts it afresh."""
    (root / "haute.toml").write_text('[project]\nname="demo"\n')
    (root / "main.py").write_text(
        'import haute\npipeline = haute.Pipeline("demo")\n\n\n'
        '@pipeline.data_input(config="in.json")\ndef source(): ...\n',
        encoding="utf-8",
    )
    (root / "in.json").write_text(
        json.dumps({"inputType": "file", "format": "parquet", "path": "in.parquet"}),
        encoding="utf-8",
    )


def _options_request(root: Path, *target_ids: str) -> dict:
    document = load_pipeline_editor_document(root / "main.py", project_root=root)
    by_id = {node.authored_id: node for node in document.nodes}
    return {
        "source_file": document.source_file,
        "source_revision": document.source_revision,
        "targets": [
            {
                "target_source_file": by_id[target_id].source_file,
                "target_recovery_id": by_id[target_id].recovery_id,
            }
            for target_id in target_ids
        ],
    }


def test_repair_options_dry_run_each_repair_of_each_node_and_write_nothing(
    tmp_path, client, monkeypatch
):
    """Each repair is offered exactly when its plan builds; a refused one carries the
    plan's own refusal. One request answers every node an inspector shows from one read
    of the revision, and every plan is previewed in isolation, so no artifact changes. A
    node whose connections are wrong is refused by the server, not by the editor."""
    from haute import _pipeline_repair_actions as actions

    _camel_case_input(tmp_path)
    with (tmp_path / "main.py").open("a", encoding="utf-8") as source:
        source.write('\n\n@pipeline.explore(config="look.json")\ndef look(): ...\n')
    (tmp_path / "look.json").write_text("{}", encoding="utf-8")
    use_project(tmp_path)
    request = _options_request(tmp_path, "source", "look")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    reads: list[str] = []
    read_document = actions._document_at_revision

    def counted(*args, **kwargs):
        reads.append(args[1])
        return read_document(*args, **kwargs)

    monkeypatch.setattr(actions, "_document_at_revision", counted)

    answer = client.post("/api/pipeline/repair/options", json=request)

    assert answer.status_code == 200, answer.text
    options = answer.json()
    assert reads == ["main.py"]
    assert options["source_revision"] == request["source_revision"]
    source, look = options["nodes"]
    assert source["target_recovery_id"] == request["targets"][0]["target_recovery_id"]
    assert source["reset"] == {"available": True, "code": None, "reason": None}
    assert source["recover"]["available"] is False
    assert source["recover"]["code"] == "repair_action_unsupported"
    assert "'inputType' is now 'input_type'" in source["recover"]["reason"]
    assert look["target_recovery_id"] == request["targets"][1]["target_recovery_id"]
    refused = {
        "available": False,
        "code": "repair_action_unsupported",
        "reason": "Explore nodes must have exactly one incoming edge.",
    }
    assert look["recover"] == refused
    assert look["reset"] == refused
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_repair_options_question_and_answer_share_one_bound():
    """The editor batches its question by the answer's bound (the generated contract), so
    the request's bound must be the same one."""
    from haute.schemas import PipelineRepairOptionsRequest, PipelineRepairOptionsResponse

    asked = PipelineRepairOptionsRequest.model_json_schema()["properties"]["targets"]
    answered = PipelineRepairOptionsResponse.model_json_schema()["properties"]["nodes"]
    assert asked["maxItems"] == answered["maxItems"]


def test_repair_options_follow_the_plan_for_a_refusal_no_code_names(tmp_path, monkeypatch):
    """No list of diagnostic codes decides the answer. With the up-front list emptied, a
    response node under another name is still refused: rebuilding its settings leaves the
    name, so the plan's own preview fails, naming the rename it needs."""
    from haute import _pipeline_repair_actions as actions
    from haute.schemas import PipelineRepairOptionsRequest

    monkeypatch.setattr(actions, "SETTINGS_UNMENDABLE_CODES", frozenset())
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\npipeline = haute.Pipeline("demo")\n\n\n'
        '@pipeline.output(config="r.json")\ndef response(): ...\n',
        encoding="utf-8",
    )
    (tmp_path / "r.json").write_text('{"output_mapping": []}', encoding="utf-8")

    options = actions.recovery_action_options(
        project_root=tmp_path,
        request=PipelineRepairOptionsRequest(**_options_request(tmp_path, "response")),
    )
    (node,) = options.nodes
    for option in (node.recover, node.reset):
        assert option.available is False
        assert option.reason is not None
        assert "would still not load" in option.reason
        assert "rename 'response' to 'quote_response'" in option.reason


def test_repair_options_refuse_a_stale_revision(tmp_path, client):
    _camel_case_input(tmp_path)
    use_project(tmp_path)
    request = _options_request(tmp_path, "source")
    (tmp_path / "main.py").write_text(
        (tmp_path / "main.py").read_text(encoding="utf-8") + "\n", encoding="utf-8"
    )

    answer = client.post("/api/pipeline/repair/options", json=request)

    assert answer.status_code == 409
    assert answer.json()["detail"]["code"] == "repair_revision_conflict"


@pytest.mark.parametrize("case", ["shared", "required_setting", "missing"])
def test_config_reset_ownership_and_required_settings(tmp_path, case):
    from haute._pipeline_repair import PipelineRepairError, build_recover_unavailable_node_plan

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    path = tmp_path / "main.py"
    kind = "data_input" if case == "required_setting" else "constant"
    path.write_text(
        'import haute\nimport polars as pl\npipeline=haute.Pipeline("demo")\n'
        f'@pipeline.{kind}(config="custom.json")\ndef source(): ...\n'
    )
    if case != "missing":
        (tmp_path / "custom.json").write_text("{bad json")
    if case == "shared":
        path.write_text(
            path.read_text() + '@pipeline.constant(config="custom.json")\ndef other(): ...\n'
        )
    request = _request(tmp_path, "source", "reset")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    if case == "missing":
        _apply(tmp_path, request)
        assert (tmp_path / "custom.json").is_file()
    elif case == "required_setting":
        # Palette defaults with an empty required path persist as a loadable
        # incomplete configuration; reset is never blocked by completeness.
        result = _apply(tmp_path, request)
        written = json.loads((tmp_path / "custom.json").read_text())
        assert written["input_type"] == "file"
        assert written["path"] == ""
        assert result.document.load_status == "ready"
    else:
        with pytest.raises(PipelineRepairError, match="shared"):
            build_recover_unavailable_node_plan(project_root=tmp_path, request=request)
        assert {p: p.read_bytes() for p in before} == before


def test_reset_preserves_bom_crlf_and_comments(tmp_path):
    parent = _broken_constant(tmp_path, prefix="# café: preserve comment\n")
    (tmp_path / "main.py").write_bytes(
        b"\xef\xbb\xbf" + parent.read_bytes().replace(b"\n", b"\r\n")
    )
    request = _request(tmp_path, "source", "reset")
    _apply(tmp_path, request)
    assert parent.read_bytes().startswith(b"\xef\xbb\xbf")
    assert "# café: preserve comment\r\n".encode() in parent.read_bytes()
    assert b"\n" not in parent.read_bytes().replace(b"\r\n", b"")


def test_stale_revision_conflict_preserves_authored_bytes(
    tmp_path: Path, client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _broken_constant(tmp_path)
    use_project(tmp_path)
    before_files = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    request = _request(tmp_path, "source", "reset").model_dump()
    current_revision = request["source_revision"]
    request["source_revision"] = "0" * 64

    response = client.post("/api/pipeline/repair/recover/apply", json=request)
    assert response.status_code == 409
    assert response.json()["detail"] == {
        "code": "repair_revision_conflict",
        "message": (
            "The pipeline changed after this recovery document loaded; reload before repairing."
        ),
        "current_revision": current_revision,
    }
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before_files


def test_apply_recover_rollback_on_second_staged_write_restores_artifacts(
    tmp_path: Path, client, monkeypatch: pytest.MonkeyPatch
) -> None:
    import haute.routes._save_pipeline as save_pipeline

    parent = _broken_constant(tmp_path)
    use_project(tmp_path)
    config = tmp_path / "custom.json"
    before_parent = parent.read_bytes()
    before_config = config.read_bytes()

    request = _request(tmp_path, "source", "reset").model_dump()

    real_stage_write = save_pipeline._stage_artifact_write_bytes
    staged_writes_successful = 0

    def fail_second_stage_write(path: Path, payload: bytes, touched: list) -> None:
        nonlocal staged_writes_successful
        if staged_writes_successful == 1:
            raise PermissionError("permission denied on second artifact")
        real_stage_write(path, payload, touched)
        staged_writes_successful += 1

    monkeypatch.setattr(save_pipeline, "_stage_artifact_write_bytes", fail_second_stage_write)

    response = client.post(
        "/api/pipeline/repair/recover/apply",
        json=request,
    )
    assert response.status_code == 409
    payload = response.json()
    assert payload["detail"]["code"] == "repair_artifact_unavailable"
    assert payload["detail"]["message"] == (
        "A repair artifact could not be read or written, so the repair changed nothing."
    )
    assert staged_writes_successful == 1
    assert (tmp_path / "main.py").read_bytes() == before_parent
    assert (tmp_path / "custom.json").read_bytes() == before_config


def test_a_restore_that_fails_is_named_in_the_repair_response(
    tmp_path: Path, client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rollback is best-effort: an artifact it could not put back is named, never
    reported as restored."""
    import haute.routes._save_pipeline as save_pipeline

    _broken_constant(tmp_path)
    use_project(tmp_path)
    request = _request(tmp_path, "source", "reset").model_dump()
    real_stage_write = save_pipeline._stage_artifact_write_bytes
    staged: list[Path] = []

    def fail_second_stage_write(path: Path, payload: bytes, touched: list) -> None:
        if staged:
            raise PermissionError("permission denied on second artifact")
        real_stage_write(path, payload, touched)
        staged.append(path)

    def refuse_restore(path: Path, data: bytes) -> None:
        raise PermissionError(f"{path.name} is locked")

    monkeypatch.setattr(save_pipeline, "_stage_artifact_write_bytes", fail_second_stage_write)
    monkeypatch.setattr(save_pipeline, "atomic_write_bytes", refuse_restore)

    response = client.post("/api/pipeline/repair/recover/apply", json=request)

    assert response.status_code == 500
    detail = response.json()["detail"]
    assert detail["code"] == "repair_rollback_failed"
    assert detail["paths"] == [staged[0].relative_to(tmp_path).as_posix()]


def test_recover_retains_valid_settings_and_reports_outcomes(tmp_path):
    from haute._pipeline_repair import build_recover_unavailable_node_plan

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline=haute.Pipeline("demo")\n'
        '@pipeline.data_input(config="in.json")\n'
        "def source(df: pl.LazyFrame) -> pl.LazyFrame:\n"
        '    df = df.filter(pl.col("premium") > 1234)\n    return df\n'
    )
    (tmp_path / "in.json").write_text(
        json.dumps(
            {
                "input_type": "file",
                "format": "json",
                "path": "quotes.json",
                "arguments": {},
                "code": "",
                "cacheMode": "snapshot",
            }
        )
    )
    document = load_pipeline_editor_document(tmp_path / "main.py", project_root=tmp_path)
    target = next(node for node in document.nodes if node.authored_id == "source")
    assert target.availability == "unavailable"
    request = _request(tmp_path, "source", "recover")
    plan = build_recover_unavailable_node_plan(project_root=tmp_path, request=request)
    assert plan.response.repair_kind == "recover_node"
    assert plan.response.previous_config is not None
    assert plan.response.previous_config["cacheMode"] == "snapshot"
    outcomes = {(change.path, change.outcome) for change in plan.response.field_changes}
    assert ("/cacheMode", "removed") in outcomes
    assert ("/path", "retained") in outcomes
    assert plan.response.completeness == []
    result = _apply(tmp_path, request)
    assert result.repair_kind == "recover_node"
    assert result.previous_config is not None
    assert result.document.load_status == "ready"
    written = json.loads((tmp_path / "in.json").read_text())
    assert written["path"] == "quotes.json"
    assert written["format"] == "json"
    assert "mode" not in written
    assert "cacheMode" not in written
    # Authored code survives byte-for-byte into the emitted source and the
    # reloaded configuration; an implementation dropping user code fails here.
    assert 'pl.col("premium") > 1234' in (tmp_path / "main.py").read_text()
    node = next(item for item in result.document.nodes if item.authored_id == "source")
    assert 'pl.col("premium") > 1234' in str((node.config or {}).get("code", ""))
    # The sidecar never stores the code slot: the .py body is authoritative.
    assert "code" not in written


def test_recover_reports_a_sidecar_backed_nodes_decorator_keywords_as_removed(tmp_path):
    """The parse refuses the keywords beside config=, and Recover takes the settings
    from the sidecar alone: each keyword is reported removed and none reaches the file."""
    from haute._pipeline_repair import build_recover_unavailable_node_plan
    from haute.errors import ConfigError
    from haute.parser import parse_pipeline_file

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    sidecar = tmp_path / "config" / "constant" / "rates.json"
    sidecar.parent.mkdir(parents=True)
    sidecar.write_text('{"values": {"base": 1}}\n', encoding="utf-8")
    (tmp_path / "main.py").write_text(
        'import haute\npipeline = haute.Pipeline("demo")\n\n\n'
        '@pipeline.constant(config="config/constant/rates.json", '
        'values=[{"name": "base", "value": "2"}], colour="red")\n'
        "def rates(): ...\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="'colour', 'values' would be ignored"):
        parse_pipeline_file(tmp_path / "main.py")
    document = load_pipeline_editor_document(tmp_path / "main.py", project_root=tmp_path)
    assert next(node for node in document.nodes if node.authored_id == "rates").availability == (
        "unavailable"
    )

    request = _request(tmp_path, "rates", "recover")
    plan = build_recover_unavailable_node_plan(project_root=tmp_path, request=request)
    outcomes = {(change.path, change.outcome) for change in plan.response.field_changes}
    assert ("/values", "removed") in outcomes
    assert ("/colour", "removed") in outcomes
    result = _apply(tmp_path, request)
    assert result.document.load_status == "ready"
    assert sidecar.read_text(encoding="utf-8") == '{\n  "values": {\n    "base": 1\n  }\n}\n'
    rates = next(node for node in result.document.nodes if node.authored_id == "rates")
    assert (rates.config or {})["values"] == [{"name": "base", "value": "1"}]
    source = (tmp_path / "main.py").read_text(encoding="utf-8")
    assert '@pipeline.constant(config="config/constant/rates.json")' in source
    assert "colour" not in source


def test_recover_reports_a_source_type_keyword_rather_than_converting_it(tmp_path):
    from haute._pipeline_repair import build_recover_unavailable_node_plan

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    sidecar = tmp_path / "config" / "model_scoring" / "score.json"
    sidecar.parent.mkdir(parents=True)
    sidecar.write_text('{"source_type": "run", "run_id": "abc"}\n', encoding="utf-8")
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline = haute.Pipeline("demo")\n\n\n'
        "@pipeline.polars\ndef quotes() -> pl.LazyFrame:\n"
        '    df = pl.LazyFrame({"x": [1]})\n    return df\n\n\n'
        '@pipeline.model_score(config="config/model_scoring/score.json", '
        'source_type="registered")\n'
        "def score(quotes): ...\n",
        encoding="utf-8",
    )

    plan = build_recover_unavailable_node_plan(
        project_root=tmp_path, request=_request(tmp_path, "score", "recover")
    )
    changes = [(change.path, change.outcome) for change in plan.response.field_changes]
    # The keyword is reported removed beside the sidecar's own source_type, which is kept.
    assert ("/source_type", "removed") in changes
    assert ("/source_type", "retained") in changes
    assert plan.response.previous_config is not None
    assert plan.response.previous_config["source_type"] == "run"


def test_a_recover_it_cannot_rebuild_names_the_nodes_own_diagnostic(tmp_path):
    """A camelCase discriminator is dropped, never renamed, so Recover cannot rebuild the
    node; its refusal names the key the settings need, not the candidate's own failure."""
    from haute._pipeline_repair import PipelineRepairError, build_recover_unavailable_node_plan

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\npipeline = haute.Pipeline("demo")\n\n\n'
        '@pipeline.data_input(config="in.json")\ndef source(): ...\n',
        encoding="utf-8",
    )
    (tmp_path / "in.json").write_text(
        json.dumps({"inputType": "file", "format": "parquet", "path": "in.parquet"}),
        encoding="utf-8",
    )

    with pytest.raises(PipelineRepairError) as refused:
        build_recover_unavailable_node_plan(
            project_root=tmp_path, request=_request(tmp_path, "source", "recover")
        )
    message = str(refused.value)
    assert message.startswith(
        "Recover settings cannot rebuild these settings: "
        "Node 'source' (dataInput) uses the camelCase keys"
    )
    assert "'inputType' is now 'input_type'" in message
    assert "discriminator" not in message
    assert "inputType" in (tmp_path / "in.json").read_text(encoding="utf-8")


def test_both_save_paths_write_one_sidecar_for_one_configuration(tmp_path):
    """The whole-document save and Recover write the same bytes, without the contract the
    decorator carries, whatever order the configuration's keys came in."""
    from haute._config_io import collect_node_configs
    from haute._types import GraphNode, NodeData, NodeType, PipelineGraph

    config = {
        "values": [{"name": "base", "value": "1"}, {"name": "Prämie", "value": "2"}],
        "contract": "opaque",
    }
    reordered = dict(reversed(list(config.items())))

    def whole_document(values: dict) -> str:
        node = GraphNode(
            id="rates",
            data=NodeData(label="rates", nodeType=NodeType.CONSTANT, config=values),
        )
        [content] = collect_node_configs(PipelineGraph(nodes=[node], edges=[])).values()
        return content

    assert whole_document(config) == whole_document(reordered)
    assert "contract" not in json.loads(whole_document(config))

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    sidecar = tmp_path / "config" / "constant" / "rates.json"
    sidecar.parent.mkdir(parents=True)
    # The file as written (values as a map, READ-28), its keys in another order, with a
    # retired key that makes the node unavailable until Recover.
    written = {"contract": "opaque", **json.loads(whole_document(config)), "retired": True}
    sidecar.write_text(json.dumps(written, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "main.py").write_text(
        'import haute\npipeline = haute.Pipeline("demo")\n\n\n'
        '@pipeline.constant(config="config/constant/rates.json")\n'
        "def rates(): ...\n",
        encoding="utf-8",
    )
    result = _apply(tmp_path, _request(tmp_path, "rates", "recover"))

    assert result.document.load_status == "ready"
    assert sidecar.read_text(encoding="utf-8") == whole_document(config)


def test_recover_regenerates_a_stale_contract_annotation(tmp_path):
    """A factor edited back to a draft leaves the saved annotation promising a
    column the node no longer creates, so the node cannot load. Recover rebuilds
    the node from its config file: the annotation is derived from the recovered
    settings rather than carried forward. Those settings imply their contract,
    so the regenerated decorator carries none, and no stale copy is left in the
    sidecar."""
    from haute._config_builder import resolve_parse_time_contract
    from haute._config_io import node_config_json
    from haute._pipeline_repair import build_recover_unavailable_node_plan
    from haute._types import NodeType

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\n\npipeline = haute.Pipeline("demo")\n\n\n'
        "@pipeline.polars\n"
        "def source() -> pl.LazyFrame:\n"
        '    df = pl.LazyFrame({"cover": ["comp"]})\n    return df\n\n\n'
        "@pipeline.banding(\n"
        '    config="config/banding/band.json",\n'
        '    contract={"inputs": ["cover"], "outputs": ["cover_band"]},\n'
        ")\n"
        "def band(source): ...\n\n\n"
        '# Wire nodes together - edges define data flow\npipeline.connect("source", "band")\n',
        encoding="utf-8",
        newline="\n",
    )
    draft = {
        "banding": "categorical",
        "column": "cover",
        "output_column": "cover_band",
        "rules": {},
        "default": None,
    }
    sidecar = tmp_path / "config" / "banding" / "band.json"
    sidecar.parent.mkdir(parents=True)
    sidecar.write_text(
        json.dumps({"factors": [draft], "contract": {"inputs": ["age"], "outputs": ["age_band"]}})
    )
    document = load_pipeline_editor_document(tmp_path / "main.py", project_root=tmp_path)
    target = next(node for node in document.nodes if node.authored_id == "band")
    assert target.availability == "unavailable"

    request = _request(tmp_path, "band", "recover")
    plan = build_recover_unavailable_node_plan(project_root=tmp_path, request=request)
    assert plan.response.repair_kind == "recover_node"
    result = _apply(tmp_path, request)

    assert result.document.load_status == "ready"
    source = (tmp_path / "main.py").read_text(encoding="utf-8")
    assert '@pipeline.banding(config="config/banding/band.json")\ndef band(source): ...\n' in source
    assert "cover_band" not in source
    node = next(item for item in result.document.nodes if item.authored_id == "band")
    assert "contract" not in (node.config or {})
    derived = resolve_parse_time_contract(NodeType.BANDING, node.config or {})
    assert (derived.inputs, derived.outputs) == (frozenset(), frozenset())
    # The draft's own bytes, its null default left unwritten (READ-27), and no contract.
    assert sidecar.read_text(encoding="utf-8") == node_config_json(
        NodeType.BANDING, {"factors": [draft]}, node_label="band"
    )
    assert json.loads(sidecar.read_text(encoding="utf-8")) == {
        "factors": [{key: value for key, value in draft.items() if key != "default"}]
    }


def test_recover_gives_a_refused_step_count_the_palette_default(tmp_path):
    """The worked example: a Scenario Expander sidecar from before the step_count rename
    (`steps: 11`) whose `step_count` was then hand-edited to 0. The recover applies: the
    stale `steps` is removed, and the count the engine refuses takes the palette's 21,
    reported as defaulted, so the written config loads."""
    from haute._config_io import collect_node_configs
    from haute._pipeline_repair import build_recover_unavailable_node_plan
    from haute._types import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
    from haute.codegen import graph_to_code

    graph = PipelineGraph(
        nodes=[
            GraphNode(
                id="quotes",
                data=NodeData(
                    label="quotes",
                    nodeType=NodeType.CONSTANT,
                    config={"values": [{"name": "quote_id", "value": "1"}]},
                ),
            ),
            GraphNode(
                id="grid",
                data=NodeData(
                    label="grid",
                    nodeType=NodeType.SCENARIO_EXPANDER,
                    config={
                        "column_name": "price",
                        "step_column": "scenario_index",
                        "min_value": 0.1,
                        "max_value": 0.3,
                        "step_count": 3,
                        "steps": [],
                    },
                ),
            ),
        ],
        edges=[GraphEdge(id="e_quotes_grid", source="quotes", target="grid")],
    )
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(graph_to_code(graph, pipeline_name="demo"))
    for rel_path, content in collect_node_configs(graph).items():
        config_file = tmp_path / rel_path
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text(content)
    sidecar = tmp_path / "config/expander/grid.json"
    stale = json.loads(sidecar.read_text())
    stale["step_count"] = 0
    stale["steps"] = 11
    sidecar.write_text(json.dumps(stale))
    document = load_pipeline_editor_document(tmp_path / "main.py", project_root=tmp_path)
    target = next(node for node in document.nodes if node.authored_id == "grid")
    assert target.availability == "unavailable"

    request = _request(tmp_path, "grid", "recover")
    plan = build_recover_unavailable_node_plan(project_root=tmp_path, request=request)

    assert plan.response.completeness == []
    outcomes = {(change.path, change.outcome) for change in plan.response.field_changes}
    assert ("/steps", "removed") in outcomes
    # The refusal's outcome replaces the value's: the plan lists it once.
    assert [
        change.outcome for change in plan.response.field_changes if change.path == "/step_count"
    ] == ["defaulted"]
    assert {
        change.reason
        for change in plan.response.field_changes
        if (change.path, change.outcome) == ("/step_count", "defaulted")
    } == {"The value was refused; replaced with the audited default."}
    result = _apply(tmp_path, request)
    assert result.completeness == []
    applied = next(node for node in result.document.nodes if node.authored_id == "grid")
    assert applied.availability == "ready"
    written = json.loads(sidecar.read_text())
    assert written["step_count"] == 21
    assert "steps" not in written


def test_recover_drops_the_row_key_an_expander_file_still_holds(tmp_path):
    """An Expander saved while its panel had a Row Key holds `quote_id`, which nothing read
    and which is no key of the config now. The node opens unavailable, naming the key, and
    its recover removes the key and leaves every other setting as it was."""
    from haute._config_io import collect_node_configs
    from haute._pipeline_repair import build_recover_unavailable_node_plan
    from haute._types import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
    from haute.codegen import graph_to_code

    settings = {
        "column_name": "price",
        "step_column": "scenario_index",
        "min_value": 0.1,
        "max_value": 0.3,
        "step_count": 3,
        "steps": [],
    }
    graph = PipelineGraph(
        nodes=[
            GraphNode(
                id="quotes",
                data=NodeData(
                    label="quotes",
                    nodeType=NodeType.CONSTANT,
                    config={"values": [{"name": "quote_id", "value": "1"}]},
                ),
            ),
            GraphNode(
                id="grid",
                data=NodeData(
                    label="grid", nodeType=NodeType.SCENARIO_EXPANDER, config=dict(settings)
                ),
            ),
        ],
        edges=[GraphEdge(id="e_quotes_grid", source="quotes", target="grid")],
    )
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(graph_to_code(graph, pipeline_name="demo"))
    for rel_path, content in collect_node_configs(graph).items():
        config_file = tmp_path / rel_path
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text(content)
    sidecar = tmp_path / "config/expander/grid.json"
    saved = json.loads(sidecar.read_text())
    sidecar.write_text(json.dumps({"quote_id": "quote_id", **saved}))

    document = load_pipeline_editor_document(tmp_path / "main.py", project_root=tmp_path)
    target = next(node for node in document.nodes if node.authored_id == "grid")
    assert target.availability == "unavailable"

    request = _request(tmp_path, "grid", "recover")
    plan = build_recover_unavailable_node_plan(project_root=tmp_path, request=request)
    outcomes = {change.path: change.outcome for change in plan.response.field_changes}
    assert outcomes.pop("/quote_id") == "removed"
    assert set(outcomes.values()) == {"retained"}
    result = _apply(tmp_path, request)
    applied = next(node for node in result.document.nodes if node.authored_id == "grid")
    assert applied.availability == "ready"
    assert json.loads(sidecar.read_text()) == saved


def test_recover_empty_locator_applies_as_incomplete(tmp_path):
    from haute._pipeline_repair import build_recover_unavailable_node_plan

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline=haute.Pipeline("demo")\n'
        '@pipeline.data_input(config="in.json")\ndef source(): ...\n'
    )
    (tmp_path / "in.json").write_text(
        json.dumps(
            {
                "input_type": "file",
                "format": "parquet",
                "mode": "scan",
                "path": "",
                "arguments": {},
                "code": "",
                "cacheMode": "snapshot",
            }
        )
    )
    request = _request(tmp_path, "source", "recover")
    plan = build_recover_unavailable_node_plan(project_root=tmp_path, request=request)
    assert [(entry.path, entry.code) for entry in plan.response.completeness] == [
        ("path", "required")
    ]
    result = _apply(tmp_path, request)
    assert result.document.load_status == "ready"
    node = next(item for item in result.document.nodes if item.authored_id == "source")
    assert node.availability == "ready"
    assert [(entry.element_id, entry.path) for entry in result.document.completeness] == [
        (node.recovery_id, "path")
    ]


def test_recover_refuses_unreadable_config_sidecars(tmp_path):
    # There is no draft archive: replacing an unreadable sidecar would discard
    # its contents, so recover fails loudly and leaves every byte unchanged.
    from haute._pipeline_repair import PipelineRepairError, build_recover_unavailable_node_plan

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline=haute.Pipeline("demo")\n'
        '@pipeline.constant(config="custom.json")\ndef source(): ...\n'
    )
    (tmp_path / "custom.json").write_text("{bad json")
    request = _request(tmp_path, "source", "recover")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(PipelineRepairError, match="unreadable"):
        build_recover_unavailable_node_plan(project_root=tmp_path, request=request)
    assert {p: p.read_bytes() for p in before} == before


_OUTPUT_CONFIG = {
    "output_type": "file",
    "format": "parquet",
    "mode": "sink",
    "path": "out.parquet",
    "arguments": {},
}


def _removed_code_change(result):
    changes = [change for change in result.field_changes if change.path == "/code"]
    assert [change.outcome for change in changes] == ["removed"]
    return changes[0]


def test_recover_replaces_a_body_a_type_without_code_never_runs(tmp_path):
    # The generated form before node declarations: a Data Output that returns
    # its input. The type carries no code, so the body has no place to go;
    # recover keeps the settings, regenerates the declaration and says so.
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline=haute.Pipeline("demo")\n'
        '@pipeline.data_input(config="a.json")\ndef source_a(): ...\n'
        '@pipeline.data_output(config="out.json", contract="opaque")\n'
        "def sink(source_a: pl.LazyFrame) -> pl.LazyFrame:\n"
        '    """"""\n    surprise = source_a.head()\n    return surprise\n'
    )
    (tmp_path / "a.json").write_text(
        json.dumps(
            {
                "input_type": "file",
                "format": "parquet",
                "mode": "scan",
                "path": "quotes.parquet",
                "arguments": {},
            }
        )
    )
    (tmp_path / "out.json").write_text(json.dumps(_OUTPUT_CONFIG))
    document = load_pipeline_editor_document(tmp_path / "main.py", project_root=tmp_path)
    assert next(n for n in document.nodes if n.authored_id == "sink").availability == (
        "unavailable"
    )
    request = _request(tmp_path, "sink", "recover")

    result = _apply(tmp_path, request)

    assert result.document.load_status == "ready"
    source = (tmp_path / "main.py").read_text()
    assert "def sink(source_a): ..." in source
    assert "surprise" not in source
    assert json.loads((tmp_path / "out.json").read_text())["path"] == "out.parquet"
    removed = _removed_code_change(result)
    assert "carries no code" in removed.reason
    main_diff = next(change.diff for change in result.changes if change.path == "main.py")
    assert "-    surprise = source_a.head()" in main_diff


def test_recover_never_moves_a_body_its_decorator_never_calls_into_a_hook(tmp_path):
    # A Data Input in the generated form before node declarations loads its
    # own frame and names no df. Moving that body into a df hook would load
    # the data twice (or, below an input, name a frame the hook never binds),
    # so recover drops it with the settings kept, and reports it.
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline=haute.Pipeline("demo")\n'
        '@pipeline.data_input(config="in.json", contract="opaque")\n'
        "def source() -> pl.LazyFrame:\n"
        '    """"""\n'
        "    from haute.graph_utils import resolve_data_input_from_config\n\n"
        '    df = resolve_data_input_from_config("in.json", base_dir=".")\n'
        '    df = df.with_columns(pl.lit(1).alias("SaleFlag"))\n'
        "    return df\n"
    )
    (tmp_path / "in.json").write_text(
        json.dumps(
            {
                "input_type": "file",
                "format": "parquet",
                "mode": "scan",
                "path": "quotes.parquet",
                "arguments": {},
                "contract": "opaque",
            }
        )
    )
    request = _request(tmp_path, "source", "recover")

    result = _apply(tmp_path, request)

    assert result.document.load_status == "ready"
    source = (tmp_path / "main.py").read_text()
    assert "def source(): ..." in source
    assert "resolve_data_input_from_config" not in source
    node = next(item for item in result.document.nodes if item.authored_id == "source")
    assert not (node.config or {}).get("code")
    assert json.loads((tmp_path / "in.json").read_text())["path"] == "quotes.parquet"
    removed = _removed_code_change(result)
    assert "first parameter df" in removed.reason
    main_diff = next(change.diff for change in result.changes if change.path == "main.py")
    assert "SaleFlag" in main_diff


_ORDERLESS_JOIN = (
    "@OWNER.polars\ndef quotes():\n"
    '    df = pl.LazyFrame({"quote_id": [1]})\n    return df\n\n'
    "@OWNER.polars\ndef rates():\n"
    '    df = pl.LazyFrame({"quote_id": [1], "rate": [2.0]})\n    return df\n\n'
    '@OWNER.edge_join(how="HOW", on=["quote_id"])\n'
    "def joined(quotes, rates): ...\n\n"
    'OWNER.connect("quotes", "joined", target_port="base")\n'
    'OWNER.connect("rates", "joined", target_port="join")\n'
)


def test_recover_gives_a_join_saved_without_its_order_the_order_for_its_type(tmp_path):
    # A join saved before its order was required fails the strict parse, so
    # it opens unavailable; recover writes its type's order into the decorator
    # (a right join's is right_left, not the palette's left_right).
    from haute.parser import parse_pipeline_file

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline = haute.Pipeline("demo")\n\n'
        + _ORDERLESS_JOIN.replace("OWNER", "pipeline").replace("HOW", "right")
    )
    document = load_pipeline_editor_document(tmp_path / "main.py", project_root=tmp_path)
    assert next(n for n in document.nodes if n.authored_id == "joined").availability == (
        "unavailable"
    )

    result = _apply(tmp_path, _request(tmp_path, "joined", "recover"))

    assert ("/maintain_order", "defaulted") in {
        (change.path, change.outcome) for change in result.field_changes
    }
    assert result.document.load_status == "ready"
    assert 'maintain_order="right_left"' in (tmp_path / "main.py").read_text()
    joined = parse_pipeline_file(tmp_path / "main.py").node_map["joined"]
    assert joined.data.config["maintain_order"] == "right_left"


def test_recover_gives_an_asof_join_the_palette_join_type(tmp_path):
    """Edge Join supports no asof join, a value outside the model's ``how``: Recover
    replaces the refused scalar with the palette's join type, reported as defaulted,
    and writes a config that loads."""
    from haute._pipeline_repair import build_recover_unavailable_node_plan

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline = haute.Pipeline("demo")\n\n'
        + _ORDERLESS_JOIN.replace("OWNER", "pipeline").replace("HOW", "asof")
    )
    request = _request(tmp_path, "joined", "recover")
    plan = build_recover_unavailable_node_plan(project_root=tmp_path, request=request)
    changes = {change.path: change for change in plan.response.field_changes}
    assert changes["/how"].outcome == "defaulted"
    assert changes["/how"].reason == "Invalid value replaced with the audited default."
    assert changes["/on"].outcome == "retained"
    assert plan.response.completeness == []

    result = _apply(tmp_path, request)
    assert result.document.load_status == "ready"
    joined = next(node for node in result.document.nodes if node.authored_id == "joined")
    assert joined.availability == "ready"
    assert joined.config["how"] == "left"
    assert joined.config["on"] == ["quote_id"]
    assert 'how="asof"' not in (tmp_path / "main.py").read_text(encoding="utf-8")


def test_recover_inside_a_submodel_keeps_a_local_pipeline_name_in_the_code(tmp_path):
    """The regenerated function is written on the submodel's receiver; the node's own
    code, which binds a local named ``pipeline``, is not rewritten."""
    from haute.schemas import PipelineRepairRecoverRequest

    parent = _submodel_with_an_unbound_node(tmp_path, parent_node="priced")
    child = tmp_path / "modules" / "Inputs.py"
    child.write_text(
        child.read_text(encoding="utf-8").replace(
            "    df = ghost\n",
            '    pipeline = pl.LazyFrame({"quote_id": [1]})\n    df = pipeline\n',
        ),
        encoding="utf-8",
    )
    document = load_pipeline_editor_document(parent, project_root=tmp_path)
    assert document.submodels is not None
    (definition,) = document.submodels.values()
    inner = next(n for n in definition.graph.nodes if n.authored_id == "uses")

    result = _apply(
        tmp_path,
        PipelineRepairRecoverRequest(
            source_file=document.source_file,
            source_revision=document.source_revision,
            target_source_file=inner.source_file,
            target_recovery_id=inner.recovery_id,
            action="recover",
        ),
    )

    assert result.document.load_status == "ready"
    source = child.read_text(encoding="utf-8")
    assert "@submodel.polars\ndef uses() -> pl.LazyFrame:\n" in source
    assert '    pipeline = pl.LazyFrame({"quote_id": [1]})\n    df = pipeline\n' in source


def test_recover_reaches_a_join_saved_without_its_order_inside_a_submodel(tmp_path):
    # The submodel's definition fails the strict parse, so its join opens
    # unavailable inside the definition, and recover rewrites the submodel file.
    from haute.schemas import PipelineRepairRecoverRequest

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    child = tmp_path / "modules" / "Inputs.py"
    child.parent.mkdir()
    child.write_text(
        "import haute\nimport polars as pl\n\n"
        'submodel = haute.Submodel("Inputs", definition_id="Inputs", input_ports=[], '
        'output_ports=[{"name": "joined", "source": {"node_id": "joined"}}], '
        'pipeline_dir="..")\n\n'
        + _ORDERLESS_JOIN.replace("OWNER", "submodel").replace("HOW", "left"),
        encoding="utf-8",
    )
    parent = tmp_path / "main.py"
    parent.write_text(
        "import haute\nimport polars as pl\n\nfrom modules import Inputs\n\n"
        'pipeline = haute.Pipeline("demo")\n\n'
        'pipeline.submodel(Inputs.submodel, "Inputs")\n',
        encoding="utf-8",
    )
    document = load_pipeline_editor_document(parent, project_root=tmp_path)
    assert document.submodels is not None
    (definition,) = document.submodels.values()
    target = next(n for n in definition.graph.nodes if n.authored_id == "joined")
    assert target.availability == "unavailable"

    result = _apply(
        tmp_path,
        PipelineRepairRecoverRequest(
            source_file=document.source_file,
            source_revision=document.source_revision,
            target_source_file=target.source_file,
            target_recovery_id=target.recovery_id,
            action="recover",
        ),
    )

    assert result.document.load_status == "ready"
    assert 'maintain_order="left_right"' in child.read_text(encoding="utf-8")


@pytest.mark.parametrize(("action", "sink_path"), [("recover", "out.parquet"), ("reset", "")])
def test_repair_works_down_a_broken_chain_leaving_the_target_blocked(tmp_path, action, sink_path):
    # Recovering or resetting a damaged downstream node must not require
    # healthy upstreams: its authored bindings stay trustworthy, and the
    # applied node may remain blocked solely by the still-broken upstream.
    from haute._config_io import config_path_for_node
    from haute._types import GraphNode, NodeData, NodeType
    from haute.codegen import _node_to_code

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    sink_config = {
        "output_type": "file",
        "format": "parquet",
        "mode": "sink",
        "path": "out.parquet",
        "arguments": {},
    }
    generated_sink = _node_to_code(
        GraphNode(
            id="sink",
            data=NodeData(label="sink", nodeType=NodeType.DATA_OUTPUT, config=sink_config),
        ),
        source_names=["source_a"],
        contract_source="declared",
    )
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline=haute.Pipeline("demo")\n'
        '@pipeline.data_input(config="a.json")\ndef source_a(): ...\n' + generated_sink
    )
    broken_input = {
        "input_type": "file",
        "format": "parquet",
        "mode": "scan",
        "path": "quotes.parquet",
        "arguments": {},
        "code": "",
        "cacheMode": "snapshot",
    }
    (tmp_path / "a.json").write_text(json.dumps(broken_input))
    sink_reference = tmp_path / config_path_for_node(NodeType.DATA_OUTPUT, "sink")
    sink_reference.parent.mkdir(parents=True, exist_ok=True)
    sink_reference.write_text(json.dumps({**sink_config, "cacheMode": "snapshot"}))
    document = load_pipeline_editor_document(tmp_path / "main.py", project_root=tmp_path)
    by_id = {node.authored_id: node for node in document.nodes}
    assert by_id["source_a"].availability == "unavailable"
    assert by_id["sink"].availability == "unavailable"
    upstream_bytes = (tmp_path / "a.json").read_bytes()

    request = _request(tmp_path, "sink", action)
    result = _apply(tmp_path, request)
    node = next(item for item in result.document.nodes if item.authored_id == "sink")
    assert node.availability == "blocked"
    written = json.loads(sink_reference.read_text())
    assert written["path"] == sink_path
    assert "cacheMode" not in written
    assert (tmp_path / "a.json").read_bytes() == upstream_bytes
    sibling = next(item for item in result.document.nodes if item.authored_id == "source_a")
    assert sibling.availability == "unavailable"


@pytest.mark.parametrize(
    ("reference", "content"),
    [
        pytest.param("missing.json", None, id="config-file-missing"),
        pytest.param(
            "in.json",
            {"input_type": "carrier-pigeon", "path": "quotes.parquet", "arguments": {}},
            id="unknown-provider",
        ),
    ],
)
def test_recover_refuses_settings_with_no_provider_and_reset_replaces_them(
    tmp_path, reference, content
):
    # Nothing is left for Recover to keep: it refuses naming Reset, where it
    # used to fail with a server error, and Reset starts the node afresh.
    from haute._pipeline_repair import PipelineRepairError, build_recover_unavailable_node_plan

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline = haute.Pipeline("demo")\n'
        f'@pipeline.data_input(config="{reference}")\ndef source(): ...\n'
    )
    if content is not None:
        (tmp_path / reference).write_text(json.dumps(content))

    with pytest.raises(PipelineRepairError) as refused:
        build_recover_unavailable_node_plan(
            project_root=tmp_path, request=_request(tmp_path, "source", "recover")
        )
    assert refused.value.code == "repair_action_unsupported"
    assert "Reset node" in refused.value.message

    assert _apply(tmp_path, _request(tmp_path, "source", "reset")).document.load_status == "ready"


@pytest.mark.parametrize("action", ["recover", "reset"])
def test_an_async_node_is_rewritten_as_a_plain_function(tmp_path, action):
    # The parser refuses an async node; both actions find it and write a plain
    # def, and Recover keeps its body.
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline = haute.Pipeline("demo")\n\n'
        "@pipeline.polars\ndef quotes():\n"
        '    df = pl.LazyFrame({"quote_id": [1]})\n    return df\n\n'
        "@pipeline.polars\nasync def later(quotes):\n    df = quotes.head(1)\n    return df\n"
    )

    result = _apply(tmp_path, _request(tmp_path, "later", action))

    assert result.document.load_status == "ready"
    source = (tmp_path / "main.py").read_text()
    assert "async def" not in source
    assert ("df = quotes.head(1)" in source) is (action == "recover")


def _submodel_with_an_unbound_node(root: Path, *, parent_node: str) -> Path:
    """A submodel whose `uses` names an input it does not have; the parent's node is named."""
    (root / "haute.toml").write_text('[project]\nname="demo"\n')
    child = root / "modules" / "Inputs.py"
    child.parent.mkdir()
    child.write_text(
        "import haute\nimport polars as pl\n\n"
        'submodel = haute.Submodel("Inputs", definition_id="Inputs", input_ports=[], '
        'output_ports=[{"name": "out", "source": {"node_id": "quotes"}}], '
        'pipeline_dir="..")\n\n'
        "@submodel.polars\ndef quotes():\n"
        '    df = pl.LazyFrame({"quote_id": [1]})\n    return df\n\n'
        "@submodel.polars\ndef uses(ghost: pl.LazyFrame) -> pl.LazyFrame:\n"
        "    df = ghost\n    return df\n",
        encoding="utf-8",
    )
    parent = root / "main.py"
    parent.write_text(
        "import haute\nimport polars as pl\n\nfrom modules import Inputs\n\n"
        'pipeline = haute.Pipeline("demo")\n\n'
        f"@pipeline.polars\ndef {parent_node}(out: pl.LazyFrame) -> pl.LazyFrame:\n"
        "    df = out\n    return df\n\n"
        'pipeline.submodel(Inputs.submodel, "Inputs")\n'
        f'pipeline.connect("Inputs", "{parent_node}", source_port="out")\n',
        encoding="utf-8",
    )
    return parent


def test_a_binding_failure_inside_a_submodel_is_that_nodes_to_recover(tmp_path):
    # The submodel file's own parse refuses the node, so its definition is
    # unavailable with the node in it, where Recover rebinds it.
    from haute.schemas import PipelineRepairRecoverRequest

    parent = _submodel_with_an_unbound_node(tmp_path, parent_node="priced")
    document = load_pipeline_editor_document(parent, project_root=tmp_path)
    assert next(n for n in document.nodes if n.authored_id == "Inputs").availability == (
        "unavailable"
    )
    assert document.submodels is not None
    (definition,) = document.submodels.values()
    inner = next(n for n in definition.graph.nodes if n.authored_id == "uses")
    assert inner.availability == "unavailable"

    result = _apply(
        tmp_path,
        PipelineRepairRecoverRequest(
            source_file=document.source_file,
            source_revision=document.source_revision,
            target_source_file=inner.source_file,
            target_recovery_id=inner.recovery_id,
            action="recover",
        ),
    )

    assert result.document.load_status == "ready"
    # It has no connected input, so it takes no parameter.
    assert "def uses() -> pl.LazyFrame:" in (tmp_path / "modules" / "Inputs.py").read_text(
        encoding="utf-8"
    )


def test_a_binding_failure_inside_a_submodel_never_blames_a_parent_node_of_its_name(tmp_path):
    parent = _submodel_with_an_unbound_node(tmp_path, parent_node="uses")

    document = load_pipeline_editor_document(parent, project_root=tmp_path)

    root_uses = next(n for n in document.nodes if n.authored_id == "uses")
    assert root_uses.availability == "blocked"
    assert document.submodels is not None
    (definition,) = document.submodels.values()
    assert next(n for n in definition.graph.nodes if n.authored_id == "uses").availability == (
        "unavailable"
    )


_TWO_SOURCES = (
    'import haute\nimport polars as pl\npipeline = haute.Pipeline("demo")\n\n'
    "@pipeline.polars\ndef quotes():\n"
    '    df = pl.LazyFrame({"quote_id": [1]})\n    return df\n\n'
)


def test_a_config_reference_that_is_not_a_path_leaves_only_its_node_to_reset(tmp_path):
    # It failed the whole document; now its node is unavailable and Reset
    # writes the node afresh with a config file of its own.
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        _TWO_SOURCES + "@pipeline.banding(config=1)\ndef banded(quotes): ...\n"
    )
    document = load_pipeline_editor_document(tmp_path / "main.py", project_root=tmp_path)
    assert document.load_status == "degraded"
    by_id = {node.authored_id: node for node in document.nodes}
    assert by_id["quotes"].availability == "ready"
    assert by_id["banded"].availability == "unavailable"

    result = _apply(tmp_path, _request(tmp_path, "banded", "reset"))

    assert result.document.load_status == "ready"
    assert "config=1" not in (tmp_path / "main.py").read_text()


def test_recover_drops_an_unreadable_contract_and_keeps_the_code(tmp_path):
    # It failed the whole document; Recover derives the annotation again from
    # the settings, as for a stale one, and the code survives (Reset would not).
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        _TWO_SOURCES + '@pipeline.polars(contract="none")\ndef later(quotes):\n'
        "    df = quotes.head(1)\n    return df\n"
    )

    result = _apply(tmp_path, _request(tmp_path, "later", "recover"))

    assert result.document.load_status == "ready"
    assert ("/contract", "removed") in {
        (change.path, change.outcome) for change in result.field_changes
    }
    source = (tmp_path / "main.py").read_text()
    assert 'contract="none"' not in source
    assert "df = quotes.head(1)" in source


def test_reset_writes_a_model_score_without_loading_a_model(tmp_path):
    # Reset derived the annotation as a save does, resolving the model; a new
    # Model Score has none yet, so every Reset of one was refused.
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    sidecar = tmp_path / "config" / "model_scoring" / "scored.json"
    sidecar.parent.mkdir(parents=True)
    sidecar.write_text(json.dumps({"frobnicate": 1}))
    (tmp_path / "main.py").write_text(
        _TWO_SOURCES + '@pipeline.model_score(config="config/model_scoring/scored.json")\n'
        "def scored(quotes): ...\n"
        'pipeline.connect("quotes", "scored")\n'
    )

    result = _apply(tmp_path, _request(tmp_path, "scored", "reset"))

    assert result.document.load_status == "ready"
    assert "frobnicate" not in sidecar.read_text()


def test_reset_refuses_an_edge_join_and_recover_keeps_its_keys(tmp_path):
    # A new join has no keys, and a join without keys cannot be written.
    from haute._pipeline_repair import PipelineRepairError, build_recover_unavailable_node_plan

    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline = haute.Pipeline("demo")\n\n'
        + _ORDERLESS_JOIN.replace("OWNER", "pipeline").replace("HOW", "left")
    )

    with pytest.raises(PipelineRepairError, match="cannot be reset") as refused:
        build_recover_unavailable_node_plan(
            project_root=tmp_path, request=_request(tmp_path, "joined", "reset")
        )
    assert refused.value.code == "repair_action_unsupported"

    assert _apply(tmp_path, _request(tmp_path, "joined", "recover")).document.load_status == (
        "ready"
    )
    assert 'on=["quote_id"]' in (tmp_path / "main.py").read_text()


def test_recover_commits_in_a_file_a_stray_statement_keeps_degraded(tmp_path):
    # The file parses once the node is recovered, but a statement a save would
    # drop keeps it degraded; the commit took that for a failed repair and
    # rolled every repair in such a file back.
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    (tmp_path / "main.py").write_text(
        'import haute\nimport polars as pl\npipeline = haute.Pipeline("demo")\n\n'
        + _ORDERLESS_JOIN.replace("OWNER", "pipeline").replace("HOW", "left")
        + "\nrate = 1.5\n"
    )

    result = _apply(tmp_path, _request(tmp_path, "joined", "recover"))

    assert result.document.load_status == "degraded"
    assert [diagnostic.code for diagnostic in result.document.diagnostics] == [
        "unkept_module_statement"
    ]
    assert 'maintain_order="left_right"' in (tmp_path / "main.py").read_text()


_PORT_FED = {
    "edge-join": (
        '{"node_id": "result", "handle_id": "base"}',
        "@submodel.polars\ndef rates():\n"
        '    df = pl.LazyFrame({"quote_id": [1], "rate": [2.0]})\n    return df\n\n'
        '@submodel.edge_join(how="left", on=["quote_id"])\ndef result(records, rates): ...\n\n'
        'submodel.connect("rates", "result", target_port="join")\n',
        'maintain_order="left_right"',
    ),
    "polars": (
        '{"node_id": "result"}',
        '@submodel.polars(contract="none")\ndef result(records):\n'
        "    df = records.head(1)\n    return df\n",
        "df = records.head(1)",
    ),
}


@pytest.mark.parametrize("kind", sorted(_PORT_FED))
def test_recover_keeps_the_input_a_submodel_port_feeds(tmp_path, kind):
    # A node inside a submodel is fed by the definition's public input port as
    # well as by its edges; regenerated from the edges alone, it lost that
    # input (a join without its base, a Polars node without its parameter).
    from haute.schemas import PipelineRepairRecoverRequest

    port_target, child_body, kept = _PORT_FED[kind]
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    child = tmp_path / "modules" / "Inputs.py"
    child.parent.mkdir()
    child.write_text(
        "import haute\nimport polars as pl\n\n"
        'submodel = haute.Submodel("Inputs", definition_id="Inputs", '
        f'input_ports=[{{"name": "records", "targets": [{port_target}]}}], '
        'output_ports=[{"name": "out", "source": {"node_id": "result"}}], '
        'pipeline_dir="..")\n\n' + child_body,
        encoding="utf-8",
    )
    parent = tmp_path / "main.py"
    parent.write_text(
        "import haute\nimport polars as pl\n\nfrom modules import Inputs\n\n"
        'pipeline = haute.Pipeline("demo")\n\n'
        "@pipeline.polars\ndef quotes():\n"
        '    df = pl.LazyFrame({"quote_id": [1]})\n    return df\n\n'
        'pipeline.submodel(Inputs.submodel, "Inputs")\n'
        'pipeline.connect("quotes", "Inputs", target_port="records")\n',
        encoding="utf-8",
    )
    document = load_pipeline_editor_document(parent, project_root=tmp_path)
    assert document.submodels is not None
    (definition,) = document.submodels.values()
    inner = next(n for n in definition.graph.nodes if n.authored_id == "result")
    assert inner.availability == "unavailable"

    result = _apply(
        tmp_path,
        PipelineRepairRecoverRequest(
            source_file=document.source_file,
            source_revision=document.source_revision,
            target_source_file=inner.source_file,
            target_recovery_id=inner.recovery_id,
            action="recover",
        ),
    )

    assert result.document.load_status == "ready"
    source = child.read_text(encoding="utf-8")
    assert "records" in source.split("def result(", 1)[1].split(")", 1)[0]
    assert kept in source


def _transform_with_binding(root: Path, *, signature: str) -> Path:
    """A transform made unavailable by a contract= that cannot be read."""
    (root / "haute.toml").write_text('[project]\nname = "demo"\n')
    parent = root / "main.py"
    parent.write_text(
        "import haute\nimport polars as pl\n"
        'pipeline = haute.Pipeline("demo")\n'
        "@pipeline.polars\ndef source():\n"
        '    df = pl.LazyFrame({"x": [100.0]})\n    return df\n'
        f"@pipeline.polars(contract=7)\ndef scaled({signature}):\n"
        '    df = source.with_columns(y=pl.col("x") * factor)\n    return df\n',
        encoding="utf-8",
    )
    return parent


def test_recover_keeps_a_transforms_keyword_only_parameters(tmp_path):
    parent = _transform_with_binding(tmp_path, signature="source, *, factor=1.2")
    document = load_pipeline_editor_document(parent, project_root=tmp_path)
    scaled = next(node for node in document.nodes if node.authored_id == "scaled")
    assert scaled.availability == "unavailable"

    _apply(tmp_path, _request(tmp_path, "scaled", "recover"))

    assert "def scaled(source: pl.LazyFrame, *, factor=1.2) -> pl.LazyFrame:" in (
        parent.read_text(encoding="utf-8")
    )


def test_recover_reports_a_keyword_only_form_it_cannot_keep(tmp_path):
    from haute._pipeline_repair import build_recover_unavailable_node_plan

    _transform_with_binding(tmp_path, signature="source, *, factor")

    plan = build_recover_unavailable_node_plan(
        project_root=tmp_path, request=_request(tmp_path, "scaled", "recover")
    )

    (change,) = [
        change for change in plan.response.field_changes if change.path == "/keyword_parameters"
    ]
    assert change.outcome == "removed"
    assert "'factor' has no default" in change.reason


def _input_shared_with_a_submodel(root: Path, *, broken: bool) -> Path:
    """A Data Input at the root and one inside a submodel that both name one config file."""
    (root / "haute.toml").write_text('[project]\nname = "demo"\n')
    (root / "config").mkdir()
    (root / "config" / "shared_input.json").write_text(
        json.dumps({"input_type": "file", "format": "csv", "mode": "scan", "path": "q.csv"})
    )
    child = root / "modules" / "Inputs.py"
    child.parent.mkdir()
    child.write_text(
        "import haute\nimport polars as pl\n\n"
        'submodel = haute.Submodel("Inputs", definition_id="Inputs", input_ports=[], '
        'output_ports=[{"name": "output_1", "source": {"node_id": "inner"}}], '
        'pipeline_dir="..")\n\n'
        '@submodel.data_input(config="config/shared_input.json")\ndef inner(): ...\n',
        encoding="utf-8",
    )
    keyword = ", bogus=1" if broken else ""
    parent = root / "main.py"
    parent.write_text(
        "import haute\nimport polars as pl\n\nfrom modules import Inputs\n\n"
        'pipeline = haute.Pipeline("demo")\n\n'
        f'@pipeline.data_input(config="config/shared_input.json"{keyword})\n'
        "def source(): ...\n\n"
        'pipeline.submodel(Inputs.submodel, "Inputs")\n',
        encoding="utf-8",
    )
    return parent


def test_reset_refuses_a_config_a_node_inside_a_submodel_shares(tmp_path):
    from haute._pipeline_repair import PipelineRepairError, build_recover_unavailable_node_plan

    _input_shared_with_a_submodel(tmp_path, broken=True)
    shared = tmp_path / "config" / "shared_input.json"
    before = shared.read_bytes()

    with pytest.raises(
        PipelineRepairError,
        match="This config is shared by another node and cannot be reset independently.",
    ):
        build_recover_unavailable_node_plan(
            project_root=tmp_path, request=_request(tmp_path, "source", "reset")
        )

    assert shared.read_bytes() == before


@pytest.mark.parametrize("broken", [True, False], ids=["root-degraded", "ready"])
def test_a_parsed_node_names_the_config_file_its_decorator_names(tmp_path, broken):
    """A graph the strict parse read records the file each decorator names, as the
    recovery pass does, so no node sharing it is taken for its sole owner."""
    parent = _input_shared_with_a_submodel(tmp_path, broken=broken)
    document = load_pipeline_editor_document(parent, project_root=tmp_path)
    assert document.submodels is not None
    (definition,) = document.submodels.values()
    nodes = [
        *(node for node in document.nodes if node.authored_id == "source"),
        *(node for node in definition.graph.nodes if node.authored_id == "inner"),
    ]

    assert [node.config_reference for node in nodes] == ["config/shared_input.json"] * 2
    assert not any(node.scoped_editable for node in nodes)


@pytest.mark.parametrize(
    ("source", "kept"),
    [
        ({"alias": "champion"}, {"alias": "champion"}),
        ({"version": "3"}, {"version": "3"}),
        ({}, {"version": "latest"}),
    ],
    ids=["follows-an-alias", "pins-a-version", "names-neither"],
)
def test_recover_gives_a_model_score_no_default_its_settings_exclude(tmp_path, source, kept):
    """A key a new node's defaults fill is left out where the kept settings exclude it:
    a version beside an alias. Without the alias the default version still fills it."""
    (tmp_path / "haute.toml").write_text('[project]\nname="demo"\n')
    sidecar = tmp_path / "config" / "model_scoring" / "scored.json"
    sidecar.parent.mkdir(parents=True)
    saved = {
        "source_type": "registered",
        "registered_model": "motor_freq",
        "task": "regression",
        "output_column": "prediction",
        "retired_setting": True,
        **source,
    }
    sidecar.write_text(json.dumps(saved))
    (tmp_path / "main.py").write_text(
        _TWO_SOURCES + '@pipeline.model_score(config="config/model_scoring/scored.json")\n'
        "def scored(quotes): ...\n"
        'pipeline.connect("quotes", "scored")\n'
    )

    result = _apply(tmp_path, _request(tmp_path, "scored", "recover"))

    assert result.document.load_status == "ready"
    written = json.loads(sidecar.read_text())
    assert "retired_setting" not in written
    assert written["registered_model"] == "motor_freq"
    assert {key: written.get(key) for key in ("alias", "version") if key in written} == kept
