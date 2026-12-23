"""An MTA and a cancellation through the underwriter app's routes (specs/workbench): made from
the version the policy stands at, priced on it by the server whichever of the price route and
a save asks, actioned and undone, and that version given to an app that does not keep it. The
rules themselves are the book's (tests/test_quote_book_changes.py)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from haute._project_context import current_project
from tests._project import use_project
from tests._workbench_impact_apps import client_of, column, form_of, written_release
from tests.test_workbench_app_quotes import ANA, DETAILS, JO, Page, address

FORM = form_of(
    [column("state"), column("exposure", "float"), column("mileage", "int")],
    [column("premium", "float"), column("annual_premium", "float")],
)
#: The annual premium half the exposure; a change charges what its own is more than the one
#: before it.
CODE = (
    "df = policy_details_input.join(previous_pricing_output_output, "
    "on=['quote_reference', 'quote_option'], how='left', validate='1:1').select("
    "premium=pl.col('exposure') / 2 - pl.col('annual_premium').fill_null(0), "
    "annual_premium=pl.col('exposure') / 2)"
)
#: The same for a release that prices no change.
NEW_ALONE = (
    "df = policy_details_input.select(premium=pl.col('exposure') / 2, "
    "annual_premium=pl.col('exposure') / 2)"
)
YEAR = {"inception_date": "2026-11-01", "expiry_date": "2027-10-31"}
#: A whole number past 2^53, which a browser would round.
MILEAGE = 9007199254740993
POLICY = {"state": "NY", "exposure": "1000", "mileage": str(MILEAGE)}
VALUES = {"quote_details": [{**DETAILS, **YEAR}], "policy_details": [POLICY]}


def shown(premium: float, annual: float) -> dict[str, Any]:
    return {"pricing_output": [{"premium": premium, "annual_premium": annual}]}


def _priced(answer: dict[str, Any]) -> tuple[float, float]:
    [row] = answer["tables"]["pricing_output"]
    return row["premium"], row["annual_premium"]


def changed(exposure: str = "1600", **details: Any) -> dict[str, Any]:
    """The policy's sheets with another exposure, from the middle of its year."""
    held = {**DETAILS, **YEAR, "effective_date": "2027-03-01", **details}
    return {"quote_details": [held], "policy_details": [{**POLICY, "exposure": exposure}]}


@pytest.fixture(autouse=True)
def _project(tmp_path: Path) -> Iterator[None]:
    original = current_project().root
    use_project(tmp_path)
    yield
    use_project(original)


@pytest.fixture
def page(tmp_path: Path) -> Iterator[Page]:
    release = written_release(tmp_path / "release", FORM, CODE)
    with client_of(release, tmp_path / "store.sqlite") as client:
        yield Page(client)


def _ok(answer: Any) -> Any:
    assert answer.status_code == 200, answer.text
    return answer.json()


def _bound(page: Page) -> dict[str, Any]:
    made = _ok(page.create(values=VALUES))["quote"]
    saved = _ok(page.save(made, values=VALUES, shown=shown(500.0, 500.0)))["quote"]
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


def _change(page: Page, quote: dict[str, Any], values: dict[str, Any], relation: str) -> Any:
    return page.create(source=_source(quote, relation), values=values, reference=None)


def test_an_mta_is_made_priced_saved_and_actioned_on_the_version_it_changes(page: Page) -> None:
    bound = _bound(page)
    assert _ok(page.client.get("/api/app/release", headers=ANA))["previous_version"] is True

    made = _ok(_change(page, bound, changed(), "mta"))["quote"]
    assert (made["label"], made["stage"], made["relation"]) == (
        f"{bound['reference']}/2",
        "quote",
        "mta",
    )
    assert (made["bound_option"], made["current_option"]) == (1, 1)
    assert (made["earliest"], made["out_of_date"]) == (YEAR["inception_date"], None)

    # 1,600 for 1,000: the new annual premium of 800 less the 500 charged for the old.
    priced = _ok(_price(page, changed(), entry=_entry(made)))
    assert _priced(priced) == (300.0, 800.0)
    assert "haute_previous" not in priced["request"]
    saved = _ok(page.save(made, values=changed(), shown=priced["tables"]))
    assert saved["moved"] is False
    assert _priced(saved) == (300.0, 800.0)

    key = page.key()
    done = _ok(page.change(saved["quote"], "action", headers=JO, operation=key))
    assert _ok(page.change(saved["quote"], "action", headers=JO, operation=key)) == done
    assert (done["quote"]["stage"], done["quote"]["locked_by"]) == ("actioned", "jo@example.com")
    back = _ok(page.change(done["quote"], "undo", operation=page.key(), reason="Wrong date"))
    assert back["quote"]["stage"] == "quote"
    actions = [entry["action"] for entry in page.activity(made)["entries"]]
    assert actions == ["created", "saved", "actioned", "undone"]


