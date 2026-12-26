"""Amending a quote through the underwriter app's routes (specs/workbench, Amend): the details
changed at the price it was agreed at, after pricing it as it is stored and as it would be
amended; what the difference between the two warns of; and a warning confirmed with a reason.
What an amendment changes and refuses is the book's (tests/test_quote_book_amend.py)."""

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
from haute._workbench_app_amend import (
    WARNED_ROWS,
    Confirmations,
    final_refusal,
    price_warnings,
)
from haute._workbench_form import FormSpec
from haute._workbench_transaction import TransactionType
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
    answer = _ok(_amend(page, bound, values, JO, operation=key))

    assert answer["check"] is None and len(pricings) == 2
    opened = answer["opened"]
    assert opened == {**_opened(page, bound), "moved": False}
    assert opened["values"]["policy_details"] == [{**POLICY, "wording": "All risks but war"}]
    assert (opened["tables"], opened["quote"]["stage"]) == (before["tables"], "bound")
    assert opened["quote"]["earliest"] == bound["earliest"]
    entry = page.activity(bound)["entries"][-1]
    assert (entry["action"], entry["actor"]) == ("amended", "jo@example.com")
    assert (entry["reason"], entry["warnings"]) == (None, [])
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
    assert _ok(_amend(page, bound, values, JO, operation=key)) == answer
    assert len(page.activity(bound)["entries"]) == 5 and len(pricings) == 2


def test_a_premium_that_differs_is_warned_of_alone_and_kept_as_agreed_once_confirmed(
    page: Page, pricings: list[int]
) -> None:
    bound = _bound(page)
    before = _opened(page, bound)
    values = _to_amend(page, bound, exposure="1200", wording="All risks: referred")
    pricings.clear()

    warned = _ok(_amend(page, bound, values))

    assert warned["opened"] is None
    assert [
        (one["table"], one["column"], one["rows"][0]["stored"], one["rows"][0]["amended"])
        for one in warned["check"]["warnings"]
    ] == [
        ("transaction_details", "full_term_premium", 500.0, 600.0),
    ]
    assert {one["kind"] for one in warned["check"]["warnings"]} == {"output"}
    assert _opened(page, bound) == before
    confirm = {"confirmed": warned["check"]["confirm"], "reason": "Agreed with the broker"}
    # What was warned of is what is confirmed: not another change, or no reason.
    other = _to_amend(page, bound, exposure="1300", wording="All risks: referred")
    for sent, fields in (
        (other, confirm),
        (values, {**confirm, "confirmed": confirm["confirmed"].replace("600", "501")}),
    ):
        refused = _amend(page, bound, sent, **fields)
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["error_code"] == "amendment_unconfirmed"
    assert _amend(page, bound, values, confirmed=confirm["confirmed"]).status_code == 422
    assert _amend(page, bound, values, reason="Why not").status_code == 422
    assert _opened(page, bound) == before

    pricings.clear()
    done = _ok(_amend(page, bound, values, **confirm))["opened"]

    assert pricings == []
    assert done["tables"] == before["tables"]
    assert done["values"]["policy_details"][0]["exposure"] == "1200"
    entry = page.activity(bound)["entries"][-1]
    assert entry["reason"] == "Agreed with the broker"
    assert entry["warnings"] == warned["check"]["warnings"]


def test_a_validation_that_starts_to_fail_and_a_price_that_cannot_be_made_are_warned_of(
    page: Page,
) -> None:
    bound = _bound(page)

    values = _to_amend(page, bound, wording="With fireworks")
    [failing] = _ok(_amend(page, bound, values))["check"]["warnings"]
    assert (failing["kind"], failing["column"]) == ("validation", "insurable")
    assert failing["rows"] == [{"row": None, "stored": True, "amended": False}]

    values = _to_amend(page, bound, state="ZZ")
    check = _ok(_amend(page, bound, values))["check"]
    [unpriced] = check["warnings"]
    assert (unpriced["kind"], unpriced["which"]) == ("unpriced", "amended")
    assert unpriced["problem"]
    done = _amend(page, bound, values, confirmed=check["confirm"], reason="Moved to a new state")
    assert _ok(done)["opened"]["quote"]["stage"] == "bound"
    # Stored so now, neither is priced, and it can still be amended.
    values = _to_amend(page, bound, wording="All risks but war")
    bound = _opened(page, bound)["quote"]
    warnings = _ok(_amend(page, bound, values))["check"]["warnings"]
    assert [one["which"] for one in warnings] == ["stored", "amended"]


def test_a_final_quote_keeps_its_premium_for_a_reason_and_is_bound_as_amended(page: Page) -> None:
    final = _final(page)
    before = _opened(page, final)
    values = _to_amend(page, final, exposure="1200")

    check = _ok(_amend(page, final, values))["check"]
    assert [(one["kind"], one["column"]) for one in check["warnings"]] == [
        ("output", "full_term_premium")
    ]
    confirm = {"confirmed": check["confirm"], "reason": "Agreed with the broker"}
    amended = _ok(_amend(page, final, values, **confirm))["opened"]

    assert (amended["quote"]["stage"], amended["quote"]["final_by"]) == ("final", final["final_by"])
    assert (amended["tables"], amended["charge"]) == (before["tables"], before["charge"])
    bound = _ok(page.change(amended["quote"], "bind", operation=page.key()))["quote"]
    held = _opened(page, bound)
    assert (held["quote"]["stage"], held["tables"]) == ("bound", before["tables"])
    assert held["values"]["policy_details"][0]["exposure"] == "1200"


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
        ({"state": "ZZ"}, "could not be priced to check these changes: "),
    ],
    ids=["a validation fails", "no premium", "no price"],
)
def test_a_final_quote_is_not_amended_to_what_marking_it_final_refuses(
    page: Page, typed: dict[str, str], why: str
) -> None:
    final = _final(page)
    before = _opened(page, final)

    refused = _amend(page, final, _to_amend(page, final, **typed))

    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    assert detail["error_code"] == "quote_locked"
    assert detail["message"].startswith(f"{final['label']} {why}")
    assert _opened(page, final) == before


