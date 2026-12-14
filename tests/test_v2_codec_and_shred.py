"""API-input schema recognition, validation, and per-port shredding.

Layered:

1. ``validate_v2_schema`` / path helpers — pure functions, exhaustive
   edge cases.
2. ``shred_to_buffers`` — algorithm correctness on rating-shaped
   nested-array data (including ancestor-column distribution).
3. ``build_test_api_input_snapshots`` + ``load_v2_api_source`` — the input
   snapshot store round-trip (build every emitting table, lease it back).
"""

from __future__ import annotations

import json
import keyword
import re
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from haute._api_input_schema import (
    ApiInputSchemaError,
    ColumnV2,
    parse_column_path,
    parse_table_path,
    validate_v2_schema,
)
from haute._json_shred import _shred
from haute._json_shred._cache import load_v2_api_source
from haute._json_shred._shred import (
    _SCALAR_VALUE_LEAF,
    ShredSkipStats,
    _coerce_scalar,
    _compile_row_reader,
    _resolve_leaf,
    _WalkSpec,
    shred_request,
    shred_to_buffers,
)
from tests._project import use_project
from tests._property_budget import pr_budget
from tests.conftest import build_test_api_input_snapshots

# ─── Path helpers ─────────────────────────────────────────────────


def test_parse_table_path_root() -> None:
    assert parse_table_path("$[:]") == ()


def test_parse_table_path_one_level() -> None:
    # [:] is the only accepted array selector; segments carry is_array.
    assert parse_table_path("$[:].drivers[:]") == (("drivers", True),)


def test_parse_table_path_two_levels() -> None:
    assert parse_table_path("$[:].drivers[:].licenses[:]") == (
        ("drivers", True),
        ("licenses", True),
    )


def test_parse_table_path_rejects_malformed() -> None:
    with pytest.raises(ApiInputSchemaError):
        parse_table_path("drivers[:]")  # no $[:] prefix
    with pytest.raises(ApiInputSchemaError):
        parse_table_path("$[:].drivers")  # missing [:] at iteration depth
    with pytest.raises(ApiInputSchemaError):
        parse_table_path("$[:]..drivers[:]")  # empty segment


def test_parse_column_path_simple() -> None:
    assert parse_column_path("$[:].drivers[:].driver_id", "$[:].drivers[:]") == "driver_id"


def test_parse_column_path_nested_dotted() -> None:
    assert (
        parse_column_path(
            "$[:].drivers[:].profile.age",
            "$[:].drivers[:]",
        )
        == "profile.age"
    )


def test_parse_column_path_rejects_unrelated() -> None:
    with pytest.raises(ApiInputSchemaError):
        parse_column_path("$[:].vehicles[:].id", "$[:].drivers[:]")


def test_validate_rejects_non_identifier_dot_key() -> None:
    # Charset tightening: a non-identifier dot key (digit-leading) is rejected,
    # where the old loose INPUT parser accepted any non-`[`/`]` key.
    cfg = {
        "path": "data.json",
        "tables": [
            {
                "path": "$[:]",
                "label": "root",
                "emit": True,
                "columns": [
                    {"name": "y2024", "path": "$[:].2024", "type": "int", "selected": True},
                ],
            },
        ],
    }
    with pytest.raises(ApiInputSchemaError):
        validate_v2_schema(cfg)


# ─── validate_v2_schema ────────────────────────────────────────────


def _minimal_v2() -> dict[str, Any]:
    return {
        "path": "data.json",
        "contract": "opaque",
        "tables": [
            {
                "path": "$[:]",
                "label": "policies",
                "emit": True,
                "columns": [
                    {
                        "name": "policy_id",
                        "path": "$[:].policy_id",
                        "type": "int",
                        "status": "Confirmed",
                        "selected": True,
                    },
                ],
            },
        ],
    }


def test_validate_v2_schema_accepts_minimal() -> None:
    validate_v2_schema(_minimal_v2())  # raises on failure


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        pytest.param("emit", 1, "v2 tables[0].emit must be a bool", id="emit-int"),
        pytest.param("emit", "true", "v2 tables[0].emit must be a bool", id="emit-string"),
        pytest.param(
            "selected",
            0,
            "v2 tables[0].columns[0].selected must be a bool",
            id="selected-int",
        ),
        pytest.param(
            "selected",
            "false",
            "v2 tables[0].columns[0].selected must be a bool",
            id="selected-string",
        ),
        pytest.param(
            "status",
            None,
            "v2 tables[0].columns[0].status must be Confirmed or Inferred",
            id="status-null",
        ),
        pytest.param(
            "status",
            True,
            "v2 tables[0].columns[0].status must be Confirmed or Inferred",
            id="status-bool",
        ),
        pytest.param(
            "status",
            "Pending",
            "v2 tables[0].columns[0].status must be Confirmed or Inferred",
            id="status-unknown",
        ),
        pytest.param(
            "status",
            ["Confirmed"],
            "v2 tables[0].columns[0].status must be Confirmed or Inferred",
            id="status-list",
        ),
        pytest.param(
            "origin",
            "pasted",
            "v2 tables[0].columns[0].origin must be inferred, inherited or manual",
            id="origin-unknown",
        ),
        pytest.param(
            "origin",
            None,
            "v2 tables[0].columns[0].origin must be inferred, inherited or manual",
            id="origin-null",
        ),
        pytest.param(
            "origin",
            [],
            "v2 tables[0].columns[0].origin must be inferred, inherited or manual",
            id="origin-list",
        ),
        pytest.param("key", 1, "v2 tables[0].columns[0].key must be a bool", id="key-int"),
        pytest.param("key", "true", "v2 tables[0].columns[0].key must be a bool", id="key-string"),
    ],
)
def test_validate_v2_schema_rejects_invalid_declared_scalars(
    field: str, value: Any, message: str
) -> None:
    cfg = _minimal_v2()
    target = cfg["tables"][0] if field == "emit" else cfg["tables"][0]["columns"][0]
    target[field] = value

    with pytest.raises(ApiInputSchemaError, match=f"^{re.escape(message)}$"):
        validate_v2_schema(cfg)


