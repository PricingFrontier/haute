"""The quote's reference under the project's own name (specs/workbench).

A form names the quote's reference once, on ``quote_details``, ``quote_reference`` until
renamed, and every table, the form's files, the pipeline's tables, a request, the store and
a comparison of two releases take the name from it; ``quote_option`` keeps its own. A table
of the form read alone is led by the identity by its place, a node's table says so
outright, and the two readings never disagree on a form that validates.
"""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from pydantic import ValidationError

from haute._project_context import current_project
from haute._quote_store import open_book
from haute._quote_store._schema import STORE_COLUMN_NAMES, store_schema
from haute._workbench_compare import shared_fields
from haute._workbench_config import WorkbenchConfig, WorkbenchError
from haute._workbench_folder import folder_files, form_from_files
from haute._workbench_form import (
    DEFAULT_REFERENCE,
    QUOTE_DETAILS_FIXED_NAMES,
    QUOTE_DETAILS_NAME,
    QUOTE_DETAILS_RETIRED,
    QUOTE_OPTION,
    STORE_OWN_NAMES,
    FormSpec,
    holds_identity,
    identity_clashes,
    led_by,
    managed_details,
    with_own_tables,
)
from haute._workbench_impact import _named_for
from haute._workbench_input import WorkbenchInputError, null_quote, read_quote, with_stand_in
from haute._workbench_output import WorkbenchOutputTables, with_quote_identity
from haute._workbench_tables import (
    WorkbenchTable,
    carries_identity,
    input_tables,
    output_tables,
    request_columns,
)
from tests._project import use_project
from tests._store_servers import Target

REFERENCE = "policy_number"


def document(*tables: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": "motor",
        "schema": {"tables": list(tables)},
        "pages": [
            {
                "id": "p",
                "title": "Sheet 1",
                "width": 1280,
                "sections": [{"id": "s", "title": "s", "height": 120, "widgets": []}],
            }
        ],
    }


def details(reference: str) -> dict[str, Any]:
    """A ``quote_details`` naming the quote's reference *reference* and nothing else."""
    return {"name": QUOTE_DETAILS_NAME, "inputs": [{"name": reference, "type": "str"}]}


POLICY = {
    "name": "policy",
    "inputs": [{"name": "region", "type": "str"}],
    "outputs": [{"name": "premium", "type": "float"}],
}
VEHICLES = {
    "name": "vehicles",
    "rows": "many",
    "inputs": [
        {"name": "row_number", "type": "int", "index": "numbered"},
        {"name": "reg", "type": "str"},
    ],
}
PRICES = {"name": "prices", "outputs": [{"name": "total", "type": "float"}]}


def form(reference: str = REFERENCE, *tables: dict[str, Any]) -> FormSpec:
    held = tables or (POLICY, VEHICLES, PRICES)
    return FormSpec.model_validate(document(details(reference), *held))


def head(spec: FormSpec, name: str) -> list[str]:
    table = next(each for each in spec.data_schema.tables if each.name == name)
    return [column.name for column in table.columns[:2]]


# ── The form ─────────────────────────────────────────────────────────────────────


def test_a_form_names_the_reference_once_and_every_table_leads_with_it() -> None:
    spec = form()

    assert spec.reference == REFERENCE
    assert head(spec, QUOTE_DETAILS_NAME) == [REFERENCE, QUOTE_OPTION]
    # At the head of its inputs, or of its outputs for a table of outputs alone.
    for name in ("policy", "vehicles", "prices"):
        assert head(spec, name) == [REFERENCE, QUOTE_OPTION]
    assert REFERENCE in managed_details(spec.reference)
    assert DEFAULT_REFERENCE not in managed_details(spec.reference)


def test_a_form_that_names_nothing_keeps_quote_reference() -> None:
    spec = with_own_tables(FormSpec.model_validate(document(POLICY)))

    assert spec.reference == DEFAULT_REFERENCE
    assert head(spec, "policy") == [DEFAULT_REFERENCE, QUOTE_OPTION]


def test_a_renamed_form_reads_back_as_it_was_written() -> None:
    spec = form()

    again = FormSpec.model_validate(spec.model_dump(mode="json", by_alias=True))

    assert again == spec
    assert again.reference == REFERENCE