def test_rates_moved_since_warn_of_nothing(page: Page, tmp_path: Path) -> None:
    bound = _bound(page)
    before = _opened(page, bound)
    release = written_release(tmp_path / "dearer", FORM, CODE.format(part=4))
    store = StoreLocation(TEST, store_url(tmp_path / "store.sqlite"))
    with TestClient(create_app(release, store=store)) as client:
        dearer = Page(client)
        dearer.operations = page.operations
        values = _to_amend(dearer, bound, wording="All risks but war")
        # One drawn for the release before is reloaded first.
        assert _amend(page, bound, values, release=dearer.release).status_code == 409

        done = _ok(_amend(dearer, bound, values))

        assert done["check"] is None
        assert done["opened"]["tables"] == before["tables"]
        assert done["opened"]["quote"]["priced_release"] == page.release


def test_an_mta_is_amended_on_its_own_details_at_what_it_was_charged(page: Page) -> None:
    """Priced for the full term as it is stored and as it would be amended, not for what it
    changes, on the rates it was priced at, whichever day the amendment is from."""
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
    before = _opened(page, actioned)
    assert before["charge"]["total"] == round(300 * 245 / 365, 2)

    values = _to_amend(page, actioned, exposure="1700")
    check = _ok(_amend(page, actioned, values))["check"]

    [warned] = check["warnings"]
    assert (warned["table"], warned["column"]) == ("transaction_details", "full_term_premium")
    assert warned["rows"] == [{"row": None, "stored": 800.0, "amended": 850.0}]
    done = _amend(page, actioned, values, confirmed=check["confirm"], reason="Agreed")
    opened = _ok(done)["opened"]
    assert (opened["charge"], opened["tables"]) == (before["charge"], before["tables"])
    [transaction] = opened["values"]["transaction_details"]
    assert transaction["rating_date"] == YEAR["inception_date"]
    # The version it changed takes no more amendments.
    refused = page.client.get(f"{address(bound)}/amend", headers=ANA)
    assert refused.status_code == 409
    assert "amend it rather than" in refused.json()["detail"]["message"]


def test_an_app_too_busy_to_price_warns_of_nothing_and_writes_nothing(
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


def test_a_validations_rows_are_compared_by_their_index_and_the_first_of_many_shown() -> None:
    form = _priced_form()
    stored = {"items": [{"row_number": 2, "item_premium": 1.0}], "layers": _layers(1.0, 2.0)}
    amended = {
        "items": [{"row_number": 2, "item_premium": 1.0 + 1e-12}],
        "layers": [*_layers(1.0, 3.0), *_layers(*[5.0] * 32, placed=False)[2:]],
    }

    # The layers' own premiums move too, and are not listed: the policy's premium says it.
    [placed] = price_warnings(form, "quote", stored, amended, 1e-9)

    assert (placed["kind"], placed["column"], len(placed["rows"]), placed["more"]) == (
        "validation",
        "placed",
        WARNED_ROWS,
        30 - WARNED_ROWS,
    )
    assert placed["rows"][0] == {"row": "3", "stored": None, "amended": False}
    listed = ", ".join(str(row) for row in range(3, 3 + WARNED_ROWS))
    assert final_refusal(form, "A-1/1", [placed]) == (
        f"A-1/1 is final, and with these changes would not pass: layers rows {listed}.placed "
        f"does not pass (and {30 - WARNED_ROWS} more). Reopen it to make them."
    )
    # One failing already is no news.
    stored["layers"] = _layers(1.0, 2.0, placed=False)
    assert price_warnings(form, "quote", stored, amended, 1e-9) == []


def test_a_new_quotes_fee_is_compared_as_the_pipelines_and_an_mtas_as_nobodys() -> None:
    form = _priced_form()

    def warned(kind: TransactionType, fee: float) -> list[Any]:
        stored, amended = (
            {"transaction_details": {"full_term_premium": 100.0, "fee": each}}
            for each in (25.0, fee)
        )
        found = price_warnings(form, kind, stored, amended, 1e-9)
        return [(one["table"], one["column"], one["rows"]) for one in found]

    rows = [{"row": None, "stored": 25.0, "amended": 40.0}]
    assert warned("quote", 40.0) == [("transaction_details", "fee", rows)]
    assert warned("quote", 25.0) == warned("mta", 40.0) == []


def test_a_confirmation_is_of_one_amendment_and_one_app() -> None:
    app, other = Confirmations(), Confirmations()
    warnings = [{"kind": "unpriced", "which": "stored", "problem": "It cost £5. Try again."}]
    asked = ["A-1", 1, 3, [{"table": "policy", "after": "Café"}]]

    text = app.of(asked, warnings)

    assert app.warnings(asked, text) == warnings
    assert other.warnings(asked, text) is None
    assert app.warnings([*asked[:2], 4, *asked[3:]], text) is None
    for wrong in ("", ".", "é.[]", text[:-1], f"{text} "):
        assert app.warnings(asked, wrong) is None
