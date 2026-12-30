"""An MTA and a cancellation through the underwriter app's routes (specs/workbench): made from
the version the policy stands at, charged for what they change of it by the server whichever of
the price route and a save asks, actioned and undone, and given with that version to an app that
keeps neither. The rules themselves are the book's (tests/test_quote_book_changes.py,
tests/test_quote_book_charges.py and tests/test_quote_book_held.py) and the sums'
(tests/test_workbench_charge.py)."""

from __future__ import annotations

import copy
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

import haute._workbench_app as workbench_app
import haute._workbench_change as workbench_change
from haute._project_context import current_project
from haute._quote_store import StoreLocation, store_url
from haute._workbench_app import create_app
from haute._workbench_app_quotes import _charge_moved
from haute._workbench_change import charged_amounts
from haute._workbench_form import FormSpec
from haute._workbench_import import Source
from tests._project import use_project
from tests._workbench_helpers import charge_of, on_sheets, with_details
from tests._workbench_impact_apps import (
    TEST,
    amounts_code,
    client_of,
    column,
    form_of,
    written_release,
)
from tests.test_workbench_app_quotes import ANA, DETAILS, JO, Page, address, component_id

POLICY_COLUMNS = [column("state"), column("exposure", "float"), column("mileage", "int")]
PREMIUM = [column("premium", "float")]
FORM = form_of(POLICY_COLUMNS, PREMIUM)
#: The premium for the full term half the exposure, a tenth dearer from 2027.
CODE = "df = policy_details_input.select(premium=pl.col('exposure') / 2)"
RATED = amounts_code(
    "pl.col('exposure') / 2 * pl.when(pl.col('rating_date') >= pl.date(2027, 1, 1))"
    ".then(1.1).otherwise(1.0)",
    fee="20.0",
)
YEAR = {"inception_date": "2026-11-01", "expiry_date": "2027-10-31"}
#: What is left of it from 1 March 2027.
LEFT = 245 / 365
#: A whole number past 2^53, which a browser would round.
MILEAGE = 9007199254740993
POLICY = {"state": "NY", "exposure": "1000", "mileage": str(MILEAGE)}
VALUES = {"quote_details": [{**DETAILS, **YEAR}], "policy_details": [POLICY]}


def shown(premium: float, **fee: float) -> dict[str, Any]:
    """What a pricing at *premium* answers, with a new quote's *fee*, which no other has."""
    amounts = {"full_term_premium": premium, **fee}
    return {"pricing_output": [{"premium": premium}], "transaction_details": [amounts]}


def _charged(answer: dict[str, Any]) -> dict[str, float | None]:
    """What a priced or saved *answer* charges, and the total."""
    charge = answer["charge"]
    lines = {name: charge[name]["charged"] for name in ("premium", "fee")}
    return {**lines, "total": charge["total"]}


def as_shown(answer: dict[str, Any]) -> dict[str, float | None]:
    """The same as a page that shows it sends it back with a save."""
    return {f"{name}_charged": amount for name, amount in _charged(answer).items()}


def charging(**amounts: float) -> Any:
    """What an entry charging *amounts* and nothing else answers."""
    held = {"premium": 0.0, "fee": 0.0, **amounts}
    return {**held, "total": pytest.approx(sum(amounts.values()))}


def changed(exposure: str = "1600", **typed: Any) -> dict[str, Any]:
    """The policy's sheets with another exposure, from the middle of its year, at inception's
    rates, with *typed* of the entry itself."""
    entry = {"effective_date": "2027-03-01", "rates_basis": "Inception", **typed}
    return {
        "quote_details": [{**DETAILS, **YEAR}],
        "transaction_details": [entry],
        "policy_details": [{**POLICY, "exposure": exposure}],
    }


@pytest.fixture(autouse=True)
def _project(tmp_path: Path) -> Iterator[None]:
    original = current_project().root
    use_project(tmp_path)
    yield
    use_project(original)


@pytest.fixture
def page(tmp_path: Path) -> Iterator[Page]:
    release = written_release(tmp_path / "release", FORM, CODE, RATED)
    with client_of(release, tmp_path / "store.sqlite") as client:
        yield Page(client)


def _ok(answer: Any) -> Any:
    assert answer.status_code == 200, answer.text
    return answer.json()


def _bound(page: Page, values: dict[str, Any] = VALUES) -> dict[str, Any]:
    made = _ok(page.create(values=values))["quote"]
    saved = _ok(page.save(made, values=values, shown=shown(500.0, fee=20.0)))["quote"]
    final = _ok(page.change(saved, "final"))["quote"]
    quote: dict[str, Any] = _ok(page.change(final, "bind", operation=page.key()))["quote"]
    return quote


def _source(quote: dict[str, Any], relation: str = "mta") -> dict[str, Any]:
    names = ("reference", "option", "content_version")
    return {**{name: quote[name] for name in names}, "relation": relation}


def _entry(quote: dict[str, Any]) -> dict[str, Any]:
    return {name: quote[name] for name in ("reference", "option")}


def _price(page: Page, values: dict[str, Any], **fields: Any) -> Any:
    body = {"form_revision": page.revision, "release": page.release, "values": values, **fields}
    return page.client.post("/api/app/price", json=body, headers=ANA)


def _held(page: Page, quote: dict[str, Any]) -> Any:
    """All that the app's database holds of *quote*, for an app that keeps none of it."""
    return _ok(page.client.get(f"{address(quote)}/held", headers=ANA))


def _price_held(page: Page, held: dict[str, Any], **drawn: str) -> Any:
    body = {"form_revision": page.revision, "release": page.release, "held": held, **drawn}
    return page.client.post("/api/app/held/price", json=body, headers=ANA)


def _change(page: Page, quote: dict[str, Any], values: dict[str, Any], relation: str) -> Any:
    return page.create(source=_source(quote, relation), values=values, reference=None)


def test_an_mta_is_made_priced_saved_and_actioned_on_the_version_it_changes(page: Page) -> None:
    bound = _bound(page)

    made = _ok(_change(page, bound, changed(), "mta"))["quote"]
    assert (made["label"], made["stage"], made["relation"]) == (
        f"{bound['reference']}/2",
        "quote",
        "mta",
    )
    assert (made["bound_option"], made["current_option"]) == (1, 1)
    assert made["out_of_date"] is None

    # 1,600 for 1,000: the 800 it is now for a full term less the 500 it was, for the days left.
    priced = _ok(_price(page, changed(), entry=_entry(made)))
    premium = round(300 * LEFT, 2)
    assert priced["tables"]["pricing_output"][0]["premium"] == 800.0
    assert _charged(priced) == charging(premium=premium)
    # On the rates of its own day both are a tenth dearer.
    assert priced["charge"]["other"] == {
        "rates_basis": "Effective date",
        "total": round(330 * LEFT, 2),
        "why": None,
    }
    [changed_exposure] = priced["charge"]["changed"]
    assert (changed_exposure["column"], changed_exposure["before"]) == ("exposure", 1000.0)
    assert "haute_previous" not in priced["request"]
    assert priced["request"]["transaction_details"] == {
        "transaction_type": "mta",
        "effective_date": "2027-03-01",
        "rates_basis": "Inception",
        "rating_date": YEAR["inception_date"],
    }

    sent = {"shown": priced["tables"], "shown_charge": as_shown(priced)}
    saved = _ok(page.save(made, values=changed(), **sent))
    assert (saved["moved"], _charged(saved)) == (False, charging(premium=premium))
    # A save prices the rates chosen alone.
    assert saved["charge"]["other"] is None

    key = page.key()
    done = _ok(page.change(saved["quote"], "action", headers=JO, operation=key))
    assert _ok(page.change(saved["quote"], "action", headers=JO, operation=key)) == done
    assert (done["quote"]["stage"], done["quote"]["locked_by"]) == ("actioned", "jo@example.com")
    back = _ok(page.change(done["quote"], "undo", operation=page.key(), reason="Wrong date"))
    assert back["quote"]["stage"] == "quote"
    actions = [entry["action"] for entry in page.activity(made)["entries"]]
    assert actions == ["created", "saved", "actioned", "undone"]