def test_a_cancellation_is_priced_as_a_save_of_it_would_keep_it(page: Page) -> None:
    """Whatever its sheets send, but for its date, its reason and its fee."""
    bound = _bound(page)
    typed = {"cancellation_reason": "Sold", "cancellation_fee": "25"}
    made = _ok(_change(page, bound, changed(**typed), "cancellation"))["quote"]
    sent = {"quote_details": [{"effective_date": "2027-04-01", "cancellation_reason": "Sold"}]}

    priced = _ok(_price(page, sent, entry=_entry(made)))
    saved = _ok(page.save(made, values=sent, shown=priced["tables"]))

    assert priced["request"]["policy_details"]["exposure"] == 1000.0
    assert priced["request"]["quote_details"]["transaction_type"] == "cancellation"
    assert _priced(priced) == (0.0, 500.0) and saved["moved"] is False
    assert saved["values"]["policy_details"][0]["exposure"] == "1000"


def test_a_price_names_a_change_alone_and_never_two_versions(page: Page) -> None:
    bound = _bound(page)
    made = _ok(_change(page, bound, changed(), "mta"))["quote"]
    previous = _ok(page.client.get(f"{address(made)}/previous", headers=ANA))

    both = _price(page, changed(), entry=_entry(made), previous=previous)
    new = _price(page, VALUES, entry=_entry(bound))
    gone = _price(page, VALUES, entry={"reference": bound["reference"], "option": 9})
    alone = _price(page, {**changed(transaction_type="mta"), **_identified(made)})

    assert both.status_code == 422
    assert new.status_code == 422 and "changes no policy" in new.json()["detail"]["message"]
    assert gone.status_code == 404
    # A price of the sheets that say they change a policy, given no version, is no new quote's.
    assert alone.status_code == 422 and "haute_previous is not given" in alone.text


def _identified(quote: dict[str, Any]) -> dict[str, Any]:
    """The change's sheets with its identity, as an app that does not keep it prices it."""
    named = {
        "quote_reference": quote["reference"],
        "quote_option": str(quote["option"]),
        "transaction_type": "mta",
    }
    return {"quote_details": [{**changed()["quote_details"][0], **named}]}


def test_the_version_a_change_is_made_of_is_answered_exactly_for_an_app_that_keeps_neither(
    page: Page,
) -> None:
    bound = _bound(page)
    made = _ok(_change(page, bound, changed(), "mta"))["quote"]

    previous = _ok(page.client.get(f"{address(made)}/previous", headers=ANA))

    assert previous["inputs"]["policy_details"] == {
        "state": "NY",
        "exposure": 1000.0,
        "mileage": MILEAGE,
    }
    assert previous["outputs"]["pricing_output"] == {"premium": 500.0, "annual_premium": 500.0}
    # Sent beside the values, the price is the one the app that keeps the quote gives.
    given = _price(page, {**changed(), **_identified(made)}, previous=previous)
    assert _priced(_ok(given)) == (300.0, 800.0)
    # From a release whose form held the exposure as text and the state as a number.
    held = {"state": 36, "exposure": "1000", "mileage": 7.0}
    other = {**previous, "inputs": {**previous["inputs"], "policy_details": held}}
    assert _ok(_price(page, {**changed(), **_identified(made)}, previous=other))
    unreadable = {**previous, "inputs": {**previous["inputs"], "policy_details": {"mileage": "x"}}}
    misfit = _price(page, {**changed(), **_identified(made)}, previous=unreadable)
    assert misfit.status_code == 422
    assert "haute_previous.inputs.policy_details.mileage" in misfit.text
    refused = page.client.get(f"{address(bound)}/previous", headers=ANA)
    assert refused.status_code == 422 and "changes no policy" in refused.text


