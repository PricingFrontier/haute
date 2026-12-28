"""An entry of the quotes as every form's ``transaction_details`` holds it: what it is, and what
it charges (specs/workbench).

Haute's own one-row table, second in every form after ``quote_details``. The columns saying what
the entry is lead it (:data:`ENTRY_COLUMNS`), each what Haute makes it but for what a project may
set on ``quote_details``' too. Then the eight that hold what it charges (:data:`CHARGE_NAMES`),
the same in every project: the policy's premium for the full term and the entry's fee, what the
underwriter types over the premium, why, and whether a cancellation refunds the fees; and, worked
out by Haute, the premium and the fee it charges and their total. The fee is an input the
pipeline fills on a new quote or a renewal alone, as each kind of entry has a fee of its own.
Haute's columns are made as a form loads (:func:`raw_transaction`), and a project's file holds
only what it sets on them. The columns a project adds follow Haute's, and are any other table's:
nothing here charges one.

This module knows a table's columns as data and by name, so the form's own models can read it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, get_args

#: What an entry of the quotes is: an option of its own, or a mid-term adjustment or a
#: cancellation of one.
TransactionType = Literal["quote", "mta", "cancellation"]
TRANSACTION_TYPES: tuple[TransactionType, ...] = get_args(TransactionType)

#: Haute's table of what each entry is and what it charges, by its name, which identifies it.
TRANSACTION_NAME = "transaction_details"

#: Which day's rates an MTA is priced at, as ``rates_basis`` says it: its policy's inception's,
#: or its own effective date's.
RatesBasis = Literal["Inception", "Effective date"]
RATES_BASES: tuple[RatesBasis, ...] = get_args(RatesBasis)
INCEPTION_RATES, EFFECTIVE_RATES = RATES_BASES
#: The rates an MTA is made at unless others are given. The view holds the same.
STARTING_RATES: RatesBasis = EFFECTIVE_RATES

_ColumnType = Literal["str", "date", "bool", "float"]
#: The columns of ``transaction_details`` that say what an entry is, which lead it: each one's
#: name and type. They are inputs, and each reaches the pipeline.
ENTRY_COLUMNS: tuple[tuple[str, _ColumnType], ...] = (
    ("transaction_type", "str"),
    ("effective_date", "date"),
    ("rates_basis", "str"),
    ("rating_date", "date"),
    ("cancelled_from_inception", "bool"),
    ("cancellation_reason", "str"),
)
ENTRY_NAMES: tuple[str, ...] = tuple(name for name, _ in ENTRY_COLUMNS)
#: The allowed values Haute gives its own columns, which no project sets and none of its files
#: holds.
ENTRY_OPTIONS: Mapping[str, tuple[str, ...]] = {"rates_basis": RATES_BASES}

#: The premium of the policy an entry holds, for the full term: Haute's one output. How its
#: numbers show, their decimal places among it, is how every amount of the table's does.
FULL_TERM_PREMIUM = "full_term_premium"
#: What heads it until the project labels it.
FULL_TERM_PREMIUM_LABEL = "Full-term premium"
FEE = "fee"
PREMIUM_OVERRIDE = "premium_override"
OVERRIDE_REASON = "override_reason"
REFUND_FEES = "refund_fees"
PREMIUM_CHARGED = "premium_charged"
FEE_CHARGED = "fee_charged"
TOTAL_CHARGED = "total_charged"
#: The inputs among the columns that hold what an entry charges, in Haute's order: each one's
#: name and type.
_CHARGE_INPUTS: tuple[tuple[str, _ColumnType], ...] = (
    (FEE, "float"),
    (PREMIUM_OVERRIDE, "float"),
    (OVERRIDE_REASON, "str"),
    (REFUND_FEES, "bool"),
    (PREMIUM_CHARGED, "float"),
    (FEE_CHARGED, "float"),
    (TOTAL_CHARGED, "float"),
)
#: The columns that hold what an entry charges, and the entries an underwriter types each on:
#: none for one the pipeline or Haute fills. A request holds those typed alone, which are Haute's
#: to read and never the pipeline's. The view holds the same (``CHARGE_TYPED_ON`` in
#: ``frontend/src/utils/transactionDetails.ts``).
CHARGE_TYPED_ON: Mapping[str, frozenset[TransactionType]] = {
    FULL_TERM_PREMIUM: frozenset(),
    FEE: frozenset({"mta", "cancellation"}),
    PREMIUM_OVERRIDE: frozenset({"mta", "cancellation"}),
    OVERRIDE_REASON: frozenset({"mta", "cancellation"}),
    REFUND_FEES: frozenset({"cancellation"}),
    PREMIUM_CHARGED: frozenset(),
    FEE_CHARGED: frozenset(),
    TOTAL_CHARGED: frozenset(),
}
CHARGE_NAMES: tuple[str, ...] = tuple(CHARGE_TYPED_ON)
#: Those Haute works out.
WORKED_OUT: frozenset[str] = frozenset({PREMIUM_CHARGED, FEE_CHARGED, TOTAL_CHARGED})
#: The amounts of money among them.
MONEY: frozenset[str] = frozenset(
    {FULL_TERM_PREMIUM, *(name for name, kind in _CHARGE_INPUTS if kind == "float")}
)
#: Haute's inputs of the table, in their order, and every column of its own there.
HAUTE_INPUTS: tuple[tuple[str, _ColumnType], ...] = (*ENTRY_COLUMNS, *_CHARGE_INPUTS)
HAUTE_NAMES: tuple[str, ...] = (*ENTRY_NAMES, *CHARGE_NAMES)

#: The decimal places every amount is rounded to until the project gives the premium others.
AMOUNT_DECIMALS = 2
#: How numbers show, which the project sets on :data:`FULL_TERM_PREMIUM` for every amount.
SHOWN_AS = ("number_format", "decimal_places", "use_grouping")


def priced_on(kind: TransactionType) -> frozenset[str]:
    """The columns of what an entry charges that the pipeline fills on one of *kind*, each of
    which it must give a value: the premium but on a cancellation, which no pipeline runs on, and
    the fee on a new quote or a renewal."""
    if kind == "cancellation":
        return frozenset()
    return frozenset({FULL_TERM_PREMIUM, FEE} if kind == "quote" else {FULL_TERM_PREMIUM})


def unread_on(kind: TransactionType) -> frozenset[str]:
    """What a pipeline's answer holds of ``transaction_details`` that is not read on an entry of
    *kind*, as the underwriter types it there: the fee but on a new quote or a renewal. So a
    pipeline that takes no notice of what the entry is never charges a new quote's fee again."""
    return frozenset({FEE}) - priced_on(kind)