def test_the_old_name_is_a_column_of_a_tables_own_once_the_reference_is_renamed() -> None:
    own = {
        "name": "policy",
        "inputs": [{"name": "region", "type": "str"}, {"name": DEFAULT_REFERENCE, "type": "str"}],
    }

    spec = form(REFERENCE, own)

    table = next(each for each in spec.data_schema.tables if each.name == "policy")
    assert [column.name for column in table.columns] == [
        REFERENCE,
        QUOTE_OPTION,
        "region",
        DEFAULT_REFERENCE,
    ]
    assert identity_clashes(spec) == []


@pytest.mark.parametrize(
    "name",
    [
        "stage",
        "Stage",
        "quote_option",
        "saved_at",
        "SAVED_AT",
        "actor",
        "source_reference",
        "currency",
        "Valid_Until",
        "transaction_type",
        "Effective_Date",
        "fee",
        "Fee_Charged",
        "full_term_premium",
        "total_charged",
    ],
)
def test_the_reference_takes_no_name_haute_or_the_store_holds_beside_it(name: str) -> None:
    # As the editor sends a rename: quote_details whole, its first column under the new name,
    # and every table's head with it.
    renamed = form().model_dump(mode="json", by_alias=True)
    for table in renamed["schema"]["tables"]:
        for block in ("inputs", "outputs"):
            if table[block] and table[block][0]["name"] == REFERENCE:
                table[block][0]["name"] = name

    with pytest.raises(ValidationError, match="The quote's reference cannot be named"):
        FormSpec.model_validate(renamed)


@pytest.mark.parametrize("name", ["stage", "currency"])
def test_the_forms_files_refuse_a_reference_under_a_name_it_cannot_take(
    tmp_path: Path, name: str
) -> None:
    config = _folder(tmp_path)
    files = dict(folder_files(form(), tmp_path / config.form))
    files["schema/quote_details.json"] = json.dumps({"reference": name, "columns": []}).encode()

    with pytest.raises(WorkbenchError, match=f"The quote's reference cannot be named {name}"):
        form_from_files(config, files)


@pytest.mark.parametrize("name", sorted(QUOTE_DETAILS_RETIRED))
def test_a_reference_under_a_retired_name_is_refused_never_renamed(name: str) -> None:
    """An earlier Haute's quote_details led with quote_reference, so one led by a column it no
    longer makes names the reference so: refused, where dropping the column as an earlier
    form's would rename the reference quote_reference unasked."""
    with pytest.raises(
        ValidationError,
        match=f"cannot be named {name}: quote_details held a column of that name in an earlier",
    ):
        form(name)


def test_the_names_the_reference_cannot_take_are_the_stores_own() -> None:
    # The reference is a column of quote_details and of haute_activity: it takes the name of
    # no other column of either. A store column added without being listed fails here.
    schema = store_schema(form())
    activity = {column.name for column in schema.activity.columns} - set(schema.identity)

    assert (STORE_COLUMN_NAMES | activity) - QUOTE_DETAILS_FIXED_NAMES == STORE_OWN_NAMES


@pytest.mark.meta
def test_the_editor_refuses_the_names_the_server_does() -> None:
    # The editor says why a name cannot be the reference's before the form is sent: its list
    # of the store's own names is the server's.
    source = Path(__file__).resolve().parents[1] / "frontend" / "src" / "utils" / "workbenchForm.ts"
    held = re.search(
        r"const STORE_OWN_NAMES: ReadonlySet<string> = new Set\(\[(.*?)\]\)",
        source.read_text(encoding="utf-8"),
        re.DOTALL,
    )

    assert held is not None, "workbenchForm.ts has no STORE_OWN_NAMES"
    assert set(re.findall(r'"(\w+)"', held.group(1))) == STORE_OWN_NAMES
    retired = re.search(
        r"const QUOTE_DETAILS_RETIRED: ReadonlySet<string> = new Set\(\[(.*?)\]\)",
        source.read_text(encoding="utf-8"),
        re.DOTALL,
    )
    assert retired is not None, "workbenchForm.ts has no QUOTE_DETAILS_RETIRED"
    assert set(re.findall(r'"(\w+)"', retired.group(1))) == QUOTE_DETAILS_RETIRED


def test_a_table_led_by_the_identity_under_another_name_is_refused() -> None:
    carried_to_some = {
        "name": "policy",
        "inputs": [
            {"name": DEFAULT_REFERENCE, "type": "str"},
            {"name": QUOTE_OPTION, "type": "int"},
            {"name": "region", "type": "str"},
        ],
    }

    with pytest.raises(ValidationError) as refused:
        form(REFERENCE, carried_to_some)

    said = str(refused.value)
    assert "policy leads with quote_reference and quote_option" in said
    assert "names the quote's reference policy_number" in said


