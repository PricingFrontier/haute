"""The version of the policy an MTA or a cancellation changes (specs/workbench), held with the
form's sample: what the browser makes of a priced sample and the server charges from it, in the
form and its folder, in the editor, whose nodes read none of it, and in its test quotes. How a
request holding one is priced is ``tests/test_workbench_change.py``'s."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from haute import _workbench_test_quotes as test_quotes
from haute._json_safe import carried_whole, to_json_safe
from haute._project_context import current_project
from haute._types import NodeType
from haute._workbench_app import resolve_release
from haute._workbench_change import Pricer, entry_of, price_entry, work_out
from haute._workbench_folder import folder_files, form_from_files
from haute._workbench_form import (
    CHARGE_KEY,
    FormSpec,
    WorkbenchFormError,
    form_revision,
    render_form,
    without_sample,
)
from haute._workbench_input import WorkbenchInputError, with_stand_in, workbench_table_frames
from haute._workbench_nodes import given_config
from haute._workbench_tables import (
    input_tables,
    rows_held,
    sample_quote,
    version_as_held,
    workbench_tables,
)
from haute._workbench_versions import UnplacedRowsError, opening_cells, sample_request
from haute.deploy._config import DeployConfig, resolve_config
from haute.deploy._utils import shipped_graph
from haute.routes._error_handlers import install_failure_answers
from haute.routes.workbench import router
from tests._preview_targets import node_target
from tests._project import project_app, use_project
from tests._workbench_helpers import tables_form, workbench_project
from tests.test_workbench_output import _write
from tests.test_workbench_price import BOUND, NEW, TABLES, pipeline

FIXTURES = Path(__file__).resolve().parents[1] / "frontend/src/utils/__tests__/fixtures"
#: Preview's sample as priced, made an MTA by the browser, and that a cancellation; another made
#: a cancellation whose sheets hide some of it; and one whose own hide some of its policy.
PREVIEWED = FIXTURES / "policyChange.json"
CANCELLED = FIXTURES / "policyCancelled.json"
HIDDEN = FIXTURES / "policyHidden.json"
CHANGE = {
    "transaction_type": "mta",
    "effective_date": "2026-08-08",
    "rates_basis": "Inception",
}
#: The sample made an MTA doubling what the fleet is worth.
SAMPLE = {**NEW, "transaction_details": [CHANGE], "fleet": [{"port": "Leith", "worth": "2,000"}]}
#: The version it changes, whose first voyage took more days than a browser's number holds.
PREVIOUS = copy.deepcopy(BOUND)
PREVIOUS["inputs"]["voyages"][0]["days"] = 2**60 + 1


# ── What the browser makes ────────────────────────────────────────────────


def _priced(form: FormSpec, tables: Mapping[str, Any]) -> dict[str, Any]:
    """What a price of *form*'s sample answers with, priced as *tables* say: at 1.2 of the
    policy's limit and a fee."""
    request = sample_request(form)

    def price(request: Mapping[str, Any]) -> dict[str, Any]:
        amounts = {"full_term_premium": request["policy"]["limit"] * 1.2, "fee": 25.0}
        return {"transaction_details": amounts}

    entry = entry_of(form, with_stand_in(input_tables(form), request))
    priced = price_entry(entry, Pricer(price, str))
    if tables:
        [amounts] = tables["transaction_details"]
        own = priced.document["transaction_details"]
        assert {name: amounts[name] for name in own} == own
    return {
        "sample": to_json_safe(sample_quote(form)),
        "priced": to_json_safe(request),
        "cells": opening_cells(form, request),
        "tables": tables,
        "rows_held": rows_held(form, request),
        "charge": work_out(entry, priced).answer.model_dump(mode="json"),
    }


def test_the_changes_the_browser_makes_of_a_priced_sample_are_charged_from_what_was_priced() -> (
    None
):
    """Preview's MTA and its cancellation are made in the browser
    (``frontend/src/utils/policyChange.ts``), so what it makes, and what it makes it of, are
    held here to what the server types and charges."""
    fixture = json.loads(PREVIEWED.read_text(encoding="utf-8"))

    def form(**parts: Any) -> FormSpec:
        return FormSpec.model_validate({**fixture["form"], **parts})

    assert _priced(form(), fixture["price"]["tables"]) == fixture["price"]
    # Made an MTA it changes nothing, and typed on it is charged for what it changes.
    assert _priced(form(**fixture["changed"]), {})["charge"]["total"] == 0.0
    mta = form(sample=fixture["typed"], previous=fixture["changed"]["previous"])
    assert _priced(mta, fixture["typed_price"]["tables"]) == fixture["typed_price"]
    # Cancelled, both entries are refunded for the 92 days left, and once each.
    refund = _priced(form(**fixture["cancelled"]), {})["charge"]
    assert [entry["option"] for entry in refund["term"]] == [1, 2]
    assert refund["total"] == round(-1200 * 92 / 365 - 480 * 92 / 146, 2) == -604.93


