"""The underwriter app (specs/workbench): a release written beside a deploy's bundle, and the
app serving it, signed in by its host and pricing through the release's pipeline."""

from __future__ import annotations

import copy
import json
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

import haute._workbench_app as workbench_app
from haute import _sign_in_waits
from haute._execution_admission import ExecutionAdmissionError
from haute._project_context import ProjectContext, ProjectContextMiddleware, current_project
from haute._quote_store import StoreLocation, store_url
from haute._types import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
from haute._workbench_app import (
    APP_ENTRY,
    EASY_AUTH_NAME,
    WorkbenchAppError,
    build_release,
    create_app,
    read_release,
    write_release,
)
from haute._workbench_app_store import NO_ENVIRONMENT
from haute._workbench_form import (
    FormSpec,
    OptionsSource,
    WorkbenchFormError,
    form_revision,
    with_own_tables,
)
from haute._workbench_params import ParamFileError
from haute.deploy._lock import uv_command as real_uv_command
from haute.deploy._utils import shipped_graph
from haute.errors import DeployError, RequestRefusedError
from haute.execution import ExecutionProfile
from tests._failure_assertions import incident_in
from tests._git_helpers import git_run, init_repo
from tests._project import use_project
from tests._store_servers import Target
from tests._workbench_helpers import form_files, form_table, write_files
from tests.test_sign_in_waits import told_to_stop_while_serving
from tests.test_workbench_routes import POLICY, PRICING, form

FORM = with_own_tables(
    FormSpec.model_validate(
        form(POLICY, PRICING, sample={"policy_details": [{"state": "NY", "exposure": "1000"}]})
    )
).model_dump(by_alias=True, mode="json")
#: A quote of the store's, as the app's page sends it: its identity in quote_details.
VALUES = {
    "policy_details": [{"state": "NY", "exposure": "$1,000"}],
    "quote_details": [{"quote_reference": "A-1", "quote_option": "1"}],
}
SIGNED_IN = {EASY_AUTH_NAME: "uw@example.com"}
#: Where ``haute app serve`` is reached: served so, the app takes a loopback host alone.
LOOPBACK = "http://127.0.0.1:8001"
#: The environment ``haute app serve`` keeps its quotes in.
DEV = "dev"


#: The runtime a test release prices on, as a build reads it from the installed versions.
RUNTIME = ["polars==1.0.0", "pydantic==2.0.0"]


def _node(nid: str, node_type: NodeType, config: dict[str, Any]) -> GraphNode:
    return GraphNode(id=nid, data=NodeData(label=nid, nodeType=node_type, config=config))


def _graph() -> PipelineGraph:
    """The policy priced: half its exposure, in the pricing table."""
    policy = {
        "name": "policy_details",
        "side": "input",
        "port": "policy_details_input",
        "rows": "one",
        "columns": [{"name": "state", "type": "str"}, {"name": "exposure", "type": "float"}],
        "reference": None,
    }
    pricing = {
        "name": "pricing_output",
        "side": "output",
        "port": "pricing_output_output",
        "rows": "one",
        "columns": [{"name": "premium", "type": "float"}],
        "reference": None,
    }
    return PipelineGraph(
        nodes=[
            _node("request", NodeType.WORKBENCH_INPUT, {"tables": [policy], "sample": {}}),
            _node(
                "priced",
                NodeType.POLARS,
                {"code": "df = policy_details_input.select(premium=pl.col('exposure') / 2)"},
            ),
            _node("response", NodeType.WORKBENCH_OUTPUT, {"tables": [pricing]}),
        ],
        edges=[
            GraphEdge(
                id="e1", source="request", target="priced", sourceHandle="policy_details_input"
            ),
            GraphEdge(
                id="e2", source="priced", target="response", targetHandle="pricing_output_output"
            ),
        ],
    )


@pytest.fixture()
def release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A release directory holding a bundle as a deploy writes it; call it with a host. The
    app sets the project root to the release; the root is put back after."""
    original = current_project().root
    use_project(tmp_path)

    def build(host: str | None = "azure-container-apps", spec: dict[str, Any] = FORM) -> Path:
        directory = tmp_path / "release"
        directory.mkdir(exist_ok=True)
        manifest = {
            "haute_version": "9.9.9",
            "pipeline_name": "motor",
            "created_at": "2026-10-12T09:00:00+00:00",
            "created_by": "analyst",
            "input_node_ids": ["request"],
            "output_node_id": "response",
            "output_fields": None,
            "artifacts": {},
            "pruned_graph": shipped_graph(_graph()),
        }
        (directory / "deploy_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        write_release(directory, FormSpec.model_validate(spec), host, runtime=RUNTIME)
        return directory

    yield build
    use_project(original)


def _made(path: Path, directory: Path) -> str:
    """The URL of a SQLite store at *path* holding the tables of the form of the release in
    *directory*, made from the SQL Haute writes, as the people who own a database make them."""
    store = Target("sqlite", store_url(path))
    store.make(read_release(directory)[1])
    return store.url


def _store(directory: Path) -> StoreLocation:
    """Dev's store for the release in *directory*, its tables the release's form's, so the
    app's quotes are open."""
    return StoreLocation(DEV, _made(directory.parent / "store.sqlite", directory))


def _client(directory: Path, **options: Any) -> TestClient:
    """The app serving the release in *directory*, its quotes open on dev's store unless
    *options* name another store, or none."""
    base_url = LOOPBACK if "local_principal" in options else "http://testserver"
    options.setdefault("store", _store(directory))
    return TestClient(create_app(directory, **options), base_url=base_url)


def _price(
    client: TestClient, values: dict[str, Any] = VALUES, revision: str = "", release_id: str = ""
) -> Any:
    revision = revision or client.get("/api/app/form", headers=SIGNED_IN).json()["revision"]
    release_id = release_id or client.get("/api/app/release", headers=SIGNED_IN).json()["id"]
    return client.post(
        "/api/app/price",
        json={"form_revision": revision, "release": release_id, "values": values},
        headers=SIGNED_IN,
    )


