"""``transaction_details``, Haute's own table of what each quote charges (specs/workbench): what
the form holds of it, the names and charges it refuses, who types which column, and its file,
held to the examples the view's copy of the rules is held to."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from haute._workbench_amounts import (
    TRANSACTION_NAME,
    Charge,
    TransactionType,
    amount_kind,
    charge_problem,
    field_name_problem,
    made_columns,
    unread_on,
)
from haute._workbench_charge import rounded_amount
from haute._workbench_config import WorkbenchConfig
from haute._workbench_folder import folder_files, form_from_files
from haute._workbench_form import (
    QUOTE_DETAILS_NAME,
    Condition,
    FormSpec,
    SchemaTable,
    WorkbenchFormError,
    blank_form,
    identity_clashes,
    locked_inputs,
    render_form,
    typed_on,
    untyped_inputs,
    with_own_tables,
    worked_out,
)
from haute._workbench_tables import (
    input_tables,
    output_tables,
    pipeline_tables,
    port_tables,
    quote_request,
    starting_value,
    stored_quote,
)
from haute._workbench_visibility import condition_fits
from tests._workbench_helpers import tables_form

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "frontend/src/utils/__tests__/fixtures/transactionAmounts.json"
)
EXAMPLES: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
TABLE = EXAMPLES["table"]
IDENTITY = ["quote_reference", "quote_option"]
#: The columns saying what an entry is, which lead the table.
ENTRY = [
    "transaction_type",
    "effective_date",
    "rates_basis",
    "rating_date",
    "cancelled_from_inception",
    "cancellation_reason",
]
LEVY = {"name": "levy", "charge": {"charged": "term"}}
SURVEY = {"name": "survey_fee", "charge": {"charged": "once", "on": ["new"]}}


def form_with(given: dict[str, Any] | None, *others: dict[str, Any]) -> FormSpec:
    """A form as one is read whose ``transaction_details`` holds *given*, none of it when None,
    before *others*, the project's own tables."""
    data = blank_form("Marine").model_dump(mode="json", by_alias=True)
    details = data["schema"]["tables"][0]
    amounts = [] if given is None else [{"name": TRANSACTION_NAME, **given}]
    data["schema"]["tables"] = [details, *amounts, *others]
    return FormSpec.model_validate(data)


def amounts_of(form: FormSpec) -> SchemaTable:
    second = form.data_schema.tables[1]
    assert second.name == TRANSACTION_NAME
    return second


EXAMPLE = form_with(TABLE["given"])


# ── What a form holds ─────────────────────────────────────────────────────────


def test_the_table_holds_its_fields_and_the_columns_haute_makes() -> None:
    table = amounts_of(EXAMPLE)
    assert [column.name for column in table.inputs] == [*IDENTITY, *TABLE["inputs"]]
    assert [column.name for column in table.outputs] == TABLE["outputs"]
    assert table.rows == "one"
    held = {column.name: column for column in table.columns}
    # An amount has the premium's decimal places, whatever its field was given, and shows as
    # its field does.
    decimals = {c.decimal_places for c in table.columns[2:] if c.type == "float"}
    assert decimals == {TABLE["decimal_places"]}
    assert {name: held[name].number_format for name in TABLE["shown_as"]} == TABLE["shown_as"]
    assert (held["full_term_premium"].label, held["levy"].label) == (
        "Full-term premium",
        "Fire levy",
    )
    assert (held["refund_fees"].type, held["override_reason"].type) == ("bool", "str")


def test_a_form_from_before_the_table_takes_it_after_quote_details() -> None:
    own = {"name": "policy", "rows": "one", "inputs": [{"name": "age", "type": "int"}]}
    form = form_with(None, own)
    names = [table.name for table in form.data_schema.tables]
    assert names == [QUOTE_DETAILS_NAME, TRANSACTION_NAME, "policy"]
    assert amounts_of(form) == amounts_of(blank_form("Marine"))
    assert {column.decimal_places for column in amounts_of(form).outputs} == {2}


def test_the_table_is_put_second_wherever_a_form_holds_it() -> None:
    data = EXAMPLE.model_dump(mode="json", by_alias=True)
    data["schema"]["tables"].reverse()
    assert FormSpec.model_validate(data).data_schema == EXAMPLE.data_schema


