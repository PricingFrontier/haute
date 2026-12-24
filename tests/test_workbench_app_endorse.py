"""Endorsing a quote through the underwriter app's routes (specs/workbench, Endorse): the wording
changed at the price it was agreed at, after pricing it as it is stored and as it would be
endorsed; what the difference between the two warns of; and a warning confirmed with a reason.
What an endorsement changes and refuses is the book's (tests/test_quote_book_endorse.py)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import haute._workbench_app
from haute._project_context import current_project
from haute._quote_store import StoreLocation, store_url
from haute._workbench_amounts import TransactionType
from haute._workbench_app import create_app
from haute._workbench_app_endorse import WARNED_ROWS, Confirmations, price_warnings
from haute._workbench_form import FormSpec
from haute.errors import RequestRefusedError
from tests._project import use_project
from tests._workbench_helpers import form_table, tables_form
from tests._workbench_impact_apps import TEST, client_of, column, form_of, written_release
from tests.test_workbench_app_quotes import ANA, DETAILS, JO, Page, address

FORM = form_of(
    [column("state"), column("exposure", "float"), column("wording"), column("mileage", "int")],
    [
        column("premium", "float"),
        column("note"),
        {**column("insurable", "bool"), "validation": True},
        column("digits", "int"),
    ],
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
VALUES = {"quote_details": [{**DETAILS, **YEAR}], "policy_details": [POLICY]}
AUTUMN = "2027-09-01"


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


def _to_endorse(page: Page, quote: dict[str, Any], **typed: str) -> dict[str, Any]:
    """The sheets *quote* opens to endorse on, with *typed* in its policy."""
    values: dict[str, Any] = _ok(page.client.get(f"{address(quote)}/endorse", headers=ANA))[
        "values"
    ]
    values["policy_details"][0].update(typed)
    return values


def _endorse(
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
        "effective_date": AUTUMN,
        **fields,
    }
    return page.client.post(f"{address(quote)}/endorse", json=body, headers=headers)


def _opened(page: Page, quote: dict[str, Any]) -> dict[str, Any]:
    opened: dict[str, Any] = _ok(page.client.get(address(quote), headers=ANA))
    return opened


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


def test_a_wording_no_output_reads_is_endorsed_at_once(page: Page, pricings: list[int]) -> None:
    bound = _bound(page)
    before = _opened(page, bound)
    pricings.clear()

    key = page.key()
    values = _to_endorse(page, bound, wording="All risks but war")
    answer = _ok(_endorse(page, bound, values, JO, operation=key))

    assert answer["check"] is None and len(pricings) == 2
    opened = answer["opened"]
    assert opened == {**_opened(page, bound), "moved": False}
    assert opened["values"]["policy_details"] == [{**POLICY, "wording": "All risks but war"}]
    assert (opened["tables"], opened["quote"]["stage"]) == (before["tables"], "bound")
    assert (opened["quote"]["endorsed_from"], opened["quote"]["earliest"]) == (AUTUMN, AUTUMN)
    entry = page.activity(bound)["entries"][-1]
    assert (entry["action"], entry["actor"]) == ("endorsed", "jo@example.com")
    assert (entry["effective_date"], entry["reason"], entry["warnings"]) == (AUTUMN, None, [])
    assert entry["changes"] == [
        {
            "table": "policy_details",
            "row": None,
            "column": "wording",
            "before": "All risks",
            "after": "All risks but war",
            "added": None,
            "removed": None,
        }
    ]
    # Sent again after its answer was lost, it is answered with what it wrote.
    assert _ok(_endorse(page, bound, values, JO, operation=key)) == answer
    assert len(page.activity(bound)["entries"]) == 5 and len(pricings) == 2


def test_an_output_that_differs_is_warned_of_and_kept_as_agreed_once_confirmed(
    page: Page, pricings: list[int]
) -> None:
    bound = _bound(page)
    before = _opened(page, bound)
    values = _to_endorse(page, bound, exposure="1200", wording="All risks: referred")
    pricings.clear()

    warned = _ok(_endorse(page, bound, values))

    assert warned["opened"] is None
    assert [
        (one["table"], one["column"], one["rows"][0]["stored"], one["rows"][0]["endorsed"])
        for one in warned["check"]["warnings"]
    ] == [
        ("transaction_details", "full_term_premium", 500.0, 600.0),
        ("pricing_output", "premium", 500.0, 600.0),
        ("pricing_output", "note", None, " referred"),
    ]
    assert {one["kind"] for one in warned["check"]["warnings"]} == {"output"}
    assert _opened(page, bound) == before
    confirm = {"confirmed": warned["check"]["confirm"], "reason": "Agreed with the broker"}
    # What was warned of is what is confirmed: not another change, another day or no reason.
    other = _to_endorse(page, bound, exposure="1300", wording="All risks: referred")
    for sent, fields in (
        (other, confirm),
        (values, {**confirm, "effective_date": "2027-09-02"}),
        (values, {**confirm, "confirmed": confirm["confirmed"].replace("600", "501")}),
    ):
        refused = _endorse(page, bound, sent, **fields)
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["error_code"] == "endorsement_unconfirmed"
    assert _endorse(page, bound, values, confirmed=confirm["confirmed"]).status_code == 422
    assert _endorse(page, bound, values, reason="Why not").status_code == 422
    assert _opened(page, bound) == before

    pricings.clear()
    done = _ok(_endorse(page, bound, values, **confirm))["opened"]

    assert pricings == []
    assert done["tables"] == before["tables"]
    assert done["values"]["policy_details"][0]["exposure"] == "1200"
    entry = page.activity(bound)["entries"][-1]
    assert entry["reason"] == "Agreed with the broker"
    assert entry["warnings"] == warned["check"]["warnings"]


def test_a_validation_that_starts_to_fail_and_a_price_that_cannot_be_made_are_warned_of(
    page: Page,
) -> None:
    final = _final(page)

    values = _to_endorse(page, final, wording="With fireworks")
    [failing] = _ok(_endorse(page, final, values))["check"]["warnings"]
    assert (failing["kind"], failing["column"]) == ("validation", "insurable")
    assert failing["rows"] == [{"row": None, "stored": True, "endorsed": False}]

    values = _to_endorse(page, final, state="ZZ")
    check = _ok(_endorse(page, final, values))["check"]
    [unpriced] = check["warnings"]
    assert (unpriced["kind"], unpriced["which"]) == ("unpriced", "endorsed")
    assert unpriced["problem"]
    done = _endorse(page, final, values, confirmed=check["confirm"], reason="Moved to a new state")
    assert _ok(done)["opened"]["quote"]["stage"] == "final"
    # Stored so now, neither is priced, and it can still be endorsed.
    values = _to_endorse(page, final, wording="All risks but war")
    final = _opened(page, final)["quote"]
    warnings = _ok(_endorse(page, final, values))["check"]["warnings"]
    assert [one["which"] for one in warnings] == ["stored", "endorsed"]


def test_rates_moved_since_warn_of_nothing(page: Page, tmp_path: Path) -> None:
    bound = _bound(page)
    before = _opened(page, bound)
    release = written_release(tmp_path / "dearer", FORM, CODE.format(part=4))
    store = StoreLocation(TEST, store_url(tmp_path / "store.sqlite"))
    with TestClient(create_app(release, store=store)) as client:
        dearer = Page(client)
        dearer.operations = page.operations
        values = _to_endorse(dearer, bound, wording="All risks but war")
        # One drawn for the release before is reloaded first.
        assert _endorse(page, bound, values, release=dearer.release).status_code == 409

        done = _ok(_endorse(dearer, bound, values))

        assert done["check"] is None
        assert done["opened"]["tables"] == before["tables"]
        assert done["opened"]["quote"]["priced_release"] == page.release


def test_an_mta_is_endorsed_on_its_own_details_at_what_it_was_charged(page: Page) -> None:
    """Priced for the full term as it is stored and as it would be endorsed, not for what it
    changes, on the rates it was priced at, whichever day the endorsement is from."""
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
    assert _ok(page.client.get(f"{address(bound)}/endorse", headers=ANA))["leaves"] == [
        saved["label"]
    ]
    actioned = _ok(page.change(saved, "action", operation=page.key()))["quote"]
    before = _opened(page, actioned)
    assert before["charge"]["total"] == round(300 * 245 / 365, 2)

    values = _to_endorse(page, actioned, exposure="1700")
    check = _ok(_endorse(page, actioned, values))["check"]

    amount, premium = check["warnings"]
    assert (amount["table"], premium["table"]) == ("transaction_details", "pricing_output")
    for warned in (amount, premium):
        assert warned["rows"] == [{"row": None, "stored": 800.0, "endorsed": 850.0}]
    done = _endorse(page, actioned, values, confirmed=check["confirm"], reason="Agreed")
    opened = _ok(done)["opened"]
    assert (opened["charge"], opened["tables"]) == (before["charge"], before["tables"])
    [transaction] = opened["values"]["transaction_details"]
    assert transaction["rating_date"] == YEAR["inception_date"]
    # The version it changed takes no more endorsements.
    refused = page.client.get(f"{address(bound)}/endorse", headers=ANA)
    assert refused.status_code == 409
    assert "amend it rather than" in refused.json()["detail"]["message"]


def test_an_app_too_busy_to_price_warns_of_nothing_and_writes_nothing(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    bound = _bound(page)
    values = _to_endorse(page, bound, wording="All risks but war")

    def busy(*args: Any, **kwargs: Any) -> Any:
        raise RequestRefusedError("The app is busy", status_code=503)

    monkeypatch.setattr("haute._workbench_app.quote_request", busy)
    assert _endorse(page, bound, values).status_code == 503
    assert _opened(page, bound)["quote"]["version"] == bound["version"]


def test_a_quote_another_is_editing_is_not_endorsed(page: Page) -> None:
    bound = _bound(page)
    values = _to_endorse(page, bound, wording="All risks but war")
    session = {"session": "a-tab-of-jos"}
    _ok(page.client.post(f"{address(bound)}/edit", json=session, headers=JO))

    refused = _endorse(page, bound, values)

    assert refused.status_code == 409
    assert refused.json()["detail"]["error_code"] == "quote_being_edited"


# ── What differs ────────────────────────────────────────────────────────────


def _priced_form() -> FormSpec:
    return tables_form(
        [
            form_table("items", ("value", "float"), outputs=[("item_premium", "float")], many=True),
            form_table(
                "layers",
                outputs=[
                    ("layer_premium", "float"),
                    {"name": "placed", "type": "bool", "validation": True},
                ],
                many=True,
            ),
        ]
    )


def _layers(*premiums: float, placed: bool = True) -> list[dict[str, Any]]:
    return [
        {"row_number": at, "layer_premium": premium, "placed": placed}
        for at, premium in enumerate(premiums, 1)
    ]


def test_rows_are_compared_by_their_index_and_the_first_of_many_shown() -> None:
    form = _priced_form()
    stored = {"items": [{"row_number": 2, "item_premium": 1.0}], "layers": _layers(1.0, 2.0)}
    endorsed = {
        "items": [{"row_number": 2, "item_premium": 1.0 + 1e-12}],
        "layers": [*_layers(1.0, 3.0), *_layers(*[5.0] * 32, placed=False)[2:]],
    }

    premium, placed = price_warnings(form, "new", stored, endorsed, 1e-9)

    assert (premium["column"], len(premium["rows"]), premium["more"]) == (
        "layer_premium",
        WARNED_ROWS,
        31 - WARNED_ROWS,
    )
    assert premium["rows"][:2] == [
        {"row": "2", "stored": 2.0, "endorsed": 3.0},
        {"row": "3", "stored": None, "endorsed": 5.0},
    ]
    assert (placed["kind"], placed["rows"][0]["row"]) == ("validation", "3")
    # One failing already is no news, and a number a browser would round is sent as text.
    stored["layers"] = _layers(1.0, 2.0, placed=False)
    assert [one["column"] for one in price_warnings(form, "new", stored, endorsed, 1e-9)] == [
        "layer_premium"
    ]


def test_a_new_quotes_fee_is_compared_as_the_pipelines_and_an_mtas_as_nobodys() -> None:
    form = _priced_form()

    def warned(kind: TransactionType, fee: float) -> list[Any]:
        stored, endorsed = (
            {"transaction_details": {"full_term_premium": 100.0, "fee": each}}
            for each in (25.0, fee)
        )
        found = price_warnings(form, kind, stored, endorsed, 1e-9)
        return [(one["table"], one["column"], one["rows"]) for one in found]

    rows = [{"row": None, "stored": 25.0, "endorsed": 40.0}]
    assert warned("new", 40.0) == [("transaction_details", "fee", rows)]
    assert warned("new", 25.0) == warned("mta", 40.0) == []


def test_a_confirmation_is_of_one_endorsement_and_one_app() -> None:
    app, other = Confirmations(), Confirmations()
    warnings = [{"kind": "unpriced", "which": "stored", "problem": "It cost £5. Try again."}]
    asked = ["A-1", 1, 3, AUTUMN, [{"table": "policy", "after": "Café"}]]

    text = app.of(asked, warnings)

    assert app.warnings(asked, text) == warnings
    assert other.warnings(asked, text) is None
    assert app.warnings([*asked[:2], 4, *asked[3:]], text) is None
    for wrong in ("", ".", "é.[]", text[:-1], f"{text} "):
        assert app.warnings(asked, wrong) is None