@pytest.mark.parametrize("emit", [False, True])
@pytest.mark.parametrize("selected", [False, True])
@pytest.mark.parametrize("status", ["Confirmed", "Inferred"])
def test_validate_v2_schema_accepts_declared_scalars(
    emit: bool, selected: bool, status: str
) -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["emit"] = emit
    cfg["tables"][0]["columns"][0]["selected"] = selected
    cfg["tables"][0]["columns"][0]["status"] = status

    validate_v2_schema(cfg)


@pytest.mark.parametrize("origin", ["inferred", "inherited", "manual"])
@pytest.mark.parametrize("key", [False, True])
def test_validate_v2_schema_accepts_the_editor_provenance(origin: str, key: bool) -> None:
    """``origin`` and ``key`` are declared column fields the editor writes and the run
    never reads (``ColumnV2``)."""
    cfg = _minimal_v2()
    cfg["tables"][0]["columns"][0].update(origin=origin, key=key)

    validate_v2_schema(cfg)
    assert {"origin", "key"} <= set(ColumnV2.__annotations__)


def test_validate_v2_schema_accepts_missing_declared_scalars() -> None:
    cfg = _minimal_v2()
    del cfg["tables"][0]["emit"]
    del cfg["tables"][0]["columns"][0]["selected"]
    del cfg["tables"][0]["columns"][0]["status"]

    validate_v2_schema(cfg)


@pytest.mark.parametrize(
    "label",
    [
        pytest.param("quote id", id="embedded-space"),
        pytest.param("1st_frame", id="leading-digit"),
        pytest.param("with-hyphen", id="hyphen"),
        pytest.param("driver\tclaims", id="embedded-tab"),
    ],
)
def test_validate_v2_schema_rejects_labels_that_are_not_python_parameter_names(
    label: str,
) -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["label"] = label

    with pytest.raises(ApiInputSchemaError) as exc_info:
        validate_v2_schema(cfg)

    detail = str(exc_info.value)
    assert label in detail or repr(label) in detail


@pytest.mark.parametrize(
    "label",
    keyword.kwlist,
)
def test_validate_v2_schema_rejects_every_hard_python_keyword(label: str) -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["label"] = label

    with pytest.raises(ApiInputSchemaError) as exc_info:
        validate_v2_schema(cfg)

    detail = str(exc_info.value)
    assert repr(label) in detail or exc_info.value.context.get("label") == label


@pytest.mark.parametrize(
    "label",
    [
        pytest.param("caf\u00e9", id="latin-accent"),
        pytest.param("\u53d8\u91cf", id="cjk"),
    ],
)
def test_validate_v2_schema_rejects_valid_unicode_identifiers_with_ascii_rule(
    label: str,
) -> None:
    assert label.isidentifier()
    assert not label.isascii()
    cfg = _minimal_v2()
    cfg["tables"][0]["label"] = label

    with pytest.raises(ApiInputSchemaError) as exc_info:
        validate_v2_schema(cfg)

    detail = str(exc_info.value)
    assert label in detail
    assert "ascii" in detail.casefold()


def test_validate_v2_schema_rejects_non_nfkc_unicode_identifier_with_ascii_rule() -> None:
    label = "\N{KELVIN SIGN}elvin"
    assert label.isidentifier()
    assert unicodedata.normalize("NFKC", label) == "Kelvin"
    cfg = _minimal_v2()
    cfg["tables"][0]["label"] = label

    with pytest.raises(ApiInputSchemaError) as exc_info:
        validate_v2_schema(cfg)

    detail = str(exc_info.value)
    assert label in detail
    assert "ascii" in detail.casefold()


@pytest.mark.parametrize(
    "label",
    ["quotes", "driver_claims", "_private", "MixedCase", "match", "case", "type", "_"],
)
def test_validate_v2_schema_accepts_ascii_identifiers_and_soft_keywords(label: str) -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["label"] = label

    validate_v2_schema(cfg)


def test_validate_rejects_missing_label() -> None:
    cfg = _minimal_v2()
    del cfg["tables"][0]["label"]
    with pytest.raises(ApiInputSchemaError, match="label"):
        validate_v2_schema(cfg)


# ─── Blank name/path: the backend twin of the frontend readV2 fix ───
#
# The frontend `readV2` codec (frontend/src/panels/editors/apiInputSchema.ts)
# used to SILENTLY DROP tables with a blank `path` and columns with a
# blank `name`/`path` — silent data loss. The fix makes it KEEP them and
# surface them for repair. The backend is the mirror: it must never
# silently drop these either — it rejects them LOUDLY here, so a config
# the user couldn't repair can never reach cache-build / execute. These
# pin that loud rejection (contract parity with the editor's validation).


