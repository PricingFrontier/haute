"""An entry of the quotes as every form's ``transaction_details`` holds it: what it is, and what
it charges (specs/workbench).

Haute's own one-row table, second in every form after ``quote_details``. The columns saying what
the entry is lead it (:data:`ENTRY_COLUMNS`), each what Haute makes it but for what a project may
set on ``quote_details``' too. Then a *field* for each amount, and the columns Haute makes beside
them. Two fields are Haute's, the premium and the fee, and a project adds its own, each saying
how it is charged (:class:`Charge`): an output, which the pipeline prices, or an input, which the
underwriter types. The fee is an input the pipeline fills on a new quote or a renewal alone
(:data:`PRICED_INPUTS`), as each kind of entry has a fee of its own. For each field
Haute makes ``<field>_override``, typed over what it worked out, and ``<field>_charged``, what
this entry charges; and once in the table ``refund_fees``, ``override_reason`` and
``total_charged``. They are made as a form loads (:func:`raw_amounts`) and written in no file of
the project's.

This module knows a table's columns as data and by name, so the form's own models can read it;
who types which column on which entry is ``haute._workbench_form.typed_on``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: What an entry of the quotes is: an option of its own, or a mid-term adjustment or a
#: cancellation of one.
TransactionType = Literal["new", "mta", "cancellation"]
TRANSACTION_TYPES: tuple[TransactionType, ...] = get_args(TransactionType)

#: Haute's table of what each entry is and what it charges, by its name, which identifies it.
TRANSACTION_NAME = "transaction_details"

#: Which day's rates an MTA is priced at, as ``rates_basis`` says it: its policy's inception's,
#: or its own effective date's.
RatesBasis = Literal["Inception", "Effective date"]
RATES_BASES: tuple[RatesBasis, ...] = get_args(RatesBasis)
INCEPTION_RATES, EFFECTIVE_RATES = RATES_BASES
#: The columns of ``transaction_details`` that say what an entry is, which lead it: each one's
#: name and type. They are inputs, and each reaches the pipeline.
ENTRY_COLUMNS: tuple[tuple[str, Literal["str", "date", "bool"]], ...] = (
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

#: What ends the name of the column typed over what a field charges, and of what it charges.
OVERRIDE = "_override"
CHARGED = "_charged"
#: The columns Haute makes once in the table: whether a cancellation refunds the fees, why
#: anything was typed over, and the sum of what the fields in the total charge.
REFUND_FEES = "refund_fees"
OVERRIDE_REASON = "override_reason"
TOTAL_CHARGED = f"total{CHARGED}"
#: The decimal places every amount is rounded to until the project gives the premium others.
AMOUNT_DECIMALS = 2

#: How a field's column is filled: by the underwriter, by the pipeline, or by Haute.
AmountKind = Literal["typed", "priced", "worked_out"]


class Charge(BaseModel):
    """How a field of ``transaction_details`` is charged."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: ``term``, over the term: changed and refunded for the days left. ``once``: charged
    #: whole, and kept or refunded whole.
    charged: Literal["term", "once"]
    #: The entries a ``once`` field is charged on, in the order of :data:`TRANSACTION_TYPES`;
    #: none for a ``term`` one, which is charged on every entry.
    on: list[TransactionType] = Field(default_factory=list)
    #: Whether it is part of what the customer pays: false for an amount already inside
    #: another, as a commission is inside the premium.
    in_total: bool = True

    @field_validator("on")
    @classmethod
    def _in_order(cls, on: list[TransactionType]) -> list[TransactionType]:
        return [kind for kind in TRANSACTION_TYPES if kind in on]

    @property
    def refundable(self) -> bool:
        """Whether an entry a cancellation can follow charges it, so there is any of it to refund:
        true of all but a field charged on cancellations alone."""
        return self.charged == "term" or any(kind != "cancellation" for kind in self.on)

    @property
    def default_on_each(self) -> bool:
        """Whether an underwriter types it on MTAs and on cancellations alike, so it holds a
        default for each."""
        return {"mta", "cancellation"} <= {*self.on}

    def on_entry(self, kind: TransactionType) -> bool:
        """Whether an entry of *kind* charges it an amount of its own. A cancellation refunds a
        ``term`` field, which is no amount of its own."""
        return kind != "cancellation" if self.charged == "term" else kind in self.on


