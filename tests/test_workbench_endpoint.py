"""A workbench's pipeline deployed as a pricing endpoint (specs/workbench): it prices new
quotes, answering the outputs of ``transaction_details`` and working nothing out from them, and
refuses an MTA, a cancellation and what is typed of a charge; and the commands that send it test
quotes leave the MTAs and cancellations out, saying so, and compare the rest without what they
charge (``endpoint_cases``)."""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from haute._output_assembler import render_output_document
from haute._project_context import current_project
from haute._workbench_input import WorkbenchInputError
from haute.cli import cli
from haute.deploy import _validators as validators
from haute.deploy._config import DeployConfig, ResolvedDeploy, resolve_config
from haute.deploy._scorer import QuoteRequest, score_graph
from haute.deploy._validators import (
    endpoint_cases,
    score_test_quotes,
    validate_deploy,
)
from haute.errors import DeployError
from tests._project import use_project
from tests._workbench_helpers import workbench_project
from tests.test_cli_impact import _NO_PRODUCTION, _setup_impact_project
from tests.test_cli_smoke import _ready_endpoint_mock, _setup_smoke_project
from tests.test_workbench_output import _write
from tests.test_workbench_price import AMOUNTS, BOUND, TABLES, YEAR, pipeline

#: The quote a caller sends, and the same as a test quote holds it, with what it charges.
QUOTE: dict[str, Any] = {
    "quote_details": {"quote_reference": "Q-1", "quote_option": 1, **YEAR},
    "fleet": {"port": "Leith", "worth": 1000},
    "voyages": [{"row_number": 1, "days": 10}],
}
NEW = {
    "input": QUOTE,
    "expected": {
        "transaction_details": {"full_term_premium": 1200.01, "fee": 25.0},
        "haute_charge": {
            "premium_charged": 1200.01,
            "fee_charged": 25.0,
            "total_charged": 1225.01,
        },
    },
}
MTA = {
    "input": {
        **QUOTE,
        "transaction_details": {
            "transaction_type": "mta",
            "effective_date": "2026-08-08",
            "rates_basis": "Inception",
        },
        "haute_previous": BOUND,
    },
    "expected": {"haute_charge": {"total_charged": 0.0}},
}
LEFT_OUT = "! 1 test quote is an MTA or a cancellation, which the endpoint does not price: left out"


@pytest.fixture
def project(tmp_path: Path) -> Iterator[Path]:
    original = current_project().root
    use_project(tmp_path)
    # A premium of over half a penny more, to be rounded as money is.
    _write(pipeline(amounts=AMOUNTS.replace("* 1.2", "* 1.2 + 0.006")), tmp_path, "main")
    workbench_project(tmp_path, TABLES)
    yield tmp_path
    use_project(original)


@pytest.fixture
def resolved(project: Path) -> Iterator[ResolvedDeploy]:
    held = resolve_config(DeployConfig(pipeline_file=project / "main.py", model_name="m"))
    yield held
    held.close()


def _answer(resolved: ResolvedDeploy, quote: dict[str, Any]) -> dict[str, Any]:
    """What the endpoint answers a caller sending *quote*."""
    answered = score_graph(
        graph=resolved.pruned_graph,
        input_df=QuoteRequest((quote,)),
        input_node_ids=resolved.input_node_ids,
        output_node_id=resolved.output_node_id,
    )
    document: dict[str, Any]
    [document] = render_output_document(answered)
    return document


def test_an_endpoint_answers_the_outputs_of_transaction_details_rounded_as_money(
    resolved: ResolvedDeploy,
) -> None:
    amounts = _answer(resolved, QUOTE)["transaction_details"]

    own = {"quote_reference": "Q-1", "quote_option": 1}
    assert amounts == {**own, "full_term_premium": 1200.01, "fee": 25.0}


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        (
            {"transaction_details": {"transaction_type": "mta"}},
            "transaction_details.transaction_type is 'mta'",
        ),
        (
            {"transaction_details": {"transaction_type": "cancellation"}},
            "transaction_details.transaction_type is 'cancellation'",
        ),
        ({"haute_previous": {}}, "haute_previous is given"),
        ({"transaction_details": {"fee": 25}}, "transaction_details.fee is given"),
        (
            {"transaction_details": {"rating_date": "2026-08-08"}},
            "transaction_details.rating_date is 2026-08-08, and Haute works",
        ),
    ],
)
def test_an_endpoint_refuses_what_only_the_app_prices(
    resolved: ResolvedDeploy, change: dict[str, Any], refusal: str
) -> None:
    quote = {**copy.deepcopy(QUOTE), **change}

    with pytest.raises(WorkbenchInputError) as refused:
        _answer(resolved, quote)

    assert refusal in str(refused.value)
    if refusal.endswith("given") or "transaction_type" in refusal:
        assert (
            "this endpoint prices new quotes; an MTA or a cancellation is priced by the "
            "underwriter app" in str(refused.value)
        )


