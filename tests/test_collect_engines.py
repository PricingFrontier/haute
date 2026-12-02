"""Every collect in Haute names its engine (PL2-10, specs/io-layer).

Polars' ``auto`` engine resolves to the streaming engine for a lazy query on 2.0 and
follows ``POLARS_ENGINE_AFFINITY``, so a collect that leaves the engine to Polars
changes behaviour with the version or the host. ``execution_collect`` takes the engine
as a required argument, and every direct ``collect()``, ``collect_all`` and sink in
``src/haute/`` (the generated container app included) names one.

The same walk holds where a query may run in the background (the second half).
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path

import pytest

from haute._polars_utils import execution_collect
from haute.deploy._container import _generate_app_source
from tests._source_files import source_files

SRC = Path(__file__).resolve().parents[1] / "src" / "haute"
_SINKS = frozenset({"sink_parquet", "sink_csv", "sink_ipc", "sink_ndjson", "sink_batches"})


def engineless_collects(source: str) -> list[int]:
    """The lines of *source* holding a Polars collect or sink that names no engine."""
    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        if any(keyword.arg in {"engine", None} for keyword in node.keywords):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            name, receiver = func.id, None
        elif isinstance(func, ast.Attribute):
            name, receiver = func.attr, func.value
        else:
            continue
        if name in {"execution_collect", "collect_all", "collect_batches"} or name in _SINKS:
            lines.append(node.lineno)
        # ``LazyFrame.collect`` takes no positional argument; ``gc.collect()`` is not Polars,
        # and a Haute helper named ``collect`` takes the frame it collects.
        elif name == "collect" and not node.args:
            if not (isinstance(receiver, ast.Name) and receiver.id == "gc"):
                lines.append(node.lineno)
    return sorted(lines)


@pytest.mark.meta
def test_every_collect_in_haute_names_its_engine() -> None:
    reports = [
        f"src/haute/{path.relative_to(SRC).as_posix()}:{line}"
        for path in source_files(SRC)
        for line in engineless_collects(path.read_text(encoding="utf-8"))
    ]
    reports += [
        f"generated container app:{line}"
        for line in engineless_collects(_generate_app_source("model", 8080))
    ]

    assert reports == [], "A collect leaves its engine to Polars:\n" + "\n".join(reports)


@pytest.mark.parametrize(
    ("source", "lines"),
    [
        ("frame = lf.collect()\n", [1]),
        ("frame = lf.collect(engine='streaming')\n", []),
        ("gc.collect()\n", []),
        ("rows = frames.collect(plan)\n", []),
        ("frame = execution_collect(lf)\n", [1]),
        ("frame = execution_collect(lf, engine='in-memory')\n", []),
        ("lf.sink_parquet(path)\n", [1]),
        ("frames = pl.collect_all(plans, **options)\n", []),
    ],
)
def test_the_rule_reads_a_collect_s_engine(source: str, lines: list[int]) -> None:
    assert engineless_collects(source) == lines


def test_the_collect_seam_takes_no_engine_but_a_named_one() -> None:
    import polars as pl

    with pytest.raises(ValueError, match="engine must be 'streaming' or 'in-memory'"):
        execution_collect(pl.LazyFrame({"x": [1]}), engine="auto")  # type: ignore[arg-type]


# -- where a query may run in the background (specs/execution-engine, Python scans) --
#
# Polars holds a thread of its pool for a background sink until the sink ends, so a sink
# started inside a Python scan is collected on the scan's thread. That rests on four
# places being the only ones of their kind.


def calls_by_function(source: str) -> list[tuple[str, ast.Call]]:
    """Every call in *source*, with the outermost function it is written in ("" for none)."""
    found: list[tuple[str, ast.Call]] = []

    def visit(node: ast.AST, owner: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = owner
            if not owner and isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                inner = child.name
            if isinstance(child, ast.Call):
                found.append((owner, child))
            visit(child, inner)

    visit(ast.parse(source), "")
    return found


def _name(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    return func.attr if isinstance(func, ast.Attribute) else None


def _says(call: ast.Call, keyword: str) -> bool:
    """Whether *call* passes ``keyword=True``."""
    return any(
        item.arg == keyword and isinstance(item.value, ast.Constant) and item.value.value is True
        for item in call.keywords
    )


def lazy_sinks(source: str) -> list[tuple[str, int]]:
    """Each lazy sink *source* builds: the outermost function it is written in, and its line.

    A sink is lazy unless its ``lazy`` is absent or the constant ``False``: one that passes
    a variable may be lazy.
    """

    def lazy(call: ast.Call) -> bool:
        return any(
            item.arg == "lazy"
            and not (isinstance(item.value, ast.Constant) and item.value.value is False)
            for item in call.keywords
        )

    return sorted(
        (owner, call.lineno)
        for owner, call in calls_by_function(source)
        if _name(call) in _SINKS and lazy(call)
    )


def _haute_sources() -> list[tuple[str, str]]:
    sources = [
        (path.relative_to(SRC).as_posix(), path.read_text(encoding="utf-8"))
        for path in source_files(SRC)
    ]
    return [*sources, ("generated container app", _generate_app_source("model", 8080))]


def _functions_calling(matches: Callable[[ast.Call], bool]) -> list[tuple[str, str]]:
    return sorted(
        {
            (name, owner)
            for name, source in _haute_sources()
            for owner, call in calls_by_function(source)
            if matches(call)
        }
    )


@pytest.mark.meta
def test_only_the_collect_seam_runs_a_query_in_the_background() -> None:
    background = _functions_calling(
        lambda call: (
            _name(call) in {"collect", "collect_all"}
            and any(item.arg == "background" for item in call.keywords)
        )
    )

    assert background == [("_polars_utils.py", "_cancellable_collect")]


@pytest.mark.meta
def test_only_the_scan_registration_registers_an_io_source() -> None:
    """The registration marks a source's context, which is how a sink knows it is in one."""
    registering = _functions_calling(lambda call: _name(call) == "register_io_source")

    assert registering == [("_polars_utils.py", "_register_python_scan")]