def test_a_clash_under_the_references_new_name_is_named_as_one() -> None:
    clash = {
        "name": "policy",
        "inputs": [{"name": "region", "type": "str"}, {"name": REFERENCE, "type": "str"}],
    }

    spec = form(REFERENCE, clash)

    table = next(each for each in spec.data_schema.tables if each.name == "policy")
    assert not holds_identity(table)
    [said] = identity_clashes(spec)
    assert said.startswith("policy.policy_number has a name Haute keeps for the quote's identity")
    assert "takes policy_number and quote_option" in said


# ── Read alone and read with the form ────────────────────────────────────────────

#: Heads a table's block can start with: the identity as Haute makes it, a Text column given a
#: label before a column of the table's own named quote_option, that column alone, and none.
_HEADS: dict[str, list[dict[str, Any]]] = {
    "identity": [],
    "labelled": [
        {"name": "customer", "type": "str", "label": "Customer"},
        {"name": QUOTE_OPTION, "type": "int"},
    ],
    "required": [
        {"name": "customer", "type": "str", "required": True},
        {"name": QUOTE_OPTION, "type": "int"},
    ],
    "option_alone": [{"name": QUOTE_OPTION, "type": "int"}],
    "option_labelled": [
        {"name": "customer", "type": "str"},
        {"name": QUOTE_OPTION, "type": "int", "label": "Option"},
    ],
}


def _tables(head_columns: list[dict[str, Any]], side: str, rows: str) -> dict[str, Any]:
    index = [{"name": "row_number", "type": "int", "index": "numbered"}] if rows == "many" else []
    own = [{"name": "value", "type": "float"}]
    if side == "inputs":
        return {"name": "t", "rows": rows, "inputs": [*head_columns, *index, *own]}
    if side == "outputs":
        return {"name": "t", "rows": rows, "outputs": [*head_columns, *index, *own]}
    return {
        "name": "t",
        "rows": rows,
        "inputs": [*head_columns, *index, *own],
        "outputs": [{"name": "priced", "type": "float"}],
    }


@pytest.mark.parametrize(
    ("kind", "side", "rows", "reference"),
    list(
        itertools.product(
            _HEADS, ("inputs", "outputs", "both"), ("one", "many"), (DEFAULT_REFERENCE, REFERENCE)
        )
    ),
)
def test_a_table_leads_with_the_identity_in_every_reading_or_in_none(
    kind: str, side: str, rows: str, reference: str
) -> None:
    # A node's table holds names and types alone: read by its place, a labelled Text column
    # before a column of the table's own named quote_option would be taken for the identity.
    spec = form(reference, _tables(_HEADS[kind], side, rows))
    table = next(each for each in spec.data_schema.tables if each.name == "t")

    leads = holds_identity(table)

    assert leads == (kind == "identity")
    assert leads == any(led_by(block) == reference for block in (table.inputs, table.outputs))
    sides = [each for each in (*input_tables(spec), *output_tables(spec)) if each.name == "t"]
    assert sides, "the table is a port of a node"
    for node_table in sides:
        assert carries_identity(node_table) == leads
        assert node_table.reference == (reference if leads else None)
        given = [column.name for column in request_columns(node_table)]
        held = [column.name for column in node_table.columns]
        assert given == (held[2:] if leads else held)
        if leads:
            assert held[:2] == [reference, QUOTE_OPTION]


def test_a_bare_text_column_before_a_tables_own_quote_option_is_refused() -> None:
    # The one shape place and name could disagree on in the form itself.
    bare = [{"name": "customer", "type": "str"}, {"name": QUOTE_OPTION, "type": "int"}]

    with pytest.raises(ValidationError, match="t leads with customer and quote_option"):
        form(REFERENCE, _tables(bare, "inputs", "one"))


def test_a_nodes_table_holds_its_reference_at_its_head() -> None:
    [policy] = [each for each in input_tables(form()) if each.name == "policy"]
    raw = policy.model_dump(mode="json")

    with pytest.raises(ValidationError, match="starts with region"):
        WorkbenchTable.model_validate({**raw, "reference": "region"})
    with pytest.raises(ValidationError, match="reference"):
        WorkbenchTable.model_validate(
            {key: value for key, value in raw.items() if key != "reference"}
        )