def test_validate_rejects_blank_table_path() -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["path"] = ""
    with pytest.raises(ApiInputSchemaError, match=r"tables\[0\]\.path is missing"):
        validate_v2_schema(cfg)


def test_validate_rejects_blank_column_name() -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["columns"][0]["name"] = ""
    with pytest.raises(ApiInputSchemaError, match=r"columns\[0\]\.name is missing"):
        validate_v2_schema(cfg)


def test_validate_rejects_blank_column_path() -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["columns"][0]["path"] = ""
    with pytest.raises(ApiInputSchemaError, match=r"columns\[0\]\.path is missing"):
        validate_v2_schema(cfg)


def test_validate_rejects_duplicate_table_labels() -> None:
    cfg = _minimal_v2()
    cfg["tables"].append(dict(cfg["tables"][0]))
    cfg["tables"][1]["path"] = "$[:].drivers[:]"
    cfg["tables"][1]["columns"] = [
        {"name": "id", "path": "$[:].drivers[:].id", "type": "int", "selected": True},
    ]
    # Both tables still labelled "policies"
    with pytest.raises(ApiInputSchemaError, match="appears more than once"):
        validate_v2_schema(cfg)


def test_validate_rejects_duplicate_column_names_within_table() -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["columns"].append(
        {"name": "policy_id", "path": "$[:].policy_number", "type": "str", "selected": True},
    )
    with pytest.raises(ApiInputSchemaError, match="duplicate column name"):
        validate_v2_schema(cfg)


def test_validate_accepts_same_column_name_across_tables() -> None:
    """Per §4d, column.name uniqueness is per-table; cross-table reuse OK."""
    cfg = _minimal_v2()
    cfg["tables"].append(
        {
            "path": "$[:].drivers[:]",
            "label": "drivers",
            "emit": True,
            "columns": [
                {
                    "name": "policy_id",
                    "path": "$[:].drivers[:].policy_id",
                    "type": "int",
                    "selected": True,
                },
            ],
        },
    )
    validate_v2_schema(cfg)


def test_validate_rejects_row_id_column_pointing_at_nothing() -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["row_id_column"] = "nonexistent"
    with pytest.raises(ApiInputSchemaError, match="row_id_column"):
        validate_v2_schema(cfg)


def test_validate_accepts_valid_row_id_column() -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["row_id_column"] = "policy_id"
    validate_v2_schema(cfg)


def test_validate_rejects_empty_levels_list() -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["columns"][0]["levels"] = []
    with pytest.raises(ApiInputSchemaError, match="levels is empty"):
        validate_v2_schema(cfg)


def test_validate_accepts_null_levels() -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["columns"][0]["levels"] = None
    validate_v2_schema(cfg)


def test_validate_accepts_non_empty_levels() -> None:
    cfg = _minimal_v2()
    cfg["tables"][0]["columns"][0]["type"] = "str"
    cfg["tables"][0]["columns"][0]["levels"] = ["A", "B", None]
    validate_v2_schema(cfg)


# ─── shred_to_buffers algorithm ───────────────────────────────────


def _rating_v2() -> dict[str, Any]:
    """Three-level nested schema modelled on the rating example."""
    return {
        "path": "x.json",
        "contract": "opaque",
        "tables": [
            {
                "path": "$[:]",
                "label": "policies",
                "emit": True,
                "columns": [
                    {
                        "name": "policy_id",
                        "path": "$[:].policy_id",
                        "type": "int",
                        "selected": True,
                    },
                ],
            },
            {
                "path": "$[:].drivers[:]",
                "label": "drivers",
                "emit": True,
                "columns": [
                    {
                        "name": "driver_id",
                        "path": "$[:].drivers[:].driver_id",
                        "type": "int",
                        "selected": True,
                    },
                    {
                        "name": "age_band",
                        "path": "$[:].drivers[:].age_band",
                        "type": "str",
                        "selected": True,
                    },
                ],
            },
            {
                "path": "$[:].drivers[:].licenses[:]",
                "label": "licenses",
                "emit": True,
                "columns": [
                    {
                        "name": "license_id",
                        "path": "$[:].drivers[:].licenses[:].license_id",
                        "type": "int",
                        "selected": True,
                    },
                ],
            },
        ],
    }


def _rating_records() -> list[dict[str, Any]]:
    """Two policies; one has two drivers (with 1 + 2 licenses respectively),
    the other has one driver with no licenses. Total counts:
    - policies: 2 rows
    - drivers: 3 rows
    - licenses: 3 rows
    """
    return [
        {
            "policy_id": 1001,
            "drivers": [
                {
                    "driver_id": 1,
                    "age_band": "30-59",
                    "licenses": [{"license_id": 100}],
                },
                {
                    "driver_id": 2,
                    "age_band": "60+",
                    "licenses": [{"license_id": 101}, {"license_id": 102}],
                },
            ],
        },
        {
            "policy_id": 1002,
            "drivers": [
                {"driver_id": 3, "age_band": "60+", "licenses": []},
            ],
        },
    ]


