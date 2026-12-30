"""The underwriter app's quote book (specs/workbench): each quote's current state in the form's
own tables, written whole by a save and read with plain SQL; the three stages; who did what in
``haute_activity``; operation keys that make a repeated write write once; and the Quotes
page's lists. Each test runs on SQLite and on each SQL Server or PostgreSQL server the
environment names (tests/_store_servers.py)."""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import pytest
from sqlalchemy import event
from sqlalchemy.engine import make_url

from haute._project_context import context_thread
from haute._quote_store import (
    PricedOutputs,
    QuoteBook,
    QuoteLockedError,
    QuoteNotFoundError,
    QuoteNotReadyError,
    QuoteStoreError,
    QuoteValuesError,
    ReferenceTakenError,
    Source,
    StaleQuoteError,
    WriteSupersededError,
    details_of,
    open_book,
    with_details,
)
from haute._quote_store._store import run_again, writing
from haute._workbench_change import Priced
from haute._workbench_charge import FullTerm
from haute._workbench_form import FormSpec, with_own_tables
from haute._workbench_tables import finite_document, priced_tables
from haute._workbench_transaction import TRANSACTION_NAME
from tests._store_servers import Target, backends, configured, database
from tests._workbench_helpers import AMOUNTS, entry_rows

PROJECT = "motor"
ANA = "ana@example.com"
JO = "jo@example.com"
RELEASE = "release-1"
HAUTE = "9.9.9"


def column(name: str, type_: str = "str", **rest: Any) -> dict[str, Any]:
    return {"name": name, "type": type_, **rest}