def _covering(*covers: str) -> dict[str, Any]:
    """The form with a row for each of *covers*."""
    listed = {"options": list(covers), "options_source": {"file": "covers.csv", "column": "cover"}}
    cover = {**column("cover"), "index": "values", **listed}
    others = {"name": "covers", "rows": "many", "inputs": [cover, column("sum_insured", "int")]}
    return form_of(
        [column("state"), column("exposure", "float"), column("mileage", "int")],
        [column("premium", "float"), column("annual_premium", "float")],
        others,
    )


def test_a_change_of_a_version_holding_a_row_a_release_no_longer_allows_is_not_priced_on_it(
    tmp_path: Path,
) -> None:
    """By the app that keeps it, or by another given its version, as the impact report gives
    staging production's: without the row it would read as taken off the policy."""
    held = [{"cover": "fire", "sum_insured": "1"}, {"cover": "theft", "sum_insured": "2"}]
    sheets = {**changed(), "covers": held}
    store = tmp_path / "store.sqlite"
    before = written_release(tmp_path / "before", _covering("fire", "theft"), CODE)
    with client_of(before, store) as client:
        page = Page(client)
        made = _ok(page.create(values={**VALUES, "covers": held}))["quote"]
        saved = page.save(made, values={**VALUES, "covers": held}, shown=shown(500.0, 500.0))
        final = _ok(page.change(_ok(saved)["quote"], "final"))["quote"]
        bound = _ok(page.change(final, "bind", operation=page.key()))["quote"]
        mta = _ok(_change(page, bound, sheets, "mta"))["quote"]
        assert _priced(_ok(_price(page, sheets, entry=_entry(mta)))) == (300.0, 800.0)
        previous = _ok(client.get(f"{address(mta)}/previous", headers=ANA))

    after = written_release(tmp_path / "after", _covering("fire"), CODE)
    with client_of(after, store) as client:
        page, sent = Page(client), page
        page.operations = sent.operations
        refused = [
            _price(page, sheets, entry=_entry(mta)),
            page.save(mta, values=sheets, shown=shown(300.0, 800.0)),
            page.save(mta, values=sheets, shown=None),
            _price(page, {**sheets, **_identified(mta)}, previous=previous),
        ]
        for answer in refused:
            assert 400 <= answer.status_code < 500, answer.text
            assert "covers row 2 (theft), which the form no longer allows" in answer.text
        # Which the impact report counts as refused by the release, not failed.
        assert refused[-1].status_code == 422


def test_a_change_out_of_date_is_neither_priced_nor_saved_and_says_so(page: Page) -> None:
    bound = _bound(page)
    first, second = (_ok(_change(page, bound, changed(), "mta"))["quote"] for _ in range(2))
    saved = _ok(page.save(second, values=changed(), shown=shown(300.0, 800.0)))["quote"]
    _ok(page.change(saved, "action", operation=page.key()))

    refused = [
        _price(page, changed(), entry=_entry(first)),
        page.save(first, values=changed(), shown=shown(300.0, 800.0)),
        page.change(first, "action", operation=page.key()),
    ]

    for answer in refused:
        assert answer.status_code == 409, answer.text
        assert answer.json()["detail"]["error_code"] == "quote_out_of_date"
        assert f"{saved['label']} was actioned since" in answer.json()["detail"]["message"]
    opened = _ok(page.client.get(address(first), headers=ANA))["quote"]
    assert opened["out_of_date"] == f"{saved['label']} was actioned since"


@pytest.mark.parametrize(
    "source",
    [{"relation": "mta"}, {"relation": "renewal", "content_version": 1}],
)
def test_only_a_change_names_the_contents_it_is_made_of(page: Page, source: dict[str, Any]) -> None:
    bound = _bound(page)

    refused = page.create(source={**_entry(bound), **source}, values=changed())

    assert refused.status_code == 422, refused.text


def test_a_release_that_reads_no_previous_version_makes_no_change(tmp_path: Path) -> None:
    release = written_release(tmp_path / "plain", FORM, NEW_ALONE, previous_version=False)
    with client_of(release, tmp_path / "plain.sqlite") as client:
        page = Page(client)
        bound = _bound(page)
        said = _ok(client.get("/api/app/release", headers=ANA))
        refused = _change(page, bound, changed(), "mta")
        renewed = page.create(source={**_entry(bound), "relation": "renewal"}, values=VALUES)

    assert said["previous_version"] is False
    assert refused.status_code == 409
    assert "does not price changes to a policy" in refused.text
    assert renewed.status_code == 200, renewed.text
