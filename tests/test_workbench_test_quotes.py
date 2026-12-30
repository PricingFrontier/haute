"""The analyst's test quotes (specs/workbench, Test quotes; Control flow 37): saved from the
sample in Preview as files of the test-quote folder, opened, run, accepted and deleted
through the workbench's routes, and checked by ``haute app build``, against a real project
whose sheets price through a generated pipeline."""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from haute import _workbench_params
from haute import _workbench_test_quotes as test_quotes
from haute._project_context import current_project
from haute._workbench_app import TestQuotesFailedError, build_release, resolve_release
from haute._workbench_form import FormSpec, with_own_tables
from haute._workbench_test_quotes import (
    TestQuoteError,
    basis,
    check_folder,
    read_test_quote,
    render_test_quotes_report,
)
from haute.deploy._validators import score_test_quote_file
from haute.routes._error_handlers import install_failure_answers
from haute.routes.workbench import router
from tests._deploy_helpers import quote_requests
from tests._project import use_project
from tests._workbench_helpers import form_files, with_amounts, write_files
from tests.test_workbench_output import (
    FORM_SAMPLE,
    FORM_TABLES,
    _priced,
    _write,
)
from tests.test_workbench_routes import LEDGER, capture, form, git, init_repo

FOLDER = Path("tests") / "quotes"


def _sheets(
    project: Path,
    tables: list[dict[str, Any]] = FORM_TABLES,
    sample: Any = None,
    previous: Any = None,
) -> None:
    """The project's form folder holding *tables* and *sample* (the priced sample unless
    given), with the version it changes, *previous*, when it is an MTA."""
    import shutil

    spec = FormSpec.model_validate(
        {
            **form(),
            "name": "motor",
            "schema": {"tables": tables},
            "sample": FORM_SAMPLE if sample is None else sample,
            "previous": previous,
        }
    )
    folder = project / "workbench"
    if folder.exists():
        shutil.rmtree(folder)
    write_files(folder, form_files(spec, folder))


def _pipeline(project: Path, priced: str | None = None) -> None:
    """The project's pipeline: `_priced`, its policy premium code *priced* when given."""
    graph = _priced()
    if priced is not None:
        node = next(node for node in graph.nodes if node.id == "priced")
        node.data.config["code"] = priced
    _write(graph, project, "main")


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A workbench project in a repository with a working branch and its ledger, whose
    sample prices through a generated pipeline, declaring one environment of its quote
    store, which a release is built with; the working directory."""
    original = current_project().root
    use_project(tmp_path)
    (tmp_path / "haute.toml").write_text(
        '[project]\nname = "motor"\npipeline = "main.py"\n\n[workbench]\nenabled = true\n\n'
        '[workbench.app]\nhost = "azure-container-apps"\n\n'
        '[workbench.store.staging]\nprovider = "sqlite"\n',
        encoding="utf-8",
    )
    _pipeline(tmp_path)
    _sheets(tmp_path)
    init_repo(tmp_path)
    yield tmp_path
    use_project(original)


def client() -> TestClient:
    application = FastAPI()
    install_failure_answers(application)
    application.include_router(router)
    return TestClient(application)


def _state(http: TestClient) -> tuple[str, str]:
    """The branch the panel reads on and the form folder's revision it saved."""
    branch = http.get("/api/workbench/test-quotes").json()["branch"]
    revision = http.get("/api/workbench/form").json()["revision"]
    return branch, revision


def _save(http: TestClient, name: str = "Fleet", **body: Any) -> Any:
    branch, revision = _state(http)
    return http.post(
        "/api/workbench/test-quotes",
        json={"name": name, "branch": branch, "form_revision": revision, **body},
    )


def _file(project: Path, name: str = "Fleet") -> Path:
    return project / FOLDER / f"{name}.json"


def _rows(project: Path, name: str = "Fleet") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = json.loads(_file(project, name).read_text(encoding="utf-8"))
    return rows


def _run(http: TestClient, name: str = "Fleet") -> Any:
    return http.post(f"/api/workbench/test-quotes/{name}.json/run")


# ── Saving ────────────────────────────────────────────────────────────────


YEAR = {"inception_date": "2026-01-01", "expiry_date": "2026-12-31"}
MTA = {"transaction_type": "mta", "effective_date": "2026-07-01", "rates_basis": "Inception"}


def _gear(index: str, **values: Any) -> dict[str, Any]:
    line = {"name": "line", "type": "str", "index": index, **values}
    return {"name": "gear", "rows": "many", "inputs": [line, {"name": "worth", "type": "float"}]}


def _mta_of_gear(project: Path, index: str, *held: dict[str, Any], **values: Any) -> None:
    """The project's form with gear's lines *index*, of the *values* it allows where it is one of
    them, its sample an MTA with nothing typed on it of a policy that holds the lines *held*."""
    policy = {"policy": {"state": "NY", "limit": 1000}, "gear": [*held]}
    cells = {name: "" if value is None else str(value) for name, value in policy["policy"].items()}
    allowed = values.get("options", [line["line"] for line in held])
    gear = [
        {name: str(value) for name, value in line.items()}
        for line in held
        if line["line"] in allowed
    ]
    _sheets(
        project,
        [*FORM_TABLES, _gear(index, **values)],
        {"policy": [cells], "gear": gear, "quote_details": [YEAR], "transaction_details": [MTA]},
        previous={
            "inputs": {**policy, "quote_details": YEAR},
            "charges": [
                {"option": 1, "from": "2026-01-01", "premium_charged": 400.0, "fee_charged": 0.0}
            ],
        },
    )