def raw_transaction(table: Mapping[str, Any] | None, reference: str) -> dict[str, Any] | None:
    """The form's ``transaction_details`` as data, made from *table*, what a form or a project's
    file holds of it, None for one from before the table: Haute's columns first in each block, in
    their order, with what *table* gives each, and the project's own after them as they are. Every
    amount shows as the premium does (:data:`SHOWN_AS`). None when *table* is too misshapen to
    read. The quote's identity, which leads the inputs as *reference* and the option once the form
    has given it, is the form's to give and is not here."""
    blocks: dict[str, list[Mapping[str, Any]]] = {}
    for name in ("inputs", "outputs"):
        block = [] if table is None else table.get(name, [])
        if not isinstance(block, list) or not all(isinstance(each, Mapping) for each in block):
            return None
        led = [each.get("name") for each in block[:2]] == [reference, "quote_option"]
        blocks[name] = block[2:] if led else block
    premium: dict[str, Any] = {
        "type": "float",
        **_given(blocks["outputs"], FULL_TERM_PREMIUM),
        "name": FULL_TERM_PREMIUM,
    }
    premium["label"] = premium.get("label") or FULL_TERM_PREMIUM_LABEL
    if premium.get("decimal_places") is None:
        premium["decimal_places"] = AMOUNT_DECIMALS
    shown = {key: premium[key] for key in SHOWN_AS if key in premium}
    inputs = [
        {
            "type": kind,
            **({"options": [*ENTRY_OPTIONS[name]]} if name in ENTRY_OPTIONS else {}),
            **_given(blocks["inputs"], name),
            "name": name,
            **(shown if name in MONEY else {}),
        }
        for name, kind in HAUTE_INPUTS
    ]
    held = {name for name, _ in HAUTE_INPUTS}
    return {
        "name": TRANSACTION_NAME,
        "rows": "one" if table is None else table.get("rows", "one"),
        "inputs": [*inputs, *(each for each in blocks["inputs"] if each.get("name") not in held)],
        "outputs": [
            premium,
            *(each for each in blocks["outputs"] if each.get("name") != FULL_TERM_PREMIUM),
        ],
    }


def _given(block: list[Mapping[str, Any]], name: str) -> Mapping[str, Any]:
    """The column *name* as *block* holds it; nothing where it does not."""
    return next((each for each in block if each.get("name") == name), {})