def test_an_mta_at_its_own_days_rates_with_a_fee_and_an_amount_typed_over(page: Page) -> None:
    made = _ok(_change(page, _bound(page), changed(), "mta"))["quote"]
    typed = {"fee": "25", "premium_override": "200", "override_reason": "Agreed"}
    values = changed(rates_basis="Effective date", **typed)

    priced = _ok(_price(page, values, entry=_entry(made)))
    saved = _ok(page.save(made, values=values, shown=priced["tables"]))

    # The pipeline's fee of 20 is a new quote's.
    assert _charged(priced) == _charged(saved) == charging(premium=200.0, fee=25.0)
    assert priced["charge"]["premium"]["worked_out"] == round(330 * LEFT, 2)
    # What prices it says whose rates.
    assert priced["request"]["transaction_details"]["rating_date"] == "2027-03-01"
    assert saved["values"]["transaction_details"][0]["fee"] == "25"
    # The other rates are charged with the same typed amounts.
    assert priced["charge"]["other"]["total"] == 225.0
    assert priced["charge"]["reason"] == "Agreed"


def test_an_mta_that_changes_nothing_charges_nothing_whatever_a_project_prices_of_the_entry(
    tmp_path: Path,
) -> None:
    """The pipeline prices the surveys the project adds to ``transaction_details``, and each
    entry has its own of them: an MTA is priced on both versions with the MTA's, so what it
    charges is what it changes of the policy alone."""
    form = copy.deepcopy(FORM)
    entry = next(t for t in form["schema"]["tables"] if t["name"] == "transaction_details")
    entry["inputs"].append(column("surveys", "int"))
    form = FormSpec.model_validate(form).model_dump(mode="json", by_alias=True)
    priced_on = amounts_code("pl.col('exposure') / 2 + 100 * pl.col('surveys').fill_null(0)")
    release = written_release(tmp_path / "release", form, CODE, priced_on)
    with client_of(release, tmp_path / "store.sqlite") as client:
        page = Page(client)
        bound = _bound(page, {**VALUES, "transaction_details": [{"surveys": "3"}]})
        assert bound["details"]["insured"] == DETAILS["insured"]

        opened = _ok(_change(page, bound, changed("1000", surveys="3"), "mta"))
        made = opened["quote"]
        # It starts with none of the version's.
        assert "surveys" not in opened["values"]["transaction_details"][0]
        for surveys in ({}, {"surveys": "3"}, {"surveys": "5"}):
            priced = _ok(_price(page, changed("1000", **surveys), entry=_entry(made)))
            assert _charged(priced) == charging()
            assert (priced["charge"]["changed"], priced["charge"]["other"]["total"]) == ([], 0.0)

        values = changed(surveys="5")
        priced = _ok(_price(page, values, entry=_entry(made)))
        saved = _ok(page.save(made, values=values, shown=priced["tables"]))
        assert _charged(priced) == _charged(saved) == charging(premium=round(300 * LEFT, 2))
        assert [each["column"] for each in saved["charge"]["changed"]] == ["exposure"]
        [full_term] = saved["tables"]["transaction_details"]
        assert full_term["full_term_premium"] == 800.0 + 500.0
        assert saved["values"]["transaction_details"][0]["surveys"] == "5"


def test_a_save_says_the_price_moved_when_only_what_it_charges_did(page: Page) -> None:
    """As when the details before the change price otherwise than when the page asked."""
    made = _ok(_change(page, _bound(page), changed(), "mta"))["quote"]
    priced = _ok(_price(page, changed(), entry=_entry(made)))
    stale = {**as_shown(priced), "premium_charged": 1.0}

    saved = _ok(page.save(made, values=changed(), shown=priced["tables"], shown_charge=stale))

    assert saved["moved"] is True
    assert _charged(saved) == _charged(priced)


@pytest.mark.parametrize(("shown", "kept"), [(20_000_000.0, 20_000_000.01), (2000.0, 2000.000001)])
def test_a_charge_has_moved_by_as_little_as_it_can_be_shown_to(shown: float, kept: float) -> None:
    held = charge_of(kept)
    assert _charge_moved(held, charged_amounts(charge_of(shown)))
    assert not _charge_moved(held, charged_amounts(held))