def test_shred_to_buffers_row_counts_match_iteration_depths() -> None:
    cfg = _rating_v2()
    buffers = shred_to_buffers(_rating_records(), cfg)
    assert len(buffers["policies"]) == 2
    assert len(buffers["drivers"]) == 3
    assert len(buffers["licenses"]) == 3


def test_shred_to_buffers_extracts_per_depth_columns() -> None:
    cfg = _rating_v2()
    buffers = shred_to_buffers(_rating_records(), cfg)
    assert buffers["policies"] == [{"policy_id": 1001}, {"policy_id": 1002}]
    assert buffers["drivers"][0] == {"driver_id": 1, "age_band": "30-59"}
    assert buffers["licenses"][2] == {"license_id": 102}


def test_shred_to_buffers_skips_non_emitting_tables() -> None:
    cfg = _rating_v2()
    cfg["tables"][1]["emit"] = False  # drivers off
    buffers = shred_to_buffers(_rating_records(), cfg)
    assert "drivers" not in buffers
    # But licenses still gets shredded because it's emit-true and we
    # transparently walk through the drivers depth to reach it.
    assert len(buffers["licenses"]) == 3


def test_shred_to_buffers_handles_missing_leaves_as_null() -> None:
    """A column whose JSONPath doesn't resolve produces ``None`` (per the
    plan §4d edge case — "a path that doesn't exist needs to produce a
    null value")."""
    cfg = _rating_v2()
    records = [
        {"policy_id": 999, "drivers": [{"driver_id": 1}]},  # age_band missing
    ]
    buffers = shred_to_buffers(records, cfg)
    assert buffers["drivers"] == [{"driver_id": 1, "age_band": None}]


def test_shred_to_buffers_two_columns_from_same_source_get_same_values() -> None:
    """Per §4d: two columns with the same `path` but different `name`
    emit identical row values to both."""
    cfg = {
        "path": "x.json",
        "tables": [
            {
                "path": "$[:]",
                "label": "policies",
                "emit": True,
                "columns": [
                    {
                        "name": "policy_id",
                        "path": "$[:].id",
                        "type": "int",
                        "selected": True,
                    },
                    {
                        "name": "id_copy",
                        "path": "$[:].id",
                        "type": "int",
                        "selected": True,
                    },
                ],
            },
        ],
    }
    buffers = shred_to_buffers([{"id": 7}], cfg)
    assert buffers["policies"] == [{"policy_id": 7, "id_copy": 7}]


# ─── Disk round-trip: build + load + validity ─────────────────────


def _write_rating_json(path: Path) -> None:
    path.write_text(json.dumps(_rating_records()), encoding="utf-8")


def test_build_writes_one_input_snapshot_per_emit_table(tmp_path: Path) -> None:
    data_path = tmp_path / "data.json"
    _write_rating_json(data_path)
    use_project(tmp_path)

    generations = build_test_api_input_snapshots(data_path, _rating_v2())

    assert len(generations) == 3
    for generation in generations.values():
        assert generation.data_paths
        for part in generation.data_paths:
            assert Path(part).suffix == ".parquet"


def test_load_v2_api_source_returns_one_lazyframe_per_emit_table(tmp_path: Path) -> None:
    data_path = tmp_path / "data.json"
    _write_rating_json(data_path)
    use_project(tmp_path)
    config = _rating_v2()
    build_test_api_input_snapshots(data_path, config)

    bundle = load_v2_api_source(str(data_path), config, read_snapshots=True)
    assert set(bundle.keys()) == {"policies", "drivers", "licenses"}

    drivers_df = bundle["drivers"].collect()
    assert drivers_df.height == 3
    assert sorted(drivers_df.columns) == ["age_band", "driver_id"]
    assert drivers_df["driver_id"].to_list() == [1, 2, 3]


# ─── W1 — ancestor-leaf duplicate mapping ─────────────────────────
#
# A column whose path sits under a *proper ancestor* of its table's path
# is an "ancestor column": its value lives higher in the JSON tree than
# the table iterates, and distributes (broadcasts) over every descendant
# row the table emits. Distribution is walk-time — the ancestor value is
# carried down the shred's recursion and filled at row emission — NOT a
# post-shred join (STATE_OF_PLAY §7 (b), ruled 2026-06-16).


def test_parse_column_path_accepts_ancestor_one_level() -> None:
    # root-level column on a one-deep table: ancestor one level up.
    assert parse_column_path("$[:].policy_id", "$[:].drivers[:]") == "policy_id"


def test_parse_column_path_accepts_ancestor_two_levels() -> None:
    # root-level column on a two-deep table: ancestor two levels up.
    assert parse_column_path("$[:].policy_id", "$[:].drivers[:].licenses[:]") == "policy_id"
    # drivers-level column on the two-deep licenses table: ancestor one up.
    assert (
        parse_column_path("$[:].drivers[:].driver_id", "$[:].drivers[:].licenses[:]") == "driver_id"
    )


def test_parse_column_path_accepts_ancestor_nested_dotted_leaf() -> None:
    # ancestor column whose leaf walks into a nested object at the
    # ancestor's depth (no array crossing).
    assert parse_column_path("$[:].meta.broker", "$[:].drivers[:]") == "meta.broker"