def test_the_app_prices_a_quote_in_memory_with_no_settings_to_say_so(
    release: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deployed app's project is its release, which holds no pipeline settings: a request
    of one quote is admitted to keep its frames in memory all the same, so a Python scan
    under it (Optimiser Apply's ratebook, say) stages nothing on disk."""
    admit = workbench_app.admit_deploy_execution
    admitted: list[bool] = []

    def recording(**kwargs: Any) -> Any:
        context = admit(**kwargs)
        admitted.append(context.in_memory)
        return context

    monkeypatch.setattr(workbench_app, "admit_deploy_execution", recording)
    directory = release()

    priced = _price(_client(directory))

    assert not (directory / ".haute" / "pipeline-settings.json").exists()
    assert priced.status_code == 200, priced.text
    assert admitted == [True]


# ── The release ───────────────────────────────────────────────────────────


def test_a_release_holds_the_form_without_its_sample_what_it_is_and_its_entry(release: Any) -> None:
    directory = release()

    shipped, spec, manifest = read_release(directory)

    assert spec.sample == {}
    assert [table.name for table in spec.data_schema.tables][2] == "policy_details"
    assert shipped.form_revision == form_revision((directory / "form.json").read_bytes())
    assert (shipped.pipeline_name, shipped.haute_version) == ("motor", "9.9.9")
    assert shipped.created_at == "2026-10-12T09:00:00+00:00"
    assert shipped.host == "azure-container-apps"
    assert manifest["output_node_id"] == "response"
    assert (directory / "app.py").read_text(encoding="utf-8") == APP_ENTRY


def test_the_release_id_is_taken_from_the_form_and_the_bundle(release: Any, tmp_path: Path) -> None:
    first = read_release(release())[0].id
    directory = tmp_path / "release"

    def rebuilt(runtime: list[str] = RUNTIME, **changes: Any) -> str:
        manifest_path = tmp_path / "release" / "deploy_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.update(changes)
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        return write_release(directory, FormSpec.model_validate(FORM), None, runtime=runtime).id

    # Built again later, by someone else, from another checkout and for another target, the
    # same project is the same release.
    assert (
        rebuilt(
            created_at="2026-10-13T09:00:00+00:00",
            created_by="other",
            pipeline_file="C:/elsewhere/main.py",
            target="container",
        )
        == first
    )

    # The sample is not shipped, so a different sample is the same release too.
    assert read_release(release(spec={**FORM, "sample": {}}))[0].id == first

    renamed = {**FORM, "name": "renamed"}
    assert read_release(release(spec=renamed))[0].id != first

    # Where the pipeline's file sat on the machine that built it prices nothing.
    graph = shipped_graph(_graph())
    here = rebuilt(pruned_graph={**graph, "source_file": "C:/checkouts/one/main.py"})
    assert rebuilt(pruned_graph={**graph, "source_file": "D:/two/main.py"}) == here == first

    # Nor do where its nodes sit on the canvas, a node's description, an edge's canvas id or
    # the order the nodes are listed in.
    laid_out = copy.deepcopy(graph)
    for node in laid_out["nodes"]:
        node["position"] = {"x": 999.0, "y": -40.0}
        node["data"]["description"] = "moved"
    for edge in laid_out["edges"]:
        edge["id"] = f"redrawn-{edge['id']}"
    laid_out["nodes"].reverse()
    assert rebuilt(pruned_graph=laid_out) == first
    # A node's config does.
    reconfigured = copy.deepcopy(graph)
    first_node = reconfigured["nodes"][0]["data"]
    first_node["config"] = {**first_node["config"], "changed": True}
    assert rebuilt(pruned_graph=reconfigured) != first
    rebuilt(pruned_graph=graph)

    # Another runtime under the same versions of everything else is another release.
    assert rebuilt(runtime=["polars==9.9.9"]) != first

    # A model retrained under the same name is another release.
    release()
    model = tmp_path / "release" / "artifacts" / "model.cbm"
    model.parent.mkdir()
    model.write_bytes(b"trained")
    trained = rebuilt(artifacts={"model": "artifacts/model.cbm"})
    model.write_bytes(b"retrained")
    retrained = rebuilt()
    assert retrained not in (first, trained)

    # So is a helper of the utility code edited under the same name.
    helper = tmp_path / "release" / "utility.py"
    helper.write_text("RATE = 1\n", encoding="utf-8")
    helped = rebuilt()
    helper.write_text("RATE = 2\n", encoding="utf-8")
    assert rebuilt() not in (retrained, helped)


@pytest.mark.parametrize(
    ("file", "content", "said"),
    [
        ("release.json", "[]", "The release's release.json is not a release: it is not a JSON"),
        ("release.json", '{"id": "x"}', "The release's release.json is not a release:"),
        (
            "form.json",
            '{"name": "x"}',
            "The release's form.json is not a form: pages: Field required",
        ),
        (
            "deploy_manifest.json",
            '{"pruned_graph": {}}',
            "The release's deploy_manifest.json is not a bundle's manifest: it has no "
            "input_node_ids, output_node_id, artifacts",
        ),
        ("deploy_manifest.json", "[]", "it has no pruned_graph, input_node_ids"),
    ],
)
def test_a_release_that_is_not_one_says_which_file_and_why(
    release: Any, file: str, content: str, said: str
) -> None:
    directory = release()
    (directory / file).write_text(content, encoding="utf-8")

    with pytest.raises(WorkbenchAppError) as refused:
        read_release(directory)

    assert said in refused.value.message


def test_the_app_reads_what_the_pipeline_ships_from_the_release(release: Any) -> None:
    """Every request runs in the release's project, whatever the caller's: the outermost
    middleware installs it."""
    directory = release()

    app = create_app(directory)

    outermost = app.user_middleware[0]
    assert outermost.cls is ProjectContextMiddleware
    assert outermost.kwargs["context"] == ProjectContext.at(directory)


def test_the_app_offers_underwriters_no_project_files(release: Any) -> None:
    """The Files panels are the analysts', in haute serve; the app has no such route."""
    app = create_app(release())

    paths = {getattr(route, "path", "") for route in app.routes}

    assert not {path for path in paths if path.startswith(("/api/project-files", "/api/files"))}


# ── Sign-in ───────────────────────────────────────────────────────────────


def test_ctrl_c_ends_a_sign_in_the_app_waits_for(
    release: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``haute app serve`` may wait for the analyst's sign-in to dev's database."""
    monkeypatch.setattr(_sign_in_waits, "_stopping", False)
    app = create_app(release(host=None), local_principal="analyst@example.com")

    assert told_to_stop_while_serving(app) == [signal.SIGINT]


def test_the_health_check_answers_without_sign_in(release: Any) -> None:
    directory = release(host=None)

    answered = _client(directory).get("/health")

    assert answered.status_code == 200
    assert answered.json() == {"status": "ok", "release": read_release(directory)[0].id}


def test_the_health_check_names_the_revision_azure_runs_the_app_as(
    release: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rollout asks the app's health until the revision it made answers, since the revision
    before it answers until Azure's switch: on Azure Container Apps the app says which one
    it runs as, read once as the app is made."""
    directory = release()
    monkeypatch.setenv("CONTAINER_APP_REVISION", " motor--h261101120000000001 ")
    client = _client(directory)
    # A revision's name never changes while it runs: what is read later is not asked.
    monkeypatch.setenv("CONTAINER_APP_REVISION", "motor--another")

    assert client.get("/health").json() == {
        "status": "ok",
        "release": read_release(directory)[0].id,
        "revision": "motor--h261101120000000001",
    }


@pytest.mark.parametrize("host", ["azure-container-apps", None])
def test_the_health_check_names_no_revision_where_the_host_gives_none(
    release: Any, monkeypatch: pytest.MonkeyPatch, host: str | None
) -> None:
    directory = release(host=host)
    if host is None:
        # Another host's variable is not this app's revision.
        monkeypatch.setenv("CONTAINER_APP_REVISION", "motor--elsewhere")
    else:
        monkeypatch.delenv("CONTAINER_APP_REVISION", raising=False)

    assert _client(directory).get("/health").json() == {
        "status": "ok",
        "release": read_release(directory)[0].id,
    }


def test_the_rollouts_forged_principal_is_one_the_app_accepts(release: Any) -> None:
    """``haute app rollout``'s check sends a whole principal, unsigned, which a host's sign-in
    must refuse: the app itself accepts it when it reaches it unchanged, its roles read under
    an edit role, so a host letting it through is caught (specs/workbench, Control flow 35)."""
    from haute._workbench_rollout import forged_principal

    directory = release()
    write_release(
        directory,
        FormSpec.model_validate(FORM),
        "azure-container-apps",
        "Quotes.Edit",
        runtime=RUNTIME,
    )
    client = _client(directory)

    answered = client.get("/api/app/release", headers=forged_principal())

    assert answered.status_code == 200, answered.text
    assert answered.json()["principal"] == "haute-rollout-check"
    assert answered.json()["can_edit"] is False
    # A name alone would not do: under an edit role the app wants the principal's roles.
    partial = {EASY_AUTH_NAME: forged_principal()["X-MS-CLIENT-PRINCIPAL-NAME"]}
    assert client.get("/api/app/release", headers=partial).status_code == 401


def test_azure_signs_in_the_principal_its_authentication_sets(release: Any) -> None:
    client = _client(release())

    refused = client.get("/api/app/release")
    assert refused.status_code == 401
    assert "Azure's built-in authentication" in refused.json()["detail"]

    answered = client.get("/api/app/release", headers=SIGNED_IN)
    assert answered.status_code == 200, answered.text
    assert answered.json()["principal"] == "uw@example.com"
    assert answered.json()["pipeline_name"] == "motor"

    # The principal's id stands in when the host sets no name.
    by_id = client.get("/api/app/form", headers={"x-ms-client-principal-id": "0b1d"})
    assert by_id.status_code == 200

    # Azure's front passes each request on under the app's own name, forwarded.
    fronted = client.get(
        "/api/app/release",
        headers={
            **SIGNED_IN,
            "host": "motor.example.azurecontainerapps.io",
            "x-forwarded-for": "203.0.113.9",
            "x-forwarded-proto": "https",
        },
    )
    assert fronted.status_code == 200, fronted.text


def test_a_release_with_no_host_refuses_everything_but_the_health_check(release: Any) -> None:
    client = _client(release(host=None))

    for path in ("/api/app/release", "/api/app/form", "/"):
        refused = client.get(path, headers=SIGNED_IN)
        assert refused.status_code == 401, path
        assert "[workbench.app] host" in refused.json()["detail"]


def test_serving_locally_signs_every_request_in_as_the_analyst(release: Any) -> None:
    client = _client(release(host=None), local_principal="analyst@example.com")

    answered = client.get("/api/app/release")

    assert answered.status_code == 200
    assert answered.json()["principal"] == "analyst@example.com"


# ── The form and the pricing ──────────────────────────────────────────────


def test_the_form_is_served_without_its_sample(release: Any) -> None:
    directory = release()

    answered = _client(directory).get("/api/app/form", headers=SIGNED_IN).json()

    assert answered["revision"] == read_release(directory)[0].form_revision
    assert answered["form"]["sample"] == {}
    assert [table["name"] for table in answered["form"]["schema"]["tables"]] == [
        "quote_details",
        "transaction_details",
        "policy_details",
        "pricing_output",
    ]


def test_a_quote_is_priced_through_the_releases_pipeline(release: Any) -> None:
    priced = _price(_client(release()))

    assert priced.status_code == 200, priced.text
    # The number typed with a currency sign and a separator is read as Price reads it.
    answered = priced.json()
    assert answered["tables"] == {"pricing_output": [{"premium": 500.0}]}
    assert answered["request"] == {
        "policy_details": {"state": "NY", "exposure": 1000.0},
        "quote_details": {"quote_reference": "A-1", "quote_option": 1, "is_renewal": False},
    }
    # Its pipeline fills no transaction_details, so what it charges is not known.
    assert (answered["charge"]["kind"], answered["charge"]["total"]) == ("quote", None)
    assert answered["charge"]["premium"]["why"]


def test_a_quote_whose_answer_is_all_empty_is_priced_to_nothing(
    release: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import polars as pl

    client = _client(release())
    # A pipeline that answers this quote with a null premium and no rows of a table.
    answer = pl.DataFrame(
        {"pricing_output": [{"premium": None}], "items": [[]]},
        schema={
            "pricing_output": pl.Struct({"premium": pl.Float64}),
            "items": pl.List(pl.Struct({"item": pl.String})),
        },
    )
    monkeypatch.setattr(workbench_app, "score_graph", lambda **_: answer)

    priced = _price(client)

    assert priced.status_code == 200, priced.text
    assert priced.json()["tables"] == {}


def test_a_page_drawn_for_another_release_is_refused(release: Any) -> None:
    client = _client(release())
    other_sheets = _price(client, revision="0" * 64)
    other_model = _price(client, release_id="another")

    for refused in (other_sheets, other_model):
        assert refused.status_code == 409
        assert "reload it" in refused.json()["detail"]


def test_an_empty_quote_is_refused(release: Any) -> None:
    refused = _price(_client(release()), values={})

    assert refused.status_code == 422
    assert refused.json()["detail"] == "Type the quote first"


def test_a_request_past_the_deploy_body_limit_is_refused_before_it_is_read_whole(
    release: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HAUTE_DEPLOY_QUOTE_REQUEST_BODY_LIMIT_BYTES", "200")
    client = _client(release())
    monkeypatch.setattr(workbench_app, "quote_request", _never)
    revision = client.get("/api/app/form", headers=SIGNED_IN).json()["revision"]
    oversized = {"policy_details": [{"state": "NY", "exposure": "1" * 400}]}

    refused = client.post(
        "/api/app/price",
        json={"form_revision": revision, "values": oversized},
        headers=SIGNED_IN,
    )

    assert refused.status_code == 413
    assert refused.json()["error_code"] == "request_body_too_large"
    malformed = client.post(
        "/api/app/price",
        content=b"{not json",
        headers={**SIGNED_IN, "content-type": "application/json"},
    )
    assert malformed.status_code == 422
    unshaped = client.post("/api/app/price", json={"values": {}}, headers=SIGNED_IN)
    assert unshaped.status_code == 422
    # Where and why, never the values sent again.
    missing = unshaped.json()["detail"]
    assert {"loc": ["form_revision"], "msg": "Field required"} in [
        {"loc": error["loc"], "msg": error["msg"]} for error in missing
    ]
    assert not [error for error in missing if "input" in error]


def _never(*_: Any, **__: Any) -> Any:
    raise AssertionError("a refused request reached the pricing")


def test_a_pricing_that_runs_too_long_answers_that_it_timed_out(
    release: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(release())
    monkeypatch.setattr(workbench_app, "PRICE_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(workbench_app, "score_graph", lambda **_: time.sleep(0.5))

    answered = _price(client)

    assert answered.status_code == 504
    assert answered.json()["detail"] == "Pricing the quote took too long; try again."


def test_a_pricing_that_would_likely_end_past_the_time_for_them_all_is_not_begun(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 100.0
    monkeypatch.setattr(workbench_app, "time", SimpleNamespace(monotonic=lambda: now))

    def price(request: Any) -> Any:
        nonlocal now
        now += request["takes"]
        if request.get("fails"):
            raise ValueError("no rate")
        return request

    in_time = workbench_app._in_time(price, 60.0)

    # The longest of them so far, 20 seconds, goes by whether it was priced or failed.
    with pytest.raises(ValueError, match="no rate"):
        in_time({"takes": 20, "fails": True})
    assert in_time({"takes": 15}) == {"takes": 15}
    # Twenty-five more would end as the time does, and a second later past it.
    assert in_time({"takes": 1}) == {"takes": 1}
    for _ in range(2):
        with pytest.raises(RequestRefusedError, match="it took too long"):
            in_time({"takes": 1})
    assert now == 136.0


def test_pricings_holding_every_place_refuse_another_at_once_until_one_ends(
    release: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(workbench_app.PRICING_WORKERS_ENV, "2")
    end = threading.Event()
    reached: list[int] = []
    score = workbench_app.score_graph

    def stuck(**options: Any) -> Any:
        reached.append(1)
        end.wait(60)
        return score(**options)

    monkeypatch.setattr(workbench_app, "score_graph", stuck)
    client = _client(release())

    # Two pricings outrun the timeout; neither can be stopped, so each keeps its place. One whose
    # time is up before it begins, as on a busy machine, keeps none.
    monkeypatch.setattr(workbench_app, "PRICE_TIMEOUT_SECONDS", 0.05)
    while len(reached) < 2:
        assert _price(client).status_code in (503, 504)
    monkeypatch.setattr(workbench_app, "PRICE_TIMEOUT_SECONDS", 60.0)
    began = time.monotonic()
    busy = _price(client)

    assert busy.status_code == 503, busy.text
    assert time.monotonic() - began < 5
    assert busy.headers["retry-after"] == str(workbench_app.BUSY_RETRY_SECONDS)
    assert "busy pricing other quotes" in busy.json()["detail"]
    assert len(reached) == 2

    end.set()
    deadline = time.monotonic() + 10
    while (served := _price(client)).status_code == 503 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert served.status_code == 200, served.text


#: What a node's failure can carry: a secret, a token and a path on the analyst's machine.
_SECRETS = "password=hunter2 token=sk-live-123 at C:/Users/analyst/secrets/db.ini"


@pytest.mark.parametrize(
    ("raised", "node", "hidden"),
    [
        pytest.param(lambda: RuntimeError(f"connection failed: {_SECRETS}"), "priced", "hunter2"),
        pytest.param(
            lambda: FileNotFoundError(2, "No such file", "/srv/release/models/rates.cbm"),
            "priced",
            "rates.cbm",
            id="missing-file",
        ),
        pytest.param(
            lambda: pl.exceptions.ColumnNotFoundError('unable to find column "vehicle_factor"'),
            None,
            "vehicle_factor",
            id="polars",
        ),
        pytest.param(lambda: KeyError("vehicle_factor"), "priced", "vehicle_factor", id="key"),
        pytest.param(lambda: RuntimeError(_SECRETS), None, "hunter2", id="unnamed"),
    ],
)
def test_a_pipeline_failing_on_the_quote_names_an_incident_never_what_it_raised(
    release: Any,
    monkeypatch: pytest.MonkeyPatch,
    raised: Callable[[], BaseException],
    node: str | None,
    hidden: str,
) -> None:
    """WB-53: as the deployed pricing API answers it, a fixed sentence naming an incident,
    under which the log holds what the node raised: its text can hold paths, names and
    secrets the underwriter must not be shown."""
    from structlog.testing import capture_logs

    from haute.errors import mark_failing_node

    def fail(**_: Any) -> None:
        failure = raised()
        if node is not None:
            mark_failing_node(failure, node)
        raise failure

    monkeypatch.setattr(workbench_app, "score_graph", fail)

    with capture_logs() as logs:
        answered = _price(_client(release()))

    assert answered.status_code == 500
    detail = answered.json()["detail"]
    incident = incident_in(detail)
    assert (detail["error_code"], detail["incident"]) == ("pricing_failed", incident)
    assert detail["message"] == (
        f"The pipeline failed on this quote (incident {incident}). Pass the incident to "
        "whoever looks after this app: what failed is recorded under it."
    )
    assert hidden not in answered.text and "priced" not in answered.text
    assert hidden in str([entry for entry in logs if entry.get("incident") == incident])


def test_a_quote_a_contract_refuses_is_answered_422_with_its_message(
    release: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute._workbench_input import WorkbenchInputError

    def refuse(**_: Any) -> None:
        raise WorkbenchInputError("The quote's policy table is not an object of its columns.")

    monkeypatch.setattr(workbench_app, "score_graph", refuse)

    answered = _price(_client(release()))

    assert answered.status_code == 422
    assert "policy table is not an object" in answered.text


def test_the_admission_is_held_until_the_answer_is_the_tables_sent_back(
    release: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    held: list[bool] = []
    score = workbench_app.score_graph

    def scored(**options: Any) -> Any:
        # The pricing asks to keep its admission past the scoring.
        held.append(options["retain_admission_on_success"])
        return score(**options)

    monkeypatch.setattr(workbench_app, "score_graph", scored)

    answered = _price(_client(release()))

    assert answered.status_code == 200, answered.text
    assert held == [True]


def test_a_pricing_the_app_cannot_admit_answers_that_it_is_busy(
    release: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(**_: Any) -> None:
        raise ExecutionAdmissionError(
            "workbench_app_price",
            profile=ExecutionProfile.DEPLOY_LIVE,
            memory_limit_bytes=1,
            rss_at_admission_bytes=2,
            reason="over the limit",
        )

    monkeypatch.setattr(workbench_app, "admit_deploy_execution", refuse)

    answered = _price(_client(release()))

    assert answered.status_code == 503
    assert "busy pricing other quotes" in answered.json()["detail"]


# ── The page ──────────────────────────────────────────────────────────────


def test_the_page_is_the_apps_own_built_page(release: Any, tmp_path: Path) -> None:
    static = tmp_path / "static"
    client = _client(release(), static_dir=static)

    unbuilt = client.get("/", headers=SIGNED_IN)
    assert unbuilt.status_code == 503
    assert "not built" in unbuilt.json()["detail"]

    (static / "assets").mkdir(parents=True)
    (static / "app.html").write_text("<div id=app></div>", encoding="utf-8")
    (static / "assets" / "app.js").write_text("export {}", encoding="utf-8")
    assert client.get("/", headers=SIGNED_IN).text == "<div id=app></div>"
    assert client.get("/assets/app.js", headers=SIGNED_IN).text == "export {}"
    assert client.get("/assets/app.js").status_code == 401


@pytest.mark.parametrize(
    "address",
    [
        "/quotes/new",
        "/quotes/new?from=Q-1&option=1&as=renewal",
        "/quotes/Q-1/1",
        "/quotes/Q-1/1/edit",
        "/quotes/Q%2F1/2/edit",
        "/quotes",
        "/somewhere/the/page/does/not/know",
    ],
)
def test_every_address_but_the_apis_opens_the_page(
    release: Any, tmp_path: Path, address: str
) -> None:
    """The page moved to `/quotes/{reference}/{option}/edit` while a quote was edited, and
    the app kept a list of pages without it: a reload there answered a JSON 404. No list is
    kept now, so an address the page moves to cannot be one the app does not serve."""
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "app.html").write_text("<div id=app></div>", encoding="utf-8")
    client = _client(release(), static_dir=static)

    opened = client.get(address, headers=SIGNED_IN)

    assert opened.status_code == 200, opened.text
    assert opened.text == "<div id=app></div>"
    assert client.get(address).status_code == 401


@pytest.mark.parametrize("address", ["/api/app/no-such-route", "/api/elsewhere", "/api"])
def test_an_api_address_no_route_takes_is_not_the_page(
    release: Any, tmp_path: Path, address: str
) -> None:
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "app.html").write_text("<div id=app></div>", encoding="utf-8")
    client = _client(release(), static_dir=static)

    missing = client.get(address, headers=SIGNED_IN)

    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith("application/json")
    assert client.get("/assets/no-such-file.js", headers=SIGNED_IN).status_code == 404


# ── Building a project's release ──────────────────────────────────────────


#: The sheets of the pipeline `tests/test_workbench_output.py` prices.
PROJECT_TABLES = [
    form_table("policy", ("state", "str"), ("limit", "int")),
    form_table("items", ("item_id", "str"), ("value", "float"), many=True),
    form_table("pricing", outputs=[("premium", "float"), ("limit", "float"), ("referral", "str")]),
    form_table("item_prices", outputs=[("item_id", "str"), ("premium", "float")], many=True),
]
PROJECT_VALUES = {
    "policy": [{"state": "NY", "limit": "1,000"}],
    "items": [{"item_id": "A", "value": "10"}, {"item_id": "B", "value": "30"}],
}
#: A quote of the store's: its identity in quote_details, as the app's page sends it.
IDENTITY = {"quote_details": [{"quote_reference": "A-1", "quote_option": "1"}]}
#: The project's settings without its quote store: its pipeline, its workbench and where its
#: app runs.
SETTINGS = (
    '[project]\nname = "motor"\npipeline = "main.py"\n\n[workbench]\nenabled = true\n\n'
    '[workbench.app]\nhost = "azure-container-apps"\n'
)
#: The environment of the quote store the project declares, on SQLite: a release is built only
#: of a project declaring one.
STORE_DECLARED = '\n[workbench.store.staging]\nprovider = "sqlite"\n'


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A workbench project whose sheets price through a generated pipeline, declaring one
    environment of its quote store, its working directory; the project root is put back
    after."""
    from tests.test_workbench_output import _priced, _write

    original = current_project().root
    use_project(tmp_path)
    (tmp_path / "haute.toml").write_text(SETTINGS + STORE_DECLARED, encoding="utf-8")
    # Its Workbench nodes hold no tables: they are given the form's wherever it runs.
    _write(_priced(), tmp_path, "main")
    write_sheets(tmp_path, PROJECT_TABLES)
    yield tmp_path
    use_project(original)


def write_sheets(project: Path, tables: list[dict[str, Any]]) -> None:
    """The project's form folder, the root pipeline's ``workbench/``, holding *tables*."""
    import shutil

    spec = FormSpec.model_validate({**form(), "name": "motor", "schema": {"tables": tables}})
    folder = project / "workbench"
    if folder.exists():
        shutil.rmtree(folder)
    write_files(folder, form_files(spec, folder))


def test_a_project_builds_a_release_that_prices_as_its_pipeline(project: Path) -> None:
    built = build_release(project, project / "build" / "app").release

    assert built.host == "azure-container-apps"
    assert built.pipeline_name == "main"
    client = _client(project / "build" / "app", local_principal="analyst@example.com")
    priced = _price(client, {**PROJECT_VALUES, **IDENTITY})
    assert priced.status_code == 200, priced.text
    # Priced under the quote's own identity, which every output row holds.
    identity = {"quote_reference": "A-1", "quote_option": 1}
    assert priced.json()["tables"] == {
        "transaction_details": [identity],
        "pricing": [{**identity, "premium": 100.0, "limit": 1000.0, "referral": "none"}],
        "item_prices": [
            {**identity, "row_number": 1, "item_id": "A", "premium": 20.0},
            {**identity, "row_number": 2, "item_id": "B", "premium": 60.0},
        ],
    }

    # Built again, into the same directory or another, it is the same release, and so it is
    # built as `haute app serve` builds it, nothing priced.
    assert build_release(project, project / "build" / "app").release.id == built.id
    assert build_release(project, project / "elsewhere").release.id == built.id
    assert build_release(project, project / "unchecked", checks=False).release.id == built.id


def test_a_workbench_outputs_schema_is_the_one_its_dry_run_answers_with(project: Path) -> None:
    """The release's output schema is the Workbench Output's tables', read with nothing
    priced, and is the schema a dry run of its pipeline answers with, an output table
    nothing fills included, in its order."""
    from haute.deploy._schema import _dry_run_output_schema, _read_sample_row

    notes = form_table("notes", outputs=[("comment", "str"), ("loading", "float")])
    write_sheets(project, [*PROJECT_TABLES, notes])

    release = workbench_app.resolve_release(project, dry_run=False)
    try:
        resolved = release.resolved
        graph, inputs = resolved.pruned_graph, resolved.input_node_ids
        answered = _dry_run_output_schema(
            graph,
            _read_sample_row(graph, inputs),
            output_node_id=resolved.output_node_id,
            input_node_ids=inputs,
            artifact_paths={name: str(path) for name, path in resolved.artifacts.items()},
        )
    finally:
        release.close()

    assert "notes" in resolved.output_schema
    assert list(resolved.output_schema.items()) == list(answered.items())


def test_an_output_column_nothing_fills_is_built_and_answered_null_alone(project: Path) -> None:
    """WB-47, decided 22 November 2026: a Workbench Output column no frame fills, or fills
    with a type that does not fit, is null in the app's answer, every other field priced,
    and the release builds."""
    pricing = form_table(
        "pricing",
        outputs=[
            ("premium", "float"),
            ("limit", "float"),
            ("referral", "int"),
            ("loading", "float"),
        ],
    )
    write_sheets(project, [*PROJECT_TABLES[:2], pricing, PROJECT_TABLES[3]])

    build_release(project, project / "build" / "app")

    client = _client(project / "build" / "app", local_principal="analyst@example.com")
    priced = _price(client, {**PROJECT_VALUES, **IDENTITY})
    assert priced.status_code == 200, priced.text
    # The frame holds referral as text, which an Integer does not take, and no loading.
    assert priced.json()["tables"]["pricing"] == [
        {"quote_reference": "A-1", "quote_option": 1, "premium": 100.0, "limit": 1000.0}
    ]
    assert len(priced.json()["tables"]["item_prices"]) == 2


def test_a_project_naming_an_edit_role_builds_a_release_that_records_it(project: Path) -> None:
    toml = project / "haute.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            'host = "azure-container-apps"\n',
            'host = "azure-container-apps"\nedit_role = "Quotes.Edit"\n',
        ),
        encoding="utf-8",
    )

    built = build_release(project, project / "build" / "app").release

    assert built.edit_role == "Quotes.Edit"
    assert read_release(project / "build" / "app")[0].edit_role == "Quotes.Edit"


def test_the_same_project_checked_out_twice_builds_the_same_release(
    project: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    import shutil

    other = tmp_path_factory.mktemp("checkout")
    for name in ("haute.toml", "main.py", "workbench", "config"):
        source = project / name
        if source.is_dir():
            shutil.copytree(source, other / name)
        elif source.is_file():
            shutil.copy2(source, other / name)

    here = build_release(project, project / "build" / "app").release
    there = build_release(other, other / "build" / "app").release

    assert there.id == here.id


_PRICE_FROM_THE_PROJECT = """
import json, sys
from pathlib import Path

from fastapi.testclient import TestClient

from haute._quote_store import StoreLocation, store_url
from haute._workbench_app import create_app

release = Path(sys.argv[1])
# Dev's tables, made from the SQL Haute writes before the child ran.
url = store_url(release.parent / "store.sqlite")
client = TestClient(
    create_app(release, local_principal="analyst@example.com", store=StoreLocation("dev", url)),
    base_url="http://127.0.0.1:8001",
)
revision = client.get("/api/app/form").json()["revision"]
answered = client.post(
    "/api/app/price",
    json={
        "form_revision": revision,
        "release": client.get("/api/app/release").json()["id"],
        "values": json.loads(sys.argv[2]),
    },
)
print(json.dumps(answered.json()))
"""


def test_a_release_pins_what_its_code_imports_as_the_container_image_runs_it(
    project: Path,
) -> None:
    """Second branch review P03-1: a workbench project names no [deploy] target, which reads
    as Databricks, so the release left out what a Databricks model's lock pins (pandas among
    them), though its image is a container's, whose runtime has no pandas: utility code
    importing it shipped without it. The release resolves for the container's runtime."""
    from tests.test_workbench_output import _priced, _write

    graph = _priced()
    graph.preamble = "from utility import RATE\n"
    _write(graph, project, "main")
    (project / "utility.py").write_text("import pandas\n\nRATE = 1\n", encoding="utf-8")

    release = workbench_app.resolve_release(project, dry_run=False)
    try:
        distributions = release.resolved.project_modules.distributions
    finally:
        release.close()

    assert "pandas" in dict(distributions)


def test_the_app_prices_on_the_utility_code_the_release_carries(project: Path) -> None:
    """Served from the project, as `haute app serve` serves it, the app imports the release's
    copy of the utility code: an edit to the project's afterwards changes no price."""
    import subprocess
    import sys

    from tests.test_workbench_output import _priced, _write

    graph = _priced()
    graph.preamble = "from utility import RATE\n"
    graph.node_map["priced"].data.config["code"] = (
        "df = policy_input.with_columns("
        "premium=pl.col('limit') / 10 * RATE, referral=pl.lit('none'))"
    )
    _write(graph, project, "main")
    (project / "utility.py").write_text("RATE = 1\n", encoding="utf-8")
    release_dir = project / "build" / "app"
    build_release(project, release_dir)
    assert (release_dir / "utility.py").read_text(encoding="utf-8") == "RATE = 1\n"
    (project / "utility.py").write_text("RATE = 2\n", encoding="utf-8")
    _made(release_dir.parent / "store.sqlite", release_dir)
    child = project / "price_from_the_project.py"
    child.write_text(_PRICE_FROM_THE_PROJECT, encoding="utf-8")

    completed = subprocess.run(
        [sys.executable, str(child), str(release_dir), json.dumps({**PROJECT_VALUES, **IDENTITY})],
        cwd=project,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert completed.returncode == 0, completed.stderr[-4000:]
    priced = json.loads(completed.stdout.strip().splitlines()[-1])
    assert priced["tables"]["pricing"] == [
        {
            "quote_reference": "A-1",
            "quote_option": 1,
            "premium": 100.0,
            "limit": 1000.0,
            "referral": "none",
        }
    ]


def test_a_release_allows_what_its_params_files_hold_when_it_is_built(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The test project's pipeline sits at its root; its files are kept as a pipeline in
    # rating/ keeps them.
    monkeypatch.setattr(
        "haute._workbench_params.pipeline_files_folder", lambda _root: "rating/files"
    )
    params = project / "rating" / "files" / "params"
    params.mkdir(parents=True)
    (params / "states.csv").write_text("state\nNY\nCA\nNY\nTX\n", encoding="utf-8")
    # The values as they were picked, NY alone, are not written: a schema file holds the
    # reference, and reading the form fills the values from the file (READ-25).
    state = {
        "name": "state",
        "type": "str",
        "options": ["NY"],
        "options_source": {"file": "states.csv", "column": "state"},
    }
    policy = {**PROJECT_TABLES[0], "inputs": [state, PROJECT_TABLES[0]["inputs"][1]]}
    write_sheets(project, [policy, *PROJECT_TABLES[1:]])

    build_release(project, project / "build" / "app")

    shipped = read_release(project / "build" / "app")[1].data_schema.tables[2].columns[2]
    assert shipped.options == ["NY", "CA", "TX"]
    assert shipped.options_source == OptionsSource(file="states.csv", column="state")

    # A file that can no longer give them refuses the release as it refuses the form's read,
    # naming the column and the file, leaving the last one as it is.
    (params / "states.csv").unlink()
    with pytest.raises(ParamFileError) as caught:
        build_release(project, project / "build" / "app")
    assert caught.value.message == (
        "The allowed values of policy.state could not be read: "
        "rating/files/params/states.csv doesn't exist."
    )
    assert read_release(project / "build" / "app")[1].data_schema.tables[2].columns[2] == shipped


def test_a_release_is_refused_for_what_the_project_cannot_ship(project: Path) -> None:
    from haute.errors import DeployError

    def refused() -> str:
        with pytest.raises(WorkbenchAppError) as caught:
            build_release(project, project / "build" / "app")
        return str(caught.value)

    other = project / "build" / "app"
    other.mkdir(parents=True)
    (other / "notes.txt").write_text("mine", encoding="utf-8")
    assert "not a release" in refused()
    assert (other / "notes.txt").is_file()
    (other / "notes.txt").unlink()

    # A form without a table the pipeline fills is refused, naming the connection.
    write_sheets(project, PROJECT_TABLES[:3])
    with pytest.raises(DeployError) as unconnectable:
        build_release(project, project / "build" / "app")
    assert unconnectable.value.message == (
        "'item_premiums' fills table 'item_prices_output' of Workbench Output "
        "'workbench_output', which workbench does not have."
    )
    write_sheets(project, PROJECT_TABLES)

    # A folder gone is restored from version history, never built from a blank form.
    import shutil

    shutil.rmtree(project / "workbench")
    with pytest.raises(WorkbenchFormError, match="^workbench does not exist: restore it"):
        build_release(project, project / "build" / "app")

    (project / "haute.toml").write_text("[workbench]\nenabled = false\n", encoding="utf-8")
    assert "has no workbench" in refused()


def test_a_release_refuses_index_values_that_read_as_one_integer(project: Path) -> None:
    # Allowed values giving a table its rows that read as one Integer cannot key them: a
    # layer's premium could not be put back on its row.
    layers = form_table(
        "layers",
        {
            "name": "layer",
            "type": "int",
            "options": ["1", "01", "2"],
            "options_source": {"file": "layers.csv", "column": "layer"},
            "index": "values",
        },
        ("limit", "float"),
        outputs=[("layer_premium", "float")],
        many=True,
        index=None,
    )
    write_sheets(project, [*PROJECT_TABLES, layers])
    # A params source belongs to a pipeline in its own folder.
    rating = project / "rating"
    rating.mkdir()
    for name in ("main.py", "workbench", "config"):
        (project / name).rename(rating / name)
    toml = project / "haute.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            'pipeline = "main.py"', 'pipeline = "rating/main.py"'
        ),
        encoding="utf-8",
    )
    params = rating / "files" / "params"
    params.mkdir(parents=True)
    (params / "layers.csv").write_text("layer\n1\n01\n2\n", encoding="utf-8")
    with pytest.raises(WorkbenchAppError) as refused:
        build_release(project, project / "build" / "app")
    assert str(refused.value) == (
        "The pipeline did not validate:\n  - rating/workbench: layers.layer's allowed values "
        "1 and 01 are one Integer, so they cannot key its rows: correct the params file."
    )


def test_a_build_replaces_only_a_release_it_made(project: Path) -> None:
    """The project, a folder holding it, and a folder whose release.json is not a release
    are refused, each left as it was: a stray release.json is no licence to delete."""
    (project / "release.json").write_text("{}", encoding="utf-8")
    for output in (project, project.parent):
        with pytest.raises(WorkbenchAppError, match="is the project or holds it"):
            build_release(project, output)
        assert (project / "haute.toml").is_file()
        assert (project / "release.json").read_text(encoding="utf-8") == "{}"

    notes = project / "build" / "notes"
    notes.mkdir(parents=True)
    (notes / "release.json").write_text('{"not": "a release"}', encoding="utf-8")
    (notes / "mine.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(WorkbenchAppError, match="not a release"):
        build_release(project, notes)
    assert (notes / "mine.txt").read_text(encoding="utf-8") == "mine"


def test_an_earlier_release_is_replaced_only_once_its_successor_has_built(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    release_dir = project / "build" / "app"
    earlier = build_release(project, release_dir).release

    def unwritten(*_: Any, **__: Any) -> Any:
        raise WorkbenchAppError("the release could not be written")

    monkeypatch.setattr("haute._workbench_app.write_release", unwritten)
    with pytest.raises(WorkbenchAppError, match="could not be written"):
        build_release(project, release_dir)

    assert read_release(release_dir)[0].id == earlier.id
    # Nothing of the build that failed is left beside it.
    assert [path.name for path in release_dir.parent.iterdir()] == ["app"]


def test_haute_app_build_writes_the_release(project: Path) -> None:
    from click.testing import CliRunner

    from haute.cli import cli

    result = CliRunner().invoke(cli, ["app", "build", "out"])

    assert result.exit_code == 0, result.output
    assert f"Release {read_release(project / 'out')[0].id} of main" in result.output
    assert (project / "out" / "app.py").is_file()

    # Unless told otherwise, the release goes in the clone's state directory, which git
    # ignores, model files and all.
    assert CliRunner().invoke(cli, ["app", "build"]).exit_code == 0
    assert (project / ".haute" / "app" / "release" / "release.json").is_file()


def test_haute_app_build_refuses_a_project_declaring_no_quote_store_environment(
    project: Path,
) -> None:
    """Its app could keep no quotes in any environment, so the build CI runs on a pull
    request refuses it, saying what to declare, and builds nothing."""
    from click.testing import CliRunner

    from haute.cli import cli

    built = CliRunner().invoke(cli, ["app", "build", "out"])
    assert built.exit_code == 0, built.output
    earlier = (project / "out" / "release.json").read_bytes()
    (project / "haute.toml").write_text(SETTINGS, encoding="utf-8")

    for output in ("out", "elsewhere"):
        refused = CliRunner().invoke(cli, ["app", "build", output])

        assert refused.exit_code == 1, refused.output
        assert (
            "Error: haute.toml declares no quote store environment, so the app could keep no "
            "quotes: declare [workbench.store.<name>] for each database it keeps its quotes in."
            in refused.output
        )
        assert "Traceback" not in refused.output
    # Nothing was built: no release where there was none, the earlier one as it was, and
    # nothing left beside either.
    assert not (project / "elsewhere").exists()
    assert (project / "out" / "release.json").read_bytes() == earlier
    assert not [path.name for path in project.iterdir() if ".building-" in path.name]
    # The rule is the build's alone: the project resolves, as the editor's test quotes price it.
    workbench_app.resolve_release(project, dry_run=False).close()


def test_the_app_commands_say_a_fault_and_print_no_traceback(project: Path) -> None:
    from click.testing import CliRunner

    from haute.cli import cli

    # A project whose haute.toml is not TOML.
    (project / "haute.toml").write_text("[project\n", encoding="utf-8")
    unbuilt = CliRunner().invoke(cli, ["app", "build", "out"])

    for result in (unbuilt,):
        assert result.exit_code == 1, result.output
        assert "\nError: " in f"\n{result.output}", result.output
        assert "Traceback" not in result.output
        assert isinstance(result.exception, SystemExit), result.exception


#: The project's dev environment, on SQLite, as haute.toml declares it.
DEV_DECLARED = '\n[workbench.store.dev]\nprovider = "sqlite"\n'
#: Where dev's database is on the analyst's machine, as connections.toml says.
DEV_CONNECTION = '[dev]\nprovider = "sqlite"\ndatabase = "quotes.sqlite"\n'


def _serving(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What ``haute app serve`` hands uvicorn, which serves nothing here, signed in as Ana."""
    import uvicorn

    import haute._git_setup as git_setup

    served: dict[str, Any] = {}
    monkeypatch.setattr(
        uvicorn, "run", lambda application, **options: served.update(app=application, **options)
    )
    monkeypatch.setattr(git_setup, "get_identity", lambda cwd=None: ("Ana", "ana@example.com"))
    return served


def _declare_dev(project: Path) -> None:
    toml = project / "haute.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + DEV_DECLARED, encoding="utf-8")


def test_haute_app_serve_serves_the_release_on_loopback_as_the_analyst(
    project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    from click.testing import CliRunner

    import haute._git_setup as git_setup
    from haute.cli import cli

    served = _serving(monkeypatch)
    # Dev declared, its connection a SQLite file whose tables were made from the SQL Haute
    # writes, as the people who own any environment's database make them.
    _declare_dev(project)
    (project / "connections.toml").write_text(DEV_CONNECTION, encoding="utf-8")
    elsewhere = tmp_path_factory.mktemp("release") / "app"
    build_release(project, elsewhere)
    _made(project / "quotes.sqlite", elsewhere)

    result = CliRunner().invoke(cli, ["app", "serve", "--port", "8123"])

    assert result.exit_code == 0, result.output
    assert "Signed in as ana@example.com" in result.output
    assert (served["host"], served["port"]) == ("127.0.0.1", 8123)
    assert (project / ".haute" / "app" / "release" / "release.json").is_file()
    assert "Quotes kept in the dev database (connections.toml [dev])" in result.output
    # The quotes are kept in dev's database alone: serve makes no store of its own.
    assert not (project / ".haute" / "app" / "store.sqlite").exists()
    with TestClient(served["app"], base_url=LOOPBACK) as client:
        signed_in = client.get("/api/app/release").json()
    assert (signed_in["principal"], signed_in["quotes"]["open"]) == ("ana@example.com", True)

    reading = CliRunner().invoke(cli, ["app", "serve", "--reader"])
    assert reading.exit_code == 0, reading.output
    assert "reading quotes only" in reading.output
    with TestClient(served["app"], base_url=LOOPBACK) as client:
        assert client.get("/api/app/release").json()["can_edit"] is False

    monkeypatch.setattr(git_setup, "get_identity", lambda cwd=None: (None, None))
    unnamed = CliRunner().invoke(cli, ["app", "serve"])
    assert unnamed.exit_code != 0
    assert "Set your git identity first" in unnamed.output


def test_haute_app_serve_needs_no_uv_and_haute_app_test_runs_on_its_release(
    project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """On a computer without uv, a project whose base image is pinned (every Container Apps
    project): `haute app serve` builds and serves its release, `haute app test` takes that
    release through the app, and `haute app build`, which makes the image's build context,
    refuses for want of uv."""
    from click.testing import CliRunner

    from haute.cli import cli

    served = _serving(monkeypatch)
    _declare_dev(project)
    (project / "connections.toml").write_text(DEV_CONNECTION, encoding="utf-8")
    elsewhere = tmp_path_factory.mktemp("release") / "app"
    build_release(project, elsewhere)
    _made(project / "quotes.sqlite", elsewhere)
    _pin_base_image(project)
    _without_uv(monkeypatch)

    result = CliRunner().invoke(cli, ["app", "serve"])

    assert result.exit_code == 0, result.output
    release = project / ".haute" / "app" / "release"
    assert (release / "release.json").is_file()
    assert not (release / "Dockerfile").exists()
    with TestClient(served["app"], base_url=LOOPBACK) as client:
        assert client.get("/api/app/release").json()["quotes"]["open"] is True

    tested = CliRunner().invoke(cli, ["app", "test"])
    assert tested.exit_code == 0, tested.output

    built = CliRunner().invoke(cli, ["app", "build"])
    assert built.exit_code != 0
    assert "needs uv, which is not on PATH" in built.output


def test_haute_app_serve_prices_nothing_leaving_the_checks_to_haute_app_build(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The checks a deploy runs, the dry run and the test quotes, are CI's: serve builds and
    serves a release of a pipeline that fails on every quote, which `haute app build` refuses."""
    from click.testing import CliRunner

    import haute.deploy._scorer as scorer
    from haute._workbench_output import WorkbenchOutputError
    from haute.cli import cli

    served = _serving(monkeypatch)
    _declare_dev(project)
    (project / "connections.toml").write_text(DEV_CONNECTION, encoding="utf-8")
    (project / "tests" / "quotes").mkdir(parents=True)
    (project / "tests" / "quotes" / "policy.json").write_text(
        json.dumps([{"input": {"policy": {"state": "NY", "limit": 1000}}}]), encoding="utf-8"
    )
    priced: list[str] = []

    def pricing(*_: Any, **__: Any) -> Any:
        priced.append("priced")
        raise WorkbenchOutputError("the pipeline fails on every quote")

    monkeypatch.setattr(scorer, "score_graph_lazy", pricing)

    result = CliRunner().invoke(cli, ["app", "serve"])

    assert result.exit_code == 0, result.output
    assert priced == []
    assert "app" in served
    assert (project / ".haute" / "app" / "release" / "release.json").is_file()

    refused = CliRunner().invoke(cli, ["app", "build", "out"])
    assert refused.exit_code == 1, refused.output
    assert "the pipeline fails on every quote" in refused.output
    assert priced


def test_haute_app_serve_refuses_a_project_declaring_no_dev_environment(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    from haute.cli import cli

    served = _serving(monkeypatch)
    # No environment of the quote store declared at all.
    (project / "haute.toml").write_text(SETTINGS, encoding="utf-8")
    (project / "connections.toml").write_text(DEV_CONNECTION, encoding="utf-8")

    refused = CliRunner().invoke(cli, ["app", "serve"])

    assert refused.exit_code == 1, refused.output
    assert (
        "haute.toml declares no dev environment ([workbench.store.dev]); it declares none."
        in refused.output
    )
    assert "Traceback" not in refused.output
    # Refused before anything is built or served.
    assert not (project / ".haute" / "app" / "release").exists()
    assert served == {}


@pytest.mark.parametrize(
    "connections",
    [None, '[staging]\nprovider = "sqlite"\ndatabase = "staging.sqlite"\n'],
    ids=["no file", "another environment's alone"],
)
def test_haute_app_serve_refuses_a_project_with_no_dev_connection(
    project: Path, monkeypatch: pytest.MonkeyPatch, connections: str | None
) -> None:
    from click.testing import CliRunner

    from haute.cli import cli

    served = _serving(monkeypatch)
    _declare_dev(project)
    if connections is not None:
        (project / "connections.toml").write_text(connections, encoding="utf-8")

    refused = CliRunner().invoke(cli, ["app", "serve"])

    assert refused.exit_code == 1, refused.output
    assert (
        "connections.toml has no [dev] connection: add one saying where the dev database is "
        "and how you sign in to it." in refused.output
    )
    assert "Traceback" not in refused.output
    assert not (project / ".haute" / "app" / "release").exists()
    assert served == {}


# ── The release's image ───────────────────────────────────────────────────

PINNED = '\n[deploy.container]\nbase_image = "python:3.11.9-slim"\n'

_SLIM_RELEASE_CHILD = """
import importlib.abc, json, sys

blocked = set(json.loads(sys.argv[1]))


class _NotInTheImage(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in blocked:
            raise ModuleNotFoundError(f"{name} is not installed in the image", name=name)
        return None


sys.meta_path.insert(0, _NotInTheImage())
sys.path.insert(0, ".")
from fastapi.testclient import TestClient

import app

client = TestClient(app.app)
signed_in = {"x-ms-client-principal-name": "uw@example.com"}
revision = client.get("/api/app/form", headers=signed_in).json()["revision"]
release_id = client.get("/api/app/release", headers=signed_in).json()["id"]
# The quote is made, with its reference and option, before it is priced and saved.
made = client.post(
    "/api/app/quotes",
    json={
        "operation": "operation-0001",
        "form_revision": revision,
        "release": release_id,
        "values": json.loads(sys.argv[2]),
        "reference": "Q-000001",
    },
    headers=signed_in,
).json()
values = made["values"]
response = client.post(
    "/api/app/price",
    json={"form_revision": revision, "release": release_id, "values": values},
    headers=signed_in,
)
saved = client.post(
    "/api/app/quotes/Q-000001/1/save",
    json={
        "operation": "operation-0002",
        "version": made["quote"]["version"],
        "form_revision": revision,
        "release": release_id,
        "values": values,
        "shown": response.json()["tables"],
    },
    headers=signed_in,
)
print(
    json.dumps(
        {
            "status": response.status_code,
            "body": response.json(),
            "saved": saved.status_code,
            "quote": saved.json(),
        }
    )
)
"""


def _pin_base_image(project: Path) -> None:
    toml = project / "haute.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + PINNED, encoding="utf-8")


def _without_uv(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real lock's uv lookup on a computer with no uv on PATH, as where a computer's policy
    bars it: the suite's fake resolver (``tests/conftest.py``) is set aside, and nothing else
    on PATH is hidden."""
    import shutil

    from haute.deploy import _lock

    found = shutil.which
    monkeypatch.setattr(_lock, "uv_command", real_uv_command)
    monkeypatch.setattr(
        _lock.shutil, "which", lambda name, *a, **k: None if name == "uv" else found(name, *a, **k)
    )


def test_a_pinned_base_image_makes_the_release_the_images_build_context(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = build_release(project, project / "plain").release
    assert not (project / "plain" / "Dockerfile").exists()
    _pin_base_image(project)

    built = build_release(project, project / "image").release

    dockerfile = (project / "image" / "Dockerfile").read_text(encoding="utf-8")
    assert dockerfile.startswith("FROM python:3.11.9-slim")
    assert "COPY app.py .\nCOPY form.json .\nCOPY release.json .\n" in dockerfile
    # The release's entry point, not the scoring API's.
    assert (project / "image" / "app.py").read_text(encoding="utf-8") == APP_ENTRY
    # The image is how the release ships, not what it is.
    assert built.id == plain.id

    # Without uv, the base image still pinned: no image's build context, nothing locked, and
    # the same release; the image's build context still needs uv.
    _without_uv(monkeypatch)
    served = build_release(project, project / "served", image_context=False).release
    assert not (project / "served" / "Dockerfile").exists()
    assert served.id == plain.id
    with pytest.raises(DeployError, match="needs uv, which is not on PATH"):
        build_release(project, project / "image")


def test_a_base_image_not_pinned_is_refused(project: Path) -> None:
    toml = project / "haute.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8") + '\n[deploy.container]\nbase_image = "python:3.11"\n',
        encoding="utf-8",
    )

    with pytest.raises(WorkbenchAppError, match=r"\[deploy.container\] base_image: .*not pinned"):
        build_release(project, project / "build" / "app")


def test_a_base_image_on_another_python_is_refused(project: Path) -> None:
    """The checks ran on the pinned Python, so the image runs it too, whatever the project's
    ``[deploy] target``, which a workbench project names none of."""
    running = f"{sys.version_info.major}.{sys.version_info.minor}"
    other = "3.12" if running != "3.12" else "3.13"
    (project / ".python-version").write_text(f"{running}\n", encoding="utf-8")
    toml = project / "haute.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + f'\n[deploy.container]\nbase_image = "python:{other}.1-slim"\n',
        encoding="utf-8",
    )

    with pytest.raises(DeployError, match=f"runs Python {other}.1, but the project runs"):
        build_release(project, project / "build" / "app")


def test_haute_app_build_builds_the_image_with_docker(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    import haute.deploy._container as container
    from haute.cli import cli
    from haute.errors import DeployError

    built: list[tuple[Path, str]] = []
    monkeypatch.setattr(container, "_check_docker_available", lambda: None)
    monkeypatch.setattr(container, "_docker_build", lambda where, tag: built.append((where, tag)))

    unpinned = CliRunner().invoke(cli, ["app", "build", "out", "--image", "motor-app:1"])
    assert unpinned.exit_code != 0
    assert "has no Dockerfile: set [deploy.container] base_image" in unpinned.output
    assert built == []

    _pin_base_image(project)
    result = CliRunner().invoke(cli, ["app", "build", "out", "--image", "motor-app:1"])
    assert result.exit_code == 0, result.output
    assert "Image built: motor-app:1" in result.output
    assert built == [((project / "out").resolve(), "motor-app:1")]

    def no_docker() -> None:
        raise DeployError("Docker is not available.")

    monkeypatch.setattr(container, "_check_docker_available", no_docker)
    refused = CliRunner().invoke(cli, ["app", "build", "out", "--image", "motor-app:1"])
    assert refused.exit_code != 0
    assert "Docker is not available here" in refused.output


class _Docker:
    """``docker`` as ``subprocess.run`` runs it in the container module: each command, the
    images it pushed, and the digests ``docker image inspect`` reports for them."""

    def __init__(self, *, digests: list[str] | None = None, push_fails: bool = False) -> None:
        self.commands: list[list[str]] = []
        self.digests = digests
        self.push_fails = push_fails
        # Every other program, git naming the commit among them, runs for real.
        self.real = subprocess.run

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if args[0] != "docker":
            return self.real(args, **kwargs)
        self.commands.append(list(args))
        verb = args[1:3]
        if verb[0] == "push" and self.push_fails:
            return subprocess.CompletedProcess(args, 1, "", "denied: requested access")
        if verb == ["image", "inspect"]:
            tag = args[-1]
            repository = tag[: tag.rindex(":")]
            digests = (
                self.digests if self.digests is not None else [f"{repository}@sha256:" + "a" * 64]
            )
            return subprocess.CompletedProcess(args, 0, json.dumps(digests), "")
        return subprocess.CompletedProcess(args, 0, "", "")


_REGISTRY = (
    '\n[deploy.container]\nregistry = "acr.example.io/pricing/"\n'
    'base_image = "python:3.11.9-slim"\n'
)


def test_haute_app_build_push_publishes_the_image_and_prints_its_digest_last(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    import haute.deploy._container as container
    from haute.cli import cli

    init_repo(project)
    commit = git_run(project, "rev-parse", "--short", "HEAD")
    docker = _Docker()
    monkeypatch.setattr(container.subprocess, "run", docker)

    # No registry: refused before anything is built.
    _pin_base_image(project)
    refused = CliRunner().invoke(cli, ["app", "build", "out", "--push"])
    assert refused.exit_code != 0
    assert "[deploy.container] registry is empty" in refused.output
    assert docker.commands == []
    assert not (project / "out").exists()

    toml = project / "haute.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace(PINNED, _REGISTRY), encoding="utf-8")
    result = CliRunner().invoke(cli, ["app", "build", "out", "--push"])

    assert result.exit_code == 0, result.output
    # Tagged with the commit published.
    tag = f"acr.example.io/pricing/motor:{commit}"
    assert [command[1:3] for command in docker.commands] == [
        ["info"],
        ["build", "--platform"],
        ["push", tag],
        ["image", "inspect"],
    ]
    # Built for the platform its runtime lock was resolved for.
    assert docker.commands[1][3:6] == ["linux/amd64", "-t", tag]
    assert docker.commands[3][-1] == tag
    assert f"Image pushed: {tag}" in result.output
    # The last line is what was published, by digest: what CI records and a host runs.
    assert result.output.rstrip().splitlines()[-1] == (
        "acr.example.io/pricing/motor@sha256:" + "a" * 64
    )

    both = CliRunner().invoke(cli, ["app", "build", "out", "--push", "--image", "x:1"])
    assert both.exit_code == 2
    assert "--image and --push each build the image" in both.output


def test_the_published_image_is_named_after_its_commit_in_lower_case(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text('import haute\n\npipeline = haute.Pipeline("p")\n')
    toml = tmp_path / "haute.toml"
    toml.write_text('[project]\nname = "Motor_Pricing"\npipeline = "main.py"\n')
    with pytest.raises(WorkbenchAppError, match=r"\[deploy.container\] registry is empty"):
        workbench_app.image_reference(tmp_path)

    toml.write_text(toml.read_text() + '\n[deploy.container]\nregistry = "acr.example.io/"\n')
    # Outside a repository git names no commit: never a tag that names none.
    with pytest.raises(WorkbenchAppError, match="tagged with the commit it is built from"):
        workbench_app.image_reference(tmp_path)

    init_repo(tmp_path)
    commit = git_run(tmp_path, "rev-parse", "--short", "HEAD")

    # Docker takes no capital in a repository's name.
    assert workbench_app.image_reference(tmp_path) == f"acr.example.io/motor_pricing:{commit}"


@pytest.mark.parametrize(
    ("docker", "said"),
    [
        (_Docker(push_fails=True), "Docker push failed"),
        (_Docker(digests=["other.example.io/motor@sha256:" + "b" * 64]), "holds no digest"),
        (_Docker(digests=[]), "holds no digest"),
    ],
    ids=["push-refused", "another-repository", "no-digest"],
)
def test_haute_app_build_push_fails_when_the_push_records_no_digest(
    project: Path, monkeypatch: pytest.MonkeyPatch, docker: _Docker, said: str
) -> None:
    from click.testing import CliRunner

    import haute.deploy._container as container
    from haute.cli import cli

    toml = project / "haute.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + _REGISTRY, encoding="utf-8")
    init_repo(project)
    monkeypatch.setattr(container.subprocess, "run", docker)

    result = CliRunner().invoke(cli, ["app", "build", "out", "--push"])

    assert result.exit_code == 1
    assert said in result.output
    assert "Traceback" not in result.output


def test_the_release_prices_and_keeps_quotes_with_only_the_images_runtime_installed(
    project: Path,
) -> None:
    """The image installs haute --no-deps, the pinned scoring runtime and the quote store's
    packages: the release's app, given its store's URL as a host gives it, is imported and
    prices and saves a quote in a fresh interpreter that cannot import anything else haute
    depends on, as the container's scoring app is checked."""
    import os
    import subprocess
    import sys

    from haute._workbench_config import ENVIRONMENT_ENV, STORE_URL_ENV
    from tests.test_container_smoke_script import _modules_outside_the_image

    _pin_base_image(project)
    # The project declares the hosted environment the host names, its database the host's.
    toml = project / "haute.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8") + '\n[workbench.store.test]\nprovider = "sqlite"\n',
        encoding="utf-8",
    )
    release_dir = project / "image"
    build_release(project, release_dir)
    manifest = json.loads((release_dir / "deploy_manifest.json").read_text(encoding="utf-8"))
    installed = manifest["container_dependencies"][1:]
    assert {requirement.split("==")[0] for requirement in installed} >= {"sqlalchemy", "alembic"}
    blocked = _modules_outside_the_image(installed)
    assert "mlflow" in blocked
    assert not {"sqlalchemy", "alembic"} & set(blocked)
    # The hosted tables made from the SQL Haute writes, as their owners make them.
    url = _made(project / "store.sqlite", release_dir)
    child = project / "price_one_quote.py"
    child.write_text(_SLIM_RELEASE_CHILD, encoding="utf-8")

    completed = subprocess.run(
        [sys.executable, str(child), json.dumps(blocked), json.dumps(PROJECT_VALUES)],
        cwd=release_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        env={**os.environ, ENVIRONMENT_ENV: "test", STORE_URL_ENV: url},
    )

    assert completed.returncode == 0, completed.stderr[-4000:]
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    assert result["status"] == 200, result
    assert result["body"]["tables"]["pricing"] == [
        {
            "quote_reference": "Q-000001",
            "quote_option": 1,
            "premium": 100.0,
            "limit": 1000.0,
            "referral": "none",
        }
    ]
    assert result["saved"] == 200, result
    assert result["quote"]["quote"]["label"] == "Q-000001/1"


def test_an_app_without_a_quote_store_prices_nothing_its_quotes_closed(release: Any) -> None:
    client = _client(release(), store=None)

    answered = client.get("/api/app/release", headers=SIGNED_IN).json()["quotes"]
    priced = _price(client)

    assert answered == {
        "open": False,
        "error_code": "quote_store_environment",
        "message": NO_ENVIRONMENT,
        "differences": [],
    }
    assert priced.status_code == 503, priced.text
    assert priced.json()["detail"]["error_code"] == "quote_store_environment"
    assert client.get("/api/app/quotes", headers=SIGNED_IN).status_code == 503
