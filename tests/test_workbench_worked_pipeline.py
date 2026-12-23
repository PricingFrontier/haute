"""The pipeline the docs work through for an MTA and a cancellation
(docs/building-the-workbench/mtas-and-cancellations.md), built from the page's own code and
tables and priced as a release prices it, so what an analyst copies gives what the page says."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from haute import _workbench_test_quotes as test_quotes
from haute._project_context import current_project
from haute._typed_numbers import read_typed_number
from haute._workbench_app import ResolvedRelease, resolve_release
from haute.errors import DeployError, GroupByExecutionUnsupportedError
from tests._project import use_project
from tests._workbench_helpers import form_table, workbench_project

PAGE = (
    Path(__file__).parents[1] / "docs/building-the-workbench/mtas-and-cancellations.md"
).read_text(encoding="utf-8")
#: The submodel's inputs, in the order the page lists them.
PORTS = ("vessels", "rates_in_force")
YEAR = {"inception_date": "2026-01-01", "expiry_date": "2026-12-31"}
FROM_8_AUGUST = {"effective_date": "2026-08-08"}


def _section(heading: str) -> str:
    """The page under *heading*, to the next heading of any level."""
    found = re.search(rf"^#+ {re.escape(heading)}\n(.*?)(?=^#+ |\Z)", PAGE, re.M | re.S)
    assert found is not None, heading
    return found.group(1)


def _rows(text: str, *columns: str) -> list[dict[str, str]]:
    """The rows of the table in *text* whose headings are *columns*."""
    heading = f"| {' | '.join(columns)} |\n"
    assert text.count(heading) == 1, columns
    rows = []
    for line in text.split(heading)[1].splitlines()[1:]:
        if not line.startswith("|"):
            break
        rows.append(dict(zip(columns, map(str.strip, line.strip("|").split("|")), strict=True)))
    return rows


def _names(cell: str) -> list[str]:
    return re.findall(r"`(\w+)`", cell)


def _number(cell: str) -> float:
    number = read_typed_number(cell.replace(",", ""))
    assert number is not None, cell
    return number


#: Each Transform's code by its name, after the input it starts from.
CODE = {
    name: f"df = {start}\n{code}"
    for name, start, code in re.findall(
        r"`(\w+)` starts from `(\w+)`:\n\n```python\n(.*?)```", PAGE, re.S
    )
}


def _reads(text: str) -> dict[str, list[str]]:
    """What each node of the table in *text* reads, by the node's name."""
    rows = _rows(text, "Node", "Type", "Reads", "What it does")
    return {row["Node"].strip("`"): _names(row["Reads"]) for row in rows}


#: What the pipeline's nodes read, and what the submodel's do.
OUTER, INNER = map(_reads, _section("The nodes").split("Inside `premium`"))
#: The page's comparison of a table row by row, on the same pipeline.
CHANGES_READ = ["vessels_input", "previous_vessels_input"]
[_COMPARISON] = re.findall(r"```python\n(.*?)```", _section("Comparing a table row by row"), re.S)
CODE["vessel_changes"] = f"df = vessels_input\n{_COMPARISON}"
#: The vessels of the page's policy, and the tug the MTA adds.
VESSELS: list[dict[str, Any]] = [
    {**row, "hull_value": _number(row["hull_value"])}
    for row in _rows(_section("What it charges"), "vessel", "vessel_type", "hull_value")
]
TUG = {"vessel": "Guillemot", "vessel_type": "Tug", "hull_value": 150000.0}


def _function(name: str, owner: str = "pipeline", reads: list[str] | None = None) -> str:
    """The Transform *name* as a save writes it, reading what the page says it does."""
    read = reads if reads is not None else (OUTER | INNER)[name]
    body = "".join(f"    {line}\n" if line else "\n" for line in CODE[name].splitlines())
    parameters = ", ".join(f"{each}: pl.LazyFrame" for each in read)
    return f"@{owner}.polars\ndef {name}({parameters}) -> pl.LazyFrame:\n{body}    return df\n"


def _connected(target: str, read: str, port: str | None = None) -> str:
    """The connection giving *target* what it *read*s: a table of the Workbench Input's, or
    another node's output."""
    if read.endswith("_input") or read.startswith("previous_") and read not in OUTER:
        ends = f'"workbench_input", "{target}", source_port="{read}"'
    else:
        ends = f'"{read}", "{target}"' + (
            ', source_port="premium"' if read.endswith("premium") else ""
        )
    return f"pipeline.connect({ends}{f', target_port={port!r}' if port else ''})\n"


