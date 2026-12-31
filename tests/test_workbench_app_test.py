"""The packaged underwriter app tested before any host sees it (specs/workbench, Control
flow 39, WB-08): ``haute app test`` serves a built release on a store made for the run alone
and takes each test quote through the app's own routes."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.engine import make_url

from haute import _workbench_app_test
from haute._project_context import current_project
from haute._quote_store import StoreLocation, store_url
from haute._workbench_app import build_release, read_release
from haute._workbench_app_test import (
    ENVIRONMENT,
    SERVER_POLL_SECONDS,
    SERVER_READY_SECONDS,
    AppTestError,
    _reached,
    _shown_charge,
    run_app_test,
    server_store,
    sqlite_store,
)
from haute._workbench_form import FormSpec, with_own_tables
from haute._workbench_input import with_stand_in
from haute._workbench_rollout import Clock
from haute._workbench_tables import input_tables, quote_request
from tests._project import use_project
from tests._store_servers import Target, configured, server_sign_in
from tests._workbench_helpers import form_files, form_table, with_amounts, write_files
from tests.test_workbench_app import PROJECT_TABLES, PROJECT_VALUES, SETTINGS, STORE_DECLARED
from tests.test_workbench_routes import form, section

#: The test quote the runs take through the app: Preview's sample, priced as the app prices it.
DETAILS = {"quote_details": [{"insured": "Acme"}]}


@pytest.fixture()
def project(tmp_path: Path) -> Iterator[Path]:
    """A workbench project whose sheets price through a generated pipeline, declaring one
    environment of its quote store, its working directory, as tests/test_workbench_app.py
    makes one; the project root put back after."""
    from tests.test_workbench_output import _priced, _write

    original = current_project().root
    use_project(tmp_path)
    (tmp_path / "haute.toml").write_text(SETTINGS + STORE_DECLARED, encoding="utf-8")
    _write(with_amounts(_priced(), "workbench_input", "policy_input"), tmp_path, "main")
    yield tmp_path
    use_project(original)


def _export(cells: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "id": "w_slip",
        "name": "slip",
        "type": "export",
        "x": 0,
        "y": 0,
        "w": 160,
        "h": 40,
        "label": "Slip",
        "tables": [],
        "target": {
            "format": "excel_cells",
            "file_name": "{quote_reference}",
            "cells": cells,
            "blocks": [],
        },
    }


def _sheets(
    project: Path,
    *widgets: dict[str, Any],
    tables: list[dict[str, Any]] = PROJECT_TABLES,
    reference_format: dict[str, Any] | None = None,
) -> FormSpec:
    """The project's form folder holding *tables* and *widgets* on its one sheet."""
    spec = FormSpec.model_validate(
        {
            **form(),
            "name": "motor",
            "schema": {"tables": tables, "reference_format": reference_format or {}},
            "pages": [
                {"id": "p", "title": "Sheet 1", "width": 1280, "sections": [section("s", *widgets)]}
            ],
        }
    )
    folder = project / "workbench"
    shutil.rmtree(folder, ignore_errors=True)
    write_files(folder, form_files(spec, folder))
    return spec


def _cell(table: str, column: str, address: str) -> dict[str, str]:
    return {"table": table, "column": column, "sheet": "Slip", "cell": address, "label_cell": ""}


def _run(project: Path, spec: FormSpec, quotes: list[tuple[str, Any]]) -> Any:
    build_release(project, project / "build" / "app")
    with sqlite_store(project / "build" / "app") as location:
        return run_app_test(project / "build" / "app", location, quotes)


def _request(spec: FormSpec) -> dict[str, Any]:
    """The request a test quote saved from Preview holds: the sample's, under the stand-in."""
    full = with_own_tables(spec)
    return with_stand_in(input_tables(full), quote_request(full, {**PROJECT_VALUES, **DETAILS}))


@pytest.mark.parametrize(
    "reference_format", [None, {"type": "int", "digits": 4}, {"alphanumeric": True}]
)
def test_a_test_quote_is_priced_saved_opened_and_exported_through_the_app(
    project: Path,
    reference_format: dict[str, Any] | None,
) -> None:
    spec = _sheets(
        project,
        _export(
            [_cell("quote_details", "quote_reference", "B1"), _cell("pricing", "premium", "B2")]
        ),
        reference_format=reference_format,
    )

    report = _run(project, spec, [("Fleet", _request(spec))])

    assert report.failed == []
    assert report.passed == [
        "the app opened its store",
        "Fleet: priced, saved and opened again",
        "Fleet: marked final",
        'Fleet: exported by "Slip"',
    ]