# ── The form's files ─────────────────────────────────────────────────────────────


def _folder(tmp_path: Path) -> WorkbenchConfig:
    return WorkbenchConfig(enabled=True, project_root=tmp_path, form="rating/workbench")


def test_the_forms_files_hold_the_references_name_once(tmp_path: Path) -> None:
    spec = form()
    config = _folder(tmp_path)

    files = folder_files(spec, tmp_path / config.form)

    assert json.loads(files["schema/quote_details.json"])["reference"] == REFERENCE
    for path, content in files.items():
        if path.startswith("schema/") and path != "schema/quote_details.json":
            assert REFERENCE not in content.decode(), path
            assert QUOTE_OPTION not in content.decode(), path
    read, _ = form_from_files(config, files)
    assert read.reference == REFERENCE
    assert head(read, "policy") == [REFERENCE, QUOTE_OPTION]
    assert read.data_schema == spec.data_schema


def test_a_form_that_renames_nothing_writes_no_reference(tmp_path: Path) -> None:
    spec = form(DEFAULT_REFERENCE)

    files = folder_files(spec, tmp_path / "rating/workbench")

    assert "reference" not in json.loads(files["schema/quote_details.json"])


# ── The pipeline ─────────────────────────────────────────────────────────────────


def _request(**identity: Any) -> dict[str, Any]:
    return {
        QUOTE_DETAILS_NAME: identity,
        "policy": {"region": "north"},
        "vehicles": [{"row_number": 1, "reg": "AB12"}],
    }


def test_a_request_names_the_reference_under_the_forms_name() -> None:
    tables = input_tables(form())

    frames = read_quote(tables, _request(policy_number="P-1", quote_option=2))

    for port in ("policy_input", "vehicles_input"):
        assert frames[port].columns[:2] == [REFERENCE, QUOTE_OPTION]
        assert frames[port][REFERENCE].to_list() == ["P-1"]
    assert frames["quote_details_input"][REFERENCE].to_list() == ["P-1"]


def test_a_request_naming_the_old_name_is_refused_naming_the_new() -> None:
    tables = input_tables(form())

    with pytest.raises(WorkbenchInputError, match=r"quote_details\.policy_number is None"):
        read_quote(tables, _request(quote_reference="P-1", quote_option=1))


def test_the_stand_in_is_given_under_the_forms_name() -> None:
    tables = input_tables(form())

    assert with_stand_in(tables, {})[QUOTE_DETAILS_NAME] == {REFERENCE: "PREVIEW", QUOTE_OPTION: 1}
    assert null_quote(tables)[QUOTE_DETAILS_NAME][REFERENCE] == "PREVIEW"


def test_the_workbench_output_fills_the_identity_under_the_forms_name() -> None:
    spec = form()
    frames = read_quote(input_tables(spec), _request(policy_number="P-1", quote_option=2))
    [prices] = [each for each in output_tables(spec) if each.name == "prices"]
    filled = WorkbenchOutputTables(
        {
            "prices_output": pl.LazyFrame(
                {REFERENCE: [None], QUOTE_OPTION: [None], "total": [12.5]},
                schema=prices.frame_schema,
            )
        },
        (prices,),
    )

    answered = with_quote_identity(filled, frames)["prices_output"].collect()

    assert answered.to_dicts() == [{REFERENCE: "P-1", QUOTE_OPTION: 2, "total": 12.5}]


def test_an_exports_file_is_named_by_the_reference_under_the_forms_name() -> None:
    from haute._workbench_export import _file_name_problems, export_file_name

    spec = form()

    assert _file_name_problems(spec, "{policy_number}-{quote_option}") == []
    assert _file_name_problems(spec, "{quote_reference}-{quote_option}") == [
        "names its file by {quote_reference}, which is not a column of quote_details"
    ]
    details = {REFERENCE: "P-1", QUOTE_OPTION: 2}
    assert export_file_name("{policy_number}-{quote_option}", details) == "P-1-2.xlsx"


# ── Two releases ─────────────────────────────────────────────────────────────────


def _released(reference: str) -> dict[str, Any]:
    return form(reference).model_dump(mode="json", by_alias=True)


def test_two_releases_naming_the_reference_differently_share_every_field() -> None:
    fields = shared_fields(_released(DEFAULT_REFERENCE), _released(REFERENCE))

    assert fields.added == ()
    assert fields.removed == ()
    assert {table.name: table.columns for table in fields.tables} == {
        "transaction_details": ("full_term_premium", "fee"),
        "policy": ("premium",),
        "prices": ("total",),
    }


