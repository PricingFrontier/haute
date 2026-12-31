"""The underwriter app's quotes (specs/workbench): the routes that list, open, save and change
the quotes the app keeps in the form's own tables, a save priced again on the server, the
version every change names, operation keys that make a repeated write write once, the release
a page was drawn for, writes from other sites refused, the quotes closed while the store's
tables do not fit, and the app served on the analyst's machine as ``haute app serve`` serves
it, on the dev environment's store."""

from __future__ import annotations

import base64
import json
import sqlite3
import sys
import threading
from collections.abc import Iterator
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import quote as escaped

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from structlog.testing import capture_logs

from haute import _workbench_app, _workbench_app_quotes, _workbench_app_store
from haute._project_context import context_thread, current_project
from haute._quote_store import (
    QuoteBook,
    QuoteStoreEnvironmentError,
    StoreLocation,
    open_book,
    store_url,
)
from haute._quote_store._rows import cells, with_hidden_defaults
from haute._types import PipelineGraph
from haute._workbench_app import (
    EASY_AUTH_NAME,
    EASY_AUTH_PRINCIPAL,
    create_app,
    easy_auth_roles,
    hosted_store,
    read_release,
    write_release,
)
from haute._workbench_config import ENVIRONMENT_ENV, StoreEnvironment
from haute._workbench_form import QUOTE_DETAILS_NAME, FormSpec, with_own_tables
from haute._workbench_tables import input_tables
from haute.deploy._utils import shipped_graph
from tests._failure_assertions import incident_in
from tests._project import use_project
from tests._store_servers import Target
from tests._workbench_helpers import AMOUNTS, with_amounts
from tests.test_workbench_app import _graph
from tests.test_workbench_routes import POLICY, PRICING, form
from tests.test_workbench_routes import column as schema_column

#: The hosted environment the tests' releases declare, whose store a hosted app opens.
TEST = "test"
#: The environment ``haute app serve`` keeps its quotes in.
DEV = "dev"
ANA = {EASY_AUTH_NAME: "ana@example.com"}
JO = {EASY_AUTH_NAME: "jo@example.com"}
DETAILS = {"quote_name": "Fleet", "insured": "Acme", "inception_date": "2026-11-01"}
VALUES = {"policy_details": [{"state": "NY", "exposure": "1000"}], "quote_details": [DETAILS]}
#: The pipeline's answer for VALUES, as the page shows it.
PRICED = {"transaction_details": [AMOUNTS], "pricing_output": [{"premium": 500.0}]}
FORM = with_own_tables(FormSpec.model_validate(form(POLICY, PRICING))).model_dump(
    mode="json", by_alias=True
)


def _kept(reference: str = "Q-000001", option: int = 1) -> dict[str, Any]:
    """The pricing as the store keeps it for VALUES: the quote's identity on each row."""
    identity = {"quote_reference": reference, "quote_option": option}
    return {
        "transaction_details": [{**identity, **AMOUNTS}],
        "pricing_output": [{**identity, "premium": 500.0}],
    }


def _priced_graph(spec: dict[str, Any]) -> PipelineGraph:
    """The policy priced as `_graph` prices it, its Workbench Input reading the quote's
    details too, as every project's does: a request names the quote's reference and
    option."""
    graph = _graph()
    details = next(
        table
        for table in input_tables(FormSpec.model_validate(spec))
        if table.name == QUOTE_DETAILS_NAME
    )
    request = graph.nodes[0].data.config
    request["tables"] = [details.model_dump(mode="json"), *request["tables"]]
    return with_amounts(graph, "request", "policy_details_input")


def _write_release(
    directory: Path,
    spec: dict[str, Any] = FORM,
    edit_role: str | None = None,
    haute_version: str = "9.9.9",
    environments: tuple[StoreEnvironment, ...] = (StoreEnvironment(TEST, "sqlite"),),
) -> Path:
    directory.mkdir(exist_ok=True)
    manifest = {
        "haute_version": haute_version,
        "pipeline_name": "motor",
        "created_at": "2026-10-12T09:00:00+00:00",
        "created_by": "analyst",
        "input_node_ids": ["request"],
        "output_node_id": "response",
        "output_fields": None,
        "artifacts": {},
        "pruned_graph": shipped_graph(_priced_graph(spec)),
    }
    (directory / "deploy_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    write_release(
        directory,
        FormSpec.model_validate(spec),
        "azure-container-apps",
        edit_role,
        runtime=[],
        environments=environments,
    )
    return directory


def _prepared(path: Path, release_dir: Path) -> str:
    """The URL of a store at *path* holding the tables of *release_dir*'s form, made from the
    SQL Haute writes, as the people who own any environment's database make them."""
    store = Target("sqlite", store_url(path))
    store.make(read_release(release_dir)[1])
    return store.url


@pytest.fixture()
def release_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    original = current_project().root
    use_project(tmp_path)
    yield _write_release(tmp_path / "release")
    use_project(original)


@pytest.fixture()
def path(tmp_path: Path) -> Path:
    return tmp_path / "store.sqlite"


@pytest.fixture()
def url(path: Path, release_dir: Path) -> str:
    return _prepared(path, release_dir)


@pytest.fixture()
def client(release_dir: Path, url: str) -> Iterator[TestClient]:
    with TestClient(create_app(release_dir, store=StoreLocation(TEST, url))) as opened:
        yield opened


def sql(path: Path, query: str) -> list[tuple[Any, ...]]:
    with sqlite3.connect(path) as raw:
        return raw.execute(query).fetchall()


def address(quote: dict[str, Any]) -> str:
    """The quote's address under the app's routes, its reference escaped."""
    return f"/api/app/quotes/{escaped(quote['reference'], safe='')}/{quote['option']}"


class Page:
    """What the page knows: the sheets' revision and the release it was drawn for."""

    def __init__(self, client: TestClient) -> None:
        release = client.get("/api/app/release", headers=ANA).json()
        self.client = client
        self.revision = release["form_revision"]
        self.release = release["id"]
        self.operations = iter(range(10**6))
        # The references underwriters key, in turn.
        self.references = iter(range(1, 10**6))

    def key(self) -> str:
        return f"operation-{next(self.operations):06d}"

    def create(self, headers: dict[str, str] = ANA, **fields: Any) -> Any:
        """A new quote, made unpriced as the app makes one, keyed with the next reference
        unless it is an alternative or names its own."""
        source = fields.get("source")
        alternative = source is not None and source.get("relation") == "alternative"
        if "reference" not in fields and not alternative:
            fields["reference"] = f"Q-{next(self.references):06d}"
        body = {
            "operation": self.key(),
            "form_revision": self.revision,
            "release": self.release,
            "values": VALUES,
            **fields,
        }
        return self.client.post("/api/app/quotes", json=body, headers=headers)

    def body(self, quote: dict[str, Any], **fields: Any) -> dict[str, Any]:
        return {
            "operation": self.key(),
            "form_revision": self.revision,
            "release": self.release,
            "version": quote["version"],
            "values": VALUES,
            "shown": PRICED,
            **fields,
        }

    def price(self, values: dict[str, Any], headers: dict[str, str] = ANA) -> Any:
        """*values* priced through the app's route, as the page prices what is typed."""
        body = {"form_revision": self.revision, "release": self.release, "values": values}
        return self.client.post("/api/app/price", json=body, headers=headers)

    def save(self, quote: dict[str, Any], headers: dict[str, str] = ANA, **fields: Any) -> Any:
        return self.client.post(
            f"{address(quote)}/save", json=self.body(quote, **fields), headers=headers
        )

    def priced(self) -> dict[str, Any]:
        """A new quote of Ana's, saved priced."""
        saved = self.save(self.create().json()["quote"])
        assert saved.status_code == 200, saved.text
        quote: dict[str, Any] = saved.json()["quote"]
        return quote

    def change(
        self, quote: dict[str, Any], what: str, headers: dict[str, str] = ANA, **fields: Any
    ) -> Any:
        body = {"version": quote["version"], **fields}
        return self.client.post(f"{address(quote)}/{what}", json=body, headers=headers)

    def listed(self, query: str = "") -> list[dict[str, Any]]:
        """The entries the app keeps, as the impact report lists them."""
        answered = self.client.get(f"/api/app/quotes{query}", headers=ANA)
        assert answered.status_code == 200, answered.text
        quotes: list[dict[str, Any]] = answered.json()["quotes"]
        return quotes

    def activity(self, quote: dict[str, Any]) -> dict[str, Any]:
        answered: dict[str, Any] = self.client.get(f"{address(quote)}/activity", headers=ANA).json()
        return answered


@pytest.fixture()
def page(client: TestClient) -> Page:
    return Page(client)


# ── Saving and opening ────────────────────────────────────────────────────


def test_the_release_says_whether_the_quotes_are_open(
    client: TestClient, release_dir: Path
) -> None:
    assert client.get("/api/app/release", headers=ANA).json()["quotes"] == {
        "open": True,
        "error_code": None,
        "message": None,
        "differences": [],
    }
    with TestClient(create_app(release_dir)) as storeless:
        quotes = storeless.get("/api/app/release", headers=ANA).json()["quotes"]
        assert (quotes["open"], quotes["error_code"]) == (False, "quote_store_environment")
        refused = storeless.get("/api/app/quotes", headers=ANA)
        assert refused.status_code == 503
        assert refused.json()["detail"]["error_code"] == "quote_store_environment"
        assert ENVIRONMENT_ENV in refused.json()["detail"]["message"]


def test_a_priced_save_is_priced_again_on_the_server_and_kept_in_the_forms_tables(
    page: Page, path: Path
) -> None:
    # What the page sends of the details the app sets is overruled, its administration too.
    claimed = {
        "assignee": "jo",
        "stage": "final",
        "created_by": "mallory",
        "modified_date": "2020-01-01",
        "haute_version": "0.0.1",
    }
    change = {
        "transaction_type": "cancellation",
        "effective_date": "2026-12-01",
        "cancellation_reason": "Sold",
        "cancelled_from_inception": True,
        "rates_basis": "Effective date",
        "rating_date": "2020-01-01",
    }
    sent = {
        **VALUES,
        "quote_details": [{**DETAILS, **claimed}],
        "transaction_details": [change],
    }
    made = page.create(values=sent).json()["quote"]
    saved = page.save(made, values=sent)

    assert saved.status_code == 200, saved.text
    answered = saved.json()
    quote = answered["quote"]
    assert (quote["reference"], quote["option"], quote["label"]) == ("Q-000001", 1, "Q-000001/1")
    assert quote["details"]["quote_name"] == "Fleet"
    assert (quote["stage"], quote["assignee"], quote["version"]) == ("draft", "ana@example.com", 2)
    assert (quote["priced"], quote["priced_release"], quote["saved_by"]) == (
        True,
        page.release,
        "ana@example.com",
    )
    today = quote["saved_at"][:10]
    assert quote["details"] == {
        "quote_reference": "Q-000001",
        "quote_option": 1,
        "quote_name": "Fleet",
        "insured": "Acme",
        "inception_date": "2026-11-01",
        # An unticked box in a filled row is false, as the request priced it.
        "is_renewal": False,
        # A quote is new whatever the page says, and holds nothing saying when it changes one.
        "transaction_type": "quote",
        "stage": "draft",
        "assignee": "ana@example.com",
        "archived": False,
        "created_date": today,
        "created_by": "ana@example.com",
        "modified_date": today,
        "modified_by": "ana@example.com",
        "haute_version": "9.9.9",
        # The form asks nothing the saved quote lacks.
        "validation_passed": True,
    }
    # The values read back as cells, the app's details among them.
    assert answered["values"]["policy_details"] == [{"state": "NY", "exposure": "1000"}]
    assert answered["values"]["quote_details"][0]["stage"] == "draft"
    assert answered["tables"] == _kept()
    assert (answered["moved"], answered["dropped"]) == (False, [])
    # Priced under the quote's own identity, which the request names with its creation; the
    # rest of its administration is the store's alone, in no request.
    request = answered["request"]["quote_details"]
    assert (request["quote_reference"], request["quote_option"]) == ("Q-000001", 1)
    assert (request["created_date"], request["created_by"]) == (today, "ana@example.com")
    # What it is, and whose rates price it, its first day's; nothing of a change.
    assert answered["request"]["transaction_details"] == {
        "transaction_type": "quote",
        "rating_date": "2026-11-01",
    }
    assert not {"stage", "modified_date", "modified_by", "haute_version"} & request.keys()
    # Plain SQL over the store reads the quote as it was typed and priced.
    assert sql(
        path, "SELECT quote_reference, quote_option, state, exposure FROM policy_details"
    ) == [("Q-000001", 1, "NY", 1000.0)]
    assert sql(
        path,
        "SELECT d.insured, p.premium FROM quote_details d JOIN pricing_output p "
        "ON p.quote_reference = d.quote_reference AND p.quote_option = d.quote_option",
    ) == [("Acme", 500.0)]