@pytest.mark.parametrize("reference", ["quote_reference", "policy_number"])
def test_a_form_reads_back_as_it_was_written(reference: str) -> None:
    data = EXAMPLE.model_dump(mode="json", by_alias=True)
    for table in data["schema"]["tables"]:
        table["inputs"][0]["name"] = reference
    form = FormSpec.model_validate(data)
    table = amounts_of(form)
    assert [column.name for column in table.inputs[:2]] == [reference, "quote_option"]
    assert table.inputs[2:] == amounts_of(EXAMPLE).inputs[2:]
    assert FormSpec.model_validate(form.model_dump(by_alias=True)) == form
    assert FormSpec.model_validate(json.loads(render_form(form))).data_schema == form.data_schema


def test_a_form_without_quote_details_is_given_both_tables() -> None:
    data = blank_form("Marine").model_dump(mode="json", by_alias=True)
    data["schema"]["tables"] = []
    bare = FormSpec.model_validate(data)
    assert bare.data_schema.tables == []
    given = with_own_tables(bare)
    assert [table.name for table in given.data_schema.tables] == [
        QUOTE_DETAILS_NAME,
        TRANSACTION_NAME,
    ]
    assert with_own_tables(given) is given


# ── What it refuses ───────────────────────────────────────────────────────────


def refusal(given: dict[str, Any], *others: dict[str, Any]) -> str:
    with pytest.raises(ValidationError) as refused:
        form_with(given, *others)
    return str(refused.value.errors()[0]["msg"])


@pytest.mark.parametrize(
    ("given", "said"),
    [
        (
            {"inputs": [{"name": "sum_insured", "type": "float"}]},
            "sum_insured is no field of it, as it does not say how it is charged: a table of "
            "the project's own takes another name",
        ),
        (
            {"rows": "many", "inputs": [{"name": "line", "type": "int", "index": "numbered"}]},
            "one row for each: name yours otherwise",
        ),
        (
            {"outputs": [{"name": "total", "charge": {"charged": "term"}}]},
            "transaction_details.total cannot be named so: Haute makes total_charged",
        ),
        (
            {"outputs": [LEVY, {"name": "levy_charged", "charge": {"charged": "term"}}]},
            "transaction_details already has a column named levy_charged",
        ),
        ({"outputs": [LEVY | {"type": "int"}]}, "levy is an amount, so it is a Decimal"),
        ({"inputs": [LEVY]}, "levy is typed, so it is charged once"),
        (
            {
                "outputs": [
                    {"name": "notice", "charge": {"charged": "once", "on": ["cancellation"]}}
                ]
            },
            "notice is an output, and no pipeline runs on a cancellation",
        ),
        (
            {"inputs": [{"name": "notice", "charge": {"charged": "once"}}]},
            "notice is charged once, so it says on what",
        ),
        (
            {"inputs": [{"name": "full_term_premium"}]},
            "full_term_premium is Haute's, one of its outputs",
        ),
        (
            {
                "outputs": [
                    {"name": "full_term_premium", "charge": {"charged": "once", "on": ["new"]}}
                ]
            },
            "full_term_premium is Haute's, and how it is charged is not changed",
        ),
        ({"outputs": [LEVY | {"required": True, "min": 1}]}, "levy takes no required, min"),
        ({"inputs": [{"name": "fee", "options": ["25"]}]}, "fee takes no options"),
        ({"outputs": [{"name": "fee"}]}, "fee is Haute's, one of its inputs"),
        (
            {"inputs": [SURVEY | {"cancellation_default": "50"}]},
            "survey_fee holds a default for cancellations, which only a field of "
            "transaction_details typed on MTAs too takes",
        ),
        (
            {"outputs": [LEVY | {"cancellation_default": "50"}]},
            "levy holds a default for cancellations",
        ),
    ],
)
def test_what_is_no_field_is_refused(given: dict[str, Any], said: str) -> None:
    assert said in refusal(given)


