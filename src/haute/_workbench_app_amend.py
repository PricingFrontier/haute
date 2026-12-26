"""What the underwriter app warns of before an amendment (specs/workbench, Amend).

An amendment keeps the price the quote has, so the quote is priced twice on the running
release, as it is stored and as it would be amended, and neither price is kept.
:func:`price_warnings` says where the two differ, and :func:`final_refusal` which of that a
final quote is not left with. Confirming does not price again, so
:class:`Confirmations` signs what was warned of for the page to send back: nothing is written, or
remembered as warned of, but what was priced.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from haute._json_safe import to_json_safe
from haute._workbench_checks import Check, CheckKind, check_text
from haute._workbench_form import FormSpec, SchemaColumn, SchemaTable, TransactionType
from haute._workbench_transaction import CHARGE_NAMES, TRANSACTION_NAME
from haute.deploy._validators import response_changes

#: The rows a warning of a many-row table's column shows, the first of them; it counts the rest.
WARNED_ROWS = 20

#: A priced table's rows by their index as text, a one-row table's one row under None.
_ByRow = dict[str | None, Mapping[str, Any]]


def unpriced(which: str, problem: str) -> dict[str, Any]:
    """The warning that the quote as it is *which*, ``stored`` or ``amended``, has no price, for
    *problem*."""
    return {"kind": "unpriced", "which": which, "problem": problem}


def price_warnings(
    form: FormSpec,
    kind: TransactionType,
    stored: Mapping[str, Any],
    amended: Mapping[str, Any],
    tolerance: float,
) -> list[dict[str, Any]]:
    """Where the document priced as a quote, an entry of *kind*, is *amended* differs from the
    one priced as it is *stored*, in the form's order: what the pipeline fills of the premium and
    the fee of ``transaction_details`` on such an entry, when it moves by more than *tolerance*;
    and a validation that every row passes as stored, by each row that fails it as amended. No
    other output is compared: a price is what the policy is charged, not what it is made of."""
    warnings: list[dict[str, Any]] = []
    for table in form.data_schema.tables:
        if not table.has_outputs:
            continue
        before, after = _by_row(table, stored), _by_row(table, amended)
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
                                "amended": to_json_safe(after.get(row, {}).get(column.name)),
                            }
                            for row in differing[:WARNED_ROWS]
                        ],
                        "more": max(0, len(differing) - WARNED_ROWS),
                    }
                )
    return warnings


def final_refusal(form: FormSpec, label: str, warnings: Sequence[Mapping[str, Any]]) -> str | None:
    """Why the final quote *label* takes no amendment with these *warnings*: marking it final
    would refuse what they say, a validation failed or no premium at all, or it has no price to
    tell by. None where it stays fit to bind, as nothing checks it again before it is bound."""
    failing = []
    for warning in warnings:
        if warning["kind"] == "unpriced":
            return f"{label} could not be priced to check these changes: {warning['problem']}"
        validation = warning["kind"] == "validation"
        # An amount that moves is confirmed with a reason, and the one stored kept.
        if not validation and all(each["amended"] is not None for each in warning["rows"]):
            continue
        kind: CheckKind = "validation" if validation else "required"
        rows = tuple(each["row"] for each in warning["rows"] if each["row"] is not None)
        more = f" (and {warning['more']} more)" if warning["more"] else ""
        check = Check(kind, warning["table"], warning["column"], False, rows)
        failing.append(check_text(form, check) + more)
    if not failing:
        return None
    return (
        f"{label} is final, and with these changes would not pass: {'; '.join(failing)}. "
        "Reopen it to make them."
    )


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
    """What a page sends back to confirm an amendment it was warned of, made under a *secret* of
    the running app's own, so an app started since knows none."""

    secret: bytes = field(default_factory=lambda: secrets.token_bytes(32))

    def of(self, amendment: list[Any], warnings: list[dict[str, Any]]) -> str:
        """The text that says *amendment* was priced and warned of *warnings*."""
        text = json.dumps(warnings)
        return f"{self._signed(amendment, text)}.{text}"

    def warnings(self, amendment: list[Any], confirmed: str) -> list[dict[str, Any]] | None:
        """The warnings of *amendment* that *confirmed*, sent back, was made of; None when it
        was made of another, or by another app."""
        signature, _, text = confirmed.partition(".")
        if not hmac.compare_digest(signature.encode(), self._signed(amendment, text).encode()):
            return None
        warnings: list[dict[str, Any]] = json.loads(text)
        return warnings

    def _signed(self, amendment: list[Any], text: str) -> str:
        of = json.dumps([amendment, text], sort_keys=True)
        return hmac.new(self.secret, of.encode(), hashlib.sha256).hexdigest()