def test_a_change_that_cannot_be_made_of_its_version_is_not_kept_and_says_why(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = {"line": "Leeds", "worth": 10.0}
    # The params files are in the pipeline's own folder, which one at the project's root has not.
    monkeypatch.setattr(_workbench_params, "pipeline_files_folder", lambda _: "motor/files")
    source = {"file": "lines.csv", "column": "line"}
    params = project / "motor" / "files" / "params"
    params.mkdir(parents=True)
    (params / source["file"]).write_text("line\nHull\n", encoding="utf-8")
    _mta_of_gear(project, "values", held, options=["Hull"], options_source=source)

    saved = _save(client())

    assert saved.status_code == 422
    assert saved.json()["detail"] == (
        "The quote cannot be kept: the version it changes holds gear row 1 (Leeds), which the form "
        "no longer allows, so the change would take that off the policy."
    )
    assert not _file(project).exists()


def test_a_change_of_a_version_with_a_row_the_form_leaves_nothing_of_is_kept_without_it(
    project: Path,
) -> None:
    """The name was all that was typed of the row before its index was numbered."""
    _mta_of_gear(project, "numbered", {"line": "Hull", "worth": 10.0}, {"line": "Leeds"})

    saved = _save(client())

    assert saved.status_code == 200, saved.text
    [row] = _rows(project)
    of_the_policy = row["input"]["haute_previous"]["inputs"]["gear"]
    assert (of_the_policy, row["input"]["gear"]) == ([{"line": "1", "worth": 10.0}],) * 2
    assert _run(client()).json()["outcome"] == "unchanged"


def test_a_saved_quote_is_one_file_in_deploys_shape_captured_on_the_ledger(
    project: Path,
) -> None:
    http = client()

    saved = _save(http)

    assert saved.status_code == 200, saved.text
    [row] = _rows(project)
    assert set(row) == {"input", "expected"}
    # The request Preview prices: the sample's, under the stand-in identity.
    assert row["input"]["policy"] == {"state": "NY", "limit": 1000}
    assert [item["item_id"] for item in row["input"]["items"]] == ["A", "B"]
    assert row["input"]["quote_details"]["quote_reference"] == "12345"
    assert row["input"]["quote_details"]["quote_option"] == 1
    # The price route's shape: every table a list, a one-row table's included.
    assert [each["premium"] for each in row["expected"]["pricing"]] == [100.0]
    assert [each["premium"] for each in row["expected"]["item_prices"]] == [20.0, 60.0]
    assert (
        _file(project).read_bytes().endswith(b"]\n") and b"\r\n" not in _file(project).read_bytes()
    )
    body = saved.json()
    assert body["quote"]["file"] == "Fleet.json"
    assert capture(body)["git_sha"] == git(project, "rev-parse", LEDGER)
    assert git(project, "show", "--name-only", "--format=", body["git_sha"]).splitlines() == [
        "tests/quotes/Fleet.json"
    ]


@pytest.mark.parametrize(
    ("name", "status"),
    [("a/b", 422), ("..", 422), ("x" * 101, 422), ("fleet", 409), ("FLEET", 409)],
    ids=["separator", "dots", "too-long", "lower-case", "upper-case"],
)
def test_a_name_is_refused_for_its_characters_length_or_another_files_in_any_case(
    project: Path, name: str, status: int
) -> None:
    http = client()
    assert _save(http).status_code == 200

    refused = _save(http, name)

    assert refused.status_code == status, refused.text
    assert sorted(path.name for path in (project / FOLDER).iterdir()) == ["Fleet.json"]


def test_nothing_typed_is_refused(project: Path) -> None:
    _sheets(project, sample={})

    refused = _save(client())

    assert (refused.status_code, refused.json()["detail"]) == (422, "Type the quote first.")
    assert not (project / FOLDER).exists()


def test_a_save_is_refused_once_the_form_was_saved_again_from_another_tab(
    project: Path,
) -> None:
    http = client()
    branch, revision = _state(http)
    _sheets(project, sample={"policy": [{"state": "CA", "limit": "5"}]})

    refused = http.post(
        "/api/workbench/test-quotes",
        json={"name": "Fleet", "branch": branch, "form_revision": revision},
    )

    assert refused.status_code == 409
    assert "saved again" in refused.json()["detail"]
    assert not _file(project).exists()


def test_a_save_decided_on_another_branch_is_refused(project: Path) -> None:
    http = client()
    _, revision = _state(http)

    refused = http.post(
        "/api/workbench/test-quotes",
        json={"name": "Fleet", "branch": "elsewhere", "form_revision": revision},
    )

    assert refused.status_code == 409
    assert not _file(project).exists()


def test_replacing_is_refused_once_the_file_changed(project: Path) -> None:
    http = client()
    revision = _save(http).json()["quote"]["revision"]
    (project / FOLDER / "Fleet.json").write_text(_file(project).read_text() + " ", encoding="utf-8")
    edited = _file(project).read_bytes()

    branch, form_revision = _state(http)
    refused = http.post(
        "/api/workbench/test-quotes",
        json={
            "replace": {"file": "Fleet.json", "revision": revision},
            "branch": branch,
            "form_revision": form_revision,
        },
    )

    assert refused.status_code == 409
    assert _file(project).read_bytes() == edited


def test_a_request_past_the_limit_is_refused_on_save_and_failed_on_a_run(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    http = client()
    assert _save(http).status_code == 200
    monkeypatch.setattr(test_quotes, "request_limit", lambda: 10)

    refused = _save(http, "Other")
    run = _run(http).json()

    assert refused.status_code == 422 and "larger than the app takes" in refused.json()["detail"]
    assert run["outcome"] == "failed" and "larger than the app takes" in run["why"]


# ── Listing and opening ───────────────────────────────────────────────────


def test_a_file_of_deploys_own_shape_is_listed_as_one_the_panel_cannot_open(
    project: Path,
) -> None:
    (project / FOLDER).mkdir(parents=True)
    (project / FOLDER / "batch.json").write_text(
        json.dumps([{"input": {"policy": {"state": "NY"}}}, {"input": {}}]), encoding="utf-8"
    )
    (project / FOLDER / "broken.json").write_text("{", encoding="utf-8")
    (project / FOLDER / "loose.json").write_text(
        json.dumps([{"input": {}, "expected": {"pricing": []}, "tolerance_pct": 5}]),
        encoding="utf-8",
    )

    listed = client().get("/api/workbench/test-quotes").json()["quotes"]

    problems = {quote["file"]: quote["problem"] for quote in listed}
    assert "deploy's test quotes" in problems["batch.json"]
    assert problems["broken.json"] == "it is not JSON"
    # Deploy's own rule for a tolerance: a fraction, at most 1.
    assert "tolerance_pct is a fraction" in problems["loose.json"]


def test_opening_puts_values_back_by_name_onto_the_form_the_view_holds(
    project: Path,
) -> None:
    http = client()
    assert _save(http).status_code == 200
    held = http.get("/api/workbench/form").json()["form"]

    opened = http.post("/api/workbench/test-quotes/Fleet.json/open", json={"form": held}).json()

    assert opened["sample"]["values"]["policy"] == [{"state": "NY", "limit": "1000"}]
    assert opened["sample"]["previous"] is None
    assert opened["sample"]["values"]["items"] == [
        {"item_id": "A", "value": "10"},
        {"item_id": "B", "value": "30"},
    ]
    assert opened["not_opened"] == []

    # Onto an unsaved schema that dropped a column and made another true/false.
    edited = json.loads(json.dumps(held))
    policy = next(t for t in edited["schema"]["tables"] if t["name"] == "policy")
    policy["inputs"] = [
        {**column, "type": "bool"} for column in policy["inputs"] if column["name"] == "limit"
    ]
    reopened = http.post("/api/workbench/test-quotes/Fleet.json/open", json={"form": edited}).json()

    assert sorted(reopened["not_opened"]) == ["policy.limit", "policy.state"]
    assert reopened["sample"]["values"]["policy"] == [{}]

    # Kept by names, before the table was numbered: opened on its lines, which the names are not.
    file = project / FOLDER / "Fleet.json"
    [kept] = json.loads(file.read_text(encoding="utf-8"))
    for name, row in zip(("Ferry", "Tug"), kept["input"]["items"], strict=True):
        row["row_number"] = name
    file.write_text(json.dumps([kept]), encoding="utf-8")
    named = http.post("/api/workbench/test-quotes/Fleet.json/open", json={"form": held}).json()
    assert named["not_opened"] == ["items[1].row_number", "items[2].row_number"]
    assert named["sample"]["values"]["items"] == opened["sample"]["values"]["items"]


@pytest.mark.parametrize(
    "file",
    ["../haute.json", "a\\b.json", "CON.json", "Fleet", "Fleet.json.bak"],
    ids=["dots", "backslash", "reserved", "no-suffix", "other-suffix"],
)
def test_a_file_named_outside_the_folder_or_not_a_test_quotes_is_refused(
    project: Path, file: str
) -> None:
    with pytest.raises(TestQuoteError):
        test_quotes.test_quote_file(project, project / FOLDER, file)


def test_a_folder_reached_through_a_link_is_refused(project: Path, tmp_path_factory: Any) -> None:
    from tests.test_workbench_routes import _link_directory

    elsewhere = tmp_path_factory.mktemp("elsewhere")
    (project / "tests").mkdir(exist_ok=True)
    _link_directory(elsewhere, project / FOLDER)

    with pytest.raises(TestQuoteError):
        test_quotes.test_quote_file(project, project / FOLDER, "Fleet.json")


# ── Running ───────────────────────────────────────────────────────────────


def test_a_run_is_unchanged_until_the_pipeline_moves_a_price(project: Path) -> None:
    http = client()
    assert _save(http).status_code == 200

    unchanged = _run(http).json()
    _pipeline(
        project,
        "df = policy_input.with_columns(premium=pl.col('limit') / 5, referral=pl.lit('none'))",
    )
    moved = _run(http).json()

    assert unchanged["outcome"] == "unchanged"
    assert unchanged["revision"] == read_test_quote(_file(project)).revision
    assert moved["outcome"] == "moved"
    assert moved["moves"] == [
        {"table": "pricing", "row": None, "column": "premium", "before": 100.0, "after": 200.0}
    ]
    assert moved["basis"] != unchanged["basis"]


def _typed_prices() -> list[dict[str, Any]]:
    """The input and priced items keyed by item_id, carried through the pricing even on
    the null quote used to infer the output schema."""
    keyed = json.loads(json.dumps(FORM_TABLES))
    for name, side in (("items", "inputs"), ("item_prices", "outputs")):
        table = next(t for t in keyed if t["name"] == name)
        table[side] = [
            {**column, "index": "typed"} if column["name"] == "item_id" else column
            for column in table[side]
            if column.get("index") != "numbered"
        ]
    return keyed


def test_keyed_rows_reordered_and_numbers_within_tolerance_are_unchanged(
    project: Path,
) -> None:
    _sheets(project, _typed_prices())
    http = client()
    saved = _save(http)
    assert saved.status_code == 200, saved.text
    [row] = _rows(project)
    # Answered in the other order once: a typed index matches its rows by their values.
    row["expected"]["item_prices"].reverse()
    row["expected"]["pricing"][0]["premium"] = 101.0
    row["tolerance_pct"] = 0.05
    row["_note"] = "kept by hand"
    (project / FOLDER / "Fleet.json").write_text(json.dumps([row]), encoding="utf-8")

    result = _run(http).json()

    assert result["outcome"] == "unchanged", result


def test_a_column_the_form_dropped_is_a_removed_field(project: Path) -> None:
    http = client()
    assert _save(http).status_code == 200
    [row] = _rows(project)
    row["expected"]["pricing"][0]["discount"] = 5.0
    (project / FOLDER / "Fleet.json").write_text(json.dumps([row]), encoding="utf-8")

    result = _run(http).json()

    assert (result["outcome"], result["removed"], result["moves"]) == (
        "moved",
        ["pricing.discount"],
        [],
    )


def _charging(project: Path, premium: float = 500.0) -> None:
    """The project's pipeline filling ``transaction_details``, whatever it prices, with *premium*
    and no fee."""
    code = f"df = policy_input.select(full_term_premium=pl.lit({premium}), fee=pl.lit(0.0))"
    _write(with_amounts(_priced(), "workbench_input", "policy_input", code=code), project, "main")


def test_what_a_quote_charges_is_kept_and_one_that_moved_or_is_gone_is_named(
    project: Path,
) -> None:
    _charging(project)
    http = client()
    assert _save(http).status_code == 200
    charged = _rows(project)[0]["expected"]["haute_charge"]
    assert charged == {
        "premium_charged": 500.0,
        "fee_charged": 0.0,
        "total_charged": 500.0,
    }

    _charging(project, premium=600.0)
    run = _run(http).json()

    def move(column: str) -> dict[str, Any]:
        table = {"table": "transaction_details", "row": None}
        return {**table, "column": column, "before": 500.0, "after": 600.0}

    assert run["moves"] == [
        move(name) for name in ("full_term_premium", "premium_charged", "total_charged")
    ]
    assert _accept(http, run).status_code == 200
    [row] = _rows(project)
    assert row["expected"]["haute_charge"]["total_charged"] == 600.0

    # Any of them may be expected alone, within the quote's tolerance, and a field the form no
    # longer has is named as any column is.
    row["expected"]["haute_charge"] = {"total_charged": 601.0, "levy_charged": 5.0}
    row["tolerance_pct"] = 0.05
    (project / FOLDER / "Fleet.json").write_text(json.dumps([row]), encoding="utf-8")
    alone = _run(http).json()
    assert (alone["moves"], alone["removed"]) == ([], ["transaction_details.levy_charged"])


def test_a_kept_mta_is_replayed_as_it_was_kept_whatever_a_release_since_numbers(
    project: Path,
) -> None:
    """Both sides of it hold the policy's line under the name it had then, so nothing typed on it
    still charges nothing on a pipeline that prices a line by its number."""
    down = "pl.col('line').cast(pl.Int64, strict=False).fill_null(40)"
    code = (
        f"df = gear_input.select(full_term_premium=({down} * pl.col('worth')).sum(), "
        "fee=pl.lit(0.0))"
    )
    graph = with_amounts(_priced(), "workbench_input", "gear_input", code=code)
    _write(graph, project, "main")
    _mta_of_gear(project, "typed", {"line": "Leeds", "worth": 10.0})
    http = client()
    kept = _save(http)
    assert kept.status_code == 200, kept.text
    [row] = _rows(project)
    assert row["expected"]["transaction_details"][0]["full_term_premium"] == 400.0
    assert row["expected"]["haute_charge"]["total_charged"] == 0.0

    _mta_of_gear(project, "numbered", {"line": "Leeds", "worth": 10.0})

    assert (_run(http).json()["outcome"], _rows(project)) == ("unchanged", [row])


def test_a_change_dated_a_day_it_cannot_take_effect_on_fails_saying_so(project: Path) -> None:
    """As it is refused in the app: one worked out on no days would charge nothing and pass."""
    _charging(project)
    details = {"inception_date": "2026-01-01", "expiry_date": "2026-12-31"}
    _sheets(project, sample={**FORM_SAMPLE, "quote_details": [details]})
    http = client()
    assert _save(http).status_code == 200
    [row] = _rows(project)
    before = {name: held for name, held in row["input"].items() if name != "quote_details"}
    row["input"]["transaction_details"] = {
        "transaction_type": "cancellation",
        "effective_date": "2025-12-31",
    }
    row["input"]["haute_previous"] = {
        "inputs": {**before, "quote_details": details},
        "charges": [
            {
                "option": 1,
                "from": "2026-01-01",
                "premium_charged": 500.0,
                "fee_charged": 0.0,
            }
        ],
    }
    row["expected"] = {"haute_charge": {"total_charged": 0.0}}
    (project / FOLDER / "Fleet.json").write_text(json.dumps([row]), encoding="utf-8")

    result = _run(http).json()

    assert result["outcome"] == "failed"
    assert "The change cannot be charged: " in result["why"]


def test_a_numbered_tables_rows_reordered_are_matched_by_their_places(project: Path) -> None:
    http = client()
    assert _save(http).status_code == 200
    [row] = _rows(project)
    # The answer's rows the other way round, numbered again as that answer ran: a numbered
    # index of outputs alone is the answer's order, so each place's values moved.
    held = row["expected"]["item_prices"]
    assert len(held) == 2 and held[0]["item_id"] != held[1]["item_id"]
    held.reverse()
    for number, each in enumerate(held, 1):
        each["row_number"] = number
    (project / FOLDER / "Fleet.json").write_text(json.dumps([row]), encoding="utf-8")

    result = _run(http).json()

    assert result["outcome"] == "moved", result
    assert {move["row"] for move in result["moves"]} == {"row_number=1", "row_number=2"}


def test_a_key_held_twice_no_longer_compares(project: Path) -> None:
    _sheets(project, _typed_prices())
    http = client()
    saved = _save(http)
    assert saved.status_code == 200, saved.text
    [row] = _rows(project)
    row["expected"]["item_prices"][1]["item_id"] = "A"
    (project / FOLDER / "Fleet.json").write_text(json.dumps([row]), encoding="utf-8")

    result = _run(http).json()

    assert result["outcome"] == "no_longer_compares"
    assert "holds the key item_id=A twice" in result["why"]


#: A pipeline that resolves, but fails on the quote's own values: a state read as a number.
FAILS_ON_THE_QUOTE = "df = policy_input.with_columns(premium=pl.col('state').cast(pl.Int64))"


def test_a_pipeline_failing_on_the_quote_fails_it(project: Path) -> None:
    http = client()
    assert _save(http).status_code == 200
    _pipeline(project, FAILS_ON_THE_QUOTE)

    result = _run(http).json()

    assert result["outcome"] == "failed" and result["why"]
    assert result["moves"] == []


def test_a_quote_is_priced_on_a_pipeline_deploys_dry_run_refuses(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deploy's dry run prices the null quote, which a pipeline can fail while every quote it
    is given prices; the Preview's test quotes are priced without it, each on its own, and
    the build still runs it."""
    import haute.deploy._schema as schema
    from haute._workbench_output import WorkbenchOutputError

    def refused(*_: Any, **__: Any) -> Any:
        raise WorkbenchOutputError("pricing does not fit the null quote")

    http = client()
    assert _save(http).status_code == 200
    monkeypatch.setattr(schema, "_dry_run_output_schema", refused)
    # Every dry run runs: none is answered from the schema cache.
    monkeypatch.setattr(schema, "_read_schema_cache", lambda _path: {})

    assert _run(http).json()["outcome"] == "unchanged"
    with pytest.raises(WorkbenchOutputError, match="does not fit the null quote"):
        build_release(project, project / "build" / "app")


def test_a_pricing_past_its_deadline_fails_and_closes_its_release_when_it_ends(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    http = client()
    assert _save(http).status_code == 200
    release_event = threading.Event()
    closed: list[bool] = []
    real_check = test_quotes.check_test_quote

    def slow(release: Any, quote: Any) -> Any:
        release_event.wait(5)
        original_close = release.close

        def close() -> None:
            closed.append(True)
            original_close()

        object.__setattr__(release, "close", close)
        return real_check(release, quote)

    import haute.routes.workbench as routes

    monkeypatch.setattr(routes, "check_test_quote", slow)
    monkeypatch.setattr(routes, "RUN_TIMEOUT_SECONDS", 0.05)

    result = _run(http).json()
    release_event.set()

    assert result["outcome"] == "failed" and "took longer than" in result["why"]
    before = _file(project).read_bytes()
    for _ in range(100):
        if closed:
            break
        threading.Event().wait(0.05)
    assert closed == [True]
    assert _file(project).read_bytes() == before


# ── Accepting and deleting ────────────────────────────────────────────────


def _accept(http: TestClient, run: dict[str, Any], **overrides: Any) -> Any:
    body = {
        "branch": run["branch"],
        "basis": run["basis"],
        "quotes": [{"file": run["file"], "revision": run["revision"]}],
        **overrides,
    }
    return http.post("/api/workbench/test-quotes/accept", json=body)


def test_accepting_prices_again_and_writes_the_new_answer(project: Path) -> None:
    http = client()
    assert _save(http).status_code == 200
    _pipeline(
        project,
        "df = policy_input.with_columns(premium=pl.col('limit') / 5, referral=pl.lit('none'))",
    )
    run = _run(http).json()

    accepted = _accept(http, run)

    assert accepted.status_code == 200, accepted.text
    assert [quote["file"] for quote in accepted.json()["accepted"]] == ["Fleet.json"]
    assert [each["premium"] for each in _rows(project)[0]["expected"]["pricing"]] == [200.0]
    assert _run(http).json()["outcome"] == "unchanged"


def test_a_base_image_on_another_python_refuses_the_run_as_the_build_does(project: Path) -> None:
    http = client()
    assert _save(http).status_code == 200
    running = f"{sys.version_info.major}.{sys.version_info.minor}"
    other = "3.12" if running != "3.12" else "3.13"
    (project / ".python-version").write_text(f"{running}\n", encoding="utf-8")
    toml = project / "haute.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + f'\n[deploy.container]\nbase_image = "python:{other}.1-slim"\n',
        encoding="utf-8",
    )

    refused = _run(http)

    assert refused.status_code == 409
    assert f"the project runs Python {running}. Set base_image in haute.toml to" in refused.text


def test_accepting_is_refused_once_the_pipeline_changed_since_the_run(project: Path) -> None:
    http = client()
    assert _save(http).status_code == 200
    before = _file(project).read_bytes()
    run = _run(http).json()
    _pipeline(
        project,
        "df = policy_input.with_columns(premium=pl.col('limit') / 5, referral=pl.lit('none'))",
    )

    refused = _accept(http, run)

    assert refused.status_code == 409
    assert _file(project).read_bytes() == before


def test_accepting_names_a_file_changed_since_the_run_and_leaves_it(project: Path) -> None:
    http = client()
    assert _save(http).status_code == 200
    run = _run(http).json()
    (project / FOLDER / "Fleet.json").write_text(_file(project).read_text() + " ", encoding="utf-8")
    edited = _file(project).read_bytes()

    answered = _accept(http, run).json()

    assert answered["accepted"] == []
    assert answered["refused"] == [{"file": "Fleet.json", "why": "it changed since the run"}]
    assert _file(project).read_bytes() == edited


def test_an_edit_made_outside_haute_while_an_acceptance_priced_is_kept(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    http = client()
    assert _save(http).status_code == 200
    run = _run(http).json()
    import haute.routes.workbench as routes

    real_price = routes.price_request

    def edited_meanwhile(release: Any, request: Any) -> Any:
        answer = real_price(release, request)
        (project / FOLDER / "Fleet.json").write_text(
            _file(project).read_text() + " ", encoding="utf-8"
        )
        return answer

    monkeypatch.setattr(routes, "price_request", edited_meanwhile)

    answered = _accept(http, run).json()

    assert answered["refused"] == [{"file": "Fleet.json", "why": "it changed while it priced"}]
    assert _file(project).read_text().endswith(" ")


def test_an_acceptance_decided_on_another_branch_is_refused(project: Path) -> None:
    http = client()
    assert _save(http).status_code == 200
    run = _run(http).json()

    assert _accept(http, run, branch="elsewhere").status_code == 409


def test_deleting_is_refused_once_the_file_changed_and_removes_it_otherwise(
    project: Path,
) -> None:
    http = client()
    saved = _save(http).json()
    branch = http.get("/api/workbench/test-quotes").json()["branch"]

    stale = http.delete(
        "/api/workbench/test-quotes/Fleet.json", params={"revision": "0" * 64, "branch": branch}
    )
    other = http.delete(
        "/api/workbench/test-quotes/Fleet.json",
        params={"revision": saved["quote"]["revision"], "branch": "elsewhere"},
    )
    deleted = http.delete(
        "/api/workbench/test-quotes/Fleet.json",
        params={"revision": saved["quote"]["revision"], "branch": branch},
    )

    assert (stale.status_code, other.status_code, deleted.status_code) == (409, 409, 200)
    assert not _file(project).exists()
    assert deleted.json()["git_sha"] == git(project, "rev-parse", LEDGER)


# ── The basis ─────────────────────────────────────────────────────────────


def test_the_basis_moves_with_helper_code_outputs_and_artifact_content(project: Path) -> None:
    release = resolve_release(project)
    try:
        first = basis(release)
        # The sample is typing: it changes nothing a test quote replays.
        assert basis(release) == first
        release.resolved.artifact_digests["model"] = "a" * 64
        with_artifact = basis(release)
        release.resolved.artifact_digests["model"] = "b" * 64
        before_outputs = basis(release)
        assert before_outputs != with_artifact != first
        release.resolved.config.output_fields = ["premium"]
        assert basis(release) != before_outputs
    finally:
        release.close()
    (project / "utility.py").write_text("RATE = 1\n", encoding="utf-8")
    (project / "main.py").write_text(
        "import utility  # noqa\n" + (project / "main.py").read_text(), encoding="utf-8"
    )
    helper = resolve_release(project)
    try:
        with_helper = basis(helper)
    finally:
        helper.close()
    (project / "utility.py").write_text("RATE = 2\n", encoding="utf-8")
    changed = resolve_release(project)
    try:
        assert basis(changed) != with_helper
    finally:
        changed.close()


def test_the_basis_moves_with_a_data_file_the_helper_code_reads(project: Path) -> None:
    """WB-69: what a run priced on includes every file of the utility code, so Accept is
    refused when a data file it reads changes, as it is for its ``.py`` files."""
    package = project / "utility"
    package.mkdir()
    (package / "__init__.py").write_text(
        "import json\nfrom pathlib import Path\n"
        "FACTOR = json.loads((Path(__file__).parent / 'rates.json').read_text())['factor']\n",
        encoding="utf-8",
    )
    (package / "rates.json").write_text('{"factor": 2}', encoding="utf-8")
    (project / "main.py").write_text(
        "import utility  # noqa\n" + (project / "main.py").read_text(), encoding="utf-8"
    )
    before = resolve_release(project)
    try:
        priced_on = basis(before)
    finally:
        before.close()
    (package / "rates.json").write_text('{"factor": 3}', encoding="utf-8")
    after = resolve_release(project)
    try:
        assert basis(after) != priced_on
    finally:
        after.close()


# ── The build ─────────────────────────────────────────────────────────────


def test_the_build_passes_with_a_moved_quote_and_reports_it(project: Path) -> None:
    assert _save(client()).status_code == 200
    _pipeline(
        project,
        "df = policy_input.with_columns(premium=pl.col('limit') / 5, referral=pl.lit('none'))",
    )

    built = build_release(project, project / "build" / "app")

    [result] = built.test_quotes
    assert result.outcome == "moved"
    report = render_test_quotes_report(built.test_quotes)
    assert "| Moved | 1 |" in report and "`pricing.premium`" in report


def test_the_build_fails_on_a_quote_that_does_not_price_carrying_every_result(
    project: Path,
) -> None:
    assert _save(client()).status_code == 200
    _pipeline(project, FAILS_ON_THE_QUOTE)

    with pytest.raises(TestQuotesFailedError, match="Fleet.json") as failed:
        build_release(project, project / "build" / "app")

    assert [result.outcome for result in failed.value.results] == ["failed"]


def test_the_build_fails_on_a_deploy_test_quote_that_does_not_match(project: Path) -> None:
    (project / FOLDER).mkdir(parents=True)
    (project / FOLDER / "golden.json").write_text(
        json.dumps(
            [
                {
                    "input": {"policy": {"state": "NY", "limit": 1000}},
                    "expected": {"pricing": {"premium": 1.0}},
                }
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(TestQuotesFailedError, match="golden.json"):
        build_release(project, project / "build" / "app")
    # The same file, scored as an automated project's dry run scores it, fails as well.
    release = resolve_release(project)
    try:
        assert (
            score_test_quote_file(release.resolved, project / FOLDER / "golden.json")["status"]
            == "error"
        )
        assert [r.outcome for r in check_folder(release, project / FOLDER)] == ["failed"]
    finally:
        release.close()


def test_the_build_fails_on_a_file_of_deploys_own_shape_holding_a_change(project: Path) -> None:
    """Deploy leaves an MTA out, so a workbench's build, which prices one, would pass it."""
    (project / FOLDER).mkdir(parents=True)
    new = {
        "quote_details": {"quote_reference": "Q-1", "quote_option": 1},
        "policy": {"state": "NY", "limit": 1000},
    }
    held = [{"input": new}, {"input": {**new, "haute_previous": {}}}]
    (project / FOLDER / "golden.json").write_text(json.dumps(held), encoding="utf-8")

    release = resolve_release(project)
    try:
        [failed] = check_folder(release, project / FOLDER)
    finally:
        release.close()

    assert failed.outcome == "failed"
    assert failed.why == (
        "it holds an MTA or a cancellation: save each from Preview, in a file of its own"
    )


def test_a_project_with_no_test_quotes_builds(project: Path) -> None:
    built = build_release(project, project / "build" / "app")

    assert built.test_quotes == ()
    assert render_test_quotes_report(()) == "# Test quotes\n\nThe project keeps no test quotes.\n"


def test_a_schedule_past_the_preview_routes_rows_is_kept_and_accepted_whole(
    project: Path,
) -> None:
    items = [{"item_id": f"I{n}", "value": str(n)} for n in range(10_050)]
    _sheets(project, sample={**FORM_SAMPLE, "items": items})
    http = client()
    assert _save(http).status_code == 200
    assert len(_rows(project)[0]["expected"]["item_prices"]) == 10_050

    graph = _priced()
    next(node for node in graph.nodes if node.id == "item_premiums").data.config["code"] = (
        "df = items_input.with_columns(premium=pl.col('value') * 3)"
    )
    _write(graph, project, "main")
    run = _run(http).json()
    assert run["outcome"] == "moved" and len(run["moves"]) == 10_049  # item 0 stays at 0
    assert _accept(http, run).status_code == 200

    expected = _rows(project)[0]["expected"]["item_prices"]
    assert len(expected) == 10_050 and expected[-1]["premium"] == 3 * 10_049


@pytest.mark.parametrize(
    ("tolerance", "says"),
    [(True, "non-negative number"), (5, "tolerance_pct is a fraction"), (float("inf"), "finite")],
    ids=["true", "five", "infinite"],
)
def test_a_tolerance_deploy_refuses_is_listed_and_fails_the_build(
    project: Path, tolerance: Any, says: str
) -> None:
    http = client()
    assert _save(http).status_code == 200
    [row] = _rows(project)
    row["tolerance_pct"] = tolerance
    (project / FOLDER / "Fleet.json").write_text(json.dumps([row]), encoding="utf-8")

    [listed] = http.get("/api/workbench/test-quotes").json()["quotes"]
    assert says in listed["problem"]
    with pytest.raises(TestQuotesFailedError, match=says):
        build_release(project, project / "build" / "app")


@pytest.mark.parametrize("fails", [False, True], ids=["moved", "fails"])
def test_haute_app_build_writes_the_report_whether_it_passes_or_fails(
    project: Path, runner: Any, fails: bool
) -> None:
    from haute.cli import cli

    assert _save(client()).status_code == 200
    _pipeline(
        project,
        FAILS_ON_THE_QUOTE
        if fails
        else "df = policy_input.with_columns(premium=pl.col('limit') / 5, referral=pl.lit('none'))",
    )

    result = runner.invoke(cli, ["app", "build"])

    report = (project / "test_quotes_report.md").read_bytes().decode("utf-8")
    if fails:
        assert result.exit_code == 1
        assert "Test quote Fleet.json failed" in result.output
        assert "## Failed" in report and "`Fleet.json`" in report
    else:
        assert result.exit_code == 0, result.output
        assert "Test quote Fleet.json moved: pricing.premium" in result.output
        assert "## Moved" in report
    assert b"\r\n" not in (project / "test_quotes_report.md").read_bytes()


def test_accepting_the_project_answers_fewer_outputs_since_the_run_is_refused(
    project: Path,
) -> None:
    http = client()
    assert _save(http).status_code == 200
    run = _run(http).json()
    before = _file(project).read_bytes()
    toml = project / "haute.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8") + '\n[deploy]\noutput_fields = ["pricing"]\n',
        encoding="utf-8",
    )
    # A projection the pipeline answers: the project still resolves.
    resolve_release(project).close()

    refused = _accept(http, run)

    assert refused.status_code == 409
    assert "What the run priced on changed since" in refused.json()["detail"]
    assert _file(project).read_bytes() == before


def test_a_helper_changed_while_a_run_priced_keeps_its_result_from_being_accepted(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import haute.routes.workbench as routes

    (project / "utility.py").write_text("RATE = 1\n", encoding="utf-8")
    (project / "main.py").write_text(
        "import utility  # noqa\n" + (project / "main.py").read_text(), encoding="utf-8"
    )
    http = client()
    assert _save(http).status_code == 200
    real_check = routes.check_test_quote

    def helper_edited_meanwhile(release: Any, quote: Any) -> Any:
        checked = real_check(release, quote)
        (project / "utility.py").write_text("RATE = 2\n", encoding="utf-8")
        return checked

    monkeypatch.setattr(routes, "check_test_quote", helper_edited_meanwhile)
    run = _run(http).json()
    monkeypatch.setattr(routes, "check_test_quote", real_check)
    before = _file(project).read_bytes()

    refused = _accept(http, run)

    assert refused.status_code == 409
    assert "What the run priced on changed since" in refused.json()["detail"]
    assert _file(project).read_bytes() == before


def test_accepting_two_keeps_an_edit_made_to_the_first_while_the_second_priced(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import haute.routes.workbench as routes

    http = client()
    assert _save(http).status_code == 200
    assert _save(http, "Second").status_code == 200
    first, second = _run(http).json(), _run(http, "Second").json()
    real_price = routes.price_request
    priced: list[str] = []

    def second_edits_the_first(release: Any, request: Any) -> Any:
        priced.append("priced")
        if len(priced) == 2:
            (project / FOLDER / "Fleet.json").write_text(
                _file(project).read_text() + " ", encoding="utf-8"
            )
        return real_price(release, request)

    monkeypatch.setattr(routes, "price_request", second_edits_the_first)

    answered = _accept(
        http,
        first,
        quotes=[
            {"file": "Fleet.json", "revision": first["revision"]},
            {"file": "Second.json", "revision": second["revision"]},
        ],
    ).json()

    # The first was staged before the second priced: the edit after it is the file's now.
    assert [quote["file"] for quote in answered["accepted"]] == ["Fleet.json", "Second.json"]
    assert _file(project).read_text().endswith(" ")


def test_a_run_whose_resolution_runs_past_the_deadline_fails(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import haute.routes.workbench as routes

    http = client()
    assert _save(http).status_code == 200
    resolving = threading.Event()
    real_resolve = routes.resolve_release

    def slow_resolve(root: Path, **options: Any) -> Any:
        resolving.wait(5)
        return real_resolve(root, **options)

    monkeypatch.setattr(routes, "resolve_release", slow_resolve)
    monkeypatch.setattr(routes, "RUN_TIMEOUT_SECONDS", 0.05)

    run = _run(http).json()
    saved = _save(http, "Other")
    resolving.set()

    assert run["outcome"] == "failed" and "took longer than" in run["why"]
    assert run["basis"] is None
    assert saved.status_code == 422 and "took longer than" in saved.json()["detail"]


def _coded(codes: list[str]) -> FormSpec:
    """A form whose cover table has a row for each of *codes*, an Integer index of values
    from a params file, and a limit allowed as the file writes it, ``1000.00``."""
    source = {"file": "codes.csv", "column": "code"}
    cover = {
        "name": "cover",
        "rows": "many",
        "inputs": [
            {
                "name": "code",
                "type": "int",
                "index": "values",
                "options": codes,
                "options_source": source,
            },
            {"name": "amount", "type": "float"},
        ],
    }
    policy = {
        "name": "policy",
        "rows": "one",
        "inputs": [
            {
                "name": "limit",
                "type": "float",
                "options": ["500.00", "1000.00"],
                "options_source": {**source, "column": "limit"},
            }
        ],
    }
    return FormSpec.model_validate({**form(), "schema": {"tables": [policy, cover]}})


def test_an_opened_test_quotes_rows_are_placed_by_their_values_compared_as_their_type() -> None:
    """WB-66: a saved value is one of a column's allowed values as its type reads both, and a
    row goes back to its index value's place wherever the params file now puts it."""
    request = {
        "policy": {"limit": 1000.0},
        "cover": [{"code": 1, "amount": 100.0}, {"code": 2, "amount": 200.0}],
    }

    sample, not_opened = test_quotes.opened_values(_coded(["01", "02"]), request)

    assert not_opened == []
    # The limit as the sheets' choices write it, which the sheet then shows chosen.
    assert sample.values["policy"] == [{"limit": "1000.00"}]
    assert sample.values["cover"] == [
        {"code": "01", "amount": "100"},
        {"code": "02", "amount": "200"},
    ]

    reordered, not_opened = test_quotes.opened_values(_coded(["02", "01"]), request)

    assert not_opened == []
    assert reordered.values["cover"] == [
        {"code": "02", "amount": "200"},
        {"code": "01", "amount": "100"},
    ]


def _numbered(type_: str) -> FormSpec:
    items = {
        "name": "items",
        "rows": "many",
        "inputs": [
            {"name": "row_number", "type": type_, "index": "numbered"},
            {"name": "sum", "type": "int"},
        ],
    }
    return FormSpec.model_validate({**form(), "schema": {"tables": [items]}})


@pytest.mark.parametrize("type_", ["int", "str"])
def test_a_numbered_tables_rows_open_at_the_numbers_they_were_kept_with(type_: str) -> None:
    """The row left empty between them is there again, so the test quote prices as it was kept,
    whatever the pipeline makes of a row's number."""
    items = _numbered(type_)
    typed = {"items": [{"sum": "10"}, {}, {"sum": "30"}]}
    kept = test_quotes.effective_request(items.model_copy(update={"sample": typed}))
    first, third = (1, 3) if type_ == "int" else ("1", "3")
    assert [row["row_number"] for row in kept["items"]] == [first, third]

    sample, not_opened = test_quotes.opened_values(items, kept)

    assert (sample.values["items"], not_opened) == (typed["items"], [])
    opened = items.model_copy(update={"sample": sample.values})
    assert test_quotes.effective_request(opened) == kept


@pytest.mark.parametrize(
    ("numbers", "sums", "anew"),
    [
        # Kept before the table was numbered, by a key of the project's own.
        (["7", "01"], ["", "", "", "", "", "", "10", "20"], ["items[2].row_number"]),
        # Written by hand, with no number to put it back at.
        ([None, "1"], ["20", "10"], []),
    ],
    ids=["no-number", "none-given"],
)
def test_a_number_no_sheet_gives_a_row_is_named_as_it_opens(
    numbers: list[Any], sums: list[str], anew: list[str]
) -> None:
    rows = [{"row_number": number, "sum": 10 * at} for at, number in enumerate(numbers, 1)]

    sample, not_opened = test_quotes.opened_values(_numbered("str"), {"items": rows})

    assert [row.get("sum", "") for row in sample.values["items"]] == sums
    assert not_opened == []
    assert test_quotes.numbered_anew(_numbered("str"), {"items": rows}) == anew


#: One more line than a sheet takes empty above it, beside one on the first.
FAR = [{"row_number": "1", "sum": 10}, {"row_number": "10003", "sum": 20}]


@pytest.mark.parametrize("held", ["both", "its own", "the policy's"])
def test_rows_further_apart_than_a_sheet_takes_are_not_opened(held: str) -> None:
    """As the app opens no quote that holds them, and makes no change of a version that does."""
    own = FAR if held != "the policy's" else FAR[:1]
    policy = FAR if held != "its own" else FAR[:1]
    kept = {"items": own, "haute_previous": {"inputs": {"items": policy}, "charges": []}}
    named = {"its own": "items.row_number", "the policy's": "haute_previous.items.row_number"}

    sample, not_opened = test_quotes.opened_values(_numbered("str"), kept)

    assert not_opened == [name for which, name in named.items() if held in (which, "both")]
    # Those of its own are on the sheet all the same, in the order held, to be put right there.
    assert [row["sum"] for row in sample.values["items"]] == [str(row["sum"]) for row in own]
    assert test_quotes.numbered_anew(_numbered("str"), kept) == []


def test_an_mtas_test_quote_opens_with_each_line_its_policy_shows_an_unticked_box_alone_on() -> (
    None
):
    """As a release that took its item off the form leaves one, so that it prices as it was kept."""
    line = {"name": "line", "type": "int", "index": "numbered"}
    gear = {"name": "gear", "rows": "many", "inputs": [line, {"name": "hired", "type": "bool"}]}
    spec = FormSpec.model_validate({**form(), "schema": {"tables": [gear]}})
    sold = [{"line": 1, "hired": True}, {"line": 2, "hired": False}]
    kept = {
        "gear": sold,
        "transaction_details": {"transaction_type": "mta"},
        "haute_previous": {"inputs": {"gear": sold}, "charges": []},
    }

    sample, not_opened = test_quotes.opened_values(with_own_tables(spec), kept)

    assert (sample.values["gear"], not_opened) == ([{"hired": True}, {"hired": False}], [])
    held = {"sample": sample.values, "previous": sample.previous}
    opened = with_own_tables(spec).model_copy(update=held)
    assert test_quotes.effective_request(opened)["gear"] == sold


@pytest.mark.parametrize("blank", ["", "  "], ids=["empty", "spaces"])
@pytest.mark.parametrize("index", ["numbered", "typed"])
def test_text_that_says_nothing_in_a_test_quote_is_on_neither_side_of_its_change(
    index: str, blank: str
) -> None:
    """As one written by hand, or by a system that writes its blanks out, can hold, on a line, in a
    table of one row, or as all there is of either."""
    line = {"name": "line", "type": "str", "index": index}
    typed = [{"name": "item", "type": "str"}, {"name": "note", "type": "str"}]
    gear = {"name": "gear", "rows": "many", "inputs": [line, *typed]}
    hull = {"name": "hull", "rows": "one", "inputs": [{"name": "yard", "type": "str"}]}
    spec = with_own_tables(
        FormSpec.model_validate({**form(), "schema": {"tables": [gear, hull]}}),
    )
    lines = [{"item": "Winch", "note": blank}, {"note": blank}, {"item": "Pump", "note": "Aft"}]
    sold = {
        "gear": [{"line": f"{at}", **row} for at, row in enumerate(lines, 1)],
        "hull": {"yard": blank},
    }
    kept = {
        **sold,
        "transaction_details": {"transaction_type": "mta"},
        "haute_previous": {"inputs": sold, "charges": []},
    }

    sample, not_opened = test_quotes.opened_values(spec, kept)

    assert not_opened == []
    held = {"sample": sample.values, "previous": sample.previous}
    request = test_quotes.effective_request(spec.model_copy(update=held))
    policy = request["haute_previous"]["inputs"]
    assert {name: request.get(name, {}) for name in sold} == {name: policy[name] for name in sold}
    # A name is what a row is known by, and a number is what its line is.
    left = ["1", "3"] if index == "numbered" else ["1", "2", "3"]
    assert [row["line"] for row in request["gear"]] == left


def test_an_opened_test_quotes_row_whose_value_is_no_longer_allowed_is_left_out_whole() -> None:
    request = {"cover": [{"code": 3, "amount": 300.0}, {"code": 2, "amount": 200.0}]}

    sample, not_opened = test_quotes.opened_values(_coded(["01", "02"]), request)

    assert not_opened == ["cover[1]"]
    assert sample.values["cover"] == [{"code": "01"}, {"code": "02", "amount": "200"}]


def test_deploy_and_the_workbench_read_one_test_quote_file_alike(tmp_path: Path) -> None:
    """A file with a byte-order mark and a repeated key is one quote to both readers."""
    path = tmp_path / "north.json"
    path.write_bytes(
        b'\xef\xbb\xbf[{"input": {"region": "north", "region": "south"}, '
        b'"expected": {"t": [{"p": 1}]}}]'
    )

    read = test_quotes.read_test_quote(path)

    assert read.problem is None
    assert [read.input] == quote_requests(path) == [{"region": "south"}]