def test_what_a_field_charges_is_found_by_the_columns_made_for_it() -> None:
    """The full-term premium's are the premium's, as what an entry charges is no full-term one."""
    made = [column.name for column in made_columns(["full_term_premium", "levy"])]
    assert made[:4] == ["premium_override", "premium_charged", "levy_override", "levy_charged"]
    fields = dict.fromkeys(("full_term_premium", "levy"), True)
    kinds = [amount_kind(name, fields) for name in ("full_term_premium", *made[:4])]
    assert kinds == ["priced", "typed", "worked_out", "typed", "worked_out"]
    assert amount_kind("full_term_premium_charged", fields) is None


def test_a_field_named_as_the_quotes_identity_is_refused_not_dropped() -> None:
    levy = LEVY | {"name": "quote_option"}
    assert "already has a column named quote_option" in refusal({"outputs": [levy]})


def test_only_a_field_of_the_table_says_how_it_is_charged() -> None:
    own = {"name": "policy", "rows": "one", "outputs": [LEVY | {"type": "float"}]}
    assert "policy.levy says how it is charged, which only a field of" in refusal({}, own)


@pytest.mark.parametrize("case", EXAMPLES["names"], ids=lambda case: case["name"][:30])
def test_a_fields_name_leaves_every_column_its_own(case: dict[str, Any]) -> None:
    standard = ["full_term_premium", "fee"]
    problem = field_name_problem(case["name"], [*standard, *case["beside"]], IDENTITY, 63)
    assert problem == case["taken"]


@pytest.mark.parametrize("case", EXAMPLES["charges"])
def test_how_a_field_can_be_charged(case: dict[str, Any]) -> None:
    charge = Charge.model_validate(case["charge"])
    assert charge_problem(charge, output=case["output"]) == case["problem"]


def _saying(column: str, **settings: Any) -> dict[str, Any]:
    """The form's settings of one *column* that says what an entry is."""
    data = EXAMPLE.model_dump(mode="json", by_alias=True)
    held = next(c for c in data["schema"]["tables"][1]["inputs"] if c["name"] == column)
    held.update(settings)
    return data


def test_a_cancellations_reason_takes_a_label_and_allowed_values(tmp_path: Path) -> None:
    allowed = {
        "options": ["Sold", "Not taken up"],
        "options_source": {"file": "reasons.csv", "column": "reason"},
    }
    form = FormSpec.model_validate(_saying("cancellation_reason", label="Why", **allowed))
    held = {column.name: column for column in amounts_of(form).inputs}
    reason = held["cancellation_reason"]
    assert (reason.label, reason.options) == ("Why", ["Sold", "Not taken up"])
    files = folder_files(form, tmp_path)
    assert json.loads(files["schema/transaction_details.json"])["columns"] == [
        {
            "name": "cancellation_reason",
            "label": "Why",
            "options_source": {"file": "reasons.csv", "column": "reason"},
        }
    ]
    read, _ = form_from_files(config(tmp_path), files, lambda *_: ["Sold", "Not taken up"])
    assert amounts_of(read) == amounts_of(form)


@pytest.mark.parametrize(
    ("column", "settings", "said"),
    [
        (
            "transaction_type",
            {"options": ["new"]},
            "transaction_type is set by the underwriter app and takes no rules or default",
        ),
        (
            "rating_date",
            {"required": True},
            "rating_date is set by the underwriter app and takes no rules or default",
        ),
        ("effective_date", {"required": True}, "transaction_details.effective_date takes no"),
        (
            "cancellation_reason",
            {"default_value": "Sold"},
            "transaction_details.cancellation_reason takes no default_value",
        ),
        (
            "rates_basis",
            {"options": ["Inception"]},
            "transaction_details.rates_basis takes no options",
        ),
    ],
)
def test_a_setting_a_column_saying_what_an_entry_is_does_not_take_is_refused(
    column: str, settings: dict[str, Any], said: str
) -> None:
    with pytest.raises(ValidationError, match=re.escape(said)):
        FormSpec.model_validate(_saying(column, **settings))


# ── Who fills each column ─────────────────────────────────────────────────────


def test_each_column_is_typed_priced_or_worked_out() -> None:
    table = amounts_of(EXAMPLE)
    fields = {name: table.is_output(name) for name in table.amounts}
    assert {name: amount_kind(name, fields) for name in TABLE["kinds"]} == TABLE["kinds"]
    made = {name for name, kind in TABLE["kinds"].items() if kind == "worked_out"}
    assert {name for name in TABLE["kinds"] if worked_out(table, name)} == made


