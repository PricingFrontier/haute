"""What the underwriter app warns of before an endorsement (specs/workbench, Endorse).

An endorsement keeps the price that was agreed, so the quote is priced twice on the running
release, as it is stored and as it would be endorsed, and neither price is kept.
:func:`price_warnings` says where the two differ. Confirming does not price again, so
:class:`Confirmations` signs what was warned of for the page to send back: nothing is written, or
remembered as warned of, but what was priced.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from haute._json_safe import to_json_safe
from haute._workbench_form import FormSpec, SchemaColumn, SchemaTable, TransactionType
from haute._workbench_transaction import CHARGE_NAMES, TRANSACTION_NAME
from haute.deploy._validators import response_changes

#: The rows a warning of a many-row table's column shows, the first of them; it counts the rest.
WARNED_ROWS = 20

#: A priced table's rows by their index as text, a one-row table's one row under None.
_ByRow = dict[str | None, Mapping[str, Any]]


def unpriced(which: str, problem: str) -> dict[str, Any]:
    """The warning that the quote as it is *which*, ``stored`` or ``endorsed``, has no price, for
    *problem*."""
    return {"kind": "unpriced", "which": which, "problem": problem}


def price_warnings(
    form: FormSpec,
    kind: TransactionType,
    stored: Mapping[str, Any],
    endorsed: Mapping[str, Any],
    tolerance: float,
) -> list[dict[str, Any]]:
    """Where the document priced as a quote, an entry of *kind*, is *endorsed* differs from the
    one priced as it is *stored*, in the form's order: what the pipeline fills of the premium and
    the fee of ``transaction_details`` on such an entry, when it moves by more than *tolerance*;
    and a validation that every row passes as stored, by each row that fails it as endorsed. No
    other output is compared: a price is what the policy is charged, not what it is made of."""
    warnings: list[dict[str, Any]] = []
    for table in form.data_schema.tables:
        if not table.has_outputs:
            continue
        before, after = _by_row(table, stored), _by_row(table, endorsed)
        for column in (*table.priced_outputs, *table.priced_inputs(kind)):
            if column.validation:
                differing = _failing(column, before, after)
            elif table.name == TRANSACTION_NAME and column.name in CHARGE_NAMES:
                differing = _moved(column, before, after, tolerance)
            else:
                continue
            if differing:
                warnings.append(
                    {
                        "kind": "validation" if column.validation else "output",
                        "table": table.name,
                        "column": column.name,
                        "rows": [
                            {
                                "row": row,
                                "stored": to_json_safe(before.get(row, {}).get(column.name)),
                                "endorsed": to_json_safe(after.get(row, {}).get(column.name)),
                            }
                            for row in differing[:WARNED_ROWS]
                        ],
                        "more": max(0, len(differing) - WARNED_ROWS),
                    }
                )
    return warnings


def _by_row(table: SchemaTable, document: Mapping[str, Any]) -> _ByRow:
    part = document.get(table.name)
    if table.index is None:
        return {None: part if isinstance(part, Mapping) else {}}
    name = table.index.name
    return {str(row.get(name)): row for row in (part if isinstance(part, list) else [])}


def _moved(
    column: SchemaColumn, before: _ByRow, after: _ByRow, tolerance: float
) -> list[str | None]:
    def value(rows: _ByRow, row: str | None) -> dict[str, Any]:
        return {"value": rows.get(row, {}).get(column.name)}

    return [
        row
        for row in dict.fromkeys([*before, *after])
        if response_changes(value(after, row), value(before, row), tolerance)
    ]


def _failing(column: SchemaColumn, before: _ByRow, after: _ByRow) -> list[str | None]:
    def fails(rows: _ByRow) -> list[str | None]:
        return [row for row, cells in rows.items() if cells.get(column.name) is not True]

    return [] if fails(before) else fails(after)


@dataclass(frozen=True)
class Confirmations:
    """What a page sends back to confirm an endorsement it was warned of, made under a *secret* of
    the running app's own, so an app started since knows none."""

    secret: bytes = field(default_factory=lambda: secrets.token_bytes(32))

    def of(self, endorsement: list[Any], warnings: list[dict[str, Any]]) -> str:
        """The text that says *endorsement* was priced and warned of *warnings*."""
        text = json.dumps(warnings)
        return f"{self._signed(endorsement, text)}.{text}"

    def warnings(self, endorsement: list[Any], confirmed: str) -> list[dict[str, Any]] | None:
        """The warnings of *endorsement* that *confirmed*, sent back, was made of; None when it
        was made of another, or by another app."""
        signature, _, text = confirmed.partition(".")
        if not hmac.compare_digest(signature.encode(), self._signed(endorsement, text).encode()):
            return None
        warnings: list[dict[str, Any]] = json.loads(text)
        return warnings

    def _signed(self, endorsement: list[Any], text: str) -> str:
        of = json.dumps([endorsement, text], sort_keys=True)
        return hmac.new(self.secret, of.encode(), hashlib.sha256).hexdigest()
