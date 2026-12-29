"""Two real underwriter apps, production's and staging's, serving releases of different forms on
SQLite stores, reached as ``haute app impact`` reaches hosted apps: the host signs each request
in, as Azure's built-in authentication does, and the transport answers as ``fetch`` does."""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any

import pytest
from fastapi.testclient import TestClient

from haute._project_context import current_project
from haute._quote_store import StoreLocation, store_url
from haute._types import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
from haute._workbench_app import EASY_AUTH_NAME, create_app, read_release, write_release
from haute._workbench_config import StoreEnvironment
from haute._workbench_form import FormSpec, with_own_tables
from haute._workbench_rollout import AppState, HttpAnswer, _recorded
from haute._workbench_tables import output_tables, pipeline_tables
from haute.deploy._utils import shipped_graph
from tests._project import use_project
from tests._store_servers import Target
from tests._workbench_helpers import with_amounts
from tests.test_quote_store_compare import exported

#: The hosted environment each release declares, whose store its app opens.
TEST = "test"
PROD = "motor-prod.example.azurecontainerapps.io"
STAGING = "motor-staging.example.azurecontainerapps.io"
#: Who the host signs the CI service principal's requests in as.
SIGNED_IN = {EASY_AUTH_NAME: "ci@example.com"}
DETAILS = {"quote_name": "Fleet", "insured": "Acme", "inception_date": "2026-11-01"}


def column(name: str, type_: str = "str") -> dict[str, Any]:
    return {"name": name, "type": type_}


def form_of(
    policy: list[dict[str, Any]],
    pricing: list[dict[str, Any]],
    *others: dict[str, Any],
) -> dict[str, Any]:
    """A form of a policy's inputs and its price, and of any *others* of its tables."""
    spec = {
        "version": 1,
        "name": "motor",
        "schema": {
            "tables": [
                {"name": "policy_details", "inputs": policy},
                {"name": "pricing_output", "outputs": pricing},
                *others,
            ]
        },
        "pages": [
            {
                "id": "p",
                "title": "Sheet 1",
                "width": 1280,
                "sections": [{"id": "s", "title": "s", "height": 120, "widgets": []}],
            }
        ],
        "sample": {},
    }
    return with_own_tables(FormSpec.model_validate(spec)).model_dump(mode="json", by_alias=True)


#: Production keeps a note and takes the vehicles as text, pricing half the exposure.
PROD_FORM = form_of(
    [column("state"), column("exposure", "float"), column("vehicles"), column("note")],
    [column("premium", "float")],
)
PROD_CODE = "df = policy_details_input.select(premium=pl.col('exposure') / 2)"
#: Staging drops the note, adds an age, takes the vehicles as a number and prices a quarter
#: of the exposure, with a fee beside the premium.
STAGING_FORM = form_of(
    [
        column("state"),
        column("exposure", "float"),
        column("vehicles", "int"),
        column("age", "int"),
    ],
    [column("premium", "float"), column("fee", "float")],
)
STAGING_CODE = "df = policy_details_input.select(premium=pl.col('exposure') / 4, fee=pl.lit(25.0))"


def amounts_code(premium: str, fee: str = "0.0") -> str:
    """What fills ``transaction_details`` with a *premium* of a column of the policy's, for a
    pipeline that also reads the day whose rates price it."""
    return (
        "df = policy_details_input.join(transaction_details_input, "
        "on=['quote_reference', 'quote_option'], how='left', validate='1:1').select("
        f"full_term_premium={premium}, fee=pl.lit({fee}))"
    )


def _node(nid: str, node_type: NodeType, config: dict[str, Any]) -> GraphNode:
    return GraphNode(id=nid, data=NodeData(label=nid, nodeType=node_type, config=config))


def _graph(spec: dict[str, Any], code: str, amounts: str) -> PipelineGraph:
    """*spec*'s policy priced by *code*, and what it charges by *amounts*, which takes what the
    entry is, and any other of the tables, where it reads it."""
    form = FormSpec.model_validate(spec)
    graph = PipelineGraph(
        nodes=[
            _node(
                "request",
                NodeType.WORKBENCH_INPUT,
                {
                    "tables": [t.model_dump(mode="json") for t in pipeline_tables(form)],
                    "sample": {},
                },
            ),
            _node("priced", NodeType.POLARS, {"code": code}),
            _node(
                "response",
                NodeType.WORKBENCH_OUTPUT,
                {"tables": [t.model_dump(mode="json") for t in output_tables(form)]},
            ),
        ],
        edges=[
            # Each side's port: the table's name and its side.
            GraphEdge(
                id="e1", source="request", target="priced", sourceHandle="policy_details_input"
            ),
            GraphEdge(
                id="e2", source="priced", target="response", targetHandle="pricing_output_output"
            ),
        ],
    )
    ports = [table.port for table in pipeline_tables(form) if table.name != "policy_details"]
    read = [port for port in ports if port in amounts]
    return with_amounts(graph, "request", "policy_details_input", *read, code=amounts)