def test_which_entries_each_column_is_typed_on() -> None:
    details, amounts = EXAMPLE.data_schema.tables

    def answered(table: SchemaTable, names: dict[str, Any]) -> dict[str, Any]:
        held = {name: typed_on(table, name) for name in names}
        return {name: None if on is None else sorted(on) for name, on in held.items()}

    for table, typed in (
        (amounts, TABLE["typed_on"]),
        (details, EXAMPLES["quote_details"]["typed_on"]),
    ):
        asked = {name: None if on is None else sorted(on) for name, on in typed.items()}
        assert answered(table, typed) == asked


def test_a_column_takes_no_typing_on_the_entries_it_is_not_typed_on() -> None:
    # The quote's identity, what it is and whose rates price it are typed on none.
    set_by_haute = {name for name, on in TABLE["typed_on"].items() if on is None}
    for kind in ("new", "mta", "cancellation"):
        locked = {
            name
            for table, name in locked_inputs(EXAMPLE.data_schema, kind)
            if table == TRANSACTION_NAME
        }
        asked = {n for n, on in TABLE["typed_on"].items() if on is not None and kind not in on}
        assert locked & TABLE["typed_on"].keys() - set_by_haute == asked - set(TABLE["outputs"])
        empty = {
            name
            for table, name in untyped_inputs(EXAMPLE.data_schema, kind)
            if table == TRANSACTION_NAME
        }
        # What Haute works out is of every entry, though nobody types it.
        assert empty & {"premium_charged", "total_charged"} == set()
        typed = {name for name in locked if not worked_out(amounts_of(EXAMPLE), name)}
        assert empty == typed - set_by_haute


# ── In the pipeline and in a request ──────────────────────────────────────────


def test_the_pipeline_reads_what_the_entry_is_and_fills_the_outputs() -> None:
    [_, sent] = input_tables(EXAMPLE)
    assert [column.name for column in sent.columns] == [
        *IDENTITY,
        *(name for name in TABLE["inputs"] if not name.endswith("_charged")),
    ]
    [_, read] = port_tables(pipeline_tables(EXAMPLE))
    assert read.port == "transaction_details_input"
    assert [column.name for column in read.columns] == [*IDENTITY, *ENTRY]
    [outputs] = port_tables(output_tables(EXAMPLE))
    assert outputs.port == "transaction_details_output"
    # The pipeline fills the fee too, on a new quote.
    assert [column.name for column in outputs.columns] == [*IDENTITY, *TABLE["outputs"], "fee"]


def test_a_request_holds_what_is_typed_and_none_of_what_haute_works_out() -> None:
    typed = {"fee": "25", "premium_override": "160", "override_reason": "Agreed"}
    values = {
        TRANSACTION_NAME: [
            {
                **{"transaction_type": "mta", "effective_date": "2027-03-01"},
                **{**typed, "premium_charged": "9999", "total_charged": "9999"},
            }
        ],
    }
    asked = {
        **{"transaction_type": "mta", "effective_date": "2027-03-01"},
        **{"fee": 25, "premium_override": 160, "override_reason": "Agreed"},
    }
    assert quote_request(EXAMPLE, values)[TRANSACTION_NAME] == asked
    # An Export writes them all, as the quote's own.
    held = stored_quote(EXAMPLE, values)[TRANSACTION_NAME]
    assert held == {**asked, "premium_charged": 9999, "total_charged": 9999}


@pytest.mark.parametrize("case", EXAMPLES["rounded"], ids=lambda case: str(case["value"]))
def test_an_amount_is_rounded_by_the_number_it_is_written_as(case: dict[str, Any]) -> None:
    assert rounded_amount(case["value"], case["places"]) == case["is"]


def test_a_typed_amount_is_rounded_as_it_is_read_and_no_other_number() -> None:
    typed = {"fee": "£1,000.005", "premium_override": "-0.005", "override_reason": "0.005"}
    values = {"transaction_details": [{"transaction_type": "mta", **typed}]}

    request = quote_request(tables_form([]), values)

    # Under one place each way as binary floats, and text is what was typed.
    assert request["transaction_details"] == {
        "transaction_type": "mta",
        "fee": 1000.01,
        "premium_override": -0.01,
        "override_reason": "0.005",
    }