def _changing(spec: FormSpec) -> dict[str, Any]:
    """A test quote of an MTA, holding the version it changes."""
    changed = _request(spec)
    period = {"inception_date": "2026-01-01", "expiry_date": "2026-12-31"}
    change = {"transaction_type": "mta", "effective_date": "2026-08-08", "rates_basis": "Inception"}
    changed["quote_details"].update(period)
    changed["transaction_details"] = change
    changed["haute_previous"] = {
        "inputs": {"quote_details": period, "policy": {"limit": 1}},
        "charges": [
            {"option": 1, "from": "2026-01-01", "premium_charged": 100.0, "fee_charged": 0.0}
        ],
    }
    return changed


def test_a_test_quote_that_changes_a_policy_is_priced_on_the_version_it_holds(
    project: Path,
) -> None:
    """Priced and not saved: the app makes a change only of a policy it keeps."""
    spec = _sheets(project)

    report = _run(project, spec, [("Mid-term", _changing(spec)), ("Fleet", _request(spec))])

    assert report.failed == []
    assert report.passed == [
        "the app opened its store",
        "Mid-term: priced on the version it changes",
        "Fleet: priced, saved and opened again",
        "Fleet: marked final",
    ]


def test_a_test_quote_kept_by_names_runs_on_its_lines_once_they_are_numbered(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As a quote the app keeps does: the names are left off, which is said and fails nothing."""
    line = {"name": "row_number", "type": "str", "index": "numbered"}
    table = form_table("items", line, ("item_id", "str"), ("value", "float"), many=True, index=None)
    spec = _sheets(
        project, tables=[each if each["name"] != "items" else table for each in PROJECT_TABLES]
    )
    fleet, change = _request(spec), _changing(spec)
    for request in (fleet, change, change["haute_previous"]["inputs"]):
        # The third held nothing but its name, so nothing prices it any more.
        items = [{"row_number": "Ferry", "value": 10.0}, {"row_number": "Tug", "value": 30.0}]
        request["items"] = [*items, {"row_number": "Barge"}]
    change["haute_previous"]["inputs"]["policy"] = change["policy"]
    charged: list[Any] = []
    sent = _workbench_app_test.post

    def heard(address: str, *asked: Any, **how: Any) -> Any:
        answer = sent(address, *asked, **how)
        if address.endswith("/api/app/price") and answer.status == 200:
            charged.append(_shown_charge(json.loads(answer.body)["charge"])["premium_charged"])
        return answer

    monkeypatch.setattr(_workbench_app_test, "post", heard)

    report = _run(project, spec, [("Mid-term", change), ("Fleet", fleet)])

    assert report.failed == []
    named = ", ".join(f"items[{at}].row_number" for at in (1, 2, 3))
    names = f"{named} left off, as those rows go by their line"
    assert report.notes == [f"Mid-term: {names}", f"Fleet: {names}"]
    assert "Mid-term: priced on the version it changes" in report.passed
    assert "Fleet: marked final" in report.passed
    # Nothing was typed on the change, so it charges nothing.
    assert charged[0] == 0.0


def test_a_test_quote_whose_rows_are_too_far_apart_for_a_sheet_fails_before_it_is_priced(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kept by codes, before its table was numbered: the app opens no quote that holds them, and
    makes no change of a policy that does, whatever is typed on the change."""
    line = {"name": "row_number", "type": "str", "index": "numbered"}
    table = form_table("items", line, ("item_id", "str"), ("value", "float"), many=True, index=None)
    spec = _sheets(
        project, tables=[each if each["name"] != "items" else table for each in PROJECT_TABLES]
    )
    far = [{"row_number": "10002", "value": 10.0}]
    fleet, same, off = _request(spec), _changing(spec), _changing(spec)
    fleet["items"] = same["items"] = far
    off["items"] = []
    for change in (same, off):
        policy = {**change["haute_previous"]["inputs"], "policy": change["policy"], "items": far}
        change["haute_previous"] = {**change["haute_previous"], "inputs": policy}
    asked: list[str] = []
    sent = _workbench_app_test.post

    def heard(address: str, *body: Any, **how: Any) -> Any:
        asked.append(address)
        return sent(address, *body, **how)

    monkeypatch.setattr(_workbench_app_test, "post", heard)

    report = _run(project, spec, [("Fleet", fleet), ("Same", same), ("Off", off)])

    own, policys = "items.row_number", "haute_previous.items.row_number"
    assert report.failed == [
        f"Fleet: put on the sheets, but not {own}",
        f"Same: put on the sheets, but not {own}, {policys}",
        f"Off: put on the sheets, but not {policys}",
    ]
    assert (report.passed, report.notes, asked) == (["the app opened its store"], [], [])


def test_an_export_that_cannot_be_written_fails_the_run_naming_it(project: Path) -> None:
    # A cell of a many-row table, which holds a value per row: a problem of the Export's.
    spec = _sheets(project, _export([_cell("items", "value", "B1")]))

    report = _run(project, spec, [("Fleet", _request(spec))])

    assert report.failed == [
        'Fleet: exported by "Slip", HTTP 422: Export "Slip" cannot be written: it writes '
        "items.value, a column of a many-row table."
    ]


def test_with_no_test_quotes_the_app_opens_its_store_and_saves_nothing(project: Path) -> None:
    spec = _sheets(project)

    report = _run(project, spec, [])

    assert (report.passed, report.failed) == (["the app opened its store"], [])
    assert report.notes == ["no test quotes: the app opened its store and saved no quote"]


def test_a_store_whose_tables_do_not_fit_fails_the_run(project: Path, tmp_path: Path) -> None:
    import sqlite3

    _sheets(project)
    release = project / "build" / "app"
    build_release(project, release)
    # The release's tables, but for a column renamed since.
    store = Target("sqlite", store_url(tmp_path / "other.sqlite"))
    store.make(read_release(release)[1])
    with sqlite3.connect(tmp_path / "other.sqlite") as raw:
        raw.execute('ALTER TABLE policy RENAME COLUMN "limit" TO limit_old')

    report = run_app_test(release, StoreLocation(ENVIRONMENT, store.url), [])

    assert report.passed == []
    assert len(report.failed) == 1
    assert report.failed[0].startswith(
        "the app opened its store: This database's tables do not fit"
    )


def test_haute_app_test_takes_the_projects_test_quotes_through_the_built_app(
    project: Path,
) -> None:
    from click.testing import CliRunner

    from haute.cli import cli

    spec = _sheets(project, _export([_cell("pricing", "premium", "B2")]))
    quotes = project / "tests" / "quotes"
    quotes.mkdir(parents=True)
    (quotes / "Fleet.json").write_text(
        json.dumps([{"input": _request(spec), "expected": {}}]), encoding="utf-8"
    )
    built = CliRunner().invoke(cli, ["app", "build", "out"])
    assert built.exit_code == 0, built.output

    passed = CliRunner().invoke(cli, ["app", "test", "out"])

    assert passed.exit_code == 0, passed.output
    assert "✓ A store of the release's tables made on SQLite for the run" in passed.output
    assert '✓ Fleet: exported by "Slip"' in passed.output

    unbuilt = CliRunner().invoke(cli, ["app", "test", "elsewhere"])
    assert unbuilt.exit_code == 1
    assert (
        "elsewhere holds no release: build one with 'haute app build', or with 'haute app "
        "serve', which needs no uv and builds it in .haute/app/release."
    ) in unbuilt.output

    _sheets(project, _export([_cell("items", "value", "B1")]))
    assert CliRunner().invoke(cli, ["app", "build", "out"]).exit_code == 0
    failed = CliRunner().invoke(cli, ["app", "test", "out"])
    assert failed.exit_code == 1
    assert "The packaged app failed 1 of its checks" in failed.output


@pytest.fixture(
    params=[pytest.param(name, marks=pytest.mark.store_servers) for name in configured()]
)
def server(request: pytest.FixtureRequest) -> str:
    return str(request.param)


def test_on_a_server_engine_the_run_makes_its_own_database_and_drops_it(
    project: Path, server: str
) -> None:
    from sqlalchemy import text

    from haute._quote_store._store import make_engine

    spec = _sheets(project, _export([_cell("pricing", "premium", "B2")]))
    release = project / "build" / "app"
    build_release(project, release)
    url = os.environ[f"HAUTE_TEST_{server.upper()}_URL"]
    sign_in = server_sign_in(server)

    with server_store(url, sign_in, release) as location:
        report = run_app_test(release, location, [("Fleet", _request(spec))])
        made = make_url(location.url).database

    assert report.failed == [] and 'Fleet: exported by "Slip"' in report.passed
    engine = make_engine(url, sign_in=sign_in)
    try:
        with engine.connect() as connection:
            listed = (
                "SELECT name FROM sys.databases"
                if server == "sqlserver"
                else "SELECT datname FROM pg_database"
            )
            names = {row[0] for row in connection.execute(text(listed))}
    finally:
        engine.dispose()
    assert made not in names


@pytest.mark.parametrize("exports", [[], [_export([_cell("pricing", "premium", "B2")])]])
def test_a_quote_not_ready_to_be_final_is_a_note_and_a_failed_finalising_fails_the_run(
    project: Path, monkeypatch: pytest.MonkeyPatch, exports: list[Any]
) -> None:
    """Whether or not the sheets have an Export, as every quote has to be marked final."""
    from haute._quote_store._book import QuoteBook
    from haute._quote_store._store import QuoteNotReadyError

    spec = _sheets(project, *exports)

    def not_ready(*_args: Any, **_kwargs: Any) -> Any:
        raise QuoteNotReadyError("Fill in State first.", failing=["policy.state needs a value"])

    monkeypatch.setattr(QuoteBook, "finalise", not_ready)
    noted = _run(project, spec, [("Fleet", _request(spec))])

    def failing(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("the store broke")

    monkeypatch.setattr(QuoteBook, "finalise", failing)
    failed = _run(project, spec, [("Fleet", _request(spec))])

    assert noted.failed == []
    assert noted.notes == ["Fleet: not marked final: HTTP 409: Fill in State first."]
    assert len(failed.failed) == 1
    assert failed.failed[0].startswith("Fleet: marked final, HTTP 500")
    assert "the store broke" not in failed.failed[0]


class _StartingServer:
    """An engine whose server refuses its first *refusals* connections, as a database inside a
    service container still starting does, then takes one; *error* is what it raises."""

    def __init__(self, refusals: int, error: Exception) -> None:
        self.refusals = refusals
        self.error = error
        self.asked = 0

    def connect(self) -> str:
        self.asked += 1
        if self.asked <= self.refusals:
            raise self.error
        return "connected"


class _Waited:
    """A clock that passes only as the wait sleeps, each sleep kept."""

    def __init__(self) -> None:
        self.time = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> Clock:
        return Clock(now=lambda: self.time, sleep=self.sleep)

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.time += seconds


def _refused() -> Exception:
    """A connection the server refused, raised before any statement."""
    from sqlalchemy.exc import OperationalError

    return OperationalError(None, None, Exception("Login failed: the server is starting"))


def test_a_server_still_starting_is_asked_again_until_it_takes_the_connection() -> None:
    server = _StartingServer(3, _refused())
    waited = _Waited()

    connection = _reached(server, waited.clock())  # type: ignore[arg-type]

    assert connection == "connected"
    assert server.asked == 4
    assert waited.sleeps == [SERVER_POLL_SECONDS] * 3


def test_a_server_that_never_takes_the_connection_fails_the_run_with_its_last_refusal() -> None:
    server = _StartingServer(10_000, _refused())
    waited = _Waited()

    with pytest.raises(AppTestError) as refused:
        _reached(server, waited.clock())  # type: ignore[arg-type]

    assert f"within {int(SERVER_READY_SECONDS)} seconds" in str(refused.value)
    assert "Login failed: the server is starting" in str(refused.value)
    # Asked for the whole wait and no longer: once more as it ends.
    assert sum(waited.sleeps) == SERVER_READY_SECONDS
    assert server.asked == len(waited.sleeps) + 1


def test_an_error_that_is_no_refused_connection_is_raised_at_once() -> None:
    from sqlalchemy.exc import ProgrammingError

    statement_failed = ProgrammingError("SELECT 1", None, Exception("no such table"))
    for error in (statement_failed, RuntimeError("the driver is not installed")):
        server = _StartingServer(1, error)
        waited = _Waited()

        with pytest.raises(type(error)):
            _reached(server, waited.clock())  # type: ignore[arg-type]

        assert server.asked == 1 and waited.sleeps == []


def test_time_spent_on_slow_refusals_counts_towards_the_wait() -> None:
    """A server that takes half a minute to refuse each connection is asked only while the
    wait lasts: the time goes on the connections, not only on the pauses between them."""
    waited = _Waited()
    server = _StartingServer(10_000, _refused())
    ask = server.connect

    def slow() -> str:
        waited.time += 30.0
        return ask()

    server.connect = slow  # type: ignore[method-assign]

    with pytest.raises(AppTestError):
        _reached(server, waited.clock())  # type: ignore[arg-type]

    # Four refusals of 30 seconds, and the pauses between, pass the two minutes.
    assert server.asked == 4
    assert len(waited.sleeps) == 3