#: What a project's ``once`` field can be charged on: new quotes, renewals among them, MTAs or
#: both; or, for one the underwriter types alone, cancellations, as no pipeline runs on one.
ONCE_ON: tuple[tuple[TransactionType, ...], ...] = (
    ("new",),
    ("mta",),
    ("new", "mta"),
    ("cancellation",),
)


@dataclass(frozen=True, slots=True)
class StandardField:
    """A field every form's table holds, whose settings are Haute's."""

    name: str
    output: bool
    charge: Charge
    #: What heads it until the project labels it; empty for its name.
    label: str = ""
    #: What the columns Haute makes for it are named by; empty for its name.
    stem: str = ""
    #: The entries the pipeline fills it on, for an input that the underwriter types on the rest.
    priced_on: tuple[TransactionType, ...] = ()


STANDARD_FIELDS: tuple[StandardField, ...] = (
    # What an entry charges of the premium is no full-term one: ``premium_charged``.
    StandardField(
        "full_term_premium",
        True,
        Charge(charged="term"),
        label="Full-term premium",
        stem="premium",
    ),
    StandardField(
        "fee",
        False,
        Charge(charged="once", on=["new", "mta", "cancellation"]),
        priced_on=("new",),
    ),
)
#: The field whose decimal places are the table's.
PREMIUM = STANDARD_FIELDS[0].name
_STANDARD: Mapping[str, StandardField] = {field.name: field for field in STANDARD_FIELDS}
_STEMS: Mapping[str, str] = {field.name: field.stem for field in STANDARD_FIELDS if field.stem}
#: The inputs a pipeline fills all the same, and on which entries. Its answer holds them beside
#: the outputs, and what it gives one on any other entry is dropped (:func:`unread_on`), so a
#: pipeline that takes no notice of what the entry is never charges a new quote's fee again.
PRICED_INPUTS: Mapping[str, tuple[TransactionType, ...]] = {
    field.name: field.priced_on for field in STANDARD_FIELDS if field.priced_on
}

#: What a made column takes from its field: how its numbers show.
_SHOWN_AS = ("number_format", "use_grouping")
#: What a project sets on any field, whichever block it is in; an input takes
#: :data:`FIELD_TYPED` too. Its decimal places are the table's, set on :data:`PREMIUM` alone.
FIELD_ANY = ("label", "group", "help", *_SHOWN_AS)
FIELD_TYPED = ("placeholder", "required", "min", "max", "default_value", "cancellation_default")


def stem_of(name: str) -> str:
    """What the columns made for the field *name* are named by: its own name, but for the
    full-term premium, whose are ``premium_override`` and ``premium_charged``."""
    return _STEMS.get(name, name)


def override_of(name: str) -> str:
    """The column typed over what the field *name* charges."""
    return f"{stem_of(name)}{OVERRIDE}"


def charged_of(name: str) -> str:
    """The column holding what the field *name* charges."""
    return f"{stem_of(name)}{CHARGED}"


@dataclass(frozen=True, slots=True)
class MadeColumn:
    """A column Haute makes in the table, and the field it is made for; None for one it makes
    once in the table."""

    name: str
    type: Literal["float", "bool", "str"]
    field: str | None


def made_columns(fields: Iterable[str]) -> list[MadeColumn]:
    """The columns Haute makes for a table of *fields*, in their order."""
    made: list[MadeColumn] = []
    for name in fields:
        made += [
            MadeColumn(override_of(name), "float", name),
            MadeColumn(charged_of(name), "float", name),
        ]
    return [
        *made,
        MadeColumn(REFUND_FEES, "bool", None),
        MadeColumn(OVERRIDE_REASON, "str", None),
        MadeColumn(TOTAL_CHARGED, "float", None),
    ]


#: Every column of Haute's own in the table, whatever a project adds to it.
HAUTE_NAMES: frozenset[str] = frozenset(
    {*ENTRY_NAMES, *_STANDARD, *(column.name for column in made_columns(_STANDARD))}
)