def test_a_request_holds_nothing_typed_on_another_entry() -> None:
    """Its cells are empty there, a box among them: only on a cancellation is Refund fees one
    left unticked, which is not to refund them."""
    typed = {name: "10" for name in TABLE["typed_on"] if name.endswith(("fee", "_override"))}
    says = {
        "effective_date": "2027-03-01",
        "rates_basis": "Inception",
        "cancellation_reason": "Sold",
        "cancelled_from_inception": False,
    }
    sent = {**typed, **says, "override_reason": "Agreed", "refund_fees": False}
    for kind in ("new", "mta", "cancellation"):
        values = {
            QUOTE_DETAILS_NAME: [{"insured": "Acme"}],
            TRANSACTION_NAME: [{"transaction_type": kind, **sent}],
        }
        request = quote_request(EXAMPLE, values)
        on = {n for n, entries in TABLE["typed_on"].items() if entries and kind in entries}
        assert request[TRANSACTION_NAME].keys() == {"transaction_type", *on}
        assert request[QUOTE_DETAILS_NAME]["insured"] == "Acme"


def test_each_entry_starts_with_the_defaults_of_what_is_typed_on_it() -> None:
    """The fee's an MTA's and a cancellation's own; a new quote's is the pipeline's."""
    alone = {"charged": "once", "on": ["cancellation"]}
    fields = [
        {"name": "fee", "default_value": "25", "cancellation_default": "50"},
        SURVEY | {"default_value": "40"},
        {"name": "notice_fee", "default_value": "5", "charge": alone},
    ]
    table = amounts_of(form_with({"inputs": fields}))

    def starts(kind: TransactionType) -> dict[str, Any]:
        held = {column.name: starting_value(table, column, kind) for column in table.columns}
        return {name: start for name, start in held.items() if start is not None}

    assert starts("new") == {"survey_fee": "40"}
    assert starts("mta") == {"fee": "25"}
    assert starts("cancellation") == {"fee": "50", "notice_fee": "5"}


def test_only_a_field_typed_on_mtas_and_cancellations_holds_a_default_for_each() -> None:
    age = {"name": "age", "type": "int", "cancellation_default": "50"}
    own = {"name": "policy", "rows": "one", "inputs": [age]}
    assert "policy.age holds a default for cancellations" in refusal({}, own)


def test_the_pipeline_fills_the_fee_on_a_new_quote_and_no_other_input() -> None:
    table = amounts_of(EXAMPLE)
    assert [column.name for column in table.priced_inputs()] == ["fee"]
    assert [column.name for column in table.priced_inputs("new")] == ["fee"]
    assert table.priced_inputs("mta") == table.priced_inputs("cancellation") == []
    assert (unread_on("new"), unread_on("mta")) == (frozenset(), {"fee"})


def test_no_condition_tests_the_fee_which_the_pipeline_fills_after_what_shows_is_decided() -> None:
    def fits(column: str) -> bool:
        condition = Condition(table=TRANSACTION_NAME, column=column, op="above", values=["0"])
        return condition_fits(EXAMPLE, condition)

    assert [
        fits(name) for name in ("inspection_fee", "full_term_premium", "fee", "fee_charged")
    ] == [
        True,
        True,
        False,
        False,
    ]


# ── The project's file ────────────────────────────────────────────────────────


def config(tmp_path: Path) -> WorkbenchConfig:
    return WorkbenchConfig(enabled=True, project_root=tmp_path, form="rating/workbench")