class _Side:
    def __init__(self, reference: str) -> None:
        self.form = _released(reference)


def test_impact_sends_the_reference_under_the_candidates_name() -> None:
    values = {
        QUOTE_DETAILS_NAME: [{DEFAULT_REFERENCE: "P-1", QUOTE_OPTION: "1", "insured": "Acme"}],
        "policy": [{"region": "north"}],
    }

    sent = _named_for(values, _Side(DEFAULT_REFERENCE), _Side(REFERENCE))  # type: ignore[arg-type]

    assert sent[QUOTE_DETAILS_NAME] == [{REFERENCE: "P-1", QUOTE_OPTION: "1", "insured": "Acme"}]
    assert sent["policy"] == [{"region": "north"}]
    # The same name on both sides: the values as they were.
    assert _named_for(values, _Side(REFERENCE), _Side(REFERENCE)) is values  # type: ignore[arg-type]


def test_a_release_that_only_renames_the_reference_moves_no_price_in_impact() -> None:
    from tests.test_workbench_impact import PRICING, Apps, FakeApp, _ok, _refused, _run

    def released(reference: str) -> dict[str, Any]:
        named = {
            "name": QUOTE_DETAILS_NAME,
            "rows": "one",
            "inputs": [
                {"name": reference, "type": "str"},
                {"name": QUOTE_OPTION, "type": "int"},
                {"name": "insured", "type": "str"},
            ],
        }
        policy = {"name": "policy_details", "inputs": [{"name": "exposure", "type": "float"}]}
        return {"version": 1, "name": "x", "schema": {"tables": [named, policy, PRICING]}}

    def priced_by(reference: str) -> Any:
        # As the app builds its request by its own form: the quote's reference under the
        # form's name, or the quote's values are refused.
        def pricing(values: Any) -> Any:
            if reference not in values[QUOTE_DETAILS_NAME][0]:
                return _refused(422, {"message": f"quote_details.{reference} is None"})
            premium = values["policy_details"][0]["exposure"] / 2
            return _ok({"tables": {"pricing_output": [{"premium": premium}]}, "request": {}})

        return pricing

    quotes = [("Q-000001", 1), ("Q-000002", 1)]
    held = {
        quote: {
            "policy_details": [{"exposure": 1000.0 * place}],
            QUOTE_DETAILS_NAME: [
                {DEFAULT_REFERENCE: quote[0], QUOTE_OPTION: "1", "insured": "Acme Ltd"}
            ],
        }
        for place, quote in enumerate(quotes, 1)
    }
    apps = Apps(
        FakeApp(
            "p1",
            form=released(DEFAULT_REFERENCE),
            quotes=quotes,
            values=held,
            pricing=priced_by(DEFAULT_REFERENCE),
        ),
        FakeApp("s1", form=released(REFERENCE), pricing=priced_by(REFERENCE)),
    )

    report = _run(apps)

    # Production prices its values as it holds them; staging is sent the same quote with
    # the reference under its own name, its value and the option as they were.
    assert apps.prod.priced() == list(held.values())
    assert [values[QUOTE_DETAILS_NAME] for values in apps.staging.priced()] == [
        [{REFERENCE: reference, QUOTE_OPTION: "1", "insured": "Acme Ltd"}]
        for reference, _ in quotes
    ]
    assert [quote.outcome for quote in report.quotes] == ["unchanged", "unchanged"]
    assert report.passed
    assert report.fields is not None
    assert (report.fields.added, report.fields.removed) == ((), ())


# ── The store ────────────────────────────────────────────────────────────────────


