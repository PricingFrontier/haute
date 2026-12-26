"""``transaction_details``, Haute's own table of what each quote charges (specs/workbench): what
the form holds of it, what it refuses, who types which column, how a project's own columns there
behave, and its file, held to the examples the view's copy of the rules is held to."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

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
from haute._workbench_transaction import (
    CHARGE_NAMES,
    HAUTE_NAMES,
    MONEY,
    TRANSACTION_NAME,
    WORKED_OUT,
    TransactionType,
    priced_on,
    unread_on,
)
from haute._workbench_visibility import condition_fits
from tests._workbench_helpers import tables_form

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "frontend/src/utils/__tests__/fixtures/transactionDetails.json"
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
LEVY = {"name": "levy", "type": "float"}
DAYS = {"name": "laid_up_days", "type": "int"}


def form_with(given: dict[str, Any] | None, *others: dict[str, Any]) -> FormSpec:
    """A form as one is read whose ``transaction_details`` holds *given*, none of it when None,
    before *others*, the project's own tables."""
    data = blank_form("Marine").model_dump(mode="json", by_alias=True)
    details = data["schema"]["tables"][0]
    amounts = [] if given is None else [{"name": TRANSACTION_NAME, **given}]
    data["schema"]["tables"] = [details, *amounts, *others]
    return FormSpec.model_validate(data)


def transaction_of(form: FormSpec) -> SchemaTable:
    second = form.data_schema.tables[1]
    assert second.name == TRANSACTION_NAME
    return second


EXAMPLE = form_with(TABLE["given"])


# ── What a form holds ─────────────────────────────────────────────────────────


def test_the_table_leads_with_hautes_columns_and_holds_the_projects_own_after_them() -> None:
    table = transaction_of(EXAMPLE)
    assert [column.name for column in table.inputs] == [*IDENTITY, *TABLE["inputs"]]
    assert [column.name for column in table.outputs] == TABLE["outputs"]
    assert table.rows == "one"
    held = {column.name: column for column in table.columns}
    assert {name for name in held if name not in (*IDENTITY, *HAUTE_NAMES)} == set(TABLE["own"])
    # Every amount shows as the premium does, and a project's own column as its own settings say.
    shown = {
        name: {key: getattr(held[name], key) for key in settings}
        for name, settings in TABLE["shown_as"].items()
    }
    assert shown == TABLE["shown_as"]
    assert MONEY == TABLE["shown_as"].keys() - set(TABLE["own"])
    assert (held["full_term_premium"].label, held["levy"].label) == (
        "Full-term premium",
        "Fire levy",
    )
    types = {name: held[name].type for name in ("refund_fees", "override_reason", "laid_up_days")}
    assert types == {"refund_fees": "bool", "override_reason": "str", "laid_up_days": "int"}


def test_a_form_from_before_the_table_takes_it_after_quote_details() -> None:
    own = {"name": "policy", "rows": "one", "inputs": [{"name": "age", "type": "int"}]}
    form = form_with(None, own)
    names = [table.name for table in form.data_schema.tables]
    assert names == [QUOTE_DETAILS_NAME, TRANSACTION_NAME, "policy"]
    assert transaction_of(form) == transaction_of(blank_form("Marine"))
    made = transaction_of(form)
    assert {column.decimal_places for column in made.columns if column.name in MONEY} == {2}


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
    table = transaction_of(form)
    assert [column.name for column in table.inputs[:2]] == [reference, "quote_option"]
    assert table.inputs[2:] == transaction_of(EXAMPLE).inputs[2:]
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
            {"rows": "many", "inputs": [{"name": "line", "type": "int", "index": "numbered"}]},
            "one row for each: name yours otherwise",
        ),
        ({"inputs": [{"name": "fee", "type": "int"}]}, "transaction_details.fee is Haute's"),
        (
            {"outputs": [{"name": "full_term_premium", "type": "str"}]},
            "transaction_details.full_term_premium is Haute's, and what it holds is not changed",
        ),
        (
            {"inputs": [{"name": "full_term_premium", "type": "float"}]},
            "already has a column named full_term_premium, so it takes no other named",
        ),
        ({"outputs": [LEVY, LEVY | {"name": "Levy"}]}, "already has a column named levy"),
        ({"outputs": [LEVY | {"name": "Fee"}]}, "already has a column named fee"),
        (
            {"outputs": [LEVY | {"name": "quote_option"}]},
            "transaction_details already has a column named quote_option",
        ),
        ({"inputs": [{"name": "fee", "options": ["25"]}]}, "fee takes no options"),
        ({"inputs": [{"name": "premium_override", "min": 0}]}, "premium_override takes no min"),
        (
            {"inputs": [{"name": "premium_charged", "default_value": "5"}]},
            "premium_charged takes no default_value",
        ),
        (
            {"inputs": [DAYS | {"cancellation_default": "50"}]},
            "laid_up_days holds a default for cancellations, which only transaction_details.fee "
            "takes",
        ),
    ],
)
def test_what_is_not_the_table_haute_gives_is_refused(given: dict[str, Any], said: str) -> None:
    assert said in refusal(given)