def test_the_file_holds_what_the_project_sets_and_its_own_fields_alone(tmp_path: Path) -> None:
    files = folder_files(EXAMPLE, tmp_path)
    assert json.loads(files["form.json"])["schema"] == [QUOTE_DETAILS_NAME, TRANSACTION_NAME]
    assert json.loads(files["schema/transaction_details.json"]) == {
        "inputs": [
            {"name": "fee", "default_value": "25", "cancellation_default": "50"},
            {"name": "inspection_fee", "charge": {"charged": "once", "on": ["new", "mta"]}},
            {"name": "short_notice_fee", "charge": {"charged": "once", "on": ["cancellation"]}},
        ],
        "outputs": [
            {"name": "full_term_premium", "number_format": "currency_gbp", "decimal_places": 0},
            {"name": "levy", "label": "Fire levy", "charge": {"charged": "term"}},
            {"name": "commission", "charge": {"charged": "term", "in_total": False}},
            {"name": "option", "charge": {"charged": "once", "on": ["mta"]}},
        ],
    }
    read, _ = form_from_files(config(tmp_path), files)
    assert read.data_schema == EXAMPLE.data_schema


def test_a_project_from_before_the_table_takes_it_and_is_written_with_it(tmp_path: Path) -> None:
    own = {"name": "policy", "rows": "one", "inputs": [{"name": "age", "type": "int"}]}
    now = folder_files(form_with(None, own), tmp_path)
    before = {path: data for path, data in now.items() if "transaction_details" not in path}
    index = json.loads(before["form.json"])
    index["schema"].remove(TRANSACTION_NAME)
    before["form.json"] = json.dumps(index).encode()
    read, _ = form_from_files(config(tmp_path), before)
    assert folder_files(read, tmp_path) == now
    # An error in a table after it still names its own file.
    policy = json.loads(before["schema/policy.json"])
    policy["inputs"][0]["index"] = "numbered"
    before["schema/policy.json"] = json.dumps(policy).encode()
    with pytest.raises(WorkbenchFormError, match=r"schema/policy\.json: .*only a many-row"):
        form_from_files(config(tmp_path), before)


@pytest.mark.parametrize(
    ("held", "said"),
    [
        ({"outputs": [{"name": "levy"}]}, "levy does not say how it is charged"),
        (
            {"outputs": [{"name": "full_term_premium", "charge": {"charged": "term"}}]},
            "full_term_premium is Haute's",
        ),
        (
            {"inputs": [{"name": "full_term_premium"}]},
            "full_term_premium is Haute's, one of the outputs",
        ),
        ({"outputs": [LEVY | {"required": True}]}, "levy is an output and holds required"),
        (
            {"outputs": [LEVY | {"decimal_places": 3}]},
            "decimal_places, which full_term_premium gives",
        ),
        ({"outputs": [LEVY, LEVY]}, "a field is given twice"),
        ({"outputs": [LEVY | {"type": "float"}]}, "outputs.0.type"),
    ],
)
def test_a_file_holding_what_a_field_does_not_take_is_refused(
    tmp_path: Path, held: dict[str, Any], said: str
) -> None:
    files = folder_files(EXAMPLE, tmp_path)
    files["schema/transaction_details.json"] = json.dumps(held).encode()
    with pytest.raises(WorkbenchFormError) as refused:
        form_from_files(config(tmp_path), files)
    assert "schema/transaction_details.json" in refused.value.message
    assert said in refused.value.message


def test_the_index_lists_the_table_straight_after_quote_details(tmp_path: Path) -> None:
    own = {"name": "policy", "rows": "one", "inputs": [{"name": "age", "type": "int"}]}
    files = folder_files(form_with(None, own), tmp_path)
    index = json.loads(files["form.json"])
    index["schema"] = [QUOTE_DETAILS_NAME, "policy", TRANSACTION_NAME]
    files["form.json"] = json.dumps(index).encode()
    with pytest.raises(WorkbenchFormError, match="straight after quote_details"):
        form_from_files(config(tmp_path), files)


def test_no_other_tables_file_says_how_a_column_is_charged(tmp_path: Path) -> None:
    own = {"name": "policy", "rows": "one", "inputs": [{"name": "age", "type": "int"}]}
    form = form_with(None, own)
    assert identity_clashes(form) == []
    files = folder_files(form, tmp_path)
    assert b"charge" not in files["schema/policy.json"]
    policy = {"rows": "one", "outputs": [LEVY | {"type": "float"}]}
    files["schema/policy.json"] = json.dumps(policy).encode()
    with pytest.raises(WorkbenchFormError, match=r"schema/policy\.json: outputs\.0\.charge"):
        form_from_files(config(tmp_path), files)