def test_the_cancellation_the_browser_makes_prices_every_input_as_its_version_does() -> None:
    """Whether its sheets hid it, left its box unticked or gave its row by an index of values."""
    fixture = json.loads(CANCELLED.read_text(encoding="utf-8"))
    given = sample_request(FormSpec.model_validate(fixture["form"]))
    assert to_json_safe(given) == fixture["price"]["priced"]

    priced = sample_request(FormSpec.model_validate({**fixture["form"], **fixture["changed"]}))

    version = priced.pop("haute_previous")["inputs"]
    own = {"transaction_type": "cancellation", "effective_date": "2026-09-01"}
    assert priced == {
        **version,
        "transaction_details": {**version["transaction_details"], **own},
    }


def test_the_cancellation_of_an_mta_whose_sheets_hide_some_of_its_policy_holds_all_of_it() -> None:
    """The MTA was priced holding what a condition hides and a row that shows nothing typed, and
    its cancellation holds them wherever that is read: priced, by a node of the editor, in a test
    quote kept of it and in that opened again."""
    fixture = json.loads(HIDDEN.read_text(encoding="utf-8"))
    mta = FormSpec.model_validate(fixture["form"])
    assert _priced(mta, fixture["price"]["tables"]) == fixture["price"]
    # A change of one that took what it hides off the policy opens without it.
    inputs = {**fixture["form"]["previous"]["inputs"], "policy": fixture["unticked"]["policy"]}
    previous = {**fixture["form"]["previous"], "inputs": inputs}
    unticked = FormSpec.model_validate({**fixture["form"], "previous": previous})
    opened = opening_cells(unticked, sample_request(unticked))
    assert opened == {**fixture["price"]["cells"], **fixture["unticked"]["cells"]}

    cancelled = FormSpec.model_validate({**fixture["form"], **fixture["changed"]})
    version = fixture["changed"]["previous"]
    own = {"transaction_type": "cancellation", "effective_date": "2026-10-01"}
    holds = {
        **version["inputs"],
        "transaction_details": {**own, "rating_date": "2026-01-01"},
    }
    assert sample_request(cancelled) == {**holds, "haute_previous": version}
    assert workbench_tables(cancelled).sample == holds

    kept = test_quotes.effective_request(cancelled)
    assert kept == with_stand_in(input_tables(cancelled), sample_request(cancelled))
    sample, not_opened = test_quotes.opened_values(cancelled, kept)
    assert not_opened == []
    again = cancelled.model_copy(update={"sample": sample.values, "previous": sample.previous})
    assert test_quotes.effective_request(again) == kept


def _cancelled(*perils: str) -> FormSpec:
    """The browser's cancellation on a form whose covers are *perils*."""
    fixture = json.loads(CANCELLED.read_text(encoding="utf-8"))
    form = {**fixture["form"], **fixture["changed"]}
    for table in form["schema"]["tables"]:
        for held in table["inputs"]:
            if held["name"] == "peril":
                held["options"] = list(perils)
    return FormSpec.model_validate(form)


def test_a_cancellation_in_preview_has_no_row_for_a_value_allowed_since() -> None:
    priced = sample_request(_cancelled("Fire", "Flood", "Storm", "Theft"))

    assert priced["covers"] == priced["haute_previous"]["inputs"]["covers"]
    assert [row["peril"] for row in priced["covers"]] == ["Fire", "Flood", "Theft"]


def test_a_cancellations_test_quote_opens_holding_what_its_version_does() -> None:
    """Each box that is unticked, and no row for a value allowed since it was kept."""
    request = test_quotes.effective_request(_cancelled("Fire", "Flood", "Theft"))
    now = _cancelled("Fire", "Flood", "Storm", "Theft")

    sample, not_opened = test_quotes.opened_values(now, request)

    assert not_opened == []
    assert sample.values["policy"] == [{"state": "NY", "alarm": False}]
    opened = now.model_copy(update={"sample": sample.values, "previous": sample.previous})
    # Its rows at the numbers they had too, an empty one between them among them.
    assert [row["row_number"] for row in request["items"]] == [1, 3]
    assert test_quotes.effective_request(opened) == request