def test_a_cancellation_refunds_what_is_unused_with_no_pipeline_and_no_price(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    bound = _bound(page)

    def fails(**_given: Any) -> Any:
        raise AssertionError("nothing prices a cancellation")

    monkeypatch.setattr(workbench_app, "score_graph", fails)
    typed = changed(cancellation_reason="Sold")
    opened = _ok(_change(page, bound, typed, "cancellation"))
    made, refund = opened["quote"], charging(premium=-round(500 * LEFT, 2))
    assert _charged(opened) == refund

    # Whatever its sheets send, but for its date, its reason and what it charges.
    ends = {"effective_date": "2027-04-01", "cancellation_reason": "Sold"}
    sent = {"transaction_details": [{**ends, "fee": "25", "refund_fees": True}]}
    priced = _ok(_price(page, sent, entry=_entry(made)))
    saved = _ok(page.save(made, values=sent, shown=None))

    assert priced["tables"] == {}
    assert priced["request"]["policy_details"]["exposure"] == 1000.0
    assert priced["request"]["transaction_details"]["transaction_type"] == "cancellation"
    # Its own fee of 25, and the policy's 20 back.
    later = charging(premium=-round(500 * 214 / 365, 2), fee=25.0 - 20.0)
    assert _charged(priced) == _charged(saved) == later
    assert saved["values"]["policy_details"][0]["exposure"] == "1000"
    assert (saved["quote"]["priced_release"], saved["moved"]) == (None, False)
    done = _ok(page.change(saved["quote"], "action", operation=page.key()))
    assert done["quote"]["stage"] == "actioned"
    back = _ok(page.change(done["quote"], "undo", operation=page.key(), reason="Kept"))
    assert back["quote"]["stage"] == "quote"


def _exporting(form: dict[str, Any], **target: Any) -> dict[str, Any]:
    """*form* whose one component is an Export of *target*'s cells and blocks."""
    slip = {
        **{"id": "w_slip", "name": "slip", "type": "export", "label": "Slip", "tables": []},
        **{"x": 0, "y": 0, "w": 160, "h": 40},
        "target": {
            **{"format": "excel_cells", "file_name": "Slip", "cells": [], "blocks": []},
            **target,
        },
    }
    form = copy.deepcopy(form)
    form["pages"][0]["sections"][0]["widgets"] = [slip]
    return form


def _exported(page: Page, quote: dict[str, Any]) -> Any:
    """The workbook of *quote*'s Export."""
    asked = {"component": component_id(page.client, "export"), "version": quote["version"]}
    answer = page.client.post(f"{address(quote)}/export", json=asked, headers=ANA)
    assert answer.status_code == 200, answer.text
    return load_workbook(BytesIO(answer.content))


def test_a_change_is_exported_with_each_row_of_its_policy_whatever_a_release_since_shows_of_it(
    tmp_path: Path,
) -> None:
    """All that is left on the sheets of one is an unticked box, which makes no row of a quote."""
    line, hired = {**column("line", "int"), "index": "numbered"}, column("hired", "bool")
    covers = _covering("fire", "theft")["schema"]["tables"][-1]

    def sold(*gear: dict[str, Any]) -> dict[str, Any]:
        many = {"name": "gear", "rows": "many", "inputs": [line, *gear]}
        return form_of(POLICY_COLUMNS, PREMIUM, many, covers)

    typed = {
        "gear": [{"item": "Winch"}, {"item": "Saw", "hired": True}],
        "covers": [{"cover": "fire"}, {"cover": "theft", "sum_insured": "5"}],
    }
    store = tmp_path / "store.sqlite"
    before = written_release(tmp_path / "before", sold(column("item"), hired), CODE, RATED)
    with client_of(before, store) as client:
        page = Page(client)
        bound = _bound(page, {**VALUES, **typed})

    at = {"sheet": "Slip", "header": "none"}
    blocks = [
        {**at, "table": "gear", "columns": ["line", "hired"], "cell": "A1"},
        {**at, "table": "covers", "columns": ["cover", "sum_insured"], "cell": "D1"},
    ]
    after = written_release(tmp_path / "after", _exporting(sold(hired), blocks=blocks), CODE, RATED)
    with client_of(after, store) as client:
        page, page.operations = Page(client), page.operations
        written = []
        for relation, own in (("mta", {}), ("cancellation", {"cancellation_reason": "Sold"})):
            made = _ok(_change(page, bound, changed(**own), relation))["quote"]
            opened = _ok(client.get(address(made), headers=ANA))["values"]
            quote = _ok(page.save(made, values=opened, shown=shown(500.0)))["quote"]
            written.append([*_exported(page, quote)["Slip"].values])

    held = [(1, False, None, "fire", None), (2, True, None, "theft", 5)]
    assert written == [held, held]


def test_a_price_and_a_saved_quote_say_each_row_they_hold_whatever_shows_or_came_of_it(
    tmp_path: Path,
) -> None:
    """The pipeline gives no item anything, and the release running now shows none of them: a page
    told so checks each as the server does, and finds a change it saved as it was worked out. The
    last holds only a note, which that release has no column for: it is kept, and never priced, so
    a price says nothing of it."""
    line = {**column("line", "int"), "index": "numbered"}
    safe = {**column("safe", "bool"), "validation": True}

    def sold(*items: dict[str, Any]) -> dict[str, Any]:
        gear = {"name": "gear", "rows": "many", "inputs": [line, *items], "outputs": [safe]}
        return form_of(POLICY_COLUMNS, PREMIUM, gear)

    noted = sold(column("item"), column("note"))
    typed = {**VALUES, "gear": [{"item": "Winch"}, {}, {"item": "Saw"}, {"note": "On hire"}]}
    store = tmp_path / "store.sqlite"
    with client_of(written_release(tmp_path / "before", noted, CODE, RATED), store) as client:
        page = Page(client)
        made = _ok(page.create(values=typed))["quote"]
        opened = _ok(client.get(address(made), headers=ANA))["values"]
        priced = _ok(_price(page, opened))
        saved = _ok(page.save(made, values=opened, shown=priced["tables"]))
        assert priced["rows_held"] == saved["rows_held"] == {"gear": [1, 3, 4]}
        # As a bound policy has passed every check, one that no pipeline has since.
        with sqlite3.connect(store) as raw:
            raw.execute("UPDATE gear SET safe = 1")
        final = _ok(page.change(saved["quote"], "final"))["quote"]
        bound = _ok(page.change(final, "bind", operation=page.key()))["quote"]

    large = {"table": "policy_details", "column": "exposure", "op": "above", "values": ["9000"]}
    since = on_sheets(
        FormSpec.model_validate(sold(column("item"))),
        ("policy_details", ["state", "exposure", "mileage"], None),
        ("gear", ["item"], large),
    ).model_dump(mode="json", by_alias=True)
    with client_of(written_release(tmp_path / "after", since, CODE, RATED), store) as client:
        page, page.operations = Page(client), page.operations
        answers = {}
        for relation, own in (("mta", {}), ("cancellation", {"cancellation_reason": "Sold"})):
            made = _ok(_change(page, bound, changed(**own), relation))["quote"]
            opened = _ok(client.get(address(made), headers=ANA))["values"]
            priced = _ok(_price(page, opened, entry=_entry(made)))
            saved = _ok(page.save(made, values=opened, shown=priced["tables"]))
            read = _ok(client.get(address(made), headers=ANA))
            assert "gear" not in priced["tables"]
            assert ("gear" in priced["request"]) == (relation == "cancellation")
            assert priced["rows_held"] == {"gear": [1, 3]}, relation
            assert saved["rows_held"] == read["rows_held"] == {"gear": [1, 3, 4]}, relation
            answers[relation] = saved
        refused = page.change(answers["mta"]["quote"], "action", operation=page.key())

    passed = [answers[relation]["quote"]["details"]["validation_passed"] for relation in answers]
    assert (passed, answers["mta"]["moved"]) == ([False, True], False)
    assert refused.status_code == 409 and "gear rows 1, 3, 4.safe does not pass" in refused.text


@pytest.mark.parametrize(("stored", "safe"), [("0", False), ("NULL", None)])
def test_a_quote_saved_before_its_rows_were_numbered_is_read_by_the_lines_they_are_on(
    tmp_path: Path, stored: str, safe: bool | None
) -> None:
    """Each is stored under what was typed for it, and a release since numbers the table. What was
    priced of a row, that the quote holds it, and an Export of it go by its line of the sheet, so a
    page shows and checks it beside what that line holds: here one that shows nothing, which the
    pipeline failed or gave nothing, below one kept for a note the release dropped."""
    passed = {**column("safe", "bool"), "validation": True}

    def sold(index: str, *items: dict[str, Any]) -> dict[str, Any]:
        inputs = [{**column("line"), "index": index}, column("item"), *items]
        gear = {"name": "gear", "rows": "many", "inputs": inputs, "outputs": [passed]}
        return form_of(POLICY_COLUMNS, PREMIUM, gear)

    typed = [
        {"line": "Hull", "item": "Winch"},
        {"line": "Leeds"},
        {"line": "2", "item": "Saw"},
        {"line": "Goole", "note": "On hire"},
    ]
    store = tmp_path / "store.sqlite"

    def passes(said: str, where: str = "") -> None:
        with sqlite3.connect(store) as raw:
            raw.execute(f"UPDATE gear SET safe = {said} {where}")

    noted = sold("typed", column("note"))
    before = written_release(tmp_path / "before", noted, CODE, RATED)
    with client_of(before, store) as client:
        page = Page(client)
        made = _ok(page.create(values={**VALUES, "gear": typed}))["quote"]
        opened = _ok(client.get(address(made), headers=ANA))["values"]
        saved = _ok(page.save(made, values=opened, shown=shown(500.0, fee=20.0)))["quote"]
        passes("1")
        final = _ok(page.change(saved, "final"))["quote"]
        bound = _ok(page.change(final, "bind", operation=page.key()))["quote"]
        passes(stored, "WHERE line = 'Leeds'")
        passes("NULL", "WHERE line = 'Goole'")

    block = {"sheet": "Slip", "header": "none", "table": "gear", "cell": "A1"}
    blocks = [{**block, "columns": ["line", "item", "safe"]}]
    slip = _exporting(sold("numbered"), blocks=blocks)
    with client_of(written_release(tmp_path / "after", slip, CODE, RATED), store) as client:
        read = _ok(client.get(address(bound), headers=ANA))
        workbook = _exported(Page(client), read["quote"])

    lines = [row.get("item", [*row]) for row in read["values"]["gear"]]
    assert lines == [[], "Saw", ["$kept"], "Winch", []]
    assert read["rows_held"] == {"gear": ["2", "3", "4", "5"]}
    # What was given nothing is in no priced table, nor on a line an Export writes.
    last = [] if safe is None else [safe]
    priced = [(row["line"], row["safe"]) for row in read["tables"]["gear"]]
    assert priced == [("2", True), ("4", True), *(("5", each) for each in last)]
    written = [("2", "Saw", True), ("4", "Winch", True), *(("5", None, each) for each in last)]
    assert [*workbook["Slip"].values] == written


def test_an_mta_of_a_policy_sold_before_a_value_was_allowed_has_no_row_of_it_to_pass(
    tmp_path: Path,
) -> None:
    """Its sheets show one, blank, which nobody typed in and no pipeline priced. Once something is
    typed in it the MTA holds it, and is actioned only where the pipeline passes it."""
    peril = {**column("peril"), "index": "values"}
    safe = {**column("safe", "bool"), "validation": True}

    def sold(*perils: str) -> dict[str, Any]:
        source = {"file": "perils.csv", "column": "peril"}
        given = {**peril, "options": [*perils], "options_source": source}
        inputs = [given, column("excess", "float")]
        covered = {"name": "perils", "rows": "many", "inputs": inputs, "outputs": [safe]}
        return form_of(POLICY_COLUMNS, PREMIUM, covered)

    store = tmp_path / "store.sqlite"

    def passes(peril: str) -> None:
        with sqlite3.connect(store) as raw:
            raw.execute("UPDATE perils SET safe = 1 WHERE peril = ?", (peril,))

    fire = {"perils": [{"peril": "Fire", "excess": "5"}]}
    with client_of(written_release(tmp_path / "a", sold("Fire"), CODE, RATED), store) as client:
        page = Page(client)
        made = _ok(page.create(values={**VALUES, **fire}))["quote"]
        opened = _ok(client.get(address(made), headers=ANA))["values"]
        saved = _ok(page.save(made, values=opened, shown=shown(500.0, fee=20.0)))["quote"]
        passes("Fire")
        final = _ok(page.change(saved, "final"))["quote"]
        bound = _ok(page.change(final, "bind", operation=page.key()))["quote"]

    since = written_release(tmp_path / "b", sold("Storm", "Fire"), CODE, RATED)
    with client_of(since, store) as client:
        page, page.operations = Page(client), page.operations
        made = _ok(_change(page, bound, changed(), "mta"))["quote"]
        opened = _ok(client.get(address(made), headers=ANA))["values"]
        storm, blank = (
            [{"peril": "Storm", **cell}, *opened["perils"]] for cell in ({"excess": "7"}, {})
        )
        answers = []
        for perils, held in ((storm, ["Storm", "Fire"]), (blank, ["Fire"])):
            values = {**opened, "perils": perils}
            made = _ok(page.save(made, values=values, shown=shown(800.0)))
            assert made["rows_held"] == {"perils": held}
            made = made["quote"]
            passes("Fire")
            answers.append(page.change(made, "action", operation=page.key()))

    refused, actioned = answers
    assert refused.status_code == 409 and "perils row Storm.safe does not pass" in refused.text
    assert _ok(actioned)["quote"]["stage"] == "actioned"


def test_a_cancellation_is_exported_with_what_it_refunds_and_no_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    written = [
        ("transaction_details", "cancellation_reason"),
        ("transaction_details", "full_term_premium"),
        ("transaction_details", "premium_charged"),
        ("transaction_details", "total_charged"),
    ]
    cells = [
        {
            **{"table": table, "column": name, "sheet": "Slip", "cell": f"B{row}"},
            **{"label_cell": "", "true_false": None},
        }
        for row, (table, name) in enumerate(written, 1)
    ]
    release = written_release(tmp_path / "slip", _exporting(FORM, cells=cells), CODE, RATED)
    with client_of(release, tmp_path / "slip.sqlite") as client:
        page = Page(client)
        bound = _bound(page)

        def fails(**_given: Any) -> Any:
            raise AssertionError("nothing prices a cancellation")

        monkeypatch.setattr(workbench_app, "score_graph", fails)
        typed = changed(cancellation_reason="Sold")
        made = _ok(_change(page, bound, typed, "cancellation"))["quote"]
        done = _ok(page.change(made, "action", operation=page.key()))["quote"]
        workbook = _exported(page, done)

    refund = -round(500 * LEFT, 2)
    assert [workbook["Slip"][f"B{row}"].value for row in range(1, 5)] == [
        "Sold",
        None,
        refund,
        refund,
    ]
    assert not list(workbook.custom_doc_props.props)


def _answering(monkeypatch: pytest.MonkeyPatch, instead: Callable[[dict[str, Any]], None]) -> None:
    """Every pricing asked of *instead* first, with the request it is of."""
    scored = workbench_app.score_graph

    def score(**given: Any) -> Any:
        [request] = given["input_df"].records
        instead(request)
        return scored(**given)

    monkeypatch.setattr(workbench_app, "score_graph", score)


def test_old_details_that_cannot_be_priced_say_why_and_the_mta_is_saved(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = _ok(_change(page, _bound(page), changed(), "mta"))["quote"]

    def no_old(request: dict[str, Any]) -> None:
        if request["policy_details"]["exposure"] == 1000.0:
            raise ValueError("no rate for 1,000")

    _answering(monkeypatch, no_old)
    priced = _ok(_price(page, changed(), entry=_entry(made)))

    assert priced["tables"]["pricing_output"][0]["premium"] == 800.0
    assert _charged(priced) == {**charging(), "premium": None, "total": None}
    premium = priced["charge"]["premium"]
    # As the page says of any pricing that failed: an incident, never the pipeline's words.
    assert "no rate" not in premium["why"] and "incident" in premium["why"].lower()
    assert priced["charge"]["other"]["total"] is None
    values = changed(premium_override="10", override_reason="Agreed")
    saved = _ok(page.save(made, values=values, shown=priced["tables"]))
    done = page.change(saved["quote"], "action", operation=page.key())
    assert _ok(done)["quote"]["stage"] == "actioned"


def test_an_mta_refused_memory_for_the_policy_it_changes_is_neither_priced_nor_saved(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As one refused it for itself is: its premium is no pipeline's to leave to be typed."""
    made = _ok(_change(page, _bound(page), changed(), "mta"))["quote"]
    asked: list[float] = []

    def no_memory(request: dict[str, Any]) -> None:
        asked.append(request["policy_details"]["exposure"])
        if asked[-1] == 1000.0:
            raise MemoryError("bad allocation")

    _answering(monkeypatch, no_memory)
    priced = _price(page, changed(), entry=_entry(made))
    saved = page.save(made, values=changed(), shown=shown(800.0))

    assert (priced.status_code, saved.status_code) == (507, 507)
    assert "memory" in priced.text
    assert asked == [1600.0, 1000.0] * 2
    held = _ok(page.client.get(address(made), headers=ANA))["quote"]
    assert held["version"] == made["version"]


def test_an_edit_of_an_mta_prices_what_it_edits_and_a_save_all_it_is_worked_out_from(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The policy it changes is shown priced once on each of the rates, however often the MTA is."""
    made = _ok(_change(page, _bound(page), changed(), "mta"))["quote"]
    asked: list[tuple[float, str]] = []

    def noted(request: dict[str, Any]) -> None:
        day = request["transaction_details"]["rating_date"]
        asked.append((request["policy_details"]["exposure"], day))

    _answering(monkeypatch, noted)
    inception, effective = YEAR["inception_date"], "2027-03-01"
    own = _ok(_price(page, changed("1600"), entry=_entry(made)))
    assert asked == [
        (1600.0, inception),
        (1000.0, inception),
        (1000.0, effective),
        (1600.0, effective),
    ]
    asked.clear()
    edited = _ok(_price(page, changed("2000"), entry=_entry(made)))
    assert asked == [(2000.0, inception), (2000.0, effective)]
    assert _charged(own) == charging(premium=round(300 * LEFT, 2))
    assert _charged(edited) == charging(premium=round(500 * LEFT, 2))
    # At the other rates it is priced itself, and all else is known.
    asked.clear()
    turned = changed("2000", rates_basis="Effective date")
    other = _ok(_price(page, turned, entry=_entry(made)))
    assert asked == [(2000.0, effective)]
    assert other["charge"]["other"]["total"] == _charged(edited)["total"]
    asked.clear()
    sent = {"shown": other["tables"], "shown_charge": as_shown(other)}
    saved = _ok(page.save(made, values=turned, **sent))
    assert (saved["moved"], asked) == (False, [(2000.0, effective), (1000.0, effective)])


@pytest.mark.parametrize("meanwhile", [False, True])
def test_an_mta_is_saved_with_what_it_charges_at_one_moment_whatever_was_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, meanwhile: bool
) -> None:
    """A rate the pipeline reads from outside its request moves while the MTA is open. The policy
    goes from 550 to 880 at it, and is never charged from the 500 shown before it moved: not by a
    save already begun either, where another page's pricing is shown *meanwhile*."""
    rates = tmp_path / "rates.csv"
    rates.write_text("by\n1.0\n", encoding="utf-8")
    amounts = (
        f"by = pl.read_csv({rates.as_posix()!r})['by'][0]\n"
        "df = policy_details_input.select("
        "full_term_premium=pl.col('exposure') / 2 * by, fee=pl.lit(20.0))"
    )
    release = written_release(tmp_path / "release", FORM, CODE, amounts)
    with client_of(release, tmp_path / "store.sqlite") as client:
        page = Page(client)
        made = _ok(_change(page, _bound(page), changed(), "mta"))["quote"]
        answers: list[dict[str, Any]] = []

        def show_and_move_the_rate() -> None:
            answers.append(_ok(_price(page, changed(), entry=_entry(made))))
            rates.write_text("by\n1.1\n", encoding="utf-8")

        read = workbench_app.entry_of

        def read_once_shown(*given: Any) -> Any:
            monkeypatch.setattr(workbench_app, "entry_of", read)
            show_and_move_the_rate()
            return read(*given)

        if meanwhile:
            monkeypatch.setattr(workbench_app, "entry_of", read_once_shown)
        else:
            show_and_move_the_rate()
        premium = round(300 * LEFT, 2)
        charge = {"premium_charged": premium, "fee_charged": 0.0, "total_charged": premium}
        sent = {"shown": shown(800.0), "shown_charge": charge}
        saved = _ok(page.save(made, values=changed(), **sent))
        [before] = answers
        assert as_shown(before) == charge

    assert _charged(before) == charging(premium=round(300 * LEFT, 2))
    assert (_charged(saved), saved["moved"]) == (charging(premium=round(330 * LEFT, 2)), True)


def test_a_pipeline_that_takes_nothing_of_the_entry_prices_once_for_both_rates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It cannot price by the day of either."""
    amounts = "full_term_premium=pl.col('exposure') / 2, fee=pl.lit(20.0)"
    release = written_release(
        tmp_path / "release", FORM, CODE, f"df = policy_details_input.select({amounts})"
    )
    with client_of(release, tmp_path / "store.sqlite") as client:
        page = Page(client)
        made = _ok(_change(page, _bound(page), changed(), "mta"))["quote"]
        asked: list[float] = []
        _answering(monkeypatch, lambda sent: asked.append(sent["policy_details"]["exposure"]))

        priced = _ok(_price(page, changed(), entry=_entry(made)))

    assert asked == [1600.0, 1000.0]
    assert _charged(priced) == charging(premium=round(300 * LEFT, 2))
    assert priced["charge"]["other"]["total"] == _charged(priced)["total"]


@pytest.mark.parametrize("before_another", [False, True])
def test_the_total_on_the_other_rates_is_what_choosing_them_charges_whatever_they_show(
    tmp_path: Path, before_another: bool
) -> None:
    """Sheets can show an input at one choice of an MTA's rates alone: one of the policy's stays on
    it at the other, and one of the MTA's own counts only where it shows."""
    at_inception = {"table": "transaction_details", "column": "rating_date", "op": "below"}
    at_its_day = {"table": "transaction_details", "column": "rates_basis", "op": "equals"}
    form = on_sheets(
        with_details(
            FormSpec.model_validate(
                form_of([*POLICY_COLUMNS, column("surveys", "float")], PREMIUM)
            ),
            column("loading", "float"),
        ),
        ("policy_details", ["state", "exposure", "mileage"], None),
        ("policy_details", ["surveys"], {**at_inception, "values": ["2027-01-01"]}),
        ("transaction_details", ["effective_date", "rates_basis", "rating_date"], None),
        ("transaction_details", ["loading"], {**at_its_day, "values": ["Effective date"]}),
    )
    rated = amounts_code(
        "pl.col('exposure') / 2 * (1 + pl.col('surveys').fill_null(0)) "
        "* (1 + pl.col('loading').fill_null(0))",
        fee="20.0",
    )
    release = written_release(
        tmp_path / "release", form.model_dump(mode="json", by_alias=True), CODE, rated
    )

    def sheets(exposure: str, **typed: str) -> dict[str, Any]:
        [policy] = (held := changed(exposure, loading="0.5", **typed))["policy_details"]
        return {**held, "policy_details": [{**policy, "surveys": "1"}]}

    with client_of(release, tmp_path / "store.sqlite") as client:
        page = Page(client)
        stands = _bound(page, {**VALUES, "policy_details": [{**POLICY, "surveys": "1"}]})
        if before_another:
            later = sheets("1200", effective_date="2027-06-01")
            made = _ok(_change(page, stands, later, "mta"))["quote"]
            kept = _ok(page.save(made, values=later, shown=shown(1200.0)))["quote"]
            stands = _ok(page.change(kept, "action", operation=page.key()))["quote"]
        made = _ok(_change(page, stands, sheets("1000"), "mta"))["quote"]
        inceptions, days = (
            _ok(_price(page, sheets("1600", rates_basis=rates), entry=_entry(made)))["charge"]
            for rates in ("Inception", "Effective date")
        )

    # 600 more for a full term, twice that with its surveys, and half as much again loaded.
    if not before_another:
        assert inceptions["total"] == round(600 * LEFT, 2)
        assert days["total"] == round(900 * LEFT, 2)
    assert days["total"] != inceptions["total"]
    for asked, chosen in ((inceptions, days), (days, inceptions)):
        assert asked["other"] == {
            "rates_basis": chosen["rates_basis"],
            "total": chosen["total"],
            "why": None,
        }


def test_the_other_rates_failing_or_hanging_leave_what_the_mta_charges(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = _ok(_change(page, _bound(page), changed(), "mta"))["quote"]
    let_go = threading.Event()

    def later(what: Callable[[], None]) -> Callable[[dict[str, Any]], None]:
        def asked(request: dict[str, Any]) -> None:
            if request["transaction_details"]["rating_date"] == "2027-03-01":
                what()

        return asked

    def missing() -> None:
        raise ValueError("no rates for 2027")

    def no_memory() -> None:
        raise MemoryError("bad allocation")

    with monkeypatch.context() as patched:
        _answering(patched, later(missing))
        failed = _ok(_price(page, changed(), entry=_entry(made)))
    with monkeypatch.context() as patched:
        _answering(patched, later(no_memory))
        refused = _ok(_price(page, changed(), entry=_entry(made)))
    with monkeypatch.context() as patched:
        patched.setattr(workbench_app, "PRICE_TIMEOUT_SECONDS", 5.0)
        _answering(patched, later(lambda: let_go.wait(60) and None))
        try:
            hung = _ok(_price(page, changed(), entry=_entry(made)))
        finally:
            let_go.set()

    for answer in (failed, refused, hung):
        assert _charged(answer) == charging(premium=round(300 * LEFT, 2))
        assert answer["charge"]["other"]["total"] is None
    assert "memory" in refused["charge"]["other"]["why"]
    assert hung["charge"]["other"]["why"] == "it took too long"
    assert "incident" in failed["charge"]["other"]["why"].lower()


@pytest.mark.parametrize("before_another", [False, True])
def test_an_mta_priced_itself_is_saved_though_time_runs_out_on_what_it_changes(
    before_another: bool, page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What it changes, the policy or an MTA dated after it, can be begun in time and end past it,
    and is then as what no time was left to begin: its premium is to be typed."""
    changes = _changed_in_june(page) if before_another else _bound(page)
    made = _ok(_change(page, changes, changed("2000"), "mta"))["quote"]
    let_go = threading.Event()

    def hanging(request: dict[str, Any]) -> None:
        day = request["transaction_details"]["effective_date"]
        exposure = request["policy_details"]["exposure"]
        if day == "2027-06-01" if before_another else exposure == 1000.0:
            let_go.wait(60)

    monkeypatch.setattr(workbench_app, "PRICE_TIMEOUT_SECONDS", 3.0)
    _answering(monkeypatch, hanging)
    typed = changed("2000", premium_override="10", override_reason="Agreed")
    try:
        priced = _ok(_price(page, changed("2000"), entry=_entry(made)))
        saved = _ok(page.save(made, values=typed, shown=priced["tables"]))
    finally:
        let_go.set()

    assert priced["tables"]["pricing_output"][0]["premium"] == 1000.0
    assert _charged(priced) == {**charging(), "premium": None, "total": None}
    charge = priced["charge"]
    assert (charge["premium"]["why"], charge["other"]["why"]) == ("it took too long",) * 2
    done = _ok(page.change(saved["quote"], "action", operation=page.key()))["quote"]
    assert (saved["charge"]["total"], done["stage"]) == (10.0, "actioned")


def test_a_quote_given_whole_is_priced_by_nothing_priced_before(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The impact report gives two apps one to compare what they charge, where one may have priced
    the policy minutes before and the other never."""
    made = _ok(_change(page, _bound(page), changed(), "mta"))["quote"]
    _ok(page.save(made, values=changed(), shown=shown(800.0)))
    asked: list[float] = []
    _answering(monkeypatch, lambda sent: asked.append(sent["policy_details"]["exposure"]))
    shown_first = _ok(_price(page, changed(), entry=_entry(made)))
    asked.clear()

    given = _ok(_price_held(page, _held(page, made)))

    assert asked == [1600.0, 1000.0]
    assert _charged(given) == _charged(shown_first)


def test_a_price_names_a_change_alone_and_never_two_versions(page: Page) -> None:
    bound = _bound(page)
    made = _ok(_change(page, bound, changed(), "mta"))["quote"]

    both = _price(page, changed(), entry=_entry(made), previous={"inputs": {}, "charges": []})
    new = _price(page, VALUES, entry=_entry(bound))
    gone = _price(page, VALUES, entry={"reference": bound["reference"], "option": 9})
    alone = _price(page, _identified(made))

    assert both.status_code == 422 and "or gives the version it changes" in both.text
    assert new.status_code == 422 and "changes no policy" in new.json()["detail"]["message"]
    assert gone.status_code == 404
    # A price of the sheets that say they change a policy, given no version, is no new quote's.
    assert alone.status_code == 422 and "haute_previous is not given" in alone.text


def _identified(quote: dict[str, Any]) -> dict[str, Any]:
    """The change's sheets with its identity."""
    named = {"quote_reference": quote["reference"], "quote_option": str(quote["option"])}
    sheets = changed(transaction_type="mta")
    return {**sheets, "quote_details": [{**sheets["quote_details"][0], **named}]}


def test_a_quote_is_given_whole_to_an_app_that_keeps_none_of_it(page: Page) -> None:
    bound = _bound(page)
    made = _ok(_change(page, bound, changed(), "mta"))["quote"]
    _ok(page.save(made, values=changed(), shown=shown(800.0)))

    held = _held(page, made)

    # Each row by its columns' names, a whole number a browser would round as its digits.
    policy = {"state": "NY", "exposure": 1000.0, "mileage": str(MILEAGE)}
    [row] = held["rows"]["policy_details"]
    assert row == {
        **{f"quote_{name}": part for name, part in _entry(made).items()},
        **policy,
        "exposure": 1600.0,
    }
    [was] = held["previous"]["inputs"]["policy_details"]
    assert was == {**{f"quote_{name}": part for name, part in _entry(bound).items()}, **policy}
    [term] = held["previous"]["charges"]
    assert term == {
        "option": 1,
        "from": YEAR["inception_date"],
        "full_term_before": None,
        "full_term_after": None,
        "premium_charged": 500.0,
        "fee_charged": 20.0,
    }
    # It charges what the app that keeps the quote says it does, the rates it is not at left out,
    # as nobody chooses there.
    given = _ok(_price_held(page, held))
    assert _charged(given) == charging(premium=round(300 * LEFT, 2))
    assert given["charge"]["other"] is None

    def of_a_version(**changes: Any) -> Any:
        return _price_held(page, {**held, "previous": {**held["previous"], **changes}})

    # None is worked out by a version that does not say what the policy was charged.
    refused = of_a_version(charges=None)
    assert refused.status_code == 422 and "charges" in refused.text
    # Nor is one opened that holds, in its rows or in that version's, what its column could not.
    inputs = {**held["previous"]["inputs"], "policy_details": [{**was, "mileage": "x"}]}
    rows = {**held["rows"], "policy_details": [{**row, "mileage": "x"}]}
    for unread in (of_a_version(inputs=inputs), _price_held(page, {**held, "rows": rows})):
        assert unread.status_code == 422, unread.text
        assert unread.json()["detail"]["error_code"] == "quote_not_opened"
        assert "policy_details.mileage is none that BIGINT holds" in unread.text

    # A quote that changes no policy has no version it changes.
    new = _held(page, bound)
    assert new["previous"] is None and new["rows"]["policy_details"] == [was]
    assert _charged(_ok(_price_held(page, new))) == charging(premium=500.0, fee=20.0)
    gone = page.client.get(f"{address({**bound, 'option': 9})}/held", headers=ANA)
    assert (gone.status_code, gone.json()["detail"]["error_code"]) == (404, "quote_not_found")
    other = _price_held(page, held, release="r0")
    assert other.status_code == 409 and "reload it to price on this one" in other.text


#: The exposure from 1 June, 1,600 of the 1,000 the policy was bound at.
JUNE = changed("1600", effective_date="2027-06-01")


#: What it charges: 300 more for the full term, 153 of the 365 days being left.
JUNES = round(300 * 153 / 365, 2)


def _table(answer: dict[str, Any]) -> list[tuple[Any, ...]]:
    """The term as an *answer* shows it, in the order of its dates: each entry, None for the MTA,
    its day, the full-term premium before it and after it, what the MTA charges from then and
    what the term is charged in all."""
    names = ("option", "from", "before", "after", "charged", "total")
    return [tuple(line[name] for name in names) for line in answer["charge"]["by_date"]]


def _changed_in_june(page: Page) -> dict[str, Any]:
    """The policy with its MTA from 1 June actioned."""
    made = _ok(_change(page, _bound(page), JUNE, "mta"))["quote"]
    made = _ok(page.save(made, values=JUNE, shown=shown(800.0)))["quote"]
    actioned: dict[str, Any] = _ok(page.change(made, "action", operation=page.key()))["quote"]
    return actioned


def test_an_mta_dated_before_another_is_priced_and_saved_on_every_version_of_the_policy(
    page: Page,
) -> None:
    first, march = _changed_in_june(page), changed("2000")
    # Made for the day the other is, its date is moved before it on its sheets.
    same_day = {**march, "transaction_details": JUNE["transaction_details"]}
    made = _ok(_change(page, first, same_day, "mta"))["quote"]
    quote = (1, YEAR["inception_date"], None, 500, 0, 500)
    more = round(200 * 153 / 365, 2)
    assert _table(_ok(_price(page, same_day, entry=_entry(made)))) == [
        quote,
        (2, "2027-06-01", 500, 800, 0, JUNES),
        (None, "2027-06-01", 800, 1000, more, more),
    ]

    priced = _ok(_price(page, march, entry=_entry(made)))

    # From June the policy holds 2,000 whichever came first, so what June charged goes back.
    own, back = round(500 * LEFT, 2), -JUNES
    assert _charged(priced) == charging(premium=round(own + back, 2))
    assert _table(priced) == [
        quote,
        (None, "2027-03-01", 500, 1000, own, own),
        (2, "2027-06-01", 1000, 1000, back, 0),
    ]
    # The rates it is not at move its own part, a tenth dearer, and not what goes back of June's.
    dearer = round(round(550 * LEFT, 2) + back, 2)
    assert priced["charge"]["other"]["total"] == dearer
    assert "haute_previous" not in priced["request"]
    sent = {"shown": priced["tables"], "shown_charge": as_shown(priced)}
    saved = _ok(page.save(made, values=march, **sent))
    assert (saved["moved"], _table(saved)) == (False, _table(priced))

    # An app that keeps neither is given every version, and charges the same of them.
    held = _held(page, made)
    versions = held["previous"]["versions"]
    said = [(each["option"], each["from"], each["overridden"]) for each in versions]
    assert said == [(1, YEAR["inception_date"], False), (2, "2027-06-01", False)]
    exposed = [each["inputs"]["policy_details"][0]["exposure"] for each in versions]
    assert exposed == [1000.0, 1600.0]
    assert _table(_ok(_price_held(page, held))) == _table(priced)
    without = {**held, "previous": {**held["previous"], "versions": []}}
    refused = _price_held(page, without)
    assert refused.status_code == 422 and "haute_previous.versions is not given" in refused.text


def test_an_mta_dated_before_more_than_there_is_time_to_price_has_its_premium_typed(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """So it is answered and not refused. Shown again it goes on from what is known by then, and a
    save, which prices all of it, runs out of time as before."""
    made = _ok(_change(page, _changed_in_june(page), changed("2000"), "mta"))["quote"]
    passed = 0.0
    asked: list[str] = []

    def slow(request: dict[str, Any]) -> None:
        nonlocal passed
        asked.append(day := request["transaction_details"]["effective_date"])
        # The one from June is priced on three policies, and there is time for two of them.
        passed += 25.0 if day == "2027-06-01" else 0.0

    clock = SimpleNamespace(monotonic=lambda: time.monotonic() + passed)
    monkeypatch.setattr(workbench_app, "time", clock)
    # So long after that one was made that what it was priced at is known no more.
    later = SimpleNamespace(monotonic=lambda: time.monotonic() + 601.0)
    monkeypatch.setattr(workbench_change, "time", later)
    _answering(monkeypatch, slow)
    priced = _ok(_price(page, changed("2000"), entry=_entry(made)))

    # What it holds is what the policy does with it on its own day, so it is priced for both.
    assert asked == ["2027-03-01"] * 2 + ["2027-06-01"] * 2
    assert priced["tables"]["pricing_output"][0]["premium"] == 1000.0
    assert _charged(priced) == {**charging(), "premium": None, "total": None}
    slow_one = f"{made['reference']}/2: it took too long"
    assert priced["charge"]["premium"]["why"] == slow_one
    assert priced["charge"]["other"]["why"] == "it took too long"
    asked.clear()
    again = _ok(_price(page, changed("2000"), entry=_entry(made)))
    # The MTA itself, whose answer is shown, what there was no time for, and the other rates.
    assert asked == ["2027-03-01", "2027-06-01"] + ["2027-03-01"] * 2
    assert _charged(again) == charging(premium=round(round(500 * LEFT, 2) - JUNES, 2))
    asked.clear()
    kept = _ok(page.save(made, values=changed("2000"), shown=again["tables"]))
    assert asked == ["2027-03-01"] * 2 + ["2027-06-01"] * 2
    assert (kept["charge"]["premium"]["why"], kept["charge"]["total"]) == (slow_one, None)
    values = changed("2000", premium_override="10", override_reason="Agreed")
    saved = _ok(page.save(kept["quote"], values=values, shown=priced["tables"]))
    done = _ok(page.change(saved["quote"], "action", operation=page.key()))["quote"]
    assert (saved["charge"]["total"], done["stage"]) == (10.0, "actioned")


def _covering(*covers: str) -> dict[str, Any]:
    """The form with a row for each of *covers*."""
    listed = {"options": list(covers), "options_source": {"file": "covers.csv", "column": "cover"}}
    cover = {**column("cover"), "index": "values", **listed}
    others = {"name": "covers", "rows": "many", "inputs": [cover, column("sum_insured", "int")]}
    return form_of(POLICY_COLUMNS, PREMIUM, others)


def test_removed_preset_refuses_an_mta_but_keeps_the_whole_policy_for_cancellation(
    tmp_path: Path,
) -> None:
    """By the app that keeps it, or by another given all of it, as the impact report gives
    staging production's: without the row it would read as taken off the policy."""
    held = [{"cover": "fire", "sum_insured": "1"}, {"cover": "theft", "sum_insured": "2"}]
    sheets = {**changed(), "covers": held}
    store = tmp_path / "store.sqlite"
    before = written_release(tmp_path / "before", _covering("fire", "theft"), CODE)
    with client_of(before, store) as client:
        page = Page(client)
        made = _ok(page.create(values={**VALUES, "covers": held}))["quote"]
        saved = page.save(made, values={**VALUES, "covers": held}, shown=shown(500.0, fee=20.0))
        final = _ok(page.change(_ok(saved)["quote"], "final"))["quote"]
        bound = _ok(page.change(final, "bind", operation=page.key()))["quote"]
        mta = _ok(_change(page, bound, sheets, "mta"))["quote"]
        priced = _ok(_price(page, sheets, entry=_entry(mta)))
        assert _charged(priced) == charging(premium=round(300 * LEFT, 2))
        held_by_the_app = _held(page, mta)
        cancel = changed(cancellation_reason="Sold")
        earlier = _ok(_change(page, bound, cancel, "cancellation"))
        snapshot = _held(page, earlier["quote"])

    block = {
        "table": "covers",
        "columns": ["cover", "sum_insured"],
        "cell": "A1",
        "sheet": "Slip",
        "header": "none",
    }
    after = written_release(tmp_path / "after", _exporting(_covering("fire"), blocks=[block]), CODE)
    with client_of(after, store) as client:
        page, sent = Page(client), page
        page.operations = sent.operations
        refused = [
            _price(page, sheets, entry=_entry(mta)),
            page.save(mta, values=sheets, shown=shown(800.0)),
            page.save(mta, values=sheets, shown=None),
            _price_held(page, held_by_the_app),
        ]
        for answer in refused:
            assert 400 <= answer.status_code < 500, answer.text
            assert "covers row 2 (theft), which the form no longer allows" in answer.text
        # Which the impact report counts as refused by the release, not failed.
        assert refused[-1].status_code == 422

        refund = charging(premium=-round(500 * LEFT, 2))
        assert _charged(earlier) == _charged(_ok(_price_held(page, snapshot))) == refund
        current = _ok(_change(page, bound, cancel, "cancellation"))
        for opened in (earlier, current):
            quote = opened["quote"]
            priced = _ok(_price(page, cancel, entry=_entry(quote)))
            saved = _ok(page.save(quote, values={**cancel, "covers": []}, shown=None))
            assert _charged(priced) == _charged(saved) == refund
            # The grid can only show fire. The persisted and exported policy still has both.
            assert [row["cover"] for row in priced["request"]["covers"]] == ["fire"]
            stored = _held(page, saved["quote"])["rows"]["covers"]
            assert [(row["cover"], row["sum_insured"]) for row in stored] == [
                ("fire", 1),
                ("theft", 2),
            ]
            reopened = _ok(client.get(address(saved["quote"]), headers=ANA))
            done = _ok(page.change(reopened["quote"], "action", operation=page.key()))["quote"]
            assert list(_exported(page, done)["Slip"].values) == [("fire", 1), ("theft", 2)]
            back = _ok(page.change(done, "undo", operation=page.key(), reason="Kept"))
            assert back["quote"]["stage"] == "quote"


def _insuring(index: str) -> dict[str, Any]:
    """The form with rows of items, each known by its *index*."""
    item = {**column("item"), "index": index}
    items = {"name": "items", "rows": "many", "inputs": [item, column("sum_insured", "int")]}
    return form_of(POLICY_COLUMNS, PREMIUM, items)


def test_a_row_a_release_leaves_nothing_of_is_named_as_its_quote_opens_and_stops_no_mta(
    tmp_path: Path,
) -> None:
    """All that was typed in it was its index, numbered since. Another app that is given all of the
    MTA, as the impact report gives staging production's, prices it too."""
    held = [{"item": "Hull", "sum_insured": "1"}, {"item": "Leeds"}]
    store = tmp_path / "store.sqlite"
    before = written_release(tmp_path / "before", _insuring("typed"), CODE)
    with client_of(before, store) as client:
        page = Page(client)
        values = {**VALUES, "items": held}
        made = _ok(page.create(values=values))["quote"]
        saved = _ok(page.save(made, values=values, shown=shown(500.0, fee=20.0)))
        assert (saved["dropped"], saved["unshown"]) == ([], [])
        final = _ok(page.change(saved["quote"], "final"))["quote"]
        bound = _ok(page.change(final, "bind", operation=page.key()))["quote"]

    after = written_release(tmp_path / "after", _insuring("numbered"), CODE)
    with client_of(after, store) as client:
        page, sent = Page(client), page
        page.operations = sent.operations
        opened = _ok(client.get(address(bound), headers=ANA))
        assert (opened["dropped"], opened["unshown"]) == ([], ["items row 2 (Leeds)"])
        assert opened["values"]["items"] == [{"sum_insured": "1"}, {}]

        sheets = {**changed(), "items": opened["values"]["items"]}
        mta = _ok(_change(page, bound, sheets, "mta"))["quote"]
        charge = charging(premium=round(300 * LEFT, 2))
        assert _charged(_ok(_price(page, sheets, entry=_entry(mta)))) == charge
        kept = _ok(page.save(mta, values=sheets, shown=shown(800.0)))
        assert (_charged(kept), kept["unshown"]) == (charge, [])
        assert _charged(_ok(_price_held(page, _held(page, mta)))) == charge


def test_an_mtas_import_reads_what_its_policy_holds_of_a_field_a_release_since_hides(
    tmp_path: Path,
) -> None:
    """The policy was sold with its state, which the release running now shows of a large exposure
    alone. The MTA is priced with it, so what it imports is looked up by it, where a quote with the
    same on its sheets holds none."""
    rates = tmp_path / "rates.sqlite"
    with sqlite3.connect(rates) as raw:
        raw.execute("CREATE TABLE driven (state TEXT, mileage INTEGER)")
        raw.execute("INSERT INTO driven VALUES ('NY', 12000)")
    reached = Source("rates", "sqlite", store_url(rates), "rates")
    path = tmp_path / "store.sqlite"
    with client_of(written_release(tmp_path / "sold", FORM, CODE, RATED), path) as client:
        page = Page(client)
        made = _ok(_change(page, _bound(page), changed(), "mta"))["quote"]

    large = {"table": "policy_details", "column": "exposure", "op": "above", "values": ["9000"]}
    form = on_sheets(
        FormSpec.model_validate(FORM),
        ("policy_details", ["exposure", "mileage"], None),
        ("policy_details", ["state"], large),
    ).model_dump(mode="json", by_alias=True)
    [sheet] = form["pages"][0]["sections"]
    sheet["height"] = 360
    sheet["widgets"].append(
        {
            "id": "w_in",
            "name": "find",
            "type": "import",
            **{"x": 0, "y": 240, "w": 160, "h": 40},
            "label": "Find",
            "source": {
                "format": "sql",
                "connection": "rates",
                "query": "SELECT mileage FROM driven WHERE state = :state",
                "parameters": [{"name": "state", "table": "policy_details", "column": "state"}],
            },
            "table": "policy_details",
            "mode": "replace",
            "column_names": [],
        }
    )
    since = written_release(tmp_path / "since", form, CODE, RATED)
    app = create_app(since, store=StoreLocation(TEST, store_url(path)), sources=lambda _n: reached)
    with TestClient(app) as client:
        page = Page(client)
        opened = _ok(client.get(address(made), headers=ANA))["values"]
        asked = {
            "form_revision": page.revision,
            "release": page.release,
            "component": component_id(client, "import"),
            "values": opened,
        }

        def run(**entry: Any) -> Any:
            return client.post("/api/app/import", json={**asked, **entry}, headers=ANA)

        sent = _ok(_price(page, opened, entry=_entry(made)))["request"]
        found = _ok(run(entry=_entry(made)))
        refused = run()

    assert "state" not in sent["policy_details"]
    assert found["rows"] == [{"mileage": "12000"}]
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        'Fill state first: Import "Find" reads it.',
    )


def test_a_change_out_of_date_is_neither_priced_nor_saved_and_says_so(page: Page) -> None:
    bound = _bound(page)
    first, second = (_ok(_change(page, bound, changed(), "mta"))["quote"] for _ in range(2))
    saved = _ok(page.save(second, values=changed(), shown=shown(800.0)))["quote"]
    _ok(page.change(saved, "action", operation=page.key()))

    refused = [
        _price(page, changed(), entry=_entry(first)),
        page.save(first, values=changed(), shown=shown(800.0)),
        page.change(first, "action", operation=page.key()),
    ]

    for answer in refused:
        assert answer.status_code == 409, answer.text
        assert answer.json()["detail"]["error_code"] == "quote_out_of_date"
        assert f"{saved['label']} was actioned since" in answer.json()["detail"]["message"]
    opened = _ok(page.client.get(address(first), headers=ANA))["quote"]
    assert opened["out_of_date"] == f"{saved['label']} was actioned since"


def test_an_mta_overtaken_while_it_is_priced_is_not_saved(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    bound = _bound(page)
    first, second = (_ok(_change(page, bound, changed(), "mta"))["quote"] for _ in range(2))
    rival = _ok(page.save(second, values=changed(), shown=shown(800.0)))["quote"]
    priced: list[float] = []

    def overtakes(request: dict[str, Any]) -> None:
        if not priced:
            _ok(page.change(rival, "action", operation=page.key()))
        priced.append(request["policy_details"]["exposure"])

    _answering(monkeypatch, overtakes)
    refused = page.save(first, values=changed(), shown=shown(800.0))

    # A save prices the MTA and the details it changes, on the rates chosen alone.
    assert priced == [1600.0, 1000.0]
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["error_code"] == "quote_out_of_date"
    opened = _ok(page.client.get(address(first), headers=ANA))
    assert opened["quote"]["version"] == first["version"]
    assert "total_charged" not in opened["values"]["transaction_details"][0]


@pytest.mark.parametrize(
    "source",
    [{"relation": "mta"}, {"relation": "renewal", "content_version": 1}],
)
def test_only_a_change_names_the_contents_it_is_made_of(page: Page, source: dict[str, Any]) -> None:
    bound = _bound(page)

    refused = page.create(source={**_entry(bound), **source}, values=changed())

    assert refused.status_code == 422, refused.text