def test_parse_column_path_rejects_column_deeper_than_table() -> None:
    """A column whose own array-iteration depth is *deeper* than its table
    crosses an array the table doesn't iterate — that is not an ancestor
    (nor a descendant leaf), so it is rejected."""
    with pytest.raises(ApiInputSchemaError):
        parse_column_path("$[:].drivers[:].licenses[:].license_id", "$[:].drivers[:]")


def test_parse_column_path_rejects_divergent_ancestor_sibling() -> None:
    """A column rooted in a sibling branch (not a prefix of the table path)
    stays rejected even though it is shallower — it is not an ancestor."""
    with pytest.raises(ApiInputSchemaError):
        parse_column_path("$[:].vehicles[:].vin", "$[:].drivers[:].licenses[:]")


def test_validate_v2_schema_accepts_ancestor_column() -> None:
    cfg = _rating_v2()
    # policy_id lives at root ($[:]); attach it to the drivers table
    # ($[:].drivers[:]) as an ancestor column.
    cfg["tables"][1]["columns"].append(
        {
            "name": "policy_id",
            "path": "$[:].policy_id",
            "type": "int",
            "selected": True,
        }
    )
    validate_v2_schema(cfg)  # must not raise


def test_shred_distributes_ancestor_value_over_descendant_rows() -> None:
    """An ancestor column fills every descendant row with the ancestor
    instance's value — across one *and* two levels of nesting."""
    cfg = _rating_v2()
    # drivers gets policy_id (one level up).
    cfg["tables"][1]["columns"].append(
        {"name": "policy_id", "path": "$[:].policy_id", "type": "int", "selected": True}
    )
    # licenses gets BOTH policy_id (two up) and driver_id (one up).
    cfg["tables"][2]["columns"].extend(
        [
            {
                "name": "policy_id",
                "path": "$[:].policy_id",
                "type": "int",
                "selected": True,
            },
            {
                "name": "driver_id",
                "path": "$[:].drivers[:].driver_id",
                "type": "int",
                "selected": True,
            },
        ]
    )
    buffers = shred_to_buffers(_rating_records(), cfg)

    # drivers: 3 rows, each carrying its policy's id and its own id.
    assert [r["policy_id"] for r in buffers["drivers"]] == [1001, 1001, 1002]
    assert [r["driver_id"] for r in buffers["drivers"]] == [1, 2, 3]

    # licenses: 3 rows; each carries its policy (2 up) and driver (1 up).
    assert buffers["licenses"] == [
        {"license_id": 100, "policy_id": 1001, "driver_id": 1},
        {"license_id": 101, "policy_id": 1001, "driver_id": 2},
        {"license_id": 102, "policy_id": 1001, "driver_id": 2},
    ]


def test_shred_ancestor_column_emits_only_for_existing_descendant_rows() -> None:
    """Distribution lands on every descendant row that *exists* — a parent
    with no descendant instances contributes no rows (so policy 1002, whose
    only driver has no licenses, never appears in the licenses buffer)."""
    cfg = _rating_v2()
    cfg["tables"][2]["columns"].append(
        {"name": "policy_id", "path": "$[:].policy_id", "type": "int", "selected": True}
    )
    buffers = shred_to_buffers(_rating_records(), cfg)
    assert [r["policy_id"] for r in buffers["licenses"]] == [1001, 1001, 1001]
    assert 1002 not in [r["policy_id"] for r in buffers["licenses"]]


def test_shred_scalar_array_table_distributes_ancestor_column() -> None:
    """A scalar-array child table (a ``$value`` column) also receives
    ancestor columns, distributed over its elements alongside the scalar."""
    cfg = {
        "path": "x.json",
        "contract": "opaque",
        "tables": [
            {
                "path": "$[:].coverages[:]",
                "label": "coverages",
                "emit": True,
                "columns": [
                    {
                        "name": "value",
                        "path": "$[:].coverages[:].$value",
                        "type": "str",
                        "selected": True,
                    },
                    {
                        "name": "policy_id",
                        "path": "$[:].policy_id",
                        "type": "int",
                        "selected": True,
                    },
                ],
            },
        ],
    }
    records = [
        {"policy_id": 1, "coverages": ["TPFT", "comprehensive"]},
        {"policy_id": 2, "coverages": ["TPO"]},
    ]
    buffers = shred_to_buffers(records, cfg)
    assert buffers["coverages"] == [
        {"value": "TPFT", "policy_id": 1},
        {"value": "comprehensive", "policy_id": 1},
        {"value": "TPO", "policy_id": 2},
    ]


def test_shred_object_table_ignores_ancestor_scalar_value_column() -> None:
    cfg = {
        "path": "x.json",
        "contract": "opaque",
        "tables": [
            {
                "path": "$[:].items[:]",
                "label": "items",
                "emit": True,
                "columns": [
                    {"name": "name", "path": "$[:].items[:].name", "type": "str", "selected": True},
                    {"name": "root_value", "path": "$[:].$value", "type": "str", "selected": True},
                ],
            },
        ],
    }

    assert shred_to_buffers([{"items": [{"name": "kept"}]}], cfg) == {
        "items": [{"name": "kept", "root_value": None}],
    }


# ─── Compiled row readers equal per-column resolution ─────────────