def test_a_sample_changing_a_version_with_a_row_the_form_no_longer_allows_is_not_priced() -> None:
    """Its sheets have no place for the row, so it would be priced as if it took it off: nor is it
    on the canvas, which has its tables all the same."""
    held = test_quotes.effective_request(_cancelled("Fire", "Flood", "Theft"))
    assert len(held["haute_previous"]["inputs"]["covers"]) == 3
    now = _cancelled("Flood")
    problem = (
        "the version it changes holds covers row 1 (Fire), covers row 3 (Theft), which the form no "
        "longer allows, so the change would take that off the policy"
    )

    with pytest.raises(UnplacedRowsError, match=re.escape(problem)):
        test_quotes.effective_request(now)

    tables = workbench_tables(now)
    assert [table.name for table in tables.tables] == [table.name for table in input_tables(now)]
    with pytest.raises(WorkbenchInputError) as refused:
        workbench_table_frames(given_config(NodeType.WORKBENCH_INPUT, {}, tables))
    assert str(refused.value) == f"The workbench's sample cannot be priced: {problem}."


@pytest.mark.parametrize("number", [2**53, -(2**53), 2**63 - 1, -(2**63) + 1])
def test_a_whole_number_a_browser_cannot_hold_comes_back_as_itself(number: int) -> None:
    assert carried_whole(to_json_safe(number)) == number


@pytest.mark.parametrize(("table", "held"), [("fleet", "Leith"), ("voyages", [7])])
def test_what_is_no_row_of_a_version_is_carried_as_it_is(table: str, held: Any) -> None:
    """From the form's own file, which a person can write, and from another app: whoever prices
    a change of it is told, by the Workbench Input, when it reads the row."""
    previous = copy.deepcopy(PREVIOUS)
    previous["inputs"][table] = held
    spec = tables_form(TABLES, SAMPLE, previous=previous)

    for carried in (sample_request(spec)["haute_previous"], version_as_held(spec, previous)):
        assert carried["inputs"][table] == held


@pytest.mark.parametrize(
    ("held", "read"), [("12", 12), (12.0, 12), (12.5, 12.5)], ids=["text", "whole", "not whole"]
)
def test_every_version_another_app_gives_is_read_by_the_types_of_this_forms_columns(
    held: Any, read: Any
) -> None:
    """The one changed, and each of its term's that an MTA dated before another is priced on. What
    is no whole number is left for the Workbench Input to refuse."""
    older = copy.deepcopy(PREVIOUS)
    older["inputs"]["voyages"][0]["days"] = held
    first = {"option": 1, "from": "2026-01-01", "overridden": False, "inputs": older["inputs"]}
    previous = {**older, "versions": [first]}

    version = version_as_held(tables_form(TABLES, SAMPLE), previous)

    days = [each["inputs"]["voyages"][0]["days"] for each in (version, *version["versions"])]
    assert [repr(each) for each in days] == [repr(read)] * 2


# ── The form and its folder ───────────────────────────────────────────────


def test_the_version_is_one_file_of_the_folder_while_the_sample_changes_one(
    tmp_path: Path,
) -> None:
    spec = tables_form(TABLES, SAMPLE, previous=PREVIOUS)
    files = folder_files(spec, tmp_path)

    # As a request holds it, but for a whole number a browser would round, which is its text, and
    # what is None, which is left out.
    kept = copy.deepcopy(PREVIOUS)
    kept["inputs"]["voyages"][0]["days"] = str(2**60 + 1)
    assert kept["charges"][0].pop("full_term_before") is None
    assert json.loads(files["previous.json"]) == kept
    assert "previous.json" not in folder_files(tables_form(TABLES, SAMPLE), tmp_path)
    # Read back, the form is the one written, and a request of it holds the number itself.
    config = _config(tmp_path)
    read, _grown = form_from_files(config, files)
    assert read.previous == spec.previous
    assert sample_request(read)["haute_previous"] == PREVIOUS


def _config(tmp_path: Path) -> Any:
    from haute._workbench_config import read_workbench_config

    workbench_project(tmp_path, TABLES)
    return read_workbench_config(tmp_path)


@pytest.mark.parametrize(
    ("name", "content", "refusal"),
    [
        ("previous.json", b'{"inputs": {}}', "previous.json: charges: Field required"),
        (
            "previous.json",
            b'{"inputs": {}, "charges": [{"option": 1, "from": "2026-01-01", '
            b'"premium_charged": NaN, "fee_charged": 0}]}',
            "previous.json: charges.0.premium_charged: Input should be a finite number",
        ),
        ("Previous.json", b"{}", "Previous.json must be named in lower case"),
    ],
)
def test_a_version_the_folder_should_not_hold_is_refused(
    tmp_path: Path, name: str, content: bytes, refusal: str
) -> None:
    config = _config(tmp_path)
    files = {**folder_files(tables_form(TABLES, SAMPLE), tmp_path), name: content}

    with pytest.raises(WorkbenchFormError, match=refusal):
        form_from_files(config, files)


def test_a_release_ships_neither_the_sample_nor_the_version_it_changes() -> None:
    changed = tables_form(TABLES, SAMPLE, previous=PREVIOUS)

    shipped = render_form(without_sample(changed))

    assert shipped == render_form(tables_form(TABLES))
    assert form_revision(shipped.encode()) == form_revision(
        render_form(tables_form(TABLES)).encode()
    )