def written_release(
    directory: Path, spec: dict[str, Any], code: str, amounts: str | None = None
) -> Path:
    """A release of *spec* priced by *code*, as a build writes one in *directory*, charging
    half the exposure unless *amounts* says otherwise."""
    directory.mkdir()
    manifest = {
        "haute_version": "9.9.9",
        "pipeline_name": "motor",
        "created_at": "2026-11-01T09:00:00+00:00",
        "created_by": "analyst",
        "input_node_ids": ["request"],
        "output_node_id": "response",
        "output_fields": None,
        "artifacts": {},
        "pruned_graph": shipped_graph(
            _graph(spec, code, amounts or amounts_code("pl.col('exposure') / 2"))
        ),
    }
    (directory / "deploy_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    write_release(
        directory,
        FormSpec.model_validate(spec),
        "azure-container-apps",
        runtime=[],
        environments=(StoreEnvironment(TEST, "sqlite"),),
    )
    return directory


def client_of(directory: Path, store: Path) -> TestClient:
    """The app of the release in *directory*, on the store at *store*, made of its form's tables
    where there is none."""
    target = Target("sqlite", store_url(store))
    if not store.exists():
        target.make(read_release(directory)[1])
    return TestClient(create_app(directory, store=StoreLocation(TEST, target.url)))


class Host:
    """A Container App as the impact reads it, its release recorded."""

    def __init__(self, address: str) -> None:
        self.address = address

    def state(self) -> AppState:
        tags = {"haute-image": "img@sha256:" + "0" * 64, "haute-release": "r", "haute-commit": "c"}
        return AppState(
            single_revision=True,
            images=(),
            address=self.address,
            latest_revision=None,
            active_revisions=(),
            client_id=self.address,
            tag_names=frozenset(tags),
            recorded=_recorded(tags),
        )

    def token(self, client_id: str) -> str:
        return f"token-for-{client_id}"


@dataclass(frozen=True)
class Release:
    """What an app serves: a form, the pipeline's code for its price and for what it charges."""

    form: dict[str, Any]
    code: str
    amounts: str | None = None