def priced_on(name: str, charge: Charge, *, output: bool) -> frozenset[TransactionType]:
    """The entries the pipeline fills the field *name* on, charged as *charge* says: an *output*,
    each it is charged on; an input, those of :data:`PRICED_INPUTS`."""
    return frozenset(
        kind
        for kind in TRANSACTION_TYPES
        if charge.on_entry(kind) and (output or kind in PRICED_INPUTS.get(name, ()))
    )


def unread_on(kind: TransactionType) -> frozenset[str]:
    """The inputs a pipeline's answer holds that it does not fill on an entry of *kind*: what the
    answer gives them there is dropped, as the underwriter types them."""
    return frozenset(name for name, on in PRICED_INPUTS.items() if kind not in on)


def amount_kind(name: str, fields: Mapping[str, bool]) -> AmountKind | None:
    """How the column *name* of a table of *fields*, each saying whether it is an output, is
    filled; None for the quote's identity, and any other column that is none of the table's."""
    if name in fields:
        return "priced" if fields[name] else "typed"
    if name in (REFUND_FEES, OVERRIDE_REASON):
        return "typed"
    if name == TOTAL_CHARGED:
        return "worked_out"
    if any(name == override_of(field) for field in fields):
        return "typed"
    if any(name == charged_of(field) for field in fields):
        return "worked_out"
    return None


def amount_typed_on(name: str, fields: Mapping[str, Charge]) -> frozenset[TransactionType]:
    """The entries an underwriter types the column *name* on, in a table whose typed fields are
    *fields*, each with how it is charged; none for a column the pipeline or Haute fills. A
    field typed on an MTA has its own box there, and one charged on cancellations alone is no
    charge of an MTA's, so the override of either is typed on a cancellation alone."""
    if name in fields:
        return frozenset(fields[name].on) - priced_on(name, fields[name], output=False)
    if name == REFUND_FEES:
        return frozenset({"cancellation"})
    if name == OVERRIDE_REASON:
        return frozenset({"mta", "cancellation"})
    if not name.endswith(OVERRIDE):
        return frozenset()
    own = next((charge for field, charge in fields.items() if name == override_of(field)), None)
    if own is not None and {"mta", "cancellation"} & {*own.on}:
        return frozenset({"cancellation"})
    return frozenset({"mta", "cancellation"})


def field_name_problem(
    name: str, fields: Iterable[str], identity: Iterable[str], longest: int
) -> str | None:
    """Why a field cannot be named *name* beside the table's other *fields* and the quote's
    *identity*, its reference and its option; None when it can. A name is refused when it, or a
    column made from it, is one the table has, whatever its case, and when the longest of those
    would pass *longest*, the characters a database keeps."""
    held = [*fields]
    taken = {
        column.casefold(): column
        for column in (
            *identity,
            *ENTRY_NAMES,
            *held,
            *(made.name for made in made_columns(held)),
        )
    }
    if name.casefold() in taken:
        return f"{TRANSACTION_NAME} already has a column named {taken[name.casefold()]}"
    for own in (override_of(name), charged_of(name)):
        if own.casefold() in taken:
            return (
                f"Haute makes {own} for a field named {name}, and {TRANSACTION_NAME} already has "
                f"{taken[own.casefold()]}"
            )
    if len(override_of(name)) > longest:
        return (
            f"{name} is too long: Haute makes {override_of(name)} for it, and a name is at most "
            f"{longest} characters"
        )
    return None


def charge_problem(charge: Charge, *, output: bool) -> str | None:
    """Why a field that is an *output*, or else an input, cannot be charged as *charge* says;
    None when it can."""
    if charge.charged == "term":
        if not output:
            return "is typed, so it is charged once: only an output is charged pro rata"
        return "is charged pro rata, on every entry: it names none" if charge.on else None
    if tuple(charge.on) not in ONCE_ON:
        return (
            "is charged once, so it says on what: new quotes and renewals, MTAs, both, or "
            "cancellations alone"
        )
    if output and "cancellation" in charge.on:
        return "is an output, and no pipeline runs on a cancellation to fill it"
    return None