def test_only_the_fee_holds_a_default_for_cancellations() -> None:
    own = {"name": "policy", "rows": "one", "inputs": [DAYS | {"cancellation_default": "50"}]}
    assert "policy.laid_up_days holds a default for cancellations" in refusal({}, own)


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
    held = {column.name: column for column in transaction_of(form).inputs}
    reason = held["cancellation_reason"]
    assert (reason.label, reason.options) == ("Why", ["Sold", "Not taken up"])
    files = folder_files(form, tmp_path)
    assert json.loads(files["schema/transaction_details.json"])["columns"][0] == {
        "name": "cancellation_reason",
        "label": "Why",
        "options_source": {"file": "reasons.csv", "column": "reason"},
    }
    read, _ = form_from_files(config(tmp_path), files, lambda *_: ["Sold", "Not taken up"])
    assert transaction_of(read) == transaction_of(form)


@pytest.mark.parametrize(
    ("column", "settings", "said"),
    [
        (
            "transaction_type",
            {"options": ["quote"]},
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


def test_which_columns_haute_works_out() -> None:
    table = transaction_of(EXAMPLE)
    asked = [name for name in TABLE["typed_on"] if worked_out(table, name)]
    assert asked == TABLE["worked_out"]
    assert WORKED_OUT == set(asked)


def test_which_entries_each_column_is_typed_on() -> None:
    details, transaction = EXAMPLE.data_schema.tables

    def answered(table: SchemaTable, names: dict[str, Any]) -> dict[str, Any]:
        held = {name: typed_on(table, name) for name in names}
        return {name: None if on is None else sorted(on) for name, on in held.items()}

    for table, typed in (
        (transaction, TABLE["typed_on"]),
        (details, EXAMPLES["quote_details"]["typed_on"]),
    ):
        asked = {name: None if on is None else sorted(on) for name, on in typed.items()}
        assert answered(table, typed) == asked


def test_a_column_takes_no_typing_on_the_entries_it_is_not_typed_on() -> None:
    # The quote's identity, what it is and whose rates price it are typed on none, and a
    # project's own on every one.
    ordinary = {name for name, on in TABLE["typed_on"].items() if on is None}
    outputs = set(TABLE["outputs"])
    for kind in ("quote", "mta", "cancellation"):
        locked = {
            name
            for table, name in locked_inputs(EXAMPLE.data_schema, kind)
            if table == TRANSACTION_NAME
        }
        asked = {n for n, on in TABLE["typed_on"].items() if on is not None and kind not in on}
        assert locked - ordinary == asked - outputs
        empty = {
            name
            for table, name in untyped_inputs(EXAMPLE.data_schema, kind)
            if table == TRANSACTION_NAME
        }
        # What Haute works out is of every entry, though nobody types it.
        assert empty == asked - outputs - set(TABLE["worked_out"])


# ── In the pipeline and in a request ──────────────────────────────────────────


def test_the_pipeline_reads_what_the_entry_is_and_the_projects_inputs_and_no_charge() -> None:
    [_, sent] = input_tables(EXAMPLE)
    assert [column.name for column in sent.columns] == [
        *IDENTITY,
        *(name for name in TABLE["inputs"] if name not in TABLE["worked_out"]),
    ]
    [_, read] = port_tables(pipeline_tables(EXAMPLE))
    assert read.port == "transaction_details_input"
    own = [name for name in TABLE["inputs"] if name in TABLE["own"]]
    assert [column.name for column in read.columns] == [*IDENTITY, *ENTRY, *own]
    [outputs] = port_tables(output_tables(EXAMPLE))
    assert outputs.port == "transaction_details_output"
    # The pipeline fills the fee too, on a new quote.
    assert [column.name for column in outputs.columns] == [*IDENTITY, *TABLE["outputs"], "fee"]
    # Only Haute's amounts are rounded as they enter the table.
    rounded = {column.name for column in outputs.columns if column.decimal_places is not None}
    assert rounded == {"full_term_premium", "fee"}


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
    # A project's own number is what was typed, whatever it is named.
    own = {TRANSACTION_NAME: [{"survey_charged": "1.2345"}]}
    assert quote_request(EXAMPLE, own)[TRANSACTION_NAME]["survey_charged"] == 1.2345


def test_a_request_holds_nothing_typed_on_another_entry() -> None:
    """Its cells are empty there, a box among them: only on a cancellation is Refund fees one
    left unticked, which is not to refund them."""
    typed = {"fee": "10", "premium_override": "10", "laid_up_days": "10"}
    says = {
        "effective_date": "2027-03-01",
        "rates_basis": "Inception",
        "cancellation_reason": "Sold",
        "cancelled_from_inception": False,
    }
    sent = {**typed, **says, "override_reason": "Agreed", "refund_fees": False}
    for kind in ("quote", "mta", "cancellation"):
        values = {
            QUOTE_DETAILS_NAME: [{"insured": "Acme"}],
            TRANSACTION_NAME: [{"transaction_type": kind, **sent}],
        }
        request = quote_request(EXAMPLE, values)
        on = {n for n, entries in TABLE["typed_on"].items() if entries and kind in entries}
        assert request[TRANSACTION_NAME].keys() == {"transaction_type", "laid_up_days", *on}
        assert request[QUOTE_DETAILS_NAME]["insured"] == "Acme"


def test_a_projects_own_box_left_unticked_is_false_on_every_entry() -> None:
    """On a cancellation too, where any other table's left out is one its version holds nothing
    in."""
    box = {"name": "surveyed", "type": "bool"}
    form = form_with(
        {"inputs": [box]}, {"name": "policy", "inputs": [LEVY, {**box, "name": "alarm"}]}
    )
    for kind in ("quote", "mta", "cancellation"):
        values = {TRANSACTION_NAME: [{"transaction_type": kind}], "policy": [{"levy": "1"}]}
        request = quote_request(form, values)
        assert request[TRANSACTION_NAME]["surveyed"] is False
        assert request["policy"].get("alarm") is (None if kind == "cancellation" else False)


def test_each_entry_starts_with_the_defaults_of_what_is_typed_on_it() -> None:
    """The fee's an MTA's and a cancellation's own; a new quote's is the pipeline's."""
    table = transaction_of(EXAMPLE)

    def starts(kind: TransactionType) -> dict[str, Any]:
        held = {column.name: starting_value(table, column, kind) for column in table.columns}
        return {name: start for name, start in held.items() if start is not None}

    assert starts("quote") == {"survey_charged": "40"}
    assert starts("mta") == {"survey_charged": "40", "fee": "25"}
    assert starts("cancellation") == {"survey_charged": "40", "fee": "50"}


def test_the_pipeline_fills_the_fee_on_a_new_quote_and_no_other_input() -> None:
    table = transaction_of(EXAMPLE)
    assert [column.name for column in table.priced_inputs()] == ["fee"]
    assert [column.name for column in table.priced_inputs("quote")] == ["fee"]
    assert table.priced_inputs("mta") == table.priced_inputs("cancellation") == []
    assert (unread_on("quote"), unread_on("mta")) == (frozenset(), {"fee"})
    assert (priced_on("mta"), priced_on("cancellation")) == ({"full_term_premium"}, frozenset())


def test_a_condition_tests_the_premium_what_an_entry_is_and_the_projects_columns() -> None:
    def fits(column: str) -> bool:
        condition = Condition(table=TRANSACTION_NAME, column=column, op="above", values=["0"])
        return condition_fits(EXAMPLE, condition)

    assert [name for name in CHARGE_NAMES if fits(name)] == ["full_term_premium"]
    assert [name for name in TABLE["own"] if fits(name)] == TABLE["own"]
    basis = Condition(
        table=TRANSACTION_NAME, column="rates_basis", op="one_of", values=["Inception"]
    )
    assert condition_fits(EXAMPLE, basis)


# ── The project's file ────────────────────────────────────────────────────────


def config(tmp_path: Path) -> WorkbenchConfig:
    return WorkbenchConfig(enabled=True, project_root=tmp_path, form="rating/workbench")


def test_the_file_holds_what_the_project_sets_on_hautes_columns_and_its_own(
    tmp_path: Path,
) -> None:
    files = folder_files(EXAMPLE, tmp_path)
    assert json.loads(files["form.json"])["schema"] == [QUOTE_DETAILS_NAME, TRANSACTION_NAME]
    held = json.loads(files["schema/transaction_details.json"])
    assert held.keys() == {"columns", "inputs", "outputs"}
    assert held["columns"] == [
        {"name": "full_term_premium", "number_format": "currency_gbp", "decimal_places": 0},
        {"name": "fee", "default_value": "25", "cancellation_default": "50"},
    ]
    # The project's own are held as any other table's are.
    assert [(each["name"], each["type"]) for each in held["inputs"]] == [
        ("laid_up_days", "int"),
        ("survey_charged", "float"),
    ]
    assert [(each["name"], each["label"]) for each in held["outputs"]] == [("levy", "Fire levy")]
    assert "cancellation_default" not in {key for each in held["inputs"] for key in each}
    read, _ = form_from_files(config(tmp_path), files)
    assert read.data_schema == EXAMPLE.data_schema


def test_every_one_of_hautes_columns_takes_a_label_and_a_group(tmp_path: Path) -> None:
    given = {"label": "Named here", "group": "Money", "help": "What it is"}
    data = blank_form("Marine").model_dump(mode="json", by_alias=True)
    table = data["schema"]["tables"][1]
    for column in (*table["inputs"], *table["outputs"]):
        if column["name"] in HAUTE_NAMES:
            column.update(given)
    form = FormSpec.model_validate(data)
    files = folder_files(form, tmp_path)
    held = json.loads(files["schema/transaction_details.json"])["columns"]
    assert held == [{"name": name, **given} for name in HAUTE_NAMES]
    read, _ = form_from_files(config(tmp_path), files)
    assert read.data_schema == form.data_schema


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
        ({"outputs": [{"name": "levy"}]}, "outputs.0.type"),
        ({"inputs": [LEVY | {"name": "fee"}]}, "fee is Haute's: what the project sets on it goes"),
        ({"outputs": [LEVY | {"name": "total_charged"}]}, "total_charged is Haute's"),
        ({"outputs": [LEVY | {"required": True, "min": 1}]}, "levy is an output and holds min"),
        ({"outputs": [LEVY, LEVY | {"name": "Levy"}]}, "two columns are named levy and Levy"),
        ({"columns": [{"name": "levy", "label": "Levy"}]}, "the columns are given once each"),
        (
            {"columns": [{"name": "fee"}, {"name": "full_term_premium"}]},
            "the columns are given once each, in Haute's order",
        ),
        ({"columns": [{"name": "fee", "type": "int"}]}, "columns.0.type"),
        ({"columns": [{"name": "fee", "options": ["5"]}]}, "fee takes no options"),
        (
            {"columns": [{"name": "fee", "decimal_places": 3}]},
            "fee holds decimal_places, which full_term_premium gives every amount",
        ),
        (
            {"columns": [{"name": "premium_override", "cancellation_default": "5"}]},
            "premium_override takes no cancellation_default, which fee does",
        ),
    ],
)
def test_a_file_holding_what_the_table_does_not_take_is_refused(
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


def test_no_other_tables_file_holds_a_default_for_cancellations(tmp_path: Path) -> None:
    form = form_with(None, {"name": "policy", "rows": "one", "inputs": [DAYS]})
    assert identity_clashes(form) == []
    files = folder_files(form, tmp_path)
    assert b"cancellation_default" not in files["schema/policy.json"]
    policy = {"rows": "one", "inputs": [DAYS | {"cancellation_default": "5"}]}
    files["schema/policy.json"] = json.dumps(policy).encode()
    with pytest.raises(WorkbenchFormError, match=r"schema/policy\.json: inputs\.0\.cancellation"):
        form_from_files(config(tmp_path), files)