class TwoApps:
    """Production's app and staging's, each of its *Release*, entered as a context;
    ``final_quote`` saves a final quote on production through its routes, ``actioned_change`` an
    MTA of a bound one, and ``release`` gives production another release."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        production: Release | None = None,
        staging: Release | None = None,
    ) -> None:
        self._tmp = tmp_path
        self._releases = {
            "prod": production or Release(PROD_FORM, PROD_CODE),
            "staging": staging
            or Release(STAGING_FORM, STAGING_CODE, amounts_code("pl.col('exposure') / 4")),
        }
        self._monkeypatch = monkeypatch
        self._root = current_project().root
        #: The releases production has had since its first.
        self._made = 0
        self.prod_host = Host(PROD)
        self.staging_host = Host(STAGING)

    def __enter__(self) -> TwoApps:
        use_project(self._tmp)
        prod, staging = (
            written_release(self._tmp / name, served.form, served.code, served.amounts)
            for name, served in self._releases.items()
        )
        self.prod = client_of(prod, self._tmp / "prod.sqlite").__enter__()
        self.staging = client_of(staging, self._tmp / "staging.sqlite").__enter__()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.staging.__exit__(kind, error, trace)
        self.prod.__exit__(kind, error, trace)
        use_project(self._root)

    def release(self, served: Release) -> None:
        """Production given the release *served*: its store's tables brought to its form by the
        script the Workbench exports, and its app started again."""
        self.prod.__exit__(None, None, None)
        store = self._tmp / "prod.sqlite"
        target, form = Target("sqlite", store_url(store)), FormSpec.model_validate(served.form)
        target.script(exported(target, form))
        self._made += 1
        directory = self._tmp / f"prod-{self._made}"
        written_release(directory, served.form, served.code, served.amounts)
        self.prod = client_of(directory, store).__enter__()

    def _drawn(self) -> dict[str, Any]:
        release = self.prod.get("/api/app/release", headers=SIGNED_IN).json()
        return {"form_revision": release["form_revision"], "release": release["id"]}

    def _sent(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        """*body* sent to production's app as an underwriter's page sends it, and its answer."""
        answer = self.prod.post(path, json=body, headers=SIGNED_IN)
        assert answer.status_code == 200, answer.text
        answered: dict[str, Any] = answer.json()
        return answered

    def final_quote(
        self,
        reference: str,
        *,
        vehicles: str,
        note: str,
        bound: bool = False,
        **others: list[dict[str, str]],
    ) -> None:
        """A quote saved priced on production and marked final, and *bound* when asked, as an
        underwriter makes one, its *others* the rows of the form's other tables."""
        values = {
            "policy_details": [
                {"state": "NY", "exposure": "1000", "vehicles": vehicles, "note": note}
            ],
            "quote_details": [{**DETAILS, "expiry_date": "2027-10-31"}],
            **others,
        }
        made = self._saved(reference, values, 500.0, {"reference": reference})
        address = f"/api/app/quotes/{urllib.parse.quote(reference, safe='')}/1"
        final = self._sent(f"{address}/final", {"version": made["version"]})
        if bound:
            version = final["quote"]["version"]
            self._sent(f"{address}/bind", {"operation": f"bind-{reference}", "version": version})

    def _saved(
        self,
        reference: str,
        values: dict[str, Any],
        premium: float | None,
        named: dict[str, Any],
    ) -> dict[str, Any]:
        """A quote made of *values* as *named* says and saved with the *premium* shown, none on a
        cancellation, which nothing prices."""
        what = "make"
        if "source" in named:
            what = "{relation}-of-{option}".format(**named["source"])
        made = self._sent(
            "/api/app/quotes",
            {"operation": f"{what}-{reference}", "values": values, **named, **self._drawn()},
        )["quote"]
        address = f"/api/app/quotes/{urllib.parse.quote(reference, safe='')}/{made['option']}"
        body = {
            "operation": f"{what}-save-{reference}",
            "version": made["version"],
            "values": values,
            "shown": {} if premium is None else {"pricing_output": [{"premium": premium}]},
        }
        saved: dict[str, Any] = self._sent(f"{address}/save", {**body, **self._drawn()})["quote"]
        return saved

    def actioned_change(
        self,
        reference: str,
        option: int = 1,
        effective: str = "2027-03-01",
        exposure: str = "1600",
    ) -> None:
        """An MTA of the version *reference*/*option* of a policy that makes its exposure
        *exposure*, and nothing else, from the day it is *effective*, saved priced on production
        and actioned."""
        entry = {"effective_date": effective, "rates_basis": "Inception"}
        self._actioned(reference, option, "mta", entry, float(exposure) / 2, exposure=exposure)

    def shown(self, reference: str, option: int) -> dict[str, Any]:
        """The quote *reference*/*option* priced on production as a page that opens it shows it."""
        address = f"/api/app/quotes/{urllib.parse.quote(reference, safe='')}/{option}"
        opened = self.prod.get(address, headers=SIGNED_IN).json()
        body: dict[str, Any] = {"values": opened["values"], **self._drawn()}
        if opened["quote"]["source_reference"] is not None:
            body["entry"] = {"reference": reference, "option": option}
        return self._sent("/api/app/price", body)

    def cancelled(self, reference: str, option: int) -> None:
        """A cancellation of the version *reference*/*option* of a policy, with a fee, saved on
        production and actioned."""
        entry = {"effective_date": "2027-05-01", "cancellation_reason": "Sold", "fee": "20"}
        self._actioned(reference, option, "cancellation", entry, None)

    def _actioned(
        self,
        reference: str,
        option: int,
        relation: str,
        entry: dict[str, Any],
        premium: float | None,
        **changed: str,
    ) -> None:
        """A change of the version *reference*/*option* made on production as the *relation* it
        is, with *entry* in its ``transaction_details`` and the policy's details *changed*, saved
        at the *premium* shown and actioned."""
        address = f"/api/app/quotes/{urllib.parse.quote(reference, safe='')}"
        opened = self.prod.get(f"{address}/{option}", headers=SIGNED_IN).json()
        values = {
            **opened["values"],
            "transaction_details": [entry],
            "policy_details": [{**opened["values"]["policy_details"][0], **changed}],
        }
        source = {
            "reference": reference,
            "option": option,
            "relation": relation,
            "content_version": opened["quote"]["content_version"],
        }
        saved = self._saved(reference, values, premium, {"source": source})
        body = {"operation": f"action-{reference}-{saved['option']}", "version": saved["version"]}
        self._sent(f"{address}/{saved['option']}/action", body)

    def _client_for(self, url: str, headers: Mapping[str, str]) -> tuple[TestClient, str]:
        parts = urllib.parse.urlsplit(url)
        assert headers["Authorization"] == f"Bearer token-for-{parts.netloc}"
        client = {PROD: self.prod, STAGING: self.staging}[parts.netloc]
        return client, parts.path + (f"?{parts.query}" if parts.query else "")

    @staticmethod
    def _answer(response: Any) -> HttpAnswer:
        return HttpAnswer(
            response.status_code,
            response.content,
            response.headers.get("location"),
            response.headers.get("retry-after"),
        )

    def get(self, url: str, headers: Mapping[str, str]) -> HttpAnswer:
        client, path = self._client_for(url, headers)
        return self._answer(client.get(path, headers=SIGNED_IN, follow_redirects=False))

    def send(self, url: str, headers: Mapping[str, str], body: bytes) -> HttpAnswer:
        client, path = self._client_for(url, headers)
        sent = {**SIGNED_IN, "Content-Type": headers.get("Content-Type", "application/json")}
        return self._answer(client.post(path, content=body, headers=sent))