def test_a_blank_sample_changes_nothing_whatever_version_the_form_holds() -> None:
    assert sample_request(tables_form(TABLES, {}, previous=PREVIOUS)) == {}


# ── The editor ────────────────────────────────────────────────────────────


@pytest.fixture
def project(tmp_path: Path) -> Iterator[Path]:
    """A workbench project whose saved sample is an MTA, the working directory."""
    original = current_project().root
    use_project(tmp_path)
    _write(pipeline(), tmp_path, "main")
    workbench_project(tmp_path, TABLES, SAMPLE, previous=PREVIOUS)
    yield tmp_path
    use_project(original)


def _preview(port: str, sample: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    graph = pipeline().model_dump(mode="json")
    body = {} if sample is None else {"workbench_sample": sample}
    answer = TestClient(project_app()).post(
        "/api/pipeline/preview",
        json={"graph": graph, "target": node_target("workbench_input", port_label=port), **body},
    )
    assert answer.status_code == 200, answer.text
    rows: list[dict[str, Any]] = answer.json()["preview"]
    return rows


@pytest.mark.usefixtures("project")
def test_a_node_reads_a_changes_own_details_on_its_rating_date_and_none_of_its_version() -> None:
    assert _preview("fleet_input")[0]["worth"] == 2000
    [entry] = _preview("transaction_details_input")
    assert (entry["transaction_type"], entry["rating_date"]) == ("mta", "2026-01-01")

    # A charge typed on it is in the sample, and in no frame.
    typed = {**CHANGE, "rates_basis": "Effective date", "fee": "25"}
    own = {"values": {**SAMPLE, "transaction_details": [typed]}}
    [entry] = _preview("transaction_details_input", {**own, "previous": PREVIOUS})
    assert entry["rating_date"] == "2026-08-08"
    assert "fee" not in entry
    # A cancellation is previewed for the full term, as a new quote on its details would be.
    ends = {"transaction_type": "cancellation", "effective_date": "2026-08-08"}
    cancelled = {"values": {**NEW, "transaction_details": [ends]}, "previous": PREVIOUS}
    [entry] = _preview("transaction_details_input", cancelled)
    assert entry["rating_date"] == "2026-01-01"
    assert _preview("fleet_input", cancelled)[0]["worth"] == 1000


def test_no_part_of_the_version_reaches_a_node_whatever_it_holds() -> None:
    form = tables_form(TABLES, SAMPLE, previous=PREVIOUS)
    config = given_config(NodeType.WORKBENCH_INPUT, {}, workbench_tables(form))

    frames = workbench_table_frames(config)

    assert set(frames) == {
        "quote_details_input",
        "transaction_details_input",
        "fleet_input",
        "voyages_input",
    }
    assert "haute_previous" not in config["sample"]


def test_a_deploy_carries_neither_the_sample_nor_its_version(project: Path) -> None:
    resolved = resolve_config(DeployConfig(pipeline_file=project / "main.py", model_name="m"))
    try:
        assert "haute_previous" not in resolved.input_schema
        shipped = json.dumps(shipped_graph(resolved.pruned_graph))
    finally:
        resolved.close()

    assert "Leith" not in shipped


@pytest.mark.usefixtures("project")
def test_the_tables_route_types_the_sample_without_its_version() -> None:
    app = FastAPI()
    install_failure_answers(app)
    app.include_router(router)

    body = TestClient(app).get("/api/workbench/tables").json()

    assert body["sample"]["fleet"] == {"port": "Leith", "worth": 2000}
    assert "haute_previous" not in body["sample"]


# ── Test quotes ───────────────────────────────────────────────────────────


def test_a_changes_test_quote_holds_its_version_and_is_charged_and_opens_from_it(
    project: Path,
) -> None:
    release = resolve_release(project)
    try:
        request = test_quotes.effective_request(release.form)
        answer = test_quotes.price_request(release, request)
    finally:
        release.close()

    assert request["haute_previous"] == PREVIOUS
    # 2,400 less 1,200 for 146 of the policy's 365 days.
    charged = answer[CHARGE_KEY]
    assert (charged["premium_charged"], charged["total_charged"]) == (480.0, 480.0)

    sample, not_opened = test_quotes.opened_values(tables_form(TABLES), request)

    assert not_opened == []
    assert sample.previous == tables_form(TABLES, previous=PREVIOUS).previous
    assert sample.values["transaction_details"][0]["transaction_type"] == "mta"
    # A test quote whose version cannot be read opens without it, and says so.
    broken = {**request, "haute_previous": {"inputs": {}}}
    sample, not_opened = test_quotes.opened_values(tables_form(TABLES), broken)
    assert (sample.previous, not_opened) == (None, ["haute_previous"])