def test_a_quote_is_made_saved_listed_and_found_under_the_forms_name(tmp_path: Path) -> None:
    spec = form()
    target = Target("sqlite", f"sqlite:///{(tmp_path / 'store.sqlite').as_posix()}")
    target.make(spec)

    with open_book(target.url, spec, environment="dev", haute_version="1") as book:
        assert book.mismatch("quote") is None
        made = book.create(
            operation="operation-1",
            actor="ana",
            values={"policy": [{"region": "north"}], "vehicles": [{"reg": "AB12"}]},
            at=book.now(),
            reference="P-1",
        )
        managed = book.managed(made.quote, at=book.now(), actor="ana")
        listed = book.policies(actor="ana", search="p-1", sort="reference")
        policy = book.policy("P-1")
        opened = book.read("P-1", 1)

    assert made.quote.reference == "P-1"
    assert made.quote.details[REFERENCE] == "P-1"
    assert DEFAULT_REFERENCE not in made.quote.details
    assert managed[REFERENCE] == "P-1"
    assert [row.reference for row in listed.policies] == ["P-1"]
    assert [entry.reference for entry in policy.entries] == ["P-1"]
    assert opened.values[QUOTE_DETAILS_NAME][0][REFERENCE] == "P-1"
    assert target.read("SELECT policy_number, quote_option, reg FROM vehicles") == [
        ("P-1", 1, "AB12")
    ]
    assert target.read("SELECT policy_number, action FROM haute_activity") == [("P-1", "created")]


# ── The underwriter app ──────────────────────────────────────────────────────────


@pytest.fixture()
def renamed_project(tmp_path: Path) -> Iterator[Path]:
    """A workbench project whose sheets price through a generated pipeline, whose form names
    the quote's reference ``policy_number`` and which declares one environment of its quote
    store, as a release needs; the project root is put back after."""
    from tests.test_workbench_app import PROJECT_TABLES, write_sheets
    from tests.test_workbench_output import _priced, _write

    original = current_project().root
    use_project(tmp_path)
    settings = [
        "[project]",
        'name = "motor"',
        'pipeline = "main.py"',
        "",
        "[workbench]",
        "enabled = true",
        "",
        "[workbench.app]",
        'host = "azure-container-apps"',
        "",
        "[workbench.store.staging]",
        'provider = "sqlite"',
        "",
    ]
    (tmp_path / "haute.toml").write_text("\n".join(settings), encoding="utf-8")
    _write(_priced(), tmp_path, "main")
    write_sheets(tmp_path, [details(REFERENCE), *PROJECT_TABLES])
    yield tmp_path
    use_project(original)


def test_a_release_naming_the_reference_prices_and_keeps_quotes_under_it(
    renamed_project: Path,
) -> None:
    from haute._workbench_app import build_release
    from tests.test_workbench_app import PROJECT_VALUES, SIGNED_IN, _client, _price

    directory = renamed_project / "build" / "app"
    build_release(renamed_project, directory)
    client = _client(directory, local_principal="analyst@example.com")

    priced = _price(
        client, {**PROJECT_VALUES, QUOTE_DETAILS_NAME: [{REFERENCE: "A-1", QUOTE_OPTION: "1"}]}
    )

    # Priced under the quote's own identity, which every output row holds under the form's
    # name for the reference.
    assert priced.status_code == 200, priced.text
    assert priced.json()["tables"]["pricing"] == [
        {REFERENCE: "A-1", QUOTE_OPTION: 1, "premium": 100.0, "limit": 1000.0, "referral": "none"}
    ]
    old = _price(
        client,
        {**PROJECT_VALUES, QUOTE_DETAILS_NAME: [{DEFAULT_REFERENCE: "A-1", QUOTE_OPTION: "1"}]},
    )
    assert old.status_code == 422
    assert "quote_details.policy_number" in old.text

    # A quote made, listed, found and opened through the app's routes, which name it
    # `reference` whatever the form calls the column.
    release = client.get("/api/app/release", headers=SIGNED_IN).json()
    made = client.post(
        "/api/app/quotes",
        json={
            "operation": "operation-000001",
            "form_revision": release["form_revision"],
            "release": release["id"],
            "values": PROJECT_VALUES,
            "reference": "P-7",
        },
        headers=SIGNED_IN,
    )
    assert made.status_code == 200, made.text
    quote = made.json()["quote"]
    assert (quote["reference"], quote["option"]) == ("P-7", 1)
    assert quote["details"][REFERENCE] == "P-7"
    assert DEFAULT_REFERENCE not in quote["details"]
    listed = client.get(
        "/api/app/quotes",
        params={"view": "team", "search": "p-7", "sort": "reference"},
        headers=SIGNED_IN,
    )
    assert [each["reference"] for each in listed.json()["quotes"]] == ["P-7"]
    opened = client.get("/api/app/quotes/P-7/1", headers=SIGNED_IN).json()
    assert opened["values"][QUOTE_DETAILS_NAME][0][REFERENCE] == "P-7"
    assert opened["request"][QUOTE_DETAILS_NAME][REFERENCE] == "P-7"