def test_a_save_whose_prices_moved_on_the_server_keeps_the_servers_and_says_so(
    page: Page,
) -> None:
    made = page.create().json()["quote"]
    saved = page.save(made, shown={"pricing_output": [{"premium": 1.0}]}).json()

    assert saved["moved"] is True
    assert saved["tables"] == _kept()


def test_an_unpriced_save_keeps_no_prices(page: Page, path: Path) -> None:
    priced = page.priced()

    saved = page.save(priced, shown=None).json()

    assert (saved["quote"]["priced"], saved["tables"]) == (False, None)
    assert sql(path, "SELECT * FROM pricing_output") == []


def test_one_instant_stamps_a_save_its_request_and_its_rows(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = page.create().json()["quote"]
    # Read before pricing, a second before midnight UTC on a day long past: the store's own
    # clock, read again, would give today.
    instant = datetime(2026, 10, 12, 23, 59, 59, tzinfo=UTC)
    monkeypatch.setattr(QuoteBook, "now", lambda _book: instant)

    saved = page.save(made, headers=JO).json()

    assert saved["quote"]["saved_at"] == instant.isoformat()
    assert saved["quote"]["details"]["modified_date"] == "2026-10-12"
    assert saved["values"]["quote_details"][0]["modified_by"] == "jo@example.com"
    assert page.activity(made)["entries"][-1]["at"] == instant.isoformat()


def test_what_the_app_sets_decides_what_shows_and_is_no_typing(
    release_dir: Path, tmp_path: Path
) -> None:
    # The policy shows on quotes Ana made, by a condition on the detail the app sets, which
    # its own Collection shows. Each component has its name, as the editor names it, which
    # identifies it in the release (READ-24).
    spec = json.loads(json.dumps(FORM))
    spec["pages"][0]["sections"][0]["height"] = 240
    spec["pages"][0]["sections"][0]["widgets"] = [
        {
            "id": "w_made",
            "name": "made",
            "type": "collection",
            "x": 0,
            "y": 120,
            "w": 400,
            "h": 100,
            "fields": [{"table": "quote_details", "column": "created_by"}],
        },
        {
            "id": "w_policy",
            "name": "policy",
            "type": "collection",
            "x": 0,
            "y": 0,
            "w": 400,
            "h": 100,
            "fields": [
                {"table": "policy_details", "column": column} for column in ("state", "exposure")
            ],
            "show_when": {
                "match": "all",
                "conditions": [
                    {
                        "table": "quote_details",
                        "column": "created_by",
                        "op": "equals",
                        "values": ["ana@example.com"],
                    }
                ],
            },
        },
    ]
    shown = _write_release(tmp_path / "shown", spec)
    policy = {"policy_details": VALUES["policy_details"]}

    with TestClient(
        create_app(shown, store=StoreLocation(TEST, _prepared(tmp_path / "shown.sqlite", shown)))
    ) as client:
        page = Page(client)
        anas = page.create(values={}).json()["quote"]
        jos = page.create(headers=JO, values={}).json()["quote"]

        # Ana's quote shows the policy, so what she typed into it is saved.
        saved = page.save(anas, values=policy)
        assert saved.status_code == 200, saved.text
        # Jo's does not, whatever his page says of who made it: there is nothing to save.
        claimed = {**policy, "quote_details": [{"created_by": "ana@example.com"}]}
        refused = page.save(jos, headers=JO, values=claimed)
        assert refused.status_code == 422
        assert refused.json()["detail"] == "Type the quote first"


def _cover_form(
    *columns: dict[str, Any], fields: list[str], show_when: dict[str, Any]
) -> dict[str, Any]:
    """FORM with *columns* added to policy_details: its cover box on a Collection always
    shown, and its *fields* on another shown *show_when*."""
    spec = json.loads(json.dumps(FORM))
    policy = next(t for t in spec["schema"]["tables"] if t["name"] == "policy_details")
    policy["inputs"] += [{"name": "cover", "type": "bool"}, *columns]
    spec["pages"][0]["sections"][0]["height"] = 240
    spec["pages"][0]["sections"][0]["widgets"] = [
        {
            "id": "w_cover",
            "name": "cover",
            "type": "collection",
            "x": 0,
            "y": 0,
            "w": 400,
            "h": 100,
            "fields": [{"table": "policy_details", "column": "cover"}],
        },
        {
            "id": "w_limit",
            "name": "limit",
            "type": "collection",
            "x": 0,
            "y": 120,
            "w": 400,
            "h": 100,
            "fields": [{"table": "policy_details", "column": column} for column in fields],
            "show_when": show_when,
        },
    ]
    return spec


def _ticked(column: str) -> dict[str, Any]:
    """A condition holding while policy_details' *column* is ticked."""
    return {"table": "policy_details", "column": column, "op": "ticked"}


def test_a_cell_the_sheets_hide_opens_at_its_default_whatever_was_typed(
    release_dir: Path, tmp_path: Path
) -> None:
    # The limit shows once the cover is ticked, and a new quote starts it at its default.
    spec = _cover_form(
        {"name": "cover_limit", "type": "float", "default_value": "5000"},
        fields=["cover_limit"],
        show_when={"match": "all", "conditions": [_ticked("cover")]},
    )
    shown = _write_release(tmp_path / "shown", spec)
    store = tmp_path / "shown.sqlite"

    with TestClient(
        create_app(shown, store=StoreLocation(TEST, _prepared(store, shown)))
    ) as client:
        page = Page(client)

        def save(quote: dict[str, Any], typed: dict[str, Any]) -> dict[str, Any]:
            saved = page.save(quote, values={"policy_details": [typed]}, shown=None)
            assert saved.status_code == 200, saved.text
            answer: dict[str, Any] = saved.json()
            return answer

        made = page.create(values={"policy_details": [{"cover_limit": "5000"}]})
        assert made.status_code == 200, made.text
        quote = made.json()["quote"]
        # Made with the cover unticked, the limit was saved blank; it opens at its default,
        # so ticking the cover shows it.
        opened = client.get(address(quote), headers=ANA).json()
        assert opened["values"]["policy_details"] == [{"cover_limit": "5000"}]

        typed = save(quote, {"state": "NY", "cover": True, "cover_limit": "7500"})
        assert typed["values"]["policy_details"] == [
            {"state": "NY", "cover": True, "cover_limit": "7500"}
        ]
        # Unticked, what was typed is saved blank, and read back the limit is at its default.
        hidden = save(typed["quote"], {"state": "NY", "cover_limit": "7500"})
        assert sql(store, "SELECT cover_limit FROM policy_details") == [(None,)]
        assert hidden["values"]["policy_details"] == [{"state": "NY", "cover_limit": "5000"}]
        # A limit that shows and is cleared stays clear.
        cleared = save(hidden["quote"], {"state": "NY", "cover": True})
        assert cleared["values"]["policy_details"] == [{"state": "NY", "cover": True}]


def test_a_hidden_cell_opens_at_its_default_only_where_that_changes_nothing_shown() -> None:
    # The limits show while the cover or their own box is ticked, that box ticked by default;
    # a box saved unticked is held false.
    spec = FormSpec.model_validate(
        _cover_form(
            {"name": "own", "type": "bool", "default_value": True},
            {"name": "cover_limit", "type": "float", "default_value": "5000"},
            {"name": "unticked", "type": "bool", "default_value": True},
            fields=["own", "cover_limit", "unticked"],
            show_when={"match": "any", "conditions": [_ticked("cover"), _ticked("own")]},
        )
    )
    held = {"state": "NY", "cover": None, "own": None, "cover_limit": None, "unticked": False}

    rows = {"policy_details": [held]}
    values = with_hidden_defaults(spec, cells(spec, rows)[0], rows)

    # Their own box ticked would show the limits it was saved hidden with, so it stays as
    # saved; the limit opens at its default, and the box held unticked stays so.
    assert values["policy_details"] == [{"state": "NY", "cover_limit": "5000"}]


def test_a_saved_value_one_of_its_allowed_values_reopens_as_its_choice_writes_it(
    tmp_path: Path,
) -> None:
    """A Decimal chosen as ``1000.00`` is stored as 1000 and reopens as ``1000.00``, so the
    sheet shows it chosen rather than as no allowed value."""
    spec = json.loads(json.dumps(FORM))
    policy = next(t for t in spec["schema"]["tables"] if t["name"] == "policy_details")
    exposure = next(c for c in policy["inputs"] if c["name"] == "exposure")
    exposure.update(
        options=["1000.00", "2000.00"], options_source={"file": "bands.csv", "column": "band"}
    )
    release = _write_release(tmp_path / "banded", spec)
    url = _prepared(tmp_path / "banded.sqlite", release)
    with TestClient(create_app(release, store=StoreLocation(TEST, url))) as client:
        made = Page(client).create()
        assert made.status_code == 200, made.text
        opened = client.get(address(made.json()["quote"]), headers=ANA).json()

    assert opened["values"]["policy_details"] == [{"state": "NY", "exposure": "1000.00"}]


def test_a_detail_the_app_sets_sent_unreadable_is_overruled_not_read(page: Page) -> None:
    # An option no number, sent by a page, is the app's to set, never read.
    sent = {**VALUES, "quote_details": [{**DETAILS, "quote_option": "invalid"}]}

    made = page.create(values=sent)
    assert made.status_code == 200, made.text
    saved = page.save(made.json()["quote"], values=sent)

    assert saved.status_code == 200, saved.text
    assert (saved.json()["quote"]["option"], saved.json()["quote"]["label"]) == (1, "Q-000001/1")


def test_a_value_not_of_its_columns_type_refuses_the_whole_save_naming_each_cell(
    page: Page, path: Path
) -> None:
    quote = page.priced()
    misfit = {**VALUES, "policy_details": [{"state": "NY", "exposure": "lots"}]}

    for shown in (None, PRICED):
        refused = page.save(quote, values=misfit, shown=shown)
        assert refused.status_code == 422, refused.text
        detail = refused.json()["detail"]
        assert detail["error_code"] == "quote_values_invalid"
        assert detail["cells"] == [{"table": "policy_details", "row": None, "column": "exposure"}]
    assert sql(path, "SELECT exposure FROM policy_details") == [(1000.0,)]


def _reference_release(release_dir: Path, kind: str) -> Path:
    spec = json.loads(json.dumps(FORM))
    for table in spec["schema"]["tables"]:
        (table["inputs"] or table["outputs"])[0]["type"] = kind
    return _write_release(release_dir, spec)


def test_an_integer_reference_cannot_write_to_a_text_store(
    release_dir: Path, path: Path, url: str
) -> None:
    with TestClient(create_app(release_dir, store=StoreLocation(TEST, url))) as client:
        assert Page(client).create(reference="00123").status_code == 200
    release = _reference_release(release_dir, "int")
    with TestClient(create_app(release, store=StoreLocation(TEST, url))) as client:
        refused = Page(client).create(reference="123")
        assert refused.status_code == 503, refused.text
        assert refused.json()["detail"]["error_code"] == "quote_store_mismatch"
    assert sql(path, "SELECT quote_reference FROM quote_details") == [("00123",)]


@pytest.mark.parametrize(
    ("kind", "key", "bad", "stored"),
    [
        ("str", "001-Ab", ["Q/1"], "001-Ab"),
        ("int", "0", ["01", "+1", "1.0", "1e2", "12AB", "9223372036854775808"], 0),
        ("int", "9007199254740993", [], 2**53 + 1),
        ("int", "9223372036854775807", [], 2**63 - 1),
    ],
)
def test_reference_format_applies_to_new_keys_and_every_stored_table(
    release_dir: Path, path: Path, kind: str, key: str, bad: list[str], stored: str | int
) -> None:
    release = _reference_release(release_dir, kind)
    with TestClient(
        create_app(release, store=StoreLocation(TEST, _prepared(path, release)))
    ) as client:
        page = Page(client)
        for invalid in bad:
            refused = page.create(reference=invalid)
            assert refused.status_code == 422, refused.text
        assert page.listed() == []
        made = page.create(reference=key)
        assert made.status_code == 200, made.text
        quote = made.json()["quote"]
        assert quote["reference"] == key
        # The browser gets decimal text above its exact range. SQL still holds the integer.
        shown = key if isinstance(stored, int) and stored >= 2**53 else stored
        assert made.json()["request"]["quote_details"]["quote_reference"] == shown
        saved = page.save(quote)
        assert saved.status_code == 200, saved.text
        reopened = client.get(address(quote), headers=ANA).json()
        assert reopened["quote"]["reference"] == key
        assert reopened["tables"]["pricing_output"][0]["quote_reference"] == shown
        if kind == "int":
            assert client.get(f"/api/app/quotes/0{key}/1", headers=ANA).status_code == 422
        found = client.get(f"/api/app/policies?status=draft&search={key}/1", headers=ANA).json()
        assert [item["reference"] for item in found["policies"]] == [key]
        for name in (
            "quote_details",
            "transaction_details",
            "policy_details",
            "pricing_output",
            "haute_activity",
        ):
            assert sql(path, f"SELECT DISTINCT quote_reference FROM {name}") == [(stored,)]
        source = {"reference": key, "option": 1, "relation": "alternative"}
        assert page.create(source=source).json()["quote"]["label"] == f"{key}/2"
        assert sql(path, "SELECT source_reference FROM quote_details WHERE quote_option=2") == [
            (stored,)
        ]


def test_integer_references_page_in_numeric_order_without_rounding(
    release_dir: Path, path: Path
) -> None:
    release = _reference_release(release_dir, "int")
    with TestClient(
        create_app(release, store=StoreLocation(TEST, _prepared(path, release)))
    ) as client:
        page = Page(client)
        for key in ("10", "2", "9007199254740994", "9007199254740993"):
            assert page.create(reference=key).status_code == 200
        params = {"sort": "reference", "limit": "3", "status": "draft"}
        first = client.get("/api/app/policies", headers=ANA, params=params).json()
        assert [row["reference"] for row in first["policies"]] == ["2", "10", "9007199254740993"]
        params["cursor"] = first["next_cursor"]
        last = client.get("/api/app/policies", headers=ANA, params=params).json()
        assert [row["reference"] for row in last["policies"]] == ["9007199254740994"]
        assert last["next_cursor"] is None


def test_a_new_quote_is_made_under_the_reference_the_underwriter_keyed(page: Page) -> None:
    made = page.create(reference=" ABC-1 ")
    assert made.status_code == 200, made.text
    quote = made.json()["quote"]
    assert (quote["reference"], quote["label"], quote["version"]) == ("ABC-1", "ABC-1/1", 1)

    # A reference is taken as keyed, case included: another case is another quote.
    assert page.create(reference="abc-1").status_code == 200
    taken = page.create(reference="ABC-1")
    assert taken.status_code == 409
    assert taken.json()["detail"] == {
        "message": "ABC-1/1 already holds the reference ABC-1: open it, or create an "
        "alternative of it.",
        "error_code": "reference_taken",
        "reference": "ABC-1",
        "option": 1,
        "label": "ABC-1/1",
    }
    # An alternative takes its source's, and names none.
    source = {"reference": "ABC-1", "option": 1, "relation": "alternative"}
    assert page.create(source=source).json()["quote"]["label"] == "ABC-1/2"
    named = page.create(source=source, reference="ABC-9")
    assert named.status_code == 422
    assert "It takes the reference of the quote it is" in named.json()["detail"]["message"]


def test_a_reference_is_keyed_again_once_the_quote_that_had_it_is_archived(page: Page) -> None:
    quote = page.create(reference="ABC-1").json()["quote"]
    put_by = page.change(quote, "archive").json()["quote"]
    assert (put_by["archived"], put_by["taken_by"]) == (True, None)

    again = page.create(reference="ABC-1")

    assert again.status_code == 200, again.text
    assert again.json()["quote"]["label"] == "ABC-1/2"
    opened = page.client.get(address(put_by), headers=ANA).json()["quote"]
    assert opened["taken_by"] == 2
    refused = page.change(put_by, "restore")
    assert refused.status_code == 409
    assert refused.json()["detail"]["error_code"] == "quote_locked"
    assert "ABC-1 is now used by ABC-1/2" in refused.json()["detail"]["message"]
    assert page.create(reference="ABC-1").json()["detail"]["label"] == "ABC-1/2"


@pytest.mark.parametrize(
    ("reference", "message"),
    [
        (None, "Key the quote's reference"),
        ("ABC/1", "holds no /"),
        ("A" * 41, "at most 40 characters"),
        ("..", "more than . or .."),
    ],
)
def test_a_new_quote_without_a_reference_that_fits_is_refused(
    page: Page, reference: Any, message: str
) -> None:
    refused = page.create(reference=reference)

    assert refused.status_code == 422
    assert message in refused.json()["detail"]["message"]
    assert page.listed() == []


def test_a_quote_whose_reference_an_address_escapes_opens_and_saves(page: Page) -> None:
    made = page.create(reference="Fleet #7?").json()["quote"]

    opened = page.client.get(address(made), headers=ANA)
    saved = page.save(made)

    assert opened.status_code == 200, opened.text
    assert opened.json()["quote"]["label"] == "Fleet #7?/1"
    assert saved.status_code == 200, saved.text


def test_a_new_quote_leaving_a_required_detail_empty_is_made_and_saved(
    release_dir: Path, tmp_path: Path
) -> None:
    # Required marks what Mark final needs: a creation and a save take a quote without it.
    spec = json.loads(json.dumps(FORM))
    for column in spec["schema"]["tables"][0]["inputs"]:
        if column["name"] == "insured":
            column["required"] = True
    required = _write_release(tmp_path / "required", spec)

    with TestClient(
        create_app(
            required, store=StoreLocation(TEST, _prepared(tmp_path / "required.sqlite", required))
        )
    ) as client:
        page = Page(client)
        blank = {**VALUES, "quote_details": [{**DETAILS, "insured": "   "}]}
        made = page.create(values=blank)
        assert made.status_code == 200, made.text
        quote = made.json()["quote"]
        assert page.save(quote, values=blank).status_code == 200
        not_ready = page.change({**quote, "version": 2}, "final")
        assert not_ready.status_code == 409
        assert not_ready.json()["detail"]["failing"] == ["quote_details.insured needs a value"]


def test_a_quote_is_made_untyped_as_a_draft_and_an_empty_save_is_refused(page: Page) -> None:
    draft = page.create().json()
    # Made when the underwriter asks for it, holding nothing typed yet, with its identity.
    untyped = page.create(values={})

    assert (draft["quote"]["stage"], draft["tables"]) == ("draft", None)
    assert untyped.status_code == 200, untyped.text
    made = untyped.json()["quote"]
    assert (made["label"], made["stage"]) == ("Q-000002/1", "draft")
    # The details the app sets are not typing, whatever the page sends of them, and nor is a
    # name, which the quote keeps as it was made.
    for values in (
        {},
        {"quote_details": [{"quote_reference": "Q-9", "stage": "final"}]},
        {"quote_details": [{"quote_name": "Fleet"}]},
    ):
        refused = page.save(made, shown=None, values=values)
        assert refused.status_code == 422
        assert refused.json()["detail"] == "Type the quote first"


def test_a_quote_name_past_its_length_is_refused_naming_the_limit(page: Page) -> None:
    named = {**VALUES, "quote_details": [{**DETAILS, "quote_name": "x" * 240}]}

    refused = page.create(values=named)

    assert refused.status_code == 422
    assert "at most 200 characters" in refused.json()["detail"]["message"]


def test_a_save_keeps_the_name_the_quote_was_made_with_whatever_the_page_sends(
    page: Page,
) -> None:
    quote = page.create().json()["quote"]

    for name in ("Fleet renewal", "x" * 240, None):
        details = {**DETAILS, "quote_name": name}
        sent = {**VALUES, "quote_details": [{k: v for k, v in details.items() if v is not None}]}
        saved = page.save(quote, values=sent, shown=None)
        assert saved.status_code == 200, saved.text
        quote = saved.json()["quote"]
        assert quote["details"]["quote_name"] == "Fleet"
    opened = page.client.get(address(quote), headers=ANA).json()
    assert opened["values"]["quote_details"][0]["quote_name"] == "Fleet"


def test_a_write_from_a_page_of_another_release_is_refused(page: Page) -> None:
    quote = page.create().json()["quote"]
    for fields in ({"release": "another"}, {"form_revision": "0" * 64}):
        for refused in (page.create(**fields), page.save(quote, **fields)):
            assert refused.status_code == 409
            assert "reload it" in refused.json()["detail"]
    assert len(page.listed()) == 1


def test_a_quote_opens_with_what_it_holds(page: Page) -> None:
    quote = page.priced()

    opened = page.client.get(address(quote), headers=ANA).json()

    assert opened["quote"] == quote
    assert opened["values"]["policy_details"] == [{"state": "NY", "exposure": "1000"}]
    assert (opened["tables"], opened["dropped"], opened["moved"]) == (_kept(), [], False)
    assert opened["request"]["policy_details"] == {"state": "NY", "exposure": 1000.0}
    missing = page.client.get("/api/app/quotes/nope/1", headers=ANA)
    assert missing.status_code == 404
    assert missing.json()["detail"]["error_code"] == "quote_not_found"


def test_text_over_many_lines_and_many_characters_is_stored_and_reopens_as_typed(
    page: Page, path: Path
) -> None:
    """A Text Box's comment: lines, tabs and quotes kept inside, its typed spaces trimmed
    from its ends alone, however long."""
    typed = '  Risk seen on site.\n\tSprinklered; "no" hot work.\r\n' + "x" * 10_000 + "\n"
    kept = typed.strip()
    quote = page.create().json()["quote"]
    values = {**VALUES, "quote_details": [{**DETAILS, "insured": typed}]}

    saved = page.save(quote, values=values)

    assert saved.status_code == 200, saved.text
    assert sql(path, "SELECT insured FROM quote_details") == [(kept,)]
    opened = page.client.get(address(saved.json()["quote"]), headers=ANA).json()
    assert opened["values"]["quote_details"][0]["insured"] == kept


# ── Versions and operation keys ───────────────────────────────────────────


def test_a_save_over_a_quote_moved_on_is_refused_with_the_quote_as_it_is(page: Page) -> None:
    quote = page.create().json()["quote"]
    page.save(quote, headers=JO)

    refused = page.save(quote)

    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["error_code"] == "stale_quote"
    assert "jo@example.com saved it" in detail["message"]
    assert detail["quote"]["version"] == 2


def test_a_final_or_archived_quote_refuses_a_save(page: Page) -> None:
    final = page.change(page.priced(), "final").json()["quote"]
    archived = page.change(page.priced(), "archive").json()["quote"]

    for quote, says in ((final, "reopen it"), (archived, "restore it")):
        refused = page.save(quote)
        assert refused.status_code == 409
        assert refused.json()["detail"]["error_code"] == "quote_locked"
        assert says in refused.json()["detail"]["message"]


def test_a_save_repeated_with_its_operation_key_writes_once(page: Page) -> None:
    quote = page.create().json()["quote"]
    body = page.body(quote)

    answers = [page.client.post(f"{address(quote)}/save", json=body, headers=ANA) for _ in range(2)]

    assert [answer.status_code for answer in answers] == [200, 200]
    assert answers[0].json() == answers[1].json()
    assert answers[1].json()["quote"]["version"] == 2
    actions = [entry["action"] for entry in page.activity(quote)["entries"]]
    assert actions == ["created", "saved"]


def test_a_save_repeated_after_a_colleague_saved_is_superseded_naming_both(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    quote = page.create().json()["quote"]
    body = page.body(quote)
    first = page.client.post(f"{address(quote)}/save", json=body, headers=ANA)
    assert page.save(first.json()["quote"], headers=JO).json()["quote"]["version"] == 3

    def written_again(*_: Any, **__: Any) -> Any:
        raise AssertionError("a save repeated with its key is neither priced nor written again")

    monkeypatch.setattr(QuoteBook, "commit_save", written_again)
    # Repeated from a page drawn for another release: the key is answered first.
    again = page.client.post(
        f"{address(quote)}/save", json={**body, "release": "another"}, headers=ANA
    )

    assert again.status_code == 409, again.text
    detail = again.json()["detail"]
    assert detail["error_code"] == "write_superseded"
    assert detail["changed_by"] == "jo@example.com"
    assert detail["landed_at"] <= detail["changed_at"]


def test_a_creation_repeated_with_its_key_makes_one_quote_and_one_option(page: Page) -> None:
    body = {
        "operation": page.key(),
        "form_revision": page.revision,
        "release": page.release,
        "values": VALUES,
        "reference": "Q-000001",
    }
    made = [page.client.post("/api/app/quotes", json=body, headers=ANA) for _ in range(2)]
    alternative = {
        **body,
        "operation": page.key(),
        "reference": None,
        "source": {"reference": "Q-000001", "option": 1, "relation": "alternative"},
    }
    options = [page.client.post("/api/app/quotes", json=alternative, headers=ANA) for _ in range(2)]

    assert [answer.status_code for answer in made + options] == [200] * 4
    assert made[0].json()["quote"] == made[1].json()["quote"]
    assert [answer.json()["quote"]["label"] for answer in options] == ["Q-000001/2"] * 2
    assert len(page.listed()) == 2


def test_a_creation_repeated_once_its_quote_is_archived_makes_no_other(page: Page) -> None:
    key = page.key()
    made = page.create(operation=key, reference="ABC-1").json()["quote"]
    page.change(made, "archive")

    again = page.create(operation=key, reference="ABC-1")

    assert again.status_code == 200, again.text
    answered = again.json()["quote"]
    assert (answered["label"], answered["archived"]) == ("ABC-1/1", True)
    # Under a key of its own, a new quote takes the next option, which the repeat did not.
    assert page.create(reference="ABC-1").json()["quote"]["label"] == "ABC-1/2"


def test_a_key_reused_for_another_quote_is_refused(page: Page) -> None:
    quote = page.create().json()["quote"]
    other = page.create().json()["quote"]
    body = page.body(quote)
    assert page.client.post(f"{address(quote)}/save", json=body, headers=ANA).status_code == 200

    reused = page.client.post(
        f"{address(other)}/save", json={**body, "version": other["version"]}, headers=ANA
    )

    assert reused.status_code == 422
    assert "used for another write" in reused.json()["detail"]["message"]


# ── Lists, activity and people ────────────────────────────────────────────


def test_the_lists_page_search_and_count_through_the_route(page: Page) -> None:
    mine = page.create().json()["quote"]
    page.create(
        headers=JO,
        values={
            "policy_details": [{"state": "CA", "exposure": "5"}],
            "quote_details": [{"insured": "Cal"}],
        },
    )

    def ask(**asked: Any) -> dict[str, Any]:
        params = {"status": ["draft", "final", "bound"], **asked}
        answered = page.client.get("/api/app/policies", params=params, headers=ANA)
        assert answered.status_code == 200, answered.text
        return dict(answered.json())

    everyones, own = ask(), ask(assignee="ana@example.com")
    first = ask(limit=1)

    assert [row["reference"] for row in everyones["policies"]] == ["Q-000002", "Q-000001"]
    assert everyones["counts"] == {
        **{"mine": 1, "archived": 0},
        **{"draft": 2, "final": 0, "bound": 0, "cancelled": 0},
        **{"declined": 0, "not_taken_up": 0},
    }
    assert [row["reference"] for row in own["policies"]] == [mine["reference"]]
    assert own["policies"][0] == {
        **{"reference": "Q-000001", "title": "Fleet", "insured": "Acme", "broker": None},
        **{"inception_date": "2026-11-01", "status": "draft", "archived": False},
        **{"renews_on": None, "saved_at": mine["saved_at"], "term": 1},
        **{"cancelled_from_inception": False, "version": mine["version"]},
        "saved_by": "ana@example.com",
        "in_progress": [
            {
                **{"option": 1, "term": 1, "kind": "quote", "stage": "draft"},
                "assignee": "ana@example.com",
            }
        ],
    }
    assert len(first["policies"]) == 1 and first["next_cursor"] is not None
    [following] = ask(cursor=first["next_cursor"])["policies"]
    assert following["reference"] == "Q-000001"
    assert [row["title"] for row in ask(search="cal", status="draft")["policies"]] == ["Cal"]
    assert [row["title"] for row in ask(assignee="jo@example.com")["policies"]] == ["Cal"]
    # One at a status not asked for is counted alone.
    for others in ("bound", []):
        unlisted = ask(status=others)
        assert (unlisted["policies"], unlisted["counts"]) == ([], everyones["counts"])


@pytest.mark.parametrize(
    ("listed", "unknown"), [("quotes", "stage=priced"), ("policies", "status=priced")]
)
def test_a_page_of_a_list_is_asked_for_as_it_can_be_read(
    page: Page, listed: str, unknown: str
) -> None:
    for asked in (unknown, "limit=0", "limit=201"):
        assert page.client.get(f"/api/app/{listed}?{asked}", headers=ANA).status_code == 422
    bad = page.client.get(f"/api/app/{listed}?cursor=x", headers=ANA)
    assert bad.status_code == 422
    assert bad.json()["detail"]["error_code"] == "quote_store_invalid"


def test_a_policys_page_holds_its_entries_whatever_its_reference(page: Page) -> None:
    """`new` is a reference as any other, and one an address escapes is read back."""
    for reference in ("new", "ABC 1?#é"):
        dates = {**DETAILS, "expiry_date": "2027-10-31"}
        values = {**VALUES, "quote_details": [dates]}
        quote = page.create(reference=reference, values=values).json()["quote"]
        answer = page.save(quote, values=values).json()
        saved = answer["quote"]
        final = page.change(saved, "final").json()["quote"]
        bound = page.change(final, "bind", operation=page.key()).json()["quote"]
        source = {"reference": reference, "option": 1, "relation": "renewal"}
        renewed = page.create(source={**source, "continues": True}, reference=None, values=values)
        assert renewed.status_code == 200, renewed.text
        elsewhere = page.create(source=source, values=values)
        assert elsewhere.status_code == 200, elsewhere.text

        answered = page.client.get(f"/api/app/policies/{escaped(reference, safe='')}", headers=ANA)

        assert answered.status_code == 200, answered.text
        policy = answered.json()
        assert (policy["reference"], policy["status"], policy["leads"]) == (reference, "bound", 1)
        assert [
            (each["label"], each["kind"], each["term"], each["stage"]) for each in policy["entries"]
        ] == [(f"{reference}/1", "quote", 1, "bound"), (f"{reference}/2", "quote", 2, "draft")]
        assert bound["locked_by"] == "ana@example.com" and bound["locked_at"]
        assert {key: policy["entries"][0][key] for key in bound} == {
            # Who marked it final is read as a quote is opened.
            **bound,
            "blocked_actions": {
                **bound["blocked_actions"],
                "undo bind": (
                    f"{reference}/2 is of the next term: "
                    f"archive {reference}/2 before undoing {reference}/1."
                ),
            },
            **{"final_by": None, "final_at": None},
        }
        reopened = page.client.get(address(bound), headers=ANA).json()["quote"]
        assert reopened["blocked_actions"] == policy["entries"][0]["blocked_actions"]
        # Every step of each, the first a draft as it was last saved and the last as it stands.
        steps, [beside] = (each["steps"] for each in policy["entries"])
        assert [(step["stage"], step["action"]) for step in steps] == [
            ("draft", "created"),
            ("final", "finalised"),
            ("bound", "bound"),
        ]
        premium = answer["charge"]["premium"]["charged"]
        assert premium is not None
        assert steps[0] == {
            **{"stage": "draft", "action": "created", "reason": None},
            **{"at": saved["saved_at"], "by": "ana@example.com"},
            **{"full_term_premium": premium, "premium_charged": premium},
            "charged_difference": None,
        }
        assert [step["charged_difference"] for step in steps[1:]] == [0, 0]
        assert (beside["stage"], beside["premium_charged"]) == ("draft", None)
        other = elsewhere.json()["quote"]["reference"]
        assert policy["renewed_to"] == [{"reference": other, "source_option": 1}]
        renewals = (renewed.json()["quote"], elsewhere.json()["quote"], policy["entries"][1])
        assert [
            (each["renewed_from_reference"], each["renewed_from_option"]) for each in renewals
        ] == [(reference, 1)] * 3
        assert policy["entries"][0]["renewed_from_reference"] is None


def test_a_reference_the_app_keeps_nothing_under_is_not_found(page: Page) -> None:
    missing = page.client.get("/api/app/policies/nope", headers=ANA)

    assert missing.status_code == 404
    assert missing.json()["detail"]["error_code"] == "quote_not_found"


@pytest.mark.parametrize("relation", ["duplicate", "alternative"])
def test_only_a_renewal_continues_its_sources_reference(page: Page, relation: str) -> None:
    quote = page.create().json()["quote"]
    source = {"reference": quote["reference"], "option": 1, "relation": relation}

    refused = page.create(source={**source, "continues": True}, reference=None)

    assert refused.status_code == 422, refused.text
    assert len(page.listed()) == 1


def test_a_renewal_that_continues_names_no_reference_of_its_own(page: Page) -> None:
    quote = page.create().json()["quote"]
    source = {"reference": quote["reference"], "option": 1, "relation": "renewal"}

    for refused in (
        page.create(source={**source, "continues": True}, reference="R-1"),
        page.create(source=source, reference=None),
    ):
        assert refused.status_code == 422, refused.text
    assert len(page.listed()) == 1


def test_the_activity_names_who_did_what_and_the_quotes_made_from_it(page: Page) -> None:
    quote = page.create().json()["quote"]
    renewal = page.create(
        headers=JO, source={"reference": quote["reference"], "option": 1, "relation": "renewal"}
    ).json()["quote"]

    activity = page.activity(quote)
    made = page.activity(renewal)

    assert [(e["action"], e["actor"]) for e in activity["entries"]] == [
        ("created", "ana@example.com")
    ]
    assert [(d["label"], d["relation"]) for d in activity["derived"]] == [
        (renewal["label"], "renewal")
    ]
    assert made["source"]["label"] == quote["label"]
    assert (renewal["source_label"], renewal["relation"]) == (quote["label"], "renewal")
    people = page.client.get("/api/app/people", headers=ANA).json()["people"]
    assert people == ["ana@example.com", "jo@example.com"]


def test_an_alternative_is_the_next_option_of_its_sources_reference(page: Page) -> None:
    quote = page.create().json()["quote"]
    alternative = page.create(
        source={"reference": quote["reference"], "option": 1, "relation": "alternative"}
    ).json()["quote"]

    assert (alternative["reference"], alternative["option"], alternative["label"]) == (
        "Q-000001",
        2,
        "Q-000001/2",
    )
    assert (alternative["source_option"], alternative["source_label"]) == (1, "Q-000001/1")
    assert [quote["label"] for quote in page.listed()] == ["Q-000001/2", "Q-000001/1"]
    # The search box takes an option as it is shown, and lists its policy.
    asked = {"search": "Q-000001/2", "status": "draft"}
    [row] = page.client.get("/api/app/policies", params=asked, headers=ANA).json()["policies"]
    assert [entry["option"] for entry in row["in_progress"]] == [1, 2]
    assert page.client.get("/api/app/policies?search=Q-000001/3", headers=ANA).json() == {
        **{"policies": [], "next_cursor": None},
        "counts": {
            # The actor's own is of every reference, and a status's of what the search finds.
            **{"mine": 1, "archived": 0},
            **{"draft": 0, "final": 0, "bound": 0, "cancelled": 0},
            **{"declined": 0, "not_taken_up": 0},
        },
    }


def test_a_price_differing_only_in_the_quotes_identity_has_not_moved() -> None:
    spec = FormSpec.model_validate(FORM)
    kept = _kept("Q-000002", 1)

    # A page priced under another quote's identity.
    shown = _kept("Q-000001", 3)
    assert _workbench_app_quotes._moved(spec, kept, shown) is False
    shown["pricing_output"][0]["premium"] = 400.0
    assert _workbench_app_quotes._moved(spec, kept, shown) is True


# ── Changes ───────────────────────────────────────────────────────────────


def test_changes_through_the_routes_name_the_version_they_were_made_on(page: Page) -> None:
    quote = page.create().json()["quote"]

    assigned = page.change(quote, "assignee", assignee="jo@example.com").json()["quote"]
    noted = page.client.post(
        f"{address(quote)}/note", json={"note": "Waiting on the broker"}, headers=JO
    ).json()["quote"]
    stale = page.change(quote, "assignee", assignee="sam@example.com")

    assert (assigned["assignee"], assigned["version"]) == ("jo@example.com", 2)
    assert assigned["details"]["assignee"] == "jo@example.com"
    # A note moves no version, so it never conflicts.
    assert (noted["note"], noted["note_by"], noted["version"]) == (
        "Waiting on the broker",
        "jo@example.com",
        2,
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["quote"]["version"] == 2
    entries = page.activity(quote)["entries"]
    assert [(e["action"], e["version"]) for e in entries] == [
        ("created", 1),
        ("assigned", 2),
        ("noted", None),
    ]


def test_mark_final_archive_restore_and_amend_through_the_routes(page: Page) -> None:
    quote = page.priced()

    final = page.change(quote, "final").json()["quote"]
    archived = page.change(final, "archive").json()["quote"]
    restored = page.change(archived, "restore").json()["quote"]
    unreasoned = page.change(restored, "reopen", reason="")
    reopened = page.change(restored, "reopen", reason="Broker asked").json()["quote"]

    assert (final["stage"], final["final_by"]) == ("final", "ana@example.com")
    assert archived["archived"] and archived["archived_at"] is not None
    assert (restored["archived"], restored["stage"]) == (False, "final")
    assert unreasoned.status_code == 422
    assert reopened["stage"] == "draft"
    assert page.save(reopened).status_code == 200
    entries = page.activity(quote)["entries"]
    assert [e["action"] for e in entries][-5:] == [
        "finalised",
        "archived",
        "restored",
        "reopened",
        "saved",
    ]
    assert entries[-2]["reason"] == "Broker asked"


def test_a_reference_archived_and_restored_whole_through_the_routes(page: Page) -> None:
    first = page.priced()
    reference = first["reference"]
    page.create(source={"reference": reference, "option": 1, "relation": "alternative"})
    of, beside = f"/api/app/policies/{reference}", f"/api/app/quotes/{reference}/2"
    session = {"session": "jo-session-1"}

    def post(what: str, headers: dict[str, str] = ANA, body: Any = None) -> Any:
        return page.client.post(f"{of}/{what}", json=body, headers=headers)

    def archived() -> list[bool]:
        return [entry["archived"] for entry in page.client.get(of, headers=ANA).json()["entries"]]

    drafts = page.client.get("/api/app/policies", params={"status": "draft"}, headers=ANA)
    [row] = drafts.json()["policies"]
    as_listed = {"version": row["version"]}
    # One of them held by another to edit keeps the whole of it.
    assert page.client.post(f"{beside}/edit", json=session, headers=JO).status_code == 200
    held = post("archive", body=as_listed)
    assert (held.status_code, held.json()["detail"]["error_code"]) == (409, "quote_being_edited")
    assert archived() == [False, False]

    page.client.post(f"{beside}/edit/release", json=session, headers=JO)

    assert post("archive").status_code == 422
    put_by = post("archive", body=as_listed)
    assert put_by.status_code == 200, put_by.text
    assert [entry["option"] for entry in put_by.json()["entries"]] == [1, 2]
    assert archived() == [True, True]
    again = post("archive", body=as_listed)
    assert (again.status_code, again.json()["detail"]["error_code"]) == (409, "quote_locked")

    back = post("restore", body=put_by.json())
    assert back.status_code == 200, back.text
    assert archived() == [False, False]
    twice = post("restore", body=put_by.json())
    assert (twice.status_code, twice.json()["detail"]["error_code"]) == (409, "stale_quote")
    assert post("restore", body={"entries": []}).status_code == 422
    # What the list showed before is not what it shows now.
    stale = post("archive", body=as_listed)
    assert (stale.status_code, stale.json()["detail"]["error_code"]) == (409, "stale_quote")
    assert archived() == [False, False]
    missing = page.client.post("/api/app/policies/none/archive", json=as_listed, headers=ANA)
    assert missing.status_code == 404


#: A quote with both its policy dates, which a quote is bound with.
POLICY_YEAR = {
    **VALUES,
    "quote_details": [{**DETAILS, "expiry_date": "2027-10-31"}],
}


def _final(page: Page, **fields: Any) -> dict[str, Any]:
    """A new quote of Ana's with its policy dates, saved priced and marked final."""
    made = page.create(values=POLICY_YEAR, **fields).json()["quote"]
    saved = page.save(made, values=POLICY_YEAR).json()["quote"]
    final = page.change(saved, "final")
    assert final.status_code == 200, final.text
    quote: dict[str, Any] = final.json()["quote"]
    return quote


def test_a_policy_cancelled_from_inception_is_listed_so_and_its_refund_is_in_the_history(
    page: Page,
) -> None:
    bound = page.change(_final(page), "bind", operation=page.key()).json()["quote"]
    [details] = POLICY_YEAR["quote_details"]
    source = {"reference": bound["reference"], "option": 1, "content_version": 2}
    typed = {
        "policy_details": POLICY_YEAR["policy_details"],
        "quote_details": [details],
        "transaction_details": [
            {
                "transaction_type": "cancellation",
                # The inception, whatever date is sent.
                "effective_date": "2027-02-01",
                "cancelled_from_inception": True,
                "cancellation_reason": "Not wanted",
                "premium_override": "-450",
                "refund_fees": True,
                "override_reason": "Agreed with the broker",
            }
        ],
    }
    made = page.create(source={**source, "relation": "cancellation"}, reference=None, values=typed)
    assert made.status_code == 200, made.text
    quote = made.json()["quote"]
    saved = page.save(quote, values=typed, shown={}).json()
    actioned = page.change(saved["quote"], "action", operation=page.key())
    [listed] = page.client.get("/api/app/policies?status=cancelled", headers=ANA).json()["policies"]
    charges = [entry["charge"] for entry in page.activity(quote)["entries"]]

    assert quote["details"]["effective_date"] == details["inception_date"]
    assert actioned.status_code == 200, actioned.text
    assert (listed["status"], listed["cancelled_from_inception"]) == ("cancelled", True)
    assert charges[-1] is None
    assert charges[-2] == {
        "total": -450.0,
        "premium_override": -450.0,
        "reason": "Agreed with the broker",
    }


@pytest.mark.parametrize("outcome", ["declined", "not_taken_up"])
def test_closing_without_a_reason_keeps_the_actor_and_time_in_history(
    page: Page, outcome: str
) -> None:
    final = _final(page)
    answered = page.change(final, outcome, headers=JO)
    assert answered.status_code == 200, answered.text
    quote = answered.json()["quote"]
    assert (quote["stage"], quote["closed_by"], quote["closed_reason"]) == (
        outcome,
        "jo@example.com",
        None,
    )
    assert quote["closed_at"] is not None
    entry = page.activity(final)["entries"][-1]
    assert (entry["action"], entry["reason"]) == (outcome, None)


@pytest.mark.parametrize("outcome", ["declined", "not_taken_up"])
def test_a_quote_is_closed_and_listed_by_its_outcome_through_the_routes(
    page: Page, outcome: str
) -> None:
    final = _final(page)

    answered = page.change(final, outcome, headers=JO, reason="Went elsewhere")
    opened = page.client.get(address(final), headers=ANA).json()["quote"]
    listed = page.client.get(f"/api/app/policies?status={outcome}", headers=ANA).json()
    mine = page.client.get(
        f"/api/app/policies?status={outcome}&assignee=ana@example.com", headers=ANA
    ).json()
    entry = page.activity(final)["entries"][-1]

    assert answered.status_code == 200, answered.text
    quote = answered.json()["quote"]
    assert quote == opened
    assert (quote["stage"], quote["closed_by"]) == (outcome, "jo@example.com")
    why = quote["blocked_actions"]
    other = "declined" if outcome == "not_taken_up" else "not_taken_up"
    assert (
        why["bind"]
        == why["final"]
        == why[other]
        == f"{quote['label']} is {outcome.replace('_', ' ')}: reopen it first"
    )
    assert "reopen it instead" in why["amend"]
    assert (quote["closed_reason"], quote["closed_at"] is None) == ("Went elsewhere", False)
    assert (entry["action"], entry["reason"]) == (outcome, "Went elsewhere")
    assert [(row["reference"], row["status"]) for row in listed["policies"]] == [
        (final["reference"], outcome)
    ]
    assert (listed["counts"][outcome], mine["policies"]) == (1, [])
    # What the impact report asks for leaves it out.
    assert page.listed("?stage=bound&stage=final&stage=actioned") == []
    refused = page.save(quote)
    assert refused.status_code == 409
    assert refused.json()["detail"]["error_code"] == "quote_locked"
    held = page.client.post(f"{address(final)}/edit", json={"session": "jo-session-1"}, headers=JO)
    assert held.status_code == 200
    assert page.change(quote, "reopen", reason="Back again").json()["detail"]["error_code"] == (
        "quote_being_edited"
    )
    assert page.change(quote, "reopen", headers=JO, reason="Back again").status_code == 200


def test_bind_and_undo_through_the_routes_each_write_once(page: Page) -> None:
    final = _final(page)
    key, back_key = page.key(), page.key()

    bound = page.change(final, "bind", headers=JO, operation=key)
    again = page.change(final, "bind", headers=JO, operation=key)
    unreasoned = page.change(bound.json()["quote"], "undo", operation=back_key, reason="")
    undone = page.change(bound.json()["quote"], "undo", operation=back_key, reason="A slip")
    after = page.change(final, "bind", headers=JO, operation=key)

    assert bound.status_code == 200, bound.text
    quote = bound.json()["quote"]
    assert (quote["stage"], quote["bound_option"]) == ("bound", 1)
    assert (quote["final_by"], quote["locked_by"]) == ("ana@example.com", "jo@example.com")
    assert quote["locked_at"] is not None
    assert again.json() == bound.json()
    assert unreasoned.status_code == 422
    assert (undone.json()["quote"]["stage"], undone.json()["quote"]["locked_by"]) == ("final", None)
    # Undone since, the bind sent again is not made again.
    assert after.status_code == 409
    assert after.json()["detail"]["error_code"] == "write_superseded"
    entries = page.activity(final)["entries"]
    assert [entry["action"] for entry in entries][-3:] == ["finalised", "bound", "undone"]
    assert entries[-1]["reason"] == "A slip"


def test_a_bind_sent_again_is_answered_though_someone_else_holds_the_quote(page: Page) -> None:
    final = _final(page)
    key = page.key()
    bound = page.change(final, "bind", operation=key).json()
    held = page.client.post(f"{address(final)}/edit", json={"session": "jo-session-1"}, headers=JO)
    assert held.status_code == 200, held.text

    again = page.change(final, "bind", operation=key)
    other = page.change(bound["quote"], "undo", operation=page.key(), reason="A slip")

    assert (again.status_code, again.json()) == (200, bound)
    assert other.status_code == 409
    assert other.json()["detail"]["error_code"] == "quote_being_edited"


def test_beside_a_bound_option_no_other_is_bound_renewed_or_added(page: Page) -> None:
    first = _final(page)
    source = {"reference": first["reference"], "option": 1}
    second = _final(page, source={**source, "relation": "alternative"})
    page.change(second, "bind", operation=page.key())

    refused = [
        page.change(first, "bind", operation=page.key()),
        page.create(source={**source, "relation": "renewal"}),
        page.create(source={**source, "relation": "alternative"}),
    ]

    for answer in refused:
        assert answer.status_code == 409, answer.text
        assert answer.json()["detail"]["error_code"] == "quote_locked"
        assert second["label"] in answer.json()["detail"]["message"]
    listed = page.listed("?stage=bound&stage=final")
    assert sorted((q["label"], q["stage"], q["bound_option"]) for q in listed) == [
        (first["label"], "final", 2),
        (second["label"], "bound", 2),
    ]
    assert page.listed("?stage=draft") == []


def test_a_quote_without_its_policy_dates_is_not_bound(page: Page) -> None:
    final = page.change(page.priced(), "final").json()["quote"]

    refused = page.change(final, "bind", operation=page.key())

    assert refused.status_code == 409
    assert refused.json()["detail"]["error_code"] == "quote_not_ready"
    assert "Expiry date" in refused.json()["detail"]["message"]


def test_mark_final_needs_a_price_of_the_release_running(
    page: Page, url: str, tmp_path: Path
) -> None:
    unpriced = page.change(page.create().json()["quote"], "final")
    assert unpriced.status_code == 409
    assert unpriced.json()["detail"]["error_code"] == "quote_not_ready"
    assert unpriced.json()["detail"]["message"] == (
        "Save Q-000001/1 without errors before marking it final."
    )

    priced = page.priced()
    # The next release, on the same store, did not price it.
    upgraded = _write_release(tmp_path / "upgraded", haute_version="9.9.10")
    with TestClient(create_app(upgraded, store=StoreLocation(TEST, url))) as client:
        refused = client.post(
            f"{address(priced)}/final", json={"version": priced["version"]}, headers=ANA
        )
    assert refused.status_code == 409
    assert (
        f"was saved on release {page.release}, not this one"
        in (refused.json()["detail"]["message"])
    )
    assert page.change(priced, "final").json()["quote"]["stage"] == "final"


@pytest.mark.parametrize("table", ["policy_details", "pricing_output", "quote_details"])
def test_the_first_save_after_a_compatible_column_is_added(
    page: Page, path: Path, table: str
) -> None:
    quote = page.create().json()["quote"]
    sql(path, f"ALTER TABLE {table} ADD COLUMN extra REAL")
    values = {**VALUES}
    if table == "policy_details":
        # A newer page may already have put the new column in the kept field.
        values[table] = [{**VALUES[table][0], "$kept": '{"extra": 42}'}]

    saved = page.save(quote, values=values)

    assert saved.status_code == 200, saved.text
    assert saved.json()["quote"]["version"] == 2
    assert sql(path, f"SELECT extra FROM {table}") == [
        (42.0 if table == "policy_details" else None,)
    ]


@pytest.mark.parametrize("new_column", [False, True], ids=["same-tables", "added-column"])
def test_a_store_reopened_during_pricing_saves_once_with_the_current_columns(
    release_dir: Path, url: str, path: Path, monkeypatch: pytest.MonkeyPatch, new_column: bool
) -> None:
    gate: _workbench_app_store.StoreGate | None = None

    def remember_gate(opener: Any) -> _workbench_app_store.StoreGate:
        nonlocal gate
        gate = _workbench_app_store.StoreGate(opener)
        return gate

    monkeypatch.setattr(_workbench_app, "StoreGate", remember_gate)
    score = _workbench_app.score_graph
    prices = 0

    def while_pricing(**kwargs: Any) -> Any:
        nonlocal prices
        prices += 1
        if new_column:
            # Stale rows would omit the new column and silently insert the SQL default.
            sql(path, "ALTER TABLE policy_details ADD COLUMN extra REAL DEFAULT 17")
        else:
            assert gate is not None and gate.recheck() is None
        return score(**kwargs)

    with TestClient(create_app(release_dir, store=StoreLocation(TEST, url))) as client:
        page = Page(client)
        quote = page.create().json()["quote"]
        monkeypatch.setattr(_workbench_app, "score_graph", while_pricing)
        saved = page.save(quote)

        assert saved.status_code == 200, saved.text
        assert prices == 1
        assert saved.json()["quote"]["version"] == 2
        assert sql(path, "SELECT premium FROM pricing_output") == [(500.0,)]
        if new_column:
            assert sql(path, "SELECT extra FROM policy_details") == [(None,)]


def test_an_app_opened_before_a_column_was_added_keeps_that_columns_values_on_a_save(
    page: Page, url: str, path: Path, tmp_path: Path
) -> None:
    """WB-63: the app's store opened before its owners added a column; the next release
    writes it; this app's open and save of the quote, once the store has opened again on the
    tables as they are now, keep what the next release wrote there."""
    quote = page.create().json()["quote"]
    newer = json.loads(json.dumps(FORM))
    policy = next(t for t in newer["schema"]["tables"] if t["name"] == "policy_details")
    policy["inputs"].append(schema_column("sum_insured", "float"))
    Target("sqlite", url).make(FormSpec.model_validate(newer), base=FormSpec.model_validate(FORM))
    with TestClient(
        create_app(_write_release(tmp_path / "newer", newer), store=StoreLocation(TEST, url))
    ) as client:
        later = Page(client)
        later.operations = iter(range(10**6, 2 * 10**6))
        policy_row = {**VALUES["policy_details"][0], "sum_insured": "5000000"}
        insured = {**VALUES, "policy_details": [policy_row]}
        answered = later.save(quote, values=insured, shown=None)
        assert answered.status_code == 200, answered.text

    opened = page.client.get(address(quote), headers=ANA)
    assert opened.status_code == 200, opened.text
    values = opened.json()["values"]
    assert json.loads(values["policy_details"][0]["$kept"]) == {"sum_insured": 5000000.0}
    values["policy_details"][0]["exposure"] = "2000"
    saved = page.save(opened.json()["quote"], values=values, shown=None)

    assert saved.status_code == 200, saved.text
    assert sql(path, "SELECT exposure, sum_insured FROM policy_details") == [(2000.0, 5000000.0)]


def test_a_table_changed_under_the_app_to_no_longer_fit_closes_the_quotes(
    page: Page, path: Path
) -> None:
    quote = page.create().json()["quote"]
    sql(path, "ALTER TABLE policy_details RENAME COLUMN exposure TO exposure_old")

    opened = page.client.get(address(quote), headers=ANA)

    assert opened.status_code == 503
    detail = opened.json()["detail"]
    assert detail["error_code"] == "quote_store_mismatch"
    assert "policy_details.exposure is missing" in detail["differences"]


@pytest.mark.parametrize(
    "read_only",
    [
        "file",
        pytest.param(
            "folder",
            marks=pytest.mark.skipif(
                sys.platform == "win32",
                reason="Windows ignores a folder's read-only attribute: chmod cannot make a "
                "folder that refuses a new file",
            ),
        ),
    ],
)
def test_a_store_the_app_cannot_write_to_is_reported_closed_naming_why(
    release_dir: Path, tmp_path: Path, read_only: str
) -> None:
    """WB-54: the quotes are not offered while a save could not land."""
    held = tmp_path / "held"
    held.mkdir()
    store = held / "quotes.sqlite"
    url = _prepared(store, release_dir)
    made = store if read_only == "file" else held
    mode = made.stat().st_mode
    made.chmod(0o444 if read_only == "file" else 0o555)
    try:
        with TestClient(create_app(release_dir, store=StoreLocation(TEST, url))) as client:
            quotes = client.get("/api/app/release", headers=ANA).json()["quotes"]
    finally:
        made.chmod(mode)

    assert (quotes["open"], quotes["error_code"]) == (False, "quote_store_read_only")
    assert quotes["message"] == (
        "The quote store's file quotes.sqlite cannot be written to: it, or the folder it is "
        "in, is read-only. Make both writable; the quotes open once they are."
    )


def component_id(client: TestClient, kind: str) -> str:
    """The id of the one component of *kind*, as the app's form holds it, which the page names it
    by."""
    form = client.get("/api/app/form", headers=ANA).json()["form"]
    (widget,) = [
        w
        for page in form["pages"]
        for s in page["sections"]
        for w in s["widgets"]
        if w["type"] == kind
    ]
    return str(widget["id"])


def _slip_form() -> dict[str, Any]:
    """FORM with an Export to an Excel workbook of cells: the insured, the state, the premium
    and the quote's reference, under a file name made of the quote's details."""
    spec = json.loads(json.dumps(FORM))

    def cell(
        table: str, column: str, address: str, true_false: dict[str, str] | None = None
    ) -> dict[str, Any]:
        return {
            "table": table,
            "column": column,
            "sheet": "Slip",
            "cell": address,
            "label_cell": "",
            "true_false": true_false,
        }

    # A tick the sheets hide, its box showing only for a state the quote is not in, so the
    # saved quote holds it empty, as a hidden cover's box is.
    policy = next(table for table in spec["schema"]["tables"] if table["name"] == "policy_details")
    policy["inputs"].append({"name": "sprinklered", "type": "bool"})
    spec["pages"][0]["sections"][0]["widgets"] = [
        {
            "id": "w_hidden",
            "name": "hidden",
            "type": "collection",
            "x": 200,
            "y": 0,
            "w": 160,
            "h": 40,
            "fields": [{"table": "policy_details", "column": "sprinklered"}],
            "show_when": {
                "conditions": [
                    {
                        "table": "policy_details",
                        "column": "state",
                        "op": "equals",
                        "values": ["ZZ"],
                    }
                ]
            },
        },
        {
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
                "file_name": "{insured} {quote_reference}",
                "cells": [
                    cell("quote_details", "insured", "B1"),
                    cell("quote_details", "quote_reference", "B2"),
                    cell("policy_details", "state", "B3"),
                    cell("pricing_output", "premium", "B4"),
                    cell("policy_details", "sprinklered", "B5", {"true": "", "false": "X"}),
                    cell("policy_details", "sprinklered", "B6", {"true": "X", "false": ""}),
                    cell("policy_details", "sprinklered", "B7"),
                ],
                "blocks": [],
            },
        },
    ]
    return spec


def test_a_final_quote_exports_its_values_and_prices_naming_the_release(tmp_path: Path) -> None:
    """WB-11: the app runs the Export the form holds on the quote the store keeps, names the
    release that priced it, and records the export in the quote's activity."""
    from io import BytesIO

    from openpyxl import load_workbook

    release = _write_release(tmp_path / "slip", _slip_form())
    url = _prepared(tmp_path / "slip.sqlite", release)
    with TestClient(create_app(release, store=StoreLocation(TEST, url))) as client:
        page = Page(client)
        quote = page.change(page.priced(), "final").json()["quote"]

        exported = client.post(
            f"{address(quote)}/export",
            json={"component": component_id(client, "export"), "version": quote["version"]},
            headers=JO,
        )
        assert exported.status_code == 200, exported.text
        entries = page.activity(quote)["entries"]

    assert 'filename="Acme Q-000001.xlsx"' in exported.headers["content-disposition"]
    workbook = load_workbook(BytesIO(exported.content))
    slip = workbook["Slip"]
    # The empty tick writes its False text: X for "blank / X", nothing for "X / blank"; with
    # no text, nothing at all.
    assert [slip[f"B{row}"].value for row in range(1, 8)] == [
        "Acme",
        "Q-000001",
        "NY",
        500,
        "X",
        None,
        None,
    ]
    properties = {held.name: held.value for held in workbook.custom_doc_props.props}
    assert properties == {"Haute release": page.release}
    assert (entries[-1]["action"], entries[-1]["actor"]) == ("exported", "jo@example.com")
    assert entries[-1]["priced_release"] == page.release


def _details_slip_form() -> dict[str, Any]:
    """The slip's form, its Export writing the details the quote store keeps alone, which no
    request holds: each to a cell, two to a block of ``quote_details`` and one in the file's
    name."""
    spec = _slip_form()
    yes_no = {"true": "Yes", "false": "No"}

    def cell(column: str, address: str, true_false: dict[str, str] | None = None) -> dict[str, Any]:
        return {
            "table": "quote_details",
            "column": column,
            "sheet": "Slip",
            "cell": address,
            "label_cell": "",
            "true_false": true_false,
        }

    (slip,) = [w for w in spec["pages"][0]["sections"][0]["widgets"] if w["type"] == "export"]
    slip["target"] = {
        "format": "excel_cells",
        "file_name": "{quote_reference} {stage}",
        "cells": [
            cell("stage", "B1"),
            cell("assignee", "B2"),
            cell("modified_by", "B3"),
            cell("modified_date", "B4"),
            cell("haute_version", "B5"),
            cell("validation_passed", "B6"),
            cell("validation_passed", "B7", yes_no),
            cell("archived", "B8"),
            cell("archived", "B9", yes_no),
        ],
        "blocks": [
            {
                "table": "quote_details",
                "columns": ["quote_reference", "stage", "validation_passed"],
                "sheet": "Details",
                "cell": "A1",
                "header": "names",
                "true_false": yes_no,
            }
        ],
    }
    return spec


def test_a_final_quotes_export_holds_the_details_the_store_keeps_alone(tmp_path: Path) -> None:
    """A slip names a quote's stage, who it is with and whether it passed its checks. No
    request holds them, so read from the quote's request each cell was empty and a True/false
    one with text wrote its False text: a quote that passed its checks said "No"."""
    from io import BytesIO

    from openpyxl import load_workbook

    release = _write_release(tmp_path / "slip", _details_slip_form())
    url = _prepared(tmp_path / "slip.sqlite", release)
    with TestClient(create_app(release, store=StoreLocation(TEST, url))) as client:
        page = Page(client)
        final = page.change(page.priced(), "final").json()["quote"]
        # Jo archives what Ana made and marked final, so who changed it last is not its maker.
        quote = page.change(final, "archive", headers=JO).json()["quote"]
        exported = client.post(
            f"{address(quote)}/export",
            json={"component": component_id(client, "export"), "version": quote["version"]},
            headers=ANA,
        )
        assert exported.status_code == 200, exported.text

    details = quote["details"]
    assert (details["stage"], details["archived"], details["validation_passed"]) == (
        "final",
        True,
        True,
    )
    assert (details["assignee"], details["modified_by"]) == ("ana@example.com", "jo@example.com")
    assert 'filename="Q-000001 final.xlsx"' in exported.headers["content-disposition"]
    workbook = load_workbook(BytesIO(exported.content))
    slip = workbook["Slip"]
    assert [slip[f"B{row}"].value for row in range(1, 10)] == [
        "final",
        "ana@example.com",
        "jo@example.com",
        datetime.combine(date.fromisoformat(details["modified_date"]), datetime.min.time()),
        details["haute_version"],
        True,
        "Yes",
        True,
        "Yes",
    ]
    assert slip["B4"].number_format == "yyyy-mm-dd"
    assert details["haute_version"]
    assert [[held.value for held in row] for row in workbook["Details"]["A1:C2"]] == [
        ["quote_reference", "stage", "validation_passed"],
        ["Q-000001", "final", "Yes"],
    ]


def test_a_bound_quote_exports(tmp_path: Path) -> None:
    release = _write_release(tmp_path / "slip", _slip_form())
    url = _prepared(tmp_path / "slip.sqlite", release)
    with TestClient(create_app(release, store=StoreLocation(TEST, url))) as client:
        page = Page(client)
        final = _final(page)
        bound = page.change(final, "bind", operation=page.key()).json()["quote"]

        exported = client.post(
            f"{address(bound)}/export",
            json={"component": component_id(client, "export"), "version": bound["version"]},
            headers=JO,
        )
        actions = [entry["action"] for entry in page.activity(bound)["entries"]]

    assert exported.status_code == 200, exported.text
    assert actions[-2:] == ["bound", "exported"]


def test_a_draft_is_not_exported_and_nothing_is_recorded(tmp_path: Path) -> None:
    release = _write_release(tmp_path / "slip", _slip_form())
    url = _prepared(tmp_path / "slip.sqlite", release)
    with TestClient(create_app(release, store=StoreLocation(TEST, url))) as client:
        page = Page(client)
        quote = page.priced()
        refused = client.post(
            f"{address(quote)}/export",
            json={"component": component_id(client, "export"), "version": quote["version"]},
            headers=ANA,
        )
        actions = [entry["action"] for entry in page.activity(quote)["entries"]]

    assert refused.status_code == 409
    assert refused.json()["detail"] == {
        "message": "Mark Q-000001/1 final before exporting it.",
        "error_code": "quote_not_ready",
        "failing": [],
    }
    assert "exported" not in actions


# ── The app's guards and pages ────────────────────────────────────────────


def test_a_store_the_app_cannot_reach_is_answered_503_naming_none_of_it(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The driver's own words name the server, its port and who signs in.
    said = 'connection to server at "hidden-host", port 5432 failed: for user "hidden-user"'

    def unreachable(*_args: Any, **_kwargs: Any) -> Any:
        raise OperationalError(None, None, Exception(said))

    monkeypatch.setattr(QuoteBook, "page", unreachable)
    answered = page.client.get("/api/app/quotes", headers=ANA)

    assert answered.status_code == 503
    assert answered.json()["detail"]["error_code"] == "quote_store_unreachable"
    assert "hidden" not in answered.text
    # The quotes close until the next check: the release says so, naming none of it.
    quotes = page.client.get("/api/app/release", headers=ANA).json()["quotes"]
    assert (quotes["open"], quotes["error_code"]) == (False, "quote_store_unreachable")
    assert "hidden" not in str(quotes)


def test_closing_the_quotes_on_an_unreachable_store_never_stalls_the_app(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A check holding the gate while it waits on the store: closing the quotes waits for it,
    # and the app answers every other request meanwhile.
    waiting, checked = threading.Event(), threading.Event()
    closing = _workbench_app_store.StoreGate.unreachable

    def after_the_check(gate: _workbench_app_store.StoreGate) -> None:
        waiting.set()
        checked.wait(10)
        closing(gate)

    def unreachable(*_args: Any, **_kwargs: Any) -> Any:
        raise OperationalError(None, None, Exception("no route to host"))

    monkeypatch.setattr(_workbench_app_store.StoreGate, "unreachable", after_the_check)
    monkeypatch.setattr(QuoteBook, "page", unreachable)
    answers: dict[str, Any] = {}

    def ask(name: str, path: str) -> None:
        answers[name] = page.client.get(path, headers=ANA)

    listing = context_thread(ask, args=("quotes", "/api/app/quotes"))
    listing.start()
    try:
        assert waiting.wait(10)
        health = context_thread(ask, args=("health", "/health"))
        health.start()
        health.join(5)
        assert not health.is_alive(), "the app stopped answering while the gate was held"
        assert answers["health"].status_code == 200
    finally:
        checked.set()
        listing.join(10)
    assert answers["quotes"].status_code == 503


def test_a_write_from_a_page_of_another_site_is_refused(page: Page) -> None:
    cross = page.create(headers={**ANA, "sec-fetch-site": "cross-site"})
    foreign = page.create(headers={**ANA, "origin": "https://elsewhere.example"})
    origin = str(page.client.base_url).rstrip("/")
    own = page.create(headers={**ANA, "origin": origin})
    # Behind a proxy that passes the app another host, the browser's word is taken.
    proxied = page.create(
        headers={**ANA, "sec-fetch-site": "same-origin", "origin": "https://quotes.example.com"}
    )

    assert (cross.status_code, foreign.status_code) == (403, 403)
    assert (own.status_code, proxied.status_code) == (200, 200), own.text
    read = page.client.get("/api/app/quotes", headers={**ANA, "sec-fetch-site": "cross-site"})
    assert read.status_code == 200


def test_the_apps_pages_are_its_one_page(release_dir: Path, url: str, tmp_path: Path) -> None:
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "app.html").write_text("<div id=app></div>", encoding="utf-8")

    app = create_app(release_dir, store=StoreLocation(TEST, url), static_dir=static)
    with TestClient(app) as client:
        for path in ("/", "/quotes/new", "/quotes/ABC-1/2", "/quotes/Fleet%20%237/1"):
            assert client.get(path, headers=ANA).text == "<div id=app></div>", path
        assert client.get("/quotes/ABC-1/2").status_code == 401


# ── Given to another app, as the impact report has it ─────────────────────


def _given(page: Page, *asked: str) -> dict[str, Any]:
    """A saved quote as its app gives it to one whose form has the tables *asked* for."""
    named = "".join(f"{'&' if at else '?'}table={name}" for at, name in enumerate(asked))
    answer = page.client.get(f"{address(page.priced())}/held{named}", headers=ANA)
    assert answer.status_code == 200, answer.text
    held: dict[str, Any] = answer.json()
    return held


def _price_of(page: Page, held: dict[str, Any]) -> Any:
    drawn = {"form_revision": page.revision, "release": page.release}
    return page.client.post("/api/app/held/price", json={**drawn, "held": held}, headers=ANA)


def test_a_quote_is_given_as_its_database_holds_it_and_priced_from_that(
    page: Page, path: Path
) -> None:
    with sqlite3.connect(path) as raw:
        raw.execute("CREATE TABLE remarks (line INTEGER PRIMARY KEY)")

    held = _given(page, "remarks", "covers")

    assert held["provider"] == "sqlite"
    named = {table["name"] for table in held["tables"]}
    assert named == held["rows"].keys() == {"quote_details", "policy_details", *PRICED}
    assert held["rows"]["policy_details"][0]["exposure"] == 1000.0
    assert held["unread"].keys() == {"remarks"}
    assert held["previous"] is None
    priced = _price_of(page, held)
    assert priced.status_code == 200, priced.text
    assert priced.json()["tables"]["pricing_output"] == [{"premium": 500.0}]


@pytest.mark.parametrize("value", [[], {}, [1], {"__haute_type__": "non_finite_float"}])
@pytest.mark.parametrize("where", ["rows", "changed", "version"])
def test_a_value_no_column_holds_is_refused_as_it_comes_in(
    page: Page, where: str, value: Any
) -> None:
    held = _given(page)
    rows = {**held["rows"], "policy_details": [{"exposure": value}]}
    fine = held["rows"]
    made = {"label": "Q-000001/1", "option": 1, "inputs": rows if where == "version" else fine}
    changed = {"inputs": rows if where == "changed" else fine, "charges": [], "versions": [made]}
    held = {**held, "rows": rows} if where == "rows" else {**held, "previous": changed}

    refused = _price_of(page, held)

    assert refused.status_code == 422, refused.text
    assert "policy_details" in refused.text


@pytest.mark.parametrize("asked", ["release", "form_revision"])
def test_a_quote_of_another_app_is_priced_on_no_other_release_than_the_one_asked_of(
    page: Page, asked: str
) -> None:
    drawn = {"form_revision": page.revision, "release": page.release, asked: "another"}

    refused = page.client.post(
        "/api/app/held/price", json={**drawn, "held": _given(page)}, headers=ANA
    )

    assert refused.status_code == 409, refused.text
    assert "drawn for another release" in refused.text


def test_a_quote_the_form_cannot_open_is_refused_saying_which_column(page: Page) -> None:
    held = _given(page)
    held["rows"]["policy_details"][0]["exposure"] = "ZEBRA"

    refused = _price_of(page, held)

    assert refused.status_code == 422
    assert refused.json()["detail"] == {
        "error_code": "quote_not_opened",
        "message": "The value given for policy_details.exposure is none that DOUBLE holds.",
    }


# ── The store as the app starts ───────────────────────────────────────────


def test_an_app_on_a_database_without_its_forms_tables_starts_with_its_quotes_closed(
    release_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each request past the bound checks again: the bound itself is the gate's to keep.
    monkeypatch.setattr(_workbench_app_store, "RECHECK_SECONDS", 0.0)
    fresh = store_url(tmp_path / "fresh.sqlite")

    with TestClient(create_app(release_dir, store=StoreLocation(TEST, fresh))) as app:
        assert app.get("/health").status_code == 200
        assert app.get("/api/app/form", headers=ANA).status_code == 200
        quotes = app.get("/api/app/release", headers=ANA).json()["quotes"]
        assert (quotes["open"], quotes["error_code"]) == (False, "quote_store_mismatch")
        assert "the table quote_details is missing" in quotes["differences"]
        page = Page(app)
        given = {"provider": "sqlite", "tables": [], "unread": {}, "rows": {}, "previous": None}
        drawn = {"form_revision": page.revision, "release": page.release}
        for refused in (
            app.get("/api/app/quotes", headers=ANA),
            page.create(),
            page.price(VALUES),
            app.get("/api/app/quotes/Q-1/1/held", headers=ANA),
            app.post("/api/app/held/price", json={**drawn, "held": given}, headers=ANA),
        ):
            assert refused.status_code == 503, refused.text
            assert refused.json()["detail"]["error_code"] == "quote_store_mismatch"
        assert (
            not (tmp_path / "fresh.sqlite").exists()
            or sql(tmp_path / "fresh.sqlite", "SELECT name FROM sqlite_master") == []
        )

        # The tables made in SQL open the quotes with no restart.
        _prepared(tmp_path / "fresh.sqlite", release_dir)
        assert app.get("/api/app/release", headers=ANA).json()["quotes"]["open"] is True
        assert page.priced()["reference"]
    # Dev's store is checked as any environment's, and its refusal names dev's database.
    with TestClient(
        create_app(release_dir, store=StoreLocation(DEV, store_url(tmp_path / "dev.sqlite")))
    ) as dev:
        quotes = dev.get("/api/app/release", headers=ANA).json()["quotes"]
        assert (quotes["open"], quotes["error_code"]) == (False, "quote_store_mismatch")
        assert "the table quote_details is missing" in quotes["differences"]
        assert "Change the dev database's tables in SQL" in quotes["message"]


def test_an_app_whose_quote_tables_lag_its_form_lists_its_quotes_and_refuses_a_quote(
    release_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """quote_details fits and a table only a quote reads lacks a column: the list is read,
    and every use of one quote is refused naming that column, until it is put back."""
    monkeypatch.setattr(_workbench_app_store, "RECHECK_SECONDS", 0.0)
    store = tmp_path / "lagging.sqlite"
    url = _prepared(store, release_dir)
    sql(store, "ALTER TABLE policy_details DROP COLUMN exposure")

    with TestClient(create_app(release_dir, store=StoreLocation(DEV, url))) as app:
        quotes = app.get("/api/app/release", headers=ANA).json()["quotes"]
        assert (quotes["open"], quotes["error_code"]) == (False, "quote_store_mismatch")
        assert app.get("/api/app/policies", headers=ANA).status_code == 200
        assert app.get("/api/app/people", headers=ANA).status_code == 200
        for path in ("quotes", "policies/Q-1"):
            assert app.get(f"/api/app/{path}", headers=ANA).status_code == 503
        page = Page(app)
        for refused in (page.create(), page.price(VALUES)):
            assert refused.status_code == 503, refused.text
            detail = refused.json()["detail"]
            assert detail["error_code"] == "quote_store_mismatch"
            assert detail["differences"] == ["policy_details.exposure is missing"]
            assert detail["misfits"] == [
                {"table": "policy_details", "column": "exposure", "problem": "is missing"}
            ]
            assert detail["environment"] == DEV

        # Put back in SQL, a quote is made and priced with no restart.
        sql(store, "ALTER TABLE policy_details ADD COLUMN exposure FLOAT")
        assert page.priced()["reference"]
        assert app.get("/api/app/release", headers=ANA).json()["quotes"]["open"] is True


@pytest.mark.parametrize(
    ("changed", "problem"),
    [
        ("ALTER TABLE policy_details DROP COLUMN exposure", "is missing"),
        # As SQLite is given a type change; the script of a server's alters it in place.
        (
            "ALTER TABLE policy_details RENAME COLUMN exposure TO was; "
            "ALTER TABLE policy_details ADD COLUMN exposure TEXT; "
            "UPDATE policy_details SET exposure = was; "
            "ALTER TABLE policy_details DROP COLUMN was",
            "holds string, not float",
        ),
    ],
    ids=["dropped", "another type"],
)
def test_a_column_changed_under_a_running_app_refuses_its_quotes_and_not_the_list(
    page: Page, path: Path, changed: str, problem: str
) -> None:
    saved = page.priced()
    with sqlite3.connect(path) as raw:
        raw.execute("PRAGMA foreign_keys=OFF")
        raw.executescript(changed)

    refused = page.save(saved)

    assert refused.status_code == 503, refused.text
    detail = refused.json()["detail"]
    assert detail["error_code"] == "quote_store_mismatch"
    assert detail["differences"] == [f"policy_details.exposure {problem}"]
    assert detail["misfits"] == [
        {"table": "policy_details", "column": "exposure", "problem": problem}
    ]
    assert detail["environment"] == TEST
    # Refused until a check finds the tables fit: the quote, and its pricing, as nothing is
    # priced that could not be saved; the list reads quote_details alone and is read.
    opened = page.client.get(address(saved), headers=ANA)
    assert opened.status_code == 503
    assert opened.json()["detail"]["differences"] == detail["differences"]
    assert page.client.get("/api/app/policies", headers=ANA).status_code == 200
    assert page.client.get("/api/app/people", headers=ANA).status_code == 200


def test_a_statement_refused_on_tables_as_checked_is_said_with_an_incident(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(*_args: Any, **_kwargs: Any) -> Any:
        raise OperationalError("SELECT 1", {}, Exception("a trigger refused it"))

    monkeypatch.setattr(QuoteBook, "page", fails)

    with capture_logs() as logs:
        answered = page.client.get("/api/app/quotes", headers=ANA)

    assert answered.status_code == 422, answered.text
    detail = answered.json()["detail"]
    assert detail.startswith("The quote store refused this change")
    assert "the quote's values are kept" in detail
    assert "trigger" not in answered.text
    # The database's own message is logged under the incident the answer names.
    [record] = [log for log in logs if log.get("incident") == incident_in(detail)]
    assert record["database_message"] == "a trigger refused it"
    # The tables still fit: the quotes stay open.
    assert page.client.get("/api/app/release", headers=ANA).json()["quotes"]["open"] is True


def test_a_connection_lost_during_a_save_is_answered_503_and_the_retry_lands_once(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    quote = page.create().json()["quote"]
    body = page.body(quote)
    saving = QuoteBook.commit_save

    def lost(*_args: Any, **_kwargs: Any) -> Any:
        raise OperationalError(
            "INSERT INTO quote_details ...",
            {},
            Exception("server closed the connection unexpectedly"),
            connection_invalidated=True,
        )

    monkeypatch.setattr(QuoteBook, "commit_save", lost)
    answered = page.client.post(f"{address(quote)}/save", json=body, headers=ANA)

    assert answered.status_code == 503, answered.text
    assert answered.json()["detail"] == (
        "The connection to the quote store's database was lost part-way through, so nothing "
        "was saved. Send it again."
    )
    monkeypatch.setattr(QuoteBook, "commit_save", saving)
    retried = page.client.post(f"{address(quote)}/save", json=body, headers=ANA)
    assert retried.status_code == 200, retried.text
    assert retried.json()["quote"]["version"] == quote["version"] + 1


def test_a_save_the_database_ends_for_another_is_run_again_and_lands_once(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two writes at once can each wait for the other, and a database ends one, whole."""
    from mssql_python.exceptions import OperationalError as DriverOperationalError

    quote = page.create().json()["quote"]
    saving, ended = QuoteBook.commit_save, [1]

    def save(book: QuoteBook, *args: Any, **kwargs: Any) -> Any:
        if ended:
            ended.pop()
            raise OperationalError(
                "INSERT INTO vehicles ...",
                {},
                DriverOperationalError(
                    driver_error="Serialization failure",
                    ddbc_error="chosen as the deadlock victim. Rerun the transaction.",
                ),
            )
        return saving(book, *args, **kwargs)

    monkeypatch.setattr(QuoteBook, "commit_save", save)
    saved = page.client.post(f"{address(quote)}/save", json=page.body(quote), headers=ANA)

    assert saved.status_code == 200, saved.text
    assert ended == []
    assert saved.json()["quote"]["version"] == quote["version"] + 1


def test_a_commit_another_program_blocks_says_so_and_leaves_the_quotes_open(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    def busy(*_args: Any, **_kwargs: Any) -> Any:
        raise OperationalError(None, None, sqlite3.OperationalError("database is locked"))

    listing = QuoteBook.page
    monkeypatch.setattr(QuoteBook, "page", busy)
    answered = page.client.get("/api/app/quotes", headers=ANA)

    assert answered.status_code == 409, answered.text
    assert "Another program holds the quote store's file" in answered.json()["detail"]
    monkeypatch.setattr(QuoteBook, "page", listing)
    assert page.client.get("/api/app/release", headers=ANA).json()["quotes"]["open"] is True


# ── Who may change quotes ─────────────────────────────────────────────────


def _principal(*roles: str, role_typ: str | None = "roles") -> str:
    """The principal Azure's authentication passes, holding *roles*."""
    typ = role_typ or "roles"
    payload: dict[str, Any] = {
        "auth_typ": "aad",
        "name_typ": "name",
        "claims": [{"typ": "name", "val": "someone"}, *({"typ": typ, "val": r} for r in roles)],
    }
    if role_typ is not None:
        payload["role_typ"] = role_typ
    return base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")


def test_the_roles_are_read_from_the_principal_azure_passes() -> None:
    assert easy_auth_roles(_principal("Quotes.Edit", "Other")) == {"Quotes.Edit", "Other"}
    custom = _principal("Quotes.Edit", role_typ="http://schemas.example/role")
    assert easy_auth_roles(custom) == {"Quotes.Edit"}
    assert easy_auth_roles(_principal("Quotes.Edit", role_typ=None)) == {"Quotes.Edit"}
    for broken in (
        "not base64!",
        base64.b64encode(b"[]").decode(),
        base64.b64encode(b"{}").decode(),
    ):
        with pytest.raises(ValueError):
            easy_auth_roles(broken)


def test_with_an_edit_role_only_those_holding_it_change_quotes(tmp_path: Path) -> None:
    directory = _write_release(tmp_path / "roles", edit_role="Quotes.Edit")
    editor = {**ANA, EASY_AUTH_PRINCIPAL: _principal("Quotes.Edit")}
    reader = {**JO, EASY_AUTH_PRINCIPAL: _principal("Quotes.Read")}
    original = current_project().root
    try:
        url = _prepared(tmp_path / "roles.sqlite", directory)
        with TestClient(create_app(directory, store=StoreLocation(TEST, url))) as client:
            release = client.get("/api/app/release", headers=reader).json()
            assert (release["edit_role"], release["can_edit"]) == ("Quotes.Edit", False)
            assert client.get("/api/app/release", headers=editor).json()["can_edit"] is True
            body = {
                "operation": "operation-000001",
                "form_revision": release["form_revision"],
                "release": release["id"],
                "values": VALUES,
                "reference": "Q-000001",
            }

            made = client.post("/api/app/quotes", json=body, headers=editor)
            refused = client.post("/api/app/quotes", json=body, headers=reader)
            quote = made.json()["quote"]
            as_reader = client.get(address(quote), headers=reader).json()["quote"]
            page = client.get("/api/app/policies/Q-000001", headers=reader).json()
            assert page["entries"][0]["blocked_actions"] == as_reader["blocked_actions"]
            assert "edit role" in as_reader["blocked_actions"]["duplicate"]
            assert "duplicate" not in quote["blocked_actions"]
            # Every route that writes refuses a reader, each by its own check.
            writes = {
                "save": {**body, "operation": "operation-000002", "version": 1, "shown": None},
                "note": {"note": "Call the broker"},
                "assignee": {"version": 1, "assignee": "jo@example.com"},
                "archive": {"version": 1},
                "restore": {"version": 1},
                "final": {"version": 1},
                "reopen": {"version": 1, "reason": "Broker asked"},
                "amend": {
                    **body,
                    "operation": "operation-000003",
                    "version": 1,
                    "effective_date": "2027-01-01",
                },
            }
            changes = [
                client.post(f"{address(quote)}/{path}", json=json, headers=reader)
                for path, json in writes.items()
            ]
            changes.append(client.get(f"{address(quote)}/amend", headers=reader))
            changes += [
                client.post(f"/api/app/policies/Q-000001/{path}", json=json, headers=reader)
                for path, json in (
                    ("archive", None),
                    ("restore", {"entries": [{"option": 1, "version": 1}]}),
                )
            ]
            # A reader prices the quote as it is shown, under its reference and option.
            shown = {k: body[k] for k in ("form_revision", "release")}
            priced = client.post(
                "/api/app/price", json={**shown, "values": made.json()["values"]}, headers=reader
            )

            assert made.status_code == 200
            for each in (refused, *changes):
                assert each.status_code == 403
                assert each.json()["detail"]["error_code"] == "quote_read_only"
            activity = client.get(f"{address(quote)}/activity", headers=reader).json()
            assert [entry["action"] for entry in activity["entries"]] == ["created"]
            assert client.get("/api/app/quotes", headers=reader).status_code == 200
            assert priced.status_code == 200
            for headers in (ANA, {**ANA, EASY_AUTH_PRINCIPAL: "%%%"}):
                unread = client.get("/api/app/release", headers=headers)
                assert unread.status_code == 401
                assert EASY_AUTH_PRINCIPAL in unread.json()["detail"]
    finally:
        use_project(original)


#: Where ``haute app serve`` is reached on the analyst's machine.
LOOPBACK = "http://127.0.0.1:8001"


@pytest.fixture()
def dev_url(release_dir: Path, tmp_path: Path) -> str:
    return _prepared(tmp_path / "dev.sqlite", release_dir)


def _quotes_kept(url: str, release_dir: Path) -> int:
    _, spec, _ = read_release(release_dir)
    with open_book(url, spec, environment=DEV, haute_version="9.9.9") as book:
        return len(book.page().quotes)


def test_serving_locally_refuses_another_host_and_forwarded_requests(
    release_dir: Path, dev_url: str
) -> None:
    app = create_app(
        release_dir, local_principal="ana@example.com", store=StoreLocation(DEV, dev_url)
    )
    foreign = {"host": "rebound.example:8001"}
    # A page of a site whose name resolves to the analyst's machine: the browser calls its
    # requests the page's own.
    rebound = {**foreign, "origin": "http://rebound.example:8001", "sec-fetch-site": "same-origin"}
    forwarded = ({"x-forwarded-for": "203.0.113.9"}, {"forwarded": "for=203.0.113.9"})
    with TestClient(app, base_url=LOOPBACK) as client:
        page = Page(client)
        priced = {"form_revision": page.revision, "release": page.release, "values": VALUES}
        for headers in (foreign, rebound, *forwarded):
            answers = [
                client.get("/health", headers=headers),
                client.get("/api/app/release", headers=headers),
                client.get("/api/app/form", headers=headers),
                client.get("/api/app/quotes", headers=headers),
                client.post("/api/app/price", json=priced, headers=headers),
                page.create(headers=headers),
            ]
            assert [answer.status_code for answer in answers] == [400] * 6, headers
            assert not any("ana@example.com" in answer.text for answer in answers)
        assert _quotes_kept(dev_url, release_dir) == 0

        for host in ("127.0.0.1:8001", "localhost:8001"):
            own = {"host": host}
            release = client.get("/api/app/release", headers=own)
            assert release.json()["principal"] == "ana@example.com", host
            made = page.create(headers=own)
            assert made.status_code == 200, made.text
            values = made.json()["values"]
            price = client.post("/api/app/price", json={**priced, "values": values}, headers=own)
            assert price.status_code == 200, price.text
            saved = page.save(made.json()["quote"], headers=own)
            assert saved.status_code == 200, saved.text
        assert _quotes_kept(dev_url, release_dir) == 2


def test_serving_locally_as_a_reader_changes_no_quote(release_dir: Path, dev_url: str) -> None:
    app = create_app(
        release_dir,
        local_principal="ana@example.com",
        store=StoreLocation(DEV, dev_url),
        local_reader=True,
    )
    with TestClient(app, base_url=LOOPBACK) as client:
        release = client.get("/api/app/release").json()
        refused = client.post(
            "/api/app/quotes",
            json={
                "operation": "operation-000001",
                "form_revision": release["form_revision"],
                "release": release["id"],
                "values": VALUES,
                "reference": "Q-000001",
            },
        )

    assert release["can_edit"] is False
    assert refused.status_code == 403


# ── The commands ──────────────────────────────────────────────────────────


def test_no_log_or_answer_of_the_app_names_where_its_database_is(
    page: Page, path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    quote = page.priced()
    answers = [
        page.client.get("/api/app/release", headers=ANA),
        page.client.get("/api/app/quotes", headers=ANA),
        page.client.get(address(quote), headers=ANA),
        page.client.get(f"{address(quote)}/activity", headers=ANA),
        page.save(quote),
        page.client.get("/api/app/quotes/nope/1", headers=ANA),
    ]

    seen = [answer.text for answer in answers] + [record.getMessage() for record in caplog.records]
    assert not [text for text in seen if str(path.parent) in text or path.name in text]


def test_a_hosted_app_opens_the_store_of_the_environment_the_host_names(
    release_dir: Path, path: Path, url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Named by no environment, the app keeps no quotes, and reads nothing of the store's.
    monkeypatch.delenv(ENVIRONMENT_ENV, raising=False)
    assert hosted_store(release_dir) is None

    monkeypatch.setenv(ENVIRONMENT_ENV, TEST)
    monkeypatch.setenv("HAUTE_STORE_DATABASE", str(path))
    store = hosted_store(release_dir)
    assert store == StoreLocation(TEST, url)
    with TestClient(create_app(release_dir, store=store)) as client:
        assert client.get("/api/app/release", headers=ANA).json()["quotes"]["open"] is True
        # What the release declares of its environments is no answer of the app's.
        assert "environments" not in client.get("/api/app/release", headers=ANA).json()

    monkeypatch.setenv(ENVIRONMENT_ENV, "prod")
    with pytest.raises(QuoteStoreEnvironmentError, match="'prod'.*declares test"):
        hosted_store(release_dir)
    # As the release's entry point passes it, the app starts with its quotes closed.
    with TestClient(create_app(release_dir, store=partial(hosted_store, release_dir))) as app:
        quotes = app.get("/api/app/release", headers=ANA).json()["quotes"]
        assert (quotes["open"], quotes["error_code"]) == (False, "quote_store_environment")
        assert "'prod'" in quotes["message"] and "declares test" in quotes["message"]

    # A URL its engine cannot open starts the app closed too, the URL said nowhere.
    monkeypatch.setenv(ENVIRONMENT_ENV, TEST)
    monkeypatch.delenv("HAUTE_STORE_DATABASE")
    for unfit in ("sqlite://hidden-db/quotes.sqlite", "sqlite://hidden-db:bad/quotes.sqlite"):
        monkeypatch.setenv("HAUTE_STORE_URL", unfit)
        with TestClient(create_app(release_dir, store=partial(hosted_store, release_dir))) as app:
            answered = app.get("/api/app/release", headers=ANA)
            assert answered.json()["quotes"]["error_code"] == "quote_store_environment"
            assert "hidden" not in answered.text


def test_a_release_carries_the_environments_its_project_declares(release_dir: Path) -> None:
    release, _, _ = read_release(release_dir)

    assert release.environments == {TEST: {"provider": "sqlite"}}
    assert [each.name for each in release.store_environments()] == [TEST]
