"""Amending a quote through the underwriter app's routes (specs/workbench, Amend): its details
changed, priced as they would be and as they are stored; what that asks about first; and the
answer sent back with a reason. What an amendment changes and refuses is the book's
(tests/test_quote_book_amend.py), and what it asks about tests/test_quote_amend_check.py's."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import haute._workbench_app
from haute._project_context import current_project
from haute._quote_store import StoreLocation, store_url
from haute._workbench_app import create_app
from haute.errors import RequestRefusedError
from tests._project import use_project
from tests._workbench_impact_apps import (
    TEST,
    amounts_code,
    client_of,
    column,
    form_of,
    written_release,
)
from tests.test_workbench_app_quotes import ANA, DETAILS, JO, Page, address

FORM = form_of(
    [column("state"), column("exposure", "float"), column("wording"), column("mileage", "int")],
    [
        column("premium", "float"),
        column("note"),
        {**column("insurable", "bool"), "validation": True},
        column("digits", "int"),
    ],
    {
        "name": "clauses",
        "rows": "many",
        "inputs": [{**column("clause"), "index": "typed"}, column("cover")],
    },
)
#: The note repeats the wording it is given after a colon; and a state of ZZ has no digits, so no
#: price.
CODE = (
    "df = policy_details_input.select("
    "premium=pl.col('exposure') / {part}, "
    "note=pl.col('wording').str.split(':').list.get(1, null_on_oob=True), "
    "insurable=~pl.col('wording').str.contains('fireworks'), "
    "digits=pl.when(pl.col('state') == 'ZZ').then(pl.col('state'))"
    ".otherwise(pl.lit('9007199254740993')).cast(pl.Int64))"
)
YEAR = {"inception_date": "2026-11-01", "expiry_date": "2027-10-31"}
MILEAGE = 9007199254740993
POLICY = {"state": "NY", "exposure": "1000", "wording": "All risks", "mileage": str(MILEAGE)}
CLAUSES = [{"clause": "A", "cover": "War"}, {"clause": "B", "cover": "Strikes"}]
VALUES = {
    "quote_details": [{**DETAILS, **YEAR}],
    "policy_details": [POLICY],
    "clauses": CLAUSES,
}


@pytest.fixture(autouse=True)
def _project(tmp_path: Path) -> Iterator[None]:
    original = current_project().root
    use_project(tmp_path)
    yield
    use_project(original)


@pytest.fixture
def page(tmp_path: Path) -> Iterator[Page]:
    release = written_release(tmp_path / "release", FORM, CODE.format(part=2))
    with client_of(release, tmp_path / "store.sqlite") as client:
        yield Page(client)


def _ok(answer: Any) -> Any:
    assert answer.status_code == 200, answer.text
    return answer.json()


def _shown(page: Page, values: dict[str, Any], **fields: Any) -> Any:
    body = {"form_revision": page.revision, "release": page.release, "values": values, **fields}
    return _ok(page.client.post("/api/app/price", json=body, headers=ANA))["tables"]


def _final(page: Page, values: dict[str, Any] = VALUES) -> dict[str, Any]:
    made = _ok(page.create(values=values))
    shown = _shown(page, made["values"])
    saved = _ok(page.save(made["quote"], values=values, shown=shown))["quote"]
    quote: dict[str, Any] = _ok(page.change(saved, "final"))["quote"]
    return quote


def _bound(page: Page) -> dict[str, Any]:
    quote: dict[str, Any] = _ok(page.change(_final(page), "bind", operation=page.key()))["quote"]
    return quote


def _to_amend(page: Page, quote: dict[str, Any], **typed: str) -> dict[str, Any]:
    """The sheets *quote* opens to amend on, with *typed* in its policy."""
    values: dict[str, Any] = _ok(page.client.get(f"{address(quote)}/amend", headers=ANA))["values"]
    values["policy_details"][0].update(typed)
    return values


def _amend(
    page: Page,
    quote: dict[str, Any],
    values: dict[str, Any],
    headers: dict[str, str] = ANA,
    **fields: Any,
) -> Any:
    body = {
        "operation": page.key(),
        "form_revision": page.revision,
        "release": page.release,
        "version": quote["version"],
        "values": values,
        **fields,
    }
    return page.client.post(f"{address(quote)}/amend", json=body, headers=headers)


def _opened(page: Page, quote: dict[str, Any]) -> dict[str, Any]:
    opened: dict[str, Any] = _ok(page.client.get(address(quote), headers=ANA))
    return opened


def _asked(page: Page, quote: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """What amending *quote* to *values* is asked about, nothing written."""
    before = _opened(page, quote)
    answer = _ok(_amend(page, quote, values))
    assert answer["opened"] is None and _opened(page, quote) == before
    check: dict[str, Any] = answer["check"]
    return check


def _answer(asked: dict[str, Any], way: str) -> dict[str, str]:
    return {"asked": asked["confirm"], "way": way, "reason": "Agreed with the broker"}


def _premium(before: str, after: str | None) -> dict[str, Any]:
    return {
        "table": "transaction_details",
        "row": None,
        "column": "full_term_premium",
        "before": before,
        "after": after,
        "added": None,
        "removed": None,
    }


@pytest.fixture
def pricings(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """One for each time the pipeline priced a quote."""
    counted: list[int] = []
    score = haute._workbench_app.score_graph

    def counting(**kwargs: Any) -> Any:
        counted.append(1)
        return score(**kwargs)

    monkeypatch.setattr(haute._workbench_app, "score_graph", counting)
    return counted


def test_a_wording_no_output_reads_is_amended_at_once(page: Page, pricings: list[int]) -> None:
    bound = _bound(page)
    before = _opened(page, bound)
    pricings.clear()

    key = page.key()
    values = _to_amend(page, bound, wording="All risks but war")
    del values["clauses"][0]
    answer = _ok(_amend(page, bound, values, JO, operation=key))

    assert answer["check"] is None and len(pricings) == 2
    opened = answer["opened"]
    assert opened == {**_opened(page, bound), "moved": False}
    assert opened["values"]["policy_details"] == [{**POLICY, "wording": "All risks but war"}]
    assert opened["values"]["clauses"] == CLAUSES[1:]
    assert (opened["tables"], opened["quote"]["stage"]) == (before["tables"], "bound")
    entry = page.activity(bound)["entries"][-1]
    assert (entry["action"], entry["actor"]) == ("amended", "jo@example.com")
    assert (entry["reason"], entry["kept"], entry["fails"], entry["problem"]) == (
        None,
        [],
        [],
        None,
    )
    assert entry["charge"]["total"] == 500.0
    of_wording = {"table": "policy_details", "row": None, "column": "wording"}
    of_clause = {"table": "clauses", "row": "A", "column": None}
    none = {"before": None, "after": None, "added": None, "removed": None}
    assert entry["changes"] == [
        {**none, **of_wording, "before": "All risks", "after": "All risks but war"},
        {**none, **of_clause, "removed": {"cover": "War"}},
    ]
    # Sent again after its answer was lost, it is answered with what it wrote.
    assert _ok(_amend(page, bound, values, JO, operation=key)) == answer
    assert len(page.activity(bound)["entries"]) == 5 and len(pricings) == 2


@pytest.mark.parametrize("final", [False, True], ids=["bound", "final"])
@pytest.mark.parametrize("way", ["change", "keep"])
def test_a_premium_the_changes_move_is_changed_or_kept_as_answered(
    page: Page, way: str, final: bool
) -> None:
    quote = _final(page) if final else _bound(page)
    before = _opened(page, quote)
    values = _to_amend(page, quote, exposure="1200", wording="All risks: referred")

    asked = _asked(page, quote, values)

    assert (asked["charges"], asked["fails"], asked["problem"]) == (
        [_premium("500", "600")],
        [],
        None,
    )
    assert asked["ways"] == ["change", "keep"]
    # An answer to something else is asked again, and one that is none is refused.
    other = _asked(page, quote, _to_amend(page, quote, exposure="1300"))
    again = _ok(_amend(page, quote, values, answer=_answer(other, way)))
    assert again == {"opened": None, "check": asked}
    for wrong in ({"way": "neither"}, {"reason": ""}, {"asked": None}):
        refused = _amend(page, quote, values, answer={**_answer(asked, way), **wrong})
        assert refused.status_code == 422
    assert _opened(page, quote) == before

    done = _ok(_amend(page, quote, values, answer=_answer(asked, way)))["opened"]

    assert done["quote"]["stage"] == quote["stage"]
    assert done["values"]["policy_details"][0]["exposure"] == "1200"
    entry = page.activity(quote)["entries"][-1]
    assert (entry["reason"], entry["fails"]) == ("Agreed with the broker", [])
    said = [each["column"] for each in entry["changes"]]
    if way == "keep":
        assert (done["tables"], done["charge"]) == (before["tables"], before["charge"])
        assert (said, entry["kept"]) == (["exposure", "wording"], asked["charges"])
    else:
        assert done["charge"]["premium"]["charged"] == 600.0
        [priced] = done["tables"]["pricing_output"]
        assert (priced["premium"], priced["note"]) == (600.0, " referred")
        assert said == ["exposure", "wording", "full_term_premium"]
        assert (entry["changes"][-1], entry["kept"]) == (asked["charges"][0], [])
    if final:
        # It is bound as amended.
        bound = _ok(page.change(done["quote"], "bind", operation=page.key()))["quote"]
        held = _opened(page, bound)
        assert (held["tables"], held["charge"]) == (done["tables"], done["charge"])
        assert held["values"]["policy_details"] == done["values"]["policy_details"]


def test_a_check_that_fails_and_a_price_that_cannot_be_made_are_asked_about(
    page: Page, pricings: list[int]
) -> None:
    bound = _bound(page)

    failing = _asked(page, bound, _to_amend(page, bound, wording="With fireworks"))
    assert (failing["charges"], failing["ways"]) == ([], ["change"])
    assert failing["fails"] == ["pricing_output.insurable does not pass"]

    values = _to_amend(page, bound, state="ZZ")
    pricings.clear()
    unpriced = _asked(page, bound, values)
    assert len(pricings) == 1  # No comparison can be made with the stored details.
    assert (unpriced["charges"], unpriced["fails"], unpriced["ways"]) == ([], [], ["keep"])
    assert unpriced["problem"]
    done = _ok(_amend(page, bound, values, answer=_answer(unpriced, "keep")))["opened"]
    assert (done["quote"]["stage"], done["charge"]["total"]) == ("bound", 500.0)
    assert page.activity(bound)["entries"][-1]["problem"]
    # Stored so now, it is priced again once it has a price, at what is charged.
    bound = done["quote"]
    values = _to_amend(page, bound, state="NY")
    assert _ok(_amend(page, bound, values))["opened"]["quote"]["priced_release"] == page.release


@pytest.mark.parametrize(
    ("typed", "why"),
    [
        (
            {"wording": "With fireworks"},
            "is final, and with these changes would not pass: pricing_output.insurable does not "
            "pass. Reopen it to make them.",
        ),
        (
            {"exposure": ""},
            "is final, and with these changes would not pass: "
            "transaction_details.Full-term premium needs a value. Reopen it to make them.",
        ),
        ({"state": "ZZ"}, "could not be priced with these changes: "),
    ],
    ids=["a validation fails", "no premium", "no price"],
)
def test_a_final_quote_is_not_amended_to_what_marking_it_final_refuses(
    page: Page, typed: dict[str, str], why: str, pricings: list[int]
) -> None:
    final = _final(page)
    before = _opened(page, final)

    pricings.clear()
    refused = _amend(page, final, _to_amend(page, final, **typed))
    if typed.get("state") == "ZZ":
        assert len(pricings) == 1

    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    assert detail["error_code"] == "quote_locked"
    assert detail["message"].startswith(f"{final['label']} {why}")
    assert _opened(page, final) == before


def test_rates_moved_since_are_no_change_of_the_details(page: Page, tmp_path: Path) -> None:
    bound = _bound(page)
    before = _opened(page, bound)
    quarter = amounts_code("pl.col('exposure') / 4")
    release = written_release(tmp_path / "dearer", FORM, CODE.format(part=4), quarter)
    store = StoreLocation(TEST, store_url(tmp_path / "store.sqlite"))
    with TestClient(create_app(release, store=store)) as client:
        dearer = Page(client)
        dearer.operations = page.operations
        values = _to_amend(dearer, bound, wording="All risks but war")
        # One drawn for the release before is reloaded first.
        assert _amend(page, bound, values, release=dearer.release).status_code == 409

        done = _ok(_amend(dearer, bound, values))

        assert done["check"] is None
        opened = done["opened"]
        assert (opened["tables"], opened["charge"]) == (before["tables"], before["charge"])
        assert opened["quote"]["priced_release"] == page.release

        # Changes that move it are priced on today's.
        values = _to_amend(dearer, opened["quote"], exposure="1200")
        asked = _asked(dearer, opened["quote"], values)
        assert asked["charges"] == [_premium("500", "300")]
        answer = _answer(asked, "change")
        changed = _ok(_amend(dearer, opened["quote"], values, answer=answer))["opened"]
        assert changed["quote"]["priced_release"] == dearer.release != page.release


def test_an_mta_takes_no_amendment_nor_does_the_version_it_changed(page: Page) -> None:
    bound = _bound(page)
    names = ("reference", "option", "content_version")
    source = {**{name: bound[name] for name in names}, "relation": "mta"}
    typed = {
        "quote_details": [{**DETAILS, **YEAR}],
        "transaction_details": [{"effective_date": "2027-03-01", "rates_basis": "Inception"}],
        "policy_details": [{**POLICY, "exposure": "1600"}],
    }
    made = _ok(page.create(source=source, values=typed, reference=None))["quote"]
    entry = {name: made[name] for name in ("reference", "option")}
    saved = _ok(page.save(made, values=typed, shown=_shown(page, typed, entry=entry)))["quote"]
    assert _ok(page.client.get(f"{address(bound)}/amend", headers=ANA))["leaves"] == [
        saved["label"]
    ]
    actioned = _ok(page.change(saved, "action", operation=page.key()))["quote"]

    for quote, why in ((actioned, "make another MTA"), (bound, "make an MTA of it")):
        refused = page.client.get(f"{address(quote)}/amend", headers=ANA)
        assert refused.status_code == 409
        detail = refused.json()["detail"]
        assert detail["error_code"] == "quote_locked"
        assert why in detail["message"]


def test_a_project_that_gives_no_days_changes_a_bound_quote_by_mta_alone(tmp_path: Path) -> None:
    form = {**FORM, "amend_days": 0}
    release = written_release(tmp_path / "release", form, CODE.format(part=2))
    with client_of(release, tmp_path / "store.sqlite") as client:
        page = Page(client)
        final = _final(page)
        assert _ok(client.get(f"{address(final)}/amend", headers=ANA))["leaves"] == []
        bound = _ok(page.change(final, "bind", operation=page.key()))["quote"]

        refused = client.get(f"{address(bound)}/amend", headers=ANA)

        assert refused.status_code == 409
        assert "is bound: make an MTA to change it" in refused.json()["detail"]["message"]


def test_an_app_too_busy_to_price_asks_nothing_and_writes_nothing(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    bound = _bound(page)
    values = _to_amend(page, bound, wording="All risks but war")

    def busy(*args: Any, **kwargs: Any) -> Any:
        raise RequestRefusedError("The app is busy", status_code=503)

    monkeypatch.setattr("haute._workbench_app.quote_request", busy)
    assert _amend(page, bound, values).status_code == 503
    assert _opened(page, bound)["quote"]["version"] == bound["version"]


def test_a_quote_another_is_editing_is_not_amended(page: Page) -> None:
    bound = _bound(page)
    values = _to_amend(page, bound, wording="All risks but war")
    session = {"session": "a-tab-of-jos"}
    _ok(page.client.post(f"{address(bound)}/edit", json=session, headers=JO))

    refused = _amend(page, bound, values)

    assert refused.status_code == 409
    assert refused.json()["detail"]["error_code"] == "quote_being_edited"