def _per_column_row(
    columns: tuple[_WalkSpec, ...], own_depth: int, value: Any, ancestors: tuple[Any, ...]
) -> tuple[Any, ...]:
    """The reference: resolve and coerce each column on its own, in order."""
    row = []
    for _name, leaf, type_token, depth in columns:
        resolved = _resolve_leaf(value if depth == own_depth else ancestors[depth], leaf)
        if leaf == _SCALAR_VALUE_LEAF or (
            type_token == "str" and not isinstance(resolved, (dict, list))
        ):
            resolved = _coerce_scalar(resolved, type_token)
        row.append(resolved)
    return tuple(row)


def _assert_reader_matches_per_column(
    columns: tuple[_WalkSpec, ...], own_depth: int, value: Any, ancestors: tuple[Any, ...]
) -> None:
    read_row = _compile_row_reader(columns, own_depth)
    try:
        expected = _per_column_row(columns, own_depth, value, ancestors)
    except ApiInputSchemaError as error:
        with pytest.raises(ApiInputSchemaError) as actual:
            read_row(value, ancestors)
        assert actual.value.message == error.message
        assert actual.value.context == error.context
        return
    actual_row = read_row(value, ancestors)
    # Compare types as well: True == 1 == 1.0 would hide a coercion difference.
    assert [(type(cell), cell) for cell in actual_row] == [(type(cell), cell) for cell in expected]


_reader_scalars = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(2**63), max_value=2**63 - 1),
    st.floats(allow_nan=False, allow_infinity=False),
    st.text(max_size=4),
)
_reader_values = st.recursive(
    _reader_scalars,
    lambda children: st.one_of(
        st.lists(children, max_size=3),
        st.dictionaries(st.sampled_from(["a", "b", "c", "d", "x", "y"]), children, max_size=4),
    ),
    max_leaves=16,
)
_reader_records = st.dictionaries(
    st.sampled_from(["a", "b", "c", "d", "x", "y"]), _reader_values, max_size=5
)

# A depth-1 object table whose columns share prefixes (``a.*``), include a leaf
# that is also another column's prefix (``a``), interleave prefixes in declared
# order (``b.y`` sits between ``a.b.c`` and ``a.b.d``), and read two ancestor
# columns plus an ancestor ``$value`` from the depth-0 element.
_OBJECT_TABLE_COLUMNS: tuple[_WalkSpec, ...] = (
    ("a", "a", "str", 1),
    ("a_x", "a.x", "int", 1),
    ("a_y", "a.y", "str", 1),
    ("a_b_c", "a.b.c", "float", 1),
    ("b_y", "b.y", "str", 1),
    ("a_b_d", "a.b.d", "str", 1),
    ("c", "c", "bool", 1),
    ("root_a", "a", "str", 0),
    ("root_a_x", "a.x", "date", 0),
    ("root_value", _SCALAR_VALUE_LEAF, "str", 0),
)


@given(value=_reader_values, ancestor=_reader_records)
@pr_budget(400)
def test_object_table_reader_matches_per_column_resolution(value: Any, ancestor: Any) -> None:
    _assert_reader_matches_per_column(_OBJECT_TABLE_COLUMNS, 1, value, (ancestor,))


@pytest.mark.parametrize("type_token", ["str", "float", "int", "bool", "date"])
@given(value=_reader_values, ancestor=_reader_records)
@pr_budget(100)
def test_scalar_table_reader_matches_per_column_resolution(
    type_token: str, value: Any, ancestor: Any
) -> None:
    columns: tuple[_WalkSpec, ...] = (
        ("value", _SCALAR_VALUE_LEAF, type_token, 1),
        ("root_x", "x", "str", 0),
    )
    _assert_reader_matches_per_column(columns, 1, value, (ancestor,))


def test_reader_names_the_first_crossing_column_in_declared_order() -> None:
    # ``a.q.z`` shares the ``a`` prefix with the first column, so a reader that
    # grouped by prefix could meet its list before ``b.y``'s; the error must
    # still name ``b.y``, the first crossing column in declared order.
    columns: tuple[_WalkSpec, ...] = (
        ("p", "a.p.x", "int", 0),
        ("y", "b.y", "int", 0),
        ("z", "a.q.z", "int", 0),
    )
    read_row = _compile_row_reader(columns, 0)
    record = {"a": {"p": {"x": 1}, "q": [{"z": 2}]}, "b": [{"y": 3}]}

    with pytest.raises(ApiInputSchemaError) as exc_info:
        read_row(record, ())

    assert exc_info.value.context == {"column": "b.y"}
    assert "crosses an array at segment 'y'" in exc_info.value.message
    assert read_row({"a": {"p": {"x": 1}, "q": []}, "b": []}, ()) == (1, None, None)