# ── Test quotes ───────────────────────────────────────────────────────────


def _quotes(folder: Path, **files: list[dict[str, Any]]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.glob("*.json"):
        path.unlink()
    for name, cases in files.items():
        (folder / f"{name}.json").write_text(json.dumps(cases), encoding="utf-8")
    return folder


def test_a_file_is_read_as_an_endpoint_is_sent_it(tmp_path: Path) -> None:
    folder = _quotes(tmp_path, mixed=[NEW, MTA])

    mixed, left_out = endpoint_cases(folder / "mixed.json", workbench=True)

    [case] = mixed
    assert (left_out, case.input) == (1, QUOTE)
    assert case.expected == {"transaction_details": {"full_term_premium": 1200.01, "fee": 25.0}}
    assert validators.test_quote_requests(folder, workbench=True) == ([QUOTE], 1)


def test_a_quote_inputs_own_test_quotes_are_as_written_whatever_their_fields_are_named(
    tmp_path: Path,
) -> None:
    named = {"input": {"quote_details": {}, "haute_previous": 1}, "expected": {"haute_charge": 2}}
    folder = _quotes(tmp_path, named=[named])

    [case], left_out = endpoint_cases(folder / "named.json", workbench=False)

    assert (case.input, case.expected, left_out) == (named["input"], named["expected"], 0)
    assert validators.test_quote_requests(folder, workbench=False) == ([named["input"]], 0)
    answered = validators.price_test_quotes_live(
        folder / "named.json", lambda _: [{"haute_charge": 3}], workbench=False
    )
    assert answered.checked == 1 and answered.errors


def test_a_deploy_prices_the_new_quotes_and_says_how_many_it_left_out(project: Path) -> None:
    folder = _quotes(project / "tests" / "quotes", new=[NEW], change=[MTA])
    config = DeployConfig(pipeline_file=project / "main.py", model_name="m", test_quotes_dir=folder)
    resolved = resolve_config(config)
    try:
        results = {result["file"]: result for result in score_test_quotes(resolved)}
        assert {name: (each["rows"], each["left_out"]) for name, each in results.items()} == {
            "new.json": (1, 0),
            "change.json": (0, 1),
        }
        assert {each["status"] for each in results.values()} == {"ok"}, results
        validate_deploy(resolved)

        _quotes(folder, change=[MTA])
        with pytest.raises(DeployError, match="holds only MTAs and cancellations"):
            validate_deploy(resolved)
    finally:
        resolved.close()


def test_a_smoke_sends_the_new_quotes_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _setup_smoke_project(tmp_path, monkeypatch)
    _write(pipeline(), tmp_path, "main")
    _quotes(folder, new=[NEW], change=[MTA])
    ws = MagicMock()
    ws.serving_endpoints.get.return_value = _ready_endpoint_mock()
    ws.serving_endpoints.query.return_value = MagicMock(
        predictions=[{"transaction_details": {"full_term_premium": 1200.01, "fee": 25.0}}]
    )

    with patch("databricks.sdk.WorkspaceClient", return_value=ws), patch("time.sleep"):
        passed = CliRunner().invoke(cli, ["smoke"])
        _quotes(folder, change=[MTA])
        nothing_left = CliRunner().invoke(cli, ["smoke"])

    assert passed.exit_code == 0, passed.output
    sent = [call.kwargs["inputs"] for call in ws.serving_endpoints.query.call_args_list]
    assert sent == [[QUOTE]]
    assert "new.json: 1 quote(s) priced, 1 checked against expected outputs" in passed.output
    assert "change.json" not in passed.output and LEFT_OUT in passed.output
    assert nothing_left.exit_code == 1
    assert "No test quote the endpoint prices." in nothing_left.output


def test_an_impact_compares_the_new_quotes_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_impact_project(tmp_path, monkeypatch, impact_dataset="")
    _write(pipeline(), tmp_path, "main")
    toml = tmp_path / "haute.toml"
    toml.write_text(toml.read_text() + '[test_quotes]\ndir = "tests/quotes"\n')
    folder = _quotes(tmp_path / "tests" / "quotes", new=[NEW], change=[MTA])

    with (
        patch("haute.cli._impact._impact_databricks") as compared,
        patch("haute.deploy._impact.format_terminal", return_value="Report"),
    ):
        compared.return_value = ([{"premium": 1.0}], [], _NO_PRODUCTION)
        passed = CliRunner().invoke(cli, ["impact"])
        _quotes(folder, change=[MTA])
        nothing_left = CliRunner().invoke(cli, ["impact"])

    assert passed.exit_code == 0, passed.output
    assert compared.call_count == 1 and compared.call_args[0][2] == [QUOTE]
    assert LEFT_OUT in passed.output
    assert nothing_left.exit_code == 1, nothing_left.output