def _pipeline() -> str:
    wires = [
        *(_connected(node, read) for node in ("rating_date", "charge") for read in OUTER[node]),
        *(_connected("rates_in_force", read) for read in OUTER["rates_in_force"]),
        *(
            _connected(node, read, port)
            for node in ("premium", "previous_premium")
            for port, read in zip(PORTS, OUTER[node], strict=True)
        ),
        'pipeline.connect("charge", "workbench_output", target_port="pricing_output")\n',
        *(_connected("vessel_changes", read) for read in CHANGES_READ),
        'pipeline.connect("vessel_changes", "workbench_output", target_port="changes_output")\n',
    ]
    return f"""\
import haute
import polars as pl

from modules import premium

pipeline = haute.Pipeline("main")


@pipeline.workbench_input(config="config/workbench_input/workbench_input.json")
def workbench_input(): ...


{_function("rating_date")}

@pipeline.banding(config="config/banding/rates_in_force.json")
def rates_in_force(rating_date): ...


{_function("charge")}

{_function("vessel_changes", reads=CHANGES_READ)}

@pipeline.workbench_output(config="config/workbench_output/workbench_output.json")
def workbench_output(charge, vessel_changes): ...


pipeline.submodel(premium.submodel, "premium")
pipeline.submodel(premium.submodel, "previous_premium", instance_of="premium")
{"".join(wires)}"""


def _submodel() -> str:
    targets = '"targets": [{"node_id": "vessels_to_rate"}]'
    ports = "".join(f'        {{"name": "{port}", {targets}}},\n' for port in PORTS)
    return f"""\
import haute
import polars as pl

submodel = haute.Submodel(
    "premium",
    definition_id="definition_premium",
    input_ports=[
{ports}    ],
    output_ports=[{{"name": "premium", "source": {{"node_id": "total_premium"}}}}],
    pipeline_dir="..",
)


{_function("vessels_to_rate", "submodel")}

@submodel.rating_step(config="config/rating_step/vessel_rate.json")
def vessel_rate(vessels_to_rate): ...


{_function("total_premium", "submodel")}

submodel.connect("vessels_to_rate", "vessel_rate")
submodel.connect("vessel_rate", "total_premium")
"""


def _banding() -> dict[str, Any]:
    bands = _rows(_section("1. The day whose rates to use"), "Up to", "Band name")
    rules = [
        {
            **({"upper": band["Up to"].strip("`")} if band["Up to"] else {}),
            "label": band["Band name"],
        }
        for band in bands
    ]
    factor = {
        "banding": "breakpoints",
        "column": "rating_date",
        "output_column": "rates",
        "rules": rules,
    }
    return {"factors": [factor]}


def _rates() -> dict[str, Any]:
    kinds = ("Ferry", "Tug")
    rates = _rows(_section("2. Both versions on the same rates"), "rates", *kinds)
    table = {
        "factors": ["rates", "vessel_type"],
        "output_column": "rate",
        "columns": list(kinds),
        "rows": [[row["rates"], *(_number(row[kind]) for kind in kinds)] for row in rates],
    }
    return {"tables": [table]}


TABLES = [
    form_table(
        "policy", {"name": "rates_from", "type": "str", "options": ["Inception", "Effective date"]}
    ),
    form_table(
        "vessels",
        {"name": "vessel", "type": "str", "index": "typed"},
        ("vessel_type", "str"),
        ("hull_value", "float"),
        many=True,
        index=None,
    ),
    form_table("pricing", outputs=[("annual_premium", "float"), ("amount", "float")]),
    form_table(
        "changes",
        outputs=[
            {"name": "vessel", "type": "str", "index": "typed"},
            ("hull_value_change", "float"),
        ],
        many=True,
        index=None,
    ),
]


def _project(project: Path, pipeline: str) -> Path:
    """A workbench project in *project* holding the page's schema and nodes, wired by
    *pipeline*."""
    files = {
        "main.py": pipeline,
        "modules/premium.py": _submodel(),
        "config/workbench_input/workbench_input.json": json.dumps({"previous_version": True}),
        "config/workbench_output/workbench_output.json": "{}",
        "config/banding/rates_in_force.json": json.dumps(_banding()),
        "config/rating_step/vessel_rate.json": json.dumps(_rates()),
    }
    for name, text in files.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text, encoding="utf-8")
    workbench_project(project, TABLES)
    return project


@pytest.fixture(scope="module", autouse=True)
def _original_project() -> Iterator[None]:
    original = current_project().root
    yield
    use_project(original)


@pytest.fixture(scope="module")
def release(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ResolvedRelease]:
    project = _project(tmp_path_factory.mktemp("worked"), _pipeline())
    use_project(project)
    resolved = resolve_release(project)
    yield resolved
    resolved.close()


def _price(
    release: ResolvedRelease,
    vessels: list[dict[str, Any]],
    rates: str = "Inception",
    previous: dict[str, Any] | None = None,
    **details: Any,
) -> dict[str, Any]:
    """The answer to a quote of *vessels*, or to a change to the *previous* version of it."""
    keys = {"quote_reference": "ABC-1", "quote_option": 1, "quote_name": "Harbour fleet"}
    request: dict[str, Any] = {
        "quote_details": {**keys, "transaction_type": "new", **YEAR, **details},
        "policy": {"rates_from": rates},
        "vessels": vessels,
    }
    if previous is not None:
        request["haute_previous"] = previous
    return test_quotes.price_request(release, request)


