"""Which cases of a quote store test a database server runs (tests/_store_servers.py)."""

from __future__ import annotations

import pytest

pytest_plugins = ["pytester"]

_TESTS = """
import pytest

SERVERS = [
    pytest.param(name, marks=pytest.mark.store_servers) for name in ("sqlserver", "postgresql")
]
CASES = pytest.mark.parametrize("case", ["one", "two"])


@pytest.fixture(params=["sqlite", *SERVERS])
def store(request):
    return request.param


@pytest.fixture(params=SERVERS)
def server(request):
    return request.param


def test_once(store):
    pass


@pytest.mark.parametrize("case", [pytest.param("one", marks=pytest.mark.repeats_sqlite), "two"])
def test_of_a_rule(store, case):
    pass


@CASES
def test_of_the_database(store, case):
    pass


@CASES
def test_of_servers_alone(server, case):
    pass
"""
_SERVERS = ("sqlserver", "postgresql")


@pytest.fixture
def module(pytester: pytest.Pytester) -> str:
    """The file of :data:`_TESTS`, collected by the hook every test here is collected by."""
    pytester.makeini("[pytest]\nasyncio_default_fixture_loop_scope = function\n")
    pytester.makeconftest("from tests.conftest import pytest_collection_modifyitems\n")
    return pytester.makepyfile(_TESTS).name


def _runs(test: str, *cases: str, on: tuple[str, ...] = _SERVERS) -> list[str]:
    return [f"{test}[{store}-{case}]" for store in on for case in cases]


def _ran(pytester: pytest.Pytester, *args: str) -> list[str]:
    reports = pytester.runpytest(*args).reprec.getreports("pytest_runtest_logreport")
    return [each.nodeid.partition("::test_")[2] for each in reports if each.when == "call"]


def test_ci_runs_database_cases_and_only_the_named_policy_example(
    pytester: pytest.Pytester, module: str
) -> None:
    assert _ran(pytester, "-m", "store_servers and not repeats_sqlite") == [
        "once[sqlserver]",
        "once[postgresql]",
        *_runs("of_a_rule", "two"),
        *_runs("of_the_database", "one", "two"),
        *_runs("of_servers_alone", "one", "two"),
    ]
    assert _ran(pytester, "-m", "not store_servers") == [
        "once[sqlite]",
        *_runs("of_a_rule", "one", "two", on=("sqlite",)),
        *_runs("of_the_database", "one", "two", on=("sqlite",)),
    ]


def test_a_case_asked_for_runs_on_a_server_whichever_it_is(
    pytester: pytest.Pytester, module: str
) -> None:
    named = [*_runs("of_a_rule", "one", on=("sqlite",)), *_runs("of_a_rule", "one", "two")]

    assert _ran(pytester, "-m", "store_servers", "-k", "of_a_rule") == named[1:]
    assert _ran(pytester, "-m", "store_servers", "-k", "of_a_rule and two") == [
        *_runs("of_a_rule", "two")
    ]
    assert _ran(pytester, *(f"{module}::test_{each}" for each in named)) == named


def test_reordering_cases_does_not_change_server_coverage(
    pytester: pytest.Pytester, module: str
) -> None:
    select = ("-m", "store_servers and not repeats_sqlite", "-k", "of_a_rule")
    expected = _runs("of_a_rule", "two")
    assert _ran(pytester, *select) == expected
    case = 'pytest.param("one", marks=pytest.mark.repeats_sqlite)'
    (pytester.path / module).write_text(
        _TESTS.replace(f'[{case}, "two"]', f'["two", {case}]'), encoding="utf-8"
    )
    assert _ran(pytester, *select) == expected
