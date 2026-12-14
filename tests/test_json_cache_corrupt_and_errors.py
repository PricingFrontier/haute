"""Error contracts of schema inference, and inferred schemas building cleanly.

- a scalar array must build its table snapshots cleanly from an inferred schema;
- a nested array must surface a structured 422 naming the field — never an
  opaque 500;
- ``POST /api/json-cache/infer`` answers a missing, corrupt or unreadable file
  with a 4xx/5xx the frontend can show.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import msgspec
import polars as pl
import pytest
from fastapi.testclient import TestClient

from haute._json_shred._cache import load_v2_api_source
from tests._project import project_app, use_project
from tests.conftest import build_test_api_input_snapshots


def _built_frames(data_path: Path, config: dict[str, Any]) -> dict[str, Any]:
    """Build the inferred schema's table snapshots and read every table back."""
    build_test_api_input_snapshots(data_path, config)
    return {
        label: frame.collect()
        for label, frame in load_v2_api_source(str(data_path), config, read_snapshots=True).items()
    }


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    use_project(tmp_path)
    app = project_app()

    return TestClient(app)


def _root_schema(columns: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "path": "data.json",
        "contract": "json",
        "tables": [
            {
                "path": "$[:]",
                "label": "root",
                "emit": True,
                "row_id_column": None,
                "columns": columns,
            }
        ],
    }


# ---------------------------------------------------------------------------
# Loud, structured failures (never an opaque 500)
# ---------------------------------------------------------------------------


def test_infer_nested_array_returns_422_naming_field(client: TestClient, tmp_path: Path) -> None:
    (tmp_path / "data.json").write_text(json.dumps([{"id": 1, "matrix": [[1, 2], [3, 4]]}]))
    resp = client.post("/api/json-cache/infer", json={"path": "data.json"})
    assert resp.status_code == 422
    body = resp.json()
    assert body["type"] == "ApiInputSchemaError"
    assert "matrix" in body["detail"]


def test_infer_rejects_non_identifier_key_before_returning_schema(
    client: TestClient, tmp_path: Path
) -> None:
    (tmp_path / "data.json").write_text(json.dumps([{"policy-id": 1}]))

    resp = client.post("/api/json-cache/infer", json={"path": "data.json"})

    assert resp.status_code == 422
    body = resp.json()
    assert body["type"] == "ApiInputSchemaError"
    assert "policy-id" in body["detail"]
    assert "rename" in body["detail"].lower()


def test_infer_missing_data_file_returns_404(client: TestClient, tmp_path: Path) -> None:
    resp = client.post("/api/json-cache/infer", json={"path": "missing.json"})
    assert resp.status_code == 404


def test_infer_then_build_scalar_array_end_to_end(client: TestClient, tmp_path: Path) -> None:
    """The headline repro, through the HTTP layer: infer → enable child → build → 200."""
    (tmp_path / "data.json").write_text(
        json.dumps(
            [
                {"policy_id": 1, "coverages": ["TPFT", "comprehensive"]},
                {"policy_id": 2, "coverages": ["home"]},
            ]
        )
    )
    infer = client.post("/api/json-cache/infer", json={"path": "data.json"})
    assert infer.status_code == 200, infer.text
    tables = infer.json()["tables"]
    labels_by_path = {t["path"]: t["label"] for t in tables}
    assert labels_by_path == {
        "$[:]": "quote_info",
        "$[:].coverages[:]": "coverages",
    }
    for t in tables:
        t["emit"] = True  # user opts the child table in

    frames = _built_frames(tmp_path / "data.json", {"tables": tables})
    # 2 policy rows + 3 coverage rows = 5 across the two emitted ports.
    assert {label: frame.height for label, frame in frames.items()} == {
        "quote_info": 2,
        "coverages": 3,
    }


def test_ndjson_alias_infers_and_builds_end_to_end(client: TestClient, tmp_path: Path) -> None:
    (tmp_path / "events.ndjson").write_text(
        '{"id":1,"kind":"start"}\n{"id":2,"kind":"finish"}\n',
        encoding="utf-8",
    )

    infer = client.post("/api/json-cache/infer", json={"path": "events.ndjson"})
    assert infer.status_code == 200, infer.text

    frames = _built_frames(tmp_path / "events.ndjson", {"tables": infer.json()["tables"]})

    assert frames["quote_info"].height == 2
    assert dict(frames["quote_info"].schema) == {"id": pl.Int64, "kind": pl.String}


def test_inferred_string_widening_builds_mixed_json_scalars(
    client: TestClient, tmp_path: Path
) -> None:
    data_path = tmp_path / "data.json"
    data_path.write_text(
        json.dumps([{"code": 100}, {"code": "A1"}, {"code": True}]),
        encoding="utf-8",
    )
    infer = client.post("/api/json-cache/infer", json={"path": "data.json"})
    assert infer.status_code == 200, infer.text
    tables = infer.json()["tables"]
    code = next(column for column in tables[0]["columns"] if column["name"] == "code")
    assert code["type"] == "str"

    frames = _built_frames(data_path, {"tables": tables})
    assert dict(frames["quote_info"].schema) == {"code": pl.String}
    assert frames["quote_info"]["code"].to_list() == ["100", "A1", "true"]


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    """A fresh tmp dir as the project the route anchors paths to."""
    use_project(tmp_path)
    return tmp_path


class TestInferExceptions:
    def test_infer_data_file_not_found_returns_404(self, client: TestClient) -> None:
        resp = client.post("/api/json-cache/infer", json={"path": "data/nope.json"})
        assert resp.status_code == 404
        assert "Data file not found" in resp.json()["detail"]

    def test_infer_malformed_json_returns_422(self, client: TestClient, project: Path) -> None:
        data_dir = project / "data"
        data_dir.mkdir()
        (data_dir / "broken.json").write_bytes(b"{ broken")
        resp = client.post("/api/json-cache/infer", json={"path": "data/broken.json"})
        assert resp.status_code == 422
        # Named from the project root, with the fault's place, as a build names it.
        assert resp.json()["detail"] == (
            "data/broken.json is not valid JSON: Expecting property name enclosed in double quotes "
            "at line 1, column 3."
        )

    def test_infer_an_empty_json_file_returns_422_naming_it(
        self, client: TestClient, project: Path
    ) -> None:
        (project / "data").mkdir()
        (project / "data" / "empty.json").write_bytes(b"")
        resp = client.post("/api/json-cache/infer", json={"path": "data/empty.json"})
        assert resp.status_code == 422
        assert resp.json()["detail"] == (
            "data/empty.json is empty, so it is not JSON. A JSON file that holds no quotes is []."
        )

    def test_infer_generic_exception_returns_500(self, client: TestClient, project: Path) -> None:
        """Unexpected internal error during inference → 500 with opaque detail."""
        data_dir = project / "data"
        data_dir.mkdir()
        (data_dir / "ok.json").write_bytes(msgspec.json.encode([{"x": 1}]))
        with patch(
            "haute._json_shred._inference.infer_v2_schema_from_data",
            side_effect=RuntimeError("infer boom"),
        ):
            resp = client.post("/api/json-cache/infer", json={"path": "data/ok.json"})
        assert resp.status_code == 500
        assert "infer boom" not in resp.text