@pytest.mark.meta
def test_every_lazy_sink_is_built_and_run_by_the_sink_seam() -> None:
    """One function builds each lazy sink and hands it to the collect seam as a sink, so no
    call site can build one and collect it unmarked."""
    building = sorted(
        {(name, owner) for name, source in _haute_sources() for owner, _ in lazy_sinks(source)}
    )

    assert building == [("_polars_utils.py", "execution_sink")]


@pytest.mark.meta
def test_only_the_sink_seam_says_a_plan_is_a_sink() -> None:
    declaring = _functions_calling(lambda call: _says(call, "sink"))

    assert declaring == [("_polars_utils.py", "execution_sink")]


@pytest.mark.parametrize(
    ("source", "found"),
    [
        (
            "def write(lf):\n"
            "    first = lf.sink_parquet(path, lazy=True, engine='streaming')\n"
            "    execution_collect(first, engine='streaming', sink=True)\n"
            "    second = lf.sink_csv(other, lazy=True, engine='streaming')\n"
            "    execution_collect(second, engine='streaming')\n",
            [("write", 2), ("write", 4)],
        ),
        ("def write(lf):\n    lf.sink_parquet(path, engine='streaming')\n", []),
        ("def write(lf):\n    lf.sink_parquet(path, lazy=False, engine='streaming')\n", []),
        ("def write(lf, lazy):\n    lf.sink_parquet(path, lazy=lazy)\n", [("write", 2)]),
        ("plan = lf.sink_csv(path, lazy=True, engine='streaming')\n", [("", 1)]),
    ],
    ids=[
        "a-marked-and-an-unmarked-sink-in-one-function",
        "not-lazy",
        "lazy-false",
        "lazy-a-variable",
        "outside-a-function",
    ],
)
def test_the_rule_finds_every_lazy_sink_whatever_else_its_function_does(
    source: str, found: list[tuple[str, int]]
) -> None:
    assert lazy_sinks(source) == found