FORM = with_own_tables(
    FormSpec.model_validate(
        {
            "name": PROJECT,
            "schema": {
                "tables": [
                    {
                        "name": "policy",
                        "rows": "one",
                        "inputs": [
                            column("region", label="Region", required=True),
                            column("drivers", "int", label="Drivers", required=True, min=1),
                            column("start", "date"),
                            column("telematics", "bool"),
                        ],
                    },
                    {
                        "name": "vehicles",
                        "rows": "many",
                        "inputs": [
                            column("row_number", "int", index="numbered"),
                            column("reg"),
                            column("value", "float", label="Value", required=True),
                            column("garaged", "bool"),
                            column("mileage", "int", label="Mileage"),
                        ],
                    },
                    {
                        "name": "premium",
                        "rows": "one",
                        "outputs": [
                            column("total_premium", "float", label="Total premium", required=True),
                            column("referred", "bool", label="Referred", required=True),
                        ],
                    },
                    {
                        "name": "vehicle_premium",
                        "rows": "many",
                        "outputs": [
                            column("line", "int", index="numbered"),
                            column("reg"),
                            column("premium", "float"),
                        ],
                    },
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
        }
    )
)


class Clock:
    """A clock moving a second on each reading."""

    def __init__(self) -> None:
        self.now = datetime(2026, 10, 30, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture(params=backends())
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Target]:
    """A database of the test's own, on each backend the run has."""
    with database(request.param, tmp_path) as target:
        yield target


@pytest.fixture
def book(store: Target) -> Iterator[QuoteBook]:
    store.make(FORM)
    with open_book(
        store.url,
        FORM,
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
        sign_in=store.sign_in,
    ) as opened:
        yield opened


_keys = iter(range(10**6))


def op() -> str:
    return f"operation-{next(_keys):06d}"


def values(**tables: Any) -> dict[str, Any]:
    """Cells by table and column name: a fully keyed motor quote, with *tables* over it."""
    base: dict[str, Any] = {
        "quote_details": [{"quote_name": "Fleet", "insured": "Acme Haulage"}],
        "policy": [{"region": "north", "drivers": "2", "start": "2026-11-01"}],
        "vehicles": [
            {"reg": "AB12 CDE", "value": "£12,500", "garaged": True},
            {},
            {"reg": "XY34 ZZZ", "value": "8000", "mileage": "9007199254740993"},
        ],
    }
    return {**base, **tables}


def document(total: Any = 512.4, referred: Any = False) -> dict[str, Any]:
    """The pricing's typed response document for a quote."""
    return {
        "premium": {"total_premium": total, "referred": referred},
        "vehicle_premium": [
            # Numbered by the Workbench Output in the order it answers them.
            {"line": 1, "reg": "AB12 CDE", "premium": 300.0},
            {"line": 2, "reg": "XY34 ZZZ", "premium": 212.4},
        ],
    }


def make(book: QuoteBook, reference: str | None = "A-1", **kwargs: Any) -> Any:
    kwargs.setdefault("values", values())
    return book.create(
        operation=op(), actor=ANA, at=book.now(), reference=reference, **kwargs
    ).quote


def save(
    book: QuoteBook,
    quote: Any,
    *,
    priced: bool = True,
    by: str = ANA,
    old: FullTerm | None = None,
    **kwargs: Any,
) -> Any:
    """*quote* saved as the app saves it; the details an MTA changes price at the premium of
    :data:`AMOUNTS` unless *old* says otherwise."""
    kwargs.setdefault("values", values())
    if quote.kind == "mta" and old is None:
        old = FullTerm(AMOUNTS["full_term_premium"])
    return book.save(
        quote.reference,
        quote.option,
        operation=kwargs.pop("operation", op()),
        version=kwargs.pop("version", quote.version),
        actor=by,
        # What the pipeline answers of its amounts, unless the document says.
        priced=PricedOutputs(
            RELEASE,
            Priced({TRANSACTION_NAME: AMOUNTS, **kwargs.pop("document", document())}, old),
        )
        if priced
        else None,
        at=book.now(),
        **kwargs,
    ).quote


def sql(store: Target, query: str) -> list[tuple[Any, ...]]:
    return store.read(query)


# ── Saving ──────────────────────────────────────────────────────────────────


def test_a_saved_quote_is_rows_of_the_forms_own_tables_read_with_plain_sql(
    book: QuoteBook, store: Target
) -> None:
    saved = save(book, make(book))

    assert saved.version == 2 and saved.priced_release == RELEASE
    assert sql(
        store, "SELECT quote_reference, quote_option, region, drivers, start FROM policy"
    ) == [("A-1", 1, "north", 2, "2026-11-01")]
    # Each vehicle under its row on the sheet, the blank row between them counted; an
    # unticked box in a filled row is false, as the request priced it.
    assert sql(
        store, "SELECT row_number, reg, value, garaged, mileage FROM vehicles ORDER BY row_number"
    ) == [(1, "AB12 CDE", 12500.0, 1, None), (3, "XY34 ZZZ", 8000.0, 0, 9007199254740993)]
    # The priced outputs sit beside the inputs, joined on the quote's identity.
    assert sql(
        store,
        "SELECT d.insured, p.total_premium FROM quote_details d JOIN premium p "
        "ON p.quote_reference = d.quote_reference AND p.quote_option = d.quote_option",
    ) == [("Acme Haulage", 512.4)]
    # A table of outputs alone keyed by its index, renamed, numbered in the pricing's order.
    assert sql(store, "SELECT line, reg FROM vehicle_premium ORDER BY line") == [
        (1, "AB12 CDE"),
        (2, "XY34 ZZZ"),
    ]


def test_saving_again_replaces_the_quotes_rows_and_an_unpriced_save_keeps_no_prices(
    book: QuoteBook, store: Target
) -> None:
    quote = save(book, make(book))
    one_vehicle = values(vehicles=[{"reg": "AB12 CDE", "value": "12500"}])

    saved = save(book, quote, priced=False, values=one_vehicle)

    assert sql(store, "SELECT reg FROM vehicles") == [("AB12 CDE",)]
    assert (
        sql(store, "SELECT * FROM premium") == []
        and sql(store, "SELECT * FROM vehicle_premium") == []
    )
    assert saved.priced_release is None and not saved.priced


def test_a_value_not_of_its_columns_type_refuses_the_whole_save_naming_each_cell(
    book: QuoteBook, store: Target
) -> None:
    quote = make(book)
    misfits = values(
        policy=[{"region": "north", "drivers": "two"}],
        vehicles=[{"reg": "A", "value": "1"}, {}, {"reg": "B", "mileage": "lots"}],
    )

    with pytest.raises(QuoteValuesError) as refused:
        save(book, quote, priced=False, values=misfits)

    assert [str(cell) for cell in refused.value.cells] == [
        "policy, Drivers",
        "vehicles row 3, Mileage",
    ]
    assert book.get("A-1", 1).version == quote.version
    assert sql(store, "SELECT drivers FROM policy") == [(2,)]


def test_nothing_else_a_quotes_cells_or_outputs_hold_refuses_a_save(
    book: QuoteBook, store: Target
) -> None:
    # An empty required input, a value below its column's minimum and a non-finite output.
    quote = make(book, values=values(policy=[{"drivers": "0"}]))

    saved = save(
        book,
        quote,
        values=values(policy=[{"drivers": "0"}]),
        document=document(total=float("nan")),
    )

    opened = book.read(saved.reference, saved.option)
    assert opened.outputs is not None
    assert opened.outputs["premium"] == [
        {"quote_reference": "A-1", "quote_option": 1, "referred": False}
    ]
    # The non-finite price is kept empty: no engine is handed one, SQL Server holding none.
    assert sql(store, "SELECT total_premium, referred FROM premium") == [(None, 0)]


# ── Repeated writes ─────────────────────────────────────────────────────────


def test_a_save_repeated_under_its_key_answers_the_quote_and_writes_once(
    book: QuoteBook, store: Target
) -> None:
    quote = make(book)
    key = op()
    first = save(book, quote, operation=key)

    again = save(book, quote, operation=key)

    assert again.version == first.version == 2
    assert sql(store, "SELECT COUNT(*) FROM haute_activity WHERE action = 'saved'") == [(1,)]


def test_a_save_repeated_after_a_colleagues_is_superseded_naming_both(book: QuoteBook) -> None:
    quote = make(book)
    key = op()
    mine = save(book, quote, operation=key)
    save(book, mine, by=JO)

    with pytest.raises(WriteSupersededError) as superseded:
        save(book, quote, operation=key)

    assert superseded.value.changed_by == JO
    assert superseded.value.landed_at < superseded.value.changed_at


def test_one_save_sent_twice_at_once_is_one_write_and_two_saves_land_once(book: QuoteBook) -> None:
    quote = make(book)
    key = op()
    answers: list[Any] = []

    def send(over: Any, operation: str) -> None:
        try:
            answers.append(save(book, over, operation=operation))
        except Exception as exc:  # each thread's outcome is the test's
            answers.append(exc)

    twice = [context_thread(send, args=(quote, key)) for _ in range(2)]
    for thread in twice:
        thread.start()
    for thread in twice:
        thread.join()
    assert [getattr(answer, "version", answer) for answer in answers] == [2, 2]

    current = book.get("A-1", 1)
    answers.clear()
    rivals = [context_thread(send, args=(current, op())) for _ in range(2)]
    for thread in rivals:
        thread.start()
    for thread in rivals:
        thread.join()
    assert sorted(type(answer).__name__ for answer in answers) == ["AppQuote", "StaleQuoteError"]
    assert book.get("A-1", 1).version == current.version + 1


def test_a_creation_repeated_under_its_key_makes_one_quote(book: QuoteBook, store: Target) -> None:
    key = op()
    made = book.create(operation=key, actor=ANA, values=values(), at=book.now(), reference="A-1")
    source = Source("A-1", 1, "alternative")
    alt_key = op()
    first = book.create(
        operation=alt_key, actor=ANA, values=values(), at=book.now(), reference=None, source=source
    )

    again = book.create(operation=key, actor=ANA, values=values(), at=book.now(), reference="A-1")
    alt_again = book.create(
        operation=alt_key, actor=ANA, values=values(), at=book.now(), reference=None, source=source
    )

    assert (again.quote.reference, again.quote.option) == (made.quote.reference, 1)
    assert (alt_again.quote.option, first.quote.option) == (2, 2)
    # A repeat answers what the quote holds, as the first write did.
    assert again.values == made.values
    assert sql(store, "SELECT COUNT(*) FROM quote_details") == [(2,)]


@pytest.mark.parametrize("archived", [False, True], ids=["in-use", "archived-since"])
def test_a_creation_whose_first_copy_lands_while_it_is_made_answers_that_quote(
    book: QuoteBook, store: Target, monkeypatch: pytest.MonkeyPatch, archived: bool
) -> None:
    """WB-70: two copies of one creation sent at once. The second checks the reference and its
    key before the first has committed, then finds the first's row in its way: it is answered
    with the quote its key made, never told the reference is someone else's, nor, that quote
    archived by then and its reference free, made another."""
    key = op()
    made = book.create(operation=key, actor=ANA, values=values(), at=book.now(), reference="A-1")
    if archived:
        book.archive("A-1", 1, version=made.quote.version, actor=ANA)

    def before_the_first_landed(check: str) -> None:
        looked_up, checks = getattr(QuoteBook, check), []

        def asked(self: QuoteBook, *args: Any, **kwargs: Any) -> Any:
            checks.append("checked")
            # The second copy's first check of each, as the first copy commits.
            return None if len(checks) == 1 else looked_up(self, *args, **kwargs)

        monkeypatch.setattr(QuoteBook, check, asked)

    before_the_first_landed("_refuse_taken")
    before_the_first_landed("_replayed")

    again = book.create(operation=key, actor=ANA, values=values(), at=book.now(), reference="A-1")

    assert (again.quote.reference, again.quote.option) == (made.quote.reference, 1)
    assert again.quote.archived is archived
    assert sql(store, "SELECT COUNT(*) FROM quote_details") == [(1,)]
    if archived:
        assert make(book).label == "A-1/2"
        return
    # Another key's creation of that reference is still told it is taken.
    with pytest.raises(ReferenceTakenError, match="already holds the reference A-1"):
        make(book)


def _created_by_two_apps_at_once(store: Target, rounds: int = 30) -> None:
    """WB-70, as a page or a proxy sends a creation again while the first answer is slow:
    two apps on one database, each sent it at once, round after round, both answered with
    the one quote it made."""
    store.make(FORM)

    def opened() -> QuoteBook:
        return open_book(
            store.url,
            FORM,
            environment=store.environment,
            haute_version=HAUTE,
            sign_in=store.sign_in,
        )

    with opened() as first, opened() as second, ThreadPoolExecutor(max_workers=2) as apps:
        for each in range(rounds):
            key, reference = op(), f"R-{each}"
            together = threading.Barrier(2)

            def create(book: QuoteBook, key: str = key, reference: str = reference) -> Any:
                together.wait()
                made = book.create(
                    operation=key, actor=ANA, values=values(), at=book.now(), reference=reference
                )
                return made.quote.reference, made.quote.option

            assert list(apps.map(create, (first, second))) == [(reference, 1)] * 2, each

    assert sql(store, "SELECT COUNT(*) FROM quote_details") == [(rounds,)]


def test_two_apps_sent_one_creation_at_once_answer_the_one_quote_it_made(store: Target) -> None:
    _created_by_two_apps_at_once(store)


@pytest.fixture(
    params=[
        pytest.param(name, marks=pytest.mark.store_servers)
        for name in configured()
        if name == "sqlserver"
    ]
)
def sqlserver_locking(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Target]:
    """A database of the test's own on SQL Server, read committed by its locks: snapshot off."""
    with database(request.param, tmp_path) as target:
        name = make_url(target.url).database
        target.script(
            f"ALTER DATABASE {name} SET READ_COMMITTED_SNAPSHOT OFF WITH ROLLBACK IMMEDIATE"
        )
        yield target


@pytest.fixture(
    params=[
        pytest.param(name, marks=pytest.mark.store_servers)
        for name in configured()
        if name == "postgresql"
    ]
)
def postgresql_snapshots(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Target]:
    """A database of the test's own on PostgreSQL whose default is a transaction reading one
    snapshot throughout, taken as its first statement runs."""
    with database(request.param, tmp_path) as target:
        name = make_url(target.url).database
        target.script(
            f"ALTER DATABASE {name} SET default_transaction_isolation TO 'repeatable read'"
        )
        yield target


def test_two_apps_sent_one_creation_at_once_on_a_locking_sql_server(
    sqlserver_locking: Target,
) -> None:
    _created_by_two_apps_at_once(sqlserver_locking)


def test_a_key_reused_for_another_quote_or_person_is_refused(book: QuoteBook) -> None:
    key = op()
    quote = make(book)
    other = make(book, "B-1")
    save(book, quote, operation=key)

    with pytest.raises(QuoteStoreError, match="used for another write"):
        save(book, other, operation=key)
    with pytest.raises(QuoteStoreError, match="used for another write"):
        save(book, quote, operation=key, by=JO)


# ── Stages ──────────────────────────────────────────────────────────────────


def test_mark_final_needs_a_price_of_the_running_release_and_every_required_value(
    book: QuoteBook,
) -> None:
    quote = make(book, values=values(policy=[{"region": "north"}]))
    unpriced = save(book, quote, priced=False)
    with pytest.raises(QuoteNotReadyError, match="Save A-1/1 without errors before marking"):
        book.finalise("A-1", 1, version=unpriced.version, actor=ANA, release=RELEASE)

    priced = save(
        book,
        unpriced,
        values=values(policy=[{"region": "north"}]),
        document=document(total=None),
    )
    with pytest.raises(QuoteNotReadyError, match="not this one, release-2"):
        book.finalise("A-1", 1, version=priced.version, actor=ANA, release="release-2")
    with pytest.raises(QuoteNotReadyError) as not_ready:
        book.finalise("A-1", 1, version=priced.version, actor=ANA, release=RELEASE)
    assert not_ready.value.failing == [
        "policy.Drivers needs a value",
        "premium.Total premium needs a value",
    ]
    assert str(not_ready.value) == (
        "A-1/1 cannot be marked final yet: policy.Drivers needs a value; "
        "premium.Total premium needs a value."
    )

    ready = save(book, priced)
    final = book.finalise("A-1", 1, version=ready.version, actor=JO, release=RELEASE)
    assert final.stage == "final" and final.final_by == JO


@pytest.mark.parametrize(
    ("vehicles", "referred", "missing"),
    [
        # Filled in two rows and empty in the third.
        (
            [{"reg": "A", "value": "1"}, {"reg": "B", "value": "2"}, {"reg": "C"}],
            False,
            ["vehicles row 3.Value needs a value"],
        ),
        # A table without rows passes.
        ([], False, []),
        # Zero is a value.
        ([{"reg": "A", "value": "0"}], False, []),
        # A required True/false output holding null refuses it; false passes.
        ([{"reg": "A", "value": "1"}], None, ["premium.Referred needs a value"]),
    ],
    ids=["a row empty", "no rows", "zero", "a null tick"],
)
def test_a_required_column_holds_a_value_in_every_row(
    book: QuoteBook, vehicles: list[dict[str, Any]], referred: Any, missing: list[str]
) -> None:
    quote = save(
        book, make(book), values=values(vehicles=vehicles), document=document(referred=referred)
    )

    if missing:
        with pytest.raises(QuoteNotReadyError) as not_ready:
            book.finalise("A-1", 1, version=quote.version, actor=ANA, release=RELEASE)
        assert not_ready.value.failing == missing
    else:
        assert (
            book.finalise("A-1", 1, version=quote.version, actor=ANA, release=RELEASE).stage
            == "final"
        )


def test_a_detail_that_says_nothing_is_left_out_and_a_box_left_unticked_is_kept() -> None:
    entry = {"rates_basis": "", "cancellation_reason": "  ", "cancelled_from_inception": False}
    typed = {
        "quote_details": [{"insured": "  ", "quote_name": "Fleet"}],
        "transaction_details": [entry],
    }
    said = {"quote_name": "Fleet", "cancelled_from_inception": False}

    assert details_of(typed, "quote_reference") == said
    assert with_details(typed, {**said, "insured": "  "}, "quote_reference") == {
        "quote_details": [{"quote_name": "Fleet"}],
        "transaction_details": [{"cancelled_from_inception": False}],
    }


def test_text_of_spaces_alone_is_no_value(book: QuoteBook) -> None:
    spaces = values(policy=[{"region": "   ", "drivers": "2"}])
    quote = save(book, make(book, values=spaces), values=spaces)

    with pytest.raises(QuoteNotReadyError) as not_ready:
        book.finalise("A-1", 1, version=quote.version, actor=ANA, release=RELEASE)
    assert not_ready.value.failing == ["policy.Region needs a value"]


#: A form whose columns hold every kind of rule: a range, allowed values, a required input
#: the sheets show for the north alone, and a validation the pipeline fills.
RULED = with_own_tables(
    FormSpec.model_validate(
        {
            "name": PROJECT,
            "schema": {
                "tables": [
                    {
                        "name": "policy",
                        "rows": "one",
                        "inputs": [
                            column("region", label="Region", options=["north", "south"]),
                            column("age", "int", label="Age", min=17, max=99),
                            column("trade", label="Trade", required=True),
                        ],
                        "outputs": [
                            column("premium", "float"),
                            column(
                                "premium_ok",
                                "bool",
                                label="Premium check",
                                validation=True,
                                validation_message="The premium is below the minimum",
                            ),
                        ],
                    }
                ]
            },
            "pages": [
                {
                    "id": "p",
                    "title": "Sheet 1",
                    "width": 1280,
                    "sections": [
                        {
                            "id": "s",
                            "title": "s",
                            "height": 400,
                            "widgets": [
                                {
                                    "id": "w_policy",
                                    "name": "w_policy",
                                    "type": "collection",
                                    "x": 0,
                                    "y": 0,
                                    "w": 720,
                                    "h": 120,
                                    "fields": [
                                        {"table": "policy", "column": "region"},
                                        {"table": "policy", "column": "age"},
                                    ],
                                },
                                {
                                    "id": "w_trade",
                                    "name": "w_trade",
                                    "type": "collection",
                                    "x": 0,
                                    "y": 140,
                                    "w": 720,
                                    "h": 120,
                                    "fields": [{"table": "policy", "column": "trade"}],
                                    "show_when": {
                                        "conditions": [
                                            {
                                                "table": "policy",
                                                "column": "region",
                                                "op": "equals",
                                                "values": ["north"],
                                            }
                                        ]
                                    },
                                },
                            ],
                        }
                    ],
                }
            ],
        }
    )
)


@pytest.fixture
def ruled(store: Target) -> Iterator[QuoteBook]:
    store.make(RULED)
    with open_book(
        store.url,
        RULED,
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
        sign_in=store.sign_in,
    ) as opened:
        yield opened


def ruled_values(**policy: Any) -> dict[str, Any]:
    return {"quote_details": [{"quote_name": "Fleet"}], "policy": [policy]}


def ruled_document(premium_ok: Any) -> dict[str, Any]:
    return {"policy": {"premium": 100.0, "premium_ok": premium_ok}}


def ruled_quote(book: QuoteBook, premium_ok: Any, **policy: Any) -> Any:
    """A quote of the ruled form saved with *policy* typed and the validation as priced."""
    typed = ruled_values(**policy)
    return save(book, make(book, values=typed), values=typed, document=ruled_document(premium_ok))


def test_mark_final_is_refused_naming_each_range_allowed_value_and_validation_failed(
    ruled: QuoteBook,
) -> None:
    # East typed over the sheet's choices, as an import or an older form leaves a value.
    quote = ruled_quote(ruled, False, region="east", age="16")

    with pytest.raises(QuoteNotReadyError) as not_ready:
        ruled.finalise("A-1", 1, version=quote.version, actor=ANA, release=RELEASE)

    assert not_ready.value.failing == [
        "policy.Region must be one of its allowed values",
        "policy.Age must be from 17 to 99",
        "policy.Premium check: The premium is below the minimum",
    ]
    assert ruled.get("A-1", 1).stage == "draft"


def test_a_validation_the_pipeline_leaves_unfilled_refuses_mark_final(ruled: QuoteBook) -> None:
    quote = ruled_quote(ruled, None, region="south", age="40")

    with pytest.raises(QuoteNotReadyError) as not_ready:
        ruled.finalise("A-1", 1, version=quote.version, actor=ANA, release=RELEASE)

    assert not_ready.value.failing == ["policy.Premium check: The premium is below the minimum"]


def test_a_required_input_the_sheets_hide_for_the_quote_does_not_stop_mark_final(
    ruled: QuoteBook,
) -> None:
    # Trade shows for the north alone: required there, and nobody's to fill in the south.
    north = ruled_quote(ruled, True, region="north", age="40")
    with pytest.raises(QuoteNotReadyError) as not_ready:
        ruled.finalise("A-1", 1, version=north.version, actor=ANA, release=RELEASE)
    assert not_ready.value.failing == ["policy.Trade needs a value"]

    south = save(
        ruled,
        north,
        values=ruled_values(region="south", age="40"),
        document=ruled_document(True),
    )

    final = ruled.finalise("A-1", 1, version=south.version, actor=ANA, release=RELEASE)
    assert final.stage == "final"


def test_validation_passed_says_whether_the_quote_as_saved_can_be_marked_final(
    ruled: QuoteBook, store: Target
) -> None:
    def passed() -> Any:
        return ruled.get("A-1", 1).details.get("validation_passed")

    def said(**policy: Any) -> dict[str, Any]:
        # A page's own word for it, the opposite of the truth each time, is never read.
        typed = ruled_values(**policy)
        typed["quote_details"][0]["validation_passed"] = policy["age"] != "40"
        return typed

    def failing() -> dict[int, int]:
        """What the policy's page counts, of an entry that fails alone."""
        return dict(ruled.policy("A-1").failing)

    # As made, unpriced: the validation the pipeline fills is unfilled.
    made = make(ruled, values=said(region="north", age="40"))
    assert passed() is False
    # The premium and fee of the entry, the blank trade and the validation.
    assert failing() == {1: 4}

    # Priced, the north's required trade still blank, so marking it final is refused.
    north = save(ruled, made, values=said(region="north", age="40"), document=ruled_document(True))
    assert passed() is False
    with pytest.raises(QuoteNotReadyError) as refused:
        ruled.finalise("A-1", 1, version=north.version, actor=ANA, release=RELEASE)
    # As many as marking it final names.
    assert failing() == {1: len(refused.value.failing)} == {1: 1}

    # Every check passing, it says so, and the quote is marked final.
    south = save(ruled, north, values=said(region="south", age="40"), document=ruled_document(True))
    assert passed() is True
    assert failing() == {}
    assert sql(store, "SELECT validation_passed FROM quote_details") in ([(True,)], [(1,)])
    final = ruled.finalise("A-1", 1, version=south.version, actor=ANA, release=RELEASE)
    assert final.details["validation_passed"] is True

    # A change that writes no rows leaves it; a save failing a check turns it off.
    draft = ruled.reopen("A-1", 1, version=final.version, actor=ANA, reason="Age corrected")
    assert draft.details["validation_passed"] is True
    save(ruled, draft, values=said(region="south", age="16"), document=ruled_document(True))
    assert passed() is False
    # A save without a price leaves the validation unfilled again.
    save(ruled, ruled.get("A-1", 1), values=said(region="south", age="40"), priced=False)
    assert passed() is False


def test_a_final_quote_takes_no_save_until_it_is_reopened_with_a_reason(
    book: QuoteBook, store: Target
) -> None:
    ready = save(book, make(book))
    final = book.finalise("A-1", 1, version=ready.version, actor=ANA, release=RELEASE)

    with pytest.raises(QuoteLockedError, match="is final: reopen it"):
        save(book, final)
    with pytest.raises(QuoteStoreError, match="Give a reason"):
        book.reopen("A-1", 1, version=final.version, actor=ANA, reason="  ")

    reopened = book.reopen(
        "A-1", 1, version=final.version, actor=JO, reason="Broker asked for a lower excess"
    )

    assert reopened.stage == "draft"
    assert sql(
        store, "SELECT action, actor, reason FROM haute_activity WHERE action = 'reopened'"
    ) == [("reopened", JO, "Broker asked for a lower excess")]
    assert save(book, reopened).version == reopened.version + 1


# ── Binding ─────────────────────────────────────────────────────────────────

POLICY_YEAR = {"inception_date": "2027-01-01", "expiry_date": "2027-12-31"}


def policy_values(**details: Any) -> dict[str, Any]:
    """A fully keyed quote with its policy dates, *details* over them."""
    held = {"quote_name": "Fleet", "insured": "Acme Haulage", **POLICY_YEAR, **details}
    return values(**entry_rows({name: value for name, value in held.items() if value}))


def final_quote(
    book: QuoteBook, reference: str | None = "A-1", source: Source | None = None, **details: Any
) -> Any:
    """A quote of its own, or made from *source*, priced and marked final."""
    typed = policy_values(**details)
    made = make(book, reference, source=source, values=typed)  # type: ignore[arg-type]
    ready = save(book, made, values=typed)
    return book.finalise(
        ready.reference, ready.option, version=ready.version, actor=ANA, release=RELEASE
    )


def bind(book: QuoteBook, quote: Any, *, by: str = ANA, operation: str | None = None) -> Any:
    return book.bind(
        quote.reference,
        quote.option,
        operation=operation or op(),
        version=quote.version,
        actor=by,
    )


def undo(
    book: QuoteBook,
    quote: Any,
    *,
    by: str = ANA,
    operation: str | None = None,
    reason: str = "Bound the wrong option",
) -> Any:
    return book.undo(
        quote.reference,
        quote.option,
        operation=operation or op(),
        version=quote.version,
        actor=by,
        reason=reason,
    )


def test_a_final_quote_is_bound_holding_what_it_held(book: QuoteBook, store: Target) -> None:
    final = final_quote(book)
    before = book.read("A-1", 1)

    bound = bind(book, final, by=JO)

    after = book.read("A-1", 1)
    assert (after.outputs, after.values["policy"], after.values["vehicles"]) == (
        before.outputs,
        before.values["policy"],
        before.values["vehicles"],
    )
    assert (bound.stage, bound.priced_release, bound.version) == (
        "bound",
        RELEASE,
        final.version + 1,
    )
    assert (bound.final_by, bound.final_at) == (ANA, final.final_at)
    assert bound.locked_by == JO and bound.locked_at > final.final_at
    assert after.quote == bound and bound.bound_option == 1
    assert sql(store, "SELECT stage FROM quote_details") == [("bound",)]
    assert [entry.action for entry in book.activity("A-1", 1).entries][-2:] == [
        "finalised",
        "bound",
    ]


def test_a_quote_not_final_or_archived_is_not_bound(book: QuoteBook) -> None:
    draft = save(book, make(book, values=policy_values()), values=policy_values())
    with pytest.raises(QuoteLockedError, match="Mark A-1/1 final before binding it"):
        bind(book, draft)
    final = final_quote(book, "B-1")
    archived = book.archive("B-1", 1, version=final.version, actor=ANA)
    with pytest.raises(QuoteLockedError, match="B-1/1 is archived: restore it"):
        bind(book, archived)
    with pytest.raises(StaleQuoteError, match="has changed since you opened it"):
        bind(book, final)

    assert (book.get("A-1", 1).stage, book.get("B-1", 1).stage) == ("draft", "final")


@pytest.mark.parametrize(
    ("details", "why"),
    [
        ({"inception_date": ""}, "without a value in Inception date: amend it"),
        (
            {"inception_date": "", "expiry_date": ""},
            "without a value in Inception date and Expiry date: amend it",
        ),
        (
            {"inception_date": "2028-01-01"},
            "with its Inception date after its Expiry date: amend it",
        ),
    ],
)
@pytest.mark.repeats_sqlite
def test_a_quote_is_bound_only_with_its_policy_dates_the_right_way_round(
    book: QuoteBook, details: dict[str, Any], why: str
) -> None:
    final = final_quote(book, **details)

    with pytest.raises(QuoteNotReadyError, match=why):
        bind(book, final)

    assert book.get("A-1", 1) == final


def test_a_policy_of_one_day_is_bound(book: QuoteBook) -> None:
    final = final_quote(book, expiry_date=POLICY_YEAR["inception_date"])

    assert bind(book, final).stage == "bound"


def test_a_policy_covering_no_day_is_not_bound(store: Target, book: QuoteBook) -> None:
    """Where cover ends as the expiry date starts, one from a day to itself covers none."""
    day = date.fromisoformat(POLICY_YEAR["inception_date"])
    same, next_day = day.isoformat(), (day + timedelta(days=1)).isoformat()
    final = final_quote(book, expiry_date=same)
    with open_book(
        store.url,
        FORM.model_copy(update={"cover_ends": "start_of_day"}),
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
        sign_in=store.sign_in,
    ) as other:
        why = "A-1/1 cannot be bound with its Inception date on its Expiry date: amend it"
        with pytest.raises(QuoteNotReadyError, match=why):
            bind(other, final)
        assert bind(other, final_quote(other, "B-1", expiry_date=next_day)).stage == "bound"


def test_a_bound_quote_takes_no_save_or_archiving_and_is_not_reopened(book: QuoteBook) -> None:
    bound = bind(book, final_quote(book))
    held = book.read("A-1", 1)

    refused = pytest.raises(QuoteLockedError, match="A-1/1 is bound: undo that, giving a reason")
    with refused:
        save(book, bound, values=policy_values())
    with pytest.raises(QuoteLockedError, match="A-1/1 is bound: undo that, giving a reason"):
        book.reopen("A-1", 1, version=bound.version, actor=ANA, reason="A lower excess")
    with pytest.raises(QuoteLockedError, match="A-1/1 is bound: undo that, giving a reason"):
        book.archive("A-1", 1, version=bound.version, actor=ANA)
    with pytest.raises(QuoteLockedError, match="A-1/1 is bound already"):
        book.finalise("A-1", 1, version=bound.version, actor=ANA, release=RELEASE)
    with pytest.raises(QuoteLockedError, match="A-1/1 is bound already"):
        bind(book, bound)
    assert book.read("A-1", 1) == held

    # Who it is with, its note and its Exports go on.
    book.record_export("A-1", 1, version=bound.version, actor=JO, release=RELEASE)
    noted = book.set_note("A-1", 1, actor=JO, note="Documents sent")
    assigned = book.assign("A-1", 1, version=bound.version, actor=ANA, assignee=JO)
    assert (assigned.stage, assigned.assignee) == ("bound", JO)
    # Each answers who bound it and when, as the days it can be amended for run from then.
    for answered in (noted, assigned):
        assert (answered.locked_by, answered.locked_at) == (ANA, bound.locked_at)


def test_a_term_has_one_bound_option_and_the_rest_are_no_way_on(book: QuoteBook) -> None:
    first = final_quote(book)
    second = final_quote(book, None, Source("A-1", 1, "alternative"))
    draft = make(book, None, source=Source("A-1", 1, "alternative"), values=policy_values())
    bound = bind(book, second)

    with pytest.raises(QuoteLockedError, match="A-1/2 is bound already: a term has one"):
        bind(book, first)
    for option in (1, 2, 3):
        with pytest.raises(
            QuoteLockedError, match="A-1/2 is bound, so its term takes no alternative"
        ):
            make(book, None, source=Source("A-1", option, "alternative"))
    with pytest.raises(QuoteLockedError, match="A-1/2 is bound: renew it rather than A-1/1"):
        make(book, "R-1", source=Source("A-1", 1, "renewal"))

    # What is made from the bound one, or copied from any, is made, and a draft beside it saves
    # and is marked final.
    renewal = make(book, "R-2", source=Source("A-1", 2, "renewal"))
    assert renewal.source == Source("A-1", 2, "renewal", second.content_version)
    assert make(book, "D-1", source=Source("A-1", 1, "duplicate")).stage == "draft"
    ready = save(book, draft, values=policy_values())
    final = book.finalise("A-1", 3, version=ready.version, actor=ANA, release=RELEASE)
    assert (final.stage, final.bound_option, bound.bound_option) == ("final", 2, 2)


def test_an_undo_takes_a_bound_quote_back_to_final_giving_a_reason(book: QuoteBook) -> None:
    final = final_quote(book)
    held = book.read("A-1", 1)
    bound = bind(book, final)
    with pytest.raises(QuoteStoreError, match="Give a reason for undoing it"):
        undo(book, bound, reason="  ")

    back = undo(book, bound, by=JO)

    after = book.read("A-1", 1)
    assert (back.stage, back.bound_option, back.locked_by) == ("final", None, None)
    assert (back.final_by, back.final_at) == (ANA, final.final_at)
    assert (after.outputs, after.values["policy"]) == (held.outputs, held.values["policy"])
    newest = book.activity("A-1", 1).entries[-1]
    assert (newest.action, newest.actor, newest.reason) == ("undone", JO, "Bound the wrong option")
    with pytest.raises(QuoteLockedError, match="A-1/1 is not bound"):
        undo(book, back)
    draft = book.reopen("A-1", 1, version=back.version, actor=ANA, reason="A lower excess")
    assert save(book, draft, values=policy_values()).stage == "draft"


def test_an_undo_keeps_all_the_quote_held_whatever_is_saved_over_it_after(
    book: QuoteBook, store: Target
) -> None:
    """What was sold is told from the history, once the quote is saved as something else."""
    undo(book, bind(book, final_quote(book)))
    draft = book.reopen("A-1", 1, version=book.get("A-1", 1).version, actor=ANA, reason="Broker")
    other = policy_values(insured="Smith Freight")
    other = {**other, "policy": [{"region": "south"}], "vehicles": []}
    save(book, draft, values=other, document=document(total=99.0))

    [(kept,)] = sql(store, "SELECT changes FROM haute_activity WHERE action = 'undone'")
    held = json.loads(kept)["held"]
    assert held.keys() == {table.name for table in FORM.data_schema.tables}
    [details] = held["quote_details"]
    said = (details["insured"], details["inception_date"], details["stage"], details["saved_by"])
    assert said == ("Acme Haulage", "2027-01-01", "bound", ANA)
    of_quote = {"quote_reference": "A-1", "quote_option": 1}
    typed = {"region": "north", "drivers": 2, "start": "2026-11-01", "telematics": False}
    assert held["policy"] == [{**of_quote, **typed}]
    assert [(row["row_number"], row["reg"], row["value"]) for row in held["vehicles"]] == [
        (1, "AB12 CDE", 12500.0),
        (3, "XY34 ZZZ", 8000.0),
    ]
    assert held["premium"] == [{**of_quote, "total_premium": 512.4, "referred": False}]
    assert [row["premium"] for row in held["vehicle_premium"]] == [300.0, 212.4]
    assert held["transaction_details"][0]["total_charged"] == AMOUNTS["full_term_premium"]
    # The page is sent none of it: it is for whoever reads the database.
    [entry] = [each for each in book.activity("A-1", 1).entries if each.action == "undone"]
    assert (entry.reason, entry.changes, entry.kept) == ("Bound the wrong option", [], [])


def test_an_undo_is_refused_while_a_renewal_rests_on_the_quote(book: QuoteBook) -> None:
    bound = bind(book, final_quote(book))
    # A duplicate rests on nothing.
    make(book, "D-1", source=Source("A-1", 1, "duplicate"))
    renewal = make(book, "R-1", source=Source("A-1", 1, "renewal"), values=policy_values())

    with pytest.raises(QuoteLockedError, match="A-1/1 was renewed to R-1/1: archive R-1/1"):
        undo(book, bound)
    # The renewal archived, its alternative rests on the quote as it did.
    beside = make(book, None, source=Source("R-1", 1, "alternative"), values=policy_values())
    book.archive("R-1", 1, version=renewal.version, actor=ANA)
    with pytest.raises(QuoteLockedError, match="A-1/1 was renewed to R-1/2: archive R-1/2"):
        undo(book, bound)

    sold = book.finalise(
        "R-1",
        2,
        version=save(book, beside, values=policy_values()).version,
        actor=ANA,
        release=RELEASE,
    )
    sold = bind(book, sold)
    with pytest.raises(QuoteLockedError, match="renewed to R-1/2: undo and archive R-1/2 before"):
        undo(book, bound)

    book.archive("R-1", 2, version=undo(book, sold).version, actor=ANA)
    assert undo(book, bound).stage == "final"


def test_a_bind_and_an_undo_sent_again_act_once(book: QuoteBook) -> None:
    final = final_quote(book)
    key, back_key = op(), op()

    bound = bind(book, final, operation=key)
    assert bind(book, final, operation=key) == bound
    with pytest.raises(QuoteStoreError, match="used for another write"):
        undo(book, bound, operation=key)

    back = undo(book, bound, operation=back_key)
    assert undo(book, bound, operation=back_key) == back
    actions = [entry.action for entry in book.activity("A-1", 1).entries]
    assert (actions.count("bound"), actions.count("undone")) == (1, 1)

    # Undone since, the bind sent again says so rather than binding it again.
    with pytest.raises(WriteSupersededError, match="Your bind of A-1/1 landed at"):
        bind(book, final, operation=key)
    assert book.get("A-1", 1) == back


def test_the_quotes_of_each_stage_are_paged_newest_saved_first(book: QuoteBook) -> None:
    make(book, "D-1")
    final_quote(book, "F-1")
    bind(book, final_quote(book, "B-1"))
    put_by = make(book, "X-1")
    book.archive("X-1", 1, version=put_by.version, actor=ANA)

    def listed(*stages: Any) -> list[str]:
        return [quote.label for quote in book.page(stages=stages).quotes]

    assert listed() == ["B-1/1", "F-1/1", "D-1/1"]
    assert listed("bound") == ["B-1/1"]
    assert listed("bound", "final") == ["B-1/1", "F-1/1"]
    assert book.page(stages=("bound",)).quotes[0].bound_option == 1

    first = book.page(limit=2)
    second = book.page(limit=2, cursor=first.next_cursor)
    assert [quote.reference for quote in first.quotes + second.quotes] == ["B-1", "F-1", "D-1"]
    assert second.next_cursor is None
    with pytest.raises(QuoteStoreError, match="not one this list gave"):
        book.page(cursor=book.policies(actor=ANA, limit=1).next_cursor)


def _sent_as_the_first_was_checked(
    store: Target, rule: str, first: Any, second: Any, form: FormSpec = FORM
) -> tuple[Any, Any]:
    """What *first* and *second* each did, its answer or its refusal, *second* sent by another
    app once *first*'s *rule* has let it go on and before it writes: finished then, unless it
    is made to wait for *first* to end. Both on the day the tests' quotes are made."""

    def outcome(work: Any, book: QuoteBook) -> Any:
        try:
            return work(book)
        except QuoteStoreError as refused:
            return refused

    def opened() -> QuoteBook:
        return open_book(
            store.url,
            form,
            environment=store.environment,
            haute_version=HAUTE,
            clock=Clock(),
            sign_in=store.sign_in,
        )

    checked, finished = threading.Event(), threading.Event()
    with opened() as one, opened() as other, ThreadPoolExecutor(max_workers=2) as apps:
        allowed = getattr(one, rule)

        def paused(*args: Any, **kwargs: Any) -> Any:
            found = allowed(*args, **kwargs)
            checked.set()
            finished.wait(1)
            return found

        setattr(one, rule, paused)

        def later() -> Any:
            assert checked.wait(20)
            try:
                return outcome(second, other)
            finally:
                finished.set()

        sent = apps.submit(later)
        return apps.submit(outcome, first, one).result(60), sent.result(60)


def _two_binds_at_once_leave_one(store: Target) -> None:
    store.make(FORM)
    with open_book(
        store.url,
        FORM,
        environment=store.environment,
        haute_version=HAUTE,
        sign_in=store.sign_in,
    ) as book:
        options = [final_quote(book), final_quote(book, None, Source("A-1", 1, "alternative"))]

    first, second = _sent_as_the_first_was_checked(
        store,
        "_refuse_bind",
        lambda app: bind(app, options[1]),
        lambda app: bind(app, options[0]),
    )

    assert first.stage == "bound"
    assert isinstance(second, QuoteLockedError) and "A-1/2 is bound already" in str(second)
    assert sql(store, "SELECT quote_option FROM quote_details WHERE stage = 'bound'") == [(2,)]


def _an_undo_and_a_renewal_at_once_leave_one_after_the_other(store: Target) -> None:
    store.make(FORM)
    with open_book(
        store.url,
        FORM,
        environment=store.environment,
        haute_version=HAUTE,
        sign_in=store.sign_in,
    ) as book:
        before, after = (bind(book, final_quote(book, name)) for name in ("A-1", "B-1"))

    def renewed(app: QuoteBook, reference: str) -> Any:
        return make(app, f"{reference}-R", source=Source(reference, 1, "renewal"))

    # The Undo first: the renewal is then one of a final quote.
    undone, renewal = _sent_as_the_first_was_checked(
        store, "_refuse_undo", lambda app: undo(app, before), lambda app: renewed(app, "A-1")
    )
    assert (undone.stage, renewal.label) == ("final", "A-1-R/1")
    # The renewal first: the Undo then reads it, and is refused.
    renewal, undone = _sent_as_the_first_was_checked(
        store, "_made_of", lambda app: renewed(app, "B-1"), lambda app: undo(app, after)
    )
    assert renewal.label == "B-1-R/1"
    assert isinstance(undone, QuoteLockedError) and "renewed to B-1-R/1" in str(undone)


def test_two_binds_at_once_leave_one(store: Target) -> None:
    _two_binds_at_once_leave_one(store)


def test_two_binds_at_once_on_a_locking_sql_server(sqlserver_locking: Target) -> None:
    _two_binds_at_once_leave_one(sqlserver_locking)


def test_two_binds_at_once_on_a_postgresql_reading_snapshots(
    postgresql_snapshots: Target,
) -> None:
    _two_binds_at_once_leave_one(postgresql_snapshots)


def test_an_undo_and_a_renewal_at_once_leave_one_after_the_other(store: Target) -> None:
    _an_undo_and_a_renewal_at_once_leave_one_after_the_other(store)


def test_an_undo_and_a_renewal_at_once_on_a_locking_sql_server(
    sqlserver_locking: Target,
) -> None:
    _an_undo_and_a_renewal_at_once_leave_one_after_the_other(sqlserver_locking)


def _beside_a_bind(store: Target, rule: str, first: Any, second: Any) -> tuple[Any, Any]:
    """What *first* and *second* each did over a reference of two final options and a draft,
    each given the book and the quotes, *second* sent once *first* has passed *rule*."""
    store.make(FORM)
    with open_book(
        store.url,
        FORM,
        environment=store.environment,
        haute_version=HAUTE,
        sign_in=store.sign_in,
    ) as book:
        beside = Source("A-1", 1, "alternative")
        held = [final_quote(book), final_quote(book, None, beside), make(book, None, source=beside)]
    return _sent_as_the_first_was_checked(
        store, rule, lambda app: first(app, held), lambda app: second(app, held)
    )


@pytest.mark.parametrize(
    ("rule", "write"),
    [
        ("_replace_rows", lambda app, held: save(app, held[2])),
        ("_record", lambda app, held: app.set_note("A-1", 3, actor=ANA, note="Call back")),
        (
            "_record",
            lambda app, held: app.assign("A-1", 3, version=held[2].version, actor=ANA, assignee=JO),
        ),
        (
            "_record",
            lambda app, held: app.archive("A-1", 3, version=held[2].version, actor=ANA),
        ),
    ],
    ids=["save", "note", "assign", "archive"],
)
def test_a_write_of_one_option_and_a_bind_of_another_both_land_on_a_locking_sql_server(
    sqlserver_locking: Target, rule: str, write: Any
) -> None:
    written, bound = _beside_a_bind(
        sqlserver_locking, rule, write, lambda app, held: bind(app, held[0])
    )

    assert written.option == 3
    assert (bound.option, bound.stage) == (1, "bound")


@pytest.mark.parametrize(
    "read",
    [
        lambda app, held: app.read("A-1", 2).quote,
        lambda app, held: app.page().quotes[0],
        lambda app, held: app.policies(actor=ANA).policies[0],
        lambda app, held: app.policies(actor=ANA, sort="reference", search="A-1").policies[0],
        lambda app, held: app.policy("A-1").row,
    ],
    ids=["open", "report", "list", "list-searched", "policy"],
)
def test_a_quote_read_as_it_is_bound_ends_neither_on_a_locking_sql_server(
    sqlserver_locking: Target, read: Any
) -> None:
    bound, seen = _beside_a_bind(
        sqlserver_locking, "_refuse_bind", lambda app, held: bind(app, held[1]), read
    )

    assert (bound.option, bound.stage) == (2, "bound")
    assert seen.reference == "A-1"


def test_a_quote_made_under_a_reference_already_taken_is_refused_it_holding_nothing(
    book: QuoteBook, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two quotes each duplicated under the other's reference, each holding its own source,
    would each wait to read the other's: a deadlock on a SQL Server whose reads lock."""
    final_quote(book)
    final_quote(book, "B-1")

    def never(_engine: Any) -> Any:
        raise AssertionError("a write transaction was opened")

    monkeypatch.setattr("haute._quote_store._book.writing", never)

    with pytest.raises(ReferenceTakenError) as refused:
        make(book, "B-1", source=Source("A-1", 1, "duplicate"))

    assert refused.value.reference == "B-1"


def test_two_references_binds_are_undone_at_once_on_a_locking_sql_server(
    sqlserver_locking: Target,
) -> None:
    """Each reads its own archived renewal, under another reference, as it holds its own."""
    sqlserver_locking.make(FORM)
    with open_book(
        sqlserver_locking.url,
        FORM,
        environment=sqlserver_locking.environment,
        haute_version=HAUTE,
        sign_in=sqlserver_locking.sign_in,
    ) as book:
        first, second = (bind(book, final_quote(book, each)) for each in ("A-1", "B-1"))
        for renewal, bound in (("A-2", first), ("B-2", second)):
            made = make(book, renewal, source=Source(bound.reference, 1, "renewal"))
            book.archive(renewal, 1, version=made.version, actor=ANA)

    undone = _sent_as_the_first_was_checked(
        sqlserver_locking, "_hold", lambda app: undo(app, first), lambda app: undo(app, second)
    )

    assert [(each.reference, each.stage) for each in undone] == [("A-1", "final"), ("B-1", "final")]


def test_two_policies_bound_at_once_both_land_on_a_locking_sql_server(
    sqlserver_locking: Target,
) -> None:
    """Each reads the activity for its answer once its own row is in it, and while the table is
    small the server reads all of it, waiting for the other's row: it ends one of the binds,
    which lands run again as the app runs it."""
    sqlserver_locking.make(FORM)
    at_once, runs = threading.Barrier(2), []

    def opened() -> QuoteBook:
        return open_book(
            sqlserver_locking.url,
            FORM,
            environment=sqlserver_locking.environment,
            haute_version=HAUTE,
            sign_in=sqlserver_locking.sign_in,
        )

    def bound(quote: Any) -> Any:
        with opened() as book:
            recording = book._record

            def record(*args: Any, **kwargs: Any) -> None:
                # Each has its row in the activity before either reads it; run again, it waits
                # for no one.
                book._record = recording
                at_once.wait(20)
                recording(*args, **kwargs)
                at_once.wait(20)

            def once() -> Any:
                runs.append(quote.reference)
                return bind(book, quote)

            book._record = record
            return run_again(once)

    with opened() as book:
        quotes = [final_quote(book, each) for each in ("A-1", "B-1")]
    with ThreadPoolExecutor(max_workers=2) as apps:
        done = list(apps.map(bound, quotes))

    assert [(each.reference, each.stage) for each in done] == [("A-1", "bound"), ("B-1", "bound")]
    # One of the two was ended, and run again.
    assert len(runs) > 2


def test_a_long_schedule_is_written_a_hundred_rows_at_a_time_on_sql_server(
    sqlserver_locking: Target,
) -> None:
    """To find the quote of each of a few hundred rows, SQL Server reads the whole of
    quote_details, and waits for any other quote's row a save beside this one holds."""
    sqlserver_locking.make(FORM)
    with open_book(
        sqlserver_locking.url,
        FORM,
        environment=sqlserver_locking.environment,
        haute_version=HAUTE,
        sign_in=sqlserver_locking.sign_in,
    ) as book:
        fleet = values(vehicles=[{"value": str(at + 1)} for at in range(250)])
        quote, written = make(book), []

        def watch(_c: Any, _cur: Any, statement: str, *_: Any) -> None:
            if statement.startswith("INSERT INTO vehicles "):
                written.append(statement.count("%(row_number__"))

        event.listen(book._engine, "before_cursor_execute", watch)
        save(book, quote, values=fleet)

        assert written == [100, 100, 50]
        assert len(book.read("A-1", 1).values["vehicles"]) == 250


def test_quotes_whose_rows_and_options_bound_disagree_are_read_again(
    book: QuoteBook, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As an Undo landing between the two reads leaves them: the row bound, and no version."""
    bind(book, final_quote(book))
    versions, between = book._policies, [1]

    def moved(*args: Any) -> Any:
        if between[0]:
            between[0] -= 1
            return replace(versions(*args), versions={})
        return versions(*args)

    monkeypatch.setattr(book, "_policies", moved)

    seen = book.page().quotes[0]
    assert (seen.stage, seen.bound_option) == ("bound", 1)

    between[0] = 100
    with pytest.raises(QuoteStoreError, match="kept changing"):
        book.page()


def _given(parameters: Any) -> tuple[Any, ...]:
    """A statement's parameters in order, as a driver given them by name or by place takes them."""
    return tuple(parameters.values() if isinstance(parameters, dict) else parameters)


def test_every_write_of_a_quote_holds_its_reference_before_anything_else(
    book: QuoteBook, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one lock order: a write that touched its own option first would hold it while it
    waited for the reference, and the write holding that waits for the option. Those reading
    the reference this one was renewed from hold it first, found before anything is held, as
    nothing changes what a quote was made from. A write added to the book is added here."""
    first = final_quote(book)
    beside = Source("A-1", 1, "alternative")
    quote = make(book, None, source=beside, values=policy_values())
    ran: list[list[str]] = []

    @contextmanager
    def watched(engine: Any) -> Iterator[Any]:
        with writing(engine) as connection:
            statements: list[str] = []
            ran.append(statements)
            event.listen(
                connection,
                "before_cursor_execute",
                lambda _c, _cur, statement, parameters, *_: statements.append(
                    f"{' '.join(statement.split())} {_given(parameters)}"
                ),
            )
            yield connection

    monkeypatch.setattr("haute._quote_store._book.writing", watched)

    def change(work: Any) -> None:
        nonlocal quote
        quote = work(quote)

    change(lambda held: save(book, held, values=policy_values()))
    change(lambda held: book.set_note("A-1", 2, actor=ANA, note="Call back"))
    change(lambda held: book.assign("A-1", 2, version=held.version, actor=ANA, assignee=JO))
    change(lambda held: book.archive("A-1", 2, version=held.version, actor=ANA))
    change(lambda held: book.restore("A-1", 2, version=held.version, actor=ANA))
    change(lambda held: book.finalise("A-1", 2, version=held.version, actor=ANA, release=RELEASE))
    change(lambda held: bind(book, held))
    book.record_export("A-1", 2, version=quote.version, actor=ANA, release=RELEASE)
    change(lambda held: undo(book, held))
    change(
        lambda held: book.record_outcome(
            "A-1", 2, outcome="declined", version=held.version, actor=ANA, reason="Too big"
        )
    )
    change(lambda held: book.reopen("A-1", 2, version=held.version, actor=ANA, reason="More"))
    make(book, "B-1", source=Source("A-1", first.option, "renewal"))
    mine = {statement for statements in ran for statement in statements[:1]}
    assert len(ran) == 12

    def holds(statement: str, reference: str) -> bool:
        return statement.startswith("UPDATE quote_details SET quote_version") and (
            statement.endswith(f"('{reference}', 1)")
        )

    # Restore and Bind ask first what the reference was renewed from; the others hold it.
    looked = [statement for statement in mine if not holds(statement, "A-1")]
    assert len(looked) == 1 and looked[0].startswith("SELECT"), looked
    assert all(any(holds(statement, "A-1") for statement in held[:2]) for held in ran)

    ran.clear()
    renewed = final_quote(book, None, Source("B-1", 1, "alternative"))
    bind(book, renewed)
    make(book, None, source=Source("B-1", 2, "renewal", continues=True))
    for held in (ran[0], ran[-2], ran[-1]):
        assert held[0].startswith("SELECT"), held[0]
        assert holds(held[1], "A-1") and holds(held[2], "B-1"), held[1:3]

    # A new quote holds the reference it takes again after its source's, before reading it.
    freed = make(book, "C-1")
    for source, order in (
        (None, ["C-1"]),
        (Source("A-1", 2, "duplicate"), ["A-1", "C-1"]),
        (Source("B-1", 2, "renewal"), ["A-1", "B-1", "C-1"]),
    ):
        book.archive("C-1", freed.option, version=freed.version, actor=ANA)
        ran.clear()
        freed = make(book, "C-1", source=source)
        [statements] = ran
        # A read is a SELECT, or a PRAGMA where SQLite is asked for its tables' columns.
        reads = ("SELECT", "PRAGMA")
        locks = [at for at, each in enumerate(statements) if not each.startswith(reads)]
        locks = locks[: len(order)]
        for at, reference in zip(locks, order, strict=True):
            assert holds(statements[at], reference), statements[at]
        read = [at for at, each in enumerate(statements) if "archived = " in each and "C-1" in each]
        assert read and min(read) > locks[-1]

    # Restored whole, it holds what the quote restored was renewed from, and not what option 1 was.
    listed = book.policy("C-1").row.version
    versions = book.archive_reference("C-1", version=listed, actor=ANA)
    ran.clear()
    book.restore_reference("C-1", versions=versions, actor=ANA)
    [statements] = ran
    assert holds(statements[1], "B-1") and holds(statements[2], "C-1"), statements[:3]


# ── Changing a quote ────────────────────────────────────────────────────────


def test_assigning_archiving_and_restoring_keep_the_values_and_the_prices(book: QuoteBook) -> None:
    saved = save(book, make(book))
    before = book.read("A-1", 1)

    assigned = book.assign("A-1", 1, version=saved.version, actor=ANA, assignee=JO)
    archived = book.archive("A-1", 1, version=assigned.version, actor=ANA)
    with pytest.raises(QuoteLockedError, match="archived: restore it"):
        save(book, archived)
    restored = book.restore("A-1", 1, version=archived.version, actor=JO)

    after = book.read("A-1", 1)

    def typed(opened: Any) -> dict[str, Any]:
        # What was typed and priced, the administration the changes set aside.
        return {table: rows for table, rows in opened.values.items() if table != "quote_details"}

    assert (typed(after), after.outputs) == (typed(before), before.outputs)
    assert (restored.assignee, restored.archived, archived.archived_by) == (JO, False, ANA)


def test_a_change_over_a_version_moved_on_is_refused_naming_who_moved_it(book: QuoteBook) -> None:
    quote = make(book)
    save(book, quote, by=JO)

    with pytest.raises(StaleQuoteError, match=f"{JO} saved it"):
        book.assign("A-1", 1, version=quote.version, actor=ANA, assignee=ANA)
    with pytest.raises(StaleQuoteError):
        save(book, quote)


# ── References and options ──────────────────────────────────────────────────


def test_references_are_one_only_when_they_are_the_same_case_included(
    book: QuoteBook, store: Target
) -> None:
    upper = make(book, "ABC-1")
    lower = make(book, "abc-1")
    make(book, unicodedata.normalize("NFD", "café"))

    with pytest.raises(ReferenceTakenError) as taken:
        make(book, unicodedata.normalize("NFC", "café"))
    assert taken.value.label == "café/1"
    for bad in (".", "..", "a/b", ""):
        with pytest.raises(QuoteStoreError):
            make(book, bad)
    # Saving one leaves the other's rows as they were, whatever the engine's collation.
    save(book, upper, values=values(policy=[{"region": "north", "drivers": "2"}]))
    save(book, lower, values=values(policy=[{"region": "south", "drivers": "3"}]))
    assert sql(
        store,
        "SELECT quote_reference, region, drivers FROM policy WHERE quote_reference "
        "IN ('ABC-1', 'abc-1') ORDER BY region",
    ) == [("ABC-1", "north", 2), ("abc-1", "south", 3)]


def test_two_alternatives_made_at_once_take_two_options(book: QuoteBook) -> None:
    make(book)
    made: list[Any] = []

    def alternative() -> None:
        made.append(
            book.create(
                operation=op(),
                actor=ANA,
                values=values(),
                at=book.now(),
                reference=None,
                source=Source("A-1", 1, "alternative"),
            ).quote
        )

    threads = [context_thread(alternative) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(quote.option for quote in made) == [2, 3]
    assert all(quote.source == Source("A-1", 1, "alternative", 1) for quote in made)


def test_a_quote_made_from_one_the_app_does_not_keep_is_refused(book: QuoteBook) -> None:
    with pytest.raises(QuoteNotFoundError):
        make(book, "B-1", source=Source("A-1", 1, "duplicate"))


# ── Loading ────────────────────────────────────────────────────────────────


def test_a_quote_opens_with_its_cells_as_text_and_its_rows_in_their_places(
    book: QuoteBook,
) -> None:
    save(book, make(book))

    opened = book.read("A-1", 1)

    assert opened.values["policy"] == [{"region": "north", "drivers": "2", "start": "2026-11-01"}]
    assert opened.values["vehicles"] == [
        {"reg": "AB12 CDE", "value": "12500", "garaged": True},
        {},
        {"reg": "XY34 ZZZ", "value": "8000", "mileage": "9007199254740993"},
    ]
    assert opened.dropped == []


def test_a_quote_of_its_own_says_it_is_new_and_has_no_change_to_date(
    book: QuoteBook, store: Target
) -> None:
    save(book, make(book))
    assert sql(store, "SELECT transaction_type, effective_date FROM transaction_details") == [
        ("quote", None)
    ]
    assert sql(store, "SELECT change_date, change_from_inception FROM quote_details") == [
        (None, None)
    ]

    opened = book.read("A-1", 1)

    assert opened.quote.details["transaction_type"] == "quote"
    assert opened.values["transaction_details"][0]["transaction_type"] == "quote"
    [listed] = book.page().quotes
    assert listed.details["transaction_type"] == "quote"


def test_a_quotes_outputs_open_as_the_pricing_rendered_them(book: QuoteBook) -> None:
    priced = document(total=float("inf"))
    save(book, make(book), document=priced)

    opened = book.read("A-1", 1)

    identity = {"quote_reference": "A-1", "quote_option": 1}
    answered = finite_document(
        {
            "transaction_details": {**identity, **AMOUNTS},
            "premium": {**identity, **priced["premium"]},
            "vehicle_premium": [{**identity, **row} for row in priced["vehicle_premium"]],
        }
    )
    assert opened.outputs == priced_tables(answered)
    assert opened.outputs is not None and "total_premium" not in opened.outputs["premium"][0]


def test_an_unpriced_quote_opens_with_no_outputs(book: QuoteBook) -> None:
    assert book.read(*_identity(make(book))).outputs is None


def test_a_load_that_raced_a_change_reads_the_quote_again(
    book: QuoteBook, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = save(book, make(book))
    real = QuoteBook._get
    reads: list[int] = []

    def raced(self: QuoteBook, connection: Any, reference: str, option: int) -> Any:
        # The first read sees the quote as it stood before a change that landed meanwhile.
        quote = real(self, connection, reference, option)
        reads.append(quote.version)
        return replace(quote, version=quote.version - 1) if len(reads) == 1 else quote

    monkeypatch.setattr(QuoteBook, "_get", raced)
    assert book.read("A-1", 1).quote.version == saved.version
    assert len(reads) == 2

    monkeypatch.setattr(
        QuoteBook,
        "_get",
        lambda self, connection, reference, option: replace(
            real(self, connection, reference, option), version=0
        ),
    )
    with pytest.raises(QuoteStoreError, match="kept changing while it was read"):
        book.read("A-1", 1)


def test_a_preset_row_whose_value_is_no_longer_allowed_is_named_as_dropped(
    store: Target,
) -> None:
    def perils_form(options: list[str]) -> FormSpec:
        return with_own_tables(
            FormSpec.model_validate(
                {
                    "name": PROJECT,
                    "schema": {
                        "tables": [
                            {
                                "name": "perils",
                                "rows": "many",
                                "inputs": [
                                    column(
                                        "peril",
                                        options=options,
                                        index="values",
                                        options_source={"file": "perils.csv", "column": "peril"},
                                    ),
                                    column("limit", "float"),
                                ],
                            }
                        ]
                    },
                    "pages": FORM.model_dump(by_alias=True)["pages"],
                }
            )
        )

    url, sign_in, environment = store.url, store.sign_in, store.environment
    store.make(perils_form(["AOP", "EQ"]))
    with open_book(
        url,
        perils_form(["AOP", "EQ"]),
        environment=environment,
        haute_version=HAUTE,
        sign_in=sign_in,
    ) as wide:
        typed = {"perils": [{"peril": "AOP", "limit": "100"}, {"peril": "EQ", "limit": "50"}]}
        wide.create(operation=op(), actor=ANA, values=typed, at=wide.now(), reference="P-1")

    # The allowed values are the form's rules, not its structure: the tables stay as they are.
    with open_book(
        url,
        perils_form(["AOP"]),
        environment=environment,
        haute_version=HAUTE,
        sign_in=sign_in,
    ) as narrow:
        opened = narrow.read("P-1", 1)

    assert opened.values["perils"] == [{"peril": "AOP", "limit": "100"}]
    assert opened.dropped == ["perils row 2 (EQ)"]


def _identity(quote: Any) -> tuple[str, int]:
    return quote.reference, quote.option


# ── Tables of inputs and outputs ───────────────────────────────────────────


#: A quote's equipment and perils as tables of inputs and outputs, each item's or peril's
#: premium priced onto its own row: the equipment keyed by its index renamed item_number,
#: the perils by the peril giving each row; a one-row table of both blocks; and a table of
#: outputs alone, kept by its index in the pricing's order.
BLOCKS = with_own_tables(
    FormSpec.model_validate(
        {
            "name": PROJECT,
            "schema": {
                "tables": [
                    {
                        "name": "equipment",
                        "rows": "many",
                        "inputs": [
                            column("item_number", "int", index="numbered"),
                            column("item", label="Item"),
                            column("value", "float"),
                        ],
                        "outputs": [column("premium", "float"), column("loading", "float")],
                    },
                    {
                        "name": "perils",
                        "rows": "many",
                        "inputs": [
                            column(
                                "peril",
                                options=["Fire", "Flood"],
                                index="values",
                                options_source={"file": "perils.csv", "column": "peril"},
                            ),
                            column("limit", "float"),
                        ],
                        "outputs": [column("peril_premium", "float")],
                    },
                    {
                        "name": "pricing",
                        "rows": "one",
                        "inputs": [column("discount", "float")],
                        "outputs": [column("charged", "float")],
                    },
                    {
                        "name": "bands",
                        "rows": "many",
                        "outputs": [
                            column("band_no", "int", index="numbered"),
                            column("band"),
                            column("rate", "float"),
                        ],
                    },
                ]
            },
            "pages": FORM.model_dump(by_alias=True)["pages"],
        }
    )
)


#: The cells typed: an empty equipment row between two items, so the second is item 3.
BLOCK_VALUES = {
    "quote_details": [{"insured": "Acme Plant"}],
    "equipment": [{"item": "Digger", "value": "10"}, {}, {"item": "Crane", "value": "30"}],
    "perils": [{"peril": "Fire", "limit": "100"}, {"peril": "Flood", "limit": "50"}],
    "pricing": [{"discount": "0.1"}],
}


def blocks_document(**tables: Any) -> dict[str, Any]:
    """The pricing's typed response for :data:`BLOCK_VALUES`, its rows in another order than
    the quote's: each input table's rows held to the quote's by key."""
    base: dict[str, Any] = {
        "equipment": [
            {"item_number": 3, "premium": 30.0, "loading": 1.5},
            {"item_number": 1, "premium": 10.0, "loading": None},
        ],
        "perils": [
            {"peril": "Flood", "peril_premium": 5.0},
            {"peril": "Fire", "peril_premium": 7.5},
        ],
        "pricing": {"charged": 42.0},
        "bands": [
            {"band_no": 1, "band": "B", "rate": 2.0},
            {"band_no": 2, "band": "A", "rate": 1.0},
        ],
    }
    return {**base, **tables}


@pytest.fixture
def blocks(store: Target) -> Iterator[QuoteBook]:
    store.make(BLOCKS)
    with open_book(
        store.url,
        BLOCKS,
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
        sign_in=store.sign_in,
    ) as opened:
        yield opened


def test_integer_params_indexes_reopen_without_losing_their_rows_values(store: Target) -> None:
    spec = BLOCKS.model_copy(deep=True)
    perils = next(table for table in spec.data_schema.tables if table.name == "perils")
    assert perils.index is not None
    perils.index.type = "int"
    perils.index.options = ["02", "01"]
    store.make(spec)
    with open_book(
        store.url,
        spec,
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
        sign_in=store.sign_in,
    ) as book:
        values = {"perils": [{"peril": "02", "limit": "200"}, {"peril": "01", "limit": "100"}]}
        book.create(operation=op(), actor=ANA, at=book.now(), reference="I-1", values=values)

        # Each row's index as the params file writes it, which the sheet's choices show.
        expected = [{"peril": "02", "limit": "200"}, {"peril": "01", "limit": "100"}]
        opened = book.read("I-1", 1)
        assert opened.values["perils"] == expected
        assert opened.dropped == []
        book.save(
            "I-1",
            1,
            operation=op(),
            version=opened.quote.version,
            actor=ANA,
            values=opened.values,
            priced=None,
            at=book.now(),
        )
        assert book.read("I-1", 1).values["perils"] == expected


def save_blocks(book: QuoteBook, document: dict[str, Any] | None) -> Any:
    quote = book.create(
        operation=op(), actor=ANA, at=book.now(), reference="E-1", values=BLOCK_VALUES
    ).quote
    return book.save(
        quote.reference,
        quote.option,
        operation=op(),
        version=quote.version,
        actor=ANA,
        priced=None if document is None else PricedOutputs(RELEASE, Priced(document)),
        values=BLOCK_VALUES,
        at=book.now(),
    ).quote


def test_a_priced_tables_outputs_are_written_on_its_input_rows_by_key(
    blocks: QuoteBook, store: Target
) -> None:
    save_blocks(blocks, blocks_document())

    # One SQL table a schema table, its inputs then its outputs: each input row holds its
    # own outputs, found by its key whatever order the pricing gave them in.
    assert sql(
        store,
        "SELECT item_number, item, value, premium, loading FROM equipment ORDER BY item_number",
    ) == [(1, "Digger", 10.0, 10.0, None), (3, "Crane", 30.0, 30.0, 1.5)]
    # The perils are keyed by their index of values, each peril's row its own.
    assert sql(store, "SELECT peril, peril_premium FROM perils ORDER BY peril") == [
        ("Fire", 7.5),
        ("Flood", 5.0),
    ]
    assert sql(store, "SELECT discount, charged FROM pricing") == [(0.1, 42.0)]
    # A table of outputs alone is kept by its index as the pricing gave its rows.
    assert sql(store, "SELECT band_no, band, rate FROM bands ORDER BY band_no") == [
        (1, "B", 2.0),
        (2, "A", 1.0),
    ]


def test_an_input_row_the_pricing_skipped_or_left_without_a_value_holds_no_outputs(
    blocks: QuoteBook, store: Target
) -> None:
    # Item 1 is answered nothing; Flood is answered a row holding no output value.
    save_blocks(
        blocks,
        blocks_document(
            equipment=[{"item_number": 3, "premium": 30.0, "loading": float("inf")}],
            perils=[
                {"peril": "Fire", "peril_premium": 7.5},
                {"peril": "Flood", "peril_premium": float("nan")},
            ],
        ),
    )

    # A value that is not finite is kept empty, as the response leaves it out.
    assert sql(
        store, "SELECT item_number, premium, loading FROM equipment ORDER BY item_number"
    ) == [
        (1, None, None),
        (3, 30.0, None),
    ]
    assert sql(store, "SELECT peril, peril_premium FROM perils ORDER BY peril") == [
        ("Fire", 7.5),
        ("Flood", None),
    ]
    # Reopened, a row holding no output value is answered nothing, as a row the pricing
    # omitted is.
    outputs = blocks.read("E-1", 1).outputs
    assert outputs is not None
    assert [row["item_number"] for row in outputs["equipment"]] == [3]
    assert [row["peril"] for row in outputs["perils"]] == ["Fire"]


def test_an_unpriced_save_of_a_table_of_both_blocks_holds_no_outputs(
    blocks: QuoteBook, store: Target
) -> None:
    save_blocks(blocks, None)

    assert sql(
        store, "SELECT item_number, item, premium, loading FROM equipment ORDER BY item_number"
    ) == [(1, "Digger", None, None), (3, "Crane", None, None)]
    assert sql(store, "SELECT discount, charged FROM pricing") == [(0.1, None)]
    assert sql(store, "SELECT * FROM bands") == []
    assert blocks.read("E-1", 1).outputs is None


def test_a_reopened_quote_answers_the_outputs_and_the_cells_it_was_saved_with(
    blocks: QuoteBook,
) -> None:
    save_blocks(blocks, blocks_document())

    opened = blocks.read("E-1", 1)

    # The cells as typed, the outputs never among them; the empty row in its place.
    assert opened.values["equipment"] == [
        {"item": "Digger", "value": "10"},
        {},
        {"item": "Crane", "value": "30"},
    ]
    assert opened.values["perils"] == [
        {"peril": "Fire", "limit": "100"},
        {"peril": "Flood", "limit": "50"},
    ]
    assert opened.values["pricing"] == [{"discount": "0.1"}]
    # The outputs as the pricing answered them: an input table's output side by its rows,
    # each with its key; a table of outputs alone in the pricing's order.
    identity = {"quote_reference": "E-1", "quote_option": 1}
    answered = finite_document(
        {
            "transaction_details": identity,
            "equipment": [
                {**identity, "item_number": 1, "premium": 10.0, "loading": None},
                {**identity, "item_number": 3, "premium": 30.0, "loading": 1.5},
            ],
            "perils": [
                {**identity, "peril": "Fire", "peril_premium": 7.5},
                {**identity, "peril": "Flood", "peril_premium": 5.0},
            ],
            "pricing": {**identity, "charged": 42.0},
            "bands": [
                {**identity, "band_no": 1, "band": "B", "rate": 2.0},
                {**identity, "band_no": 2, "band": "A", "rate": 1.0},
            ],
        }
    )
    assert opened.outputs == priced_tables(answered)


@pytest.mark.parametrize(
    "equipment",
    [
        pytest.param([{"item_number": 7, "premium": 1.0}], id="a key on no row"),
        pytest.param(
            [{"item_number": 1, "premium": 1.0}, {"item_number": 1, "premium": 2.0}],
            id="a key twice",
        ),
    ],
)
def test_a_pricing_that_does_not_fit_the_quotes_rows_is_not_saved(
    blocks: QuoteBook, store: Target, equipment: list[dict[str, Any]]
) -> None:
    with pytest.raises(QuoteValuesError, match="so the quote was not saved"):
        save_blocks(blocks, blocks_document(equipment=equipment))

    # The quote stands as it was made, unpriced.
    assert sql(store, "SELECT premium FROM equipment") == [(None,), (None,)]


# ── The activity and the people ─────────────────────────────────────────────


def test_a_quotes_activity_names_who_did_what_and_the_quotes_made_from_it(book: QuoteBook) -> None:
    quote = make(book)
    saved = save(book, quote)
    book.set_note("A-1", 1, actor=JO, note="Call the broker")
    book.create(
        operation=op(),
        actor=ANA,
        values=values(),
        at=book.now(),
        reference=None,
        source=Source("A-1", 1, "alternative"),
    )

    activity = book.activity("A-1", 1)

    assert [(entry.action, entry.actor) for entry in activity.entries] == [
        ("created", ANA),
        ("saved", ANA),
        ("noted", JO),
    ]
    assert [(related.label, related.relation) for related in activity.derived] == [
        ("A-1/2", "alternative")
    ]
    noted = book.get("A-1", 1)
    assert (noted.note, noted.note_by, noted.version) == ("Call the broker", JO, saved.version)
    # The people quotes are with, or were made, saved or changed by: a note's author alone
    # is none of them.
    assert book.people() == [ANA]


def test_a_note_written_again_as_it_stands_is_no_other_in_the_activity(book: QuoteBook) -> None:
    """As a page that never heard the answer asks again."""
    make(book)

    def noted(actor: str, note: str) -> list[str]:
        book.set_note("A-1", 1, actor=actor, note=note)
        entries = book.activity("A-1", 1).entries
        return [entry.actor for entry in entries if entry.action == "noted"]

    assert noted(JO, "Call the broker") == noted(JO, "Call the broker") == [JO]
    # Another's of the same words is theirs, and another of the same person's is another.
    assert noted(ANA, "Call the broker") == [JO, ANA]
    assert noted(ANA, "Called") == [JO, ANA, ANA]
    # Cleared, it is no one's, whoever clears it again.
    assert noted(JO, "") == noted(JO, "") == noted(ANA, "  ") == [JO, ANA, ANA, JO]


# ── The index's kinds ──────────────────────────────────────────────────────


#: Sites keyed by a typed Text index the underwriter names, each priced on its row; items
#: numbered by a Text index; and products, a table of outputs alone keyed by the product
#: the pricing gives.
KINDS = with_own_tables(
    FormSpec.model_validate(
        {
            "name": PROJECT,
            "schema": {
                "tables": [
                    {
                        "name": "sites",
                        "rows": "many",
                        "inputs": [column("site", index="typed"), column("value", "float")],
                        "outputs": [column("site_premium", "float")],
                    },
                    {
                        "name": "items",
                        "rows": "many",
                        "inputs": [column("item_no", index="numbered"), column("item")],
                    },
                    {
                        "name": "products",
                        "rows": "many",
                        "outputs": [
                            column("product", index="typed"),
                            column("product_premium", "float"),
                        ],
                    },
                ]
            },
            "pages": FORM.model_dump(by_alias=True)["pages"],
        }
    )
)


@pytest.fixture
def kinds(store: Target) -> Iterator[QuoteBook]:
    store.make(KINDS)
    with open_book(
        store.url,
        KINDS,
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
        sign_in=store.sign_in,
    ) as opened:
        yield opened


def test_a_typed_index_keys_its_rows_and_they_reopen_in_its_order(
    kinds: QuoteBook, store: Target
) -> None:
    typed = {
        "sites": [
            {"site": "York", "value": "3"},
            {"site": "Leeds"},
            {"site": "Bath", "value": "1"},
        ],
        "items": [{"item": "a"} for _ in range(10)],
    }
    quote = kinds.create(operation=op(), actor=ANA, at=kinds.now(), reference="T-1", values=typed)
    document = {
        "sites": [
            {"site": "Bath", "site_premium": 10.0},
            {"site": "York", "site_premium": 30.0},
            {"site": "Leeds", "site_premium": 20.0},
        ],
        "products": [
            {"product": "Fire", "product_premium": 5.0},
            {"product": "Flood", "product_premium": 6.0},
        ],
    }
    kinds.save(
        "T-1",
        1,
        operation=op(),
        version=quote.quote.version,
        actor=ANA,
        values=typed,
        priced=PricedOutputs(RELEASE, Priced(document)),
        at=kinds.now(),
    )

    # Stored by its value, a row holding its typed index alone among them, each with its
    # own outputs; a numbered Text index by each row's number as text; a table of outputs
    # alone by the product the pricing gave.
    assert sql(store, "SELECT site, value, site_premium FROM sites ORDER BY site") == [
        ("Bath", 1.0, 10.0),
        ("Leeds", None, 20.0),
        ("York", 3.0, 30.0),
    ]
    assert sql(store, "SELECT product, product_premium FROM products ORDER BY product") == [
        ("Fire", 5.0),
        ("Flood", 6.0),
    ]
    opened = kinds.read("T-1", 1)
    # Reopened, the typed rows in their index's order, nothing else keeping the order typed;
    # the numbered Text rows by number, "10" after "9".
    assert [row["site"] for row in opened.values["sites"]] == ["Bath", "Leeds", "York"]
    assert len(opened.values["items"]) == 10
    stored = sql(store, "SELECT item_no FROM items")
    assert sorted(value for (value,) in stored) == sorted(str(n) for n in range(1, 11))
    assert opened.outputs is not None
    assert [row["product"] for row in opened.outputs["products"]] == ["Fire", "Flood"]


@pytest.mark.parametrize(
    ("sites", "says"),
    [
        pytest.param(
            [{"site": "Leeds"}, {"value": "5"}], "sites's row 2 holds no site", id="blank"
        ),
        pytest.param(
            [{"site": "Leeds"}, {"site": "Leeds "}],
            "sites's rows 1 and 2 hold site \"Leeds\"; each row's site is its own",
            id="twice",
        ),
        pytest.param(
            [{"site": "x" * 256}],
            "sites's row 1 holds a site longer than 255 characters",
            id="too long",
        ),
    ],
)
def test_a_save_holding_a_typed_index_that_keys_no_row_of_its_own_is_refused(
    kinds: QuoteBook, store: Target, sites: list[dict[str, Any]], says: str
) -> None:
    with pytest.raises(QuoteValuesError, match=re.escape(says)) as refused:
        kinds.create(
            operation=op(), actor=ANA, at=kinds.now(), reference="T-2", values={"sites": sites}
        )

    assert {(cell.table, cell.column) for cell in refused.value.cells} == {("sites", "site")}
    assert sql(store, "SELECT site FROM sites") == []


def test_a_numbered_index_reopens_a_value_no_number_after_the_numbered_rows(
    kinds: QuoteBook, store: Target
) -> None:
    kinds.create(
        operation=op(),
        actor=ANA,
        at=kinds.now(),
        reference="T-3",
        values={"items": [{"item": "a"}, {"item": "b"}]},
    )
    # Rows a typed index saved before the index was numbered: "01" beside "1", and a name.
    store.run(
        *(
            "INSERT INTO items (quote_reference, quote_option, item_no, item) "
            f"VALUES ('T-3', 1, '{item_no}', '{item}')"
            for item_no, item in (("01", "zero-one"), ("Leeds", "named"))
        )
    )

    opened = kinds.read("T-3", 1).values["items"]

    # "1" keeps place 1 whichever was stored first; the others follow, none lost.
    assert [row.get("item") for row in opened] == ["a", "b", "zero-one", "named"]


def test_a_row_saved_before_its_index_was_numbered_is_known_by_the_line_it_is_on(
    store: Target,
) -> None:
    """What was priced of it is read under that, and a check that fails it says it, while the store
    keeps it under what was typed for it."""
    form = KINDS.model_copy(deep=True)
    sites = next(table for table in form.data_schema.tables if table.name == "sites")
    assert sites.index is not None
    sites.outputs[0].required = True
    store.make(form)

    def opened() -> QuoteBook:
        return open_book(
            store.url,
            form,
            environment=store.environment,
            haute_version=HAUTE,
            sign_in=store.sign_in,
        )

    typed = {"sites": [{"site": "Leeds"}, {"site": "2", "value": "3"}, {"site": "Bath"}]}
    premiums = {"Leeds": None, "2": 30.0, "Bath": 10.0}
    document = {
        "sites": [{"site": site, "site_premium": p} for site, p in premiums.items()],
        "transaction_details": {"full_term_premium": 60.0, "fee": 0.0},
    }
    with opened() as book:
        made = book.create(
            operation=op(), actor=ANA, at=book.now(), reference="T-4", values=typed
        ).quote
        book.save(
            "T-4",
            1,
            operation=op(),
            version=made.version,
            actor=ANA,
            values=typed,
            priced=PricedOutputs(RELEASE, Priced(document)),
            at=book.now(),
        )
    sites.index.index = "numbered"
    with opened() as book:
        read = book.read("T-4", 1)
        with pytest.raises(QuoteNotReadyError) as refused:
            book.finalise("T-4", 1, version=read.quote.version, actor=ANA, release=RELEASE)

    # "2" is on its line and the others follow, as they were stored.
    assert read.outputs is not None
    priced = [(row["site"], row["site_premium"]) for row in read.outputs["sites"]]
    assert priced == [("2", 30.0), ("3", 10.0)]
    assert refused.value.failing == ["sites row 4.site_premium needs a value"]
    assert {site for (site,) in sql(store, "SELECT site FROM sites")} == {*premiums}


@pytest.mark.parametrize("kind", ["int", "str"])
def test_switching_a_sparse_typed_index_to_numbered_refuses_gap_expansion(
    store: Target, kind: Literal["int", "str"]
) -> None:
    typed = KINDS.model_copy(deep=True)
    sites = next(t for t in typed.data_schema.tables if t.name == "sites")
    assert sites.index is not None
    sites.index.type = kind
    store.make(typed)
    with open_book(
        store.url, typed, environment=store.environment, haute_version=HAUTE, sign_in=store.sign_in
    ) as book:
        book.create(
            operation=op(),
            actor=ANA,
            at=book.now(),
            reference="SPARSE",
            values={"sites": [{"site": "100000", "value": "12"}]},
        )
    before = store.read("SELECT site, value FROM sites")
    sites.index.index = "numbered"
    with open_book(
        store.url, typed, environment=store.environment, haute_version=HAUTE, sign_in=store.sign_in
    ) as book:
        with pytest.raises(QuoteStoreError, match=r"sites.site.*99,999.*10,000.*Typed"):
            book.read("SPARSE", 1)
    assert store.read("SELECT site, value FROM sites") == before


def test_numbered_grid_gap_limit_is_checked_on_save_and_does_not_limit_populated_rows(
    kinds: QuoteBook,
) -> None:
    gap_rows = [{} for _ in range(10000)] + [{"item": "last"}]
    quote = kinds.create(
        operation=op(), actor=ANA, at=kinds.now(), reference="GAPS", values={"items": gap_rows}
    )
    assert kinds.read("GAPS", 1).values["items"] == gap_rows
    with pytest.raises(QuoteStoreError, match=r"items.item_no.*10,001.*10,000"):
        kinds.save(
            "GAPS",
            1,
            operation=op(),
            version=quote.quote.version,
            actor=ANA,
            values={"items": [{}, *gap_rows]},
            priced=None,
            at=kinds.now(),
        )
    assert kinds.read("GAPS", 1).values["items"] == gap_rows
    dense = [{"item": "held"} for _ in range(10002)]
    kinds.save(
        "GAPS",
        1,
        operation=op(),
        version=quote.quote.version,
        actor=ANA,
        values={"items": dense},
        priced=None,
        at=kinds.now(),
    )
    assert kinds.read("GAPS", 1).values["items"] == dense


@pytest.mark.parametrize("value", ["x" * 255, "\U00020000" * 183])
def test_text_index_portable_length_boundary_saves_and_reopens(
    kinds: QuoteBook, value: str
) -> None:
    kinds.create(
        operation=op(),
        actor=ANA,
        at=kinds.now(),
        reference="\U00020000" * 40,
        values={"sites": [{"site": value}]},
    )
    assert kinds.read("\U00020000" * 40, 1).values["sites"] == [{"site": value}]


def test_a_text_index_exceeding_the_utf16_budget_is_refused_without_writes(
    kinds: QuoteBook, store: Target
) -> None:
    with pytest.raises(QuoteValuesError, match="longer than 366 UTF-16 code units"):
        kinds.create(
            operation=op(),
            actor=ANA,
            at=kinds.now(),
            reference="WIDE",
            values={"sites": [{"site": "\U00020000" * 184}]},
        )
    assert store.read("SELECT site FROM sites") == []


def test_an_export_is_recorded_only_on_the_final_quote_it_was_read_as(book: QuoteBook) -> None:
    """WB-11: an export moves no version and is refused, nothing recorded, on a draft or a
    quote changed since it was read for the export."""
    draft = save(book, make(book))
    with pytest.raises(QuoteNotReadyError, match="Mark A-1/1 final before exporting it"):
        book.record_export("A-1", 1, version=draft.version, actor=JO, release=RELEASE)
    final = book.finalise("A-1", 1, version=draft.version, actor=ANA, release=RELEASE)
    with pytest.raises(StaleQuoteError, match="has changed since you opened it"):
        book.record_export("A-1", 1, version=draft.version, actor=JO, release=RELEASE)

    book.record_export("A-1", 1, version=final.version, actor=JO, release=RELEASE)

    entries = book.activity("A-1", 1).entries
    assert [entry.action for entry in entries].count("exported") == 1
    exported = next(entry for entry in entries if entry.action == "exported")
    assert (exported.actor, exported.version, exported.priced_release) == (
        JO,
        final.version,
        RELEASE,
    )
    assert book.get("A-1", 1).version == final.version


def test_validation_passed_never_decides_what_the_checks_that_set_it_read(store: Target) -> None:
    # Trade, required, waits on validation_passed ticked. Were the condition to hold, a save
    # would hide Trade on the answer before it (false), write true, and Mark final would
    # then show Trade and refuse a quote the store says passes.
    form = RULED.model_dump(mode="json", by_alias=True)
    widgets = form["pages"][0]["sections"][0]["widgets"]
    widgets[0]["fields"].append({"table": "quote_details", "column": "validation_passed"})
    widgets[1]["show_when"] = {
        "conditions": [{"table": "quote_details", "column": "validation_passed", "op": "ticked"}]
    }
    circular = FormSpec.model_validate(form)
    store.make(circular)
    with open_book(
        store.url,
        circular,
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
        sign_in=store.sign_in,
    ) as book:
        quote = ruled_quote(book, True, region="south", age="40")
        assert quote.details["validation_passed"] is True

        final = book.finalise("A-1", 1, version=quote.version, actor=ANA, release=RELEASE)

        assert final.stage == "final"
        # A save over the answer true reads the same checks as the save over false did.
        draft = book.reopen("A-1", 1, version=final.version, actor=ANA, reason="Checked again")
        again = save(
            book,
            draft,
            values=ruled_values(region="south", age="40"),
            document=ruled_document(True),
        )
        assert again.details["validation_passed"] is True


@contextmanager
def sql_statements(book: QuoteBook) -> Iterator[list[str]]:
    queries: list[str] = []

    def observed(*args: Any) -> None:
        queries.append(args[2])

    event.listen(book._engine, "before_cursor_execute", observed)
    try:
        yield queries
    finally:
        event.remove(book._engine, "before_cursor_execute", observed)


def test_policy_batches_failing_options_without_changing_the_counts(book: QuoteBook) -> None:
    def read_counts() -> tuple[dict[int, int], int]:
        with sql_statements(book) as queries:
            failures = book.policy("A-1").failing
        return failures, len(queries)

    make(book, values=policy_values())
    first, count = read_counts()
    assert first[1] > 0
    incomplete = policy_values()
    incomplete["policy"][0].pop("region")
    for _ in range(3):
        extra = make(book, None, source=Source("A-1", 1, "alternative"), values=incomplete)
        save(book, extra, values=incomplete)
    assert read_counts() == ({**first, 2: 1, 3: 1, 4: 1}, count)