def test_reader_fails_loud_when_per_column_resolution_does_not_cross(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The reader leaves the crossing error to per-column resolution. Were the
    # two ever to disagree, the row must fail rather than be emitted.
    monkeypatch.setattr(_shred, "_resolve_leaf", lambda *_args: None)
    read_row = _compile_row_reader((("x", "a.x", "int", 0),), 0)

    with pytest.raises(RuntimeError, match="per-column resolution does not cross"):
        read_row({"a": [{"x": 1}]}, ())


def _drivers_and_claims_v2() -> dict[str, Any]:
    return {
        "tables": [
            {
                "path": "$[:]",
                "label": "quotes",
                "emit": True,
                "columns": [
                    {"name": "quote_id", "path": "$[:].quote_id", "type": "int", "selected": True}
                ],
            },
            {
                "path": "$[:].drivers[:]",
                "label": "drivers",
                "emit": True,
                "columns": [
                    {"name": "age", "path": "$[:].drivers[:].age", "type": "int", "selected": True}
                ],
            },
            {
                "path": "$[:].drivers[:].claims[:]",
                "label": "claims",
                "emit": True,
                "columns": [
                    {
                        "name": "amount",
                        "path": "$[:].drivers[:].claims[:].amount",
                        "type": "int",
                        "selected": True,
                    }
                ],
            },
        ]
    }


def test_a_value_that_is_not_a_list_at_a_declared_array_is_counted_at_and_below_it() -> None:
    """An object or a scalar where the schema declares an array is a counted mismatch.

    Each table at or below the array loses its rows from that value, and each counts
    one skip, so a build logs the loss and a served request refuses it.
    """
    stats = ShredSkipStats()
    records = [
        {"quote_id": 1, "drivers": [{"age": 30, "claims": [{"amount": 5}]}]},
        {"quote_id": 2, "drivers": [{"age": 40}]},
        {"quote_id": 3, "drivers": {"age": 50, "claims": [{"amount": 7}]}},
        {"quote_id": 4, "drivers": "x"},
    ]

    buffers = shred_to_buffers(records, _drivers_and_claims_v2(), stats=stats)

    assert [row["quote_id"] for row in buffers["quotes"]] == [1, 2, 3, 4]
    assert buffers["drivers"] == [{"age": 30}, {"age": 40}]
    assert buffers["claims"] == [{"amount": 5}]
    assert stats.skipped_rows_by_table == {"drivers": 2, "claims": 2}


@pytest.mark.parametrize(
    "drivers", [None, [], "", "absent"], ids=["null", "empty", "empty-string", "absent"]
)
def test_a_missing_null_or_empty_array_loses_nothing(drivers: object) -> None:
    stats = ShredSkipStats()
    record: dict[str, Any] = {"quote_id": 1}
    if drivers != "absent":
        record["drivers"] = drivers

    buffers = shred_to_buffers([record], _drivers_and_claims_v2(), stats=stats)

    assert buffers["drivers"] == []
    assert stats.skipped_rows_by_table == {}


@pytest.mark.parametrize("drivers_emit", [True, False], ids=["emitting", "not-emitting"])
def test_a_null_or_empty_string_holds_nothing_where_an_object_or_array_is_expected(
    drivers_emit: bool,
) -> None:
    """XML makes an empty element (``<drivers/>``) an empty string: neither it nor a
    null is data a table could lose, as an array, an element or an object."""
    v2 = _drivers_and_claims_v2()
    v2["tables"][1]["emit"] = drivers_emit
    stats = ShredSkipStats()
    records = [
        {"quote_id": 1, "drivers": [None, "", {"age": 30, "claims": [None, "", {"amount": 5}]}]},
        {"quote_id": 2, "drivers": ""},
        {"quote_id": 3, "drivers": [{"age": 40, "claims": ""}]},
    ]

    buffers = shred_to_buffers(records, v2, stats=stats)

    assert buffers["claims"] == [{"amount": 5}]
    if drivers_emit:
        assert buffers["drivers"] == [{"age": 30}, {"age": 40}]
    assert stats.skipped_rows_by_table == {}
    assert shred_request(records, v2)["claims"]["amount"].to_list() == [5]


def _dated_v2(column: dict[str, Any]) -> dict[str, Any]:
    return {
        "tables": [
            {
                "path": "$[:]",
                "label": "quotes",
                "emit": True,
                "columns": [{"name": "start", "path": "$[:].start", "selected": True, **column}],
            }
        ]
    }


def test_a_date_column_reads_dates_in_the_format_it_declares() -> None:
    v2 = _dated_v2({"type": "date", "format": "%d/%m/%Y"})

    frame = shred_request([{"start": "15/01/2024"}, {"start": "01/02/2024"}, {}], v2)["quotes"]

    assert frame["start"].to_list() == [date(2024, 1, 15), date(2024, 2, 1), None]


@pytest.mark.parametrize(
    ("column", "message"),
    [
        ({"type": "str", "format": "%d/%m/%Y"}, "only a date column takes a format"),
        ({"type": "date", "format": "dd/mm/yyyy"}, "must be a strftime pattern"),
        ({"type": "date", "format": 5}, "must be a strftime pattern"),
    ],
    ids=["not-a-date-column", "no-directive", "not-a-string"],
)
def test_a_date_format_is_a_strftime_pattern_on_a_date_column(
    column: dict[str, Any], message: str
) -> None:
    with pytest.raises(ApiInputSchemaError, match=message):
        validate_v2_schema(_dated_v2(column))


def _tags_v2() -> dict[str, Any]:
    return {
        "tables": [
            {
                "path": "$[:].tags[:]",
                "label": "tags",
                "emit": True,
                "columns": [
                    {
                        "name": "value",
                        "path": "$[:].tags[:].$value",
                        "type": "str",
                        "selected": True,
                    }
                ],
            }
        ]
    }


def test_a_scalar_array_float_column_refuses_an_integer_past_a_float_in_its_words() -> None:
    """An integer past a float's range in a scalar array's float column raised an uncaught
    OverflowError; like an ordinary column, the column now refuses it, naming itself and
    its type."""
    v2 = _tags_v2()
    v2["tables"][0]["columns"][0]["type"] = "float"

    with pytest.raises(ApiInputSchemaError) as refused:
        shred_request([{"tags": [1.5, 10**400]}], v2)

    assert refused.value.context == {"column": "value", "declared_type": "float"}
    assert shred_request([{"tags": [1.5, 2]}], v2)["tags"]["value"].to_list() == [1.5, 2.0]


@pytest.mark.parametrize(
    ("v2", "drivers_emit", "quote", "where", "expected", "table"),
    [
        (_tags_v2, True, {"tags": ["a", {"b": 1}]}, "$[:].tags[:]", "a scalar", "tags"),
        (
            _drivers_and_claims_v2,
            True,
            {"drivers": {"age": 1}},
            "$[:].drivers[:]",
            "an array",
            "drivers",
        ),
        (_drivers_and_claims_v2, True, {"drivers": [5]}, "$[:].drivers[:]", "an object", "drivers"),
        (
            _drivers_and_claims_v2,
            True,
            {"drivers": ["x"]},
            "$[:].drivers[:]",
            "an object",
            "drivers",
        ),
        (
            _drivers_and_claims_v2,
            False,
            {"drivers": [[]]},
            "$[:].drivers[:]",
            "an object",
            "claims",
        ),
        (
            _drivers_and_claims_v2,
            False,
            {"drivers": [{"claims": "x"}]},
            "$[:].drivers[:].claims[:]",
            "an array",
            "claims",
        ),
    ],
    ids=["scalar-table", "array", "element", "string-element", "ancestor", "below-ancestor"],
)
def test_a_served_request_is_refused_at_its_first_misshapen_value(
    v2: Any, drivers_emit: bool, quote: dict[str, Any], where: str, expected: str, table: str
) -> None:
    config = v2()
    if v2 is _drivers_and_claims_v2:
        config["tables"][1]["emit"] = drivers_emit
    quotes = [{"quote_id": 1, "tags": [], "drivers": []}, {"quote_id": 2, **quote}]

    with pytest.raises(ApiInputSchemaError) as refused:
        shred_request(quotes, config)

    assert str(refused.value).startswith(
        f"The request does not fit this Quote Input's tables: quote 1 holds a value that is "
        f"not {expected} at {where}, where table {table!r} reads {expected}."
    )
    assert {key: refused.value.context[key] for key in ("quote", "path", "table")} == {
        "quote": 1,
        "path": where,
        "table": table,
    }


@pytest.mark.parametrize(
    "element",
    [5, "x", [{"age": 50, "claims": [{"amount": 9}]}]],
    ids=["scalar", "string", "nested-list"],
)
@pytest.mark.parametrize("drivers_emit", [True, False], ids=["emitting", "not-emitting"])
def test_an_element_that_is_not_an_object_counts_against_every_table_below_it(
    element: object, drivers_emit: bool
) -> None:
    """A driver that is not an object holds none of the claims below it.

    Whether or not the drivers table emits, the claims table counts the driver it
    lost, beside the drivers table's own count when it emits.
    """
    v2 = _drivers_and_claims_v2()
    v2["tables"][1]["emit"] = drivers_emit
    stats = ShredSkipStats()
    record = {"quote_id": 1, "drivers": [{"age": 30, "claims": [{"amount": 5}]}, element]}

    buffers = shred_to_buffers([record], v2, stats=stats)

    assert buffers["claims"] == [{"amount": 5}]
    assert stats.skipped_rows_by_table == (
        {"drivers": 1, "claims": 1} if drivers_emit else {"claims": 1}
    )


def test_a_value_that_is_not_an_object_on_the_way_to_an_array_counts_against_the_tables_below() -> (
    None
):
    v2 = {
        "tables": [
            {
                "path": "$[:]",
                "label": "quotes",
                "emit": True,
                "columns": [
                    {"name": "quote_id", "path": "$[:].quote_id", "type": "int", "selected": True}
                ],
            },
            {
                "path": "$[:].cover.vehicles[:]",
                "label": "vehicles",
                "emit": True,
                "columns": [
                    {
                        "name": "make",
                        "path": "$[:].cover.vehicles[:].make",
                        "type": "str",
                        "selected": True,
                    }
                ],
            },
        ]
    }
    stats = ShredSkipStats()
    records = [
        {"quote_id": 1, "cover": {"vehicles": [{"make": "a"}]}},
        {"quote_id": 2, "cover": [{"vehicles": [{"make": "b"}]}]},
        {"quote_id": 3, "cover": "x"},
        {"quote_id": 4, "cover": None},
        {"quote_id": 5, "cover": ""},
        {"quote_id": 6},
    ]

    buffers = shred_to_buffers(records, v2, stats=stats)

    assert [row["quote_id"] for row in buffers["quotes"]] == [1, 2, 3, 4, 5, 6]
    assert buffers["vehicles"] == [{"make": "a"}]
    assert stats.skipped_rows_by_table == {"vehicles": 2}
    with pytest.raises(
        ApiInputSchemaError,
        match=re.escape(
            "quote 1 holds a value that is not an object at $[:].cover, where table "
            "'vehicles' reads an object."
        ),
    ):
        shred_request(records, v2)