def _charged(answer: dict[str, Any]) -> tuple[float, float]:
    [row] = answer["pricing"]
    return row["amount"], row["annual_premium"]


def _version(vessels: list[dict[str, Any]], charged: tuple[float, float]) -> dict[str, Any]:
    """*vessels* as a version of the policy, with what it was *charged*."""
    amount, annual = charged
    inputs = {"quote_details": YEAR, "policy": {"rates_from": "Inception"}, "vessels": vessels}
    return {
        "inputs": inputs,
        "outputs": {"pricing": {"amount": amount, "annual_premium": annual}},
    }


def _documented(change: str, rates: str) -> tuple[float, float]:
    """What the page says *change* gives on *rates*."""
    columns = ("Change", "Rates from", "amount", "annual_premium")
    [row] = [
        row
        for row in _rows(_section("What it charges"), *columns)
        if row["Change"] == change and row["Rates from"] in (rates, "Either")
    ]
    return _number(row["amount"]), _number(row["annual_premium"])


def test_a_new_quote_is_charged_the_whole_year(release: ResolvedRelease) -> None:
    assert "On the January rates it costs 12,000 a year." in PAGE
    # Its own choice of rates changes nothing: it starts on its inception date.
    for rates in ("Inception", "Effective date"):
        assert _charged(_price(release, VESSELS, rates)) == (12000.0, 12000.0)


@pytest.mark.parametrize("rates", ["Inception", "Effective date"])
def test_each_change_is_charged_as_the_page_says(release: ResolvedRelease, rates: str) -> None:
    policy = _version(VESSELS, (12000.0, 12000.0))
    mta = {"transaction_type": "mta", **FROM_8_AUGUST}
    cancelled = {"transaction_type": "cancellation", **FROM_8_AUGUST}

    adding = _charged(_price(release, [*VESSELS, TUG], rates, policy, **mta))
    same = _charged(_price(release, VESSELS, rates, policy, **mta))
    ended = _charged(_price(release, VESSELS, rates, policy, **cancelled))
    fee = _charged(_price(release, VESSELS, rates, policy, **cancelled, cancellation_fee=50.0))
    changed = _version([*VESSELS, TUG], adding)
    after = _charged(_price(release, [*VESSELS, TUG], rates, changed, **cancelled))

    assert adding == _documented("MTA adding the tug", rates)
    assert same == _documented("MTA changing nothing that is rated", rates)
    assert ended == _documented("Cancellation", rates)
    assert fee == _documented("Cancellation with a fee of 50", rates)
    assert after == _documented(f"Cancellation of the MTA on {rates.lower()} rates", rates)


def test_a_row_added_and_a_row_taken_off_both_show(release: ResolvedRelease) -> None:
    policy = _version(VESSELS, (12000.0, 12000.0))
    kept, _ = VESSELS

    answer = _price(release, [kept, TUG], "Inception", policy, transaction_type="mta")

    changes = {row["vessel"]: row["hull_value_change"] for row in answer["changes"]}
    assert changes == {"Kittiwake": 0.0, "Guillemot": 150000.0, "Razorbill": -200000.0}


def test_the_build_refuses_the_two_versions_stacked_and_grouped(tmp_path: Path) -> None:
    pipeline = _pipeline()
    start = "    df = vessels_input\n"
    assert pipeline.count(start) == 1
    stacked = f"""\
{start}    df = pl.concat([df, previous_vessels_input], how="vertical")
    df = df.group_by("quote_reference", "quote_option", "vessel").agg(pl.col("hull_value").sum())
"""
    project = _project(tmp_path, pipeline.replace(start, stacked))
    use_project(project)

    with pytest.raises(DeployError, match="cannot be admitted without a materialisation estimate"):
        resolve_release(project)


def test_a_schedule_of_many_vessels_is_priced_while_each_join_says_how_its_keys_match(
    release: ResolvedRelease, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fleet = [{**TUG, "vessel": f"Tug {number}", "hull_value": 1000.0} for number in range(1000)]
    policy = _version(fleet, (20000.0, 20000.0))
    mta = {"transaction_type": "mta", **FROM_8_AUGUST}

    assert _charged(_price(release, fleet, "Inception", policy, **mta)) == (0.0, 20000.0)

    for node, code in CODE.items():
        monkeypatch.setitem(CODE, node, re.sub(r'\n    validate="[^"]*",', "", code))
    project = _project(tmp_path, _pipeline())
    use_project(project)
    unsaid = resolve_release(project)
    try:
        assert _charged(_price(unsaid, VESSELS)) == (12000.0, 12000.0)
        with pytest.raises(GroupByExecutionUnsupportedError, match="many_to_many"):
            _price(unsaid, fleet, "Inception", policy, **mta)
    finally:
        unsaid.close()
