"""The pipeline the docs work through for an MTA and a cancellation
(docs/building-the-workbench/mtas-and-cancellations.md), built from the page's own code and
tables and charged as a release charges it, so what an analyst copies gives what the page says."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from haute import _workbench_test_quotes as test_quotes
from haute._project_context import current_project
from haute._typed_numbers import read_typed_number
from haute._workbench_app import ResolvedRelease, resolve_release
from haute.errors import DeployError
from tests._project import use_project
from tests._workbench_helpers import form_table, workbench_project

PAGE = (
    Path(__file__).parents[1] / "docs/building-the-workbench/mtas-and-cancellations.md"
).read_text(encoding="utf-8")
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
#: What each node reads, by its name.
READS = {
    row["Node"].strip("`"): re.findall(r"`(\w+)`", row["Reads"])
    for row in _rows(_section("The nodes"), "Node", "Type", "Reads", "What it does")
}
#: The vessels of the page's policy, and the tug its MTA adds.
VESSELS: list[dict[str, Any]] = [
    {**row, "hull_value": _number(row["hull_value"])}
    for row in _rows(_section("What it charges"), "vessel", "vessel_type", "hull_value")
]
TUG = {"vessel": "Guillemot", "vessel_type": "Tug", "hull_value": 150000.0}

TABLES = [
    form_table(
        "transaction_details",
        outputs=[{"name": "levy", "type": "float", "charge": {"charged": "term"}}],
    ),
    form_table(
        "vessels",
        {"name": "vessel", "type": "str", "index": "typed"},
        ("vessel_type", "str"),
        ("hull_value", "float"),
        many=True,
        index=None,
    ),
]


def _transform(name: str) -> str:
    """The Transform *name* as a save writes it, reading what the page says it does."""
    body = "".join(f"    {line}\n" if line else "\n" for line in CODE[name].splitlines())
    parameters = ", ".join(f"{each}: pl.LazyFrame" for each in READS[name])
    return f"@pipeline.polars\ndef {name}({parameters}) -> pl.LazyFrame:\n{body}    return df\n"


def _pipeline() -> str:
    wires = "".join(
        f'pipeline.connect("workbench_input", "{node}", source_port="{read}")\n'
        if read.endswith("_input")
        else f'pipeline.connect("{read}", "{node}")\n'
        for node, reads in READS.items()
        for read in reads
    )
    return f"""\
import haute
import polars as pl

pipeline = haute.Pipeline("main")


@pipeline.workbench_input(config="config/workbench_input/workbench_input.json")
def workbench_input(): ...


@pipeline.banding(config="config/banding/rates_in_force.json")
def rates_in_force(transaction_details_input): ...


{_transform("vessels_to_rate")}

@pipeline.rating_step(config="config/rating_step/vessel_rate.json")
def vessel_rate(vessels_to_rate): ...


{_transform("total_premium")}

{_transform("amounts")}

@pipeline.workbench_output(config="config/workbench_output/workbench_output.json")
def workbench_output(amounts): ...


{wires}pipeline.connect("amounts", "workbench_output", target_port="transaction_details_output")
"""


def _banding() -> dict[str, Any]:
    rules = [
        {
            **({"upper": band["Up to"].strip("`")} if band["Up to"] else {}),
            "label": band["Band name"],
        }
        for band in _rows(_section("1. The rates in force"), "Up to", "Band name")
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
    rates = _rows(_section("1. The rates in force"), "rates", *kinds)
    table = {
        "factors": ["rates", "vessel_type"],
        "output_column": "rate",
        "columns": list(kinds),
        "rows": [[row["rates"], *(_number(row[kind]) for kind in kinds)] for row in rates],
    }
    return {"tables": [table]}


@contextmanager
def _released(project: Path) -> Iterator[ResolvedRelease]:
    """The page's schema and nodes in *project*, resolved as the app's build resolves them."""
    original = current_project().root
    files = {
        "main.py": _pipeline(),
        "config/workbench_input/workbench_input.json": "{}",
        "config/workbench_output/workbench_output.json": "{}",
        "config/banding/rates_in_force.json": json.dumps(_banding()),
        "config/rating_step/vessel_rate.json": json.dumps(_rates()),
    }
    for name, text in files.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text, encoding="utf-8")
    workbench_project(project, TABLES)
    use_project(project)
    try:
        resolved = resolve_release(project)
        try:
            yield resolved
        finally:
            resolved.close()
    finally:
        use_project(original)


@pytest.fixture(scope="module")
def release(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ResolvedRelease]:
    with _released(tmp_path_factory.mktemp("worked")) as resolved:
        yield resolved


def _charge(
    release: ResolvedRelease,
    vessels: list[dict[str, Any]],
    previous: dict[str, Any] | None = None,
    typed: dict[str, Any] | None = None,
    **entry: Any,
) -> dict[str, Any]:
    """What a quote of *vessels* charges, or a change to the *previous* version of it, *entry*
    saying what change with what is *typed* of its charges."""
    keys = {"quote_reference": "ABC-1", "quote_option": 1, "quote_name": "Harbour fleet"}
    request: dict[str, Any] = {
        "quote_details": {**keys, **YEAR},
        "transaction_details": {"transaction_type": "new", **entry, **(typed or {})},
        "vessels": vessels,
    }
    if previous is not None:
        request["haute_previous"] = previous
    charge: dict[str, Any] = test_quotes.price_request(release, request)[test_quotes.CHARGE_KEY]
    return charge


def _said(charge: dict[str, Any]) -> tuple[float, float, float, float]:
    """The page's columns of *charge*: the premium, the levy, every fee and the total."""
    fees = ("policy_fee", "mta_fee", "cancellation_fee")
    return (
        charge["premium_charged"],
        charge["levy_charged"],
        sum(charge[f"{fee}_charged"] for fee in fees),
        charge["total_charged"],
    )