def raw_amounts(table: Mapping[str, Any] | None, reference: str) -> dict[str, Any] | None:
    """The form's ``transaction_details`` as data, made from *table*, what a form or a project's
    file holds of it, None for one from before the table: the columns saying what an entry is
    first, as the project has them, then Haute's fields first in each block,
    then the project's own in their order, and after the inputs the columns Haute makes. Every
    amount has the decimal places of the premium. A column that is no field and that Haute does
    not make stays where it is, for the form's check to refuse; None when *table* is too
    misshapen to read. The quote's identity, under *reference*, is the form's to give and is not
    here."""
    blocks: dict[str, list[Mapping[str, Any]]] = {}
    for name in ("inputs", "outputs"):
        block = [] if table is None else table.get(name, [])
        if not isinstance(block, list) or not all(
            isinstance(column, Mapping) and isinstance(column.get("name"), str) for column in block
        ):
            return None
        # The identity as the form gave it; a field under either name is left to be refused.
        blocks[name] = [
            column
            for column in block
            if column.get("charge") is not None or column["name"] not in (reference, "quote_option")
        ]
    inputs, outputs = (
        _fields_of(blocks["inputs"], output=False),
        _fields_of(blocks["outputs"], output=True),
    )
    decimals = outputs[0].get("decimal_places")
    fields = [*outputs, *inputs]
    for field in fields:
        field["decimal_places"] = AMOUNT_DECIMALS if decimals is None else decimals
    by_name = {field["name"]: field for field in fields}
    made: list[dict[str, Any]] = []
    for column in made_columns(by_name):
        given: dict[str, Any] = {"name": column.name, "type": column.type}
        if column.type == "float":
            shown = by_name[column.field or PREMIUM]
            given |= {key: shown[key] for key in (*_SHOWN_AS, "decimal_places") if key in shown}
        made.append(given)
    entry = {
        column["name"]: column
        for column in blocks["inputs"]
        if column["name"] in ENTRY_NAMES and column.get("charge") is None
    }
    said: list[dict[str, Any]] = [
        {
            "type": kind,
            **({"options": [*ENTRY_OPTIONS[name]]} if name in ENTRY_OPTIONS else {}),
            **entry.get(name, {}),
            "name": name,
        }
        for name, kind in ENTRY_COLUMNS
    ]
    known = {column["name"] for column in (*said, *made)}
    # A field in a block it is not one of's, or a column that says no charge, is no field.
    strays = {
        name: [
            column
            for column in block
            if not _is_field(column, output=name == "outputs")
            and not (name == "inputs" and column["name"] in known)
        ]
        for name, block in blocks.items()
    }
    return {
        "name": TRANSACTION_NAME,
        "rows": "one" if table is None else table.get("rows", "one"),
        "inputs": [*said, *inputs, *made, *strays["inputs"]],
        "outputs": [*outputs, *strays["outputs"]],
    }


def _is_field(column: Mapping[str, Any], *, output: bool) -> bool:
    """Whether *column*, as data, of the outputs or else the inputs, is a field: one of Haute's
    of that block, or one that says how it is charged."""
    standard = _STANDARD.get(column["name"])
    return column.get("charge") is not None if standard is None else standard.output is output


def _fields_of(block: Sequence[Mapping[str, Any]], *, output: bool) -> list[dict[str, Any]]:
    """The fields of one *block*, Haute's own first, each given what Haute sets on it, whether
    the block holds it or not."""
    held = [{"type": "float", **column} for column in block if _is_field(column, output=output)]
    standard: list[dict[str, Any]] = []
    for field in STANDARD_FIELDS:
        if field.output is not output:
            continue
        given = next((column for column in held if column["name"] == field.name), {})
        standard.append(
            {
                "type": "float",
                "charge": field.charge.model_dump(mode="json"),
                **given,
                "name": field.name,
                "label": given.get("label") or field.label,
            }
        )
    return [*standard, *(field for field in held if field["name"] not in _STANDARD)]


def standard_field(name: str) -> StandardField | None:
    """Haute's own field *name*, whose block and charge are fixed; None for a project's."""
    return _STANDARD.get(name)