def _documented(rows: list[dict[str, str]]) -> list[tuple[float, ...]]:
    return [
        tuple(_number(row[name]) for name in ("Premium", "Levy", "Fees", "Total")) for row in rows
    ]


def _version(vessels: list[dict[str, Any]], *entries: dict[str, Any]) -> dict[str, Any]:
    """*vessels* as the version a change is made of, after a term's *entries*."""
    starts = [YEAR["inception_date"], *(FROM_8_AUGUST["effective_date"] for _ in entries[1:])]
    charges = []
    for option, (entry, start) in enumerate(zip(entries, starts, strict=True), 1):
        amounts = {
            name.removesuffix("_charged"): amount
            for name, amount in entry.items()
            if name != "total_charged"
        }
        counted = sorted(name for name, amount in amounts.items() if amount)
        counted = [name for name in counted if name != "cancellation_fee"]
        charges.append({"option": option, "from": start, "counted": counted, "amounts": amounts})
    return {
        "inputs": {"quote_details": YEAR, "vessels": vessels},
        "earliest": starts[-1],
        "priced": None,
        "charges": charges,
    }


def test_each_entry_is_charged_as_the_page_says(release: ResolvedRelease) -> None:
    fleet = [*VESSELS, TUG]
    mta = {"transaction_type": "mta", **FROM_8_AUGUST}
    fee = {"mta_fee": 25}

    new = _charge(release, VESSELS)
    sold = _version(VESSELS, new)
    inception = _charge(release, fleet, sold, fee, **mta, rates_basis="Inception")
    effective = _charge(release, fleet, sold, fee, **mta, rates_basis="Effective date")

    rows = _rows(_section("What it charges"), "Entry", "Rates", "Premium", "Levy", "Fees", "Total")
    assert [(row["Entry"], row["Rates"]) for row in rows] == [
        ("New quote", "Inception"),
        ("MTA", "Inception"),
        ("MTA", "Effective date"),
    ]
    assert [_said(charge) for charge in (new, inception, effective)] == _documented(rows)


def test_each_cancellation_refunds_as_the_page_says(release: ResolvedRelease) -> None:
    fleet = [*VESSELS, TUG]
    new = _charge(release, VESSELS)
    mta = _charge(
        release,
        fleet,
        _version(VESSELS, new),
        {"mta_fee": 25},
        transaction_type="mta",
        rates_basis="Inception",
        **FROM_8_AUGUST,
    )
    changed = _version(fleet, new, mta)
    ends = {"transaction_type": "cancellation", "cancellation_reason": "Sold", **FROM_8_AUGUST}

    kept = _charge(release, fleet, changed, {"cancellation_fee": 50}, **ends)
    refunded = _charge(
        release, fleet, changed, {"cancellation_fee": 50, "refund_fees": True}, **ends
    )
    ends |= {"cancelled_from_inception": True, "effective_date": YEAR["inception_date"]}
    never = _charge(release, fleet, changed, {"refund_fees": True}, **ends)

    rows = _rows(_section("What it charges"), "Cancellation", "Premium", "Levy", "Fees", "Total")
    assert [_said(charge) for charge in (kept, refunded, never)] == _documented(rows)


def test_a_join_to_something_worked_out_inside_it_is_refused_by_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inside = CODE["amounts"].replace(
        "    total_premium,\n",
        '    total_premium.select("quote_reference", "quote_option", "premium"),\n',
    )
    assert inside != CODE["amounts"]
    monkeypatch.setitem(CODE, "amounts", inside)

    with (
        pytest.raises(DeployError, match="cannot be admitted without a materialisation estimate"),
        _released(tmp_path),
    ):
        pass
